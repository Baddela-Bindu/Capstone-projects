from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app.db import database
from app.db.models import DeviceRow
from app.models import DeviceCreate
from app.repositories.sqlalchemy_device_repository import SQLAlchemyDeviceRepository
from app.services.device_service import DeviceService


def main() -> None:
    with TemporaryDirectory() as directory:
        engine = create_engine(f"sqlite:///{Path(directory) / 'demo.db'}")
        database.Base.metadata.create_all(bind=engine)
        factory = sessionmaker(bind=engine)
        try:
            with patch.object(database, "SessionLocal", factory):
                with contextmanager(database.get_session)() as session:
                    service = DeviceService(SQLAlchemyDeviceRepository(session))
                    device = service.register(DeviceCreate(
                        device_id="DEMO-001", name="Demo Router", device_type="router",
                        ip_address="192.168.1.1",
                    ))
                    print(f"Create: registered {device.device_id} (INSERT).")
                with contextmanager(database.get_session)() as session:
                    service = DeviceService(SQLAlchemyDeviceRepository(session))
                    print(f"Read: retrieved {service.get('DEMO-001').device_id} (SELECT).")
                    service.update_status("DEMO-001", "offline")
                    print("Update: changed status to offline and staged one alert (UPDATE).")
                with contextmanager(database.get_session)() as session:
                    row = session.scalar(select(DeviceRow).where(DeviceRow.device_id == "DEMO-001"))
                    session.delete(row)
                    print("Delete: removed the sample device using session.delete() (DELETE).")
                with factory() as session:
                    assert session.scalar(select(DeviceRow)) is None
                    print("Verified deletion in a new session; only a temporary database was used.")
        finally:
            engine.dispose()


if __name__ == "__main__":
    main()