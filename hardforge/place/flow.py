"""The placement flow behind `hardforge pcb` (and the AI architect's place tool).

    spec (block + derived + proposed rules) → validate → place → write .kicad_pcb
        → review → routability check → automatic repair → DRC + schematic parity

Returns one report with a status the caller (a person or the AI architect) can act on:

  invalid          the rules do not validate: fix them (every finding has a `fix`)
  failed           no legal placement, unroutable, DRC errors or schematic mismatch
  needs_attention  legal and routable, but some rules are not met or proposals were dropped
  ok               everything passed

Routability repair stays inside the engine (no AI round trip): the parts around the most
congested cells and on the failed connections get extra room (cell inflation), the board is
placed again, and the new placement is kept only when it routes better.
"""
from __future__ import annotations

from collections import Counter
from pathlib import Path
from typing import Optional

INFLATE_MM = 0.5
GROW, GROW_STEPS = 1.08, 3      # auto-sized board: grow when the placement is not legal
REPAIR_ROUNDS = 2
NECK_MM = 2.0                    # a narrower piece of a high-current track up to this long is a neck at a pad
ROUTE_ROUNDS = 1                 # placement↔route rounds (each re-places and re-routes: ~2–3 min)


def run(design_path: Path, out_dir: Optional[Path] = None, size: Optional[tuple] = None, fab: Optional[str] = None,
        placer: str = "engine", seeds: int = 8, iters: int = 120000, rules: Optional[list] = None,
        rules_source: str = "llm", verify: bool = True, route_check: bool = True,
        repair_rounds: int = REPAIR_ROUNDS, changed: Optional[list] = None, route: bool = False,
        critical_first: bool = False, route_rounds: int = ROUTE_ROUNDS, cad: bool = True,
        deep: bool = False) -> dict:
    """changed: incremental (ECO) mode — keep the board already written in out_dir and
    re-place only these parts (designators or block roles), the parts the new rules name,
    parts new to the design, and their neighbourhood.
    route: after a legal placement, route the board (Freerouting + GND pour, M3.1) into
    <name>.routed.kicad_pcb and report it under "routing". When routing leaves open connections
    or copper errors, the parts around them are inflated, the board is placed and routed again
    (up to route_rounds times); a round is kept only if routing and the review do not get worse.
    cad: with a clean route, also write <name>-cad.zip (KiCad project, STEP/GLB, PDFs, ODB++, IPC-2581)."""
    from hardforge.circuit.compiler import Design, compile_design
    from hardforge.eda import kicad_cli
    from hardforge.eda.kicad_pcb import load_fab, write_pcb
    from hardforge.eda.kicad_sch import write_schematic
    from hardforge.place import spec as pspec
    from hardforge.place.review import review

    do_route = route
    src = Path(design_path)
    design = Design.load(src)
    cd = compile_design(design)
    if not cd.ok:
        return {"status": "invalid", "stage": "compile",
                "errors": [{"path": i.path, "message": i.message} for i in cd.issues if i.severity == "error"]}
    size = tuple(size) if size else (tuple(design.board.size) if design.board.size else None)
    size_auto = size is None
    fab = fab or design.board.fab
    fab_rules = load_fab(fab)
    out_dir = Path(out_dir) if out_dir else src.parent / "out"
    sch = out_dir / f"{design.name}.kicad_sch"
    write_schematic(cd, sch)
    have_cli = verify and kicad_cli.available()
    pin_nets = kicad_cli.pin_nets(sch) if have_cli else None

    sp = pspec.build_spec(cd, size)
    pcb = out_dir / f"{design.name}.kicad_pcb"
    prev_pos, eco = None, changed is not None
    if eco:
        from hardforge.eda.kicad_pcb import board_positions
        if not pcb.exists():
            return {"status": "invalid", "stage": "eco",
                    "suggestions": [f"no previous board at {pcb}; run a full placement first"]}
        prev_pos = board_positions(pcb)
        rm = pspec.roles(cd)
        explicit = {rm.get(c, c) for c in changed}
        named = set(explicit)
        for r in rules or []:
            r2 = pspec.resolve_roles(r, cd)
            named |= {x for x in [r2.get("part"), *(r2.get("parts") or []), (r2.get("target") or {}).get("ref")] if x}
        _pin_edges(sp, cd, prev_pos, named)
    findings = pspec.validate(sp, cd)
    if rules:
        findings += pspec.merge_llm_rules(sp, rules, cd, source=rules_source)
    spec_path = pspec.dump(sp, out_dir / f"{design.name}.placement_spec.json")
    spec_rep = {"path": str(spec_path), "rules": len(sp["rules"]),
                "sources": {k: sum(1 for x in sp["rules"] if x.get("source", "").split(":")[0] == k)
                            for k in ("block", "derived", "llm", "user")},
                "findings": [vars(f) for f in findings]}
    if any(f.severity == "error" for f in findings):
        return {"status": "invalid", "stage": "spec", "spec": spec_rep,
                "suggestions": [f"{f.code}: {f.fix}" for f in findings if f.severity == "error" and f.fix]}

    inflate: dict[str, float] = {}
    if eco:
        kept_refs = {x for r in sp["rules"] if str(r.get("source", "")).startswith(("llm", "user"))
                     for x in [r.get("part"), *(r.get("parts") or []), (r.get("target") or {}).get("ref")] if x}
        changed = sorted(explicit | kept_refs | (set(cd.parts) - set(prev_pos)))
        placer = "eco"

    swapped: list = []

    def attempt():
        r = write_pcb(cd, pcb, size=size, fab=fab, pin_nets=pin_nets, placer=placer,
                      seeds=tuple(range(1, (4 if placer == "eco" else seeds) + 1)), iters=iters, spec=sp,
                      inflate=dict(inflate),
                      prev=prev_pos, changed=changed or ())
        if r.swaps:                             # interchangeable pins moved: the schematic follows the board
            apply_swaps(cd, pin_nets, r.swaps)
            swapped.extend(r.swaps)
            write_schematic(cd, sch)
        rv = review(pcb, cd, fab_rules, spec=sp)
        route, ko = None, []
        if route_check and r.fits:
            from hardforge.route.grid import antenna_keepouts, check
            ko = antenna_keepouts(pcb, cd, sp)
            route = check(pcb, fab_rules, ko)
        return r, rv, route, ko

    def undo_swaps(sw):
        """A rejected attempt's board is restored from disk: its pin swaps must leave the design too."""
        if sw:
            apply_swaps(cd, pin_nets, list(reversed(sw)))
            del swapped[len(swapped) - len(sw):]
            write_schematic(cd, sch)

    eco_fallback = None
    if eco:
        base = review(pcb, cd, fab_rules, spec=sp)
        base_failed = base["total"] - base["passed"]
    r, rv, route, ko = attempt()
    if eco and (not r.fits or rv["total"] - rv["passed"] > base_failed):
        # the local edit could not keep the board's quality: place the whole board again
        eco_fallback = {"reason": "not legal" if not r.fits else
                        f"review {rv['passed']}/{rv['total']} worse than before ({base_failed} failing)",
                        "eco_review": f"{rv['passed']}/{rv['total']}"}
        eco_moved = r.moved
        placer = "engine"
        r, rv, route, ko = attempt()
        r.moved = eco_moved
    grown = []
    if size_auto and placer == "engine":
        # the area estimate (~45 % courtyard use) is short for boards with large edge parts (RJ45,
        # terminal blocks): grow an auto-sized board in 8 % steps instead of failing
        for _ in range(GROW_STEPS):
            if r.fits:
                break
            prev_size = r.size
            size = (round(r.size[0] * GROW), round(r.size[1] * GROW))
            r, rv, route, ko = attempt()
            grown.append({"from": list(prev_size), "to": list(size), "legal": r.fits})
    repairs = []
    for rnd in range(repair_rounds):
        if placer != "engine" or route is None or route.ok:
            break
        hot = _hot_parts(pcb, route)
        if not hot:
            break
        saved = {p: p.read_bytes() for p in (pcb, pcb.with_suffix(".kicad_pro")) if p.exists()}
        before = (len(route.failed), route.overflow_cells)
        prev_inflate = dict(inflate)
        for ref in hot:
            inflate[ref] = inflate.get(ref, 0.0) + INFLATE_MM
        r2, rv2, route2, ko2 = attempt()
        after = (len(route2.failed), route2.overflow_cells) if route2 else (10 ** 6, 10 ** 6)
        kept = r2.fits and after < before
        repairs.append({"round": rnd + 1, "inflated": sorted(hot), "mm": INFLATE_MM,
                        "before": {"failed": before[0], "overflow": before[1]},
                        "after": {"failed": after[0], "overflow": after[1]}, "kept": kept})
        if kept:
            r, rv, route, ko = r2, rv2, route2, ko2
        else:                                   # never keep a worse board
            inflate = prev_inflate
            for p, data in saved.items():
                p.write_bytes(data)
            undo_swaps(r2.swaps)
            break

    routing, route_repairs = None, []
    routed = out_dir / f"{design.name}.routed.kicad_pcb"
    if do_route:
        routing = _route(pcb, routed, fab_rules, cd, sp, ko, r.fits, critical_first, r.currents, deep)
        for rnd in range(route_rounds if placer == "engine" else 0):
            if routing.get("skipped") or routing.get("error") or not _route_score(routing):
                break
            hot = _parts_near(pcb, routing.get("problem_points", []))
            if not hot:
                break
            files = (pcb, pcb.with_suffix(".kicad_pro"), routed, routed.with_suffix(".kicad_pro"))
            saved = {p: p.read_bytes() for p in files if p.exists()}
            prev_inflate = dict(inflate)
            for ref, sides in hot.items():
                v = inflate.get(ref, 0.0)
                v = [v] * 4 if isinstance(v, (int, float)) else list(v)
                for s in sides:
                    v[s] += INFLATE_MM
                inflate[ref] = tuple(v)
            r2, rv2, route2, ko2 = attempt()
            rt2 = _route(pcb, routed, fab_rules, cd, sp, ko2, r2.fits, critical_first, r2.currents, deep)
            ok2 = r2.fits and "unconnected" in rt2
            kept = ok2 and _route_score(rt2) < _route_score(routing) and \
                rv2["total"] - rv2["passed"] <= rv["total"] - rv["passed"]
            route_repairs.append({"round": rnd + 1, "inflated": {k: "".join("LTRB"[s] for s in sorted(v))
                                                                  for k, v in hot.items()}, "mm": INFLATE_MM,
                                  "review_failed": [c["code"] for c in rv2["checks"] if not c["ok"]],
                                  **({} if ok2 else {"why": "placement not legal" if not r2.fits
                                                     else rt2.get("skipped") or rt2.get("error")}),
                                  "before": _route_score(routing), "after": _route_score(rt2) if ok2 else None,
                                  "review_after": f"{rv2['passed']}/{rv2['total']}", "kept": kept})
            if kept:
                r, rv, route, ko, routing = r2, rv2, route2, ko2, rt2
            else:                               # never keep a worse board
                inflate = prev_inflate
                for p, data in saved.items():
                    p.write_bytes(data)
                undo_swaps(r2.swaps)
                break

    from hardforge.eda.pcb_preview import preview_svg
    if route is not None:
        preview_svg(pcb, out_dir / f"{design.name}.routecheck.svg", routes=route.paths, keepouts=ko,
                    title=f"routability {route.routed}/{route.connections}")
    marks = {c["refs"][0]: f"{c['code']}: {c['detail']}" for c in rv["checks"] if not c["ok"] and c["refs"]}
    prev = preview_svg(pcb, out_dir / f"{design.name}.placement.svg", marks=marks,
                       title=f"review {rv['passed']}/{rv['total']}")
    report = {"pcb": str(pcb), "size_mm": r.size, "footprints": r.footprints, "nets": r.nets, "fits": r.fits,
              "courtyard_utilisation": round(r.utilisation, 3), "warnings": r.warnings + ([
                  "interchangeable pins reassigned to avoid crossings: "
                  + ", ".join(f"{a}.{b}↔{c}" for a, b, c in swapped)] if swapped and not r.swaps else []),
              "fab_adaptations": r.adaptations, "preview": str(prev), "placement": r.placement, "review": rv,
              "route_check": None if route is None else {
                  "routed": route.routed, "connections": route.connections, "failed": route.failed,
                  "overflow_cells": route.overflow_cells, "length_mm": route.length_mm, "vias": route.vias,
                  "bottom_share": route.bottom_share, "hot_cells_mm": [[round(x, 1), round(y, 1)]
                                                                       for x, y in route.hot_cells[:4]],
                  "gnd_pads_without_via_room": route.gnd_pads_without_via_room},
              "auto_repairs": repairs, "auto_grow": grown, "spec": spec_rep, "mode": "eco" if eco else "full",
              "currents": r.currents}
    if eco:
        from hardforge.eda.kicad_pcb import board_positions
        now = board_positions(pcb)
        report["eco"] = {"changed": changed, "free": r.moved, "fallback_to_full": eco_fallback,
                         "moved": sorted(k for k, v in now.items() if k not in prev_pos or
                                         abs(v[0] - prev_pos[k][0]) > 0.01 or abs(v[1] - prev_pos[k][1]) > 0.01 or
                                         abs(v[2] - prev_pos[k][2]) > 0.1)}
    drc_errors, parity = [], []
    if have_cli:
        d = kicad_cli.pcb_drc(pcb)
        report["drc"] = {k: dict(Counter(v["type"] for v in d[k])) for k in d}
        parity = [v["description"] for v in d["schematic_parity"]]
        report["parity"] = parity
        report["svg"] = str(kicad_cli.export_pcb_svg(pcb, out_dir / f"{design.name}.pcb.svg"))
        drc_errors = [v for v in d["violations"] if v["severity"] == "error"]
    if do_route:
        if routing.get("pcb") and Path(routing["pcb"]).exists():
            grounds = [n["name"] for n in sp["nets"] if n.get("kind") == "ground"]
            routing = _finish_open(routing, fab_rules, "GND" if "GND" in grounds or not grounds else grounds[0],
                                   avoid=sorted({r["net"] for r in sp["rules"] if r["type"] == "noisy" and r.get("net")}))
        report["routing"] = routing
        report["route_repairs"] = route_repairs
        rt = routing
        if rt.get("pcb") and Path(rt["pcb"]).exists():
            try:                                # routed copper view (both layers) for the result page
                report["routed_svg"] = str(kicad_cli.export_pcb_svg(
                    Path(rt["pcb"]), out_dir / f"{design.name}.routed.svg",
                    layers="B.Cu,F.Cu,F.SilkS,Edge.Cuts"))
                if rt.get("open_connections"):
                    mark_open(Path(report["routed_svg"]), rt["open_connections"])
            except Exception:
                pass
            from hardforge.route import emc
            grounds = [n["name"] for n in sp["nets"] if n.get("kind") == "ground"]
            report["emc"] = emc.check(Path(rt["pcb"]), emc.critical_nets(sp, cd),
                                      "GND" if "GND" in grounds or not grounds else grounds[0], ko,
                                      hv=getattr(r, "hv", None))
        if rt.get("pcb") and not rt.get("unconnected") and not rt.get("errors"):
            # manufacturing files only for a clean board: an open connection must never reach a fab
            from hardforge.fab.export import export
            try:
                report["fab"] = export(Path(rt["pcb"]), out_dir / "fab", fab_rules,
                                       lcsc=src.parent / f"{design.name}.lcsc.csv")
            except RuntimeError as e:
                report["fab"] = {"status": "failed", "errors": [{"type": "EXPORT", "detail": str(e)}]}
        if cad and rt.get("pcb") and Path(rt["pcb"]).exists():
            # the CAD package always: with an open connection left, the KiCad project is how the user
            # finishes the board by hand
            from hardforge.fab.cad import package
            report["cad"] = package(Path(rt["pcb"]), sch, out_dir, design.name)
            if rt.get("unconnected") or rt.get("errors"):
                report["cad"]["note"] = "routing incomplete: finish the remaining connections by hand in the KiCad project"
    kept = {x.get("id") for x in sp["rules"]}
    dropped = [f for f in findings if f.rule and f.rule.startswith(("llm", "user")) and f.rule not in kept]
    report.update(_status(report, dropped, drc_errors, parity))
    return report


def apply_swaps(cd, pin_nets: Optional[dict], swaps) -> None:
    """Exchange the nets of interchangeable pins (PcbResult.swaps) in the compiled design and in KiCad's
    pin→net map, so the schematic written next and the parity check match the board."""
    for ref, a, b in swaps:
        na = nb = None
        for net in cd.board.nets.values():
            for node in net.nodes:
                if node.ref == ref and node.pin in (a, b):
                    if node.pin == a:
                        na = node
                    else:
                        nb = node
        if na is not None and nb is not None:
            na.pin, nb.pin, na.function, nb.function = nb.pin, na.pin, nb.function, na.function
        elif na is not None or nb is not None:          # one pin unconnected: the net moves to the other pin
            from hardforge.circuit.library import default_library
            names = {x.number: x.name for x in default_library().part(cd.parts[ref].part).pins}
            node = na or nb
            node.pin = b if node is na else a
            node.function = names.get(node.pin, node.function)
        if pin_nets is not None:
            ka, kb = (ref, a), (ref, b)
            va, vb = pin_nets.pop(ka, None), pin_nets.pop(kb, None)
            if vb is not None:
                pin_nets[ka] = _nc_name(cd, ref, a, b, vb)
            if va is not None:
                pin_nets[kb] = _nc_name(cd, ref, b, a, va)
        nc = getattr(cd, "no_connects", None)
        if nc is not None:                              # an unused position's no-connect flag moves with it
            ea, eb = f"{ref}.{a}", f"{ref}.{b}"
            nc[:] = [eb if k == ea else ea if k == eb else k for k in nc]


def _nc_name(cd, ref: str, new: str, old: str, net: str) -> str:
    """KiCad names a no-connect pin's net after the pin ("unconnected-(J3-Pin_2-Pad2)"): when it moves to
    another pin the name must follow, or schematic parity reports a net conflict."""
    if not net.startswith("unconnected-(") or f"-Pad{old})" not in net:
        return net
    from hardforge.circuit.library import default_library
    names = {x.number: x.name for x in default_library().part(cd.parts[ref].part).pins}
    return f"unconnected-({ref}-{names.get(new, new)}-Pad{new})"


def _pin_edges(sp: dict, cd, prev_pos: dict, named: set) -> None:
    """ECO: an edge part that is not being changed stays on the edge it is on now."""
    from hardforge.place.engine import build_geometry, rot_pt
    vec = {"+y": (0, 1), "-y": (0, -1), "+x": (1, 0), "-x": (-1, 0)}
    side_of = {(0, -1): "top", (0, 1): "bottom", (-1, 0): "left", (1, 0): "right"}
    geo = {g.ref: g for g in build_geometry(cd, {})}
    for r in sp["rules"]:
        ref = r.get("part")
        if r["type"] != "edge" or r.get("side") or ref in named or ref not in prev_pos or ref not in geo:
            continue
        vx, vy = rot_pt(*vec[geo[ref].out_dir], int(round(prev_pos[ref][2])) % 360)
        r["side"] = side_of.get((round(vx), round(vy)))
        r["why"] = (r.get("why", "") + " [eco: kept on its current edge]").strip()


def _route_score(rt: dict) -> int:
    return (rt.get("unconnected") or 0) + (rt.get("errors") or 0)


def _parts_near(pcb: Path, points, radius: float = 1.5) -> dict[str, set[int]]:
    """Multi-pin parts with a pad of the problem's net within `radius` mm of a routing problem
    (net, x, y): an open connection's end or a copper error (any net when it has none).
    Returns {ref: sides} with the sides (0 left, 1 top, 2 right, 3 bottom, in the footprint's own
    frame) those pads are on: only they get extra room, so decoupling capacitors on the other
    sides keep their place. Connectors stay (they sit on the edge); 2–3 pin passives stay."""
    from hardforge.eda.pcb_preview import _rot, read_board
    out: dict[str, set[int]] = {}
    for f in read_board(pcb)["footprints"]:
        if len({p["num"] for p in f["pads"]}) <= 3 or f["ref"].startswith(("J", "SW")):
            continue
        for p in f["pads"]:
            if any((not net or p.get("net", "").lstrip("/") == net.lstrip("/"))
                   and abs(p["x"] - x) <= radius + p["w"] / 2 and abs(p["y"] - y) <= radius + p["h"] / 2
                   for net, x, y in points):
                dx, dy = _rot(p["x"] - f.get("x", 0.0), p["y"] - f.get("y", 0.0), -f.get("rot", 0.0))
                side = (2 if dx > 0 else 0) if abs(dx) >= abs(dy) else (3 if dy > 0 else 1)
                out.setdefault(f["ref"], set()).add(side)
    return dict(sorted(out.items()))


def _hot_parts(pcb: Path, route, radius: float = 2.0, top: int = 4) -> list[str]:
    """Multi-pin, non-connector parts next to the most contested cells or on a failed
    connection. Passives are not inflated: extra room around a decoupling capacitor would
    break its proximity rule."""
    from hardforge.eda.pcb_preview import read_board
    b = read_board(pcb)
    out = set()
    failed_refs = {p.split(".")[0] for f in route.failed for p in f.split(": ", 1)[-1].split("→")}
    for f in b["footprints"]:
        if len({p["num"] for p in f["pads"]}) <= 3 or f["ref"].startswith(("J", "SW")) or not f["crt"]:
            continue
        xs = [v for s in f["crt"] for v in (s[0], s[2])]
        ys = [v for s in f["crt"] for v in (s[1], s[3])]
        box = (min(xs) - radius, min(ys) - radius, max(xs) + radius, max(ys) + radius)
        if f["ref"] in failed_refs or any(box[0] <= x <= box[2] and box[1] <= y <= box[3]
                                          for x, y in route.hot_cells[:top]):
            out.add(f["ref"])
    return sorted(out)


def critical_nets(cd, sp: dict, fab_rules: dict) -> list[str]:
    """Nets routed first with critical_first: differential pairs and power nets (no ground)."""
    from fnmatch import fnmatch
    pats = (fab_rules.get("netclasses", {}).get("Power") or {}).get("patterns", [])
    nets = {n for r in sp["rules"] if r["type"] == "diff_pair" for n in r.get("nets", [])}
    nets |= {n["name"] for n in sp["nets"] if n.get("kind") == "power" or any(fnmatch(n["name"], p) for p in pats)}
    from hardforge.place.spec import is_ground
    # block-local nets ('/eth/ETH_TX_P') are '/eth_ETH_TX_P' on the board
    return sorted({"/" + n[1:].replace("/", "_") if n.count("/") > 1 else n for n in nets if not is_ground(n)})


def _route(pcb: Path, out: Path, fab_rules: dict, cd, sp: dict, ko: list, fits: bool, critical_first: bool,
           currents: Optional[dict] = None, deep: bool = False) -> dict:
    """deep: when the two parallel variants leave an open connection, a second wave with more rip-up
    rounds runs (freeroute.ESCALATION; ~2× time, measured on BM1: clean 0/5 → 1/4, mean open 1.8 → 1.25;
    gateway example, 86 parts: open 6 → 4, routing 391 s → 1106 s, EMC return-path checks worse — on dense
    two-layer boards a better placement pays more than extra rip-up)."""
    from hardforge.route import freeroute
    if not fits:
        return {"ok": False, "skipped": "placement is not legal"}
    if not freeroute.available():
        return {"ok": False, "skipped": f"Freerouting not installed: hardforge route-install ({freeroute.JAR_URL})"}
    if not ko:
        from hardforge.route.grid import antenna_keepouts
        ko = antenna_keepouts(pcb, cd, sp)
    grounds = [n["name"] for n in sp["nets"] if n.get("kind") == "ground"]
    pour = "GND" if "GND" in grounds or not grounds else grounds[0]
    widths = {n: {"target": c["width_mm"], "need": c["need_mm"]} for n, c in (currents or {}).items() if n != pour}
    from hardforge.route.quality import SKEW_MM
    pairs = [{**r, "max_skew_mm": r.get("max_skew_mm", next((v for k, v in SKEW_MM.items()
                                                             if k in r["nets"][0].upper()), None))}
             for r in sp["rules"] if r["type"] == "diff_pair" and len(r.get("nets", [])) == 2]
    heat = [{"ref": r["part"], "mm2": float(r["copper_mm2"])} for r in sp["rules"]
            if r["type"] == "heat" and r.get("copper_mm2") and not r.get("_invalid")]
    rt = freeroute.route_best(pcb, out, fab_rules, ko, pour_net=pour, widths=widths, pairs=pairs, heat=heat,
                              loops=[r["parts"] for r in sp["rules"] if r["type"] == "hot_loop"
                                     and not r.get("_invalid")],
                              critical=critical_nets(cd, sp, fab_rules) if critical_first else None,
                              escalate=freeroute.ESCALATION if deep else ())
    if rt.get("pcb") and Path(rt["pcb"]).exists():
        from hardforge.route.quality import switch_nodes
        rt["switch_nodes"] = switch_nodes(Path(rt["pcb"]), sp["rules"])
    return rt


def mark_open(svg: Path, opens: list[dict]) -> None:
    """Draw each open connection on the routed board SVG (board millimetres, as KiCad exports it): a cyan dashed
    line between its two ends, a ring on each end and the net name (cyan stands out on the red pour)."""
    parts = ['<g id="hf-open" fill="none" stroke="#00e5ff" stroke-width="0.35">']    # cyan: the pour is red
    for o in opens:
        e = o["ends"]
        if len(e) >= 2:
            parts.append(f'<line x1="{e[0]["x"]}" y1="{e[0]["y"]}" x2="{e[1]["x"]}" y2="{e[1]["y"]}" '
                         f'stroke-dasharray="0.6 0.4"/>')
        for p in e:
            parts.append(f'<circle cx="{p["x"]}" cy="{p["y"]}" r="1.2"/>')
        if e:
            name = o["net"].replace("&", "&amp;").replace("<", "&lt;")
            parts.append(f'<text x="{e[0]["x"] + 1.4}" y="{e[0]["y"] - 1.4}" fill="#00e5ff" stroke="#002b36" '
                         f'stroke-width="0.25" paint-order="stroke" font-size="1.8" font-weight="bold" '
                         f'font-family="sans-serif">{name}</text>')
    parts.append("</g>")
    text = svg.read_text()
    i = text.rfind("</svg>")
    if i > 0:
        svg.write_text(text[:i] + "".join(parts) + text[i:])


def _open_list(d: dict) -> list[dict]:
    """Open connections for the user: net, the two ends and where they are (mm, board coordinates)."""
    from hardforge.route import freeroute
    out = []
    for pair in freeroute._unconnected(d):
        ends = [{"item": it.get("description", ""), "x": round(it["pos"]["x"], 2), "y": round(it["pos"]["y"], 2)}
                for it in pair if it.get("pos")]
        out.append({"net": freeroute._net_of(pair[0]).lstrip("/"), "ends": ends})
    return out


def _finish_open(rt: dict, fab_rules: dict, pour: str, avoid: list | None = None) -> dict:
    """The routing left open connections and no copper error: route what the finish step can (each kept only
    if KiCad DRC agrees; around, not under, the switch nodes `avoid`), then list what is still open so the user
    can close it in KiCad."""
    from collections import Counter

    from hardforge.route import finish, freeroute
    pcb = Path(rt["pcb"])
    if rt.get("unconnected") and not rt.get("errors"):
        fin = finish.finish(pcb, pcb.with_name(pcb.stem + ".finish.kicad_pcb"), fab_rules, pour_net=pour,
                            avoid=avoid)
        rt = {**rt, "finish": {k: fin[k] for k in ("open_before", "open_after", "kept")}}
        if fin["kept"]:
            import shutil
            shutil.copy(pcb.with_name(pcb.stem + ".finish.kicad_pcb"), pcb)
            freeroute._clean(pcb, pour, trim=True)     # the new track may leave the old one's end hanging
            d = freeroute._drc(pcb)
            unc = freeroute._unconnected(d)
            errors = [v for v in d["violations"] if v["severity"] == "error"]
            rt.update({"ok": not unc and not errors, "unconnected": len(unc),
                       "unconnected_nets": dict(Counter(freeroute._net_of(p[0]) for p in unc)),
                       "violations": dict(Counter(v["type"] for v in d["violations"])), "errors": len(errors),
                       "problem_points": sorted({(n, round(x, 2), round(y, 2))
                                                 for n, (x, y) in freeroute._problems(d, pour)}),
                       "open_connections": _open_list(d)})
            return rt
    if rt.get("unconnected"):
        rt = {**rt, "open_connections": _open_list(freeroute._drc(pcb))}
    return rt


def _emc_text(c: dict) -> str:
    """One line for a failed EMC check, with the fix."""
    t = c["code"]
    if t == "RETURN_PATH":
        return (f"{c['net']}: {c['no_plane_mm']} of {c['length_mm']} mm has no ground under it (longest "
                f"{c['longest_gap_mm']} mm): route it over the pour or move the tracks that split the plane")
    if t == "ESD_DISTANCE":
        return (f"{c['pin']} ({c['net']}) is {c['distance_mm']} mm from its protector {c['protector']}: "
                f"place the protector next to the connector pin")
    if t == "EDGE_STITCH":
        gaps = {w["side"]: w["gaps_over_mm"] for w in c["sides"] if w["gaps_over_mm"]}
        return f"edge ground vias further apart than {c['limit_mm']} mm {gaps}: add stitching vias along the edge"
    if t == "CRYSTAL":
        return (f"crystal {c['part']}: {c['track_mm']} mm of oscillator track (limit {c['limit_mm']})"
                + (f", signals under it: {', '.join(c['signals_under'])}" if c["signals_under"] else "")
                + ": move it next to the MCU's OSC pins and keep other tracks out from under it")
    if t == "HV_CLEARANCE":
        return (f"high-voltage net {c['net']} is closer than {c['clearance_mm']} mm to {', '.join(c['too_close'])}: "
                f"move those parts / tracks away or put the relay and its terminal at a board edge of their own")
    if t == "EDGE_SIGNAL":
        return f"{c['net']} runs {c['edge_mm']} mm from the board edge: keep critical tracks ≥1 mm inside"
    return str(c)


def _status(rep: dict, dropped, drc_errors, parity) -> dict:
    sugg: list[str] = []
    viol = [c for c in rep["review"]["checks"] if not c["ok"]]
    route = rep["route_check"]
    if not rep["fits"]:
        w, h = rep["size_mm"]
        sugg.append(f"no legal placement on {w:g}×{h:g} mm (courtyards {100 * rep['courtyard_utilisation']:.0f}%): "
                    f"enlarge the board (~{w * 1.08:.0f}×{h * 1.08:.0f} mm), allow two-sided assembly or relax rules")
    if route and (route["failed"] or route["overflow_cells"]):
        sugg.append(f"{len(route['failed'])} connections unroutable after automatic repair; congested around "
                    f"{route['hot_cells_mm'][:2]} mm: enlarge the board, spread the parts there (region/apart) "
                    "or use 4 layers")
    for c in viol:
        if c["code"] in ("DECAP_PROXIMITY", "NEAR", "BUCK_HOT_LOOP"):
            sugg.append(f"{c['detail']}: the target is crowded; loosen dmax slightly or move a neighbour away")
        elif c["code"] in ("APART", "RELATIVE", "REGION"):
            sugg.append(f"{c['detail']}: intent rule not met; relax it or explain the trade-off to the user")
    for f in dropped:
        sugg.append(f"proposed rule {f.rule} dropped ({f.code}): {f.fix or f.message}")
    rt = rep.get("routing") or {}
    route_open = bool(rt) and not rt.get("skipped") and (rt.get("unconnected") or rt.get("errors"))
    if rt and rt.get("router_failed"):
        sugg.append(f"Freerouting did not run in stages {rt['router_failed']} (see route_work/*/work/*.log): "
                    f"check Java (a full JRE with AWT, not -headless) and xvfb")
    if route_open:
        sugg.append(f"routing left {rt.get('unconnected')} connections open and {rt.get('errors')} DRC errors "
                    f"({rt.get('unconnected_nets')}): spread the parts there, enlarge the board or finish by hand")
    narrow = {n: c for n, c in ((rt.get("current") or {}).items() if rt else ())
              if c["longest_narrow_mm"] > NECK_MM}
    for n, c in narrow.items():
        sugg.append(f"{n}: {c['narrow_mm']} mm of track is narrower than the {c['need_mm']} mm its current needs "
                    f"(longest piece {c['longest_narrow_mm']} mm"
                    + (f"; copper strap reached {c['strap_min_mm']} mm" if c.get("strap_min_mm") is not None else "")
                    + "): give it room (move parts apart) or route it on two layers")
    skewed = [d for d in (rt.get("diff_pairs") or []) if not d["ok"]] if rt else []
    for d in skewed:
        sugg.append(f"differential pair {'/'.join(d['nets'])}: lengths {d['length_mm']} mm differ by {d['skew_mm']} mm "
                    f"(limit {d['max_skew_mm']}): place the connector and its transceiver in line, or add a meander by hand")
    for sw in (rt.get("switch_nodes") or []) if rt else []:
        if not sw["ok"]:
            sugg.append(f"switching node {sw['net']}: {sw['length_mm']} mm of copper, {sw['vias']} via(s) "
                        f"(aim ≤ {sw['limit_mm']:g} mm, no via): move the inductor next to the converter's switch pin")
    emc_bad = [c for c in (rep.get("emc") or {}).get("checks", []) if not c["ok"]]
    for c in emc_bad[:3]:
        sugg.append("EMC " + _emc_text(c))
    hr = (rt.get("heat") or {}) if rt else {}
    for h in hr.get("parts", []):
        if "got_mm2" in h and h["got_mm2"] < h["need_mm2"] * 0.9:
            sugg.append(f"{h['ref']}: thermal copper {h['got_mm2']}/{h['need_mm2']} mm² on {h['net']}"
                        f"{'' if hr.get('kept') else ' (not added: ' + str(hr.get('why')) + ')'}: give the part room "
                        f"or add copper + vias on the other layer")
    fb = rep.get("fab") or {}
    for e in fb.get("errors", []):
        sugg.append(f"manufacturing check {e['type']}: {e}")
    for w in fb.get("warnings", []):
        if w.get("fix") and w["type"] != "CPL_ROTATION_UNVERIFIED":
            sugg.append(f"{w['type']}: {w['fix']}")
    if not rep["fits"] or (route and (route["failed"] or route["overflow_cells"])) or drc_errors or parity:
        status = "failed"
    elif viol or dropped or route_open or narrow or skewed or emc_bad or fb.get("status") == "failed":
        status = "needs_attention"
    else:
        status = "ok"
    return {"status": status, "violations": [{"code": c["code"], "detail": c["detail"], "refs": c["refs"]} for c in viol],
            "suggestions": sugg[:8]}
