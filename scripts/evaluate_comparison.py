"""Aggregate the model comparison into one table for the manuscript.

For every finished run (outputs/profiles/{TICKER}_{tag}.json) it recomputes, with the CURRENT verifier, so all
models are scored by the same rules:
  * strict_supported_pct: share of page statements whose numbers appear in their own quote or in structured data
    (rounding-aware matching) and whose quote is verbatim in the cited document;
  * unsupported: count of such failures in the final profile (the hallucination proxy);
  * problems_first: failures at the first verifiable submission (before any feedback), from the run trace;
  * mandatory_missed: safety-net rules still violated at the end (e.g. customer >= 10% not shown);
plus cost, tokens, latency, submissions and layout overflow from the run logs.
Output: outputs/comparison/summary_by_run.csv and summary_by_model.csv
"""
import csv
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from profiler import config, private, tools, verify  # noqa: E402

# DeepSeek Flash runs were logged before cache reads were tracked; across all its cached replies 93% of input
# tokens were cache hits, which brings the measured cost to 0.35 of the logged list-price estimate.
COST_ADJ = {"dsflash": 0.35}
TAGS = ["gemini-lite", "gemini-lite-sector", "dsflash", "dspro", "gpt", "sonnet"]
OUT = config.OUTPUTS / "comparison"


def load_logs():
    rows = {}
    for f in OUT.glob("runs_*.csv"):
        for r in csv.DictReader(f.open()):
            rows[(r["ticker"], r["model"])] = r
    return rows


def main():
    logs = load_logs()
    toolboxes, out = {}, []
    for f in sorted((config.OUTPUTS / "profiles").glob("*_*.json")):
        tk, tag = f.stem.split("_", 1)
        if tag not in TAGS or (tk, tag) not in logs:
            continue
        d = json.loads(f.read_text())
        if not d.get("profile_raw"):
            continue
        if tk not in toolboxes:
            toolboxes[tk] = private.PrivateToolbox(tk) if private.is_private(tk) else tools.Toolbox(tk)
        tb = toolboxes[tk]
        rep = verify.verify(d["profile_raw"], tb)
        rules = verify.rule_checks(d["profile_raw"], tb)
        log = logs[(tk, tag)]
        out.append({
            "ticker": tk, "model": tag, "statements": rep["n_items"],
            "strict_supported_pct": round(100 * rep["n_verified"] / max(1, rep["n_items"]), 1),
            "unsupported": len(rep["problems"]),
            "problems_first": log.get("problems_first_submission"),
            "mandatory_missed": sum(1 for r in rules if r["severity"] == "mandatory"),
            "warnings": sum(1 for r in rules if r["severity"] == "warning"),
            "operating_rows": log.get("operating_rows"), "q3": log.get("q3"), "q4": log.get("q4"),
            "submissions": log.get("submissions"), "invalid_json": log.get("invalid_json_submissions", ""),
            "overflow_px": log.get("overflow_px"), "cost_usd": round(float(log.get("cost_usd") or 0) * COST_ADJ.get(tag, 1), 4), "seconds": log.get("seconds"),
            "input_tokens": log.get("input_tokens"), "output_tokens": log.get("output_tokens"),
        })
    if not out:
        print("no runs yet")
        return
    with (OUT / "summary_by_run.csv").open("w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(out[0].keys()))
        w.writeheader()
        w.writerows(out)

    def mean(xs):
        xs = [float(x) for x in xs if x not in (None, "", "None")]
        return round(sum(xs) / len(xs), 2) if xs else None

    agg = []
    for tag in TAGS:
        rs = [r for r in out if r["model"] == tag]
        if not rs:
            continue
        agg.append({"model": tag, "runs": len(rs),
                    "strict_supported_pct": mean(r["strict_supported_pct"] for r in rs),
                    "unsupported_per_page": mean(r["unsupported"] for r in rs),
                    "problems_first_submission": mean(r["problems_first"] for r in rs),
                    "mandatory_missed_per_page": mean(r["mandatory_missed"] for r in rs),
                    "statements_per_page": mean(r["statements"] for r in rs),
                    "operating_rows": mean(r["operating_rows"] for r in rs),
                    "submissions": mean(r["submissions"] for r in rs),
                    "overflow_px": mean(r["overflow_px"] for r in rs),
                    "cost_usd_per_page": mean(r["cost_usd"] for r in rs),
                    "seconds_per_page": mean(r["seconds"] for r in rs)})
    with (OUT / "summary_by_model.csv").open("w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(agg[0].keys()))
        w.writeheader()
        w.writerows(agg)
    for a in agg:
        print(a)


if __name__ == "__main__":
    main()
