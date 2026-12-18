import io
import json
import threading
from pathlib import Path

import pytest

from pdf2epub.jobs import ComicSettings, ConversionRequest, ConversionResult, TextSettings
from pdf2epub.progress import ProgressEvent, Stage
from pdf2epub.worker import protocol
from pdf2epub.worker.rpc import ErrorCode, InvalidMessage, MessageWriter, RpcError, parse_request
from pdf2epub.worker.scheduler import JobNotFound, JobScheduler, JobState, SchedulerClosed
from pdf2epub.worker.server import NotifyingListener, ProgressThrottle, WorkerServer, is_out_of_memory

TIMEOUT = 5


# --- rpc ---------------------------------------------------------------------

def test_parse_request_accepts_requests_and_notifications():
    request = parse_request('{"jsonrpc":"2.0","id":7,"method":"convert","params":{"a":1}}')
    assert (request.method, request.params, request.request_id) == ("convert", {"a": 1}, 7)
    notification = parse_request('{"jsonrpc":"2.0","method":"cancel"}')
    assert notification.is_notification and notification.params == {}


@pytest.mark.parametrize("line, code, request_id", [
    ("{oops", ErrorCode.PARSE_ERROR, None),
    ("[]", ErrorCode.INVALID_REQUEST, None),
    ('"text"', ErrorCode.INVALID_REQUEST, None),
    ('{"jsonrpc":"2.0","id":true,"method":"x"}', ErrorCode.INVALID_REQUEST, None),
    ('{"jsonrpc":"1.0","id":1,"method":"x"}', ErrorCode.INVALID_REQUEST, 1),
    ('{"jsonrpc":"2.0","id":"a","method":""}', ErrorCode.INVALID_REQUEST, "a"),
    ('{"jsonrpc":"2.0","id":2,"method":"x","params":[1]}', ErrorCode.INVALID_PARAMS, 2),
])
def test_parse_request_rejects_invalid_messages(line, code, request_id):
    with pytest.raises(InvalidMessage) as caught:
        parse_request(line)
    assert caught.value.code is code and caught.value.request_id == request_id


def test_writer_emits_one_json_object_per_line_and_survives_a_closed_stream():
    stream = io.StringIO()
    writer = MessageWriter(stream)
    writer.send_result(1, {"ok": "ç"})
    writer.send_notification("log", {"message": "hi"})
    lines = stream.getvalue().splitlines()
    assert [json.loads(line) for line in lines] == [
        {"jsonrpc": "2.0", "id": 1, "result": {"ok": "ç"}},
        {"jsonrpc": "2.0", "method": "log", "params": {"message": "hi"}},
    ]
    stream.close()
    writer.send_result(2, None)
    assert writer.closed


# --- protocol ----------------------------------------------------------------

@pytest.fixture
def pdf(tmp_path) -> Path:
    path = tmp_path / "book.pdf"
    path.write_bytes(b"%PDF-1.4")
    return path


def test_decode_comic_request_with_options(pdf, tmp_path):
    request = protocol.decode_conversion_request({
        "pdfPath": str(pdf), "outputDir": str(tmp_path / "out"), "startPage": 2, "maxPages": 5,
        "language": "pt-BR", "mode": "comic",
        "options": {"profile": "kobo-libra", "direction": "ltr", "color": True, "enhance": True},
    })
    assert isinstance(request.settings, ComicSettings)
    layout = request.settings.layout
    assert (layout.device.name, layout.rtl, layout.color, layout.crop) == ("kobo-libra", False, True, True)
    assert request.settings.enhance and request.language == "pt-BR"
    assert (request.pages.start_page, request.pages.max_pages, request.output_root) == (2, 5, tmp_path / "out")


def test_decode_defaults_to_text_mode(pdf):
    request = protocol.decode_conversion_request({"pdfPath": str(pdf)})
    assert request.settings == TextSettings() and request.output_root is None


@pytest.mark.parametrize("change, message", [
    ({"pdfPath": "book.pdf"}, "absolute"),
    ({"pdfPath": "/does/not/exist.pdf"}, "existing PDF"),
    ({"maxPages": 0}, "maxPages"),
    ({"startPage": True}, "startPage"),
    ({"mode": "audio"}, "mode"),
    ({"surprise": 1}, "unknown params key(s): surprise"),
    ({"mode": "comic", "options": {"profile": "kindle-99"}}, "options.profile"),
    ({"mode": "comic", "options": {"forceOcr": True}}, "unknown options key(s): forceOcr"),
    ({"options": {"forceOcr": "yes"}}, "options.forceOcr"),
    ({"options": []}, "options must be an object"),
])
def test_decode_rejects_bad_params(pdf, change, message):
    params = {"pdfPath": str(pdf), **change}
    with pytest.raises(RpcError) as caught:
        protocol.decode_conversion_request(params)
    assert caught.value.code is ErrorCode.INVALID_PARAMS and message in caught.value.message


# --- scheduler ---------------------------------------------------------------

class RecordingListener:
    def __init__(self) -> None:
        self.events: list[tuple] = []
        self.ended = threading.Event()

    def job_started(self, job_id):
        self.events.append(("started", job_id))

    def job_progress(self, job_id, event):
        self.events.append(("progress", job_id, event.current))

    def job_finished(self, job_id, result):
        self.events.append(("finished", job_id))
        self.ended.set()

    def job_failed(self, job_id, error):
        self.events.append(("failed", job_id, str(error)))
        self.ended.set()

    def job_cancelled(self, job_id):
        self.events.append(("cancelled", job_id))
        self.ended.set()


class BlockingRunner:
    """Runs until released; reports one progress event and honours cancellation."""

    def __init__(self) -> None:
        self.started = threading.Event()
        self.release = threading.Event()
        self.fail_with: Exception | None = None

    def __call__(self, request, on_progress, cancel):
        self.started.set()
        on_progress(ProgressEvent(Stage.PAGES, 1, 2))
        assert self.release.wait(TIMEOUT)
        cancel.check()
        if self.fail_with is not None:
            raise self.fail_with
        return ConversionResult(request.pdf_path.parent, request.pdf_path.with_suffix(".epub"))


def request_for(name: str) -> ConversionRequest:
    return ConversionRequest(Path("/books") / name, TextSettings())


@pytest.fixture
def scheduler_parts():
    runner, listener = BlockingRunner(), RecordingListener()
    scheduler = JobScheduler(runner, listener)
    scheduler.start()
    yield scheduler, runner, listener
    runner.release.set()
    scheduler.shutdown(timeout=TIMEOUT)


def states(scheduler):
    return {job.job_id: job.state for job in scheduler.snapshot()}


def test_jobs_run_in_order_and_finish(scheduler_parts):
    scheduler, runner, listener = scheduler_parts
    job_id = scheduler.register(request_for("a.pdf"))
    assert states(scheduler) == {job_id: JobState.QUEUED}
    scheduler.enqueue(job_id)
    assert runner.started.wait(TIMEOUT)
    assert states(scheduler) == {job_id: JobState.RUNNING}
    runner.release.set()
    assert listener.ended.wait(TIMEOUT)
    assert listener.events == [("started", job_id), ("progress", job_id, 1), ("finished", job_id)]
    assert states(scheduler) == {job_id: JobState.FINISHED}


def test_cancel_queued_job_is_immediate_and_it_never_runs(scheduler_parts):
    scheduler, runner, listener = scheduler_parts
    first = scheduler.register(request_for("a.pdf"))
    second = scheduler.register(request_for("b.pdf"))
    scheduler.enqueue(first)
    scheduler.enqueue(second)
    assert runner.started.wait(TIMEOUT)
    assert scheduler.cancel(second) is JobState.CANCELLED
    assert ("cancelled", second) in listener.events
    listener.ended.clear()  # set by the cancellation above
    runner.release.set()
    assert listener.ended.wait(TIMEOUT)
    assert scheduler.shutdown(timeout=TIMEOUT)
    assert ("started", second) not in listener.events
    assert states(scheduler) == {first: JobState.FINISHED, second: JobState.CANCELLED}


def test_cancel_running_job_takes_effect_at_its_next_check(scheduler_parts):
    scheduler, runner, listener = scheduler_parts
    job_id = scheduler.register(request_for("a.pdf"))
    scheduler.enqueue(job_id)
    assert runner.started.wait(TIMEOUT)
    assert scheduler.cancel(job_id) is JobState.RUNNING
    runner.release.set()
    assert listener.ended.wait(TIMEOUT)
    assert listener.events[-1] == ("cancelled", job_id)
    assert scheduler.cancel(job_id) is JobState.CANCELLED  # terminal: left alone
    with pytest.raises(JobNotFound):
        scheduler.cancel("job-404")


def test_failed_job_reports_the_error(scheduler_parts):
    scheduler, runner, listener = scheduler_parts
    runner.fail_with = ValueError("broken PDF")
    runner.release.set()
    job_id = scheduler.register(request_for("a.pdf"))
    scheduler.enqueue(job_id)
    assert listener.ended.wait(TIMEOUT)
    assert listener.events[-1] == ("failed", job_id, "broken PDF")
    assert states(scheduler) == {job_id: JobState.FAILED}


def test_shutdown_cancels_everything_and_refuses_new_jobs(scheduler_parts):
    scheduler, runner, listener = scheduler_parts
    running = scheduler.register(request_for("a.pdf"))
    queued = scheduler.register(request_for("b.pdf"))
    scheduler.enqueue(running)
    scheduler.enqueue(queued)
    assert runner.started.wait(TIMEOUT)
    runner.release.set()
    assert scheduler.shutdown(timeout=TIMEOUT)
    assert states(scheduler) == {running: JobState.CANCELLED, queued: JobState.CANCELLED}
    with pytest.raises(SchedulerClosed):
        scheduler.register(request_for("c.pdf"))


def test_actions_run_on_the_job_thread_between_jobs(scheduler_parts):
    scheduler, runner, _ = scheduler_parts
    ran_on: list[str] = []
    done = threading.Event()
    scheduler.run_on_job_thread(lambda: (ran_on.append(threading.current_thread().name), done.set()))
    assert done.wait(TIMEOUT) and ran_on == ["pdf2epub-jobs"]


# --- server ------------------------------------------------------------------

def test_throttle_lets_stage_changes_and_last_units_through():
    now = [0.0]
    throttle = ProgressThrottle(interval=1.0, clock=lambda: now[0])
    sent = [throttle.should_send("j", ProgressEvent(Stage.PAGES, n, 10)) for n in range(3)]
    assert sent == [True, False, False]
    assert throttle.should_send("j", ProgressEvent(Stage.PAGES, 10, 10))
    assert throttle.should_send("j", ProgressEvent(Stage.PACKAGING))
    now[0] = 0.5
    assert not throttle.should_send("j", ProgressEvent(Stage.PACKAGING))
    now[0] = 1.6
    assert throttle.should_send("j", ProgressEvent(Stage.PACKAGING))


def test_throttle_lets_a_new_marker_step_through():
    throttle = ProgressThrottle(interval=1.0, clock=lambda: 0.0)
    assert throttle.should_send("j", ProgressEvent(Stage.EXTRACTING, 1, 9, "Recognizing Layout"))
    assert not throttle.should_send("j", ProgressEvent(Stage.EXTRACTING, 2, 9, "Recognizing Layout"))
    assert throttle.should_send("j", ProgressEvent(Stage.EXTRACTING, 0, 40, "Recognizing Text"))


def test_out_of_memory_is_recognised_by_name_or_message():
    OutOfMemoryError = type("OutOfMemoryError", (RuntimeError,), {})
    assert is_out_of_memory(OutOfMemoryError("x"))
    assert is_out_of_memory(RuntimeError("CUDA out of memory. Tried to allocate"))
    assert not is_out_of_memory(ValueError("bad page"))


class Messages:
    """Thread-safe stream that collects the worker's JSON messages."""

    def __init__(self) -> None:
        self._buffer = ""
        self._condition = threading.Condition()

    def write(self, text: str) -> None:
        with self._condition:
            self._buffer += text
            self._condition.notify_all()

    def flush(self) -> None:
        pass

    def all(self) -> list[dict]:
        with self._condition:
            return [json.loads(line) for line in self._buffer.splitlines()]

    def wait_for(self, predicate) -> None:
        with self._condition:
            assert self._condition.wait_for(
                lambda: any(predicate(json.loads(line)) for line in self._buffer.splitlines()), TIMEOUT)


def call(request_id, method, params=None) -> str:
    message = {"jsonrpc": "2.0", "id": request_id, "method": method}
    if params is not None:
        message["params"] = params
    return json.dumps(message)


@pytest.fixture
def server_parts():
    messages = Messages()
    writer = MessageWriter(messages)
    runner = BlockingRunner()
    released: list[bool] = []
    scheduler = JobScheduler(runner, NotifyingListener(writer))
    server = WorkerServer(writer, scheduler, device="cpu", release_models=lambda: released.append(True))
    scheduler.start()
    yield server, scheduler, runner, messages, released
    runner.release.set()
    scheduler.shutdown(timeout=TIMEOUT)


def test_initialize_describes_the_worker(server_parts):
    server, _, _, messages, _ = server_parts
    server.handle_line(call(1, "initialize"))
    result = messages.all()[0]["result"]
    assert result["protocolVersion"] == protocol.PROTOCOL_VERSION and result["device"] == "cpu"
    assert "kindle-paperwhite" in {profile["name"] for profile in result["profiles"]}
    assert result["modes"] == ["text", "comic"]


def test_convert_replies_with_the_job_id_before_any_job_notification(server_parts, pdf):
    server, _, runner, messages, _ = server_parts
    server.handle_line(call(1, "convert", {"pdfPath": str(pdf), "mode": "comic"}))
    runner.release.set()
    messages.wait_for(lambda m: m.get("method") == "job/finished")
    sent = messages.all()
    assert sent[0] == {"jsonrpc": "2.0", "id": 1, "result": {"jobId": "job-1"}}
    assert [m.get("method") for m in sent[1:]] == ["job/started", "job/progress", "job/finished"]
    assert sent[2]["params"] == {"jobId": "job-1", "stage": "pages", "current": 1, "total": 2, "detail": None}
    assert sent[3]["params"]["epubPath"] == str(pdf.with_suffix(".epub"))


def test_cancel_and_list_jobs(server_parts, pdf):
    server, _, runner, messages, _ = server_parts
    server.handle_line(call(1, "convert", {"pdfPath": str(pdf)}))
    assert runner.started.wait(TIMEOUT)
    server.handle_line(call(2, "cancel", {"jobId": "job-1"}))
    server.handle_line(call(3, "cancel", {"jobId": "job-9"}))
    runner.release.set()
    messages.wait_for(lambda m: m.get("method") == "job/cancelled")
    server.handle_line(call(4, "listJobs"))
    replies = {m["id"]: m for m in messages.all() if "id" in m}
    assert replies[2]["result"] == {"jobId": "job-1", "state": "running"}
    assert replies[3]["error"]["code"] == ErrorCode.JOB_NOT_FOUND
    assert replies[4]["result"]["jobs"] == [{"jobId": "job-1", "pdfPath": str(pdf), "state": "cancelled"}]


def test_failed_job_notification_carries_an_error_object(server_parts, pdf):
    server, _, runner, messages, _ = server_parts
    runner.fail_with = RuntimeError("CUDA out of memory. Tried to allocate 1 GiB")
    runner.release.set()
    server.handle_line(call(1, "convert", {"pdfPath": str(pdf)}))
    messages.wait_for(lambda m: m.get("method") == "job/failed")
    failed = next(m for m in messages.all() if m.get("method") == "job/failed")
    assert failed["params"]["error"]["code"] == ErrorCode.OUT_OF_MEMORY
    assert failed["params"]["error"]["data"] == {"type": "RuntimeError"}


def test_errors_unknown_methods_and_notifications(server_parts):
    server, _, _, messages, _ = server_parts
    server.handle_line("{broken")
    server.handle_line(call(1, "teleport"))
    server.handle_line(call(2, "convert", {"pdfPath": "relative.pdf"}))
    server.handle_line('{"jsonrpc":"2.0","method":"listJobs"}')  # notification: no reply
    sent = messages.all()
    assert [(m["id"], m["error"]["code"]) for m in sent] == [
        (None, ErrorCode.PARSE_ERROR), (1, ErrorCode.METHOD_NOT_FOUND), (2, ErrorCode.INVALID_PARAMS)]


def test_release_models_runs_on_the_job_thread(server_parts):
    server, scheduler, _, messages, released = server_parts
    server.handle_line(call(1, "releaseModels"))
    assert messages.all()[0]["result"] == {"scheduled": True}
    assert scheduler.shutdown(timeout=TIMEOUT)  # the queued action runs before the thread stops
    assert released == [True]


def test_serve_stops_after_shutdown_and_cancels_queued_jobs(server_parts, pdf):
    server, scheduler, runner, messages, _ = server_parts
    runner.release.set()
    lines = [call(1, "shutdown"), call(2, "convert", {"pdfPath": str(pdf)})]
    server.serve(lines)
    assert [m.get("id") for m in messages.all()] == [1]  # nothing read after shutdown
    with pytest.raises(SchedulerClosed):
        scheduler.register(ConversionRequest(pdf, TextSettings()))

