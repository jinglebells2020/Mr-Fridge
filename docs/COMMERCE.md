# Grocery and payment integrations

No integration in this prototype is allowed to make an unattended real purchase. The LLM may propose a basket, but deterministic profile, allergen, price, category, monthly-budget, and approval rules remain authoritative.

## Capability matrix

| Provider | Implemented capability | Checkout boundary |
| --- | --- | --- |
| Mock merchant | Local demo catalog, deterministic quotes, policy checks, and simulated order submission. No merchant network or payment details are used. | `POST /api/orders/{order_id}/approve` changes only the local mock order; no money moves. |
| Kroger / Foods Co | OAuth client-credential access to Kroger-owned locations and product search. A location ID is required for live store price/availability data. Kroger's official public collection documents its [Locations and Products APIs](https://www.postman.com/kroger/the-kroger-co-s-public-workspace/documentation/ki6utqb/kroger-public-apis). | This implementation is read-only and has no cart or checkout call. The public API does not provide a consumer checkout that Mr. Fridge can complete. |
| Instacart | Creates an Instacart `shopping_list` product link from an unblocked, non-empty order awaiting approval. The API returns a `products_link_url` as described by Instacart's [Create shopping list page](https://docs.instacart.com/developer_platform_api/api/products/create_shopping_list_page). | The link is a handoff. The user selects the store and exact products, reviews substitutions, availability, fees, delivery details, and total, then personally completes checkout on Instacart. Creating the link does not mark the order purchased. |
| Stripe | Creates a Stripe-hosted Checkout Session for an unblocked pending **mock** order, using only an `sk_test_...` key. Stripe documents the hosted flow in [Checkout](https://docs.stripe.com/payments/checkout). | Test cards/test funds only. This session represents Mr. Fridge's demo merchant and neither buys Kroger/Instacart groceries nor pays an arbitrary store. Paying third-party sellers would require a contracted marketplace and connected merchant accounts; see [Stripe Connect charges](https://docs.stripe.com/connect/charges). |

Foods Co is a Kroger banner, so a San Francisco Foods Co location can appear in Kroger location results. This is catalog discovery, not evidence of an ordering partnership.

## Configuration

```dotenv
# Kroger/Foods Co location and catalog search
MR_FRIDGE_KROGER_CLIENT_ID=
MR_FRIDGE_KROGER_CLIENT_SECRET=
# Optional default store; otherwise pass location_id on product search.
MR_FRIDGE_KROGER_LOCATION_ID=

# Instacart handoff; keep development for judge tests.
MR_FRIDGE_INSTACART_API_KEY=
MR_FRIDGE_INSTACART_ENVIRONMENT=development

# Optional Stripe demo checkout. Live secret keys are rejected.
MR_FRIDGE_STRIPE_SECRET_KEY=sk_test_...
# Reserved for a future client-side Stripe flow; not required by current endpoints.
MR_FRIDGE_STRIPE_PUBLISHABLE_KEY=
MR_FRIDGE_STRIPE_SUCCESS_URL=https://fridge-demo.example.test/?stripe=success
MR_FRIDGE_STRIPE_CANCEL_URL=https://fridge-demo.example.test/?stripe=cancelled
```

Keep provider secrets server-side and out of the web bundle, logs, screenshots, and source control. Production Instacart links can lead to a real user checkout, so do not use `MR_FRIDGE_INSTACART_ENVIRONMENT=production` in a judge or automated test environment.

## API surface

All routes below also require `X-Mr-Fridge-Token` when `MR_FRIDGE_ACCESS_TOKEN` is configured.

| Request | Result |
| --- | --- |
| `GET /api/grocery/providers` | Credential-free capability/configuration status; never returns secrets. |
| `GET /api/grocery/stores?zip_code=94103&radius_miles=10` | Kroger-owned locations near the ZIP code. |
| `GET /api/grocery/products?provider=mock&term=milk` | Local demo catalog search. |
| `GET /api/grocery/products?provider=kroger&term=milk&location_id={id}` | Kroger product, availability, and location-specific price data. |
| `POST /api/orders/{order_id}/instacart-link` | Instacart handoff URL; only for a non-empty, unblocked order in `pending_approval`. |
| `POST /api/orders/{order_id}/stripe-test-session` | Stripe test Checkout URL; only for a non-empty, unblocked, pending mock order. |
| `POST /api/orders/{order_id}/approve` | Explicitly submits to the local mock merchant; it is not Kroger, Instacart, or Stripe checkout. |
| `POST /api/orders/{order_id}/cancel` | Cancels an eligible local order. |

## Failure-safe behavior

- An unconfigured provider returns `503`; missing or invalid search input returns `422`; an ineligible or policy-blocked order returns `409`; and an upstream provider failure returns `502`.
- A failed Kroger lookup, Instacart link request, or Stripe session request does not submit the order or mark a purchase complete. Handoff/audit events are written only after the provider returns a valid result.
- A Stripe key that does not start with `sk_test_` is rejected. Provider status reports the configuration error without exposing the key.
- Instacart link creation refuses empty orders, non-pending orders, and any order with unresolved policy flags. The user must still review and check out on Instacart.
- A price anomaly, exceeded item/order/monthly limit, missing trusted dietary/allergen metadata, or changed catalog quote must remain blocked or require explicit review according to the order policy. The current ESP32-S3 node has no gas sensors; neither an image-age estimate nor optional legacy telemetry can authorize a purchase.
- Automated tests must use the mock merchant or mocked HTTP transports. Do not enter a real card, follow a production Instacart checkout, or run tests that can spend money.
