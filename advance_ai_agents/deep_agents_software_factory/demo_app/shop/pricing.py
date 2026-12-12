"""Discount codes at checkout. This file decides what customers are charged."""

CODES = {"SAVE10": 0.10, "HALF": 0.50}  # code -> share of the total taken off


def apply_discount(total: float, code: str) -> float:
    """The total after a discount code is applied."""
    return total * (1 - CODES[code])
