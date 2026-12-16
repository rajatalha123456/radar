"""Plain-language messages for SMTP and IMAP failures (ENG-02).

Hostidium (cPanel) mail fails in a few typical ways: a wrong password, a wrong host, the SSL
port used with STARTTLS (or the reverse), or the hourly sending limit. The raw exception text
("b'[AUTHENTICATIONFAILED] Authentication failed.'") does not tell an Admin what to fix, so
the Admin screens show these messages instead, with the technical text after them.
"""

import imaplib
import smtplib
import socket
import ssl


def _technical(exc: BaseException) -> str:
    text = str(exc).strip() or type(exc).__name__
    return f"{type(exc).__name__}: {text}"[:300]


def describe(exc: BaseException, protocol: str, host: str | None, port: int | None) -> str:
    """One sentence saying what is wrong and what to check, then the technical detail."""
    where = f"{host}:{port}" if host else "the mail server"
    raw = str(exc)
    if isinstance(exc, smtplib.SMTPAuthenticationError) or (
        isinstance(exc, imaplib.IMAP4.error)
        and any(k in raw.upper() for k in ("AUTHENTICATIONFAILED", "LOGIN", "AUTHENTICATE"))
    ):
        hint = "Login failed: the username or password is wrong."
        hint += " Use the full e-mail address as the username and check the password in .env."
    elif isinstance(exc, socket.gaierror):
        hint = f"Host not found: check the {protocol} host name ({host})."
    elif isinstance(exc, ssl.SSLError | smtplib.SMTPNotSupportedError):
        hint = (
            f"SSL/TLS failed on {where}. Port 465 (SMTP) and 993 (IMAP) use SSL; port 587 "
            "uses STARTTLS. Check that the port matches the SSL setting."
        )
    elif isinstance(exc, smtplib.SMTPServerDisconnected):
        hint = (
            f"{where} closed the connection. This is usually the SSL setting not matching the "
            "port (465 = SSL, 587 = STARTTLS)."
        )
    elif isinstance(exc, smtplib.SMTPSenderRefused | smtplib.SMTPRecipientsRefused):
        hint = (
            "The server refused the sender or recipient. The From address must be the mailbox "
            "you log in with (for example radar@novulabs.net), or the hourly limit is reached."
        )
    elif isinstance(exc, TimeoutError | ConnectionError | OSError):
        hint = f"Could not connect to {where}: check the host, the port and the server firewall."
    else:
        hint = f"{protocol} failed on {where}."
    return f"{hint} ({_technical(exc)})"
