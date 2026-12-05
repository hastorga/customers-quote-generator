from __future__ import annotations

import re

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


@pytest.mark.parametrize("quantity", [2.9, True, "2.5"])
def test_a_quantity_that_is_not_a_whole_number_is_refused(quantity):
    with pytest.raises(UserError, match="quantity debe ser un entero"):
        parse_quote_request({**CUSTOMER, "items": [{**REFILL, "quantity": quantity}]})


@pytest.mark.parametrize("cylinder_id", [5.9, True])
def test_a_cylinder_id_that_is_not_a_whole_number_is_refused(cylinder_id):
    with pytest.raises(UserError, match="cylinder_id debe ser un entero"):
        parse_quote_request({**CUSTOMER, "items": [{**CYLINDER, "cylinder_id": cylinder_id}]})


def test_a_whole_number_written_as_a_float_is_accepted():
    quote = parse_quote_request({**CUSTOMER, "items": [{**REFILL, "quantity": 2.0}]})

    assert quote.items[0].quantity == 2


def test_the_quantity_is_bounded():
    at_the_limit = parse_quote_request({**CUSTOMER, "items": [{**REFILL, "quantity": 100_000}]})
    assert at_the_limit.items[0].quantity == 100_000

    with pytest.raises(UserError, match=r"items\[0\]: quantity debe ser <= 100000"):
        parse_quote_request({**CUSTOMER, "items": [{**REFILL, "quantity": 100_001}]})


@pytest.mark.parametrize("field", ["prospect_name", "prospect_rut"])
def test_a_prospect_field_of_only_spaces_is_missing(field):
    with pytest.raises(UserError, match="se requiere customer_id"):
        parse_quote_request({**PROSPECT, field: "   "})


def test_text_that_says_something_is_kept_as_written():
    assert parse_quote_request({**CUSTOMER, "notes": "  nota  "}).notes == "  nota  "


@pytest.mark.parametrize(
    ("body", "detail"),
    [
        (None, "body: NoneType"),
        ({**CUSTOMER, "contact_name": 5}, "contact_name: int"),
        ({**CUSTOMER, "items": "ab"}, "items: str"),
        ({**CUSTOMER, "items": [REFILL, 1]}, r"items\[1\]: int"),
    ],
)
def test_an_invalid_request_says_what_failed_for_the_log_only(body, detail):
    with pytest.raises(UserError, match="^solicitud inválida$") as raised:
        parse_quote_request(body)

    assert re.fullmatch(detail, raised.value.detail)
