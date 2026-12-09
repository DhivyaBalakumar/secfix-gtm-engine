import pytest

from gtm.task1.normalize import (clean_country, clean_domain, company_key,
                                 map_industry, parse_employees)


@pytest.mark.parametrize("raw, expected", [
    ("https://www.tektoworks.cloud/", "tektoworks.cloud"),
    ("FALKMINDBAU.DE", "falkmindbau.de"),
    ("http://suedbase.cloud", "suedbase.cloud"),
    ("www.medidata.ch", "medidata.ch"),
    ("https://www.movilabsmedia.de/en/home", "movilabsmedia.de"),
    ("info@elbline.de", "elbline.de"),
    ("prismaworks,de", "prismaworks.de"),
    ("www,acme,de", "acme.de"),
    ("https://www.acme.de/x", "acme.de"),
    ("https://www.linkedin.com/company/varinova/", ""),
    ("", ""),
    ("  Elbline.de  ", "elbline.de"),
])
def test_clean_domain(raw, expected):
    assert clean_domain(raw) == expected


@pytest.mark.parametrize("raw, expected", [
    ("SüdBase GmbH & Co. KG", "suedbase"),
    ("südbase", "suedbase"),
    ("SuedBase", "suedbase"),
    ("KesselMind UG (haftungsbeschränkt)", "kesselmind"),
    ("LOGIGRID SOFTWARE INC.", "logigridsoftware"),
    ("ELBLINE HEALTH GMBH & CO. KG", "elblinehealth"),
    ("Tektoworks Robotics GmbH ", "tektoworksrobotics"),
])
def test_company_key(raw, expected):
    assert company_key(raw) == expected


def test_same_name_is_not_same_company():
    # same key, different domains: the dedupe step must NOT merge these on name alone
    assert company_key("SüdBase GmbH & Co. KG") == company_key("südbase")


@pytest.mark.parametrize("raw, expected", [
    ("Germany", "DE"), ("Germany ", "DE"), ("germany", "DE"), ("GER", "DE"),
    ("DE", "DE"), ("Deutschland", "DE"),
    ("Austria", "AT"), ("austria", "AT"), ("Österreich", "AT"), ("AT", "AT"),
    ("Switzerland", "CH"), ("Suisse", "CH"), ("Schweiz", "CH"), ("CH", "CH"),
    ("USA", "US"), ("United States", "US"),
    ("", ""),
])
def test_clean_country(raw, expected):
    assert clean_country(raw) == expected


@pytest.mark.parametrize("raw, expected", [
    ("16", (16, 16)),
    ("51-200", (51, 200)),
    ("1-10", (1, 10)),
    ("ca. 50", (50, 50)),
    ("65 Mitarbeiter", (65, 65)),
    ("12 employees", (12, 12)),
    ("-", (None, None)), ("unknown", (None, None)), ("n/a", (None, None)), ("", (None, None)),
])
def test_parse_employees(raw, expected):
    assert parse_employees(raw) == expected


@pytest.mark.parametrize("raw, expected", [
    ("Cyber Security", "tech"), ("Softwareentwicklung", "tech"), ("SaaS", "tech"),
    ("Maschinenbau", "tech_near"), ("Medizintechnik", "tech_near"), ("Automobilzulieferer", "tech_near"),
    ("Werbeagentur", "not_fit"), ("Krankenhaus", "not_fit"), ("Bau", "not_fit"),
    ("", "unknown"),
])
def test_map_industry(raw, expected):
    assert map_industry(raw) == expected
