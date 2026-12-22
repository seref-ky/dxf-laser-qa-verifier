# dxf-laser-qa-verifier

[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)
![Python](https://img.shields.io/badge/python-3.9%2B-blue.svg)
![Tests](https://img.shields.io/badge/tests-70%20passed-brightgreen.svg)
![Scope](https://img.shields.io/badge/scope-pre--laser%20DXF%20QA%20%2B%20cost%20metrics-informational.svg)

**Catch the DXF defects that ruin a laser job *before* the sheet is on the bed.**
One command checks a flat-pattern DXF for open contours, double-burn duplicates, degenerate entities,
self-intersections, wrong units and sheet-metal DFM violations, then prints the numbers a shop floor quotes
from: blank size, cut length, pierce count, net area, utilization and sheet mass.

```text
python -m dxf_qa part.dxf --thickness 3.0 --material steel --out-dir qa_out
        |
        +-- qa_report.json   structured PASS / WARN / FAIL checks + exact metrics (for CI, MES, quoting scripts)
        +-- qa_report.md     readable shop-floor summary
        +-- qa_preview.png   dark-studio preview: contour, holes, dashed bend lines, dimensions, red defect call-outs
```

No CAD licence, no GUI. Pure Python on top of [`ezdxf`](https://github.com/mozman/ezdxf), `numpy` and `matplotlib`.

## Quickstart

```bash
git clone https://github.com/seref-ky/dxf-laser-qa-verifier.git
cd dxf-laser-qa-verifier
pip install -r requirements.txt

python -m dxf_qa examples/SB-180_clean.dxf --out-dir out --thickness 3.0 --material steel
python -m dxf_qa examples/bad_sample_defects.dxf --out-dir out_bad          # exit code 1: FAIL
python -m pytest -v                                                          # 70 tests
```

Optional: `pip install -e .` gives you a `dxf-qa` command.

Exit codes: `0` PASS or WARN, `1` FAIL (or WARN with `--strict`), `2` usage error / unreadable file. That makes it a one-line CI gate.

## Real run 1: clean part (`examples/SB-180_clean.dxf`)

A 3 mm steel sheet-metal bracket flat pattern (3 bend lines, 4 x Ø11, 2 x Ø9, one 20 mm-wide slot).
`python -m dxf_qa examples/SB-180_clean.dxf --thickness 3.0 --material steel` →

**Verdict: PASS, 11 checks, 0 WARN, 0 FAIL**

| Shop-floor metric | Value |
|---|---|
| Blank bounding box | **249.57 × 214.79 mm** |
| Gross blank area | 53,604.46 mm² |
| Net part area (outer − holes) | 44,964.81 mm² |
| Material utilization (net / bounding rectangle) | 83.9 % |
| Total cut path length | **1,338.6 mm** (1.339 m) |
| Pierce count (closed cut loops) | **8** (1 outer + 6 circles + 1 slot) |
| Net part mass (steel 7.85 g/cm³, t = 3 mm) | 1.059 kg |
| Gross blank mass | 1.262 kg |
| Bend lines (not cut) | 3 (400.0 mm) |

The cut length, net area and mass match the values computed independently by the FreeCAD script that
generated this flat pattern (1338.61 mm, 44,964.81 mm², 1.0589 kg).

![SB-180 clean preview](examples/output/sb180_clean/qa_preview.png)

## Real run 2: negative control (`examples/bad_sample_defects.dxf`)

`examples/generate_bad_sample.py` builds a 160 × 100 mm plate with **four intentional shop-floor defects**.
The verifier catches all four (`python -m dxf_qa examples/bad_sample_defects.dxf`, exit code 1):

| # | Intentional defect | Caught by | Result |
|---|---|---|---|
| 1 | Right edge stops **0.5 mm** short of the corner arc (open outer contour) | `open_contours` + `closed_outer` | ❌ FAIL: 2 dangling endpoints, gap 0.500 mm at (160.00, 91.75) |
| 2 | Bottom edge drawn twice (reversed duplicate line) | `duplicates` | ❌ FAIL: 144.00 mm would be burned twice |
| 3 | **Ø1.5 mm** hole on a t = 3.0 mm sheet | `min_hole_diameter` | ❌ FAIL: below the 3.00 mm minimum |
| 4 | 0.02 mm "zero-length" line | `zero_length` | ❌ FAIL: 1 entity shorter than 0.05 mm |

**Verdict: FAIL, 6 PASS, 0 WARN, 5 FAIL.** Because the outer contour is open, net area, utilization and net mass are
reported as `n/a` instead of a wrong number.

![Bad sample preview](examples/output/bad_sample/qa_preview.png)

Full reports from both runs are committed in [`examples/output/`](examples/output).

## What it checks

| Check id | What | Rule | Level |
|---|---|---|---|
| `units` | `$INSUNITS` | must be 4 (mm); unitless / inches / other warn | WARN |
| `layers` | Layer audit: entities per layer, role = cut / bend / annotation (`CUT_OUTER`, `CUT_HOLES`, `BEND_LINES`, `NOTES`, `DIMS` ...) | cut geometry must exist; unclassified layers and unsupported entities (HATCH, SOLID ...) on cut layers warn | FAIL / WARN |
| `zero_length` | Degenerate `LINE` / `ARC` / polyline segment / `CIRCLE` | length < 0.05 mm | FAIL |
| `open_contours` | Stitches `LINE`, `ARC`, `LWPOLYLINE`, `POLYLINE`, `ELLIPSE`, `SPLINE` end points within 0.01 mm; flags **dangling ends**, measures gaps; branch points (3+ entities meet) warn | tolerance `--tol` | FAIL / WARN |
| `duplicates` | Identical or partially overlapping collinear lines, arcs on the same circle, identical circles: laser double-burn | tolerance `--tol` | FAIL |
| `closed_outer` | A closed outer boundary exists and no open chain lies outside it | | FAIL / WARN (several outer contours) |
| `self_intersection` | Bow-tie / figure-8 polylines and stitched contours | proper crossings | FAIL |
| `contour_crossings` | A hole breaking through an edge, overlapping contours | proper crossings | FAIL |
| `min_hole_diameter` | Holes (circle Ø) and slots (minimum width) | `>= 1.0 × t` | FAIL |
| `hole_edge_web` | Hole boundary to the part edge | `>= 1.0 × t` | FAIL |
| `hole_spacing` | Hole boundary to hole boundary | `>= 1.0 × t` | FAIL |

The DFM limits are shop-floor rules of thumb for fibre-laser steel/stainless/aluminium. Tune them with
`--min-hole-factor` and `--min-web-factor`, and confirm against your cutter's capability chart.

## Metrics: how they are defined

| Metric | Definition |
|---|---|
| Blank bounding box | exact extents of all cut geometry (arcs included), `W × H` |
| Gross blank area | `W × H` of that rectangle |
| Net part area | outer area minus holes (nesting by even/odd depth; an island inside a hole is added back). Areas of lines/arcs are integrated exactly, not from a polygon approximation |
| Utilization | net part area / gross blank area (rectangular blank; this is **not** a nesting efficiency) |
| Cut length | sum of the exact lengths of all closed and open cut entities on cut layers; bend lines and annotations are excluded; duplicates are counted once and reported separately as `double_burn_length_mm` |
| Pierce count | number of closed cut loops |
| Sheet mass | `net area × t × ρ`; ρ = steel 7.85 / stainless 7.93 / aluminium 2.70 g/cm³ (`--density` to override) |

Optional cost drivers, only when you pass them (no built-in machine speeds are guessed):
`--cut-speed 1500 --pierce-time 1.2 --rate 90` adds `est_cut_time_min` and `est_machine_cost`.

## CLI reference

```text
python -m dxf_qa INPUT.dxf [--out-dir DIR] [--thickness T] [--material steel|stainless|aluminum] [--density G_CM3]
                           [--tol MM] [--zero-tol MM] [--min-hole-factor F] [--min-web-factor F] [--max-gap MM]
                           [--cut-layers REGEX] [--bend-layers REGEX] [--ignore-layers REGEX]
                           [--cut-speed MM_MIN] [--pierce-time S] [--rate PER_HOUR]
                           [--no-png] [--strict] [-q] [--version]
```

Layer roles are inferred from names (`CUT_*`, `OUTER`, `HOLE` → cut; `BEND`, `FOLD` → bend; `NOTE`, `DIM`, `TEXT`,
`DEFPOINTS` → annotation). Anything else counts as cut geometry and raises a WARN. Override with the `--*-layers` regexes.

## Use it from Python

```python
from dxf_qa import analyze, Config

an = analyze("part.dxf", Config(thickness=2.0, material="stainless"))
print(an.report["summary"]["status"], an.metrics["cut_length_mm"], an.metrics["pierce_count"])
```

## Project layout

```text
dxf_qa/            extract.py (DXF -> segments) · topology.py (duplicates, stitching, loops, nesting)
                   checks.py · analyze.py (metrics) · report.py · preview.py · cli.py
examples/          SB-180_clean.dxf · generate_bad_sample.py · bad_sample_defects.dxf · output/ (real reports)
tests/             70 pytest cases: clean part, bad part, duplicates, open loops, length/area/mass math, DFM, CLI outputs
```

## Limits (read before trusting a number)

- 2D flat patterns only. Units are never converted: with `$INSUNITS != 4` you get a WARN and metrics in drawing units.
- Shared cut edges between touching cells are handled heuristically (WARN, area stays right for straight shared edges).
- `ELLIPSE` / `SPLINE` are flattened to 0.01 mm chord error before measuring.
- Mirrored extrusions (`(0,0,-1)`) are supported for `LINE`/`ARC`/`CIRCLE`/`LWPOLYLINE`; other OCS orientations are not.
- It does not model kerf compensation, bend allowance or K-factor; it verifies the geometry it is given.
- Hole-edge and hole-hole distances are measured on flattened outlines (exact for circles).

## License

MIT, Copyright (c) 2026 Şeref Kaya. See [LICENSE](LICENSE).
