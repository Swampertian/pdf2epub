"""
The worker's wire format: method names, parameter decoding and payloads.

Keys on the wire are camelCase; enum values are lower_snake strings. Decoding
is strict: unknown keys, wrong types and relative paths are rejected with
Invalid params, so a UI bug fails loudly instead of being half-applied.

Bump PROTOCOL_VERSION on any incompatible change.
"""
from collections.abc import Iterable
from enum import StrEnum
from pathlib import Path
from typing import Any

from .. import sections
from ..comic.devices import DEFAULT_DEVICE, DEVICES
from ..comic.image import ComicOptions
from ..jobs import ComicSettings, ConversionRequest, ConversionResult, PageSelection, TextSettings
from ..progress import ProgressEvent
from .rpc import ErrorCode, JsonObject, RpcError

PROTOCOL_VERSION = 1


class Method(StrEnum):
    INITIALIZE = "initialize"
    CONVERT = "convert"
    CANCEL = "cancel"
    LIST_JOBS = "listJobs"
    RELEASE_MODELS = "releaseModels"
    SHUTDOWN = "shutdown"


class Notification(StrEnum):
    JOB_STARTED = "job/started"
    JOB_PROGRESS = "job/progress"
    JOB_FINISHED = "job/finished"
    JOB_FAILED = "job/failed"
    JOB_CANCELLED = "job/cancelled"
    LOG = "log"


class ConversionMode(StrEnum):
    TEXT = "text"
    COMIC = "comic"


class ReadingDirection(StrEnum):
    RTL = "rtl"
    LTR = "ltr"


def invalid_params(message: str) -> RpcError:
    return RpcError(ErrorCode.INVALID_PARAMS, message)


class ParamReader:
    """
    Typed, strict access to one JSON object of params.

    Every read records the key; finish() rejects any key that was never read.
    `where` prefixes error messages, e.g. "options.profile".
    """

    def __init__(self, params: Any, where: str = "params") -> None:
        if not isinstance(params, dict):
            raise invalid_params(f"{where} must be an object")
        self._params: JsonObject = params
        self._where = where
        self._read: set[str] = set()

    def _name(self, key: str) -> str:
        return key if self._where == "params" else f"{self._where}.{key}"

    def _get(self, key: str) -> Any:
        self._read.add(key)
        return self._params.get(key)

    def required_str(self, key: str) -> str:
        value = self._get(key)
        if not isinstance(value, str) or not value:
            raise invalid_params(f"{self._name(key)} must be a non-empty string")
        return value

    def optional_str(self, key: str) -> str | None:
        value = self._get(key)
        if value is None:
            return None
        if not isinstance(value, str) or not value:
            raise invalid_params(f"{self._name(key)} must be a non-empty string or null")
        return value

    def optional_int(self, key: str, *, minimum: int) -> int | None:
        value = self._get(key)
        if value is None:
            return None
        # bool is an int subclass; true is not a page number.
        if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
            raise invalid_params(f"{self._name(key)} must be an integer >= {minimum} or null")
        return value

    def bool_or(self, key: str, default: bool) -> bool:
        value = self._get(key)
        if value is None:
            return default
        if not isinstance(value, bool):
            raise invalid_params(f"{self._name(key)} must be a boolean")
        return value

    def choice_or(self, key: str, choices: Iterable[str], default: str) -> str:
        allowed = tuple(choices)
        value = self._get(key)
        if value is None:
            return default
        if value not in allowed:
            raise invalid_params(f"{self._name(key)} must be one of: {', '.join(allowed)}")
        return value

    def required_path(self, key: str) -> Path:
        return self._absolute(key, self.required_str(key))

    def optional_path(self, key: str) -> Path | None:
        text = self.optional_str(key)
        return None if text is None else self._absolute(key, text)

    def _absolute(self, key: str, text: str) -> Path:
        # The worker's working directory is not the UI's: relative paths would be ambiguous.
        path = Path(text)
        if not path.is_absolute():
            raise invalid_params(f"{self._name(key)} must be an absolute path")
        return path

    def nested(self, key: str) -> "ParamReader":
        """Reader over an optional nested object; a missing one reads as {}."""
        value = self._get(key)
        return ParamReader({} if value is None else value, self._name(key))

    def finish(self) -> None:
        unknown = sorted(set(self._params) - self._read)
        if unknown:
            raise invalid_params(f"unknown {self._where} key(s): {', '.join(unknown)}")


def decode_conversion_request(params: JsonObject) -> ConversionRequest:
    """
    convert params -> ConversionRequest.

        {"pdfPath": "/abs/book.pdf", "outputDir": "/abs/out" | null,
         "startPage": 0, "maxPages": 10, "language": "pt-BR",
         "mode": "text" | "comic", "options": {...}}

    The PDF must exist; options depend on mode (see _text_settings and
    _comic_settings), every option is optional.
    """
    reader = ParamReader(params)
    pdf_path = reader.required_path("pdfPath")
    if pdf_path.suffix.lower() != ".pdf" or not pdf_path.is_file():
        raise invalid_params(f"pdfPath is not an existing PDF file: {pdf_path}")
    output_root = reader.optional_path("outputDir")
    pages = PageSelection(reader.optional_int("startPage", minimum=0),
                          reader.optional_int("maxPages", minimum=1))
    language = reader.optional_str("language")
    mode = ConversionMode(reader.choice_or("mode", ConversionMode, ConversionMode.TEXT))
    options = reader.nested("options")
    settings = _comic_settings(options) if mode is ConversionMode.COMIC else _text_settings(options)
    options.finish()
    reader.finish()
    return ConversionRequest(pdf_path=pdf_path, settings=settings, output_root=output_root,
                             pages=pages, language=language)


def _text_settings(options: ParamReader) -> TextSettings:
    defaults = TextSettings()
    return TextSettings(
        split_level=options.choice_or("splitLevel", sections.SPLIT_LEVELS, defaults.split_level),
        force_ocr=options.bool_or("forceOcr", defaults.force_ocr),
        extract_images=options.bool_or("extractImages", defaults.extract_images),
        cover=options.bool_or("cover", defaults.cover),
        clean=options.bool_or("clean", defaults.clean),
        skip_markdown=options.bool_or("skipMarkdown", defaults.skip_markdown),
        skip_epub=options.bool_or("skipEpub", defaults.skip_epub),
    )


def _comic_settings(options: ParamReader) -> ComicSettings:
    defaults = ComicOptions()
    profile = options.choice_or("profile", sorted(DEVICES), DEFAULT_DEVICE)
    direction = options.choice_or("direction", ReadingDirection, ReadingDirection.RTL)
    layout = ComicOptions(
        device=DEVICES[profile],
        rtl=direction == ReadingDirection.RTL,
        split_spreads=options.bool_or("splitSpreads", defaults.split_spreads),
        crop=options.bool_or("crop", defaults.crop),
        color=options.bool_or("color", defaults.color),
    )
    return ComicSettings(layout=layout, enhance=options.bool_or("enhance", False))


def decode_job_id(params: JsonObject) -> str:
    reader = ParamReader(params)
    job_id = reader.required_str("jobId")
    reader.finish()
    return job_id


def expect_no_params(params: JsonObject) -> None:
    ParamReader(params).finish()


def encode_progress(job_id: str, event: ProgressEvent) -> JsonObject:
    return {"jobId": job_id, "stage": event.stage.value, "current": event.current, "total": event.total,
            "detail": event.detail}


def encode_result(job_id: str, result: ConversionResult) -> JsonObject:
    return {
        "jobId": job_id,
        "workDir": str(result.work_dir),
        "epubPath": str(result.epub_path) if result.epub_path is not None else None,
    }
