from __future__ import annotations

from pathlib import Path

import httpx
import pytest

import mr_fridge.api as api_module
from mr_fridge.api import create_app
from mr_fridge.config import Settings
from mr_fridge.models import OrderIntent, OrderStatus, QuotedItem, UserProfile


def settings_for(tmp_path: Path, **overrides) -> Settings:
    values = {
        "database_path": tmp_path / "commerce.db",
        "capture_directory": tmp_path / "captures",
        "recording_directory": tmp_path / "recordings",
        "web_directory": tmp_path / "web",
        "camera_backend": "mock",
        "video_backend": "phone",
        "vision_backend": "mock",
        "llm_backend": "mock",
        "serial_port": None,
    }
    values.update(overrides)
    return Settings(**values)


def pending_demo_order() -> OrderIntent:
    return OrderIntent(
        status=OrderStatus.PENDING_APPROVAL,
        items=[
            QuotedItem(
                name="apple",
                category="produce",
                quantity=2,
                unit="item",
                reason="Below configured target.",
                confidence=0.95,
                unit_price=0.85,
                sku="mock-apple",
                dietary_tags=["vegan"],
                metadata_complete=True,
                market_median_price=0.89,
            )
        ],
        estimated_total=1.70,
        currency="USD",
        summary="Demo restock",
        provider="mock",
    )


class FakeKroger:
    def __init__(self, client_id: str, client_secret: str) -> None:
        assert client_id == "client-id"
        assert client_secret == "client-secret"

    async def locations(self, zip_code: str, radius_miles: int) -> list[dict]:
        assert (zip_code, radius_miles) == ("94103", 5)
        return [{"locationId": "351", "name": "Foods Co"}]

    async def products(self, term: str, location_id: str) -> list[dict]:
        assert (term, location_id) == ("milk", "351")
        return [{"productId": "milk-1", "description": "Milk"}]


class FakeInstacart:
    def __init__(self, api_key: str, environment: str) -> None:
        assert api_key == "instacart-key"
        assert environment == "development"

    async def create_order_link(
        self, order: OrderIntent, profile: UserProfile
    ) -> str:
        assert order.status == OrderStatus.PENDING_APPROVAL
        assert profile.location_postal_code == "94103"
        return "https://instacart.example/list/demo"


class FakeStripe:
    def __init__(
        self, secret_key: str, success_url: str, cancel_url: str
    ) -> None:
        assert secret_key == "sk_test_demo"
        assert success_url.endswith("stripe=success")
        assert cancel_url.endswith("stripe=cancelled")

    async def create_session(self, order: OrderIntent) -> dict:
        assert order.provider == "mock"
        return {
            "session_id": "cs_test_demo",
            "url": "https://checkout.stripe.test/demo",
            "demo_only": True,
        }


@pytest.mark.asyncio
async def test_commerce_provider_browse_and_review_handoffs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(api_module, "KrogerCatalogClient", FakeKroger)
    monkeypatch.setattr(api_module, "InstacartShoppingListClient", FakeInstacart)
    monkeypatch.setattr(api_module, "StripeTestCheckout", FakeStripe)
    app = create_app(
        settings_for(
            tmp_path,
            kroger_client_id="client-id",
            kroger_client_secret="client-secret",
            kroger_location_id="351",
            instacart_api_key="instacart-key",
            stripe_secret_key="sk_test_demo",
        )
    )

    async with app.router.lifespan_context(app):
        order = app.state.controller.db.add_order(pending_demo_order())
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            providers = await client.get("/api/grocery/providers")
            stores = await client.get(
                "/api/grocery/stores", params={"zip_code": "94103", "radius_miles": 5}
            )
            products = await client.get(
                "/api/grocery/products",
                params={"provider": "kroger", "term": "milk"},
            )
            handoff = await client.post(f"/api/orders/{order.id}/instacart-link")
            checkout = await client.post(
                f"/api/orders/{order.id}/stripe-test-session"
            )
            persisted_order = await client.get("/api/orders")
            events = await client.get("/api/events")

    assert providers.status_code == 200
    assert providers.json()["kroger"]["consumer_checkout"] is False
    assert providers.json()["stripe"]["grocery_store_checkout"] is False
    assert stores.json()["locations"][0]["name"] == "Foods Co"
    assert products.json()["products"][0]["productId"] == "milk-1"
    assert handoff.json()["requires_user_review_and_checkout"] is True
    assert handoff.json()["purchase_completed"] is False
    assert checkout.json() == {
        "session_id": "cs_test_demo",
        "url": "https://checkout.stripe.test/demo",
        "demo_only": True,
    }
    assert persisted_order.json()[0]["status"] == "pending_approval"
    kinds = {event["kind"] for event in events.json()}
    assert "shopping_list_handoff_created" in kinds
    assert "stripe_test_session_created" in kinds


@pytest.mark.asyncio
async def test_unconfigured_live_providers_fail_closed_and_mock_catalog_works(
    tmp_path: Path,
) -> None:
    app = create_app(settings_for(tmp_path))
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            providers = await client.get("/api/grocery/providers")
            stores = await client.get("/api/grocery/stores")
            products = await client.get(
                "/api/grocery/products", params={"provider": "mock", "term": "apple"}
            )
            missing_order = await client.post(
                "/api/orders/not-found/instacart-link"
            )

    assert providers.json()["instacart"]["configured"] is False
    assert stores.status_code == 503
    assert products.status_code == 200
    assert [item["name"] for item in products.json()["products"]] == ["apple"]
    # Configuration is checked before an order lookup, preventing false promises
    # that the external handoff is available.
    assert missing_order.status_code == 503


@pytest.mark.asyncio
async def test_production_stripe_key_is_never_accepted(tmp_path: Path) -> None:
    app = create_app(settings_for(tmp_path, stripe_secret_key="sk_live_forbidden"))
    async with app.router.lifespan_context(app):
        order = app.state.controller.db.add_order(pending_demo_order())
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            providers = await client.get("/api/grocery/providers")
            response = await client.post(
                f"/api/orders/{order.id}/stripe-test-session"
            )

    assert providers.json()["stripe"]["configured"] is False
    assert providers.json()["stripe"]["configuration_error"] == (
        "only Stripe test-mode keys are accepted"
    )
    assert response.status_code == 503
    assert "test-mode" in response.json()["detail"]
