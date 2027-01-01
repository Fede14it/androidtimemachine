FROM restic/restic:0.20.0 AS restic

FROM python:3.13-slim AS build
RUN pip install --no-cache-dir uv==0.9.18
WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
COPY atm atm
COPY alembic alembic
COPY alembic.ini ./
RUN uv sync --frozen --no-dev --no-editable

FROM python:3.13-slim
COPY --from=restic /usr/bin/restic /usr/local/bin/restic
COPY --from=build /app /app
WORKDIR /app
ENV PATH=/app/.venv/bin:$PATH PYTHONUNBUFFERED=1 HOME=/tmp
USER 10001:10001
# Last, so that a new number does not rebuild anything.
ARG ATM_SERVER_VERSION=
ENV ATM_SERVER_VERSION=$ATM_SERVER_VERSION
EXPOSE 8000
# A single process: chunk uploads are serialized with in-process locks (atm/api/companion.py).
CMD ["uvicorn", "atm.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000", "--forwarded-allow-ips", "*"]
