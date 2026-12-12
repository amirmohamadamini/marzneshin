import asyncio
import sys

from app.marzneshin import main


if __name__ == "__main__":
    # grpcio can hang at shutdown with the Windows proactor event loop.
    factory = asyncio.SelectorEventLoop if sys.platform == "win32" else None
    asyncio.run(main(), loop_factory=factory)
