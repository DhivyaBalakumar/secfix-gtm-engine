"""Turn a ranked list into Monday morning.

The brief hides the most important number in a sentence about the team: "3 BDRs. Each BDR can
start about 25 new accounts per day ... 4 days a week for new accounts. Keep this in mind when
you decide what the list on Monday morning looks like."

3 x 25 x 4 = 300. So the deliverable is not 3,000 ranked rows: it is one week of work, split
per person and per day, with everything else kept in rank order behind it.

Accounts a BDR started in an earlier week are never handed out again -- that is what makes the
"new file next week" case safe.
"""
from gtm import config
from gtm.common.log import LOG


def week_id(day):
    """ISO year-week, e.g. "2026-W10". Used as the assignment key so re-running the same week
    is idempotent while next week still excludes everything already worked."""
    iso = day.isocalendar()
    return f"{iso[0]}-W{iso[1]:02d}"


def assign(contactable, all_ranked, already_assigned, week,
           bdrs=None, per_day=None, days=None):
    """-> (assigned, carried_over).

    `contactable` are the ranked companies we found a usable contact for; only those can be
    handed to a BDR. `all_ranked` is every company that survived the ICP gates, and everything
    in it that was not assigned is carried over -- including companies with no reachable
    contact, which keep their flag and their reason. Nothing that passed the gates may vanish
    from the deliverables just because the vendor had no person for it.

    The split is a snake draft by rank: account 1 -> BDR 1, account 2 -> BDR 2, account 3 ->
    BDR 3, account 4 -> BDR 1 ... so every BDR gets a comparable mix of quality instead of one
    of them getting the whole top of the list.
    """
    bdrs = bdrs or config.BDRS
    per_day = per_day or config.ACCOUNTS_PER_BDR_PER_DAY
    days = days or config.DAYS_PER_WEEK
    capacity = bdrs * per_day * days
    per_day_total = bdrs * per_day

    fresh = [a for a in contactable if a["company_id"] not in already_assigned]
    skipped = len(contactable) - len(fresh)

    assigned = []
    for index, account in enumerate(fresh[:capacity]):
        account = dict(account)
        account["rank"] = index + 1
        account["day"] = index // per_day_total + 1
        account["bdr"] = index % bdrs + 1
        account["week"] = week
        assigned.append(account)

    assigned_ids = {a["company_id"] for a in assigned}
    carried = [dict(company, rank=len(assigned) + index + 1, day=None, bdr=None, week=None)
               for index, company in enumerate(
                   company for company in all_ranked
                   if company["company_id"] not in assigned_ids
                   and company["company_id"] not in already_assigned)]

    LOG.info("assign: %s accounts for %s (%s per BDR per day), %s carried over, "
             "%s skipped as already worked", len(assigned), week, per_day, len(carried), skipped)
    return assigned, carried
