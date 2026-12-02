"""Outline drawn in a centre-line linetype by mistake (synthetic drawings, no samples needed)."""
import os
import sys

import ezdxf
import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "site", "py"))

from dokuwap.session import Session  # noqa: E402

AXIS = 100.0
# Half of a stepped shaft above the axis: r=20 on x 0..50, r=10 on x 50..100.
OUTLINE = [(0, AXIS), (0, AXIS + 20), (50, AXIS + 20), (50, AXIS + 10), (100, AXIS + 10), (100, AXIS)]


def drawing(tmp_path, centre_pieces=(), extra=lambda msp: None):
    """Outline as LINEs; the segments whose index is in `centre_pieces` use CENTER."""
    doc = ezdxf.new("R2013", setup=True)
    msp = doc.modelspace()
    msp.add_lwpolyline([(-20, AXIS - 60), (140, AXIS - 60), (140, AXIS + 60), (-20, AXIS + 60)],
                       close=True, dxfattribs={"layer": "KCAD_ZUWAKU"})
    for i, (a, b) in enumerate(zip(OUTLINE, OUTLINE[1:])):
        attrs = {"linetype": "CENTER"} if i in centre_pieces else {}
        if i == 1 and 1 in centre_pieces:      # this side drawn as two CENTER pieces
            mid = (25, AXIS + 20)
            msp.add_line(a, mid, dxfattribs=attrs)
            msp.add_line(mid, b, dxfattribs=attrs)
        else:
            msp.add_line(a, b, dxfattribs=attrs)
    msp.add_line((-10, AXIS), (110, AXIS), dxfattribs={"linetype": "CENTER"})   # rotation axis
    extra(msp)
    path = str(tmp_path / "part.dxf")
    doc.saveas(path)
    return Session(path)


def pick(sess):
    cands = sess.candidates_at((25, AXIS + 5))
    return cands[0] if cands else None


def test_plain_outline_unchanged(tmp_path):
    s = drawing(tmp_path)
    assert s.drawing.centerline_segs == []
    assert pick(s)["area"] == pytest.approx(50 * 20 + 50 * 10)


def test_centre_pieces_that_join_outline_ends_are_used(tmp_path):
    s = drawing(tmp_path, centre_pieces={1, 3})
    assert len(s.drawing.centerline_segs) == 3          # a chain of two, and one single
    assert s.settings.axis_y == pytest.approx(AXIS)     # the pieces are not axis candidates
    assert [round(a.y, 3) for a in s.drawing.axis_candidates] == [AXIS]
    c = pick(s)
    assert c and s.report(c["edges"])["closed"]
    assert c["area"] == pytest.approx(50 * 20 + 50 * 10)
    assert not any(s.topo.segs[i].virtual == "gap" for i in c["edges"])


def test_setting_off_restores_old_behaviour(tmp_path):
    s = drawing(tmp_path, centre_pieces={1})
    s.settings.centerline_outline = False
    s.rebuild()
    c = pick(s)
    assert c is None or c["area"] != pytest.approx(50 * 20 + 50 * 10)


def test_real_centre_lines_are_not_used(tmp_path):
    def extra(msp):
        # crosses the part, ends in empty space
        msp.add_line((25, AXIS - 30), (25, AXIS + 30), dxfattribs={"linetype": "CENTER"})
        # pitch circle arc, ends nowhere near the outline
        msp.add_arc((75, AXIS + 5), 3, 0, 180, dxfattribs={"linetype": "CENTER"})
        # ends exactly on outline ends but lies on the axis: it is the axis
        msp.add_line((0, AXIS), (100, AXIS), dxfattribs={"linetype": "CENTER"})
        # one end on the outline, the other free
        msp.add_line((50, AXIS + 10), (50, AXIS + 40), dxfattribs={"linetype": "CENTER"})
    s = drawing(tmp_path, extra=extra)
    assert s.drawing.centerline_segs == []
    assert s.settings.axis_y == pytest.approx(AXIS)
    assert pick(s)["area"] == pytest.approx(50 * 20 + 50 * 10)
