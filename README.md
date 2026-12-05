# Customers Quote Generator

Flask REST API that generates quote PDFs for Abastible S.A. (Chilean gas distributor).
Customer data, list prices, and discounts are fetched from Supabase; the resulting PDF is returned directly in the HTTP response.
Deployed as a serverless function on Vercel.

## Requirements

- Python 3.11+
- [uv](https://docs.astral.sh/uv/)
- A Supabase project with the required environment variables

## Environment variables

Create a `.env` file at the project root (not committed):

```
SUPABASE_URL=https://<project>.supabase.co
SUPABASE_SERVICE_KEY=<service_role_key>
SUPABASE_ANON_KEY=<anon_key>
# Refuse requests without a user token (401). On in production.
QUOTATION_REQUIRE_AUTH=true
```

### Caller authentication

`POST /generate_quotation` expects the signed-in user's Supabase access token in
`Authorization: Bearer <token>`. The function calls the `authorize_quotation` RPC with that
token and the anon key, so PostgREST verifies it and the database checks that the user has
customers access and that the customer, list prices and cylinders belong to their branch.
The quotation is saved under the branch the RPC returns; a `branch_id` in the body is
ignored. Refusals map to 401 (bad or missing token), 403 (role), 404 (row of another
branch) and 400 (malformed id).

### Prospect discount limits

A prospect quote sends its own `discount_pct` (a fraction). It is refused with a 400 above the
format's cap in `PROSPECT_DISCOUNT_CAPS` (`core/constants.py`), below 0, or for a format with no
cap on file. Customer quotes take the discount stored in the database.

### Error responses

Messages written for the person quoting (`UserError`) and caller refusals are returned as they
are. Any other failure is logged and answered with a generic 500, so database and configuration
details never reach the client.

## Installation

```bash
uv sync
```

## Running locally

> macOS reserves port 5000 for AirPlay Receiver. Use port 5001 instead.

```bash
uv run python api/index.py
```

The API will be available at `http://localhost:5001`.

### Generate a quote

A request needs the signed-in user's token when `QUOTATION_REQUIRE_AUTH=true` (as in
production); without that variable a `branch_id` in the body is enough.

```bash
curl -X POST http://localhost:5001/generate_quotation \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer <user access token>" \
  -d '{
    "customer_id": "<uuid>",
    "contact_name": "Contact Name",
    "notes": "Optional notes",
    "items": [
      { "list_price_id": "<uuid>", "quantity": 10, "description": "11 kg refill" },
      { "type": "cylinder", "cylinder_id": 5, "quantity": 1 }
    ]
  }' \
  --output quote.pdf
```

A prospect sends `prospect_name` and `prospect_rut` instead of `customer_id`, and a
`discount_pct` on every refill. The response is the PDF as `application/pdf`, named
`cotizacion-<number>-<customer-name>.pdf`.

## Project structure

```
api/
└── index.py              # Flask app: entry point for Vercel and local development

src/quote_generator/
├── core/
│   ├── models.py         # Frozen dataclasses: IssuerInfo, ClientInfo, QuoteItem, QuoteDocument
│   ├── quote_request.py  # Parses and validates what is asked of the service
│   └── constants.py      # Brand colors, Spanish UI strings, validity days, discount caps
├── services/
│   ├── quotation_service.py # Issues a quote: price, number, print and save
│   ├── pdf_service.py    # PDF layout and rendering with ReportLab
│   └── fonts.py          # Brand fonts, falling back to Helvetica
├── utils/
│   ├── pricing.py        # Tax-inclusive pricing calculations and CLP rounding
│   ├── discounts.py      # Prospect discount limits
│   ├── dates.py          # The business date, in Chile
│   ├── filenames.py      # Download name of a quote
│   ├── formatting.py     # Chilean currency formatters (dot thousands, comma decimal)
│   └── errors.py         # UserError: messages that may reach the client
├── supabase_client.py    # Authorizes the caller, reads prices and discounts, saves quotations
└── app.py                # CLI entry point (quote-generator)

assets/                   # Logos and fonts
tests/                    # Pytest suite
vercel.json               # Serverless deployment configuration
```

## Tests and types

```bash
uv run pytest
uv run pytest tests/test_pricing.py   # single file
uv run mypy
```

Both run on every pull request to `dev` and `main`.

## Deploying to Vercel

Vercel deploys on push: `main` goes to production, other branches get a preview.
`vercel.json` sends every path to the `api/index.py` function and bundles `src/` and `assets/`
with it. `SUPABASE_URL`, `SUPABASE_SERVICE_KEY`, `SUPABASE_ANON_KEY` and
`QUOTATION_REQUIRE_AUTH` are set in the Vercel project settings. The database functions the
service calls are migrations of the `abastible-sales-vue` repository.

## Pricing model

Unit prices stored in Supabase already include 19% VAT. `calculate_pricing()` discounts the
tax-included unit price, rounds it to the peso with ties going down (as SAP does) and
multiplies by the quantity. The net subtotal is derived from that line total and the VAT is
the remainder, so the printed rows always add up.
