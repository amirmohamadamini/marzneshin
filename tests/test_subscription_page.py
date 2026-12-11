from types import SimpleNamespace

from app.templates import render_template


def test_subscription_page_escapes_links():
    user = SimpleNamespace(
        username="alice",
        is_active=True,
        used_traffic=0,
        data_limit=None,
        data_limit_reset_strategy="no_reset",
        expire_strategy="never",
    )
    links = ['vless://x#"><script>alert(1)</script>']

    html = render_template(
        "subscription/index.html", {"user": user, "links": links}
    )

    assert "<script>alert(1)" not in html
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html
