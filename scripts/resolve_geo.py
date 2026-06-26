"""Resolve GeoIP from host and inject into TrafficDay in Docker.

Called by aggregate_traffic.sh -> runs on the HOST (not in Docker)
because the Docker container can't make outbound HTTP connections.
"""

import ipaddress
import json
import subprocess
import sys
from collections import Counter
from urllib.request import Request, urlopen


def main():
    target_date = sys.argv[1] if len(sys.argv) > 1 else None
    if not target_date:
        print("Usage: resolve_geo.py YYYY-MM-DD")
        sys.exit(1)

    # Read IPs extracted by the shell script
    ips = []
    with open("/tmp/traffic_ips.txt") as f:
        for line in f:
            ip = line.strip()
            if not ip:
                continue
            try:
                if ipaddress.ip_address(ip).is_private:
                    continue
            except ValueError:
                continue
            ips.append(ip)

    if not ips:
        print("No public IPs to resolve")
        return

    print(f"Resolving {len(ips)} public IPs...")

    # Batch resolve via ip-api.com (100 per batch)
    country_hits = Counter()
    country_coords = {}

    for i in range(0, len(ips), 100):
        batch = ips[i : i + 100]
        payload = json.dumps(
            [
                {"query": ip, "fields": "status,country,countryCode,lat,lon,query"}
                for ip in batch
            ]
        ).encode()
        try:
            req = Request(
                "http://ip-api.com/batch",
                data=payload,
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            resp = urlopen(req, timeout=15)
            results = json.loads(resp.read().decode())
            for r in results:
                if r.get("status") == "success":
                    cc = str(r.get("countryCode", "??"))[:2]
                    country_hits[cc] += 1
                    if cc not in country_coords:
                        country_coords[cc] = {
                            "country": str(r.get("country", "Unknown"))[:100],
                            "lat": float(r.get("lat", 0)),
                            "lon": float(r.get("lon", 0)),
                        }
        except Exception as e:
            print(f"GeoIP batch error: {e}", file=sys.stderr)

    geo = {}
    for cc, count in country_hits.items():
        geo[cc] = {
            "country": country_coords[cc]["country"],
            "hits": count,
            "lat": country_coords[cc]["lat"],
            "lon": country_coords[cc]["lon"],
        }

    if not geo:
        print("No geo data resolved")
        return

    print(f"Resolved {len(geo)} countries")

    # Write geo JSON and inject into Docker container
    with open("/tmp/geo_data.json", "w") as f:
        json.dump(geo, f)

    subprocess.run(
        ["docker", "cp", "/tmp/geo_data.json", "databrew-web-1:/tmp/geo_data.json"],
        check=True,
    )

    # Update TrafficDay via Django shell inside container
    update_script = f"""
import json
from apps.analytics.models import TrafficDay
from datetime import date

with open("/tmp/geo_data.json") as f:
    geo = json.load(f)

try:
    row = TrafficDay.objects.get(date=date.fromisoformat("{target_date}"))
    row.geo_data = geo
    row.save()
    print(f"Updated {{row.date}} geo_data: {{len(geo)}} countries")
except TrafficDay.DoesNotExist:
    print(f"No TrafficDay for {target_date}")
"""
    result = subprocess.run(
        [
            "docker", "compose", "--env-file", ".env.prod",
            "-f", "docker-compose.prod.yml", "exec", "-T", "web",
            "python", "manage.py", "shell",
        ],
        input=update_script,
        capture_output=True,
        text=True,
        cwd="/opt/DataBrew",
    )
    print(result.stdout.strip())
    if result.stderr:
        # Filter out the axes/docker warnings
        for line in result.stderr.strip().split("\n"):
            if "AXES" not in line and "obsolete" not in line:
                print(line, file=sys.stderr)


if __name__ == "__main__":
    main()
