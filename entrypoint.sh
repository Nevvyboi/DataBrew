#!/bin/bash
set -e

# Collect static files into the volume (picks up new/changed files)
python manage.py collectstatic --noinput 2>/dev/null
# Copy video files that collectstatic skips
cp -r /app/static/video /app/staticfiles/video 2>/dev/null || true

# Run migrations
python manage.py migrate --noinput 2>/dev/null || true

exec "$@"
