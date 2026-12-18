"""
Progress and cancellation from inside marker.

marker and surya run a whole document in one call and report their batches
only through tqdm bars on stderr. install() swaps the tqdm class those
modules use for a subclass that also calls back into the conversion while
observe() is active: every batch becomes a ProgressEvent and a point where the
job can stop. The bars on stderr keep working as before.
"""
import sys
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from types import ModuleType
from typing import Any

from .progress import CancelToken, ProgressCallback, ProgressEvent, Stage

_PACKAGES = ("marker", "surya")

# (description, current, total) of one bar step.
BarObserver = Callable[[str | None, int, int | None], None]

_observer: BarObserver | None = None
_observed_classes: dict[type, type] = {}


def _notify(bar: Any, current: int) -> None:
    observer = _observer
    if observer is not None:
        total = bar.total
        observer(bar.desc or None, current, int(total) if total else None)


def observed_class(base: type) -> type:
    """Subclass of the tqdm class `base` whose steps reach the active observer."""
    if base in _observed_classes:
        return _observed_classes[base]

    class ObservedBar(base):  # type: ignore[valid-type, misc]
        def __iter__(self) -> Iterator[Any]:
            done = 0
            for item in super().__iter__():
                _notify(self, done)
                yield item
                done += 1
            _notify(self, done)

        def update(self, n: float | None = 1) -> Any:
            shown = super().update(n)
            self._observed_steps = getattr(self, "_observed_steps", 0) + (n or 0)
            _notify(self, int(self._observed_steps))
            return shown

    ObservedBar.__name__ = ObservedBar.__qualname__ = f"Observed{base.__name__}"
    _observed_classes[base] = ObservedBar
    return ObservedBar


def install(modules: dict[str, ModuleType] | None = None, base: type | None = None) -> None:
    """
    Point every loaded marker and surya module at the observing tqdm class.

    They bind tqdm by name at import (`from tqdm import tqdm`), so call this
    after importing them; calling it again picks up newly imported modules.
    """
    if base is None:
        from tqdm import tqdm as base
    observed = observed_class(base)
    for name, module in list((modules if modules is not None else sys.modules).items()):
        if name.split(".")[0] in _PACKAGES and getattr(module, "tqdm", None) is base:
            module.tqdm = observed


@contextmanager
def observe(stage: Stage, on_progress: ProgressCallback, cancel: CancelToken) -> Iterator[None]:
    """
    Report marker's bars as `stage` progress and stop at the next batch once cancelled.

    Cancellation raises JobCancelled only on the thread that entered observe();
    bars of helper threads (model downloads) just report.
    """
    global _observer
    owner = threading.get_ident()

    def report(detail: str | None, current: int, total: int | None) -> None:
        if threading.get_ident() == owner:
            cancel.check()
        on_progress(ProgressEvent(stage, current, total, detail))

    previous, _observer = _observer, report
    try:
        yield
    finally:
        _observer = previous
