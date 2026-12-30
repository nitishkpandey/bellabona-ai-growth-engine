# The public lunch calculator only. Not needed on your own computer: ./dev starts everything there.
# Railway finds this file by its name. Settings and steps: backend/deploy/README.md
FROM ghcr.io/astral-sh/uv:0.13.13 AS uv

FROM python:3.12.16-slim-trixie
COPY --from=uv /uv /usr/local/bin/uv
WORKDIR /app/backend

COPY backend/pyproject.toml backend/uv.lock ./
RUN UV_PROJECT_ENVIRONMENT=.venv uv sync --frozen --no-cache --only-group public

COPY backend ./
COPY campaigns ../campaigns
CMD ["./deploy/start.sh"]
