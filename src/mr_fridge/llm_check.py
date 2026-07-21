from __future__ import annotations

import asyncio
import json

from .config import Settings
from .models import InventoryItem, Staple, UserProfile, utc_now
from .planner import build_planner


async def run() -> None:
    settings = Settings()
    if settings.llm_backend not in {"openai", "openrouter"}:
        raise RuntimeError(
            "Set MR_FRIDGE_LLM_BACKEND=openrouter or openai before running this check"
        )
    planner = build_planner(settings)
    profile = UserProfile(
        diets=["vegetarian"],
        goals=[{"name": "reduce food waste", "target": "restock only shortages"}],
        staples=[Staple(name="apple", target_quantity=4, category="produce")],
    )
    inventory = [
        InventoryItem(
            label="apple",
            category="produce",
            quantity=2,
            confidence=0.95,
            last_seen_at=utc_now(),
        )
    ]
    plan = await planner.propose(inventory, profile, [])
    print(json.dumps(plan.model_dump(mode="json"), indent=2))


def main() -> None:
    asyncio.run(run())


if __name__ == "__main__":
    main()
