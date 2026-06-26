from django.urls import path

from apps.mapping import views

app_name = 'mapping'

urlpatterns = [
    #Root: redirect to user's own tenant mapping page
    path('', views.mapping_root, name = 'root'),

    #Per-tenant mapping page (master list + sources + unmapped + locations)
    path('<slug:tenant_slug>/', views.ProductMappingView.as_view(), name = 'products'),

    #Source detail -> drill into a single data source
    path('<slug:tenant_slug>/source/<uuid:source_id>/', views.SourceDetailView.as_view(), name = 'source_detail'),

    #HTMX endpoints for inline actions
    path('<slug:tenant_slug>/approve/<uuid:suggestion_id>/', views.ApproveSuggestionView.as_view(), name = 'approve'),
    path('<slug:tenant_slug>/reject/<uuid:suggestion_id>/', views.RejectSuggestionView.as_view(), name = 'reject'),
    path('<slug:tenant_slug>/manual-map/', views.ManualMapView.as_view(), name = 'manual_map'),
    path('<slug:tenant_slug>/search-products/', views.MasterProductSearchView.as_view(), name = 'search_products'),
    path('<slug:tenant_slug>/skip-product/', views.SkipProductView.as_view(), name = 'skip_product'),
    path('<slug:tenant_slug>/unskip-product/', views.UnskipProductView.as_view(), name = 'unskip_product'),

    #HTMX fragment endpoints
    path('<slug:tenant_slug>/htmx/approve/<uuid:rule_id>/', views.ApproveMappingHTMX.as_view(), name = 'htmx_approve'),
    path('<slug:tenant_slug>/htmx/reject/<uuid:rule_id>/', views.RejectMappingHTMX.as_view(), name = 'htmx_reject'),

    #Create / edit master product / category
    path('<slug:tenant_slug>/create-product/', views.create_master_product, name = 'create_product'),
    path('<slug:tenant_slug>/product/<uuid:product_id>/', views.get_product_detail, name = 'product_detail'),
    path('<slug:tenant_slug>/product/<uuid:product_id>/update/', views.update_master_product, name = 'update_product'),
    path('<slug:tenant_slug>/create-category/', views.create_category, name = 'create_category'),

    #Combo component management
    path('<slug:tenant_slug>/product/<uuid:product_id>/components/', views.get_combo_components, name = 'combo_components'),
    path('<slug:tenant_slug>/product/<uuid:product_id>/components/add/', views.add_combo_component, name = 'add_combo_component'),
    path('<slug:tenant_slug>/product/<uuid:product_id>/components/remove/', views.remove_combo_component, name = 'remove_combo_component'),

    #Company management
    path('<slug:tenant_slug>/create-company/', views.create_company, name = 'create_company'),
    path('<slug:tenant_slug>/companies/', views.list_companies, name = 'list_companies'),
    path('<slug:tenant_slug>/company/<uuid:company_id>/', views.get_company_detail, name = 'company_detail'),
    path('<slug:tenant_slug>/company/<uuid:company_id>/update/', views.update_company, name = 'update_company'),

    #Bulk mapping
    path('<slug:tenant_slug>/bulk-map/', views.bulk_map, name = 'bulk_map'),

    #Speed Mapper -> keyboard-first triage UI
    path('<slug:tenant_slug>/speed/', views.SpeedMapperView.as_view(), name = 'speed'),
    path('<slug:tenant_slug>/speed/next/', views.speed_next, name = 'speed_next'),
    path('<slug:tenant_slug>/speed/action/', views.speed_action, name = 'speed_action'),

    #Auto-mapper trigger
    path('<slug:tenant_slug>/auto-map/', views.trigger_auto_map, name = 'trigger_auto_map'),

    #Location management
    path('<slug:tenant_slug>/create-location/', views.create_location, name = 'create_location'),
    path('<slug:tenant_slug>/map-location/', views.map_location, name = 'map_location'),
    path('<slug:tenant_slug>/search-locations/', views.SearchLocationsView.as_view(), name = 'search_locations'),
]
