from django.urls import path

from apps.operations import views

app_name = 'operations'

urlpatterns = [
    path('database/', views.database_schema, name='database_schema'),
    path('settings/', views.system_settings, name='system_settings'),
    path('health/', views.system_health, name='system_health'),
    path('models/', views.ml_models, name='ml_models'),
    path('contact-email/', views.contact_email_save, name='contact_email_save'),
    path('contact-email/verify/', views.contact_email_verify, name='contact_email_verify'),
    path('compose-email/preview/', views.compose_email_preview, name='compose_email_preview'),
    path('compose-email/send/', views.compose_email_send, name='compose_email_send'),
]
