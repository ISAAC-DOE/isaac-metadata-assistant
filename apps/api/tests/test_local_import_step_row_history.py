"""1.32.0 (loop 3 of the 2 Dec 2026 audit): a cycling history the run's OWN logbook step row words
(``isaac.fill.condition_label_by_step_row.v1``, yellow). SYNTHETIC fixtures only: every name, number and value is
invented (the multi-operator corpus, folder ``SYN_ZZ_...``, with an invented ``Sample 9 ZZ9`` section appended).

Measured on a real beamtime: runs named ``after1stCycling_..._step05`` / ``after2ndCycling_..._step07`` whose sample's
logbook section has one Step row per step (File Number empty) saying "(after 1200mV cycling)" / "(after 1500mV
cycling)". The stage word says which cycling only by its order; the row says what it was. Where one row of the run's own
sample section names the step its file name carries and states the cycling once with a unit on the token's side, the
history is worded from that row, yellow, the row quoted as its witness. Anything less certain is unchanged.
"""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

import pytest

from isaac_api.local_import import bundle as B
from isaac_api.local_import import cli
from isaac_api.local_import import labels as L
from isaac_api.local_import import mutations as M

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_local_import_condition_labels as T  # noqa: E402

RULE = B.FILL_CONDITION_LABEL_STEP_ROW_RULE_ID
NOTES = "2099 SYNTHETIC semantics notes.txt"
#: an invented electrode of the invented sample 9 (ZZ9): before cycling (row 1 names its file number), then two stage
#: words whose file names carry the step the section's rows name, File Number empty
RUNS = ("31_09_ZZ9_base_beforeCycling_filter10_060mV", "32_09_ZZ9_base_after1stCycling_filter10_850mV_step02",
        "33_09_ZZ9_base_after2ndCycling_filter10_060mV_step03")
FIRST, SECOND = "after 1200mV cycling", "after 1500mV cycling"


def _section(first: str = FIRST, second: str = SECOND) -> str:
    rows = [("1", "31", "Sets the working potential to 0.06 V vs reference (before cycling)", ""),
            ("2", "", f"Sets the working potential to 0.85 V vs reference ({first})", "SYNTHETIC: two scans per spot"),
            ("3", "", f"Sets the working potential to 0.06 V vs reference ({second})", "")]
    out = ["", "Sample 9 ZZ9 in base", "\tStep", "\tFile Number", "\tE-chem Procedure", "\tNotes "]
    for step, number, procedure, notes in rows:
        out += [f"\t{step}", f"\t{number}", "", f"\t{procedure}", f"\t{notes}"]
    return "\r\n".join(out) + "\r\n"


def _corpus(tmp: Path, **kw) -> Path:
    src = tmp / T.FOLDER
    shutil.copytree(T.SEMANTICS, src)
    for n, stem in enumerate(RUNS):
        text = (src / T.TEMPLATE).read_text(encoding="utf-8").replace(T.TEMPLATE, stem)
        text = text.replace("#E 4102447200", f"#E {4102447200 + 3600 * (n + 1)}")
        (src / stem).write_text(text, encoding="utf-8")
        (src / f"{stem}_dir").mkdir()
        for dat in sorted((src / f"{T.TEMPLATE}_dir").glob("*.dat")):
            (src / f"{stem}_dir" / dat.name.replace(T.TEMPLATE, stem)).write_text(
                dat.read_text(encoding="utf-8").replace(T.TEMPLATE, stem).replace("filter=20", "filter=10"), encoding="utf-8")
    mac = src / "run01.mac"
    mac.write_text(mac.read_text(encoding="utf-8") + "".join(f"newfile {s}\n" for s in RUNS), encoding="utf-8")
    notes = src / NOTES
    notes.write_bytes(notes.read_bytes() + _section(**kw).encode("utf-8"))
    return src


def _build(tmp: Path, **kw) -> Path:
    out = tmp / "bundle"
    assert cli.main(["import", str(_corpus(tmp, **kw)), "--out", str(out)]) == 0
    assert cli.main(["bundle", "group", str(out)]) == 0
    return out


@pytest.fixture(scope="module")
def grouped(tmp_path_factory):
    return _build(tmp_path_factory.mktemp("step_rows"))


def _notes_lines(bdir: Path) -> list[str]:
    return (bdir.parent / T.FOLDER / NOTES).read_text(encoding="utf-8-sig").splitlines()


def _run(b: dict, stem: str) -> str:
    return next(r["run_id"] for r in b["runs"] if r["stem"] == stem)


def _slot(b: dict, stem: str) -> dict | None:
    rid = _run(b, stem)
    return next((m for m in b["missing_values"] if L.is_label_slot(m) and m["target_field_path"] == L.HISTORY_PATH
                 and m["run_id"] == rid), None)


# --- the rule ----------------------------------------------------------------------------------------------------------


def test_the_rule_is_registered_yellow_as_a_deduction_under_1_32_0():
    assert B.FORMAT_VERSION == "1.32.0" == B._VERSION_ORDER[-1] and B.FILL_RULE_SET == 12
    assert RULE == L.STEP_ROW_RULE_ID and B.FILL_RULE_COLOURS[RULE] == B.COLOUR_YELLOW
    assert RULE in B.DEDUCTION_RULES and RULE not in B.GUESS_RULES and RULE in B.LABEL_FILL_RULES
    assert B.FILL_RULES[RULE].startswith(RULE + ": ")
    assert RULE in B.bundle_schema()["$defs"]["fill"]["properties"]["rule_id"]["enum"]
    assert B.REVIEW_RULE_PATHS[RULE] == {L.HISTORY_PATH} and RULE in B.REVIEW_RULES_BY_KIND["missing_value"]
    assert "1.32.0" in B.CHANGES_ADDED_IN and RULE in B.CHANGES_ADDED_IN["1.32.0"]


def test_the_import_keeps_every_step_row_a_file_number_or_not(grouped):
    b = M.load(grouped)
    rows = [r for r in b["experiment"]["logbook_step_rows"] if "(after 1" in r["text"] or "(before cycling)" in r["text"]]
    mine = {r["step"]: r for r in rows if "0.85 V vs reference" in r["text"] or "0.06 V vs reference" in r["text"]}
    assert mine[1]["file_number"] == 31 and mine[2]["file_number"] is None and mine[3]["file_number"] is None
    assert FIRST in mine[2]["text"] and "SYNTHETIC: two scans per spot" in mine[2]["text"]
    assert all(isinstance(r["line"], int) and r["locator"].startswith("table ") for r in b["experiment"]["logbook_step_rows"])
    assert B.validate_bundle(b) == []


def test_a_stage_word_is_worded_from_its_own_step_row_yellow_with_the_row_as_witness(grouped):
    b = M.load(grouped)
    first, second = _slot(b, RUNS[1]), _slot(b, RUNS[2])
    assert first["value_state"] == B.STATE_FILLED and first["fill"] == {"rule_id": RULE,
                                                                        "value": "after cycling up to 1200 mV"}
    assert second["fill"] == {"rule_id": RULE, "value": "after cycling up to 1500 mV"}
    assert _slot(b, RUNS[0])["fill"]["rule_id"] == L.FILL_RULE_ID  # before cycling: the token's own words, as before
    env = T._draft(grouped, RUNS[1])[0]["fields"][L.HISTORY_PATH]
    assert env["value"] == "after cycling up to 1200 mV" and env["status"] == "inferred"
    quotes = {e.get("quote"): e for e in env["evidence"] if e["source_type"] == "document"}
    assert "after1stCycling" in quotes
    # the witness is the procedure cell as written, at its own line (never the row's cells joined)
    cell = f"Sets the working potential to 0.85 V vs reference ({FIRST})"
    assert cell in quotes and quotes[cell]["method_id"] == RULE
    line = int(quotes[cell]["locator"].split()[1])
    assert cell in _notes_lines(grouped)[line - 1]
    [d] = [e for e in env["evidence"] if e["source_type"] == "derivation"]
    assert d["rule"] == RULE and "the logbook row for that step in 'Sample 9 ZZ9 in base'" in d["note"]
    assert B.evidence_colour(env["evidence"]) == B.COLOUR_YELLOW


def test_without_a_unit_two_cyclings_or_one_wording_for_two_stages_it_is_unchanged(tmp_path):
    for k, kw in enumerate(({"first": "after cycling"},  # no unit: the row says nothing the token does not
                            {"first": "after 1200mV cycling, then after 1500mV cycling"},  # two cyclings
                            {"first": "before 1200mV cycling"},  # the other side
                            {"second": FIRST})):  # two stage words would read one cycling: the names say they differ
        b = M.load(_build(tmp_path / str(k), **kw))
        first, second = _slot(b, RUNS[1]), _slot(b, RUNS[2])
        if "second" in kw:
            assert first["fill"] == {"rule_id": L.FILL_RULE_ID, "value": "after 1st cycling"}, kw
            assert second["fill"] == {"rule_id": L.FILL_RULE_ID, "value": "after 2nd cycling"}, kw
        else:
            assert first["fill"] == {"rule_id": L.FILL_RULE_ID, "value": "after 1st cycling"}, kw
            assert second["fill"]["rule_id"] == RULE, kw
        assert B.validate_bundle(b) == []


def _index(rows, stem=RUNS[1], heading="Sample 9 ZZ9 in base", runs=()):
    bundle = {"experiment": {"logbook_step_rows": [
                  {"source_id": "s", "relative_path": "log.txt", "locator": f"table 1 row {i}", "line": 20 + i, **r}
                  for i, r in enumerate(rows, start=1)],
              "logbook_sections": [{"source_id": "s", "headings": [{"line": 10, "text": heading},
                                                                    {"line": 90, "text": "Sample 10 ZZ8"}]}]},
              "runs": [{"run_id": "r1", "stem": stem, "group_token": "09", "legacy_number": 32}, *runs]}
    return L.step_row_index(bundle)


def test_the_row_must_be_the_one_row_of_the_runs_own_section_naming_its_step():
    row = {"step": 2, "file_number": None, "text": f"Sets 0.85 V ({FIRST})"}
    assert _index([row])["r1"]["mv"] == 1200
    assert _index([row], stem="32_09_ZZ9_base_after1stCycling_filter10_850mV") == {}  # no step token
    assert _index([row, dict(row)]) == {}  # two rows of that step
    assert _index([{**row, "file_number": 40}]) == {}  # the row names another run's file
    assert _index([{**row, "file_number": 32}])["r1"]["step"] == 2  # the row names the run's own file
    assert _index([row, {"step": 4, "file_number": 32, "text": "x"}]) == {}  # another row names the run's file
    assert _index([row], heading="Sample 9 ZZ7 in base") == {}  # the heading names another sample code
    assert _index([row], heading="Sample 8 ZZ9 in base") == {}  # the heading names another sample number
    other = {"run_id": "r2", "stem": "40_07_ZZ9_base_beforeCycling", "group_token": "07", "legacy_number": 40}
    assert _index([row, {"step": 1, "file_number": 40, "text": "x"}], runs=(other,)) == {}  # another sample's row
    assert _index([{**row, "text": "Sets 0.85 V (after cycling)"}]) == {}  # no unit


def test_a_bare_number_is_worded_only_when_the_row_writes_that_number():
    hit = {"r1": {"step": 2, "side": "after", "mv": 1200, "heading": "Sample 9 ZZ9", "row": {"line": 21, "locator": "t"}}}
    assert L.history_by_step_row("after1200Cycling", ["r1"], hit)["wording"] == "after cycling up to 1200 mV"
    assert L.history_by_step_row("after1500Cycling", ["r1"], hit) is None
    assert L.history_by_step_row("after1200mVCycling", ["r1"], hit) is None  # the token settles itself
    assert L.history_by_step_row("before1stCycling", ["r1"], hit) is None  # the other side
    assert L.history_by_step_row("after1stCycling", ["r1", "r2"], hit) is None  # a run with no row


@pytest.mark.parametrize("row, want", [
    ("Sets the working potential to 0.85 V vs reference (after 1200mV cycling)", ("after", 1200)),  # a set-point is no cycling's
    ("after cycling up to 1500 mV", ("after", 1500)),
    ("after 1.2V cycling", ("after", 1200)),
    ("after 1.5 V CV", ("after", 1500)),
    ("after 1200mV cycling and 1500mV cycling", None),  # review of loop 3: a second cycling with no side word of its own
    ("after 1200 mV CV, then 1500 mV CV", None),
    ("after 1200mV cycling (second: 1500mV cycling)", None),
    ("after 1200mV cycling then cycled to 1500mV", None),
    ("after 1200mV cycling. Cycle again up to 1500 mV", None),
    ("after 1200mV cycling to 1500 mV", None),
    ("before cycling", None),
])
def test_a_row_states_one_cycling_or_none(row, want):
    from isaac_api.local_import import labels as L

    assert L._row_cycling(row) == want
