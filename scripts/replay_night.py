"""Replay one or more night fixtures against a running HTTP server in their prescribed arrival order.

Each fixture file may hold one night object or a JSON list of nights. Every original session_id is
replaced by a fresh unique id, so files can be replayed repeatedly and side by side."""
import argparse
import asyncio
import json
import time
import uuid
from pathlib import Path

import httpx


def differences(delivery, status, actual):
    if "status" not in delivery and "body" not in delivery:
        return []
    expected = delivery.get("body") or {}
    failures = []
    if "status" in delivery and status != delivery["status"]:
        failures.append(f"HTTP {status}, expected {delivery['status']}")
    for key, value in expected.items():
        if key == "explanation":
            if not isinstance(actual.get(key), str) or not actual[key].strip():
                failures.append("missing explanation")
        elif json.dumps(actual.get(key), sort_keys=True) != json.dumps(value, sort_keys=True):
            failures.append(f"{key}: expected {value!r}, got {actual.get(key)!r}")
    if "facts" not in expected and actual.get("facts"):
        failures.append("unexpected facts")
    return failures


async def replay(base_url, fixture):
    sessions = {}
    results = []
    async with httpx.AsyncClient(base_url=base_url, timeout=8, trust_env=False) as client:
        async def send(delivery):
            original = delivery["event"].get("session_id")
            sid = sessions.setdefault(original, "demo-" + uuid.uuid4().hex)
            event = dict(delivery["event"], session_id=sid)
            start = time.perf_counter()
            response = await client.post("/decide", json=event)
            try:
                body = response.json()
            except ValueError:
                body = {"_non_json": response.text[:200]}
            errors = differences(delivery, response.status_code, body if isinstance(body, dict) else {})
            results.append((event["seq"], 1000*(time.perf_counter()-start), errors))
        completed_blocks = set()
        for delivery in fixture["deliveries"]:
            if "block" not in delivery:
                await send(delivery)
                continue
            block = delivery["block"]
            if block in completed_blocks:
                continue
            completed_blocks.add(block)
            group = {d["event"]["seq"]:d for d in fixture["deliveries"] if d.get("block") == block}
            tasks = []
            waves = fixture.get("waves") or []
            order = waves[block].get("order") if isinstance(block, int) and block < len(waves) else None
            for seq in (order or list(group)):
                if seq in group:
                    tasks.append(asyncio.create_task(send(group[seq])))
                await asyncio.sleep(.025)
            await asyncio.gather(*tasks)
    for seq, latency, errors in sorted(results):
        print(f"{seq}: {latency:.1f} ms", ", ".join(errors) or "PASS")
    passed = sum(not errors for _,_,errors in results)
    print(f"{passed}/{len(results)} deliveries passed")
    return passed == len(fixture["deliveries"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixture", type=Path, nargs="+", default=[Path("spec/Night_Watch_Night_0.json")],
                        help="one or more fixture files (each a night object or a list of nights)")
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    args = parser.parse_args()
    ok = True
    for path in args.fixture:
        data = json.loads(path.read_bytes())
        for night in data if isinstance(data, list) else [data]:
            print(f"== {path.name} night {night.get('night', '?')}")
            ok = asyncio.run(replay(args.base_url, night)) and ok
    raise SystemExit(int(not ok))
