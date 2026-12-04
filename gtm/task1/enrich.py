"""Fill gaps from the DataNest vendor API.

Two rules from the brief shape this file:

  "your system adds and updates, without duplicates and without overwriting good data"
      -> we FILL GAPS. A value already in the CRM export is never replaced by a vendor value.
         Where the two disagree we keep both and raise a flag, because a human typed one of
         them and silently picking a winner is how CRMs rot.

  "Run it twice in a row: no duplicates and no unnecessary API calls"
      -> every answer is cached by the client, including 404s, so the second run calls nothing.

The quota is a budget (10,000/day), so only companies that survived the cheap CSV filters get
looked up, and we never look up a company that has no domain -- the endpoint needs one.
"""
from gtm.common.http import QuotaExceeded
from gtm.common.log import LOG

# A "moved" answer points at a new domain. We follow it once: following a chain further risks
# a loop, and one hop covers every case in this data.
MAX_MOVE_HOPS = 1


def _apply_vendor_company(company, vendor):
    """Merge one vendor profile into our record, filling gaps and flagging disagreements."""
    flags = set(company.get("flags", []))

    company["vendor_id"] = vendor.get("id")
    company["vendor_domain"] = vendor.get("domain")
    company["vendor_name"] = vendor.get("name")
    company["vendor_industry"] = vendor.get("industry") or ""
    company["vendor_country"] = vendor.get("country_code") or ""
    company["vendor_employees"] = vendor.get("employee_count")
    company["certifications"] = vendor.get("certifications") or []
    company["last_funding"] = vendor.get("last_funding")
    company["open_roles"] = vendor.get("open_roles") or []
    company["logo_url"] = vendor.get("logo_url")
    company["founded_year"] = vendor.get("founded_year")
    company["enriched"] = True

    # ---- country: the CSV value stands; the vendor only fills a blank ----
    vendor_country = company["vendor_country"]
    if not company.get("country") and vendor_country:
        company["country"] = vendor_country
        flags.add("country_from_vendor")
    elif vendor_country and company.get("country") and vendor_country != company["country"]:
        flags.add("conflict_country")

    if not company.get("city") and vendor.get("city"):
        company["city"] = vendor["city"]

    # ---- employees ----
    low, high = company.get("employees_low"), company.get("employees_high")
    exact = company["vendor_employees"]
    if exact is not None:
        if low is None:
            company["employees_low"] = company["employees_high"] = exact
            flags.add("size_from_vendor")
        elif low != high:
            # The CSV only had a band ("51-200"). An exact number inside that band is the same
            # fact, more precisely stated, so it is a gap filled rather than data overwritten.
            if low <= exact <= high:
                company["employees_low"] = company["employees_high"] = exact
                flags.add("size_refined_by_vendor")
            else:
                flags.add("conflict_size")
        elif low != exact:
            flags.add("conflict_size")

    # ---- industry: our category stands unless we had none ----
    from gtm.task1.normalize import map_industry
    if company.get("industry") == "unknown" and company["vendor_industry"]:
        mapped = map_industry(company["vendor_industry"])
        if mapped != "unknown":
            company["industry"] = mapped
            flags.add("industry_from_vendor")

    company["flags"] = sorted(flags)
    return company


def enrich(companies, client, summary):
    """Looks each company up and merges the answer in. Returns (companies, stats).

    Never raises: a company that cannot be enriched keeps its CSV data, gains a flag, and the
    run continues. That is the brief's "your pipeline keeps going and logs what happened".
    """
    stats = {"attempted": 0, "ok": 0, "moved": 0, "not_found": 0,
             "invalid_domain": 0, "failed": 0, "skipped_no_domain": 0, "skipped_quota": 0}
    quota_gone = False

    for company in companies:
        domain = company.get("domain")
        if not domain:
            company["flags"] = sorted(set(company.get("flags", [])) | {"cannot_enrich_no_domain"})
            stats["skipped_no_domain"] += 1
            continue
        if quota_gone:
            company["flags"] = sorted(set(company.get("flags", [])) | {"not_enriched_quota"})
            stats["skipped_quota"] += 1
            continue

        stats["attempted"] += 1
        try:
            status, body = client.lookup_company(domain)
            hops = 0
            while (status == 200 and body and body.get("status") == "moved"
                   and hops < MAX_MOVE_HOPS):
                new_domain = body.get("new_domain")
                if not new_domain:
                    break
                stats["moved"] += 1
                company["flags"] = sorted(set(company.get("flags", [])) | {"domain_moved"})
                company["moved_from"] = domain
                LOG.debug("%s moved to %s", domain, new_domain)
                status, body = client.lookup_company(new_domain)
                hops += 1

            if status == 200 and body and body.get("status") == "ok":
                _apply_vendor_company(company, body["company"])
                stats["ok"] += 1
            elif status == 404:
                company["flags"] = sorted(set(company.get("flags", [])) | {"not_in_vendor_data"})
                stats["not_found"] += 1
            elif status == 400:
                # The vendor rejected our domain, which means OUR cleaning produced something
                # it will not accept. Worth flagging loudly: it is a bug in us, not in them.
                company["flags"] = sorted(set(company.get("flags", [])) | {"vendor_rejected_domain"})
                LOG.warning("vendor rejected domain %r (check clean_domain)", domain)
                stats["invalid_domain"] += 1
            else:
                company["flags"] = sorted(set(company.get("flags", [])) | {"enrichment_failed"})
                stats["failed"] += 1

        except QuotaExceeded:
            quota_gone = True
            company["flags"] = sorted(set(company.get("flags", [])) | {"not_enriched_quota"})
            stats["skipped_quota"] += 1

    if summary:
        summary.set("enrich", **stats)
    LOG.info("enrich: ok=%s moved=%s not_found=%s failed=%s no_domain=%s quota_skipped=%s",
             stats["ok"], stats["moved"], stats["not_found"], stats["failed"],
             stats["skipped_no_domain"], stats["skipped_quota"])
    return companies, stats
