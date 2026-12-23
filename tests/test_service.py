"""Web service job API (MVP core) with a fake runner: no board work, just the contract."""
import shutil
import time
from pathlib import Path

import pytest
from starlette.testclient import TestClient

from hardforge.service.app import create_app

GOOD = open("examples/thermostat/design/thermostat.design.yaml").read()


def fake_runner(design, out, opts):
    (out / "fab").mkdir()
    (out / "fab" / "x-bom.csv").write_text("Comment,Designator\n")
    (out / "secret.txt").write_text("not served")                # suffix not in the list
    return {"status": "ok", "route": opts["route"]}


def _wait(c, jid):
    for _ in range(100):
        j = c.get(f"/api/jobs/{jid}").json()
        if j["status"] in ("done", "failed"):
            return j
        time.sleep(0.05)
    raise AssertionError("job did not finish")


def test_job_lifecycle_and_files(tmp_path):
    c = TestClient(create_app(tmp_path, runner=fake_runner, auth=False, warm=False))
    r = c.post("/api/jobs", json={"design_yaml": GOOD, "route": False})
    assert r.status_code == 201 and r.json()["parts"] > 10
    j = _wait(c, r.json()["id"])
    assert j["status"] == "done" and j["summary"] == {"status": "ok", "route": False}
    assert [f["path"] for f in j["files"]] == ["fab/x-bom.csv"]
    assert c.get(f"/api/jobs/{j['id']}/files/fab/x-bom.csv").text.startswith("Comment")
    assert c.get(f"/api/jobs/{j['id']}/files/../job.json").status_code == 404     # no traversal
    assert c.get(f"/api/jobs/{j['id']}/files/%2e%2e/design.yaml").status_code == 404
    assert c.get("/api/jobs/nope").status_code == 404
    assert c.get("/api/health").json()["ok"]
    assert "HardForge" in c.get("/").text


def test_rejects_bad_input(tmp_path):
    c = TestClient(create_app(tmp_path, runner=fake_runner, start_worker=False, auth=False, warm=False))
    r = c.post("/api/jobs", json={"design_yaml": GOOD.replace("block: ldo_ams1117", "block: ldo_nope")})
    assert r.status_code == 400 and "ldo_nope" in str(r.json()["errors"])
    assert c.post("/api/jobs", json={}).status_code == 400
    assert c.post("/api/jobs", content=b"not json").status_code == 400
    assert c.post("/api/jobs", json={"design_yaml": GOOD, "size": [1, 2, 3]}).status_code == 400


def test_runner_crash_marks_job_failed(tmp_path):
    def boom(design, out, opts):
        raise RuntimeError("kicad-cli missing")
    c = TestClient(create_app(tmp_path, runner=boom, auth=False, warm=False))
    j = _wait(c, c.post("/api/jobs", json={"design_yaml": GOOD}).json()["id"])
    assert j["status"] == "failed" and "kicad-cli missing" in j["error"]


def test_accounts_sessions_ownership_and_quota(tmp_path):
    from hardforge.service import accounts as A
    app = create_app(tmp_path, runner=fake_runner, warm=False)
    c = TestClient(app)
    assert c.post("/api/jobs", json={"design_yaml": GOOD}).status_code == 401           # login first
    assert c.post("/api/register", json={"email": "a@b.co", "password": "short"}).status_code == 400
    assert c.post("/api/register", json={"email": "a@b.co", "password": "longenough"}).status_code == 201
    assert c.post("/api/register", json={"email": "A@b.co", "password": "longenough"}).status_code == 409
    assert c.post("/api/login", json={"email": "a@b.co", "password": "wrongpass"}).status_code == 401
    assert c.post("/api/register", content="email=x", headers={"content-type": "application/x-www-form-urlencoded"}).status_code == 415
    r = c.post("/api/login", json={"email": "a@b.co", "password": "longenough"})
    assert r.status_code == 200 and "hf_session" in r.cookies                         # browser: cookie
    # free plan: no routing, 5 jobs a month
    assert c.post("/api/jobs", json={"design_yaml": GOOD, "route": True}).status_code == 402
    jid = c.post("/api/jobs", json={"design_yaml": GOOD, "route": False}).json()["id"]
    assert _wait(c, jid)["status"] == "done"
    me = c.get("/api/me").json()
    assert me["usage"]["jobs_this_month"] == 1 and me["jobs"][0]["id"] == jid and me["jobs"][0]["name"] == "thermostat"
    for _ in range(4):
        assert c.post("/api/jobs", json={"design_yaml": GOOD, "route": False}).status_code == 201
    assert c.post("/api/jobs", json={"design_yaml": GOOD, "route": False}).status_code == 429
    # another user sees none of it (bearer token, no cookie)
    other = TestClient(app)
    other.post("/api/register", json={"email": "c@d.co", "password": "longenough"})
    tok = other.post("/api/login", json={"email": "c@d.co", "password": "longenough"}).json()["token"]
    other.cookies.clear()
    h = {"Authorization": f"Bearer {tok}"}
    assert other.get(f"/api/jobs/{jid}", headers=h).status_code == 404
    assert other.get(f"/api/jobs/{jid}/files/fab/x-bom.csv", headers=h).status_code == 404
    assert other.get("/api/me", headers=h).json()["jobs"] == []
    # plan upgrade enables routing
    app.state.accounts.set_plan(me["user"]["id"], "pro")
    assert c.post("/api/jobs", json={"design_yaml": GOOD, "route": True}).status_code == 201
    c.post("/api/logout")
    assert c.get("/api/me").status_code == 401
    assert A.PLANS["free"]["route"] is False


def test_natural_language_job_runs_the_architect(tmp_path, monkeypatch):
    """A request job: the (scripted) architect writes the design, then the flow runs on it."""
    from tests.test_architect import GOOD as BM1_YAML, Scripted, _call, _resp, NS
    from hardforge.agent import place_tools
    from hardforge.place import flow
    seen = {}

    def fake_flow(design, **kw):
        seen["design"] = design.read_text()
        return {"status": "ok"}
    monkeypatch.setattr(flow, "run", fake_flow)
    monkeypatch.setattr(place_tools, "_compact", lambda rep: dict(rep))
    client = Scripted([_resp([_call(1, "hf_submit_design", yaml=BM1_YAML)]),
                       _resp([NS(type="text", text="BM1 tasarlandı")], stop="end_turn")])
    c = TestClient(create_app(tmp_path, auth=False, architect_client=client, warm=False))
    assert c.get("/api/health").json()["architect"] is True
    j = _wait(c, c.post("/api/jobs", json={"request": "ESP32 CAN adaptörü", "route": False}).json()["id"])
    assert j["status"] == "done" and j["summary"]["architect"]["summary"] == "BM1 tasarlandı"
    assert "bm1_esp32s3_can" in seen["design"]


def test_request_without_credentials_is_refused(tmp_path, monkeypatch):
    from hardforge.service import app as A
    monkeypatch.setattr(A, "architect_available", lambda: False)
    c = TestClient(create_app(tmp_path, auth=False, start_worker=False, warm=False))
    r = c.post("/api/jobs", json={"request": "bir kart"})
    assert r.status_code == 503 and "API" in r.json()["error"]


def test_studio_board_job_linked_to_a_version(tmp_path):
    app = create_app(tmp_path, runner=fake_runner, warm=False)
    c = TestClient(app)
    c.post("/api/register", json={"email": "b@b.co", "password": "longenough"})
    c.post("/api/login", json={"email": "b@b.co", "password": "longenough"})
    did = c.post("/api/designs", json={"name": "t", "design_yaml": GOOD}).json()["id"]
    assert c.post(f"/api/designs/{did}/versions/1/board", json={"route": True}).status_code == 402    # free plan
    r = c.post(f"/api/designs/{did}/versions/1/board", json={"route": False})
    assert r.status_code == 201 and r.json()["n"] == 1
    _wait(c, r.json()["job"])
    boards = c.get(f"/api/designs/{did}/boards").json()["boards"]
    assert boards[0]["status"] == "done" and boards[0]["route"] is False and boards[0]["deep"] is False
    assert [f["path"] for f in boards[0]["files"]] == ["fab/x-bom.csv"]
    assert c.post(f"/api/designs/{did}/versions/9/board", json={}).status_code == 404
    other = TestClient(app)
    other.post("/api/register", json={"email": "z@z.co", "password": "longenough"})
    other.post("/api/login", json={"email": "z@z.co", "password": "longenough"})
    assert other.get(f"/api/designs/{did}/boards").status_code == 404
    assert other.get(f"/api/jobs/{boards[0]['job']}").status_code == 404


def test_restart_requeues_queued_and_fails_interrupted_jobs(tmp_path):
    from hardforge.service.app import JobStore
    st = JobStore(tmp_path)
    q = st.create(GOOD, {"route": False})
    r = st.create(GOOD, {"route": False})
    r["status"] = "running"
    st.write(r)
    c = TestClient(create_app(tmp_path, runner=fake_runner, auth=False, warm=False))
    assert _wait(c, q["id"])["status"] == "done"
    j = c.get(f"/api/jobs/{r['id']}").json()
    assert j["status"] == "failed" and "restarted" in j["error"]


def _signed_in(tmp_path, email="d@d.co"):
    return _signed_in_to(create_app(tmp_path, runner=fake_runner, warm=False), email)


def _signed_in_to(app, email):
    c = TestClient(app)
    c.post("/api/register", json={"email": email, "password": "longenough"})
    c.post("/api/login", json={"email": email, "password": "longenough"})
    return c


def test_failed_sign_ins_are_throttled(tmp_path):
    from hardforge.service.accounts import LOGIN_MAX, Accounts, AuthError
    a = Accounts(tmp_path / "a.sqlite")
    a.register("t@t.co", "longenough")
    for _ in range(LOGIN_MAX):
        try:
            a.login("t@t.co", "wrong-password", now=1000.0)
        except AuthError as e:
            assert e.status == 401
    try:
        a.login("t@t.co", "longenough", now=1001.0)      # even the right password waits out the window
        raise AssertionError("not throttled")
    except AuthError as e:
        assert e.status == 429
    assert a.login("t@t.co", "longenough", now=1000.0 + 16 * 60)   # window over


def test_delete_design_removes_it(tmp_path):
    c = _signed_in(tmp_path)
    did = c.post("/api/designs", json={"name": "t", "design_yaml": GOOD}).json()["id"]
    assert c.delete(f"/api/designs/{did}").json() == {"ok": True}
    assert c.get(f"/api/designs/{did}").status_code == 404
    other = _signed_in(tmp_path, "e@e.co")
    did2 = c.post("/api/designs", json={"name": "t2", "design_yaml": GOOD}).json()["id"]
    assert other.delete(f"/api/designs/{did2}").status_code == 404       # not the owner


def test_delete_account_needs_the_password_and_removes_everything(tmp_path):
    c = _signed_in(tmp_path)
    did = c.post("/api/designs", json={"name": "t", "design_yaml": GOOD}).json()["id"]
    assert c.request("DELETE", "/api/me", json={"password": "nope"}).status_code == 403
    assert c.request("DELETE", "/api/me", json={"password": "longenough"}).json() == {"ok": True}
    assert c.get("/api/me").status_code == 401
    assert c.post("/api/login", json={"email": "d@d.co", "password": "longenough"}).status_code == 401
    c2 = _signed_in(tmp_path, "d@d.co")                                   # the address is free again
    assert c2.get(f"/api/designs/{did}").status_code == 404


def test_quality_aggregates_board_jobs():
    from hardforge.service import quality

    def job(i, opens, errs, emc=(8, 8), route=True, status="done"):
        return {"id": f"j{i}", "status": status, "created": i, "started": i, "finished": i + 100.0,
                "options": {"route": route, "design": "d", "version": 1},
                "summary": {"status": "ok", "metrics": {"review": "40/40"},
                            "routing": {"unconnected": opens, "errors": errs},
                            "emc": {"passed": emc[0], "total": emc[1]}}}
    q = quality.aggregate([job(1, 0, 0), job(2, 2, 0, (6, 8)), job(3, 1, 1), job(4, 0, 0, route=False),
                           {"id": "j5", "status": "failed", "created": 5}])
    assert q["jobs"] == 5 and q["done"] == 4 and q["failed"] == 1 and q["routed"] == 3 and q["clean"] == 1
    assert q["open_mean"] == 1.0 and q["drc_error_boards"] == 1 and q["emc_pass_share"] == round(22 / 24, 3)
    assert q["route_seconds_median"] == 100.0 and q["last"][0]["id"] == "j5"


def test_quality_endpoint_and_page(tmp_path):
    c = _signed_in(tmp_path)
    q = c.get("/api/quality").json()
    assert q["jobs"] == 0 and "last" in q
    assert c.get("/quality").status_code == 200


def test_library_page_is_public(tmp_path):
    """The block catalogue renders on the server for anyone (no sign-in): every block, its calculations."""
    c = TestClient(create_app(tmp_path, runner=fake_runner, warm=False))
    r = c.get("/library")
    assert r.status_code == 200 and "Block library" in r.text
    assert 'id="buckboost_tps63001"' in r.text and "buckboost.tps6300x" in r.text
    assert "/?req=A%20board%20using%20" in r.text                   # each block starts a request on the home page


def test_best_of_keeps_the_cleaner_run(tmp_path):
    """Two tries: the second run's board replaces the first only when it leaves fewer opens; paths follow."""
    from hardforge.service.app import _best_of
    results = iter([3, 1])

    def run(o):
        o.mkdir(parents=True)
        (o / "b.kicad_pcb").write_text(str(o))
        return {"routing": {"unconnected": next(results), "errors": 0, "pcb": str(o / "b.kicad_pcb")}}
    out = tmp_path / "job"
    rep = _best_of(run, out, 2)
    assert rep["routing"]["unconnected"] == 1 and rep["routing"]["pcb"] == str(out / "b.kicad_pcb")
    assert (out / "b.kicad_pcb").read_text().endswith("job_try2") and sorted(p.name for p in tmp_path.iterdir()) == ["job"]
    clean = _best_of(lambda o: (o.mkdir(), {"routing": {"unconnected": 0, "errors": 0}})[1], tmp_path / "j2", 2)
    assert "tries" not in clean                                  # a clean first board is not routed again


def test_share_link_is_read_only_and_revocable(tmp_path):
    c = _signed_in(tmp_path)
    did = c.post("/api/designs", json={"name": "shared board", "design_yaml": GOOD}).json()["id"]
    url = c.post(f"/api/designs/{did}/versions/1/share", json={}).json()["url"]
    assert c.post(f"/api/designs/{did}/versions/1/share", json={}).json()["url"] == url     # same link again
    other = _signed_in(tmp_path, "f@f.co")
    assert other.post(f"/api/designs/{did}/versions/1/share", json={}).status_code == 404   # only the owner
    anon = TestClient(c.app)
    anon.cookies.clear()
    page = anon.get(url)
    assert page.status_code == 200 and "shared board" in page.text and "read-only" in page.text
    assert c.request("DELETE", f"/api/designs/{did}/versions/1/share").json() == {"revoked": 1}
    assert anon.get(url).status_code == 404


def test_share_page_shows_the_versions_board(tmp_path):
    """Once a board of the shared version is built, the share page shows its picture and what is left open."""
    def runner(design, out, opts):
        out.mkdir(parents=True, exist_ok=True)
        (out / "x.pcb.svg").write_text('<svg xmlns="http://www.w3.org/2000/svg"/>')
        return {"status": "ok", "routing": {"unconnected": 0, "errors": 0}}
    c = TestClient(create_app(tmp_path, runner=runner, warm=False))
    c.post("/api/register", json={"email": "g@g.co", "password": "longenough"})
    c.post("/api/login", json={"email": "g@g.co", "password": "longenough"})
    did = c.post("/api/designs", json={"name": "b", "design_yaml": GOOD}).json()["id"]
    url = c.post(f"/api/designs/{did}/versions/1/share", json={}).json()["url"]
    assert "board.svg" not in c.get(url).text and c.get(url + "/board.svg").status_code == 404
    _wait(c, c.post(f"/api/designs/{did}/versions/1/board", json={"route": False}).json()["job"])
    page = c.get(url).text
    assert "board.svg" in page and "nothing left open" in page
    assert c.get(url + "/board.svg").headers["content-type"].startswith("image/svg")


@pytest.mark.skipif(shutil.which("kicad-cli") is None, reason="kicad-cli not installed")
def test_uploaded_kicad_schematic_is_reviewed(tmp_path):
    """POST /api/review-schematic: the text of a .kicad_sch goes through kicad-cli's netlist and the checks."""
    from hardforge.circuit.compiler import Design, compile_design
    from hardforge.core import yamlio
    from hardforge.eda.kicad_sch import write_schematic
    d = yamlio.load(Path(__file__).parent / "data" / "motor_tvs.design.yaml")
    del d["blocks"]["tvs"]                                       # no local TVS: the 45 V driver sees the input clamp
    write_schematic(compile_design(Design(**d)), tmp_path / "m.kicad_sch")
    c = _signed_in(tmp_path / "srv")
    body = {"filename": "m.kicad_sch", "schematic": (tmp_path / "m.kicad_sch").read_text()}
    r = c.post("/api/review-schematic", json=body)
    assert r.status_code == 200, r.text
    assert "TVS_CLAMP_OVER_RATING" in [f["code"] for f in r.json()["findings"]] and r.json()["source"] == "m.kicad_sch"
    assert c.post("/api/review-schematic", json={"schematic": "name: x"}).status_code == 400
    import subprocess                                             # a netlist exported by KiCad works the same
    subprocess.run(["kicad-cli", "sch", "export", "netlist", "--format", "kicadsexpr", "-o", str(tmp_path / "m.net"),
                    str(tmp_path / "m.kicad_sch")], check=True, capture_output=True)
    r = c.post("/api/review-schematic", json={"filename": "m.net", "schematic": (tmp_path / "m.net").read_text()})
    assert "TVS_CLAMP_OVER_RATING" in [f["code"] for f in r.json()["findings"]]
    newer = body["schematic"].replace("(version ", "(version 2099", 1)        # e.g. a KiCad 10 file on KiCad 9
    newer = newer.replace(newer[newer.index("(version 2099"):].split(")")[0], "(version 20990101", 1)
    r = c.post("/api/review-schematic", json={"schematic": newer})
    assert r.status_code == 422 and "newer KiCad" in r.json()["error"] and "Netlist" in r.json()["error"]
    anon = TestClient(c.app)
    anon.cookies.clear()
    assert anon.post("/api/review-schematic", json=body).status_code == 401


def test_chat_quota_per_plan(tmp_path, monkeypatch):
    """The AI Architect chat costs money per message: the plan's monthly limit stops it before the model runs."""
    import types
    from hardforge.agent import architect
    from hardforge.service import accounts
    runs = []

    def fake(out, msg, **kw):
        runs.append(msg)
        return types.SimpleNamespace(status="failed", summary="", turns=1, checks=0, proposals=[], usage={}, error="x"), "m"
    monkeypatch.setattr(architect, "run_service", fake)
    monkeypatch.setitem(accounts.PLANS["free"], "chats_per_month", 2)
    app = create_app(tmp_path, runner=fake_runner, architect_client=object(), warm=False)
    c = TestClient(app)
    cred = {"email": "q@q.co", "password": "password1"}
    c.post("/api/register", json=cred)
    c.post("/api/login", json=cred)
    did = c.post("/api/designs", json={"name": "d"}).json()["id"]
    url = f"/api/designs/{did}/chat"
    assert c.post(url, json={"message": ""}).status_code == 400                 # a rejected message is not counted
    assert [c.post(url, json={"message": "hi"}).status_code for _ in range(2)] == [422, 422]
    assert c.post(url, json={"message": "hi"}).status_code == 429
    assert c.post(url + "?stream=1", json={"message": "hi"}).status_code == 429
    assert len(runs) == 2
    assert c.get("/api/me").json()["usage"]["chats_this_month"] == 2


def test_server_wide_daily_architect_cap(tmp_path, monkeypatch):
    """Fresh accounts start with a fresh quota; the server's own cap still bounds the model bill."""
    import types
    from hardforge.agent import architect
    from hardforge.service.accounts import Accounts
    runs = []

    def fake(out, msg, **kw):
        runs.append(msg)
        return types.SimpleNamespace(status="failed", summary="", turns=1, checks=0, proposals=[], usage={}, error="x"), "m"
    monkeypatch.setattr(architect, "run_service", fake)
    monkeypatch.setenv("HF_ARCHITECT_DAILY", "4")
    app = create_app(tmp_path, runner=fake_runner, architect_client=object(), warm=False)

    def chat(c):
        did = c.post("/api/designs", json={"name": "d"}).json()["id"]
        return c.post(f"/api/designs/{did}/chat", json={"message": "hi"}).status_code
    c = _signed_in_to(app, "a@a.co")
    assert chat(c) == 422
    assert c.request("DELETE", "/api/me", json={"password": "longenough"}).json() == {"ok": True}
    c = _signed_in_to(app, "a@a.co")                             # reopened: own quota is new, the server's is not
    assert c.get("/api/me").json()["usage"]["chats_this_month"] == 0
    assert c.post("/api/jobs", json={"request": "a board", "route": False}).status_code == 201    # a paid run too
    assert chat(c) == 503 and c.get("/api/me").json()["usage"]["chats_this_month"] == 0           # free half used up
    assert c.post("/api/jobs", json={"request": "a board", "route": False}).status_code == 503
    assert c.post("/api/jobs", json={"design_yaml": GOOD, "route": False}).status_code == 201     # no model: not capped
    pro = _signed_in_to(app, "p@p.co")
    acc = Accounts(tmp_path / "accounts.sqlite")
    acc.set_plan(pro.get("/api/me").json()["user"]["id"], "pro")
    assert [chat(pro) for _ in range(3)] == [422, 422, 503] and len(runs) == 3
    acc.db.execute("UPDATE model_runs SET created = created - 86401")
    acc.db.commit()
    assert chat(c) == 422                                        # the window moves on


def test_malformed_account_requests_are_400(tmp_path):
    c = TestClient(create_app(tmp_path, runner=fake_runner, warm=False), raise_server_exceptions=False)
    for path in ("/api/register", "/api/login"):
        assert c.post(path, json=[1]).status_code == 400
        assert c.post(path, json={"email": "a@a.co", "password": 12345678}).status_code == 400
        assert c.post(path, content="{", headers={"content-type": "application/json"}).status_code == 400
    c = TestClient(create_app(tmp_path / "local", runner=fake_runner, auth=False, warm=False), raise_server_exceptions=False)
    assert c.post("/api/register", json={}).status_code == 400
