"""Accounts for the web service: users, sessions, plans and monthly quotas (SQLite).

Passwords are hashed with scrypt (stdlib) and a per-user salt; sessions are random bearer tokens
stored as SHA-256 hashes, so a leaked database does not leak live tokens. Plans set how many board
jobs and AI Architect messages a user may start per calendar month and whether routing is included (docs/SERVICE.md §4).
SQLite is enough for one server; the queries are plain SQL so Postgres can replace it.
"""
from __future__ import annotations

import hashlib
import hmac
import re
import secrets
import sqlite3
import threading
import time
from pathlib import Path
from typing import Optional

PLANS = {
    "free": {"jobs_per_month": 5, "chats_per_month": 20, "route": False},
    "pro": {"jobs_per_month": 100, "chats_per_month": 300, "route": True},
    "team": {"jobs_per_month": 1000, "chats_per_month": 3000, "route": True},
}
MODEL_DAILY = 500        # AI Architect runs per 24 h on the whole server (HF_ARCHITECT_DAILY); 0 closes the Architect
SESSION_DAYS = 30
EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
  id INTEGER PRIMARY KEY, email TEXT UNIQUE NOT NULL, pw_hash BLOB NOT NULL, salt BLOB NOT NULL,
  plan TEXT NOT NULL DEFAULT 'free', created REAL NOT NULL);
CREATE TABLE IF NOT EXISTS sessions (
  token_hash TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id), expires REAL NOT NULL);
CREATE TABLE IF NOT EXISTS jobs (
  id TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id), name TEXT, created REAL NOT NULL);
CREATE INDEX IF NOT EXISTS jobs_user ON jobs(user_id, created);
CREATE TABLE IF NOT EXISTS chats (user_id INTEGER NOT NULL REFERENCES users(id), created REAL NOT NULL);
CREATE INDEX IF NOT EXISTS chats_user ON chats(user_id, created);
CREATE TABLE IF NOT EXISTS model_runs (free INTEGER NOT NULL, created REAL NOT NULL);
CREATE INDEX IF NOT EXISTS model_runs_created ON model_runs(created);
CREATE TABLE IF NOT EXISTS login_failures (email TEXT NOT NULL, ts REAL NOT NULL);
CREATE INDEX IF NOT EXISTS login_failures_email ON login_failures(email, ts);
"""
LOGIN_MAX = 10           # failed sign-ins per email ...
LOGIN_WINDOW = 15 * 60   # ... within this many seconds, then 429 until the window passes


class AuthError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def _hash(pw: str, salt: bytes) -> bytes:
    return hashlib.scrypt(pw.encode(), salt=salt, n=2 ** 14, r=8, p=1, dklen=32)


def _month_start(now: float) -> float:
    t = time.gmtime(now)
    return time.mktime((t.tm_year, t.tm_mon, 1, 0, 0, 0, 0, 0, -1)) - time.timezone


class Accounts:
    def __init__(self, path: Path, model_daily: int = MODEL_DAILY):
        self.model_daily = model_daily
        self.db = sqlite3.connect(str(path), check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.lock = threading.Lock()
        with self.lock:
            self.db.executescript(SCHEMA)

    # ---- users
    def register(self, email: str, password: str, plan: str = "free") -> dict:
        if not isinstance(email, str) or not isinstance(password, str):
            raise AuthError("email and password must be strings")
        email = email.strip().lower()
        if not EMAIL.match(email):
            raise AuthError("enter a valid email address")
        if len(password or "") < 8:
            raise AuthError("the password needs at least 8 characters")
        if plan not in PLANS:
            raise AuthError(f"unknown plan {plan}")
        salt = secrets.token_bytes(16)
        try:
            with self.lock, self.db:
                cur = self.db.execute("INSERT INTO users(email, pw_hash, salt, plan, created) VALUES (?,?,?,?,?)",
                                      (email, _hash(password, salt), salt, plan, time.time()))
        except sqlite3.IntegrityError:
            raise AuthError("an account with this email already exists", 409)
        return {"id": cur.lastrowid, "email": email, "plan": plan}

    def login(self, email: str, password: str, now: Optional[float] = None) -> str:
        if not isinstance(email, str) or not isinstance(password, str):
            raise AuthError("email and password must be strings")
        email = email.strip().lower()
        now = time.time() if now is None else now
        fails = self.db.execute("SELECT COUNT(*) FROM login_failures WHERE email = ? AND ts > ?",
                                (email, now - LOGIN_WINDOW)).fetchone()[0]
        if fails >= LOGIN_MAX:
            raise AuthError("too many failed sign-in attempts; try again in 15 minutes", 429)
        row = self.db.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
        if row is None or not hmac.compare_digest(_hash(password or "", row["salt"]), row["pw_hash"]):
            with self.lock, self.db:
                self.db.execute("INSERT INTO login_failures VALUES (?,?)", (email, now))
                self.db.execute("DELETE FROM login_failures WHERE ts < ?", (now - LOGIN_WINDOW,))
            raise AuthError("wrong email or password", 401)
        token = secrets.token_urlsafe(32)
        with self.lock, self.db:
            self.db.execute("DELETE FROM login_failures WHERE email = ?", (email,))
            self.db.execute("INSERT INTO sessions VALUES (?,?,?)",
                            (hashlib.sha256(token.encode()).hexdigest(), row["id"], time.time() + SESSION_DAYS * 86400))
        return token

    def check_password(self, user_id: int, password: str) -> bool:
        if not isinstance(password, str):
            return False
        row = self.db.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        return row is not None and hmac.compare_digest(_hash(password or "", row["salt"]), row["pw_hash"])

    def delete_user(self, user_id: int) -> list[str]:
        """Remove the account, its sessions and its job records; returns the job ids (their files go too)."""
        jobs = [r[0] for r in self.db.execute("SELECT id FROM jobs WHERE user_id = ?", (user_id,))]
        with self.lock, self.db:
            self.db.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,))
            self.db.execute("DELETE FROM jobs WHERE user_id = ?", (user_id,))
            self.db.execute("DELETE FROM chats WHERE user_id = ?", (user_id,))
            self.db.execute("DELETE FROM users WHERE id = ?", (user_id,))
        return jobs

    def logout(self, token: str) -> None:
        with self.lock, self.db:
            self.db.execute("DELETE FROM sessions WHERE token_hash = ?", (hashlib.sha256(token.encode()).hexdigest(),))

    def user_for(self, token: Optional[str]) -> Optional[dict]:
        if not token:
            return None
        row = self.db.execute(
            "SELECT u.id, u.email, u.plan FROM sessions s JOIN users u ON u.id = s.user_id "
            "WHERE s.token_hash = ? AND s.expires > ?", (hashlib.sha256(token.encode()).hexdigest(), time.time())
        ).fetchone()
        return dict(row) if row else None

    def set_plan(self, user_id: int, plan: str) -> None:
        if plan not in PLANS:
            raise AuthError(f"unknown plan {plan}")
        with self.lock, self.db:
            self.db.execute("UPDATE users SET plan = ? WHERE id = ?", (plan, user_id))

    # ---- jobs and quota
    def usage(self, user: dict, now: Optional[float] = None) -> dict:
        now = now or time.time()
        n = self.db.execute("SELECT COUNT(*) FROM jobs WHERE user_id = ? AND created >= ?",
                            (user["id"], _month_start(now))).fetchone()[0]
        chats = self.db.execute("SELECT COUNT(*) FROM chats WHERE user_id = ? AND created >= ?",
                                (user["id"], _month_start(now))).fetchone()[0]
        plan = PLANS[user["plan"]]
        return {"plan": user["plan"], "jobs_this_month": n, "jobs_per_month": plan["jobs_per_month"],
                "chats_this_month": chats, "chats_per_month": plan["chats_per_month"], "route": plan["route"]}

    def _count_model_run(self, user: dict) -> None:
        """Count one paid model run against the server's daily cap (caller holds the lock). Sign-up does not verify
        the email, so the per-account quotas alone do not bound the model bill: new or deleted-and-reopened accounts
        start from zero. These rows therefore name no user and outlive the account. Free accounts may use half of
        the cap, so that a flood of them cannot lock paying users out."""
        now = time.time()
        self.db.execute("DELETE FROM model_runs WHERE created <= ?", (now - 86400,))
        total, by_free = self.db.execute("SELECT COUNT(*), COALESCE(SUM(free), 0) FROM model_runs").fetchone()
        free = user["plan"] == "free"
        if total >= self.model_daily or (free and by_free >= self.model_daily // 2):
            raise AuthError("the AI Architect has reached its daily capacity on this server; try again later", 503)
        self.db.execute("INSERT INTO model_runs VALUES (?,?)", (int(free), now))

    def reserve_job(self, user: dict, jid: str, name: str, route: bool, model: bool = False) -> None:
        """Record a job for the user, or raise if the plan does not allow it. model: the job runs the AI Architect."""
        with self.lock, self.db:                         # check and record together: parallel requests cannot overrun
            u = self.usage(user)
            if route and not u["route"]:
                raise AuthError("your plan does not include routing (Pro plan needed)", 402)
            if u["jobs_this_month"] >= u["jobs_per_month"]:
                raise AuthError(f"monthly job quota reached ({u['jobs_per_month']})", 429)
            if model:
                self._count_model_run(user)
            self.db.execute("INSERT INTO jobs VALUES (?,?,?,?)", (jid, user["id"], name, time.time()))

    def reserve_chat(self, user: dict) -> None:
        """Count one AI Architect message, or raise at the plan's monthly limit. A message whose run fails
        still counts: the model has been paid for."""
        with self.lock, self.db:
            u = self.usage(user)
            if u["chats_this_month"] >= u["chats_per_month"]:
                raise AuthError(f"monthly AI Architect message quota reached ({u['chats_per_month']})", 429)
            self._count_model_run(user)
            self.db.execute("INSERT INTO chats VALUES (?,?)", (user["id"], time.time()))

    def owns(self, user: dict, jid: str) -> bool:
        return self.db.execute("SELECT 1 FROM jobs WHERE id = ? AND user_id = ?", (jid, user["id"])).fetchone() is not None

    def jobs(self, user: dict, limit: int = 50) -> list[dict]:
        rows = self.db.execute("SELECT id, name, created FROM jobs WHERE user_id = ? ORDER BY created DESC LIMIT ?",
                               (user["id"], limit)).fetchall()
        return [dict(r) for r in rows]
