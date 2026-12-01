"""Redact emails, phone numbers, and API-key-shaped tokens before logging.

Each pattern below is the regular expression this module applies. The sample
on the following line is replaced by the placeholder.

Email ``[A-Za-z0-9._%+\\-]+@[A-Za-z0-9.\\-]+\\.[A-Za-z]{2,}``
``ada@example.com`` becomes ``[EMAIL_REDACTED]``.

Phone ``\\+?\\d[\\d\\s\\-()]{7,}\\d``
``+1 415 555 2671`` becomes ``[PHONE_REDACTED]``.

Prefixed key ``(?:sk-[A-Za-z0-9_\\-]{8,}|AKIA[A-Z0-9]{16}|AIza[A-Za-z0-9_\\-]{8,})``
``sk-abcdefghijklmnop`` becomes ``[KEY_REDACTED]``.

Base64-ish key, 32 characters or longer, ``[A-Za-z0-9+/_\\-]{32,}={0,2}``
``aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa`` becomes ``[KEY_REDACTED]``.
"""

import re

_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
_PHONE_RE = re.compile(r"\+?\d[\d\s\-()]{7,}\d")
_PREFIXED_KEY_RE = re.compile(
    r"(?<![A-Za-z0-9])"
    r"(?:sk-[A-Za-z0-9_\-]{8,}|AKIA[A-Z0-9]{16}|AIza[A-Za-z0-9_\-]{8,})"
    r"(?![A-Za-z0-9_\-=])"
)
_BASE64_KEY_RE = re.compile(
    r"(?<![A-Za-z0-9+/_\-=])[A-Za-z0-9+/_\-]{32,}={0,2}(?![A-Za-z0-9+/_\-=])"
)

_EMAIL_PLACEHOLDER = "[EMAIL_REDACTED]"
_PHONE_PLACEHOLDER = "[PHONE_REDACTED]"
_KEY_PLACEHOLDER = "[KEY_REDACTED]"


def scrub_for_logging(text: str) -> str:
    """Return ``text`` with emails, keys, and phone numbers replaced."""

    redacted = _EMAIL_RE.sub(_EMAIL_PLACEHOLDER, text)
    redacted = _PREFIXED_KEY_RE.sub(_KEY_PLACEHOLDER, redacted)
    redacted = _BASE64_KEY_RE.sub(_KEY_PLACEHOLDER, redacted)
    return _PHONE_RE.sub(_PHONE_PLACEHOLDER, redacted)
