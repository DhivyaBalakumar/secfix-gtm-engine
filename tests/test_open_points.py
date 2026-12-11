from gtm.task2 import extract
from gtm.task2.pipeline import _is_bundle


class _Fake:
    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = 0

    def complete_json(self, prompt, system=None):
        self.calls += 1
        return self.replies.pop(0)


def _next_step(quote):
    return {"facts": [{"quote": quote, "kind": "next_step",
                       "value": "Demo next Thursday.", "customer_facing": True}]}


def test_a_badly_quoted_fact_gets_a_second_chance():
    transcript = "Lena: Does next Thursday the 12th at ten work for the demo?\nJana: Yes."
    client = _Fake([_next_step("Thursday the 12th at ten and Jana agreed"),
                    _next_step("next Thursday the 12th at ten")])
    usable, rejected, note = extract.extract(transcript, "en", client)
    assert [f["kind"] for f in usable] == ["next_step"]
    assert client.calls == 2


def test_the_follow_up_itself_is_not_an_open_point():
    assert _is_bundle("The seller promised to send a follow-up with a summary, "
                      "price range and reference today.")


def test_single_open_points_stay_on_the_list():
    assert not _is_bundle("The seller promised to include a price range in the follow-up.")
    assert not _is_bundle("The seller promised to check for an automotive reference customer.")
    assert not _is_bundle("The seller promised to check if the platform connects to Jira.")
