"""Configuration, material table and layer classification."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Optional

# Densities in g/cm^3
MATERIALS = {
    "steel": 7.85,
    "stainless": 7.93,
    "aluminum": 2.70,
}

# $INSUNITS codes (AutoCAD)
INSUNITS_NAMES = {
    0: "unitless", 1: "inches", 2: "feet", 3: "miles", 4: "millimeters", 5: "centimeters",
    6: "meters", 7: "kilometers", 8: "microinches", 9: "mils", 10: "yards", 11: "angstroms",
    12: "nanometers", 13: "microns", 14: "decimeters", 15: "decameters", 16: "hectometers",
    17: "gigameters", 18: "astronomical units", 19: "light years", 20: "parsecs",
}

_BEND_RE = re.compile(r"bend|fold|b[uü]k[uü]m|k[uü]vet", re.I)
_ANNO_RE = re.compile(r"note|dim|text|anno|title|label|defpoints|frame|border|centerline|center", re.I)
_CUT_RE = re.compile(r"cut|outer|hole|contour|profile|laser|outline|kes", re.I)


@dataclass
class Config:
    thickness: float = 3.0
    material: str = "steel"
    density: Optional[float] = None          # g/cm^3, overrides the material table
    tol: float = 0.01                        # endpoint stitching tolerance (mm)
    zero_tol: float = 0.05                   # entities shorter than this are degenerate (mm)
    min_hole_factor: float = 1.0             # min hole diameter = factor * thickness
    min_web_factor: float = 1.0              # min hole-edge / hole-hole web = factor * thickness
    max_gap: float = 2.0                     # dangling ends closer than this are reported as a "gap"
    sag: float = 0.01                        # chord error used when flattening arcs (mm)
    cut_layers: Optional[str] = None         # regex: force these layers to role "cut"
    bend_layers: Optional[str] = None        # regex: force these layers to role "bend"
    ignore_layers: Optional[str] = None      # regex: ignore these layers completely
    cut_speed: Optional[float] = None        # mm/min, optional time/cost estimate
    pierce_time: float = 0.0                 # seconds per pierce
    machine_rate: Optional[float] = None     # currency per hour of cutting time
    expect_units: str = "mm"
    extra: dict = field(default_factory=dict)

    @property
    def rho(self) -> float:
        return self.density if self.density else MATERIALS[self.material]

    @property
    def min_hole_d(self) -> float:
        return self.min_hole_factor * self.thickness

    @property
    def min_web(self) -> float:
        return self.min_web_factor * self.thickness

    def classify_layer(self, name: str) -> str:
        """Return one of: cut, bend, annotation, ignored, unknown."""
        if self.ignore_layers and re.search(self.ignore_layers, name, re.I):
            return "ignored"
        if self.bend_layers and re.search(self.bend_layers, name, re.I):
            return "bend"
        if self.cut_layers and re.search(self.cut_layers, name, re.I):
            return "cut"
        if _BEND_RE.search(name):
            return "bend"
        if _ANNO_RE.search(name):
            return "annotation"
        if _CUT_RE.search(name):
            return "cut"
        return "unknown"

    @staticmethod
    def name_hint(name: str) -> str:
        """Human hint such as outer / holes for the layer audit."""
        n = name.lower()
        if "outer" in n or "outline" in n or "profile" in n:
            return "outer contour"
        if "hole" in n:
            return "holes / inner cuts"
        return ""
