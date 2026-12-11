from datetime import date

from gtm.common.llm import LLMError
from gtm.task2 import compose as compose_mod


class BrokenLLM:
    def complete_json(self, prompt, system=None):
        raise LLMError("no key")


def _context():
    return {
        "language": "en", "company_name": "Acme GmbH", "company_short": "Acme",
        "company_line": "Acme GmbH", "company": None,
        "attendees": [{"first_name": "Jana", "last_name": "Kessler"}],
        "ae": {"name": "Lena Vogt", "first_name": "Lena", "title": "Account Executive"},
        "facts": [], "resolved_dates": {"_today": {"date": date(2026, 3, 4)}},
        "open_items": [], "timeline_months": [], "examples": "(none)",
        "allowed_numbers": set(),
    }


def test_the_template_fallback_is_checked_like_any_other_draft():
    draft, problems, attempts, note = compose_mod.compose(_context(), BrokenLLM())
    assert "template" in note
    assert problems, "the fallback must not be shown as unchecked"


def test_the_fallback_never_invents_a_framework():
    draft, problems, _, _ = compose_mod.compose(_context(), BrokenLLM())
    assert draft["onepager"]["framework"] == ""
    assert "ISO 27001" not in str(draft)
    assert "no_framework" in [p["code"] for p in problems]
