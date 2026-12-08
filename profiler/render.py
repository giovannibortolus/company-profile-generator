"""Render a profile as a 16:9 one-page company profile (HTML + inline SVG), in the visual language of
investment-bank pitch books: dense, aligned, one currency, sources at the bottom.

The language model never writes HTML. It chooses components from a fixed library
(bullets, bar100, donut, callout, timeline, logos, table, stock_chart) and this module draws them,
so every page is consistent and on-brand by construction.
"""
import base64
import html
import math
import re
from datetime import datetime

import requests

from . import config

NAVY, BLUE, GREEN, GREY, LIGHT, INK = "#0B2D5B", "#1A5EA8", "#3DB58E", "#B5B2A9", "#E6EEF7", "#1F2933"
PALETTE = [BLUE, GREEN, GREY, "#7FA7D6", "#9ED9C2", "#D8D5CE", "#4A5A6A", "#C9D7EA"]
W, H = 1600, 900


def clean_text(s):
    """House style: no em/en dashes (a tell-tale of machine-written text)."""
    s = str(s if s is not None else "")
    s = re.sub(r"\s*[\u2014]\s*", ", ", s)                     # em dash -> comma
    s = re.sub(r"(?<=\d)\s*[\u2013]\s*(?=[\d$])", "-", s)       # 2023–2025 -> 2023-2025
    s = re.sub(r"\s+[\u2013]\s+", ", ", s)                       # spaced en dash -> comma
    return s.replace("\u2013", "-")


def apply_theme(th):
    """Point the drawing constants at the company theme (see theme.py)."""
    global NAVY, BLUE, GREEN, LIGHT, PALETTE
    from .theme import mix
    NAVY, BLUE, GREEN, LIGHT = th["header"], th["accent"], th["accent2"], th["tint"]
    PALETTE = [BLUE, GREEN, "#B9B3A8", mix(BLUE, "#FFFFFF", 0.45), mix(GREEN, "#FFFFFF", 0.45), "#DDD8CF", "#4A5563",
               mix(BLUE, "#FFFFFF", 0.7)]


def esc(s):
    return html.escape(clean_text(s))


def m(v, dec=None):
    """USD millions -> compact string."""
    if v is None:
        return "n.a."
    if abs(v) >= 1000:
        return f"{v / 1000:,.{1 if dec is None else dec}f}bn"
    return f"{v:,.0f}m"


def num(v, dec=0, suffix=""):
    if v is None:
        return "n.a."
    s = f"{abs(v):,.{dec}f}{suffix}"
    return f"({s})" if v < 0 else s


# ---------------------------------------------------------------- logos

_UA = {"User-Agent": "ai-finance-capstone/0.1 (educational research)"}


def _wikidata_logo_url(ticker=None, name=None):
    import json as _json
    if ticker:
        q = ('SELECT ?logo WHERE { ?c p:P414 ?st . ?st pq:P249 "%s" . ?c wdt:P154 ?logo } LIMIT 1'
             % ticker.upper().replace('"', ''))
        r = requests.get("https://query.wikidata.org/sparql", params={"query": q, "format": "json"}, headers=_UA, timeout=30)
        b = r.json()["results"]["bindings"] if r.ok else []
        if b:
            return b[0]["logo"]["value"]
    if name:
        r = requests.get("https://www.wikidata.org/w/api.php", headers=_UA, timeout=30, params={
            "action": "wbsearchentities", "search": name, "language": "en", "format": "json", "limit": 3, "type": "item"})
        for hit in (r.json().get("search", []) if r.ok else []):
            ent = requests.get(f"https://www.wikidata.org/wiki/Special:EntityData/{hit['id']}.json", headers=_UA, timeout=30).json()
            claims = ent["entities"][hit["id"]]["claims"].get("P154")
            if claims:
                fn = claims[0]["mainsnak"]["datavalue"]["value"]
                return "http://commons.wikimedia.org/wiki/Special:FilePath/" + requests.utils.quote(fn)
    return None


def logo(ticker=None, name=None, domain=None):
    """Logo as a data URI: Wikidata/Wikimedia Commons official logo first, favicon as fallback. Cached."""
    key = re.sub(r"[^A-Za-z0-9_.-]", "_", (ticker or name or domain or "x"))[:60]
    path = config.CACHE / "logos" / f"wd_{key}.png"
    if not path.exists() and config.LLM_MODE != "replay":
        data = b""
        try:
            url = _wikidata_logo_url(ticker, name)
            if url:
                r = requests.get(url + "?width=320", headers=_UA, timeout=30)
                if r.ok and r.headers.get("content-type", "").startswith("image"):
                    data = r.content
        except Exception:
            data = b""
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    if path.exists() and path.stat().st_size > 300:
        return "data:image/png;base64," + base64.b64encode(path.read_bytes()).decode()
    return logo_data_uri(domain)


def logo_data_uri(domain, min_px=48):
    """Company logo via the public favicon service; cached; None if too small or unavailable."""
    if not domain:
        return None
    domain = domain.replace("https://", "").replace("http://", "").replace("www.", "").strip("/")
    path = config.CACHE / "logos" / f"{domain}.png"
    if not path.exists():
        if config.LLM_MODE == "replay":
            return None
        try:
            r = requests.get(f"https://www.google.com/s2/favicons?domain={domain}&sz=128", timeout=15)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(r.content if r.ok else b"")
        except Exception:
            return None
    data = path.read_bytes()
    if len(data) < 200:
        return None
    try:
        from PIL import Image
        import io
        if min(Image.open(io.BytesIO(data)).size) < min_px:
            return None
    except Exception:
        pass
    return "data:image/png;base64," + base64.b64encode(data).decode()


# ---------------------------------------------------------------- components

def _body(b):
    """Text without a repeated lead-in (models sometimes write 'Upstream: Upstream: ...')."""
    text, lead = str(b.get("text") or ""), str(b.get("lead") or "").strip().rstrip(":")
    if lead and text.lower().startswith(lead.lower()):
        text = text[len(lead):].lstrip(" :,-").strip()
        text = text[:1].upper() + text[1:]
    return text


def c_bullets(c):
    lis = []
    for b in c.get("items", []):
        src = b.get("source") or {}
        lead = f"<b>{esc(str(b['lead']).strip().rstrip(':'))}:</b> " if b.get("lead") else ""
        lis.append(f"<li title='{esc(src.get('doc_id', ''))}: {esc(src.get('quote', ''))[:300]}'>{lead}{esc(_body(b))}</li>")
    return f"<ul class='bul'>{''.join(lis)}</ul>" if lis else ""


def c_watchouts(c):
    lis = []
    for b in c.get("items", []):
        src = b.get("source") or {}
        lead = f"<b>{esc(str(b['lead']).strip().rstrip(':'))}:</b> " if b.get("lead") else ""
        lis.append(f"<li title='{esc(src.get('doc_id', ''))}: {esc(src.get('quote', ''))[:300]}'>{lead}{esc(_body(b))}</li>")
    title = f"<div class='ct wt'>{esc(c.get('title') or 'What could go wrong')}</div>"
    return f"<div class='comp watch'>{title}<ul class='bul'>{''.join(lis)}</ul></div>" if lis else ""


def c_bar100(c):
    items = c.get("items", [])
    total = sum(max(0, float(it.get("value") or 0)) for it in items) or 1
    segs, leg = [], []
    for i, it in enumerate(items):
        pct = 100 * max(0, float(it.get("value") or 0)) / total
        col = PALETTE[i % len(PALETTE)]
        tc = "#fff" if col in (BLUE, GREEN, "#4A5563") else INK
        lab = f"{esc(it.get('label'))} {pct:.0f}%" if pct >= 22 else (f"{pct:.0f}%" if pct >= 6 else "")
        segs.append(f"<div class='seg' style='width:{pct:.2f}%;background:{col};color:{tc}'>{lab}</div>")
        leg.append(f"<span><i style='background:{col}'></i>{esc(it.get('label'))} {pct:.0f}%</span>")
    title = f"<div class='ct'>{esc(c.get('title', ''))}</div>" if c.get("title") else ""
    return f"<div class='comp'>{title}<div class='bar100'>{''.join(segs)}</div><div class='leg'>{''.join(leg)}</div></div>"


def c_donut(c, size=118):
    items = c.get("items", [])
    total = sum(max(0, float(it.get("value") or 0)) for it in items) or 1
    r, cx, sw = 44, size / 2, 22
    circ = 2 * math.pi * r
    acc, arcs, leg = 0.0, [], []
    for i, it in enumerate(items):
        f = max(0, float(it.get("value") or 0)) / total
        col = PALETTE[i % len(PALETTE)]
        arcs.append(f"<circle r='{r}' cx='{cx}' cy='{cx}' fill='none' stroke='{col}' stroke-width='{sw}' "
                    f"stroke-dasharray='{f * circ:.2f} {circ:.2f}' stroke-dashoffset='{-acc * circ:.2f}' transform='rotate(-90 {cx} {cx})'/>")
        leg.append(f"<div><i style='background:{col}'></i><span>{esc(it.get('label'))}</span><b>{100 * f:.1f}%</b></div>")
        acc += f
    title = f"<div class='ct'>{esc(c.get('title', ''))}</div>" if c.get("title") else ""
    return (f"<div class='comp'>{title}<div class='donut'><svg viewBox='0 0 {size} {size}' width='{size}' height='{size}'>"
            f"{''.join(arcs)}</svg><div class='dleg'>{''.join(leg)}</div></div></div>")


def c_callout(c):
    return (f"<div class='comp callout'><div class='big'>{esc(c.get('value'))}</div>"
            f"<div class='cl'>{esc(c.get('label'))}</div></div>")


def c_timeline(c):
    ev = c.get("events", [])[:5]
    if not ev:
        return ""
    cells = "".join(f"<div class='ev'><div class='dot'></div><div class='ed'>{esc(e.get('date'))}</div>"
                    f"<div class='et'>{esc(e.get('title'))}</div><div class='ex'>{esc(e.get('detail', ''))}</div></div>"
                    for e in ev)
    title = f"<div class='ct'>{esc(c.get('title', ''))}</div>" if c.get("title") else ""
    return f"<div class='comp'>{title}<div class='tl'><div class='line'></div>{cells}</div></div>"


def c_logos(c):
    chips = []
    for it in c.get("items", [])[:8]:
        uri = logo(name=it.get("name"), domain=it.get("domain")) if it.get("logo", True) else None
        img = f"<img src='{uri}' alt=''>" if uri else f"<span class='mono'>{esc((it.get('name') or '?')[:1])}</span>"
        note = f"<em>{esc(it.get('note'))}</em>" if it.get("note") else ""
        chips.append(f"<div class='chip'>{img}<div><b>{esc(it.get('name'))}</b>{note}</div></div>")
    title = f"<div class='ct'>{esc(c.get('title', ''))}</div>" if c.get("title") else ""
    return f"<div class='comp'>{title}<div class='logos'>{''.join(chips)}</div></div>"


def c_table(c):
    cols = c.get("columns", [])
    rows = c.get("rows", [])[:9]
    head = "".join(f"<th>{esc(x)}</th>" for x in cols)
    body = "".join("<tr>" + "".join(f"<td>{esc(x)}</td>" for x in r) + "</tr>" for r in rows)
    title = f"<div class='ct'>{esc(c.get('title', ''))}</div>" if c.get("title") else ""
    return f"<div class='comp'>{title}<table class='tbl'><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>"


def c_stock_chart(c, prices, w=700, h=190):
    if not prices or not prices.get("stock"):
        return ""
    s = prices["stock"]
    b = {p["date"]: p["close"] for p in prices.get("bench", [])}
    base_s, dates = s[0]["close"], [p["date"] for p in s]
    bench_vals = [b.get(d) for d in dates]
    first_b = next((v for v in bench_vals if v), None)
    rebased = [(v / first_b * base_s) if (v and first_b) else None for v in bench_vals]
    vals = [p["close"] for p in s] + [v for v in rebased if v]
    lo, hi = min(vals) * 0.95, max(vals) * 1.05
    left, right, top, bottom = 44, 10, 10, 22
    X = lambda i: left + (w - left - right) * i / max(1, len(s) - 1)
    Y = lambda v: top + (h - top - bottom) * (1 - (v - lo) / (hi - lo))
    path_s = " ".join(f"{'M' if i == 0 else 'L'}{X(i):.1f},{Y(p['close']):.1f}" for i, p in enumerate(s))
    path_b = " ".join(f"{'M' if i == 0 else 'L'}{X(i):.1f},{Y(v):.1f}" for i, v in enumerate(rebased) if v)
    svg = [f"<svg viewBox='0 0 {w} {h}' width='100%'>"]
    for k in range(5):
        v = lo + (hi - lo) * k / 4
        svg.append(f"<line x1='{left}' x2='{w - right}' y1='{Y(v):.1f}' y2='{Y(v):.1f}' stroke='#EEE'/>"
                   f"<text x='{left - 5}' y='{Y(v) + 3:.1f}' class='ax' text-anchor='end'>${v:,.0f}</text>")
    for i in range(0, len(s), max(1, len(s) // 6)):
        d = datetime.strptime(s[i]["date"], "%Y-%m-%d").strftime("%b-%y")
        svg.append(f"<text x='{X(i):.1f}' y='{h - 6}' class='ax' text-anchor='middle'>{d}</text>")
    svg.append(f"<path d='{path_b}' fill='none' stroke='{GREY}' stroke-width='1.5'/>")
    svg.append(f"<path d='{path_s}' fill='none' stroke='{BLUE}' stroke-width='2'/>")
    for a in c.get("annotations", [])[:4]:
        try:
            idx = min(range(len(dates)), key=lambda i: abs((datetime.strptime(dates[i], "%Y-%m-%d") -
                                                             datetime.strptime(a["date"][:10], "%Y-%m-%d")).days))
        except Exception:
            continue
        x, y = X(idx), Y(s[idx]["close"])
        ty = max(top + 10, y - 26)
        svg.append(f"<circle cx='{x:.1f}' cy='{y:.1f}' r='4' fill='{NAVY}'/><line x1='{x:.1f}' x2='{x:.1f}' y1='{y - 4:.1f}' y2='{ty + 3:.1f}' stroke='{NAVY}' stroke-dasharray='2,2'/>"
                   f"<text x='{x:.1f}' y='{ty:.1f}' class='ann' text-anchor='middle'>{esc(a.get('label'))}</text>")
    last = s[-1]
    svg.append(f"<rect x='{w - right - 52}' y='{Y(last['close']) - 9:.1f}' width='50' height='16' fill='{BLUE}' rx='2'/>"
               f"<text x='{w - right - 27}' y='{Y(last['close']) + 3:.1f}' class='tag' text-anchor='middle'>${last['close']:,.2f}</text>")
    svg.append("</svg>")
    chg = (s[-1]["close"] / s[0]["close"] - 1) * 100
    bchg = (rebased[-1] / rebased[0] - 1) * 100 if rebased[0] and rebased[-1] else None
    leg = (f"<div class='leg'><span><i style='background:{BLUE}'></i>{esc(c.get('ticker', 'Stock'))} {chg:+.0f}%</span>"
           + (f"<span><i style='background:{GREY}'></i>S&amp;P 500 (rebased) {bchg:+.0f}%</span>" if bchg is not None else "")
           + f"<span class='muted'>Weekly close, {esc(s[0]['date'])} to {esc(s[-1]['date'])}</span></div>")
    title = f"<div class='ct'>{esc(c.get('title', 'Share price performance'))}</div>"
    return f"<div class='comp'>{title}{leg}{''.join(svg)}</div>"


def components_html(mod, prices, ticker):
    comps = mod.get("components", [])
    out, skip = [], set()
    for i, c in enumerate(comps):
        # a callout followed by logos (or a donut followed by a table) sit side by side to save height
        nxt = comps[i + 1] if i + 1 < len(comps) else None
        if nxt and ((c.get("type") == "callout" and nxt.get("type") in ("logos", "donut"))
                    or (c.get("type") == "donut" and nxt.get("type") in ("table", "callout"))):
            a = components_html({"components": [c]}, prices, ticker)
            b = components_html({"components": [nxt]}, prices, ticker)
            out.append(f"<div class='row2'><div>{a}</div><div>{b}</div></div>")
            skip.add(i + 1)
            continue
        if i in skip:
            continue
        t = c.get("type")
        if t == "bullets":
            out.append(c_bullets(c))
        elif t == "bar100":
            out.append(c_bar100(c))
        elif t == "donut":
            out.append(c_donut(c))
        elif t == "callout":
            out.append(c_callout(c))
        elif t == "timeline":
            out.append(c_timeline(c))
        elif t == "logos":
            out.append(c_logos(c))
        elif t == "table":
            out.append(c_table(c))
        elif t == "stock_chart":
            out.append(c_stock_chart({**c, "ticker": ticker}, prices))
        elif t == "watchouts":
            out.append(c_watchouts(c))
    # side-by-side pairs: callout/donut next to the following component
    return "".join(out)


# ---------------------------------------------------------------- key financials (deterministic)

DATA_ROWS = {   # key -> (label, history field, format, style)
    "revenue": ("Revenue", "revenue_musd", "m", "b"), "revenue_growth": ("% growth", "revenue_growth_pct", "%", "i"),
    "gross_margin": ("Gross margin", "gross_margin_pct", "%", "i"), "ebitda": ("EBITDA", "ebitda_musd", "m", "b"),
    "ebitda_margin": ("% margin", "ebitda_margin_pct", "%", "i"), "operating_income": ("Operating income", "operating_income_musd", "m", ""),
    "net_income": ("Net income", "net_income_musd", "m", ""), "cfo": ("Cash flow from operations", "cfo_musd", "m", "b"),
    "capex": ("Capex", "capex_musd", "m", ""), "capex_pct_revenue": ("% of revenue", "capex_pct_revenue", "%", "i"),
    "fcf": ("Free cash flow", "fcf_musd", "m", "b"), "fcf_margin": ("% FCF margin", "fcf_margin_pct", "%", "i"),
    "dividends": ("Dividends paid", "dividends_musd", "m", ""), "buybacks": ("Share buybacks", "buybacks_musd", "m", ""),
    "shareholder_returns": ("Shareholder returns", "shareholder_returns_musd", "m", "b"),
    "net_debt": ("Net debt", "net_debt_musd", "m", ""), "net_debt_to_ebitda": ("Net debt / EBITDA", "net_debt_to_ebitda_x", "x", "i"),
    "r_and_d": ("R&D", "r_and_d_musd", "m", ""), "r_and_d_pct_revenue": ("% of revenue", "r_and_d_pct_revenue", "%", "i"),
}
DEFAULT_ROWS = ["revenue", "revenue_growth", "gross_margin", "ebitda", "ebitda_margin", "net_income", "fcf"]
CHART_LABEL = {"ebitda": "ebitda_margin_pct", "fcf": "fcf_margin_pct", "capex": "capex_pct_revenue",
               "r_and_d": "r_and_d_pct_revenue"}


def _fmt(v, f):
    if v is None:
        return "n.a."
    return num(v, 1, "%") if f == "%" else (f"{v:.1f}x" if f == "x" else num(v, 0))


def fin_chart(fin, q2=None, w=520, h=175):
    q2 = q2 or {}
    series = [k for k in (q2.get("chart") or {}).get("series", []) if k in DATA_ROWS][:2] or ["revenue", "ebitda"]
    f1, f2 = DATA_ROWS[series[0]][1], (DATA_ROWS[series[1]][1] if len(series) > 1 else None)
    lab_field = CHART_LABEL.get(series[1]) if len(series) > 1 else None
    hist = [r for r in fin.get("history", []) if r.get(f1) is not None][-3:]
    bars = [{"l": r["fiscal_year"], "v1": r.get(f1), "v2": r.get(f2) if f2 else None,
             "mg": r.get(lab_field) if lab_field else None, "est": False} for r in hist]
    if hist and series[0] == "revenue":
        fy = int(hist[-1]["fiscal_year"][2:])
        for e in fin.get("consensus_revenue", []):
            if e.get("revenue_avg_musd"):
                bars.append({"l": f"FY{fy + (1 if e['period'] == '0y' else 2)}E", "v1": e["revenue_avg_musd"],
                             "v2": None, "mg": None, "est": True})
    if not bars:
        return ""
    top = max(max(b["v1"] or 0, b["v2"] or 0) for b in bars) * 1.18 or 1
    left, bottom = 8, 20
    ch = h - bottom - 6
    gw = (w - left) / len(bars)
    bw = min(30, gw / 2.8)
    svg = [f"<svg viewBox='0 0 {w} {h}' width='100%'>"]
    for i, b in enumerate(bars):
        x0 = left + i * gw + (gw - 2 * bw - 3) / 2
        if b["v1"] and b["v1"] > 0:
            rh = ch * b["v1"] / top
            st = f"fill='{BLUE}'" if not b["est"] else f"fill='{LIGHT}' stroke='{BLUE}' stroke-dasharray='3,2'"
            svg.append(f"<rect x='{x0:.1f}' y='{h - bottom - rh:.1f}' width='{bw:.1f}' height='{rh:.1f}' {st}/>"
                       f"<text x='{x0 + bw / 2:.1f}' y='{h - bottom - rh - 4:.1f}' class='val' text-anchor='middle'>{m(b['v1'])}</text>")
        if b["v2"] and b["v2"] > 0:
            eh = ch * b["v2"] / top
            ex = x0 + bw + 3
            svg.append(f"<rect x='{ex:.1f}' y='{h - bottom - eh:.1f}' width='{bw:.1f}' height='{eh:.1f}' fill='{GREEN}'/>")
            lab = f"{b['mg']:.0f}%" if b["mg"] is not None else m(b["v2"])
            svg.append(f"<text x='{ex + bw / 2:.1f}' y='{h - bottom - eh - 4:.1f}' class='mg' text-anchor='middle'>{lab}</text>")
        svg.append(f"<text x='{left + i * gw + gw / 2:.1f}' y='{h - 5}' class='ax' text-anchor='middle'>{esc(b['l'])}</text>")
    svg.append(f"<line x1='{left}' x2='{w}' y1='{h - bottom}' y2='{h - bottom}' stroke='#333'/></svg>")
    n1 = DATA_ROWS[series[0]][0]
    n2 = (DATA_ROWS[series[1]][0] + (" (% of revenue)" if lab_field and series[1] != "ebitda" else " (margin)" if lab_field else "")) if len(series) > 1 else ""
    leg = f"<div class='leg'><span><i style='background:{BLUE}'></i>{esc(n1)}</span>"
    if n2:
        leg += f"<span><i style='background:{GREEN}'></i>{esc(n2)}</span>"
    if series[0] == "revenue" and fin.get("consensus_revenue"):
        leg += f"<span><i style='background:{LIGHT};outline:1px dashed {BLUE}'></i>Consensus</span>"
    return leg + "</div>" + "".join(svg)


def fin_table(fin, q2=None):
    q2 = q2 or {}
    rows = q2.get("table_rows") or [{"data": k} for k in DEFAULT_ROWS]
    hist = fin.get("history", [])[-4:]
    cols = [h["fiscal_year"] for h in hist]
    has_rev = any(r.get("data") == "revenue" for r in rows)
    e0 = next((e for e in fin.get("consensus_revenue", []) if e.get("period") == "0y"), None)
    est_col = bool(hist and e0 and e0.get("revenue_avg_musd") and has_rev)
    if est_col:
        cols.append(f"FY{int(hist[-1]['fiscal_year'][2:]) + 1}E")
    body = []
    for r in rows[:9]:
        if r.get("data") in DATA_ROWS:
            label, field, f, cls = DATA_ROWS[r["data"]]
            label = r.get("label") or label
            vals = [_fmt(h.get(field), f) for h in hist]
            if est_col:
                vals.append(num(e0["revenue_avg_musd"], 0) if r["data"] == "revenue" else
                            (num(e0.get("growth_pct"), 1, "%") if r["data"] == "revenue_growth" else "n.a."))
        else:
            label, cls = f"{r.get('label', '')}" + (f" ({r['unit']})" if r.get("unit") else ""), r.get("style", "")
            vals = [esc(str((r.get("values") or {}).get(c, "n.a."))) for c in cols]
            label = label + " *"
        body.append(f"<tr class='{cls}'><td>{esc(label)}</td>" + "".join(f"<td>{v}</td>" for v in vals) + "</tr>")
    head = "<th></th>" + "".join(f"<th class='{'est' if c.endswith('E') else ''}'>{c}</th>" for c in cols)
    note = "<div class='tnote'>* company-reported operating data</div>" if any(not r.get("data") for r in rows) else ""
    dense = " dense" if len(body) >= 8 else ""          # 8+ rows: tighter rows so the KPI tiles stay visible
    return f"<table class='ftbl{dense}'><thead><tr>{head}</tr></thead><tbody>{''.join(body)}</tbody></table>{note}"


def tiles_html(tiles):
    out = []
    for t in tiles[:4]:
        co = "<sup>reported</sup>" if t.get("basis") == "filing" else ""
        sub = f"<div class='ts'>{esc(t.get('sub'))}</div>" if t.get("sub") else ""
        v = str(t.get("value", ""))
        size = "" if len(v) <= 8 else (" style='font-size:16px'" if len(v) <= 11 else " style='font-size:13.5px'")
        out.append(f"<div class='tile' title='{esc(t.get('why', ''))}'><div class='tl' title='{esc(t.get('label'))}'>{esc(t.get('label'))}{co}</div>"
                   f"<div class='tv'{size}>{esc(v)}</div>{sub}</div>")
    return "".join(out)


# ---------------------------------------------------------------- page

MODULE_TITLES = {
    "customer_concentration": "Customer concentration", "revenue_by_segment": "Revenue by segment",
    "revenue_by_geography": "Revenue by geography", "revenue_by_product_or_channel": "Revenue mix",
    "customer_base_metrics": "Customer base", "ownership_management": "Ownership and management",
    "leverage_debt": "Leverage and debt", "recent_mna": "Recent M&A", "backlog_pipeline": "Backlog and pipeline",
    "share_price": "Share price performance", "key_risks": "Key risks",
}


def module_title(mod):
    t = (mod.get("title") or "").strip()
    if t and not t.rstrip(".").isdigit():
        return t
    mid = mod.get("module_id") or ""
    return MODULE_TITLES.get(mid, mid.replace("_", " ").capitalize() or "Additional information")


def quadrant(n, title, subtitle, body, cls=""):
    return (f"<section class='quad {cls}'><header><h2>{n}. {esc(title)}</h2><span>{esc(subtitle)}</span></header>"
            f"<div class='qb'>{body}</div></section>")


def css():
    return f"""
*{{box-sizing:border-box}} html,body{{margin:0;background:#E9ECF1}}
body{{font-family:'Inter','Helvetica Neue',Helvetica,Arial,sans-serif;color:{INK};-webkit-font-smoothing:antialiased}}
.tbl,.ftbl,.tile .tv,.stats span,.callout .big,.val,.mg,.ax{{font-variant-numeric:tabular-nums lining-nums}}
.hd h1{{font-weight:700;letter-spacing:-.3px}} .quad h2{{font-weight:700;letter-spacing:-.1px}}
.slide{{width:{W}px;height:{H}px;margin:0 auto;background:#fff;position:relative;display:flex;flex-direction:column;overflow:hidden}}
.hd{{background:{NAVY};border-bottom:3px solid {BLUE};color:#fff;height:70px;padding:0 28px;display:flex;align-items:center;gap:16px}}
.hd .lg{{min-width:46px;height:50px;padding:4px 10px;border-radius:6px;background:#fff;display:flex;align-items:center;justify-content:center;overflow:hidden}}
.hd .lg img{{max-width:150px;max-height:40px;object-fit:contain}} .hd .lg .mono{{color:{NAVY};font-weight:800;font-size:24px}}
.hd h1{{margin:0;font-size:28px;letter-spacing:-.2px}} .hd .one{{font-size:14px;opacity:.85;margin-top:3px}}
.hd .rt{{margin-left:auto;text-align:right;font-size:13px;opacity:.9;line-height:1.5}}
.stats{{display:flex;border-bottom:1px solid #DDE2E8;background:#F7F9FB}}
.stats > div{{flex:1;padding:5px 12px;border-right:1px solid #E3E7EC}} .stats > div:last-child{{border-right:0}}
.stats b{{display:block;font-size:10.5px;text-transform:uppercase;letter-spacing:.4px;color:#6B7785;font-weight:600}}
.stats span{{font-size:14.5px;font-weight:600;color:{NAVY};white-space:nowrap}} .stats small{{display:block;font-size:9.5px;color:#6B7785;line-height:1.1}}
.lbocell{{flex:1.9!important;padding:4px 12px!important}} .lbo b{{display:block}} .gauge{{position:relative;display:flex;height:6px;border-radius:3px;overflow:visible;margin:3px 0 2px}} .gauge span{{display:block;height:6px}} .gauge span:first-child{{border-radius:3px 0 0 3px}} .gauge span:nth-child(3){{border-radius:0 3px 3px 0}} .gauge i{{position:absolute;top:-2px;width:10px;height:10px;margin-left:-5px;border-radius:50%;background:#fff;border:2.5px solid}} .lv{{font-size:12.5px;font-weight:700;line-height:1.15}} .lr{{font-size:9.5px;color:#4A5563;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}} .lr .p{{color:#2E7D4F}} .lr .m{{color:#9A3B26;margin-left:6px}}
.own{{display:flex;align-items:center;gap:12px;padding:5px 24px;border-bottom:1px solid #DDE2E8;font-size:11px}} .own b{{color:{NAVY};font-size:11.5px;white-space:nowrap}}
.obar{{display:flex;width:240px;min-width:240px;height:12px;border-radius:2px;overflow:hidden}} .oleg{{display:flex;flex-wrap:nowrap;gap:2px 12px;white-space:nowrap;overflow:hidden}} .oleg i{{display:inline-block;width:9px;height:9px;margin-right:4px;vertical-align:-1px}} .own .muted{{margin-left:auto;white-space:nowrap}}
.grid{{flex:1;display:grid;grid-template-columns:1fr 1fr;grid-template-rows:1fr 1fr;gap:12px;padding:12px 24px 6px;min-height:0}}
.quad{{border:1px solid #D6DCE4;border-radius:3px;display:flex;flex-direction:column;min-height:0;overflow:hidden}}
.quad header{{background:{LIGHT};padding:6px 14px;display:flex;justify-content:space-between;align-items:baseline;border-bottom:2px solid {BLUE}}}
.quad h2{{margin:0;color:{NAVY};font-size:16px}} .quad header span{{font-style:italic;color:#5F6B7A;font-size:12px}}
.qb{{padding:8px 14px;flex:1;min-height:0;overflow:hidden;display:flex;flex-direction:column;gap:calc(6px + var(--sp,0) * 2.2px)}}
.desc{{font-size:calc(12.5px + var(--sp,0) * 0.12px);line-height:calc(1.4 + var(--sp,0) * 0.015);color:#33404D}}
ul.bul{{margin:0;padding-left:16px}} ul.bul li{{margin:calc(3px + var(--sp,0) * 1.1px) 0;font-size:calc(12.5px + var(--sp,0) * 0.12px);line-height:calc(1.32 + var(--sp,0) * 0.018);list-style:square}} ul.bul li::marker{{color:{BLUE}}}
ul.bul b{{color:{NAVY}}}
.comp{{min-width:0}} .ct{{font-weight:700;font-size:12.5px;color:{NAVY};margin-bottom:3px}}
.bar100{{display:flex;height:24px;border-radius:2px;overflow:hidden}} .seg{{display:flex;align-items:center;justify-content:center;font-size:11px;white-space:nowrap;overflow:hidden;font-weight:600}}
.leg{{display:flex;flex-wrap:wrap;gap:2px 12px;font-size:11px;margin:3px 0 2px;color:#33404D}} .leg i,.dleg i{{display:inline-block;width:9px;height:9px;margin-right:4px;vertical-align:-1px}}
.donut{{display:flex;align-items:center;gap:14px}} .dleg div{{font-size:12px;margin:3px 0;display:flex;gap:6px;align-items:center}} .dleg b{{margin-left:auto;padding-left:10px}}
.callout{{border-left:4px solid {GREEN};padding:2px 0 2px 12px}} .callout .big{{font-size:34px;font-weight:800;color:{NAVY};line-height:1}} .callout .cl{{font-size:12px;color:#33404D;margin-top:3px}}
.tl{{display:flex;position:relative;padding-top:6px}} .tl .line{{position:absolute;left:4%;right:4%;top:11px;height:2px;background:{BLUE}}}
.ev{{flex:1;text-align:center;padding:0 4px;position:relative}} .ev .dot{{width:11px;height:11px;border-radius:50%;background:#fff;border:3px solid {NAVY};margin:0 auto 4px;position:relative}}
.ev .ed{{font-size:10.5px;color:{BLUE};font-weight:700}} .ev .et{{font-size:11.5px;font-weight:700;color:{NAVY};line-height:1.2}} .ev .ex{{font-size:10.5px;color:#4A5563;line-height:1.25}}
.logos{{display:flex;flex-wrap:wrap;gap:6px}} .chip{{display:flex;align-items:center;gap:7px;border:1px solid #DDE2E8;border-radius:4px;padding:4px 8px}}
.chip img{{max-width:54px;height:20px;object-fit:contain}} .chip .mono{{width:22px;height:22px;border-radius:4px;background:{LIGHT};color:{NAVY};font-weight:800;display:flex;align-items:center;justify-content:center;font-size:12px}}
.chip b{{font-size:12px;display:block}} .chip em{{font-size:10.5px;color:#5F6B7A;font-style:normal}}
.tbl,.ftbl{{border-collapse:collapse;width:100%;font-size:11.5px}} .ftbl.dense td{{padding-top:1px;padding-bottom:1px;font-size:11px}} .tbl th,.ftbl th{{text-align:right;color:#fff;background:{NAVY};padding:3px 6px;font-weight:600}}
.tbl th:first-child,.ftbl th:first-child,.tbl td:first-child,.ftbl td:first-child{{text-align:left}}
.tbl td,.ftbl td{{padding:2.5px 6px;text-align:right;border-bottom:1px solid #EEF1F4}} .ftbl tr.b td{{font-weight:700}} .ftbl td:first-child{{white-space:nowrap}} .ftbl tr.i td{{font-style:italic;color:#5F6B7A}}
.ftbl th.est{{background:{BLUE}}} .tnote{{font-size:9.5px;color:#6B7785;margin-top:2px}} .tbl tr:nth-child(even) td{{background:#FAFBFC}}
.q2{{display:grid;grid-template-columns:1fr 1.05fr;gap:12px;align-items:start}} .tiles{{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:6px;margin-top:auto}}
.tile{{min-width:0;overflow:hidden;background:#F7F9FB;border:1px solid #E3E7EC;border-radius:3px;padding:6px 8px}} .tile .tl{{font-size:11px;color:#5F6B7A;font-weight:600;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}} .tile sup{{color:{GREEN};font-size:9px;margin-left:3px}}
.tile .tv{{font-size:19px;font-weight:800;color:{NAVY};margin-top:1px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}} .tile .ts{{font-size:10.5px;color:#5F6B7A;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}}
.ax{{font-size:10px;fill:#4A5563}} .val{{font-size:10px;fill:{NAVY};font-weight:600}} .mg{{font-size:10px;fill:#22795B;font-weight:600}}
.ann{{font-size:10px;fill:{NAVY};font-weight:700}} .tag{{font-size:10px;fill:#fff;font-weight:700}}
.watch{{background:#FBF6F4;border-left:3px solid #C0533A;padding:4px 8px 4px 6px}} .watch .wt{{color:#9A3B26}} .watch ul.bul li::marker{{color:#C0533A}}
.why{{font-size:10.5px;color:{BLUE};font-style:italic;margin-top:auto;padding-top:2px}}
.row2{{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);gap:14px;align-items:center}}
.also{{margin:0 24px;font-size:11.5px;padding:4px 10px;background:#F7F9FB;border-left:3px solid {GREEN}}}
.ft{{padding:4px 24px 6px;font-size:9.5px;color:#5F6B7A;line-height:1.45;display:flex;gap:20px;justify-content:space-between}}
.ft .pg{{white-space:nowrap;color:{NAVY};font-weight:700}} .muted{{color:#7B8794}}
@media print{{@page{{size:{W}px {H}px;margin:0}} html,body{{background:#fff}}}}
"""


def ownership_strip(market):
    """Who owns the company, always shown: top 13F holders, other institutions, insiders (Yahoo Finance)."""
    holders = (market or {}).get("institutional_holders") or []
    info = (market or {}).get("info", {})
    inst, ins = info.get("heldPercentInstitutions"), info.get("heldPercentInsiders")
    if not holders or inst is None:
        return ""
    def short(n):
        n = re.sub(r",?\s+(Inc|LLC|L\.P|LP|Ltd|Corporation|Corp|Co|Company|Group|N\.A)\.?$", "", str(n or ""))
        n = re.sub(r"\s+(Capital|Portfolio|Investment)?\s*Management$", "", n)
        return n.strip()
    top = [(short(h.get("Holder")), float(h.get("pctHeld") or 0)) for h in holders[:4] if h.get("pctHeld")]
    items = [(n, 100 * v) for n, v in top]
    other_inst = max(0.0, 100 * inst - sum(v for _, v in items))
    items.append(("Other institutions", other_inst))
    if ins is not None:
        items.append(("Insiders", 100 * ins))
    items.append(("Retail & other", max(0.0, 100 - sum(v for _, v in items))))
    segs, leg = [], []
    for i, (n, v) in enumerate(items):
        col = PALETTE[i % len(PALETTE)] if n not in ("Retail & other",) else "#E4E7EB"
        segs.append(f"<div style='width:{v:.2f}%;background:{col}' title='{esc(n)} {v:.1f}%'></div>")
        leg.append(f"<span><i style='background:{col}'></i>{esc(n)} {v:.1f}%</span>")
    date = str(holders[0].get("Date Reported", ""))[:10]
    return (f"<div class='own'><b>Shareholders</b><div class='obar'>{''.join(segs)}</div>"
            f"<div class='oleg'>{''.join(leg)}</div><span class='muted'>13F holdings as of {esc(date)}</span></div>")


def _short_name(n):
    parts = [x for x in (n or "").replace(",", " ").split()
             if x.rstrip(".") not in ("Mr", "Ms", "Mrs", "Dr", "Jr", "Sr", "II", "III", "IV")]
    return f"{parts[0]} {parts[-1]}" if len(parts) >= 2 else " ".join(parts)


def _lbo_cell(res):
    """Traffic-light gauge (red 0-3, amber 3-4.75, green 4.75-6), verdict and the main plus / minus."""
    pos = 2 if res["verdict"] == "Not feasible" else max(2, min(98, 100 * res["score"] / res["max"]))
    vcol = {"Feasible": "#2E7D4F", "Possible, with caveats": "#9A7420", "Challenging": "#B0413E",
            "Not feasible": "#B0413E"}[res["verdict"]]
    detail = "; ".join(f"{c['name']}: {c['detail']}" for c in res["criteria"])
    reasons = []
    if res.get("strength"):
        reasons.append(f"<span class='p'>+ {esc(res['strength'])}</span>")
    if res.get("constraint"):
        reasons.append(f"<span class='m'>&minus; {esc(res['constraint'])}</span>")
    return (f"<div class='lbo' title='{esc(detail)}'><b>LBO feasibility</b>"
            f"<div class='gauge'><span style='width:50%;background:#E9C9C5'></span><span style='width:29%;background:#F1DFB5'></span>"
            f"<span style='width:21%;background:#C8E2CF'></span><i style='left:{pos:.0f}%;border-color:{vcol}'></i></div>"
            f"<div class='lv' style='color:{vcol}'>{esc(res['verdict'])}</div><div class='lr'>{' '.join(reasons)}</div></div>")


def _stats(fin, mgmt, mkt_info, lbo_res):
    mk = fin.get("market", {})
    ceo = next((o for o in mgmt.get("officers", []) if "ceo" in (o.get("title") or "").lower()
                or "chief executive" in (o.get("title") or "").lower()), None)
    price = mkt_info.get("currentPrice")
    lo, hi = mkt_info.get("fiftyTwoWeekLow"), mkt_info.get("fiftyTwoWeekHigh")
    debt, cash = mkt_info.get("totalDebt"), mkt_info.get("totalCash")
    nd = (debt or 0) - (cash or 0) if (debt is not None or cash is not None) else None
    ebitda = mkt_info.get("ebitda")
    lev = (f"{nd / ebitda:.1f}x" if nd >= 0 else "net cash") if nd is not None and ebitda and ebitda > 0 else "n.a."
    cells = [
        ("Share price", f"${price:,.2f}" if price else "n.a.", f"52w ${lo:,.0f} to ${hi:,.0f}" if lo and hi else ""),
        ("Market cap", f"${m(mk.get('market_cap_musd'))}", ""),
        ("Net debt" if (nd or 0) >= 0 else "Net cash", f"${m(abs(nd) / 1e6)}" if nd is not None else "n.a.",
         "last reported"),
        ("Enterprise value", f"${m(mk.get('enterprise_value_musd'))}", ""),
        ("EV / LTM EBITDA", f"{mk['ev_to_ebitda_x']:.1f}x" if mk.get("ev_to_ebitda_x") else "n.a.", ""),
        ("Net debt / EBITDA", lev, "LTM"),
        ("Employees", f"{mk['employees']:,}" if mk.get("employees") else "n.a.", ""),
        ("CEO", _short_name(ceo["name"]) if ceo else "n.a.", f"age {ceo['age']}" if ceo and ceo.get("age") else ""),
    ]
    html_cells = "".join(f"<div><b>{k}</b><span>{esc(v)}</span>{f'<small>{esc(sub)}</small>' if sub else ''}</div>"
                         for k, v, sub in cells)
    return html_cells + f"<div class='lbocell'>{_lbo_cell(lbo_res)}</div>"


def _eur(v):
    if v is None:
        return "n.a."
    if abs(v) >= 1000:
        return f"EUR {v / 1000:.2f}bn"
    return f"EUR {v:,.0f}m" if abs(v) >= 100 else f"EUR {v:,.1f}m"


def _stats_private(fin, mgmt, lbo_res):
    """Header strip for a private company: no market data; operating and ownership facts instead."""
    hist = [h for h in fin.get("history", []) if h.get("revenue_musd")]
    last = hist[-1] if hist else {}
    k = fin.get("operating_kpis", {})
    fy = last.get("fiscal_year", "")
    adj = (k.get("adj_ebitda") or {}).get(fy)
    sws = (k.get("system_wide_gross_revenue") or {}).get(fy)
    ctr = (k.get("centres_end_of_year") or {}).get(fy)
    tr = fin.get("transaction") or {}
    ev = fin.get("market", {}).get("enterprise_value_musd")
    growth = last.get("revenue_growth_pct")
    cells = [
        (f"Revenue {fy}", _eur(last.get("revenue_musd")), f"{growth:+.0f}% y/y" if growth is not None else "consolidated, IFRS"),
        ("EBITDA (statutory)", _eur(last.get("ebitda_musd")),
         f"{last.get('ebitda_margin_pct', 0):.0f}% margin" + (f"; adj. {_eur(adj)}" if adj else "")),
        ("Net debt incl. leases", _eur(last.get("net_debt_musd")), f"{fy} year-end"),
        ("Net debt / EBITDA", f"{last['net_debt_to_ebitda_x']:.1f}x" if last.get("net_debt_to_ebitda_x") else "n.a.", fy),
        ("System-wide sales", _eur(sws) if sws else "n.a.", f"network, {fy}" if sws else ""),
        ("Service centres", f"{ctr:,.0f}" if ctr else "n.a.", f"end of {fy}" if ctr else ""),
        ("Owner", (fin.get("owner_short") or "n.a."), tr.get("date", "")[:28]),
        ("Deal EV (reported)", _eur(ev) if ev else "n.a.",
         (f"{ev / adj:.1f}x adj. EBITDA {fy}" if ev and adj else "press, not company-disclosed")),
    ]
    html_cells = "".join(f"<div><b>{esc(a)}</b><span>{esc(b)}</span>{f'<small>{esc(c)}</small>' if c else ''}</div>"
                         for a, b, c in cells)
    return html_cells + f"<div class='lbocell'>{_lbo_cell(lbo_res)}</div>"


def ownership_strip_private(fin):
    items = fin.get("ownership_strip") or []
    if not items:
        return ""
    txt = " &nbsp;•&nbsp; ".join(f"<b style='font-weight:600'>{esc(a)}:</b> {esc(b)}" for a, b in items)
    return (f"<div class='own'><b>Ownership</b><div class='oleg' style='white-space:normal'>{txt}</div>"
            f"<span class='muted'>{esc(fin.get('ownership_source_short', ''))}</span></div>")


def _consensus_note(fin):
    e = next((x for x in fin.get("consensus_revenue", []) if x.get("period") == "0y"), None)
    g = e.get("growth_pct") if e else None
    if g is not None and abs(g) > 35:
        return (f"<b>Note:</b> consensus revenue growth of {g:+.0f}% implies a change of perimeter (acquisition, merger "
                f"or separation); estimates are not comparable with history. ")
    return ""


def _sources(result, p):
    docs = result.get("documents", {})
    used = set()

    def walk(o):
        if isinstance(o, dict):
            s = o.get("source")
            if isinstance(s, dict) and s.get("doc_id"):
                used.add(s["doc_id"])
            for v in o.values():
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)
    walk(p)
    forms = {}
    for d in sorted(used):
        meta = docs.get(d, {})
        key = f"{meta.get('form', d)} filed {meta.get('date', '')}"
        forms.setdefault(key, []).append(d)
    return "; ".join(sorted(forms))


def render(result, prices=None, market_info=None):
    from . import financials
    p = result.get("profile") or {}
    fin, mgmt = result["financials"], result.get("management", {})
    tk = result["ticker"]
    priv = bool(fin.get("private"))
    if priv:
        prices, market_info = [], {}
    if prices is None:
        try:
            prices = financials.price_history(tk)
        except Exception:
            prices = None
    try:
        market_full = {} if priv else financials.market_data(tk)
    except Exception:
        market_full = {}
    if market_info is None:
        market_info = market_full.get("info", {})
    comp = p.get("company", {})
    website = fin.get("market", {}).get("website") or ""
    from . import theme as _theme, lbo as _lbo
    _logo_for_theme = logo(ticker=tk, domain=website)
    th = _theme.build_theme(_logo_for_theme, fin.get("market", {}).get("sector"))
    apply_theme(th)
    lbo_res = _lbo.screen(fin, fin.get("market", {}).get("sector"))
    logo_uri = logo(ticker=tk, domain=website)
    logo_html = f"<img src='{logo_uri}' alt=''>" if logo_uri else f"<span class='mono'>{esc((comp.get('name') or tk)[:1])}</span>"
    q1 = p.get("q1") or {}
    desc = f"<div class='desc'>{esc(q1.get('description'))}</div>" if q1.get("description") else ""
    q1_html = desc + components_html(q1, prices, tk)
    q2 = p.get("q2", {})
    q2_html = (f"<div class='q2'><div>{fin_chart(fin, q2, w=430, h=185)}</div><div>{fin_table(fin, q2)}</div></div>"
               f"<div class='tiles'>{tiles_html(p.get('q2', {}).get('kpi_tiles', []))}</div>")
    blocks = []
    for slot in ("q3", "q4"):
        mod = p.get(slot) or {}
        why = f"<div class='why'>Why this module: {esc(mod.get('rationale', ''))}</div>" if mod.get("rationale") else ""
        blocks.append((mod, components_html(mod, prices, tk) + why))
    also = p.get("also_relevant") or []
    also_html = ("<div class='also'><b>Also relevant:</b> " + " &nbsp;•&nbsp; ".join(esc(b.get("text")) for b in also)
                 + "</div>") if also else ""
    ver = result.get("verification") or {}
    exch = {"NMS": "Nasdaq", "NGM": "Nasdaq", "NCM": "Nasdaq", "NYQ": "NYSE", "ASE": "NYSE American"}.get(
        market_info.get("exchange"), market_info.get("exchange") or "")
    cur = fin.get("currency", "USD")
    listing = "Private company" if priv else f"{esc(exch)}: {esc(tk)}"
    right = (f"{esc(comp.get('sector', ''))}<br>{listing} &nbsp;|&nbsp; {esc(cur)} in millions unless stated"
             f"<br>Data as of {esc(fin.get('market_snapshot_date', ''))}")
    stats_html = _stats_private(fin, mgmt, lbo_res) if priv else _stats(fin, mgmt, market_info, lbo_res)
    own_html = ownership_strip_private(fin) if priv else ownership_strip(market_full)
    data_note = ("Business-register filings (OCR), Orbis export, press releases; amounts in EUR. EBITDA = operating "
                 "result + D&amp;A + net impairments (statutory); adjusted EBITDA as reported by management."
                 if priv else "SEC XBRL; Yahoo Finance (market data, consensus, 13F holders, officers). EBITDA = "
                 "operating income + D&amp;A + reported impairments.")
    return f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">
<title>{esc(comp.get('name', tk))}: company profile</title>
<link rel='preconnect' href='https://fonts.googleapis.com'><link href='https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&display=swap' rel='stylesheet'>
<style>{css()}</style></head><body>
<div class="slide">
<div class="hd"><div class="lg">{logo_html}</div><div><h1>{esc(comp.get('name', tk))}</h1>
<div class="one">{esc(comp.get('one_liner', ''))}</div></div><div class="rt">{right}</div></div>
<div class="stats">{stats_html}</div>
{own_html}
<div class="grid">
{quadrant(1, q1.get('title') or 'Business overview', 'Who they are and what they do', q1_html)}
{quadrant(2, q2.get('title') or 'Key financials', q2.get('subtitle') or f"Fiscal years; {fin.get('currency', 'USD')} in millions", q2_html, 'fixed')}
{quadrant(3, module_title(blocks[0][0]), blocks[0][0].get('subtitle', ''), blocks[0][1])}
{quadrant(4, module_title(blocks[1][0]), blocks[1][0].get('subtitle', ''), blocks[1][1])}
</div>{also_html}
<div class="ft"><div>{_consensus_note(fin)}Source: {esc(_sources(result, p))}; {data_note}
LBO feasibility: rule-based screen (knock-outs, then six criteria: debt capacity, cash conversion, revenue stability, margin, business profile, size); hover for details; not a valuation. Generated by an AI agent ({esc(result.get('provider'))});
{ver.get('n_verified', 0)}/{ver.get('n_items', 0)} statements verified against sources, unverified content removed. Educational use only, not investment advice.</div>
<div class="pg">Company profile</div></div>
</div><script>
/* Let sparse quadrants "breathe": record the natural fill, then widen spacing step by step until the
   content fills ~90% of the quadrant, never overflowing. */
(function(){{document.querySelectorAll('.qb').forEach(function(qb){{
  function fill(){{var t=qb.getBoundingClientRect().top,b=t;for(var c of qb.children){{if(c.classList.contains('why'))continue;
    b=Math.max(b,c.getBoundingClientRect().bottom);}}return (b-t)/qb.clientHeight;}}
  qb.dataset.naturalFill=fill().toFixed(3);
  if(qb.closest('.quad').classList.contains('fixed'))return;
  for(var k=1;k<=10;k++){{qb.style.setProperty('--sp',k);
    if(fill()>0.93||qb.scrollHeight>qb.clientHeight){{qb.style.setProperty('--sp',k-1);break;}}}}
}});
/* Last resort for dense quadrants: shrink the content slightly (never below 86%) rather than clip it. */
document.querySelectorAll('.qb').forEach(function(qb){{var z=1;
  qb.dataset.rawOverflow=Math.max(0,qb.scrollHeight-qb.clientHeight);
  while(qb.scrollHeight>qb.clientHeight+1&&z>0.86){{z-=0.02;qb.style.zoom=z;}}}});}})();
</script></body></html>"""
