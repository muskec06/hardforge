# HardForge

> **Proprietary — not open source.** © 2026 muskec06, all rights reserved. The code may be visible here, but no license
> to use, copy, modify, distribute or train models on it is granted. See [LICENSE](LICENSE).
> *Bu depo açık kaynak değildir; yazılı izin olmadan kullanılamaz, kopyalanamaz, dağıtılamaz.*

An AI system that turns a natural-language requirement into a **KiCad schematic**, a **placed and routed PCB** and
**manufacturing files**. Principle: the AI produces intent (blocks, connections, constraints); deterministic engines
produce the geometry; validators check every step.

- Roadmap and product decisions: [docs/ROADMAP.md](docs/ROADMAP.md)
- Current state and session handoff: [STATE.md](STATE.md), [HANDOFF.md](HANDOFF.md)
- AI protocol: [docs/LLM_PROTOCOL.md](docs/LLM_PROTOCOL.md) · Web service: [docs/SERVICE.md](docs/SERVICE.md) ·
  Studio: [docs/STUDIO.md](docs/STUDIO.md) · Docker: [docker/README.md](docker/README.md) ·
  Promo videos: [docs/media/promo/README.md](docs/media/promo/README.md)

## What it does

| Stage | Output |
|---|---|
| Design (block + connection YAML, or a plain-language request to the AI Architect) | compiled circuit: parts, values, nets, pin assignments, currents |
| Schematic | KiCad `.kicad_sch` (KiCad 9 format, opens in 9 and 10) (one sheet area per block), ERC |
| Placement | rule-based annealing, review (decoupling, hot loops, antenna, edge connectors, thermal, height) |
| Routing | Freerouting + repair rounds + GND pour + current-based track width + high-voltage clearance |
| Quality | DRC, schematic parity, differential pairs, EMC rules (return path, ESD, edge stitching, crystal, HV) |
| Manufacturing | Gerbers + drill (zip), JLCPCB BOM/CPL (rotation-corrected), CAD package (KiCad project, STEP/GLB, PDF, ODB++, IPC-2581) |
| Service | `hardforge serve`: Studio web app, job API, accounts/quotas; Docker image |

Library: 65 verified circuit blocks (MCUs from 9 families, power, interfaces, sensors, RTD, Ethernet) over a part
catalog checked pin by pin against the official KiCad 10 libraries.

## Quick start

```bash
pip install -e .[dev]
hardforge info   examples/thermostat
hardforge check  examples/thermostat     # design-rule findings (exit code 1 on errors)
hardforge pinmap examples/thermostat     # writes firmware/include/board_pins.h
hardforge blocks                         # verified circuit blocks
hardforge compile examples/thermostat/design/thermostat.design.yaml   # design → KiCad netlist
hardforge schematic examples/bm1_esp32s3_can/design/bm1.design.yaml   # → .kicad_sch + ERC + read-back + SVG
hardforge libcheck                       # catalog ↔ official KiCad 10 symbols/footprints
hardforge libpins Interface_USB:CP2104   # catalog pin rows from an official symbol
hardforge block-check hardforge/library/blocks/eth_w5500.yaml   # schema, compile, decoupling, placement rules, ERC
hardforge pcb examples/bm1_esp32s3_can/design/bm1.design.yaml   # schematic + board (placement engine) + DRC + parity
hardforge pcb examples/bm1_esp32s3_can/design/bm1.design.yaml --route   # + routing, EMC, fab and CAD package
hardforge cad  <board>.routed.kicad_pcb  # CAD package (KiCad, STEP/GLB, PDF, ODB++, IPC-2581)
hardforge bench -o out/bench             # regression bench: reference boards × 2 runs vs. the baseline
hardforge serve --root service_data      # Studio web service (http://127.0.0.1:8080)
hardforge architect "request" -o x.design.yaml   # AI Architect (needs OPENROUTER_API_KEY or ANTHROPIC_API_KEY)
hardforge calc trace.width current=2 temp_rise=10   # calculators (buck.*, led.*, trace.width)
python3 tools/sch_benchmark.py           # test the schematic writer on KiCad demo projects (needs kicad-demos)
pytest -m "not slow"                     # fast tests (~3 min); -m slow for the routing tests
```

The easiest full setup (KiCad 10, full Java 21 JRE, xvfb, Freerouting) is the Docker image (docker/README.md).
KiCad 10 on Ubuntu: `kicad`, `kicad-symbols`, `kicad-footprints`, optionally `kicad-packages3d` (and `kicad-demos`
for the benchmark), from PPA `ppa:kicad/kicad-10.0-releases`. Headless, copy the library tables once:
`cp /usr/share/kicad/template/{sym,fp}-lib-table ~/.config/kicad/10.0/`. Freerouting: `hardforge route-install`.

To check your own board, export its netlist from KiCad:

```bash
kicad-cli sch export netlist --format kicadxml -o hardware/board.net board.kicad_sch
```

## Use it from Claude Code / Claude Desktop (MCP)

```bash
claude mcp add hardforge -- hardforge mcp
```

Then ask in plain words ("a 24 V CAN node with an STM32 and an eFuse"). The server gives your model the
Architect's tools (block library, design check with datasheet calculations, submit) and the placement tools;
the design is written as `<name>.design.yaml`, and `hardforge pcb <file> --route` builds the board.

## Review an existing KiCad schematic

```bash
hardforge check path/to/project.kicad_sch      # or the .kicad_pro, the project folder, a .net netlist
```

Any KiCad 8+ schematic, not only HardForge's: the netlist is exported with kicad-cli and the design checks run
on it (MCU power and decoupling, peripheral on a capable pin, I2C pull-ups, TVS clamp vs. ratings downstream,
CAN pins without a controller, charger load sharing, floating nets). Over MCP the same review is the
`hf_review_schematic` tool, so "review my schematic" works from Claude Code.

## Layout

| Path | Contents | Status |
|---|---|---|
| `hardforge/core` | Board model, project file, audit log, safe YAML | A ✅ |
| `hardforge/eda` | KiCad netlist read/write, MCU/part database, checks, pin map | A ✅ |
| `hardforge/circuit` | Circuit IR, block library loader, compiler | B1 ✅ |
| `hardforge/calc` | Calculators: buck, LED resistor, track width; `calc:` entries in blocks | M1.4 ✅ |
| `hardforge/library` | Part catalog (`parts.yaml`) + verified blocks (`blocks/*.yaml`) + fab profiles | B1 ✅ |
| `hardforge/place` | Placement spec, engine (annealing), review, flow (`flow.run`) | M2 ✅ |
| `hardforge/route` | Freerouting driver, pcbnew operations, quality, EMC | M3 ✅ |
| `hardforge/fab` | Gerber/BOM/CPL + acceptance checks, JLC rotation table, CAD package | M3 ✅ |
| `hardforge/agent` | AI Architect (Claude API), Block Smith, placement tools/MCP, evaluation set | M1.5 🟡 |
| `hardforge/service` | Studio web service: job API, accounts, pages | Phase B 🟡 |
| `hardforge/sim` | SPICE decks (draft) | D |
| `vhal/`, `hardforge/emu`, `hardforge/firmware` | Firmware/emulation draft | F (deferred) |

## Block-based design (B1)

```yaml
blocks:
  mcu:  {block: stm32f103c8_min, ports: {VDD: +3V3, GND: GND}}
  temp: {block: tmp102_i2c, params: {addr_strap: GND}, ports: {VCC: +3V3, GND: GND}}
connections:
  I2C1_SCL: [mcu.@I2C1_SCL, temp.SCL]    # @FUNCTION → a free pin that supports it is chosen automatically
```

The compiler reports errors as a path plus an explanation (`blocks.ldo.params.vout: '2.5' not in ['3.3', '5.0']`);
this shape lets the AI Architect (B4) correct its own mistakes.

Blocks call calculators with `calc:`; `auto` parameters are filled in by the calculation and its warnings become
compile warnings. E.g. `buck: {block: buck_lmr36510, params: {vout: 5}}` → RFBB 24.9k (E96).

## Design checks (1.2)

`NET_SINGLE_NODE`, `MCU_POWER_UNCONNECTED`, `DECOUPLING_LOW`, `I2C_NO_PULLUP`, `NO_FLYBACK_DIODE`,
`PIN_MUX` (net incompatible with the pin's alternate functions), `I2C_ADDR_CONFLICT` (computed from the address strap
pins), `I2C_DEVICE_ORPHAN`, `SUPPLY_OUT_OF_RANGE`.

New MCU: `hardforge/eda/mcu_db.py` · New part: `hardforge/library/parts.yaml` (rows from `hardforge libpins`) · Bus/emulation model of a part: `hardforge/eda/parts.py`
