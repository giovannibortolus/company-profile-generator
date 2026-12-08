"""Build the demo web app (a static page, published as an artifact): every finished profile as an image, the run
trace (searches, submissions and verifier findings) to replay the generation step by step, a sample of statements
with their verbatim evidence, and the model comparison tables. Output: outputs/app/ (index.html, data.json, img/)."""
import csv
import json
import sys
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from profiler import config  # noqa: E402

OUT = config.OUTPUTS / "app"
CMP = config.OUTPUTS / "comparison"
TICKERS = ["CROX", "PZZA", "HUBG", "YETI", "DLB", "UCTT", "TTE", "FORTIDIA"]
NAMES = {"CROX": "Crocs", "PZZA": "Papa John's", "HUBG": "Hub Group", "YETI": "YETI", "DLB": "Dolby Laboratories",
         "UCTT": "Ultra Clean Holdings", "TTE": "TotalEnergies", "FORTIDIA": "Fortidia (private)"}
MODELS = [("gpt", "GPT-6.2-sol", "OpenAI"), ("sonnet", "Claude Sonnet 5.5", "Anthropic"),
          ("dspro", "DeepSeek V4 Pro", "DeepSeek"), ("dsflash", "DeepSeek Flash", "DeepSeek"),
          ("gemini-lite", "Gemini 3.5 Flash-Lite", "Google"), ("gemini-lite-sector", "Flash-Lite, sector KPI list", "Google")]


def statements(profile, limit=8):
    """Sample of page statements with their evidence, in reading order."""
    out = []

    def add(text, src, where):
        if text and isinstance(src, dict) and src.get("quote") and len(out) < limit:
            out.append({"where": where, "text": text, "doc": src.get("doc_id"), "quote": src.get("quote")[:400]})

    q1 = profile.get("q1") or {}
    add(q1.get("description"), q1.get("description_source"), "Business overview")
    for comp in q1.get("components", []) or []:
        for it in comp.get("items", []) or []:
            add(((it.get("lead") + ": ") if it.get("lead") else "") + (it.get("text") or ""), it.get("source"), "Business overview")
    for q in ("q3", "q4"):
        mod = profile.get(q) or {}
        for comp in mod.get("components", []) or []:
            for it in comp.get("items", []) or []:
                add(((it.get("lead") + ": ") if it.get("lead") else "") + (it.get("text") or ""), it.get("source"), mod.get("title") or q)
    return out


def trace(res):
    steps, reads = [], 0
    for t in res.get("trace", []):
        tool = t.get("tool")
        if tool in ("read_document", "search_documents", "list_documents", "get_financials",
                    "get_management_and_holders", "get_sector_valuation_drivers"):
            reads += 1
            q = (t.get("args") or {}).get("query") or (t.get("args") or {}).get("doc_id") or tool.replace("_", " ")
            steps.append({"kind": "tool", "text": f"{tool.replace('_', ' ')}: {q}"[:110]})
        elif tool == "submit_profile":
            fb = t.get("feedback") or {}
            n = t.get("n_problems")
            steps.append({"kind": "submit", "status": t.get("status"), "problems": n,
                          "text": ("invalid JSON, resubmitting" if n is None else
                                   (f"verifier: {n} statements without evidence, returned to the model" if n else
                                    "verifier: all statements supported"))})
    return steps


def main():
    (OUT / "img").mkdir(parents=True, exist_ok=True)
    runs = {(r["ticker"], r["model"]): r for r in csv.DictReader((CMP / "summary_by_run.csv").open())}
    kpi = {(r["ticker"], r["model"]): r for r in csv.DictReader((CMP / "kpi_by_run.csv").open())}
    data = {"companies": [], "models": [{"tag": t, "name": n, "provider": p} for t, n, p in MODELS],
            "summary": list(csv.DictReader((CMP / "summary_by_model.csv").open())),
            "kpi": list(csv.DictReader((CMP / "kpi_by_model.csv").open()))}
    for tk in TICKERS:
        comp = {"ticker": tk, "name": NAMES[tk], "runs": {}}
        for tag, _, _ in MODELS:
            f = config.OUTPUTS / "profiles" / f"{tk}_{tag}.json"
            png = config.OUTPUTS / "profiles" / f"{tk}_{tag}.png"
            if not f.exists() or not png.exists() or (tk, tag) not in runs:
                continue
            res = json.loads(f.read_text())
            jpg = OUT / "img" / f"{tk}_{tag}.jpg"
            Image.open(png).convert("RGB").save(jpg, quality=82, optimize=True)
            r, k = runs[(tk, tag)], kpi.get((tk, tag), {})
            comp["runs"][tag] = {"img": f"img/{jpg.name}", "supported": float(r["strict_supported_pct"]),
                                 "statements": int(r["statements"]), "unsupported": int(r["unsupported"]),
                                 "submissions": r["submissions"], "cost": float(r["cost_usd"]),
                                 "seconds": float(r["seconds"] or 0), "kpi_recall": k.get("recall_pct"),
                                 "kpi_missed": k.get("missed", ""), "trace": trace(res),
                                 "evidence": statements(res.get("profile") or {})}
        data["companies"].append(comp)
    (OUT / "data.json").write_text(json.dumps(data))
    print("companies", len(data["companies"]), "images", len(list((OUT / "img").glob("*.jpg"))))


if __name__ == "__main__":
    main()
