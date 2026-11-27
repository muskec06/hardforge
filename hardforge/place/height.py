"""Component heights for the `height` placement rule (keep tall parts out of a low zone: under a
lid, a display, a battery).

A part's height comes from its library entry (`height_mm` in parts.yaml), else from the JEDEC /
IPC maximum body height of its package family below. A part whose height is unknown counts as
tall: the rule keeps it out and reports it, so a missing value never lets a tall part through.
"""
from __future__ import annotations

import re
from typing import Optional

# (footprint-name regex, maximum seated height in mm). First match wins. Package maxima, so a
# real part is at most this tall; chip capacitors use the thickest common case for the size.
PACKAGE_MAX_MM: list[tuple[str, float]] = [
    (r"^R_0402", 0.40), (r"^R_0603", 0.55), (r"^R_0805", 0.70), (r"^R_1206", 0.75),
    (r"^C_0402", 0.60), (r"^C_0603", 0.95), (r"^C_0805", 1.45), (r"^C_1206", 1.90),
    (r"^L_0603", 1.00), (r"^LED_0603", 0.80), (r"^LED_0805", 1.10),
    (r"^Fuse_1206", 1.00), (r"^D_SOD-123", 1.35), (r"^D_SMA", 2.44),
    (r"^SOT-23", 1.45), (r"^SOT-563", 0.60), (r"^SOT-223", 1.80),
    (r"^SOIC-", 1.75), (r"^(Texas_)?HTSOP-", 1.75), (r"^TSSOP-", 1.20), (r"^MSOP-", 1.10),
    (r"^LQFP-", 1.60), (r"^TQFP-", 1.20), (r"^QFN-", 1.00), (r"^DFN-", 1.00),
    (r"^Crystal_SMD_3225", 1.00), (r"^MountingHole", 0.0), (r"^SolderJumper", 0.05),
]
_RX = [(re.compile(p), h) for p, h in PACKAGE_MAX_MM]


def height(part_def, footprint: str) -> Optional[float]:
    """mm, or None when unknown."""
    h = getattr(part_def, "height_mm", None)
    if h is not None:
        return float(h)
    name = footprint.split(":")[-1]
    return next((v for rx, v in _RX if rx.search(name)), None)


def tall_parts(compiled, max_mm: float) -> tuple[list[str], list[str]]:
    """(refs taller than max_mm or of unknown height, refs of unknown height)."""
    from hardforge.circuit.library import default_library
    lib = default_library()
    tall, unknown = [], []
    for ref, p in compiled.parts.items():
        h = height(lib.part(p.part), p.footprint)
        if h is None:
            unknown.append(ref)
            tall.append(ref)
        elif h > max_mm + 1e-9:
            tall.append(ref)
    return tall, unknown
