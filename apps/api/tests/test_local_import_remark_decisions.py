"""The logbook remarks at the end review (2 Dec 2026, ``remark_review``): a remark the processing already carried out
goes into the one yes, shown as done; every other remark is ONE decision over all the records it is on, answered with
one command. Synthetic data only (the multi-operator corpus: ZZ1, ZZ2, ZZ3; names such as Quillfeather are fake)."""

from __future__ import annotations

import hashlib
import json
import shlex
import shutil
from pathlib import Path

import pytest

from isaac_api.local_import import bundle as B
from isaac_api.local_import import cli
from isaac_api.local_import import mutations as M
from isaac_api.local_import import records as R
from isaac_api.local_import import remark_review as RR
from isaac_api.local_import import review as RV
from isaac_api.local_import import review_page as RP

import test_local_import_review_page as RPT
from tests_support_records import pristine_bundle  # noqa: F401

BY = "Quillfeather Test"
NOTES = "2099 SYNTHETIC semantics notes.txt"
DISCARD_FIRST = "SYNTHETIC: Discard the first scan - potential wasn't applied"


@pytest.fixture(autouse=True)
def _no_answer_memory(monkeypatch, tmp_path):
    monkeypatch.setenv("ISAAC_ANSWER_MEMORY", "off")


@pytest.fixture()
def taken(pristine_bundle, tmp_path):
    """The corpus grouped, with run-007's group made clean: four groups taken by rule (runs 001, 002, 003, 007)."""
    bdir = tmp_path / "b"
    shutil.copytree(pristine_bundle, bdir)
    assert cli.main(["bundle", "group", str(bdir)]) == 0
    RPT._make_clean(bdir)
    b = M.load(bdir)
    groups = {}
    for rid in ("run-001", "run-002", "run-003", "run-007"):
        g = RPT._group_of(b, rid)
        assert g.get(B.TAKEN_KEY), rid
        groups[rid] = g["group_id"]
    return bdir, groups


def _src(b: dict) -> str:
    return next(s["source_id"] for s in b["sources"] if s["relative_path"] == NOTES)


def _stem(b: dict, rid: str) -> str:
    return next(r["stem"] for r in b["runs"] if r["run_id"] == rid)


def _remark(bdir: Path, run_ids, text: str, line: int, note_id: str) -> None:
    b = M.load(bdir)
    b["data_quality_notes"].append({"note_id": note_id, "text": text, "run_ids": list(run_ids), "source_id": _src(b),
                                    "locator": f"line {line} table 9 row 1 column `Notes` (file number 99)",
                                    "label": "Data Quality Note", "writes_qc_status": False,
                                    "legacy_number_shared": False, "value_state": "source_recorded"})
    M.save_bundle(bdir, b)


def _scan_note(bdir: Path, run_ids, *, scans, quote: str, line: int, action: str = "exclude",
               strength: str = "stated") -> dict:
    b = M.load(bdir)
    note = {"scan_note_id": "sn-" + hashlib.sha256(f"{run_ids}{scans}{quote}{line}".encode()).hexdigest()[:16],
            "run_ids": sorted(run_ids), "action": action, "scans": list(scans),
            "reason": "SYNTHETIC: potential was not applied during the first scan", "source_path": NOTES,
            "source_id": _src(b), "locator": f"line {line}", "quote": quote, "strength": strength,
            "reasoning": "SYNTHETIC", "finding_id": "f-1", "model": {"model_id": "synthetic"},
            "authority": "ai_reading", "recorded_utc": "2026-12-01T10:00:00Z"}
    b.setdefault("scan_notes", []).append(note)
    M.save_bundle(bdir, b)
    return note


def _curve(bdir: Path, gid: str, rid: str, run_id: str, *, note: dict | None = None, dropped=(),
           override_keep=()) -> dict:
    """A synthetic processing result for ``gid`` (two scans of ``run_id``), with the logbook block isaac.xas.v1 writes:
    ``note``'s scans dropped by the scan rule (``dropped``), unless the scientist kept them (``override_keep``)."""
    res = RPT._add_curve(bdir, gid, rid=rid)
    b = M.load(bdir)
    stem = _stem(b, run_id)
    block = {"available": True, "state": "notes", "notes": [], "statement": "synthetic"}
    if note is not None:
        block["notes"].append({"scan_note_id": note["scan_note_id"], "run": stem, "action": note["action"],
                               "scans": note["scans"], "reason": note["reason"], "quote": note["quote"],
                               "source": None, "strength": note["strength"], "drops": sorted(dropped),
                               "applied": True})
    rows = []
    for n in (1, 2):
        reasons = ([{"source": "logbook", "code": f"logbook_{note['action']}", "strength": note["strength"],
                     "said": f"logbook ({note['strength']}): {note['reason']}", "quote": note["quote"], "where": None}]
                   if note is not None and n in dropped else [])
        decision = "keep" if n in override_keep or not reasons else "drop"
        rows.append({"scan_id": f"{stem}_{n:03d}", "file": f"{stem}_{n:03d}.dat", "run": stem, "scan": n,
                     "decision": decision, "decided_by": "scientist" if n in override_keep else "rule",
                     "rule_decision": "drop" if reasons else "keep", "reasons": reasons, "notes": [],
                     "merged": decision == "keep"})
    for r in b["processing_results"]:
        if r["result_id"] == rid:
            r["logbook_notes"] = block
            r["scan_decisions"] = {"rule_id": "isaac.xas.scan_decision.v1", "rows": rows}
            res = r
    M.save_bundle(bdir, b)
    every = [r for r in b["processing_results"]]
    (bdir / "processing" / "processing_results.json").write_text(json.dumps(
        {"created_utc": "2026-11-27T10:00:00Z", "processing_results": every}))
    return res


def _state(bdir: Path, rid: str) -> str:
    return RPT._result(M.load(bdir), rid)["state"]


def _accept(bdir: Path) -> dict:
    out = RV.review(bdir)
    return RV.accept(bdir, by=BY, listing=out["listing"], apply=True)


def _filled(cmd: str, bdir: Path, **values: str) -> list[str]:
    """A command template from the review with its placeholders filled as Claude fills them."""
    cmd = cmd.replace("<bundle_dir>", str(bdir))
    for k, v in values.items():
        cmd = cmd.replace(k, v)
    assert "<" not in cmd, cmd
    args = shlex.split(cmd)
    assert args[:2] == ["isaac", "bundle"]
    return args[1:]


def _write_targets(bdir: Path, part: dict) -> None:
    path = Path(part["targets_file"].replace("<bundle_dir>", str(bdir)))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(part["targets"]) + "\n")


# --- (a) a remark the processing carried out ------------------------------------------------------------------------


def test_a_discard_first_scan_remark_the_scan_rule_carried_out_goes_in_the_one_yes_shown_as_done(taken):
    bdir, groups = taken
    gid = groups["run-001"]
    _remark(bdir, ["run-001"], DISCARD_FIRST, 90, "dq-901")
    note = _scan_note(bdir, ["run-001"], scans=[1], quote=DISCARD_FIRST, line=90)
    _curve(bdir, gid, "p-1", "run-001", note=note, dropped=[1])
    R.build_records(bdir)
    out = RV.review(bdir)
    [curve] = [c for c in out["curves"] if c["result_id"] == "p-1"]
    assert "remarks" not in curve
    [done] = curve["remarks_done"]
    assert done["text"] == DISCARD_FIRST and done["done"] == "done: scan 1 left out" and "line 90" in done["where"]
    assert not out.get("remark_decisions") and "curves_one_by_one" not in out
    text = RV.render(out)
    assert "done: scan 1 left out" in text and DISCARD_FIRST in text
    # the page: in the one yes, the remark and what was done beside it; no decision about it
    data = RP.page_data(bdir)
    rec = RPT._rec(data, gid)
    assert rec["title"]["label"] in data["end_yes"]["curves"]
    assert not [d for d in data["decisions"] if d["kind"] == "curve_remark"]
    page = " ".join(RP.visible_text(RP.render_page(data)).split())
    yes = page[page.index("Taken in by your one"):]
    assert DISCARD_FIRST in yes and "done: scan 1 left out" in yes
    # the one yes approves it like any taken curve
    _accept(bdir)
    assert _state(bdir, "p-1") == B.STATE_SCIENTIST_CONFIRMED


def test_two_scans_an_inferred_note_dropped_are_said_as_done_too(taken):
    bdir, groups = taken
    text = "SYNTHETIC: probably need to discard first 2 scans"
    _remark(bdir, ["run-002"], text, 91, "dq-902")
    note = _scan_note(bdir, ["run-002"], scans=[3], action="start_from", quote=text, line=91, strength="inferred")
    _curve(bdir, groups["run-002"], "p-2", "run-002", note=note, dropped=[1, 2])
    assert RR.done_words({"s": [1, 2]}) == "done: scans 1 and 2 left out"
    R.build_records(bdir)
    out = RV.review(bdir)
    [curve] = [c for c in out["curves"] if c["result_id"] == "p-2"]
    assert curve["remarks_done"][0]["done"] == "done: scans 1 and 2 left out" and "remarks" not in curve


def test_the_same_remark_when_the_scientist_kept_the_scan_stays_a_decision(taken):
    bdir, groups = taken
    gid = groups["run-001"]
    _remark(bdir, ["run-001"], DISCARD_FIRST, 90, "dq-901")
    note = _scan_note(bdir, ["run-001"], scans=[1], quote=DISCARD_FIRST, line=90)
    _curve(bdir, gid, "p-1", "run-001", note=note, dropped=[1], override_keep=[1])
    R.build_records(bdir)
    out = RV.review(bdir)
    [curve] = [c for c in out["curves"] if c["result_id"] == "p-1"]
    assert curve["remarks"] == [DISCARD_FIRST] and not curve.get("remarks_done")
    [d] = out["remark_decisions"]
    assert d["result_ids"] == ["p-1"] and d["remark"] == DISCARD_FIRST
    assert out["curves_one_by_one"]["result_ids"] == ["p-1"]
    _accept(bdir)
    assert _state(bdir, "p-1") != B.STATE_SCIENTIST_CONFIRMED  # the one yes never approves a decision's curve


@pytest.mark.parametrize("case", ["no_scan_note", "another_line", "more_than_scans", "a_flag", "full_line_quote"])
def test_a_remark_not_linked_to_a_scan_the_processing_dropped_stays_a_decision(taken, case):
    bdir, groups = taken
    text = (DISCARD_FIRST + "; the cell leaked" if case == "more_than_scans" else
            "SYNTHETIC: Discard the first scan, then the cell leaked badly" if case == "full_line_quote" else DISCARD_FIRST)
    _remark(bdir, ["run-001"], text, 90, "dq-901")
    note = None
    if case != "no_scan_note":
        note = _scan_note(bdir, ["run-001"], scans=[] if case == "a_flag" else [1],
                          action="flag" if case == "a_flag" else "exclude",
                          quote=text if case == "full_line_quote" else DISCARD_FIRST,
                          line=95 if case == "another_line" else 90)
    _curve(bdir, groups["run-001"], "p-1", "run-001", note=note, dropped=[] if case == "a_flag" or note is None else [1])
    R.build_records(bdir)
    out = RV.review(bdir)
    [d] = out["remark_decisions"]
    assert d["result_ids"] == ["p-1"], case


# --- (b) one decision per remark --------------------------------------------------------------------------------------


def _row(i: int, sample: str | None, *remarks: tuple[str, str]) -> dict:
    return {"group_id": f"rg-{i:02d}", "result_id": f"p-{i:02d}", "record": f"ZZ9_{i:02d}", "sample": sample,
            "remarks": [{"text": t, "where": f"{NOTES}, line {n.split('-')[1]}", "note_id": n} for t, n in remarks]}


def test_ten_records_of_one_sample_with_bad_and_did_not_work_are_one_decision_with_one_command_each_way():
    rows = [_row(i, "ZZ9 synthetic", ("bad", "dq-3"), ("did not work!", "dq-4")) for i in range(1, 11)]
    rows.append(_row(11, "ZZ8 synthetic", ("SYNTHETIC: the potentiostat went a bit crazy and did 2.5V", "dq-7")))
    rows.append(_row(12, "ZZ8 synthetic", ("BAD ", "dq-8")))  # the same words on another sample: its own decision
    ds = RR.decisions(rows)
    assert len(ds) == 3
    big = ds[0]
    assert big["result_ids"] == [f"p-{i:02d}" for i in range(1, 11)]
    assert big["group_ids"] == [f"rg-{i:02d}" for i in range(1, 11)] and big["sample"] == "ZZ9 synthetic"
    assert big["ask"].startswith("10 records of ZZ9 synthetic carry the logbook remarks “bad” (")
    assert "“did not work!”" in big["ask"] and "leave them out?" in big["ask"] and "QC status in your words" in big["ask"]
    assert big["where"] == f"{NOTES}, line 3"
    for key in ("keep_command", "leave_out_command"):
        assert big[key].count("isaac bundle decide") == 1 and "--targets-file" in big[key]
    assert "--decision approve" in big["keep_command"] and "--qc-status" in big["keep_command"]
    assert "--qc-note" in big["keep_command"] and "--decision reject" in big["leave_out_command"]
    assert all("--expected-version <bundle_version>" in big[k] for k in ("keep_command", "leave_out_command"))
    assert big["keep"]["targets"] == big["result_ids"] and big["leave_out"]["targets"] == big["group_ids"]
    assert big["keep"]["targets_file"].startswith("<bundle_dir>-notes/")
    lone = next(d for d in ds if d["result_ids"] == ["p-11"])
    assert lone["ask"].startswith("1 record of ZZ8 synthetic carries the logbook remark “SYNTHETIC: the potentiostat")
    assert "keep it (its curve approved" in lone["ask"] and "leave it out?" in lone["ask"]
    assert next(d for d in ds if d["result_ids"] == ["p-12"])["remark"] == "BAD"
    # stable ids: the same remarks on the same records give the same decision (and targets file)
    assert [d["decision_id"] for d in RR.decisions(rows)] == [d["decision_id"] for d in ds]


def test_the_same_remark_row_joins_records_of_different_samples_and_a_record_is_in_one_decision_only():
    rows = [_row(1, "ZZ1", ("bad", "dq-3")), _row(2, "ZZ2", ("bad", "dq-3")), _row(3, None, ("bad", "dq-5")),
            _row(4, None, ("bad", "dq-6")), _row(5, "ZZ1", ("bad", "dq-3"), ("leaked", "dq-9"))]
    ds = RR.decisions(rows)
    ids = [r for d in ds for r in d["result_ids"]]
    assert sorted(ids) == sorted(set(ids)) and len(ids) == 5
    first = next(d for d in ds if "p-01" in d["result_ids"])
    assert first["result_ids"] == ["p-01", "p-02", "p-05"] and first["sample"] is None  # two samples: none named
    assert first["ask"].startswith("3 records carry the logbook remarks “bad”")
    assert len([d for d in ds if d["result_ids"] in (["p-03"], ["p-04"])]) == 2  # no sample, other rows: apart


def test_a_lone_remark_on_one_record_is_one_decision(taken):
    bdir, groups = taken
    text = "SYNTHETIC: the potentiostat jumped and did 2.5V (max). I changed it manually back to 1.5"
    _remark(bdir, ["run-007"], text, 93, "dq-903")
    _curve(bdir, groups["run-007"], "p-7", "run-007")
    R.build_records(bdir)
    out = RV.review(bdir)
    [d] = out["remark_decisions"]
    assert d["result_ids"] == ["p-7"] and d["group_ids"] == [groups["run-007"]] and d["records"]
    assert d["ask"].startswith("1 record") and f"({NOTES}, line 93)" in d["ask"]
    text_out = RV.render(out)
    assert d["ask"] in text_out and d["keep_command"] in text_out


def _three(taken) -> tuple[Path, dict, dict]:
    bdir, groups = taken
    _remark(bdir, ["run-001", "run-002", "run-003"], "SYNTHETIC: did not work!", 94, "dq-904")
    for i, rid in enumerate(("run-001", "run-002", "run-003"), 1):
        _curve(bdir, groups[rid], f"p-{i}", rid)
    R.build_records(bdir)
    out = RV.review(bdir)
    [d] = out["remark_decisions"]
    assert d["result_ids"] == ["p-1", "p-2", "p-3"]
    return bdir, groups, d


def test_the_keep_command_approves_every_curve_of_the_decision_with_the_qc_status_and_note(taken):
    bdir, _groups, d = _three(taken)
    _accept(bdir)  # the one yes first: it leaves the decision's curves alone
    assert {_state(bdir, f"p-{i}") for i in (1, 2, 3)} == {"candidate_extracted"}
    [d] = RV.review(bdir)["remark_decisions"]  # the yes moved the bundle_version: the review is read again
    _write_targets(bdir, d["keep"])
    args = _filled(d["keep_command"], bdir, **{"<valid|compromised|failed>": "compromised",
                                               "<the scientist's words>": "SYNTHETIC potentiostat trouble",
                                               "<your name>": BY})
    assert cli.main(args) == 0
    b = M.load(bdir)
    for i in (1, 2, 3):
        assert RPT._result(b, f"p-{i}")["state"] == B.STATE_SCIENTIST_CONFIRMED
    mine = [x for x in b["scientist_decisions"] if x["target"]["id"] in {"p-1", "p-2", "p-3"}]
    assert len(mine) == 3 and {x.get("qc_status") for x in mine} == {"compromised"}
    R.build_records(bdir)
    assert not RV.review(bdir).get("remark_decisions")  # decided: no longer asked


def test_the_leave_out_command_leaves_every_record_of_the_decision_out(taken):
    bdir, groups, d = _three(taken)
    _write_targets(bdir, d["leave_out"])
    args = _filled(d["leave_out_command"], bdir, **{"<the scientist's words>": "SYNTHETIC: left out", "<your name>": BY})
    assert cli.main(args) == 0
    b = M.load(bdir)
    status = {g["group_id"]: g["status"] for g in b["record_groups"]}
    assert all(status[groups[r]] == B.STATE_REJECTED for r in ("run-001", "run-002", "run-003"))
    assert status[groups["run-007"]] != B.STATE_REJECTED
    R.build_records(bdir)
    out = RV.review(bdir)
    assert not out.get("remark_decisions") and {c["result_id"] for c in out["curves"]} <= {"p-7"}


def test_the_page_shows_each_remark_as_one_numbered_decision_with_its_quote_place_and_plots(taken):
    bdir, groups, d = _three(taken)
    text = "SYNTHETIC: the potentiostat jumped to 2.5V"
    _remark(bdir, ["run-007"], text, 93, "dq-903")
    _curve(bdir, groups["run-007"], "p-7", "run-007")
    R.build_records(bdir)
    data = RP.page_data(bdir)
    ds = [x for x in data["decisions"] if x["kind"] == "curve_remark"]
    assert len(ds) == 2
    big = next(x for x in ds if len(x["measurements"]) == 3)
    assert len(big["pictures"]) == 2 and all(p.get("svg") or p.get("plot") for p in big["pictures"])
    quotes = [q for e in big["evidence"] for q in e["quotes"]]
    assert quotes == [{"quote": "SYNTHETIC: did not work!", "where": f"{NOTES}, line 94", "note": None}]
    assert any("keep" in s for s in big["say"]) and any("leave" in s and "out" in s for s in big["say"])
    assert data["end_yes"]["curves"] == [] or all(lab not in data["end_yes"]["curves"] for lab in big["measurements"])
    page = " ".join(RP.visible_text(RP.render_page(data)).split())
    head = page[page.index("Left for you"):page.index("What the records say")]
    assert "SYNTHETIC: did not work!" in head and f"{NOTES}, line 94" in head and text in head
    assert "To answer, say for example" in head and "3 records" in head
    assert head.count("carr") >= 2  # each remark its own item


# --- A: a curve whose scans an INFERRED logbook note left out is taken like a warned curve ----------------------------

INFERRED = "SYNTHETIC: probably need to discard first 2 scans or so"


def _inferred_curve(bdir: Path, gid: str, rid: str, run_id: str, *, line: int = 91, remark: bool = False,
                    text: str = INFERRED, quote: str | None = None) -> dict:
    """``run_id``'s curve with scans 1 and 2 left out on an inferred start-from-3 note (as isaac.xas.v1 marks it: QC
    warn, ``logbook_inferred_note_applied``)."""
    if remark:
        _remark(bdir, [run_id], text, line, "dq-99" + rid[-1])
    note = _scan_note(bdir, [run_id], scans=[3], action="start_from", quote=quote or text, line=line, strength="inferred")
    _curve(bdir, gid, rid, run_id, note=note, dropped=[1, 2])
    b = M.load(bdir)
    r = RPT._result(b, rid)
    r["qc"] = {"metrics": {}, "verdict": "warn", "reasons": ["logbook_inferred_note_applied"]}
    r["protocol_id"] = "isaac.xas.v1"  # its scan-decision table is the one set_scan_decision overrides
    M.save_bundle(bdir, b)
    return RPT._result(M.load(bdir), rid)


def test_a_curve_whose_only_flag_is_an_inferred_logbook_note_is_taken_as_a_warned_curve_said_in_words(taken):
    bdir, groups = taken
    r = _inferred_curve(bdir, groups["run-002"], "p-2", "run-002")
    assert r[B.TAKEN_KEY]["rule_id"] == B.CURVE_WARNED_RULE_ID and B.curve_colour(r) == B.COLOUR_YELLOW
    assert "logbook_inferred_note_applied" in r["qc"]["reasons"]  # the flag stays visible
    R.build_records(bdir)
    out = RV.review(bdir)
    [curve] = [c for c in out["curves"] if c["result_id"] == "p-2"]
    said = (f"scans 1 and 2 left out on my reading of the logbook line “{INFERRED}” ({NOTES}, line 91)")
    assert said in curve["warning_words"] and "p-2" in out["warned_curves"]["result_ids"]
    assert "say which to leave out" in out["warned_curves"]["ask"] and said in RV.render(out)
    data = RP.page_data(bdir)
    [w] = [x for x in data["end_yes"]["warned"] if x["label"] == RPT._rec(data, groups["run-002"])["title"]["label"]]
    assert said in w["why"]
    page = " ".join(RP.visible_text(RP.render_page(data)).split())
    assert said in page
    _accept(bdir)  # the one yes covers it
    assert _state(bdir, "p-2") == B.STATE_SCIENTIST_CONFIRMED


def test_its_remark_the_inferred_note_carried_out_is_done_and_the_scientist_can_still_override(taken):
    bdir, groups = taken
    gid = groups["run-002"]
    _inferred_curve(bdir, gid, "p-2", "run-002", remark=True)
    R.build_records(bdir)
    out = RV.review(bdir)
    [curve] = [c for c in out["curves"] if c["result_id"] == "p-2"]
    assert curve["remarks_done"][0]["done"] == "done: scans 1 and 2 left out" and "remarks" not in curve
    assert not out.get("remark_decisions")
    b = M.load(bdir)
    stem = _stem(b, "run-002")
    M.decide(bdir, target_ids=[gid], decision="set_scan_decision", value={"decision": "keep", "scans": [f"{stem}_001"]},
             by=BY, orcid=None, note="SYNTHETIC: keep it")
    assert any(d["decision"] == "set_scan_decision" for d in M.load(bdir)["scientist_decisions"])


def test_an_inferred_note_with_another_hard_flag_is_still_asked(taken):
    bdir, groups = taken
    r = _inferred_curve(bdir, groups["run-002"], "p-2", "run-002")
    b = M.load(bdir)
    RPT._result(b, "p-2")["qc"]["reasons"].append("most_scans_dropped")
    M.save_bundle(bdir, b)
    assert B.TAKEN_KEY not in RPT._result(M.load(bdir), "p-2") and r


def test_a_1_29_0_bundle_whose_taken_blocks_differ_only_by_the_remark_rules_is_stale_not_invalid(taken):
    """1.30.0 raises ``TAKEN_REVISED_AT``: a 1.29.0 build stored an inferred-note curve UNTAKEN (the flag was hard) and
    a group taken WITHOUT the common-sense note of a remark only the new trouble phrases recognise. This build's
    validator does not hold that label to its derivation (STALE, never INVALID), it does hold a 1.30.0 label, and the
    next write raises the label and re-derives both blocks."""
    assert B.TAKEN_REVISED_AT == "1.31.0" and B.FORMAT_VERSION == "1.32.0" and B.taken_revised_at("1.31.0")  # 1.31.0: the filter by the I0 rate
    assert not B.taken_revised_at("1.29.0") and not B.taken_revised_at("1.27.0")
    bdir, groups = taken
    _inferred_curve(bdir, groups["run-002"], "p-2", "run-002")
    assert not CS.WRONG_PHRASES.search(CRAZY)  # recognised only by the 2 Dec 2026 phrases (TROUBLE_PHRASES, WRONG_WORDS)
    _remark(bdir, ["run-007"], CRAZY, 93, "dq-907")
    b = M.load(bdir)
    assert RPT._result(b, "p-2")[B.TAKEN_KEY]["rule_id"] == B.CURVE_WARNED_RULE_ID
    g7 = next(g for g in b["record_groups"] if g["group_id"] == groups["run-007"])
    [note] = [n for n in g7[B.TAKEN_KEY].get(B.COMMON_SENSE_KEY) or () if n.get("note_id") == "dq-907"]
    assert note["rule_id"] == B.LOGBOOK_REMARK_RULE_ID and note["text"] == CRAZY
    # what a 1.29.0 build stored: the curve untaken, the group taken without the note, the older label and rule set
    path = B.bundle_path(bdir)
    raw = json.loads(path.read_text())
    raw["format_version"] = "1.29.0"
    raw["fill_rule_set"] = 9
    next(r for r in raw["processing_results"] if r["result_id"] == "p-2").pop(B.TAKEN_KEY)
    g = next(g for g in raw["record_groups"] if g["group_id"] == groups["run-007"])
    kept = [n for n in g[B.TAKEN_KEY][B.COMMON_SENSE_KEY] if n.get("note_id") != "dq-907"]
    if kept:
        g[B.TAKEN_KEY][B.COMMON_SENSE_KEY] = kept
    else:
        g[B.TAKEN_KEY].pop(B.COMMON_SENSE_KEY)
    path.write_text(json.dumps(raw))
    older = json.loads(path.read_text())
    errors, _stale = B.validate_allowing_stale(older)
    assert errors == [], errors  # not INVALID
    assert B.needs_format_upgrade(older)  # STALE: this build has not yet re-derived it
    # the same blocks under a 1.30.0 label are held to this build's derivation: both differences are errors
    held = B.validate_bundle({**older, "format_version": B.FORMAT_VERSION, "fill_rule_set": B.FILL_RULE_SET})
    assert [e for e in held if "p-2" in e and B.TAKEN_KEY in e]
    assert [e for e in held if groups["run-007"] in e and B.TAKEN_KEY in e]
    # the next write raises the label and re-derives both
    M.save_bundle(bdir, M.load(bdir))
    b = M.load(bdir)
    assert b["format_version"] == B.FORMAT_VERSION and B.validate_bundle(b) == []
    assert RPT._result(b, "p-2")[B.TAKEN_KEY]["rule_id"] == B.CURVE_WARNED_RULE_ID
    g7 = next(g for g in b["record_groups"] if g["group_id"] == groups["run-007"])
    assert [n for n in g7[B.TAKEN_KEY][B.COMMON_SENSE_KEY] if n.get("note_id") == "dq-907"] == [note]


# --- B: a logbook remark that something went wrong, in a scientist's own words --------------------------------------

from isaac_api.local_import import common_sense as CS  # noqa: E402

CRAZY = ("SYNTHETIC: For some reason the potentiostat went a bit crazy and did 2.5V (max). I changed it manually back "
         "to 1.5, then to 1.55 and kept it there")


@pytest.mark.parametrize("text", [
    CRAZY, "the potentiostat did 2.5V (max)", "potential ran away", "detector overload", "signal unstable",
    "the film came off", "catalyst detached from the electrode", "no signal", "lost the beam", "beam dropped",
    "counts dropped out", "the cell broke", "something went wrong", "bubble on the window",
    "potentiostat hit the compliance limit", "spike in I0", "sample leaked", "potential went haywire"])
def test_b_a_scientists_words_for_trouble_are_a_remark(text):
    assert CS.says_went_wrong(text), text


@pytest.mark.parametrize("text", [
    "dropped the potential to 0.06 V as planned", "broke vacuum to change the sample", "sample fine", "signal stable",
    "no bubbles this time", "stepped up to 1.5 V (max of the series)", "nothing went wrong", "never ran away",
    "no signal loss", "went to OCV", "went well", "OCV, no current applied", "sample holder changed",
    "current dropped to zero after the step as expected", "saturated KCl reference", "moved to a new spot",
    "again", "FILTER 35 from here", "skip the opening sweep"])
def test_b_ordinary_logbook_words_are_not_a_remark(text):
    assert not CS.says_went_wrong(text), text


def test_b_the_crazy_potentiostat_remark_is_one_decision(taken):
    bdir, groups = taken
    _remark(bdir, ["run-007"], CRAZY, 93, "dq-903")
    _curve(bdir, groups["run-007"], "p-7", "run-007")
    R.build_records(bdir)
    [d] = RV.review(bdir)["remark_decisions"]
    assert d["result_ids"] == ["p-7"] and d["remark"] == CRAZY


# --- the independent review of 2 Dec 2026 ----------------------------------------------------------------------------

CV_REMARK = ("SYNTHETIC: After 1500mV CV Take 3 scans per spot to account for CV time, probably need to discard first 2 "
             "scans or so.")


@pytest.mark.parametrize("quote", [CV_REMARK, "probably need to discard first 2 scans or so"])
def test_c2_a_procedure_clause_does_not_block_and_the_cv_remark_on_its_inferred_note_is_done(taken, quote):
    bdir, groups = taken
    _inferred_curve(bdir, groups["run-002"], "p-2", "run-002", remark=True, text=CV_REMARK, quote=quote)
    R.build_records(bdir)
    out = RV.review(bdir)
    [curve] = [c for c in out["curves"] if c["result_id"] == "p-2"]
    assert curve["remarks_done"][0]["done"] == "done: scans 1 and 2 left out" and "remarks" not in curve
    # loop 3 of the 2 Dec 2026 audit: its only warning is the inferred note its done remark is the reading of: ONE
    # fact, said in the yes beside the curve, never also a warned curve
    assert "warned_curves" not in out and not out.get("remark_decisions")
    assert curve.get("warnings_stated") and "warnings" not in curve


@pytest.mark.parametrize("text, ok", [
    (CV_REMARK, True), (DISCARD_FIRST, True), ("Discard the first scan, then the cell leaked badly", False),
    ("Discard the first scan; sample bad", False), ("discard scans 1-3 (bubbles)", False)])
def test_c2_every_clause_that_says_trouble_or_discard_names_scans(text, ok):
    assert RR.only_scan_instructions(text) is ok


@pytest.mark.parametrize("text", [
    "no edge shift compared to OCV", "Ir L3 edge, no edge jump issues", "no signal change", "no counts lost",
    "white line intensity dropped at 1.4 V", "the signal dropped as Ir oxidised", "top-up beam dropped to 450 mA",
    "step 6 at 1.8 V (max)", "held at 1.6V (max)", "reached 2.0 V (max)", "CA at 10 mA (max)"])
def test_i1_ordinary_science_and_plans_are_not_a_remark(text):
    assert not CS.says_went_wrong(text), text


@pytest.mark.parametrize("text", [CRAZY, "the signal suddenly dropped", "beam dropped", "the beam died",
                                  "jumped to 3 V (max)", "no signal", "no problem until the cell leaked"])
def test_i1_trouble_is_still_a_remark(text):
    assert CS.says_went_wrong(text), text


def test_i2_the_ask_quotes_every_remark_it_covers_with_the_records_that_carry_it():
    rows = [_row(i, "ZZ9", ("bad", "dq-3")) for i in range(1, 5)]
    rows[3]["remarks"].append({"text": "leaked", "where": f"{NOTES}, line 9", "note_id": "dq-9"})
    rows += [_row(5, "ZZ9", ("bad", "dq-3"), *((f"remark {k}", f"dq-{20 + k}") for k in range(6)))]
    [d] = RR.decisions(rows)
    assert "more" not in d["ask"] and d["ask"].count("“") == 8
    assert f"“leaked” ({NOTES}, line 9) on ZZ9_04" in d["ask"] and "“bad” (" + NOTES + ", line 3):" not in d["ask"]
    assert f"“remark 5” ({NOTES}, line 25) on ZZ9_05" in d["ask"] and d["remark_records"]["bad"] == [
        f"ZZ9_{i:02d}" for i in range(1, 6)]
    from isaac_api.local_import import review_decisions as RD
    item = RD.remark_decision({**d, "pictures": []})
    notes = {q["quote"]: q["note"] for e in item["evidence"] for q in e["quotes"]}
    assert len(notes) == 8 and notes["bad"] is None and notes["leaked"] == "on ZZ9_04"


def test_m1_the_yes_binds_the_remarks_it_was_shown(taken):
    bdir, groups = taken
    _curve(bdir, groups["run-007"], "p-7", "run-007")
    R.build_records(bdir)
    before = RV.review(bdir)["listing"]
    _remark(bdir, ["run-007"], "SYNTHETIC: the potentiostat jumped", 93, "dq-903")
    R.build_records(bdir)
    out = RV.review(bdir)
    assert out["listing"] != before
    with pytest.raises(RV.ReviewRefused):
        RV.accept(bdir, by=BY, listing=before, apply=True)


def test_m2_a_command_from_an_older_listing_is_refused_and_records_nothing(taken):
    bdir, groups, d = _three(taken)
    assert d["bundle_version"] and f"--expected-version {d['bundle_version']}" in d["keep_command"]
    M.decide(bdir, target_ids=[groups["run-007"]], decision="reject", value=None, by=BY, orcid=None)  # the bundle moves
    _write_targets(bdir, d["keep"])
    args = _filled(d["keep_command"], bdir, **{"<valid|compromised|failed>": "valid",
                                               "<the scientist's words>": "SYNTHETIC", "<your name>": BY})
    assert cli.main(args) != 0
    assert {_state(bdir, f"p-{i}") for i in (1, 2, 3)} == {"candidate_extracted"}


def test_m3_an_older_pages_remarked_curves_are_counted_by_their_records():
    from isaac_api.local_import import review_decisions as RD
    [d] = RD.curve_decisions([], [{"label": "ZZ01", "remarks": ["the potentiostat jumped"]},
                                  {"label": "ZZ02", "remarks": ["the potentiostat jumped"]}])
    assert d["title"].startswith("2 records") and d["measurements"] == ["ZZ01", "ZZ02"]
    assert RD.remark_decision({"records": ["A", "B", "C"], "remarks": [{"text": "x", "where": "y"}]})["title"].startswith(
        "3 records")


def test_m4_the_same_remark_with_no_place_is_one_remark_of_the_decision():
    rows = [{"group_id": f"rg-{i}", "result_id": f"p-{i}", "record": f"R{i}", "sample": "ZZ",
             "remarks": [{"text": "bad", "where": None, "note_id": "dq-001"}]} for i in (1, 2)]
    [d] = RR.decisions(rows)
    assert len(d["remarks"]) == 1 and d["remarks"][0]["records"] == ["R1", "R2"] and "on R" not in d["ask"]
