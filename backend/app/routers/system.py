"""Settings, health, Google Calendar OAuth and reminder controls."""
from __future__ import annotations

import json
import logging

from html import escape

from fastapi import APIRouter, Body, HTTPException, Query
from fastapi.responses import HTMLResponse

from ..config import settings
from ..schemas import SettingsIn, SettingsOut
from ..services import calendar_service, email_service, reminder_scheduler
from ..services.settings_store import get_setting, set_setting

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api", tags=["system"])


@router.get("/health")
def health() -> dict:
    return {
        "status": "ok",
        "llm_provider": settings.llm_provider,
        "llm_model": _model_name(),
        "llm_ready": settings.llm_provider != "none",
        "llm_last_turn": _last_route(),
        "email_configured": settings.email_configured,
        "google_calendar_configured": calendar_service.is_configured(),
        "google_calendar_connected": calendar_service.is_connected(),
    }


@router.get("/llm/check")
async def llm_check() -> dict:
    """Is the self-hosted model really serving traffic, or are we on Gemini?

    ``llm_model`` elsewhere describes configuration. This describes reality:
    whether the box answers, whether the configured model is on it, and which
    model actually served the most recent turn.

    Lists models only. It never loads one, so it is cheap to call mid-demo.
    """
    from ..agents.ollama_llm import check_endpoint

    payload: dict = {
        "provider": settings.llm_provider,
        "configured": _model_name(),
        "last_turn": _last_route(),
    }
    if not settings.ollama_configured:
        payload["self_hosted"] = {
            "reachable": False,
            "error": "No OLLAMA_BASE_URL / OLLAMA_MODEL set in backend/.env.",
        }
        return payload

    payload["self_hosted"] = await check_endpoint(
        settings.ollama_base_url, settings.ollama_model
    )
    return payload


@router.get("/settings", response_model=SettingsOut)
def get_settings_route() -> SettingsOut:
    return SettingsOut(
        reminder_email=get_setting("reminder_email"),
        timezone=get_setting("timezone"),
        llm_provider=settings.llm_provider,
        llm_model=_model_name(),
        email_configured=settings.email_configured,
        google_calendar_connected=calendar_service.is_connected(),
        google_configured=calendar_service.is_configured(),
    )


@router.put("/settings", response_model=SettingsOut)
def update_settings(payload: SettingsIn) -> SettingsOut:
    if payload.reminder_email is not None:
        set_setting("reminder_email", payload.reminder_email.strip())
    if payload.timezone is not None and payload.timezone.strip():
        set_setting("timezone", payload.timezone.strip())
    return get_settings_route()


@router.post("/settings/test-email")
def test_email(payload: dict = Body(default={})) -> dict:
    result = email_service.send_email(
        "MedAssist AI — test reminder",
        email_service.test_email_html(),
        to=(payload or {}).get("email"),
    )
    if not result["ok"]:
        raise HTTPException(502, result["error"])
    return {"sent": True, "to": result["to"]}


@router.post("/reminders/run-now")
def run_reminders_now() -> dict:
    """Force a reminder sweep — handy for demos and for verifying SMTP."""
    return reminder_scheduler.run_due_reminders()


# ── Google Calendar OAuth ────────────────────────────────────────────────────

@router.get("/google/status")
def google_status() -> dict:
    return {
        "configured": calendar_service.is_configured(),
        "connected": calendar_service.is_connected(),
        "redirect_uri": settings.google_redirect_uri,
    }


@router.get("/google/auth-url")
def google_auth_url() -> dict:
    url = calendar_service.build_auth_url()
    if not url:
        raise HTTPException(
            400,
            "Google OAuth isn't configured. Add GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET "
            "to backend/.env, or place client_secret.json in backend/credentials/.",
        )
    return {"url": url}


@router.get("/google/callback", response_class=HTMLResponse)
def google_callback(
    code: str | None = Query(None), error: str | None = Query(None)
) -> HTMLResponse:
    """OAuth landing page — closes itself and tells the opener the result."""
    if error:
        return _callback_page(False, f"Google returned: {error}")
    if not code:
        return _callback_page(False, "No authorization code was returned.")
    try:
        calendar_service.exchange_code(code)
    except Exception as exc:  # noqa: BLE001
        log.exception("Google OAuth exchange failed")
        return _callback_page(False, f"{type(exc).__name__}: {exc}")
    return _callback_page(True, "Google Calendar is connected.")


@router.post("/google/disconnect")
def google_disconnect() -> dict:
    calendar_service.disconnect()
    return {"connected": False}


def _callback_page(success: bool, message: str) -> HTMLResponse:
    # `message` can carry a raw `error` query parameter straight from the URL,
    # so it must be escaped — otherwise ?error=<img src=x onerror=...> executes
    # on the API origin, in a page that also holds a window.opener handle.
    safe_message = escape(str(message))
    icon = "✅" if success else "⚠️"
    tint = "#0d9488" if success else "#dc2626"
    html = f"""<!doctype html>
<html><head><meta charset="utf-8"><title>MedAssist — Google Calendar</title></head>
<body style="margin:0;display:grid;place-items:center;height:100vh;background:#f1f5f9;
             font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif">
  <div style="background:#fff;padding:40px 48px;border-radius:20px;text-align:center;
              box-shadow:0 8px 30px rgba(15,23,42,.10);max-width:420px">
    <div style="font-size:44px;line-height:1">{icon}</div>
    <h1 style="font-size:19px;margin:14px 0 6px;color:{tint}">
      {"Connected" if success else "Connection failed"}
    </h1>
    <p style="color:#64748b;font-size:14px;margin:0 0 18px;line-height:1.5">{safe_message}</p>
    <p style="color:#94a3b8;font-size:12px;margin:0">You can close this window.</p>
  </div>
  <script>
    try {{ window.opener && window.opener.postMessage(
        {{source:"medassist-google", success:{str(success).lower()}}}, {_app_origin_js()}); }} catch (e) {{}}
    setTimeout(function () {{ window.close(); }}, 2200);
  </script>
</body></html>"""
    return HTMLResponse(html)


def _app_origin_js() -> str:
    """JS string literal for the frontend origin — avoids postMessage to "*"."""
    origins = settings.cors_origin_list
    return json.dumps(origins[0]) if origins else '"*"'


def _last_route() -> dict:
    """Which model actually served the last turn, if anything has run yet."""
    try:
        from ..agents.ollama_llm import LAST_ROUTE, LAST_TURN_MODELS
    except Exception:  # noqa: BLE001 — routing is optional; status must not 500
        return {}
    calls = list(LAST_TURN_MODELS)
    return {
        **LAST_ROUTE,
        "calls_this_turn": len(calls),
        "models_this_turn": sorted(set(calls)),
    }


def _model_name() -> str:
    """Human label for whichever backend is actually serving requests."""
    provider = settings.llm_provider
    if provider == "gemini+ollama":
        return f"{settings.ollama_model} (self-hosted) + {settings.gemini_model} for vision"
    if provider == "gemini":
        return settings.gemini_model
    if provider == "ollama":
        return f"{settings.ollama_model} (self-hosted)"
    if provider == "openai":
        return settings.openai_model
    return ""
