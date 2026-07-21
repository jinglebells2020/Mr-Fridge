from __future__ import annotations

import json
from typing import Protocol

import httpx

from .config import Settings
from .models import Alert, InventoryItem, RestockItem, RestockPlan, UserProfile


class Planner(Protocol):
    async def propose(
        self,
        inventory: list[InventoryItem],
        profile: UserProfile,
        alerts: list[Alert],
    ) -> RestockPlan: ...


class RuleBasedPlanner:
    """Offline planner used by the simulator and as a transparent fallback."""

    async def propose(
        self,
        inventory: list[InventoryItem],
        profile: UserProfile,
        alerts: list[Alert],
    ) -> RestockPlan:
        del alerts  # Air alerts never identify a product to replace.
        confirmed = [
            item
            for item in inventory
            if item.ever_confirmed_present
            and item.baseline_established
            and item.status != "check"
            and item.pending_quantity is None
        ]
        quantities = {item.label.lower(): item.quantity for item in confirmed}
        confidence = {item.label.lower(): item.confidence for item in confirmed}
        suggestions: list[RestockItem] = []
        excluded_for_diet: list[str] = []
        for staple in profile.staples:
            if self._staple_conflicts_with_supported_diet(staple, profile.diets):
                excluded_for_diet.append(staple.name)
                continue
            if staple.name.lower() not in quantities:
                # Absence from a first/partial camera frame is not confirmed
                # evidence that an item is missing.
                continue
            available = quantities.get(staple.name.lower(), 0)
            shortfall = staple.target_quantity - available
            if shortfall <= 0:
                continue
            evidence_confidence = confidence[staple.name.lower()]
            suggestions.append(
                RestockItem(
                    name=staple.name,
                    category=staple.category,
                    quantity=shortfall,
                    unit=staple.unit,
                    reason=f"Configured staple target is {staple.target_quantity}; camera inventory is {available}.",
                    confidence=evidence_confidence,
                )
            )
        summary = (
            "Restock configured staples that are below target."
            if suggestions
            else "All configured staples meet their target quantities."
        )
        if excluded_for_diet:
            summary += (
                " Some staples were excluded because they conflict with a supported "
                "diet rule; edit the staple list to choose replacements."
            )
        if profile.goals:
            summary += (
                " Free-text goals are recorded, but the local planner only acts on "
                "explicit staple targets."
            )
        return RestockPlan(summary=summary, items=suggestions)

    @staticmethod
    def _staple_conflicts_with_supported_diet(staple, diets: list[str]) -> bool:
        normalized_diets = {
            " ".join(
                "".join(
                    character if character.isalnum() else " "
                    for character in value.lower()
                ).split()
            )
            for value in diets
        }
        name = staple.name.lower()
        animal_terms = (
            "milk",
            "yogurt",
            "cheese",
            "butter",
            "egg",
            "meat",
            "fish",
            "chicken",
        )
        if "vegan" in normalized_diets and (
            staple.category.lower() == "dairy"
            or any(term in name for term in animal_terms)
        ):
            return True
        if "vegetarian" in normalized_diets and any(
            term in name for term in ("meat", "fish", "chicken")
        ):
            return True
        if {"dairy free", "lactose free"} & normalized_diets and (
            staple.category.lower() == "dairy"
            or any(
                term in name for term in ("milk", "yogurt", "cheese", "butter", "cream")
            )
        ):
            return True
        return "egg free" in normalized_diets and "egg" in name


def restrict_plan_to_confirmed_history(
    plan: RestockPlan,
    inventory: list[InventoryItem],
) -> RestockPlan:
    """Drop planner output for staples never once confirmed present by vision."""

    reorderable = {
        item.label.lower().strip() for item in inventory if item.ever_confirmed_present
    }
    return plan.model_copy(
        update={
            "items": [
                item for item in plan.items if item.name.lower().strip() in reorderable
            ]
        }
    )


class OpenAIPlanner:
    def __init__(self, api_key: str, model: str):
        try:
            from openai import AsyncOpenAI
        except ImportError as exc:
            raise RuntimeError(
                "Install the openai package to use LLM_BACKEND=openai"
            ) from exc
        self.client = AsyncOpenAI(api_key=api_key)
        self.model = model

    async def propose(
        self,
        inventory: list[InventoryItem],
        profile: UserProfile,
        alerts: list[Alert],
    ) -> RestockPlan:
        context = {
            "inventory": [item.model_dump(mode="json") for item in inventory],
            "profile": profile.model_dump(mode="json"),
            "active_alerts": [
                alert.model_dump(mode="json")
                for alert in alerts
                if not alert.acknowledged
            ],
        }
        response = await self.client.responses.parse(
            model=self.model,
            reasoning={"effort": "low"},
            store=False,
            input=[
                {
                    "role": "system",
                    "content": (
                        "You prepare a conservative grocery restock proposal from structured fridge data. "
                        "Follow the user's diets, allergens, dislikes, goals, configured staple targets, and quantities. "
                        "Propose only evidence-backed shortages. Never claim an order was placed. "
                        "An air-quality alert means inspect the fridge; it does not identify a spoiled food and must not, by itself, add an item. "
                        "Do not invent prices, retailers, expiry dates, or hidden inventory. Keep reasons short."
                    ),
                },
                {"role": "user", "content": json.dumps(context, default=str)},
            ],
            text_format=RestockPlan,
        )
        parsed = getattr(response, "output_parsed", None)
        if parsed is not None:
            return RestockPlan.model_validate(parsed)
        for output in response.output:
            if getattr(output, "type", None) != "message":
                continue
            for item in output.content:
                if getattr(item, "type", None) == "refusal":
                    raise RuntimeError(f"planner request refused: {item.refusal}")
                if getattr(item, "parsed", None) is not None:
                    return RestockPlan.model_validate(item.parsed)
        raise RuntimeError("OpenAI planner returned no structured restock plan")


class OpenRouterPlanner:
    """OpenRouter chat-completions planner with strict structured output."""

    def __init__(
        self,
        api_key: str,
        model: str,
        *,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self.api_key = api_key
        self.model = model
        self.client = client

    async def propose(
        self,
        inventory: list[InventoryItem],
        profile: UserProfile,
        alerts: list[Alert],
    ) -> RestockPlan:
        context = {
            "inventory": [item.model_dump(mode="json") for item in inventory],
            "profile": profile.model_dump(mode="json"),
            "active_alerts": [
                alert.model_dump(mode="json")
                for alert in alerts
                if not alert.acknowledged
            ],
        }
        request = {
            "model": self.model,
            "messages": [
                {
                    "role": "system",
                    "content": (
                        "Prepare a conservative grocery restock proposal from structured "
                        "fridge data. Follow diets, allergens, dislikes, goals, explicit "
                        "staple targets, and quantities. Propose only confirmed shortages. "
                        "Never claim checkout occurred, invent a price or SKU, infer spoilage "
                        "from an air anomaly, or add an item that is not a configured staple."
                    ),
                },
                {"role": "user", "content": json.dumps(context, default=str)},
            ],
            "response_format": {
                "type": "json_schema",
                "json_schema": {
                    "name": "restock_plan",
                    "strict": True,
                    "schema": RestockPlan.model_json_schema(),
                },
            },
            "provider": {"require_parameters": True},
        }
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
            "HTTP-Referer": "https://mr-fridge.local",
            "X-OpenRouter-Title": "Mr. Fridge",
        }

        owns_client = self.client is None
        client = self.client or httpx.AsyncClient(timeout=60)
        try:
            response = await client.post(
                "https://openrouter.ai/api/v1/chat/completions",
                headers=headers,
                json=request,
            )
            response.raise_for_status()
            payload = response.json()
        finally:
            if owns_client:
                await client.aclose()

        try:
            choice = payload["choices"][0]
            if choice.get("finish_reason") == "error":
                raise ValueError("provider returned an in-band error")
            content = choice["message"]["content"]
            if not isinstance(content, str):
                raise TypeError("message content is not text")
            return RestockPlan.model_validate(json.loads(content))
        except (
            KeyError,
            IndexError,
            TypeError,
            ValueError,
            json.JSONDecodeError,
        ) as exc:
            raise RuntimeError(
                "OpenRouter returned no valid structured restock plan"
            ) from exc


def build_planner(settings: Settings) -> Planner:
    if settings.llm_backend == "openai":
        if not settings.openai_api_key:
            raise RuntimeError("OPENAI_API_KEY is required when LLM_BACKEND=openai")
        return OpenAIPlanner(settings.openai_api_key, settings.openai_model)
    if settings.llm_backend == "openrouter":
        if not settings.openrouter_api_key:
            raise RuntimeError(
                "OPENROUTER_API_KEY is required when LLM_BACKEND=openrouter"
            )
        return OpenRouterPlanner(
            settings.openrouter_api_key,
            settings.openrouter_model,
        )
    return RuleBasedPlanner()
