"""ICP.md as tests: the hard gates, and whether the score can be defended."""
import pytest

from gtm import config
from gtm.task1 import exclude as ex
from gtm.task1.score import score

CUSTOMERS = [{"Customer": "Mu Compliance GmbH", "Domain": "mu.de"},
             {"Customer": "Nu Data", "Domain": ""}]
COMPETITORS = [{"Competitor": "Xi Audit GmbH", "Domain": "xi.de"}]


@pytest.fixture
def suppression():
    return ex.build_suppression(CUSTOMERS, COMPETITORS)


def company(**overrides):
    base = {"company_id": "a.de", "name": "Alpha GmbH", "name_key": "alpha", "domain": "a.de",
            "country": "DE", "city": "Berlin", "employees_low": 80, "employees_high": 80,
            "industry": "tech", "industry_raw": "Software", "crm_notes": [], "flags": []}
    base.update(overrides)
    return base


@pytest.mark.parametrize("overrides, verdict, text", [
    ({}, ex.KEEP, ""),
    ({"domain": "mu.de"}, ex.EXCLUDE, "existing customer"),
    ({"domain": "xi.de"}, ex.EXCLUDE, "competitor"),
    ({"name_key": "xiaudit"}, ex.EXCLUDE, "competitor"),
    ({"country": "NL"}, ex.EXCLUDE, "outside DACH"),
    ({"industry": "not_fit", "industry_raw": "Bauwesen"}, ex.EXCLUDE, "industry not a fit"),
    ({"employees_low": 4, "employees_high": 4}, ex.EXCLUDE, "too small"),
    ({"employees_low": 4200, "employees_high": 4200}, ex.EXCLUDE, "too large"),
    ({"employees_low": 11, "employees_high": 50}, ex.KEEP, ""),      # band overlaps the window
    ({"employees_low": 1, "employees_high": 10}, ex.KEEP, ""),       # touches the edge: kept, ranked low
    ({"country": ""}, ex.KEEP, ""),                                  # unknown: the vendor may tell us
    ({"employees_low": None, "employees_high": None}, ex.KEEP, ""),
])
def test_gates(suppression, overrides, verdict, text):
    got_verdict, reason = ex.classify(company(**overrides), suppression)
    assert got_verdict == verdict
    assert text in reason


def test_customer_without_a_domain_is_matched_by_name(suppression):
    verdict, reason = ex.classify(company(name_key="nudata", domain=""), suppression)
    assert verdict == ex.EXCLUDE and "by name" in reason


def test_customer_name_match_with_different_domains_goes_to_review(suppression):
    """Wrongly contacting a customer costs more than wrongly skipping one lead."""
    verdict, reason = ex.classify(company(name_key="mucompliance", domain="mu-group.de"),
                                  suppression)
    assert verdict == ex.REVIEW and "domains differ" in reason


def test_review_rows_are_held_out_of_the_kept_list(suppression):
    kept, excluded, review = ex.apply_suppression(
        [company(name_key="mucompliance", domain="mu-group.de")], suppression, "csv")
    assert kept == [] and len(review) == 1


def test_moved_domain_is_checked_against_the_customer_list(suppression):
    """A company whose new domain belongs to a customer must still be excluded."""
    verdict, _ = ex.classify(company(domain="other.de", vendor_domain="mu.de"), suppression)
    assert verdict == ex.EXCLUDE


def test_score_is_explainable_and_bounded():
    points, reason, components = score(company())
    assert 0 <= points <= 100
    assert "Germany" in reason and "software" in reason.lower()
    assert sum(components.values()) == points


def test_signals_raise_the_score():
    plain, _, _ = score(company())
    funded, reason, _ = score(company(last_funding={"months_ago": 3}))
    hiring, _, _ = score(company(open_roles=["IT Security Manager (m/w/d)"]))
    assert funded > plain and hiring > plain
    assert "raised funding 3 months ago" in reason


def test_funding_older_than_a_year_is_not_a_signal():
    recent, _, _ = score(company(last_funding={"months_ago": 6}))
    old, _, _ = score(company(last_funding={"months_ago": 24}))
    assert old < recent


def test_existing_iso_lowers_priority():
    """ICP.md: "Companies that already have ISO 27001 are a lower priority"."""
    plain, _, _ = score(company())
    certified, reason, _ = score(company(certifications=["ISO 27001"]))
    assert certified < plain and "already has ISO 27001" in reason


def test_automotive_without_tisax_is_a_signal_even_for_a_software_company():
    """Brandtwerk builds automotive software: still an automotive supplier that needs TISAX."""
    points, reason, _ = score(company(industry="tech", industry_raw="Automotive Software"))
    assert "automotive supplier without TISAX" in reason
    with_tisax, reason2, _ = score(company(industry_raw="Automotive Software",
                                            certifications=["TISAX"]))
    assert "automotive supplier without TISAX" not in reason2
    assert with_tisax < points


def test_old_negative_note_lowers_but_never_excludes():
    plain, _, _ = score(company())
    cold, reason, _ = score(company(crm_notes=["not interested 2024"]))
    assert 0 < cold < plain and "not interested in 2024" in reason


def test_ties_break_deterministically():
    from gtm.task1.score import score_all
    first = [c["company_id"] for c in score_all([company(company_id="b.de"),
                                                  company(company_id="a.de")])]
    second = [c["company_id"] for c in score_all([company(company_id="a.de"),
                                                   company(company_id="b.de")])]
    assert first == second == ["a.de", "b.de"]
