"""Slice 5d (28 Nov 2026): the question texts a fresh session ran into on a real beamtime, on SYNTHETIC files only.

* finding 11 — the potential-scale question says "nothing in the files suggests one" only when it carries no
  suggestion; when a reading suggests a scale, the text names it as a suggestion, never as what the files state;
* finding 12 — a cycling history names a unit only where the file-name token itself writes it; a bare number keeps
  the token's own words, and another file name or a logbook note that writes the number with a unit is shown in the
  why, never put into the words;
* finding 13 — ``bundle status`` names the counter question first while it is open; a counter question no answer
  can act on (no two names differ only in its open tokens) is informational, not asked, and holds nothing back; two
  names that differ only in the open tokens TOGETHER are shown; the question's context lists file names only (never
  the position key ``"2"`` as a name).
"""

from __future__ import annotations

import copy
import json
import shutil

import pytest

from isaac_api.local_import import bundle as B
from isaac_api.local_import import cli
from isaac_api.local_import import grouping as G
from isaac_api.local_import import labels as L
from isaac_api.local_import import mutations as M
from isaac_api.local_import import plain_asks as PA
from isaac_api.local_import import question_context as QC
from isaac_api.local_import import questions as Q
from isaac_api.local_import import status as S

from test_local_import_grouping_cli import FIXTURE, _folder

COUNTER = "Q-36dcf727f3"  # _qid("experiment", "naming_counter_positions", "rgq-experiment-counter-positions")
SCALE = "context.electrochemistry.potential_scale"


# --- finding 11: the scale question's text matches its suggestion state ---------------------------------------------


def test_no_hint_says_nothing_in_the_files_suggests_one():
    said = Q._scale_suggestion_clause([])
    assert said == ", so nothing in the files suggests one"


def test_an_ai_reading_is_named_as_a_suggestion_with_its_file():
    said = Q._scale_suggestion_clause([{"kind": "ai_suggestion", "literal": "RHE", "source_path": "Quillfeather notes.txt",
                                        "locator": "line 4", "quote": "all potentials vs RHE", "strength": "stated"}])
    assert "suggests RHE" in said and "Quillfeather notes.txt" in said and "not file evidence" in said
    assert "nothing" not in said


@pytest.fixture(scope="module")
def scale_pristine(tmp_path_factory):
    """Two SYN groups held at a potential (their names say so) and one that states none: the scale question exists."""
    import test_local_import_engine_xas as T

    tmp = tmp_path_factory.mktemp("s5d-scale")
    runs = [("01_SYN_ZzTestCat_base_060mV", 9, [T.scan_cols(10 + k) for k in range(2)]),
            ("02_SYN_ZzTestCat_base_120mV", 10, [T.scan_cols(40 + k) for k in range(2)]),
            ("03_SYN_ZzTestCat_base", 11, [T.scan_cols(60 + k) for k in range(2)])]
    root = tmp / "SYN_beamtime"
    T.write_beamtime(root, runs)
    out = tmp / "out"
    assert cli.main(["import", str(root), "--out", str(out)]) == 0
    M.group(out)
    return out


def test_the_scale_question_without_a_hint_never_claims_a_suggestion(scale_pristine):
    q = Q.question(Q.consolidate(M.load(scale_pristine)), Q.potential_scale_question_id())
    assert q["hints"] == [] and "nothing in the files suggests one" in q["text"]
    assert "nothing is suggested" not in q["text"]


def test_the_scale_question_with_a_reading_names_the_suggestion(scale_pristine, monkeypatch):
    """The per-group questions carry an AI reading of the scale (a logbook line): the beamtime question's text says
    what suggests it, and no longer that nothing is suggested (before: "nothing is suggested" beside an RHE hint)."""
    real = Q._potential_scale_question
    hint = {"kind": "ai_suggestion", "literal": "RHE", "source_path": "Quillfeather logbook.txt", "locator": "line 7",
            "quote": "potentials are quoted vs RHE", "strength": "inferred"}

    def with_hint(questions, *a, **k):
        for q in questions:
            if str(q.get("scope") or "").startswith("group:") and SCALE in dict(Q._value_paths(q)):
                q.setdefault("field_hints", {})[SCALE] = [hint]
        return real(questions, *a, **k)

    monkeypatch.setattr(Q, "_potential_scale_question", with_hint)
    q = Q.question(Q.consolidate(M.load(scale_pristine)), Q.potential_scale_question_id())
    assert q["hints"] and q["hints"][0]["literal"] == "RHE"
    assert "AI readings of Quillfeather logbook.txt suggest RHE (a suggestion to check" in q["text"]
    assert "nothing is suggested" not in q["text"] and "nothing in the files suggests" not in q["text"]
    assert q["question_id"] == Q.potential_scale_question_id()   # the id never moves with the text


# --- finding 12: a unit only where the token writes it ---------------------------------------------------------------


def test_a_token_that_writes_mV_names_the_unit():
    wording, why = L.history_reading("after1500mVCycling")
    assert wording == "after cycling up to 1500 mV" and "writes the unit itself" in why


def test_a_bare_number_another_name_writes_in_mV_keeps_the_tokens_words():
    index = {"mV": {1500: ["the file name after1500mVCycling"]}, "cycles": {}}
    wording, why = L.history_reading("after1500Cycling", index)
    assert wording == "after 1500 cycling" and "mV" not in wording
    assert "after1500mVCycling" in why and "say which" in why and "writes no unit" in why


def test_a_bare_number_a_note_calls_cycles_keeps_the_tokens_words():
    index = {"mV": {}, "cycles": {500: ["the logbook note 'after 500 cycles' (line 3)"]}}
    wording, why = L.history_reading("after500Cycling", index)
    assert wording == "after 500 cycling" and "500 cycles" in why and "say which" in why


def test_the_plain_caution_matches_the_rule():
    caution = PA._LABEL_CAUTION["history"]
    assert "only where the token itself writes one" in caution and "millivolts or cycles" in caution


# --- finding 13: the counter question ------------------------------------------------------------------------------


@pytest.fixture()
def syn(tmp_path):
    if not FIXTURE.is_dir():
        pytest.skip("synthetic fixture corpus not present")
    src, b = _folder(tmp_path), tmp_path / "bundle"
    assert cli.main(["import", str(src), "--out", str(b)]) == 0
    M.group(b)
    return b


def _counter(bundle):
    return next(q for q in Q.consolidate(bundle)["questions"] if q["kind"] == "naming_counter_positions")


def test_status_names_the_counter_question_before_the_blocking_ones(syn, capsys):
    assert cli.main(["bundle", "consent", str(syn), "--by", "SYN Scientist"]) == 0
    capsys.readouterr()
    facts = S.status(syn)["facts"]
    assert facts["naming"] == "counter_question_open"
    assert facts["next"].startswith("Ask the file-name counter question first") and "--regroup" in facts["next"]
    # answered: the next step moves on
    M.decide(syn, target_ids=["experiment"], decision="set_counter_positions", value=None, positions=[2],
             by="SYN Scientist", orcid=None)
    assert not S.status(syn)["facts"]["next"].startswith("Ask the file-name counter question")


def test_a_counter_question_that_can_join_names_is_asked_first(syn):
    q = _counter(M.load(syn))
    assert q["question_id"] == COUNTER and not q.get("informational") and q["order_critical"] is True
    assert G.counter_answer_pair(M.load(syn), [2]) == ["Q4_02_SYNcat_pH2_400mV", "Q4_03_SYNcat_pH2_400mV"]


def test_a_counter_question_no_answer_can_act_on_is_informational_and_holds_nothing_back(syn):
    """No two names differ only in the asked token (here the two names also differ in their potential): declaring it a
    counter could join or free nothing, so it is not asked, is not order critical and no group waits on it; the fill
    gate for numbers read by position is unchanged."""
    b = M.load(syn)
    b["runs"][1]["stem"] = b["runs"][1]["stem"].replace("400mV", "500mV")
    for gq in b["grouping_questions"]:
        if gq.get("kind") == "naming_counter_positions":
            gq["candidates_resolved_by_position"] = {}  # as grouping again over the renamed names would store it
    assert G.counter_answer_pair(b, [2]) is None
    q = _counter(b)
    assert q["question_id"] == COUNTER                       # the id is stable
    assert q["informational"] is True and q["nothing_to_regroup"] is True and q["order_critical"] is False
    assert "Nothing to ask now" in q["text"] and "still not filled" in q["text"]
    # no group waits on it (nothing a regroup could change) ...
    assert B.naming_question_open(b, regroup_only=True) is False
    assert all("counter question" not in " ".join(B.group_problems(b, g)) for g in b["record_groups"])
    # ... but a number read from that token by POSITION still waits: if it is a counter, that reading is wrong
    assert B.naming_question_open(b) is True and B.naming_check(b) == "counter_question_open"


def test_merge_candidates_grouping_says_an_answer_resolves_keep_the_question_asked(syn):
    """Review I2: no name pair, but the grouping stored merge candidates an answer at that position resolves (another
    reading of the name keeps them apart): the question is still asked and still holds the groups."""
    b = M.load(syn)
    b["runs"][1]["stem"] = b["runs"][1]["stem"].replace("400mV", "500mV")
    for gq in b["grouping_questions"]:
        if gq.get("kind") == "naming_counter_positions":
            gq["candidates_resolved_by_position"] = {"2": 1}
    assert G.counter_answer_pair(b, [2]) is None
    q = _counter(b)
    assert not q.get("informational") and q["order_critical"] is True
    assert B.naming_question_open(b, regroup_only=True) is True


def test_two_names_differing_only_in_the_open_tokens_together_are_shown(syn):
    b = M.load(syn)
    b["runs"][0]["stem"] = "Q4_02_SYNcat_7_400mV"
    b["runs"][1]["stem"] = "Q4_03_SYNcat_8_400mV"
    for gq in b["grouping_questions"]:
        if gq.get("kind") == "naming_counter_positions":
            gq["positions"] = [2, 4]
    q = _counter(b)
    assert not q.get("informational")
    assert "differ in this token alone" in q["text"] and "no two names here differ only there" not in q["text"]
    assert "Q4_[02]_SYNcat_[7]_400mV" in q["text"] and "Q4_[03]_SYNcat_[8]_400mV" in q["text"]
    assert q["example_names"]["together"] == ["Q4_[02]_SYNcat_[7]_400mV", "Q4_[03]_SYNcat_[8]_400mV"]


def test_the_counter_pair_compares_names_as_grouping_does():
    runs = lambda *stems: {"runs": [{"stem": s} for s in stems]}  # noqa: E731
    assert G.counter_answer_pair(runs("ZZ_01_x_000mV", "ZZ_02_x_0mV"), [2]) == ["ZZ_01_x_000mV", "ZZ_02_x_0mV"]
    assert G.counter_answer_pair(runs("ZZ_01_x_again", "ZZ_02_x"), [2]) == ["ZZ_01_x_again", "ZZ_02_x"]
    assert G.counter_answer_pair(runs("ZZ_01_x", "ZZ_02_y"), [2]) is None
    assert G.counter_answer_pair(runs("ZZ_x_15", "ZZ_x_16"), [G.LAST_POSITION]) == ["ZZ_x_15", "ZZ_x_16"]
    # review I2: a zero-padded last token is already a scan index to grouping, so `last` joins nothing more
    assert G.counter_answer_pair(runs("ZZ_x_015", "ZZ_x_016"), [G.LAST_POSITION]) is None
    assert G.counter_answer_pair(runs("ZZ_01_x_3", "ZZ_02_x_4"), [2]) is None
    assert G.counter_answer_pair(runs("ZZ_01_x_3", "ZZ_02_x_4"), [2], counter_positions=[4]) == ["ZZ_01_x_3", "ZZ_02_x_4"]
    assert G.counter_answer_pair(runs("ZZ_01_x", "ZZ_02_y"), []) is None


def test_the_counter_questions_context_lists_file_names_never_a_position(syn):
    b = M.load(syn)
    q = _counter(b)
    assert set(q["example_names"]) == {"2"}
    got = QC._example_files(QC.Index(b, syn), [], q)
    assert got is not None and "2" not in got["names"] and "1" not in got["names"]
    assert got["names"][:2] == ["Q4_[02]_SYNcat_pH2_400mV", "Q4_[03]_SYNcat_pH2_400mV"]
    assert all(not n.isdigit() for n in got["names"])


def test_review_minor_history_wording_is_one_per_question(tmp_path):
    """A token's groups read the same within one history question: once the scientist worded it for one group, the
    other groups of that token are proposed the same words, not this build's wording beside them."""
    import sys as _sys
    from pathlib import Path as _P

    _sys.path.insert(0, str(_P(__file__).resolve().parent))
    from test_local_import_condition_labels import CHAIN, OTHER, _corpus, _group  # noqa: E402

    from isaac_api.local_import import cli as _cli, labels as _L, mutations as _M

    out = tmp_path / "bundle"
    assert _cli.main(["import", str(_corpus(tmp_path)), "--out", str(out)]) == 0
    assert _cli.main(["bundle", "group", str(out)]) == 0
    b = _M.load(out)
    first = _group(b, CHAIN[0])
    q = next(q for q in _L.label_questions(b, include_answered=True) if q["partition"] == "history=beforecycling")
    _L.decide(b, q, decision="correct", value="SYN pristine, never cycled", only=f"group:{first['group_id']}",
              by="Synthetic Scientist", orcid=None, note=None)
    p = next(x for x in _L.proposals(b) if x["label"] == "history" and x["partition"] == "history=beforecycling")
    other = next(i for i in p["items"] if i["first_file"] == OTHER)
    assert other["value"] == "SYN pristine, never cycled" and other["said"]["wording_from_answer"] is True
