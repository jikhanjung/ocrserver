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
_tools = [{"type": "function", "function": {"name": "search", "parameters": {"type": "object"}}}]
r = req("You are parsing the REFERENCES", tools=_tools)
assert L.task_schema(r) is None and "response_format" not in r          # tool requests never constrained
assert L.task_schema(req("You are parsing the REFERENCES", tools=[])) == "references"   # empty list = no tools
r = req("You are parsing the REFERENCES")
L.task_schema(r)
sch = r["response_format"]["json_schema"]["schema"]
assert (sch["minItems"], sch["maxItems"]) == (0, 1)        # no year anywhere: "[]" allowed
r = req("You are parsing the REFERENCES\nrules...\n--- REFERENCES TEXT ---\nA 2001. X.\n\n B 2002. Y.\n  \nC 2003. Z.\n")
L.task_schema(r); sch = r["response_format"]["json_schema"]["schema"]
assert (sch["minItems"], sch["maxItems"]) == (1, 3)        # 3 lines, 3 years
r = req("You are parsing the REFERENCES\n--- REFERENCES TEXT ---\nA (2015).145. B (2016).146. C (2017a). D 1999.\n")
L.task_schema(r); sch = r["response_format"]["json_schema"]["schema"]
assert (sch["minItems"], sch["maxItems"]) == (1, 4)        # refs run together on one line: years bound
r = req("You are parsing the REFERENCES\n--- REFERENCES TEXT ---\nPlate V.\n25.\n26.\nW.G. Browning del.\n")
L.task_schema(r); sch = r["response_format"]["json_schema"]["schema"]
assert (sch["minItems"], sch["maxItems"]) == (0, 4)        # plate caption: no year
assert "maxItems" not in L.REFS_SCHEMA and L.REFS_SCHEMA["minItems"] == 1   # shared schema not mutated
print("synthetic ok")

if len(sys.argv) > 1:
    want = {"refs": "references", "meta": "metadata", "dedup": "dedup_groups"}
    for x in json.load(open(sys.argv[1])):
        got = L.task_schema(dict(x["req"]))
        assert got == want.get(x["kind"]), (x["id"], x["kind"], got)
    print("bench samples ok")
