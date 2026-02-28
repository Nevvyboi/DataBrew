# Config views — error pages and contact form.

import json
import logging
import os
from email.mime.image import MIMEImage
from django.core.validators import validate_email
from django.core.exceptions import ValidationError
from django.http import JsonResponse
from django.shortcuts import render
from django.utils.html import escape
from django.contrib.auth.decorators import login_required
from django.views.decorators.csrf import ensure_csrf_cookie
from django.views.decorators.http import require_POST
from django.core.mail import EmailMultiAlternatives
from django.conf import settings
from django.http import HttpResponse
from apps.accounts.models import ContactRequest

logger = logging.getLogger(__name__)


@ensure_csrf_cookie
def legal(request):
    return render(request, 'legal/legal.html')


# ── Legal Document Downloads ──────────────────────────────────

@login_required
def legal_documents(request):
    if not request.user.is_internal:
        from django.core.exceptions import PermissionDenied
        raise PermissionDenied
    return render(request, 'legal/documents.html')


def _legal_docx_response(builder_func, filename):
    """Helper: generate a .docx and return as download response."""
    import io
    doc = builder_func()
    buf = io.BytesIO()
    doc.save(buf)
    buf.seek(0)
    response = HttpResponse(
        buf.getvalue(),
        content_type='application/vnd.openxmlformats-officedocument.wordprocessingml.document',
    )
    response['Content-Disposition'] = f'attachment; filename="{filename}"'
    return response


@login_required
def legal_nda_download(request):
    if not request.user.is_internal:
        from django.core.exceptions import PermissionDenied
        raise PermissionDenied
    from apps.operations.legal_docs import build_nda
    return _legal_docx_response(build_nda, 'DataBrew_NDA.docx')


@login_required
def legal_dpa_download(request):
    if not request.user.is_internal:
        from django.core.exceptions import PermissionDenied
        raise PermissionDenied
    from apps.operations.legal_docs import build_dpa
    return _legal_docx_response(build_dpa, 'DataBrew_DPA.docx')


@login_required
def legal_msa_download(request):
    if not request.user.is_internal:
        from django.core.exceptions import PermissionDenied
        raise PermissionDenied
    from apps.operations.legal_docs import build_msa
    return _legal_docx_response(build_msa, 'DataBrew_MSA.docx')


def custom_403(request, exception):
    return render(request, '403.html', status = 403)


def custom_404(request, exception):
    return render(request, '404.html', status = 404)


def custom_500(request):
    return render(request, '500.html', status = 500)


ACCENT_COLORS = {
    'orange': '#e8740c',
    'blue': '#3b82f6',
    'emerald': '#10b981',
    'violet': '#8b5cf6',
    'rose': '#f43f5e',
}

def build_contact_email_html(name, email, company, message, accent_color = '#e8740c'):
    """Builds a branded HTML email for Get Started notifications."""
    # Escape user input to prevent HTML injection in email clients
    name = escape(name)
    email = escape(email)
    company = escape(company)
    message = escape(message)
    ac = accent_color
    return f"""<!DOCTYPE html>
<html>
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
</head>
<body style="margin: 0; padding: 0; background: #f4f4f5; font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;">
<table width="100%" cellpadding="0" cellspacing="0" style="background: #f4f4f5; padding: 40px 20px;">
<tr><td align="center">
<table width="560" cellpadding="0" cellspacing="0" style="max-width: 560px; width: 100%;">

  <!-- Logo Bar -->
  <tr><td style="padding: 24px 32px; background: #ffffff; border-radius: 16px 16px 0 0; border-bottom: 1px solid #e4e4e7;">
    <table cellpadding="0" cellspacing="0"><tr>
      <td style="width: 32px; height: 32px; vertical-align: middle;">
        <img src="cid:brand-icon" width="32" height="32" alt="DataBrew" style="display: block; border-radius: 8px;">
      </td>
      <td style="padding-left: 10px; font-size: 18px; font-weight: 700; color: #18181b;">Data<span style="color: {ac};">Brew</span></td>
    </tr></table>
  </td></tr>

  <!-- Header -->
  <tr><td style="padding: 32px 32px 16px; background: #ffffff;">
    <div style="display: inline-block; padding: 4px 12px; background: #f0fdf4; border: 1px solid #bbf7d0; border-radius: 20px; font-size: 11px; font-weight: 600; color: {ac}; letter-spacing: .05em; text-transform: uppercase;">Get Started</div>
    <h1 style="margin: 16px 0 4px; font-size: 22px; font-weight: 700; color: #18181b; line-height: 1.3;">{name}</h1>
    <p style="margin: 0; font-size: 14px; color: #71717a;">{company or 'No company provided'}</p>
  </td></tr>

  <!-- Details Card -->
  <tr><td style="padding: 0 32px 24px; background: #ffffff;">
    <table width="100%" cellpadding="0" cellspacing="0" style="background: #fafafa; border: 1px solid #e4e4e7; border-radius: 12px;">

      <tr>
        <td style="padding: 16px 20px; border-bottom: 1px solid #e4e4e7;">
          <div style="font-size: 10px; font-weight: 600; color: #a1a1aa; text-transform: uppercase; letter-spacing: .06em; margin-bottom: 4px;">Name</div>
          <div style="font-size: 15px; color: #18181b; font-weight: 500;">{name}</div>
        </td>
      </tr>

      <tr>
        <td style="padding: 16px 20px; border-bottom: 1px solid #e4e4e7;">
          <div style="font-size: 10px; font-weight: 600; color: #a1a1aa; text-transform: uppercase; letter-spacing: .06em; margin-bottom: 4px;">Email</div>
          <a href="mailto:{email}" style="font-size: 15px; color: {ac}; font-weight: 500; text-decoration: none;">{email}</a>
        </td>
      </tr>

      <tr>
        <td style="padding: 16px 20px; border-bottom: 1px solid #e4e4e7;">
          <div style="font-size: 10px; font-weight: 600; color: #a1a1aa; text-transform: uppercase; letter-spacing: .06em; margin-bottom: 4px;">Company</div>
          <div style="font-size: 15px; color: #18181b; font-weight: 500;">{company or '—'}</div>
        </td>
      </tr>

      <tr>
        <td style="padding: 16px 20px;">
          <div style="font-size: 10px; font-weight: 600; color: #a1a1aa; text-transform: uppercase; letter-spacing: .06em; margin-bottom: 4px;">Message</div>
          <div style="font-size: 15px; color: #3f3f46; line-height: 1.6;">{message or '—'}</div>
        </td>
      </tr>

    </table>
  </td></tr>

  <!-- Footer -->
  <tr><td style="padding: 20px 32px; background: #ffffff; border-radius: 0 0 16px 16px; border-top: 1px solid #e4e4e7; text-align: center;">
    <p style="margin: 0; font-size: 12px; color: #a1a1aa;">This notification was sent by DataBrew · Submitted from the public homepage</p>
    <p style="margin: 6px 0 0; font-size: 12px; color: #a1a1aa;">Also saved to <a href="#" style="color: {ac}; text-decoration: none;">Django Admin → Contact Requests</a></p>
  </td></tr>

</table>
</td></tr>
</table>
</body>
</html>"""


@require_POST
def contact_submit(request):
    """
    Receives the 'Get Started' modal form as JSON.
    Saves to DB and sends a branded HTML email to the team.
    """
    # Per-IP rate limiting: 5 submissions per hour
    from django.core.cache import cache as _cache
    ip = request.META.get('HTTP_X_REAL_IP', request.META.get('REMOTE_ADDR', ''))
    rl_key = f'contact_rl:{ip}'
    ip_count = _cache.get(rl_key, 0)
    if ip_count >= 5:
        return JsonResponse({'error': 'Too many submissions. Please try again later.'}, status=429)

    try:
        data = json.loads(request.body)
    except json.JSONDecodeError:
        return JsonResponse({'error': 'Invalid JSON'}, status = 400)

    _cache.set(rl_key, ip_count + 1, 3600)

    name = data.get('name', '').strip()[:200]
    email = data.get('email', '').strip()[:254]
    company = data.get('company', '').strip()[:200]
    message = data.get('message', '').strip()[:5000]
    accent = data.get('accent', 'orange').strip()
    accent_color = ACCENT_COLORS.get(accent, ACCENT_COLORS['orange'])

    if not name or not email:
        return JsonResponse({'error': 'Name and email are required'}, status = 400)

    try:
        validate_email(email)
    except ValidationError:
        return JsonResponse({'error': 'Invalid email address'}, status = 400)

    # Spam protection: block duplicate submissions from same email + source within 24 hours
    from django.utils import timezone
    from datetime import timedelta
    recent_cutoff = timezone.now() - timedelta(hours = 24)
    is_support = company.startswith('Support:')
    dupes = ContactRequest.objects.filter(email__iexact = email, created_at__gte = recent_cutoff)
    if is_support:
        dupes = dupes.filter(company__startswith = 'Support:')
    else:
        dupes = dupes.exclude(company__startswith = 'Support:')
    if dupes.exists():
        return JsonResponse({'error': 'duplicate'}, status = 429)

    ContactRequest.objects.create(
        name = name,
        email = email,
        company = company,
        message = message,
    )

    # Send branded HTML email
    try:
        if is_support:
            category = company.replace('Support:', '').strip() or 'General'
            subject = f'Support ({category}): {name}'
            text_body = (
                f'New support request:\n\n'
                f'Name:     {name}\n'
                f'Email:    {email}\n'
                f'Category: {category}\n'
                f'Message:  {message or "—"}\n\n'
                f'Reply directly to {email} to follow up.'
            )
        else:
            subject = f'Get Started: {name}'
            text_body = (
                f'New "Get Started" submission from the homepage:\n\n'
                f'Name:    {name}\n'
                f'Email:   {email}\n'
                f'Company: {company or "—"}\n'
                f'Message: {message or "—"}\n\n'
                f'Reply directly to {email} to follow up.'
            )

        # HTML version
        html_body = build_contact_email_html(name, email, company, message, accent_color)

        # Use verified SiteConfig email if set, else fall back to settings
        from apps.operations.models import SiteConfig
        site_cfg = SiteConfig.get()
        if site_cfg.contact_email and site_cfg.contact_email_verified:
            notify_emails = [site_cfg.contact_email]
        else:
            notify_emails = settings.CONTACT_NOTIFY_EMAILS

        msg = EmailMultiAlternatives(
            subject = subject,
            body = text_body,
            from_email = settings.DEFAULT_FROM_EMAIL,
            to = notify_emails,
            reply_to = [email],  # Reply goes directly to the lead
        )
        msg.attach_alternative(html_body, 'text/html')

        # Attach brand icon inline (accent-colored) so it renders in email clients
        icon_name = f'brand-icon-{accent}.png'
        icon_path = os.path.join(settings.BASE_DIR, 'static', 'img', icon_name)
        if not os.path.exists(icon_path):
            icon_path = os.path.join(settings.BASE_DIR, 'static', 'img', 'brand-icon-orange.png')
        if os.path.exists(icon_path):
            with open(icon_path, 'rb') as f:
                icon = MIMEImage(f.read(), _subtype = 'png')
                icon.add_header('Content-ID', '<brand-icon>')
                icon.add_header('Content-Disposition', 'inline', filename = 'brand-icon.png')
                msg.attach(icon)

        msg.send(fail_silently = False)
    except Exception:
        logger.exception("Failed to send contact email for %s", email)

    return JsonResponse({'success': True})