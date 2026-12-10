"""Run an isolated two-session burst against a local test server."""
import argparse
import asyncio
import math
import time
import httpx
from backend.tests.samples import samples


async def burst(base_url):
    durations = []
    async with httpx.AsyncClient(base_url=base_url,timeout=8,trust_env=False) as client:
        async def night():
            start,_,tx = samples(balance=150,gap=1500)
            assert (await client.post("/decide",json=start)).json()["decision"] == "ACK"
            async def send(seq):
                before = time.perf_counter()
                response = await client.post("/decide",json=tx(seq))
                durations.append((time.perf_counter()-before)*1000)
                body = response.json()
                assert response.status_code == 200 and body["balance_after"] == max(0,150-(seq-1)*10), (seq,body)
                assert body["decision"] == ("APPROVE" if seq<=16 else "DECLINE")
            await asyncio.gather(*(send(seq) for seq in reversed(range(2,32))))
        await asyncio.gather(night(),night())
    durations.sort()
    print(f"{len(durations)} debit responses verified across two sessions")
    for p in (50,95,99,100):
        print(f"p{p}: {durations[math.ceil(len(durations)*p/100)-1]:.1f} ms")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url",default="http://127.0.0.1:8000")
    asyncio.run(burst(parser.parse_args().base_url))
