"""Read what a transcript states about itself: date, who was there, which language.

Deterministic code, not the LLM. The meeting recorder writes a structured header, the call
date decides every relative date in the email, and the attendee list decides who the email is
addressed to. Those three must not vary between runs, so none of them is left to a model.

Anything the header does not state is left empty and the extractor fills it in -- it is never
guessed here.
"""
import re
import unicodedata
from datetime import date

MONTHS = {
    "january": 1, "februar": 2, "february": 2, "march": 3, "april": 4, "may": 5, "june": 6,
    "july": 7, "august": 8, "september": 9, "october": 10, "november": 11, "december": 12,
    "januar": 1, "maerz": 3, "marz": 3, "mai": 5, "juni": 6, "juli": 7, "oktober": 10,
    "dezember": 12,
}

# Words that only one of the two languages uses often enough to be a signal.
GERMAN_MARKERS = (" und ", " wir ", " ist ", " nicht ", " auch ", " haben ", " sie ",
                  " mit ", " das ", " für ", " über ", " bei ", " noch ", " sehr ")
ENGLISH_MARKERS = (" the ", " and ", " we ", " is ", " not ", " also ", " have ", " you ",
                   " with ", " that ", " for ", " about ", " at ", " still ", " very ")

_NAME = r"[A-ZÄÖÜ][\wÄÖÜäöüß.\-']*(?:\s+[A-ZÄÖÜ][\wÄÖÜäöüß.\-']*)*"


def _fold(text):
    text = unicodedata.normalize("NFKD", text.lower())
    return "".join(c for c in text if not unicodedata.combining(c))


def detect_language(text):
    """-> "de" or "en". The header wins; otherwise we count marker words.

    followup_brief.md: "Same language as the call." Getting this wrong is the most visible
    possible error, so it is decided by counting, not by a model's opinion.
    """
    header = re.search(r"held in (english|german|deutsch|englisch)", text, re.IGNORECASE)
    if header:
        return "en" if header.group(1).lower().startswith("eng") else "de"

    padded = " " + _fold(re.sub(r"\s+", " ", text)) + " "
    german = sum(padded.count(_fold(w)) for w in GERMAN_MARKERS)
    english = sum(padded.count(_fold(w)) for w in ENGLISH_MARKERS)
    return "de" if german > english else "en"


def parse_date(text):
    """-> a date from the header, or None. Handles "3 March 2026" and "3. März 2026"."""
    match = re.search(r"(\d{1,2})\.?\s+([A-Za-zÄÖÜäöüß]+)\s+(\d{4})", text)
    if match:
        month = MONTHS.get(_fold(match.group(2)))
        if month:
            try:
                return date(int(match.group(3)), month, int(match.group(1)))
            except ValueError:
                return None
    match = re.search(r"(\d{4})-(\d{2})-(\d{2})", text)
    if match:
        try:
            return date(*(int(g) for g in match.groups()))
        except ValueError:
            return None
    return None


def _people(line):
    """"Dr. Jana Kessler (CTO), Tobias Wendt (Head of IT)" -> [{name, title, first_name}]."""
    people = []
    for chunk in re.split(r",(?![^(]*\))", line):
        chunk = chunk.strip(" .;")
        if not chunk:
            continue
        match = re.match(rf"({_NAME})\s*(?:\(([^)]*)\))?$", chunk)
        if not match:
            continue
        name = re.sub(r"^(Dr|Prof|Herr|Frau|Mr|Ms|Mrs)\.?\s+", "", match.group(1)).strip()
        if not name:
            continue
        parts = name.split()
        people.append({"name": name, "first_name": parts[0],
                       "last_name": parts[-1] if len(parts) > 1 else "",
                       "title": (match.group(2) or "").strip()})
    return people


def _shares_first_word(label, company_name):
    """"Brandtwerk" labels "Brandtwerk Software GmbH". The recorder abbreviates to the first
    word, so comparing whole strings would miss every attendee line."""
    label_words = _fold(label).split()
    company_words = _fold(company_name).split()
    return bool(label_words) and bool(company_words) and label_words[0] == company_words[0]


def parse(text):
    """-> what the transcript says about itself. Missing pieces stay empty, never invented."""
    header = text.split("---", 1)[0]
    # Strip markdown emphasis everywhere, not just at the ends: the recorder writes
    # "- **Secfix:** Lena Vogt", and a stray "**" in the middle breaks every name pattern.
    lines = [re.sub(r"[*_`]+", " ", line).strip("- #").strip()
             for line in header.splitlines() if line.strip()]
    lines = [re.sub(r"\s{2,}", " ", line) for line in lines if line]

    result = {
        "language": detect_language(text),
        "call_date": None, "company_name": "", "ae": {}, "attendees": [],
        "title": lines[0] if lines else "",
    }

    title = re.search(r"[×✕]\s*(.+)$", result["title"])
    if title:
        result["company_name"] = title.group(1).strip()

    for line in lines:
        label, _, value = line.partition(":")
        label, value = label.strip().lower(), value.strip()
        if not value:
            continue
        if label.startswith(("date", "datum")):
            result["call_date"] = parse_date(value)
        elif label == "secfix":
            people = _people(value)
            if people:
                result["ae"] = people[0]
        elif result["company_name"] and _shares_first_word(label, result["company_name"]):
            result["attendees"] = _people(value)

    # Fall back to any labelled line that is not one of the known ones.
    if not result["attendees"]:
        for line in lines:
            label, _, value = line.partition(":")
            if (value.strip() and label.strip().lower()
                    not in ("date", "datum", "secfix", "booked by", "gebucht von")
                    and "(" in value):
                result["attendees"] = _people(value.strip())
                break

    if result["call_date"] is None:
        result["call_date"] = parse_date(header)
    return result


def contains(transcript, quote):
    """Is this quote really in the transcript? Whitespace, case and quote marks are ignored;
    the words are not. This is the check that makes "nothing is invented" mechanical."""
    if not quote or not quote.strip():
        return False
    def norm(text):
        text = _fold(text)
        text = text.replace("’", "'").replace("‘", "'")
        text = text.replace("“", '"').replace("”", '"')
        text = re.sub(r"[^a-z0-9]+", " ", text)
        return " ".join(text.split())
    return norm(quote) in norm(transcript)
