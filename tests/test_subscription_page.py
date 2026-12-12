import re
from hashlib import sha256
from types import SimpleNamespace

import jinja2
import pytest

from app import templates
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


@pytest.mark.parametrize(
    "filename", ["subscription/index.html", "custom.j2", "subscription_page"]
)
def test_custom_page_escapes_text_and_attributes(
    tmp_path, monkeypatch, filename
):
    page = tmp_path / filename
    page.parent.mkdir(parents=True, exist_ok=True)
    page.write_text('<p data-link="{{ links[0] }}">{{ remark }}</p>')
    loader = jinja2.FileSystemLoader(
        [tmp_path, *templates.template_directories]
    )
    monkeypatch.setattr(templates, "env", templates.env.overlay(loader=loader))
    html = render_template(
        filename, {"links": ["vless://x#\"&'"], "remark": "<b>one & two</b>"}
    )
    assert html == (
        '<p data-link="vless://x#&#34;&amp;&#39;">'
        "&lt;b&gt;one &amp; two&lt;/b&gt;</p>"
    )
