"""KPI recall and precision against a labelled list of essential KPIs per company.

KPI_CONCEPTS lists, per company, the operating KPIs that management itself reports (results releases, MD&A,
management report). Each concept has regex patterns to detect it on a page. outputs/comparison/kpi_labels.json
holds the reviewer's judgement: which concepts are essential for a banker's one-pager (labelled by the author,
an MSc Finance student, before seeing which model produced which page).

  recall    = essential concepts shown anywhere on the page (with a number) / essential concepts
  precision = Q2 operating rows and KPI tiles that map to an essential concept / all Q2 operating rows and tiles
Output: outputs/comparison/kpi_by_run.csv and kpi_by_model.csv
"""
import csv
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from profiler import config  # noqa: E402
from profiler.verify import _page_text  # noqa: E402

KPI_CONCEPTS = {
    "HUBG": {
        1: ("Intermodal volume (loads)", r"intermodal (load|volume)|loads? (grew|fell|declined|up|down)|volume[s]? (grew|fell|declined)"),
        2: ("Intermodal revenue per load", r"revenue per load|revenue/load|price per load"),
        3: ("Segment split ITS vs Logistics", r"\bits\b|intermodal and transportation solutions|logistics segment"),
        4: ("Drayage on own fleet", r"drayage"),
        5: ("Customer concentration (top customers)", r"top (50|10|ten|fifty) customers|largest customer"),
        6: ("Guidance (revenue, EPS, capex)", r"guid|outlook|fy2026e|expects"),
    },
    "YETI": {
        1: ("Channel mix DTC vs wholesale", r"direct[- ]to[- ]consumer|\bdtc\b|wholesale"),
        2: ("International sales / growth", r"international"),
        3: ("Category split (coolers vs drinkware)", r"drinkware|coolers? (&|and) equipment"),
        4: ("Gross margin", r"gross margin"),
        5: ("Guidance (op margin, EPS, FCF)", r"guid|outlook|expects|fy2026e"),
        6: ("Inventory", r"inventor"),
        7: ("Share buybacks", r"repurchase|buyback"),
    },
    "CROX": {
        1: ("Brand split Crocs vs HEYDUDE", r"heydude"),
        2: ("Footwear units / average selling price", r"units|average (footwear )?(selling )?price|\basp\b|avg\. footwear price"),
        3: ("DTC / digital share", r"direct[- ]to[- ]consumer|\bdtc\b|digital"),
        4: ("International growth", r"international"),
        5: ("Guidance (revenue, EPS, margin)", r"guid|outlook|expects"),
        6: ("Cost savings programme", r"cost savings|savings"),
        7: ("Share buybacks", r"repurchase|buyback"),
    },
    "PZZA": {
        1: ("Global system-wide sales", r"system[- ]wide sales|global system sales|system sales"),
        2: ("Comparable sales (North America / international)", r"comparable sales|comps\b|comparable"),
        3: ("Restaurant count and net unit growth", r"restaurants|units|net (unit )?growth|openings"),
        4: ("Refranchising", r"refranchis"),
        5: ("Adjusted EBITDA and guidance", r"adjusted ebitda|adj\. ebitda"),
        6: ("Leverage (net debt / EBITDA)", r"net debt|leverage"),
        7: ("Royalty rate", r"royalt"),
    },
    "DLB": {
        1: ("Licensing share of revenue", r"licensing"),
        2: ("Dolby Atmos screens / titles", r"atmos"),
        3: ("R&D intensity", r"r&d|research and development"),
        4: ("Guidance (revenue, EPS)", r"guid|outlook|expects"),
        5: ("Operating margin", r"operating margin|op\. margin|op margin"),
        6: ("Share buybacks / capital return", r"repurchase|buyback"),
    },
    "UCTT": {
        1: ("Segment split Products vs Services", r"services (segment|revenue)|products (segment|revenue)"),
        2: ("Customer concentration (top customers %)", r"customers? (accounted|represent)|largest customers|top (two|three|five|2|3|5) customers|lam research|applied materials"),
        3: ("Guidance (next-quarter revenue, EPS)", r"guid|outlook|expects"),
        4: ("Gross margin by segment", r"gross margin"),
        5: ("Non-GAAP EPS", r"non-gaap|eps"),
        6: ("Goodwill impairment", r"goodwill|impairment"),
    },
    "TTE": {
        1: ("Hydrocarbon production (kboe/d)", r"production|kboe"),
        2: ("Net power production (TWh)", r"twh|power production|electricity (output|production)"),
        3: ("Gearing", r"gearing"),
        4: ("ROACE", r"roace"),
        5: ("Adjusted net income / ANOI by segment", r"adjusted net (operating )?income|anoi"),
        6: ("Net investments / capex guidance", r"net investments|investment guid"),
        7: ("Shareholder returns (dividend, buybacks)", r"buyback|dividend|shareholder return"),
        8: ("Upstream operating cost ($/boe)", r"operating cost|opex|\$/boe"),
        9: ("Reserve replacement / reserve life", r"reserve"),
    },
    "FORTIDIA": {
        1: ("System-wide gross revenue (network sales)", r"system[- ]wide gross|gross network sales|network sales"),
        2: ("Royalty-bearing system-wide revenue", r"royalty|system[- ]wide revenue\b"),
        3: ("Service centres at year-end", r"centres|centers"),
        4: ("Openings and closures", r"openings|closures|new centres"),
        5: ("Adjusted EBITDA vs statutory", r"adjusted ebitda|adj\. ebitda|ebitda adjusted"),
        6: ("New master licensees / territories", r"master licen|territor"),
        7: ("Net financial position / leverage", r"net financial|net debt|leverage|pfn"),
        8: ("Revenue streams (network management, development, DOS)", r"network management|network development|directly operated|direct centres|company-managed"),
    },
}
TAGS = ["gemini-lite", "gemini-lite-sector", "dsflash", "dspro", "gpt", "sonnet"]
OUT = config.OUTPUTS / "comparison"


def q2_slots(profile):
    q2 = profile.get("q2") or {}
    labels = [r.get("label") for r in q2.get("table_rows", []) or [] if not r.get("data") and r.get("label")]
    labels += [t.get("label", "") for t in q2.get("kpi_tiles", []) or []]
    return [l for l in labels if l]


def main():
    labels = {k: v for k, v in json.loads((OUT / "kpi_labels.json").read_text()).items() if not k.startswith("_")}
    rows = []
    for tk, concepts in KPI_CONCEPTS.items():
        essential = set(labels.get(tk, []))
        if not essential:
            continue
        for tag in TAGS:
            f = config.OUTPUTS / "profiles" / f"{tk}_{tag}.json"
            if not f.exists():
                continue
            prof = json.loads(f.read_text()).get("profile") or {}
            page = _page_text(prof)
            shown = {i for i, (_, pat) in concepts.items() if re.search(pat, page, re.I)}
            slots = q2_slots(prof)
            hit_slots = sum(1 for s in slots if any(re.search(concepts[i][1], s, re.I) for i in essential))
            rows.append({"ticker": tk, "model": tag, "essential": len(essential),
                         "recall_pct": round(100 * len(shown & essential) / len(essential), 1),
                         "precision_pct": round(100 * hit_slots / len(slots), 1) if slots else None,
                         "missed": "; ".join(concepts[i][0] for i in sorted(essential - shown))})
    with (OUT / "kpi_by_run.csv").open("w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    agg = []
    for tag in TAGS:
        rs = [r for r in rows if r["model"] == tag]
        if rs:
            ps = [r["precision_pct"] for r in rs if r["precision_pct"] is not None]
            agg.append({"model": tag, "runs": len(rs), "kpi_recall_pct": round(sum(r["recall_pct"] for r in rs) / len(rs), 1),
                        "kpi_precision_pct": round(sum(ps) / len(ps), 1) if ps else None})
    with (OUT / "kpi_by_model.csv").open("w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(agg[0].keys()))
        w.writeheader()
        w.writerows(agg)
    for a in agg:
        print(a)


if __name__ == "__main__":
    main()
