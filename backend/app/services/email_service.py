"""SMTP reminder + report email delivery."""
from __future__ import annotations

import logging
import smtplib
import ssl
from email.message import EmailMessage
from email.utils import formataddr

from ..config import settings

log = logging.getLogger(__name__)


def _recipient(explicit: str | None = None) -> str:
    """Resolve the destination: explicit > DB setting > .env default."""
    if explicit and explicit.strip():
        return explicit.strip()
    from ..services.settings_store import get_setting  # local import avoids a cycle

    return (get_setting("reminder_email") or settings.reminder_email or "").strip()


def send_email(subject: str, html: str, to: str | None = None, text: str | None = None) -> dict:
    """Send one email. Never raises — returns a status dict the agents can read."""
    recipient = _recipient(to)
    if not recipient:
        return {"ok": False, "error": "No reminder email address configured yet."}
    if not settings.email_configured:
        return {
            "ok": False,
            "error": "SMTP is not configured. Set SMTP_USER and SMTP_PASSWORD in backend/.env.",
        }

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = formataddr((settings.smtp_from_name, settings.smtp_user))
    msg["To"] = recipient
    msg.set_content(text or _strip_html(html))
    msg.add_alternative(html, subtype="html")

    try:
        context = ssl.create_default_context()
        if settings.smtp_port == 465:
            with smtplib.SMTP_SSL(settings.smtp_host, settings.smtp_port, context=context, timeout=20) as s:
                s.login(settings.smtp_user, settings.smtp_password)
                s.send_message(msg)
        else:
            with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=20) as s:
                s.ehlo()
                s.starttls(context=context)
                s.login(settings.smtp_user, settings.smtp_password)
                s.send_message(msg)
    except Exception as exc:  # noqa: BLE001 — surface any SMTP failure to the caller
        log.warning("Email send failed: %s", exc)
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}

    return {"ok": True, "to": recipient}


def _strip_html(html: str) -> str:
    import re

    text = re.sub(r"<br\s*/?>", "\n", html)
    text = re.sub(r"</(p|div|tr|h[1-6]|li)>", "\n", text)
    text = re.sub(r"<[^>]+>", "", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


# ── Templates ────────────────────────────────────────────────────────────────

_SHELL = """\
<div style="margin:0;padding:24px;background:#f1f5f9;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif">
  <div style="max-width:560px;margin:0 auto;background:#fff;border-radius:16px;overflow:hidden;box-shadow:0 4px 16px rgba(15,23,42,.08)">
    <div style="background:linear-gradient(135deg,#0d9488,#0891b2);padding:22px 28px">
      <div style="color:#fff;font-size:19px;font-weight:700;letter-spacing:-.01em">MedAssist AI</div>
      <div style="color:#ccfbf1;font-size:13px;margin-top:2px">{tagline}</div>
    </div>
    <div style="padding:28px">{body}</div>
    <div style="padding:16px 28px;background:#f8fafc;color:#64748b;font-size:11px;line-height:1.5;border-top:1px solid #e2e8f0">
      Automated reminder from MedAssist AI. This is not medical advice — always follow
      your doctor's instructions.
    </div>
  </div>
</div>"""


def dose_reminder_html(items: list[dict], time_label: str) -> str:
    """items: [{name, dosage, food_relation, instructions}]"""
    rows = ""
    for it in items:
        extras = " · ".join(
            x for x in [it.get("dosage"), it.get("food_relation"), it.get("instructions")] if x
        )
        rows += f"""
        <tr>
          <td style="padding:12px 14px;border:1px solid #e2e8f0;border-radius:10px;background:#f0fdfa">
            <div style="font-weight:650;color:#0f172a;font-size:15px">{_esc(it.get('name',''))}</div>
            <div style="color:#475569;font-size:13px;margin-top:3px">{_esc(extras) or '&nbsp;'}</div>
          </td>
        </tr>
        <tr><td style="height:8px"></td></tr>"""

    body = f"""
      <div style="font-size:15px;color:#0f172a;margin-bottom:4px">It's <b>{_esc(time_label)}</b> — time for your medicine.</div>
      <div style="color:#64748b;font-size:13px;margin-bottom:18px">{len(items)} medicine(s) due now.</div>
      <table style="width:100%;border-collapse:separate;border-spacing:0">{rows}</table>"""
    return _SHELL.format(tagline="Medication reminder", body=body)


def report_html(markdown_body: str) -> str:
    body = f"""
      <div style="font-size:15px;color:#0f172a;margin-bottom:14px">Your doctor visit summary is ready.</div>
      <pre style="white-space:pre-wrap;font-family:ui-monospace,SFMono-Regular,Menlo,monospace;font-size:12.5px;color:#1e293b;background:#f8fafc;border:1px solid #e2e8f0;border-radius:12px;padding:16px;line-height:1.6">{_esc(markdown_body)}</pre>"""
    return _SHELL.format(tagline="Doctor visit summary", body=body)


def test_email_html() -> str:
    body = """
      <div style="font-size:15px;color:#0f172a">Your email reminders are working.</div>
      <div style="color:#64748b;font-size:13px;margin-top:8px">
        MedAssist AI will email you at each scheduled dose time.
      </div>"""
    return _SHELL.format(tagline="Test message", body=body)


def _esc(value: str | None) -> str:
    from html import escape

    return escape(str(value or ""))
