"""Define `PipelineResult`, the results of one run of the stages.

Both `run_pipeline` in api.py and `run_chain` in chain.py need the class. It has
its own module because api.py imports chain.py, so chain.py cannot import the
class from api.py.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from ..run_context import Issue
from .exporting import ExportingResult
from .massing import MassingResult
from .preprocessing import PreprocessingResult
from .thresholding import ThresholdingResult


@dataclass(frozen=True)
class PipelineResult:
    """Results of the stages of a run, or of those of one criterion in a chain.

    Attributes
    ----------
    preprocessing, thresholding, exporting, massing : stage result or None
        None for a stage that did not run.
    issues : tuple of Issue
        Warnings and notes for the user, in the order in which they were
        reported. They come from these stages and, if `run_pipeline` read the
        settings from a file, also from the check of the settings.
    """
    preprocessing: Optional[PreprocessingResult]
    thresholding: Optional[ThresholdingResult]
    exporting: Optional[ExportingResult]
    massing: Optional[MassingResult]
    issues: tuple[Issue, ...]
