"""Version of the package, which results record.

It is written in pyproject.toml and read from the installed package. After a
change there, install the package again, or the earlier version is shown.

The stages and the studies must import the version from this module and not from
`urbansolarcarver`, whose `__init__.py` also imports `api`. That is a higher
layer, which they may not use (see docs/project-map.md).
"""
from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("urbansolarcarver")
except PackageNotFoundError:  # The source files are used without an installation.
    __version__ = "0+unknown"
