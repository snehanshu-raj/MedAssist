"""Check the SMTP credentials in .env without starting the server.

    .venv\\Scripts\\python check_email.py            # just log in
    .venv\\Scripts\\python check_email.py --send      # log in and send a test mail

Reads .env directly each run, so there is no cached config to fight: what it
reports is exactly what is in the file right now.
"""
from __future__ import annotations

import re
import smtplib
import ssl
import sys
from pathlib import Path

ENV = Path(__file__).resolve().parent / ".env"


def read_env(key: str) -> str:
    if not ENV.exists():
        return ""
    match = re.search(rf"^{key}=(.*)$", ENV.read_text(encoding="utf-8"), re.M)
    return match.group(1).strip() if match else ""


def main() -> int:
    host = read_env("SMTP_HOST") or "smtp.gmail.com"
    port = int(read_env("SMTP_PORT") or 587)
    user = read_env("SMTP_USER")
    pwd = read_env("SMTP_PASSWORD")
    to = read_env("REMINDER_EMAIL") or user

    print(f"  host     {host}:{port}")
    print(f"  user     {user or '(empty)'}")
    print(f"  password {len(pwd)} chars" + (" - EMPTY" if not pwd else ""))

    problems = []
    if not user:
        problems.append("SMTP_USER is empty")
    if not pwd:
        problems.append("SMTP_PASSWORD is empty")
    if " " in pwd:
        problems.append("SMTP_PASSWORD contains spaces - remove them")
    if pwd.startswith(("'", '"')) or pwd.endswith(("'", '"')):
        problems.append("SMTP_PASSWORD is quoted - remove the quotes")
    if pwd and len(pwd) != 16:
        problems.append(
            f"SMTP_PASSWORD is {len(pwd)} chars; a Gmail App Password is 16. "
            "Your normal account password will not work."
        )
    if problems:
        print("\n  PROBLEMS:")
        for p in problems:
            print(f"    - {p}")
        return 1

    print("\n  connecting...")
    try:
        context = ssl.create_default_context()
        if port == 465:
            server = smtplib.SMTP_SSL(host, port, context=context, timeout=20)
        else:
            server = smtplib.SMTP(host, port, timeout=20)
        with server as s:
            if port != 465:
                s.ehlo()
                s.starttls(context=context)
                s.ehlo()
            s.login(user, pwd)
            print("  LOGIN OK - these credentials are valid.")

            if "--send" in sys.argv:
                from email.message import EmailMessage

                msg = EmailMessage()
                msg["Subject"] = "MedAssist AI - SMTP test"
                msg["From"] = user
                msg["To"] = to
                msg.set_content(
                    "If you are reading this, MedAssist can send your medication "
                    "reminders. Nothing else to do."
                )
                s.send_message(msg)
                print(f"  SENT to {to} - check the inbox (and spam).")
    except smtplib.SMTPAuthenticationError as exc:
        print(f"  REJECTED ({exc.smtp_code}): "
              f"{exc.smtp_error.decode(errors='replace').splitlines()[0]}")
        print()
        print("  Google accepted the connection but not the credentials. Almost")
        print("  always one of:")
        print(f"    1. The App Password was created under a different Google account")
        print(f"       than {user}. Switch accounts first, then generate it.")
        print("    2. The App Password was revoked, or 2-Step Verification was")
        print("       turned off (which revokes every App Password).")
        print("    3. A character was mistyped when copying it.")
        print()
        print("  Fix: https://myaccount.google.com/apppasswords")
        return 1
    except Exception as exc:  # noqa: BLE001
        print(f"  {type(exc).__name__}: {exc}")
        return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
