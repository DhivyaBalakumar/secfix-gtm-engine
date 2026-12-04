"""Build the one-pager JSON the template expects, and render it to PDF.

The design is Secfix's (`starter_kit/onepager_template/`), so nothing here is a design
decision: this file fills their fields and calls their renderer. The only judgement is which
value goes in which field, and where the customer's logo comes from.

The logo is the one place Task 2 spends vendor quota: `logo_url` from the company record,
fetched through the same DataNest client Task 1 uses. The brief says "the company's logo goes
top right if we have it ... if not, their name", and the template already falls back to a
name chip, so a missing or broken logo costs nothing.
"""
import base64
import importlib.util
import json
import re
import sys
from pathlib import Path

from gtm import config
from gtm.common.log import LOG

TEMPLATE_DIR = config.ROOT / "starter_kit" / "onepager_template"

LABELS = {
    "en": {"kicker": "Your path to certification", "by": "by", "situation": "Your situation",
           "why_now": "Why now", "how": "How we get you there", "timeline": "Timeline",
           "next_steps": "Next steps", "open_questions": "Open questions",
           "ae_role": "Account Executive"},
    "de": {"kicker": "Ihr Weg zur Zertifizierung", "by": "bis", "situation": "Ihre Ausgangslage",
           "why_now": "Warum jetzt", "how": "So kommen Sie ans Ziel", "timeline": "Zeitplan",
           "next_steps": "Nächste Schritte", "open_questions": "Offene Fragen",
           "ae_role": "Account Executive"},
}


def fetch_logo(company, client):
    """-> a data: URL for the customer's logo, or None.

    Real vendor data has dead logo links, so a 404 here is expected and simply means the
    template shows the company name instead.
    """
    url = (company or {}).get("logo_url")
    vendor_id = (company or {}).get("vendor_id")
    if not url or not vendor_id or client is None:
        return None
    try:
        status, raw = client.get_logo_bytes(vendor_id)
    except Exception as error:                      # never let a logo break the deliverable
        LOG.debug("logo fetch failed: %s", error)
        return None
    if status != 200 or not raw:
        LOG.info("no logo for %s (status %s); the one-pager will show the name instead",
                 company.get("name"), status)
        return None
    return "data:image/png;base64," + base64.b64encode(raw).decode()


def short_name(name):
    """"Brandtwerk Software GmbH" -> "Brandtwerk Software": the legal form adds nothing on a
    one-pager and costs space in the headline."""
    for suffix in (" GmbH & Co. KG", " UG (haftungsbeschränkt)", " GmbH", " AG", " SE",
                   " UG", " KG", " Inc.", " Ltd.", " B.V.", " SA"):
        if name.endswith(suffix):
            return name[: -len(suffix)].strip()
    return name


def build_data(draft, context, logo_data_url=None):
    """-> the dict `onepager_template.html` expects."""
    language = context["language"]
    onepager = draft["onepager"]
    company = context["company_name"]
    primary = context["attendees"][0]["first_name"] if context["attendees"] else ""

    return {
        "language": language,
        # The headline and the logo chip use the short name: "Brandtwerk Software GmbH ×
        # Secfix: TISAX AL2 by end of June" wraps to three lines and pushes the footer onto
        # a second page, which the brief forbids. The legal form adds nothing on a one-pager,
        # and the full name still appears in the situation text. company_short exists in the
        # kit's own example data for this purpose.
        "company": short_name(company),
        "company_legal_name": company,
        "company_short": short_name(company),
        "company_logo": None,                      # we pass the image inline instead
        "company_logo_src": logo_data_url,
        "contact_first_name": primary,
        "framework": onepager.get("framework", ""),
        "deadline": onepager.get("deadline", ""),
        "situation": onepager.get("situation", ""),
        "why_now": onepager.get("why_now", ""),
        "steps": onepager.get("steps", []),
        "timeline": onepager.get("timeline", []),
        "next_steps": onepager.get("next_steps", []),
        "open_questions": onepager.get("open_questions", []),
        "ae": {"name": context["ae"].get("name", ""),
               "email": context["ae"].get("email", config.AE_FALLBACK_EMAIL)},
        "labels": LABELS.get(language, LABELS["en"]),
    }


def _load_renderer():
    """Import Secfix's own render.py rather than reimplementing their design."""
    path = TEMPLATE_DIR / "render.py"
    if not path.exists():
        raise FileNotFoundError(
            f"{path} not found. Put the starter kit's onepager_template/ folder in place.")
    spec = importlib.util.spec_from_file_location("secfix_render", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules["secfix_render"] = module
    spec.loader.exec_module(module)
    return module


# followup_brief.md: "Max. one page". Text that is only slightly too long does not fail
# loudly -- it pushes the footer onto a second sheet, which an AE may not notice before
# attaching it. So we measure the rendered height and remove whole sentences until it fits.
#
# Sentences, never characters: an earlier version cut at the nearest word and added a full
# stop, which produced "built on the policies you already have in." under the Secfix logo.
# A slightly short one-pager is fine; a broken sentence is not.

def _sentences(text):
    return re.findall(r"[^.!?]+[.!?]+(?:\s|$)|[^.!?]+$", (text or "").strip())


def _drop_last_sentence(text):
    """-> the text without its final sentence, or None when there is only one left."""
    parts = _sentences(text)
    if len(parts) <= 1:
        return None
    return "".join(parts[:-1]).strip()


def tighten(data, round_number):
    """Remove one more sentence per round, from one more field. -> (data, changed)."""
    tightened = dict(data)
    changed = False

    # Round 1 and up: the situation paragraph, which is always the longest block.
    for _ in range(round_number):
        shorter = _drop_last_sentence(tightened.get("situation"))
        if shorter is None:
            break
        tightened["situation"] = shorter
        changed = True

    if round_number >= 2:
        shorter = _drop_last_sentence(tightened.get("why_now"))
        if shorter is not None:
            tightened["why_now"] = shorter
            changed = True

    if round_number >= 3:
        steps = []
        for step in data.get("steps", []):
            shorter = _drop_last_sentence(step.get("text"))
            if shorter is not None:
                changed = True
            steps.append({"title": step.get("title", ""),
                          "text": shorter if shorter is not None else step.get("text", "")})
        tightened["steps"] = steps

    if round_number >= 4:
        timeline = []
        for row in data.get("timeline", []):
            shorter = _drop_last_sentence(row.get("what"))
            if shorter is not None:
                changed = True
            timeline.append({"when": row.get("when", ""),
                             "what": shorter if shorter is not None else row.get("what", "")})
        tightened["timeline"] = timeline

    return tightened, changed


MAX_TIGHTEN_ROUNDS = 5


def _build_html(data):
    renderer = _load_renderer()
    payload = dict(data)
    payload["platform_src"] = renderer.platform_screenshot(
        payload.get("contact_first_name") or "there",
        payload.get("company_short") or payload.get("company", ""))
    payload["logo_src"] = "data:image/png;base64," + base64.b64encode(
        (TEMPLATE_DIR / "secfix_logo.png").read_bytes()).decode()

    from jinja2 import Environment, FileSystemLoader, select_autoescape
    return Environment(loader=FileSystemLoader(str(TEMPLATE_DIR)),
                       autoescape=select_autoescape()).get_template(
        "onepager_template.html").render(**payload)


def render_pdf(data, out_path):
    """Render to PDF, and make sure it really is ONE page.

    The template fixes the page at 297mm, so overflow does not fail loudly: it just pushes
    the footer onto a second sheet, which an AE might not notice before sending. So we
    measure the rendered height in the browser and trim the long fields until it fits.
    -> (path, fitted, rounds_of_tightening)
    """
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    from playwright.sync_api import sync_playwright

    attempt, fitted = 0, False
    current = data
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page()
        try:
            for round_number in range(MAX_TIGHTEN_ROUNDS + 1):
                attempt = round_number + 1
                page.set_content(_build_html(current), wait_until="load")
                overflow = page.evaluate(
                    "() => { const p = document.querySelector('.page');"
                    " return p ? p.scrollHeight - p.clientHeight : 0; }")
                if overflow <= 1:
                    fitted = True
                    break
                if round_number == MAX_TIGHTEN_ROUNDS:
                    break
                current, changed = tighten(data, round_number + 1)
                if not changed:
                    # Nothing left that can be removed without breaking a sentence.
                    break
                LOG.info("one-pager overflows by %spx; removed a sentence (round %s)",
                         overflow, round_number + 1)
            page.pdf(path=str(out_path), format="A4", print_background=True)
        finally:
            browser.close()

    if not fitted:
        LOG.warning("the one-pager still overflows after %s attempts; the AE should shorten "
                    "the situation text", attempt)
    LOG.info("wrote %s (%s attempt(s), fits one page: %s)", out_path, attempt, fitted)
    return out_path, fitted, attempt - 1


def write_json(data, out_path):
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    return out_path
