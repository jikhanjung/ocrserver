"""Offline check of llm_schemas.task_schema: python3 -I tests/llm_schemas_check.py [bench_full.json]
Without an argument it runs on synthetic prompts; with the local benchmark file (work/, not in git)
it also checks that every refs/meta/dedup sample gets the matching schema and nothing else does."""
import json, pathlib, sys
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import llm_schemas as L

def req(text, **kw):
    kw.setdefault("chat_template_kwargs", {"enable_thinking": False})
    return {"model": "qwen", "messages": [{"role": "user", "content": text}], **kw}

assert L.task_schema(req("You are parsing the REFERENCES / bibliography ...")) == "references"
assert L.task_schema(req("  You are extracting bibliographic metadata from ...")) == "metadata"
assert L.task_schema(req("You are de-duplicating bibliographic references. ...")) == "dedup_groups"
assert L.task_schema(req("ping")) is None
assert L.task_schema(req("Parse this reference into a JSON array with fields raw, ...")) is None
r = req("You are parsing the REFERENCES", response_format={"type": "text"})
assert L.task_schema(r) is None and r["response_format"] == {"type": "text"}   # client's own wins
assert L.task_schema(req("You are parsing the REFERENCES", chat_template_kwargs=None)) is None
r = {"messages": [{"role": "user", "content": [{"type": "text", "text": "You are parsing the REFERENCES"}]}],
     "chat_template_kwargs": {"enable_thinking": False}}
assert L.task_schema(r) == "references"
assert L.task_schema(req("You are parsing the REFERENCES", chat_template_kwargs={"enable_thinking": True})) is None
assert L.task_schema(req("You are parsing the REFERENCES", chat_template_kwargs={"enable_thinking": False})) == "references"
assert L.task_schema({}) is None and L.task_schema([]) is None
r = req("You are parsing the REFERENCES")
L.task_schema(r)
assert r["response_format"]["json_schema"]["schema"]["minItems"] == 1
print("synthetic ok")

if len(sys.argv) > 1:
    want = {"refs": "references", "meta": "metadata", "dedup": "dedup_groups"}
    for x in json.load(open(sys.argv[1])):
        got = L.task_schema(dict(x["req"]))
        assert got == want.get(x["kind"]), (x["id"], x["kind"], got)
    print("bench samples ok")
