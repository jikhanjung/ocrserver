"""Pages spread over the local chandra and a remote backend (devlog 076). Two stub servers.

docker run --rm -i --network none -e DB_PATH=/tmp/o.db -e METRICS_DB_PATH=/tmp/m.db -e LLM_DB_PATH=/tmp/l.db \
  --entrypoint python3 honestjung/ocrwrapper:X.Y.Z - < wrapper/tests/remote_backends.py
"""
import asyncio, collections, json, os, sys, time
sys.path.insert(0, os.getcwd())
os.environ.update(VLLM_URL="http://127.0.0.1:9911", OCR_REMOTE_READ_TIMEOUT_S="1", OCR_REMOTE_COOLDOWN_S="1",
                  OCR_REMOTE_BACKENDS=json.dumps([{"name": "far", "url": "http://127.0.0.1:9912/", "key": "sekret",
                                                   "model": "m8", "label": "Q8_0", "slots": 1}]))
import httpx, uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, StreamingResponse
import main, ocr_backends
main._RETRY_DELAYS[:] = [0]
main._render_one_page = lambda b, i: "AAAA"
mode = {"far": "ok"}; calls = collections.Counter(); peak = collections.Counter(); now = collections.Counter(); auth = set()

def server(name, port):
    app = FastAPI()
    @app.get("/health")
    async def h(): return {}
    @app.post("/v1/chat/completions")
    async def chat(r: Request):
        b = await r.json(); calls[name] += 1; auth.add((name, r.headers.get("authorization"), b["model"]))
        m = mode.get(name, "ok")
        if m == "401": return JSONResponse({}, 401)
        async def gen():
            now[name] += 1; peak[name] = max(peak[name], now[name])
            try:
                d = lambda t, f=None: "data: " + json.dumps({"choices": [{"delta": {"content": t}, "finish_reason": f}]}) + "\n\n"
                if name == "far": yield d("<think>"); yield d("\n\n</think>\n\n")
                yield d("<div>half")
                if m == "die": return
                if m == "hang": await asyncio.sleep(5)
                await asyncio.sleep(.1 if name == "near" else .05)
                yield d(" page</div>"); yield d("", "stop"); yield "data: [DONE]\n\n"
            finally: now[name] -= 1
        return StreamingResponse(gen(), media_type="text/event-stream")
    return uvicorn.Server(uvicorn.Config(app, port=port, log_level="error"))

bad = []
def check(c, m): print(("ok   " if c else "FAIL ") + m, flush=True); c or bad.append(m)

async def run(n, client="c"):
    calls.clear(); peak.clear()
    job = {"job_id": "j", "client_id": client, "pages": [None] * n, "done_pages": 0, "failed_pages": 0}
    async with httpx.AsyncClient(timeout=30) as cl:
        await asyncio.gather(*[main._ocr_page(job, i, b"", cl) for i in range(n)])
    return job, collections.Counter((p["status"], p.get("backend"), p.get("model")) for p in job["pages"])

async def go():
    main._db = await main.aiosqlite.connect(main.DB_PATH); main._db.row_factory = main.aiosqlite.Row
    await main.db_init()
    for s in (server("near", 9911), server("far", 9912)):
        asyncio.create_task(s.serve())
        while not s.started: await asyncio.sleep(.02)
    s = main._sched; s.total = 3; far = s.remotes[0]
    _, c = await run(6); check(c == {("ok", "local", "chandra-ocr-2"): 6}, f"remote not probed yet → all local {dict(c)}")
    far.healthy = True
    check(s.capacity() == 4, "capacity 3 local + 1 remote")
    _, c = await run(2); check(calls["far"] == 0, "local has room → remote unused")
    job, c = await run(20)
    check(c[("ok", "far", "Q8_0")] > 0 and sum(c.values()) == 20, f"overflow goes to the remote {dict(c)}")
    check(peak["near"] == 3 and peak["far"] == 1, f"slots respected {dict(peak)}")
    check({p["markdown"] for p in job["pages"]} == {"<div>half page</div>"}, "empty <think> removed, text equal")
    check(("far", "Bearer sekret", "m8") in auth and ("near", None, "chandra") in auth, "key only to the remote")
    for m in ("die", "401", "hang"):
        mode["far"] = m; far.blocked_until = 0
        job, c = await run(8)
        check(c == {("ok", "local", "chandra-ocr-2"): 8} and calls["far"] == 1, f"remote {m}: page read locally, then remote rested {dict(calls)}")
    mode["far"] = "ok"; await asyncio.sleep(1.1); check(far.up, "back after the cooldown")
    s.local.healthy = False
    _, c = await run(4); check(c == {("ok", "far", "Q8_0"): 4}, f"local down → remote only {dict(c)}")
    far.healthy = False; check(s.capacity() == 3, "both down → local retry path")
    s.local.healthy = far.healthy = True
    (a, _), (b, _) = await asyncio.gather(run(10, "a"), run(10, "b")); check(a["done_pages"] == b["done_pages"] == 10, "two clients finish")
    check(not s._inflight and s.local.inflight == far.inflight == 0, "no leaked slots")
    r = [tuple(x) async for x in await main._db.execute("select distinct backend,model from pages")]; check(len(r) >= 1 and None not in r[0], f"db {r}")
    sv = json.dumps(await main.api_services(None, None)); check("sekret" not in sv and "9912" not in sv and '"far"' in sv, "status shows the remote, not its key or address")
    check(ocr_backends.load_remotes("{oops") == [] and ocr_backends.load_remotes("") == [], "bad setting ignored")
    print("FAILED" if bad else "ALL OK", flush=True); os._exit(bool(bad))
asyncio.run(go())
