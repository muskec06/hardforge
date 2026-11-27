"""Faz C core blocks: every block compiles, calcs give datasheet-consistent numbers, ERC is clean."""
from pathlib import Path

import pytest

from hardforge import calc
from hardforge.circuit.compiler import compile_design

DATA = Path(__file__).parent / "data"


@pytest.fixture(scope="module")
def wave1():
    return compile_design(DATA / "core_wave1.design.yaml")


def test_wave1_compiles_without_issues(wave1):
    assert [str(i) for i in wave1.issues] == []


def test_wave1_calcs(wave1):
    c = {k: {e["fn"]: e for e in v} for k, v in wave1.calcs.items()}
    assert c["ina"]["shunt.design"]["set"] == {"r_shunt": "120m"}
    assert c["di1"]["opto.input"]["set"] == {"r_in": "2.2k"}
    assert c["buck5"]["buck.inductor"]["result"]["l_std"] == "6.8uH"
    assert c["sw"]["mosfet.lowside"]["warnings"] == []


def test_wave1_netlist(wave1):
    by_net = {n: {(p.ref, p.function) for p in net.nodes} for n, net in wave1.board.nets.items()}
    dir_net = next(v for k, v in by_net.items() if k.endswith("RS485_DIR"))
    funcs = {f for _, f in dir_net}
    assert {"DE", "nRE"} <= funcs


def test_ldo_thermal_warns_on_overload():
    r = calc.run("ldo.thermal", {"vin_max": 5, "vout": 3.3, "iout": 0.5, "theta_ja": 250})
    assert r["warnings"] and r["iout_thermal_max"] == pytest.approx(0.176, rel=0.01)


def test_opto_input_splits_power():
    r = calc.run("opto.input", {"vin_max": 30, "vin_min": 15})
    assert r["r_in"] == 2 * r["r_half"] and r["p_r_each"] < 0.125 and r["i_f_min"] >= 3e-3
