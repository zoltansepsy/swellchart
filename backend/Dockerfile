# One image for the api and worker services; the start command picks the role.
FROM python:3.12-slim-bookworm AS build
# Pin uv to the version that writes uv.lock (and matches uv_build in pyproject.toml).
COPY --from=ghcr.io/astral-sh/uv:0.13.12 /uv /uvx /bin/
# No BuildKit cache mounts: Railway rejects them without its own service-specific id.
ENV UV_COMPILE_BYTECODE=1 UV_PYTHON_DOWNLOADS=never UV_NO_CACHE=1
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project
COPY src ./src
RUN uv sync --locked --no-dev

FROM python:3.12-slim-bookworm
RUN useradd --create-home --uid 1000 app
# The account sync's tunnel to a relay (swellchart.account.relay).
RUN apt-get update && apt-get install -y --no-install-recommends openssh-client \
  && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY --from=build --chown=app:app /app /app
ENV PATH="/app/.venv/bin:$PATH" PYTHONUNBUFFERED=1
USER app
EXPOSE 8000
CMD ["swellchart-api"]
