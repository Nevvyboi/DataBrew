#Generate sample data for dashboard development and testing.
#Creates: 1 tenant, 3 data sources with different locations/months,
#         1 shared source from a second tenant, categories, products, analytics.
#
#Usage: python manage.py generate_sample_data
#       python manage.py generate_sample_data --clear

import random
from datetime import date, timedelta
from decimal import Decimal

from django.core.management.base import BaseCommand
from django.utils import timezone
from django.utils.text import slugify

from django.core.management import call_command

from apps.accounts.models import Tenant, User
from apps.ingestion.models import DataSource, ImportJob
from apps.pipeline.models import AnalyticsRecord, ImportSnapshot
from apps.mapping.models import Category, MasterProduct, MappedLocation, MappingRule
from apps.dashboards.models import DimDate, DimProduct, DimStore, FactSale, SharedSourceAccess


# ── Source definitions: name, months_back, locations ──
# (name, region, type, latitude, longitude)
SOURCES = [
    {
        'name': 'Flamebird POS Export',
        'months_back': 12,
        'sales_mode': 'incl',
        'data_is_vat_inclusive': True,
        'refresh_frequency': 'monthly',
        'locations': [
            ('Flamebird Fourways', 'Gauteng', 'restaurant', -26.0187, 28.0076),
            ('Flamebird Rosebank', 'Gauteng', 'restaurant', -26.1467, 28.0436),
            ('Flamebird Sandton', 'Gauteng', 'restaurant', -26.1076, 28.0567),
            ('Flamebird Umhlanga', 'KwaZulu-Natal', 'restaurant', -29.7282, 31.0835),
            ('Flamebird V&A Waterfront', 'Western Cape', 'restaurant', -33.9036, 18.4207),
        ],
        'products_per_day': (12, 25),
    },
    {
        'name': 'Flamebird Delivery App',
        'months_back': 8,
        'sales_mode': 'incl',
        'data_is_vat_inclusive': False,   # Revenue data is VAT-exclusive
        'refresh_frequency': 'weekly',
        'locations': [
            ('Flamebird Fourways', 'Gauteng', 'restaurant', -26.0187, 28.0076),
            ('Flamebird Sandton', 'Gauteng', 'restaurant', -26.1076, 28.0567),
            ('Flamebird Ballito', 'KwaZulu-Natal', 'restaurant', -29.5390, 31.2140),
            ('Flamebird Pretoria', 'Gauteng', 'restaurant', -25.7479, 28.2293),
        ],
        'products_per_day': (8, 18),
    },
    {
        'name': 'Flamebird Catering',
        'months_back': 6,
        'sales_mode': 'excl',            # Volume only — no revenue data
        'data_is_vat_inclusive': True,
        'refresh_frequency': 'monthly',
        'locations': [
            ('Flamebird Camps Bay', 'Western Cape', 'restaurant', -33.9506, 18.3780),
            ('Flamebird Umhlanga', 'KwaZulu-Natal', 'restaurant', -29.7282, 31.0835),
            ('Flamebird Rosebank', 'Gauteng', 'restaurant', -26.1467, 28.0436),
        ],
        'products_per_day': (6, 14),
    },
]

# Shared source — belongs to a different tenant, shared to Flamebird
SHARED_SOURCE = {
    'tenant_name': 'Vinora Wine Co',
    'tenant_slug': 'vinora-wine-co',
    'source_name': 'Wine Distribution Export',
    'months_back': 6,
    'locations': [
        ('Wine Depot Stellenbosch', 'Western Cape', 'warehouse', -33.9346, 18.8602),
        ('Wine Depot Johannesburg', 'Gauteng', 'warehouse', -26.2041, 28.0473),
    ],
    'products_per_day': (5, 10),
    'categories': ['Wine'],  # only wine products
}

# ── Product catalog ──
CATEGORIES = {
    'Beer': {
        'parent': 'Beverages',
        'products': [
            ('Castle Lager 340ml', 'Castle', 340, 'ml'),
            ('Castle Lite 340ml', 'Castle', 340, 'ml'),
            ('Windhoek Lager 330ml', 'Windhoek', 330, 'ml'),
            ('Heineken 330ml', 'Heineken', 330, 'ml'),
            ('Corona Extra 355ml', 'Corona', 355, 'ml'),
            ('Stella Artois 330ml', 'Stella Artois', 330, 'ml'),
            ('Amstel Lager 340ml', 'Amstel', 340, 'ml'),
            ('Black Label 340ml', 'Black Label', 340, 'ml'),
            ('Savanna Dry 330ml', 'Savanna', 330, 'ml'),
            ('Hunters Gold 330ml', 'Hunters', 330, 'ml'),
            ('2M Cerveja 330ml', '2M', 330, 'ml'),
            ('Laurentina Preta 330ml', 'Laurentina', 330, 'ml'),
        ],
    },
    'Spirits': {
        'parent': 'Beverages',
        'products': [
            ('Jameson Irish Whiskey 25ml', 'Jameson', 25, 'ml'),
            ('Jack Daniels 25ml', 'Jack Daniels', 25, 'ml'),
            ('Absolut Vodka 25ml', 'Absolut', 25, 'ml'),
            ('Tanqueray Gin 25ml', 'Tanqueray', 25, 'ml'),
            ('Bacardi White Rum 25ml', 'Bacardi', 25, 'ml'),
            ('Hennessy VS 25ml', 'Hennessy', 25, 'ml'),
            ('Amarula 25ml', 'Amarula', 25, 'ml'),
            ('KWV 10yr Brandy 25ml', 'KWV', 25, 'ml'),
            ('Tipo Tinto Rum 25ml', 'Tipo Tinto', 25, 'ml'),
            ('Smirnoff Vodka 25ml', 'Smirnoff', 25, 'ml'),
        ],
    },
    'Wine': {
        'parent': 'Beverages',
        'products': [
            ('Meerlust Rubicon 2019', 'Meerlust', 750, 'ml'),
            ('Kanonkop Pinotage 2020', 'Kanonkop', 750, 'ml'),
            ('Hamilton Russell Pinot Noir', 'Hamilton Russell', 750, 'ml'),
            ('Boekenhoutskloof Chocolate Block', 'Boekenhoutskloof', 750, 'ml'),
            ('Tokara Reserve Chardonnay', 'Tokara', 750, 'ml'),
            ('Thelema Mountain Red', 'Thelema', 750, 'ml'),
            ('Spier Signature Merlot', 'Spier', 750, 'ml'),
            ('Durbanville Hills Sauvignon Blanc', 'Durbanville Hills', 750, 'ml'),
            ('KWV Cathedral Cellar', 'KWV', 750, 'ml'),
        ],
    },
    'Cocktails': {
        'parent': 'Beverages',
        'products': [
            ('Flamebird Sunrise', 'Flamebird', 1, 'unit'),
            ('Peri-Peri Margarita', 'Flamebird', 1, 'unit'),
            ('Marula Mojito', 'Flamebird', 1, 'unit'),
            ('Tropical Caipirinha', 'Flamebird', 1, 'unit'),
            ('African G&T', 'Flamebird', 1, 'unit'),
            ('Coconut Espresso Martini', 'Flamebird', 1, 'unit'),
        ],
    },
    'Food - Starters': {
        'parent': 'Food',
        'products': [
            ('Peri-Peri Prawns', 'Flamebird', 1, 'unit'),
            ('Flamebird Calamari', 'Flamebird', 1, 'unit'),
            ('Chicken Espetada Bites', 'Flamebird', 1, 'unit'),
            ('Garlic Bread', 'Flamebird', 1, 'unit'),
            ('Chicken Livers Peri-Peri', 'Flamebird', 1, 'unit'),
            ('Chorizo Flame-Grilled', 'Flamebird', 1, 'unit'),
        ],
    },
    'Food - Mains': {
        'parent': 'Food',
        'products': [
            ('Half Chicken Peri-Peri', 'Flamebird', 1, 'unit'),
            ('Full Chicken Peri-Peri', 'Flamebird', 1, 'unit'),
            ('Prawn Curry Large', 'Flamebird', 1, 'unit'),
            ('Grilled Linefish', 'Flamebird', 1, 'unit'),
            ('Beef Espetada', 'Flamebird', 1, 'unit'),
            ('Flamebird Seafood Platter', 'Flamebird', 1, 'unit'),
            ('Peri-Peri Ribs Half', 'Flamebird', 1, 'unit'),
            ('Trinchado Beef', 'Flamebird', 1, 'unit'),
            ('Portuguese Steak', 'Flamebird', 1, 'unit'),
        ],
    },
    'Food - Sides': {
        'parent': 'Food',
        'products': [
            ('Chips', 'Flamebird', 1, 'unit'),
            ('Rice', 'Flamebird', 1, 'unit'),
            ('Sweet Potato Chips', 'Flamebird', 1, 'unit'),
            ('Side Salad', 'Flamebird', 1, 'unit'),
        ],
    },
    'Soft Drinks': {
        'parent': 'Beverages',
        'products': [
            ('Coca-Cola 330ml', 'Coca-Cola', 330, 'ml'),
            ('Fanta Orange 330ml', 'Fanta', 330, 'ml'),
            ('Sprite 330ml', 'Sprite', 330, 'ml'),
            ('Appletiser 330ml', 'Appletiser', 330, 'ml'),
            ('Red Bull 250ml', 'Red Bull', 250, 'ml'),
            ('Still Water 500ml', 'Generic', 500, 'ml'),
        ],
    },
    'Coffee & Tea': {
        'parent': 'Beverages',
        'products': [
            ('Espresso', 'Generic', 1, 'unit'),
            ('Cappuccino', 'Generic', 1, 'unit'),
            ('Flat White', 'Generic', 1, 'unit'),
            ('Latte', 'Generic', 1, 'unit'),
            ('Rooibos Tea', 'Generic', 1, 'unit'),
        ],
    },
}

PRICE_RANGES = {
    'Beer': (28, 65), 'Spirits': (25, 95), 'Wine': (55, 250),
    'Cocktails': (65, 120), 'Food - Starters': (55, 140),
    'Food - Mains': (95, 320), 'Food - Sides': (25, 55),
    'Soft Drinks': (18, 45), 'Coffee & Tea': (22, 48),
}


class Command(BaseCommand):
    help = 'Generate sample data: 1 tenant, 3 sources, shared source, products, analytics.'

    def add_arguments(self, parser):
        parser.add_argument('--clear', action = 'store_true', help = 'Clear existing sample data first')

    def handle(self, *args, **options):
        if options['clear']:
            self._clear()

        tenant = self._create_tenant()
        user = self._create_user(tenant)
        categories = self._create_categories()
        products = self._create_products(tenant, categories)

        self._create_mapping_rules(tenant, products)

        # Own sources with different locations and month ranges
        all_sources = []
        all_locations = {}
        for src_def in SOURCES:
            locations = self._ensure_locations(tenant, src_def['locations'])
            ds = self._create_datasource(
                tenant, src_def['name'],
                sales_mode=src_def.get('sales_mode', 'incl'),
                data_is_vat_inclusive=src_def.get('data_is_vat_inclusive', True),
                refresh_frequency=src_def.get('refresh_frequency', 'monthly'),
            )
            self._create_analytics(
                tenant, ds, locations, products,
                months_back = src_def['months_back'],
                products_per_day = src_def['products_per_day'],
            )
            all_sources.append((ds, locations, src_def))

        # Shared source from another tenant
        self._create_shared_source(tenant, products, categories)

        # ── Star Schema: FactSale generation ──
        self.stdout.write('\nGenerating star schema (FactSale) data...')
        call_command('populate_dates', verbosity=0)
        call_command('sync_dimensions', verbosity=0)
        self.stdout.write('  DimDate + DimProduct + DimStore synced.')

        for ds, locations, src_def in all_sources:
            self._create_factsales(
                tenant, ds, locations, products, src_def,
            )

        # Also create FactSale for shared source
        self._create_shared_factsales(tenant, products, categories)

        total_ar = AnalyticsRecord.objects.filter(tenant = tenant).count()
        total_fs = FactSale.objects.filter(tenant = tenant).count()
        self.stdout.write(self.style.SUCCESS(
            f'\nDone! "{tenant.name}" ({tenant.slug}):\n'
            f'  Sources: {DataSource.objects.filter(tenant = tenant).count()}\n'
            f'  Locations: {MappedLocation.objects.filter(tenant = tenant).count()}\n'
            f'  Products: {len(products)}\n'
            f'  Analytics records: {total_ar:,}\n'
            f'  FactSale records: {total_fs:,}\n'
            f'  Login: demo@flamebird.co.za / demo1234'
        ))

    # ──────────────────────────────────────────────
    def _clear(self):
        for slug in ('flamebird', 'flamebird-restaurant-group', 'vinora-wine-co'):
            try:
                t = Tenant.objects.get(slug = slug)
                FactSale.objects.filter(tenant = t).delete()
                DimStore.objects.filter(tenant = t).delete()
                AnalyticsRecord.objects.filter(tenant = t).delete()
                ImportSnapshot.objects.filter(tenant = t).delete()
                ImportJob.objects.filter(tenant = t).delete()
                MappedLocation.objects.filter(tenant = t).delete()
                MappingRule.objects.filter(tenant = t).delete()
                DataSource.objects.filter(tenant = t).delete()
                User.objects.filter(tenant = t).delete()
                SharedSourceAccess.objects.filter(tenant = t).delete()
                t.delete()
                self.stdout.write(f'Cleared {slug} data.')
            except Tenant.DoesNotExist:
                pass
        self.stdout.write('')

    def _create_tenant(self):
        tenant, created = Tenant.objects.get_or_create(
            slug = 'flamebird',
            defaults = {
                'name': 'Flamebird Grill Co',
                'tier': 'enterprise',
                'primary_color': '#e8740c',
                'secondary_color': '#1a1a28',
                'industry': 'Restaurant',
                'currency_code': 'ZAR',
                'tagline': 'Flame-Grilled Perfection Since 2009',
                'show_revenue': True,
                'show_cost': True,
            }
        )
        if created:
            self.stdout.write(f'Created tenant: {tenant.name}')
        return tenant

    def _create_user(self, tenant):
        user, created = User.objects.get_or_create(
            email = 'demo@flamebird.co.za',
            defaults = {
                'username': 'flamebird_admin',
                'first_name': 'Demo',
                'last_name': 'Admin',
                'role': 'client_admin',
                'tenant': tenant,
            }
        )
        if created:
            user.set_password('demo1234')
            user.save()
            self.stdout.write(f'Created user: {user.email} (password: demo1234)')
        return user

    def _create_categories(self):
        """Create Category tree: parent → child."""
        cat_map = {}
        parents = {}

        for cat_name, cat_info in CATEGORIES.items():
            parent_name = cat_info['parent']

            # Ensure parent exists
            if parent_name not in parents:
                parent, _ = Category.objects.get_or_create(
                    slug = slugify(parent_name),
                    defaults = {
                        'name': parent_name,
                        'path': slugify(parent_name),
                        'depth': 0,
                    }
                )
                parents[parent_name] = parent

            # Create child category
            cat, _ = Category.objects.get_or_create(
                slug = slugify(cat_name),
                defaults = {
                    'name': cat_name,
                    'parent': parents[parent_name],
                    'path': f'{slugify(parent_name)}.{slugify(cat_name)}',
                    'depth': 1,
                }
            )
            cat_map[cat_name] = cat

        self.stdout.write(f'Categories: {len(cat_map)}')
        return cat_map

    def _create_products(self, tenant, categories):
        """Create MasterProduct records with proper FK to Category and Tenant."""
        products = []
        for cat_name, cat_info in CATEGORIES.items():
            cat_obj = categories[cat_name]
            for pname, brand, size, measure in cat_info['products']:
                prod, _ = MasterProduct.objects.get_or_create(
                    tenant = tenant,
                    brand = brand,
                    name = pname,
                    unit_size = Decimal(str(size)),
                    unit_measure = measure,
                    defaults = {
                        'category': cat_obj,
                        'is_active': True,
                    }
                )
                products.append(prod)
        self.stdout.write(f'Products: {len(products)}')
        return products

    def _create_mapping_rules(self, tenant, products):
        """Create approved MappingRules linking product names to MasterProducts.
        This enables volume/kg KPI cards in the overview tab."""
        created = 0
        for prod in products:
            _, made = MappingRule.objects.get_or_create(
                tenant=tenant,
                raw_name=prod.name,
                defaults={
                    'master_product': prod,
                    'mapping_type': 'single',
                    'status': 'approved',
                },
            )
            if made:
                created += 1
        self.stdout.write(f'Mapping rules: {created} created, {len(products) - created} existing')

    def _ensure_locations(self, tenant, location_defs):
        """Get or create MappedLocation objects for this tenant."""
        locations = []
        for loc_def in location_defs:
            name, region, loc_type = loc_def[0], loc_def[1], loc_def[2]
            lat = loc_def[3] if len(loc_def) > 3 else None
            lng = loc_def[4] if len(loc_def) > 4 else None
            loc, created = MappedLocation.objects.get_or_create(
                tenant = tenant, name = name,
                defaults = {
                    'region': region,
                    'location_type': loc_type,
                    'latitude': lat,
                    'longitude': lng,
                    'is_active': True,
                }
            )
            # Update coordinates on existing locations that don't have them
            if not created and lat and (loc.latitude is None or loc.longitude is None):
                loc.latitude = lat
                loc.longitude = lng
                loc.save(update_fields = ['latitude', 'longitude'])
            locations.append(loc)
        return locations

    def _create_datasource(self, tenant, name, sales_mode='incl',
                           data_is_vat_inclusive=True, refresh_frequency='monthly'):
        ds, created = DataSource.objects.get_or_create(
            tenant = tenant, name = name,
            defaults = {
                'source_type': 'upload',
                'business_type': 'restaurant',
                'vat_rate': Decimal('15.00'),
                'data_is_vat_inclusive': data_is_vat_inclusive,
                'sales_mode': sales_mode,
                'refresh_frequency': refresh_frequency,
            }
        )
        if not created:
            # Update existing source to match desired config
            ds.sales_mode = sales_mode
            ds.data_is_vat_inclusive = data_is_vat_inclusive
            ds.refresh_frequency = refresh_frequency
            ds.save(update_fields=['sales_mode', 'data_is_vat_inclusive', 'refresh_frequency'])
        return ds

    def _create_analytics(self, tenant, ds, locations, products,
                          months_back = 12, products_per_day = (10, 25),
                          category_filter = None):
        """Generate AnalyticsRecord rows for a data source."""
        today = date.today()
        start_date = (today.replace(day = 1) - timedelta(days = 30 * months_back)).replace(day = 1)

        job = ImportJob.objects.create(
            tenant = tenant, data_source = ds,
            total_rows = 0, status = 'published',
        )

        # Filter products to allowed categories if specified
        if category_filter:
            source_products = [p for p in products if p.category.name in category_filter]
        else:
            source_products = products

        current = start_date
        records_batch = []
        batch_size = 5000
        total_rows = 0

        while current <= today:
            month_end = (current.replace(day = 28) + timedelta(days = 4)).replace(day = 1) - timedelta(days = 1)
            if month_end > today:
                month_end = today

            days_in_month = (month_end - current).days + 1

            # Seasonal multiplier
            m = current.month
            if m in (11, 12, 1):
                seasonal = random.uniform(1.2, 1.5)
            elif m in (6, 7):
                seasonal = random.uniform(0.7, 0.85)
            else:
                seasonal = random.uniform(0.9, 1.1)

            month_rows = 0
            month_revenue = Decimal('0')
            month_revenue_excl = Decimal('0')
            month_qty = Decimal('0')
            month_cost = Decimal('0')
            by_location = {}
            by_category = {}

            for day_offset in range(days_in_month):
                tx_date = current + timedelta(days = day_offset)
                day_mult = 1.4 if tx_date.weekday() >= 4 else 1.0

                for loc in locations:
                    loc_mult = random.uniform(0.6, 1.4)
                    lo, hi = products_per_day
                    day_products = random.sample(
                        source_products,
                        k = min(random.randint(lo, hi), len(source_products))
                    )

                    for prod in day_products:
                        cat_name = prod.category.name
                        price_lo, price_hi = PRICE_RANGES.get(cat_name, (30, 100))
                        unit_price = Decimal(str(round(random.uniform(price_lo, price_hi), 2)))
                        qty = max(1, int(random.randint(1, 10) * seasonal * day_mult * loc_mult))
                        qty_d = Decimal(str(qty))

                        revenue = unit_price * qty_d
                        revenue_excl = (revenue / Decimal('1.15')).quantize(Decimal('0.01'))
                        cost_price = (revenue_excl * Decimal(str(random.uniform(0.3, 0.55)))).quantize(Decimal('0.01'))
                        margin = revenue_excl - cost_price

                        records_batch.append(AnalyticsRecord(
                            tenant = tenant,
                            import_job = job,
                            transaction_date = tx_date,
                            raw_product_name = prod.name,
                            mapped_product_id = prod.id,
                            mapped_product_name = prod.name,
                            mapped_location_id = loc.id,
                            mapped_location_name = loc.name,
                            mapped_category = cat_name,
                            quantity = qty_d,
                            unit_price = unit_price,
                            revenue = revenue,
                            revenue_excl = revenue_excl,
                            cost_price = cost_price,
                            margin = margin,
                            is_mapped = True,
                        ))

                        month_revenue += revenue
                        month_revenue_excl += revenue_excl
                        month_qty += qty_d
                        month_cost += cost_price
                        month_rows += 1

                        lk = loc.name
                        if lk not in by_location:
                            by_location[lk] = {'qty': 0, 'revenue': 0}
                        by_location[lk]['qty'] += qty
                        by_location[lk]['revenue'] += float(revenue)

                        if cat_name not in by_category:
                            by_category[cat_name] = {'qty': 0, 'revenue': 0}
                        by_category[cat_name]['qty'] += qty
                        by_category[cat_name]['revenue'] += float(revenue)

                        if len(records_batch) >= batch_size:
                            AnalyticsRecord.objects.bulk_create(records_batch)
                            records_batch = []

            # Monthly snapshot
            ImportSnapshot.objects.create(
                tenant = tenant,
                import_job = job,
                data_source = ds,
                period_start = current,
                period_end = month_end,
                total_rows = month_rows,
                valid_rows = month_rows,
                mapped_rows = month_rows,
                total_quantity = month_qty,
                total_revenue = month_revenue,
                total_revenue_excl = month_revenue_excl,
                total_cost = month_cost,
                total_margin = month_revenue_excl - month_cost,
                unique_products = len(source_products),
                unique_locations = len(locations),
                quality_score = random.uniform(0.85, 0.98),
                by_location = by_location,
                by_category = by_category,
            )

            total_rows += month_rows
            current = (current.replace(day = 28) + timedelta(days = 4)).replace(day = 1)

        # Flush remaining
        if records_batch:
            AnalyticsRecord.objects.bulk_create(records_batch)

        job.total_rows = total_rows
        job.save(update_fields = ['total_rows'])

        self.stdout.write(
            f'  {ds.name}: {total_rows:,} rows '
            f'({months_back} months, {len(locations)} locations)'
        )

    def _create_shared_source(self, target_tenant, products, categories):
        """Create a second tenant with a data source shared to the target tenant."""
        cfg = SHARED_SOURCE

        # Create the sharing tenant
        share_tenant, _ = Tenant.objects.get_or_create(
            slug = cfg['tenant_slug'],
            defaults = {
                'name': cfg['tenant_name'],
                'tier': 'professional',
                'industry': 'Wine Distribution',
                'currency_code': 'ZAR',
                'show_revenue': True,
            }
        )

        # Create the data source under the sharing tenant
        ds, _ = DataSource.objects.get_or_create(
            tenant = share_tenant, name = cfg['source_name'],
            defaults = {
                'source_type': 'upload',
                'business_type': 'wholesale',
                'vat_rate': Decimal('15.00'),
                'data_is_vat_inclusive': True,
                'sales_mode': 'incl',
                'refresh_frequency': 'monthly',
            }
        )

        # Create the share access record (share this source with Flamebird)
        SharedSourceAccess.objects.get_or_create(
            tenant = target_tenant,
            data_source = ds,
            defaults = {
                'show_revenue': True,
                'show_quantity': True,
                'show_volume': True,
                'show_products': True,
                'show_locations': True,
                'show_cost': False,
            }
        )

        # Create locations under the sharing tenant
        locations = self._ensure_locations(share_tenant, cfg['locations'])

        # Generate analytics data under the sharing tenant
        self._create_analytics(
            share_tenant, ds, locations, products,
            months_back = cfg['months_back'],
            products_per_day = cfg['products_per_day'],
            category_filter = cfg['categories'],
        )

        self.stdout.write(
            f'  Shared "{cfg["source_name"]}" from "{cfg["tenant_name"]}" '
            f'to "{target_tenant.name}"'
        )

    def _create_factsales(self, tenant, ds, locations, products, src_def):
        """Generate FactSale rows for a data source using the star schema."""
        today = date.today()
        months_back = src_def['months_back']
        start_date = (today.replace(day=1) - timedelta(days=30 * months_back)).replace(day=1)
        sales_mode = src_def.get('sales_mode', 'incl')
        vat_inclusive = src_def.get('data_is_vat_inclusive', True)
        products_per_day = src_def.get('products_per_day', (10, 25))
        category_filter = src_def.get('categories', None)

        # Build dimension lookups
        dim_products = {dp.master_product_id: dp for dp in DimProduct.objects.all()}
        dim_stores = {}
        for loc in locations:
            try:
                dim_stores[loc.id] = DimStore.objects.get(mapped_location=loc)
            except DimStore.DoesNotExist:
                pass

        if not dim_stores:
            self.stdout.write(f'  {ds.name}: Skipped (no DimStore records)')
            return

        # Filter products to allowed categories
        if category_filter:
            source_products = [p for p in products if p.category and p.category.name in category_filter]
        else:
            source_products = products

        # Get or create import job
        job = ImportJob.objects.filter(tenant=tenant, data_source=ds).first()
        if not job:
            job = ImportJob.objects.create(
                tenant=tenant, data_source=ds, total_rows=0, status='published',
            )

        current = start_date
        batch = []
        batch_size = 5000
        total_rows = 0

        while current <= today:
            month_end = (current.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)
            if month_end > today:
                month_end = today

            days_in_month = (month_end - current).days + 1
            m = current.month
            if m in (11, 12, 1):
                seasonal = random.uniform(1.2, 1.5)
            elif m in (6, 7):
                seasonal = random.uniform(0.7, 0.85)
            else:
                seasonal = random.uniform(0.9, 1.1)

            for day_offset in range(days_in_month):
                tx_date = current + timedelta(days=day_offset)
                day_mult = 1.4 if tx_date.weekday() >= 4 else 1.0

                try:
                    dim_date = DimDate.objects.get(date=tx_date)
                except DimDate.DoesNotExist:
                    continue

                for loc in locations:
                    dim_store = dim_stores.get(loc.id)
                    if not dim_store:
                        continue
                    loc_mult = random.uniform(0.6, 1.4)
                    lo, hi = products_per_day
                    day_products = random.sample(
                        source_products,
                        k=min(random.randint(lo, hi), len(source_products))
                    )
                    for prod in day_products:
                        dim_product = dim_products.get(prod.id)
                        if not dim_product:
                            continue
                        cat_name = prod.category.name if prod.category else 'Other'
                        price_lo, price_hi = PRICE_RANGES.get(cat_name, (30, 100))
                        qty = max(1, int(random.randint(1, 10) * seasonal * day_mult * loc_mult))
                        qty_d = Decimal(str(qty))

                        if sales_mode == 'excl':
                            # Volume only — no monetary values
                            revenue = Decimal('0')
                            revenue_excl = Decimal('0')
                            cost = Decimal('0')
                            margin = Decimal('0')
                        else:
                            raw_price = Decimal(str(round(random.uniform(price_lo, price_hi), 2)))
                            raw_total = raw_price * qty_d
                            if vat_inclusive:
                                revenue = raw_total
                                revenue_excl = (revenue / Decimal('1.15')).quantize(Decimal('0.01'))
                            else:
                                revenue_excl = raw_total
                                revenue = (revenue_excl * Decimal('1.15')).quantize(Decimal('0.01'))
                            cost = (revenue_excl * Decimal(str(random.uniform(0.3, 0.55)))).quantize(Decimal('0.01'))
                            margin = revenue_excl - cost

                        batch.append(FactSale(
                            tenant=tenant,
                            date=dim_date,
                            product=dim_product,
                            store=dim_store,
                            data_source=ds,
                            quantity=qty_d,
                            revenue_excl=revenue_excl,
                            revenue=revenue,
                            cost=cost,
                            margin=margin,
                            import_job=job,
                        ))
                        total_rows += 1

                        if len(batch) >= batch_size:
                            FactSale.objects.bulk_create(batch, ignore_conflicts=True)
                            batch = []

            current = (current.replace(day=28) + timedelta(days=4)).replace(day=1)

        if batch:
            FactSale.objects.bulk_create(batch, ignore_conflicts=True)

        self.stdout.write(
            f'  {ds.name}: {total_rows:,} FactSale rows '
            f'({months_back} months, mode={sales_mode})'
        )

    def _create_shared_factsales(self, target_tenant, products, categories):
        """Create FactSale rows for the shared source."""
        cfg = SHARED_SOURCE
        try:
            share_tenant = Tenant.objects.get(slug=cfg['tenant_slug'])
            ds = DataSource.objects.unfiltered().get(tenant=share_tenant, name=cfg['source_name'])
        except (Tenant.DoesNotExist, DataSource.DoesNotExist):
            return

        locations = list(MappedLocation.objects.filter(tenant=share_tenant))
        src_def = {
            'months_back': cfg['months_back'],
            'sales_mode': 'incl',
            'data_is_vat_inclusive': True,
            'products_per_day': cfg['products_per_day'],
            'categories': cfg.get('categories'),
        }
        self._create_factsales(share_tenant, ds, locations, products, src_def)
