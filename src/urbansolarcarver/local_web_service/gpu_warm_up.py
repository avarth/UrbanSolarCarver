"""Prepare the compute device while the user opens a project.

The compute device is the graphics card or the processor. Warp, the library that
traces the rays, compiles its code for the device at the first use. This can
take half a minute. `GpuWarmUp` does it on a thread of its own when the app
starts. A run can start before the preparation has ended. The run then takes
longer.

Importing this module does not import torch or Warp.
"""
from __future__ import annotations

import logging
import threading
from typing import Callable

from .api_models import WarmUpState

_log = logging.getLogger(__name__)

# Gets the choice of the device ("auto", "cpu" or "cuda"). Returns the name of
# the graphics card, or None for the CPU. Raises an error if the device cannot
# be prepared.
WarmUpFunction = Callable[[str], str | None]
# Returns whether the computer has a graphics card that can be used.
CudaAvailableFunction = Callable[[], bool]


def prepare_compute_device(device: str) -> str | None:
    """Compile the code for the rays for the device that a run would use.

    Parameters
    ----------
    device : str
        As in `resolve_compute_device`.

    Returns
    -------
    str or None
        Name of the graphics card. None for the CPU.

    Raises
    ------
    WarpBackendUnavailableError
        If Warp cannot run on the device. The message gives the cause and the
        repair.
    RuntimeError
        If the code could not be compiled, or if the graphics card was chosen
        and cannot be used.
    ValueError
        If `device` is not a name that `resolve_compute_device` knows.
    """
    import torch

    from ..compute_device import resolve_compute_device
    from ..rays.warp_kernels import require_dda_backend, warmup_kernels

    resolved_device = resolve_compute_device(device)
    require_dda_backend(resolved_device)
    if not warmup_kernels(resolved_device):
        raise RuntimeError(f"The Warp kernels could not be compiled for device '{resolved_device}', so runs will fail. "
                           "Restart the app to try again. The reason is in the window in which the app was started.")
    return torch.cuda.get_device_name(resolved_device) if resolved_device.type == "cuda" else None


def cuda_is_available() -> bool:
    """Return whether the graphics card can be used."""
    from ..compute_device import cuda_is_usable

    return cuda_is_usable()


class GpuWarmUp:
    """Preparation of the compute device on a thread of its own.

    Parameters
    ----------
    device : str
        As in `resolve_compute_device`.
    warm_up_function, cuda_available_function : callable or None
        Take the place of `prepare_compute_device` and `cuda_is_available` in
        tests.
    """

    def __init__(self, device: str, warm_up_function: WarmUpFunction | None = None,
                 cuda_available_function: CudaAvailableFunction | None = None):
        self._device = device
        self._warm_up_function = warm_up_function or prepare_compute_device
        self._cuda_available_function = cuda_available_function or cuda_is_available
        self._state = WarmUpState(state="not_started")
        self._lock = threading.Lock()

    def start(self) -> None:
        """Start the preparation. Further calls have no effect."""
        with self._lock:
            if self._state.state != "not_started":
                return
            self._state = WarmUpState(state="running")
        threading.Thread(target=self._run, name="gpu-warm-up", daemon=True).start()

    def _cuda_available_after_cpu_warm_up(self) -> bool | None:
        """Return whether a graphics card could be used in place of the CPU.

        None if this cannot be found out. Runs on the CPU work all the same.
        """
        try:
            return self._cuda_available_function()
        except Exception as error:
            _log.warning("Could not tell whether a CUDA device exists: %s", error)
            return None

    def state(self) -> WarmUpState:
        with self._lock:
            return self._state

    def _run(self) -> None:
        try:
            device_name = self._warm_up_function(self._device)
        except Exception as error:
            _log.warning("The compute device warm-up failed: %s", error)
            finished = WarmUpState(state="failed", problem=str(error))
        else:
            if device_name is None:
                finished = WarmUpState(state="cpu", cuda_available=self._cuda_available_after_cpu_warm_up())
            else:
                finished = WarmUpState(state="ready", device_name=device_name, cuda_available=True)
        with self._lock:
            self._state = finished
