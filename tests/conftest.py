"""Shared helpers: tiny DXF builders so every test states its geometry explicitly."""
from __future__ import annotations

import math
import sys
from pathlib import Path

import ezdxf
import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from dxf_qa import Config, analyze  # noqa: E402

CLEAN = ROOT / "examples" / "SB-180_clean.dxf"


def new_doc(units: int = 4):
    doc = ezdxf.new("R2010", setup=True)
    doc.units = units
    for name, lt in (("CUT_OUTER", "CONTINUOUS"), ("CUT_HOLES", "CONTINUOUS"), ("BEND_LINES", "DASHED"),
                     ("NOTES", "CONTINUOUS"), ("DIMS", "CONTINUOUS")):
        doc.layers.add(name, linetype=lt)
    return doc


def rect_lines(msp, x0, y0, x1, y1, layer="CUT_OUTER"):
    a = {"layer": layer}
    msp.add_line((x0, y0), (x1, y0), dxfattribs=a)
    msp.add_line((x1, y0), (x1, y1), dxfattribs=a)
    msp.add_line((x1, y1), (x0, y1), dxfattribs=a)
    msp.add_line((x0, y1), (x0, y0), dxfattribs=a)


def rounded_rect(msp, w, h, r, layer="CUT_OUTER"):
    a = {"layer": layer}
    msp.add_line((r, 0), (w - r, 0), dxfattribs=a)
    msp.add_arc((w - r, r), r, 270, 360, dxfattribs=a)
    msp.add_line((w, r), (w, h - r), dxfattribs=a)
    msp.add_arc((w - r, h - r), r, 0, 90, dxfattribs=a)
    msp.add_line((w - r, h), (r, h), dxfattribs=a)
    msp.add_arc((r, h - r), r, 90, 180, dxfattribs=a)
    msp.add_line((0, h - r), (0, r), dxfattribs=a)
    msp.add_arc((r, r), r, 180, 270, dxfattribs=a)


def plate(w=100.0, h=50.0, units=4):
    """New doc with a w x h rectangle (4 lines) on CUT_OUTER."""
    doc = new_doc(units)
    msp = doc.modelspace()
    rect_lines(msp, 0, 0, w, h)
    return doc, msp


@pytest.fixture
def run(tmp_path):
    """run(doc, **cfg) -> Analysis; the DXF is written to a temp file first."""
    counter = {"n": 0}

    def _run(doc, **cfg):
        counter["n"] += 1
        path = tmp_path / f"case{counter['n']}.dxf"
        doc.saveas(path)
        return analyze(str(path), Config(**cfg))

    return _run


def check(an, cid):
    return next(c for c in an.checks if c.id == cid)


def status(an, cid):
    return check(an, cid).status

# Hypothesis' cache stores absolute paths; keep it out of the repository.
import tempfile  # noqa: E402

from hypothesis.configuration import set_hypothesis_home_dir  # noqa: E402

set_hypothesis_home_dir(tempfile.gettempdir() + "/hypothesis-cache")
