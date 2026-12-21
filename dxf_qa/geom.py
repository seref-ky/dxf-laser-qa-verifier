"""Low-level 2D geometry helpers (numpy only)."""
from __future__ import annotations

import math

import numpy as np

TWO_PI = 2.0 * math.pi


def arc_flatten(cx: float, cy: float, r: float, a0: float, sweep: float, sag: float = 0.01) -> np.ndarray:
    """Polyline approximation of an arc (angles in rad, signed sweep), end points included."""
    if r <= 0:
        return np.array([[cx, cy], [cx, cy]])
    x = 1.0 - sag / r
    dtheta = 2.0 * math.acos(max(-1.0, min(1.0, x))) if x > -1.0 else math.pi
    dtheta = max(dtheta, TWO_PI / 720.0)
    n = max(2, int(math.ceil(abs(sweep) / dtheta)))
    t = a0 + sweep * np.linspace(0.0, 1.0, n + 1)
    return np.column_stack((cx + r * np.cos(t), cy + r * np.sin(t)))


def arc_bbox(cx: float, cy: float, r: float, a0: float, sweep: float) -> tuple[float, float, float, float]:
    """Exact bounding box of an arc (end points plus the quadrant points inside the sweep)."""
    lo, hi = min(a0, a0 + sweep), max(a0, a0 + sweep)
    angs = [a0, a0 + sweep]
    k0 = math.ceil(lo / (math.pi / 2.0))
    k1 = math.floor(hi / (math.pi / 2.0))
    angs += [k * math.pi / 2.0 for k in range(k0, k1 + 1)]
    xs = [cx + r * math.cos(a) for a in angs]
    ys = [cy + r * math.sin(a) for a in angs]
    return min(xs), min(ys), max(xs), max(ys)


def pts_bbox(pts: np.ndarray) -> tuple[float, float, float, float]:
    return float(pts[:, 0].min()), float(pts[:, 1].min()), float(pts[:, 0].max()), float(pts[:, 1].max())


def point_in_polygon(pt, poly: np.ndarray) -> bool:
    """Even-odd ray casting; ``poly`` is an (n, 2) array (closed or not)."""
    x, y = float(pt[0]), float(pt[1])
    xs, ys = poly[:, 0], poly[:, 1]
    xn, yn = np.roll(xs, -1), np.roll(ys, -1)
    cond = (ys > y) != (yn > y)
    with np.errstate(divide="ignore", invalid="ignore"):
        xint = xs + (y - ys) * (xn - xs) / (yn - ys)
    return bool(np.count_nonzero(cond & (x < xint)) % 2 == 1)


def pts_to_segments_min_dist(P: np.ndarray, A: np.ndarray, B: np.ndarray) -> np.ndarray:
    """Distance from every point of P (k, 2) to the nearest of the segments A[i]->B[i]."""
    P = np.atleast_2d(P)
    AB = B - A
    L2 = (AB ** 2).sum(axis=1)
    L2 = np.where(L2 == 0.0, 1.0, L2)
    out = np.empty(len(P))
    rows = max(1, int(2_000_000 // max(1, len(A))))
    for s in range(0, len(P), rows):
        Pc = P[s:s + rows]
        AP = Pc[:, None, :] - A[None, :, :]
        t = np.clip((AP * AB[None]).sum(axis=2) / L2[None], 0.0, 1.0)
        proj = A[None] + t[..., None] * AB[None]
        d = np.hypot(Pc[:, None, 0] - proj[..., 0], Pc[:, None, 1] - proj[..., 1])
        out[s:s + rows] = d.min(axis=1)
    return out


def dist_to_polylines(P: np.ndarray, polys: list[np.ndarray]) -> np.ndarray:
    """Minimum distance of each point in P to any of the polylines."""
    best = None
    for poly in polys:
        if len(poly) < 2:
            continue
        d = pts_to_segments_min_dist(P, poly[:-1], poly[1:])
        best = d if best is None else np.minimum(best, d)
    if best is None:
        return np.full(len(np.atleast_2d(P)), np.inf)
    return best


def resample(pts: np.ndarray, step: float, max_pts: int = 6000) -> np.ndarray:
    """Insert points so that consecutive samples are at most ``step`` apart."""
    if len(pts) < 2:
        return pts
    d = np.hypot(np.diff(pts[:, 0]), np.diff(pts[:, 1]))
    total = float(d.sum())
    step = max(step, total / max_pts) if total > 0 else step
    out = [pts[0]]
    for i, di in enumerate(d):
        k = max(1, int(math.ceil(di / step)))
        for j in range(1, k + 1):
            out.append(pts[i] + (pts[i + 1] - pts[i]) * (j / k))
    return np.array(out)


def candidate_pairs(boxes: np.ndarray, pad: float = 0.0) -> list[tuple[int, int]]:
    """Index pairs (i < j) whose bounding boxes (minx, miny, maxx, maxy), grown by ``pad``, overlap."""
    n = len(boxes)
    if n < 2:
        return []
    order = np.argsort(boxes[:, 0], kind="stable")
    xmin = boxes[order, 0] - pad
    xmax = boxes[order, 2] + pad
    pairs: list[tuple[int, int]] = []
    for a in range(n):
        i = order[a]
        # all later boxes starting before this one ends (in x)
        hi = int(np.searchsorted(xmin, xmax[a], side="right"))
        if hi <= a + 1:
            continue
        js = order[a + 1:hi]
        ok = (boxes[js, 1] - pad <= boxes[i, 3] + pad) & (boxes[js, 3] + pad >= boxes[i, 1] - pad)
        for j in js[ok]:
            pairs.append((int(min(i, j)), int(max(i, j))))
    return pairs


def chords_of(pts: np.ndarray) -> np.ndarray:
    """(n-1, 4) array of chords x0,y0,x1,y1 with zero-length chords removed."""
    c = np.hstack((pts[:-1], pts[1:]))
    keep = np.hypot(c[:, 2] - c[:, 0], c[:, 3] - c[:, 1]) > 1e-9
    return c[keep]


def proper_crossings(A: np.ndarray, B: np.ndarray, scale: float = 1.0):
    """Proper (interior) crossings between chord sets A (n,4) and B (m,4).

    Returns a list of (i, j, x, y). Touching end points and collinear overlaps are ignored.
    """
    out = []
    if len(A) == 0 or len(B) == 0:
        return out
    tol = 1e-9 * max(1.0, scale) ** 2
    b0 = B[None, :, 0:2]
    b1 = B[None, :, 2:4]
    rows = max(1, int(1_000_000 // max(1, len(B))))
    for s in range(0, len(A), rows):
        Ac = A[s:s + rows]
        a0 = Ac[:, None, 0:2]
        a1 = Ac[:, None, 2:4]

        def orient(p, q, r):
            return (q[..., 0] - p[..., 0]) * (r[..., 1] - p[..., 1]) - (q[..., 1] - p[..., 1]) * (r[..., 0] - p[..., 0])

        o1 = orient(a0, a1, b0)
        o2 = orient(a0, a1, b1)
        o3 = orient(b0, b1, a0)
        o4 = orient(b0, b1, a1)

        def sgn(o):
            return np.where(np.abs(o) < tol, 0, np.sign(o))

        hit = (sgn(o1) * sgn(o2) < 0) & (sgn(o3) * sgn(o4) < 0)
        for ii, jj in zip(*np.nonzero(hit)):
            t = o1[ii, jj] / (o1[ii, jj] - o2[ii, jj])
            bx0, by0, bx1, by1 = B[jj]
            out.append((s + int(ii), int(jj), float(bx0 + (bx1 - bx0) * t), float(by0 + (by1 - by0) * t)))
    return out


def min_width(pts: np.ndarray) -> float:
    """Smallest projected extent of a point set over directions in 0.5 deg steps (convex-hull width)."""
    ang = np.deg2rad(np.arange(0.0, 180.0, 0.5))
    d = np.column_stack((np.cos(ang), np.sin(ang)))
    proj = pts @ d.T
    return float((proj.max(axis=0) - proj.min(axis=0)).min())
