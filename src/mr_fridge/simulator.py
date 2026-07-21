from __future__ import annotations

import argparse
import asyncio
import json

import httpx


async def run(base_url: str, cycles: int, anomaly: bool) -> None:
    async with httpx.AsyncClient(base_url=base_url.rstrip("/"), timeout=60) as client:
        for index in range(cycles):
            response = await client.post(
                "/api/simulate/door-cycle",
                params={"anomaly": str(anomaly).lower()},
            )
            response.raise_for_status()
            print(json.dumps({"cycle": index + 1, **response.json()}, indent=2))


def main() -> None:
    parser = argparse.ArgumentParser(description="Simulate Mr. Fridge door cycles")
    parser.add_argument("--url", default="http://127.0.0.1:8080")
    parser.add_argument("--cycles", type=int, default=1)
    parser.add_argument("--anomaly", action="store_true")
    args = parser.parse_args()
    asyncio.run(run(args.url, args.cycles, args.anomaly))


if __name__ == "__main__":
    main()
