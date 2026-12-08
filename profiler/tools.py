"""Tools the agent can call. Each returns JSON-serialisable data."""
import json

import pandas as pd

from . import config, documents, financials

TOOL_SPECS = [
    {"name": "list_documents",
     "description": "List the filings available for this company (10-K sections and notes, latest earnings release, proxy) with their ids, dates and number of pages.",
     "parameters": {"type": "object", "properties": {}}},
    {"name": "read_document",
     "description": "Read one page (about 6,000 characters) of a document. Use the doc_id from list_documents.",
     "parameters": {"type": "object", "properties": {
         "doc_id": {"type": "string"}, "page": {"type": "integer", "description": "1-based page number"}},
         "required": ["doc_id"]}},
    {"name": "search_documents",
     "description": "Find passages containing ALL the given words (case-insensitive). Optionally restrict to some doc_ids. Use short queries, e.g. 'customer accounted', 'backlog', 'beneficial owner'.",
     "parameters": {"type": "object", "properties": {
         "query": {"type": "string"},
         "doc_ids": {"type": "array", "items": {"type": "string"}}},
         "required": ["query"]}},
    {"name": "get_financials",
     "description": "Historical annual financials from SEC XBRL (USD millions, last 4 fiscal years), consensus revenue estimates, computed ratios and market data (market cap, EV, multiples, employees, HQ).",
     "parameters": {"type": "object", "properties": {}}},
    {"name": "get_management_and_holders",
     "description": "Executive officers with titles and ages, top institutional holders and insider ownership (Yahoo Finance), plus a short business summary.",
     "parameters": {"type": "object", "properties": {}}},
    {"name": "get_sector_valuation_drivers",
     "description": "Metrics that best explain EV/EBITDA in this company's sector according to the project's ML model (XGBoost + SHAP on S&P 500 companies), with bootstrap stability.",
     "parameters": {"type": "object", "properties": {}}},
    {"name": "submit_profile",
     "description": "Submit the final profile as a JSON string following the required schema. The system verifies every citation and number and returns either status 'accepted' or a list of problems to fix.",
     "parameters": {"type": "object", "properties": {"profile_json": {"type": "string"}},
                    "required": ["profile_json"]}},
]

_YF_TO_GICS = {
    "Technology": "Information Technology", "Consumer Cyclical": "Consumer Discretionary",
    "Consumer Defensive": "Consumer Staples", "Industrials": "Industrials", "Healthcare": "Health Care",
}


class Toolbox:
    def __init__(self, ticker):
        self.ticker = ticker.upper()
        self.docs = documents.load_documents(self.ticker)
        self.fin = financials.financial_summary(self.ticker)
        self.mgmt = financials.management_and_holders(self.ticker)

    # --- tools ---
    def list_documents(self):
        out = []
        for doc_id, d in self.docs.items():
            _, pages = documents.page(d["text"], 1)
            out.append({"doc_id": doc_id, "title": d["title"], "filed": d["date"], "pages": pages})
        return out

    def read_document(self, doc_id, page=1):
        if doc_id not in self.docs:
            return {"error": f"unknown doc_id {doc_id}"}
        text, pages = documents.page(self.docs[doc_id]["text"], int(page or 1))
        return {"doc_id": doc_id, "page": int(page or 1), "pages": pages, "text": text}

    def search_documents(self, query, doc_ids=None):
        hits = documents.search(self.docs, query, doc_ids)
        return hits or {"message": "no passages found; try fewer or different words"}

    def get_financials(self):
        return self.fin

    def get_management_and_holders(self):
        return self.mgmt

    def get_sector_valuation_drivers(self):
        path = config.OUTPUTS / "kpi_candidates_by_sector.csv"
        sector = _YF_TO_GICS.get(self.fin["market"].get("sector"), self.fin["market"].get("sector"))
        if not path.exists():
            return {"message": "valuation-driver model not available"}
        df = pd.read_csv(path)
        df = df[df["sector"] == sector]
        if df.empty:
            return {"message": f"sector {sector} not covered by the model"}
        return {"sector": sector, "note": "rank by mean |SHAP|; top5_frequency = stability across 30 bootstrap refits",
                "drivers": df[["rank", "kpi", "direction", "top5_frequency"]].round(2).to_dict(orient="records")}

    def call(self, name, args):
        if name == "submit_profile":
            raise RuntimeError("submit_profile is handled by the agent")
        fn = getattr(self, name, None)
        if fn is None:
            return {"error": f"unknown tool {name}"}
        try:
            return fn(**(args or {}))
        except TypeError as e:
            return {"error": f"bad arguments: {e}"}

    def data_blobs(self):
        """Structured data used by the verifier to check numbers."""
        return [self.fin, self.mgmt, self.get_sector_valuation_drivers()]


def result_size(result):
    return len(json.dumps(result, default=str))
