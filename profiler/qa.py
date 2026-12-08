"""Layout QA: renders the page in a headless browser and measures each quadrant.

  * overflow: content taller than the quadrant (would be cut on the slide);
  * fill: share of the quadrant height actually used by content (empty space looks unprofessional).
The result is turned into feedback for the agent ("Q3 is 55% full: add a component or bullets").
Optional: if Playwright/Chrome is not available the check is skipped.
"""
import os
import tempfile

MIN_FILL = 0.60   # below this even 'breathing' spacing leaves the quadrant looking empty

_JS = """() => [...document.querySelectorAll('.qb')].map((qb, i) => {
  const top = qb.getBoundingClientRect().top;
  let bottom = top;
  for (const ch of qb.children) { if (ch.classList.contains('why')) continue;
    bottom = Math.max(bottom, ch.getBoundingClientRect().bottom); }
  const raw = parseFloat(qb.dataset.rawOverflow || '0');
  return {quadrant: i + 1, overflow_px: Math.max(raw, qb.scrollHeight - qb.clientHeight),
          shrink: parseFloat(qb.style.zoom || '1'),
          fill: Math.min(1, (bottom - top) / qb.clientHeight),
          natural_fill: parseFloat(qb.dataset.naturalFill || '0')};
})"""


def _chrome():
    for p in ("/usr/bin/google-chrome", "/usr/bin/chromium", "/usr/bin/chromium-browser"):
        if os.path.exists(p):
            return p
    return None


def measure(html_text, screenshot=None):
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        return None
    with tempfile.NamedTemporaryFile("w", suffix=".html", delete=False) as f:
        f.write(html_text)
        path = f.name
    with sync_playwright() as p:
        exe = _chrome()
        browser = p.chromium.launch(executable_path=exe) if exe else p.chromium.launch()
        page = browser.new_page(viewport={"width": 1600, "height": 900})
        page.goto("file://" + path)
        page.wait_for_timeout(300)
        res = page.evaluate(_JS)
        if screenshot:
            page.screenshot(path=str(screenshot))
        browser.close()
    os.unlink(path)
    return res


def feedback(metrics):
    if not metrics:
        return None
    msgs = []
    names = {1: "Q1 (business overview)", 2: "Q2 (key financials)", 3: "Q3", 4: "Q4"}
    for q in metrics:
        if q["overflow_px"] > 4:
            msgs.append(f"{names[q['quadrant']]} overflows by {q['overflow_px']}px: shorten bullets or remove the least "
                        f"important element.")
        elif q["quadrant"] != 2 and q["natural_fill"] < MIN_FILL:
            msgs.append(f"{names[q['quadrant']]} uses only {q['natural_fill']:.0%} of its space. If the filings contain more "
                        f"relevant facts for this topic, add them (a visual component or 1-3 sourced bullets); otherwise "
                        f"leave it, spacing will be adjusted automatically.")
    return msgs
