import re

from starlette.staticfiles import StaticFiles

# Only Vite content-addressed assets survive a dashboard upgrade unchanged.
_HASHED_ASSET = re.compile(r"-[A-Za-z0-9_-]{8}\.(?:js|css|woff2?|svg|png)$")


class DashboardFiles(StaticFiles):
    async def get_response(self, path, scope):
        response = await super().get_response(path, scope)
        if response.status_code in (200, 304):
            if self.html:
                response.headers["Content-Security-Policy"] = (
                    "script-src 'self'; frame-ancestors 'none'; "
                    "base-uri 'none'; object-src 'none'; form-action 'self'"
                )
            response.headers["Cache-Control"] = (
                "public, max-age=31536000, immutable"
                if _HASHED_ASSET.search(path)
                else "no-cache"
            )
        return response
