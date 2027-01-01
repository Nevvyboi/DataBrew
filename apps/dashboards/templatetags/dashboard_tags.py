#Dashboard template tags -> sparklines, trend arrows, unit badges, adaptive display.


from django import template
from django.utils.html import format_html
from django.utils.safestring import mark_safe

register = template.Library()


@register.simple_tag
def sparkline(data, width=80, height=24, color='#e8740c'):
    """Render an inline SVG sparkline from a list of numbers."""
    if not data or len(data) < 2:
        return mark_safe(f'<svg width="{width}" height="{height}"></svg>')

    vals = [float(v) for v in data]
    mn, mx = min(vals), max(vals)
    rng = mx - mn or 1
    pad = 2
    w = width - pad * 2
    h = height - pad * 2

    points = []
    for i, v in enumerate(vals):
        x = pad + (i / (len(vals) - 1)) * w
        y = pad + h - ((v - mn) / rng) * h
        points.append(f'{x:.1f},{y:.1f}')

    polyline = ' '.join(points)
    # Fill area
    fill_points = f'{pad},{pad + h} {polyline} {pad + w},{pad + h}'

    svg = (
        f'<svg width="{width}" height="{height}" viewBox="0 0 {width} {height}" '
        f'style="display:inline-block;vertical-align:middle;" class="sparkline-svg">'
        f'<polygon points="{fill_points}" fill="{color}" fill-opacity="0.12" />'
        f'<polyline points="{polyline}" fill="none" stroke="{color}" stroke-width="1.5" '
        f'stroke-linecap="round" stroke-linejoin="round" />'
        f'</svg>'
    )
    return mark_safe(svg)


@register.simple_tag
def trend_arrow(current, previous, symbol=''):
    """Render a trend indicator: arrow + percentage change."""
    try:
        cur = float(current or 0)
        prev = float(previous or 0)
    except (ValueError, TypeError):
        return mark_safe('<span class="trend-neutral">-></span>')

    if prev == 0:
        if cur > 0:
            return mark_safe('<span class="trend-up">New</span>')
        return mark_safe('<span class="trend-neutral">-></span>')

    pct = ((cur - prev) / abs(prev)) * 100

    if abs(pct) < 0.5:
        return mark_safe('<span class="trend-neutral">0%</span>')
    elif pct > 0:
        arrow = '&#9650;'
        cls = 'trend-up'
    else:
        arrow = '&#9660;'
        cls = 'trend-down'

    return mark_safe(
        f'<span class="{cls}">{arrow} {abs(pct):.1f}%</span>'
    )


@register.filter
def unit_badge(hint):
    """Render a unit-type badge from unit_hint."""
    if not hint:
        return ''
    hint = str(hint).strip().lower()
    badge_map = {
        'bottle': ('Bottle', '#3b82f6'),
        'bottles': ('Bottle', '#3b82f6'),
        'case': ('Case', '#10b981'),
        'cases': ('Case', '#10b981'),
        'tot': ('Tot', '#f59e0b'),
        'tots': ('Tot', '#f59e0b'),
        'shot': ('Shot', '#f59e0b'),
        'kg': ('kg', '#8b5cf6'),
        'portion': ('Portion', '#ec4899'),
        'portions': ('Portion', '#ec4899'),
        'each': ('Each', '#6b7280'),
        'unit': ('Unit', '#6b7280'),
        'pack': ('Pack', '#14b8a6'),
        'litre': ('L', '#38bdf8'),
        'ml': ('ml', '#38bdf8'),
    }
    label, color = badge_map.get(hint, (hint.capitalize(), '#6b7280'))
    return format_html('<span class="unit-badge" style="--unit-color:{}">{}</span>', color, label)


@register.filter
def margin_color(value):
    """Return a CSS color based on margin percentage."""
    try:
        v = float(value)
    except (ValueError, TypeError):
        return 'var(--ink-3)'
    if v >= 40:
        return '#10b981'
    elif v >= 25:
        return '#2cb67d'
    elif v >= 15:
        return '#f59e0b'
    elif v >= 0:
        return '#fb923c'
    else:
        return '#e5534b'


@register.filter
def freshness_dot(days_ago):
    """Return freshness status based on days since last data."""
    try:
        d = int(days_ago)
    except (ValueError, TypeError):
        return mark_safe('<span class="freshness-dot stale" title="No data"></span>')
    if d <= 7:
        return mark_safe('<span class="freshness-dot fresh" title="Updated recently"></span>')
    elif d <= 30:
        return mark_safe('<span class="freshness-dot aging" title="Last updated %d days ago"></span>' % d)
    else:
        return mark_safe('<span class="freshness-dot stale" title="Last updated %d days ago"></span>' % d)


@register.filter
def pct(value, total):
    """Calculate percentage: value/total * 100."""
    try:
        return round(float(value) / float(total) * 100, 1) if float(total) else 0
    except (ValueError, TypeError, ZeroDivisionError):
        return 0


@register.filter
def compact_number(value):
    """Format large numbers: 1500 -> 1.5K, 2300000 -> 2.3M."""
    try:
        v = float(value)
    except (ValueError, TypeError):
        return value
    if abs(v) >= 1_000_000:
        return f'{v / 1_000_000:.1f}M'
    elif abs(v) >= 1_000:
        return f'{v / 1_000:.1f}K'
    return f'{v:,.0f}'
