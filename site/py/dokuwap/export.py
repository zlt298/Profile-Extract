"""Orient the selected profile and write it to its own DXF.

Convention (derived from the reference profiles):
  * rotation axis on y = 0, profile in y >= 0 (y is the radius)
  * the widest part (largest radius) faces left
  * the rightmost point sits on x = 0
"""
from __future__ import annotations

import math
import os
from dataclasses import replace
from typing import Optional

import ezdxf

from .geom import TAU, Seg, dist, make_arc, make_line, norm_angle
from .topology import Topology

PROFILE_LAYER = "PROFILE"


def _mirror_y(s: Seg, ay: float) -> Seg:
    if s.kind == "line":
        return replace(s, p0=(s.p0[0], ay - (s.p0[1] - ay)), p1=(s.p1[0], ay - (s.p1[1] - ay)))
    c = (s.c[0], ay - (s.c[1] - ay))
    return make_arc(c, s.r, -(s.a0 + s.sw), s.sw, handle=s.handle, layer=s.layer,
                    color=s.color, virtual=s.virtual)


def _mirror_x(s: Seg) -> Seg:
    if s.kind == "line":
        return replace(s, p0=(-s.p0[0], s.p0[1]), p1=(-s.p1[0], s.p1[1]))
    c = (-s.c[0], s.c[1])
    return make_arc(c, s.r, math.pi - (s.a0 + s.sw), s.sw, handle=s.handle, layer=s.layer,
                    color=s.color, virtual=s.virtual)


def _translate(s: Seg, dx: float, dy: float) -> Seg:
    if s.kind == "line":
        return replace(s, p0=(s.p0[0] + dx, s.p0[1] + dy), p1=(s.p1[0] + dx, s.p1[1] + dy))
    return make_arc((s.c[0] + dx, s.c[1] + dy), s.r, s.a0, s.sw, handle=s.handle,
                    layer=s.layer, color=s.color, virtual=s.virtual)


def _merge(segs: list[Seg], tol: float = 1e-6) -> list[Seg]:
    """Join collinear lines and co-circular arcs that meet end to end."""
    segs = list(segs)
    changed = True
    while changed:
        changed = False
        n = len(segs)
        for i in range(n):
            for j in range(i + 1, n):
                a, b = segs[i], segs[j]
                if a.kind != b.kind:
                    continue
                m = _try_merge(a, b, tol)
                if m is not None:
                    # only merge if no third element meets at the shared point
                    shared = _shared_point(a, b, tol)
                    others = sum(1 for k, s in enumerate(segs) if k not in (i, j)
                                 and (dist(s.p0, shared) <= tol or dist(s.p1, shared) <= tol))
                    if others:
                        continue
                    segs[i] = m
                    del segs[j]
                    changed = True
                    break
            if changed:
                break
    return segs


def _shared_point(a: Seg, b: Seg, tol: float):
    for p in (a.p0, a.p1):
        for q in (b.p0, b.p1):
            if dist(p, q) <= tol:
                return p
    return None


def _try_merge(a: Seg, b: Seg, tol: float) -> Optional[Seg]:
    if _shared_point(a, b, tol) is None:
        return None
    if a.kind == "line":
        pts = [a.p0, a.p1, b.p0, b.p1]
        # collinearity: all points on the line through a
        dx, dy = a.p1[0] - a.p0[0], a.p1[1] - a.p0[1]
        L = math.hypot(dx, dy)
        if L == 0:
            return None
        for p in (b.p0, b.p1):
            if abs((p[0] - a.p0[0]) * dy - (p[1] - a.p0[1]) * dx) / L > tol * 10:
                return None
        # the far ends
        ends = [p for p in pts if sum(dist(p, q) <= tol for q in pts) == 1]
        if len(ends) != 2:
            return None
        return replace(a, p0=ends[0], p1=ends[1], virtual="")
    if dist(a.c, b.c) > tol * 10 or abs(a.r - b.r) > tol * 10:
        return None
    if dist(a.p1, b.p0) <= tol:
        first, second = a, b
    elif dist(b.p1, a.p0) <= tol:
        first, second = b, a
    else:
        return None
    sw = first.sw + second.sw
    if sw >= TAU - 1e-9:
        return None
    return make_arc(first.c, first.r, first.a0, sw, handle=first.handle, layer=first.layer,
                    color=first.color)


def _extremes(segs: list[Seg]):
    pts = [p for s in segs for p in s.sample(2.0)]
    return pts


def orient(topo: Topology, sids: list[int], axis_y: Optional[float], flip: bool = False) -> dict:
    """Return the oriented profile segments plus info about how they were placed."""
    segs = [topo.segs[i] for i in sids]
    if not segs:
        return {"segs": [], "mirrored": False, "ambiguous": False, "below_axis": False}
    pts = _extremes(segs)
    if axis_y is None:
        axis_y = min(p[1] for p in pts)
    cy = sum(p[1] for p in pts) / len(pts)
    below = cy < axis_y
    if below:
        segs = [_mirror_y(s, axis_y) for s in segs]
    segs = [_translate(s, 0.0, -axis_y) for s in segs]
    pts = _extremes(segs)
    xmin, xmax = min(p[0] for p in pts), max(p[0] for p in pts)
    rmax = max(p[1] for p in pts)
    span = max(xmax - xmin, 1e-9)
    tolr = max(1e-4, 1e-5 * rmax)
    xs = [p[0] for p in pts if p[1] >= rmax - tolr]
    # widest region centre relative to the part centre
    xw = (min(xs) + max(xs)) / 2.0
    centre = (xmin + xmax) / 2.0
    ambiguous = abs(xw - centre) < 0.02 * span
    mirror = xw > centre
    if flip:
        mirror = not mirror
    if mirror:
        segs = [_mirror_x(s) for s in segs]
    pts = _extremes(segs)
    xmax = max(p[0] for p in pts)
    segs = [_translate(s, -xmax, 0.0) for s in segs]
    segs = _snap(_merge(segs))
    return {"segs": segs, "mirrored": mirror, "ambiguous": ambiguous, "below_axis": below}


def _set_arc_end(s: Seg, k: int, p) -> Seg:
    """Move end k of an arc to point p (which lies on its circle); centre/radius kept."""
    a = math.atan2(p[1] - s.c[1], p[0] - s.c[0])
    if k == 0:
        end = s.a0 + s.sw
        sw = norm_angle(end - a) or s.sw
        new = make_arc(s.c, s.r, a, sw, handle=s.handle, layer=s.layer, color=s.color)
    else:
        sw = norm_angle(a - s.a0) or s.sw
        new = make_arc(s.c, s.r, s.a0, sw, handle=s.handle, layer=s.layer, color=s.color)
    # keep the exact point (avoid trig round-off)
    return replace(new, p0=p if k == 0 else new.p0, p1=p if k == 1 else new.p1)


def _tangent_point(a: Seg, b: Seg, tol: float):
    """Exact meeting point if curves a and b are tangent (within tol), else None."""
    if a.kind == "line" and b.kind == "line":
        return None
    if a.kind == "line":
        a, b = b, a
    if b.kind == "line":
        dx, dy = b.p1[0] - b.p0[0], b.p1[1] - b.p0[1]
        L = math.hypot(dx, dy)
        if L == 0:
            return None
        t = ((a.c[0] - b.p0[0]) * dx + (a.c[1] - b.p0[1]) * dy) / (L * L)
        foot = (b.p0[0] + t * dx, b.p0[1] + t * dy)
        return foot if abs(dist(foot, a.c) - a.r) <= tol else None
    d = dist(a.c, b.c)
    if d < 1e-12:
        return None
    u = ((b.c[0] - a.c[0]) / d, (b.c[1] - a.c[1]) / d)
    if abs(d - (a.r + b.r)) <= tol:                       # external tangency
        return (a.c[0] + u[0] * a.r, a.c[1] + u[1] * a.r)
    if abs(d - abs(a.r - b.r)) <= tol:                    # internal tangency
        big, small = (a, b) if a.r >= b.r else (b, a)
        v = ((small.c[0] - big.c[0]) / d, (small.c[1] - big.c[1]) / d)
        return (big.c[0] + v[0] * big.r, big.c[1] + v[1] * big.r)
    return None


def _snap(segs: list[Seg], tol: float = 0.02) -> list[Seg]:
    """Make the outline watertight.

    1. Tangent joints (arc-arc, arc-line) whose ends are a hair apart: both ends are moved
       onto the exact tangent point (centres and radii unchanged).
    2. Remaining line ends move onto nearby arc ends.
    3. Anything still a hair apart gets a tiny bridging line.
    """
    segs = list(segs)
    for i in range(len(segs)):
        for ki in (0, 1):
            p = segs[i].end(ki)
            for j in range(len(segs)):
                if j == i:
                    continue
                for kj in (0, 1):
                    q = segs[j].end(kj)
                    if dist(p, q) < 1e-9 or dist(p, q) > tol:
                        continue
                    tp = _tangent_point(segs[i], segs[j], tol)
                    if tp is None or dist(tp, p) > tol or dist(tp, q) > tol:
                        continue
                    for idx, k in ((i, ki), (j, kj)):
                        s = segs[idx]
                        segs[idx] = _set_arc_end(s, k, tp) if s.kind == "arc" else \
                            replace(s, p0=tp if k == 0 else s.p0, p1=tp if k == 1 else s.p1)
                    p = tp
    arc_ends = [p for s in segs if s.kind == "arc" for p in (s.p0, s.p1)]
    out = []
    for s in segs:
        if s.kind != "line":
            out.append(s)
            continue
        ends = []
        for p in (s.p0, s.p1):
            near = min(arc_ends, key=lambda q: dist(p, q), default=None)
            ends.append(near if near is not None and dist(p, near) <= tol else p)
        out.append(replace(s, p0=ends[0], p1=ends[1]) if ends[0] != ends[1] else s)
    # arc-to-arc joints that are a hair apart get a tiny bridging line
    pts = [p for s in out for p in (s.p0, s.p1)]
    lonely = [p for i, p in enumerate(pts)
              if not any(j != i and dist(p, q) < 1e-9 for j, q in enumerate(pts))]
    used: set[int] = set()
    for i, p in enumerate(lonely):
        if i in used:
            continue
        best = None
        for j, q in enumerate(lonely):
            if j != i and j not in used and dist(p, q) <= tol and (best is None or dist(p, q) < best[0]):
                best = (dist(p, q), j)
        if best:
            used |= {i, best[1]}
            out.append(make_line(p, lonely[best[1]], layer="PROFILE"))
    return out


def _clean(v: float) -> float:
    r = round(v, 9)
    return 0.0 if r == 0 else r


def write_profile(segs: list[Seg], out_path: str, insunits: int = 0,
                  dxfversion: str = "R2013") -> str:
    doc = ezdxf.new(dxfversion=dxfversion)
    doc.header["$INSUNITS"] = insunits
    doc.layers.add(PROFILE_LAYER, color=1)
    msp = doc.modelspace()
    attrs = {"layer": PROFILE_LAYER}
    for s in segs:
        if s.kind == "line":
            msp.add_line((_clean(s.p0[0]), _clean(s.p0[1])), (_clean(s.p1[0]), _clean(s.p1[1])),
                         dxfattribs=attrs)
        else:
            a0 = math.degrees(norm_angle(s.a0))
            a1 = math.degrees(norm_angle(s.a0 + s.sw))
            msp.add_arc((_clean(s.c[0]), _clean(s.c[1])), s.r, round(a0, 10) % 360,
                        round(a1, 10) % 360, dxfattribs=attrs)
    tmp = out_path + ".tmp"
    doc.saveas(tmp)
    os.replace(tmp, out_path)
    return out_path


def profile_path(source_path: str) -> str:
    base, _ext = os.path.splitext(source_path)
    return base + "-profile.dxf"


__all__ = ["orient", "write_profile", "profile_path", "make_line"]
