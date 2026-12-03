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
          series: str = "E24", p_max: float = 0.5, ranges: str = "") -> dict:
    """Shunt for a current monitor: full-scale at i_max/margin, rounded down to E-series.
    ranges: the monitor's other full-scale (PGA) ranges in volts, "0.16,0.08,0.04" for the INA219: when the
    shunt for v_shunt_max dissipates more than p_max, the largest range that keeps it under p_max is used
    (smaller shunt, same ADC resolution in counts). p_max 0.5 W: a 1 W 2512 with 50 % margin."""
    cands = [v_shunt_max] + sorted((float(x) for x in str(ranges).split(",") if x.strip()), reverse=True)
    for v_fs in cands:
        r = snap(v_fs * margin / i_max, series, "down")
        if i_max * i_max * r <= p_max:
            break
    ideal = v_fs * margin / i_max
    i_fs = v_fs / r
    p = i_max * i_max * r
    lsb = i_fs / (2 ** (adc_bits - 1))         # signed shunt ADC
    warn = []
    if p > p_max:
        warn.append(f"shunt dissipates {fmt_value(p, 'W')} at {fmt_value(i_max, 'A')} — use a larger part")
    return {"r_shunt": r, "r_shunt_ideal": ideal, "v_shunt_fs": v_fs, "i_fullscale": i_fs, "p_shunt": p,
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


FUSE_RATINGS = (0.25, 0.375, 0.5, 0.75, 1.0, 1.25, 1.5, 2.0, 2.5, 3.0, 3.5, 4.0, 5.0, 6.3, 7.0, 8.0, 10.0)


PASS_LIMITS = {"DMN6140L": 2.0, "NTMFS016N06": 5.0}       # A, continuous through a block's pass FET


def fuse_select(i_max: float, i_limit: float = 0.0, derate: float = 0.75, part: str = "") -> dict:
    """Smallest standard fuse whose derated rating (75 % for continuous use) carries `i_max`. A non-zero
    `i_limit` (or the pass FET named by `part`) is the largest current the rest of the block takes: warn above."""
    i_limit = PASS_LIMITS.get(part, i_limit)
    need = i_max / derate
    rating = next((r for r in FUSE_RATINGS if r >= need - 1e-9), FUSE_RATINGS[-1])
    warn = []
    if rating < need - 1e-9:
        warn.append(f"no standard fuse carries {fmt_value(i_max, 'A')} continuously")
    if i_limit and i_max > i_limit:
        bigger = next((k for k, v in sorted(PASS_LIMITS.items(), key=lambda x: x[1]) if part and v >= i_max), None)
        warn.append(f"input current {fmt_value(i_max, 'A')} exceeds this block's {fmt_value(i_limit, 'A')} limit"
                    + (f" (fet: {bigger} carries {fmt_value(PASS_LIMITS[bigger], 'A')})" if bigger else ""))
    elif i_limit and rating > i_limit * 1.5:
        warn.append(f"a {fmt_value(rating, 'A')} fuse no longer protects the {fmt_value(i_limit, 'A')} parts behind it")
    return {"fuse": rating, "warnings": warn}


def efuse_tps2660(i_lim: float, v_uv: float, v_ov: float, r_top: float = 715e3, series: str = "E96") -> dict:
    """TPS2660 support resistors (TI SLVSDG2G §10.2.2): R_ILIM (kΩ) = 12 / I_LIM (A), 5.36k–120k; the
    IN–UVLO–OVP–RTN divider R_TOP/R_UV/R_OV puts 1.19 V on UVLO at v_uv and on OVP at v_ov (rising)."""
    vref = 1.19
    r_ilim = snap(12e3 / i_lim, series, "down")              # limit at or just above the target (TI: 11.8k for 1 A)
    total = r_top / (1 - vref / v_uv)
    r_ov = snap(vref * total / v_ov, series, "nearest")
    r_uv = snap(vref * total / v_uv - r_ov, series, "nearest")
    tot = r_top + r_uv + r_ov
    uv_act, ov_act = vref * tot / (r_uv + r_ov), vref * tot / r_ov
    warn = []
    if not 5.36e3 <= r_ilim <= 120e3:
        warn.append(f"current limit {fmt_value(i_lim, 'A')} outside the 0.1–2.23 A range")
    if not 4.2 <= v_uv < v_ov <= 60:
        warn.append(f"thresholds must satisfy 4.2 V ≤ UV ({v_uv} V) < OV ({v_ov} V) ≤ 60 V")
    return {"r_ilim": r_ilim, "i_lim_actual": 12e3 / r_ilim, "r_uv": r_uv, "r_ov": r_ov,
            "v_uv_actual": uv_act, "v_ov_actual": ov_act, "warnings": warn}


def buckboost_tps6300x(vin_min: float, vin_max: float, vout: float, iout: float, l: float = 2.2e-6,
                       fsw: float = 2.5e6, eff: float = 0.9, isw_min: float = 1.6) -> dict:
    """TPS6300x buck-boost (TI SLVS520C §8.2.2.2): boost duty D = (VOUT − VIN)/VOUT at the lowest input,
    I_PEAK = IOUT / (η·(1 − D)) + VIN·D / (2·f·L); inductor Isat ≥ 1.2·I_PEAK. Feature list: 1200 mA at 3.3 V in
    step-down, up to 800 mA in boost; switch current limit 1.6 A minimum (§6.5)."""
    d = max(0.0, (vout - vin_min) / vout)
    ipk = iout / (eff * (1 - d)) + vin_min * d / (2 * fsw * l)
    warn = []
    if vin_min < 1.8 or vin_max > 5.5:
        warn.append(f"input {vin_min:g}–{vin_max:g} V is outside the TPS6300x 1.8–5.5 V range")
    if ipk > isw_min:
        warn.append(f"peak switch current {ipk:.2f} A at {vin_min:g} V exceeds the 1.6 A minimum current limit:"
                    " lower IOUT or raise the minimum input")
    if iout > (0.8 if vin_min < vout else 1.2):
        warn.append(f"IOUT {iout:g} A exceeds the datasheet {'800 mA boost' if vin_min < vout else '1.2 A'} rating")
    return {"duty_boost": d, "i_peak": ipk, "l_isat_min": 1.2 * ipk, "warnings": warn}
