"""Task 2's rules from followup_brief.md, as tests. No network, no API key, no real Claude."""
import json
from datetime import date
from pathlib import Path

import pytest

from gtm import config
from gtm.common.store import Store
from gtm.task2 import pipeline
from tests.fake_llm import BRANDTWERK_FACTS, FakeLLM, saw_transcript

TRANSCRIPT = config.ROOT / "starter_kit" / "call_transcript.md"

# Everything in the call that must never reach the customer.
INTERNAL_SECRETS = [
    "forty-five thousand", "45,000", "45000",     # the consultancy's quote
    "budget approved", "budget",                   # what they can spend
    "third of our revenue", "revenue",             # what is at stake
    "CertiFlow",                                   # their view of another vendor
]


@pytest.fixture
def run(tmp_path):
    def _run(llm=None, company_hint=None, transcript=TRANSCRIPT, **kwargs):
        store = Store(tmp_path / "state.sqlite")
        try:
            return pipeline.run(transcript, tmp_path / "out", company_hint=company_hint,
                                llm=llm or FakeLLM(), vendor_client=None, store=store,
                                **kwargs)
        finally:
            store.close()
    return _run


def all_text(result):
    draft = result["draft"]
    parts = [draft["email"].get("subject", ""), draft["email"].get("body", "")]
    onepager = draft["onepager"]
    parts += [str(onepager.get(k, "")) for k in ("framework", "deadline", "situation", "why_now")]
    for step in onepager.get("steps", []):
        parts += [step.get("title", ""), step.get("text", "")]
    for row in onepager.get("timeline", []) + onepager.get("next_steps", []):
        parts += [row.get("when", ""), row.get("what", "")]
    parts += onepager.get("open_questions", [])
    return "\n".join(parts)


# ---------------------------------------------------------------- reading the call

def test_it_reads_the_call_correctly(run):
    result = run()
    context = result["context"]
    assert context["language"] == "en"
    assert [p["first_name"] for p in context["attendees"]] == ["Jana", "Tobias"]
    assert context["ae"]["name"] == "Lena Vogt"
    assert result["summary"]["transcript"]["call_date"] == "2026-03-03"


def test_the_ceo_who_was_not_on_the_call_is_not_a_recipient(run):
    """Michael Brandt signs the deal but was not on the call: he is not addressed."""
    result = run()
    assert "Michael" not in [p["first_name"] for p in result["context"]["attendees"]]


# ---------------------------------------------------------------- nothing is invented

def test_a_fact_whose_quote_is_not_in_the_transcript_is_dropped(run):
    """The core guarantee: the model claimed a Munich office and a failed audit."""
    result = run()
    assert result["summary"]["facts"]["unverifiable"] == 2
    text = all_text(result)
    assert "Munich" not in text
    assert "failed" not in text.lower()


def test_internal_information_never_reaches_the_customer(run):
    """followup_brief.md: "Nothing internal in customer-facing text"."""
    text = all_text(run()).lower()
    for secret in INTERNAL_SECRETS:
        assert secret.lower() not in text, f"{secret!r} leaked into the customer text"


def test_the_writer_is_never_shown_the_transcript(run):
    """The structural guarantee: internal facts cannot leak because they are not there."""
    llm = FakeLLM()
    run(llm=llm)
    assert saw_transcript(llm) is False
    compose_prompt = [p for p in llm.prompts if "TRANSCRIPT:" not in p][0]
    for secret in ["forty-five thousand", "budget approved", "third of our revenue",
                   "CertiFlow"]:
        assert secret.lower() not in compose_prompt.lower()


def test_an_internal_fact_wrongly_marked_public_is_still_caught(run):
    """The model said customer_facing=true for the budget. Our own detector overrules it."""
    result = run()
    reasons = [r["reason"] for r in result["review"]["rejected_facts"]]
    assert sum(1 for r in reasons if "internal topic" in r) >= 3


# ---------------------------------------------------------------- dates

def test_relative_dates_are_resolved_in_code(run):
    """"Thursday the 12th, ten o'clock", said on Tue 3 March 2026, is 12 March 2026 at 10:00."""
    result = run()
    next_step = result["review"]["dates"].get("next_step", "")
    assert "12 March 2026" in next_step and "10:00" in next_step


def test_an_unresolvable_date_becomes_an_open_question_not_a_guess(run):
    vague = [dict(f) for f in BRANDTWERK_FACTS]
    for fact in vague:
        if fact["kind"] == "next_step":
            fact["quote"] = "I'll send the invite"
            fact["value"] = "A demo was agreed for some time soon."
    result = run(llm=FakeLLM(facts=vague))
    assert result["summary"]["dates"]["unresolved"] == 1
    assert any("date for next step" in item for item in result["review"]["open_items"])


# ---------------------------------------------------------------- the brief's email rules

def test_the_email_follows_the_brief(run):
    result = run()
    body = result["draft"]["email"]["body"]
    assert len(body.split()) <= config.EMAIL_MAX_WORDS
    assert "Jana" in body and "Tobias" in body          # everyone on the call
    assert "Lena" in body                                # signed by the AE
    assert result["draft"]["email"]["subject"].strip()


def test_open_points_are_marked_for_the_ae_never_answered(run):
    """The AE promised to check Jira, a price range and a reference. None may be answered."""
    result = run()
    text = all_text(result)
    for topic in ("Jira", "price range", "reference"):
        assert f"{config.AE_CONFIRM_PREFIX}: " in text
        assert topic.lower() in text.lower()


def test_framework_names_are_written_exactly(run):
    text = all_text(run())
    assert "TISAX AL2" in text
    for wrong in ("tisax al 2", "iso27001", "soc2"):
        assert wrong not in text.lower()


# ---------------------------------------------------------------- checks and recovery

def test_a_bad_draft_is_rejected_then_retried(run):
    """The first draft leaks the budget and is too short on everything. It must not ship."""
    llm = FakeLLM(fail_compose_times=1)
    result = run(llm=llm)
    assert result["summary"]["compose"]["attempts"] == 2
    assert result["summary"]["compose"]["passed"] is True
    assert "budget" not in all_text(result).lower()


def test_two_bad_drafts_fall_back_to_the_template(run):
    llm = FakeLLM(fail_compose_times=5)
    result = run(llm=llm)
    assert "fallback" in result["summary"]["compose"]["note"] or \
           "template" in result["summary"]["compose"]["note"]
    body = result["draft"]["email"]["body"]
    assert "Jana" in body and "budget" not in body.lower()


def test_no_api_key_still_produces_a_usable_draft(run):
    """The AE is never left with an error page."""
    result = run(llm=FakeLLM(raise_error="ANTHROPIC_API_KEY is not set"))
    body = result["draft"]["email"]["body"]
    assert "Jana" in body and "Tobias" in body
    assert result["paths"]["email"].exists()


# ---------------------------------------------------------------- it works for ANY call

def test_a_different_call_in_german(tmp_path, run):
    """The interview will bring a new transcript. Language, people and dates must follow it."""
    transcript = tmp_path / "medivio.md"
    transcript.write_text("""# Erstgespräch: Secfix × Medivio Systems AG

- **Datum:** Montag, 9. März 2026, 10:00-10:30 CET (Google Meet, held in German)
- **Secfix:** Jonas Weber (Account Executive)
- **Medivio Systems AG:** Markus Huber (IT-Leiter)

---

**Jonas:** Hallo Herr Huber, danke für die Zeit.

**Markus:** Wir sind in Basel, 230 Mitarbeitende, Software für die Patientenüberwachung.
Ein Klinikverbund verlangt ISO 27001 bis Ende September.

**Jonas:** Verstanden. Wie sieht Ihr Stack aus?

**Markus:** Microsoft 365 und Azure. Unser IT-Team besteht aus drei Personen.

**Jonas:** Ich schlage einen Termin am 24. März vor.

**Markus:** Der 24. März um 11:00 Uhr passt.
""", encoding="utf-8")

    facts = [
        {"kind": "company_profile", "customer_facing": True,
         "quote": "Wir sind in Basel, 230 Mitarbeitende, Software für die Patientenüberwachung.",
         "value": "Medivio ist in Basel, 230 Mitarbeitende, Software für die Patientenüberwachung."},
        {"kind": "trigger", "customer_facing": True,
         "quote": "Ein Klinikverbund verlangt ISO 27001 bis Ende September.",
         "value": "Ein Klinikverbund verlangt ISO 27001 bis Ende September."},
        {"kind": "deadline", "customer_facing": True,
         "quote": "bis Ende September", "value": "Die Frist ist Ende September."},
        {"kind": "framework", "customer_facing": True,
         "quote": "ISO 27001", "value": "ISO 27001 ist im Scope."},
        {"kind": "tools", "customer_facing": True,
         "quote": "Microsoft 365 und Azure", "value": "Sie nutzen Microsoft 365 und Azure."},
        {"kind": "next_step", "customer_facing": True,
         "quote": "Der 24. März um 11:00 Uhr passt",
         "value": "Ein Termin am 24. März um 11:00 Uhr wurde vereinbart."},
    ]
    german_draft = {
        "email": {"subject": "Medivio × Secfix: Zusammenfassung und nächste Schritte",
                  "body": "Hallo Markus,\n\nvielen Dank für das Gespräch. Ein Klinikverbund "
                          "verlangt ISO 27001 bis Ende September.\n\nWas wir mitgenommen "
                          "haben:\n- Ein Klinikverbund verlangt ISO 27001.\n- Sie arbeiten "
                          "mit Microsoft 365 und Azure.\n\nNächster Schritt: Termin am "
                          "Di, 24. März 2026, 11:00.\n\nViele Grüße\nJonas"},
        "onepager": {"framework": "ISO 27001", "deadline": "Ende September",
                     "situation": "Medivio Systems AG, Basel, 230 Mitarbeitende.",
                     "why_now": "Ein Klinikverbund verlangt ISO 27001 bis Ende September.",
                     "steps": [{"title": "Tools anbinden", "text": "Microsoft 365 und Azure anbinden."},
                               {"title": "Vorlagen", "text": "ISO 27001-Richtlinien als Vorlagen."},
                               {"title": "Experte", "text": "Ihr Compliance-Experte begleitet Sie."}],
                     "timeline": [{"when": "März", "what": "Kickoff"}],
                     "next_steps": [{"when": "Di, 24. März 2026, 11:00", "what": "Termin"}],
                     "open_questions": []},
    }
    result = run(llm=FakeLLM(facts=facts, draft=german_draft), transcript=transcript)
    assert result["context"]["language"] == "de"
    assert [p["first_name"] for p in result["context"]["attendees"]] == ["Markus"]
    assert result["context"]["ae"]["name"] == "Jonas Weber"
    assert "24. März 2026" in result["review"]["dates"].get("next_step", "")
    blocking = [p for p in result["problems"] if p["level"] == "blocking"]
    assert not blocking, blocking


# ---------------------------------------------------------------- the deliverables

def test_it_writes_the_email_the_pdf_and_an_audit_trail(run):
    result = run()
    assert result["paths"]["email"].exists()
    assert result["paths"]["onepager_json"].exists()
    assert result["paths"]["onepager_pdf"] and result["paths"]["onepager_pdf"].exists()

    review = json.loads(Path(result["paths"]["review"]).read_text(encoding="utf-8"))
    assert review["approved"] is False              # nothing is approved automatically
    assert review["facts"] and review["rejected_facts"]
    assert all(f["quote"] for f in review["facts"])  # every used fact is evidenced


def test_the_onepager_fits_on_one_page(run):
    """followup_brief.md: "Max. one page". Measured, not assumed."""
    result = run()
    assert result["summary"]["render"]["fits_one_page"] is True


def test_running_twice_gives_the_same_draft(run):
    first, second = run(), run()
    assert first["draft"] == second["draft"]
