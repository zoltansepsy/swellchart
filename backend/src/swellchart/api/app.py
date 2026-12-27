"""FastAPI application. Run locally with `uv run swellchart-api`."""

import logging
import os

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import JSONResponse

from swellchart import ENGINE_VERSION, __version__
from swellchart.api.account import router as account_router
from swellchart.api.analysis import router as analysis_router
from swellchart.api.backtests import router as backtests_router
from swellchart.api.calibration import router as calibration_router
from swellchart.api.copilot import router as copilot_router
from swellchart.api.errors import ErrorResponse
from swellchart.api.gaps import router as gaps_router
from swellchart.api.market import router as market_router
from swellchart.api.market_cap import router as market_cap_router
from swellchart.api.market_context import router as market_context_router
from swellchart.api.matches import router as matches_router
from swellchart.api.moves import router as moves_router
from swellchart.api.news import router as news_router
from swellchart.api.pivots import router as pivots_router
from swellchart.api.plans import router as plans_router
from swellchart.api.releases import router as releases_router
from swellchart.api.road_map_engine import router as road_map_engine_router
from swellchart.api.road_maps import router as road_maps_router
from swellchart.api.routes import router
from swellchart.api.scenarios import router as scenarios_router
from swellchart.api.sizing import router as sizing_router
from swellchart.api.telegram import router as telegram_router
from swellchart.api.trend import router as trend_router
from swellchart.api.watchlist import router as watchlist_router
from swellchart.env import get_env
from swellchart.market_cap.left_out import LeftOut

log = logging.getLogger(__name__)

# Its unknown field names are not echoed: a client's mistake could put a secret there.
_SECRET_BODY = "/account/key"  # noqa: S105


def _report_worker_secrets() -> None:
    """The API must not be given what only the worker holds: the key that opens members' exchange
    keys, and the relay's key. It never loads them (`env.WorkerSecrets`, `env.RelaySecrets`), but
    a variable set on this service is a mistake to repair."""
    for name in ("BYBIT_KEY_SEAL_PRIVATE_KEY", "BYBIT_RELAY_PRIVATE_KEY"):
        if any(key.upper() == name and value for key, value in os.environ.items()):
            log.error("%s is set on the API: remove it, only the worker may hold it", name)


def create_app() -> FastAPI:
    _report_worker_secrets()
    app = FastAPI(title="Swellchart API", version=__version__)
    app.state.market_cap_left_out = LeftOut()
    # Added first, so it is inside CORS: a 500 carries the header too.
    app.add_middleware(ErrorResponse)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=get_env().cors_origins,
        allow_methods=["GET", "POST", "PUT", "DELETE"],
        allow_headers=["Authorization", "Content-Type"],
    )
    # A 5,000-bar candle page is about 6 times smaller gzipped; the chart loads those on a phone.
    app.add_middleware(GZipMiddleware, minimum_size=1024)

    @app.exception_handler(RequestValidationError)
    def invalid_request(request: Request, exc: RequestValidationError) -> JSONResponse:
        # FastAPI's default echoes each rejected value back as JSON, which fails for the
        # non-finite floats (Infinity, NaN) that a client can send: a 500 instead of a 422.
        detail = [
            {k: v for k, v in error.items() if k not in {"input", "ctx", "url"}}
            for error in exc.errors()
        ]
        # The name of an unknown field is the sender's text too.
        if getattr(request.scope.get("route"), "path", None) == _SECRET_BODY:
            for error in detail:
                if error["type"] == "extra_forbidden":
                    error["loc"] = error["loc"][:-1]
        return JSONResponse({"detail": detail}, status.HTTP_422_UNPROCESSABLE_CONTENT)

    @app.get("/health", tags=["health"])
    def health() -> dict[str, str]:
        return {"status": "ok", "version": __version__, "engine_version": ENGINE_VERSION}

    app.include_router(router)
    app.include_router(gaps_router)
    app.include_router(sizing_router)
    app.include_router(market_router)
    app.include_router(watchlist_router)
    app.include_router(pivots_router)
    app.include_router(scenarios_router)
    app.include_router(analysis_router)
    app.include_router(plans_router)
    app.include_router(copilot_router)
    app.include_router(telegram_router)
    app.include_router(backtests_router)
    app.include_router(calibration_router)
    app.include_router(account_router)
    app.include_router(matches_router)
    app.include_router(road_maps_router)
    app.include_router(road_map_engine_router)
    app.include_router(trend_router)
    app.include_router(news_router)
    app.include_router(releases_router)
    app.include_router(market_context_router)
    app.include_router(market_cap_router)
    app.include_router(moves_router)
    return app


app = create_app()
