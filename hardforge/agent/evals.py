"""M1.5 Architect evaluation: run the requests in evals/architect_cases.yaml and score the designs.

Each case is scored on what can be checked without a person: the design compiles, it uses the
expected library blocks (and not the forbidden ones), parameters the request states, block
counts, a minimum net count, and a block proposal when the request needs a function the library
lacks. `score` is passed checks / all checks; tokens and turns are reported for cost tracking.
"""
from __future__ import annotations

import time
from pathlib import Path
from typing import Optional

import yaml

from hardforge.core import yamlio

CASES = Path(__file__).resolve().parents[2] / "evals" / "architect_cases.yaml"


def load_cases(path: Path = CASES) -> list[dict]:
    return yaml.safe_load(Path(path).read_text())["cases"]


def _same(a, b) -> bool:
    """Parameter values equal as text, or as numbers with units ("1A" == 1, "8MHz" == "8 MHz")."""
    if str(a).replace(" ", "") == str(b).replace(" ", ""):
        return True
    from hardforge.calc.units import parse_value
    try:
        return abs(parse_value(str(a)) - parse_value(str(b))) <= 1e-9 * max(1.0, abs(parse_value(str(b))))
    except Exception:
        return False


def check(design_text: Optional[str], expect: dict, proposals: list[str]) -> list[dict]:
    """[{check, ok, detail}] for one case's design YAML text."""
    from hardforge.agent.architect import _compile
    out = []
    if not design_text:
        if expect.get("design_optional"):            # whole function out of library: proposals are the answer
            return [{"check": "block proposal", "ok": bool(proposals), "detail": proposals}]
        return [{"check": "submitted", "ok": False, "detail": "no design"}]
    cd, rep = _compile(design_text)
    out.append({"check": "compiles", "ok": bool(rep["ok"]), "detail": rep.get("errors", [])[:3]})
    if rep["ok"]:
        out.append({"check": "design checks clean", "ok": not rep.get("check_errors"),
                    "detail": [f"{c['code']}: {c['message']}" for c in rep.get("check_errors", [])][:3]})
    data = yamlio.loads(design_text) or {}
    blocks = data.get("blocks", {}) or {}
    types = [b.get("block") for b in blocks.values()]
    for t in expect.get("blocks", []):
        alts = t.split("|")                          # "a|b": any of the equivalent blocks
        out.append({"check": f"block {t}", "ok": any(x in types for x in alts), "detail": ""})
    for t in expect.get("no_blocks", []):
        out.append({"check": f"no block {t}", "ok": t not in types, "detail": ""})
    for t, n in (expect.get("count") or {}).items():
        out.append({"check": f"{n}× {t}", "ok": types.count(t) == n, "detail": types.count(t)})
    from hardforge.circuit.library import default_library
    lib = default_library()
    for t, ps in (expect.get("params") or {}).items():
        got = [b.get("params", {}) or {} for b in blocks.values() if b.get("block") == t]
        defaults = {k: p.default for k, p in lib.block(t).params.items()} if t in lib.blocks else {}
        got = [{**defaults, **g} for g in got]
        for k, v in ps.items():
            ok = any(_same(g.get(k, ""), v) for g in got)
            out.append({"check": f"{t}.{k} = {v}", "ok": ok, "detail": [g.get(k) for g in got]})
    for k, v in (expect.get("board") or {}).items():
        got = (data.get("board") or {}).get(k)
        out.append({"check": f"board.{k} = {v}", "ok": got == v, "detail": got})
    if "nets_min" in expect and cd is not None and rep["ok"]:
        n = len(cd.board.nets)
        out.append({"check": f"≥{expect['nets_min']} nets", "ok": n >= expect["nets_min"], "detail": n})
    for t, k in (expect.get("distinct") or {}).items():
        defaults = {n: p.default for n, p in lib.block(t).params.items()} if t in lib.blocks else {}
        vals = [str({**defaults, **(b.get("params") or {})}.get(k)) for b in blocks.values() if b.get("block") == t]
        out.append({"check": f"{t}.{k} distinct", "ok": len(vals) > 1 and len(set(vals)) == len(vals),
                    "detail": vals})
    if expect.get("same_net"):
        nets = _endpoint_nets(data)
        for pair in expect["same_net"]:
            sets = [_nets_of(nets, blocks, ep) for ep in pair]
            ok = bool(sets) and all(sets) and bool(set.intersection(*sets))
            out.append({"check": "same net " + " ~ ".join(pair), "ok": ok, "detail": [sorted(x) for x in sets]})
    if expect.get("proposals"):
        out.append({"check": "block proposal", "ok": bool(proposals), "detail": proposals})
    return out


def _endpoint_nets(data: dict) -> dict[str, set]:
    """'instance.PORT' -> nets it is on, from block port bindings and the connections list."""
    nets: dict[str, set] = {}
    for inst, b in (data.get("blocks") or {}).items():
        for port, net in ((b or {}).get("ports") or {}).items():
            nets.setdefault(f"{inst}.{port}", set()).add(str(net))
    for net, eps in (data.get("connections") or {}).items():
        for ep in eps or []:
            nets.setdefault(str(ep), set()).add(str(net))
    return nets


def _nets_of(nets: dict, blocks: dict, endpoint: str) -> set:
    """Nets of a type-level endpoint 'type_a|type_b.PORT' over every instance of those block types."""
    types, port = endpoint.rsplit(".", 1)
    alts = types.split("|")
    return {n for inst, b in blocks.items() if (b or {}).get("block") in alts
            for n in nets.get(f"{inst}.{port}", set())}


def run(out_dir: Path, only: Optional[list[str]] = None, client=None, **kw) -> dict:
    from hardforge.agent.architect import MODEL, Architect
    from hardforge.agent.providers import cost_usd
    model = kw.get("model", MODEL)
    out_dir = Path(out_dir)
    results = []
    for case in load_cases():
        if only and case["id"] not in only:
            continue
        t0 = time.time()
        path = out_dir / case["id"] / f"{case['id']}.design.yaml"
        res = Architect(path, client=client, **kw).run(case["request"])
        text = Path(res.design_path).read_text() if res.design_path else None
        checks = check(text, case.get("expect", {}), res.proposals)
        passed = sum(c["ok"] for c in checks)
        results.append({"id": case["id"], "status": res.status, "score": round(passed / max(1, len(checks)), 2),
                        "passed": passed, "total": len(checks), "failed": [c for c in checks if not c["ok"]],
                        "turns": res.turns, "usage": res.usage, "usd": cost_usd(model, res.usage or {}),
                        "seconds": round(time.time() - t0, 1), "error": res.error})
    total = sum(r["passed"] for r in results), sum(r["total"] for r in results)
    usd = [r["usd"] for r in results if r["usd"] is not None]
    return {"model": model, "cases": results, "passed": total[0], "total": total[1],
            "score": round(total[0] / max(1, total[1]), 2), "usd": round(sum(usd), 2) if usd else None}


def score_dir(out_dir: Path, only: Optional[list[str]] = None, model: str = "external") -> dict:
    """Score designs written by something other than the API loop (e.g. a coding agent driving
    `hardforge architect-tool`): <out>/<id>/<id>.design.yaml and <out>/<id>/proposed_blocks/*.yaml."""
    out_dir = Path(out_dir)
    results = []
    for case in load_cases():
        if only and case["id"] not in only:
            continue
        d = out_dir / case["id"]
        path = d / f"{case['id']}.design.yaml"
        text = path.read_text() if path.exists() else None
        proposals = sorted(str(x) for x in (d / "proposed_blocks").glob("*.yaml")) if (d / "proposed_blocks").exists() else []
        checks = check(text, case.get("expect", {}), proposals)
        passed = sum(c["ok"] for c in checks)
        results.append({"id": case["id"], "status": "ok" if text else "failed",
                        "score": round(passed / max(1, len(checks)), 2), "passed": passed, "total": len(checks),
                        "failed": [c for c in checks if not c["ok"]], "turns": 0, "usage": {}, "usd": None,
                        "seconds": 0, "error": "" if text else "no design"})
    total = sum(r["passed"] for r in results), sum(r["total"] for r in results)
    return {"model": model, "cases": results, "passed": total[0], "total": total[1],
            "score": round(total[0] / max(1, total[1]), 2), "usd": None}
