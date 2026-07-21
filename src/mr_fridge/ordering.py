from __future__ import annotations

from datetime import UTC, datetime
import re
from datetime import timedelta
from typing import Protocol

from .database import Database
from .models import (
    OrderIntent,
    OrderStatus,
    QuotedItem,
    RestockItem,
    RestockPlan,
    UserProfile,
)


class Merchant(Protocol):
    name: str

    def quote(self, item: RestockItem) -> QuotedItem | None: ...

    async def submit(self, order: OrderIntent, idempotency_key: str) -> str: ...


class MockMerchant:
    """Local catalog and fake checkout. This adapter never contacts a retailer."""

    name = "mock"
    _catalog = {
        "milk carton": ("mock-milk-1l", 3.49, "dairy", ["vegetarian"], ["milk"], 3.39),
        "egg": ("mock-eggs-12", 0.42, "protein", ["vegetarian"], ["egg"], 0.45),
        "yogurt": ("mock-yogurt", 1.35, "dairy", ["vegetarian"], ["milk"], 1.29),
        "cheese": ("mock-cheese", 5.25, "dairy", ["vegetarian"], ["milk"], 5.10),
        "butter": ("mock-butter", 4.75, "dairy", ["vegetarian"], ["milk"], 4.69),
        "apple": ("mock-apple", 0.85, "produce", ["vegan", "vegetarian"], [], 0.89),
        "orange": ("mock-orange", 0.95, "produce", ["vegan", "vegetarian"], [], 0.99),
        "banana": ("mock-banana", 0.35, "produce", ["vegan", "vegetarian"], [], 0.39),
        "tomato": ("mock-tomato", 0.80, "produce", ["vegan", "vegetarian"], [], 0.85),
        "cucumber": (
            "mock-cucumber",
            1.10,
            "produce",
            ["vegan", "vegetarian"],
            [],
            1.05,
        ),
        "leafy vegetables": (
            "mock-leafy",
            3.10,
            "produce",
            ["vegan", "vegetarian"],
            [],
            2.99,
        ),
        "juice bottle": (
            "mock-juice",
            4.20,
            "pantry",
            ["vegan", "vegetarian"],
            [],
            3.99,
        ),
    }

    def quote(self, item: RestockItem) -> QuotedItem | None:
        entry = self._catalog.get(item.name.lower().strip())
        if not entry:
            return None
        (
            sku,
            unit_price,
            catalog_category,
            dietary_tags,
            allergens,
            market_median,
        ) = entry
        payload = item.model_dump()
        payload["category"] = catalog_category
        return QuotedItem(
            **payload,
            unit_price=unit_price,
            sku=sku,
            dietary_tags=dietary_tags,
            allergens=allergens,
            metadata_complete=True,
            market_median_price=market_median,
            market_price_source="SF demo median; replace with live provider quotes",
        )

    async def submit(self, order: OrderIntent, idempotency_key: str) -> str:
        return f"mock-order-{idempotency_key}"

    @classmethod
    def catalog_items(cls) -> list[dict]:
        return [
            {
                "name": name,
                "sku": entry[0],
                "unit_price": entry[1],
                "category": entry[2],
                "dietary_tags": entry[3],
                "allergens": entry[4],
                "market_median_price": entry[5],
                "price_source": "SF demo median; not a live store quote",
            }
            for name, entry in cls._catalog.items()
        ]


class OrderingService:
    """Deterministic policy gate between model output and merchant action."""

    def __init__(self, db: Database, merchant: Merchant, min_confidence: float = 0.72):
        self.db = db
        self.merchant = merchant
        self.min_confidence = min_confidence

    def _quote_and_validate(
        self,
        plan: RestockPlan,
        profile: UserProfile,
    ) -> tuple[list[QuotedItem], list[str], list[str]]:
        quoted: list[QuotedItem] = []
        flags: list[str] = []
        approval_reasons: list[str] = []
        forbidden = {
            value.lower().strip() for value in profile.allergens + profile.dislikes
        }
        allowed_categories = {
            value.lower().strip() for value in profile.allowed_categories
        }
        inventory = {
            item.label.lower().strip(): item for item in self.db.list_inventory()
        }
        staples = {item.name.lower().strip(): item for item in profile.staples}
        planned_names: set[str] = set()

        for item in plan.items:
            name = item.name.lower().strip()
            if name in planned_names:
                flags.append(f"{item.name}: duplicate item in restock proposal")
                continue
            planned_names.add(name)
            if item.confidence < self.min_confidence:
                flags.append(f"{item.name}: confidence below {self.min_confidence:.2f}")
                continue
            if any(term and term in name for term in forbidden):
                flags.append(f"{item.name}: conflicts with an allergen or dislike")
                continue
            staple = staples.get(name)
            if staple is None:
                flags.append(f"{item.name}: not on the configured staple allowlist")
                continue
            observed = inventory.get(name)
            if observed is None:
                flags.append(f"{item.name}: no confirmed camera history")
                continue
            if not observed.ever_confirmed_present:
                flags.append(f"{item.name}: never confirmed present by the camera")
                continue
            if not observed.baseline_established:
                flags.append(
                    f"{item.name}: initial camera count is awaiting confirmation"
                )
                continue
            if observed.status == "check" or observed.pending_quantity is not None:
                flags.append(
                    f"{item.name}: inventory decrease is awaiting confirmation"
                )
                continue
            if observed.confidence < self.min_confidence:
                flags.append(
                    f"{item.name}: camera confidence below {self.min_confidence:.2f}"
                )
                continue
            shortfall = staple.target_quantity - observed.quantity
            if shortfall <= 0:
                flags.append(f"{item.name}: confirmed inventory is not below target")
                continue
            if item.quantity > shortfall:
                flags.append(
                    f"{item.name}: proposed quantity exceeds confirmed shortage"
                )
                continue
            if self.db.has_open_order_for(item.name, timedelta(hours=24)):
                flags.append(f"{item.name}: duplicate order exists within 24 hours")
                continue
            quote = self.merchant.quote(item)
            if quote is None:
                flags.append(f"{item.name}: no allowlisted merchant SKU")
                continue
            # Trust merchant catalog metadata, never an LLM-supplied category.
            catalog_category = quote.category.lower().strip()
            if catalog_category in forbidden:
                flags.append(
                    f"{item.name}: catalog category conflicts with an allergen or dislike"
                )
                continue
            trusted_allergens = {
                self._normalise_preference(value) for value in quote.allergens
            }
            if trusted_allergens & {
                self._normalise_preference(value) for value in forbidden
            }:
                flags.append(
                    f"{item.name}: trusted catalog allergen metadata conflicts with the profile"
                )
                continue
            diet_conflict = self._diet_conflict(quote, profile)
            if diet_conflict:
                flags.append(f"{item.name}: {diet_conflict}")
                continue
            if not quote.metadata_complete:
                approval_reasons.append(
                    f"{item.name}: ingredient and diet metadata need review"
                )
            if catalog_category not in allowed_categories:
                flags.append(f"{item.name}: catalog category is not allowed")
                continue
            if quote.unit_price > profile.max_item_price:
                flags.append(f"{item.name}: unit price exceeds item limit")
                continue
            if quote.market_median_price is None or quote.market_median_price <= 0:
                approval_reasons.append(f"{item.name}: first-time price needs review")
            elif (
                quote.unit_price
                > quote.market_median_price * profile.price_outlier_ratio
            ):
                percent = round(
                    (quote.unit_price / quote.market_median_price - 1) * 100
                )
                approval_reasons.append(
                    f"{item.name}: price is {percent}% above the local median"
                )
            quoted.append(quote)

        total = sum(item.quantity * item.unit_price for item in quoted)
        if total > profile.max_order_total:
            flags.append("quoted cart exceeds the configured order limit")
        month_start = datetime.now(UTC).replace(
            day=1, hour=0, minute=0, second=0, microsecond=0
        )
        if (
            self.db.submitted_order_total_since(month_start) + total
            > profile.monthly_grocery_budget
        ):
            flags.append("cart would exceed the configured monthly grocery budget")
        return quoted, flags, approval_reasons

    def _submission_flags(self, order: OrderIntent, profile: UserProfile) -> list[str]:
        flags: list[str] = []
        forbidden = {
            value.lower().strip() for value in profile.allergens + profile.dislikes
        }
        allowed_categories = {
            value.lower().strip() for value in profile.allowed_categories
        }
        inventory = {
            item.label.lower().strip(): item for item in self.db.list_inventory()
        }
        staples = {item.name.lower().strip(): item for item in profile.staples}
        for item in order.items:
            name = item.name.lower().strip()
            if any(term and term in name for term in forbidden):
                flags.append(f"{item.name}: now conflicts with an allergen or dislike")
            current_quote = self.merchant.quote(
                RestockItem.model_validate(item.model_dump())
            )
            if current_quote is None:
                flags.append(f"{item.name}: merchant SKU is no longer allowlisted")
            else:
                # Re-read trusted catalog metadata in case it changed after proposal.
                catalog_category = current_quote.category.lower().strip()
                if catalog_category in forbidden:
                    flags.append(
                        f"{item.name}: catalog category now conflicts with an allergen or dislike"
                    )
                if catalog_category not in allowed_categories:
                    flags.append(f"{item.name}: catalog category is no longer allowed")
                current_allergens = {
                    self._normalise_preference(value)
                    for value in current_quote.allergens
                }
                normalized_forbidden = {
                    self._normalise_preference(value) for value in forbidden
                }
                if current_allergens & normalized_forbidden:
                    flags.append(
                        f"{item.name}: catalog allergen metadata now conflicts with the profile"
                    )
                diet_conflict = self._diet_conflict(current_quote, profile)
                if diet_conflict:
                    flags.append(f"{item.name}: {diet_conflict}")
                if current_quote.sku != item.sku:
                    flags.append(f"{item.name}: merchant SKU changed after proposal")
                if current_quote.unit_price != item.unit_price:
                    flags.append(f"{item.name}: merchant price changed after proposal")
            if item.unit_price > profile.max_item_price:
                flags.append(f"{item.name}: unit price exceeds the current item limit")
            observed = inventory.get(name)
            staple = staples.get(name)
            if observed is None or staple is None:
                flags.append(
                    f"{item.name}: shortage evidence or staple permission was removed"
                )
            elif not observed.ever_confirmed_present:
                flags.append(
                    f"{item.name}: camera has never confirmed this item present"
                )
            elif not observed.baseline_established:
                flags.append(f"{item.name}: initial camera count is not confirmed")
            elif observed.status == "check" or observed.pending_quantity is not None:
                flags.append(f"{item.name}: inventory is awaiting confirmation")
            elif observed.confidence < self.min_confidence:
                flags.append(f"{item.name}: camera confidence is now too low")
            elif item.quantity > max(0, staple.target_quantity - observed.quantity):
                flags.append(
                    f"{item.name}: cart exceeds the current confirmed shortage"
                )
        if order.estimated_total > profile.max_order_total:
            flags.append("order exceeds the current total limit")
        month_start = datetime.now(UTC).replace(
            day=1, hour=0, minute=0, second=0, microsecond=0
        )
        if (
            self.db.submitted_order_total_since(month_start) + order.estimated_total
            > profile.monthly_grocery_budget
        ):
            flags.append("order exceeds the remaining monthly grocery budget")
        return flags

    async def create_from_plan(
        self,
        plan: RestockPlan,
        profile: UserProfile,
    ) -> OrderIntent | None:
        if not plan.items:
            return None
        items, flags, approval_reasons = self._quote_and_validate(plan, profile)
        if (
            not items
            and flags
            and all("duplicate order exists within 24 hours" in flag for flag in flags)
        ):
            # The earlier pending/submitted order already represents this
            # shortage. Do not turn every later inventory revision into another
            # blocked cart and alert.
            return None
        total = round(sum(item.quantity * item.unit_price for item in items), 2)
        status = (
            OrderStatus.BLOCKED if flags or not items else OrderStatus.PENDING_APPROVAL
        )
        order = OrderIntent(
            status=status,
            items=items,
            estimated_total=total,
            currency=profile.currency,
            summary=plan.summary,
            policy_flags=flags,
            approval_reasons=approval_reasons,
            provider=self.merchant.name,
        )
        self.db.add_order(order)

        if (
            order.status == OrderStatus.PENDING_APPROVAL
            and profile.auto_order_enabled
            and not profile.require_confirmation
            and not order.approval_reasons
        ):
            return await self.submit(order.id, profile, explicit_approval=False)
        return order

    async def submit(
        self,
        order_id: str,
        profile: UserProfile,
        *,
        explicit_approval: bool,
    ) -> OrderIntent:
        order = self.db.get_order(order_id)
        if not order:
            raise KeyError(order_id)
        if order.status == OrderStatus.SUBMITTED:
            return order
        if order.status != OrderStatus.PENDING_APPROVAL:
            raise ValueError(f"order in {order.status.value} state cannot be submitted")
        if not explicit_approval and (
            not profile.auto_order_enabled or profile.require_confirmation
        ):
            raise PermissionError("autonomous checkout is not enabled")
        if not explicit_approval and order.approval_reasons:
            raise PermissionError(
                "order requires review: " + "; ".join(order.approval_reasons)
            )
        submission_flags = self._submission_flags(order, profile)
        if submission_flags:
            raise PermissionError("; ".join(submission_flags))

        external_id = await self.merchant.submit(order, idempotency_key=order.id)
        submitted = order.model_copy(
            update={"status": OrderStatus.SUBMITTED, "external_id": external_id}
        )
        self.db.update_order(submitted)
        self.db.add_event(
            "order_submitted",
            {
                "order_id": submitted.id,
                "external_id": external_id,
                "provider": self.merchant.name,
                "mock": self.merchant.name == "mock",
            },
        )
        return submitted

    def cancel(self, order_id: str) -> OrderIntent:
        order = self.db.get_order(order_id)
        if not order:
            raise KeyError(order_id)
        if order.status != OrderStatus.PENDING_APPROVAL:
            raise ValueError(f"order in {order.status.value} state cannot be cancelled")
        cancelled = order.model_copy(update={"status": OrderStatus.CANCELLED})
        return self.db.update_order(cancelled)

    @staticmethod
    def _normalise_preference(value: str) -> str:
        return " ".join(re.sub(r"[^a-z0-9]+", " ", value.lower()).split())

    def _diet_conflict(self, item: QuotedItem, profile: UserProfile) -> str | None:
        diets = {self._normalise_preference(value) for value in profile.diets}
        tags = {self._normalise_preference(value) for value in item.dietary_tags}
        allergens = {self._normalise_preference(value) for value in item.allergens}
        category = self._normalise_preference(item.category)
        if "vegan" in diets and "vegan" not in tags:
            return "does not satisfy the configured vegan preference"
        if "vegetarian" in diets and not ({"vegetarian", "vegan"} & tags):
            return "does not satisfy the configured vegetarian preference"
        if {"dairy free", "lactose free"} & diets and (
            category == "dairy" or "milk" in allergens
        ):
            return "conflicts with the configured dairy-free preference"
        if "egg free" in diets and "egg" in allergens:
            return "conflicts with the configured egg-free preference"
        return None
