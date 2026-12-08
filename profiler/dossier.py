"""Pre-read dossier: the analyst's reading list, assembled before the model starts.

Instead of letting the model spend 20+ tool calls opening documents one by one, the key passages are
extracted deterministically and given in the first message (Item 1, segment/revenue/concentration/M&A notes,
MD&A highlights, earnings release, proxy ownership table, risk-factor headings, structured data). The agent
then uses tools only for gaps. This cuts calls per profile from ~25 to ~5, which lowers cost and latency
and makes runs easier to reproduce.
"""
import json
import re

NOTE_KEYWORDS = r"segment|revenue|concentration|geograph|customer|acquisition|business combination|merger|subsequent|debt|borrowing"


def _cut(text, n):
    text = text or ""
    return text if len(text) <= n else text[:n] + " [...]"


def _windows(text, pattern, width=900, max_hits=4):
    out, last_end = [], -1
    for m in re.finditer(pattern, text, re.I):
        s, e = max(0, m.start() - width // 3), min(len(text), m.end() + width)
        if s < last_end:
            continue
        out.append(text[s:e])
        last_end = e
        if len(out) >= max_hits:
            break
    return out


def _risk_headings(text, max_items=25):
    """Risk factor headings: short standalone lines/sentences, typically bold in the filing."""
    heads = []
    for line in text.split("\n"):
        line = line.strip()
        if 40 <= len(line) <= 260 and not line.endswith(":") and line[0].isupper() and \
                re.search(r"\b(could|may|might|risk|adversely|harm|depend|fail)", line, re.I):
            heads.append(line)
        if len(heads) >= max_items:
            break
    return heads


def build(tb, budget_chars=100000):
    from .documents import by_role, is_note
    docs, parts = tb.docs, []

    def add(title, doc_id, text):
        if text:
            parts.append(f"=== {title} [doc_id: {doc_id}] ===\n{text.strip()}\n")

    biz_id, biz = by_role(docs, "business")
    if biz:
        add(f"{biz['title']} (beginning)", biz_id, _cut(biz["text"], 16000))
    if tb.mgmt.get("business_summary"):
        parts.append("=== Business summary (Yahoo Finance, context only, not citable) ===\n" + tb.mgmt["business_summary"] + "\n")
    for doc_id, d in docs.items():
        if is_note(doc_id) and re.search(NOTE_KEYWORDS, d["title"], re.I):
            add(d["title"], doc_id, _cut(d["text"], 7000))
    mda_id, mda = by_role(docs, "mdna")
    if mda:
        if mda_id != biz_id:
            add(f"{mda['title']} (beginning)", mda_id, _cut(mda["text"], 6000))
        kpi = _windows(mda["text"], r"key (performance|operating|business) (indicators|metrics)|we (measure|monitor)|comparable (sales|store)|backlog|remaining performance obligations|annual recurring revenue|subscribers|members|production|boe|kboe|LNG|refining|capacity|utilization|gearing|ROACE|load factor", 1200, 6)
        if kpi:
            add(f"{mda['title']}, passages on operating KPIs", mda_id, "\n[...]\n".join(kpi))
    er = docs.get("ER", {})
    add(f"{er.get('title', 'Latest earnings release')}, filed {er.get('date', '')}: the MOST RECENT figures "
        f"(use them for net debt, gearing, leverage, guidance)", "ER", _cut(er.get("text"), 10000))
    news = [(k, d) for k, d in docs.items() if k.startswith("NEWS-")]
    if news:
        parts.append("=== RECENT DEVELOPMENTS: press releases on transactions, last 12 months, newest first ===\n"
                     "(status matters: 'signs agreement' = pending; 'completes'/'finalizes' = closed)\n")
        for k, d in news:
            add(f"{d['title']} (filed {d['date']})", k, _cut(d["text"], 900))
    own_id, own_doc = by_role(docs, "ownership")
    if own_doc:
        own = _windows(own_doc["text"], r"beneficial owner|more than (5|five) ?(%|percent)|security ownership of certain|major shareholders|voting rights", 2200, 2)
        if own:
            add(f"{own_doc['title']}, ownership passages", own_id, "\n[...]\n".join(own))
    rk_id, rk = by_role(docs, "risks")
    if rk:
        add(f"{rk['title']}, risk factor headings (quote them verbatim)", rk_id, "\n".join(_risk_headings(rk["text"])))

    structured = {
        "financials": tb.fin, "management_and_holders": {k: v for k, v in tb.mgmt.items() if k != "business_summary"},
        "sector_valuation_drivers": tb.get_sector_valuation_drivers(),
        "documents_available": tb.list_documents(),
    }
    text = "\n".join(parts)
    if len(text) > budget_chars:
        text = text[:budget_chars] + "\n[dossier truncated; use the tools to read more]"
    return ("STRUCTURED DATA (numbers you may use)\n" + json.dumps(structured, default=str)
            + "\n\nDOSSIER (verbatim passages; cite doc_id and copy quotes exactly)\n" + text)


def _section(text, start_pat, end_pat, n):
    m = re.search(start_pat, text, re.I | re.M)
    if not m:
        return ""
    rest = text[m.start():]
    e = re.search(end_pat, rest[200:], re.I | re.M)
    return _cut(rest[: 200 + e.start()] if e else rest, n)


def build_private(tb, budget_chars=100000):
    """Dossier for a private company: management report, key notes, the latest parent filing's events,
    registry ownership/board exports and press releases. Documents are Italian (OCR of deposited filings)."""
    docs, parts = tb.docs, []

    def add(title, doc_id, text):
        if text and text.strip():
            parts.append(f"=== {title} [doc_id: {doc_id}] ===\n{text.strip()}\n")

    cons = sorted([k for k in docs if k.startswith("CONS-")], reverse=True)
    if cons:
        latest = cons[0]
        t = docs[latest]["text"]
        add(f"{docs[latest]['title']}: management report (relazione sulla gestione), KPIs and events", latest,
            _section(t, r"^\s*Relazione sulla gestione\s*$", r"Relazione della societ. di revisione", 24000))
        add(f"{docs[latest]['title']}: glossary of alternative performance measures", latest,
            "\n".join(_windows(t, r"Fatturato System-wide Gross Revenue|EBITDA Adjusted:", 900, 2)))
        add(f"{docs[latest]['title']}: income statement, balance sheet, cash flow", latest,
            _section(t, r"Prospetto di Conto Economico Consolidato", r"Prospetto delle Variazioni del Patrimonio", 9000))
        for title, pat in [("revenue note", r"^\s*7\.\s+Ricavi"), ("business combinations note", r"^\s*6\.\s+Aggregazioni aziendali"),
                           ("borrowings note", r"^\s*21\.\s+Finanziamenti"), ("subsequent events", r"Fatti di rilievo avvenuti dopo")]:
            add(f"{docs[latest]['title']}: {title}", latest, _section(t, pat, r"^\s*\d{1,2}\.\s+[A-Z]", 3500))
        if len(cons) > 1:
            prev = cons[1]
            add(f"{docs[prev]['title']}: management report KPIs (prior year, pre-restatement basis)", prev,
                "\n[...]\n".join(_windows(docs[prev]["text"], r"principali indicatori|System-wide Gross Revenue\s+\d", 1500, 2)))
    par = sorted([k for k in docs if k.startswith("PARENT-")], reverse=True)
    if par:
        t = docs[par[0]]["text"]
        add(f"{docs[par[0]]['title']}: subsequent events and shareholders", par[0],
            "\n[...]\n".join(_windows(t, r"fatti di rilievo avvenuti dopo|Capitale Sociale\s*$|svalutata per euro|binding offer", 1600, 4)))
    for k in ("ORBIS-OWNERSHIP", "ORBIS-BOARD"):
        if k in docs:
            add(docs[k]["title"], k, _cut(re.sub(r"\n\s*\n+", "\n", docs[k]["text"]), 3500))
    news = sorted([(d["date"], k) for k, d in docs.items() if k.startswith("NEWS-")], reverse=True)
    if news:
        parts.append("=== RECENT DEVELOPMENTS: press releases and press coverage, newest first ===\n")
        for _, k in news:
            add(f"{docs[k]['title']} ({docs[k]['date']})", k, _cut(docs[k]["text"], 2200))
    structured = {"financials": {k: v for k, v in tb.fin.items() if k != "line_evidence"},
                  "management_and_owners": tb.mgmt, "documents_available": tb.list_documents()}
    text = "\n".join(parts)
    if len(text) > budget_chars:
        text = text[:budget_chars] + "\n[dossier truncated; use the tools to read more]"
    return ("STRUCTURED DATA (numbers you may use; amounts in EUR millions although keys end in _musd)\n"
            + json.dumps(structured, default=str)
            + "\n\nDOSSIER (verbatim passages; cite doc_id and copy quotes exactly, in Italian)\n" + text)
