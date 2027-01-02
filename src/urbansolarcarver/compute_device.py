"""Choose the device for the calculation: the graphics card or the processor.

Two libraries calculate on a graphics card, torch and Warp. They reach it
through CUDA, the system of NVIDIA for its graphics cards, and name devices
differently. `resolve_compute_device` returns the device for torch, and
`warp_device_name` its name for Warp. Use them for every choice of a device, so
that all parts of a run use the same one.
"""
from __future__ import annotations

import re
from typing import Union

import torch

DeviceChoice = Union[str, torch.device, None]


def resolve_compute_device(choice: DeviceChoice = "auto") -> torch.device:
    """Return the torch device for a choice.

    Parameters
    ----------
    choice : str, torch.device or None
        "auto" or None chooses the graphics card if it can be used, and the
        processor if not. "cpu" is the processor, "cuda" the graphics card and
        "cuda:N" the card with the number N. Capital letters do not matter. A
        torch device is returned as it is.

    Raises
    ------
    RuntimeError
        If the choice is a CUDA device and there is none, if there is no card
        with this number, or if the installed torch has no code for the card
        (see `cuda_device_supported`).
    ValueError
        If a text is none of the names above.
    TypeError
        If the choice has another type.
    """
    if choice is None or (isinstance(choice, str) and choice.lower() == "auto"):
        return torch.device("cuda" if cuda_is_usable() else "cpu")
    if isinstance(choice, str):
        name = choice.lower()
        if not re.fullmatch(r"cpu|cuda(:[0-9]+)?", name):
            raise ValueError(f"Unknown compute device {choice!r}: use 'auto', 'cpu', 'cuda' or 'cuda:N' with the number of a card")
    elif isinstance(choice, torch.device):
        name = str(choice)
    else:
        raise TypeError(f"device must be a str, a torch.device or None, not {type(choice).__name__}")
    if name.startswith("cuda"):
        if not torch.cuda.is_available():
            raise RuntimeError(f"Device {name!r} was requested but CUDA is not available")
        index, cards = int(name.partition(":")[2] or 0), torch.cuda.device_count()
        if index >= cards:
            raise RuntimeError(f"Device {name!r} was requested but the number of graphics cards is {cards} (the first is 'cuda:0')")
        if not cuda_device_supported(index):
            raise RuntimeError(f"Device {name!r} was requested but {unsupported_gpu_message(index)}")
    return choice if isinstance(choice, torch.device) else torch.device(name)


def cuda_device_supported(index: int = 0, capability=None, arch_list=None) -> bool:
    """Return whether the installed torch can run on a graphics card.

    Parameters
    ----------
    index : int
        Number of the card.
    capability : tuple of int, optional
        Generation of a card, to use in place of that of card `index`.
    arch_list : list of str, optional
        Code versions, to use in place of those of the installed torch.

    Notes
    -----
    NVIDIA gives each generation of cards a version, the compute capability,
    such as 8.6. torch contains two kinds of code:

    - Machine code, such as "sm_86" for 8.6. It runs on cards with the same
      first number and an equal or higher second number.
    - PTX, such as "compute_120" for 12.0. The driver translates this
      intermediate code for cards with an equal or higher version.

    torch calls a card available even if it has no code for it. Its version
    2.14.1 for CUDA 12.6 ends at 9.0. On an RTX 50 card, which has 12.0, the
    first calculation failed.

    References
    ----------
    NVIDIA. CUDA Programming Guide, sections "Binary Compatibility" and "PTX
    Compatibility".
    https://docs.nvidia.com/cuda/cuda-programming-guide/01-introduction/cuda-platform.html
    """
    major, minor = capability if capability is not None else torch.cuda.get_device_capability(index)
    for arch in (arch_list if arch_list is not None else torch.cuda.get_arch_list()):
        kind, _, digits = arch.partition("_")
        if len(digits) < 2 or not digits.isdigit():
            continue  # A variant such as sm_90a runs only on exactly its own version.
        version = (int(digits[:-1]), int(digits[-1]))
        if kind == "sm" and version[0] == major and version[1] <= minor:
            return True
        if kind == "compute" and version <= (major, minor):
            return True
    return False


def unsupported_gpu_message(index: int = 0) -> str:
    """Return the message about a card for which torch has no code."""
    major, minor = torch.cuda.get_device_capability(index)
    return (f"this PyTorch build ({torch.__version__}) has no GPU code for {torch.cuda.get_device_name(index)} "
            f"(compute capability {major}.{minor}). Run the setup of the latest release "
            "again: it installs the PyTorch build for this GPU.")


# True once the warning of `cuda_is_usable` has been logged.
_warned_unsupported = False


def cuda_is_usable() -> bool:
    """Return whether the first graphics card can be used.

    If there is one but torch has no code for it, the reason is logged once.
    """
    global _warned_unsupported
    if not torch.cuda.is_available():
        return False
    if cuda_device_supported(0):
        return True
    if not _warned_unsupported:
        _warned_unsupported = True
        import logging
        logging.getLogger(__name__).warning("UrbanSolarCarver uses the CPU: %s", unsupported_gpu_message(0))
    return False


def warp_device_name(device: torch.device) -> str:
    """Return the name that Warp uses for a torch device."""
    return f"cuda:{device.index or 0}" if device.type == "cuda" else "cpu"
