"""Open contours, duplicates, zero-length, closed outer, self-intersection, units, layers."""
import pytest
from conftest import check, new_doc, plate, rect_lines, rounded_rect, status


# ------------------------------------------------------------- open contours
def _rect_with_gap(gap):
    doc = new_doc()
    msp = doc.modelspace()
    a = {"layer": "CUT_OUTER"}
    msp.add_line((0, 0), (100, 0), dxfattribs=a)
    msp.add_line((100, 0), (100, 50 - gap), dxfattribs=a)      # right edge stops short
    msp.add_line((100, 50), (0, 50), dxfattribs=a)
    msp.add_line((0, 50), (0, 0), dxfattribs=a)
    return doc


def test_half_millimetre_gap_is_an_open_contour(run):
    an = run(_rect_with_gap(0.5))
    c = check(an, "open_contours")
    assert c.status == "FAIL"
    assert c.details["dangling_endpoints"] == 2
    assert c.details["gaps"][0]["gap_mm"] == pytest.approx(0.5, abs=1e-3)
    x, y = c.locations[0]["x"], c.locations[0]["y"]
    assert (x, y) == pytest.approx((100.0, 49.75), abs=1e-2)
    assert status(an, "closed_outer") == "FAIL"
    assert an.metrics["net_part_area_mm2"] is None and an.metrics["outer_closed"] is False


def test_gap_inside_stitch_tolerance_is_closed(run):
    an = run(_rect_with_gap(0.005))
    assert status(an, "open_contours") == "PASS"
    assert status(an, "closed_outer") == "PASS"
    assert an.metrics["pierce_count"] == 1


def test_stitch_tolerance_is_configurable(run):
    assert status(run(_rect_with_gap(0.05), tol=0.01), "open_contours") == "FAIL"
    assert status(run(_rect_with_gap(0.05), tol=0.1), "open_contours") == "PASS"


def test_lines_arcs_and_open_polylines_stitch_into_one_loop(run):
    doc = new_doc()
    msp = doc.modelspace()
    a = {"layer": "CUT_OUTER"}
    msp.add_lwpolyline([(10, 0), (90, 0)], dxfattribs=a)          # open 2-vertex polylines
    msp.add_arc((90, 10), 10, 270, 360, dxfattribs=a)
    msp.add_line((100, 10), (100, 40), dxfattribs=a)
    msp.add_arc((90, 40), 10, 0, 90, dxfattribs=a)
    msp.add_lwpolyline([(90, 50), (10, 50)], dxfattribs=a)
    msp.add_arc((10, 40), 10, 90, 180, dxfattribs=a)
    msp.add_line((0, 40), (0, 10), dxfattribs=a)
    msp.add_arc((10, 10), 10, 180, 270, dxfattribs=a)
    an = run(doc)
    assert status(an, "open_contours") == "PASS"
    assert an.metrics["pierce_count"] == 1 and an.metrics["outer_closed"]


def test_reversed_segment_direction_still_stitches(run):
    doc = new_doc()
    msp = doc.modelspace()
    a = {"layer": "CUT_OUTER"}
    msp.add_line((0, 0), (100, 0), dxfattribs=a)
    msp.add_line((100, 50), (100, 0), dxfattribs=a)               # drawn backwards
    msp.add_line((100, 50), (0, 50), dxfattribs=a)
    msp.add_line((0, 0), (0, 50), dxfattribs=a)                   # drawn backwards
    assert status(run(doc), "open_contours") == "PASS"


def test_stray_dangling_line_is_reported(run):
    doc, msp = plate(100, 50)
    msp.add_line((20, 20), (40, 20), dxfattribs={"layer": "CUT_HOLES"})
    an = run(doc)
    c = check(an, "open_contours")
    assert c.status == "FAIL"
    assert c.details["dangling_endpoints"] == 2
    assert len(c.details["isolated_ends"]) == 2          # a stray line is not a "gap"


def test_shared_divider_edge_is_a_branch_warning_not_an_open_contour(run):
    doc = new_doc()
    msp = doc.modelspace()
    a = {"layer": "CUT_OUTER"}
    msp.add_line((0, 0), (50, 0), dxfattribs=a)
    msp.add_line((50, 0), (100, 0), dxfattribs=a)
    msp.add_line((100, 0), (100, 50), dxfattribs=a)
    msp.add_line((100, 50), (50, 50), dxfattribs=a)
    msp.add_line((50, 50), (0, 50), dxfattribs=a)
    msp.add_line((0, 50), (0, 0), dxfattribs=a)
    msp.add_line((50, 0), (50, 50), dxfattribs=a)                 # divider shared by two cells
    an = run(doc)
    c = check(an, "open_contours")
    assert c.status == "WARN" and c.details["junctions"] == 2 and c.details["dangling_endpoints"] == 0
    assert an.metrics["net_part_area_mm2"] == pytest.approx(5000.0, abs=1e-3)
    assert an.metrics["cut_length_mm"] == pytest.approx(350.0, abs=1e-3)


# ------------------------------------------------------------------ duplicates
def test_identical_reversed_line_is_a_duplicate(run):
    doc, msp = plate(100, 50)
    msp.add_line((100, 0), (0, 0), dxfattribs={"layer": "CUT_OUTER"})
    an = run(doc)
    c = check(an, "duplicates")
    assert c.status == "FAIL"
    assert c.details["issues"][0]["kind"] == "duplicate"
    assert c.details["double_burn_length_mm"] == pytest.approx(100.0)
    # the contour must still count as one clean closed loop
    assert status(an, "open_contours") == "PASS" and an.metrics["pierce_count"] == 1
    assert an.metrics["cut_length_mm"] == pytest.approx(300.0)


def test_partial_collinear_overlap_is_flagged(run):
    doc, msp = plate(100, 50)
    msp.add_line((40, 0), (70, 0), dxfattribs={"layer": "CUT_OUTER"})
    c = check(run(doc), "duplicates")
    assert c.status == "FAIL"
    assert c.details["issues"][0]["kind"] == "overlap"
    assert c.details["issues"][0]["overlap_mm"] == pytest.approx(30.0, abs=1e-3)


def test_end_to_end_collinear_lines_are_not_duplicates(run):
    doc = new_doc()
    msp = doc.modelspace()
    a = {"layer": "CUT_OUTER"}
    msp.add_line((0, 0), (50, 0), dxfattribs=a)
    msp.add_line((50, 0), (100, 0), dxfattribs=a)                 # shares only an end point
    msp.add_line((100, 0), (100, 50), dxfattribs=a)
    msp.add_line((100, 50), (0, 50), dxfattribs=a)
    msp.add_line((0, 50), (0, 0), dxfattribs=a)
    assert status(run(doc), "duplicates") == "PASS"


def test_parallel_lines_close_together_are_not_duplicates(run):
    doc, msp = plate(100, 50)
    msp.add_line((10, 0.5), (90, 0.5), dxfattribs={"layer": "CUT_HOLES"})
    assert status(run(doc), "duplicates") == "PASS"


def test_duplicate_circles_and_arcs(run):
    doc, msp = plate(100, 50)
    msp.add_circle((30, 25), 5, dxfattribs={"layer": "CUT_HOLES"})
    msp.add_circle((30.004, 25), 5, dxfattribs={"layer": "CUT_HOLES"})      # within 0.01 mm
    msp.add_circle((70, 25), 5, dxfattribs={"layer": "CUT_HOLES"})          # not a duplicate
    an = run(doc)
    issues = check(an, "duplicates").details["issues"]
    assert len(issues) == 1 and issues[0]["types"] == ["CIRCLE", "CIRCLE"]

    doc2 = new_doc()
    rounded_rect(doc2.modelspace(), 100, 50, 10)
    doc2.modelspace().add_arc((90, 10), 10, 270, 360, dxfattribs={"layer": "CUT_OUTER"})
    assert check(run(doc2), "duplicates").details["issues"][0]["types"] == ["ARC", "ARC"]


def test_line_duplicated_inside_polyline_is_found(run):
    doc = new_doc()
    msp = doc.modelspace()
    msp.add_lwpolyline([(0, 0), (100, 0), (100, 50), (0, 50)], close=True, dxfattribs={"layer": "CUT_OUTER"})
    msp.add_line((0, 0), (100, 0), dxfattribs={"layer": "CUT_OUTER"})
    assert status(run(doc), "duplicates") == "FAIL"


# ------------------------------------------------------------- zero length
def test_zero_length_line_and_circle(run):
    doc, msp = plate(100, 50)
    msp.add_line((50, 25), (50.02, 25), dxfattribs={"layer": "CUT_HOLES"})
    msp.add_circle((20, 20), 0.005, dxfattribs={"layer": "CUT_HOLES"})
    an = run(doc)
    c = check(an, "zero_length")
    assert c.status == "FAIL" and len(c.details["entities"]) == 2
    assert an.metrics["pierce_count"] == 1                # degenerate entities never count as pierces
    assert an.metrics["cut_length_mm"] == pytest.approx(300.0)
    assert status(an, "open_contours") == "PASS"          # ...and never as open ends


def test_zero_length_threshold_is_exclusive(run):
    doc, msp = plate(100, 50)
    msp.add_line((50, 25), (50.06, 25), dxfattribs={"layer": "CUT_HOLES"})      # 0.06 mm: not degenerate
    assert status(run(doc), "zero_length") == "PASS"


def test_zero_length_segment_inside_polyline(run):
    doc = new_doc()
    doc.modelspace().add_lwpolyline([(0, 0), (100, 0), (100, 0.01), (100, 50), (0, 50)], close=True,
                                    dxfattribs={"layer": "CUT_OUTER"})
    assert status(run(doc), "zero_length") == "FAIL"


# ------------------------------------------------------- self-intersection
def test_bowtie_lwpolyline_self_intersects(run):
    doc = new_doc()
    doc.modelspace().add_lwpolyline([(0, 0), (100, 50), (100, 0), (0, 50)], close=True,
                                    dxfattribs={"layer": "CUT_OUTER"})
    c = check(run(doc), "self_intersection")
    assert c.status == "FAIL"
    assert c.locations[0]["x"] == pytest.approx(50.0, abs=0.01)
    assert c.locations[0]["y"] == pytest.approx(25.0, abs=0.01)


def test_simple_polygons_do_not_self_intersect(run):
    doc = new_doc()
    doc.modelspace().add_lwpolyline([(0, 0), (100, 0), (100, 20), (60, 20), (60, 50), (0, 50)], close=True,
                                    dxfattribs={"layer": "CUT_OUTER"})              # L-shape
    assert status(run(doc), "self_intersection") == "PASS"


def test_hole_crossing_the_outer_edge_is_flagged(run):
    doc, msp = plate(100, 50)
    msp.add_circle((98, 25), 8, dxfattribs={"layer": "CUT_HOLES"})
    assert status(run(doc), "contour_crossings") == "FAIL"


# ------------------------------------------------------------- closed outer
def test_no_closed_loop_fails_outer_check(run):
    doc = new_doc()
    doc.modelspace().add_line((0, 0), (100, 0), dxfattribs={"layer": "CUT_OUTER"})
    assert status(run(doc), "closed_outer") == "FAIL"


def test_two_separate_outer_contours_warn(run):
    doc, msp = plate(40, 40)
    rect_lines(msp, 100, 0, 140, 40)
    an = run(doc)
    assert status(an, "closed_outer") == "WARN"
    assert an.metrics["pierce_count"] == 2
    assert an.metrics["net_part_area_mm2"] == pytest.approx(3200.0)


# --------------------------------------------------------------------- units
@pytest.mark.parametrize("code,expected", [(4, "PASS"), (0, "WARN"), (1, "WARN"), (5, "WARN"), (6, "WARN")])
def test_units_check(run, code, expected):
    doc, _ = plate(100, 50, units=code)
    an = run(doc)
    assert status(an, "units") == expected
    assert an.report["input"]["insunits"] == code


# -------------------------------------------------------------------- layers
def test_layer_roles_and_counts(run):
    doc, msp = plate(100, 50)
    msp.add_circle((50, 25), 5, dxfattribs={"layer": "CUT_HOLES"})
    msp.add_line((50, 0), (50, 50), dxfattribs={"layer": "BEND_LINES"})
    msp.add_text("note", dxfattribs={"layer": "NOTES"})
    an = run(doc)
    c = check(an, "layers")
    assert c.status == "PASS"
    rows = {r["layer"]: r for r in c.details["layers"]}
    assert rows["CUT_OUTER"]["role"] == "cut" and rows["CUT_OUTER"]["entities"] == {"LINE": 4}
    assert rows["CUT_OUTER"]["hint"] == "outer contour"
    assert rows["CUT_HOLES"]["entities"] == {"CIRCLE": 1}
    assert rows["BEND_LINES"]["role"] == "bend" and rows["NOTES"]["role"] == "annotation"
    assert rows["CUT_HOLES"]["drawn_cut_length_mm"] == pytest.approx(31.416, abs=1e-3)


def test_geometry_on_unclassified_layer_warns_but_is_cut(run):
    doc = new_doc()
    doc.layers.add("STUFF")
    rect_lines(doc.modelspace(), 0, 0, 100, 50, layer="STUFF")
    an = run(doc)
    assert status(an, "layers") == "WARN"
    assert an.metrics["cut_length_mm"] == pytest.approx(300.0)


def test_cut_layers_regex_override(run):
    doc = new_doc()
    doc.layers.add("STUFF")
    rect_lines(doc.modelspace(), 0, 0, 100, 50, layer="STUFF")
    assert status(run(doc, cut_layers="^STUFF$"), "layers") == "PASS"


def test_drawing_with_only_annotations_fails_layer_audit(run):
    doc = new_doc()
    doc.modelspace().add_text("hello", dxfattribs={"layer": "NOTES"})
    an = run(doc)
    assert status(an, "layers") == "FAIL"
    assert an.report["summary"]["status"] == "FAIL"
