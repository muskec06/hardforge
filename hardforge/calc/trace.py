"""Trace width for a current and temperature rise — IPC-2221 (generic chart fit).

A[mil²] = (I / (k·ΔT^0.44))^(1/0.725),  k = 0.048 outer, 0.024 inner.
Width = A / thickness. IPC-2221 is conservative for outer layers compared with
IPC-2152; we use it until an IPC-2152 model with board/plane modifiers is added
(the modifiers need stack-up data we only have from M2 on).
"""
from __future__ import annotations

OZ_UM = 34.8          # 1 oz/ft² copper ≈ 34.8 µm
MIL_MM = 0.0254


def width(current: float, temp_rise: float = 10.0, copper_oz: float = 1.0,
          layer: str = "outer", min_width_mm: float = 0.127) -> dict:
    if current <= 0:
        raise ValueError("current must be positive")
    k = 0.048 if layer == "outer" else 0.024
    area_mil2 = (current / (k * temp_rise ** 0.44)) ** (1 / 0.725)
    thick_mil = copper_oz * OZ_UM / 1000 / MIL_MM
    w_mm = area_mil2 / thick_mil * MIL_MM
    return {"width_mm": max(w_mm, min_width_mm), "width_calc_mm": w_mm,
            "area_mil2": area_mil2, "thickness_um": copper_oz * OZ_UM,
            "standard": "IPC-2221", "layer": layer, "temp_rise_c": temp_rise}


def current_for(width_mm: float, temp_rise: float = 10.0, copper_oz: float = 1.0,
                layer: str = "outer") -> float:
    k = 0.048 if layer == "outer" else 0.024
    area = width_mm / MIL_MM * copper_oz * OZ_UM / 1000 / MIL_MM
    return k * temp_rise ** 0.44 * area ** 0.725
