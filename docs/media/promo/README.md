# Promo videos — sources

Three 1080p/30 fps promo videos rendered from HTML scenes (a small deterministic timeline engine, three.js for
the 3D board), with an offline Piper voice-over and a generated music bed. Every image in them comes from the
running product: Studio screenshots, the schematic/board SVGs and the GLB produced by a Studio board job.

| Video | Script | Length |
|---|---|---|
| `v1_overview` — what HardForge is (investor overview) | `src/v1_overview.json` | ~90 s |
| `v2_studio` — live Studio walkthrough | `src/v2_studio.json` + `src/v2_shots.js` | ~95 s |
| `v3_engine` — under the hood (AI for intent, code for physics) | `src/v3_engine.json` | ~90 s |

The rendered MP4s are not committed (size); rebuild them as below.

## Rebuild

Work folder layout (the tools expect it): `video/{src,assets,out}`, the tools in `video/`, Piper voices in
`tts/` next to `video/` (`en_US-ryan-high.onnx` + `.json` from rhasspy/piper-voices), `pip install piper-tts`,
`npm i three@0.160.0` in `video/`.

1. Assets (`video/assets/`): `hardforge serve --no-auth --root <dir> --port 8765`, then `start.js` (opens the
   examples, starts board jobs), `cap1.js` / `cap2.js` (2× Studio screenshots once the gateway job is done);
   copy `gateway.glb`, `gateway-top.png` from the job's CAD folder, rasterize `gateway.routed.svg`,
   `gateway.placement.svg` and the schematic SVG with `raster.js`.
2. `python3 build_audio.py <name>` — voice-over per scene, `out/<name>/timing.js`, music + mix.
3. `python3 -m http.server 8800` in `video/`; `node preview.js <name> <t>…` for stills.
4. `node render.js <name> 30` then `./mux.sh <name>` → `out/<name>/<name>.mp4`.
