"""OCR review jobs — POST/GET /tasks/review (PaperMeister P03, wrapper 0.3.24, devlog 069).

A review job is a figure_jobs row of kind "review" whose items run in phases on
the host workers (scripts/figures_worker.py):

  screen  one item. The worker finds the candidates (review_rules.find_candidates),
          skips those with a cached verdict, and asks Qwen4 (/llm, vision,
          temperature 0) about the rest, one request at a time.
  final   up to 20 candidates per item, one `claude -p` (Opus) call each — the
          candidates the screen did not call "OCR right", plus needs_opus.
  reread  up to 5 per item, Opus on the whole page, for final == REREAD.

The wrapper stores each phase's result as a file under REVIEW_DIR/<job_id>/
(not in the live DB), adds the next phase's items, and when nothing is pending
finalizes: final labels, the per-candidate verdict cache (review_verdicts), the
review JSON and — with apply — the corrected OCR JSON. Rules: review_rules.py.
"""
import asyncio
import glob
import json
import os
import shutil
import time
import uuid

from fastapi import APIRouter, Header, HTTPException, Request
from fastapi.responses import Response

import figures
import review_rules as R

router = APIRouter()

REVIEW_DIR = os.getenv("REVIEW_DIR", "/review")
REVIEW_TTL_DAYS = int(os.getenv("REVIEW_TTL_DAYS", "7"))
MAX_UPLOAD = int(os.getenv("REVIEW_MAX_UPLOAD_MB", "512")) * 1024 * 1024
PRIORITIES = ("high", "normal", "backfill")
RETRY_AFTER = 600


def _dir(job_id: str) -> str:
    return os.path.join(REVIEW_DIR, job_id)


def _db():
    return figures._db()


async def db_init(db) -> None:
    await db.executescript("""
        CREATE TABLE IF NOT EXISTS review_verdicts (
            cache_key     TEXT PRIMARY KEY,
            file_hash     TEXT,
            page          INTEGER,
            old           TEXT,
            cand          TEXT,
            n             INTEGER,
            judge_version TEXT,
            profile       TEXT,
            label         TEXT,
            read          TEXT,
            detail_json   TEXT,
            created_at    REAL
        );
        CREATE INDEX IF NOT EXISTS idx_rverdicts_file ON review_verdicts(file_hash);
    """)
    await db.commit()


# ── submit ────────────────────────────────────────────────────────────────────

def _bool(v, default: bool) -> bool:
    if v is None or v == "":
        return default
    return str(v).strip().lower() in ("1", "true", "yes", "on")


def _parse_ocr(raw: bytes) -> tuple:
    """(parsed JSON, canonical digest of its page texts) — in a thread."""
    try:
        data = json.loads(raw)
    except Exception as e:
        raise ValueError(f"ocr_json is not JSON: {e}")
    pages = data.get("pages") if isinstance(data, dict) else None
    if not isinstance(pages, list) or not pages:
        raise ValueError("ocr_json needs pages: [{page (0-based int), markdown (str)}]")
    seen = set()
    for p in pages:
        if not isinstance(p, dict) or not isinstance(p.get("page"), int) or p["page"] < 0:
            raise ValueError("each page needs page (0-based int)")
        if R.page_field(p) is None and not isinstance(p.get("markdown", ""), str):
            raise ValueError(f"page {p['page']}: markdown must be a string")
        if p["page"] in seen:
            raise ValueError(f"duplicate page {p['page']}")
        seen.add(p["page"])
    digest = figures._sha(figures._canon(
        [[p["page"], p.get(R.page_field(p) or "markdown") or ""] for p in pages]))
    return data, digest


async def _claude_paused() -> str | None:
    return (await figures._worker_row()).get("claude_paused_reason")


@router.post("/tasks/review")
async def submit(request: Request, x_client_id: str | None = Header(None)):
    """multipart/form-data: file (PDF), ocr_json (file or text: the /ocr result
    shape), client_id, apply (default true), priority (high|normal|backfill),
    profile (default "default"; PaperMeister sends "paleo")."""
    form = await request.form(max_part_size=MAX_UPLOAD)
    f, oj = form.get("file"), form.get("ocr_json")
    if f is None or not hasattr(f, "read"):
        raise HTTPException(status_code=400, detail="file (PDF) is required")
    if oj is None:
        raise HTTPException(status_code=400, detail="ocr_json is required")
    pdf = await f.read()
    if not pdf.startswith(b"%PDF"):
        raise HTTPException(status_code=400, detail="file is not a PDF")
    raw = await oj.read() if hasattr(oj, "read") else str(oj).encode()
    try:
        data, ocr_digest = await asyncio.to_thread(_parse_ocr, raw)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    priority = (form.get("priority") or "normal").strip()
    if priority not in PRIORITIES:
        raise HTTPException(status_code=400, detail=f"priority must be one of {PRIORITIES}")
    profile = R.resolve_profile((form.get("profile") or "default").strip())
    if profile is None:
        raise HTTPException(status_code=400, detail=f"unknown profile; known: {sorted(R.PROFILES)}")
    apply = _bool(form.get("apply"), True)
    client_id = form.get("client_id") or x_client_id
    rv = R.review_version(profile)

    file_hash, _ = await figures.store_pdf(pdf)
    db = _db()
    paused = await _claude_paused()
    # Convenience only — the verdict cache is what saves the cost: the same PDF and
    # page texts reviewed under the same rules come back as the finished job.
    async with db.execute(
        "SELECT job_id, options_json FROM figure_jobs WHERE kind='review' AND file_hash=? AND ocr_digest=? "
        "AND prompt_version=? AND status IN ('done', 'done_with_errors') ORDER BY completed_at DESC LIMIT 5",
        (file_hash, ocr_digest, rv)) as c:
        prior = await c.fetchall()
    for jid, opts in prior:
        o = json.loads(opts or "{}")
        if (o.get("apply") or not apply) and os.path.exists(os.path.join(_dir(jid), "review.json")) \
                and (not apply or os.path.exists(os.path.join(_dir(jid), "output.json"))):
            return {"job_id": jid, "status": "done", "review_version": rv, "reused": True}

    job_id = str(uuid.uuid4())
    d = _dir(job_id)

    def _write():
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "input.json"), "wb") as fo:
            fo.write(raw)
    await asyncio.to_thread(_write)
    now = time.time()
    options = {"apply": apply, "priority": priority, "profile": profile["name"],
               "profile_id": profile["id"], "review_version": rv,
               "pages": len(data["pages"])}
    await db.execute(
        "INSERT INTO figure_jobs (job_id, kind, client_id, file_hash, ocr_digest, prompt_version, "
        "prompt_json, options_json, status, submitted_at, total) VALUES (?,?,?,?,?,?,?,?,'queued',?,1)",
        (job_id, "review", client_id, file_hash, ocr_digest, rv,
         figures._canon({"version": rv}), figures._canon(options), now))
    await _add_item(job_id, "screen", "screen", priority, client_id, file_hash, ocr_digest,
                    {"phase": "screen", "profile": profile["name"], "review_version": rv})
    await figures._refresh_job_status(job_id)
    await db.commit()
    out = {"job_id": job_id, "status": "deferred" if paused else "queued", "review_version": rv}
    if paused:
        out["retry_after"] = RETRY_AFTER
    return out


async def _add_item(job_id, key, phase, priority, client_id, file_hash, ocr_digest, request: dict) -> None:
    await _db().execute(
        "INSERT INTO figure_items (item_id, job_id, key, kind, client_id, file_hash, ocr_digest, "
        "status, request_json, phase, priority) VALUES (?,?,?,?,?,?,?,'queued',?,?,?)",
        (str(uuid.uuid4()), job_id, key, "review", client_id, file_hash, ocr_digest,
         figures._canon(request), phase, priority))


# ── results from the worker ───────────────────────────────────────────────────

def _write_json(path: str, obj) -> None:
    tmp = path + ".part"
    with open(tmp, "w", encoding="utf-8") as fo:
        json.dump(obj, fo, ensure_ascii=False)
    os.replace(tmp, path)


def _read_json(path: str):
    with open(path, encoding="utf-8") as fi:
        return json.load(fi)


async def on_done(item: dict, result: dict) -> dict:
    """A review item finished: keep its result as a file, add the next phase's
    items. Returns the small summary stored in figure_items.result_json.
    ValueError → the attempt counts as failed."""
    req = json.loads(item["request_json"] or "{}")
    phase = req.get("phase")
    d = _dir(item["job_id"])
    common = (item["job_id"], item["client_id"], item["file_hash"], item["ocr_digest"])
    base_req = {"profile": req.get("profile"), "review_version": req.get("review_version")}
    if phase == "screen":
        cands = result.get("candidates")
        if not isinstance(cands, list):
            raise ValueError("screen result needs candidates[]")
        await asyncio.to_thread(_write_json, os.path.join(d, "screen.json"), result)
        todo = []
        for c in cands:
            if c.get("cached"):
                continue
            lab = R.label(c.get("screen"), c.get("screen_read"), c)
            if lab != "ocr" or c.get("needs_opus"):
                todo.append(c["idx"])
        for k in range(0, len(todo), R.FINAL_BATCH):
            await _add_item(item["job_id"], f"final-{k // R.FINAL_BATCH}", "final", item.get("priority"),
                            *common[1:], {"phase": "final", "idxs": todo[k:k + R.FINAL_BATCH], **base_req})
        return {"phase": "screen", "candidates": len(cands), "to_final": len(todo),
                "cached": sum(1 for c in cands if c.get("cached")),
                "model": (result.get("models") or {}).get("screen")}
    if phase in ("final", "reread"):
        verdicts = result.get("verdicts")
        if not isinstance(verdicts, list):
            raise ValueError(f"{phase} result needs verdicts[]")
        await asyncio.to_thread(_write_json, os.path.join(d, f"{item['key']}.json"), result)
        again = [v["idx"] for v in verdicts
                 if phase == "final" and str(v.get("verdict", "")).upper() == "REREAD"]
        for k in range(0, len(again), R.REREAD_BATCH):
            await _add_item(item["job_id"], f"reread-{item['key'].split('-', 1)[-1]}-{k // R.REREAD_BATCH}",
                            "reread", item.get("priority"), *common[1:],
                            {"phase": "reread", "idxs": again[k:k + R.REREAD_BATCH], **base_req})
        return {"phase": phase, "verdicts": len(verdicts), "reread": len(again),
                "cost_usd": result.get("cost_usd"), "model": result.get("model")}
    raise ValueError(f"unknown review phase {phase!r}")


# ── finalize ──────────────────────────────────────────────────────────────────

_finalizing: set = set()


async def maybe_finalize(job_id: str) -> None:
    """Build the review once nothing is pending. Runs inside item_result's
    transaction (same connection); the files are written in a thread."""
    counts = await figures._job_counts(job_id)
    if counts.get("queued") or counts.get("processing") or job_id in _finalizing:
        return
    db = _db()
    async with db.execute("SELECT * FROM figure_jobs WHERE job_id=?", (job_id,)) as c:
        job = dict(await c.fetchone())
    if job["status"] == "cancelled":
        return
    async with db.execute(
        "SELECT key, phase, status, error FROM figure_items WHERE job_id=?", (job_id,)) as c:
        items = [dict(r) for r in await c.fetchall()]
    opts = json.loads(job["options_json"] or "{}")
    _finalizing.add(job_id)
    try:
        res = await asyncio.to_thread(_finalize_files, job_id, job["file_hash"], opts, items)
    except Exception as e:  # keep the job inspectable instead of crashing the result post
        res = {"error": f"finalize failed: {type(e).__name__}: {e}"}
    finally:
        _finalizing.discard(job_id)
    if res.get("error"):
        await db.execute("UPDATE figure_jobs SET status='failed', error=?, completed_at=? WHERE job_id=?",
                         (res["error"], time.time(), job_id))
        return
    now = time.time()
    profile = R.resolve_profile(opts.get("profile")) or {"id": opts.get("profile_id")}
    for row in res["cache_rows"]:
        await db.execute(
            "INSERT OR REPLACE INTO review_verdicts (cache_key, file_hash, page, old, cand, n, judge_version, "
            "profile, label, read, detail_json, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (row["key"], job["file_hash"], row["page"], row["old"], row["cand"], row["n"],
             R.JUDGE_VERSION, profile["id"], row["label"], row["read"], figures._canon(row["detail"]), now))
    cnt = res["review"]["counts"]
    await db.execute("UPDATE figure_jobs SET error=? WHERE job_id=?",
                     (f"{cnt['unjudged']} unjudged" if cnt["unjudged"] else None, job_id))


def _propagate(pages: list, out_items: list) -> list:
    """taxon_dict (0.3.25): a word is judged once per document (its first
    occurrence); an applied verdict also covers every other occurrence of the
    same word in text blocks. One item per occurrence (same_as = index of the
    judged item) so each can be reverted by its own new_offset."""
    extra = []
    words = None
    for i, (c, it) in enumerate(out_items):
        if c.get("signal") != "taxon_dict" or it["status"] != "applied":
            continue
        if words is None:
            words = {pi: R.ocr_words(pg[R.page_field(pg)]) for pi, pg in enumerate(pages) if R.page_field(pg)}
        for pi, ws in words.items():
            seen = 0
            for w, off, _ in ws:
                if w != c["old"]:
                    continue
                seen += 1
                if pi == c["page_index"] and off == c["offset"]:
                    continue
                c2 = {**c, "page_index": pi, "field": R.page_field(pages[pi]), "offset": off,
                      "page": pages[pi].get("page", pi), "n": seen}
                it2 = {**it, "page": c2["page"], "offset": off, "n": seen, "bbox": None,
                       "new_offset": None, "same_as": i}
                extra.append((c2, it2))
    return extra


def _finalize_files(job_id: str, file_hash: str, opts: dict, items: list) -> dict:
    d = _dir(job_id)
    screen_path = os.path.join(d, "screen.json")
    if not os.path.exists(screen_path):
        err = next((i["error"] for i in items if i["phase"] == "screen" and i["error"]), "")
        return {"error": f"screen failed: {err}".strip()}
    screen = _read_json(screen_path)
    finals, rereads, cost, final_model = {}, {}, 0.0, None
    for key_path in sorted(glob.glob(os.path.join(d, "final-*.json")) + glob.glob(os.path.join(d, "reread-*.json"))):
        r = _read_json(key_path)
        target = rereads if os.path.basename(key_path).startswith("reread-") else finals
        for v in r.get("verdicts") or []:
            target[v["idx"]] = v
        cost += float(r.get("cost_usd") or 0)
        final_model = final_model or r.get("model")
    out_items, cache_rows = [], []
    for c in screen["candidates"]:
        lab, read, fv, rv, reread = "", "", None, None, False
        cached = c.get("cached")
        if cached:
            lab, read = cached.get("label") or "", cached.get("read") or ""
            det = cached.get("detail") or {}
            fv = {"verdict": det.get("final"), "read": det.get("final_read")}
            reread = bool(det.get("reread"))
            screen_v, screen_read = det.get("screen"), det.get("screen_read")
        else:
            screen_v, screen_read = c.get("screen"), c.get("screen_read")
            s_lab = R.label(screen_v, screen_read, c)
            if s_lab == "ocr" and not c.get("needs_opus"):
                lab = "ocr"
            else:
                fv = finals.get(c["idx"])
                if fv is not None:
                    lab, read = R.label(fv.get("verdict"), fv.get("read"), c), fv.get("read") or ""
                    if lab == "REREAD":
                        reread = True
                        rv = rereads.get(c["idx"])
                        lab, read = ((R.label(rv.get("verdict"), rv.get("read"), c), rv.get("read") or "")
                                     if rv is not None else ("", ""))
        status, new = R.outcome(lab, read, c)
        last = rv if reread and rv is not None else fv
        it = {"page": c["page"], "offset": c["offset"], "n": c["n"], "bbox": c.get("bbox"),
              "old": c["old"], "cand": c["cand"], "signal": c.get("signal"), "italic": c.get("italic"),
              "needs_opus": c.get("needs_opus"), "A": c["A"], "B": c["B"],
              "screen": screen_v, "screen_read": screen_read,
              "final": (last or {}).get("verdict"), "final_read": (last or {}).get("read"),
              "reread": reread, "label": lab or None, "new": new, "new_offset": None,
              "status": status, "cached": bool(cached), "same_as": None}
        out_items.append((c, it))
        if not cached and status != "unjudged":
            cache_rows.append({"key": c["key"], "page": c["page"], "old": c["old"], "cand": c["cand"],
                               "n": c["n"], "label": lab, "read": read,
                               "detail": {"screen": screen_v, "screen_read": screen_read,
                                          "final": it["final"], "final_read": it["final_read"],
                                          "reread": reread}})
    data = _read_json(os.path.join(d, "input.json"))
    out_items += _propagate(data["pages"], out_items)
    if opts.get("apply"):
        by_page: dict = {}
        for c, it in out_items:
            if it["status"] == "applied":
                by_page.setdefault((c["page_index"], c["field"]), []).append((c, it))
        for (pi, field), lst in by_page.items():
            html = data["pages"][pi][field]
            new_html, where = R.apply_edits(html, [{"offset": c["offset"], "old": c["old"], "new": it["new"]}
                                                   for c, it in lst])
            data["pages"][pi][field] = new_html
            for c, it in lst:
                if where.get(c["offset"]) is None:
                    it["status"], it["new"] = "stale", None
                else:
                    it["new_offset"] = where[c["offset"]]
    items_out = [it for _, it in out_items]
    judged = [it for it in items_out if it["same_as"] is None]
    counts = {"candidates": len(judged), "cached": sum(it["cached"] for it in judged)}
    for st in ("applied", "kept", "unreadable", "unjudged", "stale"):
        counts[st] = sum(1 for it in judged if it["status"] == st)
    counts["propagated"] = sum(1 for it in items_out if it["same_as"] is not None and it["status"] == "applied")
    review = {"review_version": opts.get("review_version"), "profile": opts.get("profile"),
              "models": {"screen": (screen.get("models") or {}).get("screen"), "final": final_model},
              "cost_usd": round(cost, 4), "counts": counts, "items": items_out,
              "job_id": job_id, "completed_at": time.time()}
    _write_json(os.path.join(d, "review.json"), review)
    if opts.get("apply"):
        data["review"] = review
        _write_json(os.path.join(d, "output.json"), data)
    return {"review": review, "cache_rows": cache_rows}


# ── read ──────────────────────────────────────────────────────────────────────

@router.get("/tasks/review/{job_id}")
async def get_review(job_id: str):
    async with _db().execute("SELECT * FROM figure_jobs WHERE job_id=?", (job_id,)) as c:
        row = await c.fetchone()
    if not row or row["kind"] != "review":
        raise HTTPException(status_code=404, detail="job not found")
    job = dict(row)
    counts = await figures._job_counts(job_id)
    d = _dir(job_id)
    rev_path, out_path = os.path.join(d, "review.json"), os.path.join(d, "output.json")
    st = job["status"]
    head = {"job_id": job_id, "error": job.get("error") or "",
            "review_version": job.get("prompt_version"),
            "submitted_at": job.get("submitted_at"), "completed_at": job.get("completed_at"),
            "progress": counts}
    if st in ("queued", "processing"):
        paused = await _claude_paused()
        head["status"] = "deferred" if (paused and st == "queued" and not counts.get("processing")) else st
        if paused:
            head["retry_after"] = RETRY_AFTER
            head["paused_reason"] = paused
    elif st in ("done", "done_with_errors"):
        if os.path.exists(rev_path):
            head["status"] = "done"
        elif job.get("completed_at") and time.time() - job["completed_at"] > 3600:
            head["status"], head["error"] = "expired", "review files removed (REVIEW_TTL_DAYS)"
        else:
            head["status"] = "processing"
    else:
        head["status"] = st  # failed / cancelled
    if head["status"] != "done":
        return head

    def _read():
        parts = [json.dumps(head, ensure_ascii=False)[:-1]]
        with open(rev_path, "rb") as fi:
            parts.append(', "review": ' + fi.read().decode("utf-8"))
        if os.path.exists(out_path):
            with open(out_path, "rb") as fi:
                parts.append(', "ocr": ' + fi.read().decode("utf-8"))
        return ("".join(parts) + "}").encode("utf-8")
    return Response(content=await asyncio.to_thread(_read), media_type="application/json")


# ── worker side ───────────────────────────────────────────────────────────────

@router.post("/internal/tasks/review/lookup")
async def lookup(payload: dict, x_worker_token: str | None = Header(None)):
    """Cached verdicts for candidate keys (the worker asks before screening)."""
    figures._auth(x_worker_token)
    keys = [k for k in (payload.get("keys") or []) if isinstance(k, str)][:5000]
    out = {}
    for k in range(0, len(keys), 500):
        chunk = keys[k:k + 500]
        async with _db().execute(
            "SELECT cache_key, label, read, detail_json FROM review_verdicts WHERE cache_key IN (%s)"
            % ",".join("?" * len(chunk)), chunk) as c:
            for key, lab, read, det in await c.fetchall():
                out[key] = {"label": lab, "read": read, "detail": json.loads(det or "{}")}
    return {"verdicts": out}


# ── housekeeping ──────────────────────────────────────────────────────────────

async def cleanup() -> int:
    """Remove review dirs of jobs finished more than REVIEW_TTL_DAYS ago (or gone)."""
    if not os.path.isdir(REVIEW_DIR):
        return 0
    cutoff = time.time() - REVIEW_TTL_DAYS * 86400
    removed = 0
    for jid in os.listdir(REVIEW_DIR):
        async with _db().execute("SELECT completed_at, status FROM figure_jobs WHERE job_id=?", (jid,)) as c:
            row = await c.fetchone()
        gone = row is None and os.path.getmtime(_dir(jid)) < cutoff
        old = row is not None and row[0] and row[0] < cutoff and row[1] not in ("queued", "processing")
        if gone or old:
            await asyncio.to_thread(shutil.rmtree, _dir(jid), True)
            removed += 1
    return removed


async def cleanup_loop() -> None:
    while True:
        try:
            n = await cleanup()
            if n:
                print(f"[review] cleanup: removed {n} job dir(s)", flush=True)
        except Exception as e:
            print(f"[review] cleanup failed: {e}", flush=True)
        await asyncio.sleep(86400)
