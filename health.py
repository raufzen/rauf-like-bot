"""Tiny HTTP health server for PaaS hosts (Render / Koyeb / etc).

The Telegram bot uses long polling, so it doesn't need inbound HTTP — but
free web services usually require the app to listen on $PORT and respond to
health checks. This server does exactly that.
"""
import os

from aiohttp import web


def _port():
    try:
        return int(os.environ.get("PORT") or 0)
    except Exception:
        return 0


async def start_health(port=None):
    """Start a background web server on $PORT. Returns runner or None."""
    port = int(port or _port() or 0)
    if port <= 0:
        return None

    async def ok(_request):
        return web.json_response({
            "status": "ok",
            "service": "RAUFZEN LIKE BOT",
            "channel": "t.me/buildwithrauf",
        })

    async def root(_request):
        return web.Response(
            text="RAUFZEN LIKE BOT is running. Telegram: @Freefirelikebyrauf_bot",
            content_type="text/plain")

    app = web.Application()
    app.router.add_get("/", root)
    app.router.add_get("/health", ok)
    runner = web.AppRunner(app, access_log=None)
    await runner.setup()
    site = web.TCPSite(runner, "0.0.0.0", port)
    await site.start()
    print("   Health server: http://0.0.0.0:%d/" % port, flush=True)
    return runner
