"""Browser bridge for the dokuwap profile extractor.

Replaces the Flask routes of dokuwap/server.py: the page's JavaScript calls
``call(method, json_args)`` (through a Web Worker running Pyodide) and gets a JSON
string back. Only the profile-extraction routes are kept; there is no CAM, batch
list or DWG conversion here.
"""
from __future__ import annotations

import json
import os
import traceback

from dokuwap.geom import Seg
from dokuwap.render import safe_background
from dokuwap.session import Session

WORKDIR = "/tmp/dokuwap"


class _State:
    session: Session | None = None
    name: str = ""
    background: dict | None = None


S = _State()


def setup_fonts(folder: str) -> list[str]:
    """Use only the fonts in `folder` (the browser has no system fonts), and make the
    first of them ezdxf's fallback font, which replaces every SHX/TTF font a drawing names.
    Without this, any drawing with text falls back to the simplified view."""
    from ezdxf.fonts import fonts
    from ezdxf.fonts.font_manager import DEFAULT_FONTS

    fm = fonts.font_manager
    fm.clear()
    fm.build([folder], support_dirs=False)
    names = sorted(n for n in os.listdir(folder) if n.lower().endswith((".ttf", ".otf")))
    if names:
        fm.add_synonyms({names[0]: DEFAULT_FONTS[0]}, reverse=False)
    return names


def seg_json(s: Seg) -> dict:
    d = {"id": s.id, "k": "l" if s.kind == "line" else "a",
         "p0": [round(s.p0[0], 6), round(s.p0[1], 6)],
         "p1": [round(s.p1[0], 6), round(s.p1[1], 6)],
         "v": s.virtual, "layer": s.layer, "h": s.handle}
    if s.kind == "arc":
        d.update(c=[round(s.c[0], 6), round(s.c[1], 6)], r=round(s.r, 6),
                 a0=round(s.a0, 9), sw=round(s.sw, 9))
    return d


def faces_d(session: Session, faces: list[int]) -> str:
    out = []
    for f in faces:
        poly = session.faces.faces[f].polygon
        if len(poly) < 3:
            continue
        out.append("M" + "L".join(f"{x:.3f} {-y:.3f}" for x, y in poly) + "Z")
    return "".join(out)


def profile_name(name: str) -> str:
    base, _ext = os.path.splitext(os.path.basename(name))
    return base + "-profile.dxf"


def sess() -> Session:
    if S.session is None:
        raise RuntimeError("No drawing loaded.")
    return S.session


# ---------------------------------------------------------------- routes
def open_file(path: str, name: str) -> dict:
    """Load a DXF that the page has written into the virtual file system."""
    session = Session(path, source_path=os.path.join(WORKDIR, os.path.basename(name)))
    S.session, S.name, S.background = session, os.path.basename(name), None
    return {"ok": True}


def state(_b=None) -> dict:
    s = sess()
    d = s.drawing
    st = s.settings
    return {
        "source": S.name,
        "name": S.name,
        "output": profile_name(S.name),
        "frame": d.frame,
        "extents": d.extents,
        "axis_y": st.axis_y,
        "axis_candidates": [{"y": a.y, "x0": a.x0, "x1": a.x1, "length": a.length}
                            for a in d.axis_candidates],
        "settings": {"tol": st.tol, "max_gap": st.max_gap,
                     "include_blocks": st.include_blocks, "planarize": st.planarize,
                     "centerline_outline": st.centerline_outline,
                     "disabled_layers": sorted(st.disabled_layers),
                     "ignored_handles": sorted(st.ignored_handles)},
        "layers": [{"name": k, **v} for k, v in sorted(d.layers.items())],
        "has_blocks": bool(d.block_segs),
        # handles of outline elements drawn in a centre linetype (used when enabled)
        "centerline_handles": sorted({s.handle for s in d.centerline_segs}),
    }


def background(_b=None) -> dict:
    if S.background is None:
        S.background = safe_background(sess().drawing)
    return S.background


def topology(_b=None) -> dict:
    return {"segs": [seg_json(s) for s in sess().topo.segs]}


def pick(b: dict) -> dict:
    s = sess()
    if "edge" in b:
        cands = s.candidates_of_edge(int(b["edge"]))
    else:
        cands = s.candidates_at((float(b["x"]), float(b["y"])))
    for c in cands:
        c["report"] = s.report(c["edges"])
        c["poly"] = faces_d(s, c["faces"])
    return {"candidates": cands}


def union(b: dict) -> dict:
    s = sess()
    faces = sorted({int(f) for f in b["faces"]})
    info = s.region_info(faces)
    info["report"] = s.report(info["edges"])
    info["label"] = "combined selection"
    info["poly"] = faces_d(s, info["faces"])
    return info


def faces_at(b: dict) -> dict:
    s = sess()
    fs = s.faces.at_point((float(b["x"]), float(b["y"])))
    first = fs[0] if fs else None
    return {"faces": fs, "region": s.faces.region(first) if first is not None else []}


def preview(b: dict) -> dict:
    s = sess()
    edges = [int(e) for e in b.get("edges", [])]
    rep = s.report(edges)
    res = s.oriented(edges, bool(b.get("flip", False))) if edges else {"segs": []}
    segs = res.get("segs", [])
    for i, g in enumerate(segs):
        g.id = i
    return {
        "report": rep,
        "segs": [seg_json(g) for g in segs],
        "mirrored": res.get("mirrored", False),
        "ambiguous": res.get("ambiguous", False),
        "below_axis": res.get("below_axis", False),
        "count": len(segs),
    }


def save(b: dict) -> dict:
    """Write the profile DXF and return its text; the page offers it as a download."""
    s = sess()
    edges = [int(e) for e in b.get("edges", [])]
    if not edges:
        raise RuntimeError("Nothing selected")
    name = profile_name(S.name)
    out = os.path.join(WORKDIR, "out", name)
    os.makedirs(os.path.dirname(out), exist_ok=True)
    s.save(edges, bool(b.get("flip", False)), path=out)
    with open(out, "rb") as fh:
        data = fh.read()
    os.remove(out)
    return {"saved": name, "dxf": data.decode("utf-8", errors="replace")}


def settings(b: dict) -> dict:
    s = sess()
    st = s.settings
    if "tol" in b:
        st.tol = max(1e-5, float(b["tol"]))
    if "max_gap" in b:
        st.max_gap = max(0.0, float(b["max_gap"]))
    if "axis_y" in b:
        st.axis_y = None if b["axis_y"] is None else float(b["axis_y"])
    if "include_blocks" in b:
        st.include_blocks = bool(b["include_blocks"])
    if "centerline_outline" in b:
        st.centerline_outline = bool(b["centerline_outline"])
    if "planarize" in b:
        st.planarize = bool(b["planarize"])
    if "disabled_layers" in b:
        st.disabled_layers = set(b["disabled_layers"])
    if "ignored_handles" in b:
        st.ignored_handles = set(b["ignored_handles"])
    s.rebuild()
    return {"ok": True}


ROUTES = {
    "open_file_json": lambda b: open_file(b["path"], b["name"]),
    "state": state, "background": background, "topology": topology, "pick": pick,
    "union": union, "faces_at": faces_at, "preview": preview, "save": save,
    "settings": settings,
}


def call(method: str, args_json: str = "null") -> str:
    """Entry point used by the worker. Always returns JSON; errors come back as {"error"}."""
    try:
        fn = ROUTES.get(method)
        if fn is None:
            raise RuntimeError(f"Unknown method {method!r}")
        args = json.loads(args_json) if args_json else None
        return json.dumps(fn(args or {}))
    except Exception as exc:  # report to the page instead of crashing the worker
        traceback.print_exc()
        return json.dumps({"error": str(exc) or exc.__class__.__name__})
