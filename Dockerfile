# Imagen única para Azure: compila el frontend (React) y lo sirve el mismo backend (FastAPI).
#   docker build -t app-facturas .
#   docker run -p 8000:8000 --env-file backend/.env app-facturas

# ── 1. Frontend ──────────────────────────────────────────────────────────────
FROM node:22-alpine AS frontend
WORKDIR /src
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

# ── 2. Backend + frontend compilado ──────────────────────────────────────────
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    APP_ENV=production \
    FRONTEND_DIR=/app/frontend \
    PORT=8000
WORKDIR /app
COPY backend/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY backend/app ./app
COPY --from=frontend /src/dist ./frontend
RUN useradd --create-home --uid 1000 appuser
USER appuser
EXPOSE 8000
# --proxy-headers: detrás del balanceador de App Service / Application Gateway (HTTPS terminado allá)
CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT} --proxy-headers --forwarded-allow-ips='*' --workers ${WEB_CONCURRENCY:-1}"]
