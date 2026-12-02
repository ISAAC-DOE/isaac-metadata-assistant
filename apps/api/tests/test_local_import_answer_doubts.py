"""Answers worth a check: the checks that notice an answer that looks wrong (answer_doubts.py). SYNTHETIC fixtures only:
the committed multi-operator corpus, every name, number and instant invented.

The answer is saved anyway; a check only says, with its evidence, where the beamtime's own files say otherwise. The
false alarms it must never raise are pinned here too: 12 vs 12.0, Ir vs ir, one instant written in two zones, an answer
equal to one of several disagreeing readings, and a correction of the value the question itself showed.
"""

from __future__ import annotations

import re
import shutil
from datetime import datetime, timedelta, timezone

import pytest

from tests_support_records import BY, pristine_bundle  # noqa: F401

from isaac_api.local_import import answer_doubts as AD
from isaac_api.local_import import bundle as B
from isaac_api.local_import import cli
from isaac_api.local_import import labels as L
from isaac_api.local_import import mutations as M
from isaac_api.local_import import suggestions as S


@pytest.fixture()
def bdir(pristine_bundle, tmp_path):  # noqa: F811
    target = tmp_path / "b"
    shutil.copytree(pristine_bundle, target)
    return target


def _start(b, run_id, *, local):  # the #E candidate (local=False, a zoned value) or the #D one (local=True, value None)
    return next(c for c in b["candidates"] if c["target_field_path"] == "timestamps.acquired_start_utc"
                and c["run_id"] == run_id and (c["value"] is None) == local)


def _miss(b, path, run_id):
    return next(m for m in b["missing_values"] if m["target_field_path"] == path and m["run_id"] == run_id)


def test_formatting_only_differences_are_not_doubts():
    assert AD.same_answer("context.temperature_K", 12, "12.0")
    assert AD.same_answer("sample.material.name", "Ir", " ir ")
    assert AD.same_answer("timestamps.acquired_start_utc", "2100-01-01T00:10:00+00:00", "2099-12-31T16:10:00-08:00")
    assert AD.same_answer(L.FILTER_PATH, "filter10", 10)
    assert not AD.same_answer("context.temperature_K", 12, 12.5)
    assert not AD.same_answer("sample.material.name", "IrO2", "RuO2")
    assert AD.value_key("context.temperature_K", "12") == AD.value_key("context.temperature_K", 12.0)
    assert AD.value_key("timestamps.acquired_start_utc", "2099-12-31T16:10:00-08:00") == "2100-01-01T00:10:00+00:00"


def test_a_time_with_no_zone_and_a_bool_are_never_read_as_the_same_answer():
    assert not AD.same_answer("timestamps.acquired_start_utc", "2100-01-01T00:10:00", "2100-01-01T00:10:00+00:00")
    assert not AD.same_answer("context.temperature_K", True, 1)
    assert AD.value_key(L.FILTER_PATH, "filter10") == AD.value_key(L.FILTER_PATH, 10) == "10"


def test_the_doubt_id_names_kind_target_and_value_never_the_evidence():
    t = {"kind": "candidate", "id": "cand-0004"}
    a = AD.make_doubt("contradicts_files", target=t, value="x", value_key="x", field_path=None, run_ids=(),
                      statement="s", evidence=[{"locator": "line 2"}])
    b = AD.make_doubt("contradicts_files", target=t, value="x", value_key="x", field_path=None, run_ids=(),
                      statement="s", evidence=[{"locator": "line 9"}])
    assert a.doubt_id == b.doubt_id and re.fullmatch(r"doubt-[0-9a-f]{12}", a.doubt_id)
    assert AD.doubt_id("contradicts_files", t, "y") != a.doubt_id and "value_key" not in a.as_json()


def test_a_doubt_reads_as_plain_json():
    d = AD.make_doubt("contradicts_files", target={"kind": "candidate", "id": "cand-0004"}, value=12, value_key="12.0",
                      field_path="context.temperature_K", run_ids=("run-001",), statement="s",
                      evidence=[{"locator": "line 2"}])
    assert d.as_json() == {"doubt_id": d.doubt_id, "kind": "contradicts_files",
                           "target": {"kind": "candidate", "id": "cand-0004"}, "value": 12,
                           "field_path": "context.temperature_K", "run_ids": ["run-001"], "statement": "s",
                           "evidence": [{"locator": "line 2"}]}
    assert set(AD.DOUBT_KINDS) == {"contradicts_files", "edge_not_scanned", "outside_beamtime_times",
                                   "absorber_not_in_formula"}


def test_a_correction_no_unshown_file_evidence_supports_is_a_doubt(bdir):
    b = M.load(bdir); d4 = _start(b, "run-001", local=True)
    [d] = AD.contradicts_files(b, kind="candidate", obj=d4, decision="correct", value="2100-03-05T00:00:00Z")
    assert d.kind == "contradicts_files" and d.target == {"kind": "candidate", "id": d4["candidate_id"]}
    assert d.evidence[0]["relative_path"] == "01_01_ZZ1_acid_after500Cycling_filter10_100mV"
    assert d.evidence[0]["locator"] == "line 2 header #E" and d.run_ids == ("run-001",)
    assert "01_01_ZZ1_acid_after500Cycling_filter10_100mV" in d.statement and "you said" in d.statement
    assert "doubt" not in d.statement and "cand-" not in d.statement
    assert AD.contradicts_files(b, kind="candidate", obj=d4, decision="correct", value="2099-12-31T16:10:00-08:00") == []
    assert AD.contradicts_files(b, kind="candidate", obj=d4, decision="confirm", value=None) == []


def test_one_index_serves_many_checks(bdir):
    b = M.load(bdir); d4 = _start(b, "run-001", local=True)
    index = AD.Index(b)
    with_index = AD.contradicts_files(b, kind="candidate", obj=d4, decision="correct", value="2100-03-05T00:00:00Z",
                                      index=index)
    assert [x.as_json() for x in with_index] == [x.as_json() for x in AD.contradicts_files(
        b, kind="candidate", obj=d4, decision="correct", value="2100-03-05T00:00:00Z")]


def test_the_value_the_question_showed_is_never_compared_with_itself(bdir):
    b = M.load(bdir); e2 = _start(b, "run-001", local=False)   # its only other evidence (#D) has no instant
    assert AD.contradicts_files(b, kind="candidate", obj=e2, decision="correct", value="2100-03-05T00:00:00Z") == []


def test_ai_readings_and_locator_contradictions_are_not_file_evidence(bdir):
    b = M.load(bdir); e2, d4 = _start(b, "run-001", local=False), _start(b, "run-001", local=True)
    b.setdefault("ai_interpretations", []).append(
        {"target": {"kind": "candidate", "id": e2["candidate_id"]}, "strength": B.CONTRADICTS_LOCATOR})
    assert AD.contradicts_files(b, kind="candidate", obj=d4, decision="correct", value="2100-03-05T00:00:00Z") == []


def test_a_value_only_an_ai_reading_supports_is_not_file_evidence(bdir):
    b = M.load(bdir); e2, d4 = _start(b, "run-001", local=False), _start(b, "run-001", local=True)
    for e in e2["evidence"]:
        e["method"] = "ai_interpretation"
    assert AD.contradicts_files(b, kind="candidate", obj=d4, decision="correct", value="2100-03-05T00:00:00Z") == []


def test_a_missing_value_is_checked_against_its_beamtime_context(bdir):
    b = M.load(bdir); e2 = _start(b, "run-001", local=False)
    m = _miss(b, "timestamps.acquired_end_utc", "run-001"); m["beamtime_context_candidate_ids"] = [e2["candidate_id"]]
    assert AD.contradicts_files(b, kind="missing_value", obj=m, decision="correct", value="2100-01-01T00:10:00Z") == []
    [d] = AD.contradicts_files(b, kind="missing_value", obj=m, decision="correct", value="2100-02-01T00:00:00Z")
    assert d.evidence[0]["candidate_id"] == e2["candidate_id"]
    assert d.target == {"kind": "missing_value", "id": m["value_id"]} and d.field_path == "timestamps.acquired_end_utc"
    assert AD.contradicts_files(b, kind="missing_value", obj=m, decision="reject", value=None) == []


def test_a_missing_value_with_no_file_evidence_raises_nothing(bdir):
    b = M.load(bdir)
    m = _miss(b, "context.temperature_K", "run-001")
    assert AD.contradicts_files(b, kind="missing_value", obj=m, decision="correct", value=12) == []


def test_an_answer_equal_to_one_of_the_disagreeing_readings_is_not_a_doubt(bdir):
    b = M.load(bdir)
    for conf in b["conflicts"]:
        for r in conf["readings"]:
            assert AD.contradicts_files(b, kind="conflict", obj=conf, decision="correct", value=r["value"]) == []


def test_a_filter_slot_answer_the_files_read_otherwise_is_a_doubt(bdir):
    assert cli.main(["bundle", "group", str(bdir)]) == 0
    b = M.load(bdir)
    ev = L.filter_evidence_by_run(b)["run-001"]
    assert ev["fill"] == 10 and ev["first_file"] == "01_01_ZZ1_acid_after500Cycling_filter10_100mV"
    slot = {"value_id": "miss-9999", "run_id": "run-001", "target_field_path": L.FILTER_PATH}
    [d] = AD.contradicts_files(b, kind="missing_value", obj=slot, decision="correct", value="filter20")
    assert d.statement.startswith("01_01_ZZ1_acid_after500Cycling_filter10_100mV: you gave 'filter20' (filter 20), "
                                  "but the files read 10")
    assert d.value_key == "20" and d.run_ids == ("run-001",)
    assert AD.contradicts_files(b, kind="missing_value", obj=slot, decision="correct", value="f10") == []
    assert AD.contradicts_files(b, kind="missing_value", obj=slot, decision="confirm", value="filter10") == []


def test_a_filter_label_answer_is_saved_said_once_and_kept_out_of_the_note(bdir):
    assert cli.main(["bundle", "group", str(bdir)]) == 0
    b = M.load(bdir)
    # 1.30.0: run-001's filter fills by rule, so its group is not ASKED; the question still takes an answer (any
    # answer replaces the fill)
    q = next(q for q in L.label_questions(b, include_answered=True) if q["label"] == "filter" and q["proposals"])
    item = next(i for i in q["proposals"] if "run-001" in i["run_ids"])
    out = L.decide(b, q, decision="correct", value="filter20", only=f"group:{item['group_id']}", note=None,
                   by="Synthetic Scientist", orcid=None)
    assert out["slots_recorded"] == len(item["run_ids"]) and len(out["doubts"]) == len(item["run_ids"])
    assert {d["kind"] for d in out["doubts"]} == {"contradicts_files"} and len(out["contradicts_files"]) == 1
    assert "Recorded as you gave it. It contradicts the files: " in out["statement"]
    assert "doubt" not in out["statement"]
    notes = [d.get("note") or "" for d in b["scientist_decisions"]]
    assert notes and not any("contradicts the files" in n for n in notes)
    # the value the files read raises nothing
    again = L.decide(b, q, decision="correct", value="filter10", only=f"group:{item['group_id']}", note=None,
                     by="Synthetic Scientist", orcid=None)
    assert "doubts" not in again and "contradicts_files" not in again


def test_only_a_correction_of_a_candidate_is_checked_and_a_missing_value_is_checked_on_confirm_too(bdir):
    b = M.load(bdir); d4, e2 = _start(b, "run-001", local=True), _start(b, "run-001", local=False)
    wrong = "2100-03-05T00:00:00Z"
    assert len(AD.contradicts_files(b, kind="candidate", obj=d4, decision="correct", value=wrong)) == 1
    for decision in ("confirm", "reject"):
        assert AD.contradicts_files(b, kind="candidate", obj=d4, decision=decision, value=wrong) == []
    m = _miss(b, "timestamps.acquired_end_utc", "run-001"); m["beamtime_context_candidate_ids"] = [e2["candidate_id"]]
    assert len(AD.contradicts_files(b, kind="missing_value", obj=m, decision="confirm", value=wrong)) == 1
    assert AD.contradicts_files(b, kind="missing_value", obj=m, decision="reject", value=wrong) == []


def _temperature_pair(b, *, stated):
    """Two invented temperature candidates of run-001: the one the files plainly state (value ``stated``, written
    ``12 K``) and the one the scientist corrects."""
    def cand(cid, value, literal):
        return {"candidate_id": cid, "run_id": "run-001", "target_field_path": "context.temperature_K",
                "value": value, "observed_literals": [literal],
                "evidence": [{"relative_path": "SYN_T_001.dat", "locator": "line 4 header #T", "literal_value": literal,
                              "method": "deterministic_parser", "relation": "supports"}]}
    filed, asked = cand("cand-9001", stated, "12 K"), cand("cand-9002", 30.0, "30")
    b["candidates"] += [filed, asked]
    return asked


def test_a_raw_literal_with_no_stated_value_is_not_file_evidence(bdir):
    b = M.load(bdir); asked = _temperature_pair(b, stated=None)
    assert AD.contradicts_files(b, kind="candidate", obj=asked, decision="correct", value=12) == []
    assert AD.contradicts_files(b, kind="candidate", obj=asked, decision="correct", value=15) == []


def test_a_stated_value_is_file_evidence_and_its_written_form_matches_too(bdir):
    b = M.load(bdir); asked = _temperature_pair(b, stated=12.0)
    [d] = AD.contradicts_files(b, kind="candidate", obj=asked, decision="correct", value=15)
    assert d.statement == "SYN_T_001.dat (line 4 header #T) says 12.0 K, you said 15 K"
    assert AD.contradicts_files(b, kind="candidate", obj=asked, decision="correct", value="12") == []
    assert AD.contradicts_files(b, kind="candidate", obj=asked, decision="correct", value="12 K") == []


def test_a_conflict_answer_outside_every_reading_that_another_file_reading_contradicts_is_raised(bdir):
    b = M.load(bdir)
    index = AD.Index(b)
    conf = next(cf for cf in b["conflicts"] if (index.candidates.get(cf.get("candidate_id") or "") or {})
                .get("target_field_path") == "timestamps.acquired_start_utc")
    cand = index.candidates[conf["candidate_id"]]
    e = _start(b, cand["run_id"], local=False)
    [d] = AD.contradicts_files(b, kind="conflict", obj=conf, decision="correct", value="2100-03-05T00:00:00Z",
                               index=index)
    assert d.target == {"kind": "conflict", "id": conf["conflict_id"]}
    assert d.evidence[0]["candidate_id"] == e["candidate_id"] and d.evidence[0]["locator"].endswith("#E")
    assert all(x["candidate_id"] != cand["candidate_id"] for x in d.evidence)


def test_a_doubt_must_name_its_target():
    for target in ({"kind": "candidate"}, {"id": "cand-0004"}, {"kind": "candidate", "id": None}, {}):
        with pytest.raises(ValueError):
            AD.make_doubt("contradicts_files", target=target, value="x", value_key="x", field_path=None, run_ids=(),
                          statement="s", evidence=())


@pytest.mark.parametrize("broken", ["contradicts_files", "Index"])
def test_a_check_that_fails_never_stops_the_label_answer_being_saved(bdir, monkeypatch, broken):
    assert cli.main(["bundle", "group", str(bdir)]) == 0
    b = M.load(bdir)
    # 1.30.0: run-001's filter fills by rule, so its group is not ASKED; the question still takes an answer (any
    # answer replaces the fill)
    q = next(q for q in L.label_questions(b, include_answered=True) if q["label"] == "filter" and q["proposals"])
    item = next(i for i in q["proposals"] if "run-001" in i["run_ids"])

    def boom(*a, **k):
        raise RuntimeError("synthetic failure inside the check")

    monkeypatch.setattr(AD, broken, boom)
    out = L.decide(b, q, decision="correct", value="filter20", only=f"group:{item['group_id']}", note=None,
                   by="Synthetic Scientist", orcid=None)
    assert out["slots_recorded"] == len(item["run_ids"]) and "doubts" not in out and "contradicts_files" not in out
    slots = {m["value_id"] for m in b["missing_values"] if m["target_field_path"] == L.FILTER_PATH
             and m["run_id"] in item["run_ids"]}
    assert len(slots) == len(item["run_ids"])
    assert sum(1 for d in b["scientist_decisions"] if d["target"]["id"] in slots and d["value"] == "filter20") \
        == len(item["run_ids"])


# --- check 2: edge_not_scanned ------------------------------------------------------------------------------------------


def _with_group(bdir, grid_eV=(11100.0, 11400.0), runs=("run-001", "run-002")):
    """Record group g1 over ``runs``, with a processing result whose merge step reports ``grid_eV``
    (``None``: a result with no merge step, so no range is known)."""
    b = M.load(bdir)
    keys = [r["run_key"] for r in b["runs"] if r["run_id"] in runs]
    b["record_groups"].append(
        {"group_id": "g1", "experiment_key": "exp", "member_run_keys": keys,
         "basis": {"sample": "s", "technique": "t", "environment": None, "conditions": {}},
         "split_reasons": [], "status": "proposed", "questions": []})
    steps = [] if grid_eV is None else [
        {"step": "merge", "params": {}, "flags": [],
         "outcome": {"n_scans": 2, "grid_eV": list(grid_eV), "grid_from_source_id": b["sources"][0]["source_id"],
                     "truncated_scans": []}}]
    b["processing_results"].append(
        {"result_id": "p1", "group_id": "g1", "protocol_id": "isaac.xas.synthetic", "protocol_version": "0.1",
         "protocol_status": "draft_unreviewed", "source": "isaac_protocol", "inputs": [], "steps": steps,
         "outputs": {"files": []}, "qc": {"metrics": {}, "verdict": "pass"}, "comparison": None,
         "state": "candidate_extracted"})
    # saved the way a decision saves (the derived state re-worked, then validated), so a decision on the group saves too
    M.save_bundle(bdir, b)
    return "g1"


def _group(b, gid):
    return next(x for x in b["record_groups"] if x["group_id"] == gid)


def test_an_absorber_edge_outside_the_scanned_grid_is_a_doubt(bdir):
    gid = _with_group(bdir); b = M.load(bdir); g = _group(b, gid)
    [d] = AD.edge_not_scanned(b, group=g, element="Pt", edge="L3")
    assert d.kind == "edge_not_scanned" and d.target == {"kind": "record_group", "id": "g1"} and d.value == "Pt L3"
    assert {"compared_with": 11564.0, "source": AD.EDGE_TABLE} in [dict(e) for e in d.evidence]
    assert any(e.get("range_eV") == [11100.0, 11400.0] for e in d.evidence)
    assert "11564 eV" in d.statement and "11100 to 11400 eV" in d.statement
    assert ".py" not in d.statement and "tabulated Pt L3 edge" in d.statement  # the table is named in evidence only
    assert AD.edge_not_scanned(b, group=g, element="Ir", edge="L3") == []
    assert AD.edge_not_scanned(b, group=g, element="Pt", edge="M5") == []          # not in the table: not checked


def test_no_known_range_means_no_check(bdir):
    gid = _with_group(bdir, grid_eV=None); b = M.load(bdir); g = _group(b, gid)
    assert AD.edge_not_scanned(b, group=g, element="Pt", edge="L3") == []


def _scanned_edge_entry(b, key, *, path="SYN_scan_001.xdi", window=(11200.0, 11240.0), rng=(11000.0, 11500.0)):
    """The scanned-edge evidence entry the importer itself writes (``B.scanned_edge_evidence``), so a wording change
    there fails a test instead of silently disabling the check."""
    from types import SimpleNamespace

    scan = {"relative_path": path, "energy_check": {"finest_window_eV": list(window), "range_eV": list(rng),
                                                    "finest_step_eV": 0.25, "finest_window_rows": [10, 40]}}
    run = next(r for r in b["runs"] if r["run_key"] == key)
    [entry] = B.scanned_edge_evidence([(run["run_id"], SimpleNamespace(scans=[scan]), [scan])],
                                      {run["run_id"]: run}, {path: "src-9999"})
    return entry


def test_the_scanned_edge_evidence_the_import_keeps_gives_a_range(bdir):
    gid = _with_group(bdir, grid_eV=None); b = M.load(bdir); g = _group(b, gid)
    key = next(r["run_key"] for r in b["runs"] if r["run_id"] == "run-001")
    entry = _scanned_edge_entry(b, key)
    assert entry["role"] == S.SCANNED_EDGE_ROLE and AD.scanned_range_of(entry) == (11000.0, 11500.0)
    b["experiment"].setdefault("element_evidence", []).append(entry)
    assert AD.edge_not_scanned(b, group=g, element="Ir", edge="L3") == []
    [d] = AD.edge_not_scanned(b, group=g, element="Pt", edge="L3")
    assert any(e.get("relative_path") == "SYN_scan_001.xdi" for e in d.evidence)


def test_unreadable_range_data_never_raises():
    assert AD.scanned_range_of({"literal": None}) is None and AD.scanned_range_of({}) is None
    assert AD.edge_not_scanned({}, group={"group_id": "g1"}, element="Pt", edge="L3") == []


def test_a_result_that_does_not_apply_gives_no_range(bdir):
    gid = _with_group(bdir, grid_eV=None); b = M.load(bdir)
    next(r for r in b["processing_results"] if r["result_id"] == "p1").update(
        applicability={"status": B.NOT_APPLICABLE},
        steps=[{"step": "merge", "params": {}, "flags": [], "outcome": {"grid_eV": [11100.0, 11400.0]}}])
    g = _group(b, gid)
    assert AD.scanned_ranges(b, g) == [] and AD.edge_not_scanned(b, group=g, element="Pt", edge="L3") == []


def test_ranges_from_different_files_are_judged_by_their_union_and_no_file_is_named_for_the_span(bdir):
    from isaac_api.local_import.readers import xray_tables as X

    gid = _with_group(bdir, grid_eV=(11100.0, 11400.0)); b = M.load(bdir); g = _group(b, gid)
    key = next(r["run_key"] for r in b["runs"] if r["run_id"] == "run-001")
    entry = _scanned_edge_entry(b, key, path="SYN_scan_002.xdi", window=(11560.0, 11580.0), rng=(11450.0, 11700.0))
    b["experiment"].setdefault("element_evidence", []).append(entry)
    assert len(AD.scanned_ranges(b, g)) == 2
    # Pt L3 (11564 eV) is outside the grid but inside the other file's range: inside the union, nothing raised
    assert AD.edge_not_scanned(b, group=g, element="Pt", edge="L3") == []
    assert X.edge_energy("Au", "L3") is not None and X.edge_energy("Au", "L3") > 11700.0
    [d] = AD.edge_not_scanned(b, group=g, element="Au", edge="L3")
    assert "the scans cover 11100 to 11700 eV" in d.statement and ".xdi" not in d.statement and ".py" not in d.statement
    assert {e.get("relative_path") for e in d.evidence if "range_eV" in e} >= {"SYN_scan_002.xdi"}


def test_an_unreadable_source_never_raises_into_the_write(bdir, monkeypatch):
    from isaac_api.local_import.readers import xray_tables as X

    def boom(*a, **k):
        raise OSError("table unreadable")

    gid = _with_group(bdir); b = M.load(bdir)
    monkeypatch.setattr(X, "edge_energy", boom)
    assert AD.edge_not_scanned(b, group=_group(b, gid), element="Pt", edge="L3") == []


def test_the_beamtime_file_times_span_its_first_and_last_header(bdir):
    (lo, lo_ev), (hi, hi_ev) = AD.file_time_span(M.load(bdir))
    assert lo == datetime(2100, 1, 1, 0, 10, tzinfo=timezone.utc) and lo_ev["relative_path"].startswith("01_01_ZZ1")
    assert hi == datetime(2100, 1, 1, 1, 30, tzinfo=timezone.utc) and hi_ev["relative_path"] == "08_03_ZZ3_alk_cycled_f30_1000mV"
    assert AD.TIME_MARGIN == timedelta(days=1)


@pytest.mark.parametrize(("value", "doubted"), [
    ("2099-12-30T00:00:00Z", True), ("2099-12-31T01:00:00Z", False), ("2100-01-02T01:29:00Z", False),
    ("2100-01-02T01:31:00Z", True), ("2099-12-31T17:00:00-08:00", False)])
def test_a_time_more_than_a_day_outside_the_files_is_a_doubt(bdir, value, doubted):
    b = M.load(bdir); d4 = _start(b, "run-001", local=True)
    got = AD.outside_beamtime_times(b, kind="candidate", obj=d4, value=value)
    assert [d.kind for d in got] == (["outside_beamtime_times"] if doubted else [])


def test_the_time_sentence_names_the_files_that_hold_the_end_times_and_no_id(bdir):
    b = M.load(bdir); d4 = _start(b, "run-001", local=True)
    [d] = AD.outside_beamtime_times(b, kind="candidate", obj=d4, value="2099-12-30T00:00:00Z")
    assert "08_03_ZZ3_alk_cycled_f30_1000mV" in d.statement and "more than a day before" in d.statement
    assert "cand-" not in d.statement and "doubt" not in d.statement
    assert [e["relative_path"] for e in d.evidence][1] == "08_03_ZZ3_alk_cycled_f30_1000mV"
    [d2] = AD.outside_beamtime_times(b, kind="candidate", obj=d4, value="2100-02-01T00:00:00Z")
    assert "more than a day after" in d2.statement


def test_no_file_times_means_no_time_check(bdir):
    b = M.load(bdir)
    for c in b["candidates"]:
        if str(c["target_field_path"]).endswith("_utc"):
            c["value"] = None
    m = _miss(b, "timestamps.acquired_end_utc", "run-001")
    assert AD.outside_beamtime_times(b, kind="missing_value", obj=m, value="2001-01-01T00:00:00Z") == []
    assert AD.outside_beamtime_times(b, kind="missing_value", obj=_miss(b, "sample.sample_form", "run-001"), value="x") == []


def test_a_time_with_no_zone_or_from_a_reading_is_not_checked_or_counted(bdir):
    b = M.load(bdir); d4 = _start(b, "run-001", local=True)
    assert AD.outside_beamtime_times(b, kind="candidate", obj=d4, value="2001-01-01T00:00:00") == []
    for c in b["candidates"]:
        for e in c.get("evidence") or ():
            if str(c["target_field_path"]).endswith("_utc"):
                e["method"] = "ai_interpretation"
    assert AD.file_time_span(b) is None
    assert AD.outside_beamtime_times(b, kind="candidate", obj=d4, value="2001-01-01T00:00:00Z") == []


def test_odd_data_never_raises_in_the_time_check(bdir):
    b = M.load(bdir)
    assert AD.outside_beamtime_times(b, kind="candidate", obj={}, value="2001-01-01T00:00:00Z") == []
    assert AD.outside_beamtime_times(b, kind="other", obj={}, value="2001-01-01T00:00:00Z") == []
    assert AD.outside_beamtime_times({}, kind="conflict", obj={"candidate_id": "x"}, value="0001-01-01T00:00:00Z") == []


def _converted_bundle(tmp_path):
    """A local-clock (BL4-3 kind) scan with the scientist's zone answered: the candidate now holds a converted UTC value."""
    from test_local_import_xdc_start_time import _import, _zone, stamp, PATH

    out = _import(tmp_path, {"SYN_cat_500mV_101_A.001": stamp("2099-07-14T10:00:00")})
    _zone(out, "Pacific/Kiritimati")
    b = M.load(out)
    [c] = [c for c in b["candidates"] if B.is_local_clock_start(c)]
    assert c["value"] == "2099-07-13T20:00:00Z"
    return b, c, PATH


def test_a_time_converted_with_the_scientists_zone_is_no_file_time(tmp_path, monkeypatch):
    b, c, path = _converted_bundle(tmp_path)
    assert AD.file_time_span(b) is None
    m = {"value_id": "mv-x", "run_id": c["run_id"], "target_field_path": path}
    assert AD.outside_beamtime_times(b, kind="missing_value", obj=m, value="2001-01-01T00:00:00Z") == []
    # check 1: the converted value is not file evidence a beamtime-context answer could contradict
    m["beamtime_context_candidate_ids"] = [c["candidate_id"]]
    assert AD.contradicts_files(b, kind="missing_value", obj=m, decision="correct", value="2001-01-01T00:00:00Z") == []
    # the bundle is a real test: were the converted value counted, both checks would speak
    monkeypatch.setattr(B, "is_local_clock_start", lambda cand: False)
    monkeypatch.setattr(AD, "_converted_with_a_zone", lambda cand: False)
    assert AD.file_time_span(b) is not None
    assert AD.outside_beamtime_times(b, kind="missing_value", obj=m, value="2001-01-01T00:00:00Z")
    assert AD.contradicts_files(b, kind="missing_value", obj=m, decision="correct", value="2001-01-01T00:00:00Z")


def test_file_time_span_never_raises_on_odd_candidates(bdir):
    b = M.load(bdir)
    b["candidates"] = [None, 7, {"candidate_id": "c1", "target_field_path": "x_utc", "value": "2100-01-01T00:00:00Z",
                                 "evidence": "oops"}, {"candidate_id": "c2", "target_field_path": "y_utc",
                                                       "value": "2100-01-01T00:00:00Z", "evidence": [None, 3]}]
    assert AD.file_time_span(b) is None
    assert AD.file_time_span({"candidates": 5}) is None


def test_an_unzoned_file_time_is_not_counted(bdir):
    b = M.load(bdir)
    for c in b["candidates"]:
        if str(c["target_field_path"]).endswith("_utc") and c["value"] is not None:
            c["value"] = "2100-01-01T00:10:00"
    assert AD.file_time_span(b) is None
    d4 = _start(b, "run-001", local=True)
    assert AD.outside_beamtime_times(b, kind="candidate", obj=d4, value="2001-01-01T00:00:00Z") == []


def test_a_doubt_on_a_conflict_or_a_missing_value_names_that_target(bdir):
    b = M.load(bdir); d4 = _start(b, "run-001", local=True)
    conflict = {"conflict_id": "conf-x", "candidate_id": d4["candidate_id"], "run_ids": ["run-001"]}
    [d] = AD.outside_beamtime_times(b, kind="conflict", obj=conflict, value="2001-01-01T00:00:00Z")
    assert d.target == {"kind": "conflict", "id": "conf-x"} and d.run_ids == ("run-001",)
    m = _miss(b, "timestamps.acquired_end_utc", "run-001")
    [d] = AD.outside_beamtime_times(b, kind="missing_value", obj=m, value="2001-01-01T00:00:00Z")
    assert d.target == {"kind": "missing_value", "id": m["value_id"]} and d.run_ids == ("run-001",)
    assert d.field_path == "timestamps.acquired_end_utc"


# --- check 4: absorber_not_in_formula -----------------------------------------------------------------------------------


def test_only_a_whole_formula_is_read_as_one():
    assert AD.formula_elements("IrO2") == {"Ir", "O"} and AD.formula_elements("O2") == {"O"}
    assert AD.formula_elements("Ir0.5Ru0.5O2") == {"Ir", "Ru", "O"}
    for text in ("iridium oxide on carbon", "Ir(OH)3", "Xx2", "", None, 12):
        assert AD.formula_elements(text) is None


def test_element_symbols_are_read_by_case_and_a_name_that_is_not_purely_a_formula_is_not_one():
    assert AD.formula_elements("CoO") == {"Co", "O"} and AD.formula_elements("CO2") == {"C", "O"}
    assert AD.formula_elements(" IrO2 ") == {"Ir", "O"} and AD.formula_elements("iro2") is None
    for text in ("TiO2 / IrO2 (0.5 nm)", "IrO2 on C", "ZZ1", "ZZ1 synthetic", "IrO2-x", True):
        assert AD.formula_elements(text) is None


def test_an_acronym_of_one_letter_symbols_is_no_formula():
    # final review I-1: BSCF, PBSCF (perovskite names) and CP (carbon paper) read as B,S,C,F etc. would tell a
    # scientist with a Co K absorber that "BSCF has no Co in it". Text made only of one-letter symbols with no count
    # is never read as a formula (a miss on CO, BN or C is the price)
    for text in ("BSCF", "PBSCF", "CP", "CO", "BN", "C", "O", " BSCF "):
        assert AD.formula_elements(text) is None, text
    for text, elements in (("IrO2", {"Ir", "O"}), ("Ir0.5Ru0.5O2", {"Ir", "Ru", "O"}), ("CoO", {"Co", "O"}),
                           ("Co3O4", {"Co", "O"}), ("CO2", {"C", "O"}), ("Co", {"Co"})):
        assert AD.formula_elements(text) == elements, text


def test_an_acronym_material_never_raises_an_absorber_doubt(bdir):
    gid = _with_group(bdir); b = M.load(bdir); _answer_absorber(b, gid, element="Co", edge="K")
    m = _miss(b, "sample.material.formula", "run-001")
    n = next(c for c in b["candidates"] if c["target_field_path"] == "sample.material.name" and c["run_id"] == "run-001")
    for value in ("BSCF", "PBSCF", "CP"):
        assert AD.absorber_not_in_formula(b, kind="missing_value", obj=m, value=value) == []
        assert AD.absorber_not_in_formula(b, kind="candidate", obj=n, value=value) == []
    assert AD.absorber_not_in_formula(b, kind="missing_value", obj=m, value="IrO2")   # the control still speaks


def test_a_formula_without_the_answered_absorber_is_a_doubt_whichever_comes_second(bdir):
    gid = _with_group(bdir)
    M.decide(bdir, target_ids=[gid], decision="set_absorber", value=None, element="Ru", edge="K", **BY)
    b = M.load(bdir); m = _miss(b, "sample.material.formula", "run-001")
    [d] = AD.absorber_not_in_formula(b, kind="missing_value", obj=m, value="IrO2")
    assert d.target == {"kind": "missing_value", "id": m["value_id"]} and d.value == "IrO2"
    assert "Ru" in d.statement and "01_01_ZZ1_acid_after500Cycling_filter10_100mV" in d.statement
    assert AD.absorber_not_in_formula(b, kind="missing_value", obj=m, value="RuO2") == []
    assert AD.absorber_not_in_formula(b, kind="missing_value", obj=m, value="iridium oxide on carbon") == []
    M.decide(bdir, target_ids=[m["value_id"]], decision="correct", value="IrO2", **BY)
    b = M.load(bdir); g = next(x for x in b["record_groups"] if x["group_id"] == gid)
    [d2] = AD.absorber_not_in_formula(b, kind="record_group", obj=g, element="Ru", edge="K")
    assert d2.doubt_id == d.doubt_id                       # one doubt, whichever side was answered second


def test_correcting_the_formula_clears_the_absorber_doubt(bdir):
    gid = _with_group(bdir); m = _miss(M.load(bdir), "sample.material.formula", "run-001")["value_id"]
    M.decide(bdir, target_ids=[m], decision="correct", value="IrO2", **BY)
    M.decide(bdir, target_ids=[gid], decision="set_absorber", value=None, element="Ru", edge="K", **BY)
    M.decide(bdir, target_ids=[m], decision="correct", value="RuO2", **BY)
    g = next(x for x in M.load(bdir)["record_groups"] if x["group_id"] == gid)
    assert AD.absorber_not_in_formula(M.load(bdir), kind="record_group", obj=g, element="Ru", edge="K") == []


def test_an_untabulated_absorber_raises_nothing_and_a_mixed_group_names_the_run(bdir):
    gid = _with_group(bdir, runs=("run-001", "run-002")); b = M.load(bdir)
    g = next(x for x in b["record_groups"] if x["group_id"] == gid)
    m1, m2 = (_miss(b, "sample.material.formula", r)["value_id"] for r in ("run-001", "run-002"))
    assert AD.absorber_not_in_formula(b, kind="record_group", obj=g, element="Zz", edge="L3") == []   # untabulated
    M.decide(bdir, target_ids=[m1], decision="correct", value="IrO2", **BY)
    M.decide(bdir, target_ids=[m2], decision="correct", value="RuO2", **BY)
    [d] = AD.absorber_not_in_formula(M.load(bdir), kind="record_group", obj=g, element="Ru", edge="K")
    assert d.run_ids == ("run-001",) and d.target["id"] == m1


def test_the_absorber_doubt_reads_plainly_and_its_key_names_both_sides(bdir):
    gid = _with_group(bdir)
    M.decide(bdir, target_ids=[gid], decision="set_absorber", value=None, element="Ru", edge="K", **BY)
    b = M.load(bdir); m = _miss(b, "sample.material.formula", "run-001")
    [d] = AD.absorber_not_in_formula(b, kind="missing_value", obj=m, value="IrO2")
    assert d.kind == "absorber_not_in_formula" and d.field_path == "sample.material.formula"
    assert d.run_ids == ("run-001",) and d.value_key == "IrO2|Ru K"
    assert d.statement == ("01_01_ZZ1_acid_after500Cycling_filter10_100mV: the material 'IrO2' has no Ru in it, "
                           "but the absorber you gave for its group is Ru K")
    for word in ("doubt", "miss-", "g1", ".py", "answer_doubts", "xray"):
        assert word not in d.statement
    # a change to either side is a different doubt: a confirmation of one never covers the other
    other = AD.absorber_not_in_formula(b, kind="missing_value", obj=m, value="PtO2")
    assert other and other[0].doubt_id != d.doubt_id
    # Ir and ir are one answer, so one doubt
    assert AD.absorber_not_in_formula(b, kind="missing_value", obj=m, value=" IrO2")[0].doubt_id == d.doubt_id


def test_a_formula_from_the_files_against_an_answered_absorber_targets_the_group(bdir):
    gid = _with_group(bdir); b = M.load(bdir); g = _group(b, gid)
    name = next(c for c in b["candidates"] if c["target_field_path"] == "sample.material.name" and c["run_id"] == "run-001")
    name["value"] = "IrO2"                                  # the files' own name, which reads entirely as a formula
    [d] = AD.absorber_not_in_formula(b, kind="record_group", obj=g, element="Ru", edge="K")
    assert d.target == {"kind": "record_group", "id": gid} and d.value == "Ru K" and d.value_key == "IrO2|Ru K"
    assert d.field_path == "sample.material.name" and d.run_ids == ("run-001",)
    assert "the absorber you gave" in d.statement
    assert any(e.get("relative_path") for e in d.evidence)   # the file the name was read from, in the evidence
    # an AI reading of the name is not file evidence; a name that is not purely a formula is not read as one
    for e in name["evidence"]:
        e["method"] = "ai_interpretation"
    assert AD.absorber_not_in_formula(b, kind="record_group", obj=g, element="Ru", edge="K") == []
    name["evidence"][0]["method"] = "deterministic_parser"; name["value"] = "IrO2 on carbon"
    assert AD.absorber_not_in_formula(b, kind="record_group", obj=g, element="Ru", edge="K") == []


def test_two_file_values_never_meet_and_the_files_absorber_speaks_only_against_an_answer(bdir, monkeypatch):
    gid = _with_group(bdir); b = M.load(bdir); g = _group(b, gid)
    name = next(c for c in b["candidates"] if c["target_field_path"] == "sample.material.name" and c["run_id"] == "run-001")
    name["value"] = "IrO2"
    sug = {"element": "Ru", "edge": "K", "status": "agrees", "witnesses": []}
    monkeypatch.setattr(S, "absorber_for_group", lambda bundle, group: dict(sug))
    assert AD.absorber_not_in_formula(b, kind="record_group", obj=g) == []      # file name vs the files' absorber
    m = _miss(b, "sample.material.formula", "run-001")
    [d] = AD.absorber_not_in_formula(b, kind="missing_value", obj=m, value="IrO2")
    assert "the absorber the files suggest for its group is Ru K" in d.statement
    sug["status"] = "partial"
    assert AD.absorber_not_in_formula(b, kind="missing_value", obj=m, value="IrO2") == []
    sug.update(status="agrees", element="Zz")                                      # untabulated: not checked
    assert AD.absorber_not_in_formula(b, kind="missing_value", obj=m, value="IrO2") == []


def test_a_corrected_candidate_is_the_answer_and_a_rejected_one_is_no_material(bdir):
    gid = _with_group(bdir)
    b = M.load(bdir)
    name = next(c for c in b["candidates"] if c["target_field_path"] == "sample.material.name" and c["run_id"] == "run-001")
    M.decide(bdir, target_ids=[name["candidate_id"]], decision="correct", value="IrO2", **BY)
    M.decide(bdir, target_ids=[gid], decision="set_absorber", value=None, element="Ru", edge="K", **BY)
    b = M.load(bdir); g = _group(b, gid)
    [d] = AD.absorber_not_in_formula(b, kind="record_group", obj=g)          # the group's own latest answer
    assert d.target == {"kind": "candidate", "id": name["candidate_id"]} and d.value == "IrO2"
    [d2] = AD.absorber_not_in_formula(b, kind="candidate", obj=name, value="IrO2", index=AD.Index(b))
    assert d2.doubt_id == d.doubt_id
    assert AD.absorber_not_in_formula(b, kind="candidate", obj=name, value="ZZ1 synthetic") == []
    # the files' own value of a candidate the scientist rejected is no material either
    name["value"] = "IrO2"
    M.decide(bdir, target_ids=[name["candidate_id"]], decision="reject", value=None, **BY)
    b = M.load(bdir)
    next(c for c in b["candidates"] if c["candidate_id"] == name["candidate_id"])["value"] = "IrO2"
    assert AD.absorber_not_in_formula(b, kind="record_group", obj=_group(b, gid), element="Ru", edge="K") == []


def test_a_rejected_group_and_an_unrelated_field_are_not_checked(bdir):
    gid = _with_group(bdir); b = M.load(bdir)
    _group(b, gid)["status"] = "rejected"
    b["scientist_decisions"].append({"decision": "set_absorber", "target": {"kind": "record_group", "id": gid},
                                     "element": "Ru", "edge": "K"})
    m = _miss(b, "sample.material.formula", "run-001")
    assert AD.absorber_not_in_formula(b, kind="missing_value", obj=m, value="IrO2") == []
    s = _miss(b, "sample.sample_form", "run-001")
    assert AD.absorber_not_in_formula(b, kind="missing_value", obj=s, value="IrO2") == []


def test_odd_data_never_raises_in_the_absorber_check(bdir, monkeypatch):
    from isaac_api.local_import.readers import xray_tables as X

    assert AD.absorber_not_in_formula({}, kind="record_group", obj={}, element="Ru", edge="K") == []
    assert AD.absorber_not_in_formula({}, kind="missing_value", obj={"target_field_path": "sample.material.formula"},
                                      value="IrO2") == []
    assert AD.absorber_not_in_formula({"record_groups": 5, "runs": [None]}, kind="other", obj={}, value="IrO2") == []
    gid = _with_group(bdir); b = M.load(bdir); m = _miss(b, "sample.material.formula", "run-001")
    b["scientist_decisions"].append({"decision": "set_absorber", "target": {"kind": "record_group", "id": gid},
                                     "element": "Ru", "edge": "K"})
    assert AD.absorber_not_in_formula(b, kind="missing_value", obj=m, value="IrO2")

    def boom():
        raise OSError("table unreadable")

    monkeypatch.setattr(X, "tables", boom)
    assert AD.formula_elements("IrO2") is None
    assert AD.absorber_not_in_formula(b, kind="missing_value", obj=m, value="IrO2") == []


def _formula_in_dispute(b, *, decided=None):
    """An invented formula candidate of run-001 the parser reads as IrO2, in a disagreement whose readings are IrO2
    and RuO2; ``decided``: the reading the scientist confirmed on the disagreement (``None``: still open)."""
    cand = {"candidate_id": "cand-9101", "run_id": "run-001", "target_field_path": "sample.material.formula",
            "value": "IrO2", "observed_literals": ["IrO2"],
            "evidence": [{"relative_path": "SYN_sample_sheet.txt", "locator": "line 3", "literal_value": "IrO2",
                          "method": "deterministic_parser", "relation": "supports"}]}
    conflict = {"conflict_id": "conf-9101", "candidate_id": "cand-9101", "run_ids": ["run-001"],
                "readings": [{"reading_index": 0, "value": "IrO2"}, {"reading_index": 1, "value": "RuO2"}]}
    b["candidates"].append(cand); b["conflicts"].append(conflict)
    if decided is not None:
        b["scientist_decisions"].append({"decision": "confirm", "value": decided,
                                         "target": {"kind": "conflict", "id": "conf-9101"}})
    return cand, conflict


def _answer_absorber(b, gid, element="Ru", edge="K"):
    b["scientist_decisions"].append({"decision": "set_absorber", "element": element, "edge": edge,
                                     "target": {"kind": "record_group", "id": gid}})


def test_a_disagreement_resolved_to_a_reading_with_the_absorber_is_no_doubt(bdir):
    gid = _with_group(bdir); b = M.load(bdir); _formula_in_dispute(b, decided="RuO2"); _answer_absorber(b, gid)
    assert AD.absorber_not_in_formula(b, kind="record_group", obj=_group(b, gid)) == []


def test_a_disagreement_resolved_to_a_formula_without_the_absorber_is_one_doubt_on_the_disagreement(bdir):
    gid = _with_group(bdir); b = M.load(bdir); _, conflict = _formula_in_dispute(b, decided="IrO2"); _answer_absorber(b, gid)
    [d] = AD.absorber_not_in_formula(b, kind="record_group", obj=_group(b, gid))
    assert d.target == {"kind": "conflict", "id": "conf-9101"} and d.value == "IrO2"
    [d2] = AD.absorber_not_in_formula(b, kind="conflict", obj=conflict, value="IrO2")
    assert d2.doubt_id == d.doubt_id                       # the same doubt, whichever side is read


def test_an_open_disagreement_is_no_file_material(bdir):
    gid = _with_group(bdir); b = M.load(bdir); _formula_in_dispute(b); _answer_absorber(b, gid)
    # one reading holds Ru: the scientist has not chosen, so the files say nothing to set against the absorber
    assert AD.absorber_not_in_formula(b, kind="record_group", obj=_group(b, gid)) == []
    # the same candidate with no disagreement is file evidence, and it is checked
    b["conflicts"] = [c for c in b["conflicts"] if c["conflict_id"] != "conf-9101"]
    [d] = AD.absorber_not_in_formula(b, kind="record_group", obj=_group(b, gid))
    assert d.target == {"kind": "record_group", "id": gid}


def test_a_formula_key_keeps_its_case(bdir):
    gid = _with_group(bdir); b = M.load(bdir); _answer_absorber(b, gid)
    m = _miss(b, "sample.material.formula", "run-001")
    [co] = AD.absorber_not_in_formula(b, kind="missing_value", obj=m, value="Co2")
    [c_o] = AD.absorber_not_in_formula(b, kind="missing_value", obj=m, value="CO2")
    assert co.value_key == "Co2|Ru K" and c_o.value_key == "CO2|Ru K" and co.doubt_id != c_o.doubt_id
    assert AD.absorber_not_in_formula(b, kind="missing_value", obj=m, value=" Co2 ")[0].doubt_id == co.doubt_id


def test_a_run_with_no_stem_or_label_is_named_by_its_file_never_its_id(bdir):
    gid = _with_group(bdir); b = M.load(bdir); _answer_absorber(b, gid)
    run = next(r for r in b["runs"] if r["run_id"] == "run-001")
    run.pop("stem"); run.pop("label")
    m = _miss(b, "sample.material.formula", "run-001")
    [d] = AD.absorber_not_in_formula(b, kind="missing_value", obj=m, value="IrO2")
    assert d.statement.startswith("01_01_ZZ1_acid_after500Cycling_filter10_100mV: the material 'IrO2'")
    assert "run-001" not in d.statement
    run["acquisition_source_id"], run["scans"] = None, []
    [d] = AD.absorber_not_in_formula(b, kind="missing_value", obj=m, value="IrO2")
    assert d.statement.startswith("one run of this group: the material 'IrO2'") and "run-" not in d.statement


def test_a_deferred_disagreement_is_still_open(bdir):
    gid = _with_group(bdir); b = M.load(bdir); _formula_in_dispute(b); _answer_absorber(b, gid)
    b["scientist_decisions"].append({"decision": "defer", "value": None, "target": {"kind": "conflict", "id": "conf-9101"}})
    assert AD.absorber_not_in_formula(b, kind="record_group", obj=_group(b, gid)) == []
    # a defer of the candidate itself leaves the disagreement open too
    b["scientist_decisions"].append({"decision": "defer", "value": None, "target": {"kind": "candidate", "id": "cand-9101"}})
    assert AD.absorber_not_in_formula(b, kind="record_group", obj=_group(b, gid)) == []


# --- task 1b: cleanup ---------------------------------------------------------------------------------------------------


def _with_filter_readings(b, readings=(20, 35)):
    """An index whose run-001 filter evidence reads ``readings`` (two files that disagree), as the record group reads it."""
    index = AD.Index(b)
    index._filters = {"run-001": {"first_file": "SYN_f_001.dat", "from": [], "fill": None,
                                  "readings": [{"value": v, "file": f"SYN_f_00{i}.dat", "where": "line 3 header #F"}
                                               for i, v in enumerate(readings, 1)]}}
    return index


def test_a_filter_label_with_no_filter_number_raises_no_doubt(bdir):
    b = M.load(bdir); index = _with_filter_readings(b)
    slot = {"value_id": "miss-9999", "run_id": "run-001", "target_field_path": L.FILTER_PATH}
    [d] = AD.contradicts_files(b, kind="missing_value", obj=slot, decision="correct", value="filter12", index=index)
    assert d.value_key == "12"   # the control: a numbered answer the readings do not state is still raised
    for text in ("no filter", "none", "open", "unknown filter"):
        assert AD.contradicts_files(b, kind="missing_value", obj=slot, decision="correct", value=text, index=index) == []
        assert AD.contradicts_files(b, kind="missing_value", obj=slot, decision="confirm", value=text, index=index) == []
    # the same on a candidate at the filter path: text with no number is not compared with another reading
    cands = [{"candidate_id": f"cand-95{i}", "run_id": "run-001", "target_field_path": L.FILTER_PATH, "value": v,
              "observed_literals": [], "evidence": [{"relative_path": "SYN_f.dat", "locator": "line 3",
                                                     "literal_value": v, "method": "deterministic_parser",
                                                     "relation": "supports"}]} for i, v in enumerate((20, 35))]
    b["candidates"] += cands
    assert AD.contradicts_files(b, kind="candidate", obj=cands[0], decision="correct", value="no filter") == []
    assert AD.contradicts_files(b, kind="candidate", obj=cands[0], decision="correct", value=12)


def _temperature_on_two_runs(b):
    """Run-001's asked candidate and a filed 12 K reading on run-001 and a contradicting 50 K reading on run-002."""
    def cand(cid, run, value, filed=True):
        c = {"candidate_id": cid, "run_id": run, "target_field_path": "context.temperature_K", "value": value,
             "observed_literals": [], "evidence": []}
        if filed:
            c["evidence"] = [{"relative_path": f"SYN_T_{run}.dat", "locator": "line 4", "literal_value": value,
                              "method": "deterministic_parser", "relation": "supports"}]
        return c
    a_filed, b_filed, asked = cand("cand-9101", "run-001", 12.0), cand("cand-9102", "run-002", 50.0), \
        cand("cand-9103", "run-001", 30.0, filed=False)
    b["candidates"] += [a_filed, b_filed, asked]
    return a_filed, b_filed, asked


def test_an_answer_is_compared_only_with_readings_of_its_own_run(bdir):
    b = M.load(bdir); a_filed, b_filed, asked = _temperature_on_two_runs(b)
    # run B's 50 K does not contradict an answer on run A of 50, nor does it make a 12 on run A a doubt
    assert AD.contradicts_files(b, kind="candidate", obj=asked, decision="correct", value=12) == []
    [d] = AD.contradicts_files(b, kind="candidate", obj=asked, decision="correct", value=50)   # run A's own 12 K says otherwise
    assert [e["candidate_id"] for e in d.evidence] == ["cand-9101"] and d.run_ids == ("run-001",)
    # a missing value on run A carrying a context reading of run B: not the same fact
    m = {"value_id": "miss-9100", "run_id": "run-001", "target_field_path": "context.temperature_K",
         "beamtime_context_candidate_ids": ["cand-9102"]}
    assert AD.contradicts_files(b, kind="missing_value", obj=m, decision="correct", value=12) == []
    m["beamtime_context_candidate_ids"] = ["cand-9101", "cand-9102"]
    [d] = AD.contradicts_files(b, kind="missing_value", obj=m, decision="correct", value=99)
    assert [e["candidate_id"] for e in d.evidence] == ["cand-9101"]
    # a record-level missing value is compared with the readings of that record's runs only
    rec = {"value_id": "miss-9101", "run_id": None, "run_ids": ["run-002"], "target_field_path": "context.temperature_K",
           "beamtime_context_candidate_ids": ["cand-9101", "cand-9102"]}
    [d] = AD.contradicts_files(b, kind="missing_value", obj=rec, decision="correct", value=99)
    assert [e["candidate_id"] for e in d.evidence] == ["cand-9102"]


def test_the_edge_sentence_names_the_file_whose_own_range_is_the_whole_span(bdir):
    gid = _with_group(bdir, grid_eV=None); b = M.load(bdir); g = _group(b, gid)
    key = next(r["run_key"] for r in b["runs"] if r["run_id"] == "run-001")
    b["experiment"].setdefault("element_evidence", []).append(_scanned_edge_entry(b, key))   # 11000 to 11500 eV
    [d] = AD.edge_not_scanned(b, group=g, element="Pt", edge="L3")
    assert d.statement.endswith("but SYN_scan_001.xdi was scanned from 11000 to 11500 eV")


def test_one_malformed_candidate_does_not_switch_the_time_check_off(bdir):
    b = M.load(bdir)
    def cand(cid, value):
        return {"candidate_id": cid, "run_id": "run-001", "target_field_path": "timestamps.acquired_end_utc",
                "value": value, "observed_literals": [],
                "evidence": [{"relative_path": f"SYN_{cid}.dat", "locator": "line 2", "literal_value": value,
                              "method": "deterministic_parser", "relation": "supports"}]}
    b["candidates"] = [None, 7, {"candidate_id": "bad", "target_field_path": "x_utc", "value": "2100-01-01T00:00:00Z",
                                 "evidence": [None, 3]},
                       cand("c-early", "2100-01-01T00:00:00Z"), cand("c-late", "2100-01-03T00:00:00Z")]
    (lo, lo_ev), (hi, hi_ev) = AD.file_time_span(b)
    assert (lo_ev["candidate_id"], hi_ev["candidate_id"]) == ("c-early", "c-late")
    assert lo == datetime(2100, 1, 1, tzinfo=timezone.utc) and hi == datetime(2100, 1, 3, tzinfo=timezone.utc)


def test_each_converted_time_guard_alone_keeps_the_time_out_of_the_files(tmp_path, monkeypatch):
    b, c, _ = _converted_bundle(tmp_path)
    assert AD.file_time_span(b) is None
    monkeypatch.setattr(B, "is_local_clock_start", lambda cand: False)   # the zone-conversion step alone holds it out
    assert AD._converted_with_a_zone(c) and AD.file_time_span(b) is None
    monkeypatch.undo()
    monkeypatch.setattr(AD, "_converted_with_a_zone", lambda cand: False)   # the local-clock rule alone holds it out
    assert B.is_local_clock_start(c) and AD.file_time_span(b) is None
    monkeypatch.setattr(B, "is_local_clock_start", lambda cand: False)   # both off: it counts
    assert AD.file_time_span(b) is not None


def _count_calls(monkeypatch):
    """Count the bundle-wide reads a check used to repeat per answer (final review I-2)."""
    from isaac_api.local_import import questions as Q

    calls: dict[str, int] = {}

    def counted(module, name):
        real = getattr(module, name)

        def wrapper(*a, **k):
            calls[name] = calls.get(name, 0) + 1
            return real(*a, **k)

        monkeypatch.setattr(module, name, wrapper)

    counted(AD, "file_time_span"); counted(Q, "live_groups"); counted(S, "absorber_decisions")
    counted(AD, "_Answers"); counted(S, "absorber_for_group")
    return calls


def _many_answers(bdir, n_runs):
    gid = _with_group(bdir, runs=tuple(f"run-00{i}" for i in range(1, n_runs + 1)))
    M.decide(bdir, target_ids=[gid], decision="set_absorber", value=None, element="Ru", edge="K", **BY)
    b = M.load(bdir)
    for i in range(1, n_runs + 1):
        M.decide(bdir, target_ids=[_start(b, f"run-00{i}", local=True)["candidate_id"]], decision="correct",
                 value="2099-06-01T00:00:00Z", **BY)
        M.decide(bdir, target_ids=[_miss(b, "sample.material.formula", f"run-00{i}")["value_id"]], decision="correct",
                 value="IrO2", **BY)
    return M.load(bdir)


@pytest.mark.parametrize("n_runs", [1, 6])
def test_each_bundle_wide_read_happens_once_per_listing_whatever_the_number_of_answers(bdir, monkeypatch, n_runs):
    b = _many_answers(bdir, n_runs)
    calls = _count_calls(monkeypatch)
    now = AD.current_doubts(b)
    assert len([d for d in now["open"] if d.kind == "outside_beamtime_times"]) == n_runs   # every answer was checked
    assert len([d for d in now["open"] if d.kind == "absorber_not_in_formula"]) == n_runs
    once = ("file_time_span", "live_groups", "absorber_decisions", "_Answers")
    assert {k: calls.get(k, 0) for k in once} == dict.fromkeys(once, 1)
    assert calls.get("absorber_for_group", 0) <= 1                             # at most once per group


@pytest.mark.parametrize("n_runs", [1, 6])
def test_each_bundle_wide_read_happens_once_per_write(bdir, monkeypatch, n_runs):
    b = _many_answers(bdir, n_runs)
    recorded = [(m["value_id"], "missing_value", m) for m in b["missing_values"]
                if m["target_field_path"] == "timestamps.acquired_end_utc"
                and m["run_id"] in {f"run-00{i}" for i in range(1, n_runs + 1)}]
    calls = _count_calls(monkeypatch)
    got = AD.write_doubts(b, recorded, decision="correct", value="2099-06-01T00:00:00Z", element=None, edge=None)
    assert len(got) == n_runs
    assert calls.get("file_time_span") == 1 and calls.get("live_groups", 0) <= 1
    assert calls.get("absorber_decisions", 0) <= 1 and calls.get("_Answers", 0) <= 1


def test_a_fixed_energy_scan_gives_no_range_and_raises_nothing(bdir):
    # final review M-5: a scan held at one energy (lo == hi) says nothing about which edge was scanned over
    gid = _with_group(bdir, grid_eV=(11200.0, 11200.0)); b = M.load(bdir); g = _group(b, gid)
    assert AD.scanned_ranges(b, g) == [] and AD.edge_not_scanned(b, group=g, element="Pt", edge="L3") == []
    key = next(r["run_key"] for r in b["runs"] if r["run_id"] == "run-001")
    entry = _scanned_edge_entry(b, key)   # the importer's own wording, its range then narrowed to one energy
    assert "from 11000 to 11500 eV" in entry["literal"]
    entry["literal"] = entry["literal"].replace("from 11000 to 11500 eV", "from 11000 to 11000 eV")
    assert AD.scanned_range_of(entry) is None
    b["experiment"].setdefault("element_evidence", []).append(entry)
    assert AD.edge_not_scanned(b, group=g, element="Pt", edge="L3") == []


def test_a_reading_equal_to_the_value_the_question_showed_is_not_set_against_its_correction(bdir):
    # final review M-7 (Settled 1): the clock-time start, converted, shows the same instant the epoch line states;
    # correcting it is a correction of the value the question showed, so the epoch line is not quoted back
    b = M.load(bdir); d4, e2 = _start(b, "run-001", local=True), _start(b, "run-001", local=False)
    assert AD.same_answer("timestamps.acquired_start_utc", e2["value"], "2099-12-31T16:10:00-08:00")
    d4["value"] = "2099-12-31T16:10:00-08:00"          # the value the question showed, one instant with the epoch's
    assert AD.contradicts_files(b, kind="candidate", obj=d4, decision="correct", value="2100-03-05T00:00:00Z") == []
    # a file reading the question did not show still speaks, and only it is quoted
    other = {"candidate_id": "cand-9301", "run_id": "run-001", "target_field_path": "timestamps.acquired_start_utc",
             "value": "2100-01-01T05:00:00Z", "observed_literals": [],
             "evidence": [{"relative_path": "SYN_log_001.txt", "locator": "line 7", "literal_value": None,
                           "method": "deterministic_parser", "relation": "supports"}]}
    b["candidates"].append(other)
    [d] = AD.contradicts_files(b, kind="candidate", obj=d4, decision="correct", value="2100-03-05T00:00:00Z")
    assert [e["candidate_id"] for e in d.evidence] == ["cand-9301"] and d.statement.startswith("SYN_log_001.txt")
