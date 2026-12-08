"""Generate one or more company profiles from the command line.

Examples
  python -m scripts.generate_profile SWKS NVDA --provider gemini
  LLM_MODE=replay python -m scripts.generate_profile SWKS      # reproduce from cache, no API key
"""
import argparse
import json

from profiler import agent, config, render


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("tickers", nargs="+")
    ap.add_argument("--provider", default=config.LLM_PROVIDER, choices=["gemini", "anthropic", "deepseek", "mistral", "openai"])
    ap.add_argument("--model", default=None)
    ap.add_argument("--free", action="store_true", help="ablation: no reading list in the prompt")
    ap.add_argument("--tag", default=None, help="output label, e.g. deepseek-flash")
    ap.add_argument("--donut-mix", action="store_true", help="donut for brand or segment mixes (post-evaluation rule)")
    args = ap.parse_args()
    for tk in args.tickers:
        res = agent.run(tk, provider=args.provider, model=args.model, reading_list=not args.free, tag=args.tag, donut_mix=args.donut_mix)
        label = args.tag or f"{res['provider']}{'_free' if args.free else ''}"
        out = config.OUTPUTS / "profiles" / f"{tk.upper()}_{label}.html"
        if res["profile"]:
            out.write_text(render.render(res))
        v = res["verification"] or {}
        print(json.dumps({"ticker": tk, "verified": f"{v.get('n_verified')}/{v.get('n_items')}",
                          "rules": v.get("rule_violations"), "tool_calls": res["n_tool_calls"],
                          "submissions": res["submissions"], "seconds": res["seconds"],
                          "usage": res["usage"], "html": str(out)}, indent=1))


if __name__ == "__main__":
    main()
