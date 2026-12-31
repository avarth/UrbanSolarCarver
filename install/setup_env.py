#!/usr/bin/env python3
"""
UrbanSolarCarver: Environment Setup
===================================

One-command bootstrap: creates a virtual environment, detects your GPU,
installs the correct PyTorch build, and installs UrbanSolarCarver with
all dependencies, at the versions the tests last passed on.

Usage
-----
    python install/setup_env.py                   # auto-detect GPU, install everything
    python install/setup_env.py --cpu             # force CPU-only (no CUDA)
    python install/setup_env.py --dry-run         # show what would be installed
    python install/setup_env.py --no-ui           # leave out the browser UI (the ui extra)
    python install/setup_env.py --venv-dir PATH   # put the virtual environment at PATH
    python install/setup_env.py --latest          # the newest versions pyproject.toml allows, not tested

Requirements
------------
- Python >= 3.12 (system or conda); 3.12 to 3.14 for the locked versions, newer with --latest
- NVIDIA GPU + driver (optional, for CUDA acceleration)

What this script does
---------------------
1. Creates  .venv/  in the repo if it doesn't exist (on Windows, falls back to
   ~/.usc-venv when the repo path is too deep for the 260-character path limit)
2. Reads the CUDA version supported by the driver from  nvidia-smi
3. Takes the torch version and wheel index in requirements-lock.txt
4. Upgrades pip and installs that PyTorch
5. Installs UrbanSolarCarver in editable mode with its dependencies, including
   warp-lang and the ui extra for  usc ui  (pip install -c requirements-lock.txt
   -e .[dev,ui]; with --no-ui: .[dev])
6. Verifies that torch, warp and urbansolarcarver import
7. Precompiles the Warp kernels so the first run does not pay the compile time

With --latest, step 3 instead asks the PyTorch wheel indexes the driver can run
which torch they offer and picks the newest, and step 5 takes the newest versions
pyproject.toml allows. Use it for a Python or a GPU too new for the locked versions,
or to try an upgrade (see CONTRIBUTING.md).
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

# ── Constants ──────────────────────────────────────────────────────────

VENV_DIR = ".venv"
REPOSITORY = Path(__file__).resolve().parents[1]  # this file is in install/; the venv and the package are the repository's
LOCKFILE = Path(__file__).resolve().parent / "requirements-lock.txt"
HASHED_LOCKFILE = LOCKFILE.with_name("requirements-lock-hashed.txt")  # tools/write_lockfile.py --hashes
# The torch build for GPUs newer than the locked build has code for. The locked cu126 build stops at sm_90 (RTX 40, H100);
# compute capability 10 and up (RTX 50, B200) needs a CUDA 13 build, which in turn drops GPUs older than Turing (sm_75), so
# it is chosen only for those GPUs. It needs NVIDIA driver 580 or newer.
NEW_GPU_WHEELS = "cu130"
NEW_GPU_CAPABILITY = (10, 0)


def linux_cuda_lockfile(build: str) -> Path:
    """What torch's Linux *build* (cu126, cu130) needs beyond the hashed lockfile: the nvidia libraries and triton."""
    return LOCKFILE.with_name(f"requirements-linux-{build}-hashed.txt")
TORCH_REQUIREMENT_FILE = "torch-requirement.txt"  # the torch block of HASHED_LOCKFILE, in .runtime
MIN_PYTHON = (3, 12)  # numpy 2.5 and scipy 1.18 need it
MAX_LOCKED_PYTHON = (3, 14)  # the newest Python the locked versions were installed and tested on

# Deepest path the torch wheel creates under site-packages (its dist-info
# license tree nests ~160 chars); used to predict Windows MAX_PATH failures.
TORCH_PATH_HEADROOM = 170
WINDOWS_MAX_PATH = 260

# PyTorch's wheel indexes, by the CUDA version their wheels need.  PyTorch
# stops publishing to older indexes (cu124 ends at torch 2.6, cu128 at 2.11),
# so the installer asks every index the driver can run which torch it offers
# and takes the newest (see resolve_torch_index).  Add new indexes here.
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

# ── Helpers ────────────────────────────────────────────────────────────

def log(msg: str, level: str = "info"):
    prefix = {"info": "[+]", "warn": "[!]", "error": "[X]", "ok": "[OK]"}
    print(f"{prefix.get(level, '   ')} {msg}")


def run(cmd: list[str], check: bool = True, capture: bool = False, **kw):
    """Run a subprocess, optionally capturing output."""
    if capture:
        r = subprocess.run(cmd, capture_output=True, text=True, **kw)
        if check and r.returncode != 0:
            raise RuntimeError(f"Command failed: {' '.join(cmd)}\n{r.stderr}")
        return r
    else:
        subprocess.run(cmd, check=check, **kw)


def detect_cuda_version() -> str | None:
    """
    Read the highest CUDA version the installed NVIDIA driver supports,
    as printed by nvidia-smi (this is not the CUDA toolkit version).
    Returns a string like "12.6", or None if no GPU / driver is found.
    """
    nvidia_smi = shutil.which("nvidia-smi")
    if nvidia_smi is None:
        # Windows: try default install location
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


DETECTED_COMPUTE_CAPABILITY: tuple[int, int] | None = None    # set by detect_cuda_version


def detect_compute_capability(nvidia_smi: str) -> tuple[int, int] | None:
    """The highest compute capability of the NVIDIA GPUs (8.6 for an RTX 3060), or None when nvidia-smi cannot say."""
    try:
        r = run([nvidia_smi, "--query-gpu=compute_cap", "--format=csv,noheader"], capture=True, check=False)
    except Exception:
        return None
    return compute_capability_in(r.stdout) if r.returncode == 0 else None


def compute_capability_in(query_output: str) -> tuple[int, int] | None:
    """The highest of the "major.minor" lines nvidia-smi's compute_cap query prints, or None."""
    found = [(int(m.group(1)), int(m.group(2))) for m in re.finditer(r"^\s*(\d+)\.(\d+)\s*$", query_output, re.MULTILINE)]
    return max(found) if found else None


def cuda_version_in(nvidia_smi_output: str) -> str | None:
    """The CUDA version in nvidia-smi's header: "CUDA Version: 12.6" before driver 610, "CUDA UMD Version: 13.3" from it."""
    m = re.search(r"CUDA(?: UMD)? Version:\s*(\d+\.\d+)", nvidia_smi_output)
    return m.group(1) if m else None


def _version_tuple(text: str) -> tuple[int, ...]:
    """(2, 14, 1) for "2.14.1" or "2.14.1+cu126"."""
    return tuple(int(part) for part in re.findall(r"\d+", text.split("+")[0]))


def newest_torch_on_index(index_url: str) -> tuple[int, ...] | None:
    """The newest torch version *index_url* offers for this Python and
    platform (asked with ``pip index versions``), or None if it cannot be
    asked (no network, old pip, nothing for this platform)."""
    try:
        r = run([sys.executable, "-m", "pip", "index", "versions", "torch",
                 "--index-url", index_url], capture=True, check=False, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return None
    m = re.search(r"^torch \(([^)]+)\)", r.stdout, re.MULTILINE)
    return _version_tuple(m.group(1)) if m else None


def resolve_torch_index(cuda_version: str | None, force_cpu: bool,
                        newest_torch_on=newest_torch_on_index) -> tuple[str, str]:
    """Return (index_url, description) for the driver's CUDA version.

    Among the wheel indexes whose CUDA version the driver supports (drivers
    run wheels built for their CUDA version or older), the one offering the
    newest torch wins, the higher CUDA version breaking ties.  When no index
    can be asked, the highest supported one is used.  No driver, a forced
    CPU install, or a driver older than every index gives CPU wheels.
    *newest_torch_on* maps an index URL to its newest torch version, or None.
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
    """What to tell the user when a locked install cannot work on Python *version*, else None."""
    if version <= MAX_LOCKED_PYTHON:
        return None
    return (f"The tested package versions do not support Python {version[0]}.{version[1]}: use Python "
            f"{MAX_LOCKED_PYTHON[0]}.{MAX_LOCKED_PYTHON[1]} or older, or add --latest for the newest versions, "
            "which have not been tested.")


def locked_torch(lock_text: str, cuda_version: str | None, force_cpu: bool,
                 compute_capability: tuple[int, int] | None = None) -> tuple[str, str, str]:
    """Return (requirement, index_url, description) of the torch in *lock_text*.

    The wheels are those the lockfile names, or NEW_GPU_WHEELS for a GPU of
    *compute_capability* NEW_GPU_CAPABILITY or higher, which the locked build
    has no code for. The driver must run them (drivers run wheels built for
    their CUDA version or older); otherwise, as with no driver or a forced
    CPU install, the same torch version comes as CPU wheels.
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
    """Return (torch requirement, its pip options, the pip constraints, index_url, description)."""
    if latest:
        index_url, description = resolve_torch_index(cuda_version, force_cpu)
        return "torch", [], [], index_url, description
    requirement, index_url, description = locked_torch(LOCKFILE.read_text(encoding="utf-8"), cuda_version, force_cpu,
                                                       DETECTED_COMPUTE_CAPABILITY)
    # --no-deps: torch's dependencies come next, under the constraints; its wheel index would give newer ones.
    return requirement, ["--no-deps"], ["-c", str(LOCKFILE)], index_url, description


def venv_python(venv_dir: Path) -> Path:
    """Return path to the venv's Python executable."""
    if platform.system() == "Windows":
        return venv_dir / "Scripts" / "python.exe"
    return venv_dir / "bin" / "python"


def _windows_long_paths_enabled() -> bool:
    """True if Windows has long-path support enabled in the registry."""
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
    """Pick the venv location, avoiding Windows MAX_PATH failures.

    The torch wheel's dist-info tree nests deeply enough that extracting it
    into a venv under a long repo path exceeds MAX_PATH (WinError 206,
    'filename too long') unless long-path support is enabled.  Predict that
    before pip dies mid-install: if the default in-repo .venv would be too
    deep and long paths are off, fall back to a short per-user location.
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
        # Explicit choice: respect it, but tell the user what's coming.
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


# ── Self-contained install (setup-urbansolarcarver.bat) ───────────────

def self_contained_venv(root: Path) -> Path:
    """The venv of a self-contained install: always ``root/.venv``.

    There is no fallback outside the folder: when the path is too long for
    torch's deepest file and Windows long paths are off, stop before
    anything is downloaded and say to move the folder.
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
    """*environment* without any PIP_* variable: a user-set PIP_TARGET or PIP_PREFIX would install outside the folder,
    PIP_EXTRA_INDEX_URL would add an index. The self-contained install then sets its own."""
    return {key: value for key, value in environment.items() if not key.upper().startswith("PIP_")}


def torch_hashed_requirement(hashed_text: str, build: str) -> str:
    """The torch block of the hashed lockfile, pinned to *build* (``torch==2.14.1+cu126``), with every hash of both builds.

    The +build pin makes a second setup replace an installed build of the same
    version: an installed 2.14.1+cpu satisfies ``torch==2.14.1``, so after an
    NVIDIA driver is installed pip would otherwise keep the CPU build.
    """
    block = re.search(r"^torch==(\S+)((?: \\\n    --hash=sha256:[0-9a-f]{64})+)", hashed_text, re.MULTILINE)
    if not block:
        sys.exit(f"[X] {HASHED_LOCKFILE.name} does not give torch with its hashes")
    return f"torch=={block.group(1)}+{build}{block.group(2)}\n"


def _base_prefix_of(vpy: Path) -> str | None:
    """sys.base_prefix of the venv's Python, or None when that Python does not start."""
    try:
        r = subprocess.run([str(vpy), "-c", "import sys; print(sys.base_prefix)"], capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout.strip() if r.returncode == 0 else None


def venv_needs_making(vpy: Path, base_prefix: Path, base_prefix_of=_base_prefix_of) -> bool:
    """True when *vpy* is missing, does not start (the folder was moved: pyvenv.cfg names the old Python),
    or runs on a Python other than *base_prefix* (made by a system Python, or before a Python update)."""
    if not vpy.is_file():
        return True
    found = base_prefix_of(vpy)
    if found is None:
        return True
    return os.path.normcase(os.path.realpath(found)) != os.path.normcase(os.path.realpath(base_prefix))


def self_contained_plan(root: Path, vpy: Path, torch_requirement: str,
                        index_url: str, system: str | None = None) -> tuple[dict[str, str], list[list[str]]]:
    """Return (environment additions, pip commands) of a self-contained install in *root*.

    The caches stay in ``root/.runtime/cache``; pip reads no configuration
    from the profile; every package is checked against the hashed lockfile
    (``--require-hashes``) and comes as a wheel, so nothing is built from
    unchecked sources. The project itself is not pip-installed: the launcher
    runs it from ``src``. *torch_requirement* is the pin ``locked_torch``
    chose; the torch command reads it with its hashes from
    ``root/.runtime/torch-requirement.txt``, which the caller writes.
    On Linux (*system*, default this computer's) the CUDA build of torch needs
    the nvidia libraries and triton, which the Windows build does not: the
    second command then adds them from ``linux_cuda_lockfile(build)``, also hashed.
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
    """``setup_env.py --self-contained``: the venv, the caches and hash-checked packages in this folder."""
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
    # The project runs from src (the launcher sets PYTHONPATH the same way); nothing of it is pip-installed.
    os.environ["PYTHONPATH"] = str(root / "src")
    verify_and_warm_up(vpy)
    print()
    log("Setup complete.", "ok")
    print()
    print("  Start:     " + ("start-urbansolarcarver.bat" if platform.system() == "Windows" else "./start-urbansolarcarver.sh"))
    print("  Remove:    delete this folder; setup kept everything it made inside it.")
    print()


SKY_CHECK = (
    "from pathlib import Path; import torch, urbansolarcarver; "
    "from urbansolarcarver.sun_and_sky.sky_patches import compute_EPW_based_weights; "
    "epw = next((Path(urbansolarcarver.__file__).parent / 'example_projects' / 'weather').glob('*.epw')); "
    "w = compute_EPW_based_weights('irradiance', str(epw), list(range(4320, 4344)), torch.device('cpu')); "
    "assert w.shape == (145,) and float(w.sum()) > 0, w; print('sky OK')"
)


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
    """Steps 6 and 7: check that torch, warp and urbansolarcarver import, then precompile the Warp kernels."""
    # ── 6. Verify ──
    log("Verifying installation...")

    # Check torch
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

    # Check warp
    r = run([str(vpy), "-c", "import warp; print(f'Warp {warp.__version__}')"],
            capture=True, check=False)
    if r.returncode == 0:
        log(r.stdout.strip(), "ok")
    else:
        log("Warp import failed; GPU kernels won't work", "warn")

    # Check urbansolarcarver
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

    # Check the sky of Solar energy and Solar heating: Radiance's gendaymtx from pyradiance, on a day of the example weather
    # file. v0.12.0 and v0.12.1 used an installed Radiance and failed on every computer without one, after the setup passed.
    r = run([str(vpy), "-c", SKY_CHECK], capture=True, check=False)
    if r.returncode == 0 and "sky OK" in r.stdout:
        log("Sky matrix (Radiance gendaymtx) OK", "ok")
    else:
        log("The sky matrix of Solar energy and Solar heating could not be computed.", "error")
        print(r.stdout + r.stderr)
        sys.exit(1)

    # Check that the installed torch has GPU code for this GPU, and runs on it: torch reports a GPU as available also when
    # its build has no code for that GPU's generation (an RTX 50-series card with the cu126 build).
    r = run([str(vpy), "-c", GPU_CHECK], capture=True, check=False)
    if "gpu OK" in r.stdout:
        log("GPU runs PyTorch", "ok")
    elif "gpu none" in r.stdout:
        pass
    else:
        log("The GPU cannot run this PyTorch; UrbanSolarCarver will use the CPU.", "warn")
        print((r.stdout + r.stderr).strip())

    # ── 7. Precompile Warp kernels ──
    # Warp JIT-compiles kernels on first use (~3-10 s, once per machine,
    # cached on disk). Doing it now, while the user already expects the
    # installer to take time, means the first carving run reflects real
    # compute time instead of compilation.
    log("Precompiling Warp compute kernels (one-time, cached)...")
    r = run([str(vpy), "-c",
             "from urbansolarcarver.rays.warp_kernels import warmup_kernels; "
             "print('warm' if warmup_kernels() else 'skipped')"],
            capture=True, check=False)
    if r.returncode == 0 and "warm" in r.stdout:
        log("Warp kernels compiled and cached", "ok")
    else:
        log("Kernel precompilation skipped; kernels will compile on first run", "warn")


# ── Main ───────────────────────────────────────────────────────────────

def main():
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
    # Paths given on the command line are taken from where it was typed; the rest of the setup works in the repository
    if args.venv_dir:
        args.venv_dir = str(Path(args.venv_dir).resolve())
    os.chdir(REPOSITORY)

    # ── 0. Check Python version ──
    if sys.version_info < MIN_PYTHON:
        log(f"Python >= {MIN_PYTHON[0]}.{MIN_PYTHON[1]} required, "
            f"found {sys.version_info[0]}.{sys.version_info[1]}", "error")
        sys.exit(1)
    log(f"Python {sys.version_info[0]}.{sys.version_info[1]}.{sys.version_info[2]}")
    problem = None if args.latest else locked_python_problem(sys.version_info[:2])
    if problem:
        log(problem, "error")
        sys.exit(1)

    # ── 1. Detect GPU ──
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

    # ── 2. Create venv ──
    vpy = venv_python(venv_dir)
    if not vpy.is_file():
        log(f"Creating virtual environment in {venv_dir}")
        run([sys.executable, "-m", "venv", str(venv_dir)])
    else:
        log(f"Virtual environment already exists at {venv_dir}")

    if not vpy.is_file():
        log(f"venv creation failed: {vpy} not found", "error")
        sys.exit(1)

    # ── 3. Upgrade pip ──
    log("Upgrading pip...")
    run([str(vpy), "-m", "pip", "install", "--upgrade", "pip", "--quiet"])

    # ── 4. Install PyTorch ──
    log(f"Installing PyTorch ({desc})...")
    run([str(vpy), "-m", "pip", "install",
         torch_requirement, *torch_options, "--index-url", index_url, "--quiet"])

    # ── 5. Install UrbanSolarCarver + all deps ──
    log("Installing UrbanSolarCarver and dependencies...")
    run([str(vpy), "-m", "pip", "install", *constraints, "-e", install_target, "--quiet"])

    verify_and_warm_up(vpy)

    # ── Done ──
    print()
    log("Setup complete.", "ok")
    print()
    print(f"  Activate:  {venv_dir}\\Scripts\\activate" if platform.system() == "Windows"
          else f"  Activate:  source {venv_dir}/bin/activate")
    print("  CLI:       urbansolarcarver --help")
    if not args.no_ui:
        launcher = "start-urbansolarcarver.bat" if platform.system() == "Windows" else "./start-urbansolarcarver.sh"
        print(f"  Browser:   {launcher}  (or: usc ui)")
    print(f"  Jupyter:   {vpy} -m jupyter notebook")
    print()


if __name__ == "__main__":
    main()
