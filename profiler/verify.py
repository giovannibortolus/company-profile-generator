"""Evidence checks and safety-net rules (docs/profile_spec.md, Sections 4 and 6).

verify(profile, toolbox) returns a report with:
  * citation checks: every quote must appear verbatim (whitespace-normalised) in the cited document;
  * number checks: every number in a bullet / tile / chart must appear in its quote, in the cited
    document, or in the structured data;
  * rule checks: mandatory content triggered by the filings (e.g. a customer >= 10% of revenue).
"""
import re

from . import config
from .documents import normalise

NUM_RE = re.compile(r"(?<![\w.])[-+]?\$?\d[\d,]*(?:\.\d+)?\s*(%|x|bn|billion|million|mn|m\b|k\b)?", re.I)


def _numbers(text):
    """Numbers in a string, ignoring years and footnote-like integers."""
    out = []
    for m in NUM_RE.finditer(text or ""):
        raw = m.group(0)
        unit = (m.group(1) or "").lower()
        digits = re.sub(r"[^\d.\-]", "", raw.split()[0] if unit else raw)
        try:
            v = float(digits)
        except ValueError:
            continue
        if not unit and v.is_integer() and 1900 <= v <= 2100:      # fiscal years
            continue
        if not unit and v.is_integer() and v < 10 and "." not in raw:  # small counts ("3 segments")
            continue
        out.append((v, unit, raw.strip()))
    return out


def _leaves(obj, acc):
    if isinstance(obj, dict):
        for v in obj.values():
            _leaves(v, acc)
    elif isinstance(obj, list):
        for v in obj:
            _leaves(v, acc)
    elif isinstance(obj, (int, float)) and not isinstance(obj, bool):
        acc.append(float(obj))
    elif isinstance(obj, str):
        for v, _, _ in _numbers(obj):
            acc.append(v)
        acc.extend(_it_numbers(obj))
    return acc


IT_NUM_RE = re.compile(r"(?<![\d.,])\(?\d{1,3}(?:\.\d{3})+(?:,\d+)?\)?|(?<![\d.,])\d+,\d+(?![\d.,])")


def _it_numbers(text):
    """Italian-formatted amounts ('1.359.261' thousands, '55,0' decimals) read the Italian way. Tables in Italian
    filings are often in EUR thousands, so large amounts are also offered in millions (a page says 'EUR 1.36bn')."""
    out = []
    if not re.search(r"\d\.\d{3}|\d,\d", text or ""):
        return out
    for m in IT_NUM_RE.finditer(text):
        t = m.group(0).strip("()").replace(".", "").replace(",", ".")
        try:
            v = float(t)
        except ValueError:
            continue
        out.append(v)
        if v >= 1000:
            out.append(v / 1000.0)
    return out


def _candidates(v, unit):
    """(value, scale) pairs the number could correspond to in the sources ($bn vs $m, %, thousands)."""
    c = [(v, 1.0)]
    if unit in ("bn", "billion"):
        c += [(v * 1000, 1000.0), (v * 1e9, 1e9)]
    if unit in ("million", "mn", "m"):
        c += [(v * 1e6, 1e6)]
    if unit == "%":
        c += [(v / 100, 0.01)]
    if unit == "k":
        c += [(v * 1000, 1000.0)]
    return c


def _decimals(raw):
    m = re.search(r"\d(?:[\d,]*)\.(\d+)", raw or "")
    return len(m.group(1)) if m else 0


def _match(v, unit, pool, raw=None):
    """True if v equals a source number up to the rounding shown on the page: '$3.96bn' matches 3,956 (millions)
    or 3,960, '16%' matches 15.87, but '141.3' does not match 141.0. The tolerance is half a unit of the last
    digit displayed, so coincidental near-matches in the data no longer pass."""
    d = _decimals(raw if raw is not None else str(v))
    for cand, scale in _candidates(v, unit):
        tol = 0.5 * 10 ** (-d) * scale * 1.0001
        for p in pool:
            if abs(cand - p) <= tol:
                return True
    return False


def _doc_numbers(doc_text, cache={}):
    # keyed by the text itself: an id() key can be reused by another document once the first is freed
    if doc_text not in cache:
        cache[doc_text] = _leaves(doc_text, [])
    return cache[doc_text]


def check_quote(source, docs):
    if not isinstance(source, dict):
        return False, "missing source"
    doc_id, quote = source.get("doc_id"), source.get("quote", "")
    if doc_id not in docs:
        return False, f"unknown doc_id {doc_id}"
    if len(quote.strip()) < 15:
        return False, "quote too short"
    hay = normalise(docs[doc_id]["text"])
    parts = [p for p in re.split(r"\.\.\.|…", quote) if len(p.strip()) >= 12]
    for p in parts or [quote]:
        if normalise(p) not in hay:
            return False, f"quote not found in {doc_id}: '{p.strip()[:80]}'"
    return True, ""


def _check_numbers(text, source, docs, data_pool):
    """Numbers in a statement must appear in its own quote or in the structured data
    (not merely somewhere in the cited document, which would be too lenient)."""
    problems = []
    pool = list(data_pool)
    if isinstance(source, dict):
        pool += _leaves(source.get("quote", ""), [])
    for v, unit, raw in _numbers(text):
        if not _match(v, unit, pool, raw):
            problems.append(f"number '{raw}' not found in source or data")
    return problems


def verify(profile, tb):
    """Check every statement of a profile (schema v2: modules made of components)."""
    docs = tb.docs
    data_pool = []
    for blob in tb.data_blobs():
        _leaves(blob, data_pool)
    items, problems = [], []

    def record(where, text, ok, why_list):
        items.append({"where": where, "text": text, "verified": ok})
        problems.extend(f"{where}: {w}" for w in why_list)

    def check_text(where, text, source, require_source=True):
        why = []
        ok_q = True
        if source or require_source:
            ok_q, msg = check_quote(source, docs)
            if not ok_q:
                why.append(msg)
        why += _check_numbers(text, source if ok_q else None, docs, data_pool)
        record(where, text, not why, why)

    def check_chart(where, c):
        src = c.get("source") or {}
        if src.get("doc_id"):
            ok_q, msg = check_quote(src, docs)
            if not ok_q:
                problems.append(f"{where}: {msg}")
        pool = data_pool + (_doc_numbers(docs[src["doc_id"]]["text"]) if src.get("doc_id") in docs else [])
        for it in c.get("items", []):
            raw_v = it.get("raw_value", it.get("value"))
            comps = it.get("raw_components")
            unit = c.get("unit", "")
            if comps:
                ok = (all(isinstance(x, (int, float)) and _match(float(x), unit, pool) for x in comps)
                      and isinstance(raw_v, (int, float)) and abs(sum(comps) - raw_v) <= 0.01 * max(1, abs(raw_v)))
            else:
                ok = isinstance(raw_v, (int, float)) and _match(float(raw_v), unit, pool)
            record(where, f"{it.get('label')}: {it.get('value')}", ok,
                   [] if ok else [f"value {raw_v} for '{it.get('label')}' not found in source or data"])

    def check_table(where, c):
        src = c.get("source") or {}
        pool = list(data_pool)
        if src.get("doc_id"):
            ok_q, msg = check_quote(src, docs)
            if not ok_q:
                problems.append(f"{where}: {msg}")
            if src.get("doc_id") in docs:
                pool += _doc_numbers(docs[src["doc_id"]]["text"])
        for r_i, row in enumerate(c.get("rows", [])):
            text = " | ".join(str(x) for x in row)
            bad = [f"number '{raw}' not found" for v, u, raw in _numbers(text) if not _match(v, u, pool, raw)]
            record(f"{where}.row{r_i + 1}", text, not bad, bad)

    def check_module(slot, mod):
        if not mod:
            return
        if mod.get("description"):
            check_text(f"{slot}.description", mod["description"], mod.get("description_source"))
        for k, c in enumerate(mod.get("components", []), start=1):
            where, t = f"{slot}.c{k}", c.get("type")
            if t == "bullets":
                for i, b in enumerate(c.get("items", []), start=1):
                    check_text(f"{where}.b{i}", f"{b.get('lead', '')} {b.get('text', '')}".strip(), b.get("source"))
            elif t in ("bar100", "donut"):
                check_chart(where, c)
            elif t == "callout":
                check_text(where, f"{c.get('value', '')} {c.get('label', '')}", c.get("source"))
            elif t == "timeline":
                for i, e in enumerate(c.get("events", []), start=1):
                    check_text(f"{where}.e{i}", f"{e.get('title', '')}. {e.get('detail', '')}", e.get("source"))
            elif t == "logos":
                for i, it in enumerate(c.get("items", []), start=1):
                    if it.get("note"):
                        check_text(f"{where}.l{i}", it["note"], it.get("source"), require_source=False)
            elif t == "table":
                check_table(where, c)
            elif t == "stock_chart":
                for i, a in enumerate(c.get("annotations", []), start=1):
                    check_text(f"{where}.a{i}", a.get("label", ""), a.get("source"))

    check_module("q1", profile.get("q1"))
    for i, row in enumerate(profile.get("q2", {}).get("table_rows", []) or [], start=1):
        if row.get("data"):
            continue
        check_table(f"q2.row{i}", {"source": row.get("source"),
                                   "rows": [[row.get("label", "")] + [str(x) for x in (row.get("values") or {}).values()]]})
    for i, t in enumerate(profile.get("q2", {}).get("kpi_tiles", []), start=1):
        text = f"{t.get('value', '')} {t.get('sub', '')}".strip()
        if t.get("basis") == "filing":
            check_text(f"q2.tile{i}", text, t.get("source"))
        else:
            why = _check_numbers(text, None, docs, data_pool)
            record(f"q2.tile{i}", f"{t.get('label')}: {text}", not why, why)
    check_module("q3", profile.get("q3"))
    check_module("q4", profile.get("q4"))
    for i, b in enumerate(profile.get("also_relevant", []) or [], start=1):
        check_text(f"also.b{i}", b.get("text", ""), b.get("source"))

    problems.extend(schema_checks(profile))
    rules = rule_checks(profile, tb)
    duplicates = find_duplicates(profile) + tiles_repeating_table(profile, tb.fin)
    style = style_checks(profile)
    n = len(items)
    return {
        "n_items": n,
        "n_verified": sum(i["verified"] for i in items),
        "verified_share": round(sum(i["verified"] for i in items) / n, 3) if n else 0.0,
        "items": items, "problems": problems, "rule_violations": rules, "duplicates": duplicates, "style": style,
    }


def tiles_repeating_table(profile, fin):
    """KPI tiles must add information: a tile that repeats a number already in the Q2 table or the header is a waste."""
    shown = []
    for h in fin.get("history", [])[-4:]:
        for k in ("revenue_musd", "ebitda_musd", "net_income_musd", "fcf_musd", "revenue_growth_pct",
                  "gross_margin_pct", "ebitda_margin_pct"):
            if h.get(k) is not None:
                shown.append(float(h[k]))
    for e in fin.get("consensus_revenue", [])[:1]:
        for k in ("revenue_avg_musd", "growth_pct"):
            if e.get(k) is not None:
                shown.append(float(e[k]))
    mk = fin.get("market", {})
    for k in ("market_cap_musd", "enterprise_value_musd", "ev_to_ebitda_x"):
        if mk.get(k) is not None:
            shown.append(float(mk[k]))
    out = []
    for i, t in enumerate(profile.get("q2", {}).get("kpi_tiles", []), 1):
        nums = _numbers(str(t.get("value", "")))
        if nums and any(_match(v, u, shown) for v, u, _ in nums[:1]):
            out.append({"fact": str(t.get("value")), "places": [f"q2.tile{i}", "Q2 table / header (drawn from data)"]})
    return out


def schema_checks(profile):
    out = []
    q1 = profile.get("q1") or {}
    n_b = sum(len(c.get("items", [])) for c in q1.get("components", []) if c.get("type") == "bullets")
    if n_b < 5:
        out.append(f"q1: only {n_b} bullets; the business overview needs 6-7 factual bullets")
    if len((profile.get("q2") or {}).get("kpi_tiles", [])) != 4:
        out.append("q2: exactly 4 KPI tiles are required")
    for slot in ("q3", "q4"):
        m = profile.get(slot) or {}
        if not m.get("title"):
            out.append(f"{slot}: missing module title")
        if not m.get("module_id"):
            out.append(f"{slot}: missing module_id")
        if not m.get("components"):
            out.append(f"{slot}: no components")
        elif not any(c.get("type") not in ("bullets", "watchouts") for c in m["components"]) and \
                m.get("module_id") in ("revenue_by_segment", "revenue_by_geography", "revenue_by_product_or_channel",
                                       "ownership_management", "recent_mna", "customer_concentration"):
            out.append(f"{slot}: module {m.get('module_id')} needs a visual component (bar100, donut, timeline, "
                       f"callout or table), not only bullets")
    return out


def style_checks(profile, max_words=20):
    """House style: short bullets, no em/en dashes."""
    out = []

    def chk(where, text):
        if not text:
            return
        n = len(str(text).split())
        if n > max_words:
            out.append(f"{where}: {n} words (max {max_words}); tighten it")
        if re.search(r"\bthousands?\b|\d{1,3}(,\d{3}){2,}", text):
            out.append(f"{where}: express amounts in $m or $bn (e.g. $2.99bn), not thousands or 7+ digit figures")
        if "\u2014" in text or "\u2013" in text:
            out.append(f"{where}: remove em/en dashes")
    for slot in ("q1", "q3", "q4"):
        mod = profile.get(slot) or {}
        for k, c in enumerate(mod.get("components", []), 1):
            if c.get("type") in ("bullets", "watchouts"):
                for i, b in enumerate(c.get("items", []), 1):
                    chk(f"{slot}.c{k}.b{i}", f"{b.get('lead', '')} {b.get('text', '')}")
    return out


_FACT_RE = re.compile(r"\$?\d[\d,]*(?:\.\d+)?\s?(?:%|bn|m\b|x\b)", re.I)


def find_duplicates(profile):
    """Facts (percentages, $ amounts, multiples) repeated in different places of the page."""
    seen = {}

    def add(where, text):
        for tok in set(t.replace(" ", "").lower() for t in _FACT_RE.findall(text or "")):
            seen.setdefault(tok, set()).add(where)

    def walk_module(slot, mod):
        if not mod:
            return
        add(f"{slot}.description", mod.get("description"))
        for k, c in enumerate(mod.get("components", []), 1):
            w = f"{slot}.c{k}"
            if c.get("type") in ("bullets", "watchouts"):
                for i, b in enumerate(c.get("items", []), 1):
                    add(f"{w}.b{i}", b.get("text"))
            elif c.get("type") == "callout":
                add(w, f"{c.get('value')} {c.get('label')}")
            elif c.get("type") == "timeline":
                for i, e in enumerate(c.get("events", []), 1):
                    add(f"{w}.e{i}", f"{e.get('title')} {e.get('detail')}")
            elif c.get("type") == "logos":
                for i, it in enumerate(c.get("items", []), 1):
                    add(f"{w}.l{i}", it.get("note"))
    walk_module("q1", profile.get("q1"))
    for i, t in enumerate(profile.get("q2", {}).get("kpi_tiles", []), 1):
        add(f"q2.tile{i}", f"{t.get('value')} {t.get('sub', '')}")
    walk_module("q3", profile.get("q3"))
    walk_module("q4", profile.get("q4"))
    for i, b in enumerate(profile.get("also_relevant", []) or [], 1):
        add(f"also.b{i}", b.get("text"))
    out = [{"fact": k, "places": sorted(v)} for k, v in seen.items() if len(v) > 1]
    for slot in ("q3", "q4"):
        mod = profile.get(slot) or {}
        raws = []
        for c in mod.get("components", []):
            if c.get("type") in ("bar100", "donut"):
                raws += [float(it["raw_value"]) for it in c.get("items", []) if isinstance(it.get("raw_value"), (int, float))]
        if not raws:
            continue
        for k, c in enumerate(mod.get("components", []), 1):
            if c.get("type") != "bullets":
                continue
            for i, b in enumerate(c.get("items", []), 1):
                hits = [raw for val, u, raw in _numbers(b.get("text", "")) if _match(val, u, raws)]
                if hits:
                    out.append({"fact": hits[0], "places": [f"{slot}.c{k}.b{i}", f"{slot} chart (same value)"]})
    return out


# ---------------- safety-net rules ----------------

_CUST_RE = re.compile(
    r"(?:customer|client|distributor)[^.]{0,250}?accounted\s+for[^.]{0,80}?"
    r"(\d{1,2}(?:\.\d)?)\s?%(?:\s*,?\s*(?:and\s+)?\d{1,2}(?:\.\d)?\s?%)*\s*of\s+"
    r"(?:our\s+|the\s+company'?s\s+|its\s+|total\s+|net\s+|consolidated\s+)*(?:net\s+)?(?:revenue|sales)",
    re.I)


def detect_major_customer(docs):
    """Independent scan of Item 1 and notes for 'X% of revenue' attributed to a customer."""
    best = None
    for doc_id, d in docs.items():
        if not ("-NOTE-" in doc_id or doc_id in ("10K-ITEM1", "20F-ITEM4", "20F-ITEM5")):
            continue
        for m in _CUST_RE.finditer(normalise(d["text"])):
            pct = float(m.group(1))
            if pct >= config.MAJOR_CUSTOMER_PCT and (best is None or pct > best[0]):
                best = (pct, doc_id, m.group(0)[:200])
    return best


def _page_text(profile):
    """All visible text of the page (for rule checks)."""
    parts = []

    def walk(o):
        if isinstance(o, dict):
            for k, v in o.items():
                if k in ("source", "rationale", "description_source", "why"):
                    continue
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)
        elif isinstance(o, str):
            parts.append(o)
    for key in ("q1", "q2", "q3", "q4", "also_relevant"):
        walk(profile.get(key))
    return normalise(" ".join(parts))


_VOTE_RE = re.compile(r"(\d{1,2}(?:\.\d+)?)\s?% of (?:the |our )?(?:total |combined |aggregate |outstanding )*voting power", re.I)


def detect_voting_control(docs):
    best = None
    for doc_id in ("PROXY", "10K-ITEM1", "10K-ITEM1A", "20F-ITEM7", "20F-ITEM4", "20F-ITEM5"):
        d = docs.get(doc_id)
        if not d:
            continue
        for m in _VOTE_RE.finditer(normalise(d["text"])):
            pct = float(m.group(1))
            if pct >= 30 and (best is None or pct > best[0]):
                best = (pct, doc_id)
    return best


def _cited_docs(profile):
    ids = set()

    def walk(o):
        if isinstance(o, dict):
            if isinstance(o.get("doc_id"), str):
                ids.add(o["doc_id"])
            for v in o.values():
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)
    walk(profile)
    return ids


POINT_IN_TIME = {"gearing": r"gearing[^.%]{0,60}?(\d{1,2}(?:\.\d)?)\s?%",
                 "net debt": r"net debt[^.]{0,40}?\$\s?(\d[\d,.]*)\s?(bn|billion|m|million)"}


def freshness_checks(profile, docs):
    """Point-in-time metrics must come from the latest document. If the latest results release (ER) states a
    metric (e.g. gearing) and the page shows a different value for it, ask for the newer figure and its date."""
    v, er = [], docs.get("ER")
    if not er:
        return v
    page = _page_text(profile)
    for metric, pat in POINT_IN_TIME.items():
        m_er = re.search(pat + r"\s+(?:at|as of)\b", er["text"], re.I) or re.search(pat, er["text"], re.I)
        if not m_er or metric not in page:
            continue
        m_pg = re.search(pat, page, re.I)
        if m_pg and m_pg.group(1).replace(",", "") != m_er.group(1).replace(",", ""):
            v.append({"rule": "freshness", "severity": "mandatory",
                      "detail": f"the page shows {metric} {m_pg.group(1)} but the latest release (ER, {er.get('date')}) "
                                f"states {metric} {m_er.group(1)}: use the most recent figure and give its date"})
    return v


def recent_news_check(profile, docs, days=200):
    """Material transactions announced in the last months must be on the page (status: signed or completed)."""
    import datetime as dt
    news = {k: d for k, d in docs.items() if k.startswith("NEWS-")
            and d.get("date", "") >= str(dt.date.today() - dt.timedelta(days=days))}
    if not news:
        return []
    cited = _cited_docs(profile)
    missing = [d["title"].replace("News: ", "")[:110] for k, d in news.items() if k not in cited]
    if len(missing) == len(news):
        return [{"rule": "recent_developments", "severity": "mandatory",
                 "detail": "recent material transactions are not on the page (cite the NEWS documents): "
                           + " | ".join(missing[:6])}]
    latest = [d["title"].replace("News: ", "")[:110] for k, d in news.items() if k not in cited
              and d.get("date", "") >= str(dt.date.today() - dt.timedelta(days=60))]
    if latest:
        return [{"rule": "latest_deals", "severity": "warning",
                 "detail": "the most recent releases (last 60 days) are not on the page; a buyer asks about "
                           "pending deals first: " + " | ".join(latest[:4])}]
    return []


def rule_checks(profile, tb):
    v = []
    page = _page_text(profile)
    modules = {(profile.get(s) or {}).get("module_id") for s in ("q3", "q4")}
    fp = profile.get("fingerprint", {})

    found = detect_major_customer(tb.docs)
    declared = [c for c in fp.get("major_customers", []) or []
                if (c.get("pct_revenue") or 0) >= config.MAJOR_CUSTOMER_PCT]
    if (found or declared) and "customer_concentration" not in modules and "customer" not in page:
        v.append({"rule": "customer_concentration", "severity": "mandatory",
                  "detail": f"a customer >= {config.MAJOR_CUSTOMER_PCT:.0f}% of revenue is disclosed "
                            f"({found[1] if found else 'fingerprint'}) but the page does not show it"})

    vc = detect_voting_control(tb.docs)
    if vc and "ownership_management" not in modules:
        v.append({"rule": "controlling_holder", "severity": "mandatory",
                  "detail": f"a holder group controls about {vc[0]:.0f}% of voting power ({vc[1]}): use the "
                            f"ownership_management module (who controls, share classes, management ages)"})

    if (fp.get("reportable_segments") or 0) >= 2 and "revenue_by_segment" not in modules and "segment" not in page:
        v.append({"rule": "segments", "severity": "warning", "detail": "2+ reportable segments not shown"})

    fr = fp.get("foreign_revenue_pct")
    if fr is not None and fr >= config.FOREIGN_REVENUE_PCT and "revenue_by_geography" not in modules \
            and not any(w in page for w in ("international", "foreign", "outside the u", "region", "countr", "geograph")):
        v.append({"rule": "geography", "severity": "warning", "detail": f"foreign revenue {fr}% not shown"})

    lev = tb.fin["computed"].get("net_debt_to_ebitda_x")
    if lev is not None and lev >= config.LEVERAGE_FLAG_X and "leverage_debt" not in modules \
            and "debt" not in page and "leverage" not in page:
        v.append({"rule": "leverage", "severity": "warning", "detail": f"net debt/EBITDA {lev}x not discussed"})

    ceo = next((o for o in tb.mgmt.get("officers", []) if "ceo" in (o.get("title") or "").lower()
                or "chief executive" in (o.get("title") or "").lower()), None)
    if ceo and (ceo.get("age") or 0) >= config.SUCCESSION_AGE and "succession" not in page:
        v.append({"rule": "succession", "severity": "warning",
                  "detail": f"CEO aged {ceo['age']}: succession not mentioned"})

    n_op_rows = sum(1 for r in profile.get("q2", {}).get("table_rows", []) or [] if not r.get("data"))
    sector_mode = getattr(tb, "kpi_mode", "adaptive") == "sector"
    if fp.get("management_kpis") and n_op_rows < 2 and not sector_mode:
        v.append({"rule": "operating_rows", "severity": "mandatory",
                  "detail": f"management reports operating KPIs ({', '.join(fp['management_kpis'][:4])}) but the Q2 table has "
                            f"{n_op_rows} company-reported rows; add at least 2 with values per fiscal year and a source"})
    if fp.get("management_kpis") and not sector_mode and not any(t.get("basis") == "filing"
                                             for t in profile.get("q2", {}).get("kpi_tiles", [])):
        v.append({"rule": "management_kpi", "severity": "mandatory",
                  "detail": "management reports operating KPIs but no KPI tile is company-reported"})
    v += freshness_checks(profile, tb.docs)
    v += recent_news_check(profile, tb.docs)
    return v
