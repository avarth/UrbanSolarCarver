#!/usr/bin/env python3
"""Install Urban Solar Carver with its packages in an environment of its own.

The environment is a folder with a separate Python and its packages. The script
finds the NVIDIA graphics card and installs the PyTorch build that fits it. The
versions of all packages are those of requirements-lock.txt, with which the
tests last passed. Without an NVIDIA card, calculations run on the processor.

The script uses only the standard library of Python, because it runs before any
package is installed.

It needs Python 3.12 to 3.14, or a newer one with --latest:

    python install/setup_env.py [options]

Option --help lists the options. Two of them change how the setup works:

--latest
    Install the newest versions that pyproject.toml allows. They are not
    tested. This is for a Python or a graphics card that the locked versions do
    not support, or to try an upgrade (see CONTRIBUTING.md). It needs a new
    environment, for example with --venv-dir. In an existing one, pip keeps the
    installed versions that pyproject.toml allows.
--self-contained
    Keep the environment and all caches in the folder of the repository, and
    check every download. The package is not installed but runs from `src`.
    setup-urbansolarcarver.bat and .sh use this option. Of the other options,
    only --cpu and --dry-run work with it.

Notes
-----
Without --self-contained, the steps are:

1. Ask the graphics driver which CUDA version it supports.
2. Make the environment in `.venv`. If this path is too long for Windows, use
   ~/.usc-venv.
3. Upgrade pip and install PyTorch.
4. Install the other dependencies and the package. The package stays in this
   folder and runs from it, so the folder must not be moved or deleted. On
   Linux, PyTorch also needs NVIDIA's libraries and triton. Their versions are
   not fixed by requirements-lock.txt.
5. Check the installation and compile the Warp kernels.

CUDA is NVIDIA's platform for calculations on graphics cards. PyTorch publishes
a separate build for each CUDA version, such as cu126 for CUDA 12.6, and one
for the processor. Each build has its own download page, called an index.
"""

from __future__ import annotations

import argparse
import os
import platform
import re
import shutil
import subprocess
import sys
from pathlib import Path


VENV_DIR = ".venv"
REPOSITORY = Path(__file__).resolve().parents[1]
LOCKFILE = Path(__file__).resolve().parent / "requirements-lock.txt"
# The same versions with the SHA-256 hashes of their files. Both files are
# written by tools/write_lockfile.py.
HASHED_LOCKFILE = LOCKFILE.with_name("requirements-lock-hashed.txt")
# PyTorch build for graphics cards that the locked build does not support. The
# compute capability is NVIDIA's version number for a generation of cards. The
# locked cu126 build has code for 5.0 to 9.0. Newer cards, such as the RTX 50
# series, need a build for CUDA 13. That build has no code for cards below 7.5
# and needs NVIDIA driver 580 or newer. With the locked versions, only the newer
# cards therefore get it. Option --latest does not check the card.
NEW_GPU_WHEELS = "cu130"
NEW_GPU_CAPABILITY = (10, 0)


def linux_cuda_lockfile(build: str) -> Path:
    """Return the lockfile with the extra packages of a Linux build of PyTorch.

    On Linux, a CUDA build needs NVIDIA's libraries and triton as separate
    packages. `build` is its name, such as "cu126".
    """
    return LOCKFILE.with_name(f"requirements-linux-{build}-hashed.txt")
# File in .runtime with the version and hashes of PyTorch, for pip to read.
TORCH_REQUIREMENT_FILE = "torch-requirement.txt"
# numpy 2.5 and scipy 1.18 need Python 3.12.
MIN_PYTHON = (3, 12)
# Newest Python with which the locked versions were installed and tested.
MAX_LOCKED_PYTHON = (3, 14)

# Characters reserved for the longest path of a PyTorch file inside the
# environment. In torch 2.14.1 for Windows, it is a licence file with 145.
TORCH_PATH_HEADROOM = 170
# Longest path that Windows allows, unless long paths are turned on.
WINDOWS_MAX_PATH = 260

# Download pages of PyTorch by CUDA version. PyTorch stops adding new versions
# to the older pages: cu124 ends at torch 2.6 and cu128 at 2.11. A page for a
# new CUDA version must be added here.
CPU_WHEEL_INDEX = "https://download.pytorch.org/whl/cpu"
CUDA_WHEEL_INDEXES = {
    (11, 8): "https://download.pytorch.org/whl/cu118",
    (12, 1): "https://download.pytorch.org/whl/cu121",
    (12, 4): "https://download.pytorch.org/whl/cu124",
    (12, 6): "https://download.pytorch.org/whl/cu126",
    (12, 8): "https://download.pytorch.org/whl/cu128",
    (12, 9): "https://download.pytorch.org/whl/cu129",
    (13, 0): "https://download.pytorch.org/whl/cu130",
    (13, 2): "https://download.pytorch.org/whl/cu132",
}


def log(msg: str, level: str = "info"):
    """Print a message with the sign of its level: info, warn, error or ok."""
    prefix = {"info": "[+]", "warn": "[!]", "error": "[X]", "ok": "[OK]"}
    print(f"{prefix.get(level, '   ')} {msg}")


def run(cmd: list[str], check: bool = True, capture: bool = False, **kw):
    """Run a command.

    Parameters
    ----------
    cmd : list of str
        Program and its arguments.
    check : bool, default True
        Raise an error if the command fails.
    capture : bool, default False
        Return the result with its output. Otherwise the output is shown to the
        user and nothing is returned.

    Raises
    ------
    RuntimeError
        If a captured command fails. The message contains its error output.
    subprocess.CalledProcessError
        If another command fails.
    """
    if capture:
        r = subprocess.run(cmd, capture_output=True, text=True, **kw)
        if check and r.returncode != 0:
            raise RuntimeError(f"Command failed: {' '.join(cmd)}\n{r.stderr}")
        return r
    else:
        subprocess.run(cmd, check=check, **kw)


def detect_cuda_version() -> str | None:
    """Return the highest CUDA version that the graphics driver supports.

    It is read from the output of nvidia-smi, a program of the driver. An
    installed CUDA toolkit can have another version. The function also sets
    `DETECTED_COMPUTE_CAPABILITY`.

    Returns
    -------
    str or None
        Such as "12.6". None if there is no NVIDIA driver, or if the output does
        not contain the version.
    """
    nvidia_smi = shutil.which("nvidia-smi")
    if nvidia_smi is None:
        default = Path(r"C:\Program Files\NVIDIA Corporation\NVSMI\nvidia-smi.exe")
        if default.is_file():
            nvidia_smi = str(default)
        else:
            return None

    try:
        r = run([nvidia_smi], capture=True, check=False)
    except Exception:
        return None
    version = cuda_version_in(r.stdout)
    global DETECTED_COMPUTE_CAPABILITY
    DETECTED_COMPUTE_CAPABILITY = detect_compute_capability(nvidia_smi)
    if version is None and "NVIDIA-SMI" in r.stdout:
        log("nvidia-smi runs, but its output does not give the CUDA version this setup looks for; "
            "installing CPU-only PyTorch. Report this, with the first lines nvidia-smi prints.", "warn")
    return version


# Result of `detect_compute_capability`, set by `detect_cuda_version`.
DETECTED_COMPUTE_CAPABILITY: tuple[int, int] | None = None


def detect_compute_capability(nvidia_smi: str) -> tuple[int, int] | None:
    """Return the highest compute capability of the NVIDIA cards.

    This is NVIDIA's version number for a generation of graphics cards, such as
    (8, 6) for an RTX 3060. A PyTorch build runs only on the generations that it
    was compiled for. The result is None if nvidia-smi does not tell.
    """
    try:
        r = run([nvidia_smi, "--query-gpu=compute_cap", "--format=csv,noheader"], capture=True, check=False)
    except Exception:
        return None
    return compute_capability_in(r.stdout) if r.returncode == 0 else None


def compute_capability_in(query_output: str) -> tuple[int, int] | None:
    """Return the highest compute capability in an output of nvidia-smi.

    The output has a line such as "8.6" for each card. The result is None if
    there is no such line.
    """
    found = [(int(m.group(1)), int(m.group(2))) for m in re.finditer(r"^\s*(\d+)\.(\d+)\s*$", query_output, re.MULTILINE)]
    return max(found) if found else None


def cuda_version_in(nvidia_smi_output: str) -> str | None:
    """Return the CUDA version in an output of nvidia-smi, or None.

    Drivers before 610 write "CUDA Version: 12.6". Later ones write
    "CUDA UMD Version: 13.3".
    """
    m = re.search(r"CUDA(?: UMD)? Version:\s*(\d+\.\d+)", nvidia_smi_output)
    return m.group(1) if m else None


def _version_tuple(text: str) -> tuple[int, ...]:
    """Return a version such as "2.14.1+cu126" as (2, 14, 1)."""
    return tuple(int(part) for part in re.findall(r"\d+", text.split("+")[0]))


def newest_torch_on_index(index_url: str) -> tuple[int, ...] | None:
    """Return the newest PyTorch version on a download page.

    Only versions for this Python and this operating system count. The result is
    None if there are none, or if the page cannot be read.
    """
    try:
        r = run([sys.executable, "-m", "pip", "index", "versions", "torch",
                 "--index-url", index_url], capture=True, check=False, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return None
    m = re.search(r"^torch \(([^)]+)\)", r.stdout, re.MULTILINE)
    return _version_tuple(m.group(1)) if m else None


def resolve_torch_index(cuda_version: str | None, force_cpu: bool,
                        newest_torch_on=newest_torch_on_index) -> tuple[str, str]:
    """Return the download page with the newest PyTorch that the driver can run.

    A driver runs builds for its own CUDA version and for older ones. If two
    pages have the same PyTorch version, the page with the higher CUDA version
    is taken. The function does not check whether the build has code for the
    graphics card.

    Parameters
    ----------
    cuda_version : str or None
        Highest CUDA version of the driver. None means that there is no driver.
    force_cpu : bool
        Return the page for the processor in any case.
    newest_torch_on : callable, optional
        Function that returns the newest version on a page, or None if the page
        cannot be read.

    Returns
    -------
    index_url : str
        The page for the processor if there is no driver, if the driver is older
        than all pages, or if its version is not a number. If no page can be
        read, the page with the highest CUDA version that the driver supports.
    description : str
        Text for the user.
    """
    if force_cpu or cuda_version is None:
        return CPU_WHEEL_INDEX, "CPU-only"
    try:
        driver = tuple(int(part) for part in cuda_version.split(".")[:2])
    except ValueError:
        log(f"Unreadable CUDA version {cuda_version!r}, falling back to CPU", "warn")
        return CPU_WHEEL_INDEX, f"CPU-only (unreadable CUDA {cuda_version})"
    supported = sorted(cuda for cuda in CUDA_WHEEL_INDEXES if cuda <= driver)
    if not supported:
        log(f"CUDA {cuda_version} is older than every PyTorch wheel index, falling back to CPU", "warn")
        return CPU_WHEEL_INDEX, f"CPU-only (CUDA {cuda_version} too old)"
    log(f"Asking {len(supported)} PyTorch wheel indexes which torch they offer...")
    offers = {cuda: newest_torch_on(CUDA_WHEEL_INDEXES[cuda]) for cuda in supported}
    reachable = {cuda: version for cuda, version in offers.items() if version is not None}
    driver_text = ".".join(map(str, driver))
    if not reachable:
        cuda = supported[-1]
        log("No PyTorch wheel index could be asked; using the highest one the driver supports", "warn")
        return (CUDA_WHEEL_INDEXES[cuda],
                f"CUDA {driver_text} (cu{cuda[0]}{cuda[1]} wheels; the indexes could not be checked)")
    cuda = max(reachable, key=lambda c: (reachable[c], c))
    torch_text = ".".join(map(str, reachable[cuda]))
    return CUDA_WHEEL_INDEXES[cuda], f"CUDA {driver_text} (cu{cuda[0]}{cuda[1]} wheels, torch {torch_text})"


def locked_python_problem(version: tuple[int, int]) -> str | None:
    """Return the message for a Python that is too new for the locked versions.

    The result is None if `version` is not too new.
    """
    if version <= MAX_LOCKED_PYTHON:
        return None
    return (f"The tested package versions do not support Python {version[0]}.{version[1]}: use Python "
            f"{MAX_LOCKED_PYTHON[0]}.{MAX_LOCKED_PYTHON[1]} or older, or add --latest for the newest versions, "
            "which have not been tested.")


def locked_torch(lock_text: str, cuda_version: str | None, force_cpu: bool,
                 compute_capability: tuple[int, int] | None = None) -> tuple[str, str, str]:
    """Return the PyTorch version and build that belong to a lockfile.

    Parameters
    ----------
    lock_text : str
        Text of requirements-lock.txt. Its line `# torch-wheels:` names the
        build.
    cuda_version : str or None
        Highest CUDA version of the driver. None means that there is no driver.
    force_cpu : bool
        Take the build for the processor in any case.
    compute_capability : (int, int), optional
        Generation of the graphics card. From `NEW_GPU_CAPABILITY` on, the build
        is `NEW_GPU_WHEELS`, because the locked one has no code for such a card.

    Returns
    -------
    requirement : str
        Such as "torch==2.14.1".
    index_url : str
        Download page of the build. It is the page for the processor if there is
        no driver, if the driver is too old for the build, or if its version is
        not a number. It is also that page if `CUDA_WHEEL_INDEXES` does not
        contain the build.
    description : str
        Text for the user.

    Raises
    ------
    SystemExit
        If the lockfile does not name the version or the build of PyTorch.
    """
    torch = re.search(r"^torch==(\S+)$", lock_text, re.MULTILINE)
    wheels = re.search(r"^# torch-wheels: (\S+)$", lock_text, re.MULTILINE)
    if not torch or not wheels:
        log(f"{LOCKFILE.name} does not give torch and its wheels", "error")
        sys.exit(1)
    requirement = f"torch=={torch.group(1)}"
    build = wheels.group(1)
    if compute_capability is not None and compute_capability >= NEW_GPU_CAPABILITY and build != "cpu":
        build = NEW_GPU_WHEELS
        log(f"This GPU (compute capability {compute_capability[0]}.{compute_capability[1]}) needs the {build} build of torch")
    wheels = re.match(r"(\S+)", build)
    needed = [cuda for cuda, url in CUDA_WHEEL_INDEXES.items() if url.endswith("/" + build)]
    if force_cpu or cuda_version is None or not needed:
        return requirement, CPU_WHEEL_INDEX, f"CPU-only, torch {torch.group(1)}"
    try:
        driver = tuple(int(part) for part in cuda_version.split(".")[:2])
    except ValueError:
        return requirement, CPU_WHEEL_INDEX, f"CPU-only, torch {torch.group(1)} (unreadable CUDA {cuda_version})"
    if driver < needed[0]:
        log(f"CUDA {cuda_version} cannot run the locked {wheels.group(1)} wheels; using CPU wheels", "warn")
        if build == NEW_GPU_WHEELS:
            log("Update the NVIDIA driver (580 or newer for this GPU), then run setup again to use the GPU.", "warn")
        return requirement, CPU_WHEEL_INDEX, f"CPU-only, torch {torch.group(1)} (CUDA {cuda_version} too old)"
    return requirement, CUDA_WHEEL_INDEXES[needed[0]], f"{wheels.group(1)} wheels, torch {torch.group(1)}"


def install_choice(latest: bool, cuda_version: str | None, force_cpu: bool) -> tuple[str, list[str], list[str], str, str]:
    """Return how pip installs PyTorch and the other packages.

    Returns
    -------
    requirement : str
        PyTorch, with its version unless `latest` is set.
    torch_options : list of str
        Options of pip for PyTorch.
    constraints : list of str
        Options of pip that fix the versions of the other packages.
    index_url : str
        Download page of PyTorch.
    description : str
        Text for the user.
    """
    if latest:
        index_url, description = resolve_torch_index(cuda_version, force_cpu)
        return "torch", [], [], index_url, description
    requirement, index_url, description = locked_torch(LOCKFILE.read_text(encoding="utf-8"), cuda_version, force_cpu,
                                                       DETECTED_COMPUTE_CAPABILITY)
    # The dependencies of PyTorch are installed later, in their locked versions.
    # With PyTorch, pip would take newer ones from its download page.
    return requirement, ["--no-deps"], ["-c", str(LOCKFILE)], index_url, description


def venv_python(venv_dir: Path) -> Path:
    """Return the path of the Python in an environment."""
    if platform.system() == "Windows":
        return venv_dir / "Scripts" / "python.exe"
    return venv_dir / "bin" / "python"


def _windows_long_paths_enabled() -> bool:
    """Return whether Windows allows paths of more than 260 characters.

    The result is False if the setting cannot be read.
    """
    try:
        import winreg
        with winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE,
            r"SYSTEM\CurrentControlSet\Control\FileSystem",
        ) as key:
            value, _ = winreg.QueryValueEx(key, "LongPathsEnabled")
            return value == 1
    except OSError:
        return False


def resolve_venv_dir(requested: str | None) -> Path:
    """Return the folder for the environment.

    Some files of PyTorch have long paths. Without long paths in Windows, their
    installation fails if the folder of the environment has a long path too.

    Parameters
    ----------
    requested : str or None
        Folder that the user chose. It is always returned. If its path is too
        long, the user gets a warning.

    Returns
    -------
    Path
        Without a requested folder, `.venv` in the current folder. If that path
        is too long, .usc-venv in the home folder of the user.
    """
    if requested:
        venv_dir = Path(requested).resolve()
    else:
        venv_dir = Path(VENV_DIR).resolve()

    if platform.system() != "Windows":
        return venv_dir

    projected = len(str(venv_dir)) + TORCH_PATH_HEADROOM
    if projected <= WINDOWS_MAX_PATH or _windows_long_paths_enabled():
        return venv_dir

    if requested:
        log(f"venv path is {len(str(venv_dir))} chars; torch install may hit "
            f"the Windows 260-char path limit. Enable long paths "
            f"(LongPathsEnabled=1) if the install fails.", "warn")
        return venv_dir

    fallback = Path.home() / ".usc-venv"
    log(f"Repo path is too deep for an in-repo venv on this system: "
        f"{venv_dir}", "warn")
    log(f"Installing torch there would exceed the Windows 260-character "
        f"path limit (projected {projected} chars) and long-path support "
        f"is not enabled.", "warn")
    log(f"Using {fallback} instead.", "warn")
    log("To keep the venv in the repo: enable long paths (run as admin: "
        "reg add HKLM\\SYSTEM\\CurrentControlSet\\Control\\FileSystem "
        "/v LongPathsEnabled /t REG_DWORD /d 1) or pass --venv-dir.", "info")
    return fallback


def self_contained_venv(root: Path) -> Path:
    """Return the folder for the environment of a self-contained installation.

    It is always `.venv` in `root`, because such an installation keeps all its
    files in one folder.

    Raises
    ------
    SystemExit
        If the path is too long for the files of PyTorch. The message tells the
        user to move the folder.
    """
    venv_dir = root / VENV_DIR
    if platform.system() != "Windows":
        return venv_dir
    if len(str(venv_dir)) + TORCH_PATH_HEADROOM <= WINDOWS_MAX_PATH or _windows_long_paths_enabled():
        return venv_dir
    suggestion = Path(os.environ.get("LOCALAPPDATA", str(Path.home() / "AppData" / "Local"))) / "Programs" / "UrbanSolarCarver"
    sys.exit(f"[X] This folder's path is too long for PyTorch's files ({len(str(root))} characters):\n"
             f"    {root}\n"
             f"    Move this folder to a shorter path, for example {suggestion}, and run setup again.")


def without_users_pip_settings(environment: dict[str, str]) -> dict[str, str]:
    """Return environment variables without the user's settings for pip.

    PIP_TARGET and PIP_PREFIX would install outside the folder.
    PIP_EXTRA_INDEX_URL would add another source of packages.
    """
    return {key: value for key, value in environment.items() if not key.upper().startswith("PIP_")}


def torch_hashed_requirement(hashed_text: str, build: str) -> str:
    """Return the lines of the hashed lockfile for one build of PyTorch.

    Parameters
    ----------
    hashed_text : str
        Text of requirements-lock-hashed.txt.
    build : str
        Such as "cu126". It is added to the version: torch==2.14.1+cu126.

    Returns
    -------
    str
        Requirement for pip, with the hashes of all builds in the lockfile. pip
        accepts a file if its hash is one of them.

    Raises
    ------
    SystemExit
        If the text has no PyTorch with hashes.

    Notes
    -----
    The name of the build matters if the setup runs again, for example after the
    user has installed an NVIDIA driver. An installed 2.14.1+cpu satisfies
    torch==2.14.1, so without the name pip would keep the build for the
    processor.
    """
    block = re.search(r"^torch==(\S+)((?: \\\n    --hash=sha256:[0-9a-f]{64})+)", hashed_text, re.MULTILINE)
    if not block:
        sys.exit(f"[X] {HASHED_LOCKFILE.name} does not give torch with its hashes")
    return f"torch=={block.group(1)}+{build}{block.group(2)}\n"


def _base_prefix_of(vpy: Path) -> str | None:
    """Return the folder of the Python from which an environment was made.

    The result is None if the Python of the environment does not start.
    """
    try:
        r = subprocess.run([str(vpy), "-c", "import sys; print(sys.base_prefix)"], capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout.strip() if r.returncode == 0 else None


def venv_needs_making(vpy: Path, base_prefix: Path, base_prefix_of=_base_prefix_of) -> bool:
    """Return whether the environment must be made again.

    This is so if its Python `vpy` is missing or does not start. It is also so
    if the environment was made from a Python outside `base_prefix`. An
    environment stores the path of the Python from which it was made. The setup
    scripts keep that Python in the folder of the repository. If the folder is
    moved, the stored path is wrong and the environment does not start.
    """
    if not vpy.is_file():
        return True
    found = base_prefix_of(vpy)
    if found is None:
        return True
    return os.path.normcase(os.path.realpath(found)) != os.path.normcase(os.path.realpath(base_prefix))


def self_contained_plan(root: Path, vpy: Path, torch_requirement: str,
                        index_url: str, system: str | None = None) -> tuple[dict[str, str], list[list[str]]]:
    """Return the settings and commands of a self-contained installation.

    Nothing is run here.

    Parameters
    ----------
    root : Path
        Folder of the repository.
    vpy : Path
        Python of the environment.
    torch_requirement : str
        PyTorch with its version. It is only shown to the user. The command
        reads the version from .runtime/torch-requirement.txt, which the caller
        must write (see `torch_hashed_requirement`).
    index_url : str
        Download page of PyTorch.
    system : str, optional
        Operating system, as from platform.system(). None means this one.

    Returns
    -------
    environment : dict of str to str
        Environment variables to set. They keep the caches in .runtime/cache,
        and pip reads no settings file of the user.
    commands : list of list of str
        Two commands of pip: one for PyTorch and one for the other packages. For
        a CUDA build on Linux, the second also installs the packages in the file
        of `linux_cuda_lockfile`.

    Notes
    -----
    pip compares each download with the hashes in the lockfiles. It takes only
    ready-built packages (wheels). To build a package from its source code, pip
    would need further packages that are not checked.
    """
    cache = root / ".runtime" / "cache"
    environment = {
        "PIP_CACHE_DIR": str(cache / "pip"),
        "WARP_CACHE_PATH": str(cache / "warp"),
        "PIP_CONFIG_FILE": os.devnull,
        "PIP_DISABLE_PIP_VERSION_CHECK": "1",
        "PIP_NO_INPUT": "1",
    }
    pip = [str(vpy), "-m", "pip", "install", "--require-hashes", "--only-binary", ":all:"]
    torch_file = root / ".runtime" / TORCH_REQUIREMENT_FILE
    commands = [
        [*pip, "--no-deps", "--index-url", index_url, "-r", str(torch_file)],
        [*pip, "--index-url", "https://pypi.org/simple", "-r", str(root / "install" / HASHED_LOCKFILE.name)],
    ]
    if (system or platform.system()) == "Linux" and index_url != CPU_WHEEL_INDEX:
        build = index_url.rstrip("/").rsplit("/", 1)[-1]
        commands[1] += ["-r", str(root / "install" / linux_cuda_lockfile(build).name)]
    log(f"Locked torch: {torch_requirement}, from {index_url}")
    return environment, commands


def self_contained_install(args, cuda_version: str | None) -> None:
    """Install everything in the folder of the repository.

    Parameters
    ----------
    args : argparse.Namespace
        Options of the command line. Only `cpu` and `dry_run` are used.
    cuda_version : str or None
        Highest CUDA version of the graphics driver.
    """
    root = REPOSITORY
    venv_dir = self_contained_venv(root)
    requirement, index_url, desc = locked_torch(LOCKFILE.read_text(encoding="utf-8"), cuda_version, args.cpu,
                                                DETECTED_COMPUTE_CAPABILITY)
    log(f"PyTorch target: {desc}")
    vpy = venv_python(venv_dir)
    environment, commands = self_contained_plan(root, vpy, requirement, index_url)
    if args.dry_run:
        log("Dry run, would execute:", "info")
        print(f"  1. python -m venv {venv_dir}")
        for number, command in enumerate(commands, start=2):
            print(f"  {number}. {' '.join(command[1:])}")
        return
    for key in set(os.environ) - set(without_users_pip_settings(dict(os.environ))):
        del os.environ[key]
    os.environ.update(environment)
    torch_file = root / ".runtime" / TORCH_REQUIREMENT_FILE
    torch_file.parent.mkdir(parents=True, exist_ok=True)
    build = index_url.rstrip("/").rsplit("/", 1)[-1]
    torch_file.write_text(torch_hashed_requirement(HASHED_LOCKFILE.read_text(encoding="utf-8"), build), encoding="utf-8")

    if not vpy.is_file():
        log(f"Creating virtual environment in {venv_dir}")
        run([sys.executable, "-m", "venv", str(venv_dir)])
    elif venv_needs_making(vpy, Path(sys.base_prefix)):
        log(f"The virtual environment at {venv_dir} does not run on this folder's Python "
            "(the folder was moved, or it was made by another Python); making it again", "warn")
        run([sys.executable, "-m", "venv", "--clear", str(venv_dir)])
    else:
        log(f"Virtual environment already exists at {venv_dir}")
    if not vpy.is_file():
        log(f"venv creation failed: {vpy} not found", "error")
        sys.exit(1)

    log(f"Installing PyTorch ({desc}), checking every download against {HASHED_LOCKFILE.name}...")
    run(commands[0])
    log("Installing the other packages, checking every download...")
    run(commands[1])
    # The start scripts set the same path.
    os.environ["PYTHONPATH"] = str(root / "src")
    verify_and_warm_up(vpy)
    print()
    log("Setup complete.", "ok")
    print()
    print("  Start:     " + ("start-urbansolarcarver.bat" if platform.system() == "Windows" else "./start-urbansolarcarver.sh"))
    print("  Remove:    delete this folder; setup kept everything it made inside it.")
    print()


# Program that calculates the sky matrix of one day with gendaymtx, a program of
# Radiance that comes with the package pyradiance.
SKY_CHECK = (
    "from pathlib import Path; import torch, urbansolarcarver; "
    "from urbansolarcarver.sun_and_sky.sky_patches import compute_EPW_based_weights; "
    "epw = next((Path(urbansolarcarver.__file__).parent / 'example_projects' / 'weather').glob('*.epw')); "
    "w = compute_EPW_based_weights('irradiance', str(epw), list(range(4320, 4344)), torch.device('cpu')); "
    "assert w.shape == (145,) and float(w.sum()) > 0, w; print('sky OK')"
)


# Program that tests the graphics card with a small calculation. PyTorch reports
# a card as available even if its build has no code for that card.
GPU_CHECK = (
    "import torch\n"
    "from urbansolarcarver.compute_device import cuda_device_supported, unsupported_gpu_message\n"
    "if not torch.cuda.is_available():\n"
    "    print('gpu none')\n"
    "elif not cuda_device_supported(0):\n"
    "    print('gpu unsupported: ' + unsupported_gpu_message(0))\n"
    "else:\n"
    "    assert int((torch.arange(4, device='cuda') * 2).sum().item()) == 12\n"
    "    print('gpu OK')\n"
)


def verify_and_warm_up(vpy: Path) -> None:
    """Check the installation and compile the Warp kernels.

    Kernels are the functions that run on many threads at once, such as those
    that trace the rays. A problem with Warp, the graphics card or the kernels
    only gives a warning.

    Raises
    ------
    SystemExit
        If PyTorch or the package cannot be imported, or if the sky matrix
        cannot be calculated.
    """
    log("Verifying installation...")

    r = run([str(vpy), "-c",
             "import torch; "
             "print(f'PyTorch {torch.__version__}'); "
             "print(f'CUDA available: {torch.cuda.is_available()}'); "
             "print(f'Device: {torch.cuda.get_device_name(0) if torch.cuda.is_available() else \"CPU\"}')"
             ], capture=True, check=False)
    if r.returncode == 0:
        for line in r.stdout.strip().split("\n"):
            log(line, "ok")
    else:
        log("PyTorch import failed.", "error")
        print(r.stderr)
        if platform.system() == "Windows":
            log("PyTorch needs the Microsoft Visual C++ Redistributable (x64), which may be missing on this computer.", "error")
            log("Get it from Microsoft: https://aka.ms/vs/17/release/vc_redist.x64.exe (installing it needs administrator "
                "rights), then run setup again.", "error")
        sys.exit(1)

    r = run([str(vpy), "-c", "import warp; print(f'Warp {warp.__version__}')"],
            capture=True, check=False)
    if r.returncode == 0:
        log(r.stdout.strip(), "ok")
    else:
        log("Warp import failed; GPU kernels won't work", "warn")

    r = run([str(vpy), "-c",
             "from urbansolarcarver import load_config, run_pipeline; "
             "print('UrbanSolarCarver OK')"],
            capture=True, check=False)
    if r.returncode == 0:
        log(r.stdout.strip(), "ok")
    else:
        log("UrbanSolarCarver import failed.", "error")
        print(r.stderr)
        sys.exit(1)

    r = run([str(vpy), "-c", SKY_CHECK], capture=True, check=False)
    if r.returncode == 0 and "sky OK" in r.stdout:
        log("Sky matrix (Radiance gendaymtx) OK", "ok")
    else:
        log("The sky matrix of Solar energy and Solar heating could not be computed.", "error")
        print(r.stdout + r.stderr)
        sys.exit(1)

    r = run([str(vpy), "-c", GPU_CHECK], capture=True, check=False)
    if "gpu OK" in r.stdout:
        log("GPU runs PyTorch", "ok")
    elif "gpu none" in r.stdout:
        pass
    else:
        log("The GPU cannot run this PyTorch; UrbanSolarCarver will use the CPU.", "warn")
        print((r.stdout + r.stderr).strip())

    # Warp compiles the kernels at their first use, which can take half a
    # minute. It keeps them in the folder WARP_CACHE_PATH, or in a folder of its
    # own if this is not set. The start scripts set it to .runtime/cache/warp.
    # With them, the first carving is faster only after a setup with
    # --self-contained, which sets the same folder.
    log("Precompiling Warp compute kernels (one-time, cached)...")
    r = run([str(vpy), "-m", "urbansolarcarver.carver_cli", "warmup"], capture=True, check=False)
    if r.returncode == 0:
        log("Warp kernels compiled and cached", "ok")
    else:
        log("The Warp kernels could not be compiled. Runs will fail if the first run cannot compile them either.", "warn")
        print((r.stdout + r.stderr).strip())


def main():
    """Read the command line and install the package."""
    parser = argparse.ArgumentParser(
        description="Set up UrbanSolarCarver development environment"
    )
    parser.add_argument(
        "--cpu", action="store_true",
        help="Force CPU-only installation (skip CUDA detection)"
    )
    parser.add_argument(
        "--dry-run", action="store_true",
        help="Show what would be installed without doing anything"
    )
    parser.add_argument(
        "--venv-dir", default=None, metavar="PATH",
        help=f"Virtual environment location (default: {VENV_DIR}/ in the repo; "
             f"on Windows a short per-user path is used automatically when the "
             f"repo path is too deep for the 260-char limit)"
    )
    parser.add_argument(
        "--no-ui", action="store_true",
        help="Do not install the ui extra (the packages behind 'usc ui')"
    )
    parser.add_argument(
        "--latest", action="store_true",
        help=f"Install the newest versions pyproject.toml allows instead of those in {LOCKFILE.name}, which the tests last passed on"
    )
    parser.add_argument(
        "--self-contained", action="store_true",
        help=f"What setup-urbansolarcarver.bat and .sh run:.venv and every cache in this folder, never ~/.usc-venv; "
             f"every package checked against {HASHED_LOCKFILE.name}; the project runs from src"
    )
    args = parser.parse_args()
    # A path on the command line belongs to the folder where it was typed.
    if args.venv_dir:
        args.venv_dir = str(Path(args.venv_dir).resolve())
    os.chdir(REPOSITORY)

    if sys.version_info < MIN_PYTHON:
        log(f"Python >= {MIN_PYTHON[0]}.{MIN_PYTHON[1]} required, "
            f"found {sys.version_info[0]}.{sys.version_info[1]}", "error")
        sys.exit(1)
    log(f"Python {sys.version_info[0]}.{sys.version_info[1]}.{sys.version_info[2]}")
    problem = None if args.latest else locked_python_problem(sys.version_info[:2])
    if problem:
        log(problem, "error")
        sys.exit(1)

    cuda_version = detect_cuda_version()
    if cuda_version and not args.cpu:
        log(f"Detected CUDA {cuda_version}")
    elif args.cpu:
        log("CPU-only mode (--cpu flag)")
    else:
        log("No NVIDIA GPU detected; installing CPU-only PyTorch", "warn")

    if args.self_contained:
        if args.latest or args.venv_dir:
            log("--self-contained takes the locked versions and .venv in this folder: leave out --latest and --venv-dir", "error")
            sys.exit(1)
        self_contained_install(args, cuda_version)
        return

    torch_requirement, torch_options, constraints, index_url, desc = install_choice(args.latest, cuda_version, args.cpu)
    log(f"PyTorch target: {desc}")
    log(f"Index URL: {index_url}")

    venv_dir = resolve_venv_dir(args.venv_dir)
    install_target = ".[dev]" if args.no_ui else ".[dev,ui]"

    if args.dry_run:
        log("Dry run, would execute:", "info")
        print(f"  1. python -m venv {venv_dir}")
        print(f"  2. pip install {' '.join([torch_requirement, *torch_options])} --index-url {index_url}")
        print(f"  3. pip install {' '.join(constraints + ['-e', install_target])}")
        return

    vpy = venv_python(venv_dir)
    if not vpy.is_file():
        log(f"Creating virtual environment in {venv_dir}")
        run([sys.executable, "-m", "venv", str(venv_dir)])
    else:
        log(f"Virtual environment already exists at {venv_dir}")

    if not vpy.is_file():
        log(f"venv creation failed: {vpy} not found", "error")
        sys.exit(1)

    log("Upgrading pip...")
    run([str(vpy), "-m", "pip", "install", "--upgrade", "pip", "--quiet"])

    log(f"Installing PyTorch ({desc})...")
    run([str(vpy), "-m", "pip", "install",
         torch_requirement, *torch_options, "--index-url", index_url, "--quiet"])

    log("Installing UrbanSolarCarver and dependencies...")
    run([str(vpy), "-m", "pip", "install", *constraints, "-e", install_target, "--quiet"])

    verify_and_warm_up(vpy)

    print()
    log("Setup complete.", "ok")
    print()
    print(f"  Activate:  {venv_dir}\\Scripts\\activate" if platform.system() == "Windows"
          else f"  Activate:  source {venv_dir}/bin/activate")
    print("  CLI:       urbansolarcarver --help")
    if not args.no_ui:
        launcher = "start-urbansolarcarver.bat" if platform.system() == "Windows" else "./start-urbansolarcarver.sh"
        print(f"  Browser:   {launcher}  (or: usc ui)")
    print()


if __name__ == "__main__":
    main()
