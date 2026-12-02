"""2D primitives: line and arc segments with projection, splitting and intersection."""
from __future__ import annotations

import math
from dataclasses import dataclass, replace
from typing import Optional

TAU = 2.0 * math.pi

Pt = tuple[float, float]


def dist(a: Pt, b: Pt) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


def norm_angle(a: float) -> float:
    a = math.fmod(a, TAU)
    return a + TAU if a < 0 else a


@dataclass
class Seg:
    kind: str                      # 'line' | 'arc'
    p0: Pt
    p1: Pt
    c: Optional[Pt] = None         # arc centre
    r: float = 0.0
    a0: float = 0.0                # arc start angle (rad), CCW sweep
    sw: float = 0.0                # arc sweep (rad, > 0)
    handle: str = ""               # source entity handle
    layer: str = ""
    color: int = 7
    virtual: str = ""              # '' real, 'axis' axis closure, 'gap' gap bridge
    id: int = -1

    # ------------------------------------------------------------------ basics
    def length(self) -> float:
        if self.kind == "line":
            return dist(self.p0, self.p1)
        return self.r * self.sw

    def point_at(self, t: float) -> Pt:
        if self.kind == "line":
            return (self.p0[0] + (self.p1[0] - self.p0[0]) * t,
                    self.p0[1] + (self.p1[1] - self.p0[1]) * t)
        a = self.a0 + self.sw * t
        return (self.c[0] + self.r * math.cos(a), self.c[1] + self.r * math.sin(a))

    def mid(self) -> Pt:
        return self.point_at(0.5)

    def end(self, i: int) -> Pt:
        return self.p0 if i == 0 else self.p1

    def tangent_out(self, i: int) -> Pt:
        """Unit direction leaving endpoint i into the segment."""
        if self.kind == "line":
            d = dist(self.p0, self.p1) or 1.0
            v = ((self.p1[0] - self.p0[0]) / d, (self.p1[1] - self.p0[1]) / d)
            return v if i == 0 else (-v[0], -v[1])
        if i == 0:
            a = self.a0
            return (-math.sin(a), math.cos(a))
        a = self.a0 + self.sw
        return (math.sin(a), -math.cos(a))

    def curvature_out(self, i: int) -> float:
        """Signed curvature when leaving endpoint i (left turn positive)."""
        if self.kind == "line":
            return 0.0
        return (1.0 / self.r) if i == 0 else (-1.0 / self.r)

    def bbox(self) -> tuple[float, float, float, float]:
        if self.kind == "line":
            return (min(self.p0[0], self.p1[0]), min(self.p0[1], self.p1[1]),
                    max(self.p0[0], self.p1[0]), max(self.p0[1], self.p1[1]))
        xs = [self.p0[0], self.p1[0]]
        ys = [self.p0[1], self.p1[1]]
        for k in range(4):
            q = k * math.pi / 2
            if self.contains_angle(q):
                xs.append(self.c[0] + self.r * math.cos(q))
                ys.append(self.c[1] + self.r * math.sin(q))
        return (min(xs), min(ys), max(xs), max(ys))

    def contains_angle(self, a: float, eps: float = 0.0) -> bool:
        d = norm_angle(a - self.a0)
        if d > TAU - eps:
            d -= TAU
        return -eps <= d <= self.sw + eps

    def angle_param(self, a: float) -> float:
        d = norm_angle(a - self.a0)
        # map angles just before the start to small negative params
        if d > self.sw and d > (self.sw + TAU) / 2:
            d -= TAU
        return d / self.sw

    # ---------------------------------------------------------- projection
    def project(self, p: Pt) -> tuple[float, float]:
        """Return (t, distance) of the closest point on the segment to p."""
        if self.kind == "line":
            dx, dy = self.p1[0] - self.p0[0], self.p1[1] - self.p0[1]
            l2 = dx * dx + dy * dy
            if l2 == 0:
                return 0.0, dist(p, self.p0)
            t = ((p[0] - self.p0[0]) * dx + (p[1] - self.p0[1]) * dy) / l2
            t = min(1.0, max(0.0, t))
            return t, dist(p, self.point_at(t))
        a = math.atan2(p[1] - self.c[1], p[0] - self.c[0])
        if self.contains_angle(a):
            t = self.angle_param(a)
            t = min(1.0, max(0.0, t))
            return t, abs(dist(p, self.c) - self.r)
        d0, d1 = dist(p, self.p0), dist(p, self.p1)
        return (0.0, d0) if d0 <= d1 else (1.0, d1)

    # ---------------------------------------------------------- splitting
    def split(self, ts: list[float]) -> list["Seg"]:
        ts = sorted(t for t in ts if 0.0 < t < 1.0)
        if not ts:
            return [self]
        out = []
        bounds = [0.0] + ts + [1.0]
        for t0, t1 in zip(bounds, bounds[1:]):
            if t1 - t0 <= 1e-12:
                continue
            if self.kind == "line":
                out.append(replace(self, p0=self.point_at(t0), p1=self.point_at(t1), id=-1))
            else:
                a0 = self.a0 + self.sw * t0
                sw = self.sw * (t1 - t0)
                out.append(replace(self, a0=a0, sw=sw, p0=self.point_at(t0),
                                   p1=self.point_at(t1), id=-1))
        return out

    def sample(self, max_step_deg: float = 5.0) -> list[Pt]:
        if self.kind == "line":
            return [self.p0, self.p1]
        n = max(2, int(math.ceil(math.degrees(self.sw) / max_step_deg)) + 1)
        return [self.point_at(i / (n - 1)) for i in range(n)]

    def reversed_points(self) -> list[Pt]:
        return list(reversed(self.sample()))


def make_line(p0: Pt, p1: Pt, **kw) -> Seg:
    return Seg("line", (float(p0[0]), float(p0[1])), (float(p1[0]), float(p1[1])), **kw)


def make_arc(c: Pt, r: float, a0: float, sw: float, **kw) -> Seg:
    a0 = norm_angle(a0)
    s = Seg("arc", (0.0, 0.0), (0.0, 0.0), c=(float(c[0]), float(c[1])), r=float(r),
            a0=a0, sw=float(sw), **kw)
    s.p0 = s.point_at(0.0)
    s.p1 = s.point_at(1.0)
    return s


# ------------------------------------------------------------- intersections
def _circle_line(c: Pt, r: float, p: Pt, d: Pt) -> list[float]:
    """Params u along p + u*d where the infinite line meets the circle."""
    fx, fy = p[0] - c[0], p[1] - c[1]
    a = d[0] * d[0] + d[1] * d[1]
    if a == 0:
        return []
    b = 2 * (fx * d[0] + fy * d[1])
    cc = fx * fx + fy * fy - r * r
    disc = b * b - 4 * a * cc
    if disc < -1e-12 * max(1.0, b * b):
        return []
    if disc < 0:
        disc = 0.0
    sq = math.sqrt(disc)
    if sq == 0:
        return [-b / (2 * a)]
    return [(-b - sq) / (2 * a), (-b + sq) / (2 * a)]


def intersect(s1: Seg, s2: Seg, eps_len: float = 1e-6) -> list[tuple[float, float]]:
    """Intersections as (t1, t2) parameter pairs (both within the segments)."""
    out: list[tuple[float, float]] = []
    if s1.kind == "line" and s2.kind == "line":
        p, q = s1.p0, s2.p0
        r = (s1.p1[0] - p[0], s1.p1[1] - p[1])
        s = (s2.p1[0] - q[0], s2.p1[1] - q[1])
        den = r[0] * s[1] - r[1] * s[0]
        lr, ls = math.hypot(*r), math.hypot(*s)
        if lr == 0 or ls == 0 or abs(den) < 1e-12 * lr * ls:
            return out
        qp = (q[0] - p[0], q[1] - p[1])
        t = (qp[0] * s[1] - qp[1] * s[0]) / den
        u = (qp[0] * r[1] - qp[1] * r[0]) / den
        e1, e2 = eps_len / lr, eps_len / ls
        if -e1 <= t <= 1 + e1 and -e2 <= u <= 1 + e2:
            out.append((min(1, max(0, t)), min(1, max(0, u))))
        return out
    if s1.kind == "arc" and s2.kind == "line":
        return [(b, a) for a, b in intersect(s2, s1, eps_len)]
    if s1.kind == "line" and s2.kind == "arc":
        d = (s1.p1[0] - s1.p0[0], s1.p1[1] - s1.p0[1])
        L = math.hypot(*d)
        if L == 0:
            return out
        eA = eps_len / max(s2.r, 1e-12)
        for u in _circle_line(s2.c, s2.r, s1.p0, d):
            if -eps_len / L <= u <= 1 + eps_len / L:
                pt = (s1.p0[0] + d[0] * u, s1.p0[1] + d[1] * u)
                a = math.atan2(pt[1] - s2.c[1], pt[0] - s2.c[0])
                if s2.contains_angle(a, eA):
                    out.append((min(1, max(0, u)), min(1, max(0, s2.angle_param(a)))))
        return out
    # arc - arc
    c1, c2, r1, r2 = s1.c, s2.c, s1.r, s2.r
    d = dist(c1, c2)
    if d == 0 or d > r1 + r2 + eps_len or d < abs(r1 - r2) - eps_len:
        return out
    a = (r1 * r1 - r2 * r2 + d * d) / (2 * d)
    h2 = r1 * r1 - a * a
    h = math.sqrt(h2) if h2 > 0 else 0.0
    mx = c1[0] + a * (c2[0] - c1[0]) / d
    my = c1[1] + a * (c2[1] - c1[1]) / d
    pts = [(mx + h * (c2[1] - c1[1]) / d, my - h * (c2[0] - c1[0]) / d)]
    if h > 0:
        pts.append((mx - h * (c2[1] - c1[1]) / d, my + h * (c2[0] - c1[0]) / d))
    for pt in pts:
        a1 = math.atan2(pt[1] - c1[1], pt[0] - c1[0])
        a2 = math.atan2(pt[1] - c2[1], pt[0] - c2[0])
        if s1.contains_angle(a1, eps_len / r1) and s2.contains_angle(a2, eps_len / r2):
            out.append((min(1, max(0, s1.angle_param(a1))), min(1, max(0, s2.angle_param(a2)))))
    return out


def polygon_area(pts: list[Pt]) -> float:
    a = 0.0
    n = len(pts)
    for i in range(n):
        x0, y0 = pts[i]
        x1, y1 = pts[(i + 1) % n]
        a += x0 * y1 - x1 * y0
    return a / 2.0


def point_in_polygon(p: Pt, pts: list[Pt]) -> bool:
    x, y = p
    inside = False
    n = len(pts)
    j = n - 1
    for i in range(n):
        xi, yi = pts[i]
        xj, yj = pts[j]
        if (yi > y) != (yj > y):
            xc = xi + (y - yi) * (xj - xi) / (yj - yi)
            if x < xc:
                inside = not inside
        j = i
    return inside


class Grid:
    """Uniform grid spatial index over bounding boxes."""

    def __init__(self, cell: float):
        self.cell = max(cell, 1e-9)
        self.cells: dict[tuple[int, int], list[int]] = {}

    def _range(self, bb):
        c = self.cell
        return (int(math.floor(bb[0] / c)), int(math.floor(bb[1] / c)),
                int(math.floor(bb[2] / c)), int(math.floor(bb[3] / c)))

    def insert(self, idx: int, bb) -> None:
        x0, y0, x1, y1 = self._range(bb)
        for i in range(x0, x1 + 1):
            for j in range(y0, y1 + 1):
                self.cells.setdefault((i, j), []).append(idx)

    def query(self, bb) -> set[int]:
        x0, y0, x1, y1 = self._range(bb)
        out: set[int] = set()
        for i in range(x0, x1 + 1):
            for j in range(y0, y1 + 1):
                v = self.cells.get((i, j))
                if v:
                    out.update(v)
        return out


def grow(bb, d: float):
    return (bb[0] - d, bb[1] - d, bb[2] + d, bb[3] + d)
