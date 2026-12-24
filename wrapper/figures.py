"""Task API — figure-split jobs (P02, wrapper 0.3.0) and OCR review (P03, 0.3.24).

Routes live under /tasks/… since 0.3.24; the /figures/… names stay as aliases.
Kinds detect / link / panels are executed by a host-side worker that runs the
Codex CLI (gpt-6-astra); kind review (review.py) runs in phases — screen (Qwen4
on /llm), final and reread (claude -p) — on the same workers. The wrapper is the only DB writer:
it accepts jobs, hands items to the worker over /internal/figures/*, stores
results, and serves them back to clients. The wrapper never renders pages or
calls the model for these jobs.

Design references: devlog/20260916_P02_figure_split_service_design.md and
PaperMeister P16 §6 / docs/figure_pipeline_client_plan.md. Key contracts:
  * prompt (instructions + JSON schema) travels *in the request* (D5); the
    server is domain-agnostic and stores whatever validated JSON comes back.
  * page numbers are 0-based everywhere.
  * text for the per-paper workspace is uploaded by the client, keyed by
    file_hash|ocr_digest — the wrapper's own OCR rows may be missing or stale
    for that hash (RunPod-era papers, 2026-09-08 fragment jobs).
  * one call per FIGURES_MIN_INTERVAL seconds (D8) is enforced by the worker;
    the value is only advertised here.
"""
import asyncio
import hashlib
import json
import re
import os
import time
import uuid

import aiosqlite
from fastapi import APIRouter, File, Form, Header, HTTPException, Query, Request, UploadFile
from fastapi.responses import HTMLResponse, Response

router = APIRouter()


def _route(methods: list, path: str, **kw):
    """Register a /figures… route under its /tasks… name as well (P03, 0.3.24):
    /figures/x → /tasks/x, /api/figures → /api/tasks, /internal/figures/x →
    /internal/tasks/x. The old names stay for PaperMeister's current callers."""
    twin = path.replace("figures", "tasks", 1)

    def deco(fn):
        for pth in (path, twin):
            router.add_api_route(pth, fn, methods=methods, **kw)
        return fn
    return deco

KINDS = ("detect", "link", "panels", "review")
ITEM_TERMINAL = ("done", "failed", "budget_exhausted", "cancelled")

WORKER_TOKEN = os.getenv("FIGURES_WORKER_TOKEN", "")
MIN_INTERVAL = int(os.getenv("FIGURES_MIN_INTERVAL", "300"))
MAX_ATTEMPTS = int(os.getenv("FIGURES_MAX_ATTEMPTS", "3"))
# A claimed item whose worker stopped heart-beating for this long goes back to
# the queue (worker crashed mid-session). Sessions can legitimately run 10-20
# min, so this must be longer than the worker's session cap.
HEARTBEAT_TIMEOUT = int(os.getenv("FIGURES_HEARTBEAT_TIMEOUT", "1800"))
RESULT_TTL_DAYS = int(os.getenv("FIGURES_RESULT_TTL_DAYS", "30"))
WORKSPACE_TTL_DAYS = int(os.getenv("FIGURES_WORKSPACE_TTL_DAYS", "7"))
MAX_ITEMS_PER_JOB = int(os.getenv("FIGURES_MAX_ITEMS_PER_JOB", "500"))
# How many workers may hold an item at once (0.3.11). The systemd units can all
# stay enabled; the extra ones get no item from claim and just poll. The value
# set through POST /figures/worker/limit is stored in figure_worker and wins;
# this env is the default while none is stored. 0 = no limit.
MAX_WORKERS = int(os.getenv("FIGURES_MAX_WORKERS", "0"))
# Review backfill pace (P03): one claude -p call (final/reread item of a
# priority=backfill job) per this many seconds over ALL workers; high/normal and
# the Qwen screen are not paced. Changed at runtime via /tasks/worker/limit.
REVIEW_BACKFILL_INTERVAL = int(os.getenv("REVIEW_BACKFILL_INTERVAL", "60"))
# Pause between Qwen requests (taxa + screen) of a priority=backfill review
# screen (0.3.26): keeps the backfill from holding an /llm slot all the time.
REVIEW_BACKFILL_SCREEN_PAUSE = float(os.getenv("REVIEW_BACKFILL_SCREEN_PAUSE", "1.0"))
PRIORITY_RANK = "CASE COALESCE({p}priority, 'normal') WHEN 'high' THEN 0 WHEN 'normal' THEN 1 ELSE 2 END"

_db_getter = None
_pdf_dir = "/data/pdfs"


def configure(db_getter, pdf_dir: str) -> None:
    global _db_getter, _pdf_dir
    _db_getter = db_getter
    _pdf_dir = pdf_dir


def _db() -> aiosqlite.Connection:
    return _db_getter()


def _pdf_path(file_hash: str) -> str:
    return os.path.join(_pdf_dir, f"{file_hash}.pdf")


def _canon(obj) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _sha(s: str) -> str:
    return hashlib.sha256(s.encode()).hexdigest()


def _is_hash(s) -> bool:
    return isinstance(s, str) and len(s) == 64 and all(c in "0123456789abcdef" for c in s)


# ── schema ────────────────────────────────────────────────────────────────────

async def db_init(db: aiosqlite.Connection) -> None:
    await db.executescript("""
        CREATE TABLE IF NOT EXISTS figure_workspaces (
            file_hash    TEXT NOT NULL,
            ocr_digest   TEXT NOT NULL,
            client_id    TEXT,
            page_count   INTEGER,
            pages_json   TEXT,
            created_at   REAL,
            PRIMARY KEY (file_hash, ocr_digest)
        );
        CREATE TABLE IF NOT EXISTS figure_jobs (
            job_id         TEXT PRIMARY KEY,
            kind           TEXT NOT NULL,
            client_id      TEXT,
            file_hash      TEXT,
            ocr_digest     TEXT,
            prompt_version TEXT,
            prompt_json    TEXT,
            options_json   TEXT,
            status         TEXT DEFAULT 'queued',
            submitted_at   REAL,
            completed_at   REAL,
            total          INTEGER DEFAULT 0,
            done           INTEGER DEFAULT 0,
            failed         INTEGER DEFAULT 0,
            cached         INTEGER DEFAULT 0,
            error          TEXT
        );
        CREATE TABLE IF NOT EXISTS figure_items (
            item_id      TEXT PRIMARY KEY,
            job_id       TEXT NOT NULL,
            key          TEXT NOT NULL,
            kind         TEXT NOT NULL,
            client_id    TEXT,
            file_hash    TEXT,
            ocr_digest   TEXT,
            dedup_key    TEXT,
            status       TEXT DEFAULT 'queued',
            attempts     INTEGER DEFAULT 0,
            request_json TEXT,
            result_json  TEXT,
            error        TEXT,
            claimed_by   TEXT,
            claimed_at   REAL,
            heartbeat_at REAL,
            completed_at REAL,
            elapsed_s    REAL,
            usage_json   TEXT,
            model        TEXT,
            FOREIGN KEY (job_id) REFERENCES figure_jobs(job_id)
        );
        CREATE TABLE IF NOT EXISTS figure_calls (
            id             INTEGER PRIMARY KEY AUTOINCREMENT,
            at             REAL,
            kind           TEXT,
            client_id      TEXT,
            item_id        TEXT,
            model          TEXT,
            prompt_version TEXT,
            status         TEXT,
            elapsed_s      REAL,
            usage_json     TEXT,
            error          TEXT
        );
        CREATE TABLE IF NOT EXISTS figure_worker (
            id            INTEGER PRIMARY KEY CHECK (id = 1),
            worker_id     TEXT,
            version       TEXT,
            state         TEXT,
            paused_reason TEXT,
            paused_at     REAL,
            next_call_at  REAL,
            last_seen     REAL
        );
        -- one row per worker process (0.3.7: several workers may run at once).
        -- figure_worker (id=1) keeps the global pause and the latest contact.
        CREATE TABLE IF NOT EXISTS figure_worker_procs (
            worker_id     TEXT PRIMARY KEY,
            version       TEXT,
            state         TEXT,
            next_call_at  REAL,
            last_seen     REAL
        );
        CREATE INDEX IF NOT EXISTS idx_fitems_job ON figure_items(job_id);
        CREATE INDEX IF NOT EXISTS idx_fitems_status ON figure_items(status);
        CREATE INDEX IF NOT EXISTS idx_fitems_dedup ON figure_items(dedup_key, client_id, status);
        CREATE INDEX IF NOT EXISTS idx_fjobs_client ON figure_jobs(client_id, submitted_at);
        CREATE INDEX IF NOT EXISTS idx_fcalls_at ON figure_calls(at);
    """)
    async with db.execute("PRAGMA table_info(figure_worker)") as c:
        cols = {r[1] for r in await c.fetchall()}
    if "max_workers" not in cols:  # 0.3.11
        await db.execute("ALTER TABLE figure_worker ADD COLUMN max_workers INTEGER")
    if "min_interval_s" not in cols:  # 0.3.12
        await db.execute("ALTER TABLE figure_worker ADD COLUMN min_interval_s INTEGER")
    # 0.3.24 (review): backfill pace, and a pause of the Claude engine alone so a
    # Claude usage limit doesn't stop the codex figure work.
    for col, typ in (("backfill_interval_s", "INTEGER"), ("claude_paused_reason", "TEXT"),
                     ("claude_paused_at", "REAL"), ("backfill_screen_pause_s", "REAL")):
        if col not in cols:
            await db.execute(f"ALTER TABLE figure_worker ADD COLUMN {col} {typ}")
    async with db.execute("PRAGMA table_info(figure_items)") as c:
        icols = {r[1] for r in await c.fetchall()}
    for col in ("phase", "priority"):  # 0.3.24 (review items)
        if col not in icols:
            await db.execute(f"ALTER TABLE figure_items ADD COLUMN {col} TEXT")
    await db.execute("CREATE INDEX IF NOT EXISTS idx_fitems_review "
                     "ON figure_items(kind, phase, status, priority, claimed_at)")
    await db.execute(
        "INSERT OR IGNORE INTO figure_worker (id, state) VALUES (1, 'unknown')")
    await db.commit()


async def cleanup(db: aiosqlite.Connection) -> dict:
    """Drop old finished jobs and unreferenced workspaces. Results are a cache;
    the client DB is the source of truth (P16 §6.5)."""
    now = time.time()
    cutoff_jobs = now - RESULT_TTL_DAYS * 86400
    async with db.execute(
        "SELECT job_id FROM figure_jobs WHERE completed_at IS NOT NULL AND completed_at < ?",
        (cutoff_jobs,),
    ) as c:
        old = [r[0] for r in await c.fetchall()]
    for jid in old:
        await db.execute("DELETE FROM figure_items WHERE job_id=?", (jid,))
        await db.execute("DELETE FROM figure_jobs WHERE job_id=?", (jid,))
    cutoff_ws = now - WORKSPACE_TTL_DAYS * 86400
    cur = await db.execute(
        "DELETE FROM figure_workspaces WHERE created_at < ? AND NOT EXISTS ("
        "  SELECT 1 FROM figure_items i WHERE i.file_hash=figure_workspaces.file_hash "
        "  AND i.ocr_digest=figure_workspaces.ocr_digest AND i.status IN ('queued','processing'))",
        (cutoff_ws,),
    )
    await db.commit()
    return {"jobs": len(old), "workspaces": cur.rowcount}


# ── helpers ───────────────────────────────────────────────────────────────────

async def _worker_row() -> dict:
    async with _db().execute("SELECT * FROM figure_worker WHERE id=1") as c:
        row = await c.fetchone()
    return dict(row) if row else {"state": "unknown"}


def _alive(last: float | None, interval: int = MIN_INTERVAL) -> bool:
    return bool(last and time.time() - last < max(180, interval + 60))


def _min_interval(row: dict) -> int:
    """Pause between calls per worker. A value stored through POST
    /figures/worker/limit (0.3.12) wins over FIGURES_MIN_INTERVAL, so pacing
    changes need no wrapper restart. Workers pick it up from their next claim."""
    v = row.get("min_interval_s")
    return MIN_INTERVAL if v is None else int(v)


def _max_workers(row: dict) -> int:
    v = row.get("max_workers")
    return MAX_WORKERS if v is None else int(v)


def _backfill_interval(row: dict) -> int:
    v = row.get("backfill_interval_s")
    return REVIEW_BACKFILL_INTERVAL if v is None else int(v)


def _backfill_screen_pause(row: dict) -> float:
    v = row.get("backfill_screen_pause_s")
    return REVIEW_BACKFILL_SCREEN_PAUSE if v is None else float(v)


def _worker_public(row: dict, procs: list | None = None) -> dict:
    """Aggregate over worker processes. The pause lives on the global row and
    wins; otherwise running > sleeping > idle over the processes still alive."""
    procs = procs or []
    interval = _min_interval(row)
    live = [p for p in procs if _alive(p.get("last_seen"), interval)]
    last = max([row.get("last_seen") or 0] + [p.get("last_seen") or 0 for p in procs]) or None
    if row.get("state") == "paused":
        state = "paused"
    elif live:
        states = {p.get("state") for p in live}
        state = next((s for s in ("running", "sleeping", "idle") if s in states), "idle")
    else:
        state = row.get("state") or "unknown"
    sleeping = [p["next_call_at"] for p in live if p.get("state") == "sleeping" and p.get("next_call_at")]
    return {
        "state": state,
        "worker_id": ", ".join(p["worker_id"] for p in live) or row.get("worker_id"),
        "version": max((p.get("version") or "" for p in live), default="") or row.get("version"),
        "paused_reason": row.get("paused_reason"),
        "paused_at": row.get("paused_at"),
        "next_call_at": min(sleeping) if sleeping else (row.get("next_call_at") if not live else None),
        "last_seen": last,
        "alive": _alive(last, interval),
        "alive_count": len(live),
        "running_count": sum(1 for p in live if p.get("state") == "running"),
        "workers": [{"worker_id": p["worker_id"], "version": p.get("version"), "state": p.get("state"),
                     "next_call_at": p.get("next_call_at"), "last_seen": p.get("last_seen"),
                     "alive": _alive(p.get("last_seen"), interval)} for p in procs],
        "min_interval_s": interval,
        "max_workers": _max_workers(row),
        "backfill_interval_s": _backfill_interval(row),
        "backfill_screen_pause_s": _backfill_screen_pause(row),
        "claude_paused_reason": row.get("claude_paused_reason"),
        "claude_paused_at": row.get("claude_paused_at"),
    }


async def _worker_view() -> dict:
    async with _db().execute(
        "SELECT * FROM figure_worker_procs WHERE last_seen > ? ORDER BY worker_id",
        (time.time() - 86400,)) as c:
        procs = [dict(r) for r in await c.fetchall()]
    return _worker_public(await _worker_row(), procs)


async def _touch_proc(worker_id: str | None, state: str | None = None, **extra) -> None:
    if not worker_id:
        return
    now = time.time()
    await _db().execute(
        "INSERT INTO figure_worker_procs (worker_id, version, state, next_call_at, last_seen) "
        "VALUES (?,?,?,?,?) ON CONFLICT(worker_id) DO UPDATE SET "
        "version=COALESCE(excluded.version, version), state=COALESCE(excluded.state, state), "
        "next_call_at=CASE WHEN excluded.state IS NULL THEN next_call_at ELSE excluded.next_call_at END, "
        "last_seen=excluded.last_seen",
        (worker_id, extra.get("version"), state, extra.get("next_call_at"), now))


async def _workspace_exists(file_hash: str, ocr_digest: str) -> bool:
    async with _db().execute(
        "SELECT 1 FROM figure_workspaces WHERE file_hash=? AND ocr_digest=?",
        (file_hash, ocr_digest),
    ) as c:
        return await c.fetchone() is not None


def _bbox_ok(b) -> bool:
    return (isinstance(b, list) and len(b) == 4
            and all(isinstance(v, int) and 0 <= v <= 1000 for v in b)
            and b[0] < b[2] and b[1] < b[3])


def _validate_item(kind: str, item) -> str | None:
    """Structural checks only — the domain lives in the client's prompt."""
    if not isinstance(item, dict):
        return "item must be an object"
    if not isinstance(item.get("key"), str) or not item["key"]:
        return "item.key must be a non-empty string"
    if kind == "detect":
        # One item per PAGE (PaperMeister devlog 099 §4): several hint boxes
        # (the rule's figures on that page), or none for a page-level doubt.
        if not isinstance(item.get("page"), int) or item["page"] < 0:
            return "detect item needs page (0-based int)"
        hbs = item.get("hint_boxes")
        if hbs is None and item.get("hint_bbox_page_1000") is not None:
            hbs = [item["hint_bbox_page_1000"]]  # legacy single-box form
        if hbs is not None:
            if not isinstance(hbs, list) or not all(_bbox_ok(b) for b in hbs):
                return "hint_boxes must be a list of [x0,y0,x1,y1] ints 0..1000"
            if len(hbs) > 200:
                return "at most 200 hint boxes per item"
        fks = item.get("figure_keys")
        if fks is not None and (not isinstance(fks, list) or not all(isinstance(k, str) for k in fks)):
            return "figure_keys must be a list of strings"
    elif kind == "link":
        figs = item.get("figures")
        if not isinstance(figs, list) or not figs:
            return "link item needs a non-empty figures list"
        for f in figs:
            if not isinstance(f, dict) or not isinstance(f.get("figure_id"), str):
                return "each figure needs figure_id"
            if not isinstance(f.get("page"), int) or f["page"] < 0:
                return f"figure {f.get('figure_id')}: page must be a 0-based int"
            if not _bbox_ok(f.get("bbox_page_1000")):
                return f"figure {f.get('figure_id')}: bbox_page_1000 invalid"
    elif kind == "panels":
        if not isinstance(item.get("page"), int) or item["page"] < 0:
            return "panels item needs page (0-based int)"
        if not _bbox_ok(item.get("bbox_page_1000")):
            return "panels item needs bbox_page_1000 [x0,y0,x1,y1] ints 0..1000"
        if not isinstance(item.get("caption", ""), str):
            return "caption must be a string"
        if not isinstance(item.get("entries", []), list):
            return "entries must be a list"
    return None


def _validate_prompt(p) -> str | None:
    if not isinstance(p, dict):
        return "prompt must be an object {version, instructions, schema}"
    if not isinstance(p.get("version"), str) or not p["version"]:
        return "prompt.version must be a non-empty string"
    if not isinstance(p.get("instructions"), str) or not p["instructions"].strip():
        return "prompt.instructions must be a non-empty string"
    if not isinstance(p.get("schema"), dict):
        return "prompt.schema must be a JSON schema object"
    return None


async def _job_counts(job_id: str) -> dict:
    async with _db().execute(
        "SELECT status, COUNT(*) FROM figure_items WHERE job_id=? GROUP BY status", (job_id,)
    ) as c:
        rows = await c.fetchall()
    counts = {r[0]: r[1] for r in rows}
    return counts


async def _refresh_job_status(job_id: str) -> None:
    counts = await _job_counts(job_id)
    total = sum(counts.values())
    done = counts.get("done", 0)
    cancelled = counts.get("cancelled", 0)
    failed = counts.get("failed", 0) + counts.get("budget_exhausted", 0) + cancelled
    pending = counts.get("queued", 0) + counts.get("processing", 0)
    if pending:
        status = "processing" if (done or failed or counts.get("processing")) else "queued"
        completed_at = None
    elif cancelled == total:
        status, completed_at = "cancelled", time.time()
    elif failed and not done:
        status, completed_at = "failed", time.time()
    elif failed:
        status, completed_at = "done_with_errors", time.time()
    else:
        status, completed_at = "done", time.time()
    await _db().execute(
        "UPDATE figure_jobs SET status=?, done=?, failed=?, total=?, "
        "completed_at=COALESCE(completed_at, ?) WHERE job_id=?",
        (status, done, failed, total, completed_at, job_id),
    )
    if pending:
        await _db().execute("UPDATE figure_jobs SET completed_at=NULL WHERE job_id=?", (job_id,))


def _item_public(row: dict, with_result: bool = True) -> dict:
    out = {
        "key": row["key"],
        "status": row["status"],
        "attempts": row["attempts"],
        "error": row.get("error"),
        "elapsed_s": row.get("elapsed_s"),
        "model": row.get("model"),
        "completed_at": row.get("completed_at"),
    }
    if with_result:
        out["result"] = json.loads(row["result_json"]) if row.get("result_json") else None
        out["usage"] = json.loads(row["usage_json"]) if row.get("usage_json") else None
    return out


async def _job_public(job_id: str, with_items: bool = True) -> dict | None:
    async with _db().execute("SELECT * FROM figure_jobs WHERE job_id=?", (job_id,)) as c:
        row = await c.fetchone()
    if not row:
        return None
    job = dict(row)
    out = {k: job[k] for k in ("job_id", "kind", "client_id", "file_hash", "ocr_digest",
                               "prompt_version", "status", "submitted_at", "completed_at",
                               "total", "done", "failed", "cached", "error")}
    out["options"] = json.loads(job["options_json"]) if job.get("options_json") else {}
    if with_items:
        async with _db().execute(
            "SELECT * FROM figure_items WHERE job_id=? ORDER BY rowid", (job_id,)
        ) as c:
            items = [dict(r) for r in await c.fetchall()]
        out["items"] = [_item_public(i) for i in items]
    out["worker"] = await _worker_view()
    return out


# ── PDF store ─────────────────────────────────────────────────────────────────

@router.api_route("/pdfs/{file_hash}", methods=["GET", "HEAD"])
async def pdf_head(file_hash: str, request: Request):
    if not _is_hash(file_hash):
        raise HTTPException(status_code=400, detail="file_hash must be a sha256 hex")
    path = _pdf_path(file_hash)
    if not os.path.exists(path):
        raise HTTPException(status_code=404, detail="pdf not stored")
    if request.method == "HEAD":
        return Response(status_code=200, headers={"Content-Length": str(os.path.getsize(path))})
    return {"file_hash": file_hash, "size": os.path.getsize(path),
            "stored_at": os.path.getmtime(path)}


@router.post("/pdfs", status_code=201)
async def pdf_upload(
    file: UploadFile = File(...),
    client_id: str | None = Form(None),
    x_client_id: str | None = Header(None),
):
    """Store a PDF under its sha256 without running OCR. For papers whose OCR
    came from elsewhere (RunPod era) so figure jobs can render from it."""
    data = await file.read()
    if not data.startswith(b"%PDF"):
        raise HTTPException(status_code=400, detail="not a PDF")
    file_hash, existed = await store_pdf(data)
    return {"file_hash": file_hash, "existed": existed, "size": len(data),
            "client_id": client_id or x_client_id}


async def store_pdf(data: bytes) -> tuple:
    """Keep a PDF under its sha256 (write-once). Returns (file_hash, existed)."""
    file_hash = await asyncio.to_thread(lambda: hashlib.sha256(data).hexdigest())
    path = _pdf_path(file_hash)
    existed = os.path.exists(path)
    if not existed:
        def _write():
            tmp = path + ".part"
            with open(tmp, "wb") as f:
                f.write(data)
            os.replace(tmp, path)
        await asyncio.to_thread(_write)
    return file_hash, existed


# ── workspace (client-uploaded page text) ─────────────────────────────────────

@_route(["POST"], "/figures/workspace", status_code=201)
async def workspace_upload(payload: dict, x_client_id: str | None = Header(None)):
    file_hash = payload.get("file_hash")
    ocr_digest = payload.get("ocr_digest")
    pages = payload.get("pages")
    client_id = payload.get("client_id") or x_client_id
    if not _is_hash(file_hash):
        raise HTTPException(status_code=400, detail="file_hash must be a sha256 hex")
    if not isinstance(ocr_digest, str) or not (8 <= len(ocr_digest) <= 64):
        raise HTTPException(status_code=400, detail="ocr_digest must be an 8..64 char string")
    if not isinstance(pages, list) or not pages:
        raise HTTPException(status_code=400, detail="pages must be a non-empty list of {page, markdown}")
    seen = set()
    for p in pages:
        if (not isinstance(p, dict) or not isinstance(p.get("page"), int) or p["page"] < 0
                or not isinstance(p.get("markdown"), str)):
            raise HTTPException(status_code=400, detail="each page needs page (0-based int) and markdown (str)")
        if p["page"] in seen:
            raise HTTPException(status_code=400, detail=f"duplicate page {p['page']}")
        seen.add(p["page"])
    if not os.path.exists(_pdf_path(file_hash)):
        raise HTTPException(status_code=404, detail="pdf_missing: upload it via POST /pdfs first")
    existed = await _workspace_exists(file_hash, ocr_digest)
    slim = [{"page": p["page"], "markdown": p["markdown"]} for p in pages]
    await _db().execute(
        "INSERT OR REPLACE INTO figure_workspaces "
        "(file_hash, ocr_digest, client_id, page_count, pages_json, created_at) VALUES (?,?,?,?,?,?)",
        (file_hash, ocr_digest, client_id, len(slim), json.dumps(slim, ensure_ascii=False), time.time()),
    )
    await _db().commit()
    return {"file_hash": file_hash, "ocr_digest": ocr_digest, "pages": len(slim), "existed": existed}


@_route(["GET", "HEAD"], "/figures/workspace/{file_hash}/{ocr_digest}")
async def workspace_head(file_hash: str, ocr_digest: str, request: Request):
    async with _db().execute(
        "SELECT page_count, created_at, client_id FROM figure_workspaces WHERE file_hash=? AND ocr_digest=?",
        (file_hash, ocr_digest),
    ) as c:
        row = await c.fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="workspace_missing")
    if request.method == "HEAD":
        return Response(status_code=200)
    return {"file_hash": file_hash, "ocr_digest": ocr_digest, "pages": row[0],
            "created_at": row[1], "client_id": row[2]}


# ── jobs ──────────────────────────────────────────────────────────────────────

@_route(["POST"], "/figures/{kind}", status_code=202)
async def submit_job(kind: str, payload: dict, x_client_id: str | None = Header(None)):
    if kind not in KINDS:
        raise HTTPException(status_code=404, detail=f"unknown kind {kind!r}; one of {KINDS}")
    if kind == "review":
        raise HTTPException(status_code=400, detail="review jobs: POST /tasks/review (multipart: file, ocr_json)")
    client_id = payload.get("client_id") or x_client_id
    file_hash = payload.get("file_hash")
    ocr_digest = payload.get("ocr_digest")
    items = payload.get("items")
    prompt = payload.get("prompt")
    options = payload.get("options") or {}
    force = bool(payload.get("force"))

    if not _is_hash(file_hash):
        raise HTTPException(status_code=400, detail="file_hash must be a sha256 hex")
    if not os.path.exists(_pdf_path(file_hash)):
        raise HTTPException(status_code=404, detail="pdf_missing: upload it via POST /pdfs first")
    if kind in ("detect", "link"):
        if not isinstance(ocr_digest, str) or not ocr_digest:
            raise HTTPException(status_code=400, detail=f"{kind} needs ocr_digest")
        if not await _workspace_exists(file_hash, ocr_digest):
            raise HTTPException(status_code=404, detail="workspace_missing: POST /figures/workspace first")
    else:
        ocr_digest = ocr_digest or ""
    err = _validate_prompt(prompt)
    if err:
        raise HTTPException(status_code=400, detail=err)
    if not isinstance(items, list) or not items:
        raise HTTPException(status_code=400, detail="items must be a non-empty list")
    if len(items) > MAX_ITEMS_PER_JOB:
        raise HTTPException(status_code=400, detail=f"at most {MAX_ITEMS_PER_JOB} items per job")
    if not isinstance(options, dict):
        raise HTTPException(status_code=400, detail="options must be an object")
    keys = set()
    for it in items:
        err = _validate_item(kind, it)
        if err:
            raise HTTPException(status_code=400, detail=err)
        if it["key"] in keys:
            raise HTTPException(status_code=400, detail=f"duplicate item key {it['key']!r}")
        keys.add(it["key"])

    prompt_digest = _sha(_canon(prompt))
    options_digest = _sha(_canon(options))
    job_id = str(uuid.uuid4())
    now = time.time()
    db = _db()
    await db.execute(
        "INSERT INTO figure_jobs (job_id, kind, client_id, file_hash, ocr_digest, prompt_version, "
        "prompt_json, options_json, status, submitted_at, total) VALUES (?,?,?,?,?,?,?,?,'queued',?,?)",
        (job_id, kind, client_id, file_hash, ocr_digest, prompt["version"],
         _canon(prompt), _canon(options), now, len(items)),
    )
    cached = 0
    for it in items:
        body = {k: v for k, v in it.items() if k != "key"}
        dedup_key = _sha(f"{kind}|{file_hash}|{ocr_digest}|{_canon(body)}|{prompt_digest}|{options_digest}")[:32]
        prior = None
        if not force:
            async with db.execute(
                "SELECT result_json, elapsed_s, usage_json, model FROM figure_items "
                "WHERE dedup_key=? AND client_id IS ? AND status='done' ORDER BY completed_at DESC LIMIT 1",
                (dedup_key, client_id),
            ) as c:
                prior = await c.fetchone()
        item_id = str(uuid.uuid4())
        if prior:
            cached += 1
            await db.execute(
                "INSERT INTO figure_items (item_id, job_id, key, kind, client_id, file_hash, ocr_digest, "
                "dedup_key, status, attempts, request_json, result_json, elapsed_s, usage_json, model, completed_at) "
                "VALUES (?,?,?,?,?,?,?,?,'done',0,?,?,?,?,?,?)",
                (item_id, job_id, it["key"], kind, client_id, file_hash, ocr_digest, dedup_key,
                 _canon(body), prior[0], prior[1], prior[2], prior[3], now),
            )
        else:
            await db.execute(
                "INSERT INTO figure_items (item_id, job_id, key, kind, client_id, file_hash, ocr_digest, "
                "dedup_key, status, request_json) VALUES (?,?,?,?,?,?,?,?,'queued',?)",
                (item_id, job_id, it["key"], kind, client_id, file_hash, ocr_digest, dedup_key, _canon(body)),
            )
    await db.execute("UPDATE figure_jobs SET cached=? WHERE job_id=?", (cached, job_id))
    await _refresh_job_status(job_id)
    await db.commit()
    return {"job_id": job_id, "kind": kind, "total": len(items), "cached": cached,
            "queued": len(items) - cached}


@_route(["GET"], "/figures/jobs")
async def list_jobs(
    client_id: str | None = Query(None),
    kind: str | None = Query(None),
    status: str | None = Query(None),
    limit: int = Query(100, ge=1, le=1000),
):
    where, params = [], []
    if client_id is not None:
        where.append("client_id=?"); params.append(client_id)
    if kind is not None:
        where.append("kind=?"); params.append(kind)
    if status is not None:
        where.append("status=?"); params.append(status)
    sql = ("SELECT job_id, kind, client_id, file_hash, ocr_digest, prompt_version, status, "
           "submitted_at, completed_at, total, done, failed, cached, error FROM figure_jobs")
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY submitted_at DESC LIMIT ?"
    params.append(limit)
    async with _db().execute(sql, params) as c:
        rows = [dict(r) for r in await c.fetchall()]
    return {"items": rows, "worker": await _worker_view()}


@_route(["GET"], "/figures/{kind}/{job_id}")
async def get_job(kind: str, job_id: str):
    job = await _job_public(job_id)
    if not job or job["kind"] != kind:
        raise HTTPException(status_code=404, detail="job not found")
    return job


@_route(["POST"], "/figures/{kind}/{job_id}/resume")
async def resume_job(kind: str, job_id: str, retry_errors: bool = Query(False)):
    """Re-queue this job's failed / budget-exhausted items. Without
    retry_errors only items with attempts left are re-queued; with it the
    attempt counter is reset (operator's explicit decision — fsis rule)."""
    job = await _job_public(job_id, with_items=False)
    if not job or job["kind"] != kind:
        raise HTTPException(status_code=404, detail="job not found")
    db = _db()
    if retry_errors:
        cur = await db.execute(
            "UPDATE figure_items SET status='queued', attempts=0, error=NULL, claimed_by=NULL "
            "WHERE job_id=? AND status IN ('failed','budget_exhausted')", (job_id,))
    else:
        cur = await db.execute(
            "UPDATE figure_items SET status='queued', error=NULL, claimed_by=NULL "
            "WHERE job_id=? AND status IN ('failed','budget_exhausted') AND attempts < ?",
            (job_id, MAX_ATTEMPTS))
    await _refresh_job_status(job_id)
    await db.commit()
    return {"job_id": job_id, "requeued": cur.rowcount}


@_route(["POST"], "/figures/{kind}/{job_id}/cancel")
async def cancel_job(kind: str, job_id: str):
    """Drop a job's queued items (status → cancelled). An item already running
    keeps running: the worker's next heartbeat gets 409 and it aborts the
    session on its own (figures_worker ≥ 0.3.5); until then it finishes and
    its result is discarded (409 on result too)."""
    job = await _job_public(job_id, with_items=False)
    if not job or job["kind"] != kind:
        raise HTTPException(status_code=404, detail="job not found")
    db = _db()
    now = time.time()
    cur = await db.execute(
        "UPDATE figure_items SET status='cancelled', error='cancelled by client', completed_at=?, claimed_by=NULL "
        "WHERE job_id=? AND status IN ('queued','processing')", (now, job_id))
    await _refresh_job_status(job_id)
    await db.commit()
    return {"job_id": job_id, "cancelled": cur.rowcount, "status": (await _job_public(job_id, with_items=False))["status"]}


@_route(["POST"], "/figures/worker/limit")
async def worker_limit(payload: dict):
    """Set how many workers may hold an item at once ({"max_workers": N}), the
    pause between calls per worker ({"min_interval_s": S}, 0.3.12) and/or the
    review backfill pace ({"backfill_interval_s": S}, 0.3.24: one claude -p call
    of a backfill job per S seconds over all workers) and/or the pause between
    Qwen requests of a backfill screen ({"backfill_screen_pause_s": S}, 0.3.26).
    Only the keys present change; null puts that one back to its env default
    (FIGURES_MAX_WORKERS / FIGURES_MIN_INTERVAL / REVIEW_BACKFILL_INTERVAL /
    REVIEW_BACKFILL_SCREEN_PAUSE). max_workers 0 = no limit.
    Lowering it does not stop running sessions; the extra workers finish their
    item and then get nothing from claim."""
    db = _db()
    for key in ("max_workers", "min_interval_s", "backfill_interval_s", "backfill_screen_pause_s"):
        if key not in payload:
            continue
        n = payload[key]
        num = (int, float) if key == "backfill_screen_pause_s" else int
        if n is not None and (not isinstance(n, num) or isinstance(n, bool) or n < 0):
            raise HTTPException(status_code=400, detail=f"{key} must be a non-negative number or null")
        await db.execute(f"UPDATE figure_worker SET {key}=? WHERE id=1", (n,))
    await db.commit()
    return await _worker_view()


@_route(["POST"], "/figures/worker/resume")
async def worker_resume():
    """Clear a fatal pause (login expired, usage limit) — the global one and the
    Claude-only one (review final/reread). The operator fixes the cause on the
    host first (e.g. `codex login`, `claude auth login`), then calls this."""
    db = _db()
    await db.execute(
        "UPDATE figure_worker SET state='idle', paused_reason=NULL, paused_at=NULL, "
        "claude_paused_reason=NULL, claude_paused_at=NULL WHERE id=1")
    await db.commit()
    return await _worker_view()


_LOGIN_PAUSE_MARKERS = ("login required", "not logged in", "please run /login")


def _is_login_pause(reason) -> bool:
    r = (reason or "").lower()
    return any(m in r for m in _LOGIN_PAUSE_MARKERS)


@_route(["POST"], "/internal/figures/worker/autoresume")
async def worker_autoresume(payload: dict, x_worker_token: str | None = Header(None)):
    """A worker re-probed its CLI login and got a clear "logged in" (0.3.32,
    after the 12-24 12-hour pause on one empty `codex login status`). Lift the
    named pause only if it is a login pause; usage-limit pauses still need
    POST /figures/worker/resume."""
    _auth(x_worker_token)
    engine = payload.get("engine")
    row = await _worker_row()
    db = _db()
    cleared = False
    if engine == "claude" and _is_login_pause(row.get("claude_paused_reason")):
        await db.execute("UPDATE figure_worker SET claude_paused_reason=NULL, claude_paused_at=NULL "
                         "WHERE id=1 AND claude_paused_reason=?", (row.get("claude_paused_reason"),))
        cleared = True
    elif engine == "codex" and row.get("state") == "paused" and _is_login_pause(row.get("paused_reason")):
        await db.execute("UPDATE figure_worker SET state='idle', paused_reason=NULL, paused_at=NULL "
                         "WHERE id=1 AND paused_reason=?", (row.get("paused_reason"),))
        cleared = True
    if cleared:
        await db.commit()
        print(f"[figures] autoresume: {engine} login pause lifted by {payload.get('worker_id')} "
              f"({(payload.get('detail') or '')[:120]})", flush=True)
    return {"cleared": cleared, "worker": await _worker_view()}


async def pause_summary() -> dict | None:
    """For /healthz: the worker pauses, or None when nothing is paused."""
    row = await _worker_row()
    out = {}
    if row.get("state") == "paused":
        out["paused_reason"] = row.get("paused_reason")
        out["paused_at"] = row.get("paused_at")
    if row.get("claude_paused_reason"):
        out["claude_paused_reason"] = row.get("claude_paused_reason")
        out["claude_paused_at"] = row.get("claude_paused_at")
    return out or None


# ── dashboard summary ─────────────────────────────────────────────────────────

@_route(["GET"], "/api/figures")
async def api_figures():
    db = _db()
    async with db.execute(
        "SELECT kind, status, COUNT(*) FROM figure_items GROUP BY kind, status") as c:
        rows = await c.fetchall()
    items: dict = {k: {} for k in KINDS}
    for kind, status, n in rows:
        items.setdefault(kind, {})[status] = n
    async with db.execute(
        "SELECT status, COUNT(*) FROM figure_jobs GROUP BY status") as c:
        jobs = {r[0]: r[1] for r in await c.fetchall()}
    day_ago = time.time() - 86400
    async with db.execute(
        "SELECT COUNT(*), SUM(status='done'), AVG(elapsed_s) FROM figure_calls WHERE at >= ?",
        (day_ago,)) as c:
        n, ok, avg = await c.fetchone()
    async with db.execute(
        "SELECT at, kind, status, error FROM figure_calls WHERE status!='done' "
        "ORDER BY at DESC LIMIT 1") as c:
        last_err = await c.fetchone()
    async with db.execute(
        "SELECT COUNT(*) FROM figure_workspaces") as c:
        ws = (await c.fetchone())[0]
    return {
        "available": True,
        "worker": await _worker_view(),
        "worker_api_enabled": bool(WORKER_TOKEN),
        "jobs": jobs,
        "items": items,
        "workspaces": ws,
        "calls_24h": {"total": n or 0, "ok": ok or 0,
                      "avg_elapsed_s": round(avg, 1) if avg else None},
        "last_error": ({"at": last_err[0], "kind": last_err[1], "status": last_err[2],
                        "error": last_err[3]} if last_err else None),
        "limits": {"min_interval_s": _min_interval(await _worker_row()), "max_attempts": MAX_ATTEMPTS,
                   "max_workers": _max_workers(await _worker_row()),
                   "heartbeat_timeout_s": HEARTBEAT_TIMEOUT},
    }


_SEG_ENTRY = re.compile(r"^\s*e\s+([^|:]+?)\s*(?:\||::)")


def _link_entry_count(fig: dict) -> int:
    """Entries of one link figure: the `entries` list, or — for the compact
    caption-segment format (P03, `segs`: one `e <labels> … :: text` line per
    entry) — the labels on its `e` lines."""
    if isinstance(fig.get("entries"), list):
        return len(fig["entries"])
    n = 0
    for line in str(fig.get("segs") or "").splitlines():
        m = _SEG_ENTRY.match(line)
        if m:
            n += len([x for x in m.group(1).split(",") if x.strip()])
    return n


def _result_summary(kind: str, result: dict | None) -> dict:
    """Small, kind-specific digest of a stored result for the queue page."""
    if not isinstance(result, dict):
        return {}
    try:
        if kind == "link":
            figs = result.get("figures") or []
            return {"figures": len(figs), "entries": sum(_link_entry_count(f) for f in figs),
                    "skipped": len(result.get("skipped") or []),
                    "pages_consulted": len(result.get("pages_consulted") or [])}
        if kind == "panels":
            return {"panels": len(result.get("panels") or []), "compound": result.get("is_compound"),
                    "figure_kind": result.get("figure_kind"), "reason": result.get("non_compound_reason")}
        if kind == "detect":
            return {"figures": len(result.get("figures") or []), "dismiss": len(result.get("dismiss") or []),
                    "pages_consulted": len(result.get("pages_consulted") or [])}
        if kind == "review":  # on_done stores this small summary; the phase file has the rest
            return {k: result.get(k) for k in ("phase", "candidates", "to_final", "cached",
                                               "verdicts", "reread", "cost_usd") if k in result}
    except Exception:
        pass
    return {}


def _request_summary(kind: str, req: dict | None) -> dict:
    if not isinstance(req, dict):
        return {}
    if kind == "link":
        return {"figures": len(req.get("figures") or []), "page_count": req.get("page_count")}
    if kind == "detect":
        return {"page": req.get("page"), "hint_boxes": len(req.get("hint_boxes") or []),
                "reasons": req.get("reasons")}
    if kind == "panels":
        return {"page": req.get("page"), "entries": len(req.get("entries") or [])}
    if kind == "review":
        return {"phase": req.get("phase"), "idxs": len(req.get("idxs") or []) or None,
                "profile": req.get("profile")}
    return {}


@_route(["GET"], "/api/figures/items")
async def api_figure_items(
    status: str | None = Query(None, description="comma-separated"),
    kind: str | None = Query(None),
    client_id: str | None = Query(None),
    limit: int = Query(100, ge=1, le=1000),
):
    where, params = [], []
    if status:
        sts = [x.strip() for x in status.split(",") if x.strip()]
        where.append("i.status IN (%s)" % ",".join("?" * len(sts))); params += sts
    if kind:
        where.append("i.kind=?"); params.append(kind)
    if client_id:
        where.append("i.client_id=?"); params.append(client_id)
    sql = ("SELECT i.item_id, i.key, i.kind, i.client_id, i.file_hash, i.status, i.attempts, i.elapsed_s, "
           "i.usage_json, i.error, i.claimed_at, i.heartbeat_at, i.completed_at, i.result_json, i.request_json, "
           "i.model, j.job_id, j.submitted_at, j.prompt_version, w.page_count "
           "FROM figure_items i JOIN figure_jobs j ON j.job_id=i.job_id "
           "LEFT JOIN figure_workspaces w ON w.file_hash=i.file_hash AND w.ocr_digest=i.ocr_digest")
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += (" ORDER BY CASE i.status WHEN 'processing' THEN 0 WHEN 'queued' THEN 1 ELSE 2 END, "
            "CASE WHEN i.status IN ('processing','queued') THEN j.submitted_at END ASC, "
            "COALESCE(i.completed_at, i.claimed_at, j.submitted_at) DESC LIMIT ?")
    params.append(limit)
    async with _db().execute(sql, params) as c:
        rows = [dict(r) for r in await c.fetchall()]
    items = []
    for r in rows:
        usage = json.loads(r["usage_json"]) if r.get("usage_json") else {}
        result = json.loads(r["result_json"]) if r.get("result_json") else None
        req = json.loads(r["request_json"]) if r.get("request_json") else None
        items.append({
            "item_id": r["item_id"], "job_id": r["job_id"], "key": r["key"], "kind": r["kind"],
            "client_id": r["client_id"], "file_hash": r["file_hash"], "status": r["status"],
            "attempts": r["attempts"], "elapsed_s": r["elapsed_s"], "error": r["error"],
            "submitted_at": r["submitted_at"], "claimed_at": r["claimed_at"],
            "heartbeat_at": r["heartbeat_at"], "completed_at": r["completed_at"],
            "page_count": r["page_count"], "model": r["model"], "prompt_version": r["prompt_version"],
            "input_tokens": usage.get("input_tokens"), "cached_tokens": usage.get("cached_input_tokens"),
            "output_tokens": usage.get("output_tokens"),
            "request": _request_summary(r["kind"], req),
            "summary": _result_summary(r["kind"], result),
        })
    # per-kind averages of finished sessions (last 24h) so the page can estimate the queue
    async with _db().execute(
        "SELECT kind, AVG(elapsed_s), COUNT(*) FROM figure_items WHERE status='done' "
        "AND completed_at >= ? GROUP BY kind", (time.time() - 86400,)) as c:
        avg = {k: {"avg_elapsed_s": round(a or 0), "n": n} for k, a, n in await c.fetchall()}
    return {"items": items, "avg_24h": avg, "min_interval_s": _min_interval(await _worker_row()),
            "worker": await _worker_view()}


_PAGE_CACHE: dict = {}


@_route(["GET"], "/figures", response_class=HTMLResponse)
async def figures_page():
    if "html" not in _PAGE_CACHE:
        with open(os.path.join(os.path.dirname(__file__), "figures.html"), encoding="utf-8") as f:
            _PAGE_CACHE["html"] = f.read()
    return _PAGE_CACHE["html"]


# ── internal API (host worker) ────────────────────────────────────────────────

def _auth(token: str | None) -> None:
    if not WORKER_TOKEN:
        raise HTTPException(status_code=503, detail="worker API disabled (FIGURES_WORKER_TOKEN unset)")
    if token != WORKER_TOKEN:
        raise HTTPException(status_code=403, detail="bad worker token")


async def _requeue_stale() -> int:
    cur = await _db().execute(
        "UPDATE figure_items SET status='queued', claimed_by=NULL "
        "WHERE status='processing' AND heartbeat_at < ?",
        (time.time() - HEARTBEAT_TIMEOUT,))
    return cur.rowcount


async def _requeue_lost(worker_id: str) -> None:
    """A worker runs one item at a time and claims only with empty hands, so an
    item still `processing` under its id was lost: the process died (reboot,
    docker restart) or its result never arrived (502 while the wrapper was being
    recreated). Queue it now instead of after HEARTBEAT_TIMEOUT — a lost review
    screen holds back every other screen (12-16). The attempt stays spent, and an
    item out of attempts waits for the timeout, so one that kills its worker
    cannot loop fast. Needs a distinct FIGURES_WORKER_ID per process."""
    db = _db()
    async with db.execute(
            "SELECT item_id, job_id, kind, phase FROM figure_items WHERE status='processing' "
            "AND claimed_by=? AND attempts < ?", (worker_id, MAX_ATTEMPTS)) as c:
        lost = await c.fetchall()
    for item_id, job_id, kind, phase in lost:
        await db.execute(
            "UPDATE figure_items SET status='queued', claimed_by=NULL, error='lost by its worker' "
            "WHERE item_id=? AND status='processing' AND claimed_by=?", (item_id, worker_id))
        await _refresh_job_status(job_id)
        print(f"[figures] requeued {kind} {phase or ''} {item_id}: {worker_id} claims again without a result",
              flush=True)


@_route(["POST"], "/internal/figures/worker/status")
async def worker_status(payload: dict, x_worker_token: str | None = Header(None)):
    _auth(x_worker_token)
    state = payload.get("state")
    if state not in ("idle", "running", "sleeping", "paused"):
        raise HTTPException(status_code=400, detail="state must be idle|running|sleeping|paused")
    db = _db()
    now = time.time()
    if state == "paused":
        await db.execute(
            "UPDATE figure_worker SET worker_id=?, version=?, state='paused', paused_reason=?, "
            "paused_at=COALESCE(paused_at, ?), next_call_at=?, last_seen=? WHERE id=1",
            (payload.get("worker_id"), payload.get("version"), payload.get("paused_reason"),
             now, payload.get("next_call_at"), now))
    else:
        # A worker's routine status post must not lift a fatal pause (usage limit,
        # login) — before 0.3.7 the worker's own "idle" right after the fatal
        # result cleared it. Only POST /figures/worker/resume clears a pause.
        await db.execute(
            "UPDATE figure_worker SET worker_id=?, version=?, "
            "state=CASE WHEN state='paused' THEN state ELSE ? END, "
            "next_call_at=?, last_seen=? WHERE id=1",
            (payload.get("worker_id"), payload.get("version"), state,
             payload.get("next_call_at"), now))
    await _touch_proc(payload.get("worker_id"), state, version=payload.get("version"),
                      next_call_at=payload.get("next_call_at"))
    await db.commit()
    return await _worker_view()


@_route(["POST"], "/internal/figures/claim")
async def claim(payload: dict, x_worker_token: str | None = Header(None)):
    """Hand the worker one queued item. Fair across clients: the client whose
    last completed item is oldest goes first (round robin by completion),
    then the oldest job within that client."""
    _auth(x_worker_token)
    db = _db()
    worker_id = payload.get("worker_id") or "worker"
    now = time.time()
    await _requeue_stale()
    if payload.get("worker_id"):
        await _requeue_lost(worker_id)
    row = await _worker_row()
    interval = _min_interval(row)
    await db.execute("UPDATE figure_worker SET worker_id=?, last_seen=? WHERE id=1", (worker_id, now))
    await _touch_proc(worker_id)
    if row.get("state") == "paused":
        await db.commit()
        return {"item": None, "worker": await _worker_view(),
                "min_interval_s": interval}
    # max_workers (0.3.11) is checked inside the claiming UPDATE itself: a
    # separate SELECT let several concurrent claims pass the check together
    # (limit 5, 9 claimed at the 0.3.12 deploy). The review gates (0.3.24) are
    # checked the same way.
    gate = {"claude_ok": 0 if row.get("claude_paused_reason") else 1,
            "bf_before": now - _backfill_interval(row)}
    limit = _max_workers(row) or -1
    # Pick and mark in a loop: with several worker processes two claims can pick
    # the same item between the SELECT and the UPDATE (0.3.7, seen at the first
    # two-worker start). The UPDATE only wins while the item is still queued.
    for _ in range(8):
        item = await _pick_queued(gate)
        if item is None:
            break
        cur = await db.execute(
            "UPDATE figure_items SET status='processing', attempts=attempts+1, claimed_by=:wid, "
            "claimed_at=:now, heartbeat_at=:now WHERE item_id=:iid AND status='queued' AND "
            + _eligible("") + " AND (:lim < 0 OR ("
            "  SELECT COUNT(DISTINCT claimed_by) FROM figure_items WHERE status='processing' "
            "  AND claimed_by IS NOT NULL AND claimed_by != :wid) < :lim)",
            {"wid": worker_id, "now": now, "iid": item["item_id"], "lim": limit, **gate})
        if cur.rowcount:
            break
        item = None
    if item is None:
        await db.commit()
        return {"item": None, "worker": await _worker_view(),
                "min_interval_s": interval}
    await _refresh_job_status(item["job_id"])
    await db.commit()
    return _claim_payload(item) | {"worker": await _worker_view(), "min_interval_s": interval}


def _eligible(p: str) -> str:
    """SQL condition that a queued item may be claimed now (columns prefixed by
    `p`; named params :claude_ok, :bf_before). Only review items are gated:
      * screen (Qwen4 on /llm): one at a time — /llm has 2 slots and the other
        one stays free for other clients;
      * final / reread (claude -p): none while the Claude engine is paused, and a
        priority=backfill one only when no backfill call was claimed in the last
        backfill_interval_s (over all workers)."""
    return (f"({p}kind != 'review' OR ("
            f"({p}phase != 'screen' OR NOT EXISTS (SELECT 1 FROM figure_items s WHERE s.kind='review' "
            f"AND s.phase='screen' AND s.status='processing')) "
            f"AND ({p}phase = 'screen' OR (:claude_ok = 1 AND (COALESCE({p}priority, 'normal') != 'backfill' "
            f"OR (SELECT COALESCE(MAX(b.claimed_at), 0) FROM figure_items b WHERE b.kind='review' "
            f"AND b.phase IN ('final', 'reread') AND b.priority='backfill') <= :bf_before)))))")


async def _pick_queued(gate: dict) -> dict | None:
    """Highest priority first (high > normal > backfill; figure kinds count as
    normal), skipping items the review gates hold back. Within a priority, fair
    across clients: the client whose last completed item is oldest goes first
    (round robin by completion), then the oldest job within that client."""
    db = _db()
    elig = _eligible("i.")
    rank = PRIORITY_RANK.format(p="i.")
    async with db.execute(
        f"SELECT MIN({rank}) FROM figure_items i WHERE i.status='queued' AND {elig}", gate) as c:
        best = (await c.fetchone())[0]
    if best is None:
        return None
    params = {**gate, "rank": best}
    async with db.execute(
        "SELECT i.client_id, MIN(j.submitted_at) AS first_sub, "
        "  (SELECT MAX(completed_at) FROM figure_items d WHERE d.client_id IS i.client_id "
        "   AND d.completed_at IS NOT NULL) AS last_done "
        "FROM figure_items i JOIN figure_jobs j ON j.job_id=i.job_id "
        f"WHERE i.status='queued' AND {rank} = :rank AND {elig} GROUP BY i.client_id "
        "ORDER BY COALESCE(last_done, 0) ASC, first_sub ASC LIMIT 1", params
    ) as c:
        pick = await c.fetchone()
    if not pick:
        return None
    async with db.execute(
        "SELECT i.*, j.kind AS job_kind, j.prompt_json, j.options_json, j.prompt_version "
        "FROM figure_items i JOIN figure_jobs j ON j.job_id=i.job_id "
        f"WHERE i.status='queued' AND i.client_id IS :cid AND {rank} = :rank AND {elig} "
        "ORDER BY j.submitted_at ASC, i.rowid ASC LIMIT 1",
        {**params, "cid": pick[0]},
    ) as c:
        item = await c.fetchone()
    return dict(item) if item else None


def _claim_payload(item: dict) -> dict:
    return {
        "item": {
            "item_id": item["item_id"],
            "job_id": item["job_id"],
            "key": item["key"],
            "kind": item["kind"],
            "client_id": item["client_id"],
            "file_hash": item["file_hash"],
            "ocr_digest": item["ocr_digest"],
            "attempt": item["attempts"] + 1,
            "max_attempts": MAX_ATTEMPTS,
            "phase": item.get("phase"),
            "priority": item.get("priority"),
            "request": json.loads(item["request_json"]),
            "prompt": json.loads(item["prompt_json"]),
            "options": json.loads(item["options_json"] or "{}"),
            # no pdf_path: it would be the container's path — the worker resolves
            # PDF_DIR/{file_hash}.pdf on its own side (2026-09-16 e2e lesson).
        },
    }


@_route(["GET"], "/internal/figures/workspace/{file_hash}/{ocr_digest}")
async def internal_workspace(file_hash: str, ocr_digest: str,
                             x_worker_token: str | None = Header(None)):
    _auth(x_worker_token)
    async with _db().execute(
        "SELECT page_count, pages_json FROM figure_workspaces WHERE file_hash=? AND ocr_digest=?",
        (file_hash, ocr_digest),
    ) as c:
        row = await c.fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="workspace_missing")
    return {"file_hash": file_hash, "ocr_digest": ocr_digest, "page_count": row[0],
            "pages": json.loads(row[1])}


@_route(["POST"], "/internal/figures/items/{item_id}/heartbeat")
async def item_heartbeat(item_id: str, x_worker_token: str | None = Header(None)):
    _auth(x_worker_token)
    db = _db()
    now = time.time()
    cur = await db.execute(
        "UPDATE figure_items SET heartbeat_at=? WHERE item_id=? AND status='processing'",
        (now, item_id))
    await db.execute("UPDATE figure_worker SET last_seen=?, "
                     "state=CASE WHEN state='paused' THEN state ELSE 'running' END WHERE id=1", (now,))
    async with db.execute("SELECT claimed_by FROM figure_items WHERE item_id=?", (item_id,)) as c:
        by = await c.fetchone()
    await _touch_proc(by[0] if by else None, "running")
    await db.commit()
    if not cur.rowcount:
        async with db.execute("SELECT status FROM figure_items WHERE item_id=?", (item_id,)) as c:
            row = await c.fetchone()
        st = row[0] if row else "missing"
        raise HTTPException(status_code=409, detail=f"item is {st}, not processing" + (" — cancelled, abort the session" if st == "cancelled" else ""))
    return {"ok": True}


@_route(["POST"], "/internal/figures/items/{item_id}/release")
async def item_release(item_id: str, payload: dict | None = None,
                       x_worker_token: str | None = Header(None)):
    """Worker is shutting down mid-session (systemctl stop/restart): put the
    item straight back in the queue without spending an attempt or waiting
    for the heartbeat timeout."""
    _auth(x_worker_token)
    db = _db()
    cur = await db.execute(
        "UPDATE figure_items SET status='queued', attempts=MAX(0, attempts-1), claimed_by=NULL, "
        "error=? WHERE item_id=? AND status='processing'",
        (((payload or {}).get("reason") or "released by worker"), item_id))
    if not cur.rowcount:
        await db.commit()
        raise HTTPException(status_code=409, detail="item is not processing")
    async with db.execute("SELECT job_id FROM figure_items WHERE item_id=?", (item_id,)) as c:
        job_id = (await c.fetchone())[0]
    await _refresh_job_status(job_id)
    await db.execute("UPDATE figure_worker SET state=CASE WHEN state='paused' THEN state ELSE 'idle' END, "
                     "last_seen=? WHERE id=1", (time.time(),))
    await db.commit()
    return {"item_id": item_id, "status": "queued"}


@_route(["POST"], "/internal/figures/items/{item_id}/result")
async def item_result(item_id: str, payload: dict, x_worker_token: str | None = Header(None)):
    """Worker reports one finished attempt.

    status: done | failed | budget_exhausted | fatal
      done             result (object) required — stored verbatim
      failed           this attempt failed; re-queued while attempts < max
      budget_exhausted session hit the time/turn cap — terminal, distinct from failed
      fatal            login expired / CLI missing / usage limit: NOT an attempt.
                       Item goes back to the queue, worker is marked paused —
                       with engine "claude" (review final/reread, 0.3.24) only
                       the Claude items pause; codex figure work goes on.
    Review items (0.3.24): a done result is handed to review.on_done (writes the
    phase file, adds follow-up items); once a review job has nothing pending,
    review.maybe_finalize builds its corrected OCR JSON.
    """
    _auth(x_worker_token)
    status = payload.get("status")
    if status not in ("done", "failed", "budget_exhausted", "fatal"):
        raise HTTPException(status_code=400, detail="status must be done|failed|budget_exhausted|fatal")
    db = _db()
    async with db.execute("SELECT * FROM figure_items WHERE item_id=?", (item_id,)) as c:
        row = await c.fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="item not found")
    item = dict(row)
    if item["status"] != "processing":
        raise HTTPException(status_code=409, detail=f"item is {item['status']}, not processing")
    async with db.execute("SELECT prompt_version FROM figure_jobs WHERE job_id=?", (item["job_id"],)) as c:
        pv = (await c.fetchone())[0]

    now = time.time()
    error = payload.get("error")
    result = payload.get("result")
    usage = payload.get("usage")
    model = payload.get("model")
    elapsed = payload.get("elapsed_s")
    if status == "done" and not isinstance(result, dict):
        raise HTTPException(status_code=400, detail="done needs a result object")
    if item["kind"] == "review" and status == "done":
        import review  # late: review imports this module
        try:
            result = await review.on_done(item, result)
        except ValueError as e:  # malformed phase result: count it as a failed attempt
            status, error = "failed", f"bad review result: {e}"

    if status == "fatal" and payload.get("engine") == "claude":
        await db.execute(
            "UPDATE figure_items SET status='queued', attempts=MAX(0, attempts-1), claimed_by=NULL, "
            "error=? WHERE item_id=?", (error, item_id))
        await db.execute(
            "UPDATE figure_worker SET claude_paused_reason=?, claude_paused_at=COALESCE(claude_paused_at, ?), "
            "last_seen=? WHERE id=1", (error or "claude fatal", now, now))
        call_status = "fatal"
    elif status == "fatal":
        await db.execute(
            "UPDATE figure_items SET status='queued', attempts=MAX(0, attempts-1), claimed_by=NULL, "
            "error=? WHERE item_id=?", (error, item_id))
        await db.execute(
            "UPDATE figure_worker SET state='paused', paused_reason=?, paused_at=?, last_seen=? WHERE id=1",
            (error or "fatal", now, now))
        call_status = "fatal"
    elif status == "done":
        await db.execute(
            "UPDATE figure_items SET status='done', result_json=?, error=NULL, elapsed_s=?, "
            "usage_json=?, model=?, completed_at=? WHERE item_id=?",
            (_canon(result), elapsed, _canon(usage) if usage is not None else None, model, now, item_id))
        call_status = "done"
    elif status == "budget_exhausted":
        await db.execute(
            "UPDATE figure_items SET status='budget_exhausted', error=?, elapsed_s=?, usage_json=?, "
            "model=?, completed_at=? WHERE item_id=?",
            (error or "budget exhausted", elapsed, _canon(usage) if usage is not None else None,
             model, now, item_id))
        call_status = "budget_exhausted"
    else:  # failed
        if item["attempts"] < MAX_ATTEMPTS:
            await db.execute(
                "UPDATE figure_items SET status='queued', error=?, elapsed_s=?, usage_json=?, "
                "model=?, claimed_by=NULL WHERE item_id=?",
                (error, elapsed, _canon(usage) if usage is not None else None, model, item_id))
        else:
            await db.execute(
                "UPDATE figure_items SET status='failed', error=?, elapsed_s=?, usage_json=?, "
                "model=?, completed_at=? WHERE item_id=?",
                (error, elapsed, _canon(usage) if usage is not None else None, model, now, item_id))
        call_status = "failed"
    await db.execute(
        "INSERT INTO figure_calls (at, kind, client_id, item_id, model, prompt_version, status, "
        "elapsed_s, usage_json, error) VALUES (?,?,?,?,?,?,?,?,?,?)",
        (now, item["kind"], item["client_id"], item_id, model, pv, call_status, elapsed,
         _canon(usage) if usage is not None else None, error))
    await _refresh_job_status(item["job_id"])
    if status != "fatal":
        await db.execute("UPDATE figure_worker SET last_seen=? WHERE id=1", (now,))
    if item["kind"] == "review" and status != "fatal":
        import review
        await review.maybe_finalize(item["job_id"])
    await db.commit()
    async with db.execute("SELECT status, attempts FROM figure_items WHERE item_id=?", (item_id,)) as c:
        st = await c.fetchone()
    return {"item_id": item_id, "status": st[0], "attempts": st[1],
            "worker": await _worker_view()}
