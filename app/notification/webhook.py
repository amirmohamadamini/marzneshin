import logging
import aiohttp
from fastapi.encoders import jsonable_encoder

from app.models.notification import Notification
from app.config.env import WEBHOOK_ADDRESS, WEBHOOK_SECRET

logger = logging.getLogger(__name__)

headers = {"x-webhook-secret": WEBHOOK_SECRET} if WEBHOOK_SECRET else None

# How much of an error response is logged, in bytes.
MAX_ERROR_BODY = 500


async def send_notification(notif: Notification) -> bool:
    """Send the notification to the webhook address provided by WEBHOOK_ADDRESS

    Args:
       notif (Notification): A single notification object to be sent.

    Returns:
        bool: returns True if an ok response received
    """

    result = await send_req(
        w_address=WEBHOOK_ADDRESS, data=jsonable_encoder(notif)
    )
    return result


async def send_req(w_address: str, data):
    try:
        logger.debug(f"Sending {len(data)} webhook updates to {w_address}")
        async with aiohttp.ClientSession() as session:
            async with session.post(
                w_address,
                json=data,
                headers=headers,
                # A redirect could carry the secret and the data elsewhere.
                allow_redirects=False,
            ) as r:
                if r.status == 200:
                    return True
                body = await r.content.read(MAX_ERROR_BODY)
                logger.error(
                    "Failed to send data to %s: %s %r",
                    w_address,
                    r.status,
                    body.decode("utf-8", "replace"),
                )
    except Exception as err:
        logger.error("Webhook error: %r", err)
    return False
