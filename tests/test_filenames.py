from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from quote_generator.utils.filenames import quote_filename  # noqa: E402


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("Panaderia", "cotizacion-42-panaderia.pdf"),
        ("Comercial Los Andes", "cotizacion-42-comercial-los-andes.pdf"),
        ("Panadería Ñuñoa S.A.", "cotizacion-42-panaderia-nunoa-s-a.pdf"),
        ('  Juan  & "Hijos" / Ltda. ', "cotizacion-42-juan-hijos-ltda.pdf"),
        ("***", "cotizacion-42-cliente.pdf"),
    ],
)
def test_quote_filename(name, expected):
    assert quote_filename(42, name) == expected
