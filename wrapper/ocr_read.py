"""Read one page image with chandra, re-reading when the answer is cut (devlog 075).

At temperature 0 about 3% of pages fall into an endless repeat (a table cell, a
number) and only stop at the output limit. A cut page is read again at a higher
temperature; if every reading is cut the best one is kept and flagged.
"""
import json
import os
import re
import zlib

PROMPT = "Extract all text from this page in markdown."

# Temperature 0 unless overridden: without the field vLLM samples at 1.0 (devlog 074).
FIRST_TEMPERATURE = float(os.getenv("OCR_TEMPERATURE", "0"))
# (temperature, top_p) per reading. Of 18 pages that looped at 0, 0.2 finished 8, 0.3 12, 1.0 17.
READINGS = [(FIRST_TEMPERATURE, 1.0), (0.3, 0.9), (1.0, 1.0)]
# 0 = send no max_tokens, so vLLM allows whatever the context leaves (max-model-len minus image and prompt).
# A fixed number would make vLLM reject (HTTP 400) the pages whose image is large.
MAX_TOKENS = int(os.getenv("OCR_MAX_TOKENS", "0"))

# A finished page repeats legitimately (empty table cells): at most 2,282 chars in 7,500 pages checked.
LOOP_CHARS = 3000
_MATCH = 400        # chars that must equal the chars one period earlier
_MAX_PERIOD = 1000
_CHECK_EVERY = 500  # new chars between two checks while streaming


class BackendDown(Exception):
    """Worth sending the same request again (backend restarting, stream broken)."""


def loops(text: str) -> bool:
    """Does the text end in LOOP_CHARS or more (and 3+ copies) of one repeated unit?"""
    s = text[-4 * _MAX_PERIOD:]
    if len(s) < LOOP_CHARS:
        return False
    tail = s[-_MATCH:]
    for n in range(1, _MAX_PERIOD + 1):
        if s[-_MATCH - n:-n] == tail:
            need = max(LOOP_CHARS, 3 * n)
            return len(s) >= need and s[-need + n:] == s[-need:-n]
    return False


def content_size(markdown: str) -> int:
    """Rough amount of distinct content: compressed size of the text, so repeats count for little."""
    return len(zlib.compress(re.sub(r"<[^>]*>?", " ", markdown).encode()))


def choose(readings: list[dict]) -> dict | None:
    """The finished reading, unless it holds under half of what a cut one had; None = read again."""
    last = readings[-1]
    if last["finish"] == "stop":
        most = max((content_size(r["markdown"]) for r in readings[:-1]), default=0)
        if content_size(last["markdown"]) * 2 >= most:
            return last
    return None


async def read_once(client, url: str, model: str, b64: str, temperature: float, top_p: float,
                    stop_on_loop: bool, key: str = "", timeout=None) -> dict:
    """One streamed reading → {markdown, finish: stop|length|loop, temperature}.

    Streaming lets a loop be dropped early (closing the stream aborts it in vLLM) and
    keeps nginx's 300 s read timeout from killing long pages.
    """
    body = {"model": model, "stream": True, "temperature": temperature, "top_p": top_p,
            "messages": [{"role": "user", "content": [
                {"type": "text", "text": PROMPT},
                {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}}]}]}
    if MAX_TOKENS:
        body["max_tokens"] = MAX_TOKENS
    extra = {"headers": {"Authorization": f"Bearer {key}"}} if key else {}
    if timeout:
        extra["timeout"] = timeout
    text, finish, pending = "", None, 0
    async with client.stream("POST", f"{url}/v1/chat/completions", json=body, **extra) as resp:
        if resp.status_code in (502, 503):
            raise BackendDown(f"HTTP {resp.status_code}")
        if resp.status_code >= 400:
            await resp.aread()
            resp.raise_for_status()
        async for line in resp.aiter_lines():
            if not line.startswith("data:"):
                continue
            data = line[5:].strip()
            if data == "[DONE]":
                break
            chunk = json.loads(data)
            if chunk.get("error"):
                raise BackendDown(f"stream error: {str(chunk['error'])[:200]}")
            if not chunk.get("choices"):
                continue
            choice = chunk["choices"][0]
            piece = (choice.get("delta") or {}).get("content") or ""
            text += piece
            pending += len(piece)
            finish = choice.get("finish_reason") or finish
            if stop_on_loop and not finish and pending >= _CHECK_EVERY:
                pending = 0
                if loops(text):
                    finish = "loop"
                    break
    if finish is None:
        raise BackendDown("stream ended early")
    text = re.sub(r"^\s*<think>\s*</think>\s*", "", text)  # llama.cpp --reasoning-format none
    return {"markdown": text, "finish": finish, "temperature": temperature}


def best_cut(readings: list[dict]) -> dict:
    """No reading was accepted: keep the one with the most distinct content."""
    return max(readings, key=lambda r: content_size(r["markdown"]))
