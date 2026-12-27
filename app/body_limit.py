from fastapi import HTTPException, status
from starlette.datastructures import Headers
from starlette.types import ASGIApp, Message, Receive, Scope, Send

# Xray configs of nodes are the largest requests, far below this in practice.
MAX_BODY = 8 * 1024 * 1024
# A name and a password of 4096 characters, percent-encoded.
MAX_LOGIN_BODY = 64 * 1024
LOGIN_PATH = "/api/admins/token"


class LimitBody:
    """Refuse large requests while they arrive.

    FastAPI reads the whole body before it checks who is asking."""

    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)

        login = scope["path"].rstrip("/") == LOGIN_PATH
        limit = MAX_LOGIN_BODY if login else MAX_BODY
        received = 0

        def check(size: int):
            if size > limit:
                # Raised while a route reads the body, so it becomes a
                # normal error response.
                raise HTTPException(
                    status.HTTP_413_CONTENT_TOO_LARGE,
                    f"The request is larger than {limit // 1024} KiB",
                    headers={"Connection": "close"},
                )

        async def limited() -> Message:
            nonlocal received
            if received == 0:
                declared = Headers(scope=scope).get("content-length", "")
                check(int(declared) if declared.isdecimal() else 0)
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                check(received)
            return message

        await self.app(scope, limited, send)
