"""Render the whole drawing (incl. text, dimensions, hatches) to SVG path data in model space.

Uses ezdxf's drawing add-on with a Recorder backend so every entity type ezdxf knows is
drawn faithfully. Output coordinates are (x, -y) so the browser's SVG y-down axis matches.
"""
from __future__ import annotations

import logging
from collections import defaultdict

log = logging.getLogger(__name__)


def _fmt(v: float) -> str:
    s = f"{v:.3f}".rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


def _poly(points) -> str:
    pts = list(points)
    if len(pts) < 2:
        return ""
    out = [f"M{_fmt(pts[0].x)} {_fmt(-pts[0].y)}"]
    out += [f"L{_fmt(p.x)} {_fmt(-p.y)}" for p in pts[1:]]
    return "".join(out)


def render_background(doc, flatten: float = 0.02) -> dict:
    """Return {'strokes': [{color, d}], 'fills': [{color, d}]} grouped by colour."""
    # imported lazily: the drawing add-on needs Pillow; without it we fall back to plain lines
    from ezdxf.addons.drawing import Frontend, RenderContext
    from ezdxf.addons.drawing.config import BackgroundPolicy, ColorPolicy, Configuration
    from ezdxf.addons.drawing.recorder import (FilledPathsRecord, PathRecord, PointsRecord,
                                               Recorder, SolidLinesRecord)
    rec = Recorder()
    cfg = Configuration(background_policy=BackgroundPolicy.BLACK,
                        color_policy=ColorPolicy.COLOR,
                        lineweight_scaling=0)
    ctx = RenderContext(doc)
    try:
        ctx.set_current_layout(doc.modelspace())
    except Exception:
        pass
    Frontend(ctx, rec, config=cfg).draw_layout(doc.modelspace(), finalize=True)
    strokes: dict[str, list[str]] = defaultdict(list)
    fills: dict[str, list[str]] = defaultdict(list)
    for record, props in rec.player().recordings():
        color = (props.color or "#ffffff")[:7]
        if isinstance(record, PathRecord):
            for sp in record.path.sub_paths():
                d = _poly(sp.flattening(flatten))
                if d:
                    strokes[color].append(d)
        elif isinstance(record, SolidLinesRecord):
            v = record.lines.vertices()
            for a, b in zip(v[0::2], v[1::2]):
                strokes[color].append(_poly([a, b]))
        elif isinstance(record, FilledPathsRecord):
            for p in record.paths:
                for sp in p.sub_paths():
                    d = _poly(sp.flattening(flatten))
                    if d:
                        fills[color].append(d + "Z")
        elif isinstance(record, PointsRecord):
            v = record.points.vertices()
            if len(v) == 1:
                p = v[0]
                strokes[color].append(f"M{_fmt(p.x)} {_fmt(-p.y)}h0.01")
            elif len(v) > 1:
                strokes[color].append(_poly(v) + ("Z" if len(v) > 2 else ""))
    return {
        "strokes": [{"color": c, "d": "".join(ds)} for c, ds in strokes.items()],
        "fills": [{"color": c, "d": "".join(ds)} for c, ds in fills.items()],
    }


def simple_background(segs) -> dict:
    """Fallback: draw only the extracted lines/arcs (no text) in white."""
    parts = []
    for s in segs:
        pts = s.sample(3.0)
        parts.append("M" + "L".join(f"{_fmt(x)} {_fmt(-y)}" for x, y in pts))
    return {"strokes": [{"color": "#ffffff", "d": "".join(parts)}], "fills": []}


def safe_background(drawing) -> dict:
    try:
        bg = render_background(drawing.doc)
        bg["warning"] = ""
        return bg
    except Exception as exc:  # missing Pillow, odd entities, ...
        log.exception("full drawing render failed")
        bg = simple_background(drawing.segs + drawing.block_segs)
        bg["warning"] = f"Simplified view (text and dimensions hidden): {type(exc).__name__}: {exc}"
        return bg
