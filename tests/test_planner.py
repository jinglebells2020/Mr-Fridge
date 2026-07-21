from __future__ import annotations

import json

import httpx
import pytest

from mr_fridge.config import Settings
from mr_fridge.models import (
    InventoryItem,
    RestockItem,
    RestockPlan,
    Staple,
    UserProfile,
    utc_now,
)
from mr_fridge.planner import (
    OpenRouterPlanner,
    RuleBasedPlanner,
    build_planner,
    restrict_plan_to_confirmed_history,
)


@pytest.mark.asyncio
async def test_rules_planner_does_not_invent_shortage_without_camera_history() -> None:
    planner = RuleBasedPlanner()
    profile = UserProfile(staples=[Staple(name="milk carton", target_quantity=1)])

    plan = await planner.propose([], profile, [])

    assert plan.items == []


def test_llm_plan_is_stripped_when_staple_was_never_confirmed_present() -> None:
    plan = RestockPlan(
        summary="Restock milk.",
        items=[
            RestockItem(
                name="milk carton",
                category="dairy",
                quantity=1,
                reason="No inventory row.",
                confidence=0.95,
            )
        ],
    )
    never_confirmed = InventoryItem(
        label="milk carton",
        quantity=0,
        confidence=0.95,
        last_seen_at=utc_now(),
        baseline_established=False,
        ever_confirmed_present=False,
        status="check",
    )

    guarded = restrict_plan_to_confirmed_history(plan, [never_confirmed])

    assert never_confirmed.observation_state == "never_confirmed"
    assert guarded.items == []


def test_confirmed_zero_can_remain_in_evidence_backed_plan() -> None:
    plan = RestockPlan(
        summary="Restock milk.",
        items=[
            RestockItem(
                name="milk carton",
                category="dairy",
                quantity=1,
                reason="Confirmed zero.",
                confidence=0.95,
            )
        ],
    )
    confirmed_zero = InventoryItem(
        label="milk carton",
        quantity=0,
        confidence=0.95,
        last_seen_at=utc_now(),
        ever_confirmed_present=True,
        status="missing",
    )

    guarded = restrict_plan_to_confirmed_history(plan, [confirmed_zero])

    assert confirmed_zero.observation_state == "confirmed_zero"
    assert [item.name for item in guarded.items] == ["milk carton"]


@pytest.mark.asyncio
async def test_rules_planner_uses_confirmed_inventory_shortfall() -> None:
    planner = RuleBasedPlanner()
    profile = UserProfile(staples=[Staple(name="egg", target_quantity=6, unit="egg")])
    inventory = [
        InventoryItem(
            label="egg",
            category="protein",
            quantity=4,
            unit="egg",
            confidence=0.94,
            last_seen_at=utc_now(),
        )
    ]

    plan = await planner.propose(inventory, profile, [])

    assert len(plan.items) == 1
    assert plan.items[0].name == "egg"
    assert plan.items[0].quantity == 2
    assert plan.items[0].confidence == 0.94


@pytest.mark.asyncio
async def test_rules_planner_excludes_staples_that_conflict_with_vegan_profile() -> (
    None
):
    planner = RuleBasedPlanner()
    profile = UserProfile(
        diets=["vegan"],
        staples=[Staple(name="milk carton", target_quantity=1, category="dairy")],
    )
    inventory = [
        InventoryItem(
            label="milk carton",
            category="dairy",
            quantity=0,
            confidence=0.95,
            last_seen_at=utc_now(),
            status="missing",
        )
    ]

    plan = await planner.propose(inventory, profile, [])

    assert plan.items == []
    assert "excluded" in plan.summary


@pytest.mark.asyncio
async def test_openrouter_planner_uses_strict_schema_and_validates_response() -> None:
    seen_request: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["authorization"] == "Bearer test-openrouter-key"
        seen_request.update(json.loads(request.content))
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {
                            "content": json.dumps(
                                {
                                    "summary": "Restock apples.",
                                    "items": [
                                        {
                                            "name": "apple",
                                            "category": "produce",
                                            "quantity": 2,
                                            "unit": "item",
                                            "reason": "Below the configured target.",
                                            "confidence": 0.94,
                                        }
                                    ],
                                }
                            )
                        },
                    }
                ]
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        planner = OpenRouterPlanner(
            "test-openrouter-key", "openai/gpt-5.6-luna", client=client
        )
        plan = await planner.propose(
            [
                InventoryItem(
                    label="apple",
                    category="produce",
                    quantity=2,
                    confidence=0.94,
                    last_seen_at=utc_now(),
                )
            ],
            UserProfile(staples=[Staple(name="apple", target_quantity=4)]),
            [],
        )

    assert plan.items[0].quantity == 2
    assert seen_request["model"] == "openai/gpt-5.6-luna"
    assert seen_request["response_format"]["type"] == "json_schema"
    assert seen_request["response_format"]["json_schema"]["strict"] is True
    assert seen_request["provider"] == {"require_parameters": True}


@pytest.mark.asyncio
async def test_openrouter_planner_rejects_malformed_structured_response() -> None:
    transport = httpx.MockTransport(
        lambda request: httpx.Response(
            200,
            json={
                "choices": [
                    {"finish_reason": "stop", "message": {"content": "not-json"}}
                ]
            },
        )
    )
    async with httpx.AsyncClient(transport=transport) as client:
        planner = OpenRouterPlanner("test", "openai/gpt-5.6-luna", client=client)
        with pytest.raises(RuntimeError, match="no valid structured"):
            await planner.propose([], UserProfile(), [])


def test_openrouter_backend_requires_key() -> None:
    with pytest.raises(RuntimeError, match="OPENROUTER_API_KEY"):
        build_planner(Settings(llm_backend="openrouter", openrouter_api_key=None))
