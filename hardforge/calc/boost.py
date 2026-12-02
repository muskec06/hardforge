"""Boost converter design equations (continuous conduction mode).

References: TI SLVA372 "Basic Calculation of a Boost Converter's Power Stage",
TI TLV61070A datasheet §7.2.2 (IL_DC = VOUT·IOUT/(VIN·η), ΔIL = VIN·D/(L·fSW),
D = 1 − VIN·η/VOUT; the device limits the inductor *valley* current).
"""
from __future__ import annotations


def stage(vin_min: float, vin_max: float, vout: float, iout: float, fsw: float, l: float,
          i_valley_lim: float, eff: float = 0.85, l_tol: float = 0.3) -> dict:
    """Worst case is the lowest input: the highest inductor current for a given load."""
    warn = []
    if vin_max >= vout:
        warn.append(f"input up to {vin_max} V reaches VOUT {vout} V: the converter passes the input through "
                    "and does not regulate there")
    d = max(0.0, 1 - vin_min * eff / vout)
    il_dc = vout * iout / (vin_min * eff)
    ripple = vin_min * d / (l * (1 - l_tol) * fsw)
    i_peak, i_valley = il_dc + ripple / 2, il_dc - ripple / 2
    if i_valley > i_valley_lim:
        i_max = (i_valley_lim + ripple / 2) * vin_min * eff / vout
        warn.append(f"inductor valley current {i_valley:.2f} A at {vin_min} V exceeds the {i_valley_lim} A limit: "
                    f"the output can only deliver ~{i_max:.2f} A there")
    return {"duty": d, "i_in": il_dc, "ripple_a": ripple, "i_peak": i_peak, "i_valley": i_valley,
            "warnings": warn}
