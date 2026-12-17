"""
Lazily loaded models shared by every conversion of a process.

marker's models (several GB) and the Real-ESRGAN enhancer are loaded on first
use and then reused, so a batch or a long-lived worker pays the load once.
Only one kind stays resident: asking for one releases the other, because both
together can exceed the memory of a consumer GPU.
"""
import gc
import logging
import sys
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from . import extraction

if TYPE_CHECKING:
    from .comic.enhance import Enhancer

log = logging.getLogger(__name__)

MarkerModels = dict[str, Any]
MarkerLoader = Callable[[], MarkerModels]
EnhancerLoader = Callable[[str | None], "Enhancer"]


def _load_enhancer(device: str | None) -> "Enhancer":
    from .comic.enhance import load_enhancer

    return load_enhancer(device)


def free_accelerator_memory() -> None:
    """Return cached GPU memory to the driver, if torch was ever imported."""
    gc.collect()
    torch = sys.modules.get("torch")
    if torch is not None and torch.cuda.is_available():
        torch.cuda.empty_cache()


class ModelRegistry:
    """
    Owner of the loaded models.

    Not thread-safe: create it and call it from the one thread that runs the
    conversions.
    """

    def __init__(self, device: str | None = None, *,
                 marker_loader: MarkerLoader = extraction.load_models,
                 enhancer_loader: EnhancerLoader = _load_enhancer) -> None:
        self._device = device
        self._marker_loader = marker_loader
        self._enhancer_loader = enhancer_loader
        self._marker_models: MarkerModels | None = None
        self._enhancer: "Enhancer | None" = None

    @property
    def device(self) -> str | None:
        """Requested torch device; None picks the best one available."""
        return self._device

    @property
    def has_marker_models(self) -> bool:
        return self._marker_models is not None

    @property
    def has_enhancer(self) -> bool:
        return self._enhancer is not None

    def marker_models(self) -> MarkerModels:
        if self._marker_models is None:
            self._drop_enhancer()
            # marker reads the device when it is first imported, i.e. on the first load.
            extraction.use_device(self._device)
            log.info("Loading marker models")
            self._marker_models = self._marker_loader()
        return self._marker_models

    def enhancer(self) -> "Enhancer":
        if self._enhancer is None:
            self._drop_marker_models()
            log.info("Loading enhancement model")
            self._enhancer = self._enhancer_loader(self._device)
        return self._enhancer

    def release(self) -> None:
        """Unload every model and give the GPU memory back."""
        self._marker_models = None
        self._enhancer = None
        free_accelerator_memory()

    def _drop_marker_models(self) -> None:
        if self._marker_models is not None:
            self._marker_models = None
            free_accelerator_memory()

    def _drop_enhancer(self) -> None:
        if self._enhancer is not None:
            self._enhancer = None
            free_accelerator_memory()
