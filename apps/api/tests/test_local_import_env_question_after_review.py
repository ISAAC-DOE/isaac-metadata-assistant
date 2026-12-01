"""The environment-convention question after the end review (bug seen on a real beamtime).

The operando common-sense rule fills the environment of runs held at a potential (yellow) and the question is
informational. Once the scientist confirms those fills in the end review (``scientist_confirmed`` with a ``review``
block) the question must stay informational (same id), and say the fills were checked; it must never come back as a
blocking ask. A filled run in no built record is not in the review: the question says so by name. Synthetic only.
"""
from __future__ import annotations

import shutil
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))

from test_local_import_common_sense import BY, ENV, UNITS, _import, _miss, _notes  # noqa: E402

from isaac_api.local_import import bundle as B  # noqa: E402
from isaac_api.local_import import mutations as M  # noqa: E402
from isaac_api.local_import import plain_asks as PA  # noqa: E402
from isaac_api.local_import import questions as Q  # noqa: E402
from isaac_api.local_import import records as R  # noqa: E402
from isaac_api.local_import import review as RV  # noqa: E402

LEFTOVER = "16_04_ZZ4_base_OER_filter35_700mV"  # its name and headers disagree: its group is asked, so in no record


@pytest.fixture(scope="module")
def imported(tmp_path_factory) -> tuple[Path, Path]:
    """The shaped beamtime: 21 potential-held runs in built records, one (the name/header conflict) in none."""
    return _import(tmp_path_factory.mktemp("envrev"))


@pytest.fixture(scope="module")
def imported_all(tmp_path_factory) -> tuple[Path, Path]:
    """The same beamtime with no conflict and no discard remark: every potential-held run is in a built record."""
    notes = [line.replace("FILTER 35 from here", "") for line in _notes(remark_3="ran fine")]
    return _import(tmp_path_factory.mktemp("envrevall"), units={**UNITS, LEFTOVER: [35, 35]}, notes=notes)


def _copy(imported_dir: Path, tmp_path: Path) -> Path:
    bdir = tmp_path / "bundle"
    shutil.copytree(imported_dir, bdir)
    return bdir


@pytest.fixture()
def built(imported, tmp_path) -> Path:
    bdir = _copy(imported[1], tmp_path)
    R.build_records(bdir)
    return bdir


@pytest.fixture()
def built_all(imported_all, tmp_path) -> Path:
    bdir = _copy(imported_all[1], tmp_path)
    R.build_records(bdir)
    return bdir


def _env_q(bdir: Path):
    return next((q for q in Q.consolidate(M.load(bdir))["questions"] if q["kind"] == Q.ENV_CONVENTION_KIND), None)


def _env_fills(b) -> list[dict]:
    return [m for m in b["missing_values"] if m["target_field_path"] == ENV and m["run_id"]
            and (m.get("fill") or {}).get("rule_id") == B.FILL_OPERANDO_RULE_ID]


def _accept(bdir: Path) -> None:
    """The end review, accepted as the skill does: the listing shown, then accepted."""
    shown = RV.review(bdir)
    assert RV.accept(bdir, by="SYN Scientist", apply=True, listing=shown["listing"])["recorded"] is True


def _plain(bdir: Path, q: dict) -> dict:
    b = M.load(bdir)
    return PA.annotate([q], b, bdir, Q.consolidate(b))[0]


def test_before_the_review_every_run_in_a_record_is_yellow_and_to_be_checked(built_all):
    b = M.load(built_all)
    assert len(_env_fills(b)) == 22 and not [m for m in _env_fills(b) if B.is_reviewed_fill(m)]
    q = _env_q(built_all)
    assert q["question_id"] == Q.ENV_CONVENTION_QUESTION_ID and q["informational"] and q["blocking"] is False
    assert q["resolved_by"]["colour"] == B.COLOUR_YELLOW
    assert "It is yellow: check it in the review." in q["text"] and "no record yet" not in q["text"]
    assert "listed in the review and the final check" in q["why"]


def test_before_the_review_a_run_in_no_record_is_named_and_not_sent_to_the_review(built):
    q = _env_q(built)
    assert q["blocking"] is False and q["informational"] is True and q["resolved_by"]["colour"] == B.COLOUR_YELLOW
    assert f"The other one ({LEFTOVER}) is yellow too, but it is in no record yet, so the review does not show it." in q["text"]
    assert "21 of them are yellow: check them in the review." in q["text"]
    assert "It is yellow: check it in the review." not in q["text"]
    assert "the others are in no record yet" in q["why"]
    assert q["resolved_by"]["not_in_a_record_yet"] == 1


def test_after_the_review_binds_every_run_the_question_is_not_blocking_and_says_it_was_checked(built_all):
    before = _env_q(built_all)
    _accept(built_all)
    b = M.load(built_all)
    fills = _env_fills(b)
    assert len(fills) == 22 and all(B.is_reviewed_fill(m) for m in fills)  # the real review bound them all
    q = _env_q(built_all)
    assert q is not None and q["question_id"] == before["question_id"] == Q.ENV_CONVENTION_QUESTION_ID
    assert q["blocking"] is False and q["informational"] is True
    assert q["resolved_by"]["colour"] == B.COLOUR_GREEN and q["resolved_by"]["rule_id"] == B.FILL_OPERANDO_RULE_ID
    assert "yellow" not in q["text"] and "check it in the review" not in q["text"]
    assert "You checked it in the review." in q["text"] and "you checked it in the review" in q["not_asked_because"]
    assert len(q["covers_value_ids"]) == 22
    assert not [x for x in Q.consolidate(b)["questions"] if x.get("blocking") and x["kind"] == Q.ENV_CONVENTION_KIND]
    plain = _plain(built_all, q)
    assert plain["ask"].startswith("You checked this in the review: the 22 measurements (")
    assert "I worked this out" not in plain["ask"] and "tell me if it's wrong" not in plain["ask"]
    assert "?" not in plain["ask"] and plain["suggested"]["basis"] == "checked in the review"
    assert "You checked it in the review" in plain["plain_detail"]


def test_the_real_review_of_a_mixed_beamtime_says_how_many_were_checked_and_names_the_leftover(built):
    """21 runs are in built records and reviewed; the name/header-conflict run is in none and stays yellow."""
    _accept(built)
    b = M.load(built)
    fills = _env_fills(b)
    reviewed = [m for m in fills if B.is_reviewed_fill(m)]
    assert len(reviewed) == 21 and len(fills) == 22
    q = _env_q(built)
    assert q["question_id"] == Q.ENV_CONVENTION_QUESTION_ID and q["blocking"] is False and q["informational"] is True
    assert q["resolved_by"]["colour"] == B.COLOUR_YELLOW
    assert "You checked 21 of them in the review." in q["text"]
    assert f"The other one ({LEFTOVER}) is yellow, but it is in no record yet, so the review does not show it." in q["text"]
    assert "check it in the review" not in q["text"] and len(q["covers_value_ids"]) == 22
    plain = _plain(built, q)
    assert plain["ask"].startswith("I worked this out:") and plain["suggested"]["basis"] == "worked out by common sense"
    assert "Measurements in no record yet" in plain["plain_detail"]


def test_a_reviewed_run_whose_binding_broke_is_in_a_record_so_it_is_sent_to_the_review(built_all):
    _accept(built_all)
    b = M.load(built_all)
    victim = _env_fills(b)[0]
    broken = {k: v for k, v in victim.items() if k != "review"}
    broken["value_state"] = B.STATE_FILLED
    mixed = {**b, "missing_values": [broken if m["value_id"] == victim["value_id"] else m for m in b["missing_values"]]}
    q = Q._environment_convention_question(mixed)
    assert q["blocking"] is False and q["informational"] is True and q["resolved_by"]["colour"] == B.COLOUR_YELLOW
    assert "You checked 21 of them in the review." in q["text"]
    assert "1 of them is yellow: check it in the review." in q["text"] and "no record yet" not in q["text"]
    assert len(q["covers_value_ids"]) == 22


def test_a_scientist_answer_still_ends_the_question_after_a_review(built):
    _accept(built)
    M.decide(built, target_ids=["experiment"], decision=B.ENVIRONMENT_CONVENTION_DECISION, value="in_situ", **BY)
    assert _env_q(built) is None


def test_a_reviewed_run_with_its_own_answer_leaves_the_convention_without_it(built):
    _accept(built)
    b = M.load(built)
    reviewed = [m for m in _env_fills(b) if B.is_reviewed_fill(m)]
    victim = reviewed[0]
    M.decide(built, target_ids=[victim["value_id"]], decision="correct", value="in_situ", **BY)
    q = _env_q(built)
    assert q is not None and q["blocking"] is False and q["informational"] is True
    assert q["question_id"] == Q.ENV_CONVENTION_QUESTION_ID
    assert victim["value_id"] not in q["covers_value_ids"] and len(q["covers_value_ids"]) == 21
    assert "You checked 20 of them in the review." in q["text"]


def test_a_context_run_is_a_group_member_but_not_in_a_record_so_the_review_never_lists_it(built_all):
    """grouping adds a context run to member_run_keys AND context_run_keys; compose_group fills nothing on it."""
    b = M.load(built_all)
    victim = _env_fills(b)[0]
    key = next(r["run_key"] for r in b["runs"] if r["run_id"] == victim["run_id"])
    groups = []
    for g in b["record_groups"]:
        if key in (g.get("member_run_keys") or ()):
            g = {**g, "context_run_keys": [*(g.get("context_run_keys") or ()), key]}
        groups.append(g)
    q = Q._environment_convention_question({**b, "record_groups": groups})
    stem = next(r["stem"] for r in b["runs"] if r["run_id"] == victim["run_id"])
    assert q["blocking"] is False and q["informational"] is True
    assert q["resolved_by"]["not_in_a_record_yet"] == 1
    assert f"The other one ({stem}) is yellow too, but it is in no record yet, so the review does not show it." in q["text"]
    assert "21 of them are yellow: check them in the review." in q["text"]


def test_with_no_record_group_built_nothing_is_sent_to_the_review(built_all):
    b = M.load(built_all)
    groups = [{**g, "status": "proposed", "taken_by_rule": None} for g in b["record_groups"]]
    q = Q._environment_convention_question({**b, "record_groups": groups})
    assert q["blocking"] is False and q["resolved_by"]["not_in_a_record_yet"] == 22
    assert q["text"].count("in no record yet") == 1 and "They are yellow, but they are in no record yet" in q["text"]
    assert "check it in the review" not in q["text"] and "Those in a record" not in q["why"]
    assert "do not list it" in q["why"]


# (n, checked, listed in a record, unlisted) -> every sentence stays true and natural for every mix
_TABLE = [
    (1, 1, 0, 0, "You checked it in the review."),
    (5, 5, 0, 0, "You checked it in the review."),
    (5, 0, 5, 0, "It is yellow: check it in the review."),
    (1, 0, 1, 0, "It is yellow: check it in the review."),
    (5, 0, 0, 5, "They are yellow, but they are in no record yet, so the review does not show them."),
    (1, 0, 0, 1, "It is yellow, but it is in no record yet, so the review does not show it."),
    (5, 0, 4, 1, "4 of them are yellow: check them in the review. The other one (N) is yellow too, but it is in no "
                 "record yet, so the review does not show it."),
    (5, 0, 1, 4, "1 of them is yellow: check it in the review. The other 4 (N) are yellow too, but they are in no "
                 "record yet, so the review does not show them."),
    (5, 2, 3, 0, "You checked 2 of them in the review. 3 of them are yellow: check them in the review."),
    (5, 4, 0, 1, "You checked 4 of them in the review. The other one (N) is yellow, but it is in no record yet, so the "
                 "review does not show it."),
    (5, 3, 0, 2, "You checked 3 of them in the review. The other 2 (N) are yellow, but they are in no record yet, so "
                 "the review does not show them."),
    (5, 1, 2, 2, "You checked 1 of them in the review. 2 of them are yellow: check them in the review. The other 2 (N) "
                 "are yellow too, but they are in no record yet, so the review does not show them."),
]


@pytest.mark.parametrize("n,checked,listed,unlisted,expected", _TABLE)
def test_the_status_is_true_and_natural_for_every_mix(n, checked, listed, unlisted, expected):
    status, shown = Q._environment_status(n, checked, listed, "N", unlisted)
    assert status == expected
    assert not status[:1].islower() and "  " not in status and not status.startswith("N ")
    if unlisted == 0:
        assert "no record" not in shown and "listed in the review" in shown or checked == n
    elif listed == 0:
        assert "no record yet" in shown and "Those in a record" not in shown
    else:
        assert "Those in a record are listed" in shown
