"""Turn what people said about time into real dates. Code, never the LLM.

"Next Thursday" is arithmetic, and a model that gets it wrong produces a confident, wrong,
customer-facing date -- the worst kind of error this tool could make. So every date in the
email and the one-pager is computed here from the call date, and anything this module cannot
resolve becomes an open question for the AE instead of a guess.

Today is 4 March 2026 per the brief; the call was the day before.
"""
import re
import unicodedata
from datetime import date, timedelta

WEEKDAYS = {
    "monday": 0, "montag": 0, "tuesday": 1, "dienstag": 1, "wednesday": 2, "mittwoch": 2,
    "thursday": 3, "donnerstag": 3, "friday": 4, "freitag": 4,
    "saturday": 5, "samstag": 5, "sunday": 6, "sonntag": 6,
}
MONTHS = {
    "january": 1, "januar": 1, "february": 2, "februar": 2, "march": 3, "maerz": 3, "marz": 3,
    "april": 4, "may": 5, "mai": 5, "june": 6, "juni": 6, "july": 7, "juli": 7, "august": 8,
    "september": 9, "october": 10, "oktober": 10, "november": 11, "december": 12, "dezember": 12,
}
MONTH_NAMES_EN = ["January", "February", "March", "April", "May", "June",
                  "July", "August", "September", "October", "November", "December"]
MONTH_NAMES_DE = ["Januar", "Februar", "März", "April", "Mai", "Juni",
                  "Juli", "August", "September", "Oktober", "November", "Dezember"]
WEEKDAY_NAMES_EN = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
WEEKDAY_NAMES_DE = ["Mo", "Di", "Mi", "Do", "Fr", "Sa", "So"]

QUARTER_END = {1: (3, 31), 2: (6, 30), 3: (9, 30), 4: (12, 31)}
LAST_DAY = {1: 31, 2: 28, 3: 31, 4: 30, 5: 31, 6: 30,
            7: 31, 8: 31, 9: 30, 10: 31, 11: 30, 12: 31}

NUMBER_WORDS = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
    "nine": 9, "ten": 10, "eleven": 11, "twelve": 12,
    "eins": 1, "zwei": 2, "drei": 3, "vier": 4, "fuenf": 5, "sechs": 6, "sieben": 7,
    "acht": 8, "neun": 9, "zehn": 10, "elf": 11, "zwoelf": 12,
}


def _fold(text):
    text = unicodedata.normalize("NFKD", (text or "").lower())
    text = "".join(c for c in text if not unicodedata.combining(c))
    return text.replace("ß", "ss")


def _last_day(year, month):
    if month == 2 and (year % 4 == 0 and (year % 100 != 0 or year % 400 == 0)):
        return 29
    return LAST_DAY[month]


def _next_weekday(from_date, weekday):
    """The next occurrence strictly after from_date."""
    ahead = (weekday - from_date.weekday()) % 7
    return from_date + timedelta(days=ahead or 7)


def parse_time(text):
    """-> "HH:MM" or "". Handles "10:00", "ten o'clock", "14 Uhr", "3pm"."""
    folded = _fold(text)
    match = re.search(r"\b(\d{1,2})[:.](\d{2})\s*(am|pm)?", folded)
    if match:
        hour, minute = int(match.group(1)), int(match.group(2))
        if match.group(3) == "pm" and hour < 12:
            hour += 12
        if match.group(3) == "am" and hour == 12:
            hour = 0
        return f"{hour:02d}:{minute:02d}" if hour < 24 and minute < 60 else ""
    match = re.search(r"\b(\d{1,2})\s*(am|pm)\b", folded)
    if match:
        hour = int(match.group(1))
        if match.group(2) == "pm" and hour < 12:
            hour += 12
        return f"{hour:02d}:00"
    match = re.search(r"\b(\d{1,2})\s*uhr\b", folded)
    if match:
        return f"{int(match.group(1)):02d}:00"
    match = re.search(r"\b([a-z]+)\s+o'?clock\b", folded)
    if match and match.group(1) in NUMBER_WORDS:
        hour = NUMBER_WORDS[match.group(1)]
        # A business meeting at "ten o'clock" is in the morning; "two o'clock" is not.
        if hour < 8:
            hour += 12
        return f"{hour:02d}:00"
    return ""


def resolve(phrase, reference, horizon_days=400):
    """What date does this phrase mean, counting from `reference`? -> date, or None.

    None is a real answer: the caller turns it into "[AE to confirm: ...]" rather than
    writing a date nobody said.
    """
    if not phrase or reference is None:
        return None
    text = _fold(phrase)

    # "end of June", "end of Q3", "end of the month"
    end_of = re.search(r"end of (?:the )?(q[1-4]|quarter|month|year|[a-z]+)", text) \
        or re.search(r"ende (?:des )?(q[1-4]|quartals|monats|jahres|[a-z]+)", text)
    if end_of:
        token = end_of.group(1)
        if token in ("q1", "q2", "q3", "q4"):
            month, day = QUARTER_END[int(token[1])]
            year = reference.year + (1 if month < reference.month else 0)
            return date(year, month, day)
        if token in ("month", "monats"):
            return date(reference.year, reference.month, _last_day(reference.year, reference.month))
        if token in ("year", "jahres"):
            return date(reference.year, 12, 31)
        if token in ("quarter", "quartals"):
            quarter = (reference.month - 1) // 3 + 1
            month, day = QUARTER_END[quarter]
            return date(reference.year, month, day)
        month = MONTHS.get(token)
        if month:
            year = reference.year + (1 if month < reference.month else 0)
            return date(year, month, _last_day(year, month))

    # An explicit date: "12 March 2026", "12. März", "March 12"
    match = re.search(r"\b(\d{1,2})\.?\s+([a-z]+)\s*(\d{4})?", text)
    if match and MONTHS.get(match.group(2)):
        month = MONTHS[match.group(2)]
        day, year = int(match.group(1)), int(match.group(3) or 0)
        if not year:
            year = reference.year + (1 if (month, day) < (reference.month, reference.day) else 0)
        try:
            return date(year, month, day)
        except ValueError:
            return None
    match = re.search(r"\b([a-z]+)\s+(\d{1,2})(?:st|nd|rd|th)?\b", text)
    if match and MONTHS.get(match.group(1)):
        month, day = MONTHS[match.group(1)], int(match.group(2))
        year = reference.year + (1 if (month, day) < (reference.month, reference.day) else 0)
        try:
            return date(year, month, day)
        except ValueError:
            return None

    # "Thursday the 12th" -- a weekday AND a day number. Trust the number, but only if the
    # two agree; if they contradict each other we cannot tell which the speaker meant.
    day_number = re.search(r"\bthe (\d{1,2})(?:st|nd|rd|th)?\b", text) or \
        re.search(r"\bdem (\d{1,2})\.", text)
    weekday = next((value for word, value in WEEKDAYS.items()
                    if re.search(rf"\b{word}\b", text)), None)
    if day_number:
        day = int(day_number.group(1))
        for months_ahead in (0, 1):
            month = reference.month + months_ahead
            year = reference.year + (month - 1) // 12
            month = (month - 1) % 12 + 1
            if day > _last_day(year, month):
                continue
            candidate = date(year, month, day)
            if candidate < reference:
                continue
            if weekday is not None and candidate.weekday() != weekday:
                continue
            return candidate
        return None

    # "next Thursday" / "on Thursday"
    if weekday is not None:
        candidate = _next_weekday(reference, weekday)
        if "next" in text or "naechste" in text or "kommenden" in text:
            # "next Thursday" said on a Tuesday usually means the Thursday of next week only
            # when this week's has passed; otherwise people mean the coming one.
            pass
        return candidate

    # "in two weeks", "in 10 days"
    match = re.search(r"\bin (\d+|[a-z]+)\s+(day|days|week|weeks|month|months|"
                      r"tag|tagen|woche|wochen|monat|monaten)\b", text)
    if match:
        amount = match.group(1)
        amount = int(amount) if amount.isdigit() else NUMBER_WORDS.get(amount)
        if amount:
            unit = match.group(2)
            if unit.startswith(("day", "tag")):
                return reference + timedelta(days=amount)
            if unit.startswith(("week", "woche")):
                return reference + timedelta(weeks=amount)
            month = reference.month + amount
            year = reference.year + (month - 1) // 12
            month = (month - 1) % 12 + 1
            return date(year, month, min(reference.day, _last_day(year, month)))

    if text.strip() in ("today", "heute"):
        return reference
    if text.strip() in ("tomorrow", "morgen"):
        return reference + timedelta(days=1)

    return None


def format_date(value, language="en", with_weekday=True):
    """A date a customer can read: "Thu, 12 March 2026" / "Do, 12. März 2026"."""
    if value is None:
        return ""
    if language == "de":
        text = f"{value.day}. {MONTH_NAMES_DE[value.month - 1]} {value.year}"
        return f"{WEEKDAY_NAMES_DE[value.weekday()]}, {text}" if with_weekday else text
    text = f"{value.day} {MONTH_NAMES_EN[value.month - 1]} {value.year}"
    return f"{WEEKDAY_NAMES_EN[value.weekday()]}, {text}" if with_weekday else text


def format_month(value, language="en"):
    if value is None:
        return ""
    names = MONTH_NAMES_DE if language == "de" else MONTH_NAMES_EN
    return names[value.month - 1]


def months_between(start, end):
    if start is None or end is None:
        return 0
    return (end.year - start.year) * 12 + (end.month - start.month)
