from math import pi
from pathlib import Path
from tempfile import TemporaryDirectory

import ezdxf
import pytest
from hypothesis import given, settings, strategies as st

from dxf_qa.analyze import analyze
from dxf_qa.config import Config


@settings(max_examples=14, derandomize=True, deadline=None)
@given(st.integers(50, 300), st.integers(50, 300), st.integers(2, 8))
def test_plate_with_through_hole_and_undersize_control(w, h, t):
    doc = ezdxf.new(units=4)
    space = doc.modelspace()
    space.add_lwpolyline([(0, 0), (w, 0), (w, h), (0, h)], close=True,
                         dxfattribs={"layer": "CUT_OUTER"})
    hole = space.add_circle((w / 2, h / 2), t, dxfattribs={"layer": "CUT_HOLES"})
    with TemporaryDirectory() as folder:
        path = str(Path(folder) / "plate.dxf")
        for diameter in (2 * t, t, t - 1):
            hole.dxf.radius = diameter / 2
            doc.saveas(path)
            result = analyze(path, Config(thickness=t))
            expected = "FAIL" if diameter < t else "PASS"
            assert result.report["summary"]["status"] == expected
            assert {c.id: c.status for c in result.checks}["min_hole_diameter"] == expected
            m = result.metrics
            area = w * h - pi * (diameter / 2) ** 2
            length = 2 * (w + h) + pi * diameter
            assert m["pierce_count"] == 2
            assert m["cut_length_mm"] == pytest.approx(length, abs=0.00051)
            assert m["cut_length_m"] == pytest.approx(length / 1000, abs=0.000051)
            assert m["net_part_area_mm2"] == pytest.approx(area, abs=0.00051)
            assert m["net_part_mass_kg"] == pytest.approx(area * t * 7.85e-6, abs=0.000051)
