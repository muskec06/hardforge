"""Placement reviewer (M2.5): the BM1 rules, measured on a written .kicad_pcb.

Independent of the engine: it reads the board file (positions, rotations, pads,
courtyards, sides, layer count) and the design's block rules, so it can judge any
placement — ours, a hand-made one, or a competitor's exported board.

Rules (docs/benchmarks/BM1_esp32s3_can.md):
  1 LAYER_BUDGET     copper layers ≤ fab profile
  2 SINGLE_SIDE      no parts on the bottom side when the profile is one-sided
  3 DECAP_PROXIMITY  decoupling capacitor pad ↔ its IC pin ≤ block limit, same side
  4 BUCK_HOT_LOOP    input HF cap, input cap and inductor within their block limits
  5 NOISY_KEEPOUT    switching parts ≥ 10 mm from the antenna, ≥ 5 mm from the module
  6 UI_ACCESS        buttons/LEDs on the top side
  + EDGE_CONNECTOR   connectors flush with a board edge, facing out
  + ANTENNA_KEEPOUT  antenna at the board edge, no part inside its on-board keep-out
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from pathlib import Path

from hardforge.circuit.library import default_library
from hardforge.eda.pcb_preview import read_board
from hardforge.place.engine import EDGES, build_geometry, rect_dist, rot_pt, rot_rect, _overlap

ANT_MM, MCU_MM, EDGE_TOL = 10.0, 5.0, 0.5


@dataclass
class Check:
    code: str
    ok: bool
    detail: str
    refs: list[str] = field(default_factory=list)


def _bbox(segs):
    xs = [v for s in segs for v in (s[0], s[2])]
    ys = [v for s in segs for v in (s[1], s[3])]
    return (min(xs), min(ys), max(xs), max(ys)) if xs else None


def _pad_rect(p):
    return (p["x"] - p["w"] / 2, p["y"] - p["h"] / 2, p["x"] + p["w"] / 2, p["y"] + p["h"] / 2)


def review(pcb: Path, compiled, fab: dict) -> dict:
    b = read_board(pcb)
    fps = {f["ref"]: f for f in b["footprints"]}
    ex = [v for e in b["edges"] for v in (e[0], e[2])]
    ey = [v for e in b["edges"] for v in (e[1], e[3])]
    X0, Y0, X1, Y1 = min(ex), min(ey), max(ex), max(ey)
    lib = default_library()
    geo = {g.ref: g for g in build_geometry(compiled, {})}
    checks: list[Check] = []

    def world(ref, rc):
        f = fps[ref]
        r = rot_rect(rc, int(round(f["rot"])) % 360)
        return (f["x"] + r[0], f["y"] + r[1], f["x"] + r[2], f["y"] + r[3])

    def near_dist(src, tgt_ref, pin):
        pd = lib.part(compiled.parts[tgt_ref].part).pin(pin)
        tp = [p for p in fps[tgt_ref]["pads"] if pd and p["num"] == pd.number]
        if not tp:
            return None
        net = tp[0]["net"]
        mine = [p for p in fps[src]["pads"] if p["net"] == net] or fps[src]["pads"]
        return min(rect_dist(_pad_rect(a), _pad_rect(t)) for a in mine for t in tp)

    # 1, 2
    budget = int(fab.get("layers", 2))
    checks.append(Check("LAYER_BUDGET", b["copper_layers"] <= budget,
                        f"{b['copper_layers']} bakır katman (profil {budget})"))
    bottom = sorted(r for r, f in fps.items() if f["side"] == "B")
    one_sided = int(getattr(compiled.design.board, "sides", 1)) == 1
    checks.append(Check("SINGLE_SIDE", not (one_sided and bottom),
                        "tüm parçalar üst yüzde" if not bottom else f"alt yüzde: {', '.join(bottom)}", bottom))

    # 3, 4 from block rules
    hot = {(h.instance, r) for h in compiled.hints if h.rule in ("hot_loop", "noisy") for r in h.data.get("parts", [])}
    for h in compiled.hints:
        if h.rule != "near" or "." not in str(h.data.get("to", "")):
            continue
        src, (tref, _, pin) = h.data["part"], str(h.data["to"]).partition(".")
        if src not in fps or tref not in fps:
            continue
        d = near_dist(src, tref, pin)
        if d is None:
            continue
        mx = float(h.data.get("max_mm", 5))
        same = fps[src]["side"] == fps[tref]["side"]
        pd = lib.part(compiled.parts[tref].part).pin(pin)
        power_pin = pd is not None and getattr(pd.type, "value", str(pd.type)) in ("power_in", "power_out")
        code = ("BUCK_HOT_LOOP" if (h.instance, src) in hot else
                "DECAP_PROXIMITY" if src.startswith("C") and power_pin else "NEAR")
        checks.append(Check(code, d <= mx + 1e-6 and same,
                            f"{src} → {tref}.{pin}: {d:.2f} mm (≤ {mx:g}){'' if same else ', farklı yüz'}", [src, tref]))

    # 5 noisy
    env = [r for r, g in geo.items() if g.antenna]
    for h in compiled.hints:
        if h.rule != "noisy":
            continue
        for src in h.data.get("parts", []):
            if src not in fps:
                continue
            a = world(src, geo[src].rect)
            for e in env:
                da = min(rect_dist(a, world(e, k)) for k in geo[e].antenna)
                dm = rect_dist(a, world(e, geo[e].rect))
                checks.append(Check("NOISY_KEEPOUT", da >= ANT_MM - 1e-6 and dm >= MCU_MM - 1e-6,
                                    f"{src}: antene {da:.1f} mm (≥ {ANT_MM:g}), modüle {dm:.1f} mm (≥ {MCU_MM:g})",
                                    [src, e]))

    # 6 UI
    for h in compiled.hints:
        if h.rule == "ui":
            parts = [p for p in h.data.get("parts", []) if p in fps]
            back = [p for p in parts if fps[p]["side"] == "B"]
            checks.append(Check("UI_ACCESS", not back, f"{', '.join(parts)} üst yüzde" if not back
                                else f"alt yüzde: {', '.join(back)}", parts))

    # edge connectors and antenna
    def at_edge(ref):
        g = geo[ref]
        f = fps[ref]
        r = int(round(f["rot"])) % 360
        face = {"+y": (0, g.out_face), "-y": (0, g.out_face), "+x": (g.out_face, 0), "-x": (g.out_face, 0)}[g.out_dir]
        vec = {"+y": (0, 1), "-y": (0, -1), "+x": (1, 0), "-x": (-1, 0)}[g.out_dir]
        fx, fy = rot_pt(*face, r)
        vx, vy = rot_pt(*vec, r)
        px, py = f["x"] + fx, f["y"] + fy
        dist = {"top": (py - Y0, (0, -1)), "bottom": (Y1 - py, (0, 1)), "left": (px - X0, (-1, 0)),
                "right": (X1 - px, (1, 0))}
        best = min(EDGES, key=lambda e: abs(dist[e][0]))
        facing = (round(vx), round(vy)) == dist[best][1]
        return best, dist[best][0], facing

    for h in compiled.hints:
        if h.rule != "edge" or h.data.get("part") not in fps:
            continue
        ref = h.data["part"]
        e, d, facing = at_edge(ref)
        code = "ANTENNA_KEEPOUT" if geo[ref].antenna else "EDGE_CONNECTOR"
        ok = abs(d) <= EDGE_TOL and facing
        detail = f"{ref}: {e} kenarına {d:+.2f} mm, {'dışa bakıyor' if facing else 'içe bakıyor'}"
        if geo[ref].antenna:
            inside = []
            for k in geo[ref].keepouts:
                kr = world(ref, k)
                kr = (max(kr[0], X0), max(kr[1], Y0), min(kr[2], X1), min(kr[3], Y1))
                if kr[2] <= kr[0] or kr[3] <= kr[1]:
                    continue
                for o, f in fps.items():
                    if o != ref and f["crt"] and _overlap(_bbox(f["crt"]), kr) > 1e-6:
                        inside.append(o)
            ok = ok and not inside
            detail += "; keep-out boş" if not inside else f"; keep-out içinde: {', '.join(sorted(set(inside)))}"
        checks.append(Check(code, ok, detail, [ref]))

    order = ["LAYER_BUDGET", "SINGLE_SIDE", "DECAP_PROXIMITY", "BUCK_HOT_LOOP", "NOISY_KEEPOUT", "UI_ACCESS",
             "EDGE_CONNECTOR", "ANTENNA_KEEPOUT", "NEAR"]
    checks.sort(key=lambda c: order.index(c.code))
    summary = {}
    for c in checks:
        s = summary.setdefault(c.code, {"ok": 0, "total": 0})
        s["total"] += 1
        s["ok"] += c.ok
    passed = sum(c.ok for c in checks)
    return {"score": round(100 * passed / max(1, len(checks))), "passed": passed, "total": len(checks),
            "summary": summary, "checks": [asdict(c) for c in checks]}
