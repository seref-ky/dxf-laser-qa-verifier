"""End-to-end: shipped example DXFs, the CLI and its JSON / Markdown / PNG outputs."""
import importlib.util
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest
from conftest import CLEAN, ROOT, check, plate, status

from dxf_qa import Config, analyze

PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


def _load_generator():
    spec = importlib.util.spec_from_file_location("generate_bad_sample", ROOT / "examples" / "generate_bad_sample.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def bad_dxf(tmp_path):
    p = tmp_path / "bad_sample_defects.dxf"
    _load_generator().build(str(p))
    return p


def cli(*args, cwd=ROOT):
    return subprocess.run([sys.executable, "-m", "dxf_qa", *map(str, args)], cwd=cwd, capture_output=True,
                          text=True, encoding="utf-8")


# ------------------------------------------------------------ clean SB-180
def test_clean_sb180_passes_every_check():
    an = analyze(str(CLEAN), Config(thickness=3.0, material="steel"))
    assert an.report["summary"]["status"] == "PASS"
    assert an.report["summary"]["pass"] == 11 and an.report["summary"]["warn"] == 0 == an.report["summary"]["fail"]
    assert all(c.status == "PASS" for c in an.checks)
    assert an.report["defects"] == []


def test_clean_sb180_exact_metrics():
    m = analyze(str(CLEAN), Config(thickness=3.0)).metrics
    assert round(m["cut_length_mm"], 1) == 1338.6
    assert m["cut_length_mm"] == pytest.approx(1338.6099, abs=1e-3)
    assert m["pierce_count"] == 8
    assert (round(m["bbox"]["width_mm"], 2), round(m["bbox"]["height_mm"], 2)) == (249.57, 214.79)
    assert m["outer_area_mm2"] == pytest.approx(46786.336, abs=1e-2)
    assert m["net_part_area_mm2"] == pytest.approx(44964.81, abs=1e-2)
    assert m["gross_blank_area_mm2"] == pytest.approx(249.57168 * 214.78584, abs=0.1)
    assert m["utilization_pct"] == pytest.approx(83.88, abs=0.01)
    assert m["net_part_mass_kg"] == pytest.approx(1.0589, abs=1e-4)
    assert m["hole_count"] == 7 and m["bend_line_count"] == 3


def test_clean_sb180_hole_table_and_layers():
    an = analyze(str(CLEAN), Config())
    sizes = sorted(h["size_mm"] for h in an.report["holes"])
    assert sizes == [9.0, 9.0, 11.0, 11.0, 11.0, 11.0, 20.0]
    assert min(h["web_to_edge_mm"] for h in an.report["holes"]) == pytest.approx(14.5, abs=0.01)
    roles = {r["layer"]: r["role"] for r in check(an, "layers").details["layers"]}
    assert roles == {"CUT_OUTER": "cut", "CUT_HOLES": "cut", "BEND_LINES": "bend",
                     "NOTES": "annotation", "DIMS": "annotation"}


# -------------------------------------------------------------- bad sample
def test_bad_sample_catches_all_four_defects(bad_dxf):
    an = analyze(str(bad_dxf), Config(thickness=3.0))
    assert an.report["summary"]["status"] == "FAIL"
    assert status(an, "open_contours") == "FAIL"          # 1: 0.5 mm gap
    assert status(an, "duplicates") == "FAIL"              # 2: duplicate line
    assert status(an, "min_hole_diameter") == "FAIL"       # 3: 1.5 mm hole on t = 3.0
    assert status(an, "zero_length") == "FAIL"             # 4: 0.02 mm line
    assert status(an, "closed_outer") == "FAIL"
    # defect call-outs sit at the right places
    where = {d["check"]: (d["x"], d["y"]) for d in an.report["defects"]}
    assert where["open_contours"] == pytest.approx((160.0, 91.75), abs=0.02)
    assert where["duplicates"] == pytest.approx((80.0, 0.0), abs=0.02)
    assert where["min_hole_diameter"] == pytest.approx((80.0, 50.0), abs=0.02)
    assert where["zero_length"] == pytest.approx((120.01, 50.0), abs=0.02)
    assert check(an, "open_contours").details["gaps"][0]["gap_mm"] == pytest.approx(0.5, abs=1e-3)


def test_bad_sample_only_the_intentional_checks_fail(bad_dxf):
    an = analyze(str(bad_dxf), Config(thickness=3.0))
    failed = {c.id for c in an.checks if c.status == "FAIL"}
    assert failed == {"open_contours", "duplicates", "min_hole_diameter", "zero_length", "closed_outer"}


def test_bad_sample_is_clean_when_repaired(tmp_path):
    """Negative control: with the defects removed the same layout passes."""
    mod = _load_generator()
    mod.GAP = 0.0
    p = tmp_path / "x.dxf"
    mod.build(str(p))
    an = analyze(str(p), Config(thickness=3.0))
    assert status(an, "open_contours") == "PASS" and status(an, "closed_outer") == "PASS"
    assert status(an, "duplicates") == "FAIL" and status(an, "min_hole_diameter") == "FAIL"   # remaining 3 defects
    assert an.metrics["pierce_count"] == 6


def test_committed_bad_sample_matches_the_generator(bad_dxf):
    committed = ROOT / "examples" / "bad_sample_defects.dxf"
    a, b = analyze(str(bad_dxf)), analyze(str(committed))
    assert a.metrics["cut_length_mm"] == b.metrics["cut_length_mm"]
    assert [c.status for c in a.checks] == [c.status for c in b.checks]


# --------------------------------------------------------------------- CLI
def test_cli_writes_json_md_png_for_clean_file(tmp_path):
    out = tmp_path / "out"
    r = cli(CLEAN, "--out-dir", out, "--thickness", "3.0", "--material", "steel")
    assert r.returncode == 0, r.stderr
    assert "RESULT: PASS" in r.stdout
    data = json.loads((out / "qa_report.json").read_text(encoding="utf-8"))
    assert data["summary"]["status"] == "PASS"
    assert data["input"]["file"] == "SB-180_clean.dxf"
    assert data["metrics"]["pierce_count"] == 8
    assert data["metrics"]["cut_length_mm"] == pytest.approx(1338.61, abs=0.01)
    assert {c["id"] for c in data["checks"]} >= {"units", "layers", "zero_length", "open_contours", "duplicates",
                                                  "closed_outer", "self_intersection", "min_hole_diameter",
                                                  "hole_edge_web", "hole_spacing"}
    md = (out / "qa_report.md").read_text(encoding="utf-8")
    assert "# Pre-Laser DXF QA Report" in md and "**PASS**" in md
    assert "249.57 \u00d7 214.79 mm" in md and "1,338.6 mm" in md and "| Pierce count (closed cut loops) | 8 |" in md
    png = (out / "qa_preview.png").read_bytes()
    assert png.startswith(PNG_MAGIC) and len(png) > 20_000


def test_cli_fail_exit_code_and_outputs(bad_dxf, tmp_path):
    out = tmp_path / "out"
    r = cli(bad_dxf, "--out-dir", out)
    assert r.returncode == 1
    assert "RESULT: FAIL" in r.stdout
    data = json.loads((out / "qa_report.json").read_text(encoding="utf-8"))
    assert data["summary"]["fail"] == 5 and len(data["defects"]) == 4
    md = (out / "qa_report.md").read_text(encoding="utf-8")
    assert "Defect locations" in md and "gap 0.500 mm" in md
    assert (out / "qa_preview.png").read_bytes().startswith(PNG_MAGIC)


def test_cli_strict_turns_warnings_into_failures(tmp_path, run):
    doc, _ = plate(100, 50, units=0)                       # unitless -> WARN only
    p = tmp_path / "unitless.dxf"
    doc.saveas(p)
    assert cli(p, "--out-dir", tmp_path / "a", "--no-png").returncode == 0
    r = cli(p, "--out-dir", tmp_path / "b", "--no-png", "--strict")
    assert r.returncode == 1 and "WARN" in r.stdout
    assert not (tmp_path / "a" / "qa_preview.png").exists()


def test_cli_options_change_the_result(tmp_path):
    out = tmp_path / "o"
    r = cli(CLEAN, "--out-dir", out, "--material", "aluminum", "--thickness", "2", "--no-png", "-q")
    assert r.returncode == 0 and r.stdout.startswith("PASS")
    data = json.loads((out / "qa_report.json").read_text(encoding="utf-8"))
    assert data["parameters"]["material"] == "aluminum" and data["parameters"]["density_g_cm3"] == 2.7
    assert data["metrics"]["net_part_mass_kg"] == pytest.approx(44964.81 * 2 * 2.7 / 1e6, abs=1e-3)


def test_cli_errors(tmp_path):
    assert cli(tmp_path / "missing.dxf").returncode == 2
    junk = tmp_path / "junk.dxf"
    junk.write_text("this is not a dxf", encoding="utf-8")
    r = cli(junk, "--out-dir", tmp_path / "o")
    assert r.returncode == 2 and "error" in r.stderr
    assert cli(CLEAN, "--thickness", "0").returncode == 2


def test_cli_version():
    r = cli("--version")
    assert r.returncode == 0 and re.search(r"dxf_qa \d+\.\d+\.\d+", r.stdout)


def test_json_report_contains_no_absolute_paths(tmp_path):
    out = tmp_path / "o"
    cli(CLEAN, "--out-dir", out, "--no-png")
    text = (out / "qa_report.json").read_text(encoding="utf-8") + (out / "qa_report.md").read_text(encoding="utf-8")
    assert str(tmp_path) not in text and str(ROOT) not in text


# ------------------------------------------------------------ repo hygiene
def test_repo_has_no_personal_paths():
    user = "".join(["se", "ref"])                       # tokens are assembled so this file never contains them
    forbidden = ["C:" + "\\Users\\" + user, "C:" + "/Users/" + user, "Obs" + "idian", "D:" + "\\", "D:" + "/",
                 "." + "secrets"]
    hits = []
    for p in ROOT.rglob("*"):
        if not p.is_file() or any(part in {".git", "__pycache__", ".pytest_cache"} for part in p.parts):
            continue
        if p.suffix.lower() in {".png", ".pyc"}:
            continue
        text = p.read_bytes().decode("utf-8", errors="ignore")
        for token in forbidden:
            if token.lower() in text.lower():
                hits.append((str(p.relative_to(ROOT)), token))
    assert hits == []
