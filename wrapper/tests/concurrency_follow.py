"""OCR slot cap follows the alive chandra backends (wrapper 0.3.18, devlog 058).

    docker run --rm -v $PWD/wrapper:/app -w /app honestjung/ocrwrapper:0.3.18 \
        python -m tests.concurrency_follow
"""
import asyncio
import os
import sys
import tempfile

tmp = tempfile.mkdtemp(prefix="concfollow-")
os.environ["DB_PATH"] = os.path.join(tmp, "ocrserver.db")
os.environ["PDF_DIR"] = os.path.join(tmp, "pdfs")
os.environ["LLM_DB_PATH"] = os.path.join(tmp, "llm.db")
os.environ["METRICS_DB_PATH"] = os.path.join(tmp, "metrics.db")
os.environ["MODE_TOKEN"] = "tok"
os.environ["MODE_REQUEST_PATH"] = os.path.join(tmp, "mode_request")
os.environ["OCR_CONCURRENCY"] = "12"
os.environ["OCR_CONC_PROBE_INTERVAL_S"] = "3600"  # the loop must not interfere
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import main  # noqa: E402

ALIVE = {"n": 1}


async def fake_probe():
    main._probe_cache.update(at=main.time.time(), ocr_alive=ALIVE["n"], ocr={},
                             llm={"status": "down"}, chandra={"status": "ok"})
    return main._probe_cache

main._refresh_probe_cache = fake_probe
fails = []


def check(cond, msg):
    print(("ok   " if cond else "FAIL ") + msg)
    if not cond:
        fails.append(msg)


async def scheduler_tests():
    s = main._FairScheduler(2)
    started = []

    async def page(i, hold):
        async with s.slot("c"):
            started.append(i)
            await hold.wait()

    hold = asyncio.Event()
    tasks = [asyncio.create_task(page(i, hold)) for i in range(5)]
    await asyncio.sleep(0.05)
    check(len(started) == 2, f"cap 2 → 2 running (got {len(started)})")
    await s.set_total(4)
    await asyncio.sleep(0.05)
    check(len(started) == 4, f"raise to 4 wakes waiters → 4 running (got {len(started)})")
    await s.set_total(1)
    await asyncio.sleep(0.05)
    check(len(started) == 4, "shrink to 1 does not cancel running pages")
    hold.set()
    await asyncio.gather(*tasks)
    check(len(started) == 5, "all pages finish after shrink")

    # follower: up at once, down only after CONC_DOWN_STREAK readings
    main._sched.total = 6
    main._conc_low_streak = 0
    await main._apply_concurrency(2)
    check(main._sched.total == 12, f"2 alive → 12 at once (got {main._sched.total})")
    await main._apply_concurrency(3)
    check(main._sched.total == 12, "3 alive capped at OCR_CONCURRENCY 12")
    for i in range(main.CONC_DOWN_STREAK - 1):
        await main._apply_concurrency(1)
    check(main._sched.total == 12, "one alive for fewer than streak probes → unchanged")
    await main._apply_concurrency(2)
    await main._apply_concurrency(1)
    check(main._sched.total == 12, "streak resets when a reading recovers")
    for i in range(main.CONC_DOWN_STREAK):
        await main._apply_concurrency(1)
    check(main._sched.total == 6, f"1 alive for streak probes → 6 (got {main._sched.total})")
    check(main._target_concurrency(0) == 6, "0 alive keeps one backend's worth (6)")


asyncio.run(scheduler_tests())

from fastapi.testclient import TestClient  # noqa: E402

ALIVE["n"] = 1
with TestClient(main.app) as c:
    check(main._sched.total == 6, f"startup with 1 alive → cap 6 (got {main._sched.total})")
    r = c.post("/api/mode", json={"mode": "ocr"}, headers={"X-Mode-Token": "tok"})
    check(r.status_code == 200 and c.get("/api/mode").json()["switching"], "POST /api/mode sets switching")
    r = c.post("/ocr", files={"file": ("a.pdf", b"%PDF-1.4", "application/pdf")})
    check(r.status_code == 503, f"/ocr 503 while switching (got {r.status_code})")
    check(c.post("/api/mode/done", headers={"X-Mode-Token": "bad"}).status_code == 403, "done: bad token 403")
    ALIVE["n"] = 2
    r = c.post("/api/mode/done", headers={"X-Mode-Token": "tok"})
    j = r.json()
    check(r.status_code == 200 and j["was_switching"] and j["concurrency"] == 12,
          f"done clears flag and applies 2 alive → 12 at once ({j})")
    check(not c.get("/api/mode").json()["switching"], "switching false after done")
    st = c.get("/api/stats").json()
    check(st["concurrency"] == 12 and st["concurrency_max"] == 12, f"/api/stats shows live cap ({st['concurrency']})")
    # stale flag times out
    main._mode_switching, main._mode_switching_at = True, main.time.time() - main.MODE_SWITCH_TIMEOUT_S - 1
    check(not c.get("/api/mode").json()["switching"], "switch flag times out")

print("FAILED" if fails else "ALL OK", len(fails))
sys.exit(1 if fails else 0)
