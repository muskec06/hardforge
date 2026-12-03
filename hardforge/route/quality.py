"""M3.5 routed-board quality: per-net track length / vias and differential-pair skew.

Freerouting 1.9 has no differential-pair or length-matching mode, so pairs are routed as two
independent nets. This measures the result from the .kicad_pcb (no pcbnew) and reports pairs
whose two lengths differ by more than their tolerance.
"""
from __future__ import annotations

import math
from collections import defaultdict
from pathlib import Path

from hardforge.eda import sexpr as S


def net_names(tree) -> dict[str, str]:
    """Net code → name from the board's net table (KiCad ≤9); empty on KiCad 10 boards, which name nets inline."""
    return {str(n[1]): str(n[2]) for n in S.children(tree, "net") if len(n) > 2}


def net_of(e, names: dict[str, str]) -> str:
    """Net name of a segment/via/pad: `(net 3)` + table (KiCad ≤9), `(net 3 "x")` (≤9 pads) or `(net "x")` (10)."""
    n = S.child(e, "net")
    if n is None or len(n) < 2:
        return ""
    if len(n) > 2:
        return str(n[2])
    v = str(n[1])
    return names.get(v, v) if names else v

# default intra-pair length tolerance (mm) by pair name; others are reported without a limit.
# USB full/low speed (12 / 1.5 Mb/s, CP2104-class bridges): 20 mm ≈ 120 ps, <0.2 % of a bit.
# USB 2.0 high speed needs ~150 mil (3.8 mm): give the rule max_skew_mm: 3.8.
SKEW_MM = {"USB": 20.0}


def board_net(name: str) -> str:
    """Spec net name → board net name without the leading '/': a block-local net '/eth/ETH_TX_P'
    is written to the board as '/eth_ETH_TX_P'."""
    return name.lstrip("/").replace("/", "_")


def net_stats(pcb: Path) -> dict[str, dict]:
    """{net name (no leading '/'): {length_mm, vias, segments}} of a routed board."""
    tree = S.parse(Path(pcb).read_text())
    names = net_names(tree)
    out: dict[str, dict] = defaultdict(lambda: {"length_mm": 0.0, "vias": 0, "segments": 0})
    for seg in S.children(tree, "segment") + S.children(tree, "arc"):
        n = net_of(seg, names)
        s, e = S.child(seg, "start"), S.child(seg, "end")
        if not n or s is None or e is None:
            continue
        out[n.lstrip("/")]["length_mm"] += math.hypot(float(e[1]) - float(s[1]), float(e[2]) - float(s[2]))
        out[n.lstrip("/")]["segments"] += 1
    for v in S.children(tree, "via"):
        n = net_of(v, names)
        if n:
            out[n.lstrip("/")]["vias"] += 1
    return {k: {**v, "length_mm": round(v["length_mm"], 2)} for k, v in out.items()}


def net_points(pcb: Path, nets: list[str]) -> list[tuple[float, float]]:
    """Track end points of these nets (a corridor to clear before re-routing them)."""
    tree = S.parse(Path(pcb).read_text())
    want = {n.lstrip("/") for n in nets}
    names = net_names(tree)
    pts = set()
    for seg in S.children(tree, "segment"):
        if net_of(seg, names).lstrip("/") in want:
            for k in ("start", "end"):
                c = S.child(seg, k)
                pts.add((round(float(c[1]), 2), round(float(c[2]), 2)))
    return sorted(pts)


COUPLED_MM = 0.6      # centre-to-centre distance up to which two pair tracks count as running together


def _segments(tree, net: str) -> list[tuple]:
    names = net_names(tree)
    out = []
    for seg in S.children(tree, "segment"):
        if net_of(seg, names).lstrip("/") == net:
            s, e = S.child(seg, "start"), S.child(seg, "end")
            out.append((float(s[1]), float(s[2]), float(e[1]), float(e[2]), S.value(seg, "layer")))
    return out


def _pt_seg(px, py, x0, y0, x1, y1) -> float:
    dx, dy = x1 - x0, y1 - y0
    L2 = dx * dx + dy * dy
    t = 0.0 if L2 == 0 else max(0.0, min(1.0, ((px - x0) * dx + (py - y0) * dy) / L2))
    return math.hypot(px - x0 - t * dx, py - y0 - t * dy)


def coupling(pcb: Path, a: str, b: str, gap: float = COUPLED_MM, step: float = 0.25) -> float:
    """Share (0–1) of net a's track length that runs within `gap` mm (centre to centre, same layer)
    of a track of net b: how much of the pair is routed side by side."""
    tree = S.parse(Path(pcb).read_text())
    sa, sb = _segments(tree, board_net(a)), _segments(tree, board_net(b))
    tot = near = 0.0
    for x0, y0, x1, y1, layer in sa:
        L = math.hypot(x1 - x0, y1 - y0)
        n = max(1, int(L / step))
        others = [q for q in sb if q[4] == layer]
        for i in range(n):
            t = (i + 0.5) / n
            px, py = x0 + t * (x1 - x0), y0 + t * (y1 - y0)
            tot += L / n
            if others and min(_pt_seg(px, py, *q[:4]) for q in others) <= gap:
                near += L / n
    return round(near / tot, 2) if tot else 0.0


def diff_pairs(pcb: Path, rules: list[dict]) -> list[dict]:
    """One entry per diff_pair rule: both lengths, skew, via counts and whether it is within
    tolerance (rule max_skew_mm, else SKEW_MM by name, else no limit)."""
    st = net_stats(pcb)
    out = []
    for r in rules:
        if r.get("type") != "diff_pair" or len(r.get("nets", [])) != 2:
            continue
        a, b = (board_net(n) for n in r["nets"])
        la, lb = st.get(a, {}).get("length_mm", 0.0), st.get(b, {}).get("length_mm", 0.0)
        tol = r.get("max_skew_mm")
        if tol is None:
            tol = next((v for k, v in SKEW_MM.items() if k in a.upper()), None)
        skew = round(abs(la - lb), 2)
        out.append({"nets": [a, b], "length_mm": [la, lb], "skew_mm": skew, "max_skew_mm": tol,
                    "vias": [st.get(a, {}).get("vias", 0), st.get(b, {}).get("vias", 0)],
                    "coupled": coupling(pcb, a, b),
                    "ok": tol is None or skew <= tol})
    return out


# a switching node is the main radiator of a converter: keep its copper short and on one layer
# (TI SNVA638 / AN-1149: minimise the SW area; no vias in the SW node)
SW_MAX_MM = 8.0
SW_PER_PAD_MM = 3.0     # each pad beyond the IC switch pin and the inductor (bootstrap cap, ripple network) adds a short branch


def _pads_per_net(tree) -> dict[str, int]:
    out: dict[str, int] = defaultdict(int)
    for fp in S.children(tree, "footprint"):
        for pad in S.children(fp, "pad"):
            net = net_of(pad, {})
            if net:
                out[net.lstrip("/")] += 1
    return out


def switch_nodes(pcb: Path, rules: list[dict]) -> list[dict]:
    """Routed copper of every converter's switching node (the `net` of a block's `noisy` rule): length, vias and
    whether it stays within SW_MAX_MM (+SW_PER_PAD_MM per extra pad) with no via. Block-local nets are written to the board as '<inst>_<net>'."""
    stats = net_stats(pcb)
    pads = _pads_per_net(S.parse(Path(pcb).read_text()))
    out = []
    for r in rules:
        if r.get("type") != "noisy" or not r.get("net"):
            continue
        src = str(r.get("source", ""))
        inst = src.split(":", 1)[1] if src.startswith("block:") else ""
        name = board_net(f"{inst}/{r['net']}" if inst else r["net"])
        st = stats.get(name)
        if st is None:
            continue
        limit = SW_MAX_MM + SW_PER_PAD_MM * max(0, pads.get(name, 2) - 2)
        out.append({"net": name, "length_mm": st["length_mm"], "vias": st["vias"], "limit_mm": limit,
                    "ok": st["length_mm"] <= limit and st["vias"] == 0})
    return out
