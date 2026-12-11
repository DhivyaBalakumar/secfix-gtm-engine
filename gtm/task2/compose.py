"""Write the follow-up from the verified facts -- and from nothing else.

The composer is never given the transcript. It sees only the fact list that survived
verification, the company record from Task 1, and dates that code resolved. That is a
structural guarantee, not a promise in a prompt: the budget, the competitor's price and the
opinion of another vendor were removed one step earlier, so there is no path by which they
can reach the customer.

If the model fails twice, or there is no API key at all, `fallback()` builds a plain draft
from the same facts in pure Python. An AE always gets something usable.
"""
import json

from gtm import config
from gtm.common.llm import LLMError
from gtm.common.log import LOG
from gtm.task2 import checks as checks_mod
from gtm.task2 import dates as dates_mod

SYSTEM = (
    "You are an Account Executive at Secfix writing a follow-up after a first sales call. "
    "You write plainly and briefly. You use ONLY the facts you are given: you have not seen "
    "the call and you know nothing else about this company. You never invent a number, a "
    "date, a tool or a promise."
)

PROMPT = """Write the follow-up email and the one-pager content for this call.

LANGUAGE: {language_name}. Write everything in {language_name}.

WHO IT IS FROM: {ae_name} ({ae_title}), Secfix.
WHO IT IS TO: {recipients}.
COMPANY: {company_line}

VERIFIED FACTS FROM THE CALL - these are all you know:
{facts}

DATES, already worked out. Use these exact strings, do not compute your own:
{dates}

THINGS THE SELLER COULD NOT ANSWER. Each must appear as "[AE to confirm: <short topic>]",
never as an answer:
{open_items}

HOUSE STYLE - two follow-ups we sent after earlier calls:
{examples}

THE EMAIL
- Max {max_words} words in the body. Friendly, direct, no buzzwords, no exaggeration.
- Address everyone who was on the call by first name.
- Structure: thank you and one sentence on their situation; then 2-3 bullets of what we
  heard (their goals, deadline, pain); then the agreed next step with its date and time;
  then what you promised to send or check; then sign off with your first name.

THE ONE-PAGER
- "framework": the standard in scope, spelled exactly as in the facts.
- "deadline": short, as they said it (for example "end of June").
- "situation": company, location, employees, industry, what they build, where they stand
  today. One short paragraph.
- "why_now": the trigger and the deadline. One or two sentences.
- "steps": exactly 3, each with a short "title" and one sentence of "text", tailored to the
  tools, framework and team size in the facts. Step 3 is the Secfix compliance expert.
- "timeline": 3-5 milestones from now to the deadline. Use only these periods: {months}.
- "next_steps": who does what by when, using the dates above.
- "open_questions": one "[AE to confirm: ...]" line per item listed above.

RULES
- Never write a number that is not in the facts or the dates above.
- Never mention budget, revenue, amounts of money, quotes, or any other vendor. The one
  exception: an "[AE to confirm: price range]" marker, when a price item is listed above.
- Never promise anything that is not in the facts.

Return ONLY this JSON:
{{"email": {{"subject": "...", "body": "..."}},
  "onepager": {{"framework": "...", "deadline": "...", "situation": "...", "why_now": "...",
    "steps": [{{"title": "...", "text": "..."}}],
    "timeline": [{{"when": "...", "what": "..."}}],
    "next_steps": [{{"when": "...", "what": "..."}}],
    "open_questions": ["[AE to confirm: ...]"]}}}}"""


def _facts_block(facts):
    lines = []
    for fact in facts:
        lines.append(f"- [{fact['kind']}] {fact['value']}")
    return "\n".join(lines) if lines else "- (none)"


def _dates_block(resolved, language):
    lines = []
    for key, value in resolved.items():
        if value.get("text"):
            lines.append(f"- {key}: {value['text']}")
    lines.append(f"- today: {dates_mod.format_date(resolved['_today']['date'], language)}")
    return "\n".join(lines)


def timeline_months(start, end, language="en"):
    """The months the timeline may mention: from now to the deadline, and no further."""
    if start is None or end is None:
        return []
    months, cursor = [], start
    while (cursor.year, cursor.month) <= (end.year, end.month) and len(months) < 18:
        months.append(dates_mod.format_month(cursor, language))
        if cursor.month == 12:
            cursor = cursor.replace(year=cursor.year + 1, month=1)
        else:
            cursor = cursor.replace(month=cursor.month + 1)
    return months


def build_prompt(context):
    language = context["language"]
    return PROMPT.format(
        language_name="German" if language == "de" else "English",
        ae_name=context["ae"].get("name", "the AE"),
        ae_title=context["ae"].get("title", "Account Executive"),
        recipients=", ".join(f"{p['first_name']} {p.get('last_name', '')}".strip()
                             + (f" ({p['title']})" if p.get("title") else "")
                             for p in context["attendees"]) or "the people on the call",
        company_line=context["company_line"],
        facts=_facts_block(context["facts"]),
        dates=_dates_block(context["resolved_dates"], language),
        open_items="\n".join(f"- {item}" for item in context["open_items"]) or "- (none)",
        examples=context.get("examples", "(none)"),
        max_words=config.EMAIL_MAX_WORDS,
        months=", ".join(context["timeline_months"]) or "the months up to the deadline",
    )


def compose(context, client, max_attempts=2):
    """-> (draft, problems, attempts, note). Falls back rather than failing."""
    prompt = build_prompt(context)
    attempts, last_problems = 0, []

    while attempts < max_attempts:
        attempts += 1
        try:
            reply = client.complete_json(prompt, system=SYSTEM)
        except LLMError as error:
            LOG.warning("compose attempt %s failed: %s", attempts, error)
            if attempts < max_attempts and "usable JSON" in str(error):
                continue
            fb = _trim_to_limit(fallback(context))
            return fb, _check_draft(fb, context), attempts, f"used the template fallback: {error}"

        draft = {"email": reply.get("email") or {}, "onepager": reply.get("onepager") or {}}
        problems = (checks_mod.check_email(draft["email"], context)
                    + checks_mod.check_onepager(draft["onepager"], context))
        blocking, _, ok = checks_mod.summarise(problems)
        if ok:
            return draft, problems, attempts, ""

        last_problems = problems
        LOG.info("attempt %s rejected by %s blocking check(s): %s",
                 attempts, len(blocking), ", ".join(p["code"] for p in blocking))
        if attempts < max_attempts:
            # Hand the exact failures back. The same sentences a human would read.
            prompt = build_prompt(context) + "\n\n" + checks_mod.retry_instruction(blocking)

    draft = _trim_to_limit(fallback(context))
    return draft, _check_draft(draft, context), attempts, ("the model's draft failed the checks twice; "
                                            "showing the template version for review")


def _check_draft(draft, context):
    """The template draft gets exactly the checks a model draft gets."""
    return (checks_mod.check_email(draft["email"], context)
            + checks_mod.check_onepager(draft["onepager"], context))


def _trim_to_limit(draft):
    """The template fallback has to respect the same length limit as a model draft."""
    try:
        body = draft["email"]["body"]
    except (KeyError, TypeError):
        return draft
    lines = body.split("\n")
    while len(" ".join(lines).split()) > config.EMAIL_MAX_WORDS:
        bullets = [i for i, line in enumerate(lines) if line.startswith("- ")]
        if len(bullets) <= 1:
            break
        del lines[bullets[-1]]
    draft["email"]["body"] = "\n".join(lines)
    return draft


def fallback(context):
    """A plain draft built in Python from the same verified facts. No model involved.

    This is what an AE gets when the API is down or the model keeps failing the checks: not
    an error page, but a correct if unpolished follow-up they can edit. Everything in it is
    either a verified fact or a date our own code resolved.
    """
    language = context["language"]
    german = language == "de"
    facts = context["facts"]

    def first(kind, default=""):
        values = [f["value"] for f in facts if f["kind"] == kind]
        return values[0] if values else default

    def all_of(kind):
        return [f["value"] for f in facts if f["kind"] == kind]

    names = [p["first_name"] for p in context["attendees"]]
    greeting = ("Hallo " + ", ".join(names)) if german else ("Hi " + ", hi ".join(names))
    ae_first = context["ae"].get("first_name", "")
    framework = first("framework", "")   # never invent one: the check flags it for the AE
    label = framework or ("Ihr Framework" if german else "your framework")
    deadline_text = context["resolved_dates"].get("deadline", {}).get("short", "")
    next_step = context["resolved_dates"].get("next_step", {}).get("text", "")

    heard = (all_of("trigger") + all_of("pain") + all_of("current_state"))[:3]
    bullets = "\n".join(f"- {item}" for item in heard)
    promises = all_of("promise")
    promise_line = ("Wie besprochen: " if german else "As promised: ") + \
                   ("; ".join(promises) if promises else
                    ("ich melde mich mit den offenen Punkten." if german
                     else "I'll come back to you on the open points."))

    subject = (f"{context['company_short']} × Secfix: "
               + ("Zusammenfassung und nächste Schritte" if german
                  else "summary and next steps"))
    body_lines = [greeting + ",", ""]
    body_lines.append("vielen Dank für das Gespräch." if german
                      else "thanks for the conversation.")
    if deadline_text:
        body_lines.append((f"Sie brauchen {label} bis {deadline_text}." if german
                           else f"You need {label} by {deadline_text}."))
    body_lines += ["", ("Was wir mitgenommen haben:" if german else "What we heard:"), bullets]
    if next_step:
        body_lines += ["", (f"**Nächster Schritt:** {next_step}" if german
                            else f"**Next step:** {next_step}")]
    body_lines += ["", promise_line]
    for item in context["open_items"]:
        body_lines.append(f"[{config.AE_CONFIRM_PREFIX}: {item}]")
    body_lines += ["", ("Viele Grüße" if german else "Best,"), ae_first]

    tools = first("tools")
    steps = [
        {"title": "Tools anbinden" if german else "Connect your tools",
         "text": (f"{tools} anbinden, damit Nachweise automatisch gesammelt werden."
                  if german else f"Connect {tools or 'your systems'} so evidence is "
                                 f"collected automatically.") if tools else
                 ("Ihre Systeme anbinden, damit Nachweise automatisch gesammelt werden."
                  if german else "Connect your systems so evidence is collected automatically.")},
        {"title": "Mit Vorlagen starten" if german else "Start from templates",
         "text": (f"{label}-Richtlinien als Vorlagen, angepasst an Ihr Unternehmen."
                  if german else
                  f"{label} policies as templates, adapted to your company.")},
        {"title": "Experte an Ihrer Seite" if german else "Expert at your side",
         "text": ("Ihr fester Compliance-Experte von Secfix begleitet Sie alle zwei Wochen."
                  if german else
                  "Your dedicated Secfix compliance expert runs check-ins every two weeks.")},
    ]
    months = context["timeline_months"]
    timeline = [{"when": month, "what": ""} for month in months[:5]] or []
    if timeline:
        timeline[0]["what"] = "Kickoff" if german else "Kickoff and tool connection"
        timeline[-1]["what"] = (f"{label} " + ("Assessment" if german else "assessment"))

    next_steps = []
    if next_step:
        next_steps.append({"when": next_step,
                           "what": ("Termin (Einladung folgt)" if german
                                    else f"Meeting ({ae_first} sends the invite)")})
    for promise in promises:
        next_steps.append({"when": "This week" if not german else "Diese Woche",
                           "what": f"{ae_first}: {promise}"})

    return {
        "email": {"subject": subject, "body": "\n".join(body_lines)},
        "onepager": {
            "framework": framework,
            "deadline": deadline_text or ("der Zieltermin" if german else "the target date"),
            "situation": first("company_profile") + (" " + first("current_state")
                                                     if first("current_state") else ""),
            "why_now": first("trigger") or first("deadline"),
            "steps": steps,
            "timeline": timeline,
            "next_steps": next_steps or [{"when": "", "what": ""}],
            "open_questions": [f"[{config.AE_CONFIRM_PREFIX}: {item}]"
                               for item in context["open_items"]],
        },
    }
