"""
Staged pipeline API of UrbanSolarCarver.

The three stages live in submodules:
 - preprocessing.py: voxelize, sample test surfaces, ray-trace scores
 - thresholding.py: smooth and threshold scores into a mask
 - exporting.py: mesh the mask and write the run report
 - massing.py: stacked floor plates that follow the footprint; massing_plan.py decides which modules are built
   (trimming to the rules, rules per site, the transfer), massing.py reads the envelope and writes the files
Private helpers for these stages are in `_util`, `_diagnostics` and
`_reporting`; the geometry code is in `urbansolarcarver.geometry.surface_sampling`,
`urbansolarcarver.rays.voxelization` and `urbansolarcarver.geometry.meshing`, and the
ray-tracing code in `urbansolarcarver.envelope.carving`.
"""

# Staged API
from .preprocessing import preprocessing, PreprocessingResult  # noqa: F401
from .thresholding import thresholding, ThresholdingResult     # noqa: F401
from .exporting import exporting, ExportingResult              # noqa: F401
from .massing import massing, MassingResult                    # noqa: F401

__all__ = [
    "preprocessing",
    "thresholding",
    "exporting",
    "massing",
    "PreprocessingResult",
    "ThresholdingResult",
    "ExportingResult",
    "MassingResult",
]