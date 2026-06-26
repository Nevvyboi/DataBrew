from django.urls import path

from apps.pipeline import views

app_name = 'pipeline'

urlpatterns = [
    path('commit/<uuid:job_id>/',
         views.commit_page, name = 'commit_page'),
    path('commit/<uuid:job_id>/execute/',
         views.commit_import, name = 'commit_import'),
    path('rollback/<uuid:job_id>/',
         views.rollback_commit, name = 'rollback_commit'),
]
