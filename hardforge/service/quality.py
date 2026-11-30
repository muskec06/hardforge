"""Quality panel data: what the board jobs actually delivered (SERVICE.md MVP item 6).

Aggregated from the stored job records: how many finished, how many routed boards came out clean (no open
connection, no DRC error), the open connections left for the user to finish in KiCad, EMC and review results,
and wall time. The regression bench baseline (evals/bench_baseline.json, `hardforge bench`) is shown next to it
when the repository is at hand.
"""
from __future__ import annotations

import json
import statistics
from pathlib import Path
from typing import Optional

BASELINE = Path(__file__).resolve().parents[2] / "evals" / "bench_baseline.json"


def _ratio(s: Optional[str]) -> Optional[tuple[int, int]]:
    try:
        a, b = str(s).split("/")
        return int(a), int(b)
    except (ValueError, AttributeError):
        return None


def row(job: dict) -> dict:
    """One job as a table row."""
    s = job.get("summary") or {}
    rt = s.get("routing") or {}
    emc = s.get("emc") or {}
    secs = None
    if job.get("started") and job.get("finished"):
        secs = round(job["finished"] - job["started"], 1)
    o = job.get("options") or {}
    return {"id": job.get("id"), "created": job.get("created"), "status": job.get("status"),
            "result": s.get("status"), "routed": bool(o.get("route")) and "unconnected" in rt,
            "open": rt.get("unconnected"), "errors": rt.get("errors"),
            "emc": [emc.get("passed"), emc.get("total")] if emc.get("total") else None,
            "review": (s.get("metrics") or {}).get("review"), "seconds": secs,
            "design": o.get("design"), "version": o.get("version")}


def aggregate(jobs: list[dict], last: int = 25) -> dict:
    rows = sorted((row(j) for j in jobs if j), key=lambda r: r["created"] or 0, reverse=True)
    done = [r for r in rows if r["status"] == "done"]
    routed = [r for r in done if r["routed"]]
    clean = [r for r in routed if r["open"] == 0 and r["errors"] == 0]
    emc = [r["emc"] for r in routed if r["emc"]]
    rev = [x for x in (_ratio(r["review"]) for r in done) if x]
    secs = [r["seconds"] for r in routed if r["seconds"]]
    return {
        "jobs": len(rows), "done": len(done), "failed": sum(1 for r in rows if r["status"] == "failed"),
        "running": sum(1 for r in rows if r["status"] in ("queued", "running")),
        "routed": len(routed), "clean": len(clean),
        "clean_share": round(len(clean) / len(routed), 3) if routed else None,
        "open_mean": round(statistics.mean(r["open"] for r in routed), 2) if routed else None,
        "drc_error_boards": sum(1 for r in routed if r["errors"]),
        "emc_pass_share": round(sum(e[0] for e in emc) / sum(e[1] for e in emc), 3) if emc else None,
        "review_pass_share": round(sum(a for a, _ in rev) / sum(b for _, b in rev), 3) if rev else None,
        "route_seconds_median": round(statistics.median(secs), 1) if secs else None,
        "last": rows[:last],
    }


def baseline() -> Optional[dict]:
    """The regression bench baseline summary, when the repository's evals/ is present."""
    if not BASELINE.exists():
        return None
    b = json.loads(BASELINE.read_text())
    return {"git": b.get("git"), "date": b.get("date"), "summary": b.get("summary")}
