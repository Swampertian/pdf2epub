"""
The worker process: JSON-RPC over stdin/stdout, conversions on one job thread.

    UI ──requests (stdin)──▶ reader loop ──▶ handlers ──▶ JobScheduler ──▶ job thread
    UI ◀──replies, notifications (stdout)── MessageWriter ◀── listener / log handler

Threads and the state each one owns:
- reader loop (main thread): parses requests, answers them, registers jobs;
- job thread (JobScheduler): runs conversions and owns the ModelRegistry;
- MessageWriter is shared and serialises whole messages under its lock.
"""
import argparse
import io
import logging
import os
import sys
import threading
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from importlib import metadata as package_metadata
from importlib import util as import_util
from typing import Any, TextIO

from .. import extraction, sections
from ..comic.devices import DEVICES
from ..jobs import ConversionRequest, ConversionResult, run_conversion
from ..language import STOPWORDS
from ..model_registry import ModelRegistry
from ..progress import CancelToken, ProgressCallback, ProgressEvent
from . import protocol
from .protocol import ConversionMode, Method, Notification, ReadingDirection
from .rpc import ErrorCode, InvalidMessage, JsonObject, MessageWriter, Request, RpcError, parse_request
from .scheduler import JobListener, JobNotFound, JobRunner, JobScheduler, SchedulerClosed

log = logging.getLogger(__name__)

DEVICE_CHOICES = ("cpu", "cuda", "mps")
PROGRESS_INTERVAL = 0.1        # seconds between two job/progress messages of a job
SHUTDOWN_TIMEOUT = 10.0        # seconds to wait for the running job when stdin closes


@dataclass(frozen=True)
class Reply:
    """A handler's result, and an action to run once that result has been sent."""
    result: Any
    after_send: Callable[[], None] | None = None


Handler = Callable[[JsonObject], Reply]


class ProgressThrottle:
    """
    Limits job/progress messages to one per interval per job.

    Stage or step changes and the last unit of a stage always pass, so the UI never
    misses where a job is. Thread-safe; `clock` is injectable for tests.
    """

    def __init__(self, interval: float = PROGRESS_INTERVAL,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self._interval = interval
        self._clock = clock
        self._lock = threading.Lock()
        self._last_sent: dict[str, tuple[ProgressEvent, float]] = {}

    def should_send(self, job_id: str, event: ProgressEvent) -> bool:
        now = self._clock()
        with self._lock:
            previous = self._last_sent.get(job_id)
            due = (previous is None or previous[0].stage != event.stage
                   or previous[0].detail != event.detail or event.is_last
                   or now - previous[1] >= self._interval)
            if due:
                self._last_sent[job_id] = (event, now)
            return due

    def forget(self, job_id: str) -> None:
        with self._lock:
            self._last_sent.pop(job_id, None)


class NotifyingListener(JobListener):
    """Turns scheduler callbacks into job/* notifications."""

    def __init__(self, writer: MessageWriter, throttle: ProgressThrottle | None = None) -> None:
        self._writer = writer
        self._throttle = throttle or ProgressThrottle()

    def job_started(self, job_id: str) -> None:
        self._writer.send_notification(Notification.JOB_STARTED, {"jobId": job_id})

    def job_progress(self, job_id: str, event: ProgressEvent) -> None:
        if self._throttle.should_send(job_id, event):
            self._writer.send_notification(Notification.JOB_PROGRESS, protocol.encode_progress(job_id, event))

    def job_finished(self, job_id: str, result: ConversionResult) -> None:
        self._throttle.forget(job_id)
        self._writer.send_notification(Notification.JOB_FINISHED, protocol.encode_result(job_id, result))

    def job_failed(self, job_id: str, error: Exception) -> None:
        self._throttle.forget(job_id)
        code = ErrorCode.OUT_OF_MEMORY if is_out_of_memory(error) else ErrorCode.JOB_FAILED
        failure = RpcError(code, str(error) or type(error).__name__, {"type": type(error).__name__})
        self._writer.send_notification(Notification.JOB_FAILED, {"jobId": job_id, "error": failure.to_json()})

    def job_cancelled(self, job_id: str) -> None:
        self._throttle.forget(job_id)
        self._writer.send_notification(Notification.JOB_CANCELLED, {"jobId": job_id})


def is_out_of_memory(error: BaseException) -> bool:
    """torch.cuda.OutOfMemoryError, recognised without importing torch."""
    return type(error).__name__ == "OutOfMemoryError" or "CUDA out of memory" in str(error)


class RpcLogHandler(logging.Handler):
    """Forwards log records to the client as `log` notifications."""

    def __init__(self, writer: MessageWriter, level: int = logging.INFO) -> None:
        super().__init__(level)
        self._writer = writer

    def emit(self, record: logging.LogRecord) -> None:
        try:
            message = self.format(record)
        except Exception:
            self.handleError(record)
            return
        self._writer.send_notification(Notification.LOG, {
            "level": record.levelname.lower(),
            "logger": record.name,
            "message": message,
        })


class WorkerServer:
    """Dispatches requests to handlers; owns the reader loop's lifecycle."""

    def __init__(self, writer: MessageWriter, scheduler: JobScheduler, *,
                 device: str | None = None,
                 release_models: Callable[[], None] | None = None) -> None:
        self._writer = writer
        self._scheduler = scheduler
        self._device = device
        self._release_models = release_models
        self._stopping = False
        self._handlers: dict[str, Handler] = {
            Method.INITIALIZE: self._initialize,
            Method.CONVERT: self._convert,
            Method.CANCEL: self._cancel,
            Method.LIST_JOBS: self._list_jobs,
            Method.RELEASE_MODELS: self._release,
            Method.SHUTDOWN: self._shutdown,
        }

    def serve(self, lines: Iterable[str]) -> None:
        """Handle requests until shutdown or end of input, then stop the scheduler."""
        try:
            for line in lines:
                if line.strip():
                    self.handle_line(line)
                if self._stopping:
                    break
        finally:
            # A shutdown request waits for the running job; a vanished client only briefly.
            self._scheduler.shutdown(timeout=None if self._stopping else SHUTDOWN_TIMEOUT)

    def handle_line(self, line: str) -> None:
        try:
            request = parse_request(line)
        except InvalidMessage as invalid:
            self._writer.send_error(invalid.request_id, invalid)
            return
        outcome = self._dispatch(request)
        if isinstance(outcome, RpcError):
            if request.request_id is not None:
                self._writer.send_error(request.request_id, outcome)
            return
        if request.request_id is not None:
            self._writer.send_result(request.request_id, outcome.result)
        if outcome.after_send is not None:
            outcome.after_send()

    def _dispatch(self, request: Request) -> Reply | RpcError:
        handler = self._handlers.get(request.method)
        if handler is None:
            return RpcError(ErrorCode.METHOD_NOT_FOUND, f"Method not found: {request.method}")
        try:
            return handler(request.params)
        except RpcError as error:
            return error
        except Exception as error:
            log.exception("handler for %s failed", request.method)
            return RpcError(ErrorCode.INTERNAL_ERROR, str(error) or type(error).__name__)

    def _initialize(self, params: JsonObject) -> Reply:
        protocol.expect_no_params(params)
        return Reply({
            "protocolVersion": protocol.PROTOCOL_VERSION,
            "workerVersion": worker_version(),
            "device": self._device,
            "capabilities": {
                "text": import_util.find_spec("marker") is not None,
                "comic": True,
                "enhance": import_util.find_spec("torch") is not None,
            },
            "modes": [mode.value for mode in ConversionMode],
            "directions": [direction.value for direction in ReadingDirection],
            "profiles": [{"name": d.name, "width": d.width, "height": d.height}
                         for d in sorted(DEVICES.values(), key=lambda d: d.name)],
            "splitLevels": list(sections.SPLIT_LEVELS),
            "detectedLanguages": sorted(STOPWORDS),
        })

    def _convert(self, params: JsonObject) -> Reply:
        request = protocol.decode_conversion_request(params)
        try:
            job_id = self._scheduler.register(request)
        except SchedulerClosed as closed:
            raise RpcError(ErrorCode.SHUTTING_DOWN, str(closed)) from None
        # Start only after the reply, so job/started never precedes the job id.
        return Reply({"jobId": job_id}, after_send=lambda: self._scheduler.enqueue(job_id))

    def _cancel(self, params: JsonObject) -> Reply:
        job_id = protocol.decode_job_id(params)
        try:
            state = self._scheduler.cancel(job_id)
        except JobNotFound:
            raise RpcError(ErrorCode.JOB_NOT_FOUND, f"Unknown job: {job_id}") from None
        return Reply({"jobId": job_id, "state": state.value})

    def _list_jobs(self, params: JsonObject) -> Reply:
        protocol.expect_no_params(params)
        return Reply({"jobs": [{"jobId": job.job_id, "pdfPath": str(job.pdf_path), "state": job.state.value}
                               for job in self._scheduler.snapshot()]})

    def _release(self, params: JsonObject) -> Reply:
        """Unload the models once the queued jobs before this request are done."""
        protocol.expect_no_params(params)
        if self._release_models is not None:
            try:
                self._scheduler.run_on_job_thread(self._release_models)
            except SchedulerClosed as closed:
                raise RpcError(ErrorCode.SHUTTING_DOWN, str(closed)) from None
        return Reply({"scheduled": self._release_models is not None})

    def _shutdown(self, params: JsonObject) -> Reply:
        protocol.expect_no_params(params)
        return Reply(None, after_send=self._stop)

    def _stop(self) -> None:
        self._stopping = True


def worker_version() -> str | None:
    try:
        return package_metadata.version("pdf2epub")
    except package_metadata.PackageNotFoundError:
        return None


def conversion_runner(models: ModelRegistry) -> JobRunner:
    def run(request: ConversionRequest, on_progress: ProgressCallback, cancel: CancelToken) -> ConversionResult:
        return run_conversion(request, models, on_progress=on_progress, cancel=cancel)
    return run


def claim_protocol_stream() -> TextIO:
    """
    Reserve the real stdout for protocol messages.

    marker, tqdm and stray print() calls write to stdout; one such line would
    corrupt the JSON stream. File descriptor 1 is duplicated for the protocol,
    then pointed at stderr, so everything else ends up in the log.
    """
    sys.stdout.flush()
    protocol_fd = os.dup(1)
    os.dup2(2, 1)
    sys.stdout = sys.stderr
    return open(protocol_fd, "w", encoding="utf-8", newline="\n", closefd=True)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="pdf2epub-worker",
        description="pdf2epub conversion worker: JSON-RPC 2.0 over stdin/stdout, one message per line")
    parser.add_argument("--device", choices=DEVICE_CHOICES, default=None,
                        help="Torch device for every job (default: best available); "
                             "restart the worker to change it")
    parser.add_argument("--log-level", choices=("debug", "info", "warning", "error"), default="info",
                        help="Lowest level forwarded as log notifications (default: info)")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    writer = MessageWriter(claim_protocol_stream())

    root_logger = logging.getLogger()
    root_logger.setLevel(args.log_level.upper())
    root_logger.addHandler(RpcLogHandler(writer, level=getattr(logging, args.log_level.upper())))

    # marker fixes its device when first imported, so set it before anything loads it.
    extraction.use_device(args.device)
    models = ModelRegistry(args.device)
    scheduler = JobScheduler(conversion_runner(models), NotifyingListener(writer))
    server = WorkerServer(writer, scheduler, device=args.device, release_models=models.release)

    scheduler.start()
    stdin = io.TextIOWrapper(sys.stdin.buffer, encoding="utf-8", errors="replace")
    server.serve(stdin)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
