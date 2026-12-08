from contextlib import asynccontextmanager
from importlib.metadata import distribution

import structlog
from fastapi import FastAPI, Request
from fastapi.openapi.docs import get_swagger_ui_html
from fastapi.responses import JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles

from app.db.database import initialize_database
from app.logging_config import configure_logging, safe_device_id
from app.middleware.request_id import RequestIDMiddleware
from app.routes.devices import router
from app.services.device_service import DeviceAlreadyExistsError, DeviceNotFoundError


logger = structlog.get_logger("netpulse.errors")


@asynccontextmanager
async def lifespan(app: FastAPI):
	configure_logging()
	initialize_database()
	yield


app = FastAPI(
	title="NetPulse", description="Persistent device monitoring API with JSON request tracing",
	docs_url=None, lifespan=lifespan,
)
app.mount(
	"/swagger-assets",
	StaticFiles(directory=distribution("swagger-ui-py").locate_file("swagger_ui/static")),
	name="swagger-assets",
)
app.include_router(router)
app.add_middleware(RequestIDMiddleware)


@app.exception_handler(DeviceAlreadyExistsError)
async def device_already_exists_handler(request: Request, error: DeviceAlreadyExistsError) -> JSONResponse:
	logger.warning(
		"device_already_exists", error_type=type(error).__name__,
		device_id=safe_device_id(str(error.args[0])),
	)
	return JSONResponse(status_code=409, content={"detail": "Device ID already exists"})


@app.exception_handler(DeviceNotFoundError)
async def device_not_found_handler(request: Request, error: DeviceNotFoundError) -> JSONResponse:
	logger.warning(
		"device_not_found", error_type=type(error).__name__,
		device_id=safe_device_id(str(error.args[0])),
	)
	return JSONResponse(status_code=404, content={"detail": "Device not found"})


@app.exception_handler(Exception)
async def unexpected_error_handler(request: Request, error: Exception) -> PlainTextResponse:
	return PlainTextResponse(
		"Internal Server Error", status_code=500,
		headers={"X-Request-ID": request.state.request_id},
	)


@app.get("/docs", include_in_schema=False)
async def swagger_docs():
	return get_swagger_ui_html(
		openapi_url=app.openapi_url,
		title=f"{app.title} - Swagger UI",
		swagger_js_url="/swagger-assets/swagger-ui-bundle.js",
		swagger_css_url="/swagger-assets/swagger-ui.css",
		swagger_favicon_url="/swagger-assets/favicon-32x32.png",
	)