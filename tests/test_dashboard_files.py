import asyncio

import pytest

from app.dashboard import DashboardFiles


@pytest.mark.parametrize(
    "path,immutable",
    [
        ("index.html", False),
        ("fa.json", False),
        ("index.js", False),
        ("index-X2_Aa91z.js", True),
        ("styles-1234abcd.css", True),
        ("lato-latin-400-normal-BUGMgin4.woff2", True),
    ],
)
def test_dashboard_cache(tmp_path, path, immutable):
    (tmp_path / path).write_text("test")
    files = DashboardFiles(directory=tmp_path, html=True)
    scope = {"method": "GET", "headers": []}
    target = "." if path == "index.html" else path
    if target == ".":
        scope.update(type="http", path="/dash/", scheme="http")
    response = asyncio.run(files.get_response(target, scope))
    assert response.status_code == 200
    expected = (
        "public, max-age=31536000, immutable" if immutable else "no-cache"
    )
    assert response.headers["cache-control"] == expected
    scope["headers"] = [(b"if-none-match", response.headers["etag"].encode())]
    cached = asyncio.run(files.get_response(target, scope))
    assert cached.status_code == 304
    assert cached.headers["cache-control"] == expected
    policy = response.headers["content-security-policy"]
    assert "script-src 'self'" in policy
    assert cached.headers["content-security-policy"] == policy
