"""Checks against the Task 2 OUTPUT files, the same idea as the Task 1 verifier.

The pipeline already checks the draft before an AE sees it. This re-checks what actually
landed on disk, so "the files I am about to attach to my submission are correct" is one
command rather than a careful read.
"""
import json
import re
from pathlib import Path

from gtm import config
from gtm.task2 import facts as facts_mod

MAX_SHOWN = 10


def _load(out_dir):
    out = Path(out_dir)
    reviews = sorted(out.glob("*_review.json"))
    if not reviews:
        return None
    review = json.loads(reviews[-1].read_text(encoding="utf-8"))
    stem = reviews[-1].name.replace("_review.json", "")
    summary_path = out / "run_summary.json"
    return {
        "review": review,
        "email_path": out / f"{stem}_email.md",
        "pdf_path": out / f"{stem}_onepager.pdf",
        "json_path": out / f"{stem}_onepager.json",
        "summary": json.loads(summary_path.read_text(encoding="utf-8"))
                   if summary_path.exists() else {},
    }


def _draft_text(review):
    draft = review.get("draft", {})
    parts = [draft.get("email", {}).get("subject", ""), draft.get("email", {}).get("body", "")]
    onepager = draft.get("onepager", {})
    parts += [str(onepager.get(k, "")) for k in
              ("framework", "deadline", "situation", "why_now")]
    for step in onepager.get("steps", []):
        parts += [str(step.get("title", "")), str(step.get("text", ""))]
    for row in onepager.get("timeline", []) + onepager.get("next_steps", []):
        parts += [str(row.get("when", "")), str(row.get("what", ""))]
    parts += [str(q) for q in onepager.get("open_questions", [])]
    return "\n".join(parts)


def check_deliverables_exist(data):
    problems = []
    for name, key in (("email", "email_path"), ("one-pager PDF", "pdf_path"),
                      ("one-pager JSON", "json_path")):
        if not data[key].exists():
            problems.append(f"the {name} was not written ({data[key].name})")
    return problems


def check_email_length(data):
    body = data["review"].get("draft", {}).get("email", {}).get("body", "")
    words = len(body.split())
    if words > config.EMAIL_MAX_WORDS:
        return [f"the email body is {words} words; the brief allows {config.EMAIL_MAX_WORDS}"]
    return []


def check_nothing_internal(data):
    hit = facts_mod.looks_internal(_draft_text(data["review"]))
    return [f"the customer-facing text mentions {hit!r}"] if hit else []


def check_every_fact_is_quoted(data):
    """The audit trail: a fact with no quote could not have been verified."""
    return [f"a used fact has no quote: {f.get('value', '')[:60]}"
            for f in data["review"].get("facts", []) if not f.get("quote")]


def check_open_points_are_marked(data):
    text = _draft_text(data["review"])
    problems = []
    for item in data["review"].get("open_items", []):
        if config.AE_CONFIRM_PREFIX not in text:
            problems.append(f"open point not marked for the AE: {item[:60]}")
            break
    for match in re.finditer(r"\[(?!AE to confirm)[^\]]{0,40}\]", text):
        problems.append(f"an unfilled placeholder survived: {match.group(0)!r}")
        break
    return problems


def check_onepager_is_one_page(data):
    render = data["summary"].get("render", {})
    if render.get("pdf") and render.get("fits_one_page") is False:
        return ["the one-pager is longer than one page"]
    return []


def check_not_auto_approved(data):
    """The brief asks for a review step. Nothing may arrive pre-approved."""
    review = data["review"]
    if review.get("approved") and not review.get("approved_by"):
        return ["the draft is marked approved but nobody approved it"]
    return []


ALL_CHECKS = [
    check_deliverables_exist,
    check_email_length,
    check_nothing_internal,
    check_every_fact_is_quoted,
    check_open_points_are_marked,
    check_onepager_is_one_page,
    check_not_auto_approved,
]


def run_all(out_dir, printer=print):
    data = _load(out_dir)
    if data is None:
        printer(f"FAIL  no Task 2 output in {out_dir} -- run `python -m gtm task2` first")
        return 1

    failures = 0
    printer(f"verifying {out_dir}: follow-up for {data['review'].get('company')}\n")
    for check in ALL_CHECKS:
        problems = check(data)
        name = check.__name__.replace("check_", "").replace("_", " ")
        if problems:
            failures += 1
            printer(f"  FAIL  {name} ({len(problems)} problems)")
            for problem in problems[:MAX_SHOWN]:
                printer(f"          - {problem}")
        else:
            printer(f"  ok    {name}")

    printer("")
    if failures:
        printer(f"FAILED: {failures} of {len(ALL_CHECKS)} checks")
        return 1
    printer(f"PASSED: all {len(ALL_CHECKS)} checks")
    return 0
