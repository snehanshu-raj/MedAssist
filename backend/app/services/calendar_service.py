"""Google Calendar integration + a universal .ics fallback.

Design note: Google OAuth is optional. When it isn't configured the app still
works — the user downloads an .ics file that imports into Google Calendar,
Apple Calendar or Outlook. Nothing in the product hard-depends on OAuth.
"""
from __future__ import annotations

import json
import logging
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path

from ..config import CREDENTIALS_DIR, settings
from .settings_store import get_timezone

log = logging.getLogger(__name__)

SCOPES = ["https://www.googleapis.com/auth/calendar.events"]
TOKEN_PATH = CREDENTIALS_DIR / "token.json"
CLIENT_SECRET_PATH = CREDENTIALS_DIR / "client_secret.json"

_WEEKDAY_RRULE = ["MO", "TU", "WE", "TH", "FR", "SA", "SU"]


# ── OAuth plumbing ───────────────────────────────────────────────────────────

def _client_config() -> dict | None:
    """Prefer .env values; fall back to a downloaded client_secret.json."""
    if settings.google_client_id and settings.google_client_secret:
        return {
            "web": {
                "client_id": settings.google_client_id,
                "client_secret": settings.google_client_secret,
                "auth_uri": "https://accounts.google.com/o/oauth2/auth",
                "token_uri": "https://oauth2.googleapis.com/token",
                "redirect_uris": [settings.google_redirect_uri],
            }
        }
    if CLIENT_SECRET_PATH.exists():
        try:
            raw = json.loads(CLIENT_SECRET_PATH.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError) as exc:
            log.warning("client_secret.json unreadable: %s", exc)
            return None
        key = "web" if "web" in raw else "installed" if "installed" in raw else None
        if not key:
            return None
        cfg = dict(raw[key])
        cfg["redirect_uris"] = [settings.google_redirect_uri]
        return {"web": cfg}
    return None


def is_configured() -> bool:
    return _client_config() is not None


def is_connected() -> bool:
    return TOKEN_PATH.exists()


# google-auth-oauthlib turns on PKCE by default: authorization_url() invents a
# code_verifier and sends its hash to Google, and the token exchange must
# present the same verifier. The callback is a separate request that builds a
# fresh Flow, so the verifier has to be carried across. Kept on disk rather
# than in memory so a server reload mid-login doesn't lose it.
PKCE_PATH = CREDENTIALS_DIR / ".pkce_verifier"


def build_auth_url(state: str = "medassist") -> str | None:
    cfg = _client_config()
    if not cfg:
        return None
    from google_auth_oauthlib.flow import Flow

    flow = Flow.from_client_config(cfg, scopes=SCOPES, redirect_uri=settings.google_redirect_uri)
    url, _ = flow.authorization_url(
        access_type="offline", include_granted_scopes="true", prompt="consent", state=state
    )
    verifier = getattr(flow, "code_verifier", None)
    if verifier:
        PKCE_PATH.write_text(verifier, encoding="utf-8")
    return url


def exchange_code(code: str) -> bool:
    cfg = _client_config()
    if not cfg:
        return False
    from google_auth_oauthlib.flow import Flow

    flow = Flow.from_client_config(cfg, scopes=SCOPES, redirect_uri=settings.google_redirect_uri)
    if PKCE_PATH.exists():
        flow.code_verifier = PKCE_PATH.read_text(encoding="utf-8").strip()

    try:
        flow.fetch_token(code=code)
    finally:
        # One-time value: a stale verifier would break the next attempt.
        PKCE_PATH.unlink(missing_ok=True)

    TOKEN_PATH.write_text(flow.credentials.to_json(), encoding="utf-8")
    return True


def disconnect() -> None:
    TOKEN_PATH.unlink(missing_ok=True)


def _service():
    """Return an authorised Calendar client, or None if not connected."""
    if not TOKEN_PATH.exists():
        return None
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from googleapiclient.discovery import build

    try:
        creds = Credentials.from_authorized_user_file(str(TOKEN_PATH), SCOPES)
    except (ValueError, OSError) as exc:
        log.warning("Stored Google token unreadable: %s", exc)
        return None

    if not creds.valid:
        if creds.expired and creds.refresh_token:
            try:
                creds.refresh(Request())
                TOKEN_PATH.write_text(creds.to_json(), encoding="utf-8")
            except Exception as exc:  # noqa: BLE001
                log.warning("Google token refresh failed: %s", exc)
                return None
        else:
            return None
    return build("calendar", "v3", credentials=creds, cache_discovery=False)


# ── Event construction ───────────────────────────────────────────────────────

def _until_utc(end: date, tz_name: str) -> str:
    """RRULE UNTIL for an inclusive last day, as a UTC timestamp.

    UNTIL with a Z suffix is compared in UTC, so it must be the *local* end of
    the final day converted to UTC. Stamping local midnight as if it were UTC
    drops the last evening dose in any timezone behind UTC, and could add an
    extra day in one ahead of it.
    """
    end_of_day = datetime.combine(end, time(23, 59, 59))
    try:
        from zoneinfo import ZoneInfo

        aware = end_of_day.replace(tzinfo=ZoneInfo(tz_name))
    except Exception:  # noqa: BLE001 — unknown tz name: fall back to system local
        aware = end_of_day.astimezone()
    return aware.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def _first_occurrence(start: date, days_of_week: list[int]) -> date:
    """Move ``start`` forward to the first day matching the weekday mask.

    A weekly RRULE whose DTSTART falls outside its own BYDAY set is ambiguous —
    some clients add an extra instance on the DTSTART day, producing a dose the
    app's own schedule never shows.
    """
    if not days_of_week:
        return start
    for offset in range(7):
        candidate = start + timedelta(days=offset)
        if candidate.weekday() in days_of_week:
            return candidate
    return start


def _rrule(days_of_week: list[int], end: date | None, tz_name: str) -> str:
    parts = ["FREQ=WEEKLY" if days_of_week else "FREQ=DAILY"]
    if days_of_week:
        parts.append("BYDAY=" + ",".join(_WEEKDAY_RRULE[d] for d in sorted(days_of_week)))
    if end:
        parts.append("UNTIL=" + _until_utc(end, tz_name))
    return "RRULE:" + ";".join(parts)


def _describe(med: dict) -> str:
    # food_relation is derived from instructions, so the two often carry the
    # same phrase — show each distinct line once.
    lines: list[str] = []
    seen: set[str] = set()

    def add(label: str, value) -> None:
        text = str(value).strip() if value else ""
        if not text or text.lower() in seen:
            return
        seen.add(text.lower())
        lines.append(f"{label}: {text}")

    add("Dose", med.get("dosage"))
    add("Frequency", med.get("frequency"))
    add("Take", med.get("food_relation"))
    add("Instructions", med.get("instructions"))
    add("For", med.get("purpose"))
    add("Course ends", med.get("end_date"))

    body = "\n".join(lines)
    return f"{body}\n\nAdded by MedAssist AI." if body else "Added by MedAssist AI."


def create_medication_events(med: dict) -> dict:
    """Create one recurring Google Calendar event per dose time.

    ``med`` is the dict produced by ``_common.med_to_dict``.
    Returns {"ok": bool, "event_ids": [...], "error": str|None}.
    """
    service = _service()
    if service is None:
        return {"ok": False, "event_ids": [], "error": "Google Calendar is not connected."}

    tz = get_timezone()
    end_date = _as_date(med.get("end_date"))
    times = med.get("times") or ["09:00"]
    dows = med.get("days_of_week") or []
    start_date = _first_occurrence(_as_date(med.get("start_date")) or date.today(), dows)
    title_dose = f" {med['dosage']}" if med.get("dosage") else ""

    event_ids: list[str] = []
    for slot in times:
        try:
            hh, mm = (int(x) for x in slot.split(":"))
        except (ValueError, AttributeError):
            continue
        begin = datetime.combine(start_date, time(hh, mm))
        body = {
            "summary": f"💊 {med['name']}{title_dose}",
            "description": _describe(med),
            "start": {"dateTime": begin.isoformat(), "timeZone": tz},
            "end": {"dateTime": (begin + timedelta(minutes=15)).isoformat(), "timeZone": tz},
            "recurrence": [_rrule(dows, end_date, tz)],
            "reminders": {
                "useDefault": False,
                "overrides": [{"method": "popup", "minutes": 10}],
            },
        }
        try:
            created = service.events().insert(calendarId="primary", body=body).execute()
            event_ids.append(created["id"])
        except Exception as exc:  # noqa: BLE001
            log.warning("Calendar insert failed for %s @ %s: %s", med.get("name"), slot, exc)
            return {"ok": False, "event_ids": event_ids, "error": f"{type(exc).__name__}: {exc}"}

    return {"ok": True, "event_ids": event_ids, "error": None}


def delete_events(event_ids: list[str]) -> int:
    service = _service()
    if service is None:
        return 0
    removed = 0
    for eid in event_ids:
        try:
            service.events().delete(calendarId="primary", eventId=eid).execute()
            removed += 1
        except Exception as exc:  # noqa: BLE001
            log.info("Calendar delete skipped for %s: %s", eid, exc)
    return removed


# ── .ics fallback (works without any Google account) ─────────────────────────

def build_ics(meds: list[dict]) -> str:
    """Hand-rolled iCalendar text — recurring VEVENTs, one per dose time."""
    tz = get_timezone()
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//MedAssist AI//Medication Schedule//EN",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        "X-WR-CALNAME:MedAssist Medication Schedule",
        f"X-WR-TIMEZONE:{tz}",
    ]
    stamp = datetime.utcnow().strftime("%Y%m%dT%H%M%SZ")

    for med in meds:
        end_date = _as_date(med.get("end_date"))
        dows = med.get("days_of_week") or []
        start_date = _first_occurrence(_as_date(med.get("start_date")) or date.today(), dows)
        for idx, slot in enumerate(med.get("times") or ["09:00"]):
            try:
                hh, mm = (int(x) for x in slot.split(":"))
            except (ValueError, AttributeError):
                continue
            begin = datetime.combine(start_date, time(hh, mm))
            finish = begin + timedelta(minutes=15)
            dose = f" {med['dosage']}" if med.get("dosage") else ""
            lines += [
                "BEGIN:VEVENT",
                f"UID:medassist-{med.get('medication_id', 'x')}-{idx}@medassist.ai",
                f"DTSTAMP:{stamp}",
                f"DTSTART;TZID={tz}:{begin.strftime('%Y%m%dT%H%M%S')}",
                f"DTEND;TZID={tz}:{finish.strftime('%Y%m%dT%H%M%S')}",
                _rrule(dows, end_date, tz),
                f"SUMMARY:{_ics_escape('💊 ' + str(med.get('name', 'Medication')) + dose)}",
                f"DESCRIPTION:{_ics_escape(_describe(med))}",
                "BEGIN:VALARM",
                "ACTION:DISPLAY",
                "TRIGGER:-PT10M",
                f"DESCRIPTION:{_ics_escape('Time for ' + str(med.get('name', 'your medicine')))}",
                "END:VALARM",
                "END:VEVENT",
            ]
    lines.append("END:VCALENDAR")
    return "\r\n".join(lines) + "\r\n"


def _ics_escape(text: str) -> str:
    return (
        str(text)
        .replace("\\", "\\\\")
        .replace(";", "\\;")
        .replace(",", "\\,")
        .replace("\n", "\\n")
    )


def _as_date(value) -> date | None:
    if value is None or value == "":
        return None
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    if isinstance(value, datetime):
        return value.date()
    try:
        return datetime.strptime(str(value)[:10], "%Y-%m-%d").date()
    except ValueError:
        return None
