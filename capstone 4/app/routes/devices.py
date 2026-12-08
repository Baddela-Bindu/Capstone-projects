from typing import Annotated

import structlog
from fastapi import APIRouter, Depends, status

from app.db.database import get_session
from app.logging_config import safe_device_id
from app.models import (
    AlertResponse,
    DeviceCreate,
    DeviceResponse,
    DeviceSummary,
    ProbeResponse,
    StatusUpdate,
)
from app.repositories.sqlalchemy_device_repository import SQLAlchemyDeviceRepository
from app.services.device_service import DeviceService
from app.services.probe import simulate_device_probe


router = APIRouter()
logger = structlog.get_logger("netpulse.routes")


def get_service(session=Depends(get_session, scope="function")) -> DeviceService:
    return DeviceService(SQLAlchemyDeviceRepository(session))


ServiceDependency = Annotated[DeviceService, Depends(get_service, scope="function")]


def get_probe_target(device_id: str, service: ServiceDependency) -> DeviceResponse:
    return service.get(device_id)


@router.post(
    "/devices",
    response_model=DeviceResponse,
    status_code=status.HTTP_201_CREATED,
    responses={409: {"description": "Device ID already exists"}},
)
def register_device(device: DeviceCreate, service: ServiceDependency) -> DeviceResponse:
    logger.info("device_registration_requested", device_id=safe_device_id(device.device_id))
    return service.register(device)


@router.get("/devices", response_model=list[DeviceResponse])
def list_devices(service: ServiceDependency) -> list[DeviceResponse]:
    return service.list()


@router.get("/devices/summary", response_model=DeviceSummary)
def get_device_summary(service: ServiceDependency) -> DeviceSummary:
    return service.get_device_summary()


@router.get(
    "/devices/{device_id}",
    response_model=DeviceResponse,
    responses={404: {"description": "Device not found"}},
)
def get_device(device_id: str, service: ServiceDependency) -> DeviceResponse:
    return service.get(device_id)


@router.patch(
    "/devices/{device_id}/status",
    response_model=DeviceResponse,
    responses={404: {"description": "Device not found"}},
)
def update_device_status(
    device_id: str, update: StatusUpdate, service: ServiceDependency
) -> DeviceResponse:
    return service.update_status(device_id, update.status)


@router.get(
    "/devices/{device_id}/probe",
    response_model=ProbeResponse,
    responses={404: {"description": "Device not found"}},
)
async def probe_device(
    device_id: str,
    device: Annotated[DeviceResponse, Depends(get_probe_target, scope="function")],
) -> dict[str, str | bool]:
    return await simulate_device_probe(device_id)


@router.get("/alerts", response_model=list[AlertResponse])
def list_alerts(service: ServiceDependency) -> list[AlertResponse]:
    return service.list_alerts()


@router.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}