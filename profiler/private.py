"""Private companies: the same agent, fed with registry filings instead of SEC data.

A private mid-market company has no 10-K, no share price and no 13F holders. What an analyst uses instead:
  * the financial statements deposited at the business register (Italy: Registro Imprese; consolidated
    accounts are often scanned, so they are OCR'd first: scripts/ocr_filings.py);
  * the management report (relazione sulla gestione) for KPIs and events;
  * ownership chain and board from a registry database export (Orbis/AIDA);
  * press releases for recent transactions.
Folder layout: data/private/<KEY>/meta.json, ocr/*.txt (pages split by form feeds), orbis/*.txt, news/*.txt.
Numbers are extracted deterministically from the statements, each with the line it came from, so the verifier
can check them like SEC data. Amounts are kept in the filing currency (meta.currency), in millions.
"""
import json
import re
from pathlib import Path

from . import config
from .documents import page as _page, search as _search

ROOT = config.ROOT / "data" / "private" if hasattr(config, "ROOT") else Path(__file__).resolve().parents[1] / "data" / "private"


def is_private(key):
    return (ROOT / key.upper() / "meta.json").exists()


_NUM = r"\(?-?\d{1,3}(?:\.\d{3})*(?:,\d+)?\)?"


def _it_float(tok):
    neg = tok.startswith("(") or tok.startswith("-")
    t = tok.strip("()-").replace(".", "").replace(",", ".")
    try:
        v = float(t)
    except ValueError:
        return None
    return -v if neg else v


def _line_values(line):
    """The two right-most amounts on a statement line (current year, prior year); note numbers are ignored."""
    toks = re.findall(_NUM, line)
    vals = [_it_float(t) for t in toks]
    vals = [v for v in vals if v is not None]
    big = [v for v in vals if abs(v) >= 100 or v == 0]
    if len(big) >= 2:
        return big[-2], big[-1]
    if len(big) == 1:
        return big[0], None
    return None, None


# statement lines: (key, regex on the line start, which occurrence: "first" or "last", sign)
LINES = [
    ("revenue", r"^\s*(Totale ricavi|Ricavi)\b(?! e)", 1),
    ("operating_income", r"^\s*Risultato operativo\b", 1),
    ("d_and_a", r"^\s*Ammortamenti e svalutazioni\b", 1),
    ("impairments", r"^\s*Svalutazioni nette di attivit", 1),
    ("net_income", r"^\s*(Utile|Risultato|Utile \(perdita\)|Utile/\(perdita\)) (netto )?dell'esercizio\b", 1),
    ("cash", r"^\s*Disponibilit[aà] liquide e mezzi equivalenti\s+\d{1,2}\s", 1),
    ("debt_lt", r"^\s*Finanziamenti non correnti\b", 1),
    ("debt_st", r"^\s*Finanziamenti correnti\b", 1),
    ("lease_lt", r"^\s*Debiti finanziari per leasing\s+\d", 1),
    ("lease_st", r"^\s*Debiti finanziari per leasing - quota corrente\b", 1),
    ("equity", r"^\s*Totale patrimonio netto consolidato\b", 1),
    ("cfo", r"^\s*Flusso di cassa (netto )?(generato )?da(ll')? ?attivit[aà] operativa\b", 1),
    ("capex_tangible", r"^\s*Investimenti in attivit[aà] materiali\b", -1),
    ("capex_intangible", r"^\s*Investimenti in attivit[aà] immateriali\b", -1),
]

# KPIs in the management report tables: label -> regex
KPI_LINES = {
    "system_wide_gross_revenue": r"^\s*System-wide Gross Revenue\s",
    "system_wide_revenue": r"^\s*System-wide Revenue\s",
    "adj_ebitda": r"^\s*EBITDA Adjusted\s+\d",
    "adj_net_financial_position": r"^\s*PFN Adjusted\s+\d",
    "centres_end_of_year": r"^\s*Centri Servizi operativi a fine anno\b",
    "new_openings": r"^\s*Nuove Aperture\b",
    "closures": r"^\s*Chiusure\b",
    "new_master_licensees": r"^\s*Nuovi Master Licensee\b",
}


def _find(text, pattern, occurrence=1):
    hits = [l for l in text.split("\n") if re.search(pattern, l, re.I)]
    hits = [l for l in hits if _line_values(l)[0] is not None]
    if not hits:
        return None
    return hits[0] if occurrence == 1 else hits[-1]


def _extract(doc_id, text, keys, n_current):
    out = {}
    for key, pat, occ in keys:
        line = _find(text, pat, occ)
        if line:
            cur, prior = _line_values(line)
            out[key] = {"cur": cur, "prior": prior, "doc_id": doc_id, "quote": re.sub(r"\s+", " ", line).strip()}
    return out


def build_financials(meta, docs):
    """Yearly history from the consolidated filings (IFRS years only: filings with basis 'OIC' are kept as documents
    but not mixed into the series). Each year comes from the most recent filing that reports it, so restated
    comparatives win; a year whose restated figure differs from the originally reported one by more than 5% is
    flagged, and growth is computed only between two years taken from the same filing (same basis)."""
    years, original = {}, {}
    for f in sorted(meta["filings"], key=lambda f: f["fy"]):
        if f.get("scope") != "consolidated" or f.get("basis") == "OIC":
            continue
        stm = _extract(f["doc_id"], docs[f["doc_id"]]["text"], LINES, 1)
        for key, v in stm.items():
            if v["cur"] is not None:
                original.setdefault(f["fy"], {})[key] = v["cur"] / 1000.0
            for fy, val in ((f["fy"], v["cur"]), (f["fy"] - 1, v["prior"])):
                if val is None:
                    continue
                slot = years.setdefault(fy, {})
                if key not in slot or slot[key]["from_fy"] < f["fy"]:
                    slot[key] = {"value": val / 1000.0, "from_fy": f["fy"], "doc_id": v["doc_id"], "quote": v["quote"]}
    history, evidence = [], {}
    for fy in sorted(years):
        y = {k: v["value"] for k, v in years[fy].items()}
        evidence[f"FY{fy}"] = {k: {"doc_id": v["doc_id"], "line": v["quote"]} for k, v in years[fy].items()}
        debt = sum(y.get(k) or 0 for k in ("debt_lt", "debt_st", "lease_lt", "lease_st")) if "debt_lt" in y else None
        ebitda = (y["operating_income"] + abs(y.get("d_and_a") or 0) + abs(y.get("impairments") or 0)
                  if "operating_income" in y and "d_and_a" in y else None)
        capex = (abs(y.get("capex_tangible") or 0) + abs(y.get("capex_intangible") or 0)) if (
            "capex_tangible" in y or "capex_intangible" in y) else None
        rev = y.get("revenue")
        row = {"fiscal_year": f"FY{fy}", "period_end": f"{fy}-12-31", "revenue_musd": rev,
               "operating_income_musd": y.get("operating_income"), "ebitda_musd": round(ebitda, 1) if ebitda else None,
               "net_income_musd": y.get("net_income"), "cfo_musd": y.get("cfo"), "capex_musd": capex,
               "fcf_musd": round(y["cfo"] - capex, 1) if y.get("cfo") is not None and capex is not None else None,
               "cash_musd": y.get("cash"), "gross_debt_musd": round(debt, 1) if debt is not None else None,
               "net_debt_musd": round(debt - y["cash"], 1) if debt is not None and y.get("cash") is not None else None,
               "equity_musd": y.get("equity"), "source_filing": f"FY{years[fy].get('revenue', {}).get('from_fy', fy)}"}
        orig = (original.get(fy) or {}).get("revenue")
        if rev and orig and abs(orig - rev) / abs(orig) > 0.05:
            row["revenue_restated_from_musd"] = round(orig, 1)
        if rev and ebitda:
            row["ebitda_margin_pct"] = round(100 * ebitda / rev, 1)
        if rev and capex is not None:
            row["capex_pct_revenue"] = round(100 * capex / rev, 1)
        if row["net_debt_musd"] is not None and ebitda:
            row["net_debt_to_ebitda_x"] = round(row["net_debt_musd"] / ebitda, 2)
        history.append({k: (round(v, 1) if isinstance(v, float) else v) for k, v in row.items()})
    for prev, cur in zip(history, history[1:]):
        same_basis = prev.get("source_filing") == cur.get("source_filing")
        if prev.get("revenue_musd") and cur.get("revenue_musd") and same_basis:
            cur["revenue_growth_pct"] = round(100 * (cur["revenue_musd"] / prev["revenue_musd"] - 1), 1)
        elif not same_basis:
            cur["revenue_growth_note"] = "not comparable with the prior year (different filing basis or restatement)"
    return history, evidence


def build_kpis(meta, docs):
    """Company-reported operating KPIs (management report tables), current and prior year, with their lines."""
    kpis = {}
    for f in sorted(meta["filings"], key=lambda f: f["fy"]):
        if f.get("scope") != "consolidated":
            continue
        text = docs[f["doc_id"]]["text"]
        for key, pat in KPI_LINES.items():
            line = _find(text, pat)
            if not line:
                continue
            nums = [_it_float(t) for t in re.findall(_NUM, line)]
            nums = [n for n in nums if n is not None]
            if len(nums) >= 2:
                if key in ("system_wide_gross_revenue", "system_wide_revenue", "adj_ebitda", "adj_net_financial_position"):
                    nums = [n / 1000.0 if abs(n) >= 1000 else n for n in nums]     # EUR thousands -> millions
                k = kpis.setdefault(key, {})
                k[f"FY{f['fy']}"] = nums[0]
                k.setdefault(f"FY{f['fy'] - 1}", nums[1])
                k["_unit"] = "EUR millions" if key in ("system_wide_gross_revenue", "system_wide_revenue", "adj_ebitda",
                                                       "adj_net_financial_position") else "count"
                k.setdefault("_sources", []).append({"doc_id": f["doc_id"], "line": re.sub(r"\s+", " ", line).strip()})
    return kpis


class PrivateToolbox:
    """Same interface as tools.Toolbox, for a private company folder."""

    def __init__(self, key):
        self.ticker = key.upper()
        folder = ROOT / self.ticker
        self.meta = json.loads((folder / "meta.json").read_text())
        self.docs = {}
        for f in self.meta["filings"]:
            self.docs[f["doc_id"]] = {"title": f["title"], "form": f["form"], "date": f["filed"], "url": f.get("url", ""),
                                      "text": (folder / f["path"]).read_text()}
        for d in self.meta.get("other_docs", []):
            self.docs[d["doc_id"]] = {"title": d["title"], "form": d["form"], "date": d["date"],
                                      "url": d.get("url", ""), "text": (folder / d["path"]).read_text()}
        history, evidence = build_financials(self.meta, self.docs)
        m = self.meta
        last = history[-1] if history else {}
        self.fin = {
            "currency": m["currency"], "unit": f"{m['currency']} millions (keys ending _musd hold {m['currency']} millions)",
            "source": "Consolidated financial statements deposited at the business register (OCR), extracted line by line",
            "market_snapshot_date": m.get("as_of"), "private": True,
            "history": history, "line_evidence": evidence, "consensus_revenue": [],
            "operating_kpis": build_kpis(self.meta, self.docs),
            "computed": {"latest_ebitda_margin_pct": last.get("ebitda_margin_pct"),
                         "net_debt_to_ebitda_x": last.get("net_debt_to_ebitda_x")},
            "market": {"name": m["name"], "market_cap_musd": None, "enterprise_value_musd": m.get("deal_ev_m"),
                       "ev_to_ebitda_x": None, "employees": m.get("employees"), "hq": m.get("hq"),
                       "sector": m.get("sector"), "industry": m.get("industry"), "website": m.get("website")},
            "transaction": m.get("transaction"), "owner_short": m.get("owner_short"),
            "ownership_strip": m.get("ownership_strip"), "ownership_source_short": m.get("ownership_source_short"),
        }
        self.mgmt = {"source": m.get("ownership_source"), "snapshot_date": m.get("as_of"),
                     "officers": m.get("officers", []), "owners": m.get("owners", []),
                     "ownership_chain": m.get("ownership_chain"), "board": m.get("board", [])}

    def list_documents(self):
        out = []
        for doc_id, d in self.docs.items():
            _, pages = _page(d["text"], 1)
            out.append({"doc_id": doc_id, "title": d["title"], "filed": d["date"], "pages": pages})
        return out

    def read_document(self, doc_id, page=1):
        if doc_id not in self.docs:
            return {"error": f"unknown doc_id {doc_id}"}
        text, pages = _page(self.docs[doc_id]["text"], int(page or 1))
        return {"doc_id": doc_id, "page": int(page or 1), "pages": pages, "text": text}

    def search_documents(self, query, doc_ids=None):
        return _search(self.docs, query, doc_ids) or {"message": "no passages found; try fewer or different words "
                                                                  "(documents are in Italian)"}

    def get_financials(self):
        return self.fin

    def get_management_and_holders(self):
        return self.mgmt

    def get_sector_valuation_drivers(self):
        return {"message": "private company: no market valuation model; use the company's own KPIs"}

    def call(self, name, args):
        fn = getattr(self, name, None)
        if fn is None or name == "submit_profile":
            return {"error": f"unknown tool {name}"}
        try:
            return fn(**(args or {}))
        except TypeError as e:
            return {"error": f"bad arguments: {e}"}

    def data_blobs(self):
        return [{k: v for k, v in self.fin.items() if k != "line_evidence"}, self.mgmt]
