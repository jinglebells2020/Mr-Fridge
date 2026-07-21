# Architecture and decision boundaries

## Current hardware boundary

The installed node is a single-USB-C **ESP32S3 CAM V1.0** with a likely OV3660 camera and an external magnetic door contact on GPIO14. It contains no onboard knock, light, motion, Hall, MQ, or other gas sensor. The hub is separate software that can run on a Mac, Linux server, or optional Raspberry Pi; it receives events and JPEGs over Wi-Fi.

The ceiling-mounted camera observes the transaction at the fridge opening rather than assuming it can see every final shelf position. The magnetic reed or push-pull Hall switch is the authoritative door-state input. The camera cannot observe light or motion while the ESP32-S3 is in deep sleep.

## Event sequence

1. With the door closed, the ESP32-S3 deinitializes the camera, turns off Wi-Fi, lowers CPU frequency, and enters deep sleep. GPIO14 (door contact) and a 30-minute heartbeat timer are the wake sources.
2. A stable-open door signal wakes the node. Firmware raises the CPU to 240 MHz, overlaps camera initialization with Wi-Fi association, and buffers up to three early JPEGs in PSRAM so the missing knock pre-trigger does not also lose the first network-association frames.
3. The node sends `door_opened` to `POST /api/events`. The hub opens one capture session and returns its session ID in the camera state.
4. Firmware detects the camera at runtime. OV3660/OV5640 use 1920×1080 JPEG; OV2640 falls back to 1600×1200. The node targets 15 accepted uploads per second, but sensor, JPEG size, Wi-Fi, and hub latency determine the measured rate.
5. Each frame is sent to `POST /api/camera/esp32/frame` with `X-Session-Id`, a monotonic `X-Sequence`, the hub token, and the camera token. The hub validates the JPEG, writes an ordered frame file, and publishes the same frame to the live viewer.
6. Recording continues while the user moves items into or out of the top-down view. A rapid open-close pulse that finishes before boot is bounded to eight seconds; a 15-minute safety limit prevents an unbounded active session.
7. Both ESP32 and phone preview JPEGs enter one source-neutral recognition buffer. The hub samples frames at a bounded interval, scores their brightness/sharpness, keeps a short recent window, and always includes the newest view so early empty-fridge frames do not dominate the final state.
8. A 500 ms stable-closed reed ends recording. The node posts `door_closed`, the hub closes the session, and the camera and radio shut down before the next deep sleep. The retained recognition frames remain available for that closing scan.
9. The hub sends up to three selected frames concurrently through the configured `VisionClient`. The current production client is an OpenRouter VLM; NVIDIA LocateAnything remains only a swappable future backend. A normalized item name must appear in at least 60% of successful frames; its count is the median number of separately boxed instances, and geometry/visible-condition evidence comes from the clearest matching frame. Individual failed frames are reported and tolerated, but the scan fails if every selected frame fails.
10. Inventory reconciliation treats the fused result as an authoritative full-fridge snapshot with temporal confirmation, as defined below.
11. After a successful observation, the planner proposes shortages relative to the user's staples, goals, dislikes, dietary rules, and budget.
12. Deterministic order policy checks visual evidence, allergens, category/SKU allowlists, max item price, order/monthly limits, price anomalies, confirmation settings, and duplicate protection. A real-money checkout is never an unrestricted LLM action.

The ESP32 recording is an ordered JPEG sequence, not hardware-encoded H.264. A viewer can see the latest accepted frame only while a session is active; sleep returns `409 camera is sleeping`. If Wi-Fi or the hub fails, the current firmware retries within a bounded active session rather than pretending frames were stored.

### Phone light-trigger fallback

The hardware-free phone test has no reed switch. After explicit camera permission,
it calibrates against four dark samples and treats three consecutive bright or
dark samples as open/close transitions with hysteresis and a cooldown. Standby
uses a requested 320×240, 1–2 fps local stream and uploads no dark frames. A
bright transition opens a normal session, upgrades the capture request to
1080p/15 fps, and runs one live overlay pass when enough frames are ready. The
ordinary close scan remains the authoritative final inventory reconciliation.
This brightness transition is only a supervised-test heuristic; the physical
door contact remains authoritative for installed hardware.

## Power and mounting constraints

`esp_camera_deinit()` stops capture clocks and releases buffers, but it does not physically remove camera-module power on a carrier without a load switch. Development-board LEDs, regulator quiescent current, the USB interface, camera standby current, and the external door circuit can dominate the ESP32-S3's own deep-sleep current. Battery claims therefore require measurements at the assembled node, not a data-sheet extrapolation.

The top-down mount should be rigid, condensation resistant, and framed so it cannot see faces or the room. It can observe hands and packages crossing the opening, but it cannot see through opaque shelves, containers, or occluding items. See [HARDWARE.md](HARDWARE.md) for the pin map, door-contact requirements, power measurement states, and mounting guidance.

## What the LLM may and may not do

The planner receives current inventory, user profile, budgets, and application-generated alerts. Its output is parsed and validated into `RestockPlan`.

It may:

- explain evidence-backed shortages;
- propose quantities consistent with configured staple targets and goals;
- account for dietary preferences, dislikes, and stated spending limits;
- produce a concise rationale for the UI.

It may not:

- call a retailer, payment provider, or submit an order directly;
- invent prices, SKUs, unseen inventory, or evidence of consumption;
- claim a visual estimate proves food freshness or safety;
- override allergens, allowlists, budgets, price gates, confirmation, or deduplication.

The policy, provider adapters, and audit trail remain ordinary application code. Kroger/Foods Co support is catalog discovery, Instacart is a user checkout handoff, and Stripe is test mode only; see [COMMERCE.md](COMMERCE.md).

## Item-age boundary

The vision model does **not** estimate when an item entered the fridge. A sealed package photo has no evidence for that claim. The hub persists `first_seen_at` when a separately localized item first appears in a confirmed scan. Server-side post-processing maps the open-vocabulary name to `data/shelf_life.json`, derived from USDA FSIS FoodKeeper, then computes `estimated_days_remaining = maximum_shelf_life_days - days_since_first_seen`. `spoilage_risk` combines that observation clock with visible-condition evidence. When FoodKeeper supplies only package-date guidance (for example plain milk), the server leaves numeric days unknown rather than inventing a duration.

The model reports only pixel-supported `visible_condition`: ripeness, browning, wilting, visible spoilage, and a short grounded note. A printed `use_by` or `best_before` date may override the first-seen calculation only when the exact text is genuinely legible and model confidence is at least 0.90. Existing inventory that predates `first_seen_at` tracking remains `null` and the UI says **Freshness unknown**; `last_seen_at` is never used as a backfill. Unknown purchase/open/cook history, temperature excursions, hidden damage, and unsafe handling remain outside what pixels can prove.

## Vision contract and post-processing

The OpenRouter request uses an open-vocabulary `name`; the 13 configured inventory labels are normalization targets, never an enum or detection whitelist. The provider must also return `quantity: 1`, `unit`, `confidence`, a non-null normalized `bbox`, `visible_condition`, and a printed-date evidence object. When no date is genuinely legible, that object carries an explicit `legible: false` sentinel and the server stores `printed_date: null`. It is never asked for purchase/entry date, days remaining, spoilage risk, or a shelf-life duration.

Server-side normalization lowercases and removes punctuation, then applies aliases from `data/shelf_life.json` (for example `cream cheese` → `cheese` and `strawberries` → `berries`). A name without a known alias remains a normalized open-vocabulary name; it is not coerced to one of the 13 targets.

Confidence-ranked de-duplication applies cross-label NMS at IoU 0.75, same-label NMS at IoU 0.45, and an additional same-label continuation rule for IoU ≥0.05 when boxes are at least 90% aligned on one axis and their centers are close on the other. Suppressed fragments remain same-label comparison anchors, so an A↔B↔C overlap chain cannot leave A and C as two instances. Cross-label overlap below 0.75 remains because adjacent or partially occluding foods are common in a top-down fridge view. De-duplication therefore runs over individually localized instances. The strict provider schema permits only `quantity: 1`, requires a box, and persistence defensively counts one unit per box even if an internal legacy caller bypasses model validation. Accepted failure mode: stacked or contiguous items the model cannot box separately are under-counted; unsupported grouped quantities never inflate inventory after NMS.

## Storage retention

Managed media uses a bounded three-tier policy:

- raw ESP32 frames, phone chunks, and unconsumed recognition candidates form a time ring and are retained for `MR_FRIDGE_RAW_FRAME_RETENTION_MINUTES` (15 minutes by default);
- the first accepted frame is retained as one `keyframe.jpg` per session;
- every exact frame submitted to a recognition call is copied into that session's `consumed/` tier.

`MR_FRIDGE_STORAGE_HARD_CAP_BYTES` sets an absolute managed-media cap (512 MiB by default). Enforcement removes expired raw files, then evicts least-recently-modified raw media, consumed scan evidence, and finally keyframes only if protected evidence alone exceeds the cap. Empty directories are cleaned after eviction. The manager enforces periodically during writes and immediately when its tracked size crosses the cap. `GET /api/ops/storage` exposes the managed total, cap, tier counts, database size, filesystem free space, and last eviction; the dashboard footer shows the current managed usage. This ops route is owner-only and is outside the read-only judge-pass allowlist.

## Inventory reconciliation semantics

A completed scan is an **authoritative snapshot**, not an additive observation and not a door-cycle delta. For each normalized label, the observation quantity replaces the prior quantity after confirmation. Repeated scans of the same shelf therefore do not increment inventory. Labels absent from a complete snapshot are candidates for removal even if the door event did not explicitly show the item leaving.

Confirmation rules:

- a multi-frame consensus can establish a new positive quantity immediately;
- a single uploaded image must repeat the same new positive quantity before it becomes durable;
- a lower quantity or complete absence must appear in two consecutive completed snapshots before replacement/removal;
- a different pending quantity restarts the confirmation count;
- failed scans and scans with no physical frame do not modify inventory.

Accepted failure mode: an occluded or out-of-frame item can remain stale for one extra completed scan, and an item that is permanently hidden may remain in inventory indefinitely. This delay is intentional; it avoids destructive removals from one hand-blocked or blurry view. The system does not infer a precise in/out transaction from a door cycle, so it can miss a brief item movement if the final authoritative views do not reveal the change.

`never_confirmed`, `pending_confirmation`, `confirmed_present`, and `confirmed_zero` are distinct inventory evidence states. Reordering is permitted only after an item has been confirmed present at least once. A configured staple absent from all confirmed camera history is unknown—not zero—and is removed from every planner proposal before an order intent can be created. A later `confirmed_zero` state is reorderable because it is evidence that a previously observed item is now gone.

## Open judged-demo access

The backend retains the legacy short-lived, read-only demo-pass endpoints for compatibility and their isolation tests remain in place, but the dashboard no longer presents token creation or consumption controls. A normal judged-demo browser session never sends an owner, camera, or demo token.

For the current judged deployment, both `MR_FRIDGE_ACCESS_TOKEN` and `MR_FRIDGE_PHONE_CAMERA_TOKEN` are intentionally unset. The dashboard therefore opens directly, the browser never renders an unlock dialog or pairing-token field, and all API reads, writes, camera uploads, settings, and test controls are public to anyone with the URL. This fully open mode is suitable only for the supervised mock-commerce demo: it must not be used with real payment or autonomous-order credentials. Setting either optional environment variable restores the corresponding server-side protection, although the simplified public-demo UI no longer contains a token-entry flow.

## Camera coverage limitations

The ceiling camera cannot provide complete coverage of the refrigerator. Blind or unreliable zones include door shelves when the door swings outside the ceiling camera's field of view, the underside of opaque shelves and drawers, the rear of deep shelves behind tall packages, shelf edges hidden by rails, and objects cropped at the image perimeter. The ketchup miss in `sample-0020-phone.jpg` was not a door-shelf miss: the bottle was in the main compartment but almost entirely outside the lower-right frame edge. Door-shelf inventory requires a second camera/view or an explicit user confirmation; it must not be inferred from an unobserved zone.

## Allergen-safety boundary

Vision-derived identity is never the sole basis for an allergen-safety statement to the user. The same yellow pepper was classified as `lemon` twice with 0.70 confidence in the M3 gate; visually similar nut butters or packaged ingredients can have materially dangerous consequences. Allergen claims and ordering checks must use trusted package/merchant ingredient metadata or explicit user confirmation. Unknown or incomplete metadata requires review, regardless of visual confidence.

## No air-quality sensing in the current node

There are no MQ channels or other odor/gas measurements in the ESP32-S3 camera node. Consequently, the current system has no basis for a “smelly,” air-quality, or gas-derived spoilage alert. Food warnings must come from visible evidence, user-entered dates, future validated temperature/history sensors, or explicit user reports—and should still ask the user to inspect the food.

The Python service retains disabled legacy telemetry/air-quality interfaces for compatibility with older experiments. They are not populated by this firmware, must remain behind `MR_FRIDGE_AIR_QUALITY_ENABLED=false` for the current build, and can never authorize a purchase.

## Data model

SQLite stores:

- current inventory with pending lower-count confirmation;
- first-seen observation time, visible condition, legible printed-date evidence, and sourced age guidance;
- capture paths and detection payloads;
- camera sessions, ordered ESP32 frame files, and event history;
- alerts and acknowledgement state;
- goals, preferences, statement-derived summaries, and autonomous-order limits;
- order intents, policy flags, provider/external IDs, and an operational audit trail;
- optional legacy telemetry only when an older integration explicitly enables it.

SQLite WAL is sufficient for one local hub process. A multi-device/cloud deployment should move the API database to PostgreSQL, store images in encrypted object storage with explicit retention controls, and give the ESP32-to-hub path an authenticated offline/retry design.

## Production work still required

- household identity, per-device enrollment, trusted TLS, secrets rotation, and revocation;
- signed firmware, watchdog and brownout reporting, durable offline upload queues, and over-the-air update policy;
- measured battery life, a camera-rail load switch if needed, external low-leakage input biases, and condensation testing;
- labelled top-down fridge-event datasets, transaction tracking, inventory correction, and barcode/receipt ingestion;
- validated temperature/history sensing before any cold-chain or food-safety claim;
- push/email notification adapters and user-controlled privacy/retention settings;
- contracted retailer checkout adapters with sandboxes, webhooks, idempotency, cancellation, and step-up approval;
- payment tokenization handled by the retailer/payment provider—never store payment-card data here;
- observability, rate limits, backups, privacy review, and adversarial testing of purchase policy.
