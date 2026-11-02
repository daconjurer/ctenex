"""Load for the failure drill: places orders and reports what clients saw each second.

    uv run python drill/load.py seed 3000          # resting orders that never cross
    uv run python drill/load.py run --seconds 60   # orders that rest and trade

Each `run` line is the seconds since the start and the count of each outcome in that
second: HTTP status codes, `timeout` and `error` (no response at all).
"""

import argparse
import asyncio
import random
import time
from collections import Counter
from decimal import Decimal
from uuid import uuid4

import httpx

# The seeded contracts; prices on a 0.05 grid and quantities in fives suit all three
CONTRACTS = ["UK-BL-MAR-25", "DE-BL-MAR-25", "UK-BL-Q2-25"]


def order(side: str, price: Decimal) -> dict:
    return {
        "contract_id": random.choice(CONTRACTS),
        "trader_id": str(uuid4()),
        "side": side,
        "type": "limit",
        "price": str(price),
        "quantity": str(5 * random.randint(1, 4)),
    }


def tick(low: int, high: int) -> Decimal:
    return Decimal(random.randint(low * 20, high * 20)) / 20


async def post(client: httpx.AsyncClient, body: dict) -> str:
    try:
        return str((await client.post("/v1/orders", json=body)).status_code)
    except httpx.TimeoutException:
        return "timeout"
    except httpx.TransportError:
        return "error"


async def seed(client: httpx.AsyncClient, count: int, workers: int) -> None:
    """Bids below 90 and asks above 110: they rest and never trade."""
    outcomes: Counter[str] = Counter()
    remaining = iter(range(count))

    async def worker():
        for i in remaining:
            side = "buy" if i % 2 else "sell"
            price = tick(50, 90) if side == "buy" else tick(110, 150)
            outcomes[await post(client, order(side, price))] += 1

    await asyncio.gather(*(worker() for _ in range(workers)))
    print(dict(outcomes))


async def run(client: httpx.AsyncClient, seconds: float, workers: int) -> None:
    """Orders around 100 on both sides: some rest, some trade."""
    per_second: dict[int, Counter[str]] = {}
    start = time.monotonic()

    async def worker():
        while time.monotonic() - start < seconds:
            side = random.choice(["buy", "sell"])
            outcome = await post(client, order(side, tick(95, 105)))
            # Counted when the response arrives, which is what a client experiences
            done = int(time.monotonic() - start)
            per_second.setdefault(done, Counter())[outcome] += 1

    await asyncio.gather(*(worker() for _ in range(workers)))
    for second in range(max(per_second) + 1):
        counts = per_second.get(second, Counter())
        shown = " ".join(f"{k}={v}" for k, v in sorted(counts.items()))
        print(f"t={second:>3}s {shown or '(no responses)'}")
    total = sum(per_second.values(), Counter())
    print("total", dict(total))


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://localhost:8000")
    parser.add_argument("--workers", type=int, default=8)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("seed").add_argument("count", type=int)
    commands.add_parser("run").add_argument("--seconds", type=float, default=60)
    args = parser.parse_args()

    async with httpx.AsyncClient(base_url=args.url, timeout=5) as client:
        if args.command == "seed":
            await seed(client, args.count, args.workers)
        else:
            await run(client, args.seconds, args.workers)


if __name__ == "__main__":
    asyncio.run(main())
