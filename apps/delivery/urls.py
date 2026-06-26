from django.urls import path

from apps.delivery import views

app_name = 'delivery'

urlpatterns = [
    #Main dashboard -> the morning check-in
    path('', views.DeliveryDashboardView.as_view(), name = 'dashboard'),
    #Clients list
    path('clients/', views.clients_list, name = 'clients'),
    #Delivery overview -> per-source mapping stats
    path('overview/', views.tracker_view, name = 'tracker'),
    #Audit log
    path('audit/', views.audit_log, name = 'audit'),
    #API -> source stats (AJAX, lazy-loaded per client)
    path('overview/sources/', views.tracker_sources_api, name = 'tracker_sources_api'),
    #Refresh analytics for a client (POST only) -> async background task
    path('<slug:tenant_slug>/refresh/', views.refresh_client_analytics, name = 'refresh_analytics'),
    #Refresh analytics for a single data source (POST only)
    path('<slug:tenant_slug>/refresh/<uuid:source_id>/', views.refresh_source_analytics, name = 'refresh_source'),
    #Poll refresh task progress
    path('refresh-status/<uuid:task_id>/', views.refresh_status, name = 'refresh_status'),
    #Sharing management API
    path('<slug:tenant_slug>/sharing/', views.sharing_data, name = 'sharing_data'),
    path('<slug:tenant_slug>/sharing/add/', views.sharing_add, name = 'sharing_add'),
    path('<slug:tenant_slug>/sharing/remove/', views.sharing_remove, name = 'sharing_remove'),
    path('<slug:tenant_slug>/sharing/source-options/<uuid:source_id>/', views.sharing_source_options, name = 'sharing_source_options'),
    #Drill into one client's delivery history
    path('<slug:tenant_slug>/', views.ClientDeliveryDetailView.as_view(), name = 'client_detail'),
]
