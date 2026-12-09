# syntax=docker/dockerfile:1
# Built from the repository root: docker build -f services/ui/Dockerfile .
FROM python:3.12-slim AS build
COPY --from=ghcr.io/astral-sh/uv:0.11.32 /uv /usr/local/bin/uv
WORKDIR /app
COPY pyproject.toml uv.lock ./
COPY services/ services/
RUN uv sync --frozen --no-dev --package ui --no-editable

FROM python:3.12-slim
RUN useradd --uid 10001 --no-create-home app
COPY --from=build /app/.venv /app/.venv
ENV PATH="/app/.venv/bin:$PATH" PYTHONUNBUFFERED=1
USER app
EXPOSE 8001
CMD ["uvicorn", "act_ui.app:app", "--host", "0.0.0.0", "--port", "8001"]
