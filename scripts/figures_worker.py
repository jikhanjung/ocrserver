#!/usr/bin/env python3
"""figures_worker — host-side executor for wrapper 0.3.0 figure jobs (P02 stage 2).

    wrapper (container, DB writer) ◀─ /internal/figures/* ─▶ this process (host, jikhanjung)
                                                              │
                                                              ├─ builds a per-paper workspace
                                                              │  (client-uploaded page text + page renders)
                                                              ├─ renders the figure crop / target page
                                                              └─ runs `codex exec` (gpt-6-astra) and posts the JSON back

One item at a time per process. One call per FIGURES_MIN_INTERVAL seconds per
process (advertised by the wrapper, D8). Several processes may run at once
(0.3.7, systemd template `ocrserver-figures-worker@N`, each with its own
FIGURES_WORKER_ID); they share the workspace dir under a per-paper file lock. Never touches SQLite. Never reads the wrapper's OCR rows —
workspace text comes from what the client uploaded (P02 §3.3).

Review items (wrapper 0.3.24, PaperMeister P03, devlog 069) run without codex:
    screen   candidates (review_rules.py) → cached verdicts skipped → each crop to
             Qwen4 on /llm (vision, temperature 0), one request at a time
    final    ≤20 candidates → one `claude -p --model opus` call (Read tool only)
    reread   ≤5 candidates on the whole page → one `claude -p` call
review_rules.py must sit next to this script (deploy copies wrapper/review_rules.py);
the wrapper sends its rules version and a mismatch fails the item.

Outcomes reported to the wrapper (see wrapper/figures.py item_result):
    done              response parsed + passes the request's JSON schema
    failed            CLI error / unparsable / schema violation  → wrapper re-queues while attempts remain
    budget_exhausted  session hit the per-kind timeout           → terminal
    fatal             not logged in / CLI missing / usage limit  → wrapper pauses the worker, item re-queued

Env (systemd unit loads /srv/ocrserver/.env):
    FIGURES_WORKER_TOKEN   required
    WRAPPER_URL            default http://127.0.0.1:8080  (nginx allows /internal/ from loopback)
    PDF_DIR                default /srv/ocrserver/data/pdfs   (read-only is enough)
    FIGURES_WS_DIR         default /srv/ocrserver/figure_ws   (owned by the worker user)
    CODEX_BIN              default codex
    FIGURES_POLL_INTERVAL  default 30   seconds between empty claims
    FIGURES_SESSION_TIMEOUT_DETECT / _LINK / _PANELS   default 600 / 1200 / 600
    FIGURES_PAGE_DPI       default 100  full-page renders in the workspace
    FIGURES_TARGET_DPI     default 150  target page with the hint box (detect)
    FIGURES_MAX_LONG_PX    default 4000 cap for the panels crop
    REVIEW_DIR             default /srv/ocrserver/review  (wrapper's /review: input.json, screen.json)
    CLAUDE_BIN             default ~/.local/bin/claude (systemd PATH has no ~/.local/bin)
    REVIEW_LLM_URL         default $WRAPPER_URL/llm/v1/chat/completions
    REVIEW_CLAUDE_TIMEOUT  default 1800  seconds per claude -p call
    REVIEW_TAXA_DIR        default /srv/ocrserver/review_taxa  (<taxa>.txt snapshots, scripts/review_taxa_snapshot.py)
"""
import contextlib
import fcntl
import hashlib
import html
import base64
import io
import json
import os
import re
import signal
import shutil
import socket
import subprocess
import sys
import threading
import time

import pypdfium2 as pdfium
import requests
from PIL import Image, ImageDraw

VERSION = "0.3.28"
WRAPPER_URL = os.getenv("WRAPPER_URL", "http://127.0.0.1:8080").rstrip("/")
TOKEN = os.getenv("FIGURES_WORKER_TOKEN", "")
PDF_DIR = os.getenv("PDF_DIR", "/srv/ocrserver/data/pdfs")
WS_DIR = os.getenv("FIGURES_WS_DIR", "/srv/ocrserver/figure_ws")
CODEX_BIN = os.getenv("CODEX_BIN", "codex")
POLL_INTERVAL = int(os.getenv("FIGURES_POLL_INTERVAL", "30"))
SESSION_TIMEOUT = {
    "detect": int(os.getenv("FIGURES_SESSION_TIMEOUT_DETECT", "600")),
    "link": int(os.getenv("FIGURES_SESSION_TIMEOUT_LINK", "1200")),
    "panels": int(os.getenv("FIGURES_SESSION_TIMEOUT_PANELS", "600")),
}
PAGE_DPI = int(os.getenv("FIGURES_PAGE_DPI", "100"))
TARGET_DPI = int(os.getenv("FIGURES_TARGET_DPI", "150"))
MAX_LONG_PX = int(os.getenv("FIGURES_MAX_LONG_PX", "4000"))
WS_TTL_DAYS = int(os.getenv("FIGURES_WORKSPACE_TTL_DAYS", "7"))
# No new stdout from codex for this long → the stream is hung (KOPRI network websocket
# stalls seen 2026-09-17), kill and retry instead of burning the whole session cap.
IDLE_TIMEOUT = int(os.getenv("FIGURES_IDLE_TIMEOUT", "1800"))
WORKER_ID = os.getenv("FIGURES_WORKER_ID", socket.gethostname())
REVIEW_DIR = os.getenv("REVIEW_DIR", "/srv/ocrserver/review")
CLAUDE_BIN = os.getenv("CLAUDE_BIN", os.path.expanduser("~/.local/bin/claude"))
REVIEW_LLM_URL = os.getenv("REVIEW_LLM_URL", WRAPPER_URL + "/llm/v1/chat/completions")
REVIEW_CLAUDE_TIMEOUT = int(os.getenv("REVIEW_CLAUDE_TIMEOUT", "1800"))
REVIEW_TAXA_DIR = os.getenv("REVIEW_TAXA_DIR", "/srv/ocrserver/review_taxa")
REVIEW_DPI = 200          # pilot geometry (PaperMeister P02/P03)
REVIEW_LONG_PX = 1568
REVIEW_CLIENT_ID = "ocrserver-review"

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))                          # live: scripts/
sys.path.insert(1, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "wrapper"))  # dev tree
import review_rules as RR  # noqa: E402
# per process: two workers must not read each other's pacing
NEXT_CALL_FILE = os.path.join(WS_DIR, f".next_call_at.{WORKER_ID}")
DEFAULT_MODEL = "gpt-6-astra"

# Fatal = the next item would fail the same way; the wrapper pauses us.
FATAL_MARKERS = ("login required", "not logged in", "codex cli not found",
                 "usage limit", "rate limit", "hit your usage", "quota")
# stderr noise seen on every run on this host (KOPRI network); never fatal.
NOISE = ("failed to refresh available models", "backend-api/ps/mcp",
         "transport channel closed")

_stop = False
_current_proc = None  # codex child while a session runs; killed on SIGTERM


def log(msg: str) -> None:
    print(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {msg}", flush=True)


# ── wrapper API ───────────────────────────────────────────────────────────────

def api(method: str, path: str, **kw):
    r = requests.request(method, f"{WRAPPER_URL}{path}", headers={"X-Worker-Token": TOKEN},
                         timeout=kw.pop("timeout", 60), **kw)
    if r.status_code >= 400:
        raise RuntimeError(f"{method} {path} → {r.status_code} {r.text[:300]}")
    return r.json() if r.content else {}


def set_status(state: str, **extra) -> None:
    try:
        api("POST", "/internal/figures/worker/status",
            json={"worker_id": WORKER_ID, "version": VERSION, "state": state, **extra})
    except Exception as e:
        log(f"status post failed: {e}")


class Heartbeat(threading.Thread):
    def __init__(self, item_id: str):
        super().__init__(daemon=True)
        self.item_id, self._ev = item_id, threading.Event()
        self.cancelled = False  # review screen loop checks this between requests

    def run(self):
        while not self._ev.wait(60):
            try:
                api("POST", f"/internal/figures/items/{self.item_id}/heartbeat", timeout=15)
            except Exception as e:
                log(f"heartbeat failed: {e}")
                if "cancelled" in str(e):
                    # client cancelled the job: stop paying for this session
                    self.cancelled = True
                    p = _current_proc
                    if p is not None and p.poll() is None:
                        log("  item cancelled by client — killing codex session")
                        try:
                            os.killpg(p.pid, signal.SIGKILL)
                        except OSError:
                            pass
                    return

    def stop(self):
        self._ev.set()


# ── workspace ─────────────────────────────────────────────────────────────────

_DIV_RE = re.compile(r"<div\b([^>]*)>(.*?)</div>", re.S | re.I)
_ATTR_RE = re.compile(r'data-(bbox|label)="([^"]*)"')
_TAG_RE = re.compile(r"<[^>]+>")
_ALT_RE = re.compile(r'alt="([^"]*)"')


def _text(inner: str) -> str:
    t = _TAG_RE.sub(" ", inner.replace("</p>", "\n").replace("<br>", "\n").replace("<br/>", "\n"))
    t = html.unescape(t)
    return re.sub(r"[ \t]+", " ", re.sub(r"\n\s*\n+", "\n", t)).strip()


def page_text(markdown: str) -> str:
    """chandra layout HTML → '[Label x0 y0 x1 y1] text' per block. Falls back
    to a plain tag strip for pre-layout output."""
    lines = []
    for attrs, inner in _DIV_RE.findall(markdown or ""):
        a = dict(_ATTR_RE.findall(attrs))
        body = _text(inner)
        # picture blocks usually carry only <img alt="…">: keep the model's description
        alts = [html.unescape(x) for x in _ALT_RE.findall(inner) if x.strip()]
        if alts:
            body = ("[image: " + " | ".join(alts) + "] " + body).strip()
        if body or a.get("label") in ("Figure", "Image", "Diagram", "Picture"):
            lines.append(f"[{a.get('label', '?')} {a.get('bbox', '')}] {body}".rstrip())
    if lines:
        return "\n".join(lines)
    return _text(markdown or "")


def ws_root(file_hash: str, ocr_digest: str) -> str:
    return os.path.join(WS_DIR, file_hash, ocr_digest)


def ensure_workspace(file_hash: str, ocr_digest: str, pdf_path: str) -> str:
    """Materialize text/ + pages/ once per (paper, OCR version). Idempotent."""
    root = ws_root(file_hash, ocr_digest)
    ready = os.path.join(root, ".ready")
    if os.path.exists(ready):
        return root
    os.makedirs(root, exist_ok=True)
    # Another worker process may be building the same paper right now: wait for
    # it, then re-check instead of writing the same files underneath it.
    with open(os.path.join(root, ".lock"), "w") as lk:
        fcntl.flock(lk, fcntl.LOCK_EX)
        if os.path.exists(ready):
            return root
        return _build_workspace(root, ready, file_hash, ocr_digest, pdf_path)


def _build_workspace(root: str, ready: str, file_hash: str, ocr_digest: str, pdf_path: str) -> str:
    os.makedirs(os.path.join(root, "text"), exist_ok=True)
    os.makedirs(os.path.join(root, "pages"), exist_ok=True)
    ws = api("GET", f"/internal/figures/workspace/{file_hash}/{ocr_digest}", timeout=120)
    pages = sorted(ws["pages"], key=lambda p: p["page"])
    all_parts = []
    for p in pages:
        t = page_text(p["markdown"])
        with open(os.path.join(root, "text", f"p{p['page']:03d}.txt"), "w") as f:
            f.write(t + "\n")
        all_parts.append(f"=== page {p['page']} ===\n{t}\n")
    with open(os.path.join(root, "text", "all.txt"), "w") as f:
        f.write("\n".join(all_parts))
    with open_pdf(pdf_path) as doc:
        n = len(doc)
        for i in range(n):
            out = os.path.join(root, "pages", f"p{i:03d}.png")
            if os.path.exists(out):
                continue
            render(doc[i], PAGE_DPI / 72).save(out)
    with open(os.path.join(root, "README.txt"), "w") as f:
        f.write(
            f"One paper. {n} PDF pages, {len(pages)} pages of OCR text. PAGE NUMBERS ARE 0-BASED everywhere.\n"
            f"text/pNNN.txt   OCR text of page NNN, one line per layout block: [Label x0 y0 x1 y1] text\n"
            f"                (bbox = page-relative 0..1000, origin top-left; labels: Text, Caption, Figure, Image, Table, ...)\n"
            f"text/all.txt    all pages, separated by '=== page N ===' — grep here first\n"
            f"pages/pNNN.png  full page render at {PAGE_DPI} dpi — open only the pages you need\n"
            f"items/<id>/     the current task: figure.json (input) and target.png (target page with the hint box)\n")
    with open(ready, "w") as f:
        f.write(str(time.time()))
    log(f"workspace built {file_hash[:12]}/{ocr_digest[:12]}: {n} pages")
    return root


def sweep_workspaces() -> int:
    """Delete per-paper workspaces untouched for WS_TTL_DAYS (mirrors the
    wrapper's figure_workspaces TTL). Run at startup and once a day."""
    cutoff = time.time() - WS_TTL_DAYS * 86400
    removed = 0
    if not os.path.isdir(WS_DIR):
        return 0
    # Several worker processes may sweep at once (all start together after a
    # reboot or `enable --now @3 @4`): another sweeper can remove a dir between
    # our listdir and rmdir, so every step tolerates it being gone.
    for fh in os.listdir(WS_DIR):
        top = os.path.join(WS_DIR, fh)
        try:
            if not os.path.isdir(top):
                continue
            for sub in os.listdir(top):
                d = os.path.join(top, sub)
                try:
                    if os.path.isdir(d) and os.path.getmtime(d) < cutoff:
                        shutil.rmtree(d, ignore_errors=True)
                        removed += 1
                except OSError:
                    pass
            if not os.listdir(top):
                os.rmdir(top)
        except OSError:
            pass
    if removed:
        log(f"workspace sweep: removed {removed} dir(s) older than {WS_TTL_DAYS}d")
    return removed


# ── rendering ─────────────────────────────────────────────────────────────────
# pypdfium2 since 0.3.12 (PyMuPDF is AGPL). One worker process = one thread, so
# pdfium's no-concurrent-calls rule needs no lock here (the wrapper has one).

@contextlib.contextmanager
def open_pdf(path: str):
    doc = pdfium.PdfDocument(path)
    try:
        yield doc
    finally:
        doc.close()


def render(pg, scale: float, crop=(0, 0, 0, 0)) -> Image.Image:
    """Page → RGB image on white. crop = points cut off (left, bottom, right, top)."""
    return pg.render(scale=scale, crop=crop).to_pil().convert("RGB")


def hint_boxes_of(req: dict) -> list:
    """Page-level detect items carry hint_boxes[] (devlog 099 §4); the older
    single-box form is still accepted. A box covering the whole page (page-
    doubt placeholder row) is not worth drawing."""
    boxes = req.get("hint_boxes")
    if boxes is None:
        boxes = [req["hint_bbox_page_1000"]] if req.get("hint_bbox_page_1000") else []
    return [b for b in boxes if not ((b[2] - b[0]) >= 950 and (b[3] - b[1]) >= 950)]


def render_target(pdf_path: str, page: int, boxes: list, out: str) -> dict:
    with open_pdf(pdf_path) as doc:
        im = render(doc[page], TARGET_DPI / 72)
    d = ImageDraw.Draw(im)
    w, h = im.size
    for i, (x0, y0, x1, y1) in enumerate(boxes):
        rect = [x0 / 1000 * w, y0 / 1000 * h, x1 / 1000 * w, y1 / 1000 * h]
        d.rectangle(rect, outline=(220, 0, 0), width=4)
        if len(boxes) > 1:
            d.rectangle([rect[0], rect[1], rect[0] + 26, rect[1] + 18], fill=(220, 0, 0))
            d.text((rect[0] + 4, rect[1] + 3), str(i), fill=(255, 255, 255))
    d.rectangle([0, 0, 170, 28], fill=(255, 255, 255))
    d.text((6, 6), f"page {page} (0-based)", fill=(0, 0, 0))
    im.save(out)
    return {"width": im.size[0], "height": im.size[1], "dpi": TARGET_DPI, "hint_boxes_drawn": len(boxes)}


def render_crop(pdf_path: str, page: int, bbox, dpi: int, out: str) -> dict:
    """Same geometry as fsis figure_panels.render_figure (permille × page rect,
    clip render), plus a long-side cap so a full-page plate doesn't become a
    40-megapixel upload."""
    x0, y0, x1, y1 = bbox
    with open_pdf(pdf_path) as doc:
        pg = doc[page]
        pw, ph = pg.get_size()
        clip = [x0 / 1000 * pw, y0 / 1000 * ph, x1 / 1000 * pw, y1 / 1000 * ph]
        long_pt = max(clip[2] - clip[0], clip[3] - clip[1])
        eff = min(dpi, MAX_LONG_PX * 72 / long_pt) if long_pt > 0 else dpi
        im = render(pg, eff / 72, crop=(clip[0], ph - clip[3], pw - clip[2], clip[1]))
    im.save(out)
    return {"width": im.width, "height": im.height, "dpi": round(eff, 2),
            "pdf_clip_xyxy_points": clip}


# ── codex ─────────────────────────────────────────────────────────────────────

def _clean_env() -> dict:
    env = os.environ.copy()
    for k in ("OPENAI_API_KEY", "CODEX_API_KEY", "ANTHROPIC_API_KEY"):
        env.pop(k, None)
    return env


def _run(cmd, cwd, timeout, stdin=None, track=False):
    global _current_proc
    p = subprocess.Popen(cmd, cwd=cwd, env=_clean_env(), stdin=subprocess.PIPE,
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                         start_new_session=True)
    if track:
        _current_proc = p
    try:
        out, err = p.communicate(stdin, timeout=timeout)
    except subprocess.TimeoutExpired:
        os.killpg(p.pid, signal.SIGKILL)
        out, err = p.communicate()
        return None, out, err
    finally:
        if track:
            _current_proc = None
    return p.returncode, out, err


def _run_stream(cmd, cwd, timeout, idle_timeout, stdin, out_path, err_path):
    """Run codex with stdout/stderr streamed to files so a hung stream is
    visible: no growth of stdout for idle_timeout → stalled. Returns
    (returncode|None, timed_out, stalled)."""
    global _current_proc
    with open(out_path, "wb") as fo, open(err_path, "wb") as fe:
        p = subprocess.Popen(cmd, cwd=cwd, env=_clean_env(), stdin=subprocess.PIPE,
                             stdout=fo, stderr=fe, start_new_session=True)
        _current_proc = p
        try:
            try:
                p.stdin.write(stdin.encode()); p.stdin.close()
            except BrokenPipeError:
                pass
            start = last = time.monotonic(); last_size = 0
            timed_out = stalled = False
            tail = b""
            while p.poll() is None:
                size = os.path.getsize(out_path)
                now = time.monotonic()
                if size != last_size:
                    # Only non-error events count as progress: a session stuck in a
                    # reconnect loop keeps printing {"type":"error",...} lines forever
                    # and must still trip the idle watchdog (2026-09-17 13:25).
                    with open(out_path, "rb") as fr:
                        fr.seek(last_size); chunk = tail + fr.read(size - last_size)
                    *whole, tail = chunk.split(b"\n")
                    if any(_is_progress(l) for l in whole):
                        last = now
                    last_size = size
                if now - start > timeout:
                    timed_out = True; break
                if idle_timeout and now - last > idle_timeout:
                    stalled = True; break
                time.sleep(2)
            if p.poll() is None:
                os.killpg(p.pid, signal.SIGKILL); p.wait()
        finally:
            _current_proc = None
    return (None if (timed_out or stalled) else p.returncode), timed_out, stalled


def _is_progress(line: bytes) -> bool:
    line = line.strip()
    if not line:
        return False
    try:
        e = json.loads(line)
    except Exception:
        return True
    t = e.get("type"); it = e.get("item") or {}
    return not (t == "error" or it.get("type") == "error")


def _strip_noise(s: str) -> str:
    return "\n".join(l for l in (s or "").splitlines() if not any(n in l.lower() for n in NOISE))


def error_text(stdout: str) -> str:
    """Only codex's own error events — never the model's messages or command
    output. 2026-09-30: a note saying "OCR quotation-mark rendering" matched
    "quota" and paused both workers for hours on a successful answer."""
    out = []
    for line in (stdout or "").splitlines():
        try:
            e = json.loads(line)
        except Exception:
            continue
        if e.get("type") in ("error", "turn.failed"):
            out.append(json.dumps(e, ensure_ascii=False))
    return "\n".join(out)


def fatal_reason(*texts) -> str | None:
    blob = _strip_noise("\n".join(t for t in texts if t)).lower()
    for m in FATAL_MARKERS:
        if m in blob:
            return m
    return None


# A login probe answers "ok", "out" (the CLI said we are logged out) or "unknown"
# (timeout, killed, empty output — e.g. right after an apt upgrade restarted us,
# 12-24: one empty `codex login status` paused all ten workers for 12 h). Only
# "out" on every try counts as logged out; "unknown" lets the item run, and a
# real logout still shows up as a fatal marker in the CLI's own output.
LOGIN_TRIES = int(os.getenv("FIGURES_LOGIN_TRIES", "3"))
LOGIN_RETRY_S = float(os.getenv("FIGURES_LOGIN_RETRY_S", "20"))
LOGIN_RECHECK_S = float(os.getenv("FIGURES_LOGIN_RECHECK_S", "300"))
LOGIN_PAUSE_MARKERS = ("login required", "not logged in", "please run /login")


def _codex_login_probe() -> tuple[str, str]:
    code, out, err = _run([CODEX_BIN, "login", "status"], None, 30)
    txt = _strip_noise((out or "") + (err or "")).strip()
    if code == 0 and "logged in using chatgpt" in txt.lower():
        return "ok", txt
    if code is None or code < 0 or not txt:
        return "unknown", f"exit {code}, output {txt[:120]!r}"
    return "out", txt


def _claude_login_probe() -> tuple[str, str]:
    code, out, err = _run([CLAUDE_BIN, "auth", "status"], None, 60)
    txt = _strip_noise((out or "") + (err or "")).strip()
    if code is None or code < 0:
        return "unknown", f"exit {code}"
    try:
        d = json.loads(out or "")
    except Exception:
        return "unknown", f"exit {code}, output {txt[:120]!r}"
    return ("ok" if d.get("loggedIn") else "out"), txt


def _login_verdict(probe, label: str) -> str | None:
    """Ask up to LOGIN_TRIES times; logged out only if every answer says so."""
    seen, last = [], ""
    for i in range(LOGIN_TRIES):
        verdict, txt = probe()
        if verdict == "ok":
            if seen:
                log(f"{label} login check ok after {seen}")
            return None
        seen.append(verdict)
        last = txt
        end = time.monotonic() + (LOGIN_RETRY_S if i + 1 < LOGIN_TRIES else 0)
        while not _stop and time.monotonic() < end:  # not _sleep(): no status post mid-item
            time.sleep(min(5, end - time.monotonic()))
    if all(v == "out" for v in seen):
        return f"{label} login required: " + last[:200]
    log(f"{label} login check inconclusive {seen} ({last[:120]}) — running the item anyway")
    return None


def check_login() -> str | None:
    if not shutil.which(CODEX_BIN):
        return "Codex CLI not found"
    return _login_verdict(_codex_login_probe, "ChatGPT")


def run_codex(cwd: str, prompt: str, schema: dict, images: list, model: str, effort: str,
              timeout: int, run_dir: str) -> dict:
    os.makedirs(run_dir, exist_ok=True)
    schema_path = os.path.join(run_dir, "schema.json")
    resp_path = os.path.join(run_dir, "response.json")
    with open(schema_path, "w") as f:
        json.dump(schema, f, ensure_ascii=False, indent=1)
    with open(os.path.join(run_dir, "prompt.txt"), "w") as f:
        f.write(prompt)
    cmd = [CODEX_BIN, "exec", "--ignore-user-config", "--ephemeral", "--skip-git-repo-check",
           "--sandbox", "read-only", "--model", model,
           "-c", "model_reasoning_effort=" + json.dumps(effort)]
    for im in images:
        cmd += ["--image", im]
    cmd += ["--output-schema", schema_path, "--output-last-message", resp_path, "--json", "-"]
    t0 = time.monotonic()
    out_path = os.path.join(run_dir, "events.jsonl"); err_path = os.path.join(run_dir, "stderr.log")
    code, timed_out, stalled = _run_stream(cmd, cwd, timeout, IDLE_TIMEOUT, prompt, out_path, err_path)
    elapsed = round(time.monotonic() - t0, 1)
    out = open(out_path, encoding="utf-8", errors="replace").read()
    err = open(err_path, encoding="utf-8", errors="replace").read()
    if _stop:
        return {"aborted": True, "elapsed": elapsed, "usage": {}, "code": code, "turn_ok": False,
                "turn_err": [], "response": None, "stdout": out, "stderr": err, "command": cmd}
    events = []
    for line in (out or "").splitlines():
        try:
            events.append(json.loads(line))
        except Exception:
            pass
    usage = {}
    for e in events:
        if e.get("type") == "turn.completed" and isinstance(e.get("usage"), dict):
            for k, v in e["usage"].items():
                if isinstance(v, (int, float)):
                    usage[k] = usage.get(k, 0) + v
    turn_ok = any(e.get("type") == "turn.completed" for e in events)
    # `error` events also carry transient stream notices ("Reconnecting... 2/5 …") after
    # which the turn still completes — those are not failures (2026-09-17: two valid
    # 47-min answers were discarded for this). Only turn.failed, or errors with no
    # completed turn, count.
    turn_err = [e for e in events if e.get("type") == "turn.failed"]
    reconnects = [e.get("message", "") for e in events
                  if e.get("type") == "error" and "reconnect" in e.get("message", "").lower()]
    other_errors = [e for e in events if e.get("type") == "error" and e not in reconnects
                    and "reconnect" not in e.get("message", "").lower()]
    if other_errors and not turn_ok:
        turn_err += other_errors
    response = None
    if os.path.exists(resp_path):
        try:
            with open(resp_path) as f:
                response = json.load(f)
        except Exception:
            response = None
    info = {"code": code, "elapsed": elapsed, "usage": usage, "turn_ok": turn_ok,
            "turn_err": turn_err[:3], "reconnects": len(reconnects), "timed_out": timed_out,
            "stalled": stalled, "response": response, "stdout": out, "stderr": err, "command": cmd}
    if reconnects:
        log(f"  codex stream reconnected {len(reconnects)}x during the session")
    with open(os.path.join(run_dir, "run.json"), "w") as f:
        json.dump({k: v for k, v in info.items() if k not in ("stdout", "stderr", "response")},
                  f, ensure_ascii=False, indent=1, default=str)
    return info


def _turn_err_message(events: list) -> str:
    """First message from codex's turn.failed / error events ('' if none)."""
    for e in events:
        err = e.get("error")
        msg = (err.get("message") if isinstance(err, dict) else None) or e.get("message")
        if msg:
            return str(msg).strip()
    return ""


# ── minimal JSON-schema check (no jsonschema on the host) ─────────────────────

def schema_errors(value, schema: dict, path: str = "$") -> list:
    errs = []
    if not isinstance(schema, dict):
        return errs
    t = schema.get("type")
    types = {"object": dict, "array": list, "string": str, "integer": int,
             "number": (int, float), "boolean": bool, "null": type(None)}
    if t:
        allowed = t if isinstance(t, list) else [t]
        ok = any(isinstance(value, types[a]) and not (a in ("integer", "number") and isinstance(value, bool))
                 for a in allowed if a in types)
        if not ok:
            return [f"{path}: expected {t}, got {type(value).__name__}"]
    if "enum" in schema and value not in schema["enum"]:
        errs.append(f"{path}: {value!r} not in enum")
    if isinstance(value, dict):
        for k in schema.get("required", []):
            if k not in value:
                errs.append(f"{path}.{k}: required")
        for k, sub in (schema.get("properties") or {}).items():
            if k in value:
                errs += schema_errors(value[k], sub, f"{path}.{k}")
    if isinstance(value, list) and isinstance(schema.get("items"), dict):
        for i, v in enumerate(value):
            errs += schema_errors(v, schema["items"], f"{path}[{i}]")
    return errs[:10]


# ── review (P03) ──────────────────────────────────────────────────────────────

CLAUDE_FATAL = ("usage limit", "rate limit", "limit reached", "not logged in", "please run /login",
                "invalid api key", "oauth token", "credit balance", "authentication", "unauthorized")
_claude_login_ok_until = 0.0


def check_claude_login() -> str | None:
    """`claude auth status` (JSON), cached for 10 min on success."""
    global _claude_login_ok_until
    if time.time() < _claude_login_ok_until:
        return None
    if not os.path.exists(CLAUDE_BIN) and not shutil.which(CLAUDE_BIN):
        return f"Claude CLI not found ({CLAUDE_BIN})"
    reason = _login_verdict(_claude_login_probe, "Claude")
    if reason is None:
        _claude_login_ok_until = time.time() + 600
    return reason


def _is_login_pause(reason) -> bool:
    r = (reason or "").lower()
    return any(m in r for m in LOGIN_PAUSE_MARKERS)


_next_recheck = 0.0


def maybe_auto_resume(w: dict) -> None:
    """While the wrapper holds a login pause, re-probe every LOGIN_RECHECK_S; a
    clear "ok" asks the wrapper to lift that pause (usage-limit pauses and real
    logouts stay until POST /figures/worker/resume)."""
    global _next_recheck
    if time.monotonic() < _next_recheck:
        return
    todo = []
    if w.get("state") == "paused" and _is_login_pause(w.get("paused_reason")):
        todo.append(("codex", _codex_login_probe))
    if _is_login_pause(w.get("claude_paused_reason")):
        todo.append(("claude", _claude_login_probe))
    if not todo:
        return
    _next_recheck = time.monotonic() + LOGIN_RECHECK_S
    for engine, probe in todo:
        verdict, txt = probe()
        if verdict != "ok":
            log(f"{engine} login pause: recheck says {verdict} ({txt[:120]}) — still paused")
            continue
        try:
            r = api("POST", "/internal/figures/worker/autoresume",
                    json={"worker_id": WORKER_ID, "engine": engine, "detail": txt[:200]}, timeout=30)
            log(f"{engine} login ok again → wrapper {'lifted the pause' if r.get('cleared') else 'kept its state'}")
        except Exception as e:
            log(f"autoresume post failed: {e}")


def review_page_image(doc, page: int) -> Image.Image:
    return render(doc[page], REVIEW_DPI / 72)


def review_crop(img: Image.Image, c: dict) -> Image.Image:
    """Pilot geometry (cand2.py): the OCR block whole if ≤1,100 px tall at 200 dpi,
    else a ±450 px band around the word's estimated line; 12 px margin; long side
    ≤1,568 px. No bbox (pre-layout OCR): the whole page."""
    W, H = img.size
    if not c.get("bbox"):
        crop = img
    else:
        x0, y0, x1, y1 = c["bbox"]
        bx0, bx1, by0, by1 = x0 * W / 1000, x1 * W / 1000, y0 * H / 1000, y1 * H / 1000
        if (by1 - by0) > 1100:
            cy = by0 + (c.get("frac") or 0) * (by1 - by0)
            by0, by1 = max(by0, cy - 450), min(by1, cy + 450)
        crop = img.crop((int(max(0, bx0 - 12)), int(max(0, by0 - 12)),
                         int(min(W, bx1 + 12)), int(min(H, by1 + 12))))
    if max(crop.size) > REVIEW_LONG_PX:
        k = REVIEW_LONG_PX / max(crop.size)
        crop = crop.resize((max(1, int(crop.width * k)), max(1, int(crop.height * k))))
    return crop


def review_page_small(img: Image.Image) -> Image.Image:
    k = REVIEW_LONG_PX / max(img.size)
    return img.resize((int(img.width * k), int(img.height * k))) if k < 1 else img


def qwen_screen(png: bytes, c: dict) -> tuple:
    """(verdict, read, served model) from Qwen4 on /llm — the pilot's request with
    temperature 0 (P03: 0.7 was less stable and worse)."""
    body = {
        "model": RR.SCREEN_MODEL,
        "messages": [{"role": "user", "content": [
            {"type": "image_url", "image_url": {"url": "data:image/png;base64," + base64.b64encode(png).decode()}},
            {"type": "text", "text": RR.screen_text(c)}]}],
        "chat_template_kwargs": {"enable_thinking": False},
        "temperature": 0, "top_p": 0.8, "top_k": 20, "min_p": 0, "presence_penalty": 1.5,
        "max_tokens": 200, "response_format": {"type": "json_object"},
    }
    r = requests.post(REVIEW_LLM_URL, json=body, headers={"X-Client-ID": REVIEW_CLIENT_ID}, timeout=900)
    if r.status_code >= 400:
        raise RuntimeError(f"/llm {r.status_code}: {r.text[:200]}")
    out = r.json()
    msg = out["choices"][0]["message"].get("content") or ""
    m = re.search(r"\{.*\}", msg, re.S)
    v = json.loads(m.group()) if m else {}
    return str(v.get("verdict") or ""), str(v.get("read") or ""), out.get("model")


_taxa_cache: dict = {}


def taxon_index(name: str):
    if name not in _taxa_cache:
        _taxa_cache[name] = RR.TaxonIndex.load(os.path.join(REVIEW_TAXA_DIR, name + ".txt"))
    return _taxa_cache[name]


def qwen_taxa(text: str) -> list:
    """Words used as scientific names on one page (Qwen4, text only, temperature 0)."""
    body = {
        "model": RR.SCREEN_MODEL,
        "messages": [{"role": "user", "content": RR.TAXA_PROMPT + text}],
        "chat_template_kwargs": {"enable_thinking": False},
        "temperature": 0, "top_p": 0.8, "top_k": 20, "min_p": 0, "presence_penalty": 1.5,
        "max_tokens": 4000, "response_format": {"type": "json_object"},
    }
    r = requests.post(REVIEW_LLM_URL, json=body, headers={"X-Client-ID": REVIEW_CLIENT_ID}, timeout=900)
    if r.status_code >= 400:
        raise RuntimeError(f"/llm {r.status_code}: {r.text[:200]}")
    msg = r.json()["choices"][0]["message"].get("content") or ""
    m = re.search(r"\{.*\}", msg, re.S)
    return RR.taxa_words(json.loads(m.group()) if m else {})


def find_taxon_candidates(pages: list, item: dict, profile: dict, exclude: set, hb) -> tuple:
    """(candidates, stats) of the taxon_dict signal, or raises. Answers are kept per
    page text under WS_DIR/<file_hash>/review_taxa/ (0.3.26): a re-review of the
    same document asks Qwen only for pages whose text changed."""
    index = taxon_index(profile["taxa"])
    cache_dir = os.path.join(WS_DIR, item["file_hash"], "review_taxa")
    os.makedirs(cache_dir, exist_ok=True)
    names, t0, asked, reused = {}, time.monotonic(), 0, 0
    for pi, pg in enumerate(pages):
        k = RR.page_field(pg)
        if not k or len(pg[k]) < RR.TAXA_MIN_CHARS:
            continue
        text = RR.page_plain(pg[k])
        key = hashlib.sha256(f"{RR.TAXA_VERSION}\n{RR.TAXA_PROMPT}{text}".encode()).hexdigest()[:32]
        path = os.path.join(cache_dir, key + ".json")
        try:
            with open(path, encoding="utf-8") as f:
                names[pi] = json.load(f)
            reused += 1
            continue
        except (OSError, ValueError):
            pass
        if _stop or hb.cancelled:
            raise InterruptedError
        for attempt in range(3):
            try:
                names[pi] = qwen_taxa(text)
                break
            except Exception as e:
                if attempt == 2:
                    raise RuntimeError(f"qwen taxa p{pg.get('page', pi)}: {type(e).__name__}: {e}")
                time.sleep(10)
        with open(path + ".part", "w", encoding="utf-8") as f:
            json.dump(names[pi], f, ensure_ascii=False)
        os.replace(path + ".part", path)
        asked += 1
        llm_pause(item)
    cands = RR.taxon_candidates(pages, names, index, item["file_hash"], profile, exclude)
    return cands, {"taxa_pages": asked, "taxa_reused": reused, "taxa_names": sum(len(v) for v in names.values()),
                   "taxa_s": round(time.monotonic() - t0, 1), "taxon_dict": len(cands)}


def llm_pause(item: dict) -> None:
    """Backfill screens leave /llm room between requests (backfill_screen_pause_s, 0.3.26)."""
    p = item.get("_llm_pause") or 0
    end = time.monotonic() + p
    while not _stop and time.monotonic() < end:
        time.sleep(min(0.5, end - time.monotonic()))


def _png(img: Image.Image) -> bytes:
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


def review_screen(item: dict, profile: dict, pdf_path: str, jdir: str, hb) -> dict:
    with open(os.path.join(jdir, "input.json"), encoding="utf-8") as f:
        data = json.load(f)
    t0 = time.monotonic()
    cands = RR.find_candidates(data["pages"], item["file_hash"], profile)
    tstats = {}
    if profile.get("taxa"):
        try:
            extra, tstats = find_taxon_candidates(data["pages"], item, profile, {c["old"] for c in cands}, hb)
        except InterruptedError:
            return {"status": "release" if _stop else "failed", "error": "stopped during taxa"}
        except FileNotFoundError as e:
            return {"status": "failed", "error": f"taxon snapshot missing: {e}"}
        except Exception as e:
            return {"status": "failed", "error": str(e)[:300], "elapsed_s": round(time.monotonic() - t0, 1)}
        cands = RR.renumber(cands + extra)
    cached = {}
    if cands:
        cached = api("POST", "/internal/tasks/review/lookup",
                     json={"keys": [c["key"] for c in cands]}, timeout=120).get("verdicts") or {}
    model, asked = None, 0
    with open_pdf(pdf_path) as doc:
        n_pages = len(doc)
        page_img = (None, None)
        for c in cands:
            if c["key"] in cached:
                c["cached"] = cached[c["key"]]
                continue
            c["cached"] = None
            if _stop or hb.cancelled:
                return {"status": "release" if _stop else "failed", "error": "stopped during screen"}
            if c["page"] >= n_pages:
                c["screen"], c["screen_read"] = "NOT_VISIBLE", ""
                continue
            if page_img[0] != c["page"]:
                page_img = (c["page"], review_page_image(doc, c["page"]))
            png = _png(review_crop(page_img[1], c))
            for attempt in range(3):
                try:
                    c["screen"], c["screen_read"], model = qwen_screen(png, c)
                    llm_pause(item)
                    break
                except Exception as e:
                    if attempt == 2:
                        return {"status": "failed", "error": f"qwen screen: {type(e).__name__}: {e}"[:300],
                                "elapsed_s": round(time.monotonic() - t0, 1)}
                    time.sleep(10)
            asked += 1
    return {"status": "done", "elapsed_s": round(time.monotonic() - t0, 1), "model": model,
            "usage": {"screen_requests": asked, "cached": len(cached), **tstats},
            "result": {"phase": "screen", "candidates": cands, "models": {"screen": model},
                       "stats": {"candidates": len(cands), "asked": asked, "cached": len(cached), **tstats}}}


def run_claude(prompt: str, cwd: str, timeout: int) -> dict:
    """One headless call: Read tool only, no MCP servers, no settings files (no
    hooks/plugins of the login user), no saved session."""
    cmd = [CLAUDE_BIN, "-p", "--model", RR.FINAL_MODEL, "--output-format", "json",
           "--tools", "Read", "--allowedTools", "Read", "--strict-mcp-config",
           "--no-session-persistence", "--disable-slash-commands", "--setting-sources", ""]
    t0 = time.monotonic()
    code, out, err = _run(cmd, cwd, timeout, stdin=prompt, track=True)
    info = {"code": code, "elapsed": round(time.monotonic() - t0, 1), "stdout": out or "", "stderr": err or ""}
    try:
        info["json"] = json.loads(out or "")
    except Exception:
        info["json"] = None
    return info


def review_judge(item: dict, phase: str, pdf_path: str, jdir: str, work: str) -> dict:
    req = item["request"]
    with open(os.path.join(jdir, "screen.json"), encoding="utf-8") as f:
        by = {c["idx"]: c for c in json.load(f)["candidates"]}
    cands = [by[i] for i in req.get("idxs") or [] if i in by]
    if not cands:
        return {"status": "failed", "error": "no candidates for this batch"}
    reason = check_claude_login()
    if reason:
        return {"status": "fatal", "engine": "claude", "error": reason}
    paths = {}
    with open_pdf(pdf_path) as doc:
        n_pages = len(doc)
        for c in sorted(cands, key=lambda c: c["page"]):
            if c["page"] >= n_pages:
                continue
            if phase == "final":
                p = os.path.join(work, f"c{c['idx']:04d}.png")
                if not os.path.exists(p):
                    review_crop(review_page_image(doc, c["page"]), c).save(p)
            else:
                p = os.path.join(work, f"p{c['page']:04d}.png")
                if not os.path.exists(p):
                    review_page_small(review_page_image(doc, c["page"])).save(p)
            paths[c["idx"]] = p
    cands = [c for c in cands if c["idx"] in paths]
    head = RR.FINAL_PROMPT if phase == "final" else RR.REREAD_PROMPT
    prompt = RR.judge_text(head, cands, lambda c: paths[c["idx"]])
    with open(os.path.join(work, f"{item['key']}.prompt.txt"), "w") as f:
        f.write(prompt)
    info = run_claude(prompt, work, REVIEW_CLAUDE_TIMEOUT)
    if _stop:
        return {"status": "release", "error": "worker shutdown during claude call"}
    o = info["json"] or {}
    cost = o.get("total_cost_usd")
    model = next(iter(o.get("modelUsage") or {}), None) or RR.FINAL_MODEL
    base = {"elapsed_s": info["elapsed"], "model": model,
            "usage": {"cost_usd": cost, **(o.get("usage") or {})} if o else None}
    if info["code"] is None:
        return {"status": "failed", "error": f"claude timed out after {REVIEW_CLAUDE_TIMEOUT}s", **base}
    text = str(o.get("result") or "")
    if info["code"] or o.get("is_error") or not o:
        blob = (text + "\n" + info["stderr"]).lower()
        fatal = next((m for m in CLAUDE_FATAL if m in blob), None)
        if fatal:
            return {"status": "fatal", "engine": "claude", "error": f"claude: {fatal} — {text[:200]}", **base}
        return {"status": "failed", "error": f"claude exit {info['code']}: {(text or info['stderr'])[:200]}", **base}
    m = re.search(r"\[.*\]", text, re.S)
    try:
        arr = json.loads(m.group()) if m else None
    except Exception:
        arr = None
    want = {c["idx"] for c in cands}
    verdicts = [{"idx": v["i"], "verdict": str(v.get("verdict") or ""), "read": str(v.get("read") or "")}
                for v in (arr or []) if isinstance(v, dict) and v.get("i") in want]
    got = {v["idx"] for v in verdicts}
    # P03: a broken answer is retried once; after that the missing ones stay unjudged.
    if (not verdicts or got != want) and item.get("attempt", 1) < 2:
        return {"status": "failed", "error": f"claude answer covered {len(got)}/{len(want)} items", **base}
    return {"status": "done", **base,
            "result": {"phase": phase, "verdicts": verdicts, "cost_usd": cost, "model": model,
                       "missing": sorted(want - got)}}


def process_review(item: dict, pdf_path: str) -> dict:
    req = item["request"]
    phase = req.get("phase")
    profile = RR.resolve_profile(req.get("profile"))
    mine = RR.review_version(profile) if profile else None
    if mine is None or mine != req.get("review_version"):
        return {"status": "failed",
                "error": f"review rules mismatch: wrapper {req.get('review_version')} vs worker {mine} "
                         f"— copy wrapper/review_rules.py next to figures_worker.py"}
    jdir = os.path.join(REVIEW_DIR, item["job_id"])
    if not os.path.exists(os.path.join(jdir, "input.json")):
        return {"status": "failed", "error": f"review input missing: {jdir}"}
    work = os.path.join(WS_DIR, item["file_hash"], "review", item["job_id"])
    os.makedirs(work, exist_ok=True)
    hb = Heartbeat(item["item_id"])
    hb.start()
    try:
        if phase == "screen":
            return review_screen(item, profile, pdf_path, jdir, hb)
        if phase in ("final", "reread"):
            return review_judge(item, phase, pdf_path, jdir, work)
        return {"status": "failed", "error": f"unknown review phase {phase!r}"}
    finally:
        hb.stop()


# ── one item ──────────────────────────────────────────────────────────────────

def build_prompt(instructions: str, payload: dict) -> str:
    return (instructions.rstrip() + "\n\n=== INPUT (JSON) ===\n"
            + json.dumps(payload, ensure_ascii=False, indent=1) + "\n")


def process(item: dict) -> dict:
    """Returns the payload to POST as the item's result."""
    kind = item["kind"]
    req = item["request"]
    prompt = item["prompt"]
    options = item.get("options") or {}
    model = options.get("model") or DEFAULT_MODEL
    effort = options.get("effort") or "high"
    # The wrapper's pdf_path is a container path; resolve against our own PDF_DIR.
    pdf_path = os.path.join(PDF_DIR, f"{item['file_hash']}.pdf")
    if not os.path.exists(pdf_path):
        return {"status": "failed", "error": f"pdf_missing: {pdf_path}"}
    attempt = item.get("attempt", 1)

    if kind == "review":
        return process_review(item, pdf_path)

    reason = check_login()
    if reason:
        return {"status": "fatal", "error": reason}

    if kind in ("detect", "link"):
        root = ensure_workspace(item["file_hash"], item["ocr_digest"], pdf_path)
        item_dir = os.path.join(root, "items", item["item_id"])
        os.makedirs(item_dir, exist_ok=True)
        cwd, images = root, []
        with open_pdf(pdf_path) as doc:
            n_pages = len(doc)
        payload = {"kind": kind, "item": req,
                   "workspace": {"pdf_pages": n_pages, "page_numbering": "0-based",
                                 "text_dir": "text/", "all_text": "text/all.txt",
                                 "pages_dir": "pages/", "page_dpi": PAGE_DPI}}
        if kind == "detect":
            page = req["page"]
            if page >= n_pages:
                return {"status": "failed", "error": f"page {page} out of range ({n_pages} pages)"}
            target = os.path.join(item_dir, "target.png")
            tinfo = render_target(pdf_path, page, hint_boxes_of(req), target)
            rel = os.path.relpath(target, root)
            payload["target_image"] = {"path": rel, **tinfo,
                                       "hint_box_index_note": "red boxes are numbered in hint_boxes order" if tinfo["hint_boxes_drawn"] > 1 else ""}
            images = [rel]
        with open(os.path.join(item_dir, "figure.json"), "w") as f:
            json.dump(payload, f, ensure_ascii=False, indent=1)
        run_dir = os.path.join(item_dir, "run", f"a{attempt}")
    else:  # panels
        item_dir = os.path.join(WS_DIR, item["file_hash"], "panels", item["item_id"])
        os.makedirs(item_dir, exist_ok=True)
        with open_pdf(pdf_path) as doc:
            n_pages = len(doc)
        if req["page"] >= n_pages:
            return {"status": "failed", "error": f"page {req['page']} out of range ({n_pages} pages)"}
        dpi = int(options.get("dpi") or 216)
        fig_png = os.path.join(item_dir, "figure.png")
        rinfo = render_crop(pdf_path, req["page"], req["bbox_page_1000"], dpi, fig_png)
        payload = {"kind": kind, "item": req,
                   "image": {"path": "figure.png", **rinfo},
                   # astra_panels.py contract names, so the fsis prompt works unchanged
                   "image_width": rinfo["width"], "image_height": rinfo["height"],
                   "original_caption": req.get("caption", ""),
                   "existing_subfigures": req.get("entries", [])}
        cwd, images = item_dir, ["figure.png"]
        run_dir = os.path.join(item_dir, "run", f"a{attempt}")

    text = build_prompt(prompt["instructions"], payload)
    hb = Heartbeat(item["item_id"])
    hb.start()
    try:
        info = run_codex(cwd, text, prompt["schema"], images, model, effort,
                         SESSION_TIMEOUT[kind], run_dir)
    finally:
        hb.stop()
    base = {"elapsed_s": info["elapsed"], "usage": info["usage"] or None, "model": model}
    if info.get("aborted"):
        return {"status": "release", "error": "worker shutdown during session", **base}
    # A completed turn is never fatal; otherwise look only at codex's error events and stderr.
    fr = None if (info["code"] == 0 and info["turn_ok"]) else fatal_reason(error_text(info["stdout"]), info["stderr"])
    if fr:
        return {"status": "fatal", "error": f"codex: {fr} — {run_dir}", **base}
    if info.get("stalled"):
        return {"status": "failed",
                "error": f"stalled: no codex output for {IDLE_TIMEOUT}s (stream hang) — {run_dir}", **base}
    if info.get("timed_out") or info["code"] is None:
        return {"status": "budget_exhausted",
                "error": f"session exceeded {SESSION_TIMEOUT[kind]}s — {run_dir}", **base}
    # codex's own reason (turn.failed / error event) first — stderr's last line is usually
    # model-refresh noise, which left errors blank (2026-10-20: "Selected model is at capacity").
    why = _turn_err_message(info["turn_err"])
    if info["code"]:
        tail = _strip_noise(info["stderr"]).strip().splitlines()[-1:] or [""]
        return {"status": "failed", "error": f"codex exit {info['code']}: {(why or tail[0])[:200]} — {run_dir}", **base}
    if info["turn_err"] or not info["turn_ok"]:
        return {"status": "failed",
                "error": f"codex turn failed/incomplete{': ' + why[:200] if why else ''} — {run_dir}", **base}
    if not isinstance(info["response"], dict):
        return {"status": "failed", "error": f"no JSON object in response — {run_dir}", **base}
    errs = schema_errors(info["response"], prompt["schema"])
    if errs:
        return {"status": "failed", "error": "schema: " + "; ".join(errs) + f" — {run_dir}", **base}
    return {"status": "done", "result": info["response"], **base}


# ── main loop ─────────────────────────────────────────────────────────────────

def _sleep(seconds: float, state: str = "sleeping") -> None:
    set_status(state, next_call_at=time.time() + seconds)
    if state == "sleeping":
        try:
            with open(NEXT_CALL_FILE, "w") as f:
                f.write(str(time.time() + seconds))
        except OSError:
            pass
    end = time.monotonic() + seconds
    while not _stop and time.monotonic() < end:
        time.sleep(min(5, end - time.monotonic()))


def main() -> int:
    global _stop
    if not TOKEN:
        log("FIGURES_WORKER_TOKEN is not set"); return 2
    os.makedirs(WS_DIR, exist_ok=True)

    def _sig(*_):
        global _stop
        _stop = True
        p = _current_proc
        if p is not None and p.poll() is None:
            try:
                os.killpg(p.pid, signal.SIGKILL)
            except OSError:
                pass
    signal.signal(signal.SIGTERM, _sig)
    signal.signal(signal.SIGINT, _sig)
    log(f"figures_worker {VERSION} id={WORKER_ID} wrapper={WRAPPER_URL} ws={WS_DIR} codex={shutil.which(CODEX_BIN)}")
    set_status("idle")
    sweep_workspaces()
    last_sweep = time.monotonic()
    # A restart must not skip the pacing interval the previous process was in.
    try:
        remaining = float(open(NEXT_CALL_FILE).read()) - time.time()
        if remaining > 0:
            log(f"honouring previous interval: {int(remaining)}s left")
            _sleep(min(remaining, 3600))
    except (OSError, ValueError):
        pass
    while not _stop:
        if time.monotonic() - last_sweep > 86400:
            sweep_workspaces(); last_sweep = time.monotonic()
        try:
            c = api("POST", "/internal/figures/claim", json={"worker_id": WORKER_ID})
        except Exception as e:
            log(f"claim failed: {e}"); _sleep(POLL_INTERVAL, "idle"); continue
        item = c.get("item")
        interval = int(c.get("min_interval_s") or 300)
        if not item:
            w = c.get("worker") or {}
            if w.get("state") == "paused":
                log(f"paused by wrapper: {w.get('paused_reason')} — waiting for /figures/worker/resume")
            maybe_auto_resume(w)
            _sleep(POLL_INTERVAL, "idle")
            continue
        log(f"claim {item['kind']} {item['key']} job={item['job_id'][:8]} attempt={item['attempt']} client={item['client_id']}")
        if item.get("priority") == "backfill":
            item["_llm_pause"] = float((c.get("worker") or {}).get("backfill_screen_pause_s") or 0)
        set_status("running")
        try:
            res = process(item)
        except Exception as e:
            res = {"status": "failed", "error": f"worker exception: {type(e).__name__}: {e}"}
        log(f"  → {res['status']} {res.get('elapsed_s', '')}s {(res.get('error') or '')[:160]}")
        try:
            if res["status"] == "release":
                api("POST", f"/internal/figures/items/{item['item_id']}/release",
                    json={"reason": res.get("error")}, timeout=30)
                break
            api("POST", f"/internal/figures/items/{item['item_id']}/result", json=res, timeout=120)
        except Exception as e:
            log(f"result post failed: {e}")
        if res["status"] == "fatal":
            _sleep(POLL_INTERVAL, "idle")
        elif item["kind"] == "review":
            # min_interval_s paces codex sessions; review is paced at claim time
            # (backfill_interval_s, one screen at a time), so poll again right away.
            _sleep(2)
        else:
            _sleep(interval)
    set_status("idle")
    log("stopped")
    return 0


if __name__ == "__main__":
    sys.exit(main())
