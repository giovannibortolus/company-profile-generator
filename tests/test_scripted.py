"""End-to-end test without an LLM: a scripted session exercises the tools, verification, the revision
loop, layout QA, cleaning and rendering on real SEC data (Skyworks dev example)."""
import copy, json
from profiler import agent, config, llm, render

good = json.load(open("tests/examples/SWKS_dev_example.json"))
bad = copy.deepcopy(good)
bad["q3"]["components"][-1]["items"][0]["text"] = "Apple share down from 75% (FY2024) to 61% (FY2026)"   # wrong number
bad["q1"]["components"][0]["items"].append({"lead": "Invented", "text": "A claim with no support",
    "source": {"doc_id": "10K-ITEM1", "quote": "this sentence does not exist in the filing at all"}})

script = [("list_documents", {}), ("get_financials", {}), ("search_documents", {"query": "accounted for", "doc_ids": ["10K-NOTE-14"]}),
          ("read_document", {"doc_id": "10K-ITEM1", "page": 1}), ("get_sector_valuation_drivers", {}),
          ("submit_profile", {"profile_json": json.dumps(bad)}),
          ("submit_profile", {"profile_json": json.dumps(good)}),
          ("submit_profile", {"profile_json": json.dumps(good)})]
res = agent.run("SWKS", session=llm.ScriptedSession(script), tag="scripted_test")
for t in res["trace"]:
    if t["tool"] == "submit_profile":
        print(t["status"], "|", (t.get("feedback") or "")[:400].replace("\n", " / "))
v = res["verification"]
print("final verified:", v["n_verified"], "/", v["n_items"], "| layout:", res["layout_qa"])
out = config.OUTPUTS / "profiles" / "SWKS_scripted_test.html"
out.write_text(render.render(res))
