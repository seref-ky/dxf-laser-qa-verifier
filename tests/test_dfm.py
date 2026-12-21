"""Laser sheet-metal DFM checks: hole size, hole-to-edge web, hole-to-hole spacing."""
import pytest
from conftest import check, new_doc, plate, status


def test_hole_smaller_than_thickness_fails(run):
    doc, msp = plate(100, 50)
    msp.add_circle((50, 25), 0.75, dxfattribs={"layer": "CUT_HOLES"})      # 1.5 mm on t = 3.0
    an = run(doc, thickness=3.0)
    c = check(an, "min_hole_diameter")
    assert c.status == "FAIL"
    assert c.details["undersized"][0]["diameter_mm"] == pytest.approx(1.5)
    assert c.details["min_allowed_mm"] == pytest.approx(3.0)
    assert (c.locations[0]["x"], c.locations[0]["y"]) == pytest.approx((50.0, 25.0))


def test_same_hole_passes_on_thinner_sheet(run):
    doc, msp = plate(100, 50)
    msp.add_circle((50, 25), 0.75, dxfattribs={"layer": "CUT_HOLES"})
    assert status(run(doc, thickness=1.5), "min_hole_diameter") == "PASS"     # 1.5 >= 1.0 x 1.5


def test_hole_exactly_at_limit_passes(run):
    doc, msp = plate(100, 50)
    msp.add_circle((50, 25), 1.5, dxfattribs={"layer": "CUT_HOLES"})          # d = 3.0 = 1.0 x t
    assert status(run(doc, thickness=3.0), "min_hole_diameter") == "PASS"


def test_min_hole_factor_is_configurable(run):
    doc, msp = plate(100, 50)
    msp.add_circle((50, 25), 2.0, dxfattribs={"layer": "CUT_HOLES"})          # d = 4.0
    assert status(run(doc, thickness=3.0, min_hole_factor=1.0), "min_hole_diameter") == "PASS"
    assert status(run(doc, thickness=3.0, min_hole_factor=1.5), "min_hole_diameter") == "FAIL"


def test_narrow_slot_uses_its_width(run):
    doc, msp = plate(100, 50)
    msp.add_lwpolyline([(30, 24, 0), (70, 24, 0), (70, 26, 0), (30, 26, 0)], format="xyb", close=True,
                       dxfattribs={"layer": "CUT_HOLES"})                     # 40 x 2 mm slit
    c = check(run(doc, thickness=3.0), "min_hole_diameter")
    assert c.status == "FAIL" and c.details["smallest_mm"] == pytest.approx(2.0, abs=0.01)


def test_hole_to_edge_web(run):
    doc, msp = plate(100, 50)
    msp.add_circle((6, 25), 4, dxfattribs={"layer": "CUT_HOLES"})            # web = 6 - 4 = 2 mm on the left edge
    an = run(doc, thickness=3.0)
    c = check(an, "hole_edge_web")
    assert c.status == "FAIL"
    assert c.details["smallest_mm"] == pytest.approx(2.0, abs=1e-3)
    assert status(run(doc, thickness=2.0), "hole_edge_web") == "PASS"       # 2 mm >= 1.0 x 2 mm


def test_hole_to_edge_web_on_rounded_corner(run):
    from conftest import rounded_rect
    doc = new_doc()
    rounded_rect(doc.modelspace(), 100, 60, 10)
    doc.modelspace().add_circle((10, 10), 3, dxfattribs={"layer": "CUT_HOLES"})   # centred in the corner arc
    c = check(run(doc, thickness=3.0), "hole_edge_web")
    assert c.status == "PASS" and c.details["smallest_mm"] == pytest.approx(7.0, abs=0.01)    # 10 - 3


def test_hole_to_hole_spacing(run):
    doc, msp = plate(100, 50)
    msp.add_circle((40, 25), 5, dxfattribs={"layer": "CUT_HOLES"})
    msp.add_circle((51, 25), 5, dxfattribs={"layer": "CUT_HOLES"})           # web 11 - 10 = 1 mm
    c = check(run(doc, thickness=3.0), "hole_spacing")
    assert c.status == "FAIL"
    assert c.details["smallest_mm"] == pytest.approx(1.0, abs=1e-3)
    assert c.details["violations"][0]["holes"] == [1, 2]


def test_hole_spacing_pass_and_distant_holes(run):
    doc, msp = plate(100, 50)
    msp.add_circle((25, 25), 5, dxfattribs={"layer": "CUT_HOLES"})
    msp.add_circle((75, 25), 5, dxfattribs={"layer": "CUT_HOLES"})
    assert status(run(doc, thickness=3.0), "hole_spacing") == "PASS"
    doc2, msp2 = plate(100, 50)
    msp2.add_circle((40, 25), 5, dxfattribs={"layer": "CUT_HOLES"})
    msp2.add_circle((55, 25), 5, dxfattribs={"layer": "CUT_HOLES"})          # 5 mm web >= 3 mm
    assert check(run(doc2, thickness=3.0), "hole_spacing").details["smallest_mm"] == pytest.approx(5.0, abs=1e-3)


def test_hole_vs_slot_spacing(run):
    doc, msp = plate(120, 60)
    msp.add_lwpolyline([(30, 20, 0), (60, 20, 1), (60, 40, 0), (30, 40, 1)], format="xyb", close=True,
                       dxfattribs={"layer": "CUT_HOLES"})                    # slot x 20..70, y 20..40
    msp.add_circle((73, 30), 2.5, dxfattribs={"layer": "CUT_HOLES"})         # centre 73 -> 3 - 2.5 = 0.5 mm web
    c = check(run(doc, thickness=3.0), "hole_spacing")
    assert c.status == "FAIL" and c.details["smallest_mm"] == pytest.approx(0.5, abs=0.02)


def test_dfm_fails_make_the_overall_verdict_fail(run):
    doc, msp = plate(100, 50)
    msp.add_circle((50, 25), 0.5, dxfattribs={"layer": "CUT_HOLES"})
    an = run(doc)
    assert an.report["summary"]["status"] == "FAIL"
    assert an.report["summary"]["fail"] == 1
    assert [d["check"] for d in an.report["defects"]] == ["min_hole_diameter"]
