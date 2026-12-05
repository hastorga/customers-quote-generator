from __future__ import annotations

import argparse
from pathlib import Path

from quote_generator.core.quote_request import parse_quote_request
from quote_generator.services.quotation_service import create_quotation
from quote_generator.utils.formatting import format_clp_int


OUTPUT_DIR = Path("outputs")


def _write(filename: str, pdf: bytes) -> None:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUTPUT_DIR / filename).write_bytes(pdf)


def run() -> None:
    parser = argparse.ArgumentParser(description="Genera una cotización PDF desde Supabase")
    parser.add_argument("--customer-id", required=True, help="UUID del cliente en Supabase")
    parser.add_argument("--branch-id", required=True, help="UUID de la sucursal (branch) en Supabase")
    parser.add_argument("--contact-name", required=True, help="Nombre del contacto")
    parser.add_argument("--list-price-id", required=True, help="UUID del precio en list_prices")
    parser.add_argument("--quantity", type=int, required=True, help="Cantidad de unidades")
    parser.add_argument("--description", required=True, help="Descripción del ítem en el PDF")
    parser.add_argument("--notes", default=None, help="Notas opcionales para la cotización")
    args = parser.parse_args()

    request = parse_quote_request({
        "customer_id": args.customer_id,
        "contact_name": args.contact_name,
        "notes": args.notes,
        "items": [{
            "list_price_id": args.list_price_id,
            "quantity": args.quantity,
            "description": args.description,
        }],
    })
    quote = create_quotation(
        request, args.branch_id, logo_path="assets/abastible-logo-positivo.png", deliver=_write
    )

    print(f"PDF generado: {OUTPUT_DIR / quote.filename}")
    print(f"Subtotal: $ {format_clp_int(quote.totals.subtotal)}")
    print(f"IVA 19%:  $ {format_clp_int(quote.totals.tax)}")
    print(f"Total:    $ {format_clp_int(quote.totals.total)}")


if __name__ == "__main__":
    run()
