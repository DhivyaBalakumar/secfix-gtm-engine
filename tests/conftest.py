"""Shared fixtures: a tiny hand-checked dataset and a fake vendor API.

No test touches the real DataNest server. That keeps the suite fast and deterministic, and it
is the only way to test the failure paths on purpose -- you cannot ask a real vendor for a 503.
"""
import csv
import json

import pytest

# 20 rows, one per trap in the real file. The expected result is worked out by hand in the
# test that uses it, so a wrong answer is a real failure and not a moved goalpost.
MINI_COMPANIES = [
    # name, website, country, city, employees, industry, source, notes
    # --- a clean, strong fit ---
    ("Alpha Software GmbH", "alpha.de", "Germany", "Berlin", "80", "Software", "Webinar", ""),
    # --- the same company again, messier: must merge into ONE row ---
    ("ALPHA SOFTWARE GMBH", "https://www.alpha.de/en/home", "DE", "Berlin", "80 Mitarbeiter",
     "IT/Software", "Partner list", "hot lead (old)"),
    # --- same name, DIFFERENT domain: must stay two companies ---
    ("Beta Systems GmbH", "beta.de", "Deutschland", "Köln", "45", "SaaS", "", ""),
    ("Beta Systems", "beta.at", "Österreich", "Wien", "30", "SaaS", "", ""),
    # --- website is a LinkedIn page: no domain, cannot be enriched ---
    ("Gamma Analytics AG", "https://www.linkedin.com/company/gamma/", "Schweiz", "Zürich",
     "120", "Fintech", "LinkedIn Sales Nav export", ""),
    # --- website is an email address ---
    ("Delta Medtech GmbH", "info@delta.de", "GER", "München", "210", "Medizintechnik", "", ""),
    # --- typo in the domain ---
    ("Epsilon Cloud GmbH", "epsilon,de", "Germany ", "Hamburg", "ca. 60", "Cyber Security", "", ""),
    # --- size as a band that overlaps the ICP window ---
    ("Zeta Werke AG", "zeta.de", "DE", "Essen", "11-50", "Maschinenbau", "", ""),
    # --- too small / too large: excluded by size ---
    ("Eta Tiny UG", "eta.de", "DE", "Kiel", "4", "Software", "", ""),
    ("Theta Giant SE", "theta.de", "DE", "Bonn", "4200", "Software", "", ""),
    # --- outside DACH ---
    ("Iota BV", "iota.nl", "Netherlands", "Amsterdam", "90", "Software", "", ""),
    # --- industry not a fit ---
    ("Kappa Bau GmbH", "kappa.de", "DE", "Dresden", "70", "Bauwesen", "", ""),
    ("Lambda Klinik GmbH", "lambda.de", "DE", "Mainz", "300", "Krankenhaus", "", ""),
    # --- an existing customer, by domain and by name ---
    ("Mu Compliance GmbH", "mu.de", "DE", "Jena", "55", "Software", "", ""),
    ("Nu Data", "", "DE", "Lübeck", "40", "Software", "", ""),
    # --- a competitor ---
    ("Xi Audit GmbH", "xi.de", "DE", "Ulm", "65", "Software", "", ""),
    # --- unknown size and unknown industry: kept, flagged ---
    ("Omicron GmbH", "omicron.de", "DE", "Trier", "unknown", "", "", "call back Q1"),
    # --- automotive supplier: the TISAX signal ---
    ("Pi Automotive GmbH", "pi.de", "DE", "Ingolstadt", "95", "Automobilzulieferer", "", ""),
    # --- old negative note: kept, penalised, never silently dropped ---
    ("Rho Software GmbH", "rho.de", "DE", "Fürth", "50", "Software", "", "not interested 2024"),
    # --- no domain at all, and no twin to attach to ---
    ("Sigma Industrie GmbH", "", "AT", "Graz", "150", "Industrial Automation", "", ""),
]

MINI_CUSTOMERS = [
    ("Mu Compliance GmbH", "mu.de", "2024-01", "ISO 27001"),
    ("Nu Data", "", "2025-03", "TISAX"),
]
MINI_COMPETITORS = [("Xi Audit GmbH", "xi.de")]


@pytest.fixture
def mini_inputs(tmp_path):
    """Writes the three CSVs and returns their paths."""
    companies = tmp_path / "companies.csv"
    with companies.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, delimiter=";")
        writer.writerow(["Company Name", "Website", "Country", "City", "Employees",
                         "Industry", "Source", "Notes"])
        writer.writerows(MINI_COMPANIES)

    customers = tmp_path / "customers.csv"
    with customers.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["Customer", "Domain", "Customer since", "Product"])
        writer.writerows(MINI_CUSTOMERS)

    competitors = tmp_path / "competitors.csv"
    with competitors.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["Competitor", "Domain"])
        writer.writerows(MINI_COMPETITORS)

    return {"companies": str(companies), "customers": str(customers),
            "competitors": str(competitors), "out": str(tmp_path / "out"),
            "state_db": str(tmp_path / "state.sqlite"), "tmp": tmp_path}


class FakeVendor:
    """A stand-in DataNest that answers from a dict and can be told to fail.

    `script` maps a domain to one of: a company dict, "moved:<new domain>", 404, 429-rate,
    429-quota, 503. Anything not in the script answers 404, like a real vendor that has never
    heard of a company.
    """

    def __init__(self, companies=None, people=None, failures=None):
        self.companies = companies or {}
        self.people = people or {}
        self.failures = failures or {}      # domain or company_id -> list of statuses to serve
        self.calls = []
        self.cache_hits = 0
        self.quota_remaining = 10_000
        self.sleeps = []

    # -- the slice of DataNestClient that the pipeline actually uses --
    def lookup_company(self, domain):
        self.calls.append(("lookup", domain))
        scripted = self.failures.get(domain)
        if scripted:
            status = scripted.pop(0)
            return self._fail(status)
        if domain not in self.companies:
            return 404, None
        entry = self.companies[domain]
        if isinstance(entry, str) and entry.startswith("moved:"):
            return 200, {"status": "moved", "new_domain": entry.split(":", 1)[1]}
        return 200, {"status": "ok", "company": entry}

    def get_people(self, company_id, page=1):
        self.calls.append(("people", company_id, page))
        scripted = self.failures.get(f"people:{company_id}")
        if scripted:
            return self._fail(scripted.pop(0))
        pages = self.people.get(company_id, [])
        if page > len(pages):
            return 200, {"data": [], "page": page, "total_pages": len(pages), "next_page": None}
        return 200, {"data": pages[page - 1], "page": page, "total_pages": len(pages),
                     "next_page": page + 1 if page < len(pages) else None}

    def _fail(self, status):
        from gtm.common.http import QuotaExceeded
        if status == "quota":
            raise QuotaExceeded("quota_exceeded")
        if status == "rate":
            return 429, {"detail": {"error": "rate_limited"}}
        return status, None


def vendor_company(company_id, domain, name, country="DE", employees=80,
                   industry="Software / SaaS", certifications=None, funding_months=None,
                   roles=None, city="Berlin"):
    """Builds a profile in the exact shape the real API returns (verified against it)."""
    return {
        "id": company_id, "name": name, "domain": domain, "country_code": country,
        "city": city, "employee_count": employees, "industry": industry,
        "founded_year": 2014, "certifications": certifications or [],
        "last_funding": {"months_ago": funding_months, "amount_eur": 5_000_000}
                        if funding_months is not None else None,
        "logo_url": f"http://localhost:8000/v1/companies/{company_id}/logo",
        "open_roles": roles or [],
    }


def vendor_person(person_id, title, first="Jana", last="Kessler", status="verified",
                  still_here=True, days=30):
    return {"id": person_id, "first_name": first, "last_name": last, "title": title,
            "email": f"{first.lower()}.{last.lower()}@example.de", "email_status": status,
            "linkedin_url": None, "still_at_company": still_here,
            "last_verified_days_ago": days}


@pytest.fixture
def fake_vendor():
    """A vendor that knows every mini-dataset company, with a sensible person at each."""
    companies, people = {}, {}
    profiles = [
        ("cmp_alpha", "alpha.de", "Alpha Software GmbH", "DE", 80, "Software / SaaS", [], 5, []),
        ("cmp_beta_de", "beta.de", "Beta Systems GmbH", "DE", 45, "Software / SaaS", [], None, []),
        ("cmp_beta_at", "beta.at", "Beta Systems", "AT", 30, "Software / SaaS", [], None, []),
        ("cmp_delta", "delta.de", "Delta Medtech GmbH", "DE", 210, "Medical Devices", [], None,
         ["IT Security Manager (m/w/d)"]),
        ("cmp_epsilon", "epsilon.de", "Epsilon Cloud GmbH", "DE", 60, "Cybersecurity",
         ["ISO 27001"], None, []),
        ("cmp_zeta", "zeta.de", "Zeta Werke AG", "DE", 38, "Machinery & Manufacturing", [], None, []),
        ("cmp_omicron", "omicron.de", "Omicron GmbH", "DE", 70, "Software / SaaS", [], None, []),
        ("cmp_pi", "pi.de", "Pi Automotive GmbH", "DE", 95, "Automotive Supplier", [], 3, []),
        ("cmp_rho", "rho.de", "Rho Software GmbH", "DE", 50, "Software / SaaS", [], None, []),
    ]
    for cid, domain, name, country, employees, industry, certs, funding, roles in profiles:
        companies[domain] = vendor_company(cid, domain, name, country, employees, industry,
                                           certs, funding, roles)
        people[cid] = [[
            vendor_person(f"{cid}_p1", "Praktikant Marketing", "Tim", "Klein"),
            vendor_person(f"{cid}_p2", "Chief Technology Officer", "Jana", "Kessler"),
            vendor_person(f"{cid}_p3", "Head of IT", "Tobias", "Wendt", status="catch_all"),
            vendor_person(f"{cid}_p4", "Co-Founder & CEO", "Michael", "Brandt"),
            vendor_person(f"{cid}_p5", "CTO", "Alt", "Chef", still_here=False),
        ]]
    return FakeVendor(companies=companies, people=people)


class FakeClient:
    """The REAL DataNestClient with only the network replaced.

    This matters: the cache, the retry logic, the rate limiter and the quota handling are all
    production code paths, so an end-to-end test exercises them instead of a stub that happens
    to behave. `vendor` supplies the answers; `store` gives the client its cache.
    """

    def __new__(cls, vendor, store=None, summary=None):
        from gtm.common.http import DataNestClient

        class _Client(DataNestClient):
            def _request_json(self, path, params=None):
                params = params or {}
                if path.endswith("/lookup"):
                    status, body = vendor.lookup_company(params.get("domain", ""))
                else:
                    company_id = path.split("/v1/companies/")[1].rsplit("/people", 1)[0]
                    status, body = vendor.get_people(company_id, int(params.get("page", 1)))
                return status, body, None

        client = _Client(base_url="http://fake", api_key="dn_test_fake",
                         store=store, summary=summary, sleep=lambda _s: None)
        client.vendor = vendor
        return client


@pytest.fixture
def fake_client(fake_vendor, tmp_path):
    """A client that answers from the fake vendor and caches in a temporary database."""
    from gtm.common.store import Store
    return FakeClient(fake_vendor, store=Store(tmp_path / "cache.sqlite"))

def pytest_collection_modifyitems(config, items):
    """The one-pager PDF needs Playwright; skip those tests instead of failing without it."""
    import importlib.util
    import pytest
    if importlib.util.find_spec("playwright") is None:
        skip = pytest.mark.skip(reason="playwright is not installed (pip install -r requirements.txt; playwright install chromium)")
        needs = {"test_it_writes_the_email_the_pdf_and_an_audit_trail", "test_the_onepager_fits_on_one_page"}
        for item in items:
            if item.name in needs:
                item.add_marker(skip)
