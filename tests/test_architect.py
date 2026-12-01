"""M1.5 AI Architect loop with a scripted client (no API key needed)."""
from types import SimpleNamespace as NS

import yaml

from hardforge.agent.architect import TOOLS, Architect

GOOD = open("examples/bm1_esp32s3_can/design/bm1.design.yaml").read()
BAD = GOOD.replace("block: buck_lmr36510", "block: buck_lmr9999")


def _resp(content, stop="tool_use"):
    return NS(content=content, stop_reason=stop,
              usage=NS(input_tokens=10, output_tokens=5, cache_read_input_tokens=0))


def _call(i, tool, **inp):
    return NS(type="tool_use", id=f"t{i}", name=tool, input=inp)


class Scripted:
    """Replays responses; records each request so the test can see the tool results."""
    def __init__(self, responses):
        self.responses, self.requests = list(responses), []
        self.beta = NS(messages=NS(create=self.create))

    def create(self, **kw):
        self.requests.append({**kw, "messages": list(kw["messages"])})   # snapshot: the loop appends
        return self.responses.pop(0)


def test_loop_checks_repairs_and_gates_submission(tmp_path):
    first = _resp([_call(1, "hf_list_blocks"), _call(2, "hf_block_info", name="buck_lmr36510")])
    first_content = first.content
    client = Scripted([
        first,
        _resp([_call(3, "hf_submit_design", yaml=BAD)]),            # refused: does not compile
        _resp([_call(4, "hf_check_design", yaml=GOOD)]),
        _resp([_call(5, "hf_submit_design", yaml=GOOD)]),
        _resp([NS(type="text", text="BM1: buck 3.3 V 1 A; assumed 12 V battery.")], stop="end_turn"),
    ])
    out = tmp_path / "x.design.yaml"
    res = Architect(out, client=client).run("ESP32-S3 CAN adapter for a car")
    assert res.status == "ok" and res.design_path == str(out) and res.turns == 5 and res.checks == 3
    assert yaml.safe_load(out.read_text())["name"] == "bm1_esp32s3_can"
    assert "assumed 12 V" in res.summary
    # the refused submission came back as a tool error naming the unknown block
    refused = client.requests[2]["messages"][-1]["content"][0]
    assert refused["is_error"] and "buck_lmr9999" in refused["content"]
    # request shape: tools strict, adaptive thinking, server-side fallbacks, cached system prompt
    kw = client.requests[0]
    assert kw["model"] == "claude-opus-5-5" and kw["thinking"] == {"type": "adaptive"}
    assert kw["fallbacks"] == "default" and kw["system"][0]["cache_control"] == {"type": "ephemeral"}
    assert all(t["strict"] and not t["input_schema"]["additionalProperties"] for t in TOOLS)
    # history is append-only: the assistant turn goes back unchanged (thinking blocks included)
    assert client.requests[1]["messages"][1]["content"] is first_content


def test_finishing_without_a_valid_design_fails(tmp_path):
    client = Scripted([_resp([NS(type="text", text="done")], stop="end_turn")])
    res = Architect(tmp_path / "x.design.yaml", client=client).run("anything")
    assert res.status == "failed" and "without submitting" in res.error and not (tmp_path / "x.design.yaml").exists()


def test_refusal_and_block_proposal(tmp_path):
    blk = "name: hx711_loadcell\ntitle: HX711\nports: {VDD: power_in, GND: ground}\nparts: {}\n"
    client = Scripted([
        _resp([_call(1, "hf_propose_block", yaml=blk, why="no load-cell ADC block")]),
        _resp([], stop="refusal"),
    ])
    a = Architect(tmp_path / "x.design.yaml", client=client)
    res = a.run("scale")
    assert res.status == "failed" and "declined" in res.error
    assert res.proposals and (tmp_path / "proposed_blocks" / "hx711_loadcell.yaml").exists()


def test_eval_scores_a_scripted_run(tmp_path):
    from hardforge.agent import evals
    client = Scripted([
        _resp([_call(1, "hf_submit_design", yaml=GOOD)]),
        _resp([NS(type="text", text="done")], stop="end_turn"),
    ])
    rep = evals.run(tmp_path, only=["can_node_12v"], client=client)
    c = rep["cases"][0]
    assert c["id"] == "can_node_12v" and c["status"] == "ok" and c["score"] == 1.0 and not c["failed"]
    # the reference designs meet their own cases; forbidden blocks and missing proposals are caught
    cases = {x["id"]: x for x in evals.load_cases()}
    thermo = open("examples/thermostat/design/thermostat.design.yaml").read()
    assert all(r["ok"] for r in evals.check(thermo, cases["thermostat"]["expect"], []))
    r = {x["check"]: x["ok"] for x in evals.check(GOOD, cases["out_of_library"]["expect"], [])}
    assert r["block proposal"] is False
    for cid, ex in (("industrial_gateway", "gateway"), ("rp2040_logger", "rp2040_logger")):
        ref = open(f"hardforge/library/examples/{ex}.design.yaml").read()
        assert [r["check"] for r in evals.check(ref, cases[cid]["expect"], []) if not r["ok"]] == [], cid
    ref = open("tests/data/analog_datalogger.design.yaml").read()
    assert [r["check"] for r in evals.check(ref, cases["analog_datalogger"]["expect"], []) if not r["ok"]] == []
    assert not evals.check(ref.replace("layers: 4", "layers: 2"), cases["analog_datalogger"]["expect"], [])[-1]["ok"]


def test_packaged_example_matches_the_repo_example():
    """The system prompt's example ships inside the package; keep it equal to examples/."""
    from hardforge.agent.architect import _example
    assert _example() == open("examples/bm1_esp32s3_can/design/bm1.design.yaml").read() != ""

    import pathlib
    pkg = pathlib.Path("hardforge/library/examples/thermostat.design.yaml").read_text()
    assert pkg == open("examples/thermostat/design/thermostat.design.yaml").read()


THERMO = open("examples/thermostat/design/thermostat.design.yaml").read()


def test_design_rule_errors_refuse_a_submission(tmp_path):
    """A net named like an I2C clock on a pin without I2C is a PIN_MUX error: compiles, but is refused."""
    from hardforge.agent.architect import _compile
    bad = THERMO.replace("RELAY_CTRL: [mcu.PA5", "RELAY_SCL: [mcu.PA8")
    _, rep = _compile(bad)
    assert rep["ok"] and "PIN_MUX" in [c["code"] for c in rep["check_errors"]]
    client = Scripted([_resp([_call(1, "hf_submit_design", yaml=bad)]),
                       _resp([NS(type="text", text="gave up")], stop="end_turn")])
    res = Architect(tmp_path / "x.design.yaml", client=client).run("thermostat")
    refused = client.requests[1]["messages"][-1]["content"][0]
    assert res.status == "failed" and refused["is_error"] and "PIN_MUX" in refused["content"]


def test_net_name_variants_do_not_raise_false_pin_mux():
    from hardforge.agent.architect import _compile
    from hardforge.eda.pinmap import _serves
    renamed = THERMO.replace("SWDIO:      [", "SWD_IO:     [").replace("SWCLK:      [", "SWD_CLK:    [")
    assert _compile(THERMO.replace("SWDIO:      [", "SWD:        ["))[1]["check_errors"] == []
    assert _compile(renamed)[1]["check_errors"] == []
    assert _compile(THERMO)[1]["check_errors"] == []
    assert _serves("FDCAN1_RX", "CAN", "_RX") and _serves("UART0_TX", "USART", "_TX")
    assert _serves("LPUART1_TX", "USART", "_TX") and not _serves("SPI1_RX", "USART", "_TX")


def test_eval_same_net_and_distinct_checks():
    from hardforge.agent.evals import check
    exp = {"same_net": [["ldo_ams1117|ldo_ap2112k.VOUT", "stm32f103c8_min.VDD"], ["ldo_ams1117.VIN", "tmp102_i2c.VCC"]],
           "distinct": {"tmp102_i2c": "addr_strap"}}
    res = {c["check"]: c["ok"] for c in check(THERMO, exp, [])}
    assert res["same net ldo_ams1117|ldo_ap2112k.VOUT ~ stm32f103c8_min.VDD"]
    assert not res["same net ldo_ams1117.VIN ~ tmp102_i2c.VCC"]        # 5 V vs 3.3 V
    assert not res["tmp102_i2c.addr_strap distinct"]                    # a single sensor is not "distinct"


def test_frequency_and_capacitance_params_need_their_unit():
    from hardforge.agent.architect import _compile
    good = THERMO.replace("  load:   {block: terminal_3pin}",
                          "  load:   {block: terminal_3pin}\n  xtal:   {block: crystal_hse, params: {freq: 8MHz}, "
                          "ports: {XIN: OSC_IN, XOUT: OSC_OUT, GND: GND}}").replace(
        "connections:\n", "connections:\n  OSC_IN:     [mcu.PD0, xtal.XIN]\n  OSC_OUT:    [mcu.PD1, xtal.XOUT]\n")
    assert _compile(good)[1]["ok"]
    for bad in ("8", "8m", "8 kHz pF"):
        rep = _compile(good.replace("freq: 8MHz", f"freq: '{bad}'"))[1]
        assert not rep["ok"] and "needs a unit in Hz" in rep["errors"][0]["message"], bad
    assert _compile(good.replace("freq: 8MHz", "freq: 12 MHz"))[1]["ok"]


def test_score_dir_and_architect_tool_cli(tmp_path, capsys):
    """An agent writes designs through `hardforge architect-tool`; `architect-eval --score-only` scores them."""
    from hardforge.agent.evals import score_dir
    from hardforge.cli import main
    out = tmp_path / "thermostat" / "thermostat.design.yaml"
    assert main(["architect-tool", "submit", "examples/thermostat/design/thermostat.design.yaml",
                 "--out", str(out)]) == 0 and out.exists()
    assert main(["architect-tool", "info", "tmp102_i2c"]) == 0 and "addr_strap" in capsys.readouterr().out
    rep = score_dir(tmp_path, only=["thermostat", "mounting_holes"])
    assert [(c["id"], c["passed"] == c["total"]) for c in rep["cases"]] == [("thermostat", True), ("mounting_holes", False)]


def test_same_function_on_two_nets_reports_both_pins(tmp_path):
    from hardforge.circuit.compiler import compile_design
    f = tmp_path / "d.yaml"
    f.write_text("name: d\nblocks:\n  mcu: {block: esp32c3_module, ports: {VDD: +3V3, GND: GND}}\n"
                 "  acc: {block: lis3dh_i2c, params: {pullups: true}, ports: {VDD: +3V3, GND: GND}}\n"
                 "connections:\n  I2C_SCL: [mcu.@I2C, acc.SCL]\n  I2C_SDA: [mcu.@I2C, acc.SDA]\n")
    pa = compile_design(f).pin_assignments
    assert len(pa) == 2 and len(set(pa.values())) == 2, pa


def test_level_shifter_pullups_count_for_i2c():
    """TXS0102 has 10 kΩ pull-ups on every I/O: no I2C_NO_PULLUP on the shifted bus."""
    from hardforge.agent.architect import _compile
    d = ("name: b\nblocks:\n  usb: {block: usb_c_device, ports: {VBUS: +5V, GND: GND}}\n"
         "  reg: {block: ldo_ap2112k, ports: {VIN: +5V, VOUT: +3V3, GND: GND}}\n"
         "  mcu: {block: esp32c6_module, ports: {VDD: +3V3, GND: GND}}\n"
         "  ls:  {block: level_shift_txs0102, ports: {VCCA: +3V3, VCCB: +5V, GND: GND}}\n"
         "  ext: {block: terminal_3pin_lv, ports: {P1: EXT_SCL, P2: EXT_SDA, P3: GND}}\n"
         "connections:\n  MCU_SCL: [mcu.@I2C, ls.A1]\n  MCU_SDA: [mcu.@I2C, ls.A2]\n"
         "  USB_DP: [mcu.@USB_DP, usb.DP]\n  USB_DN: [mcu.@USB_DN, usb.DN]\n"
         "  EXT_SCL: [ls.B1]\n  EXT_SDA: [ls.B2]\n")
    rep = _compile(d)[1]
    assert rep["ok"] and not [c for c in rep["check_errors"] if c["code"] == "I2C_NO_PULLUP"], rep


def test_block_info_lists_internal_nets_kept_as_ports():
    """stm32g431_min keeps NRST (PG10 + 100 nF) reachable as mcu.NRST: block info must say so."""
    from hardforge.agent.architect import _block_info
    info = _block_info("stm32g431_min")
    assert "NRST" in info["exposed_nets"] and "NRST" in info["exposed_pins"]
