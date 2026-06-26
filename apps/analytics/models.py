from django.db import models


class TrafficDay(models.Model):
    """Aggregated visitor traffic for a single day.

    Created by the aggregate_traffic management command.
    One row per day -> lightweight and query-friendly.
    """
    date = models.DateField(primary_key=True)

    # Volume
    total_hits = models.PositiveIntegerField(default=0)
    unique_ips = models.PositiveIntegerField(default=0)

    # Auth breakdown
    authenticated_hits = models.PositiveIntegerField(default=0)
    anonymous_hits = models.PositiveIntegerField(default=0)

    # HTTP method breakdown  {"GET": 1200, "POST": 340}
    method_counts = models.JSONField(default=dict, blank=True)

    # Status code breakdown  {"200": 1100, "404": 45, "500": 2}
    status_counts = models.JSONField(default=dict, blank=True)

    # Top pages (top 20)  [{"path": "/...", "hits": 150}, ...]
    top_pages = models.JSONField(default=list, blank=True)

    # Geo data by country code  {"ZA": {"country": "South Africa", "hits": 80, "lat": -28.48, "lon": 24.67}}
    geo_data = models.JSONField(default=dict, blank=True)

    # Suspicious activity  [{"ip": "x.x.x.x", "hits": 500, "reasons": [...], "sample_paths": [...]}, ...]
    suspicious_ips = models.JSONField(default=list, blank=True)
    bot_hits = models.PositiveIntegerField(default=0)

    # Response time stats (milliseconds)
    avg_response_ms = models.FloatField(null=True, blank=True)
    p95_response_ms = models.FloatField(null=True, blank=True)

    # Top user agents (top 10)  [{"ua": "Mozilla/5.0...", "hits": 200, "is_bot": false}, ...]
    top_user_agents = models.JSONField(default=list, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-date']

    def __str__(self):
        return f"Traffic {self.date}: {self.total_hits} hits, {self.unique_ips} IPs"
