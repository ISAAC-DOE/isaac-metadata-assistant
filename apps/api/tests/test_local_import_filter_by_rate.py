"""1.30.0 (loop 2 of the 2 Dec 2026 audit): THE FILTER BY THE I0 COUNT RATE (``isaac.fill.filter_by_i0_rate.v1``).

On a real beamtime one fact, the filter of a few runs, was asked four ways: a condition-label question (the file name
says filter35, every scan header records the filter motor at 20) and three ``resolve_conflict`` questions (runs whose
last scans, never merged into the curve, moved the filter). The I0 count rate per second settles it, because the filter
sits before I0: at one I0 gain the settings read about six times apart. The rule fills the filter the curve's own scans
record, yellow, when their rate matches this beamtime's runs whose name and headers agree on that filter and is far from
every other reading's; and it refuses (today's behaviour: asked) on two gains, too few agreeing runs, or a rate between.

SYNTHETIC data only: samples ZZ4/ZZ9, every number invented, the year 2099/2100 (the common-sense beamtime plus four
files of its own).
"""

from __future__ import annotations

import copy
import json
import shutil
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_local_import_common_sense as CST  # noqa: E402
import test_local_import_data_checks as DCT  # noqa: E402

from isaac_api.local_import import bundle as B  # noqa: E402
from isaac_api.local_import import common_sense as CS  # noqa: E402
from isaac_api.local_import import completeness as C  # noqa: E402
from isaac_api.local_import import labels as L  # noqa: E402
from isaac_api.local_import import mutations as M  # noqa: E402
from isaac_api.local_import import questions as Q  # noqa: E402
from isaac_api.local_import import review as RV  # noqa: E402

from tests_support_records import pristine_bundle  # noqa: E402,F401

RULE = B.FILL_FILTER_RATE_RULE_ID
FILTER = L.FILTER_PATH
BY = {"by": "SYN Scientist", "orcid": None}

#: the common-sense beamtime (14: filter20 agreeing, 15: filter35 agreeing, 16: named filter35, headers 20) plus a second
#: agreeing run at each filter and two runs whose scans move the filter
UNITS = {**CST.UNITS,
         "22_04_ZZ4_base_OER_filter20_2000mV": [20, 20],
         "23_04_ZZ4_base_OER_filter35_2100mV": [35, 35],
         # the name says filter35; scan 1 records 35, scans 2-3 (the curve) record 20
         "24_04_ZZ4_base_OER_filter35_2200mV": [35, 20, 20],
         # the name says filter20; scans 1-2 (the curve) record 20, scan 3 (never merged) records 15
         "25_04_ZZ4_base_OER_filter20_2300mV": [20, 20, 15]}

#: filter -> I0 count rate per second at gain 1e-9 (invented, about six times apart)
RATE = {10: 1.8e5, 20: 5e4, 35: 8e3, 15: 9.7e4}


@pytest.fixture(scope="module")
def beamtime(tmp_path_factory) -> tuple[Path, Path]:
    return CST._import(tmp_path_factory.mktemp("ratebeam"), units=UNITS)


@pytest.fixture()
def bdir(beamtime, tmp_path) -> Path:
    target = tmp_path / "bundle"
    shutil.copytree(beamtime[1], target)
    return target


def _scan(stem, n, filt, rate, *, kept=True, gain=1e-9):
    return DCT._scan(stem, n, filt=float(filt), rate=rate, kept=kept, gain=gain)


def _plan(**over) -> dict[str, list[dict]]:
    """``{file prefix: [scan dicts]}`` the synthetic processing writes, the curve's scans ``kept``."""
    def plain(stem, f, n=2):
        return [_scan(stem, k, f, RATE[f] * (1 + 0.01 * k)) for k in range(1, n + 1)]
    stems = {s[:3]: s for s in UNITS}
    plan = {p: plain(stems[p], f) for p, f in (("01_", 10), ("03_", 10), ("14_", 20), ("22_", 20), ("15_", 35),
                                                 ("23_", 35), ("16_", 20))}
    plan["24_"] = [_scan(stems["24_"], 1, 35, RATE[35], kept=False), _scan(stems["24_"], 2, 20, 5.05e4),
                   _scan(stems["24_"], 3, 20, 5.1e4)]
    plan["25_"] = [_scan(stems["25_"], 1, 20, 4.95e4), _scan(stems["25_"], 2, 20, 5.0e4)]  # scan 3 is not in the curve
    plan.update(over)
    return {k: v for k, v in plan.items() if v is not None}


def _with_rates(bdir: Path, norm: dict | None = None, **over) -> dict:
    """``norm``: ``{file prefix: normalization block}`` for a curve normalised at another edge (or none)."""
    b = M.load(bdir)
    for prefix, scans in _plan(**over).items():
        rid = CST._rid(b, prefix)
        stem = next(r["stem"] for r in b["runs"] if r["run_id"] == rid)
        res = DCT._result(CST._group_of(b, rid)["group_id"], stem, state="candidate_extracted")
        res["acquisition"]["scans"] = scans
        if norm and prefix in norm:
            res["normalization"] = norm[prefix]
        res["result_id"] = f"proc-syn-{prefix[:2]}"
        res.update(protocol_status="draft_unreviewed", inputs=[], steps=[], comparison=None,
                   qc={"metrics": {}, "verdict": "pass"})
        b["processing_results"].append(res)
    M.save_bundle(bdir, b)
    return M.load(bdir)


def _conflict(b, prefix) -> dict:
    rid = CST._rid(b, prefix)
    return next(c for c in b["conflicts"] if c.get("subject") == "filter" and rid in c.get("run_ids") or ())


def _rule(b, prefix) -> dict | None:
    return CS.filter_rate_rule(b, _conflict(b, prefix))


def _label_fill(b, prefix) -> tuple[str | None, object]:
    rid = CST._rid(b, prefix)
    m = next((m for m in b["missing_values"] if m["target_field_path"] == FILTER and m.get("run_id") == rid), None)
    return ((m.get("fill") or {}).get("rule_id"), (m.get("fill") or {}).get("value")) if m else (None, None)


def _filter_label_question(b) -> dict | None:
    return next((q for q in Q.consolidate(b)["questions"] if q["kind"] == L.KIND and q.get("label") == "filter"
                 and q.get("proposals")), None)


# --- the registry -------------------------------------------------------------------------------------------------------


def test_the_rule_is_registered_yellow_with_its_words_and_in_the_schema():
    assert RULE == "isaac.fill.filter_by_i0_rate.v1" == L.FILTER_RATE_RULE_ID
    assert RULE in B.FILL_RULES and B.FILL_RULES[RULE].startswith(RULE + ": ") and B.FILL_RULES[RULE].count(". ") == 0
    assert B.FILL_RULE_COLOURS[RULE] == B.COLOUR_YELLOW and RULE in B.DEDUCTION_RULES
    assert RULE in B.LABEL_FILL_RULES and RULE in B.REVIEW_RULES_BY_KIND["missing_value"]
    assert B.REVIEW_RULE_PATHS[RULE] == {FILTER} and RULE in B.COMMON_SENSE_NOTE_RULES and RULE in RV.RULE_WORDS
    schema = B.bundle_schema()
    assert RULE in schema["$defs"]["fill"]["properties"]["rule_id"]["enum"]
    assert RULE in json.dumps(schema["$defs"]["taken_by_rule"])
    # the thresholds the rule text states are the ones the code applies
    assert (B.FILTER_RATE_MATCH, B.FILTER_RATE_SEPARATION, B.FILTER_RATE_MIN_RUNS) == (0.15, 2.0, 2)
    # review of loop 2, fix 6: the rule changes what a 1.30.0 build derives, so it is format 1.31.0, fill rule set 11
    assert B.FORMAT_VERSION == "1.32.0" and B.FILL_RULE_SET == 12 and B.TAKEN_REVISED_AT == "1.31.0"
    assert RULE in B.CHANGES_ADDED_IN["1.31.0"] and RULE not in B.CHANGES_ADDED_IN["1.30.0"]
    assert "1.31.0" in schema["properties"]["format_version"]["enum"]
    assert "15%" in B.FILL_FILTER_RATE_RULE and "2 times" in B.FILL_FILTER_RATE_RULE


# --- it fires -----------------------------------------------------------------------------------------------------------


def test_a_file_name_the_headers_and_the_rate_contradict_fills_the_recorded_filter_and_is_not_asked(bdir):
    b = _with_rates(bdir)
    assert B.validate_bundle(b) == []
    rr = _rule(b, "16_")
    assert rr["value"] == "20" and rr["over"] == ["35"] and rr["filter"] == 20 and rr["gain"] == "1e-09"
    assert rr["cluster"]["runs"] == 2 and rr["against"][0]["filter"] == 35 and rr["against"][0]["factor"] >= 2
    assert rr["why"].startswith("I took filter 20:") and "does not fit" in rr["why"] and RULE in rr["why"]
    assert _label_fill(b, "16_") == (RULE, "filter20")
    q = _filter_label_question(b)
    gid = CST._group_of(b, CST._rid(b, "16_"))["group_id"]
    assert q is None or gid not in {p["group_id"] for p in q["proposals"] if "filled_by_rule" not in p}


def test_scans_that_move_the_filter_outside_the_curve_are_named_not_weighed_and_the_group_is_taken(bdir):
    b = _with_rates(bdir)
    for prefix, over, off in (("24_", ["35"], "scan(s) 1 do record it"), ("25_", ["15"], "scan(s) 3 record filter 15")):
        rr = _rule(b, prefix)
        assert rr["value"] == "20" and rr["over"] == over and off in rr["why"], rr
        g = CST._group_of(b, CST._rid(b, prefix))
        assert B.taken_rule(g) == B.GROUP_CLEAN_RULE_ID, B.group_problems(b, g)
        [note] = [n for n in g[B.TAKEN_KEY][B.COMMON_SENSE_KEY] if n["rule_id"] == RULE]
        assert note["value"] == "20" and note["why"] == rr["why"]
        assert _label_fill(b, prefix) == (RULE, "20".join(("filter", "")))
    # the disagreement stays shown (still open), it just holds nothing and is not asked as a distinguishing question
    payload = Q.consolidate(b)
    cids = {_conflict(b, p)["conflict_id"] for p in ("16_", "24_", "25_")}
    for q in payload["questions"]:
        if q["kind"] == "resolve_conflict" and {t["id"] for t in q["targets"]} & cids:
            assert not q.get("completeness") and not q.get("blocking")


def test_the_record_carries_the_filter_with_the_rates_as_its_reason(bdir):
    from isaac_api.local_import import records as R

    b = _with_rates(bdir)
    g = CST._group_of(b, CST._rid(b, "24_"))
    draft, report = R.compose_group(b, g, bdir)
    field = draft["fields"][FILTER]
    assert field["value"] == "filter20" and field["status"] == "inferred"
    assert FILTER in {f["path"] for f in report.get("filled") or ()}
    said = json.dumps(field, default=str)
    assert RULE in said and "I0 count rate" in said and "per s" in said  # the rates are its reason


# --- it refuses (today's behaviour stands) ------------------------------------------------------------------------------


def test_without_any_measured_rate_nothing_changes(beamtime):
    b = M.load(beamtime[1])
    assert _rule(b, "16_") is None and _rule(b, "24_") is None
    assert _label_fill(b, "16_")[0] != RULE and _label_fill(b, "24_")[0] != RULE
    assert B.taken_rule(CST._group_of(b, CST._rid(b, "24_"))) is None


def test_a_kept_scan_at_another_gain_refuses(bdir):
    stem = next(s for s in UNITS if s.startswith("16_"))
    b = _with_rates(bdir, **{"16_": [_scan(stem, 1, 20, 5e4), _scan(stem, 2, 20, 2.5e4, gain=2e-9)]})
    assert _rule(b, "16_") is None and _label_fill(b, "16_")[0] != RULE


def test_a_gain_no_agreeing_run_was_measured_at_refuses(bdir):
    stem = next(s for s in UNITS if s.startswith("16_"))
    b = _with_rates(bdir, **{"16_": [_scan(stem, k, 20, 2.5e4, gain=2e-9) for k in (1, 2)]})
    assert _rule(b, "16_") is None


def test_one_agreeing_run_is_not_a_cluster(bdir):
    b = _with_rates(bdir, **{"23_": None})  # filter35 now has one agreeing run only (15)
    assert _rule(b, "16_") is None and _label_fill(b, "16_")[0] != RULE
    # a reading only off-curve scans state needs no cluster: 25's 15 is still settled
    assert _rule(b, "25_")["value"] == "20"


@pytest.mark.parametrize("rate", [2.5e4, 5e4 * 1.2, 5e4 * 0.8])
def test_a_rate_between_the_settings_or_outside_the_window_refuses(bdir, rate):
    stem = next(s for s in UNITS if s.startswith("16_"))
    b = _with_rates(bdir, **{"16_": [_scan(stem, k, 20, rate) for k in (1, 2)]})
    assert _rule(b, "16_") is None
    assert _label_fill(b, "16_")[0] != RULE


def test_settings_too_close_to_tell_apart_refuse(bdir):
    stems = {s[:3]: s for s in UNITS}
    close = {p: [_scan(stems[p], k, 35, 3e4) for k in (1, 2)] for p in ("15_", "23_")}  # 35 at 3e4: 1.67x from 20
    b = _with_rates(bdir, **close)
    assert _rule(b, "16_") is None


def test_curve_scans_stating_two_filters_refuse(bdir):
    stem = next(s for s in UNITS if s.startswith("24_"))
    b = _with_rates(bdir, **{"24_": [_scan(stem, 1, 35, 8e3), _scan(stem, 2, 20, 5e4), _scan(stem, 3, 20, 5e4)]})
    assert _rule(b, "24_") is None
    assert B.taken_rule(CST._group_of(b, CST._rid(b, "24_"))) is None


def test_the_scientists_word_on_the_disagreement_beats_the_rule(bdir):
    b = _with_rates(bdir)
    cid = _conflict(b, "24_")["conflict_id"]
    M.decide(bdir, target_ids=[cid], decision="reject", value=None, **BY)
    b = M.load(bdir)
    assert _label_fill(b, "24_")[0] != RULE


def test_a_bundle_without_processing_results_reads_as_before(pristine_bundle):  # noqa: F811
    b = M.load(pristine_bundle)
    assert not any(n.get("rule_id") == RULE for g in b.get("record_groups") or ()
                   for n in (g.get(B.TAKEN_KEY) or {}).get(B.COMMON_SENSE_KEY) or ())
    assert not any((m.get("fill") or {}).get("rule_id") == RULE for m in b.get("missing_values") or ())


def test_the_completeness_gate_counts_the_filled_filter_as_in_the_record(bdir):
    b = _with_rates(bdir)
    payload = Q.consolidate(b)
    held = [q for q in payload["questions"] if (q.get("completeness") or {}).get("conditions") == ["filter"]]
    gids = {CST._group_of(b, CST._rid(b, p))["group_id"] for p in ("16_", "24_", "25_")}
    assert not [q for q in held if set((q.get("completeness") or {}).get("group_ids") or ()) & gids]
    assert C.GATE_ID


# --- the independent review of loop 2 ------------------------------------------------------------------------------


def test_fix1_a_deferred_disagreement_takes_no_group_and_fills_no_label(bdir):
    """A defer leaves the conflict 'conflicting', so the group path saw it as open and released the group ("I took
    filter 20") while the label slot stayed asked: any decision of the scientist, a defer included, refuses every path."""
    b = _with_rates(bdir)
    cid = _conflict(b, "24_")["conflict_id"]
    M.decide(bdir, target_ids=[cid], decision="defer", value=None, **BY)
    b = M.load(bdir)
    assert _rule(b, "24_") is None
    g = CST._group_of(b, CST._rid(b, "24_"))
    assert not [n for n in (g.get(B.TAKEN_KEY) or {}).get(B.COMMON_SENSE_KEY) or () if n["rule_id"] == RULE]
    assert B.taken_rule(g) is None and _label_fill(b, "24_")[0] != RULE


def test_fix2_a_reading_with_no_witness_is_a_claim_and_needs_its_own_runs(bdir):
    b = _with_rates(bdir)
    cf = copy.deepcopy(_conflict(b, "25_"))
    for rd in cf["readings"]:
        if rd["value"] == "15":
            rd["witnesses"] = []  # no scan can be told for it: no run of this beamtime agrees on filter 15
    assert CS.filter_rate_rule(b, cf) is None
    assert _rule(b, "25_")["value"] == "20"  # its witnessed off-curve scans are still named, not weighed


def test_fix3_a_scattered_group_is_no_cluster(bdir):
    """Two filter-20 runs at 5e4 and 1e4: their median is 3e4 and a run at 3e4 would 'match' it."""
    stems = {s[:3]: s for s in UNITS}
    b = _with_rates(bdir, **{"22_": [_scan(stems["22_"], k, 20, 1e4) for k in (1, 2)],
                             "14_": [_scan(stems["14_"], k, 20, 5e4) for k in (1, 2)],
                             "16_": [_scan(stems["16_"], k, 20, 3e4) for k in (1, 2)]})
    assert _rule(b, "16_") is None and _label_fill(b, "16_")[0] != RULE


def test_fix4a_rates_at_another_edge_are_not_compared(bdir):
    b = _with_rates(bdir, norm={"16_": {"element": "Ti", "edge": "K", "E_edge_eV": 4966.0}})
    assert _rule(b, "16_") is None
    b2 = _with_rates(bdir, norm={"24_": {}})  # a curve that names no edge
    assert _rule(b2, "24_") is None


def test_fix4b_rates_that_do_not_fall_with_the_filter_number_refuse(bdir):
    stems = {s[:3]: s for s in UNITS}
    up = {p: [_scan(stems[p], k, 35, 2e5) for k in (1, 2)] for p in ("15_", "23_")}  # filter 35 brighter than 10
    b = _with_rates(bdir, **up)
    assert _rule(b, "16_") is None


def test_fix6_a_1_30_0_bundle_without_the_rule_is_stale_not_invalid(bdir):
    """A bundle the loop-1 build (1.30.0, rule set 10) wrote holds no fill and no note of this rule: this build does not
    hold it to its own derivation (STALE, never INVALID), it does hold a 1.31.0 label, and the next write re-derives."""
    b = _with_rates(bdir)
    raw = json.loads(B.bundle_path(bdir).read_text())
    raw["format_version"], raw["fill_rule_set"] = "1.30.0", 10
    raw["missing_values"] = [m for m in raw["missing_values"] if (m.get("fill") or {}).get("rule_id") != RULE]
    for g in raw["record_groups"]:
        block = g.get(B.TAKEN_KEY)
        if block and any(n.get("rule_id") == RULE for n in block.get(B.COMMON_SENSE_KEY) or ()):
            g.pop(B.TAKEN_KEY)  # the 1.30.0 build took no group on this rule
    own = B.apply_derivations(copy.deepcopy(raw))  # its counts, as the 1.30.0 build stored them for these sections
    raw["counts"], raw["readiness"] = own["counts"], own["readiness"]
    errors, _stale = B.validate_allowing_stale(raw)
    assert errors == [], errors
    assert B.needs_format_upgrade(raw)
    held = B.validate_bundle({**raw, "format_version": B.FORMAT_VERSION, "fill_rule_set": B.FILL_RULE_SET})
    assert held  # under this build's label the missing fills and blocks are errors
    B.bundle_path(bdir).write_text(json.dumps(raw))
    M.save_bundle(bdir, M.load(bdir))
    after = M.load(bdir)
    assert after["format_version"] == "1.32.0" and after["fill_rule_set"] == 12 and B.validate_bundle(after) == []
    assert _label_fill(after, "24_") == (RULE, "filter20") and b is not None
