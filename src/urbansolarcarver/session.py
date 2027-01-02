"""Store calculated values, so that several runs in one program can share them.

Some steps are slow, such as dividing a mesh into voxels or adding up the
radiation of a year. Their functions have the decorator `session_cache`. While a
`CarverSession` is open, the result of such a function is stored under a text,
the key. The next call with the same key gets the stored result.

The key must contain everything that the result depends on, also the device. A
later run would otherwise get a wrong value.
"""

import contextlib
import functools
import logging
import weakref
from collections import OrderedDict
from typing import Any, Callable, Dict, Optional, Union

import torch

from .compute_device import resolve_compute_device

_log = logging.getLogger(__name__)


DEFAULT_CACHE_BYTES = 1 << 30  # 1 GiB


def _nbytes(value: Any) -> int:
    """Return the memory of the tensors and arrays in a value, in bytes.

    Tuples, lists and dicts are searched. Other objects count as 0.
    """
    if isinstance(value, torch.Tensor):
        return value.element_size() * value.nelement()
    if hasattr(value, "nbytes") and not isinstance(value, (str, bytes)):
        return int(value.nbytes)
    if isinstance(value, (tuple, list)):
        return sum(_nbytes(v) for v in value)
    if isinstance(value, dict):
        return sum(_nbytes(v) for v in value.values())
    return 0


def _device_key(device: torch.device) -> int:
    """Return the number of the graphics card, or -1 for the processor.

    "cuda" without a number means card 0.
    """
    if device.type == "cuda":
        return device.index if device.index is not None else 0
    return -1


class CarverSession(contextlib.AbstractContextManager["CarverSession"]):
    """Store for the results of functions with `session_cache`.

    It is open from its creation until `close` or the end of its `with` block.
    Each device has at most one open session. A new one takes the place of the
    earlier one.

    Parameters
    ----------
    device : str, torch.device or None
        As in `resolve_compute_device`.
    max_cache_bytes : int
        Largest memory of the stored values. If it is exceeded, the values that
        have not been used for the longest time are removed. A value that is
        larger by itself is not stored.

    Attributes
    ----------
    device : torch.device
    tensors : OrderedDict
        The stored values by key, with the one that was used last at the end.
    cache_bytes : int
        Their memory.

    Notes
    -----
    Keep the session in a variable or use `with`. The package holds only a weak
    reference, which does not keep an object alive. `CarverSession()` alone on a
    line therefore has no effect.
    """

    _sessions: "weakref.WeakValueDictionary[int, CarverSession]" = weakref.WeakValueDictionary()

    def __init__(self, device: Union[str, torch.device, None] = None,
                 max_cache_bytes: int = DEFAULT_CACHE_BYTES):
        self.device = resolve_compute_device(device)

        self.max_cache_bytes = int(max_cache_bytes)
        self.tensors: "OrderedDict[str, Any]" = OrderedDict()
        self._sizes: Dict[str, int] = {}
        self.cache_bytes = 0
        CarverSession._sessions[_device_key(self.device)] = self

    def bump(self, flush: bool = False) -> None:
        """Remove all stored values.

        With `flush`, also call `release_memory`.
        """
        self.tensors.clear()
        self._sizes.clear()
        self.cache_bytes = 0
        if flush:
            self.release_memory()

    def release_memory(self) -> None:
        """Release graphics memory that torch has reserved but does not use.

        Other programs can then use it. Stored values stay.
        """
        if self.device.type == "cuda":
            torch.cuda.empty_cache()

    def __enter__(self) -> "CarverSession":
        if self.device.type == "cuda":
            torch.cuda.init()
        return self

    def __exit__(self, exc_type, exc_value, traceback) -> bool:
        self.close()
        return False

    def get_tensor(self, key: str, factory: Callable[[], Any]) -> Any:
        """Return the stored value of a key, or calculate and store it.

        Parameters
        ----------
        key : str
        factory : callable
            Function without arguments that calculates the value.

        Returns
        -------
        object
            The stored object itself and not a copy, so callers must not change
            it.
        """
        if key in self.tensors:
            self.tensors.move_to_end(key)
            return self.tensors[key]
        value = factory()
        size = _nbytes(value)
        if size > self.max_cache_bytes:
            return value
        self.tensors[key] = value
        self._sizes[key] = size
        self.cache_bytes += size
        while self.cache_bytes > self.max_cache_bytes:
            old_key, _ = self.tensors.popitem(last=False)
            self.cache_bytes -= self._sizes.pop(old_key)
        return value

    def close(self, flush: bool = True) -> None:
        """Remove all stored values and end the session.

        `flush` is explained in `bump`.
        """
        self.bump(flush=flush)
        key = _device_key(self.device)
        if CarverSession._sessions.get(key) is self:
            del CarverSession._sessions[key]


def get_active_session(device: Union[str, torch.device, None] = None) -> Optional[CarverSession]:
    """Return the open session of a device, or None.

    Without a device or with "auto", the result is the only open session,
    whatever its device. If several are open, it is that of the device that
    `resolve_compute_device` chooses.
    """
    if device is None or (isinstance(device, str) and device.lower() == "auto"):
        if len(CarverSession._sessions) == 1:
            return next(iter(CarverSession._sessions.values()))
        dev = resolve_compute_device(None)
    else:
        dev = resolve_compute_device(device)
    return CarverSession._sessions.get(_device_key(dev))


def session_cache(key: Union[str, Callable[..., str]]):
    """Make a decorator that stores the results of a function in a session.

    Parameters
    ----------
    key : str or callable
        Text with places for the arguments, such as "{args[0]}" or
        "{kwargs[device]}", or a function key(args, kwargs) that returns a text.
        The name of the decorated function is put before it. See the module
        docstring for what it must contain.

    Returns
    -------
    callable
        The decorator. The decorated function also accepts `session`, to use in
        place of the open session.

    Notes
    -----
    The function runs without storing if no session is open, or if the key
    cannot be made from the arguments of the call. An example is an argument
    given by position where the key needs its name. The second case is logged
    once.
    """
    def decorator(fn):
        warned = False

        @functools.wraps(fn)
        def wrapper(*args, session: "CarverSession | None" = None, **kw):
            nonlocal warned
            sess = session or get_active_session()
            if sess is None:
                return fn(*args, **kw)
            try:
                cache_key = key(args, kw) if callable(key) else key.format(args=args, kwargs=kw)
            except (KeyError, IndexError, AttributeError, ValueError):
                if not warned:
                    _log.warning(
                        "session_cache: key %r does not match how %s was called; "
                        "running uncached (shown once).", key, fn.__name__,
                    )
                    warned = True
                return fn(*args, **kw)
            return sess.get_tensor(f"{fn.__name__}:{cache_key}", lambda: fn(*args, **kw))
        return wrapper
    return decorator
