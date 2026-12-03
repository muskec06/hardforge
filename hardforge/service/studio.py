"""AI schematic studio core (docs/STUDIO.md): versioned designs, the block graph, graph edits and the
fast schematic preview.

A design's YAML is the single source of truth. Every change — a pasted YAML, a graph edit, the AI
architect — makes a new immutable version, and only if it compiles: a change that does not compile is
refused with the compiler's errors and nothing is stored. The block graph shown in the UI is derived
from the YAML (blocks = nodes, nets = edges) and never stored.

The preview (compile → .kicad_sch → SVG) is cached by the YAML's hash and runs in the server process,
whose KiCad library cache is warmed at start (cold first schematic 4 s, warm 0.1 s; SVG 0.35 s).
"""
from __future__ import annotations

import copy
import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import threading
import time
from pathlib import Path
from typing import Any, Optional

import yaml

from hardforge.core import yamlio

SCHEMA = """
CREATE TABLE IF NOT EXISTS designs (
  id TEXT PRIMARY KEY, user_id INTEGER NOT NULL, name TEXT NOT NULL, created REAL NOT NULL);
CREATE TABLE IF NOT EXISTS versions (
  design_id TEXT NOT NULL REFERENCES designs(id), n INTEGER NOT NULL, yaml TEXT NOT NULL,
  source TEXT NOT NULL, note TEXT NOT NULL DEFAULT '', created REAL NOT NULL, summary TEXT NOT NULL,
  PRIMARY KEY (design_id, n));
CREATE TABLE IF NOT EXISTS boards (
  design_id TEXT NOT NULL REFERENCES designs(id), n INTEGER NOT NULL, job_id TEXT NOT NULL PRIMARY KEY,
  created REAL NOT NULL);
CREATE TABLE IF NOT EXISTS shares (
  token TEXT PRIMARY KEY, design_id TEXT NOT NULL REFERENCES designs(id), n INTEGER NOT NULL, created REAL NOT NULL);
"""


class EditError(Exception):
    def __init__(self, message: str, errors: Optional[list] = None, status: int = 400):
        super().__init__(message)
        self.errors, self.status = errors or [], status


# ---------------------------------------------------------------- compile / summary / graph
def compile_text(text: str):
    """(compiled or None, summary). The same gate as the AI architect's submit."""
    from hardforge.agent.architect import _compile
    cd, rep = _compile(text)
    return (cd if rep["ok"] else None), rep


def summary(cd) -> dict:
    """What the review panel shows: size, compiler warnings, calculator results, pin assignments, currents."""
    calcs = []
    for inst, runs in cd.calcs.items():
        for r in runs:
            if r.get("result"):
                calcs.append({"block": inst, "fn": r["fn"], "result": r["result"], "warnings": r.get("warnings", []),
                              "doc": r.get("doc", "")})
    return {"parts": len(cd.parts), "nets": len(cd.board.nets),
            "warnings": [{"path": i.path, "message": i.message} for i in cd.issues if i.severity == "warning"],
            "calcs": calcs, "pin_assignments": cd.pin_assignments,
            "currents": {n.lstrip("/"): round(a, 3) for n, a in cd.net_currents.items()}}


def graph(text: str, cd=None) -> dict:
    """Block graph: nodes = block instances (type, params with defaults, ports), edges = nets with their
    endpoints ("inst.PORT"). Nets named in a block's `ports:` map and in `connections` are merged."""
    from hardforge.circuit.library import default_library
    lib = default_library()
    data = yamlio.loads(text) or {}
    nodes, nets = [], {}
    for inst, b in (data.get("blocks") or {}).items():
        try:
            bd = lib.block(b["block"])
            params = {k: p.default for k, p in bd.params.items()}
            ports = list(bd.ports)
            title = bd.title
        except Exception:
            params, ports, title = {}, [], b.get("block", "")
        params.update(b.get("params") or {})
        nodes.append({"id": inst, "block": b.get("block"), "title": title, "params": params, "ports": ports,
                      "parts": cd.refs_of(inst) if cd is not None else []})
        for port, net in (b.get("ports") or {}).items():
            nets.setdefault(str(net), []).append(f"{inst}.{port}")
    for net, eps in (data.get("connections") or {}).items():
        nets.setdefault(str(net), []).extend(eps)
    edges = [{"net": n, "endpoints": sorted(set(eps))} for n, eps in sorted(nets.items())]
    return {"nodes": nodes, "edges": edges}


def diff(text_a: str, text_b: str) -> dict:
    """What changed between two versions, in design terms: blocks, parameters (defaults filled in), net
    endpoints and the resulting parts list (value changes, added/removed refs)."""
    ga, gb = graph(text_a), graph(text_b)
    na, nb = {n["id"]: n for n in ga["nodes"]}, {n["id"]: n for n in gb["nodes"]}
    out = {"blocks_added": [{"id": i, "block": nb[i]["block"]} for i in nb if i not in na],
           "blocks_removed": [{"id": i, "block": na[i]["block"]} for i in na if i not in nb],
           "params": [], "nets": [], "parts": {"added": [], "removed": [], "changed": []}, "board": []}
    ba, bb = ((yamlio.loads(t) or {}).get("board") or {} for t in (text_a, text_b))
    for k in sorted(ba.keys() | bb.keys()):
        if ba.get(k) != bb.get(k):
            out["board"].append({"key": k, "from": ba.get(k), "to": bb.get(k)})
    for i in na.keys() & nb.keys():
        pa, pb = na[i]["params"], nb[i]["params"]
        for k in sorted(pa.keys() | pb.keys()):
            if str(pa.get(k)) != str(pb.get(k)):
                out["params"].append({"id": i, "key": k, "from": pa.get(k), "to": pb.get(k)})
    ea = {e["net"]: set(e["endpoints"]) for e in ga["edges"]}
    eb = {e["net"]: set(e["endpoints"]) for e in gb["edges"]}
    for net in sorted(ea.keys() | eb.keys()):
        add, rem = sorted(eb.get(net, set()) - ea.get(net, set())), sorted(ea.get(net, set()) - eb.get(net, set()))
        if add or rem:
            out["nets"].append({"net": net, "added": add, "removed": rem,
                                "status": "new" if net not in ea else "gone" if net not in eb else "changed"})
    ca, cb = compile_text(text_a)[0], compile_text(text_b)[0]
    if ca is not None and cb is not None:
        key = lambda cd: {(p.instance, p.key): p for p in cd.parts.values()}
        pa, pb = key(ca), key(cb)
        for k in sorted(pb.keys() - pa.keys()):
            out["parts"]["added"].append({"ref": pb[k].ref, "block": k[0], "value": pb[k].value})
        for k in sorted(pa.keys() - pb.keys()):
            out["parts"]["removed"].append({"ref": pa[k].ref, "block": k[0], "value": pa[k].value})
        for k in sorted(pa.keys() & pb.keys()):
            if (pa[k].value, pa[k].footprint) != (pb[k].value, pb[k].footprint):
                out["parts"]["changed"].append({"ref": pb[k].ref, "block": k[0], "from": pa[k].value, "to": pb[k].value})
    out["empty"] = not (out["blocks_added"] or out["blocks_removed"] or out["params"] or out["nets"]
                        or out["board"] or any(out["parts"].values()))
    return out


# ---------------------------------------------------------------- graph edits
def apply_ops(text: str, ops: list[dict]) -> str:
    """Structured edits on the design YAML. Raises EditError for a malformed op; compiling the result
    is the caller's job (so a batch is checked once, as a whole)."""
    data = yamlio.loads(text) or {}
    d = copy.deepcopy(data)
    blocks = d.setdefault("blocks", {})
    conns = d.setdefault("connections", {})
    for i, op in enumerate(ops):
        kind = op.get("op")
        where = f"ops[{i}] {kind}"
        if kind == "add_block":
            bid = str(op.get("id", ""))
            if not bid.isidentifier() or bid in blocks:
                raise EditError(f"{where}: id must be a new identifier", status=400)
            blocks[bid] = {"block": op["block"], **({"params": op["params"]} if op.get("params") else {})}
        elif kind == "remove_block":
            bid = op.get("id")
            if bid not in blocks:
                raise EditError(f"{where}: no block {bid}")
            del blocks[bid]
            for net in list(conns):
                conns[net] = [e for e in conns[net] if not e.startswith(f"{bid}.")]
                if len(conns[net]) < 2:
                    del conns[net]
        elif kind == "set_param":
            bid = op.get("id")
            if bid not in blocks:
                raise EditError(f"{where}: no block {bid}")
            blocks[bid].setdefault("params", {})[str(op["key"])] = op["value"]
        elif kind == "set_port":
            bid = op.get("id")
            if bid not in blocks:
                raise EditError(f"{where}: no block {bid}")
            if op.get("net"):
                blocks[bid].setdefault("ports", {})[str(op["port"])] = str(op["net"])
            else:
                (blocks[bid].get("ports") or {}).pop(str(op["port"]), None)
        elif kind == "connect":
            net, ep = str(op.get("net", "")), str(op.get("endpoint", ""))
            if not net or "." not in ep:
                raise EditError(f"{where}: needs net and endpoint 'instance.PORT'")
            lst = conns.setdefault(net, [])
            if ep not in lst:
                lst.append(ep)
        elif kind == "disconnect":
            net, ep = str(op.get("net", "")), str(op.get("endpoint", ""))
            if ep not in conns.get(net, []):
                raise EditError(f"{where}: {ep} is not on {net}")
            conns[net].remove(ep)
            if not conns[net]:
                del conns[net]
        elif kind == "wire":
            # move one port (or exposed MCU pin) to a net, or detach it with net "": drop it from every
            # connection and from the block's ports map, then list it under connections[net]
            bid, port, net = op.get("id"), str(op.get("port", "")), str(op.get("net") or "").strip()
            if bid not in blocks or not port:
                raise EditError(f"{where}: needs an existing block id and a port")
            ep = f"{bid}.{port}"
            for n in list(conns):
                if ep in conns[n]:
                    conns[n] = [e for e in conns[n] if e != ep]
                    if not conns[n]:
                        del conns[n]
            ports = blocks[bid].get("ports") or {}
            ports.pop(port, None)
            if not ports:
                blocks[bid].pop("ports", None)
            if net:
                conns.setdefault(net, []).append(ep)
        elif kind == "set_board":           # board intent: layers 2|4, fab profile, size [w, h] (null clears it)
            board = d.setdefault("board", {})
            for k, v in op.items():
                if k == "op":
                    continue
                if k == "layers":
                    if v not in (2, 4):
                        raise EditError(f"{where}: layers must be 2 or 4", status=400)
                    board["layers"] = v
                    fab = str(board.get("fab", ""))
                    if fab.endswith(("_2layer", "_4layer")):     # same fab, other layer count
                        board["fab"] = f"{fab[:-len('_2layer')]}_{v}layer"
                elif k == "fab":
                    from hardforge.eda.kicad_pcb import FAB_DIR
                    names = sorted(p.stem for p in FAB_DIR.glob("*.yaml"))
                    if v not in names:
                        raise EditError(f"{where}: fab must be one of {', '.join(names)}", status=400)
                    board["fab"] = v
                    if v.endswith(("_2layer", "_4layer")):
                        board["layers"] = int(v[-6])
                elif k == "size":
                    if v is None:
                        board.pop("size", None)
                    elif not (isinstance(v, list) and len(v) == 2 and all(isinstance(x, (int, float)) and 10 <= x <= 300
                                                                         for x in v)):
                        raise EditError(f"{where}: size is [w, h] mm (10–300)", status=400)
                    else:
                        board["size"] = v
                else:
                    raise EditError(f"{where}: unknown board key {k}", status=400)
            if not board:
                d.pop("board")
        elif kind == "rename_net":
            old, new = str(op.get("from", "")), str(op.get("to", ""))
            if not new or old == new:
                raise EditError(f"{where}: needs a new name")
            if old in conns:
                conns[new] = conns.pop(old) + [e for e in conns.get(new, []) if e not in conns.get(old, [])]
            for b in blocks.values():
                for p, n in (b.get("ports") or {}).items():
                    if n == old:
                        b["ports"][p] = new
        else:
            raise EditError(f"{where}: unknown op")
    if not d["connections"]:
        d.pop("connections")
    return yaml.safe_dump(d, sort_keys=False, allow_unicode=True)


# ---------------------------------------------------------------- store
class Studio:
    def __init__(self, root: Path):
        self.root = Path(root)
        self.cache = self.root / "preview_cache"
        self.cache.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(self.root / "studio.sqlite"), check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.lock = threading.Lock()
        self.render_lock = threading.Lock()      # one kicad-cli export per design hash at a time
        with self.lock:
            self.db.executescript(SCHEMA)

    def create(self, user_id: int, name: str, text: Optional[str] = None) -> dict:
        import uuid
        did = uuid.uuid4().hex[:16]
        with self.lock, self.db:
            self.db.execute("INSERT INTO designs VALUES (?,?,?,?)", (did, user_id, name[:80] or "design", time.time()))
        v = self.add_version(did, text, "user_edit", "first version") if text else None
        return {"id": did, "name": name, "version": v["n"] if v else 0}

    def owner(self, did: str) -> Optional[int]:
        r = self.db.execute("SELECT user_id FROM designs WHERE id = ?", (did,)).fetchone()
        return r[0] if r else None

    def delete(self, did: str) -> list[str]:
        """Remove a design with its versions and board records; returns the board job ids."""
        jobs = [r[0] for r in self.db.execute("SELECT job_id FROM boards WHERE design_id = ?", (did,))]
        with self.lock, self.db:
            self.db.execute("DELETE FROM boards WHERE design_id = ?", (did,))
            self.db.execute("DELETE FROM shares WHERE design_id = ?", (did,))
            self.db.execute("DELETE FROM versions WHERE design_id = ?", (did,))
            self.db.execute("DELETE FROM designs WHERE id = ?", (did,))
        return jobs

    def designs(self, user_id: int) -> list[dict]:
        rows = self.db.execute(
            "SELECT d.id, d.name, d.created, MAX(v.n) AS versions FROM designs d LEFT JOIN versions v "
            "ON v.design_id = d.id WHERE d.user_id = ? GROUP BY d.id ORDER BY d.created DESC", (user_id,)).fetchall()
        return [dict(r) for r in rows]

    def add_version(self, did: str, text: str, source: str, note: str = "") -> dict:
        cd, rep = compile_text(text)
        if cd is None:
            raise EditError("the design does not compile", rep.get("errors"))
        summ = summary(cd)
        with self.lock, self.db:
            n = (self.db.execute("SELECT MAX(n) FROM versions WHERE design_id = ?", (did,)).fetchone()[0] or 0) + 1
            self.db.execute("INSERT INTO versions VALUES (?,?,?,?,?,?,?)",
                            (did, n, text, source, note[:300], time.time(), json.dumps(summ, ensure_ascii=False)))
        return {"n": n, "source": source, "note": note, "summary": summ}

    def versions(self, did: str) -> list[dict]:
        rows = self.db.execute("SELECT n, source, note, created FROM versions WHERE design_id = ? ORDER BY n",
                               (did,)).fetchall()
        return [dict(r) for r in rows]

    def version(self, did: str, n: Optional[int] = None) -> Optional[dict]:
        q = "SELECT * FROM versions WHERE design_id = ? " + ("AND n = ?" if n else "ORDER BY n DESC LIMIT 1")
        r = self.db.execute(q, (did, n) if n else (did,)).fetchone()
        if r is None:
            return None
        return {"n": r["n"], "yaml": r["yaml"], "source": r["source"], "note": r["note"], "created": r["created"],
                "summary": json.loads(r["summary"])}

    # ---- read-only share links (anyone with the token sees one version: schematic, calculations, YAML)
    def share(self, did: str, n: int) -> str:
        import secrets
        r = self.db.execute("SELECT token FROM shares WHERE design_id = ? AND n = ?", (did, n)).fetchone()
        if r:
            return r[0]
        token = secrets.token_urlsafe(16)
        with self.lock, self.db:
            self.db.execute("INSERT INTO shares VALUES (?,?,?,?)", (token, did, n, time.time()))
        return token

    def unshare(self, did: str, n: int) -> int:
        with self.lock, self.db:
            return self.db.execute("DELETE FROM shares WHERE design_id = ? AND n = ?", (did, n)).rowcount

    def shared(self, token: str) -> Optional[tuple[str, int, str]]:
        """(design id, version, design name) of a share token."""
        r = self.db.execute("SELECT s.design_id, s.n, d.name FROM shares s JOIN designs d ON d.id = s.design_id "
                            "WHERE s.token = ?", (token,)).fetchone()
        return (r[0], r[1], r[2]) if r else None

    # ---- fast lane
    def add_board(self, did: str, n: int, job_id: str) -> None:
        with self.lock:
            self.db.execute("INSERT INTO boards (design_id, n, job_id, created) VALUES (?, ?, ?, ?)",
                            (did, n, job_id, time.time()))
            self.db.commit()

    def boards(self, did: str) -> list[dict]:
        rows = self.db.execute("SELECT n, job_id, created FROM boards WHERE design_id = ? ORDER BY created DESC",
                               (did,)).fetchall()
        return [{"n": r[0], "job": r[1], "created": r[2]} for r in rows]

    def preview(self, text: str) -> Path:
        """Schematic SVG for this YAML (cached by content)."""
        h = hashlib.sha256(text.encode()).hexdigest()[:24]
        d = self.cache / h
        svg = d / "schematic.svg"
        if svg.exists():
            os.utime(d)                                  # LRU: a hit makes the entry recent
            return svg
        with self.render_lock:
            if svg.exists():
                return svg
            from hardforge.eda.kicad_sch import write_schematic
            cd, rep = compile_text(text)
            if cd is None:
                raise EditError("the design does not compile", rep.get("errors"))
            d.mkdir(parents=True, exist_ok=True)
            name = (yamlio.loads(text) or {}).get("name", "design")
            sch = d / f"{name}.kicad_sch"
            write_schematic(cd, sch)
            r = subprocess.run(["kicad-cli", "sch", "export", "svg", "--exclude-drawing-sheet", "-o", str(d), str(sch)],
                               capture_output=True, text=True, timeout=120)
            out = next(iter(sorted(d.glob("*.svg"))), None)
            if r.returncode != 0 or out is None:
                raise EditError(f"schematic could not be drawn: {(r.stderr or r.stdout)[-300:]}", status=500)
            out.rename(svg)
            self._prune()
        return svg

    CACHE_MAX = 400          # preview entries (~0.5–2 MB each: schematic, SVG, ERC); oldest-used go first

    def _prune(self) -> int:
        entries = sorted((p for p in self.cache.iterdir() if p.is_dir()), key=lambda p: p.stat().st_mtime)
        drop = entries[:max(0, len(entries) - self.CACHE_MAX)]
        for p in drop:
            shutil.rmtree(p, ignore_errors=True)
        return len(drop)

    def export(self, text: str, kind: str) -> Path:
        """Download for the schematic stage: kicad (zip: .kicad_sch + .kicad_pro), pdf, bom (CSV)."""
        import zipfile
        svg = self.preview(text)
        d = svg.parent
        sch = next(d.glob("*.kicad_sch"))
        name = sch.stem
        if kind == "kicad":
            out = d / f"{name}-kicad.zip"
            if not out.exists():
                pro = sch.with_suffix(".kicad_pro")
                if not pro.exists():
                    pro.write_text(json.dumps({"meta": {"filename": pro.name, "version": 3}}))
                with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
                    for f in (sch, pro):
                        z.write(f, f"{name}/{f.name}")
            return out
        if kind == "pdf":
            out = d / f"{name}.pdf"
            cmd = ["sch", "export", "pdf", "-o", str(out), str(sch)]
        elif kind == "bom":
            out = d / f"{name}-bom.csv"
            cmd = ["sch", "export", "bom", "-o", str(out), "--fields", "Reference,Value,Footprint,MPN,${QUANTITY}",
                   "--labels", "Refs,Value,Footprint,MPN,Qty", "--group-by", "Value,Footprint,MPN", str(sch)]
        else:
            raise EditError(f"unknown export {kind}", status=404)
        if not out.exists():
            r = subprocess.run(["kicad-cli", *cmd], capture_output=True, text=True, timeout=120)
            if r.returncode != 0 or not out.exists():
                raise EditError(f"export failed: {(r.stderr or r.stdout)[-300:]}", status=500)
        return out

    def review(self, text: str) -> dict:
        """ERC on the cached schematic (back lane: ~1 s)."""
        svg = self.preview(text)
        d = svg.parent
        erc = d / "erc.json"
        if not erc.exists():
            sch = next(d.glob("*.kicad_sch"))
            subprocess.run(["kicad-cli", "sch", "erc", "--format", "json", "--severity-all", "-o", str(erc), str(sch)],
                           capture_output=True, text=True, timeout=120)
        data = json.loads(erc.read_text()) if erc.exists() else {}
        viol = [v for s in data.get("sheets", []) for v in s.get("violations", [])]
        return {"erc": {"errors": sum(v.get("severity") == "error" for v in viol),
                        "warnings": sum(v.get("severity") == "warning" for v in viol),
                        "items": [{"type": v.get("type"), "severity": v.get("severity"),
                                   "description": v.get("description"),
                                   "where": [i.get("description", "") for i in v.get("items", [])
                                             if not i.get("description", "").startswith("Symbol #")]}
                                  for v in viol][:50]}}

    def warm(self) -> dict:
        """Parse every KiCad symbol library and footprint the catalog uses, once per process: a schematic
        with not-yet-loaded libraries takes ~4 s, with loaded ones ~0.1 s. Returns what was loaded."""
        from hardforge.circuit.library import default_library
        from hardforge.eda.kicad_lib import _load_sym_lib, load_footprint, symbol_dir
        t, libs, fps = time.time(), set(), 0
        root = symbol_dir()
        for p in default_library().parts.values():
            try:
                lib = p.symbol.split(":", 1)[0]
                if root is not None and lib not in libs:
                    _load_sym_lib(str(root / f"{lib}.kicad_sym"))
                    libs.add(lib)
                fps += load_footprint(p.footprint) is not None
            except Exception:
                continue
        return {"symbol_libraries": len(libs), "footprints": fps, "seconds": round(time.time() - t, 2)}
