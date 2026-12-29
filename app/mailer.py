"""Email from LANTERN: the admin's replies to contact messages and removal requests.

Dormant until a mail account is set in the server's environment (/etc/lantern.env
on the VPS; see docs/EMAIL.md):

    LANTERN_SMTP_HOST      the mail server, e.g. smtp.gmail.com
    LANTERN_SMTP_PORT      587 (STARTTLS, the default) or 465 (TLS from the start)
    LANTERN_SMTP_USER      the account to sign in with (for Gmail: the address)
    LANTERN_SMTP_PASSWORD  its password (for Gmail: an app password)
    LANTERN_MAIL_FROM      optional From line, e.g. "LANTERN <help@example.com>";
                           default: "LANTERN <LANTERN_SMTP_USER>"

Mail only ever goes out encrypted. A reply is plain text, with the message it
answers quoted underneath. It can only go to the address on the message or
request being answered (main.py checks), so a stolen admin session can't turn
the mail account into a spam relay.
"""
from __future__ import annotations

import os
import re
import smtplib
import socket
import ssl
import time
from email.message import EmailMessage
from email.utils import formataddr, formatdate, make_msgid, parseaddr
from typing import Optional

MAX_SUBJECT = 200
MAX_BODY = 10000
TIMEOUT = 20.0
# One plain address: no spaces, commas, angle brackets or line breaks.
_ADDRESS_RX = re.compile(r"^[^@\s<>(),;:\"\[\]\\]+@[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?"
                         r"(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?)*\.[A-Za-z]{2,}$")
_FIND_RX = re.compile(r"[^@\s<>(),;:\"\[\]\\]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")

SETUP_HINT = ("Email isn't set up on this server yet. Add LANTERN_SMTP_HOST, LANTERN_SMTP_USER and "
              "LANTERN_SMTP_PASSWORD to /etc/lantern.env and restart LANTERN (steps in docs/EMAIL.md).")


class MailError(Exception):
    """Sending didn't work; the message says why (for the admin)."""


def _env(name: str) -> str:
    return (os.environ.get(name) or "").strip()


def valid_address(addr: str) -> bool:
    return bool(addr) and len(addr) <= 254 and bool(_ADDRESS_RX.match(addr))


def find_address(text: str) -> str:
    """The first email address in free text (a removal request's contact field), or ""."""
    m = _FIND_RX.search(text or "")
    return m.group(0) if m and valid_address(m.group(0)) else ""


def from_address() -> str:
    """The address mail goes out from ("" when there isn't a usable one)."""
    addr = parseaddr(_env("LANTERN_MAIL_FROM") or _env("LANTERN_SMTP_USER"))[1]
    return addr if valid_address(addr) else ""


def configured() -> bool:
    return bool(_env("LANTERN_SMTP_HOST") and from_address())


def status() -> dict:
    """For the admin pages: whether replies can be sent, and from where. "account" is the
    address set even before sending works (LANTERN_SMTP_USER alone), so "Open in Gmail"
    opens the reply in that account rather than whichever one the browser uses first."""
    return {"configured": configured(), "from": from_address() if configured() else "",
            "account": from_address()}


def _from_header() -> str:
    name = parseaddr(_env("LANTERN_MAIL_FROM"))[0] if _env("LANTERN_MAIL_FROM") else ""
    return formataddr((one_line(name, 80) or "LANTERN", from_address()))


def one_line(text: str, limit: int) -> str:
    """Text for a header: line breaks folded away (so nothing can add a header), trimmed."""
    return " ".join((text or "").split())[:limit]


def quote(original: str, who: str = "", when: Optional[float] = None) -> str:
    """The message being answered, quoted the usual way ("> ")."""
    who = one_line(who, 80) or "you"
    head = f"On {time.strftime('%d %b %Y', time.gmtime(when))}, {who} wrote:" if when else f"{who} wrote:"
    lines = (original or "").strip().splitlines() or [""]
    return head + "\n" + "\n".join(("> " + line).rstrip() for line in lines)


def build(to_addr: str, to_name: str, subject: str, body: str, *, original: str = "",
          original_who: str = "", original_when: Optional[float] = None) -> EmailMessage:
    """A plain-text reply to `to_addr`. Raises MailError for a bad address or an empty or
    over-long message."""
    if not valid_address(to_addr):
        raise MailError("That isn't an email address LANTERN can send to.")
    body = (body or "").strip()
    if not body:
        raise MailError("Write your reply first.")
    if len(body) > MAX_BODY:
        raise MailError(f"That reply is too long to send (at most {MAX_BODY:,} characters).")
    msg = EmailMessage()
    msg["From"] = _from_header()
    msg["To"] = formataddr((one_line(to_name, 80), to_addr))
    msg["Subject"] = one_line(subject, MAX_SUBJECT) or "LANTERN"
    msg["Date"] = formatdate(localtime=False)
    msg["Message-ID"] = make_msgid(domain=from_address().rsplit("@", 1)[-1] or None)
    text = body + ("\n\n" + quote(original, original_who, original_when) if (original or "").strip() else "")
    msg.set_content(text + "\n")
    return msg


def _reason(e: smtplib.SMTPResponseException) -> str:
    err = e.smtp_error.decode("utf-8", "replace") if isinstance(e.smtp_error, bytes) else str(e.smtp_error)
    return f"{e.smtp_code} {one_line(err, 160)}".strip()


def send(msg: EmailMessage, timeout: float = TIMEOUT) -> None:
    """Send `msg` (this blocks: call it in a thread). Raises MailError saying why it failed."""
    if not configured():
        raise MailError(SETUP_HINT)
    host = _env("LANTERN_SMTP_HOST")
    try:
        port = int(_env("LANTERN_SMTP_PORT") or 587)
    except ValueError:
        port = 587
    user = _env("LANTERN_SMTP_USER")
    password = os.environ.get("LANTERN_SMTP_PASSWORD") or ""
    if "gmail" in host.lower():
        password = password.replace(" ", "")      # Google shows app passwords in groups of four
    ctx = ssl.create_default_context()
    try:
        server = (smtplib.SMTP_SSL(host, port, timeout=timeout, context=ctx) if port == 465
                  else smtplib.SMTP(host, port, timeout=timeout))
        with server:
            if port != 465:
                server.starttls(context=ctx)      # never sent unencrypted
            if user:
                server.login(user, password)
            server.send_message(msg)
    except smtplib.SMTPAuthenticationError as e:
        raise MailError(f"The mail server refused the sign-in ({_reason(e)}). Check LANTERN_SMTP_USER and "
                        "LANTERN_SMTP_PASSWORD; Gmail needs an app password, not your normal one.") from e
    except smtplib.SMTPRecipientsRefused as e:
        raise MailError("The mail server refused that address.") from e
    except (socket.timeout, TimeoutError, ConnectionError, socket.gaierror) as e:
        raise MailError(f"Couldn't reach the mail server {host}:{port} ({e}). Some servers block outgoing mail "
                        "on one port: try LANTERN_SMTP_PORT=465.") from e
    except (smtplib.SMTPException, OSError) as e:
        raise MailError(f"Couldn't send the email ({one_line(str(e), 200) or type(e).__name__}).") from e
