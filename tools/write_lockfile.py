"""Write the package versions of this environment to the lockfiles.

A lockfile fixes the version of each package, so that every installation has
the versions with which the tests passed. Run the script after a package was
upgraded here and the tests have passed:

    .venv/Scripts/python.exe tools/write_lockfile.py [--hashes]

It writes requirements-lock.txt in install/. The file lists the packages that
pyproject.toml requires, with its extras dev and ui, and all packages that
these require in turn. An extra is an optional group of requirements. Other
packages in the environment are left out.

With --hashes, it also writes files with the SHA-256 hash of each download.
setup-urbansolarcarver.bat and .sh install from these files. Use the option
after every upgrade, or they keep the old versions. It needs the internet and
the program uv on PATH:

requirements-lock-hashed.txt
    The same versions, with the hashes of all their files on PyPI. For PyTorch,
    these are the files for Windows and Linux of three builds: the locked one,
    `setup_env.NEW_GPU_WHEELS` and the one for the processor.
requirements-linux-<build>-hashed.txt
    The packages that a CUDA build of PyTorch needs only on Linux, such as
    NVIDIA's libraries. There is one file for each of the two CUDA builds.

Notes
-----
The two files requirements-lock*.txt are made for the system and the Python
version on which the script runs. A package that only another system or Python
version needs is missing in them. With requirements-lock.txt, pip then chooses
its version. With the hashed lockfile, pip stops, because it accepts only
packages with a hash. This does not concern the packages in the files
requirements-linux-<build>-hashed.txt.
"""
import argparse
import importlib.util
import json
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.request
from collections.abc import Callable
from importlib.metadata import PackageNotFoundError, distribution
from pathlib import Path

from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

import tomllib

ROOT = Path(__file__).resolve().parents[1]
LOCKFILE = ROOT / "install" / "requirements-lock.txt"
HASHED_LOCKFILE = ROOT / "install" / "requirements-lock-hashed.txt"
_setup_spec = importlib.util.spec_from_file_location("setup_env", ROOT / "install" / "setup_env.py")
setup_env = importlib.util.module_from_spec(_setup_spec)
_setup_spec.loader.exec_module(setup_env)
# Parts of the names of PyTorch's files for Windows and Linux on 64-bit Intel
# and AMD processors. The setup scripts run only on these.
TORCH_PLATFORMS = ("-win_amd64.", "-manylinux_2_28_x86_64.")
TORCH_WHEEL_PAGE = "https://download.pytorch.org/whl/{build}/torch/"
EXTRAS = ("dev", "ui")


def project_requirements() -> list[str]:
    """Return the requirements of the project and of its `EXTRAS`."""
    with open(ROOT / "pyproject.toml", "rb") as file:
        project = tomllib.load(file)["project"]
    return project["dependencies"] + [text for extra in EXTRAS for text in project["optional-dependencies"][extra]]


def is_active(requirement: Requirement, extras: tuple[str, ...]) -> bool:
    """Return whether a requirement applies on this system.

    A requirement can have a condition, such as the operating system or an
    extra. `extras` are the extras that were requested for the package.
    """
    return requirement.marker is None or any(requirement.marker.evaluate({"extra": extra}) for extra in (*extras, ""))


def installed_versions(requirements: list[str]) -> dict[str, str]:
    """Return the installed version of each package that is needed.

    These are the required packages and all packages that they need in turn.

    Parameters
    ----------
    requirements : list of str
        Requirements to start with, as in pyproject.toml.

    Returns
    -------
    dict of str to str
        Version by package name. An ending such as +cu126 is left out.

    Raises
    ------
    SystemExit
        If a package is not installed.
    """
    versions: dict[str, str] = {}
    visited = set()

    def visit(text: str, wanted_by: str) -> None:
        requirement = Requirement(text)
        key = (canonicalize_name(requirement.name), tuple(sorted(requirement.extras)))
        if key in visited:
            return
        visited.add(key)
        try:
            package = distribution(requirement.name)
        except PackageNotFoundError:
            sys.exit(f"{requirement.name}, required by {wanted_by}, is not installed here: install it and run the tests first")
        versions[key[0]] = package.version.split("+")[0]
        for inner in package.requires or []:
            if is_active(Requirement(inner), key[1]):
                visit(inner, requirement.name)

    for text in requirements:
        visit(text, "pyproject.toml")
    return versions


def torch_wheels() -> str:
    """Return the build of the installed PyTorch, such as "cu126" or "cpu".

    It is read from the ending of the version, such as +cu126. Without an ending
    for CUDA, the result is "cpu". This is wrong for a CUDA build from PyPI,
    because its version has no ending.
    """
    local = distribution("torch").version.partition("+")[2]
    return local if re.fullmatch(r"cu\d+", local) else "cpu"


def lockfile_text(versions: dict[str, str], wheels: str) -> str:
    """Return the text of requirements-lock.txt."""
    python = ".".join(platform.python_version_tuple())
    header = [
        "# The versions the tests last passed on. Written by tools/write_lockfile.py; do not edit by hand.",
        f"# Python {python} on {platform.system()}. A pip constraints file: setup_env.py installs from it.",
        f"# torch-wheels: {wheels}",
    ]
    return "\n".join(header + [f"{name}=={versions[name]}" for name in sorted(versions)]) + "\n"


def pypi_hashes(name: str, version: str) -> list[str]:
    """Return the SHA-256 hashes of all files of a package version on PyPI.

    Raises
    ------
    urllib.error.HTTPError
        If PyPI does not have this version.
    SystemExit
        If the version has no files.
    """
    with urllib.request.urlopen(f"https://pypi.org/pypi/{name}/{version}/json", timeout=60) as response:
        release = json.load(response)
    hashes = sorted({file["digests"]["sha256"] for file in release["urls"]})
    if not hashes:
        sys.exit(f"PyPI has no files for {name}=={version}")
    return hashes


def torch_hashes(version: str, build: str) -> list[str]:
    """Return the SHA-256 hashes of one build of PyTorch for Windows and Linux.

    Raises
    ------
    SystemExit
        If the download page of the build has no file for one of the two
        systems.
    """
    with urllib.request.urlopen(TORCH_WHEEL_PAGE.format(build=build), timeout=60) as response:
        page = response.read().decode("utf-8").replace("%2B", "+")
    prefix = f"torch-{version}+{build}-"
    links = re.findall(r'/([^/"#]+\.whl)#sha256=([0-9a-f]{64})', page)
    found = {(filename, digest) for filename, digest in links if filename.startswith(prefix)}
    for platform_tag in TORCH_PLATFORMS:
        if not any(platform_tag in filename for filename, _ in found):
            sys.exit(f"{TORCH_WHEEL_PAGE.format(build=build)} has no {platform_tag.strip('-.')} file of torch {version}+{build}")
    return sorted({digest for filename, digest in found if any(tag in filename for tag in TORCH_PLATFORMS)})


def linux_cuda_versions(versions: dict[str, str], wheels: str) -> dict[str, str]:
    """Return the extra packages that a CUDA build of PyTorch needs on Linux.

    The program uv works out the requirements for Linux on any system.

    Parameters
    ----------
    versions : dict of str to str
        Locked versions by package name. uv must keep them.
    wheels : str
        Build of PyTorch, such as "cu126".

    Returns
    -------
    dict of str to str
        Version by package name, without the packages in `versions`.

    Raises
    ------
    SystemExit
        If uv is not installed.
    subprocess.CalledProcessError
        If uv fails, for example because no versions fit together.
    """
    uv = shutil.which("uv")
    if uv is None:
        sys.exit("--hashes needs uv on PATH to find the packages of torch's Linux CUDA build")
    with tempfile.TemporaryDirectory() as folder:
        constraints = Path(folder) / "constraints.txt"
        constraints.write_text("".join(f"{name}=={version}\n" for name, version in versions.items()), encoding="utf-8")
        output = Path(folder) / "linux.txt"
        subprocess.run([uv, "pip", "compile", str(ROOT / "pyproject.toml"), *[f"--extra={extra}" for extra in EXTRAS],
                        "-c", str(constraints), "--python-version", ".".join(platform.python_version_tuple()[:2]),
                        "--python-platform", "x86_64-manylinux_2_28", "--only-binary", ":all:",
                        "--index-strategy", "unsafe-best-match", "--extra-index-url", f"https://download.pytorch.org/whl/{wheels}",
                        "--no-header", "--no-annotate", "-q", "-o", str(output)], check=True)
        resolved = dict(line.split("==", 1) for line in output.read_text(encoding="utf-8").split() if "==" in line)
    return {name: version for name, version in resolved.items() if canonicalize_name(name) not in
            {canonicalize_name(known) for known in versions}}


def linux_cuda_lockfile_text(versions: dict[str, str], wheels: str, hashes_of: Callable[[str, str], list[str]]) -> str:
    """Return the text of the lockfile with the extra packages for Linux.

    `hashes_of` returns the hashes of a package from its name and version.
    """
    header = [
        f"# The packages the Linux {wheels} build of torch needs beyond requirements-lock-hashed.txt, with the SHA-256 of every file.",
        "# Written by tools/write_lockfile.py --hashes; do not edit by hand. setup_env.py --self-contained adds it on Linux",
        "# when it installs the CUDA build of torch.",
        f"# torch-wheels: {wheels}",
    ]
    blocks = [" \\\n".join([f"{name}=={versions[name]}"] + [f"    --hash=sha256:{digest}" for digest in hashes_of(name, versions[name])])
              for name in sorted(versions)]
    return "\n".join(header + blocks) + "\n"


def hashed_lockfile_text(versions: dict[str, str], wheels: str, hashes_of: Callable[[str, str], list[str]],
                         torch_hashes_of: Callable[[str, str], list[str]]) -> str:
    """Return the text of requirements-lock-hashed.txt.

    Parameters
    ----------
    versions : dict of str to str
        Version by package name.
    wheels : str
        Build of the installed PyTorch.
    hashes_of : callable
        Returns the hashes of a package from its name and version.
    torch_hashes_of : callable
        Returns the hashes of PyTorch from its version and build.
    """
    builds = [wheels] if wheels == "cpu" else [wheels, setup_env.NEW_GPU_WHEELS, "cpu"]
    header = [
        "# The versions of requirements-lock.txt with the SHA-256 of every file pip may download for them.",
        "# Written by tools/write_lockfile.py --hashes; do not edit by hand. setup_env.py --self-contained installs",
        "# from it with --require-hashes.",
        f"# torch-hashes: {' '.join(builds)}",
    ]
    blocks = []
    for name in sorted(versions):
        version = versions[name]
        if name == "torch":
            hashes = [digest for build in builds for digest in torch_hashes_of(version, build)]
        else:
            hashes = hashes_of(name, version)
        lines = [f"{name}=={version}"] + [f"    --hash=sha256:{digest}" for digest in hashes]
        blocks.append(" \\\n".join(lines))
    return "\n".join(header + blocks) + "\n"


def main() -> None:
    """Write the lockfiles."""
    parser = argparse.ArgumentParser(description="Write requirements-lock.txt from this environment.")
    parser.add_argument("--hashes", action="store_true",
                        help=f"also write {HASHED_LOCKFILE.name} (asks PyPI and PyTorch's wheel indexes)")
    args = parser.parse_args()
    versions = installed_versions(project_requirements())
    wheels = torch_wheels()
    LOCKFILE.write_text(lockfile_text(versions, wheels), encoding="utf-8", newline="\n")
    print(f"{LOCKFILE.name}: {len(versions)} packages")
    if args.hashes:
        text = hashed_lockfile_text(versions, wheels, pypi_hashes, torch_hashes)
        HASHED_LOCKFILE.write_text(text, encoding="utf-8", newline="\n")
        print(f"{HASHED_LOCKFILE.name}: {len(versions)} packages with their hashes")
        for build in ([] if wheels == "cpu" else [wheels, setup_env.NEW_GPU_WHEELS]):
            linux = linux_cuda_versions(versions, build)
            path = setup_env.linux_cuda_lockfile(build)
            path.write_text(linux_cuda_lockfile_text(linux, build, pypi_hashes), encoding="utf-8", newline="\n")
            print(f"{path.name}: {len(linux)} packages with their hashes")


if __name__ == "__main__":
    main()
