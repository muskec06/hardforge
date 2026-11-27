"""Draft-block gate (Faz C): every curated block passes; typical drafting mistakes are caught."""
from pathlib import Path

import pytest

from hardforge.agent.blockcheck import check_block

BLOCKS = Path(__file__).parents[1] / "hardforge" / "library" / "blocks"


@pytest.mark.parametrize("name", sorted(p.stem for p in BLOCKS.glob("*.yaml")))
def test_curated_blocks_pass(name):
    r = check_block((BLOCKS / f"{name}.yaml").read_text(), erc=False)
    assert r["ok"], [c for c in r["checks"] if not c["ok"]]


def test_catches_wrong_pins_and_bad_catalog_entry():
    bad = (BLOCKS / "bme280_i2c.yaml").read_text().replace("U.SDO", "U.SDOX").replace("name: bme280_i2c", "name: bme_x")
    parts = """BME280_X:
  symbol: Sensor:BME280
  footprint: Package_LGA:Bosch_LGA-8_2.5x2.5mm_P0.65mm_ClockwisePinNumbering
  prefix: U
  pins: ["1 GND power_in", "2 CS input"]
"""
    r = check_block(bad, parts, erc=False)
    by = {c["check"]: c for c in r["checks"]}
    assert not r["ok"] and r["new_parts"] == ["BME280_X"]
    assert "CSB" in by["part BME280_X"]["detail"] and "SDOX" in by["compile"]["detail"]


def test_schema_error_and_missing_decoupling_warning():
    assert check_block("name: x\nports: 5\n", erc=False)["checks"][0]["check"] == "schema"
    y = """name: bare_ldo
ports: {VIN: power_in, VOUT: power_out, GND: ground}
parts: {U: {part: AP2112K-3.3}}
nets: {VIN: [U.VIN, U.EN], VOUT: [U.VOUT], GND: [U.GND]}
"""
    r = check_block(y, erc=False)
    assert r["ok"] and r["warnings"] == 1
    assert next(c for c in r["checks"] if c["check"] == "decoupling VIN")["ok"] is False
