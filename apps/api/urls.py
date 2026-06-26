from django.urls import include, path
from rest_framework.routers import DefaultRouter

from . import views

app_name = 'api'

router = DefaultRouter()
router.register('snapshots', views.SnapshotViewSet, basename = 'snapshot')
router.register('locations', views.LocationViewSet, basename = 'location')
router.register('products', views.ProductViewSet, basename = 'product')
router.register('sources', views.DataSourceViewSet, basename = 'source')

urlpatterns = [
    path('', include(router.urls)),
    path('kpis/', views.dashboard_kpis, name = 'kpis'),
]
