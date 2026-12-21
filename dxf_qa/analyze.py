"""Orchestration: DXF file -> structured QA result (checks + shop-floor metrics)."""
from __future__ import annotations

import os
from dataclasses import dataclass

from . import __version__
from .checks import FAIL, PASS, WARN, Check, compute_holes, run_checks
from .config import INSUNITS_NAMES, Config
from .extract import Extraction, extract, load_document
from .model import union_bbox
from .topology import Duplicates, Topology, build_topology, find_duplicates


@dataclass
class Analysis:
    path: str
    cfg: Config
    ext: Extraction
    dups: Duplicates
    topo: Topology
    holes: list
    checks: list
    metrics: dict
    report: dict


def _r(v, n=4):
    return None if v is None else round(float(v), n)


def compute_metrics(ext: Extraction, dups: Duplicates, topo: Topology, holes: list, cfg: Config) -> dict:
    segs = [s for s in ext.cut_segs() if s.length >= cfg.zero_tol and s.idx not in dups.drop_segs]
    circs = [c for c in ext.cut_circles() if c.length >= cfg.zero_tol and c.idx not in dups.drop_circles]
    boxes = [s.bbox() for s in segs] + [(c.center[0] - c.r, c.center[1] - c.r, c.center[0] + c.r, c.center[1] + c.r)
                                        for c in circs]
    bb = union_bbox(boxes)
    cut_len = sum(s.length for s in segs) + sum(c.length for c in circs)
    real = topo.real_loops
    pierces = len(real)
    tops = [lp for lp in real if lp.depth == 0]
    outer_closed = bool(tops) and not topo.uncontained

    m: dict = {"thickness_mm": cfg.thickness, "material": cfg.material, "density_g_cm3": cfg.rho,
               "outer_closed": outer_closed}
    if bb:
        w, h = bb[2] - bb[0], bb[3] - bb[1]
        m["bbox"] = {"min_x": _r(bb[0]), "min_y": _r(bb[1]), "max_x": _r(bb[2]), "max_y": _r(bb[3]),
                     "width_mm": _r(w), "height_mm": _r(h)}
        m["gross_blank_area_mm2"] = _r(w * h, 3)
        m["gross_blank_mass_kg"] = _r(w * h * cfg.thickness * cfg.rho / 1e6, 4)
    else:
        w = h = 0.0
        m["bbox"] = None
        m["gross_blank_area_mm2"] = m["gross_blank_mass_kg"] = None
    m["cut_length_mm"] = _r(cut_len, 3)
    m["cut_length_m"] = _r(cut_len / 1000.0, 4)
    m["pierce_count"] = pierces
    m["double_burn_length_mm"] = _r(dups.double_burn_length, 3)
    m["hole_count"] = len(holes)

    if outer_closed:
        outer = sum(lp.area for lp in tops)
        hole_area = sum(lp.area for lp in real if lp.depth % 2 == 1)
        island = sum(lp.area for lp in real if lp.depth >= 2 and lp.depth % 2 == 0)
        net = outer - hole_area + island
        m["outer_area_mm2"] = _r(outer, 3)
        m["holes_area_mm2"] = _r(hole_area, 3)
        m["net_part_area_mm2"] = _r(net, 3)
        m["utilization_pct"] = _r(100.0 * net / (w * h), 2) if w * h > 0 else None
        m["net_part_mass_kg"] = _r(net * cfg.thickness * cfg.rho / 1e6, 4)
        m["outer_perimeter_mm"] = _r(sum(lp.length for lp in tops), 3)
    else:
        for k in ("outer_area_mm2", "holes_area_mm2", "net_part_area_mm2", "utilization_pct",
                  "net_part_mass_kg", "outer_perimeter_mm"):
            m[k] = None
    bend = ext.bend_segs()
    m["bend_line_count"] = len(bend)
    m["bend_line_length_mm"] = _r(sum(s.length for s in bend), 3)
    if cfg.cut_speed:
        minutes = cut_len / cfg.cut_speed + pierces * cfg.pierce_time / 60.0
        m["est_cut_time_min"] = _r(minutes, 2)
        m["est_machine_cost"] = _r(minutes / 60.0 * cfg.machine_rate, 2) if cfg.machine_rate else None
    return m


def _hole_rows(holes):
    return [{"id": h["id"], "shape": h["shape"], "x": _r(h["cx"]), "y": _r(h["cy"]),
             "size_mm": _r(h["size"]), "web_to_edge_mm": _r(h["web_edge"]), "layer": h["loop"].layer}
            for h in holes]


def overall(checks) -> str:
    st = {c.status for c in checks}
    return FAIL if FAIL in st else (WARN if WARN in st else PASS)


def _headline(status, checks, m):
    bad = [c.title for c in checks if c.status == FAIL]
    warn = [c.title for c in checks if c.status == WARN]
    if status == PASS:
        return "Ready for the laser: all checks passed."
    if status == WARN:
        return "Usable, review first: " + "; ".join(warn) + "."
    return "Do not cut: " + "; ".join(bad) + "."


def analyze(path: str, cfg: Config | None = None) -> Analysis:
    cfg = cfg or Config()
    doc = load_document(path)
    ext = extract(doc, cfg)
    dups = find_duplicates(ext, cfg)
    topo = build_topology(ext, dups, cfg)
    holes = compute_holes(topo, cfg)
    checks = run_checks(ext, dups, topo, holes, cfg)
    metrics = compute_metrics(ext, dups, topo, holes, cfg)
    status = overall(checks)

    defects = []
    for c in checks:
        if c.status in (FAIL, WARN):
            for loc in c.locations:
                defects.append({"check": c.id, "status": c.status, **loc})
    for i, d in enumerate(defects, 1):
        d["n"] = i

    report = {
        "tool": {"name": "dxf-laser-qa-verifier", "version": __version__},
        "input": {"file": os.path.basename(path), "dxf_version": ext.dxfversion,
                  "insunits": ext.insunits, "insunits_name": INSUNITS_NAMES.get(ext.insunits, "other")},
        "parameters": {"thickness_mm": cfg.thickness, "material": cfg.material, "density_g_cm3": cfg.rho,
                       "stitch_tolerance_mm": cfg.tol, "zero_length_mm": cfg.zero_tol,
                       "min_hole_diameter_mm": round(cfg.min_hole_d, 4), "min_web_mm": round(cfg.min_web, 4),
                       "expected_units": cfg.expect_units},
        "summary": {"status": status,
                    "pass": sum(c.status == PASS for c in checks),
                    "warn": sum(c.status == WARN for c in checks),
                    "fail": sum(c.status == FAIL for c in checks),
                    "checks": len(checks),
                    "headline": _headline(status, checks, metrics)},
        "checks": [{"id": c.id, "title": c.title, "status": c.status, "message": c.message,
                    "details": c.details, "locations": c.locations} for c in checks],
        "metrics": metrics,
        "holes": _hole_rows(holes),
        "defects": defects,
    }
    return Analysis(path, cfg, ext, dups, topo, holes, checks, metrics, report)
