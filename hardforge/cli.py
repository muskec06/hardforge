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
    from hardforge.circuit.compiler import Design, compile_design
    from hardforge.eda import kicad_cli
    from hardforge.eda.kicad_pcb import write_pcb
    from hardforge.eda.kicad_sch import write_schematic
    from hardforge.eda.pcb_preview import preview_svg
    src = Path(args.design)
    design = Design.load(src)
    cd = compile_design(design)
    if not cd.ok:
        for i in cd.issues:
            print(f"{_SEV_ICON[i.severity]} {i.severity.upper():7} {i.path}: {i.message}")
        print("Derleme başarısız; kart yazılmadı.")
        return 1
    size = tuple(design.board.size) if design.board.size else None
    if args.size:
        w, _, h = args.size.lower().partition("x")
        size = (float(w), float(h))
    out_dir = Path(args.out) if args.out else src.parent / "out"
    sch = out_dir / f"{design.name}.kicad_sch"
    write_schematic(cd, sch)
    have_cli = kicad_cli.available() and not args.no_verify
    pin_nets = kicad_cli.pin_nets(sch) if have_cli else None
    pcb = out_dir / f"{design.name}.kicad_pcb"
    from hardforge.place import spec as pspec
    sp = pspec.build_spec(cd, size)
    spec_findings = pspec.validate(sp, cd)
    if args.rules:
        import json as _json
        extra = _json.loads(Path(args.rules).read_text(encoding="utf-8"))
        spec_findings += pspec.merge_llm_rules(sp, extra.get("rules", extra), cd, source=args.rules_source)
    pspec.dump(sp, out_dir / f"{design.name}.placement_spec.json")
    if any(f.severity == "error" for f in spec_findings):
        for f in spec_findings:
            print(f"{_SEV_ICON.get(f.severity, '•')} spec {f.code}: {f.message}" + (f"  → {f.fix}" if f.fix else ""))
        print("Yerleşim kuralları geçersiz; kart yazılmadı.")
        return 1
    r = write_pcb(cd, pcb, size=size, fab=args.fab or design.board.fab, pin_nets=pin_nets, placer=args.placer,
                  seeds=tuple(range(1, args.seeds + 1)), iters=args.iters, spec=sp)
    from hardforge.eda.kicad_pcb import load_fab
    from hardforge.place.review import review
    rv = review(pcb, cd, load_fab(args.fab or design.board.fab), spec=sp)
    route = None
    if not args.no_route_check and r.fits:
        from hardforge.route.grid import antenna_keepouts, check
        ko = antenna_keepouts(pcb, cd, sp)
        route = check(pcb, load_fab(args.fab or design.board.fab), ko)
        preview_svg(pcb, out_dir / f"{design.name}.routecheck.svg", routes=route.paths, keepouts=ko,
                    title=f"rotalanabilirlik {route.routed}/{route.connections}")
    marks = {}
    for c in rv["checks"]:
        if not c["ok"]:
            for ref in c["refs"][:1]:
                marks[ref] = f"{c['code']}: {c['detail']}"
    prev = preview_svg(pcb, out_dir / f"{design.name}.placement.svg", marks=marks,
                       title=f"inceleme {rv['passed']}/{rv['total']}")
    report = {"pcb": str(pcb), "size_mm": r.size, "footprints": r.footprints, "nets": r.nets,
              "fits": r.fits, "courtyard_utilisation": round(r.utilisation, 3), "warnings": r.warnings,
              "fab_adaptations": r.adaptations, "preview": str(prev),
              "placement": r.placement, "review": rv,
              "route_check": None if route is None else {
                  "routed": route.routed, "connections": route.connections, "failed": route.failed,
                  "overflow_cells": route.overflow_cells, "length_mm": route.length_mm, "vias": route.vias,
                  "bottom_share": route.bottom_share, "gnd_pads_without_via_room": route.gnd_pads_without_via_room},
              "spec": {"rules": len(sp["rules"]), "findings": [vars(f) for f in spec_findings],
                       "sources": {k: sum(1 for x in sp["rules"] if x.get("source", "").split(":")[0] == k)
                                   for k in ("block", "derived", "llm", "user")}}}
    rc = 0
    if have_cli:
        d = kicad_cli.pcb_drc(pcb)
        from collections import Counter
        report["drc"] = {k: dict(Counter(v["type"] for v in d[k])) for k in d}
        report["parity"] = [v["description"] for v in d["schematic_parity"]]
        report["svg"] = str(kicad_cli.export_pcb_svg(pcb, out_dir / f"{design.name}.pcb.svg"))
        errors = [v for v in d["violations"] if v["severity"] == "error"]
        rc = 1 if (d["schematic_parity"] or errors or not r.fits or rv["passed"] < rv["total"]
                   or (route is not None and not route.ok)) else 0
    if args.json:
        print(json.dumps(report, indent=2, ensure_ascii=False))
        return rc
    print(f"Kart    : {pcb}  ({r.size[0]:g}×{r.size[1]:g} mm, {r.footprints} footprint, {r.nets} net, "
          f"courtyard doluluğu %{100 * r.utilisation:.0f})")
    for w in r.warnings:
        print(f"▲ {w}")
    for a in r.adaptations:
        print(f"  üretim uyarlaması: {a}")
    src = report["spec"]["sources"]
    print(f"Kurallar: {len(sp['rules'])} (blok {src['block']}, türetilmiş {src['derived']}, "
          f"LLM {src['llm']}, kullanıcı {src['user']}) → {out_dir / (design.name + '.placement_spec.json')}")
    for f in spec_findings:
        print(f"  {_SEV_ICON.get(f.severity, '•')} spec {f.code}: {f.message}" + (f"  → {f.fix}" if f.fix else ""))
    print(f"İnceleme: {rv['passed']}/{rv['total']} kontrol (puan {rv['score']})  " +
          "  ".join(f"{k} {v['ok']}/{v['total']}" for k, v in rv["summary"].items()))
    for c in rv["checks"]:
        if not c["ok"]:
            print(f"  ✖ {c['code']:16} {c['detail']}")
    if route is not None:
        print(f"Rotalanabilirlik: {route.routed}/{route.connections} bağlantı, taşma {route.overflow_cells} hücre, "
              f"{route.length_mm} mm iz, {route.vias} via, alt katman %{100 * route.bottom_share:.0f} "
              f"(GND dökümle; ızgara tahmini, son rota değil)")
        for f_ in route.failed[:8]:
            print(f"  ✖ rotalanamadı: {f_}")
        if route.gnd_pads_without_via_room:
            print(f"  ▲ GND pad'i via yeri yok: {', '.join(route.gnd_pads_without_via_room)}")
    if r.placement:
        pr = r.placement
        bad = [x for x in pr["rules"] if not x["ok"]]
        print(f"Yerleşim: motor, tohum {pr['seed']}, sinyal HPWL {pr['breakdown']['signal_hpwl_mm']} mm, "
              f"kural {len(pr['rules']) - len(bad)}/{len(pr['rules'])} sağlandı")
        for x in bad:
            print(f"▲ kural: {x['label']}  {({k: v for k, v in x.items() if k not in ('rule', 'label', 'ok')})}")
    if "drc" in report:
        for k, v in report["drc"].items():
            print(f"DRC {k:18}: {sum(v.values()):3}  {v if v else ''}")
        print(f"Eşlik   : {'tam (kart = şema)' if not report['parity'] else str(len(report['parity'])) + ' sorun'}")
        print(f"Görünüm : {report['svg']}")
    print(f"Yerleşim: {prev}")
    return rc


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
    p.add_argument("--no-route-check", action="store_true", help="ızgara rotalanabilirlik kontrolünü atla")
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
    add("bom", _later("B5"), "sipariş edilebilir BOM")
    add("spice", _later("D"), "ngspice simülasyonu")
    add("run", _later("E"), "tüm pipeline")
    add("mcp", _later("E"), "MCP sunucusu")
    add("serve", _later("E"), "HTTP API + web paneli")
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
