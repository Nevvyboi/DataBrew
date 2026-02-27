from django.urls import path
from apps.mapping import views

app_name = 'mapping'

urlpatterns = [
    #Product mapping — data-source-grouped coverage + unmapped queue
    path('', views.ProductMappingView.as_view(), name = 'products'),

    #Source detail — drill into a single data source
    path('source/<uuid:source_id>/', views.SourceDetailView.as_view(), name = 'source_detail'),

    #HTMX endpoints for inline actions
    path('approve/<uuid:suggestion_id>/', views.ApproveSuggestionView.as_view(), name = 'approve'),
    path('reject/<uuid:suggestion_id>/', views.RejectSuggestionView.as_view(), name = 'reject'),
    path('manual-map/', views.ManualMapView.as_view(), name = 'manual_map'),
    path('search-products/', views.MasterProductSearchView.as_view(), name = 'search_products'),
    path('skip-product/', views.SkipProductView.as_view(), name = 'skip_product'),
    path('unskip-product/', views.UnskipProductView.as_view(), name = 'unskip_product'),

    #HTMX fragment endpoints
    path('htmx/approve/<uuid:rule_id>/', views.ApproveMappingHTMX.as_view(), name = 'htmx_approve'),
    path('htmx/reject/<uuid:rule_id>/', views.RejectMappingHTMX.as_view(), name = 'htmx_reject'),

    #Create / edit master product / category
    path('create-product/', views.create_master_product, name = 'create_product'),
    path('product/<uuid:product_id>/', views.get_product_detail, name = 'product_detail'),
    path('product/<uuid:product_id>/update/', views.update_master_product, name = 'update_product'),
    path('create-category/', views.create_category, name = 'create_category'),

    #Combo component management
    path('product/<uuid:product_id>/components/', views.get_combo_components, name = 'combo_components'),
    path('product/<uuid:product_id>/components/add/', views.add_combo_component, name = 'add_combo_component'),
    path('product/<uuid:product_id>/components/remove/', views.remove_combo_component, name = 'remove_combo_component'),

    #Company management
    path('create-company/', views.create_company, name = 'create_company'),
    path('companies/', views.list_companies, name = 'list_companies'),
    path('company/<uuid:company_id>/', views.get_company_detail, name = 'company_detail'),
    path('company/<uuid:company_id>/update/', views.update_company, name = 'update_company'),

    #Bulk mapping
    path('bulk-map/', views.bulk_map, name = 'bulk_map'),

    #Speed Mapper — keyboard-first triage UI
    path('speed/', views.SpeedMapperView.as_view(), name = 'speed'),
    path('speed/next/', views.speed_next, name = 'speed_next'),
    path('speed/action/', views.speed_action, name = 'speed_action'),

    #Location management
    path('create-location/', views.create_location, name = 'create_location'),
    path('map-location/', views.map_location, name = 'map_location'),
    path('search-locations/', views.SearchLocationsView.as_view(), name = 'search_locations'),
]
