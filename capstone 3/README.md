# NetPulse

An educational device-monitoring API with persistent SQLite storage. It does not ping real devices. Devices and alerts survive server restarts.

## Setup and run

Open the `capstone 3` folder in VS Code. From that folder on Linux (Python 3.11+):

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m uvicorn app.main:app --reload
```

The project settings point VS Code at `.venv/bin/python`. If needed, use **Python: Select Interpreter** and choose that environment. Open http://127.0.0.1:8000/docs for Swagger UI or http://127.0.0.1:8000/openapi.json for the generated contract.

Run the isolated tests from the project root:

```bash
python -m pytest -q
```

Compare sequential and concurrent simulated probes:

```bash
python -m examples.async_probe_demo
```

Demonstrate Create, Read, Update and Delete in a temporary SQLite database:

```bash
python -m examples.sqlite_crud_demo
```

The demo uses `session.delete()` only on a disposable sample device. There is no public DELETE endpoint, and neither the demo nor the tests use the live `netpulse.db`.

## Swagger walkthrough

On an empty disposable lab database, register a device using `POST /devices`:

```json
{"device_id":"RTR-101","name":"Branch Router","device_type":"router","ip_address":"192.168.10.1","status":"online"}
```

Expect 201. Register a second device with `{"device_id":"SW-102","name":"Floor Switch","device_type":"switch","ip_address":"192.168.10.2","status":"online"}`. `GET /devices/summary` returns `total_devices=2`, `online_count=2`, `offline_count=0` and `device_types=["router","switch"]`.

Use `PATCH /devices/RTR-101/status` with `{"status":"offline"}` and expect 200. `GET /alerts` shows one alert. Repeat the PATCH: still one alert. Duplicate registration returns 409; invalid fields return 422; missing devices return 404.

`GET /devices/RTR-101/probe` returns `simulated=true` and `reachable=true` without changing status or alerts. Stop Uvicorn with Ctrl+C, then run the same command from the same project root. `GET /devices` and `GET /alerts` must still show two devices and one alert; the summary now has one online and one offline device. Compare `GET /devices` before and after pytest to confirm tests leave live data unchanged.

Use fresh IDs on an existing database and adjust counts. Only delete `netpulse.db` with the server stopped if you have confirmed all data is disposable. The database is ignored by Git and must not be submitted.

## Architecture

Routes handle HTTP requests, and centralized exception handlers translate domain errors. The unchanged `DeviceService` owns the online-to-offline-only alert rule, summary counts and duplicate checks. The unchanged `DeviceRepository` Protocol defines `add_device(device) -> DeviceResponse`, `list_devices() -> list[DeviceResponse]`, `get_device(device_id) -> DeviceResponse | None`, `update_status(device_id, status) -> DeviceResponse | None`, `save_alert(alert) -> None` and `list_alerts() -> list[AlertResponse]`. Both in-memory and SQLAlchemy repositories implement it and return detached Pydantic values.

`app/db/database.py` owns the SQLite engine, schema initialization and session dependency. `Depends(get_session, scope="function")` supplies one session per request, commits once before sending a successful response, rolls back on any exception (including commit failure), and always closes. Repositories stage writes; services and routes never commit. Device status and its alert are committed or rolled back together. SQLite timestamps are restored to UTC when converted to the original alert response.

The startup lifespan imports ORM models before `Base.metadata.create_all()`. The URL `sqlite:///./netpulse.db` is relative to the current working directory: always start from this project root. Tests create a fresh SQLite file under pytest's temporary directory, reuse the same session dependency and dispose their engines. The original in-memory tests and `asyncio.run` probe test remain intact.

FastAPI generates `/openapi.json` from route declarations and Pydantic models, including response codes, validation rules, and examples; Swagger UI renders that contract at `/docs`.

## Python and ASGI runtime

Python executes the application modules. Uvicorn is the ASGI server; `app.main:app` is the FastAPI ASGI application it imports. ASGI supports asynchronous endpoints such as the simulated probe and asynchronous network I/O. The older WSGI interface is synchronous and does not natively support async endpoints or WebSockets.

Synchronous SQLAlchemy lookups must not block the async event loop. Database routes and the probe's existence-check dependency use `def`, so FastAPI runs them in its thread pool; only the simulated probe awaits asynchronously. SQLite uses `check_same_thread=False` for this request-scoped sync setup. This beginner lab uses no database server, migrations, authentication, logging middleware or correlation IDs.

## Evidence

Capture `/docs` with the original endpoints, two saved devices and summary, one offline alert, data after a Uvicorn restart, passing pytest output and the local Git commit. Do not include `netpulse.db`. The baseline and completion commits are local only; no push is required.

## Current sample output

The browser captures below show five persisted sample devices: two online and three offline, with three offline alerts. They were captured after adding sample data; the earlier walkthrough screenshots show the original two-device lab run. The database itself is not included in this repository.

### Devices

![Five registered devices](evidence/devices-output.png)

### Summary

![Device summary: five total, two online, three offline](evidence/summary-output.png)

### Alerts

![Three online-to-offline alerts](evidence/alerts-output.png)