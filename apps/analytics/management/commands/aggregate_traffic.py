"""Aggregate daily traffic logs, resolve GeoIP, detect spam, clean old files.

Usage:
    python manage.py aggregate_traffic                    # yesterday
    python manage.py aggregate_traffic --date 2026-03-01  # specific day
    python manage.py aggregate_traffic --skip-geo         # no GeoIP lookups
    python manage.py aggregate_traffic --keep-days 14     # retain 14 days of logs
"""

import ipaddress
import json
import re
import statistics
from collections import Counter, defaultdict
from datetime import date, timedelta
from pathlib import Path
from urllib.request import Request, urlopen

from django.conf import settings
from django.core.cache import cache
from django.core.management.base import BaseCommand

from apps.analytics.models import TrafficDay


BOT_PATTERNS = re.compile(
    r'(bot|crawl|spider|slurp|mediapartners|bingpreview|'
    r'facebookexternalhit|twitterbot|linkedinbot|'
    r'googlebot|yandexbot|baiduspider|duckduckbot|'
    r'semrush|ahrefs|mj12bot|dotbot|petalbot|'
    r'bytespider|gptbot|claudebot|ccbot|applebot|'
    r'python-requests|wget|curl|httpie|go-http-client|'
    r'java/|libwww|scrapy|httpclient|okhttp)',
    re.IGNORECASE,
)

SUSPICIOUS_HITS_THRESHOLD = 200
SUSPICIOUS_404_RATE = 0.5
ATTACK_PATHS = {
    '/wp-admin', '/wp-login', '/xmlrpc.php', '/phpmyadmin',
    '/adminer', '/.env', '/.git', '/config.json',
    '/wp-content', '/wp-includes', '/cgi-bin',
}


class Command(BaseCommand):
    help = 'Aggregate daily traffic logs, resolve GeoIP, clean old files'

    def add_arguments(self, parser):
        parser.add_argument(
            '--date', type=str, default=None,
            help='Date to aggregate (YYYY-MM-DD). Default: yesterday.',
        )
        parser.add_argument(
            '--keep-days', type=int, default=7,
            help='Delete log files older than N days. Default: 7.',
        )
        parser.add_argument(
            '--skip-geo', action='store_true',
            help='Skip GeoIP lookups.',
        )

    def handle(self, *args, **options):
        target_date = options['date']
        if target_date:
            target = date.fromisoformat(target_date)
        else:
            target = date.today() - timedelta(days=1)

        keep_days = options['keep_days']
        skip_geo = options['skip_geo']

        log_dir = Path(settings.BASE_DIR) / 'logs' / 'traffic'
        log_file = log_dir / f"{target.isoformat()}.log"

        if not log_file.exists():
            self.stdout.write(self.style.WARNING(f"No log file for {target}"))
            return

        self.stdout.write(f"Processing {log_file}...")

        # ── Stream-parse and aggregate in one pass (memory-efficient) ──
        unique_ips = set()
        auth_users = set()
        total_hits = auth_hits = anon_hits = bot_count = 0
        method_counter = Counter()
        status_counter = Counter()
        path_counter = Counter()
        ip_counter = Counter()
        ip_statuses = defaultdict(list)
        ip_paths = defaultdict(set)
        ua_counter = Counter()
        response_times = []

        with open(log_file, 'r', encoding='utf-8', errors='replace') as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                parts = line.split('|', 7)
                if len(parts) < 8:
                    continue

                ip = parts[1]
                method = parts[2]
                path = parts[3]
                status = parts[4]
                user_agent = parts[5]
                user_id = parts[6]
                response_ms = int(parts[7]) if parts[7].isdigit() else 0

                total_hits += 1
                unique_ips.add(ip)
                if user_id:
                    auth_hits += 1
                    auth_users.add(user_id)
                else:
                    anon_hits += 1
                method_counter[method] += 1
                status_counter[status] += 1
                path_counter[path] += 1
                ip_counter[ip] += 1
                ip_statuses[ip].append(status)
                ip_paths[ip].add(path)
                ua_counter[user_agent] += 1
                if response_ms > 0:
                    response_times.append(response_ms)
                if BOT_PATTERNS.search(user_agent):
                    bot_count += 1

        if total_hits == 0:
            self.stdout.write(self.style.WARNING("No valid entries"))
            return

        self.stdout.write(f"  {total_hits} entries parsed")

        top_pages = [{'path': p, 'hits': c} for p, c in path_counter.most_common(20)]

        top_user_agents = [
            {'ua': ua[:200], 'hits': c, 'is_bot': bool(BOT_PATTERNS.search(ua))}
            for ua, c in ua_counter.most_common(10)
        ]

        # ── Suspicious IPs ──
        suspicious = []
        for ip, count in ip_counter.items():
            reasons = []
            if count > SUSPICIOUS_HITS_THRESHOLD:
                reasons.append('excessive_requests')
            statuses = ip_statuses[ip]
            n404 = sum(1 for s in statuses if s == '404')
            if len(statuses) >= 10 and n404 / len(statuses) > SUSPICIOUS_404_RATE:
                reasons.append('high_404_rate')
            paths = ip_paths[ip]
            if paths & ATTACK_PATHS:
                reasons.append('attack_path_scanning')
            if reasons:
                suspicious.append({
                    'ip': ip, 'hits': count,
                    'reasons': reasons,
                    'sample_paths': sorted(list(paths))[:10],
                })
        suspicious.sort(key=lambda x: x['hits'], reverse=True)

        # ── GeoIP ──
        geo_data = {}
        if not skip_geo:
            geo_data = self._resolve_geo(list(unique_ips))

        # ── Response time stats ──
        avg_ms = p95_ms = None
        if response_times:
            avg_ms = round(statistics.mean(response_times), 1)
            sorted_rt = sorted(response_times)
            p95_ms = sorted_rt[int(len(sorted_rt) * 0.95)]

        # ── Store ──
        TrafficDay.objects.update_or_create(
            date=target,
            defaults={
                'total_hits': total_hits,
                'unique_ips': len(unique_ips),
                'authenticated_hits': auth_hits,
                'anonymous_hits': anon_hits,
                'method_counts': dict(method_counter),
                'status_counts': dict(status_counter),
                'top_pages': top_pages,
                'geo_data': geo_data,
                'suspicious_ips': suspicious[:50],
                'bot_hits': bot_count,
                'avg_response_ms': avg_ms,
                'p95_response_ms': p95_ms,
                'top_user_agents': top_user_agents,
            },
        )

        self.stdout.write(self.style.SUCCESS(
            f"  TrafficDay {target}: {total_hits} hits, "
            f"{len(unique_ips)} IPs, {bot_count} bots, "
            f"{len(suspicious)} suspicious"
        ))

        # ── Clean old logs ──
        cutoff = date.today() - timedelta(days=keep_days)
        cleaned = 0
        if log_dir.exists():
            for f in log_dir.glob('*.log'):
                try:
                    if date.fromisoformat(f.stem) < cutoff:
                        f.unlink()
                        cleaned += 1
                except (ValueError, OSError):
                    continue
        if cleaned:
            self.stdout.write(f"  Cleaned {cleaned} old log file(s)")

    @staticmethod
    def _is_private(ip_str):
        """Check if an IP is private/reserved (skip GeoIP lookup)."""
        try:
            return ipaddress.ip_address(ip_str).is_private
        except ValueError:
            return True

    def _resolve_geo(self, ips):
        """Batch resolve IPs via ip-api.com (free, no key, 100/batch).
        Results cached in Redis for 30 days.
        """
        geo_by_country = {}
        uncached = []
        ip_to_geo = {}

        for ip in ips:
            if self._is_private(ip):
                continue
            cached = cache.get(f'geo:{ip}')
            if cached is not None:
                ip_to_geo[ip] = cached
            else:
                uncached.append(ip)

        self.stdout.write(
            f"  GeoIP: {len(ips)} total, "
            f"{len(ips) - len(uncached)} cached, "
            f"{len(uncached)} to resolve"
        )

        BATCH_SIZE = 100
        for i in range(0, len(uncached), BATCH_SIZE):
            batch = uncached[i:i + BATCH_SIZE]
            payload = json.dumps([
                {'query': ip, 'fields': 'status,country,countryCode,lat,lon,isp,query'}
                for ip in batch
            ]).encode('utf-8')

            try:
                req = Request(
                    'http://ip-api.com/batch',
                    data=payload,
                    headers={'Content-Type': 'application/json'},
                    method='POST',
                )
                with urlopen(req, timeout=10) as resp:
                    results = json.loads(resp.read().decode('utf-8'))

                for result in results:
                    ip_addr = result.get('query', '')
                    if result.get('status') == 'success':
                        geo = {
                            'country': str(result.get('country', 'Unknown'))[:100],
                            'country_code': str(result.get('countryCode', '??'))[:2],
                            'lat': float(result.get('lat', 0)),
                            'lon': float(result.get('lon', 0)),
                            'isp': str(result.get('isp', ''))[:200],
                        }
                        ip_to_geo[ip_addr] = geo
                        cache.set(f'geo:{ip_addr}', geo, 30 * 86400)
                    else:
                        empty = {'country': 'Unknown', 'country_code': '??', 'lat': 0, 'lon': 0, 'isp': ''}
                        ip_to_geo[ip_addr] = empty
                        cache.set(f'geo:{ip_addr}', empty, 86400)

            except Exception as e:
                self.stdout.write(self.style.WARNING(f"  GeoIP batch failed: {e}"))

        # Aggregate by country
        country_hits = Counter()
        country_coords = {}
        for ip, geo in ip_to_geo.items():
            cc = geo.get('country_code', '??')
            country_hits[cc] += 1
            if cc not in country_coords:
                country_coords[cc] = {
                    'country': geo.get('country', 'Unknown'),
                    'lat': geo.get('lat', 0),
                    'lon': geo.get('lon', 0),
                }

        for cc, count in country_hits.items():
            geo_by_country[cc] = {
                'country': country_coords[cc]['country'],
                'hits': count,
                'lat': country_coords[cc]['lat'],
                'lon': country_coords[cc]['lon'],
            }

        return geo_by_country
