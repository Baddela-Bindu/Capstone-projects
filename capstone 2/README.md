# NetPulse

An educational, in-memory device-monitoring API. It does not ping devices or persist data; restarting the server clears devices and alerts.

## Setup and run

Open the `capstone2` folder in VS Code. From that folder on Linux:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
uvicorn app.main:app --reload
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

## Swagger walkthrough

After a fresh server start, register a device using `POST /devices`:

```json
{"device_id":"RTR-101","name":"Branch Router","device_type":"router","ip_address":"192.168.10.1","status":"online"}
```

Expect 201. Use `PATCH /devices/RTR-101/status` with `{"status":"offline"}` and expect 200. Run `GET /alerts` to see one alert. Repeat the PATCH and GET: the alert count remains one. Registering the same ID again returns 409. Invalid fields return 422 and a missing device returns 404. Restart the server for a clean run or use another ID.

Register a second device with `{"device_id":"SW-102","name":"Floor Switch","device_type":"switch","ip_address":"192.168.10.2","status":"online"}`. `GET /devices/summary` reports totals and sorted device types. `GET /devices/RTR-101/probe` simulates an asynchronous check without contacting a device, changing its status, or creating an alert. Devices and alerts reset whenever the application process restarts.

## Architecture

Routes handle HTTP requests, and application exception handlers translate domain errors; the service owns business rules and detects transitions; the repository owns in-memory storage and returns copies; events record offline alerts through the repository. A repository protocol defines the service's storage contract. These modules run as one deployable application, a modular monolith. A future database repository could implement the same methods and be injected into the service without changing its business rules.

FastAPI generates `/openapi.json` from route declarations and Pydantic models, including response codes, validation rules, and examples; Swagger UI renders that contract at `/docs`.