"""Answer memory 1.1.0 (DEC-108, the owner's direction of 29 Nov 2026): ON BY DEFAULT, with an off switch that sticks,
and earlier beamtimes carried over automatically.

Pinned:
* No file (a fresh computer) means ON: ``status`` says ``enabled: true, default: true, file_exists: false``; the first
  answer written creates the file (``0600``, folder ``0700``) with ``enabled_basis: "default"`` and remembers it; a
  second beamtime then FILLS yellow from it with no ``on`` ever run.
* ``off`` with no file writes an OFF memory; nothing is remembered after it. Off then on: nothing decided while it
  was off is ever learned automatically.
* BACKFILL: the first write to a bundle the memory has never seen also remembers that bundle's existing person
  answers; a seen bundle is never backfilled again. ``forget --beamtime`` keeps the bundle seen, so a later write does
  not re-learn the old answers (only the new decision); ``forget --entry`` tombstones the entry id (no backfill ever
  re-adds it; a new decision or an explicit ``learn`` does).
* A dry run or a preview writes nothing and marks nothing seen; a read (``isaac import``, ``bundle questions``) never
  creates the file.
* A 1.0.0 file is read as it is, its entries' bundles count as seen, its ``enabled`` value is respected.
* ``forget --all`` on an unreadable file leaves a readable OFF memory.
* Under pytest without ``ISAAC_ANSWER_MEMORY`` nothing is read or written.
* Review fixes: the one-time notice is kept by ``answer-memory told --by`` (``notice_given``), not by whether a file
  exists; ``forget`` with no file still keeps what was forgotten; folder names are kept hashed in ``seen_bundles`` and
  ``forgotten_beamtimes``; a value corrected while the memory was off withdraws the remembered one; a 1.0.0 file holds
  back a never-seen bundle's old answers; another major format version is refused untouched; the self-test keeps its
  synthetic answers in its own memory.

SYNTHETIC data only: the committed multi-operator corpus (year 2100, samples ZZ1..ZZ3) imported under fake folder names
that write a fake PI ("Quillfeather"); the scientist is "SYN Quillfeather".
"""

from __future__ import annotations

import contextlib
import io
import json
import shutil
import stat
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from isaac_api import local_bundles as LB
from isaac_api.app import create_app
from isaac_api.local_import import answer_memory as AM
from isaac_api.local_import import bundle as B
from isaac_api.local_import import cli
from isaac_api.local_import import mutations as M

sys.path.insert(0, str(Path(__file__).resolve().parent))
from tests_support_records import SEMANTICS  # noqa: E402

FOLDER_A = "SYN_BL00_2100-01_Quillfeather_memon"
FOLDER_B = "SYN_BL00_2100-02_Quillfeather_memnext"
WHO = "SYN Quillfeather"
BY = dict(by=WHO, orcid=None)
FORM = "sample.sample_form"
GROUP = "attribution.produced_by.group"
ORG = "attribution.produced_by.organization"
GROUP_NAME = "Firstname Quillfeather group"


@pytest.fixture(scope="module", autouse=True)
def _module_switches():
    """As ``test_local_import_carry_over``: the file-name deductions off, no portal validator installed, and the
    memory not configured while the module's bundles are built."""
    from tests_support_records import without_name_deductions

    with pytest.MonkeyPatch.context() as mp, without_name_deductions():
        d = Path(__import__("tempfile").mkdtemp(prefix="amon-novalidator-"))
        mp.setenv("ISAAC_PORTAL_VALIDATOR_DIR", str(d))
        mp.setenv("ISAAC_PORTAL_VALIDATOR_PYTHON", str(d / "python"))
        mp.delenv(AM.MEMORY_ENV, raising=False)
        yield
        shutil.rmtree(d, ignore_errors=True)


def _import(tmp: Path, folder: str) -> Path:
    src = tmp / "src" / folder
    shutil.copytree(SEMANTICS, src)
    out = tmp / ("bundle-" + folder)
    with contextlib.redirect_stdout(io.StringIO()):
        assert cli.main(["import", str(src), "--out", str(out)]) == 0
    return out


@pytest.fixture(scope="module")
def grouped_a(tmp_path_factory) -> Path:
    out = _import(tmp_path_factory.mktemp("memon"), FOLDER_A)
    M.group(out)
    return out


@pytest.fixture()
def a(grouped_a, tmp_path) -> Path:
    return shutil.copytree(grouped_a, tmp_path / "work" / FOLDER_A)


@pytest.fixture()
def memory(tmp_path, monkeypatch) -> Path:
    path = tmp_path / "home" / ".isaac" / "answer-memory.json"
    monkeypatch.setenv(AM.MEMORY_ENV, str(path))
    return path


def _cli(argv):
    buf, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(err):
        code = cli.main([str(x) for x in argv])
    text = buf.getvalue()
    return code, (json.loads(text) if text.strip().startswith("{") else text + err.getvalue())


def _obj(b: dict, path: str, run_id: str | None) -> dict:
    got = [m for m in b["missing_values"] if m["target_field_path"] == path and m["run_id"] == run_id
           and not B.is_answer_slot(m)]
    if got:
        return got[0]
    return next(c for c in b["candidates"] if c["target_field_path"] == path and c["run_id"] == run_id)


def _tid(bdir: Path, path: str, run_id: str | None) -> str:
    o = _obj(M.load(bdir), path, run_id)
    return o.get("value_id") or o.get("candidate_id")


def _decide(bdir: Path, path: str, run_id: str | None, value: str) -> dict:
    """A write through ``bundle decide`` (the memory's write path: snapshot before, after_write after)."""
    code, out = _cli(["bundle", "decide", bdir, "--target", _tid(bdir, path, run_id), "--decision", "correct",
                      "--value", value, "--by", WHO])
    assert code == 0, out
    return out


def _decide_unhooked(bdir: Path, path: str, run_id: str | None, value: str) -> None:
    """A decision recorded with no memory involved (as a beamtime answered before the memory existed here)."""
    M.decide(bdir, target_ids=[_tid(bdir, path, run_id)], decision="correct", value=value, **BY)


def _stored(memory: Path) -> dict:
    return json.loads(memory.read_text(encoding="utf-8"))


def _values(memory: Path) -> set[tuple[str, str]]:
    return {(e["field"], e["value"]) for e in _stored(memory)["entries"]} if memory.exists() else set()


def _rule(o: dict) -> str | None:
    return (o.get("fill") or {}).get("rule_id")


# --- on by default ---------------------------------------------------------------------------------------------------

def test_no_file_means_on_by_default(memory):
    code, out = _cli(["answer-memory", "status"])
    assert code == 0, out
    assert out["enabled"] is True and out["default"] is True and out["file_exists"] is False
    assert out["enabled_basis"] == AM.BASIS_DEFAULT and "`isaac answer-memory off` stops it" in out["statement"]
    assert AM.is_enabled() and AM.memory_on() and not memory.exists() and not memory.parent.exists()


def test_the_first_answer_creates_the_file_with_basis_default_and_remembers_it(a, memory):
    out = _decide(a, GROUP, None, GROUP_NAME)["answer_memory"]
    assert out["remembered"] == 1 and out["memory_file_created"] is True and "on by default" in out["statement"]
    assert stat.S_IMODE(memory.stat().st_mode) == 0o600 and stat.S_IMODE(memory.parent.stat().st_mode) == 0o700
    data = _stored(memory)
    assert data["format_version"] == "1.1.0" and data["enabled"] is True and data["enabled_basis"] == "default"
    assert "enabled_by" not in data and _values(memory) == {(GROUP, GROUP_NAME)}
    assert [s["bundle_id"] for s in data["seen_bundles"]] == [M.load(a)["bundle_id"]]
    st = _cli(["answer-memory", "status"])[1]
    assert st["enabled"] is True and st["default"] is True and st["file_exists"] is True


def test_a_second_beamtime_fills_yellow_from_it_with_no_on_ever_run(a, memory, tmp_path):
    _decide(a, GROUP, None, GROUP_NAME)
    nxt = _import(tmp_path / "b", FOLDER_B)
    g = _obj(M.load(nxt), GROUP, None)
    assert g["value_state"] == B.STATE_FILLED and _rule(g) == B.FILL_EARLIER_ANSWER_RULE_ID
    assert g["fill"]["value"] == GROUP_NAME and B.is_yellow(g) and g["fill"]["carried_from"]["beamtime"] == FOLDER_A


# --- the off switch sticks ------------------------------------------------------------------------------------------

def test_off_with_no_file_writes_an_off_memory_and_nothing_is_remembered_after(a, memory, tmp_path):
    code, out = _cli(["answer-memory", "off"])
    assert code == 0 and out["enabled"] is False and out["default"] is False and memory.is_file()
    data = _stored(memory)
    assert data["enabled"] is False and data["enabled_basis"] == "scientist" and data["entries"] == []
    assert [p["on_utc"] for p in data["off_periods"]] == [None]
    assert "answer_memory" not in _decide(a, GROUP, None, GROUP_NAME)
    assert _values(memory) == set() and AM.snapshot(a) is None
    nxt = _import(tmp_path / "b", FOLDER_B)
    assert _rule(_obj(M.load(nxt), GROUP, None)) != B.FILL_EARLIER_ANSWER_RULE_ID  # nothing carried while off


def test_off_then_on_never_backfills_what_was_decided_while_off(a, memory):
    assert _cli(["answer-memory", "off"])[0] == 0
    _decide(a, GROUP, None, GROUP_NAME)  # while off, through the write path
    _decide_unhooked(a, ORG, None, "SYN University")  # while off, any other way
    assert _cli(["answer-memory", "on", "--by", WHO])[0] == 0
    data = _stored(memory)
    assert data["enabled_basis"] == "scientist" and data["enabled_by"] == WHO and data["off_periods"][0]["on_utc"]
    out = _decide(a, FORM, "run-001", "pellet")["answer_memory"]
    assert out["remembered"] == 1 and out["backfilled"] == 0 and out["held_back"] == 2
    assert _values(memory) == {(FORM, "pellet")}
    # the explicit `learn` is the scientist's yes, and takes them too
    assert _cli(["answer-memory", "learn", a, "--by", WHO])[0] == 0
    assert _values(memory) == {(FORM, "pellet"), (GROUP, GROUP_NAME), (ORG, "SYN University")}


# --- earlier beamtimes, automatically --------------------------------------------------------------------------------

def test_the_first_write_backfills_a_never_seen_bundles_existing_answers(a, memory):
    _decide_unhooked(a, GROUP, None, GROUP_NAME)  # answered last week, before the memory existed here
    _decide_unhooked(a, FORM, "run-001", "pellet")
    assert not memory.exists()
    out = _decide(a, FORM, "run-004", "powder")["answer_memory"]
    assert out["remembered"] == 1 and out["backfilled"] == 2 and "recorded here earlier" in out["statement"]
    assert _values(memory) == {(GROUP, GROUP_NAME), (FORM, "pellet"), (FORM, "powder")}


def test_a_seen_bundle_is_never_backfilled_again(a, memory):
    _decide(a, GROUP, None, GROUP_NAME)  # the memory sees the bundle
    _decide_unhooked(a, FORM, "run-001", "pellet")  # recorded with no memory involved, AFTER it was seen
    out = _decide(a, FORM, "run-004", "powder")["answer_memory"]
    assert out["backfilled"] == 0
    assert _values(memory) == {(GROUP, GROUP_NAME), (FORM, "powder")}


def test_forget_beamtime_then_a_write_does_not_relearn_the_old_answers(a, memory):
    _decide(a, GROUP, None, GROUP_NAME)
    _decide(a, FORM, "run-001", "pellet")
    assert _cli(["answer-memory", "forget", "--beamtime", FOLDER_A])[1]["entries"] == 0
    data = _stored(memory)
    assert M.load(a)["bundle_id"] in {s["bundle_id"] for s in data["seen_bundles"]}  # it stays seen
    assert data["forgotten_beamtimes"] == [AM.name_sha256(FOLDER_A)]  # kept HASHED, never the folder name
    assert all(set(x) == {"bundle_id", "beamtime_sha256", "first_seen_utc"} for x in data["seen_bundles"])
    assert "Quillfeather" not in json.dumps({k: data[k] for k in ("seen_bundles", "forgotten_beamtimes")})
    _decide(a, FORM, "run-004", "powder")
    assert _values(memory) == {(FORM, "powder")}  # only the new decision


def test_forget_entry_tombstones_it(a, memory):
    _decide(a, GROUP, None, GROUP_NAME)
    (entry,) = _stored(memory)["entries"]
    assert _cli(["answer-memory", "forget", "--entry", entry["entry_id"]])[1]["forgotten"] == 1
    assert _stored(memory)["forgotten_entry_ids"] == [entry["entry_id"]]
    _decide(a, FORM, "run-001", "pellet")
    assert _values(memory) == {(FORM, "pellet")}
    # even a backfill (forced here by losing the seen list) never re-adds a tombstoned entry
    data = _stored(memory)
    data["seen_bundles"] = []
    memory.write_text(json.dumps(data), encoding="utf-8")
    out = _decide(a, FORM, "run-004", "powder")["answer_memory"]
    assert (GROUP, GROUP_NAME) not in _values(memory) and out["backfilled"] == 0
    # the scientist's explicit `learn` brings it back, and clears the tombstone
    assert _cli(["answer-memory", "learn", a, "--by", WHO])[0] == 0
    assert (GROUP, GROUP_NAME) in _values(memory) and _stored(memory)["forgotten_entry_ids"] == []


# --- dry runs, previews and reads ------------------------------------------------------------------------------------

def test_a_dry_run_and_a_preview_write_nothing_and_mark_nothing_seen(a, memory, monkeypatch, tmp_path):
    _decide_unhooked(a, GROUP, None, GROUP_NAME)
    root = tmp_path / "served"
    root.mkdir()
    served = shutil.copytree(a, root / "alpha")
    monkeypatch.setenv(LB.LOCAL_BUNDLES_ENV, str(root))
    monkeypatch.setenv("ISAAC_UI_WORKSPACE", str(tmp_path / "ws"))
    monkeypatch.delenv("ISAAC_BASE_PATH", raising=False)
    LB._check_memo.clear()
    client = TestClient(create_app(), base_url="http://127.0.0.1:8000", client=("127.0.0.1", 50123),
                        headers={LB.LOCAL_HEADER: "1"})
    page = client.get("/api/local-bundles/alpha/questions").json()
    qid = next(q["question_id"] for q in page["questions"] if q.get("target_field_path") == FORM)
    r = client.post(f"/api/local-bundles/alpha/questions/{qid}/answer",
                    json={"decision": "correct", "value": "pellet", "by": WHO, "dry_run": True,
                          "expected_version": page["bundle"]["bundle_version"]})
    assert r.status_code == 200 and r.json()["dry_run"] is True and "answer_memory" not in r.json()
    assert not memory.exists()
    # a template preview (no --apply) writes nothing either
    xlsx = tmp_path / "SYN_template.xlsx"
    assert _cli(["bundle", "template", "export", served, "--out", xlsx])[0] == 0
    code, out = _cli(["bundle", "template", "import", served, xlsx, "--by", WHO, "--json"])
    assert code == 0 and out["applied"] is False and not memory.exists()
    # so the bundle is still unseen: its first real write backfills its earlier answer
    assert _decide(served, FORM, "run-001", "pellet")["answer_memory"]["backfilled"] == 1


def test_reads_never_create_the_file(a, memory, tmp_path):
    _decide_unhooked(a, GROUP, None, GROUP_NAME)
    _import(tmp_path / "b", FOLDER_B)
    code, _ = _cli(["bundle", "questions", a, "--limit", "50"])
    assert code == 0
    assert _cli(["answer-memory", "status"])[0] == 0 and _cli(["answer-memory", "list"])[0] == 0
    assert not memory.exists() and not memory.parent.exists()


# --- the earlier format, an unreadable file, and tests ---------------------------------------------------------------

def test_a_1_0_0_file_is_read_and_its_entries_bundles_count_as_seen(a, memory, tmp_path):
    _decide_unhooked(a, GROUP, None, GROUP_NAME)
    old = {"format": AM.FORMAT_ID, "format_version": "1.0.0", "enabled": True, "enabled_by": WHO,
           "enabled_utc": "2100-01-01T00:00:00Z", "entries": AM.entries_from_bundle(M.load(a)), "statement": "SYN"}
    memory.parent.mkdir(parents=True)
    memory.write_text(json.dumps(old), encoding="utf-8")
    raw = memory.read_bytes()
    st = _cli(["answer-memory", "status"])[1]
    assert st["enabled"] is True and st["default"] is False and st["entries"] == 1 and st["beamtimes_seen"] == 1
    assert memory.read_bytes() == raw  # read as it is
    _decide_unhooked(a, FORM, "run-001", "pellet")  # recorded under the old rules: never learned automatically
    assert _decide(a, FORM, "run-004", "powder")["answer_memory"]["backfilled"] == 0
    data = _stored(memory)
    assert data["format_version"] == "1.1.0" and data["upgraded_from"] == "1.0.0" and data["backfill_from_utc"]
    assert _values(memory) == {(GROUP, GROUP_NAME), (FORM, "powder")}
    # a 1.0.0 file that was turned off stays off
    memory.write_text(json.dumps({**old, "enabled": False, "disabled_utc": "2100-01-02T00:00:00Z"}), encoding="utf-8")
    assert _cli(["answer-memory", "status"])[1]["enabled"] is False
    assert "answer_memory" not in _decide(a, FORM, "run-007", "film")


def test_forget_all_on_an_unreadable_file_leaves_an_off_memory(a, memory):
    memory.parent.mkdir(parents=True)
    memory.write_text('{"format": "isaac.answer_memory", "entries": [', encoding="utf-8")
    code, out = _cli(["answer-memory", "forget", "--all"])
    assert code == 0 and out["replaced_unreadable_file"] is True and out["enabled"] is False
    assert "until you say so" in out["statement"]
    data = _stored(memory)
    assert data["enabled"] is False and data["entries"] == [] and data["backfill_from_utc"]
    _decide_unhooked(a, GROUP, None, GROUP_NAME)  # decided before the scientist says `on` again
    assert "answer_memory" not in _decide(a, ORG, None, "SYN University")
    assert _values(memory) == set()
    assert _cli(["answer-memory", "on", "--by", WHO])[0] == 0
    out = _decide(a, FORM, "run-001", "pellet")["answer_memory"]
    assert out["backfilled"] == 0 and _values(memory) == {(FORM, "pellet")}


def test_pytest_without_the_variable_touches_nothing(a, monkeypatch, tmp_path):
    monkeypatch.delenv(AM.MEMORY_ENV, raising=False)
    monkeypatch.setenv("HOME", str(tmp_path / "fake-home"))
    assert AM.memory_path() is None and not AM.is_enabled() and not AM.memory_on() and AM.snapshot(a) is None
    st = _cli(["answer-memory", "status"])[1]
    assert st["enabled"] is False and st["default"] is False and st["path"] is None
    assert "answer_memory" not in _decide(a, GROUP, None, GROUP_NAME)
    assert _cli(["answer-memory", "off"])[0] == 2
    assert not (tmp_path / "fake-home").exists()


# --- review fixes ----------------------------------------------------------------------------------------------------

ROOT = Path(__file__).resolve().parents[3]


def test_the_notice_is_kept_by_told_not_by_the_file(a, memory):
    assert _cli(["answer-memory", "status"])[1]["notice_given"] is False
    assert _cli(["answer-memory", "told", "--by", " "])[0] == 2 and not memory.exists()
    code, out = _cli(["answer-memory", "told", "--by", WHO])
    assert code == 0 and out["notice_given"] is True and out["enabled"] is True and out["default"] is True
    data = _stored(memory)
    assert data["notice_given_by"] == WHO and data["notice_given_utc"] and data["enabled_basis"] == "default"
    # a file some other write made does not stand for the notice...
    memory.unlink()
    _decide(a, GROUP, None, GROUP_NAME)
    st = _cli(["answer-memory", "status"])[1]
    assert st["file_exists"] is True and st["notice_given"] is False
    # ...and `told` never turns the memory on or off
    assert _cli(["answer-memory", "off"])[0] == 0
    assert _cli(["answer-memory", "told", "--by", WHO])[1]["enabled"] is False


def test_forget_with_no_file_keeps_what_was_forgotten(a, memory, tmp_path):
    _decide_unhooked(a, GROUP, None, GROUP_NAME)
    code, out = _cli(["answer-memory", "forget", "--beamtime", FOLDER_A])
    assert code == 0 and memory.is_file() and "kept as forgotten" in out["statement"]
    data = _stored(memory)
    assert data["enabled"] is True and data["enabled_basis"] == "default"
    assert data["forgotten_beamtimes"] == [AM.name_sha256(FOLDER_A)]
    out = _decide(a, FORM, "run-001", "pellet")["answer_memory"]
    assert out["backfilled"] == 0 and _values(memory) == {(FORM, "pellet")}  # the reviewer's probe: was backfilled 1
    # --entry with no file is kept as a tombstone; --all with no file holds back everything recorded before it
    memory.unlink()
    assert _cli(["answer-memory", "forget", "--entry", "am-000000000001"])[0] == 0
    assert _stored(memory)["forgotten_entry_ids"] == ["am-000000000001"]
    memory.unlink()
    b = _import(tmp_path / "b", FOLDER_B)
    _decide_unhooked(b, GROUP, None, GROUP_NAME)
    assert _cli(["answer-memory", "forget", "--all"])[0] == 0 and _stored(memory)["backfill_from_utc"]
    out = _decide(b, FORM, "run-001", "pellet")["answer_memory"]
    assert out["backfilled"] == 0 and out["held_back"] == 1 and "asked to forget" in out["statement"]


def test_a_1_0_0_file_holds_back_a_never_seen_bundles_old_answers(a, memory, tmp_path):
    b = _import(tmp_path / "b", FOLDER_B)
    M.group(b)
    assert M.load(b)["bundle_id"] != M.load(a)["bundle_id"]
    _decide_unhooked(a, ORG, None, "SYN University")
    _decide_unhooked(b, GROUP, None, GROUP_NAME)  # B: never seen by the 1.0.0 memory, answered under it
    memory.parent.mkdir(parents=True)
    memory.write_text(json.dumps({"format": AM.FORMAT_ID, "format_version": "1.0.0", "enabled": True, "enabled_by": WHO,
                                  "entries": AM.entries_from_bundle(M.load(a))}), encoding="utf-8")
    out = _decide(b, FORM, "run-001", "pellet")["answer_memory"]
    assert out["backfilled"] == 0 and out["held_back"] >= 1 and out["held_back_why"] == {AM.FLOOR_UPGRADE: 1}
    assert "upgraded" in out["statement"] and "while the memory was off" not in out["statement"]
    assert (GROUP, GROUP_NAME) not in _values(memory) and (FORM, "pellet") in _values(memory)


def test_a_value_corrected_while_off_withdraws_the_remembered_one(a, memory, tmp_path):
    _decide(a, GROUP, None, GROUP_NAME)
    assert _cli(["answer-memory", "off"])[0] == 0
    _decide(a, GROUP, None, "Other Quillfeather group")  # corrected while off: not remembered
    assert _cli(["answer-memory", "on", "--by", WHO])[0] == 0
    assert (GROUP, GROUP_NAME) in _values(memory)  # nothing written to the memory while off
    out = _decide(a, FORM, "run-001", "pellet")["answer_memory"]  # any write to the bundle
    assert out["withdrawn"] == 1 and (GROUP, GROUP_NAME) not in _values(memory)
    assert (GROUP, "Other Quillfeather group") not in _values(memory)  # recorded while off: never learned
    nxt = _import(tmp_path / "b", FOLDER_B)
    assert _rule(_obj(M.load(nxt), GROUP, None)) != B.FILL_EARLIER_ANSWER_RULE_ID  # the stale value fills nothing


def test_another_major_format_is_refused_and_left_as_it_is(a, memory):
    memory.parent.mkdir(parents=True)
    memory.write_text(json.dumps({"format": AM.FORMAT_ID, "format_version": "2.0.0", "enabled": True, "entries": []}),
                      encoding="utf-8")
    raw = memory.read_bytes()
    code, out = _cli(["answer-memory", "status"])
    assert code == 2 and "cannot read" in out
    assert "answer_memory" not in _decide(a, GROUP, None, GROUP_NAME)  # unreadable here: off, nothing written
    assert _cli(["answer-memory", "off"])[0] == 2 and _cli(["answer-memory", "forget", "--all"])[0] == 2
    assert memory.read_bytes() == raw


def test_the_self_test_keeps_its_synthetic_answers_out_of_the_scientists_memory():
    text = (ROOT / "scripts" / "isaac_selftest.sh").read_text(encoding="utf-8")
    assert 'export ISAAC_ANSWER_MEMORY="$WORK/answer-memory.json"' in text
    assert text.index("export ISAAC_ANSWER_MEMORY=") < text.index('bundle decide "$BUNDLE"')  # before any decision
    assert 'REAL_AM="${ISAAC_ANSWER_MEMORY:-$HOME/.isaac/answer-memory.json}"' in text
    assert text.index("REAL_AM_BEFORE=") < text.index("export ISAAC_ANSWER_MEMORY=")
    assert 'report PASS "answer memory left alone"' in text and 'report FAIL "answer memory left alone"' in text
