# syntax=docker/dockerfile:1
# Built from the repository root: docker build -f services/control-tower/Dockerfile .
FROM python:3.12-slim AS build
COPY --from=ghcr.io/astral-sh/uv:0.11.32 /uv /usr/local/bin/uv
WORKDIR /app
COPY pyproject.toml uv.lock ./
COPY services/ services/
RUN uv sync --frozen --no-dev --package control-tower --no-editable

FROM python:3.12-slim
# Apply the Debian security fixes released since the base image was built: the image scan fails on
# fixable HIGH or CRITICAL findings (I3). The SBOM records exactly which package versions went in.
RUN apt-get update && apt-get upgrade -y --no-install-recommends && rm -rf /var/lib/apt/lists/*
RUN useradd --uid 10001 --no-create-home app
COPY --from=build /app/.venv /app/.venv
ENV PATH="/app/.venv/bin:$PATH" PYTHONUNBUFFERED=1
USER app
EXPOSE 8000
# Apply database migrations, then serve. Settings and secrets come from the environment (ADR-0022).
CMD ["sh", "-c", "python -m act_control_tower migrate && exec uvicorn act_control_tower.app:create_app --factory --host 0.0.0.0 --port 8000"]
