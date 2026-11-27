"""Studio server for the usage video.

    python tools/video/server.py --root /tmp/hfvideo --port 8780                 # real: Architect via the API key
    python tools/video/server.py --root /tmp/hfvideo --port 8780 --rehearsal     # scripted Architect (no key)
        [--board-cache DIR]   # board jobs copy a finished flow output after a short delay (the real job takes
                              # minutes; the video says the board step is sped up)

Rehearsal mode replays an Architect session that builds the gateway example from scratch (with a compile error
it fixes, as the real model does) and then applies the change request. It exists to rehearse camera work and
timing; the published video is recorded against the real model.
"""
from __future__ import annotations

import argparse
import shutil
import sys
import time
from pathlib import Path
from types import SimpleNamespace as NS

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

EX = ROOT / "hardforge" / "library" / "examples"


def _r(content, stop="tool_use"):
    return NS(content=content, stop_reason=stop, usage=NS(input_tokens=0, output_tokens=0, cache_read_input_tokens=0))


def _c(i, tool, **kw):
    return NS(type="tool_use", id=f"r{i}", name=tool, input=kw)


def _t(x):
    return NS(type="text", text=x)


def gateway_edit(text: str) -> str:
    """The change request of the video: a third isolated input, output current monitoring up to 3 A."""
    t = text.replace("params: {i_max: 2, pullups: true}", "params: {i_max: 3, pullups: true}")
    t = t.replace("  di_term: {block: terminal_3pin_lv, ports: {P3: DI_COM}}\n",
                  "  di_term: {block: terminal_3pin_lv, ports: {P3: DI_COM}}\n"
                  "  di3:     {block: opto_input_pc817,      ports: {VCC: +3V3, GND: GND, IN_COM: DI_COM}}\n"
                  "  di3_term: {block: terminal_3pin_lv, ports: {P2: DI_COM, P3: DI_COM}}\n")
    t = t.replace("  DI2_IN:     [di2.IN, di_term.P2]\n",
                  "  DI2_IN:     [di2.IN, di_term.P2]\n  DI3:        [mcu.PB2, di3.OUT]\n  DI3_IN:     [di3.IN, di3_term.P1]\n")
    return t


class Rehearsal:
    """A scripted Messages API client: session 1 designs the gateway, session 2 edits it."""

    def __init__(self, pace: float = 1.4):
        self.pace, self.beta = pace, NS(messages=NS(create=self.create))
        g = (EX / "gateway.design.yaml").read_text()
        broken = g.replace("{block: stm32g431_min,", "{block: stm32g431_minimal,")
        self.sessions = [[
            _r([_t("24 V besleme, CAN FD ve RS-485 için kütüphaneye bakıyorum."), _c(1, "hf_list_blocks")]),
            _r([_c(2, "hf_block_info", name="stm32g431_min"), _c(3, "hf_block_info", name="canfd_tcan332"),
                _c(4, "hf_block_info", name="rs485_thvd1450")]),
            _r([_c(5, "hf_block_info", name="opto_input_pc817"), _c(6, "hf_block_info", name="ina219_monitor"),
                _c(7, "hf_block_info", name="buck_lmr36510")]),
            _r([_t("Tasarımı yazdım, derleyiciyle denetliyorum."), _c(8, "hf_check_design", yaml=broken)]),
            _r([_t("Blok adını düzelttim."), _c(9, "hf_check_design", yaml=g)]),
            _r([_c(10, "hf_submit_design", yaml=g)]),
            _r([_t("Ağ geçidi hazır: STM32G431 (FDCAN1 PA11/PA12, BOOT0 pini kullanılmadı), TCAN332 CAN FD, "
                   "THVD1450 RS-485 (yön PA1), 2 izole giriş (PC817, 15–30 V), 2 MOSFET çıkış (1 A), INA219 ile "
                   "çıkış akımı, EEPROM, BME280, LMR36510 ile 24 V → 3.3 V. Varsayımlar: giriş 18–32 V, "
                   "3.3 V yükü ≤ 0.6 A, saha bağlantıları 3.5 mm klemens.")], stop="end_turn"),
        ], None]
        self.i = self.k = 0

    def create(self, **kw):
        time.sleep(self.pace)
        first = kw["messages"][0]["content"]
        if isinstance(first, str) and first.startswith("Current design:") and self.sessions[1] is None:
            base = first.split("```yaml\n", 1)[1].split("\n```", 1)[0]
            e = gateway_edit(base + "\n")
            self.sessions[1] = [
                _r([_t("Üçüncü izole giriş ve 3 A akım ölçümü için tasarımı güncelliyorum."),
                    _c(11, "hf_block_info", name="opto_input_pc817")]),
                _r([_c(12, "hf_check_design", yaml=e)]),
                _r([_c(13, "hf_submit_design", yaml=e)]),
                _r([_t("DI3 eklendi (PB2, ayrı klemens, ortak DI_COM). INA219 i_max 3 A: şönt 120 mΩ → 82 mΩ. "
                       "Dikkat: 3 A'de şönt 0.74 W harcıyor; 2512 kılıf (1 W) için %50 payı aşıyor — 2 W'lık "
                       "şönt (ör. 2512 2 W ya da 2725) önerilir.")],
                   stop="end_turn"),
            ]
            self.k, self.i = 1, 0
        out = self.sessions[self.k][self.i]
        self.i += 1
        return out


def cached_runner(cache: Path, delay: float):
    def run(design, out, opts):
        time.sleep(delay)
        for p in cache.rglob("*"):
            if p.is_file() and "route_work" not in p.parts:
                d = out / p.relative_to(cache)
                d.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy(p, d)
        rep = cache / "report.json"
        import json
        if not rep.exists():
            return {"status": "ok"}
        r = json.loads(rep.read_text())
        if "metrics" not in r:                      # a full `hardforge pcb --json` report: same digest as a job
            from hardforge.agent.place_tools import _compact
            c = _compact(r)
            for k in ("routing", "fab", "cad", "emc"):
                if r.get(k) and k not in c:
                    c[k] = r[k]
            r = c
        return r
    return run


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", required=True)
    ap.add_argument("--port", type=int, default=8780)
    ap.add_argument("--rehearsal", action="store_true")
    ap.add_argument("--board-cache", help="finished `hardforge pcb --route` output dir (+ report.json)")
    ap.add_argument("--board-delay", type=float, default=8.0)
    a = ap.parse_args()
    import uvicorn
    from hardforge.service.app import create_app
    app = create_app(Path(a.root), auth=False,
                     architect_client=Rehearsal() if a.rehearsal else None,
                     runner=cached_runner(Path(a.board_cache), a.board_delay) if a.board_cache else None)
    uvicorn.run(app, host="127.0.0.1", port=a.port, log_level="warning")


if __name__ == "__main__":
    main()
