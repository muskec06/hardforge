from pathlib import Path

import pytest

from hardforge.eda.kicad_netlist import load_netlist

ROOT = Path(__file__).resolve().parents[1]
THERMO = ROOT / "examples" / "thermostat"


@pytest.fixture
def thermo_board():
    return load_netlist(THERMO / "hardware" / "thermostat.net")


@pytest.fixture
def thermo_dir():
    return THERMO
