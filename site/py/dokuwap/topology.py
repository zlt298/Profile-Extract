"""Build a connectivity graph from segments.

Elements are connected only where an endpoint touches another element (end-to-end or
T-junction). Plain crossings are *not* split, so overlays such as stars or drawn boxes that
merely cross the outline stay disconnected from it. Exceptions are the rotation axis (which
splits everything it crosses so half profiles can be closed along it) and short overshoots
at dangling ends (which are trimmed back to the crossing).
"""
from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass, field, replace
from typing import Optional

from .drawing import Drawing
from .geom import Grid, Pt, Seg, dist, grow, intersect, make_line


@dataclass
class Settings:
    tol: float = 0.01               # endpoint merge tolerance (mm)
    max_gap: float = 1.0            # max gap to bridge / overshoot to trim (mm)
    axis_y: Optional[float] = None  # rotation axis (horizontal line y = axis_y)
    include_blocks: bool = False
    centerline_outline: bool = True  # use outline drawn in a centre linetype by mistake
    planarize: bool = True          # split crossings within one connected object
    disabled_layers: set = field(default_factory=set)
    ignored_handles: set = field(default_factory=set)


class Topology:
    def __init__(self, segs: list[Seg], nodes: list[Pt], ends: list[tuple[int, int]],
                 extents: tuple[float, float, float, float]):
        self.segs = segs
        self.nodes = nodes
        self.ends = ends
        self.extents = extents
        self.axis_y: Optional[float] = None
        self.tol = 1e-3
        for i, s in enumerate(segs):
            s.id = i
        self.adj: list[list[tuple[int, int]]] = [[] for _ in nodes]
        for i, (a, b) in enumerate(ends):
            self.adj[a].append((i, 0))
            self.adj[b].append((i, 1))
        # connected components
        parent = list(range(len(nodes)))

        def find(x):
            while parent[x] != x:
                parent[x] = parent[parent[x]]
                x = parent[x]
            return x

        for a, b in ends:
            ra, rb = find(a), find(b)
            if ra != rb:
                parent[ra] = rb
        self.node_comp = [find(i) for i in range(len(nodes))]
        boxes: dict[int, list[float]] = {}
        for i, s in enumerate(segs):
            c = self.node_comp[ends[i][0]]
            bb = s.bbox()
            if c not in boxes:
                boxes[c] = list(bb)
            else:
                b = boxes[c]
                b[0], b[1] = min(b[0], bb[0]), min(b[1], bb[1])
                b[2], b[3] = max(b[2], bb[2]), max(b[3], bb[3])
        self.comp_diag = {c: math.hypot(b[2] - b[0], b[3] - b[1]) for c, b in boxes.items()}

    def degree(self, n: int) -> int:
        return len(self.adj[n])

    def seg_comp(self, sid: int) -> int:
        return self.node_comp[self.ends[sid][0]]


# ---------------------------------------------------------------- helpers
def _index(segs: list[Seg], cell: float) -> Grid:
    g = Grid(cell)
    for i, s in enumerate(segs):
        g.insert(i, s.bbox())
    return g


def _apply_splits(segs: list[Seg], splits: dict[int, list[float]], tol: float) -> list[Seg]:
    out: list[Seg] = []
    for i, s in enumerate(segs):
        ts = splits.get(i)
        if not ts:
            out.append(s)
            continue
        L = s.length()
        good = []
        for t in sorted(ts):
            if t * L <= tol or (1 - t) * L <= tol:
                continue
            if good and (t - good[-1]) * L <= tol:
                continue
            good.append(t)
        out.extend(s.split(good) if good else [s])
    return out


def t_split(segs: list[Seg], tol: float, cell: float) -> list[Seg]:
    grid = _index(segs, cell)
    splits: dict[int, list[float]] = defaultdict(list)
    for i, s in enumerate(segs):
        for p in (s.p0, s.p1):
            for j in grid.query((p[0] - tol, p[1] - tol, p[0] + tol, p[1] + tol)):
                if j == i:
                    continue
                o = segs[j]
                t, d = o.project(p)
                if d <= tol and dist(p, o.p0) > tol and dist(p, o.p1) > tol:
                    splits[j].append(t)
    return _apply_splits(segs, splits, tol)


def _components(segs: list[Seg], tol: float) -> list[int]:
    nodes, ends = cluster(segs, tol)
    parent = list(range(len(nodes)))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for a, b in ends:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[ra] = rb
    return [find(a) for a, _b in ends]


def add_axis(segs: list[Seg], axis_y: float, x0: float, x1: float, tol: float,
             max_gap: float = 0.0) -> list[Seg]:
    """Split everything at the axis and add axis edges between consecutive axis points that
    belong to the same drawn object (so separate views are not bridged). Loose ends that stop
    just short of the axis are bridged down to it."""
    comp = _components(segs, tol)
    nodes, ends = cluster(segs, tol)
    deg: dict[int, int] = defaultdict(int)
    for a, b in ends:
        deg[a] += 1
        deg[b] += 1
    axis = make_line((x0 - 1.0, axis_y), (x1 + 1.0, axis_y))
    splits: dict[int, list[float]] = defaultdict(list)
    pts: list[tuple[float, int]] = []
    bridges: list[Seg] = []
    for i, s in enumerate(segs):
        for k in (0, 1):
            p = s.end(k)
            if deg[ends[i][k]] == 1 and tol < abs(p[1] - axis_y) <= max_gap:
                bridges.append(make_line(p, (p[0], axis_y), virtual="gap", layer="<gap>"))
                pts.append((p[0], comp[i]))
        bb = s.bbox()
        if bb[1] > axis_y + tol or bb[3] < axis_y - tol:
            continue
        for p in (s.p0, s.p1):
            if abs(p[1] - axis_y) <= tol:
                pts.append((p[0], comp[i]))
        if s.kind == "line" and abs(s.p0[1] - axis_y) <= tol and abs(s.p1[1] - axis_y) <= tol:
            continue  # lies on the axis
        for t1, _t2 in intersect(s, axis, tol):
            splits[i].append(t1)
            pts.append((s.point_at(t1)[0], comp[i]))
    out = _apply_splits(segs, splits, tol) + bridges
    by_comp: dict[int, list[float]] = defaultdict(list)
    for x, c in pts:
        by_comp[c].append(x)
    for xs in by_comp.values():
        xs.sort()
        uniq: list[float] = []
        for x in xs:
            if not uniq or x - uniq[-1] > tol:
                uniq.append(x)
        for a, b in zip(uniq, uniq[1:]):
            out.append(make_line((a, axis_y), (b, axis_y), virtual="axis", layer="<axis>"))
    return out


def cluster(segs: list[Seg], tol: float) -> tuple[list[Pt], list[tuple[int, int]]]:
    nodes: list[Pt] = []
    cells: dict[tuple[int, int], list[int]] = defaultdict(list)
    c = max(tol, 1e-9)

    def node_for(p: Pt) -> int:
        ix, iy = int(math.floor(p[0] / c)), int(math.floor(p[1] / c))
        best, bd = -1, tol
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for n in cells.get((ix + dx, iy + dy), ()):
                    d = dist(nodes[n], p)
                    if d <= bd:
                        best, bd = n, d
        if best >= 0:
            return best
        nodes.append(p)
        cells[(ix, iy)].append(len(nodes) - 1)
        return len(nodes) - 1

    ends = [(node_for(s.p0), node_for(s.p1)) for s in segs]
    return nodes, ends


def dedupe(segs: list[Seg], ends: list[tuple[int, int]], tol: float):
    order = sorted(range(len(segs)), key=lambda i: (segs[i].virtual != "", i))
    keep: list[int] = []
    by_pair: dict[tuple[int, int], list[int]] = defaultdict(list)
    for i in order:
        s = segs[i]
        a, b = ends[i]
        if a == b and (s.kind == "line" or s.length() <= 2 * tol):
            continue
        key = (min(a, b), max(a, b))
        m = s.mid()
        if any(dist(m, segs[j].mid()) <= 2 * tol for j in by_pair[key]):
            continue
        by_pair[key].append(i)
        keep.append(i)
    keep.sort()
    return [segs[i] for i in keep], [ends[i] for i in keep]


def split_crossings(segs: list[Seg], tol: float, cell: float) -> tuple[list[Seg], bool]:
    """Planarize crossings between elements of the same connected object.

    Overlays (stars, drawn boxes) that merely lie on top of the outline are separate
    objects and are left alone; extension/dimension lines that start on the outline and
    then cross it are split so region tracing stays consistent."""
    comp = _components(segs, tol)
    grid = _index(segs, cell)
    splits: dict[int, list[float]] = defaultdict(list)
    for i, s in enumerate(segs):
        for j in grid.query(grow(s.bbox(), tol)):
            if j <= i or comp[j] != comp[i]:
                continue
            o = segs[j]
            for t1, t2 in intersect(s, o, tol):
                L1, L2 = s.length(), o.length()
                if (t1 * L1 > tol and (1 - t1) * L1 > tol) or (t2 * L2 > tol and (1 - t2) * L2 > tol):
                    splits[i].append(t1)
                    splits[j].append(t2)
    if not splits:
        return segs, False
    return _apply_splits(segs, splits, tol), True


def fix_gaps(segs: list[Seg], nodes: list[Pt], ends: list[tuple[int, int]], max_gap: float,
             tol: float, cell: float) -> tuple[list[Seg], bool]:
    """Trim short overshoots and bridge small gaps at dangling ends."""
    if max_gap <= tol:
        return segs, False
    deg = defaultdict(int)
    for a, b in ends:
        deg[a] += 1
        deg[b] += 1
    grid = _index(segs, cell)
    splits: dict[int, list[float]] = defaultdict(list)
    new: list[Seg] = []
    bridged: set[tuple[int, int]] = set()
    changed = False
    for i, s in enumerate(segs):
        if s.virtual:
            continue
        for k in (0, 1):
            n = ends[i][k]
            if deg[n] != 1:
                continue
            P = s.end(k)
            L = s.length()
            # (a) overshoot: the segment crosses another one close to its loose end
            best = None
            for j in grid.query(grow(s.bbox(), tol)):
                if j == i or segs[j].virtual == "axis":
                    continue
                for t1, t2 in intersect(s, segs[j], tol):
                    if dist(s.point_at(t1), s.end(1 - k)) <= tol:
                        continue
                    d = (t1 if k == 0 else 1 - t1) * L
                    if tol < d <= max_gap and (best is None or d < best[0]):
                        best = (d, j, t1, t2)
            if best:
                _, j, t1, t2 = best
                splits[i].append(t1)
                splits[j].append(t2)
                changed = True
                continue
            # (b) extend along the outgoing tangent to hit another element
            tx, ty = s.tangent_out(k)
            Q = (P[0] - tx * max_gap, P[1] - ty * max_gap)
            ray = make_line(P, Q)
            hit = None
            for j in grid.query(grow(ray.bbox(), tol)):
                if j == i:
                    continue
                o = segs[j]
                if n in ends[j]:
                    continue
                for u, t2 in intersect(ray, o, tol):
                    d = u * max_gap
                    if d > tol and (hit is None or d < hit[0]):
                        hit = (d, j, t2)
            if hit:
                d, j, t2 = hit
                splits[j].append(t2)
                pt = segs[j].point_at(t2)
                new.append(make_line(P, pt, virtual="gap", layer="<gap>", handle=s.handle))
                changed = True
                continue
            # (c) another loose end nearby
            near = None
            for j in grid.query(grow((P[0], P[1], P[0], P[1]), max_gap)):
                if j == i:
                    continue
                for kk in (0, 1):
                    m = ends[j][kk]
                    if m == n or deg[m] != 1 or m in ends[i]:
                        continue
                    d = dist(P, nodes[m])
                    if tol < d <= max_gap and (near is None or d < near[0]):
                        near = (d, m)
            if near:
                key = (min(n, near[1]), max(n, near[1]))
                if key not in bridged:
                    bridged.add(key)
                    new.append(make_line(P, nodes[near[1]], virtual="gap", layer="<gap>"))
                    changed = True
    out = _apply_splits(segs, splits, tol) + new
    return out, changed


def build_topology(drawing: Drawing, st: Settings) -> Topology:
    segs = [replace(s) for s in drawing.segs
            if s.layer not in st.disabled_layers and s.handle not in st.ignored_handles]
    if st.include_blocks:
        segs += [replace(s) for s in drawing.block_segs if s.handle not in st.ignored_handles]
    if st.centerline_outline:
        segs += [replace(s) for s in drawing.centerline_segs
                 if s.layer not in st.disabled_layers and s.handle not in st.ignored_handles]
    ext = drawing.extents
    cell = max(drawing.diag / 150.0, st.tol * 4)
    tol = st.tol

    segs = t_split(segs, tol, cell)
    nodes, ends = cluster(segs, tol)
    segs, ends = dedupe(segs, ends, tol)
    segs, changed = fix_gaps(segs, nodes, ends, st.max_gap, tol, cell)
    if changed:
        segs = t_split(segs, tol, cell)
    if st.axis_y is not None:
        segs = add_axis(segs, st.axis_y, ext[0], ext[2], tol, st.max_gap)
        segs = t_split(segs, tol, cell)
    nodes, ends = cluster(segs, tol)
    segs, ends = dedupe(segs, ends, tol)
    if st.planarize:
        segs, changed = split_crossings(segs, tol, cell)
        if changed:
            nodes, ends = cluster(segs, tol)
            segs, ends = dedupe(segs, ends, tol)
    # snap line endpoints onto their nodes so the graph is exact
    for i, s in enumerate(segs):
        if s.kind == "line":
            s.p0, s.p1 = nodes[ends[i][0]], nodes[ends[i][1]]
    # split closed single-edge loops so every face has >= 2 edges
    if any(a == b for a, b in ends):
        fixed: list[Seg] = []
        for i, s in enumerate(segs):
            fixed.extend(s.split([0.5]) if ends[i][0] == ends[i][1] else [s])
        segs = fixed
        nodes, ends = cluster(segs, tol)
    topo = Topology(segs, nodes, ends, ext)
    topo.axis_y = st.axis_y
    topo.tol = tol
    return topo
