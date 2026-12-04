"""Find 1-3 good contacts per company (personas.md).

Three things make a contact good, in this order:

  1. the right job, for this company's size   (personas.md has a different ladder for each)
  2. still at the company                     (the vendor says; "not every person is current")
  3. a usable email                           (verified > catch_all > unknown; never invalid)

People come 10 per page and every page costs quota, so we stop as soon as we have enough.
That is the pagination pattern: loop while there is a next page AND we still need people.
"""
from gtm import config
from gtm.common.http import QuotaExceeded
from gtm.common.log import LOG


def _effective_size(company):
    low, high = company.get("employees_low"), company.get("employees_high")
    if low is None or high is None:
        return None
    return (low + high) / 2


def persona_ladder(company):
    """personas.md: a different ladder for small and large companies.

    With an unknown size we use the small-company ladder, because the median company in this
    list is well under 100 people, so it is the better guess.
    """
    size = _effective_size(company)
    if size is not None and size > config.PERSONA_SIZE_SPLIT:
        return config.PERSONAS_LARGE
    return config.PERSONAS_SMALL


def match_persona(title, ladder):
    """-> (rank, persona name) or None. Lower rank is a better contact."""
    if not title:
        return None
    text = title.lower()
    if any(word in text for word in config.TITLE_BLOCKLIST):
        return None                      # assistants, interns, sales, marketing, HR
    for rank, persona, keywords in ladder:
        if any(keyword in text for keyword in keywords):
            return rank, persona
    return None                          # a real job, but not one we sell to


def rank_people(company, people):
    """-> the usable people, best first, each annotated with why it was picked."""
    ladder = persona_ladder(company)
    candidates = []
    for person in people:
        if not person.get("still_at_company"):
            continue
        status = (person.get("email_status") or "unknown").lower()
        if status in config.EMAIL_STATUS_UNUSABLE:
            continue
        matched = match_persona(person.get("title"), ladder)
        if matched is None:
            continue
        rank, persona = matched
        candidates.append({
            "company_id": company["company_id"],
            "company": company["name"],
            "domain": company.get("domain", ""),
            "person_id": person.get("id"),
            "first_name": person.get("first_name", ""),
            "last_name": person.get("last_name", ""),
            "title": person.get("title", ""),
            "email": person.get("email", ""),
            "email_status": status,
            "linkedin_url": person.get("linkedin_url") or "",
            "last_verified_days_ago": person.get("last_verified_days_ago"),
            "persona": persona,
            "persona_rank": rank,
            "why": f"{persona} for a {_size_label(company)} company; email {status}",
        })

    candidates.sort(key=lambda c: (
        c["persona_rank"],
        config.EMAIL_STATUS_RANK.get(c["email_status"], 9),
        c["last_verified_days_ago"] if c["last_verified_days_ago"] is not None else 9999,
        c["person_id"] or "",
    ))
    return candidates


def _size_label(company):
    size = _effective_size(company)
    if size is None:
        return "small"
    return "larger" if size > config.PERSONA_SIZE_SPLIT else "small"


def fetch_contacts(company, client, wanted=None):
    """Page through the vendor's people until we have enough. -> (contacts, pages, note)."""
    wanted = wanted or config.CONTACTS_PER_COMPANY
    vendor_id = company.get("vendor_id")
    if not vendor_id:
        return [], 0, "no vendor record"

    found, page, pages = [], 1, 0
    seen_ids = set()
    while True:
        try:
            status, body = client.get_people(vendor_id, page=page)
        except QuotaExceeded:
            return found[:wanted], pages, "stopped: vendor quota exhausted"
        pages += 1
        if status != 200 or not body:
            return found[:wanted], pages, f"people lookup failed (status {status})"

        people = [p for p in body.get("data", []) if p.get("id") not in seen_ids]
        seen_ids.update(p.get("id") for p in people)
        found.extend(rank_people(company, people))

        # Re-sort across pages: page 2 can hold a better persona than page 1.
        found.sort(key=lambda c: (c["persona_rank"],
                                  config.EMAIL_STATUS_RANK.get(c["email_status"], 9),
                                  c["last_verified_days_ago"] or 9999))
        # Stop early once we have what we need: every extra page costs quota.
        if len(found) >= wanted or not body.get("next_page"):
            break
        page = body["next_page"]

    note = "" if found else "no contact matching our personas"
    return found[:wanted], pages, note


def collect_contacts(ranked_companies, client, target_count, summary):
    """Walk the ranked list until `target_count` companies have at least one usable contact.

    A company nobody can be reached at is useless to a BDR, so it is flagged and the next
    company takes its slot. We only pay for people lookups while we still need accounts.
    """
    accounts, contacts, stats = [], [], {
        "companies_tried": 0, "people_pages": 0,
        "no_contact": 0, "accounts_with_contacts": 0,
    }

    for company in ranked_companies:
        if len(accounts) >= target_count:
            break
        if not company.get("vendor_id"):
            company["flags"] = sorted(set(company.get("flags", [])) | {"no_contacts_no_vendor_record"})
            stats["no_contact"] += 1
            continue

        stats["companies_tried"] += 1
        found, pages, note = fetch_contacts(company, client)
        stats["people_pages"] += pages

        if not found:
            company["flags"] = sorted(set(company.get("flags", [])) | {"no_usable_contact"})
            company["contact_note"] = note
            stats["no_contact"] += 1
            continue

        company["contact_count"] = len(found)
        company["primary_contact"] = f"{found[0]['first_name']} {found[0]['last_name']}".strip()
        company["primary_contact_title"] = found[0]["title"]
        accounts.append(company)
        contacts.extend(found)

    stats["accounts_with_contacts"] = len(accounts)
    if summary:
        summary.set("contacts", **stats)
    LOG.info("contacts: %s accounts with contacts, %s companies had none, %s people pages",
             len(accounts), stats["no_contact"], stats["people_pages"])
    return accounts, contacts, stats
