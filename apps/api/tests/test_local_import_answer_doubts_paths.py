"""Answers worth a check, on every write path: the answer is saved as given and its doubts are said with the reply;
a dry run or preview says them and stores nothing; several answers at once give ONE list. SYNTHETIC fixtures only: the
committed multi-operator corpus, every name, number and instant invented.
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys

import pytest

from tests_support_records import BY, REPO_ROOT, pristine_bundle  # noqa: F401
from test_local_import_answer_doubts import _miss, _start, _temperature_pair, _with_group, bdir  # noqa: F401

from isaac_api.local_import import answer_doubts as AD
from isaac_api.local_import import bundle as B
from isaac_api.local_import import cli
from isaac_api.local_import import mutations as M
from isaac_api.local_import import question_site as S
from isaac_api.local_import import question_site_import as QSI
from isaac_api.local_import import workbook_answers as W


def _digest(bdir):  # noqa: F811
    return hashlib.sha256((bdir / "bundle.json").read_bytes()).hexdigest()


def _files(bdir):  # noqa: F811
    return sorted(p.name for p in bdir.iterdir() if p.name != ".bundle.lock")   # every decide takes the lock


def test_decide_saves_the_answer_and_says_its_doubts(bdir):  # noqa: F811
    d4 = _start(M.load(bdir), "run-001", local=True)["candidate_id"]
    out = M.decide(bdir, target_ids=[d4], decision="correct", value="2100-03-05T00:00:00Z", **BY)
    assert out["recorded"] == [d4]
    assert sorted(d["kind"] for d in out["doubts"]) == ["contradicts_files", "outside_beamtime_times"]
    assert "Recorded as you gave it. Worth a check: " in out["statement"] and "doubt-" not in out["statement"]
    saved = M.load(bdir)
    assert saved["scientist_decisions"][-1]["value"] == "2100-03-05T00:00:00Z"
    assert "doubt-" not in (bdir / "bundle.json").read_text() and B.validate_bundle(saved) == []


def test_the_parser_values_a_doubt_quotes_are_recorded_as_shown(bdir):  # noqa: F811
    d4 = _start(M.load(bdir), "run-001", local=True)["candidate_id"]
    out = M.decide(bdir, target_ids=[d4], decision="correct", value="2100-03-05T00:00:00Z", **BY)
    quoted = {e["candidate_id"] for d in out["doubts"] for e in d["evidence"] if e.get("candidate_id")}
    assert quoted
    shown = {e["target"]["id"] for e in M.load(bdir).get("exposures") or () if e["command"] == AD.EXPOSURE_COMMAND}
    assert quoted <= shown


def test_an_answer_the_files_support_says_nothing_and_a_replay_raises_nothing(bdir):  # noqa: F811
    d4 = _start(M.load(bdir), "run-001", local=True)["candidate_id"]
    ok = M.decide(bdir, target_ids=[d4], decision="correct", value="2099-12-31T16:10:00-08:00", **BY)
    assert "doubts" not in ok and "Worth a check" not in ok["statement"]
    M.decide(bdir, target_ids=[d4], decision="correct", value="2100-03-05T00:00:00Z", **BY)
    again = M.decide(bdir, target_ids=[d4], decision="correct", value="2100-03-05T00:00:00Z", **BY)
    assert again["unchanged"] == [d4] and "doubts" not in again


def test_a_dry_run_shows_the_doubt_and_writes_nothing(bdir):  # noqa: F811
    d4 = _start(M.load(bdir), "run-001", local=True)["candidate_id"]; before, listed = _digest(bdir), _files(bdir)
    out = M.decide(bdir, target_ids=[d4], decision="correct", value="2100-03-05T00:00:00Z", dry_run=True, **BY)
    assert out["dry_run"] and len(out["doubts"]) == 2 and _digest(bdir) == before
    assert "It would be recorded as you gave it. Worth a check: " in out["statement"]
    assert "Recorded as you gave it" not in out["statement"]
    assert _files(bdir) == listed and not M.pending_exposures(bdir)   # no decision, no exposure, no file


@pytest.mark.parametrize("broken", ["doubts_for", "Index", "doubt_sentence"])
def test_a_check_that_fails_inside_the_write_never_stops_the_answer_being_saved(bdir, monkeypatch, broken):  # noqa: F811
    d4 = _start(M.load(bdir), "run-001", local=True)["candidate_id"]

    def boom(*a, **k):
        raise RuntimeError("synthetic failure inside the check")

    monkeypatch.setattr(AD, broken, boom)
    out = M.decide(bdir, target_ids=[d4], decision="correct", value="2100-03-05T00:00:00Z", **BY)
    assert out["recorded"] == [d4] and "doubts" not in out and "Worth a check" not in out["statement"]
    assert M.load(bdir)["scientist_decisions"][-1]["value"] == "2100-03-05T00:00:00Z"


def test_many_answers_with_doubts_give_one_list(bdir, tmp_path, capsys):  # noqa: F811
    b = M.load(bdir); runs = [f"run-00{n}" for n in range(1, 10)]
    answers = [{"target": [_start(b, r, local=True)["candidate_id"]], "value": "2099-06-01T00:00:00Z"} for r in runs]
    (tmp_path / "answers.json").write_text(json.dumps(answers))
    assert cli.main(["bundle", "decide", str(bdir), "--answers", str(tmp_path / "answers.json"),
                     "--decision", "correct", "--by", BY["by"]]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["recorded"] == 9 and out["doubts"]["answers"] == 9 and out["doubts"]["total"] == 18
    assert out["statement"].count("worth a check") == 1 and "9 answers are worth a check" in out["statement"]


def test_each_bulk_path_carries_the_answers_doubts(bdir):  # noqa: F811
    d4 = _start(M.load(bdir), "run-001", local=True)["candidate_id"]
    plan = {"call": "target", "target_ids": [d4], "decision": "correct", "value": "2100-03-05T00:00:00Z", "note": "SYN"}
    assert len(W._outcome(dict(plan), bdir, by=BY["by"], orcid=None, dry_run=True)["doubts"]) == 2
    assert len(QSI._outcome(dict(plan), bdir, by=BY["by"], note="SYN", dry_run=True)["doubts"]) == 2


def test_the_bulk_summary_says_the_count_once():
    one = {"doubt_id": "doubt-aaaaaaaaaaaa", "kind": "contradicts_files", "target": {"kind": "candidate", "id": "c1"},
           "statement": "A says 1, you said 2"}
    two = {**one, "doubt_id": "doubt-bbbbbbbbbbbb", "kind": "outside_beamtime_times"}
    s = AD.bulk_summary([{"where": "'Runs'!C3", "doubts": [one, two]}, {"where": None, "doubts": []}])
    assert (s["answers"], s["total"]) == (1, 2) and s["statement"].startswith("1 answer is worth a check")
    assert s["items"][0]["where"] == "'Runs'!C3" and AD.bulk_summary([{"where": None, "doubts": []}]) is None


def test_a_group_wide_answer_says_its_sentence_once_in_the_list():
    """One answer for a group gives one doubt per run, all with one sentence: the list says the sentence once."""
    def doubt(n):
        return {"doubt_id": f"doubt-{n:012d}", "kind": "contradicts_files", "target": {"kind": "missing_value",
                "id": f"m{n}"}, "statement": "SYN_1: you gave 'filter20' (filter 20), but the files read 10"}
    s = AD.bulk_summary([{"where": "answer 1", "doubts": [doubt(n) for n in range(3)]}], applied=False)
    assert s["total"] == 3 and s["statement"].count("filter 20") == 1 and len(s["items"]) == 3
    assert "(each would be recorded as given)" in s["statement"]
    assert AD.doubt_sentence([doubt(n) for n in range(3)]).count("filter 20") == 1


def test_the_reply_names_five_doubts_and_counts_the_rest():
    ds = [{"statement": f"SYN statement {n}"} for n in range(7)]
    said = AD.doubt_sentence(ds)
    assert said.startswith(AD.WRITE_LEAD + AD.LINE_PREFIX) and said.count(AD.LINE_PREFIX) == AD.DOUBTS_SAID
    assert said.endswith(" (and 2 more worth a check)") and "SYN statement 5" not in said


def test_a_confirmed_guess_carrying_its_own_value_is_checked_like_a_correction(bdir):  # noqa: F811
    b = M.load(bdir); asked = _temperature_pair(b, stated=12.0); asked["value"] = None   # a fill confirmed on it
    [d] = AD.doubts_for(b, kind="candidate", obj=asked, decision="confirm", value=15)
    assert d.kind == "contradicts_files" and d.target == {"kind": "candidate", "id": asked["candidate_id"]}
    assert AD.doubts_for(b, kind="candidate", obj=asked, decision="confirm", value=None) == []
    asked["value"] = 15.0   # confirming the value the parser itself states is no answer of the scientist's own
    assert AD.doubts_for(b, kind="candidate", obj=asked, decision="confirm", value=15) == []


def test_an_absorber_answer_in_any_case_is_checked(bdir):  # noqa: F811
    gid = _with_group(bdir); b = M.load(bdir); g = next(x for x in b["record_groups"] if x["group_id"] == gid)
    upper = AD.doubts_for(b, kind="record_group", obj=g, decision="set_absorber", value=None, element="Pt", edge="L3")
    lower = AD.doubts_for(b, kind="record_group", obj=g, decision="set_absorber", value=None, element="pt", edge="l3")
    assert [d.kind for d in upper] == ["edge_not_scanned"] and [d.doubt_id for d in lower] == [d.doubt_id for d in upper]
    m = _miss(b, "sample.material.formula", "run-001")
    b["scientist_decisions"].append({"decision": "correct", "value": "IrO2", "target": {"kind": "missing_value",
                                                                                         "id": m["value_id"]}})
    ru = AD.doubts_for(b, kind="record_group", obj=g, decision="set_absorber", value=None, element="Ru", edge="K")
    ru_lower = AD.doubts_for(b, kind="record_group", obj=g, decision="set_absorber", value=None, element="ru", edge="k")
    assert {d.kind for d in ru} == {"edge_not_scanned", "absorber_not_in_formula"}
    assert [d.doubt_id for d in ru_lower] == [d.doubt_id for d in ru]


def test_kinds_no_check_reads_raise_nothing(bdir):  # noqa: F811
    b = M.load(bdir)
    for kind in ("processing_result", "experiment", "merge_candidate", "run", "source"):
        assert AD.doubts_for(b, kind=kind, obj={}, decision="correct", value="2100-03-05T00:00:00Z") == []


def test_the_site_import_gives_one_list(bdir, tmp_path, capsys):  # noqa: F811
    assert cli.main(["bundle", "group", str(bdir)]) == 0
    for g in [g for g in M.load(bdir)["record_groups"] if g.get("status") in B.LIVE_GROUP_STATUSES]:
        M.decide(bdir, target_ids=[g["group_id"]], decision="set_absorber", value=None, element="Ru", edge="K", **BY)
    S.export_site(bdir, tmp_path / "site", site_template=tmp_path / "no-template")
    site_data = tmp_path / "site" / "data" / "site-data.json"
    data = json.loads(site_data.read_text())
    card = next(c for c in data["cards"] if (c["field"] or {}).get("path") == "sample.material.name"
                and "ZZ1" in c["title"])
    answers = tmp_path / "answers.json"
    answers.write_text(json.dumps({
        "format": QSI.ANSWERS_FORMAT_ID, "format_version": "1.0.0", "bundle_id": data["bundle_id"],
        "bundle_version": data["bundle_version"], "exported_at": "2100-02-01T10:00:00Z", "log": [],
        "answers": [{"card_id": card["card_id"], "action": "value", "value": "IrO2", "typed": True, "note": "",
                     "by": "SYN Scientist", "at": "2100-02-01T10:00:00Z"}]}))
    before = _digest(bdir)
    preview = QSI.import_answers(bdir, answers, site_data=site_data)
    n = card["applies_to"]["count"]
    assert _digest(bdir) == before and preview["doubts"]["total"] == n   # every per-run doubt kept, for its id
    assert {d["kind"] for d in preview["doubts"]["items"]} == {"absorber_not_in_formula"}
    assert preview["doubts"]["answers"] == 1                             # one card is one answer
    assert "1 answer is worth a check (each would be recorded as given)" in preview["statement"]
    assert preview["statement"].count("the material 'IrO2'") == 1 and f"{n} runs (" in preview["statement"]
    assert all(d["where"] == card["title"] for d in preview["doubts"]["items"])
    assert preview["statement"].count("worth a check") == 1
    text = QSI.render_report(preview)
    assert text.count("Worth a check:") == 1 and text.count("the material 'IrO2'") == 1
    applied = QSI.import_answers(bdir, answers, site_data=site_data, apply=True)
    assert applied["counts"]["recorded"] == 1 and "(each recorded as given)" in applied["doubts"]["statement"]


def _ru_on_every_group(bdir):  # noqa: F811
    assert cli.main(["bundle", "group", str(bdir)]) == 0
    for g in [g for g in M.load(bdir)["record_groups"] if g.get("status") in B.LIVE_GROUP_STATUSES]:
        M.decide(bdir, target_ids=[g["group_id"]], decision="set_absorber", value=None, element="Ru", edge="K", **BY)


def test_one_answer_for_several_runs_is_said_once_naming_the_runs(bdir, tmp_path, capsys):  # noqa: F811
    _ru_on_every_group(bdir); b = M.load(bdir)
    slots = [_miss(b, "sample.material.formula", f"run-00{n}")["value_id"] for n in range(1, 5)]
    out = M.decide(bdir, target_ids=slots, decision="correct", value="IrO2", dry_run=True, **BY)
    assert len(out["doubts"]) == 4 and {d["kind"] for d in out["doubts"]} == {"absorber_not_in_formula"}
    assert out["statement"].count(AD.LINE_PREFIX) == 1 and out["statement"].count("the material 'IrO2'") == 1
    assert "Worth a check: 4 runs (" in out["statement"] and " and 1 more): the material 'IrO2' has no Ru" in out["statement"]
    assert "run-00" not in out["statement"]
    # several answers at once: one answer of the file is one answer, said in one line, and its own line says none
    (tmp_path / "a.json").write_text(json.dumps([{"target": slots, "value": "IrO2"}])); capsys.readouterr()
    assert cli.main(["bundle", "decide", str(bdir), "--answers", str(tmp_path / "a.json"), "--decision", "correct",
                     "--by", BY["by"]]) == 0
    got = json.loads(capsys.readouterr().out)
    assert (got["doubts"]["answers"], got["doubts"]["total"]) == (1, 4)
    assert "1 answer is worth a check" in got["statement"] and got["statement"].count("the material 'IrO2'") == 1
    assert AD.LINE_PREFIX not in got["results"][0]["result"]["statement"]


def test_the_runs_a_shared_line_is_about_are_named_then_counted():
    def d(n, run):
        return {"kind": "absorber_not_in_formula", "about": "the material 'IrO2' has no Ru in it",
                "run_words": run, "statement": f"{run}: the material 'IrO2' has no Ru in it",
                "target": {"kind": "missing_value", "id": f"m{n}"}}
    assert AD.said_lines([d(1, "SYN_A")]) == ["SYN_A: the material 'IrO2' has no Ru in it"]
    assert AD.said_lines([d(1, "SYN_A"), d(2, "SYN_B")]) == ["2 runs (SYN_A and SYN_B): the material 'IrO2' has no Ru in it"]
    many = [d(n, f"SYN_{n}") for n in range(5)] + [d(9, None)]
    assert AD.said_lines(many) == ["6 runs (SYN_0, SYN_1, SYN_2 and 3 more): the material 'IrO2' has no Ru in it"]
    # two answers of a bulk list are two lines, each naming its own answer
    s = AD.bulk_summary([{"where": "answer 1", "doubts": [d(1, "SYN_A"), d(2, "SYN_B")]},
                         {"where": "answer 2", "doubts": [d(3, "SYN_C")]}])
    assert s["answers"] == 2 and s["total"] == 3 and s["statement"].count("the material") == 2



# --- the confirmation (1.29.0): the scientist's yes that an answer worth a check stands --------------------------------


def _doubted(bdir, value="2100-03-05T00:00:00Z"):  # noqa: F811
    d4 = _start(M.load(bdir), "run-001", local=True)["candidate_id"]
    return d4, M.decide(bdir, target_ids=[d4], decision="correct", value=value, **BY)["doubts"]


def test_confirming_by_id_keeps_the_value_and_moves_the_doubt_to_confirmed(bdir):  # noqa: F811
    d4, doubts = _doubted(bdir); ids = [d["doubt_id"] for d in doubts]
    out = AD.confirm(bdir, ids, by=BY["by"])
    assert out["recorded"] and out["statement"].startswith("Noted:") and "nothing was changed" in out["statement"]
    assert "doubt-" not in out["statement"] and "d-0" not in out["statement"]
    saved = M.load(bdir); entry = saved["scientist_decisions"][-1]
    assert entry["decision"] == "confirm_doubts" and entry["target"] == {"kind": "experiment", "id": "experiment"}
    assert {x["kind"] for x in entry["value"]} == {"contradicts_files", "outside_beamtime_times"}
    assert saved["format_version"] == "1.29.0" and B.validate_bundle(saved) == []
    # the answer itself is untouched: the value the scientist gave is still the governing one
    assert next(d for d in saved["scientist_decisions"] if d["target"]["id"] == d4)["value"] == "2100-03-05T00:00:00Z"
    now = AD.current_doubts(saved)
    assert now["open"] == [] and sorted(d.doubt_id for d, _ in now["confirmed"]) == sorted(ids)
    # a new decision (another decider: a note alone is not part of the replay signature) raises nothing confirmed
    again = M.decide(bdir, target_ids=[d4], decision="correct", value="2100-03-05T00:00:00Z",
                     by="Second Synthetic Scientist", orcid=None)
    assert again["recorded"] == [d4] and "doubts" not in again
    assert AD.confirm(bdir, ids, by=BY["by"])["recorded"] is False         # the same yes is recorded once


def test_a_confirmation_holds_for_the_same_value_written_another_way(bdir):  # noqa: F811
    d4, doubts = _doubted(bdir); AD.confirm(bdir, [d["doubt_id"] for d in doubts], by=BY["by"])
    out = M.decide(bdir, target_ids=[d4], decision="correct", value="2100-03-04T16:00:00-08:00", **BY)
    assert "doubts" not in out


def test_a_moved_locator_keeps_the_confirmation_and_a_new_value_ends_it(bdir):  # noqa: F811
    d4, doubts = _doubted(bdir); AD.confirm(bdir, [d["doubt_id"] for d in doubts], by=BY["by"])
    b = M.load(bdir)
    for c in b["candidates"]:
        for e in c["evidence"]:
            e["locator"] = e["locator"].replace("line 2", "line 4")
    assert AD.current_doubts(b)["open"] == [] and len(AD.current_doubts(b)["confirmed"]) == 2
    out = M.decide(bdir, target_ids=[d4], decision="correct", value="2100-04-01T00:00:00Z", **BY)
    assert len(out["doubts"]) == 2 and len(AD.current_doubts(M.load(bdir))["open"]) == 2


def test_an_unknown_id_records_nothing_and_decide_cannot_record_a_confirmation(bdir):  # noqa: F811
    _, doubts = _doubted(bdir); before = _digest(bdir)
    with pytest.raises(M.MutationRefused) as exc:
        AD.confirm(bdir, [doubts[0]["doubt_id"], "doubt-000000000000"], by=BY["by"])
    assert exc.value.code == 6 and "isaac bundle doubts" in str(exc.value) and _digest(bdir) == before
    with pytest.raises(M.MutationRefused, match="bundle doubts"):
        M.decide(bdir, target_ids=["experiment"], decision="confirm_doubts", value=None, **BY)
    assert AD.confirm(bdir, [doubts[0]["doubt_id"]], by=BY["by"], dry_run=True)["recorded"] is False
    assert _digest(bdir) == before


def test_a_confirm_needs_a_name_and_a_stale_id_is_refused(bdir):  # noqa: F811
    d4, doubts = _doubted(bdir); before = _digest(bdir)
    with pytest.raises(M.MutationRefused) as exc:
        AD.confirm(bdir, [doubts[0]["doubt_id"]], by="  ")
    assert exc.value.code == 2 and _digest(bdir) == before
    # the answer changed since the list was read: its old doubts are no longer there to confirm
    M.decide(bdir, target_ids=[d4], decision="correct", value="2100-04-01T00:00:00Z", **BY); before = _digest(bdir)
    with pytest.raises(M.MutationRefused) as exc:
        AD.confirm(bdir, [d["doubt_id"] for d in doubts], by=BY["by"])
    assert exc.value.code == 6 and _digest(bdir) == before


def test_the_cli_lists_and_confirms_several_ids(bdir, capsys):  # noqa: F811
    _, doubts = _doubted(bdir)
    assert cli.main(["bundle", "doubts", str(bdir)]) == 0
    listed = json.loads(capsys.readouterr().out)
    assert {d["doubt_id"] for d in listed["open"]} == {d["doubt_id"] for d in doubts}
    argv = ["bundle", "doubts", str(bdir), *sum((["--confirm", d["doubt_id"]] for d in doubts), [])]
    assert cli.main(argv) == 2                                            # --confirm needs --by
    assert cli.main([*argv, "--by", BY["by"]]) == 0 and json.loads(capsys.readouterr().out)["recorded"]
    assert cli.main(["bundle", "doubts", str(bdir), "--by", BY["by"]]) == cli.EXIT_USAGE
    listed = AD.listing(bdir)
    assert listed["open"] == [] and {d["confirmed_by"] for d in listed["confirmed"]} == {BY["by"]}
    assert listed["statement"] == "Nothing is worth a check now. 1 answer checked earlier: the scientist said it stands."
    assert all(d["decision_id"] and d["confirmed_utc"] for d in listed["confirmed"])


def test_the_listing_records_the_parser_values_it_shows(bdir):  # noqa: F811
    _, doubts = _doubted(bdir); before = _digest(bdir)
    listed = AD.listing(bdir)
    quoted = {e["candidate_id"] for d in listed["open"] for e in d["evidence"] if e.get("candidate_id")}
    assert quoted and _digest(bdir) == before                         # a read never writes bundle.json
    shown = {e["target"]["id"] for e in M.pending_exposures(bdir) if e["command"] == "bundle doubts"}
    assert quoted <= shown and "doubt-" not in listed["statement"]


def _cli_in_a_subprocess(*argv, timeout=120):
    """The CLI run in its own process, so a lock taken twice (``M.locked`` is not re-entrant) times out the test
    instead of hanging the suite."""
    code = "import sys; from isaac_api.local_import import cli; sys.exit(cli.main(sys.argv[1:]))"
    env = {**os.environ, "PYTHONPATH": os.pathsep.join(p for p in sys.path if p)}
    return subprocess.run([sys.executable, "-c", code, *argv], capture_output=True, text=True, timeout=timeout, env=env)


def test_the_listing_and_the_confirm_never_take_the_lock_twice(bdir):  # noqa: F811
    _, doubts = _doubted(bdir)
    listed = _cli_in_a_subprocess("bundle", "doubts", str(bdir))
    assert listed.returncode == 0, listed.stderr
    assert {d["doubt_id"] for d in json.loads(listed.stdout)["open"]} == {d["doubt_id"] for d in doubts}
    confirmed = _cli_in_a_subprocess("bundle", "doubts", str(bdir), *sum((["--confirm", d["doubt_id"]] for d in doubts),
                                                                         []), "--by", BY["by"])
    assert confirmed.returncode == 0, confirmed.stderr
    assert json.loads(confirmed.stdout)["recorded"]


@pytest.mark.parametrize("formula", ["IrO2", "Ir" + "O2" * 199])
def test_a_short_and_a_long_answer_can_each_be_confirmed(bdir, formula):  # noqa: F811
    """F2: a value key past the validator's 300 characters is stood for by its hash, so the yes can be recorded."""
    gid = _with_group(bdir); m = _miss(M.load(bdir), "sample.material.formula", "run-001")["value_id"]
    M.decide(bdir, target_ids=[gid], decision="set_absorber", value=None, element="Ru", edge="K", **BY)
    out = M.decide(bdir, target_ids=[m], decision="correct", value=formula, **BY)
    [d] = [d for d in out["doubts"] if d["kind"] == "absorber_not_in_formula"]
    assert AD.confirm(bdir, [d["doubt_id"]], by=BY["by"])["recorded"]
    saved = M.load(bdir)
    assert B.validate_bundle(saved) == [] and all(len(x["value_key"]) <= 300 for x in saved["scientist_decisions"][-1]["value"])
    assert d["doubt_id"] not in {x.doubt_id for x in AD.current_doubts(saved)["open"]}
    assert AD.value_key("sample.material.name", "x" * 400).startswith("sha256:")
    assert len(AD.value_key("sample.material.name", "x" * 400)) == len("sha256:") + 32
    assert AD.value_key("sample.material.name", "x" * 300) == "x" * 300


def test_an_older_bundle_reads_with_no_confirmations_and_upgrades_on_its_next_write(bdir):  # noqa: F811
    _, doubts = _doubted(bdir)
    raw = json.loads((bdir / "bundle.json").read_text()); raw["format_version"] = "1.28.0"
    (bdir / "bundle.json").write_text(json.dumps(raw))
    old = M.load(bdir)
    assert old["format_version"] == "1.28.0" and AD.confirmations(old) == {}
    assert len(AD.current_doubts(old)["open"]) == 2
    assert AD.confirm(bdir, [d["doubt_id"] for d in doubts], by=BY["by"])["recorded"]
    saved = M.load(bdir)
    assert saved["format_version"] == "1.29.0" and B.validate_bundle(saved) == []
    assert any("1.29.0: confirm_doubts" in (u.get("note") or json.dumps(u)) for u in saved.get("format_upgrades") or ())


def test_a_malformed_confirmation_is_refused_by_the_validator():
    d = {"decision_id": "d-00001", "decision": "confirm_doubts", "target": {"kind": "experiment", "id": "experiment"},
         "value": [{"kind": "not_a_kind", "target": {"kind": "candidate", "id": "c1"}, "value": 1, "value_key": "1"}]}
    assert B.doubt_confirmation_errors(d) and B.doubt_confirmation_errors({**d, "value": []})
    assert B.doubt_confirmation_errors({**d, "target": {"kind": "candidate", "id": "c1"}})
    good = {**d, "value": [{"kind": "contradicts_files", "target": {"kind": "candidate", "id": "c1"}, "value": 1,
                            "value_key": "1.0"}]}
    assert B.doubt_confirmation_errors(good) == []
    assert B.doubt_confirmation_errors({**good, "value": [{**good["value"][0], "value_key": "x" * 301}]})
    assert B.doubt_confirmation_errors({**good, "value": [{**good["value"][0], "extra": 1}]})
    assert B.doubt_confirmation_errors({**good, "value": good["value"] * (B.MAX_DOUBTS_CONFIRMED + 1)})
    assert B.doubt_confirmation_errors({"decision_id": "d-2", "decision": "correct", "value": 3}) == []


# --- the skill's rule, the contract note and DEC-109 (Task 8) --------------------------------------------------------

SKILL = REPO_ROOT / ".claude" / "skills" / "isaac-historical-import"


def test_the_skill_says_read_once_confirm_on_yes_never_argue():
    ref = (SKILL / "reference" / "questions-and-decisions.md").read_text(encoding="utf-8")
    sec = ref[ref.index("## Answers worth a check"):]
    for words in ("once", "is that right?", "--confirm", "--by", "never argue", "never call it an error",
                  "are these right?", "new value"):
        assert words in sec, words
    skill = (SKILL / "SKILL.md").read_text(encoding="utf-8")
    assert len(skill.splitlines()) <= 250 and "worth a check" in skill
    contract = (REPO_ROOT / "docs/local-import-bundle-contract.md").read_text(encoding="utf-8")
    assert "What 1.29.0 added" in contract and "DEC-109" in contract
    dec = (REPO_ROOT / "docs/superpowers/plans/ISAAC_PRODUCT_DECISIONS.md").read_text(encoding="utf-8")
    assert "### DEC-109" in dec and "i agree w the warn and dont block" in dec and "Save it, flag it" in dec


def test_the_skill_confirms_a_long_list_in_chunks_one_yes_can_record():
    # final review M-6: confirm refuses more than MAX_DOUBTS_CONFIRMED new ids at once (code 5); the skill says to
    # send them in chunks of at most that many, all on the one yes
    ref = (SKILL / "reference" / "questions-and-decisions.md").read_text(encoding="utf-8")
    sec = ref[ref.index("## Answers worth a check"):]
    assert f"at most {B.MAX_DOUBTS_CONFIRMED} ids" in sec and "code 5" in sec and "chunks" in sec


def test_a_bundle_with_nothing_worth_a_check_says_so_plainly(bdir):  # noqa: F811
    listed = AD.listing(bdir)
    assert listed == {"open": [], "confirmed": [], "statement": "Nothing is worth a check now."}


# --- the review, the review page and the final check show them and never refuse (Task 7) ----------------------------

import shutil  # noqa: E402

import test_local_import_review_page as RPT  # noqa: E402

from isaac_api.local_import import records as R  # noqa: E402
from isaac_api.local_import import review as RV  # noqa: E402
from isaac_api.local_import import review_page as RP  # noqa: E402


def _clean_with_a_formula_doubt(pristine_bundle, tmp_path):  # noqa: F811
    """CLEAN_RUN's group made clean, its absorber answered Ru K and CLEAN_RUN's formula answered IrO2: one doubt."""
    bdir = tmp_path / "b"; shutil.copytree(pristine_bundle, bdir)  # noqa: F811
    assert cli.main(["bundle", "group", str(bdir)]) == 0
    gid = RPT._make_clean(bdir)
    M.decide(bdir, target_ids=[gid], decision="set_absorber", value=None, element="Ru", edge="K", **BY)
    m = _miss(M.load(bdir), "sample.material.formula", RPT.CLEAN_RUN)["value_id"]
    M.decide(bdir, target_ids=[m], decision="correct", value="IrO2", **BY)
    R.build_records(bdir)
    return bdir, gid, m


def test_the_review_and_the_page_show_open_then_confirmed(pristine_bundle, tmp_path):  # noqa: F811
    bdir, gid, m = _clean_with_a_formula_doubt(pristine_bundle, tmp_path)
    out = RV.review(bdir)
    [d] = [x for x in out["doubts"]["open"] if x["kind"] == "absorber_not_in_formula"]
    assert d["target"] == {"kind": "missing_value", "id": m} and out["doubts"]["confirmed"] == []
    assert AD.OPEN_PREFIX + d["statement"] in RV.render(out)
    data = RP.page_data(bdir)
    rec = next(r for r in data["records"] if r["group_id"] == gid)
    row = next(r for r in rec["rows"] if r["path"] == "sample.material.formula")
    assert row["doubt"] == {"open": True, "text": AD.OPEN_PREFIX + d["statement"]}
    assert (row["colour"], row["label"]) == (B.COLOUR_GREEN, "answer")        # a doubt changes no colour
    # adapted to the concise page (PR #372): ONE "Left for you" item lists the open ones, with a sentence to say
    [item] = [x for x in data["decisions"] if x["kind"] == "doubts"]
    assert item["notes"] == [AD.OPEN_PREFIX + d["statement"]] and item["say"] and rec["title"]["label"] in item["measurements"]
    assert data["doubts"]["open"] == 1 and data["doubts"]["confirmed"] == 0
    text = RP.visible_text(RP.render_page(data))
    assert "1 answer of yours is worth a check" in text and "doubt" not in text.lower()
    AD.confirm(bdir, [d["doubt_id"]], by=BY["by"])
    out = RV.review(bdir)
    [c] = [x for x in out["doubts"]["confirmed"] if x["doubt_id"] == d["doubt_id"]]
    assert c["confirmed_by"] == BY["by"] and d["doubt_id"] not in {x["doubt_id"] for x in out["doubts"]["open"]}
    assert AD.CONFIRMED_PREFIX + d["statement"] in RV.render(out)
    data = RP.page_data(bdir)
    text = RP.visible_text(RP.render_page(data))
    assert AD.CONFIRMED_PREFIX in text and "worth a check" not in " ".join(
        x["title"] for x in data["decisions"])                                 # no longer left for you
    M.decide(bdir, target_ids=[m], decision="correct", value="RuO2", **BY)   # a corrected linked answer
    left = RV.review(bdir).get("doubts") or {}
    assert not any(x["kind"] == "absorber_not_in_formula" for x in [*left.get("open", []), *left.get("confirmed", [])])


def test_the_final_check_names_open_doubts_and_keeps_its_digest(bdir, tmp_path):  # noqa: F811
    assert cli.main(["bundle", "group", str(bdir)]) == 0   # the answer's run is in a group that becomes a record
    _, doubts = _doubted(bdir); records = tmp_path / "records"; records.mkdir()
    plain, with_bundle = RV.final_check(records), RV.final_check(records, bdir)
    assert plain["digest"] == with_bundle["digest"] and "open_doubts" not in plain
    assert len(with_bundle["open_doubts"]) == 2 and "still worth a check" in with_bundle["statement"]
    # F4: each open answer is NAMED (its statement), not only counted; one answer with two doubts is one answer
    assert "1 of your answers is still worth a check" in with_bundle["statement"]
    for d in doubts:
        assert d["statement"] in with_bundle["statement"]
    assert "doubt-" not in with_bundle["statement"] and "doubt" not in with_bundle["statement"].lower()
    asked = RV.final_check_question({**with_bundle, "values": 1, "guesses": 1, "deductions": 0})
    assert "still worth a check" in asked and "doubt" not in asked
    # never refuses: with nothing yellow, the check still says them and the upload goes on
    assert RV.render_final_check(with_bundle, records_dir=str(records)) == with_bundle["statement"]


def test_the_upload_never_stops_on_an_answer_worth_a_check(bdir, tmp_path, capsys):  # noqa: F811
    assert cli.main(["bundle", "group", str(bdir)]) == 0
    _doubted(bdir); records = tmp_path / "records"; records.mkdir(); capsys.readouterr()
    code = cli.main(["bundle", "upload", str(records), "--dry-run", "--bundle", str(bdir)])
    out = json.loads(capsys.readouterr().out)
    assert code == 0 and "still worth a check" in out["final_check"]["statement"]


def test_one_answer_for_many_runs_is_one_item_naming_the_runs(bdir):  # noqa: F811
    gid = _with_group(bdir, runs=("run-001", "run-002"))
    b = M.load(bdir); ms = [_miss(b, "sample.material.formula", r)["value_id"] for r in ("run-001", "run-002")]
    M.decide(bdir, target_ids=[gid], decision="set_absorber", value=None, element="Ru", edge="K", **BY)
    M.decide(bdir, target_ids=ms, decision="correct", value="IrO2", **BY)   # ONE answer, given for two runs
    block = AD.review_block(M.load(bdir))
    assert len([d for d in block["open"] if d["kind"] == "absorber_not_in_formula"]) == 2   # one per run, for the ids
    # two answers: the formula (one answer for two runs, said as ONE line naming them) and the absorber (its edge was
    # not scanned over: one more line)
    assert block["answers"] == 2 and len(block["lines"]) == 2
    [runs_line] = [x for x in block["lines"] if x.startswith("2 runs (")]
    assert "01_01_ZZ1" in runs_line and "02_01_ZZ1" in runs_line and "the material 'IrO2' has no Ru" in runs_line
    formula_only = [d for d in block["open"] if d["kind"] == "absorber_not_in_formula"]
    assert AD._answers(formula_only) == 1 and len(AD.said_lines(formula_only)) == 1
    page = RP.page_data(bdir)
    [item] = [x for x in page["decisions"] if x["kind"] == "doubts"]
    assert item["title"] == "2 answers of yours are worth a check" and len(item["notes"]) == 2
    assert AD.OPEN_PREFIX + runs_line in item["notes"]
    assert RV.doubts_said(formula_only) == f"1 of your answers is still worth a check ({runs_line})."


def test_an_absorber_doubt_with_no_row_is_the_records_own_note():
    rec = {"group_id": "rg-x", "rows": [], "title": {"label": "ZZ_1", "sample": "ZZ1", "conditions": []},
           "measurements": 1, "needs": [], "doubts": [{"open": True, "text": "Worth a check: ZZ edge"}]}
    page = RP.render_page({"records": [rec], "decisions": None, "beamtime": "SYN", "built": True})
    text = RP.visible_text(page)
    assert '<ul class="plain doubts"><li class="doubt open">Worth a check: ZZ edge</li></ul>' in page
    assert "1 answer of yours is worth a check" in text and "an answer worth a check" in text


from test_local_import_fill_first import _add_group, _reject_local_starts  # noqa: E402
from test_local_import_fill_readings import _answer_the_required, imported, src, ungrouped  # noqa: E402,F401
from test_local_import_guesses import _answer_scale, _portal  # noqa: E402
from tests_support_records import fake_upstream_env  # noqa: E402,F401  (no portal validator in CI: the pinned clone's stand-in)


def test_doubts_never_reach_the_records_or_their_sidecars(ungrouped, tmp_path, fake_upstream_env):  # noqa: F811
    """Settled 8: an answer worth a check, open or confirmed, is local review information: no word of it reaches a
    draft, an exported record, its evidence file or the export index."""
    bdir = ungrouped  # noqa: F811
    _add_group(bdir); _answer_the_required(bdir); _reject_local_starts(bdir, "run-001"); _answer_scale(bdir, "run-001")
    M.decide(bdir, target_ids=["g1"], decision="set_absorber", value=None, element="Ru", edge="K", **BY)
    m = _miss(M.load(bdir), "sample.material.formula", "run-001")["value_id"]
    M.decide(bdir, target_ids=[m], decision="correct", value="IrO2", **BY)
    block = AD.review_block(M.load(bdir))
    assert block and any(d["kind"] == "absorber_not_in_formula" for d in block["open"])
    R.build_records(bdir)
    first = R.export_records(bdir, tmp_path / "records", run_portal=_portal)
    assert first["exported"] and not first["refused"], first["refused"]
    AD.confirm(bdir, [d["doubt_id"] for d in block["open"]], by=BY["by"])
    R.build_records(bdir)
    second = R.export_records(bdir, tmp_path / "records2", run_portal=_portal)
    assert second["exported"] and not second["refused"], second["refused"]
    words = [*(d["statement"] for d in block["open"]), *(d["doubt_id"] for d in block["open"]),
             AD.OPEN_PREFIX.strip(), AD.CONFIRMED_PREFIX.strip(), "worth a check", "doubt", B.CONFIRM_DOUBTS_DECISION]
    folders = (tmp_path / "records", tmp_path / "records2", bdir / R.DRAFTS_DIR)
    for folder in folders:   # Minor 6: each folder scanned holds files, so the scan below is not over nothing
        assert any(p.is_file() for p in folder.rglob("*")), folder.name
    assert all(any(folder.glob("*.evidence.json")) for folder in folders[:2])
    files = [p for d in folders for p in d.rglob("*") if p.is_file()]
    assert sum(p.name.endswith(".evidence.json") for p in files) == 2 and any(p.suffix == ".json" for p in files)
    for p in files:
        text = p.read_text(encoding="utf-8", errors="replace")
        for w in words:
            assert w not in text, (p.name, w)


# --- fix round 1: a check that fails anywhere never breaks the review, the page or the upload (I-1); every open answer
# is named in the final check (I-2) -----------------------------------------------------------------------------------


@pytest.mark.parametrize("broken", ["said_lines", "groups_of", "_answers", "quoted_candidates"])
def test_a_failing_doubt_step_never_breaks_the_page(pristine_bundle, tmp_path, monkeypatch, broken):  # noqa: F811
    bdir, gid, _ = _clean_with_a_formula_doubt(pristine_bundle, tmp_path)

    def boom(*a, **k):
        raise RuntimeError("synthetic failure inside the doubts")

    monkeypatch.setattr(AD, broken, boom)
    data = RP.page_data(bdir)
    assert data["doubts"] == {"open": 0, "confirmed": 0, "lines": []}
    rec = next(r for r in data["records"] if r["group_id"] == gid)
    assert not any(r.get("doubt") for r in rec["rows"]) and not rec.get("doubts")   # no half-placed notes
    assert not any(d["kind"] == "doubts" for d in data["decisions"])
    assert "<h2" in RP.render_page(data)


@pytest.mark.parametrize("broken", ["said_lines", "_answers", "confirmed_json", "current_doubts"])
def test_a_failing_doubt_step_never_breaks_the_review(pristine_bundle, tmp_path, monkeypatch, broken):  # noqa: F811
    bdir, _, _ = _clean_with_a_formula_doubt(pristine_bundle, tmp_path)
    AD.confirm(bdir, [d["doubt_id"] for d in AD.review_block(M.load(bdir))["open"]][:1], by=BY["by"])

    def boom(*a, **k):
        raise RuntimeError("synthetic failure inside the doubts")

    monkeypatch.setattr(AD, broken, boom)
    out = RV.review(bdir)
    assert "doubts" not in out and out["records"] and "Next:" in RV.render(out)
    # a block that cannot be said is left out of the text, the listing still printed
    assert "Next:" in RV.render({**out, "doubts": {"open": [{"x": 1}], "lines": []}})


@pytest.mark.parametrize("broken", ["said_lines", "_answers", "current_doubts", "open_sentence"])
def test_a_failing_doubt_step_never_stops_the_upload(bdir, tmp_path, capsys, monkeypatch, broken):  # noqa: F811
    assert cli.main(["bundle", "group", str(bdir)]) == 0
    _doubted(bdir); records = tmp_path / "records"; records.mkdir()

    def boom(*a, **k):
        raise RuntimeError("synthetic failure inside the doubts")

    monkeypatch.setattr(AD, broken, boom)
    capsys.readouterr()
    assert cli.main(["bundle", "upload", str(records), "--dry-run", "--bundle", str(bdir)]) == 0
    assert "still worth a check" not in json.loads(capsys.readouterr().out)["final_check"]["statement"]
    check = RV.final_check(records, bdir)
    assert "open_doubts" not in check or check["open_doubts"] == []
    assert RV.final_check_question({**check, "values": 1, "guesses": 1, "deductions": 0, "open_doubts": [{}]})


def test_the_final_check_names_every_open_answer_with_no_cap(bdir):  # noqa: F811
    doubts = [{"kind": "contradicts_files", "target": {"kind": "candidate", "id": f"c{i}"},
               "statement": f"SYN answer {i} reads otherwise"} for i in range(8)]
    said = RV.doubts_said(doubts)
    assert said.startswith("8 of your answers are still worth a check (") and "more" not in said
    assert all(f"SYN answer {i} reads otherwise" in said for i in range(8))
    assert ": SYN" not in said and said.count(":") == 0   # no double colon after the count


def test_a_confirmed_answer_reads_plainly_as_the_scientists_own_word():
    assert AD.CONFIRMED_PREFIX == "You said this one stands: "


def test_a_label_answers_contradiction_is_said_once_on_each_bulk_path(bdir, tmp_path, capsys):  # noqa: F811
    # final review I-3: a label answer's own sentence ("Recorded as you gave it. It contradicts the files: ...") is
    # stripped from its row like any other doubt sentence: the bulk path's one list says it, the row never again
    from isaac_api.local_import import labels as L

    assert cli.main(["bundle", "group", str(bdir)]) == 0
    q = next(q for q in L.label_questions(M.load(bdir)) if q["label"] == "filter" and q["proposals"])
    plan = {"call": "question", "question_id": q["question_id"], "decision": "correct", "value": "filter20",
            "note": "SYN"}
    rows = [W._outcome(dict(plan), bdir, by=BY["by"], orcid=None, dry_run=True),
            QSI._outcome(dict(plan), bdir, by=BY["by"], note="SYN", dry_run=True)]
    for row in rows:
        assert row["doubts"] and {d["kind"] for d in row["doubts"]} == {"contradicts_files"}
        assert "contradicts the files" not in row["statement"] and "as you gave it" not in row["statement"]
        assert not any(d["statement"] in row["statement"] for d in row["doubts"])
    (tmp_path / "answers.json").write_text(json.dumps([{"question": q["question_id"], "value": "filter20"}]))
    capsys.readouterr()
    assert cli.main(["bundle", "decide", str(bdir), "--answers", str(tmp_path / "answers.json"),
                     "--decision", "correct", "--by", BY["by"]]) == 0
    out = json.loads(capsys.readouterr().out)
    [done] = out["results"]
    assert done["result"]["doubts"] and "contradicts the files" not in done["result"]["statement"]
    said = " ".join([out["statement"], done["result"]["statement"]])
    first = done["result"]["doubts"][0]["statement"]
    assert said.count(first) == 1 and out["statement"].count("worth a check") == 1


def test_an_answer_no_record_will_carry_is_left_out_of_the_final_check_and_the_page(bdir, tmp_path):  # noqa: F811
    # final review M-4: a doubt whose runs are in no live record group concerns no record that will be sent, so the
    # final check and the page's "Left for you" item do not name or count it; the chat review and the listing do
    gid = _with_group(bdir, runs=("run-002",))
    b = M.load(bdir)
    for run in ("run-001", "run-002"):
        M.decide(bdir, target_ids=[_start(b, run, local=True)["candidate_id"]], decision="correct",
                 value="2100-03-05T00:00:00Z", **BY)
    b = M.load(bdir)
    listed = AD.current_doubts(b)["open"]
    assert {d.run_ids for d in listed} == {("run-001",), ("run-002",)}          # the listing keeps both
    records = tmp_path / "records"; records.mkdir()
    check = RV.final_check(records, bdir)
    assert check["open_doubts"] and {tuple(d["run_ids"]) for d in check["open_doubts"]} == {("run-002",)}
    unsent = [d.statement for d in listed if d.run_ids == ("run-001",) and d.kind == "contradicts_files"]
    sent = [d.statement for d in listed if d.run_ids == ("run-002",) and d.kind == "contradicts_files"]
    assert unsent and sent and sent[0] in check["statement"] and unsent[0] not in check["statement"]
    page = RP.attach_doubts(b, [{"group_id": gid, "rows": [], "title": {}}])
    assert page["open"] == 1 and any(sent[0] in x for x in page["lines"])
    assert not any(unsent[0] in x for x in page["lines"])
    block = AD.review_block(b)                                                   # the chat review shows all
    assert {tuple(d["run_ids"]) for d in block["open"]} == {("run-001",), ("run-002",)}
