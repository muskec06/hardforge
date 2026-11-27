"""JLCPCB CPL rotation corrections by footprint name.

JLC's part library orients some packages differently from the KiCad library (pin 1 at another
corner), so the KiCad rotation must be offset before upload. The offsets are the widely used
community table (jlc-kicad-tools style), top side only. A footprint no entry covers, or any
bottom-side part, is reported as unverified: check it in JLC's placement preview.
"""
from __future__ import annotations

import re

# (footprint regex, degrees added to the KiCad rotation). First match wins.
CORRECTIONS: list[tuple[str, int]] = [
    (r"^(R|C|L|Fuse)_\d{4}_\d{4}Metric", 0),      # 2-terminal chips: symmetric
    (r"^SOT-223", 180),
    (r"^SOT-23(-\d)?$", 180),
    (r"^SOT-353", 180),
    (r"^SOT-89", 180),
    (r"^(CP|C)_Elec_", 180),
    (r"^QFN-", 270),
    (r"^DFN-", 270),
    (r"^LQFP-", 270),
    (r"^TQFP-", 270),
    (r"^SOIC-", 270),
    (r"^SOP-(?!18_)", 270),
    (r"^TSSOP-", 270),
    (r"^MSOP-", 270),
]
_RX = [(re.compile(p), d) for p, d in CORRECTIONS]


def correction(footprint: str) -> int | None:
    """Degrees to add for this footprint name (no library prefix), None when unknown."""
    name = footprint.split(":")[-1]
    return next((d for rx, d in _RX if rx.search(name)), None)


def jlc_rotation(footprint: str, rot: float, side: str) -> tuple[float, bool]:
    """(rotation for the JLC CPL, verified). Unknown or bottom-side parts keep KiCad's angle."""
    d = correction(footprint)
    if d is None or side != "Top":
        return rot % 360, False
    return (rot + d) % 360, True
