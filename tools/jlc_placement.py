"""Build hardforge/library/jlc_placement.csv: how JLCPCB's own drawing of each part in library/lcsc.csv sits on
our KiCad footprint (rotation, and the place of its origin). JLCPCB places a part by its EasyEDA package, whose zero
angle and origin differ from KiCad's: a header's KiCad anchor is pin 1, JLCPCB's is the middle of the body.

  python tools/jlc_placement.py <cache dir>        (network: easyeda.com; needs the KiCad footprint libraries)

Only rows whose pads fit are written; the rest stay "unverified" in the CPL and are printed here."""
import csv
import json
import math
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
MM = 0.254                       # EasyEDA unit: 10 mil
TOL = 0.75                       # mm, worst pad-centre distance (land patterns differ a little between libraries)


def fetch(code: str, cache: Path) -> dict | None:
    f = cache / f"{code}.json"
    if not f.exists() or f.stat().st_size < 200:
        subprocess.run(["curl", "-s", "-m", "40", "--retry", "3", "-o", str(f),
                        f"https://easyeda.com/api/products/{code}/components?version=6.4.19.5"])
    try:
        return json.loads(f.read_text())["result"]
    except (OSError, ValueError, KeyError, TypeError):
        return None


def easyeda(res: dict) -> tuple[list, dict]:
    """[(pad, x, y)] relative to the package origin, y down; {pad: pin name}."""
    d = res["packageDetail"]["dataStr"]
    ox, oy = float(d["head"]["x"]), float(d["head"]["y"])
    pads = [(a[8], (float(a[2]) - ox) * MM, (float(a[3]) - oy) * MM)
            for a in (s.split("~") for s in d["shape"] if s.startswith("PAD~"))]
    names = {}
    for s in res["dataStr"]["shape"]:
        seg = s.split("^^")
        if s.startswith("P~") and len(seg) > 3:
            name = seg[3].split("~")[4]
            names[seg[0].split("~")[3]] = "K" if name == "C" else name            # a diode's cathode
    return pads, names


def fit(ee: list, ki: list, ee_names: dict, ki_names: dict) -> tuple | None:
    """(rotation ccw, dx, dy, worst distance, how) of the EasyEDA drawing on the KiCad pads, or None."""
    def centre(p):
        return ((min(q[1] for q in p) + max(q[1] for q in p)) / 2, (min(q[2] for q in p) + max(q[2] for q in p)) / 2)

    kc, found = centre(ki), []
    polar = len({n for n, *_ in ki}) == 2 and {ki_names.get(n) for n in ("1", "2")} == {"A", "K"}
    for cw in (0, 90, 180, 270):
        c, s = round(math.cos(math.radians(cw))), round(math.sin(math.radians(cw)))
        rot = [(n, x * c - y * s, x * s + y * c) for n, x, y in ee]
        rc = centre(rot)
        dx, dy = kc[0] - rc[0], kc[1] - rc[1]
        worst, same = 0.0, 0
        for n, x, y in ki:
            m = min(rot, key=lambda q: math.hypot(q[1] + dx - x, q[2] + dy - y))
            worst = max(worst, math.hypot(m[1] + dx - x, m[2] + dy - y))
            same += (ee_names.get(m[0], "")[:1].upper() == ki_names.get(n)) if polar else m[0] == n
        if worst <= TOL:
            found.append(((360 - cw) % 360, round(dx, 3), round(dy, 3), round(worst, 2), same))
    if not found:
        return None
    best = max(found, key=lambda f: f[4])
    ties = [f for f in found if f[4] == best[4]]
    if len(ties) > 1 and len({n for n, *_ in ki}) > 2:
        return None                              # several ways round and the numbers do not decide
    how = "names" if polar else "numbers" if best[4] >= 0.6 * len(ki) else "shape"
    if how == "shape" and len(found) > 1:
        return None
    if polar and best[4] < 2:
        return None
    return (*ties[0][:4], how)


def main(cache: Path) -> int:
    from hardforge.circuit.library import default_library
    from hardforge.eda.kicad_lib import load_footprint
    cache.mkdir(parents=True, exist_ok=True)
    lib = default_library()
    fps, names = {}, {}
    for p in lib.parts.values():
        fps[p.footprint.split(":")[-1]] = p.footprint
        names.setdefault(p.footprint.split(":")[-1], {a.number: a.name for a in p.pins})
    rows = [r for r in csv.DictReader((ROOT / "hardforge/library/lcsc.csv").open()) if r["LCSC Part #"]]
    with ThreadPoolExecutor(4) as ex:
        data = list(ex.map(lambda r: fetch(r["LCSC Part #"], cache), rows))
    out, bad = {}, []
    for r, res in zip(rows, data):
        code, fp = r["LCSC Part #"], r["Footprint"]
        if fp not in fps or not res:
            bad.append((code, r["Comment"], fp, "no drawing" if fp in fps else "footprint not in the catalog"))
            continue
        ee, en = easyeda(res)
        ki = [(p.number, p.at[0], p.at[1]) for p in load_footprint(fps[fp]).pads
              if p.number and not (p.kind == "thru_hole" and max(p.size[:2]) < 0.9)]          # thermal vias are not in their drawing
        f = fit(ee, ki, en, names[fp])
        if f:
            out[(code, fp)] = f
        else:
            bad.append((code, r["Comment"], fp, "pads do not fit"))
    with (ROOT / "hardforge/library/jlc_placement.csv").open("w", newline="") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(["LCSC Part #", "Footprint", "Rotation", "dX", "dY", "Fit mm", "Matched by"])
        for (code, fp), f in sorted(out.items(), key=lambda x: (x[0][1], x[0][0])):
            w.writerow([code, fp, *f])
    print(len(out), "written;", len(bad), "not verified:")
    for b in bad:
        print("  ", *b)
    return 0


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1])))
