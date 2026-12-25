"""HTTP header helpers (RFC 6266 / RFC 5987 safe downloads)."""

import re
from urllib.parse import quote

_NON_ASCII_SAFE_RE = re.compile(r"[^\x20-\x7e]")
_FORBIDDEN_ASCII_RE = re.compile(r'["\\;\r\n]')


def build_content_disposition(filename: str, disposition: str = "attachment") -> str:
    """Build an RFC 6266 / RFC 5987 Content-Disposition header safe for Unicode filenames.

    Emits an ASCII-only fallback in ``filename="..."`` so Starlette/ASGI latin-1 header
    encoding never crashes with ``UnicodeEncodeError``, plus ``filename*=UTF-8''...`` so
    modern clients preserve the original UTF-8 filename.
    """
    cleaned = filename.replace("\r", "").replace("\n", "").strip() or "download.bin"
    ascii_fallback = _FORBIDDEN_ASCII_RE.sub("_", cleaned)
    ascii_fallback = _NON_ASCII_SAFE_RE.sub("_", ascii_fallback).strip() or "download.bin"
    encoded_utf8 = quote(cleaned, safe="!#$&+-.^_`|~")
    return f"{disposition}; filename=\"{ascii_fallback}\"; filename*=UTF-8''{encoded_utf8}"
