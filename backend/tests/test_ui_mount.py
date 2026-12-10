"""The dashboard is served at "/" without changing the graded routes."""
import asyncio

import httpx

from backend.app.main import app
from .samples import samples


def test_dashboard_served_and_api_unchanged():
    async def go():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
            page = await c.get("/")
            assert page.status_code == 200 and "<div id=\"root\">" in page.text or "root" in page.text
            health = await c.get("/health")
            assert (health.status_code, health.json()) == (200, {"status": "ok"})
            start, _, tx = samples()
            assert (await c.post("/decide", json=start)).json()["decision"] == "ACK"
            assert (await c.post("/decide", json=tx(2))).json()["balance_after"] == 90
            bad = await c.post("/decide", content=b"{")
            assert (bad.status_code, bad.json()) == (400, {"error": "MALFORMED_JSON"})
    asyncio.run(go())
