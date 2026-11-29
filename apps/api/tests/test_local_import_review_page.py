"""Slice 5b of the 28 Nov 2026 design (bundle format 1.23.0, DEC-101): record groups and clean curves taken by rule,
red meaning what blocks (grey for an optional field nothing states), the review page (`bundle review --html`), the
beamtime-wide wording, and the follow-ups of slice 5a's real-data replay. Synthetic data only (the multi-operator corpus:
ZZ1, ZZ2, ZZ3; names such as Quillfeather and ZzTestCat are unmistakably fake)."""

from __future__ import annotations

import copy
import hashlib
import json
import re
import shutil
from pathlib import Path

import pytest

from isaac_api.local_import import bundle as B
from isaac_api.local_import import cli
from isaac_api.local_import import mutations as M
from isaac_api.local_import import plain_questions as P
from isaac_api.local_import import questions as Q
from isaac_api.local_import import records as R
from isaac_api.local_import import review as RV
from isaac_api.local_import import review_page as RP
from isaac_api.local_import import status as ST

from tests_support_records import fake_upstream_env, pristine_bundle  # noqa: F401

BY = dict(by="Quillfeather Test", orcid=None)
#: the run whose group is made clean (its one open disagreement, the filter, is decided by the scientist)
CLEAN_RUN = "run-007"
REACTION = "context.electrochemistry.reaction"


def _portal(record):
    return {"status": "ran", "result": {"valid": True, "errors": [], "warnings": []}, "outcome": "publish",
            "held": [], "verdict": "publish"}


@pytest.fixture()
def grouped(pristine_bundle, tmp_path):
    target = tmp_path / "b"
    shutil.copytree(pristine_bundle, target)
    assert cli.main(["bundle", "group", str(target)]) == 0
    return target


def _group_of(b: dict, run_id: str) -> dict:
    key = next(r["run_key"] for r in b["runs"] if r["run_id"] == run_id)
    return next(g for g in b["record_groups"] if key in g["member_run_keys"] and g["status"] in B.LIVE_GROUP_STATUSES)


def _make_clean(bdir: Path) -> str:
    """Decide the open disagreements of CLEAN_RUN's group (the scientist's word), so it has no problem left."""
    b = M.load(bdir)
    g = _group_of(b, CLEAN_RUN)
    for c in B.group_condition_conflicts(b, g):
        conf = next(x for x in b["conflicts"] if x["conflict_id"] == c["conflict_id"])
        M.decide(bdir, target_ids=[c["conflict_id"]], decision="correct", value=conf["readings"][0]["value"], **BY)
    return g["group_id"]


@pytest.fixture()
def clean(grouped):
    return grouped, _make_clean(grouped)


def _png(path: Path) -> None:
    """A tiny valid PNG (4x3, a diagonal), written without matplotlib: the default CI job has no processing extra."""
    import struct
    import zlib

    w, h = 4, 3
    raw = b"".join(b"\x00" + bytes(255 if x == y else 0 for x in range(w)) for y in range(h))

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)

    path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 0, 0, 0, 0))
                     + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


def _add_curve(bdir: Path, gid: str, *, verdict: str = "pass", flags=(), rid: str = "p-zz") -> dict:
    """A synthetic processing result for ``gid`` with a normalised curve and a review plot, and the processing results
    file that says when the skill processed it."""
    gdir = bdir / "processing" / gid
    gdir.mkdir(parents=True, exist_ok=True)
    spec = gdir / "normalized.csv"
    spec.write_text("# synthetic\nenergy_eV,norm,flat\n"
                    + "\n".join(f"{1000 + 5 * i},{i / 20:.3f},{i / 20:.3f}" for i in range(21)) + "\n")
    _png(gdir / "review_plot.png")

    def sha(p: Path) -> str:
        return hashlib.sha256(p.read_bytes()).hexdigest()

    res = {"result_id": rid, "group_id": gid, "protocol_id": "isaac.xas.v0", "protocol_version": "0.1",
           "protocol_status": "draft_unreviewed", "source": "isaac_protocol", "inputs": [], "steps": [],
           "outputs": {"files": [{"role": "normalized", "relative_path": f"processing/{gid}/normalized.csv",
                                  "sha256": sha(spec)},
                                 {"role": "review_plot", "relative_path": f"processing/{gid}/review_plot.png",
                                  "sha256": sha(gdir / "review_plot.png")}],
                       "e0_eV": 1050.0, "edge_step": 1.0, "points": 21},
           "qc": {"metrics": {}, "verdict": verdict, **({"reasons": ["single_scan"]} if verdict == "warn" else {})},
           "comparison": None, "state": "candidate_extracted", "review_flags": list(flags),
           "scan_decisions": {"rule_id": "synthetic", "rows": [
               {"run": "ZzTestCat_run", "scan": 1, "decision": "keep", "decided_by": "rule"},
               {"run": "ZzTestCat_run", "scan": 2, "decision": "drop", "decided_by": "rule",
                "reasons": [{"said": "the scan stopped early"}]}]}}
    if not flags:
        res.pop("review_flags")
    b = M.load(bdir)
    b["processing_results"] = [r for r in b.get("processing_results") or () if r.get("result_id") != rid] + [res]
    M.save_bundle(bdir, b)
    (bdir / "processing" / "processing_results.json").write_text(json.dumps(
        {"created_utc": "2026-11-27T10:00:00Z", "processing_results": [res]}))
    return res


def _weighed(b: dict) -> list[str]:
    """Slice 5h (DEC-106, review I6): the groups taken because the logbook's own row for the file settles the name in its
    first line for the file name (the corpus's after500Cycling files: "after 500 cycles" in their rows, #F
    beforeCycling): yellow, each with its common-sense note. Before 5h they were asked."""
    return sorted(g["group_id"] for g in b["record_groups"] if g.get("status") == "proposed"
                  and any(n.get("rule_id") == B.CONDITION_WEIGHT_RULE_ID
                          for n in (g.get(B.TAKEN_KEY) or {}).get(B.COMMON_SENSE_KEY) or ()))


def _result(b: dict, rid: str) -> dict:
    return next(r for r in b["processing_results"] if r["result_id"] == rid)


# --- the version ---------------------------------------------------------------------------------------------------------


def test_the_format_is_1_23_0_with_two_taking_rules_and_the_fill_rule_set_unchanged():
    assert B.FORMAT_VERSION == "1.27.0" == B._VERSION_ORDER[-1] and B.FILL_RULE_SET == 8  # 1.24.0 (DEC-102)
    assert "1.23.0" in B.CHANGES_ADDED_IN and "DEC-101" in B.CHANGES_ADDED_IN["1.23.0"]
    # slice 5h (DEC-106): a third taking rule, the warned curve (yellow too)
    assert set(B.TAKEN_RULES) == {B.GROUP_CLEAN_RULE_ID, B.CURVE_CLEAN_RULE_ID, B.CURVE_WARNED_RULE_ID}
    assert set(B.TAKEN_RULES.values()) == {B.COLOUR_YELLOW}  # a choice the skill made: never green
    assert not set(B.TAKEN_RULES) & set(B.FILL_RULES)  # no value's fill rule
    schema = B.bundle_schema()
    assert "1.23.0" in schema["properties"]["format_version"]["enum"]
    for kind in ("record_group", "processing_result"):
        assert schema["$defs"][kind]["properties"][B.TAKEN_KEY] == {"$ref": "#/$defs/taken_by_rule"}
    assert set(RV.RULE_WORDS) >= set(B.TAKEN_RULES)


# --- record groups taken by rule ----------------------------------------------------------------------------------------


def test_a_clean_group_is_taken_by_rule_and_builds_a_record_without_a_confirmation(clean):
    bdir, gid = clean
    b = M.load(bdir)
    g = next(x for x in b["record_groups"] if x["group_id"] == gid)
    assert g["status"] == "proposed" and g[B.TAKEN_KEY] == {"rule_id": B.GROUP_CLEAN_RULE_ID}
    assert B.group_problems(b, g) == [] and B.group_builds_record(g) and B.group_colour(g) == B.COLOUR_YELLOW
    assert B.validate_bundle(b) == []
    out = R.build_records(bdir)
    # slice 5h (inverted from "== [gid]"): the groups the logbook's rows settle are taken too
    assert sorted(d["group_id"] for d in out["drafts"]) == sorted([gid, *_weighed(b)]) and len(_weighed(b)) == 3
    comp = json.loads((bdir / "drafts" / f"{gid}.composition.json").read_text())
    assert comp["grouping"] == {"by_rule": B.GROUP_CLEAN_RULE_ID, "colour": B.COLOUR_YELLOW}
    assert comp["field_colours"][R.GROUPING_PATH] == B.COLOUR_YELLOW
    draft = json.loads((bdir / "drafts" / f"{gid}.draft.json").read_text())
    [entry] = draft["block_evidence"][R.GROUPING_EVIDENCE_KEY]
    assert entry["source_type"] == "derivation" and entry["rule"] == B.GROUP_CLEAN_RULE_ID
    # the minimum no longer asks to confirm it
    b = M.load(bdir)
    best = Q.minimum_answers_for_one_group(Q.consolidate(b), b, scope=f"group:{gid}", bundle_dir=bdir)
    assert best is None or "confirm the group" not in best.get("plus_decisions", [])


def test_a_group_with_a_problem_is_still_asked_and_says_why(clean):
    bdir, gid = clean
    b = M.load(bdir)
    # slice 5h: the groups the logbook's rows settle are taken (with their note); the rest are still asked
    asked = [g for g in b["record_groups"] if g["group_id"] != gid and g["status"] == "proposed"
             and g["group_id"] not in _weighed(b)]
    assert asked and all(B.TAKEN_KEY not in g and B.group_problems(b, g) for g in asked)
    rows = cli.group_list_extras(b)
    assert rows[gid]["taken_by_rule"]["rule_id"] == B.GROUP_CLEAN_RULE_ID
    assert all(rows[g["group_id"]]["asked_because"] for g in asked)
    out = R.build_records(bdir)
    skipped = {s["group_id"]: s["reason"] for s in out["skipped_groups"]}
    assert all(g["group_id"] in skipped for g in asked)
    assert any("open merge question" in why for why in skipped.values())
    b = M.load(bdir)
    best = Q.minimum_answers_for_one_group(Q.consolidate(b), b, scope=f"group:{asked[0]['group_id']}", bundle_dir=bdir)
    assert "confirm the group" in best["plus_decisions"]


@pytest.mark.parametrize("decision", ["confirm", "reject", "defer"])
def test_a_scientists_decision_on_a_group_always_beats_the_rule(clean, decision):
    bdir, gid = clean
    M.decide(bdir, target_ids=[gid], decision=decision, value=None, **BY)
    b = M.load(bdir)
    g = next(x for x in b["record_groups"] if x["group_id"] == gid)
    assert B.TAKEN_KEY not in g and B.validate_bundle(b) == []
    if decision == "confirm":
        assert g["status"] == B.STATE_SCIENTIST_CONFIRMED and B.group_colour(g) == B.COLOUR_GREEN
    else:  # rejected, or "I don't know": no record by rule
        assert not B.group_builds_record(g)


def test_a_hand_written_taken_block_is_refused(clean):
    bdir, gid = clean
    b = M.load(bdir)
    other = next(g for g in b["record_groups"] if g["group_id"] != gid and g["status"] == "proposed")
    other[B.TAKEN_KEY] = {"rule_id": B.GROUP_CLEAN_RULE_ID}
    assert any(B.TAKEN_KEY in e and other["group_id"] in e for e in B.validate_bundle(b))


def test_a_condition_the_sources_read_two_ways_marks_the_group_needs_care(grouped):
    """The fresh-session finding: the filter the file name writes against the one the header writes, and a cycling
    token against the file's first line, were found only by hand. Each open one now marks the group needs_care."""
    b = M.load(grouped)
    g = _group_of(b, CLEAN_RUN)
    [c] = B.group_condition_conflicts(b, g)
    assert c["condition"] == "filter" and set(c["readings"]) == {"10", "30"}
    row = cli.group_list_extras(b)[g["group_id"]]
    assert "filter" in row["needs_care"]["conditions"] and B.TAKEN_KEY not in g
    from isaac_api.local_import import grouping as G

    assert [r["condition"] for r in G.care_reasons(b, g)] == ["filter"]
    # the cycling history the name writes against the file's first line (after500Cycling / beforeCycling)
    g1 = _group_of(b, "run-001")
    assert "the measurement's name in its first line" in {x["condition"] for x in B.group_condition_conflicts(b, g1)}
    # bookkeeping is never a condition: a file counter two runs share, a macro that declares a file never acquired
    assert not [x for x in B.group_condition_conflicts(b, g1) if x["conflict_id"] in ("conf-002", "conf-014")]


# --- clean curves taken by rule -------------------------------------------------------------------------------------------


def test_a_clean_curve_goes_into_its_draft_yellow_and_its_qc_status_waits_for_a_person(clean):
    bdir, gid = clean
    _add_curve(bdir, gid)
    b = M.load(bdir)
    r = _result(b, "p-zz")
    assert r[B.TAKEN_KEY] == {"rule_id": B.CURVE_CLEAN_RULE_ID} and B.curve_colour(r) == B.COLOUR_YELLOW
    assert B.curve_warnings(b, r) == [] and B.validate_bundle(b) == []
    assert Q._curve(b, gid)["state"] == "taken"
    R.build_records(bdir)
    draft = json.loads((bdir / "drafts" / f"{gid}.draft.json").read_text())
    comp = json.loads((bdir / "drafts" / f"{gid}.composition.json").read_text())
    assert comp["processing"]["by_rule"] == B.CURVE_CLEAN_RULE_ID and draft["series"]
    # review C2: the QC status is NEVER written by a rule (CLAUDE.md §5): it waits for a person, and it is the one
    # item the record lacks, said under its own plain ask on the page
    assert "qc" not in draft and "qc:status" not in draft["block_evidence"]
    assert [m["path"] for m in comp["missing_required"] if m.get("from") == "an approved processing result"] == [
        "measurement.qc.status"]
    assert comp["field_colours"]["measurement.qc.status"] == B.COLOUR_RED
    assert R.processing_blocker(comp["processing"]) == "processing_awaiting_approval"
    assert "end review" in R.processing_remedy(comp["processing"]) and "approved result" not in R.processing_remedy(
        comp["processing"])
    assert draft["descriptors_outputs"][0]["generated_utc"] == "2026-11-27T10:00:00Z"  # when it was processed, not made up
    assert "not yet approved" in draft["descriptors_outputs"][0]["descriptors"][0]["definition"]
    assert comp["field_colours"][R.CURVE_PATH] == B.COLOUR_YELLOW
    from isaac_records.draft_validator import validate_draft

    report = validate_draft(draft)
    assert not [e for e in report.errors if "processing" in e[0] or e[0].startswith("series")]
    # the page asks it plainly, once
    text = RP.visible_text(_page(bdir))
    assert "Is the processed curve good to use?" in text


def test_with_no_processing_time_on_record_the_e0_is_left_out_rather_than_given_a_made_up_time(clean):
    bdir, gid = clean
    _add_curve(bdir, gid)
    (bdir / "processing" / "processing_results.json").unlink()
    R.build_records(bdir)
    draft = json.loads((bdir / "drafts" / f"{gid}.draft.json").read_text())
    comp = json.loads((bdir / "drafts" / f"{gid}.composition.json").read_text())
    assert not draft.get("descriptors_outputs") and "not used" in comp["processing"]["e0"]
    assert any(m["path"] == "descriptors.outputs" for m in comp["missing_required"])


def test_a_curve_with_a_qc_warning_goes_in_yellow_with_its_warnings(clean):
    """INVERTED by slice 5h (DEC-106): this pinned "a curve with a warning is still put to the scientist" for a QC warn.
    A curve whose only warnings are a QC warn (or a plain review flag) now goes into its record, yellow, by
    isaac.processing.warned_curve.v1, its warnings kept and shown; the scientist leaves it in (the end review's yes) or
    out (reject)."""
    bdir, gid = clean
    _add_curve(bdir, gid, verdict="warn")
    b = M.load(bdir)
    r = _result(b, "p-zz")
    assert B.curve_warnings(b, r) and B.taken_rule(r) == B.CURVE_WARNED_RULE_ID
    assert r[B.TAKEN_KEY][B.WARNINGS_KEY] == B.curve_warnings(b, r) and B.curve_colour(r) == B.COLOUR_YELLOW
    assert Q._curve(b, gid)["state"] == "taken" and B.validate_bundle(b) == []
    R.build_records(bdir)
    comp = json.loads((bdir / "drafts" / f"{gid}.composition.json").read_text())
    assert comp["processing"]["by_rule"] == B.CURVE_WARNED_RULE_ID and comp["processing"]["warnings"]


def test_a_curve_with_a_caveat_that_needs_its_own_approval_is_still_put_to_the_scientist(clean):
    """Kept from slice 5b: a review flag a bulk approval refuses (no energy reference) is no QC warning: the curve
    still waits for the scientist's own approval, with its plot and reasons."""
    bdir, gid = clean
    _add_curve(bdir, gid, verdict="pass", flags=("no_energy_reference",))
    b = M.load(bdir)
    r = _result(b, "p-zz")
    assert B.TAKEN_KEY not in r and B.curve_warnings(b, r) and B.curve_colour(r) == B.COLOUR_RED
    assert Q._curve(b, gid)["state"] == "curve"
    R.build_records(bdir)
    comp = json.loads((bdir / "drafts" / f"{gid}.composition.json").read_text())
    assert comp["processing"]["used"] is None and "by_rule" not in comp["processing"]


@pytest.mark.parametrize("decision", ["approve", "reject"])
def test_the_scientists_approve_or_reject_beats_the_rule(clean, decision):
    bdir, gid = clean
    _add_curve(bdir, gid)
    M.decide(bdir, target_ids=["p-zz"], decision=decision, value=None,
             **({"qc_status": "valid"} if decision == "approve" else {}), **BY)
    b = M.load(bdir)
    r = _result(b, "p-zz")
    assert B.TAKEN_KEY not in r and B.validate_bundle(b) == []
    R.build_records(bdir)
    comp = json.loads((bdir / "drafts" / f"{gid}.composition.json").read_text())
    if decision == "approve":
        assert B.curve_colour(r) == B.COLOUR_GREEN and "by_rule" not in comp["processing"]
        assert comp["field_colours"][R.CURVE_PATH] == B.COLOUR_GREEN
    else:
        assert comp["processing"]["used"] is None


def test_a_spot_judged_as_a_whole_is_not_called_an_even_split():
    whole = {"result_id": "p1", "review_flags": ["spots_disagree"],
             "spots": {"outcome": "spot_may_differ_as_a_whole", "asked_as_a_whole": ["spot 2"]}, "qc": {}}
    said = M.bulk_approve_problem(whole)
    assert "one spot may differ from the others as a whole; nothing was dropped — please look at it" in said
    assert "no majority" not in said
    even = {"result_id": "p2", "review_flags": ["spots_disagree"], "spots": {"outcome": "spots_disagree"}, "qc": {}}
    assert "no majority" in M.bulk_approve_problem(even)  # the even split keeps its words


# --- red means what blocks; grey is optional and not stated -------------------------------------------------------------


def test_red_is_only_what_the_record_needs_and_grey_is_optional_and_not_stated(clean):
    bdir, gid = clean
    R.build_records(bdir)
    comp = json.loads((bdir / "drafts" / f"{gid}.composition.json").read_text())
    colours = comp["field_colours"]
    red = {p for p, c in colours.items() if c == B.COLOUR_RED}
    needed = {m["path"] for m in [*comp["missing_required"], *comp["disagreements"]]}
    assert red == needed  # nothing optional is red
    grey = {p for p, c in colours.items() if c == B.COLOUR_GREY}
    assert grey and grey == set(comp["optional_unknown"]) and not grey & needed
    counts = B.count_colours([colours])
    assert set(counts) == {"green", "yellow", "red", "grey"} and counts["grey"] == len(grey)
    f = ST.status(bdir)["facts"]
    assert f["colours"]["grey"] >= len(grey)
    assert any("grey (not stated, optional: nothing needed)" in line for line in ST.status(bdir)["lines"])


# --- status ---------------------------------------------------------------------------------------------------------------


def test_status_counts_the_groups_and_curves_taken_by_rule(clean):
    bdir, gid = clean
    _add_curve(bdir, gid)
    out = ST.status(bdir)
    f = out["facts"]
    assert f["record_groups"]["taken_by_rule"] == 1 + len(_weighed(M.load(bdir))) and f["record_groups"]["asked"] >= 1
    assert f["processing"]["curves_taken_by_rule"] == 1
    assert any("taken as I grouped them" in line for line in out["lines"])
    assert any("curve(s) with no warning taken into their records" in line for line in out["lines"])


# --- the review listing and the final check ------------------------------------------------------------------------------


def test_the_review_lists_the_grouping_and_the_curve_under_their_own_headings(clean):
    bdir, gid = clean
    _add_curve(bdir, gid)
    R.build_records(bdir)
    out = RV.review(bdir)
    # slice 5h: the groups the logbook's rows settle are listed too, each with its common-sense note
    assert sorted(g["group_id"] for g in out["groupings"]) == sorted([gid, *_weighed(M.load(bdir))])
    assert [c["group_id"] for c in out["curves"]] == [gid]
    assert all(g.get("common_sense") for g in out["groupings"] if g["group_id"] != gid)
    text = RV.render(out)
    assert "Grouping I chose" in text and "Curves I processed" in text
    # it says plainly that the yes approves the curves and confirms the groupings
    assert "approves each with QC status valid" in text and "confirms each" in text
    assert "approve 1 processed curve" in out["next"] and f"confirm {1 + len(_weighed(M.load(bdir)))} grouping" in out["next"]
    # a --field listing shows values only: no grouping, no curve, and its yes approves neither
    path = out["fields"][0]["path"] if out["fields"] else None
    if path:
        assert RV.review(bdir, fields=[path])["groupings"] == []


def test_the_end_reviews_one_yes_approves_the_curves_and_confirms_the_groupings_it_listed(clean, tmp_path,
                                                                                          fake_upstream_env):
    """Review C2 / I1: the yes to the end review records, bound by the listing's digest, a confirm of each grouping and
    an approve (QC status valid, the scientist's word) of each clean curve it showed; after it nothing the yes covered is
    yellow, the records export complete, and the final check does not ask about them again."""
    bdir, gid = clean
    _add_curve(bdir, gid)
    _answer_what_blocks(bdir, gid)
    R.build_records(bdir)
    listing = RV.review(bdir)
    digest = listing["listing"]
    preview = RV.accept(bdir, by=BY["by"], listing=digest)
    weighed = _weighed(M.load(bdir))  # slice 5h: the yes covers the groupings the logbook's rows settled too
    assert preview["recorded"] is False and preview["curves"] == 1 and preview["groupings"] == 1 + len(weighed)
    assert "approve 1 processed curve" in preview["statement"]
    # the digest binds them: a curve re-processed since (other files) refuses the yes
    done = RV.accept(bdir, by=BY["by"], listing=digest, apply=True)
    assert done["recorded"] and done["curves_approved"] == ["p-zz"]
    assert sorted(done["groupings_confirmed"]) == sorted([gid, *weighed])
    b = M.load(bdir)
    assert B.validate_bundle(b) == []
    g = next(x for x in b["record_groups"] if x["group_id"] == gid)
    r = _result(b, "p-zz")
    assert g["status"] == B.STATE_SCIENTIST_CONFIRMED and B.TAKEN_KEY not in g
    assert r["state"] == B.STATE_SCIENTIST_CONFIRMED and B.TAKEN_KEY not in r
    approval = next(d for d in reversed(b["scientist_decisions"]) if d["target"] == {"kind": "processing_result",
                                                                                     "id": "p-zz"})
    assert approval["decision"] == "approve" and approval["qc_status"] == "valid" and approval["approved_files"]
    assert "reviewed_final_records" in approval["note"] and approval["decided_by"]["name"] == BY["by"]
    R.build_records(bdir)
    comp = json.loads((bdir / "drafts" / f"{gid}.composition.json").read_text())
    draft = json.loads((bdir / "drafts" / f"{gid}.draft.json").read_text())
    assert comp["field_colours"][R.GROUPING_PATH] == comp["field_colours"][R.CURVE_PATH] == B.COLOUR_GREEN
    assert draft["qc"]["status"] == "valid" and "by_rule" not in comp["processing"]
    assert not comp["missing_required"] and RV.review(bdir)["groupings"] == RV.review(bdir)["curves"] == []
    out = tmp_path / "records"
    exported = R.export_records(bdir, out, run_portal=_portal)
    assert exported["exported"], exported.get("refused")
    check = RV.final_check(out)
    assert check["curves"] == check["groupings"] == 0
    assert not {"curve", "grouping"} & {i["kind"] for i in check["items"]}
    record = json.loads((out / f"{exported['exported'][0]['record_id']}.json").read_text())
    assert record["measurement"]["qc"]["status"] == "valid"


def test_the_digest_binds_the_curves_and_groupings_the_scientist_saw(clean):
    bdir, gid = clean
    _add_curve(bdir, gid)
    R.build_records(bdir)
    digest = RV.review(bdir)["listing"]
    _add_curve(bdir, gid)  # re-processed: the same result id, a new plot and so new files
    png = bdir / "processing" / gid / "review_plot.png"
    png.write_bytes(png.read_bytes() + b"\0")
    b = M.load(bdir)
    _result(b, "p-zz")["outputs"]["files"][1]["sha256"] = hashlib.sha256(png.read_bytes()).hexdigest()
    M.save_bundle(bdir, b)
    R.build_records(bdir)
    with pytest.raises(RV.ReviewRefused):
        RV.accept(bdir, by=BY["by"], listing=digest, apply=True)
    assert B.TAKEN_KEY in _result(M.load(bdir), "p-zz")  # nothing was recorded


def _answer_what_blocks(bdir: Path, gid: str) -> None:
    """Answer every value the record needs (the scientist's synthetic word), as the skill would after asking."""
    words = {"sample.material.name": "ZzTestCat oxide", "attribution.produced_by.group": "Quillfeather group",
             "attribution.produced_by.organization": "Quillfeather Institute"}
    for _ in range(4):
        b = M.load(bdir)
        g = next(x for x in b["record_groups"] if x["group_id"] == gid)
        _, comp = R.compose_group(b, g, bdir)
        need = [m["path"] for m in comp["missing_required"] if m.get("from") != "an approved processing result"]
        if not need:
            return
        rid = next(r["run_id"] for r in b["runs"] if r["run_key"] in g["member_run_keys"])
        inverse = {v: k for k, v in R.FIELD_REMAP.items()}
        for path in need:
            paths = {path, inverse.get(path, path)}
            target = next((m["value_id"] for m in b["missing_values"] if m["target_field_path"] in paths
                           and m["run_id"] == rid), None) or next(
                (m["value_id"] for m in b["missing_values"] if m["target_field_path"] in paths and m["run_id"] is None),
                None) or next((c["candidate_id"] for c in b["candidates"] if c["target_field_path"] in paths
                               and c["run_id"] in (rid, None)), None)
            allowed = B.allowed_values(path)
            value = words.get(path) or (sorted(allowed)[0] if allowed else "Quillfeather")
            if path == "context.electrochemistry.potential_scale":
                value = "RHE" if not allowed or "RHE" in allowed else sorted(allowed)[0]
            M.decide(bdir, target_ids=[target], decision="correct", value=value, **BY)


def test_the_final_check_lists_a_yellow_grouping_and_needs_the_same_yes(clean, tmp_path, fake_upstream_env):
    """The curve is approved by the scientist on its own (QC status stated), the grouping is left as the rule took it:
    the record exports, and the final check lists the grouping and needs the same yes as a yellow value."""
    bdir, gid = clean
    _add_curve(bdir, gid)
    _answer_what_blocks(bdir, gid)
    M.decide(bdir, target_ids=["p-zz"], decision="approve", value=None, qc_status="valid", **BY)
    R.build_records(bdir)
    out = tmp_path / "records"
    exported = R.export_records(bdir, out, run_portal=_portal)
    assert exported["exported"], exported
    check = RV.final_check(out)
    kinds = {i["kind"] for i in check["items"]}
    assert "grouping" in kinds and "curve" not in kinds and check["groupings"] == 1 and check["curves"] == 0
    assert check["stale_records"] == []  # the first listing, without --bundle, already checks the answers' age
    text = RV.render_final_check(check, records_dir=str(out))
    assert "a grouping I chose" in text and "grouping I chose" in RV.final_check_question(check)
    # one aggregation: the record's own colours (what status sums over the records) count the same yellow items
    comp = json.loads((bdir / "drafts" / f"{gid}.composition.json").read_text())
    assert B.count_colours([comp["field_colours"]])["yellow"] == check["values"]
    # the yes covers them like any yellow value, and the bundle keeps it (kind curve / grouping)
    done = RV.accept_guesses(out, bdir, digest=check["digest"], by=BY["by"])
    assert done["recorded"] and B.validate_bundle(M.load(bdir)) == []
    [d] = B.submit_decisions(M.load(bdir))
    assert "grouping" in {i["kind"] for i in d[B.SUBMIT_ITEMS_KEY]}
    # an answer given after the export makes the first listing say the records are older than the answers
    M.decide(bdir, target_ids=[gid], decision="confirm", value=None, **BY)
    assert RV.final_check(out)["stale_records"]
    assert "older than your answers" in RV.render_final_check(RV.final_check(out), records_dir=str(out))
    index = json.loads((out / R.EXPORT_INDEX).read_text())
    assert all(not Path(r["bundle_dir"]).is_absolute() for r in index["records"])  # never an absolute path


# --- the review page -----------------------------------------------------------------------------------------------------


_IDS = re.compile(r"\b(?:rg-[0-9a-f]{6,}|cand-\d+|miss-\d+|conf-\d+|d-\d{5}|Q-[0-9a-f]{6,}|isaac\.[a-z_]+\.[a-z_.]+|p-zz)\b")


def _page(bdir: Path, expect: int = 0) -> str:
    # slice 5f: with no record built the page is still written and the exit is 1, as review --json's
    assert cli.main(["bundle", "review", str(bdir), "--html"]) == expect
    return (bdir / RP.PAGE_DIR / RP.PAGE_FILE).read_text(encoding="utf-8")


def test_the_page_is_one_self_contained_file_with_every_colour_labelled_and_no_ids(clean):
    bdir, gid = clean
    _add_curve(bdir, gid)
    R.build_records(bdir)
    page = _page(bdir)
    assert page.startswith("<!doctype html>") and "<meta charset=\"utf-8\">" in page
    assert list(RP.iter_urls(page)) == []  # no http(s) and no protocol-relative reference
    assert not re.search(r"<(?:link|iframe|img[^>]+src=\"(?!data:))\b", page) and "@import" not in page
    assert "url(" not in page and not re.search(r"<script[^>]*\bsrc=", page)
    assert page.count("<script>") == 1 and RP.PRINT_SCRIPT in page  # the one inline print handler, nothing fetched
    assert "details>*:not(summary){display:block!important}" in page  # print shows closed sections too
    assert "prefers-color-scheme:dark" in page and "@media print" in page
    for colour, label in ((B.COLOUR_GREEN, "From your files"), (B.COLOUR_YELLOW, "Worked out"),
                          (B.COLOUR_RED, "Needs you"), (B.COLOUR_GREY, "Not stated — optional")):
        # a colour is never carried by colour alone: every marker carries its words
        assert re.search(rf'class="mark mark-{colour}"><span class="dot" aria-hidden="true"></span>{re.escape(label)}',
                         page), label
    text = RP.visible_text(page)
    assert not _IDS.findall(text), _IDS.findall(text)
    # the processed curve's plot is embedded, with the scans kept and left out and why
    assert 'src="data:image/png;base64,' in page and "the scan stopped early" in text
    assert "How to change something" in text and "Tell Claude in the chat" in text
    # review M2: the example names a sample on this page, never a fixed one
    assert "ZZ1 is powder" not in text and re.search(r"the form of sample \S+ is powder", text)


def test_the_page_puts_what_needs_the_scientist_first(clean):
    bdir, gid = clean
    R.build_records(bdir)
    text = RP.visible_text(_page(bdir))
    first, records = text.index("What needs you first"), text.index("The records")
    assert first < records
    head = text[first:records]
    assert "Needs you" in head and "Is it one record?" in head  # a grouping with a problem is asked there
    # inside a record, what it needs comes before what it has
    rec = text[records:]
    assert rec.index("Needs you") < rec.index("From your files")


def test_a_guess_shows_its_quote_with_its_file_and_line():
    entries = [{"source_type": "document", "source_file": "ZZ_logbook.txt", "locator": "line 9",
                "quote": "the ZZ1 electrode, pressed pellet"},
               {"source_type": "derivation", "rule": B.FILL_READING_INFERRED_RULE_ID, "guess": True,
                "quote": "pressed pellet", "source_file": "ZZ_logbook.txt", "locator": "line 9", "value_id": "miss-1"}]
    label, src = RP.field_source(entries, B.COLOUR_YELLOW)
    assert label == "guess" and src["quote"] == "pressed pellet" and src["where"] == "ZZ_logbook.txt, line 9"
    page = RP.render_page({"beamtime": "ZZ beamtime", "built": True, "stale": False, "older_format": False,
                           "totals": {"green": 0, "yellow": 1, "red": 0, "grey": 0}, "needs_first": [],
                           "questions_left": [], "groups_asked": [], "curves_waiting": [],
                           "guesses": [{"field": "sample form", "value": "pellet", "label": label, "source": src,
                                        "records": 1}],
                           "records": []})
    text = RP.visible_text(page)
    assert "My guess" in text and "pressed pellet" in text and "ZZ_logbook.txt, line 9" in text
    # an answer is the scientist's, with its date
    assert RP.field_source([{"source_type": "user_confirmation", "timestamp": "2026-11-27T09:00:00Z"}],
                           B.COLOUR_GREEN) == ("answer", {"text": "your answer on 27 Nov 2026"})


def test_the_page_does_not_crash_with_no_records_and_no_processing(pristine_bundle, tmp_path):
    bdir = tmp_path / "b"
    shutil.copytree(pristine_bundle, bdir)  # imported, not grouped: no record, no processing
    out = tmp_path / "elsewhere" / "page.html"
    # slice 5f (inverted): no record built: the page is still written, and the exit is review --json's (1, its reason)
    assert cli.main(["bundle", "review", str(bdir), "--html", "--out", str(out)]) == 1
    text = RP.visible_text(out.read_text(encoding="utf-8"))
    assert "No record is built yet" in text and "What needs you first" in text
    assert cli.main(["bundle", "review", str(bdir), "--out", str(out)]) == 2  # --out goes with --html


def test_an_older_bundle_is_stale_until_its_next_write_takes_the_clean_group(clean):
    bdir, gid = clean
    b = json.loads((bdir / "bundle.json").read_text())
    for o in [*b["record_groups"], *(b.get("processing_results") or ())]:
        o.pop(B.TAKEN_KEY, None)  # a 1.22.0 build stored no taken block
    b["format_version"] = "1.22.0"
    (bdir / "bundle.json").write_bytes(B.encode(b))
    old = M.load(bdir)
    assert B.validate_bundle(old) == [] and B.needs_format_upgrade(old)
    assert not any(B.group_builds_record(g) for g in old["record_groups"])  # nothing taken under the old label
    assert ST.status(bdir)["facts"]["format"]["upgrade_on_next_write"] is True
    assert "older version of the skill" in RP.visible_text(_page(bdir, expect=1))  # no record built yet
    out = R.build_records(bdir)  # its write raises the label and takes the clean group
    saved = M.load(bdir)
    assert saved["format_version"] == B.FORMAT_VERSION
    assert sorted(d["group_id"] for d in out["drafts"]) == sorted([gid, *_weighed(saved)])  # slice 5h
    assert any(B.FORMAT_VERSION in (u.get("to_format_version") or "") for u in saved.get("format_upgrades") or ())


# --- asked once for the beamtime, in words (item 10) ---------------------------------------------------------------------


@pytest.mark.parametrize("path, ask", [
    ("context.electrochemistry.reaction", "Which reaction was studied in this beamtime?"),
    ("context.reaction.name", "Which reaction was studied in this beamtime?"),
    ("context.reaction.catalysis", "What type of catalysis was studied in this beamtime?"),
    ("context.reaction.drive", "What drove the reaction in this beamtime?"),
    (B.CONTROL_MODE_PATH, "How was the cell controlled in this beamtime?"),
])
def test_a_field_asked_once_for_the_beamtime_is_asked_as_such(path, ask):
    assert P.ask_in_beamtime(path) == ask
    assert "the the" not in ask and "electrodes" not in ask
    assert P.beamtime_applies(79) == "It applies to 79 measurements."
    assert P.beamtime_applies(79, 2) == ("It applies to 79 measurements; 2 record groups whose files suggest something "
                                         "else are asked on their own.")


def _reaction_family(bdir: Path) -> None:
    """Three groups whose files suggest OER for the reaction, one HER (made in the bundle: the corpus states none)."""
    b = M.load(bdir)
    base = next(c for c in b["candidates"] if c["target_field_path"] == B.POTENTIAL_SETPOINT_PATH
                and c["run_id"] == "run-001")
    n = 9100
    for rid, v in (("run-001", "OER"), ("run-002", "OER"), ("run-003", "OER"), (CLEAN_RUN, "HER")):
        c = json.loads(json.dumps(base))
        n += 1
        c.update(candidate_id=f"cand-{n}", run_id=rid, target_field_path=REACTION, value=v,
                 extracted_state=B.STATE_NEEDS_REVIEW, statement_key="reaction_statement")
        for e in c["evidence"]:
            e["literal_value"], e["normalization"] = v, []
        b["candidates"].append(c)
    M.save_bundle(bdir, b)


def _family(bdir: Path) -> dict:
    [fam] = [q for q in Q.consolidate(M.load(bdir))["questions"]
             if q.get("target_field_path") == REACTION and q["scope"] == "experiment"]
    return fam


def test_the_beamtime_question_keeps_its_wording_once_a_sample_is_answered(clean):
    """The 5a replay: once a sample field was answered, the beamtime question was rebuilt as a SAMPLE question of "the
    whole beamtime" ("… for the the whole beamtime electrodes (no. 01, 02, …)", "About: 79 measurements of sample the
    whole beamtime"). It stays a beamtime question, said as one."""
    from isaac_api.local_import import plain_asks as PA

    bdir, _ = clean
    _reaction_family(bdir)
    before = _family(bdir)
    b = M.load(bdir)
    target = next((m["value_id"] for m in b["missing_values"] if m["target_field_path"] == "sample.material.name"
                   and m["run_id"] == "run-004"), None) or next(
        c["candidate_id"] for c in b["candidates"] if c["target_field_path"] == "sample.material.name"
        and c["run_id"] == "run-004")
    M.decide(bdir, target_ids=[target], decision="correct", value="ZzTestCat oxide", **BY)
    fam = _family(bdir)
    assert fam["question_id"] == before["question_id"] and fam["sample_family"]["basis"] == Q.BEAMTIME_FAMILY_KEY
    assert "whole beamtime electrodes" not in fam["text"] and "sample the whole beamtime" not in fam["text"]
    b = M.load(bdir)
    payload = Q.consolidate(b)
    [plain] = PA.annotate([fam], b, bdir, payload)
    assert "this beamtime" in plain["ask"] and "the the" not in plain["ask"] and "electrodes" not in plain["ask"]
    assert plain["about"] == "It applies to 3 measurements; 1 record group whose files suggest something else is asked on its own."


def test_answering_the_beamtime_question_lands_on_each_member_group_but_not_the_exception(clean):
    bdir, _ = clean
    _reaction_family(bdir)
    fam = _family(bdir)
    assert len(fam["asked_once_for_beamtime"]["exceptions"]) == 1
    assert cli.main(["bundle", "decide", str(bdir), "--question", fam["question_id"], "--decision", "confirm",
                     "--by", BY["by"]]) == 0
    b = M.load(bdir)
    state = {c["run_id"]: c["value_state"] for c in b["candidates"] if c["target_field_path"] == REACTION}
    assert state["run-001"] == state["run-002"] == state["run-003"] == B.STATE_SCIENTIST_CONFIRMED
    assert state[CLEAN_RUN] != B.STATE_SCIENTIST_CONFIRMED  # the group whose files say HER is asked on its own


# --- wording: the attribution field is "organization" (item 6) ------------------------------------------------------------


def test_the_attribution_field_is_called_organization_in_both_ports():
    path = "attribution.produced_by.organization"
    assert P.FIELD_ASK[path] == "Which organization produced this data?" and P.FIELD_NOUN[path] == "organization"
    ts = (Path(__file__).resolve().parents[2] / "web" / "src" / "lib" / "plainQuestions.ts").read_text(encoding="utf-8")
    assert "'Which organization produced this data?'" in ts and f"'{path}': 'organization'" in ts
    assert "institution" not in ts.lower()


def test_the_page_says_so_when_the_questions_could_not_be_read(clean, monkeypatch):
    """Review I2: a failure to read the questions never reads as "Every record has what it needs"."""
    bdir, _ = clean
    R.build_records(bdir)

    def broken(*a, **k):
        raise RuntimeError("synthetic")

    monkeypatch.setattr(Q, "consolidate", broken)
    text = RP.visible_text(_page(bdir))
    assert "The questions could not be read just now" in text and "isaac bundle questions" in text
    assert "Every record has what it needs" not in text


def test_the_page_names_the_local_completeness_check_when_it_holds_records():
    page = RP.render_page({"beamtime": "ZZ beamtime", "built": True, "stale": False, "older_format": False,
                           "totals": {}, "needs_first": [], "questions_left": [], "groups_asked": [],
                           "curves_waiting": [], "guesses": [], "records": [], "completeness_held": 2})
    text = RP.visible_text(page)
    assert "2 records may still be held back" in text and "Every record has what it needs" not in text


# --- asked once when some groups have no suggestion (review M3) -------------------------------------------------------


def _asked(i: int, value, kind: str = "missing_value") -> dict:
    return {"question_id": f"Q-m{i}", "kind": kind, "scope": f"group:g{i}", "target_field_path": REACTION,
            "targets": [{"kind": "missing_value", "id": f"m{i}"}], "per_scope_targets": {f"group:g{i}": [f"m{i}"]},
            "blocking": True, "tier": Q.TIER_BLOCKING, "why": "SYN", "text": "SYN.", "hints": [],
            "applies_to": {"runs": 2}, "allowed_decisions": ["correct", "defer"], "blocks_group_ids": [f"g{i}"],
            **({"suggested": {"value": value}} if value is not None else {})}


def test_groups_with_no_suggestion_are_asked_once_and_one_with_a_suggestion_stays_apart():
    questions = [_asked(1, None), _asked(2, None), _asked(3, "OER")]
    [fam] = Q._beamtime_family_questions(questions, {"candidates": []})
    assert fam["sample_family"]["member_questions"] == ["Q-m1", "Q-m2"]
    assert fam["asked_once_for_beamtime"]["suggested"] is None
    assert fam["asked_once_for_beamtime"]["exceptions"] == [{"question_id": "Q-m3", "scope": "group:g3"}]
    assert "give" not in fam["text"].split("same suggestion.")[1].split("One answer")[0]  # no value is claimed
    assert "--decision correct --value <value>" in fam["answer_command"]
    assert fam["applies_to"]["runs"] == 4 and P.beamtime_applies(4, 1) == (
        "It applies to 4 measurements; 1 record group whose files suggest something else is asked on its own.")


def test_one_group_with_no_suggestion_stays_apart_from_the_groups_that_share_one():
    questions = [_asked(1, "OER"), _asked(2, "OER"), _asked(3, None)]
    [fam] = Q._beamtime_family_questions(questions, {"candidates": []})
    assert fam["sample_family"]["member_questions"] == ["Q-m1", "Q-m2"]
    assert fam["asked_once_for_beamtime"]["suggested"] == "OER"
    assert [e["question_id"] for e in fam["asked_once_for_beamtime"]["exceptions"]] == ["Q-m3"]
    assert questions[2].get("asked_for_sample_by") is None  # asked on its own
