"""
Job queue for the worker: one thread runs conversions in submission order.

There is one GPU, so jobs never run concurrently. Job state is owned by the
scheduler and changes only under its lock, along these transitions:

    queued ──▶ running ──▶ finished | failed | cancelled
       └────────────────▶ cancelled

Listener callbacks are made outside the lock, from the job thread, except
job_cancelled for a job cancelled while still queued, which comes from the
thread that called cancel() or shutdown().
"""
import itertools
import logging
import queue
import threading
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Protocol

from ..jobs import ConversionRequest, ConversionResult
from ..progress import CancelToken, JobCancelled, ProgressCallback, ProgressEvent

log = logging.getLogger(__name__)


class JobState(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    FINISHED = "finished"
    FAILED = "failed"
    CANCELLED = "cancelled"

    @property
    def is_terminal(self) -> bool:
        return self in _TERMINAL_STATES


_TERMINAL_STATES = frozenset({JobState.FINISHED, JobState.FAILED, JobState.CANCELLED})
_ALLOWED_TRANSITIONS: dict[JobState, frozenset[JobState]] = {
    JobState.QUEUED: frozenset({JobState.RUNNING, JobState.CANCELLED}),
    JobState.RUNNING: frozenset({JobState.FINISHED, JobState.FAILED, JobState.CANCELLED}),
}

JobRunner = Callable[[ConversionRequest, ProgressCallback, CancelToken], ConversionResult]
JobThreadAction = Callable[[], None]


class JobListener(Protocol):
    def job_started(self, job_id: str) -> None: ...

    def job_progress(self, job_id: str, event: ProgressEvent) -> None: ...

    def job_finished(self, job_id: str, result: ConversionResult) -> None: ...

    def job_failed(self, job_id: str, error: Exception) -> None: ...

    def job_cancelled(self, job_id: str) -> None: ...


class JobNotFound(LookupError):
    pass


class SchedulerClosed(RuntimeError):
    pass


@dataclass(frozen=True)
class JobSnapshot:
    """Read-only copy of a job's state, safe to hand to other threads."""
    job_id: str
    pdf_path: Path
    state: JobState


@dataclass
class _JobRecord:
    """Mutable job state; read and written only under JobScheduler._lock."""
    job_id: str
    request: ConversionRequest
    cancel_token: CancelToken
    state: JobState = JobState.QUEUED

    def move_to(self, state: JobState) -> None:
        if state not in _ALLOWED_TRANSITIONS.get(self.state, frozenset()):
            raise RuntimeError(f"job {self.job_id}: invalid transition {self.state} -> {state}")
        self.state = state

    def snapshot(self) -> JobSnapshot:
        return JobSnapshot(self.job_id, self.request.pdf_path, self.state)


# Items of the work queue: a job id, an action for the job thread, or None to stop.
_WorkItem = str | JobThreadAction | None


class JobScheduler:
    def __init__(self, runner: JobRunner, listener: JobListener) -> None:
        self._runner = runner
        self._listener = listener
        self._lock = threading.Lock()
        self._jobs: dict[str, _JobRecord] = {}
        self._work: queue.Queue[_WorkItem] = queue.Queue()
        self._job_numbers = itertools.count(1)
        self._closed = False
        self._thread = threading.Thread(target=self._run_loop, name="pdf2epub-jobs", daemon=True)

    def start(self) -> None:
        self._thread.start()

    def register(self, request: ConversionRequest) -> str:
        """
        Record a new queued job and return its id; it does not run until enqueue().

        The split lets the server reply with the id before the job can emit
        its first notification.
        """
        with self._lock:
            if self._closed:
                raise SchedulerClosed("the worker is shutting down")
            job_id = f"job-{next(self._job_numbers)}"
            self._jobs[job_id] = _JobRecord(job_id, request, CancelToken())
        return job_id

    def enqueue(self, job_id: str) -> None:
        with self._lock:
            if job_id not in self._jobs:
                raise JobNotFound(job_id)
        self._work.put(job_id)

    def run_on_job_thread(self, action: JobThreadAction) -> None:
        """Run action between jobs, on the thread that owns the models."""
        with self._lock:
            if self._closed:
                raise SchedulerClosed("the worker is shutting down")
        self._work.put(action)

    def cancel(self, job_id: str) -> JobState:
        """
        Request cancellation and return the job's state right after the request.

        A queued job is cancelled at once. A running job keeps the state
        RUNNING until it reaches its next safe point; job_cancelled (or
        job_finished, if it was already done) tells how it ended. Terminal
        jobs are left alone.
        """
        with self._lock:
            record = self._jobs.get(job_id)
            if record is None:
                raise JobNotFound(job_id)
            if record.state is JobState.QUEUED:
                record.move_to(JobState.CANCELLED)
                cancelled_while_queued = True
            else:
                if record.state is JobState.RUNNING:
                    record.cancel_token.cancel()
                cancelled_while_queued = False
            state = record.state
        if cancelled_while_queued:
            self._notify(self._listener.job_cancelled, job_id)
        return state

    def snapshot(self) -> list[JobSnapshot]:
        with self._lock:
            return [record.snapshot() for record in self._jobs.values()]

    def shutdown(self, timeout: float | None = None) -> bool:
        """
        Refuse new work, cancel queued and running jobs, stop the job thread.

        Returns True once the thread has stopped, False if it is still busy
        after timeout (marker cannot be interrupted inside a document).
        """
        with self._lock:
            already_closed = self._closed
            self._closed = True
            cancelled: list[str] = []
            for record in self._jobs.values():
                if record.state is JobState.QUEUED:
                    record.move_to(JobState.CANCELLED)
                    cancelled.append(record.job_id)
                elif record.state is JobState.RUNNING:
                    record.cancel_token.cancel()
        for job_id in cancelled:
            self._notify(self._listener.job_cancelled, job_id)
        if not already_closed:
            self._work.put(None)
        if self._thread.is_alive():
            self._thread.join(timeout)
        return not self._thread.is_alive()

    def _run_loop(self) -> None:
        while True:
            item = self._work.get()
            if item is None:
                return
            if isinstance(item, str):
                self._run_job(item)
            else:
                try:
                    item()
                except Exception:
                    log.exception("job thread action failed")

    def _run_job(self, job_id: str) -> None:
        with self._lock:
            record = self._jobs[job_id]
            if record.state is not JobState.QUEUED:
                return  # cancelled while it waited
            record.move_to(JobState.RUNNING)
            request, cancel_token = record.request, record.cancel_token

        self._notify(self._listener.job_started, job_id)

        def report(event: ProgressEvent) -> None:
            self._notify(self._listener.job_progress, job_id, event)

        try:
            result = self._runner(request, report, cancel_token)
        except JobCancelled:
            self._end_job(record, JobState.CANCELLED)
            self._notify(self._listener.job_cancelled, job_id)
        except Exception as error:
            log.exception("job %s failed", job_id)
            self._end_job(record, JobState.FAILED)
            self._notify(self._listener.job_failed, job_id, error)
        else:
            self._end_job(record, JobState.FINISHED)
            self._notify(self._listener.job_finished, job_id, result)

    def _end_job(self, record: _JobRecord, state: JobState) -> None:
        with self._lock:
            record.move_to(state)

    @staticmethod
    def _notify(callback: Callable[..., None], *args: object) -> None:
        """Call a listener; its failure must not stop the job thread."""
        try:
            callback(*args)
        except Exception:
            log.exception("job listener failed")
