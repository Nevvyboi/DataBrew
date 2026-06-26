from django.urls import path

from apps.analytics import views

app_name = 'analytics'

urlpatterns = [
    path('', views.OverviewView.as_view(), name = 'overview'),
    path('traffic/', views.TrafficDashboardView.as_view(), name='traffic'),
]
