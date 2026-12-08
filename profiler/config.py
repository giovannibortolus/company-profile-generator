"""Central configuration. Everything that changes between runs lives here."""
import os
from pathlib import Path

ROOT = Path(os.environ.get("PROFILER_ROOT", Path(__file__).resolve().parents[1]))
DATA = ROOT / "data"
CACHE = DATA / "cache"            # downloaded documents, market data, LLM replies
OUTPUTS = ROOT / "outputs"
for p in (DATA, CACHE, OUTPUTS):
    p.mkdir(parents=True, exist_ok=True)

# SEC fair-access policy: identify yourself with a name and an email
SEC_IDENTITY = os.environ.get("SEC_IDENTITY", "Giovanni Bortolus IE Business School research@example.com")

# LLM settings. MODE: "live" calls the API and caches every reply;
# "replay" only reads cached replies (reproducible without an API key).
LLM_MODE = os.environ.get("LLM_MODE", "live")
LLM_PROVIDER = os.environ.get("LLM_PROVIDER", "gemini")          # "gemini" | "anthropic"
GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-3.5-flash")
ANTHROPIC_MODEL = os.environ.get("ANTHROPIC_MODEL", "claude-sonnet-5-5")
TEMPERATURE = 0.0
MAX_TOOL_CALLS = int(os.environ.get("MAX_TOOL_CALLS", "30"))

# Document paging for the agent
PAGE_CHARS = 6000

# Safety-net thresholds (see docs/profile_spec.md, Section 4)
MAJOR_CUSTOMER_PCT = 10.0     # ASC 280-10-50-42
FOREIGN_REVENUE_PCT = 20.0    # design choice
LEVERAGE_FLAG_X = 3.0         # design choice
SUCCESSION_AGE = 65           # design choice
