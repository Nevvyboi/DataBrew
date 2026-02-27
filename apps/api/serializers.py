from rest_framework import serializers
from apps.pipeline.models import ImportSnapshot, AnalyticsRecord
from apps.mapping.models import MappedLocation, MasterProduct
from apps.ingestion.models import DataSource, ImportJob


class DataSourceSerializer(serializers.ModelSerializer):
    class Meta:
        model = DataSource
        fields = [
            'id', 'name', 'source_type', 'business_type',
            'sales_mode', 'is_active', 'refresh_frequency',
        ]


class ImportJobSerializer(serializers.ModelSerializer):
    class Meta:
        model = ImportJob
        fields = [
            'id', 'data_source', 'status', 'file_name',
            'total_rows', 'valid_rows', 'error_rows',
            'started_at', 'completed_at',
        ]


class SnapshotSerializer(serializers.ModelSerializer):
    class Meta:
        model = ImportSnapshot
        fields = [
            'id', 'period_start', 'period_end',
            'total_rows', 'total_quantity',
            'total_revenue', 'total_revenue_excl', 'total_cost',
            'unique_products', 'unique_locations',
            'quality_score', 'by_location', 'by_category',
            'created_at',
        ]


class LocationSerializer(serializers.ModelSerializer):
    class Meta:
        model = MappedLocation
        fields = [
            'id', 'name', 'short_code', 'location_type',
            'street_address', 'suburb', 'city', 'province',
            'latitude', 'longitude', 'region', 'cluster',
            'is_active',
        ]


class ProductSerializer(serializers.ModelSerializer):
    class Meta:
        model = MasterProduct
        fields = [
            'id', 'name', 'short_name', 'brand',
            'unit_size', 'unit_measure', 'is_active',
        ]
