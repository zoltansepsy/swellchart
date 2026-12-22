"""An unhandled error as a response the web app can read."""

from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send


class ErrorResponse:
    """Answers 500 from inside the other middleware, then raises on so the server still logs it.

    Starlette's own 500 is sent from outside every other middleware, so without this it has no
    CORS header and the browser reports a network error: the web app cannot tell that the request
    failed.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        started = False

        async def tracked(message: Message) -> None:
            nonlocal started
            started = started or message["type"] == "http.response.start"
            await send(message)

        try:
            await self.app(scope, receive, tracked)
        except Exception:
            if not started:
                response = JSONResponse({"detail": "Internal Server Error"}, 500)
                await response(scope, receive, send)
            raise
