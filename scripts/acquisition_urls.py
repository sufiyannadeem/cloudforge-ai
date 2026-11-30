"""Exact publisher URL grammar for approved Alpine acquisition (no network)."""
import re
from urllib.parse import urlsplit, urlunsplit


def alpine_package_url(value):
    if not isinstance(value, str) or any(ord(c) < 33 or ord(c) == 127 for c in value):
        raise ValueError("Invalid acquisition URL")
    parsed = urlsplit(value)
    if (parsed.scheme != "https" or parsed.hostname != "dl-cdn.alpinelinux.org"
            or parsed.port not in (None, 443) or parsed.username is not None
            or parsed.password is not None or parsed.query or parsed.fragment
            or not re.fullmatch(r"/alpine/v3\.24/(main|community)/x86_64/[A-Za-z0-9+_.~-]+\.apk", parsed.path)):
        raise ValueError("URL outside authorization")
    return urlunsplit(("https", "dl-cdn.alpinelinux.org", parsed.path, "", ""))
