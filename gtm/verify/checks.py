"""Checks that run against the OUTPUT files, not the code.

Tests prove the code is right on data I invented. These prove the real run produced something
valid on data nobody has checked by hand. Both are needed: you cannot unit-test "the actual
2,978-row file produced 300 usable accounts", but you can assert what must be true of it.

Each check returns a list of problem strings. An empty list means it passed.
"""
from gtm import config
from gtm.task1.normalize import clean_domain, company_key


def check_counts_balance(data):
    """Every row of the input must be accounted for somewhere."""
    problems = []
    summary = data["summary"]
    rows = summary["load"]["company_rows"]
    dedupe = summary["dedupe"]
    if dedupe["rows_in"] != rows:
        problems.append(f"dedupe saw {dedupe['rows_in']} rows but {rows} were loaded")
    if dedupe["companies_out"] + dedupe["rows_merged_away"] != rows:
        problems.append(
            f"{dedupe['companies_out']} companies + {dedupe['rows_merged_away']} merged "
            f"!= {rows} rows")

    # The master merge adds everything we already knew, so suppression runs over the union of
    # this week's file and the master table -- not over this week's file alone.
    master = summary.get("master")
    if master:
        if master["known"] + master["added"] != master["companies_out"]:
            problems.append(
                f"master merge: {master['known']} known + {master['added']} new "
                f"!= {master['companies_out']} companies")
        if master["this_week"] != dedupe["companies_out"]:
            problems.append(
                f"master merge saw {master['this_week']} companies this week "
                f"but dedupe produced {dedupe['companies_out']}")
    expected = master["companies_out"] if master else dedupe["companies_out"]

    csv_stage = summary["suppress_csv"]
    total = csv_stage["kept"] + csv_stage["excluded"] + csv_stage["review"]
    if total != expected:
        problems.append(f"suppression accounted for {total} of {expected} companies")
    return problems


def check_no_customers_or_competitors(data):
    """ICP.md "Never contact". The one rule where a mistake costs a relationship."""
    problems = []
    customer_domains = {clean_domain(r.get("Domain", "")) for r in data["customers"]}
    customer_names = {company_key(r.get("Customer", "")) for r in data["customers"]}
    competitor_domains = {clean_domain(r.get("Domain", "")) for r in data["competitors"]}
    competitor_names = {company_key(r.get("Competitor", "")) for r in data["competitors"]}
    customer_domains.discard("")
    competitor_domains.discard("")

    for row in data["accounts"]:
        domain = row.get("domain", "")
        key = company_key(row.get("name", ""))
        if domain and domain in customer_domains:
            problems.append(f"account {row['company_id']} is an existing customer")
        if domain and domain in competitor_domains:
            problems.append(f"account {row['company_id']} is a competitor")
        if key and key in competitor_names:
            problems.append(f"account {row['company_id']} matches a competitor name")
        if key and key in customer_names and domain not in customer_domains:
            problems.append(f"account {row['company_id']} matches a customer name "
                            f"and should have gone to review.csv")
    return problems


def check_icp_gates(data):
    """No account may break a hard ICP rule, whatever its score."""
    problems = []
    for row in data["accounts"]:
        country = row.get("country", "")
        if country and country not in config.DACH:
            problems.append(f"account {row['company_id']} is in {country}, outside DACH")
        if row.get("industry") == "not_fit":
            problems.append(f"account {row['company_id']} has a not_fit industry")
        low, high = _int(row.get("employees_low")), _int(row.get("employees_high"))
        if low is not None and high is not None:
            if high < config.MIN_EMPLOYEES or low > config.MAX_EMPLOYEES:
                problems.append(f"account {row['company_id']} has {low}-{high} employees, "
                                f"outside {config.MIN_EMPLOYEES}-{config.MAX_EMPLOYEES}")
    return problems


def check_no_duplicate_domains(data):
    """Brief: "one row per real company"."""
    problems = []
    for key in ("domain", "company_id"):
        seen = {}
        for row in data["accounts"]:
            value = row.get(key, "")
            if not value:
                continue
            if value in seen:
                problems.append(f"{key} {value} appears twice in accounts.csv")
            seen[value] = True
    return problems


def check_every_account_has_a_reason(data):
    """Brief: "show the reason in plain words"."""
    return [f"account {row['company_id']} has no reason"
            for row in data["accounts"] if not (row.get("reason") or "").strip()]


def check_scores_are_ordered(data):
    """rank 1 must be the best-scoring account: a list in the wrong order is worse than none."""
    problems = []
    previous = None
    for row in sorted(data["accounts"], key=lambda r: _int(r.get("rank")) or 0):
        current = _int(row.get("score"))
        if previous is not None and current is not None and current > previous:
            problems.append(f"account at rank {row.get('rank')} scores {current}, "
                            f"higher than the one before it ({previous})")
        previous = current
    return problems


def check_capacity_split(data):
    """3 BDRs x 25 accounts x 4 days, evenly split. The brief's hidden number."""
    problems = []
    accounts = data["accounts"]
    expected = config.WEEKLY_CAPACITY
    if len(accounts) > expected:
        problems.append(f"{len(accounts)} accounts exceed one week of capacity ({expected})")

    per_bdr, per_day, per_pair = {}, {}, {}
    for row in accounts:
        bdr, day = row.get("bdr"), row.get("day")
        per_bdr[bdr] = per_bdr.get(bdr, 0) + 1
        per_day[day] = per_day.get(day, 0) + 1
        per_pair[(bdr, day)] = per_pair.get((bdr, day), 0) + 1

    if len(accounts) == expected:
        for bdr, count in sorted(per_bdr.items()):
            if count != config.ACCOUNTS_PER_BDR_PER_DAY * config.DAYS_PER_WEEK:
                problems.append(f"BDR {bdr} has {count} accounts, expected "
                                f"{config.ACCOUNTS_PER_BDR_PER_DAY * config.DAYS_PER_WEEK}")
        for pair, count in sorted(per_pair.items(), key=lambda kv: str(kv[0])):
            if count != config.ACCOUNTS_PER_BDR_PER_DAY:
                problems.append(f"BDR {pair[0]} on day {pair[1]} has {count} accounts, "
                                f"expected {config.ACCOUNTS_PER_BDR_PER_DAY}")
    return problems


def check_contacts_resolve(data):
    """Every contact belongs to an account, and every account is reachable."""
    problems = []
    account_ids = {row["company_id"] for row in data["accounts"]}
    contact_ids = {row["company_id"] for row in data["contacts"]}

    for row in data["contacts"]:
        if row["company_id"] not in account_ids:
            problems.append(f"contact {row.get('email')} belongs to no account")
        if (row.get("email_status") or "").lower() == "invalid":
            problems.append(f"contact {row.get('email')} has an invalid email")
    for company_id in sorted(account_ids - contact_ids):
        problems.append(f"account {company_id} has no contact")
    return problems


def check_contacts_per_company(data):
    """personas.md: "1-3 good contacts per company are enough"."""
    counts = {}
    for row in data["contacts"]:
        counts[row["company_id"]] = counts.get(row["company_id"], 0) + 1
    return [f"account {cid} has {n} contacts, more than {config.CONTACTS_PER_COMPANY}"
            for cid, n in sorted(counts.items()) if n > config.CONTACTS_PER_COMPANY]


def _int(value):
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return None


ALL_CHECKS = [
    check_counts_balance,
    check_no_customers_or_competitors,
    check_icp_gates,
    check_no_duplicate_domains,
    check_every_account_has_a_reason,
    check_scores_are_ordered,
    check_capacity_split,
    check_contacts_resolve,
    check_contacts_per_company,
]
