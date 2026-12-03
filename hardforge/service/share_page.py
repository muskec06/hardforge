"""Read-only page of one shared design version (/s/<token>): schematic, datasheet calculations, warnings, YAML."""
from __future__ import annotations

import html
import time

from hardforge.service.library_page import _CSS


def _e(x) -> str:
    return html.escape(str(x if x is not None else ""))


def _board(token: str, b: dict | None) -> str:
    if b is None:
        return ""
    left = b.get("left")
    note = ("routed, nothing left open" if left == 0 else f"routed, {left} connection(s) left to finish in KiCad"
            if left else "placed (not routed)")
    return (f'<section class="card"><h2>Board</h2><p class="muted">{_e(note)}</p>'
            f'<a href="/s/{_e(token)}/board.svg"><img src="/s/{_e(token)}/board.svg" alt="board"></a></section>')


def render(name: str, v: dict, token: str, board: dict | None = None) -> str:
    s = v.get("summary") or {}
    calcs = "".join(f"<tr><td>{_e(c['block'])}</td><td><code>{_e(c['fn'])}</code></td><td>"
                    + _e(", ".join(f"{k} {x}" for k, x in (c.get("result") or {}).items())) + "</td><td>"
                    + "".join(f"<div class='warn'>{_e(w)}</div>" for w in c.get("warnings", [])) + "</td></tr>"
                    for c in s.get("calcs", []))
    warns = "".join(f"<li>{_e(w['message'])}</li>" for w in s.get("warnings", []))
    when = time.strftime("%Y-%m-%d", time.gmtime(v.get("created") or 0))
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><meta name="robots" content="noindex">
<title>{_e(name)} · HardForge</title><style>{_CSS} .warn{{color:#9a6400}} img{{width:100%;height:auto;background:#fff}}
pre{{white-space:pre-wrap;font-size:12.5px;margin:0}}</style></head><body><main>
<div class="row"><h1>{_e(name)}</h1><span class="muted">version {v['n']} · {when} · read-only</span></div>
<p class="muted" style="margin:0">{s.get('parts', '—')} parts, {s.get('nets', '—')} nets. Shared from
<a href="/">HardForge</a>: blocks are datasheet reference circuits; the values below come from their calculations.
An engineer must review a design before it is built.</p>
<section class="card"><h2>Schematic</h2><a href="/s/{_e(token)}/schematic.svg"><img src="/s/{_e(token)}/schematic.svg" alt="schematic"></a></section>
{_board(token, board)}
{f'<section class="card"><h2>Calculations</h2><table><tr><th>Block</th><th>Calculation</th><th>Result</th><th>Warnings</th></tr>{calcs}</table></section>' if calcs else ''}
{f'<section class="card"><h2>Compiler warnings</h2><ul>{warns}</ul></section>' if warns else ''}
<section class="card"><h2>Design (YAML)</h2><pre>{_e(v['yaml'])}</pre></section>
</main></body></html>"""
