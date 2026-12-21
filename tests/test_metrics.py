"""Cut length, pierce, area and mass math on hand-computable geometry."""
import math

import pytest
from conftest import new_doc, plate, rect_lines, rounded_rect, status


def test_cut_length_pierces_area_and_mass_with_circle_hole(run):
    doc, msp = plate(100, 50)
    msp.add_circle((50, 25), 10, dxfattribs={"layer": "CUT_HOLES"})
    an = run(doc, thickness=3.0, material="steel")
    m = an.metrics
    assert m["cut_length_mm"] == pytest.approx(2 * (100 + 50) + 2 * math.pi * 10, abs=1e-3)
    assert m["cut_length_m"] == pytest.approx(m["cut_length_mm"] / 1000, abs=1e-4)
    assert m["pierce_count"] == 2
    assert m["gross_blank_area_mm2"] == pytest.approx(5000.0, abs=1e-3)
    assert m["net_part_area_mm2"] == pytest.approx(5000 - math.pi * 100, abs=1e-3)
    assert m["utilization_pct"] == pytest.approx(100 * (5000 - math.pi * 100) / 5000, abs=0.01)
    assert m["net_part_mass_kg"] == pytest.approx((5000 - math.pi * 100) * 3 * 7.85 / 1e6, abs=1e-4)
    assert m["bbox"]["width_mm"] == pytest.approx(100.0)
    assert m["bbox"]["height_mm"] == pytest.approx(50.0)


@pytest.mark.parametrize("material,rho", [("steel", 7.85), ("stainless", 7.93), ("aluminum", 2.70)])
def test_mass_uses_material_density_and_thickness(run, material, rho):
    doc, _ = plate(100, 50)
    an = run(doc, thickness=2.5, material=material)
    assert an.metrics["density_g_cm3"] == rho
    assert an.metrics["net_part_mass_kg"] == pytest.approx(5000 * 2.5 * rho / 1e6, abs=1e-4)
    assert an.metrics["gross_blank_mass_kg"] == pytest.approx(5000 * 2.5 * rho / 1e6, abs=1e-4)


def test_density_override(run):
    doc, _ = plate(100, 50)
    an = run(doc, thickness=1.0, density=8.0)
    assert an.metrics["net_part_mass_kg"] == pytest.approx(5000 * 1.0 * 8.0 / 1e6, abs=1e-4)


def test_rounded_rectangle_from_lines_and_arcs_is_exact(run):
    w, h, r = 100.0, 60.0, 10.0
    doc = new_doc()
    rounded_rect(doc.modelspace(), w, h, r)
    an = run(doc)
    assert an.metrics["cut_length_mm"] == pytest.approx(2 * (w - 2 * r) + 2 * (h - 2 * r) + 2 * math.pi * r, abs=1e-3)
    assert an.metrics["net_part_area_mm2"] == pytest.approx(w * h - (4 - math.pi) * r * r, abs=1e-3)
    assert an.metrics["pierce_count"] == 1
    assert an.metrics["bbox"]["width_mm"] == pytest.approx(w, abs=1e-3)


def test_closed_lwpolyline_and_stitched_lines_give_same_metrics(run):
    d1, _ = plate(80, 40)
    d2 = new_doc()
    d2.modelspace().add_lwpolyline([(0, 0), (80, 0), (80, 40), (0, 40)], close=True, dxfattribs={"layer": "CUT_OUTER"})
    a1, a2 = run(d1), run(d2)
    for k in ("cut_length_mm", "net_part_area_mm2", "pierce_count", "net_part_mass_kg"):
        assert a1.metrics[k] == pytest.approx(a2.metrics[k])


def test_slot_with_bulge_arcs(run):
    doc, msp = plate(100, 50)
    msp.add_lwpolyline([(35, 15, 0), (65, 15, 1), (65, 35, 0), (35, 35, 1)], format="xyb", close=True,
                       dxfattribs={"layer": "CUT_HOLES"})
    an = run(doc)
    slot_len = 2 * 30 + 2 * math.pi * 10
    slot_area = 30 * 20 + math.pi * 100
    assert an.metrics["cut_length_mm"] == pytest.approx(300 + slot_len, abs=1e-3)
    assert an.metrics["net_part_area_mm2"] == pytest.approx(5000 - slot_area, abs=1e-3)
    assert an.report["holes"][0]["size_mm"] == pytest.approx(20.0, abs=0.01)
    assert an.report["holes"][0]["shape"] == "slot/other"


def test_clockwise_drawing_direction_gives_positive_area(run):
    doc = new_doc()
    doc.modelspace().add_lwpolyline([(0, 0), (0, 40), (80, 40), (80, 0)], close=True, dxfattribs={"layer": "CUT_OUTER"})
    assert run(doc).metrics["net_part_area_mm2"] == pytest.approx(3200.0)


def test_island_inside_hole_adds_material_back(run):
    doc, msp = plate(100, 100)
    msp.add_circle((50, 50), 30, dxfattribs={"layer": "CUT_HOLES"})
    msp.add_circle((50, 50), 10, dxfattribs={"layer": "CUT_HOLES"})      # island left inside the hole
    an = run(doc)
    assert an.metrics["net_part_area_mm2"] == pytest.approx(10000 - math.pi * 900 + math.pi * 100, abs=1e-3)
    assert an.metrics["pierce_count"] == 3


def test_bend_lines_are_not_cut_length(run):
    doc, msp = plate(100, 50)
    msp.add_line((50, 0), (50, 50), dxfattribs={"layer": "BEND_LINES"})
    an = run(doc)
    assert an.metrics["cut_length_mm"] == pytest.approx(300.0)
    assert an.metrics["bend_line_count"] == 1
    assert an.metrics["bend_line_length_mm"] == pytest.approx(50.0)


def test_optional_time_and_cost_estimate(run):
    doc, msp = plate(100, 50)
    msp.add_circle((50, 25), 10, dxfattribs={"layer": "CUT_HOLES"})
    an = run(doc, cut_speed=1000.0, pierce_time=1.5, machine_rate=120.0)
    length = 300 + 2 * math.pi * 10
    minutes = length / 1000.0 + 2 * 1.5 / 60.0
    assert an.metrics["est_cut_time_min"] == pytest.approx(minutes, abs=0.01)
    assert an.metrics["est_machine_cost"] == pytest.approx(minutes / 60 * 120, abs=0.01)
    assert "est_cut_time_min" not in run(plate(10, 10)[0]).metrics


def test_duplicate_circle_does_not_subtract_area_twice(run):
    doc, msp = plate(100, 50)
    for _ in range(2):
        msp.add_circle((50, 25), 10, dxfattribs={"layer": "CUT_HOLES"})
    an = run(doc)
    assert an.metrics["net_part_area_mm2"] == pytest.approx(5000 - math.pi * 100, abs=1e-3)
    assert an.metrics["pierce_count"] == 2
    assert status(an, "duplicates") == "FAIL"
