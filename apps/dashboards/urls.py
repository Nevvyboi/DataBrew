from django.urls import path

from apps.dashboards import sharing, views

app_name = 'portal'

urlpatterns = [
    #Client portal -> all under /c/<slug>/
    path('<slug:tenant_slug>/', views.client_home, name = 'home'),
    path('<slug:tenant_slug>/dashboard/', views.client_dashboard, name = 'dashboard'),
    path('<slug:tenant_slug>/sources/', views.client_sources, name = 'sources'),
    path('<slug:tenant_slug>/locations/', views.client_locations, name = 'locations'),
    path('<slug:tenant_slug>/exports/', views.client_exports, name = 'exports'),
    path('<slug:tenant_slug>/exports/download/', views.client_export_download, name = 'export_download'),
    path('<slug:tenant_slug>/shared/', views.client_shared, name = 'shared'),
    path('<slug:tenant_slug>/settings/', views.client_settings, name = 'settings'),
    path('<slug:tenant_slug>/api/branch/<uuid:location_id>/', views.branch_drilldown_api, name = 'branch_drilldown'),

    #Dashboard HTMX tab partials
    path('<slug:tenant_slug>/dashboard/tab/overview/', views.tab_overview, name = 'tab_overview'),
    path('<slug:tenant_slug>/dashboard/tab/products/', views.tab_products, name = 'tab_products'),
    path('<slug:tenant_slug>/dashboard/tab/catalog/', views.tab_catalog, name = 'tab_catalog'),
    path('<slug:tenant_slug>/dashboard/tab/locations/', views.tab_locations, name = 'tab_locations'),
    path('<slug:tenant_slug>/dashboard/tab/trends/', views.tab_trends, name = 'tab_trends'),
    path('<slug:tenant_slug>/dashboard/tab/exports/', views.tab_exports, name = 'tab_exports'),
    path('<slug:tenant_slug>/dashboard/tab/quality/', views.tab_quality, name = 'tab_quality'),
    path('<slug:tenant_slug>/dashboard/tab/pipeline/', views.tab_pipeline, name = 'tab_pipeline'),
    path('<slug:tenant_slug>/dashboard/tab/intelligence/', views.tab_intelligence, name = 'tab_intelligence'),

    #Dashboard APIs
    path('<slug:tenant_slug>/dashboard/api/filter-options/', views.filter_options_api, name = 'filter_options_api'),
    path('<slug:tenant_slug>/dashboard/api/category-brands/', views.category_brands_api, name = 'category_brands_api'),
    path('<slug:tenant_slug>/dashboard/api/product/', views.product_detail_api, name = 'product_detail_api'),
    path('<slug:tenant_slug>/dashboard/api/location/<uuid:location_id>/', views.location_detail_api, name = 'location_detail_api'),
    path('<slug:tenant_slug>/dashboard/api/location-by-name/', views.location_detail_by_name_api, name = 'location_detail_by_name_api'),
    path('<slug:tenant_slug>/dashboard/api/volume-breakdown/', views.volume_breakdown_api, name = 'volume_breakdown_api'),

    #KPI Targets & Budget APIs
    path('<slug:tenant_slug>/dashboard/api/targets/', views.targets_api, name = 'targets_api'),
    path('<slug:tenant_slug>/dashboard/api/targets/<uuid:target_id>/', views.target_detail_api, name = 'target_detail_api'),
    path('<slug:tenant_slug>/dashboard/api/budget/', views.budget_api, name = 'budget_api'),
    path('<slug:tenant_slug>/dashboard/api/budget/<uuid:budget_id>/', views.budget_detail_api, name = 'budget_detail_api'),

    #Saved Views API
    path('<slug:tenant_slug>/dashboard/api/saved-views/', views.saved_views_api, name = 'saved_views_api'),
    path('<slug:tenant_slug>/dashboard/api/saved-views/<uuid:view_id>/', views.saved_view_detail_api, name = 'saved_view_detail_api'),

    #Heatmap & Scatter API
    path('<slug:tenant_slug>/dashboard/api/viz/', views.heatmap_scatter_api, name = 'heatmap_scatter_api'),

    #Shared source detail API
    path('<slug:tenant_slug>/shared/source/<uuid:source_id>/', views.shared_source_detail, name = 'shared_source_detail'),
    path('<slug:tenant_slug>/shared/source/<uuid:source_id>/remove/', views.remove_shared_source, name = 'remove_shared_source'),

    #Dashboard sharing
    path('<slug:tenant_slug>/share/create/', sharing.create_share, name = 'create_share'),
    path('<slug:tenant_slug>/share/invite/', sharing.send_invite, name = 'send_invite'),
    path('<slug:tenant_slug>/share/manage/', sharing.manage_shares, name = 'manage_shares'),
    path('<slug:tenant_slug>/share/<str:token>/revoke/', sharing.revoke_share, name = 'revoke_share'),
]
