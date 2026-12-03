"""Slice 5d (the skill-friction findings of 28 Nov 2026): the reading and spot-check paths. SYNTHETIC data only: the
committed multi-operator corpus (year 2100, samples ZZ1..ZZ3), invented memo lines and an invented helper CSV,
imported under fake folder names.

* finding 1 — ``reveal`` compares a date and time as a time, never as text (``2100-01-01T00:00:00`` IS
  ``Fri Jan 01 00:00:00 2100``), under the skill's clock-zone rules;
* finding 2 — a blind spot-check reading is never a suggestion, and a sample's own label is never a material
  suggestion, value or dissent (it no longer stops the real reading's guess);
* finding 3 — a finding of strength ``contradicts_locator`` (format 1.25.0) says the parser's locator does not
  support its value: it fills nothing, stops the fill from that locator, and is shown beside the question;
* finding 4 — the file's word for a vocabulary term (``NoElectrolyte`` -> ``ex_situ``) is a mapping, not a
  disagreement: ``reveal`` compares it as the term, and the loader names the term to write;
* finding 9 — ``isaac bundle fields`` lists the loadable field paths with plain names, and ``did_you_mean`` offers
  only a path of the same block (never ``cell_type`` for ``reference_electrode.type``);
* finding 10 — a stated reading of the pH fills at load time (also when its number was written as text), the load
  says what it filled, and the scale (which no reading fills) is asked with the stated reading named as such;
* finding 17 — a table a script wrote from the folder's names is derived, not evidence: its readings fill nothing.
"""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

import pytest

from isaac_api.local_import import bundle as B
from isaac_api.local_import import cli
from isaac_api.local_import import mutations as M
from isaac_api.local_import import questions as Q
from isaac_api.local_import import suggestions as S

sys.path.insert(0, str(Path(__file__).resolve().parent))
from tests_support_records import SEMANTICS  # noqa: E402
from test_local_import_fill_readings import (  # noqa: E402,F401
    MEMO, MEMO_LINES, MODEL, NAME, RUN1, _apply, _file, _finding, _id, _name_deductions_off, _readings_of, _value,
    _vendored_schema_basis, _write, bdir, grouped, imported, src,
)

PH = "context.electrochemistry.pH"
SCALE = "context.electrochemistry.potential_scale"
CELL = "context.electrochemistry.cell_type"
START = "timestamps.acquired_start_utc"
RUNS_ZZ1 = [RUN1, "02_01_ZZ1_acid_after500Cycling_filter10_200mV", "03_01_ZZ1_acid_after500Cycling_filter10_400mV"]
NOTES = "2099 SYNTHETIC semantics notes.txt"


def _hints(b: dict, target_id: str) -> list[dict]:
    for q in Q.consolidate(b)["questions"]:
        if any(t["id"] == target_id for t in q.get("targets") or ()):
            return list(q.get("hints") or ())
    return []


def _question(b: dict, target_id: str) -> dict | None:
    return next((q for q in Q.consolidate(b)["questions"] if any(t["id"] == target_id for t in q.get("targets") or ())),
                None)


# --- finding 1: a time is compared as a time --------------------------------------------------------------------------


def test_a_time_reading_is_compared_with_the_files_time_as_the_same_clock_time():
    got = M._against_literals("2025-04-11T19:42:05", ["Fri Apr 11 19:42:05 2025"])
    assert got["agrees_with_literal"] is True and got["agrees_with_parser"] is None
    assert got["compared_as"] == M.LOCAL_CLOCK_COMPARED_AS and "not found in" not in got["comparison_note"]
    other = M._against_literals("2025-04-11T19:43:05", ["Fri Apr 11 19:42:05 2025"])
    assert other["agrees_with_literal"] is False and "which is not" in other["comparison_note"]
    # the clock-zone rule: a zoned reading beside a local clock time is not comparable, never a difference
    zoned = M._against_literals("2025-04-11T19:42:05Z", ["Fri Apr 11 19:42:05 2025"])
    assert zoned["agrees_with_literal"] is None and "cannot be compared" in zoned["comparison_note"]
    # text that is no time is still compared as text, as before
    assert M._against_literals("KOH", ["0.1 M KOH"])["agrees_with_literal"] is True
    assert M._against_literals("2025-04-11", ["Fri Apr 11 19:42:05 2025"])["compared_as"] == M.LITERAL_COMPARED_AS


def test_reveal_compares_a_blind_reading_of_a_header_date_as_the_same_time(bdir):
    b = M.load(bdir)
    c = next(c for c in b["candidates"] if c["run_id"] == "run-001" and c["target_field_path"] == START
             and c["value"] is None and "Fri Jan 01 00:00:00 2100" in (c.get("observed_literals") or ()))
    M.annotate(bdir, target_id=c["candidate_id"], value="2100-01-01T00:00:00", excerpt_locator="line 3",
               source_id=None, model_id=MODEL, blind=True, rationale="synthetic")
    [r] = M.reveal(bdir, c["candidate_id"])["ai_readings"]
    assert r["agrees_with_literal"] is True and "not found in" not in r["comparison_note"]


# --- finding 2: a blind spot-check reading, and a bare label, are never a suggestion -------------------------------------


def test_a_blind_label_reading_neither_suggests_nor_displaces_the_real_reading(bdir, src):
    b = M.load(bdir)
    material = next(c for c in b["candidates"] if c["run_id"] == "run-001" and c["target_field_path"] == NAME)
    # the honest blind reading of the file-name token is the label itself
    M.annotate(bdir, target_id=material["candidate_id"], value="ZZ1", excerpt_locator="filename token 2",
               source_id=None, model_id=MODEL, blind=True, rationale="synthetic: the token")
    [blind] = [i for i in M.load(bdir)["ai_interpretations"] if i["target"]["id"] == material["candidate_id"]]
    assert B.spot_check_reading(blind)
    # the reading pass's real (inferred) reading of the material
    _apply(bdir, src, _finding(NAME, "SYN-oxide on SYN-support", 12, strength="inferred"))
    b = M.load(bdir)
    m = next(c for c in b["candidates"] if c["candidate_id"] == material["candidate_id"])
    # before: the blind "ZZ1" dissented, so the guess was stopped and both were offered as suggestions
    assert m["value_state"] == B.STATE_GUESSED and m["fill"]["value"] == "SYN-oxide on SYN-support"
    assert B.validate_bundle(b) == []


def test_a_blind_reading_is_never_a_hint_and_a_label_never_a_material_hint(bdir, src):
    b = M.load(bdir)
    material = next(c for c in b["candidates"] if c["run_id"] == "run-002" and c["target_field_path"] == NAME)
    M.annotate(bdir, target_id=material["candidate_id"], value="SYN-blind-oxide", excerpt_locator="line 12",
               source_id=None, model_id=MODEL, blind=True, rationale="synthetic")
    # a non-blind single reading that is only the sample's label (ZZ1): no material suggestion either
    M.annotate(bdir, target_id=material["candidate_id"], value="zz-1", excerpt_locator="filename token 2",
               source_id=None, model_id=MODEL, blind=False, rationale="synthetic")
    literals = {str(h.get("literal")) for h in _hints(M.load(bdir), material["candidate_id"]) if h.get("kind") == "ai_suggestion"}
    assert "SYN-blind-oxide" not in literals and "zz-1" not in literals
    # a reading that names a material is still a suggestion
    M.annotate(bdir, target_id=material["candidate_id"], value="SYN-oxide", excerpt_locator="line 12",
               source_id=None, model_id=MODEL, blind=False, rationale="synthetic")
    literals = {str(h.get("literal")) for h in _hints(M.load(bdir), material["candidate_id"]) if h.get("kind") == "ai_suggestion"}
    assert "SYN-oxide" in literals


# --- finding 3: a parser locator that does not support its value --------------------------------------------------------


@pytest.fixture()
def cell_src(tmp_path) -> Path:
    folder = tmp_path / "SYN_BL00_2100-01_CellLine"
    shutil.copytree(SEMANTICS, folder)
    notes = folder / NOTES
    text = notes.read_text(encoding="utf-8-sig").replace(
        "Sample 1 ZZ1 in acid\n", "Sample 1 ZZ1 in acid\nCell: flow cell (SYNTHETIC)\n", 1)
    notes.write_text(text, encoding="utf-8")
    return folder


@pytest.fixture()
def cell_bundle(cell_src, tmp_path) -> Path:
    out = tmp_path / "cell-bundle"
    assert cli.main(["import", str(cell_src), "--out", str(out)]) == 0
    M.group(out)
    return out


def _contradiction(runs=RUNS_ZZ1, line=13, value="flow_cell") -> dict:
    return {"field_path": CELL, "value": value, "applies_to": {"scope": "runs", "runs": list(runs)},
            "source": {"path": NOTES, "locator": f"line {line}"}, "quote": "Cell: flow cell (SYNTHETIC)",
            "strength": B.CONTRADICTS_LOCATOR,
            "reasoning": "synthetic: the line is a note about another sample's cell, not this run's"}


def test_a_locator_contradiction_stops_the_fill_and_is_shown_with_the_question(cell_bundle, cell_src):
    b = M.load(cell_bundle)
    cells = [c for c in b["candidates"] if c["target_field_path"] == CELL and c["run_id"] in ("run-001", "run-002", "run-003")]
    assert cells and all(c["value_state"] == B.STATE_FILLED and c["fill"]["rule_id"] == B.FILL_PARSER_EXACT_RULE_ID
                         for c in cells)
    preview = M.annotate_from_readings(cell_bundle, _file(_contradiction()), model_id=MODEL, apply=False, root=cell_src)
    assert preview["targets_per_finding"] == {"finding-001": 3} and preview["locator_contradictions"] == 3
    done = M.annotate_from_readings(cell_bundle, _file(_contradiction()), model_id=MODEL, apply=True, root=cell_src)
    assert done["applied"] and done["interpretations"] == 3 and "locator_contradictions_statement" in done
    b = M.load(cell_bundle)
    assert B.validate_bundle(b) == [] and b["format_version"] == B.FORMAT_VERSION == "1.32.0"
    for c in (x for x in b["candidates"] if x["candidate_id"] in {c["candidate_id"] for c in cells}):
        assert c["value_state"] != B.STATE_FILLED and "fill" not in c
        [i] = _readings_of(b, c)
        assert i["strength"] == B.CONTRADICTS_LOCATOR and i["quote_check"]["result"] == "pass"
    q = _question(b, cells[0]["candidate_id"])
    assert q is not None
    shown = [h for h in q["hints"] if h["kind"] == "locator_contradicted"]
    assert shown and shown[0]["source_path"] == NOTES and "not filled" in shown[0]["note"]
    assert "does not state 'flow_cell'" in q["text"]
    # it is never a suggestion of a value
    assert not any(h.get("kind") == "ai_suggestion" and h.get("literal") == "flow_cell" for h in q["hints"])


def test_a_locator_contradiction_names_the_parsers_own_place(cell_bundle, cell_src):
    """A finding that cites another line, or another value, than any parser value of the field reaches nothing."""
    for f in (_contradiction(line=14), _contradiction(value="h_cell")):
        out = M.annotate_from_readings(cell_bundle, _file(f), model_id=MODEL, apply=False, root=cell_src)
        assert out["targets_per_finding"] == {}
        assert any("no parser value of" in s.get("reason", "") for s in out["skipped"]) or out["refused"]
    bad = {**_contradiction(), "strength": "contradicts"}
    out = M.annotate_from_readings(cell_bundle, _file(bad), model_id=MODEL, apply=False, root=cell_src)
    assert any("strength must be" in s.get("reason", "") for s in out["skipped"])


def test_the_schema_takes_the_new_strength_and_the_format_says_so():
    schema = json.loads((Path(B.__file__).with_name("bundle-v1.schema.json")).read_text())
    assert "1.25.0" in schema["properties"]["format_version"]["enum"] and B._VERSION_ORDER[-8] == "1.25.0"  # 1.26.0, 1.27.0, 1.28.0, 1.29.0, 1.30.0, 1.31.0, 1.32.0 (DEC-105, DEC-106, DEC-107, DEC-109, the electrolyte split, the step row)
    assert "DEC-103" in B.CHANGES_ADDED_IN["1.25.0"] and B.FILL_RULE_SET == 12  # 7: slice 5f (DEC-105); 11: the filter by the I0 rate (1.31.0); 10: the electrolyte split (1.30.0)


# --- finding 4: the file's word for a vocabulary term ---------------------------------------------------------------------


def test_no_electrolyte_maps_to_ex_situ_and_the_loader_names_the_term(bdir, src):
    assert S.vocabulary_term("context.environment", "NoElectrolyte") == "ex_situ"
    assert S.vocabulary_term("context.environment", "as-is") is None  # a sample's history, not where it was measured
    assert S.vocabulary_term("context.environment", "as received") is None
    assert S.vocabulary_term("context.environment", "dry") == "ex_situ"
    assert S.vocabulary_term("context.environment", "in situ") == "in_situ"
    assert S.vocabulary_term("context.environment", "flow") is None and S.vocabulary_term(CELL, "dry") is None
    out = M.annotate_from_readings(bdir, _file(_finding("context.environment", "NoElectrolyte", 5)), model_id=MODEL,
                                   apply=False, root=src)
    [skip] = out["skipped"]
    assert skip["refused"] == "not_allowed_value" and skip["mapped_term"] == "ex_situ" and "'ex_situ'" in skip["reason"]


def test_reveal_compares_the_files_word_as_the_term():
    got = M.vocabulary_compare("context.environment", "NoElectrolyte", "ex_situ")
    assert got["agrees_with_parser"] is True and got["compared_as"] == "vocabulary term"
    assert "file's word for the term 'ex_situ'" in got["comparison_note"]
    assert M.vocabulary_compare("context.environment", "dry", "in_situ")["agrees_with_parser"] is False
    assert M.vocabulary_compare("context.environment", "in_situ", "in_situ") is None  # the term itself: as before
    assert M.vocabulary_compare(CELL, "dry", "flow_cell") is None


# --- finding 9: the fields a findings file may name ----------------------------------------------------------------------


def test_bundle_fields_lists_the_loadable_paths_with_plain_names(bdir, capsys):
    capsys.readouterr()
    assert cli.main(["bundle", "fields", str(bdir)]) == 0
    got = json.loads(capsys.readouterr().out)
    by_path = {f["field_path"]: f for f in got["fields"]}
    assert "context.environment" in by_path and by_path["context.environment"]["runs"] >= 1
    assert all(isinstance(f["name"], str) and f["name"] for f in got["fields"])
    assert "system.element" in by_path and by_path["system.element"]["lands_on"] == "record groups"
    assert "context.electrochemistry.electrolyte" in by_path  # the whole, offered on its parts
    # no value is printed: only paths, names and counts
    assert "SYN-BL9" not in json.dumps(got) and "0.1" not in json.dumps(got)


def test_did_you_mean_offers_only_a_path_of_the_same_block():
    held = ["context.electrochemistry.cell_type", "context.electrochemistry.pH", "sample.sample_form",
            "system.facility.beamline"]
    assert S.nearest_field_paths("context.electrochemistry.reference_electrode.type", held) == []
    assert S.nearest_field_paths("sample.form", held) == ["sample.sample_form"]
    assert S.nearest_field_paths("facility.beamline", held) == ["system.facility.beamline"]
    assert S.nearest_field_paths("context.electrochemistry.cell_typ", held)[0] == "context.electrochemistry.cell_type"
    assert "isaac bundle fields" in S.unknown_field_reason("x.y", held, [])


# --- finding 10: a stated reading of the pH fills at load time; the scale is asked, the reading named -----------------


MEMO10 = "SYN_reading_memo.txt"
LINES10 = {1: "# SYNTHETIC FIXTURE -- NOT INSTRUMENT OUTPUT.", 3: "the electrolyte pH was 13 for ZZ1 (SYNTHETIC)",
           5: "all ZZ1 potentials are quoted vs RHE (SYNTHETIC)"}


@pytest.fixture()
def memo_bundle(tmp_path) -> tuple[Path, Path]:
    folder = tmp_path / "SYN_BL00_2100-01_ReadingFill"
    shutil.copytree(SEMANTICS, folder)
    _write(folder / MEMO10, LINES10, 6)
    out = tmp_path / "memo-bundle"
    assert cli.main(["import", str(folder), "--out", str(out)]) == 0
    M.group(out)
    return out, folder


def _f10(path: str, value, line: int) -> dict:
    return {"field_path": path, "value": value, "applies_to": {"scope": "runs", "runs": [RUN1]},
            "source": {"path": MEMO10, "locator": f"line {line}"}, "quote": LINES10[line], "strength": "stated",
            "reasoning": "synthetic"}


@pytest.mark.parametrize("ph", [13, "13"])
def test_a_stated_ph_reading_of_one_run_fills_when_it_is_loaded(memo_bundle, ph):
    out, folder = memo_bundle
    done = M.annotate_from_readings(out, _file(_f10(PH, ph, 3), _f10(SCALE, "RHE", 5)), model_id=MODEL, apply=True,
                                    root=folder)
    b = M.load(out)
    ph_value = _value(b, PH)
    # before: a number written as text ("13") was kept as text and never filled, and nothing said so
    assert ph_value["value_state"] == B.STATE_FILLED and ph_value["fill"]["rule_id"] == B.FILL_READING_STATED_RULE_ID
    assert ph_value["fill"]["value"] == 13
    after = done["after_loading"]
    assert after["by_field"][PH]["filled_from_reading"] == 1 and after["filled_from_reading"] >= 1
    assert after["by_field"][SCALE]["asked"] == 1 and "no reading fills" in after["by_field"][SCALE]["why_asked"]
    assert "nothing waits for build-records" in after["statement"]
    # the scale is never filled by a reading: it is asked, and the question names the stated reading as such
    assert _value(b, SCALE)["value_state"] != B.STATE_FILLED
    scale_q = next(q for q in Q.consolidate(b)["questions"] if q["question_id"] == Q.potential_scale_question_id())
    assert "RHE" in scale_q["text"] and "no reading fills the scale" in scale_q["text"]
    assert "nothing is suggested" not in scale_q["text"]


def test_the_optional_fields_text_names_the_fields_a_reading_gives(memo_bundle):
    out, folder = memo_bundle
    M.annotate_from_readings(out, _file(_f10(SCALE, "RHE", 5)), model_id=MODEL, apply=True, root=folder)
    b = M.load(out)
    texts = [q["text"] for q in Q.consolidate(b)["questions"] if q.get("kind") == "optional_values"
             and SCALE in (q.get("fields") or {})]
    assert texts and any(f"gives a value for (not file evidence: {SCALE}" in t and f"No reading fills {SCALE}" in t
                         for t in texts)


# --- finding 17: a table written from the folder's names is derived, not evidence --------------------------------------


STEMS3 = [RUN1, "02_01_ZZ1_acid_after500Cycling_filter10_200mV", "03_01_ZZ1_acid_after500Cycling_filter10_400mV"]


def test_only_a_table_holding_nothing_but_the_names_may_be_derived():
    """Review I6: a script's table (every cell rebuilt from its run name: 100mV -> 0.1, m800mV -> 0.8 with the minus
    dropped) may be derived; a hand-kept run sheet with a column of its own is not."""
    script = "run,potential_V,cycles\n" + "".join(f"{s},{v},500\n" for s, v in zip(STEMS3, ("0.1", "0.2", "0.4")))
    assert M.derived_from_names(script, STEMS3) == "3 of its 3 rows name a run folder and hold nothing the name does not"
    minus = "run,potential_V\n" + "".join(f"SYN_{n}_m800mV,0.8\n" for n in ("a1", "b2", "c3"))
    assert M.derived_from_names(minus, [f"SYN_{n}_m800mV" for n in ("a1", "b2", "c3")]) is not None
    sheet = ("run,potential,notes\n" + f"{STEMS3[0]},100 mV vs RHE,fresh electrode\n"
             + "".join(f"{s},{v} mV,\n" for s, v in zip(STEMS3[1:], ("200", "400"))))
    assert M.derived_from_names(sheet, STEMS3) is None  # "vs RHE", "fresh electrode": not in the names
    assert M.derived_from_names("a,b\nx,1\ny,2\nz,3\n", [RUN1]) is None
    assert M.derived_from_names(script.replace(STEMS3[2], "sample three"), STEMS3) is None  # fewer than 3 named rows


@pytest.mark.parametrize("derived", [True, False])
def test_a_reading_of_a_table_that_may_be_derived_fills_nothing_and_is_said(tmp_path, derived):
    folder = tmp_path / "SYN_BL00_2100-01_Derived"
    shutil.copytree(SEMANTICS, folder)
    rows = (["run,potential_V,cycles"] + [f"{s},{v},500" for s, v in zip(STEMS3, ("0.1", "0.2", "0.4"))] if derived else
            ["run,pH,notes"] + [f"{s},pH 13,fresh electrode" for s in STEMS3])
    (folder / "SYN_runs_table.csv").write_text("\n".join(rows) + "\n", encoding="utf-8")
    (folder / "sub").mkdir()
    out = tmp_path / "derived-bundle"
    assert cli.main(["import", str(folder), "--out", str(out)]) == 0
    M.group(out)
    f = {"field_path": PH, "value": 13, "applies_to": {"scope": "runs", "runs": [RUN1]},
         "source": {"path": "SYN_runs_table.csv", "locator": "line 2"}, "quote": rows[1], "strength": "stated",
         "reasoning": "synthetic"}
    done = M.annotate_from_readings(out, _file(f), model_id=MODEL, apply=True, root=folder)
    b = M.load(out)
    [i] = [i for i in b["ai_interpretations"] if i.get("source_path") == "SYN_runs_table.csv"]
    if derived:
        assert "SYN_runs_table.csv" in done["derived_files"] and "MAY BE DERIVED" in done["derived_files_statement"]
        assert i.get("strength") is None and "MAY BE DERIVED" in i["rationale"]
        assert _value(b, PH)["value_state"] != B.STATE_FILLED
    else:
        assert "derived_files" not in done and i["strength"] == "stated"
        assert _value(b, PH)["value_state"] == B.STATE_FILLED
    # a cited path that leaves the folder is never read (normalised and confined to the root)
    escape = {**f, "source": {"path": "sub/../../outside.csv", "locator": "line 2"}}
    (tmp_path / "outside.csv").write_text("\n".join(rows) + "\n", encoding="utf-8")
    assert M.derived_files(b, _file(escape), folder, None) == {}


def test_an_older_labels_taken_block_is_stale_not_invalid(bdir):
    """FILL_RULE_SET 6 and the narrower counter gate (finding 13): a 1.24.0 bundle whose stored taken block the older
    gate derived is not INVALID under this build; the next write re-derives it and raises the label."""
    b = M.load(bdir)
    assert B.FILL_RULE_SET == 12 and B.TAKEN_REVISED_AT == "1.31.0"  # 11 and 1.31.0: the filter by the I0 count rate; 10 and 1.30.0: the electrolyte split and the condition labels (fills), the remark decisions (taking: an inferred-note curve is taken, more trouble phrases); 9: slice 5i (DEC-107, no taking rule moved); 8 and 1.27.0: slice 5h (DEC-106; 7 and 1.26.0: slice 5f)
    old = json.loads(json.dumps(b))
    old["format_version"] = "1.24.0"
    for g in old.get("record_groups") or ():
        g[B.TAKEN_KEY] = {"rule_id": B.GROUP_CLEAN_RULE_ID} if B.TAKEN_KEY not in g else g.pop(B.TAKEN_KEY) and None
        if g.get(B.TAKEN_KEY) is None:
            g.pop(B.TAKEN_KEY, None)
    assert not [e for e in B.validate_bundle(old) if B.TAKEN_KEY in e]
    # slice 5f (inverted): a 1.25.0 label is no longer held to it either (the counter deduction moved the gate again)
    assert not [e for e in B.validate_bundle({**old, "format_version": "1.25.0"}) if B.TAKEN_KEY in e]
    # slice 5h (inverted): nor a 1.26.0 label (common sense takes more groups and warned curves)
    assert not [e for e in B.validate_bundle({**old, "format_version": "1.26.0"}) if B.TAKEN_KEY in e]
    # 1.30.0 (inverted): nor a 1.27.0-1.29.0 label (the remark decisions moved the taking rules again)
    for older in ("1.27.0", "1.28.0", "1.29.0"):
        assert not [e for e in B.validate_bundle({**old, "format_version": older}) if B.TAKEN_KEY in e], older
    current = json.loads(json.dumps(old))
    current["format_version"] = B.FORMAT_VERSION
    assert [e for e in B.validate_bundle(current) if B.TAKEN_KEY in e]  # a 1.30.0 label is held to it


# --- review of slice 5d (I1-I5 and minors) ------------------------------------------------------------------------------


def test_i1_a_locator_contradiction_without_a_value_key_is_loaded(cell_bundle, cell_src):
    f = _contradiction()
    f.pop("value")
    preview = M.annotate_from_readings(cell_bundle, _file(f), model_id=MODEL, apply=False, root=cell_src)
    assert preview["targets_per_finding"] == {"finding-001": 3}
    done = M.annotate_from_readings(cell_bundle, _file(f), model_id=MODEL, apply=True, root=cell_src)
    b = M.load(cell_bundle)
    assert done["interpretations"] == 3 and B.validate_bundle(b) == []
    assert all(i.get("proposed_value") is None for i in b["ai_interpretations"] if i.get("strength") == B.CONTRADICTS_LOCATOR)


@pytest.mark.parametrize("second", ["02_ZZ1_newSpot_400mV", "02_ZZ1_again_400mV", "ZZ1_400mV"])
def test_i2_the_counter_pair_is_decided_as_grouping_compares_names(second):
    from isaac_api.local_import import grouping as G

    runs = {"runs": [{"stem": "01_ZZ1_400mV"}, {"stem": second}]}
    assert G.name_stem_key("01_ZZ1_400mV", counter_positions=[1]) == G.name_stem_key(second, counter_positions=[1])
    assert G.counter_answer_pair(runs, [1]) == ["01_ZZ1_400mV", second]
    # names an answer would not join: no pair, the question is moot
    assert G.counter_answer_pair({"runs": [{"stem": "01_ZZ1_400mV"}, {"stem": "02_ZZ2_400mV"}]}, [1]) is None
    assert G.counter_answer_pair({"runs": [{"stem": "01_ZZ1_400mV"}, {"stem": "01_ZZ1_400mV_again"}]}, [1]) is None


def test_i3_did_you_mean_reads_dots_and_underscores_alike_and_takes_a_block_typo():
    held = ["context.electrochemistry.cell_type", "context.electrochemistry.pH",
            "context.electrochemistry.electrolyte.name", "context.electrochemistry.electrolyte.concentration_M"]
    assert S.nearest_field_paths("context.electrochemistry.electrolyte_name", held) == [
        "context.electrochemistry.electrolyte.name"]
    assert S.nearest_field_paths("context.electrochemistry.ph", held) == ["context.electrochemistry.pH"]
    assert S.nearest_field_paths("context.electrochemisty.pH", held) == ["context.electrochemistry.pH"]
    assert S.nearest_field_paths("context.electrochemistry.electrolyte.nme", held) == [
        "context.electrochemistry.electrolyte.name"]
    assert S.nearest_field_paths("context.electrochemistry.reference_electrode.type", held) == []


def test_i4_a_label_read_from_a_logbook_still_dissents_and_is_shown_as_the_label(bdir, src):
    """A label can be a formula (01_IrO2_…): a logbook reading that writes it is a real reading, so it still stops
    another reading's guess, and the question says it is also the sample's label. Read from the name, it does not."""
    b = M.load(bdir)
    material = next(c for c in b["candidates"] if c["run_id"] == "run-001" and c["target_field_path"] == NAME)
    M.annotate(bdir, target_id=material["candidate_id"], value="ZZ1", excerpt_locator="line 38", source_id=None,
               model_id=MODEL, blind=False, rationale="synthetic: the logbook writes the code as the material")
    _apply(bdir, src, _finding(NAME, "SYN-oxide on SYN-support", 12, strength="inferred"))
    b = M.load(bdir)
    m = next(c for c in b["candidates"] if c["candidate_id"] == material["candidate_id"])
    assert m["value_state"] != B.STATE_GUESSED and "fill" not in m
    hints = _hints(b, material["candidate_id"])
    shown = [h for h in hints if h["kind"] == "sample_label_reading"]
    assert shown and shown[0]["literal"] == "ZZ1" and "also this sample's label" in shown[0]["note"]
    assert not any(h["kind"] == "ai_suggestion" and h["literal"] == "ZZ1" for h in hints)
    labels = B.sample_labels_by_run(b)
    by_name = {"proposed_value": "ZZ1", "excerpt_locator": "filename token 2", "source_refs": [], "blind": True}
    assert B.label_reading_no_dissent(by_name, NAME, "run-001", labels)
    # review minor 5: blind AND from the file name; a blind reading of a logbook line, or a non-blind one, dissents
    assert not B.label_reading_no_dissent({**by_name, "excerpt_locator": "line 38"}, NAME, "run-001", labels)
    assert not B.label_reading_no_dissent({**by_name, "blind": False}, NAME, "run-001", labels)


def test_i5_a_spot_check_reading_that_differs_stops_the_fill_and_is_shown_apart(bdir, src):
    b = M.load(bdir)
    material = next(c for c in b["candidates"] if c["run_id"] == "run-001" and c["target_field_path"] == NAME)
    M.annotate(bdir, target_id=material["candidate_id"], value="SYN-blind-oxide", excerpt_locator="line 12",
               source_id=None, model_id=MODEL, blind=True, rationale="synthetic")
    _apply(bdir, src, _finding(NAME, "SYN-oxide on SYN-support", 12, strength="inferred"))
    b = M.load(bdir)
    m = next(c for c in b["candidates"] if c["candidate_id"] == material["candidate_id"])
    assert m["value_state"] != B.STATE_GUESSED  # a disagreement: no guess
    q = _question(b, material["candidate_id"])
    shown = [h for h in q["hints"] if h["kind"] == "spot_check_reading"]
    assert shown and shown[0]["literal"] == "SYN-blind-oxide" and "never a suggestion" in shown[0]["note"]
    assert "A spot-check reading read 'SYN-blind-oxide' here" in q["text"]
    assert not any(h["kind"] == "ai_suggestion" and h["literal"] == "SYN-blind-oxide" for h in q["hints"])


def test_minor_a_stored_quote_carries_no_extractor_marker(bdir, src):
    f = _finding("context.environment", "in_situ", 5,
                 quote="01_01_ZZ1 was measured «highlight:green»in situ«/highlight» in the synthetic cell")
    S_plan = S.readings_to_interpretations(M.load(bdir), _file(f), model_id=MODEL)
    assert all("«" not in fields["quote"] for _, fields in S_plan["planned"])


def test_minor_a_contradicting_quote_is_labelled_as_such_in_the_context(cell_bundle, cell_src):
    from isaac_api.local_import import question_context as QC

    M.annotate_from_readings(cell_bundle, _file(_contradiction()), model_id=MODEL, apply=True, root=cell_src)
    b = M.load(cell_bundle)
    idx = QC.Index(b) if hasattr(QC, "Index") else None
    if idx is None:
        pytest.skip("no question-context index in this build")
    items = QC._quote_items(idx, ["run-001"], [CELL], None, {"hints": []})
    against = [i for i in items if i.get("relation") == "contradicts"]
    assert against and "does not state it" in against[0]["label"]


def test_minor_did_you_mean_takes_the_real_block_and_a_unit_or_spelling_variant():
    held = ["context.electrochemistry.cell_type", "context.electrochemistry.control_mode",
            "context.electrochemistry.potential_setpoint_V", "context.electrochemistry.electrolyte.name",
            "context.electrochemistry.electrolyte.concentration_M"]
    E = "context.electrochemistry."
    assert S.nearest_field_paths(E + "potential_setpoint", held) == [E + "potential_setpoint_V"]
    assert S.nearest_field_paths(E + "potential_setpoint_mV", held) == [E + "potential_setpoint_V"]
    assert S.nearest_field_paths(E + "electrolyte.concentration", held) == [E + "electrolyte.concentration_M"]
    assert S.nearest_field_paths(E + "celltype", held) == [E + "cell_type"]
    assert S.nearest_field_paths(E + "controlmode", held) == [E + "control_mode"]
    assert S.nearest_field_paths(E + "electrode.name", held) == []  # electrode is not electrolyte


def test_minor_a_script_table_writing_units_may_be_derived():
    stems = [f"SYN_{n}_m800mV" for n in ("a1", "b2", "c3")]
    table = "run,potential\n" + "".join(f"{s},0.8 V\n" for s in stems)
    assert M.derived_from_names(table, stems) is not None


def test_minor_a_spot_check_reading_that_agrees_with_the_fill_is_not_shown(bdir, src):
    b = M.load(bdir)
    material = next(c for c in b["candidates"] if c["run_id"] == "run-001" and c["target_field_path"] == NAME)
    M.annotate(bdir, target_id=material["candidate_id"], value="SYN-oxide on SYN-support", excerpt_locator="line 12",
               source_id=None, model_id=MODEL, blind=True, rationale="synthetic")
    _apply(bdir, src, _finding(NAME, "SYN-oxide on SYN-support", 12, strength="inferred"))
    b = M.load(bdir)
    m = next(c for c in b["candidates"] if c["candidate_id"] == material["candidate_id"])
    assert m["value_state"] == B.STATE_GUESSED  # it agrees: no dissent
    assert not [h for h in _hints(b, material["candidate_id"]) if h["kind"] == "spot_check_reading"]


def test_minor_a_lone_label_reading_does_not_claim_a_disagreement(bdir):
    b = M.load(bdir)
    material = next(c for c in b["candidates"] if c["run_id"] == "run-002" and c["target_field_path"] == NAME)
    M.annotate(bdir, target_id=material["candidate_id"], value="ZZ1", excerpt_locator="line 38", source_id=None,
               model_id=MODEL, blind=False, rationale="synthetic")
    [h] = [h for h in _hints(M.load(bdir), material["candidate_id"]) if h["kind"] == "sample_label_reading"]
    assert "differs" not in h["note"] and "confirm or correct it" in h["note"]
