"""Slice 5e (DEC-104): what the measured data checks or adds across one beamtime (local_import/data_checks.py) and in
a record (records.measured_descriptors, records.acquisition_conditions), and how the review page shows it.

STDLIB ONLY (the default CI job has no processing extra): every processing result here is a hand-written SYNTHETIC
dict shaped as ``isaac.xas.v1`` writes it (processing/measured.py); the engine side is tested in
test_local_import_measured_engine.py. Names are synthetic (SYN_*, ZZ*); every number is invented.
"""

from __future__ import annotations

import copy

import pytest

from isaac_api.local_import import data_checks as DC
from isaac_api.local_import import records as R
from isaac_api.local_import import review_page as RP

SHA = "0" * 64


def _scan(run, n, *, filt, rate, gain=1e-9, kept=True, hour=9):
    return {"scan_id": f"{run}#{n}", "run": run, "scan": n, "time_local": f"2025-04-12T{hour:02d}:{n:02d}:00",
            "kept": kept, "filter": filt, "emission_eV": 9175.4, "i0_gain": gain, "i0_gain_key": "i0gain",
            "i0_per_s": rate, "i0_median": rate}


def _result(gid, run, *, filt=20.0, rate=5e4, gain=1e-9, step=1e-3, e0=11216.9, e0_sigma=0.07, wl=11218.0,
            wl_sd=0.004, wl_sigma=0.002, hour=9, state="scientist_confirmed", emission=9175.4, notes=(), per_scan=(),
            edge="L3", element="Ir", applies=True):
    gains = [gain] if gain is not None else None
    return {
        "result_id": f"proc-{gid}", "group_id": gid, "protocol_id": "isaac.xas.v1", "protocol_version": "1.1.0",
        "source": "isaac_protocol", "state": state,
        "outputs": {"files": [{"role": "normalized", "relative_path": f"processing/{gid}/n.csv", "sha256": SHA}],
                    "e0_eV": e0, "edge_step": step},
        "normalization": {"element": element, "edge": edge, "E_edge_eV": 11215.0},
        "e0": {"e0_eV": e0, "uncertainty": {"sigma_eV": e0_sigma, "statement": "E0 sigma ..."}},
        "acquisition": {"attenuator_filter": [filt] if filt is not None else None,
                        "scans": [_scan(run, k, filt=filt, rate=rate * (1 + 0.01 * k), gain=gain, hour=hour)
                                  for k in (1, 2, 3)],
                        "i0_gain": {"stated": gains, "key": "i0gain", "changes_within": False},
                        **({"emission": {"stated_eV": emission, "line": "Ir La1", "tabulated_eV": 9175.0,
                                         "detuning_eV": round(emission - 9175.0, 3)}} if emission else {})},
        "white_line": ({"applies": True, "energy_eV": wl, "intensity": 3.2, "energy_sd_eV": wl_sd,
                        "energy_sigma_eV": wl_sigma, "intensity_sigma": 0.003, "energy_definition": "WL E def.",
                        "intensity_definition": "WL I def.", "energy_sigma_said": "sd over sqrt n.",
                        "intensity_sigma_said": "sd over sqrt n; window 3.1-3.3."} if applies else
                       {"applies": False, "why_not": "a Ti K edge: L3 edges only"}),
        "logbook_notes": {"notes": list(notes)},
        "review_flags": [], "energy_reference": {"routes": [{"mode": "glitch_I0"}]},
        "scan_shifts": {"rows": [{"scan_id": f"{run}#{k}", "ok": True, "shift_eV": 0.01 * k} for k in (1, 2, 3)]},
        "measured_per_scan": list(per_scan),
    }


def _group(gid, run_key, sample, *, potential=None, role="sample"):
    cond = {"potential_magnitude": {"value": potential, "kind": "value"}} if potential is not None else {}
    return {"group_id": gid, "status": "proposed", "role": role, "member_run_keys": [run_key],
            "basis": {"sample": {"sample_name": {"value": sample, "kind": "literal"}}, "conditions": cond}}


def _bundle(specs, conflicts=()):
    """``specs``: [(gid, run stem, sample, potential, role, result kwargs)]."""
    b = {"runs": [], "record_groups": [], "processing_results": [], "conflicts": list(conflicts), "candidates": []}
    for i, (gid, stem, sample, pot, role, kw) in enumerate(specs, start=1):
        b["runs"].append({"run_id": f"run-{i:03d}", "run_key": f"{stem}@x", "stem": stem})
        b["record_groups"].append(_group(gid, f"{stem}@x", sample, potential=pot, role=role))
        if kw is not None:
            b["processing_results"].append(_result(gid, stem, **kw))
    return b


def _filter_conflict(run_id, header, name):
    return {"conflict_id": "conf-009", "subject": "filter", "value_state": "conflicting", "run_ids": [run_id],
            "candidate_id": "cand-0009",
            "readings": [{"value": str(header), "witnesses": [{"locator": "line 4 header #P0 key `filter` (field 2)"}]},
                         {"value": f"filter{name}", "witnesses": [{"locator": "filename token 3 [chars 9..17]"}]}]}


def _ladder_bundle(rate_of_conflicted=5.1e4, rate20=5e4):
    specs = [("g1", "01_SYN_ZZ1_filter0", "zz1", None, "sample", {"filt": 0.0, "rate": 3e5}),
             ("g2", "02_SYN_ZZ1_filter20", "zz1", None, "sample", {"filt": 20.0, "rate": rate20}),
             ("g3", "03_SYN_ZZ1_filter35", "zz1", None, "sample", {"filt": 35.0, "rate": 8e3}),
             ("g4", "04_SYN_ZZ2_filter35", "zz2", None, "sample", {"filt": 20.0, "rate": rate_of_conflicted})]
    return _bundle(specs, [_filter_conflict("run-004", 20, 35)])


# --- 1. the attenuator, from the I0 count rate ---------------------------------------------------------------------


def test_the_count_rate_ladder_says_which_filter_reading_the_rate_matches():
    b = _ladder_bundle()
    (w,) = DC.filter_witnesses(b)
    assert w["verdict"] == "matches" and w["matches"] == 20
    # the ladder is this beamtime's data, without the conflicted run itself
    assert sorted(w["ladder"]) == [0, 20, 35] and w["ladder"][20]["scans"] == 3
    assert "matches filter 20, the reading of the scan headers" in w["statement"]
    assert "you decide" in w["statement"]
    # a witness, never a decision: nothing in the bundle changes
    before = copy.deepcopy(b)
    DC.beamtime_checks(b)
    assert b == before


def test_the_rate_says_the_file_name_when_the_header_is_the_odd_one():
    b = _ladder_bundle(rate_of_conflicted=8.2e3)
    (w,) = DC.filter_witnesses(b)
    assert w["verdict"] == "matches" and w["matches"] == 35
    assert "the reading of the file name" in w["statement"]


@pytest.mark.parametrize("rate", [1.6e4, 2.0e4])  # between two rungs: neither within 1.5x
def test_a_rate_between_rungs_cannot_tell(rate):
    (w,) = DC.filter_witnesses(_ladder_bundle(rate_of_conflicted=rate))
    assert w["verdict"] == "cannot_tell" and w["matches"] is None
    assert "cannot say which is right" in w["statement"]


def test_a_reading_with_no_rung_cannot_be_excluded():
    b = _ladder_bundle()
    b["processing_results"][2]["acquisition"]["scans"] = []           # no other scan is recorded at filter 35
    (w,) = DC.filter_witnesses(b)
    assert w["verdict"] == "cannot_exclude" and w["matches"] == 20
    assert "no other scan of this beamtime is recorded at filter 35, so that reading cannot be excluded" in w["statement"]


def _within_run(scans, readings):
    """The ladder runs at filters 0, 20, 22 and 35, and one run g9 whose OWN scans are ``scans``: [(n, header filter,
    rate)] (the real layouts: a pellet run whose header filter changed from 20 to 22 at scan 3; a run named filter35
    whose scan 1 was at 35 and scans 7-14 at 20)."""
    specs = [("g1", "01_SYN_ZZ1_f0", "zz1", None, "sample", {"filt": 0.0, "rate": 3e5}),
             ("g2", "02_SYN_ZZ1_f20", "zz1", None, "sample", {"filt": 20.0, "rate": 5e4}),
             ("g3", "03_SYN_ZZ1_f22", "zz1", None, "sample", {"filt": 22.0, "rate": 4e4}),
             ("g4", "04_SYN_ZZ1_f35", "zz1", None, "sample", {"filt": 35.0, "rate": 8e3}),
             ("g9", "09_SYN_ZZ9_pellet", "zz9", None, "sample", {})]
    conflict = {"conflict_id": "conf-009", "subject": "filter", "value_state": "conflicting", "run_ids": ["run-005"],
                "candidate_id": "cand-0009", "readings": readings}
    b = _bundle(specs, [conflict])
    b["processing_results"][4]["acquisition"]["scans"] = [
        _scan("09_SYN_ZZ9_pellet", n, filt=f, rate=r) for n, f, r in scans]
    return b


HEADER = [{"locator": "line 4 header #P0 key `filter` (field 2)"}]


def test_a_filter_that_changed_within_the_run_is_judged_scan_by_scan():
    """Both readings are scan headers, of different scans: each scan's rate matches its own header's filter."""
    b = _within_run([(1, 20.0, 5.1e4), (2, 20.0, 5.1e4)] + [(n, 22.0, 4.0e4) for n in range(3, 10)],
                    [{"value": "20", "witnesses": HEADER}, {"value": "22", "witnesses": HEADER}])
    (w,) = DC.filter_witnesses(b)
    assert w["verdict"] == "changed_within_run" and w["matches"] is None
    assert [(x["filter"], x["scans"], x["matches_own_header"]) for x in w["by_header"]] == [
        (20, [1, 2], True), (22, list(range(3, 10)), True)]
    assert "Each scan's rate matches its own header's filter (it changed within the run)" in w["statement"]
    assert "both readings are scan headers, of different scans" in w["statement"]
    assert "the reading of the scan headers" not in w["statement"]


def test_a_named_filter_true_for_one_scan_only_is_judged_scan_by_scan():
    b = _within_run([(1, 35.0, 8.2e3)] + [(n, 20.0, 5.0e4) for n in range(7, 15)],
                    [{"value": "20", "witnesses": HEADER},
                     {"value": "filter35", "witnesses": [{"locator": "filename token 3"}]}])
    (w,) = DC.filter_witnesses(b)
    assert w["verdict"] == "changed_within_run"
    assert "scan(s) 1 (headers: filter 35): 8,200 per s, which matches filter 35" in w["statement"]
    assert "scan(s) 7-14 (headers: filter 20)" in w["statement"]
    assert "matches filter 20, the reading of" not in w["statement"]
    # a scan whose rate does not match its own header: cannot tell
    b["processing_results"][4]["acquisition"]["scans"][0]["i0_per_s"] = 5.0e4
    (w,) = DC.filter_witnesses(b)
    assert w["verdict"] == "cannot_tell"


def test_filters_that_do_not_move_i0_cannot_tell():
    b = _ladder_bundle()
    for r in b["processing_results"]:
        for s in r["acquisition"]["scans"]:
            s["i0_per_s"] = 5e4          # the attenuator sits after I0: every rung reads the same
    (w,) = DC.filter_witnesses(b)
    assert w["verdict"] == "cannot_tell"
    assert "do not separate I0's rate" in w["statement"]


def test_no_count_time_no_witness():
    b = _ladder_bundle()
    for r in b["processing_results"]:
        for s in r["acquisition"]["scans"]:
            s["i0_per_s"] = None
    assert DC.filter_witnesses(b) == []


def test_the_witness_is_shown_beside_the_conflict_question():
    from isaac_api.local_import import question_context as QC

    b = _ladder_bundle()
    q = {"kind": "resolve_conflict", "targets": [{"kind": "conflict", "id": "conf-009"}], "target_field_path": None}
    items = QC.context_for(q, QC.Index(b), [])
    (item,) = [i for i in items if i["label"] == "The I0 count rate, by filter"]
    assert item["source"] == QC.PROCESSING_SOURCE
    assert item["rows"][0][0].startswith("these runs") and "per s" in item["rows"][0][1]
    assert "matches filter 20" in item["note"]
    # another conflict's question carries no count-rate item
    b["conflicts"][0]["subject"] = "sample.sample_id"
    assert not [i for i in QC.context_for(q, QC.Index(b), []) if i["label"] == "The I0 count rate, by filter"]


# --- 2. the I0 gain --------------------------------------------------------------------------------------------------


def _gain_series():
    return _bundle([("g1", "01_SYN_ZZ7_100mV", "zz7", 0.1, "sample", {"gain": 1e-9, "step": 1e-3, "hour": 8}),
                    ("g2", "02_SYN_ZZ7_400mV", "zz7", 0.4, "sample", {"gain": 1e-9, "step": 1e-3, "hour": 9}),
                    ("g3", "03_SYN_ZZ7_800mV", "zz7", 0.8, "sample", {"gain": 2e-9, "step": 2e-3, "hour": 10})])


def test_a_gain_split_inside_one_sample_is_shown_and_noted_on_its_records():
    b = _gain_series()
    items = [i for i in DC.beamtime_checks(b)["items"] if i["check"] == "i0_gain_change"]
    (it,) = items
    assert it["groups"] == ["g1", "g2", "g3"] and "x2" in it["said"] and "Nothing is corrected" in it["said"]
    assert "the normalised curves are unaffected" in it["said"]
    assert DC.series_gain_note(b, "g3") == it["said"]
    # one gain throughout: no item and no note
    b["processing_results"][2]["acquisition"]["i0_gain"]["stated"] = [1e-9]
    assert not [i for i in DC.beamtime_checks(b)["items"] if i["check"] == "i0_gain_change"]
    assert DC.series_gain_note(b, "g3") is None


def test_a_gain_change_inside_one_group_is_shown():
    b = _gain_series()
    b["processing_results"][0]["acquisition"]["i0_gain"].update(changes_within=True, statement="The I0 gain changes.")
    assert any(i["groups"] == ["g1"] and "The I0 gain changes." in i["said"]
               for i in DC.beamtime_checks(b)["items"] if i["check"] == "i0_gain_change")


def test_the_edge_step_trend_is_gain_corrected_and_states_no_cause():
    (it,) = [i for i in DC.beamtime_checks(_gain_series())["items"] if i["check"] == "edge_step_trend"]
    assert it["ratio_last_over_first"] == 2.0 and it["gain_corrected_ratio"] == 1.0
    assert "No cause is stated." in it["said"]
    for word in ("damage", "dissol", "loss", "because"):
        assert word not in it["said"].lower()


# --- 3. a standard measured more than once ---------------------------------------------------------------------------


def test_a_repeated_standard_spread_beyond_its_noise_is_shown():
    b = _bundle([("s1", "01_SYN_ZZS_std", "zzs", None, "reference", {"e0": 11216.9, "wl": 11218.0, "hour": 8}),
                 ("s2", "09_SYN_ZZS_std", "zzs", None, "reference", {"e0": 11217.6, "wl": 11218.7, "hour": 15})])
    (it,) = [i for i in DC.beamtime_checks(b)["items"] if i["check"] == "repeated_standard"]
    assert it["beyond_noise"] and "measured 2 times" in it["said"] and "beyond 3 x" in it["said"]
    b["processing_results"][1]["e0"]["e0_eV"] = 11216.95
    b["processing_results"][1]["white_line"]["energy_eV"] = 11218.003
    (it,) = [i for i in DC.beamtime_checks(b)["items"] if i["check"] == "repeated_standard"]
    assert not it["beyond_noise"] and "within 3 x" in it["said"]


# --- 4. the logbook beside the data ----------------------------------------------------------------------------------


def _series(sample, prefix, wls, hour):
    return [(f"{prefix}{k}", f"{prefix}{k}_SYN_{sample.upper()}_{int(p * 1000)}mV", sample, p, "sample",
             {"wl": w, "hour": hour + k}) for k, (p, w) in enumerate(zip((0.1, 0.4, 0.8, 1.2), wls))]


def _three_series(bad_note=None):
    flat = _series("zz6", "f", (11218.00, 11218.001, 11218.002, 11218.001), 8)
    if bad_note:
        flat[0][5]["notes"] = [bad_note]
    return _bundle(flat + _series("zz3", "a", (11218.0, 11218.4, 11218.9, 11219.3), 12)
                   + _series("zz4", "b", (11218.0, 11218.3, 11218.7, 11219.0), 16))


def test_a_series_that_barely_changes_is_asked_as_a_question_never_an_error():
    items = DC.beamtime_checks(_three_series())["items"]
    (it,) = [i for i in items if i["check"] == "potential_response"]
    assert it["sample"] == "sample_name=zz6"
    assert it["question"] == "The spectrum barely changes across these potentials; is that expected?"
    assert "never an error" in it["said"] and it["blocks"] is False
    assert all(i["blocks"] is False for i in items)


def test_a_logbook_bad_note_is_shown_beside_what_the_data_measured():
    note = {"run": "f0_SYN_ZZ6_100mV", "action": "flag", "scans": [], "reason": "sample 6 did not work",
            "quote": "ZZ6 did not work, nothing changes"}
    (it,) = [i for i in DC.beamtime_checks(_three_series(note))["items"] if i["check"] == "logbook_vs_data"]
    assert "did not work" in it["quote"]
    assert "4 distinct named potentials (4 records) spans 0.00 eV" in it["said"]
    assert "the other samples' series span 1.00-1.30 eV" in it["said"] and "never over it" in it["said"]


def test_a_logbook_note_reaching_several_records_is_shown_once():
    note = {"run": "f0_SYN_ZZ6_100mV", "action": "flag", "scans": [], "reason": "sample 6 did not work",
            "quote": "ZZ6 did not work, nothing changes", "scan_note_id": "sn-1"}
    b = _three_series(note)
    for r in b["processing_results"][1:4]:                       # the same note on every ZZ6 record
        r["logbook_notes"]["notes"] = [dict(note)]
    items = [i for i in DC.beamtime_checks(b)["items"] if i["check"] == "logbook_vs_data"]
    assert len(items) == 1 and items[0]["groups"] == ["f0", "f1", "f2", "f3"]


def test_a_logbook_still_evolving_note_is_shown_beside_the_per_scan_trend():
    per = [{"scan_id": f"r#{n}", "run": "01_SYN_ZZ5_100mV", "scan": n, "white_line_eV": v, "e0_eV": None}
           for n, v in zip(range(1, 7), (11218.6, 11218.4, 11218.21, 11218.2, 11218.19, 11218.2))]
    note = {"run": "01_SYN_ZZ5_100mV", "action": "start_from", "scans": [3], "reason": "first scans still evolving",
            "quote": "start from scan 3"}
    b = _bundle([("g1", "01_SYN_ZZ5_100mV", "zz5", 0.1, "sample", {"notes": [note], "per_scan": per})])
    (it,) = [i for i in DC.beamtime_checks(b)["items"] if i["check"] == "logbook_vs_data"]
    assert "scan 1: 11218.60" in it["said"] and "+0.40, +0.20 eV" in it["said"]
    per[0]["kept"] = per[1]["kept"] = False
    (it,) = [i for i in DC.beamtime_checks(b)["items"] if i["check"] == "logbook_vs_data"]
    assert "scan 1 (left out): 11218.60, scan 2 (left out): 11218.40, scan 3: 11218.21" in it["said"]


# --- 5. the beamtime's own standard, and never another beamtime's -----------------------------------------------------


def _with_standard(**std_kw):
    return _bundle([("g1", "01_SYN_ZZ1_100mV", "zz1", 0.1, "sample", {"e0": 11217.4, "e0_sigma": 0.03}),
                    ("s1", "02_SYN_ZZS_std", "zzs", None, "reference", {"e0": 11216.9, "e0_sigma": 0.04, **std_kw})])


def test_edge_shift_is_relative_to_this_beamtimes_own_standard():
    b = _with_standard()
    r = b["processing_results"][0]
    descs, said = R.measured_descriptors(b, "g1", r, [{"source_type": "derivation"}], e0=11217.4, by_rule=False)
    (es,) = [d for d in descs if d["name"] == "edge_shift"]
    assert es["kind"] == "differential" and es["value"] == 0.5 and es["unit"] == "eV"
    assert es["relative_to"] == {"operation": "subtract", "reference_label": "zzs"}
    assert es["uncertainty"]["sigma"] == 0.05 and es["uncertainty"]["basis"] == "reported"
    assert "never against another beamtime" in es["definition"]
    assert "agree" in es["definition"]
    assert said["edge_shift"].startswith("added")


@pytest.mark.parametrize("which", [0, 1])
@pytest.mark.parametrize("how", ["route_none", "flag"])
def test_no_edge_shift_when_either_curve_has_no_energy_alignment(which, how):
    """Independent review: the definition says both curves are aligned to one beamtime reference; with no reference
    (route none, an untrusted glitch flagged no_energy_reference) that would be false, so no shift is written."""
    b = _with_standard()
    r = b["processing_results"][which]
    if how == "route_none":
        r["energy_reference"] = {"routes": [{"mode": "none", "untrusted_glitch": True}]}
    else:
        r["review_flags"] = ["no_energy_reference"]
    descs, said = R.measured_descriptors(b, "g1", b["processing_results"][0], [], e0=11217.4, by_rule=False)
    assert not [d for d in descs if d["name"] == "edge_shift"]
    assert said["edge_shift"].startswith("not added") and "no per-scan energy alignment" in said["edge_shift"]


def test_edge_shift_discloses_an_emission_or_filter_mismatch():
    b = _with_standard(emission=9175.0, filt=35.0)
    descs, _ = R.measured_descriptors(b, "g1", b["processing_results"][0], [], e0=11217.4, by_rule=False)
    (es,) = [d for d in descs if d["name"] == "edge_shift"]
    assert "the emission analyser was at 9175.4 eV for this sample and 9175 eV for the standard" in es["definition"]
    assert "the filter was 20 for this sample and 35 for the standard" in es["definition"]


@pytest.mark.parametrize("case", ["none", "two", "waiting", "other_edge"])
def test_no_edge_shift_without_exactly_one_usable_standard(case):
    b = _with_standard()
    if case == "none":
        b["record_groups"][1]["role"] = "sample"
    elif case == "two":
        extra = _bundle([("s2", "03_SYN_ZZT_std", "zzt", None, "reference", {"e0": 11216.8})])
        b["runs"] += extra["runs"]
        b["record_groups"] += extra["record_groups"]
        b["processing_results"] += extra["processing_results"]
    elif case == "waiting":
        b["processing_results"][1]["state"] = "needs_review"      # neither approved nor taken by rule
    else:
        b["processing_results"][1]["normalization"]["edge"] = "L2"
    descs, said = R.measured_descriptors(b, "g1", b["processing_results"][0], [], e0=11217.4, by_rule=False)
    assert not [d for d in descs if d["name"] == "edge_shift"]
    assert said["edge_shift"].startswith("not added")


def test_a_standard_is_never_taken_from_another_beamtime():
    """The standard is read from THIS bundle only: another bundle's standard (another beamtime) is never used, even
    with the same absorber and edge."""
    here = _bundle([("g1", "01_SYN_ZZ1_100mV", "zz1", 0.1, "sample", {"e0": 11217.4})])
    other = _with_standard()                                     # another beamtime, with a standard
    assert DC.standard_for(other, "g1", other["processing_results"][0]).get("group_id") == "s1"
    got = DC.standard_for(here, "g1", here["processing_results"][0])
    assert "why_not" in got and "no standard" in got["why_not"]
    descs, _ = R.measured_descriptors(here, "g1", here["processing_results"][0], [], e0=11217.4, by_rule=False)
    assert [d["name"] for d in descs] == ["white_line_energy", "white_line_intensity"]


# --- 6. the white-line descriptors and the acquisition condition in the record ---------------------------------------


def test_white_line_descriptors_carry_their_definition_and_sigma():
    b = _with_standard()
    descs, _ = R.measured_descriptors(b, "g1", b["processing_results"][0], [{"x": 1}], e0=11217.4, by_rule=True)
    wle, wli = descs[0], descs[1]
    assert (wle["name"], wle["unit"], wle["value"]) == ("white_line_energy", "eV", 11218.0)
    assert wle["uncertainty"] == {"sigma": 0.002, "unit": "eV", "basis": "reported", "notes": "sd over sqrt n."}
    assert wli["unit"] == "mu_normalized" and "window 3.1-3.3" in wli["uncertainty"]["notes"]
    assert "not yet approved by the scientist" in wle["definition"]
    assert wle["evidence"] == [{"x": 1}] and wle["source"] == "auto" and wle["kind"] == "absolute"


def test_no_white_line_descriptor_where_the_block_does_not_apply():
    b = _bundle([("g1", "01_SYN_ZZ1_100mV", "zz1", 0.1, "sample", {"applies": False, "edge": "K", "element": "Ti"})])
    descs, said = R.measured_descriptors(b, "g1", b["processing_results"][0], [], e0=4966.0, by_rule=False)
    assert descs == [] and said["white_line"] == "not added: a Ti K edge: L3 edges only"


def test_a_white_line_sigma_without_scatter_is_not_reported_honestly():
    b = _with_standard()
    r = b["processing_results"][0]
    r["white_line"]["energy_sigma_eV"] = None
    descs, _ = R.measured_descriptors(b, "g1", r, [], e0=11217.4, by_rule=False)
    assert descs[0]["uncertainty"]["sigma"] is None and descs[0]["uncertainty"]["basis"] == "not_reported"


def test_the_emission_setting_is_an_acquisition_condition():
    r = _result("g1", "01_SYN_ZZ1")
    assert R.acquisition_conditions(r) == {"emission_energy_eV": 9175.4, "emission_line": "Ir La1",
                                           "emission_line_tabulated_eV": 9175.0, "emission_detuning_eV": 0.4}
    assert R.acquisition_conditions(_result("g1", "01_SYN_ZZ1", emission=None)) == {}


# --- 7. the review page: every value shown, and the checks never block ------------------------------------------------


def test_every_measured_value_of_a_record_is_on_the_review_page():
    b = _with_standard()
    descs, _ = R.measured_descriptors(b, "g1", b["processing_results"][0], [], e0=11217.4, by_rule=False)
    draft = {"descriptors_outputs": [{"descriptors": [{"name": "edge_position", "kind": "absolute", "value": 11217.4,
                                                       "unit": "eV", "uncertainty": {"sigma": 0.03, "unit": "eV"},
                                                       "definition": "E0 def."}, *descs]}],
             "series": [{"series_id": "g1_normalized", "conditions": R.acquisition_conditions(b["processing_results"][0])}]}
    rows = RP.measured_rows(draft)
    html = RP._measured_table(rows)
    text = RP.visible_text(html)
    for d in draft["descriptors_outputs"][0]["descriptors"]:
        assert RP._number(d["value"], d["unit"]) in text, d["name"]
    for k, v in draft["series"][0]["conditions"].items():
        assert RP._number(v, "eV" if k.endswith("_eV") else None) in text, k
    assert "relative to zzs" in text and "Edge shift from this beamtime's standard" in text


def test_the_checks_render_on_the_page_and_never_as_needing_you():
    checks = DC.beamtime_checks(_three_series())
    data = {"beamtime": "SYN_beamtime", "built": True, "stale": False, "records": [], "totals": {},
            "needs_first": [], "questions_left": [], "questions_unread": False, "completeness_held": 0,
            "groups_asked": [], "curves_waiting": [], "guesses": [], "older_format": False, "format": "1.25.0",
            "data_checks": checks}
    page = RP.render_page(data)
    text = RP.visible_text(page)
    assert "What the measured data shows" in text
    assert "The spectrum barely changes across these potentials; is that expected?" in text
    assert DC.CROSS_BEAMTIME_SKIPPED in text
    first = text.split("What needs you first", 1)[1].split("What the measured data shows", 1)[0]
    assert "barely changes" not in first and "Nothing. Every record has what it needs." in first


def test_rates_at_another_stated_gain_are_scaled_before_the_ladder_compares_them():
    """The I0 reading scales as one over the amplifier gain: a run at double the gain reads half the rate, and is
    compared only once scaled (else it would look like a stronger filter)."""
    b = _ladder_bundle(rate_of_conflicted=2.5e4)                       # half the filter-20 rate ...
    for s in b["processing_results"][3]["acquisition"]["scans"]:
        s["i0_gain"] = 2e-9                                            # ... at double the gain
    (w,) = DC.filter_witnesses(b)
    assert w["verdict"] == "matches" and w["matches"] == 20
    assert "scaled to gain 1e-09" in w["statement"]


def test_the_review_listing_shows_the_checks_apart_from_what_it_asks_you_to_accept():
    from isaac_api.local_import import review as RV

    checks = RV._data_checks(_three_series())
    assert checks and all(set(c) <= {"title", "said", "question"} for c in checks)
    result = {"values_to_review": 0, "records": 1, "records_built_since_last_change": True, "fields_filter": None,
              "fields": [], "fields_total": 0, "scan_decisions": [], "groupings": [], "curves": [], "next": "nothing",
              "data_checks": checks}
    text = RV.render(result)
    assert "What the measured data shows (for your look; none of it changes a value or holds a record back):" in text
    assert "barely changes across these potentials" in text
    assert "listing" not in result                                     # no accept digest is made over the checks


def test_a_changed_filter_with_nothing_to_compare_is_never_said_to_match():
    """Re-review: filter 22 has no other scan in the beamtime, so the witness says which scans match their own header
    and which could not be compared, never that each scan matches."""
    b = _within_run([(1, 20.0, 5.1e4), (2, 20.0, 5.1e4)] + [(n, 22.0, 4.0e4) for n in range(3, 10)],
                    [{"value": "20", "witnesses": HEADER}, {"value": "22", "witnesses": HEADER}])
    b["processing_results"][2]["acquisition"]["scans"] = []             # no rung at filter 22
    (w,) = DC.filter_witnesses(b)
    assert w["verdict"] == "changed_within_run"
    assert "Each scan's rate matches" not in w["statement"]
    assert ("scan(s) 1-2 match their own header's filter; scan(s) 3-9 (filter 22) could not be compared, as no other "
            "scan of this beamtime is at that filter") in w["statement"]


def test_the_evolving_trend_leaves_out_a_scan_another_note_excludes_and_says_a_scan_not_aligned():
    """Re-review: a scan another logbook note excludes ("went to open circuit") is not in the later scans' mean, and a
    scan that could not be aligned is listed as not aligned, never omitted."""
    run = "01_SYN_ZZ5_100mV"
    per = [{"scan_id": f"{run}#{n}", "run": run, "scan": n, "white_line_eV": v, "e0_eV": None, "kept": n >= 3}
           for n, v in zip(range(1, 7), (11218.6, 11218.4, 11218.2, 11218.2, 11225.0, 11218.2))]
    notes = [{"run": run, "action": "start_from", "scans": [3], "reason": "first scans still evolving",
              "quote": "start from scan 3"},
             {"run": run, "action": "exclude", "scans": [5], "reason": "went to open circuit", "quote": "scan 5 OCV"}]
    b = _bundle([("g1", run, "zz5", 0.1, "sample", {"notes": notes, "per_scan": per})])
    b["processing_results"][0]["scan_decisions"] = {"rows": [{"run": run, "scan": n} for n in range(1, 8)]}
    (it,) = [i for i in DC.beamtime_checks(b)["items"] if i["check"] == "logbook_vs_data"]
    assert "scan 5 (excluded by another note): 11225.00" in it["said"]
    assert "mean (11218.20 eV over 3 scan(s), without the excluded" in it["said"]
    assert "by +0.40, +0.20 eV" in it["said"]
    assert "scan(s) 7: not aligned, so not measured" in it["said"]
