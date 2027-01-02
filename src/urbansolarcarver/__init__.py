"""Carve a building volume so that its surroundings keep sun, sky or view.

The maximum volume is the largest volume that a building may fill. It is divided
into cubes, called voxels. The test surfaces are those whose sun, sky or view
counts, such as the facades across the street. Voxels that take too much sun,
sky or view from the test surfaces are removed. What remains is the envelope, in
which the building can be designed.

`__all__` lists the public names. All except those for the settings are imported
at their first use, because torch and Warp take several seconds to load.
Commands such as `usc --help` therefore start quickly.
"""
from .package_version import __version__  # noqa: F401

__all__ = [
    "run_pipeline",
    "PipelineResult",
    "run_chain",
    "ChainResult",
    "stages_to_rerun",
    "preprocessing",
    "thresholding",
    "exporting",
    "massing",
    "PreprocessingResult",
    "ThresholdingResult",
    "ExportingResult",
    "MassingResult",
    "load_config",
    "load_chain",
    "ChainConfig",
    "Criterion",
    "build_config",
    "user_config",
]

# These imports do not load torch or Warp.
from .settings.chain_config import ChainConfig, Criterion, load_chain  # noqa: E402,F401
from .settings.load_config import build_config, load_config, user_config  # noqa: E402,F401

# Editors and type checkers read the imports under `TYPE_CHECKING`. Python does
# not run them.
from typing import TYPE_CHECKING  # noqa: E402

if TYPE_CHECKING:  # pragma: no cover
    from .api import (  # noqa: F401
        run_pipeline, PipelineResult, run_chain, ChainResult, stages_to_rerun,
        preprocessing, thresholding, exporting, massing,
        PreprocessingResult, ThresholdingResult, ExportingResult, MassingResult,
    )


def __getattr__(name):
    """Import a public name from `api` at its first use.

    Python calls this function if the module does not have the attribute `name`
    yet.

    Raises
    ------
    AttributeError
        If `name` is not in `__all__`.
    ImportError
        If PyTorch is not installed. The message says how to install it.
    """
    if name not in __all__:
        raise AttributeError(f"module 'urbansolarcarver' has no attribute {name!r}")
    try:
        import torch  # noqa: F401
    except ImportError as exc:
        # Without this, the error would come from a file deep in the package and
        # would not say how to install PyTorch.
        raise ImportError(
            "UrbanSolarCarver requires PyTorch, which is not installed. Run "
            "`python install/setup_env.py` from the repository: it installs the PyTorch "
            "build for your GPU driver (or the CPU build). See "
            "https://pytorch.org/get-started/locally/ to install it by hand."
        ) from exc
    from . import api
    value = getattr(api, name)
    globals()[name] = value  # Later uses do not call this function.
    return value
