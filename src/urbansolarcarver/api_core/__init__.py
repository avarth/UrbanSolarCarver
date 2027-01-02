"""Run the stages of the calculation, from the maximum volume to floor plates.

The Background of thresholding.py and that of envelope/carving.py explain the
terms.

Contents
--------
- `preprocessing.py` scores each voxel by the sun, sky or view it blocks.
- `thresholding.py` decides which voxels are kept.
- `exporting.py` turns the kept voxels into a mesh, the envelope.
- `massing.py` stacks floor plates in the envelope. `massing_plan.py` decides
  which of them are built.
- `chain.py` carves for several criteria, one after the other.

Exporting and massing also write the run report, `run_report.md`.

Modules whose names begin with an underscore hold helpers of the stages.
"""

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