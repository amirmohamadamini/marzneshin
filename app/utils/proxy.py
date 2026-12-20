"""Helpers for outbound proxy URLs (Telegram API and node connections)."""

from urllib.parse import quote, unquote, urlsplit

PROXY_SCHEMES = ("socks5", "socks4", "http")
# What mask_proxy_url shows in place of a password.
MASK = "***"


def checked_port(parsed, what: str) -> int | None:
    """The URL's port, or None when it has none; raise unless 1-65535."""
    try:
        port = parsed.port
    except ValueError:
        raise ValueError(f"{what} port is invalid") from None
    if port is None and parsed.netloc.endswith(":"):
        raise ValueError(f"{what} port is invalid")
    if port is not None and not 1 <= port <= 65535:
        raise ValueError(f"{what} port must be between 1 and 65535")
    return port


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
    port = checked_port(parsed, "proxy")
    if not parsed.hostname or port is None:
        raise ValueError("proxy URL must include a host and a port")
    if parsed.path not in ("", "/") or parsed.query or parsed.fragment:
        raise ValueError("proxy URL must not have a path or query")
    return f"{scheme}://{parsed.netloc}"


def is_masked(url: str | None) -> bool:
    """True when a proxy URL carries the mask instead of a password."""
    return bool(url) and urlsplit(url).password == MASK


def proxy_update(stored: str | None, submitted: str | None) -> str | None:
    """The proxy URL to store when a client sends `submitted`.

    The dashboard sends back the masked URL when the proxy is unchanged;
    then the stored URL is kept. A masked URL that differs from the stored
    one (a changed host, port, scheme or user, or a form opened before the
    proxy changed) is refused, so the old password never moves to another
    endpoint and the mask is never stored as a password.
    """
    if not is_masked(submitted):
        return submitted
    if submitted == mask_proxy_url(stored):
        return stored
    raise ValueError(
        "The proxy changed, so enter its password again instead of " f"{MASK}."
    )


def mask_proxy_url(url: str | None) -> str | None:
    """Hide the password of a proxy URL so it can be shown or logged."""
    if not url:
        return url
    parsed = urlsplit(url)
    if parsed.password is None:
        return url
    host = parsed.netloc.rsplit("@", 1)[1]
    user = quote(unquote(parsed.username or ""), safe="")
    return f"{parsed.scheme}://{user}:{MASK}@{host}"


def scrub(text: str, url: str | None) -> str:
    """Remove a proxy URL's password from a message."""
    if not url:
        return text
    parsed = urlsplit(url)
    for secret in {parsed.password, unquote(parsed.password or "")}:
        if secret:
            text = text.replace(secret, "***")
    return text
