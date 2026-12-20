"""Helpers for outbound proxy URLs (Telegram API and node connections)."""

from urllib.parse import quote, unquote, urlsplit

PROXY_SCHEMES = ("socks5", "socks4", "http")


def validate_proxy_url(url: str) -> str:
    """Return a normalised proxy URL or raise ValueError.

    Accepted form: ``scheme://host:port``, optionally with ``user:password``
    before the host, using a scheme from PROXY_SCHEMES. SOCKS5 resolves host
    names on the proxy side.
    """
    url = url.strip()
    parsed = urlsplit(url)
    scheme = parsed.scheme.lower()
    if scheme not in PROXY_SCHEMES:
        raise ValueError(
            "proxy scheme must be one of: " + ", ".join(PROXY_SCHEMES)
        )
    try:
        port = parsed.port
    except ValueError:
        raise ValueError("proxy port is invalid") from None
    if not parsed.hostname or port is None:
        raise ValueError("proxy URL must include a host and a port")
    if parsed.path not in ("", "/") or parsed.query or parsed.fragment:
        raise ValueError("proxy URL must not have a path or query")
    return f"{scheme}://{parsed.netloc}"


def mask_proxy_url(url: str | None) -> str | None:
    """Hide the password of a proxy URL so it can be shown or logged."""
    if not url:
        return url
    parsed = urlsplit(url)
    if parsed.password is None:
        return url
    host = parsed.netloc.rsplit("@", 1)[1]
    user = quote(unquote(parsed.username or ""), safe="")
    return f"{parsed.scheme}://{user}:***@{host}"


def scrub(text: str, url: str | None) -> str:
    """Remove a proxy URL's password from a message."""
    if not url:
        return text
    parsed = urlsplit(url)
    for secret in {parsed.password, unquote(parsed.password or "")}:
        if secret:
            text = text.replace(secret, "***")
    return text
