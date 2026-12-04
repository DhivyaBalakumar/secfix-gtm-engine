"""Find the company this call was about, in what Task 1 already knows.

Task 2 does not build its own view of a company. It reads the master table Task 1 maintains,
so the one-pager's "42 employees, Berlin, SaaS for logistics" comes from the same record the
BDR list was built from. One source of truth, and the enrichment is already paid for.

If the company is not in the master table (a call with someone who was never on the list),
the tool still works: it falls back to what the transcript itself says, and flags that the
one-pager has no company data behind it.
"""
from gtm.common.log import LOG
from gtm.common.store import Store
from gtm.task1.normalize import clean_domain, company_key


def find(name_or_domain, store):
    """-> (company record or None, how we matched)."""
    if not name_or_domain:
        return None, "no company given"

    companies = store.all_companies()
    domain = clean_domain(name_or_domain)
    if domain and domain in companies:
        return companies[domain], f"matched on domain {domain}"

    key = company_key(name_or_domain)
    if not key:
        return None, "nothing to match on"

    matches = [c for c in companies.values() if c.get("name_key") == key]
    if len(matches) == 1:
        return matches[0], f"matched on name ({matches[0].get('domain') or 'no domain'})"
    if len(matches) > 1:
        # Two companies share this name. Guessing would put another company's employee count
        # on a customer-facing PDF, so we say so instead.
        LOG.warning("%s matches %s companies; cannot choose", name_or_domain, len(matches))
        return None, (f"{len(matches)} companies share this name "
                      f"({', '.join(m.get('domain', '?') for m in matches)}); pick a domain")

    # Last resort: a company whose key starts the same way ("Brandtwerk" -> "Brandtwerk Software").
    prefix = [c for c in companies.values()
              if c.get("name_key") and (c["name_key"].startswith(key) or key.startswith(c["name_key"]))]
    if len(prefix) == 1:
        return prefix[0], f"matched on partial name ({prefix[0].get('domain')})"

    return None, "not found in the company data"


def describe(company, transcript_info):
    """-> a one-line company summary for the prompt, from our data where we have it."""
    if not company:
        return (f"{transcript_info.get('company_name', 'the company')} "
                f"(not in our company data; use only what the call says)")

    bits = [company.get("name", "")]
    if company.get("city"):
        bits.append(company["city"])
    if company.get("country"):
        bits.append(company["country"])
    low, high = company.get("employees_low"), company.get("employees_high")
    if low is not None:
        bits.append(f"{low} employees" if low == high else f"{low}-{high} employees")
    industry = company.get("vendor_industry") or company.get("industry_raw")
    if industry:
        bits.append(industry)
    certifications = company.get("certifications") or []
    if certifications:
        bits.append("already certified: " + ", ".join(certifications))
    return ", ".join(b for b in bits if b)


def open_store(path=None):
    from gtm import config
    return Store(path or config.STATE_DB)
