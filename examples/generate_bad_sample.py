"""Generate ``bad_sample_defects.dxf``: a 160 x 100 mm plate with four intentional shop-floor defects.

    1. Open outer contour    - the right edge stops 0.5 mm short of the corner arc
    2. Duplicate line        - the bottom edge is drawn twice (laser would burn it twice)
    3. Undersized hole       - one 1.5 mm hole on a 3.0 mm sheet (min 1.0 x t = 3.0 mm)
    4. Zero-length line      - a 0.02 mm "line" left over from a bad trim

Usage:  python examples/generate_bad_sample.py [output.dxf]
"""
from __future__ import annotations

import os
import sys

import ezdxf

W, H, R = 160.0, 100.0, 8.0          # plate size and corner radius (mm)
GAP = 0.5                            # defect 1: gap in the outer contour (mm)


def build(path: str) -> str:
    doc = ezdxf.new("R2010", setup=True)
    doc.units = 4                                   # $INSUNITS = millimeters
    doc.header["$MEASUREMENT"] = 1
    for name, color, lt in (("CUT_OUTER", 7, "CONTINUOUS"), ("CUT_HOLES", 4, "CONTINUOUS"),
                            ("BEND_LINES", 3, "DASHED"), ("NOTES", 2, "CONTINUOUS"), ("DIMS", 6, "CONTINUOUS")):
        doc.layers.add(name, color=color, linetype=lt)
    msp = doc.modelspace()
    outer = {"layer": "CUT_OUTER"}

    # outer contour: 4 lines + 4 corner arcs (counter-clockwise)
    msp.add_line((R, 0), (W - R, 0), dxfattribs=outer)                                 # bottom edge
    msp.add_arc((W - R, R), R, 270, 360, dxfattribs=outer)
    msp.add_line((W, R), (W, H - R - GAP), dxfattribs=outer)                           # DEFECT 1: right edge, 0.5 mm short
    msp.add_arc((W - R, H - R), R, 0, 90, dxfattribs=outer)
    msp.add_line((W - R, H), (R, H), dxfattribs=outer)
    msp.add_arc((R, H - R), R, 90, 180, dxfattribs=outer)
    msp.add_line((0, H - R), (0, R), dxfattribs=outer)
    msp.add_arc((R, R), R, 180, 270, dxfattribs=outer)

    # DEFECT 2: the bottom edge once more, drawn in the opposite direction
    msp.add_line((W - R, 0), (R, 0), dxfattribs=outer)

    # good mounting holes + DEFECT 3: one undersized hole
    for x, y in ((20, 20), (W - 20, 20), (20, H - 20), (W - 20, H - 20)):
        msp.add_circle((x, y), 3.25, dxfattribs={"layer": "CUT_HOLES"})                # 6.5 mm
    msp.add_circle((80, 50), 0.75, dxfattribs={"layer": "CUT_HOLES"})                  # 1.5 mm on t = 3.0

    # DEFECT 4: zero-length (0.02 mm) line
    msp.add_line((120, 50), (120.02, 50), dxfattribs={"layer": "CUT_HOLES"})

    # bend line and notes (not cut)
    msp.add_line((60, 0), (60, H), dxfattribs={"layer": "BEND_LINES"})
    msp.add_text("BAD SAMPLE: 4 intentional defects (t = 3.0 mm steel)", height=3.0,
                 dxfattribs={"layer": "NOTES", "insert": (4, -12)})
    doc.saveas(path)
    return path


if __name__ == "__main__":
    here = os.path.dirname(os.path.abspath(__file__))
    out = sys.argv[1] if len(sys.argv) > 1 else os.path.join(here, "bad_sample_defects.dxf")
    build(out)
    print(f"wrote {os.path.basename(out)}")
