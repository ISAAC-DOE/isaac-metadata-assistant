"""Slice 5b of the 28 Nov 2026 design (bundle format 1.23.0, DEC-101): record groups and clean curves taken by rule,
red meaning what blocks (grey for an optional field nothing states), the review page (`bundle review --html`), the
beamtime-wide wording, and the follow-ups of slice 5a's real-data replay. Synthetic data only (the multi-operator corpus:
ZZ1, ZZ2, ZZ3; names such as Quillfeather and ZzTestCat are unmistakably fake)."""

from __future__ import annotations

import copy
import hashlib
import json
import math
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
    assert B.FORMAT_VERSION == "1.31.0" == B._VERSION_ORDER[-1] and B.FILL_RULE_SET == 11  # 1.24.0 (DEC-102)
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
    # the page says it plainly, once (slice 5g, item 1): the end review's one yes approves it, never a red ask first
    text = RP.visible_text(_page(bdir))
    head = text[text.index("Left for you"):text.index("What the records say")]
    # (since 5h other records with no curve yet say so there, in one line: that is not this curve's ask)
    assert "Is the processed curve" not in head and "qc status" not in head
    assert RP.END_YES_CURVE_ASK in text and "approves this processed curve (QC status valid)" in text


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
    # the processed curve is DRAWN small (an inline SVG from its normalised file; slice 5g, item 9), the full plot is
    # named by its file in the bundle's processing folder, with the scans kept and left out and why
    assert '<svg class="curve-svg"' in page and 'src="data:image/png;base64,' not in page
    assert "review_plot.png" in text and "processing folder" in text and "the scan stopped early" in text
    assert "How to change something" in text and "Tell Claude in the chat" in text
    assert "How to read this page" in text and "What happens next" in text and "through the ISAAC portal" in text
    # review M2: the example names a sample on this page, never a fixed one
    m = re.search(r"the form of sample (\S+) is powder", text)
    assert m and m.group(1) in text[text.index("What the records say"):text.index("What happens next")]  # on this page


def test_the_page_puts_what_needs_the_scientist_first(clean):
    bdir, gid = clean
    R.build_records(bdir)
    text = RP.visible_text(_page(bdir))
    first, records = text.index("Left for you"), text.index("What the records say")
    assert text.index("Needs you") < first < records  # the count of what needs you opens the page
    head = text[first:records]
    assert "one record?" in head and "To answer" in head  # a grouping with a problem is asked there, with how
    # inside a record, what it needs comes before what it has
    rec = text[re.search(r"The \d+ records?\b", text).start():]
    assert "Needs you" in rec  # each record says what it still needs (its rows: test_5g_7)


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
    assert "No record is built yet" in text and "Left for you" in text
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
    assert "The questions could not be read just now" in text and "may be missing some" in text
    assert "Every record has what it needs" not in text


def test_the_page_names_the_local_completeness_check_when_it_holds_records():
    page = RP.render_page({"beamtime": "ZZ beamtime", "built": True, "stale": False, "older_format": False,
                           "totals": {}, "needs_first": [], "questions_left": [], "groups_asked": [],
                           "curves_waiting": [], "guesses": [], "records": [], "completeness_held": 2,
                           "completeness": {"held": 2, "conditions": {"the potential": 2}, "questions": 1}})
    text = RP.visible_text(page)
    # slice 5g (item 4): plainly, with what to do
    assert "2 records would still be held back" in text and "Every record has what it needs" not in text
    assert "The potential (in 2): give the potential for each record, or say to leave it out on purpose" in " ".join(
        text.split())
    assert "Claude asks 1 question for these next" in text
    assert "leave it out on purpose" in text and "local completeness check" not in text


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


# --- slice 5g: the review page, polished (what the real 94-run page showed) ----------------------------------------------


def _rec(data: dict, gid: str) -> dict:
    """The page's record of group ``gid`` (since slice 5h the corpus builds several records: groups whose condition
    disagreement the evidence weighs are taken by rule too)."""
    [rec] = [r for r in data["records"] if r["group_id"] == gid]
    return rec


def _between(text: str, start: str, end: str) -> str:
    return text[text.index(start):text.index(end)]


def test_5g_1_a_clean_curve_is_approved_by_the_one_yes_said_once_at_the_end_not_as_a_red_ask(clean):
    bdir, gid = clean
    _add_curve(bdir, gid)
    R.build_records(bdir)
    data = RP.page_data(bdir)
    assert not [r for r in data["needs_first"] if not r.get("unprocessed") and ("curve" in r["ask"]
                                                                                 or r["field"] == "qc status")]
    rec = _rec(data, gid)
    assert data["end_yes"]["curves"] == [rec["title"]["label"]] and data["end_yes"]["warned"] == []
    assert rec["title"]["label"] in data["end_yes"]["groupings"]
    [qc] = [n for n in rec["needs"] if n["path"] == "measurement.qc.status"]
    assert qc["end_yes"] and qc["ask"] == RP.END_YES_CURVE_ASK and qc["colour"] == B.COLOUR_RED  # the colour stands
    text = RP.visible_text(RP.render_page(data))
    box = text[text.index("Taken in by your one “looks right”"):text.index("What the records say")]
    assert text.index("Left for you") < text.index("Taken in by your one “looks right”") < text.index("What the records say")
    assert "Your one “looks right” approves this processed curve (QC status valid) and confirms the " in box


def test_5g_1_many_clean_curves_are_one_line_and_warned_curves_one_ask_with_the_list_folded():
    data = {"end_yes": {"curves": [f"SYN_{i:02d}" for i in range(76)], "groupings": [f"SYN_{i:02d}" for i in range(76)]}}
    assert "approves these 76 processed curves (QC status valid) and confirms the 76 groupings I chose" in \
        RP.visible_text("".join(RP._one_yes_section(data)))
    page = RP.render_page({**_empty(), "curves_waiting": [{"label": f"SYN_{i}", "why": ["a single scan"]} for i in range(4)]})
    text = RP.visible_text(page)
    head = _between(text, "Left for you", "What happens next")
    assert head.count("processed curve") == 1 and "4 processed curves have a warning: keep or leave out?" in head
    assert '<details class="names"><summary>show the 4 measurements</summary>' in page


def test_5g_1_a_curve_taken_with_a_warning_is_in_the_end_box_with_its_warning_not_an_ask(clean):
    """Since slice 5h (DEC-106) a curve whose only warning is a QC warn is TAKEN, yellow: the end box says it was taken
    with a warning (in plain words) and that the yes keeps it unless left out; it is not an ask."""
    bdir, gid = clean
    _add_curve(bdir, gid, verdict="warn")
    R.build_records(bdir)
    data = RP.page_data(bdir)
    rec = _rec(data, gid)
    assert data["curves_waiting"] == [] and data["end_yes"]["curves"] == [rec["title"]["label"]]
    [w] = data["end_yes"]["warned"]
    assert w["label"] == rec["title"]["label"] and "its quality checks gave a warning" in w["why"]
    assert "it rests on a single scan" in w["why"] and rec["curve"]["warnings"] == w["why"]
    text = " ".join(RP.visible_text(RP.render_page(data)).split())
    box = text[text.index("Taken in by your one “looks right”"):text.index("What the records say")]
    assert "One of these curves was taken with a warning: say which to leave out first" in box
    assert "Warning: its quality checks gave a warning." in text
    head = text[text.index("Left for you"):text.index("Taken in by your one “looks right”")]
    assert "have a warning: keep or leave out" not in head and "has a warning: keep or leave out" not in head
    assert "single_scan" not in text


def test_5g_1_a_curve_with_a_hard_warning_is_still_said_once_not_as_series_or_outputs_asks(clean):
    bdir, gid = clean
    _add_curve(bdir, gid, verdict="pass", flags=("no_energy_reference",))  # a caveat that needs its own approval
    R.build_records(bdir)
    data = RP.page_data(bdir)
    assert data["curves_waiting"] and data["end_yes"]["curves"] == []
    assert not [r for r in data["needs_first"] if not r.get("unprocessed") and "curve" in r["ask"]]
    rec = _rec(data, gid)
    assert all(n.get("curve_warned") for n in rec["needs"] if n["path"] in R.STRUCTURED_REQUIRED)
    assert rec["waiting_picture"].get("svg")  # the warned curve is drawn too: it is the one to look at
    text = RP.visible_text(RP.render_page(data))
    assert "1 processed curve has a warning: keep or leave out?" in text
    assert "no energy reference: no scan of the beamtime was aligned" in text


def test_5g_1_a_taken_curve_with_a_logbook_remark_is_asked_one_by_one_never_by_the_one_yes(clean, monkeypatch):
    """1.27.0 (DEC-106, review.py ``curves_one_by_one``): a curve whose record carries a logbook remark that something
    went wrong is not approved by the one yes: since 2 Dec 2026 (remark_review) it is ONE decision per remark, the
    remark quoted; not in the end box."""
    bdir, gid = clean
    _add_curve(bdir, gid)
    R.build_records(bdir)
    fresh = R.fresh_compositions

    def with_remark(bundle_dir, bundle, **kw):
        out = fresh(bundle_dir, bundle, **kw)
        for g, _draft, comp in out:
            if g == gid:
                comp["logbook_remarks"] = [{"text": "potentiostat jumped <b>"}]
        return out

    monkeypatch.setattr(R, "fresh_compositions", with_remark)
    data = RP.page_data(bdir)
    rec = _rec(data, gid)
    [qc] = [n for n in rec["needs"] if n["path"] == "measurement.qc.status"]
    assert qc.get("one_by_one") and not qc.get("end_yes") and qc["ask"] == RP.ONE_BY_ONE_ASK
    assert data["end_yes"]["curves"] == [] and data["curves_one_by_one"] == [
        {"label": rec["title"]["label"], "remarks": ["potentiostat jumped <b>"]}]
    page = RP.render_page(data)
    text = " ".join(RP.visible_text(page).split())
    head = text[text.index("Left for you"):text.index("What the records say")]
    assert "1 record of" in head and "carries a logbook remark that something went wrong: keep it or leave it out?" in head
    assert "potentiostat jumped <b>" in head and "with the QC status you give" in head
    assert "potentiostat jumped &lt;b&gt;" in page and "approves this processed curve" not in text


def _empty(**kw) -> dict:
    return {"beamtime": "ZZ beamtime", "built": True, "stale": False, "older_format": False, "records": [],
            "totals": {}, "needs_first": [], "questions_left": [], "groups_asked": [], "curves_waiting": [],
            "guesses": [], **kw}


def test_5g_2_a_group_that_can_never_be_a_record_is_not_an_ask_but_a_collapsed_note(clean):
    bdir, gid = clean
    b = M.load(bdir)
    ref = next(g for g in b["record_groups"] if g["group_id"] != gid and g["status"] == "proposed")
    ref["role"] = "reference"
    runs = {r["run_key"]: r for r in b["runs"]}
    for k in ref["member_run_keys"]:
        runs[k]["run_candidate"] = False
    M.save_bundle(bdir, b)
    R.build_records(bdir)
    data = RP.page_data(bdir)
    label = R.group_labels(M.load(bdir))[ref["group_id"]]
    assert label not in [g["label"] for g in data["groups_asked"]]
    assert {"label": label, "why": "a reference standard"} in data["not_records"]
    page = RP.render_page(data)
    text = RP.visible_text(page)
    assert f"Is {label} one record?" not in text and "Not records (standards and alignment)" in text
    assert '<details class="more not-records"><summary>' in page  # collapsed: closed by default


def _env_bundle() -> dict:
    runs = [{"run_id": f"run-{i}", "stem": f"SYN_{i:02d}"} for i in range(1, 6)]
    return {"runs": runs, "candidates": [],
            "missing_values": [{"value_id": f"m{i}", "run_id": f"run-{i}"} for i in range(1, 6)]}


def _env_q(qid: str, ids, **kw) -> dict:
    return {"question_id": qid, "kind": "missing_value", "target_field_path": B.ENVIRONMENT_PATH, "blocking": True,
            "targets": [{"kind": "missing_value", "id": i} for i in ids], "applies_to": {"runs": len(ids)}, **kw}


def test_5g_3_while_the_environment_convention_is_open_its_measurements_are_asked_once():
    from isaac_api.local_import import plain_questions as PQ

    conv = {"question_id": "Q-conv", "kind": "environment_convention", "blocking": True,
            "covers_value_ids": ["m1", "m2", "m3"], "applies_to": {"runs": 3},
            "targets": [{"kind": "experiment", "id": "experiment"}]}
    every = _env_q("Q-a", ["m1", "m2"])          # every measurement it asks, the convention asks: not shown
    some = _env_q("Q-b", ["m3", "m4", "m5"])     # m4 and m5 the convention does not reach: shown for those only
    ask_conv = PQ.environment_convention_ask(3, "SYN_01, SYN_02, SYN_03")
    asks = RP.open_asks(_env_bundle(), [conv, every, some], [ask_conv, "Was this done operando, in situ, ex situ or "
                                                             "in silico?", "Was this done operando, in situ, ex situ "
                                                             "or in silico?"])
    assert len(asks) == 2
    [c, own] = asks
    assert c["about"] == 3 and c["measurements"] == ["SYN_01", "SYN_02", "SYN_03"] and "SYN_01" not in c["ask"]
    assert own["about"] == 2 and own["measurements"] == ["SYN_04", "SYN_05"] and own["questions"] == 1
    # a question built from several measurements' questions, its count summed before the convention took its share,
    # is counted from what it still asks
    summed = _env_q("Q-c", ["m4", "m5"], applies_to={"runs": 5})
    [_, own] = RP.open_asks(_env_bundle(), [conv, summed], [ask_conv, "Was this done operando, in situ, ex situ or in "
                                                             "silico?"])
    assert own["about"] == 2
    # with the convention answered (not among the blocking questions), the measurement's own question is shown whole
    [alone] = RP.open_asks(_env_bundle(), [every], ["Was this done operando, in situ, ex situ or in silico?"])
    assert alone["about"] == 2


def test_5g_4_the_completeness_hold_is_said_only_for_what_the_open_asks_do_not_settle():
    gates = {"g1": {"ready": False, "conditions": [{"condition": "filter", "state": "open"}]},
             "g2": {"ready": False, "conditions": [{"condition": "potential_magnitude", "state": "open"},
                                                   {"condition": "filter", "state": "in_record"}]},
             "g3": {"ready": True, "conditions": []}}
    blocking = {"question_id": "Q-1", "blocking": True,
                "completeness": {"group_ids": ["g1"], "conditions": ["filter"]}}
    later = {"question_id": "Q-2", "blocking": False,
             "completeness": {"group_ids": ["g2"], "conditions": ["potential_magnitude"]}}
    out = RP.held_after_asks(gates, [blocking, later])
    assert out == {"held": 1, "held_records": 1, "held_groupings": 0, "conditions": {"the potential": 1},
                   "questions": 1}
    # everything settled by the open asks: nothing is said
    assert RP.held_after_asks({"g1": gates["g1"]}, [blocking])["held"] == 0
    text = RP.visible_text(RP.render_page(_empty(completeness_held=0, completeness={"held": 0})))
    assert "held back" not in text


def test_5g_5_an_ask_is_one_line_with_its_count_and_long_name_lists_fold():
    from isaac_api.local_import import plain_questions as PQ

    names = ", ".join(f"SYN_{i:02d}" for i in range(8)) + " and 76 more"
    line, listed = RP.short_ask(PQ.environment_convention_ask(84, names))
    assert line == "Were these 84 measurements, held at a potential in electrolyte, operando or in situ?"
    assert listed == names
    assert RP.short_ask("What form was sample ZZ1 (no. 01) in?") == ("What form was sample ZZ1 (no. 01) in?", None)
    page = RP.render_page(_empty(questions_left=[{"ask": line, "about": 84, "questions": 1,
                                                  "measurements": [f"SYN_{i:02d}" for i in range(84)]}]))
    text = RP.visible_text(page)
    # review (minor): the ask already says how many, so the count is not repeated
    assert line in text and "show the 84 measurements" in text and "(84 measurements)" not in text
    assert '<details class="names"><summary>show the 84 measurements</summary>' in page


def test_5g_6_the_measured_data_checks_say_what_they_share_once_and_each_item_in_a_line():
    import test_local_import_data_checks as DCT
    from isaac_api.local_import import data_checks as DC

    b = DCT._ladder_bundle()
    b["conflicts"].append({**DCT._filter_conflict("run-003", 35, 20), "conflict_id": "conf-010"})
    for r in b["processing_results"]:
        for s in r["acquisition"]["scans"]:
            s["i0_gain"] = 2e-9 if r["group_id"] == "g1" else 1e-9
    series = DCT._gain_series()
    b["runs"] += series["runs"]
    b["record_groups"] += series["record_groups"]
    b["processing_results"] += series["processing_results"]
    # the sample as the files write it: the reading's literal, and the electrode number said as such
    b["candidates"] = [{"candidate_id": "c-7", "evidence": [{"literal_value": "ZZ7"}]},
                       {"candidate_id": "c-7n", "evidence": [{"literal_value": "03"}]}]
    for g in b["record_groups"]:
        if g["basis"]["sample"]["sample_name"]["value"] == "zz7":
            g["basis"]["sample"]["sample_name"]["candidate_ids"] = ["c-7"]
            g["basis"]["sample"]["sample_or_electrode_number"] = {"value": "03", "kind": "literal",
                                                                  "candidate_ids": ["c-7n"]}
    checks = DC.beamtime_checks(b)
    filters = [i for i in checks["items"] if i["check"] == "filter_count_rate"]
    assert len(filters) == 2 and checks["shared"]["ladder"] and checks["shared"]["gain_assumption"]
    for i in checks["items"]:
        assert "This beamtime's other scans" not in i["brief"] and "A/V sensitivity" not in i["brief"]
        assert len(i["brief"]) < len(i["said"]) or i["brief"] == i["said"]
    # every reader but the page keeps the full sentence
    assert all("This beamtime's other scans" in i["said"] for i in filters)
    page = RP.render_page(_empty(data_checks=checks))
    text = RP.visible_text(page)
    section = text[text.index("What the measured data shows"):]
    assert page.count('class="fields ladder"') == 1 and section.count("A/V sensitivity") == 1
    assert "ZZ7, electrode 03:" in section and "Sample zz7" not in section


def test_5g_7_a_record_is_collapsed_with_a_summary_and_its_own_values_red_first(clean):
    """1 Dec 2026 (the concise page): a record is one collapsed line; opened, it shows only its own values, what it
    still needs first, each value's source with the long derivation behind "why"."""
    bdir, gid = clean
    _add_curve(bdir, gid)
    R.build_records(bdir)
    page = RP.render_page(RP.page_data(bdir))
    assert '<details class="record">' in page and '<details class="record" open' not in page
    rec = page[page.index('<details class="record">'):]
    summary = rec[:rec.index("</summary>")]
    assert "measurement" in summary and "needed" in summary
    first = rec[rec.index("<tbody>"):]
    assert first.index('class="c-red"') < first.index("</tbody>")
    assert re.search(r'<tr class="c-(\w+)"', first).group(1) == "red"  # what it needs comes first
    assert '<details class="why"><summary>why</summary>' in page


def test_5g_9_curves_are_drawn_small_so_a_page_of_90_stays_well_under_5_mb(tmp_path):
    pts = [(11000 + 0.25 * i, min(1.0, i / 800) + 0.01 * ((i * 7) % 5)) for i in range(2400)]  # a dense curve
    svg = RP.curve_svg(pts, e0=11215.3)
    assert svg.startswith('<svg class="curve-svg"') and "E0 11,215.3 eV" in svg and len(svg) < 8000
    assert "http" not in svg  # no namespace URL: inline SVG in HTML needs none, and the page names no URL
    rec = {"title": {"sample": "ZZ1", "conditions": ["0.4 V"], "label": "SYN_x"}, "measurements": 3, "rows": [],
           "needs": [], "optional": [], "grouping": {"path": "grouping", "field": "which measurements make this record",
                                                     "value": "3 measurement(s)", "colour": "yellow", "label": "worked",
                                                     "section": "Measurement", "source": {"text": "the rule"}},
           "curve": {"colour": "yellow", "label": "worked", "source": "rule", "svg": svg,
                     "files": ["processing/x/plot.png"], "scans": {"kept": 3, "dropped": []}, "statement": "S."},
           "curve_waits": [], "counts": {"green": 1}}
    page = RP.render_page(_empty(records=[copy.deepcopy(rec) for _ in range(90)]))
    assert len(page.encode("utf-8")) < 1_500_000, len(page)
    # a curve with no normalised file: its plot is embedded only when small, and only within the page's budget
    gdir = tmp_path / "processing" / "g"
    gdir.mkdir(parents=True)
    small, big = gdir / "small.png", gdir / "big.png"
    _png(small)
    big.write_bytes(small.read_bytes() + b"\0" * (RP.MAX_INLINE_PNG_BYTES + 1))

    def res(p):
        return {"outputs": {"files": [{"role": "plot", "relative_path": f"processing/g/{p.name}",
                                       "sha256": hashlib.sha256(p.read_bytes()).hexdigest()}]}}

    budget = RP._PlotBudget()
    assert RP._picture(tmp_path, res(small), budget)["plot"].startswith("data:image/png;base64,")
    assert "plot" not in RP._picture(tmp_path, res(big), budget)  # too big: named, not embedded
    assert RP._picture(tmp_path, res(big), budget)["files"] == ["processing/g/big.png"]
    empty = RP._PlotBudget(total=10)
    assert "plot" not in RP._picture(tmp_path, res(small), empty)  # the budget is spent: named, not embedded


def test_5g_8_the_page_opens_with_a_legend_and_ends_with_what_happens_next():
    text = RP.visible_text(RP.render_page(_empty()))
    assert text.index("How to read this page") < text.index("Left for you") < text.index("What happens next")
    legend = _between(text, "How to read this page", "Left for you")
    for label in ("From your files", "Your answer", "My guess", "Worked out", "Carried over", "Needs you",
                  "Not stated — optional"):
        assert label in legend
    nxt = text[text.index("What happens next"):]
    assert "in the chat" in nxt and "“looks right”" in nxt and "final check" in nxt and "ISAAC portal" in nxt


# --- slice 5g, the independent review's findings ---------------------------------------------------------------------


def test_5g_review_i1_when_only_end_yes_curves_are_red_the_page_never_says_nothing_is_needed(clean):
    bdir, gid = clean
    _add_curve(bdir, gid)
    R.build_records(bdir)
    data = RP.page_data(bdir)
    # every other red item answered (synthetic: the asks emptied), the clean curve's QC status still red
    data.update(decisions=[], needs_first=[], questions_left=[], groups_asked=[], curves_waiting=[], completeness_held=0)
    text = RP.visible_text(RP.render_page(data))
    head = _between(text, "Left for you", "What the records say")
    assert "Every record has what it needs" not in head
    assert ("Nothing is left for you to answer. Your one “looks right” at the end approves the 1 processed curve "
            "(below).") in head


def test_5g_review_i2_only_the_qc_status_waits_for_the_end_yes_anything_else_a_taken_curve_lacks_is_asked(clean):
    bdir, gid = clean
    _add_curve(bdir, gid)
    (bdir / "processing" / "processing_results.json").unlink()  # no processing time: the measured values are left out
    R.build_records(bdir)
    data = RP.page_data(bdir)
    rec = _rec(data, gid)
    by_path = {n["path"]: n for n in rec["needs"]}
    assert by_path["measurement.qc.status"].get("end_yes")
    out = by_path["descriptors.outputs"]
    assert not out.get("end_yes") and "could not go into the record" in out["ask"]
    assert "processing results file" in out["ask"] and "process this record again" in out["ask"]
    assert [r for r in data["needs_first"] if r["field"] == RV.field_words("descriptors.outputs")]


def test_5g_review_i3_a_record_with_no_processing_result_gets_one_line_to_process_it(clean):
    bdir, gid = clean
    R.build_records(bdir)  # no curve was ever made for the group
    data = RP.page_data(bdir)
    rec = _rec(data, gid)
    curve_rows = [n for n in rec["needs"] if n["section"] == "Processing"]
    assert len(curve_rows) == 1 and curve_rows[0]["ask"] == RP.NO_CURVE_ASK
    # the record's own command (with its group id) is in the data, for Claude; never on the page (no id is shown)
    assert curve_rows[0]["command"].endswith(f"--group {gid}") and curve_rows[0]["command"].startswith("isaac process")
    [line] = [r for r in data["needs_first"] if r.get("unprocessed")]
    n = len(data["records"])  # since 5h every record the corpus builds is one with no curve here
    assert line["records"] == n and n >= 1
    page = RP.render_page(data)
    text = " ".join(RP.visible_text(page).split())
    assert f"{n} record{'s' if n != 1 else ''} {'have' if n != 1 else 'has'} no processed curve yet" in text
    assert "To answer, say for example process them" in text
    assert "Is the processed curve right?" not in text and "Is the processed curve good to use?" not in text
    assert gid not in text and not _IDS.findall(text)


def test_5g_review_i4_records_and_asked_groupings_are_counted_apart_and_each_condition_says_what_to_answer():
    gates = {g: {"ready": False, "conditions": [{"condition": "sample_or_electrode_number", "state": "open"},
                                                {"condition": "filter", "state": "open"}]} for g in ("r1", "r2", "a1")}
    out = RP.held_after_asks(gates, [], record_ids=["r1", "r2"])
    assert out["held"] == 3 and out["held_records"] == 2 and out["held_groupings"] == 1
    assert out["conditions"] == {"the filter": 3, "which electrode or specimen it is": 3}
    text = " ".join(RP.visible_text(RP.render_page(_empty(
        records=[], needs_first=[{"field": "organization", "ask": "Which organization?", "records": 2}],
        completeness_held=3, completeness=out))).split())
    assert "After you answer these, 2 records on this page and 1 grouping still asked above would still be held back" \
        in text
    assert ("Which electrode or specimen it is (in 3): give which electrode or specimen it is for each record, or say "
            "to leave it out on purpose.") in text and "The filter (in 3)" in text


def test_5g_review_i5_a_warned_curve_is_worded_plainly_with_no_id_or_code(clean):
    bdir, gid = clean
    res = _add_curve(bdir, gid, verdict="warn", flags=("spots_disagree", "most_scans_dropped"))
    b = M.load(bdir)
    r = _result(b, "p-zz")
    r["qc"]["reasons"] = ["single_scan", "logbook_inferred_note_applied", "some_new_code"]
    M.save_bundle(bdir, b)
    R.build_records(bdir)
    data = RP.page_data(bdir)
    [c] = data["curves_waiting"]
    said = "; ".join(c["why"])
    assert "its quality checks gave a warning" in said and "it rests on a single scan" in said
    assert "most of its scans were left out" in said and "spots disagree" in said
    assert "a logbook note was applied as I read it" in said and "some new code" in said
    assert "ZzTestCat_run scan 2 (the scan stopped early)" in said  # which scans, and why
    page = RP.render_page(data)
    shown = RP.visible_text(page)[RP.visible_text(page).index("Left for you"):]
    for code in ("p-zz", res["group_id"], "set_scan_decision", "spots_disagree", "most_scans_dropped", "single_scan",
                 "logbook_inferred_note_applied", "verdict is warn", "some_new_code"):
        assert code not in shown[:shown.index("What the records say")], code


def test_5g_review_decimation_keeps_the_white_line_maximum_and_the_geometry_holds():
    peak = (11218.0, 1.42)
    pts = [(11150 + 0.05 * i, 1 / (1 + math.exp(-(0.05 * i - 65) / 1.5))) for i in range(4000)] + [peak]
    kept = RP.decimate(pts)
    assert len(kept) <= RP.SVG_MAX_POINTS + 2 and peak in kept and kept[0] == min(pts) and kept[-1] == max(pts)
    assert max(v for _e, v in kept) == 1.42
    svg = RP.curve_svg(pts, e0=11215.0)
    # a y tick at the curve's maximum; the drawing spans the frame from the first energy to the last
    assert ">1.42</text>" in svg and ">11,150 eV</text>" in svg and ">11,350 eV</text>" in svg
    xs = [float(p.split(",")[0]) for p in re.search(r'points="([^"]+)"', svg).group(1).split()]
    assert xs[0] == RP.SVG_LEFT and xs[-1] == RP.SVG_W - RP.SVG_RIGHT and xs == sorted(xs)
    # the E0 label sits low, beside the edge's foot, not at the top where the white line peaks
    e0_y = float(re.search(r'<text class="pt" x="[\d.]+" y="([\d.]+)"[^>]*>E0 ', svg).group(1))
    assert e0_y > RP.SVG_H / 2
    assert RP.curve_svg([(1.0, 0.5)]) is None and RP.curve_svg([(1.0, 0.5), (1.0, 0.6)]) is None


def test_5g_review_new_fields_are_escaped_and_the_html_keeps_block_content_out_of_inline_elements():
    bad = '<script>alert(1)</script>"&'
    rec = {"title": {"sample": None, "files_say": bad, "files_conditions": [bad], "conditions": [], "label": bad},
           "measurements": 1, "rows": [], "optional": [],
           "needs": [{"path": "measurement.series", "field": "processed curve", "value": "—", "colour": "red",
                      "label": "needs", "ask": RP.NO_CURVE_ASK, "command": RP.process_command(bad),
                      "section": "Processing", "source": {"text": bad}}],
           "grouping": {"path": "grouping", "field": "which measurements make this record", "value": "1 measurement",
                        "colour": "green", "label": "answer", "section": "Measurement", "source": {"text": "x"}},
           "curve": None, "curve_waits": [bad], "counts": {}}
    page = RP.render_page(_empty(
        records=[rec], not_records=[{"label": bad, "why": bad}], curves_waiting=[{"label": bad, "why": [bad]}],
        groups_asked=[{"label": bad, "why": [bad]}],
        questions_left=[{"ask": bad, "about": 2, "questions": 1, "measurements": [bad, bad + "2"], "listed": bad}],
        completeness_held=1, completeness={"held": 1, "conditions": {bad: 1}, "questions": 0},
        end_yes={"curves": [bad], "groupings": [bad]}))
    assert "<script>alert" not in page and "&lt;script&gt;alert(1)&lt;/script&gt;" in page
    # no block element inside a <summary> or a <span> (review: <p> in <summary>, <details> in <span>)
    for summary in re.findall(r"<summary>(.*?)</summary>", page, flags=re.S):
        assert not re.search(r"<(?:p|div|details|ul|table)\b", summary), summary[:120]
    for span in re.findall(r"<span[^>]*>((?:(?!</?span).)*)</span>", page, flags=re.S):
        assert not re.search(r"<(?:p|div|details|ul|table)\b", span), span[:120]


def test_5g_review_the_sample_reads_as_the_files_write_it_name_first():
    from isaac_api.local_import import data_checks as DC

    cands = {"c1": {"evidence": [{"literal_value": "ZzOx2", "locator": "filename token 3"}]},
             "c2": {"evidence": [{"literal_value": "0p7nm", "locator": "filename token 2"}]},
             "c3": {"evidence": [{"literal_value": "07", "locator": "filename token 4"}]},
             "c4": {"evidence": [{"literal_value": "800mV", "locator": "filename token 6"}]},
             "c5": {"evidence": [{"literal_value": "10", "locator": "line 4 header #P0 key `filter` (field 3)"}]}}
    g = {"basis": {"sample": {"sample_name": {"value": "zzox2", "kind": "literal", "candidate_ids": ["c1"]},
                              "loading_or_thickness": {"value": "0p7nm", "kind": "literal", "candidate_ids": ["c2"]},
                              "sample_or_electrode_number": {"value": "07", "kind": "literal", "candidate_ids": ["c3"]}},
                   "conditions": {"potential_magnitude": {"value": 0.8, "kind": "value", "candidate_ids": ["c4"]},
                                  "filter": {"value": 10, "kind": "value", "candidate_ids": ["c5"]}}}}
    assert DC.sample_said(g, cands) == "ZzOx2, 0p7nm, electrode 07"
    assert DC.conditions_said(g, cands) == ["800mV", "filter 10"]


def test_5g_review_without_the_questions_a_standard_with_a_disagreement_stays_an_ask(clean, monkeypatch):
    bdir, gid = clean
    b = M.load(bdir)
    ref = next(g for g in b["record_groups"] if g["group_id"] != gid and g["status"] == "proposed"
               and B.group_condition_conflicts(b, g))
    ref["role"] = "reference"
    M.save_bundle(bdir, b)
    R.build_records(bdir)

    def broken(*a, **k):
        raise RuntimeError("synthetic")

    monkeypatch.setattr(Q, "consolidate", broken)
    data = RP.page_data(bdir)
    label = R.group_labels(M.load(bdir))[ref["group_id"]]
    assert label in [g["label"] for g in data["groups_asked"]] and not data["not_records"]
    assert any("two ways" in w for g in data["groups_asked"] if g["label"] == label for w in g["why"])


# --- the concise page (1 Dec 2026): decisions first, grouped values, records on demand -------------------------------


def _decision(**kw) -> dict:
    d = {"kind": "question", "title": "What form was sample ZZ1 in?", "about": "None of your files say.",
         "evidence": [{"label": "From the logbook and files", "text": None, "table": None,
                       "quotes": [{"quote": "ZZ1 pressed <pellet> & dried", "where": "ZZ_log.txt, line 12",
                                   "note": "an AI reading of the files; the quote is as the reader gave it"}]},
                      {"label": "What the other records say", "text": "film on 2 records (your answer).", "quotes": [],
                       "table": None},
                      {"label": "Each run's sample reading", "text": None, "quotes": [],
                       "table": {"columns": ["Run", "Sample"], "rows": [[f"ZZ_{i}", "ZZ1"] for i in range(9)], "total": 9}}],
         "say": ["film", "powder"], "say_note": "The choices include powder, film, and 13 more.",
         "measurements": ["ZZ_01", "ZZ_02"], "pictures": [], "notes": []}
    return {**d, **kw}


def _value_row(path: str, field: str, value: str, **kw) -> dict:
    return {"path": path, "field": field, "value": value, "colour": B.COLOUR_GREEN, "label": "answer",
            "source": {"text": "your answer on 1 Dec 2026"}, "section": "Measurement", **kw}


def _rec_with(label: str, *rows: dict) -> dict:
    return {"title": {"sample": "ZZ1", "conditions": ["0.4 V"], "label": label}, "measurements": 1,
            "rows": list(rows), "needs": [], "optional": [], "grouping": None, "curve": None, "curve_waits": [],
            "counts": {}}


def test_the_page_opens_with_the_numbered_decisions_before_anything_else(clean):
    bdir, gid = clean
    _add_curve(bdir, gid)
    R.build_records(bdir)
    page = _page(bdir)
    text = RP.visible_text(page)
    order = [text.index(h) for h in ("Left for you", "Taken in by your one “looks right”", "What the records say",
                                     "More, for a look", "What happens next")]
    assert order == sorted(order)
    assert re.search(r"The \d+ records?", text[order[2]:order[4]])
    assert '<ol class="decisions"><li class="decision">' in page
    # the page's count of what needs you is the number of decisions
    data = RP.page_data(bdir)
    assert RP.write_page(bdir)["needs_you"] == len(data["decisions"]) and f"To answer {len(data['decisions'])} items, listed first" in " ".join(text.split())


def test_each_decision_shows_its_evidence_and_a_sentence_to_say():
    page = RP.render_page(_empty(decisions=[_decision()]))
    text = " ".join(RP.visible_text(page).split())
    assert "What form was sample ZZ1 in?" in text and "None of your files say." in text
    assert "ZZ1 pressed <pellet> & dried" in text and "ZZ_log.txt, line 12" in text and "an AI reading" in text
    assert "film on 2 records (your answer)." in text
    assert "To answer, say for example film · powder" in text and "13 more" in text
    assert '<details class="names"><summary>show the 2 measurements</summary>' in page
    # a long evidence table shows its first rows; the rest one click away
    assert page.count("<td>ZZ_") == 9 and "show 3 more" in text


def test_a_value_on_every_record_is_said_once_not_once_per_record():
    recs = [_rec_with(f"ZZ_{i}", _value_row("measurement.facility", "facility", "SYNFAC"),
                      _value_row("context.electrochemistry.potential_setpoint_V", "applied potential", f"0.{i} V"))
            for i in range(5)]
    text = RP.visible_text(RP.render_page(_empty(records=recs, decisions=[])))
    assert text.count("SYNFAC") == 1  # once, in "The same on every record"
    same = _between(text, "The same on every record", "Different between records")
    assert "SYNFAC" in same and "facility" in same
    assert all(f"0.{i} V" in text[text.index("Different between records"):] for i in range(5))
    # a record's detail shows only its own value
    details = text[re.search(r"The 5 records", text).start():]
    assert "0.3 V" in details and "SYNFAC" not in details


def test_with_nothing_left_the_page_says_so_and_still_shows_the_values():
    recs = [_rec_with("ZZ_1", _value_row("measurement.facility", "facility", "SYNFAC"))]
    text = RP.visible_text(RP.render_page(_empty(records=recs, decisions=[])))
    assert "Nothing is left for you to answer." in text and "What the records say" in text and "SYNFAC" in text
    unread = RP.visible_text(RP.render_page(_empty(records=recs, decisions=[], questions_unread=True)))
    assert "may be missing some" in unread and "Nothing is left for you to answer" not in unread


def test_evidence_and_values_are_escaped():
    d = _decision(title="Is <script>x</script> & y one record?",
                  evidence=[{"label": "A <b>label</b>", "text": "t < u & v", "quotes": [], "table": {
                      "columns": ["<i>c</i>"], "rows": [["<img src=x>"]], "total": 1}}], say=["say <this>"])
    recs = [_rec_with("ZZ<1>", _value_row("measurement.facility", "facility", "<SYN & FAC>"))]
    page = RP.render_page(_empty(records=recs, decisions=[d]))
    for raw in ("<script>x</script>", "<b>label</b>", "<i>c</i>", "<img src=x>", "<SYN & FAC>", "say <this>", "ZZ<1>"):
        assert raw not in page, raw
    assert "&lt;script&gt;x&lt;/script&gt; &amp; y" in page and "&lt;SYN &amp; FAC&gt;" in page


def test_the_page_says_nothing_is_sent_anywhere():
    text = RP.visible_text(RP.render_page(_empty()))
    assert "This page is a file on your computer. Nothing on it is sent anywhere; you answer in the Claude chat." in text


def test_a_worth_a_check_note_shows_beside_its_value_and_among_the_decisions():
    doubt = {"open": True, "text": "Worth a check: ZZ is not what the files say"}
    recs = [_rec_with("ZZ_1", _value_row("sample.sample_form", "sample form", "film", doubt=doubt)),
            _rec_with("ZZ_2", _value_row("sample.sample_form", "sample form", "film"))]
    from isaac_api.local_import import review_decisions as RD

    d = RD.doubt_decision(recs)
    text = RP.visible_text(RP.render_page(_empty(records=recs, decisions=[d])))
    assert text.count(doubt["text"]) == 2  # among the decisions, and on its grouped value
    assert "1 answer of yours is worth a check" in text


def test_a_page_of_90_records_is_a_fraction_of_the_old_size():
    pts = [(11000 + 0.25 * i, min(1.0, i / 800) + 0.01 * ((i * 7) % 5)) for i in range(2400)]
    svg = RP.curve_svg(pts, e0=11215.3)
    how = ("E0 of the merged, normalised curve, reported by the approved processing result. E0 sigma 0.064 eV: the grid "
           "step at E0 is 0.199 eV; 14 kept scans' own E0s scatter by 0.102 eV; added in quadrature. A long method, "
           "said once for every curve that shares it, never once per record as the old page did. ")
    shared = [_value_row(f"measurement.f{k}", f"field {k}", f"SYN value {k}") for k in range(20)]

    def rec(i: int) -> dict:
        r = _rec_with(f"SYN_{i:02d}", *shared, _value_row("context.electrochemistry.potential_setpoint_V",
                                                          "applied potential", f"{i / 10} V"))
        r["curve"] = {"colour": "yellow", "label": "worked", "source": "rule", "svg": svg, "files": ["plot.png"],
                      "scans": {"kept": 3, "dropped": []}, "statement": "S.",
                      "measured": [{"what": f"Edge {k}", "value": f"1121{i}.1 eV", "uncertainty": "± 0.06 eV",
                                    "how": how} for k in range(4)]}
        return r

    page = RP.render_page(_empty(records=[rec(i) for i in range(90)], decisions=[]))
    assert len(page.encode("utf-8")) < 800_000, len(page)
    assert page.count("SYN value 3") == 1 and page.count("added in quadrature") == 4  # each method said once


def test_review_i1_unread_questions_never_open_the_page_with_nothing_left(clean, monkeypatch):
    text = " ".join(RP.visible_text(RP.render_page(_empty(decisions=[], questions_unread=True))).split())
    assert "nothing is left for you" not in text.lower() and "the questions could not be read" in text
    bdir, _ = clean
    R.build_records(bdir)

    def broken(*a, **k):
        raise RuntimeError("synthetic")

    monkeypatch.setattr(Q, "consolidate", broken)
    assert RP.write_page(bdir)["questions_unread"] is True


def test_review_m1_a_note_added_after_page_data_still_reaches_the_decisions_and_the_record():
    doubt = {"open": True, "text": "Worth a check: ZZ late note"}
    recs = [_rec_with("ZZ_1", _value_row("sample.sample_form", "sample form", "film"))]
    recs[0]["own_rows"] = []  # as page_data left it, before the note was added
    recs[0]["rows"][0]["doubt"] = doubt
    recs.append(_rec_with("ZZ_2", _value_row("sample.sample_form", "sample form", "powder")))
    text = RP.visible_text(RP.render_page(_empty(records=recs, decisions=[])))
    assert "1 answer of yours is worth a check" in text
    assert text.count(doubt["text"]) == 3  # the decision, the grouped line, the record's own value
    closed = {"open": False, "text": "Your answer, confirmed though ZZ"}
    recs[1]["rows"][0]["doubt"] = closed
    page = RP.render_page(_empty(records=recs, decisions=[]))
    assert f'<span class="doubt">{closed["text"]}</span>' in page


def test_review_m3_held_records_are_never_under_nothing_left():
    out = {"held": 2, "held_records": 2, "held_groupings": 0, "conditions": {"the filter": 2}, "questions": 0}
    text = RP.visible_text(RP.render_page(_empty(decisions=[], completeness_held=2, completeness=out)))
    assert "Nothing is left for you to answer" not in text and "Nothing to answer now" in text
