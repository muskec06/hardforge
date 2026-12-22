"""Job API — the core of the web service MVP (docs/SERVICE.md §7).

    hardforge serve --root /var/hardforge --port 8080

POST /api/jobs                      {"design_yaml": "...", "route": true, "size": [w, h]?, "tries": 1-3 (default 2: route again if opens remain)}
                                    or {"request": "natural-language request"} — the AI architect writes the design first
                                    (503 when the server has no Anthropic credentials)
                                    → 201 {"id", "status": "queued"}; 400 with compiler errors
GET  /api/jobs/{id}                 → status (queued | running | done | failed), summary, file list
GET  /api/jobs/{id}/files/{path}    → one output file (only inside the job's output directory)
POST /api/review-schematic         {"filename", "schematic": <.kicad_sch text>} → design-check findings (signed in)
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
import shutil
import threading
import time
import uuid
from pathlib import Path
from typing import Callable, Optional

from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, StreamingResponse
from starlette.concurrency import run_in_threadpool
from starlette.middleware import Middleware
from starlette.middleware.gzip import GZipMiddleware
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from hardforge.service.accounts import Accounts, AuthError

MAX_DESIGN_BYTES = 200_000
MAX_SCHEMATIC_BYTES = 8_000_000


MAX_REQUEST_CHARS = 4000
PLACE_SEEDS = 8          # placement candidates per try (flow.run seeds): placement k uses the k-th eight
REPLACE_OPEN = 5         # a try that leaves this many opens + errors has a bad placement: the next try places anew


def architect_available() -> bool:
    """The AI architect needs a provider key on the server (never from the browser) for one of the service models
    (HARDFORGE_MODEL, default Haiku 5.5 via OpenRouter; fallback GLM 5.3 Flash)."""
    from hardforge.agent.providers import has_credentials, service_models
    return any(has_credentials(m) for m in service_models())


def _route_left(rep: dict) -> int | None:
    rt = rep.get("routing") or {}
    if not rt or rt.get("skipped") or rt.get("error"):
        return None
    return (rt.get("unconnected") or 0) + (rt.get("errors") or 0)


def _best_of(run, out: Path, tries: int) -> dict:
    """Run the board flow, run(out, place), up to `tries` times and keep the run with the fewest open connections +
    DRC errors; stop at the first clean one. The next try routes the same placement again (the router varies from run
    to run) unless this one left REPLACE_OPEN or more: then the placement is what blocks the board, and `place` goes
    up by one so that the next try starts from other seeds (rp2040_logger: one placement 5-10 open in every run on
    KiCad 9 and 10, others 1-3). New seeds are no better on average, so a good placement is kept."""
    import json as _json
    import shutil
    rep = run(out, 0)
    best = left = _route_left(rep)
    place = 0
    for k in range(2, max(1, min(tries, 3)) + 1):
        if not best:                                   # clean (0) or nothing routed (None)
            break
        alt_dir = out.parent / f"{out.name}_try{k}"
        place += left is not None and left >= REPLACE_OPEN
        alt = run(alt_dir, place)
        left = _route_left(alt)
        if left is not None and left < best:
            old = out.parent / f"{out.name}_try{k}_old"
            out.rename(old)
            alt_dir.rename(out)
            shutil.rmtree(old, ignore_errors=True)
            rep, best = _json.loads(_json.dumps(alt, default=str).replace(str(alt_dir), str(out))), left
        else:
            shutil.rmtree(alt_dir, ignore_errors=True)
        rep.setdefault("tries", []).append(left)
    return rep


def _default_runner(design: Path, out: Path, opts: dict, client=None) -> dict:
    from hardforge.agent.place_tools import _compact
    from hardforge.place import flow
    architect = None
    if opts.get("request"):                    # natural-language job: the architect writes the design first
        from hardforge.agent.architect import run_service
        res, model = run_service(design, opts["request"], client=client)
        architect = {"status": res.status, "summary": res.summary, "turns": res.turns, "checks": res.checks,
                     "proposals": res.proposals, "usage": res.usage, "error": res.error, "model": model}
        if res.status != "ok":
            return {"status": "invalid", "stage": "architect", "architect": architect}
    rep = _best_of(lambda o, place: flow.run(design, out_dir=o, seed_base=PLACE_SEEDS * place, route=bool(opts.get("route", True)),
                                         deep=bool(opts.get("deep")), size=tuple(opts["size"]) if opts.get("size") else None),
                   out, int(opts.get("tries") or 2) if opts.get("route", True) else 1)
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

    def remove(self, jid: str) -> None:
        """Delete a finished job's files (a running job is left to finish; its files go with the next delete)."""
        j = self.read(jid)
        if j is None or j.get("status") in ("queued", "running"):
            return
        shutil.rmtree(self.dir(jid), ignore_errors=True)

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

    def all(self) -> list[dict]:
        return [j for j in (self.read(p.parent.name) for p in self.root.glob("*/job.json")) if j]

    def unfinished(self) -> list[dict]:
        jobs = [self.read(p.parent.name) for p in self.root.glob("*/job.json")]
        return sorted((j for j in jobs if j and j["status"] in ("queued", "running")), key=lambda j: j["created"])

    def create(self, design_yaml: str, opts: dict, jid: Optional[str] = None) -> dict:
        jid = jid or uuid.uuid4().hex[:16]
        d = self.dir(jid)
        (d / "out").mkdir(parents=True)
        (d / "design.yaml").write_text(design_yaml, encoding="utf-8")
        job = {"id": jid, "status": "queued", "created": time.time(), "options": opts}
        self.write(job)
        return job


class Worker(threading.Thread):
    """Runs board jobs from a queue. Several workers may share one queue (HF_WORKERS); a board job
    already uses every core (placement seeds, router variants), so more workers pay off only on
    machines with spare cores per job."""
    def __init__(self, store: JobStore, runner: Callable[[Path, Path, dict], dict],
                 q: Optional[queue.Queue] = None):
        super().__init__(daemon=True)
        self.store, self.runner, self.q = store, runner, q if q is not None else queue.Queue()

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


class _Static(StaticFiles):
    """Static files with long browser caching for versioned vendor bundles (file names carry the version)."""
    async def get_response(self, path, scope):
        r = await super().get_response(path, scope)
        if path.startswith("vendor/") and r.status_code == 200:
            r.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        return r


def create_app(root: Path, runner: Optional[Callable] = None, start_worker: bool = True,
               auth: bool = True, architect_client=None, warm: bool = True) -> Starlette:
    """auth: accounts, sessions and plan quotas (accounts.py); False for a single local user.
    architect_client: an Anthropic client for natural-language jobs (tests inject a scripted one);
    without it the server's own credentials are used, if any."""
    import functools
    store = JobStore(root)
    import os
    approved = Path(root) / "library_approved"       # blocks approved from AI drafts (hardforge block-review)
    dirs = [d for d in os.environ.get("HF_LIBRARY_DIRS", "").split(os.pathsep) if d]
    if str(approved) not in dirs:
        os.environ["HF_LIBRARY_DIRS"] = os.pathsep.join(dirs + [str(approved)])
        from hardforge.circuit.library import default_library
        default_library.cache_clear()
    run_fn = runner or functools.partial(_default_runner, client=architect_client)
    worker = Worker(store, run_fn)
    pool = [worker] + [Worker(store, run_fn, worker.q) for _ in range(max(1, int(os.environ.get("HF_WORKERS", "1"))) - 1)]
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
            return None, JSONResponse({"error": "sign-in required"}, status_code=401)
        return u, None

    def json_only(request: Request):
        # cookie sessions + JSON-only POSTs: a cross-site HTML form cannot send application/json
        if not request.headers.get("content-type", "").startswith("application/json"):
            return JSONResponse({"error": "Content-Type must be application/json"}, status_code=415)
        return None

    async def register(request: Request):
        if accounts is None:
            return JSONResponse({"error": "no accounts on this server"}, status_code=400)
        body, bad = await body_of(request)
        if bad:
            return bad
        try:
            u = accounts.register(body.get("email", ""), body.get("password", ""))
        except AuthError as e:
            return JSONResponse({"error": str(e)}, status_code=e.status)
        return JSONResponse(u, status_code=201)

    async def login(request: Request):
        if accounts is None:
            return JSONResponse({"error": "no accounts on this server"}, status_code=400)
        body, bad = await body_of(request)
        if bad:
            return bad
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
                return JSONResponse({"error": "the AI Architect is not configured on this server (no API key); "
                                              "submit a design YAML"}, status_code=503)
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
        import yaml
        name = req.strip()[:60] if req else str((yaml.safe_load(text) or {}).get("name", ""))[:80]
        tries = body.get("tries", 2)
        tries = tries if isinstance(tries, int) and 1 <= tries <= 3 else 2
        job, bad = enqueue(u, text, {"route": route, "size": size, "tries": tries, **({"request": req} if req else {})},
                           name)
        if bad:
            return bad
        return JSONResponse({"id": job["id"], "status": job["status"],
                             "parts": rep.get("parts"), "nets": rep.get("nets")}, status_code=201)

    def enqueue(u, text: str, opts: dict, name: str):
        """Quota check (plan: monthly jobs, routing allowed) → job on disk → worker queue."""
        jid = uuid.uuid4().hex[:16]
        if accounts is not None:
            try:
                accounts.reserve_job(u, jid, name, bool(opts.get("route")))
            except AuthError as e:
                return None, JSONResponse({"error": str(e)}, status_code=e.status)
        job = store.create(text, opts, jid=jid)
        worker.submit(job["id"])
        return job, None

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

    # ------------------------------------------------------------ studio (docs/STUDIO.md)
    from hardforge.service.studio import EditError, Studio, apply_ops, graph
    from hardforge.service.studio import diff as studio_diff
    studio = Studio(Path(root))

    def err(e: EditError):
        return JSONResponse({"error": str(e), "errors": e.errors}, status_code=e.status)

    def design_of(request: Request):
        """(user, design id, error response)."""
        u, e = user_of(request)
        if e:
            return None, None, e
        did = request.path_params["did"]
        owner = studio.owner(did)
        if owner is None or (accounts is not None and owner != u["id"]):
            return None, None, JSONResponse({"error": "no such design"}, status_code=404)
        return u, did, None

    async def body_of(request: Request):
        if accounts is not None and (bad := json_only(request)) is not None:
            return None, bad
        try:
            b = await request.json()
        except Exception:
            return None, JSONResponse({"error": "body must be JSON"}, status_code=400)
        return (b if isinstance(b, dict) else None), (None if isinstance(b, dict)
                                                       else JSONResponse({"error": "body must be an object"}, status_code=400))

    def version_view(did: str, v: dict) -> dict:
        return {"design": did, "n": v["n"], "source": v["source"], "note": v["note"], "created": v["created"],
                "yaml": v["yaml"], "summary": v["summary"], "graph": graph(v["yaml"]),
                "schematic": f"/api/designs/{did}/versions/{v['n']}/schematic.svg"}

    async def designs_list(request: Request):
        u, e = user_of(request)
        if e:
            return e
        if request.method == "GET":
            return JSONResponse({"designs": studio.designs(u["id"])})
        b, bad = await body_of(request)
        if bad:
            return bad
        text = b.get("design_yaml")
        try:
            d = await run_in_threadpool(studio.create, u["id"], str(b.get("name") or "design"),
                                        text if isinstance(text, str) and text.strip() else None)
        except EditError as ex:
            return err(ex)
        return JSONResponse(d, status_code=201)

    async def design_get(request: Request):
        u, did, e = design_of(request)
        if e:
            return e
        v = studio.version(did)
        return JSONResponse({"id": did, "versions": studio.versions(did),
                             "latest": version_view(did, v) if v else None})

    async def version_get(request: Request):
        u, did, e = design_of(request)
        if e:
            return e
        v = studio.version(did, int(request.path_params["n"]))
        if v is None:
            return JSONResponse({"error": "no such version"}, status_code=404)
        return JSONResponse(version_view(did, v))

    async def version_add(request: Request):
        u, did, e = design_of(request)
        if e:
            return e
        b, bad = await body_of(request)
        if bad:
            return bad
        text = b.get("design_yaml")
        if not isinstance(text, str) or not text.strip() or len(text.encode()) > MAX_DESIGN_BYTES:
            return JSONResponse({"error": "design_yaml (string) is required"}, status_code=400)
        try:
            v = await run_in_threadpool(studio.add_version, did, text, "user_edit", str(b.get("note", "")))
        except EditError as ex:
            return err(ex)
        return JSONResponse(version_view(did, studio.version(did, v["n"])), status_code=201)

    async def design_edit(request: Request):
        u, did, e = design_of(request)
        if e:
            return e
        b, bad = await body_of(request)
        if bad:
            return bad
        ops = b.get("ops")
        if not isinstance(ops, list) or not ops or not all(isinstance(o, dict) for o in ops):
            return JSONResponse({"error": "ops (list of objects) is required"}, status_code=400)
        cur = studio.version(did)
        if cur is None:
            return JSONResponse({"error": "design has no version yet"}, status_code=409)
        try:
            text = apply_ops(cur["yaml"], ops)
            v = await run_in_threadpool(studio.add_version, did, text, "graph_edit", str(b.get("note", "")))
        except EditError as ex:
            return err(ex)
        return JSONResponse(version_view(did, studio.version(did, v["n"])), status_code=201)

    async def design_chat(request: Request):
        u, did, e = design_of(request)
        if e:
            return e
        if not can_architect:
            return JSONResponse({"error": "the AI Architect is not configured on this server (no API key)"}, status_code=503)
        b, bad = await body_of(request)
        if bad:
            return bad
        msg = b.get("message")
        if not isinstance(msg, str) or not msg.strip() or len(msg) > MAX_REQUEST_CHARS:
            return JSONResponse({"error": "message (string) is required"}, status_code=400)
        if accounts is not None:
            try:
                accounts.reserve_chat(u)
            except AuthError as ex:
                return JSONResponse({"error": str(ex)}, status_code=ex.status)
        cur = studio.version(did)
        stream = request.query_params.get("stream") == "1"
        events: "queue.Queue[Optional[dict]]" = queue.Queue()

        def run():
            import tempfile
            from hardforge.agent.architect import run_service
            with tempfile.TemporaryDirectory() as td:
                out = Path(td) / "design.yaml"
                res, model = run_service(out, msg, base=cur["yaml"] if cur else None, client=architect_client,
                                         on_event=events.put if stream else None)
                text = out.read_text() if res.status == "ok" else None
            info = {"status": res.status, "summary": res.summary, "turns": res.turns, "checks": res.checks,
                    "proposals": res.proposals, "usage": res.usage, "error": res.error, "model": model}
            if text is None:
                return info, None
            return info, studio.add_version(did, text, "architect", msg[:300])
        if stream:
            # NDJSON: {"type": "text"|"tool", ...} while the architect works, then one {"type": "done", ...}
            def worker_thread():
                try:
                    info, v = run()
                    done = {"type": "done", "architect": info, "status": 201 if v else 422}
                    if v is not None:
                        done["version"] = version_view(did, studio.version(did, v["n"]))
                    events.put(done)
                except EditError as ex:
                    events.put({"type": "done", "status": ex.status, "error": str(ex), "errors": ex.errors or []})
                except Exception as ex:                     # API/network failure: report, never hang the stream
                    events.put({"type": "done", "status": 502, "error": f"{type(ex).__name__}: {ex}"})
                events.put(None)

            threading.Thread(target=worker_thread, daemon=True).start()

            async def gen():
                while True:
                    ev = await run_in_threadpool(events.get)
                    if ev is None:
                        break
                    yield json.dumps(ev, ensure_ascii=False, default=str) + "\n"
            return StreamingResponse(gen(), media_type="application/x-ndjson",
                                     headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
        try:
            info, v = await run_in_threadpool(run)
        except EditError as ex:
            return err(ex)
        if v is None:
            return JSONResponse({"architect": info}, status_code=422)
        return JSONResponse({"architect": info, "version": version_view(did, studio.version(did, v["n"]))},
                            status_code=201)

    async def schematic_svg(request: Request):
        u, did, e = design_of(request)
        if e:
            return e
        v = studio.version(did, int(request.path_params["n"]))
        if v is None:
            return JSONResponse({"error": "no such version"}, status_code=404)
        try:
            svg = await run_in_threadpool(studio.preview, v["yaml"])
        except EditError as ex:
            return err(ex)
        return FileResponse(svg, media_type="image/svg+xml", headers={"Cache-Control": "private, max-age=86400"})

    async def blocks(request: Request):
        """The block library for the graph editor's palette."""
        from hardforge.circuit.library import default_library
        lib = default_library()
        return JSONResponse({"blocks": [lib.block(n).summary() for n in sorted(lib.blocks)]},
                            headers={"Cache-Control": "public, max-age=3600"})

    async def examples(request: Request):
        """Reference designs to start from (shipped with the package)."""
        import yaml as _y
        d = Path(__file__).resolve().parents[1] / "library" / "examples"
        out = []
        for p in sorted(d.glob("*.design.yaml")):
            text = p.read_text()
            meta = _y.safe_load(text) or {}
            out.append({"name": meta.get("name", p.stem), "description": meta.get("description", ""), "yaml": text})
        return JSONResponse({"examples": out}, headers={"Cache-Control": "public, max-age=3600"})

    async def library_page(request: Request):
        from starlette.responses import HTMLResponse
        from hardforge.service.library_page import render
        return HTMLResponse(render(), headers={"Cache-Control": "public, max-age=3600"})

    async def quality_page(request: Request):
        return FileResponse(Path(__file__).parent / "static" / "quality.html")

    async def quality_api(request: Request):
        """Own jobs with accounts; every job on a single-user local server. Plus the bench baseline."""
        from hardforge.service import quality
        u, e = user_of(request)
        if e:
            return e
        if accounts is None:
            jobs = store.all()
        else:
            jobs = [store.read(j["id"]) for j in accounts.jobs(u, limit=500)]
        rep = await run_in_threadpool(quality.aggregate, [j for j in jobs if j])
        names = {d["id"]: d["name"] for d in studio.designs(u["id"])}
        for r in rep["last"]:
            r["design_name"] = names.get(r["design"])
        return JSONResponse({**rep, "baseline": quality.baseline()})

    async def studio_page(request: Request):
        return FileResponse(Path(__file__).parent / "static" / "studio.html")

    async def version_export(request: Request):
        u, did, e = design_of(request)
        if e:
            return e
        v = studio.version(did, int(request.path_params["n"]))
        if v is None:
            return JSONResponse({"error": "no such version"}, status_code=404)
        try:
            p = await run_in_threadpool(studio.export, v["yaml"], request.path_params["kind"])
        except EditError as ex:
            return err(ex)
        return FileResponse(p, filename=p.name)

    async def version_share(request: Request):
        """POST: a read-only link to this version (same link if it exists); DELETE: revoke it."""
        u, did, e = design_of(request)
        if e:
            return e
        n = int(request.path_params["n"])
        if studio.version(did, n) is None:
            return JSONResponse({"error": "no such version"}, status_code=404)
        if request.method == "DELETE":
            return JSONResponse({"revoked": studio.unshare(did, n)})
        return JSONResponse({"url": f"/s/{studio.share(did, n)}"}, status_code=201)

    def _shared(request: Request):
        hit = studio.shared(request.path_params["token"])
        v = studio.version(hit[0], hit[1]) if hit else None
        return (hit, v) if v else (None, None)

    def _shared_board(hit) -> tuple[Path | None, dict]:
        """The newest finished board of the shared version: its routed (else placed) SVG and what is left open."""
        for b in studio.boards(hit[0]):
            j = store.read(b["job"]) if b["n"] == hit[1] else None
            if not j or j.get("status") != "done":
                continue
            out = store.dir(b["job"]) / "out"
            svg = next((p for pat in ("*.routed.svg", "*.pcb.svg") for p in sorted(out.glob(pat))), None)
            if svg:
                rep = j.get("summary") or {}
                return svg, {"left": _route_left(rep), "fab": (rep.get("fab") or {}).get("status")}
        return None, {}

    async def shared_page(request: Request):
        from starlette.responses import HTMLResponse
        from hardforge.service.share_page import render
        hit, v = _shared(request)
        if v is None:
            return HTMLResponse("<h1>Link not found</h1><p>It was revoked or never existed.</p>", status_code=404)
        svg, board = _shared_board(hit)
        return HTMLResponse(render(hit[2], v, request.path_params["token"], board if svg else None),
                            headers={"Cache-Control": "private, max-age=300", "X-Robots-Tag": "noindex"})

    async def shared_svg(request: Request):
        hit, v = _shared(request)
        if v is None:
            return JSONResponse({"error": "not found"}, status_code=404)
        try:
            svg = await run_in_threadpool(studio.preview, v["yaml"])
        except EditError as ex:
            return err(ex)
        return FileResponse(svg, media_type="image/svg+xml", headers={"Cache-Control": "private, max-age=86400"})

    async def shared_board_svg(request: Request):
        hit, v = _shared(request)
        svg = _shared_board(hit)[0] if v is not None else None
        if svg is None:
            return JSONResponse({"error": "not found"}, status_code=404)
        return FileResponse(svg, media_type="image/svg+xml", headers={"Cache-Control": "private, max-age=300"})

    async def review_schematic(request: Request):
        """An uploaded KiCad schematic (one .kicad_sch, or a .net netlist exported by any KiCad version; JSON
        {"filename", "schematic"}) through the design checks."""
        if (bad := json_only(request)) is not None:
            return bad
        u, e = user_of(request)
        if e:
            return e
        try:
            body = await request.json()
        except Exception:
            return JSONResponse({"error": "body must be JSON"}, status_code=400)
        text = body.get("schematic") if isinstance(body, dict) else None
        head = text.lstrip()[:20] if isinstance(text, str) else ""
        if not (head.startswith("(kicad_sch") or head.startswith("(export")):
            return JSONResponse({"error": "schematic must be the text of a .kicad_sch file (KiCad 6+) or of a "
                                          "KiCad S-expression netlist (.net)"}, status_code=400)
        suffix = ".net" if head.startswith("(export") else ".kicad_sch"
        if len(text.encode()) > MAX_SCHEMATIC_BYTES:
            return JSONResponse({"error": f"schematic over {MAX_SCHEMATIC_BYTES // 1_000_000} MB"}, status_code=413)
        import tempfile
        from hardforge.eda.sch_review import review

        def run() -> dict:
            with tempfile.TemporaryDirectory() as td:
                sch = Path(td) / f"upload{suffix}"
                sch.write_text(text, encoding="utf-8")
                rep = review(sch, (body.get("mcu_ref") or None), timeout=120)
            rep["source"] = str(body.get("filename") or "upload.kicad_sch")[:120]
            if suffix == ".kicad_sch" and "(sheet " in text:
                rep["note"] = ("this schematic has sub-sheets: only the uploaded sheet was checked; "
                               "run `hardforge check` on the project to review all of it")
            return rep
        try:
            return JSONResponse(await run_in_threadpool(run))
        except Exception as ex:
            return JSONResponse({"error": str(ex)[:500]}, status_code=422)

    async def version_review(request: Request):
        u, did, e = design_of(request)
        if e:
            return e
        v = studio.version(did, int(request.path_params["n"]))
        if v is None:
            return JSONResponse({"error": "no such version"}, status_code=404)
        try:
            rev = await run_in_threadpool(studio.review, v["yaml"])
        except EditError as ex:
            return err(ex)
        return JSONResponse({**rev, "summary": v["summary"]})

    async def version_diff(request: Request):
        """Changes from version `from` (default n − 1) to version n."""
        u, did, e = design_of(request)
        if e:
            return e
        n = int(request.path_params["n"])
        try:
            m = int(request.query_params.get("from", n - 1))
        except ValueError:
            return JSONResponse({"error": "from must be a version number"}, status_code=400)
        a, b = studio.version(did, m), studio.version(did, n)
        if a is None or b is None:
            return JSONResponse({"error": "no such version"}, status_code=404)
        d = await run_in_threadpool(studio_diff, a["yaml"], b["yaml"])
        return JSONResponse({"from": m, "to": n, **d}, headers={"Cache-Control": "private, max-age=86400"})

    def board_view(b: dict) -> dict:
        job = store.read(b["job"]) or {"status": "missing"}
        files = _files(store.dir(b["job"]) / "out") if job.get("status") in ("done", "failed") else []
        summ = job.get("summary") or {}
        return {"n": b["n"], "job": b["job"], "created": b["created"], "status": job.get("status"),
                "started": job.get("started"), "finished": job.get("finished"), "error": job.get("error"),
                "route": (job.get("options") or {}).get("route"), "deep": (job.get("options") or {}).get("deep", False),
                "summary": summ, "files": files}

    async def board_start(request: Request):
        """Place (and route) one version of a design: a board job linked to that version."""
        u, did, e = design_of(request)
        if e:
            return e
        n = int(request.path_params["n"])
        v = studio.version(did, n)
        if v is None:
            return JSONResponse({"error": "no such version"}, status_code=404)
        b, bad = await body_of(request)
        if bad:
            return bad
        route = bool(b.get("route", True))
        deep = route and bool(b.get("deep", True))     # second wave only when the first leaves opens
        # the router varies from run to run: a board left with opens is routed once more and the better kept
        # (3 Dec measurement: small boards left ≤ 1 open in one of two runs); "tries": 1 turns it off
        tries = 1 if not route or b.get("tries") == 1 else 2
        job, bad = enqueue(u, v["yaml"], {"route": route, "deep": deep, "tries": tries, "size": None, "design": did,
                                          "version": n},
                           f"{did} v{n}")
        if bad:
            return bad
        studio.add_board(did, n, job["id"])
        return JSONResponse(board_view({"n": n, "job": job["id"], "created": job["created"]}), status_code=201)

    async def design_delete(request: Request):
        u, did, e = design_of(request)
        if e:
            return e
        for jid in await run_in_threadpool(studio.delete, did):
            store.remove(jid)
        return JSONResponse({"ok": True})

    async def me_delete(request: Request):
        """Delete the account and everything it owns (designs, versions, boards, jobs); password required."""
        if accounts is None:
            return JSONResponse({"error": "no accounts on this server"}, status_code=400)
        u, e = user_of(request)
        if e:
            return e
        body, bad = await body_of(request)
        if bad:
            return bad
        if not accounts.check_password(u["id"], body.get("password", "")):
            return JSONResponse({"error": "wrong password"}, status_code=403)
        for d in studio.designs(u["id"]):
            for jid in await run_in_threadpool(studio.delete, d["id"]):
                store.remove(jid)
        for jid in accounts.delete_user(u["id"]):
            store.remove(jid)
        r = JSONResponse({"ok": True})
        r.delete_cookie(COOKIE)
        return r

    async def boards_list(request: Request):
        u, did, e = design_of(request)
        if e:
            return e
        return JSONResponse({"boards": [board_view(b) for b in studio.boards(did)]})

    app = Starlette(middleware=[Middleware(GZipMiddleware, minimum_size=1024)], routes=[
        Route("/", index),
        Route("/api/health", health),
        Route("/api/register", register, methods=["POST"]),
        Route("/api/login", login, methods=["POST"]),
        Route("/api/logout", logout, methods=["POST"]),
        Route("/api/me", me),
        Route("/api/me", me_delete, methods=["DELETE"]),
        Route("/studio", studio_page),
        Route("/quality", quality_page),
        Route("/library", library_page),
        Route("/api/quality", quality_api),
        Mount("/static", app=_Static(directory=str(Path(__file__).parent / "static")), name="static"),
        Route("/api/blocks", blocks),
        Route("/api/review-schematic", review_schematic, methods=["POST"]),
        Route("/api/examples", examples),
        Route("/api/designs", designs_list, methods=["GET", "POST"]),
        Route("/api/designs/{did}/versions/{n:int}/export/{kind}", version_export),
        Route("/api/designs/{did}", design_get),
        Route("/api/designs/{did}", design_delete, methods=["DELETE"]),
        Route("/api/designs/{did}/versions", version_add, methods=["POST"]),
        Route("/api/designs/{did}/versions/{n:int}", version_get),
        Route("/api/designs/{did}/versions/{n:int}/schematic.svg", schematic_svg),
        Route("/api/designs/{did}/versions/{n:int}/review", version_review),
        Route("/api/designs/{did}/versions/{n:int}/share", version_share, methods=["POST", "DELETE"]),
        Route("/s/{token}", shared_page),
        Route("/s/{token}/schematic.svg", shared_svg),
        Route("/s/{token}/board.svg", shared_board_svg),
        Route("/api/designs/{did}/versions/{n:int}/diff", version_diff),
        Route("/api/designs/{did}/versions/{n:int}/board", board_start, methods=["POST"]),
        Route("/api/designs/{did}/boards", boards_list),
        Route("/api/designs/{did}/edit", design_edit, methods=["POST"]),
        Route("/api/designs/{did}/chat", design_chat, methods=["POST"]),
        Route("/api/jobs", create, methods=["POST"]),
        Route("/api/jobs/{jid}", get),
        Route("/api/jobs/{jid}/files/{path:path}", file),
    ])
    app.state.store, app.state.worker, app.state.accounts, app.state.studio = store, worker, accounts, studio
    if start_worker:
        for job in store.unfinished():           # after a restart: queued jobs run, interrupted ones fail
            if job["status"] == "running":
                job.update(status="failed", error="server restarted while the job was running", finished=time.time())
                store.write(job)
            else:
                worker.submit(job["id"])
        for w in pool:
            w.start()
    if warm:                                     # KiCad libraries into memory: first preview 4 s → 0.4 s
        threading.Thread(target=studio.warm, daemon=True).start()
    return app
