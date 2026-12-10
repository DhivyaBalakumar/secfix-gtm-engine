"""Write the deliverables.

Brief: "Output: the account list and the contact list (CSV is fine)." The other three files
exist so that a question about the run can be answered without rerunning it: why a company is
missing (excluded.csv), what a human must check (review.csv), and what happened (run_summary).

Column order is fixed and no timestamp is written into any row, so two runs of the same week
produce byte-identical files -- which is how the "run it twice" rule is actually verified.
"""
import csv
from pathlib import Path

from gtm.common.log import LOG

ACCOUNT_COLUMNS = [
    "rank", "bdr", "day", "score", "reason", "company_id", "name", "domain", "country", "city",
    "employees_low", "employees_high", "industry", "industry_raw", "vendor_industry",
    "certifications", "last_funding_months_ago", "open_roles", "primary_contact",
    "primary_contact_title", "contact_count", "crm_notes", "crm_sources", "merged_from",
    "source_rows", "vendor_id", "flags",
]
CONTACT_COLUMNS = [
    "company_id", "company", "domain", "first_name", "last_name", "title", "email",
    "email_status", "linkedin_url", "persona", "persona_rank", "last_verified_days_ago", "why",
]
CARRIED_COLUMNS = [c for c in ACCOUNT_COLUMNS if c not in ("bdr", "day")]
EXCLUDED_COLUMNS = ["company_id", "name", "domain", "country", "employees_low",
                    "employees_high", "industry_raw", "excluded_reason", "excluded_at",
                    "crm_notes", "source_rows"]
REVIEW_COLUMNS = ["company_id", "name", "domain", "country", "employees_low", "employees_high",
                  "industry_raw", "review_reason", "review_at", "crm_notes", "source_rows"]


def _flatten(company):
    """One company record -> one flat CSV row (lists joined, nested values pulled up)."""
    funding = company.get("last_funding") or {}
    row = dict(company)
    row["certifications"] = " | ".join(company.get("certifications") or [])
    row["open_roles"] = " | ".join(company.get("open_roles") or [])
    row["crm_notes"] = " | ".join(company.get("crm_notes") or [])
    row["crm_sources"] = " | ".join(company.get("crm_sources") or [])
    row["flags"] = " | ".join(company.get("flags") or [])
    row["source_rows"] = " ".join(str(i) for i in company.get("source_rows") or [])
    row["last_funding_months_ago"] = funding.get("months_ago", "")
    return row


def write_csv(path, rows, columns):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow({c: row.get(c, "") for c in columns})
    LOG.info("wrote %s rows to %s", len(rows), path)
    return path


def export(out_dir, accounts, contacts, carried, excluded, review):
    out = Path(out_dir)
    return {
        "accounts": write_csv(out / "accounts.csv", [_flatten(a) for a in accounts], ACCOUNT_COLUMNS),
        "contacts": write_csv(out / "contacts.csv", contacts, CONTACT_COLUMNS),
        "carried_over": write_csv(out / "carried_over.csv", [_flatten(c) for c in carried], CARRIED_COLUMNS),
        "excluded": write_csv(out / "excluded.csv", [_flatten(e) for e in excluded], EXCLUDED_COLUMNS),
        "review": write_csv(out / "review.csv", [_flatten(r) for r in review], REVIEW_COLUMNS),
    }
