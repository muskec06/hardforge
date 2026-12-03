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
          ilim: float | None = None, i_rated: float = 0.0, ic_vin_min: float = 0.0,
          ic_vin_max: float = 0.0) -> dict:
    """Check a chosen power stage: ripple, peak current, output ripple voltage, CIN RMS.
    The ripple ratio is taken against max(IOUT, i_rated) (see `inductor`). ic_vin_min/ic_vin_max: the
    converter's datasheet input range."""
    di = ripple(vin_max, vout, l, fsw)
    i_ref = max(iout, i_rated)
    ipk = iout + di / 2
    dv = di / (8 * fsw * cout) + di * esr
    d_mid = min(0.5, vout / vin_min)          # CIN RMS is worst at D = 0.5
    icin = iout * math.sqrt(d_mid * (1 - d_mid))
    res = {"ripple_a": di, "ripple_ratio": di / i_ref, "i_peak": ipk, "vout_ripple": dv,
           "cin_rms_a": icin, "duty_min": vout / vin_max, "duty_max": min(1.0, vout / vin_min)}
    warn = []
    # a datasheet inductor (i_rated given) is sized for the converter's input range: judge "too large" at
    # VIN ≥ 2·VOUT, not at a 5 V input where any inductor ripples little
    low = (ripple(max(vin_max, 2 * vout), vout, l, fsw) / i_ref if i_rated else res["ripple_ratio"]) < 0.15
    if low or res["ripple_ratio"] > 0.6:
        base = "IOUT" if i_ref == iout else f"the {i_ref:g} A rating"
        warn.append(f"inductor ripple {res['ripple_ratio']:.0%} of {base} (aim 20–40 %)"
                    + (": use the datasheet inductor; light loads run in PFM" if low and i_rated else ""))
    if isat is not None and ipk > isat * 0.8:
        warn.append(f"peak current {ipk:.2f} A is above 80 % of inductor Isat {isat:.2f} A")
    if ilim is not None and ipk > ilim:
        warn.append(f"peak current {ipk:.2f} A exceeds switch current limit {ilim:.2f} A")
    if (ic_vin_min and vin_min < ic_vin_min) or (ic_vin_max and vin_max > ic_vin_max):
        warn.append(f"input {vin_min:g}–{vin_max:g} V is outside the converter's {ic_vin_min:g}–{ic_vin_max:g} V range")
    if dv > 0.01 * vout:
        warn.append(f"output ripple {fmt_value(dv, 'V')} exceeds 1 % of VOUT")
    res["warnings"] = warn
    return res


def cot_lm5164(vout: float, vin_min: float, vin_nom: float, vin_max: float, fsw: float, rfbt: float, rfbb: float,
               ca: float = 3.3e-9, t_settle: float = 75e-6, ton_min: float = 50e-9) -> dict:
    """LM5164 constant on-time stage (TI SNVSAU4D §7.2.2): R_RON (kΩ) = VOUT × 2500 / FSW (kHz); Type-3 ripple
    injection RA/CA across SW–VOUT, AC-coupled into FB by CB: CA ≥ 10 / (FSW × RFBT‖RFBB),
    RA × CA ≤ tON(nom) × (VIN(nom) − VOUT) / 20 mV, ≥ 12 mV at VIN min; CB ≥ t_settle / (3 × RFBT)."""
    rron = snap(vout * 2500 / (fsw / 1e3) * 1e3, "E96", "nearest")
    f = vout * 2500 / (rron / 1e3) * 1e3                      # actual FSW (Hz)
    par = rfbt * rfbb / (rfbt + rfbb)
    ca_min = 10 / (f * par)
    ton = lambda vin: vout / vin / f                           # noqa: E731
    ra = snap(ton(vin_nom) * (vin_nom - vout) / (0.020 * ca), "E96", "down")
    ripple = lambda vin: ton(vin) * (vin - vout) / (ra * ca)   # noqa: E731
    cb = snap(t_settle / (3 * rfbt), "E12", "up")
    warn = []
    if ca < ca_min:
        warn.append(f"CA {fmt_value(ca, 'F')} below the {fmt_value(ca_min, 'F')} minimum")
    if ton(vin_max) < ton_min:
        warn.append(f"on-time {ton(vin_max) * 1e9:.0f} ns at {vin_max} V is below the 50 ns minimum: lower FSW")
    if ripple(vin_min) < 0.012:
        warn.append(f"FB ripple {ripple(vin_min) * 1e3:.1f} mV at VIN min is below 12 mV")
    if vin_min < 6 or vin_max > 100:
        warn.append("LM5164 input range is 6–100 V")
    return {"rron": rron, "fsw_actual": f, "ra": ra, "ca_min": ca_min, "cb": cb,
            "fb_ripple_min": ripple(vin_min), "fb_ripple_nom": ripple(vin_nom), "warnings": warn}
