"""Web service job API (MVP core) with a fake runner: no board work, just the contract."""
import time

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
    c = TestClient(create_app(tmp_path, runner=fake_runner))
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
    c = TestClient(create_app(tmp_path, runner=fake_runner, start_worker=False))
    r = c.post("/api/jobs", json={"design_yaml": GOOD.replace("block: ldo_ams1117", "block: ldo_nope")})
    assert r.status_code == 400 and "ldo_nope" in str(r.json()["errors"])
    assert c.post("/api/jobs", json={}).status_code == 400
    assert c.post("/api/jobs", content=b"not json").status_code == 400
    assert c.post("/api/jobs", json={"design_yaml": GOOD, "size": [1, 2, 3]}).status_code == 400


def test_runner_crash_marks_job_failed(tmp_path):
    def boom(design, out, opts):
        raise RuntimeError("kicad-cli missing")
    c = TestClient(create_app(tmp_path, runner=boom))
    j = _wait(c, c.post("/api/jobs", json={"design_yaml": GOOD}).json()["id"])
    assert j["status"] == "failed" and "kicad-cli missing" in j["error"]
