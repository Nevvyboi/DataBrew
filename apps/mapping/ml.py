#ML fuzzy matching engine — multi-signal product matching.
#
#Replaces the barcode-only auto-mapper with intelligent scoring:
#  1. Fuzzy name match  (rapidfuzz token_set_ratio)
#  2. Size/unit match   (parsed from raw name via units.normalize_unit)
#  3. Brand detection   (known brands found in raw name)
#  4. Cross-tenant reuse (same raw_name mapped elsewhere)
#
#Usage:
#   from apps.mapping.ml import score_suggestions
#   results = score_suggestions("CASTLE LGR 340ML 6PK", tenant_id)
#   # → [(MasterProduct, 0.92, "Fuzzy 89% · size 330ml ✓ · brand: Castle"), ...]

import re
from decimal import Decimal

from rapidfuzz import fuzz

from apps.mapping.models import MasterProduct, MappingRule
from apps.mapping.units import normalize_unit

# ── Weight configuration ────────────────────────────────────────
W_NAME  = 0.40   # Fuzzy name similarity
W_SIZE  = 0.25   # Size/unit exact match
W_BRAND = 0.20   # Brand detected in raw name
W_CROSS = 0.15   # Cross-tenant approved match

AUTO_APPROVE_THRESHOLD = 0.95   # Auto-approve if above this AND size+brand match
MIN_SUGGESTION_SCORE   = 0.35   # Don't suggest below this


def _clean(text):
    """Lowercase, collapse whitespace, strip punctuation noise."""
    text = text.lower().strip()
    text = re.sub(r'[^\w\s]', ' ', text)
    return re.sub(r'\s+', ' ', text).strip()


def _parse_size(text):
    """Extract (numeric_ml_or_g, unit_type, pack_size) from a string."""
    try:
        val, unit, pack = normalize_unit(text)
        return (float(val), unit, pack)
    except Exception:
        return (0.0, 'unit', 1)


def _detect_brand(raw_lower, known_brands):
    """Find the longest matching brand in the raw name. Returns brand or None."""
    best = None
    best_len = 0
    for brand in known_brands:
        bl = brand.lower()
        if len(bl) < 2:
            continue
        # Word-boundary match to avoid partial hits
        pattern = r'\b' + re.escape(bl) + r'\b'
        if re.search(pattern, raw_lower):
            if len(bl) > best_len:
                best = brand
                best_len = len(bl)
    return best


def _build_explanation(name_pct, size_match, size_str, brand_name, cross_match):
    """Human-readable explanation of why this match was suggested."""
    parts = [f"Fuzzy {name_pct}%"]
    if size_match:
        parts.append(f"size {size_str}")
    if brand_name:
        parts.append(f"brand: {brand_name}")
    if cross_match:
        parts.append("cross-tenant match")
    return ' · '.join(parts)


def score_suggestions(raw_name, tenant_id, top_n=3):
    """
    Score all active MasterProducts against a raw product name.

    Returns list of dicts:
        [{
            'product': MasterProduct,
            'confidence': 0.0-1.0,
            'explanation': "Fuzzy 89% · size 330ml · brand: Castle",
            'name_score': 0.89,
            'size_match': True,
            'brand_match': True,
            'cross_match': False,
        }, ...]

    Sorted by confidence descending, limited to top_n.
    """
    if not raw_name or not raw_name.strip():
        return []

    raw_clean = _clean(raw_name)
    raw_size, raw_unit, raw_pack = _parse_size(raw_name)

    # ── Load reference data (scoped to tenant) ──────────────
    products = list(
        MasterProduct.objects.filter(tenant_id=tenant_id, is_active=True)
        .select_related('company', 'category')
    )
    if not products:
        return []

    # Known brands (from MasterProduct.brand field, deduplicated)
    known_brands = set()
    for p in products:
        if p.brand:
            known_brands.add(p.brand)

    # Detect brand in raw name
    detected_brand = _detect_brand(raw_clean, known_brands)

    # Cross-tenant check: was this exact raw_name mapped elsewhere?
    cross_mappings = {}
    cross_rules = MappingRule.objects.filter(
        raw_name__iexact=raw_name.strip(),
        status='approved',
        master_product__isnull=False,
    ).exclude(
        tenant_id=tenant_id
    ).select_related('master_product')

    for cr in cross_rules:
        cross_mappings[cr.master_product_id] = cr.master_product

    # ── Score each product ───────────────────────────────────
    scored = []
    for product in products:
        # 1. Fuzzy name score
        compare_str = f"{product.brand} {product.name}".strip()
        name_ratio = fuzz.token_set_ratio(raw_clean, _clean(compare_str))
        name_score = name_ratio / 100.0

        # Quick skip: if name score is very low, don't bother with rest
        if name_score < 0.30:
            continue

        # 2. Size/unit match
        prod_size = float(product.unit_size) if product.unit_size else 0.0
        prod_unit = product.unit_measure or 'unit'
        size_match = False
        size_str = ''

        if raw_size > 0 and prod_size > 0:
            # Compare normalized: both in ml or both in g
            size_close = abs(raw_size - prod_size) < max(raw_size, prod_size) * 0.05
            unit_match = raw_unit == prod_unit
            size_match = size_close and unit_match
            if size_match:
                size_str = f"{int(prod_size)}{prod_unit}"

        size_score = 1.0 if size_match else 0.0

        # 3. Brand match
        brand_match = False
        if detected_brand and product.brand:
            brand_match = detected_brand.lower() == product.brand.lower()
        brand_score = 1.0 if brand_match else 0.0

        # 4. Cross-tenant match
        cross_match = product.id in cross_mappings
        cross_score = 1.0 if cross_match else 0.0

        # ── Weighted final score ─────────────────────────────
        confidence = (
            W_NAME  * name_score +
            W_SIZE  * size_score +
            W_BRAND * brand_score +
            W_CROSS * cross_score
        )

        if confidence < MIN_SUGGESTION_SCORE:
            continue

        explanation = _build_explanation(
            name_pct=round(name_ratio),
            size_match=size_match,
            size_str=size_str,
            brand_name=detected_brand if brand_match else None,
            cross_match=cross_match,
        )

        scored.append({
            'product': product,
            'confidence': round(confidence, 3),
            'explanation': explanation,
            'name_score': round(name_score, 3),
            'size_match': size_match,
            'brand_match': brand_match,
            'cross_match': cross_match,
        })

    # Sort by confidence desc, then name_score as tiebreaker
    scored.sort(key=lambda x: (-x['confidence'], -x['name_score']))
    return scored[:top_n]


def should_auto_approve(suggestion):
    """
    Check if a suggestion is confident enough to auto-approve.
    Requires high confidence AND size match AND brand match.
    """
    return (
        suggestion['confidence'] >= AUTO_APPROVE_THRESHOLD
        and suggestion['size_match']
        and suggestion['brand_match']
    )
