from __future__ import annotations

import sys
from unittest.mock import MagicMock

import pytest

from quote_generator.app import run
from quote_generator.core.models import IssuerInfo
from quote_generator.core.quote_request import QuoteRequest, RequestedItem
from quote_generator.services import quotation_service as service
from quote_generator.supabase_client import CustomerData, ResolvedItem
from quote_generator.utils.errors import UserError

REQUEST = QuoteRequest(customer_id="c1", items=(RequestedItem(quantity=3, list_price_id="lp"),), notes=" nota ")
STEPS = ("fetch_issuer", "fetch_customer", "resolve_items", "next_quote_number",
         "render_quote_pdf", "save_quotation")


@pytest.fixture()
def steps(monkeypatch):
    """Every collaborator of the use case, recorded in call order on one mock."""
    mock = MagicMock()
    mock.fetch_issuer.return_value = IssuerInfo("A", "1", "Oficina", "Calle", "123", "a@b.cl")
    mock.fetch_customer.return_value = CustomerData(name="Acme SpA", rut="76.123.456-7")
    mock.resolve_items.return_value = [
        ResolvedItem("lp", "GAS15N", "", 3, 44101, 0.17),
        ResolvedItem(None, "GAS15N", "", 1, 33333, 0.0, cylinder_id=5, display_name="Cilindro 15 Kg"),
    ]
    mock.next_quote_number.return_value = 7
    for name in STEPS:
        monkeypatch.setattr(service, name, getattr(mock, name))
    return mock


def test_the_steps_run_in_order_and_the_quote_is_returned(steps):
    quote = service.create_quotation(REQUEST, "branch", "logo.png")

    assert [name for name, _args, _kwargs in steps.mock_calls] == list(STEPS)
    assert quote.number == 7
    assert quote.filename == "cotizacion-7-acme-spa.pdf"
    document = steps.render_quote_pdf.call_args.args[0]
    assert document.quote_number == "007"
    assert document.notes == "nota"
    assert [item.name for item in document.items] == ["GAS15N", "Cilindro 15 Kg"]
    assert steps.save_quotation.call_args.kwargs["branch_id"] == "branch"
    assert steps.save_quotation.call_args.kwargs["quote_date"] == document.issue_date


def test_totals_add_up_line_by_line(steps):
    totals = service.create_quotation(REQUEST, "branch", "logo.png").totals

    # 44101 * 0.83 = 36603.83 -> 36604 per unit, three units, plus one cylinder
    assert totals.total == 36604 * 3 + 33333
    assert totals.subtotal + totals.tax == totals.total


@pytest.mark.parametrize("failing", ["fetch_issuer", "fetch_customer", "resolve_items"])
def test_a_refusal_before_the_number_does_not_burn_one(steps, failing):
    getattr(steps, failing).side_effect = UserError("no")

    with pytest.raises(UserError):
        service.create_quotation(REQUEST, "branch", "logo.png")

    steps.next_quote_number.assert_not_called()
    steps.save_quotation.assert_not_called()


def test_a_quote_that_cannot_be_printed_is_not_saved(steps):
    steps.render_quote_pdf.side_effect = RuntimeError("font")

    with pytest.raises(RuntimeError):
        service.create_quotation(REQUEST, "branch", "logo.png")

    steps.save_quotation.assert_not_called()


def test_a_prospect_is_printed_from_the_request(steps):
    prospect = QuoteRequest(
        prospect_name="Pro Uno", prospect_rut="1-9", contact_name="Ana",
        items=(RequestedItem(quantity=1, list_price_id="lp", discount_pct=0.1),),
    )

    quote = service.create_quotation(prospect, "branch", "logo.png")

    steps.fetch_customer.assert_not_called()
    client = steps.render_quote_pdf.call_args.args[0].client
    assert (client.company_name, client.tax_id, client.contact_name) == ("Pro Uno", "1-9", "Ana")
    assert quote.filename == "cotizacion-7-pro-uno.pdf"


def test_the_quote_is_delivered_after_printing_and_before_saving(steps):
    service.create_quotation(REQUEST, "branch", "logo.png", deliver=steps.deliver)

    names = [name for name, _args, _kwargs in steps.mock_calls]
    assert names[-3:] == ["render_quote_pdf", "deliver", "save_quotation"]
    assert steps.deliver.call_args.args[0] == "cotizacion-7-acme-spa.pdf"


def test_a_quote_that_cannot_be_delivered_is_not_saved(steps):
    steps.deliver.side_effect = OSError("disk full")

    with pytest.raises(OSError):
        service.create_quotation(REQUEST, "branch", "logo.png", deliver=steps.deliver)

    steps.save_quotation.assert_not_called()


def test_the_command_line_does_not_save_a_quote_it_cannot_write(steps, monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "outputs").write_text("a file where the folder should be")
    monkeypatch.setattr(sys, "argv", [
        "quote-generator", "--customer-id", "c1", "--branch-id", "b", "--contact-name", "Ana",
        "--list-price-id", "lp", "--quantity", "1", "--description", "d",
    ])

    with pytest.raises(OSError):
        run()

    steps.save_quotation.assert_not_called()
