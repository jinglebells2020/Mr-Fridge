from __future__ import annotations

import pytest

from mr_fridge.database import Database
from mr_fridge.models import (
    BoundingBox,
    Detection,
    OrderIntent,
    OrderStatus,
    RestockItem,
    RestockPlan,
    Staple,
    UserProfile,
)
from mr_fridge.ordering import MockMerchant, OrderingService


class RecordingMerchant(MockMerchant):
    def __init__(self) -> None:
        self.submissions: list[tuple[str, str]] = []

    async def submit(self, order: OrderIntent, idempotency_key: str) -> str:
        self.submissions.append((order.id, idempotency_key))
        return f"recorded-{idempotency_key}"


class ReclassifyingMerchant(RecordingMerchant):
    def __init__(self) -> None:
        super().__init__()
        self.category = "produce"

    def quote(self, item: RestockItem):
        quote = super().quote(item)
        if quote is None:
            return None
        return quote.model_copy(update={"category": self.category})


class HighPriceMerchant(RecordingMerchant):
    def quote(self, item: RestockItem):
        quote = super().quote(item)
        if quote is None:
            return None
        return quote.model_copy(update={"unit_price": 6.0, "market_median_price": 3.0})


def plan_for(
    name: str = "milk carton",
    *,
    category: str = "dairy",
    quantity: int = 1,
    confidence: float = 0.95,
) -> RestockPlan:
    return RestockPlan(
        summary="Restore a configured staple.",
        items=[
            RestockItem(
                name=name,
                category=category,
                quantity=quantity,
                reason="Below target.",
                confidence=confidence,
            )
        ],
    )


def confirm_missing(database: Database, name: str = "milk carton") -> None:
    detection = Detection(
        label=name,
        confidence=0.95,
        box=BoundingBox(x1=0.1, y1=0.1, x2=0.3, y2=0.4),
    )
    database.apply_inventory_observation([detection], missing_confirmations=2)
    database.apply_inventory_observation([detection], missing_confirmations=2)
    database.apply_inventory_observation([], missing_confirmations=2)
    database.apply_inventory_observation([], missing_confirmations=2)


@pytest.mark.asyncio
async def test_policy_blocks_low_confidence_and_forbidden_items(
    database: Database,
) -> None:
    service = OrderingService(database, RecordingMerchant(), min_confidence=0.8)
    profile = UserProfile(allergens=["apple"])
    plan = RestockPlan(
        summary="Candidates",
        items=[
            plan_for(confidence=0.79).items[0],
            plan_for(name="apple", category="produce").items[0],
        ],
    )

    order = await service.create_from_plan(plan, profile)

    assert order is not None
    assert order.status == OrderStatus.BLOCKED
    assert order.items == []
    assert order.estimated_total == 0
    assert order.policy_flags == [
        "milk carton: confidence below 0.80",
        "apple: conflicts with an allergen or dislike",
    ]


@pytest.mark.asyncio
async def test_policy_blocks_cart_over_total_limit(database: Database) -> None:
    service = OrderingService(database, RecordingMerchant())
    confirm_missing(database)

    order = await service.create_from_plan(
        plan_for(quantity=2),
        UserProfile(
            max_order_total=5.0,
            staples=[Staple(name="milk carton", target_quantity=2, category="dairy")],
        ),
    )

    assert order is not None
    assert order.status == OrderStatus.BLOCKED
    assert order.estimated_total == 6.98
    assert order.policy_flags == ["quoted cart exceeds the configured order limit"]


@pytest.mark.asyncio
async def test_policy_uses_catalog_category_not_planner_supplied_category(
    database: Database,
) -> None:
    service = OrderingService(database, RecordingMerchant())
    confirm_missing(database)
    profile = UserProfile(allowed_categories=["other"])

    order = await service.create_from_plan(
        plan_for(category="other"),
        profile,
    )

    assert order is not None
    assert order.status == OrderStatus.BLOCKED
    assert order.items == []
    assert order.policy_flags == ["milk carton: catalog category is not allowed"]


@pytest.mark.parametrize("name", ["milk carton", "yogurt"])
@pytest.mark.asyncio
async def test_policy_blocks_catalog_category_matching_allergen(
    database: Database,
    name: str,
) -> None:
    service = OrderingService(database, RecordingMerchant())
    confirm_missing(database, name)

    order = await service.create_from_plan(
        plan_for(name=name),
        UserProfile(
            allergens=["dairy"],
            staples=[Staple(name=name, target_quantity=1, category="dairy")],
        ),
    )

    assert order is not None
    assert order.status == OrderStatus.BLOCKED
    assert order.items == []
    assert order.policy_flags == [
        f"{name}: catalog category conflicts with an allergen or dislike"
    ]


@pytest.mark.asyncio
async def test_approval_and_repeated_submit_are_idempotent(database: Database) -> None:
    merchant = RecordingMerchant()
    service = OrderingService(database, merchant)
    confirm_missing(database)
    profile = UserProfile(auto_order_enabled=False, require_confirmation=True)
    order = await service.create_from_plan(plan_for(), profile)
    assert order is not None and order.status == OrderStatus.PENDING_APPROVAL

    with pytest.raises(PermissionError, match="autonomous checkout is not enabled"):
        await service.submit(order.id, profile, explicit_approval=False)
    assert merchant.submissions == []

    submitted = await service.submit(order.id, profile, explicit_approval=True)
    submitted_again = await service.submit(order.id, profile, explicit_approval=True)

    assert submitted.status == OrderStatus.SUBMITTED
    assert submitted_again.status == OrderStatus.SUBMITTED
    assert submitted.external_id == f"recorded-{order.id}"
    assert merchant.submissions == [(order.id, order.id)]


@pytest.mark.asyncio
async def test_open_order_prevents_duplicate_intent(database: Database) -> None:
    service = OrderingService(database, RecordingMerchant())
    confirm_missing(database)
    profile = UserProfile()

    first = await service.create_from_plan(plan_for(), profile)
    duplicate = await service.create_from_plan(plan_for(), profile)

    assert first is not None and first.status == OrderStatus.PENDING_APPROVAL
    assert duplicate is None
    assert len(database.list_orders()) == 1


@pytest.mark.asyncio
async def test_policy_rejects_llm_shortage_without_camera_history(
    database: Database,
) -> None:
    service = OrderingService(database, RecordingMerchant())

    order = await service.create_from_plan(plan_for(), UserProfile())

    assert order is not None
    assert order.status == OrderStatus.BLOCKED
    assert order.items == []
    assert order.policy_flags == ["milk carton: no confirmed camera history"]


@pytest.mark.asyncio
async def test_policy_rejects_pending_item_never_confirmed_present(
    database: Database,
) -> None:
    database.apply_inventory_observation(
        [
            Detection(
                label="milk carton",
                confidence=0.95,
                box=BoundingBox(x1=0.1, y1=0.1, x2=0.3, y2=0.4),
            )
        ],
        missing_confirmations=2,
    )
    service = OrderingService(database, RecordingMerchant())

    order = await service.create_from_plan(plan_for(), UserProfile())

    assert order is not None
    assert order.status == OrderStatus.BLOCKED
    assert order.items == []
    assert order.policy_flags == ["milk carton: never confirmed present by the camera"]


@pytest.mark.asyncio
async def test_submit_rechecks_shortage_after_inventory_returns(
    database: Database,
) -> None:
    merchant = RecordingMerchant()
    service = OrderingService(database, merchant)
    profile = UserProfile()
    confirm_missing(database)
    order = await service.create_from_plan(plan_for(), profile)
    assert order is not None and order.status == OrderStatus.PENDING_APPROVAL

    database.apply_inventory_observation(
        [
            Detection(
                label="milk carton",
                confidence=0.95,
                box=BoundingBox(x1=0.1, y1=0.1, x2=0.3, y2=0.4),
            )
        ],
        missing_confirmations=2,
    )

    with pytest.raises(
        PermissionError, match="cart exceeds the current confirmed shortage"
    ):
        await service.submit(order.id, profile, explicit_approval=True)
    assert merchant.submissions == []


@pytest.mark.asyncio
async def test_submit_rechecks_current_catalog_category_against_allergens(
    database: Database,
) -> None:
    merchant = ReclassifyingMerchant()
    service = OrderingService(database, merchant)
    confirm_missing(database)
    profile = UserProfile()
    order = await service.create_from_plan(plan_for(category="produce"), profile)
    assert order is not None and order.status == OrderStatus.PENDING_APPROVAL
    assert order.items[0].category == "produce"

    merchant.category = "dairy"
    restricted_profile = profile.model_copy(update={"allergens": ["dairy"]})

    with pytest.raises(PermissionError, match="catalog category now conflicts"):
        await service.submit(order.id, restricted_profile, explicit_approval=True)
    assert merchant.submissions == []


@pytest.mark.asyncio
async def test_policy_rejects_duplicate_items_within_one_plan(
    database: Database,
) -> None:
    service = OrderingService(database, RecordingMerchant())
    confirm_missing(database)
    duplicate_plan = RestockPlan(
        summary="Duplicate model output",
        items=[plan_for().items[0], plan_for().items[0]],
    )

    order = await service.create_from_plan(duplicate_plan, UserProfile())

    assert order is not None
    assert order.status == OrderStatus.BLOCKED
    assert order.policy_flags == ["milk carton: duplicate item in restock proposal"]


def test_profile_rejects_duplicate_normalized_staples() -> None:
    with pytest.raises(ValueError, match="staple names must be unique"):
        UserProfile(
            staples=[Staple(name="Milk Carton"), Staple(name=" milk   carton ")]
        )


def test_autonomy_requires_explicit_allergen_answer() -> None:
    with pytest.raises(ValueError, match="answer the allergen question"):
        UserProfile(auto_order_enabled=True, require_confirmation=False)


@pytest.mark.asyncio
async def test_trusted_catalog_metadata_blocks_vegan_conflict(
    database: Database,
) -> None:
    service = OrderingService(database, RecordingMerchant())
    confirm_missing(database)

    order = await service.create_from_plan(
        plan_for(),
        UserProfile(diets=["vegan"]),
    )

    assert order is not None and order.status == OrderStatus.BLOCKED
    assert order.policy_flags == [
        "milk carton: does not satisfy the configured vegan preference"
    ]


@pytest.mark.asyncio
async def test_catalog_allergen_metadata_blocks_nonlexical_conflict(
    database: Database,
) -> None:
    service = OrderingService(database, RecordingMerchant())
    confirm_missing(database, "cheese")
    profile = UserProfile(
        allergens=["milk"],
        allergen_status="provided",
        staples=[Staple(name="cheese", category="dairy")],
    )

    order = await service.create_from_plan(
        plan_for(name="cheese"),
        profile,
    )

    assert order is not None and order.status == OrderStatus.BLOCKED
    assert order.policy_flags == [
        "cheese: trusted catalog allergen metadata conflicts with the profile"
    ]


@pytest.mark.asyncio
async def test_price_outlier_forces_manual_review_even_when_autonomy_is_on(
    database: Database,
) -> None:
    merchant = HighPriceMerchant()
    service = OrderingService(database, merchant)
    confirm_missing(database)
    profile = UserProfile(
        allergen_status="none",
        auto_order_enabled=True,
        require_confirmation=False,
    )

    order = await service.create_from_plan(plan_for(), profile)

    assert order is not None and order.status == OrderStatus.PENDING_APPROVAL
    assert order.approval_reasons == [
        "milk carton: price is 100% above the local median"
    ]
    assert merchant.submissions == []


@pytest.mark.asyncio
async def test_monthly_grocery_budget_is_a_hard_limit(database: Database) -> None:
    service = OrderingService(database, RecordingMerchant())
    confirm_missing(database)
    profile = UserProfile(
        monthly_grocery_budget=5,
        staples=[Staple(name="milk carton", target_quantity=2, category="dairy")],
    )

    order = await service.create_from_plan(plan_for(quantity=2), profile)

    assert order is not None and order.status == OrderStatus.BLOCKED
    assert order.policy_flags == [
        "cart would exceed the configured monthly grocery budget"
    ]
