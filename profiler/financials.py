"""Structured data: historical financials (SEC XBRL) and market data (Yahoo Finance).

Numbers shown on the profile come only from here or from a verbatim quote in a filing.
"""
import json
import time

import numpy as np
import pandas as pd
import requests

from . import config

FLOW_TAGS = {
    "revenue": ["Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax",
                "RevenueFromContractWithCustomerIncludingAssessedTax", "SalesRevenueNet", "SalesRevenueGoodsNet",
                "Revenue", "RevenueFromContractsWithCustomers"],
    "cost_of_revenue": ["CostOfRevenue", "CostOfGoodsAndServicesSold", "CostOfGoodsSold",
                        "CostOfGoodsAndServiceExcludingDepreciationDepletionAndAmortization"],
    "gross_profit": ["GrossProfit"],
    "operating_income": ["OperatingIncomeLoss", "ProfitLossFromOperatingActivities"],
    "net_income": ["NetIncomeLoss", "ProfitLossAttributableToOwnersOfParent", "ProfitLoss"],
    "d_and_a": ["DepreciationDepletionAndAmortization", "DepreciationAndAmortization",
                "DepreciationAmortizationAndAccretionNet", "Depreciation",
                "DepreciationAndAmortisationExpense",
                "DepreciationAmortisationAndImpairmentLossReversalOfImpairmentLossRecognisedInProfitOrLoss",
                "AdjustmentsForDepreciationAndAmortisationExpenseAndImpairmentLossReversalOfImpairmentLossRecognisedInProfitOrLoss"],
    "capex": ["PaymentsToAcquirePropertyPlantAndEquipment", "PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities",
              "PurchaseOfPropertyPlantAndEquipment", "AdditionsOtherThanThroughBusinessCombinationsPropertyPlantAndEquipment",
              "AdditionsOtherThanThroughBusinessCombinationsPropertyPlantAndEquipmentIncludingRightofuseAssets"],
    "dividends": ["PaymentsOfDividendsCommonStock", "PaymentsOfDividends",
                  "DividendsPaidToEquityHoldersOfParentClassifiedAsFinancingActivities", "DividendsPaid"],
    "buybacks": ["PaymentsForRepurchaseOfCommonStock", "PaymentsToAcquireOrRedeemEntitysShares", "PurchaseOfTreasuryShares"],
    "r_and_d": ["ResearchAndDevelopmentExpense", "ResearchAndDevelopmentExpenseExcludingAcquiredInProcessCost"],
    "impairments": ["GoodwillAndIntangibleAssetImpairment", "GoodwillImpairmentLoss", "AssetImpairmentCharges",
                    "ImpairmentOfIntangibleAssetsExcludingGoodwill"],
    "cfo": ["NetCashProvidedByUsedInOperatingActivities", "CashFlowsFromUsedInOperatingActivities"],
}
INSTANT_TAGS = {
    "cash": ["CashAndCashEquivalentsAtCarryingValue",
             "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents", "CashAndCashEquivalents"],
    "long_term_debt": ["LongTermDebt", "LongTermDebtNoncurrent", "LongtermBorrowings", "NoncurrentPortionOfNoncurrentBorrowings"],
    "short_term_debt": ["LongTermDebtCurrent", "ShortTermBorrowings", "DebtCurrent", "ShorttermBorrowings",
                        "CurrentBorrowingsAndCurrentPortionOfNoncurrentBorrowings"],
    "equity": ["StockholdersEquity", "EquityAttributableToOwnersOfParent"],
}


def _headers():
    return {"User-Agent": config.SEC_IDENTITY, "Accept-Encoding": "gzip, deflate"}


def _cik(ticker):
    path = config.CACHE / "company_tickers.json"
    if not path.exists():
        r = requests.get("https://www.sec.gov/files/company_tickers.json", headers=_headers(), timeout=30)
        r.raise_for_status()
        path.write_text(r.text)
    for row in json.loads(path.read_text()).values():
        if row["ticker"].upper() == ticker.upper().replace("-", "."):
            return int(row["cik_str"])
    raise KeyError(f"CIK not found for {ticker}")


def _facts(cf, tag):
    node = None
    for ns in ("us-gaap", "ifrs-full"):
        node = cf.get("facts", {}).get(ns, {}).get(tag)
        if node and "USD" in node.get("units", {}):
            break
        node = None
    if not node:
        return pd.DataFrame()
    df = pd.DataFrame(node["units"]["USD"])
    df = df[df["form"].isin(["10-K", "10-K/A", "20-F", "20-F/A"])].copy()
    if df.empty:
        return df
    for c in ("end", "filed", "start"):
        if c in df:
            df[c] = pd.to_datetime(df[c])
    return df


def _extract(cf, tags, flow=True):
    out = {}
    for tag in tags:
        df = _facts(cf, tag)
        if df.empty:
            continue
        if flow:
            if "start" not in df:
                continue
            days = (df["end"] - df["start"]).dt.days
            df = df[(days >= 330) & (days <= 400)]
        df = df.sort_values("filed").groupby("end").tail(1)
        df["fy"] = df["end"].dt.year
        df = df.sort_values("end").groupby("fy").tail(1)
        for _, r in df.iterrows():
            out.setdefault(int(r["fy"]), (float(r["val"]), tag, str(r["end"].date())))
    return out


def sec_financials(ticker, years=4):
    """Annual financials from SEC companyfacts, cached. Returns a DataFrame indexed by fiscal year."""
    path = config.CACHE / "sec" / f"{ticker.upper()}.json"
    if path.exists():
        rows = json.loads(path.read_text())
    else:
        if config.LLM_MODE == "replay":
            raise FileNotFoundError(f"No cached SEC data for {ticker}")
        url = f"https://data.sec.gov/api/xbrl/companyfacts/CIK{_cik(ticker):010d}.json"
        r = requests.get(url, headers=_headers(), timeout=60)
        r.raise_for_status()
        cf = r.json()
        rows = []
        for metric, tags in FLOW_TAGS.items():
            for fy, (v, tag, end) in _extract(cf, tags, True).items():
                rows.append({"fy": fy, "metric": metric, "value": v, "tag": tag, "end": end})
        for metric, tags in INSTANT_TAGS.items():
            for fy, (v, tag, end) in _extract(cf, tags, False).items():
                rows.append({"fy": fy, "metric": metric, "value": v, "tag": tag, "end": end})
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(rows))
        time.sleep(0.15)
    df = pd.DataFrame(rows)
    if df.empty:
        return df
    wide = df.pivot_table(index="fy", columns="metric", values="value").sort_index()
    ends = df[df["metric"] == "revenue"].set_index("fy")["end"]
    for c in set(FLOW_TAGS) | set(INSTANT_TAGS):
        if c not in wide:
            wide[c] = np.nan
    gp_fallback = wide["revenue"] - wide["cost_of_revenue"]
    wide["gross_profit"] = wide["gross_profit"].fillna(gp_fallback)
    # Adjusted EBITDA: operating income + D&A + reported impairments (non-cash, one-off), as bankers normalise
    wide["ebitda"] = wide["operating_income"] + wide["d_and_a"] + wide["impairments"].fillna(0)
    wide["total_debt"] = wide[["long_term_debt", "short_term_debt"]].sum(axis=1, min_count=1)
    wide["net_debt"] = wide["total_debt"] - wide["cash"]
    wide["fcf"] = wide["cfo"] - wide["capex"]
    wide["gross_margin"] = wide["gross_profit"] / wide["revenue"]
    wide["ebitda_margin"] = wide["ebitda"] / wide["revenue"]
    wide["fcf_margin"] = wide["fcf"] / wide["revenue"]
    wide["shareholder_returns"] = wide[["dividends", "buybacks"]].sum(axis=1, min_count=1)
    wide["capex_pct"] = wide["capex"] / wide["revenue"]
    wide["r_and_d_pct"] = wide["r_and_d"] / wide["revenue"]
    wide["net_debt_to_ebitda"] = wide["net_debt"] / wide["ebitda"]
    wide["revenue_growth"] = wide["revenue"].pct_change()
    wide["period_end"] = ends.reindex(wide.index)
    wide = wide[wide["revenue"].notna()]
    return wide.tail(years)


def market_data(ticker):
    """Yahoo Finance snapshot (cached): valuation, description, officers, holders, consensus."""
    path = config.CACHE / "market" / f"{ticker.upper()}.json"
    if path.exists():
        return json.loads(path.read_text())
    if config.LLM_MODE == "replay":
        raise FileNotFoundError(f"No cached market data for {ticker}")
    import yfinance as yf
    t = yf.Ticker(ticker.replace(".", "-"))
    info = t.info or {}
    out = {"snapshot_date": pd.Timestamp.today().strftime("%Y-%m-%d"), "info": info}
    for name in ("institutional_holders", "major_holders", "revenue_estimate"):
        try:
            d = getattr(t, name)
            out[name] = None if d is None else d.reset_index().to_dict(orient="records")
        except Exception:
            out[name] = None
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(out, default=str))
    return out


def _fmt_money(x):
    if x is None or (isinstance(x, float) and np.isnan(x)):
        return None
    return round(float(x) / 1e6, 1)


def financial_summary(ticker):
    """Compact, JSON-friendly summary given to the agent (USD millions)."""
    fin = sec_financials(ticker)
    mkt = market_data(ticker)
    info = mkt["info"]
    hist = []
    for fy, r in fin.iterrows():
        hist.append({
            "fiscal_year": f"FY{fy}", "period_end": r.get("period_end"),
            "revenue_musd": _fmt_money(r["revenue"]), "ebitda_musd": _fmt_money(r["ebitda"]),
            "gross_profit_musd": _fmt_money(r["gross_profit"]), "net_income_musd": _fmt_money(r["net_income"]),
            "fcf_musd": _fmt_money(r["fcf"]), "net_debt_musd": _fmt_money(r["net_debt"]),
            "revenue_growth_pct": None if pd.isna(r["revenue_growth"]) else round(100 * r["revenue_growth"], 1),
            "gross_margin_pct": None if pd.isna(r["gross_margin"]) else round(100 * r["gross_margin"], 1),
            "ebitda_margin_pct": None if pd.isna(r["ebitda_margin"]) else round(100 * r["ebitda_margin"], 1),
            "fcf_margin_pct": None if pd.isna(r["fcf_margin"]) else round(100 * r["fcf_margin"], 1),
            "operating_income_musd": _fmt_money(r["operating_income"]), "cfo_musd": _fmt_money(r["cfo"]),
            "capex_musd": _fmt_money(r["capex"]),
            "capex_pct_revenue": None if pd.isna(r["capex_pct"]) else round(100 * r["capex_pct"], 1),
            "dividends_musd": _fmt_money(r["dividends"]), "buybacks_musd": _fmt_money(r["buybacks"]),
            "shareholder_returns_musd": _fmt_money(r["shareholder_returns"]),
            "r_and_d_musd": _fmt_money(r["r_and_d"]),
            "r_and_d_pct_revenue": None if pd.isna(r["r_and_d_pct"]) else round(100 * r["r_and_d_pct"], 1),
            "net_debt_to_ebitda_x": None if pd.isna(r["net_debt_to_ebitda"]) else round(r["net_debt_to_ebitda"], 2),
        })
    est = []
    for row in mkt.get("revenue_estimate") or []:
        period = row.get("period") or row.get("index")
        if period in ("0y", "+1y"):
            est.append({"period": period, "revenue_avg_musd": _fmt_money(row.get("avg")),
                        "growth_pct": None if row.get("growth") is None else round(100 * float(row["growth"]), 1),
                        "n_analysts": row.get("numberOfAnalysts")})
    last = fin.iloc[-1] if len(fin) else None
    cagr = None
    if len(fin) >= 3 and fin["revenue"].iloc[0] > 0:
        n = len(fin) - 1
        cagr = float(round(100 * ((fin["revenue"].iloc[-1] / fin["revenue"].iloc[0]) ** (1 / n) - 1), 1))
    ebitda_ttm = info.get("ebitda")
    nd = (info.get("totalDebt") or 0) - (info.get("totalCash") or 0)
    return {
        "currency": "USD", "unit": "millions", "source": "SEC XBRL companyfacts (10-K); Yahoo Finance",
        "market_snapshot_date": mkt["snapshot_date"],
        "history": hist,
        "consensus_revenue": est,
        "computed": {
            "revenue_cagr_pct": cagr,
            "latest_ebitda_margin_pct": hist[-1]["ebitda_margin_pct"] if hist else None,
            "net_debt_to_ebitda_x": round(nd / ebitda_ttm, 2) if ebitda_ttm and ebitda_ttm > 0 else None,
        },
        "market": {
            "name": info.get("longName") or info.get("shortName"),
            "market_cap_musd": _fmt_money(info.get("marketCap")),
            "enterprise_value_musd": _fmt_money(info.get("enterpriseValue")),
            "ev_to_ebitda_x": info.get("enterpriseToEbitda"), "ev_to_revenue_x": info.get("enterpriseToRevenue"),
            "trailing_pe_x": info.get("trailingPE"),
            "employees": info.get("fullTimeEmployees"),
            "hq": ", ".join(x for x in [info.get("city"), info.get("state"), info.get("country")] if x),
            "sector": info.get("sector"), "industry": info.get("industry"), "website": info.get("website"),
            "pct_held_insiders": info.get("heldPercentInsiders"),
            "pct_held_institutions": info.get("heldPercentInstitutions"),
        },
    }


def management_and_holders(ticker):
    mkt = market_data(ticker)
    info = mkt["info"]
    officers = [{k: o.get(k) for k in ("name", "title", "age", "yearBorn")} for o in info.get("companyOfficers", [])]
    holders = []
    for h in (mkt.get("institutional_holders") or [])[:10]:
        holders.append({"holder": h.get("Holder"), "pct_held": h.get("pctHeld"), "date_reported": h.get("Date Reported")})
    return {"source": "Yahoo Finance", "snapshot_date": mkt["snapshot_date"],
            "officers": officers[:10], "top_institutional_holders": holders,
            "pct_held_insiders": info.get("heldPercentInsiders"),
            "pct_held_institutions": info.get("heldPercentInstitutions"),
            "business_summary": info.get("longBusinessSummary")}


def price_history(ticker, period="3y", interval="1wk", benchmark="^GSPC"):
    """Weekly closing prices of the stock and of the S&P 500 (cached)."""
    path = config.CACHE / "market" / f"{ticker.upper()}_prices_{period}.json"
    if path.exists():
        return json.loads(path.read_text())
    if config.LLM_MODE == "replay":
        return None
    import yfinance as yf
    out = {"period": period, "benchmark": benchmark}
    for key, tk in (("stock", ticker.replace(".", "-")), ("bench", benchmark)):
        h = yf.Ticker(tk).history(period=period, interval=interval, auto_adjust=True)
        out[key] = [{"date": d.strftime("%Y-%m-%d"), "close": round(float(c), 2)}
                    for d, c in zip(h.index, h["Close"]) if c == c]
    path.write_text(json.dumps(out))
    return out
