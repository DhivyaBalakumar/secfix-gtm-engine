"""The rule that would quietly destroy data if it were wrong."""
from gtm.task1.dedupe import dedupe, merge_by_vendor_id
from gtm.task1.normalize import normalize_row


def rows(*specs):
    keys = ["Company Name", "Website", "Country", "City", "Employees", "Industry", "Source", "Notes"]
    return [normalize_row(dict(zip(keys, spec)), i) for i, spec in enumerate(specs)]


def test_same_domain_merges():
    companies, stats = dedupe(rows(
        ("Alpha GmbH", "alpha.de", "Germany", "Berlin", "80", "Software", "", ""),
        ("ALPHA GMBH", "https://www.alpha.de/en", "DE", "Berlin", "80 Mitarbeiter", "IT/Software", "", ""),
    ))
    assert len(companies) == 1
    assert companies[0]["merged_from"] == 2
    assert stats["rows_merged_away"] == 1


def test_same_name_different_domain_stays_separate():
    """suedbase.cloud (AT) and suedbase.de (DE) are two companies with one name."""
    companies, _ = dedupe(rows(
        ("SüdBase GmbH & Co. KG", "suedbase.cloud", "Austria", "Innsbruck", "28", "Automotive", "", ""),
        ("südbase", "suedbase.de", "Deutschland", "", "ca. 4", "Software", "", ""),
    ))
    assert len(companies) == 2
    assert {c["company_id"] for c in companies} == {"suedbase.cloud", "suedbase.de"}


def test_row_without_domain_attaches_to_its_only_twin():
    companies, stats = dedupe(rows(
        ("Alpha GmbH", "alpha.de", "DE", "Berlin", "80", "Software", "", ""),
        ("Alpha GmbH", "", "DE", "Berlin", "", "Software", "", "wrong contact"),
    ))
    assert len(companies) == 1
    assert stats["no_domain_attached_by_name"] == 1
    assert companies[0]["crm_notes"] == ["wrong contact"]


def test_row_without_domain_is_not_guessed_when_ambiguous():
    """Two candidate domains: we keep it separate and flag it rather than pick one."""
    companies, stats = dedupe(rows(
        ("Alpha GmbH", "alpha.de", "DE", "Berlin", "80", "Software", "", ""),
        ("Alpha GmbH", "alpha.at", "AT", "Wien", "40", "Software", "", ""),
        ("Alpha GmbH", "", "", "", "", "Software", "", ""),
    ))
    assert len(companies) == 3
    assert stats["no_domain_ambiguous"] == 1
    flagged = [c for c in companies if "ambiguous_name_match" in c["flags"]]
    assert len(flagged) == 1


def test_merge_fills_gaps_and_prefers_exact_size():
    companies, _ = dedupe(rows(
        ("Alpha GmbH", "alpha.de", "", "", "51-200", "", "Webinar", ""),
        ("Alpha GmbH", "alpha.de", "DE", "Berlin", "64", "Software", "Partner list", "hot lead (old)"),
    ))
    merged = companies[0]
    assert merged["country"] == "DE"
    assert merged["city"] == "Berlin"
    assert (merged["employees_low"], merged["employees_high"]) == (64, 64)
    assert merged["industry"] == "tech"
    assert merged["crm_sources"] == ["Partner list", "Webinar"]


def test_contradicting_notes_are_kept_and_flagged():
    companies, _ = dedupe(rows(
        ("Alpha GmbH", "alpha.de", "DE", "Berlin", "80", "Software", "", "hot lead (old)"),
        ("Alpha GmbH", "alpha.de", "DE", "Berlin", "80", "Software", "", "not interested 2024"),
    ))
    merged = companies[0]
    assert merged["crm_notes"] == ["hot lead (old)", "not interested 2024"]
    assert "conflicting_crm_notes" in merged["flags"]


def test_every_input_row_is_accounted_for():
    specs = [("C%d GmbH" % i, "c%d.de" % (i % 7), "DE", "Berlin", "50", "Software", "", "")
             for i in range(20)]
    companies, stats = dedupe(rows(*specs))
    assert stats["companies_out"] + stats["rows_merged_away"] == 20
    assert sorted(i for c in companies for i in c["source_rows"]) == list(range(20))


def test_vendor_id_pass_merges_a_moved_domain():
    """The only case where two records that both had domains may be merged."""
    companies = [
        {"company_id": "old.de", "domain": "old.de", "vendor_id": "cmp_1",
         "vendor_domain": "new.de", "source_rows": [0], "merged_from": 1, "flags": [],
         "crm_notes": [], "crm_sources": []},
        {"company_id": "new.de", "domain": "new.de", "vendor_id": "cmp_1",
         "vendor_domain": "new.de", "source_rows": [1], "merged_from": 1, "flags": [],
         "crm_notes": [], "crm_sources": []},
    ]
    merged, collapsed = merge_by_vendor_id(companies)
    assert collapsed == 1 and len(merged) == 1
    assert merged[0]["domain"] == "new.de"          # the vendor's canonical domain wins
    assert merged[0]["also_known_as"] == ["old.de"]
    assert merged[0]["source_rows"] == [0, 1]


def test_vendor_id_merge_is_idempotent():
    """Running the pipeline twice must not grow source_rows or merged_from.

    Regression: these were concatenated and summed, so a company that arrived already merged
    gained a duplicate row index on every run and the output files stopped matching.
    """
    def record(company_id, rows):
        return {"company_id": company_id, "domain": company_id, "vendor_id": "cmp_1",
                "vendor_domain": "new.de", "source_rows": rows, "merged_from": len(rows),
                "flags": [], "crm_notes": [], "crm_sources": []}

    once, _ = merge_by_vendor_id([record("old.de", [5]), record("new.de", [9])])
    twice, _ = merge_by_vendor_id([once[0], record("new.de", [9])])
    assert once[0]["source_rows"] == twice[0]["source_rows"] == [5, 9]
    assert once[0]["merged_from"] == twice[0]["merged_from"] == 2
