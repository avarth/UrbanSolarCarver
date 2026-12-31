"""Constants of the integer hash that spreads the sub-rays and the sight lines.

The hash lowbias32 (Chris Wellons) is written for NumPy in `sky_patches` and for
Warp in `warp_kernels`. Both must give the same numbers, because they compute
the same sub-rays. For torch it is written in `view_targets`, for the sight
lines.

References
----------
https://github.com/skeeto/hash-prospector
"""

# The two multipliers of lowbias32.
LOWBIAS32_M1 = 0x7FEB352D
LOWBIAS32_M2 = 0x846CA68B

# Mixed into the number of the test point when a ray to the sky is split.
SUB_RAY_SEED = 0x5EED1234
