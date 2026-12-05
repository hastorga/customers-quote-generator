from __future__ import annotations

from datetime import date
from unittest.mock import MagicMock, patch

import pytest

from quote_generator.core.constants import COMPANY_NAME, COMPANY_TAX_ID
from quote_generator.core.quote_request import RequestedItem
from quote_generator.utils.errors import UserError
from quote_generator.supabase_client import (
    CustomerData,
    CylinderData,
    ResolvedItem,
    fetch_customer,
    fetch_cylinder,
    fetch_issuer,
    resolve_items,
    save_quotation,
)

BRANCH_ID = "3f2c1a9e-7b4d-4e61-9a0c-5d8e2f1b6c70"

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_response(data: object) -> MagicMock:
    """Build a minimal APIResponse-like mock."""
    resp = MagicMock()
    resp.data = data
    return resp


def _mock_chain(final_response: MagicMock) -> MagicMock:
    """Return a builder mock where every chained call returns itself
    and .execute() returns *final_response*."""
    chain = MagicMock()
    chain.select.return_value = chain
    chain.eq.return_value = chain
    chain.lte.return_value = chain
    chain.or_.return_value = chain
    chain.order.return_value = chain
    chain.limit.return_value = chain
    chain.single.return_value = chain
    chain.insert.return_value = chain
    chain.execute.return_value = final_response
    return chain


# ---------------------------------------------------------------------------
# fetch_customer
# ---------------------------------------------------------------------------

class TestFetchCustomer:
    def test_maps_row_to_customer_data(self):
        row_data = {"name": "Ingredion Chile S.A.", "rut": "96.845.100-6"}
        mock_client = MagicMock()
        mock_client.table.return_value = _mock_chain(_make_response(row_data))

        with patch("quote_generator.supabase_client._get_client", return_value=mock_client):
            result = fetch_customer("uuid-123")

        assert isinstance(result, CustomerData)
        assert result.name == "Ingredion Chile S.A."
        assert result.rut == "96.845.100-6"

    def test_queries_correct_table_and_id(self):
        row_data = {"name": "X", "rut": "1-9"}
        mock_client = MagicMock()
        chain = _mock_chain(_make_response(row_data))
        mock_client.table.return_value = chain

        with patch("quote_generator.supabase_client._get_client", return_value=mock_client):
            fetch_customer("my-uuid")

        mock_client.table.assert_called_once_with("customers")
        chain.select.assert_called_once_with("name, rut")
        chain.eq.assert_called_once_with("id", "my-uuid")


# ---------------------------------------------------------------------------
# fetch_issuer
# ---------------------------------------------------------------------------

class TestFetchIssuer:
    _COMPLETE = {
        "name": "Llay Llay",
        "office_name": "Consignación Abastible Llay Llay",
        "address": "Balmaceda 473, Llay Llay, Valparaíso",
        "phone": "34 2611498",
        "email": "contacto@abastible.cl",
        "footer_legal": "Abastible S.A. · Consignación Llay Llay · abastible.cl",
        "transfer_details": "Titular X · 1-9|Banco Y · Cta. 123",
    }

    def _client_returning(self, rows: list) -> MagicMock:
        mock_client = MagicMock()
        mock_client.table.return_value = _mock_chain(_make_response(rows))
        return mock_client

    def test_maps_branch_row_to_issuer(self):
        mock_client = self._client_returning([self._COMPLETE])

        with patch("quote_generator.supabase_client._get_client", return_value=mock_client):
            issuer = fetch_issuer(BRANCH_ID)

        assert issuer.office_name == "Consignación Abastible Llay Llay"
        assert issuer.address == "Balmaceda 473, Llay Llay, Valparaíso"
        assert issuer.phone == "34 2611498"
        assert issuer.email == "contacto@abastible.cl"
        assert issuer.footer_legal == "Abastible S.A. · Consignación Llay Llay · abastible.cl"

    def test_splits_transfer_details_into_printed_lines(self):
        mock_client = self._client_returning([self._COMPLETE])

        with patch("quote_generator.supabase_client._get_client", return_value=mock_client):
            issuer = fetch_issuer(BRANCH_ID)

        assert issuer.transfer_details == ("Titular X · 1-9", "Banco Y · Cta. 123")

    @pytest.mark.parametrize("empty", [None, "", "   "])
    def test_missing_transfer_details_is_allowed(self, empty):
        """Optional: the PDF prints placeholders instead of refusing the quote."""
        mock_client = self._client_returning([{**self._COMPLETE, "transfer_details": empty}])

        with patch("quote_generator.supabase_client._get_client", return_value=mock_client):
            issuer = fetch_issuer(BRANCH_ID)

        assert issuer.transfer_details == ()

    def test_company_identity_stays_constant(self):
        """company_name and tax_id are Abastible S.A.'s, not the branch's."""
        mock_client = self._client_returning([self._COMPLETE])

        with patch("quote_generator.supabase_client._get_client", return_value=mock_client):
            issuer = fetch_issuer(BRANCH_ID)

        assert issuer.company_name == COMPANY_NAME
        assert issuer.tax_id == COMPANY_TAX_ID

    def test_queries_the_requested_branch(self):
        mock_client = MagicMock()
        chain = _mock_chain(_make_response([self._COMPLETE]))
        mock_client.table.return_value = chain

        with patch("quote_generator.supabase_client._get_client", return_value=mock_client):
            fetch_issuer(BRANCH_ID)

        mock_client.table.assert_called_once_with("branches")
        chain.eq.assert_called_once_with("id", BRANCH_ID)

    def test_missing_footer_legal_is_allowed(self):
        row = {**self._COMPLETE, "footer_legal": None}
        mock_client = self._client_returning([row])

        with patch("quote_generator.supabase_client._get_client", return_value=mock_client):
            issuer = fetch_issuer(BRANCH_ID)

        assert issuer.footer_legal == ""

    @pytest.mark.parametrize("field", ["office_name", "address", "phone", "email"])
    @pytest.mark.parametrize("empty", [None, "", "   "], ids=["null", "blank", "whitespace"])
    def test_refuses_when_an_issuer_field_is_missing(self, field: str, empty):
        """Whitespace counts as missing: " " is truthy, and a quote with a blank
        address line is exactly the unattributable document the refusal exists for."""
        row = {**self._COMPLETE, field: empty}
        mock_client = self._client_returning([row])

        with patch("quote_generator.supabase_client._get_client", return_value=mock_client):
            with pytest.raises(ValueError, match="datos de emisor"):
                fetch_issuer(BRANCH_ID)

    def test_trims_surrounding_whitespace(self):
        row = {**self._COMPLETE, "office_name": "  Oficina X  ", "footer_legal": "   "}
        mock_client = self._client_returning([row])

        with patch("quote_generator.supabase_client._get_client", return_value=mock_client):
            issuer = fetch_issuer(BRANCH_ID)

        assert issuer.office_name == "Oficina X"
        # A whitespace-only footer must reach the PDF as absent, so the composed
        # fallback wins instead of printing a blank line.
        assert issuer.footer_legal == ""

    def test_refuses_when_branch_does_not_exist(self):
        mock_client = self._client_returning([])

        with patch("quote_generator.supabase_client._get_client", return_value=mock_client):
            with pytest.raises(ValueError, match="no existe"):
                fetch_issuer(BRANCH_ID)


    @pytest.mark.parametrize("bad_id", ["abc", "", 42, ["x"]])
    def test_refuses_a_malformed_branch_id_without_querying(self, bad_id):
        mock_client = self._client_returning([])

        with patch("quote_generator.supabase_client._get_client", return_value=mock_client):
            with pytest.raises(ValueError, match="identificador de sucursal"):
                fetch_issuer(bad_id)

        mock_client.table.assert_not_called()


# ---------------------------------------------------------------------------
# fetch_cylinder
# ---------------------------------------------------------------------------

class TestFetchCylinder:
    def test_maps_row_to_cylinder_data(self):
        row_data = {"id": 2, "name": "11 Kg", "cylinder_price": 85000, "format_code": "GAS11N"}
        mock_client = MagicMock()
        mock_client.table.return_value = _mock_chain(_make_response(row_data))

        with patch("quote_generator.supabase_client._get_client", return_value=mock_client):
            result = fetch_cylinder(2)

        assert isinstance(result, CylinderData)
        assert result.id == 2
        assert result.name == "11 Kg"
        assert result.cylinder_price == 85000
        assert result.format_code == "GAS11N"

    def test_raises_when_cylinder_price_is_null(self):
        row_data = {"id": 3, "name": "15 Kg", "cylinder_price": None, "format_code": "GAS15N"}
        mock_client = MagicMock()
        mock_client.table.return_value = _mock_chain(_make_response(row_data))

        with patch("quote_generator.supabase_client._get_client", return_value=mock_client):
            with pytest.raises(ValueError, match="no tiene precio de envase"):
                fetch_cylinder(3)


# ---------------------------------------------------------------------------
# resolve_items
# ---------------------------------------------------------------------------

class TestResolveItems:
    _REF = date(2026, 4, 24)

    def _setup_client(self, lp_data: dict, disc_data: list) -> MagicMock:
        mock_client = MagicMock()

        lp_chain = _mock_chain(_make_response([lp_data]))
        disc_chain = _mock_chain(_make_response(disc_data))

        # First call → list_prices, second call → customer_discounts
        mock_client.table.side_effect = [lp_chain, disc_chain]
        return mock_client

    def test_resolves_price_and_discount(self):
        lp_data = {"id": "lp-1", "format_code": "GAS-45", "price": 34450}
        disc_data = [{"discount": "20.5"}]
        mock_client = self._setup_client(lp_data, disc_data)

        with patch("quote_generator.supabase_client._get_client", return_value=mock_client):
            result = resolve_items(
                "cust-1",
                [RequestedItem(list_price_id="lp-1", quantity=10, description="Despacho")],
                self._REF,
            )

        assert len(result) == 1
        item = result[0]
        assert isinstance(item, ResolvedItem)
        assert item.format_code == "GAS-45"
        assert item.unit_price_with_tax == 34450
        assert item.discount_pct == 20.5
        assert item.quantity == 10
        assert item.description == "Despacho"
        assert item.cylinder_id is None

    def test_defaults_discount_to_zero_when_no_row(self):
        lp_data = {"id": "lp-2", "format_code": "GAS-11", "price": 11900}
        mock_client = self._setup_client(lp_data, disc_data=[])

        with patch("quote_generator.supabase_client._get_client", return_value=mock_client):
            result = resolve_items(
                "cust-no-discount",
                [RequestedItem(list_price_id="lp-2", quantity=1, description="Test")],
                self._REF,
            )

        assert result[0].discount_pct == 0.0

    def test_resolves_multiple_items(self):
        mock_client = MagicMock()
        lp1 = _mock_chain(_make_response([{"id": "lp-1", "format_code": "A", "price": 1000}]))
        disc1 = _mock_chain(_make_response([]))
        lp2 = _mock_chain(_make_response([{"id": "lp-2", "format_code": "B", "price": 2000}]))
        disc2 = _mock_chain(_make_response([{"discount": "10"}]))
        mock_client.table.side_effect = [lp1, disc1, lp2, disc2]

        with patch("quote_generator.supabase_client._get_client", return_value=mock_client):
            result = resolve_items(
                "cust-1",
                [
                    RequestedItem(list_price_id="lp-1", quantity=5, description="Item A"),
                    RequestedItem(list_price_id="lp-2", quantity=3, description="Item B"),
                ],
                self._REF,
            )

        assert len(result) == 2
        assert result[0].format_code == "A"
        assert result[1].format_code == "B"
        assert result[1].discount_pct == 10.0

    def test_prospect_refill_uses_request_discount(self):
        lp_data = {"id": "lp-1", "format_code": "GAS11N", "price": 11900}
        mock_client = MagicMock()
        mock_client.table.return_value = _mock_chain(_make_response([lp_data]))

        with patch("quote_generator.supabase_client._get_client", return_value=mock_client):
            result = resolve_items(
                None,
                [RequestedItem(list_price_id="lp-1", quantity=5, discount_pct=0.12, description="Gas")],
                self._REF,
                is_prospect=True,
            )

        assert result[0].discount_pct == 0.12
        # customer_discounts should NOT have been queried (only list_prices table)
        mock_client.table.assert_called_once_with("list_prices")

    def test_prospect_refill_over_the_cap_is_refused(self):
        lp_data = {"id": "lp-1", "format_code": "GAS45N", "price": 34450}
        mock_client = MagicMock()
        mock_client.table.return_value = _mock_chain(_make_response([lp_data]))

        with patch("quote_generator.supabase_client._get_client", return_value=mock_client):
            with pytest.raises(ValueError, match="38%"):
                resolve_items(
                    None,
                    [RequestedItem(list_price_id="lp-1", quantity=1, discount_pct=0.5)],
                    self._REF,
                    is_prospect=True,
                )

    @pytest.mark.parametrize("is_prospect", [False, True])
    def test_an_expired_price_is_refused_naming_the_item(self, is_prospect):
        valid = {"id": "lp-1", "format_code": "GAS11N", "price": 11900}
        chains = [_mock_chain(_make_response([valid]))]
        if not is_prospect:
            chains.append(_mock_chain(_make_response([])))
        chains.append(_mock_chain(_make_response([])))  # the second price is gone
        mock_client = MagicMock()
        mock_client.table.side_effect = chains
        items = [RequestedItem(list_price_id=price, quantity=1, discount_pct=0) for price in ("lp-1", "lp-old")]

        with patch("quote_generator.supabase_client._get_client", return_value=mock_client):
            with pytest.raises(UserError, match="ítem 2 ya no está vigente"):
                resolve_items("cust-1", items, self._REF, is_prospect=is_prospect)

    def test_cylinder_item_resolved_from_cylinders_table(self):
        cyl_data = {"id": 2, "name": "11 Kg", "cylinder_price": 85000, "format_code": "GAS11N"}
        mock_client = MagicMock()
        mock_client.table.return_value = _mock_chain(_make_response(cyl_data))

        with patch("quote_generator.supabase_client._get_client", return_value=mock_client):
            result = resolve_items(
                None,
                [RequestedItem(cylinder_id=2, quantity=1, description="Cilindro nuevo")],
                self._REF,
            )

        item = result[0]
        assert item.unit_price_with_tax == 85000
        assert item.discount_pct == 0.0
        assert item.cylinder_id == 2
        assert item.list_price_id is None
        assert item.format_code == "GAS11N"

    def test_discount_query_excludes_same_day_closed_records(self):
        # Regression: when a discount is changed today, the old row is closed with
        # valid_until = today and a new row opens with valid_from = today. The query
        # must treat valid_until as exclusive (gt, not gte) and pick the newest open
        # row, otherwise the stale discount leaks into the quotation.
        lp_data = {"id": "lp-1", "format_code": "GAS05N", "price": 16400}
        disc_chain = _mock_chain(_make_response([{"discount": "0.20"}]))
        lp_chain = _mock_chain(_make_response([lp_data]))
        mock_client = MagicMock()
        mock_client.table.side_effect = [lp_chain, disc_chain]

        ref = date(2026, 5, 27)
        with patch("quote_generator.supabase_client._get_client", return_value=mock_client):
            result = resolve_items(
                "cust-panquehue",
                [RequestedItem(list_price_id="lp-1", quantity=1, description="Recarga 5kg")],
                ref,
            )

        assert result[0].discount_pct == 0.20
        # valid_until must be exclusive so a row closed today is not considered active.
        disc_chain.or_.assert_called_once_with(f"valid_until.is.null,valid_until.gt.{ref.isoformat()}")
        disc_chain.order.assert_called_once_with("valid_from", desc=True)
        disc_chain.limit.assert_called_once_with(1)

    def test_list_price_query_uses_exclusive_valid_until(self):
        lp_data = {"id": "lp-1", "format_code": "GAS05N", "price": 16400}
        lp_chain = _mock_chain(_make_response([lp_data]))
        disc_chain = _mock_chain(_make_response([]))
        mock_client = MagicMock()
        mock_client.table.side_effect = [lp_chain, disc_chain]

        ref = date(2026, 5, 27)
        with patch("quote_generator.supabase_client._get_client", return_value=mock_client):
            resolve_items(
                "cust-1",
                [RequestedItem(list_price_id="lp-1", quantity=1, description="Recarga")],
                ref,
            )

        lp_chain.or_.assert_called_once_with(f"valid_until.is.null,valid_until.gt.{ref.isoformat()}")

    def test_cylinder_raises_when_price_not_set(self):
        cyl_data = {"id": 3, "name": "15 Kg", "cylinder_price": None, "format_code": "GAS15N"}
        mock_client = MagicMock()
        mock_client.table.return_value = _mock_chain(_make_response(cyl_data))

        with patch("quote_generator.supabase_client._get_client", return_value=mock_client):
            with pytest.raises(ValueError, match="no tiene precio de envase"):
                resolve_items(
                    None,
                    [RequestedItem(cylinder_id=3, quantity=1)],
                    self._REF,
                )


# ---------------------------------------------------------------------------
# save_quotation
# ---------------------------------------------------------------------------

class TestSaveQuotation:
    _DATE = date(2026, 12, 4)

    def _save(self, items, customer_id="cust-1", contact_name="X", notes=None, **kwargs):
        """Run save_quotation against a mocked client; returns (result, client)."""
        client = MagicMock()
        client.rpc.return_value.execute.return_value = _make_response("quot-uuid-1")
        with patch("quote_generator.supabase_client._get_client", return_value=client):
            result = save_quotation(
                42, customer_id, contact_name, items, notes,
                branch_id="branch-1", quote_date=self._DATE, **kwargs,
            )
        return result, client

    def test_returns_quotation_id(self):
        result, _client = self._save([ResolvedItem("lp-1", "GAS-45", "Despacho", 5, 34450, 0.1)])
        assert result == "quot-uuid-1"

    def test_writes_header_and_items_in_a_single_call(self):
        _result, client = self._save(
            [ResolvedItem("lp-1", "GAS-45", "Desc", 2, 10000, 0.0)],
            contact_name="María", notes="nota",
        )

        client.table.assert_not_called()
        client.rpc.assert_called_once()
        name, params = client.rpc.call_args.args
        assert name == "save_quotation"
        assert {key: value for key, value in params.items() if key != "p_items"} == {
            "p_number": 42,
            "p_date": "2026-12-04",
            "p_branch_id": "branch-1",
            "p_customer_id": "cust-1",
            "p_contact_name": "María",
            "p_notes": "nota",
            "p_prospect_name": None,
            "p_prospect_rut": None,
        }

    def test_sends_items_in_print_order(self):
        _result, client = self._save([
            ResolvedItem("lp-1", "A", "Desc A", 1, 1000, 0.0),
            ResolvedItem(None, "GAS11N", "Cilindro nuevo", 2, 85000, 0.0, cylinder_id=2),
        ])

        assert client.rpc.call_args.args[1]["p_items"] == [
            {"list_price_id": "lp-1", "cylinder_id": None, "format_code": "A",
             "description": "Desc A", "quantity": 1, "unit_price": 1000, "discount_pct": 0.0},
            {"list_price_id": None, "cylinder_id": 2, "format_code": "GAS11N",
             "description": "Cilindro nuevo", "quantity": 2, "unit_price": 85000, "discount_pct": 0.0},
        ]

    def test_notes_defaults_to_empty_string_when_none(self):
        _result, client = self._save([ResolvedItem("lp-1", "A", "", 1, 100, 0.0)])
        assert client.rpc.call_args.args[1]["p_notes"] == ""

    def test_prospect_quotation_saves_name_and_rut(self):
        _result, client = self._save(
            [ResolvedItem("lp-1", "GAS11N", "Gas 11 kg", 5, 11900, 0.12)],
            customer_id=None,
            prospect_name="Comercio El Roble",
            prospect_rut="12.345.678-9",
        )

        params = client.rpc.call_args.args[1]
        assert params["p_customer_id"] is None
        assert params["p_prospect_name"] == "Comercio El Roble"
        assert params["p_prospect_rut"] == "12.345.678-9"
