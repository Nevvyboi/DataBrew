#Mapping views -> product mapping grouped by data source,
#suggestion approve/reject, manual mapping, and master product search.

import json as _json
import logging
import uuid as _uuid

from django.contrib.auth.decorators import login_required
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, F, Q, Sum
from django.db.models.fields.json import KeyTextTransform
from django.db.models.functions import TruncMonth
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.html import escape
from django.utils.text import slugify
from django.views.decorators.http import require_POST
from django.views.generic import TemplateView, View

from apps.accounts.audit import log_action
from apps.accounts.models import AuditLog, Tenant
from apps.ingestion.models import DataSource, ImportJob, RawRecord
from apps.mapping.models import (
    Category,
    ComboComponent,
    Company,
    LocationAlias,
    MappedLocation,
    MappingRule,
    MappingSession,
    MappingSuggestion,
    MasterProduct,
)


def _resolve_tenant_from_slug(request, tenant_slug):
    """Resolve tenant from URL slug and verify access."""
    tenant = get_object_or_404(Tenant, slug=tenant_slug, is_active=True)
    if not _verify_tenant_access(request.user, tenant):
        raise PermissionDenied
    return tenant


@login_required
def mapping_root(request):
    """Redirect to the user's own tenant mapping page."""
    user = request.user
    if user.tenant and user.tenant.slug:
        return redirect('mapping:products', tenant_slug=user.tenant.slug)
    # Privileged users without a tenant -> redirect to first active tenant
    if user.is_internal or user.role in ('superadmin', 'delivery'):
        first = Tenant.objects.filter(is_active=True).order_by('name').first()
        if first:
            return redirect('mapping:products', tenant_slug=first.slug)
        # No tenants at all -> show empty state
        return render(request, 'mapping/empty.html')
    return redirect('/')  # No tenant available

logger = logging.getLogger(__name__)


def _verify_tenant_access(user, tenant):
    """Check that user has access to the given tenant.
    Superadmins/delivery/internal users can access any tenant.
    Regular users can only access their own tenant."""
    if user.role in ('superadmin', 'delivery') or user.is_internal:
        return True
    return user.tenant_id == tenant.id


def _get_authorized_tenant(user, tenant_id):
    """Fetch a tenant by ID and verify user has access to it.
    Returns (tenant, error_response) -> error_response is None on success."""
    if not tenant_id:
        return None, JsonResponse({'errors': ['Tenant is required.']}, status=400)
    try:
        _uuid.UUID(str(tenant_id))
    except (ValueError, AttributeError):
        return None, JsonResponse({'errors': ['Invalid tenant ID.']}, status=400)
    tenant = Tenant.objects.filter(id=tenant_id).first()
    if not tenant:
        return None, JsonResponse({'errors': ['Tenant not found.']}, status=404)
    if not _verify_tenant_access(user, tenant):
        return None, JsonResponse({'errors': ['Access denied.']}, status=403)
    return tenant, None


def _check_tenant_obj(request, obj):
    """Verify user has access to the object's tenant."""
    user = request.user
    if user.is_internal or user.role in ('superadmin', 'delivery'):
        return
    if hasattr(obj, 'tenant') and obj.tenant and user.tenant != obj.tenant:
        raise PermissionDenied


def _build_master_list_context(tenant):
    """Build the category tree, companies, and related context for a tenant's master list.
    Shared between ProductMappingView and SourceDetailView."""
    tenant_products = MasterProduct.objects.filter(tenant=tenant, is_active=True)

    cat_ids_in_use = set(
        tenant_products.values_list('category_id', flat=True).distinct()
    )
    parent_cat_ids = set(
        Category.objects.filter(
            id__in=cat_ids_in_use
        ).exclude(parent__isnull=True).values_list('parent_id', flat=True)
    )
    relevant_cat_ids = cat_ids_in_use | parent_cat_ids

    categories = Category.objects.filter(
        depth=0, is_active=True, id__in=relevant_cat_ids
    ).order_by('sort_order', 'name')

    cat_tree = []
    for cat in categories:
        subcats = Category.objects.filter(
            parent=cat, is_active=True, id__in=relevant_cat_ids
        ).order_by('sort_order', 'name')

        subs = []
        for sub in subcats:
            products = tenant_products.filter(
                category=sub,
            ).select_related('category', 'company').annotate(
                linked_count=Count('mappings', filter=Q(mappings__status='approved')),
                combo_component_count=Count('combo_components'),
            ).order_by('brand', 'name')

            prod_list = []
            for p in products:
                prod_list.append({
                    'product': p,
                    'linked': p.linked_count,
                    'is_combo': p.is_combo,
                    'component_count': p.combo_component_count,
                })
            subs.append({
                'category': sub,
                'products': prod_list,
                'count': len(prod_list),
            })

        direct_products = tenant_products.filter(
            category=cat,
        ).select_related('category', 'company').annotate(
            linked_count=Count('mappings', filter=Q(mappings__status='approved')),
            combo_component_count=Count('combo_components'),
        ).order_by('brand', 'name')
        direct_list = []
        for p in direct_products:
            direct_list.append({
                'product': p,
                'linked': p.linked_count,
                'is_combo': p.is_combo,
                'component_count': p.combo_component_count,
            })

        total_count = sum(s['count'] for s in subs) + len(direct_list)
        cat_tree.append({
            'category': cat,
            'subcategories': subs,
            'direct_products': direct_list,
            'total_count': total_count,
        })

    total_products = tenant_products.count()
    total_categories = Category.objects.filter(is_active=True).count()
    total_combos = tenant_products.filter(is_combo=True).count()

    combo_products = tenant_products.filter(
        is_combo=True,
    ).prefetch_related('combo_components__component_product__category')
    combo_data = {}
    for cp in combo_products:
        combo_data[str(cp.id)] = {
            'name': cp.name,
            'components': [
                {
                    'id': str(c.id),
                    'name': c.component_product.name,
                    'brand': c.component_product.brand,
                    'category': c.component_product.category.name if c.component_product.category else '',
                    'unit': c.component_product.display_unit,
                    'quantity': float(c.quantity),
                    'revenue_split_pct': float(c.revenue_split_pct),
                }
                for c in cp.combo_components.all()
            ],
        }

    all_categories = Category.objects.filter(is_active=True).order_by('path')

    all_companies = Company.objects.filter(
        is_active=True
    ).annotate(
        product_count=Count('products', filter=Q(products__is_active=True))
    ).order_by('name')
    total_companies = all_companies.count()

    return {
        'cat_tree': cat_tree,
        'total_master_products': total_products,
        'total_categories': total_categories,
        'total_combos': total_combos,
        'combo_data': combo_data,
        'all_categories': all_categories,
        'all_companies': all_companies,
        'total_companies': total_companies,
        'unit_choices': MasterProduct._meta.get_field('unit_measure').choices,
    }


class ProductMappingView(LoginRequiredMixin, TemplateView):
    #Product mapping grouped by data source.
    #Shows coverage cards per source, unmapped rules with suggestions,
    #and inline approve/reject/manual-map actions.
    template_name = 'mapping/products.html'

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        user = self.request.user
        is_privileged = user.is_internal or user.role in ('superadmin', 'delivery')
        active_tenant = _resolve_tenant_from_slug(self.request, self.kwargs['tenant_slug'])

        # Privileged users see sources from ALL tenants; others only their own
        if is_privileged:
            sources = DataSource.objects.filter(
                is_active = True,
            ).select_related('tenant').order_by('tenant__name', 'name')
        else:
            sources = DataSource.objects.filter(
                is_active = True, tenant = active_tenant,
            ).select_related('tenant').order_by('name')

        #Gather per-tenant mapping stats (rules are tenant-scoped)
        tenant_stats = {}
        for source in sources:
            tid = source.tenant_id
            if tid not in tenant_stats:
                rules = MappingRule.objects.filter(tenant_id = tid)
                mapped = rules.filter(
                    status = 'approved', master_product__isnull = False
                ).count()
                unmapped = rules.filter(
                    Q(master_product__isnull = True) | Q(status = 'pending')
                ).count()
                total = mapped + unmapped
                tenant_stats[tid] = {
                    'mapped': mapped,
                    'unmapped': unmapped,
                    'total': total,
                    'pct': round(mapped * 100 / max(total, 1)),
                }

        source_groups = []
        total_mapped = 0
        total_unmapped = 0
        seen_tenants = set()

        for source in sources:
            tid = source.tenant_id
            stats = tenant_stats[tid]

            #Only count per-tenant stats once for totals
            if tid not in seen_tenants:
                total_mapped += stats['mapped']
                total_unmapped += stats['unmapped']
                seen_tenants.add(tid)

            source_groups.append({
                'source': source,
                'mapped_count': stats['mapped'],
                'unmapped_count': stats['unmapped'],
                'total_count': stats['total'],
                'coverage_pct': stats['pct'],
            })

        #Get unmapped rules with best suggestion for the detail table (paginated)
        unmapped_rules_qs = (
            MappingRule.objects.filter(
                Q(master_product__isnull = True) | Q(status = 'pending'),
                tenant = active_tenant,
            )
            .select_related('tenant')
            .order_by('raw_name')
        )

        paginator = Paginator(unmapped_rules_qs, 50)
        page = self.request.GET.get('page')
        page_obj = paginator.get_page(page)

        # Batch-fetch best suggestions for all rules on this page (avoids N+1)
        rule_keys = [(r.raw_name, r.tenant_id) for r in page_obj]
        all_suggestions = (
            MappingSuggestion.objects.filter(
                status = 'pending',
                raw_name__in = [k[0] for k in rule_keys],
                tenant_id__in = {k[1] for k in rule_keys},
            ).select_related('suggested_product').order_by('-confidence')
        )
        suggestion_map = {}
        for s in all_suggestions:
            key = (s.raw_name, s.tenant_id)
            if key not in suggestion_map:
                suggestion_map[key] = s

        rules_with_suggestions = []
        for rule in page_obj:
            suggestion = suggestion_map.get((rule.raw_name, rule.tenant_id))
            rules_with_suggestions.append({
                'rule': rule,
                'suggestion': suggestion,
            })

        #Pending suggestion count
        pending_suggestions = MappingSuggestion.objects.filter(
            tenant = active_tenant, status = 'pending'
        ).count()

        # Master list context (cat tree, companies, combos, etc.)
        master_ctx = _build_master_list_context(active_tenant)

        # ── All mapped locations for the Locations tab / map ──
        all_locations = MappedLocation.objects.filter(
            tenant = active_tenant, is_active = True,
        ).select_related('tenant').annotate(
            alias_count = Count('aliases'),
        ).order_by('name')

        locations_json = [
            {
                'id': str(loc.id),
                'name': loc.name,
                'type': loc.get_location_type_display(),
                'type_raw': loc.location_type,
                'tenant': loc.tenant.name,
                'tenant_id': str(loc.tenant_id),
                'address': ', '.join(filter(None, [
                    loc.street_address, loc.suburb, loc.city, loc.province,
                ])),
                'city': loc.city,
                'province': loc.province,
                'country': loc.country,
                'lat': float(loc.latitude) if loc.latitude else None,
                'lng': float(loc.longitude) if loc.longitude else None,
                'short_code': loc.short_code,
                'linked': loc.alias_count,
            }
            for loc in all_locations
        ]

        # Tenant list for privileged users -> annotate with source count
        all_tenants = []
        if is_privileged:
            all_tenants = Tenant.objects.filter(
                is_active=True,
            ).annotate(
                source_count=Count('data_sources', filter=Q(data_sources__is_active=True)),
            ).order_by('name')

        tenant_slug = active_tenant.slug

        ctx.update({
            'source_groups': source_groups,
            'total_mapped': total_mapped,
            'total_unmapped': total_unmapped,
            'total_rules': total_mapped + total_unmapped,
            'rules_with_suggestions': rules_with_suggestions,
            'page_obj': page_obj,
            'pending_suggestions': pending_suggestions,
            'all_locations': all_locations,
            'locations_json': locations_json,
            'total_locations': all_locations.count(),
            'active_tenant': active_tenant,
            'tenant_slug': tenant_slug,
            'all_tenants': all_tenants,
        })
        ctx.update(master_ctx)
        return ctx


class ApproveSuggestionView(LoginRequiredMixin, View):
    #Approve a mapping suggestion.
    #Updates suggestion status, creates/updates the MappingRule,
    #and updates session stats.

    def post(self, request, tenant_slug, suggestion_id):
        tenant = _resolve_tenant_from_slug(request, tenant_slug)
        suggestion = get_object_or_404(MappingSuggestion, id = suggestion_id, tenant = tenant)

        suggestion.status = 'accepted'
        suggestion.reviewed_by = request.user
        suggestion.reviewed_at = timezone.now()
        suggestion.save()

        #Update or create the mapping rule
        rule, _ = MappingRule.objects.get_or_create(
            tenant = tenant,
            raw_name = suggestion.raw_name,
        )
        rule.master_product = suggestion.suggested_product
        rule.confidence = suggestion.confidence
        rule.status = 'approved'
        rule.approved_by = request.user
        rule.approved_at = timezone.now()
        rule.save()

        #Update session stats
        MappingSession.objects.filter(
            tenant = tenant,
            user = request.user,
            ended_at__isnull = True,
        ).update(
            approved_count = F('approved_count') + 1,
            reviewed_count = F('reviewed_count') + 1,
        )

        if request.headers.get('HX-Request'):
            return JsonResponse({
                'status': 'approved',
                'raw_name': suggestion.raw_name,
                'product': str(suggestion.suggested_product),
            })
        return redirect('mapping:products', tenant_slug=tenant_slug)


class RejectSuggestionView(LoginRequiredMixin, View):
    #Reject a mapping suggestion.

    def post(self, request, tenant_slug, suggestion_id):
        tenant = _resolve_tenant_from_slug(request, tenant_slug)
        suggestion = get_object_or_404(MappingSuggestion, id = suggestion_id, tenant = tenant)

        suggestion.status = 'rejected'
        suggestion.reviewed_by = request.user
        suggestion.reviewed_at = timezone.now()
        suggestion.save()

        MappingSession.objects.filter(
            tenant = suggestion.tenant,
            user = request.user,
            ended_at__isnull = True,
        ).update(
            rejected_count = F('rejected_count') + 1,
            reviewed_count = F('reviewed_count') + 1,
        )

        if request.headers.get('HX-Request'):
            return JsonResponse({
                'status': 'rejected',
                'raw_name': suggestion.raw_name,
            })
        return redirect('mapping:products', tenant_slug=tenant_slug)


class ManualMapView(LoginRequiredMixin, View):
    #Manually map a raw name to a master product.
    #For items where there's no auto-suggestion, the user searches
    #the master catalog and picks one.

    def post(self, request, tenant_slug):
        tenant_id = request.POST.get('tenant_id')
        raw_name = request.POST.get('raw_name')
        product_id = request.POST.get('product_id')
        tenant, err = _get_authorized_tenant(request.user, tenant_id)
        if err:
            return err
        product = get_object_or_404(MasterProduct, id = product_id, tenant = tenant)

        rule, _ = MappingRule.objects.get_or_create(
            tenant = tenant,
            raw_name = raw_name,
        )
        rule.master_product = product
        rule.mapping_type = 'single'
        rule.exclusion_reason = ''
        rule.confidence = 1.0
        rule.status = 'approved'
        rule.approved_by = request.user
        rule.approved_at = timezone.now()
        rule.save()

        #Update session stats
        MappingSession.objects.filter(
            tenant = tenant,
            user = request.user,
            ended_at__isnull = True,
        ).update(
            created_count = F('created_count') + 1,
            reviewed_count = F('reviewed_count') + 1,
        )

        if request.headers.get('HX-Request'):
            return JsonResponse({
                'status': 'mapped',
                'raw_name': raw_name,
                'product': str(product),
            })
        return redirect('mapping:products', tenant_slug=tenant_slug)


class MasterProductSearchView(LoginRequiredMixin, View):
    #Search the master product catalog (scoped to active tenant).
    #Returns matching products as JSON for the manual mapping modal.

    def get(self, request, tenant_slug):
        q = request.GET.get('q', '').strip()
        if len(q) < 2:
            return JsonResponse({'results': []})

        tenant = _resolve_tenant_from_slug(request, tenant_slug)
        products = MasterProduct.objects.filter(
            Q(name__icontains = q) |
            Q(brand__icontains = q) |
            Q(barcode__icontains = q) |
            Q(company__name__icontains = q),
            tenant = tenant,
            is_active = True,
        ).select_related('category', 'company')[:15]

        return JsonResponse({
            'results': [
                {
                    'id': str(p.id),
                    'name': p.name,
                    'brand': p.brand,
                    'company': p.company.name if p.company else '',
                    'category': str(p.category.name) if p.category else '',
                    'unit': p.display_unit,
                    'barcode': p.barcode or '',
                    'sku': p.sku or '',
                    'pack_size': p.pack_size or '',
                    'is_combo': p.is_combo,
                }
                for p in products
            ]
        })


class ApproveMappingHTMX(LoginRequiredMixin, View):
    #HTMX endpoint: approve a mapping rule directly.
    #Returns an updated table row as an HTML fragment.

    def post(self, request, tenant_slug, rule_id):
        tenant = _resolve_tenant_from_slug(request, tenant_slug)
        rule = get_object_or_404(MappingRule, id = rule_id, tenant = tenant)

        rule.status = 'approved'
        rule.approved_by = request.user
        rule.approved_at = timezone.now()
        rule.save()

        AuditLog.objects.create(
            user = request.user,
            tenant = tenant,
            action = 'approve_mapping',
            resource = f'rule:{rule.id}',
            details = {'raw_name': rule.raw_name, 'product': str(rule.master_product)},
        )

        return render(request, 'mapping/_product_row.html', {'rule': rule})


class RejectMappingHTMX(LoginRequiredMixin, View):
    #HTMX endpoint: reject a mapping rule.
    #Returns a fade-out row fragment.

    def post(self, request, tenant_slug, rule_id):
        tenant = _resolve_tenant_from_slug(request, tenant_slug)
        rule = get_object_or_404(MappingRule, id = rule_id, tenant = tenant)

        rule.status = 'rejected'
        rule.save()

        AuditLog.objects.create(
            user = request.user,
            tenant = rule.tenant,
            action = 'reject_mapping',
            resource = f'rule:{rule.id}',
            details = {'raw_name': rule.raw_name},
        )

        return HttpResponse(
            f'<tr id="rule-{rule.id}" class="fade-out">'
            f'<td colspan="7" style="text-align:center;color:var(--danger);font-size:.78rem;">'
            f'Rejected: {escape(rule.raw_name)}</td></tr>'
        )


@login_required
@require_POST
@transaction.atomic
def create_master_product(request, tenant_slug):
    """Create a new master product (and optionally a category) for the active tenant."""
    from decimal import Decimal, InvalidOperation

    tenant = _resolve_tenant_from_slug(request, tenant_slug)

    name = request.POST.get('name', '').strip()
    brand = request.POST.get('brand', '').strip()
    company_id = request.POST.get('company_id', '').strip()
    new_company_name = request.POST.get('new_company_name', '').strip()
    new_company_desc = request.POST.get('new_company_desc', '').strip()
    category_id = request.POST.get('category_id', '').strip()
    new_category = request.POST.get('new_category', '').strip()
    parent_category_id = request.POST.get('parent_category_id', '').strip()
    unit_size = request.POST.get('unit_size', '').strip()
    unit_measure = request.POST.get('unit_measure', 'unit').strip()
    pack_size = request.POST.get('pack_size', '1').strip()
    barcode = request.POST.get('barcode', '').strip()
    sku = request.POST.get('sku', '').strip()
    short_name = request.POST.get('short_name', '').strip()
    is_combo = request.POST.get('is_combo') == 'on'
    components_json = request.POST.get('components', '').strip()

    errors = []
    if not name:
        errors.append('Product name is required.')

    # Resolve category -> create new if specified
    category = None
    if new_category:
        parent = None
        if parent_category_id:
            parent = Category.objects.filter(id = parent_category_id).first()
        slug = slugify(new_category)
        if Category.objects.filter(slug = slug).exists():
            slug = slug + '-' + _uuid.uuid4().hex[:6]
        category = Category.objects.create(
            name = new_category,
            slug = slug,
            parent = parent,
            path = (parent.path + '.' + slug) if parent else slug,
            depth = (parent.depth + 1) if parent else 0,
        )
        log_action('product_created', request = request, target = category, details = {
            'type': 'category',
            'name': category.name,
            'parent': parent.name if parent else None,
        })
    elif category_id:
        category = Category.objects.filter(id = category_id).first()

    if not category and not new_category:
        errors.append('Category is required.')

    # Resolve company -> create new if specified
    company = None
    if new_company_name:
        slug = slugify(new_company_name)
        if Company.objects.filter(slug = slug).exists():
            slug = slug + '-' + _uuid.uuid4().hex[:6]
        company = Company.objects.create(
            name = new_company_name,
            slug = slug,
            description = new_company_desc,
        )
        log_action('company_created', request = request, target = company, details = {
            'type': 'company', 'name': company.name,
        })
    elif company_id:
        company = Company.objects.filter(id = company_id).first()

    if errors:
        if request.headers.get('HX-Request') or request.headers.get('Accept') == 'application/json':
            return JsonResponse({'errors': errors}, status = 400)
        return redirect('mapping:products', tenant_slug=tenant_slug)

    # Parse numeric fields safely
    try:
        unit_size_val = Decimal(unit_size) if unit_size else Decimal('0')
    except InvalidOperation:
        unit_size_val = Decimal('0')
    try:
        pack_size_val = int(pack_size) if pack_size else 1
    except ValueError:
        pack_size_val = 1

    # Handle image upload
    image_file = request.FILES.get('image')

    product = MasterProduct.objects.create(
        tenant = tenant,
        name = name,
        short_name = short_name or name[:100],
        brand = brand,
        company = company,
        category = category,
        unit_size = unit_size_val,
        unit_measure = unit_measure,
        pack_size = pack_size_val,
        barcode = barcode,
        sku = sku,
        image = image_file,
        is_combo = is_combo,
    )

    # Create combo components if this is a combo product
    component_count = 0
    if is_combo and components_json:
        import json as _json
        try:
            comp_list = _json.loads(components_json)
        except (ValueError, TypeError):
            comp_list = []
        for comp in comp_list:
            comp_prod = MasterProduct.objects.filter(id = comp.get('component_product_id'), tenant = tenant).first()
            if comp_prod and str(comp_prod.id) != str(product.id):
                try:
                    qty = Decimal(str(comp.get('quantity', 1)))
                except InvalidOperation:
                    qty = Decimal('1')
                try:
                    split = Decimal(str(comp.get('revenue_split_pct', 0)))
                except InvalidOperation:
                    split = Decimal('0')
                ComboComponent.objects.create(
                    combo_product = product,
                    component_product = comp_prod,
                    quantity = qty,
                    revenue_split_pct = split,
                )
                component_count += 1

    log_action('product_created', request = request, target = product, details = {
        'name': product.name,
        'brand': product.brand,
        'category': category.name if category else '',
        'unit': product.display_unit,
        'barcode': barcode,
        'is_combo': is_combo,
        'components': component_count,
    })

    if request.headers.get('HX-Request') or request.headers.get('Accept') == 'application/json':
        return JsonResponse({
            'status': 'created',
            'id': str(product.id),
            'name': product.name,
            'brand': product.brand,
            'category': category.name if category else '',
        })
    return redirect('mapping:products', tenant_slug=tenant_slug)


@login_required
def get_product_detail(request, tenant_slug, product_id):
    """Return a master product's full details as JSON for the edit modal."""
    tenant = _resolve_tenant_from_slug(request, tenant_slug)
    product = get_object_or_404(
        MasterProduct.objects.select_related('company', 'category'),
        id = product_id, tenant = tenant,
    )
    components = ComboComponent.objects.filter(
        combo_product = product,
    ).select_related('component_product', 'component_product__category')

    return JsonResponse({
        'id': str(product.id),
        'name': product.name,
        'short_name': product.short_name,
        'brand': product.brand,
        'company_id': str(product.company_id) if product.company_id else '',
        'company_name': product.company.name if product.company else '',
        'category_id': str(product.category_id) if product.category_id else '',
        'category_name': product.category.name if product.category else '',
        'unit_size': float(product.unit_size),
        'unit_measure': product.unit_measure,
        'pack_size': product.pack_size,
        'barcode': product.barcode,
        'sku': product.sku,
        'is_combo': product.is_combo,
        'image_url': product.image_url or '',
        'components': [
            {
                'id': str(c.id),
                'component_product_id': str(c.component_product.id),
                'component_name': c.component_product.name,
                'component_brand': c.component_product.brand,
                'quantity': float(c.quantity),
                'revenue_split_pct': float(c.revenue_split_pct),
            }
            for c in components
        ],
        'total_split': float(sum(c.revenue_split_pct for c in components)),
    })


@login_required
@require_POST
def update_master_product(request, tenant_slug, product_id):
    """Update an existing master product."""
    from decimal import Decimal, InvalidOperation

    tenant = _resolve_tenant_from_slug(request, tenant_slug)
    product = get_object_or_404(MasterProduct, id = product_id, tenant = tenant)

    name = request.POST.get('name', '').strip()
    brand = request.POST.get('brand', '').strip()
    company_id = request.POST.get('company_id', '').strip()
    category_id = request.POST.get('category_id', '').strip()
    unit_size = request.POST.get('unit_size', '').strip()
    unit_measure = request.POST.get('unit_measure', '').strip()
    pack_size = request.POST.get('pack_size', '').strip()
    barcode = request.POST.get('barcode', '').strip()
    sku = request.POST.get('sku', '').strip()
    short_name = request.POST.get('short_name', '').strip()
    is_combo = request.POST.get('is_combo') == 'on'

    errors = []
    if not name:
        errors.append('Product name is required.')

    category = None
    if category_id:
        category = Category.objects.filter(id = category_id).first()
    if not category:
        errors.append('Category is required.')

    company = None
    if company_id:
        company = Company.objects.filter(id = company_id).first()

    if errors:
        return JsonResponse({'errors': errors}, status = 400)

    try:
        unit_size_val = Decimal(unit_size) if unit_size else product.unit_size
    except InvalidOperation:
        unit_size_val = product.unit_size
    try:
        pack_size_val = int(pack_size) if pack_size else product.pack_size
    except ValueError:
        pack_size_val = product.pack_size

    product.name = name
    product.short_name = short_name or name[:100]
    product.brand = brand
    product.company = company
    product.category = category
    product.unit_size = unit_size_val
    product.unit_measure = unit_measure or product.unit_measure
    product.pack_size = pack_size_val
    product.barcode = barcode
    product.sku = sku
    product.is_combo = is_combo

    image_file = request.FILES.get('image')
    if image_file:
        product.image = image_file

    product.save()

    log_action('product_updated', request = request, target = product, details = {
        'name': product.name,
        'brand': product.brand,
        'category': category.name if category else '',
        'is_combo': is_combo,
    })

    return JsonResponse({
        'status': 'updated',
        'id': str(product.id),
        'name': product.name,
        'brand': product.brand,
        'category': category.name if category else '',
    })


@login_required
@require_POST
def create_category(request, tenant_slug):
    """Create a new category."""
    if not request.user.is_internal:
        raise PermissionDenied

    name = request.POST.get('name', '').strip()
    parent_id = request.POST.get('parent_id', '').strip()

    if not name:
        if request.headers.get('Accept') == 'application/json':
            return JsonResponse({'errors': ['Category name is required.']}, status = 400)
        return redirect('mapping:products', tenant_slug=tenant_slug)

    parent = None
    if parent_id:
        parent = Category.objects.filter(id = parent_id).first()

    slug = slugify(name)
    if Category.objects.filter(slug = slug).exists():
        slug = slug + '-' + _uuid.uuid4().hex[:6]

    category = Category.objects.create(
        name = name,
        slug = slug,
        parent = parent,
        path = (parent.path + '.' + slug) if parent else slug,
        depth = (parent.depth + 1) if parent else 0,
    )

    log_action('product_created', request = request, target = category, details = {
        'type': 'category',
        'name': category.name,
        'parent': parent.name if parent else None,
    })

    if request.headers.get('Accept') == 'application/json':
        return JsonResponse({
            'status': 'created',
            'id': str(category.id),
            'name': category.name,
        })
    return redirect('mapping:products', tenant_slug=tenant_slug)


# ─────────────────────────────────────────────────────────────
# Source Detail -> drill into a single data source's raw items
# ─────────────────────────────────────────────────────────────

class SourceDetailView(LoginRequiredMixin, TemplateView):
    """Drill into a data source: see every raw product/location name,
    mapping status, and map items inline."""
    template_name = 'mapping/source_detail.html'

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        url_tenant = _resolve_tenant_from_slug(self.request, self.kwargs['tenant_slug'])
        source = get_object_or_404(
            DataSource.objects.select_related('tenant'),
            id = self.kwargs['source_id'],
            tenant = url_tenant,
        )
        tenant = source.tenant

        # Available months from import jobs
        months = list(
            ImportJob.objects.filter(data_source = source)
            .exclude(status = 'failed')
            .annotate(month = TruncMonth('created_at'))
            .values_list('month', flat = True)
            .distinct()
            .order_by('-month')
        )

        selected_month = self.request.GET.get('month', '')

        # Base queryset of raw records for this source
        raw_qs = RawRecord.objects.filter(
            import_job__data_source = source,
            is_valid = True,
        )
        if selected_month:
            try:
                y, m = selected_month.split('-')
                raw_qs = raw_qs.filter(
                    import_job__created_at__year = int(y),
                    import_job__created_at__month = int(m),
                )
            except (ValueError, IndexError):
                pass

        # ── Unique product names with counts ──
        product_agg = list(
            raw_qs
            .annotate(raw_product = KeyTextTransform('product_raw', 'data'))
            .values('raw_product')
            .annotate(cnt = Count('id'))
            .order_by('-cnt')
        )

        mapping_rules = {
            r.raw_name: r
            for r in MappingRule.objects.filter(tenant = tenant)
                .select_related('master_product', 'master_product__category')
        }

        # Revenue per raw product from StagingRecord
        from apps.pipeline.models import StagingRecord
        revenue_qs = (
            StagingRecord.objects.filter(import_job__data_source = source)
            .values('raw_product_name')
            .annotate(total_rev = Sum('revenue'))
        )
        revenue_lookup = {r['raw_product_name']: r['total_rev'] or 0 for r in revenue_qs}

        all_products = []
        mapped_prod = 0
        skipped_prod = 0
        for row in product_agg:
            name = (row['raw_product'] or '').strip()
            if not name:
                continue
            rule = mapping_rules.get(name)
            is_mapped = bool(rule and rule.master_product and rule.status == 'approved'
                             and rule.mapping_type != 'exclude')
            is_skipped = bool(rule and rule.mapping_type == 'exclude')
            if is_mapped:
                mapped_prod += 1
            if is_skipped:
                skipped_prod += 1
            all_products.append({
                'raw_name': name,
                'count': row['cnt'],
                'revenue': revenue_lookup.get(name, 0),
                'rule': rule,
                'is_mapped': is_mapped,
                'is_skipped': is_skipped,
            })

        # Server-side sub-filter for pagination
        prod_filter = self.request.GET.get('pf', 'all')
        if prod_filter == 'mapped':
            products = [p for p in all_products if p['is_mapped']]
        elif prod_filter == 'unmapped':
            products = [p for p in all_products if not p['is_mapped'] and not p['is_skipped']]
        elif prod_filter == 'skipped':
            products = [p for p in all_products if p['is_skipped']]
        else:
            products = all_products

        prod_page = Paginator(products, 50).get_page(self.request.GET.get('pp', 1))

        # ── Unique location names with counts ──
        location_agg = list(
            raw_qs
            .annotate(raw_location = KeyTextTransform('location_name', 'data'))
            .values('raw_location')
            .annotate(cnt = Count('id'))
            .order_by('-cnt')
        )

        aliases = {
            a.raw_name: a
            for a in LocationAlias.objects.filter(tenant = tenant)
                .select_related('location')
        }

        locations = []
        mapped_loc = 0
        for row in location_agg:
            name = (row['raw_location'] or '').strip()
            if not name:
                continue
            alias = aliases.get(name)
            is_mapped = alias is not None
            if is_mapped:
                mapped_loc += 1
            locations.append({
                'raw_name': name,
                'count': row['cnt'],
                'alias': alias,
                'is_mapped': is_mapped,
            })

        total_prod = len(all_products)
        total_loc = len(locations)

        loc_page = Paginator(locations, 50).get_page(self.request.GET.get('lp', 1))

        # Master locations for the create-location modal
        master_locations = MappedLocation.objects.filter(
            tenant = tenant, is_active = True,
        ).order_by('name')

        loc_type_choices = MappedLocation._meta.get_field('location_type').choices

        # Master list context (cat tree, companies, combos, etc.)
        master_ctx = _build_master_list_context(tenant)

        ctx.update({
            'source': source,
            'tenant': tenant,
            'tenant_slug': tenant.slug,
            'months': months,
            'selected_month': selected_month,
            'products': prod_page,
            'prod_page': prod_page,
            'prod_filter': prod_filter,
            'locations': loc_page,
            'loc_page': loc_page,
            'total_products': total_prod,
            'total_locations': total_loc,
            'mapped_products': mapped_prod,
            'skipped_products': skipped_prod,
            'unmapped_products': total_prod - mapped_prod - skipped_prod,
            'mapped_locations': mapped_loc,
            'unmapped_locations': total_loc - mapped_loc,
            'product_pct': round(mapped_prod * 100 / max(total_prod, 1)),
            'location_pct': round(mapped_loc * 100 / max(total_loc, 1)),
            'master_locations': master_locations,
            'loc_type_choices': loc_type_choices,
        })
        ctx.update(master_ctx)
        return ctx


class SkipProductView(LoginRequiredMixin, View):
    """Mark a raw product name as excluded/skipped."""

    def post(self, request, tenant_slug):
        tenant = _resolve_tenant_from_slug(request, tenant_slug)
        raw_name = request.POST.get('raw_name', '').strip()
        reason = request.POST.get('reason', 'other')
        rule, _ = MappingRule.objects.get_or_create(tenant = tenant, raw_name = raw_name)
        rule.mapping_type = 'exclude'
        rule.exclusion_reason = reason
        rule.status = 'approved'
        rule.approved_by = request.user
        rule.approved_at = timezone.now()
        rule.save()
        log_action('mapping_skip', request = request, tenant = tenant, details = {
            'raw_name': raw_name, 'reason': reason,
        })
        return JsonResponse({'status': 'skipped', 'raw_name': raw_name})


class UnskipProductView(LoginRequiredMixin, View):
    """Revert a skipped product back to pending."""

    def post(self, request, tenant_slug):
        tenant = _resolve_tenant_from_slug(request, tenant_slug)
        raw_name = request.POST.get('raw_name', '').strip()
        rule = MappingRule.objects.filter(tenant = tenant, raw_name = raw_name).first()
        if rule:
            rule.mapping_type = 'single'
            rule.exclusion_reason = ''
            rule.master_product = None
            rule.status = 'pending'
            rule.confidence = 0.0
            rule.save()
        return JsonResponse({'status': 'unskipped', 'raw_name': raw_name})


# ─────────────────────────────────────────────────────────────
# Location management -> create + map + search
# ─────────────────────────────────────────────────────────────

@login_required
@require_POST
def create_location(request, tenant_slug):
    """Create a new MappedLocation with address + coordinates."""
    from decimal import Decimal, InvalidOperation

    tenant_id = request.POST.get('tenant_id', '').strip()
    name = request.POST.get('name', '').strip()
    short_code = request.POST.get('short_code', '').strip()
    location_type = request.POST.get('location_type', 'other').strip()
    street_address = request.POST.get('street_address', '').strip()
    suburb = request.POST.get('suburb', '').strip()
    city = request.POST.get('city', '').strip()
    province = request.POST.get('province', '').strip()
    postal_code = request.POST.get('postal_code', '').strip()
    country = request.POST.get('country', 'ZA').strip()
    latitude = request.POST.get('latitude', '').strip()
    longitude = request.POST.get('longitude', '').strip()
    region = request.POST.get('region', '').strip()
    cluster = request.POST.get('cluster', '').strip()

    if not name:
        return JsonResponse({'errors': ['Location name is required.']}, status = 400)

    tenant, err = _get_authorized_tenant(request.user, tenant_id)
    if err:
        return err

    lat_val = lng_val = None
    if latitude:
        try:
            lat_val = Decimal(latitude)
        except InvalidOperation:
            pass
    if longitude:
        try:
            lng_val = Decimal(longitude)
        except InvalidOperation:
            pass

    location = MappedLocation.objects.create(
        tenant = tenant,
        name = name,
        short_code = short_code,
        location_type = location_type,
        street_address = street_address,
        suburb = suburb,
        city = city,
        province = province,
        postal_code = postal_code,
        country = country,
        latitude = lat_val,
        longitude = lng_val,
        region = region,
        cluster = cluster,
    )

    log_action('location_created', request = request, tenant = tenant,
               target = location, details = {
        'name': location.name,
        'type': location.location_type,
        'city': city,
        'province': province,
        'coordinates': f'{lat_val},{lng_val}' if lat_val and lng_val else '',
    })

    return JsonResponse({
        'status': 'created',
        'id': str(location.id),
        'name': location.name,
        'city': location.city,
        'province': location.province,
    })


@login_required
@require_POST
def map_location(request, tenant_slug):
    """Map a raw location name to a MappedLocation."""

    tenant_id = request.POST.get('tenant_id', '').strip()
    raw_name = request.POST.get('raw_name', '').strip()
    location_id = request.POST.get('location_id', '').strip()
    source_id = request.POST.get('source_id', '').strip()

    tenant, err = _get_authorized_tenant(request.user, tenant_id)
    if err:
        return err
    location = get_object_or_404(MappedLocation, id = location_id)

    # Verify the location belongs to the same tenant
    if location.tenant != tenant:
        return JsonResponse({'error': 'Location not found'}, status=404)

    source = DataSource.objects.filter(id = source_id).first() if source_id else None

    alias, created = LocationAlias.objects.update_or_create(
        tenant = tenant,
        raw_name = raw_name,
        data_source = source,
        defaults = {
            'location': location,
            'is_auto': False,
            'confidence': 1.0,
        },
    )

    log_action('location_mapped', request = request, tenant = tenant,
               target = location, details = {
        'raw_name': raw_name,
        'location_name': location.name,
        'source': source.name if source else 'all',
    })

    return JsonResponse({
        'status': 'mapped',
        'raw_name': raw_name,
        'location': location.name,
    })


class SearchLocationsView(LoginRequiredMixin, View):
    """Search mapped locations for manual-map modal."""

    def get(self, request, tenant_slug):
        q = request.GET.get('q', '').strip()
        if len(q) < 2:
            return JsonResponse({'results': []})

        tenant = _resolve_tenant_from_slug(request, tenant_slug)
        qs = MappedLocation.objects.filter(
            Q(name__icontains = q) |
            Q(city__icontains = q) |
            Q(suburb__icontains = q) |
            Q(short_code__icontains = q),
            tenant = tenant,
            is_active = True,
        )

        return JsonResponse({
            'results': [
                {
                    'id': str(loc.id),
                    'name': loc.name,
                    'type': loc.get_location_type_display(),
                    'city': loc.city,
                    'province': loc.province,
                    'address': ', '.join(filter(None, [
                        loc.street_address, loc.suburb, loc.city,
                    ])),
                }
                for loc in qs[:10]
            ]
        })


# ─────────────────────────────────────────────────────────────
# Combo component management
# ─────────────────────────────────────────────────────────────

@login_required
def get_combo_components(request, tenant_slug, product_id):
    """Return combo components as JSON for inline expand / editor."""
    tenant = _resolve_tenant_from_slug(request, tenant_slug)
    product = get_object_or_404(MasterProduct, id = product_id, tenant = tenant)
    components = ComboComponent.objects.filter(
        combo_product = product,
    ).select_related('component_product', 'component_product__category')

    return JsonResponse({
        'product_id': str(product.id),
        'product_name': product.name,
        'is_combo': product.is_combo,
        'components': [
            {
                'id': str(c.id),
                'component_product_id': str(c.component_product.id),
                'component_name': c.component_product.name,
                'component_brand': c.component_product.brand,
                'component_category': c.component_product.category.name if c.component_product.category else '',
                'component_unit': c.component_product.display_unit,
                'quantity': float(c.quantity),
                'revenue_split_pct': float(c.revenue_split_pct),
            }
            for c in components
        ],
        'total_split': float(sum(c.revenue_split_pct for c in components)),
    })


@login_required
@require_POST
def add_combo_component(request, tenant_slug, product_id):
    """Add or update a component on a combo product."""
    from decimal import Decimal, InvalidOperation

    tenant = _resolve_tenant_from_slug(request, tenant_slug)
    product = get_object_or_404(MasterProduct, id = product_id, tenant = tenant, is_combo = True)
    component_product_id = request.POST.get('component_product_id', '').strip()
    quantity = request.POST.get('quantity', '1').strip()
    revenue_split_pct = request.POST.get('revenue_split_pct', '0').strip()

    component_product = get_object_or_404(MasterProduct, id = component_product_id, tenant = tenant)

    if str(component_product.id) == str(product.id):
        return JsonResponse({'errors': ['A combo cannot contain itself.']}, status = 400)

    try:
        qty_val = Decimal(quantity) if quantity else Decimal('1')
    except InvalidOperation:
        qty_val = Decimal('1')
    try:
        split_val = Decimal(revenue_split_pct) if revenue_split_pct else Decimal('0')
    except InvalidOperation:
        split_val = Decimal('0')

    comp, created = ComboComponent.objects.update_or_create(
        combo_product = product,
        component_product = component_product,
        defaults = {
            'quantity': qty_val,
            'revenue_split_pct': split_val,
        },
    )

    log_action('product_updated', request = request, target = product, details = {
        'action': 'combo_component_added',
        'component': component_product.name,
        'quantity': float(qty_val),
        'revenue_split_pct': float(split_val),
    })

    return JsonResponse({
        'status': 'added',
        'id': str(comp.id),
        'component_name': component_product.name,
        'quantity': float(qty_val),
        'revenue_split_pct': float(split_val),
    })


@login_required
@require_POST
def remove_combo_component(request, tenant_slug, product_id):
    """Remove a component from a combo product."""
    tenant = _resolve_tenant_from_slug(request, tenant_slug)
    product = get_object_or_404(MasterProduct, id = product_id, tenant = tenant, is_combo = True)
    component_id = request.POST.get('component_id', '').strip()

    comp = get_object_or_404(ComboComponent, id = component_id, combo_product = product)
    component_name = comp.component_product.name
    comp.delete()

    log_action('product_updated', request = request, target = product, details = {
        'action': 'combo_component_removed',
        'component': component_name,
    })

    return JsonResponse({
        'status': 'removed',
        'component_id': component_id,
    })


# ─────────────────────────────────────────────────────────────
# Bulk mapping -> map multiple raw names to same product
# ─────────────────────────────────────────────────────────────

@login_required
@require_POST
@transaction.atomic
def bulk_map(request, tenant_slug):
    """Map multiple raw names to the same master product in one action."""
    import json as _json

    product_id = request.POST.get('product_id', '').strip()
    mapping_type = request.POST.get('mapping_type', 'single').strip()
    items_json = request.POST.get('items', '').strip()

    try:
        items = _json.loads(items_json)
    except (ValueError, TypeError):
        return JsonResponse({'errors': ['Invalid items data.']}, status = 400)

    if not items:
        return JsonResponse({'errors': ['No items selected.']}, status = 400)

    # Collect and validate all tenant IDs upfront
    tenant_ids = {item.get('tenant_id') for item in items if item.get('tenant_id')}
    allowed_tenants = {}
    for tid in tenant_ids:
        tenant, err = _get_authorized_tenant(request.user, tid)
        if err:
            return err
        allowed_tenants[str(tenant.id)] = tenant

    # Verify product belongs to one of the authorized tenants
    product = get_object_or_404(
        MasterProduct, id = product_id,
        tenant__in = [t for t in allowed_tenants.values()],
    )

    mapped_count = 0
    errors = []

    for item in items:
        tenant_id = item.get('tenant_id')
        raw_name = item.get('raw_name')
        if not tenant_id or not raw_name:
            continue

        tenant = allowed_tenants.get(str(tenant_id))
        if not tenant:
            errors.append(f'Tenant not found for: {raw_name}')
            continue

        # Ensure product belongs to this tenant
        if product.tenant_id != tenant.id:
            errors.append(f'Product does not belong to tenant for: {raw_name}')
            continue

        rule, _ = MappingRule.objects.get_or_create(
            tenant = tenant,
            raw_name = raw_name,
        )
        rule.master_product = product
        rule.mapping_type = mapping_type
        rule.confidence = 1.0
        rule.status = 'approved'
        rule.approved_by = request.user
        rule.approved_at = timezone.now()
        rule.save()
        mapped_count += 1

    log_action('mapping_manual', request = request, target = product, details = {
        'action': 'bulk_map',
        'mapped_count': mapped_count,
        'product_name': product.name,
        'mapping_type': mapping_type,
    })

    return JsonResponse({
        'status': 'ok',
        'mapped_count': mapped_count,
        'errors': errors,
        'product_name': product.name,
    })


# ── Company CRUD ──

@login_required
@require_POST
def create_company(request, tenant_slug):
    """Create a new company (brand owner)."""
    if not request.user.is_internal:
        raise PermissionDenied

    name = request.POST.get('name', '').strip()
    description = request.POST.get('description', '').strip()

    if not name:
        return JsonResponse({'errors': ['Company name is required.']}, status = 400)

    slug = slugify(name)
    if Company.objects.filter(slug = slug).exists():
        return JsonResponse({'errors': ['A company with that name already exists.']}, status = 400)

    company = Company.objects.create(
        name = name,
        slug = slug,
        description = description,
    )

    logo = request.FILES.get('logo')
    if logo:
        company.logo = logo
        company.save(update_fields = ['logo'])

    log_action('company_created', request = request, details = {
        'name': company.name,
    })

    return JsonResponse({
        'status': 'created',
        'id': str(company.id),
        'name': company.name,
        'slug': company.slug,
    })


@login_required
@require_POST
def update_company(request, tenant_slug, company_id):
    """Update an existing company."""
    if not request.user.is_internal:
        raise PermissionDenied

    company = get_object_or_404(Company, id = company_id)

    name = request.POST.get('name', '').strip()
    description = request.POST.get('description', '').strip()
    is_active = request.POST.get('is_active', 'true') != 'false'

    if not name:
        return JsonResponse({'errors': ['Company name is required.']}, status = 400)

    new_slug = slugify(name)
    if Company.objects.filter(slug = new_slug).exclude(id = company.id).exists():
        return JsonResponse({'errors': ['A company with that name already exists.']}, status = 400)

    company.name = name
    company.slug = new_slug
    company.description = description
    company.is_active = is_active

    logo = request.FILES.get('logo')
    if logo:
        company.logo = logo

    company.save()

    log_action('company_updated', request = request, details = {
        'name': company.name,
    })

    return JsonResponse({
        'status': 'updated',
        'id': str(company.id),
        'name': company.name,
    })


@login_required
def get_company_detail(request, tenant_slug, company_id):
    """Return company data as JSON for the edit modal."""
    company = get_object_or_404(Company, id = company_id)
    product_count = company.products.filter(is_active = True).count()
    return JsonResponse({
        'id': str(company.id),
        'name': company.name,
        'slug': company.slug,
        'description': company.description,
        'logo_url': company.logo.url if company.logo else '',
        'is_active': company.is_active,
        'product_count': product_count,
    })


@login_required
def list_companies(request, tenant_slug):
    """Return all companies as JSON."""
    companies = Company.objects.annotate(
        product_count = Count('products', filter = Q(products__is_active = True))
    ).order_by('name')

    return JsonResponse({
        'companies': [
            {
                'id': str(c.id),
                'name': c.name,
                'slug': c.slug,
                'description': c.description,
                'logo_url': c.logo_url or '',
                'is_active': c.is_active,
                'product_count': c.product_count,
            }
            for c in companies
        ]
    })


# ─────────────────────────────────────────────────────────────
# Speed Mapper -> keyboard-first triage UI
# ─────────────────────────────────────────────────────────────

def _serialize_rule_with_suggestions(rule):
    """Serialize an unmapped rule + its ML suggestions to JSON-friendly dict."""
    suggestions = list(
        MappingSuggestion.objects.filter(
            tenant = rule.tenant,
            raw_name = rule.raw_name,
            status = 'pending',
        ).select_related(
            'suggested_product',
            'suggested_product__category',
            'suggested_product__company',
        ).order_by('-confidence')[:3]
    )

    return {
        'rule_id': str(rule.id),
        'raw_name': rule.raw_name,
        'tenant_id': str(rule.tenant_id),
        'tenant_name': rule.tenant.name,
        'suggestions': [
            {
                'id': str(s.id),
                'product_id': str(s.suggested_product_id),
                'product_name': s.suggested_product.name,
                'product_brand': s.suggested_product.brand,
                'product_category': s.suggested_product.category.name if s.suggested_product.category else '',
                'product_unit': s.suggested_product.display_unit,
                'product_barcode': s.suggested_product.barcode or '',
                'confidence': round(s.confidence, 3),
                'explanation': s.explanation or '',
            }
            for s in suggestions
        ],
    }


class SpeedMapperView(LoginRequiredMixin, TemplateView):
    """Speed Mapper -> immersive keyboard-first mapping triage."""
    template_name = 'mapping/speed.html'

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        active_tenant = _resolve_tenant_from_slug(self.request, self.kwargs['tenant_slug'])

        # Total counts for progress (scoped to tenant)
        total_rules = MappingRule.objects.filter(
            Q(master_product__isnull = True) | Q(status = 'pending'),
            tenant = active_tenant,
            mapping_type__in = ['single', 'combo'],
        ).count()

        total_mapped = MappingRule.objects.filter(
            tenant = active_tenant,
            status = 'approved',
            master_product__isnull = False,
        ).count()

        # Create / reuse active mapping session
        session = MappingSession.objects.filter(
            user = self.request.user,
            tenant = active_tenant,
            ended_at__isnull = True,
        ).first()

        if not session:
            session = MappingSession.objects.create(
                user = self.request.user,
                tenant = active_tenant,
            )

        # Categories + companies for inline create
        all_categories = Category.objects.filter(
            is_active = True,
        ).order_by('path')

        all_companies = Company.objects.filter(
            is_active = True,
        ).order_by('name')

        ctx.update({
            'total_unmapped': total_rules,
            'total_mapped': total_mapped,
            'total_all': total_rules + total_mapped,
            'session_id': str(session.id) if session else '',
            'all_categories': all_categories,
            'all_companies': all_companies,
            'unit_choices': MasterProduct._meta.get_field('unit_measure').choices,
            'active_tenant': active_tenant,
            'tenant_slug': active_tenant.slug,
        })
        return ctx


@login_required
def speed_next(request, tenant_slug):
    """AJAX: return the next unmapped item + ML suggestions as JSON."""
    tenant = _resolve_tenant_from_slug(request, tenant_slug)
    after = request.GET.get('after', '')

    unmapped_qs = MappingRule.objects.filter(
        Q(master_product__isnull = True) | Q(status = 'pending'),
        tenant = tenant,
        mapping_type__in = ['single', 'combo'],
    ).select_related('tenant').order_by('raw_name')

    # If 'after' is provided, skip past that rule
    if after:
        try:
            anchor = MappingRule.objects.get(id = after)
            unmapped_qs = unmapped_qs.filter(
                Q(raw_name__gt = anchor.raw_name) |
                Q(raw_name = anchor.raw_name, id__gt = anchor.id)
            )
        except MappingRule.DoesNotExist:
            pass

    rule = unmapped_qs.first()
    if not rule:
        return JsonResponse({'done': True, 'item': None})

    # Generate ML suggestions on the fly if none exist yet
    existing = MappingSuggestion.objects.filter(
        tenant = rule.tenant,
        raw_name = rule.raw_name,
        status = 'pending',
    ).exists()

    if not existing and rule.raw_name.strip():
        try:
            from apps.mapping.ml import score_suggestions
            results = score_suggestions(rule.raw_name.strip(), str(rule.tenant_id), top_n=3)
            for result in results:
                if result['confidence'] >= 0.35:
                    MappingSuggestion.objects.update_or_create(
                        tenant = rule.tenant,
                        raw_name = rule.raw_name,
                        suggested_product = result['product'],
                        defaults = {
                            'confidence': result['confidence'],
                            'explanation': result['explanation'],
                            'status': 'pending',
                        },
                    )
        except Exception:
            logger.warning("ML suggestion generation failed for '%s'", rule.raw_name, exc_info=True)

    item = _serialize_rule_with_suggestions(rule)

    # Remaining count
    remaining = unmapped_qs.count()

    return JsonResponse({
        'done': False,
        'item': item,
        'remaining': remaining,
    })


@login_required
@require_POST
@transaction.atomic
def speed_action(request, tenant_slug):
    """AJAX: process a speed mapper action (approve/reject/skip/map/create)."""
    from decimal import Decimal, InvalidOperation

    body = _json.loads(request.body) if request.content_type == 'application/json' else request.POST
    action = body.get('action', '')
    rule_id = body.get('rule_id', '')
    suggestion_id = body.get('suggestion_id', '')
    product_id = body.get('product_id', '')

    rule = get_object_or_404(MappingRule, id = rule_id)
    _check_tenant_obj(request, rule)

    if action == 'approve' and suggestion_id:
        # Approve the top suggestion (scoped to rule's tenant)
        suggestion = get_object_or_404(MappingSuggestion, id = suggestion_id, tenant = rule.tenant)
        suggestion.status = 'accepted'
        suggestion.reviewed_by = request.user
        suggestion.reviewed_at = timezone.now()
        suggestion.save()

        rule.master_product = suggestion.suggested_product
        rule.confidence = suggestion.confidence
        rule.status = 'approved'
        rule.approved_by = request.user
        rule.approved_at = timezone.now()
        rule.save()

        # Update session stats
        MappingSession.objects.filter(
            user = request.user,
            ended_at__isnull = True,
        ).update(
            approved_count = F('approved_count') + 1,
            reviewed_count = F('reviewed_count') + 1,
        )

        return JsonResponse({'status': 'approved', 'raw_name': rule.raw_name})

    elif action == 'reject' and suggestion_id:
        # Reject the suggestion (scoped to rule's tenant)
        suggestion = get_object_or_404(MappingSuggestion, id = suggestion_id, tenant = rule.tenant)
        suggestion.status = 'rejected'
        suggestion.reviewed_by = request.user
        suggestion.reviewed_at = timezone.now()
        suggestion.save()

        MappingSession.objects.filter(
            user = request.user,
            ended_at__isnull = True,
        ).update(
            rejected_count = F('rejected_count') + 1,
            reviewed_count = F('reviewed_count') + 1,
        )

        return JsonResponse({'status': 'rejected', 'raw_name': rule.raw_name})

    elif action == 'skip':
        # Just skip -> don't change anything, move to next
        return JsonResponse({'status': 'skipped', 'raw_name': rule.raw_name})

    elif action == 'map' and product_id:
        # Manual map to a specific product (must belong to same tenant)
        product = get_object_or_404(MasterProduct, id = product_id, tenant = rule.tenant)
        rule.master_product = product
        rule.mapping_type = 'single'
        rule.exclusion_reason = ''
        rule.confidence = 1.0
        rule.status = 'approved'
        rule.approved_by = request.user
        rule.approved_at = timezone.now()
        rule.save()

        MappingSession.objects.filter(
            user = request.user,
            ended_at__isnull = True,
        ).update(
            created_count = F('created_count') + 1,
            reviewed_count = F('reviewed_count') + 1,
        )

        return JsonResponse({
            'status': 'mapped',
            'raw_name': rule.raw_name,
            'product_name': product.name,
        })

    elif action == 'create':
        # Create a new master product and map to it
        name = body.get('name', '').strip()
        brand = body.get('brand', '').strip()
        category_id = body.get('category_id', '').strip()
        company_id = body.get('company_id', '').strip()
        unit_size = body.get('unit_size', '').strip()
        unit_measure = body.get('unit_measure', 'ml').strip()
        pack_size = body.get('pack_size', '1').strip()
        barcode = body.get('barcode', '').strip()

        if not name:
            return JsonResponse({'errors': ['Product name is required.']}, status = 400)

        category = Category.objects.filter(id = category_id).first() if category_id else None
        if not category:
            return JsonResponse({'errors': ['Category is required.']}, status = 400)

        company = Company.objects.filter(id = company_id).first() if company_id else None

        try:
            unit_size_val = Decimal(unit_size) if unit_size else Decimal('0')
        except InvalidOperation:
            unit_size_val = Decimal('0')
        try:
            pack_size_val = int(pack_size) if pack_size else 1
        except ValueError:
            pack_size_val = 1

        product = MasterProduct.objects.create(
            tenant = rule.tenant,
            name = name,
            short_name = name[:100],
            brand = brand,
            company = company,
            category = category,
            unit_size = unit_size_val,
            unit_measure = unit_measure,
            pack_size = pack_size_val,
            barcode = barcode,
        )

        # Map the rule to the new product
        rule.master_product = product
        rule.mapping_type = 'single'
        rule.confidence = 1.0
        rule.status = 'approved'
        rule.approved_by = request.user
        rule.approved_at = timezone.now()
        rule.save()

        MappingSession.objects.filter(
            user = request.user,
            ended_at__isnull = True,
        ).update(
            created_count = F('created_count') + 1,
            reviewed_count = F('reviewed_count') + 1,
        )

        log_action('product_created', request = request, target = product, details = {
            'name': product.name,
            'brand': product.brand,
            'category': category.name,
            'source': 'speed_mapper',
        })

        return JsonResponse({
            'status': 'created',
            'raw_name': rule.raw_name,
            'product_id': str(product.id),
            'product_name': product.name,
        })

    return JsonResponse({'errors': ['Invalid action.']}, status = 400)


@login_required
@require_POST
def trigger_auto_map(request, tenant_slug):
    """AJAX: trigger the auto-mapping task for a tenant."""
    tenant = _resolve_tenant_from_slug(request, tenant_slug)

    from apps.mapping.tasks import generate_mapping_suggestions
    try:
        generate_mapping_suggestions.delay(str(tenant.id))
        queued = True
    except Exception:
        # Celery not running -> run synchronously
        generate_mapping_suggestions(str(tenant.id))
        queued = False

    return JsonResponse({'status': 'ok', 'queued': queued})
