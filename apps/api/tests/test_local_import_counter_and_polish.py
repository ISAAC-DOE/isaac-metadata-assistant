"""Slice 5f (DEC-105): the file-name counter deduced from a file sequence, and what a second fresh-session run found.

SYNTHETIC data only (samples ZZ1, ZZ2, YY1, every value invented, year 2100). The finding: on a real beamtime the
counter question ("is the leading number a file sequence or part of the sample name?") stood unanswered, held EVERY group
back and blocked every fill bound to a run by its name, while the logbook's File Number column listed the same numbers.

* ``isaac.group.counter_from_sequence.v1`` (yellow) deduces the counter from a File Number column, from a stated reading
  (``grouping.counter_positions``), or from the scans' own start times; it refuses a token that is not zero-padded,
  a number two files share without a repeat marker, numbers out of time order, and runs the logbook names as different
  samples; any scientist answer to the counter question replaces it;
* with it, the groups are taken and a logbook line bound by the name's sample number fills;
* without it, the counter question is asked first and alone (status, `bundle questions --blocking-only`), and
  build-records, status and `after_loading` say what it holds;
* a value written with and without the field's own unit is one value; every condition that holds a group back has a
  question id; the environment-convention question has its plain ask; `review --html` exits as `review --json` does;
  `bundle list processing-results --reasons` gives every result's scan decisions in one call.
"""

from __future__ import annotations

import copy
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_local_import_logbook_section_facts as F  # noqa: E402

from isaac_api.local_import import bundle as B  # noqa: E402
from isaac_api.local_import import cli  # noqa: E402
from isaac_api.local_import import grouping as G  # noqa: E402
from isaac_api.local_import import mutations as M  # noqa: E402
from isaac_api.local_import import plain_asks as PA  # noqa: E402
from isaac_api.local_import import questions as Q  # noqa: E402
from isaac_api.local_import import records as R  # noqa: E402
from isaac_api.local_import import status as ST  # noqa: E402
from isaac_api.local_import import suggestions as S  # noqa: E402

BY = {"by": "SYN Scientist", "orcid": None}
MODEL = "syn-reader-model"
NOTES = F.NOTES
CELL = "context.electrochemistry.cell_type"

#: the repeat pair 01/02 of ZZ1 differs ONLY in the leading number; YY1's section lists no file numbers
UNITS = {
    "01_01_ZZ1_acid_filter10_100mV": 1,
    "02_01_ZZ1_acid_filter10_100mV": 2,
    "03_02_ZZ2_base_filter10_100mV": 3,
    "04_04_YY1_film_filter10_100mV": 4,
    "05_04_YY1_film_filter10_100mV": 5,
}


def _notes(file_numbers: bool = True, extra: tuple[str, ...] = ()) -> list[str]:
    head = ["SYNTHETIC notes -- invented, no real beamtime, no real person.", "", "Beam January 1-2, 2099", ""]
    if not file_numbers:
        return head + ["Sample 1 ZZ1 in acid", "Sample 2 ZZ2 in base", "Sample 4", "Cell: H-cell", "", *extra]
    return head + [
        "Sample 1 ZZ1 in acid", *F._table([(1, "01", "Sets the working potential to 0.1 V", ""),
                                           (2, "02", "Sets the working potential to 0.1 V", "again")]), "",
        "Sample 2 ZZ2 in base", *F._table([(1, "03", "Sets the working potential to 0.1 V", "")]), "",
        # a section with an empty File Number column: it reaches YY1's runs only through the names' sample number
        "Sample 4", "Cell: H-cell", *F._table([(1, "", "Sets the working potential to 0.1 V", "")]), "",
        *extra,
    ]


def _import(tmp: Path, units=UNITS, *, notes=None, group=True) -> tuple[Path, Path]:
    root = tmp / "SYN_counter_beamtime"
    root.mkdir(parents=True)
    for stem, hour in units.items():
        F._unit(root, stem, [10, 10], hour)
    (root / NOTES).write_text("\r\n".join(notes if notes is not None else _notes()) + "\r\n", encoding="utf-8")
    out = tmp / "out"
    assert cli.main(["import", str(root), "--out", str(out)]) == 0
    if group:
        M.group(out)
    return root, out


def _members(b) -> list[list[str]]:
    stem = {r["run_key"]: r["stem"] for r in b["runs"]}
    return sorted(sorted(stem[k][:2] for k in g["member_run_keys"]) for g in b["record_groups"]
                  if g["status"] in B.LIVE_GROUP_STATUSES)


def _cell(b, prefix="04_"):
    rid = next(r["run_id"] for r in b["runs"] if r["stem"].startswith(prefix))
    return next(c for c in b["candidates"] if c["run_id"] == rid and c.get("target_field_path") == CELL
                and c.get("value") == "h_cell")


@pytest.fixture(scope="module")
def stated(tmp_path_factory):
    return _import(tmp_path_factory.mktemp("stated"))


# --- 1. the deduction --------------------------------------------------------------------------------------------------


def test_a_file_number_column_deduces_the_leading_counter_and_the_groups_are_taken(stated):
    _, out = stated
    b = M.load(out)
    d = G.counter_deduction(b)
    assert d is not None and d["rule_id"] == G.COUNTER_DEDUCTION_RULE_ID == "isaac.group.counter_from_sequence.v1"
    assert d["positions"] == [1] and d["basis"] == "file_number_column" and d["colour"] == B.COLOUR_YELLOW
    assert d["statement"].startswith("I read the 1st number of the file names as a file sequence counter because")
    # the repeats of one measurement are ONE group. 01 + 02 are listed in one File Number table (one sample's section):
    # shown to be repeats, taken by rule. 04 + 05 are listed in no table and carry no repeat marker (review of 5f, C1 /
    # I5): nothing shows they are repeats, so that group waits on the counter question; 03 is taken
    assert _members(b) == [["01", "02"], ["03"], ["04", "05"]]
    live = [g for g in b["record_groups"] if g["status"] in B.LIVE_GROUP_STATUSES]
    stem = {r["run_key"]: r["stem"][:2] for r in b["runs"]}
    taken = {tuple(sorted(stem[k] for k in g["member_run_keys"])): B.taken_rule(g) for g in live}
    assert taken == {("01", "02"): B.GROUP_CLEAN_RULE_ID, ("03",): B.GROUP_CLEAN_RULE_ID, ("04", "05"): None}
    joined = G.deduction_joined_groups(b)
    assert sorted(j["confirmed_by"] or "" for j in joined.values()) == ["", "file_number_table"]
    assert not B.naming_question_open(b) and B.naming_check(b) == "deduced" and "deduced" in B.NAMING_SETTLED
    assert B.validate_bundle(b) == [] and b["format_version"] == B.FORMAT_VERSION == "1.30.0"
    assert B.FILL_RULE_SET == 10 and "DEC-105" in B.CHANGES_ADDED_IN["1.26.0"]


def test_with_the_deduction_a_name_bound_logbook_line_fills(stated):
    _, out = stated
    c = _cell(M.load(out))
    assert "the number is the only link" in c["rule"] and c["value_state"] == B.STATE_FILLED


@pytest.fixture(scope="module")
def confirmed(tmp_path_factory):
    """Every join shown to be repeats: 01 + 02 in one File Number table, 05 a repeat (`_again`) of 04."""
    units = {(k + "_again" if k.startswith("05_") else k): h for k, h in UNITS.items()}
    return _import(tmp_path_factory.mktemp("confirmed"), units)


def test_when_every_join_is_shown_every_group_is_taken(confirmed):
    _, out = confirmed
    b = M.load(out)
    live = [g for g in b["record_groups"] if g["status"] in B.LIVE_GROUP_STATUSES]
    assert _members(b) == [["01", "02"], ["03"], ["04", "05"]]
    assert all(B.taken_rule(g) == B.GROUP_CLEAN_RULE_ID for g in live)
    assert sorted(j["confirmed_by"] for j in G.deduction_joined_groups(b).values()) == ["file_number_table",
                                                                                         "repeat_marker"]


def test_a_join_nothing_shows_is_a_repeat_makes_the_question_asked_first(stated):
    _, out = stated
    b = M.load(out)
    q = next(q for q in Q.consolidate(b)["questions"] if q["kind"] == "naming_counter_positions")
    assert not q.get("informational") and q["order_critical"] is True and len(q["holds_joined_groups"]) == 1
    assert "wait on your answer, so it is asked" in q["text"]
    assert ST.status(out)["facts"]["counter_question_first"] is True
    held = Q.held_groups(b, Q.consolidate(b))
    assert [r["question_id"] for h in held for r in h["held_by"]] == [q["question_id"]]


def test_the_deduced_question_is_informational_with_its_reason_and_status_does_not_ask_it_first(confirmed):
    _, out = confirmed
    b = M.load(out)
    q = next(q for q in Q.consolidate(b)["questions"] if q["kind"] == "naming_counter_positions")
    assert q["informational"] is True and q["deduced"]["rule_id"] == G.COUNTER_DEDUCTION_RULE_ID
    assert "file sequence counter because" in q["text"] and "not asked" in q["text"]
    assert q["order_critical"] is False
    facts = ST.status(out)["facts"]
    assert facts["naming"] == "deduced" and facts["counter_question_first"] is False


def test_the_review_shows_the_deduction_yellow_with_the_commands_that_confirm_or_replace_it(stated):
    _, out = stated
    from isaac_api.local_import import review as RV
    from isaac_api.local_import import review_page as RP

    cd = RV._counter_deduction(M.load(out))
    assert cd["colour"] == B.COLOUR_YELLOW and "set_counter_positions --positions 1" in cd["confirm_command"]
    assert "set_not_counter_positions --positions 1" in cd["correct_command"]
    page = RP.render_page(RP.page_data(out))
    assert "Worked out from the file names" in page and "file sequence counter" in RP.visible_text(page)


def test_the_scans_start_times_alone_deduce_the_counter(tmp_path):
    _, out = _import(tmp_path, notes=_notes(file_numbers=False))
    d = G.counter_deduction(M.load(out))
    assert d is not None and d["basis"] == "acquisition_order" and d["witness"] == {"runs_timed": 5}


def test_a_stated_reading_of_grouping_counter_positions_is_a_witness(tmp_path):
    line = "File names begin with the file number."
    src, out = _import(tmp_path, notes=_notes(file_numbers=False, extra=(line,)))
    b = M.load(out)
    # no File Number column, and (in memory) no start times: nothing deduces it yet
    untimed = copy.deepcopy(b)
    untimed["candidates"] = [c for c in untimed["candidates"] if c.get("target_field_path") != "timestamps.acquired_start_utc"]
    assert G.counter_deduction(untimed) is None
    assert "no logbook or readme states" in G.counter_deduction_check(untimed)["refused"][1]
    n = _notes(file_numbers=False, extra=(line,)).index(line) + 1
    finding = {"field_path": S.COUNTER_FINDING_PATH, "value": 1, "applies_to": {"scope": "experiment"},
               "source": {"path": NOTES, "locator": f"line {n}"}, "quote": line, "strength": "stated",
               "reasoning": "synthetic: the notes say the leading number is the file number"}
    assert S.COUNTER_FINDING_PATH == G.COUNTER_FINDING_PATH
    done = M.annotate_from_readings(out, {"format": S.READINGS_FORMAT, "findings": [finding]}, model_id=MODEL,
                                    apply=True, root=src)
    assert not done.get("refused") or done["refused"] == []
    b = M.load(out)
    assert [i["target"]["kind"] for i in G.counter_findings(b)] == ["source"]
    untimed = copy.deepcopy(b)
    untimed["candidates"] = [c for c in untimed["candidates"] if c.get("target_field_path") != "timestamps.acquired_start_utc"]
    d = G.counter_deduction(untimed)
    assert d is not None and d["basis"] == "stated_reading" and d["witness"]["quote"] == line
    # `bundle fields` names the findings field
    assert any(f["field_path"] == S.COUNTER_FINDING_PATH for f in S.loadable_fields(b)["fields"])


# --- 2. the refusals ----------------------------------------------------------------------------------------------------


def _refused(tmp_path, units, notes=None) -> str:
    _, out = _import(tmp_path, units, notes=notes)
    check = G.counter_deduction_check(M.load(out))
    assert check["deduced"] is None
    return check["refused"][1]


def test_a_token_that_is_not_zero_padded_is_never_deduced(tmp_path):
    units = {k[1:]: h for k, h in UNITS.items()}  # 1_01_ZZ1..., 2_01_ZZ1...
    assert "not zero-padded" in _refused(tmp_path, units, notes=_notes(file_numbers=False))


def test_numbers_shared_as_a_pattern_in_a_small_beamtime_are_never_deduced(tmp_path):
    """01_13 / 01_12 beside 02_13 / 03_12 (test_local_import_polish_r4b: the leading number names an electrode): a
    shared number among few files is a pattern, not a slip, so nothing is deduced."""
    units = {"01_13_ZZ1_acid_filter10_100mV": 1, "01_12_ZZ1_acid_filter10_100mV": 2,
             "02_13_ZZ1_acid_filter10_100mV": 3, "03_12_ZZ1_acid_filter10_100mV": 4}
    assert "a pattern here, not a file sequence" in _refused(tmp_path, units, notes=_notes(file_numbers=False))


def test_a_number_two_files_with_the_same_masked_name_share_is_never_deduced(tmp_path):
    """The counter reading would make them ONE group: refused (the same name as grouping compares names, 000mV = 0mV)."""
    units = {**{k.replace("_100mV", "_000mV") if k.startswith("03_") else k: h for k, h in UNITS.items()},
             "03_02_ZZ2_base_filter10_0mV": 3}
    assert "no repeat marker whose names are otherwise the same" in _refused(tmp_path, units,
                                                                            notes=_notes(file_numbers=False))


def test_a_number_used_twice_for_two_different_conditions_is_said_and_both_groups_are_taken(tmp_path):
    """The coordinator's second real-beamtime check: file number 32 was used twice by mistake for two DIFFERENT
    conditions (…after1400… / …after1500…). Under the counter reading they stay two groups, so it never refuses the
    beamtime: the deduction names it. INVERTED by slice 5h (DEC-106): this pinned "those two groups are held by the
    duplicate-file-number question"; their names differ in the rest, so both are taken (yellow), each with a note
    naming the shared number (isaac.group.duplicate_number_distinct_names.v1), and nothing is asked."""
    units = {"01_01_ZZ1_acid_filter10_100mV": 1, "02_01_ZZ1_acid_filter10_100mV": 2,
             "03_02_ZZ2_base_after1400Cycling_filter10_100mV": 3, "03_02_ZZ2_base_after1500Cycling_filter10_100mV": 3,
             "04_04_YY1_film_filter10_100mV": 4, "05_04_YY1_film_filter10_100mV_again": 5,  # a repeat, shown
             # one number used twice is a mistake only among many files (at most one in twenty numbers)
             **{f"{n:02d}_05_ZZ5_base_filter10_{100 * n}mV": n for n in range(6, 21)}}
    _, out = _import(tmp_path, units)
    b = M.load(out)
    d = G.counter_deduction(b)
    assert d is not None and [x["number"] for x in d["duplicate_numbers"]] == ["03"]
    assert "File number 03 is used for 2 different runs" in d["statement"]
    stem = {r["run_key"]: r["stem"] for r in b["runs"]}
    live = [g for g in b["record_groups"] if g["status"] in B.LIVE_GROUP_STATUSES]
    shared = {g["group_id"] for g in live if any(stem[k].startswith("03_") for k in g["member_run_keys"])}
    assert len(shared) == 2
    for g in live:
        if g["group_id"] in shared:
            assert B.taken_rule(g) == B.GROUP_CLEAN_RULE_ID
            [note] = g[B.TAKEN_KEY][B.COMMON_SENSE_KEY]
            assert note["rule_id"] == B.DUPLICATE_NUMBER_RULE_ID and note["number"] == "03"
            assert "after1400Cycling" in note["why"] and "after1500Cycling" in note["why"]
    payload = Q.consolidate(b)
    rows = {h["group_id"]: h["held_by"] for h in Q.held_groups(b, payload)}
    assert not set(rows) & shared and B.validate_bundle(b) == []


def test_a_repeat_that_shares_its_number_counts_against_the_counter(tmp_path):
    """Inverted by the review of 5f (C2): a repeat marker no longer exempts a SHARED number — 05 and 05_again share it,
    which a per-file counter would not do. In a small beamtime that is already too many shared numbers."""
    units = dict(UNITS)
    units["05_04_YY1_film_filter10_100mV_again"] = 6  # a repeat of the last file, right after it, under its number
    assert "pattern here" in _refused(tmp_path, units, notes=_notes(file_numbers=False))


def test_numbers_out_of_time_order_are_never_deduced(tmp_path):
    units = dict(UNITS)
    units["03_02_ZZ2_base_filter10_100mV"] = 9  # started after file 05
    assert "not in time order" in _refused(tmp_path, units, notes=_notes(file_numbers=False))


def test_runs_the_logbook_names_as_different_samples_are_never_deduced(stated):
    _, out = stated
    b = copy.deepcopy(M.load(out))
    assert G.counter_deduction(b) is not None
    # a reading of the sample's id for files 01 and 02 (names differing only in the leading number) naming two samples
    for rid, name in (("run-001", "SYN-A"), ("run-002", "SYN-B")):  # not the runs' own labels
        target = next(o for o in [*b["candidates"], *b["missing_values"]]
                      if o.get("run_id") == rid and o.get("target_field_path") == "sample.sample_id")
        kind, key = ("candidate", "candidate_id") if "candidate_id" in target else ("missing_value", "value_id")
        b["ai_interpretations"].append({"interpretation_id": f"ai-syn-{rid}", "target": {"kind": kind, "id": target[key]},
                                        "proposed_value": name, "strength": "stated"})
    check = G.counter_deduction_check(b)
    assert check["deduced"] is None and "different samples" in check["refused"][1]


def test_any_scientist_answer_to_the_counter_question_beats_the_deduction(stated, tmp_path):
    import shutil

    for decision, positions in ((B.NOT_COUNTER_DECISION, [1]), ("defer", None)):
        out = tmp_path / decision
        shutil.copytree(stated[1], out)
        M.decide(out, target_ids=["experiment"], decision=decision, value=None, positions=positions, **BY)
        b = M.load(out)
        assert G.counter_deduction(b) is None and G.counter_deduction_check(b)["answered"] is True
        if decision == "defer":
            assert B.naming_check(b) == "counter_question_open"  # "I don't know" leaves the question open
        else:
            assert B.naming_check(b) == "decided"
            M.group(out, regroup=True)
            assert _members(M.load(out)) == [["01"], ["02"], ["03"], ["04"], ["05"]]  # the scientist's word holds


# --- 3. without the deduction: the gate, said ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def gated(tmp_path_factory):
    """Not zero-padded, so nothing deduces the counter: the counter question holds every group."""
    return _import(tmp_path_factory.mktemp("gated"), {k[1:]: h for k, h in UNITS.items()})


def test_status_says_the_counter_question_is_the_gate_asked_first_and_alone(gated):
    _, out = gated
    facts = ST.status(out)["facts"]
    assert facts["naming"] == "counter_question_open"
    nxt = ST._next_step({**facts, "consent": {"answer": "given"}}, "out")
    assert "first, and alone" in nxt and "no group is taken" in nxt and "file name is filled" in nxt


def test_build_records_names_the_gate_and_no_longer_says_only_a_confirmed_group_becomes_a_draft(gated):
    _, out = gated
    res = R.build_records(out)
    assert res["drafts"] == [] and res["skipped_groups"]
    compact = cli.compact_build({**res, "drafts": [{}] * (cli.BUILD_ROWS_SHOWN + 1)})
    assert "only a scientist-confirmed record group becomes a draft" not in compact["skipped_reason"]  # inverted pin
    assert "clean-group rule" in compact["skipped_reason"] and "counter question" in compact["skipped_reason"]


def test_every_page_names_the_counter_question_first_with_the_groups_it_holds(gated, capsys):
    _, out = gated
    assert cli.main(["bundle", "questions", str(out), "--blocking-only", "--limit", "5", "--no-context"]) == 0
    page = json.loads(capsys.readouterr().out)
    held = page["groups_held"]
    assert held["total"] >= 1 and "FIRST and alone" in held["note"]
    assert all(r["question_id"] and r["answer_command"] for h in held["groups"] for r in h["held_by"])
    # --blocking-only still lists only what blocks export; the gate is named first beside it
    assert all(q["blocking"] for q in page["questions"])
    assert cli.main(["bundle", "questions", str(out), "--scope", "experiment", "--no-context"]) == 0
    exp = json.loads(capsys.readouterr().out)
    counter = next(q for q in exp["questions"] if q["kind"] == "naming_counter_positions")
    assert held["questions_first"][0] == counter["question_id"] and counter["holds_groups"] >= 1


def test_after_loading_says_a_stated_reading_waits_on_the_counter_question(gated):
    src, out = gated
    b = M.load(out)
    stem = next(r["stem"] for r in b["runs"] if r["stem"].startswith("4_"))
    n = _notes().index("Cell: H-cell") + 1
    finding = {"field_path": CELL, "value": "h_cell", "applies_to": {"scope": "runs", "runs": [stem]},
               "source": {"path": NOTES, "locator": f"line {n}"}, "quote": "Cell: H-cell", "strength": "stated",
               "reasoning": "synthetic: the sample's own section states its cell"}
    done = M.annotate_from_readings(out, {"format": S.READINGS_FORMAT, "findings": [finding]}, model_id=MODEL,
                                    apply=True, root=src)
    row = done["after_loading"]["by_field"][CELL]
    assert row["asked"] >= 1 and M.WAITS_ON_COUNTER in row["why_not_filled"]
    assert "counter question" in done["after_loading"]["statement"]


def test_the_curves_line_says_they_wait_for_their_groups_when_no_group_builds_a_record(gated):
    _, out = gated
    facts = copy.deepcopy(ST.status(out)["facts"])
    facts["processing"].update(last_utc="2100-01-01T00:00:00Z", live_results_by_state={"needs_review": 3},
                               curves_taken_by_rule=3, curves_into_records=0)
    line = next(x for x in ST._lines(facts) if x.startswith("Processing:"))
    assert "taken into their records" not in line and "once the groups are settled" in line
    facts["processing"]["curves_into_records"] = 3
    line = next(x for x in ST._lines(facts) if x.startswith("Processing:"))
    assert "3 curve(s) with no warning taken into their records" in line


# --- 4. unit-only spellings, group-holding questions, the environment ask, review --html, --reasons ---------------------


def test_a_value_with_and_without_its_fields_own_unit_is_one_value():
    assert R.same_value("computation.method.cutoff_eV", "9175.4", "9175.4 eV")
    assert R.same_value("computation.method.cutoff_eV", 9175.4, "9175.4 eV")
    assert R.same_value("context.electrochemistry.potential_setpoint_V", 0.4, "0.4 V")
    # another unit is never converted, and a field with no unit compares text exactly
    assert not R.same_value("computation.method.cutoff_eV", "9175.4", "9175.4 keV")
    assert not R.same_value("context.electrochemistry.potential_setpoint_V", 0.4, "0.4 mV")
    assert not R.same_value("sample.material.name", "5", "5 M")
    cf = {"readings": [{"value": "9175.4"}, {"value": "9175.4 eV"}]}
    assert B.unit_only_conflict(cf, "computation.method.cutoff_eV")
    assert not B.unit_only_conflict({"readings": [{"value": "9175.4"}, {"value": "9175.5 eV"}]},
                                    "computation.method.cutoff_eV")
    got = M._against_literals("9175.4 eV", ["9175.4"], "computation.method.cutoff_eV")
    assert got["agrees_with_literal"] is True


def test_every_condition_that_holds_a_group_has_a_question_id(tmp_path):
    units = {"01_01_ZZ1_acid_filter10_100mV": 1, "06_03_ZZ3_base_filter10_100mV": 2}
    root = tmp_path / "SYN_held"
    root.mkdir()
    for stem, hour in units.items():
        F._unit(root, stem, [10, 10], hour)
    p = root / "06_03_ZZ3_base_filter10_100mV"
    # the file's own first line names the measurement otherwise (acid, not base): a condition read two ways
    p.write_text(p.read_text().replace("#F 06_03_ZZ3_base_filter10_100mV", "#F 06_03_ZZ3_acid_filter10_100mV"))
    (root / NOTES).write_text("SYNTHETIC notes\r\n", encoding="utf-8")
    out = tmp_path / "out"
    assert cli.main(["import", str(root), "--out", str(out)]) == 0
    M.group(out)
    b = M.load(out)
    payload = Q.consolidate(b)
    held = Q.held_groups(b, payload)
    assert held, "the conflict holds its group"
    ids = {q["question_id"] for q in payload["questions"]}
    for h in held:
        for r in h["held_by"]:
            assert r["question_id"] in ids or r["question_id"].startswith(("mc-", Q.HELD_GROUP_PREFIX))
            assert "isaac bundle decide" in r["answer_command"]
    conflict_rows = [r for h in held for r in h["held_by"] if "sources disagree" in r["reason"]]
    assert conflict_rows and all(r["question_id"] in ids for r in conflict_rows)


def test_the_environment_convention_question_carries_its_plain_ask():
    q = {"kind": "environment_convention", "applies_to": {"runs": 4, "targets": 1},
         "allowed_values": list(B.ENVIRONMENT_CONVENTIONS), "question_id": Q.ENV_CONVENTION_QUESTION_ID}
    got = PA._kind_card(None, q)
    assert got["ask"] == "Were these 4 measurements, held at a potential in electrolyte, operando or in situ?"
    assert [o["value"] for o in got["answer"]["options"]] == list(B.ENVIRONMENT_CONVENTIONS)
    from isaac_api.local_import import plain_questions as P

    assert P.not_plain(got["ask"]) is None and P.not_plain(got["plain_detail"]) is None


def test_review_html_with_no_record_writes_the_page_and_exits_as_review_json(gated, capsys):
    _, out = gated
    R.build_records(out)
    code_json = cli.main(["bundle", "review", str(out), "--json"])
    err_json = capsys.readouterr().err
    code_html = cli.main(["bundle", "review", str(out), "--html", "--json"])
    captured = capsys.readouterr()
    assert code_json == code_html == 1
    page = json.loads(captured.out)
    assert Path(page["page"]).is_file() and page["records"] == 0 and "built no record" in page["no_record"]
    assert "built no record" in err_json and "built no record" in captured.err


def test_list_processing_results_reasons_gives_every_results_scans_in_one_call(gated, capsys):
    from isaac_api.local_import.processing import engine_xas as EX

    result = {EX.DECISIONS_KEY: {"rule_id": "syn.rule", "rows": [
        {"scan_id": "s1", "run": "ZZ1", "decision": "keep", "decided_by": "rule", "reasons": []},
        {"scan_id": "s2", "run": "ZZ1", "decision": "drop", "decided_by": "rule",
         "reasons": [{"code": "glitch", "reason": "a synthetic glitch", "source": "rule"}]}]}}
    got = cli.scan_reasons(result)
    assert got["kept"] == 1 and got["dropped"] == 1 and got["kept_scans"] == ["s1"]
    assert got["dropped_scans"][0]["reasons"] == [{"code": "glitch", "reason": "a synthetic glitch", "source": "rule"}]
    assert cli.scan_reasons({})["table"] is None
    _, out = gated
    assert cli.main(["bundle", "list", str(out), "processing-results", "--reasons"]) == 0
    capsys.readouterr()
    assert cli.main(["bundle", "list", str(out), "groups", "--reasons"]) == cli.EXIT_USAGE


def test_time_order_alone_needs_numbers_without_a_gap(tmp_path):
    """Two electrodes numbered 02 and 05, each measured once in order, rise with time too (measured on a real
    beamtime, test_local_import_grouping_cli): with no logbook saying they are file numbers, they are not deduced."""
    units = {"02_01_ZZ1_acid_filter10_100mV": 1, "05_01_ZZ1_acid_filter10_100mV": 2}
    assert "leave gaps" in _refused(tmp_path, units, notes=_notes(file_numbers=False))


# --- the coordinator's real-beamtime check: runs with no leading number beside the sample runs ---------------------------


#: the real shape, synthetic: sample runs NN_MM_ZZ…, an `alignment` run and transmission pellet standards, one of them
#: with no number at all and one numbered like a sample file (its own numbering, colliding with file 01)
MIXED = {**UNITS, "alignment": 6, "ZZstd_pellet_transmission": 7, "01_ZZstd_pellet_transmission": 8}


@pytest.fixture(scope="module")
def mixed(tmp_path_factory):
    return _import(tmp_path_factory.mktemp("mixed"), MIXED)


def test_runs_with_no_leading_number_that_are_no_sample_are_set_aside_and_said(mixed):
    _, out = mixed
    b = M.load(out)
    check = G.counter_deduction_check(b)
    d = check["deduced"]
    assert d is not None, check["refused"]
    assert d["basis"] == "file_number_column" and d["runs_covered"] == 5
    aside = {a["stem"]: a["why"] for a in d["runs_set_aside"]}
    assert set(aside) == {"alignment", "ZZstd_pellet_transmission", "01_ZZstd_pellet_transmission"}
    assert "no number at position 1" in aside["alignment"]
    assert "judged apart from the sample runs' numbering" in aside["01_ZZstd_pellet_transmission"]
    assert "It covers 5 of 8 runs; I set aside 3: " in d["statement"] and "alignment (" in d["statement"]


def test_once_deduced_the_sample_groups_are_taken_and_name_bound_readings_fill(mixed):
    src, out = mixed
    b = M.load(out)
    stem = {r["run_key"]: r["stem"] for r in b["runs"]}
    samples = [g for g in b["record_groups"] if g["status"] in B.LIVE_GROUP_STATUSES
               and all(stem[k][:2].isdigit() and "ZZstd" not in stem[k] for k in g["member_run_keys"])]
    assert sorted(sorted(stem[k][:2] for k in g["member_run_keys"]) for g in samples) == [["01", "02"], ["03"], ["04", "05"]]
    # 01 + 02 (one File Number table) and 03 are taken; 04 + 05 (listed nowhere, no repeat marker) wait on the question
    assert {tuple(sorted(stem[k][:2] for k in g["member_run_keys"])): B.taken_rule(g) for g in samples} == {
        ("01", "02"): B.GROUP_CLEAN_RULE_ID, ("03",): B.GROUP_CLEAN_RULE_ID, ("04", "05"): None}
    assert B.naming_check(b) == "deduced" and _cell(b)["value_state"] == B.STATE_FILLED
    # a stated reading of the logbook bound to its runs by their names fills now (it waited on the counter before)
    n = _notes().index("Cell: H-cell") + 1
    stems = [s for s in stem.values() if s.startswith(("04_", "05_"))]
    finding = {"field_path": CELL, "value": "h_cell", "applies_to": {"scope": "runs", "runs": stems},
               "source": {"path": NOTES, "locator": f"line {n}"}, "quote": "Cell: H-cell", "strength": "stated",
               "reasoning": "synthetic: the sample's own section states its cell"}
    done = M.annotate_from_readings(out, {"format": S.READINGS_FORMAT, "findings": [finding]}, model_id=MODEL,
                                    apply=True, root=src)
    row = done["after_loading"]["by_field"][CELL]
    assert M.WAITS_ON_COUNTER not in (row.get("why_not_filled") or {}) and row["asked"] == 0


def test_a_sample_run_with_a_digit_led_name_and_no_leading_number_still_refuses(tmp_path):
    units = {**UNITS, "ZZ1_acid_filter10_100mV_6": 6}  # a sample run, digit-led tokens, no leading number
    assert "the sample run 'ZZ1_acid_filter10_100mV_6' has none" in _refused(tmp_path, units)



# --- the independent review of 5f: never a merge of different electrodes taken with no question -------------------------


def _taken_by_members(b) -> dict:
    stem = {r["run_key"]: r["stem"] for r in b["runs"]}
    return {tuple(sorted(stem[k] for k in g["member_run_keys"])): B.taken_rule(g) for g in b["record_groups"]
            if g["status"] in B.LIVE_GROUP_STATUSES}


def test_c1_time_order_alone_never_takes_a_join_of_electrodes_measured_once_each(tmp_path):
    units = {"01_05_ZZ1_acid_filter10_100mV": 1, "02_05_ZZ1_acid_filter10_100mV": 2, "03_05_ZZ1_acid_filter10_100mV": 3}
    _, out = _import(tmp_path, units, notes=_notes(file_numbers=False))
    b = M.load(out)
    assert G.counter_deduction(b)["basis"] == "acquisition_order"
    (gid, j), = G.deduction_joined_groups(b).items()
    assert j["confirmed_by"] is None and len(j["stems"]) == 3
    g = next(g for g in b["record_groups"] if g["group_id"] == gid)
    assert B.taken_rule(g) is None and any("counter question decides it" in p for p in B.group_problems(b, g))
    assert ST.status(out)["facts"]["counter_question_first"] is True
    assert B.naming_check(b) == "deduced"  # fills are still released


def test_c2_a_repeat_sharing_its_number_is_evidence_against_a_counter(tmp_path):
    units = {"01_05_ZZ1_acid_filter10_100mV": 1, "01_05_ZZ1_acid_filter10_100mV_again": 2,
             "02_05_ZZ1_acid_filter10_100mV": 3, "02_05_ZZ1_acid_filter10_100mV_again": 4}
    _, out = _import(tmp_path, units, notes=_notes(file_numbers=False))
    b = M.load(out)
    check = G.counter_deduction_check(b)
    assert check["deduced"] is None and "pattern here" in check["refused"][1]
    assert not any(len(k) > 2 for k in _taken_by_members(b))  # the two electrodes stay apart


def test_c2_time_order_alone_refuses_beside_a_repeat_sharing_its_number(tmp_path):
    units = {f"{n:02d}_05_ZZ1_acid_filter10_{100 * n}mV": n for n in range(1, 21)}
    units["20_05_ZZ1_acid_filter10_2000mV_again"] = 21
    check = G.counter_deduction_check(M.load(_import(tmp_path, units, notes=_notes(file_numbers=False))[1]))
    assert check["deduced"] is None and "a repeat shares its number" in check["refused"][1]


def test_i3_joined_runs_listed_in_two_file_number_tables_wait_on_the_question(tmp_path):
    notes = ["SYNTHETIC notes", "",
             "Sample 1 ZZ1 in acid", *F._table([(1, "01", "Sets the working potential to 0.1 V", "")]), "",
             "Sample 9 ZZ9 in acid", *F._table([(1, "02", "Sets the working potential to 0.1 V", "")]), ""]
    units = {"01_01_ZZ1_acid_filter10_100mV": 1, "02_01_ZZ1_acid_filter10_100mV": 2, "03_02_ZZ2_base_filter10_100mV": 3}
    _, out = _import(tmp_path, units, notes=notes)
    b = M.load(out)
    joined = list(G.deduction_joined_groups(b).values())
    assert len(joined) == 1 and joined[0]["confirmed_by"] is None and "different File Number tables" in joined[0]["why"]
    assert _taken_by_members(b)[("01_01_ZZ1_acid_filter10_100mV", "02_01_ZZ1_acid_filter10_100mV")] is None


def test_i4_the_different_samples_refusal_compares_names_as_grouping_does(tmp_path):
    units = {"01_01_ZZ1_acid_filter10_100mV": 1, "02_01_ZZ1_acid_newSpot_filter10_100mV": 2,
             "03_02_ZZ2_base_filter10_100mV": 3}
    _, out = _import(tmp_path, units)
    b = copy.deepcopy(M.load(out))
    assert G.counter_deduction(b) is not None
    for rid, name in (("run-001", "SYN-A"), ("run-002", "SYN-B")):  # not the runs' own labels
        target = next(o for o in [*b["candidates"], *b["missing_values"]]
                      if o.get("run_id") == rid and o.get("target_field_path") == "sample.sample_id")
        kind, key = ("candidate", "candidate_id") if "candidate_id" in target else ("missing_value", "value_id")
        b["ai_interpretations"].append({"interpretation_id": f"ai-syn-{rid}", "target": {"kind": kind, "id": target[key]},
                                        "proposed_value": name, "strength": "stated"})
    check = G.counter_deduction_check(b)
    assert check["deduced"] is None and "different samples" in check["refused"][1]


def test_i6_runs_set_aside_keep_their_own_numbers_in_grouping(tmp_path):
    units = {**MIXED, "02_ZZstd_pellet_transmission": 9}
    _, out = _import(tmp_path, units)
    b = M.load(out)
    d = G.counter_deduction(b)
    assert {"01_ZZstd_pellet_transmission", "02_ZZstd_pellet_transmission"} <= {a["stem"] for a in d["runs_set_aside"]}
    groups = _taken_by_members(b)
    assert not any("01_ZZstd_pellet_transmission" in k and "02_ZZstd_pellet_transmission" in k for k in groups)


def test_the_review_names_the_groups_the_deduction_joined(stated):
    from isaac_api.local_import import review as RV
    from isaac_api.local_import import review_page as RP

    _, out = stated
    cd = RV._counter_deduction(M.load(out))
    assert "It joined: " in cd["statement"] and "04_04_YY1_film_filter10_100mV + 05_04_YY1_film_filter10_100mV" in cd[
        "statement"]
    assert {x["confirmed_by"] for x in cd["joined"]} == {None, "file_number_table"}
    assert "05_04_YY1_film_filter10_100mV" in RP.visible_text(RP.render_page(RP.page_data(out)))


def test_unit_words_never_read_a_single_letter_from_a_description():
    assert R._DESCRIBED_UNIT.search("the energy in eV") and not R._DESCRIBED_UNIT.search("measured in A cell")
    assert not R._DESCRIBED_UNIT.search("in V mode") and R.field_unit("context.electrochemistry.potential_setpoint_V") == "V"
    assert not R.same_value("sample.material.name", "5", "5 A")


def test_review_html_with_no_record_records_no_more_exposures_than_the_page(gated, tmp_path, capsys):
    import shutil

    from isaac_api.local_import import review_page as RP

    a, b2 = tmp_path / "a", tmp_path / "b"
    shutil.copytree(gated[1], a), shutil.copytree(gated[1], b2)
    RP.write_page(a)
    assert cli.main(["bundle", "review", str(b2), "--html"]) == 1
    capsys.readouterr()
    pending = "exposures.pending.jsonl"
    count = lambda d: len((d / pending).read_text().splitlines()) if (d / pending).exists() else 0  # noqa: E731
    assert count(b2) == count(a)


# --- re-review: groups held only by one value in two spellings ----------------------------------------------------------


def _with_conflict(b, readings, subject="emission_energy", rid="run-001"):
    x = copy.deepcopy(b)
    cand = next(c for c in x["candidates"] if c["run_id"] == rid)
    x["conflicts"].append({"conflict_id": "conf-syn", "engine_conflict_id": None, "kind": "field_disagreement",
                           "subject": subject, "candidate_id": cand["candidate_id"], "run_ids": [rid],
                           "readings": [{"reading_index": i, "value": v, "witnesses": []} for i, v in enumerate(readings)],
                           "explanation": "synthetic", "recommendation": None, "resolution": None,
                           "value_state": B.STATE_CONFLICTING})
    return x


def _group_of(b, rid="run-001"):
    key = next(r["run_key"] for r in b["runs"] if r["run_id"] == rid)
    return next(g for g in b["record_groups"] if key in g["member_run_keys"] and g["status"] in B.LIVE_GROUP_STATUSES)


def test_one_number_with_and_without_its_unit_holds_no_group_even_with_no_field(confirmed):
    b = M.load(confirmed[1])
    same = _with_conflict(b, ["9175.4", "9175.4 eV"])
    assert B.unit_only_conflict(same["conflicts"][-1], None)
    assert not [c for c in B.group_condition_conflicts(same, _group_of(same)) if c["conflict_id"] == "conf-syn"]
    differ = _with_conflict(b, ["9175.4", "9176.0 eV"])
    assert [c for c in B.group_condition_conflicts(differ, _group_of(differ)) if c["conflict_id"] == "conf-syn"]
    assert not B.unit_only_conflict({"readings": [{"value": "9175.4"}, {"value": "9175.4 furlongs"}]}, None)
    q = next(q for q in Q.consolidate(same)["questions"]
             if q["kind"] == "resolve_conflict" and {"kind": "conflict", "id": "conf-syn"} in q["targets"])
    assert q["informational"] is True and q["allowed_decisions"] == []
    assert q["answer_command"].startswith("# nothing to answer") and "with and without its unit" in q["text"]


def test_a_unit_spelling_misreading_is_not_called_a_file_name_misreading():
    g = {"group_id": "rg-syn", "member_run_keys": ["k"], "role": "sample", "split_reasons": [],
         "merged_despite_engine_reading": [{"kind": "same_value_different_unit_spelling"}]}
    bare = {"runs": [], "record_groups": [g], "conflicts": [], "candidates": [], "scientist_decisions": []}
    assert not any("misread part of a file name" in p for p in B.group_problems(bare, g, counter_open=False,
                                                                                  open_merges={}, joined={}))
    g2 = {**g, "merged_despite_engine_reading": [{"kind": "scan_index_token_read_as_value"}]}
    assert any("misread part of a file name" in p for p in B.group_problems(bare, g2, counter_open=False,
                                                                             open_merges={}, joined={}))


def test_no_electrolyte_and_dry_agree_with_ex_situ(confirmed):
    assert B.condition_readings_agree(["NoElectrolyte", "ex_situ"]) and B.condition_readings_agree(["dry", "ex_situ"])
    assert not B.condition_readings_agree(["dry", "in_situ"]) and not B.condition_readings_agree(["ex_situ"])
    b = M.load(confirmed[1])
    same = _with_conflict(b, ["NoElectrolyte", "ex_situ"], subject="context.environment")
    assert not [c for c in B.group_condition_conflicts(same, _group_of(same)) if c["conflict_id"] == "conf-syn"]
    differ = _with_conflict(b, ["dry", "in_situ"], subject="context.environment")
    assert [c for c in B.group_condition_conflicts(differ, _group_of(differ)) if c["conflict_id"] == "conf-syn"]


# --- the third fresh session ---------------------------------------------------------------------------------------------


def _read_sample(b, rid, path, value, i):
    target = next(o for o in [*b["candidates"], *b["missing_values"]]
                  if o.get("run_id") == rid and o.get("target_field_path") == path)
    kind, key = ("candidate", "candidate_id") if "candidate_id" in target else ("missing_value", "value_id")
    b["ai_interpretations"].append({"interpretation_id": f"ai-syn-{i}", "target": {"kind": kind, "id": target[key]},
                                    "proposed_value": value, "strength": "stated", "source_path": NOTES,
                                    "excerpt_locator": "line 5"})


def test_a_subset_of_sample_readings_is_no_contradiction(stated):
    """The third fresh session: 03 had {material, its bare label, sample id 01} and 04_again {material}: a subset, not
    two samples. Two runs are different samples only when, for a kind, both have values and the sets share none."""
    b = copy.deepcopy(M.load(stated[1]))
    mat = "SYN-oxide nanoparticles on SYN-support"
    for i, (rid, path, value) in enumerate([("run-001", "sample.material.name", mat), ("run-001", "sample.material.name", "ZZ1"),
                                            ("run-001", "sample.sample_id", "01"), ("run-002", "sample.material.name", mat)]):
        _read_sample(b, rid, path, value, i)
    assert G.counter_deduction(b) is not None
    # (final review) a second sample id for the other run, disjoint from run-001's lone "01": two samples, refused
    _read_sample(b, "run-002", "sample.sample_id", "ZZ9", 9)
    assert G.counter_deduction(b) is None
    c = copy.deepcopy(M.load(stated[1]))
    _read_sample(c, "run-001", "sample.material.name", mat, 1)
    _read_sample(c, "run-002", "sample.material.name", "Pt black", 2)
    check = G.counter_deduction_check(c)
    assert check["deduced"] is None and "different samples" in check["refused"][1]


def test_a_group_that_can_never_become_a_record_is_not_asked(mixed):
    _, out = mixed
    b = M.load(out)
    payload = Q.consolidate(b)
    held = {h["group_id"]: h for h in Q.held_groups(b, payload)}
    stem = {r["run_key"]: r["stem"] for r in b["runs"]}
    align = next(g["group_id"] for g in b["record_groups"] if any(stem[k] == "alignment" for k in g["member_run_keys"]))
    assert held[align]["informational"] is True and "can never become a record" in held[align]["not_asked_because"]
    assert not set(Q.held_question_ids([held[align]]))


def test_every_hold_shows_both_readings_and_where_each_came_from(tmp_path):
    root = tmp_path / "SYN_held"
    root.mkdir()
    for stem, hour in {"01_01_ZZ1_acid_filter10_100mV": 1, "06_03_ZZ3_base_filter10_100mV": 2}.items():
        F._unit(root, stem, [10, 10], hour)
    p = root / "06_03_ZZ3_base_filter10_100mV"
    p.write_text(p.read_text().replace("#F 06_03_ZZ3_base_filter10_100mV", "#F 06_03_ZZ3_acid_filter10_100mV"))
    (root / NOTES).write_text("SYNTHETIC notes\r\n", encoding="utf-8")
    out = tmp_path / "out"
    assert cli.main(["import", str(root), "--out", str(out)]) == 0
    M.group(out)
    b = M.load(out)
    rows = [r for h in Q.held_groups(b, Q.consolidate(b)) for r in h["held_by"] if "sources disagree" in r["reason"]]
    assert rows and all(len(r["readings"]) == 2 and all(x["from"] for x in r["readings"]) for r in rows)
    assert {x["value"] for x in rows[0]["readings"]} == {"06_03_ZZ3_base_filter10_100mV", "06_03_ZZ3_acid_filter10_100mV"}


def test_the_environment_question_names_its_measurements(stated):
    q = next((q for q in Q.consolidate(M.load(stated[1]))["questions"] if q["kind"] == "environment_convention"), None)
    assert q is not None and q["measurements"] and "_" in q["measurements"]
    assert q["measurements"] in q["text"]
    got = PA._kind_card(None, q)
    # slice 5h (review I4): this synthetic folder names no beamline where a convention was given, so it is still asked
    assert q["blocking"] is True and not got["ask"].startswith("I worked this out:")
    assert q["measurements"] in got["ask"] and PA.plain_fields(None, q)["ask"] == got["ask"]
    assert Q._measurements_named([f"x{n}" for n in range(88, 98)], list(range(88, 98))) == "files 88-97"
    assert Q._measurements_named([f"x{n}" for n in range(10)], [1, 2, 3, 5, 6, 9, 10, 11, 12, 20]) == "files 1-3, 5-6, 9-12, 20"


def test_after_loading_names_what_dissents_from_an_inferred_reading(stated, tmp_path):
    import shutil

    src, out0 = stated
    out = tmp_path / "b"
    shutil.copytree(out0, out)
    b = M.load(out)
    stem = next(r["stem"] for r in b["runs"] if r["stem"].startswith("04_"))
    n = _notes().index("Cell: H-cell") + 1
    finding = {"field_path": CELL, "value": "flow_cell", "applies_to": {"scope": "runs", "runs": [stem]},
               "source": {"path": NOTES, "locator": f"line {n}"}, "quote": "Cell: H-cell", "strength": "inferred",
               "reasoning": "synthetic: a wrong inference, for the test"}
    done = M.annotate_from_readings(out, {"format": S.READINGS_FORMAT, "findings": [finding]}, model_id=MODEL,
                                    apply=True, root=src)
    why = done["after_loading"]["by_field"][CELL]["why_not_filled"]
    assert any("dissenting: the parser's value 'h_cell'" in k and NOTES in k for k in why), why


def test_bundle_fields_shows_a_closed_lists_values(stated):
    rows = {r["field_path"]: r for r in S.loadable_fields(M.load(stated[1]))["fields"]}
    closed = [r for r in rows.values() if r.get("allowed_values")]
    assert closed and all(r["allowed"] and len(r["allowed"]) == min(r["allowed_values"], 80) for r in closed)
    assert rows[CELL]["allowed"] == list(B.allowed_values(CELL))[:80]


# --- an ex situ measurement ran no reaction ------------------------------------------------------------------------------


def test_an_ex_situ_run_needs_no_reaction_drive_or_catalysis_and_an_operando_run_still_does(tmp_path):
    out, b = F._import(tmp_path / "f")
    dry = next(r["run_id"] for r in b["runs"] if "_dry_" in r["stem"])
    wet = next(r["run_id"] for r in b["runs"] if r["stem"].startswith("01_"))
    assert B.ex_situ_run_ids(b) == {dry} and wet not in B.ex_situ_run_ids(b)
    rx = {m["run_id"]: m["value_id"] for m in b["missing_values"]
          if m["target_field_path"] == "context.electrochemistry.reaction" and m["run_id"] in (dry, wet)}
    M.decide(out, target_ids=[rx[dry], rx[wet]], decision="correct", value="OER", **BY)
    b = M.load(out)
    key = {r["run_id"]: r["run_key"] for r in b["runs"]}

    def group_of(rid):
        return next(g for g in b["record_groups"] if key[rid] in g["member_run_keys"])

    draft_dry, rep_dry = R.compose_group(b, group_of(dry), out)
    _, rep_wet = R.compose_group(b, group_of(wet), out)
    need_dry = {m["path"] for m in rep_dry["missing_required"]}
    need_wet = {m["path"] for m in rep_wet["missing_required"]}
    # slice 5h (DEC-106, inverted): the operando run's drive and catalysis are no longer missing: the reaction-kind rule
    # fills them (yellow) from its held potential and its electrochemical reaction; the ex situ run still needs neither
    assert not set(B.REACTION_REQUIRED_PATHS) & need_dry and not set(B.REACTION_REQUIRED_PATHS) & need_wet
    assert {m["target_field_path"]: (m.get("fill") or {}).get("value") for m in b["missing_values"]
            if m["run_id"] == wet and m["target_field_path"] in B.REACTION_REQUIRED_PATHS} == {
        "context.reaction.drive": "electrochemical", "context.reaction.catalysis": "heterogeneous"}
    assert not [m for m in b["missing_values"] if m["run_id"] == dry and (m.get("fill") or {}).get("rule_id")
                == B.FILL_REACTION_KIND_RULE_ID]
    assert "reaction" not in json.dumps((draft_dry or {}).get("context") or {})
    assert any(n.get("reason") == R.EX_SITU_NO_REACTION for n in rep_dry["not_composed"])
    # the beamtime-wide drive / catalysis questions: blocking for the operando run's group, never for the ex situ one's
    # (its reaction was ANSWERED, so its drive and catalysis are offered, not blocking: final review 2b)
    dry_gid = group_of(dry)["group_id"]
    for q in Q.consolidate(b)["questions"]:
        if q["target_field_path"] in B.REACTION_REQUIRED_PATHS or set(q.get("fields") or ()) & set(B.REACTION_REQUIRED_PATHS):
            if q["blocking"]:
                assert dry_gid not in (q.get("blocks_group_ids") or ()), q["question_id"]
    # slice 5h (inverted): nothing blocks on them any more for the operando run either
    assert not any(q["blocking"] and q.get("blocks_group_ids") and group_of(wet)["group_id"] in q["blocks_group_ids"]
                   for q in Q.consolidate(b)["questions"] if q["target_field_path"] in B.REACTION_REQUIRED_PATHS
                   or set(q.get("fields") or ()) & set(B.REACTION_REQUIRED_PATHS))



# --- final review: an own label never hides two different samples ---------------------------------------------------------


@pytest.fixture(scope="module")
def probe(tmp_path_factory):
    """The final review's probe: 01 and 02_again, one File Number table, every other run apart."""
    units = {"01_01_ZZ1_acid_filter10_100mV": 1, "02_01_ZZ1_acid_filter10_100mV_again": 2,
             "03_02_ZZ2_base_filter10_100mV": 3}
    return _import(tmp_path_factory.mktemp("probe"), units)


@pytest.mark.parametrize("path, one, two", [
    ("sample.sample_id", "1", "2"),            # A1: never dropped as the counter token 01 / 02 without its zero
    ("sample.sample_id", "ZZ1", "ZZ7"),        # A2: a lone own label still names its sample
    ("sample.sample_id", "SYN-A", "SYN-B"),    # A3
])
def test_two_different_sample_readings_always_refuse(probe, path, one, two):
    b = copy.deepcopy(M.load(probe[1]))
    assert G.counter_deduction(b) is not None
    _read_sample(b, "run-001", path, one, 1)
    _read_sample(b, "run-002", path, two, 2)
    check = G.counter_deduction_check(b)
    assert check["deduced"] is None and "different samples" in check["refused"][1]


def test_the_third_sessions_subset_shape_still_deduces(probe):
    b = copy.deepcopy(M.load(probe[1]))
    mat = "SYN-oxide nanoparticles on SYN-support"
    for i, (rid, path, value) in enumerate([("run-001", "sample.material.name", mat), ("run-001", "sample.material.name", "ZZ1"),
                                            ("run-001", "sample.sample_id", "01"), ("run-002", "sample.material.name", mat)]):
        _read_sample(b, rid, path, value, i)
    assert G.counter_deduction(b) is not None


def test_an_answered_reaction_an_ex_situ_record_leaves_out_is_said_and_its_drive_and_catalysis_are_offered(tmp_path):
    out, b = F._import(tmp_path / "f")
    dry = next(r["run_id"] for r in b["runs"] if "_dry_" in r["stem"])
    rx = next(m["value_id"] for m in b["missing_values"]
              if m["target_field_path"] == "context.electrochemistry.reaction" and m["run_id"] == dry)
    M.decide(out, target_ids=[rx], decision="correct", value="OER", **BY)
    b = M.load(out)
    key = {r["run_id"]: r["run_key"] for r in b["runs"]}
    g = next(g for g in b["record_groups"] if key[dry] in g["member_run_keys"])
    draft, comp = R.compose_group(b, g, out)
    said = R.ex_situ_dropped_answers(b, [(g["group_id"], draft, comp)])
    assert len(said) == 1 and said[0]["value"] == "OER"
    assert said[0]["statement"].startswith("Your answer 'OER' for the reaction is not in this record: an ex situ record "
                                           "carries a reaction only with its drive and catalysis")
    # (b) its drive and catalysis are offered, not blocking
    dry_rx = {m["value_id"] for m in b["missing_values"] if m["run_id"] == dry and m["target_field_path"] in
              B.REACTION_REQUIRED_PATHS}
    asking = [q for q in Q.consolidate(b)["questions"] if {t["id"] for t in q["targets"]} & dry_rx
              or any(set(v) & dry_rx for v in (q.get("fields") or {}).values())]
    assert asking and not any(q["blocking"] for q in asking if {t["id"] for t in q["targets"]} <= dry_rx)
    # (c) a reaction value no scientist answered is left out without a word
    unanswered = {**comp, "not_composed": [{"value_id": "miss-9999", "path": "context.reaction.name",
                                            "reason": R.EX_SITU_NO_REACTION}]}
    assert R.ex_situ_dropped_answers(b, [(g["group_id"], draft, unanswered)]) == []
