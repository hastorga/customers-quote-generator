from __future__ import annotations

import logging
import os
import sys
import tempfile
from pathlib import Path

from flask import Flask, Response, jsonify, request

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

from quote_generator.core.constants import VALIDITY_DAYS
from quote_generator.core.models import ClientInfo, QuoteDocument, QuoteItem
from quote_generator.services.pdf_service import render_quote_pdf
from quote_generator.utils.customers import detect_is_company
from quote_generator.utils.dates import today_in_chile
from quote_generator.utils.errors import UserError
from quote_generator.utils.filenames import quote_filename
from quote_generator.supabase_client import (
    CallerRejected,
    _get_client,
    authorize_caller,
    fetch_customer,
    fetch_issuer,
    resolve_items,
    save_quotation,
)
from quote_generator.utils.pricing import PricingSummary, calculate_pricing

LOGO_PATH = str(Path(__file__).parent.parent / "assets" / "abastible-logo-positivo.png")
ALLOWED_ORIGINS = {
    "https://abastible-llayllay.vercel.app",
    "https://abastible-sales-vue-hastorgas-projects.vercel.app",
    "https://abastible-sales-vue-git-main-hastorgas-projects.vercel.app",
    "https://mi.abastible-llayllay.cl",
    "http://localhost:5173",
    "http://localhost:5001",
    "http://localhost:3000",
}

INTERNAL_ERROR_MESSAGE = (
    "No se pudo generar la cotización. Intenta de nuevo; si persiste, avisa al administrador."
)

app = Flask(__name__)


def _cors(response: Response) -> Response:
    """Echo the CORS headers back, but only to an origin on the allowlist.

    An origin that is not allowed gets no Access-Control-Allow-Origin at all.
    Naming some other allowed origin instead told the browser nothing it could
    use — it blocks on the mismatch either way — and because ALLOWED_ORIGINS is
    a set, which origin came back was not even stable between deploys.

    Vary: Origin goes out regardless, so a cache never hands one origin the
    response computed for another.
    """
    response.headers["Vary"] = "Origin"

    origin = request.headers.get("Origin", "")
    if origin in ALLOWED_ORIGINS:
        response.headers["Access-Control-Allow-Origin"] = origin
        response.headers["Access-Control-Allow-Methods"] = "POST, OPTIONS"
        response.headers["Access-Control-Allow-Headers"] = "Authorization, Content-Type"
        response.headers["Access-Control-Expose-Headers"] = "Content-Disposition"
    return response


@app.before_request
def _log_request() -> None:
    logger.info("→ %s %s", request.method, request.path)


@app.after_request
def _log_response(response: Response) -> Response:
    logger.info("← %s %s %s", request.method, request.path, response.status_code)
    return _cors(response)


@app.errorhandler(404)
def _not_found(e: Exception) -> tuple[Response, int]:
    logger.warning("404 %s %s", request.method, request.path)
    return jsonify({"error": "ruta no encontrada"}), 404


@app.errorhandler(405)
def _method_not_allowed(e: Exception) -> tuple[Response, int]:
    logger.warning("405 %s %s", request.method, request.path)
    return jsonify({"error": "método no permitido"}), 405


@app.errorhandler(500)
def _internal_error(e: Exception) -> tuple[Response, int]:
    # Flask has already logged the exception and its traceback.
    return jsonify({"error": INTERNAL_ERROR_MESSAGE}), 500


def _validate_items(items: list[dict], is_prospect: bool) -> str | None:
    if not items:
        return "items debe ser una lista no vacía"
    for i, it in enumerate(items):
        item_type = str(it.get("type") or "refill")
        if item_type not in ("refill", "cylinder"):
            return f"items[{i}]: type debe ser 'refill' o 'cylinder'"

        try:
            qty = int(it.get("quantity", 0))
        except (TypeError, ValueError):
            return f"items[{i}]: quantity debe ser un entero"
        if qty <= 0:
            return f"items[{i}]: quantity debe ser > 0"

        if item_type == "refill":
            if "list_price_id" not in it:
                return f"items[{i}]: falta list_price_id"
            if is_prospect and "discount_pct" not in it:
                return f"items[{i}]: falta discount_pct (requerido para prospectos)"
        elif item_type == "cylinder":
            if "cylinder_id" not in it:
                return f"items[{i}]: falta cylinder_id"
            try:
                int(it["cylinder_id"])
            except (TypeError, ValueError):
                return f"items[{i}]: cylinder_id debe ser un entero"
    return None


def _require_auth() -> bool:
    """Whether a request without a user token is refused.

    Off while the app is rolled out to send the token, so older clients keep
    working; set QUOTATION_REQUIRE_AUTH=true in Vercel once they are gone.
    A token that is sent is always verified, whatever this says.
    """
    return os.environ.get("QUOTATION_REQUIRE_AUTH", "").strip().lower() == "true"


def _bearer_token() -> str | None:
    scheme, _, token = request.headers.get("Authorization", "").partition(" ")
    token = token.strip()
    return token if scheme.lower() == "bearer" and token else None


def _referenced_ids(items: list[dict]) -> tuple[list[str], list[int]]:
    list_price_ids = sorted({
        str(it["list_price_id"]) for it in items if str(it.get("type") or "refill") == "refill"
    })
    cylinder_ids = sorted({int(it["cylinder_id"]) for it in items if it.get("type") == "cylinder"})
    return list_price_ids, cylinder_ids


@app.route("/generate_quotation", methods=["OPTIONS"])
def options():
    return _cors(Response())


@app.route("/generate_quotation", methods=["POST"])
def generate_quotation():
    access_token = _bearer_token()
    if access_token is None and _require_auth():
        return _cors(jsonify({"error": "se requiere iniciar sesión"})), 401

    try:
        body = request.get_json(force=True)
        branch_id: str | None = body.get("branch_id") or None
        customer_id: str | None = body.get("customer_id") or None
        prospect_name: str | None = body.get("prospect_name") or None
        prospect_rut: str | None = body.get("prospect_rut") or None
        contact_name: str = body.get("contact_name") or ""
        notes: str | None = body.get("notes")
        items: list[dict] = body.get("items") or []

        is_prospect = customer_id is None

        if not branch_id and access_token is None:
            return _cors(jsonify({"error": "se requiere branch_id"})), 400
        if is_prospect and not (prospect_name and prospect_rut):
            return _cors(jsonify({"error": "se requiere customer_id o (prospect_name + prospect_rut)"})), 400
        if not is_prospect and (prospect_name or prospect_rut):
            return _cors(jsonify({"error": "no se puede enviar customer_id junto a prospect_name/prospect_rut"})), 400

        error = _validate_items(items, is_prospect)
        if error:
            return _cors(jsonify({"error": error})), 400
    except (KeyError, TypeError):
        logger.warning("Cuerpo de la solicitud inválido", exc_info=True)
        return _cors(jsonify({"error": "solicitud inválida"})), 400

    if access_token is not None:
        # The branch comes from the caller's token, never from the body (#812).
        list_price_ids, cylinder_ids = _referenced_ids(items)
        try:
            caller_branch_id = authorize_caller(access_token, customer_id, list_price_ids, cylinder_ids)
        except CallerRejected as e:
            logger.warning("Cotización rechazada (%s): %s", e.status, e.message)
            return _cors(jsonify({"error": e.message})), e.status
        if branch_id and branch_id != caller_branch_id:
            logger.warning("branch_id del body (%s) ignorado; se usa el del token", branch_id)
        branch_id = caller_branch_id
    else:
        logger.warning("Cotización sin token de usuario (QUOTATION_REQUIRE_AUTH desactivado)")

    try:
        today = today_in_chile()

        # Before anything else: an unconfigured branch must not get as far as a
        # quote number, which nextval_for_quote would burn on a document that is
        # never issued. fetch_issuer raises UserError, which the handler below
        # turns into a 400 the operator can act on.
        issuer = fetch_issuer(branch_id)

        if is_prospect:
            client_info = ClientInfo(
                company_name=prospect_name,  # type: ignore[arg-type]
                tax_id=prospect_rut,         # type: ignore[arg-type]
                contact_name=contact_name,
                is_company=detect_is_company(prospect_rut, prospect_name),  # type: ignore[arg-type]
            )
        else:
            customer = fetch_customer(customer_id)  # type: ignore[arg-type]
            client_info = ClientInfo(
                company_name=customer.name,
                tax_id=customer.rut,
                contact_name=contact_name,
                is_company=detect_is_company(customer.rut, customer.name),
            )

        resolved = resolve_items(customer_id, items, today, is_prospect=is_prospect)

        rpc_result = _get_client().rpc("nextval_for_quote", {}).execute()
        quote_number = int(rpc_result.data)  # type: ignore

        quote_items: list[QuoteItem] = []
        total_subtotal = 0
        total_gross = 0
        for r in resolved:
            qi = QuoteItem(
                name=r.display_name or r.format_code,
                quantity=r.quantity,
                description=r.description,
                unit_price_with_tax=r.unit_price_with_tax,
                discount_percent=r.discount_pct,
            )
            line = calculate_pricing(qi.quantity, qi.unit_price_with_tax, qi.discount_percent)
            total_subtotal += line.subtotal
            total_gross += line.total
            quote_items.append(qi)

        # The total is the sum of the tax-included line totals, so it matches SAP
        # exactly; the tax is the remainder, so the printed rows always add up.
        total_tax = total_gross - total_subtotal
        totals = PricingSummary(
            unit_price_net=0.0,
            unit_price_gross_discounted=0,
            subtotal=total_subtotal,
            tax=total_tax,
            total=total_gross,
        )

        with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as tmp:
            tmp_path = tmp.name

        document = QuoteDocument(
            quote_number=str(quote_number).zfill(3),
            issue_date=today,
            issuer=issuer,
            client=client_info,
            items=quote_items,
            logo_path=LOGO_PATH,
            output_path=tmp_path,
            validity_days=VALIDITY_DAYS,
            notes=(notes or "").strip(),
        )
        render_quote_pdf(document, totals)
        with open(tmp_path, "rb") as f:
            pdf_bytes = f.read()
        os.unlink(tmp_path)

        save_quotation(
            quote_number,
            customer_id,
            contact_name,
            resolved,
            notes,
            branch_id=branch_id,
            quote_date=today,
            prospect_name=prospect_name,
            prospect_rut=prospect_rut,
        )

        filename = quote_filename(quote_number, client_info.company_name)
        response = Response(
            pdf_bytes,
            mimetype="application/pdf",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )
        return _cors(response)

    except UserError as e:
        return _cors(jsonify({"error": str(e)})), 400


if __name__ == "__main__":
    app.run(port=5001, debug=True)
