from typing import Optional
from urllib.parse import urlparse


ALLOWED_URL_SCHEMES = {"http", "https"}


def validate_safe_http_url(value: Optional[str]) -> Optional[str]:
    """Allow only absolute http/https URLs with a host; reject javascript/data/file/etc."""
    if value is None:
        return None
    cleaned = value.strip()
    if not cleaned:
        return None
    parsed = urlparse(cleaned)
    if parsed.scheme.lower() not in ALLOWED_URL_SCHEMES or not parsed.netloc:
        raise ValueError("URL must be a valid http:// or https:// address.")
    return cleaned
