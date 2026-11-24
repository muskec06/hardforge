"""LED series resistor."""
from __future__ import annotations

from hardforge.calc.units import fmt_value, snap


def resistor(vsupply: float, vf: float, i_target: float, series: str = "E24") -> dict:
    if vsupply <= vf:
        raise ValueError(f"supply {vsupply} V does not exceed LED Vf {vf} V")
    ideal = (vsupply - vf) / i_target
    r = snap(ideal, series, "up")              # round up: never exceed target current
    return {"r": r, "r_ideal": ideal, **current(vsupply, vf, r)}


def current(vsupply: float, vf: float, r: float, i_max: float = 0.02) -> dict:
    i = max(0.0, (vsupply - vf) / r)
    p = i * i * r
    warn = []
    if i > i_max:
        warn.append(f"LED current {fmt_value(i, 'A')} exceeds {fmt_value(i_max, 'A')}")
    elif i < 0.0005:
        warn.append(f"LED current {fmt_value(i, 'A')} is very low — may be dim")
    if p > 0.05:                                # 0402/0603 are 1/16–1/10 W; keep 50 % margin
        warn.append(f"resistor dissipates {fmt_value(p, 'W')} — check package rating")
    return {"i": i, "p_r": p, "warnings": warn}
