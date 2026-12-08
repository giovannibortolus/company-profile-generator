"""Verify and render the hand-built development example (no LLM)."""
import json, sys
from profiler import agent, config, render
from profiler.tools import Toolbox
from profiler.verify import verify

tk = sys.argv[1] if len(sys.argv) > 1 else "SWKS"
profile = json.load(open(f"tests/examples/{tk}_dev_example.json"))
tb = Toolbox(tk)
rep = verify(profile, tb)
print("verified", rep["n_verified"], "/", rep["n_items"])
for p in rep["problems"]: print("  -", p)
print("rules:", rep["rule_violations"])
res = {"ticker": tk, "provider": "hand-built example", "profile": agent.clean_profile(profile, rep), "verification": rep,
       "financials": tb.fin, "management": tb.mgmt,
       "documents": {k: {kk: vv for kk, vv in v.items() if kk != "text"} for k, v in tb.docs.items()}}
out = config.OUTPUTS / "profiles" / f"{tk}_dev_example.html"
out.write_text(render.render(res))
print(out)
