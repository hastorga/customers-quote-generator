from __future__ import annotations

import os
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from functools import lru_cache
from typing import Any, cast
from uuid import UUID

from postgrest import SyncPostgrestClient
from postgrest.exceptions import APIError
from supabase import Client, create_client

from quote_generator.core.constants import COMPANY_NAME, COMPANY_TAX_ID, split_print_lines
from quote_generator.core.models import IssuerInfo
from quote_generator.core.quote_request import RequestedItem
from quote_generator.utils.discounts import validate_prospect_discount
from quote_generator.utils.errors import UserError


@lru_cache(maxsize=1)
def _get_client() -> Client:
    """The service-role client, built once per process.

    Reusing it keeps its connection open across queries and across requests served by the
    same instance. It holds no caller state: authorize_caller() builds its own client with
    the user's token.
    """
    url = os.environ["SUPABASE_URL"]
    key = os.environ["SUPABASE_SERVICE_KEY"]
    return create_client(url, key)


class CallerRejected(Exception):
    """The caller's token was refused, or it does not reach the requested rows."""

    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.message = message


# PostgREST codes for a missing, malformed, expired or badly signed JWT.
_TOKEN_ERROR_CODES = {"PGRST301", "PGRST302", "PGRST303"}


def authorize_caller(
    access_token: str,
    customer_id: str | None,
    list_price_ids: list[str],
    cylinder_ids: list[int],
) -> str:
    """Ask the database, as the caller, whether they may quote these rows.

    The request goes out with the caller's own token (and the anon key), so
    PostgREST verifies the signature and expiry and authorize_quotation() runs
    as that user: it checks the role matrix and that the customer, list prices
    and cylinders belong to the caller's branch. Returns that branch id, which
    is the only one the service writes under.
    """
    url = os.environ["SUPABASE_URL"]
    anon_key = os.environ["SUPABASE_ANON_KEY"]
    client = SyncPostgrestClient(
        f"{url}/rest/v1",
        headers={
            "apikey": anon_key,
            "Authorization": f"Bearer {access_token}",
            "Accept": "application/json",
            "Content-Type": "application/json",
        },
    )
    params: dict[str, Any] = {
        "p_customer_id": customer_id,
        "p_list_price_ids": list_price_ids,
        "p_cylinder_ids": cylinder_ids,
    }
    try:
        result = client.rpc("authorize_quotation", params).execute()
    except APIError as error:
        code = error.code or ""
        if code in _TOKEN_ERROR_CODES or "JWT" in (error.message or ""):
            raise CallerRejected(401, "sesión inválida o expirada") from error
        if code == "42501":
            raise CallerRejected(403, "sin permiso para generar cotizaciones") from error
        if code == "P0002":
            raise CallerRejected(404, "cliente, precio o cilindro no encontrado en la sucursal") from error
        if code == "22P02":
            raise CallerRejected(400, "identificador inválido") from error
        raise
    finally:
        client.session.close()

    branch_id = result.data
    if not branch_id:
        raise CallerRejected(403, "sin permiso para generar cotizaciones")
    return str(branch_id)


@dataclass
class CustomerData:
    name: str
    rut: str


@dataclass
class CylinderData:
    id: int
    name: str
    cylinder_price: int
    format_code: str


@dataclass
class ResolvedItem:
    list_price_id: str | None
    format_code: str
    description: str
    quantity: int
    unit_price_with_tax: int  # list_prices.price or cylinders.cylinder_price — already includes 19% VAT
    discount_pct: float       # 0.0 for cylinders; customer_discounts.discount or request value for refills
    cylinder_id: int | None = None
    display_name: str = ""    # human-readable name for PDF; empty = fall back to ITEM_NAMES lookup


def fetch_customer(customer_id: str) -> CustomerData:
    client = _get_client()
    row = (
        client.table("customers")
        .select("name, rut")
        .eq("id", customer_id)
        .single()
        .execute()
    )
    d = cast(dict[str, Any], row.data)
    return CustomerData(name=str(d["name"]), rut=str(d["rut"]))


# The office identity a quote must print. Every one of these is required: a
# quote missing its address or its reply-to email is unattributable, and that is
# worse than a quote that was not produced.
REQUIRED_ISSUER_FIELDS = ("office_name", "address", "phone", "email")


def fetch_issuer(branch_id: str) -> IssuerInfo:
    """Build the issuer letterhead from the branch that is issuing the quote.

    Refuses rather than falls back. A fallback here would print one branch's
    name, address and email on another branch's quote — a document that renders
    perfectly, reaches the customer, and routes their reply to the wrong office.
    Nothing about it looks wrong, so nobody catches it.

    The database will not let an active branch be missing these (see the
    ``branches_active_requires_issuer`` check), so reaching the refusal below
    means the branch is still being onboarded.
    """
    # Validate the shape before asking the database: PostgREST rejects a
    # non-UUID with an APIError ("invalid input syntax for type uuid"), which the
    # handler would surface as a 500 echoing the raw database message. A
    # malformed id is the caller's mistake and should read as a 400.
    try:
        UUID(str(branch_id))
    except ValueError:
        raise UserError("branch_id no es un identificador de sucursal válido") from None

    client = _get_client()
    row = (
        client.table("branches")
        .select("name, office_name, address, phone, email, footer_legal, transfer_details")
        .eq("id", branch_id)
        .limit(1)
        .execute()
    )
    # limit(1) rather than single(): a missing branch has to come back as an
    # empty list to be turned into the message below, not as a PostgREST error.
    rows = cast(list[dict[str, Any]], row.data or [])
    if not rows:
        raise UserError(f"La sucursal {branch_id} no existe")
    data = rows[0]

    # Strip before judging: a field holding only spaces is missing, but " " is
    # truthy in Python, so a bare falsiness test lets it through and the quote
    # prints a blank line where the address belongs. The database rejects the
    # same shape (branches_active_requires_issuer trims before testing); this
    # side has to agree with it, and it also guards the branches that are not
    # active yet, which the constraint deliberately does not reach.
    values = {
        field: str(data.get(field) or "").strip()
        for field in (*REQUIRED_ISSUER_FIELDS, "footer_legal", "transfer_details")
    }

    missing = [field for field in REQUIRED_ISSUER_FIELDS if not values[field]]
    if missing:
        raise UserError(
            f"La sucursal «{data.get('name') or branch_id}» no tiene datos de emisor "
            f"configurados ({', '.join(missing)}); no se puede emitir la cotización"
        )

    return IssuerInfo(
        company_name=COMPANY_NAME,
        tax_id=COMPANY_TAX_ID,
        office_name=values["office_name"],
        address=values["address"],
        phone=values["phone"],
        email=values["email"],
        footer_legal=values["footer_legal"],
        transfer_details=split_print_lines(values["transfer_details"]),
    )


def fetch_cylinder(cylinder_id: int) -> CylinderData:
    """Fetch a cylinder by ID. Raises UserError if cylinder_price is not set."""
    client = _get_client()
    row = (
        client.table("cylinders")
        .select("id, name, cylinder_price, format_code")
        .eq("id", cylinder_id)
        .single()
        .execute()
    )
    d = cast(dict[str, Any], row.data)
    if d["cylinder_price"] is None:
        raise UserError(f"El cilindro {cylinder_id} no tiene precio de envase definido")
    return CylinderData(
        id=int(d["id"]),
        name=str(d["name"]),
        cylinder_price=int(d["cylinder_price"]),
        format_code=str(d["format_code"]),
    )


def resolve_items(
    customer_id: str | None,
    items: Sequence[RequestedItem],
    reference_date: date,
    is_prospect: bool = False,
) -> list[ResolvedItem]:
    """Resolve prices and discounts for each item.

    Item kinds:
    - refill: looks up list_prices; discount from customer_discounts or the request.
    - cylinder: looks up cylinders.cylinder_price; discount is always 0.
    """
    client = _get_client()
    ref = reference_date.isoformat()
    resolved = []

    for position, item in enumerate(items, start=1):
        if item.cylinder_id is not None:
            cylinder = fetch_cylinder(item.cylinder_id)
            resolved.append(ResolvedItem(
                list_price_id=None,
                format_code=cylinder.format_code,
                description=item.description,
                quantity=item.quantity,
                unit_price_with_tax=cylinder.cylinder_price,
                discount_pct=0.0,
                cylinder_id=cylinder.id,
                display_name=f"Cilindro {cylinder.name}",
            ))
            continue

        # refill item
        list_price_id = item.list_price_id

        lp_row = (
            client.table("list_prices")
            .select("id, format_code, price")
            .eq("id", list_price_id)
            .lte("valid_from", ref)
            .or_(f"valid_until.is.null,valid_until.gt.{ref}")
            .limit(1)
            .execute()
        )
        # limit(1) rather than single(): a price that expired while the form was open has to
        # come back as an empty list, to be told to the user, not as a PostgREST error.
        lp_rows = cast(list[dict[str, Any]], lp_row.data or [])
        if not lp_rows:
            raise UserError(
                f"El precio del ítem {position} ya no está vigente. "
                "Recarga la página y vuelve a elegir el producto."
            )
        lp = lp_rows[0]
        format_code = str(lp["format_code"])
        unit_price = int(lp["price"])

        if is_prospect:
            discount_pct = validate_prospect_discount(format_code, item.discount_pct)
        else:
            disc_rows = (
                client.table("customer_discounts")
                .select("discount")
                .eq("customer_id", customer_id)
                .eq("format_code", format_code)
                .lte("valid_from", ref)
                .or_(f"valid_until.is.null,valid_until.gt.{ref}")
                .order("valid_from", desc=True)
                .limit(1)
                .execute()
            )
            disc_data = cast(list[dict[str, Any]], disc_rows.data)
            discount_pct = float(disc_data[0]["discount"]) if disc_data else 0.0

        resolved.append(ResolvedItem(
            list_price_id=list_price_id,
            format_code=format_code,
            description=item.description,
            quantity=item.quantity,
            unit_price_with_tax=unit_price,
            discount_pct=discount_pct,
        ))

    return resolved


def next_quote_number() -> int:
    """Take the next number from the sequence; a number taken is never given again."""
    result = _get_client().rpc("nextval_for_quote", {}).execute()
    return int(cast(int, result.data))


def save_quotation(
    number: int,
    customer_id: str | None,
    contact_name: str,
    resolved_items: list[ResolvedItem],
    notes: str | None,
    *,
    branch_id: str,
    quote_date: date,
    prospect_name: str | None = None,
    prospect_rut: str | None = None,
) -> str:
    """Store the quotation and its items, returning the new quotation id.

    The ``save_quotation`` database function writes both in one transaction, so a
    failure never leaves a quotation without its lines.

    ``quote_date`` is the date printed on the PDF. ``branch_id`` must be supplied
    explicitly: this service writes with the service-role key (no authenticated
    user), which has no current branch.
    """
    items: list[dict[str, Any]] = [
        {
            "list_price_id": item.list_price_id,
            "cylinder_id": item.cylinder_id,
            "format_code": item.format_code,
            "description": item.description,
            "quantity": item.quantity,
            "unit_price": item.unit_price_with_tax,
            "discount_pct": item.discount_pct,
        }
        for item in resolved_items
    ]
    result = _get_client().rpc(
        "save_quotation",
        {
            "p_number": number,
            "p_date": quote_date.isoformat(),
            "p_branch_id": branch_id,
            "p_customer_id": customer_id,
            "p_contact_name": contact_name,
            "p_notes": notes or "",
            "p_prospect_name": prospect_name,
            "p_prospect_rut": prospect_rut,
            "p_items": items,
        },
    ).execute()

    return str(result.data)
