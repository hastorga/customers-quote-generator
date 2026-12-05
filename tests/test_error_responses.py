from __future__ import annotations

import logging
from unittest.mock import MagicMock

import pytest

from quote_generator.services import quotation_service as service
from test_caller_auth import _post, module, quote_pipeline  # noqa: F401  (fixtures)

SECRET = 'relation "public.customers" does not exist'
GENERIC = "No se pudo generar la cotización. Intenta de nuevo; si persiste, avisa al administrador."
AUTH = {"Authorization": "Bearer user-token"}


@pytest.fixture(autouse=True)
def authorized(module, monkeypatch):  # noqa: F811
    monkeypatch.setattr(module, "authorize_caller", MagicMock(return_value="branch"))


@pytest.mark.parametrize("failing", ["fetch_issuer", "save_quotation", "authorize_caller"])
@pytest.mark.parametrize("error", [RuntimeError(SECRET), ValueError(SECRET), TypeError(SECRET)])
def test_unexpected_failures_answer_a_generic_500_and_log_the_cause(
    module, monkeypatch, quote_pipeline, caplog, failing, error  # noqa: F811
):
    target = module if failing == "authorize_caller" else service
    monkeypatch.setattr(target, failing, MagicMock(side_effect=error))

    with caplog.at_level(logging.ERROR):
        response = _post(module, headers=AUTH)

    assert response.status_code == 500
    assert response.get_json() == {"error": GENERIC}
    assert response.headers["Access-Control-Allow-Origin"]
    assert SECRET in caplog.text


def test_messages_written_for_the_user_still_reach_them(module, monkeypatch, quote_pipeline):  # noqa: F811
    from quote_generator.utils.errors import UserError

    monkeypatch.setattr(
        service, "resolve_items", MagicMock(side_effect=UserError("El descuento máximo es 38%"))
    )

    response = _post(module, headers=AUTH)

    assert response.status_code == 400
    assert response.get_json() == {"error": "El descuento máximo es 38%"}


def test_a_malformed_body_does_not_echo_the_exception(module):  # noqa: F811
    response = _post(module, headers=AUTH, body={"customer_id": "c", "items": [1]})

    assert response.status_code == 400
    assert response.get_json() == {"error": "solicitud inválida"}


def test_the_log_says_which_field_made_a_request_invalid(module, caplog):  # noqa: F811
    with caplog.at_level(logging.WARNING):
        response = _post(module, headers=AUTH, body={"customer_id": "c", "contact_name": 5})

    assert response.get_json() == {"error": "solicitud inválida"}
    assert "contact_name: int" in caplog.text
