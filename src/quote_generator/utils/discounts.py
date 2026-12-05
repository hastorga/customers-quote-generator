from __future__ import annotations

import math

from quote_generator.core.constants import ITEM_NAMES, PROSPECT_DISCOUNT_CAPS
from quote_generator.utils.errors import UserError


def validate_prospect_discount(format_code: str, value: object) -> float:
    """The discount a request asks for, as a fraction, or UserError if not allowed.

    Only prospects are checked: their discount comes from the request body, while
    a customer's comes from the database. A format with no cap on file accepts no
    discount at all, so a new format cannot be quoted without a limit.
    """
    try:
        discount = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError, OverflowError):
        raise UserError("el descuento debe ser un número") from None
    if not math.isfinite(discount) or discount < 0:
        raise UserError("el descuento debe ser un número entre 0 y el máximo del formato")

    cap = PROSPECT_DISCOUNT_CAPS.get(format_code, 0.0)
    if discount > cap:
        name = ITEM_NAMES.get(format_code, format_code)
        raise UserError(f"El descuento máximo para {name} es {cap * 100:g}%")
    return discount
