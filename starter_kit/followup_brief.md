# Brief: follow-up after a first call

*From: Head of GTM · To: GTM Engineer*

After every first call, the AE sends the company a **follow-up email** with a **one-pager** attached, within 24 hours. Today every AE writes them by hand. I want a tool every AE can use on their own: they put in the call (transcript) and the company, and get back an email and a one-pager that are ready to send. The AE reviews, edits if needed and sends.

What "ready to send" means: everything important from the call is in it (situation, deadline, goals, what we agreed, what we promised), it's correct, and the one-pager looks like it comes from Secfix.

Two examples from earlier calls are in `followup_examples/`.

## The email

- From the AE to everyone who was on the call. Same language as the call.
- Max. 150 words. Friendly, direct, no buzzwords, no exaggeration.
- Structure:
    1. Thank you + one sentence on their situation
    2. 2-3 bullets: what we heard (their goals, deadline, pain)
    3. The agreed next step with date and time
    4. What the AE promised to send or check
    5. Sign-off with the AE's name

## The one-pager

Max. one page, as a PDF in our design: use the template in `onepager_template/`. The company's logo goes top right if we have it (our data vendor has logos for most companies); if not, their name. Sections:

1. **Title:** `<Company> × Secfix: <framework> by <deadline>`
2. **Your situation:** company, location, number of employees, industry, what they do, where they stand today
3. **Why now:** the trigger and the deadline
4. **How we get you there:** 3 steps, tailored to what we heard (their tools, their framework, their team)
5. **Timeline:** from today to their deadline, based on what the AE said
6. **Next steps:** who does what by when
7. **Open questions:** what the AE still needs to confirm

## Rules

- Only facts from the call or from our data. Never invent anything.
- If something is unclear or the AE promised to check it (prices, integrations, references), don't fill it in. Mark it for the AE: `[AE to confirm: …]`.
- Nothing internal in customer-facing text: their budget, their revenue numbers, what they think of competitors, our internal notes.
- Write framework names exactly: "ISO 27001", "TISAX AL2", "SOC 2".
