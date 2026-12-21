"""All QA checks. Every check returns a ``Check`` with PASS / WARN / FAIL."""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np

from . import geom
from .config import INSUNITS_NAMES, Config
from .extract import Extraction
from .topology import Duplicates, Topology

PASS, WARN, FAIL = "PASS", "WARN", "FAIL"
GEOMETRY_TYPES = {"LINE", "ARC", "CIRCLE", "LWPOLYLINE", "POLYLINE", "ELLIPSE", "SPLINE"}


@dataclass
class Check:
    id: str
    title: str
    status: str
    message: str
    details: dict = field(default_factory=dict)
    locations: list = field(default_factory=list)     # dicts: x, y, label, (r)


def _loc(x, y, label, r=None):
    d = {"x": round(float(x), 4), "y": round(float(y), 4), "label": label}
    if r is not None:
        d["r"] = round(float(r), 4)
    return d


# ------------------------------------------------------------------ holes
def compute_holes(topo: Topology, cfg: Config) -> list:
    """Hole records (odd nesting depth), numbered bottom-to-top, left-to-right."""
    by_id = {lp.id: lp for lp in topo.loops}
    holes = []
    for lp in topo.real_loops:
        if not lp.is_hole:
            continue
        cx, cy = lp.center
        if lp.circle:
            shape, size = "circle", 2.0 * lp.circle[2]
        else:
            shape, size = "slot/other", geom.min_width(lp.pts)
        parent = by_id.get(lp.parent)
        if parent is None:
            polys = []
        elif parent.kind == "virtual":
            polys = [ch.pts for ch in topo.uncontained]
        else:
            polys = [parent.pts]
        web = None
        if polys:
            if lp.circle:
                web = float(geom.dist_to_polylines(np.array([[cx, cy]]), polys)[0]) - lp.circle[2]
            else:
                web = float(geom.dist_to_polylines(geom.resample(lp.pts, 0.5), polys).min())
        holes.append({"loop": lp, "shape": shape, "size": size, "cx": cx, "cy": cy, "web_edge": web})
    holes.sort(key=lambda h: (round(h["cy"], 1), h["cx"]))
    for i, h in enumerate(holes, 1):
        h["id"] = i
    return holes


def _hole_gap(a, b):
    la, lb = a["loop"], b["loop"]
    if la.circle and lb.circle:
        return math.hypot(la.circle[0] - lb.circle[0], la.circle[1] - lb.circle[1]) - la.circle[2] - lb.circle[2]
    if la.circle or lb.circle:
        c, other = (la, lb) if la.circle else (lb, la)
        d = geom.dist_to_polylines(np.array([[c.circle[0], c.circle[1]]]), [other.pts])[0]
        return float(d) - c.circle[2]
    da = geom.dist_to_polylines(geom.resample(la.pts, 0.5), [lb.pts]).min()
    db = geom.dist_to_polylines(geom.resample(lb.pts, 0.5), [la.pts]).min()
    return float(min(da, db))


# ------------------------------------------------------------------ checks
def check_units(ext: Extraction, cfg: Config) -> Check:
    code = ext.insunits
    name = INSUNITS_NAMES.get(code, f"code {code}")
    det = {"insunits": code, "name": name, "measurement": "metric" if ext.measurement else "imperial"}
    if code == 4:
        return Check("units", "Drawing units", PASS, "$INSUNITS = 4 (millimeters).", det)
    if code == 0:
        return Check("units", "Drawing units", WARN,
                     "$INSUNITS = 0 (unitless): millimeters are assumed. Confirm the scale before cutting.", det)
    if code == 1:
        return Check("units", "Drawing units", WARN,
                     "$INSUNITS = 1 (inches): millimeters expected. All metrics below are reported in drawing "
                     "units, not converted.", det)
    return Check("units", "Drawing units", WARN,
                 f"$INSUNITS = {code} ({name}): millimeters expected. Metrics are reported in drawing units.", det)


def check_layers(ext: Extraction, cfg: Config) -> Check:
    rows = []
    length_by_layer: dict = {}
    for s in ext.segs:
        if s.role in ("cut", "unknown"):
            length_by_layer[s.layer] = length_by_layer.get(s.layer, 0.0) + s.length
    for c in ext.circles:
        if c.role in ("cut", "unknown"):
            length_by_layer[c.layer] = length_by_layer.get(c.layer, 0.0) + c.length
    for layer in sorted(ext.layer_counts):
        counts = dict(ext.layer_counts[layer])
        rows.append({
            "layer": layer,
            "role": ext.layer_role.get(layer, cfg.classify_layer(layer)),
            "hint": cfg.name_hint(layer),
            "linetype": ext.layer_linetype.get(layer, ""),
            "entities": counts,
            "entity_count": int(sum(counts.values())),
            "drawn_cut_length_mm": round(length_by_layer.get(layer, 0.0), 3),
        })
    cut_rows = [r for r in rows if r["role"] in ("cut", "unknown")]
    unknown = [r["layer"] for r in rows if r["role"] == "unknown" and set(r["entities"]) & GEOMETRY_TYPES]
    unsupported = sorted({f"{t} on {l}" for (t, l), _ in ext.ignored.items()
                          if ext.layer_role.get(l) in ("cut", "unknown")})
    det = {"layers": rows, "unclassified_geometry_layers": unknown, "unsupported_on_cut_layers": unsupported}
    has_cut_geo = any(set(r["entities"]) & GEOMETRY_TYPES for r in cut_rows)
    if not has_cut_geo:
        return Check("layers", "Layer structure", FAIL, "No cut geometry found on any layer.", det)
    roles = {}
    for r in rows:
        roles.setdefault(r["role"], []).append(r["layer"])
    summary = "; ".join(f"{role}: {', '.join(names)}" for role, names in sorted(roles.items()))
    if unknown or unsupported:
        msg = []
        if unknown:
            msg.append(f"geometry on unclassified layer(s) {', '.join(unknown)} is treated as cut "
                       "(name layers CUT_*/BEND_*/NOTES or use --cut-layers)")
        if unsupported:
            msg.append("unsupported entities on cut layers are ignored: " + ", ".join(unsupported))
        return Check("layers", "Layer structure", WARN, "; ".join(msg) + ".", det)
    return Check("layers", "Layer structure", PASS, f"{len(rows)} layers in use: {summary}.", det)


def check_zero_length(ext: Extraction, cfg: Config) -> Check:
    bad = []
    locs = []
    for s in ext.cut_segs():
        if s.length < cfg.zero_tol:
            m = s.mid()
            bad.append({"type": s.etype, "layer": s.layer, "handle": s.handle, "length_mm": round(s.length, 5),
                        "x": round(m[0], 4), "y": round(m[1], 4)})
            locs.append(_loc(m[0], m[1], f"zero-length {s.etype} ({s.length:.3f} mm)"))
    for c in ext.cut_circles():
        if c.length < cfg.zero_tol:
            bad.append({"type": "CIRCLE", "layer": c.layer, "handle": c.handle, "length_mm": round(c.length, 5),
                        "x": round(c.center[0], 4), "y": round(c.center[1], 4)})
            locs.append(_loc(c.center[0], c.center[1], "degenerate circle"))
    det = {"threshold_mm": cfg.zero_tol, "entities": bad}
    if bad:
        return Check("zero_length", "Zero-length / degenerate entities", FAIL,
                     f"{len(bad)} entity(ies) shorter than {cfg.zero_tol} mm.", det, locs)
    return Check("zero_length", "Zero-length / degenerate entities", PASS,
                 f"No entity shorter than {cfg.zero_tol} mm.", det)


def check_open_contours(topo: Topology, cfg: Config) -> Check:
    ends = topo.dangling
    det = {"tolerance_mm": cfg.tol, "dangling_endpoints": len(ends), "junctions": len(topo.junctions),
           "open_chains": len(topo.chains)}
    if not ends:
        if topo.junctions:
            locs = [_loc(j["x"], j["y"], f"branch point ({j['degree']} ends)") for j in topo.junctions[:20]]
            det["branch_points"] = topo.junctions[:50]
            return Check("open_contours", "Open contours", WARN,
                         f"All endpoints stitched, but {len(topo.junctions)} branch point(s) where 3+ entities "
                         "meet. Check for overlapping or stray cut lines.", det, locs)
        return Check("open_contours", "Open contours", PASS,
                     f"All LINE/ARC/POLYLINE endpoints stitch within {cfg.tol} mm; no dangling ends.", det)
    # pair ends into gaps
    n = len(ends)
    P = np.array([[e["x"], e["y"]] for e in ends])
    nearest = {}
    for i in range(n):
        d = np.hypot(P[:, 0] - P[i, 0], P[:, 1] - P[i, 1])
        d[i] = np.inf
        j = int(np.argmin(d)) if n > 1 else -1
        nearest[i] = (j, float(d[j]) if j >= 0 else math.inf)
    used, gaps, locs = set(), [], []
    for i in range(n):
        j, d = nearest[i]
        if i in used or j < 0 or nearest[j][0] != i or j in used:
            continue
        if d <= cfg.max_gap and ends[i]["chain_length"] > 3 * d and ends[j]["chain_length"] > 3 * d:
            used.update((i, j))
            gaps.append({"gap_mm": round(d, 4), "a": [round(P[i, 0], 4), round(P[i, 1], 4)],
                         "b": [round(P[j, 0], 4), round(P[j, 1], 4)], "layer": ends[i]["layer"]})
            locs.append(_loc((P[i, 0] + P[j, 0]) / 2, (P[i, 1] + P[j, 1]) / 2, f"open contour: gap {d:.3f} mm"))
    isolated = [i for i in range(n) if i not in used]
    for i in isolated:
        locs.append(_loc(P[i, 0], P[i, 1], "open end (dangling)"))
    det.update({"gaps": gaps, "isolated_ends": [[round(P[i, 0], 4), round(P[i, 1], 4)] for i in isolated]})
    parts = []
    if gaps:
        parts.append(f"{len(gaps)} gap(s) (smallest {min(g['gap_mm'] for g in gaps):.3f} mm)")
    if isolated:
        parts.append(f"{len(isolated)} isolated dangling end(s)")
    return Check("open_contours", "Open contours", FAIL,
                 f"{n} dangling endpoint(s): " + ", ".join(parts) + ". Contour will not close.", det, locs)


def check_duplicates(dups: Duplicates, cfg: Config) -> Check:
    det = {"issues": dups.issues, "double_burn_length_mm": round(dups.double_burn_length, 3)}
    if not dups.issues:
        return Check("duplicates", "Duplicate / overlapping entities", PASS,
                     "No duplicate or overlapping lines, arcs or circles.", det)
    locs = []
    nd = sum(1 for i in dups.issues if i["kind"] == "duplicate")
    for i in dups.issues:
        locs.append(_loc(i["x"], i["y"], f"{i['kind']} {i['types'][0]}/{i['types'][1]} "
                                          f"({i['overlap_mm']:.1f} mm)"))
    return Check("duplicates", "Duplicate / overlapping entities", FAIL,
                 f"{len(dups.issues)} duplicate/overlap group(s) ({nd} identical, "
                 f"{len(dups.issues) - nd} partial): {dups.double_burn_length:.2f} mm would be burned twice.",
                 det, locs)


def check_closed_outer(topo: Topology, cfg: Config) -> Check:
    tops = [lp for lp in topo.real_loops if lp.depth == 0]
    det = {"closed_loops": len(topo.real_loops), "open_chains": len(topo.chains),
           "outer_contours": len(tops), "uncontained_open_chains": len(topo.uncontained)}
    if not topo.real_loops and not topo.chains:
        return Check("closed_outer", "Closed outer boundary", FAIL, "No cut contours found.", det)
    if topo.uncontained or not tops:
        return Check("closed_outer", "Closed outer boundary", FAIL,
                     f"Outer boundary is not closed: {len(topo.uncontained)} open chain(s) outside any closed loop. "
                     "Area, mass and utilization cannot be computed.", det)
    if len(tops) > 1:
        det["outer_bboxes"] = [[round(v, 3) for v in lp.bbox] for lp in tops]
        return Check("closed_outer", "Closed outer boundary", WARN,
                     f"{len(tops)} separate closed outer contours (nested layout or stray loops). "
                     "Metrics sum all of them.", det)
    o = tops[0]
    det["outer_layer"] = o.layer
    return Check("closed_outer", "Closed outer boundary", PASS,
                 f"One closed outer contour ({o.length:.1f} mm perimeter) on layer {o.layer}.", det)


def _chords(lp):
    return geom.chords_of(lp.pts)


def check_self_intersection(topo: Topology, cfg: Config) -> Check:
    found, locs, tested = [], [], 0
    for lp in topo.real_loops + topo.chains:
        if lp.circle and lp.closed:
            continue
        ch = _chords(lp)
        if len(ch) < 4:
            continue
        tested += 1
        scale = max(lp.bbox[2] - lp.bbox[0], lp.bbox[3] - lp.bbox[1], 1.0)
        n = len(ch)
        for i, j, x, y in geom.proper_crossings(ch, ch, scale):
            if j - i <= 1 or (lp.closed and i == 0 and j == n - 1):
                continue
            found.append({"loop": lp.handles[0] if lp.handles else str(lp.id), "layer": lp.layer,
                          "x": round(x, 4), "y": round(y, 4)})
    for f in found[:20]:
        locs.append(_loc(f["x"], f["y"], "self-intersection"))
    det = {"contours_tested": tested, "crossings": found[:50]}
    if found:
        return Check("self_intersection", "Self-intersection", FAIL,
                     f"{len(found)} self-crossing(s) in contour geometry (bow-tie / figure-8).", det, locs)
    return Check("self_intersection", "Self-intersection", PASS,
                 f"No self-crossings in {tested} polyline/stitched contour(s).", det)


def check_contour_crossings(topo: Topology, cfg: Config) -> Check:
    items = [lp for lp in topo.real_loops if lp.bbox] + [c for c in topo.chains]
    found, locs = [], []
    if len(items) > 1:
        boxes = np.array([lp.bbox for lp in items])
        cache = {}
        for i, j in geom.candidate_pairs(boxes, cfg.tol):
            a, b = items[i], items[j]
            for lp in (a, b):
                if id(lp) not in cache:
                    cache[id(lp)] = _chords(lp)
            scale = max(max(a.bbox[2], b.bbox[2]) - min(a.bbox[0], b.bbox[0]), 1.0)
            for _, _, x, y in geom.proper_crossings(cache[id(a)], cache[id(b)], scale)[:3]:
                found.append({"a": a.layer, "b": b.layer, "x": round(x, 4), "y": round(y, 4)})
    for f in found[:20]:
        locs.append(_loc(f["x"], f["y"], "contours cross"))
    det = {"crossings": found[:50]}
    if found:
        return Check("contour_crossings", "Contours crossing each other", FAIL,
                     f"{len(found)} crossing point(s) between different contours (hole breaking through an edge or "
                     "overlapping parts).", det, locs)
    return Check("contour_crossings", "Contours crossing each other", PASS,
                 "No crossings between separate contours.", det)


def check_min_hole(holes: list, cfg: Config) -> Check:
    limit = cfg.min_hole_d
    det = {"min_allowed_mm": round(limit, 4), "rule": f"{cfg.min_hole_factor:g} x thickness ({cfg.thickness:g} mm)",
           "hole_count": len(holes)}
    if not holes:
        return Check("min_hole_diameter", "Minimum hole diameter", PASS, "No holes or inner cut-outs.", det)
    bad = [h for h in holes if h["size"] < limit - 1e-6]
    smallest = min(h["size"] for h in holes)
    det["smallest_mm"] = round(smallest, 4)
    if bad:
        locs = [_loc(h["cx"], h["cy"], f"undersized hole \u00d8{h['size']:.2f} < {limit:.2f}",
                     r=h["size"] / 2 + 1.5) for h in bad]
        det["undersized"] = [{"id": h["id"], "diameter_mm": round(h["size"], 4), "x": round(h["cx"], 4),
                              "y": round(h["cy"], 4)} for h in bad]
        return Check("min_hole_diameter", "Minimum hole diameter", FAIL,
                     f"{len(bad)} of {len(holes)} hole(s) below the {limit:.2f} mm minimum "
                     f"(smallest \u00d8{smallest:.2f} mm).", det, locs)
    return Check("min_hole_diameter", "Minimum hole diameter", PASS,
                 f"All {len(holes)} holes/cut-outs \u2265 {limit:.2f} mm (smallest {smallest:.2f} mm).", det)


def check_hole_edge_web(holes: list, cfg: Config) -> Check:
    limit = cfg.min_web
    det = {"min_allowed_mm": round(limit, 4), "rule": f"{cfg.min_web_factor:g} x thickness ({cfg.thickness:g} mm)"}
    vals = [h for h in holes if h["web_edge"] is not None]
    if not vals:
        return Check("hole_edge_web", "Hole-to-edge web", PASS,
                     "No holes with a measurable edge distance." if not holes else
                     "Edge distance not measurable (no closed boundary).", det)
    worst = min(vals, key=lambda h: h["web_edge"])
    det["smallest_mm"] = round(worst["web_edge"], 4)
    bad = [h for h in vals if h["web_edge"] < limit - 1e-6]
    if bad:
        det["violations"] = [{"id": h["id"], "web_mm": round(h["web_edge"], 4), "x": round(h["cx"], 4),
                              "y": round(h["cy"], 4)} for h in bad]
        locs = [_loc(h["cx"], h["cy"], f"thin web {h['web_edge']:.2f} mm < {limit:.2f}",
                     r=h["size"] / 2 + 1.5) for h in bad]
        return Check("hole_edge_web", "Hole-to-edge web", FAIL,
                     f"{len(bad)} hole(s) with a web below {limit:.2f} mm to the part edge "
                     f"(smallest {worst['web_edge']:.2f} mm).", det, locs)
    return Check("hole_edge_web", "Hole-to-edge web", PASS,
                 f"Smallest hole-to-edge web {worst['web_edge']:.2f} mm \u2265 {limit:.2f} mm.", det)


def check_hole_spacing(holes: list, cfg: Config) -> Check:
    limit = cfg.min_web
    det = {"min_allowed_mm": round(limit, 4), "rule": f"{cfg.min_web_factor:g} x thickness ({cfg.thickness:g} mm)"}
    if len(holes) < 2:
        return Check("hole_spacing", "Hole-to-hole spacing", PASS, "Fewer than two holes.", det)
    boxes = np.array([h["loop"].bbox for h in holes])
    pad = max(1.5 * limit, 5.0)
    pairs = geom.candidate_pairs(boxes, pad)
    gaps = []
    for i, j in pairs:
        gaps.append((_hole_gap(holes[i], holes[j]), i, j))
    if not gaps:
        det["smallest_mm"] = None
        return Check("hole_spacing", "Hole-to-hole spacing", PASS,
                     f"No two holes closer than {2 * pad:.0f} mm.", det)
    gaps.sort()
    det["smallest_mm"] = round(gaps[0][0], 4)
    bad = [g for g in gaps if g[0] < limit - 1e-6]
    if bad:
        locs, rows = [], []
        for g, i, j in bad:
            a, b = holes[i], holes[j]
            locs.append(_loc((a["cx"] + b["cx"]) / 2, (a["cy"] + b["cy"]) / 2, f"holes {g:.2f} mm apart < {limit:.2f}",
                             r=max(a["size"], b["size"]) / 2 + 1.5))
            rows.append({"holes": [a["id"], b["id"]], "spacing_mm": round(g, 4)})
        det["violations"] = rows
        return Check("hole_spacing", "Hole-to-hole spacing", FAIL,
                     f"{len(bad)} hole pair(s) closer than {limit:.2f} mm (smallest {gaps[0][0]:.2f} mm).", det, locs)
    return Check("hole_spacing", "Hole-to-hole spacing", PASS,
                 f"Smallest hole-to-hole spacing {gaps[0][0]:.2f} mm \u2265 {limit:.2f} mm.", det)


def run_checks(ext: Extraction, dups: Duplicates, topo: Topology, holes: list, cfg: Config) -> list:
    return [
        check_units(ext, cfg),
        check_layers(ext, cfg),
        check_zero_length(ext, cfg),
        check_open_contours(topo, cfg),
        check_duplicates(dups, cfg),
        check_closed_outer(topo, cfg),
        check_self_intersection(topo, cfg),
        check_contour_crossings(topo, cfg),
        check_min_hole(holes, cfg),
        check_hole_edge_web(holes, cfg),
        check_hole_spacing(holes, cfg),
    ]
