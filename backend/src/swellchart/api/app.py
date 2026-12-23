"""FastAPI application. Run locally with `uv run swellchart-api`."""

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
from swellchart.api.pivots import router as pivots_router
from swellchart.api.plans import router as plans_router
from swellchart.api.routes import router
from swellchart.api.scenarios import router as scenarios_router
from swellchart.api.sizing import router as sizing_router
from swellchart.api.telegram import router as telegram_router
from swellchart.api.watchlist import router as watchlist_router
from swellchart.env import get_env


def create_app() -> FastAPI:
    app = FastAPI(title="Swellchart API", version=__version__)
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
    def invalid_request(_: Request, exc: RequestValidationError) -> JSONResponse:
        # FastAPI's default echoes each rejected value back as JSON, which fails for the
        # non-finite floats (Infinity, NaN) that a client can send: a 500 instead of a 422.
        detail = [
            {k: v for k, v in error.items() if k not in {"input", "ctx", "url"}}
            for error in exc.errors()
        ]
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
    return app


app = create_app()
