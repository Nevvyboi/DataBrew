# ── Stage 1: Build ──
FROM python:3.12-slim AS builder

RUN apt-get update && apt-get install -y \
    libpq-dev gcc && \
    rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir --prefix=/install -r requirements.txt

# ── Stage 2: Runtime ──
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1
ENV DJANGO_SETTINGS_MODULE=config.settings.production

RUN apt-get update && apt-get install -y \
    libpq5 libmagic1 curl && \
    rm -rf /var/lib/apt/lists/*

# Create non-root user
RUN useradd -m -s /bin/bash databrew
WORKDIR /app

# Copy installed packages from builder
COPY --from=builder /install /usr/local

# Copy project
COPY --chown=databrew:databrew . .

# Create directories the app needs (volumes mount over these in production)
RUN mkdir -p /app/staticfiles /app/media /app/logs && \
    chown -R databrew:databrew /app/staticfiles /app/media /app/logs

# Collect static files at build time (WhiteNoise pre-compression)
# Dummy env vars -> collectstatic doesn't need DB/secrets, just settings to load
RUN SECRET_KEY=build-only-not-real-xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx \
    DB_NAME=x DB_USER=x DB_PASSWORD=x \
    LOG_FILE=/dev/null \
    python manage.py collectstatic --noinput && \
    cp -r /app/static/video /app/staticfiles/video 2>/dev/null || true

# Health check endpoint
HEALTHCHECK --interval=30s --timeout=5s --retries=3 \
  CMD curl -f http://localhost:8000/health/ || exit 1

RUN chmod +x /app/entrypoint.sh

USER databrew
EXPOSE 8000

ENTRYPOINT ["/app/entrypoint.sh"]
CMD ["gunicorn", "config.wsgi:application", \
     "--bind", "0.0.0.0:8000", \
     "--workers", "3", \
     "--timeout", "120", \
     "--access-logfile", "-", \
     "--error-logfile", "-"]

