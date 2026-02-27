#Advanced insight engine for dashboard Trends & Insights tab.
#Analyses FactSale data to surface actionable observations.
#
#Insight categories:
# - Revenue/volume trends (period-over-period)
# - Anomaly detection (statistical outliers in monthly data)
# - Product performance scoring (growth + share + consistency)
# - Location benchmarking (revenue per location vs average)
# - Seasonal patterns (month-over-month momentum)
# - Category diversification
# - Price trends
# - Data quality alerts

from datetime import date, timedelta
from django.db.models import Sum, Count, Avg, F, Q, StdDev, Max, Min, ExpressionWrapper, DecimalField
from django.db.models.functions import TruncMonth, TruncWeek, TruncDay

from apps.dashboards.models import FactSale


def _pct(current, previous):
    """Percentage change, None if no previous."""
    if not previous:
        return None
    return ((current - previous) / abs(previous)) * 100


def _fmt_rev(val, symbol='R'):
    """Format revenue for display."""
    if val >= 1_000_000:
        return f'{symbol}{val/1_000_000:.1f}M'
    if val >= 1_000:
        return f'{symbol}{val/1_000:.1f}K'
    return f'{symbol}{val:,.0f}'


def generate_insights(tenant, period_start=None, period_end=None, limit=20, frequency='monthly'):
    """Generate a prioritised list of insight dicts for the tenant dashboard.

    Each insight: {type, icon, title, body, severity, metric, value, priority}
    severity: 'ok' (positive), 'd' (danger/negative), 'w' (warning), 'i' (info)
    """
    if not period_end:
        period_end = date.today()
    if not period_start:
        period_start = period_end - timedelta(days=90)

    duration = period_end - period_start
    prev_end = period_start - timedelta(days=1)
    prev_start = prev_end - duration

    insights = []
    cs = tenant.currency_symbol or 'R'
    TruncPeriod = {'daily': TruncDay, 'weekly': TruncWeek}.get(frequency, TruncMonth)

    _annotations = dict(
        transaction_date=F('date__date'),
        mapped_product_name=F('product__name'),
        mapped_location_name=F('store__name'),
        mapped_category=F('product__category_l1'),
        cost_price=F('cost'),
        unit_price=ExpressionWrapper(
            F('revenue_excl') / F('quantity'),
            output_field=DecimalField(max_digits=14, decimal_places=2),
        ),
    )

    qs_cur = FactSale.objects.filter(
        tenant=tenant,
        date__date__gte=period_start,
        date__date__lte=period_end,
    ).annotate(**_annotations)
    qs_prev = FactSale.objects.filter(
        tenant=tenant,
        date__date__gte=prev_start,
        date__date__lte=prev_end,
    ).annotate(**_annotations)

    cur_totals = qs_cur.aggregate(
        revenue=Sum('revenue'), qty=Sum('quantity'),
        rows=Count('id'), avg_price=Avg('unit_price'),
        cost=Sum('cost_price'), margin=Sum('margin'),
    )
    prev_totals = qs_prev.aggregate(
        revenue=Sum('revenue'), qty=Sum('quantity'),
        rows=Count('id'), avg_price=Avg('unit_price'),
    )

    cur_rev = float(cur_totals['revenue'] or 0)
    prev_rev = float(prev_totals['revenue'] or 0)
    cur_qty = float(cur_totals['qty'] or 0)
    prev_qty = float(prev_totals['qty'] or 0)
    cur_cost = float(cur_totals['cost'] or 0)

    # ── 1. Revenue trend ──
    if prev_rev > 0:
        rev_chg = _pct(cur_rev, prev_rev)
        if rev_chg > 5:
            insights.append({
                'type': 'revenue_growth', 'icon': 'trending-up',
                'title': 'Revenue Growing',
                'body': f'Revenue is up {rev_chg:.1f}% ({_fmt_rev(cur_rev, cs)} vs {_fmt_rev(prev_rev, cs)}) compared to the previous period.',
                'severity': 'ok', 'metric': 'revenue_change',
                'value': f'+{rev_chg:.1f}%', 'priority': 10,
            })
        elif rev_chg < -5:
            insights.append({
                'type': 'revenue_decline', 'icon': 'trending-down',
                'title': 'Revenue Declining',
                'body': f'Revenue dropped {abs(rev_chg):.1f}% ({_fmt_rev(cur_rev, cs)} vs {_fmt_rev(prev_rev, cs)}). Investigate which products or locations are underperforming.',
                'severity': 'd', 'metric': 'revenue_change',
                'value': f'{rev_chg:.1f}%', 'priority': 10,
            })

    # ── 2. Volume trend ──
    if prev_qty > 0:
        qty_chg = _pct(cur_qty, prev_qty)
        if qty_chg > 5:
            insights.append({
                'type': 'volume_growth', 'icon': 'trending-up',
                'title': 'Volume Increasing',
                'body': f'Units sold up {qty_chg:.1f}% vs previous period ({cur_qty:,.0f} units).',
                'severity': 'ok', 'metric': 'volume_change',
                'value': f'+{qty_chg:.1f}%', 'priority': 9,
            })
        elif qty_chg < -5:
            insights.append({
                'type': 'volume_decline', 'icon': 'trending-down',
                'title': 'Volume Declining',
                'body': f'Units sold down {abs(qty_chg):.1f}% vs previous period.',
                'severity': 'd', 'metric': 'volume_change',
                'value': f'{qty_chg:.1f}%', 'priority': 9,
            })

    # ── 3. Revenue vs Volume divergence ──
    # If revenue grows but volume shrinks (or vice versa) -> pricing shift
    if prev_rev > 0 and prev_qty > 0:
        rev_chg = _pct(cur_rev, prev_rev)
        qty_chg = _pct(cur_qty, prev_qty)
        if rev_chg is not None and qty_chg is not None:
            if rev_chg > 5 and qty_chg < -3:
                insights.append({
                    'type': 'price_mix_shift', 'icon': 'dollar-sign',
                    'title': 'Price/Mix Shift Detected',
                    'body': f'Revenue up {rev_chg:.1f}% but volume down {abs(qty_chg):.1f}%. Customers may be buying fewer but higher-value items, or prices have increased.',
                    'severity': 'w', 'metric': 'divergence',
                    'value': None, 'priority': 8,
                })
            elif rev_chg < -3 and qty_chg > 5:
                insights.append({
                    'type': 'value_erosion', 'icon': 'alert-triangle',
                    'title': 'Value Erosion',
                    'body': f'Volume up {qty_chg:.1f}% but revenue down {abs(rev_chg):.1f}%. Average selling price is falling — check for excessive discounting or mix shift to lower-value items.',
                    'severity': 'd', 'metric': 'divergence',
                    'value': None, 'priority': 8,
                })

    # ── 4. Anomaly detection (periodic spikes/drops) ──
    periodic = list(
        qs_cur.annotate(period=TruncPeriod('transaction_date'))
        .values('period')
        .annotate(rev=Sum('revenue'), qty=Sum('quantity'))
        .order_by('period')
    )
    min_periods = {'daily': 14, 'weekly': 4}.get(frequency, 3)
    if len(periodic) >= min_periods:
        revs = [float(m['rev'] or 0) for m in periodic]
        mean_rev = sum(revs) / len(revs)
        if mean_rev > 0:
            variance = sum((r - mean_rev) ** 2 for r in revs) / len(revs)
            std_rev = variance ** 0.5
            if std_rev > 0:
                for m in periodic:
                    r = float(m['rev'] or 0)
                    z = (r - mean_rev) / std_rev
                    if frequency == 'daily':
                        plabel = f'{m["period"].day} {m["period"].strftime("%b")}'
                    elif frequency == 'weekly':
                        plabel = f'W{m["period"].isocalendar()[1]} {m["period"].year}'
                    else:
                        plabel = m['period'].strftime('%b %Y')
                    if z > 1.8:
                        insights.append({
                            'type': 'anomaly_spike', 'icon': 'zap',
                            'title': f'Revenue Spike in {plabel}',
                            'body': f'{plabel} revenue ({_fmt_rev(r, cs)}) was {z:.1f} standard deviations above normal. Investigate what drove this — promotion, seasonal demand, or one-off event.',
                            'severity': 'w', 'metric': 'anomaly_z',
                            'value': f'{z:.1f}\u03c3', 'priority': 7,
                        })
                    elif z < -1.8:
                        insights.append({
                            'type': 'anomaly_drop', 'icon': 'alert-triangle',
                            'title': f'Revenue Drop in {plabel}',
                            'body': f'{plabel} revenue ({_fmt_rev(r, cs)}) was {abs(z):.1f} standard deviations below normal. Could indicate stock-outs, closures, or data gaps.',
                            'severity': 'd', 'metric': 'anomaly_z',
                            'value': f'{z:.1f}\u03c3', 'priority': 7,
                        })

    # ── 5. Product performance scoring ──
    cur_products = list(
        qs_cur.values('mapped_product_name')
        .annotate(rev=Sum('revenue'), qty=Sum('quantity'))
        .order_by('-rev')[:50]
    )
    prev_products = dict(
        qs_prev.values_list('mapped_product_name')
        .annotate(total=Sum('revenue'))
        .order_by('-total')[:100]
    )

    if cur_products and cur_rev > 0:
        scored = []
        for p in cur_products:
            name = p['mapped_product_name']
            p_rev = float(p['rev'] or 0)
            p_prev = float(prev_products.get(name, 0) or 0)
            share = (p_rev / cur_rev) * 100
            growth = _pct(p_rev, p_prev) if p_prev > 0 else None
            # Score: 40% share weight + 40% growth + 20% base
            share_score = min(share * 5, 40)  # cap at 40
            growth_score = min(max((growth or 0) + 20, 0), 40)  # cap at 40
            total_score = share_score + growth_score + 20
            scored.append({
                'name': name, 'rev': p_rev, 'share': share,
                'growth': growth, 'score': total_score,
            })
        scored.sort(key=lambda x: x['score'], reverse=True)

        # Top performer
        top = scored[0]
        if top['score'] >= 60:
            growth_str = f', growing {top["growth"]:.0f}%' if top['growth'] and top['growth'] > 0 else ''
            insights.append({
                'type': 'top_performer', 'icon': 'star',
                'title': 'Top Performing Product',
                'body': f'"{top["name"]}" leads with {top["share"]:.1f}% revenue share ({_fmt_rev(top["rev"], cs)}){growth_str}. High share + strong momentum.',
                'severity': 'ok', 'metric': 'perf_score',
                'value': f'{top["score"]:.0f}', 'priority': 8,
            })

        # Fastest grower (excluding top)
        growers = [s for s in scored[1:] if s['growth'] and s['growth'] > 20 and s['rev'] > cur_rev * 0.01]
        if growers:
            g = max(growers, key=lambda x: x['growth'])
            insights.append({
                'type': 'fastest_grower', 'icon': 'trending-up',
                'title': 'Fastest Growing Product',
                'body': f'"{g["name"]}" surged {g["growth"]:.0f}% in revenue. Currently {g["share"]:.1f}% of total — a rising star worth watching.',
                'severity': 'ok', 'metric': 'product_growth',
                'value': f'+{g["growth"]:.0f}%', 'priority': 7,
            })

        # At-risk product: high share but declining
        at_risk = [s for s in scored if s['share'] > 5 and s['growth'] is not None and s['growth'] < -10]
        if at_risk:
            ar = max(at_risk, key=lambda x: x['share'])
            insights.append({
                'type': 'at_risk_product', 'icon': 'alert-triangle',
                'title': 'Key Product Declining',
                'body': f'"{ar["name"]}" holds {ar["share"]:.1f}% revenue share but dropped {abs(ar["growth"]):.0f}%. This product needs attention — investigate causes.',
                'severity': 'd', 'metric': 'product_decline',
                'value': f'{ar["growth"]:.0f}%', 'priority': 9,
            })

    # ── 6. Location benchmarking ──
    loc_data = list(
        qs_cur.values('mapped_location_name')
        .annotate(rev=Sum('revenue'), qty=Sum('quantity'))
        .order_by('-rev')
    )
    if len(loc_data) >= 2:
        loc_revs = [float(l['rev'] or 0) for l in loc_data]
        avg_rev = sum(loc_revs) / len(loc_revs)

        # Previous period by location
        prev_loc = dict(
            qs_prev.values_list('mapped_location_name')
            .annotate(total=Sum('revenue'))
        )

        # Best performing location
        best = loc_data[0]
        best_rev = float(best['rev'] or 0)
        if avg_rev > 0:
            above_avg = ((best_rev - avg_rev) / avg_rev) * 100
            insights.append({
                'type': 'top_location', 'icon': 'map-pin',
                'title': 'Top Location',
                'body': f'"{best["mapped_location_name"]}" leads with {_fmt_rev(best_rev, cs)} — {above_avg:.0f}% above average ({_fmt_rev(avg_rev, cs)}).',
                'severity': 'ok', 'metric': 'loc_benchmark',
                'value': _fmt_rev(best_rev, cs), 'priority': 6,
            })

        # Underperforming location
        worst = loc_data[-1]
        worst_rev = float(worst['rev'] or 0)
        if avg_rev > 0 and worst_rev < avg_rev * 0.5 and len(loc_data) >= 3:
            below_avg = ((avg_rev - worst_rev) / avg_rev) * 100
            insights.append({
                'type': 'weak_location', 'icon': 'map-pin',
                'title': 'Underperforming Location',
                'body': f'"{worst["mapped_location_name"]}" at {_fmt_rev(worst_rev, cs)} is {below_avg:.0f}% below average. Consider targeted promotions or assortment review.',
                'severity': 'w', 'metric': 'loc_benchmark',
                'value': _fmt_rev(worst_rev, cs), 'priority': 6,
            })

        # Location with biggest growth
        loc_growth = []
        for l in loc_data:
            name = l['mapped_location_name']
            l_rev = float(l['rev'] or 0)
            l_prev = float(prev_loc.get(name, 0) or 0)
            if l_prev > 0:
                chg = _pct(l_rev, l_prev)
                loc_growth.append({'name': name, 'rev': l_rev, 'growth': chg})

        if loc_growth:
            best_loc = max(loc_growth, key=lambda x: x['growth'])
            if best_loc['growth'] > 15:
                insights.append({
                    'type': 'growing_location', 'icon': 'trending-up',
                    'title': 'Fastest Growing Location',
                    'body': f'"{best_loc["name"]}" grew {best_loc["growth"]:.0f}% to {_fmt_rev(best_loc["rev"], cs)}.',
                    'severity': 'ok', 'metric': 'loc_growth',
                    'value': f'+{best_loc["growth"]:.0f}%', 'priority': 6,
                })

            worst_loc = min(loc_growth, key=lambda x: x['growth'])
            if worst_loc['growth'] < -15:
                insights.append({
                    'type': 'declining_location', 'icon': 'trending-down',
                    'title': 'Location Losing Momentum',
                    'body': f'"{worst_loc["name"]}" dropped {abs(worst_loc["growth"]):.0f}% to {_fmt_rev(worst_loc["rev"], cs)}. Investigate local factors.',
                    'severity': 'd', 'metric': 'loc_decline',
                    'value': f'{worst_loc["growth"]:.0f}%', 'priority': 6,
                })

    # ── 7. Period-over-period momentum ──
    momentum_label = {'daily': 'Daily', 'weekly': 'Weekly'}.get(frequency, 'Monthly')
    pop_label = {'daily': 'DoD', 'weekly': 'WoW'}.get(frequency, 'MoM')
    if len(periodic) >= 2:
        last_rev = float(periodic[-1]['rev'] or 0)
        prev_period_rev = float(periodic[-2]['rev'] or 0)
        if prev_period_rev > 0:
            pop_chg = _pct(last_rev, prev_period_rev)
            if frequency == 'daily':
                last_lbl = f'{periodic[-1]["period"].day} {periodic[-1]["period"].strftime("%b")}'
                prev_lbl = f'{periodic[-2]["period"].day} {periodic[-2]["period"].strftime("%b")}'
            elif frequency == 'weekly':
                last_lbl = f'W{periodic[-1]["period"].isocalendar()[1]}'
                prev_lbl = f'W{periodic[-2]["period"].isocalendar()[1]}'
            else:
                last_lbl = periodic[-1]['period'].strftime('%b')
                prev_lbl = periodic[-2]['period'].strftime('%b')
            if pop_chg > 10:
                insights.append({
                    'type': 'momentum_up', 'icon': 'trending-up',
                    'title': f'Strong {momentum_label} Momentum',
                    'body': f'{last_lbl} revenue ({_fmt_rev(last_rev, cs)}) was up {pop_chg:.0f}% vs {prev_lbl}. Positive trajectory.',
                    'severity': 'ok', 'metric': f'{pop_label.lower()}_change',
                    'value': f'+{pop_chg:.0f}%', 'priority': 7,
                })
            elif pop_chg < -10:
                insights.append({
                    'type': 'momentum_down', 'icon': 'trending-down',
                    'title': f'{momentum_label} Momentum Slowing',
                    'body': f'{last_lbl} revenue ({_fmt_rev(last_rev, cs)}) dropped {abs(pop_chg):.0f}% vs {prev_lbl}.',
                    'severity': 'w', 'metric': f'{pop_label.lower()}_change',
                    'value': f'{pop_chg:.0f}%', 'priority': 7,
                })

    # ── 8. Category concentration ──
    cat_revenue = list(
        qs_cur.values('mapped_category')
        .annotate(total=Sum('revenue'))
        .order_by('-total')
    )
    if cat_revenue and cur_rev > 0:
        top_cat = cat_revenue[0]
        top_pct = (float(top_cat['total']) / cur_rev) * 100
        if top_pct > 60:
            insights.append({
                'type': 'category_concentration', 'icon': 'pie-chart',
                'title': 'High Category Concentration',
                'body': f'"{top_cat["mapped_category"]}" makes up {top_pct:.0f}% of revenue. Heavy reliance on one category increases risk.',
                'severity': 'w', 'metric': 'cat_concentration',
                'value': f'{top_pct:.0f}%', 'priority': 5,
            })
        elif len(cat_revenue) >= 3 and top_pct < 35:
            insights.append({
                'type': 'diversified', 'icon': 'pie-chart',
                'title': 'Well Diversified',
                'body': f'Top category is only {top_pct:.0f}% of revenue across {len(cat_revenue)} categories. Good risk spread.',
                'severity': 'ok', 'metric': 'cat_diversification',
                'value': f'{len(cat_revenue)}', 'priority': 4,
            })

    # ── 9. Margin analysis (use revenue_excl for accurate margin) ──
    cur_margin = float(cur_totals['margin'] or 0)
    cur_rev_excl = cur_rev  # FactSale.margin = revenue_excl - cost
    if cur_rev_excl > 0 and cur_cost > 0:
        margin_pct = (cur_margin / cur_rev_excl) * 100 if cur_rev_excl else 0
        if margin_pct < 20:
            insights.append({
                'type': 'low_margin', 'icon': 'dollar-sign',
                'title': 'Low Overall Margin',
                'body': f'Gross margin is {margin_pct:.1f}%. Consider renegotiating cost prices or adjusting product mix towards higher-margin items.',
                'severity': 'd', 'metric': 'margin',
                'value': f'{margin_pct:.1f}%', 'priority': 8,
            })
        elif margin_pct > 50:
            insights.append({
                'type': 'healthy_margin', 'icon': 'dollar-sign',
                'title': 'Strong Margins',
                'body': f'Gross margin at {margin_pct:.1f}%. Healthy profitability across the product mix.',
                'severity': 'ok', 'metric': 'margin',
                'value': f'{margin_pct:.1f}%', 'priority': 5,
            })

    # ── 10. Average price trend ──
    cur_avg = float(cur_totals['avg_price'] or 0)
    prev_avg = float(prev_totals['avg_price'] or 0)
    if prev_avg > 0:
        price_chg = _pct(cur_avg, prev_avg)
        if abs(price_chg) > 5:
            insights.append({
                'type': 'price_trend', 'icon': 'dollar-sign',
                'title': f'Avg Price {"Rising" if price_chg > 0 else "Falling"}',
                'body': f'Average unit price moved {price_chg:+.1f}% to {cs}{cur_avg:.2f}. {"Positive for revenue per unit." if price_chg > 0 else "Monitor for margin erosion."}',
                'severity': 'ok' if price_chg > 0 else 'w',
                'metric': 'avg_price', 'value': f'{price_chg:+.1f}%', 'priority': 5,
            })

    # ── 11. New products ──
    cur_product_set = set(p['mapped_product_name'] for p in cur_products)
    prev_product_set = set(prev_products.keys())
    new_prods = cur_product_set - prev_product_set
    dropped_prods = prev_product_set - cur_product_set
    if len(new_prods) >= 3:
        insights.append({
            'type': 'new_products', 'icon': 'package',
            'title': f'{len(new_prods)} New Products',
            'body': f'{len(new_prods)} products appeared for the first time. Ensure they are properly mapped and categorized.',
            'severity': 'i', 'metric': 'new_products',
            'value': str(len(new_prods)), 'priority': 4,
        })
    if len(dropped_prods) >= 3:
        insights.append({
            'type': 'dropped_products', 'icon': 'package',
            'title': f'{len(dropped_prods)} Products Disappeared',
            'body': f'{len(dropped_prods)} products from the previous period had no sales this period. Could be discontinued, seasonal, or stock-outs.',
            'severity': 'w', 'metric': 'dropped_products',
            'value': str(len(dropped_prods)), 'priority': 5,
        })

    # ── 12. Mapping coverage ──
    # FactSale only contains mapped records, so coverage is always 100%.
    # Skip this insight.

    # ── 13. Data freshness ──
    latest = qs_cur.order_by('-date__date').values_list('date__date', flat=True).first()
    if latest:
        days_old = (date.today() - latest).days
        if days_old > 14:
            insights.append({
                'type': 'data_stale', 'icon': 'clock',
                'title': 'Data Getting Stale',
                'body': f'Most recent transaction is {days_old} days old. Import newer data to keep dashboards current.',
                'severity': 'd', 'metric': 'days_old',
                'value': f'{days_old}d', 'priority': 7,
            })

    # ── 14. Revenue concentration (Pareto / 80-20) ──
    if cur_products and cur_rev > 0:
        running = 0
        count_80 = 0
        for p in sorted(cur_products, key=lambda x: float(x['rev'] or 0), reverse=True):
            running += float(p['rev'] or 0)
            count_80 += 1
            if running >= cur_rev * 0.8:
                break
        total_prods = len(cur_products)
        pct_80 = round(count_80 / total_prods * 100) if total_prods else 0
        if pct_80 <= 20 and total_prods >= 10:
            insights.append({
                'type': 'pareto', 'icon': 'pie-chart',
                'title': '80/20 Rule in Effect',
                'body': f'Just {count_80} products ({pct_80}%) generate 80% of revenue. Protect these key SKUs.',
                'severity': 'w', 'metric': 'pareto',
                'value': f'{count_80}/{total_prods}', 'priority': 5,
            })

    # Sort by priority (higher first) and return top N
    insights.sort(key=lambda x: x.get('priority', 0), reverse=True)
    return insights[:limit]
