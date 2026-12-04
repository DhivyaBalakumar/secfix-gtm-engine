"""personas.md as tests."""
from tests.conftest import vendor_person
from gtm.task1.contacts import fetch_contacts, match_persona, persona_ladder, rank_people
from gtm import config


def company(employees=80, **extra):
    base = {"company_id": "a.de", "name": "Alpha GmbH", "domain": "a.de",
            "employees_low": employees, "employees_high": employees, "vendor_id": "cmp_a"}
    base.update(extra)
    return base


def test_small_companies_want_the_owner_first():
    ladder = persona_ladder(company(employees=40))
    assert match_persona("Geschäftsführer", ladder)[1] == "owner"
    assert match_persona("Geschäftsführer", ladder)[0] < match_persona("Head of IT", ladder)[0]


def test_large_companies_want_the_security_officer_first():
    ladder = persona_ladder(company(employees=300))
    assert match_persona("Informationssicherheitsbeauftragter", ladder)[1] == "security"
    assert (match_persona("Informationssicherheitsbeauftragter", ladder)[0]
            < match_persona("Geschäftsführer", ladder)[0])


def test_blocked_titles_are_never_contacts():
    ladder = persona_ladder(company())
    for title in ["Praktikant Marketing", "Working Student IT", "Assistant to the CEO",
                  "Account Executive", "Sales Manager", "HR Manager", "Marketing Manager",
                  "Office Manager", "Customer Success Manager"]:
        assert match_persona(title, ladder) is None, title


def test_assistant_to_the_ceo_is_blocked_but_cofounder_ceo_is_not():
    """Both contain "CEO": the blocklist must win for the assistant only."""
    ladder = persona_ladder(company())
    assert match_persona("Assistant to the CEO", ladder) is None
    assert match_persona("Co-Founder & CEO", ladder)[1] == "owner"


def test_people_who_left_and_invalid_emails_are_dropped():
    people = [
        vendor_person("p1", "CTO", still_here=False),
        vendor_person("p2", "Head of IT", status="invalid"),
        vendor_person("p3", "Geschäftsführer", status="verified"),
    ]
    picked = rank_people(company(), people)
    assert [p["person_id"] for p in picked] == ["p3"]


def test_verified_email_beats_catch_all_for_the_same_persona():
    people = [vendor_person("p1", "CTO", first="A", status="catch_all"),
              vendor_person("p2", "CTO", first="B", status="verified")]
    assert [p["person_id"] for p in rank_people(company(), people)] == ["p2", "p1"]


def test_at_most_three_contacts_and_best_first(fake_vendor):
    found, pages, note = fetch_contacts(
        {"company_id": "alpha.de", "name": "Alpha", "domain": "alpha.de",
         "employees_low": 80, "employees_high": 80, "vendor_id": "cmp_alpha"}, fake_vendor)
    assert len(found) <= config.CONTACTS_PER_COMPANY
    assert found[0]["persona"] == "owner"          # small company: owner first
    assert note == "" and pages == 1


def test_pagination_stops_as_soon_as_we_have_enough(fake_vendor):
    """Every page costs quota, so page 2 must not be fetched when page 1 suffices."""
    fetch_contacts({"company_id": "alpha.de", "name": "Alpha", "domain": "alpha.de",
                    "employees_low": 80, "employees_high": 80, "vendor_id": "cmp_alpha"},
                   fake_vendor)
    people_calls = [c for c in fake_vendor.calls if c[0] == "people"]
    assert people_calls == [("people", "cmp_alpha", 1)]


def test_pagination_continues_while_more_are_needed():
    from tests.conftest import FakeVendor
    vendor = FakeVendor(people={"cmp_a": [
        [vendor_person("p1", "Praktikant Marketing"), vendor_person("p2", "Sales Manager")],
        [vendor_person("p3", "Geschäftsführer"), vendor_person("p4", "CTO")],
    ]})
    found, pages, _ = fetch_contacts(company(), vendor)
    assert pages == 2 and [p["persona"] for p in found] == ["owner", "cto"]


def test_a_company_with_no_persona_is_reported_not_crashed():
    from tests.conftest import FakeVendor
    vendor = FakeVendor(people={"cmp_a": [[vendor_person("p1", "Praktikant Marketing")]]})
    found, _, note = fetch_contacts(company(), vendor)
    assert found == [] and "no contact matching our personas" in note
