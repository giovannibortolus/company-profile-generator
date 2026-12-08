"""LBO screen: a transparent, rule-based first look at whether a leveraged buyout is plausible.

It is a screen, not a valuation. Criteria follow the characteristics of good LBO candidates described in
practitioner and academic sources (stable and predictable free cash flow, low existing debt, limited capex
and working-capital needs, solid margins, defensible position, a size that sponsors can finance), see
docs/profile_spec.md. Each criterion scores 1 (pass), 0.5 (partial) or 0 (fail).
"""

TYPICAL_LBO_LEVERAGE_X = 5.5     # average LBO total leverage, 1Q 2026 (see docs/profile_spec.md)


def _status(v, good, ok, higher_is_better=True):
    if v is None:
        return None
    if higher_is_better:
        return 1.0 if v >= good else (0.5 if v >= ok else 0.0)
    return 1.0 if v <= good else (0.5 if v <= ok else 0.0)


def screen(fin, sector=None):
    hist = [h for h in fin.get("history", []) if h.get("revenue_musd")]
    last = hist[-1] if hist else {}
    mk = fin.get("market", {})
    ebitda = last.get("ebitda_musd")
    nd = fin.get("computed", {}).get("net_debt_to_ebitda_x")
    growths = [h.get("revenue_growth_pct") for h in hist[-3:] if h.get("revenue_growth_pct") is not None]
    worst = min(growths) if growths else None
    fcf_conv = (100 * last["fcf_musd"] / ebitda) if (ebitda and ebitda > 0 and last.get("fcf_musd") is not None) else None
    margin = last.get("ebitda_margin_pct")
    ev = mk.get("enterprise_value_musd")
    high_growth_unprofitable = bool(growths and max(growths) > 30 and (margin or 0) < 10)
    financial = (sector or "") in ("Financial Services", "Financials", "Real Estate", "Utilities")

    crit = [
        ("Debt capacity", _status(nd, 2.0, 3.5, higher_is_better=False),
         f"net debt/EBITDA {nd:.1f}x vs ~{TYPICAL_LBO_LEVERAGE_X:.1f}x typical LBO leverage" if nd is not None else "n.a."),
        ("Cash conversion", _status(fcf_conv, 50, 30),
         f"FCF/EBITDA {fcf_conv:.0f}%" if fcf_conv is not None else "n.a."),
        ("Revenue stability", _status(worst, -5, -15),
         f"worst year {worst:+.1f}% (last 3 FY)" if worst is not None else "n.a."),
        ("Margin", _status(margin, 20, 10), f"EBITDA margin {margin:.1f}%" if margin is not None else "n.a."),
        ("Business profile", 0.0 if (high_growth_unprofitable or financial) else 1.0,
         "financial/real-estate model" if financial else ("high growth, thin margins" if high_growth_unprofitable
                                                          else "mature, profitable profile")),
        ("Size", _status(-(ev or 0), -15000, -40000) if ev else None,
         f"EV ${ev / 1000:,.1f}bn" if ev else "n.a."),
    ]
    scored = [c for c in crit if c[1] is not None]
    score = sum(c[1] for c in scored)
    scale = 6 / len(scored) if scored else 0
    s6 = score * scale

    # Knock-outs: situations in which practitioners would not consider a buyout at all
    knockouts = []
    if ebitda is not None and ebitda <= 0:
        knockouts.append("negative EBITDA")
    if ev and ev > 75000:
        knockouts.append(f"EV ${ev / 1000:,.0f}bn, above the largest buyouts on record")
    if nd is not None and nd > 5.0 and not knockouts:
        knockouts.append(f"already levered at {nd:.1f}x")
    if financial:
        knockouts.append("financial / real-estate business model")
    if high_growth_unprofitable:
        knockouts.append("high growth with thin margins")

    status = {n: st for n, st, _ in crit}
    if knockouts:
        verdict = "Not feasible"
    elif s6 >= 4.75 and status.get("Debt capacity") != 0.0 and status.get("Cash conversion") != 0.0:
        verdict = "Feasible"
    elif s6 >= 3.0:
        verdict = "Possible, with caveats"
    else:
        verdict = "Challenging"

    plus = {"Debt capacity": "low leverage", "Cash conversion": "strong cash conversion",
            "Revenue stability": "stable revenue", "Margin": "high margin", "Business profile": "mature profile",
            "Size": "financeable size"}
    minus = {"Debt capacity": f"existing leverage {nd:.1f}x" if nd is not None else "existing leverage",
             "Cash conversion": f"cash conversion {fcf_conv:.0f}%" if fcf_conv is not None else "cash conversion",
             "Revenue stability": f"revenue fell {worst:.0f}% in a year" if worst is not None else "volatile revenue",
             "Margin": f"EBITDA margin {margin:.0f}%" if margin is not None else "margin",
             "Business profile": "unsuitable profile",
             "Size": f"EV ${ev / 1000:,.0f}bn" if ev else "size"}
    strengths = [plus[n] for n, st, _ in crit if st == 1.0]
    constraints = knockouts + [minus[n] for n, st, _ in crit if st == 0.0] + [minus[n] for n, st, _ in crit if st == 0.5]
    return {"verdict": verdict, "score": round(s6, 1), "max": 6, "knockouts": knockouts,
            "strength": strengths[0] if strengths else None, "constraint": constraints[0] if constraints else None,
            "criteria": [{"name": n, "status": st, "detail": d} for n, st, d in crit]}
