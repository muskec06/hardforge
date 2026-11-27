"""Run-to-run spread of the router: place a design once, route the same board N times.

    python tools/route_bench.py examples/thermostat/design/thermostat.design.yaml -n 4 -o /tmp/rb

Prints open connections / DRC errors / seconds / chosen variant per run and the mean, so a
routing change can be judged on more than one (noisy) run. Extra keyword arguments for
freeroute.route_best can be given as JSON with --kw (e.g. '{"variants": [{"fanout": true}]}').
"""
from __future__ import annotations

import argparse
import json
import statistics
from pathlib import Path


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("design")
    ap.add_argument("-n", type=int, default=3)
    ap.add_argument("-o", "--out", required=True)
    ap.add_argument("--kw", default="{}", help="JSON kwargs for route_best")
    a = ap.parse_args()
    from hardforge.circuit.compiler import Design, compile_design
    from hardforge.eda.kicad_pcb import load_fab
    from hardforge.place import flow
    from hardforge.place import spec as pspec
    out = Path(a.out)
    design = Design.load(Path(a.design))
    rep = flow.run(Path(a.design), out_dir=out / "placed", verify=False, route=False)
    cd = compile_design(design)
    sp = pspec.build_spec(cd, tuple(design.board.size) if design.board.size else None)
    pcb = Path(rep["pcb"])
    fab = load_fab(design.board.fab)
    extra = json.loads(a.kw)
    rows = []
    for i in range(a.n):
        if extra:
            from hardforge.route import freeroute
            orig = freeroute.route_best
            freeroute.route_best = lambda *x, **k: orig(*x, **{**k, **extra})
        rt = flow._route(pcb, out / f"run{i}" / pcb.name.replace(".kicad_pcb", ".routed.kicad_pcb"), fab, cd, sp,
                         [], True, False, rep.get("currents"))
        if extra:
            freeroute.route_best = orig
        rows.append({"run": i, "open": rt.get("unconnected"), "errors": rt.get("errors"),
                     "seconds": rt.get("seconds"), "variant": rt.get("variant"),
                     "gnd_rescue": [g["kept"] for g in rt.get("gnd_rescue") or []]})
        print(json.dumps(rows[-1]), flush=True)
    ok = [r for r in rows if r["open"] is not None]
    if ok:
        print(json.dumps({"runs": len(ok), "open_mean": round(statistics.mean(r["open"] for r in ok), 2),
                          "clean": sum(r["open"] == 0 and r["errors"] == 0 for r in ok),
                          "seconds_mean": round(statistics.mean(r["seconds"] for r in ok), 1)}))


if __name__ == "__main__":
    main()
