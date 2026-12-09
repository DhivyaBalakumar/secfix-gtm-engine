"""Pure functions: messy value in -> clean value out.

No files, no API, no database, no clock: the same input always gives the same output. That is
why these are the easiest functions to test (tests/test_normalize.py) and the safest to reuse.

Everything here exists because of something actually in companies.csv: 20 spellings of
Germany, 9 shapes of employee count, 60 industry labels, websites that are LinkedIn pages or
email addresses, and names that differ only by legal suffix, case or umlaut.
"""
import re
import unicodedata

from gtm import config

# Typos seen in the Website column, kept as data so a colleague can add one without
# touching the logic.
_DOMAIN_TYPOS = {",": "."}

# German characters must become their ASCII spelling, not just lose their accent:
# "SüdBase" and "SuedBase" are the same company, so both must end up as "suedbase".
_TRANSLITERATE = {"ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss",
                  "Ä": "ae", "Ö": "oe", "Ü": "ue"}

# Legal forms, longest first so "GmbH & Co. KG" is removed as one unit rather than leaving
# a stray "& co." behind. Matched as whole words only.
_LEGAL_SUFFIXES = [
    r"gmbh\s*&\s*co\.?\s*kgaa", r"gmbh\s*&\s*co\.?\s*kg", r"ug\s*\(haftungsbeschraenkt\)",
    r"gmbh\s*&\s*co", r"ag\s*&\s*co\.?\s*kg", r"e\.?\s*k\.?", r"kgaa",
    r"gmbh", r"mbh", r"ag", r"se", r"ug", r"kg", r"ohg", r"gbr", r"ev",
    r"inc\.?", r"corp\.?", r"llc", r"ltd\.?", r"limited", r"plc",
    r"b\.?v\.?", r"n\.?v\.?", r"s\.?a\.?s\.?", r"s\.?a\.?", r"s\.?r\.?l\.?",
    r"sp\.?\s*z\s*o\.?\s*o\.?", r"oy", r"ab", r"a\/s", r"aps",
]
# Boundaries are lookarounds, not \b: a suffix can end in ")" or "." and \b cannot match
# after a non-word character, which would let the bare "ug" alternative win over
# "ug (haftungsbeschraenkt)" and leave the legal form in the key.
_SUFFIX_RE = re.compile(r"(?<!\w)(?:" + "|".join(_LEGAL_SUFFIXES) + r")(?!\w)", re.IGNORECASE)

# Unknown-value markers that appear in several columns.
_NULLISH = {"", "-", "--", "n/a", "na", "n.a.", "unknown", "unbekannt", "?", "none", "null", "tbd"}

# Fallback keywords for industry labels we have not seen before. The exact map in config.py
# handles every label present today; this stops a brand-new label from silently becoming
# "unknown" and losing a good company.
_INDUSTRY_KEYWORDS = (
    ("tech", ("software", "saas", "it-", "it ", "cyber", "security", "sicherheit", "fintech",
              "cloud", "data", "digital product", "informationstechnik", "edv")),
    ("tech_near", ("automot", "automobil", "fahrzeug", "maschin", "machinery", "manufactur",
                   "medizin", "medical", "medtech", "elektro", "electronic", "semiconductor",
                   "industrial", "produktion", "robotic")),
    ("not_fit", ("agentur", "agency", "advert", "marketing", "consult", "beratung", "retail",
                 "handel", "shop", "commerce", "bau", "construction", "bank", "insur",
                 "versicher", "klinik", "hospital", "health care", "pflege", "schul",
                 "education", "bildung", "logist", "transport", "spedition", "gastro",
                 "tourism", "immobilien", "real estate")),
)


def _transliterate(text):
    for character, replacement in _TRANSLITERATE.items():
        text = text.replace(character, replacement)
    # Strip any remaining accents (é, à, ç ...) without touching the letters.
    text = unicodedata.normalize("NFKD", text)
    return "".join(c for c in text if not unicodedata.combining(c))


def clean_domain(raw):
    """Website field -> bare lowercase domain, or "" if there is no usable domain.

    A "usable domain" is the company's own web address, because that is the only thing the
    DataNest lookup accepts. A LinkedIn page identifies the company but cannot be looked up,
    and returning "linkedin.com" would make 116 different companies look like one, so those
    return "" -- an honest "we have no domain for this row".
    """
    if not raw:
        return ""

    value = raw.strip().lower()
    if "linkedin.com" in value or "xing.com" in value:
        return ""

    # 126 rows have an email address in the Website column: the domain follows the "@".
    if "@" in value:
        value = value.split("@")[-1]

    for wrong, right in _DOMAIN_TYPOS.items():
        value = value.replace(wrong, right)

    for scheme in ("https://", "http://", "//"):
        if value.startswith(scheme):
            value = value[len(scheme):]
    if value.startswith("www."):
        value = value[4:]
    value = value.split("/")[0].split("?")[0].split(":")[0]

    value = value.strip().strip(".")
    value = re.sub(r"\.{2,}", ".", value)

    # A domain needs a host and a TLD, and nothing but domain characters.
    if "." not in value or not re.fullmatch(r"[a-z0-9.-]+\.[a-z]{2,}", value):
        return ""
    return value


def company_key(name):
    """Company name -> comparison key: no case, no umlauts, no legal form, no punctuation.

    Used ONLY to match rows that have no domain. The same key does NOT prove the same company:
    suedbase.cloud (Innsbruck) and suedbase.de (Germany) share this key and are two companies,
    which is why dedupe.py never merges two rows that both have domains.
    """
    if not name:
        return ""
    text = _transliterate(name.strip().lower())
    text = _SUFFIX_RE.sub(" ", text)
    return re.sub(r"[^a-z0-9]", "", text)


def clean_country(raw):
    """"Germany ", "GER", "Deutschland" -> "DE". Unknown or empty -> ""."""
    if not raw:
        return ""
    text = _transliterate(raw.strip().lower()).strip(".")
    text = re.sub(r"\s+", " ", text)
    if text in _NULLISH:
        return ""
    if text in config.COUNTRY_ALIASES:
        return config.COUNTRY_ALIASES[text]
    # Already an ISO code we simply do not have an alias for.
    if re.fullmatch(r"[a-z]{2}", text):
        return text.upper()
    return ""


def parse_employees(raw):
    """-> (low, high), or (None, None) when the row does not say.

    Keeping a range instead of forcing a single number matters: "11-50" overlaps the ICP's
    10-500 window and "1-10" only touches its edge, and score.py treats those differently.
    """
    if raw is None:
        return (None, None)
    text = _transliterate(str(raw).strip().lower())
    if text in _NULLISH:
        return (None, None)

    numbers = [int(n) for n in re.findall(r"\d+", text.replace(".", "").replace(",", ""))]
    if not numbers:
        return (None, None)
    if len(numbers) >= 2:
        return (min(numbers), max(numbers))
    return (numbers[0], numbers[0])


def map_industry(raw):
    """Industry label -> "tech" | "tech_near" | "not_fit" | "unknown" (per ICP.md).

    The exact map in config.py covers every label present in the data today. The keyword
    fallback is there so a new label next week degrades to a sensible guess instead of
    silently dropping a good company into "unknown".
    """
    if not raw:
        return "unknown"
    text = _transliterate(raw.strip().lower())
    text = re.sub(r"\s+", " ", text)
    if text in _NULLISH:
        return "unknown"
    if text in config.INDUSTRY_MAP:
        return config.INDUSTRY_MAP[text]
    for category, keywords in _INDUSTRY_KEYWORDS:
        if any(keyword in text for keyword in keywords):
            return category
    return "unknown"


def company_id(domain, name_key, country):
    """The stable identity used everywhere (master table, cache, assignments).

    The domain is the strong identity. Without one we fall back to name + country, which is
    weaker but stable across weeks -- and prefixed "name:" so nobody mistakes it for a domain.
    """
    if domain:
        return domain
    if name_key:
        return f"name:{name_key}|{country or '??'}"
    return ""


def normalize_row(row, source_index):
    """One raw CSV row -> one cleaned record. Keeps the original values for the audit trail."""
    name = (row.get("Company Name") or "").strip()
    website = (row.get("Website") or "").strip()
    domain = clean_domain(website)
    name_key = company_key(name)
    country = clean_country(row.get("Country"))
    low, high = parse_employees(row.get("Employees"))
    industry_raw = (row.get("Industry") or "").strip()

    return {
        "company_id": company_id(domain, name_key, country),
        "name": name,
        "name_key": name_key,
        "domain": domain,
        "country": country,
        "city": (row.get("City") or "").strip(),
        "employees_low": low,
        "employees_high": high,
        "industry_raw": industry_raw,
        "industry": map_industry(industry_raw),
        "crm_source": (row.get("Source") or "").strip(),
        "crm_note": (row.get("Notes") or "").strip(),
        "source_rows": [source_index],
        "raw_website": website,
        "flags": [],
    }
