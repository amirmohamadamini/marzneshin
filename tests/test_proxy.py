import asyncio

import pytest
from aiogram.client.session.aiohttp import AiohttpSession

from app.notification import telegram
from app.utils.proxy import mask_proxy_url, scrub, validate_proxy_url


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("socks5://127.0.0.1:1080", "socks5://127.0.0.1:1080"),
        (" SOCKS5://u:p@localhost:1080/ ", "socks5://u:p@localhost:1080"),
        ("socks4://10.0.0.1:1080", "socks4://10.0.0.1:1080"),
        (
            "http://user:p%40ss@localhost:3128",
            "http://user:p%40ss@localhost:3128",
        ),
        ("http://[::1]:3128", "http://[::1]:3128"),
        ("socks5://[2001:db8::1]:1", "socks5://[2001:db8::1]:1"),
        ("socks5://localhost:65535", "socks5://localhost:65535"),
    ],
)
def test_validate_proxy_url_accepts(url, expected):
    assert validate_proxy_url(url) == expected


@pytest.mark.parametrize(
    "url",
    [
        "",
        "https://proxy.test:443",
        "socks5h://proxy.test:1080",
        "socks5://proxy.test",
        "socks5://:1080",
        "socks5://proxy.test:99999",
        "socks5://proxy.test:0",
        "socks5://proxy.test:65536",
        "socks5://proxy.test:",
        "socks5://[::1]",
        "socks5://[::1:1080",
        "socks5://proxy.test:1080/path",
        "socks5://proxy.test:1080?x=1",
        "proxy.test:1080",
    ],
)
def test_validate_proxy_url_rejects(url):
    with pytest.raises(ValueError):
        validate_proxy_url(url)


def test_mask_and_scrub():
    url = "socks5://alice:s%40cret@localhost:1080"
    assert mask_proxy_url(url) == "socks5://alice:***@localhost:1080"
    assert mask_proxy_url("socks5://alice@localhost:1080") == (
        "socks5://alice@localhost:1080"
    )
    assert mask_proxy_url(None) is None
    assert scrub(f"failed {url} with s@cret", url) == (
        "failed socks5://alice:***@localhost:1080 with ***"
    )
    assert scrub("text", None) == "text"


@pytest.mark.parametrize(
    "url",
    [
        "https://tg.example.com",
        "https://tg.example.com/",
        "http://localhost:8081",
        "http://127.0.0.1:8081",
        "http://[::1]:8081",
        "https://[2001:db8::1]:8443",
        "https://tg.example.com:65535/relay",
    ],
)
def test_api_base_url_accepts(url):
    assert telegram.validate_api_base_url(url) == url.rstrip("/")


@pytest.mark.parametrize(
    "url",
    [
        "http://tg.example.com",
        "ftp://tg.example.com",
        "https://",
        "https://user:pw@localhost/",
        "https://user@example.com",
        "https://:pw@example.com",
        "https://@tg.example.com",
        "https://tg.example.com:0",
        "https://tg.example.com:65536",
        "https://tg.example.com:x",
        "http://[::2]:8081",
        "https://tg.example.com?x=1",
    ],
)
def test_api_base_url_rejects(url):
    with pytest.raises(ValueError):
        telegram.validate_api_base_url(url)


def test_create_session():
    assert telegram.create_session() is None

    session = telegram.create_session(
        "socks5://u:p@localhost:1080", "https://tg.example.com/"
    )
    assert isinstance(session, AiohttpSession)
    assert session.proxy == "socks5://u:p@localhost:1080"
    assert session.api.api_url("TOKEN", "getMe") == (
        "https://tg.example.com/botTOKEN/getMe"
    )

    with pytest.raises(ValueError):
        telegram.create_session("https://proxy.test:443")
    with pytest.raises(ValueError):
        telegram.create_session("", "http://tg.example.com")


def test_bot_manager_skips_invalid_settings(monkeypatch, caplog):
    monkeypatch.setattr(telegram.BotManager, "_instance", None)
    monkeypatch.setattr(telegram, "TELEGRAM_API_TOKEN", "1:abc")
    monkeypatch.setattr(telegram, "TELEGRAM_PROXY_URL", "ftp://bad:1")

    assert asyncio.run(telegram.BotManager.get_instance()) is None
    assert "Telegram notifications are off" in caplog.text
