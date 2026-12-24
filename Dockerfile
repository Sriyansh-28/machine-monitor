# One container: the service, the web page and the demo readings.
# Training libraries and the dataset stay in the build stages, so it fits in 512 MB.

FROM node:24-alpine AS web
WORKDIR /app/web
COPY web/package.json web/package-lock.json ./
RUN npm ci
COPY results/score.json /app/results/score.json
COPY web ./
RUN npm run build

FROM python:3.12-slim AS python
COPY --from=ghcr.io/astral-sh/uv:0.13.7 /uv /bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
WORKDIR /app
COPY pyproject.toml uv.lock ./

# The dataset is not in the repository, so cut the demo out of the original.
FROM python AS demo
RUN uv sync --locked --only-group train --no-install-project
COPY training/__init__.py training/download.py ./training/
RUN .venv/bin/python -m training.download
COPY src ./src
COPY training ./training
RUN PYTHONPATH=src .venv/bin/python -m training.demo --out /demo

FROM python AS service
RUN uv sync --locked --no-default-groups --no-install-project
COPY README.md ./
COPY src ./src
RUN uv sync --locked --no-default-groups --no-editable

FROM python:3.12-slim
RUN useradd --uid 10001 --no-create-home app
WORKDIR /app
COPY --from=service /app/.venv ./.venv
COPY --from=web /app/web/dist ./web
COPY --from=demo /demo ./demo
COPY alembic.ini ./
COPY migrations ./migrations
# Production is the default inside the image, so forgetting a secret stops the start.
ENV PATH="/app/.venv/bin:$PATH" PYTHONUNBUFFERED=1 APP_ENV=production PORT=8000 \
    WEB_FOLDER=/app/web DEMO_FOLDER=/app/demo
USER app
EXPOSE 8000
CMD ["sh", "-c", "alembic upgrade head && exec uvicorn machine_monitor.app:create_app --factory --host 0.0.0.0 --port $PORT"]
