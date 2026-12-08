from contextlib import asynccontextmanager
from importlib.metadata import distribution

from fastapi import FastAPI, Request
from fastapi.openapi.docs import get_swagger_ui_html
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from app.db.database import initialize_database
from app.routes.devices import router
from app.services.device_service import DeviceAlreadyExistsError, DeviceNotFoundError


@asynccontextmanager
async def lifespan(app: FastAPI):
	initialize_database()
	yield


app = FastAPI(
	title="NetPulse", description="Persistent device monitoring API",
	docs_url=None, lifespan=lifespan,
)
app.mount(
	"/swagger-assets",
	StaticFiles(directory=distribution("swagger-ui-py").locate_file("swagger_ui/static")),
	name="swagger-assets",
)
app.include_router(router)


@app.exception_handler(DeviceAlreadyExistsError)
async def device_already_exists_handler(request: Request, error: DeviceAlreadyExistsError) -> JSONResponse:
	return JSONResponse(status_code=409, content={"detail": "Device ID already exists"})


@app.exception_handler(DeviceNotFoundError)
async def device_not_found_handler(request: Request, error: DeviceNotFoundError) -> JSONResponse:
	return JSONResponse(status_code=404, content={"detail": "Device not found"})


@app.get("/docs", include_in_schema=False)
async def swagger_docs():
	return get_swagger_ui_html(
		openapi_url=app.openapi_url,
		title=f"{app.title} - Swagger UI",
		swagger_js_url="/swagger-assets/swagger-ui-bundle.js",
		swagger_css_url="/swagger-assets/swagger-ui.css",
		swagger_favicon_url="/swagger-assets/favicon-32x32.png",
	)