from __future__ import annotations

import base64
import json
from urllib.parse import parse_qs

import httpx
import pytest

from mr_fridge.commerce import (
    InstacartShoppingListClient,
    KrogerCatalogClient,
    StripeTestCheckout,
)
from mr_fridge.models import OrderIntent, OrderStatus, QuotedItem, UserProfile


def sample_order() -> OrderIntent:
    return OrderIntent(
        id="order-test-123",
        status=OrderStatus.PENDING_APPROVAL,
        items=[
            QuotedItem(
                name="apple",
                category="produce",
                quantity=3,
                unit="item",
                reason="Below the configured staple target.",
                confidence=0.96,
                unit_price=1.25,
                sku="mock-apple",
            ),
            QuotedItem(
                name="oat milk",
                category="dairy",
                quantity=1,
                unit="carton",
                reason="The current carton is nearly empty.",
                confidence=0.91,
                unit_price=4.79,
                sku="mock-oat-milk",
            ),
        ],
        estimated_total=8.54,
        currency="USD",
        summary="Demo restock.",
        provider="mock",
    )


@pytest.mark.asyncio
async def test_kroger_credentials_token_and_catalog_request_shapes() -> None:
    seen_requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_requests.append(request)
        if request.url.path == "/v1/connect/oauth2/token":
            expected_credentials = base64.b64encode(b"client-id:client-secret").decode()
            assert request.method == "POST"
            assert request.url.host == "api.kroger.com"
            assert request.headers["authorization"] == f"Basic {expected_credentials}"
            assert parse_qs(request.content.decode()) == {
                "grant_type": ["client_credentials"],
                "scope": ["product.compact"],
            }
            return httpx.Response(200, json={"access_token": "catalog-token"})

        assert request.method == "GET"
        assert request.headers["authorization"] == "Bearer catalog-token"
        assert request.headers["accept"] == "application/json"
        if request.url.path == "/v1/locations":
            assert dict(request.url.params) == {
                "filter.zipCode.near": "94103",
                "filter.radiusInMiles": "7",
                "filter.limit": "20",
            }
            return httpx.Response(
                200,
                json={"data": [{"locationId": "70400351", "name": "Foods Co"}]},
            )
        if request.url.path == "/v1/products":
            assert dict(request.url.params) == {
                "filter.term": "milk",
                "filter.locationId": "70400351",
                "filter.limit": "20",
            }
            return httpx.Response(
                200,
                json={"data": [{"productId": "000111", "description": "Milk"}]},
            )
        raise AssertionError(f"unexpected Kroger request: {request.url}")

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        catalog = KrogerCatalogClient(
            "client-id", "client-secret", client=client
        )
        locations = await catalog.locations("94103", radius_miles=7)
        products = await catalog.products("milk", "70400351")

    assert locations == [{"locationId": "70400351", "name": "Foods Co"}]
    assert products == [{"productId": "000111", "description": "Milk"}]
    assert [request.url.path for request in seen_requests].count(
        "/v1/connect/oauth2/token"
    ) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"access_token": ""},
        {"access_token": 123},
        [],
    ],
)
async def test_kroger_rejects_invalid_token_responses(payload: object) -> None:
    transport = httpx.MockTransport(
        lambda request: httpx.Response(200, json=payload)
    )
    async with httpx.AsyncClient(transport=transport) as client:
        catalog = KrogerCatalogClient("id", "secret", client=client)
        with pytest.raises(RuntimeError, match="token response is invalid"):
            await catalog.access_token()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"data": {}},
        {"data": None},
        [],
    ],
)
async def test_kroger_rejects_invalid_catalog_responses(payload: object) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/token"):
            return httpx.Response(200, json={"access_token": "token"})
        return httpx.Response(200, json=payload)

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(handler)
    ) as client:
        catalog = KrogerCatalogClient("id", "secret", client=client)
        with pytest.raises(RuntimeError, match="invalid response"):
            await catalog.locations("94103")


@pytest.mark.asyncio
async def test_kroger_http_errors_are_not_treated_as_catalog_results() -> None:
    transport = httpx.MockTransport(
        lambda request: httpx.Response(
            401,
            json={"error": "invalid_client"},
            request=request,
        )
    )
    async with httpx.AsyncClient(transport=transport) as client:
        catalog = KrogerCatalogClient("id", "bad-secret", client=client)
        with pytest.raises(httpx.HTTPStatusError) as error:
            await catalog.locations("94103")

    assert error.value.response.status_code == 401


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("environment", "expected_host", "diets", "expected_filters"),
    [
        ("development", "connect.dev.instacart.tools", [], None),
        (
            "production",
            "connect.instacart.com",
            ["Vegan", "gluten-free", "Kosher", "vegetarian"],
            ["VEGAN", "GLUTEN_FREE", "KOSHER"],
        ),
    ],
)
async def test_instacart_dev_and_prod_shopping_list_request(
    environment: str,
    expected_host: str,
    diets: list[str],
    expected_filters: list[str] | None,
) -> None:
    seen_body: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "POST"
        assert request.url.host == expected_host
        assert request.url.path == "/idp/v1/products/products_link"
        assert request.headers["authorization"] == "Bearer instacart-test-key"
        assert request.headers["accept"] == "application/json"
        assert request.headers["content-type"].startswith("application/json")
        seen_body.update(json.loads(request.content))
        return httpx.Response(
            200,
            json={"products_link_url": f"https://{expected_host}/store/list/abc"},
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        instacart = InstacartShoppingListClient(
            "instacart-test-key", environment, client=client
        )
        url = await instacart.create_order_link(
            sample_order(), UserProfile(diets=diets)
        )

    assert url == f"https://{expected_host}/store/list/abc"
    assert seen_body["title"] == "Mr. Fridge restock list"
    assert seen_body["link_type"] == "shopping_list"
    assert seen_body["expires_in"] == 7
    assert "Review store" in seen_body["instructions"][0]
    assert seen_body["line_items"][0]["name"] == "apple"
    assert seen_body["line_items"][0]["line_item_measurements"] == [
        {"quantity": 3, "unit": "each"}
    ]
    assert seen_body["line_items"][1]["line_item_measurements"] == [
        {"quantity": 1, "unit": "each"}
    ]
    if expected_filters is None:
        assert all("filters" not in item for item in seen_body["line_items"])
    else:
        assert all(
            item["filters"] == {"health_filters": expected_filters}
            for item in seen_body["line_items"]
        )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"products_link_url": ""},
        {"products_link_url": "/relative/link"},
        {"products_link_url": 123},
        [],
    ],
)
async def test_instacart_rejects_invalid_shopping_list_responses(
    payload: object,
) -> None:
    transport = httpx.MockTransport(
        lambda request: httpx.Response(200, json=payload)
    )
    async with httpx.AsyncClient(transport=transport) as client:
        instacart = InstacartShoppingListClient(
            "test-key", "development", client=client
        )
        with pytest.raises(RuntimeError, match="no shopping-list URL"):
            await instacart.create_order_link(sample_order(), UserProfile())


@pytest.mark.parametrize(
    "secret_key",
    ["", "sk_live_real-looking", "pk_test_publishable", "test_secret"],
)
def test_stripe_checkout_rejects_every_non_test_secret_key(secret_key: str) -> None:
    with pytest.raises(ValueError, match="only a Stripe sk_test_ key"):
        StripeTestCheckout(
            secret_key,
            "https://example.test/success",
            "https://example.test/cancel",
        )


@pytest.mark.asyncio
async def test_stripe_checkout_sends_test_form_idempotency_and_demo_metadata() -> None:
    seen_form: dict[str, list[str]] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "POST"
        assert request.url == httpx.URL(
            "https://api.stripe.com/v1/checkout/sessions"
        )
        expected_auth = base64.b64encode(b"sk_test_mr_fridge:").decode()
        assert request.headers["authorization"] == f"Basic {expected_auth}"
        assert request.headers["idempotency-key"] == (
            "mr-fridge-demo-order-test-123"
        )
        assert request.headers["content-type"].startswith(
            "application/x-www-form-urlencoded"
        )
        seen_form.update(parse_qs(request.content.decode()))
        return httpx.Response(
            200,
            json={
                "id": "cs_test_mr_fridge",
                "url": "https://checkout.stripe.test/c/pay/cs_test_mr_fridge",
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        checkout = StripeTestCheckout(
            "sk_test_mr_fridge",
            "https://app.example.test/payment/success",
            "https://app.example.test/payment/cancel",
            client=client,
        )
        result = await checkout.create_session(sample_order())

    assert seen_form == {
        "mode": ["payment"],
        "success_url": ["https://app.example.test/payment/success"],
        "cancel_url": ["https://app.example.test/payment/cancel"],
        "client_reference_id": ["order-test-123"],
        "metadata[demo_only]": ["true"],
        "metadata[order_id]": ["order-test-123"],
        "line_items[0][quantity]": ["3"],
        "line_items[0][price_data][currency]": ["usd"],
        "line_items[0][price_data][unit_amount]": ["125"],
        "line_items[0][price_data][product_data][name]": ["DEMO — apple"],
        "line_items[1][quantity]": ["1"],
        "line_items[1][price_data][currency]": ["usd"],
        "line_items[1][price_data][unit_amount]": ["479"],
        "line_items[1][price_data][product_data][name]": [
            "DEMO — oat milk"
        ],
    }
    assert result == {
        "session_id": "cs_test_mr_fridge",
        "url": "https://checkout.stripe.test/c/pay/cs_test_mr_fridge",
        "demo_only": True,
    }


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"id": "cs_test_only"},
        {"url": "https://checkout.stripe.test/session"},
        {"id": 123, "url": "https://checkout.stripe.test/session"},
        {"id": "cs_test_valid", "url": None},
        [],
    ],
)
async def test_stripe_checkout_rejects_invalid_session_responses(
    payload: object,
) -> None:
    transport = httpx.MockTransport(
        lambda request: httpx.Response(200, json=payload)
    )
    async with httpx.AsyncClient(transport=transport) as client:
        checkout = StripeTestCheckout(
            "sk_test_mr_fridge",
            "https://example.test/success",
            "https://example.test/cancel",
            client=client,
        )
        with pytest.raises(RuntimeError, match="invalid Checkout Session"):
            await checkout.create_session(sample_order())


@pytest.mark.asyncio
async def test_stripe_checkout_http_errors_are_not_treated_as_sessions() -> None:
    transport = httpx.MockTransport(
        lambda request: httpx.Response(
            400,
            json={"error": {"message": "bad request"}},
            request=request,
        )
    )
    async with httpx.AsyncClient(transport=transport) as client:
        checkout = StripeTestCheckout(
            "sk_test_mr_fridge",
            "https://example.test/success",
            "https://example.test/cancel",
            client=client,
        )
        with pytest.raises(httpx.HTTPStatusError) as error:
            await checkout.create_session(sample_order())

    assert error.value.response.status_code == 400
