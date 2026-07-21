# Supervised real-fridge pipeline test

This test exercises the phone/ESP32 frame path, three-frame recognition,
inventory reconciliation, missing-item confirmation, restock planning, and the
approval boundary. It must use a mock merchant, so no real checkout occurs.

## Test groceries

- one upright milk carton;
- one red apple;
- one yogurt cup with its front/ lid visible.

Keep the three items separated and use only the empty test shelf. The configured
vision vocabulary contains the exact labels `milk carton`, `apple`, and
`yogurt`.

## Before touching the fridge

Run:

```bash
.venv/bin/python scripts/irl_pipeline_test.py preflight
.venv/bin/python scripts/irl_pipeline_test.py guide
```

Do not continue unless preflight says `READY`. In particular,
`vision_backend=mock` is a blocker: it proves transport but cannot evaluate the
actual image. The test also blocks if the merchant is not mock.

## Physical sequence

1. Empty the test shelf. Arm the phone as the camera node and confirm that the
   UI reports `0.5× ultra-wide rear camera` when Safari exposes that lens.
2. Select **Open test fridge**, wait for `3/3 recognition samples`, then select
   **Recognize now** twice. Two empty observations clear stale/missing items
   according to the normal confirmation rule.
3. Put the milk, apple, and yogurt into the shelf one at a time. Keep hands out
   of frame and wait four seconds so the recent recognition window contains the
   completed placement.
4. Select **Recognize now**. The result card must say real recognition, report
   three analyzed frames, and show the updated quantities.
5. Remove only the apple, keep hands out, wait four seconds, and recognize
   twice. The first absence is provisional; the second confirms the missing
   apple. Milk and yogurt must remain present.
6. Select **Close test fridge**. Confirm the phone camera indicator turns off.
7. Run `.venv/bin/python scripts/irl_pipeline_test.py report` and save the
   printed result with the test notes.

## Pass criteria

| Stage | Pass condition |
| --- | --- |
| Capture | Phone or ESP32 connected; at least three source frames analyzed |
| Recognition | `multi_frame_consensus`; no frame errors; backend is not mock |
| Placement | Milk, apple, and yogurt each reported as quantity 1 |
| Removal | Apple becomes missing only after the second absence scan |
| Persistence | Refreshed inventory matches the recognition result card |
| Planning | A shortage may create a proposal, but merchant remains mock and approval is required |
| Sleep | Closing the test session stops the phone track/live indicator |

Record wrong labels, missed items, duplicate counts, confidence, lighting,
framing, lens status, and inference duration. One successful run is a pipeline
check, not an accuracy benchmark; repeat the scenario under multiple shelf and
lighting arrangements before making recognition claims.
