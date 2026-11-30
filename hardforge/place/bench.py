"""Regression bench: the reference boards through the whole flow, several runs each, against a baseline.

Freerouting varies from run to run (the same gateway board: 1–6 open connections), so a placement or routing
change is judged on the mean over runs and designs, never on one run. `placement_only` is the quick proxy
(placement is deterministic, ~1 min per board) — but a better proxy does not mean better routing (MCU rotation
trial: signal HPWL −14 %, routing worse), so a change is accepted on the routed bench.

    hardforge bench -o out/bench                       # suite evals/bench.yaml, its `runs`
    hardforge bench -o out/bench --baseline evals/bench_baseline.json
"""
from __future__ import annotations

import json
import statistics
import subprocess
import time
from pathlib import Path
from typing import Optional

ROOT = Path(__file__).resolve().parents[2]
SUITE = ROOT / "evals" / "bench.yaml"
BASELINE = ROOT / "evals" / "bench_baseline.json"                     # routed
BASELINE_PLACEMENT = ROOT / "evals" / "bench_baseline_placement.json"  # placement only

# a design is worse than its baseline when (means over runs):
WORSE_OPEN = 0.75        # open connections up by more than this
WORSE_EMC = 0.5          # EMC checks passed down by more than this
WORSE_TIME = 1.35        # wall time up by more than this factor
WORSE_PROXY = 0.05       # placement cost / signal HPWL up by more than 5 %


def load_suite(path: Optional[Path] = None) -> dict:
    from hardforge.core import yamlio
    s = yamlio.load(Path(path or SUITE))
    return {"runs": int(s.get("runs", 2)), "designs": dict(s["designs"])}


def _git() -> str:
    try:
        return subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True,
                              text=True).stdout.strip()
    except Exception:
        return ""


def one(design: Path, out: Path, placement_only: bool = False) -> dict:
    """One flow run → the numbers the bench compares."""
    from hardforge.place import flow
    t = time.time()
    rep = flow.run(design, out_dir=out, route=not placement_only, cad=False)
    p = rep.get("placement") or {}
    b = p.get("breakdown") or {}
    rv = rep.get("review") or {}
    r = {"seconds": round(time.time() - t, 1), "cost": p.get("cost"), "hpwl": b.get("signal_hpwl_mm"),
         "rudy": b.get("rudy_peak"), "review": [rv.get("passed"), rv.get("total")]}
    if not placement_only:
        rt = rep.get("routing") or {}
        emc = rep.get("emc") or {}
        r.update({"open": rt.get("unconnected"), "errors": rt.get("errors"),
                  "open_nets": sorted((rt.get("unconnected_nets") or {}).keys()),
                  "emc": [emc.get("passed"), emc.get("total")], "finish": rt.get("finish"),
                  "repairs": [{k: x.get(k) for k in ("before", "after", "kept")}
                              for x in rep.get("route_repairs") or []]})
    return r


def summarize(runs: list[dict]) -> dict:
    """Mean / min / max over the runs of one design."""
    out = {"runs": len(runs)}
    for k in ("open", "errors", "seconds", "cost", "hpwl", "rudy"):
        v = [r[k] for r in runs if r.get(k) is not None]
        if v:
            out[k] = {"mean": round(statistics.mean(v), 2), "min": min(v), "max": max(v)}
    emc = [r["emc"][0] for r in runs if r.get("emc") and r["emc"][0] is not None]
    if emc:
        out["emc_passed"] = {"mean": round(statistics.mean(emc), 2), "min": min(emc), "max": max(emc)}
    clean = [r for r in runs if r.get("open") == 0 and r.get("errors") == 0]
    if any("open" in r for r in runs):
        out["clean"] = len(clean)
    return out


def compare(cur: dict, base: dict) -> dict:
    """Per design: worse / better / same against the baseline summary, with the reasons."""
    res = {}
    for name, s in cur.items():
        b = base.get(name)
        if not b:
            res[name] = {"verdict": "new"}
            continue
        why_w, why_b = [], []

        def m(d, k):
            return (d.get(k) or {}).get("mean")
        o, ob = m(s, "open"), m(b, "open")
        if o is not None and ob is not None:
            if o > ob + WORSE_OPEN:
                why_w.append(f"open {ob} → {o}")
            elif o < ob - WORSE_OPEN:
                why_b.append(f"open {ob} → {o}")
        e = (s.get("errors") or {}).get("max")
        if e:
            why_w.append(f"DRC errors {e}")
        em, emb = m(s, "emc_passed"), m(b, "emc_passed")
        if em is not None and emb is not None and em < emb - WORSE_EMC:
            why_w.append(f"EMC {emb} → {em}")
        t, tb = m(s, "seconds"), m(b, "seconds")
        if t and tb and t > tb * WORSE_TIME:
            why_w.append(f"time {tb} → {t} s")
        elif t and tb and t < tb / WORSE_TIME:
            why_b.append(f"time {tb} → {t} s")
        for k in ("cost", "hpwl"):             # placement proxy: reported, a rise counts against the change
            v, vb = m(s, k), m(b, k)
            if v is not None and vb and v > vb * (1 + WORSE_PROXY):
                why_w.append(f"{k} {vb} → {v}")
            elif v is not None and vb and v < vb * (1 - WORSE_PROXY):
                why_b.append(f"{k} {vb} → {v}")
        if s.get("clean", 0) > b.get("clean", 0):
            why_b.append(f"clean boards {b.get('clean', 0)} → {s['clean']}")
        res[name] = {"verdict": "worse" if why_w else "better" if why_b else "same", "why": why_w or why_b}
    return res


def run(out: Path, suite: Optional[Path] = None, runs: Optional[int] = None, only: Optional[list] = None,
        placement_only: bool = False, baseline: Optional[Path] = None, log=print) -> dict:
    s = load_suite(suite)
    n = 1 if placement_only else (runs or s["runs"])
    out = Path(out)
    results, summary = {}, {}
    for name, path in s["designs"].items():
        if only and name not in only:
            continue
        results[name] = []
        for k in range(n):
            r = one(ROOT / path, out / name / f"run{k + 1}", placement_only)
            results[name].append(r)
            log(f"{name} #{k + 1}: " + ", ".join(f"{x}={r.get(x)}" for x in
                                                 ("open", "errors", "emc", "seconds", "hpwl") if x in r))
        summary[name] = summarize(results[name])
    rep = {"git": _git(), "date": time.strftime("%Y-%m-%d %H:%M"), "placement_only": placement_only,
           "summary": summary, "runs": results}
    base = Path(baseline) if baseline else None
    if base and base.exists():
        b = json.loads(base.read_text())
        if bool(b.get("placement_only")) == placement_only:
            rep["compare"] = compare(summary, b.get("summary", {}))
            rep["baseline"] = {"git": b.get("git"), "date": b.get("date")}
    out.mkdir(parents=True, exist_ok=True)
    (out / "bench.json").write_text(json.dumps(rep, indent=1, ensure_ascii=False))
    return rep
