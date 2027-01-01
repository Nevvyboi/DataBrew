#Dispatch engine -> sends notifications via configured channels.
#
#Two layers of control:
#  1. AlertRule -> org-wide rules (e.g. "notify data_engineers if import fails")
#  2. NotificationPreference -> per-user toggles (channels, events, quiet hours)
#
#Usage:
#    from apps.notifications.dispatch import fire_event
#
#    fire_event('import_failed', tenant = flamebird, context = {
#        'level': 'error',
#        'title': 'Daily Sales -> import FAILED',
#        'body': 'Connection refused',
#        'link': '/delivery/flamebird/',
#    })

import logging

from django.core.mail import send_mail
from django.db.models import Q

from apps.accounts.models import User
from apps.notifications.models import AlertRule, Notification, NotificationPreference

logger = logging.getLogger(__name__)

# Internal roles (matches User.is_internal property)
_INTERNAL_ROLES = ('superadmin', 'data_engineer', 'mapper', 'delivery')


#Map event names to preference fields
EVENT_PREF_MAP = {
    'import_done': 'on_import_complete',
    'import_failed': 'on_import_failed',
    'mapping_below_threshold': 'on_mapping_needed',
    'mapping_needed': 'on_mapping_needed',
    'quality_below_threshold': 'on_data_quality_warning',
    'quality_warning': 'on_data_quality_warning',
    'delivery_stale': 'on_delivery_late',
    'delivery_late': 'on_delivery_late',
    'delivery_complete': 'on_delivery_complete',
    'client_onboarded': 'on_client_onboarded',
    'target_missed': 'on_target_missed',
}


def fire_event(event, tenant = None, context = None, target_users = None):
    #Fire a notification event.
    #If target_users is given, send directly to those users (preference-checked).
    #Otherwise, find matching AlertRules and dispatch via those.
    context = context or {}

    # Pre-fetch preferences cache for this dispatch run
    prefs_cache = {}
    def _get_cached_prefs(user):
        if user.pk not in prefs_cache:
            prefs_cache[user.pk], _ = NotificationPreference.objects.get_or_create(user=user)
        return prefs_cache[user.pk]

    if target_users:
        #Direct dispatch to specific users, respecting preferences
        for user in target_users:
            if _user_wants_event(user, event, _get_cached_prefs):
                _dispatch_to_user(user, tenant, context, event, _get_cached_prefs)
        return

    #AlertRule-based dispatch
    rules = AlertRule.objects.filter(event = event, is_active = True)
    if tenant:
        rules = rules.filter(Q(tenant = tenant) | Q(tenant__isnull = True))
    else:
        rules = rules.filter(tenant__isnull = True)

    for rule in rules:
        #Check threshold if applicable
        if rule.threshold and 'value' in context:
            if context['value'] >= rule.threshold:
                continue

        recipients = _get_recipients(rule, tenant)
        for user in recipients:
            #Check per-user preference before sending
            if not _user_wants_event(user, event, _get_cached_prefs):
                continue

            prefs = _get_cached_prefs(user)

            if rule.notify_in_app and prefs.in_app_enabled:
                Notification.objects.create(
                    user = user,
                    tenant = tenant,
                    level = context.get('level', 'info'),
                    title = context.get('title', f'{event} alert'),
                    body = context.get('body', ''),
                    link = context.get('link', ''),
                )

            if rule.notify_email and user.email and prefs.email_enabled and not prefs.digest_mode:
                _send_notification_email(user, context)

        if rule.notify_slack and rule.slack_webhook_url:
            _send_slack_notification(rule.slack_webhook_url, context)


def _dispatch_to_user(user, tenant, context, event, _get_cached_prefs=None):
    #Send notification to a single user using their preference settings.
    prefs = _get_cached_prefs(user) if _get_cached_prefs else _get_prefs(user)

    if prefs.in_app_enabled:
        Notification.objects.create(
            user = user,
            tenant = tenant,
            level = context.get('level', 'info'),
            title = context.get('title', event),
            body = context.get('body', ''),
            link = context.get('link', ''),
        )

    if prefs.email_enabled and not prefs.digest_mode and user.email:
        _send_notification_email(user, context)

    if prefs.teams_enabled and user.role in ('superadmin', 'data_engineer'):
        _send_teams_notification(context)


def _user_wants_event(user, event, _get_cached_prefs=None):
    #Check if user's preference allows this event type.
    pref_field = EVENT_PREF_MAP.get(event)
    if not pref_field:
        return True  #Unknown event = always send
    prefs = _get_cached_prefs(user) if _get_cached_prefs else _get_prefs(user)
    return getattr(prefs, pref_field, True)


def _get_prefs(user):
    #Get or create NotificationPreference for user.
    prefs, _ = NotificationPreference.objects.get_or_create(user = user)
    return prefs


def _get_recipients(rule, tenant):
    #Resolve who should receive this notification.
    if rule.audience == 'role':
        qs = User.objects.filter(role = rule.audience_role, is_active = True)
        if rule.tenant:
            qs = qs.filter(Q(tenant=rule.tenant) | Q(role__in=_INTERNAL_ROLES))
        return qs
    elif rule.audience == 'tenant_users' and tenant:
        return User.objects.filter(tenant = tenant, is_active = True)
    elif rule.audience == 'specific_users':
        return rule.audience_users.filter(is_active = True)
    return User.objects.none()


def _send_notification_email(user, context):
    #Send a notification email using Django's email backend.
    try:
        send_mail(
            subject = context.get('title', 'DataBrew Alert'),
            message = context.get('body', ''),
            from_email = None,  #Uses DEFAULT_FROM_EMAIL
            recipient_list = [user.email],
            fail_silently = False,
        )
    except Exception:
        logger.exception(
            "Failed to send notification email to %s", user.email
        )


def _send_slack_notification(webhook_url, context):
    #Send a Slack webhook message. Best-effort -> failures are logged.
    try:
        import requests
        if not webhook_url.startswith('https://hooks.slack.com/'):
            logger.warning('Slack notification skipped: not a Slack address')
            return
        level_emoji = {
            'info': 'i', 'success': '+', 'warning': '!', 'error': 'X',
        }
        emoji = level_emoji.get(context.get('level', 'info'), 'i')
        payload = {
            'text': f"[{emoji}] *{context.get('title', 'Alert')}*\n{context.get('body', '')}",
        }
        requests.post(webhook_url, json = payload, timeout = 5, allow_redirects = False)
    except Exception:
        logger.exception('Slack notification failed')


def _send_teams_notification(context):
    #Send a Microsoft Teams webhook. Best-effort -> failures are silent.
    from django.conf import settings
    webhook_url = getattr(settings, 'TEAMS_WEBHOOK_URL', '')
    if not webhook_url:
        return
    try:
        import requests
        requests.post(webhook_url, json = {
            'title': context.get('title', ''),
            'text': context.get('body', ''),
        }, timeout = 5)
    except Exception:
        pass
