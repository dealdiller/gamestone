FROM node:26.15.1-alpine@sha256:5f34ae846dc28d3666d2929d94301a3cf79ca946c36f467525ee869dfb171e33 AS ui-deps
ENV NEXT_TELEMETRY_DISABLED=1
WORKDIR /ui
COPY frontend/package*.json ./
RUN --mount=type=cache,target=/root/.npm npm ci --ignore-scripts --no-audit --no-fund

FROM ui-deps AS ui
COPY frontend/ ./
RUN npm test && npm run build

FROM python:3.13-slim@sha256:168d3a5d10f2152f8e8d77b6843ac82c22a846cfefeef7afdf9aa630404e82a7 AS python-deps
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /app
COPY infra/backend/requirements.txt ./
RUN --mount=type=cache,target=/root/.cache/pip python -m pip install --only-binary=:all: --timeout 60 -r requirements.txt && python -m pip check

FROM python-deps AS runtime
COPY infra/backend/ ./
COPY --from=ui /ui/out /srv/frontend
USER 10001:10001
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
