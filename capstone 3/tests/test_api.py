from contextlib import contextmanager

import pytest
from fastapi.testclient import TestClient

from app import main
from app.db.database import get_session
from app.models import DeviceCreate
from app.repositories.sqlalchemy_device_repository import SQLAlchemyDeviceRepository
from app.services.device_service import DeviceService


@pytest.fixture
def client(database_factory, monkeypatch):
    monkeypatch.setattr(main, "initialize_database", lambda: None)
    with TestClient(main.app) as client:
        yield client


@pytest.fixture
def payload():
    return {
        "device_id": "RTR-101", "name": "Branch Router", "device_type": "router",
        "ip_address": "192.168.10.1", "status": "online",
    }


def test_original_endpoints_and_persisted_workflow(client, payload, database_factory):
    assert client.get("/health").json() == {"status": "ok"}
    assert client.get("/docs").status_code == 200
    paths = client.get("/openapi.json").json()["paths"]
    assert set(paths) == {
        "/devices", "/devices/summary", "/devices/{device_id}",
        "/devices/{device_id}/status", "/devices/{device_id}/probe", "/alerts", "/health",
    }
    assert all("delete" not in operations for operations in paths.values())
    assert client.post("/devices", json=payload).status_code == 201
    switch = dict(payload, device_id="SW-102", name="Floor Switch",
                  device_type="switch", ip_address="192.168.10.2")
    assert client.post("/devices", json=switch).status_code == 201
    assert client.get("/devices/RTR-101").json() == payload
    assert len(client.get("/devices").json()) == 2
    assert client.get("/devices/summary").json() == {
        "total_devices": 2, "online_count": 2, "offline_count": 0,
        "device_types": ["router", "switch"],
    }
    for _ in range(2):
        response = client.patch("/devices/RTR-101/status", json={"status": "offline"})
        assert response.status_code == 200
        assert response.json()["status"] == "offline"
    alerts = client.get("/alerts").json()
    assert len(alerts) == 1
    assert set(alerts[0]) == {"device_id", "message", "timestamp"}
    assert client.get("/devices/RTR-101/probe").json() == {
        "device_id": "RTR-101", "reachable": True, "simulated": True,
    }
    assert client.get("/devices/RTR-101").json()["status"] == "offline"
    assert client.get("/alerts").json() == alerts
    with database_factory() as session:
        service = DeviceService(SQLAlchemyDeviceRepository(session))
        assert service.get("RTR-101").status == "offline"
        assert len(service.list_alerts()) == 1


def test_centralized_errors_and_validation(client, payload):
    assert client.post("/devices", json=payload).status_code == 201
    response = client.post("/devices", json=payload)
    assert response.status_code == 409
    assert response.json() == {"detail": "Device ID already exists"}
    for path in ("/devices/missing", "/devices/missing/probe"):
        response = client.get(path)
        assert response.status_code == 404
        assert response.json() == {"detail": "Device not found"}
    assert client.patch("/devices/missing/status", json={"status": "offline"}).status_code == 404
    for field, value in (("ip_address", "::1"), ("device_type", "desktop"), ("status", "bad")):
        assert client.post("/devices", json=dict(payload, **{field: value})).status_code == 422
    assert client.patch("/devices/RTR-101/status", json={"status": "bad"}).status_code == 422
    assert client.get("/devices/RTR-101").json()["status"] == "online"
    assert client.get("/alerts").json() == []


def test_request_failure_rolls_back_before_response(client, payload):
    assert client.post("/devices", json=payload).status_code == 201

    def fail_before_commit():
        with contextmanager(get_session)() as session:
            yield session
            raise RuntimeError("request failure")

    main.app.dependency_overrides[get_session] = fail_before_commit
    try:
        with pytest.raises(RuntimeError, match="request failure"):
            client.patch("/devices/RTR-101/status", json={"status": "offline"})
    finally:
        main.app.dependency_overrides.clear()
    assert client.get("/devices/RTR-101").json()["status"] == "online"
    assert client.get("/alerts").json() == []