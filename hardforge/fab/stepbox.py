"""Minimal STEP (AP214) writer for a rectangular body: a placeholder 3D model for a footprint whose model is
not in the KiCad library, so the board's STEP/GLB still shows the part's size and height.

Coordinates are the footprint's model frame: x right, y up (KiCad flips the footprint's y), z up from the
board surface. One closed shell of six planar faces; every face loop is ordered counter-clockwise seen from
outside, so the shell is a valid manifold solid for OpenCASCADE (KiCad's STEP importer).
"""
from __future__ import annotations

from pathlib import Path


def box_step(x0: float, y0: float, x1: float, y1: float, h: float, name: str = "body") -> str:
    """STEP text of the box [x0, x1] × [y0, y1] × [0, h] (mm)."""
    ents: list[str] = []

    def e(s: str) -> int:
        ents.append(s)
        return len(ents)

    def pt(x, y, z):
        return e(f"CARTESIAN_POINT('',({x:.4f},{y:.4f},{z:.4f}))")

    def dr(x, y, z):
        return e(f"DIRECTION('',({x:.1f},{y:.1f},{z:.1f}))")

    # corners: index = bx + 2*by + 4*bz
    P = [(x0, y0, 0), (x1, y0, 0), (x0, y1, 0), (x1, y1, 0), (x0, y0, h), (x1, y0, h), (x0, y1, h), (x1, y1, h)]
    V = [e(f"VERTEX_POINT('',#{pt(*p)})") for p in P]
    edges: dict[tuple[int, int], int] = {}

    def edge(a: int, b: int) -> tuple[int, bool]:
        """Edge between corners a, b (created once, a < b); returns (id, same direction as a→b)."""
        k = (min(a, b), max(a, b))
        if k not in edges:
            pa, pb = P[k[0]], P[k[1]]
            d = [pb[i] - pa[i] for i in range(3)]
            n = max(abs(c) for c in d) or 1.0
            line = e(f"LINE('',#{pt(*pa)},#{e(f'VECTOR({chr(39)}{chr(39)},#{dr(*(c / n for c in d))},{n:.4f})')})")
            edges[k] = e(f"EDGE_CURVE('',#{V[k[0]]},#{V[k[1]]},#{line},.T.)")
        return edges[k], a < b

    faces = []
    # (corner loop counter-clockwise seen from outside, outward normal)
    for loop, nrm in (([0, 2, 3, 1], (0, 0, -1)), ([4, 5, 7, 6], (0, 0, 1)),
                      ([0, 1, 5, 4], (0, -1, 0)), ([2, 6, 7, 3], (0, 1, 0)),
                      ([0, 4, 6, 2], (-1, 0, 0)), ([1, 3, 7, 5], (1, 0, 0))):
        oes = []
        for i in range(4):
            eid, fwd = edge(loop[i], loop[(i + 1) % 4])
            oes.append(e(f"ORIENTED_EDGE('',*,*,#{eid},{'.T.' if fwd else '.F.'})"))
        el = e("EDGE_LOOP('',(" + ",".join(f"#{o}" for o in oes) + "))")
        fb = e(f"FACE_OUTER_BOUND('',#{el},.T.)")
        ref = (1, 0, 0) if nrm[0] == 0 else (0, 1, 0)
        ax = e(f"AXIS2_PLACEMENT_3D('',#{pt(*P[loop[0]])},#{dr(*nrm)},#{dr(*ref)})")
        faces.append(e(f"ADVANCED_FACE('',(#{fb}),#{e(f'PLANE({chr(39)}{chr(39)},#{ax})')},.T.)"))
    shell = e("CLOSED_SHELL('',(" + ",".join(f"#{f}" for f in faces) + "))")
    solid = e(f"MANIFOLD_SOLID_BREP('{name}',#{shell})")

    o = pt(0, 0, 0)
    origin = e(f"AXIS2_PLACEMENT_3D('',#{o},#{dr(0, 0, 1)},#{dr(1, 0, 0)})")
    unc = e("UNCERTAINTY_MEASURE_WITH_UNIT(LENGTH_MEASURE(1.E-07),#{LEN},'distance_accuracy_value','')")
    ln = e("(LENGTH_UNIT()NAMED_UNIT(*)SI_UNIT(.MILLI.,.METRE.))")
    an = e("(NAMED_UNIT(*)PLANE_ANGLE_UNIT()SI_UNIT($,.RADIAN.))")
    sr = e("(NAMED_UNIT(*)SI_UNIT($,.STERADIAN.)SOLID_ANGLE_UNIT())")
    ents[unc - 1] = ents[unc - 1].replace("{LEN}", str(ln))
    ctx = e(f"(GEOMETRIC_REPRESENTATION_CONTEXT(3)GLOBAL_UNCERTAINTY_ASSIGNED_CONTEXT((#{unc}))"
            f"GLOBAL_UNIT_ASSIGNED_CONTEXT((#{ln},#{an},#{sr}))REPRESENTATION_CONTEXT('',''))")
    rep = e(f"ADVANCED_BREP_SHAPE_REPRESENTATION('{name}',(#{origin},#{solid}),#{ctx})")
    app = e("APPLICATION_CONTEXT('automotive_design')")
    e(f"APPLICATION_PROTOCOL_DEFINITION('international standard','automotive_design',2000,#{app})")
    pc = e(f"PRODUCT_CONTEXT('',#{app},'mechanical')")
    prod = e(f"PRODUCT('{name}','{name}','',(#{pc}))")
    pdf = e(f"PRODUCT_DEFINITION_FORMATION('','',#{prod})")
    pdc = e(f"PRODUCT_DEFINITION_CONTEXT('part definition',#{app},'design')")
    pd = e(f"PRODUCT_DEFINITION('design','',#{pdf},#{pdc})")
    pds = e(f"PRODUCT_DEFINITION_SHAPE('','',#{pd})")
    e(f"SHAPE_DEFINITION_REPRESENTATION(#{pds},#{rep})")
    e(f"PRODUCT_RELATED_PRODUCT_CATEGORY('part',$,(#{prod}))")

    head = ("ISO-10303-21;\nHEADER;\nFILE_DESCRIPTION(('HardForge placeholder body'),'2;1');\n"
            f"FILE_NAME('{name}.step','2026-01-01T00:00:00',(''),(''),'HardForge','HardForge','');\n"
            "FILE_SCHEMA(('AUTOMOTIVE_DESIGN { 1 0 10303 214 1 1 1 1 }'));\nENDSEC;\nDATA;\n")
    return head + "".join(f"#{i}={s};\n" for i, s in enumerate(ents, 1)) + "ENDSEC;\nEND-ISO-10303-21;\n"


def write_box(path: Path, x0: float, y0: float, x1: float, y1: float, h: float, name: str = "body") -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(box_step(x0, y0, x1, y1, h, name), encoding="ascii")
    return path
