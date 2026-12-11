"""Task 2 end to end: a transcript goes in, an email and a one-pager come out.

    1  read       parse the transcript header: language, call date, who was there   [code]
    2  company    look the company up in what Task 1 already knows                  [code]
    3  extract    Claude lists the facts, each with a verbatim quote                [LLM]
    4  verify     drop every fact whose quote is not in the transcript              [code]
    5  dates      resolve "next Thursday" and "end of June" from the call date      [code]
    6  compose    Claude writes the email and one-pager FROM THE FACTS ONLY         [LLM]
    7  check      word count, invented numbers, internal leaks, language, spelling  [code]
    8  retry      hand the exact failures back once, then fall back to a template   [both]
    9  render     fill Secfix's template, fetch the logo, write the PDF             [code]
    10 review     the AE reads, edits and approves before anything is sent          [human]

Steps 3 and 6 are the only places a model is involved, and step 6 never sees the transcript.
"""
import json
from pathlib import Path

from gtm import config
from gtm.common.http import DataNestClient
from gtm.common.llm import LLMClient
from gtm.common.log import LOG, RunSummary, setup_logging
from gtm.task2 import checks as checks_mod
from gtm.task2 import company as company_mod
from gtm.task2 import compose as compose_mod
from gtm.task2 import dates as dates_mod
from gtm.task2 import extract as extract_mod
from gtm.task2 import onepager as onepager_mod
from gtm.task2 import transcript as transcript_mod

EXAMPLES_DIR = config.ROOT / "starter_kit" / "followup_examples"


def load_examples(language, limit=2):
    """The two follow-ups the brief calls "best practice", as the house style for the prompt."""
    if not EXAMPLES_DIR.exists():
        return "(none)"
    texts = []
    for path in sorted(EXAMPLES_DIR.glob("*.md"))[:limit]:
        texts.append(path.read_text(encoding="utf-8").strip())
    return "\n\n".join(texts) if texts else "(none)"


def resolve_dates(facts, info, today):
    """Every date the draft may contain, worked out in code from the call date.

    A phrase we cannot resolve does NOT become a guess: it is left out, and the caller turns
    it into an open question for the AE.
    """
    reference = info.get("call_date") or today
    language = info["language"]
    resolved = {"_today": {"date": today, "text": dates_mod.format_date(today, language)}}
    unresolved = []

    def add(key, phrase, with_time=False):
        value = dates_mod.resolve(phrase, reference)
        if value is None:
            unresolved.append((key, phrase))
            return
        entry = {"date": value, "text": dates_mod.format_date(value, language),
                 "short": dates_mod.format_date(value, language, with_weekday=False),
                 "phrase": phrase}
        if with_time:
            time_text = dates_mod.parse_time(phrase)
            if time_text:
                entry["text"] += f", {time_text}"
                entry["time"] = time_text
        resolved[key] = entry

    for fact in facts:
        if fact["kind"] == "next_step" and "next_step" not in resolved:
            add("next_step", fact["quote"] + " " + fact["value"], with_time=True)
        if fact["kind"] == "deadline" and "deadline" not in resolved:
            # Keep the customer's own words for the headline ("end of June" reads better
            # than "30 June 2026"), but resolve the real date for the timeline.
            add("deadline", fact["quote"] + " " + fact["value"])
            phrase = fact["value"].lower()
            for wording in ("end of ", "ende "):
                if wording in phrase and "deadline" in resolved:
                    tail = phrase.split(wording, 1)[1].strip(" .;,")
                    resolved["deadline"]["short"] = wording + tail.split()[0] if tail else \
                        resolved["deadline"]["short"]
                    break
    return resolved, unresolved


_OPEN_TOPICS = (
    ("price", ("price", "preis", "cost", "kosten")),
    ("reference", ("reference", "referenz")),
    ("integration", ("integrat",)),
)


def _is_bundle(item):
    # "Send a follow-up with the price range and a reference" is the follow-up itself, not
    # an open point: each part is already listed on its own line.
    text = item.lower()
    topics = [name for name, words in _OPEN_TOPICS if any(w in text for w in words)]
    return len(topics) >= 2 and ("follow-up" in text or "follow up" in text)


def run(transcript_path, out_dir, company_hint=None, llm=None, vendor_client=None,
        store=None, today=None, state_db=None):
    """-> a result dict with the draft, the checks and the file paths."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    setup_logging(out_dir / "run.log")
    today = today or config.TODAY
    summary = RunSummary()

    text = Path(transcript_path).read_text(encoding="utf-8")

    # ---- 1. read the transcript ----
    info = transcript_mod.parse(text)
    LOG.info("transcript: %s, %s, %s attendees",
             info["company_name"] or "unknown company", info["language"],
             len(info["attendees"]))
    summary.set("transcript", language=info["language"],
                call_date=str(info["call_date"]), attendees=len(info["attendees"]))

    # ---- 2. the company, from what Task 1 knows ----
    owns_store = store is None
    store = store or company_mod.open_store(state_db)
    try:
        company, how = company_mod.find(company_hint or info["company_name"], store)
    finally:
        if owns_store:
            store.close()
    LOG.info("company: %s", how)
    summary.set("company", matched=bool(company), how=how)

    # ---- 3 + 4. facts, verified against the transcript ----
    llm = llm or LLMClient(summary=summary)
    facts, rejected, extract_note = extract_mod.extract(text, info["language"], llm)
    summary.set("facts", usable=len(facts), rejected=len(rejected),
                unverifiable=sum(1 for r in rejected
                                 if r.get("reason") == "quote is not in the transcript"))

    # ---- 5. dates, in code ----
    resolved, unresolved = resolve_dates(facts, info, today)
    summary.set("dates", resolved=len([k for k in resolved if not k.startswith("_")]),
                unresolved=len(unresolved))

    # Everything the AE must still confirm: what they promised to check on the call, plus
    # anything we could not turn into a real date.
    open_items = [f["value"] for f in facts if f["kind"] == "open_question"]
    open_items += [f["value"] for f in facts if f["kind"] == "promise"
                   and any(word in f["value"].lower()
                           for word in ("price", "preis", "cost", "kosten", "reference",
                                        "referenz", "check", "klär", "integration"))]
    for key, phrase in unresolved:
        open_items.append(f"the date for {key.replace('_', ' ')} (\"{phrase[:40]}\")")
    open_items = [item for item in dict.fromkeys(open_items) if not _is_bundle(item)][:6]

    deadline_date = resolved.get("deadline", {}).get("date")
    context = {
        "language": info["language"],
        "company_name": (company or {}).get("name") or info["company_name"],
        "company_short": onepager_mod.short_name(
            (company or {}).get("name") or info["company_name"] or ""),
        "company_line": company_mod.describe(company, info),
        "company": company,
        "attendees": info["attendees"],
        "ae": info["ae"],
        "facts": facts,
        "resolved_dates": resolved,
        "open_items": open_items,
        "timeline_months": compose_mod.timeline_months(today, deadline_date, info["language"]),
        "examples": load_examples(info["language"]),
        "allowed_numbers": _allowed_numbers(facts, company, resolved, today),
    }

    # ---- 6 + 7 + 8. write, check, retry, or fall back ----
    draft, problems, attempts, note = compose_mod.compose(context, llm)
    for fact in facts:
        if fact.get("unsupported_numbers"):
            problems.append(checks_mod.problem(
                checks_mod.WARNING, "fact_number_not_in_quote",
                f"The fact {fact['value'][:60]!r} contains "
                f"{', '.join(fact['unsupported_numbers'])}, which is not in its quote. "
                f"Check it against the call."))
    blocking, warnings, ok = checks_mod.summarise(problems)
    summary.set("compose", attempts=attempts, blocking=len(blocking),
                warnings=len(warnings), passed=ok, note=note or extract_note)

    # ---- 9. render ----
    vendor_client = vendor_client or _maybe_vendor_client(summary)
    logo = onepager_mod.fetch_logo(company, vendor_client)
    onepager_data = onepager_mod.build_data(draft, context, logo)

    slug = _slug(context["company_short"] or "followup")
    paths = {
        "email": out_dir / f"{slug}_email.md",
        "onepager_json": out_dir / f"{slug}_onepager.json",
        "onepager_pdf": out_dir / f"{slug}_onepager.pdf",
        "review": out_dir / f"{slug}_review.json",
    }
    paths["email"].write_text(_email_markdown(draft, context), encoding="utf-8")
    onepager_mod.write_json(onepager_data, paths["onepager_json"])
    try:
        _, fits_one_page, render_attempts = onepager_mod.render_pdf(
            onepager_data, paths["onepager_pdf"])
    except Exception as error:                     # the email still ships without the PDF
        LOG.error("could not render the PDF: %s", error)
        summary.set("render", pdf=False, error=str(error))
        paths["onepager_pdf"] = None
    else:
        summary.set("render", pdf=True, logo=bool(logo),
                    fits_one_page=fits_one_page, tightened=render_attempts)
        if render_attempts:
            # It fitted, but only after dropping a sentence. The AE must know: "where they
            # stand today" is one of the brief's required parts of the situation, and the
            # sentence we removed may be the one carrying it.
            problems.append(checks_mod.problem(
                checks_mod.WARNING, "shortened_to_fit",
                f"The one-pager was shortened by {render_attempts} sentence(s) so it fits on "
                f"one page. Check the situation text still says where they stand today."))
        if not fits_one_page:
            problems.append(checks_mod.problem(
                checks_mod.WARNING, "two_pages",
                "The one-pager does not fit on a single page even after tightening; "
                "shorten the situation text before sending."))

    review = {
        "company": context["company_name"], "language": context["language"],
        "approved": False,
        "draft": draft, "problems": problems, "facts": facts,
        "rejected_facts": rejected, "open_items": open_items,
        "dates": {k: v.get("text") for k, v in resolved.items()},
        "note": note or extract_note,
    }
    paths["review"].write_text(json.dumps(review, indent=2, ensure_ascii=False, default=str),
                               encoding="utf-8")
    summary.write(out_dir / "run_summary.json")

    LOG.info("done: %s checks blocking, %s warnings, %s LLM call(s)",
             len(blocking), len(warnings), llm.calls)
    return {"draft": draft, "problems": problems, "context": context, "paths": paths,
            "summary": summary.data, "review": review}


def _allowed_numbers(facts, company, resolved, today):
    from gtm.task2.facts import allowed_numbers
    allowed = allowed_numbers(facts, company)
    # Dates and times our own code produced are allowed by definition.
    for key, value in resolved.items():
        for field in ("text", "short"):
            for number in str(value.get(field, "")).split():
                allowed.update(c for c in [number.strip(".,:")] if c.isdigit())
        if value.get("date"):
            allowed.update({str(value["date"].day), str(value["date"].year)})
        if value.get("time"):
            allowed.update(value["time"].split(":"))
    allowed.update({str(today.day), str(today.year), str(today.month)})
    return allowed


def _email_markdown(draft, context):
    email = draft["email"]
    recipients = ", ".join(f"{p['first_name']} {p.get('last_name', '')}".strip()
                           for p in context["attendees"])
    return (f"**To:** {recipients}\n"
            f"**From:** {context['ae'].get('name', '')}\n"
            f"**Subject:** {email.get('subject', '')}\n\n"
            f"{email.get('body', '')}\n")


def _slug(text):
    import re
    return re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_") or "followup"


def _maybe_vendor_client(summary):
    if not config.API_KEY:
        return None
    try:
        from gtm.common.store import Store
        return DataNestClient(store=Store(config.STATE_DB), summary=summary)
    except Exception:
        return None
