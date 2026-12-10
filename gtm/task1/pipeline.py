"""Task 1, end to end. Read this file first: it is the map of the whole system.

    1  load        the three CSVs
    2  normalise   one clean record per row
    3  dedupe      one record per real company, then merged with the master list we already hold
    4  suppress    customers, competitors, non-DACH, wrong size, wrong industry  [cheap]
    5  pre-score   rank on CSV data alone, to decide who is worth API quota      [cheap]
    6  enrich      DataNest lookup for survivors (cached, retried, quota-aware)  [costs quota]
    7  re-merge    second dedupe pass on the vendor's own company id
    8  re-suppress the vendor may have revealed a country, size or customer match
    9  re-score    with funding, hiring and certification signals
    10 contacts    people for the top candidates, picked by persona              [costs quota]
    11 assign      one week of capacity, split per BDR per day
    12 export      accounts, contacts, carried_over, excluded, review, run_summary

Steps 4-5 before 6 is the whole quota strategy: filtering on free data first means we look up
about 1,600 companies instead of 2,700, and fetch people for about 400 instead of all of them.
"""
from pathlib import Path

from gtm import config
from gtm.common.http import DataNestClient
from gtm.common.log import LOG, RunSummary, setup_logging
from gtm.common.store import Store
from gtm.task1 import assign as assign_mod
from gtm.task1 import contacts as contacts_mod
from gtm.task1 import dedupe as dedupe_mod
from gtm.task1 import enrich as enrich_mod
from gtm.task1 import exclude as exclude_mod
from gtm.task1 import export as export_mod
from gtm.task1 import load, score
from gtm.task1.normalize import normalize_row


def run(companies_path, customers_path, competitors_path, out_dir,
        client=None, store=None, week=None, today=None, state_db=None):
    """Runs Task 1 and returns the run summary as a dict.

    `client` and `store` are injectable so the tests can run the whole pipeline against a fake
    vendor and a temporary database, with no network and no shared state.
    """
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    setup_logging(out_dir / "run.log")

    today = today or config.TODAY
    week = week or assign_mod.week_id(today)
    summary = RunSummary()
    summary.set("run", week=week, today=str(today))

    owns_store = store is None
    store = store or Store(state_db or config.STATE_DB)
    client = client or DataNestClient(store=store, summary=summary)

    try:
        # ---- 1. load ----
        company_rows = load.read_companies(companies_path)
        customers = load.read_customers(customers_path)
        competitors = load.read_competitors(competitors_path)
        summary.set("load", company_rows=len(company_rows), customers=len(customers),
                    competitors=len(competitors))

        # ---- 2. normalise ----
        records = [normalize_row(row, index) for index, row in enumerate(company_rows)]
        summary.set("normalise",
                    rows=len(records),
                    with_domain=sum(1 for r in records if r["domain"]),
                    without_domain=sum(1 for r in records if not r["domain"]),
                    country_known=sum(1 for r in records if r["country"]),
                    size_known=sum(1 for r in records if r["employees_low"] is not None))
        summary.log_stage("normalise")

        # ---- 3. dedupe, then merge with everything we already know ----
        companies, dedupe_stats = dedupe_mod.dedupe(records)
        summary.set("dedupe", **dedupe_stats)

        known = store.all_companies()
        companies, master_stats = dedupe_mod.merge_with_master(known, companies)
        summary.set("master", **master_stats)

        # ---- 4. suppress (cheap, on CSV data) ----
        suppression = exclude_mod.build_suppression(customers, competitors)
        kept, excluded, review = exclude_mod.apply_suppression(companies, suppression, "csv")
        summary.set("suppress_csv", kept=len(kept), excluded=len(excluded), review=len(review),
                    by_reason=exclude_mod.reasons_breakdown(excluded))

        # ---- 5. pre-score ----
        kept = score.score_all(kept)
        summary.set("pre_score", scored=len(kept),
                    top_score=kept[0]["score"] if kept else 0)

        # ---- 6. enrich ----
        kept, enrich_stats = enrich_mod.enrich(kept, client, summary)

        # ---- 7. second dedupe, on the vendor's identity ----
        kept, collapsed = dedupe_mod.merge_by_vendor_id(kept)
        summary.set("dedupe_vendor", merged_by_vendor_id=collapsed, companies=len(kept))

        # ---- 8. re-suppress with what the vendor told us ----
        kept, excluded_post, review_post = exclude_mod.apply_suppression(
            kept, suppression, "after_enrichment")
        excluded += excluded_post
        review += review_post
        summary.set("suppress_enriched", kept=len(kept), newly_excluded=len(excluded_post),
                    newly_review=len(review_post),
                    by_reason=exclude_mod.reasons_breakdown(excluded_post))

        # ---- 9. re-score ----
        ranked = score.score_all(kept)
        summary.set("score", scored=len(ranked),
                    top_score=ranked[0]["score"] if ranked else 0,
                    median_score=ranked[len(ranked) // 2]["score"] if ranked else 0)

        # ---- 10. contacts ----
        already = store.assignments_before_week(week)
        # Only companies we could actually hand out are worth paying for people lookups.
        candidates = [c for c in ranked if c["company_id"] not in already]
        target = int(config.WEEKLY_CAPACITY * config.CONTACT_SEARCH_BUFFER)
        with_contacts, contact_rows, contact_stats = contacts_mod.collect_contacts(
            candidates, client, target, summary)

        # ---- 11. assign ----
        assigned, carried = assign_mod.assign(with_contacts, candidates, already, week)
        store.save_assignments(week, assigned)
        summary.set("assign", assigned=len(assigned), carried_over=len(carried),
                    already_worked_skipped=len(already),
                    per_bdr={str(b): sum(1 for a in assigned if a["bdr"] == b)
                             for b in range(1, config.BDRS + 1)},
                    per_day={str(d): sum(1 for a in assigned if a["day"] == d)
                             for d in range(1, config.DAYS_PER_WEEK + 1)})

        # ---- 12. export, then persist state ----
        # Files first, state second: if the export fails we have not recorded assignments that
        # nobody can see, so a re-run is clean.
        contacts_for_accounts = {a["company_id"] for a in assigned}
        files = export_mod.export(
            out_dir, assigned,
            [c for c in contact_rows if c["company_id"] in contacts_for_accounts],
            carried, excluded, review)

        added, updated = store.upsert_companies(ranked, str(today))
        summary.set("state", companies_added=added, companies_updated=updated,
                    assignments_saved=len(assigned))
        summary.set("api", calls=client.calls, cache_hits=client.cache_hits,
                    quota_remaining=client.quota_remaining)

        summary.write(out_dir / "run_summary.json")
        LOG.info("done: %s accounts, %s contacts, %s API calls (%s cache hits)",
                 len(assigned), len([c for c in contact_rows if c["company_id"] in {a["company_id"] for a in assigned}]),
                 client.calls, client.cache_hits)
        return summary.data

    finally:
        if owns_store:
            store.close()
