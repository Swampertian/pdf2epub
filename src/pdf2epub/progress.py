"""
Progress reporting and cooperative cancellation for long conversions.

Pure building blocks with no I/O: the CLI prints the events, the worker sends
them to the UI. A conversion reports through a ProgressCallback and polls a
CancelToken between units of work (pages, stages).
"""
import threading
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum


class Stage(StrEnum):
    """Steps of a conversion, in the order they usually happen."""

    LOADING_MODELS = "loading_models"
    EXTRACTING = "extracting"       # marker: one call; detail names its current step
    SAVING = "saving"
    PAGES = "pages"                 # comic: render, enhance and encode, per page
    PACKAGING = "packaging"


@dataclass(frozen=True)
class ProgressEvent:
    stage: Stage
    current: int = 0
    total: int | None = None        # None: the stage has no known length
    detail: str | None = None       # step inside the stage, e.g. marker's "Recognizing Text"

    @property
    def is_last(self) -> bool:
        """True when the stage reports its final unit of work."""
        return self.total is not None and self.current >= self.total


ProgressCallback = Callable[[ProgressEvent], None]


def ignore_progress(event: ProgressEvent) -> None:
    """Default callback for callers that do not track progress."""


class JobCancelled(Exception):
    """Raised by CancelToken.check() once cancellation has been requested."""


class CancelToken:
    """
    Thread-safe cancellation flag.

    One thread (the UI side) calls cancel(); the thread running the conversion
    calls check() at safe points and stops by raising JobCancelled.
    """

    def __init__(self) -> None:
        self._event = threading.Event()

    def cancel(self) -> None:
        self._event.set()

    @property
    def cancelled(self) -> bool:
        return self._event.is_set()

    def check(self) -> None:
        if self._event.is_set():
            raise JobCancelled()
