#!/usr/bin/env python3
"""Snapshot of taxon names for the OCR review `taxon_dict` signal (wrapper 0.3.25, devlog 070).

Pulls every taxon name (all ranks) of the given SCODA packages through a SCODA MCP
server (streamable HTTP, tool `search_taxa`, prefix sweep) and writes one name per
line to OUT_DIR/<name>.txt. The review worker loads REVIEW_TAXA_DIR/<taxa>.txt,
where <taxa> is the profile's `taxa` in wrapper/review_rules.py — a new snapshot
gets a new name there, so review_version changes with it.

    python3 scripts/review_taxa_snapshot.py --mcp http://<scoda-host>/mcp \\
        --out /srv/ocrserver/review_taxa --name scoda-20261215

Standard library only (runs on the host without the venv).
"""
import argparse
import json
import os
import string
import sys
import time
import urllib.request

PACKAGES = ("trilobita", "brachiopoda", "bryozoa", "chelicerata", "coelenterata", "echinodermata",
            "graptolithina", "hexapoda", "mollusca", "ostracoda", "porifera")


class Mcp:
    def __init__(self, url: str):
        self.url, self.id, self.sid = url, 0, None
        self._rpc("initialize", {"protocolVersion": "2025-03-26", "capabilities": {},
                                 "clientInfo": {"name": "ocrserver-review-taxa", "version": "1"}})
        self._post({"jsonrpc": "2.0", "method": "notifications/initialized"})

    def _post(self, body: dict):
        h = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream"}
        if self.sid:
            h["Mcp-Session-Id"] = self.sid
        req = urllib.request.Request(self.url, data=json.dumps(body).encode(), headers=h, method="POST")
        with urllib.request.urlopen(req, timeout=60) as r:
            self.sid = r.headers.get("Mcp-Session-Id") or self.sid
            return r.read().decode()

    def _rpc(self, method: str, params: dict) -> dict:
        self.id += 1
        t = self._post({"jsonrpc": "2.0", "id": self.id, "method": method, "params": params})
        if "data:" in t[:200]:
            t = next(line[5:] for line in t.splitlines() if line.startswith("data:"))
        out = json.loads(t)
        if "error" in out:
            raise RuntimeError(out["error"])
        return out["result"]

    def call(self, tool: str, **args) -> dict:
        res = self._rpc("tools/call", {"name": tool, "arguments": args})
        return res.get("structuredContent") or json.loads(res["content"][0]["text"])


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--mcp", required=True, help="SCODA MCP endpoint URL")
    ap.add_argument("--out", required=True)
    ap.add_argument("--name", required=True, help="snapshot name = profile `taxa` value")
    ap.add_argument("--packages", default=",".join(PACKAGES))
    a = ap.parse_args()
    m = Mcp(a.mcp)
    versions = {p["name"]: p.get("version") for p in m.call("list_packages").get("packages", [])}
    names, calls = set(), 0

    def sweep(pkg: str, prefix: str) -> None:
        nonlocal calls
        r = m.call("search_taxa", name=prefix, match="prefix", package=pkg, limit=200)
        calls += 1
        names.update(x["name"] for x in r["results"])
        if len(r["results"]) >= 200:
            for ch in string.ascii_lowercase:
                sweep(pkg, prefix + ch)

    pkgs = [p for p in a.packages.split(",") if p]
    for pkg in pkgs:
        t, n0 = time.time(), len(names)
        for ch in string.ascii_uppercase:
            sweep(pkg, ch)
        print(f"{pkg} {versions.get(pkg)}: +{len(names) - n0} names ({time.time() - t:.0f}s)", flush=True)
    os.makedirs(a.out, exist_ok=True)
    path = os.path.join(a.out, a.name + ".txt")
    with open(path + ".part", "w", encoding="utf-8") as f:
        f.write(f"# {a.name}: SCODA taxon names, {time.strftime('%Y-%m-%d', time.gmtime())}, "
                + ", ".join(f"{p} {versions.get(p)}" for p in pkgs) + "\n")
        f.writelines(n + "\n" for n in sorted(names))
    os.replace(path + ".part", path)
    print(f"{len(names)} names, {calls} calls → {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
