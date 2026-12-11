"""Ask Claude what the call contained -- and make it prove each answer with a quote.

This is the one job in the whole system that rules cannot do: a transcript is free text, and
what counts as "their situation" or "what we promised" is judgement. So the model reads, and
code checks: every fact must come with a verbatim quote, and facts.verify throws away
anything whose quote is not in the transcript.

The prompt asks for the quote FIRST and the value second, on purpose: it is harder to invent
a fact and then find a quote for it than to quote first and summarise after.
"""
import json

from gtm.common.llm import LLMError
from gtm.common.log import LOG
from gtm.task2 import facts as facts_mod

SYSTEM = (
    "You extract facts from sales call transcripts for a compliance company called Secfix. "
    "You never infer, never summarise beyond what was said, and never add industry knowledge. "
    "If something was not said in the transcript, it does not exist."
)

PROMPT = """Read this sales call transcript and list the facts it contains.

For EACH fact, give:
- "quote": the exact words from the transcript, copied character for character. Never
  paraphrase, never join two separate sentences, never fix grammar. If you cannot copy an
  exact quote, do not include the fact at all.
- "kind": one of {kinds}
- "value": the fact itself, in one short neutral sentence, in {language}.
- "customer_facing": false if this must never appear in an email TO the customer.

Mark customer_facing as false (or use kind "internal") for anything about:
their budget or what they can afford, their revenue or what share of it is at stake,
prices or quotes from anyone, their opinion of other vendors or products, and anything
the seller said only to a colleague.

One exception: when the seller PROMISES to send or include a price range or pricing
later (for example "I'll include a price range in the follow-up"), that is a promise, not
a price. Use kind "promise" and customer_facing true. Only actual amounts and quotes
stay internal.

What each kind means:
- company_profile: what the company builds, where it is based, how many people work there
- current_state: where their compliance or documentation stands today
- trigger: why this became urgent now
- deadline: the date or period they must be ready by
- framework: which standard is in scope (write it exactly as said)
- pain: what is costing them time or effort today
- tools: the systems they use, which we would connect
- next_step: what was agreed as the next meeting, including when, and who should attend
- promise: something the seller said they would send, check or come back on.
  Give each promise its own fact. Do not add one fact that merely restates the
  follow-up email itself.
- open_question: something the seller could not answer on the call
- internal: anything in the "not customer facing" list above

Return ONLY this JSON, with no text around it:
{{"facts": [{{"quote": "...", "kind": "...", "value": "...", "customer_facing": true}}]}}

TRANSCRIPT:
---
{transcript}
---"""


def extract(transcript_text, language, client):
    """-> (usable facts, rejected facts, note). Never raises: the caller degrades gracefully."""
    prompt = PROMPT.format(
        kinds=", ".join(facts_mod.FACT_KINDS),
        language="German" if language == "de" else "English",
        transcript=transcript_text,
    )
    try:
        reply = client.complete_json(prompt, system=SYSTEM)
    except LLMError as error:
        LOG.warning("fact extraction failed: %s", error)
        return [], [], f"extraction failed: {error}"

    raw = reply.get("facts")
    if not isinstance(raw, list):
        return [], [], "the model did not return a list of facts"

    usable, rejected = facts_mod.verify(raw, transcript_text)
    note = ""
    invented = [r for r in rejected if r.get("reason") == "quote is not in the transcript"]
    if invented:
        note = f"{len(invented)} fact(s) dropped: the quote was not in the transcript"
        LOG.warning("%s", note)
        # One more try, naming the quotes that did not match. A real fact (such as the dated
        # next step) is easy to lose to a single badly copied quote.
        try:
            again = client.complete_json(prompt + "\n\n" + retry_prompt(invented), system=SYSTEM)
        except LLMError as error:
            LOG.warning("fact extraction retry failed: %s", error)
            again = None
        raw_again = again.get("facts") if isinstance(again, dict) else None
        if isinstance(raw_again, list):
            usable2, rejected2 = facts_mod.verify(raw_again, transcript_text)
            if len(usable2) >= len(usable):
                usable, rejected = usable2, rejected2
                invented = [r for r in rejected
                            if r.get("reason") == "quote is not in the transcript"]
                note = (f"{len(invented)} fact(s) dropped: the quote was not in the transcript"
                        if invented else "a badly quoted fact was fixed on the second try")
    return usable, rejected, note


def retry_prompt(rejected):
    """If facts were dropped, tell the model exactly why before asking again."""
    problems = [f"- {r.get('value', '')[:70]!r}: {r.get('reason')}" for r in rejected[:10]]
    return ("Some of your facts were rejected:\n" + "\n".join(problems) +
            "\n\nReturn the JSON again. Copy quotes character for character from the "
            "transcript, and leave out any fact you cannot quote exactly.")
