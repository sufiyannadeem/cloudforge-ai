"""Exact publisher URL grammar for approved Alpine acquisition (no network)."""
import re
from urllib.parse import urlsplit


ALPINE_ORIGIN = "https://dl-cdn.alpinelinux.org"
ALPINE_PACKAGE = re.compile(
    r"/alpine/v3\.24/((?:main|community))/x86_64/([A-Za-z0-9+_.~-]+\.apk)"
)


def alpine_package_url(value):
    """Return a URL assembled from the constant Alpine origin and a validated package path.

    Host, port, userinfo, query and fragment from the input are checked and then discarded:
    the returned URL is the fixed origin plus a captured category and bare .apk filename.
    """
    if not isinstance(value, str) or any(ord(c) < 33 or ord(c) == 127 for c in value):
        raise ValueError("Invalid acquisition URL")
    parsed = urlsplit(value)
    if (parsed.scheme != "https" or parsed.hostname != "dl-cdn.alpinelinux.org"
            or parsed.port not in (None, 443) or parsed.username is not None
            or parsed.password is not None or parsed.query or parsed.fragment):
        raise ValueError("URL outside authorization")
    match = ALPINE_PACKAGE.fullmatch(parsed.path)
    if not match or match.group(2) in (".", ".."):
        raise ValueError("URL outside authorization")
    category, filename = match.groups()
    return f"{ALPINE_ORIGIN}/alpine/v3.24/{category}/x86_64/{filename}"
