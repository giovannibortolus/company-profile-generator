"""Run-to-run stability: the same model (GPT-6.2-sol) on the same company three times (tags gpt, gpt-r2, gpt-r3,
the repeats with independent replies via LLM_REPEAT). Reports, per company, the spread of the quality metrics and
how much the content choices agree across runs: Q3/Q4 modules and the KPI concepts found on the page.
Output: outputs/comparison/robustness.csv"""
import csv
import itertools
import json
import re
import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from profiler import config, tools, verify  # noqa: E402
from scripts.kpi_recall import KPI_CONCEPTS  # noqa: E402

RUNS = ["gpt", "gpt-r2", "gpt-r3"]
OUT = config.OUTPUTS / "comparison"


def jaccard(a, b):
    return len(a & b) / len(a | b) if a | b else 1.0


def main():
    labels = {k: set(v) for k, v in json.loads((OUT / "kpi_labels.json").read_text()).items() if not k.startswith("_")}
    rows = []
    for tk in ["CROX", "PZZA", "TTE"]:
        tb = tools.Toolbox(tk)
        sup, rec, mods, kpis = [], [], [], []
        for tag in RUNS:
            d = json.loads((config.OUTPUTS / "profiles" / f"{tk}_{tag}.json").read_text())
            rep = verify.verify(d["profile_raw"], tb)
            sup.append(100 * rep["n_verified"] / max(1, rep["n_items"]))
            page = verify._page_text(d["profile"])
            shown = {i for i, (_, pat) in KPI_CONCEPTS[tk].items() if re.search(pat, page, re.I)}
            rec.append(100 * len(shown & labels[tk]) / len(labels[tk]))
            kpis.append(shown)
            mods.append({(d["profile"].get("q3") or {}).get("module_id"), (d["profile"].get("q4") or {}).get("module_id")})
        pairs = list(itertools.combinations(range(len(RUNS)), 2))
        rows.append({"ticker": tk, "runs": len(RUNS),
                     "supported_mean": round(statistics.mean(sup), 1), "supported_min": round(min(sup), 1),
                     "kpi_recall_mean": round(statistics.mean(rec), 1), "kpi_recall_range": round(max(rec) - min(rec), 1),
                     "module_agreement": round(statistics.mean(jaccard(mods[i], mods[j]) for i, j in pairs), 2),
                     "kpi_agreement": round(statistics.mean(jaccard(kpis[i], kpis[j]) for i, j in pairs), 2),
                     "modules": " | ".join(",".join(sorted(m - {None})) for m in mods)})
    with (OUT / "robustness.csv").open("w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    for r in rows:
        print(r)


if __name__ == "__main__":
    main()
