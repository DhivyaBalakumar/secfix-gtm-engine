"""One row per real company (brief: "Clean the company list: one row per real company").

Two keys, used in strict order:

  strong  the domain. Two rows with the same domain are the same company.
  weak    name + country, used ONLY for rows that have no domain at all.

The rule that matters: two rows that BOTH have domains are never merged, even with identical
names. suedbase.cloud (Innsbruck, 28 people) and suedbase.de (Germany, ~4 people) share a
name key and are two different companies. Merging them would delete a real prospect and
corrupt the survivor's data.

Merging is survivorship, not overwriting: for each field we pick the best available value and
keep every note and source row, so nothing in the input is silently lost.
"""
import collections

from gtm.common.log import LOG


def _most_common(values):
    """Most frequent non-empty value; ties broken by the longer string for stability."""
    values = [v for v in values if v]
    if not values:
        return ""
    counts = collections.Counter(values)
    best = max(counts.items(), key=lambda kv: (kv[1], len(kv[0]), kv[0]))
    return best[0]


def _pick_employees(records):
    """Exact beats range beats unknown.

    Among several exact values we take the most common, and break ties with the larger number:
    these exports span years, and a company is more likely to have grown than shrunk.
    """
    exact = [(r["employees_low"], r["employees_high"]) for r in records
             if r["employees_low"] is not None and r["employees_low"] == r["employees_high"]]
    ranges = [(r["employees_low"], r["employees_high"]) for r in records
              if r["employees_low"] is not None and r["employees_low"] != r["employees_high"]]
    for candidates in (exact, ranges):
        if candidates:
            counts = collections.Counter(candidates)
            return max(counts.items(), key=lambda kv: (kv[1], kv[0][1]))[0]
    return (None, None)


def _pick_industry(records):
    """Most common real category. "unknown" only wins if nothing else is available."""
    known = [r["industry"] for r in records if r["industry"] != "unknown"]
    if not known:
        return "unknown"
    counts = collections.Counter(known)
    return max(counts.items(), key=lambda kv: (kv[1], kv[0]))[0]


def merge_group(records):
    """Several cleaned rows for one company -> one company record."""
    records = sorted(records, key=lambda r: r["source_rows"][0])
    low, high = _pick_employees(records)
    domain = _most_common([r["domain"] for r in records])
    name = _most_common([r["name"] for r in records])
    country = _most_common([r["country"] for r in records])

    notes = sorted({r["crm_note"] for r in records if r["crm_note"]})
    sources = sorted({r["crm_source"] for r in records if r["crm_source"]})
    flags = sorted({f for r in records for f in r["flags"]})

    if len(notes) > 1:
        # e.g. one row says "hot lead (old)", another "not interested 2024". A human should
        # see that, so we keep both notes and say so rather than picking one.
        flags.append("conflicting_crm_notes")

    merged = {
        "company_id": records[0]["company_id"],
        "name": name,
        "name_key": _most_common([r["name_key"] for r in records]),
        "domain": domain,
        "country": country,
        "city": _most_common([r["city"] for r in records]),
        "employees_low": low,
        "employees_high": high,
        "industry": _pick_industry(records),
        "industry_raw": _most_common([r["industry_raw"] for r in records]),
        "crm_notes": notes,
        "crm_sources": sources,
        "source_rows": sorted({i for r in records for i in r["source_rows"]}),
        "merged_from": len(records),
        "flags": sorted(set(flags)),
    }
    if not domain:
        merged["flags"] = sorted(set(merged["flags"]) | {"no_domain"})
    return merged


def dedupe(records):
    """list of cleaned rows -> (companies, stats)."""
    by_domain = collections.OrderedDict()
    without_domain = []
    for record in records:
        if record["domain"]:
            by_domain.setdefault(record["domain"], []).append(record)
        else:
            without_domain.append(record)

    # Index the domain groups by their name key so a domain-less row can find its company.
    index = collections.defaultdict(set)
    for domain, group in by_domain.items():
        for member in group:
            if member["name_key"]:
                index[member["name_key"]].add(domain)

    attached = ambiguous = standalone = 0
    extra_groups = collections.OrderedDict()

    for record in without_domain:
        candidates = index.get(record["name_key"], set())
        compatible = []
        for domain in candidates:
            countries = {m["country"] for m in by_domain[domain] if m["country"]}
            if not countries or not record["country"] or record["country"] in countries:
                compatible.append(domain)

        if len(compatible) == 1:
            by_domain[compatible[0]].append(record)
            attached += 1
        else:
            if len(compatible) > 1:
                # The same name at two different domains: we cannot tell which company this
                # row belongs to, so we keep it separate and flag it instead of guessing.
                record["flags"] = sorted(set(record["flags"]) | {"ambiguous_name_match"})
                ambiguous += 1
            else:
                standalone += 1
            extra_groups.setdefault(record["company_id"], []).append(record)

    companies = [merge_group(group) for group in by_domain.values()]
    companies += [merge_group(group) for group in extra_groups.values()]

    stats = {
        "rows_in": len(records),
        "companies_out": len(companies),
        "rows_merged_away": len(records) - len(companies),
        "domain_groups": len(by_domain),
        "no_domain_attached_by_name": attached,
        "no_domain_standalone": standalone,
        "no_domain_ambiguous": ambiguous,
    }
    LOG.info("dedupe: %s rows -> %s companies (%s merged away)",
             stats["rows_in"], stats["companies_out"], stats["rows_merged_away"])
    return companies, stats


def merge_by_vendor_id(companies):
    """Second dedupe pass, after enrichment.

    The vendor's own company id is a stronger identity than anything in the CSV: when two of
    our records resolve to the same DataNest company (usually because one used an old domain
    and the lookup answered "moved"), they really are one company. This is the only place
    where two records that both had domains may be merged, and only on the vendor's authority.
    """
    by_vendor = collections.OrderedDict()
    passthrough = []
    for company in companies:
        vendor_id = company.get("vendor_id")
        if vendor_id:
            by_vendor.setdefault(vendor_id, []).append(company)
        else:
            passthrough.append(company)

    merged = []
    collapsed = 0
    for group in by_vendor.values():
        if len(group) == 1:
            merged.append(group[0])
            continue
        collapsed += len(group) - 1
        # Keep the record the vendor itself considers canonical (its domain matches).
        group.sort(key=lambda c: (c.get("domain") != c.get("vendor_domain"),
                                  c["source_rows"][0]))
        winner, losers = group[0], group[1:]
        winner = dict(winner)
        winner["source_rows"] = sorted({i for c in group for i in c["source_rows"]})
        winner["merged_from"] = len(winner["source_rows"])
        winner["also_known_as"] = sorted({c["domain"] for c in losers if c.get("domain")})
        winner["crm_notes"] = sorted({n for c in group for n in c.get("crm_notes", [])})
        winner["crm_sources"] = sorted({s for c in group for s in c.get("crm_sources", [])})
        winner["flags"] = sorted(set(winner.get("flags", [])) | {"merged_by_vendor_id"})
        merged.append(winner)

    if collapsed:
        LOG.info("vendor-id pass merged %s further duplicate records", collapsed)
    return merged + passthrough, collapsed


def merge_with_master(known, this_week):
    """Combine what we already know with the companies in this week's file.

    The Monday list must be built from EVERYTHING we know, not only from the newest export.
    Last week's file produced hundreds of good companies that did not fit into one week of
    capacity; forgetting them because they are absent from this week's download would hand the
    BDRs a thinner list every week and waste the enrichment we already paid for.

    `known` is the master table (company_id -> record), `this_week` is the freshly deduped list.
    Merging is gap-filling in both directions: a new row never replaces a value we already have,
    and a value we already have never hides a new one. -> (companies, stats)
    """
    merged = {}
    stats = {"known": len(known), "this_week": len(this_week),
             "added": 0, "updated": 0, "carried_from_master": 0}

    for company_id, record in known.items():
        merged[company_id] = dict(record)

    for company in this_week:
        company_id = company["company_id"]
        existing = merged.get(company_id)
        if existing is None:
            merged[company_id] = dict(company, first_seen_in="this_week")
            stats["added"] += 1
            continue

        combined = dict(existing)
        # Scalars: only fill a blank. "without overwriting good data" from the brief.
        for field in ("name", "domain", "country", "city", "industry_raw", "vendor_industry"):
            if not combined.get(field) and company.get(field):
                combined[field] = company[field]

        # Size: an exact number is better than a band, and a band is better than nothing.
        new_low, new_high = company.get("employees_low"), company.get("employees_high")
        old_low, old_high = combined.get("employees_low"), combined.get("employees_high")
        if new_low is not None:
            new_is_exact = new_low == new_high
            old_is_exact = old_low is not None and old_low == old_high
            if old_low is None or (new_is_exact and not old_is_exact):
                combined["employees_low"], combined["employees_high"] = new_low, new_high

        if combined.get("industry") in (None, "", "unknown") and company.get("industry"):
            combined["industry"] = company["industry"]

        # Lists are unions: a note or a source seen once is never lost.
        for field in ("crm_notes", "crm_sources", "flags"):
            combined[field] = sorted(set(combined.get(field) or []) | set(company.get(field) or []))
        combined["source_rows"] = sorted(set(combined.get("source_rows") or [])
                                         | set(company.get("source_rows") or []))
        combined["merged_from"] = len(combined["source_rows"]) or 1
        combined["seen_this_week"] = True

        merged[company_id] = combined
        stats["updated"] += 1

    stats["carried_from_master"] = len(known) - stats["updated"]
    stats["companies_out"] = len(merged)
    LOG.info("master merge: %s known + %s this week -> %s companies "
             "(%s new, %s updated, %s carried forward)",
             stats["known"], stats["this_week"], stats["companies_out"],
             stats["added"], stats["updated"], stats["carried_from_master"])
    return list(merged.values()), stats
