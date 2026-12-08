import logging
import re
import sys
import traceback
from pathlib import Path
from typing import Any

import structlog


SENSITIVE_FIELDS = {"password", "token", "api_key", "authorization", "secret"}
SAFE_IDENTIFIER = re.compile(r"[A-Za-z0-9_-]{1,64}")
_configured = False


class SafeBoundLogger(structlog.stdlib.BoundLogger):
    def exception(self, event=None, *args, **kwargs):
        kwargs.setdefault("exc_info", True)
        return self.error(event, *args, **kwargs)


class ConsoleStream:
    def write(self, message: str) -> int:
        return sys.stderr.write(message)

    def flush(self) -> None:
        sys.stderr.flush()


def safe_device_id(device_id: str) -> str:
    return device_id if SAFE_IDENTIFIER.fullmatch(device_id) else "[invalid]"


def redact_sensitive_fields(logger, method_name, event_dict: dict[str, Any]) -> dict[str, Any]:
    for key in event_dict:
        if key.casefold() in SENSITIVE_FIELDS:
            event_dict[key] = "***"
    return event_dict


def format_safe_exception(logger, method_name, event_dict: dict[str, Any]) -> dict[str, Any]:
    exception_info = event_dict.pop("exc_info", None)
    if exception_info:
        if exception_info is True:
            exception_info = sys.exc_info()
        exception_type, exception, exception_traceback = exception_info
        if exception_type is not None:
            event_dict["exception"] = {
                "type": exception_type.__name__,
                "frames": [
                    {"file": Path(frame.filename).name, "function": frame.name, "line": frame.lineno}
                    for frame in traceback.extract_tb(exception_traceback)
                ],
            }
    return event_dict


def configure_logging() -> None:
    global _configured
    if _configured:
        return
    application_logger = logging.getLogger("netpulse")
    handler = logging.StreamHandler(ConsoleStream())
    handler.name = "netpulse_json"
    handler.setFormatter(logging.Formatter("%(message)s"))
    if not any(existing.name == handler.name for existing in application_logger.handlers):
        application_logger.addHandler(handler)
    application_logger.setLevel(logging.INFO)
    application_logger.propagate = False
    structlog.configure(
        processors=[
            structlog.stdlib.filter_by_level,
            structlog.contextvars.merge_contextvars,
            structlog.stdlib.add_log_level,
            structlog.stdlib.add_logger_name,
            structlog.processors.TimeStamper(fmt="iso", utc=True),
            format_safe_exception,
            redact_sensitive_fields,
            structlog.processors.JSONRenderer(),
        ],
        logger_factory=structlog.stdlib.LoggerFactory(),
        wrapper_class=SafeBoundLogger,
        cache_logger_on_first_use=True,
    )
    _configured = True