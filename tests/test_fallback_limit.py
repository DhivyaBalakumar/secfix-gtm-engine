from gtm import config
from gtm.task2.compose import _trim_to_limit


def _draft(bullets, words_each):
    lines = ["Hi,", ""] + ["- " + " ".join(["word"] * words_each) for _ in range(bullets)]
    lines += ["", "Best,", "Lena"]
    return {"email": {"subject": "s", "body": "\n".join(lines)}}


def test_fallback_email_is_trimmed_to_the_word_limit():
    draft = _draft(3, config.EMAIL_MAX_WORDS // 2 + 10)
    body = _trim_to_limit(draft)["email"]["body"]
    assert len(body.split()) <= config.EMAIL_MAX_WORDS
    assert body.count("\n- ") == 1


def test_a_short_fallback_email_is_left_alone():
    draft = _draft(3, 5)
    before = draft["email"]["body"]
    assert _trim_to_limit(draft)["email"]["body"] == before


def test_a_draft_without_an_email_is_returned_unchanged():
    assert _trim_to_limit({"onepager": {}}) == {"onepager": {}}
