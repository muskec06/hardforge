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
        print(f"Proje     : {data['project']}  ({data['root']})")
        print(f"Netlist   : {data['netlist']}")
        print(f"Bileşen   : {data['components']}   Net: {data['nets']}")
        print(f"MCU       : {', '.join(data['mcu']) or '— (tanınan MCU yok)'}")
        print("Dağılım   : " + ", ".join(f"{k}={v}" for k, v in sorted(data["by_prefix"].items())))
    return 0


def cmd_check(args) -> int:
    from hardforge.eda.checks import run_checks, summarize
    proj, log = _load(args)
    board = _board(proj)
    findings = run_checks(board, proj.config.mcu_ref)
    summ = summarize(findings)
    log.emit("check.done", summary=summ, findings=[f.to_dict() for f in findings])
    if args.json:
        print(json.dumps({"summary": summ, "findings": [f.to_dict() for f in findings]}, indent=2, ensure_ascii=False))
    else:
        for f in sorted(findings, key=lambda f: ("error", "warning", "info").index(f.severity)):
            print(f"{_SEV_ICON[f.severity]} {f.severity.upper():7} {f.code:22} {f.message}")
            if f.suggestion:
                print(f"{'':32}→ {f.suggestion}")
        print(f"\nÖzet: {summ['error']} hata, {summ['warning']} uyarı")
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
            print(f"  [cihaz] {d.ref} {d.part} {d.bus or '-'} @ {addr}")
    if not args.dry_run:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(header, encoding="utf-8")
        log.emit("pinmap.written", path=str(out.relative_to(proj.root)))
        if not args.json:
            print(f"\n→ {out.relative_to(proj.root)} yazıldı")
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
        print(f"{'':20} portlar: {ports}" + (f"  (+ {b.expose} pinleri)" if b.expose else ""))
        if b.params:
            print(f"{'':20} parametreler: " + ", ".join(f"{k}={p.default}" for k, p in b.params.items()))
    print(f"\n{len(lib.blocks)} blok, {len(lib.parts)} parça")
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
        print("\nDerleme başarısız.")
        return 1
    print(f"Tasarım  : {design.name}  ({len(cd.board.components)} parça, {len(cd.board.nets)} net)")
    for inst in design.blocks:
        print(f"  {inst:8} {design.blocks[inst].block:20} {' '.join(cd.refs_of(inst))}")
    for inst, runs in cd.calcs.items():
        for r in runs:
            shown = ", ".join(f"{k}={v}" for k, v in list(r["result"].items())[:4])
            setp = ("  → " + ", ".join(f"{k}={v}" for k, v in r["set"].items())) if r["set"] else ""
            print(f"  hesap {inst}.{r['fn']}: {shown}{setp}")
    if cd.pin_assignments:
        print("Pin atama: " + ", ".join(f"{k.split('@')[1]}→{v}" for k, v in cd.pin_assignments.items()))
    for f in findings:
        print(f"{_SEV_ICON[f.severity]} {f.severity.upper():7} {f.code:22} {f.message}")
    s = summarize(findings)
    print(f"Kontroller: {s['error']} hata, {s['warning']} uyarı")
    print(f"→ {out_dir / (design.name + '.net')}  (KiCad Pcbnew: Dosya > İçe Aktar > Netlist)")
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
        print("Derleme başarısız; şema yazılmadı.")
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
    print(f"Şema    : {sch}  ({r.sheet}, {r.symbols} sembol, {r.labels} etiket, "
          f"{r.power_symbols} güç sembolü, {r.no_connects} NC, {r.pwr_flags} PWR_FLAG)")
    for w in r.warnings:
        print(f"▲ {w}")
    if "erc" in report:
        print(f"ERC     : {len(report['erc'])} ihlal")
        for v in report["erc"]:
            print(f"    {v['severity']:8} {v['type']:24} {v['description']}")
        print(f"Eşlik   : {'tam (derleyici netleri = şema netleri)' if not report['roundtrip'] else ''}")
        for f in report["roundtrip"]:
            print(f"    ✖ {f['message']}")
        print(f"Görünüm : {report['svg']}")
    else:
        print("kicad-cli yok: ERC ve geri okuma atlandı")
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
        print(f"{icon} durum: invalid ({rep['stage']}) — kart yazılmadı.")
        return rc
    sp = rep["spec"]
    print(f"Kart    : {rep['pcb']}  ({rep['size_mm'][0]:g}×{rep['size_mm'][1]:g} mm, {rep['footprints']} footprint, "
          f"{rep['nets']} net, courtyard doluluğu %{100 * rep['courtyard_utilisation']:.0f})")
    for w in rep["warnings"]:
        print(f"  {w}" if w.startswith("clusters:") else f"▲ {w}")
    for a in rep["fab_adaptations"]:
        print(f"  üretim uyarlaması: {a}")
    src = sp["sources"]
    print(f"Kurallar: {sp['rules']} (blok {src['block']}, türetilmiş {src['derived']}, LLM {src['llm']}, "
          f"kullanıcı {src['user']}) → {sp['path']}")
    for f in sp["findings"]:
        print(f"  {_SEV_ICON.get(f['severity'], '•')} spec {f['code']}: {f['message']}"
              + (f"  → {f['fix']}" if f.get("fix") else ""))
    rv = rep["review"]
    print(f"İnceleme: {rv['passed']}/{rv['total']} kontrol (puan {rv['score']})  " +
          "  ".join(f"{k} {v['ok']}/{v['total']}" for k, v in rv["summary"].items()))
    for c in rv["checks"]:
        if not c["ok"]:
            print(f"  ✖ {c['code']:16} {c['detail']}")
    route = rep["route_check"]
    if route is not None:
        print(f"Rotalanabilirlik: {route['routed']}/{route['connections']} bağlantı, taşma {route['overflow_cells']} "
              f"hücre, {route['length_mm']} mm iz, {route['vias']} via, alt katman %{100 * route['bottom_share']:.0f} "
              f"(GND dökümle; ızgara tahmini, son rota değil)")
        for f_ in route["failed"][:8]:
            print(f"  ✖ rotalanamadı: {f_}")
        if route["gnd_pads_without_via_room"]:
            print(f"  ▲ GND pad'i via yeri yok: {', '.join(route['gnd_pads_without_via_room'])}")
    if rep.get("eco"):
        e = rep["eco"]
        print(f"ECO     : değişen {', '.join(e['changed']) or '-'}; serbest {len(e['free'] or [])} parça, "
              f"yer değiştiren {len(e['moved'])}: {', '.join(e['moved'])}")
    for rp in rep["auto_repairs"]:
        print(f"  onarım tur {rp['round']}: {', '.join(rp['inflated'])} +{rp['mm']} mm → başarısız bağlantı "
              f"{rp['before']['failed']}→{rp['after']['failed']}, taşma {rp['before']['overflow']}→"
              f"{rp['after']['overflow']} ({'tutuldu' if rp['kept'] else 'geri alındı'})")
    if rep["placement"]:
        pr = rep["placement"]
        bad = [x for x in pr["rules"] if not x["ok"]]
        print(f"Yerleşim: motor, tohum {pr['seed']}, sinyal HPWL {pr['breakdown']['signal_hpwl_mm']} mm, "
              f"kural {len(pr['rules']) - len(bad)}/{len(pr['rules'])} sağlandı")
    if "drc" in rep:
        for k, v in rep["drc"].items():
            print(f"DRC {k:18}: {sum(v.values()):3}  {v if v else ''}")
        print(f"Eşlik   : {'tam (kart = şema)' if not rep['parity'] else str(len(rep['parity'])) + ' sorun'}")
        print(f"Görünüm : {rep['svg']}")
    print(f"Yerleşim: {rep['preview']}")
    rt = rep.get("routing")
    if rt:
        if rt.get("skipped") or rt.get("error"):
            print(f"▲ Rota   : atlandı — {rt.get('skipped') or rt.get('error')}")
        else:
            st = " → ".join(f"{s['stage']} {s.get('unrouted', '?')}" for s in rt["stages"])
            print(f"{'✔' if rt['ok'] else '▲'} Rota   : açık bağlantı {rt['unconnected']}, DRC hata {rt['errors']}, "
                  f"{rt['seconds']} sn  (aşamalar, açık sinyal: {st}; GND via {sum(p['vias'] for p in rt['pour'])})")
            print(f"  {rt['pcb']}  ihlaller {rt['violations']}")
        cur = rt.get("current") or {}
        if cur:
            print("  akım  : " + ", ".join(f"{n} {rep['currents'].get(n, {}).get('amps', '?')} A→{c['need_mm']} mm"
                                         + (f" (dar {c['narrow_mm']} mm)" if c['narrow_mm'] else "") for n, c in cur.items()))
        for d in rt.get("diff_pairs") or []:
            print(f"  {'✔' if d['ok'] else '▲'} çift  : {'/'.join(d['nets'])} {d['length_mm'][0]}/{d['length_mm'][1]} mm, "
                  f"fark {d['skew_mm']} mm" + (f" (sınır {d['max_skew_mm']})" if d['max_skew_mm'] is not None else "")
                  + f", via {d['vias'][0]}/{d['vias'][1]}"
                  + (f", yan yana %{round(100 * d['coupled'])}" if "coupled" in d else ""))
        for g in rt.get("gnd_rescue") or []:
            print(f"  {'✔' if g['kept'] else '▲'} GND kurtarma: {', '.join(g['pads'])} → via {g['vias']}, "
                  f"açık/hata {g['open_errors'][0]} → {g['open_errors'][1]}{'' if g['kept'] else ' (geri alındı)'}")
        hr = rt.get("heat") or {}
        for h in hr.get("parts", []):
            if "got_mm2" in h:
                ok = h["got_mm2"] >= h["need_mm2"] * 0.9
                print(f"  {'✔' if ok else '▲'} ısı   : {h['ref']} {h['net']} bakır {h['got_mm2']:g}/{h['need_mm2']:g} mm²"
                      + ("" if hr.get("kept") else f" — eklenmedi ({hr.get('why')})"))
        for rr in rep.get("route_repairs", []):
            print(f"  {'✔' if rr['kept'] else '✘'} yerleşim↔rota turu {rr['round']}: şişirilen {', '.join(f'{k}:{v}' for k, v in rr['inflated'].items())} "
                  f"(+{rr['mm']} mm) → sorun {rr['before']} → {rr['after']}, inceleme {rr['review_after']}"
                  f"{'' if rr['kept'] else ' — geri alındı ' + str(rr.get('why') or rr['review_failed'])}")
    if rep.get("emc"):
        e = rep["emc"]
        bad = [c for c in e["checks"] if not c["ok"]]
        print(f"{'✔' if not bad else '▲'} EMC    : {e['passed']}/{e['total']} kontrol"
              + (f" — {e['error']}" if e.get("error") else ""))
        from hardforge.place.flow import _emc_text
        for c in bad[:6]:
            print(f"  ▲ {c['code']}: {_emc_text(c)}")
    if rep.get("fab"):
        _print_fab(rep["fab"])
    if rep.get("cad"):
        _print_cad(rep["cad"])
    print(f"{icon} durum: {rep['status']}")
    for sg in rep["suggestions"]:
        print(f"  → {sg}")
    return rc


def _print_fab(fb: dict) -> None:
    ic = {"ok": "✔", "needs_attention": "▲"}.get(fb["status"], "✘")
    if "files" not in fb:
        print(f"✘ Üretim : {fb['errors']}")
        return
    d = fb.get("drc", {})
    print(f"{ic} Üretim : {fb['status']} — {fb['outline_mm'][0]:g}×{fb['outline_mm'][1]:g} mm, katman {len(fb['layers'])}, delik {fb['drill']['hits']}/{fb['drill']['holes']}, "
          f"BOM {fb['bom_lines']} satır, CPL {fb['placements']} parça" + (f", DRC hata {d.get('errors')}" if d else ""))
    print("  " + "  ".join(fb["files"].values()))
    for e in fb["errors"]:
        print(f"  ✘ {e}")
    for w in fb["warnings"]:
        print(f"  ▲ {w['type']}: {w.get('fix', '')} {w.get('refs', '')}".rstrip())


def _print_cad(c: dict) -> None:
    ic = {"ok": "✔", "ok_with_warnings": "✔"}.get(c["status"], "▲")
    kinds = [k for k in ("step", "glb", "schematic_pdf", "board_pdf", "odb", "ipc2581") if k in c["files"]]
    print(f"{ic} CAD    : {c['zip']} ({c['size_mb']} MB) — KiCad projesi + {', '.join(kinds)}")
    for w in c["warnings"]:
        print(f"  ▲ {w['type']}: {w.get('refs') or w.get('what', '')} {w.get('fix') or w.get('detail', '')}".rstrip())


def cmd_cad(args) -> int:
    import json as _json
    from hardforge.fab.cad import package
    pcb = Path(args.pcb)
    sch = Path(args.sch) if args.sch else pcb.with_name(pcb.name.replace(".routed.kicad_pcb", ".kicad_pcb")).with_suffix(".kicad_sch")
    if not sch.exists():
        print(f"hata: şema bulunamadı: {sch} (--sch ile verin)", file=sys.stderr)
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
        print(("✔ geçti" if rep["ok"] else "✖ geçmedi") + f" — {rep['errors']} hata, {rep['warnings']} uyarı")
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
            print(f"{p['name']:<28} {p['status']:<9} {'✔' if p['ok'] else '✖'} {p['errors']}h {p['warnings']}u  {p.get('request', '')[:60]}")
        return 0
    if args.approve or args.reject:
        try:
            meta = props.decide(args.name, bool(args.approve), reviewer=args.reviewer, note=args.note)
        except (KeyError, ValueError) as e:
            print(f"hata: {e}", file=sys.stderr)
            return 2
        print(f"{args.name}: {meta['status']}")
        return 0
    p = props.get(args.name)
    if p is None:
        print(f"hata: öneri yok: {args.name}", file=sys.stderr)
        return 2
    print(p["parts_yaml"] + "\n" + p["block_yaml"])
    for c in p["report"]["checks"]:
        print(f"{'✔' if c['ok'] else '✖'} {c['check']:<22} {c['detail']}")
    return 0


def cmd_architect(args) -> int:
    from hardforge.agent.architect import Architect
    req = args.request if args.request != "-" else sys.stdin.read()
    out = Path(args.out)
    log = (lambda turn, tool, err: print(f"  tur {turn}: {tool}{' ✘' if err else ''}", file=sys.stderr)) \
        if not args.json else None
    try:
        res = Architect(out, model=args.model, effort=args.effort, log=log).run(req)
    except Exception as e:                     # missing SDK / credentials
        print(f"hata: {type(e).__name__}: {e}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(vars(res), ensure_ascii=False, indent=1))
    else:
        print(f"{'✔' if res.status == 'ok' else '✘'} mimar: {res.status} — {res.turns} tur, {res.checks} kontrol"
              + (f", tasarım {res.design_path}" if res.design_path else "") + (f" — {res.error}" if res.error else ""))
        for pr in res.proposals:
            print(f"  ▲ blok önerisi (onay bekliyor): {pr}")
        if res.summary:
            print(res.summary)
    if res.status == "ok" and args.pcb:
        return main(["pcb", res.design_path, *(["--route"] if args.route else [])])
    return 0 if res.status == "ok" else 1


def cmd_architect_eval(args) -> int:
    from hardforge.agent import evals
    try:
        rep = evals.run(Path(args.out), only=args.only or None, model=args.model, effort=args.effort)
    except Exception as e:                     # missing SDK / credentials
        print(f"hata: {type(e).__name__}: {e}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(rep, ensure_ascii=False, indent=1))
    else:
        for c in rep["cases"]:
            print(f"{'✔' if c['score'] == 1 else '▲'} {c['id']}: {c['passed']}/{c['total']} ({c['status']}, "
                  f"{c['turns']} tur, {c['seconds']} sn, çıktı {c['usage'].get('output_tokens')} tok)"
                  + (f" — {c['error']}" if c["error"] else ""))
            for f in c["failed"]:
                print(f"    ✘ {f['check']} {f['detail'] if f['detail'] not in ('', None, []) else ''}".rstrip())
        print(f"toplam: {rep['passed']}/{rep['total']} (puan {rep['score']})")
    return 0 if rep["score"] == 1 else 1


def cmd_serve(args) -> int:
    try:
        import uvicorn
        from hardforge.service.app import create_app
    except ImportError as e:
        print(f"hata: {e} — pip install .[server]", file=sys.stderr)
        return 2
    uvicorn.run(create_app(Path(args.root), auth=not args.no_auth), host=args.host, port=args.port, log_level="info")
    return 0


def cmd_account(args) -> int:
    from hardforge.service.accounts import Accounts, AuthError
    acc = Accounts(Path(args.root) / "accounts.sqlite")
    row = acc.db.execute("SELECT id, email, plan FROM users WHERE email = ?", (args.email.strip().lower(),)).fetchone()
    if row is None:
        print(f"hata: kullanıcı yok: {args.email}", file=sys.stderr)
        return 1
    if args.plan:
        try:
            acc.set_plan(row["id"], args.plan)
        except AuthError as e:
            print(f"hata: {e}", file=sys.stderr)
            return 1
    u = dict(acc.db.execute("SELECT id, email, plan FROM users WHERE id = ?", (row["id"],)).fetchone())
    print(json.dumps({**u, "usage": acc.usage(u)}, ensure_ascii=False))
    return 0


def cmd_libcheck(args) -> int:
    from hardforge.circuit.library import default_library
    from hardforge.eda.kicad_lib import footprint_dir, symbol_dir, validate_library
    if symbol_dir() is None or footprint_dir() is None:
        print("hata: KiCad kütüphaneleri bulunamadı (HARDFORGE_KICAD_SYMBOLS / _FOOTPRINTS ayarlayın)",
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
        print(f"\n{len(res)} parça, {n_err} hata  (kütüphane: {symbol_dir()})")
    return 1 if n_err else 0


def cmd_libpins(args) -> int:
    from hardforge.eda.kicad_lib import load_symbol, official_pin_lines
    sym = load_symbol(args.lib_id)
    if sym is None:
        print(f"hata: sembol bulunamadı: {args.lib_id}", file=sys.stderr)
        return 2
    print(f"# {sym.lib_id}  footprint: {sym.properties.get('Footprint', '')}")
    print("pins: [" + ", ".join(f'"{l}"' for l in official_pin_lines(args.lib_id)) + "]")
    return 0


def _later(step: str):
    def run(args) -> int:
        print(f"Bu komut yol haritasında {step} adımında gelecek (docs/ROADMAP.md).")
        return 2
    return run

def cmd_calc(args) -> int:
    from hardforge import calc
    kv = {}
    for a in args.args:
        k, sep, v = a.partition("=")
        if not sep:
            print(f"hata: '{a}' anahtar=değer biçiminde olmalı", file=sys.stderr)
            return 2
        kv[k] = v
    try:
        res = calc.run(args.calc_fn, kv)
    except (KeyError, ValueError, TypeError) as e:
        print(f"hata: {e}", file=sys.stderr)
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
        print(f"{name}: {line}" + (f", temiz {s['clean']}/{s['runs']}" if "clean" in s else "")
              + (f"  → {c['verdict']}" + (f" ({'; '.join(c['why'])})" if c.get("why") else "") if c else ""))
    worse = [n for n, c in (rep.get("compare") or {}).items() if c["verdict"] == "worse"]
    print(f"sonuç: {Path(args.out) / 'bench.json'}" + (f" — KÖTÜLEŞME: {', '.join(worse)}" if worse else ""))
    return 1 if worse else 0


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="hardforge", description="AI destekli donanım geliştirme sistemi")
    ap.add_argument("--version", action="version", version=f"hardforge {__version__}")
    sub = ap.add_subparsers(dest="cmd", required=True)

    def add(name, fn, help_):
        p = sub.add_parser(name, help=help_)
        p.add_argument("project", nargs="?", default=".", help="proje klasörü (hardforge.yaml)")
        p.add_argument("--json", action="store_true", help="makine okunur çıktı")
        p.set_defaults(fn=fn)
        return p

    add("info", cmd_info, "proje ve netlist özeti")
    add("check", cmd_check, "tasarım kuralı kontrolleri")
    add("pinmap", cmd_pinmap, "MCU pin haritası + board_pins.h üret").add_argument(
        "--dry-run", action="store_true", help="dosya yazma")
    p = sub.add_parser("bench", help="referans kartlar tam akışta, çok koşu; temel ölçümle karşılaştırma")
    p.add_argument("-o", "--out", required=True)
    p.add_argument("--suite", help="test seti (varsayılan evals/bench.yaml)")
    p.add_argument("-n", "--runs", type=int, help="tasarım başına koşu (varsayılan: setteki)")
    p.add_argument("--only", nargs="*", help="yalnız bu tasarımlar")
    p.add_argument("--placement-only", action="store_true", help="yalnız yerleşim (hızlı vekil, rota yok)")
    p.add_argument("--baseline", help="temel ölçüm (varsayılan evals/bench_baseline.json)")
    p.add_argument("--no-baseline", action="store_true")
    p.add_argument("--json", action="store_true")
    p.set_defaults(fn=cmd_bench)

    p = sub.add_parser("blocks", help="doğrulanmış devre blokları kütüphanesi")
    p.add_argument("--json", action="store_true")
    p.set_defaults(fn=cmd_blocks)
    p = sub.add_parser("compile", help="blok tabanlı tasarımı derle → KiCad netlist + kontrol raporu")
    p.add_argument("design", help="*.design.yaml")
    p.add_argument("-o", "--out", help="çıktı klasörü (varsayılan: tasarımın yanında out/)")
    p.add_argument("--json", action="store_true")
    p.set_defaults(fn=cmd_compile)
    p = sub.add_parser("schematic", help="tasarımı derle → KiCad 9 şeması (.kicad_sch) + ERC + geri okuma + SVG")
    p.add_argument("design", help="*.design.yaml")
    p.add_argument("-o", "--out", help="çıktı klasörü (varsayılan: tasarımın yanında out/)")
    p.add_argument("--no-verify", action="store_true", help="kicad-cli doğrulamasını atla")
    p.add_argument("--json", action="store_true")
    p.set_defaults(fn=cmd_schematic)
    p = sub.add_parser("pcb", help="tasarımı derle → şema + KiCad 9 kartı (.kicad_pcb/.kicad_pro) + DRC + şema eşliği")
    p.add_argument("design", help="*.design.yaml")
    p.add_argument("-o", "--out", help="çıktı klasörü (varsayılan: tasarımın yanında out/)")
    p.add_argument("--size", help="kart boyutu, ör. 50x35 (mm); yoksa alandan tahmin edilir")
    p.add_argument("--fab", default=None, help="üretim profili (library/fab/*.yaml); varsayılan tasarımdaki board.fab")
    p.add_argument("--placer", choices=["engine", "pack"], default="engine",
                   help="engine: M2.4 yerleşim motoru (varsayılan), pack: blok paketleme")
    p.add_argument("--seeds", type=int, default=8, help="motor için paralel aday sayısı")
    p.add_argument("--iters", type=int, default=120000, help="aday başına tavlama adımı")
    p.add_argument("--eco", nargs="?", const="", metavar="REF,...",
                   help="artımlı yerleşim: mevcut kartı koru, yalnız bu parçaları (ve --rules'ta adı geçenleri) "
                        "ve çevresini yeniden yerleştir")
    p.add_argument("--no-repair", action="store_true", help="rotalama başarısızsa otomatik genişletme yapma")
    p.add_argument("--no-route-check", action="store_true", help="ızgara rotalanabilirlik kontrolünü atla")
    p.add_argument("--route", action="store_true",
                   help="yerleşimden sonra gerçek rota (Freerouting + GND döküm) → <ad>.routed.kicad_pcb")
    p.add_argument("--route-rounds", type=int, default=1,
                   help="--route: açık bağlantı kalırsa çevresindeki parçaları şişirip yeniden yerleştir+rotala (tur)")
    p.add_argument("--no-cad", action="store_true", help="--route: CAD paketini (STEP, PDF, ODB++…) üretme")
    p.add_argument("--deep", action="store_true",
                   help="--route: açık bağlantı kalırsa ek rip-up dalgası (≈2× süre)")
    p.add_argument("--critical-first", action="store_true",
                   help="--route: güç ağları ve diferansiyel çiftleri önce yönlendir ve kilitle")
    p.add_argument("--rules", help="ek yerleşim kuralları (JSON: {rules: [...]}); doğrulanır, geçersizler atılır")
    p.add_argument("--rules-source", default="user", choices=["user", "llm"], help="--rules kaynağı")
    p.add_argument("--no-verify", action="store_true", help="kicad-cli DRC/eşlik atla")
    p.add_argument("--json", action="store_true")
    p.set_defaults(fn=cmd_pcb)
    p = sub.add_parser("libcheck", help="katalogu resmi KiCad sembol/footprint kütüphanesiyle doğrula")
    p.add_argument("--json", action="store_true")
    p.add_argument("-v", "--verbose", action="store_true", help="bilgi notlarını da göster")
    p.set_defaults(fn=cmd_libcheck)
    p = sub.add_parser("libpins", help="resmi sembolden katalog pin satırları üret")
    p.add_argument("lib_id", help="ör. Interface_USB:CP2104")
    p.set_defaults(fn=cmd_libpins)
    p = sub.add_parser("calc", help="hesaplayıcılar: buck.feedback, buck.stage, led.resistor, trace.width …")
    p.add_argument("calc_fn", metavar="fn", help="ör. trace.width")
    p.add_argument("args", nargs="*", help="anahtar=değer, ör. current=2 temp_rise=10")
    p.add_argument("--json", action="store_true")
    p.set_defaults(fn=cmd_calc)
    p = sub.add_parser("mcp", help="MCP sunucusu (stdio): hf_infer_constraints, hf_validate, hf_place, hf_modify")
    p.set_defaults(fn=lambda a: __import__("hardforge.agent.mcp_server", fromlist=["serve"]).serve())
    p = sub.add_parser("route-install", help="Freerouting 1.9.0'ı indir (~5 MB, Java 17+ gerekir)")
    p.set_defaults(fn=lambda a: __import__("hardforge.route.freeroute", fromlist=["install"]).install())
    p = sub.add_parser("architect", help="doğal dil isteği → tasarım YAML (AI Mimar, Claude API; derleme/onarım döngüsü)")
    p.add_argument("request", help="istek metni ('-' = stdin)")
    p.add_argument("-o", "--out", required=True, help="yazılacak *.design.yaml")
    p.add_argument("--model", default="claude-opus-5-5")
    p.add_argument("--effort", default="high", choices=["low", "medium", "high", "xhigh", "max"])
    p.add_argument("--pcb", action="store_true", help="tasarım hazırsa şema + kart da üret")
    p.add_argument("--route", action="store_true", help="--pcb ile: rotala ve üretim çıktısı çıkar")
    p.add_argument("--json", action="store_true")
    p.set_defaults(fn=cmd_architect)
    p = sub.add_parser("block-check", help="blok taslağını kütüphane kapısından geçir (parça, derleme, ERC …)")
    p.add_argument("block", help="blok YAML")
    p.add_argument("--parts", help="yeni katalog girdileri (parts YAML)")
    p.add_argument("--no-erc", action="store_true")
    p.add_argument("--json", action="store_true")
    p.set_defaults(fn=cmd_block_check)
    p = sub.add_parser("block-draft", help="datasheet → blok taslağı (AI, onay bekler) — API anahtarı gerekir")
    p.add_argument("request", help="ör. 'TPS62130 3–17 V buck bloğu, 3.3 V 2 A'")
    p.add_argument("--datasheet", help="PDF ya da metin")
    p.add_argument("--root", default=".", help="öneri klasörünün kökü (<root>/library_proposals)")
    p.add_argument("--model", default="claude-opus-5-5")
    p.add_argument("--effort", default="high", choices=["low", "medium", "high", "xhigh", "max"])
    p.add_argument("--json", action="store_true")
    p.set_defaults(fn=cmd_block_draft)
    p = sub.add_parser("block-review", help="blok önerilerini listele / göster / onayla / reddet")
    p.add_argument("name", nargs="?")
    p.add_argument("--root", default=".")
    g = p.add_mutually_exclusive_group()
    g.add_argument("--approve", action="store_true")
    g.add_argument("--reject", action="store_true")
    p.add_argument("--reviewer", default="")
    p.add_argument("--note", default="")
    p.set_defaults(fn=cmd_block_review)
    p = sub.add_parser("architect-eval", help="M1.5 değerlendirme seti (evals/architect_cases.yaml) — API anahtarı gerekir")
    p.add_argument("-o", "--out", default="evals/out", help="çıktı klasörü")
    p.add_argument("--only", nargs="*", help="yalnız bu vaka kimlikleri")
    p.add_argument("--model", default="claude-opus-5-5")
    p.add_argument("--effort", default="high")
    p.add_argument("--json", action="store_true")
    p.set_defaults(fn=cmd_architect_eval)
    p = sub.add_parser("serve", help="iş API'si (web hizmeti MVP çekirdeği, docs/SERVICE.md)")
    p.add_argument("--root", default="service_data", help="iş dizini")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8080)
    p.add_argument("--no-auth", action="store_true", help="tek yerel kullanıcı: hesap/kota yok")
    p.set_defaults(fn=cmd_serve)
    p = sub.add_parser("account", help="hizmet hesabı: plan göster/değiştir (yönetici)")
    p.add_argument("email")
    p.add_argument("--root", default="service_data")
    p.add_argument("--plan", choices=["free", "pro", "team"])
    p.set_defaults(fn=cmd_account)
    p = sub.add_parser("cad", help="rotalı karttan CAD paketi: KiCad projesi, STEP/GLB, PDF, ODB++, IPC-2581, netlist (zip)")
    p.add_argument("pcb", help="*.routed.kicad_pcb")
    p.add_argument("--sch", help="şema (varsayılan: kartın yanındaki <ad>.kicad_sch)")
    p.add_argument("-o", "--out", help="çıktı klasörü (varsayılan: kartın yanı)")
    p.add_argument("--no-render", action="store_true", help="3D PNG görüntüleri atla")
    p.add_argument("--json", action="store_true")
    p.set_defaults(fn=cmd_cad)
    p = sub.add_parser("fab", help="rotalı karttan Gerber+delik (zip), JLCPCB BOM ve CPL + kabul kontrolü")
    p.add_argument("pcb", help="*.routed.kicad_pcb")
    p.add_argument("-o", "--out", help="çıktı klasörü (varsayılan: kartın yanında fab/)")
    p.add_argument("--fab", default="jlcpcb_2layer", help="üretim profili")
    p.add_argument("--no-drc", action="store_true", help="DRC/eşlik kontrolünü atla")
    p.add_argument("--lcsc", help="LCSC eşleme CSV'si (Comment, Footprint, LCSC Part #)")
    p.add_argument("--json", action="store_true")
    p.set_defaults(fn=cmd_fab)
    add("spice", _later("D"), "ngspice simülasyonu")
    add("run", _later("E"), "tüm pipeline")
    add("emulate", _later("F"), "firmware'i sanal kartta çalıştır")
    return ap


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.fn(args)
    except FileNotFoundError as e:
        print(f"hata: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
