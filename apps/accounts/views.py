#Account views -> login, logout, password reset, preferences API

#NOTE: There is no signup view. Accounts are created by admins
#via the Django admin panel or management commands. Clients and
#employees receive their credentials from their administrator.

import json
import logging
from io import BytesIO

from django.contrib import messages
from django.contrib.auth import update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.contrib.auth.mixins import LoginRequiredMixin
from django.contrib.auth.password_validation import validate_password
from django.contrib.auth.views import LoginView, LogoutView, PasswordResetView
from django.core.cache import cache as _cache
from django.core.exceptions import ValidationError
from django.db.models import Q
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.decorators import method_decorator
from django.views import View
from django.views.decorators.csrf import ensure_csrf_cookie
from django.views.decorators.http import require_http_methods

from apps.core.images import open_image
from apps.core.net import client_ip

logger = logging.getLogger(__name__)

try:
    from PIL import Image
except ImportError:
    Image = None

class DataBrewLoginView(LoginView):
    #Custom login view that points to our custom login template
    template_name = "accounts/login.html"
    redirect_authenticated_user = True #Skip login page if already logged in

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        from apps.accounts.models import User as U
        ctx['hide_homepage_stats'] = U.objects.filter(
            role='superadmin',
            preferences__hide_homepage_stats=True,
        ).exists()
        return ctx

    def post(self, request, *args, **kwargs):
        #Honeypot check -> bots auto-fill the hidden "website" field
        if request.POST.get('website'):
            form = self.get_form()
            return self.form_invalid(form)
        return super().post(request, *args, **kwargs)

    def form_valid(self, form):
        response = super().form_valid(form)
        from apps.accounts.audit import log_action
        log_action('user_login', request = self.request)
        return response

    def form_invalid(self, form):
        from django.contrib.auth.hashers import check_password

        from apps.accounts.audit import log_action
        email = form.data.get('username', '')
        # Constant-time: always do a password check to prevent timing-based
        # user enumeration. Log generic reason -> don't reveal whether email exists.
        check_password('dummy-password', 'argon2$argon2id$v=19$m=65536,t=3,p=4$dummy$dummy')
        log_action('user_login_failed', request = self.request,
                   details = {'reason': 'invalid_credentials', 'email': email})
        return super().form_invalid(form)

    def get_success_url(self) -> str:
        #Role-based routing after login
        #Internal staff (tenant=None):
        #   superadmin    → Delivery dashboard (sees all clients)
        #   data_engineer → Delivery dashboard (pipeline focus)
        #   delivery      → Delivery dashboard (ops focus)
        #   mapper        → Product mapping page (their primary workspace)

        #Client users (tenant!=None):
        #   client_admin  → Their tenant's client dashboard
        #   client_viewer → Their tenant's client dashboard

        #The ?next= parameter always takes priority (e.g. deep links).

        next_url = self.request.GET.get("next") or self.request.POST.get("next")
        if next_url:
            from django.utils.http import url_has_allowed_host_and_scheme
            if url_has_allowed_host_and_scheme(next_url, allowed_hosts={self.request.get_host()}):
                return next_url
        
        user = self.request.user
        return get_home_url(user)
    
def get_home_url(user) -> str:
    #Central routing logic -> used by login and HomeView
    if user.is_internal:
        if user.role == "mapper":
            return "/mapping/"
        #superadmin, data_engineer, delivery all go to the delivery dashboard
        return reverse("delivery:dashboard")

    #Client users -> their tenant's dashboard
    if user.tenant:
        return reverse("portal:dashboard", kwargs = {"tenant_slug": user.tenant.slug})

    #Fallback (shouldn't happen -> user has no tenant and isn't internal role/staff)
    return "/login/"

class HomeView(View):
    #Smart redirect at / -> sends every user to their correct landing page
    #This means that bookmarking "/" alays works regardless of role
    #The sidebar "Home" link always goes to /
    #Switching roles (e.g. staff member also a client_admin) works cleanly

    #If not authenticated, send to login page

    @method_decorator(ensure_csrf_cookie)
    def get(self, request) -> redirect:
        if not request.user.is_authenticated:
            from apps.accounts.models import User as U
            hide_stats = U.objects.filter(
                role='superadmin',
                preferences__hide_homepage_stats=True,
            ).exists()
            return render(request, "home.html", {
                'hide_homepage_stats': hide_stats,
            })
        return redirect(get_home_url(request.user))

class DataBrewLogoutView(LogoutView):
    next_page = "/login/" #Redirect to login page after logout


class DataBrewPasswordResetView(PasswordResetView):
    """Custom password reset with honeypot, rate limiting, and audit logging."""

    def post(self, request, *args, **kwargs):
        # Honeypot -> bots auto-fill the hidden "website" field
        if request.POST.get('website'):
            return redirect('accounts:password_reset_done')

        # Per-IP rate limiting: 5 reset requests per hour (app-level backup for nginx)
        ip = client_ip(request)
        rl_key = f'pw_reset_rl:{ip}'
        attempts = _cache.get(rl_key, 0)
        if attempts >= 5:
            logger.warning('Password reset rate limit hit for IP %s', ip)
            # Still redirect to done page -> don't reveal the block
            return redirect('accounts:password_reset_done')
        _cache.set(rl_key, attempts + 1, 3600)

        # Audit log
        from apps.accounts.audit import log_action
        email = request.POST.get('email', '').strip()
        log_action('password_reset_requested', request=request,
                   details={'email': email, 'ip': ip})

        return super().post(request, *args, **kwargs)


@login_required
@require_http_methods(["PATCH"])
def update_preferences(request):
    """PATCH /api/preferences/ -> save accent and other prefs to user.preferences JSON."""
    try:
        data = json.loads(request.body)
    except (json.JSONDecodeError, ValueError):
        return JsonResponse({'error': 'Invalid JSON'}, status = 400)

    prefs = request.user.preferences or {}
    ALLOWED_KEYS = {
        'accent',
        # Dashboard display
        'hide_homepage_stats',
        # Language
        'language',
    }
    # Strict validation for values that render in HTML attributes
    VALIDATED_VALUES = {
        'accent': {'orange', 'blue', 'emerald', 'violet', 'rose'},
        'language': {'en', 'fr', 'it'},
    }
    BOOLEAN_KEYS = {
        'hide_homepage_stats',
    }
    for key in ALLOWED_KEYS:
        if key in data:
            val = data[key]
            if key in VALIDATED_VALUES:
                if val not in VALIDATED_VALUES[key]:
                    return JsonResponse({'error': f'Invalid value for {key}'}, status=400)
            elif key in BOOLEAN_KEYS:
                val = bool(val)
            prefs[key] = val
    request.user.preferences = prefs
    request.user.save(update_fields = ['preferences'])
    return JsonResponse({'status': 'ok'})


@login_required
def tenant_settings(request, tenant_slug):
    #Edit branding/settings for a tenant.
    #Access: superadmin, delivery managers, or the tenant's own client_admin.
    from django.contrib import messages
    from django.shortcuts import get_object_or_404

    from apps.accounts.forms import TenantForm
    from apps.accounts.models import Tenant

    tenant = get_object_or_404(Tenant, slug = tenant_slug)

    #Permission check
    user = request.user
    if not (user.role in ('superadmin', 'delivery') or
            (user.role == 'client_admin' and user.tenant == tenant)):
        return render(request, 'components/_access_restricted.html', {
            'needed_roles': ['Super Admin', 'Delivery Manager', 'Client Admin'],
        })

    if request.method == 'POST':
        if user.is_client_user:
            from apps.accounts.forms import ClientTenantForm
            form = ClientTenantForm(request.POST, request.FILES, instance = tenant)
        else:
            form = TenantForm(request.POST, request.FILES, instance = tenant)
        if form.is_valid():
            form.save()
            messages.success(request, f'Settings updated for {tenant.name}.')
            return redirect('accounts:tenant_settings', tenant_slug = tenant.slug)
    else:
        if user.is_client_user:
            from apps.accounts.forms import ClientTenantForm
            form = ClientTenantForm(instance = tenant)
        else:
            form = TenantForm(instance = tenant)

    #Sharing context
    from apps.dashboards.models import SharedSourceAccess
    from apps.ingestion.models import DataSource
    own_sources = DataSource.objects.filter(tenant=tenant, is_active=True)
    shared_out = []
    for src in own_sources:
        shares = SharedSourceAccess.objects.filter(
            data_source = src
        ).select_related('tenant')
        if shares.exists():
            shared_out.append({'source': src, 'shares': list(shares)})
    received = DataSource.objects.unfiltered().filter(
        shared_with_tenants = tenant, is_active = True
    ).select_related('tenant')
    all_tenants = Tenant.objects.filter(is_active=True).exclude(pk=tenant.pk).order_by('name')

    return render(request, 'accounts/tenant_settings.html', {
        'tenant': tenant,
        'form': form,
        'own_sources': own_sources,
        'shared_out': shared_out,
        'received_sources': received,
        'all_tenants': all_tenants,
    })


class ProfilePictureUploadView(LoginRequiredMixin, View):
    #Upload and resize profile picture.
    #POST: upload new avatar (JPEG/PNG/WebP, resized to 200x200 WebP)
    #DELETE: remove current avatar

    MAX_SIZE_MB = 5
    OUTPUT_SIZE = (200, 200)

    def post(self, request):
        file = request.FILES.get('avatar')
        if not file:
            return JsonResponse({'error': 'No file uploaded'}, status = 400)

        allowed = ['image/jpeg', 'image/png', 'image/webp']
        if file.content_type not in allowed:
            return JsonResponse({'error': 'Only JPEG, PNG, and WebP images are allowed'}, status = 400)

        if file.size > self.MAX_SIZE_MB * 1024 * 1024:
            return JsonResponse({'error': f'File too large (max {self.MAX_SIZE_MB}MB)'}, status = 400)

        if not Image:
            return JsonResponse({'error': 'Image processing not available'}, status = 500)

        try:
            img = open_image(file)
            img = img.convert('RGB')

            #Resize (client sends pre-cropped image)
            img = img.resize(self.OUTPUT_SIZE, Image.LANCZOS)

            #Save to WebP in memory
            buffer = BytesIO()
            img.save(buffer, format = 'WEBP', quality = 85)

            #Store binary in DB
            request.user.avatar_data = buffer.getvalue()
            request.user.avatar_content_type = 'image/webp'
            request.user.save(update_fields = ['avatar_data', 'avatar_content_type'])

        except Exception as e:
            logger.warning('Avatar not read: %s', type(e).__name__)
            return JsonResponse({'error': 'That picture could not be read. Try another.'}, status = 400)

        if request.headers.get('HX-Request'):
            return render(request, 'accounts/_avatar_preview.html', {
                'user': request.user,
            })
        return redirect('accounts:profile')

    def delete(self, request):
        #Remove profile picture.
        request.user.avatar_data = None
        request.user.avatar_content_type = ''
        request.user.save(update_fields = ['avatar_data', 'avatar_content_type'])

        if request.headers.get('HX-Request'):
            return render(request, 'accounts/_avatar_preview.html', {
                'user': request.user,
            })
        return redirect('accounts:profile')


@login_required
def profile_view(request):
    #User profile page.
    return render(request, 'accounts/profile.html')


@login_required
def user_list(request):
    #User management page -> superadmin, delivery managers, and client_admins (own tenant).
    if not (request.user.role in ('superadmin', 'delivery') or
            (request.user.role == 'client_admin' and request.user.tenant)):
        from django.http import HttpResponseForbidden
        return HttpResponseForbidden('Access denied')

    from apps.accounts.models import User
    users = User.objects.select_related('tenant', 'line_manager').order_by('role', 'first_name')

    #client_admin can only see their own tenant's users
    if request.user.role == 'client_admin' and request.user.tenant:
        users = users.filter(tenant=request.user.tenant)

    #Filter by role
    role_filter = request.GET.get('role', '')
    if role_filter:
        users = users.filter(role = role_filter)

    #Search
    search = request.GET.get('q', '')
    if search:
        users = users.filter(
            Q(first_name__icontains = search) |
            Q(last_name__icontains = search) |
            Q(email__icontains = search)
        )

    ctx = {
        'users': users,
        'role_filter': role_filter,
        'search': search,
        'total_users': users.count(),
        'role_choices': User.role_choices,
    }
    return render(request, 'accounts/user_list.html', ctx)


@login_required
def user_create(request):
    #Create a new user -> superadmin, delivery managers, and client_admins (own tenant).
    if not (request.user.role in ('superadmin', 'delivery') or
            (request.user.role == 'client_admin' and request.user.tenant)):
        from django.http import HttpResponseForbidden
        return HttpResponseForbidden('Access denied')

    from apps.accounts.forms import UserCreateForm
    if request.method == 'POST':
        form = UserCreateForm(request.POST)
        if form.is_valid():
            # client_admin: enforce own tenant + client-only roles
            if request.user.role == 'client_admin':
                if form.cleaned_data.get('role') not in ('client_admin', 'client_viewer'):
                    messages.error(request, 'You can only create client roles.')
                    return redirect('accounts:user_create')
                form.instance.tenant = request.user.tenant
            user = form.save()
            from apps.accounts.audit import log_action
            log_action('user_created', request = request, target = user,
                       details = {'role': user.role, 'email': user.email})
            messages.success(request, f'User {user.email} created.')
            return redirect('accounts:user_list')
    else:
        form = UserCreateForm()

    from apps.accounts.models import Tenant, User
    return render(request, 'accounts/user_form.html', {
        'form': form,
        'mode': 'create',
        'role_choices': User.role_choices,
        'tenants': Tenant.objects.filter(is_active = True).order_by('name'),
    })


@login_required
def user_edit(request, user_id):
    #Edit an existing user -> superadmin, delivery managers, and client_admins (own tenant).
    if not (request.user.role in ('superadmin', 'delivery') or
            (request.user.role == 'client_admin' and request.user.tenant)):
        from django.http import HttpResponseForbidden
        return HttpResponseForbidden('Access denied')

    from django.shortcuts import get_object_or_404

    from apps.accounts.forms import UserEditForm
    from apps.accounts.models import Tenant, User

    target_user = get_object_or_404(User, pk = user_id)

    # Tenant isolation: client_admin can only edit users in their own tenant
    if request.user.role == 'client_admin':
        if target_user.tenant != request.user.tenant:
            from django.http import HttpResponseForbidden
            return HttpResponseForbidden('Access denied')

    if request.method == 'POST':
        #Capture before state for audit
        before = {}
        for field in ['email', 'first_name', 'last_name', 'role', 'is_active', 'job_title', 'phone_number']:
            before[field] = str(getattr(target_user, field, '') or '')
        before['tenant'] = str(target_user.tenant.name) if target_user.tenant else ''
        before['line_manager'] = str(target_user.line_manager) if target_user.line_manager else ''

        form = UserEditForm(request.POST, instance = target_user)
        if form.is_valid():
            was_active = before.get('is_active') == 'True'
            form.save()
            target_user.refresh_from_db()

            #Capture after state
            after = {}
            for field in ['email', 'first_name', 'last_name', 'role', 'is_active', 'job_title', 'phone_number']:
                after[field] = str(getattr(target_user, field, '') or '')
            after['tenant'] = str(target_user.tenant.name) if target_user.tenant else ''
            after['line_manager'] = str(target_user.line_manager) if target_user.line_manager else ''

            #Build changes dict (only fields that actually changed)
            changes = {}
            for key in before:
                if before[key] != after[key]:
                    changes[key] = {'before': before[key], 'after': after[key]}

            from apps.accounts.audit import log_action
            if not target_user.is_active and was_active:
                log_action('user_deactivated', request = request, target = target_user,
                           details = {'email': target_user.email, 'changes': changes})
            else:
                log_action('user_updated', request = request, target = target_user,
                           details = {'email': target_user.email, 'changes': changes})
            messages.success(request, f'User {target_user.email} updated.')
            return redirect('accounts:user_list')
    else:
        form = UserEditForm(instance = target_user)

    return render(request, 'accounts/user_form.html', {
        'form': form,
        'mode': 'edit',
        'target_user': target_user,
        'role_choices': User.role_choices,
        'managers': User.objects.filter(is_active = True, role__in = ['superadmin', 'delivery']).order_by('first_name'),
        'tenants': Tenant.objects.filter(is_active = True).order_by('name'),
    })


@login_required
def profile_update(request):
    #Update profile fields (name, phone, job title) and optional avatar.
    if request.method == 'POST':
        user = request.user
        user.first_name = request.POST.get('first_name', '').strip()
        user.last_name = request.POST.get('last_name', '').strip()
        user.phone_number = request.POST.get('phone', '').strip()
        user.job_title = request.POST.get('job_title', '').strip()
        update_fields = ['first_name', 'last_name', 'phone_number', 'job_title']

        #Handle avatar upload
        avatar_file = request.FILES.get('avatar')
        if avatar_file and Image:
            allowed = ['image/jpeg', 'image/png', 'image/webp']
            if avatar_file.content_type in allowed and avatar_file.size <= 5 * 1024 * 1024:
                try:
                    img = open_image(avatar_file)
                    img = img.convert('RGB')
                    img = img.resize((200, 200), Image.LANCZOS)
                    buffer = BytesIO()
                    img.save(buffer, format = 'WEBP', quality = 85)
                    user.avatar_data = buffer.getvalue()
                    user.avatar_content_type = 'image/webp'
                    update_fields.extend(['avatar_data', 'avatar_content_type'])
                except Exception:
                    import logging
                    logging.getLogger(__name__).exception("Failed to process avatar upload for user %s", user.pk)
                    messages.warning(request, 'Avatar upload failed -> please try a different image.')

        user.save(update_fields = update_fields)
        messages.success(request, 'Profile updated.')

    #Redirect back to the referring page (or profile)
    from django.utils.http import url_has_allowed_host_and_scheme
    referer = request.META.get('HTTP_REFERER', '')
    if referer and url_has_allowed_host_and_scheme(referer, allowed_hosts={request.get_host()}):
        return redirect(referer)
    return redirect('accounts:profile')


@login_required
def change_password(request):
    #Change password page.
    #Handles both voluntary changes and forced changes (must_change_password).
    forced = getattr(request.user, 'must_change_password', False)
    errors = []

    if request.method == 'POST':
        current = request.POST.get('current_password', '')
        new1 = request.POST.get('new_password', '')
        new2 = request.POST.get('confirm_password', '')

        if not request.user.check_password(current):
            errors.append('Current password is incorrect.')
        elif new1 != new2:
            errors.append('New passwords do not match.')
        elif current == new1:
            errors.append('New password must be different from current password.')
        else:
            try:
                validate_password(new1, request.user)
            except ValidationError as e:
                errors.extend(e.messages)

        if not errors:
            request.user.set_password(new1)
            request.user.must_change_password = False
            request.user.save(update_fields = ['password', 'must_change_password'])
            update_session_auth_hash(request, request.user)
            from apps.accounts.audit import log_action
            log_action('password_changed', request = request, target = request.user,
                       details = {'forced': forced})
            messages.success(request, 'Password changed successfully.')
            return redirect(get_home_url(request.user))

    #Build requirements list from Django's configured password validators
    from django.contrib.auth.password_validation import password_validators_help_texts
    validator_rules = password_validators_help_texts()

    return render(request, 'accounts/change_password.html', {
        'forced': forced,
        'errors': errors,
        'validator_rules': validator_rules,
    })