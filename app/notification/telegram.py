import asyncio
import logging
from urllib.parse import urlsplit

from aiogram import Bot
from aiogram.client.default import DefaultBotProperties
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.enums import ParseMode
from aiogram.client.telegram import TelegramAPIServer
from aiogram.exceptions import (
    TelegramRetryAfter,
    TelegramUnauthorizedError,
)

from app.config.env import (
    TELEGRAM_API_BASE_URL,
    TELEGRAM_API_TOKEN,
    TELEGRAM_ADMIN_ID,
    TELEGRAM_LOGGER_CHANNEL_ID,
    TELEGRAM_PROXY_URL,
)
from app.models.notification import Notification
from app.notification.helper import create_text
from app.utils.proxy import (
    checked_port,
    mask_proxy_url,
    scrub,
    validate_proxy_url,
)

logger = logging.getLogger(__name__)

LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}
# Drop a message that Telegram wants to have later than this, in seconds.
MAX_RETRY_DELAY = 300


def validate_api_base_url(url: str) -> str:
    """Return a Bot API base URL without a trailing slash or raise."""
    url = url.strip().rstrip("/")
    parsed = urlsplit(url)
    if not parsed.hostname:
        raise ValueError("Telegram API base URL must include a host")
    # Any user info, even an empty one ("https://@host"), is refused.
    if parsed.query or parsed.fragment or "@" in parsed.netloc:
        raise ValueError(
            "Telegram API base URL must not have a query or credentials"
        )
    checked_port(parsed, "Telegram API base URL")
    if parsed.scheme == "https":
        return url
    if parsed.scheme == "http" and parsed.hostname in LOCAL_HOSTS:
        return url
    raise ValueError(
        "Telegram API base URL must use https (http only for localhost)"
    )


def create_session(
    proxy_url: str = "", api_base_url: str = ""
) -> AiohttpSession | None:
    """Build the bot HTTP session, or None to use aiogram's defaults."""
    if not (proxy_url or api_base_url):
        return None
    kwargs = {}
    if proxy_url:
        kwargs["proxy"] = validate_proxy_url(proxy_url)
    if api_base_url:
        kwargs["api"] = TelegramAPIServer.from_base(
            validate_api_base_url(api_base_url)
        )
    return AiohttpSession(**kwargs)


def _reason(error: Exception) -> str:
    """The text of an error without the bot token and the proxy password."""
    return scrub(
        str(error) or type(error).__name__, TELEGRAM_PROXY_URL
    ).replace(TELEGRAM_API_TOKEN, "***")


class BotManager:
    _instance = None

    @classmethod
    async def get_instance(cls):
        if cls._instance is None and TELEGRAM_API_TOKEN:
            try:
                session = create_session(
                    TELEGRAM_PROXY_URL, TELEGRAM_API_BASE_URL
                )
            except ValueError as exc:
                logger.error("Telegram notifications are off: %s", exc)
                return None

            cls._instance = Bot(
                token=TELEGRAM_API_TOKEN,
                default=DefaultBotProperties(parse_mode=ParseMode.HTML),
                session=session,
            )
            try:
                await cls._instance.get_me()
            except TelegramUnauthorizedError:
                logger.error("Telegram API token is not valid.")
            except Exception as exc:
                logger.error(
                    "Cannot reach the Telegram API%s: %s",
                    (
                        f" through proxy {mask_proxy_url(TELEGRAM_PROXY_URL)}"
                        if TELEGRAM_PROXY_URL
                        else ""
                    ),
                    _reason(exc),
                )
        return cls._instance


async def send_message(
    message: str,
    parse_mode=ParseMode.HTML,
):
    if not (bot := await BotManager.get_instance()):
        return

    for recipient_id in (TELEGRAM_ADMIN_ID or []) + [
        TELEGRAM_LOGGER_CHANNEL_ID
    ]:
        if not recipient_id:
            continue
        try:
            try:
                await bot.send_message(
                    recipient_id, message, parse_mode=parse_mode
                )
            except TelegramRetryAfter as limit:
                if limit.retry_after > MAX_RETRY_DELAY:
                    raise
                await asyncio.sleep(limit.retry_after)
                await bot.send_message(
                    recipient_id, message, parse_mode=parse_mode
                )
        except Exception as exc:
            # Connection errors of the proxy are no Telegram errors.
            logger.error("Cannot send to Telegram: %s", _reason(exc))


async def send_notification(notif: Notification):
    text = create_text(notif)
    await send_message(text)
