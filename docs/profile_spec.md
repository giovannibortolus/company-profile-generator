# Company profile specification

This document defines what the system puts in a one-page company profile, where each piece of information comes from, and the rules that decide which modules appear. Every design choice is either anchored on a professional or regulatory source (listed at the end) or explicitly marked as a **design choice** to be tuned on the development set.

## 1. Principles

1. **Fixed frame, adaptive content.** The one-pager keeps the standard investment-banking layout: a title bar and four quadrants. What fills the quadrants changes with the company. Practitioner templates describe the same four blocks (company overview; business and positioning; key financials; ownership or recent developments) and recommend filling a sparse quadrant with segment splits, customer concentration, contract wins, guidance or insider ownership [S1].
2. **Read what an analyst reads.** The agent receives a reading list built from the sources bankers use: SEC filings (Item 1, MD&A), investor materials, and market data for price, ownership and estimates [S1]. It can then follow leads on its own within a tool-call budget.
3. **Freedom on relevance, rigidity on evidence.** The language model decides what is relevant, but every qualitative statement must cite a document and a verbatim passage, and every number must come from structured data or appear in the cited passage. A verifier checks this automatically.
4. **One currency, one scale, labelled fiscal years** throughout the page, and the sources and date at the bottom [S1].

## 2. Layout

| Slot | Content | Fixed or adaptive |
|---|---|---|
| Title bar | Name, ticker, sector, one-line description, market cap, EV | Fixed |
| Q1 Business overview | 5–6 one-line bullets: what the company does, products/services, customers and end markets, distribution channels, geography, scale (employees), competitive position | Fixed module, adaptive bullets |
| Q2 Key financials | Revenue and EBITDA, last 3 fiscal years (+ consensus next year if available), EBITDA margin as label; 4 KPI tiles | Chart fixed; **KPI tiles adaptive** |
| Q3 | Best-fitting module from the library (Section 4) | Adaptive |
| Q4 | Second best-fitting module, plus an optional one-line "also relevant" strip | Adaptive |
| Footer | Sources, filing dates, data date, "illustrative / not investment advice" | Fixed |

The content of Q1 follows the "business profile" dimensions used in comparable-companies work: sector, products and services, customers and end markets, distribution channels and geography; the financial profile covers size, profitability, growth, returns and credit profile [S2][S3].

## 3. Reading list (where the analyst looks)

| Source | What it gives | Why it is reliable |
|---|---|---|
| 10-K Item 1 *Business* | Revenue-generating activities, products, customers (incl. government), competition, human capital | Required by Reg. S-K Item 101(c), principles-based since the 2020 amendments [S4] |
| 10-K Item 1A *Risk factors* | Critical dependencies (single customer, supplier, regulator) | Reg. S-K Item 105 [S4] |
| 10-K Item 7 *MD&A* | Drivers of revenue and margins, **management's own KPIs** | SEC 2020 guidance: KPIs in MD&A need a definition, why they are useful, and how management uses them [S5] |
| 10-K notes: segments, revenue disaggregation, concentrations, debt | Segment and geographic split, major customers, maturities | ASC 280 and ASC 606 (Section 4) |
| 8-K Item 2.02, Exhibit 99.1 (earnings release) | Headline KPIs, guidance, recent events | Earnings releases are furnished as Exhibit 99.1 under Item 2.02 [S6] |
| DEF 14A (proxy) | Holders above 5%, management ownership; executive officers' ages | Reg. S-K Items 403 and 401 [S7][S8] |
| Market data (Yahoo Finance) | Price, market cap, EV, multiples, institutional holders, officers | Free substitute for Bloomberg/FactSet/CapIQ [S1] |
| ML step (notebook 02) | Sector valuation drivers (SHAP) | Used as candidate KPIs for Q2 |

## 4. Module library and trigger rules

The agent proposes the modules for Q3/Q4 and explains why. The rules below are a **safety net**: if a mandatory trigger fires and the information is not shown anywhere on the page, the verifier flags it.

| Module | Shows | Trigger (safety net) | Anchor |
|---|---|---|---|
| `customer_concentration` | Customers ≥10% of revenue, % of revenue | **Mandatory** if any single customer ≥10% of revenue | ASC 280-10-50-42 requires disclosure of any customer ≥10% of revenue [S9] |
| `revenue_by_segment` | 100% bar of reportable segments | If ≥2 reportable segments | Reportable segments are defined by the 10% revenue/profit/asset tests of ASC 280-10-50-12 [S10] |
| `revenue_by_geography` | 100% bar by region/country | If foreign revenue ≥20% of total, or any single foreign country is separately disclosed | ASC 280-10-50-41 requires separate disclosure of material foreign countries [S11]; 20% is a **design choice** |
| `revenue_by_product_or_channel` | 100% bar by product line, customer type or channel | If the company's ASC 606 disaggregation uses these categories | ASC 606-10-55-91 lists type of good/service, geography, market/customer type, contract type, duration, timing, channel [S12] |
| `customer_base_metrics` | Customers/users/subscribers, ARPU, retention, same-store sales | If management reports such KPIs in MD&A or the earnings release | SEC 2020 KPI guidance; examples include active users and comparable-store sales [S5][S13] |
| `ownership_management` | Donut of holders, management with ages, succession flag | **Preferred** if a founder, family, PE fund or strategic holder owns ≥5%, or dual-class shares; otherwise one line on top institutions | Item 403 discloses holders >5% [S7]; Item 401 discloses officers' ages [S8]; ownership/insiders are standard in the overview [S14] |
| `leverage_debt` | Net debt/EBITDA, maturities, rating | If net debt/EBITDA ≥3.0x | **Design choice** |
| `recent_mna` | Deals in the last 3 years, size, rationale | If a transaction is described as material in the 10-K or announced in an 8-K | **Design choice**; key corporate finance transactions belong in company highlights [S15] |
| `backlog_pipeline` | Backlog, RPO, product/FDA pipeline | If backlog/RPO or a development pipeline is a management KPI | SEC KPI guidance [S5] |
| `custom` | Anything else the agent judges essential | Must include a rationale and sources | — |

**Succession flag:** shown when the CEO is the founder or is 65 or older. **Design choice**, motivated by the role of succession in mid-market sale processes.

## 5. KPI tiles in Q2

Four tiles chosen by the agent from a menu:
1. computed metrics (revenue CAGR, EBITDA margin, gross margin, FCF margin, net debt/EBITDA, EV/EBITDA);
2. the sector's stable valuation drivers from the SHAP analysis (top-5 with bootstrap frequency ≥0.6);
3. operating KPIs reported by management, with citation.

Rule: if management reports an operating KPI in MD&A or the earnings release, at least one tile must be a company-reported KPI. This follows the SEC view that MD&A should show the company "through the eyes of management".

## 6. Evidence rules (checked by the verifier)

- Each bullet: `text` + `source = {doc_id, quote}`. The quote must be found verbatim (whitespace-normalised) in the document.
- Each number in a bullet must appear in its quote or in the structured data.
- Chart values: each value must appear in the cited document, or come from structured data.
- Mandatory triggers (Section 4) must be satisfied.
- Output: % of bullets verified, list of failures. Unverified items are dropped from the page and counted in the hallucination metric.

## Sources

- [S1] Anthropic, *financial-services* plugin, investment-banking skill "strip-profile" (practitioner template for IB company profiles). https://github.com/anthropics/financial-services
- [S2] Wall Street Oasis, *How to Choose Comparable Companies* (business vs financial profile, following Rosenbaum & Pearl, *Investment Banking*, Wiley). https://www.wallstreetoasis.com/finance-dictionary/what-are-public-comparable-companies
- [S3] Financial Edge, *Comparable Companies*. https://www.fe.training/free-resources/ma/comparable-companies
- [S4] SEC, *Modernization of Regulation S-K Items 101, 103 and 105*, Release 33-10825 (2020). https://www.sec.gov/rules/final/2020/33-10825.pdf
- [S5] SEC, *Commission Guidance on MD&A: Key Performance Indicators and Metrics*, Release 33-10751 (2020); summary by KPMG. https://kpmg.com/us/en/frv/reference-library/2020/sec-issues-mda-guidance-kpi-metrics.html
- [S6] Example 8-K Item 2.02 filings on EDGAR (earnings release furnished as Exhibit 99.1).
- [S7] 17 CFR § 229.403 (Reg. S-K Item 403). https://www.law.cornell.edu/cfr/text/17/229.403
- [S8] 17 CFR § 229.401 (Reg. S-K Item 401). https://www.law.cornell.edu/cfr/text/17/229.401
- [S9] Deloitte DART, *Roadmap: Segment Reporting*, §5.7 Major customers (ASC 280-10-50-42). https://dart.deloitte.com/USDART/home/codification/presentation/asc280-10/roadmap-segment-reporting/chapter-5-entity-wide-disclosures/5-7-information-about-major-customers
- [S10] PwC Viewpoint, ASC 280-10-50-12 quantitative thresholds. https://viewpoint.pwc.com/dt/us/en/pwc/accounting_guides/financial_statement_/financial_statement___18_US/chapter_25_segment_r_US/256_quantitative_thr_US.html
- [S11] Deloitte DART, *Roadmap: Segment Reporting*, §5.5 Geographic areas (ASC 280-10-50-41). https://dart.deloitte.com/USDART/home/codification/presentation/asc280-10/roadmap-segment-reporting/chapter-5-entity-wide-disclosures/5-5-information-about-geographic-areas
- [S12] Deloitte DART, *Revenue Recognition Roadmap*, §15.2 (ASC 606-10-55-91). https://dart.deloitte.com/USDART/home/codification/revenue/asc606-10/roadmap-revenue-recognition/chapter-15-disclosure/15-2-contracts-with-customers
- [S13] Deloitte DART, *Non-GAAP Roadmap*, §2.4 Certain financial or operating metrics. https://dart.deloitte.com/USDART/home/accounting/sec/sec-reporting-interpretations-manual/roadmap-non-gaap-financial-measures/chapter-2-what-is-a-non/2-4-certain-financial-or-operating
- [S14] CFI, *Pitchbook template: business model, operating forecast, shareholder ownership*. https://corporatefinanceinstitute.com/resources/templates/presentations/pitchbook-business-model-template
- [S15] CFI, *Pitchbook company overview template*. https://corporatefinanceinstitute.com/resources/templates/presentations/pitchbook-company-overview-template/

## 7. Header strip: capital structure and LBO screen

The header shows market cap, net debt, enterprise value, EV/EBITDA and net debt/EBITDA (capitalisation, as in the
"capitalization" pages of bank board books), plus a rule-based **LBO screen** (profiler/lbo.py). It is a first look,
not a valuation, built on the characteristics of good LBO candidates cited by practitioners and business schools:
stable and predictable free cash flow, low existing debt, limited capex and working-capital needs, solid margins,
a defensible position and a size that sponsors can finance [L1][L2][L3].

| Criterion | Pass | Partial | Rationale |
|---|---|---|---|
| Debt capacity: net debt / EBITDA | <= 2.0x | <= 3.5x | Room below typical LBO leverage (~5.5x average in 1Q 2026 [L4]) |
| Cash conversion: FCF / EBITDA | >= 50% | >= 30% | Debt is serviced from free cash flow [L1][L3] |
| Revenue stability: worst growth year (last 3 FY) | >= -5% | >= -15% | Predictable cash flows [L1][L2] |
| EBITDA margin | >= 20% | >= 10% | Margin buffer for interest |
| Business profile | mature and profitable | | High-growth/unprofitable and financial models fail [L3] |
| Size: enterprise value | <= $15bn | <= $60bn | Mega-buyouts exist (e.g. a ~$55bn LBO in 2025 [L5]) but are rare |

Verdict: score >= 4.75/6 "Strong candidate", >= 3.0 "Possible, with caveats", else "Unlikely". Thresholds are
design choices and are reported as such.

- [L1] Tuck School of Business (Dartmouth), *LBO Note*: candidate criteria. https://cpevc.tuck.dartmouth.edu/uploads/centers/files/LBO_Note_(1).pdf
- [L2] Columbia Business School, *Technical Note on LBO Valuation and Modeling*. https://business.columbia.edu/sites/default/files-efs/imce-uploads/PE%20Program/Technical%20Note%20on%20LBO%20Valuation%20and%20Modeling_150309_4-10-2015_SAMPLE.pdf
- [L3] Wall Street Prep, *LBO candidate characteristics*. https://www.wallstreetprep.com/knowledge/lbo-candidate-characteristics/
- [L4] The Lead Left, *Leveraged Loan Insight & Analysis*, April 2026 (average LBO leverage 5.5x in 1Q26).
- [L5] PitchBook, *Q4 2025 US Private Credit and Middle Market Quarterly Wrap* (EA $55bn LBO). https://pitchbook.brightspotcdn.com/9d/8e/c2e5aaa54ba0a533858b0bff5d1f/q4-2025-us-private-credit-and-middle-market-quarterly-wrap.pdf
