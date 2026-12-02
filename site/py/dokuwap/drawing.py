"""Load a DXF, find the drawing frame and axis, and extract candidate profile segments."""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Optional

import ezdxf
from ezdxf import recover
from ezdxf.math import Vec3

from .geom import TAU, Seg, make_arc, make_line, norm_angle

FRAME_LAYER = "KCAD_ZUWAKU"
ALWAYS_EXCLUDED_LAYERS = {"KCAD_ZUWAKU", "DEFPOINTS"}
CURVE_FLATTEN = 0.005  # mm chord deviation for splines/ellipses
# Centre-line elements whose chain ends land this close to outline ends are outline
# drawn in the wrong linetype (see bridging_centerlines).
CENTERLINE_JOIN_TOL = 0.01


@dataclass
class AxisCandidate:
    y: float
    x0: float
    x1: float
    length: float


@dataclass
class Drawing:
    dxf_path: str
    source_path: str
    doc: object
    frame: Optional[tuple[float, float, float, float]]
    segs: list[Seg]                 # plain entities inside the frame
    block_segs: list[Seg]           # geometry from block references inside the frame
    # outline mistakenly drawn in a centre-line linetype (see bridging_centerlines)
    centerline_segs: list[Seg] = field(default_factory=list)
    layers: dict[str, dict] = field(default_factory=dict)
    axis_candidates: list[AxisCandidate] = field(default_factory=list)
    insunits: int = 0
    covered_removed: int = 0        # redundant elements dropped (see drop_covered)

    @property
    def extents(self) -> tuple[float, float, float, float]:
        if self.frame:
            return self.frame
        pts = [p for s in self.segs for p in (s.p0, s.p1)]
        if not pts:
            return (0.0, 0.0, 1.0, 1.0)
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        return (min(xs), min(ys), max(xs), max(ys))

    @property
    def diag(self) -> float:
        x0, y0, x1, y1 = self.extents
        return math.hypot(x1 - x0, y1 - y0)


def read_doc(path: str):
    try:
        return ezdxf.readfile(path)
    except ezdxf.DXFStructureError:
        doc, _auditor = recover.readfile(path)
        return doc


def _layer_linetype(doc, layer_name: str) -> str:
    try:
        return doc.layers.get(layer_name).dxf.linetype or "CONTINUOUS"
    except Exception:
        return "CONTINUOUS"


def _layer_color(doc, layer_name: str) -> int:
    try:
        return abs(doc.layers.get(layer_name).dxf.color)
    except Exception:
        return 7


def effective_linetype(doc, e) -> str:
    lt = (e.dxf.get("linetype", "BYLAYER") or "BYLAYER").upper()
    if lt == "BYLAYER":
        lt = _layer_linetype(doc, e.dxf.layer).upper()
    if lt == "BYBLOCK":
        lt = "CONTINUOUS"
    return lt


def is_continuous(lt: str) -> bool:
    return lt in ("CONTINUOUS", "", "BYBLOCK")


def is_centerline_type(lt: str) -> bool:
    return any(k in lt for k in ("CENTER", "CENTRE", "DASHDOT", "CHAIN", "DOT"))


def _arc_seg(e, **kw) -> Optional[Seg]:
    ext = Vec3(e.dxf.get("extrusion", (0, 0, 1)))
    if abs(abs(ext.z) - 1.0) > 1e-9:
        return None
    c = e.ocs().to_wcs(e.dxf.center)
    sp, ep = Vec3(e.start_point), Vec3(e.end_point)
    if ext.z < 0:
        sp, ep = ep, sp
    a0 = math.atan2(sp.y - c.y, sp.x - c.x)
    a1 = math.atan2(ep.y - c.y, ep.x - c.x)
    sw = norm_angle(a1 - a0)
    if sw < 1e-9:
        sw = TAU
    r = float(e.dxf.radius)
    if r <= 0:
        return None
    return make_arc((c.x, c.y), r, a0, sw, **kw)


def entity_segs(doc, e, handle: str, color: int) -> list[Seg]:
    t = e.dxftype()
    kw = dict(handle=handle, layer=e.dxf.layer, color=color)
    out: list[Seg] = []
    if t == "LINE":
        s, en = Vec3(e.dxf.start), Vec3(e.dxf.end)
        if (s - en).magnitude > 1e-9:
            out.append(make_line((s.x, s.y), (en.x, en.y), **kw))
    elif t == "ARC":
        a = _arc_seg(e, **kw)
        if a:
            out.append(a)
    elif t == "CIRCLE":
        ext = Vec3(e.dxf.get("extrusion", (0, 0, 1)))
        if abs(abs(ext.z) - 1.0) < 1e-9 and e.dxf.radius > 0:
            c = e.ocs().to_wcs(e.dxf.center)
            out.append(make_arc((c.x, c.y), e.dxf.radius, 0.0, math.pi, **kw))
            out.append(make_arc((c.x, c.y), e.dxf.radius, math.pi, math.pi, **kw))
    elif t in ("LWPOLYLINE", "POLYLINE"):
        if t == "POLYLINE" and (e.is_polygon_mesh or e.is_poly_face_mesh):
            return out
        for v in e.virtual_entities():
            out.extend(entity_segs(doc, v, handle, color))
    elif t in ("SPLINE", "ELLIPSE"):
        try:
            pts = [Vec3(p) for p in e.flattening(CURVE_FLATTEN)]
        except Exception:
            return out
        for a, b in zip(pts, pts[1:]):
            if (a - b).magnitude > 1e-9:
                out.append(make_line((a.x, a.y), (b.x, b.y), **kw))
    return out


def _inside(bb, frame, margin: float) -> bool:
    return (bb[0] >= frame[0] - margin and bb[1] >= frame[1] - margin and
            bb[2] <= frame[2] + margin and bb[3] <= frame[3] + margin)


def find_frame(doc) -> Optional[tuple[float, float, float, float]]:
    from ezdxf import bbox as ebbox
    best = None
    for e in doc.modelspace():
        if e.dxf.layer.upper() != FRAME_LAYER:
            continue
        b = ebbox.extents([e])
        if not b.has_data:
            continue
        area = (b.extmax.x - b.extmin.x) * (b.extmax.y - b.extmin.y)
        if best is None or area > best[0]:
            best = (area, (b.extmin.x, b.extmin.y, b.extmax.x, b.extmax.y))
    return best[1] if best else None


def load_drawing(dxf_path: str, source_path: Optional[str] = None) -> Drawing:
    doc = read_doc(dxf_path)
    msp = doc.modelspace()
    frame = find_frame(doc)
    margin = 0.5
    segs: list[Seg] = []
    block_segs: list[Seg] = []
    layers: dict[str, dict] = {}
    centerlines: list[tuple[float, float, float, str]] = []
    center_cands: list[Seg] = []    # centre-linetype elements inside the frame

    def color_of(e) -> int:
        c = e.dxf.get("color", 256)
        if c in (0, 256):
            c = _layer_color(doc, e.dxf.layer)
        return c

    for e in msp:
        t = e.dxftype()
        layer = e.dxf.layer
        if layer.upper() in ALWAYS_EXCLUDED_LAYERS:
            continue
        if t == "INSERT":
            try:
                ents = list(e.virtual_entities())
            except Exception:
                continue
            for v in ents:
                if v.dxftype() == "INSERT":
                    continue  # nested blocks are symbols, never outline
                if not is_continuous(effective_linetype(doc, v)):
                    continue
                for s in entity_segs(doc, v, e.dxf.handle, color_of(v)):
                    if frame is None or _inside(s.bbox(), frame, margin):
                        s.layer = "<blocks>"
                        block_segs.append(s)
            continue
        if t not in ("LINE", "ARC", "CIRCLE", "LWPOLYLINE", "POLYLINE", "SPLINE", "ELLIPSE"):
            continue
        lt = effective_linetype(doc, e)
        if not is_continuous(lt):
            if is_centerline_type(lt):
                if t == "LINE":
                    s, en = Vec3(e.dxf.start), Vec3(e.dxf.end)
                    L = (s - en).magnitude
                    if L > 0 and abs(s.y - en.y) <= 1e-6 * L + 1e-9:
                        if frame is None or _inside((min(s.x, en.x), s.y, max(s.x, en.x), s.y), frame, margin):
                            centerlines.append((s.y, min(s.x, en.x), max(s.x, en.x), e.dxf.handle))
                for s in entity_segs(doc, e, e.dxf.handle, color_of(e)):
                    if frame is None or _inside(s.bbox(), frame, margin):
                        center_cands.append(s)
            continue
        for s in entity_segs(doc, e, e.dxf.handle, color_of(e)):
            if frame is None or _inside(s.bbox(), frame, margin):
                segs.append(s)
                info = layers.setdefault(layer, {"count": 0, "color": _layer_color(doc, layer)})
                info["count"] += 1

    segs, n1 = drop_covered(segs)
    block_segs, n2 = drop_covered(block_segs)

    groups = axis_groups(centerlines)
    main_axis = groups[0].y if groups else None
    centerline_segs = bridging_centerlines(segs, center_cands, main_axis)
    if centerline_segs:     # outline pieces are not axis candidates
        used = {s.handle for s in centerline_segs}
        groups = axis_groups([c for c in centerlines if c[3] not in used])

    insunits = int(doc.header.get("$INSUNITS", 0) or 0)
    return Drawing(dxf_path=dxf_path, source_path=source_path or dxf_path, doc=doc, frame=frame,
                   segs=segs, block_segs=block_segs, centerline_segs=centerline_segs,
                   layers=layers,
                   axis_candidates=groups, insunits=insunits, covered_removed=n1 + n2)


# ---------------------------------------------------------------- redundant elements
def axis_groups(centerlines: list[tuple[float, float, float, str]]) -> list[AxisCandidate]:
    """Group horizontal centre lines by y, longest total length first."""
    groups: list[AxisCandidate] = []
    for y, x0, x1, _h in sorted(centerlines):
        for g in groups:
            if abs(g.y - y) < 0.01:
                g.x0, g.x1 = min(g.x0, x0), max(g.x1, x1)
                g.length += x1 - x0
                break
        else:
            groups.append(AxisCandidate(y, x0, x1, x1 - x0))
    groups.sort(key=lambda g: -g.length)
    return groups


def bridging_centerlines(outline: list[Seg], cands: list[Seg], axis_y: Optional[float],
                         tol: float = CENTERLINE_JOIN_TOL) -> list[Seg]:
    """Centre-line elements that are really outline drawn in the wrong linetype.

    Centre-linetype elements are normally excluded. But a drafter sometimes draws part of
    the outline with the CENTER linetype still active, which leaves a hole in the outline.
    Such pieces form a chain whose two free ends land exactly on ends of continuous
    outline elements. Real centre lines cross the part or stop in empty space, so they
    never do that. A horizontal line on the rotation axis is never taken: it is the axis.
    """
    if not cands or not outline:
        return []

    def key(p):
        return (round(p[0] / tol), round(p[1] / tol))

    def near(p, buckets) -> int:
        kx, ky = key(p)
        n = 0
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for q in buckets.get((kx + dx, ky + dy), ()):
                    if math.hypot(p[0] - q[0], p[1] - q[1]) <= tol:
                        n += 1
        return n

    outline_ends: dict = {}
    for s in outline:
        for p in (s.p0, s.p1):
            outline_ends.setdefault(key(p), []).append(p)

    def on_axis(s: Seg) -> bool:
        return (axis_y is not None and s.kind == "line"
                and abs(s.p0[1] - axis_y) <= tol and abs(s.p1[1] - axis_y) <= tol)

    cands = [s for s in cands if not on_axis(s)]
    # chains: centre pieces joined end to end
    parent = list(range(len(cands)))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    cand_ends: dict = {}
    for i, s in enumerate(cands):
        for p in (s.p0, s.p1):
            cand_ends.setdefault(key(p), []).append((p, i))
    for i, s in enumerate(cands):
        for p in (s.p0, s.p1):
            kx, ky = key(p)
            for dx in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    for q, j in cand_ends.get((kx + dx, ky + dy), ()):
                        if j != i and math.hypot(p[0] - q[0], p[1] - q[1]) <= tol:
                            parent[find(i)] = find(j)
    chains: dict[int, list[int]] = {}
    for i in range(len(cands)):
        chains.setdefault(find(i), []).append(i)

    out: list[Seg] = []
    for members in chains.values():
        pts = [p for i in members for p in (cands[i].p0, cands[i].p1)]
        local: dict = {}
        for p in pts:
            local.setdefault(key(p), []).append(p)
        free = [p for p in pts if near(p, local) == 1]
        if len(free) == 2 and all(near(p, outline_ends) for p in free):
            out.extend(cands[i] for i in members)
    return out


COVER_TOL = 0.01


def _samples(s: Seg, step: float = 0.05, max_n: int = 60) -> list[tuple[float, float]]:
    n = max(2, min(max_n, int(s.length() / step) + 1))
    return [s.point_at(i / (n - 1)) for i in range(n)]


def drop_covered(segs: list[Seg], tol: float = COVER_TOL) -> tuple[list[Seg], int]:
    """Drop elements that lie entirely along another, longer element within `tol`.

    Revised drawings often keep scraps of the old outline (or a fillet drawn twice) a few
    microns from the new one. Such a scrap creates a zig-zag and hairline gaps in the
    outline; it carries no shape of its own, so it is removed and the longer element kept.
    """
    if len(segs) < 2:
        return segs, 0
    xs = [s.bbox() for s in segs]
    diag = max(max(b[2] for b in xs) - min(b[0] for b in xs),
               max(b[3] for b in xs) - min(b[1] for b in xs), 1.0)
    from .geom import Grid, grow
    grid = Grid(max(diag / 150.0, tol * 4))
    for i, b in enumerate(xs):
        grid.insert(i, b)
    lengths = [s.length() for s in segs]
    drop: set[int] = set()
    for i in sorted(range(len(segs)), key=lambda k: lengths[k]):
        s = segs[i]
        pts = _samples(s)
        for j in grid.query(grow(xs[i], tol)):
            if j == i or j in drop:
                continue
            if lengths[j] < lengths[i] or (lengths[j] == lengths[i] and j > i):
                continue
            o = segs[j]
            if all(o.project(p)[1] <= tol for p in pts):
                drop.add(i)
                break
    return [s for k, s in enumerate(segs) if k not in drop], len(drop)
