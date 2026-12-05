from __future__ import annotations

import pytest

from quote_generator.core.quote_request import QuoteRequest, RequestedItem, parse_quote_request
from quote_generator.utils.errors import UserError

REFILL = {"list_price_id": "lp", "quantity": "2"}
CYLINDER = {"type": "cylinder", "cylinder_id": "5", "quantity": 1, "description": "nuevo"}
CUSTOMER = {"customer_id": "c1", "items": [REFILL]}
PROSPECT = {"prospect_name": "Pro", "prospect_rut": "1-9", "items": [{**REFILL, "discount_pct": 0.1}]}


def test_a_customer_request_is_typed_and_defaulted():
    quote = parse_quote_request({**CUSTOMER, "items": [REFILL, CYLINDER]})

    assert quote == QuoteRequest(
        customer_id="c1",
        items=(
            RequestedItem(quantity=2, list_price_id="lp"),
            RequestedItem(quantity=1, cylinder_id=5, description="nuevo"),
        ),
    )
    assert not quote.is_prospect
    assert quote.list_price_ids == ["lp"]
    assert quote.cylinder_ids == [5]


def test_a_prospect_request_keeps_the_discount_to_be_checked_against_its_format():
    quote = parse_quote_request(PROSPECT)

    assert quote.is_prospect
    assert quote.items[0].discount_pct == 0.1


def test_referenced_ids_are_unique_and_sorted():
    items = [{"list_price_id": value, "quantity": 1} for value in ("b", "a", "b")]

    assert parse_quote_request({**CUSTOMER, "items": items}).list_price_ids == ["a", "b"]


@pytest.mark.parametrize(
    ("body", "message"),
    [
        ({"items": [REFILL]}, "se requiere customer_id"),
        ({**CUSTOMER, "prospect_name": "x"}, "no se puede enviar customer_id"),
        ({**CUSTOMER, "items": []}, "lista no vacía"),
        ({**CUSTOMER, "items": [{**REFILL, "type": "z"}]}, r"items\[0\]: type"),
        ({**CUSTOMER, "items": [REFILL, {**REFILL, "quantity": 0}]}, r"items\[1\]: quantity debe ser > 0"),
        ({**CUSTOMER, "items": [{**REFILL, "quantity": "a"}]}, "quantity debe ser un entero"),
        ({**CUSTOMER, "items": [{**REFILL, "quantity": float("inf")}]}, "quantity debe ser un entero"),
        ({**CUSTOMER, "items": [{"quantity": 1}]}, "falta list_price_id"),
        ({**CUSTOMER, "items": [{"type": "cylinder", "quantity": 1}]}, "falta cylinder_id"),
        ({**CUSTOMER, "items": [{**CYLINDER, "cylinder_id": "a"}]}, "cylinder_id debe ser un entero"),
        ({**PROSPECT, "items": [REFILL]}, "falta discount_pct"),
    ],
)
def test_refusals_name_what_is_wrong(body, message):
    with pytest.raises(UserError, match=message):
        parse_quote_request(body)


@pytest.mark.parametrize(
    "body",
    [
        None,
        [1],
        "x",
        {**CUSTOMER, "items": "ab"},
        {**CUSTOMER, "items": 5},
        {**CUSTOMER, "items": [1]},
        {**CUSTOMER, "contact_name": 5},
        {**CUSTOMER, "notes": 5},
        {**PROSPECT, "prospect_name": 5},
    ],
)
def test_a_body_of_the_wrong_shape_is_an_invalid_request(body):
    with pytest.raises(UserError, match="solicitud inválida"):
        parse_quote_request(body)


def test_the_branch_is_only_required_when_asked_for():
    assert parse_quote_request(CUSTOMER).branch_id is None
    with pytest.raises(UserError, match="se requiere branch_id"):
        parse_quote_request(CUSTOMER, require_branch=True)
