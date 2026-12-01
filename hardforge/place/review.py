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
  + APART / RELATIVE / REGION  intent rules from the AI architect or the user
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


DFA_EDGE_SMD, DFA_EDGE_THT = 0.635, 0.254     # mm: 25 mil / 10 mil (Sierra Circuits DFA Handbook 6.5)


def _bbox(segs):
    xs = [v for s in segs for v in (s[0], s[2])]
    ys = [v for s in segs for v in (s[1], s[3])]
    return (min(xs), min(ys), max(xs), max(ys)) if xs else None


def _pad_rect(p):
    return (p["x"] - p["w"] / 2, p["y"] - p["h"] / 2, p["x"] + p["w"] / 2, p["y"] + p["h"] / 2)


def review(pcb: Path, compiled, fab: dict, spec: dict | None = None) -> dict:
    from hardforge.place.spec import build_spec
    spec = spec or build_spec(compiled)
    rules = [r for r in spec["rules"] if not r.get("_invalid")]
    b = read_board(pcb)
    fps = {f["ref"]: f for f in b["footprints"]}
    ex = [v for e in b["edges"] for v in (e[0], e[2])]
    ey = [v for e in b["edges"] for v in (e[1], e[3])]
    X0, Y0, X1, Y1 = min(ex), min(ey), max(ex), max(ey)
    lib = default_library()
    geo = {g.ref: g for g in build_geometry(compiled, {}, spec=spec)}
    checks: list[Check] = []

    def world(ref, rc):
        f = fps[ref]
        r = rot_rect(rc, int(round(f["rot"])) % 360)
        return (f["x"] + r[0], f["y"] + r[1], f["x"] + r[2], f["y"] + r[3])

    def near_dist(src, tgt_ref, pin_number):
        tp = [p for p in fps[tgt_ref]["pads"] if p["num"] == pin_number]
        if not tp:
            return None
        net = tp[0]["net"]
        mine = [p for p in fps[src]["pads"] if p["net"] == net] or fps[src]["pads"]
        return min(rect_dist(_pad_rect(a), _pad_rect(t)) for a in mine for t in tp)

    # 1, 2
    budget = int(fab.get("layers", 2))
    checks.append(Check("LAYER_BUDGET", b["copper_layers"] <= budget,
                        f"{b['copper_layers']} copper layers (profile {budget})"))
    bottom = sorted(r for r, f in fps.items() if f["side"] == "B")
    one_sided = int(getattr(compiled.design.board, "sides", 1)) == 1
    checks.append(Check("SINGLE_SIDE", not (one_sided and bottom),
                        "all parts on the top side" if not bottom else f"on the bottom side: {', '.join(bottom)}", bottom))

    # 3, 4 near rules (block, derived, validated llm/user)
    hot = {x for r in rules if r["type"] in ("hot_loop", "noisy") for x in r.get("parts", [])}
    for r in rules:
        if r["type"] != "near":
            continue
        src, tg = r["part"], r["target"]
        if src not in fps or tg["ref"] not in fps:
            continue
        mx = float(r["dmax"])
        if tg.get("pin"):
            pd = lib.part(compiled.parts[tg["ref"]].part).pin(str(tg["pin"]))
            d = near_dist(src, tg["ref"], pd.number) if pd else None
            if d is None:
                continue
            what = f"{tg['ref']}.{pd.name}"
            power_pin = getattr(pd.type, "value", str(pd.type)) in ("power_in", "power_out")
        else:
            d = rect_dist(_bbox(fps[src]["crt"]), _bbox(fps[tg["ref"]]["crt"]))
            what, power_pin = tg["ref"], False
        same = fps[src]["side"] == fps[tg["ref"]]["side"]
        code = ("BUCK_HOT_LOOP" if src in hot and str(r.get("source", "")).startswith("block:") else
                "DECAP_PROXIMITY" if src.startswith("C") and power_pin else "NEAR")
        tag = "" if str(r.get("source", "")).startswith("block:") else f" [{r.get('source')}]"
        checks.append(Check(code, d <= mx + 1e-6 and same,
                            f"{src} → {what}: {d:.2f} mm (≤ {mx:g}){'' if same else ', other side'}{tag}", [src, tg["ref"]]))

    # 5 noisy
    env = [r for r, g in geo.items() if g.antenna]
    for rr in rules:
        if rr["type"] != "noisy":
            continue
        for src in rr.get("parts", []):
            if src not in fps:
                continue
            a = world(src, geo[src].rect)
            for e in env:
                da = min(rect_dist(a, world(e, k)) for k in geo[e].antenna)
                dm = rect_dist(a, world(e, geo[e].rect))
                amm, mmm = float(rr.get("antenna_mm", ANT_MM)), float(rr.get("module_mm", MCU_MM))
                checks.append(Check("NOISY_KEEPOUT", da >= amm - 1e-6 and dm >= mmm - 1e-6,
                                    f"{src}: {da:.1f} mm to the antenna (≥ {amm:g}), {dm:.1f} mm to the module (≥ {mmm:g})",
                                    [src, e]))

    # 6 UI
    for rr in rules:
        if rr["type"] == "ui":
            parts = [p for p in rr.get("parts", []) if p in fps]
            back = [p for p in parts if fps[p]["side"] == "B"]
            checks.append(Check("UI_ACCESS", not back, f"{', '.join(parts)} on the top side" if not back
                                else f"on the bottom side: {', '.join(back)}", parts))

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

    for rr in rules:
        if rr["type"] != "edge" or rr.get("part") not in fps:
            continue
        ref = rr["part"]
        e, d, facing = at_edge(ref)
        code = "ANTENNA_KEEPOUT" if geo[ref].antenna else "EDGE_CONNECTOR"
        ok = abs(d) <= EDGE_TOL and facing
        detail = f"{ref}: {d:+.2f} mm to the {e} edge, {'facing out' if facing else 'facing in'}"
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
            detail += "; keep-out clear" if not inside else f"; inside the keep-out: {', '.join(sorted(set(inside)))}"
        checks.append(Check(code, ok, detail, [ref]))

    # intent rules (AI architect / user): apart, relative, region — courtyard boxes on the board
    def box(ref):
        return _bbox(fps[ref]["crt"]) or world(ref, geo[ref].rect)

    from hardforge.place.spec import region_rect
    for rr in rules:
        t, tag = rr["type"], f" [{rr.get('source')}]"
        if t == "apart" and all(p in fps for p in rr["parts"]):
            a, c = rr["parts"]
            d = rect_dist(box(a), box(c))
            checks.append(Check("APART", d >= rr["dmin"] - 1e-6, f"{a} ↔ {c}: {d:.1f} mm (≥ {rr['dmin']:g}){tag}", [a, c]))
        elif t == "relative" and rr["part"] in fps and rr["target"]["ref"] in fps:
            a, c = rr["part"], rr["target"]["ref"]
            (ax, ay), (cx, cy) = [((q[0] + q[2]) / 2, (q[1] + q[3]) / 2) for q in (box(a), box(c))]
            e = ((ax - cx - rr.get("dx", 0)) ** 2 + (ay - cy - rr.get("dy", 0)) ** 2) ** 0.5
            tol = rr.get("tol", 2.0)
            checks.append(Check("RELATIVE", e <= tol + 1e-6,
                                f"{a} − {c} = ({ax - cx:.1f}, {ay - cy:.1f}) mm, target ({rr.get('dx', 0):g}, "
                                f"{rr.get('dy', 0):g}) ± {tol:g}{tag}", [a, c]))
        elif t == "height":
            rc = region_rect(rr, {"w": X1 - X0, "h": Y1 - Y0})
            if rc is None:
                continue
            rc = (rc[0] + X0, rc[1] + Y0, rc[2] + X0, rc[3] + Y0)
            inside = [p for p in rr.get("parts", []) if p in fps and
                      min(rc[2], box(p)[2]) - max(rc[0], box(p)[0]) > 0.05 and
                      min(rc[3], box(p)[3]) - max(rc[1], box(p)[1]) > 0.05]
            checks.append(Check("HEIGHT", not inside, f"≤{rr['max_mm']:g} mm zone: no tall part" if not inside else
                                f"≤{rr['max_mm']:g} mm zone: tall parts: {', '.join(inside)}" + tag, inside))
        elif t == "region":
            rc = region_rect(rr, {"w": X1 - X0, "h": Y1 - Y0})
            if rc is None:
                continue
            rc = (rc[0] + X0, rc[1] + Y0, rc[2] + X0, rc[3] + Y0)
            out_ = []
            for p in rr["parts"]:
                if p in fps:
                    q = box(p)
                    o = max(0.0, rc[0] - q[0]) + max(0.0, q[2] - rc[2]) + max(0.0, rc[1] - q[1]) + max(0.0, q[3] - rc[3])
                    if o > 0.05:
                        out_.append(f"{p} {o:.1f} mm")
            checks.append(Check("REGION", not out_, f"{'/'.join(rr['parts'])} inside the region" if not out_ else
                                f"outside the region: {', '.join(out_)}" + ("" if rr.get("hard") else " (soft)") + tag,
                                list(rr["parts"])))

    # DFA (Sierra Circuits DFA Handbook 6.5): part-to-board-edge clearance, 25 mil for surface-mount parts and
    # 10 mil for manually installed (through-hole) ones; edge connectors and antennas sit at the edge by design
    edge_parts = {rr.get("part") for rr in rules if rr["type"] == "edge"}
    short = []
    for ref, f in fps.items():
        if ref in edge_parts or not f["pads"] or ref.startswith("H"):
            continue
        tht = any(pd.get("tht") for pd in f["pads"])
        need = DFA_EDGE_THT if tht else DFA_EDGE_SMD
        d = min(min(pd["x"] - pd.get("w", 0) / 2 - X0, X1 - pd["x"] - pd.get("w", 0) / 2,
                    pd["y"] - pd.get("h", 0) / 2 - Y0, Y1 - pd["y"] - pd.get("h", 0) / 2) for pd in f["pads"])
        if d < need - 1e-6:
            short.append((ref, d, need))
    checks.append(Check("PART_TO_EDGE", not short,
                        "every part's pads ≥ 0.635 mm (SMD) / 0.254 mm (THT) from the board edge" if not short else
                        "; ".join(f"{r}: {d:.2f} mm (≥ {n:g})" for r, d, n in short), [r for r, _, _ in short]))

    order = ["LAYER_BUDGET", "SINGLE_SIDE", "DECAP_PROXIMITY", "BUCK_HOT_LOOP", "NOISY_KEEPOUT", "UI_ACCESS",
             "EDGE_CONNECTOR", "ANTENNA_KEEPOUT", "NEAR",
             "APART", "RELATIVE", "REGION", "HEIGHT", "PART_TO_EDGE"]
    checks.sort(key=lambda c: order.index(c.code))
    summary = {}
    for c in checks:
        s = summary.setdefault(c.code, {"ok": 0, "total": 0})
        s["total"] += 1
        s["ok"] += c.ok
    passed = sum(c.ok for c in checks)
    return {"score": round(100 * passed / max(1, len(checks))), "passed": passed, "total": len(checks),
            "summary": summary, "checks": [asdict(c) for c in checks]}
