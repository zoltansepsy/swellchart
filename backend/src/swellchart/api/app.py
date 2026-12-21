"""FastAPI application. Run locally with `uv run swellchart-api`."""

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from swellchart import ENGINE_VERSION, __version__
from swellchart.api.routes import router
from swellchart.env import get_env


def create_app() -> FastAPI:
    app = FastAPI(title="Swellchart API", version=__version__)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=get_env().cors_origins,
        allow_methods=["GET", "POST", "PUT", "DELETE"],
        allow_headers=["Authorization", "Content-Type"],
    )

    @app.get("/health", tags=["health"])
    def health() -> dict[str, str]:
        return {"status": "ok", "version": __version__, "engine_version": ENGINE_VERSION}

    app.include_router(router)
    return app


app = create_app()
