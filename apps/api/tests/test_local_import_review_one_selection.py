"""Loop 3 of the 2 Dec 2026 audit (the real IrOxBase beamtime, outputs never committed). Four findings, each pinned
here on SYNTHETIC data only (the multi-operator corpus ZZ1, ZZ2, ZZ3; the names are fake):

1. ``review --json`` and the review page disagreed (the page's "Left for you" named two curves, the JSON a third; its
   ``next`` said the yes approves 87 curves while ``--accept`` approved 74): ONE selection now feeds both, and the
   counts equal what ``--accept --apply`` records.
2. A logbook remark the processing carried out was still asked twice (a remark decision and a warned curve): its cell
   ran over two lines, so its scan note one line down was not linked; and the inferred-note warning that IS that
   remark was asked again. One fact, at most one decision.
3. "Most scans dropped" warned though every drop came from the logbook itself: stated, not asked.
4. The optional fields no record needs (cell type, pH, data owner) are ONE "add if you know" block
   (``optional_additions``), never a question each.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from isaac_api.local_import import bundle as B
from isaac_api.local_import import mutations as M
from isaac_api.local_import import records as R
from isaac_api.local_import import review as RV
from isaac_api.local_import import review_page as RP
from isaac_api.local_import.processing import engine_xas as EX

import test_local_import_review_page as RPT
from test_local_import_remark_decisions import (  # noqa: F401 - fixtures
    BY, _curve, _no_answer_memory, _remark, _scan_note, _state, taken)
from tests_support_records import pristine_bundle  # noqa: F401


def _page_decision(data: dict, kind: str) -> dict | None:
    return next((d for d in data["decisions"] if d["kind"] == kind), None)


def _yes_count(next_line: str) -> int:
    m = re.search(r"approve (\d+) processed curve", next_line)
    return int(m.group(1)) if m else 0


# --- 1. one selection: JSON = page = approvals ----------------------------------------------------------------------


def test_the_json_the_page_and_the_yes_are_one_selection_of_curves(taken):
    bdir, groups = taken
    # a curve with a hard caveat (waits, out of its record), a curve with a QC warn only (the yes keeps it, said), a
    # clean curve, and a curve whose record carries a remark the processing did not carry out (its own decision)
    RPT._add_curve(bdir, groups["run-003"], verdict="pass", flags=("no_energy_reference",), rid="p-3")
    RPT._add_curve(bdir, groups["run-007"], verdict="warn", rid="p-7")
    _curve(bdir, groups["run-002"], "p-2", "run-002")
    _remark(bdir, ["run-001"], "SYNTHETIC: the cell leaked badly", 90, "dq-901")
    _curve(bdir, groups["run-001"], "p-1", "run-001")
    R.build_records(bdir)
    out = RV.review(bdir)
    data = RP.page_data(bdir)
    label = {g: RPT._rec(data, g)["title"]["label"] for g in groups.values()}

    # what waits (the page's "Left for you" curve decision) is what the JSON lists as waiting
    assert out["curves_waiting"]["result_ids"] == ["p-3"]
    assert out["curves_waiting"]["records"] == [label[groups["run-003"]]] == [w["label"] for w in data["curves_waiting"]]
    assert _page_decision(data, "curve_warned")["measurements"] == out["curves_waiting"]["records"]
    assert "does not approve it" in out["curves_waiting"]["ask"]
    # what the yes keeps with a warning is the same on both
    assert out["warned_curves"]["result_ids"] == ["p-7"]
    assert out["warned_curves"]["records"] == [w["label"] for w in data["end_yes"]["warned"]]
    # the remarked curve is its own decision on both, never in the yes
    assert out["curves_one_by_one"]["result_ids"] == ["p-1"]
    assert [d["result_ids"] for d in out["remark_decisions"]] == [["p-1"]]
    assert label[groups["run-001"]] not in data["end_yes"]["curves"]
    # `next` says how many curves the yes approves: exactly what --accept records, and what the page says
    n = _yes_count(out["next"])
    assert n == 2 == len(data["end_yes"]["curves"])
    done = RV.accept(bdir, by=BY, listing=out["listing"], apply=True)
    assert sorted(done["curves_approved"]) == ["p-2", "p-7"] and len(done["curves_approved"]) == n
    assert f"approve {n} processed curves" in done["statement"]
    assert _state(bdir, "p-1") != B.STATE_SCIENTIST_CONFIRMED and _state(bdir, "p-3") != B.STATE_SCIENTIST_CONFIRMED
    # the plain text says the waiting curve with its ask
    text = RV.render(out)
    assert "Curves with a warning, out of their records (1" in text and out["curves_waiting"]["ask"] in text


# --- 2. one fact, at most one decision -------------------------------------------------------------------------------

#: a logbook Notes cell over two lines, as the real one is: the row is located at its first line, the scan note the
#: reading pass made of its instruction at the second
TWO_LINE_REMARK = ("SYNTHETIC: After 1500mV CV\nTake 3 scans per spot to account for CV time, probably need to discard "
                   "first 2 scans or so.")
SECOND_LINE_QUOTE = "probably need to discard first 2 scans or so."


def _two_line(bdir: Path, gid: str, *, note_line: int) -> None:
    _remark(bdir, ["run-002"], TWO_LINE_REMARK, 90, "dq-990")
    note = _scan_note(bdir, ["run-002"], scans=[3], action="start_from", quote=SECOND_LINE_QUOTE, line=note_line,
                      strength="inferred")
    _curve(bdir, gid, "p-2", "run-002", note=note, dropped=[1, 2])
    b = M.load(bdir)
    r = RPT._result(b, "p-2")
    r["qc"] = {"metrics": {}, "verdict": "warn", "reasons": ["logbook_inferred_note_applied"]}
    r["protocol_id"] = "isaac.xas.v1"
    M.save_bundle(bdir, b)


def test_a_two_line_remark_the_processing_carried_out_is_said_in_the_yes_and_asked_nowhere(taken):
    bdir, groups = taken
    gid = groups["run-002"]
    _two_line(bdir, gid, note_line=91)
    R.build_records(bdir)
    out = RV.review(bdir)
    [curve] = [c for c in out["curves"] if c["result_id"] == "p-2"]
    assert curve["remarks_done"][0]["done"] == "done: scans 1 and 2 left out" and "remarks" not in curve
    assert not out.get("remark_decisions") and "curves_one_by_one" not in out
    # its warning IS the remark: said beside it in the yes, not a warned curve as well
    assert "warned_curves" not in out and "warnings" not in curve and curve["warnings_stated"]
    data = RP.page_data(bdir)
    rec = RPT._rec(data, gid)
    assert rec["title"]["label"] in data["end_yes"]["curves"] and not data["end_yes"]["warned"]
    assert not [d for d in data["decisions"] if d["kind"] in ("curve_remark", "curve_warned")]
    assert _yes_count(out["next"]) == len(data["end_yes"]["curves"])
    done = RV.accept(bdir, by=BY, listing=out["listing"], apply=True)
    assert "p-2" in done["curves_approved"]
    approval = next(d for d in M.load(bdir)["scientist_decisions"]
                    if d["target"] == {"kind": "processing_result", "id": "p-2"})
    assert approval["qc_note"] and "Kept in the end review" in approval["qc_note"]  # the warning is still recorded


def test_a_scan_note_beyond_the_remarks_own_lines_is_another_lines_reading_and_stays_a_decision(taken):
    bdir, groups = taken
    _two_line(bdir, groups["run-002"], note_line=92)
    R.build_records(bdir)
    out = RV.review(bdir)
    [d] = out["remark_decisions"]
    assert d["result_ids"] == ["p-2"]


def test_an_inferred_note_not_carried_out_for_a_remark_stays_a_warned_curve(taken):
    """The inferred-note warning is the remark only when its note is that remark's: with no remark at all it stays a
    warned curve the yes keeps (unchanged)."""
    bdir, groups = taken
    note = _scan_note(bdir, ["run-002"], scans=[3], action="start_from", quote=SECOND_LINE_QUOTE, line=91,
                      strength="inferred")
    _curve(bdir, groups["run-002"], "p-2", "run-002", note=note, dropped=[1, 2])
    b = M.load(bdir)
    r = RPT._result(b, "p-2")
    r["qc"] = {"metrics": {}, "verdict": "warn", "reasons": ["logbook_inferred_note_applied"]}
    r["protocol_id"] = "isaac.xas.v1"
    M.save_bundle(bdir, b)
    R.build_records(bdir)
    out = RV.review(bdir)
    assert out["warned_curves"]["result_ids"] == ["p-2"]


# --- 3. drops the logbook states are not a warning -------------------------------------------------------------------


def _row(scan: int, decision: str, *reasons: dict, by: str = "rule") -> dict:
    return {"scan_id": f"ZZ2_SYNTH_{scan:03d}", "run": "ZZ2_SYNTH", "scan": scan, "decision": decision,
            "decided_by": by, "reasons": list(reasons)}


STATED = {"source": "logbook", "code": "logbook_start_from", "strength": "stated", "quote": "SYNTHETIC: start from 5"}
INFERRED = {"source": "logbook", "code": "logbook_exclude", "strength": "inferred", "quote": "SYNTHETIC: probably"}
SHAPE = {"source": "screening", "code": "shape"}


def _table(rows: list[dict]) -> dict:
    return {"rows": rows, "counts": {"kept": sum(r["decision"] == "keep" for r in rows),
                                     "dropped": sum(r["decision"] == "drop" for r in rows)}}


def test_most_scans_dropped_every_one_by_the_logbook_is_said_not_flagged():
    rows = [_row(1, "drop", STATED, {"source": "alignment", "code": "no_energy_reference"}), _row(2, "drop", STATED),
            _row(3, "drop", STATED), _row(4, "drop", STATED), _row(5, "keep"), _row(6, "keep"), _row(7, "keep"),
            _row(8, "drop", {**STATED, "code": "logbook_exclude"})]
    flag, said = EX.most_scans_dropped(_table(rows))
    assert flag is False and said and "5 of the 8 scans were left out" in said and "logbook states it" in said


@pytest.mark.parametrize("odd", ["a_rule_drop", "an_inferred_note", "a_scientists_drop"])
def test_most_scans_dropped_with_any_drop_the_logbook_does_not_state_still_warns(odd):
    other = {"a_rule_drop": _row(4, "drop", SHAPE), "an_inferred_note": _row(4, "drop", INFERRED),
             "a_scientists_drop": _row(4, "drop", STATED, by="scientist")}[odd]
    rows = [_row(1, "drop", STATED), _row(2, "drop", STATED), _row(3, "drop", STATED), other, _row(5, "keep"),
            _row(6, "keep")]
    assert EX.most_scans_dropped(_table(rows)) == (True, None)


def test_fewer_drops_than_keeps_is_no_flag_and_no_statement():
    rows = [_row(1, "drop", SHAPE), _row(2, "keep"), _row(3, "keep")]
    assert EX.most_scans_dropped(_table(rows)) == (False, None)


# --- 4. the optional additions: one block, never a question each -----------------------------------------------------


def _in_situ(gid: str, *fields: tuple[str, str, str]) -> dict:
    return {"code": R.IN_SITU_WARNING, "group_id": gid, "needs": fields[0][0], "targets": [],
            "fields": [{"path": p, "word": w, "targets": [f"cand-{gid}"],
                        "command": f'isaac bundle decide <bundle_dir> --question {q} --decision correct --by "<your name>"'}
                       for p, w, q in fields]}


def _composed(gid: str, comp: dict, owner: bool = False) -> tuple:
    fields = {"attribution.contributors": {"value": [{"name": "Zz Fake", "role": "data_owner"}]}} if owner else {}
    return gid, {"fields": fields}, comp


def test_the_optional_fields_are_one_block_with_their_question_ids_and_record_counts(monkeypatch):
    monkeypatch.setattr(R, "with_question_commands", lambda bundle, warnings, payload=None: warnings)
    cell, ph = ("context.electrochemistry.cell_type", "cell type"), ("context.electrochemistry.pH", "pH")
    composed = [
        _composed("rg-zz1", {"warnings": [_in_situ("rg-zz1", (*cell, "Q-00000000a1"), (*ph, "Q-00000000b1"))]}),
        _composed("rg-zz2", {"warnings": [_in_situ("rg-zz2", (*cell, "Q-00000000a2"), (*ph, "Q-00000000b2"))]}),
        # a field the record NEEDS is asked as such, never offered here
        _composed("rg-zz3", {"warnings": [_in_situ("rg-zz3", (*cell, "Q-00000000a3"))],
                             "missing_required": [{"path": cell[0]}]}, owner=True),
    ]
    oa = RV.optional_additions({}, composed)
    assert oa["blocks_nothing"] is True and "Optional" in oa["ask"] and "one by one" in oa["ask"]
    by = {it["field"]: it for it in oa["items"]}
    assert by["cell type"]["records"] == 2 and by["cell type"]["question_ids"] == ["Q-00000000a1", "Q-00000000a2"]
    assert by["pH"]["records"] == 2 and by["pH"]["question_ids"] == ["Q-00000000b1", "Q-00000000b2"]
    assert "--question Q-00000000a1" in by["cell type"]["example"]
    assert by["data owner"]["records"] == 2 and by["data owner"]["question_ids"] == []  # rg-zz3 names one
    assert by["data owner"]["portal_warning"] == "NO_DATA_OWNER"
    assert oa["questions_total"] == 4 and oa["records"] == 2  # rg-zz3 lacks no optional field


def test_the_review_and_the_page_show_the_block_and_it_asks_and_holds_nothing(taken, monkeypatch):
    bdir, groups = taken
    _curve(bdir, groups["run-002"], "p-2", "run-002")
    R.build_records(bdir)
    before = RV.review(bdir)
    page_before = RP.page_data(bdir)
    block = {"ask": RV.OPTIONAL_ADDITIONS_ASK.format(what="the cell type"), "blocks_nothing": True, "records": 1,
             "questions_total": 1, "items": [{"field": "cell type", "path": "context.electrochemistry.cell_type",
                                              "records": 1, "group_ids": [groups["run-002"]],
                                              "question_ids": ["Q-00000000a1"], "example": None}]}
    monkeypatch.setattr(RV, "optional_additions", lambda bundle, composed, payload=None: block)
    out = RV.review(bdir)
    assert out["optional_additions"] == block
    # outside the listing: the same digest and the same `next`, so the yes binds nothing more
    assert out["listing"] == before["listing"] and out["next"] == before["next"]
    assert "Add if you know (optional" in RV.render(out)
    data = RP.page_data(bdir)
    assert data["optional_additions"] == block
    assert [d["kind"] for d in data["decisions"]] == [d["kind"] for d in page_before["decisions"]]  # not a question
    page = " ".join(RP.visible_text(RP.render_page(data)).split())
    box = page[page.index("Add if you know (optional)"):]
    assert "cell type" in box and "nothing waits on them" in box
    assert "Q-00000000a1" not in page  # the page names no ids


def test_a_done_remark_whose_words_name_other_scans_keeps_its_warning(taken):
    """Review of loop 3: "discard the first scan" carried out as an inferred start_from 3 (scans 1 and 2 dropped) is
    NOT the remark done: its words name scan 1 only, so the inferred reading's warning stays and the yes keeps it
    with the warning rather than stating it as done."""
    bdir, groups = taken
    gid = groups["run-002"]
    text = "SYNTHETIC: probably need to discard the first scan."
    _remark(bdir, ["run-002"], text, 90, "dq-990")
    note = _scan_note(bdir, ["run-002"], scans=[3], action="start_from", quote=text, line=90, strength="inferred")
    _curve(bdir, gid, "p-2", "run-002", note=note, dropped=[1, 2])
    b = M.load(bdir)
    r = RPT._result(b, "p-2")
    r["qc"] = {"metrics": {}, "verdict": "warn", "reasons": ["logbook_inferred_note_applied"]}
    r["protocol_id"] = "isaac.xas.v1"
    M.save_bundle(bdir, b)
    R.build_records(bdir)
    out = RV.review(bdir)
    [curve] = [c for c in out["curves"] if c["result_id"] == "p-2"]
    assert "warnings_stated" not in curve and curve.get("warnings")
    assert out.get("warned_curves", {}).get("total") or out.get("curves_waiting", {}).get("total") \
        or out.get("remark_decisions")


def test_the_scans_a_remark_names():
    from isaac_api.local_import.remark_review import stated_scans

    assert stated_scans("Take 3 scans per spot, probably need to discard first 2 scans or so.") == {1, 2}
    assert stated_scans("Discard the first scan - potential was not applied") == {1}
    assert stated_scans("discard scans 1 and 2") == {1, 2} and stated_scans("drop scans 1-3") == {1, 2, 3}
    assert stated_scans("Take 3 scans per spot") is None and stated_scans("odd") is None
    assert stated_scans("discard the first scan, or scans 1 and 2") is None  # two sets: no one statement


def test_only_the_cell_type_and_ph_wait_as_optional_in_situ_facts():
    """Review of loop 3: the electrolyte and the control mode (which makes the set-point required) are no optional
    facts; the in-situ warning's other fields are still asked as before."""
    from isaac_api.local_import import bundle as B
    from isaac_api.local_import import records as R

    assert RV.OPTIONAL_ADDITION_PATHS == {"context.electrochemistry.cell_type", "context.electrochemistry.pH"}
    in_situ = {p for p, _ in R.IN_SITU_FIELDS}
    assert "context.electrochemistry.electrolyte.name" in in_situ - RV.OPTIONAL_ADDITION_PATHS
    assert B.CONTROL_MODE_PATH in in_situ - RV.OPTIONAL_ADDITION_PATHS
