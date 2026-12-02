"""Buck converter design equations (continuous conduction mode).

References: TI SLVA477 "Basic Calculation of a Buck Converter's Power Stage",
TI LMR36510 datasheet §9.2 (VOUT = VREF·(1 + RFBT/RFBB), VREF = 1.0 V).
All inputs SI floats; results are plain dicts so they can be logged/serialized.
"""
from __future__ import annotations

import math

from hardforge.calc.units import fmt_value, snap


def feedback(vout: float, vref: float, rfbt: float, series: str = "E96") -> dict:
    """Pick RFBB for a fixed RFBT; report the VOUT the snapped value really gives."""
    if vout <= vref:
        raise ValueError(f"vout {vout} must exceed vref {vref}")
    ideal = rfbt * vref / (vout - vref)
    rfbb = snap(ideal, series)
    actual = vref * (1 + rfbt / rfbb)
    return {"rfbb": rfbb, "rfbb_ideal": ideal, "vout_actual": actual,
            "vout_error_pct": 100 * (actual - vout) / vout,
            "divider_current": vout / (rfbt + rfbb)}


def vout_of(vref: float, rfbt: float, rfbb: float) -> float:
    return vref * (1 + rfbt / rfbb)


def inductor(vin_max: float, vout: float, iout: float, fsw: float, ripple: float = 0.3,
             i_rated: float = 0.0) -> dict:
    """Minimum L for a peak-to-peak ripple of `ripple`·I at the worst case (VIN max).

    I = max(IOUT, i_rated): datasheets size L for the converter's rated current, and a light
    load simply runs in PFM/DCM — a larger L there only slows the loop (current-mode slope
    compensation is fixed for the recommended L)."""
    d = vout / vin_max
    di = ripple * max(iout, i_rated)
    l_min = (vin_max - vout) * d / (fsw * di)
    return {"duty_at_vin_max": d, "l_min": l_min, "l_std": snap(l_min, "E6", "up"),
            "ripple_target_a": di}


def ripple(vin: float, vout: float, l: float, fsw: float) -> float:
    """Peak-to-peak inductor ripple current."""
    return (vin - vout) * (vout / vin) / (fsw * l)


def stage(vin_min: float, vin_max: float, vout: float, iout: float, fsw: float, l: float,
          cout: float, esr: float = 0.005, cin: float = 0.0, isat: float | None = None,
          ilim: float | None = None, i_rated: float = 0.0) -> dict:
    """Check a chosen power stage: ripple, peak current, output ripple voltage, CIN RMS.
    The ripple ratio is taken against max(IOUT, i_rated) (see `inductor`)."""
    di = ripple(vin_max, vout, l, fsw)
    i_ref = max(iout, i_rated)
    ipk = iout + di / 2
    dv = di / (8 * fsw * cout) + di * esr
    d_mid = min(0.5, vout / vin_min)          # CIN RMS is worst at D = 0.5
    icin = iout * math.sqrt(d_mid * (1 - d_mid))
    res = {"ripple_a": di, "ripple_ratio": di / i_ref, "i_peak": ipk, "vout_ripple": dv,
           "cin_rms_a": icin, "duty_min": vout / vin_max, "duty_max": min(1.0, vout / vin_min)}
    warn = []
    if not 0.15 <= res["ripple_ratio"] <= 0.6:
        base = "IOUT" if i_ref == iout else f"the {i_ref:g} A rating"
        warn.append(f"inductor ripple {res['ripple_ratio']:.0%} of {base} (aim 20–40 %)"
                    + (": use the datasheet inductor; light loads run in PFM" if res["ripple_ratio"] < 0.15
                       and i_rated else ""))
    if isat is not None and ipk > isat * 0.8:
        warn.append(f"peak current {ipk:.2f} A is above 80 % of inductor Isat {isat:.2f} A")
    if ilim is not None and ipk > ilim:
        warn.append(f"peak current {ipk:.2f} A exceeds switch current limit {ilim:.2f} A")
    if dv > 0.01 * vout:
        warn.append(f"output ripple {fmt_value(dv, 'V')} exceeds 1 % of VOUT")
    res["warnings"] = warn
    return res
