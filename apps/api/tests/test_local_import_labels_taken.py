"""1.30.0: a condition label ISAAC PROPOSES from the files fills, yellow (``isaac.fill.condition_label_proposed.v1``).
SYNTHETIC fixtures only: every name, number and value is invented (the multi-operator corpus, folder ``SYN_ZZ_...``).

The owner's standing rules (29 Nov 2026, DEC-106): values worked out by a rule fill yellow and go to the end review; the
scientist's one yes confirms them and any answer replaces them; ask only what cannot be inferred or is evenly split. A
real beamtime held every record behind 10 condition-label questions whose every answer was "confirm as proposed".

* a sample id per electrode, a filter every reading states, and a cycling history whose token settles its own wording
  fill their label slot, yellow, reach the draft as ``inferred`` with the file lines they were read from, and their
  question is no longer asked (its id kept: an answer still replaces the fill);
* a bare cycling number (``after1500Cycling``: mV or cycles?) and a disagreement of the readings are still asked;
* the end review lists them under the deductions and its yes confirms them; the completeness gate passes the records
  they distinguish and still holds a record whose condition nothing carries; the export carries them and the final
  check before an upload counts them as deductions; answer memory never learns a label.
"""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

import pytest

from isaac_api.local_import import answer_memory as AM
from isaac_api.local_import import bundle as B
from isaac_api.local_import import cli
from isaac_api.local_import import completeness as CP
from isaac_api.local_import import labels as L
from isaac_api.local_import import mutations as M
from isaac_api.local_import import questions as Q
from isaac_api.local_import import records as R
from isaac_api.local_import import review as RV

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_local_import_condition_labels as T  # noqa: E402

FOLDER = T.FOLDER
#: one invented electrode (04) of the invented sample ZZ4: before cycling, after cycling to 1200 mV (the token writes the
#: unit), after "1500" cycling (a bare number: mV or cycles is the scientist's call)
CHAIN = ("11_04_ZZ4_base_beforeCycling_filter10_060mV", "14_04_ZZ4_base_after1200mVCycling_filter10_060mV",
         "17_04_ZZ4_base_after1500Cycling_filter10_060mV")
#: a second invented electrode (05) of ZZ4 at the first stage: its own id
OTHER = "20_05_ZZ4_base_beforeCycling_filter10_060mV"
BY = T.BY
RULE = B.FILL_CONDITION_LABEL_RULE_ID


def _corpus(tmp: Path) -> Path:
    src = tmp / FOLDER
    shutil.copytree(T.SEMANTICS, src)
    for n, stem in enumerate((*CHAIN, OTHER)):
        text = (src / T.TEMPLATE).read_text(encoding="utf-8").replace(T.TEMPLATE, stem)
        text = text.replace("#E 4102447200", f"#E {4102447200 + 3600 * (n + 1)}")
        (src / stem).write_text(text, encoding="utf-8")
        (src / f"{stem}_dir").mkdir()
        for dat in sorted((src / f"{T.TEMPLATE}_dir").glob("*.dat")):
            (src / f"{stem}_dir" / dat.name.replace(T.TEMPLATE, stem)).write_text(
                dat.read_text(encoding="utf-8").replace(T.TEMPLATE, stem).replace("filter=20", "filter=10"), encoding="utf-8")
    mac = src / "run01.mac"
    mac.write_text(mac.read_text(encoding="utf-8") + "".join(f"newfile {s}\n" for s in (*CHAIN, OTHER)), encoding="utf-8")
    return src


@pytest.fixture(scope="module")
def grouped_pristine(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("labels_taken")
    out = tmp / "bundle"
    assert cli.main(["import", str(_corpus(tmp)), "--out", str(out)]) == 0
    assert cli.main(["bundle", "group", str(out)]) == 0
    return out


@pytest.fixture()
def bdir(grouped_pristine, tmp_path):
    target = tmp_path / "bundle"
    shutil.copytree(grouped_pristine, target)
    return target


def _open(bdir: Path) -> dict[str, dict]:
    """The OPEN condition-label questions, by label (a history by its partition)."""
    return {(q["label"] if q["label"] != "history" else q["partition"]): q
            for q in Q.consolidate(M.load(bdir))["questions"] if q["kind"] == L.KIND}


def _run(b: dict, stem: str) -> str:
    return next(r["run_id"] for r in b["runs"] if r["stem"] == stem)


def _slot(b: dict, path: str, stem: str) -> dict | None:
    rid = _run(b, stem)
    return next((m for m in b["missing_values"] if L.is_label_slot(m) and m["target_field_path"] == path
                 and m["run_id"] == rid), None)


def _field(bdir: Path, stem: str, path: str) -> dict | None:
    return T._draft(bdir, stem)[0]["fields"].get(path)


def _gate(b: dict, bdir: Path) -> dict[str, dict]:
    reports = {g["group_id"]: R.compose_group(b, g, bdir)[1] for g in Q.live_groups(b)}
    return CP.gates(b, reports)


HISTORY_1200 = "history=after1200mvcycling"
HISTORY_1500 = "history=after1500cycling"


# --- the rule ----------------------------------------------------------------------------------------------------------


def test_the_rule_is_registered_yellow_as_a_deduction_under_1_30_0():
    assert B.FORMAT_VERSION == "1.32.0" and B.FILL_RULE_SET == 12
    assert RULE == L.FILL_RULE_ID and RULE in B.FILL_RULES and B.FILL_RULE_COLOURS[RULE] == B.COLOUR_YELLOW
    assert RULE in B.DEDUCTION_RULES and RULE not in B.GUESS_RULES
    assert B.FILL_RULES[RULE].startswith(RULE + ": ")
    assert RULE in B.bundle_schema()["$defs"]["fill"]["properties"]["rule_id"]["enum"]
    assert B.LABEL_FILL_RULES <= B.REVIEW_RULES_BY_KIND["missing_value"] and B.REVIEW_RULE_PATHS[RULE] == set(L.FILLED_LABEL_PATHS)
    assert "condition_label_proposed" in B.CHANGES_ADDED_IN["1.30.0"]


def test_only_a_history_token_that_settles_its_own_wording_fills():
    assert L.history_settled("beforeCycling") and L.history_settled("after1200mVCycling")
    assert L.history_settled("after1p5VCycling") and L.history_settled("after1stCycling")
    assert not L.history_settled("after1500Cycling") and not L.history_settled("after100cycles")
    assert not L.history_settled("fresh")


# --- what fills, and where it goes ---------------------------------------------------------------------------------------


def test_a_proposed_sample_id_filter_and_settled_history_fill_yellow_and_reach_the_draft(bdir):
    b = M.load(bdir)
    assert B.validate_bundle(b) == []
    for path, stem in ((L.SAMPLE_ID_PATH, CHAIN[0]), (L.FILTER_PATH, CHAIN[0]), (L.HISTORY_PATH, CHAIN[0]),
                       (L.HISTORY_PATH, CHAIN[1]), (L.SAMPLE_ID_PATH, OTHER)):
        m = _slot(b, path, stem)
        assert m is not None and m["value_state"] == B.STATE_FILLED and m["fill"]["rule_id"] == RULE, (path, stem)
        assert m["eligibility_for_official_record"]["eligible"] and B.is_yellow(m)
        assert L.slot_question(m) == L.question_id(L.LABEL_OF_PATH[path], None if path != L.HISTORY_PATH else
                                                   ("history=beforecycling" if stem != CHAIN[1] else HISTORY_1200))
    sid = _field(bdir, CHAIN[0], L.SAMPLE_ID_PATH)
    assert sid["value"] == f"{FOLDER}:ZZ4-04" and sid["status"] == "inferred"
    assert _field(bdir, OTHER, L.SAMPLE_ID_PATH)["value"] == f"{FOLDER}:ZZ4-05", "another electrode, another id"
    assert _field(bdir, CHAIN[0], L.FILTER_PATH)["value"] == "filter10"
    assert _field(bdir, CHAIN[0], L.HISTORY_PATH)["value"] == "before cycling"
    assert _field(bdir, CHAIN[1], L.HISTORY_PATH)["value"] == "after cycling up to 1200 mV"
    # the witness is the file-name token it came from, and the derivation names the rule: yellow
    [d] = [e for e in sid["evidence"] if e["source_type"] == "derivation"]
    assert d["rule"] == RULE and "electrode 04" in d["note"] and L.question_id("sample_id") in d["note"]
    quotes = {e["quote"] for e in sid["evidence"] if e["source_type"] == "document"}
    assert {"04", "ZZ4"} <= quotes
    hist = _field(bdir, CHAIN[1], L.HISTORY_PATH)
    assert any(e.get("quote") == "after1200mVCycling" and e["locator"].startswith("filename") for e in hist["evidence"])
    assert B.evidence_colour(sid["evidence"]) == B.COLOUR_YELLOW
    from isaac_records.draft_validator import validate_draft

    draft = T._draft(bdir, CHAIN[0])[0]
    assert not [e for e in validate_draft(draft).errors
                if any(p in str(e) for p in (L.SAMPLE_ID_PATH, L.FILTER_PATH, L.HISTORY_PATH))]


def test_a_filled_label_is_not_asked_but_its_question_keeps_its_id(bdir):
    qs = _open(bdir)
    assert "sample_id" not in qs, "every proposed electrode id is filled: nothing to ask"
    assert "history=beforecycling" not in qs and HISTORY_1200 not in qs
    every = {q["question_id"]: q for q in L.label_questions(M.load(bdir), include_answered=True)}
    sid = every[L.question_id("sample_id")]
    assert sid["filled_groups"] >= 4 and all(p.get("filled_by_rule") == RULE for p in sid["proposals"])
    assert RULE in sid["text"] and "end review" in sid["text"]
    # still asked: the tag and the follows link are never filled
    assert "tag" in qs and "follows" in qs


def test_a_bare_number_history_stays_asked_and_is_not_written(bdir):
    qs = _open(bdir)
    q = qs[HISTORY_1500]
    assert q["question_id"] == L.question_id("history", HISTORY_1500) and "say which" in q["text"]
    assert [p["first_file"] for p in q["proposals"]] == [CHAIN[2]] and "filled_by_rule" not in q["proposals"][0]
    assert _slot(M.load(bdir), L.HISTORY_PATH, CHAIN[2]) is None
    assert _field(bdir, CHAIN[2], L.HISTORY_PATH) is None
    # its sample id and filter fill all the same
    assert _field(bdir, CHAIN[2], L.SAMPLE_ID_PATH)["status"] == "inferred"


def test_a_disagreement_stays_asked(bdir):
    b = M.load(bdir)
    q = _open(bdir)["filter"]
    held = {h["first_file"]: h["reason"] for h in q["not_proposed"]}
    assert "disagree" in held[T.TEMPLATE] and _slot(b, L.FILTER_PATH, T.TEMPLATE) is None
    # a filter a standing rule took over the file name's (the header's recorded filter) is still put to the scientist
    overruled = [p for p in q["proposals"] if p["said"].get("overruled")]
    assert overruled and not any(p.get("filled_by_rule") for p in overruled)
    assert all(_slot(b, L.FILTER_PATH, p["first_file"]) is None for p in overruled)
    assert "are filled from the files by rule" in q["text"]


def test_an_open_disagreement_on_the_reading_stops_the_fill(bdir):
    b = M.load(bdir)
    rid = _run(b, CHAIN[0])
    b["conflicts"].append({"conflict_id": "conf-syn-9999", "engine_conflict_id": "syn::filter", "run_ids": [rid],
                           "readings": [{"value": "10", "witnesses": []}, {"value": "30", "witnesses": []}]})
    p = next(p for p in L.proposals(b) if p["label"] == "filter")
    item = next(i for i in p["items"] if i["first_file"] == CHAIN[0])
    assert item["fills"] is False and (L.FILTER_PATH, rid) not in L.taken(b)


def test_a_counter_question_still_open_stops_the_sample_id_fill(bdir, monkeypatch):
    monkeypatch.setattr(B, "naming_check", lambda bundle: "counter_question_open")
    b = M.load(bdir)
    got = {path for path, _ in L.taken(b)}
    assert L.SAMPLE_ID_PATH not in got and L.FILTER_PATH in got


# --- an answer replaces the fill ----------------------------------------------------------------------------------------


def test_a_scientist_correct_or_reject_replaces_the_fill(bdir):
    every = {q["label"]: q for q in L.label_questions(M.load(bdir), include_answered=True)}
    other = T._group_of(M.load(bdir), OTHER)["group_id"]
    T._answer(bdir, every["sample_id"]["question_id"], "correct", value="SYN-own-05", only=f"group:{other}")
    first = T._group_of(M.load(bdir), CHAIN[0])["group_id"]
    T._answer(bdir, every["filter"]["question_id"], "reject", only=f"group:{first}")
    b = M.load(bdir)
    assert B.validate_bundle(b) == []
    m = _slot(b, L.SAMPLE_ID_PATH, OTHER)
    assert m["value_state"] == B.STATE_SCIENTIST_CONFIRMED and "fill" not in m
    env = _field(bdir, OTHER, L.SAMPLE_ID_PATH)
    assert env["value"] == "SYN-own-05" and env["status"] == "verified"
    assert _slot(b, L.FILTER_PATH, CHAIN[0])["value_state"] == B.STATE_REJECTED
    assert _field(bdir, CHAIN[0], L.FILTER_PATH) is None
    # the other electrode's groups keep their fill; the slot ids never moved
    assert _slot(b, L.SAMPLE_ID_PATH, CHAIN[0])["value_state"] == B.STATE_FILLED
    before = {m["value_id"] for m in M.load(bdir)["missing_values"] if L.is_label_slot(m)}
    M.save_bundle(bdir, M.load(bdir))
    assert {m["value_id"] for m in M.load(bdir)["missing_values"] if L.is_label_slot(m)} == before


def test_a_bulk_confirm_on_a_filled_question_confirms_every_fill(bdir):
    qid = L.question_id("sample_id")
    out = T._answer(bdir, qid)
    assert out["slots_recorded"] >= 5
    b = M.load(bdir)
    assert _slot(b, L.SAMPLE_ID_PATH, CHAIN[0])["value_state"] == B.STATE_SCIENTIST_CONFIRMED
    assert _field(bdir, CHAIN[0], L.SAMPLE_ID_PATH)["status"] == "verified"


def test_a_slot_that_no_longer_fills_and_nothing_names_is_removed(bdir):
    b = M.load(bdir)
    _ = T._hold_electrode(b, CHAIN[2])
    B.apply_derivations(b)
    assert _slot(b, L.SAMPLE_ID_PATH, CHAIN[2])["value_state"] == B.STATE_MISSING  # nothing fills it now
    assert L.take_slots(b) is True and _slot(b, L.SAMPLE_ID_PATH, CHAIN[2]) is None
    assert _slot(b, L.SAMPLE_ID_PATH, CHAIN[0]) is not None


# --- the gate, the review, the export, the upload's final check -----------------------------------------------------------


def test_the_completeness_gate_passes_what_the_fills_distinguish_and_still_holds_the_rest(bdir):
    b = M.load(bdir)
    gate = _gate(b, bdir)
    gid = {s: T._group_of(b, s)["group_id"] for s in (*CHAIN, OTHER)}
    for s in (CHAIN[0], CHAIN[1], OTHER):
        assert gate[gid[s]]["ready"], (s, gate[gid[s]])
    rows = {r["condition"]: r["state"] for r in gate[gid[CHAIN[1]]]["conditions"]}
    assert rows["sample_or_electrode_number"] == CP.IN_RECORD and rows["cycling_state"] == CP.IN_RECORD
    # the bare number is asked, so nothing carries its history: still held
    held = gate[gid[CHAIN[2]]]
    assert not held["ready"] and L.HISTORY_PATH in held["needs"]
    # a scientist's defer beats the fill: nothing carries the sample id, and the record is held on it again
    m = _slot(b, L.SAMPLE_ID_PATH, OTHER)
    b["scientist_decisions"].append({
        "decision_id": f"d-{len(b['scientist_decisions']) + 1:05d}", "target": {"kind": "missing_value", "id": m["value_id"]},
        "decision": "defer", "value": None, "chosen_reading_index": None,
        "decided_by": {"name": "Synthetic Scientist", "basis": "self_reported_local_user", "identity": "local_unverified",
                       "orcid_claimed": None},
        "decided_utc": "2099-01-01T00:00:00Z", "method": "scientist_answer", "note": None, "batch_id": None})
    B.apply_derivations(b)
    assert _slot(b, L.SAMPLE_ID_PATH, OTHER)["value_state"] != B.STATE_FILLED
    rows = {r["condition"]: r["state"] for r in _gate(b, bdir)[gid[OTHER]]["conditions"]}
    assert rows["sample_or_electrode_number"] == CP.OPEN
    assert "sample_id" in {q["label"] for q in L.label_questions(b)}, "a deferred label is asked again"


def test_the_review_lists_them_as_deductions_and_its_yes_confirms_them(bdir):
    R.build_records(bdir)
    out = RV.review(bdir)
    rows = [v for f in out["fields"] if f["path"] in L.FILLED_LABEL_PATHS for v in f["values"]]
    assert rows and all(v["rule_id"] == RULE and v["kind"] == "deduction" and v["colour"] == "yellow" for v in rows)
    sid = next(v for v in rows if v["value"] == f"{FOLDER}:ZZ4-04")
    assert sid["witness"]["quote"] in ("04", "ZZ4") and any("electrode 04" in r["reason"] for r in sid["reasons"])
    done = RV.accept(bdir, by=BY["by"], apply=True, listing=out["listing"])
    assert done["recorded"]
    b = M.load(bdir)
    assert B.validate_bundle(b) == []
    m = _slot(b, L.SAMPLE_ID_PATH, CHAIN[0])
    assert B.is_reviewed_fill(m) and m["review"]["basis"] == B.REVIEW_BASIS
    R.build_records(bdir)
    env = _field(bdir, CHAIN[0], L.SAMPLE_ID_PATH)
    assert env["status"] == "verified" and B.evidence_colour(env["evidence"]) == B.COLOUR_GREEN
    assert "sample_id" not in _open(bdir), "a reviewed label is not asked either"


def test_export_writes_them_and_the_final_check_counts_them_as_deductions(bdir, tmp_path):
    from isaac_records.export import build_sidecar, transform

    draft, _ = T._draft(bdir, CHAIN[1])
    record = transform(draft, record_id="0" * 26, now="2099-01-01T00:00:00Z")
    assert record["sample"]["sample_id"] == f"{FOLDER}:ZZ4-04"
    assert record["system"]["configuration"] == {"beam_attenuator": "filter10"}
    assert record["context"]["electrochemistry"]["notes"] == "after cycling up to 1200 mV"
    out = tmp_path / "records"
    out.mkdir()
    (out / f"{'0' * 26}.json").write_text(json.dumps(record))
    (out / f"{'0' * 26}.evidence.json").write_text(json.dumps(build_sidecar(draft, record)))
    check = RV.final_check(out)
    items = [i for i in check["items"] if i["path"] in L.FILLED_LABEL_PATHS]
    assert {i["path"] for i in items} == set(L.FILLED_LABEL_PATHS)
    assert all(i["kind"] == "deduction" and i["rule_id"] == RULE for i in items)


def test_a_follows_link_needs_a_confirmed_sample_id_not_a_filled_one(bdir):
    T._answer(bdir, L.question_id("follows"))
    b = M.load(bdir)
    gids = {s: T._group_of(b, s)["group_id"] for s in CHAIN[:2]}
    comps = {s: R.compose_group(b, T._group_of(b, s), bdir) for s in CHAIN[:2]}
    run_group = {r["run_key"]: T._group_of(b, r["stem"])["group_id"] for r in b["runs"] if r["stem"] in CHAIN[:2]}
    drafts = {gids[s]: comps[s][0] for s in CHAIN[:2]}
    later_draft, later = comps[CHAIN[1]]
    link, _, why = L.follows_link(gids[CHAIN[1]], later_draft, later, run_group=run_group, drafts=drafts,
                                  minted={gids[CHAIN[0]]: "01SYNTHETICRECORD000000000"})
    assert link is None and "confirmed sample id" in why and "end review" in why


# --- answer memory --------------------------------------------------------------------------------------------------------


def test_answer_memory_never_learns_a_label(bdir, tmp_path, monkeypatch):
    monkeypatch.setenv(AM.MEMORY_ENV, str(tmp_path / "memory" / "answer-memory.json"))
    T._answer(bdir, L.question_id("sample_id"))
    T._answer(bdir, L.question_id("filter"))
    entries = AM.entries_from_bundle(M.load(bdir))
    assert not [e for e in entries if e.get("field") in L.FILLED_LABEL_PATHS or e.get("field") in L.LABEL_PATHS]


# --- a bare cycling number the beamtime's other written forms settle (isaac.fill.condition_label_by_evidence.v1) --------

EVIDENCE_RULE = B.FILL_CONDITION_LABEL_EVIDENCE_RULE_ID


def _with_note(bdir: Path, *texts: str) -> dict:
    """``bdir`` with one invented logbook Notes cell per text (a Data Quality Note of the logbook's own source), saved."""
    b = M.load(bdir)
    src = b["data_quality_notes"][0]["source_id"]
    for k, text in enumerate(texts):
        b["data_quality_notes"].append({
            "note_id": f"dq-{900 + k}", "text": text, "run_ids": [_run(b, CHAIN[2])], "source_id": src,
            "locator": f"line {90 + k} table 0 row {9 + k} column `Notes`", "label": "Data Quality Note",
            "writes_qc_status": False, "legacy_number_shared": False, "value_state": "source_recorded"})
    M.save_bundle(bdir, b)
    return M.load(bdir)


def test_the_evidence_rule_is_registered_yellow_as_a_deduction():
    assert EVIDENCE_RULE == L.EVIDENCE_RULE_ID and B.FILL_RULE_COLOURS[EVIDENCE_RULE] == B.COLOUR_YELLOW
    assert EVIDENCE_RULE in B.DEDUCTION_RULES and EVIDENCE_RULE in B.LABEL_FILL_RULES
    assert EVIDENCE_RULE in B.bundle_schema()["$defs"]["fill"]["properties"]["rule_id"]["enum"]
    assert B.REVIEW_RULE_PATHS[EVIDENCE_RULE] == {L.HISTORY_PATH} and EVIDENCE_RULE in RV.RULE_WORDS


def test_the_reader_of_written_forms_weighs_mV_against_counts_and_bare_forms():
    def read(*notes, names=()):
        bundle = {"runs": [{"stem": n} for n in (CHAIN[2], *names)], "sources": [{"source_id": "s", "relative_path": "log"}],
                  "data_quality_notes": [{"text": t, "locator": f"row {i}", "source_id": "s"} for i, t in enumerate(notes)]}
        return L.history_by_evidence("after1500Cycling", L.number_evidence(bundle))
    one_sided = read("After 1500mV CV", names=("06_01_ZZ5_acid_after1500mVCycling_filter10_060mV",))
    assert one_sided["wording"] == "after cycling up to 1500 mV" and len(one_sided["lines"]) == 2
    assert read("cycled up to 1.5 V")["wording"] == "after cycling up to 1500 mV"  # 1.5 V is 1500 mV
    for counted in ("then 1500 cycles", "1500 CV cycles", "x1500 at 50 mV/s"):
        assert read("After 1500mV CV", counted) is None, counted  # mixed: asked
        assert read(counted)["wording"] == "after 1500 cycles", counted  # all a count: the reverse, yellow
    assert read("After 1500 CV", "After 1500mV CV") is None  # a second bare form says neither: asked
    assert read() is None and read("After 1200mV CV") is None  # no other form of 1500 at all: asked
    assert read(names=(CHAIN[2],)) is None, "a run's own token (the same token elsewhere) is never its evidence"


def test_one_sided_mV_evidence_fills_a_bare_number_history_yellow_with_its_witnesses(bdir):
    b = _with_note(bdir, "SYNTHETIC: after 1500mV CV activation")
    assert B.validate_bundle(b) == []
    m = _slot(b, L.HISTORY_PATH, CHAIN[2])
    assert m["value_state"] == B.STATE_FILLED and m["fill"] == {"rule_id": EVIDENCE_RULE,
                                                                "value": "after cycling up to 1500 mV"}
    assert HISTORY_1500 not in _open(bdir), "one-sided evidence is not asked"
    env = _field(bdir, CHAIN[2], L.HISTORY_PATH)
    assert env["value"] == "after cycling up to 1500 mV" and env["status"] == "inferred"
    quotes = {e.get("quote") for e in env["evidence"] if e["source_type"] == "document"}
    assert {"after1500Cycling", "SYNTHETIC: after 1500mV CV activation"} <= quotes
    [d] = [e for e in env["evidence"] if e["source_type"] == "derivation"]
    assert d["rule"] == EVIDENCE_RULE and "Your file name says 'after1500Cycling'" in d["note"] and "with mV" in d["note"]
    assert B.evidence_colour(env["evidence"]) == B.COLOUR_YELLOW
    # the gate no longer holds it on its history
    rows = {r["condition"]: r["state"] for r in _gate(b, bdir)[T._group_of(b, CHAIN[2])["group_id"]]["conditions"]}
    assert rows["cycling_state"] == CP.IN_RECORD
    # the review says it in words, as a deduction
    R.build_records(bdir)
    out = RV.review(bdir)
    [row] = [v for f in out["fields"] if f["path"] == L.HISTORY_PATH for v in f["values"]
             if v["value"] == "after cycling up to 1500 mV"]
    assert row["kind"] == "deduction" and row["rule_id"] == EVIDENCE_RULE
    assert any("so it is read as cycling up to 1500 mV" in r["reason"] for r in row["reasons"])


def test_mixed_evidence_stays_asked(bdir):
    b = _with_note(bdir, "SYNTHETIC: after 1500mV CV activation", "SYNTHETIC: 1500 cycles before the scan")
    assert _slot(b, L.HISTORY_PATH, CHAIN[2]) is None and HISTORY_1500 in _open(bdir)
    assert _field(bdir, CHAIN[2], L.HISTORY_PATH) is None


def test_no_supporting_line_stays_asked(bdir):
    b = _with_note(bdir, "SYNTHETIC: after 1200mV CV activation")  # another number: no form of 1500 at all
    assert _slot(b, L.HISTORY_PATH, CHAIN[2]) is None and "say which" in _open(bdir)[HISTORY_1500]["text"]


def test_all_counts_read_the_reverse_as_cycles_yellow(bdir):
    b = _with_note(bdir, "SYNTHETIC: 1500 cycles at 50 mV/s")
    m = _slot(b, L.HISTORY_PATH, CHAIN[2])
    assert m["fill"] == {"rule_id": EVIDENCE_RULE, "value": "after 1500 cycles"}


def test_a_scientist_answer_replaces_the_evidence_fill(bdir):
    _with_note(bdir, "SYNTHETIC: after 1500mV CV activation")
    T._answer(bdir, L.question_id("history", HISTORY_1500), "correct", value="after 1500 synthetic cycles")
    b = M.load(bdir)
    m = _slot(b, L.HISTORY_PATH, CHAIN[2])
    assert m["value_state"] == B.STATE_SCIENTIST_CONFIRMED and "fill" not in m and B.validate_bundle(b) == []
    env = _field(bdir, CHAIN[2], L.HISTORY_PATH)
    assert env["value"] == "after 1500 synthetic cycles" and env["status"] == "verified"


def test_a_count_with_no_cycling_word_nearby_is_no_cycle_count():
    """Review of loop 1: "scanned 500 times" is no evidence that a bare "after500Cycling" means 500 cycles; "500 times
    CV" and "500 cycles" are."""
    from isaac_api.local_import import labels as L

    def notes(*texts):
        return {"sources": [{"source_id": "s1", "path": "log.xlsx"}], "runs": [],
                "data_quality_notes": [{"source_id": "s1", "locator": f"A{i}", "text": t} for i, t in enumerate(texts)]}

    assert 500 not in L.number_evidence(notes("scanned 500 times to average the noise"))
    assert L.number_evidence(notes("ran the CV 500 times"))[500]["count"]
    assert L.number_evidence(notes("after 500 cycles"))[500]["count"]
    assert 500 not in L.number_evidence(notes("x500 magnification on the camera"))
    assert L.number_evidence(notes("x500 at 50 mV/s"))[500]["count"]  # a sweep rate says it is a CV
