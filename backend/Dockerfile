# Backend de um jogador + frontend compilado. Contexto de build: raiz do repositório.
# Bases fixadas por digest para que a imagem seja reproduzível.

FROM node:22-bookworm-slim@sha256:bb1bfa8eeb0ecbb463fc52f1b689d147b73f53cc57ab6cf0d22eb27504e27070 AS frontend
WORKDIR /frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

FROM python:3.12-slim-bookworm@sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app/src \
    STATIC_DIR=/app/static
WORKDIR /app
COPY backend/requirements.lock ./
RUN pip install --no-cache-dir --require-hashes -r requirements.lock
COPY backend/src ./src
COPY --from=frontend /frontend/dist ./static
RUN useradd --system --uid 10001 --home-dir /app player && mkdir -p /data && chown player /data
USER player
VOLUME ["/data"]
EXPOSE 8080
ENTRYPOINT ["python", "-m", "dtn_chess"]
