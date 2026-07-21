# M3 real-recognition accuracy gate

Date: 2026-07-21

Model: `google/gemini-2.5-flash` through OpenRouter

Vision fallback: none

Image SHA-256: `0b483cab7dc86f259d83dd2b119a6ee8c556cd464b1b5d0f8e8cd5a518469c56`

## Frame and fixed ground truth

The three final calls used the exact same phone frame: [`accuracy/sample-0020-phone.jpg`](accuracy/sample-0020-phone.jpg). The manually adjudicated ground truth was fixed before the repeated gate and is stored in [`accuracy/ground-truth.json`](accuracy/ground-truth.json).

| Canonical item | Quantity | Visible evidence |
|---|---:|---|
| milk carton | 2 | flexible dairy package in the door and capped white dairy bottle on the shelf |
| banana | 1 | dark-skinned banana; identity confirmed by the fridge owner |
| cheese | 1 | Hochland cream-cheese tub |
| berries | 1 | clear strawberry clamshell |
| bell peppers | 1 | clear bag containing yellow, red, and green peppers |
| ketchup | 1 | partially visible bottle at lower right |
| leftover container | 1 | lidded handled food container at the back |

Total ground-truth instances: **8**.

Expanded into the eight physical instances used for adjudication:

1. flexible milk package in the door;
2. capped white milk bottle on the shelf;
3. banana;
4. Hochland cream-cheese tub;
5. strawberry clamshell;
6. bag of bell peppers;
7. ketchup bottle at the lower-right edge;
8. lidded handled leftover container at the back.

## Untuned-box adjudication and de-duplication

The original provider output is [`accuracy/baseline-raw-openrouter.json`](accuracy/baseline-raw-openrouter.json), its overlay is [`accuracy/baseline-annotated.jpg`](accuracy/baseline-annotated.jpg), and the computed decision is [`accuracy/baseline-dedup-report.json`](accuracy/baseline-dedup-report.json).

- The two `milk carton` boxes have identical x-ranges and IoU **0.2012**. The overlay shows a vertically split continuation of the same door package, so the same-label continuation rule suppresses one.
- `banana` and `leftover container` have IoU **0.2510**, but the pixels show distinct physical objects. Cross-label NMS retains both. The second label is semantically wrong—the box covers the strawberry clamshell—but it is not a duplicate of the banana.
- Baseline provider-box count: **5 before → 4 after** NMS/de-duplication.

The final open-vocabulary calls returned one grouped dairy box, so their before/after box counts were unchanged; box NMS cannot safely alter a quantity inside one box.

## Three consecutive real calls

| Run | Boxes before → after | Predicted instance count | TP | FP | FN | Precision | Recall |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | 5 → 5 | 7 | 4 | 3 | 4 | **57.1%** | 50.0% |
| 2 | 4 → 4 | 6 | 4 | 2 | 4 | **66.7%** | 50.0% |
| 3 | 5 → 5 | 7 | 4 | 3 | 4 | **57.1%** | 50.0% |

The first count pair is provider boxes, not unique labels or scored items. The precision denominator is the historical expanded predicted-instance count after applying each box's `quantity`: runs 1 and 3 are 4 TP / (4 TP + 3 FP) = 4/7, and run 2 is 4/(4+2) = 4/6. One dairy box declared `quantity: 3`, so 5 provider boxes expanded to 7 predicted instances (and 4 boxes to 6). These historical NMS counts are box counts, while the score is a manually spatially adjudicated instance count.

All three runs correctly matched banana, cream cheese, and two claimed units from the dairy group. The predicted `leftover container` box covered the strawberry clamshell, not the real container at the back, so it is a false positive and the real container is a fourth false negative. Every run over-counted dairy as quantity 3 instead of 2 and missed/misidentified berries, bell peppers, ketchup, and the actual leftover container. Runs 1 and 3 additionally called the yellow pepper a `lemon`; this name is outside the 13 targets and proves the response vocabulary is open, but it remains a false positive against the fixed ground truth.

Miss classification is based on the annotated frame, not merely the final canonical-name score:

| Ground-truth miss | Cause | Evidence |
|---|---|---|
| berries | Detected above threshold but misidentified | The strawberry clamshell was localized as `leftover container` at 0.70; it was not suppressed by NMS. |
| bell peppers | Partially occluded and misidentified above threshold | The yellow pepper was visible and localized as `lemon` at 0.70 in runs 1 and 3; the bag as a whole was not recovered. |
| ketchup | Outside frame | Only a sliver of the bottle remains at the lower-right edge. It was in the main compartment, not a door shelf. |
| actual leftover container | Partially occluded and mislocalized | The lidded container at the back was not independently boxed; the similarly named prediction covered the strawberry clamshell. |

The requested purchase-date dump shows the model did not produce a stable estimate for all eight ground-truth instances:

| Ground-truth item | Run 1 | Run 2 | Run 3 |
|---|---|---|---|
| milk carton, door package | null | 2026-07-19 | null |
| milk carton, shelf bottle | null | 2026-07-19 | null |
| banana | 2026-07-18 | 2026-07-17 | 2026-07-18 |
| cheese | null | 2026-07-19 | null |
| berries | null (wrong `leftover container` identity) | 2026-07-19 (wrong identity) | null (wrong identity) |
| bell peppers | null | null | null |
| ketchup | no detection | no detection | no detection |
| actual leftover container | no independently matched detection | no independently matched detection | no independently matched detection |

The shared dates for both milk cartons come from a single grouped `quantity: 3` detection rather than separate per-carton inference. These values are visual guesses and are not reliable freshness evidence.

After spatial reconciliation, the gate's stated ≥70% precision target did **not** pass: precision was 57.1%, 66.7%, and 57.1%; recall was 50.0% in all three runs. The earlier label-multiset score incorrectly credited the strawberry-clamshell box as the real leftover container.

## Variance

- Provider boxes after NMS: `[5, 4, 5]`; mean **4.667**, population standard deviation **0.471**.
- Normalized label-set pairwise Jaccard: `[0.8, 1.0, 0.8]`; mean **0.867**.
- Precision range: **57.1–66.7%**. Recall range: **50.0–50.0%**.
- Runs 1 and 3 returned identical normalized names, quantities, confidences, and boxes. Run 2 omitted `lemon` and shifted the remaining boxes and entry-date estimates.
- Historical model-estimated entry dates varied by a day on the identical image, demonstrating confabulation rather than evidence.

Machine-readable metrics are in [`accuracy/gate-summary.json`](accuracy/gate-summary.json). Parsed, normalized, and FoodKeeper-enriched results are in [`accuracy/run-01-parsed.json`](accuracy/run-01-parsed.json), [`run-02-parsed.json`](accuracy/run-02-parsed.json), and [`run-03-parsed.json`](accuracy/run-03-parsed.json). Annotated outputs are [`run-01-annotated.jpg`](accuracy/run-01-annotated.jpg), [`run-02-annotated.jpg`](accuracy/run-02-annotated.jpg), and [`run-03-annotated.jpg`](accuracy/run-03-annotated.jpg).

## Raw model JSON

The files below are the structured documents authored by the provider before synonym normalization, shelf-life calculation, or NMS. The provider correctly leaves shelf-life duration `null` and risk `unknown`; the server fills them from `data/shelf_life.json`.

### Run 1

Source: [`accuracy/run-01-raw.json`](accuracy/run-01-raw.json)

```json
{"detections":[{"bbox":{"x1":0.59,"x2":0.99,"y1":0.0,"y2":0.4},"confidence":0.8,"estimated_days_remaining":null,"estimated_purchase_date":null,"name":"milk carton","quantity":3,"spoilage_risk":"unknown","unit":"carton"},{"bbox":{"x1":0.0,"x2":0.4,"y1":0.6,"y2":0.8},"confidence":0.9,"estimated_days_remaining":null,"estimated_purchase_date":"2026-07-18","name":"banana","quantity":1,"spoilage_risk":"unknown","unit":"unit"},{"bbox":{"x1":0.39,"x2":0.79,"y1":0.69,"y2":0.9},"confidence":0.9,"estimated_days_remaining":null,"estimated_purchase_date":null,"name":"cream cheese","quantity":1,"spoilage_risk":"unknown","unit":"package"},{"bbox":{"x1":0.6,"x2":0.7,"y1":0.6,"y2":0.7},"confidence":0.7,"estimated_days_remaining":null,"estimated_purchase_date":null,"name":"lemon","quantity":1,"spoilage_risk":"unknown","unit":"unit"},{"bbox":{"x1":0.0,"x2":0.3,"y1":0.8,"y2":1.0},"confidence":0.7,"estimated_days_remaining":null,"estimated_purchase_date":null,"name":"leftover container","quantity":1,"spoilage_risk":"unknown","unit":"container"}]}
```

### Run 2

Source: [`accuracy/run-02-raw.json`](accuracy/run-02-raw.json)

```json
{"detections":[{"bbox":{"x1":0.608,"x2":0.999,"y1":0.001,"y2":0.401},"confidence":0.8,"estimated_days_remaining":null,"estimated_purchase_date":"2026-07-19","name":"milk carton","quantity":3,"spoilage_risk":"unknown","unit":"carton"},{"bbox":{"x1":0.001,"x2":0.499,"y1":0.608,"y2":0.901},"confidence":0.9,"estimated_days_remaining":null,"estimated_purchase_date":"2026-07-17","name":"banana","quantity":1,"spoilage_risk":"unknown","unit":"unit"},{"bbox":{"x1":0.399,"x2":0.801,"y1":0.699,"y2":0.999},"confidence":0.9,"estimated_days_remaining":null,"estimated_purchase_date":"2026-07-19","name":"cream cheese","quantity":1,"spoilage_risk":"unknown","unit":"container"},{"bbox":{"x1":0.001,"x2":0.399,"y1":0.849,"y2":0.999},"confidence":0.7,"estimated_days_remaining":null,"estimated_purchase_date":"2026-07-19","name":"leftover container","quantity":1,"spoilage_risk":"unknown","unit":"container"}]}
```

### Run 3

Source: [`accuracy/run-03-raw.json`](accuracy/run-03-raw.json)

```json
{"detections":[{"bbox":{"x1":0.59,"x2":0.99,"y1":0.0,"y2":0.4},"confidence":0.8,"estimated_days_remaining":null,"estimated_purchase_date":null,"name":"milk carton","quantity":3,"spoilage_risk":"unknown","unit":"carton"},{"bbox":{"x1":0.0,"x2":0.4,"y1":0.6,"y2":0.8},"confidence":0.9,"estimated_days_remaining":null,"estimated_purchase_date":"2026-07-18","name":"banana","quantity":1,"spoilage_risk":"unknown","unit":"unit"},{"bbox":{"x1":0.39,"x2":0.79,"y1":0.69,"y2":0.9},"confidence":0.9,"estimated_days_remaining":null,"estimated_purchase_date":null,"name":"cream cheese","quantity":1,"spoilage_risk":"unknown","unit":"package"},{"bbox":{"x1":0.6,"x2":0.7,"y1":0.6,"y2":0.7},"confidence":0.7,"estimated_days_remaining":null,"estimated_purchase_date":null,"name":"lemon","quantity":1,"spoilage_risk":"unknown","unit":"unit"},{"bbox":{"x1":0.0,"x2":0.3,"y1":0.8,"y2":1.0},"confidence":0.7,"estimated_days_remaining":null,"estimated_purchase_date":null,"name":"leftover container","quantity":1,"spoilage_risk":"unknown","unit":"container"}]}
```

## Superseded freshness output

These raw files preserve the old provider contract for auditability; they are not the current freshness architecture. The current model contract never asks for `estimated_purchase_date`. The hub persists `first_seen_at`, requests pixel-supported `visible_condition`, and combines elapsed first-seen time with FoodKeeper guidance. Inventory predating first-seen tracking remains freshness unknown. A printed date is used only when its exact text is genuinely legible.

The shelf-life table is [`../data/shelf_life.json`](../data/shelf_life.json). Every entry contains its FoodKeeper record, field, raw guidance, and source URL. The dataset source is the [USDA FSIS FoodKeeper catalog](https://catalog-beta.data.gov/dataset/fsis-foodkeeper-data) and the canonical [USDA FoodKeeper JSON](https://www.fsis.usda.gov/shared/data/EN/foodkeeper.json).

## Preserved intermediate evidence

The first two prompt iterations are retained under [`accuracy/prompt-v1/`](accuracy/prompt-v1/) and [`accuracy/prompt-v2/`](accuracy/prompt-v2/). Their ground truth is identical. They are not used for the final three-run score.
