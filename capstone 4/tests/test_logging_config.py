import json
import logging

import pytest
import structlog

from app.logging_config import configure_logging, redact_sensitive_fields, safe_device_id


def test_json_logging_and_no_duplicate_handlers(capfd):
    uvicorn_handlers = list(logging.getLogger("uvicorn").handlers)
    configure_logging()
    configure_logging()
    structlog.get_logger("netpulse.tests").info("logging_ready", device_id="RTR-TEST")
    output = capfd.readouterr().err.splitlines()
    assert len(output) == 1
    event = json.loads(output[0])
    assert event["event"] == "logging_ready"
    assert event["level"] == "info"
    assert event["device_id"] == "RTR-TEST"
    assert event["timestamp"].endswith("Z")
    assert logging.getLogger("uvicorn").handlers == uvicorn_handlers
    assert len([handler for handler in logging.getLogger("netpulse").handlers
                if handler.name == "netpulse_json"]) == 1


def test_rendered_json_masks_fake_token(capfd):
    configure_logging()
    structlog.get_logger("netpulse.tests").info(
        "redaction_demo", token="DEMO-DO-NOT-USE", device_id="RTR-TEST"
    )
    output = capfd.readouterr().err
    assert "DEMO-DO-NOT-USE" not in output
    event = json.loads(output)
    assert event["token"] == "***"
    assert event["device_id"] == "RTR-TEST"


@pytest.mark.parametrize("key", ["password", "TOKEN", "Api_Key", "Authorization", "SECRET"])
def test_case_insensitive_exact_redaction(key):
    event = {key: "DEMO-DO-NOT-USE", "device_id": "RTR-TEST", "token_count": 2}
    assert redact_sensitive_fields(None, "info", event) == {
        key: "***", "device_id": "RTR-TEST", "token_count": 2,
    }


def test_exception_trace_omits_secret_messages_and_source(capfd):
    configure_logging()
    try:
        raise RuntimeError("DEMO-DO-NOT-USE")
    except RuntimeError:
        structlog.get_logger("netpulse.tests").exception("failure_demo", error_type="RuntimeError")
    output = capfd.readouterr().err
    assert "DEMO-DO-NOT-USE" not in output
    event = json.loads(output)
    assert event["level"] == "error"
    assert event["exception"]["type"] == "RuntimeError"
    assert event["exception"]["frames"]
    assert set(event["exception"]["frames"][0]) == {"file", "function", "line"}


@pytest.mark.parametrize("value", ["bad\nheader", "token=DEMO-DO-NOT-USE", "x" * 65, ""])
def test_unsafe_device_identifiers_are_not_logged(value):
    assert safe_device_id(value) == "[invalid]"