# syntax=docker/dockerfile:1
# Built from the repository root: docker build -f services/control-plane/Dockerfile .
FROM python:3.12-slim AS build
COPY --from=ghcr.io/astral-sh/uv:0.11.32 /uv /usr/local/bin/uv
WORKDIR /app
COPY pyproject.toml uv.lock ./
COPY services/ services/
RUN uv sync --frozen --no-dev --package control-plane --no-editable

FROM python:3.12-slim
RUN useradd --uid 10001 --no-create-home app
COPY --from=build /app/.venv /app/.venv
ENV PATH="/app/.venv/bin:$PATH" PYTHONUNBUFFERED=1
USER app
EXPOSE 8000
CMD ["uvicorn", "act_control_plane.app:app", "--host", "0.0.0.0", "--port", "8000"]
