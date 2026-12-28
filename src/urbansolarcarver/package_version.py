"""The version of the package, for every module that writes or shows it.

It is written once, in pyproject.toml, and read from the installed distribution's metadata. The stages and Simulate, which record it
in their results, import it from here: importing it from the package itself would reach the layers above them.
"""
from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("urbansolarcarver")
except PackageNotFoundError:  # a source tree that was never installed
    __version__ = "0+unknown"
