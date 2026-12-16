"""_ocr_page against a stub chandra: re-read, loop stop, flag, retry, error paths (devlog 075).

docker run --rm -i --network none -e DB_PATH=/tmp/o.db -e METRICS_DB_PATH=/tmp/m.db -e LLM_DB_PATH=/tmp/l.db \
  --entrypoint python3 honestjung/ocrwrapper:X.Y.Z - < wrapper/tests/ocr_reread.py
"""
import asyncio, json, os, random, sqlite3, sys
sys.path.insert(0, os.getcwd())
os.environ["VLLM_URL"] = "http://127.0.0.1:9911"
# a pre-0.3.30 pages table, to exercise the migration
c = sqlite3.connect(os.environ["DB_PATH"])
c.execute("create table pages (job_id text,page_num integer,status text,duration_ms integer,markdown text,error text,completed_at real,primary key(job_id,page_num))")
c.execute("insert into pages values ('old',0,'ok',5,'<div>x</div>',null,1.0)"); c.commit(); c.close()
import httpx, uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, StreamingResponse
import main, ocr_read
main._RETRY_DELAYS[:] = [0, 0, 0, 0]
random.seed(3)
GOOD = " ".join(f"word{random.randint(0, 99999)}" for _ in range(900))
LOOP = GOOD[:800] + "<td>0.0</td>" * 2000
seen, sent, plan = [], [0], []
app = FastAPI()

@app.post("/v1/chat/completions")
async def chat(r: Request):
    b = await r.json(); seen.append(b)
    act = plan.pop(0)
    if isinstance(act, int):
        return JSONResponse({"message": "no"}, act)
    text, fin = act
    async def gen():
        for i in range(0, len(text), 40):
            sent[0] += 40
            yield "data: " + json.dumps({"choices": [{"delta": {"content": text[i:i+40]}, "finish_reason": None}]}) + "\n\n"
            await asyncio.sleep(0)
        if fin == "error":
            yield 'data: {"error": {"message": "engine dead"}}\n\n'
        elif fin:
            yield "data: " + json.dumps({"choices": [{"delta": {}, "finish_reason": fin}]}) + "\n\n"
            yield "data: [DONE]\n\n"
    return StreamingResponse(gen(), media_type="text/event-stream")

async def go():
    main._db = await main.aiosqlite.connect(main.DB_PATH); main._db.row_factory = main.aiosqlite.Row
    await main.db_init(); await main.db_init()
    srv = uvicorn.Server(uvicorn.Config(app, port=9911, log_level="error")); t = asyncio.create_task(srv.serve())
    while not srv.started: await asyncio.sleep(.05)
    main._render_one_page = lambda b, i: "AAAA"
    main._sched.total = 4
    CASES = [
        ("plain", [(GOOD, "stop")], "ok", False, 0, 1),
        ("empty page", [("", "stop")], "ok", False, 0, 1),
        ("loop then good", [(LOOP, "length"), (GOOD, "stop")], "ok", False, .3, 2),
        ("length, loop, good", [(GOOD, "length"), (LOOP, "length"), (GOOD, "stop")], "ok", False, 1.0, 3),
        ("all cut", [(GOOD, "length"), (LOOP, "length"), (LOOP, "length")], "ok", True, 0, 3),
        ("finished but nearly empty", [(GOOD, "length"), ("few", "stop"), ("few", "stop")], "ok", True, 0, 3),
        ("503 then good", [503, (GOOD, "stop")], "ok", False, 0, 2),
        ("broken stream then good", [(GOOD[:100], "error"), (GOOD[:100], None), (GOOD, "stop")], "ok", False, 0, 3),
        ("400", [400], "failed", None, None, 1),
        ("cut then backend gone", [(GOOD, "length"), 503, 503, 503, 503, 503], "ok", True, 0, 6),
    ]
    bad = 0
    async with httpx.AsyncClient(timeout=30) as cl:
        for n, (name, p, st, tr, temp, calls) in enumerate(CASES):
            plan[:] = p; seen.clear(); sent[0] = 0
            job = {"job_id": "j", "client_id": "c", "pages": [None] * 20, "done_pages": 0, "failed_pages": 0}
            await main._ocr_page(job, n, b"", cl)
            g = job["pages"][n]; ok = (g["status"], g.get("truncated"), g.get("temperature"), len(seen)) == (st, tr, temp, calls)
            bad += not ok; print("ok  " if ok else "FAIL", name, g["status"], g.get("truncated"), g.get("temperature"), len(seen), "sent", sent[0])
            assert all("max_tokens" not in b and b["stream"] for b in seen)
    rows = [tuple(r) async for r in await main._db.execute("select job_id,page_num,truncated,temperature from pages order by 1,2")]
    print(rows[:4], rows[-1]); await main._db.close()
    print("FAILED" if bad else "ALL OK", flush=True); os._exit(bool(bad))
asyncio.run(go())
