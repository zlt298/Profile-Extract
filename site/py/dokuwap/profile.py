"""Region tracing (like AutoCAD's hatch pick-point) and profile selection.

Every edge yields two half-edges. Around each node outgoing half-edges are sorted CCW by
their leaving tangent angle; ties (tangent fillets vs. virtual-sharp extension lines) are
broken by curvature, so an arc that bends into the region wins over a straight line. Walking
"next = first clockwise from the twin" traces each region with the region on its left.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from functools import cmp_to_key

from .geom import TAU, Pt, point_in_polygon, polygon_area
from .topology import Topology

ANG_EPS = 1e-6


@dataclass
class Face:
    idx: int
    half_edges: list[int]
    polygon: list[Pt]
    area: float
    bbox: tuple[float, float, float, float]


class Faces:
    def __init__(self, topo: Topology):
        self.topo = topo
        n_he = 2 * len(topo.segs)
        self.origin = [0] * n_he
        self.dest = [0] * n_he
        out: list[list[int]] = [[] for _ in topo.nodes]
        keys: dict[int, tuple[float, float]] = {}
        for sid, s in enumerate(topo.segs):
            a, b = topo.ends[sid]
            for d in (0, 1):
                h = 2 * sid + d
                o = a if d == 0 else b
                self.origin[h] = o
                self.dest[h] = b if d == 0 else a
                tx, ty = s.tangent_out(d)
                ang = math.atan2(ty, tx) % TAU
                if ang > TAU - ANG_EPS:
                    ang -= TAU
                keys[h] = (ang, s.curvature_out(d))
                out[o].append(h)

        def cmp(h1, h2):
            a1, k1 = keys[h1]
            a2, k2 = keys[h2]
            if abs(a1 - a2) > ANG_EPS:
                return -1 if a1 < a2 else 1
            if k1 != k2:
                return -1 if k1 < k2 else 1
            return h1 - h2

        self.pos = [0] * n_he
        for lst in out:
            lst.sort(key=cmp_to_key(cmp))
            for i, h in enumerate(lst):
                self.pos[h] = i
        self.out = out
        self.face_of = [-1] * n_he
        self.faces: list[Face] = []
        for h0 in range(n_he):
            if self.face_of[h0] >= 0:
                continue
            hs = []
            h = h0
            for _ in range(n_he + 1):
                if self.face_of[h] >= 0:
                    break
                self.face_of[h] = len(self.faces)
                hs.append(h)
                h = self.next(h)
            poly = self._polygon(hs)
            xs = [p[0] for p in poly] or [0.0]
            ys = [p[1] for p in poly] or [0.0]
            self.faces.append(Face(len(self.faces), hs, poly, polygon_area(poly),
                                   (min(xs), min(ys), max(xs), max(ys))))

    def next(self, h: int) -> int:
        twin = h ^ 1
        lst = self.out[self.dest[h]]
        return lst[(self.pos[twin] - 1) % len(lst)]

    def _polygon(self, hs: list[int]) -> list[Pt]:
        pts: list[Pt] = []
        for h in hs:
            s = self.topo.segs[h >> 1]
            p = s.sample()
            if h & 1:
                p = p[::-1]
            pts.extend(p[:-1])
        return pts

    # ------------------------------------------------------------- queries
    def boundary(self, face_ids) -> list[int]:
        """Segment ids bounding the union of faces (shared edges and stubs removed)."""
        hs = set()
        for f in face_ids:
            hs.update(self.faces[f].half_edges)
        sids = []
        seen = set()
        for h in hs:
            sid = h >> 1
            if sid in seen:
                continue
            seen.add(sid)
            if (h ^ 1) not in hs:
                sids.append(sid)
        return sorted(sids)

    def is_small(self, f: Face, frac: float = 0.08) -> bool:
        if not f.half_edges:
            return True
        comp = self.topo.seg_comp(f.half_edges[0] >> 1)
        x0, y0, x1, y1 = self.topo.extents
        return self.topo.comp_diag.get(comp, 0.0) < frac * math.hypot(x1 - x0, y1 - y0)

    # ------------------------------------------------------- region merging
    def _on_axis(self, sid: int) -> bool:
        s = self.topo.segs[sid]
        if s.virtual == "axis":
            return True
        ay = self.topo.axis_y
        return (ay is not None and s.kind == "line" and abs(s.p0[1] - ay) <= self.topo.tol
                and abs(s.p1[1] - ay) <= self.topo.tol)

    def touches_axis(self, f: int) -> bool:
        return any(self._on_axis(h >> 1) for h in self.faces[f].half_edges)

    def _is_radial(self, sid: int) -> bool:
        """Straight, real line perpendicular to the axis (a silhouette/shoulder edge)."""
        s = self.topo.segs[sid]
        if s.kind != "line" or s.virtual:
            return False
        L = s.length()
        if L <= 0 or abs(s.p1[0] - s.p0[0]) > L * 0.01:
            return False
        # silhouette lines end in T-junctions on both ends; real shoulders turn at L-corners
        a, b = self.topo.ends[sid]
        return self.topo.degree(a) >= 3 and self.topo.degree(b) >= 3

    def edges_of(self, f: int) -> set[int]:
        """Boundary segment ids of a face, ignoring dangling stubs inside it."""
        hs = self.faces[f].half_edges
        hset = set(hs)
        return {h >> 1 for h in hs if (h ^ 1) not in hset}

    def is_corner_face(self, f: int) -> bool:
        """A 3-edge face such as fillet/chamfer + two virtual-sharp extension lines."""
        return len(self.edges_of(f)) <= 3

    def region(self, f0: int) -> list[int]:
        """Grow a face across radial silhouette lines into neighbouring faces of the same
        kind (both touching the axis, or both not). In exterior views of turned parts the
        shoulder/chamfer edges split the solid into several faces; this rejoins them while
        keeping the empty bore of a hollow part out of its wall section."""
        if self.faces[f0].area <= 0:
            return [f0]
        kind = self.touches_axis(f0)
        region = {f0}
        changed = True
        while changed:
            changed = False
            stack = list(region)
            while stack:
                f = stack.pop()
                for h in self.faces[f].half_edges:
                    if not self._is_radial(h >> 1):
                        continue
                    g = self.face_of[h ^ 1]
                    if g in region or self.faces[g].area <= 0:
                        continue
                    if self.touches_axis(g) != kind or self.is_corner_face(g):
                        continue
                    region.add(g)
                    stack.append(g)
                    changed = True
            # Virtual-sharp corners of internal fillets/chamfers lie inside the material:
            # the corner face shares both straight extension lines with the region.
            # The corner may be cut into several tiny faces by dimension lines, so test
            # clusters of adjacent tiny faces together.
            for cluster in self._corner_clusters(region):
                region |= cluster
                changed = True
        return sorted(region)

    def _corner_clusters(self, region: set[int], frac: float = 0.02) -> list[set[int]]:
        area = sum(self.faces[f].area for f in region)
        limit = frac * area

        def tiny(g):
            return g not in region and 0 < self.faces[g].area <= limit

        seeds = {self.face_of[h ^ 1] for f in region for h in self.faces[f].half_edges}
        seeds = {g for g in seeds if tiny(g)}
        out: list[set[int]] = []
        done: set[int] = set()
        for g0 in seeds:
            if g0 in done:
                continue
            cluster = {g0}
            stack = [g0]
            while stack and len(cluster) <= 6:
                g = stack.pop()
                for h in self.faces[g].half_edges:
                    n = self.face_of[h ^ 1]
                    if n not in cluster and tiny(n):
                        cluster.add(n)
                        stack.append(n)
            done |= cluster
            if len(cluster) > 6 or sum(self.faces[g].area for g in cluster) > limit:
                continue
            hs = {h for g in cluster for h in self.faces[g].half_edges}
            edges = {h >> 1 for h in hs if (h ^ 1) not in hs}
            shared = {s for s in edges
                      if self.face_of[2 * s] in region or self.face_of[2 * s + 1] in region}
            rest = edges - shared
            if len(shared) < 2 or not rest:
                continue
            if len(rest) == 1 or all(self.topo.segs[i].kind == "arc" for i in rest):
                out.append(cluster)
        return out

    def thickness(self, f: int) -> float:
        face = self.faces[f]
        per = sum(self.topo.segs[h >> 1].length() for h in face.half_edges)
        return 2.0 * face.area / per if per > 0 else 0.0

    def slivers(self, region: list[int], max_thickness: float = 0.6) -> list[int]:
        """Thin faces hugging the region, e.g. an old and a revised outline drawn 0.3 mm
        apart. Whether they belong to the part is ambiguous, so the UI offers both."""
        reg = set(region)
        out = []
        for f in region:
            for h in self.faces[f].half_edges:
                g = self.face_of[h ^ 1]
                if g in reg or g in out or self.faces[g].area <= 0:
                    continue
                if self.is_corner_face(g) or not self.is_sliver(g, max_thickness):
                    continue
                # a face attached through an arc is a fillet corner, not an offset outline
                if any(self.topo.segs[s].kind == "arc" and
                       (self.face_of[2 * s] in reg or self.face_of[2 * s + 1] in reg)
                       for s in self.edges_of(g)):
                    continue
                out.append(g)
        return out

    def is_sliver(self, f: int, max_thickness: float = 0.6) -> bool:
        face = self.faces[f]
        if face.area <= 0:
            return False
        half_per = sum(self.topo.segs[s].length() for s in self.edges_of(f)) / 2.0
        th = face.area / half_per if half_per > 0 else 0.0
        return th <= max_thickness and half_per >= 5.0 and half_per >= 20 * th

    def at_point(self, p: Pt) -> list[int]:
        cands = []
        for f in self.faces:
            if f.area <= 0:
                continue
            b = f.bbox
            if not (b[0] <= p[0] <= b[2] and b[1] <= p[1] <= b[3]):
                continue
            if point_in_polygon(p, f.polygon):
                cands.append(f)
        cands.sort(key=lambda f: (self.is_small(f), f.area))
        return [f.idx for f in cands]

    def of_edge(self, sid: int) -> list[int]:
        fs = []
        for h in (2 * sid, 2 * sid + 1):
            f = self.faces[self.face_of[h]]
            if f.area > 0 and f.idx not in fs:
                fs.append(f.idx)
        fs.sort(key=lambda i: self.faces[i].area)
        return fs


def chain_report(topo: Topology, sids: list[int]) -> dict:
    """Closure status and junction nodes of a selected edge set."""
    deg: dict[int, int] = {}
    for sid in sids:
        for n in topo.ends[sid]:
            deg[n] = deg.get(n, 0) + 1
    open_nodes = [n for n, d in deg.items() if d == 1]
    branch_nodes = [n for n, d in deg.items() if d > 2]
    junctions = [n for n, d in deg.items() if d == 2 and topo.degree(n) > 2]
    return {
        "closed": bool(sids) and not open_nodes and not branch_nodes,
        "open": [topo.nodes[n] for n in open_nodes],
        "branches": [topo.nodes[n] for n in branch_nodes],
        "junctions": [topo.nodes[n] for n in junctions],
        "virtual": [sid for sid in sids if topo.segs[sid].virtual],
    }
