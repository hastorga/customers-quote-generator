from __future__ import annotations

import re
import unicodedata


def quote_filename(quote_number: int, customer_name: str) -> str:
    """Download name for a quote: cotizacion-<number>-<customer-name>.pdf.

    Accents are dropped and every other run of non-alphanumeric characters becomes
    a single hyphen, so the name is safe inside the Content-Disposition header.
    """
    ascii_name = (
        unicodedata.normalize("NFKD", customer_name).encode("ascii", "ignore").decode("ascii")
    )
    slug = re.sub(r"[^a-z0-9]+", "-", ascii_name.lower()).strip("-")
    return f"cotizacion-{quote_number}-{slug or 'cliente'}.pdf"
