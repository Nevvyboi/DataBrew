from django.urls import path

from apps.ingestion import views

app_name = 'ingestion'

urlpatterns = [
    #Source management
    path('', views.source_list, name = 'source_list'),
    path('source/<uuid:source_id>/',
         views.source_detail, name = 'source_detail'),
    path('source/<uuid:source_id>/upload/',
         views.upload_file, name = 'upload_file'),
    #Column mapping
    path('source/<uuid:source_id>/preview-columns/',
         views.preview_columns, name = 'preview_columns'),
    path('source/<uuid:source_id>/save-column-map/',
         views.save_column_map, name = 'save_column_map'),
    path('source/<uuid:source_id>/column-map/',
         views.get_column_map, name = 'get_column_map'),
    #Import review
    path('review/<uuid:job_id>/',
         views.import_review, name = 'import_review'),
    path('review/<uuid:job_id>/<str:action>/',
         views.import_action, name = 'import_action'),
    path('review/<uuid:job_id>/errors.csv',
         views.download_errors, name = 'download_errors'),
    path('import/<uuid:job_id>/delete/',
         views.delete_import, name = 'delete_import'),
    path('history/<uuid:source_id>/',
         views.import_history, name = 'import_history'),
    #Bulk review
    path('review-queue/',
         views.review_queue, name = 'review_queue'),
    path('bulk-action/',
         views.bulk_action, name = 'bulk_action'),
]
