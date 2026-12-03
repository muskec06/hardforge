"""HardForge command line."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from hardforge import __version__
from hardforge.core.events import EventLog
from hardforge.core.project import Project

_SEV_ICON = {"error": "✖", "warning": "▲", "info": "•"}


def _load(args) -> tuple[Project, EventLog]:
    proj = Project(args.project)
    log = EventLog(proj.build_dir / "events.jsonl")
    return proj, log


def _board(proj: Project):
    from hardforge.eda.kicad_netlist import load_netlist
    return load_netlist(proj.path(proj.config.netlist))


def cmd_info(args) -> int:
    proj, log = _load(args)
    board = _board(proj)
    log.emit("cli.info", project=proj.config.name)
    mcus = board.mcus()
    data = {
        "project": proj.config.name,
        "root": str(proj.root),
        "netlist": proj.config.netlist,
        "components": len(board.components),
        "nets": len(board.nets),
        "mcu": [f"{m.ref} {m.value}" for m in mcus],
        "by_prefix": {},
    }
    for c in board.components.values():
        data["by_prefix"][c.prefix] = data["by_prefix"].get(c.prefix, 0) + 1
    if args.json:
        print(json.dumps(data, indent=2, ensure_ascii=False))
    else:
        print(f"Project   : {data['project']}  ({data['root']})")
        print(f"Netlist   : {data['netlist']}")
        print(f"Components: {data['components']}   Nets: {data['nets']}")
        print(f"MCU       : {', '.join(data['mcu']) or '— (no known MCU)'}")
        print("By prefix : " + ", ".join(f"{k}={v}" for k, v in sorted(data["by_prefix"].items())))
    return 0


def _is_kicad_design(p: Path) -> bool:
    return p.is_file() or (p.is_dir() and not (p / "hardforge.yaml").exists() and any(p.glob("*.kicad_pro")))


def cmd_check(args) -> int:
    from hardforge.eda.checks import run_checks, summarize
    from hardforge.eda.sch_review import load_design
    if _is_kicad_design(Path(args.project)):     # an existing KiCad schematic/netlist, not a HardForge project
        try:
            board = load_design(args.project)
        except (RuntimeError, ValueError) as e:
            print(f"error: {e}", file=sys.stderr)
            return 2
        findings = run_checks(board, getattr(args, "mcu", None))
        log = None
        if not args.json:
            print(f"{args.project}: {len(board.components)} parts, {len(board.nets)} nets, "
                  f"MCU {', '.join(m.ref + ' ' + m.value for m in board.mcus()) or 'none recognised'}")
    else:
        proj, log = _load(args)
        board = _board(proj)
        findings = run_checks(board, proj.config.mcu_ref)
    summ = summarize(findings)
    if log:
        log.emit("check.done", summary=summ, findings=[f.to_dict() for f in findings])
    if args.json:
        print(json.dumps({"summary": summ, "findings": [f.to_dict() for f in findings]}, indent=2, ensure_ascii=False))
    else:
        for f in sorted(findings, key=lambda f: ("error", "warning", "info").index(f.severity)):
            print(f"{_SEV_ICON[f.severity]} {f.severity.upper():7} {f.code:22} {f.message}")
            if f.suggestion:
                print(f"{'':32}→ {f.suggestion}")
        print(f"\nSummary: {summ['error']} errors, {summ['warning']} warnings")
    return 1 if summ["error"] else 0


def cmd_pinmap(args) -> int:
    from hardforge.eda.pinmap import build_pinmap, render_header
    proj, log = _load(args)
    board = _board(proj)
    pm = build_pinmap(board, proj.config.mcu_ref)
    header = render_header(pm, proj.config.netlist)
    out = proj.firmware_dir / proj.config.firmware.pin_header
    if args.json:
        print(json.dumps(pm.to_dict(), indent=2, ensure_ascii=False))
    else:
        print(f"{pm.mcu_ref} {pm.mcu_value} ({pm.family})")
        for p in pm.pins:
            if p.role in ("power", "ground"):
                continue
            flag = "" if p.valid else f"   ✖ {p.problem}"
            print(f"  {p.pin_number:>3} {p.pin_name:6} {p.role:9} {p.peripheral:7} {p.symbol}{flag}")
        for d in pm.devices:
            addr = f"0x{d.address:02X}" if d.address is not None else "?"
            print(f"  [device] {d.ref} {d.part} {d.bus or '-'} @ {addr}")
    if not args.dry_run:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(header, encoding="utf-8")
        log.emit("pinmap.written", path=str(out.relative_to(proj.root)))
        if not args.json:
            print(f"\n→ {out.relative_to(proj.root)} written")
    return 1 if pm.problems else 0


def cmd_blocks(args) -> int:
    from hardforge.circuit.library import default_library
    lib = default_library()
    if args.json:
        print(json.dumps([b.summary() for b in lib.blocks.values()], indent=2, ensure_ascii=False))
        return 0
    for b in lib.blocks.values():
        print(f"{b.name:20} {b.title}")
        ports = ", ".join(f"{k}{'?' if p.optional else ''}" for k, p in b.ports.items())
        print(f"{'':20} ports: {ports}" + (f"  (+ pins of {b.expose})" if b.expose else ""))
        if b.params:
            print(f"{'':20} parameters: " + ", ".join(f"{k}={p.default}" for k, p in b.params.items()))
    print(f"\n{len(lib.blocks)} blocks, {len(lib.parts)} parts")
    return 0


def cmd_compile(args) -> int:
    from hardforge.circuit.compiler import Design, compile_design
    from hardforge.eda.checks import run_checks, summarize
    from hardforge.eda.kicad_export import to_kicad_xml
    src = Path(args.design)
    design = Design.load(src)
    cd = compile_design(design)
    out_dir = Path(args.out) if args.out else src.parent / "out"
    findings = run_checks(cd.board) if cd.ok else []
    report = {"design": design.name, **cd.to_dict(),
              "checks": {"summary": summarize(findings), "findings": [f.to_dict() for f in findings]}}
    if cd.ok:
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / f"{design.name}.net").write_text(to_kicad_xml(cd.board), encoding="utf-8")
        (out_dir / f"{design.name}.report.json").write_text(json.dumps(report, indent=2, ensure_ascii=False),
                                                           encoding="utf-8")
    if args.json:
        print(json.dumps(report, indent=2, ensure_ascii=False))
        return 0 if cd.ok and not summarize(findings)["error"] else 1
    for i in cd.issues:
        print(f"{_SEV_ICON[i.severity]} {i.severity.upper():7} {i.path}: {i.message}")
    if not cd.ok:
        print("\nCompilation failed.")
        return 1
    print(f"Design   : {design.name}  ({len(cd.board.components)} parts, {len(cd.board.nets)} nets)")
    for inst in design.blocks:
        print(f"  {inst:8} {design.blocks[inst].block:20} {' '.join(cd.refs_of(inst))}")
    for inst, runs in cd.calcs.items():
        for r in runs:
            shown = ", ".join(f"{k}={v}" for k, v in list(r["result"].items())[:4])
            setp = ("  → " + ", ".join(f"{k}={v}" for k, v in r["set"].items())) if r["set"] else ""
            print(f"  calc {inst}.{r['fn']}: {shown}{setp}")
    if cd.pin_assignments:
        print("Pin assignment: " + ", ".join(f"{k.split('@', 1)[1]}→{v}" for k, v in cd.pin_assignments.items()))
    for f in findings:
        print(f"{_SEV_ICON[f.severity]} {f.severity.upper():7} {f.code:22} {f.message}")
    s = summarize(findings)
    print(f"Checks: {s['error']} errors, {s['warning']} warnings")
    print(f"→ {out_dir / (design.name + '.net')}  (KiCad Pcbnew: File > Import > Netlist)")
    return 1 if s["error"] else 0


def cmd_schematic(args) -> int:
    from hardforge.circuit.compiler import Design, compile_design
    from hardforge.eda import kicad_cli
    from hardforge.eda.kicad_sch import write_schematic
    src = Path(args.design)
    design = Design.load(src)
    cd = compile_design(design)
    if not cd.ok:
        for i in cd.issues:
            print(f"{_SEV_ICON[i.severity]} {i.severity.upper():7} {i.path}: {i.message}")
        print("Compilation failed; no schematic written.")
        return 1
    out_dir = Path(args.out) if args.out else src.parent / "out"
    sch = out_dir / f"{design.name}.kicad_sch"
    r = write_schematic(cd, sch)
    report = {"schematic": str(sch), "paper": r.sheet, "symbols": r.symbols, "labels": r.labels,
              "power_symbols": r.power_symbols, "no_connects": r.no_connects, "pwr_flags": r.pwr_flags,
              "warnings": r.warnings}
    rc = 0
    if kicad_cli.available() and not args.no_verify:
        viol = kicad_cli.erc(sch)
        rt = kicad_cli.roundtrip(cd.board, sch)
        svg = kicad_cli.export_svg(sch, out_dir)
        report.update(erc=[{k: v.get(k) for k in ("severity", "type", "description")} for v in viol],
                      roundtrip=[f.to_dict() for f in rt], svg=str(svg))
        rc = 1 if rt or any(v["severity"] == "error" for v in viol) else 0
    if args.json:
        print(json.dumps(report, indent=2, ensure_ascii=False))
        return rc
    print(f"Schematic: {sch}  ({r.sheet}, {r.symbols} symbols, {r.labels} labels, "
          f"{r.power_symbols} power symbols, {r.no_connects} NC, {r.pwr_flags} PWR_FLAG)")
    for w in r.warnings:
        print(f"▲ {w}")
    if "erc" in report:
        print(f"ERC     : {len(report['erc'])} violations")
        for v in report["erc"]:
            print(f"    {v['severity']:8} {v['type']:24} {v['description']}")
        print(f"Parity  : {'complete (compiler nets = schematic nets)' if not report['roundtrip'] else ''}")
        for f in report["roundtrip"]:
            print(f"    ✖ {f['message']}")
        print(f"View    : {report['svg']}")
    else:
        print("no kicad-cli: ERC and read-back skipped")
    return rc


def cmd_pcb(args) -> int:
    from hardforge.place import flow
    size = None
    if args.size:
        w, _, h = args.size.lower().partition("x")
        size = (float(w), float(h))
    rules = None
    if args.rules:
        extra = json.loads(Path(args.rules).read_text(encoding="utf-8"))
        rules = extra.get("rules", extra) if isinstance(extra, dict) else extra
    rep = flow.run(Path(args.design), out_dir=Path(args.out) if args.out else None, size=size, fab=args.fab,
                   placer=args.placer, seeds=args.seeds, iters=args.iters, rules=rules,
                   rules_source=args.rules_source, verify=not args.no_verify,
                   route_check=not args.no_route_check, repair_rounds=0 if args.no_repair else flow.REPAIR_ROUNDS,
                   changed=None if args.eco is None else [x for x in args.eco.split(",") if x],
                   route=args.route, critical_first=args.critical_first, deep=args.deep,
                   route_rounds=args.route_rounds, cad=not args.no_cad)
    rc = {"ok": 0, "needs_attention": 2}.get(rep["status"], 1)
    if args.json:
        print(json.dumps(rep, indent=2, ensure_ascii=False))
        return rc
    icon = {"ok": "✔", "needs_attention": "▲", "failed": "✖", "invalid": "✖"}[rep["status"]]
    if rep["status"] == "invalid":
        for e in rep.get("errors", []):
            print(f"✖ {e['path']}: {e['message']}")
        for f in rep.get("spec", {}).get("findings", []):
            print(f"{_SEV_ICON.get(f['severity'], '•')} spec {f['code']}: {f['message']}"
                  + (f"  → {f['fix']}" if f.get("fix") else ""))
        print(f"{icon} status: invalid ({rep['stage']}) — no board written.")
        return rc
    sp = rep["spec"]
    print(f"Board   : {rep['pcb']}  ({rep['size_mm'][0]:g}×{rep['size_mm'][1]:g} mm, {rep['footprints']} footprint, "
          f"{rep['nets']} nets, courtyards fill {100 * rep['courtyard_utilisation']:.0f} %)")
    for w in rep["warnings"]:
        print(f"  {w}" if w.startswith("clusters:") else f"▲ {w}")
    for a in rep["fab_adaptations"]:
        print(f"  fab adaptation: {a}")
    src = sp["sources"]
    print(f"Rules   : {sp['rules']} (block {src['block']}, derived {src['derived']}, LLM {src['llm']}, "
          f"user {src['user']}) → {sp['path']}")
    for f in sp["findings"]:
        print(f"  {_SEV_ICON.get(f['severity'], '•')} spec {f['code']}: {f['message']}"
              + (f"  → {f['fix']}" if f.get("fix") else ""))
    rv = rep["review"]
    print(f"Review  : {rv['passed']}/{rv['total']} checks (score {rv['score']})  " +
          "  ".join(f"{k} {v['ok']}/{v['total']}" for k, v in rv["summary"].items()))
    for c in rv["checks"]:
        if not c["ok"]:
            print(f"  ✖ {c['code']:16} {c['detail']}")
    route = rep["route_check"]
    if route is not None:
        print(f"Routability: {route['routed']}/{route['connections']} connections, overflow {route['overflow_cells']} "
              f"cells, {route['length_mm']} mm of track, {route['vias']} vias, bottom layer {100 * route['bottom_share']:.0f} % "
              f"(GND by pour; grid estimate, not the final routing)")
        for f_ in route["failed"][:8]:
            print(f"  ✖ not routable: {f_}")
        if route["gnd_pads_without_via_room"]:
            print(f"  ▲ GND pads without room for a via: {', '.join(route['gnd_pads_without_via_room'])}")
    if rep.get("eco"):
        e = rep["eco"]
        print(f"ECO     : changed {', '.join(e['changed']) or '-'}; {len(e['free'] or [])} parts free, "
              f"{len(e['moved'])} moved: {', '.join(e['moved'])}")
    for g in rep.get("auto_grow") or []:
        print(f"  board grown {g['from'][0]:g}×{g['from'][1]:g} → {g['to'][0]:g}×{g['to'][1]:g} mm "
              f"({'legal' if g['legal'] else 'still not legal'})")
    for rp in rep["auto_repairs"]:
        print(f"  repair round {rp['round']}: {', '.join(rp['inflated'])} +{rp['mm']} mm → failed connections "
              f"{rp['before']['failed']}→{rp['after']['failed']}, overflow {rp['before']['overflow']}→"
              f"{rp['after']['overflow']} ({'kept' if rp['kept'] else 'reverted'})")
    if rep["placement"]:
        pr = rep["placement"]
        bad = [x for x in pr["rules"] if not x["ok"]]
        print(f"Placement: engine, seed {pr['seed']}, signal HPWL {pr['breakdown']['signal_hpwl_mm']} mm, "
              f"rules met {len(pr['rules']) - len(bad)}/{len(pr['rules'])}")
    if "drc" in rep:
        for k, v in rep["drc"].items():
            print(f"DRC {k:18}: {sum(v.values()):3}  {v if v else ''}")
        print(f"Parity  : {'complete (board = schematic)' if not rep['parity'] else str(len(rep['parity'])) + ' problems'}")
        print(f"View    : {rep['svg']}")
    print(f"Placement: {rep['preview']}")
    rt = rep.get("routing")
    if rt:
        if rt.get("skipped") or rt.get("error"):
            print(f"▲ Routing: skipped — {rt.get('skipped') or rt.get('error')}")
        else:
            st = " → ".join(f"{s['stage']} {s.get('unrouted', '?')}" for s in rt["stages"])
            print(f"{'✔' if rt['ok'] else '▲'} Routing: {rt['unconnected']} open connections, {rt['errors']} DRC errors, "
                  f"{rt['seconds']} s  (stages, open signals: {st}; GND vias {sum(p['vias'] for p in rt['pour'])})")
            print(f"  {rt['pcb']}  violations {rt['violations']}")
        cur = rt.get("current") or {}
        if cur:
            print("  current: " + ", ".join(f"{n} {rep['currents'].get(n, {}).get('amps', '?')} A→{c['need_mm']} mm"
                                         + (f" (narrow {c['narrow_mm']} mm)" if c['narrow_mm'] else "") for n, c in cur.items()))
        for sw in rt.get("switch_nodes") or []:
            print(f"  {'✔' if sw['ok'] else '▲'} SW    : {sw['net']} {sw['length_mm']}/{sw.get('limit_mm', 8):g} mm, {sw['vias']} via(s)")
        for d in rt.get("diff_pairs") or []:
            print(f"  {'✔' if d['ok'] else '▲'} pair  : {'/'.join(d['nets'])} {d['length_mm'][0]}/{d['length_mm'][1]} mm, "
                  f"skew {d['skew_mm']} mm" + (f" (limit {d['max_skew_mm']})" if d['max_skew_mm'] is not None else "")
                  + f", via {d['vias'][0]}/{d['vias'][1]}"
                  + (f", coupled {round(100 * d['coupled'])} %" if "coupled" in d else ""))
        for g in rt.get("gnd_rescue") or []:
            print(f"  {'✔' if g['kept'] else '▲'} GND rescue: {', '.join(g['pads'])} → via {g['vias']}, "
                  f"open/errors {g['open_errors'][0]} → {g['open_errors'][1]}{'' if g['kept'] else ' (reverted)'}")
        hr = rt.get("heat") or {}
        for h in hr.get("parts", []):
            if "got_mm2" in h:
                ok = h["got_mm2"] >= h["need_mm2"] * 0.9
                print(f"  {'✔' if ok else '▲'} heat  : {h['ref']} {h['net']} copper {h['got_mm2']:g}/{h['need_mm2']:g} mm²"
                      + ("" if hr.get("kept") else f" — not added ({hr.get('why')})"))
        for rr in rep.get("route_repairs", []):
            print(f"  {'✔' if rr['kept'] else '✘'} placement↔routing round {rr['round']}: inflated {', '.join(f'{k}:{v}' for k, v in rr['inflated'].items())} "
                  f"(+{rr['mm']} mm) → problems {rr['before']} → {rr['after']}, review {rr['review_after']}"
                  f"{'' if rr['kept'] else ' — reverted ' + str(rr.get('why') or rr['review_failed'])}")
    if rep.get("emc"):
        e = rep["emc"]
        bad = [c for c in e["checks"] if not c["ok"]]
        print(f"{'✔' if not bad else '▲'} EMC    : {e['passed']}/{e['total']} checks"
              + (f" — {e['error']}" if e.get("error") else ""))
        from hardforge.place.flow import _emc_text
        for c in bad[:6]:
            print(f"  ▲ {c['code']}: {_emc_text(c)}")
    if rep.get("fab"):
        _print_fab(rep["fab"])
    if rep.get("cad"):
        _print_cad(rep["cad"])
    print(f"{icon} status: {rep['status']}")
    for sg in rep["suggestions"]:
        print(f"  → {sg}")
    return rc


def _print_fab(fb: dict) -> None:
    ic = {"ok": "✔", "needs_attention": "▲"}.get(fb["status"], "✘")
    if "files" not in fb:
        print(f"✘ Fab    : {fb['errors']}")
        return
    d = fb.get("drc", {})
    print(f"{ic} Fab    : {fb['status']} — {fb['outline_mm'][0]:g}×{fb['outline_mm'][1]:g} mm, {len(fb['layers'])} layers, drill {fb['drill']['hits']}/{fb['drill']['holes']}, "
          f"BOM {fb['bom_lines']} lines, CPL {fb['placements']} parts" + (f", DRC errors {d.get('errors')}" if d else ""))
    print("  " + "  ".join(fb["files"].values()))
    for e in fb["errors"]:
        print(f"  ✘ {e}")
    for w in fb["warnings"]:
        print(f"  ▲ {w['type']}: {w.get('fix', '')} {w.get('refs', '')}".rstrip())


def _print_cad(c: dict) -> None:
    ic = {"ok": "✔", "ok_with_warnings": "✔"}.get(c["status"], "▲")
    kinds = [k for k in ("step", "glb", "schematic_pdf", "board_pdf", "odb", "ipc2581") if k in c["files"]]
    print(f"{ic} CAD    : {c['zip']} ({c['size_mb']} MB) — KiCad project + {', '.join(kinds)}")
    for w in c["warnings"]:
        print(f"  ▲ {w['type']}: {w.get('refs') or w.get('what', '')} {w.get('fix') or w.get('detail', '')}".rstrip())


def cmd_cad(args) -> int:
    import json as _json
    from hardforge.fab.cad import package
    pcb = Path(args.pcb)
    sch = Path(args.sch) if args.sch else pcb.with_name(pcb.name.replace(".routed.kicad_pcb", ".kicad_pcb")).with_suffix(".kicad_sch")
    if not sch.exists():
        print(f"error: schematic not found: {sch} (give it with --sch)", file=sys.stderr)
        return 2
    rep = package(pcb, sch, Path(args.out) if args.out else pcb.parent, renders=not args.no_render)
    if args.json:
        print(_json.dumps(rep, ensure_ascii=False, indent=1))
    else:
        _print_cad(rep)
    return 0 if rep["status"] != "partial" else 1


def cmd_fab(args) -> int:
    import json as _json
    from hardforge.eda.kicad_pcb import load_fab
    from hardforge.fab.export import export
    pcb = Path(args.pcb)
    rep = export(pcb, Path(args.out) if args.out else pcb.parent / "fab", load_fab(args.fab), drc=not args.no_drc,
                 lcsc=Path(args.lcsc) if args.lcsc else None)
    if args.json:
        print(_json.dumps(rep, ensure_ascii=False, indent=1))
    else:
        _print_fab(rep)
    return {"ok": 0, "needs_attention": 0}.get(rep["status"], 1)


def cmd_block_check(args) -> int:
    from hardforge.agent.blockcheck import check_block
    rep = check_block(Path(args.block).read_text(encoding="utf-8"),
                      Path(args.parts).read_text(encoding="utf-8") if args.parts else None, erc=not args.no_erc)
    if args.json:
        print(json.dumps(rep, ensure_ascii=False, indent=1))
    else:
        for c in rep["checks"]:
            mark = "✔" if c["ok"] else ("▲" if c["severity"] == "warning" else "✖")
            print(f"{mark} {c['check']:<22} {c['detail']}")
        print(("✔ passed" if rep["ok"] else "✖ failed") + f" — {rep['errors']} errors, {rep['warnings']} warnings")
    return 0 if rep["ok"] else 1


def cmd_block_draft(args) -> int:
    from hardforge.agent.blocksmith import Blocksmith, Proposals
    res = Blocksmith(Proposals(Path(args.root)), model=args.model, effort=args.effort,
                     on_event=lambda e: print(f"  {e['turn']}· {e.get('tool') or e.get('text', '')[:120]}", file=sys.stderr)
                     ).run(args.request, datasheet=Path(args.datasheet) if args.datasheet else None)
    print(json.dumps(res.__dict__, ensure_ascii=False, indent=1, default=str) if args.json else
          f"{res.status}: {res.proposal or res.error}\n{res.summary}")
    return 0 if res.status == "ok" else 1


def cmd_block_review(args) -> int:
    from hardforge.agent.blocksmith import Proposals
    props = Proposals(Path(args.root))
    if not args.name:
        for p in props.list():
            print(f"{p['name']:<28} {p['status']:<9} {'✔' if p['ok'] else '✖'} {p['errors']}e {p['warnings']}w  {p.get('request', '')[:60]}")
        return 0
    if args.approve or args.reject:
        try:
            meta = props.decide(args.name, bool(args.approve), reviewer=args.reviewer, note=args.note)
        except (KeyError, ValueError) as e:
            print(f"error: {e}", file=sys.stderr)
            return 2
        print(f"{args.name}: {meta['status']}")
        return 0
    p = props.get(args.name)
    if p is None:
        print(f"error: no such proposal: {args.name}", file=sys.stderr)
        return 2
    print(p["parts_yaml"] + "\n" + p["block_yaml"])
    for c in p["report"]["checks"]:
        print(f"{'✔' if c['ok'] else '✖'} {c['check']:<22} {c['detail']}")
    return 0


def cmd_architect(args) -> int:
    from hardforge.agent.architect import Architect
    req = args.request if args.request != "-" else sys.stdin.read()
    out = Path(args.out)
    log = (lambda turn, tool, err: print(f"  turn {turn}: {tool}{' ✘' if err else ''}", file=sys.stderr)) \
        if not args.json else None
    try:
        res = Architect(out, model=args.model, effort=args.effort, log=log).run(req)
    except Exception as e:                     # missing SDK / credentials
        print(f"error: {type(e).__name__}: {e}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(vars(res), ensure_ascii=False, indent=1))
    else:
        print(f"{'✔' if res.status == 'ok' else '✘'} architect: {res.status} — {res.turns} turns, {res.checks} checks"
              + (f", design {res.design_path}" if res.design_path else "") + (f" — {res.error}" if res.error else ""))
        for pr in res.proposals:
            print(f"  ▲ block proposal (awaiting approval): {pr}")
        if res.summary:
            print(res.summary)
    if res.status == "ok" and args.pcb:
        return main(["pcb", res.design_path, *(["--route"] if args.route else [])])
    return 0 if res.status == "ok" else 1


def cmd_architect_eval(args) -> int:
    from hardforge.agent import evals
    try:
        if args.score_only:
            rep = evals.score_dir(Path(args.out), only=args.only or None, model=args.model)
        else:
            rep = evals.run(Path(args.out), only=args.only or None, model=args.model, effort=args.effort)
    except Exception as e:                     # missing SDK / credentials
        print(f"error: {type(e).__name__}: {e}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(rep, ensure_ascii=False, indent=1))
    else:
        for c in rep["cases"]:
            print(f"{'✔' if c['score'] == 1 else '▲'} {c['id']}: {c['passed']}/{c['total']} ({c['status']}, "
                  f"{c['turns']} turns, {c['seconds']} s, {c['usage'].get('output_tokens')} output tokens"
                  + (f", ${c['usd']:.2f}" if c.get("usd") is not None else "") + ")"
                  + (f" — {c['error']}" if c["error"] else ""))
            for f in c["failed"]:
                print(f"    ✘ {f['check']} {f['detail'] if f['detail'] not in ('', None, []) else ''}".rstrip())
        print(f"total: {rep['passed']}/{rep['total']} (score {rep['score']}, {rep['model']}"
              + (f", ${rep['usd']:.2f}" if rep.get("usd") is not None else "") + ")")
    return 0 if rep["score"] == 1 else 1


def cmd_architect_tool(args) -> int:
    from hardforge.agent.architect import SYSTEM, Architect, _example
    if args.tool == "prompt":
        print(SYSTEM.replace("{example}", _example()))
        return 0
    arch = Architect(Path(args.out), client=object())        # tools only: no model client is used
    name = {"list": "hf_list_blocks", "info": "hf_block_info", "check": "hf_check_design",
            "submit": "hf_submit_design", "propose": "hf_propose_block"}[args.tool]
    if args.tool != "list" and not args.arg:
        print(f"error: {args.tool} needs an argument", file=sys.stderr)
        return 2
    inp = ({} if args.tool == "list" else {"name": args.arg} if args.tool == "info"
           else {"yaml": Path(args.arg).read_text(), **({"why": args.why} if args.tool == "propose" else {})})
    text, is_error = arch.run_tool(name, inp)
    print(text)
    return 1 if is_error else 0


def cmd_serve(args) -> int:
    try:
        import uvicorn
        from hardforge.service.app import create_app
    except ImportError as e:
        print(f"error: {e} — pip install .[server]", file=sys.stderr)
        return 2
    uvicorn.run(create_app(Path(args.root), auth=not args.no_auth), host=args.host, port=args.port, log_level="info")
    return 0


def cmd_account(args) -> int:
    from hardforge.service.accounts import Accounts, AuthError
    acc = Accounts(Path(args.root) / "accounts.sqlite")
    row = acc.db.execute("SELECT id, email, plan FROM users WHERE email = ?", (args.email.strip().lower(),)).fetchone()
    if row is None:
        print(f"error: no such user: {args.email}", file=sys.stderr)
        return 1
    if args.plan:
        try:
            acc.set_plan(row["id"], args.plan)
        except AuthError as e:
            print(f"error: {e}", file=sys.stderr)
            return 1
    u = dict(acc.db.execute("SELECT id, email, plan FROM users WHERE id = ?", (row["id"],)).fetchone())
    print(json.dumps({**u, "usage": acc.usage(u)}, ensure_ascii=False))
    return 0


def cmd_libcheck(args) -> int:
    from hardforge.circuit.library import default_library
    from hardforge.eda.kicad_lib import footprint_dir, symbol_dir, validate_library
    if symbol_dir() is None or footprint_dir() is None:
        print("error: KiCad libraries not found (set HARDFORGE_KICAD_SYMBOLS / _FOOTPRINTS)",
              file=sys.stderr)
        return 2
    res = validate_library(default_library())
    if args.json:
        print(json.dumps({k: [f.to_dict() for f in v] for k, v in res.items()}, indent=2, ensure_ascii=False))
    else:
        for key, fs in res.items():
            worst = "error" if any(f.severity == "error" for f in fs) else \
                    "warning" if any(f.severity == "warning" for f in fs) else "ok"
            print(f"{_SEV_ICON.get(worst, '✓')} {key}")
            for f in fs:
                if f.severity != "info" or args.verbose:
                    print(f"    {f.severity.upper():7} {f.code:18} {f.message}")
    n_err = sum(f.severity == "error" for fs in res.values() for f in fs)
    if not args.json:
        print(f"\n{len(res)} parts, {n_err} errors  (library: {symbol_dir()})")
    return 1 if n_err else 0


def cmd_libpins(args) -> int:
    from hardforge.eda.kicad_lib import load_symbol, official_pin_lines
    sym = load_symbol(args.lib_id)
    if sym is None:
        print(f"error: symbol not found: {args.lib_id}", file=sys.stderr)
        return 2
    print(f"# {sym.lib_id}  footprint: {sym.properties.get('Footprint', '')}")
    print("pins: [" + ", ".join(f'"{l}"' for l in official_pin_lines(args.lib_id)) + "]")
    return 0


def _later(step: str):
    def run(args) -> int:
        print(f"This command comes in roadmap step {step} (docs/ROADMAP.md).")
        return 2
    return run

def cmd_calc(args) -> int:
    from hardforge import calc
    kv = {}
    for a in args.args:
        k, sep, v = a.partition("=")
        if not sep:
            print(f"error: '{a}' must be key=value", file=sys.stderr)
            return 2
        kv[k] = v
    try:
        res = calc.run(args.calc_fn, kv)
    except (KeyError, ValueError, TypeError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
        return 0
    for k, v in calc.pretty(res).items():
        print(f"  {k:18} {v}")
    for w in res["warnings"]:
        print(f"{_SEV_ICON['warning']} {w}")
    return 0


def cmd_bench(args) -> int:
    from hardforge.place import bench
    rep = bench.run(Path(args.out), suite=Path(args.suite) if args.suite else None, runs=args.runs,
                    only=args.only or None, placement_only=args.placement_only,
                    baseline=None if args.no_baseline else Path(
                        args.baseline or (bench.BASELINE_PLACEMENT if args.placement_only else bench.BASELINE)),
                    log=lambda m: print(m, flush=True))
    if args.json:
        print(json.dumps(rep, ensure_ascii=False, indent=1))
        return 0
    for name, s in rep["summary"].items():
        line = ", ".join(f"{k} {v['mean']} [{v['min']}–{v['max']}]" for k, v in s.items() if isinstance(v, dict))
        c = (rep.get("compare") or {}).get(name)
        print(f"{name}: {line}" + (f", clean {s['clean']}/{s['runs']}" if "clean" in s else "")
              + (f"  → {c['verdict']}" + (f" ({'; '.join(c['why'])})" if c.get("why") else "") if c else ""))
    worse = [n for n, c in (rep.get("compare") or {}).items() if c["verdict"] == "worse"]
    print(f"result: {Path(args.out) / 'bench.json'}" + (f" — WORSE: {', '.join(worse)}" if worse else ""))
    return 1 if worse else 0


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="hardforge", description="AI-assisted hardware design: schematic, placement, routing, manufacturing files")
    ap.add_argument("--version", action="version", version=f"hardforge {__version__}")
    sub = ap.add_subparsers(dest="cmd", required=True)

    def add(name, fn, help_):
        p = sub.add_parser(name, help=help_)
        p.add_argument("project", nargs="?", default=".", help="project folder (hardforge.yaml)")
        p.add_argument("--json", action="store_true", help="machine-readable output")
        p.set_defaults(fn=fn)
        return p

    add("info", cmd_info, "project and netlist summary")
    add("check", cmd_check, "design rule checks; also reviews an existing KiCad design "
        "(.kicad_sch, .kicad_pro, project folder or netlist)").add_argument(
        "--mcu", help="main MCU reference when reviewing a KiCad design with several")
    add("pinmap", cmd_pinmap, "MCU pin map + generate board_pins.h").add_argument(
        "--dry-run", action="store_true", help="do not write files")
    p = sub.add_parser("bench", help="reference boards through the whole flow, several runs, compared against a baseline")
    p.add_argument("-o", "--out", required=True)
    p.add_argument("--suite", help="suite (default evals/bench.yaml)")
    p.add_argument("-n", "--runs", type=int, help="runs per design (default: the suite's)")
    p.add_argument("--only", nargs="*", help="only these designs")
    p.add_argument("--placement-only", action="store_true", help="placement only (quick proxy, no routing)")
    p.add_argument("--baseline", help="baseline (default evals/bench_baseline.json)")
    p.add_argument("--no-baseline", action="store_true")
    p.add_argument("--json", action="store_true")
    p.set_defaults(fn=cmd_bench)

    p = sub.add_parser("blocks", help="library of verified circuit blocks")
    p.add_argument("--json", action="store_true")
    p.set_defaults(fn=cmd_blocks)
    p = sub.add_parser("compile", help="compile a block design → KiCad netlist + check report")
    p.add_argument("design", help="*.design.yaml")
    p.add_argument("-o", "--out", help="output folder (default: out/ next to the design)")
    p.add_argument("--json", action="store_true")
    p.set_defaults(fn=cmd_compile)
    p = sub.add_parser("schematic", help="compile the design → KiCad 9 schematic (.kicad_sch) + ERC + read-back + SVG")
    p.add_argument("design", help="*.design.yaml")
    p.add_argument("-o", "--out", help="output folder (default: out/ next to the design)")
    p.add_argument("--no-verify", action="store_true", help="skip the kicad-cli verification")
    p.add_argument("--json", action="store_true")
    p.set_defaults(fn=cmd_schematic)
    p = sub.add_parser("pcb", help="compile the design → schematic + KiCad 9 board (.kicad_pcb/.kicad_pro) + DRC + schematic parity")
    p.add_argument("design", help="*.design.yaml")
    p.add_argument("-o", "--out", help="output folder (default: out/ next to the design)")
    p.add_argument("--size", help="board size, e.g. 50x35 (mm); estimated from the parts' area if omitted")
    p.add_argument("--fab", default=None, help="fab profile (library/fab/*.yaml); default: the design's board.fab")
    p.add_argument("--placer", choices=["engine", "pack"], default="engine",
                   help="engine: the placement engine (default), pack: block packing")
    p.add_argument("--seeds", type=int, default=8, help="parallel candidates for the engine")
    p.add_argument("--iters", type=int, default=120000, help="annealing steps per candidate")
    p.add_argument("--eco", nargs="?", const="", metavar="REF,...",
                   help="incremental placement: keep the board, re-place only these parts (and those named in --rules) "
                        "and their surroundings")
    p.add_argument("--no-repair", action="store_true", help="no automatic spreading when the routability check fails")
    p.add_argument("--no-route-check", action="store_true", help="skip the grid routability check")
    p.add_argument("--route", action="store_true",
                   help="route after placement (Freerouting + GND pour) → <name>.routed.kicad_pcb")
    p.add_argument("--route-rounds", type=int, default=1,
                   help="--route: rounds of inflating the parts around open connections and placing + routing again")
    p.add_argument("--no-cad", action="store_true", help="--route: do not build the CAD package (STEP, PDF, ODB++…)")
    p.add_argument("--deep", action="store_true",
                   help="--route: a second rip-up wave when connections stay open (≈2× time)")
    p.add_argument("--critical-first", action="store_true",
                   help="--route: route and lock power nets and differential pairs first")
    p.add_argument("--rules", help="extra placement rules (JSON: {rules: [...]}); validated, invalid ones dropped")
    p.add_argument("--rules-source", default="user", choices=["user", "llm"], help="source of --rules")
    p.add_argument("--no-verify", action="store_true", help="skip kicad-cli DRC/parity")
    p.add_argument("--json", action="store_true")
    p.set_defaults(fn=cmd_pcb)
    p = sub.add_parser("libcheck", help="check the part catalog against the official KiCad symbol/footprint libraries")
    p.add_argument("--json", action="store_true")
    p.add_argument("-v", "--verbose", action="store_true", help="show info notes too")
    p.set_defaults(fn=cmd_libcheck)
    p = sub.add_parser("libpins", help="catalog pin rows from an official symbol")
    p.add_argument("lib_id", help="e.g. Interface_USB:CP2104")
    p.set_defaults(fn=cmd_libpins)
    p = sub.add_parser("calc", help="calculators: buck.feedback, buck.stage, led.resistor, trace.width …")
    p.add_argument("calc_fn", metavar="fn", help="e.g. trace.width")
    p.add_argument("args", nargs="*", help="key=value, e.g. current=2 temp_rise=10")
    p.add_argument("--json", action="store_true")
    p.set_defaults(fn=cmd_calc)
    p = sub.add_parser("mcp", help="MCP server (stdio): hf_infer_constraints, hf_validate, hf_place, hf_modify")
    p.set_defaults(fn=lambda a: __import__("hardforge.agent.mcp_server", fromlist=["serve"]).serve())
    p = sub.add_parser("route-install", help="download Freerouting 1.9.0 (~5 MB, needs Java 17+)")
    p.set_defaults(fn=lambda a: __import__("hardforge.route.freeroute", fromlist=["install"]).install())
    p = sub.add_parser("architect", help="natural-language request → design YAML (AI Architect, Claude API; compile/repair loop)")
    p.add_argument("request", help="request text ('-' = stdin)")
    p.add_argument("-o", "--out", required=True, help="*.design.yaml to write")
    p.add_argument("--model", default="claude-opus-5-5",
                   help="claude-opus-5-5 | claude-sonnet-5-5 | kimi-k3 (KIMI_API_KEY) | vendor/model via OpenRouter, "
                        "e.g. google/gemini-4-hydrogen (OPENROUTER_API_KEY) | any Claude model id")
    p.add_argument("--effort", default="high", choices=["low", "medium", "high", "xhigh", "max"])
    p.add_argument("--pcb", action="store_true", help="also build the schematic + board when the design is ready")
    p.add_argument("--route", action="store_true", help="with --pcb: route and produce manufacturing files")
    p.add_argument("--json", action="store_true")
    p.set_defaults(fn=cmd_architect)
    p = sub.add_parser("block-check", help="run a block draft through the library gate (parts, compile, ERC …)")
    p.add_argument("block", help="block YAML")
    p.add_argument("--parts", help="new catalog entries (parts YAML)")
    p.add_argument("--no-erc", action="store_true")
    p.add_argument("--json", action="store_true")
    p.set_defaults(fn=cmd_block_check)
    p = sub.add_parser("block-draft", help="datasheet → block draft (AI, awaits approval) — needs an API key")
    p.add_argument("request", help="e.g. 'TPS62130 3–17 V buck block, 3.3 V 2 A'")
    p.add_argument("--datasheet", help="PDF or text")
    p.add_argument("--root", default=".", help="root of the proposals folder (<root>/library_proposals)")
    p.add_argument("--model", default="claude-opus-5-5",
                   help="claude-opus-5-5 | claude-sonnet-5-5 | kimi-k3 (KIMI_API_KEY) | vendor/model via OpenRouter, "
                        "e.g. google/gemini-4-hydrogen (OPENROUTER_API_KEY) | any Claude model id")
    p.add_argument("--effort", default="high", choices=["low", "medium", "high", "xhigh", "max"])
    p.add_argument("--json", action="store_true")
    p.set_defaults(fn=cmd_block_draft)
    p = sub.add_parser("block-review", help="list / show / approve / reject block proposals")
    p.add_argument("name", nargs="?")
    p.add_argument("--root", default=".")
    g = p.add_mutually_exclusive_group()
    g.add_argument("--approve", action="store_true")
    g.add_argument("--reject", action="store_true")
    p.add_argument("--reviewer", default="")
    p.add_argument("--note", default="")
    p.set_defaults(fn=cmd_block_review)
    p = sub.add_parser("architect-eval", help="Architect evaluation set (evals/architect_cases.yaml) — needs an API key")
    p.add_argument("-o", "--out", default="evals/out", help="output folder")
    p.add_argument("--only", nargs="*", help="only these case ids")
    p.add_argument("--model", default="claude-opus-5-5",
                   help="claude-opus-5-5 | claude-sonnet-5-5 | kimi-k3 (KIMI_API_KEY) | vendor/model via OpenRouter, "
                        "e.g. google/gemini-4-hydrogen (OPENROUTER_API_KEY) | any Claude model id")
    p.add_argument("--effort", default="high")
    p.add_argument("--json", action="store_true")
    p.add_argument("--score-only", action="store_true",
                   help="no model calls: score designs already in --out (<id>/<id>.design.yaml, e.g. written by an "
                        "agent through `hardforge architect-tool`); --model only labels the report")
    p.set_defaults(fn=cmd_architect_eval)
    p = sub.add_parser("architect-tool", help="the AI Architect's tools on the command line (for a coding agent "
                                              "acting as the architect; no API key)")
    p.add_argument("tool", choices=["prompt", "list", "info", "check", "submit", "propose"])
    p.add_argument("arg", nargs="?", help="info: block name; check/submit/propose: YAML file")
    p.add_argument("--out", default="design.yaml",
                   help="submit: design file to write; propose: drafts go to <its folder>/proposed_blocks")
    p.add_argument("--why", default="", help="propose: why no library block covers it")
    p.set_defaults(fn=cmd_architect_tool)
    p = sub.add_parser("serve", help="web service: Studio + job API (docs/SERVICE.md)")
    p.add_argument("--root", default="service_data", help="data folder")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8080)
    p.add_argument("--no-auth", action="store_true", help="single local user: no accounts or quotas")
    p.set_defaults(fn=cmd_serve)
    p = sub.add_parser("account", help="service account: show/change plan (admin)")
    p.add_argument("email")
    p.add_argument("--root", default="service_data")
    p.add_argument("--plan", choices=["free", "pro", "team"])
    p.set_defaults(fn=cmd_account)
    p = sub.add_parser("cad", help="CAD package from a routed board: KiCad project, STEP/GLB, PDF, ODB++, IPC-2581, netlist (zip)")
    p.add_argument("pcb", help="*.routed.kicad_pcb")
    p.add_argument("--sch", help="schematic (default: <name>.kicad_sch next to the board)")
    p.add_argument("-o", "--out", help="output folder (default: next to the board)")
    p.add_argument("--no-render", action="store_true", help="skip the 3D PNG renders")
    p.add_argument("--json", action="store_true")
    p.set_defaults(fn=cmd_cad)
    p = sub.add_parser("fab", help="Gerber + drill (zip), JLCPCB BOM and CPL from a routed board + acceptance check")
    p.add_argument("pcb", help="*.routed.kicad_pcb")
    p.add_argument("-o", "--out", help="output folder (default: fab/ next to the board)")
    p.add_argument("--fab", default="jlcpcb_2layer", help="fab profile")
    p.add_argument("--no-drc", action="store_true", help="skip the DRC/parity check")
    p.add_argument("--lcsc", help="LCSC mapping CSV (Comment, Footprint, LCSC Part #)")
    p.add_argument("--json", action="store_true")
    p.set_defaults(fn=cmd_fab)
    add("spice", _later("D"), "ngspice simulation")
    add("run", _later("E"), "the whole pipeline")
    add("emulate", _later("F"), "run the firmware on a virtual board")
    return ap


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.fn(args)
    except FileNotFoundError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
