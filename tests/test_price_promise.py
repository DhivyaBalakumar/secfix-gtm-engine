from gtm.task2 import facts as facts_mod

TRANSCRIPT = (
    "Lena: I'll include a price range in the follow-up.\n"
    "Lena: I'll send you a quote of 45000 euros.\n"
    "Lena: I'll ask my manager about a discount.\n"
)


def _fact(kind, value, quote, customer_facing):
    return {"kind": kind, "value": value, "quote": quote, "customer_facing": customer_facing}


def test_a_price_range_promise_is_kept_so_the_ae_can_confirm_it():
    raw = [_fact("promise", "Lena will include a price range in the follow-up.",
                 "I'll include a price range in the follow-up.", False)]
    usable, rejected = facts_mod.verify(raw, TRANSCRIPT)
    assert [f["kind"] for f in usable] == ["promise"]
    assert rejected == []


def test_an_actual_amount_stays_internal():
    raw = [_fact("promise", "Lena will send a quote of 45000 euros.",
                 "I'll send you a quote of 45000 euros.", False)]
    usable, rejected = facts_mod.verify(raw, TRANSCRIPT)
    assert usable == []
    assert rejected[0]["reason"] == "extractor marked it not customer-facing"


def test_other_promises_marked_internal_stay_internal():
    raw = [_fact("promise", "Lena will ask her manager about a discount.",
                 "I'll ask my manager about a discount.", False)]
    usable, rejected = facts_mod.verify(raw, TRANSCRIPT)
    assert usable == []
    assert len(rejected) == 1
