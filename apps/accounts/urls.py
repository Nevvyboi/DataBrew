from django.contrib.auth import views as auth_views
from django.urls import path, reverse_lazy

from . import onboarding as views_onboarding
from . import views

app_name = 'accounts'

urlpatterns = [
    path('login/', views.DataBrewLoginView.as_view(), name = 'login'),
    path('logout/', views.DataBrewLogoutView.as_view(), name = 'logout'),
    path('tenant/<slug:tenant_slug>/settings/', views.tenant_settings, name = 'tenant_settings'),
    #User management (superadmin + delivery)
    path('users/', views.user_list, name = 'user_list'),
    path('users/new/', views.user_create, name = 'user_create'),
    path('users/<uuid:user_id>/edit/', views.user_edit, name = 'user_edit'),
    #Profile
    path('profile/', views.profile_view, name = 'profile'),
    path('profile/update/', views.profile_update, name = 'profile_update'),
    path('profile/picture/', views.ProfilePictureUploadView.as_view(), name = 'upload_avatar'),
    #Password
    path('change-password/', views.change_password, name = 'change_password'),
    path('password-reset/', views.DataBrewPasswordResetView.as_view(
        template_name = 'accounts/password_reset.html',
        email_template_name = 'accounts/password_reset_email.html',
        subject_template_name = 'accounts/password_reset_subject.txt',
        success_url = reverse_lazy('accounts:password_reset_done'),
    ), name = 'password_reset'),
    path('password-reset/done/', auth_views.PasswordResetDoneView.as_view(
        template_name = 'accounts/password_reset_done.html',
    ), name = 'password_reset_done'),
    path('password-reset/confirm/<uidb64>/<token>/', auth_views.PasswordResetConfirmView.as_view(
        template_name = 'accounts/password_reset_confirm.html',
        success_url = reverse_lazy('accounts:password_reset_complete'),
    ), name = 'password_reset_confirm'),
    path('password-reset/complete/', auth_views.PasswordResetCompleteView.as_view(
        template_name = 'accounts/password_reset_complete.html',
    ), name = 'password_reset_complete'),
    #Onboarding wizard
    path('onboarding/', views_onboarding.onboarding_start, name = 'onboarding_start'),
    path('onboarding/new/', views_onboarding.onboarding_step1, name = 'onboarding_new'),
    path('onboarding/<uuid:session_id>/delete/', views_onboarding.delete_onboarding, name = 'onboarding_delete'),
    path('onboarding/<uuid:session_id>/step1/', views_onboarding.onboarding_step1, name = 'onboarding_step1'),
    path('onboarding/<uuid:session_id>/step2/', views_onboarding.onboarding_step2, name = 'onboarding_step2'),
    path('onboarding/<uuid:session_id>/step3/', views_onboarding.onboarding_step3, name = 'onboarding_step3'),
    path('onboarding/<uuid:session_id>/step4/', views_onboarding.onboarding_step4, name = 'onboarding_step4'),
]
