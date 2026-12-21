"""Duplicate detection, endpoint stitching, loop construction and nesting."""
from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass, field

import numpy as np

from . import geom
from .config import Config
from .extract import Extraction
from .model import Loop, Seg, union_bbox


# ---------------------------------------------------------------- duplicates
@dataclass
class Duplicates:
    issues: list = field(default_factory=list)       # aggregated dicts
    drop_segs: set = field(default_factory=set)
    drop_circles: set = field(default_factory=set)
    double_burn_length: float = 0.0


def _ang_overlap(s1, l1, s2, l2):
    s1 %= geom.TWO_PI
    s2 %= geom.TWO_PI
    tot = 0.0
    for k in (-1, 0, 1):
        lo = max(s1, s2 + k * geom.TWO_PI)
        hi = min(s1 + l1, s2 + k * geom.TWO_PI + l2)
        tot += max(0.0, hi - lo)
    return tot


def _ccw_interval(s: Seg):
    return (s.a0, s.sweep) if s.sweep >= 0 else (s.a0 + s.sweep, -s.sweep)


def find_duplicates(ext: Extraction, cfg: Config) -> Duplicates:
    d = Duplicates()
    tol = cfg.tol
    segs = [s for s in ext.cut_segs() if s.length >= cfg.zero_tol and s.kind in ("line", "arc")]
    circs = [c for c in ext.cut_circles() if c.length >= cfg.zero_tol]
    items = [("s", s) for s in segs] + [("c", c) for c in circs]
    if len(items) < 2:
        return d
    boxes = np.array([(s.bbox() if k == "s" else (s.center[0] - s.r, s.center[1] - s.r,
                                                  s.center[0] + s.r, s.center[1] + s.r)) for k, s in items])
    agg: dict = {}
    for i, j in geom.candidate_pairs(boxes, tol):
        (ka, a), (kb, b) = items[i], items[j]
        res = None
        if ka == "s" and kb == "s":
            if a.kind == "line" and b.kind == "line":
                res = _line_pair(a, b, tol)
            elif a.kind == "arc" and b.kind == "arc":
                res = _arc_pair(a, b, tol)
        elif ka == "c" and kb == "c":
            if math.hypot(a.center[0] - b.center[0], a.center[1] - b.center[1]) <= tol and abs(a.r - b.r) <= tol:
                res = ("duplicate", min(a.length, b.length), a.center)
        if res is None:
            continue
        kind, ov, loc = res
        ha, hb = (a.handle, b.handle)
        key = (kind, ha, hb)
        if key not in agg:
            agg[key] = {"kind": kind, "entities": [ha, hb], "types": [_etype(a), _etype(b)],
                        "layer": a.layer, "count": 0, "overlap_mm": 0.0, "x": float(loc[0]), "y": float(loc[1])}
        agg[key]["count"] += 1
        agg[key]["overlap_mm"] += ov
        d.double_burn_length += ov
        if kind == "duplicate":
            if ka == "s" and kb == "s" and b.group is None:
                d.drop_segs.add(b.idx)
            elif ka == "c" and kb == "c":
                d.drop_circles.add(b.idx)
    d.issues = sorted(agg.values(), key=lambda r: (r["y"], r["x"]))
    return d


def _etype(o):
    return getattr(o, "etype", "CIRCLE")


def _line_pair(a: Seg, b: Seg, tol):
    if b.length > a.length:
        a, b = b, a
    ax, ay = a.p0
    dx, dy = (a.p1[0] - ax) / a.length, (a.p1[1] - ay) / a.length

    def perp(p):
        return abs(dx * (p[1] - ay) - dy * (p[0] - ax))

    if perp(b.p0) > tol or perp(b.p1) > tol:
        return None
    ta = (b.p0[0] - ax) * dx + (b.p0[1] - ay) * dy
    tb = (b.p1[0] - ax) * dx + (b.p1[1] - ay) * dy
    lo, hi = max(0.0, min(ta, tb)), min(a.length, max(ta, tb))
    ov = hi - lo
    if ov <= tol:
        return None
    same = (_close(a.p0, b.p0, tol) and _close(a.p1, b.p1, tol)) or (_close(a.p0, b.p1, tol) and _close(a.p1, b.p0, tol))
    mid = (lo + hi) / 2.0
    return ("duplicate" if same else "overlap", ov, (ax + dx * mid, ay + dy * mid))


def _arc_pair(a: Seg, b: Seg, tol):
    if math.hypot(a.center[0] - b.center[0], a.center[1] - b.center[1]) > tol or abs(a.r - b.r) > tol:
        return None
    s1, l1 = _ccw_interval(a)
    s2, l2 = _ccw_interval(b)
    ov = _ang_overlap(s1, l1, s2, l2) * a.r
    if ov <= tol:
        return None
    same = (_close(a.p0, b.p0, tol) and _close(a.p1, b.p1, tol)) or (_close(a.p0, b.p1, tol) and _close(a.p1, b.p0, tol))
    return ("duplicate" if same else "overlap", ov, a.mid())


def _close(p, q, tol):
    return math.hypot(p[0] - q[0], p[1] - q[1]) <= tol


# ---------------------------------------------------------------- topology
@dataclass
class Topology:
    loops: list = field(default_factory=list)         # closed loops incl. a possible virtual outer
    chains: list = field(default_factory=list)        # open chains
    dangling: list = field(default_factory=list)      # dict(x, y, layer, chain)
    junctions: list = field(default_factory=list)     # dict(x, y, degree)
    uncontained: list = field(default_factory=list)   # open chains not enclosed by a closed loop
    virtual: Loop | None = None
    dup_loops: int = 0
    stitch_count: int = 0

    @property
    def real_loops(self):
        return [lp for lp in self.loops if lp.kind != "virtual"]


def _cluster(P: np.ndarray, tol: float):
    n = len(P)
    parent = list(range(n))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    cell = max(tol, 1e-9)
    grid = defaultdict(list)
    for i, (x, y) in enumerate(P):
        grid[(int(math.floor(x / cell)), int(math.floor(y / cell)))].append(i)
    for i, (x, y) in enumerate(P):
        cx, cy = int(math.floor(x / cell)), int(math.floor(y / cell))
        for gx in (cx - 1, cx, cx + 1):
            for gy in (cy - 1, cy, cy + 1):
                for j in grid.get((gx, gy), ()):
                    if j > i and math.hypot(P[j][0] - x, P[j][1] - y) <= tol:
                        ri, rj = find(i), find(j)
                        if ri != rj:
                            parent[rj] = ri
    roots = {}
    ids = np.empty(n, dtype=int)
    for i in range(n):
        ids[i] = roots.setdefault(find(i), len(roots))
    return ids, len(roots)


def _make_loop(lid: int, kind: str, segs, closed: bool, sag: float, close_chord: bool = False) -> Loop:
    parts = []
    for s, rev in segs:
        p = s.pts(sag, rev)
        parts.append(p if not parts else p[1:])
    pts = np.vstack(parts) if parts else np.zeros((0, 2))
    length = sum(s.length for s, _ in segs)
    bbox = union_bbox(s.bbox() for s, _ in segs)
    layers = list(dict.fromkeys(s.layer for s, _ in segs))
    handles = list(dict.fromkeys(s.handle for s, _ in segs))
    lp = Loop(id=lid, kind=kind, layers=layers, segs=segs, pts=pts, length=length, bbox=bbox,
              closed=closed, handles=handles)
    if closed:
        if len(pts) and not np.allclose(pts[0], pts[-1]):
            lp.pts = np.vstack((pts, pts[:1]))
        total = sum(s.green(rev) for s, rev in segs)
        if close_chord:                      # branched trail: the missing shared edge is approximated by a chord
            ps = segs[0][0].p1 if segs[0][1] else segs[0][0].p0
            pe = segs[-1][0].p0 if segs[-1][1] else segs[-1][0].p1
            total += 0.5 * (pe[0] * ps[1] - ps[0] * pe[1])
        lp.area = abs(total)
        lp.circle = None if close_chord else _circle_equivalent(segs)
    else:
        lp.start = segs[0][0].p1 if segs[0][1] else segs[0][0].p0
        lp.end = segs[-1][0].p0 if segs[-1][1] else segs[-1][0].p1
    return lp


def _circle_equivalent(segs):
    """(cx, cy, r) if the loop is made of arcs that together form one full circle."""
    if not segs or any(s.kind != "arc" for s, _ in segs):
        return None
    c0, r0 = segs[0][0].center, segs[0][0].r
    for s, _ in segs:
        if math.hypot(s.center[0] - c0[0], s.center[1] - c0[1]) > 0.02 or abs(s.r - r0) > 0.02:
            return None
    total = sum(s.sweep * (-1 if rev else 1) for s, rev in segs)
    if abs(abs(total) - geom.TWO_PI) > 1e-3:
        return None
    if any(((s.sweep * (-1 if rev else 1)) * total) < 0 for s, rev in segs):
        return None
    return (c0[0], c0[1], r0)


def _circle_loop(lid: int, c, sag: float) -> Loop:
    pts = geom.arc_flatten(c.center[0], c.center[1], c.r, 0.0, geom.TWO_PI, sag)
    bbox = (c.center[0] - c.r, c.center[1] - c.r, c.center[0] + c.r, c.center[1] + c.r)
    return Loop(id=lid, kind="circle", layers=[c.layer], segs=[], pts=pts, length=c.length, bbox=bbox,
                area=math.pi * c.r ** 2, circle=(c.center[0], c.center[1], c.r), handles=[c.handle])


def build_topology(ext: Extraction, dups: Duplicates, cfg: Config) -> Topology:
    topo = Topology()
    tol, sag = cfg.tol, cfg.sag
    lid = 0
    closed_loops: list[Loop] = []

    # circles
    for c in ext.cut_circles():
        if c.idx in dups.drop_circles or c.length < cfg.zero_tol:
            continue
        closed_loops.append(_circle_loop(lid, c, sag))
        lid += 1
    # closed polylines / closed curves
    for gid, idxs in ext.groups.items():
        segs = [ext.segs[i] for i in idxs]
        if not segs or segs[0].role not in ("cut", "unknown"):
            continue
        if sum(s.length for s in segs) < cfg.zero_tol:
            continue
        closed_loops.append(_make_loop(lid, "polyline", [(s, False) for s in segs], True, sag))
        lid += 1

    # stitching
    stitch = [s for s in ext.cut_segs()
              if s.group is None and s.length >= cfg.zero_tol and s.idx not in dups.drop_segs]
    topo.stitch_count = len(stitch)
    chains: list[Loop] = []
    if stitch:
        P = np.array([p for s in stitch for p in (s.p0, s.p1)], dtype=float)
        ids, nn = _cluster(P, tol)
        coords = np.zeros((nn, 2))
        cnt = np.zeros(nn)
        for i, nid in enumerate(ids):
            coords[nid] += P[i]
            cnt[nid] += 1
        coords /= cnt[:, None]
        adj = defaultdict(list)                       # node -> [(seg k, reversed, other node)]
        for k in range(len(stitch)):
            na, nb = int(ids[2 * k]), int(ids[2 * k + 1])
            adj[na].append((k, False, nb))
            adj[nb].append((k, True, na))
        used: set = set()

        def walk(start):
            trail, node = [], start
            while True:
                nxt = next(((k, rev, oth) for k, rev, oth in adj[node] if k not in used), None)
                if nxt is None:
                    break
                used.add(nxt[0])
                trail.append((stitch[nxt[0]], nxt[1]))
                node = nxt[2]
            return trail, node

        trails = []
        deg = {n: len(v) for n, v in adj.items()}
        order = sorted(adj, key=lambda n: (0 if deg[n] == 1 else (1 if deg[n] % 2 else 2), n))
        for n in order:
            while any(k not in used for k, _, _ in adj[n]):
                trail, end = walk(n)
                if trail:
                    trails.append((trail, n, end))
        chain_len_at: dict = {}
        for trail, a, b in trails:
            if a == b:
                closed_loops.append(_make_loop(lid, "stitched", trail, True, sag))
            elif deg[a] >= 3 and deg[b] >= 3:
                # both ends sit on branch points (e.g. a shared divider edge): topologically closed, not dangling
                closed_loops.append(_make_loop(lid, "stitched", trail, True, sag, close_chord=True))
            else:
                ch = _make_loop(lid, "chain", trail, False, sag)
                chains.append(ch)
                chain_len_at[a] = chain_len_at[b] = ch.length
            lid += 1
        for n, v in deg.items():
            if v == 1:
                k = adj[n][0][0]
                topo.dangling.append({"x": float(coords[n][0]), "y": float(coords[n][1]),
                                      "layer": stitch[k].layer, "handle": stitch[k].handle,
                                      "chain_length": float(chain_len_at.get(n, 0.0))})
            elif v >= 3:
                topo.junctions.append({"x": float(coords[n][0]), "y": float(coords[n][1]), "degree": v})
    topo.chains = chains

    closed_loops = _dedupe_loops(closed_loops, tol, topo)
    _nest(closed_loops, topo, chains, tol)
    return topo


def _dedupe_loops(loops, tol, topo):
    if len(loops) < 2:
        return loops
    boxes = np.array([lp.bbox for lp in loops])
    drop = set()
    for i, j in geom.candidate_pairs(boxes, tol):
        a, b = loops[i], loops[j]
        if i in drop or j in drop:
            continue
        if (all(abs(a.bbox[k] - b.bbox[k]) <= 2 * tol for k in range(4))
                and abs(a.area - b.area) <= 1e-3 * max(a.area, 1.0) + 0.01
                and abs(a.length - b.length) <= 2 * tol + 1e-3 * a.length):
            drop.add(j)
    topo.dup_loops = len(drop)
    return [lp for k, lp in enumerate(loops) if k not in drop]


def _contains(outer: Loop, inner: Loop, tol: float) -> bool:
    ob, ib = outer.bbox, inner.bbox
    if not (ob[0] - tol <= ib[0] and ob[1] - tol <= ib[1] and ob[2] + tol >= ib[2] and ob[3] + tol >= ib[3]):
        return False
    if outer.kind == "virtual":
        return True
    return geom.point_in_polygon(inner.rep_point, outer.pts)


def _assign_depth(loops, tol):
    loops.sort(key=lambda lp: -lp.area)
    for i, lp in enumerate(loops):
        lp.depth, lp.parent = 0, None
        best = None
        for j in range(i):
            cand = loops[j]
            if cand.area > lp.area * (1 + 1e-9) + 1e-9 and _contains(cand, lp, tol):
                if best is None or cand.area < best.area:
                    best = cand
        if best is not None:
            lp.depth, lp.parent = best.depth + 1, best.id


def _nest(loops, topo, chains, tol):
    _assign_depth(loops, tol)
    tops = [lp for lp in loops if lp.depth == 0]
    unc = []
    for ch in chains:
        inside = any(_contains(t, ch, tol) and geom.point_in_polygon(ch.pts[len(ch.pts) // 2], t.pts) for t in tops)
        if not inside:
            unc.append(ch)
    topo.uncontained = unc
    if unc:
        ub = union_bbox(ch.bbox for ch in unc)
        w, h = ub[2] - ub[0], ub[3] - ub[1]
        if w > 1e-6 and h > 1e-6:
            rect = np.array([[ub[0], ub[1]], [ub[2], ub[1]], [ub[2], ub[3]], [ub[0], ub[3]], [ub[0], ub[1]]])
            v = Loop(id=-1, kind="virtual", layers=["(open boundary)"], segs=[], pts=rect, length=0.0,
                     bbox=ub, area=w * h * 1e6, closed=True)
            loops.append(v)
            topo.virtual = v
            _assign_depth(loops, tol)
    topo.loops = loops
