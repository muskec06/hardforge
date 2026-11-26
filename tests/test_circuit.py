import pytest

from hardforge.circuit.compiler import Design, compile_design
from hardforge.core import yamlio
from hardforge.eda.checks import run_checks
from hardforge.eda.kicad_export import to_kicad_xml
from hardforge.eda.kicad_netlist import _parse_xml
from hardforge.eda.pinmap import build_pinmap, render_header


@pytest.fixture
def design(thermo_dir):
    return Design.load(thermo_dir / "design" / "thermostat.design.yaml")


def errors(cd):
    return [(i.path, i.message) for i in cd.issues if i.severity == "error"]


def mutate(design, fn):
    d = design.model_copy(deep=True)
    fn(d)
    return compile_design(d)


# ------------------------------------------------------------------ happy path
def test_thermostat_design_compiles_clean(design):
    cd = compile_design(design)
    assert cd.ok, errors(cd)
    assert len(cd.board.components) == 24
    assert run_checks(cd.board) == []
    assert cd.pin_assignments["mcu.@I2C1_SCL"] == "PB6"
    assert cd.pin_assignments["mcu.@USART2_TX"] == "PA2"
    assert cd.no_connects == ["U3.3"]          # TMP102 ALERT flagged NC, not left floating


def test_matches_hand_drawn_netlist_on_mcu_signals(design, thermo_board):
    """Block-generated design must wire the MCU exactly like the hand-drawn schematic."""
    cd = compile_design(design)

    def mcu_signals(board, ref):
        return {n.function: net.short for net in board.nets.values() for n in net.nodes
                if n.ref == ref and not (net.is_power or net.is_ground) and len(net.nodes) > 1}

    gen = mcu_signals(cd.board, cd.refs_of("mcu")[0])
    hand = mcu_signals(thermo_board, "U1")
    hand.pop("BOOT0", None)
    gen.pop("BOOT0", None)
    assert gen == hand


def test_kicad_xml_roundtrip(design):
    cd = compile_design(design)
    back = _parse_xml(to_kicad_xml(cd.board))
    assert set(back.components) == set(cd.board.components)
    topo = lambda b: {n: sorted(x.key for x in net.nodes) for n, net in b.nets.items()}
    assert topo(back) == topo(cd.board)
    assert back.components["U2"].fields["MPN"] == "STM32F103C8T6"
    assert back.components["U2"].lib_part == "STM32F103C8Tx"


def test_pinmap_and_header_from_generated_design(design):
    cd = compile_design(design)
    pm = build_pinmap(cd.board)
    assert [(d.part, d.address, d.bus) for d in pm.devices] == [("tmp102", 0x48, "I2C1")]
    assert "PIN_RELAY_CTRL" in render_header(pm)


def test_address_strap_param_changes_address(design):
    cd = mutate(design, lambda d: d.blocks["temp"].params.update(addr_strap="VCC"))
    assert cd.ok
    assert build_pinmap(cd.board).devices[0].address == 0x49


def test_disabling_pullups_is_caught_by_checks(design):
    cd = mutate(design, lambda d: d.blocks["temp"].params.update(pullups=False))
    assert cd.ok
    assert {f.code for f in run_checks(cd.board)} == {"I2C_NO_PULLUP"}


# ------------------------------------------------------------------ errors are structured & actionable
def test_unknown_block(design):
    cd = mutate(design, lambda d: setattr(d.blocks["led"], "block", "status_ledd"))
    (path, msg), = errors(cd)
    assert path == "blocks.led.block" and "status_led" in msg      # lists available blocks


def test_bad_param_choice(design):
    cd = mutate(design, lambda d: d.blocks["ldo"].params.update(vout="2.5"))
    assert errors(cd) == [("blocks.ldo.params.vout", "'2.5' not in ['3.3', '5.0']")]


def test_unknown_param_and_port(design):
    def f(d):
        d.blocks["ldo"].params["vdrop"] = "1V"
        d.connections["X"] = ["led.PWM"]
    paths = [p for p, _ in errors(mutate(design, f))]
    assert paths == ["blocks.ldo.params.vdrop", "connections.X[0]"]


def test_required_port_unbound(design):
    cd = mutate(design, lambda d: d.connections.pop("RELAY_CTRL"))
    assert any("required port 'CTRL'" in m for _, m in errors(cd))


def test_function_pins_exhausted(design):
    # STM32F103 has I2C1_SCL on PB6 and PB8 only
    cd = mutate(design, lambda d: d.connections.update(A=["mcu.@I2C1_SCL"], B=["mcu.@I2C1_SCL"]))
    assert cd.pin_assignments["mcu.@I2C1_SCL"] in ("PB6", "PB8")
    msgs = [m for _, m in errors(cd)]
    assert len(msgs) == 1 and "candidates: PB6, PB8" in msgs[0]


def test_explicit_pin_reserved_before_function_lookup(design):
    # B uses PB6 explicitly; @I2C1_SCL listed earlier must skip it and take PB8
    def f(d):
        d.connections = {"I2C1_SCL": ["mcu.@I2C1_SCL", "temp.SCL"], **{k: v for k, v in d.connections.items()
                                                                       if k != "I2C1_SCL"}, "OTHER": ["mcu.PB6"]}
    cd = mutate(design, f)
    assert cd.ok and cd.pin_assignments["mcu.@I2C1_SCL"] == "PB8"


def test_double_binding_detected(design):
    cd = mutate(design, lambda d: d.connections.update(ALT=["led.CTRL"]))
    assert any("bound to both" in m for _, m in errors(cd))


def test_yaml_no_nc_keys_stay_strings():
    assert yamlio.loads("ports: {NO: a, NC: b, ON: c, x: yes, y: true}") == \
        {"ports": {"NO": "a", "NC": "b", "ON": "c", "x": "yes", "y": True}}
