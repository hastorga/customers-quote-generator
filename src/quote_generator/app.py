from __future__ import annotations

import argparse
from pathlib import Path

from quote_generator.core.quote_request import parse_quote_request
from quote_generator.services.quotation_service import create_quotation
from quote_generator.utils.formatting import format_clp_int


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
    quote = create_quotation(request, args.branch_id, logo_path="assets/abastible-logo-positivo.png")

    output_path = Path("outputs") / quote.filename
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_bytes(quote.pdf)

    print(f"PDF generado: {output_path}")
    print(f"Subtotal: $ {format_clp_int(quote.totals.subtotal)}")
    print(f"IVA 19%:  $ {format_clp_int(quote.totals.tax)}")
    print(f"Total:    $ {format_clp_int(quote.totals.total)}")


if __name__ == "__main__":
    run()
