#!/bin/bash
# Traffic aggregation wrapper: runs aggregation inside Docker (skip-geo),
# then resolves GeoIP from host (Docker container lacks outbound HTTP/HTTPS).
set -e
cd /opt/DataBrew

TARGET_DATE=${1:-$(date -d "yesterday" +%Y-%m-%d)}

# Step 1: Aggregate inside Docker (skip GeoIP - container can't reach external APIs)
docker compose --env-file .env.prod -f docker-compose.prod.yml exec -T web \
  python manage.py aggregate_traffic --date "$TARGET_DATE" --skip-geo

# Step 2: Extract unique IPs from log and resolve GeoIP from host
docker compose --env-file .env.prod -f docker-compose.prod.yml exec -T web \
  cat "logs/traffic/${TARGET_DATE}.log" 2>/dev/null | cut -d"|" -f2 | sort -u > /tmp/traffic_ips.txt

IP_COUNT=$(wc -l < /tmp/traffic_ips.txt)
if [ "$IP_COUNT" -eq 0 ]; then
  echo "No IPs to resolve"
  exit 0
fi

echo "Resolving $IP_COUNT IPs via ip-api.com..."

# Step 3: Resolve GeoIP from host (has internet access)
python3 /opt/DataBrew/scripts/resolve_geo.py "$TARGET_DATE"

rm -f /tmp/traffic_ips.txt /tmp/geo_data.json
