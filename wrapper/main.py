import asyncio
import base64
import hashlib
import io
import json
import os
import re
import threading
import time
import uuid
from contextlib import asynccontextmanager

import aiosqlite
import httpx
import pypdfium2 as pdfium
import yaml
import figures
import review
import llm_schemas
import ocr_backends
import ocr_read
from version import VERSION
from fastapi import BackgroundTasks, FastAPI, File, Form, Header, HTTPException, Query, Request, UploadFile
from fastapi.responses import HTMLResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles

# Role selects which side of the wrapper is active. Same image, two containers:
#   ocr  → dashboard, OCR job API, OCR worker, resume on startup. LLM DB read-only for /api/llm/*.
#   llm  → /v1/* proxy to vLLM with request/response logging. No OCR side at all.
WRAPPER_ROLE = os.getenv("WRAPPER_ROLE", "ocr")

DB_PATH = os.getenv("DB_PATH", "/data/ocrserver.db")
METRICS_DB_PATH = os.getenv("METRICS_DB_PATH", "/data/metrics.db")
LLM_DB_PATH = os.getenv("LLM_DB_PATH", "/data/llmserver.db")
PDF_DIR = os.getenv("PDF_DIR", "/data/pdfs")
VLLM_URL = os.getenv("VLLM_URL", "http://nginx:80")
VLLM_MODEL = os.getenv("VLLM_MODEL", "chandra")
LLM_UPSTREAM = os.getenv("LLM_UPSTREAM", "http://llm:8000")  # llama.cpp llama-server (devlog 063), role=llm only
# add a per-task response_format json_schema to known client prompts (llm_schemas.py, devlog 063)
LLM_JSON_SCHEMA = os.getenv("LLM_JSON_SCHEMA", "1") == "1"
LLM_LOG_MAX_BYTES = int(os.getenv("LLM_LOG_MAX_BYTES", "65536"))  # truncate request/response text on insert
# Ceiling for the OCR slot cap. The live cap (_sched.total) follows the alive
# chandra backends: alive × OCR_PER_BACKEND_CONCURRENCY, at most this (devlog 058),
# so a mode switch no longer needs a wrapper recreate to apply a new number.
CONCURRENCY = int(os.getenv("OCR_CONCURRENCY", "12"))
DPI = int(os.getenv("OCR_DPI", "150"))
MAX_PAGE_PX = int(os.getenv("OCR_MAX_PAGE_PX", "2200"))  # cap longest side (image tokens; chandra max-model-len 18000)
OCR_BACKENDS = [s.strip() for s in os.getenv("OCR_BACKENDS", "chandra-a,chandra-b").split(",") if s.strip()]
OCR_BACKEND_PORT = int(os.getenv("OCR_BACKEND_PORT", "8000"))
OCR_PER_BACKEND_CONCURRENCY = int(os.getenv("OCR_PER_BACKEND_CONCURRENCY", "6"))
CONC_PROBE_INTERVAL_S = float(os.getenv("OCR_CONC_PROBE_INTERVAL_S", "10"))
# Lower the cap only after this many probes in a row agree — one slow /health
# under load must not halve the slots. Raising is immediate.
CONC_DOWN_STREAK = int(os.getenv("OCR_CONC_DOWN_STREAK", "3"))
# A mode switch that never reports back (/api/mode/done) stops blocking /ocr after this.
MODE_SWITCH_TIMEOUT_S = float(os.getenv("MODE_SWITCH_TIMEOUT_S", "1800"))
COMPOSE_PATH = os.getenv("COMPOSE_PATH", "/etc/ocrserver-compose.yml")
MODE_TOKEN = os.getenv("MODE_TOKEN", "")  # empty disables /api/mode entirely
MODE_REQUEST_PATH = os.getenv("MODE_REQUEST_PATH", "/data/mode_request")
_RETRY_DELAYS = [5, 15, 30, 60]
# Give up resuming a 'processing' job after this many wrapper restarts. A PDF
# that crashes the process (segfault) would otherwise be re-spawned by the
# lifespan resume on every restart → infinite crash loop (2026-09-09, devlog 044).
RESUME_MAX_ATTEMPTS = int(os.getenv("OCR_RESUME_MAX_ATTEMPTS", "3"))

# pdfium is not thread-safe: no two threads may call into it at once, not even
# on different documents (pypdfium2 docs). The lock dates from PyMuPDF, where
# concurrent fitz.open()+render raced in MuPDF's colorspace init on a PDF with a
# broken ICC profile and segfaulted the process (devlog 044); 0.3.17 moved to
# pypdfium2 (PyMuPDF is AGPL) and keeps it. Rendering is ~100 ms/page vs seconds
# of OCR, so one lock costs nothing in throughput, and waiters release the GIL.
_pdf_lock = threading.Lock()

# Set by POST /api/mode while the host-side switcher runs mode-*.sh; /ocr POST
# answers 503 meanwhile. Cleared by POST /api/mode/done (the scripts call it at
# the end, devlog 058) or after MODE_SWITCH_TIMEOUT_S.
_mode_switching = False
_mode_switching_at = 0.0

_jobs: dict[str, dict] = {}


class _FairScheduler:
    """Global OCR slot cap (CONCURRENCY) split evenly among the clients that
    currently have pages running or waiting.

    Why: a plain Semaphore is FIFO, so a client that submits a 500-page PDF
    first queues all 500 page coroutines ahead of anyone who arrives later —
    two clients sharing the server effectively run sequentially. Here the
    per-client cap is ceil(CONCURRENCY / active_clients), recomputed on every
    acquire: one client alone gets all 12 slots, two get 6 each, and when one
    finishes the other grows back to 12 within a page's duration.

    Clients are keyed by client_id; requests without one share the None key.

    `total` is the local chandra's cap. Remote backends add their own slots; each
    page is given a backend with its slot — local first, a remote when local is full.
    """

    def __init__(self, total: int, local: ocr_backends.Backend | None = None,
                 remotes: list[ocr_backends.Backend] | None = None) -> None:
        self.total = total
        self.local = local or ocr_backends.Backend("local", "", "", remote=False)
        self.local.healthy = True
        self.remotes = remotes or []
        self._cond = asyncio.Condition()
        self._inflight: dict[str | None, int] = {}
        self._waiting: dict[str | None, int] = {}

    def _active(self) -> set:
        return {k for k, v in self._inflight.items() if v} | \
               {k for k, v in self._waiting.items() if v}

    def capacity(self) -> int:
        """Slots a page can get now. A dead local counts only if no remote is up
        (pages then go on to the local retry path, as before)."""
        remote = sum(b.slots for b in self.remotes if b.up)
        return remote + (self.total if self.local.healthy or not remote else 0)

    def _pick(self, avoid: set[str]) -> ocr_backends.Backend | None:
        remotes = [b for b in self.remotes if b.up and b.name not in avoid]
        if (self.local.healthy or not remotes) and self.local.inflight < self.total:
            return self.local
        return next((b for b in remotes if b.inflight < b.slots), None)

    async def recheck(self) -> None:
        """A backend came up or went down."""
        async with self._cond:
            self._cond.notify_all()

    def per_client_limit(self) -> int:
        n = max(1, len(self._active()))
        return max(1, -(-self.capacity() // n))  # ceil

    async def set_total(self, total: int) -> None:
        """Resize the cap at runtime. Shrinking never cancels running pages;
        it only holds new starts until inflight drops under the new cap."""
        async with self._cond:
            self.total = max(1, total)
            self._cond.notify_all()

    def _can_start(self, key, avoid: set[str]) -> bool:
        return (self._pick(avoid) is not None
                and self._inflight.get(key, 0) < self.per_client_limit())

    @asynccontextmanager
    async def slot(self, key, avoid: set[str] = frozenset()):
        """Yields the backend this page runs on, never one named in `avoid`."""
        async with self._cond:
            self._waiting[key] = self._waiting.get(key, 0) + 1
            try:
                await self._cond.wait_for(lambda: self._can_start(key, avoid))
            finally:
                self._waiting[key] -= 1
                if not self._waiting[key]:
                    del self._waiting[key]
            backend = self._pick(avoid)
            backend.inflight += 1
            self._inflight[key] = self._inflight.get(key, 0) + 1
        try:
            yield backend
        finally:
            async with self._cond:
                backend.inflight -= 1
                self._inflight[key] -= 1
                if not self._inflight[key]:
                    del self._inflight[key]
                self._cond.notify_all()

    def snapshot(self) -> dict:
        active = self._active()
        return {
            "total": self.capacity(),
            "active_clients": len(active),
            "per_client_limit": self.per_client_limit(),
            "inflight": sum(self._inflight.values()),
            "waiting": sum(self._waiting.values()),
            "per_client": {
                (k if k is not None else "(none)"): {
                    "inflight": self._inflight.get(k, 0),
                    "waiting": self._waiting.get(k, 0),
                } for k in sorted(active, key=lambda x: (x is None, x))
            },
        }


_sched = _FairScheduler(
    CONCURRENCY,
    ocr_backends.Backend("local", VLLM_URL, VLLM_MODEL, os.getenv("OCR_LOCAL_LABEL", "chandra-ocr-2"), remote=False),
    ocr_backends.load_remotes(os.getenv("OCR_REMOTE_BACKENDS", "")) if WRAPPER_ROLE == "ocr" else [])


def _usable_slots(cache: dict) -> int:
    local = min(_sched.total, cache["ocr_alive"] * OCR_PER_BACKEND_CONCURRENCY)
    return local + sum(b.slots for b in _sched.remotes if b.up)


def _recommended_concurrency(cache: dict, client_id: str | None, client_given: bool) -> int:
    """In-flight page budget a client should aim for = its fair share of the
    usable slots. Usable = min(CONCURRENCY, alive backends × per-backend cap) + remote slots,
    so a half-switched mode (one chandra alive, CONCURRENCY still 12) doesn't
    over-promise. If the caller identifies itself (?client_id= / X-Client-ID)
    and isn't active yet, count it as one more sharer so the number it gets
    is the one it will actually receive once it submits."""
    base = _usable_slots(cache)
    active = _sched._active()
    n = len(active)
    if client_given and client_id not in active:
        n += 1
    return max(1, -(-base // max(1, n)))


def _concurrency_fields(cache: dict, client_id: str | None, client_given: bool) -> dict:
    """Self-describing concurrency block for /api/stats and /api/services.
    `recommended_concurrency` is the caller's share (exact when it identifies
    itself via ?client_id= / X-Client-ID). `recommended_concurrency_new_client`
    is what one more client would get — an anonymous caller that hasn't
    submitted yet should use that one. When the caller identifies itself the
    two are equal, which is the hint that the id was picked up."""
    base = _usable_slots(cache)
    active = _sched._active()
    n_new = len(active) + (0 if (client_given and client_id in active) else 1)
    return {
        "recommended_concurrency": _recommended_concurrency(cache, client_id, client_given),
        "recommended_concurrency_new_client": max(1, -(-base // n_new)),
        "client_id": client_id if client_given else None,
        "active_clients": len(active),
    }
_db: aiosqlite.Connection | None = None  # OCR DB (role=ocr only)
_metrics_db: aiosqlite.Connection | None = None
_metrics_db_lock = asyncio.Lock()
_llm_db: aiosqlite.Connection | None = None      # LLM DB RW (role=llm)
_llm_db_ro: aiosqlite.Connection | None = None   # LLM DB RO (role=ocr, for /api/llm/* read)
_start_time = time.time()


# ── DB helpers ────────────────────────────────────────────────────────────────

async def db_init() -> None:
    # WAL (0.3.14): readers (the daily backup, /api queries) no longer block
    # writers. Persistent in the file; the -wal/-shm files sit next to it in the
    # bind-mounted /data directory.
    await _db.execute("PRAGMA journal_mode=WAL")
    await _db.execute("PRAGMA busy_timeout=5000")
    await _db.executescript("""
        CREATE TABLE IF NOT EXISTS jobs (
            job_id       TEXT PRIMARY KEY,
            filename     TEXT,
            file_hash    TEXT,
            status       TEXT DEFAULT 'queued',
            submitted_at REAL,
            completed_at REAL,
            total_pages  INTEGER DEFAULT 0,
            done_pages   INTEGER DEFAULT 0,
            failed_pages INTEGER DEFAULT 0,
            error        TEXT
        );
        CREATE TABLE IF NOT EXISTS pages (
            job_id      TEXT,
            page_num    INTEGER,
            status      TEXT,
            duration_ms INTEGER,
            markdown    TEXT,
            error       TEXT,
            PRIMARY KEY (job_id, page_num),
            FOREIGN KEY (job_id) REFERENCES jobs(job_id)
        );
    """)
    async with _db.execute("PRAGMA table_info(jobs)") as c:
        cols = {row[1] for row in await c.fetchall()}
    if "file_hash" not in cols:
        await _db.execute("ALTER TABLE jobs ADD COLUMN file_hash TEXT")
    if "client_id" not in cols:
        await _db.execute("ALTER TABLE jobs ADD COLUMN client_id TEXT")
    if "resume_count" not in cols:
        await _db.execute("ALTER TABLE jobs ADD COLUMN resume_count INTEGER DEFAULT 0")
    async with _db.execute("PRAGMA table_info(pages)") as c:
        page_cols = {row[1] for row in await c.fetchall()}
    if "completed_at" not in page_cols:
        await _db.execute("ALTER TABLE pages ADD COLUMN completed_at REAL")
    if "truncated" not in page_cols:  # 1 = every reading was cut; NULL = read before 0.3.30, unknown
        await _db.execute("ALTER TABLE pages ADD COLUMN truncated INTEGER")
    if "temperature" not in page_cols:  # temperature of the stored reading
        await _db.execute("ALTER TABLE pages ADD COLUMN temperature REAL")
    for col in ("backend", "model"):  # who read it, 0.3.31; NULL before
        if col not in page_cols:
            await _db.execute(f"ALTER TABLE pages ADD COLUMN {col} TEXT")
    await _db.execute("CREATE INDEX IF NOT EXISTS idx_jobs_file_hash ON jobs(file_hash)")
    await _db.execute("CREATE INDEX IF NOT EXISTS idx_jobs_client_id ON jobs(client_id)")
    await _db.execute("CREATE INDEX IF NOT EXISTS idx_pages_completed_at ON pages(completed_at)")
    await _db.commit()


async def db_find_existing_by_hash(file_hash: str, client_id: str | None) -> dict | None:
    """Dedup hit for resubmission of the same file by the same client. Matches
    in-flight (queued/processing) as well as done — a client that lost its
    job_id (restart, page reload) shouldn't create a parallel duplicate of an
    already-running long job. Failed jobs are intentionally NOT matched so
    the client can retry. Done-jobs win when both exist."""
    async with _db.execute(
        "SELECT job_id FROM jobs WHERE file_hash=? AND client_id IS ? "
        "AND status IN ('done','processing','queued') "
        "ORDER BY (status='done') DESC, submitted_at DESC LIMIT 1",
        (file_hash, client_id),
    ) as c:
        row = await c.fetchone()
    return await db_get_job(row["job_id"]) if row else None


async def db_find_done_by_filename(filename: str, total_pages: int, file_hash: str,
                                   client_id: str | None) -> dict | None:
    async with _db.execute(
        "SELECT job_id FROM jobs WHERE filename=? AND total_pages=? AND file_hash IS NULL "
        "AND client_id IS ? AND status='done' ORDER BY completed_at DESC LIMIT 1",
        (filename, total_pages, client_id),
    ) as c:
        row = await c.fetchone()
    if not row:
        return None
    await _db.execute("UPDATE jobs SET file_hash=? WHERE job_id=?", (file_hash, row["job_id"]))
    await _db.commit()
    return await db_get_job(row["job_id"])


async def db_create_job(job_id: str, filename: str, file_hash: str, client_id: str | None,
                        submitted_at: float) -> None:
    await _db.execute(
        "INSERT INTO jobs (job_id, filename, file_hash, client_id, status, submitted_at) "
        "VALUES (?,?,?,?,'queued',?)",
        (job_id, filename, file_hash, client_id, submitted_at),
    )
    await _db.commit()


async def db_update_job(job_id: str, **kw) -> None:
    sets = ", ".join(f"{k}=?" for k in kw)
    await _db.execute(f"UPDATE jobs SET {sets} WHERE job_id=?", [*kw.values(), job_id])
    await _db.commit()


async def db_upsert_page(job_id: str, page_num: int, status: str,
                         duration_ms: int, markdown: str = None, error: str = None,
                         truncated: bool = None, temperature: float = None,
                         backend: str = None, model: str = None) -> None:
    await _db.execute(
        "INSERT OR REPLACE INTO pages "
        "(job_id, page_num, status, duration_ms, markdown, error, completed_at, truncated, temperature, "
        "backend, model) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        (job_id, page_num, status, duration_ms, markdown, error, time.time(), truncated, temperature,
         backend, model),
    )
    await _db.commit()


async def db_get_job(job_id: str) -> dict | None:
    async with _db.execute("SELECT * FROM jobs WHERE job_id=?", (job_id,)) as c:
        row = await c.fetchone()
    if not row:
        return None
    job = dict(row)
    async with _db.execute(
        "SELECT * FROM pages WHERE job_id=? ORDER BY page_num", (job_id,)
    ) as c:
        prows = await c.fetchall()
    pages: list = [None] * (job["total_pages"] or 0)
    for pr in prows:
        p = dict(pr)
        n = p.pop("page_num")
        p["page"] = n
        if p["truncated"] is not None:
            p["truncated"] = bool(p["truncated"])
        if n < len(pages):
            pages[n] = p
    job["pages"] = pages
    return job


async def db_list_jobs(client_id: str | None = None) -> list[dict]:
    sql = ("SELECT job_id,filename,client_id,status,submitted_at,completed_at,"
           "total_pages,done_pages,failed_pages,error FROM jobs")
    params: tuple = ()
    if client_id is not None:
        sql += " WHERE client_id=?"
        params = (client_id,)
    sql += " ORDER BY submitted_at DESC"
    async with _db.execute(sql, params) as c:
        rows = await c.fetchall()
    return [dict(r) for r in rows]


async def db_page_jobs(client_id: str | None, limit: int, offset: int) -> tuple[list[dict], int]:
    where = "" if client_id is None else " WHERE client_id=?"
    base_params: tuple = () if client_id is None else (client_id,)
    async with _db.execute(f"SELECT COUNT(*) FROM jobs{where}", base_params) as c:
        total = (await c.fetchone())[0]
    sql = ("SELECT job_id,filename,client_id,status,submitted_at,completed_at,"
           f"total_pages,done_pages,failed_pages,error FROM jobs{where} "
           "ORDER BY submitted_at DESC LIMIT ? OFFSET ?")
    async with _db.execute(sql, base_params + (limit, offset)) as c:
        rows = await c.fetchall()
    return [dict(r) for r in rows], total


# ── LLM DB helpers ────────────────────────────────────────────────────────────
# llmserver.db is written by the WRAPPER_ROLE=llm container and read RO by the
# WRAPPER_ROLE=ocr container (so the dashboard can show recent LLM activity).

async def db_llm_init() -> None:
    # WAL + busy_timeout so a concurrent RO reader (the ocr wrapper) doesn't
    # ever block our writes. We're the sole writer, so contention should be ~0.
    await _llm_db.execute("PRAGMA journal_mode=WAL")
    await _llm_db.execute("PRAGMA busy_timeout=5000")
    await _llm_db.executescript("""
        CREATE TABLE IF NOT EXISTS llm_requests (
            id                INTEGER PRIMARY KEY AUTOINCREMENT,
            submitted_at      REAL,
            completed_at      REAL,
            model             TEXT,
            endpoint          TEXT,
            client_ip         TEXT,
            request_json      TEXT,
            response_text     TEXT,
            prompt_tokens     INTEGER,
            completion_tokens INTEGER,
            total_tokens      INTEGER,
            latency_ms        INTEGER,
            http_status       INTEGER,
            status            TEXT,
            error             TEXT,
            streamed          INTEGER DEFAULT 0
        );
        CREATE INDEX IF NOT EXISTS idx_llm_submitted ON llm_requests(submitted_at);
    """)
    # 0.3.24: who asked (X-Client-ID), so e.g. the OCR review screen's share can be counted.
    async with _llm_db.execute("PRAGMA table_info(llm_requests)") as c:
        if "client_id" not in {r[1] for r in await c.fetchall()}:
            await _llm_db.execute("ALTER TABLE llm_requests ADD COLUMN client_id TEXT")
    await _llm_db.commit()


LLM_UPSTREAM_TIMEOUT = float(os.environ.get("LLM_UPSTREAM_TIMEOUT", "1800"))  # non-stream, seconds

# Image inputs (vision, devlog 066) arrive as base64 data URLs; the log keeps the text and only the
# length of each image, so one picture can't push the prompt out of the LLM_LOG_MAX_BYTES budget.
_DATA_URL = re.compile(r'(data:[\w/\\+.-]+;base64,)((?:[A-Za-z0-9+/=]|\\/){256,})')


def _strip_data_urls(s: str) -> str:
    return _DATA_URL.sub(lambda m: f"{m.group(1)}<{len(m.group(2))} chars omitted>", s)


def _truncate(s: str | None, limit: int = LLM_LOG_MAX_BYTES) -> str | None:
    if s is None:
        return None
    if len(s) <= limit:
        return s
    return s[:limit] + f"\n…[truncated {len(s) - limit} bytes]"


async def db_llm_insert(
    *,
    submitted_at: float, completed_at: float,
    model: str | None, endpoint: str, client_ip: str,
    request_json: str, response_text: str,
    prompt_tokens: int | None, completion_tokens: int | None, total_tokens: int | None,
    latency_ms: int, http_status: int, status: str,
    error: str | None, streamed: int, client_id: str | None = None,
) -> None:
    await _llm_db.execute(
        "INSERT INTO llm_requests "
        "(submitted_at, completed_at, model, endpoint, client_ip, request_json, response_text, "
        " prompt_tokens, completion_tokens, total_tokens, latency_ms, http_status, status, error, streamed, "
        " client_id) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (submitted_at, completed_at, model, endpoint, client_ip,
         _truncate(request_json), _truncate(response_text),
         prompt_tokens, completion_tokens, total_tokens,
         latency_ms, http_status, status, error, streamed, (client_id or None) and client_id[:128]),
    )
    await _llm_db.commit()


async def _get_llm_db_ro() -> aiosqlite.Connection | None:
    """Lazy RO open of llmserver.db. ocrwrapper may start before llmwrapper
    has created the file, and we don't want that race to leave /api/llm/*
    permanently empty."""
    global _llm_db_ro
    if _llm_db_ro is not None:
        return _llm_db_ro
    if not os.path.exists(LLM_DB_PATH):
        return None
    try:
        _llm_db_ro = await aiosqlite.connect(
            f"file:{LLM_DB_PATH}?mode=ro", uri=True
        )
        _llm_db_ro.row_factory = aiosqlite.Row
    except Exception as e:
        print(f"[llm-db-ro] open failed: {e}", flush=True)
        return None
    return _llm_db_ro


async def db_llm_recent(conn: aiosqlite.Connection, limit: int) -> list[dict]:
    async with conn.execute(
        "SELECT id, submitted_at, completed_at, model, endpoint, "
        "prompt_tokens, completion_tokens, total_tokens, latency_ms, "
        "http_status, status, error, streamed "
        "FROM llm_requests ORDER BY id DESC LIMIT ?",
        (limit,),
    ) as c:
        rows = await c.fetchall()
    return [dict(r) for r in rows]


async def db_llm_stats(conn: aiosqlite.Connection, since: float) -> dict:
    async with conn.execute(
        "SELECT COUNT(*) AS n, "
        "SUM(CASE WHEN status='ok' THEN 1 ELSE 0 END) AS ok_n, "
        "SUM(CASE WHEN status NOT IN ('ok','client_abort') THEN 1 ELSE 0 END) AS err_n, "
        "SUM(prompt_tokens) AS pt, SUM(completion_tokens) AS ct, SUM(total_tokens) AS tt, "
        "AVG(latency_ms) AS avg_latency_ms "
        "FROM llm_requests WHERE submitted_at >= ?",
        (since,),
    ) as c:
        row = await c.fetchone()
    return dict(row) if row else {}


# ── App lifecycle ─────────────────────────────────────────────────────────────

@asynccontextmanager
async def lifespan(app: FastAPI):
    global _db, _llm_db, _llm_db_ro
    if WRAPPER_ROLE == "llm":
        # LLM proxy mode: only need llmserver.db RW. No OCR worker, no resume.
        os.makedirs(os.path.dirname(LLM_DB_PATH), exist_ok=True)
        _llm_db = await aiosqlite.connect(LLM_DB_PATH)
        _llm_db.row_factory = aiosqlite.Row
        await db_llm_init()
        print(f"[lifespan] role=llm, llm_db={LLM_DB_PATH}, upstream={LLM_UPSTREAM}", flush=True)
        yield
        await _llm_db.close()
        return

    # OCR mode (default): full OCR pipeline + read-only LLM DB for dashboard.
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    os.makedirs(PDF_DIR, exist_ok=True)
    _db = await aiosqlite.connect(DB_PATH)
    _db.row_factory = aiosqlite.Row
    await db_init()
    # Figure-split job tables + old-result cleanup (wrapper 0.3.0, P02).
    figures.configure(lambda: _db, PDF_DIR)
    await figures.db_init(_db)
    await review.db_init(_db)  # OCR review verdict cache (0.3.24, P03)
    os.makedirs(review.REVIEW_DIR, exist_ok=True)
    review_task = asyncio.create_task(review.cleanup_loop())
    try:
        swept = await figures.cleanup(_db)
        if swept["jobs"] or swept["workspaces"]:
            print(f"[figures] cleanup: {swept}", flush=True)
    except Exception as e:
        print(f"[figures] cleanup failed: {e}", flush=True)
    # Fit the slot cap to the backends that are up before resumed pages start.
    try:
        _sched.total = _target_concurrency((await _refresh_probe_cache())["ocr_alive"])
    except Exception as e:
        print(f"[concurrency] startup probe failed: {e}", flush=True)
    print(f"[concurrency] start at {_sched.total} (max {CONCURRENCY})", flush=True)
    conc_task = asyncio.create_task(_concurrency_loop())
    await _resume_processing_jobs()
    # Best-effort RO open of llmserver.db. Missing file just means the llm
    # wrapper hasn't run yet — /api/llm/* will report empty stats.
    if os.path.exists(LLM_DB_PATH):
        try:
            _llm_db_ro = await aiosqlite.connect(
                f"file:{LLM_DB_PATH}?mode=ro", uri=True
            )
            _llm_db_ro.row_factory = aiosqlite.Row
        except Exception as e:
            print(f"[lifespan] llm_db RO open failed: {e}", flush=True)
            _llm_db_ro = None
    yield
    conc_task.cancel()
    review_task.cancel()
    await _db.close()
    if _metrics_db is not None:
        await _metrics_db.close()
    if _llm_db_ro is not None:
        await _llm_db_ro.close()


app = FastAPI(lifespan=lifespan)


@app.middleware("http")
async def _no_store_api(request, call_next):
    response = await call_next(request)
    if request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    return response


if WRAPPER_ROLE == "ocr":
    # /tasks/review (OCR review, 0.3.24) before figures' generic /tasks/{kind}.
    app.include_router(review.router)
    # /pdfs, /tasks/* (= /figures/*), /api/tasks, /internal/tasks/* — task jobs
    # executed by the host worker (scripts/figures_worker.py). See figures.py.
    app.include_router(figures.router)

app.mount(
    "/static",
    StaticFiles(directory=os.path.join(os.path.dirname(__file__), "static")),
    name="static",
)

_DASHBOARD = open(os.path.join(os.path.dirname(__file__), "dashboard.html")).read()
_STATUS_PAGE = open(os.path.join(os.path.dirname(__file__), "status.html")).read()
_METRICS_PAGE = open(os.path.join(os.path.dirname(__file__), "metrics.html")).read()

LLM_URL = os.getenv("LLM_URL", "")  # optional override; falls back to VLLM_URL/llm/


# ── Host metrics (collected externally by scripts/metrics_collector.py) ───────

_RANGE_MAP = {
    "5m": 300, "15m": 900, "30m": 1800,
    "1h": 3600, "3h": 10800, "6h": 21600, "12h": 43200,
    "24h": 86400, "1d": 86400,
    "3d": 259200, "7d": 604800, "30d": 2592000,
}
_STEP_LADDER = [60, 120, 300, 600, 900, 1800, 3600, 7200, 14400, 21600, 43200, 86400]
_METRIC_COLS = [
    "load1", "load5", "load15", "mem_used_mb", "mem_total_mb",
    "gpu0_util", "gpu0_temp", "gpu0_mem_used_mb", "gpu0_mem_total_mb",
    "gpu1_util", "gpu1_temp", "gpu1_mem_used_mb", "gpu1_mem_total_mb",
]


def _auto_step(span_secs: int, target_points: int = 360) -> int:
    raw = max(60, span_secs // max(target_points, 1))
    for s in _STEP_LADDER:
        if raw <= s:
            return s
    return _STEP_LADDER[-1]


_METRICS_SCHEMA = """
CREATE TABLE IF NOT EXISTS metrics (
    ts               INTEGER PRIMARY KEY,
    load1            REAL,
    load5            REAL,
    load15           REAL,
    mem_used_mb      INTEGER,
    mem_total_mb     INTEGER,
    gpu0_util        REAL,
    gpu0_temp        REAL,
    gpu0_mem_used_mb INTEGER,
    gpu0_mem_total_mb INTEGER,
    gpu1_util        REAL,
    gpu1_temp        REAL,
    gpu1_mem_used_mb INTEGER,
    gpu1_mem_total_mb INTEGER
);
"""


_metrics_year: int | None = None   # UTC year of the rows in metrics.db
_metrics_src = "metrics"          # FROM clause for reads; spans last year's archive when attached


def _utc_year(ts: float) -> int:
    return time.gmtime(ts).tm_year


def _metrics_archive_path(year: int) -> str:
    base, ext = os.path.splitext(METRICS_DB_PATH)
    return f"{base}_{year}{ext}"           # /data/metrics_2026.db


async def _open_metrics_db() -> aiosqlite.Connection:
    global _metrics_year, _metrics_src
    conn = await aiosqlite.connect(METRICS_DB_PATH)
    conn.row_factory = aiosqlite.Row
    await conn.execute("PRAGMA journal_mode=WAL")
    await conn.execute("PRAGMA busy_timeout=5000")
    await conn.executescript(_METRICS_SCHEMA)
    async with conn.execute("SELECT MIN(ts) FROM metrics") as c:
        first = (await c.fetchone())[0]
    _metrics_year = _utc_year(first) if first else None
    # Attach the previous year's archive read-only so ranges that cross 1 Jan
    # (and range=all) still see last December.
    _metrics_src = "metrics"
    prev = _metrics_archive_path((_metrics_year or _utc_year(time.time())) - 1)
    if os.path.exists(prev):
        await conn.execute("ATTACH DATABASE ? AS prev", (f"file:{prev}?mode=ro",))
        _metrics_src = "(SELECT * FROM metrics UNION ALL SELECT * FROM prev.metrics)"
    return conn


async def _get_metrics_db() -> aiosqlite.Connection:
    """Lazy-open metrics.db read-write. The wrapper is its only user (0.3.14):
    the host collector POSTs rows to /internal/metrics instead of opening the
    file, so host processes never touch a DB a container has open."""
    global _metrics_db
    if _metrics_db is not None:
        return _metrics_db
    async with _metrics_db_lock:
        if _metrics_db is None:
            _metrics_db = await _open_metrics_db()
    return _metrics_db


async def _rotate_metrics_db(new_year: int) -> None:
    """New UTC year: keep last year's rows as metrics_YYYY.db and start an
    empty metrics.db. Called with _metrics_db_lock held."""
    global _metrics_db
    old_year = _metrics_year
    await _metrics_db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    await _metrics_db.close()
    _metrics_db = None
    dest = _metrics_archive_path(old_year)
    if os.path.exists(dest):               # never overwrite an archive
        dest = f"{dest}.{int(time.time())}"
    os.replace(METRICS_DB_PATH, dest)
    for sfx in ("-wal", "-shm"):
        try:
            os.remove(METRICS_DB_PATH + sfx)
        except FileNotFoundError:
            pass
    print(f"[metrics] new year {new_year}: archived {old_year} → {dest}", flush=True)
    _metrics_db = await _open_metrics_db()


if WRAPPER_ROLE == "ocr":

    @app.post("/internal/metrics")
    async def internal_metrics(request: Request):
        """One row from scripts/metrics_collector.py (host, every minute).
        nginx limits /internal/ to loopback + the compose network."""
        try:
            row = await request.json()
            vals = [int(row["ts"])]
            for col in _METRIC_COLS:
                v = row.get(col)
                vals.append(None if v is None else float(v))
        except (ValueError, TypeError, KeyError, json.JSONDecodeError) as e:
            raise HTTPException(status_code=400, detail=f"bad metrics row: {e}")
        global _metrics_year
        await _get_metrics_db()
        year = _utc_year(vals[0])
        cols = ["ts", *_METRIC_COLS]
        async with _metrics_db_lock:
            if _metrics_year is not None and year > _metrics_year:
                await _rotate_metrics_db(year)
            await _metrics_db.execute(
                f"INSERT OR REPLACE INTO metrics ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})",
                vals,
            )
            await _metrics_db.commit()
            if _metrics_year is None:
                _metrics_year = year
        return {"ok": True, "ts": vals[0]}


@app.get("/api/metrics")
async def api_metrics(
    range_: str = Query("1h", alias="range"),
    step: int | None = None,
):
    now = int(time.time())
    range_secs = _RANGE_MAP.get(range_)
    if range_ == "all":
        range_secs = None
    mdb = await _get_metrics_db()

    if range_secs is None:
        frm = now - 3600
        if mdb:
            async with mdb.execute(f"SELECT MIN(ts) AS m FROM {_metrics_src}") as c:
                row = await c.fetchone()
            if row and row["m"]:
                frm = int(row["m"])
    else:
        frm = now - range_secs

    if step is None or step < 60:
        step = _auto_step(now - frm)

    ts_grid = list(range(frm - frm % step, now + 1, step))

    series: dict[str, list] = {"ts": ts_grid}
    for col in _METRIC_COLS:
        series[col] = [None] * len(ts_grid)
    series["jobs_per_step"] = [0] * len(ts_grid)
    series["pages_per_step"] = [0] * len(ts_grid)
    series["step"] = step

    if mdb:
        avg_cols = ", ".join(f"AVG({c}) AS {c}" for c in _METRIC_COLS)
        sql = (
            f"SELECT (ts/?)*? AS bucket, {avg_cols} "
            f"FROM {_metrics_src} WHERE ts >= ? AND ts <= ? "
            "GROUP BY bucket ORDER BY bucket"
        )
        async with mdb.execute(sql, (step, step, frm, now)) as c:
            rows = await c.fetchall()
        by_bucket = {int(r["bucket"]): r for r in rows}
        for i, t in enumerate(ts_grid):
            r = by_bucket.get(t)
            if not r:
                continue
            for col in _METRIC_COLS:
                v = r[col]
                if v is None:
                    continue
                series[col][i] = round(v, 2) if isinstance(v, float) else v

    # jobs/step: count completions per bucket from ocrserver.db
    sql = (
        "SELECT (CAST(completed_at AS INTEGER)/?)*? AS bucket, COUNT(*) AS n "
        "FROM jobs WHERE completed_at >= ? AND completed_at <= ? "
        "AND status IN ('done','done_with_errors') "
        "GROUP BY bucket"
    )
    async with _db.execute(sql, (step, step, frm, now)) as c:
        jrows = await c.fetchall()
    jobs_by_bucket = {int(r["bucket"]): int(r["n"]) for r in jrows}
    for i, t in enumerate(ts_grid):
        if t in jobs_by_bucket:
            series["jobs_per_step"][i] = jobs_by_bucket[t]

    # pages/step: count successful page completions per bucket
    sql = (
        "SELECT (CAST(completed_at AS INTEGER)/?)*? AS bucket, COUNT(*) AS n "
        "FROM pages WHERE completed_at >= ? AND completed_at <= ? "
        "AND status='ok' "
        "GROUP BY bucket"
    )
    async with _db.execute(sql, (step, step, frm, now)) as c:
        prows = await c.fetchall()
    pages_by_bucket = {int(r["bucket"]): int(r["n"]) for r in prows}
    for i, t in enumerate(ts_grid):
        if t in pages_by_bucket:
            series["pages_per_step"][i] = pages_by_bucket[t]

    return {
        "from": frm, "to": now, "step": step,
        "range": range_,
        "available": mdb is not None,
        "series": series,
    }


# ── Routes ────────────────────────────────────────────────────────────────────

@app.get("/", response_class=HTMLResponse)
async def dashboard():
    return _DASHBOARD


@app.get("/status", response_class=HTMLResponse)
async def status_page():
    return _STATUS_PAGE


@app.get("/metrics", response_class=HTMLResponse)
async def metrics_page():
    return _METRICS_PAGE


async def _probe_url(client: httpx.AsyncClient, url: str) -> dict:
    try:
        r = await client.get(url)
        return {"status": "ok" if r.status_code == 200 else "error",
                "http_status": r.status_code}
    except Exception as e:
        return {"status": "down", "error": str(e)}


# Cached snapshot of backend health, refreshed on demand at most every TTL seconds.
# Shared by /api/stats (hot polled) and /api/services (detail view) so we don't
# probe on every request.
_PROBE_TTL = 5.0
_probe_cache = {"at": 0.0, "ocr": {}, "ocr_alive": 0, "llm": None, "chandra": None}
_probe_lock = asyncio.Lock()

# compose images cache — read /srv/ocrserver/docker-compose.yml (mounted RO)
# to surface configured image tags per service on the status page.
_COMPOSE_TTL = 60.0
_compose_cache: dict = {"at": 0.0, "images": {}, "llm_model": None, "llm_gpus": 1}


def _parse_llm_gpus(llm_svc: dict, toks: list) -> int:
    """How many GPUs the llm service is configured for. Primary signal is the
    --tensor-parallel-size flag in its command; fallback is the count of
    reserved device_ids in its deploy block. Defaults to 1."""
    for i, t in enumerate(toks):
        if not isinstance(t, str):
            continue
        if t in ("--tensor-parallel-size", "-tp") and i + 1 < len(toks):
            try:
                return max(1, int(toks[i + 1]))
            except (ValueError, TypeError):
                pass
        if t.startswith("--tensor-parallel-size="):
            try:
                return max(1, int(t.split("=", 1)[1]))
            except (ValueError, TypeError):
                pass
    try:
        devices = ((llm_svc.get("deploy") or {}).get("resources") or {}) \
            .get("reservations", {}).get("devices") or []
        n = sum(len(d.get("device_ids") or []) for d in devices)
        if n:
            return n
    except (AttributeError, TypeError):
        pass
    return 1


def _refresh_compose_cache() -> dict:
    """Parse compose once per TTL: per-service image tags + the llm service's
    configured model (first non-flag token of its command) + its GPU count."""
    if time.time() - _compose_cache["at"] < _COMPOSE_TTL:
        return _compose_cache
    images: dict[str, str] = {}
    llm_model = None
    llm_gpus = 1
    try:
        with open(COMPOSE_PATH) as f:
            data = yaml.safe_load(f) or {}
        services = data.get("services") or {}
        for name, svc in services.items():
            img = svc.get("image")
            if img:
                images[name] = img
        llm_svc = services.get("llm") or {}
        cmd = llm_svc.get("command")
        toks = cmd.split() if isinstance(cmd, str) else (cmd or [])
        for t in toks:
            if isinstance(t, str) and t and not t.startswith("-"):
                llm_model = t
                break
        if llm_model and llm_model.endswith(".gguf"):  # llama.cpp -m path → model name (devlog 063)
            llm_model = _gguf_model_name(llm_model)
        llm_gpus = _parse_llm_gpus(llm_svc, toks)
    except Exception:
        pass
    _compose_cache.update(at=time.time(), images=images,
                          llm_model=llm_model, llm_gpus=llm_gpus)
    return _compose_cache


def _read_compose_images() -> dict[str, str]:
    return _refresh_compose_cache()["images"]


def _read_compose_llm_model() -> str | None:
    return _refresh_compose_cache()["llm_model"]


def _read_compose_llm_gpus() -> int:
    return _refresh_compose_cache()["llm_gpus"]


_local_down_streak = 0


async def _refresh_probe_cache() -> dict:
    global _local_down_streak
    if time.time() - _probe_cache["at"] < _PROBE_TTL:
        return _probe_cache
    async with _probe_lock:
        if time.time() - _probe_cache["at"] < _PROBE_TTL:
            return _probe_cache
        llm_base = LLM_URL.rstrip("/") if LLM_URL else f"{VLLM_URL.rstrip('/')}/llm"
        chandra_url = f"{VLLM_URL.rstrip('/')}/health"
        llm_url = f"{llm_base}/health"
        async with httpx.AsyncClient(timeout=2) as client:
            chandra_res = await _probe_url(client, chandra_url)
            llm_res = await _probe_url(client, llm_url)
            ocr_results = {}
            alive = 0
            for name in OCR_BACKENDS:
                res = await _probe_url(client, f"http://{name}:{OCR_BACKEND_PORT}/health")
                ocr_results[name] = res
                if res["status"] == "ok":
                    alive += 1
            for b in _sched.remotes:
                was, b.healthy = b.healthy, (await _probe_url(client, f"{b.url}/health"))["status"] == "ok"
                if was != b.healthy:
                    print(f"[backends] {b.name} {'up' if b.healthy else 'down'}", flush=True)
            # like the cap: one slow /health under load must not send every page to the remotes
            _local_down_streak = 0 if alive else _local_down_streak + 1
            _sched.local.healthy = _local_down_streak < CONC_DOWN_STREAK
        _probe_cache.update(at=time.time(), ocr=ocr_results, ocr_alive=alive,
                            llm=llm_res, chandra=chandra_res,
                            chandra_url=chandra_url, llm_url=llm_url)
    return _probe_cache


def _mode_from_probes(cache: dict, llm_gpus: int = 1) -> str:
    """Operational mode label inferred from which services are alive. llm_gpus
    (from compose) distinguishes single-GPU LLM-only ('llm') from a 2-GPU
    tensor-parallel LLM occupying both GPUs ('llmx2')."""
    n = cache["ocr_alive"]
    llm_ok = bool(cache["llm"] and cache["llm"]["status"] == "ok")
    if n == 0:
        if not llm_ok:
            return "down"
        return "llmx2" if llm_gpus >= 2 else "llm"
    ocr_part = "ocr" if (n == 1 and llm_ok) else f"{n}ocr"
    return f"llm+{ocr_part}" if llm_ok else ocr_part


def _target_concurrency(alive: int) -> int:
    """Slot cap for `alive` chandra backends. With none alive keep one
    backend's worth, so pages go on to their retry path (a backend may be
    seconds from healthy) instead of piling up behind a zero cap."""
    return max(1, min(CONCURRENCY, max(1, alive) * OCR_PER_BACKEND_CONCURRENCY))


_conc_low_streak = 0


async def _apply_concurrency(alive: int) -> None:
    """One step of the cap follower: raise at once, lower after
    CONC_DOWN_STREAK consecutive lower readings."""
    global _conc_low_streak
    want = _target_concurrency(alive)
    if want > _sched.total:
        _conc_low_streak = 0
    elif want < _sched.total:
        _conc_low_streak += 1
        if _conc_low_streak < CONC_DOWN_STREAK:
            return
        _conc_low_streak = 0
    else:
        _conc_low_streak = 0
        return
    print(f"[concurrency] {_sched.total} -> {want} (alive backends {alive})", flush=True)
    await _sched.set_total(want)


async def _concurrency_loop() -> None:
    while True:
        try:
            cache = await _refresh_probe_cache()
            await _apply_concurrency(cache["ocr_alive"])
            if _sched.remotes:
                await _sched.recheck()
        except asyncio.CancelledError:
            raise
        except Exception as e:
            print(f"[concurrency] probe failed: {e}", flush=True)
        await asyncio.sleep(CONC_PROBE_INTERVAL_S)


@app.get("/api/services")
async def api_services(
    client_id: str | None = Query(None),
    x_client_id: str | None = Header(None),
):
    cache = await _refresh_probe_cache()
    cid_given = client_id is not None or x_client_id is not None
    cid = client_id if client_id is not None else x_client_id
    return {
        "chandra": cache["chandra"],
        "llm": cache["llm"],
        "ocr_backends": {
            "alive": cache["ocr_alive"],
            "total": len(OCR_BACKENDS),
            "per_backend_concurrency": OCR_PER_BACKEND_CONCURRENCY,
            **_concurrency_fields(cache, cid, cid_given),
            "per_backend": cache["ocr"],
            "remote": {b.name: b.status() for b in _sched.remotes},
        },
        "scheduler": _sched.snapshot(),
        "_meta": {
            "chandra_url": cache.get("chandra_url"),
            "llm_url": cache.get("llm_url"),
            "concurrency": _sched.capacity(),
            "concurrency_max": CONCURRENCY + sum(b.slots for b in _sched.remotes),
            "mode": _mode_from_probes(cache, _read_compose_llm_gpus()),
            "probe_age_s": round(time.time() - cache["at"], 1),
            "uptime_s": int(time.time() - _start_time),
            "images": _read_compose_images(),
            "llm_model": _read_compose_llm_model(),
            "llm_gpus": _read_compose_llm_gpus(),
        },
    }


@app.get("/api/jobs")
async def api_jobs(
    page: int = Query(1, ge=1),
    per_page: int = Query(25, ge=1, le=200),
    client_id: str | None = Query(None),
):
    offset = (page - 1) * per_page
    rows, total = await db_page_jobs(client_id, per_page, offset)
    # Overlay in-memory state for queued/processing jobs so progress feels live.
    items = []
    for j in rows:
        jid = j["job_id"]
        if jid in _jobs and _jobs[jid]["status"] in ("queued", "processing"):
            items.append({k: v for k, v in _jobs[jid].items() if k != "pages"})
        else:
            items.append(j)
    return {
        "items": items,
        "total": total,
        "page": page,
        "per_page": per_page,
        "pages": (total + per_page - 1) // per_page if total else 0,
    }


@app.get("/api/stats")
async def api_stats(
    client_id: str | None = Query(None),
    x_client_id: str | None = Header(None),
):
    cid_given = client_id is not None or x_client_id is not None
    cid = client_id if client_id is not None else x_client_id
    jobs = await db_list_jobs()
    counts: dict[str, int] = {
        "total": len(jobs), "queued": 0, "processing": 0,
        "done": 0, "done_with_errors": 0, "failed": 0,
    }
    for j in jobs:
        s = j["status"]
        if s in counts:
            counts[s] += 1
    cache = await _refresh_probe_cache()
    return {
        "counts": counts,
        "ocr_backends_alive": cache["ocr_alive"],
        "ocr_backends_total": len(OCR_BACKENDS),
        **_concurrency_fields(cache, cid, cid_given),
        "mode": _mode_from_probes(cache, _read_compose_llm_gpus()),
        "uptime_s": int(time.time() - _start_time),
        "concurrency": _sched.capacity(),
        "concurrency_max": CONCURRENCY + sum(b.slots for b in _sched.remotes),
        "vllm_url": VLLM_URL,
    }


@app.post("/api/mode")
async def api_mode(
    payload: dict,
    x_mode_token: str | None = Header(None, alias="X-Mode-Token"),
):
    """Request a host-side mode switch (ocr | llm). The host's systemd path
    unit watches MODE_REQUEST_PATH and runs mode-{ocr,llm}.sh, which call
    POST /api/mode/done when they finish (also when they refuse). /ocr
    submits get 503 until then. The wrapper itself is not recreated."""
    global _mode_switching, _mode_switching_at
    if not MODE_TOKEN:
        raise HTTPException(status_code=503, detail="mode switching disabled (no MODE_TOKEN)")
    if x_mode_token != MODE_TOKEN:
        raise HTTPException(status_code=403, detail="invalid token")
    mode = (payload or {}).get("mode")
    if mode not in ("ocr", "llm"):
        raise HTTPException(status_code=400, detail="mode must be 'ocr' or 'llm'")
    os.makedirs(os.path.dirname(MODE_REQUEST_PATH), exist_ok=True)
    with open(MODE_REQUEST_PATH, "w") as f:
        f.write(f"{mode}\n")
    _mode_switching = True
    _mode_switching_at = time.time()
    return {"requested": mode, "switching": True}


def _check_mode_token(token: str | None) -> None:
    if not MODE_TOKEN:
        raise HTTPException(status_code=503, detail="mode switching disabled (no MODE_TOKEN)")
    if token != MODE_TOKEN:
        raise HTTPException(status_code=403, detail="invalid token")


@app.post("/api/mode/done")
async def api_mode_done(x_mode_token: str | None = Header(None, alias="X-Mode-Token")):
    """Called by mode-*.sh at the end of a switch: reopen /ocr and re-probe
    the backends now, so the slot cap follows the new shape right away."""
    global _mode_switching
    _check_mode_token(x_mode_token)
    was = _mode_switching
    _mode_switching = False
    _probe_cache["at"] = 0.0
    cache = await _refresh_probe_cache()
    want = _target_concurrency(cache["ocr_alive"])
    if want != _sched.total:  # the script waited for health already — no streak
        print(f"[concurrency] {_sched.total} -> {want} (mode done, alive {cache['ocr_alive']})", flush=True)
        await _sched.set_total(want)
    return {"switching": False, "was_switching": was,
            "ocr_alive": cache["ocr_alive"], "concurrency": _sched.total}


def _mode_switch_active() -> bool:
    global _mode_switching
    if _mode_switching and time.time() - _mode_switching_at > MODE_SWITCH_TIMEOUT_S:
        print("[mode] switch flag timed out — reopening /ocr", flush=True)
        _mode_switching = False
    return _mode_switching


@app.get("/api/mode")
async def api_mode_status():
    return {
        "enabled": bool(MODE_TOKEN),
        "switching": _mode_switch_active(),
    }


@app.post("/ocr")
async def submit(
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    client_id: str | None = Form(None),
    total_pages: int | None = Form(None),
    force: bool = Form(False),
    x_client_id: str | None = Header(None),
):
    if _mode_switch_active():
        raise HTTPException(status_code=503, detail="mode switch in progress, please retry shortly")
    if client_id is None:
        client_id = x_client_id
    pdf_bytes = await file.read()
    # Move sync CPU/IO out of the event loop — for a 500MB PDF the hash
    # (~1-2s), the optional PDF parse (~1-2s), and the disk write (~2-5s)
    # otherwise serialize the loop and freeze the dashboard during upload.
    file_hash = await asyncio.to_thread(
        lambda: hashlib.sha256(pdf_bytes).hexdigest())

    # Trust the client's page-count hint when provided so it can size its
    # in-flight queue from the first poll (PaperMeister sends this). When
    # absent, parse the PDF here. Either way, _run() later overwrites the
    # value with what _render_pdf() actually sees, so a wrong hint self-
    # heals within seconds.
    if total_pages is None or total_pages <= 0:
        def _count_pages(b: bytes) -> int:
            try:
                return _pdf_page_count(b)
            except Exception:
                return 0
        total_pages = await asyncio.to_thread(_count_pages, pdf_bytes)

    pdf_path = os.path.join(PDF_DIR, f"{file_hash}.pdf")
    if not os.path.exists(pdf_path):
        def _write(path: str, data: bytes) -> None:
            with open(path, "wb") as f:
                f.write(data)
        await asyncio.to_thread(_write, pdf_path, pdf_bytes)

    # force=true: skip dedup completely and re-OCR the file under a fresh
    # job_id. Use case: a previous result has blank/whitespace-only pages
    # that the client wants regenerated. Keeps the old job row (and its
    # markdown) untouched — newer job wins subsequent dedup lookups.
    existing = None if force else (
        await db_find_existing_by_hash(file_hash, client_id) or
        await db_find_done_by_filename(file.filename, total_pages, file_hash, client_id)
    )
    if existing:
        return {
            "job_id": existing["job_id"],
            "cached": True,
            "in_progress": existing.get("status") != "done",
            "total_pages": existing.get("total_pages", 0),
        }

    job_id = str(uuid.uuid4())
    now = time.time()
    _jobs[job_id] = {
        "job_id": job_id,
        "filename": file.filename,
        "file_hash": file_hash,
        "client_id": client_id,
        "status": "queued",
        "submitted_at": now,
        "total_pages": total_pages,
        "done_pages": 0,
        "failed_pages": 0,
        "pages": [],
    }
    await db_create_job(job_id, file.filename, file_hash, client_id, now)
    if total_pages:
        await db_update_job(job_id, total_pages=total_pages)
    background_tasks.add_task(_run, job_id, pdf_bytes)
    return {"job_id": job_id, "cached": False, "forced": force, "total_pages": total_pages}


@app.get("/ocr")
async def list_jobs(client_id: str | None = Query(None)):
    db_jobs = await db_list_jobs(client_id=client_id)
    result = []
    for j in db_jobs:
        jid = j["job_id"]
        if jid in _jobs and _jobs[jid]["status"] in ("queued", "processing"):
            result.append({k: v for k, v in _jobs[jid].items() if k != "pages"})
        else:
            result.append(j)
    return result


@app.get("/ocr/{job_id}")
async def get_job(job_id: str):
    if job_id in _jobs:
        return _jobs[job_id]
    job = await db_get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="job not found")
    return job


@app.get("/health")
async def health():
    return {}


# 형제 repo 들과 같은 계약의 상태 확인 (`/healthz`, devdocs guides/web/operations.md).
# 공개 `/health` 는 nginx 가 vLLM(chandra) 으로 보내는 이름이라 바꾸지 않는다 — PaperMeister 등
# 클라이언트가 OCR 백엔드 확인용으로 쓴다. `/healthz` 는 wrapper 자신(버전·DB)을 본다.
#   ok        200 — 정상
#   degraded  200 — DB 옆에 INTEGRITY_FAIL 표식(백업 무결성 검사가 손상을 발견). 서빙은 되고 있다.
#   unhealthy 503 — DB 연결/쿼리 실패
HEALTH_SENTINEL = "INTEGRITY_FAIL"


@app.get("/healthz")
async def healthz():
    body = {"status": "ok", "version": VERSION, "role": WRAPPER_ROLE}
    conn, db_path = (_llm_db, LLM_DB_PATH) if WRAPPER_ROLE == "llm" else (_db, DB_PATH)
    try:
        if conn is None:
            raise RuntimeError("DB not open")
        if WRAPPER_ROLE == "llm":
            async with conn.execute("SELECT COUNT(*) FROM llm_requests") as cur:
                body["llm_requests"] = (await cur.fetchone())[0]
        else:
            async with conn.execute("SELECT COUNT(*) FROM jobs") as cur:
                body["jobs"] = (await cur.fetchone())[0]
            async with conn.execute("SELECT status, COUNT(*) FROM figure_items GROUP BY status") as cur:
                body["figure_items"] = {r[0]: r[1] for r in await cur.fetchall()}
            paused = await figures.pause_summary()
            if paused:  # figures/review worker paused (0.3.32) — serving goes on, so status stays
                body["figures_worker_paused"] = paused
    except Exception as e:
        body.update(status="unhealthy", error=str(e))
        return Response(json.dumps(body, ensure_ascii=False), status_code=503, media_type="application/json")
    sentinel = os.path.join(os.path.dirname(db_path), HEALTH_SENTINEL)
    if os.path.exists(sentinel):
        try:
            with open(sentinel, encoding="utf-8") as f:
                reason = f.readline().strip()
        except OSError:
            reason = ""
        body.update(status="degraded", integrity=reason or "INTEGRITY_FAIL present")
    return body


# ── LLM read API (role=ocr, reads llmserver.db RO) ────────────────────────────

if WRAPPER_ROLE == "ocr":

    @app.get("/api/llm/recent")
    async def api_llm_recent(limit: int = Query(20, ge=1, le=200)):
        conn = await _get_llm_db_ro()
        if conn is None:
            return {"items": [], "available": False}
        items = await db_llm_recent(conn, limit)
        return {"items": items, "available": True}

    @app.get("/api/llm/stats")
    async def api_llm_stats(range_: str = Query("24h", alias="range")):
        conn = await _get_llm_db_ro()
        if conn is None:
            return {"available": False, "range": range_, "counts": {}, "tokens": {}}
        span = _RANGE_MAP.get(range_, 86400)
        since = time.time() - span
        s = await db_llm_stats(conn, since)
        n = s.get("n") or 0
        ok_n = s.get("ok_n") or 0
        err_n = s.get("err_n") or 0
        return {
            "available": True,
            "range": range_,
            "since": since,
            "counts": {
                "total": n,
                "ok": ok_n,
                "error": err_n,
                "error_rate": (err_n / n) if n else 0.0,
            },
            "tokens": {
                "prompt": s.get("pt") or 0,
                "completion": s.get("ct") or 0,
                "total": s.get("tt") or 0,
            },
            "avg_latency_ms": int(s.get("avg_latency_ms") or 0),
        }


# ── LLM proxy (role=llm) ──────────────────────────────────────────────────────
# Forwards /v1/* to LLM_UPSTREAM and logs each request to llm_requests. SSE
# streams are passed through line-by-line while content/usage is accumulated
# in the background for the final DB row.

def _extract_completion_text(resp_json: dict) -> str:
    """Best-effort: chat/completions → choices[0].message.content,
    legacy completions → choices[0].text, else empty."""
    choices = resp_json.get("choices") or []
    if not choices:
        return ""
    c0 = choices[0]
    msg = c0.get("message") or {}
    if isinstance(msg.get("content"), str):
        return msg["content"]
    if isinstance(c0.get("text"), str):
        return c0["text"]
    return ""


def _log_llm_safe(coro_kwargs: dict) -> None:
    """Schedule a DB insert without awaiting — used from streaming generators
    where awaiting in a finally-block during client-disconnect can race with
    the event loop shutdown path."""
    async def _go():
        try:
            await db_llm_insert(**coro_kwargs)
        except Exception as e:
            print(f"[llm-log] insert failed: {e}", flush=True)
    asyncio.create_task(_go())


_llm_model_cache: dict = {"name": None, "at": 0.0}
_LLM_MODEL_TTL = 300.0
LLM_REPORT_MODEL = os.getenv("LLM_REPORT_MODEL", "1") == "1"


def _gguf_model_name(path: str) -> str | None:
    """'/models/Qwen4-35B-A3B-Q4_K_M-00001-of-00003.gguf' -> 'Qwen4-35B-A3B-Q4_K_M'."""
    if not isinstance(path, str) or not path:
        return None
    name = os.path.basename(path)
    if name.endswith(".gguf"):
        name = name[:-5]
    return re.sub(r"-\d{5}-of-\d{5}$", "", name) or None


async def _llm_model_name() -> str | None:
    """The model the llm backend actually serves, from llama-server GET /props (model_path),
    cached for 5 min. None when unknown (e.g. a vLLM backend without /props) — then the
    response's own model field is left as it is."""
    if not LLM_REPORT_MODEL:
        return None
    now = time.time()
    if now - _llm_model_cache["at"] < _LLM_MODEL_TTL:
        return _llm_model_cache["name"]
    name = _llm_model_cache["name"]
    try:
        async with httpx.AsyncClient(timeout=3) as client:
            r = await client.get(f"{LLM_UPSTREAM.rstrip('/')}/props")
        if r.is_success:
            name = _gguf_model_name((r.json() or {}).get("model_path")) or name
    except Exception:
        pass
    _llm_model_cache.update(name=name, at=now)
    return name


if WRAPPER_ROLE == "llm":

    @app.api_route("/v1/{path:path}", methods=["GET", "POST"])
    async def llm_proxy(path: str, request: Request):
        upstream_url = f"{LLM_UPSTREAM.rstrip('/')}/v1/{path}"
        endpoint = f"/v1/{path}"
        client_ip = request.client.host if request.client else ""
        client_id = request.headers.get("x-client-id")
        method = request.method

        # GET (e.g. /v1/models): simple passthrough, not logged.
        if method == "GET":
            async with httpx.AsyncClient(timeout=30) as client:
                try:
                    r = await client.get(upstream_url, params=request.query_params)
                except Exception as e:
                    raise HTTPException(status_code=502, detail=f"upstream: {e}")
            return Response(
                content=r.content, status_code=r.status_code,
                media_type=r.headers.get("Content-Type", "application/json"),
            )

        # POST: read body, decide streaming, forward.
        body = await request.body()
        try:
            req_obj = json.loads(body) if body else {}
        except Exception:
            req_obj = {}
        model = req_obj.get("model") if isinstance(req_obj, dict) else None
        stream = bool(isinstance(req_obj, dict) and req_obj.get("stream"))

        # Ask vLLM to include token usage in the final streamed chunk so we
        # can record prompt/completion_tokens even for streamed responses.
        if stream and isinstance(req_obj, dict) and "stream_options" not in req_obj:
            req_obj["stream_options"] = {"include_usage": True}
            body = json.dumps(req_obj).encode()

        # Grammar-constrain the known task prompts (refs / metadata / dedup). The logged
        # request_json is the body actually sent, so the added response_format shows there.
        if LLM_JSON_SCHEMA and path == "chat/completions" and llm_schemas.task_schema(req_obj):
            body = json.dumps(req_obj, ensure_ascii=False).encode()

        submitted_at = time.time()
        req_text = _strip_data_urls(body.decode("utf-8", errors="replace"))
        upstream_headers = {"Content-Type": "application/json"}
        # Like OpenAI's alias -> dated id, answer with the model actually served (the
        # request's "qwen" is an alias). The DB row records it too (request_json keeps the alias).
        served = await _llm_model_name()
        if served:
            model = served

        if not stream:
            # 128K slots: queue wait + long prefill can pass 10 min (devlog 067); nginx /llm/ is 1800s too
            async with httpx.AsyncClient(timeout=LLM_UPSTREAM_TIMEOUT) as client:
                try:
                    r = await client.post(upstream_url, content=body, headers=upstream_headers)
                except Exception as e:
                    await db_llm_insert(
                        submitted_at=submitted_at, completed_at=time.time(),
                        model=model, endpoint=endpoint, client_ip=client_ip, client_id=client_id,
                        request_json=req_text, response_text="",
                        prompt_tokens=None, completion_tokens=None, total_tokens=None,
                        latency_ms=int((time.time() - submitted_at) * 1000),
                        http_status=0, status="error", error=str(e), streamed=0,
                    )
                    raise HTTPException(status_code=502, detail=f"upstream: {e}")
            latency_ms = int((time.time() - submitted_at) * 1000)
            usage: dict = {}
            content = ""
            out_body = r.content
            try:
                resp_json = r.json()
                if isinstance(resp_json, dict):
                    usage = resp_json.get("usage") or {}
                    content = _extract_completion_text(resp_json)
                    if served and "model" in resp_json:
                        resp_json["model"] = served
                        out_body = json.dumps(resp_json, ensure_ascii=False).encode()
            except Exception:
                content = r.text
            await db_llm_insert(
                submitted_at=submitted_at, completed_at=time.time(),
                model=model, endpoint=endpoint, client_ip=client_ip, client_id=client_id,
                request_json=req_text, response_text=content,
                prompt_tokens=usage.get("prompt_tokens"),
                completion_tokens=usage.get("completion_tokens"),
                total_tokens=usage.get("total_tokens"),
                latency_ms=latency_ms, http_status=r.status_code,
                status="ok" if r.is_success else "error",
                error=None if r.is_success else r.text[:500],
                streamed=0,
            )
            return Response(
                content=out_body, status_code=r.status_code,
                media_type=r.headers.get("Content-Type", "application/json"),
            )

        # Streaming: tee SSE lines downstream while accumulating content + usage.
        async def gen():
            accumulated: list[str] = []
            usage: dict = {}
            upstream_status = 0
            error_msg: str | None = None
            ended_normally = False
            try:
                async with httpx.AsyncClient(timeout=None) as client:
                    async with client.stream(
                        "POST", upstream_url, content=body, headers=upstream_headers
                    ) as r:
                        upstream_status = r.status_code
                        if not r.is_success:
                            chunk = await r.aread()
                            yield chunk
                            return
                        async for line in r.aiter_lines():
                            # SSE: "data: {...}" lines separated by blank lines.
                            # aiter_lines() strips the trailing \n, so we add
                            # back \n + the SSE blank-line separator.
                            obj = None
                            if line.startswith("data: ") and line[6:].strip() != "[DONE]":
                                try:
                                    obj = json.loads(line[6:])
                                except Exception:
                                    obj = None
                            if served and isinstance(obj, dict) and "model" in obj:
                                obj["model"] = served
                                line = "data: " + json.dumps(obj, ensure_ascii=False)
                            yield (line + "\n").encode()
                            if isinstance(obj, dict):
                                if obj.get("usage"):
                                    usage = obj["usage"]
                                for choice in obj.get("choices") or []:
                                    delta = choice.get("delta") or {}
                                    if isinstance(delta.get("content"), str):
                                        accumulated.append(delta["content"])
                                    elif isinstance(choice.get("text"), str):
                                        accumulated.append(choice["text"])
                ended_normally = True
            except (asyncio.CancelledError, GeneratorExit):
                error_msg = "client_abort"
                raise
            except Exception as e:
                error_msg = f"{type(e).__name__}: {e}"
            finally:
                if error_msg == "client_abort":
                    status = "client_abort"
                elif error_msg:
                    status = "error"
                elif upstream_status and upstream_status >= 400:
                    status = "error"
                elif ended_normally:
                    status = "ok"
                else:
                    status = "error"
                _log_llm_safe(dict(
                    submitted_at=submitted_at, completed_at=time.time(),
                    model=model, endpoint=endpoint, client_ip=client_ip, client_id=client_id,
                    request_json=req_text,
                    response_text="".join(accumulated),
                    prompt_tokens=usage.get("prompt_tokens"),
                    completion_tokens=usage.get("completion_tokens"),
                    total_tokens=usage.get("total_tokens"),
                    latency_ms=int((time.time() - submitted_at) * 1000),
                    http_status=upstream_status, status=status,
                    error=error_msg, streamed=1,
                ))

        return StreamingResponse(gen(), media_type="text/event-stream")


# ── Background processing ─────────────────────────────────────────────────────

def _pdf_page_count(pdf_bytes: bytes) -> int:
    """Open the PDF just long enough to read page count. Cheap (~ms even for
    big PDFs) but still wrapped in to_thread when called so we don't pay even
    that on the event loop."""
    with _pdf_lock:
        doc = pdfium.PdfDocument(pdf_bytes)
        try:
            return len(doc)
        finally:
            doc.close()


def _render_one_page(pdf_bytes: bytes, page_num: int) -> str:
    """Render a single page to base64-JPEG. Called from inside _ocr_page so
    render concurrency naturally caps at the OCR scheduler (CONCURRENCY) —
    no separate render burst, no need for a render-only semaphore."""
    with _pdf_lock:
        doc = pdfium.PdfDocument(pdf_bytes)
        try:
            page = doc[page_num]
            long_pt = max(page.get_size())
            dpi = min(DPI, MAX_PAGE_PX * 72 / long_pt) if long_pt > 0 else DPI
            im = page.render(scale=dpi / 72).to_pil().convert("RGB")
            buf = io.BytesIO()
            # quality 95 = PyMuPDF tobytes("jpeg")'s default, what chandra saw before 0.3.17
            im.save(buf, format="JPEG", quality=95)
            return base64.b64encode(buf.getvalue()).decode()
        finally:
            doc.close()


async def _run(job_id: str, pdf_bytes: bytes, skip_pages: set[int] | None = None) -> None:
    """Process all pages of a PDF. If skip_pages is given, those page indices
    are not re-submitted (used by lifespan resume). Rendering happens inside
    each _ocr_page worker so it's paced by the OCR scheduler — the event loop
    stays responsive even for 1000+ page books."""
    skip_pages = skip_pages or set()
    job = _jobs[job_id]
    try:
        n = await asyncio.to_thread(_pdf_page_count, pdf_bytes)
    except Exception as e:
        msg = f"failed to open PDF: {e}"
        job.update(status="failed", error=msg)
        await db_update_job(job_id, status="failed", error=msg, completed_at=time.time())
        return

    if not skip_pages:
        # fresh job: initialize page array & total_pages in DB
        job.update(total_pages=n, status="processing", pages=[None] * n)
        await db_update_job(job_id, status="processing", total_pages=n)

    todo = [i for i in range(n) if i not in skip_pages]
    async with httpx.AsyncClient(timeout=3000) as client:
        await asyncio.gather(*[_ocr_page(job, i, pdf_bytes, client) for i in todo])

    completed_at = time.time()
    status = "done" if job["failed_pages"] == 0 else "done_with_errors"
    job["status"] = status
    await db_update_job(
        job_id, status=status,
        done_pages=job["done_pages"], failed_pages=job["failed_pages"],
        completed_at=completed_at,
    )


async def _resume_processing_jobs() -> None:
    """On wrapper startup, re-spawn _run for any DB row stuck in 'processing'.
    Pages already marked 'ok' are skipped; failed/missing pages are re-rendered."""
    async with _db.execute(
        "SELECT job_id, filename, file_hash, client_id, total_pages, submitted_at, "
        "resume_count FROM jobs WHERE status='processing'"
    ) as c:
        rows = [dict(r) for r in await c.fetchall()]

    for row in rows:
        jid = row["job_id"]
        fh = row["file_hash"]
        if not fh:
            await db_update_job(jid, status="failed",
                                error="resume failed: no file_hash",
                                completed_at=time.time())
            continue
        path = os.path.join(PDF_DIR, f"{fh}.pdf")
        if not os.path.exists(path):
            await db_update_job(jid, status="failed",
                                error=f"resume failed: missing {path}",
                                completed_at=time.time())
            continue
        attempts = row.get("resume_count") or 0
        if attempts >= RESUME_MAX_ATTEMPTS:
            msg = (f"resume aborted: wrapper restarted {attempts}x while this job was "
                   f"processing (crash-loop guard, OCR_RESUME_MAX_ATTEMPTS={RESUME_MAX_ATTEMPTS})")
            await db_update_job(jid, status="failed", error=msg, completed_at=time.time())
            print(f"[resume] gave up on {jid} ({row['filename']}): {msg}", flush=True)
            continue
        await db_update_job(jid, resume_count=attempts + 1)

        # Restore page-level state from DB
        async with _db.execute(
            "SELECT page_num, status, duration_ms, markdown, error, truncated, temperature, backend, model "
            "FROM pages WHERE job_id=?",
            (jid,),
        ) as c2:
            page_rows = [dict(r) for r in await c2.fetchall()]
        done_set = {p["page_num"] for p in page_rows if p["status"] == "ok"}

        n = row["total_pages"] or 0
        pages = [None] * n
        for p in page_rows:
            i = p["page_num"]
            if i >= n:
                continue
            entry = {"page": i, "status": p["status"], "duration_ms": p["duration_ms"]}
            if p["status"] == "ok":
                entry["markdown"] = p["markdown"]
                entry["truncated"] = None if p["truncated"] is None else bool(p["truncated"])
                entry.update({k: p[k] for k in ("temperature", "backend", "model")})
            else:
                entry["error"] = p["error"]
            # Only keep 'ok' entries; failed slots stay None so _ocr_page will refill
            pages[i] = entry if p["status"] == "ok" else None

        with open(path, "rb") as f:
            pdf_bytes = f.read()

        _jobs[jid] = {
            "job_id": jid,
            "filename": row["filename"],
            "file_hash": fh,
            "client_id": row.get("client_id"),
            "status": "processing",
            "submitted_at": row.get("submitted_at") or time.time(),
            "total_pages": n,
            "done_pages": len(done_set),
            "failed_pages": 0,
            "pages": pages,
        }
        # Reset failed_pages count in DB to 0 since we're re-attempting them
        await db_update_job(jid, done_pages=len(done_set), failed_pages=0)
        asyncio.create_task(_run(jid, pdf_bytes, skip_pages=done_set))

    if rows:
        print(f"[resume] re-spawned {len(rows)} 'processing' job(s)", flush=True)


async def _read_page(backend: ocr_backends.Backend, b64: str, client: httpx.AsyncClient) -> tuple[list[dict], dict | None, str]:
    """Read (and re-read) one page on one backend → (readings, accepted one or None, last error).
    The local backend is retried while it restarts; a remote that fails raises RemoteLost."""
    readings: list[dict] = []
    last_error = ""
    for i, (temperature, top_p) in enumerate(ocr_read.READINGS):
        reading = None
        for delay in [0] if backend.remote else [0] + _RETRY_DELAYS:
            if delay:
                await asyncio.sleep(delay)
            try:
                # the last reading runs to its end, in case a page really is that repetitive
                reading = await ocr_read.read_once(
                    client, backend.url, backend.model, b64, temperature, top_p,
                    stop_on_loop=i < len(ocr_read.READINGS) - 1,
                    key=backend.key, timeout=ocr_backends.TIMEOUT if backend.remote else None)
                break
            except Exception as e:
                last_error = str(e) or type(e).__name__
                if backend.remote:
                    raise ocr_backends.RemoteLost(type(e).__name__) from e
                if isinstance(e, httpx.HTTPStatusError):
                    break
        if reading is None:
            break
        readings.append(reading)
        chosen = ocr_read.choose(readings)
        if chosen:
            return readings, chosen, last_error
    return readings, None, last_error


async def _ocr_page(job: dict, page_num: int, pdf_bytes: bytes,
                    client: httpx.AsyncClient) -> None:
    b64 = None
    avoid: set[str] = set()  # remotes that failed this page
    while True:
        async with _sched.slot(job.get("client_id"), avoid) as backend:
            t0 = time.time()
            readings, chosen = [], None
            try:
                b64 = b64 or await asyncio.to_thread(_render_one_page, pdf_bytes, page_num)
            except Exception as e:
                last_error = f"render failed: {e}"
            else:
                try:
                    readings, chosen, last_error = await _read_page(backend, b64, client)
                except ocr_backends.RemoteLost as e:
                    backend.failed()
                    avoid.add(backend.name)
                    print(f"[backends] {backend.name} lost job={job['job_id']} page={page_num} ({e}); "
                          f"reading it elsewhere", flush=True)
                    continue
            duration_ms = int((time.time() - t0) * 1000)
            if readings:
                truncated = chosen is None
                chosen = chosen or ocr_read.best_cut(readings)
                if len(readings) > 1 or truncated:
                    print(f"[ocr] {'truncated' if truncated else 'reread'} job={job['job_id']} page={page_num} "
                          f"readings={','.join(str(r['temperature']) + ':' + r['finish'] for r in readings)} "
                          f"kept={chosen['temperature']} chars={len(chosen['markdown'])} s={duration_ms // 1000} "
                          f"backend={backend.name}", flush=True)
                entry = {"markdown": chosen["markdown"], "truncated": truncated,
                         "temperature": chosen["temperature"], "backend": backend.name, "model": backend.label}
                job["pages"][page_num] = {"page": page_num, "duration_ms": duration_ms, "status": "ok", **entry}
                job["done_pages"] += 1
                await db_upsert_page(job["job_id"], page_num, "ok", duration_ms, **entry)
                await db_update_job(job["job_id"], done_pages=job["done_pages"])
                return
            job["pages"][page_num] = {"page": page_num, "error": last_error,
                                      "duration_ms": duration_ms, "status": "failed"}
            job["failed_pages"] += 1
            await db_upsert_page(job["job_id"], page_num, "failed", duration_ms, error=last_error)
            await db_update_job(job["job_id"], failed_pages=job["failed_pages"])
            return
