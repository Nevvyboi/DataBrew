import json
import os
import platform
import shutil
import time
from collections import OrderedDict
from pathlib import Path

import django
from django.apps import apps as django_apps
from django.conf import settings as django_settings
from django.contrib.auth.decorators import login_required
from django.db import connection
from django.db import models as django_models
from django.http import HttpResponseForbidden, JsonResponse
from django.shortcuts import render

# ── App color palette ──────────────────────────────────────────────
APP_COLORS = {
    'accounts':      {'bg': 'rgba(59,130,246,.08)',  'border': 'rgba(59,130,246,.30)',  'text': '#3b82f6',  'glow': '59,130,246'},
    'ingestion':     {'bg': 'rgba(249,115,22,.08)',  'border': 'rgba(249,115,22,.30)',  'text': '#f97316',  'glow': '249,115,22'},
    'mapping':       {'bg': 'rgba(168,85,247,.08)',  'border': 'rgba(168,85,247,.30)',  'text': '#a855f7',  'glow': '168,85,247'},
    'dashboards':    {'bg': 'rgba(16,185,129,.08)',  'border': 'rgba(16,185,129,.30)',  'text': '#10b981',  'glow': '16,185,129'},
    'delivery':      {'bg': 'rgba(244,63,94,.08)',   'border': 'rgba(244,63,94,.30)',   'text': '#f43f5e',  'glow': '244,63,94'},
    'notifications': {'bg': 'rgba(245,158,11,.08)',  'border': 'rgba(245,158,11,.30)',  'text': '#f59e0b',  'glow': '245,158,11'},
    'pipeline':      {'bg': 'rgba(6,182,212,.08)',   'border': 'rgba(6,182,212,.30)',   'text': '#06b6d4',  'glow': '6,182,212'},
}
DEFAULT_COLOR = {'bg': 'rgba(136,136,168,.08)', 'border': 'rgba(136,136,168,.30)', 'text': '#8888a8', 'glow': '136,136,168'}

# ── Field type display labels ──────────────────────────────────────
FIELD_TYPE_MAP = {
    'AutoField': 'int auto', 'BigAutoField': 'bigint auto', 'SmallAutoField': 'smallint auto',
    'UUIDField': 'uuid', 'CharField': 'varchar', 'TextField': 'text',
    'IntegerField': 'int', 'SmallIntegerField': 'smallint', 'BigIntegerField': 'bigint',
    'FloatField': 'float', 'DecimalField': 'decimal', 'BooleanField': 'bool',
    'DateField': 'date', 'DateTimeField': 'datetime', 'TimeField': 'time',
    'JSONField': 'json', 'SlugField': 'slug', 'EmailField': 'email',
    'URLField': 'url', 'FileField': 'file', 'ImageField': 'image',
    'BinaryField': 'binary', 'GenericIPAddressField': 'ip',
    'ForeignKey': 'fk', 'OneToOneField': '1:1', 'ManyToManyField': 'm2m',
}

LOCAL_APP_LABELS = {
    'accounts', 'ingestion', 'mapping', 'dashboards',
    'delivery', 'notifications', 'pipeline',
}


def _field_type_label(field):
    cls = field.__class__.__name__
    label = FIELD_TYPE_MAP.get(cls, cls.replace('Field', '').lower())
    if hasattr(field, 'max_length') and field.max_length and cls in ('CharField', 'SlugField'):
        label += f'({field.max_length})'
    if cls == 'DecimalField':
        label += f'({field.max_digits},{field.decimal_places})'
    return label


def _introspect_model(model):
    meta = model._meta
    fields = []
    relationships = []

    for field in meta.get_fields():
        if field.is_relation and not field.concrete and not field.many_to_many:
            continue
        if hasattr(field, 'field') and not field.concrete:
            continue

        info = {
            'name': field.name,
            'type_label': _field_type_label(field),
            'is_pk': getattr(field, 'primary_key', False),
            'is_fk': isinstance(field, django_models.ForeignKey),
            'is_o2o': isinstance(field, django_models.OneToOneField),
            'is_m2m': isinstance(field, django_models.ManyToManyField),
            'is_nullable': getattr(field, 'null', False),
            'is_unique': getattr(field, 'unique', False),
            'is_indexed': getattr(field, 'db_index', False),
            'target': '',
        }

        if field.is_relation and hasattr(field, 'related_model') and field.related_model:
            tmeta = field.related_model._meta
            target_id = f'{tmeta.app_label}.{tmeta.model_name}'
            info['target'] = target_id
            rel_type = 'fk'
            if isinstance(field, django_models.OneToOneField):
                rel_type = 'o2o'
            elif isinstance(field, django_models.ManyToManyField):
                rel_type = 'm2m'
            relationships.append({
                'field': field.name,
                'type': rel_type,
                'target': target_id,
            })

        fields.append(info)

    try:
        row_count = model.objects.count()
    except Exception:
        row_count = -1

    return {
        'app_label': meta.app_label,
        'model_name': meta.model_name,
        'verbose_name': meta.verbose_name.title(),
        'db_table': meta.db_table,
        'table_id': f'{meta.app_label}.{meta.model_name}',
        'fields': fields,
        'relationships': relationships,
        'row_count': row_count,
        'field_count': len([f for f in fields if not f.get('is_m2m')]),
    }


@login_required
def database_schema(request):
    if not request.user.is_internal:
        return HttpResponseForbidden('Access denied')

    all_models = django_apps.get_models()
    app_groups = OrderedDict()
    total_rows = 0
    total_tables = 0
    total_rels = 0
    max_rows = 0

    for model in sorted(all_models, key=lambda m: (m._meta.app_label, m._meta.model_name)):
        if model._meta.app_label not in LOCAL_APP_LABELS:
            continue

        info = _introspect_model(model)
        app = info['app_label']

        if app not in app_groups:
            app_groups[app] = {
                'label': app,
                'display_name': app.replace('_', ' ').title(),
                'color': APP_COLORS.get(app, DEFAULT_COLOR),
                'models': [],
                'total_rows': 0,
            }

        app_groups[app]['models'].append(info)
        rc = max(info['row_count'], 0)
        app_groups[app]['total_rows'] += rc
        total_rows += rc
        total_tables += 1
        total_rels += len(info['relationships'])
        if rc > max_rows:
            max_rows = rc

    # Collect all relationships for JS
    all_rels = []
    for group in app_groups.values():
        for m in group['models']:
            for r in m['relationships']:
                all_rels.append({
                    'source': m['table_id'],
                    'field': r['field'],
                    'type': r['type'],
                    'target': r['target'],
                })

    return render(request, 'system/database.html', {
        'app_groups': app_groups,
        'total_tables': total_tables,
        'total_rows': total_rows,
        'total_apps': len(app_groups),
        'total_rels': total_rels,
        'max_rows': max_rows,
        'rels_json': json.dumps(all_rels),
    })


@login_required
def system_settings(request):
    """System settings page -> per-user preferences saved via API."""
    if not request.user.is_internal:
        return HttpResponseForbidden('Access denied')
    from apps.operations.models import SiteConfig
    site_cfg = SiteConfig.get()
    return render(request, 'system/settings.html', {
        'user_prefs_json': json.dumps(request.user.preferences or {}),
        'contact_email': site_cfg.contact_email,
        'contact_email_verified': site_cfg.contact_email_verified,
    })


def _dir_size_mb(path):
    """Total size of a directory in MB."""
    total = 0
    try:
        for dirpath, _dirnames, filenames in os.walk(path):
            for f in filenames:
                fp = os.path.join(dirpath, f)
                try:
                    total += os.path.getsize(fp)
                except OSError:
                    pass
    except OSError:
        return None
    return round(total / (1024 * 1024), 1)


def _latest_backup(backup_dir):
    """Find the most recent .sql.gz backup file."""
    try:
        backups = sorted(Path(backup_dir).glob('databrew_*.sql.gz'), reverse=True)
        if backups:
            stat = backups[0].stat()
            return {
                'file': backups[0].name,
                'size_mb': round(stat.st_size / (1024 * 1024), 1),
                'count': len(backups),
            }
    except OSError:
        pass
    return None


@login_required
def system_health(request):
    """JSON endpoint -> system health for the settings page."""
    if not request.user.is_internal:
        return JsonResponse({'error': 'forbidden'}, status=403)

    health = {}

    # ── Database ──
    try:
        start = time.monotonic()
        with connection.cursor() as cur:
            cur.execute('SELECT 1')
        db_ms = round((time.monotonic() - start) * 1000, 1)

        with connection.cursor() as cur:
            cur.execute("SELECT pg_database_size(current_database())")
            db_bytes = cur.fetchone()[0]
            cur.execute("SELECT count(*) FROM pg_stat_activity WHERE state = 'active'")
            active_conns = cur.fetchone()[0]
            cur.execute("SELECT version()")
            pg_version = cur.fetchone()[0].split(',')[0]

        health['database'] = {
            'status': 'ok',
            'response_ms': db_ms,
            'size_mb': round(db_bytes / (1024 * 1024), 1),
            'active_connections': active_conns,
            'version': pg_version,
        }
    except Exception as e:
        health['database'] = {'status': 'error', 'error': str(e)}

    # ── Redis ──
    try:
        from django.core.cache import cache
        backend = cache._cache if hasattr(cache, '_cache') else None
        if backend is None or not hasattr(backend, 'get_client'):
            health['redis'] = {'status': 'skipped', 'error': 'Not using Redis cache backend'}
        else:
            redis_client = backend.get_client()
            info = redis_client.info(section='memory')
            server_info = redis_client.info(section='server')
            clients_info = redis_client.info(section='clients')

            start = time.monotonic()
            cache.set('_health_ping', '1', 5)
            cache.get('_health_ping')
            redis_ms = round((time.monotonic() - start) * 1000, 1)

            health['redis'] = {
                'status': 'ok',
                'response_ms': redis_ms,
                'used_memory_mb': round(info.get('used_memory', 0) / (1024 * 1024), 1),
                'max_memory_mb': round(info.get('maxmemory', 0) / (1024 * 1024), 1),
                'connected_clients': clients_info.get('connected_clients', 0),
                'version': server_info.get('redis_version', 'unknown'),
                'eviction_policy': info.get('maxmemory_policy', 'unknown'),
            }
    except Exception as e:
        health['redis'] = {'status': 'error', 'error': str(e)}

    # ── Disk ──
    try:
        media_root = str(django_settings.MEDIA_ROOT)
        static_root = str(django_settings.STATIC_ROOT)
        log_file = getattr(django_settings, 'LOGGING', {}).get(
            'handlers', {},
        ).get('file', {}).get('filename', '')
        log_dir = os.path.dirname(log_file) if log_file else None

        disk = shutil.disk_usage('/')
        health['disk'] = {
            'status': 'ok',
            'total_gb': round(disk.total / (1024 ** 3), 1),
            'used_gb': round(disk.used / (1024 ** 3), 1),
            'free_gb': round(disk.free / (1024 ** 3), 1),
            'used_pct': round(disk.used * 100 / disk.total, 1),
            'media_mb': _dir_size_mb(media_root),
            'static_mb': _dir_size_mb(static_root),
            'logs_mb': _dir_size_mb(log_dir) if log_dir else None,
        }

        # Backup info
        backup_dir = os.path.join(os.path.dirname(media_root), 'backups')
        backup = _latest_backup(backup_dir)
        if backup:
            health['disk']['backup'] = backup
    except Exception as e:
        health['disk'] = {'status': 'error', 'error': str(e)}

    # ── Uptime ──
    try:
        with open('/proc/uptime', 'r') as f:
            uptime_seconds = int(float(f.read().split()[0]))
        days, rem = divmod(uptime_seconds, 86400)
        hours, rem = divmod(rem, 3600)
        minutes, secs = divmod(rem, 60)
        parts = []
        if days:
            parts.append(f'{days}d')
        if hours:
            parts.append(f'{hours}h')
        if minutes:
            parts.append(f'{minutes}m')
        parts.append(f'{secs}s')
        health['uptime'] = {
            'status': 'ok',
            'seconds': uptime_seconds,
            'display': ' '.join(parts),
            'days': days,
            'hours': hours,
            'minutes': minutes,
        }
    except Exception:
        health['uptime'] = {'status': 'error', 'display': 'Unavailable'}

    # ── Application ──
    health['app'] = {
        'django_version': django.get_version(),
        'python_version': platform.python_version(),
        'os': f'{platform.system()} {platform.release()}',
        'debug': django_settings.DEBUG,
        'settings_module': os.environ.get('DJANGO_SETTINGS_MODULE', 'unknown'),
        'timezone': str(django_settings.TIME_ZONE),
    }

    # ── Services summary ──
    all_ok = all(
        health.get(svc, {}).get('status') in ('ok', 'skipped')
        for svc in ['database', 'redis', 'disk']
    )
    health['overall'] = 'healthy' if all_ok else 'degraded'

    return JsonResponse(health)


@login_required
def ml_models(request):
    """ML Models page -> fuzzy matching engine stats & configuration."""
    if not request.user.is_internal:
        return HttpResponseForbidden('Access denied')

    from django.db.models import Avg, Count, Sum

    from apps.mapping.ml import (
        AUTO_APPROVE_THRESHOLD,
        MIN_SUGGESTION_SCORE,
        W_BRAND,
        W_CROSS,
        W_NAME,
        W_SIZE,
    )
    from apps.mapping.models import (
        Category,
        Company,
        MappingLedger,
        MappingRule,
        MappingSession,
        MappingSuggestion,
        MasterProduct,
    )

    # ── Catalog stats ──
    total_products = MasterProduct.objects.filter(is_active=True).count()
    total_brands = MasterProduct.objects.filter(
        is_active=True,
    ).exclude(brand='').values('brand').distinct().count()
    total_categories = Category.objects.filter(is_active=True).count()
    total_companies = Company.objects.filter(is_active=True).count()

    # ── Rule stats ──
    rules_total = MappingRule.objects.count()
    rules_approved = MappingRule.objects.filter(status='approved').count()
    rules_pending = MappingRule.objects.filter(status='pending').count()

    # ── Suggestion stats ──
    sug_total = MappingSuggestion.objects.count()
    sug_accepted = MappingSuggestion.objects.filter(status='accepted').count()
    sug_auto = MappingSuggestion.objects.filter(status='auto_approved').count()
    sug_rejected = MappingSuggestion.objects.filter(status='rejected').count()
    sug_pending = MappingSuggestion.objects.filter(status='pending').count()

    avg_conf_q = MappingSuggestion.objects.filter(
        status__in=['accepted', 'auto_approved'],
    ).aggregate(avg=Avg('confidence'))
    avg_confidence_raw = avg_conf_q['avg'] or 0
    avg_confidence = f"{avg_confidence_raw * 100:.1f}%" if avg_confidence_raw else None

    # ── Cross-tenant learning ──
    cross_tenant_names = MappingRule.objects.filter(
        status='approved', master_product__isnull=False,
    ).values('raw_name').annotate(
        tc=Count('tenant', distinct=True),
    ).filter(tc__gt=1).count()

    # ── Session stats ──
    session_agg = MappingSession.objects.aggregate(
        total_reviewed=Sum('reviewed_count'),
        total_approved=Sum('approved_count'),
        total_rejected=Sum('rejected_count'),
        total_created=Sum('created_count'),
    )
    sessions_total = MappingSession.objects.count()

    # ── Ledger ──
    ledger_count = MappingLedger.objects.count()

    # ── Accuracy proxy ──
    total_model_decisions = sug_accepted + sug_auto
    accuracy_pct = round(
        (sug_accepted + sug_auto) * 100 / max(total_model_decisions + sug_rejected, 1)
    )

    return render(request, 'system/models.html', {
        'ml': {
            'total_products': total_products,
            'total_brands': total_brands,
            'total_categories': total_categories,
            'total_companies': total_companies,
            'rules_total': rules_total,
            'rules_approved': rules_approved,
            'rules_pending': rules_pending,
            'sug_total': sug_total,
            'sug_accepted': sug_accepted,
            'sug_auto': sug_auto,
            'sug_rejected': sug_rejected,
            'sug_pending': sug_pending,
            'avg_confidence': avg_confidence,
            'cross_tenant_names': cross_tenant_names,
            'sessions_total': sessions_total,
            'session_reviewed': session_agg['total_reviewed'] or 0,
            'session_approved': session_agg['total_approved'] or 0,
            'session_rejected': session_agg['total_rejected'] or 0,
            'session_created': session_agg['total_created'] or 0,
            'ledger_count': ledger_count,
            'total_model_decisions': total_model_decisions,
            'accuracy_pct': accuracy_pct,
            'w_name': W_NAME,
            'w_size': W_SIZE,
            'w_brand': W_BRAND,
            'w_cross': W_CROSS,
            'auto_threshold': AUTO_APPROVE_THRESHOLD,
            'min_score': MIN_SUGGESTION_SCORE,
        },
    })


@login_required
def contact_email_save(request):
    """Save contact email and send a 6-digit verification code."""
    if not request.user.is_internal:
        return JsonResponse({'error': 'forbidden'}, status=403)
    if request.method != 'POST':
        return JsonResponse({'error': 'method not allowed'}, status=405)

    try:
        data = json.loads(request.body)
    except json.JSONDecodeError:
        return JsonResponse({'error': 'invalid json'}, status=400)

    email = data.get('email', '').strip()
    if not email:
        return JsonResponse({'error': 'Email is required'}, status=400)

    from django.core.exceptions import ValidationError
    from django.core.validators import validate_email
    try:
        validate_email(email)
    except ValidationError:
        return JsonResponse({'error': 'Invalid email address'}, status=400)

    import secrets

    from django.utils import timezone

    from apps.operations.models import SiteConfig

    code = f'{secrets.randbelow(1000000):06d}'
    cfg = SiteConfig.get()
    cfg.contact_email = email
    cfg.contact_email_verified = False
    cfg.verification_code = code
    cfg.verification_sent_at = timezone.now()
    cfg.updated_by = request.user
    cfg.save()

    # Send the verification code
    from django.core.mail import send_mail
    try:
        send_mail(
            subject=f'DataBrew -> Verify your contact email ({code})',
            message=(
                f'Your verification code is: {code}\n\n'
                f'Enter this code in the DataBrew settings page to confirm '
                f'that contact form submissions should be sent to {email}.\n\n'
                f'This code expires in 1 hour.'
            ),
            from_email=django_settings.DEFAULT_FROM_EMAIL,
            recipient_list=[email],
            fail_silently=False,
        )
    except Exception:
        import logging
        logging.getLogger(__name__).exception('Failed to send verification email to %s', email)
        return JsonResponse({'error': 'Failed to send verification email. Check email settings.'}, status=500)

    return JsonResponse({'success': True, 'message': 'Verification code sent'})


@login_required
def contact_email_verify(request):
    """Verify the 6-digit code to confirm the contact email."""
    if not request.user.is_internal:
        return JsonResponse({'error': 'forbidden'}, status=403)
    if request.method != 'POST':
        return JsonResponse({'error': 'method not allowed'}, status=405)

    try:
        data = json.loads(request.body)
    except json.JSONDecodeError:
        return JsonResponse({'error': 'invalid json'}, status=400)

    code = data.get('code', '').strip()
    if not code:
        return JsonResponse({'error': 'Code is required'}, status=400)

    from datetime import timedelta

    from django.utils import timezone

    from apps.operations.models import SiteConfig

    cfg = SiteConfig.get()

    if not cfg.contact_email or not cfg.verification_code:
        return JsonResponse({'error': 'No pending verification'}, status=400)

    # Check expiry (1 hour)
    if cfg.verification_sent_at and timezone.now() - cfg.verification_sent_at > timedelta(hours=1):
        return JsonResponse({'error': 'Code expired. Please request a new one.'}, status=400)

    if code != cfg.verification_code:
        return JsonResponse({'error': 'Incorrect code'}, status=400)

    cfg.contact_email_verified = True
    cfg.verification_code = ''
    cfg.updated_by = request.user
    cfg.save()

    return JsonResponse({'success': True, 'message': 'Email verified'})


# ═════════════════════════════════════════════════════════════════════
# Email Composer -> Preview & Send
# ═════════════════════════════════════════════════════════════════════

@login_required
def compose_email_preview(request):
    """Render the branded email wrapper with user body text for preview."""
    if not request.user.is_internal:
        return JsonResponse({'error': 'forbidden'}, status=403)
    if request.method != 'POST':
        return JsonResponse({'error': 'method not allowed'}, status=405)

    try:
        data = json.loads(request.body)
    except json.JSONDecodeError:
        return JsonResponse({'error': 'invalid json'}, status=400)

    from apps.operations.email_templates import build_branded_email
    from config.views import ACCENT_COLORS

    body = data.get('body', '').strip()
    if not body:
        return JsonResponse({'error': 'Email body is required'}, status=400)

    accent_name = data.get('accent', 'orange').strip()
    accent_color = ACCENT_COLORS.get(accent_name, ACCENT_COLORS['orange'])

    html = build_branded_email(body, accent_color)
    return JsonResponse({'html': html})


@login_required
def compose_email_send(request):
    """Send a composed email. CC addresses are sent as BCC for privacy."""
    if not request.user.is_internal:
        return JsonResponse({'error': 'forbidden'}, status=403)
    if request.method != 'POST':
        return JsonResponse({'error': 'method not allowed'}, status=405)

    try:
        data = json.loads(request.body)
    except json.JSONDecodeError:
        return JsonResponse({'error': 'invalid json'}, status=400)

    from django.core.exceptions import ValidationError
    from django.core.mail import EmailMultiAlternatives
    from django.core.validators import validate_email

    from apps.operations.email_templates import build_branded_email
    from config.views import ACCENT_COLORS

    # ── Validate To ──
    to_raw = data.get('to', '').strip()
    if not to_raw:
        return JsonResponse({'error': 'At least one recipient is required'}, status=400)

    to_addresses = [e.strip() for e in to_raw.split(',') if e.strip()]
    invalid_to = []
    for addr in to_addresses:
        try:
            validate_email(addr)
        except ValidationError:
            invalid_to.append(addr)
    if invalid_to:
        return JsonResponse({'error': f'Invalid To address: {", ".join(invalid_to)}'}, status=400)

    # ── Validate CC (sent as BCC) ──
    cc_raw = data.get('cc', '').strip()
    bcc_addresses = []
    if cc_raw:
        candidates = [e.strip() for e in cc_raw.split(',') if e.strip()]
        invalid_cc = []
        for addr in candidates:
            try:
                validate_email(addr)
                bcc_addresses.append(addr)
            except ValidationError:
                invalid_cc.append(addr)
        if invalid_cc:
            return JsonResponse({'error': f'Invalid CC address: {", ".join(invalid_cc)}'}, status=400)

    # ── Subject ──
    subject = data.get('subject', '').strip()[:200]
    if not subject:
        return JsonResponse({'error': 'Subject is required'}, status=400)

    # ── Body ──
    body = data.get('body', '').strip()
    if not body:
        return JsonResponse({'error': 'Email body is required'}, status=400)

    accent_name = data.get('accent', 'orange').strip()
    accent_color = ACCENT_COLORS.get(accent_name, ACCENT_COLORS['orange'])

    html_body = build_branded_email(body, accent_color)
    text_body = (
        f"{subject}\n\n{body}\n\n"
        f"DataBrew \u00b7 Johannesburg, South Africa \u00b7 https://databrew.co.za"
    )

    # ── Determine from address ──
    from_email = django_settings.DEFAULT_FROM_EMAIL
    try:
        from apps.operations.models import SiteConfig
        site = SiteConfig.objects.filter(pk=1).first()
        if site and site.contact_email:
            from_email = site.contact_email
    except Exception:
        pass

    # ── Send ──
    try:
        msg = EmailMultiAlternatives(
            subject=subject,
            body=text_body,
            from_email=from_email,
            to=to_addresses,
            bcc=bcc_addresses,
        )
        msg.attach_alternative(html_body, 'text/html')

        # If SMTP is configured but credentials are empty, fall back to console
        smtp_user = getattr(django_settings, 'EMAIL_HOST_USER', '')
        smtp_pass = getattr(django_settings, 'EMAIL_HOST_PASSWORD', '')
        backend_path = getattr(django_settings, 'EMAIL_BACKEND', '')

        if 'smtp' in backend_path.lower() and (not smtp_user or not smtp_pass):
            # No SMTP creds -> send via console backend so the email is visible in logs
            from django.core.mail.backends.console import EmailBackend as ConsoleBackend
            connection = ConsoleBackend()
            msg.connection = connection
            msg.send(fail_silently=False)
            count = len(to_addresses)
            return JsonResponse({
                'success': True,
                'message': f'Email printed to server console ({count} recipient{"s" if count > 1 else ""}). Set EMAIL_HOST_USER/PASSWORD in .env for real delivery.',
            })

        msg.send(fail_silently=False)
    except Exception as exc:
        import logging
        logging.getLogger(__name__).exception('Failed to send composed email')
        return JsonResponse({'error': f'Send failed: {exc}'}, status=500)

    count = len(to_addresses)
    return JsonResponse({
        'success': True,
        'message': f'Email sent to {count} recipient{"s" if count > 1 else ""}',
    })
