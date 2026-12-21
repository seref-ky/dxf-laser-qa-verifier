"""Geometry model: segments, circles and closed loops."""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Optional

import numpy as np

from . import geom

Point = tuple


@dataclass
class Seg:
    """A directed line / arc / flattened-curve segment."""
    idx: int
    kind: str                     # line | arc | curve
    layer: str
    etype: str
    handle: str
    p0: Point
    p1: Point
    length: float
    role: str = "cut"
    center: Optional[Point] = None
    r: float = 0.0
    a0: float = 0.0               # start angle (rad)
    sweep: float = 0.0            # signed sweep (rad), + = counter-clockwise
    curve: Optional[np.ndarray] = None
    group: Optional[int] = None   # id of the closed polyline group the segment belongs to

    def mid(self) -> Point:
        if self.kind == "arc":
            a = self.a0 + self.sweep / 2.0
            return (self.center[0] + self.r * math.cos(a), self.center[1] + self.r * math.sin(a))
        if self.kind == "curve":
            return tuple(self.curve[len(self.curve) // 2])
        return ((self.p0[0] + self.p1[0]) / 2.0, (self.p0[1] + self.p1[1]) / 2.0)

    def bbox(self):
        if self.kind == "arc":
            return geom.arc_bbox(self.center[0], self.center[1], self.r, self.a0, self.sweep)
        if self.kind == "curve":
            return geom.pts_bbox(self.curve)
        return (min(self.p0[0], self.p1[0]), min(self.p0[1], self.p1[1]),
                max(self.p0[0], self.p1[0]), max(self.p0[1], self.p1[1]))

    def pts(self, sag: float, rev: bool = False) -> np.ndarray:
        if self.kind == "arc":
            p = geom.arc_flatten(self.center[0], self.center[1], self.r, self.a0, self.sweep, sag)
        elif self.kind == "curve":
            p = self.curve
        else:
            p = np.array([self.p0, self.p1], dtype=float)
        return p[::-1] if rev else p

    def green(self, rev: bool = False) -> float:
        """Contribution 0.5 * integral(x dy - y dx) of the forward path (negated if reversed)."""
        if self.kind == "arc":
            cx, cy = self.center
            v = 0.5 * (self.r ** 2 * self.sweep + cx * (self.p1[1] - self.p0[1]) - cy * (self.p1[0] - self.p0[0]))
        elif self.kind == "curve":
            c = self.curve
            v = 0.5 * float(np.sum(c[:-1, 0] * c[1:, 1] - c[1:, 0] * c[:-1, 1]))
        else:
            v = 0.5 * (self.p0[0] * self.p1[1] - self.p1[0] * self.p0[1])
        return -v if rev else v


@dataclass
class Circ:
    idx: int
    layer: str
    handle: str
    center: Point
    r: float
    role: str = "cut"

    @property
    def length(self) -> float:
        return 2.0 * math.pi * self.r


@dataclass
class Loop:
    """A closed (or, with ``closed=False``, open) chain of segments."""
    id: int
    kind: str                                   # circle | polyline | stitched | chain | virtual
    layers: list
    segs: list                                  # [(Seg, reversed)]
    pts: np.ndarray                             # flattened outline (closed loops: first == last)
    length: float
    bbox: tuple
    area: float = 0.0
    closed: bool = True
    circle: Optional[tuple] = None              # (cx, cy, r) for circle-like loops
    handles: list = field(default_factory=list)
    depth: int = 0
    parent: Optional[int] = None
    start: Optional[Point] = None               # open chains only
    end: Optional[Point] = None

    @property
    def layer(self) -> str:
        return self.layers[0] if self.layers else "?"

    @property
    def rep_point(self):
        if self.circle:
            return (self.circle[0], self.circle[1])
        return (float(self.pts[0, 0]), float(self.pts[0, 1]))

    @property
    def center(self) -> Point:
        if self.circle:
            return (self.circle[0], self.circle[1])
        return ((self.bbox[0] + self.bbox[2]) / 2.0, (self.bbox[1] + self.bbox[3]) / 2.0)

    @property
    def is_hole(self) -> bool:
        return self.closed and self.kind != "virtual" and self.depth % 2 == 1


def union_bbox(boxes):
    boxes = list(boxes)
    if not boxes:
        return None
    return (min(b[0] for b in boxes), min(b[1] for b in boxes),
            max(b[2] for b in boxes), max(b[3] for b in boxes))
