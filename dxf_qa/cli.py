"""Command line interface: ``python -m dxf_qa <input.dxf>``."""
from __future__ import annotations

import argparse
import os
import sys

from . import __version__
from .analyze import analyze
from .config import MATERIALS, Config
from .report import write_all


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="dxf_qa",
        description="Pre-laser DXF QA verifier: topology + sheet-metal DFM checks and shop-floor cost metrics.",
        epilog="Exit codes: 0 = PASS/WARN, 1 = FAIL (or WARN with --strict), 2 = usage / unreadable input.")
    p.add_argument("input", help="DXF file to verify")
    p.add_argument("--out-dir", default="qa_out", help="folder for qa_report.json / .md / qa_preview.png "
                                                      "(default: ./qa_out)")
    p.add_argument("--thickness", type=float, default=3.0, help="sheet thickness in mm (default 3.0)")
    p.add_argument("--material", choices=sorted(MATERIALS), default="steel",
                   help="steel 7.85 / stainless 7.93 / aluminum 2.70 g/cm3 (default steel)")
    p.add_argument("--density", type=float, default=None, help="override density in g/cm3")
    p.add_argument("--tol", type=float, default=0.01, help="endpoint stitching tolerance in mm (default 0.01)")
    p.add_argument("--zero-tol", type=float, default=0.05,
                   help="entities shorter than this are degenerate, mm (default 0.05)")
    p.add_argument("--min-hole-factor", type=float, default=1.0,
                   help="minimum hole diameter = factor x thickness (default 1.0)")
    p.add_argument("--min-web-factor", type=float, default=1.0,
                   help="minimum hole-edge and hole-hole web = factor x thickness (default 1.0)")
    p.add_argument("--max-gap", type=float, default=2.0,
                   help="dangling ends closer than this are reported as a gap, mm (default 2.0)")
    p.add_argument("--cut-layers", metavar="REGEX", help="layers that are cut geometry (overrides name heuristics)")
    p.add_argument("--bend-layers", metavar="REGEX", help="layers that hold bend lines")
    p.add_argument("--ignore-layers", metavar="REGEX", help="layers to ignore completely")
    p.add_argument("--cut-speed", type=float, default=None, help="optional: cut speed in mm/min for a time estimate")
    p.add_argument("--pierce-time", type=float, default=0.0, help="optional: seconds per pierce (default 0)")
    p.add_argument("--rate", type=float, default=None, help="optional: machine rate per hour for a cost estimate")
    p.add_argument("--no-png", action="store_true", help="skip the matplotlib preview")
    p.add_argument("--strict", action="store_true", help="exit 1 on WARN as well")
    p.add_argument("-q", "--quiet", action="store_true", help="print only the verdict line")
    p.add_argument("--version", action="version", version=f"dxf_qa {__version__}")
    return p


def _config(a) -> Config:
    return Config(thickness=a.thickness, material=a.material, density=a.density, tol=a.tol, zero_tol=a.zero_tol,
                  min_hole_factor=a.min_hole_factor, min_web_factor=a.min_web_factor, max_gap=a.max_gap,
                  cut_layers=a.cut_layers, bend_layers=a.bend_layers, ignore_layers=a.ignore_layers,
                  cut_speed=a.cut_speed, pierce_time=a.pierce_time, machine_rate=a.rate)


def _print_summary(an, paths) -> None:
    r, m = an.report, an.metrics
    print(f"dxf-laser-qa-verifier {__version__} | {r['input']['file']} | "
          f"{r['parameters']['material']} t={r['parameters']['thickness_mm']:g} mm")
    for c in r["checks"]:
        print(f"  [{c['status']}] {c['id']:<18} {c['message']}")
    bb = m["bbox"]
    if bb:
        net = "n/a" if m["net_part_area_mm2"] is None else f"{m['net_part_area_mm2']:.1f} mm2"
        util = "n/a" if m["utilization_pct"] is None else f"{m['utilization_pct']:.1f}%"
        mass = "n/a" if m["net_part_mass_kg"] is None else f"{m['net_part_mass_kg']:.3f} kg"
        print(f"Blank {bb['width_mm']:.2f} x {bb['height_mm']:.2f} mm | cut {m['cut_length_mm']:.1f} mm "
              f"({m['cut_length_m']:.3f} m) | pierces {m['pierce_count']} | net {net} | util {util} | mass {mass}")
    s = r["summary"]
    print(f"RESULT: {s['status']} ({s['pass']} pass, {s['warn']} warn, {s['fail']} fail) - {s['headline']}")
    for k, v in paths.items():
        print(f"  wrote {v}")


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    parser = build_parser()
    a = parser.parse_args(argv)
    if a.thickness <= 0:
        parser.error("--thickness must be > 0")
    if not os.path.isfile(a.input):
        print(f"error: file not found: {a.input}", file=sys.stderr)
        return 2
    try:
        an = analyze(a.input, _config(a))
    except Exception as exc:                       # unreadable / not a DXF
        print(f"error: cannot read DXF ({type(exc).__name__}: {exc})", file=sys.stderr)
        return 2
    paths = write_all(an, a.out_dir, png=not a.no_png)
    if a.quiet:
        s = an.report["summary"]
        print(f"{s['status']} {an.report['input']['file']} ({s['pass']}/{s['warn']}/{s['fail']})")
    else:
        _print_summary(an, paths)
    status = an.report["summary"]["status"]
    if status == "FAIL" or (a.strict and status == "WARN"):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
