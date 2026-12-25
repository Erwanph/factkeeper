FROM python:3.12-slim-trixie@sha256:df5f432ededef71dda688441d1e57f631b2427541ac6cce5cf65da41745d3f76 AS base

# Only a change in this one file downloads the model again, which is 165 MB.
FROM base AS model
COPY src/factkeeper/model_files.py /
RUN python /model_files.py /model

FROM base AS build
COPY --from=ghcr.io/astral-sh/uv:0.14.0@sha256:63f073253f2826c7776cfd6072c08003422c4ada0ed87c7edc734ad2358f2c7f /uv /bin/
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_NO_DEV=1 UV_PYTHON_DOWNLOADS=never
WORKDIR /app
# Dependencies go in first, so a change in our own code does not install them again.
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-install-project
COPY src ./src
RUN uv sync --locked --no-editable

FROM base
COPY --from=model /model /model
COPY --from=build /app/.venv /app/.venv
# With more arenas every thread keeps memory that it no longer needs. See decision 11.
ENV PATH="/app/.venv/bin:$PATH" PYTHONUNBUFFERED=1 MALLOC_ARENA_MAX=2 \
    FACTKEEPER_HOST=0.0.0.0 FACTKEEPER_MODEL_DIR=/model
# The files belong to root, so the running process cannot change its own code.
USER 10001
EXPOSE 8100
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --start-interval=1s \
  CMD ["python", "-c", "import urllib.request as r; r.urlopen('http://127.0.0.1:8100/health/ready', timeout=4)"]
CMD ["python", "-m", "factkeeper.api"]
