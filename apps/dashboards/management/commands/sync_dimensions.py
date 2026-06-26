#Sync DimProduct and DimStore from their source models.
#Run after bulk mapping imports or location changes.
#Usage: python manage.py sync_dimensions

from django.core.management.base import BaseCommand

from apps.dashboards.models import DimProduct, DimStore
from apps.mapping.models import MappedLocation, MasterProduct


class Command(BaseCommand):
    help = 'Sync dimension tables from mapping models'

    def handle(self, *args, **options):
        # Sync products
        products = MasterProduct.objects.select_related('category').all()
        p_created, p_updated = 0, 0

        for mp in products:
            cat_path = mp.category.path if mp.category else ''
            parts = cat_path.split('.')

            _, created = DimProduct.objects.update_or_create(
                master_product = mp,
                defaults = {
                    'name': mp.name,
                    'category_path': cat_path.replace('.', ' > '),
                    'category_l1': parts[0] if len(parts) > 0 else '',
                    'category_l2': parts[1] if len(parts) > 1 else '',
                    'category_l3': parts[2] if len(parts) > 2 else '',
                    'unit_size': str(mp.unit_size or ''),
                    'pack_size': mp.pack_size or 1,
                },
            )
            if created:
                p_created += 1
            else:
                p_updated += 1

        # Sync locations
        locations = MappedLocation.objects.select_related('tenant').all()
        l_created, l_updated = 0, 0

        for ml in locations:
            _, created = DimStore.objects.update_or_create(
                mapped_location = ml,
                defaults = {
                    'tenant': ml.tenant,
                    'name': ml.name,
                    'code': ml.short_code or '',
                    'region': ml.region or '',
                    'city': ml.city or '',
                    'latitude': ml.latitude,
                    'longitude': ml.longitude,
                },
            )
            if created:
                l_created += 1
            else:
                l_updated += 1

        self.stdout.write(self.style.SUCCESS(
            f'Products: {p_created} created, {p_updated} updated\n'
            f'Stores: {l_created} created, {l_updated} updated'
        ))
