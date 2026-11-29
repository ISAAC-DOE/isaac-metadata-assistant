"""Slice 5e (DEC-104), the engine side: what ``isaac.xas.v1`` measures beside each curve (processing/measured.py), the
beamtime checks over a processed SYNTHETIC beamtime, and the record those values reach (still valid, still shown).

SYNTHETIC scans only (test_local_import_engine_xas: an invented logistic edge with a Gaussian white line at the
tabulated Ir L3 energy; SYN_* / ZZ* names; every header says SYNTHETIC FIXTURE). Skipped without the processing extra.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

np = pytest.importorskip("numpy", reason="XAS processing tests need the optional `processing` extra (numpy)")
pytest.importorskip("larch", reason="XAS processing tests need the optional `processing` extra (xraylarch)")
pytest.importorskip("scipy", reason="the xas-analysis engine needs scipy")
pytest.importorskip("yaml", reason="the xas-analysis engine needs pyyaml (the optional `processing` extra)")

import test_local_import_engine_xas as T  # noqa: E402
from test_local_import_record_provenance import (  # noqa: E402,F401  (fixtures)
    _exported_v1, _make_engine_run)
from test_local_import_records import BY, bdir, fake_upstream, pristine  # noqa: E402,F401  (fixtures)

from isaac_api.local_import import data_checks as DC  # noqa: E402
from isaac_api.local_import import mutations as M  # noqa: E402
from isaac_api.local_import.processing import engine_xas as EX  # noqa: E402
from isaac_api.local_import.processing import measured as MS  # noqa: E402


@pytest.fixture(autouse=True)
def _engine_on(monkeypatch):
    monkeypatch.setenv("ISAAC_PROCESSING_ENGINE", "v1")


@pytest.fixture(scope="module", autouse=True)
def _name_deductions_off():
    from tests_support_records import without_name_deductions

    with without_name_deductions():
        yield


# --- the blocks on their own ----------------------------------------------------------------------------------------


def test_header_values_read_keyed_and_positional_lines():
    assert MS.header_values(["#P0 dummy0=4 emiss=9175.4 filter=20 i0gain=2e-09"], (),
                            ("filter", "emiss", "i0gain")) == {"filter": 20.0, "emiss": 9175.4, "i0gain": 2e-9}
    motors = ["#O0 dummy0 emiss filter i0gain", "#P0 4 9175.5 35 1e-09"]
    assert MS.header_values(["#P0 4 9175.5 35 1e-09"], motors, ("filter", "emiss", "i0gain")) == {
        "filter": 35.0, "emiss": 9175.5, "i0gain": 1e-9}
    # a #P line that does not pair with its #O line is never guessed
    assert MS.header_values([], ["#O0 dummy0 emiss filter", "#P0 4 9175.5"], ("filter",)) == {}


def test_the_white_line_vertex_is_sub_grid_and_a_window_edge_maximum_is_excluded():
    E = np.arange(11205.0, 11240.0, 0.5)
    n = 1.0 / (1 + np.exp(-(E - 11215.0) / 1.2)) + 2.0 * np.exp(-((E - 11218.13) / 1.5) ** 2)
    wl = MS.white_line_of(E, n, 11215.0, np)
    assert abs(wl["energy_eV"] - 11218.13) < 0.05 and wl["fitted"] and not wl["at_window_edge"]
    rising = 1.0 / (1 + np.exp(-(E - 11236.0) / 1.2))       # still rising at the window's high end: no peak inside
    edge = MS.white_line_of(E, rising, 11215.0, np)
    assert edge["at_window_edge"] and "window's high edge" in edge["why_not"]
    blk = MS.white_line_block(E, rising, {"element": "Ir", "edge": "L3", "E_edge_eV": 11215.0}, {}, [], set(), np)
    assert blk["applies"] is False and "high edge" in blk["why_not"]


def test_no_white_line_block_at_a_k_edge():
    E = np.arange(4950.0, 5000.0, 0.5)
    n = 1.0 / (1 + np.exp(-(E - 4966.0) / 1.0)) + 0.5 * np.exp(-((E - 4970.0) / 1.5) ** 2)
    blk = MS.white_line_block(E, n, {"element": "Ti", "edge": "K", "E_edge_eV": 4966.0}, {}, [], set(), np)
    assert blk["applies"] is False and "L3 edges only" in blk["why_not"] and "Ti K" in blk["why_not"]


def test_e0_uncertainty_combines_the_grid_step_and_the_scan_spread():
    E = np.r_[np.arange(11200.0, 11214.0, 1.0), np.arange(11214.0, 11230.0, 0.2)]
    per = [{"scan_id": f"s#{k}", "e0_eV": v} for k, v in enumerate((11216.8, 11217.0, 11216.9, 11217.1))]
    u = MS.e0_uncertainty(E, 11216.9, per, {p["scan_id"] for p in per}, np)
    se = np.std([11216.8, 11217.0, 11216.9, 11217.1], ddof=1) / 2
    assert u["grid_step_eV"] == 0.2 and abs(u["sigma_eV"] - (se ** 2 + (0.2 / 12 ** 0.5) ** 2) ** 0.5) < 1e-3
    one = MS.e0_uncertainty(E, 11216.9, per[:1], {"s#0"}, np)
    assert abs(one["sigma_eV"] - 0.2 / 12 ** 0.5) < 1e-3 and "no scan-to-scan spread" in one["statement"]


def test_the_emission_setting_and_its_detuning():
    rows = [{"kept": True, "emission_eV": 9175.4}, {"kept": True, "emission_eV": 9175.4}, {"kept": False, "emission_eV": 1}]
    em = MS.emission_block(rows, {"element": "Ir", "edge": "L3"})
    assert em["stated_eV"] == 9175.4 and em["line"] == "Ir La1" and em["tabulated_eV"] == 9175.0
    assert em["detuning_eV"] == 0.4 and "no self-absorption, dead-time or emission-detuning correction" in em["statement"]
    far = MS.emission_block([{"kept": True, "emission_eV": 9300.0}], {"element": "Ir", "edge": "L3"})
    assert far["line"] is None and "no detuning is stated" in far["statement"]
    assert MS.emission_block([{"kept": True, "emission_eV": None}], {"element": "Ir", "edge": "L3"}) is None


# --- a processed synthetic beamtime ---------------------------------------------------------------------------------


def _cols(seed, *, i0=1.0, wl_shift=0.0, gain=1e-9):
    c = T.scan_cols(seed, wl_shift=wl_shift)
    c["I0"] = c["I0"] * i0
    c["vortDT"] = c["vortDT"] * i0
    c["i0gain"] = np.full(c["I0"].size, gain)     # the REAL layout: the gain in a data column (last), per point
    return c


def _beamtime(tmp_path):
    """ZZ1 over three potentials with filters 0 and 20 (the white line moves with potential); ZZ2 over three
    potentials, flat, its first run NAMED filter35 while its headers state filter 20, and its later two runs at
    double the I0 gain (the I0 reading halves, so the raw IF/I0 and its edge step double). The gain is in the
    ``i0gain`` DATA column and the #P line carries ``srs0g=0 I0gain=0``, as the real files of two beamlines do."""
    from isaac_api.local_import import cli

    runs = [("01_SYN_ZZ1_filter0_100mV", 8, [_cols(10 + k, i0=3.0) for k in range(3)]),
            ("02_SYN_ZZ1_filter20_400mV", 9, [_cols(20 + k, i0=0.5, wl_shift=0.6) for k in range(3)]),
            ("03_SYN_ZZ1_filter20_800mV", 10, [_cols(30 + k, i0=0.5, wl_shift=1.2) for k in range(3)]),
            ("04_SYN_ZZ2_filter35_100mV", 11, [_cols(40 + k, i0=0.5) for k in range(3)]),
            ("05_SYN_ZZ2_filter20_400mV", 12, [_cols(50 + k, i0=0.5, gain=2e-9) for k in range(3)]),
            ("06_SYN_ZZ2_filter20_800mV", 13, [_cols(60 + k, i0=0.5, gain=2e-9) for k in range(3)])]
    for stem, _h, scans in runs:
        if stem[:2] in ("05", "06"):
            for c in scans:
                c["I0"] = c["I0"] * 0.5               # the I0 reading at gain 2e-9: half the 1e-9 reading
    root = tmp_path / "SYN_beamtime"
    T.write_beamtime(root, runs)
    for p in root.rglob("*"):
        if p.is_file():
            k = p.name[:2]
            text = p.read_text().replace("filter=10", "filter=0" if k == "01" else "filter=20")
            text = text.replace("Sr=0", "Sr=0 srs0g=0 I0gain=0")
            # the i0gain column (written last) in the beamline's own e-notation (the writer's %.6f would print 0)
            gain = "2e-09" if k in ("05", "06") else "1e-09"
            p.write_text("\n".join(ln.rsplit(" ", 1)[0] + " " + gain if ln and not ln.startswith("#") else ln
                                   for ln in text.split("\n")))
    out = tmp_path / "out"
    assert cli.main(["import", str(root), "--out", str(out)]) == 0
    M.group(out)
    M.process(out, source=str(root))
    return out


@pytest.fixture(scope="module")
def beamtime(tmp_path_factory):
    os.environ["ISAAC_PROCESSING_ENGINE"] = "v1"
    return _beamtime(tmp_path_factory.mktemp("s5e"))


def _result(bdir, prefix):
    return T.by_run(T.v1_results(bdir), prefix)


def test_each_result_carries_its_measured_blocks(beamtime):
    r = _result(beamtime, "02_SYN_ZZ1")
    wl = r[EX.WHITE_LINE_KEY]
    assert wl["applies"] and wl["edge"] == "Ir L3" and 11218.0 < wl["energy_eV"] < 11219.2
    assert wl["energy_sigma_eV"] is not None and wl["scans"] == 3 and "no self-absorption" in wl["energy_definition"]
    assert r["e0"]["uncertainty"]["sigma_eV"] == r["outputs"]["e0_uncertainty_eV"] > 0
    acq = r["acquisition"]
    assert [x["filter"] for x in acq["scans"]] == [20.0] * 3 and all(x["i0_per_s"] > 0 for x in acq["scans"])
    # the gain is the data column's (never the #P srs0g=0 / I0gain=0, which are no gain)
    assert acq["i0_gain"]["stated"] == [1e-9] and not acq["i0_gain"]["changes_within"]
    assert acq["i0_gain"]["key"] == "the i0gain column (median over the scan)"
    assert ": 0 (" not in acq["statement"] and "srs0g" not in acq["statement"]
    assert acq["emission"]["detuning_eV"] == 0.4 and "+0.40 eV from it" in acq["statement"]
    assert len(r[EX.MEASURED_PER_SCAN_KEY]) == 3


def test_the_beamtime_checks_over_the_processed_beamtime(beamtime):
    b = M.load(beamtime)
    checks = DC.beamtime_checks(b)
    by = {}
    for it in checks["items"]:
        by.setdefault(it["check"], []).append(it)
    (w,) = checks["filter_witnesses"]
    # no other scan is at filter 35: the header's 20 matches, the name's 35 cannot be excluded
    assert w["verdict"] == "cannot_exclude" and w["matches"] == 20 and w["runs"] == ["04_SYN_ZZ2_filter35_100mV"]
    assert "rates at another stated I0 gain are scaled to gain 1e-09" in w["statement"]
    assert "A/V sensitivity" in w["statement"]
    (gain,) = [i for i in by["i0_gain_change"] if i.get("sample")]
    assert "x2" in gain["said"] and "A/V sensitivity" in gain["said"]
    trend = {i["sample"]: i for i in by["edge_step_trend"]}
    zz2 = next(v for k, v in trend.items() if "zz2" in k)
    assert abs(zz2["ratio_last_over_first"] - 2.0) < 0.05 and abs(zz2["gain_corrected_ratio"] - 1.0) < 0.05
    (flat,) = by["potential_response"]
    assert "zz2" in flat["sample"] and flat["blocks"] is False      # ZZ1 moves with potential, ZZ2 does not


def test_the_filter_witness_reaches_the_conflict_question(beamtime):
    from isaac_api.local_import import question_context as QC
    from isaac_api.local_import import questions as Q

    b = M.load(beamtime)
    payload = Q.consolidate(b)
    qs = [q for q in payload["questions"] if q.get("kind") == "resolve_conflict"
          and any(b_c["subject"] == "filter" and t.get("id") == b_c["conflict_id"]
                  for t in q.get("targets") or () for b_c in b["conflicts"])]
    assert qs, "the filter conflict is asked"
    before = [q["question_id"] for q in qs]
    annotated, _shown = QC.annotate(qs, b, beamtime)
    (item,) = [i for i in annotated[0]["context"] if i["label"] == "The I0 count rate, by filter"]
    assert "matches filter 20, the reading of the scan headers" in item["note"]
    assert "cannot be excluded" in item["note"]
    assert [q["question_id"] for q in annotated] == before         # ids unchanged; evidence only
    assert not annotated[0].get("blocking")


def test_the_first_scans_a_logbook_drops_are_shown_beside_the_note(tmp_path, monkeypatch):
    """Independent review: when the logbook drops the scan the merge grid came from, the kept scans move to a new
    grid; the dropped scans (on the old grid) must still get their per-scan values, marked left out, and the logbook
    item must show them. Through the engine, with the logbook's start_from note."""
    monkeypatch.setenv("ISAAC_PROCESSING_ENGINE", "v1")
    early = [T.scan_cols(70 + k, d=0.05 * k, wl_shift=0.8 - 0.2 * k) for k in range(4)]   # still settling
    # the later scans on a slightly shorter grid: the modal grid is the early (dropped) scans', so the merge grid moves
    later = [T.scan_cols(80 + k, d=0.03 * k, n_points=T.GRID.size - 3) for k in range(3)]
    runs = [("01_SYN_ZZ1_060mV", 9, [T.scan_cols(10 + k) for k in range(4)]), ("02_SYN_ZZ2_060mV", 11, early + later)]
    bdir, root = T.imported(tmp_path, runs, process=False)
    note = {"source": {"path": "SYN_logbook.txt", "locator": "line 1"}, "quote": "SYN: start from scan #5",
            "action": "start_from", "scans": [5], "reason": "first scans still evolving", "strength": "stated"}
    Mm = T._notes_module(monkeypatch, {"02_SYN_ZZ2_060mV": [note]})
    Mm.process(bdir, source=str(root))
    r = T.by_run(T.v1_results(bdir), "02_SYN_ZZ2")
    rows = {x["scan"]: x for x in r[EX.DECISIONS_KEY]["rows"]}
    assert [k for k, x in sorted(rows.items()) if x["decision"] == "drop"] == [1, 2, 3, 4]
    per = {x["scan"]: x for x in r[EX.MEASURED_PER_SCAN_KEY]}
    assert sorted(per) == [1, 2, 3, 4, 5, 6, 7]
    assert [per[k]["kept"] for k in range(1, 8)] == [False] * 4 + [True] * 3
    # the merge grid moved to a kept scan's, so the dropped scans were interpolated onto it (said so), not left out
    assert "dropped" in (next(s for s in r["steps"] if s["step"] == "merge")["params"]["grid"])
    assert all(per[k].get("regridded") for k in range(1, 5)) and not any(per[k].get("regridded") for k in (5, 6, 7))
    assert all(per[k]["white_line_eV"] is not None for k in range(1, 8))
    assert per[1]["white_line_eV"] > per[6]["white_line_eV"] + 0.3          # the settling scans, measured
    (it,) = [i for i in DC.beamtime_checks(M.load(bdir))["items"] if i["check"] == "logbook_vs_data"]
    assert "scan 1 (left out):" in it["said"] and "scan 4 (left out):" in it["said"] and "scan 5:" in it["said"]
    assert "the scans before scan 5 differ from the later scans' mean" in it["said"]


# --- the record: valid, exported, and every new value shown -----------------------------------------------------------


@pytest.fixture()
def engine_run(tmp_path, monkeypatch):
    return _make_engine_run(tmp_path, monkeypatch)


def test_the_record_with_white_line_edge_shift_and_emission_validates_and_is_shown(bdir, tmp_path, engine_run,
                                                                                  monkeypatch):
    from isaac_records.official import validate_official

    from isaac_api.local_import import records as R
    from isaac_api.local_import import review_page as RP

    real = DC.standard_for

    def a_standard(bundle, gid, result):
        got = real(bundle, gid, result)
        assert "why_not" in got                       # this one-group bundle has no standard of its own
        return {"group_id": "gS", "result": result, "result_id": "proc-gS-r-synthetic", "label": "ZZS synthetic standard",
                "run_label": "SYN_std", "e0_eV": 11216.5, "sigma_eV": 0.05,
                "mismatches": ["the filter was 10 for this sample and 35 for the standard"]}

    monkeypatch.setattr(DC, "standard_for", a_standard)
    res, record, sidecar, out, rid, _drop = _exported_v1(bdir, tmp_path, engine_run)
    assert validate_official(record, Path(os.environ["ISAAC_PORTAL_VALIDATOR_DIR"])).ok
    assert validate_official(record, T_REPO_ROOT()).ok
    (block,) = record["descriptors"]["outputs"]
    names = [d["name"] for d in block["descriptors"]]
    assert names == ["edge_position", "white_line_energy", "white_line_intensity", "edge_shift"]
    d = {x["name"]: x for x in block["descriptors"]}
    assert d["edge_position"]["uncertainty"]["basis"] == "reported" and "grid step" in d["edge_position"]["uncertainty"]["notes"]
    assert d["edge_shift"]["relative_to"] == {"operation": "subtract", "reference_label": "ZZS synthetic standard"}
    assert "the filter was 10 for this sample and 35 for the standard" in d["edge_shift"]["definition"]
    assert abs(d["edge_shift"]["value"] - (d["edge_position"]["value"] - 11216.5)) < 1e-6
    for s in record["measurement"]["series"]:
        assert s["conditions"]["emission_energy_eV"] == 9175.4 and s["conditions"]["emission_detuning_eV"] == 0.4
    for name in names:
        assert f"descriptors:{name}" in sidecar["evidence"]
    # nothing new appears as a value the scientist did not see: every descriptor value and condition is on the page
    page = RP.visible_text(RP.render_page(RP.page_data(bdir)))
    for x in block["descriptors"]:
        assert RP._number(x["value"], x["unit"]) in page, x["name"]
    for k, v in record["measurement"]["series"][0]["conditions"].items():
        assert RP._number(v, "eV" if k.endswith("_eV") else None) in page, k
    assert "What the measured data shows" in page
    # and the draft still passes draft validation (the export ran it)
    draft = json.loads((bdir / R.DRAFTS_DIR / "g1.draft.json").read_text())
    from isaac_records.draft_validator import validate_draft

    assert validate_draft(draft).ok


def T_REPO_ROOT():
    import isaac_api.workspace as ws

    return ws.REPO_ROOT
