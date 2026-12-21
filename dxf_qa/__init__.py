"""dxf_qa - pre-laser DXF QA verifier and cost-metrics CLI."""

__version__ = "1.0.0"

from .analyze import analyze  # noqa: E402,F401
from .config import Config  # noqa: E402,F401

__all__ = ["analyze", "Config", "__version__"]
