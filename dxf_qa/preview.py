"""Dark-studio QA preview (matplotlib)."""
from __future__ import annotations

import textwrap

import numpy as np

from .analyze import Analysis

BG, PANEL, GRID = "#0b0f14", "#111820", "#151d27"
CYAN, AMBER, GREEN, RED, ORANGE = "#4cc9f0", "#ffb703", "#6ee7a0", "#ff4d4f", "#ffa94d"
TEXT, MUTED = "#e6edf3", "#8b949e"
STATUS_COLOR = {"PASS": "#3fb950", "WARN": ORANGE, "FAIL": RED}


def _orient(pts, ccw: bool):
    x, y = pts[:, 0], pts[:, 1]
    area2 = float(np.sum(x[:-1] * y[1:] - x[1:] * y[:-1]))
    return pts if (area2 > 0) == ccw else pts[::-1]


def _fmt_num(v, spec):
    return "n/a" if v is None else spec.format(v)


def render_preview(an: Analysis, out_path: str) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.patches import Circle, PathPatch, Rectangle
    from matplotlib.path import Path

    rep, m = an.report, an.metrics
    status = rep["summary"]["status"]
    fig = plt.figure(figsize=(13, 9), dpi=130, facecolor=BG)
    ax = fig.add_axes([0.015, 0.03, 0.675, 0.94], facecolor=BG)
    pn = fig.add_axes([0.705, 0.03, 0.28, 0.94], facecolor=PANEL)
    pn.set_xticks([]), pn.set_yticks([])
    for sp in pn.spines.values():
        sp.set_color("#1e2833")

    # ---- extents
    boxes = [lp.bbox for lp in an.topo.real_loops] + [c.bbox for c in an.topo.chains] \
        + [s.bbox() for s in an.ext.bend_segs()]
    if not boxes:
        ax.text(0.5, 0.5, "no cut geometry", color=MUTED, ha="center", transform=ax.transAxes)
        boxes = [(0, 0, 1, 1)]
    x0, y0 = min(b[0] for b in boxes), min(b[1] for b in boxes)
    x1, y1 = max(b[2] for b in boxes), max(b[3] for b in boxes)
    W, H = x1 - x0, y1 - y0
    span = max(W, H, 1.0)
    ax.set_xlim(x0 - 0.17 * span, x1 + 0.07 * span)
    ax.set_ylim(y0 - 0.15 * span, y1 + 0.07 * span)
    ax.set_aspect("equal", adjustable="box")
    ax.set_anchor("C")
    ax.set_xticks([]), ax.set_yticks([])
    for sp in ax.spines.values():
        sp.set_visible(False)

    # faint engineering grid
    step = 10 ** np.floor(np.log10(span / 4.0))
    gx = np.arange(np.floor((x0 - 0.17 * span) / step) * step, x1 + 0.07 * span, step)
    gy = np.arange(np.floor((y0 - 0.15 * span) / step) * step, y1 + 0.07 * span, step)
    for g in gx:
        ax.axvline(g, color=GRID, lw=0.5, zorder=0)
    for g in gy:
        ax.axhline(g, color=GRID, lw=0.5, zorder=0)

    # ---- filled part (outer minus holes)
    verts, codes = [], []
    for lp in an.topo.real_loops:
        pts = _orient(lp.pts, ccw=(lp.depth % 2 == 0))
        verts.extend(pts.tolist() + [pts[0].tolist()])
        codes.extend([Path.MOVETO] + [Path.LINETO] * (len(pts) - 1) + [Path.CLOSEPOLY])
    if verts and not an.topo.uncontained:
        ax.add_patch(PathPatch(Path(verts, codes), fc="#12303f", ec="none", alpha=0.85, zorder=1))

    # ---- contours
    for lp in an.topo.real_loops:
        color = AMBER if lp.depth % 2 == 1 else CYAN
        ax.plot(lp.pts[:, 0], lp.pts[:, 1], color=color, lw=1.7 if lp.depth == 0 else 1.4, zorder=3,
                solid_joinstyle="round")
    for ch in an.topo.chains:
        ax.plot(ch.pts[:, 0], ch.pts[:, 1], color=CYAN, lw=1.7, zorder=3)
    for s in an.ext.bend_segs():
        p = s.pts(an.cfg.sag)
        ax.plot(p[:, 0], p[:, 1], color=GREEN, lw=1.2, ls=(0, (6, 4)), zorder=2)

    # hole labels
    if len(an.holes) <= 30:
        for h in an.holes:
            if h["size"] < 0.02 * span:
                continue
            lab = f"\u00d8{h['size']:.1f}".replace(".0", "") if h["shape"] == "circle" else f"w{h['size']:.0f}"
            ax.text(h["cx"], h["cy"], lab, color=AMBER, fontsize=6.5, ha="center", va="center", zorder=4,
                    family="DejaVu Sans Mono")

    # ---- bounding box and dimensions
    if m["bbox"]:
        bb = m["bbox"]
        ax.add_patch(Rectangle((bb["min_x"], bb["min_y"]), bb["width_mm"], bb["height_mm"], fill=False,
                               ec=MUTED, lw=0.8, ls=(0, (1.5, 3)), zorder=2))
        yd = bb["min_y"] - 0.075 * span
        xd = bb["min_x"] - 0.075 * span
        arrow = dict(arrowstyle="<|-|>", color=MUTED, lw=0.9, shrinkA=0, shrinkB=0, mutation_scale=9)
        ax.annotate("", xy=(bb["min_x"], yd), xytext=(bb["max_x"], yd), arrowprops=arrow, zorder=2)
        ax.annotate("", xy=(xd, bb["min_y"]), xytext=(xd, bb["max_y"]), arrowprops=arrow, zorder=2)
        for xe in (bb["min_x"], bb["max_x"]):
            ax.plot([xe, xe], [bb["min_y"], yd - 0.01 * span], color=MUTED, lw=0.5, zorder=1)
        for ye in (bb["min_y"], bb["max_y"]):
            ax.plot([xd - 0.01 * span, bb["min_x"]], [ye, ye], color=MUTED, lw=0.5, zorder=1)
        ax.text((bb["min_x"] + bb["max_x"]) / 2, yd - 0.018 * span, f"{bb['width_mm']:.2f} mm", color=TEXT,
                fontsize=9, ha="center", va="top", family="DejaVu Sans Mono")
        ax.text(xd - 0.018 * span, (bb["min_y"] + bb["max_y"]) / 2, f"{bb['height_mm']:.2f} mm", color=TEXT,
                fontsize=9, ha="right", va="center", rotation=90, family="DejaVu Sans Mono")

    # ---- defect call-outs
    defects = rep["defects"]
    for d in defects[:40]:
        col = STATUS_COLOR[d["status"]]
        rad = max(d.get("r") or 0.0, 0.032 * span, 2.0)
        ax.add_patch(Circle((d["x"], d["y"]), rad, fc=col, alpha=0.14, ec="none", zorder=5))
        ax.add_patch(Circle((d["x"], d["y"]), rad, fill=False, ec=col, lw=2.0, zorder=6))
        ax.text(d["x"] + rad * 0.72, d["y"] + rad * 0.72, str(d["n"]), color="#0b0f14", fontsize=8, fontweight="bold",
                ha="center", va="center", zorder=7,
                bbox=dict(boxstyle="circle,pad=0.22", fc=col, ec="none"))

    # ---- side panel
    def T(x, y, s, **kw):
        kw.setdefault("color", TEXT)
        kw.setdefault("fontsize", 8.5)
        kw.setdefault("va", "center")
        pn.text(x, y, s, transform=pn.transAxes, **kw)

    mono = "DejaVu Sans Mono"
    y = 0.965
    T(0.05, y, "PRE-LASER DXF QA", color=MUTED, fontsize=8, fontweight="bold")
    y -= 0.032
    T(0.05, y, rep["input"]["file"] if len(rep["input"]["file"]) <= 30 else rep["input"]["file"][:27] + "...",
      fontsize=11, fontweight="bold")
    y -= 0.027
    T(0.05, y, f"{rep['parameters']['material']}  t = {rep['parameters']['thickness_mm']:g} mm", color=MUTED,
      fontsize=8.5, family=mono)
    y -= 0.056
    pn.add_patch(Rectangle((0.05, y - 0.02), 0.34, 0.046, transform=pn.transAxes, fc=STATUS_COLOR[status],
                           ec="none", zorder=2))
    T(0.22, y + 0.003, status, color="#0b0f14", fontsize=15, fontweight="bold", ha="center", zorder=3)
    T(0.43, y + 0.003, f"{rep['summary']['pass']} pass \u00b7 {rep['summary']['warn']} warn \u00b7 "
      f"{rep['summary']['fail']} fail", color=MUTED, fontsize=7.5)
    y -= 0.04
    for line in textwrap.wrap(rep["summary"]["headline"], 40)[:3]:
        T(0.05, y, line, fontsize=8, color=TEXT)
        y -= 0.021
    y -= 0.012

    def section(title):
        nonlocal y
        pn.plot([0.05, 0.95], [y + 0.012, y + 0.012], transform=pn.transAxes, color="#1e2833", lw=0.8)
        T(0.05, y - 0.006, title, color=MUTED, fontsize=7.5, fontweight="bold")
        y -= 0.03

    section("SHOP-FLOOR METRICS")
    bb = m["bbox"]
    rows = [
        ("Blank bbox", f"{bb['width_mm']:.2f} \u00d7 {bb['height_mm']:.2f} mm" if bb else "n/a"),
        ("Gross area", _fmt_num(m["gross_blank_area_mm2"], "{:,.0f} mm\u00b2")),
        ("Net area", _fmt_num(m["net_part_area_mm2"], "{:,.0f} mm\u00b2")),
        ("Utilization", _fmt_num(m["utilization_pct"], "{:.1f} %")),
        ("Cut length", f"{m['cut_length_mm']:,.1f} mm"),
        ("Pierces", str(m["pierce_count"])),
        ("Net mass", _fmt_num(m["net_part_mass_kg"], "{:.3f} kg")),
    ]
    for k, v in rows:
        T(0.05, y, k, color=MUTED, fontsize=8)
        T(0.95, y, v, ha="right", family=mono, fontsize=8.3)
        y -= 0.0245
    y -= 0.008

    section("CHECKS")
    for c in rep["checks"]:
        col = STATUS_COLOR[c["status"]]
        pn.plot([0.07], [y], "o", color=col, ms=5.5, transform=pn.transAxes, clip_on=False)
        title = c["title"] if len(c["title"]) <= 34 else c["title"][:31] + "..."
        T(0.11, y, title, fontsize=7.8)
        T(0.95, y, c["status"], ha="right", color=col, fontsize=7.5, fontweight="bold", family=mono)
        y -= 0.0245
    y -= 0.008

    if defects:
        section("DEFECT CALL-OUTS")
        for d in defects[:7]:
            col = STATUS_COLOR[d["status"]]
            pn.text(0.065, y, str(d["n"]), transform=pn.transAxes, color="#0b0f14", fontsize=7, fontweight="bold",
                    ha="center", va="center", bbox=dict(boxstyle="circle,pad=0.2", fc=col, ec="none"))
            lab = d["label"] if len(d["label"]) <= 38 else d["label"][:35] + "..."
            T(0.11, y, lab, fontsize=7.5)
            y -= 0.0245
        if len(defects) > 7:
            T(0.11, y, f"+ {len(defects) - 7} more in qa_report.json", color=MUTED, fontsize=7.5)

    ax.text(0.01, 0.01, "green dashed = bend lines (not cut)   amber = holes   cyan = outer contour   "
            "red/orange circles = defects", transform=ax.transAxes, color=MUTED, fontsize=7.5, va="bottom")
    fig.savefig(out_path, dpi=130, facecolor=BG, metadata={"Software": "dxf-laser-qa-verifier"})
    plt.close(fig)
