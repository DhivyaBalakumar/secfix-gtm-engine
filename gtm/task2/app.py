"""The AE's screen: paste a transcript, read the draft, edit it, approve it.

The brief asks for "a tool with a simple interface ... the AE puts in the call transcript and
the company, and gets back the email and the one-pager", plus "a review step where the AE
approves before anything is sent".

Streamlit, because an AE runs one command and gets a page in their browser, with no server
to deploy and nothing to learn. The app is a thin shell: every decision is in the pipeline,
so the command line and the UI cannot drift apart.

Nothing here sends anything. "Approve" writes the approved files and records who approved
what -- sending stays a deliberate human act in the AE's own mail client.
"""
import json
from datetime import datetime
from pathlib import Path

import streamlit as st

from gtm import config
from gtm.task2 import checks as checks_mod
from gtm.task2 import pipeline

OUT_DIR = config.ROOT / "outputs" / "task2"


def main():
    st.set_page_config(page_title="Secfix follow-up", page_icon="✉️", layout="wide")
    st.title("Follow-up after a first call")
    st.caption("Paste the call, get an email and a one-pager. Nothing is sent: you review, "
               "edit and approve, then send from your own inbox.")

    with st.sidebar:
        st.header("1. The call")
        uploaded = st.file_uploader("Transcript (.md or .txt)", type=["md", "txt"])
        pasted = st.text_area("…or paste it here", height=220,
                              placeholder="Paste the meeting recorder's transcript")
        company_hint = st.text_input(
            "Company (optional)",
            help="Only needed if the transcript does not name the company, or two "
                 "companies share a name. A domain is the most reliable.")
        go = st.button("Write the follow-up", type="primary", use_container_width=True)

    if go:
        text = uploaded.read().decode("utf-8") if uploaded else pasted
        if not text.strip():
            st.error("Add a transcript first.")
            return
        with st.spinner("Reading the call, checking every fact, writing the draft…"):
            st.session_state["result"] = _run(text, company_hint)

    result = st.session_state.get("result")
    if not result:
        st.info("Add a transcript on the left to start.")
        return

    _show(result)


def _run(text, company_hint):
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    scratch = OUT_DIR / "_input_transcript.md"
    scratch.write_text(text, encoding="utf-8")
    return pipeline.run(scratch, OUT_DIR, company_hint=company_hint or None)


def _show(result):
    draft, problems = result["draft"], result["problems"]
    blocking = [p for p in problems if p["level"] == "blocking"]
    warnings = [p for p in problems if p["level"] == "warning"]

    if blocking:
        st.error(f"{len(blocking)} check(s) failed. Read these before sending.")
        for item in blocking:
            st.write(f"- **{item['code']}** - {item['message']}")
    else:
        st.success("All automated checks passed. Still your call: read it before you send.")
    for item in warnings:
        st.warning(f"**{item['code']}** - {item['message']}")

    note = result["summary"].get("compose", {}).get("note")
    if note:
        st.info(note)

    email_tab, onepager_tab, evidence_tab = st.tabs(
        ["Email", "One-pager", "What it used (and what it threw away)"])

    with email_tab:
        subject = st.text_input("Subject", draft["email"].get("subject", ""))
        body = st.text_area("Body", draft["email"].get("body", ""), height=420)
        words = len(body.split())
        st.caption(f"{words} words - the brief allows {config.EMAIL_MAX_WORDS}."
                   + ("  ⚠️ too long" if words > config.EMAIL_MAX_WORDS else ""))
        st.caption("Anything in square brackets is for you to fill in or delete before sending.")
        edited_blocking = [p for p in checks_mod.check_email(
            {"subject": subject, "body": body}, result["context"])
            if p["level"] == "blocking"]
        for item in edited_blocking:
            st.error(f"**{item['code']}** - {item['message']}")
        if not edited_blocking:
            st.caption("Your version of the email passes the automated checks.")

    with onepager_tab:
        pdf_path = result["paths"].get("onepager_pdf")
        if pdf_path and Path(pdf_path).exists():
            st.download_button("Download the PDF", Path(pdf_path).read_bytes(),
                               file_name=Path(pdf_path).name, mime="application/pdf")
            fits = result["summary"].get("render", {}).get("fits_one_page", True)
            st.caption("Fits on one page." if fits
                       else "⚠️ Longer than one page - shorten the situation text.")
        else:
            st.warning("The PDF could not be rendered. The email above is still usable.")
        st.json(draft["onepager"])

    with evidence_tab:
        st.subheader("Facts it used")
        st.caption("Each one is quoted from the transcript. Nothing else reached the writer.")
        for fact in result["review"]["facts"]:
            with st.expander(f"{fact['kind']} - {fact['value'][:70]}"):
                st.write(fact["value"])
                st.caption(f"from the call: “{fact['quote']}”")

        st.subheader("Facts it threw away")
        st.caption("Dropped before writing: unverifiable, or not for the customer's eyes.")
        for item in result["review"]["rejected_facts"]:
            st.write(f"- *{item.get('reason')}* - {item.get('value', '')[:90]}")

        st.subheader("Dates")
        st.json(result["review"]["dates"])

    onepager_blocking = [p for p in checks_mod.check_onepager(
        draft["onepager"], result["context"]) if p["level"] == "blocking"]
    blocked = bool(onepager_blocking or edited_blocking)
    st.divider()
    left, right = st.columns([3, 1])
    with left:
        approver = st.text_input("Your name", value=result["context"]["ae"].get("name", ""))
    with right:
        st.write("")
        st.write("")
        if st.button("Approve", type="primary", disabled=blocked,
                     use_container_width=True,
                     help=("Blocked while a check is failing. Fix the text, or rerun."
                           if blocked else
                           "Saves your approved version. Nothing is sent.")):
            _approve(result, subject, body, approver)
            st.success("Approved and saved. Send it from your own inbox when you are ready.")
    if blocked:
        st.caption("Approval is blocked while a check is failing.")


def _approve(result, subject, body, approver):
    """Record the approved version. Still does not send anything."""
    out = Path(result["paths"]["email"])
    out.write_text(f"**Subject:** {subject}\n\n{body}\n", encoding="utf-8")

    review_path = Path(result["paths"]["review"])
    review = json.loads(review_path.read_text(encoding="utf-8"))
    review.update({
        "approved": True,
        "approved_by": approver,
        "approved_at": datetime.now().isoformat(timespec="seconds"),
        "approved_email": {"subject": subject, "body": body},
    })
    review_path.write_text(json.dumps(review, indent=2, ensure_ascii=False, default=str),
                           encoding="utf-8")


if __name__ == "__main__":
    main()
