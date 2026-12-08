from contextlib import contextmanager
from datetime import timezone

import pytest
from sqlalchemy.exc import IntegrityError

from app.db.database import get_session
from app.db.models import DeviceRow
from app.models import DeviceCreate
from app.repositories.sqlalchemy_device_repository import SQLAlchemyDeviceRepository
from app.services.device_service import DeviceService
from test_device_service import (
    test_duplicate_registration,
    test_empty_device_summary,
    test_initial_offline_registration_has_no_alert,
    test_missing_device,
    test_offline_transition_and_repeated_update,
    test_populated_device_summary,
    test_registration_and_lookup,
    test_repository_returns_copies,
)


@pytest.fixture
def service(database_factory):
    with contextmanager(get_session)() as session:
        yield DeviceService(SQLAlchemyDeviceRepository(session))


@pytest.fixture
def device():
    return DeviceCreate(
        device_id="RTR-101", name="Branch Router", device_type="router",
        ip_address="192.168.10.1",
    )


def test_persistence_across_sessions(database_factory, device):
    with contextmanager(get_session)() as session:
        service = DeviceService(SQLAlchemyDeviceRepository(session))
        service.register(device)
        service.update_status(device.device_id, "offline")
    with contextmanager(get_session)() as session:
        service = DeviceService(SQLAlchemyDeviceRepository(session))
        assert service.get(device.device_id).status == "offline"
        assert service.get_device_summary().offline_count == 1
        alerts = service.list_alerts()
        assert len(alerts) == 1
        assert alerts[0].timestamp.utcoffset() == timezone.utc.utcoffset(None)


def test_status_and_alert_rollback(database_factory, device):
    with contextmanager(get_session)() as session:
        DeviceService(SQLAlchemyDeviceRepository(session)).register(device)
    with pytest.raises(RuntimeError, match="injected failure"):
        with contextmanager(get_session)() as session:
            service = DeviceService(SQLAlchemyDeviceRepository(session))
            service.update_status(device.device_id, "offline")
            session.flush()
            raise RuntimeError("injected failure")
    with database_factory() as session:
        service = DeviceService(SQLAlchemyDeviceRepository(session))
        assert service.get(device.device_id).status == "online"
        assert service.list_alerts() == []


def test_commit_failure_rolls_back_status_and_alert(database_factory, device):
    with contextmanager(get_session)() as session:
        DeviceService(SQLAlchemyDeviceRepository(session)).register(device)
    with pytest.raises(IntegrityError):
        with contextmanager(get_session)() as session:
            service = DeviceService(SQLAlchemyDeviceRepository(session))
            service.update_status(device.device_id, "offline")
            session.add(DeviceRow(
                device_id="broken", name=None, device_type="router",
                ip_address="192.168.10.3", status="online",
            ))
    with database_factory() as session:
        service = DeviceService(SQLAlchemyDeviceRepository(session))
        assert service.get(device.device_id).status == "online"
        assert service.list_alerts() == []