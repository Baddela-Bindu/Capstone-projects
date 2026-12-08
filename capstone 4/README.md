# NetPulse

Hands-on 4 extends the existing SQLite application with safe JSON logs and one request ID per HTTP lifecycle. All existing endpoints, response models, 409/404/422 behavior, summary counts, simulated probe and online-to-offline-only alert rule remain intact. Devices and alerts survive server restarts.

## Setup and run

Open the `capstone 4` folder in VS Code. From that folder on Linux (Python 3.11+):

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m uvicorn app.main:app --reload --port 8001 --no-access-log
```

The project settings point VS Code at `.venv/bin/python`. Open http://127.0.0.1:8001/docs for Swagger UI. Port 8001 lets Hands-on 3 continue on port 8000. If port 8000 is free, the original `python -m uvicorn app.main:app --reload` command also works; adjust the URLs accordingly. Uvicorn startup lines remain plain text. Disabling access logs avoids duplicating application completion logs and printing query strings in access lines.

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

## Trace walkthrough

Do not reset or delete `netpulse.db`. Use fresh IDs; if `RTR-401` already exists, choose another and use it consistently. In `/docs`, POST this existing request schema and expect 201:

```json
{"device_id":"RTR-401","name":"Branch Router","device_type":"router","ip_address":"192.168.10.41","status":"online"}
```

Swagger does not expose arbitrary headers. Use the correctly hyphenated `X-Request-ID` in the terminal:

```bash
curl -i http://127.0.0.1:8001/health
curl -i http://127.0.0.1:8001/health -H 'X-Request-ID: lab-trace-101'
curl -i -X PATCH http://127.0.0.1:8001/devices/RTR-401/status \
	-H 'Content-Type: application/json' -H 'X-Request-ID: lab-trace-401' \
	-d '{"status":"offline"}'
curl -i http://127.0.0.1:8001/devices/unknown-404 -H 'X-Request-ID: lab-trace-301'
```

The PATCH response includes `X-Request-ID: lab-trace-401`. Its `device_status_changed`, `offline_alert_created` and `request_completed` events share that ID. GET `/alerts` shows one new alert. Repeat the PATCH: no new alert or status-change event. Summary and the async probe still work; the probe never changes stored status or alerts. The unknown lookup still returns 404 with exactly one WARNING and one completion event.

PowerShell equivalent:

```powershell
$r = Invoke-WebRequest -Uri 'http://127.0.0.1:8001/devices/RTR-401/status' -Method Patch -Headers @{'X-Request-ID'='lab-trace-401'} -ContentType 'application/json' -Body '{"status":"offline"}'
$r.Headers['X-Request-ID']
```

If console output has been saved, search it with `grep '"request_id": "lab-trace-401"' evidence/runtime.log`. Restart Uvicorn from the same directory without deleting the database to confirm persistence. Compare GET `/devices` before and after pytest; tests must leave live records unchanged.

## Log fields and safety

`request_id` identifies one HTTP request across layers; `device_id` identifies a persistent device across many requests. The middleware accepts only 1-64 ASCII letters, digits, underscores or hyphens in `X-Request-ID`; otherwise it creates a UUID hex ID. It binds context before downstream work, returns that ID in the response (including handled errors and 500s), and clears context in `finally`. Sync thread-pool work receives a copy of the context; concurrent async probes remain isolated.

Application loggers are named `netpulse.routes`, `netpulse.service`, `netpulse.errors` and `netpulse.requests`. Configuration runs once at startup with INFO as default, uses standard Python logging, and neither replaces Uvicorn handlers nor calls `basicConfig`. Structlog merges context, adds level and UTC ISO timestamp, sanitizes exceptions, redacts exact sensitive keys and renders one JSON object per event.

Example fields (timestamp and duration vary):

```json
{"event":"request_completed","level":"info","timestamp":"2026-12-08T13:00:00Z","request_id":"lab-trace-401","method":"PATCH","path":"/devices/{device_id}/status","status_code":200,"duration_ms":3.5}
```

INFO describes meaningful workflow changes and one request completion. WARNING describes handled duplicate/missing-device errors once, only in the centralized handlers. ERROR describes unexpected failures with the exception type and a safe stack of file/function/line locations; exception messages, source lines, locals and connection URLs are omitted. Failures are re-raised so the original session dependency rolls back. Uvicorn's own diagnostic output is outside the application processors; do not put real secrets into exceptions.

Never log bodies, query strings, credentials, tokens, personal data or arbitrary headers. Only validated device identifiers are logged; unsafe IDs become `[invalid]` without changing the API response. Completion uses the route template where available and otherwise the path without query strings. Service success events describe staged work; a successful request completion follows the commit, while failures can roll it back.

Redaction is a last-resort safety net for exact, case-insensitive top-level keys `password`, `token`, `api_key`, `authorization` and `secret`, replaced with `***`. It does not recursively scrub bodies or nested structures: never log them. The isolated fake-token test verifies actual rendered JSON instead of bypassing processors with `capture_logs()`:

```bash
python -m pytest -q tests/test_logging_config.py
python -m pytest -q tests/test_request_tracing.py
```

## Architecture

Routes handle HTTP requests, and centralized exception handlers translate domain errors. `DeviceService` retains the online-to-offline-only alert rule, summary counts and duplicate checks, with logging added at meaningful workflow points. The unchanged `DeviceRepository` Protocol defines `add_device(device) -> DeviceResponse`, `list_devices() -> list[DeviceResponse]`, `get_device(device_id) -> DeviceResponse | None`, `update_status(device_id, status) -> DeviceResponse | None`, `save_alert(alert) -> None` and `list_alerts() -> list[AlertResponse]`. Both repositories return detached Pydantic values.

`app/db/database.py` owns the SQLite engine, schema initialization and session dependency. `Depends(get_session, scope="function")` supplies one session per request, commits once before sending a successful response, rolls back on any exception (including commit failure), and always closes. Repositories stage writes; services and routes never commit. Device status and its alert are committed or rolled back together. SQLite timestamps are restored to UTC when converted to the original alert response.

The startup lifespan imports ORM models before `Base.metadata.create_all()`. The URL `sqlite:///./netpulse.db` is relative to the current working directory: always start from this project root. Tests create a fresh temporary SQLite file, override the same `get_session` callable with its original commit/rollback behavior, clear overrides in fixture teardown and dispose their engines. The original in-memory tests and `asyncio.run` probe test remain intact.

FastAPI generates `/openapi.json` from route declarations and Pydantic models, including response codes, validation rules, and examples; Swagger UI renders that contract at `/docs`.

## Python and ASGI runtime

Python executes the application modules. Uvicorn is the ASGI server; `app.main:app` is the FastAPI ASGI application it imports. ASGI supports asynchronous endpoints such as the simulated probe and asynchronous network I/O. The older WSGI interface is synchronous and does not natively support async endpoints or WebSockets.

Synchronous SQLAlchemy lookups must not block the async event loop. Database routes and the probe's existence-check dependency use `def`, so FastAPI runs them in its thread pool; only the simulated probe awaits asynchronously. SQLite uses `check_same_thread=False` for this request-scoped sync setup. Request tracing is pure ASGI middleware, not a database or service rewrite. This lab adds no database server, migrations, authentication, cloud monitoring or OpenTelemetry instrumentation.

## Evidence

The screenshots below show the existing endpoints, the matching response header and JSON events, one persisted offline alert with no duplicate, masked fake-token output, passing tests and the completion commit. Code and evidence are published under `capstone 4`; the database, runtime logs, virtual environment and caches are excluded.

### Existing endpoints

![Original NetPulse endpoints with JSON request tracing](evidence/hands-on-4-docs.png)

### Response request ID

![HTTP 200 response with X-Request-ID lab-trace-401](evidence/hands-on-4-response.png)

### Correlated JSON events

![Status change, offline alert and request completion sharing lab-trace-401](evidence/hands-on-4-trace.png)

### Persisted alert and repeat update

![Exactly one alert for RTR-401 with no duplicate after repeating the update](evidence/hands-on-4-alert.png)

### Redaction

![Fake token masked in actual rendered JSON output](evidence/hands-on-4-redaction.png)

### Tests

![54 passing tests](evidence/hands-on-4-tests.png)

### Completion commit

![Git completion commit without personal author details](evidence/hands-on-4-commit.png)