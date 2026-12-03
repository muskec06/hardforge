"""Public block catalogue (/library): every verified block with its circuit, parameters and the datasheet
calculations behind its values. Rendered on the server so it reads without JavaScript and can be indexed."""
from __future__ import annotations

import html
import re
from urllib.parse import quote

from hardforge.circuit.library import Library, default_library

_CSS = """
:root{--bg:#f3f5f1;--card:#fff;--ink:#18231d;--muted:#5b6a61;--rule:#d5ddd6;--accent:#b0622a}
@media (prefers-color-scheme:dark){:root{--bg:#111915;--card:#17221c;--ink:#e4ebe6;--muted:#9aaba1;--rule:#2c3b33;--accent:#e29a5f;color-scheme:dark}}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.55 system-ui,-apple-system,"Segoe UI",sans-serif}
main{max-width:1100px;margin:0 auto;padding:24px 16px 64px;display:grid;gap:16px}
h1{margin:0;font-size:24px} h2{margin:0;font-size:17px} h3{margin:8px 0 4px;font-size:13px;color:var(--muted);font-weight:600}
a{color:var(--accent)} code{font-size:13px}
.row{display:flex;gap:12px;flex-wrap:wrap;align-items:baseline;justify-content:space-between}
.card{background:var(--card);border:1px solid var(--rule);padding:16px;min-width:0;overflow-wrap:anywhere}
.muted{color:var(--muted)} .tag{font-size:12px;color:var(--muted);border:1px solid var(--rule);padding:1px 6px;margin-right:4px}
table{border-collapse:collapse;width:100%;font-size:13.5px} th,td{text-align:left;padding:4px 8px;border-bottom:1px solid var(--rule);vertical-align:top}
th{color:var(--muted);font-weight:600} nav{columns:3 220px;font-size:14px} nav a{display:block}
input{font:inherit;padding:6px 10px;width:100%;max-width:360px;border:1px solid var(--rule);background:var(--card);color:var(--ink)}
"""

_GROUPS = [("Memory", r"^(eeprom|spi_flash)"), ("MCU", r"_min$|_module$|^crystal"), ("Power", r"^(buck|boost|ldo|buckboost|power_mux|battery|liion|efuse|conn_power|load_switch)"),
           ("Protection", r"^(input_protection|reverse_protection|tvs)"), ("Interfaces", r"^(can|rs|usb|eth|lora|header|level)"),
           ("Sensors and analog", r"(i2c$|_adc$|^ina|^ntc|^rtd|^current|^tmp|^imu|^lis|^sht|^bme|^rtc)"),
           ("Outputs and inputs", r"^(relay|mosfet|motor|status_led|opto|button)"), ("Connectors and mechanics", r"^(terminal|obd|mounting)")]


def _group(name: str) -> str:
    return next((g for g, pat in _GROUPS if re.search(pat, name)), "Other")


def _e(x) -> str:
    return html.escape(str(x if x is not None else ""))


def render(lib: Library | None = None) -> str:
    lib = lib or default_library()
    blocks = sorted(lib.blocks.values(), key=lambda b: (_group(b.name), b.name))
    groups: dict[str, list] = {}
    for b in blocks:
        groups.setdefault(_group(b.name), []).append(b)
    nav = "".join(f"<h3>{_e(g)}</h3>" + "".join(f'<a href="#{_e(b.name)}">{_e(b.name)}</a>' for b in bs)
                  for g, bs in groups.items())
    cards = []
    for b in blocks:
        ports = " ".join(f'<span class="tag">{_e(k)}{"?" if p.optional else ""} · {_e(p.type)}</span>'
                         for k, p in b.ports.items())
        params = "".join(f"<tr><td><code>{_e(k)}</code></td><td>{_e(p.default)}"
                         + (f" <span class='muted'>({_e(' | '.join(map(str, p.choices)))})</span>" if p.choices else "")
                         + f"</td><td>{_e(p.doc)}</td></tr>" for k, p in b.params.items())
        calcs = "".join(f"<tr><td><code>{_e(c.fn)}</code></td><td>{_e(c.doc)}</td></tr>" for c in b.calc)
        parts = []
        for ref, u in b.parts.items():
            pd = lib.parts.get(u.part)
            mpn = pd.mpn if pd and pd.mpn else ""
            parts.append(f"<tr><td>{_e(ref)}</td><td>{_e(u.part)}{' · ' + _e(mpn) if mpn else ''}</td>"
                         f"<td>{_e(u.value or '')}</td><td class='muted'>{_e(u.when or '')}</td></tr>")
        desc = re.sub(r"\s+", " ", b.description.strip())
        cards.append(
            f'<section class="card" id="{_e(b.name)}" data-text="{_e((b.name + " " + b.title + " " + b.description).lower())}">'
            f'<div class="row"><h2>{_e(b.title or b.name)}</h2><code>{_e(b.name)}</code></div>'
            f'<p>{_e(desc)}</p>'
            f'<p><a href="/?req={_e(quote("A board using " + (b.title or b.name) + " (" + b.name + "): "))}#req">'
            f'Start a board with this block →</a></p>' + (f'<h3>Ports</h3><div>{ports}</div>' if ports else '')
            + (f"<h3>Parameters</h3><table><tr><th>Name</th><th>Default</th><th>Meaning</th></tr>{params}</table>" if params else "")
            + (f"<h3>Calculations</h3><table>{calcs}</table>" if calcs else "")
            + f"<h3>Parts</h3><table><tr><th>Ref</th><th>Part</th><th>Value</th><th>When</th></tr>{''.join(parts)}</table>"
            + "</section>")
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>HardForge Block Library</title>
<meta name="description" content="{len(blocks)} verified circuit blocks: datasheet reference circuits with the calculations behind every value.">
<style>{_CSS}</style></head><body><main>
<div class="row"><h1>Block library</h1><span><a href="/studio">Studio</a> · <a href="/">Home</a></span></div>
<p class="muted" style="margin:0">{len(blocks)} verified blocks, {len(lib.parts)} parts. Each block is a datasheet reference circuit;
its values come from the calculations listed with it, not from the AI. The AI Architect only picks blocks and parameters.</p>
<input id="q" type="search" placeholder="Filter: buck, CAN, 24 V, Li-ion…" aria-label="Filter blocks">
<section class="card"><nav>{nav}</nav></section>
{''.join(cards)}
</main><script>
document.getElementById("q").addEventListener("input", e => {{
  const q = e.target.value.trim().toLowerCase();
  document.querySelectorAll("section[data-text]").forEach(s => s.hidden = q && !s.dataset.text.includes(q));
}});
</script></body></html>"""
