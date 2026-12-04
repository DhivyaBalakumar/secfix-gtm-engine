"""Automated checks on what the AI wrote, before any human sees it.

The brief asks for exactly this: "Automated checks on what the AI writes, and a review step
where the AE approves before anything is sent." The review step is the Streamlit app; these
are the checks.

Two kinds, and the difference matters:
  BLOCKING  the draft must not be shown as ready. Invented numbers, internal information,
            the wrong language, unfilled placeholders.
  WARNING   the AE should look, but the draft is usable. Slightly long, a missing section.

Each problem is phrased so it can be handed straight back to the model as a retry
instruction -- the same words that tell a human what is wrong tell the model what to fix.
"""
import re

from gtm import config
from gtm.task2 import facts as facts_mod
from gtm.task2.transcript import detect_language

BLOCKING, WARNING = "blocking", "warning"

PLACEHOLDER_PATTERNS = [
    re.compile(p, re.IGNORECASE) for p in (
        r"\[(?!AE to confirm)[^\]]*\]",      # [Company], [insert X] -- but not [AE to confirm: ...]
        r"\{[^}]*\}",                        # {name}
        r"\bTODO\b", r"\bTBD\b", r"\bXXX+\b", r"\blorem ipsum\b",
        r"<[a-z_ ]+>",                       # <company>
    )
]

# Buzzwords the brief rules out: "Friendly, direct, no buzzwords, no exaggeration."
BUZZWORDS = ("synergy", "synergies", "leverage", "best-in-class", "world-class", "cutting-edge",
             "game-changer", "revolutionary", "seamlessly", "paradigm", "holistic",
             "state-of-the-art", "turnkey", "ganzheitlich", "revolutionär", "weltklasse")


def problem(level, code, message):
    return {"level": level, "code": code, "message": message}


def check_email(email, context):
    """-> list of problems with the email."""
    problems = []
    subject = (email or {}).get("subject", "") or ""
    body = (email or {}).get("body", "") or ""
    text = f"{subject}\n{body}"

    if not subject.strip():
        problems.append(problem(BLOCKING, "no_subject", "The email has no subject line."))
    if not body.strip():
        problems.append(problem(BLOCKING, "no_body", "The email has no body."))
        return problems

    words = len(re.findall(r"\S+", body))
    if words > config.EMAIL_MAX_WORDS:
        problems.append(problem(
            BLOCKING, "too_long",
            f"The email body is {words} words; the brief allows "
            f"{config.EMAIL_MAX_WORDS}. Cut it down."))

    # followup_brief.md: "From the AE to everyone who was on the call."
    for person in context.get("attendees", []):
        if person.get("first_name") and person["first_name"].lower() not in body.lower():
            problems.append(problem(
                BLOCKING, "missing_recipient",
                f"{person['first_name']} was on the call but is not addressed in the email."))

    ae_name = (context.get("ae") or {}).get("first_name", "")
    if ae_name and ae_name.lower() not in body.lower():
        problems.append(problem(
            BLOCKING, "missing_signoff",
            f"The email must be signed off by the AE ({ae_name})."))

    language = context.get("language", "en")
    if words >= 25 and detect_language(body) != language:
        problems.append(problem(
            BLOCKING, "wrong_language",
            f"The call was in {'German' if language == 'de' else 'English'}; "
            f"the email must be in the same language."))

    problems += _shared_checks(text, context, "email")
    return problems


def check_onepager(onepager, context):
    """-> list of problems with the one-pager content."""
    problems = []
    onepager = onepager or {}

    required = ("framework", "deadline", "situation", "why_now")
    for field in required:
        if not str(onepager.get(field, "")).strip():
            problems.append(problem(BLOCKING, f"no_{field}",
                                    f"The one-pager has no {field.replace('_', ' ')}."))

    steps = onepager.get("steps") or []
    if len(steps) != config.ONEPAGER_STEPS:
        problems.append(problem(
            WARNING, "step_count",
            f"The brief asks for {config.ONEPAGER_STEPS} steps; there are {len(steps)}."))
    for index, step in enumerate(steps, 1):
        if not str(step.get("title", "")).strip() or not str(step.get("text", "")).strip():
            problems.append(problem(BLOCKING, "empty_step", f"Step {index} is incomplete."))

    if not (onepager.get("timeline") or []):
        problems.append(problem(WARNING, "no_timeline", "The one-pager has no timeline."))
    if not (onepager.get("next_steps") or []):
        problems.append(problem(BLOCKING, "no_next_steps", "The one-pager has no next steps."))

    text = _onepager_text(onepager)
    problems += _shared_checks(text, context, "one-pager")
    return problems


def _onepager_text(onepager):
    parts = [str(onepager.get(field, "")) for field in
             ("framework", "deadline", "situation", "why_now")]
    for step in onepager.get("steps") or []:
        parts += [str(step.get("title", "")), str(step.get("text", ""))]
    for row in (onepager.get("timeline") or []) + (onepager.get("next_steps") or []):
        parts += [str(row.get("when", "")), str(row.get("what", ""))]
    parts += [str(q) for q in onepager.get("open_questions") or []]
    return "\n".join(parts)


def _shared_checks(text, context, where):
    """The rules that apply to anything the customer will read."""
    problems = []

    hit = facts_mod.looks_internal(text)
    if hit:
        problems.append(problem(
            BLOCKING, "internal_leak",
            f"The {where} mentions {hit!r}. The brief forbids anything internal: their "
            f"budget, their revenue, prices, or their view of other vendors."))

    for pattern in PLACEHOLDER_PATTERNS:
        match = pattern.search(text)
        if match:
            problems.append(problem(
                BLOCKING, "placeholder",
                f"The {where} still contains the placeholder {match.group(0)!r}."))
            break

    invented = _invented_numbers(text, context.get("allowed_numbers", set()))
    if invented:
        problems.append(problem(
            BLOCKING, "invented_number",
            f"The {where} contains {', '.join(sorted(invented))}, which was not said on the "
            f"call and is not in our data. Remove it or use a number that was."))

    for wrong, right in config.FRAMEWORK_MISSPELLINGS.items():
        if re.search(rf"\b{re.escape(wrong)}\b", text, re.IGNORECASE):
            problems.append(problem(
                BLOCKING, "framework_spelling",
                f"The {where} writes {wrong!r}. The brief requires exactly {right!r}."))

    found = [word for word in BUZZWORDS if re.search(rf"\b{re.escape(word)}\b", text, re.I)]
    if found:
        problems.append(problem(
            WARNING, "buzzwords",
            f"The {where} uses {', '.join(found)}. The brief asks for no buzzwords."))

    for match in re.finditer(r"\[AE to confirm:?\s*\]", text, re.IGNORECASE):
        problems.append(problem(
            WARNING, "empty_open_question",
            f"The {where} has an empty '[{config.AE_CONFIRM_PREFIX}: ]' marker."))
        break
    return problems


# Numbers that are part of ordinary writing, not claims about the customer.
_SAFE_NUMBER_CONTEXT = re.compile(
    r"\b(20\d\d|[12]?\d(?:st|nd|rd|th)?\s+(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec))",
    re.IGNORECASE)


def _invented_numbers(text, allowed):
    """Any number in the draft that nobody said and we do not hold.

    Dates and times are supplied by our own date resolver, so the pipeline adds them to
    `allowed` before calling. What is left is the model making something up.
    """
    found = set(re.findall(r"\d+", text))
    return {n for n in found if n not in allowed and len(n) > 1}


def summarise(problems):
    """-> (blocking, warnings, ok). "ok" means nothing blocking."""
    blocking = [p for p in problems if p["level"] == BLOCKING]
    warnings = [p for p in problems if p["level"] == WARNING]
    return blocking, warnings, not blocking


def retry_instruction(problems):
    """Hand the exact problems back to the model. Same words a human would read."""
    lines = [f"- {p['message']}" for p in problems]
    return ("Your draft was rejected by our automated checks:\n" + "\n".join(lines) +
            "\n\nWrite it again, fixing every point. Use only the facts you were given.")
