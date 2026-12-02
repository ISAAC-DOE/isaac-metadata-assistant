"""Bundle format 1.24.0: ANSWERS CARRY OVER, AS YELLOW (slice 5c, DEC-102; ``docs/guesses-and-review-page-design-2026-11-28.md``
goal 4). SYNTHETIC data only: the committed multi-operator corpus (unmistakably fake: year 2100, samples ZZ1..ZZ3, one
label family) imported under fake folder names that write a fake PI ("Quillfeather"); the scientist is "SYN Quillfeather"
and the material "ZzTestCat beads".

* within a beamtime, a sample-level answer, fill or guess reaches the other runs of the SAME sample that have no value of
  their own (``isaac.fill.same_sample.v1``, yellow); never over a decision, a conflict or another reading;
* the scientist's answer for one sample is offered to sibling samples (labels that differ only by a trailing number, or
  the same describing line) as a yellow GUESS (``isaac.fill.sibling_answer.v1``), with the source sample's label
  replaced by the sibling's where the answer writes it; never green, never over the sibling's own evidence;
* with the answer memory ON (opt-in until 29 Nov 2026; on by default since, DEC-108), an earlier beamtime's answer fills yellow (``isaac.fill.earlier_answer.v1``), matched
  by the same sample and the folder's PI; this beamtime's own files win, and a disagreement stays asked; the group's
  full name reaches the next beamtime of the same PI; with the memory OFF nothing is carried;
* status, the review listing, the review page and the final check show the carried values yellow with their source;
* several answers with ONE write give the same bundle as one write per answer (the times aside);
* a rule set 4 bundle is STALE, and its next write re-derives it.
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import sys
from pathlib import Path

import pytest

from isaac_api.local_import import answer_memory as AM
from isaac_api.local_import import bundle as B
from isaac_api.local_import import carry_over as CO
from isaac_api.local_import import cli
from isaac_api.local_import import mutations as M
from isaac_api.local_import import questions as Q
from isaac_api.local_import import records as R
from isaac_api.local_import import review as RV
from isaac_api.local_import import review_page as RP
from isaac_api.local_import import status as ST

sys.path.insert(0, str(Path(__file__).resolve().parent))
from tests_support_records import SEMANTICS, fake_upstream_env  # noqa: E402,F401

FOLDER_A = "SYN_BL00_2100-01_Quillfeather_carry"
FOLDER_B = "SYN_BL00_2100-02_Quillfeather_next"
FOLDER_OTHER = "SYN_BL00_2100-03_Zzotherpi_next"
WHO = "SYN Quillfeather"
BY = dict(by=WHO, orcid=None)
NAME = "sample.material.name"
FORM = "sample.sample_form"
GROUP = "attribution.produced_by.group"
START = "timestamps.acquired_start_utc"
POT = B.POTENTIAL_SETPOINT_PATH
SCALE = "context.electrochemistry.potential_scale"
#: ZZ1 is run-001..003, ZZ2 run-004..006, ZZ3 run-007..009
ZZ1, ZZ2, ZZ3 = ("run-001", "run-002", "run-003"), ("run-004", "run-005", "run-006"), ("run-007", "run-008", "run-009")


@pytest.fixture(scope="module", autouse=True)
def _module_switches(tmp_path_factory):
    """As ``test_local_import_fill_readings``: the file-name deductions off (set-points are asked here), and no portal
    validator installed, so the questions do not depend on the machine."""
    from tests_support_records import without_name_deductions

    d = tmp_path_factory.mktemp("no-validator")
    with pytest.MonkeyPatch.context() as mp, without_name_deductions():
        mp.setenv("ISAAC_PORTAL_VALIDATOR_DIR", str(d))
        mp.setenv("ISAAC_PORTAL_VALIDATOR_PYTHON", str(d / "python"))
        mp.delenv(AM.MEMORY_ENV, raising=False)
        yield


def _import(tmp: Path, folder: str) -> Path:
    src = tmp / "src" / folder
    shutil.copytree(SEMANTICS, src)
    out = tmp / ("bundle-" + folder)
    assert cli.main(["import", str(src), "--out", str(out)]) == 0
    return out


@pytest.fixture(scope="module")
def grouped(tmp_path_factory) -> Path:
    out = _import(tmp_path_factory.mktemp("carry"), FOLDER_A)
    M.group(out)
    return out


@pytest.fixture()
def bdir(grouped, tmp_path) -> Path:
    target = tmp_path / "bundle"
    shutil.copytree(grouped, target)
    return target


def _obj(b: dict, path: str, run_id: str | None) -> dict:
    got = [m for m in b["missing_values"] if m["target_field_path"] == path and m["run_id"] == run_id
           and not B.is_answer_slot(m)]
    if got:
        return got[0]
    return next(c for c in b["candidates"] if c["target_field_path"] == path and c["run_id"] == run_id
                and (path != START or c["value"] is None))


def _id(o: dict) -> str:
    return o.get("value_id") or o.get("candidate_id")


def _answer(bdir: Path, path: str, run_id: str | None, value, decision: str = "correct") -> None:
    M.decide(bdir, target_ids=[_id(_obj(M.load(bdir), path, run_id))], decision=decision, value=value, **BY)


def _rule(o: dict) -> str | None:
    return (o.get("fill") or {}).get("rule_id")


def _derived(b: dict) -> dict:
    return B.apply_derivations(json.loads(json.dumps(b)))


# --- the registration ------------------------------------------------------------------------------------------------


def test_the_three_rules_are_registered_yellow_at_1_24_0_rule_set_5():
    assert B.FORMAT_VERSION == "1.31.0" == B._VERSION_ORDER[-1] and B.FILL_RULE_SET == 11
    assert "DEC-102" in B.CHANGES_ADDED_IN["1.24.0"]
    assert B.CARRY_RULES == {B.FILL_SAME_SAMPLE_RULE_ID, B.FILL_SIBLING_ANSWER_RULE_ID, B.FILL_EARLIER_ANSWER_RULE_ID}
    assert B.CARRY_RULES <= set(B.FILL_RULES) and all(B.FILL_RULE_COLOURS[r] == B.COLOUR_YELLOW for r in B.CARRY_RULES)
    assert B.FILL_SIBLING_ANSWER_RULE_ID in B.GUESS_RULES  # "offered as a yellow guess"
    for rule in B.CARRY_RULES:
        text = B.FILL_RULES[rule]
        assert text.startswith(rule + ": ") and ". " not in text
        assert B.value_colour(B.STATE_FILLED, rule) == B.COLOUR_YELLOW  # never green
    schema = B.bundle_schema()
    assert set(schema["$defs"]["fill"]["properties"]["rule_id"]["enum"]) == set(B.FILL_RULES)
    assert "carried_from" in schema["$defs"]["fill"]["properties"] and "earlier_answers" in schema["properties"]
    assert "1.24.0" in schema["properties"]["format_version"]["enum"]
    # the sample-level fields are the ones the sample question asks once per sample
    assert CO.SAMPLE_CARRY_FIELDS == Q.SAMPLE_FAMILY_FIELDS
    assert CO.label_family("ZZ-A1") == CO.label_family("ZZ-A2") == "zz-a" and CO.label_family("01") is None
    assert CO.substitute_label("ZzTestCat beads (ZZ-A1)", "ZZ-A1", "ZZ-A2") == "ZzTestCat beads (ZZ-A2)"
    assert CO.substitute_label("ZzTestCat beads (ZZ-A11)", "ZZ-A1", "ZZ-A2") == "ZzTestCat beads (ZZ-A11)"
    assert CO.substitute_label("ZzTestCat beads", "ZZ-A1", "ZZ-A2") == "ZzTestCat beads"


# --- 1. within the sample ----------------------------------------------------------------------------------------------


def test_an_answer_reaches_the_other_runs_of_the_same_sample_yellow(bdir):
    _answer(bdir, FORM, "run-001", "pellet")
    b = M.load(bdir)
    own = _obj(b, FORM, "run-001")
    assert own["value_state"] == B.STATE_SCIENTIST_CONFIRMED and B.value_colour(own["value_state"]) == "green"
    for rid in ZZ1[1:]:
        o = _obj(b, FORM, rid)
        assert o["value_state"] == B.STATE_FILLED and _rule(o) == B.FILL_SAME_SAMPLE_RULE_ID, rid
        assert o["fill"]["value"] == "pellet" and B.is_yellow(o)
        assert o["eligibility_for_official_record"]["eligible"]
        carried = o["fill"]["carried_from"]
        assert carried["kind"] == "same_sample" and carried["source"] == "answer" and carried["sample"] == "ZZ1"
        assert carried["from_target"] == "missing_value:" + own["value_id"] and carried["from_run_id"] == "run-001"
        assert carried["decision_id"] == b["scientist_decisions"][-1]["decision_id"]
    assert B.validate_bundle(b) == []
    # one answer settled the sample: its other runs are not asked any more
    asked = {t["id"] for q in Q.consolidate(b)["questions"] for t in q.get("targets") or ()}
    assert not {_obj(b, FORM, rid)["value_id"] for rid in ZZ1} & asked


def test_a_carried_value_is_never_the_source_of_another(bdir):
    _answer(bdir, NAME, "run-001", "ZzTestCat beads")
    b = M.load(bdir)
    for rid in ZZ1[1:]:
        assert _rule(_obj(b, NAME, rid)) == B.FILL_SAME_SAMPLE_RULE_ID
    sources = CO._sources(b, B._decisions_by_target(b["scientist_decisions"]), B.conflict_ids_by_candidate(b),
                          CO.sample_of_run(b))
    assert all(s["source"] == "answer" for srcs in sources.values() for s in srcs)  # the carried ones are no source
    assert {s["run_id"] for srcs in sources.values() for s in srcs} == {"run-001"}


def test_never_over_a_decision_a_reading_or_a_conflict(bdir):
    _answer(bdir, FORM, "run-002", None, decision="defer")  # "I don't know" for run-002: a decision
    b = M.load(bdir)
    M.annotate(bdir, target_id=_obj(b, FORM, "run-003")["value_id"], value="powder", excerpt_locator=None, source_id=None,
               model_id="syn-reader", blind=False, rationale="synthetic reading")
    _answer(bdir, FORM, "run-001", "pellet")
    b = M.load(bdir)
    assert _rule(_obj(b, FORM, "run-002")) is None and _obj(b, FORM, "run-002")["value_state"] != B.STATE_FILLED
    assert _rule(_obj(b, FORM, "run-003")) is None  # a reading of its own says otherwise
    # a conflict: the material candidate of run-003 read two ways (in memory) is never carried over
    _answer(bdir, NAME, "run-001", "ZzTestCat beads")
    b = M.load(bdir)
    assert _rule(_obj(b, NAME, "run-003")) == B.FILL_SAME_SAMPLE_RULE_ID
    _obj(b, NAME, "run-003")["extracted_state"] = B.STATE_CONFLICTING
    assert _rule(_obj(_derived(b), NAME, "run-003")) is None
    # and a run whose own candidate reads ANOTHER material (not its label) keeps it
    b = M.load(bdir)
    c = _obj(b, NAME, "run-002")
    c["value"] = "SYN-other oxide"
    assert _rule(_obj(_derived(b), NAME, "run-002")) is None


def test_two_runs_of_one_sample_answered_differently_carry_nothing(bdir):
    _answer(bdir, FORM, "run-001", "pellet")
    _answer(bdir, FORM, "run-002", "powder")
    b = M.load(bdir)
    assert _rule(_obj(b, FORM, "run-003")) is None and _obj(b, FORM, "run-003")["value_state"] == B.STATE_MISSING


def test_any_answer_beats_a_carried_value(bdir):
    _answer(bdir, FORM, "run-001", "pellet")
    _answer(bdir, FORM, "run-002", "powder")
    b = M.load(bdir)
    o = _obj(b, FORM, "run-002")
    assert o["value_state"] == B.STATE_SCIENTIST_CONFIRMED and "fill" not in o


# --- 2. sibling samples ------------------------------------------------------------------------------------------------


def test_an_answer_is_offered_to_sibling_samples_as_a_guess_with_the_label_replaced(bdir):
    _answer(bdir, NAME, "run-001", "ZzTestCat beads (ZZ1)")
    b = M.load(bdir)
    for runs, label in ((ZZ2, "ZZ2"), (ZZ3, "ZZ3")):
        for rid in runs:
            o = _obj(b, NAME, rid)
            assert o["value_state"] == B.STATE_GUESSED and _rule(o) == B.FILL_SIBLING_ANSWER_RULE_ID, rid
            assert o["fill"]["value"] == f"ZzTestCat beads ({label})"
            assert B.value_colour(o["value_state"], _rule(o)) == "yellow"  # never green
            carried = o["fill"]["carried_from"]
            assert carried["kind"] == "sibling_answer" and carried["sample"] == "ZZ1" and carried["to_sample"] == label
            assert carried["basis"] == "label_family"
            assert CO.source_words(carried) == "from your answer for sample ZZ1"
    assert B.validate_bundle(b) == []


def test_an_answer_without_the_label_is_copied_to_the_siblings(bdir):
    _answer(bdir, FORM, "run-004", "pellet")  # ZZ2 answered
    b = M.load(bdir)
    for rid in (*ZZ1, *ZZ3):
        o = _obj(b, FORM, rid)
        assert o["value_state"] == B.STATE_GUESSED and o["fill"]["value"] == "pellet", rid
    for rid in ZZ2[1:]:
        assert _rule(_obj(b, FORM, rid)) == B.FILL_SAME_SAMPLE_RULE_ID  # ZZ2's own runs: within the sample


def test_a_sibling_with_evidence_of_its_own_is_never_offered(bdir):
    b = M.load(bdir)
    M.annotate(bdir, target_id=_obj(b, NAME, "run-007")["candidate_id"], value="SYN-other oxide", excerpt_locator=None,
               source_id=None, model_id="syn-reader", blind=False, rationale="synthetic reading")
    _answer(bdir, NAME, "run-001", "ZzTestCat beads")
    b = M.load(bdir)
    assert all(_rule(_obj(b, NAME, rid)) == B.FILL_SIBLING_ANSWER_RULE_ID for rid in ZZ2)
    # ZZ3: one of its runs reads another material, so the whole sample stays asked (no run of it is offered)
    assert all(_rule(_obj(b, NAME, rid)) is None for rid in ZZ3)
    asked = {t["id"] for q in Q.consolidate(b)["questions"] for t in q.get("targets") or ()}
    assert {_obj(b, NAME, rid)["candidate_id"] for rid in ZZ3[1:]} <= asked


def test_two_siblings_answered_differently_offer_nothing_to_the_third(bdir):
    _answer(bdir, FORM, "run-001", "pellet")
    _answer(bdir, FORM, "run-004", "powder")
    b = M.load(bdir)
    assert all(_rule(_obj(b, FORM, rid)) is None for rid in ZZ3)
    assert _rule(_obj(b, FORM, "run-002")) == B.FILL_SAME_SAMPLE_RULE_ID  # each sample's own still spread
    assert _obj(b, FORM, "run-005")["fill"]["value"] == "powder"


def test_a_sibling_offer_by_the_same_describing_line(bdir):
    """Not a label family: two samples whose material candidates rest on the same notes line (in memory)."""
    b = M.load(bdir)
    line = {"source_id": b["sources"][0]["source_id"], "relative_path": b["sources"][0]["relative_path"],
            "locator": "line 7", "literal_value": "SYNTHETIC shared description", "relation": "supports",
            "method": "deterministic_parser", "method_id": "syn"}
    for rid in (*ZZ1, *ZZ3):
        _obj(b, NAME, rid)["evidence"].append(dict(line))
    labels = {**{r: "QQAX" for r in ZZ1}, **{r: "QQBX" for r in ZZ2}, **{r: "QQCX" for r in ZZ3}}  # no label family
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(CO, "run_labels", lambda _b: labels)
        _obj(b, NAME, "run-001")["value"] = None
        b["scientist_decisions"].append({
            "decision_id": f"d-{len(b['scientist_decisions']) + 1:05d}",
            "target": {"kind": "candidate", "id": _obj(b, NAME, "run-001")["candidate_id"]}, "decision": "correct",
            "value": "ZzTestCat beads", "chosen_reading_index": None, "decided_by": {"name": WHO},
            "decided_utc": "2100-01-01T00:00:00Z", "method": "scientist_answer", "note": None, "batch_id": None})
        d = _derived(b)
    assert all(_rule(_obj(d, NAME, rid)) == B.FILL_SIBLING_ANSWER_RULE_ID for rid in ZZ3)
    assert _obj(d, NAME, "run-007")["fill"]["carried_from"]["basis"] == "same_line"
    assert all(_rule(_obj(d, NAME, rid)) is None for rid in ZZ2)  # ZZ2: no same line, no family


# --- 3. earlier beamtimes (the answer memory; on by default since DEC-108) --------------------------------------------


@pytest.fixture()
def memory(tmp_path, monkeypatch) -> Path:
    path = tmp_path / "home" / ".isaac" / "answer-memory.json"
    monkeypatch.setenv(AM.MEMORY_ENV, str(path))
    return path


def _decide_cli(bdir: Path, tid: str, value) -> None:
    assert cli.main(["bundle", "decide", str(bdir), "--target", tid, "--decision", "correct", "--value", str(value),
                     "--by", WHO]) == 0


@pytest.fixture()
def remembered(tmp_path, memory, capsys) -> Path:
    """Beamtime A, with the memory ON: the group's full name and ZZ1's form answered (and so remembered)."""
    AM.set_enabled(True, by=WHO)
    a = _import(tmp_path / "a", FOLDER_A)
    M.group(a)
    b = M.load(a)
    _decide_cli(a, _obj(b, GROUP, None)["value_id"], "Firstname Quillfeather group")
    _decide_cli(a, _obj(b, FORM, "run-001")["value_id"], "pellet")
    capsys.readouterr()
    fields = {e["field"] for e in AM.load()["entries"]}
    assert {GROUP, FORM} <= fields
    return a


def test_the_group_full_name_reaches_the_next_beamtime_of_the_same_pi_yellow(tmp_path, remembered):
    nxt = _import(tmp_path / "b", FOLDER_B)
    b = M.load(nxt)
    g = _obj(b, GROUP, None)
    assert g["value_state"] == B.STATE_FILLED and _rule(g) == B.FILL_EARLIER_ANSWER_RULE_ID
    assert g["fill"]["value"] == "Firstname Quillfeather group" and B.is_yellow(g)
    carried = g["fill"]["carried_from"]
    assert carried["beamtime"] == FOLDER_A and carried["by"] == WHO and carried["date"]
    assert CO.source_words(carried).startswith(f"from beamtime {FOLDER_A}, ")
    assert b[B.EARLIER_ANSWERS_KEY]["entries"] and B.validate_bundle(b) == []
    # another PI's next beamtime: nothing matches, nothing is kept or filled
    other = _import(tmp_path / "c", FOLDER_OTHER)
    o = M.load(other)
    assert B.EARLIER_ANSWERS_KEY not in o and _rule(_obj(o, GROUP, None)) != B.FILL_EARLIER_ANSWER_RULE_ID


def test_an_earlier_answer_fills_the_same_sample_yellow_and_this_beamtimes_files_win(tmp_path, remembered):
    nxt = _import(tmp_path / "b", FOLDER_B)
    M.group(nxt)
    b = M.load(nxt)
    for rid in ZZ1:
        o = _obj(b, FORM, rid)
        assert _rule(o) == B.FILL_EARLIER_ANSWER_RULE_ID and o["fill"]["value"] == "pellet" and B.is_yellow(o), rid
    assert all(_rule(_obj(b, FORM, rid)) is None for rid in ZZ2)  # another sample: no earlier answer
    # this beamtime's own reading of run-002's form differs: the earlier answer does not fill it; it stays asked
    M.annotate(nxt, target_id=_obj(b, FORM, "run-002")["value_id"], value="powder", excerpt_locator=None,
               source_id=None, model_id="syn-reader", blind=False, rationale="synthetic reading")
    b = M.load(nxt)
    o = _obj(b, FORM, "run-002")
    assert _rule(o) is None and o["value_state"] == B.STATE_NEEDS_REVIEW
    payload = Q.consolidate(b)
    [q] = [q for q in payload["questions"] if o["value_id"] in {t["id"] for t in q.get("targets") or ()}]
    hinted = AM.annotate([q], b)[0]
    assert [h["value"] for h in hinted.get("earlier_answers") or ()] == ["pellet"]  # shown as a question, with the hint
    # a decision beats it, as any answer does
    _answer(nxt, FORM, "run-003", "powder")
    assert M.load(nxt) and _obj(M.load(nxt), FORM, "run-003")["value_state"] == B.STATE_SCIENTIST_CONFIRMED


def test_earlier_answers_that_disagree_fill_nothing(tmp_path, remembered, capsys):
    b2 = _import(tmp_path / "b2", "SYN_BL00_2100-04_Quillfeather_third")
    M.group(b2)
    _decide_cli(b2, _obj(M.load(b2), GROUP, None)["value_id"], "Other Quillfeather group")
    capsys.readouterr()
    nxt = _import(tmp_path / "b", FOLDER_B)
    g = _obj(M.load(nxt), GROUP, None)
    assert _rule(g) != B.FILL_EARLIER_ANSWER_RULE_ID  # two earlier answers differ: asked, with both as hints


def test_with_the_memory_off_nothing_is_carried(tmp_path, remembered):
    AM.set_enabled(False)
    nxt = _import(tmp_path / "b", FOLDER_B)
    b = M.load(nxt)
    assert B.EARLIER_ANSWERS_KEY not in b
    assert not any(_rule(o) == B.FILL_EARLIER_ANSWER_RULE_ID for o in [*b["candidates"], *b["missing_values"]])
    # turned on again: the next write keeps the matching answers; turned off: the next write removes them
    AM.set_enabled(True, by=WHO)
    M.group(nxt)
    assert _rule(_obj(M.load(nxt), GROUP, None)) == B.FILL_EARLIER_ANSWER_RULE_ID
    AM.set_enabled(False)
    M.record_consent(nxt, by=WHO)
    b = M.load(nxt)
    assert B.EARLIER_ANSWERS_KEY not in b and _rule(_obj(b, GROUP, None)) != B.FILL_EARLIER_ANSWER_RULE_ID


def test_a_processing_answer_is_never_remembered():
    assert AM.scope_class_of("processing.dead_time_rule") is None and AM.scope_class_of("processing.energy_column") is None


# --- 4. status, the listing, the page and the final check -------------------------------------------------------------


def _portal(record):
    return {"status": "ran", "result": {"valid": True, "errors": [], "warnings": []}, "outcome": "publish", "held": [],
            "verdict": "publish"}


@pytest.fixture()
def built(bdir) -> tuple[Path, str]:
    """One confirmed record of ZZ1's run-002 whose material and form are CARRIED from run-001's answers."""
    b = M.load(bdir)
    gid = next(g["group_id"] for g in b["record_groups"] if g.get("member_run_ids") == ["run-002"])
    run = next(r for r in b["runs"] if r["run_id"] == "run-002")
    (bdir / "processing").mkdir(exist_ok=True)
    spec = bdir / "processing" / "p1_norm.txt"
    spec.write_text("# SYNTHETIC\n" + "\n".join(f"{1000 + 5 * i} {min(1.0, i / 10):.3f}" for i in range(21)) + "\n")
    b["processing_results"].append(
        {"result_id": "p1", "group_id": gid, "protocol_id": "isaac.xas.synthetic", "protocol_version": "0.1",
         "protocol_status": "draft_unreviewed", "source": "isaac_protocol",
         "inputs": [{"source_id": run["scans"][0]["source_id"], "scan": 1, "channel": "vortDT"}],
         "steps": [{"step": "normalize", "params": {}, "outcome": {}, "flags": []}],
         "outputs": {"files": [{"role": "normalized_spectrum", "relative_path": "processing/p1_norm.txt",
                                "sha256": hashlib.sha256(spec.read_bytes()).hexdigest()}],
                     "e0_eV": 1012.0, "edge_step": 1.0, "points": 21},
         "qc": {"metrics": {}, "verdict": "pass"}, "comparison": None, "state": "candidate_extracted"})
    M.save_bundle(bdir, b)
    M.decide(bdir, target_ids=[gid], decision="confirm", value=None, **BY)
    M.decide(bdir, target_ids=["p1"], decision="approve", value=None, qc_status="valid", **BY)
    _answer(bdir, NAME, "run-001", "ZzTestCat beads (ZZ1)")
    _answer(bdir, FORM, "run-001", "pellet")
    _answer(bdir, "system.technique", None, "HERFD-XAS")
    _answer(bdir, GROUP, None, "SYN group")
    _answer(bdir, "attribution.produced_by.organization", None, "SYN University")
    for path, value in (("context.environment", "ex_situ"), ("context.temperature_K", 298.0), (SCALE, "RHE")):
        _answer(bdir, path, "run-002", value)
    _answer(bdir, POT, "run-002", None, decision="confirm")
    _answer(bdir, START, "run-002", None, decision="reject")
    R.build_records(bdir)
    return bdir, gid


def test_status_the_listing_and_the_page_show_the_carried_values_yellow_with_their_source(built):
    bdir, gid = built
    b = M.load(bdir)
    assert _rule(_obj(b, NAME, "run-002")) == _rule(_obj(b, FORM, "run-002")) == B.FILL_SAME_SAMPLE_RULE_ID
    comp = json.loads((bdir / "drafts" / f"{gid}.composition.json").read_text())
    draft = json.loads((bdir / "drafts" / f"{gid}.draft.json").read_text())
    for path in (NAME, FORM):
        env = draft["fields"][path]
        assert env["status"] == "inferred" and B.evidence_colour(env["evidence"]) == "yellow"
        [d] = [e for e in env["evidence"] if e.get("source_type") == "derivation"]
        assert d["rule"] == B.FILL_SAME_SAMPLE_RULE_ID and d["carried_from"]["sample"] == "ZZ1"
        assert d["source"] == "from your answer for another measurement of sample ZZ1"
        assert R.field_colours(comp)[path] == "yellow"
    # status
    M.record_consent(bdir, by=WHO)
    st = ST.status(bdir)
    assert st["facts"]["values_carried"]["same_sample"] >= 2
    assert any(line.startswith("Carried over from your answers") for line in st["lines"])
    # the review listing
    out = RV.review(bdir)
    rows = [v for f in out["fields"] if f["path"] in (NAME, FORM) for v in f["values"]]
    assert rows and all(v["colour"] == "yellow" and v["source"].startswith("from your answer") for v in rows)
    assert "Carried over from your answer for another measurement of sample ZZ1." in RV.render(out)
    # the page
    assert cli.main(["bundle", "review", str(bdir), "--html"]) == 0
    page = RP.visible_text((bdir / RP.PAGE_DIR / RP.PAGE_FILE).read_text(encoding="utf-8"))
    assert "Carried over" in page and "From your answer for another measurement of sample ZZ1" in page


def test_the_final_check_lists_the_carried_values_with_their_source(built, fake_upstream_env):
    bdir, gid = built
    out = bdir.parent / "records"
    res = R.export_records(bdir, out, run_portal=_portal)
    # slice 5h (DEC-106, review I6): the groups taken by rule because their logbook rows settle their first line are not
    # complete in this fixture: they are refused, and this record is exported
    assert res["exported"] and all(r.get("group_id") != gid for r in res["refused"]), res["refused"]
    check = RV.final_check(out)
    carried = [i for i in check["items"] if i["rule_id"] in B.CARRY_RULES]
    assert {i["path"] for i in carried} == {NAME, FORM}
    assert all(i["quote"] == "from your answer for another measurement of sample ZZ1" for i in carried)
    text = RV.render_final_check(check, records_dir=str(out), bundle=str(bdir))
    assert "carried over, worked out by a rule" in text and "From: from your answer for another measurement" in text


# --- 5. several answers, one write -------------------------------------------------------------------------------------


def _norm(d: Path) -> str:
    return re.sub(r'"(decided_utc|rederived_utc|upgraded_utc|at_utc|created_utc)": "[^"]*"', '"T"',
                  (d / "bundle.json").read_text())


def _steps(d: Path, answers) -> list:
    b = M.load(d)
    return [(lambda tid=_id(_obj(b, p, r)), v=v, dec=dec: M.decide(d, target_ids=[tid], decision=dec, value=v, **BY))
            for p, r, v, dec in answers]


ANSWERS = [(FORM, "run-001", "pellet", "correct"), (NAME, "run-004", "ZzTestCat beads (ZZ2)", "correct"),
           (FORM, "run-001", "pellet", "correct"),  # a repeat: records nothing
           (FORM, "run-008", "powder", "correct"), ("context.temperature_K", "run-002", 298.0, "correct")]


def test_a_batch_of_answers_writes_once_and_equals_one_write_per_answer(bdir, tmp_path, monkeypatch):
    one = tmp_path / "one"
    shutil.copytree(bdir, one)
    for step in _steps(one, ANSWERS):
        step()
    writes = []
    real = M._commit_save
    monkeypatch.setattr(M, "_commit_save", lambda *a, **k: (writes.append(1), real(*a, **k))[1])
    results = M.one_write(bdir, _steps(bdir, ANSWERS))
    assert len(writes) == 1 and len(results) == len(ANSWERS)
    assert _norm(bdir) == _norm(one)
    for name in ("questions.json", "runs.json", "conflicts.json"):
        assert (bdir / name).read_bytes() == (one / name).read_bytes(), name
    assert B.validate_bundle(M.load(bdir)) == []


def test_a_batch_with_a_refused_answer_is_replayed_one_by_one(bdir, tmp_path):
    one = tmp_path / "one"
    shutil.copytree(bdir, one)
    bad = [(FORM, "run-001", "pellet", "correct"), (FORM, "run-002", "not-a-form-at-all", "correct"),
           (FORM, "run-008", "powder", "correct")]

    def run(d):
        out = []
        for step in _steps(d, bad):
            try:
                out.append(step())
            except M.MutationRefused as exc:
                out.append(str(exc))
        return out

    def guarded(step):
        def go():
            try:
                return step()
            except M.MutationRefused as exc:
                return str(exc)
        return go

    alone = run(one)
    batched = M.one_write(bdir, [guarded(s) for s in _steps(bdir, bad)])
    assert isinstance(alone[1], str) and isinstance(batched[1], str)  # the one answer refused, alone
    assert _norm(bdir) == _norm(one)


def test_decide_answers_records_several_answers_with_one_write(bdir, tmp_path, capsys):
    b = M.load(bdir)
    qs = Q.consolidate(b)["questions"]
    answers = [{"target": [_obj(b, FORM, "run-001")["value_id"]], "value": "pellet"},
               {"target": [_obj(b, "context.temperature_K", "run-002")["value_id"]], "value": 298.0}]
    f = tmp_path / "answers.json"
    f.write_text(json.dumps(answers))
    capsys.readouterr()
    assert cli.main(["bundle", "decide", str(bdir), "--answers", str(f), "--decision", "correct", "--by", WHO]) == 0
    said = json.loads(capsys.readouterr().out)
    assert said["recorded"] == 2 and "one write" in said["statement"]
    b = M.load(bdir)
    assert _obj(b, FORM, "run-001")["value_state"] == B.STATE_SCIENTIST_CONFIRMED
    assert _rule(_obj(b, FORM, "run-002")) == B.FILL_SAME_SAMPLE_RULE_ID and qs


# --- 6. an older bundle ------------------------------------------------------------------------------------------------


def test_a_rule_set_4_bundle_is_stale_and_its_next_write_carries_the_answers(bdir, capsys):
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(CO, "carry_fills", lambda *a, **k: {})
        _answer(bdir, FORM, "run-001", "pellet")  # derived as a rule set 4 build would
        b = M.load(bdir)
    b["fill_rule_set"] = 4
    b["format_version"] = "1.23.0"
    (bdir / "bundle.json").write_bytes(B.encode(b))
    old = M.load(bdir)
    assert _rule(_obj(old, FORM, "run-002")) is None and B.validate_bundle(old) != []
    errors, stale = B.validate_allowing_stale(old)
    assert errors == [] and {_obj(old, FORM, rid)["value_id"] for rid in ZZ1[1:]} <= {s["id"] for s in stale}
    capsys.readouterr()
    assert cli.main(["bundle", "check", str(bdir)]) == 1 and capsys.readouterr().out.startswith("STALE:")
    M.record_consent(bdir, by=WHO)
    saved = json.loads((bdir / "bundle.json").read_text())
    assert saved["fill_rule_set"] == 11 and saved["format_version"] == "1.31.0" and B.validate_bundle(saved) == []
    assert _rule(_obj(saved, FORM, "run-002")) == B.FILL_SAME_SAMPLE_RULE_ID
    assert _obj(saved, FORM, "run-002")["value_id"] in {r["id"] for r in saved["eligibility_rederived"]}
    assert any(u.get("to_format_version") == "1.31.0" for u in saved.get("format_upgrades") or ())


# --- the independent review's fix round ---------------------------------------------------------------------------------


def _scope(**kw):
    return {"pi": "quillfeather", "pi_facility": "syn", **kw}


@pytest.mark.parametrize("cls", [AM.SCOPE_SAMPLE, AM.SCOPE_ORGANIZATION, AM.SCOPE_RESEARCH_GROUP])
def test_a_pi_match_is_refused_when_the_confirmed_groups_differ_or_the_facility_does(cls):
    sample = {"sample": {"sample_name": "zz1"}} if cls == AM.SCOPE_SAMPLE else {}
    entry = {"scope_class": cls, "scope": _scope(research_group="Alpha Quillfeather group", **sample)}
    assert AM._matches(entry, _scope(**sample))  # the other side confirms no group: no disagreement
    assert AM._matches(entry, _scope(research_group="Alpha Quillfeather group", **sample))
    # two groups of PIs sharing a surname (or another group's "S1"): never matched by the surname
    assert not AM._matches(entry, _scope(research_group="Beta Quillfeather group", **sample))
    entry_org = {"scope_class": cls, "scope": _scope(organization="SYN University", **sample)}
    assert not AM._matches(entry_org, _scope(organization="SYN Other University", **sample))
    # the same surname at another facility
    assert not AM._matches(entry, {**_scope(**sample), "pi_facility": "zzx"})
    assert not AM._matches({"scope_class": cls, "scope": {"pi": "quillfeather", **sample}}, _scope(**sample))


def test_the_same_pi_at_another_facility_is_never_carried(tmp_path, remembered):
    other = _import(tmp_path / "x", "ZZX_BL00_2100-02_Quillfeather_next")
    o = M.load(other)
    assert _rule(_obj(o, GROUP, None)) != B.FILL_EARLIER_ANSWER_RULE_ID and B.EARLIER_ANSWERS_KEY not in o


def test_a_reference_or_alignment_sample_never_gives_or_takes_a_siblings_answer(bdir):
    _answer(bdir, NAME, "run-001", "ZzTestCat beads (ZZ1)")
    b = M.load(bdir)
    for g in b["record_groups"]:
        if set(g.get("member_run_ids") or ()) <= set(ZZ3):
            g["role"] = "reference"
    d = _derived(b)
    assert all(_rule(_obj(d, NAME, rid)) is None for rid in ZZ3)  # a reference takes nothing
    assert all(_rule(_obj(d, NAME, rid)) == B.FILL_SIBLING_ANSWER_RULE_ID for rid in ZZ2)
    for g in b["record_groups"]:
        if set(g.get("member_run_ids") or ()) <= set(ZZ1):
            g["role"] = "alignment"
    d = _derived(b)
    assert all(_rule(_obj(d, NAME, rid)) is None for rid in (*ZZ2, *ZZ3))  # nor gives


@pytest.mark.parametrize("label", ["S1", "sample 2", "spot3", "electrode 4", "pellet5", "film 6", "A1", "Co3O4", "Pt1"])
def test_a_generic_or_formula_label_is_no_family(label):
    assert CO.label_family(label) is None


def test_formula_labels_are_never_siblings(bdir):
    _answer(bdir, NAME, "run-001", "ZzTestCat beads")
    b = M.load(bdir)
    labels = {**{r: "Co3O4" for r in ZZ1}, **{r: "Co3O5" for r in ZZ2}, **{r: "Co2O3" for r in ZZ3}}
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(CO, "run_labels", lambda _b: labels)
        d = _derived(b)
    assert all(_rule(_obj(d, NAME, rid)) is None for rid in (*ZZ2, *ZZ3))


def test_a_bare_label_answer_is_never_offered_as_the_siblings_label(bdir):
    _answer(bdir, NAME, "run-001", "ZZ1")  # the scientist answered the sample's own label as its material
    b = M.load(bdir)
    assert all(_rule(_obj(b, NAME, rid)) is None for rid in (*ZZ2, *ZZ3))  # never "ZZ2" as ZZ2's material


def test_a_decimal_after_the_label_is_part_of_another_token():
    assert CO.substitute_label("ZZ1.5 wt% on ZZ1", "ZZ1", "ZZ2") == "ZZ1.5 wt% on ZZ2"
    assert CO.substitute_label("ZZ1. a pellet", "ZZ1", "ZZ2") == "ZZ2. a pellet"


def test_a_guess_carried_within_its_sample_stays_a_guess(bdir):
    b = M.load(bdir)
    src = _obj(b, FORM, "run-001")["value_id"]
    real = B.fill_rule_for

    def guessed(bundle, kind, obj, decision, ctx):
        if obj.get("value_id") == src and decision is None:
            return (B.FILL_READING_INFERRED_RULE_ID, "pellet", (), ())
        return real(bundle, kind, obj, decision, ctx)

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(B, "fill_rule_for", guessed)
        d = _derived(b)
    for rid in ZZ1[1:]:
        o = _obj(d, FORM, rid)
        assert _rule(o) == B.FILL_SAME_SAMPLE_RULE_ID and o["value_state"] == B.STATE_GUESSED, rid
        assert o["fill"]["carried_from"]["source"] == "guess"
        assert R.fill_derivation(o, "value_id")["guess"] is True  # the final check calls it a guess
    assert CO.source_words(_obj(d, FORM, "run-002")["fill"]["carried_from"]).startswith("from my guess")


def test_with_the_memory_turned_off_a_read_never_fills_from_the_kept_answers(tmp_path, remembered):
    nxt = _import(tmp_path / "b", FOLDER_B)
    assert B.EARLIER_ANSWERS_KEY in json.loads((nxt / "bundle.json").read_text())
    AM.set_enabled(False)
    stored = json.loads((nxt / "bundle.json").read_text())
    assert B.EARLIER_ANSWERS_KEY in stored  # nothing written by turning it off...
    b = M.load(nxt)  # ...but a read fills nothing from them
    assert B.EARLIER_ANSWERS_KEY not in b and _rule(_obj(b, GROUP, None)) != B.FILL_EARLIER_ANSWER_RULE_ID
    assert B.validate_bundle(b) == []
    v = R.load_validated(nxt)  # what the review, the page and an export read
    assert _rule(_obj(v, GROUP, None)) != B.FILL_EARLIER_ANSWER_RULE_ID
    from isaac_api import local_bundles as LB

    _version, page = LB.read_bundle(nxt)
    assert _rule(_obj(page, GROUP, None)) != B.FILL_EARLIER_ANSWER_RULE_ID
