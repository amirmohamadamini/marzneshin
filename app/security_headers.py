from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send


FRAME_AND_OBJECT_POLICY = "frame-ancestors 'none'; object-src 'none'"
DEFAULT_CSP = f"{FRAME_AND_OBJECT_POLICY}; base-uri 'self'"
DASHBOARD_CSP = f"{FRAME_AND_OBJECT_POLICY}; base-uri 'none'; script-src 'self'; form-action 'self'"


class SecurityHeaders:
    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)

        async def send_headers(message: Message):
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers.setdefault("X-Content-Type-Options", "nosniff")
                headers.setdefault("Referrer-Policy", "no-referrer")
                headers.setdefault("X-Frame-Options", "DENY")
                # Templates and API docs can include inline and CDN scripts.
                headers.setdefault("Content-Security-Policy", DEFAULT_CSP)
            await send(message)

        await self.app(scope, receive, send_headers)
