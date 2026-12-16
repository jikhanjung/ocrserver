"""Extra OCR backends on other hosts, next to the local chandra (devlog 076).

OCR_REMOTE_BACKENDS is a JSON list, kept in the deploy's .env (addresses and keys stay out of the repo):
  [{"name": "gpu2", "url": "http://host:port", "key": "...", "model": "chandra", "label": "chandra-ocr-2 Q8_0", "slots": 1}]
A remote speaks the OpenAI chat API (vLLM or llama.cpp) and GET /health. It may vanish at any time:
the page it was reading goes back to the queue and another backend reads it from the start.
"""
import json
import os
import time

import httpx

# Seconds a remote gets no page after it failed one, even if /health answers.
COOLDOWN_S = float(os.getenv("OCR_REMOTE_COOLDOWN_S", "60"))
# read = longest silence in the stream (image encoding comes before the first token)
TIMEOUT = httpx.Timeout(connect=5, read=float(os.getenv("OCR_REMOTE_READ_TIMEOUT_S", "180")), write=60, pool=60)


class RemoteLost(Exception):
    """The remote did not deliver this page; read it elsewhere."""


class Backend:
    def __init__(self, name: str, url: str, model: str, label: str = "", slots: int = 1, key: str = "",
                 remote: bool = True) -> None:
        self.name, self.url, self.model = name, url.rstrip("/"), model
        self.label, self.slots, self.key, self.remote = label or model, max(1, int(slots)), key, remote
        self.healthy = False      # last /health
        self.blocked_until = 0.0
        self.inflight = 0

    @property
    def up(self) -> bool:
        return self.healthy and time.time() >= self.blocked_until

    def failed(self) -> None:
        self.blocked_until = time.time() + COOLDOWN_S

    def status(self) -> dict:
        """For /api/services: no address, no key."""
        return {"status": "ok" if self.up else "down", "label": self.label,
                "slots": self.slots, "inflight": self.inflight}


def load_remotes(raw: str) -> list[Backend]:
    """A broken setting must not keep the OCR service from starting."""
    if not raw.strip():
        return []
    try:
        out = [Backend(**{k: b[k] for k in ("name", "url", "model", "label", "slots", "key") if k in b})
               for b in json.loads(raw)]
    except Exception as e:
        print(f"[backends] OCR_REMOTE_BACKENDS ignored: {type(e).__name__}", flush=True)
        return []
    print(f"[backends] remote: {', '.join(f'{b.name} x{b.slots}' for b in out)}", flush=True)
    return out
