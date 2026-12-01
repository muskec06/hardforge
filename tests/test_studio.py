"""AI schematic studio API (docs/STUDIO.md): versions, graph edits, fast preview, review, architect edit mode."""
import pytest
from starlette.testclient import TestClient

from hardforge.eda import kicad_cli
from hardforge.service.app import create_app
from hardforge.service.studio import apply_ops, diff, graph

THERMO = open("examples/thermostat/design/thermostat.design.yaml").read()
needs_cli = pytest.mark.skipif(not kicad_cli.available(), reason="kicad-cli not installed")


def _login(c, email="s@t.co"):
    c.post("/api/register", json={"email": email, "password": "longenough"})
    c.post("/api/login", json={"email": email, "password": "longenough"})


def test_graph_and_ops_are_pure_yaml_transforms():
    g = graph(THERMO)
    assert {n["id"] for n in g["nodes"]} >= {"mcu", "temp", "heater"}
    scl = next(e for e in g["edges"] if e["net"] == "I2C1_SCL")
    assert scl["endpoints"] == ["mcu.@I2C1_SCL", "temp.SCL"]
    gnd = next(e for e in g["edges"] if e["net"] == "GND")          # from the blocks' ports maps
    assert len(gnd["endpoints"]) >= 6
    y = apply_ops(THERMO, [{"op": "rename_net", "from": "STATUS_LED", "to": "LED_RUN"},
                           {"op": "remove_block", "id": "dbg"}])
    g2 = graph(y)
    assert "dbg" not in {n["id"] for n in g2["nodes"]}
    assert any(e["net"] == "LED_RUN" for e in g2["edges"]) and not any(e["net"] == "UART2_TX" for e in g2["edges"])


def test_wire_moves_a_port_and_diff_reports_it():
    y = apply_ops(THERMO, [{"op": "wire", "id": "led", "port": "CTRL", "net": "LED2"},
                           {"op": "wire", "id": "mcu", "port": "PB12", "net": "LED2"},
                           {"op": "set_param", "id": "led", "key": "r", "value": "2.2k"}])
    edges = {e["net"]: e["endpoints"] for e in graph(y)["edges"]}
    assert edges["LED2"] == ["led.CTRL", "mcu.PB12"] and "led.CTRL" not in edges.get("STATUS_LED", [])
    d = diff(THERMO, y)
    assert {"id": "led", "key": "r", "from": "1k", "to": "2.2k"} in d["params"]
    assert next(n for n in d["nets"] if n["net"] == "LED2")["status"] == "new"
    assert [c["to"] for c in d["parts"]["changed"]] == ["2.2k"] and not d["empty"]
    assert diff(THERMO, THERMO)["empty"]


def test_set_board_layers_and_size():
    import yaml
    from hardforge.service.studio import EditError
    y = apply_ops(THERMO, [{"op": "set_board", "layers": 4, "size": [60, 40]}])
    b = yaml.safe_load(y)["board"]
    assert b["layers"] == 4 and b["size"] == [60, 40]
    d = diff(THERMO, y)
    assert {"key": "layers", "from": None, "to": 4} in d["board"] and not d["empty"]
    assert "size" not in (yaml.safe_load(apply_ops(y, [{"op": "set_board", "size": None}]))["board"])
    for bad in ({"layers": 6}, {"size": [5, 5]}, {"color": "red"}):
        with pytest.raises(EditError):
            apply_ops(THERMO, [{"op": "set_board", **bad}])


def test_set_board_fab_profile_follows_layers():
    import yaml
    from hardforge.circuit.compiler import BoardIntent
    from hardforge.service.studio import EditError
    y = apply_ops(THERMO, [{"op": "set_board", "fab": "sierra_2layer"}])
    assert yaml.safe_load(y)["board"]["fab"] == "sierra_2layer"
    b = yaml.safe_load(apply_ops(y, [{"op": "set_board", "layers": 4}]))["board"]
    assert b["fab"] == "sierra_4layer" and b["layers"] == 4          # same fab, other layer count
    assert yaml.safe_load(apply_ops(THERMO, [{"op": "set_board", "fab": "jlcpcb_4layer"}]))["board"]["layers"] == 4
    with pytest.raises(EditError):
        apply_ops(THERMO, [{"op": "set_board", "fab": "acme_9layer"}])
    assert BoardIntent(layers=4, fab="sierra_2layer").fab == "sierra_4layer"
    assert BoardIntent(layers=4).fab == "jlcpcb_4layer"


@needs_cli
def test_studio_versions_edits_preview_review(tmp_path):
    c = TestClient(create_app(tmp_path, start_worker=False, warm=False))
    _login(c)
    d = c.post("/api/designs", json={"name": "termostat", "design_yaml": THERMO}).json()
    assert d["version"] == 1
    did = d["id"]
    v = c.post(f"/api/designs/{did}/edit", json={"note": "LED 2.2k", "ops": [
        {"op": "set_param", "id": "led", "key": "r", "value": "2.2k"}]}).json()
    assert v["n"] == 2 and v["source"] == "graph_edit"
    bad = c.post(f"/api/designs/{did}/edit", json={"ops": [{"op": "set_param", "id": "ldo", "key": "vout", "value": "2.5"}]})
    assert bad.status_code == 400 and "vout" in bad.json()["errors"][0]["path"]       # refused, not stored
    info = c.get(f"/api/designs/{did}").json()
    assert [x["n"] for x in info["versions"]] == [1, 2] and info["latest"]["graph"]["nodes"]
    svg = c.get(f"/api/designs/{did}/versions/2/schematic.svg")
    assert svg.status_code == 200 and svg.headers["content-type"].startswith("image/svg") and b"<svg" in svg.content[:500]
    rev = c.get(f"/api/designs/{did}/versions/2/review").json()
    assert rev["erc"]["errors"] == 0 and rev["summary"]["parts"] > 10
    assert any(x["fn"] == "led.current" for x in rev["summary"]["calcs"])
    for kind, magic in (("kicad", b"PK"), ("pdf", b"%PDF"), ("bom", b'"Refs"')):
        r = c.get(f"/api/designs/{did}/versions/2/export/{kind}")
        assert r.status_code == 200 and r.content.startswith(magic), kind
    assert c.get(f"/api/designs/{did}/versions/2/export/exe").status_code == 404
    dd = c.get(f"/api/designs/{did}/versions/2/diff").json()
    assert dd["from"] == 1 and dd["params"] == [{"id": "led", "key": "r", "from": "1k", "to": "2.2k"}]
    pal = c.get("/api/blocks").json()["blocks"]
    assert len(pal) >= 17 and {"name", "title", "ports", "params"} <= set(pal[0])
    # undo = an old version saved again as a new one
    old = c.get(f"/api/designs/{did}/versions/1").json()["yaml"]
    assert c.post(f"/api/designs/{did}/versions", json={"design_yaml": old, "note": "geri al"}).json()["n"] == 3
    # another user sees nothing
    other = TestClient(c.app)
    _login(other, "x@y.co")
    assert other.get(f"/api/designs/{did}").status_code == 404
    assert other.get(f"/api/designs/{did}/versions/1/schematic.svg").status_code == 404
    assert other.get("/api/designs").json()["designs"] == []


def test_chat_runs_the_architect_in_edit_mode(tmp_path):
    from tests.test_architect import NS, Scripted, _call, _resp
    edited = THERMO.replace('params: {vout: "3.3"}', 'params: {vout: "5.0"}')
    client = Scripted([_resp([_call(1, "hf_submit_design", yaml=edited)]),
                       _resp([NS(type="text", text="LDO çıkışı 5.0 V yapıldı")], stop="end_turn")])
    c = TestClient(create_app(tmp_path, start_worker=False, warm=False, architect_client=client))
    _login(c)
    did = c.post("/api/designs", json={"name": "t", "design_yaml": THERMO}).json()["id"]
    r = c.post(f"/api/designs/{did}/chat", json={"message": "LDO 5 V olsun"})
    assert r.status_code == 201, r.json()
    j = r.json()
    assert j["architect"]["summary"].startswith("LDO") and j["version"]["n"] == 2 and j["version"]["source"] == "architect"
    first = client.requests[0]["messages"][0]["content"]
    assert "Current design:" in first and "Change request: LDO 5 V olsun" in first      # edit mode, not from scratch


def test_chat_streams_architect_steps(tmp_path):
    import json
    from tests.test_architect import NS, Scripted, _call, _resp
    edited = THERMO.replace('params: {vout: "3.3"}', 'params: {vout: "5.0"}')
    client = Scripted([_resp([NS(type="text", text="Önce denetliyorum."), _call(1, "hf_check_design", yaml=edited)]),
                       _resp([_call(2, "hf_submit_design", yaml=edited)]),
                       _resp([NS(type="text", text="Tamam")], stop="end_turn")])
    c = TestClient(create_app(tmp_path, start_worker=False, warm=False, architect_client=client))
    _login(c)
    did = c.post("/api/designs", json={"name": "t", "design_yaml": THERMO}).json()["id"]
    r = c.post(f"/api/designs/{did}/chat?stream=1", json={"message": "LDO 5 V olsun"})
    assert r.headers["content-type"].startswith("application/x-ndjson")
    evs = [json.loads(line) for line in r.text.splitlines() if line.strip()]
    assert [e["type"] for e in evs] == ["text", "tool", "tool", "done"]
    assert evs[1]["tool"] == "hf_check_design" and evs[1]["ok"] is True and evs[1]["parts"] > 10
    assert evs[-1]["status"] == 201 and evs[-1]["version"]["n"] == 2


def test_chat_without_credentials(tmp_path, monkeypatch):
    from hardforge.service import app as A
    monkeypatch.setattr(A, "architect_available", lambda: False)
    c = TestClient(create_app(tmp_path, start_worker=False, warm=False))
    _login(c)
    did = c.post("/api/designs", json={"name": "t", "design_yaml": THERMO}).json()["id"]
    assert c.post(f"/api/designs/{did}/chat", json={"message": "x"}).status_code == 503


def test_studio_page_and_bundled_libraries(tmp_path):
    c = TestClient(create_app(tmp_path, start_worker=False, warm=False))
    page = c.get("/studio").text
    assert "HardForge" in page and "/static/vendor/cytoscape-3.30.2.min.js" in page and "cdnjs" not in page
    js = c.get("/static/vendor/svg-pan-zoom-3.6.1.min.js", headers={"Accept-Encoding": "gzip"})
    assert js.status_code == 200 and "immutable" in js.headers["cache-control"]
    assert js.headers.get("content-encoding") == "gzip"
    ex = c.get("/api/examples").json()["examples"]
    assert {e["name"] for e in ex} >= {"bm1_esp32s3_can", "thermostat"}


def test_preview_cache_is_bounded(tmp_path):
    import os
    import time
    from hardforge.service.studio import Studio
    st = Studio(tmp_path)
    st.CACHE_MAX = 3
    for i in range(5):
        d = st.cache / f"e{i}"
        d.mkdir(parents=True)
        os.utime(d, (time.time() - 100 + i, time.time() - 100 + i))
    assert st._prune() == 2
    assert sorted(p.name for p in st.cache.iterdir()) == ["e2", "e3", "e4"]
