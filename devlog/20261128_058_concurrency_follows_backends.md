# 058 wrapper 0.3.18: OCR slot cap follows the alive backends — mode switches stop recreating the wrapper

- User request (2026-11-28, while adding chandra-b for PaperMeister's 789-PDF brachiopod run): a mode switch should not
  cut OCR off. Until 0.3.17 every `mode-*.sh` ended with a wrapper recreate, for two reasons only:
  1. `OCR_CONCURRENCY` was read once at startup (`_FairScheduler(CONCURRENCY)`), so the scripts rewrote `.env` and
     recreated the wrapper to apply 6 ↔ 12.
  2. `POST /api/mode` (dashboard toggle) sets an in-memory `_mode_switching` flag (`/ocr` 503) that only a fresh
     process cleared.
  A recreate drops in-flight pages and gives clients a few seconds of refused connections / 502; lifespan resume picks
  the job back up, but it is a visible blip on a long batch.
- Slot cap at runtime:
  - `_FairScheduler.set_total(n)` resizes under the condition lock and wakes waiters. Shrinking never cancels running
    pages; it only holds new starts until inflight falls below the new cap.
  - `_concurrency_loop` (role=ocr, started in lifespan) probes every `OCR_CONC_PROBE_INTERVAL_S` (10 s) and sets the
    cap to `alive × OCR_PER_BACKEND_CONCURRENCY` (6), at most `OCR_CONCURRENCY`, which is now only a ceiling (12).
    Raise at once; lower only after `OCR_CONC_DOWN_STREAK` (3) readings in a row, so one slow `/health` under load
    does not halve the slots. With 0 alive it keeps 6, so pages go on to their retry path instead of piling up
    behind a zero cap.
  - Startup sets the cap from a first probe before resumed jobs start.
  - `/api/stats`, `/api/services._meta`: `concurrency` is the live cap, new `concurrency_max` is the ceiling.
    `recommended_concurrency` is computed from the live cap.
- Mode flag: new `POST /api/mode/done` (`X-Mode-Token`) clears `_mode_switching`, forces a re-probe and applies the
  cap at once (the script already waited for health, so no streak). The flag also lapses after
  `MODE_SWITCH_TIMEOUT_S` (1800 s), so a switch that dies before reporting back cannot block `/ocr` for good.
- Scripts: `mode-lib.sh` `recreate_wrapper` → `finish_mode_switch` (curl `/api/mode/done` with `MODE_TOKEN` from
  `.env`; on failure the 10 s probe follows anyway). `set_ocr_concurrency` is gone; `mode-llm.sh` calls it after the
  nginx reload. nginx reloads gracefully, so in-flight requests survive.
- compose: wrapper image 0.3.18, `OCR_CONCURRENCY` default 12 (`.env` already 12).
- Test: `wrapper/tests/concurrency_follow.py` (resize, follower streak, startup cap, `/api/mode` → 503 →
  `/api/mode/done`, flag timeout) — all ok in the 0.3.18 image.
- Deploy needs one last recreate (to get 0.3.18 itself). PaperMeister was told beforehand; its client retries with
  backoff and resumes by dedup.
