#Populate the DimDate table for 2020-2030.
#Run once after initial migration: python manage.py populate_dates

from datetime import date, timedelta

from django.core.management.base import BaseCommand

from apps.dashboards.models import DimDate


class Command(BaseCommand):
    help = 'Populate DimDate dimension table (2020-2030)'

    def handle(self, *args, **options):
        start = date(2020, 1, 1)
        end = date(2030, 12, 31)
        current = start
        batch = []

        while current <= end:
            batch.append(DimDate(
                date = current,
                year = current.year,
                quarter = (current.month - 1) // 3 + 1,
                month = current.month,
                month_name = current.strftime('%B'),
                week = current.isocalendar()[1],
                day_of_week = current.weekday(),
                day_name = current.strftime('%A'),
                is_weekend = current.weekday() >= 5,
            ))
            current += timedelta(days = 1)

        DimDate.objects.bulk_create(batch, ignore_conflicts = True)
        self.stdout.write(self.style.SUCCESS(
            f'Created {len(batch)} date records ({start} to {end})'
        ))
