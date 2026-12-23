"""deploy/server.sh with stand-ins for docker, caddy and systemctl: files, permissions, rollback, backup."""
import os
import sqlite3
import stat
import subprocess
import tarfile
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "deploy" / "server.sh"
pytestmark = pytest.mark.skipif(not SCRIPT.exists() or os.name != "posix", reason="deploy/ not in this image")

DOCKER = r'''#!/usr/bin/env bash
echo "docker $*" >> "$LOG"
case "$1 $2" in
  "image inspect") [ -f "$STATE/$3" ] ;;
  "tag "*) cp "$STATE/$2" "$STATE/$3" ;;
  "build "*) echo "${BUILD:-good}" > "$STATE/hardforge:latest" ;;
  "run "*) cat "$STATE/${@: -1}" > "$STATE/running" ;;
  "exec -i") sed "s#/data#$DATA#" | python3 - ;;
  "exec hardforge") shift 2; args=(); for a in "$@"; do [ "$a" = /data ] && a="$DATA"; args+=("$a"); done; "${args[@]}" ;;
esac
'''
CURL = '#!/usr/bin/env bash\n[ "$(cat "$STATE/running")" = good ]\n'
CADDY = '#!/usr/bin/env bash\necho "caddy $1" >> "$LOG"\n[ "$1" != hash-password ] || { cat >/dev/null; echo \'$2a$14$hash\'; }\n'


@pytest.fixture
def server(tmp_path):
    bin_, state, data = tmp_path / "bin", tmp_path / "state", tmp_path / "data"
    for d in (bin_, state, data):
        d.mkdir()
    (data / "job.txt").write_text("x")
    for name in ("accounts", "studio"):
        db = sqlite3.connect(data / f"{name}.sqlite")
        db.execute("create table t (x)")
        db.commit()
        db.close()
    for name, body in {"docker": DOCKER, "curl": CURL, "caddy": CADDY, "systemctl": "#!/bin/sh\n", "sleep": "#!/bin/sh\n"}.items():
        (bin_ / name).write_text(body)
        (bin_ / name).chmod(0o755)
    env = {**os.environ, "PATH": f"{bin_}:{os.environ['PATH']}", "HF_PREFIX": str(tmp_path / "root"), "HF_HEALTH_TRIES": "2",
           "LOG": str(tmp_path / "log"), "STATE": str(state), "DATA": str(data)}

    def run(*args, stdin="", **extra):
        return subprocess.run(["bash", str(SCRIPT), *args], input=stdin, capture_output=True, text=True, env={**env, **extra})
    run.root, run.log, run.state = tmp_path / "root", tmp_path / "log", state
    return run


def test_install_keeps_the_key_private_and_asks_for_the_trial_password(server):
    r = server("install", "app.example.com", stdin="sk-secret\ntrial-pw\n")
    assert r.returncode == 0, r.stderr
    f = server.root / "etc/hardforge.env"
    assert "OPENROUTER_API_KEY=sk-secret" in f.read_text() and stat.S_IMODE(f.stat().st_mode) == 0o600
    caddy = (server.root / "etc/caddy/Caddyfile").read_text()
    assert "app.example.com {" in caddy and "deneme $2a$14$hash" in caddy and "trial-pw" not in caddy
    seen = r.stdout + r.stderr + server.log.read_text()
    assert "sk-secret" not in seen and "trial-pw" not in seen
    assert "-p 127.0.0.1:8080:8080" in server.log.read_text()          # only Caddy reaches the service
    assert "server.sh backup" in (server.root / "etc/cron.d/hardforge").read_text()
    assert server("install", "not a domain").returncode == 1


def test_a_broken_update_puts_the_previous_version_back(server):
    assert server("install", "app.example.com", stdin="\n\n").returncode == 0
    assert "basicauth" not in (server.root / "etc/caddy/Caddyfile").read_text()
    r = server("update", BUILD="bad")
    assert r.returncode == 1 and "previous one is running again" in r.stderr
    assert (server.state / "running").read_text().strip() == "good"


def test_backup_is_a_readable_archive_and_old_ones_go(server):
    b = server.root / "var/backups/hardforge"
    b.mkdir(parents=True)
    for d in range(1, 21):
        (b / f"2026-01-{d:02d}_031700.tgz").write_text("old")
    (b / "keep-me.txt").write_text("not ours")
    r = server("backup")
    assert r.returncode == 0, r.stderr
    new = Path(r.stdout.strip())
    names = set(tarfile.open(new).getnames())
    assert {"./job.txt", "./accounts.sqlite.copy", "./studio.sqlite.copy"} <= names and "./studio.sqlite" not in names
    assert len(list(b.glob("*.tgz"))) == 14 and new.exists() and (b / "keep-me.txt").exists()
