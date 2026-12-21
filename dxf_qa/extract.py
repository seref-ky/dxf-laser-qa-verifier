"""Read a DXF document and turn its entities into the verifier's geometry model."""
from __future__ import annotations

import math
from collections import Counter, defaultdict
from dataclasses import dataclass, field

import ezdxf
import numpy as np
from ezdxf import recover

from .config import Config
from .model import Circ, Seg

ANNOTATION_TYPES = {"TEXT", "MTEXT", "DIMENSION", "LEADER", "MLEADER", "ATTRIB", "ATTDEF",
                    "POINT", "TOLERANCE", "VIEWPORT", "ARC_DIMENSION", "LARGE_RADIAL_DIMENSION"}
UNSUPPORTED_GEOMETRY = {"HATCH", "SOLID", "TRACE", "3DFACE", "MESH", "IMAGE", "WIPEOUT", "REGION",
                        "3DSOLID", "BODY", "XLINE", "RAY", "SHAPE", "SURFACE"}


@dataclass
class Extraction:
    segs: list = field(default_factory=list)
    circles: list = field(default_factory=list)
    groups: dict = field(default_factory=dict)          # gid -> [seg idx] (closed polylines etc.)
    layer_counts: dict = field(default_factory=lambda: defaultdict(Counter))
    layer_linetype: dict = field(default_factory=dict)
    layer_role: dict = field(default_factory=dict)
    ignored: Counter = field(default_factory=Counter)   # (etype, layer) -> count
    insunits: int = 0
    measurement: int = 1
    dxfversion: str = ""

    def cut_segs(self):
        return [s for s in self.segs if s.role in ("cut", "unknown")]

    def cut_circles(self):
        return [c for c in self.circles if c.role in ("cut", "unknown")]

    def bend_segs(self):
        return [s for s in self.segs if s.role == "bend"]


def load_document(path: str):
    """Read a DXF; fall back to ezdxf's recovery mode for slightly damaged files."""
    try:
        return ezdxf.readfile(path)
    except (ezdxf.DXFStructureError, UnicodeDecodeError):
        doc, _auditor = recover.readfile(path)
        return doc


def _flipped(e) -> bool:
    try:
        return e.dxf.hasattr("extrusion") and float(e.dxf.extrusion[2]) < 0
    except Exception:
        return False


class _Builder:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.ext = Extraction()
        self._vh = 0
        self._gid = 0

    # -- helpers ---------------------------------------------------------
    def _handle(self, e) -> str:
        h = getattr(e.dxf, "handle", None)
        if h:
            return str(h)
        self._vh += 1
        return f"v{self._vh}"

    def _role(self, layer: str) -> str:
        if layer not in self.ext.layer_role:
            self.ext.layer_role[layer] = self.cfg.classify_layer(layer)
        return self.ext.layer_role[layer]

    def _add_seg(self, **kw) -> Seg:
        s = Seg(idx=len(self.ext.segs), **kw)
        self.ext.segs.append(s)
        return s

    def _line(self, layer, etype, handle, p0, p1, group=None) -> Seg:
        return self._add_seg(kind="line", layer=layer, etype=etype, handle=handle, p0=p0, p1=p1,
                             length=math.hypot(p1[0] - p0[0], p1[1] - p0[1]), role=self._role(layer), group=group)

    def _arc(self, layer, etype, handle, c, r, a0, sweep, group=None) -> Seg:
        p0 = (c[0] + r * math.cos(a0), c[1] + r * math.sin(a0))
        p1 = (c[0] + r * math.cos(a0 + sweep), c[1] + r * math.sin(a0 + sweep))
        return self._add_seg(kind="arc", layer=layer, etype=etype, handle=handle, p0=p0, p1=p1,
                             length=r * abs(sweep), role=self._role(layer), center=c, r=r, a0=a0,
                             sweep=sweep, group=group)

    def _bulge_seg(self, layer, etype, handle, p, q, bulge, group=None):
        if abs(bulge) < 1e-12 or math.hypot(q[0] - p[0], q[1] - p[1]) < 1e-12:
            return self._line(layer, etype, handle, p, q, group)
        sweep = 4.0 * math.atan(bulge)
        chord = math.hypot(q[0] - p[0], q[1] - p[1])
        r = chord / (2.0 * math.sin(abs(sweep) / 2.0))
        mx, my = (p[0] + q[0]) / 2.0, (p[1] + q[1]) / 2.0
        nx, ny = -(q[1] - p[1]) / chord, (q[0] - p[0]) / chord          # left normal
        off = r * math.cos(abs(sweep) / 2.0) * (1.0 if bulge > 0 else -1.0)
        c = (mx + nx * off, my + ny * off)
        a0 = math.atan2(p[1] - c[1], p[0] - c[0])
        return self._arc(layer, etype, handle, c, r, a0, sweep, group)

    def _polyline(self, layer, etype, handle, verts, closed):
        """verts: list of (x, y, bulge)."""
        if len(verts) < 2:
            self.ext.ignored[(etype + " (<2 vertices)", layer)] += 1
            return
        n = len(verts)
        count = n if closed else n - 1
        group = None
        if closed:
            self._gid += 1
            group = self._gid
            self.ext.groups[group] = []
        for i in range(count):
            x0, y0, b = verts[i]
            x1, y1, _ = verts[(i + 1) % n]
            s = self._bulge_seg(layer, etype, handle, (x0, y0), (x1, y1), b, group)
            if group is not None:
                self.ext.groups[group].append(s.idx)

    def _curve(self, layer, etype, handle, pts, closed):
        if len(pts) < 2:
            return
        pts = np.asarray(pts, dtype=float)
        length = float(np.hypot(np.diff(pts[:, 0]), np.diff(pts[:, 1])).sum())
        group = None
        if closed:
            self._gid += 1
            group = self._gid
        s = self._add_seg(kind="curve", layer=layer, etype=etype, handle=handle,
                          p0=tuple(pts[0]), p1=tuple(pts[-1]), length=length, role=self._role(layer),
                          curve=pts, group=group)
        if group is not None:
            self.ext.groups[group] = [s.idx]

    # -- entity dispatch -------------------------------------------------
    def add_entity(self, e, depth: int = 0):
        et = e.dxftype()
        layer = str(e.dxf.layer) if e.dxf.hasattr("layer") else "0"
        if et == "INSERT":
            if depth > 5:
                self.ext.ignored[("INSERT (nesting too deep)", layer)] += 1
                return
            try:
                for ve in e.virtual_entities():
                    self.add_entity(ve, depth + 1)
            except Exception:
                self.ext.ignored[("INSERT (could not explode)", layer)] += 1
            return
        role = self._role(layer)
        self.ext.layer_counts[layer][et] += 1
        if role == "ignored":
            return
        h = self._handle(e)
        try:
            if et == "LINE":
                s, t = e.dxf.start, e.dxf.end
                self._line(layer, et, h, (float(s[0]), float(s[1])), (float(t[0]), float(t[1])))
            elif et == "CIRCLE":
                c = e.dxf.center
                cx = -float(c[0]) if _flipped(e) else float(c[0])
                self.ext.circles.append(Circ(len(self.ext.circles), layer, h, (cx, float(c[1])),
                                             float(e.dxf.radius), role))
            elif et == "ARC":
                c = e.dxf.center
                a, b = float(e.dxf.start_angle), float(e.dxf.end_angle)
                cx = float(c[0])
                if _flipped(e):
                    cx, a, b = -cx, 180.0 - b, 180.0 - a
                sweep = math.radians((b - a) % 360.0)
                self._arc(layer, et, h, (cx, float(c[1])), float(e.dxf.radius), math.radians(a), sweep)
            elif et == "LWPOLYLINE":
                fl = _flipped(e)
                verts = [((-x if fl else x), y, (-b if fl else b)) for x, y, b in e.get_points("xyb")]
                self._polyline(layer, et, h, verts, bool(e.closed))
            elif et == "POLYLINE":
                if e.is_2d_polyline or e.is_3d_polyline:
                    fl = e.is_2d_polyline and _flipped(e)
                    verts = []
                    for v in e.vertices:
                        loc = v.dxf.location
                        b = float(v.dxf.bulge) if v.dxf.hasattr("bulge") and e.is_2d_polyline else 0.0
                        verts.append(((-float(loc[0]) if fl else float(loc[0])), float(loc[1]), -b if fl else b))
                    self._polyline(layer, et, h, verts, bool(e.is_closed))
                else:
                    self.ext.ignored[("POLYLINE (mesh/polyface)", layer)] += 1
            elif et in ("ELLIPSE", "SPLINE"):
                pts = [(v.x, v.y) for v in e.flattening(0.01)]
                if et == "ELLIPSE":
                    closed = abs(abs(float(e.dxf.end_param) - float(e.dxf.start_param)) - 2 * math.pi) < 1e-6
                else:
                    closed = bool(e.closed)
                if closed and pts and math.hypot(pts[0][0] - pts[-1][0], pts[0][1] - pts[-1][1]) > 1e-9:
                    pts.append(pts[0])
                self._curve(layer, et, h, pts, closed)
            elif et in ANNOTATION_TYPES:
                pass
            elif et in UNSUPPORTED_GEOMETRY:
                self.ext.ignored[(et, layer)] += 1
            else:
                self.ext.ignored[(et, layer)] += 1
        except Exception as exc:                      # a malformed entity must not abort the run
            self.ext.ignored[(f"{et} (unreadable: {type(exc).__name__})", layer)] += 1


def extract(doc, cfg: Config) -> Extraction:
    b = _Builder(cfg)
    ext = b.ext
    ext.insunits = int(doc.header.get("$INSUNITS", 0) or 0)
    ext.measurement = int(doc.header.get("$MEASUREMENT", 1) or 0)
    ext.dxfversion = str(doc.dxfversion)
    for layer in doc.layers:
        ext.layer_linetype[str(layer.dxf.name)] = str(layer.dxf.linetype)
    for e in doc.modelspace():
        b.add_entity(e)
    return ext
