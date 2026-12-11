"""The fact list: the only thing the writer is allowed to know.

This is the mechanism behind "Only facts from the call or from our data. Never invent
anything." A fact is usable only if it carries a quote that code can find in the transcript,
word for word. Anything else is dropped and logged.

The composer never sees the transcript -- only this list. So the budget, the competitor's
price and the opinion of CertiFlow cannot reach the customer by accident: they are removed
one step earlier, and there is no path from the transcript to the email that skips this file.
"""
import re

from gtm import config
from gtm.common.log import LOG
from gtm.task2.transcript import contains

# What the extractor is asked to look for. Each kind has a job in the output.
FACT_KINDS = (
    "company_profile",   # what they build, where, how big
    "current_state",     # where their compliance stands today
    "trigger",           # why this is happening now
    "deadline",          # the date they are working towards
    "framework",         # ISO 27001 / TISAX AL2 / SOC 2
    "pain",              # what hurts today
    "tools",             # their stack, which decides the integration steps
    "next_step",         # what was agreed, with when
    "promise",           # what the AE said they would send or check
    "open_question",     # what the AE could not answer on the call
    "internal",          # heard, but never for the customer's eyes
)

# followup_brief.md: "Nothing internal in customer-facing text: their budget, their revenue
# numbers, what they think of competitors, our internal notes." The model is told this too,
# but a model's judgement is not a control, so every fact is checked here as well.
_INTERNAL_PATTERNS = [
    re.compile(p, re.IGNORECASE) for p in (
        r"\bbudget\b", r"\brevenue\b", r"\bturnover\b", r"\bumsatz\b",
        r"\ba third of\b", r"\bein drittel\b",
        r"\b(forty[- ]five|45)[ ]?(thousand|k\b|000)", r"\b\d[\d.,]*\s*(euro|eur|€|\$|usd)\b",
        r"\bquote(d)? (from|by|at)\b", r"\bangebot\b", r"\bpreisangebot\b",
        r"\bconsultanc(y|ies)\b", r"\bberatungshaus\b",
        r"\bcompetitor\b", r"\bwettbewerber\b", r"\bcertiflow\b", r"\bkomplio\b",
        r"\bauditpilot\b", r"\btrustbase\b", r"\bisms cloud\b", r"\bsecuready\b",
        r"\bcheaper\b", r"\bmore expensive\b", r"\bguenstiger\b", r"\bteurer\b",
        r"\breference point\b",
    )
]


def looks_internal(text):
    """-> the pattern that matched, or None. Used on facts AND on the finished draft."""
    if not text:
        return None
    for pattern in _INTERNAL_PATTERNS:
        match = pattern.search(text)
        if match:
            return match.group(0)
    return None


_PRICE_WORDS = re.compile(
    r"\b(price|prices|pricing|preis|preise|preisspanne|kosten|cost|costs)\b", re.IGNORECASE)
_AMOUNT_WORDS = re.compile(
    r"\b(thousand|tausend|euros?|eur|usd|dollars?)\b|[\u20ac$]", re.IGNORECASE)


def _is_price_promise(kind, value, quote):
    # "I'll include a price range in the follow-up" is something the AE promised and must
    # keep; the brief wants it marked [AE to confirm: ...]. An actual amount is different
    # and stays internal: any digit or money word means this is not just a promise.
    if kind not in ("promise", "open_question"):
        return False
    text = f"{value} {quote}"
    return bool(_PRICE_WORDS.search(text)) and not re.search(r"\d", text) \
        and not _AMOUNT_WORDS.search(text)


def verify(raw_facts, transcript_text):
    """Check what the model claims against the transcript. -> (usable, rejected).

    A fact survives only if:
      1. it has a quote,
      2. that quote really appears in the transcript, and
      3. neither the model nor our own detector thinks it is internal.
    """
    usable, rejected = [], []

    for index, fact in enumerate(raw_facts or []):
        if not isinstance(fact, dict):
            rejected.append({"fact": fact, "reason": "not an object"})
            continue

        kind = (fact.get("kind") or "").strip()
        value = (fact.get("value") or "").strip()
        quote = (fact.get("quote") or "").strip()
        record = {"id": f"f{index + 1}", "kind": kind, "value": value, "quote": quote}

        if kind not in FACT_KINDS:
            rejected.append({**record, "reason": f"unknown kind {kind!r}"})
            continue
        if not value:
            rejected.append({**record, "reason": "empty value"})
            continue
        if not quote:
            rejected.append({**record, "reason": "no quote: unverifiable, so unusable"})
            continue
        if not contains(transcript_text, quote):
            # The single most important rejection: the model produced a quote that is not in
            # the transcript, which means the fact was imagined.
            rejected.append({**record, "reason": "quote is not in the transcript"})
            continue

        if kind == "internal":
            rejected.append({**record, "reason": "marked internal by the extractor"})
            continue
        model_says_public = fact.get("customer_facing", True)
        if not model_says_public:
            if _is_price_promise(kind, value, quote):
                LOG.info("kept a price promise the extractor marked internal: %s", value[:70])
            else:
                rejected.append({**record, "reason": "extractor marked it not customer-facing"})
                continue
        hit = looks_internal(value) or looks_internal(quote)
        if hit:
            rejected.append({**record, "reason": f"internal topic in the text ({hit!r})"})
            continue

        record["unsupported_numbers"] = _unsupported_numbers(value, quote)
        usable.append(record)

    LOG.info("facts: %s usable, %s rejected", len(usable), len(rejected))
    for item in rejected:
        LOG.debug("rejected fact (%s): %s", item.get("reason"), item.get("value", "")[:80])
    return usable, rejected


def _unsupported_numbers(value, quote):
    """Numbers the fact claims that its own quote does not contain."""
    return sorted(_numbers(value) - _numbers(quote))


def by_kind(facts, kind):
    return [f for f in facts if f["kind"] == kind]


def allowed_numbers(facts, company=None):
    """Every number the draft is allowed to contain.

    If a number appears in the email that is in neither a verified fact nor our own company
    record, the model invented it -- the cheapest possible test for a hallucinated figure.
    """
    allowed = set()
    for fact in facts:
        allowed.update(_numbers(fact["value"]))
        allowed.update(_numbers(fact["quote"]))
    for key in ("employees_low", "employees_high", "founded_year"):
        value = (company or {}).get(key)
        if value is not None:
            allowed.add(str(value))
    return allowed


def _numbers(text):
    return set(re.findall(r"\d+", text or ""))


def summarise(facts):
    """A compact view of the fact list, for the prompt and for the AE's review screen."""
    grouped = {}
    for fact in facts:
        grouped.setdefault(fact["kind"], []).append(fact["value"])
    return grouped
