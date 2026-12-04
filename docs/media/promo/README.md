# Promo videos — sources

Six 1080p/30 fps promo videos rendered from HTML scenes (a small deterministic timeline engine, three.js for
the 3D board), with an offline Piper voice-over and a generated music bed. Every image in them comes from the
running product: Studio screenshots, the schematic/board SVGs and the GLB produced by a Studio board job.

| Video | Script | Length |
|---|---|---|
| `v1_overview` — what HardForge is (investor overview) | `src/v1_overview.json` | ~90 s |
| `v2_studio` — live Studio walkthrough | `src/v2_studio.json` + `src/v2_shots.js` | ~95 s |
| `v3_engine` — under the hood (AI for intent, code for physics) | `src/v3_engine.json` | ~90 s |
| `v4_review` — review an existing KiCad schematic (web, CLI, MCP) | `src/v4_review.json` | ~92 s |
| `v5_library` — block library, gallery, read-only links, best-of-two routing | `src/v5_library.json` | ~80 s |
| `v6_factory` — Claude Code (MCP) → placed/routed board → JLCPCB + KiCad 10 | `src/v6_factory.json` | ~86 s |

v4–v6 share `src/kit.js` / `src/kit.css` (camera shots over screenshots, terminal panels).

### State of v1–v3 (Dec 2026)
Still accurate in substance, but dated: "48 blocks / 8 MCU families" (now 65 blocks, 94 parts, 9 families);
none of them shows the schematic review, the MCP tools for Claude Code, the public `/library` page, the
9-board gallery, read-only share links, best-of-two routing, the LCSC map or KiCad 10. v4–v6 cover these;
v1–v3 need only the numbers updated (`s_numbers` in v1, `s_lib` in v2) if they are rebuilt.

The rendered MP4s are not committed (size); rebuild them as below.

## Rebuild

Work folder layout (the tools expect it): `video/{src,assets,out}`, the tools in `video/`, Piper voices in
`tts/` next to `video/` (`en_US-ryan-high.onnx` + `.json` from rhasspy/piper-voices), `pip install piper-tts`,
`npm i three@0.160.0` in `video/`.

1. Assets (`video/assets/`) for v4–v6: `cap4a.js <dir> <file.kicad_sch>` (home page, review, library),
   `cap4b.js <dir> truck_can_node` (Studio board job + share link), `cap4c.js` / `cap4d.js` (library block,
   "start a board"), `cap4e.js <share-url> <dir>`; gallery boards with `raster.js` from each `*.routed.svg`
   (`g_<name>.png`), `truck_place.png` from `hf_place`'s placement SVG, `truck_can_node.glb` from the CAD folder.
   The review demo schematics are `tests/data/motor_tvs` (without its `tvs` block) and `tests/data/g031_can_bad`.
   Assets for v1–v3: `hardforge serve --no-auth --root <dir> --port 8765`, then `start.js` (opens the
   examples, starts board jobs), `cap1.js` / `cap2.js` (2× Studio screenshots once the gateway job is done);
   copy `gateway.glb`, `gateway-top.png` from the job's CAD folder, rasterize `gateway.routed.svg`,
   `gateway.placement.svg` and the schematic SVG with `raster.js`.
2. `python3 build_audio.py <name>` — voice-over per scene, `out/<name>/timing.js`, music + mix.
3. `python3 -m http.server 8800` in `video/`; `node preview.js <name> <t>…` for stills.
4. `node render.js <name> 30` then `./mux.sh <name>` → `out/<name>/<name>.mp4`.
