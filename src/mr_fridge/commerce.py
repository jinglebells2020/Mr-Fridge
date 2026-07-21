from __future__ import annotations

import base64
from typing import Any

import httpx

from .models import OrderIntent, UserProfile


class KrogerCatalogClient:
    """Public Kroger/Foods Co location and product-price client.

    Public access stops at catalog/search and user-authorized cart addition; it
    does not expose consumer checkout.
    """

    def __init__(
        self,
        client_id: str,
        client_secret: str,
        *,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self.client_id = client_id
        self.client_secret = client_secret
        self.client = client
        self._access_token: str | None = None

    async def _request_client(self) -> tuple[httpx.AsyncClient, bool]:
        return (self.client, False) if self.client is not None else (httpx.AsyncClient(timeout=30), True)

    async def access_token(self) -> str:
        if self._access_token:
            return self._access_token
        client, owns_client = await self._request_client()
        credentials = base64.b64encode(
            f"{self.client_id}:{self.client_secret}".encode()
        ).decode()
        try:
            response = await client.post(
                "https://api.kroger.com/v1/connect/oauth2/token",
                headers={"Authorization": f"Basic {credentials}"},
                data={"grant_type": "client_credentials", "scope": "product.compact"},
            )
            response.raise_for_status()
            payload = response.json()
        finally:
            if owns_client:
                await client.aclose()
        token = payload.get("access_token") if isinstance(payload, dict) else None
        if not isinstance(token, str) or not token:
            raise RuntimeError("Kroger token response is invalid")
        self._access_token = token
        return token

    async def _get(self, path: str, params: dict[str, Any]) -> dict:
        token = await self.access_token()
        client, owns_client = await self._request_client()
        try:
            response = await client.get(
                f"https://api.kroger.com/v1{path}",
                params=params,
                headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
            )
            response.raise_for_status()
            payload = response.json()
        finally:
            if owns_client:
                await client.aclose()
        if not isinstance(payload, dict) or not isinstance(payload.get("data"), list):
            raise RuntimeError("Kroger returned an invalid response")
        return payload

    async def locations(self, zip_code: str, radius_miles: int = 10) -> list[dict]:
        payload = await self._get(
            "/locations",
            {
                "filter.zipCode.near": zip_code,
                "filter.radiusInMiles": radius_miles,
                "filter.limit": 20,
            },
        )
        return payload["data"]

    async def products(self, term: str, location_id: str) -> list[dict]:
        payload = await self._get(
            "/products",
            {
                "filter.term": term,
                "filter.locationId": location_id,
                "filter.limit": 20,
            },
        )
        return payload["data"]


class InstacartShoppingListClient:
    def __init__(
        self,
        api_key: str,
        environment: str,
        *,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self.api_key = api_key
        self.base_url = (
            "https://connect.instacart.com"
            if environment == "production"
            else "https://connect.dev.instacart.tools"
        )
        self.client = client

    async def create_order_link(
        self,
        order: OrderIntent,
        profile: UserProfile,
    ) -> str:
        health_filters = []
        normalized_diets = {value.lower().replace("-", " ") for value in profile.diets}
        for preference, filter_name in (
            ("vegan", "VEGAN"),
            ("gluten free", "GLUTEN_FREE"),
            ("kosher", "KOSHER"),
        ):
            if preference in normalized_diets:
                health_filters.append(filter_name)
        line_items = []
        for item in order.items:
            line_item: dict[str, Any] = {
                "name": item.name,
                "line_item_measurements": [
                    {"quantity": item.quantity, "unit": "each"}
                ],
            }
            if health_filters:
                line_item["filters"] = {"health_filters": health_filters}
            line_items.append(line_item)
        request = {
            "title": "Mr. Fridge restock list",
            "link_type": "shopping_list",
            "expires_in": 7,
            "instructions": [
                "Review store, exact products, ingredients, substitutions, fees, and total before checkout."
            ],
            "line_items": line_items,
        }
        owns_client = self.client is None
        client = self.client or httpx.AsyncClient(timeout=30)
        try:
            response = await client.post(
                f"{self.base_url}/idp/v1/products/products_link",
                headers={
                    "Authorization": f"Bearer {self.api_key}",
                    "Accept": "application/json",
                    "Content-Type": "application/json",
                },
                json=request,
            )
            response.raise_for_status()
            payload = response.json()
        finally:
            if owns_client:
                await client.aclose()
        url = payload.get("products_link_url") if isinstance(payload, dict) else None
        if not isinstance(url, str) or not url.startswith(("https://", "http://")):
            raise RuntimeError("Instacart returned no shopping-list URL")
        return url


class StripeTestCheckout:
    """Explicit test-mode checkout for the demo merchant only."""

    def __init__(
        self,
        secret_key: str,
        success_url: str,
        cancel_url: str,
        *,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        if not secret_key.startswith("sk_test_"):
            raise ValueError("only a Stripe sk_test_ key is accepted by the demo integration")
        self.secret_key = secret_key
        self.success_url = success_url
        self.cancel_url = cancel_url
        self.client = client

    async def create_session(self, order: OrderIntent) -> dict:
        form: dict[str, str] = {
            "mode": "payment",
            "success_url": self.success_url,
            "cancel_url": self.cancel_url,
            "client_reference_id": order.id,
            "metadata[demo_only]": "true",
            "metadata[order_id]": order.id,
        }
        for index, item in enumerate(order.items):
            prefix = f"line_items[{index}]"
            form.update(
                {
                    f"{prefix}[quantity]": str(item.quantity),
                    f"{prefix}[price_data][currency]": order.currency.lower(),
                    f"{prefix}[price_data][unit_amount]": str(
                        round(item.unit_price * 100)
                    ),
                    f"{prefix}[price_data][product_data][name]": f"DEMO — {item.name}",
                }
            )
        owns_client = self.client is None
        client = self.client or httpx.AsyncClient(timeout=30)
        try:
            response = await client.post(
                "https://api.stripe.com/v1/checkout/sessions",
                auth=(self.secret_key, ""),
                data=form,
                headers={"Idempotency-Key": f"mr-fridge-demo-{order.id}"},
            )
            response.raise_for_status()
            payload = response.json()
        finally:
            if owns_client:
                await client.aclose()
        session_id = payload.get("id") if isinstance(payload, dict) else None
        url = payload.get("url") if isinstance(payload, dict) else None
        if not isinstance(session_id, str) or not isinstance(url, str):
            raise RuntimeError("Stripe returned an invalid Checkout Session")
        return {"session_id": session_id, "url": url, "demo_only": True}
