"""Document store: downloads the filings an analyst reads and keeps them as plain text.

For each company we cache, under data/cache/docs/<TICKER>/:
  * latest 10-K: Item 1 (Business), Item 1A (Risk factors), Item 7 (MD&A) and every note to the financial statements;
  * latest earnings release (8-K Item 2.02, Exhibit 99.1);
  * latest proxy statement (DEF 14A).
Each document gets a stable id (e.g. "10K-ITEM1", "10K-NOTE-14", "ER", "PROXY") used in citations.
"""
import json
import re

from . import config

_IDENTITY_SET = False


def _edgar():
    global _IDENTITY_SET
    import edgar
    if not _IDENTITY_SET:
        edgar.set_identity(config.SEC_IDENTITY)
        _IDENTITY_SET = True
    return edgar


def _clean(text):
    text = text or ""
    text = text.replace("\xa0", " ")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _note_text(note):
    """Note text; for table-only notes (e.g. segment tables) fall back to the tables / HTML."""
    text = note.text
    text = text() if callable(text) else text
    if text and len(text) > 200:
        return text
    try:
        tables = note.tables() if callable(note.tables) else note.tables
        parts = [str(t) for t in (tables or [])]
        if sum(len(p) for p in parts) > 200:
            return "\n\n".join(parts)
    except Exception:
        pass
    try:
        h = note.html() if callable(note.html) else note.html
        if h:
            import html as _h
            t = re.sub(r"<(br|/p|/tr|/div)[^>]*>", "\n", str(h))
            t = re.sub(r"</t[dh]>", " | ", t)
            return _h.unescape(re.sub(r"<[^>]+>", " ", t))
    except Exception:
        pass
    return text


def _url(filing):
    for attr in ("filing_url", "homepage_url", "url"):
        v = getattr(filing, attr, None)
        if v:
            return str(v)
    return ""


def _tenk_docs(company):
    docs = {}
    filing = company.get_filings(form="10-K")[0]
    meta = {"form": "10-K", "date": str(filing.filing_date), "url": _url(filing),
            "period": str(getattr(filing, "period_of_report", ""))}
    tenk = filing.obj()
    for doc_id, attr, item, title in [
        ("10K-ITEM1", "business", "Item 1", "10-K Item 1 - Business"),
        ("10K-ITEM1A", "risk_factors", "Item 1A", "10-K Item 1A - Risk factors"),
        ("10K-ITEM7", "management_discussion", "Item 7", "10-K Item 7 - MD&A"),
    ]:
        text = None
        try:
            text = getattr(tenk, attr)
        except Exception:
            pass
        if not text:
            try:
                text = tenk[item]
            except Exception:
                text = None
        if text:
            docs[doc_id] = {**meta, "title": title, "text": _clean(str(text))}
    try:
        for i, note in enumerate(tenk.notes, start=1):
            text = _note_text(note)
            if text and len(text) > 200:
                docs[f"10K-NOTE-{i}"] = {**meta, "title": f"10-K Note {i} - {note.title}", "text": _clean(text)}
    except Exception as e:
        print("notes unavailable:", e)
    return docs


def _twentyf_docs(company):
    """Foreign private issuers (e.g. TotalEnergies) file a 20-F instead of a 10-K."""
    docs = {}
    filing = company.get_filings(form="20-F")[0]
    meta = {"form": "20-F", "date": str(filing.filing_date), "url": _url(filing),
            "period": str(getattr(filing, "period_of_report", ""))}
    obj = filing.obj()
    for doc_id, item, title in [("20F-ITEM4", "Item 4", "20-F Item 4 - Information on the company"),
                                ("20F-ITEM5", "Item 5", "20-F Item 5 - Operating and financial review"),
                                ("20F-ITEM3", "Item 3", "20-F Item 3 - Key information and risk factors"),
                                ("20F-ITEM7", "Item 7", "20-F Item 7 - Major shareholders")]:
        try:
            text = obj[item]
        except Exception:
            text = None
        if text and len(str(text)) > 1500 and "incorporated herein by reference" not in str(text)[:1200]:
            docs[doc_id] = {**meta, "title": title, "text": _clean(str(text))}
        elif text:
            docs[doc_id] = {**meta, "title": title + " (cross-reference only)", "text": _clean(str(text))}
    try:
        for i, note in enumerate(obj.notes, start=1):
            text = _note_text(note)
            if text and len(text) > 200:
                docs[f"20F-NOTE-{i}"] = {**meta, "title": f"20-F Note {i} - {note.title}", "text": _clean(text)}
    except Exception as e:
        print("notes unavailable:", e)
    return docs


def _earnings_release_6k(company, lookback=15):
    """Quarterly results press release furnished on Form 6-K (Exhibit 99.x)."""
    for f in company.get_filings(form="6-K").head(lookback):
        for a in f.attachments:
            if str(a.document_type).startswith("EX-99"):
                text = a.text() if callable(getattr(a, "text", None)) else a.content
                head = (text or "")[:1500].lower()
                if "results" in head and any(q in head for q in ("first quarter", "second quarter", "third quarter",
                                                                 "fourth quarter", "full-year", "full year", "1q", "2q", "3q", "4q")):
                    return {"ER": {"form": "6-K (Ex. 99)", "date": str(f.filing_date), "url": _url(f),
                                   "title": "Latest results release (6-K)", "text": _clean(text)}}
    return {}


def _earnings_release(company, lookback=20):
    for f in company.get_filings(form="8-K").head(lookback):
        if f.items and "2.02" in str(f.items):
            for a in f.attachments:
                if str(a.document_type).startswith("EX-99"):
                    text = a.text() if callable(getattr(a, "text", None)) else a.content
                    return {"ER": {"form": "8-K Item 2.02 (Ex. 99.1)", "date": str(f.filing_date),
                                   "url": _url(f), "title": "Latest earnings release (8-K Ex. 99.1)",
                                   "text": _clean(text)}}
    return {}


DEAL_WORDS = r"acqui|merger|agreement to (acquire|sell|combine)|completion of|completes|closing of|divest|disposal|sale of|joint venture|stake in|tender offer|business combination|shares (were |will be )?issued|share capital"


def _recent_news(company, form, days=365, cap=16, scan=60):
    """Material-event press releases of the last 12 months (8-K Items 1.01/2.01/7.01/8.01, or the EX-99
    exhibits of 6-K filings, which foreign issuers often bundle monthly) that announce a transaction.
    The latest results release (ER) does not cover deals signed after it."""
    import datetime as dt
    cutoff = dt.date.today() - dt.timedelta(days=days)
    hits = []
    for f in company.get_filings(form=form).head(scan):
        if f.filing_date < cutoff:
            break
        if form == "8-K" and not any(i in str(f.items) for i in ("1.01", "2.01", "7.01", "8.01")):
            continue
        for a in f.attachments:
            if not str(a.document_type).startswith("EX-99"):
                continue
            try:
                text = a.text() if callable(getattr(a, "text", None)) else a.content
            except Exception:
                continue
            text = text or ""
            lines = [l.strip() for l in text[:1500].split("\n") if len(l.strip()) > 20]
            title = " ".join(lines[:2])[:220] if lines else "Press release"
            if re.search(r"transactions in own shares|quarter \d{4} results|interim dividend|annual report|earnings call|elects|appoint", title, re.I):
                continue
            score = 2 * bool(re.search(DEAL_WORDS, title, re.I)) + bool(re.search(DEAL_WORDS, text[:1500], re.I))
            recent = f.filing_date >= dt.date.today() - dt.timedelta(days=120)
            if score >= 2 or (score and recent):     # deal in the title, or deal in the text of a recent release
                hits.append((score, str(f.filing_date), {"form": f"{form} {a.document_type} (press release)",
                             "date": str(f.filing_date), "url": _url(f), "title": f"News: {title}",
                             "text": _clean(text)[:8000]}))
    hits.sort(key=lambda h: h[1], reverse=True)
    seen, unique = set(), []
    for h in hits:                      # the same release can be furnished twice
        k = re.sub(r"\W+", " ", h[2]["title"].lower())[:70]
        if k not in seen:
            seen.add(k)
            unique.append(h)
    hits = unique
    keep = sorted(hits[:cap], key=lambda h: h[1], reverse=True)
    return {f"NEWS-{i}": h[2] for i, h in enumerate(keep, start=1)}

def _proxy(company):
    filings = company.get_filings(form="DEF 14A")
    if not filings or len(filings) == 0:
        return {}
    f = filings[0]
    return {"PROXY": {"form": "DEF 14A", "date": str(f.filing_date), "url": _url(f),
                      "title": "Proxy statement (DEF 14A)", "text": _clean(f.text())}}


def load_documents(ticker, refresh=False):
    """Return {doc_id: {title, form, date, url, text}} for a ticker, using the disk cache."""
    folder = config.CACHE / "docs" / ticker.upper()
    index = folder / "index.json"
    if index.exists() and not refresh:
        meta = json.loads(index.read_text())
        for doc_id, m in meta.items():
            m["text"] = (folder / f"{doc_id}.txt").read_text()
        return meta
    if config.LLM_MODE == "replay":
        raise FileNotFoundError(f"No cached documents for {ticker} (replay mode)")

    edgar = _edgar()
    company = edgar.Company(ticker)
    docs = {}
    try:
        docs.update(_tenk_docs(company))
        steps = (_earnings_release, _proxy, lambda c: _recent_news(c, "8-K"))
    except Exception:
        docs.update(_twentyf_docs(company))          # foreign private issuer
        steps = (_earnings_release_6k, lambda c: _recent_news(c, "6-K"))
    for fn in steps:
        try:
            docs.update(fn(company))
        except Exception as e:
            print(f"{ticker}: {getattr(fn, '__name__', 'step')} failed: {e}")
    folder.mkdir(parents=True, exist_ok=True)
    for doc_id, d in docs.items():
        (folder / f"{doc_id}.txt").write_text(d["text"])
    index.write_text(json.dumps({k: {kk: vv for kk, vv in v.items() if kk != "text"} for k, v in docs.items()},
                                indent=1))
    return docs


# ---------- document roles (10-K and 20-F filers) ----------

ROLES = {
    "business": ("10K-ITEM1", "20F-ITEM4", "20F-ITEM5"),
    "mdna": ("10K-ITEM7", "20F-ITEM5"),
    "risks": ("10K-ITEM1A", "20F-ITEM3"),
    "ownership": ("PROXY", "20F-ITEM7"),
}


def by_role(docs, role):
    for doc_id in ROLES[role]:
        d = docs.get(doc_id)
        if d and "cross-reference only" not in d["title"]:
            return doc_id, d
    return None, None


def is_note(doc_id):
    return "-NOTE-" in doc_id


# ---------- text helpers used by tools and verifier ----------

def normalise(s):
    s = (s or "").lower().replace("’", "'").replace("“", '"').replace("”", '"').replace("—", "-").replace("–", "-")
    return re.sub(r"\s+", " ", s).strip()


def page(text, n, size=config.PAGE_CHARS):
    pages = max(1, -(-len(text) // size))
    n = min(max(1, n), pages)
    return text[(n - 1) * size: n * size], pages


def search(docs, query, doc_ids=None, window=450, max_hits=8):
    """Case-insensitive search for all terms of the query; returns passages with their doc id."""
    terms = [t for t in re.split(r"\s+", query.lower()) if t]
    hits = []
    for doc_id, d in docs.items():
        if doc_ids and doc_id not in doc_ids:
            continue
        low = d["text"].lower()
        anchor = terms[0] if terms else ""
        for m in re.finditer(re.escape(anchor), low):
            start = max(0, m.start() - window)
            end = min(len(low), m.end() + window)
            chunk = low[start:end]
            if all(t in chunk for t in terms):
                hits.append({"doc_id": doc_id, "title": d["title"], "offset": m.start(),
                             "passage": d["text"][start:end]})
                if len([h for h in hits if h["doc_id"] == doc_id]) >= 3:
                    break
        if len(hits) >= max_hits:
            break
    return hits[:max_hits]
