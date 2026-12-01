"""Answers worth a check, on every write path: the answer is saved as given and its doubts are said with the reply;
a dry run or preview says them and stores nothing; several answers at once give ONE list. SYNTHETIC fixtures only: the
committed multi-operator corpus, every name, number and instant invented.
"""

from __future__ import annotations

import hashlib
import json

import pytest

from tests_support_records import BY, pristine_bundle  # noqa: F401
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
    assert _digest(bdir) == before and preview["doubts"]["total"] == card["applies_to"]["count"]   # one per run
    assert {d["kind"] for d in preview["doubts"]["items"]} == {"absorber_not_in_formula"}
    assert "are worth a check (each would be recorded as given)" in preview["statement"]
    assert all(d["where"] == card["title"] for d in preview["doubts"]["items"])
    assert preview["statement"].count("worth a check") == 1
    text = QSI.render_report(preview)
    assert text.count("Worth a check:") == 1
    applied = QSI.import_answers(bdir, answers, site_data=site_data, apply=True)
    assert applied["counts"]["recorded"] == 1 and "(each recorded as given)" in applied["doubts"]["statement"]
