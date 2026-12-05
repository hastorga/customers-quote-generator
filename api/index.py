from __future__ import annotations

import logging
import os
import sys
from pathlib import Path

from flask import Flask, Response, jsonify, request

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

from quote_generator.core.quote_request import parse_quote_request
from quote_generator.services.quotation_service import create_quotation
from quote_generator.supabase_client import CallerRejected, authorize_caller
from quote_generator.utils.errors import UserError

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


@app.errorhandler(UserError)
def _refused(e: UserError) -> tuple[Response, int]:
    logger.warning("Solicitud rechazada: %s%s", e, f" ({e.detail})" if e.detail else "")
    return jsonify({"error": str(e)}), 400


@app.errorhandler(CallerRejected)
def _caller_rejected(e: CallerRejected) -> tuple[Response, int]:
    logger.warning("Cotización rechazada (%s): %s", e.status, e.message)
    return jsonify({"error": e.message}), e.status


@app.errorhandler(500)
def _internal_error(e: Exception) -> tuple[Response, int]:
    # Flask has already logged the exception and its traceback.
    return jsonify({"error": INTERNAL_ERROR_MESSAGE}), 500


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


@app.route("/generate_quotation", methods=["OPTIONS"])
def options():
    return Response()


@app.route("/generate_quotation", methods=["POST"])
def generate_quotation():
    access_token = _bearer_token()
    if access_token is None and _require_auth():
        return jsonify({"error": "se requiere iniciar sesión"}), 401

    # silent: a body that is not JSON comes back as None and is refused like any other.
    quote = parse_quote_request(
        request.get_json(force=True, silent=True), require_branch=access_token is None
    )

    if access_token is None:
        logger.warning("Cotización sin token de usuario (QUOTATION_REQUIRE_AUTH desactivado)")
        branch_id = quote.branch_id
        assert branch_id is not None  # require_branch above
    else:
        # The branch comes from the caller's token, never from the body (#812).
        branch_id = authorize_caller(
            access_token, quote.customer_id, quote.list_price_ids, quote.cylinder_ids
        )
        if quote.branch_id and quote.branch_id != branch_id:
            logger.warning("branch_id del body (%s) ignorado; se usa el del token", quote.branch_id)

    issued = create_quotation(quote, branch_id, logo_path=LOGO_PATH)
    return Response(
        issued.pdf,
        mimetype="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{issued.filename}"'},
    )


if __name__ == "__main__":
    app.run(port=5001, debug=True)
