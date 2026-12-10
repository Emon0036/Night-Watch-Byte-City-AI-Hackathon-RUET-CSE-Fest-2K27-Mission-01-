"""Problem Statement §6.2 timing table, exercised with the real values (1500 ms gap, 100 ms stagger,
late copy >= 4 s after give-up, ~30-request rush, 8 s per-request limit). Synthetic data only."""
import asyncio
import random
import time

import httpx

from backend.app.main import app
from .samples import samples

GAP_MS = 1500
LIMIT_S = 8.0


def client():
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t", timeout=30)


async def timed(c, event):
    t = time.perf_counter()
    r = await c.post("/decide", json=event)
    return r, time.perf_counter() - t


def test_health_ready_immediately():
    async def go():
        async with client() as c:
            r, took = await timed_get(c)
            assert r.status_code == 200 and r.json() == {"status": "ok"} and took < 1
    async def timed_get(c):
        t = time.perf_counter(); r = await c.get("/health"); return r, time.perf_counter() - t
    asyncio.run(go())


def test_out_of_order_wave_with_100ms_stagger_is_reordered_without_waiting_for_the_gap():
    async def go():
        async with client() as c:
            start, _, tx = samples(gap=GAP_MS)
            await c.post("/decide", json=start)
            late = asyncio.create_task(timed(c, tx(3)))          # seq 3 arrives first
            await asyncio.sleep(0.1)                               # max stagger inside a wave
            (r2, t2), (r3, t3) = await asyncio.gather(timed(c, tx(2)), late)
            assert r2.json()["balance_after"] == 90 and r3.json()["balance_after"] == 80   # applied in seq order
            assert t3 < 0.5 and t2 < 0.5                           # filled before the 1500 ms gap expired
    asyncio.run(go())


def test_dropped_event_is_given_up_after_gap_and_late_copy_is_stale():
    async def go():
        async with client() as c:
            start, _, tx = samples(gap=GAP_MS)
            await c.post("/decide", json=start)
            r3, t3 = await timed(c, tx(3))                         # seq 2 is dropped
            assert r3.status_code == 200 and r3.json()["balance_after"] == 90
            assert GAP_MS / 1000 - 0.05 <= t3 < LIMIT_S            # waited the gap, well inside 8 s
            await asyncio.sleep(4)                                 # late copy >= 4 s after give-up
            r2, t2 = await timed(c, tx(2))
            assert (r2.status_code, r2.json()) == (409, {"error": "STALE_SEQ"}) and t2 < 1
            r4, _ = await timed(c, tx(4))                          # night continues normally
            assert r4.json()["balance_after"] == 80
    asyncio.run(go())


def test_rush_of_30_shuffled_requests_all_answered_in_time_without_overspend():
    async def go():
        async with client() as c:
            start, _, tx = samples(gap=GAP_MS, balance=100)
            await c.post("/decide", json=start)
            seqs = list(range(2, 32))
            random.Random(7).shuffle(seqs)
            results = await asyncio.gather(*(timed(c, tx(s)) for s in seqs))
            assert all(r.status_code == 200 and took < LIMIT_S for r, took in results)
            by_seq = dict(zip(seqs, (r.json() for r, _ in results)))
            approved = [s for s in sorted(by_seq) if by_seq[s]["decision"] == "APPROVE"]
            assert approved == list(range(2, 12))                  # exactly 10 x 10 taka fit in 100, in seq order
            assert all(b["balance_after"] >= 0 for b in by_seq.values())
    asyncio.run(go())
