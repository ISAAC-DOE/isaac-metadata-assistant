"""The review page's first lines name the records still held back for a distinguishing condition (1 Dec 2026).

Before this, the lede said "3 things are left for you. Everything else is filled" and the status line "To answer 3
items" while every record would still be held back until 13 more questions were answered; only "Left for you",
further down, said so. Synthetic data only.
"""
from __future__ import annotations

from isaac_api.local_import import review_page as RP


def _page(**kw) -> str:
    data = {"beamtime": "ZZ beamtime", "built": True, "stale": False, "older_format": False, "records": [],
            "totals": {}, "needs_first": [], "questions_left": [], "groups_asked": [], "curves_waiting": [],
            "guesses": [], **kw}
    return " ".join(RP.visible_text(RP.render_page(data)).split())


ONE_ASK = [{"field": "organization", "ask": "Which organization?", "records": 2}]
WHAT = "what tells records of the same sample apart"


def _held(held=2, recs=2, later=13):
    return {"completeness_held": held, "completeness": {"held": held, "held_records": recs,
                                                         "held_groupings": held - recs,
                                                         "conditions": {"the filter": held}, "questions": later}}


def test_lede_names_the_questions_after_the_things_left():
    text = _page(needs_first=ONE_ASK, **_held())
    assert f"1 thing is left for you, then 13 questions on {WHAT}. Everything else is filled" in text


def test_status_line_says_what_comes_after_and_how_many_records_wait():
    text = _page(needs_first=ONE_ASK, **_held())
    assert f"Then 13 questions on {WHAT}, before 2 records are ready. What to answer" in text


def test_status_line_links_to_the_answers():
    data = {"beamtime": "ZZ", "built": True, "records": [], "needs_first": ONE_ASK, **_held()}
    page = RP.render_page(data)
    assert '<a href="#left">What to answer</a>' in page and 'id="left"' in page


def test_one_question_is_singular():
    assert f"then 1 question on {WHAT}" in _page(needs_first=ONE_ASK, **_held(later=1))


def test_no_later_question_says_to_tell_claude():
    text = _page(needs_first=ONE_ASK, **_held(later=0))
    assert f"1 thing is left for you, then you tell Claude {WHAT}." in text and "0 questions" not in text
    assert f"Then you tell Claude {WHAT}, before 2 records are ready. What to answer" in text
    assert "Tell Claude in the chat." in text  # the section further down says the same


def test_no_later_question_and_nothing_to_answer_is_not_nothing_to_answer():
    text = _page(decisions=[], **_held(later=0))
    assert f"what is left is to tell Claude {WHAT}. Everything else is filled" in text
    assert "nothing to answer now" not in text


def test_one_record_is_singular():
    assert "before 1 record is ready" in _page(needs_first=ONE_ASK, **_held(held=1, recs=1))


def test_nothing_to_answer_now_is_not_nothing_left():
    text = _page(decisions=[], **_held())
    assert f"nothing to answer now, then 13 questions on {WHAT}" in text
    assert "nothing is left for you to answer" not in text.lower()


def test_groupings_only_names_no_records_waiting():
    text = _page(needs_first=ONE_ASK, **_held(held=1, recs=0, later=2))
    assert f"Then 2 questions on {WHAT}. What to answer" in text and "are ready" not in text
    assert "is ready" not in text


def test_nothing_held_keeps_the_old_lines():
    text = _page(needs_first=ONE_ASK, completeness_held=0, completeness={"held": 0})
    assert "1 thing is left for you. Everything else is filled" in text
    assert "Then " not in text and WHAT not in text


def test_nothing_held_and_nothing_to_answer():
    text = _page(decisions=[], completeness_held=0)
    assert "nothing is left for you to answer. Everything else is filled" in text and WHAT not in text


def test_unread_questions_still_say_there_may_be_more():
    text = _page(needs_first=ONE_ASK, questions_unread=True, **_held())
    assert (f"at least 1 thing is left for you, then 13 questions on {WHAT} (the questions could not be read just "
            "now, so there may be more)") in text


def test_the_detail_further_down_is_unchanged():
    text = _page(needs_first=ONE_ASK, **_held())
    assert "After you answer these, 2 records would still be held back when the records are written." in text
    assert "Claude asks 13 questions for these next." in text


def test_unread_with_nothing_listed_still_names_the_held_records():
    text = _page(decisions=[], questions_unread=True, **_held())
    assert (f"what is left for you is not known yet, beyond 13 questions on {WHAT} (the questions could not be read "
            "just now") in text


def test_what_happens_next_says_looks_right_does_not_release_them():
    text = _page(needs_first=ONE_ASK, **_held())
    assert (f"Then tell Claude {WHAT}, as “Left for you” says. Those records are held back until you do; “looks "
            "right” does not stand in for it.") in text
    assert "does not stand in for it" not in _page(needs_first=ONE_ASK, completeness_held=0)


def test_write_page_reports_the_held_records(monkeypatch, tmp_path):
    data = {"beamtime": "ZZ", "built": True, "records": [], "decisions": [], "totals": {}, **_held()}
    monkeypatch.setattr(RP, "page_data", lambda _d: data)
    out = RP.write_page(tmp_path, tmp_path / "p.html")
    assert out["held_back_records"] == 2 and out["held_back_groupings"] == 0 and out["held_back_questions"] == 13
    assert out["needs_you"] == 0
    assert out["statement"].endswith(f"2 records are still held back until it is known {WHAT}; Claude asks 13 "
                                     "questions on it next.")
    data.update(completeness_held=0, completeness={"held": 0})
    out = RP.write_page(tmp_path, tmp_path / "p.html")
    assert out["held_back_records"] == 0 and "held back" not in out["statement"]
    data.update(_held(held=3, recs=2, later=0))
    out = RP.write_page(tmp_path, tmp_path / "p.html")
    assert out["held_back_groupings"] == 1 and out["statement"].endswith(
        f"2 records and 1 grouping are still held back until it is known {WHAT}; the scientist tells Claude in the chat.")
    data.update(_held(held=1, recs=0, later=1))
    out = RP.write_page(tmp_path, tmp_path / "p.html")
    assert " 1 grouping is still held back" in out["statement"] and "record is" not in out["statement"]
