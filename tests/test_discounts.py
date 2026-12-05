from __future__ import annotations

import sys
from pathlib import Path

import pytest

from quote_generator.utils.errors import UserError

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from quote_generator.utils.discounts import validate_prospect_discount  # noqa: E402


@pytest.mark.parametrize(
    ("format_code", "cap"),
    [("GAS05N", 0.23), ("GAS11N", 0.43), ("GAS15N", 0.43), ("GAS15VMA", 0.37), ("GAS45N", 0.38)],
)
def test_accepts_up_to_the_cap_as_the_app_sends_it(format_code, cap):
    # The app sends the typed percentage divided by 100.
    assert validate_prospect_discount(format_code, round(cap * 100) / 100) == cap
    assert validate_prospect_discount(format_code, 0) == 0.0


@pytest.mark.parametrize(
    ("format_code", "value", "message"),
    [
        ("GAS05N", 0.24, "máximo para Recarga 5 kilos es 23%"),
        ("GAS15N", 0.431, "máximo para Recarga 15 kilos es 43%"),
        ("GAS15VMA", 0.38, "máximo para Recarga VM Aluminio es 37%"),
        ("GAS45N", 1.5, "máximo para Recarga 45 kilos es 38%"),
        ("GAS99N", 0.01, "máximo para GAS99N es 0%"),
        ("GAS15N", -0.1, "entre 0"),
        ("GAS15N", float("nan"), "entre 0"),
        ("GAS15N", float("inf"), "entre 0"),
        ("GAS15N", "abc", "debe ser un número"),
        ("GAS15N", None, "debe ser un número"),
    ],
)
def test_refuses_anything_else(format_code, value, message):
    with pytest.raises(ValueError, match=message):
        validate_prospect_discount(format_code, value)


def test_a_discount_too_large_to_be_a_number_is_refused():
    with pytest.raises(UserError, match="debe ser un número"):
        validate_prospect_discount("GAS15N", 10**400)
