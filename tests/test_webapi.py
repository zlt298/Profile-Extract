"""Checks the browser bridge (site/py/webapi.py) in plain CPython.

The sample drawings live in the private dokuwap repository and are not copied here.
Point DOKUWAP_DIR at a dokuwap checkout (default: ../dokuwap next to this repo);
the tests skip when it is missing.
"""
import json
import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "site", "py"))

DOKUWAP = os.environ.get("DOKUWAP_DIR", os.path.join(os.path.dirname(ROOT), "dokuwap"))
SAMPLES = os.path.join(DOKUWAP, "samples")
SEEDS_PATH = os.path.join(DOKUWAP, "tests", "seeds.json")

pytestmark = pytest.mark.skipif(not os.path.isfile(SEEDS_PATH),
                                reason="dokuwap samples not available (set DOKUWAP_DIR)")
SEEDS = json.load(open(SEEDS_PATH, encoding="utf-8")) if os.path.isfile(SEEDS_PATH) else {}

import webapi  # noqa: E402
from dokuwap.drawing import read_doc  # noqa: E402
from dokuwap.geom import make_arc, make_line  # noqa: E402


def call(method, args=None):
    out = json.loads(webapi.call(method, json.dumps(args)))
    assert "error" not in out, out["error"]
    return out


def profile_segs(path):
    doc = read_doc(path)
    segs = []
    for e in doc.modelspace().query("LINE ARC"):
        if e.dxf.layer != "PROFILE":
            continue
        if e.dxftype() == "LINE":
            segs.append(make_line((e.dxf.start.x, e.dxf.start.y), (e.dxf.end.x, e.dxf.end.y)))
        else:
            import math
            a0, a1 = math.radians(e.dxf.start_angle), math.radians(e.dxf.end_angle)
            segs.append(make_arc((e.dxf.center.x, e.dxf.center.y), e.dxf.radius, a0,
                                 (a1 - a0) % (2 * math.pi) or 2 * math.pi))
    return segs


def points_along(seg, step):
    import math
    length = seg.r * seg.sw if seg.kind == "arc" else math.dist(seg.p0, seg.p1)
    n = max(1, int(math.ceil(length / step)))
    return [seg.point_at(i / n) for i in range(n + 1)]


def max_deviation(a, b, step=0.1):
    """Largest distance (mm) from a point on either profile to the other one, every `step` mm."""
    def one_way(src, dst):
        return max(min(s.project(p)[1] for s in dst) for g in src for p in points_along(g, step))
    return max(one_way(a, b), one_way(b, a))


def test_deviation_check_detects_a_shift():
    a = [make_line((0, 0), (10, 0)), make_arc((10, 5), 5, -1.5707963, 3.1415926)]
    b = [make_line((0, 0.05), (10, 0.05)), make_arc((10, 5), 5, -1.5707963, 3.1415926)]
    assert max_deviation(a, a) < 1e-9
    assert max_deviation(a, b) == pytest.approx(0.05, abs=1e-6)


@pytest.mark.parametrize("name", sorted(SEEDS))
def test_pick_and_save_matches_reference(name, tmp_path):
    seed = SEEDS[name]
    src = os.path.join(SAMPLES, name + ".dxf")
    call("open_file_json", {"path": src, "name": name + ".dxf"})
    st = call("state")
    assert st["output"] == name + "-profile.dxf"
    assert st["axis_y"] == pytest.approx(seed["axis_y"], abs=0.01)
    assert call("topology")["segs"]

    cands = call("pick", {"x": seed["point"][0], "y": seed["point"][1]})["candidates"]
    assert cands and cands[0]["report"]["closed"]
    edges = cands[0]["edges"]
    assert call("preview", {"edges": edges})["count"] > 0

    res = call("save", {"edges": edges})
    assert res["saved"] == name + "-profile.dxf"
    out = tmp_path / res["saved"]
    out.write_text(res["dxf"], encoding="utf-8")
    d = max_deviation(profile_segs(str(out)), profile_segs(os.path.join(SAMPLES, name + "-profile.dxf")))
    assert d < 0.01, f"profile deviates by {d:.4f} mm"


def test_background_settings_and_errors():
    name = sorted(SEEDS)[0]
    call("open_file_json", {"path": os.path.join(SAMPLES, name + ".dxf"), "name": name + ".dxf"})
    bg = call("background")
    assert bg["strokes"] and bg["warning"] == ""
    call("settings", {"max_gap": 0.5})
    assert call("state")["settings"]["max_gap"] == 0.5
    assert "error" in json.loads(webapi.call("save", json.dumps({"edges": []})))
    assert "error" in json.loads(webapi.call("nope", "null"))


def test_every_sample_renders_with_bundled_font_only():
    """The browser has no system fonts; the bundled font must cover every drawing."""
    import glob
    from ezdxf.fonts import fonts
    assert webapi.setup_fonts(os.path.join(ROOT, "site", "fonts")) == ["NotoSansJP-Regular-JIS.ttf"]
    assert fonts.font_manager.fallback_font_name() == "NotoSansJP-Regular-JIS.ttf"
    try:
        for p in sorted(glob.glob(os.path.join(SAMPLES, "*.dxf"))):
            if p.endswith("-profile.dxf"):
                continue
            call("open_file_json", {"path": p, "name": os.path.basename(p)})
            assert call("background")["warning"] == "", p
    finally:
        fonts.font_manager.clear()
        fonts.font_manager.build()     # back to system fonts for the other tests
