# Design principles of the one-pager

Investment-banking conventions are kept (four quadrants, one currency, sources at the bottom, dense but aligned
content). What changes is how rigorously the page applies research on business communication, information design
and design systems. Each rule below is implemented in code (render.py, theme.py, verify.py, qa.py) or in the agent's
instructions (prompts.py).

| Principle | Source | How the profile applies it |
|---|---|---|
| **Answer first** (governing thought, then support) | Minto, *The Pyramid Principle* (McKinsey); think-cell guide on action titles | The one-liner under the name states what matters most about the company (e.g. "Apple-dependent, diversifying through Qorvo"); each module carries a one-line "why this module". |
| **SUCCESS rules for business reports**: Say, Unify, Condense, Check, Express, Simplify, Structure | International Business Communication Standards (IBCS, CC BY-SA; basis of ISO 24896) | *Unify*: identical frame, units, fiscal-year labels and semantic colours (actual vs consensus: solid vs dashed). *Condense*: high information density, every bullet carries a fact. *Check*: every number is verified against its source. *Simplify*: no 3D, no decoration. |
| **Maximise data-ink, avoid chartjunk, small multiples** | Tufte, *The Visual Display of Quantitative Information* | Thin rules instead of boxes, no gridline clutter, direct labels on bars, 100% bars instead of pies where possible. |
| **Readers scan top-left first (F/layer-cake patterns)** | Nielsen Norman Group eye-tracking research | Most decision-relevant data at top-left (header strip, Q1); bold lead-ins at the start of each bullet so the page can be read by scanning the left edge. |
| **Contrast and legibility** | WCAG 2.x SC 1.4.3 (4.5:1 text) and 1.4.11 (3:1 graphics) | Company colours are darkened automatically until they pass 4.5:1 for text and 3:1 for chart marks. |
| **Colour palettes for data**: categorical vs sequential, curated subset of the brand palette | IBM Carbon Design System, data-visualisation colour guidance | One accent derived from the company logo, one quiet companion colour, warm neutrals; semantic colours (pass/partial/fail) are fixed across companies. |
| **Design tokens** as the single source of truth for colour, type and spacing | W3C Design Tokens Community Group, Format Module 2025.10 | theme.py produces the token set per company (header, accent, accent2, tint, ink, muted, rule); the renderer only reads tokens. |
| **Typography** | Italian tradition: Bodoni (Parma, 18th century) | Company name and section titles in Bodoni Moda; body and numbers in Inter with tabular, lining figures so columns align. |
| **No repetition, no filler** | IBCS *Condense*; Minto (MECE grouping) | Automatic duplicate-fact detection; KPI tiles may not repeat the table; style check limits bullets to 20 words. |
| **White space as structure** | Gestalt proximity; design-system spacing scales | Sparse quadrants "breathe" (spacing scales up to fill the box) instead of leaving a hole at the bottom. |

## Sources
- B. Minto, *The Pyramid Principle*, Pearson; think-cell, "Using the Pyramid Principle to build better PowerPoint presentations". https://www.think-cell.com/en/resources/content-hub/using-the-pyramid-principle-to-build-better-powerpoint-presentations
- IBCS Association, *International Business Communication Standards* (SUCCESS formula). https://www.ibcs.com/standards/
- E. Tufte, *The Visual Display of Quantitative Information*, 2nd ed., Graphics Press, 2001; lecture notes by J. Stasko (Georgia Tech). https://faculty.cc.gatech.edu/~stasko/7450/12/Notes/tufte.pdf
- Nielsen Norman Group, "F-Shaped Pattern of Reading on the Web". https://www.nngroup.com/articles/f-shaped-pattern-reading-web-content/
- W3C, *Understanding SC 1.4.3 Contrast (Minimum)* and *SC 1.4.11 Non-text Contrast*. https://www.w3.org/WAI/WCAG21/Understanding/contrast-minimum
- IBM Carbon Design System, *Data visualization: color palettes*. https://carbondesignsystem.com/data-visualization/color-palettes/
- W3C Design Tokens Community Group, *Design Tokens Format Module 2025.10*. https://www.w3.org/community/reports/design-tokens/CG-FINAL-format-20251028/
