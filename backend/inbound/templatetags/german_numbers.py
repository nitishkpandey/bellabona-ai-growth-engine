from decimal import ROUND_HALF_UP, Decimal

from django import template

register = template.Library()


def _german(text: str) -> str:
    return text.translate(str.maketrans(",.", ".,"))


@register.filter
def euro(amount: Decimal) -> str:
    return f"{_german(f'{amount:,.2f}')}\u00a0€"


@register.filter
def number(value: Decimal | int) -> str:
    """At most two decimals, and none that are only zeros."""
    rounded = Decimal(value).quantize(Decimal("0.01"), ROUND_HALF_UP)
    text = f"{rounded:,.2f}".rstrip("0").rstrip(".")
    return _german(text)


@register.filter
def meals(value: Decimal) -> str:
    """Keep the exact meal count from two percentages with one decimal place each."""
    return _german(f"{value:,.6f}".rstrip("0").rstrip("."))


@register.filter
def threshold(value: Decimal) -> str:
    if 0 < value < Decimal("0.005"):
        return "unter 0,01"
    return number(value) if value == value.quantize(Decimal("0.01")) else f"ca. {number(value)}"
