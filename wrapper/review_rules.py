"""OCR review rules (PaperMeister P03, devlog 069) — standard library only.

One file, two users:
  * the wrapper (container) — profiles, versions, cache keys, labels, finalize/apply;
  * the host worker (scripts/figures_worker.py) — candidate finding, prompts, labels.
The deploy copies this file next to the worker (/srv/ocrserver/scripts/review_rules.py);
the wrapper puts REVIEW_VERSION into every item and the worker refuses a mismatch,
so a half-done deploy fails loudly instead of judging with other rules.

Pipeline per document:
  candidates (doc-internal consistency + inflection filter, FILTER_VERSION)
  → screen: Qwen4 vision on /llm, temperature 0, one candidate per request
  → final: Opus (`claude -p`) for screen != "ocr" or needs_opus, 20 per call
  → reread: Opus on the whole page for final == REREAD, 5 per call.
Offsets are Unicode code-point positions in pages[].markdown (HTML divs included).
"""
import difflib
import hashlib
import re
from collections import Counter

# Bump JUDGE_VERSION when prompts, models, screen settings or routing (needs_opus)
# change: cached verdicts are keyed by it. FILTER_VERSION covers only which words
# become candidates — changing it reuses every verdict still asked the same way.
JUDGE_VERSION = "j1"
FILTER_VERSION = "f1"

SCREEN_MODEL = "qwen"          # /llm alias; the response names the served model
FINAL_MODEL = "opus"           # claude -p --model
FINAL_BATCH = 20
REREAD_BATCH = 5

# Profiles: domain rules on top of the general ones. A profile names its base;
# sub-profiles ("paleo.trilobita", …) can be added later with base "paleo".
# Every profile in the chain (name@version) goes into the cache key.
PROFILES = {
    "default": {"base": None, "version": "1"},
    # P03 "needs_opus": a capitalised word with a taxon ending goes to Opus even
    # when the screen says the OCR is right (the endings the pilot measured).
    "paleo": {"base": "default", "version": "1",
              "taxon_endings": ("idae", "inae", "oidea", "acea", "ida", "ina", "ella",
                                "ites", "aspis", "ops", "urus")},
}


def resolve_profile(name: str | None) -> dict | None:
    """Merged rules of `name` and its bases, or None if unknown."""
    name = name or "default"
    chain, n = [], name
    while n:
        p = PROFILES.get(n)
        if p is None or n in chain:
            return None
        chain.append(n)
        n = p.get("base")
    rules: dict = {}
    for n in reversed(chain):
        rules.update({k: v for k, v in PROFILES[n].items() if k not in ("base", "version")})
    return {"name": name, "id": "+".join(f"{n}@{PROFILES[n]['version']}" for n in reversed(chain)),
            "taxon_endings": tuple(rules.get("taxon_endings", ()))}


def review_version(profile: dict) -> str:
    return f"{JUDGE_VERSION}/{FILTER_VERSION}/{profile['id']}"


def cache_key(file_hash: str, page: int, old: str, cand: str, n: int, profile: dict) -> str:
    """(pdf_sha256, page, old, cand, n, judge_version) — the profile is part of the
    judge side. No offset: it moves with whitespace or HTML elsewhere on the page."""
    return hashlib.sha256(
        f"{file_hash}|{page}|{old}|{cand}|{n}|{JUDGE_VERSION}|{profile['id']}".encode()).hexdigest()[:32]


# ── tokenizing (as PaperMeister textlayer_fix.ocr_words, which the pilot used) ──

SKIP_BLOCKS = frozenset({"Image", "Figure", "Diagram", "Table"})
_WORD = re.compile(r"[^\W\d_]+(?:[-'’][^\W\d_]+)*")
_BLOCK = re.compile(r'<div[^>]*data-label="([^"]+)"[^>]*>(.*?)</div>', re.S)
_TAG = re.compile(r"<[^>]+>|&[a-zA-Z#0-9]+;")
_BBOX = re.compile(r'<div[^>]*data-bbox="(\d+) (\d+) (\d+) (\d+)"[^>]*>')


def page_field(page: dict) -> str | None:
    for key in ("markdown", "text"):
        if isinstance(page.get(key), str) and page[key]:
            return key
    return None


def ocr_words(html: str) -> list:
    """(word, offset in html, block label) for text blocks, in order."""
    out = []
    for b in _BLOCK.finditer(html):
        if b.group(1) in SKIP_BLOCKS:
            continue
        start, body, pos = b.start(2), b.group(2), 0
        for m in _TAG.finditer(body + "<>"):
            for w in _WORD.finditer(body[pos:m.start()]):
                out.append((w.group(), start + pos + w.start(), b.group(1)))
            pos = m.end()
    return out


# ── candidates (pilot cand2.py) ───────────────────────────────────────────────

SUFFIX = {"s", "es", "ed", "d", "ly", "al", "e", "n", "en", "er", "ing", "ion", "ions", "ic", "ical",
          "ae", "a", "um", "i", "us", "ally", "ness", "ment", "ments", "ity", "ies", "y", "ers",
          "ings", "ated", "ate", "ation"}


def _norm(w: str) -> str:
    return (w.replace("isation", "ization").replace("ise", "ize").replace("our", "or")
            .replace("ae", "e").replace("æ", "e"))


def inflection(a: str, b: str) -> bool:
    """Word forms of one another (or case only): not worth judging."""
    a, b = a.lower(), b.lower()
    if a == b:
        return True
    if a.startswith(b) or b.startswith(a):
        return (a[len(b):] or b[len(a):]) in SUFFIX
    return _norm(a) == _norm(b) or _norm(a).rstrip("s") == _norm(b).rstrip("s")


def _clean_text(s: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>|&[a-z#0-9]+;", " ", s))


def _context(html: str, off: int, word: str, span: int = 120) -> tuple:
    """(plain context, context with the word marked ⟦ ⟧). Partial tags cut by the
    window are dropped (the pilot left `ata-bbox="…"` fragments in)."""
    a, b = max(0, off - span), off + len(word) + span
    left, right = html[a:off], html[off + len(word):b]
    lt, gt = html.rfind("<", 0, a), html.rfind(">", 0, a)
    if lt > gt:                      # window starts inside a tag
        left = left[left.find(">") + 1:] if ">" in left else ""
    right = re.sub(r"<[^>]*$", "", right)
    left_t, right_t = _clean_text(left).lstrip(), _clean_text(right).rstrip()
    return (left_t + word + right_t).strip(), (left_t + "⟦" + word + "⟧" + right_t).strip()


def needs_opus(word: str, italic: bool, profile: dict) -> bool:
    if len(word) >= 3 and word.isupper():
        return True
    if italic:
        return True
    ends = profile.get("taxon_endings") or ()
    return bool(ends) and word[:1].isupper() and word.lower().endswith(ends)


def find_candidates(pages: list, file_hash: str, profile: dict) -> list:
    """Doc-internal consistency: a 7+ letter word that occurs once ↔ a similar word
    occurring 3+ times (same first letter, length ±2, ratio ≥ 0.85), minus word
    forms of each other. Returns dicts in document order with everything the
    screen, the judges and apply need."""
    counts: Counter = Counter()
    first: dict = {}
    words_by_page: dict = {}
    for pi, pg in enumerate(pages):
        k = page_field(pg)
        if not k:
            continue
        ws = ocr_words(pg[k])
        words_by_page[pi] = ws
        for w, off, _ in ws:
            if len(w) >= 7 and w.isalpha():
                counts[w] += 1
                first.setdefault(w, (pi, off))
    freq = {w: n for w, n in counts.items() if n >= 3}
    pairs = []
    for w, n in counts.items():
        if n > 1 or w in freq:
            continue
        for f in freq:
            if (abs(len(f) - len(w)) <= 2 and f[0].lower() == w[0].lower() and f.lower() != w.lower()
                    and difflib.SequenceMatcher(None, w.lower(), f.lower()).ratio() >= 0.85):
                if not inflection(w, f):
                    pairs.append((w, f, freq[f]))
                break
    out = []
    for w, f, fn in pairs:
        pi, off = first[w]
        pg = pages[pi]
        field = page_field(pg)
        html = pg[field]
        page = pg.get("page", pi)
        n = 1 + sum(1 for x, o, _ in words_by_page[pi] if x == w and o < off)
        bbox, frac = None, None
        ms = [m for m in _BBOX.finditer(html) if m.start() < off]
        if ms:
            m = ms[-1]
            bbox = [int(v) for v in m.groups()]
            end = html.find("</div>", m.end())
            full = re.sub(r"<[^>]+>", "", html[m.end():end if end > 0 else len(html)])
            frac = round(len(re.sub(r"<[^>]+>", "", html[m.end():off])) / max(len(full), 1), 4)
        ctx, mctx = _context(html, off, w)
        italic = html.rfind("<i>", 0, off) > html.rfind("</i>", 0, off)
        key = cache_key(file_hash, page, w, f, n, profile)
        a, b = (w, f) if int(key[0], 16) % 2 == 0 else (f, w)   # A/B order fixed per candidate
        out.append({"idx": len(out), "page": page, "page_index": pi, "field": field, "offset": off,
                    "n": n, "old": w, "cand": f, "cand_n": fn, "signal": "consistency",
                    "bbox": bbox, "frac": frac, "ctx": ctx, "mctx": mctx, "italic": italic,
                    "needs_opus": needs_opus(w, italic, profile), "A": a, "B": b, "key": key})
    out.sort(key=lambda c: (c["page_index"], c["offset"]))
    for i, c in enumerate(out):
        c["idx"] = i
    return out


# ── prompts (pilot judge2.py / qwen_screen.py) ────────────────────────────────

_LETTERS = ("decide what is actually printed there, letter for letter (case and diacritics matter; "
            "ligatures æ œ count as printed).\n")
_SCREEN_RULES = ("You check the OCR of scientific papers against the page image.\n"
                 "Find the word marked ⟦ ⟧ in the given OCR context (the context itself may contain OCR "
                 "errors) in the image, and " + _LETTERS)
_CLAUDE_RULES = ("You check the OCR of scientific papers against the page image.\n"
                 "For each item: Read the image file, find the word marked ⟦ ⟧ in the given OCR context "
                 "(the context itself may contain OCR errors), and " + _LETTERS)

SCREEN_PROMPT = _SCREEN_RULES + (
    'Answer "A" or "B" if one option matches the print exactly, "NEITHER" if the print differs from both '
    '(give your transcription), "NOT_VISIBLE" if you cannot find or read the word in the image.\n'
    'Reply with ONLY a JSON object: {"verdict": "A"|"B"|"NEITHER"|"NOT_VISIBLE", "read": "<exactly what is printed>"}.\n')

FINAL_PROMPT = _CLAUDE_RULES + (
    'You are the final judge; a wrong correction is worse than none. Answer "A" or "B" if one option matches '
    'the print exactly, "NEITHER" if the print differs from both (give your transcription).\n'
    'If you are not certain — the word is not in the image, it is cut off, too small or blurred, or you are '
    'guessing — answer "REREAD"; you will then be shown the whole page.\n'
    'Reply with ONLY a JSON array: {"i": <id>, "verdict": "A"|"B"|"NEITHER"|"REREAD", '
    '"read": "<exactly what is printed, or empty>"}.\n')

REREAD_PROMPT = _CLAUDE_RULES + (
    "This is a second look: the image is the WHOLE PAGE. Locate the passage from the context, then read the "
    "marked word carefully. You are the final judge; a wrong correction is worse than none.\n"
    'Answer "A" or "B" if one option matches the print exactly, "NEITHER" if it differs from both (give your '
    'transcription), "NOT_VISIBLE" if you still cannot read it with confidence.\n'
    'Reply with ONLY a JSON array: {"i": <id>, "verdict": "A"|"B"|"NEITHER"|"NOT_VISIBLE", '
    '"read": "<exactly what is printed, or empty>"}.\n')


def screen_text(c: dict) -> str:
    return f'{SCREEN_PROMPT}\ncontext: {c["mctx"]}\nA = {c["A"]}\nB = {c["B"]}'


def judge_text(head: str, cands: list, image_of) -> str:
    """One claude -p prompt for a batch; image_of(c) → absolute path of its image."""
    return head + "\n" + "\n".join(
        f'Item {c["idx"]}: image {image_of(c)}\n  context: {c["mctx"]}\n  A = {c["A"]}\n  B = {c["B"]}'
        for c in cands)


# ── labels ────────────────────────────────────────────────────────────────────

_EDGE_PUNCT = ".,;:()[]\"'"


def clean_read(s) -> str:
    """P03 "받아 적기 정리": drop line-end hyphen + break, inner whitespace and
    leading/trailing punctuation. Accents, case and æ œ stay."""
    s = str(s or "").replace("-\r\n", "").replace("-\n", "")
    s = re.sub(r"\s+", "", s)
    return s.strip(_EDGE_PUNCT)


def _sim(a: str, b: str) -> float:
    return difflib.SequenceMatcher(None, a.lower(), b.lower()).ratio()


def label(verdict, read, c: dict) -> str:
    """ocr | cand | NEITHER | NOT_VISIBLE | REREAD | '' (no answer).
    The cleaned transcription wins over an A/B answer when it equals old or cand."""
    v = (verdict or "").upper()
    r = clean_read(read)
    if v in ("A", "B", "NEITHER"):
        if r and r == c["old"]:
            return "ocr"
        if r and r == c["cand"]:
            return "cand"
        if v in ("A", "B"):
            return "ocr" if c[v] == c["old"] else "cand"
        return "NEITHER" if r and max(_sim(r, c["old"]), _sim(r, c["cand"])) >= 0.6 else "NOT_VISIBLE"
    if v in ("NOT_VISIBLE", "REREAD"):
        return v
    return ""


def outcome(lab: str, read, c: dict) -> tuple:
    """(item status, new text or None) for a final label."""
    if lab == "ocr":
        return "kept", None
    if lab == "cand":
        return "applied", c["cand"]
    if lab == "NEITHER":
        r = clean_read(read)
        if (r and "<" not in r and "&" not in r
                and max(_sim(r, c["old"]), _sim(r, c["cand"])) >= 0.6):
            return "applied", r
        return "unreadable", None
    if lab == "NOT_VISIBLE":
        return "unreadable", None
    return "unjudged", None


def apply_edits(html: str, edits: list) -> tuple:
    """edits: [{offset, old, new, ...}] on one page. Replaces each `old` at its
    offset when it is still there (else status 'stale'). Returns (new html,
    {offset: new_offset or None})."""
    out, pos, delta, where = [], 0, 0, {}
    for e in sorted(edits, key=lambda e: e["offset"]):
        off, old, new = e["offset"], e["old"], e["new"]
        if off < pos or html[off:off + len(old)] != old:
            where[off] = None
            continue
        out.append(html[pos:off])
        out.append(new)
        where[off] = off + delta
        delta += len(new) - len(old)
        pos = off + len(old)
    out.append(html[pos:])
    return "".join(out), where
