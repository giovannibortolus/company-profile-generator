# Company Profile Generator

AI for Finance capstone (Type A), IE Business School, Master in Finance. Giovanni Bortolus.

Give it a ticker and an AI agent reads the documents an investment banking analyst would read (annual report, latest results release, proxy statement, recent deal announcements), chooses the KPIs and modules that fit that business, and writes a one-page company profile. A strict verifier checks every statement before it reaches the page: each quote must appear word for word in the cited document and each number must match its quote or the structured data within rounding. Pages that fail go back to the agent, up to three times, and anything still unsupported is removed.

The same pipeline runs on listed companies (SEC EDGAR) and on a private Italian company (Fortidia, from scanned Registro Imprese filings read with OCR).

## Repository map

```
notebooks/
  01_data_pipeline.ipynb    S&P 500 universe, market snapshot, SEC XBRL financials (cached)
  02_valuation_model.ipynb  EV/EBITDA driver model: sector median vs Ridge vs XGBoost, SHAP by sector
  03_evaluation.ipynb       every table and figure of the results section, from the logs (no API calls)
profiler/                   the agent
  documents.py   10-K or 20-F sections, results release (8-K or 6-K EX-99), proxy, recent deal news
  financials.py  SEC XBRL annual financials, market data, officers, holders, consensus
  private.py     private-company toolbox: OCR'd statutory accounts, management KPIs, ownership chain
  dossier.py     the reading pack handed to the LLM (about 100k characters)
  tools.py       tools the LLM can call (list, read and search documents, financials, sector drivers)
  prompts.py     analyst role, module library, evidence rules, output schema
  llm.py         Gemini, DeepSeek, OpenAI (Responses API) and Anthropic clients with a reply cache
  agent.py       research loop, submit, verify, revise, clean
  verify.py      quote and number verification plus safety-net rules (customer >= 10% of revenue,
                 voting control >= 30%, leverage >= 3x, freshness, recent deals, ...)
  render.py      16:9 one-pager: header, key stats, ownership strip, four quadrants
  qa.py          layout QA in a headless browser (overflow), fed back to the agent
scripts/
  generate_profile.py     one profile, live or replay
  compare_models.py       the five-model comparison and the fixed-KPI ablation
  evaluate_comparison.py  rescoring of every page with the current verifier
  kpi_recall.py           KPI recall and precision against practitioner labels
  robustness.py           three independent runs per company
  blind_review.py         anonymised pages for the practitioner ranking
  build_demo_app.py       data for the demo web app (outputs/app)
  ocr_filings.py          OCR of scanned Italian filings
outputs/comparison/       run logs and result tables (CSV)
outputs/profiles/         every generated page (JSON, HTML, PNG)
docs/                     what goes in a profile and why
```

## Reproducing the results

```bash
pip install -r requirements.txt
python -m playwright install chromium        # only for rendering and layout QA

# all tables and figures of the manuscript, no API key needed
jupyter nbconvert --to notebook --execute notebooks/03_evaluation.ipynb

# one profile end to end, with a scripted model instead of an LLM (no API key)
python -m tests.test_scripted
```

Every LLM reply is cached under `data/cache/llm/` and every generated page is saved in `outputs/profiles/`, so the evaluation is reproduced exactly without calling any API. Replaying a whole agent run stops at the first verifier feedback, because the verifier was improved after the runs; regenerating a page needs live mode. Live mode needs a `SEC_IDENTITY` string ("Name email") and the key of the chosen provider in the environment (`GEMINI_API_KEY`, `DEEPSEEK_API_KEY`, `OPENAI_API_KEY` or `ANTHROPIC_API_KEY`). Keys are never stored in the repository.

The evaluation notebook runs in two modes. In public mode (this repository) it rescores the 42 pages of the seven listed companies from scratch, checks that they match the committed CSV files, and builds every table. The Fortidia rows come from the committed CSV files, because the Fortidia inputs are licensed (see below). With the private data in place it reruns the full evaluation.

## Data sources and licences

SEC EDGAR (XBRL companyfacts API and filings, via `edgartools`), Yahoo Finance (`yfinance`, header data only) and Wikipedia (S&P 500 constituents) are free and public.

The Fortidia case uses statutory accounts from the Italian business register and ownership and board data from Orbis (Bureau van Dijk), accessed under the IE Business School licence. These files, the LLM replies that contain them and the Fortidia pages are excluded from the repository (`data/private/`, see `.gitignore`).

## Changes after the evaluation

Reviewing the pages showed that a mix of brands or segments reads faster as a donut than as a stacked bar. The rule is in `prompts.DONUT_MIX` and is switched on with `--donut-mix` in `generate_profile.py`. It is off by default, so that the evaluated configuration stays unchanged.

### Fixed bug

The verifier cached the numbers of each document under the Python object id of its text. An id can be reused by another document once the first is freed, so in long runs a table could occasionally be checked against the wrong document. The cache is now keyed by the text itself. Rescoring all pages with the fixed verifier gives the same results as the manuscript tables, and the evaluation is now identical from one run to the next.

## Use of generative AI

Generative AI (Claude) helped write the code, the documentation and the manuscript; the manuscript annex gives the details. Not investment advice.
