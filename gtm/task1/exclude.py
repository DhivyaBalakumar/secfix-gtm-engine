"""Who must never be contacted, and who is outside the ICP.

ICP.md has a "Never contact" section (existing customers, competitors) and a "Not a fit"
section (size, country, industry). Those are hard gates, not low scores: a generous weight
should never be able to push a hospital in Poland into the BDRs' Monday list.

Every exclusion carries a plain-words reason, so "why is company X not in my list?" is always
answerable from excluded.csv instead of by re-reading the code.

This runs twice: once on the CSV data (cheap, before spending API quota) and once after
enrichment, because the vendor can reveal a country, size or industry the CSV did not have.
"""
from gtm import config
from gtm.common.log import LOG
from gtm.task1.normalize import clean_domain, company_key

KEEP, EXCLUDE, REVIEW = "keep", "exclude", "review"


def build_suppression(customers, competitors):
    """-> lookup sets for the two "never contact" lists.

    Customers are matched on domain (certain) and on name (less certain, see classify).
    customers.csv has rows with no domain at all, so the name index is not optional.
    """
    customer_domains, customer_names = {}, {}
    for row in customers:
        name = (row.get("Customer") or "").strip()
        domain = clean_domain(row.get("Domain") or "")
        label = name or domain
        if domain:
            customer_domains[domain] = label
        key = company_key(name)
        if key:
            customer_names.setdefault(key, label)

    competitor_domains, competitor_names = {}, {}
    for row in competitors:
        name = (row.get("Competitor") or "").strip()
        domain = clean_domain(row.get("Domain") or "")
        if domain:
            competitor_domains[domain] = name or domain
        key = company_key(name)
        if key:
            competitor_names.setdefault(key, name or domain)

    return {
        "customer_domains": customer_domains,
        "customer_names": customer_names,
        "competitor_domains": competitor_domains,
        "competitor_names": competitor_names,
    }


def _domains_of(company):
    """Every domain this company is known by, including ones a "moved" lookup revealed."""
    domains = [company.get("domain"), company.get("vendor_domain")]
    domains += company.get("also_known_as", []) or []
    return [d for d in domains if d]


def classify(company, suppression):
    """-> (verdict, reason). Order matters: never-contact rules come before ICP fit."""
    for domain in _domains_of(company):
        if domain in suppression["competitor_domains"]:
            return EXCLUDE, f"competitor ({suppression['competitor_domains'][domain]})"
    if company["name_key"] in suppression["competitor_names"]:
        return EXCLUDE, f"competitor ({suppression['competitor_names'][company['name_key']]})"

    for domain in _domains_of(company):
        if domain in suppression["customer_domains"]:
            return EXCLUDE, f"existing customer ({suppression['customer_domains'][domain]})"

    if company["name_key"] in suppression["customer_names"]:
        label = suppression["customer_names"][company["name_key"]]
        # A name match without a domain match is not proof. If either side has no domain it is
        # almost certainly the same company, so we exclude. If BOTH have domains and they
        # differ, this may be a different company with a similar name -- a human decides,
        # because wrongly contacting a customer costs more than wrongly skipping one lead.
        our_domain = company.get("domain")
        their_domain = next((d for d, name in suppression["customer_domains"].items()
                             if name == label), None)
        if not our_domain or not their_domain:
            return EXCLUDE, f"existing customer by name ({label})"
        return REVIEW, (f"possible existing customer: name matches {label} "
                        f"but domains differ ({our_domain} vs {their_domain})")

    country = company.get("country")
    if country and country not in config.DACH:
        return EXCLUDE, f"outside DACH (country {country})"

    if company.get("industry") == "not_fit":
        return EXCLUDE, f"industry not a fit ({company.get('industry_raw') or 'unknown'})"

    low, high = company.get("employees_low"), company.get("employees_high")
    if low is not None and high is not None:
        # A range counts as in-range if it OVERLAPS the ICP window at all: "11-50" is clearly
        # a fit, and "1-10" only touches the edge, so we keep it and let the score rank it low.
        if high < config.MIN_EMPLOYEES:
            return EXCLUDE, f"too small ({_size_text(low, high)}, ICP is {config.MIN_EMPLOYEES}-{config.MAX_EMPLOYEES})"
        if low > config.MAX_EMPLOYEES:
            return EXCLUDE, f"too large ({_size_text(low, high)}, ICP is {config.MIN_EMPLOYEES}-{config.MAX_EMPLOYEES})"

    return KEEP, ""


def _size_text(low, high):
    if low is None:
        return "size unknown"
    return str(low) if low == high else f"{low}-{high}"


def apply_suppression(companies, suppression, stage):
    """-> (kept, excluded, review). Adds flags for the data we could not check."""
    kept, excluded, review = [], [], []
    for company in companies:
        verdict, reason = classify(company, suppression)
        if verdict == EXCLUDE:
            excluded.append({**company, "excluded_reason": reason, "excluded_at": stage})
        elif verdict == REVIEW:
            review.append({**company, "review_reason": reason, "review_at": stage})
        else:
            flags = set(company.get("flags", []))
            if not company.get("country"):
                flags.add("country_unknown")
            if company.get("employees_low") is None:
                flags.add("size_unknown")
            if company.get("industry") == "unknown":
                flags.add("industry_unknown")
            kept.append({**company, "flags": sorted(flags)})

    LOG.info("%s: kept %s, excluded %s, review %s", stage, len(kept), len(excluded), len(review))
    return kept, excluded, review


def reasons_breakdown(excluded):
    """Counts per reason type, for the run summary. Groups on the text before the bracket."""
    counts = {}
    for row in excluded:
        key = row["excluded_reason"].split(" (")[0]
        counts[key] = counts.get(key, 0) + 1
    return dict(sorted(counts.items()))
