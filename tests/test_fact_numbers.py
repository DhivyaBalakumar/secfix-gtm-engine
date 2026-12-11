from gtm.task2 import facts as facts_mod


def _fact(value, quote):
    return [{"kind": "company_profile", "value": value, "quote": quote,
             "customer_facing": True}]


def test_a_number_missing_from_the_quote_is_flagged():
    transcript = "We have eighty people and a deadline in June."
    usable, _ = facts_mod.verify(_fact("They have 80 people.", "We have eighty people"),
                                 transcript)
    assert usable and usable[0]["unsupported_numbers"] == ["80"]


def test_a_number_that_is_in_the_quote_is_not_flagged():
    transcript = "We have 80 people and a deadline in June."
    usable, _ = facts_mod.verify(_fact("They have 80 people.", "We have 80 people"),
                                 transcript)
    assert usable and usable[0]["unsupported_numbers"] == []
