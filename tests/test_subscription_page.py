import re
from hashlib import sha256
from types import SimpleNamespace

import pytest

from app.templates import render_template


@pytest.fixture
def subscription_user():
    return SimpleNamespace(
        username="alice",
        is_active=True,
        used_traffic=0,
        data_limit=None,
        data_limit_reset_strategy="no_reset",
        expire_strategy="never",
    )


def test_subscription_page_escapes_links(subscription_user):
    links = ['vless://x#"><script>alert(1)</script>']

    html = render_template(
        "subscription/index.html", {"user": subscription_user, "links": links}
    )

    assert "<script>alert(1)" not in html
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html


def test_subscription_page_includes_qrcode_license(subscription_user):
    html = render_template(
        "subscription/index.html",
        {"user": subscription_user, "links": ["vless://x"]},
    )

    notice = re.search(
        r"<script>/\*! QRCode\.js [^\n]+\n\n(.*?)\n\*/\nvar QRCode;",
        html,
        re.DOTALL,
    )
    assert notice is not None
    # Verify the full LICENSE at upstream commit 04f46c6a0708418cb7b96fc563eacae0fbf77674.
    assert sha256(notice[1].encode()).hexdigest() == (
        "aaa1f349028a59432eb00222b8ddfe4d2ccebdce04cf8348dcb8d41b7068107b"
    )
