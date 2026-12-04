# Secfix GTM Engine — Task 1

One command turns the messy market list into **one week of ranked, reachable accounts** for the
three BDRs, and can be re-run next week on a new file without creating duplicates or
overwriting good data.

```bash
python -m gtm task1      # build the lists
python -m gtm verify     # check the output against the brief's rules
pytest                   # 119 tests, no network
```

---

## Setup

```bash
python -m venv .venv && source .venv/bin/activate     # Windows: .venv\Scripts\Activate.ps1
pip install -r requirements.txt
cp .env.example .env                                   # then put your dn_test_... key in it

# terminal 2 — the vendor API, from inside starter_kit/
pip install fastapi uvicorn faker                      # or: pip install -r requirements.txt
uvicorn enrichment_api.app:app --port 8000
```

> **On `starter_kit/`:** only the files Task 1 reads are in this repo — `companies.csv`,
> `customers.csv`, `competitors.csv` and `enrichment_api/`. Drop the full starter kit in over
> the top to get the rest (`ICP.md`, `personas.md`, and everything Task 2 needs). The paths the
> commands default to are unchanged either way.

`.env` is git-ignored; only `.env.example` is committed. Nothing in the repo contains a key.

## How to run each task

| Command | What it does |
| --- | --- |
| `python -m gtm task1` | The full pipeline on `starter_kit/companies.csv` |
| `python -m gtm task1 --companies next_week.csv --week 2026-W11` | Next week's file: adds and updates, never re-assigns a worked account |
| `python -m gtm verify` | Nine assertions against the output files; exit code 0 or 1, so it can sit in CI |
| `pytest` | Unit, end-to-end and failure-injection tests. No test touches the real API |

Outputs land in `outputs/task1/`:

| File | What it is |
| --- | --- |
| `accounts.csv` | **The Monday list.** One row per company, ranked, with `bdr`, `day`, `score` and a plain-words `reason` |
| `contacts.csv` | 1–3 people per account, with the persona and why each was picked |
| `carried_over.csv` | Everything that passed the ICP gates but did not fit this week, in rank order |
| `excluded.csv` | Every removal **with its reason**, so "why isn't company X in my list?" is always answerable |
| `review.csv` | Cases a human should decide (see *possible customers* below) |
| `run_summary.json` | Counts at every stage. What `verify` checks and what makes the numbers balance |
| `run.log` | Everything that happened, including every API failure |

---

## Architecture

```
starter_kit/companies.csv ─┐
       customers.csv ──────┼──► 1 load ──► 2 normalise ──► 3 dedupe ──► 4 suppress ──► 5 pre-score
       competitors.csv ────┘                                                               │
                                                                        free, no API ──────┤
                                                                                           ▼
   DataNest API ◄──── 6 enrich ──► 7 re-merge (vendor id) ──► 8 re-suppress ──► 9 re-score
   (cache, retry,                                                                          │
    rate limit, quota)                                                   costs quota ──────┤
                                                                                           ▼
                                                             10 contacts ──► 11 assign ──► 12 export
                                                                                           │
   SQLite state (master list · API cache · assignments) ◄───────────────────────────────────┘
```

`gtm/task1/pipeline.py` is this diagram in code: the twelve steps, in order, with a comment each.

| Module | Job |
| --- | --- |
| `gtm/config.py` | **Every** Secfix-specific number and list. A 4th BDR is a one-line change |
| `gtm/common/http.py` | The only code that touches the network. Retry, backoff, rate limit, quota, cache |
| `gtm/common/store.py` | SQLite: master company list, API cache, assignments per week |
| `gtm/common/log.py` | Logging and the per-stage run summary |
| `gtm/task1/normalize.py` | Pure functions: domain, name key, country, employees, industry |
| `gtm/task1/dedupe.py` | One row per real company, plus a second pass on the vendor's own id |
| `gtm/task1/exclude.py` | The never-contact and ICP gates, each with a reason |
| `gtm/task1/score.py` | ICP fit 0–100 and the plain-words reason |
| `gtm/task1/enrich.py` | Vendor lookup, gap-filling, conflict flagging |
| `gtm/task1/contacts.py` | Persona matching and people pagination |
| `gtm/task1/assign.py` | One week of capacity, split per BDR per day |
| `gtm/verify/` | Nine checks against the produced files |

**Reusability.** `common/` mentions no company, ICP or persona: it is "a client for a
rate-limited JSON API with a cache" plus "upsert records by key", and Task 2 reuses both
unchanged. `normalize.py` is pure and portable across any DACH B2B list. `score.py` is
deliberately Secfix-specific — it *is* the ICP, and it is the file that should change per
customer.

---

## What the run actually produced

Measured on the real `companies.csv` (2,978 rows), against the local DataNest API.

| Stage | Result |
| --- | --- |
| Loaded | 2,978 rows |
| Usable domain | 2,708 (154 blank, 116 were LinkedIn URLs, so no domain to look up) |
| After dedupe | **2,665 companies** — 313 rows merged away |
| Excluded | 999 on CSV data, 85 more once the vendor filled in country or size: 470 wrong industry, 290 outside DACH, 170 wrong size, 43 customers by domain, 20 customers by name, 6 competitors |
| Held for review | 21 possible customers (name matches, domain differs) |
| Enriched | 1,522 lookups succeeded, **22 `moved` domains followed**, 0 failures, 123 skipped for having no domain |
| Second dedupe pass | 2 further duplicates found by the vendor's own company id |
| Contacts | 405 companies tried, 29 had nobody matching a persona, 667 people pages fetched |
| **Monday list** | **300 accounts, 622 contacts** — 100 per BDR, 75 per day, exactly 25 per BDR per day |
| Carried over | 1,258 companies, ranked, for following weeks |
| API cost | ~2,200 calls on a cold run; **0 on the second run** |

Scores run from 97 down to 60 across the 300. All of them are in DACH, all tech or tech-near,
and **none of them already holds ISO 27001** — the deprioritisation works. 66 raised funding in
the last 12 months, 96 are hiring for a security role.

### An unplanned sanity check

The top-ranked company out of 2,978 is **Brandtwerk Software GmbH**, and the three contacts the
pipeline picked for it are **Michael Brandt (CEO)**, **Dr. Jana Kessler (CTO)** and **Tobias
Wendt (Head of IT)**.

That is the company in `call_transcript.md`, and those are exactly the three people in it — Jana
and Tobias were on the call, and Michael is the CEO who signs. The pipeline had no knowledge of
the transcript; it reached that company and those people from the ICP and the personas alone.
The brief says Brandtwerk came from the Task 1 list, so this is independent confirmation that
the scoring and the persona ladder are pointed at the right thing.

### The next-week case, measured

A simulated second export (400 re-exported rows, 120 of them with fields blanked, plus 25 new
companies) run as week 11:

- **300 accounts again**, 0 duplicates, **0 overlap** with the 300 already worked in week 10
- 140 new companies added, 281 updated, 1,308 carried forward from the master table
- **455 API calls** instead of ~2,200, because everything already known came from the cache
- 87 of the 147 companies whose new row had no employee count **kept the count we already had**

Two bugs were found by running it this way rather than reasoning about it, and both are now
regression-tested: companies with no reachable contact were vanishing from every output file,
and a company merged by vendor id accumulated a duplicate source row on each run, which broke
the byte-identical guarantee.

---

## Decisions and trade-offs

**Rules, not an LLM, for all of Task 1.** Every decision here — is this the same company, is it
in the ICP, how does it rank — is checkable against a written rule. Rules are free, instant,
identical on every run, and a BDR can read the reason. An LLM would make all four worse and add
a failure mode. The LLM belongs in Task 2, where the input is free text.

**The domain is the strong key; the name is weak.** Two rows with one domain are one company.
Two rows with *different* domains are never merged on name, however identical the names:
`suedbase.cloud` (Innsbruck, 28 people) and `suedbase.de` (Germany, 4 people) are two
companies, and merging them would delete a prospect and corrupt the survivor. Rows with no
domain attach to a twin only when there is **exactly one** candidate; two candidates means
`ambiguous_name_match` and no guess.

**A second dedupe pass on the vendor's company id.** The vendor's own id is a stronger identity
than anything in the CSV, so when two of our records resolve to the same DataNest company —
usually because one used an old domain and the lookup answered `moved` — they really are one.
This is the only place two records that both had domains may be merged, and only on the
vendor's authority.

**Filter before spending quota.** The vendor allows 10,000 calls a day. Running the free CSV
gates first takes 2,665 companies down to ~1,645 before a single lookup, and people are fetched
only for the top ~400 — enough to fill 300 slots with replacements for the unreachable ones.
A full cold run costs roughly 2,000 calls; the second run costs **zero**.

**Fill gaps, never overwrite.** A value a human put in the CRM export is never replaced by a
vendor value. Where they disagree the record keeps both and raises `conflict_country` or
`conflict_size`. The one exception is precision: when the CSV says `51-200` and the vendor says
`64`, that is the same fact stated more precisely, so the exact number wins and the record is
flagged `size_refined_by_vendor`.

**Hard gates, not low scores.** Country, size, industry, customers and competitors are
exclusions, not penalties. A generous weight should never be able to push a hospital in Poland
into the Monday list. Everything removed is written to `excluded.csv` with its reason.

**Possible customers are held out, not contacted.** A name that matches a customer but a
different domain (`autodata.tech` vs the customer's `autodata.com`) goes to `review.csv` and is
kept *out* of the list. Wrongly contacting a customer costs a relationship; wrongly skipping one
lead costs one lead. 21 companies landed here.

**Old CRM notes are signals, never silent exclusions.** `not interested 2024` is two years old,
so it is a penalty and a visible flag, not a deletion. `already has ISO?` is unconfirmed
hearsay, so it gets a small penalty — the full penalty applies only when the vendor confirms the
certificate. When two merged rows disagree, both notes are kept and `conflicting_crm_notes` is
raised.

**Ranges count as in-range if they overlap at all.** `11-50` is clearly a fit. `1-10` only
touches the edge, so it is kept and ranked low rather than dropped. Unknown size is kept too:
the vendor often fills it, and the score reflects the lower confidence.

**The Monday list is built from everything we know, not just this week's file.** A thin new
export must not shrink the list. Companies that did not fit into last week's capacity are still
good prospects and their enrichment is already paid for, so each run merges the new file into
the master table and ranks the union. Measured: with the master merge the second week produces a
full 300; without it, the same thin file produced 172.

**The capacity number is the deliverable.** 3 BDRs × 25 accounts × 4 days = 300. The list is one
week of work, split per person and per day by a snake draft so every BDR gets a comparable mix
of quality, with everything else ranked in `carried_over.csv`.

**Nothing that passes the gates disappears.** An early version dropped companies with no
reachable contact from every output file; a test caught it. They are now carried over with their
flag, because "one row per real company, ready to import into our CRM" has to mean all of them.

**Determinism.** Ties break on `company_id`, no timestamps are written into any row, and column
order is fixed, so two runs of the same week produce byte-identical files. That is what makes
the "run it twice" rule verifiable instead of a claim.

### What I left out, and why
- **A live Apollo/Clay-style adapter.** The inputs are CSVs by design here; the client already
  handles pagination and rate limits, so a new source is a new `load` function, not new plumbing.
- **Fuzzy name matching** (`rapidfuzz`). Exact normalised keys already recover the real
  duplicates in this data. Fuzzy matching would add false merges — the expensive kind of error —
  and needs a review queue to be safe.
- **Rules in YAML/JSON instead of `config.py`.** More reusable, but `config.py` is already one
  file a colleague can edit, and depth beats breadth.
- **A scheduler.** `python -m gtm task1` is one cron line away from weekly.
- **Logo downloads.** They cost quota and Task 1 does not need them. Task 2 fetches one logo for
  one company.

---

## Assumptions

1. **Today is 4 March 2026** (the brief says so for Task 2; Task 1 uses the same date so both
   agree on "the last 12 months").
2. **Logistics and transport are not a fit.** They are absent from the ICP's fit list, so they
   are treated as out. *This is the assumption I would most like confirmed.*
3. **IT consulting is a fit** (ICP: "IT services"), but **management consulting is not**.
   **E-commerce is not** (ICP: retail). **Banking and insurance are not**, but **fintech is**.
4. **"Automotive Software" is a tech company** by what it builds, while the automotive/TISAX
   urgency signal is detected from the raw label separately — so Brandtwerk-type companies get
   both the tech score and the TISAX signal.
5. **`not interested 2024` accounts may be re-contacted** after two years, ranked lower.
6. **BDR territories are unknown**, so the split is by rank, not by country or language.
7. **Unknown size or country is kept**, because the vendor often supplies it; truly unknown
   stays and is ranked with lower confidence.
8. **`wrong contact` concerns the person, not the company**, so the company stays and contacts
   are re-picked from the vendor.
9. **A company with no vendor record is not contactable this week** — it is carried over, not
   deleted.
10. **A 404 from the vendor is cached**: it is a fact about their data, and re-asking next week
    would spend quota to learn the same thing.

**Questions I would send back** (the brief invites them): which territories to split by; which
source wins when the vendor and the CRM export disagree; whether `not interested 2024` should be
suppressed; and whether logistics is in or out.

---

## Verification

Four independent layers. A bug has to pass all four.

| Layer | Where | Catches |
| --- | --- | --- |
| **Unit tests** | `tests/test_normalize.py`, `test_dedupe.py`, `test_exclude_and_score.py`, `test_contacts.py` | A rule is wrong. Every case is a real value from the actual file |
| **Failure injection** | `tests/test_resilience.py` | The pipeline dies on 429, 503, `moved`, 404 or an exhausted quota |
| **End-to-end** | `tests/test_pipeline.py` | The brief's rules: one row per company, no customers, run-twice, next-week's file |
| **Output verification** | `python -m gtm verify` | The *real* run produced something invalid |

Tests prove the code is right on data I invented and already know the answer to. `verify` proves
the real run is valid on 2,978 rows nobody has checked by hand — you cannot unit-test that, but
you can assert what must be true of it:

counts balance · no customer or competitor in the list · every account passes the ICP gates · no
duplicate domains · every account has a reason · scores descend with rank · exactly one week of
capacity, evenly split · every contact maps to an account and every account is reachable · at
most 3 contacts per company.

The end-to-end dataset is 20 rows in `tests/conftest.py`, one per trap, with the expected result
worked out by hand in the docstring. The fake vendor returns answers in the shape verified
against the real API, and `FakeClient` replaces **only** the network — so the cache, retries and
rate limiter under test are the production code.

**To check the run-twice rule yourself:**
```bash
python -m gtm task1 && cp -r outputs/task1 /tmp/first
python -m gtm task1 && diff -r /tmp/first outputs/task1 --exclude=run.log --exclude=run_summary.json
python -c "import json;print(json.load(open('outputs/task1/run_summary.json'))['api'])"
# -> calls: 0
```

---

## What breaks at 50,000 companies

| What breaks | Why | Fix |
| --- | --- | --- |
| **Enrichment time** | 50,000 lookups at 5/s is **2.8 hours**, and the daily quota is 10,000 | Enrich only what changed (hash each row; skip unchanged), spend quota by score order so the top of the list is always fresh, and spread the rest across days. The cache already makes re-runs free |
| **Dedupe memory and time** | Grouping is O(n) today, but any fuzzy matching would be O(n²) — 1.25 billion comparisons | Block before comparing: only compare companies sharing a domain, a name prefix or a city, then fuzzy-match inside each block |
| **SQLite writes** | One row at a time, with a commit per write | Batch into transactions; move to Postgres when more than one process writes |
| **Everything in memory** | 50,000 records with vendor payloads is ~1 GB | Stream stage by stage, writing each stage to disk — the pipeline is already shaped for it |
| **One process, one machine** | A 3-hour serial run has no checkpoint | Split enrichment into a queue with workers sharing one rate-limit budget; the run becomes resumable |
| **Output usability** | A 50,000-row CSV is not a Monday list | It already is not: the deliverable is 300 rows. The rest belongs in the CRM, not a spreadsheet |

The order I would actually do it in: incremental enrichment first (it removes the 2.8 hours),
then blocking, then Postgres.

## What I would build next, and the impact

1. **Write to the CRM instead of a CSV** (upsert by domain, so re-runs create no duplicates).
   Removes the manual import step and makes the BDRs' list live rather than a file.
2. **Incremental enrichment.** Cuts the weekly run from thousands of calls to a few hundred,
   which is what makes a daily refresh affordable.
3. **Feed outcomes back into the score.** Today the weights are my judgement. With replies and
   meetings per segment, they become measured — the single biggest lever on conversion.
4. **A real intent signal** (job ads, customer security questionnaires, funding news) with a
   "why now" line per account, so the BDR's first sentence writes itself.
5. **Contact verification before handover**, so a BDR never opens a bounced address.

## Where I used AI, and where I did not

| Part | Approach | Why |
| --- | --- | --- |
| Writing this code | **AI-assisted** (Claude), with every decision reviewed and every rule tested | The brief expects AI use. The judgement — which key is strong, what to do with a name-only customer match, what the capacity number implies — is mine, and the tests are where I checked it |
| Normalising, deduping, excluding, scoring, assigning | **Plain code, no LLM** | Every rule is checkable and must be identical on every run. An LLM would be slower, cost money, vary between runs, and could not show a BDR an auditable reason |
| Industry mapping | **Plain code**: an explicit map, plus a keyword fallback | 72 labels are known and mapped; the fallback stops a new label next week from silently losing a good company. An LLM here would be unpredictable on the 73rd label |
| Reading a call transcript and writing the follow-up (Task 2) | **LLM, with code checking its output** | Free text is the one input rules cannot handle. Every fact it extracts must carry a verbatim quote that code finds in the transcript, and dates and numbers are computed in code, not generated |
| Vendor response shapes | **Verified against the running API**, not assumed | The field names, the `moved` answer, the 429 bodies, the `Retry-After` header and the people pagination shape were all read off the real server before any code depended on them |
