"""Slice 5d (a fresh session's friction on a real beamtime, 28 Nov 2026): findings 14, 15 and 16.

SYNTHETIC data only (SYN_* names, ZZ samples, every header says SYNTHETIC FIXTURE).

- 14: a motor / alignment scan stored inside a run file is said as "not an energy scan (a motor/alignment scan)", never
  "not usable: too_few_points", and is not counted toward ``most_scans_dropped``.
- 15: the quick-merge agreement row is shown in the normal ``show processing-result`` view and on the review page.
- 16: ``bundle review`` with no built record says plainly why there is nothing to review, exit 1.
"""

from __future__ import annotations

import json

import pytest

from isaac_api.local_import import cli

from tests_support_records import pristine_bundle  # noqa: F401


# --- 14: motor / alignment scans inside a run file ------------------------------------------------------------------


def _motor_cols(EX_t, seed, n):
    c = EX_t.scan_cols(seed)
    out = {k: v[:n].copy() for k, v in c.items()}
    out["energy"][:] = out["energy"][0]
    out["absev"][:] = out["absev"][0]
    return out


def _write_run_with_motor_scans(root, stem, hour, energy_scans, motor_scans, EX_t):
    d = root / f"{stem}_dir"
    d.mkdir(parents=True)
    blocks = []
    scans = [(c, EX_t.SCAN_CMD) for c in energy_scans] + [(c, "ascan Sz -1 1 3 0.5") for c in motor_scans]
    for j, (c, cmd) in enumerate(scans, start=1):
        text = EX_t._spec(c, j, hour, command=cmd)
        (d / f"{stem}_{j:03d}.dat").write_text(text)
        blocks.append(text)
    (root / stem).write_text(f"#F {stem}\n#E 1\n\n" + "\n".join(blocks))


@pytest.fixture
def EX_t():
    pytest.importorskip("numpy")
    pytest.importorskip("larch")
    pytest.importorskip("scipy")
    pytest.importorskip("yaml")
    import test_local_import_engine_xas as T
    return T


def test_motor_scans_in_a_run_file_are_said_as_such_and_not_counted_as_dropped(tmp_path, monkeypatch, EX_t):
    monkeypatch.setenv("ISAAC_PROCESSING_ENGINE", "v1")
    from isaac_api.local_import import mutations as M
    from isaac_api.local_import.processing import engine_xas as EX

    root = tmp_path / "SYN_beamtime"
    EX_t.write_beamtime(root, [("01_SYN_ZZ1_060mV", 9, [EX_t.scan_cols(10 + k, d=d) for k, d in enumerate(EX_t.REF_D)])])
    # three energy scans and FOUR 4-point sample-motor alignment scans in one run file: before 5d they were dropped as
    # "not usable: too_few_points" and set most_scans_dropped (4 dropped > 3 kept)
    _write_run_with_motor_scans(root, "02_SYN_ZZ2_060mV", 11,
                                [EX_t.scan_cols(20 + k, d=d) for k, d in enumerate(EX_t.SMP_D[:3])],
                                [_motor_cols(EX_t, 40 + k, 4) for k in range(4)], EX_t)
    out = tmp_path / "out"
    assert cli.main(["import", str(root), "--out", str(out)]) == 0
    M.group(out)
    M.process(out, source=str(root))
    res = [r for r in M.load(out)["processing_results"] if r.get("protocol_id") == EX.PROTOCOL_ID]
    smp = EX_t.by_run(res, "02_SYN_ZZ2")
    rows = smp[EX.DECISIONS_KEY]["rows"]
    motor = [x for x in rows if EX.is_motor_scan_row(x)]
    assert len(motor) == 4, rows
    for x in motor:
        said = x["reasons"][0]["said"]
        assert said.startswith("not an energy scan (a motor/alignment scan)") and "ascan Sz" in said, said
        assert x["reasons"][0]["code"] == "not_an_energy_scan"
    assert not any("too_few_points" in json.dumps(x["reasons"]) for x in rows)
    assert sum(1 for x in rows if x["decision"] == "keep") == 3
    assert "most_scans_dropped" not in smp["qc"]["reasons"], smp["qc"]
    assert "not an energy scan (a motor/alignment scan)" in smp[EX.DECISIONS_KEY]["statement"]


def test_the_motor_scan_rule_is_conservative():
    np = pytest.importorskip("numpy")
    from types import SimpleNamespace

    from isaac_api.local_import.processing import engine_xas as EX

    choice = SimpleNamespace(energy="absev")
    flat = {"energy": np.array([11200.0]), "diagnostics": {"points_read": 30}}
    short = {"energy": np.arange(3.0), "diagnostics": {"points_read": 3}}
    no_s = SimpleNamespace(header_lines=["#C SYNTHETIC"])
    energy_s = SimpleNamespace(header_lines=["#S 1  gscan energy 1 2 3"])
    motor_s = SimpleNamespace(header_lines=["#S 4  dscan samx -1 1 10 1"])
    # (1) a #S line naming a non-energy scan: a motor scan, whatever the point count
    assert "dscan samx" in EX.motor_scan_reason(motor_s, choice, short, "too_few_points")
    assert EX.motor_scan_reason(motor_s, choice, None, None) is not None
    # an energy scan's #S line: never
    assert EX.motor_scan_reason(energy_s, choice, flat, "too_few_points") is None
    # (2) no #S line: only a flat energy column over at least MIN_SCAN_POINTS points read
    assert "1 distinct value over 30 points" in EX.motor_scan_reason(no_s, choice, flat, "too_few_points")
    assert EX.motor_scan_reason(no_s, choice, short, "too_few_points") is None      # a stopped fragment stays so
    # an unreadable file or an exclusion keeps its own reason
    assert EX.motor_scan_reason(motor_s, choice, None, "unreadable:bad") is None
    assert EX.motor_scan_reason(motor_s, choice, None, "excluded_by_params_file") is None


# --- 15: the quick-merge agreement in the normal show view and on the review page ----------------------------------


def test_show_processing_result_gives_the_quick_merge_agreement_without_full():
    from test_local_import_show_scan_selection import _result, _view

    view = _view(_result())
    assert view["quick_merge_agreement"] == "differs (rough reference)"
    assert "quick_merge_agreement" not in _view(_result(quick=False))


def test_the_review_page_curve_says_how_it_compares_with_the_quick_merge(pristine_bundle, tmp_path):
    import shutil

    from isaac_api.local_import import mutations as M
    from isaac_api.local_import import records as R
    from isaac_api.local_import import review_page as RP
    from isaac_api.local_import.processing.quick_merge import RESULT_KEY
    from test_local_import_review_page import _add_curve, _make_clean

    bdir = tmp_path / "b"
    shutil.copytree(pristine_bundle, bdir)
    assert cli.main(["bundle", "group", str(bdir)]) == 0
    gid = _make_clean(bdir)
    res = _add_curve(bdir, gid)
    b = M.load(bdir)
    r = next(x for x in b["processing_results"] if x["result_id"] == res["result_id"])
    r[RESULT_KEY] = [{"relative_path": "MERGE/SYN_ZZ1_quick.txt", "verdict": "differs", "role": "rough_reference",
                      "preferred_for_record": False, "treated_as_truth": False,
                      "statement": "A rough reference (SYN)."}]
    M.save_bundle(bdir, b)
    R.build_records(bdir)
    assert cli.main(["bundle", "review", str(bdir), "--html"]) == 0
    text = RP.visible_text((bdir / RP.PAGE_DIR / RP.PAGE_FILE).read_text(encoding="utf-8"))
    assert "Your quick merge: this curve differs from SYN_ZZ1_quick.txt" in text
    assert "never goes into the record, and a difference alone makes neither curve wrong." in text


# --- 16: review with no record built says why, exit 1 ----------------------------------------------------------------


def test_review_after_a_build_of_no_record_is_refused_and_says_why(pristine_bundle, tmp_path, capsys):
    import shutil

    from isaac_api.local_import import records as R
    from isaac_api.local_import import review as RV

    bdir = tmp_path / "b"
    shutil.copytree(pristine_bundle, bdir)  # imported, never grouped
    R.build_records(bdir)                   # builds nothing (0 drafts)
    capsys.readouterr()
    assert cli.main(["bundle", "review", str(bdir)]) == 1
    err = capsys.readouterr().err
    assert "Nothing to review: `build-records` ran and built no record." in err
    assert "propose the record groups" in err and "isaac bundle group" in err
    assert cli.main(["bundle", "review", str(bdir), "--json"]) == 1
    with pytest.raises(RV.ReviewRefused) as refused:
        RV.accept(bdir, by="Quillfeather Test")
    assert refused.value.code == 1 and "built no record" in str(refused.value)
