"""Job API — the core of the web service MVP (docs/SERVICE.md §7).

    hardforge serve --root /var/hardforge --port 8080

POST /api/jobs                      {"design_yaml": "...", "route": true, "size": [w, h]?}
                                    or {"request": "Türkçe istek"} — the AI architect writes the design first
                                    (503 when the server has no Anthropic credentials)
                                    → 201 {"id", "status": "queued"}; 400 with compiler errors
GET  /api/jobs/{id}                 → status (queued | running | done | failed), summary, file list
GET  /api/jobs/{id}/files/{path}    → one output file (only inside the job's output directory)
POST /api/register | /api/login | /api/logout   {"email", "password"} → login sets an HttpOnly session cookie
                                    and returns {"token"} for API clients (Authorization: Bearer)
GET  /api/me                        → user, plan usage this month, own jobs
GET  /api/health                    → {"ok": true, "queued": n}
GET  /                              → minimal page: paste a design, follow the job, see 2D/3D, download

Jobs live on disk (<root>/jobs/<id>/: job.json, design.yaml, out/) and run one at a time on a worker
thread: a board job takes all cores (placement seeds, router variants). The contract — the job
fields and the routes — stays when the queue, store and auth are swapped for Redis/Postgres/S3.
The runner is injectable so tests (and later a remote worker) can replace flow.run.
"""
from __future__ import annotations

import json
import queue
import threading
import time
import uuid
from pathlib import Path
from typing import Callable, Optional

from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse
from starlette.routing import Route

from hardforge.service.accounts import Accounts, AuthError

MAX_DESIGN_BYTES = 200_000


MAX_REQUEST_CHARS = 4000


def architect_available() -> bool:
    """The AI architect needs Anthropic credentials on the server (never from the browser)."""
    import os
    try:
        import anthropic  # noqa: F401
    except ImportError:
        return False
    return bool(os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN"))


def _default_runner(design: Path, out: Path, opts: dict, client=None) -> dict:
    from hardforge.agent.place_tools import _compact
    from hardforge.place import flow
    architect = None
    if opts.get("request"):                    # natural-language job: the architect writes the design first
        from hardforge.agent.architect import Architect
        res = Architect(design, client=client).run(opts["request"])
        architect = {"status": res.status, "summary": res.summary, "turns": res.turns, "checks": res.checks,
                     "proposals": res.proposals, "usage": res.usage, "error": res.error}
        if res.status != "ok":
            return {"status": "invalid", "stage": "architect", "architect": architect}
    rep = flow.run(design, out_dir=out, route=bool(opts.get("route", True)),
                   size=tuple(opts["size"]) if opts.get("size") else None)
    if rep.get("status") == "invalid":
        return {**rep, **({"architect": architect} if architect else {})}
    out_ = _compact(rep)
    if architect:
        out_["architect"] = architect
    for k in ("routing", "fab", "cad", "emc"):           # keep what the result page shows
        if rep.get(k) and k not in out_:
            out_[k] = rep[k]
    return out_


class JobStore:
    def __init__(self, root: Path):
        self.root = Path(root) / "jobs"
        self.root.mkdir(parents=True, exist_ok=True)
        self.lock = threading.Lock()

    def dir(self, jid: str) -> Path:
        return self.root / jid

    def read(self, jid: str) -> Optional[dict]:
        p = self.dir(jid) / "job.json"
        if not jid.isalnum() or not p.exists():
            return None
        return json.loads(p.read_text())

    def write(self, job: dict) -> None:
        with self.lock:
            p = self.dir(job["id"]) / "job.json"
            tmp = p.with_suffix(".tmp")
            tmp.write_text(json.dumps(job, ensure_ascii=False, indent=1, default=str))
            tmp.replace(p)

    def create(self, design_yaml: str, opts: dict, jid: Optional[str] = None) -> dict:
        jid = jid or uuid.uuid4().hex[:16]
        d = self.dir(jid)
        (d / "out").mkdir(parents=True)
        (d / "design.yaml").write_text(design_yaml, encoding="utf-8")
        job = {"id": jid, "status": "queued", "created": time.time(), "options": opts}
        self.write(job)
        return job


class Worker(threading.Thread):
    def __init__(self, store: JobStore, runner: Callable[[Path, Path, dict], dict]):
        super().__init__(daemon=True)
        self.store, self.runner, self.q = store, runner, queue.Queue()

    def submit(self, jid: str) -> None:
        self.q.put(jid)

    def run(self) -> None:
        while True:
            jid = self.q.get()
            job = self.store.read(jid)
            if job is None:
                continue
            job.update(status="running", started=time.time())
            self.store.write(job)
            d = self.store.dir(jid)
            try:
                summary = self.runner(d / "design.yaml", d / "out", job.get("options", {}))
                job.update(status="failed" if summary.get("status") == "invalid" else "done", summary=summary)
            except Exception as e:                       # a crashed job must not stop the worker
                job.update(status="failed", error=f"{type(e).__name__}: {e}")
            job["finished"] = time.time()
            self.store.write(job)
            self.q.task_done()


def _files(out: Path) -> list[dict]:
    keep = (".zip", ".csv", ".svg", ".pdf", ".kicad_sch", ".kicad_pcb", ".kicad_pro", ".step", ".glb", ".png", ".json")
    return [{"path": str(p.relative_to(out)), "bytes": p.stat().st_size}
            for p in sorted(out.rglob("*")) if p.is_file() and p.suffix in keep and "route_work" not in p.parts]


COOKIE = "hf_session"


def create_app(root: Path, runner: Optional[Callable] = None, start_worker: bool = True,
               auth: bool = True, architect_client=None) -> Starlette:
    """auth: accounts, sessions and plan quotas (accounts.py); False for a single local user.
    architect_client: an Anthropic client for natural-language jobs (tests inject a scripted one);
    without it the server's own credentials are used, if any."""
    import functools
    store = JobStore(root)
    worker = Worker(store, runner or functools.partial(_default_runner, client=architect_client))
    can_architect = architect_client is not None or architect_available()
    accounts = None
    if auth:
        accounts = Accounts(Path(root) / "accounts.sqlite")

    def token_of(request: Request) -> Optional[str]:
        h = request.headers.get("authorization", "")
        return h[7:].strip() if h.lower().startswith("bearer ") else request.cookies.get(COOKIE)

    def user_of(request: Request):
        """(user or None, error response or None). Without auth everything belongs to one local user."""
        if accounts is None:
            return {"id": 0, "email": "local", "plan": "local"}, None
        u = accounts.user_for(token_of(request))
        if u is None:
            return None, JSONResponse({"error": "giriş gerekli"}, status_code=401)
        return u, None

    def json_only(request: Request):
        # cookie sessions + JSON-only POSTs: a cross-site HTML form cannot send application/json
        if not request.headers.get("content-type", "").startswith("application/json"):
            return JSONResponse({"error": "Content-Type must be application/json"}, status_code=415)
        return None

    async def register(request: Request):
        if (bad := json_only(request)) is not None:
            return bad
        body = await request.json()
        try:
            u = accounts.register(body.get("email", ""), body.get("password", ""))
        except AuthError as e:
            return JSONResponse({"error": str(e)}, status_code=e.status)
        return JSONResponse(u, status_code=201)

    async def login(request: Request):
        if (bad := json_only(request)) is not None:
            return bad
        body = await request.json()
        try:
            token = accounts.login(body.get("email", ""), body.get("password", ""))
        except AuthError as e:
            return JSONResponse({"error": str(e)}, status_code=e.status)
        r = JSONResponse({"token": token})
        r.set_cookie(COOKIE, token, max_age=30 * 86400, httponly=True, samesite="strict",
                     secure=request.url.scheme == "https")
        return r

    async def logout(request: Request):
        t = token_of(request)
        if t and accounts:
            accounts.logout(t)
        r = JSONResponse({"ok": True})
        r.delete_cookie(COOKIE)
        return r

    async def me(request: Request):
        u, err = user_of(request)
        if err:
            return err
        if accounts is None:
            return JSONResponse({"user": u, "usage": None, "jobs": []})
        jobs = [{**j, "status": (store.read(j["id"]) or {}).get("status")} for j in accounts.jobs(u)]
        return JSONResponse({"user": u, "usage": accounts.usage(u), "jobs": jobs})

    async def health(request: Request):
        return JSONResponse({"ok": True, "queued": worker.q.qsize(), "architect": can_architect})

    async def create(request: Request):
        u, err = user_of(request)
        if err:
            return err
        if accounts is not None and (bad := json_only(request)) is not None:
            return bad
        try:
            body = await request.json()
        except Exception:
            return JSONResponse({"error": "body must be JSON"}, status_code=400)
        if not isinstance(body, dict):
            return JSONResponse({"error": "body must be a JSON object"}, status_code=400)
        text, req = body.get("design_yaml"), body.get("request")
        rep: dict = {}
        if isinstance(req, str) and req.strip() and not text:
            if not can_architect:
                return JSONResponse({"error": "AI Mimar bu sunucuda yapılandırılmamış (API anahtarı yok); "
                                              "tasarım YAML'ı gönderin"}, status_code=503)
            if len(req) > MAX_REQUEST_CHARS:
                return JSONResponse({"error": f"request over {MAX_REQUEST_CHARS} characters"}, status_code=413)
            text = ""
        else:
            req = None
            if not isinstance(text, str) or not text.strip():
                return JSONResponse({"error": "design_yaml or request (string) is required"}, status_code=400)
            if len(text.encode()) > MAX_DESIGN_BYTES:
                return JSONResponse({"error": f"design_yaml over {MAX_DESIGN_BYTES} bytes"}, status_code=413)
            from hardforge.agent.architect import _compile      # same gate as the AI architect
            _, rep = _compile(text)
            if not rep["ok"]:
                return JSONResponse({"error": "design does not compile", "errors": rep["errors"]}, status_code=400)
        size = body.get("size")
        if size is not None and not (isinstance(size, list) and len(size) == 2
                                     and all(isinstance(v, (int, float)) and 5 <= v <= 500 for v in size)):
            return JSONResponse({"error": "size must be [w, h] in mm (5–500)"}, status_code=400)
        route = bool(body.get("route", True))
        jid = uuid.uuid4().hex[:16]
        if accounts is not None:
            import yaml
            try:
                name = req.strip()[:60] if req else str((yaml.safe_load(text) or {}).get("name", ""))[:80]
                accounts.reserve_job(u, jid, name, route)
            except AuthError as e:
                return JSONResponse({"error": str(e)}, status_code=e.status)
        job = store.create(text, {"route": route, "size": size, **({"request": req} if req else {})}, jid=jid)
        worker.submit(job["id"])
        return JSONResponse({"id": job["id"], "status": job["status"],
                             "parts": rep.get("parts"), "nets": rep.get("nets")}, status_code=201)

    async def get(request: Request):
        jid = request.path_params["jid"]
        u, err = user_of(request)
        if err:
            return err
        job = store.read(jid)
        if job is None or (accounts is not None and not accounts.owns(u, jid)):
            return JSONResponse({"error": "no such job"}, status_code=404)
        out = store.dir(jid) / "out"
        return JSONResponse({**job, "files": _files(out) if job["status"] in ("done", "failed") else []})

    async def file(request: Request):
        jid, rel = request.path_params["jid"], request.path_params["path"]
        u, err = user_of(request)
        if err:
            return err
        if store.read(jid) is None or (accounts is not None and not accounts.owns(u, jid)):
            return JSONResponse({"error": "no such job"}, status_code=404)
        out = (store.dir(jid) / "out").resolve()
        p = (out / rel).resolve()
        if out not in p.parents or not p.is_file():          # no path traversal out of the job
            return JSONResponse({"error": "no such file"}, status_code=404)
        return FileResponse(p, filename=p.name)

    async def index(request: Request):
        return FileResponse(Path(__file__).parent / "static" / "index.html")

    app = Starlette(routes=[
        Route("/", index),
        Route("/api/health", health),
        Route("/api/register", register, methods=["POST"]),
        Route("/api/login", login, methods=["POST"]),
        Route("/api/logout", logout, methods=["POST"]),
        Route("/api/me", me),
        Route("/api/jobs", create, methods=["POST"]),
        Route("/api/jobs/{jid}", get),
        Route("/api/jobs/{jid}/files/{path:path}", file),
    ])
    app.state.store, app.state.worker, app.state.accounts = store, worker, accounts
    if start_worker:
        worker.start()
    return app
