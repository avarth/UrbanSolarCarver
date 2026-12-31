"""Score and carve the maximum volume, and measure what the result keeps.

- carving.py: trace the rays of the test points and score the voxels they cross.
- scoring.py: the weights of the sky patches for each mode.
- column_postprocessing.py: rules for whole columns of voxels, such as the slope
  limit.
- performance_measure.py: the sun or sky that a carving keeps, for modes with
  weights.
- view_targets.py, view_measure.py, view_curve.py: the sight lines to a view,
  the view that is kept, and the view kept at each cutoff.
- access_evaluation.py: the sun or sky that each test point still receives.
- solar_check.py: Simulate studies.
"""
