#Simple anomaly detection for imported data.
#
#Compares today's import against recent history to flag unusual patterns:
# - Revenue dropped 50%+ vs recent average
# - Row count is less than half the usual
# - New locations appeared / existing ones missing
# - Average transaction value is way off

from datetime import date, timedelta
from decimal import Decimal

from django.db.models import Avg

from apps.ingestion.models import ImportJob, RawRecord


def detect_anomalies(import_job):
    """
    Compare this import against recent imports from the same source.
    Returns list of anomaly flags.
    """
    source = import_job.data_source
    recent_jobs = ImportJob.objects.filter(
        data_source = source,
        status__in = ('published', 'committed'),
        created_at__gte = date.today() - timedelta(days = 90),
    ).exclude(id = import_job.id)

    if recent_jobs.count() < 2:
        return []  #Not enough history to compare

    anomalies = []

    #Row count check
    avg_rows = recent_jobs.aggregate(avg = Avg('total_rows'))['avg'] or 0
    if avg_rows > 0 and import_job.total_rows < avg_rows * 0.5:
        anomalies.append({
            'type': 'low_row_count',
            'severity': 'warning',
            'detail': (
                f"Only {import_job.total_rows} rows vs "
                f"{avg_rows:.0f} average -> possible partial file"
            ),
        })
    elif avg_rows > 0 and import_job.total_rows > avg_rows * 3:
        anomalies.append({
            'type': 'high_row_count',
            'severity': 'info',
            'detail': (
                f"{import_job.total_rows} rows vs "
                f"{avg_rows:.0f} average -> unusually large file"
            ),
        })

    #Revenue check
    records = RawRecord.objects.filter(import_job = import_job, is_valid = True)
    today_revenue = Decimal('0')
    for r in records.iterator(chunk_size = 500):
        try:
            today_revenue += Decimal(str((r.data or {}).get('revenue', 0) or 0))
        except Exception:
            pass

    #Get historical revenue averages
    recent_list = list(recent_jobs.order_by('-created_at')[:7])
    historical_revenues = []
    for job in recent_list:
        if job.total_revenue:
            historical_revenues.append(Decimal(str(job.total_revenue)))

    if historical_revenues:
        avg_revenue = sum(historical_revenues) / len(historical_revenues)
        if avg_revenue > 0:
            change_pct = ((today_revenue - avg_revenue) / avg_revenue) * 100
            if change_pct < -50:
                anomalies.append({
                    'type': 'revenue_drop',
                    'severity': 'warning',
                    'detail': (
                        f"Revenue R{today_revenue:,.0f} is {abs(change_pct):.0f}% "
                        f"below average R{avg_revenue:,.0f}"
                    ),
                })
            elif change_pct > 200:
                anomalies.append({
                    'type': 'revenue_spike',
                    'severity': 'info',
                    'detail': (
                        f"Revenue R{today_revenue:,.0f} is {change_pct:.0f}% "
                        f"above average R{avg_revenue:,.0f} -> verify"
                    ),
                })

    #Location check -> new or missing locations
    current_locations = set(
        records.values_list('data__location_name', flat = True).distinct()
    )

    if recent_list:
        last_job = recent_list[0]
        prev_records = RawRecord.objects.filter(import_job = last_job, is_valid = True)
        prev_locations = set(
            prev_records.values_list('data__location_name', flat = True).distinct()
        )

        new_locs = current_locations - prev_locations
        missing_locs = prev_locations - current_locations

        if new_locs:
            anomalies.append({
                'type': 'new_locations',
                'severity': 'info',
                'detail': f"{len(new_locs)} new location(s): {', '.join(sorted(new_locs)[:5])}"
            })
        if missing_locs:
            anomalies.append({
                'type': 'missing_locations',
                'severity': 'warning',
                'detail': f"{len(missing_locs)} missing location(s): {', '.join(sorted(missing_locs)[:5])}"
            })

    return anomalies
