#!/usr/bin/env bash
# ═══════════════════════════════════════════════════════════════
# DataBrew -> Quick Update Script
# ═══════════════════════════════════════════════════════════════
#
# Use this after the initial deploy.sh to push code updates.
# Does NOT reinstall Docker or re-obtain SSL -> just rebuilds
# the app, runs migrations, and restarts.
#
# Usage:
#   cd /opt/databrew
#   git pull
#   sudo bash scripts/update.sh
#
# ═══════════════════════════════════════════════════════════════

set -euo pipefail

APP_DIR="${APP_DIR:-/opt/databrew}"

RED='\033[0;31m'
GREEN='\033[0;32m'
BLUE='\033[0;34m'
BOLD='\033[1m'
NC='\033[0m'

log()  { echo -e "${BLUE}[$(date +%H:%M:%S)]${NC} $*"; }
ok()   { echo -e "${GREEN}  ✓${NC} $*"; }
fail() { echo -e "${RED}  ✗ $*${NC}"; exit 1; }

cd "${APP_DIR}"

if [ ! -f docker-compose.prod.yml ]; then
    fail "Not in the DataBrew directory. Run from ${APP_DIR}"
fi

# Export secrets for docker-compose variable substitution
export DB_PASSWORD
DB_PASSWORD=$(grep '^DB_PASSWORD=' "${APP_DIR}/.env.prod" | cut -d= -f2)
export REDIS_PASSWORD
REDIS_PASSWORD=$(grep '^REDIS_PASSWORD=' "${APP_DIR}/.env.prod" | cut -d= -f2)

echo ""
echo -e "${BOLD}☕ DataBrew -> Updating...${NC}"
echo ""

# 1. Rebuild
log "Rebuilding Docker image..."
docker compose -f docker-compose.prod.yml build web
ok "Image rebuilt"

# 2. Restart (zero-downtime: start new, stop old)
log "Restarting services..."
docker compose -f docker-compose.prod.yml up -d --remove-orphans
ok "Services restarted"

# 3. Wait for DB
log "Waiting for PostgreSQL..."
RETRIES=20
until docker compose -f docker-compose.prod.yml exec -T db pg_isready -U databrew_user &>/dev/null; do
    RETRIES=$((RETRIES - 1))
    if [ $RETRIES -le 0 ]; then fail "PostgreSQL not ready"; fi
    sleep 2
done
ok "PostgreSQL ready"

# 4. Migrations
log "Running migrations..."
docker compose -f docker-compose.prod.yml exec -T web python manage.py migrate --noinput 2>&1 | tail -5
ok "Migrations applied"

# 5. Static files
log "Collecting static files..."
docker compose -f docker-compose.prod.yml exec -T web python manage.py collectstatic --noinput 2>&1 | tail -1
ok "Static files collected"

# 6. Sync dimensions (in case new products/stores were added)
log "Syncing dimensions..."
docker compose -f docker-compose.prod.yml exec -T web python manage.py sync_dimensions 2>&1
ok "Dimensions synced"

# 7. Health check
log "Health check..."
sleep 3
# Check directly inside the web container (bypasses nginx/SSL)
HTTP_CODE=$(docker compose -f docker-compose.prod.yml exec -T web \
    curl -sf -o /dev/null -w "%{http_code}" http://localhost:8000/health/ 2>/dev/null || echo "000")
if [ "$HTTP_CODE" = "200" ]; then
    ok "Health check passed (HTTP 200)"
else
    echo -e "${RED}  ! Health check returned HTTP ${HTTP_CODE}${NC}"
    echo -e "  Check logs: docker compose -f docker-compose.prod.yml logs web"
fi

echo ""
echo -e "${GREEN}${BOLD}☕ Update complete!${NC}"
echo ""
docker compose -f docker-compose.prod.yml ps --format "table {{.Name}}\t{{.Status}}" 2>/dev/null || \
docker compose -f docker-compose.prod.yml ps
echo ""
