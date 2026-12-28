from fastapi import APIRouter, Query
from fastapi.responses import JSONResponse

from app.brand import get_brand
from app.core.config import settings
from app.core.ipc import ipc_state
from app.database.database import get_connection
from app.services.llm.freellmapi_client import freellmapi_client

router = APIRouter(prefix="/api", tags=["health"])


@router.get("/health")
async def health_check(challenge: str | None = Query(default=None)):
    db_ok = False
    db_detail = "ok"
    try:
        conn = get_connection()
        try:
            conn.execute("SELECT 1").fetchone()
            db_ok = True
        finally:
            conn.close()
    except Exception as exc:
        db_detail = str(exc)

    router_ok, router_detail = await freellmapi_client.ahealth_check()

    from app.core.redaction import secret_redactor
    from app.services.system_resources import evaluate_chroma_ram_warning

    chroma_ram_warning = evaluate_chroma_ram_warning()

    payload = {
        "status": "ok" if (db_ok and router_ok) else "degraded",
        "database": {
            "ok": db_ok,
            "path": str(settings.database_path),
            "detail": secret_redactor.redact(db_detail),
        },
        "freellmapi": {
            "ok": router_ok,
            "base_url": settings.normalized_freellmapi_base_url,
            "detail": secret_redactor.redact(router_detail),
        },
        "chroma_ram_warning": chroma_ram_warning,
    }

    headers: dict[str, str] = {}
    if challenge and ipc_state.is_ipc_mode_active():
        proof = ipc_state.compute_health_proof(challenge)
        if proof:
            headers[get_brand().health_proof_header] = proof

    return JSONResponse(content=payload, headers=headers)


@router.get("/health/loopback-preflight")
async def loopback_bbr2_preflight_endpoint():
    """Run a 128 KB loopback POST check to detect Windows 11 BBR2 loopback stalls (#2663)."""
    from app.services.llm.freellmapi_client import run_loopback_bbr2_preflight

    result = await run_loopback_bbr2_preflight()
    status_code = 200 if result.get("ok") else 503
    return JSONResponse(content=result, status_code=status_code)
