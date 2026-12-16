"""Pairing and best-effort secret scrubbing at the persistence boundary."""
from __future__ import annotations

import re
from collections import Counter
from threading import Lock

MASK = "[REDACTED]"
_tokens: Counter[str] = Counter()
_lock = Lock()


def protect(token: str) -> None:
    """Also scrub the actual session token, even when pasted without a label."""
    if token:
        with _lock:
            _tokens[token] += 1


def unprotect(token: str) -> None:
    with _lock:
        if _tokens[token] <= 1:
            del _tokens[token]
        else:
            _tokens[token] -= 1


# Strip terminal escape sequences and control characters before matching secrets.
_CONTROL = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]|[\x00-\x08\x0b-\x1f\x7f]")
_PRIVATE_KEY = re.compile(
    r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----.*?(?:-----END [A-Z0-9 ]*PRIVATE KEY-----|\Z)",
    re.S,
)
_BEARER = re.compile(r"(?i)\b(Bearer)[ \t]+[a-z0-9_+./=~:-]+")
_NAMED = re.compile(
    r"""(?ix)
    ((?:\b(?:[\w]+[_-])?(?:api[_-]?key|access[_-]?key|password|passwd|pwd|
    token|secret|authorization)\b|密钥|密码|令牌)["']?[ \t]*(?:=|:|：)[ \t]*)
    (\[REDACTED\]|"[^"\r\n]*"|'[^'\r\n]*'|[^\s,;&}\]]+)
    """
)
_FLAGS = re.compile(
    r"(?i)(--(?:api-key|auth-token|token|password|secret)\s+)(?:\"[^\"\n]*\"|'[^'\n]*'|\S+)"
)
_KNOWN = re.compile(
    r"(?<![A-Za-z0-9])(?:sk-[a-zA-Z0-9_-]{8,}|gh[pousr]_[a-zA-Z0-9]{12,}|github_pat_[\w]{12,}"
    r"|AIza[a-zA-Z0-9_-]{20,}|AKIA[A-Z0-9]{16}|xox[baprs]-[a-zA-Z0-9-]{10,}"
    r"|eyJ[\w-]{8,}\.[\w-]{8,}\.[\w-]{8,})"
)
_URL_AUTH = re.compile(r"(\b[A-Za-z][\w+.-]{0,32}://[^\s/@:]+:)[^\s/@]+@")
_HEADERS = re.compile(r"(?im)\b((?:authorization|(?:set-)?cookie):[ \t]*)[^\r\n]+")


def redact(text: str) -> str:
    """Return display-safe text. Patterns cannot recognize arbitrary secrets."""
    text = clean_terminal(text)
    with _lock:
        for token in _tokens:
            text = text.replace(token, MASK)
    text = _PRIVATE_KEY.sub(MASK, text)
    text = _URL_AUTH.sub(r"\1" + MASK + "@", text)
    text = _HEADERS.sub(r"\1" + MASK, text)
    text = _BEARER.sub(r"\1 " + MASK, text)
    text = _KNOWN.sub(MASK, text)
    text = _FLAGS.sub(r"\1" + MASK, text)
    return _NAMED.sub(r"\1" + MASK, text)


def clean_terminal(text: str) -> str:
    return _CONTROL.sub("", text)
