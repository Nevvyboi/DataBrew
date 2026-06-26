#Currency formatting template tags.
#Usage: {% load currency_tags %}
#  {{ revenue|currency:"R" }}         ->  R287,400.00
#  {{ revenue|currency_short:"R" }}   ->  R287.4K
#  {{ revenue|currency_full:"R" }}    ->  R287,400.00

from decimal import Decimal

from django import template

register = template.Library()


@register.filter
def currency(value, symbol = 'R'):
    #Format a number as currency with the tenant's symbol.
    if value is None:
        return f'{symbol}0.00'
    try:
        num = Decimal(str(value))
        return f'{symbol}{num:,.2f}'
    except (ValueError, TypeError, ArithmeticError):
        return f'{symbol}{value}'


@register.filter
def currency_short(value, symbol = 'R'):
    #Format a number as currency with K/M shorthand.
    #Usage: {{ amount|currency_short:"R" }}
    try:
        value = float(value or 0)
    except (ValueError, TypeError):
        return f'{symbol}0'

    if abs(value) >= 1_000_000:
        return f'{symbol}{value / 1_000_000:.1f}M'
    elif abs(value) >= 1_000:
        return f'{symbol}{value / 1_000:.1f}K'
    else:
        return f'{symbol}{value:,.0f}'


@register.filter
def currency_full(value, symbol = 'R'):
    #Format a number as full currency.
    #Usage: {{ amount|currency_full:"R" }}
    try:
        value = float(value or 0)
    except (ValueError, TypeError):
        return f'{symbol}0'
    return f'{symbol}{value:,.2f}'
