#The mapping engine — applies rules to raw records.
#
#For each raw record, it:
# 1. Checks ExclusionPatterns (skip garbage rows)
# 2. Looks up MappingRule by exact raw_name match
# 3. Follows aliases
# 4. Expands combos into individual products
# 5. Returns the mapped result or flags for manual review

import re
from decimal import Decimal
from django.db.models import Q
from apps.mapping.models import (
    MappingRule, ExclusionPattern, MasterProduct, ComboComponent
)


class MappingResult:
    """Result of mapping a single raw product name."""
    __slots__ = ['status', 'products', 'exclusion_reason', 'raw_name']

    def __init__(self, status, products = None, exclusion_reason = '', raw_name = ''):
        self.status = status           #'mapped', 'excluded', 'unmapped'
        self.products = products or [] #List of (MasterProduct, qty, revenue_pct)
        self.exclusion_reason = exclusion_reason
        self.raw_name = raw_name


def apply_mapping(tenant_id, raw_name, raw_qty = 1, raw_revenue = 0):
    """
    Map a single raw product name for a tenant.

    Returns MappingResult with:
        'mapped'   -> products list with qty and revenue allocation
        'excluded' -> this row should be skipped
        'unmapped' -> no rule found, needs manual mapping
    """
    #Step 1: Check exclusion patterns
    patterns = ExclusionPattern.objects.filter(
        is_active = True
    ).filter(
        Q(tenant_id = tenant_id) | Q(tenant__isnull = True)
    )
    for pat in patterns:
        try:
            compiled = re.compile(pat.pattern, re.IGNORECASE)
            if compiled.search(raw_name):
                return MappingResult(
                    status = 'excluded',
                    exclusion_reason = pat.reason,
                    raw_name = raw_name
                )
        except re.error:
            continue  # Skip invalid patterns

    #Step 2: Look up mapping rule
    try:
        rule = MappingRule.objects.get(
            tenant_id = tenant_id,
            raw_name = raw_name,
            status = 'approved'
        )
    except MappingRule.DoesNotExist:
        return MappingResult(status = 'unmapped', raw_name = raw_name)

    #Step 3: Follow aliases
    rule = rule.resolve()

    #Step 4: Handle by type
    if rule.mapping_type == 'exclude':
        return MappingResult(
            status = 'excluded',
            exclusion_reason = rule.exclusion_reason,
            raw_name = raw_name
        )

    if not rule.master_product:
        return MappingResult(status = 'unmapped', raw_name = raw_name)

    #Apply qty_divisor
    effective_qty = Decimal(str(raw_qty)) / rule.qty_divisor

    #Step 5: Expand combos
    if rule.mapping_type == 'combo' and rule.master_product.is_combo:
        components = ComboComponent.objects.filter(
            combo_product = rule.master_product
        ).select_related('component_product')

        products = []
        for comp in components:
            comp_qty = effective_qty * comp.quantity
            comp_revenue = (
                Decimal(str(raw_revenue)) * comp.revenue_split_pct / 100
                if comp.revenue_split_pct else 0
            )
            products.append((comp.component_product, comp_qty, comp_revenue))

        return MappingResult(
            status = 'mapped',
            products = products,
            raw_name = raw_name
        )

    #Simple single-product mapping
    return MappingResult(
        status = 'mapped',
        products = [(rule.master_product, effective_qty, Decimal(str(raw_revenue)))],
        raw_name = raw_name
    )
