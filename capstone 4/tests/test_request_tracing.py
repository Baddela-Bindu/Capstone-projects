import asyncio
import json
import re

import httpx
import pytest
from fastapi.testclient import TestClient

from app import main
from app.repositories.sqlalchemy_device_repository import SQLAlchemyDeviceRepository
from app.services.device_service import DeviceService


def json_events(capfd):
    captured = capfd.readouterr()
    return [json.loads(line) for line in (captured.out + captured.err).splitlines()
            if line.startswith("{")]


@pytest.fixture
def trace_device():
    return {
        "device_id": "RTR-TEST", "name": "Test Router", "device_type": "router",
        "ip_address": "192.168.10.41", "status": "online",
    }


@pytest.mark.parametrize("supplied", [None, "lab-trace-101", "A_1-2", "x" * 64, "", "bad id", "bad!", "x" * 65])
def test_request_id_headers_and_completion(client, capfd, supplied):
    headers = {} if supplied is None else {"X-Request-ID": supplied}
    response = client.get("/health", headers=headers)
    assert response.status_code == 200
    request_id = response.headers["X-Request-ID"]
    if supplied is not None and re.fullmatch(r"[A-Za-z0-9_-]{1,64}", supplied):
        assert request_id == supplied
    else:
        assert re.fullmatch(r"[0-9a-f]{32}", request_id)
    events = json_events(capfd)
    assert len(events) == 1
    assert events[0]["event"] == "request_completed"
    assert events[0]["request_id"] == request_id
    assert events[0]["level"] == "info"
    assert events[0]["timestamp"].endswith("Z")
    assert events[0]["status_code"] == 200
    assert events[0]["method"] == "GET"
    assert events[0]["path"] == "/health"
    assert events[0]["duration_ms"] >= 0


def test_route_service_and_commit_share_request_id(client, trace_device, database_factory, capfd):
    response = client.post("/devices", json=trace_device, headers={"X-Request-ID": "register-401"})
    assert response.status_code == 201
    events = json_events(capfd)
    assert [event["event"] for event in events] == [
        "device_registration_requested", "device_registered", "request_completed",
    ]
    assert {event["request_id"] for event in events} == {"register-401"}
    response = client.patch(
        "/devices/RTR-TEST/status", json={"status": "offline"},
        headers={"X-Request-ID": "lab-trace-401"},
    )
    assert response.status_code == 200
    assert response.headers["X-Request-ID"] == "lab-trace-401"
    events = json_events(capfd)
    assert [event["event"] for event in events] == [
        "device_status_changed", "offline_alert_created", "request_completed",
    ]
    assert {event["request_id"] for event in events} == {"lab-trace-401"}
    assert events[-1]["path"] == "/devices/{device_id}/status"
    with database_factory() as session:
        service = DeviceService(SQLAlchemyDeviceRepository(session))
        assert service.get("RTR-TEST").status == "offline"
        assert len(service.list_alerts()) == 1
    assert client.patch("/devices/RTR-TEST/status", json={"status": "offline"}).status_code == 200
    assert [event["event"] for event in json_events(capfd)] == ["request_completed"]
    assert len(client.get("/alerts").json()) == 1


def test_handled_errors_have_one_warning(client, trace_device, capfd):
    assert client.post("/devices", json=trace_device).status_code == 201
    json_events(capfd)
    response = client.get("/devices/unknown-404", headers={"X-Request-ID": "lab-trace-301"})
    assert response.status_code == 404
    assert response.json() == {"detail": "Device not found"}
    events = json_events(capfd)
    warnings = [event for event in events if event["level"] == "warning"]
    assert len(warnings) == 1
    assert warnings[0]["event"] == "device_not_found"
    assert warnings[0]["error_type"] == "DeviceNotFoundError"
    assert warnings[0]["device_id"] == "unknown-404"
    assert {event["request_id"] for event in events} == {"lab-trace-301"}
    assert events[-1]["status_code"] == 404
    response = client.post("/devices", json=trace_device, headers={"X-Request-ID": "duplicate-401"})
    assert response.status_code == 409
    assert response.json() == {"detail": "Device ID already exists"}
    events = json_events(capfd)
    assert len([event for event in events if event["level"] == "warning"]) == 1
    assert events[-1]["status_code"] == 409
    assert {event["request_id"] for event in events} == {"duplicate-401"}


def test_logs_exclude_headers_query_and_request_body(client, trace_device, capfd):
    device = dict(trace_device, name="DEMO-BODY-NOT-FOR-LOGS")
    response = client.post(
        "/devices?token=DEMO-QUERY-NOT-FOR-LOGS", json=device,
        headers={"Authorization": "DEMO-AUTH-NOT-FOR-LOGS", "X-Request-ID": "DEMO-INVALID-ID!"},
    )
    assert response.status_code == 201
    captured = capfd.readouterr()
    output = captured.err + captured.out
    assert "DEMO-" not in output
    events = [json.loads(line) for line in output.splitlines() if line.startswith("{")]
    assert {event["request_id"] for event in events} == {response.headers["X-Request-ID"]}
    assert events[-1]["path"] == "/devices"


def test_unsafe_device_id_preserves_api_but_not_logs(client, trace_device, capfd):
    device = dict(trace_device, device_id="token=DEMO-DO-NOT-USE")
    response = client.post("/devices", json=device)
    assert response.status_code == 201
    assert response.json()["device_id"] == device["device_id"]
    events = json_events(capfd)
    assert all(event.get("device_id", "[invalid]") == "[invalid]" for event in events)
    assert "DEMO-DO-NOT-USE" not in json.dumps(events)


def test_unexpected_failure_logs_safely_and_rolls_back(
    client, trace_device, database_factory, monkeypatch, capfd
):
    assert client.post("/devices", json=trace_device).status_code == 201
    json_events(capfd)
    update_status = DeviceService.update_status

    def fail_after_staging(service, device_id, status):
        update_status(service, device_id, status)
        raise RuntimeError("token=DEMO-DO-NOT-USE")

    monkeypatch.setattr(DeviceService, "update_status", fail_after_staging)
    with TestClient(main.app, raise_server_exceptions=False) as failure_client:
        response = failure_client.patch(
            "/devices/RTR-TEST/status", json={"status": "offline"},
            headers={"X-Request-ID": "failure-401"},
        )
    assert response.status_code == 500
    assert response.text == "Internal Server Error"
    assert response.headers["X-Request-ID"] == "failure-401"
    events = json_events(capfd)
    errors = [event for event in events if event["level"] == "error"]
    assert len(errors) == 1
    assert errors[0]["event"] == "request_failed"
    assert errors[0]["error_type"] == "RuntimeError"
    assert errors[0]["exception"]["frames"]
    assert "DEMO-DO-NOT-USE" not in json.dumps(events)
    completions = [event for event in events if event["event"] == "request_completed"]
    assert len(completions) == 1
    assert completions[0]["status_code"] == 500
    assert {event["request_id"] for event in events} == {"failure-401"}
    with database_factory() as session:
        service = DeviceService(SQLAlchemyDeviceRepository(session))
        assert service.get("RTR-TEST").status == "online"
        assert service.list_alerts() == []


def test_422_responses_still_have_request_id(client, capfd):
    response = client.post("/devices", json={"status": "bad"}, headers={"X-Request-ID": "validation-401"})
    assert response.status_code == 422
    assert response.headers["X-Request-ID"] == "validation-401"
    events = json_events(capfd)
    assert len(events) == 1
    assert events[0]["status_code"] == 422


def test_concurrent_async_probes_keep_request_ids_isolated(client, trace_device, capfd):
    assert client.post("/devices", json=trace_device).status_code == 201
    json_events(capfd)

    async def probe_all():
        transport = httpx.ASGITransport(app=main.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as async_client:
            return await asyncio.gather(*[
                async_client.get("/devices/RTR-TEST/probe", headers={"X-Request-ID": request_id})
                for request_id in ("parallel-1", "parallel-2", "parallel-3")
            ])

    responses = asyncio.run(probe_all())
    assert [response.headers["X-Request-ID"] for response in responses] == [
        "parallel-1", "parallel-2", "parallel-3",
    ]
    assert all(response.json()["simulated"] for response in responses)
    events = json_events(capfd)
    assert len(events) == 3
    assert {event["request_id"] for event in events} == {"parallel-1", "parallel-2", "parallel-3"}