"""Engineering value parsing/formatting and E-series snapping.

"43.2k" -> 43200.0, "22uH" -> 2.2e-05, "10uF/50V" -> 1e-05 (first quantity),
"4k7" -> 4700.0 (RKM notation), "1R0" -> 1.0.
"""
from __future__ import annotations

import math
import re

_PREFIX = {"p": 1e-12, "n": 1e-9, "u": 1e-6, "µ": 1e-6, "m": 1e-3, "": 1.0,
           "k": 1e3, "K": 1e3, "M": 1e6, "G": 1e9}
_NUM = re.compile(r"^\s*([0-9]*\.?[0-9]+(?:[eE][-+]?\d+)?)\s*([pnuµmkKMG]?)")
_RKM = re.compile(r"^\s*(\d+)([pnuµmkKMGR])(\d+)")


def parse_value(v) -> float:
    """Parse a number with optional SI prefix / unit suffix. Raises ValueError."""
    if isinstance(v, bool):
        raise ValueError(f"not a value: {v!r}")
    if isinstance(v, (int, float)):
        return float(v)
    s = str(v).split("/")[0].strip()
    m = _RKM.match(s)
    if m:
        mult = 1.0 if m.group(2) == "R" else _PREFIX[m.group(2)]
        return float(f"{m.group(1)}.{m.group(3)}") * mult
    m = _NUM.match(s)
    if not m:
        raise ValueError(f"cannot parse value {v!r}")
    num, pre = m.groups()
    return float(num) * _PREFIX[pre]


def fmt_value(x: float, unit: str = "", digits: int = 3) -> str:
    """4700 -> '4.7k', 2.2e-5,'H' -> '22uH'."""
    if x == 0:
        return f"0{unit}"
    for pre, mult in (("G", 1e9), ("M", 1e6), ("k", 1e3), ("", 1.0), ("m", 1e-3),
                      ("u", 1e-6), ("n", 1e-9), ("p", 1e-12)):
        if abs(x) >= mult * 0.9999:
            s = f"{x / mult:.{digits}g}"
            return f"{s}{pre}{unit}"
    return f"{x:.{digits}g}{unit}"


def _series(n: int) -> list[float]:
    if n in (3, 6, 12, 24):
        e24 = [1.0, 1.1, 1.2, 1.3, 1.5, 1.6, 1.8, 2.0, 2.2, 2.4, 2.7, 3.0,
               3.3, 3.6, 3.9, 4.3, 4.7, 5.1, 5.6, 6.2, 6.8, 7.5, 8.2, 9.1]
        return e24[::24 // n]
    # E48/E96/E192 follow the formula exactly
    return [round(10 ** (i / n), 2) for i in range(n)]


SERIES = {f"E{n}": _series(n) for n in (6, 12, 24, 48, 96)}


def snap(x: float, series: str = "E96", mode: str = "nearest") -> float:
    """Snap x to the E-series. mode: nearest | up | down."""
    if x <= 0:
        raise ValueError("snap needs a positive value")
    vals = SERIES[series]
    dec = math.floor(math.log10(x))
    cands = [v * 10 ** d for d in (dec - 1, dec, dec + 1) for v in vals]
    if mode == "up":
        return min(c for c in cands if c >= x * (1 - 1e-9))
    if mode == "down":
        return max(c for c in cands if c <= x * (1 + 1e-9))
    return min(cands, key=lambda c: abs(math.log(c / x)))
