"""Linear regulator thermals, current-shunt sizing, opto-isolated inputs, low-side MOSFET loss."""
from __future__ import annotations

from hardforge.calc.units import fmt_value, snap


def ldo_thermal(vin_max: float, vout: float, iout: float, theta_ja: float, t_amb: float = 50.0,
                tj_max: float = 125.0) -> dict:
    """Worst-case LDO dissipation and junction temperature (θJA from the datasheet, K/W)."""
    p = max(0.0, (vin_max - vout) * iout)
    tj = t_amb + p * theta_ja
    i_max = (tj_max - t_amb) / theta_ja / max(vin_max - vout, 1e-9)
    warn = []
    if tj > tj_max - 10:
        warn.append(f"LDO junction reaches {tj:.0f} °C at {fmt_value(iout, 'A')} "
                    f"(limit {tj_max:.0f} °C) — lower VIN, current, or use a buck")
    return {"p_ldo": p, "tj": tj, "iout_thermal_max": i_max, "warnings": warn}


def shunt(i_max: float, v_shunt_max: float = 0.32, margin: float = 0.8, adc_bits: float = 12,
          series: str = "E24") -> dict:
    """Shunt for a current monitor: full-scale at i_max/margin, rounded down to E-series."""
    ideal = v_shunt_max * margin / i_max
    r = snap(ideal, series, "down")
    i_fs = v_shunt_max / r
    p = i_max * i_max * r
    lsb = i_fs / (2 ** (adc_bits - 1))         # signed shunt ADC
    warn = []
    if p > 0.5:                                  # 2512 ≈ 1 W; keep 50 % margin
        warn.append(f"shunt dissipates {fmt_value(p, 'W')} at {fmt_value(i_max, 'A')} — use a larger part")
    return {"r_shunt": r, "r_shunt_ideal": ideal, "i_fullscale": i_fs, "p_shunt": p,
            "i_lsb": lsb, "warnings": warn}


def opto_input(vin_max: float, vin_min: float, vf: float = 1.2, i_f: float = 3e-3,
               series: str = "E24") -> dict:
    """Two equal series resistors (1206) of an opto input: ≥ i_f at vin_min, checked at vin_max."""
    if vin_min <= vf:
        raise ValueError(f"input {vin_min} V does not exceed LED Vf {vf} V")
    ideal = (vin_min - vf) / i_f
    half = snap(ideal / 2, series, "down")
    r = 2 * half
    i_hi = (vin_max - vf) / r
    p_each = i_hi * i_hi * half
    warn = []
    if i_hi > 0.05:
        warn.append(f"opto LED current {fmt_value(i_hi, 'A')} at {vin_max} V exceeds 50 mA")
    if p_each > 0.125:                           # 1206 = 1/4 W, keep 50 % margin
        warn.append(f"each input resistor dissipates {fmt_value(p_each, 'W')} at {vin_max} V")
    return {"r_half": half, "r_in": r, "r_in_ideal": ideal, "i_f_min": (vin_min - vf) / r,
            "i_f_max": i_hi, "p_r_each": p_each, "warnings": warn}


def mosfet_lowside(i_load: float, rds_on: float, vgs: float, vgs_th_max: float = 1.45,
                   theta_ja: float = 125.0, t_amb: float = 50.0) -> dict:
    """Conduction loss and rough junction rise of a logic-level low-side switch."""
    p = i_load * i_load * rds_on
    tj = t_amb + p * theta_ja
    warn = []
    if vgs < 2 * vgs_th_max:
        warn.append(f"gate drive {vgs} V is under 2× Vgs(th) max — RDS(on) is not guaranteed")
    if tj > 115:
        warn.append(f"MOSFET junction ≈ {tj:.0f} °C at {fmt_value(i_load, 'A')} — add copper or a larger FET")
    return {"p_fet": p, "tj": tj, "warnings": warn}


def charger_prog(i_chg: float, k: float = 1000.0, series: str = "E24") -> dict:
    """MCP73831 PROG resistor: I_REG (mA) = 1000 V / R_PROG (kΩ), rounded up (never above the target)."""
    ideal = k / (i_chg * 1000) * 1000          # Ω
    r = snap(ideal, series, "up")
    i = k / (r / 1000) / 1000
    warn = [] if 0.015 <= i <= 0.5 else [f"charge current {fmt_value(i, 'A')} outside 15–500 mA"]
    return {"r_prog": r, "r_prog_ideal": ideal, "i_chg_actual": i, "warnings": warn}


def drv_ilim(i_trip: float, k: float = 64e3, series: str = "E24") -> dict:
    """DRV8871 current limit: I_TRIP (A) = 64 kΩ·A / R_ILIM, rounded up (trip at or below target)."""
    ideal = k / i_trip
    r = snap(ideal, series, "up")
    i = k / r
    warn = [] if i <= 3.6 else [f"trip current {i:.2f} A exceeds the 3.6 A peak rating"]
    if r < 15e3:
        warn.append("R_ILIM below 15 kΩ is outside the datasheet's recommended range")
    return {"r_ilim": r, "r_ilim_ideal": ideal, "i_trip_actual": i, "warnings": warn}
