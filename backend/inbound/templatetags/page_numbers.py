"""Amounts of the calculator as its page writes them: 1.234,50 € in German, €1,234.50 in English."""

from decimal import ROUND_HALF_UP, Decimal

from django import template

from crm.language import decimal_mark, euros, t

register = template.Library()


@register.filter
def euro(amount: Decimal) -> str:
    return euros(amount, 2)


@register.filter
def number(value: Decimal | int) -> str:
    """At most two decimals, and none that are only zeros."""
    rounded = Decimal(value).quantize(Decimal("0.01"), ROUND_HALF_UP)
    return decimal_mark(f"{rounded:,.2f}".rstrip("0").rstrip("."))


@register.filter
def meals(value: Decimal) -> str:
    """Keep the exact meal count from two percentages with one decimal place each."""
    return decimal_mark(f"{value:,.6f}".rstrip("0").rstrip("."))


@register.filter
def threshold(value: Decimal) -> str:
    if 0 < value < Decimal("0.005"):
        return t("under {number}", number=decimal_mark("0.01"))
    if value == value.quantize(Decimal("0.01")):
        return number(value)
    return t("about {number}", number=number(value))
