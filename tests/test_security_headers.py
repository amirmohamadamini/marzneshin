import asyncio

import pytest
from starlette.datastructures import Headers
from starlette.responses import HTMLResponse

from app.security_headers import SecurityHeaders


@pytest.mark.parametrize("status", [200, 404])
def test_security_headers(status):
    custom = {"Content-Security-Policy": "default-src 'none'"}
    response = HTMLResponse(
        "page", status_code=status, headers=custom if status == 200 else {}
    )
    messages = []

    async def send(message):
        messages.append(message)

    asyncio.run(SecurityHeaders(response)({"type": "http"}, None, send))
    assert messages[0]["status"] == status
    assert messages[1]["body"] == b"page"
    headers = Headers(raw=messages[0]["headers"])
    assert headers["x-content-type-options"] == "nosniff"
    assert headers["referrer-policy"] == "no-referrer"
    assert headers["x-frame-options"] == "DENY"
    policy = headers["content-security-policy"]
    if status == 200:
        assert policy == "default-src 'none'"
    else:
        assert "frame-ancestors 'none'" in policy
        assert "object-src 'none'" in policy
        assert "base-uri 'self'" in policy
