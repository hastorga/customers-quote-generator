"""Issuing a quote: the one use case behind both the API and the command line."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from io import BytesIO

from quote_generator.core.constants import VALIDITY_DAYS
from quote_generator.core.models import ClientInfo, QuoteDocument, QuoteItem
from quote_generator.core.quote_request import QuoteRequest
from quote_generator.services.pdf_service import render_quote_pdf
from quote_generator.supabase_client import (
    fetch_customer,
    fetch_issuer,
    next_quote_number,
    resolve_items,
    save_quotation,
)
from quote_generator.utils.dates import today_in_chile
from quote_generator.utils.filenames import quote_filename
from quote_generator.utils.pricing import PricingSummary, calculate_pricing


@dataclass(frozen=True)
class IssuedQuote:
    number: int
    filename: str
    pdf: bytes
    totals: PricingSummary


def create_quotation(
    request: QuoteRequest,
    branch_id: str,
    logo_path: str,
    deliver: Callable[[str, bytes], None] | None = None,
) -> IssuedQuote:
    """Price, number, print and save a quote for a branch the caller may write under.

    deliver(filename, pdf) runs before the quote is saved, for a caller that has to put the
    document somewhere that can fail: a quote is never recorded without its document.
    """
    today = today_in_chile()

    # Everything that can refuse the request runs before the number is taken, because
    # nextval_for_quote would burn it on a document that is never issued.
    issuer = fetch_issuer(branch_id)
    client = _client_info(request)
    resolved = resolve_items(request.customer_id, request.items, today, is_prospect=request.is_prospect)

    number = next_quote_number()
    items = [
        QuoteItem(
            name=line.display_name or line.format_code,
            quantity=line.quantity,
            description=line.description,
            unit_price_with_tax=line.unit_price_with_tax,
            discount_percent=line.discount_pct,
        )
        for line in resolved
    ]
    totals = _totals(items)

    pdf = BytesIO()
    document = QuoteDocument(
        quote_number=str(number).zfill(3),
        issue_date=today,
        issuer=issuer,
        client=client,
        items=items,
        logo_path=logo_path,
        output=pdf,
        validity_days=VALIDITY_DAYS,
        notes=(request.notes or "").strip(),
    )
    render_quote_pdf(document, totals)
    filename = quote_filename(number, client.company_name)
    if deliver is not None:
        deliver(filename, pdf.getvalue())

    save_quotation(
        number,
        request.customer_id,
        request.contact_name,
        resolved,
        request.notes,
        branch_id=branch_id,
        quote_date=today,
        prospect_name=request.prospect_name,
        prospect_rut=request.prospect_rut,
    )

    return IssuedQuote(
        number=number,
        filename=filename,
        pdf=pdf.getvalue(),
        totals=totals,
    )


def _client_info(request: QuoteRequest) -> ClientInfo:
    if request.customer_id is None:
        # parse_quote_request guarantees both for a prospect.
        assert request.prospect_name and request.prospect_rut
        return ClientInfo(request.prospect_name, request.prospect_rut, request.contact_name)
    customer = fetch_customer(request.customer_id)
    return ClientInfo(customer.name, customer.rut, request.contact_name)


def _totals(items: list[QuoteItem]) -> PricingSummary:
    """The total is the sum of the tax-included line totals, so it matches SAP exactly;
    the tax is the remainder, so the printed rows always add up."""
    lines = [
        calculate_pricing(item.quantity, item.unit_price_with_tax, item.discount_percent)
        for item in items
    ]
    subtotal = sum(line.subtotal for line in lines)
    total = sum(line.total for line in lines)
    return PricingSummary(
        unit_price_net=0.0,
        unit_price_gross_discounted=0,
        subtotal=subtotal,
        tax=total - subtotal,
        total=total,
    )
