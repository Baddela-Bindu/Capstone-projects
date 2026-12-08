from time import perf_counter
from uuid import uuid4

import structlog
from starlette.datastructures import MutableHeaders
from starlette.requests import Request
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.logging_config import SAFE_IDENTIFIER


logger = structlog.get_logger("netpulse.requests")


class RequestIDMiddleware:
    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        structlog.contextvars.clear_contextvars()
        request = Request(scope)
        supplied_id = request.headers.get("X-Request-ID", "")
        request_id = supplied_id if SAFE_IDENTIFIER.fullmatch(supplied_id) else uuid4().hex
        structlog.contextvars.bind_contextvars(request_id=request_id)
        scope.setdefault("state", {})["request_id"] = request_id
        started = perf_counter()
        status_code = 500

        async def send_with_request_id(message: Message) -> None:
            nonlocal status_code
            if message["type"] == "http.response.start":
                status_code = message["status"]
                MutableHeaders(scope=message)["X-Request-ID"] = request_id
            await send(message)

        try:
            await self.app(scope, receive, send_with_request_id)
        except Exception as error:
            logger.exception("request_failed", error_type=type(error).__name__)
            raise
        finally:
            try:
                route = scope.get("route")
                logger.info(
                    "request_completed",
                    method=request.method,
                    path=getattr(route, "path", request.url.path),
                    status_code=status_code,
                    duration_ms=round((perf_counter() - started) * 1000, 3),
                )
            finally:
                structlog.contextvars.clear_contextvars()