"""M3.1 real routing: critical nets first, the rest with Freerouting, a GND pour with
stitching, then KiCad DRC.

    route(pcb_in, pcb_out, fab, keepouts, critical=[...]) -> report

Stages (each one a separate process; pcbnew work runs in hardforge.route.pcbops):
  0. fanout    a locked via (+ short track) next to every ground SMD pad
  1. prepare   antenna keep-outs as copper rule areas; Specctra DSN; the pour net (GND) is put
               in its own class and never autorouted; critical nets get class HF_CRIT
  2. critical  Freerouting with every other class ignored, then the result is locked
  3. rest      Freerouting for the remaining nets (locked copper is fixed)
  4. rip-up    connections left: remove the copper around them, route them first (locked),
               then the rest again; kept only when it routes more (rip_rounds)
  5. pour      GND on both layers, a via next to every pad/island the pour did not join
               (found with KiCad DRC), stitching vias; up to `pour_rounds` rounds
  6. DRC       final violation / unconnected counts

Freerouting: HARDFORGE_FREEROUTING_JAR or ~/.cache/hardforge/freerouting-1.9.0.jar (Java 17+);
on a machine without a display it runs under xvfb-run. Analytics and update checks are off.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path
from typing import Optional

JAR_ENV = "HARDFORGE_FREEROUTING_JAR"
DEFAULT_JAR = Path.home() / ".cache" / "hardforge" / "freerouting-1.9.0.jar"
JAR_URL = "https://github.com/freerouting/freerouting/releases/download/v1.9.0/freerouting-1.9.0.jar"



def _copy_pro(pro: Path, pcb: Path) -> None:
    """Project file and custom DRC rules (.kicad_dru) next to a board copy."""
    shutil.copy(pro, pcb.with_suffix(".kicad_pro"))
    dru = pro.with_suffix(".kicad_dru")
    if dru.exists():
        shutil.copy(dru, pcb.with_suffix(".kicad_dru"))

def jar() -> Optional[Path]:
    p = Path(os.environ.get(JAR_ENV) or DEFAULT_JAR)
    return p if p.exists() else None


def install() -> int:
    """Download the Freerouting jar into the default location (CLI: hardforge route-install)."""
    import urllib.request
    DEFAULT_JAR.parent.mkdir(parents=True, exist_ok=True)
    tmp = DEFAULT_JAR.with_suffix(".part")
    urllib.request.urlretrieve(JAR_URL, tmp)
    tmp.replace(DEFAULT_JAR)
    print(f"Freerouting: {DEFAULT_JAR} ({DEFAULT_JAR.stat().st_size // 1024} KB)")
    if not shutil.which("java"):
        print("▲ java not found (Java 17+ needed)")
    return 0


def available() -> bool:
    return bool(jar() and shutil.which("java") and (os.environ.get("DISPLAY") or shutil.which("xvfb-run")))


def _ops(op: str, **args) -> dict:
    root = Path(__file__).resolve().parents[2]
    env = dict(os.environ, PYTHONPATH=str(root) + os.pathsep + os.environ.get("PYTHONPATH", ""))
    r = subprocess.run([sys.executable, "-m", "hardforge.route.pcbops", op, json.dumps(args)],
                       capture_output=True, text=True, env=env, timeout=600)
    line = next((ln for ln in reversed(r.stdout.splitlines()) if ln.startswith("{")), None)
    if r.returncode or line is None:
        raise RuntimeError(f"pcbops {op} failed: {(r.stderr or r.stdout)[-800:]}")
    return json.loads(line)


# Freerouting max passes per stage (HF_ROUTE_PASSES overrides). One stage alone looks done by ~8 passes
# (gateway rest stage: 8 → 4 open/21 s, 20 → 4 open/46 s), but whole runs leave more open with fewer passes:
# 8 passes — gateway 2/6 open, datalogger 2/3, ~-22 % time; 12 — gateway 2/1, datalogger 2/3, ~-10 %;
# 20 — gateway 1–3, datalogger 1–2. Kept at 20.
PASSES = int(os.environ.get("HF_ROUTE_PASSES", "20"))


def _freerouting(dsn: Path, ses: Path, ignore: list[str], passes: int, timeout: int, log: Path) -> dict:
    dsn, ses = Path(dsn).resolve(), Path(ses).resolve()    # it runs in dsn.parent: relative paths would break
    cmd = ["java", "-jar", str(jar()), "-de", str(dsn), "-do", str(ses), "-mp", str(passes), "-dct", "0", "-da"]
    if ignore:
        cmd += ["-inc", ",".join(ignore)]
    if not os.environ.get("DISPLAY"):
        cmd = ["xvfb-run", "-a"] + cmd
    t0 = time.time()
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, cwd=dsn.parent)
        out = r.stdout + r.stderr
    except subprocess.TimeoutExpired as e:
        out = (e.stdout or b"").decode(errors="replace") if isinstance(e.stdout, bytes) else (e.stdout or "")
        out += "\nTIMEOUT"
    log.write_text(out)
    return {"ok": ses.exists(), "seconds": round(time.time() - t0, 1)}


def _clean(pcb: Path, pour_net: str, rounds: int = 4, trim: bool = False) -> int:
    """Remove dangling track ends and one-layer signal vias (left by rip-up and Freerouting),
    one round per process. When removing a round's candidates together would open a connection,
    each candidate is tried on its own: the harmless ones go. trim (the finished board
    only, so it cannot steer the router): a track that carries a connection is cut back to its last one."""
    removed = 0
    for _ in range(rounds):
        r = _ops("clean", **{"in": str(pcb), "out": str(pcb), "keep_net": pour_net})
        if r["dangling_removed"] == 0:
            break
        if r["dangling_removed"] > 0:
            removed += r["dangling_removed"]
            continue
        n = 0
        for u in r.get("candidates", [])[:12]:
            one = _ops("clean", **{"in": str(pcb), "out": str(pcb), "keep_net": pour_net, "only": [u]})
            if trim and one["dangling_removed"] < 0:
                n += _ops("trim", **{"in": str(pcb), "out": str(pcb), "uuid": u})["trimmed"]
            n += max(0, one["dangling_removed"])
        removed += n
        if not n:
            break
    return removed


def _drc(pcb: Path) -> dict:
    from hardforge.eda import kicad_cli
    return kicad_cli.pcb_drc(pcb, parity=False)


def _unconnected(d: dict) -> list[list[dict]]:
    return [i["items"] for i in d["unconnected_items"]]


def _net_of(item: dict) -> str:
    m = re.search(r"\[([^\]]+)\]", item.get("description", ""))
    return m.group(1) if m else ""


SHAVE_MAX_MM = 0.01      # clearance deficits up to this are Freerouting rounding (45° segments: 0.1975 of 0.2)
SHAVE_EXTRA_MM = 0.002   # per side, on top of the deficit
_SEG = re.compile(r'\(segment\s+\(start ([-\d.]+) ([-\d.]+)\)\s+\(end ([-\d.]+) ([-\d.]+)\)\s+\(width ([\d.]+)\)'
                  r'\s+\(layer "([^"]+)"\)\s+\(net (\d+|"[^"]*")\)\s+\(uuid "([^"]+)"\)')


def _seg_dist(px, py, x0, y0, x1, y1) -> float:
    dx, dy = x1 - x0, y1 - y0
    t = 0.0 if dx == dy == 0 else max(0.0, min(1.0, ((px - x0) * dx + (py - y0) * dy) / (dx * dx + dy * dy)))
    return ((px - x0 - t * dx) ** 2 + (py - y0 - t * dy) ** 2) ** 0.5


def _shave(pcb: Path, d: dict, min_width: float) -> int:
    """Narrow the one track segment of a clearance error that misses by ≤ SHAVE_MAX_MM (Freerouting's rounding
    of 45° segments) just enough to clear it, if the segment stays ≥ the fab's minimum track width. A 2.5 µm miss
    on a 0.2 mm track gives 0.191 mm on that segment only; ripping up and re-routing the net costs far more.
    Returns the number of segments changed."""
    text = pcb.read_text(encoding="utf-8")
    edits: dict[tuple[int, int], str] = {}
    for v in d.get("violations", []):
        if v.get("type") != "clearance" or v.get("severity") != "error":
            continue
        m = re.search(r"clearance ([\d.]+) mm; actual ([\d.]+) mm", v.get("description", ""))
        items = v.get("items", [])
        trk = [i for i in items if i.get("description", "").startswith("Track")]
        if not m or len(trk) != 1 or len(items) != 2:
            continue
        deficit = float(m.group(1)) - float(m.group(2))
        if not 0 < deficit <= SHAVE_MAX_MM:
            continue
        sm = next((x for x in _SEG.finditer(text) if x.group(8) == trk[0].get("uuid")), None)
        if sm is None:
            continue
        w = float(sm.group(5)) - 2 * (deficit + SHAVE_EXTRA_MM)
        if w < min_width:
            continue
        edits[sm.span(5)] = f"{w:.4f}".rstrip("0").rstrip(".")
    for (a, b), w in sorted(edits.items(), reverse=True):
        text = text[:a] + w + text[b:]
    if edits:
        pcb.write_text(text, encoding="utf-8")
    return len(edits)


def _problems(d: dict, pour_net: str) -> list[tuple[str, tuple[float, float]]]:
    """(net, position) of every open signal connection and every copper error."""
    out = []
    for pair in _unconnected(d):
        if _net_of(pair[0]) != pour_net:
            out += [(_net_of(it), (it["pos"]["x"], it["pos"]["y"])) for it in pair if it.get("pos")]
    for v in d["violations"]:
        if v["severity"] == "error":
            out += [(_net_of(it), (it["pos"]["x"], it["pos"]["y"])) for it in v["items"]
                    if it.get("pos") and not it.get("description", "").startswith(("Rectangle", "Segment", "Zone"))]
    return out


def _score(problems) -> int:
    return len({xy for _, xy in problems})


def _targets(d: dict, net: str) -> list[dict]:
    """Stranded pour-net items from DRC: pads by ref/number, zone islands by position."""
    out, seen = [], set()
    for pair in _unconnected(d):
        if not all(_net_of(it) == net for it in pair):
            continue
        for it in pair:
            desc = it.get("description", "")
            m = re.match(r"Pad (\S+) \[[^\]]+\] of (\S+)", desc)
            if m:
                key = (m.group(2), m.group(1))
                if key not in seen:
                    seen.add(key)
                    out.append({"ref": m.group(2), "pad": m.group(1)})
            elif desc.startswith("Zone"):
                pos = it.get("pos") or {}
                key = (round(pos.get("x", 0), 1), round(pos.get("y", 0), 1))
                if key not in seen and pos:
                    seen.add(key)
                    out.append({"x": pos["x"], "y": pos["y"]})
    return out


def route(pcb_in: Path, pcb_out: Path, fab: dict, keepouts: Optional[list] = None,
          critical: Optional[list[str]] = None, pour_net: str = "GND", passes: Optional[int] = None,
          timeout: int = 240, pour_rounds: int = 3, rip_rounds: int = 2, rip_radius: float = 2.5,
          work: Optional[Path] = None, fanout: bool = True, widths: Optional[dict] = None,
          pairs: Optional[list[dict]] = None, heat: Optional[list[dict]] = None, crystal: str = "full",
          loops: Optional[list[list[str]]] = None) -> dict:
    """crystal: track-only keep-out under crystals (pcbops.crystal_rects): "full" (far layer + pad gaps),
    "far" (far layer only) or "off"."""
    if not available():
        return {"ok": False, "error": f"Freerouting not available (java + {DEFAULT_JAR} or ${JAR_ENV}); "
                                      f"download: {JAR_URL}"}
    t0 = time.time()
    passes = passes or PASSES
    pcb_in, pcb_out = Path(pcb_in), Path(pcb_out)
    work = Path(work) if work else pcb_out.parent / "route_work"
    work.mkdir(parents=True, exist_ok=True)
    cur = work / "stage0.kicad_pcb"
    shutil.copy(pcb_in, cur)
    pro = pcb_in.with_suffix(".kicad_pro")
    stages = []

    def stage_pcb(name):
        p = work / f"{name}.kicad_pcb"
        if pro.exists():
            _copy_pro(pro, p)
        return p

    if pro.exists():
        _copy_pro(pro, cur)

    def autoroute(name, src, ignore_fn, mp, crit=None):
        dsn, ses = work / f"{name}.dsn", work / f"{name}.ses"
        ses.unlink(missing_ok=True)
        prep = stage_pcb(name + "_in")
        info = _ops("prepare", **{"in": str(src), "out": str(prep), "dsn": str(dsn), "keepouts": keepouts or [],
                                  "pour_net": pour_net, "critical": crit or [], "crystal": crystal,
                                  "edge_clearance": float(fab.get("rules", {}).get("min_copper_edge_clearance", 0.3)),
                                  "route_width": float(fab.get("netclasses", {}).get("Default", {}).get("track_width", 0.2))})
        ignore = ignore_fn(info["classes"])
        fr = _freerouting(dsn, ses, ignore, mp, timeout, work / f"{name}.log")
        if not fr["ok"]:
            tail = (work / f"{name}.log").read_text(errors="replace")[-400:] if (work / f"{name}.log").exists() else ""
            stages.append({"stage": name, "ok": False, **fr, "log_tail": tail})
            return prep
        dst = stage_pcb(name)
        imp = _ops("import", **{"in": str(prep), "out": str(dst), "ses": str(ses),
                                "min_annular": float(fab.get("rules", {}).get("min_via_annular_width", 0.15)),
                                "min_drill": float(fab.get("rules", {}).get("min_through_hole_diameter", 0.3))})
        _clean(dst, pour_net)
        d = _drc(dst)
        left = [p for p in _unconnected(d) if _net_of(p[0]) != pour_net]
        errs = sum(1 for v in d["violations"] if v["severity"] == "error")
        stages.append({"stage": name, "ok": True, **fr, "tracks": imp["tracks"], "vias": imp["vias"],
                       "unrouted": len(left), "errors": errs})
        return dst

    def lock(src, name, value=True):
        dst = stage_pcb(name)
        _ops("lock", **{"in": str(src), "out": str(dst), "value": value})
        return dst

    only_crit = lambda cl: [c for c in cl if not c.startswith("HF_CRIT")]      # noqa: E731
    no_pour = lambda cl: [c for c in cl if c.startswith("HF_POUR")]            # noqa: E731

    straps = []
    if loops:                 # the switching loops' ground return on the component side, before anything can cut it
        dst = stage_pcb("loops")
        straps = _ops("loop_straps", **{"in": str(cur), "out": str(dst), "net": pour_net, "loops": loops,
                                        "keepouts": keepouts or [], "clearance": float(
                                            fab.get("netclasses", {}).get("Default", {}).get("clearance", 0.2))})["straps"]
        cur = dst
    fo = {"fanout_vias": 0, "pads": 0}
    if fanout:                # ground fanout first: a locked via next to every ground SMD pad
        fan = stage_pcb("fanout")
        fo = _ops("pour", **{"in": str(cur), "out": str(fan), "net": pour_net, "keepouts": keepouts or [],
                             "fab": fab, "fanout": True})
        cur = fan
    if critical:
        cur = lock(autoroute("critical", cur, only_crit, passes, critical), "critical_locked")
    cur = autoroute("rest", cur, no_pour, passes)
    # open connections and copper errors (Freerouting can leave a short or a clearance error
    # behind): rip up the copper around them, route those nets first, then the rest again;
    # a round is kept only when open connections + errors go down
    for rnd in range(rip_rounds):
        problems = _problems(_drc(cur), pour_net)
        if not problems:
            break
        nets = sorted({n.lstrip("/") for n, _ in problems if n and n != pour_net})
        pts = [xy for _, xy in problems]
        ripped = stage_pcb(f"rip{rnd}")
        rip = _ops("ripup", **{"in": str(cur), "out": str(ripped), "nets": nets, "points": pts,
                               "radius": rip_radius * (rnd + 1), "keep": pour_net, "force": True})
        first = lock(autoroute(f"rip{rnd}_first", ripped, only_crit, passes, nets), f"rip{rnd}_locked")
        cand = autoroute(f"rip{rnd}_rest", first, no_pour, passes)
        stages[-1]["ripped_nets"] = len(rip["nets"])
        if stages[-1].get("ok") and _score(_problems(_drc(cand), pour_net)) < _score(problems):
            cur = cand
    # differential pairs over their length tolerance: clear a corridor around the pair, route the
    # pair first (locked), then whatever the corridor took; kept only if the skew drops and open
    # connections + errors do not grow
    from hardforge.route import quality
    pair_rounds = []
    for k, pr in enumerate(p for p in (pairs or []) if p.get("max_skew_mm") is not None):
        before = quality.diff_pairs(cur, [pr])[0]
        if before["ok"]:
            continue
        nets = [n.lstrip("/") for n in pr["nets"]]
        ripped = stage_pcb(f"pair{k}")
        _ops("ripup", **{"in": str(cur), "out": str(ripped), "nets": nets, "radius": 0.8,
                         "points": quality.net_points(cur, nets), "keep": pour_net, "force": True})
        first = lock(autoroute(f"pair{k}_first", ripped, only_crit, passes, nets), f"pair{k}_locked")
        cand = autoroute(f"pair{k}_rest", first, no_pour, passes)
        after = quality.diff_pairs(cand, [pr])[0] if stages[-1].get("ok") else None
        kept = bool(after) and after["skew_mm"] < before["skew_mm"] and \
            _score(_problems(_drc(cand), pour_net)) <= _score(_problems(_drc(cur), pour_net))
        pair_rounds.append({"nets": nets, "skew_before": before["skew_mm"],
                            "skew_after": after and after["skew_mm"], "kept": kept})
        if kept:
            cur = cand
    cur = lock(cur, "unlocked", False)

    def finish(src, tag=""):
        """Widen high-current nets, then GND pour + vias for what it did not join + stitching."""
        cur, current = src, None
        # high-current nets were routed at their neck width: widen them wherever copper allows
        if widths:
            dst = stage_pcb(f"widened{tag}")
            current = _ops("widen", **{"in": str(cur), "out": str(dst), "widths": widths, "keepouts": list(keepouts or []),
                                       "clearance": float(fab.get("netclasses", {}).get("Default", {}).get("clearance", 0.2)),
                                       "edge": float(fab.get("rules", {}).get("min_copper_edge_clearance", 0.3))})
            if current.get("widened"):
                cur = dst
        pour_rep, targets, stitch = [], [], 5.0
        for i in range(pour_rounds):
            dst = stage_pcb(f"pour{tag}{i}")
            rep = _ops("pour", **{"in": str(cur), "out": str(dst), "net": pour_net, "keepouts": keepouts or [],
                                  "fab": fab, "targets": targets, "stitch": stitch})
            cur, stitch = dst, 0
            targets = _targets(_drc(cur), pour_net)
            pour_rep.append({"vias": rep["pad_vias"] + rep["stitch_vias"] + rep.get("fence_vias", 0),
                             "fence_vias": rep.get("fence_vias", 0), "stranded_left": len(targets)})
            if not targets:
                break
        return cur, current, pour_rep

    def score(d):
        return len(_unconnected(d)), sum(v["severity"] == "error" for v in d["violations"])

    pre = cur
    cur, current, pour_rep = finish(pre)
    # ground pads the pour could not join (an LQFP ground pin walled off by signal traces, no room
    # for a via): rip the copper around them off the pre-pour board, put a locked via next to each,
    # route again and pour again; kept only if open connections and errors go down
    rescue = []
    for rnd in range(GND_RESCUE_ROUNDS):
        lost = _ops("stranded", **{"in": str(cur), "net": pour_net})["pads"]
        if not lost:
            break
        ripped = stage_pcb(f"gnd{rnd}_rip")
        rip = _ops("ripup", **{"in": str(pre), "out": str(ripped), "nets": [],
                               "points": [(p["x"], p["y"]) for p in lost], "radius": 1.5, "keep": pour_net, "force": True})
        fan = stage_pcb(f"gnd{rnd}_fan")
        fv = _ops("pour", **{"in": str(ripped), "out": str(fan), "net": pour_net, "keepouts": keepouts or [],
                             "fab": fab, "fanout": True, "only": lost})
        nets = [n.lstrip("/") for n in rip["nets"] if n and n != pour_net]
        first = lock(autoroute(f"gnd{rnd}_first", fan, only_crit, passes, nets), f"gnd{rnd}_locked") if nets else fan
        rr = autoroute(f"gnd{rnd}_rest", first, no_pour, passes)
        kept, s0, s1 = False, score(_drc(cur)), None
        if stages[-1].get("ok"):
            pre2 = lock(rr, f"gnd{rnd}_unlocked", False)
            c2, cur2, pr2 = finish(pre2, f"_g{rnd}")
            s1 = score(_drc(c2))
            kept = s1[0] < s0[0] and s1[1] <= s0[1]
            if kept:
                pre, cur, current, pour_rep = pre2, c2, cur2, pr2
        rescue.append({"pads": [f"{p['ref']}.{p['pad']}" for p in lost], "vias": fv["fanout_vias"], "kept": kept,
                       "open_errors": [list(s0), list(s1) if s1 else None]})
        if not kept:
            break

    _clean(cur, pour_net, trim=True)           # stubs, track tails and one-layer vias a rip round left behind
    heat_rep = None
    if heat:                                   # thermal copper on regulator tabs; kept only if nothing breaks
        d0 = _drc(cur)
        dst = stage_pcb("heat")
        hr = _ops("heat", **{"in": str(cur), "out": str(dst), "items": heat, "fab": fab})
        s0, s1 = score(d0), score(_drc(dst))
        keep = s1[0] <= s0[0] and s1[1] <= s0[1]
        if keep:
            cur = dst
        heat_rep = {"kept": keep, "parts": hr["heat"], **({} if keep else {"why": f"open/errors {s0} → {s1}"})}
    pcb_out.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(cur, pcb_out)
    if pro.exists():
        _copy_pro(pro, pcb_out)
    d = _drc(pcb_out)
    if _shave(pcb_out, d, float(fab.get("rules", {}).get("min_track_width", 0.15))):
        d = _drc(pcb_out)
    unc = _unconnected(d)
    viol = Counter(v["type"] for v in d["violations"])
    errors = [v for v in d["violations"] if v["severity"] == "error"]
    return {"ok": not unc and not errors, "seconds": round(time.time() - t0, 1), "stages": stages,
            "fanout": {"vias": fo["fanout_vias"], "pads": fo["pads"]} if fanout else None,
            "router_failed": [st["stage"] for st in stages if st.get("ok") is False],
            "loop_straps": straps, "pour": pour_rep, "gnd_rescue": rescue, "heat": heat_rep, "unconnected": len(unc),
            "unconnected_nets": dict(Counter(_net_of(p[0]) for p in unc)),
            "violations": dict(viol), "errors": len(errors), "pcb": str(pcb_out),
            "current": current and current.get("nets"),
            "pair_rounds": pair_rounds, "diff_pairs": quality.diff_pairs(pcb_out, pairs or []),
            "problem_points": sorted({(n, round(x, 2), round(y, 2)) for n, (x, y) in _problems(d, pour_net)})}


GND_RESCUE_ROUNDS = 2


# The crystal keep-out stops foreign tracks under the crystal (gateway: 3 signals → 0) but can lengthen the
# crystal's own tracks (RP2040 logger: 22.8 mm vs. ≤15 without): one variant with it, one without.
VARIANTS = ({"fanout": True, "crystal": "full"}, {"fanout": False, "crystal": "off"})
# A third start (fanout, no crystal keep-out) was measured on 4 cores: datalogger 3 open either way, routing
# 190 → 295 s from CPU contention; gateway best-of-3 1 open vs 1–2. Not worth the time: two variants.


# optional second wave (escalate=ESCALATION), run only when the first leaves open connections or
# errors. Measured with tools/route_bench.py on BM1: first wave 0/5 clean (mean 1.8 open, 182 s);
# with the second wave 1/4 clean (mean 1.25, 388 s). Off by default: twice the time for a small gain.
ESCALATION = ({"fanout": True, "rip_rounds": 4}, {"fanout": False, "rip_rounds": 4, "rip_radius": 3.5})


def route_best(pcb_in: Path, pcb_out: Path, fab: dict, keepouts: Optional[list] = None,
               variants=VARIANTS, escalate=(), **kw) -> dict:
    """Freerouting's result depends a lot on the starting conditions: run the variants in
    parallel (each in its own work directory) and keep the one with the fewest open
    connections, then DRC errors, then EMC failures (only computed on a tie), then vias."""
    from concurrent.futures import ThreadPoolExecutor
    pcb_out = Path(pcb_out)
    base = pcb_out.parent / "route_work"

    def one(i_v):
        i, v = i_v
        out = base / f"v{i}" / pcb_out.name
        try:
            return i, route(pcb_in, out, fab, keepouts, work=base / f"v{i}" / "work", **{**kw, **v})
        except Exception as e:                 # a crashed variant must not take the others down
            return i, {"ok": False, "error": f"{type(e).__name__}: {e}"}

    t0 = time.time()
    with ThreadPoolExecutor(max_workers=len(variants)) as ex:
        results = dict(ex.map(one, enumerate(variants)))
    clean = any(r.get("unconnected") == 0 and r.get("errors") == 0 for r in results.values())
    if escalate and not clean:
        variants = tuple(variants) + tuple({k: v for k, v in e.items() if k not in kw or k == "fanout"}
                                           for e in escalate)
        with ThreadPoolExecutor(max_workers=len(escalate)) as ex:
            results.update(ex.map(one, list(enumerate(variants))[len(results):]))
    done = {i: r for i, r in results.items() if "unconnected" in r}
    if not done:
        return {"ok": False, "error": "; ".join(r.get("error", "?") for r in results.values())}
    top = min((r["unconnected"], r["errors"]) for r in done.values())
    tied = [i for i, r in done.items() if (r["unconnected"], r["errors"]) == top]
    if len(tied) > 1:                          # equal on copper: the variant with fewer EMC failures (crystal!)
        from hardforge.route import emc
        for i in tied:
            e = emc.check(Path(done[i]["pcb"]), [], keepouts=keepouts)
            done[i]["emc_failed"] = sum(1 for c in e.get("checks", []) if not c.get("ok"))
    best = min(done, key=lambda i: (done[i]["unconnected"], done[i]["errors"], done[i].get("emc_failed", 0),
                                    sum(s.get("vias", 0) for s in done[i]["stages"][-1:])))
    rep = dict(done[best])
    shutil.copy(rep["pcb"], pcb_out)
    pro = Path(rep["pcb"]).with_suffix(".kicad_pro")
    if pro.exists():
        _copy_pro(pro, pcb_out)
    rep.update({"pcb": str(pcb_out), "variant": variants[best], "seconds": round(time.time() - t0, 1),
                "variants": [{**variants[i], "unconnected": r.get("unconnected"), "errors": r.get("errors"),
                              **({"emc_failed": r["emc_failed"]} if "emc_failed" in r else {}),
                              "seconds": r.get("seconds"), **({"error": r["error"]} if "error" in r else {})}
                             for i, r in sorted(results.items())]})
    return rep
