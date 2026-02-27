#Dashboard sharing — public links, email invites, access tracking.
#
#Public viewers see a read-only dashboard with no login required.
#The share link owner controls what data is visible and when it expires.

import json

from django.contrib.auth.decorators import login_required
from django.shortcuts import render, get_object_or_404
from django.http import JsonResponse, HttpResponse
from django.views.decorators.http import require_POST
from django.utils import timezone
from django.core.mail import send_mail
from django.template.loader import render_to_string
from django.db.models import Sum, Count, Avg, F
from django.db.models.functions import TruncMonth

from apps.accounts.models import Tenant
from apps.accounts.decorators import tenant_required
from apps.dashboards.models import SharedDashboard, ShareInvite, ShareAccessLog
from apps.dashboards.models import FactSale
from apps.mapping.models import MappedLocation
from apps.ingestion.models import DataSource


@login_required
@tenant_required
@require_POST
def create_share(request, tenant_slug):
    #Create a new shared dashboard link.
    #Called from the share modal via fetch().
    #Returns JSON with the share URL.
    tenant = request.tenant

    data = json.loads(request.body) if request.content_type == 'application/json' else request.POST

    # Resolve optional data source filter
    from apps.ingestion.models import DataSource
    ds_id = data.get('data_source_id') or None
    data_source = None
    if ds_id:
        data_source = DataSource.objects.filter(id=ds_id, tenant=tenant).first()

    share = SharedDashboard.objects.create(
        tenant = tenant,
        created_by = request.user,
        title = data.get('title', ''),
        data_source = data_source,
        show_revenue = data.get('show_revenue', True),
        show_products = data.get('show_products', True),
        show_locations = data.get('show_locations', True),
        show_cost = data.get('show_cost', False),
        show_quality = data.get('show_quality', False),
        expires_hours = int(data.get('expires_hours', 24)),
        date_from = data.get('date_from') or None,
        date_to = data.get('date_to') or None,
    )

    from apps.accounts.audit import log_action
    log_action('data_published', request = request, target = share,
               details = {'type': 'share_link', 'expires_hours': share.expires_hours})

    return JsonResponse({
        'token': share.token,
        'url': request.build_absolute_uri(share.share_url),
        'share_url': share.share_url,
        'title': share.title or 'Shared Dashboard',
        'expires_at': share.expires_at.isoformat() if share.expires_at else None,
        'show_revenue': share.show_revenue,
        'show_products': share.show_products,
        'show_locations': share.show_locations,
        'show_cost': share.show_cost,
        'show_quality': share.show_quality,
    })


@login_required
@tenant_required
@require_POST
def send_invite(request, tenant_slug):
    #Send an email invite to view a shared dashboard.
    tenant = request.tenant
    data = json.loads(request.body) if request.content_type == 'application/json' else request.POST

    token = data.get('token', '')
    email = data.get('email', '').strip()
    message = data.get('message', '')

    if not email:
        return JsonResponse({'error': 'Email is required.'}, status = 400)
    from django.core.validators import validate_email
    from django.core.exceptions import ValidationError
    try:
        validate_email(email)
    except ValidationError:
        return JsonResponse({'error': 'Invalid email address.'}, status = 400)

    share = get_object_or_404(SharedDashboard, token = token, tenant = tenant)

    invite = ShareInvite.objects.create(
        shared_dashboard = share,
        email = email,
        message = message,
    )

    share_url = request.build_absolute_uri(share.share_url)
    email_html = render_to_string('dashboards/emails/share_invite.html', {
        'tenant': tenant,
        'share': share,
        'invite': invite,
        'share_url': share_url,
        'sender': request.user,
    })

    try:
        send_mail(
            subject = f'{request.user.first_name or request.user.email} shared a DataBrew dashboard with you',
            message = f'View the dashboard here: {share_url}',
            html_message = email_html,
            from_email = None,
            recipient_list = [email],
            fail_silently = False,
        )
    except Exception:
        import logging
        logging.getLogger(__name__).exception(
            "Failed to send share invite email to %s", email
        )

    return JsonResponse({'sent': True, 'email': email})


def view_shared(request, token):
    #Public view — anyone with the token can see the dashboard.
    #No login required. Read-only. Respects visibility settings.
    share = get_object_or_404(SharedDashboard, token = token, is_active = True)

    if share.is_expired:
        return render(request, 'dashboards/share_expired.html', {
            'tenant_name': share.tenant.name,
        })

    #Log access
    ShareAccessLog.objects.create(
        shared_dashboard = share,
        ip_address = request.META.get('REMOTE_ADDR'),
        user_agent = request.META.get('HTTP_USER_AGENT', '')[:500],
        referrer = request.META.get('HTTP_REFERER', '')[:500],
    )
    SharedDashboard.objects.filter(pk=share.pk).update(
        view_count=F('view_count') + 1,
        last_viewed_at=timezone.now(),
    )

    #Build context based on visibility settings
    tenant = share.tenant
    records = FactSale.objects.filter(tenant = tenant).annotate(
        transaction_date=F('date__date'),
        mapped_product_name=F('product__name'),
        mapped_location_name=F('store__name'),
        mapped_category=F('product__category_l1'),
        cost_price=F('cost'),
    )

    # Base scope from share settings
    if share.data_source_id:
        records = records.filter(data_source_id = share.data_source_id)
    if share.date_from:
        records = records.filter(date__date__gte = share.date_from)
    if share.date_to:
        records = records.filter(date__date__lte = share.date_to)

    # ── Build filter options from the scoped data ──
    avail_sources = list(
        records.values_list('data_source_id', 'data_source__name')
        .distinct().order_by('data_source__name')
    )
    avail_locations = list(
        records.values_list('mapped_location_name', flat=True)
        .distinct().order_by('mapped_location_name')
    )
    avail_months = list(
        records.annotate(month=TruncMonth('transaction_date'))
        .values_list('month', flat=True).distinct().order_by('-month')
    )

    # ── Apply viewer's query-param filters ──
    f_source = request.GET.get('source', '')
    f_location = request.GET.get('location', '')
    f_month = request.GET.get('month', '')

    if f_source:
        records = records.filter(data_source_id = f_source)
    if f_location:
        records = records.filter(mapped_location_name = f_location)
    if f_month:
        from datetime import datetime as _dt
        try:
            m_date = _dt.strptime(f_month, '%Y-%m').date()
            from datetime import timedelta
            m_end = (m_date.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)
            records = records.filter(date__date__gte=m_date, date__date__lte=m_end)
        except ValueError:
            pass

    # Aggregate core stats
    agg = records.aggregate(
        total_revenue=Sum('revenue'),
        total_qty=Sum('quantity'),
        total_records=Count('id'),
        total_cost=Sum('cost_price'),
        total_revenue_excl=Sum('revenue_excl'),
    )
    total_rev = float(agg['total_revenue'] or 0)
    total_qty = float(agg['total_qty'] or 0)
    total_records = agg['total_records'] or 0
    total_cost = float(agg['total_cost'] or 0)
    total_rev_excl = float(agg['total_revenue_excl'] or 0)
    total_margin = total_rev_excl - total_cost

    sym = tenant.currency_symbol if hasattr(tenant, 'currency_symbol') else 'R'

    context = {
        'share': share,
        'tenant': tenant,
        'title': share.title or f'{tenant.name} — Dashboard',
        'currency': sym,
        'total_records': total_records,
        # Filter options
        'filter_sources': [{'id': str(s[0]), 'name': s[1]} for s in avail_sources if s[0]],
        'filter_locations': [l for l in avail_locations if l],
        'filter_months': [{'value': m.strftime('%Y-%m'), 'label': m.strftime('%B %Y')} for m in avail_months if m],
        # Active filters
        'f_source': f_source,
        'f_location': f_location,
        'f_month': f_month,
        'has_filters': bool(f_source or f_location or f_month),
    }

    if share.show_revenue:
        avg_txn = total_rev / max(total_records, 1)
        context['revenue'] = total_rev
        context['total_qty'] = total_qty
        context['avg_txn'] = round(avg_txn, 2)

    if share.show_cost:
        context['total_cost'] = total_cost
        context['total_margin'] = total_margin
        if total_rev:
            context['margin_pct'] = round(total_margin / total_rev * 100, 1)

    #Monthly revenue trend
    if share.show_revenue:
        monthly_trend = list(
            records.annotate(month=TruncMonth('transaction_date'))
            .values('month')
            .annotate(rev=Sum('revenue'), vol=Sum('quantity'), txns=Count('id'))
            .order_by('month')
        )
        context['monthly_trend'] = json.dumps([
            {
                'month': m['month'].strftime('%b %Y'),
                'month_short': m['month'].strftime('%b'),
                'rev': float(m['rev'] or 0),
                'vol': int(m['vol'] or 0),
                'txns': m['txns'],
            }
            for m in monthly_trend
        ])

    if share.show_products:
        top_products = list(
            records.values('mapped_product_name')
            .annotate(
                total=Sum('revenue'),
                qty=Sum('quantity'),
            )
            .order_by('-total')[:15]
        )
        #Add percentage share
        for p in top_products:
            p['pct'] = round(float(p['total'] or 0) / max(total_rev, 1) * 100, 1)
        context['top_products'] = top_products

        #Category breakdown
        categories = list(
            records.exclude(mapped_category='')
            .values('mapped_category')
            .annotate(total=Sum('revenue'), qty=Sum('quantity'), count=Count('mapped_product_name', distinct=True))
            .order_by('-total')[:10]
        )
        context['categories'] = categories
        context['categories_json'] = json.dumps([
            {
                'name': cat['mapped_category'] or 'Other',
                'total': float(cat['total'] or 0),
                'qty': int(cat['qty'] or 0),
                'count': cat['count'],
            }
            for cat in categories
        ])

        # Insights: compare top product by revenue vs volume
        if top_products:
            top_by_rev = top_products[0]
            top_by_vol = max(top_products, key=lambda p: float(p.get('qty') or 0))
            if top_by_rev['mapped_product_name'] != top_by_vol['mapped_product_name']:
                context['insights'] = json.dumps({
                    'top_rev_product': top_by_rev['mapped_product_name'],
                    'top_rev_value': float(top_by_rev['total'] or 0),
                    'top_vol_product': top_by_vol['mapped_product_name'],
                    'top_vol_value': int(top_by_vol.get('qty') or 0),
                })

    if share.show_locations:
        locations = list(
            records.values('mapped_location_name')
            .annotate(
                total=Sum('revenue'),
                qty=Sum('quantity'),
                products=Count('mapped_product_name', distinct=True),
            )
            .order_by('-total')
        )
        #Add percentage share + resolve coordinates
        loc_meta = {}
        for ml in MappedLocation.objects.filter(tenant=tenant, is_active=True):
            loc_meta[ml.name] = {
                'lat': float(ml.latitude) if ml.latitude is not None else None,
                'lng': float(ml.longitude) if ml.longitude is not None else None,
                'region': ml.region or '',
            }

        any_has_coordinates = False
        for loc in locations:
            loc['pct'] = round(float(loc['total'] or 0) / max(total_rev, 1) * 100, 1)
            meta = loc_meta.get(loc['mapped_location_name'], {})
            loc['lat'] = meta.get('lat')
            loc['lng'] = meta.get('lng')
            loc['region'] = meta.get('region', '')
            if loc['lat'] is not None and loc['lng'] is not None:
                any_has_coordinates = True

        context['locations'] = locations
        context['has_coordinates'] = any_has_coordinates
        context['locations_json'] = json.dumps([
            {
                'name': loc['mapped_location_name'] or 'Unknown',
                'total': float(loc['total'] or 0),
                'qty': int(loc['qty'] or 0),
                'products': loc['products'],
                'pct': loc['pct'],
                'lat': loc.get('lat'),
                'lng': loc.get('lng'),
                'region': loc.get('region', ''),
            }
            for loc in locations
        ])

    #Always compute unique counts for summary
    context['unique_products'] = records.values('mapped_product_name').distinct().count()
    context['unique_locations'] = records.values('mapped_location_name').distinct().count()

    if share.show_quality:
        # FactSale only contains mapped records, so coverage is always 100%
        context['mapped_pct'] = 100.0

    return render(request, 'dashboards/shared_view.html', context)


@login_required
@tenant_required
def manage_shares(request, tenant_slug):
    #List all active shared links for this tenant.
    tenant = request.tenant
    shares = SharedDashboard.objects.filter(tenant = tenant).order_by('-created_at')
    return render(request, 'dashboards/manage_shares.html', {
        'tenant': tenant, 'shares': shares,
    })


@login_required
@tenant_required
@require_POST
def revoke_share(request, tenant_slug, token):
    #Deactivate a shared link.
    tenant = request.tenant
    share = get_object_or_404(SharedDashboard, token = token, tenant = tenant)
    share.is_active = False
    share.save(update_fields = ['is_active'])

    from apps.accounts.audit import log_action
    log_action('data_unpublished', request = request, target = share,
               details = {'type': 'share_revoked'})

    #Return HTML row for HTMX swap (hx-target="closest tr", hx-swap="outerHTML")
    from django.utils.html import escape
    created = share.created_at.strftime('%d %b %Y, %H:%M')
    expires = share.expires_at.strftime('%d %b %Y, %H:%M') if share.expires_at else 'Never'
    title = escape(share.title or "Untitled")
    return HttpResponse(
        f'<tr>'
        f'<td style="font-weight:600;">{title}</td>'
        f'<td>{created}</td>'
        f'<td>{expires}</td>'
        f'<td>{share.view_count}</td>'
        f'<td>{share.invites.count()}</td>'
        f'<td><span class="status-badge status-failed">Revoked</span></td>'
        f'<td></td>'
        f'</tr>'
    )
