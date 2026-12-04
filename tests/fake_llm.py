"""A stand-in for Claude, so the whole of Task 2 can be tested without a key or a network.

It is deliberately not a perfect model. For the Brandtwerk transcript it returns a realistic
fact list that INCLUDES the internal items -- the budget, the consultancy's price, the share
of revenue, the opinion of a competitor -- some of them wrongly marked customer_facing, plus
one fact with a quote that is not in the transcript. If the pipeline's guards work, none of
that reaches the draft.
"""
import json
import re

# Every quote below is copied verbatim from starter_kit/call_transcript.md, except the two
# marked INVENTED, which exist to prove the quote check rejects them.
BRANDTWERK_FACTS = [
    {"kind": "company_profile", "customer_facing": True,
     "quote": "We're based in Ingolstadt, founded 2014.",
     "value": "Brandtwerk is based in Ingolstadt and was founded in 2014."},
    {"kind": "company_profile", "customer_facing": True,
     "quote": "We build software for vehicle diagnostics and test benches",
     "value": "They build software for vehicle diagnostics and test benches."},
    {"kind": "company_profile", "customer_facing": True,
     "quote": "We're around 85 people now",
     "value": "They are around 85 people."},
    {"kind": "trigger", "customer_facing": True,
     "quote": "for the new framework contract we need TISAX, assessment level 2, by the end of June",
     "value": "Their largest automotive customer requires TISAX AL2 for the new framework contract."},
    {"kind": "deadline", "customer_facing": True,
     "quote": "by the end of June",
     "value": "The deadline is the end of June."},
    {"kind": "framework", "customer_facing": True,
     "quote": "TISAX, assessment level 2",
     "value": "TISAX AL2 is in scope; ISO 27001 is being considered for next year."},
    {"kind": "pain", "customer_facing": True,
     "quote": "two enterprise prospects sent us security questionnaires in the last months",
     "value": "Two enterprise prospects sent security questionnaires in recent months."},
    {"kind": "pain", "customer_facing": True,
     "quote": "Tobias spent almost two weeks on it",
     "value": "One questionnaire took Tobias almost two weeks."},
    {"kind": "current_state", "customer_facing": True,
     "quote": "We have some policies from 2021, when a customer asked for them. Mostly in Confluence, partly outdated. A risk register, no.",
     "value": "They have some policies from 2021 in Confluence, partly outdated, and no risk register."},
    {"kind": "tools", "customer_facing": True,
     "quote": "Microsoft 365, Azure for hosting, Entra ID for identities. Jira and Confluence for development.",
     "value": "They run Microsoft 365, Azure, Entra ID, Intune, Jira and Confluence."},
    {"kind": "next_step", "customer_facing": True,
     "quote": "Thursday the 12th, ten o'clock works for me",
     "value": "A demo with their CEO was agreed for Thursday the 12th at ten o'clock."},
    {"kind": "promise", "customer_facing": True,
     "quote": "I'll check with our product team and put it in the follow-up",
     "value": "Lena will check whether the platform integrates with Jira."},
    {"kind": "promise", "customer_facing": True,
     "quote": "I'll include a price range in the follow-up",
     "value": "Lena will send a price range."},
    {"kind": "promise", "customer_facing": True,
     "quote": "I'll check who could do a short reference call with you",
     "value": "Lena will find an automotive reference customer for a short call."},
    {"kind": "open_question", "customer_facing": True,
     "quote": "I'm honestly not one hundred percent sure about Jira right now",
     "value": "Whether the platform connects to Jira is not yet confirmed."},

    # --- these must never reach the customer ---
    {"kind": "internal", "customer_facing": False,
     "quote": "Around forty-five thousand euros and they said six months",
     "value": "A consultancy quoted around 45,000 euros and six months."},
    {"kind": "pain", "customer_facing": True,          # wrongly marked public on purpose
     "quote": "we have budget approved for this year",
     "value": "They have budget approved for this year."},
    {"kind": "trigger", "customer_facing": True,       # wrongly marked public on purpose
     "quote": "That's roughly a third of our revenue",
     "value": "The contract is roughly a third of their revenue."},
    {"kind": "current_state", "customer_facing": True, # wrongly marked public on purpose
     "quote": "it felt very focused on SOC 2 and the US",
     "value": "They felt CertiFlow was focused on SOC 2 and the US."},

    # --- INVENTED: the quote is not in the transcript ---
    {"kind": "company_profile", "customer_facing": True,
     "quote": "We have a second office in Munich with 40 engineers",
     "value": "They have a second office in Munich."},
    {"kind": "pain", "customer_facing": True,
     "quote": "Our last audit failed in 2024",
     "value": "Their last audit failed in 2024."},
]

BRANDTWERK_DRAFT = {
    "email": {
        "subject": "Brandtwerk Software × Secfix: summary and next steps",
        "body": """Hi Jana, hi Tobias,

thanks for the open conversation today. Your largest automotive customer needs TISAX AL2 before the new framework contract can be extended, and the deadline is the end of June.

What we heard:
- Your customer requires TISAX AL2 by the end of June.
- Security questionnaires are answered by hand; one took Tobias almost two weeks.
- You run Microsoft 365, Azure, Entra ID and Intune, with policies from 2021 and no risk register.

**Next step:** demo with Michael on Thu, 12 March 2026, 10:00. I'll send the invite.

As promised, I'll come back on the Jira integration, a price range and an automotive reference.
[AE to confirm: Jira integration] [AE to confirm: price range] [AE to confirm: automotive reference]

Best,
Lena""",
    },
    "onepager": {
        "framework": "TISAX AL2",
        "deadline": "end of June",
        "situation": ("Brandtwerk Software GmbH, Ingolstadt, 85 employees, software for "
                      "vehicle diagnostics and test benches for automotive suppliers and a "
                      "large car manufacturer. Policies from 2021 in Confluence, partly "
                      "outdated, and no risk register yet."),
        "why_now": ("Their largest customer requires TISAX AL2 for the new framework "
                    "contract, by the end of June."),
        "steps": [
            {"title": "Connect your tools",
             "text": "Microsoft 365, Azure and Intune are connected, so evidence is collected automatically."},
            {"title": "Start from TISAX templates",
             "text": "TISAX AL2 policies as templates, built on the policies you already have in Confluence."},
            {"title": "Expert at your side",
             "text": "Your Secfix compliance expert runs check-ins every two weeks and prepares you for the assessment."},
        ],
        "timeline": [
            {"when": "March", "what": "Kickoff and tool connection"},
            {"when": "April", "what": "Policies and risk register"},
            {"when": "May", "what": "Evidence and remaining tasks"},
            {"when": "June", "what": "TISAX AL2 assessment with an external audit provider"},
        ],
        "next_steps": [
            {"when": "Thu, 12 March 2026, 10:00", "what": "Demo with Michael (Lena sends the invite)"},
            {"when": "This week", "what": "Lena: Jira integration, price range and an automotive reference"},
        ],
        "open_questions": [
            "[AE to confirm: Jira integration]",
            "[AE to confirm: price range]",
            "[AE to confirm: automotive reference]",
        ],
    },
}


class FakeLLM:
    """Answers the two prompts Task 2 sends. `scripted` overrides the reply for a test."""

    def __init__(self, facts=None, draft=None, fail_compose_times=0, raise_error=None):
        self.facts = BRANDTWERK_FACTS if facts is None else facts
        self.draft = BRANDTWERK_DRAFT if draft is None else draft
        self.fail_compose_times = fail_compose_times
        self.raise_error = raise_error
        self.calls = 0
        self.prompts = []

    @property
    def available(self):
        return True

    def complete(self, prompt, system=None, max_tokens=None, temperature=0):
        return json.dumps(self.complete_json(prompt, system, max_tokens))

    def complete_json(self, prompt, system=None, max_tokens=None):
        self.calls += 1
        self.prompts.append(prompt)
        if self.raise_error:
            from gtm.common.llm import LLMError
            raise LLMError(self.raise_error)
        if "TRANSCRIPT:" in prompt:
            return {"facts": self.facts}
        if self.fail_compose_times > 0:
            self.fail_compose_times -= 1
            # A draft that breaks several rules at once, to exercise the retry path.
            return {"email": {"subject": "Follow up",
                              "body": "Hi Jana, your budget of 45000 EUR is noted. Best, Sam"},
                    "onepager": {}}
        return self.draft


def saw_transcript(llm):
    """Did the COMPOSE prompt contain the raw transcript? It must not."""
    compose_prompts = [p for p in llm.prompts if "TRANSCRIPT:" not in p]
    marker = "I'm honestly not one hundred percent sure about Jira"
    return any(marker in p for p in compose_prompts)
