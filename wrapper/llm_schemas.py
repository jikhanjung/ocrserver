"""Per-task JSON schemas the llm proxy adds to known client prompts (devlog 063).

The llm backend (llama.cpp, Qwen4-35B-A3B) without constraints sometimes drops the outer
[ ] of a references array or emits a stray <tool_call>. A response_format json_schema makes
the server grammar-constrain the output. Notes from the benchmark (devlog 062):
- json_object only allows a top-level OBJECT in llama.cpp, so arrays need json_schema.
- a bare {"type": "array"} let the model stop at "[]"; minItems 1 + full item schema fixed it.

Matching is by the start of the last user message (the client prompts' fixed first line).
Only explicit thinking-off requests (chat_template_kwargs.enable_thinking=false, which all three
client prompts send) are constrained: with thinking on the grammar would also bind the reasoning.
A request that already carries response_format, or matches nothing, is left untouched.
"""

_S = {"type": "string"}
_DOC_TYPES = ["article", "book", "chapter", "thesis", "report", "unknown"]

REFS_SCHEMA = {
    "type": "array", "minItems": 1,
    "items": {
        "type": "object", "additionalProperties": False,
        "required": ["authors", "year", "title", "container", "volume", "issue", "pages", "doi", "type"],
        "properties": {
            "authors": {"type": "array", "items": {
                "type": "object", "additionalProperties": False,
                "required": ["family", "given"], "properties": {"family": _S, "given": _S}}},
            "year": {"type": ["integer", "null"]},
            "title": _S, "container": _S, "volume": _S, "issue": _S, "pages": _S, "doi": _S,
            "type": {"enum": _DOC_TYPES},
        },
    },
}

META_SCHEMA = {
    "type": "object", "additionalProperties": False,
    "required": ["title", "authors", "year", "journal", "volume", "issue", "pages", "doi", "abstract",
                 "doc_type", "language", "confidence", "needs_visual_review", "notes"],
    "properties": {
        "title": _S, "authors": {"type": "array", "items": _S},
        "year": {"type": ["integer", "null"]},
        "journal": _S, "volume": _S, "issue": _S, "pages": _S, "doi": _S, "abstract": _S,
        "doc_type": {"enum": _DOC_TYPES}, "language": _S,
        "confidence": {"enum": ["high", "medium", "low"]},
        "needs_visual_review": {"type": "boolean"}, "notes": _S,
    },
}

DEDUP_SCHEMA = {
    "type": "array", "minItems": 1,
    "items": {"type": "array", "minItems": 1, "items": {"type": "integer", "minimum": 0}},
}

# (prompt prefix, schema name, schema)
TASKS = [
    ("You are parsing the REFERENCES", "references", REFS_SCHEMA),
    ("You are extracting bibliographic metadata", "metadata", META_SCHEMA),
    ("You are de-duplicating bibliographic references", "dedup_groups", DEDUP_SCHEMA),
]


def _last_user_text(req: dict) -> str:
    msgs = req.get("messages")
    if not isinstance(msgs, list):
        return ""
    for m in reversed(msgs):
        if isinstance(m, dict) and m.get("role") == "user":
            c = m.get("content")
            if isinstance(c, str):
                return c
            if isinstance(c, list):  # OpenAI content parts
                return "".join(p.get("text", "") for p in c if isinstance(p, dict))
            return ""
    return ""


def task_schema(req: dict) -> str | None:
    """Add response_format to a known task request in place. Returns the schema name or None."""
    if not isinstance(req, dict) or "response_format" in req:
        return None
    ctk = req.get("chat_template_kwargs")
    if not (isinstance(ctk, dict) and ctk.get("enable_thinking") is False):
        return None  # Qwen4 thinks by default; only explicit thinking-off requests are constrained
    head = _last_user_text(req).lstrip()[:200]
    for prefix, name, schema in TASKS:
        if head.startswith(prefix):
            req["response_format"] = {"type": "json_schema",
                                      "json_schema": {"name": name, "strict": True, "schema": schema}}
            return name
    return None
