#!/usr/bin/env bash
# ═══════════════════════════════════════════════════════════════
# DataBrew -> Full Production Deployment Script
# ═══════════════════════════════════════════════════════════════
#
# One-command setup on a fresh Ubuntu 22.04/24.04 Linux server.
# Installs Docker, configures SSL, builds the app, runs migrations,
# populates dimensions, and starts everything.
#
# Usage:
#   1. Copy the whole project to /opt/databrew on your server
#   2. Edit DOMAIN and EMAIL below (or pass as env vars)
#   3. Run: sudo bash scripts/deploy.sh
#
# What it does:
#   - Installs Docker Engine + Docker Compose plugin
#   - Generates secure secrets (.env.prod)
#   - Obtains SSL certificate via Let's Encrypt
#   - Builds and starts all containers (Django, Postgres, Redis, Nginx)
#   - Runs migrations, collects static files, populates DimDate
#   - Creates the first superadmin account
#   - Sets up daily backups via cron
#   - Sets up automatic SSL renewal
#
# Re-running is safe -> each step is idempotent.
# ═══════════════════════════════════════════════════════════════

set -euo pipefail

# ── Configuration (override via environment) ──────────────────
DOMAIN="${DOMAIN:?Set DOMAIN to your own domain, e.g. DOMAIN=analytics.example.com}"
EMAIL="${ADMIN_EMAIL:-admin@${DOMAIN}}"
APP_DIR="${APP_DIR:-/opt/databrew}"
BACKUP_DIR="${BACKUP_DIR:-/opt/databrew/backups}"

# ── Colors ────────────────────────────────────────────────────
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
BOLD='\033[1m'
NC='\033[0m'

log()  { echo -e "${BLUE}[$(date +%H:%M:%S)]${NC} $*"; }
ok()   { echo -e "${GREEN}  ✓${NC} $*"; }
warn() { echo -e "${YELLOW}  !${NC} $*"; }
fail() { echo -e "${RED}  ✗ $*${NC}"; exit 1; }

# ── Preflight ─────────────────────────────────────────────────
echo ""
echo -e "${BOLD}═══════════════════════════════════════════════════${NC}"
echo -e "${BOLD}  ☕ DataBrew -> Production Deployment${NC}"
echo -e "${BOLD}═══════════════════════════════════════════════════${NC}"
echo ""
echo -e "  Domain:    ${BOLD}${DOMAIN}${NC}"
echo -e "  Email:     ${BOLD}${EMAIL}${NC}"
echo -e "  Directory: ${BOLD}${APP_DIR}${NC}"
echo ""

if [ "$(id -u)" -ne 0 ]; then
    fail "This script must be run as root (sudo bash scripts/deploy.sh)"
fi

if [ ! -f "${APP_DIR}/manage.py" ]; then
    fail "manage.py not found in ${APP_DIR}. Copy the project there first."
fi

cd "${APP_DIR}"

# ══════════════════════════════════════════════════════════════
# STEP 1: Install system dependencies
# ══════════════════════════════════════════════════════════════
log "Step 1/9 -> System dependencies"

apt-get update -qq

# Install prerequisites
NEEDED_PKGS="ca-certificates curl gnupg lsb-release ufw cron"
for pkg in $NEEDED_PKGS; do
    if ! dpkg -s "$pkg" &>/dev/null; then
        apt-get install -y -qq "$pkg"
        ok "Installed $pkg"
    fi
done
ok "System packages ready"

# ══════════════════════════════════════════════════════════════
# STEP 2: Install Docker
# ══════════════════════════════════════════════════════════════
log "Step 2/9 -> Docker Engine"

if command -v docker &>/dev/null; then
    ok "Docker already installed ($(docker --version | cut -d' ' -f3 | tr -d ','))"
else
    # Install Docker from official repo
    install -m 0755 -d /etc/apt/keyrings
    curl -fsSL https://download.docker.com/linux/ubuntu/gpg | \
        gpg --dearmor -o /etc/apt/keyrings/docker.gpg
    chmod a+r /etc/apt/keyrings/docker.gpg

    echo \
      "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.gpg] \
      https://download.docker.com/linux/ubuntu \
      $(. /etc/os-release && echo "$VERSION_CODENAME") stable" | \
      tee /etc/apt/sources.list.d/docker.list > /dev/null

    apt-get update -qq
    apt-get install -y -qq docker-ce docker-ce-cli containerd.io docker-compose-plugin
    systemctl enable docker
    systemctl start docker
    ok "Docker installed and started"
fi

# Verify Docker Compose
if docker compose version &>/dev/null; then
    ok "Docker Compose plugin ready"
else
    fail "Docker Compose plugin not found. Install docker-compose-plugin."
fi

# ══════════════════════════════════════════════════════════════
# STEP 3: Firewall
# ══════════════════════════════════════════════════════════════
log "Step 3/9 -> Firewall (UFW)"

if ufw status | grep -q "inactive"; then
    ufw default deny incoming
    ufw default allow outgoing
    ufw allow 22/tcp comment 'SSH'
    ufw allow 80/tcp comment 'HTTP'
    ufw allow 443/tcp comment 'HTTPS'
    ufw --force enable
    ok "Firewall enabled (SSH + HTTP + HTTPS only)"
else
    # Make sure ports are open even if UFW is already active
    ufw allow 22/tcp &>/dev/null
    ufw allow 80/tcp &>/dev/null
    ufw allow 443/tcp &>/dev/null
    ok "Firewall already active, ports verified"
fi

# ══════════════════════════════════════════════════════════════
# STEP 4: Generate secrets and .env.prod
# ══════════════════════════════════════════════════════════════
log "Step 4/9 -> Secrets & environment"

generate_secret() {
    python3 -c "import secrets; print(secrets.token_urlsafe(48))" 2>/dev/null || \
    openssl rand -base64 48 | tr -d '=+/' | head -c 64
}

mkdir -p "${APP_DIR}/backups"
mkdir -p "${APP_DIR}/logs"

if [ -f "${APP_DIR}/.env.prod" ]; then
    # Check if it still has placeholder values
    if grep -q "generate-a-64-char-random-string-here" "${APP_DIR}/.env.prod"; then
        warn ".env.prod has placeholder secrets -> regenerating"
        REGEN_ENV=true
    else
        ok ".env.prod already configured"
        REGEN_ENV=false
    fi
else
    REGEN_ENV=true
fi

if [ "$REGEN_ENV" = true ]; then
    SECRET_KEY=$(generate_secret)
    DB_PASSWORD=$(generate_secret)
    REDIS_PASSWORD=$(generate_secret)

    cat > "${APP_DIR}/.env.prod" << ENVEOF
# ── DataBrew Production Environment ──
# Generated by deploy.sh on $(date -Iseconds)
# Do NOT commit this file to git.

# Django
DJANGO_SETTINGS_MODULE=config.settings.production
SECRET_KEY=${SECRET_KEY}
DEBUG=False
ALLOWED_HOSTS=${DOMAIN}

# Database (Docker internal network)
DB_ENGINE=django.db.backends.postgresql
DB_NAME=databrew
DB_USER=databrew_user
DB_PASSWORD=${DB_PASSWORD}
DB_HOST=db
DB_PORT=5432

# Redis (Docker internal network)
REDIS_PASSWORD=${REDIS_PASSWORD}
REDIS_URL=redis://:${REDIS_PASSWORD}@redis:6379/0

# Email (configure with your SMTP provider)
EMAIL_BACKEND=django.core.mail.backends.smtp.EmailBackend
EMAIL_HOST=smtp.sendgrid.net
EMAIL_PORT=587
EMAIL_USE_TLS=True
EMAIL_HOST_USER=apikey
EMAIL_HOST_PASSWORD=CHANGEME
DEFAULT_FROM_EMAIL=noreply@${DOMAIN}
CONTACT_NOTIFY_EMAILS=admin@${DOMAIN}

# Security
CSRF_TRUSTED_ORIGINS=https://${DOMAIN}
CORS_ALLOWED_ORIGINS=https://${DOMAIN}

# Sentry (optional -> leave blank to disable)
SENTRY_DSN=

# File storage
MEDIA_ROOT=/app/media
STATIC_ROOT=/app/staticfiles

# Logging
LOG_FILE=/app/logs/databrew.log
ENVEOF

    chmod 600 "${APP_DIR}/.env.prod"
    ok "Generated .env.prod with secure secrets"
    warn "IMPORTANT: Edit .env.prod to set your EMAIL_HOST_PASSWORD"
fi

# Export secrets for docker-compose.prod.yml variable substitution
export DB_PASSWORD
DB_PASSWORD=$(grep '^DB_PASSWORD=' "${APP_DIR}/.env.prod" | cut -d= -f2)
export REDIS_PASSWORD
REDIS_PASSWORD=$(grep '^REDIS_PASSWORD=' "${APP_DIR}/.env.prod" | cut -d= -f2)

# ══════════════════════════════════════════════════════════════
# STEP 5: SSL Certificate (Let's Encrypt)
# ══════════════════════════════════════════════════════════════
log "Step 5/9 -> SSL Certificate"

CERT_PATH="/etc/letsencrypt/live/${DOMAIN}/fullchain.pem"

if [ -f "$CERT_PATH" ]; then
    ok "SSL certificate already exists for ${DOMAIN}"
else
    warn "Obtaining SSL certificate for ${DOMAIN}..."
    warn "Make sure DNS A record points to this server's IP first!"

    # Need a temporary nginx to serve ACME challenge
    # Stop any existing containers first
    docker compose -f docker-compose.prod.yml down 2>/dev/null || true

    # Use standalone certbot (binds to port 80 directly)
    docker run --rm \
        -p 80:80 \
        -v "/etc/letsencrypt:/etc/letsencrypt" \
        -v "/var/lib/letsencrypt:/var/lib/letsencrypt" \
        certbot/certbot certonly \
        --standalone \
        --non-interactive \
        --agree-tos \
        --email "${EMAIL}" \
        --domain "${DOMAIN}" \
        --preferred-challenges http

    if [ -f "$CERT_PATH" ]; then
        ok "SSL certificate obtained for ${DOMAIN}"
    else
        warn "SSL certificate failed -> will use HTTP only for now"
        warn "Fix DNS and re-run, or manually run certbot"
    fi
fi

# ══════════════════════════════════════════════════════════════
# STEP 6: Build & Start Containers
# ══════════════════════════════════════════════════════════════
log "Step 6/9 -> Docker build & start"

cd "${APP_DIR}"

# Template the nginx config with the correct domain
log "  Configuring Nginx for ${DOMAIN}..."
if [ -f "${APP_DIR}/nginx/nginx.conf" ]; then
    sed -i "s/databrew\.works/${DOMAIN}/g" "${APP_DIR}/nginx/nginx.conf"
    ok "Nginx configured for ${DOMAIN}"
else
    fail "nginx/nginx.conf not found"
fi

# Build the Django image
log "  Building Django image (this may take a few minutes)..."
docker compose -f docker-compose.prod.yml build --no-cache web
ok "Docker image built"

# Start all services
log "  Starting services..."
docker compose -f docker-compose.prod.yml up -d
ok "All containers started"

# Wait for PostgreSQL to be ready
log "  Waiting for PostgreSQL..."
RETRIES=30
until docker compose -f docker-compose.prod.yml exec -T db pg_isready -U databrew_user &>/dev/null; do
    RETRIES=$((RETRIES - 1))
    if [ $RETRIES -le 0 ]; then
        fail "PostgreSQL did not start in time"
    fi
    sleep 2
done
ok "PostgreSQL is ready"

# Wait for Redis
log "  Waiting for Redis..."
RETRIES=15
until docker compose -f docker-compose.prod.yml exec -T redis redis-cli ping &>/dev/null; do
    RETRIES=$((RETRIES - 1))
    if [ $RETRIES -le 0 ]; then
        fail "Redis did not start in time"
    fi
    sleep 2
done
ok "Redis is ready"

# ══════════════════════════════════════════════════════════════
# STEP 7: Django Setup (migrations, static, dimensions)
# ══════════════════════════════════════════════════════════════
log "Step 7/9 -> Django setup"

# Helper to run manage.py inside the web container
djrun() {
    docker compose -f docker-compose.prod.yml exec -T web python manage.py "$@"
}

# Run migrations
log "  Running migrations..."
djrun migrate --noinput 2>&1 | tail -5
ok "Migrations applied"

# Collect static files
log "  Collecting static files..."
djrun collectstatic --noinput --clear 2>&1 | tail -1
ok "Static files collected"

# Populate DimDate (2020-2030)
log "  Populating date dimensions..."
djrun populate_dates 2>&1
ok "DimDate populated"

# Sync dimension tables
log "  Syncing product & store dimensions..."
djrun sync_dimensions 2>&1
ok "Dimensions synced"

# Run security checks
log "  Running security checks..."
djrun check --deploy 2>&1 | grep -E "^(System|WARNINGS|ERRORS|  \*)" | head -20 || true
ok "Security check complete"

# ══════════════════════════════════════════════════════════════
# STEP 8: Create Superadmin
# ══════════════════════════════════════════════════════════════
log "Step 8/9 -> Superadmin account"

HAS_SUPER=$(docker compose -f docker-compose.prod.yml exec -T web python manage.py shell -c "
from django.contrib.auth import get_user_model
User = get_user_model()
print(User.objects.filter(is_superuser=True).exists())
" 2>/dev/null | tr -d '[:space:]')

if [ "$HAS_SUPER" = "True" ]; then
    ok "Superadmin already exists"
else
    echo ""
    echo -e "${YELLOW}  No superadmin account found. Let's create one.${NC}"
    echo ""
    docker compose -f docker-compose.prod.yml exec web python manage.py createsuperuser
    ok "Superadmin created"
fi

# ══════════════════════════════════════════════════════════════
# STEP 9: Cron Jobs (backups + SSL renewal)
# ══════════════════════════════════════════════════════════════
log "Step 9/9 -> Scheduled tasks"

CRON_TAG="# databrew-managed"

# Daily backup at 2 AM
BACKUP_CRON="0 2 * * * cd ${APP_DIR} && docker compose -f docker-compose.prod.yml exec -T db pg_dump -U databrew_user -d databrew --no-owner --no-acl | gzip > ${BACKUP_DIR}/databrew_\$(date +\\%Y-\\%m-\\%d_\\%H\\%M).sql.gz && find ${BACKUP_DIR} -name 'databrew_*.sql.gz' -mtime +30 -delete ${CRON_TAG}"

# SSL renewal twice daily (certbot only renews when needed)
SSL_CRON="0 3,15 * * * docker run --rm -v /etc/letsencrypt:/etc/letsencrypt -v /var/lib/letsencrypt:/var/lib/letsencrypt certbot/certbot renew --quiet && cd ${APP_DIR} && docker compose -f docker-compose.prod.yml exec -T nginx nginx -s reload ${CRON_TAG}"

# Docker prune weekly (clean old images)
PRUNE_CRON="0 4 * * 0 docker system prune -af --filter 'until=168h' ${CRON_TAG}"

# Daily traffic aggregation at 02:30 (after DB backup)
TRAFFIC_CRON="30 2 * * * /opt/DataBrew/scripts/aggregate_traffic.sh ${CRON_TAG}"

# Install cron jobs (idempotent -> remove old ones first)
(crontab -l 2>/dev/null | grep -v "${CRON_TAG}"; echo "${BACKUP_CRON}"; echo "${SSL_CRON}"; echo "${PRUNE_CRON}"; echo "${TRAFFIC_CRON}") | crontab -
ok "Cron jobs installed:"
ok "  - Daily DB backup at 02:00 (30-day retention)"
ok "  - Daily traffic aggregation at 02:30"
ok "  - SSL renewal check at 03:00 & 15:00"
ok "  - Docker cleanup weekly on Sunday 04:00"

# ══════════════════════════════════════════════════════════════
# Done
# ══════════════════════════════════════════════════════════════
echo ""
echo -e "${BOLD}═══════════════════════════════════════════════════${NC}"
echo -e "${GREEN}${BOLD}  ☕ DataBrew is live!${NC}"
echo -e "${BOLD}═══════════════════════════════════════════════════${NC}"
echo ""
echo -e "  URL:       ${BOLD}https://${DOMAIN}${NC}"
echo -e "  Login:     ${BOLD}https://${DOMAIN}/accounts/login/${NC}"
echo -e "  Health:    ${BOLD}https://${DOMAIN}/health/${NC}"
echo ""
echo -e "  ${YELLOW}Containers:${NC}"
docker compose -f docker-compose.prod.yml ps --format "table {{.Name}}\t{{.Status}}\t{{.Ports}}" 2>/dev/null || \
docker compose -f docker-compose.prod.yml ps
echo ""
echo -e "  ${YELLOW}Quick Commands:${NC}"
echo -e "  Logs:       ${BOLD}cd ${APP_DIR} && docker compose -f docker-compose.prod.yml logs -f web${NC}"
echo -e "  Restart:    ${BOLD}cd ${APP_DIR} && docker compose -f docker-compose.prod.yml restart${NC}"
echo -e "  Stop:       ${BOLD}cd ${APP_DIR} && docker compose -f docker-compose.prod.yml down${NC}"
echo -e "  DB shell:   ${BOLD}cd ${APP_DIR} && docker compose -f docker-compose.prod.yml exec db psql -U databrew_user databrew${NC}"
echo -e "  Django shell: ${BOLD}cd ${APP_DIR} && docker compose -f docker-compose.prod.yml exec web python manage.py shell${NC}"
echo -e "  Update:     ${BOLD}cd ${APP_DIR} && git pull && sudo bash scripts/deploy.sh${NC}"
echo ""
echo -e "  ${RED}REMINDER:${NC} Edit ${APP_DIR}/.env.prod to set EMAIL_HOST_PASSWORD"
echo ""

