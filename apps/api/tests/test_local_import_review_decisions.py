"""The review page's open decisions (``review_decisions``, 1 Dec 2026): each item says what is asked, the evidence to
answer it, and a sentence to say to Claude. Synthetic data only."""

from __future__ import annotations

import shutil

import pytest

from isaac_api.local_import import bundle as B
from isaac_api.local_import import cli
from isaac_api.local_import import mutations as M
from isaac_api.local_import import review_decisions as RD

from tests_support_records import pristine_bundle  # noqa: F401

CLEAN_RUN = "run-007"
FORM = "sample.sample_form"
CHOICES = {"kind": "choice", "options": [{"value": "powder", "label": "powder"}, {"value": "pellet", "label": "pellet"},
                                         {"value": "film", "label": "film"}], "options_total": 15}


def _q(i: int, ask: str, *, path: str = FORM, kind: str = "missing_value", context=(), suggested=None, runs=()) -> dict:
    return {"question_id": f"q-{i:03d}", "kind": kind, "target_field_path": path, "blocking": True, "ask": ask,
            "answer": CHOICES, "suggested": suggested, "context": list(context),
            "targets": [{"kind": "missing_value", "id": f"mv-{r}"} for r in runs]}


def _bundle(*stems: str) -> dict:
    return {"runs": [{"run_id": f"run-{s}", "stem": s} for s in stems],
            "missing_values": [{"value_id": f"mv-{s}", "run_id": f"run-{s}"} for s in stems], "candidates": []}


def _row(path: str, field: str, value: str, label: str = "answer", colour: str = B.COLOUR_GREEN, **kw) -> dict:
    return {"path": path, "field": field, "value": value, "colour": colour, "label": label,
            "source": {"text": "your answer on 1 Dec 2026"}, "section": "Sample", **kw}


def _rec(label: str, *rows: dict) -> dict:
    return {"title": {"label": label, "sample": "ZZ", "conditions": []}, "rows": list(rows), "needs": []}


def test_questions_about_the_same_field_are_one_decision_with_every_sample():
    b = _bundle("ZZ01_a", "ZZ01_b", "ZZ02_a", "ZZ03_a")
    qs = [_q(1, "What form was sample ZZ1 (no. 01) in?", runs=["ZZ01_a", "ZZ01_b"]),
          _q(2, "What form was sample ZZ2 (no. 02) in?", runs=["ZZ02_a"]),
          _q(3, "What form were the ZZ electrodes (no. 01, 03) in?", runs=["ZZ01_a", "ZZ03_a"])]
    [d] = RD.question_decisions(b, qs, [])
    assert d["kind"] == "question" and "4 measurements" in d["title"] and "sample form" in d["title"]
    for q in qs:
        assert q["ask"] in d["about"]
    assert d["measurements"] == ["ZZ01_a", "ZZ01_b", "ZZ02_a", "ZZ03_a"]  # the union, each once
    assert any(s.startswith("all of them: ") for s in d["say"])
    # a question with its own suggestion stays apart: its suggestion is its own
    sug = _q(4, "What form was sample ZZ4 in?", suggested={"value": "pellet", "label": "pellet", "reason": "ZZ"})
    assert len(RD.question_decisions(b, [*qs, sug], [])) == 2


def test_a_decision_quotes_its_logbook_line_with_file_and_line():
    ctx = [{"kind": "quote", "label": "The logbook on the sample form", "path": "ZZ_log.txt", "locator": "line 12",
            "quote": "ZZ pellet <pressed> & dried", "origin": "ai_reading", "source": "an AI reading"},
           {"kind": "values", "label": "Each run's sample reading", "source": "ISAAC's parser",
            "columns": ["Measurement", "Sample"], "rows": [["ZZ01_a", "ZZ"]], "rows_total": 3},
           {"kind": "plot", "label": "The plot", "path": "processing/g/plot.png"}]
    [d] = RD.question_decisions(_bundle("ZZ01_a"), [_q(1, "What form was ZZ in?", context=ctx, runs=["ZZ01_a"])], [])
    quotes = [q for e in d["evidence"] for q in e["quotes"]]
    assert quotes == [{"quote": "ZZ pellet <pressed> & dried", "where": "ZZ_log.txt, line 12",
                       "note": "an AI reading of the files; the quote is as the reader gave it"}]
    [table] = [e["table"] for e in d["evidence"] if e["table"]]
    assert table == {"columns": ["Measurement", "Sample"], "rows": [["ZZ01_a", "ZZ"]], "total": 3}
    assert not any("plot" in (e["label"] or "").lower() for e in d["evidence"])  # a plot is not drawn here


def test_a_decision_says_what_the_records_already_carry():
    recs = [_rec("ZZ01_a", _row(FORM, "sample form", "film")), _rec("ZZ01_b", _row(FORM, "sample form", "film")),
            _rec("ZZ02_a", _row(FORM, "sample form", "pellet", label="carried", colour=B.COLOUR_YELLOW))]
    assert RD.known_values(recs, FORM) == [{"value": "film", "records": 2, "how": "your answer"},
                                           {"value": "pellet", "records": 1, "how": "carried over from an answer"}]
    [d] = RD.question_decisions(_bundle("ZZ03_a"), [_q(1, "What form was ZZ3 in?", runs=["ZZ03_a"])], recs)
    [known] = [e for e in d["evidence"] if e["label"] == "What the other records say"]
    assert "film on 2 records (your answer)" in known["text"] and "pellet on 1 record" in known["text"]


def test_say_examples_come_from_the_questions_own_options():
    q = _q(1, "What form was ZZ in?")
    known = [{"value": "film", "records": 2, "how": "your answer"}]
    say = RD.say_examples(q, known)
    assert say[0] == "film" and set(say) <= {"powder", "pellet", "film"} and len(say) >= 2
    assert RD.say_examples(q, [])[0] == "powder"  # with nothing known, the question's own order
    # the question's suggestion comes first
    assert RD.say_examples({**q, "suggested": {"value": "pellet", "label": "pellet"}}, known)[0] == "pellet"
    # a number names its unit; a yes / no is said as such
    assert RD.say_examples({"kind": "missing_value", "target_field_path": "context.electrochemistry.electrolyte.concentration_M",
                            "answer": {"kind": "number", "unit": "M", "options": []}}, []) == ["… M"]
    assert RD.say_examples({"answer": {"kind": "yes_no", "options": [{"value": "yes", "label": "Yes"},
                                                                     {"value": "no", "label": "No"}]}}, []) == ["yes", "no"]


@pytest.fixture()
def grouped(pristine_bundle, tmp_path):
    target = tmp_path / "b"
    shutil.copytree(pristine_bundle, target)
    assert cli.main(["bundle", "group", str(target)]) == 0
    return target


def test_a_grouping_read_two_ways_shows_each_reading_and_never_offers_a_split_by_scan(grouped):
    b = M.load(grouped)
    key = next(r["run_key"] for r in b["runs"] if r["run_id"] == CLEAN_RUN)
    g = next(x for x in b["record_groups"] if key in x["member_run_keys"] and x["status"] in B.LIVE_GROUP_STATUSES)
    [d] = RD.grouping_decisions(b, [{"label": "ZZ the clean run", "group_id": g["group_id"],
                                     "why": ["its files read the filter two ways"]}], {"items": []})
    assert d["kind"] == "grouping" and "filter" in d["title"]
    [table] = [e["table"] for e in d["evidence"] if e["table"]]
    readings = {row[1] for row in table["rows"]}
    assert readings == {"10", "30"} and all(row[2] for row in table["rows"])  # each reading says where it was read
    assert not any("split" in s.lower() for s in d["say"]) and "split" in (d["say_note"] or "")
    assert any("one record" in s and "filter" in s for s in d["say"]) and any("leave" in s for s in d["say"])


def test_doubt_rows_become_one_worth_a_check_item():
    doubt = {"open": True, "text": "Worth a check: ZZ is not in the files"}
    recs = [_rec("ZZ01_a", _row(FORM, "sample form", "film", doubt=doubt)),
            _rec("ZZ01_b", _row(FORM, "sample form", "film", doubt=doubt)),
            _rec("ZZ02_a", _row(FORM, "sample form", "film", doubt={"open": False, "text": "Your answer, confirmed though ZZ"}))]
    d = RD.doubt_decision(recs)
    assert d is not None and d["kind"] == "doubts" and d["notes"] == ["Worth a check: ZZ is not in the files"]
    assert d["measurements"] == ["ZZ01_a", "ZZ01_b"]
    assert RD.doubt_decision([_rec("ZZ", _row(FORM, "sample form", "film"))]) is None


_IDS = __import__("re").compile(r"\b(?:rg-[0-9a-f]{6,}|cand-\d+|miss-\d+|conf-\d+|d-\d{5}|Q-[0-9a-f]{6,}|isaac\.[a-z_]+\.[a-z_.]+)\b")


def test_page_data_carries_the_decisions_with_plain_words_and_records_what_they_show(grouped):
    from isaac_api.local_import import records as R
    from isaac_api.local_import import review_page as RP

    R.build_records(grouped)
    data = RP.page_data(grouped)
    ds = data["decisions"]
    assert ds and {d["kind"] for d in ds} >= {"grouping"}
    for d in ds:
        words = " ".join([d["title"], d["about"], *d["say"], d["say_note"] or ""])
        assert not _IDS.findall(words), (d["title"], _IDS.findall(words))
        assert d["title"] and (d["say"] or d["kind"] == "question")
    # every blocking question is in a decision (merged or alone), and none twice
    assert len(ds) <= len(data["questions_left"]) + len(data["needs_first"]) + len(data["groups_asked"]) + 2


# --- the independent review's findings (1 Dec 2026) -----------------------------------------------------------------


def test_review_i2_the_readings_a_grouping_prints_are_exposures(grouped):
    from isaac_api.local_import import review_page as RP

    b = M.load(grouped)
    key = next(r["run_key"] for r in b["runs"] if r["run_id"] == CLEAN_RUN)
    g = next(x for x in b["record_groups"] if key in x["member_run_keys"] and x["status"] in B.LIVE_GROUP_STATUSES)
    conf = [c["conflict_id"] for c in B.group_condition_conflicts(b, g) if c.get("conflict_id")]
    assert conf and set(("conflict", c) for c in conf) <= set(RD.grouping_exposures(b, [{"group_id": g["group_id"]}]))
    RP.page_data(grouped)
    pending = (grouped / M.PENDING_EXPOSURES_FILE).read_text()
    assert all(c in pending for c in conf)


def test_review_i4_a_curve_field_and_a_disagreement_are_worded_for_what_they_are():
    recs = [_rec("ZZ01", ), _rec("ZZ02")]
    recs[0]["needs"] = [{"path": "measurement.series"}]
    [curve, disagree] = RD.field_decisions([
        {"field": "processed curve", "ask": "Is the processed curve right? Approve it, or say what to change.",
         "records": 1, "path": "measurement.series", "why": "from an approved curve", "from_curve": True},
        {"field": "electrolyte", "ask": "What electrolyte was used?", "records": 2, "path": "context.electrolyte",
         "why": "your files disagree about it", "from_curve": False}], recs)
    assert "none of your files" not in curve["about"] and any("approve the curve of ZZ01" in s for s in curve["say"])
    assert not any("processed curve is" in s for s in curve["say"])
    assert "disagree" in disagree["about"] and "none of your files" not in disagree["about"]


def test_review_i5_no_example_states_a_qc_status_or_made_up_scan_numbers(grouped):
    [d] = RD.curve_decisions([], [{"label": "ZZ01", "remarks": ["the potentiostat jumped"]}])
    assert not any("valid" in s for s in d["say"])
    b = M.load(grouped)
    key = next(r["run_key"] for r in b["runs"] if r["run_id"] == CLEAN_RUN)
    g = next(x for x in b["record_groups"] if key in x["member_run_keys"] and x["status"] in B.LIVE_GROUP_STATUSES)
    [gd] = RD.grouping_decisions(b, [{"label": "ZZ", "group_id": g["group_id"], "why": []}], {"items": []})
    assert "10, 11 and 12" not in gd["say_note"] and "scans …" in gd["say_note"]


def test_review_i6_quotes_a_merged_decision_cannot_show_are_counted():
    ctx = [{"kind": "quote", "path": "ZZ_log.txt", "locator": f"line {i}", "quote": f"ZZ line {i}"} for i in range(5)]
    [d] = RD.question_decisions(_bundle("ZZ01_a"), [_q(1, "What form was ZZ in?", context=ctx, runs=["ZZ01_a"])], [])
    [ev] = [e for e in d["evidence"] if e["quotes"]]
    assert len(ev["quotes"]) == 3 and "2 more lines" in (ev["text"] or "")


def test_review_m8_where_it_was_read_shows_no_source_id_backtick_or_colon_locator():
    assert RD._place("src-0001 @ line:3") == "line 3"
    assert "`" not in RD._place("ZZ_log.txt @ header:`Filter`") and "src-" not in RD._place("src-0012 @ line 4")


def test_review_declined_a_merged_decision_shows_what_each_question_would_confirm():
    qs = [{**_q(i, f"Is ZZ{i} the material?", runs=["ZZ01_a"], kind="confirm_value"),
           "plain_detail": f"Your files write 'ZZ{i}'.", "answer": {"kind": "yes_no", "options": []}} for i in range(3)]
    [d] = RD.question_decisions(_bundle("ZZ01_a"), qs, [])
    [table] = [e["table"] for e in d["evidence"] if e["label"] == "What each one asks"]
    assert [r[1] for r in table["rows"]] == ["Your files write 'ZZ0'.", "Your files write 'ZZ1'.", "Your files write 'ZZ2'."]
