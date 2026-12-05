"""What can be asked of the service, validated once at the edge."""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from quote_generator.utils.errors import UserError

INVALID_REQUEST = "solicitud inválida"
# Far above any real order, and low enough that a quote is never refused by the database
# after its number has been taken.
MAX_QUANTITY = 100_000


@dataclass(frozen=True)
class RequestedItem:
    """One line asked for: a refill names a list price, a cylinder names a cylinder."""

    quantity: int
    description: str = ""
    list_price_id: str | None = None
    cylinder_id: int | None = None
    # Only read for prospects, and checked against the cap of the format once the list
    # price tells which format it is.
    discount_pct: object = None


@dataclass(frozen=True)
class QuoteRequest:
    items: tuple[RequestedItem, ...]
    customer_id: str | None = None
    prospect_name: str | None = None
    prospect_rut: str | None = None
    branch_id: str | None = None
    contact_name: str = ""
    notes: str | None = None

    @property
    def is_prospect(self) -> bool:
        return self.customer_id is None

    @property
    def list_price_ids(self) -> list[str]:
        return sorted({item.list_price_id for item in self.items if item.list_price_id is not None})

    @property
    def cylinder_ids(self) -> list[int]:
        return sorted({item.cylinder_id for item in self.items if item.cylinder_id is not None})


def parse_quote_request(body: object, *, require_branch: bool = False) -> QuoteRequest:
    """Turn a decoded request body into a QuoteRequest, or raise UserError.

    require_branch is for a request without a user token, which has nothing else to take
    the branch from.
    """
    if not isinstance(body, Mapping):
        raise _invalid("body", body)

    branch_id = _text(body, "branch_id")
    customer_id = _text(body, "customer_id")
    prospect_name = _text(body, "prospect_name")
    prospect_rut = _text(body, "prospect_rut")
    contact_name = _text(body, "contact_name") or ""
    notes = _text(body, "notes")

    if require_branch and branch_id is None:
        raise UserError("se requiere branch_id")
    if customer_id is None and not (prospect_name and prospect_rut):
        raise UserError("se requiere customer_id o (prospect_name + prospect_rut)")
    if customer_id is not None and (prospect_name or prospect_rut):
        raise UserError("no se puede enviar customer_id junto a prospect_name/prospect_rut")

    items = body.get("items") or []
    if not isinstance(items, list):
        raise _invalid("items", items)
    if not items:
        raise UserError("items debe ser una lista no vacía")

    return QuoteRequest(
        items=tuple(_item(index, item, customer_id is None) for index, item in enumerate(items)),
        customer_id=customer_id,
        prospect_name=prospect_name,
        prospect_rut=prospect_rut,
        branch_id=branch_id,
        contact_name=contact_name,
        notes=notes,
    )


def _text(body: Mapping[str, object], key: str) -> str | None:
    """An optional text field; absent, empty and only spaces are the same."""
    value = body.get(key)
    if not value:
        return None
    if not isinstance(value, str):
        raise _invalid(key, value)
    return value if value.strip() else None


def _invalid(field: str, value: object) -> UserError:
    """A body of the wrong shape. The log gets the field and its type, never its value."""
    return UserError(INVALID_REQUEST, detail=f"{field}: {type(value).__name__}")


def _item(index: int, item: object, is_prospect: bool) -> RequestedItem:
    if not isinstance(item, Mapping):
        raise _invalid(f"items[{index}]", item)

    item_type = str(item.get("type") or "refill")
    if item_type not in ("refill", "cylinder"):
        raise UserError(f"items[{index}]: type debe ser 'refill' o 'cylinder'")

    quantity = _integer(index, "quantity", item.get("quantity", 0))
    if quantity <= 0:
        raise UserError(f"items[{index}]: quantity debe ser > 0")
    if quantity > MAX_QUANTITY:
        raise UserError(f"items[{index}]: quantity debe ser <= {MAX_QUANTITY}")
    description = str(item.get("description") or "")

    if item_type == "cylinder":
        if "cylinder_id" not in item:
            raise UserError(f"items[{index}]: falta cylinder_id")
        cylinder_id = _integer(index, "cylinder_id", item["cylinder_id"])
        return RequestedItem(quantity=quantity, description=description, cylinder_id=cylinder_id)

    if "list_price_id" not in item:
        raise UserError(f"items[{index}]: falta list_price_id")
    if is_prospect and "discount_pct" not in item:
        raise UserError(f"items[{index}]: falta discount_pct (requerido para prospectos)")
    return RequestedItem(
        quantity=quantity,
        description=description,
        list_price_id=str(item["list_price_id"]),
        discount_pct=item.get("discount_pct"),
    )


def _integer(index: int, field: str, value: object) -> int:
    refusal = UserError(f"items[{index}]: {field} debe ser un entero")
    # int() would quietly turn 2.9 into 2 and true into 1.
    if isinstance(value, bool) or (isinstance(value, float) and not value.is_integer()):
        raise refusal
    try:
        return int(value)  # type: ignore[call-overload]
    except (TypeError, ValueError):
        raise refusal from None
