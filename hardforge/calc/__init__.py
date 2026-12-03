"""Deterministic engineering calculators used by blocks (`calc:` entries) and the CLI.

A block entry looks like
    calc:
      - fn: buck.feedback
        args: {vout: "{vout}", vref: 1.0, rfbt: "{rfbt}"}
        set: {rfbb: rfbb}        # param <- result key, only when the param is "auto"
Entries with `set` run only if one of their target params is "auto"; other entries
always run and act as checks (their `warnings` become compile warnings).
"""
from __future__ import annotations

from typing import Any, Callable

from hardforge.calc import boost, buck, led, power, trace
from hardforge.calc.units import fmt_value, parse_value, snap

CALCS: dict[str, Callable[..., Any]] = {
    "boost.stage": boost.stage,
    "buck.feedback": buck.feedback,
    "buck.inductor": buck.inductor,
    "buck.stage": buck.stage,
    "buck.cot_lm5164": buck.cot_lm5164,
    "buck.vout_check": lambda vout, vref, rfbt, rfbb, tol_pct=2.0: _vout_check(vout, vref, rfbt, rfbb, tol_pct),
    "led.resistor": led.resistor,
    "led.current": led.current,
    "trace.width": trace.width,
    "ldo.thermal": power.ldo_thermal,
    "shunt.design": power.shunt,
    "buckboost.tps6300x": power.buckboost_tps6300x,
    "opto.input": power.opto_input,
    "mosfet.lowside": power.mosfet_lowside,
    "charger.prog": power.charger_prog,
    "drv.ilim": power.drv_ilim,
    "fuse.select": power.fuse_select,
    "efuse.tps2660": power.efuse_tps2660,
}

# unit per result key (for display and for writing values back into params)
UNITS = {"rfbb": "Ω", "rfbb_ideal": "Ω", "r": "Ω", "r_ideal": "Ω", "vout_actual": "V",
         "divider_current": "A", "l_min": "H", "l_std": "H", "ripple_target_a": "A",
         "ripple_a": "A", "i_peak": "A", "l_isat_min": "A", "i_valley": "A", "i_in": "A", "vout_ripple": "V", "cin_rms_a": "A",
         "i": "A", "p_r": "W", "width_mm": "mm", "width_calc_mm": "mm", "vout": "V",
         "p_ldo": "W", "iout_thermal_max": "A", "r_shunt": "Ω", "r_shunt_ideal": "Ω", "i_fullscale": "A", "v_shunt_fs": "V",
         "p_shunt": "W", "i_lsb": "A", "r_in": "Ω", "r_in_ideal": "Ω", "i_f_min": "A", "i_f_max": "A",
         "p_r_each": "W", "r_half": "Ω", "tj": "°C",
         "r_prog": "Ω", "r_prog_ideal": "Ω", "i_chg_actual": "A", "r_ilim": "Ω", "r_ilim_ideal": "Ω", "i_trip_actual": "A", "p_fet": "W",
         "fuse": "A", "i_lim_actual": "A", "r_uv": "Ω", "r_ov": "Ω", "v_uv_actual": "V", "v_ov_actual": "V",
         "rron": "Ω", "fsw_actual": "Hz", "ra": "Ω", "ca_min": "F", "cb": "F", "fb_ripple_min": "V", "fb_ripple_nom": "V"}


def _vout_check(vout, vref, rfbt, rfbb, tol_pct):
    actual = buck.vout_of(vref, rfbt, rfbb)
    err = 100 * (actual - vout) / vout
    warn = [] if abs(err) <= tol_pct else [
        f"feedback divider gives {actual:.3f} V, target {vout} V ({err:+.1f} %)"]
    return {"vout_actual": actual, "vout_error_pct": err, "warnings": warn}


def run(fn: str, args: dict[str, Any]) -> dict:
    if fn not in CALCS:
        raise KeyError(f"unknown calculator '{fn}' (have: {', '.join(CALCS)})")
    parsed = {k: (v if k in ("series", "layer", "part", "ranges") else parse_value(v)) for k, v in args.items()}
    res = CALCS[fn](**parsed)
    res.setdefault("warnings", [])
    return res


def as_param(key: str, value: float) -> str:
    """Result value -> block parameter text ('43.2k', '22u')."""
    u = UNITS.get(key, "")
    return fmt_value(value, "" if u in ("Ω", "mm") else u, 3)


def pretty(res: dict) -> dict[str, str]:
    out = {}
    for k, v in res.items():
        if k == "warnings" or not isinstance(v, (int, float)):
            continue
        u = UNITS.get(k, "")
        if u == "mm":
            out[k] = f"{v:.3f} mm"
        elif u:
            out[k] = fmt_value(v, u)
        elif k.endswith("_pct"):
            out[k] = f"{v:+.2f} %"
        else:
            out[k] = f"{v:.3g}"
    return out


__all__ = ["CALCS", "run", "pretty", "as_param", "parse_value", "fmt_value", "snap"]
