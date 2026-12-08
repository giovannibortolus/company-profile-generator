"""Model comparison: the same pipeline (dossier, tools, verifier, layout QA) with only the LLM changed.

Usage: python scripts/compare_models.py --models dsflash,sonnet --tickers HUBG,YETI [--budget-usd 4.5]
Each run is saved as outputs/profiles/{TICKER}_{tag}.json/.html and summarised in outputs/comparison/runs.csv.
Runs already on disk are skipped, so the script can be resumed. A per-model spending cap protects the
prepaid credits: estimated cost (list prices, no cache discount except where the API reports cache reads)
is accumulated and the model is skipped once the cap would be exceeded.
"""
import argparse
import csv
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from profiler import agent, config, qa, render  # noqa: E402

MODELS = {   # tag: (provider, model, $/M input, $/M output, $/M cache read)
    "gemini-lite": ("gemini", "gemini-3.5-flash-lite", 0.0, 0.0, 0.0),
    "gemini-lite-sector": ("gemini", "gemini-3.5-flash-lite", 0.0, 0.0, 0.0),     # ablation: sector KPI list
    "dsflash-sector": ("deepseek", "deepseek-flash", 0.30, 1.20, 0.006),
    "dsflash": ("deepseek", "deepseek-flash", 0.30, 1.20, 0.006),
    "dspro": ("deepseek", "deepseek-v4-pro", 1.32, 3.96, 0.044),
    "gpt": ("openai", "gpt-6.2-sol", 2.00, 10.00, 0.10),
    "sonnet": ("anthropic", "claude-sonnet-5-5", 2.00, 10.00, 0.10),
    "gpt-r2": ("openai", "gpt-6.2-sol", 2.00, 10.00, 0.10),       # robustness repeats (LLM_REPEAT=2, 3)
    "gpt-r3": ("openai", "gpt-6.2-sol", 2.00, 10.00, 0.10),
}
OUT = config.OUTPUTS / "comparison"


def cost(tag, usage):
    _, _, pin, pout, pcache = MODELS[tag]
    cached = usage.get("cache_read_tokens", 0)
    return ((usage.get("input_tokens", 0) - cached) * pin + cached * pcache + usage.get("output_tokens", 0) * pout) / 1e6


def summarise(tag, tk, res):
    v = res.get("verification") or {}
    prof = res.get("profile") or {}
    raw = res.get("profile_raw") or {}
    html = render.render(res)
    (config.OUTPUTS / "profiles" / f"{tk}_{tag}.html").write_text(html)
    layout = qa.measure(html, screenshot=config.OUTPUTS / "profiles" / f"{tk}_{tag}.png") or []
    subs = [t for t in res.get("trace", []) if t.get("tool") == "submit_profile"]
    first = next((t for t in subs if t.get("n_problems") is not None), {})
    return {
        "ticker": tk, "model": tag, "verified": v.get("n_verified"), "items": v.get("n_items"),
        "unverified_final": len(v.get("problems", [])),
        "problems_first_submission": first.get("n_problems"),
        "invalid_json_submissions": sum(1 for t in subs if t.get("status") == "rejected"),
        "rule_violations_final": len(v.get("rule_violations", [])),
        "mandatory_missed": sum(1 for r in v.get("rule_violations", []) if r.get("severity") == "mandatory"),
        "duplicates": len(v.get("duplicates", []) or []), "style_issues": len(v.get("style", []) or []),
        "submissions": res.get("submissions"), "tool_calls": res.get("n_tool_calls"),
        "q3": (prof.get("q3") or {}).get("module_id"), "q4": (prof.get("q4") or {}).get("module_id"),
        "operating_rows": sum(1 for r in (prof.get("q2") or {}).get("table_rows", []) or [] if not r.get("data")),
        "overflow_px": sum(q.get("overflow_px", 0) for q in layout),
        "input_tokens": res["usage"].get("input_tokens"), "output_tokens": res["usage"].get("output_tokens"),
        "cost_usd": round(cost(tag, res["usage"]), 4), "seconds": res.get("seconds"),
        "accepted": bool(raw),
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--models", required=True)
    ap.add_argument("--tickers", required=True)
    ap.add_argument("--budget-usd", type=float, default=4.5, help="cap per paid model")
    ap.add_argument("--shard", default="", help="suffix for the log file, to run several processes per model")
    args = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    for tag in args.models.split(","):
        log = OUT / f"runs_{tag}{args.shard}.csv"          # one log per model (and shard): parallel-safe
        rows = list(csv.DictReader(log.open())) if log.exists() else []
        spent = {tag: sum(float(r["cost_usd"] or 0) for r in rows)}
        provider, model = MODELS[tag][:2]
        for tk in args.tickers.split(","):
            if (config.OUTPUTS / "profiles" / f"{tk}_{tag}.json").exists() and any(
                    r["ticker"] == tk and r["model"] == tag for r in rows):
                print(f"skip {tk} {tag} (done)", flush=True)
                continue
            avg = spent.get(tag, 0) / max(1, sum(1 for r in rows if r["model"] == tag))
            if MODELS[tag][2] and spent.get(tag, 0) + max(avg, 0.3) > args.budget_usd:
                print(f"skip {tk} {tag}: budget cap (spent ${spent.get(tag, 0):.2f})", flush=True)
                continue
            t0 = time.time()
            os.environ["LLM_REPEAT"] = tag.split("-r")[-1] if "-r" in tag and tag[-1].isdigit() else ""
            try:
                res = agent.run(tk, provider=provider, model=model, tag=tag,
                                kpi_mode="sector" if tag.endswith("-sector") else "adaptive")
            except Exception as e:
                print(f"ERROR {tk} {tag}: {str(e)[:300]}", flush=True)
                continue
            row = summarise(tag, tk, res)
            rows.append({k: str(v) for k, v in row.items()})
            spent[tag] = spent.get(tag, 0) + row["cost_usd"]
            with log.open("w", newline="") as f:
                w = csv.DictWriter(f, fieldnames=list(row.keys()))
                w.writeheader()
                w.writerows(rows)
            print(f"{tk} {tag}: {row['verified']}/{row['items']} verified, {row['submissions']} submissions, "
                  f"${row['cost_usd']:.3f}, {time.time() - t0:.0f}s (model total ${spent[tag]:.2f})", flush=True)


if __name__ == "__main__":
    main()
