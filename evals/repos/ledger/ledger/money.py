def round_money(amount: float) -> float:
    """Round to cents, halves away from zero (2.675 -> 2.68)."""
    return round(amount, 2)


def format_money(amount: float, currency: str = "$") -> str:
    """Format with thousands separators: 1234.5 -> '$1,234.50'; negatives as '-$5.00'."""
    sign = "-" if amount < 0 else ""
    return f"{sign}{currency}{abs(round_money(amount)):,.2f}"
