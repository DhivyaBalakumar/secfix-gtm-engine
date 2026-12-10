"""Every Secfix-specific setting in ONE place.

Why: the brief says a colleague must run and maintain this without me. When Secfix hires a
4th BDR or widens the ICP, they change a line here, not code. Nothing below is invented:
the numbers come from the challenge brief, the categories from ICP.md and personas.md,
and the vendor's own labels from the DataNest API responses.
"""
import os
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _load_dotenv(path=None):
    """Read .env into the environment without a dependency.

    Values already set in the real environment win, so CI and the tests can override the file.
    The brief requires "no secrets in the repo", so .env is git-ignored and only .env.example
    is committed.
    """
    path = Path(path or ROOT / ".env")
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


_load_dotenv()

# The brief: "For Task 2, assume that today is 4 March 2026 (the day after the call)."
# Task 1 uses the same date so both tasks agree on "the last 12 months".
TODAY = date(2026, 3, 4)

# --- BDR capacity (brief: "3 BDRs ... about 25 new accounts per day ... 4 days a week") ---
BDRS = 3
ACCOUNTS_PER_BDR_PER_DAY = 25
DAYS_PER_WEEK = 4
WEEKLY_CAPACITY = BDRS * ACCOUNTS_PER_BDR_PER_DAY * DAYS_PER_WEEK  # 300

# --- ICP.md ---
DACH = ("DE", "AT", "CH")
MIN_EMPLOYEES = 10
MAX_EMPLOYEES = 500
SWEET_SPOT = (20, 250)          # our choice: the middle of the ICP range, see README
FUNDING_RECENT_MONTHS = 12      # ICP.md: "Raised funding in the last 12 months"
CONTACTS_PER_COMPANY = 3        # personas.md: "1-3 good contacts per company are enough"

# How many companies above the weekly capacity to try for contacts. An account with nobody
# to reach is useless to a BDR, so we need replacements -- but each attempt costs API calls.
CONTACT_SEARCH_BUFFER = 1.35

# --- Country names -> ISO code (every spelling actually present in companies.csv) ---
COUNTRY_ALIASES = {
    "de": "DE", "ger": "DE", "deu": "DE", "germany": "DE", "deutschland": "DE",
    "at": "AT", "aut": "AT", "austria": "AT", "osterreich": "AT", "oesterreich": "AT",
    "ch": "CH", "che": "CH", "switzerland": "CH", "schweiz": "CH", "suisse": "CH",
    "svizzera": "CH",
    "nl": "NL", "netherlands": "NL", "niederlande": "NL",
    "fr": "FR", "france": "FR", "frankreich": "FR",
    "uk": "GB", "gb": "GB", "united kingdom": "GB", "england": "GB",
    "pl": "PL", "poland": "PL", "polen": "PL",
    "us": "US", "usa": "US", "united states": "US",
}

# --- Industry label -> category. ICP.md defines three buckets; these are OUR assignments
# of every label that appears, in companies.csv (German and English, 60 variants) and in the
# DataNest responses (16 clean labels). The debatable ones are listed in the README.
INDUSTRY_CATEGORIES = {
    # tech: ICP "software, SaaS, IT services, cybersecurity, fintech"
    "tech": [
        "software", "saas", "it/software", "computer software", "softwareentwicklung",
        "software development", "software / saas", "it", "it services", "it-dienstleistungen",
        "it services & consulting", "it consulting", "systemhaus", "information technology & services",
        "cyber security", "cybersecurity", "it-sicherheit", "computer & network security",
        "fintech", "fintech / software", "financial software", "cloud", "data analytics",
        "automotive software",   # software company serving automotive: tech by what they build

    ],
    # tech_near: ICP "automotive suppliers, machinery and manufacturing, medical devices, electronics"
    "tech_near": [
        "automotive", "automobilzulieferer", "automotive supplier",
        "fahrzeugbau", "machinery", "maschinenbau", "machinery & manufacturing",
        "manufacturing", "industrial automation", "industrieautomation",
        "medical devices", "medizintechnik", "medtech",
        "electronics", "elektrotechnik", "semiconductors", "electronics & semiconductors",
    ],
    # not_fit: ICP "construction, retail, agencies, consulting firms, hospitals, banks and
    # insurance, education". Logistics is not in the ICP at all -> treated as not a fit.
    "not_fit": [
        "bau", "bauwesen", "construction",
        "retail", "einzelhandel", "e-commerce", "online shop", "retail & e-commerce",
        "digitalagentur", "werbeagentur", "marketing", "marketing & advertising",
        "marketing & werbung", "advertising",
        "consulting", "unternehmensberatung", "management consulting",
        "hospital & health care", "krankenhaus", "healthcare provider", "pflege",
        "banking", "banking & insurance", "financial services", "versicherung",
        "education", "bildung", "hochschule",
        "logistics", "logistik", "transport",
    ],
}
# flattened at import: label -> category
INDUSTRY_MAP = {
    label: category
    for category, labels in INDUSTRY_CATEGORIES.items()
    for label in labels
}

# --- Certifications (exact spellings, per followup_brief.md "Write framework names exactly") ---
CERT_ISO = "ISO 27001"
CERT_TISAX = "TISAX"

# Words in an open role that mean "hiring for security" (ICP signal). German and English.
SECURITY_ROLE_WORDS = (
    "security", "sicherheit", "ciso", "informationssicherheit", "compliance", "isms",
)

# --- personas.md: the ladder, best first. Lower rank number = better contact. ---
# Matched as lowercase substrings against the job title, so "Co-Founder & CTO" matches "cto".
PERSONAS_SMALL = [          # "up to ~100 employees: CEO / Founder / MD, then CTO, then Head of IT"
    (1, "owner",    ("geschäftsführer", "geschaftsfuhrer", "geschäftsführerin", "managing director",
                     "ceo", "founder", "inhaber", "vorstand")),
    (2, "cto",      ("cto", "chief technology officer", "chief technical officer",
                     "vp engineering", "head of engineering", "technischer leiter")),
    (3, "head_it",  ("head of it", "it-leiter", "leiter it", "it manager", "it leiter",
                     "teamlead it", "head of infrastructure", "it-administration")),
    (4, "security", ("ciso", "informationssicherheitsbeauftragter", "information security",
                     "security officer", "security manager", "security engineer")),
]
PERSONAS_LARGE = [          # "larger: CISO / ISO, Head of IT, CTO, Head of Quality or Compliance"
    (1, "security", ("ciso", "informationssicherheitsbeauftragter", "information security",
                     "security officer", "security manager", "security engineer")),
    (2, "head_it",  ("head of it", "it-leiter", "leiter it", "it manager", "it leiter",
                     "teamlead it", "head of infrastructure", "it-administration")),
    (3, "cto",      ("cto", "chief technology officer", "chief technical officer",
                     "vp engineering", "head of engineering", "technischer leiter")),
    (4, "quality",  ("head of quality", "quality & compliance", "compliance manager",
                     "qualitätsmanager", "qualitatsmanager", "quality manager",
                     "head of compliance")),
    (5, "owner",    ("geschäftsführer", "geschaftsfuhrer", "managing director", "ceo",
                     "founder", "vorstand")),
]
PERSONA_SIZE_SPLIT = 100    # personas.md: "smaller companies (up to ~100 employees)"

# personas.md: "Not useful: assistants, working students, interns, sales, marketing, HR,
# and people who no longer work at the company."
TITLE_BLOCKLIST = (
    "assistant", "assistenz", "praktikant", "intern", "working student", "werkstudent",
    "sales", "vertrieb", "account executive", "account manager", "marketing",
    "hr ", "hr manager", "human resources", "personal", "recruiter", "recruiting",
    "office manager", "customer success", "support agent", "buchhaltung",
)

# Vendor email_status, best first. personas.md implies usable contacts; "invalid" never is.
EMAIL_STATUS_RANK = {"verified": 0, "catch_all": 1, "unknown": 2}
EMAIL_STATUS_UNUSABLE = ("invalid",)

# --- Scoring weights (OUR choice; the README defends them) ---
WEIGHTS = {
    "industry_tech": 30,
    "industry_tech_near": 25,
    "industry_unknown": 12,
    "size_sweet_spot": 25,
    "size_in_range": 18,
    "size_unknown": 10,
    "signal_funding": 15,
    "signal_security_hiring": 12,
    "signal_automotive_no_tisax": 15,
    "penalty_has_iso": -25,
    "penalty_has_tisax": -10,
    "note_hot_lead": 4,
    "note_not_interested": -8,
    "note_maybe_iso": -6,
    "enriched_bonus": 5,
}

# --- DataNest API (README: 5 req/s, 10,000/day, Bearer key starting dn_test_) ---
API_BASE_URL = os.environ.get("DATANEST_BASE_URL", "http://127.0.0.1:8000")
API_KEY = os.environ.get("DATANEST_API_KEY", "")
API_RATE_PER_SECOND = 5
API_DAILY_QUOTA = 10_000
API_MAX_RETRIES = 4            # for 429 rate_limited / 503 / timeouts
API_BACKOFF_BASE = 0.5         # seconds: 0.5, 1, 2, 4 (+ jitter)
API_TIMEOUT = 20

STATE_DB = ROOT / "data" / "state" / "gtm.sqlite"

# --- Task 2: the follow-up tool ---
LLM_PROVIDER = os.environ.get("LLM_PROVIDER", "anthropic").strip().lower()
ANTHROPIC_API_KEY = os.environ.get("ANTHROPIC_API_KEY", "")
ANTHROPIC_MODEL = os.environ.get("ANTHROPIC_MODEL", "claude-sonnet-5-5")
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "")
GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-3.5-flash-lite")
LLM_MAX_TOKENS = 4000
LLM_MAX_RETRIES = 3
LLM_BACKOFF_BASE = 1.0
LLM_TIMEOUT = 90

AE_FALLBACK_EMAIL = os.environ.get("AE_EMAIL", "hello@secfix.example")
EMAIL_MAX_WORDS = 150              # followup_brief.md: "Max. 150 words"
ONEPAGER_STEPS = 3                 # "3 steps, tailored to what we heard"
AE_CONFIRM_PREFIX = "AE to confirm"

# followup_brief.md: "Write framework names exactly". Anything the model writes that looks
# like one of these but is spelled differently is a check failure, not a style preference.
FRAMEWORK_NAMES = ("ISO 27001", "TISAX AL2", "TISAX AL3", "TISAX", "SOC 2", "NIS2", "GDPR")
FRAMEWORK_MISSPELLINGS = {
    "iso27001": "ISO 27001", "iso 27 001": "ISO 27001", "iso-27001": "ISO 27001",
    "soc2": "SOC 2", "soc-2": "SOC 2", "tisax al 2": "TISAX AL2",
    "tisax level 2": "TISAX AL2", "tisax assessment level 2": "TISAX AL2",
}

# followup_brief.md: "Nothing internal in customer-facing text: their budget, their revenue
# numbers, what they think of competitors, our internal notes." These are matched against the
# generated text; a hit blocks the draft rather than merely warning.
INTERNAL_TOPIC_WORDS = (
    "budget", "revenue", "turnover", "umsatz", "quote from", "quoted", "angebot",
    "competitor", "wettbewerber", "consultancy", "beratungshaus",
)
INTERNAL_TOPIC_PHRASES = (
    "a third of", "ein drittel", "budget approved", "budget freigegeben",
    "reference point", "cheaper than", "more expensive than", "guenstiger als",
)
