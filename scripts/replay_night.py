"""Replay a fixture against a running HTTP server in its prescribed arrival order."""
import argparse
import asyncio
import json
import time
import uuid
from pathlib import Path

import httpx


def differences(delivery, status, actual):
    expected = delivery["body"]
    failures = []
    if status != delivery["status"]:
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
    session_id = "demo-" + uuid.uuid4().hex
    results = []
    async with httpx.AsyncClient(base_url=base_url, timeout=8, trust_env=False) as client:
        async def send(delivery):
            event = dict(delivery["event"], session_id=session_id)
            start = time.perf_counter()
            response = await client.post("/decide", json=event)
            errors = differences(delivery, response.status_code, response.json())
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
            for seq in fixture["waves"][block]["order"]:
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
    parser.add_argument("--fixture", type=Path, default=Path("spec/Night_Watch_Night_0.json"))
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    args = parser.parse_args()
    raise SystemExit(int(not asyncio.run(replay(args.base_url, json.loads(args.fixture.read_bytes())))))
