"""The profiling agent: research loop -> submit -> verify -> (revise) -> clean profile."""
import copy
import json
import time

from . import config, llm, prompts
from .tools import TOOL_SPECS, Toolbox, result_size
from .verify import verify
from . import qa, render

MAX_REVISIONS = 3


def _parse(profile_json):
    if isinstance(profile_json, dict):
        return profile_json, None
    s = (profile_json or "").strip()
    if s.startswith("```"):
        s = s.strip("`")
        s = s[s.find("{"):]
    try:
        return json.loads(s), None
    except json.JSONDecodeError as e:
        return None, f"profile_json is not valid JSON: {e}"


def _feedback(report):
    lines = ["Verification found problems. Fix them (correct the quote, cite another passage, or remove the "
             "statement) and call submit_profile again with the full corrected JSON."]
    lines += [f"- {p}" for p in report["problems"][:25]]
    lines += [f"- RULE {v['rule']} ({v['severity']}): {v['detail']}" for v in report["rule_violations"]]
    lines += [f"- DUPLICATE: '{d['fact']}' appears in {', '.join(d['places'])}; show each fact once (keep it where it "
              f"is most visible, use the space elsewhere for new information)" for d in report.get("duplicates", [])]
    lines += [f"- STYLE: {x}" for x in report.get("style", [])]
    return "\n".join(lines)


def clean_profile(profile, report):
    """Drop every element that failed verification, so the page only shows supported content."""
    p = copy.deepcopy(profile)
    bad = {i["where"] for i in report["items"] if not i["verified"]}

    def clean_module(slot):
        mod = p.get(slot)
        if not mod:
            return
        if f"{slot}.description" in bad:
            mod["description"] = None
        kept = []
        for k, c in enumerate(mod.get("components", []), start=1):
            w, t = f"{slot}.c{k}", c.get("type")
            if t == "bullets":
                c["items"] = [b for i, b in enumerate(c.get("items", []), 1) if f"{w}.b{i}" not in bad]
                if not c["items"]:
                    continue
            elif t in ("bar100", "donut", "callout") and w in bad:
                continue
            elif t == "timeline":
                c["events"] = [e for i, e in enumerate(c.get("events", []), 1) if f"{w}.e{i}" not in bad]
                if not c["events"]:
                    continue
            elif t == "logos":
                for i, it in enumerate(c.get("items", []), 1):
                    if f"{w}.l{i}" in bad:
                        it["note"] = None
            elif t == "table":
                c["rows"] = [r for i, r in enumerate(c.get("rows", []), 1) if f"{w}.row{i}" not in bad]
                if not c["rows"]:
                    continue
            elif t == "stock_chart":
                c["annotations"] = [a for i, a in enumerate(c.get("annotations", []), 1) if f"{w}.a{i}" not in bad]
            kept.append(c)
        mod["components"] = kept

    for slot in ("q1", "q3", "q4"):
        clean_module(slot)
    q2 = p.setdefault("q2", {})
    q2["kpi_tiles"] = [t for i, t in enumerate(q2.get("kpi_tiles", []), 1) if f"q2.tile{i}" not in bad]
    if q2.get("table_rows"):
        q2["table_rows"] = [r for i, r in enumerate(q2["table_rows"], 1) if f"q2.row{i}.row1" not in bad]
    p["also_relevant"] = [b for i, b in enumerate(p.get("also_relevant", []) or [], 1) if f"also.b{i}" not in bad]
    return p


def run(ticker, provider=None, model=None, reading_list=True, session=None, tag=None, save=True, check_layout=True,
        use_dossier=True, kpi_mode="adaptive", donut_mix=False):
    t0 = time.time()
    from . import dossier, private
    is_priv = private.is_private(ticker)
    tb = private.PrivateToolbox(ticker) if is_priv else Toolbox(ticker)
    name = tb.fin["market"].get("name")
    use_dossier = use_dossier and reading_list
    if is_priv:
        dtext = dossier.build_private(tb)
        user = prompts.private_user_prompt(name, dtext)
    else:
        dtext = dossier.build(tb) if use_dossier else None
        user = prompts.user_prompt(ticker, name, dtext)
    system = prompts.system_prompt(reading_list, use_dossier, private=is_priv, donut_mix=donut_mix)
    tb.kpi_mode = kpi_mode
    if kpi_mode == "sector":     # ablation suggested by the course professor: a fixed sector KPI list in Q2
        from .tools import _YF_TO_GICS
        sec = tb.fin["market"].get("sector")
        system += "\n\n" + prompts.sector_kpi_block(_YF_TO_GICS.get(sec, sec))
    sess = session or llm.new_session(system, user, TOOL_SPECS, provider, model)
    trace, submissions, final, report = [], 0, None, None
    layout_checked, layout = False, None
    n_calls, nudges = 0, 0
    while n_calls < config.MAX_TOOL_CALLS + 6:
        text, calls = sess.step()
        if not calls:
            nudges += 1
            if nudges > 3:
                break
            sess.add_user("Please continue: use the tools, then call submit_profile with the JSON.")
            continue
        results = []
        for c in calls:
            n_calls += 1
            if c.name == "submit_profile":
                submissions += 1
                profile, err = _parse(c.args.get("profile_json"))
                if err:
                    res = {"status": "rejected", "problems": [err]}
                else:
                    report = verify(profile, tb)
                    final = profile
                    mandatory = [v for v in report["rule_violations"] if v["severity"] == "mandatory"]
                    if (report["problems"] or mandatory or report.get("duplicates") or report.get("style")) and submissions <= MAX_REVISIONS:
                        res = {"status": "needs_revision", "feedback": _feedback(report)}
                    else:
                        res = {"status": "accepted"}
                        if not layout_checked and check_layout:
                            layout_checked = True
                            draft = {"ticker": tb.ticker, "provider": "", "profile": clean_profile(profile, report),
                                     "verification": report, "financials": tb.fin, "management": tb.mgmt,
                                     "documents": {}}
                            try:
                                layout = qa.measure(render.render(draft))
                            except Exception as e:
                                layout = None
                                print("layout QA skipped:", e)
                            msgs = qa.feedback(layout)
                            if msgs:
                                res = {"status": "needs_revision", "feedback":
                                       "Content verified. Layout check on the rendered slide:\n- " + "\n- ".join(msgs)
                                       + "\nSubmit the full corrected JSON again (keep all verified content)."}
                trace.append({"tool": c.name, "status": res["status"],
                              "n_problems": len(report["problems"]) if report and not err else None,
                              "feedback": res.get("feedback") or res.get("problems")})
            else:
                res = tb.call(c.name, c.args)
                trace.append({"tool": c.name, "args": c.args, "result_chars": result_size(res)})
            results.append((c, res))
        sess.add_results(results)
        if any(c.name == "submit_profile" and r.get("status") == "accepted" for c, r in results):
            break
        if n_calls == config.MAX_TOOL_CALLS:
            sess.add_user("Tool budget almost exhausted: call submit_profile now with your best profile.")
    out = {
        "ticker": ticker.upper(), "provider": getattr(sess, "provider", provider),
        "model": getattr(sess, "model", None), "reading_list": reading_list, "dossier": use_dossier,
        "profile_raw": final, "verification": report,
        "profile": clean_profile(final, report) if final and report else None,
        "financials": tb.fin, "management": tb.mgmt,
        "documents": {k: {kk: vv for kk, vv in v.items() if kk != "text"} for k, v in tb.docs.items()},
        "kpi_mode": kpi_mode, "trace": trace, "n_tool_calls": n_calls, "submissions": submissions, "layout_qa": layout,
        "usage": sess.usage, "seconds": round(time.time() - t0, 1),
    }
    if save:
        folder = config.OUTPUTS / "profiles"
        folder.mkdir(parents=True, exist_ok=True)
        label = tag or f"{out['provider']}{'' if reading_list else '_free'}"
        (folder / f"{ticker.upper()}_{label}.json").write_text(json.dumps(out, indent=1, default=str))
    return out
