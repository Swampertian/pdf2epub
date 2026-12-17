
import json
import threading
from dataclasses import dataclass
from enum import IntEnum
from typing import Any, TextIO

JSONRPC_VERSION = "2.0"

JsonObject = dict[str, Any]
RequestId = str | int


class ErrorCode(IntEnum):
    # Defined by JSON-RPC 2.0.
    PARSE_ERROR = -32700
    INVALID_REQUEST = -32600
    METHOD_NOT_FOUND = -32601
    INVALID_PARAMS = -32602
    INTERNAL_ERROR = -32603
    # Server-defined range (-32000 to -32099).
    JOB_FAILED = -32001
    OUT_OF_MEMORY = -32002
    JOB_NOT_FOUND = -32003
    SHUTTING_DOWN = -32004


class RpcError(Exception):
    """An error to report to the client as a JSON-RPC error object."""

    def __init__(self, code: ErrorCode, message: str, data: JsonObject | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.data = data

    def to_json(self) -> JsonObject:
        error: JsonObject = {"code": int(self.code), "message": self.message}
        if self.data is not None:
            error["data"] = self.data
        return error


@dataclass(frozen=True)
class Request:
    """A parsed call. request_id is None for a notification, which gets no reply."""
    method: str
    params: JsonObject
    request_id: RequestId | None

    @property
    def is_notification(self) -> bool:
        return self.request_id is None


class InvalidMessage(RpcError):
    """A line that is not a valid request; request_id is what could be recovered (or None)."""

    def __init__(self, code: ErrorCode, message: str, request_id: RequestId | None = None) -> None:
        super().__init__(code, message)
        self.request_id = request_id


def _valid_id(value: Any) -> bool:
    # bool is an int subclass, but not a valid id.
    return isinstance(value, str) or (isinstance(value, int) and not isinstance(value, bool))


def parse_request(line: str) -> Request:
    """Decode one line into a Request, or raise InvalidMessage."""
    try:
        message = json.loads(line)
    except json.JSONDecodeError as e:
        raise InvalidMessage(ErrorCode.PARSE_ERROR, f"Parse error: {e.msg}") from None
    if isinstance(message, list):
        raise InvalidMessage(ErrorCode.INVALID_REQUEST, "Batch requests are not supported")
    if not isinstance(message, dict):
        raise InvalidMessage(ErrorCode.INVALID_REQUEST, "A request must be a JSON object")

    has_id = "id" in message
    raw_id = message.get("id")
    if has_id and not _valid_id(raw_id):
        raise InvalidMessage(ErrorCode.INVALID_REQUEST, "id must be a string or an integer")
    request_id: RequestId | None = raw_id if has_id else None

    if message.get("jsonrpc") != JSONRPC_VERSION:
        raise InvalidMessage(ErrorCode.INVALID_REQUEST, 'jsonrpc must be "2.0"', request_id)
    method = message.get("method")
    if not isinstance(method, str) or not method:
        raise InvalidMessage(ErrorCode.INVALID_REQUEST, "method must be a non-empty string", request_id)
    params = message.get("params", {})
    if not isinstance(params, dict):
        raise InvalidMessage(ErrorCode.INVALID_PARAMS, "params must be an object", request_id)
    return Request(method, params, request_id)


class MessageWriter:
    """
    Thread-safe writer of newline-delimited JSON messages.

    Several threads (request handling, the job thread, logging) share one
    writer; each message is written and flushed whole under a lock. Once the
    stream is gone (the client exited) further messages are dropped.
    """

    def __init__(self, stream: TextIO) -> None:
        self._stream = stream
        self._lock = threading.Lock()
        self._closed = False

    @property
    def closed(self) -> bool:
        return self._closed

    def send_result(self, request_id: RequestId, result: Any) -> None:
        self._write({"jsonrpc": JSONRPC_VERSION, "id": request_id, "result": result})

    def send_error(self, request_id: RequestId | None, error: RpcError) -> None:
        self._write({"jsonrpc": JSONRPC_VERSION, "id": request_id, "error": error.to_json()})

    def send_notification(self, method: str, params: JsonObject) -> None:
        self._write({"jsonrpc": JSONRPC_VERSION, "method": method, "params": params})

    def _write(self, message: JsonObject) -> None:
        line = json.dumps(message, ensure_ascii=False, separators=(",", ":")) + "\n"
        with self._lock:
            if self._closed:
                return
            try:
                self._stream.write(line)
                self._stream.flush()
            except (OSError, ValueError):
                self._closed = True
