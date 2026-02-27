from rest_framework import viewsets
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from django.db.models import Sum, Count, Min, Max

from apps.pipeline.models import ImportSnapshot
from apps.mapping.models import MappedLocation, MasterProduct
from apps.ingestion.models import DataSource, ImportJob
from .serializers import (
    SnapshotSerializer, LocationSerializer, ProductSerializer,
    DataSourceSerializer, ImportJobSerializer,
)
from .permissions import IsTenantMember
from .throttling import TenantRateThrottle


class SnapshotViewSet(viewsets.ReadOnlyModelViewSet):
    """GET /api/v1/snapshots/ — list snapshots for user's tenant."""
    serializer_class = SnapshotSerializer
    permission_classes = [IsAuthenticated, IsTenantMember]
    throttle_classes = [TenantRateThrottle]

    def get_queryset(self):
        tenant = getattr(self.request, 'tenant', None)
        if not tenant:
            return ImportSnapshot.objects.none()
        qs = ImportSnapshot.objects.filter(tenant = tenant)
        source = self.request.query_params.get('source')
        if source:
            qs = qs.filter(data_source_id = source)
        return qs.order_by('-period_start')


class LocationViewSet(viewsets.ReadOnlyModelViewSet):
    """GET /api/v1/locations/ — list locations for user's tenant."""
    serializer_class = LocationSerializer
    permission_classes = [IsAuthenticated, IsTenantMember]
    throttle_classes = [TenantRateThrottle]

    def get_queryset(self):
        tenant = getattr(self.request, 'tenant', None)
        if not tenant:
            return MappedLocation.objects.none()
        return MappedLocation.objects.filter(
            tenant = tenant, is_active = True
        ).order_by('name')


class ProductViewSet(viewsets.ReadOnlyModelViewSet):
    """GET /api/v1/products/ — master product catalog."""
    serializer_class = ProductSerializer
    permission_classes = [IsAuthenticated, IsTenantMember]
    throttle_classes = [TenantRateThrottle]

    def get_queryset(self):
        tenant = getattr(self.request, 'tenant', None)
        if not tenant:
            return MasterProduct.objects.none()
        # Only return products mapped to this tenant
        from apps.mapping.models import MappingRule
        mapped_product_ids = MappingRule.objects.filter(
            tenant=tenant, status='approved', master_product__isnull=False
        ).values_list('master_product_id', flat=True)
        qs = MasterProduct.objects.filter(id__in=mapped_product_ids, is_active=True)
        brand = self.request.query_params.get('brand')
        if brand:
            qs = qs.filter(brand__iexact = brand)
        return qs.order_by('name')


class DataSourceViewSet(viewsets.ReadOnlyModelViewSet):
    """GET /api/v1/sources/ — list data sources."""
    serializer_class = DataSourceSerializer
    permission_classes = [IsAuthenticated, IsTenantMember]
    throttle_classes = [TenantRateThrottle]

    def get_queryset(self):
        tenant = getattr(self.request, 'tenant', None)
        if not tenant:
            return DataSource.objects.none()
        return DataSource.objects.filter(
            tenant = tenant, is_active = True
        )


@api_view(['GET'])
@permission_classes([IsAuthenticated, IsTenantMember])
def dashboard_kpis(request):
    """
    GET /api/v1/kpis/?start=2026-01-01&end=2026-02-28
    Returns pre-computed KPIs from ImportSnapshot.
    """
    tenant = getattr(request, 'tenant', None)
    if not tenant:
        return Response({'error': 'No tenant context'}, status = 400)

    from django.utils.dateparse import parse_date
    start = parse_date(request.GET.get('start', ''))
    end = parse_date(request.GET.get('end', ''))

    qs = ImportSnapshot.objects.filter(tenant = tenant)
    if start:
        qs = qs.filter(period_start__gte = start)
    if end:
        qs = qs.filter(period_end__lte = end)

    totals = qs.aggregate(
        revenue = Sum('total_revenue'),
        revenue_excl = Sum('total_revenue_excl'),
        qty = Sum('total_quantity'),
        rows = Sum('total_rows'),
        cost = Sum('total_cost'),
        min_date = Min('period_start'),
        max_date = Max('period_end'),
    )

    return Response({
        'tenant': tenant.slug,
        'currency_symbol': getattr(tenant, 'currency_symbol', 'R'),
        'period_start': totals['min_date'],
        'period_end': totals['max_date'],
        'total_revenue': totals['revenue'] or 0,
        'total_revenue_excl_vat': totals['revenue_excl'] or 0,
        'total_qty': totals['qty'] or 0,
        'total_cost': totals['cost'] or 0,
        'transaction_count': totals['rows'] or 0,
        'snapshot_count': qs.count(),
    })
