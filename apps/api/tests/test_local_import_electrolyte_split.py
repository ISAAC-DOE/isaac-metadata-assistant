"""Bundle format 1.30.0: AN ELECTROLYTE READ AS A WHOLE IS SPLIT BY RULE (``isaac.fill.electrolyte_split.v1``).
SYNTHETIC data only: the committed multi-operator corpus (unmistakably fake: year 2100, samples ZZ1..ZZ3) plus one
invented memo, imported under a fake folder name; the scientist is "SYN Quillfeather".

A Claude reading of ``context.electrochemistry.electrolyte`` (the object as a whole) lands on its two members, the
name and the concentration, unsplit. Before 1.30.0 such a reading never filled ("the scientist splits it"), so a
beamtime whose logbook states its electrolyte carried none. Now:

* a value that is, as a whole, ONE statement ``<number> <unit> <formula>`` (or ``<formula> <number> <unit>``): a
  positive plain decimal, ``M`` / ``mM`` / ``mol/L`` / ``mol L-1`` / ``mol·L⁻¹``, one electrolyte formula
  (``template.electrolyte_formula``) — is split, and each part fills its member under the reading's own rule: a
  ``stated`` reading green (``isaac.fill.reading_stated.v1``), an ``inferred`` one yellow, as a guess
  (``isaac.fill.reading_inferred.v1``); each fill block carries ``split`` naming the split rule and the whole value;
* the parts must be word for word in the checked quote, and every gate of a single-field reading applies (the quote
  check, the scope rules of DEC-69 and D6, the naming gate, every dissent); a disagreement on EITHER member stops both;
* anything else (two solutes, no unit, a pH, a range, a word that is not a formula) is not split: asked, unsplit, with
  today's reason;
* a decision always wins; the drafts carry both members with the quote and a derivation naming the split; the end
  review and the review page show them; an in-situ record whose electrolyte is now filled no longer warns about it;
* the real-beamtime shape (coordinator, 2 Dec 2026): the NAME slot is a parser candidate with no value whose file-name
  literal is only ``base`` / ``acid`` (``electrolyte_or_medium``, needs_review) and the CONCENTRATION slot a missing
  value: a split fills both, and BOTH STOP TOGETHER — whatever keeps one member from filling (a decision, a conflict,
  another reading, a gate of its own) keeps the other unfilled too (``bundle.split_pair_problem``);
* the ACID / BASE SAFETY CHECK: a run whose own file name says ``acid`` is never filled with a clear base (KOH, NaOH,
  ...) nor one saying ``base`` with a clear acid (H2SO4, HClO4, ...): neither member fills, and the question and the
  review page say the file name's word beside the reading. A consistent pair fills; a name on neither list is unchecked.

The corpus's runs: run-001..003 are ``..._acid_...`` (a name candidate with the literal ``acid``), run-004..006
``..._base_...`` (literal ``base``), run-007..009 ``..._alk_...`` (both members missing values, no literal read).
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
from isaac_api.local_import import reading_tie as T
from isaac_api.local_import import records as R
from isaac_api.local_import import review as RV
from isaac_api.local_import import review_page as RP
from isaac_api.local_import import suggestions as S

sys.path.insert(0, str(Path(__file__).resolve().parent))
from tests_support_records import REPO_ROOT, SEMANTICS, fake_upstream_env  # noqa: E402,F401
from test_local_import_fill_first import _add_group, _reject_local_starts  # noqa: E402
from test_local_import_fill_readings import _vendored_schema_basis  # noqa: E402,F401

FOLDER = "SYN_BL00_2100-01_ElectrolyteSplit"
MEMO = "SYN_electrolyte_memo.txt"
MODEL = "syn-reader-model"
WHO = "SYN Quillfeather"
BY = dict(by=WHO, orcid=None)
RUN_A = "01_01_ZZ1_acid_after500Cycling_filter10_100mV"  # run-001: its file name says acid
RUN_A2 = "02_01_ZZ1_acid_after500Cycling_filter10_200mV"  # run-002
RUN_B = "04_02_ZZ2_base_after500Cycling_filter20_800mV"  # run-004: its file name says base
RUN_B2 = "05_02_ZZ2_base_after400Cycling_filter20_800mV"  # run-005
RUN_K = "06_03_ZZ3_alk_fresh_f30_900mV"  # run-007: no medium literal read (both members missing values)
WHOLE = "context.electrochemistry.electrolyte"
NAME = "context.electrochemistry.electrolyte.name"
CONC = "context.electrochemistry.electrolyte.concentration_M"

#: The invented memo: each quote below is on the line named (1-based).
MEMO_LINES = {
    1: "# SYNTHETIC FIXTURE -- NOT INSTRUMENT OUTPUT. Every value below is invented.",
    3: "In ALL synthetic experiments we used 0.1 M KOH from the same synthetic solution",
    5: "the synthetic base runs were measured in 1 mM NaOH (SYNTHETIC)",
    7: "the synthetic cell held 0.5 M H2SO4 for the acid runs (SYNTHETIC)",
    9: "the synthetic electrolyte was 0.1 M KOH + 0.1 M KCl",
    11: "the synthetic electrolyte was 0.1 KOH (SYNTHETIC)",
    13: "synthetic runs used 0.1 mol L-1 KOH",
    15: "synthetic runs used 0.1 mol·L⁻¹ KOH",
    17: "the synthetic electrolyte, 0.1 M NaOH, pH = 13",
    19: "the synthetic electrolyte was 0.1 M NaOH (SYNTHETIC)",
    21: "In ALL synthetic experiments the cell held 0.1 M KCl (SYNTHETIC)",
    23: "the synthetic acid sample ran in 0.5 M H2SO4 (SYNTHETIC)",
}


@pytest.fixture(scope="module", autouse=True)
def _name_deductions_off():
    """The set-point and control-mode deductions from a run's file name are not this module's subject."""
    from tests_support_records import without_name_deductions

    with without_name_deductions():
        yield


@pytest.fixture(scope="module")
def src(tmp_path_factory) -> Path:
    folder = tmp_path_factory.mktemp("split-src") / FOLDER
    shutil.copytree(SEMANTICS, folder)
    (folder / MEMO).write_text("\n".join(MEMO_LINES.get(n, f"synthetic memo filler line {n}") for n in range(1, 26))
                               + "\n", encoding="utf-8")
    return folder


@pytest.fixture(scope="module")
def imported(src, tmp_path_factory) -> Path:
    out = tmp_path_factory.mktemp("split-bundle") / "bundle"
    assert cli.main(["import", str(src), "--out", str(out)]) == 0
    return out


@pytest.fixture(scope="module")
def grouped(imported, tmp_path_factory) -> Path:
    out = tmp_path_factory.mktemp("split-grouped") / "bundle"
    shutil.copytree(imported, out)
    M.group(out)
    assert B.naming_check(M.load(out)) == "grouped_no_counter_question"
    return out


@pytest.fixture()
def bdir(grouped, tmp_path) -> Path:
    target = tmp_path / "bundle"
    shutil.copytree(grouped, target)
    return target


@pytest.fixture()
def ungrouped(imported, tmp_path) -> Path:
    target = tmp_path / "bundle"
    shutil.copytree(imported, target)
    return target


def _finding(value, line: int, *, path: str = WHOLE, runs=(RUN_B,), strength="stated", quote: str | None = None) -> dict:
    return {"field_path": path, "value": value,
            "applies_to": {"scope": "runs", "runs": list(runs)} if runs else {"scope": "experiment"},
            "source": {"path": MEMO, "locator": f"line {line}"},
            "quote": quote if quote is not None else MEMO_LINES[line], "strength": strength, "reasoning": "synthetic"}


def _apply(bdir: Path, src: Path, *findings) -> dict:
    return M.annotate_from_readings(bdir, {"format": S.READINGS_FORMAT, "findings": list(findings)}, model_id=MODEL,
                                    apply=True, root=src)


def _value(b: dict, path: str, run_id: str = "run-004") -> dict:
    """The missing value (else the candidate) of ``path`` for ``run_id``."""
    got = [m for m in b["missing_values"] if m["target_field_path"] == path and m["run_id"] == run_id
           and not B.is_answer_slot(m)]
    if got:
        return got[0]
    return next(c for c in b["candidates"] if c["target_field_path"] == path and c["run_id"] == run_id)


def _id(o: dict) -> str:
    return o.get("value_id") or o.get("candidate_id")


def _readings_of(b: dict, o: dict) -> list[dict]:
    return [i for i in b["ai_interpretations"] if i["target"]["id"] == _id(o)]


def _kind(o: dict) -> str:
    return "candidate" if "candidate_id" in o else "missing_value"


def _green(o: dict, value) -> bool:
    return (o["value_state"] == B.STATE_FILLED and o["fill"]["rule_id"] == B.FILL_READING_STATED_RULE_ID
            and o["fill"]["value"] == value)


def _guess(o: dict, value) -> bool:
    return (o["value_state"] == B.STATE_GUESSED and o["fill"]["rule_id"] == B.FILL_READING_INFERRED_RULE_ID
            and o["fill"]["value"] == value)


def _unfilled(o: dict) -> bool:
    return "fill" not in o and o["value_state"] not in B.FILL_STATES


# --- the split itself (pure) -------------------------------------------------------------------------------------------


@pytest.mark.parametrize("text, name, conc", [
    ("0.1 M KOH", "KOH", 0.1),
    ("0.1M KOH", "KOH", 0.1),
    ("0.5 M H2SO4", "H2SO4", 0.5),
    ("1 mM NaOH", "NaOH", 0.001),
    ("100 mM HClO4", "HClO4", 0.1),
    ("0.1 mol/L KOH", "KOH", 0.1),
    ("0.1 mol L-1 KOH", "KOH", 0.1),
    ("0.1 mol·L⁻¹ KOH", "KOH", 0.1),
    ("KOH 0.1 M", "KOH", 0.1),
    ("  0.1 M   KOH ", "KOH", 0.1),
    (".5 M H2SO4", "H2SO4", 0.5),
])
def test_a_plain_statement_is_split(text, name, conc):
    got = T.electrolyte_split(text)
    assert got is not None and got["name"] == name and got["concentration_M"] == pytest.approx(conc, abs=0, rel=1e-12)
    assert got["concentration_M"] == conc  # exactly: no float noise (1 mM is 0.001, never 0.0010000000000000002)


@pytest.mark.parametrize("text", [
    "0.1 M KOH + 0.1 M KCl", "0.1 M KOH, 0.1 M KCl", "0.1 M KOH and KCl", "0.1 M KOH; pH 13", "0.1 M NaOH, pH = 13",
    "0.1 KOH", "KOH", "pH 13", "0.1-0.5 M KOH", "0.1 to 0.5 M KOH", "5 wt% KOH", "0 M KOH", "0,1 M KOH",
    "1e-3 M KOH", "0.1 M phosphate buffer", "0.1 M SYN acid", "0.1 M KOH saturated", "0.1 M mixed KOH",
    "0.1 m KOH", "0.1 MKOH", "0.1 M Ar", "0.1 M KOH (SYNTHETIC)", "", None, 0.1, "0.1 M K", "0.1 M SYN",
])
def test_anything_else_is_not_split(text):
    assert T.electrolyte_split(text) is None


def test_the_parts_must_be_word_for_word_in_the_quote():
    assert T.split_tie_problem("0.1 M KOH", NAME, MEMO_LINES[3]) is None
    assert T.split_tie_problem("0.1 M KOH", CONC, MEMO_LINES[3]) is None
    assert T.split_tie_problem("0.1 mol L-1 KOH", CONC, MEMO_LINES[13]) is None
    assert T.split_tie_problem("0.1 mol·L⁻¹ KOH", CONC, MEMO_LINES[15]) is None
    assert T.split_tie_problem("1 mM NaOH", CONC, MEMO_LINES[5]) is None
    # another number, another unit or another name than the quote's: no tie
    assert T.split_tie_problem("0.2 M KOH", CONC, MEMO_LINES[3])
    assert T.split_tie_problem("0.1 mM KOH", CONC, MEMO_LINES[3])
    assert T.split_tie_problem("0.1 M NaOH", NAME, MEMO_LINES[3])
    assert T.split_tie_problem("0.1 M KOH", NAME, "the synthetic electrolyte was 0.1 M koh")  # the formula's own case
    assert T.split_tie_problem("0.1 M KOH", NAME, "0.1 M KOHX")  # never inside a longer token
    assert T.split_tie_problem("0.1 M KOH", CONC, "10.1 M KOH")  # never inside a longer number
    assert T.split_tie_problem("0.1 M KOH + KCl", NAME, MEMO_LINES[9])  # not a split value at all
    # review I1: the quote states THIS one statement, and no other
    for member in (NAME, CONC):
        assert T.split_tie_problem("0.1 M KOH", member, "0.1 M NaOH was later replaced by 1 M KOH")
        assert T.split_tie_problem("1 M KOH", member, "0,1 M KOH")
        assert T.split_tie_problem("1 M KOH", member, "in -1 M KOH")
        assert T.split_tie_problem("0.1 M KOH", member, MEMO_LINES[9])  # 0.1 M KOH + 0.1 M KCl: never split
        assert T.split_tie_problem("0.1 M KOH", member, "0.1 M KOH, later 0.1 M KOH again") is None  # all agree


# --- the registration --------------------------------------------------------------------------------------------------


def test_the_split_is_registered_at_1_30_0_rule_set_10():
    assert B.FORMAT_VERSION == "1.30.0" == B._VERSION_ORDER[-1] and B.FILL_RULE_SET == 10
    assert B.FILL_ELECTROLYTE_SPLIT_RULE_ID == "isaac.fill.electrolyte_split.v1"
    assert B.FILL_ELECTROLYTE_SPLIT_RULE.startswith(B.FILL_ELECTROLYTE_SPLIT_RULE_ID + ": ")
    assert ". " not in B.FILL_ELECTROLYTE_SPLIT_RULE
    assert "1.30.0" in B.CHANGES_ADDED_IN and B.FILL_ELECTROLYTE_SPLIT_RULE_ID in B.CHANGES_ADDED_IN["1.30.0"]
    # the split names its rule inside a reading rule's fill: the colour is the reading's, so it is no fill rule itself
    assert B.FILL_ELECTROLYTE_SPLIT_RULE_ID not in B.FILL_RULES
    schema = B.bundle_schema()
    split = schema["$defs"]["fill"]["properties"][B.SPLIT_KEY]
    assert split["properties"]["rule_id"]["enum"] == [B.FILL_ELECTROLYTE_SPLIT_RULE_ID]
    assert "1.30.0" in schema["properties"]["format_version"]["enum"]
    assert "1.30.0" in schema["properties"]["format_version"]["description"]
    assert S.FIELD_EXPANSIONS[WHOLE] == B.ELECTROLYTE_MEMBERS == (NAME, CONC)


# --- a stated reading fills both members, green --------------------------------------------------------------------------


def test_a_stated_whole_electrolyte_fills_its_name_and_concentration_green(bdir, src):
    done = _apply(bdir, src, _finding("0.1 M KOH", 3))
    assert done["applied"] and done["quote_check"]["failed"] == 0
    b = M.load(bdir)
    assert B.validate_bundle(b) == []
    name, conc = _value(b, NAME), _value(b, CONC)
    assert _green(name, "KOH") and _green(conc, 0.1)
    [ri] = _readings_of(b, name)
    [rc] = _readings_of(b, conc)
    # the reading is kept as the file gives it, unsplit; the split is the fill's, named in its block
    assert ri["proposed_value"] == rc["proposed_value"] == "0.1 M KOH" and ri["finding_field_path"] == WHOLE
    for o, member in ((name, "name"), (conc, "concentration_M")):
        assert o["fill"][B.SPLIT_KEY] == {"rule_id": B.FILL_ELECTROLYTE_SPLIT_RULE_ID, "field_path": WHOLE,
                                          "value": "0.1 M KOH", "member": member}
    assert name["fill"]["readings"] == [ri["interpretation_id"]] and conc["fill"]["readings"] == [rc["interpretation_id"]]
    # only the runs it names
    assert _unfilled(_value(b, NAME, "run-005")) and _unfilled(_value(b, CONC, "run-005"))
    # neither member is asked for run-004 any more
    targets = {t["id"] for q in Q.consolidate(b)["questions"] for t in q.get("targets") or ()}
    assert _id(name) not in targets and _id(conc) not in targets
    # right after loading, both fills are counted, and as split
    by = done["after_loading"]["by_field"]
    assert by[NAME]["filled_from_reading"] == 1 and by[NAME]["split_from_the_whole"] == 1
    assert by[CONC]["filled_from_reading"] == 1 and by[CONC]["split_from_the_whole"] == 1


@pytest.mark.parametrize("value, line, name, conc", [
    ("1 mM NaOH", 5, "NaOH", 0.001),
    ("0.1 mol L-1 KOH", 13, "KOH", 0.1),
    ("0.1 mol·L⁻¹ KOH", 15, "KOH", 0.1),
])
def test_each_unit_is_read_as_mol_per_litre(bdir, src, value, line, name, conc):
    _apply(bdir, src, _finding(value, line))
    b = M.load(bdir)
    assert _green(_value(b, NAME), name) and _green(_value(b, CONC), conc)
    assert B.validate_bundle(b) == []


def test_an_inferred_whole_electrolyte_fills_both_as_guesses(bdir, src):
    _apply(bdir, src, _finding("0.1 M KOH", 3, strength="inferred"))
    b = M.load(bdir)
    name, conc = _value(b, NAME), _value(b, CONC)
    assert _guess(name, "KOH") and _guess(conc, 0.1)
    assert name["fill"][B.SPLIT_KEY]["member"] == "name" and conc["fill"][B.SPLIT_KEY]["member"] == "concentration_M"
    assert B.value_colour(name["value_state"], name["fill"]["rule_id"]) == B.COLOUR_YELLOW
    assert B.validate_bundle(b) == []


def test_a_split_whose_part_is_not_in_the_quote_does_not_fill(bdir, src):
    _apply(bdir, src, _finding("0.2 M KOH", 3, quote=MEMO_LINES[3]))  # the quote checks, but says 0.1
    b = M.load(bdir)
    assert _unfilled(_value(b, NAME)) and _unfilled(_value(b, CONC))


# --- what is never split -----------------------------------------------------------------------------------------------


@pytest.mark.parametrize("value, line", [("0.1 M KOH + 0.1 M KCl", 9), ("0.1 KOH", 11), ("0.1 M NaOH, pH = 13", 17)])
def test_a_value_that_is_not_one_plain_statement_is_asked_unsplit_as_before(bdir, src, value, line):
    _apply(bdir, src, _finding(value, line))
    b = M.load(bdir)
    ctx = B.fill_context(b)
    for path in (NAME, CONC):
        o = _value(b, path)
        assert _unfilled(o)
        [i] = _readings_of(b, o)
        assert i["proposed_value"] == value and i["finding_field_path"] == WHOLE
        assert B.reading_scope_problem(i, o, path, ctx) == "offered unsplit on several fields (the scientist splits it)"
    targets = {t["id"] for q in Q.consolidate(b)["questions"] for t in q.get("targets") or ()}
    assert _id(_value(b, NAME)) in targets and _id(_value(b, CONC)) in targets


def test_an_unsplit_value_beside_a_split_one_stops_both(bdir, src):
    _apply(bdir, src, _finding("0.1 M KOH", 3), _finding("0.1 M KOH + 0.1 M KCl", 9))
    b = M.load(bdir)
    assert _unfilled(_value(b, NAME)) and _unfilled(_value(b, CONC))


# --- a conflict is never settled by a reading --------------------------------------------------------------------------


def test_a_stated_and_an_inferred_reading_that_disagree_fill_nothing_and_both_are_shown(bdir, src):
    """On a run whose names say no acid / base word (run-007): nothing weighs one over the other, both are asked
    (a run whose names do say one is the file-word rule's, below)."""
    _apply(bdir, src, _finding("0.1 M KOH", 3, runs=(RUN_K,)), _finding("0.5 M H2SO4", 7, runs=(RUN_K,), strength="inferred"))
    b = M.load(bdir)
    name, conc = _value(b, NAME, "run-007"), _value(b, CONC, "run-007")
    assert _unfilled(name) and _unfilled(conc)
    qs = [q for q in Q.consolidate(b)["questions"] if _id(name) in {t["id"] for t in q.get("targets") or ()}]
    assert qs
    said = json.dumps(qs)
    assert "0.1 M KOH" in said and "0.5 M H2SO4" in said


def test_a_disagreement_on_one_member_stops_the_other_too(bdir, src):
    """0.1 M KOH and 0.1 M NaOH agree on the concentration only: neither member fills (one electrolyte, read two ways)."""
    _apply(bdir, src, _finding("0.1 M KOH", 3), _finding("0.1 M NaOH", 19))
    b = M.load(bdir)
    assert _unfilled(_value(b, NAME)) and _unfilled(_value(b, CONC))
    o = _value(b, CONC)
    problem = B.reading_scope_problem(_readings_of(b, o)[0], o, CONC, B.fill_context(b))
    assert problem and "name" in problem


def test_a_reading_of_one_member_that_differs_stops_the_split(bdir, src):
    _apply(bdir, src, _finding("0.1 M KOH", 3), _finding(0.5, 7, path=CONC, quote=MEMO_LINES[7]))
    b = M.load(bdir)
    assert _unfilled(_value(b, NAME)) and _unfilled(_value(b, CONC))


def test_an_agreeing_member_reading_fills_beside_the_split(bdir, src):
    _apply(bdir, src, _finding("0.1 M KOH", 3), _finding("KOH", 3, path=NAME))
    b = M.load(bdir)
    name = _value(b, NAME)
    assert _green(name, "KOH") and len(name["fill"]["readings"]) == 2 and name["fill"][B.SPLIT_KEY]["value"] == "0.1 M KOH"
    assert _green(_value(b, CONC), 0.1)


# --- scope: today's rules ----------------------------------------------------------------------------------------------


def test_a_beamtime_reading_fills_every_run_as_any_beamtime_reading_of_the_electrolyte_does(bdir, src):
    """The electrolyte is no run-level field (``bundle.reading_run_level``): a beamtime reading fills it on every run,
    as a reading of the name itself would (KCl is on neither acid/base list, so no run's file name is checked)."""
    assert not B.reading_run_level(NAME, {"one_sample": False}) and not B.reading_run_level(CONC, {"one_sample": False})
    _apply(bdir, src, _finding("0.1 M KCl", 21, runs=()))
    b = M.load(bdir)
    for r in ("run-001", "run-004", "run-007", "run-009"):
        assert _green(_value(b, NAME, r), "KCl") and _green(_value(b, CONC, r), 0.1)
    assert B.validate_bundle(b) == []


def test_one_dissenting_run_stops_a_whole_beamtime_reading(bdir, src):
    _apply(bdir, src, _finding("0.1 M KCl", 21, runs=()), _finding("0.5 M H2SO4", 23, runs=(RUN_A2,)))
    b = M.load(bdir)
    for r in ("run-001", "run-002", "run-004", "run-007"):
        assert _unfilled(_value(b, NAME, r)) and _unfilled(_value(b, CONC, r))


def test_a_beamtime_base_line_that_acid_named_runs_contradict_fills_none(bdir, src):
    """D6 with the acid / base check: "In ALL experiments we used 0.1 M KOH" is contradicted by the runs whose own file
    names say acid, so the beamtime finding fills NONE of its targets (not even the base runs): asked."""
    _apply(bdir, src, _finding("0.1 M KOH", 3, runs=()))
    b = M.load(bdir)
    for r in ("run-001", "run-004", "run-007"):
        assert _unfilled(_value(b, NAME, r)) and _unfilled(_value(b, CONC, r))


def test_a_reading_bound_to_its_run_by_name_waits_for_the_naming(ungrouped, src):
    _apply(ungrouped, src, _finding("0.1 M KOH", 3))
    b = M.load(ungrouped)
    assert B.naming_check(b) not in B.NAMING_SETTLED
    o = _value(b, NAME)
    assert _unfilled(o) and _unfilled(_value(b, CONC))
    assert "naming" in B.reading_scope_problem(_readings_of(b, o)[0], o, NAME, B.fill_context(b))


# --- a decision always wins ----------------------------------------------------------------------------------------------


def test_the_scientists_answer_replaces_the_fill(bdir, src):
    _apply(bdir, src, _finding("0.1 M KOH", 3))
    b = M.load(bdir)
    M.decide(bdir, target_ids=[_id(_value(b, NAME))], decision="correct", value="KOH", **BY)
    b = M.load(bdir)
    name, conc = _value(b, NAME), _value(b, CONC)
    assert name["value_state"] == B.STATE_SCIENTIST_CONFIRMED and "fill" not in name
    assert _green(conc, 0.1)  # the answer agrees with the other part: it still fills
    M.decide(bdir, target_ids=[_id(conc)], decision="correct", value=0.2, **BY)
    b = M.load(bdir)
    conc = _value(b, CONC)
    assert conc["value_state"] == B.STATE_SCIENTIST_CONFIRMED and "fill" not in conc
    assert B.validate_bundle(b) == []


def test_an_answer_that_differs_from_one_part_stops_the_other(bdir, src):
    _apply(bdir, src, _finding("0.1 M KOH", 3))
    b = M.load(bdir)
    M.decide(bdir, target_ids=[_id(_value(b, CONC))], decision="correct", value=0.2, **BY)
    b = M.load(bdir)
    assert _unfilled(_value(b, NAME))  # the scientist said otherwise about the same statement: the name is asked


# --- the drafts, the review, the page, the in-situ warning ----------------------------------------------------------------


def _confirm_run_group(bdir: Path, run_id: str = "run-004") -> str:
    """The proposed group holding ``run_id`` in a GROUPED bundle (the naming settled), with a processed curve: its id."""
    import hashlib

    b = M.load(bdir)
    run = next(r for r in b["runs"] if r["run_id"] == run_id)
    g = next(g for g in b["record_groups"] if run["run_key"] in g["member_run_keys"])
    (bdir / "processing").mkdir(exist_ok=True)
    spec = bdir / "processing" / "split_norm.txt"
    spec.write_text("# SYNTHETIC\n" + "\n".join(f"{1000 + 5 * i} {min(1.0, i / 10):.3f}" for i in range(21)) + "\n")
    b["processing_results"].append(
        {"result_id": "p1", "group_id": g["group_id"], "protocol_id": "isaac.xas.synthetic", "protocol_version": "0.1",
         "protocol_status": "draft_unreviewed", "source": "isaac_protocol",
         "inputs": [{"source_id": run["scans"][0]["source_id"], "scan": 1, "channel": "vortDT"}],
         "steps": [{"step": "normalize", "params": {}, "outcome": {}, "flags": []}],
         "outputs": {"files": [{"role": "normalized_spectrum", "relative_path": "processing/split_norm.txt",
                                "sha256": hashlib.sha256(spec.read_bytes()).hexdigest()}],
                     "e0_eV": 1012.0, "edge_step": 1.0, "points": 21},
         "qc": {"metrics": {}, "verdict": "pass"}, "comparison": None, "state": "candidate_extracted"})
    M.save_bundle(bdir, b)
    return g["group_id"]


def _answer_the_required(bdir: Path, environment: str = "ex_situ", gid: str = "g1", run_id: str = "run-004") -> None:
    b = M.load(bdir)

    def miss(path, run_id):
        return next(m["value_id"] for m in b["missing_values"] if m["target_field_path"] == path and m["run_id"] == run_id)

    def cand(path, run_id):
        return next(c["candidate_id"] for c in b["candidates"] if c["target_field_path"] == path and c["run_id"] == run_id)

    M.decide(bdir, target_ids=[gid], decision="confirm", value=None, **BY)
    M.decide(bdir, target_ids=["p1"], decision="approve", value=None, qc_status="valid", **BY)
    M.decide(bdir, target_ids=[cand("sample.material.name", run_id)], decision="correct", value="ZZ2 synthetic", **BY)
    M.decide(bdir, target_ids=[cand("system.technique", None)], decision="correct", value="HERFD-XAS", **BY)
    for path, value in [("attribution.produced_by.group", "SYN group"),
                        ("attribution.produced_by.organization", "SYN University")]:
        M.decide(bdir, target_ids=[miss(path, None)], decision="correct", value=value, **BY)
    for path, value in [("sample.sample_form", "pellet"), ("context.environment", environment),
                        ("context.temperature_K", 298.0)]:
        M.decide(bdir, target_ids=[miss(path, run_id)], decision="correct", value=value, **BY)


def _built(bdir: Path, src: Path, *, environment: str = "ex_situ", strength: str = "stated") -> str:
    """run-004 (file name: base; name a candidate with no value, concentration a missing value) in its own confirmed
    group, read "0.1 M KOH" for that run: the group's id, records built."""
    gid = _confirm_run_group(bdir)
    _answer_the_required(bdir, environment, gid)
    _reject_local_starts(bdir, "run-004")
    _apply(bdir, src, _finding("0.1 M KOH", 3, strength=strength))
    R.build_records(bdir)
    return gid


def test_the_draft_carries_both_members_with_the_quote_and_the_split(bdir, src, fake_upstream_env):
    from isaac_records.draft_validator import validate_draft
    from isaac_records.export import export_draft

    gid = _built(bdir, src)
    b = M.load(bdir)
    assert _kind(_value(b, NAME)) == "candidate" and _kind(_value(b, CONC)) == "missing_value"  # the real shape
    assert _green(_value(b, NAME), "KOH") and _green(_value(b, CONC), 0.1)
    draft = json.loads((bdir / "drafts" / f"{gid}.draft.json").read_text())
    for path, value in ((NAME, "KOH"), (CONC, 0.1)):
        env = draft["fields"][path]
        assert env["value"] == value and env["status"] == "inferred"
        [w] = [e for e in env["evidence"] if e.get("method") == "ai_interpretation"]
        assert w["quote"] == MEMO_LINES[3] and w["source_file"] == MEMO and w["locator"] == "line 3"
        [d] = [e for e in env["evidence"] if e.get("source_type") == "derivation"]
        assert d["rule"] == B.FILL_READING_STATED_RULE_ID
        assert d[B.SPLIT_KEY]["rule_id"] == B.FILL_ELECTROLYTE_SPLIT_RULE_ID and d[B.SPLIT_KEY]["value"] == "0.1 M KOH"
        assert d[B.SPLIT_KEY]["rule_text"] == B.FILL_ELECTROLYTE_SPLIT_RULE
        assert "0.1 M KOH" in d["note"] and "split" in d["note"]
    report = validate_draft(draft)
    assert report.ok, report.errors
    result = export_draft(draft, REPO_ROOT)
    assert result.ok, (result.draft_report.errors, result.official_report and result.official_report.errors)
    assert result.record["context"]["electrochemistry"]["electrolyte"] == {"name": "KOH", "concentration_M": 0.1}
    assert B.FILL_ELECTROLYTE_SPLIT_RULE_ID in json.dumps(result.sidecar)


def test_the_end_review_lists_both_with_the_quote(bdir, src):
    _built(bdir, src)
    out = RV.review(bdir)
    rows = {f["path"]: f for f in out["fields"]}
    assert NAME in rows and CONC in rows, sorted(rows)
    for path, value in ((NAME, "KOH"), (CONC, 0.1)):
        [v] = rows[path]["values"]
        assert v["value"] == value and v["rule_id"] == B.FILL_READING_STATED_RULE_ID and v["colour"] == B.COLOUR_GREEN
        assert v["witness"]["quote"] == MEMO_LINES[3]
        assert any("0.1 M KOH" in r["reason"] and "split" in r["reason"] for r in v.get("reasons") or ())
    text = RV.render(out)
    assert "KOH" in text and MEMO_LINES[3] in text


def _portal(record):
    return {"status": "ran", "result": {"valid": True, "errors": [], "warnings": []}, "outcome": "publish", "held": [],
            "verdict": "publish"}


def test_a_split_guess_is_counted_as_a_guess_in_the_review_and_the_final_check(bdir, src, fake_upstream_env):
    gid = _built(bdir, src, strength="inferred")
    out = RV.review(bdir)
    rows = {f["path"]: f for f in out["fields"]}
    for path in (NAME, CONC):
        [v] = rows[path]["values"]
        assert v["kind"] == "guess" and v["colour"] == B.COLOUR_YELLOW and v["witness"]["quote"] == MEMO_LINES[3]
    records = bdir.parent / "records"
    # the corpus's other base runs make run-004's record look like theirs (the local completeness gate holds it): the
    # scientist's export-anyway, as the skill records it
    res = R.export_records(bdir, records, run_portal=_portal, allow_indistinguishable=True, by=WHO)
    assert gid in {r["group_id"] for r in res["exported"]}, res["refused"]
    check = RV.final_check(records, bdir)
    mine = {i["path"]: i for i in check["items"] if i["path"] in (NAME, CONC)}
    assert set(mine) == {NAME, CONC}
    assert (mine[NAME]["value"], mine[CONC]["value"]) == ("KOH", 0.1)
    for i in mine.values():
        assert i["kind"] == "guess" and i["guess"] is True and i["rule_id"] == B.FILL_READING_INFERRED_RULE_ID
        assert i["quote"] == MEMO_LINES[3]
    # each split part is one guess: the count is the items', and the two parts are two of them
    assert check["guesses"] == sum(1 for i in check["items"] if i["kind"] == "guess") >= 2
    assert check["values"] == check["guesses"] + check["deductions"] + check.get("unknown", 0)


def test_the_review_page_shows_the_electrolyte_with_its_quote(bdir, src):
    _built(bdir, src)
    page = RP.render_page(RP.page_data(bdir))
    assert "KOH" in page and "0.1 M KOH from the same synthetic solution" in page


@pytest.mark.parametrize("environment", ["in_situ", "operando"])
def test_an_in_situ_record_whose_electrolyte_is_filled_no_longer_warns_about_it(bdir, src, environment):
    gid = _confirm_run_group(bdir)
    _answer_the_required(bdir, environment, gid)
    _reject_local_starts(bdir, "run-004")
    b = M.load(bdir)
    for path, value in ((B.CONTROL_MODE_PATH, "potentiostatic"), ("context.electrochemistry.cell_type", "h_cell")):
        target = next(m["value_id"] for m in b["missing_values"] if m["target_field_path"] == path and m["run_id"] == "run-004")
        M.decide(bdir, target_ids=[target], decision="correct", value=value, **BY)
    mine = lambda built: [w for w in built.get("warnings") or () if w["code"] == R.IN_SITU_WARNING and w["group_id"] == gid]
    before = mine(R.build_records(bdir))
    assert len(before) == 1 and "electrolyte" in before[0]["text"]
    _apply(bdir, src, _finding("0.1 M KOH", 3))
    assert mine(R.build_records(bdir)) == []  # electrolyte, cell type and control mode all carried
    draft = json.loads((bdir / "drafts" / f"{gid}.draft.json").read_text())
    assert draft["fields"][NAME]["value"] == "KOH" and draft["fields"][CONC]["value"] == 0.1


# --- the real-beamtime shape: a name CANDIDATE (file-name literal only) beside a concentration MISSING VALUE -----------


def _is_the_real_shape(b: dict, run_id: str, word: str) -> None:
    name, conc = _value(b, NAME, run_id), _value(b, CONC, run_id)
    assert _kind(name) == "candidate" and name["value"] is None and name["observed_literals"] == [word]
    assert name["statement_key"] == "electrolyte_or_medium" and name["extracted_state"] == B.STATE_NEEDS_REVIEW
    assert (name["state_basis"]["proposable"], name["readings"]) == (False, [])
    assert _kind(conc) == "missing_value"


def test_the_name_candidate_with_only_a_base_literal_fills_beside_the_concentration_missing_value(bdir, src):
    _is_the_real_shape(M.load(bdir), "run-004", "base")
    _apply(bdir, src, _finding("0.1 M KOH", 3), _finding("1 mM NaOH", 5, runs=(RUN_B2,)))
    b = M.load(bdir)
    assert _green(_value(b, NAME, "run-004"), "KOH") and _green(_value(b, CONC, "run-004"), 0.1)
    assert _green(_value(b, NAME, "run-005"), "NaOH") and _green(_value(b, CONC, "run-005"), 0.001)
    assert B.validate_bundle(b) == []
    # and as a guess, the same
    _apply(bdir, src, _finding("0.1 M KOH", 13, runs=(RUN_B,), strength="inferred"))  # agrees: still green (stated)
    assert _green(_value(M.load(bdir), NAME, "run-004"), "KOH")


def test_an_inferred_split_fills_the_candidate_shape_as_guesses(bdir, src):
    _apply(bdir, src, _finding("0.1 M KOH", 3, strength="inferred"))
    b = M.load(bdir)
    assert _guess(_value(b, NAME), "KOH") and _guess(_value(b, CONC), 0.1)


def test_a_consistent_acid_fills_the_acid_runs_candidate_shape(bdir, src):
    _is_the_real_shape(M.load(bdir), "run-001", "acid")
    _apply(bdir, src, _finding("0.5 M H2SO4", 23, runs=(RUN_A,)))
    b = M.load(bdir)
    assert _green(_value(b, NAME, "run-001"), "H2SO4") and _green(_value(b, CONC, "run-001"), 0.5)


def _strip_fills(b: dict) -> dict:
    """``b`` as a build that never filled the electrolyte left it: no fill on either member, their parser states."""
    out = json.loads(json.dumps(b))
    for o in [*out["candidates"], *out["missing_values"]]:
        if o.get("target_field_path") in (NAME, CONC):
            o.pop("fill", None)
            o.pop("review", None)
            o["value_state"] = o["extracted_state"] if "candidate_id" in o else B.STATE_MISSING
    return out


def test_one_fresh_derivation_fills_both_members_whatever_order_they_are_judged_in(bdir, src):
    """The coordinator's real-beamtime finding (2 Dec 2026): a pairing that asks each member whether the OTHER is already
    filled fills neither on a fresh derivation. The pair is decided from the inputs: ONE derivation of a bundle with no
    fill on either member fills both, and judging the members in either order, each with a fresh context, agrees."""
    _apply(bdir, src, _finding("0.1 M KOH", 3))
    fresh = _strip_fills(M.load(bdir))
    for path in (NAME, CONC):
        assert "fill" not in _value(fresh, path)
    once = B.apply_derivations(json.loads(json.dumps(fresh)))
    assert _green(_value(once, NAME), "KOH") and _green(_value(once, CONC), 0.1)
    assert B.validate_bundle(once) == []
    for order in ((NAME, CONC), (CONC, NAME)):
        ctx = B.fill_context(fresh)
        got = {}
        for path in order:
            o = _value(fresh, path)
            got[path] = B.fill_rule_for(fresh, _kind(o), o, None, ctx)
        assert got[NAME][:2] == (B.FILL_READING_STATED_RULE_ID, "KOH") and got[CONC][:2] == (B.FILL_READING_STATED_RULE_ID, 0.1)
        # a member judged ALONE, with a fresh context and no pairing state, also fills
        for path in order:
            o = _value(fresh, path)
            assert B.fill_rule_for(fresh, _kind(o), o, None, B.fill_context(fresh))[1] == ("KOH" if path == NAME else 0.1)


def test_after_bundle_group_the_fills_appear_without_loading_the_findings_again(ungrouped, src):
    """Before the grouping, a runs-scoped logbook reading waits on the file-name counter question (expected); the write
    `bundle group` makes re-derives every fill, so both members fill then, the findings loaded once."""
    done = _apply(ungrouped, src, _finding("0.1 M KOH", 3))
    b = M.load(ungrouped)
    assert _unfilled(_value(b, NAME)) and _unfilled(_value(b, CONC))
    assert any(M.WAITS_ON_COUNTER in (row.get("why_not_filled") or {}) for row in done["after_loading"]["by_field"].values())
    loaded = len(b["ai_interpretations"])
    M.group(ungrouped)
    b = M.load(ungrouped)
    assert B.naming_check(b) in B.NAMING_SETTLED and len(b["ai_interpretations"]) == loaded
    assert _green(_value(b, NAME), "KOH") and _green(_value(b, CONC), 0.1)


def test_a_refused_pair_names_the_members_own_reason(bdir, src):
    """When one member cannot fill, the other's refusal says WHY that member cannot (so a run's refusal can be read)."""
    b = M.load(bdir)
    M.decide(bdir, target_ids=[_id(_value(b, CONC))], decision="defer", value=None, **BY)
    _apply(bdir, src, _finding("0.1 M KOH", 3))
    b = M.load(bdir)
    o = _value(b, NAME)
    problem = B.split_pair_problem(b, _kind(o), o, NAME, B.fill_context(b))
    assert "concentration" in problem and "deferred" in problem
    by = M.after_loading(b, [_id(o)])["by_field"][NAME]
    assert any("deferred" in why for why in by["why_not_filled"])


# --- a beamtime parser candidate with no value (the logbook's own sentence, not proposable) --------------------------

ALL_KOH = "In ALL synthetic experiments we used 0.1 M KOH from the same synthetic solution"


def _with_beamtime_candidate(b: dict, literal: str, *, proposable=False) -> dict:
    """``b`` with the real beamtime's shape added (coordinator, 2 Dec 2026): a BEAMTIME-scope ``electrolyte_or_medium``
    candidate of the electrolyte name, no value, needs_review, not proposable, its observed literal a logbook
    sentence; and no fill on either member (as a build that never filled them left it)."""
    out = _strip_fills(b)
    model = _value(out, NAME, "run-004")
    memo = next(x for x in out["sources"] if x["relative_path"] == MEMO)
    c = json.loads(json.dumps(model))
    c.update({"candidate_id": "cand-9990", "engine_candidate_id": "shared::electrolyte_or_medium", "run_id": None,
              "scope": "beamtime", "value": None, "observed_literals": [literal], "observed_literals_total": 1,
              "readings": [], "extracted_state": B.STATE_NEEDS_REVIEW, "value_state": B.STATE_NEEDS_REVIEW})
    c["state_basis"] = {**c["state_basis"], "agreement": "single_source", "proposable": proposable,
                        "not_proposable_reason": None if proposable else "a broad claim the corpus contradicts"}
    c.update({"evidence_total": 1, "evidence_truncated": False, "distinct_sources": 1})
    c["evidence"] = [{**c["evidence"][0], "evidence_id": "cand-9990.e001", "source_id": memo["source_id"],
                      "relative_path": MEMO, "locator": "line 3", "literal_value": literal, "locator_kind": "described"}]
    c.pop("fill", None)
    out["candidates"].append(c)
    return out


def test_a_valueless_not_proposable_beamtime_candidate_stating_the_same_electrolyte_lets_the_split_fill(bdir, src):
    _apply(bdir, src, _finding("0.1 M KOH", 3), _finding("1 mM NaOH", 5, runs=(RUN_B2,)))
    fresh = _with_beamtime_candidate(M.load(bdir), ALL_KOH)
    # without the exemption, this candidate is "another file reading of this field ... open (no value)" for every run
    once = B.apply_derivations(json.loads(json.dumps(fresh)))  # ONE derivation, no prior fill on either member
    assert _green(_value(once, NAME, "run-004"), "KOH") and _green(_value(once, CONC, "run-004"), 0.1)
    # the run read NaOH: the sentence names KOH, another electrolyte, so it still stands against NaOH
    assert _unfilled(_value(once, NAME, "run-005")) and _unfilled(_value(once, CONC, "run-005"))
    o = _value(once, NAME, "run-005")
    assert "cand-9990" in B.reading_fill_refusal(once, "candidate", o, B.fill_context(once))


@pytest.mark.parametrize("literal, fills", [
    # another electrolyte, an acid: run-004's own names say base, so the file-word rule takes the KOH (yellow)
    ("the synthetic electrolyte was 0.5 M H2SO4 throughout", "word"),
    ("electrolyte H2SO4 in every synthetic cell", False),                    # a listed formula that is not the reading's
    ("In ALL synthetic experiments we used 0.1 M koh from one batch", True),  # the same words, another case
    # review C1: tolerated only on POSITIVE agreement; anything it cannot read as the same statement still dissents
    ("the synthetic electrolyte was prepared fresh each morning", False),    # states no electrolyte at all
    ("In ALL synthetic experiments we used 0.2 M KOH", False),              # the same name, another concentration
    ("All in 0.5 M sulfuric acid", False),                                  # a word that is not the reading's name
    ("electrolyte: KOH (1 M)", False),                                      # a shape it does not read
    ("In ALL synthetic experiments we used 0.1 M KOH and HCl", False),      # a listed formula of another kind too
])
def test_the_beamtime_candidate_stands_against_the_split_only_when_it_names_another_electrolyte(bdir, src, literal, fills):
    _apply(bdir, src, _finding("0.1 M KOH", 3))
    once = B.apply_derivations(_with_beamtime_candidate(M.load(bdir), literal))
    name, conc = _value(once, NAME, "run-004"), _value(once, CONC, "run-004")
    if fills == "word":
        assert _by_word(name, "KOH") and _by_word(conc, 0.1)
    elif fills:
        assert _green(name, "KOH") and _green(conc, 0.1)
    else:
        assert _unfilled(name) and _unfilled(conc)


@pytest.mark.parametrize("literal, reading", [
    ("All in 0.5 M sulfuric acid", "0.1 M KOH"),
    ("1 M potassium hydroxide", "0.1 M NaOH"),
    ("electrolyte: KOH (1 M)", "0.1 M KOH"),
    ("we used 1 M naoh", "0.1 M NaOH"),
    ("the electrolyte was prepared each morning", "0.1 M KOH"),
])
def test_a_literal_it_cannot_read_as_the_same_statement_is_never_tolerated(literal, reading):
    """Review C1, the reviewer's cases: each of these would have filled GREEN and hidden the disagreement."""
    cand = {"run_id": None, "value": None, "state_basis": {"proposable": False}, "observed_literals": [literal]}
    assert not B.split_tolerates(cand, reading)


def test_the_exemption_is_narrow(bdir, src):
    """A beamtime candidate the engine marks PROPOSABLE still stands against it, and so does the same not-proposable one
    against any reading that is not a runs-scoped split (a reading of the name itself)."""
    _apply(bdir, src, _finding("0.1 M KOH", 3))
    once = B.apply_derivations(_with_beamtime_candidate(M.load(bdir), ALL_KOH, proposable=True))
    assert _unfilled(_value(once, NAME, "run-004")) and _unfilled(_value(once, CONC, "run-004"))
    cand = {"run_id": None, "value": None, "state_basis": {"proposable": False}, "observed_literals": [ALL_KOH]}
    assert B.split_tolerates(cand, "0.1 M KOH") and not B.split_tolerates(cand, "KOH")
    assert not B.split_tolerates({**cand, "run_id": "run-004"}, "0.1 M KOH")
    assert not B.split_tolerates({**cand, "value": "KOH"}, "0.1 M KOH")
    assert T.statements_in(ALL_KOH) == [T.electrolyte_split("0.1 M KOH")]


def test_a_two_solute_quote_never_splits(bdir, src):
    """Review I1 (the reviewer's probe): a reading "0.1 M KOH" quoting "0.1 M KOH + 0.1 M KCl" filled KOH / 0.1 green,
    silently dropping the KCl. Now nothing fills and the bundle stays valid."""
    _apply(bdir, src, _finding("0.1 M KOH", 9))
    b = M.load(bdir)
    assert _unfilled(_value(b, NAME)) and _unfilled(_value(b, CONC))
    assert B.validate_bundle(b) == []


def test_an_inferred_split_whose_quote_does_not_state_it_is_no_guess(bdir, src):
    """Review I2: an inferred "0.1 M KOH" quoting a line that says another electrolyte filled a yellow 0.1 no file
    states. A guess of a split now ties too."""
    _apply(bdir, src, _finding("0.1 M KOH", 19, strength="inferred"))  # the line says 0.1 M NaOH
    b = M.load(bdir)
    for path in (NAME, CONC):
        o = _value(b, path)
        assert _unfilled(o)
        assert "word for word" in str(B.guess_refusal(b, _kind(o), o, B.fill_context(b)))


# --- the acid / base safety check -------------------------------------------------------------------------------------


def test_the_lists_are_small_explicit_and_in_one_place():
    assert {"KOH", "NaOH", "LiOH", "CsOH", "K2CO3"} <= B.CLEAR_BASE_ELECTROLYTES
    assert {"H2SO4", "HClO4", "HCl", "HNO3", "H3PO4"} <= B.CLEAR_ACID_ELECTROLYTES
    assert not B.CLEAR_ACID_ELECTROLYTES & B.CLEAR_BASE_ELECTROLYTES
    assert len(B.CLEAR_ACID_ELECTROLYTES) <= 10 and len(B.CLEAR_BASE_ELECTROLYTES) <= 15
    assert B.FILE_NAME_ACID_WORDS == {"acid", "acidic"} and {"base", "alkaline"} <= B.FILE_NAME_BASE_WORDS
    for solvent in ("NO", "H2O", "H2O2", "CH3OH", "C2H5OH"):  # review M1: a solvent or gas is no electrolyte name
        assert T.electrolyte_split(f"0.1 M {solvent}") is None
    # review M1: one grammar: what the template reads, this reads the same
    from isaac_api.local_import import template as TP

    for text in ("0.5 M H2SO4", "KOH 100 mM", "0.1 mol/L KOH", "1M KOH"):
        got, tp = T.electrolyte_split(text), TP.electrolyte_statement(text)
        assert (got["name"], got["concentration_M"]) == (tp["name"], tp["concentration_M"])
    for name in ("KHCO3", "KCl", "Na2SO4", "K2HPO4"):  # not clearly one or the other: never checked
        assert B.electrolyte_class(name) is None
    # every listed name is one the split can give
    assert all(T.electrolyte_split(f"0.1 M {n}") is not None for n in B.CLEAR_ACID_ELECTROLYTES | B.CLEAR_BASE_ELECTROLYTES)
    assert B.medium_disagreement("KOH", [("acid", "f")])["said"] == "a base"
    assert B.medium_disagreement("H2SO4", [("Base", "f")])["said"] == "an acid"
    assert B.medium_disagreement("KOH", [("base", "f")]) is None and B.medium_disagreement("KCl", [("acid", "f")]) is None


@pytest.mark.parametrize("value, line, run, run_id, word", [
    ("0.1 M KOH", 3, RUN_A, "run-001", "acid"),        # an acid-named run read as a base
    ("0.5 M H2SO4", 23, RUN_B, "run-004", "base"),     # a base-named run read as an acid
])
def test_a_file_name_that_says_the_other_kind_of_medium_stops_both_members(bdir, src, value, line, run, run_id, word):
    _apply(bdir, src, _finding(value, line, runs=(run,)))
    b = M.load(bdir)
    name, conc = _value(b, NAME, run_id), _value(b, CONC, run_id)
    assert _unfilled(name) and _unfilled(conc)
    ctx = B.fill_context(b)
    for o, path in ((name, NAME), (conc, CONC)):
        problem = B.reading_scope_problem(_readings_of(b, o)[0], o, path, ctx)
        assert problem and f"'{word}'" in problem and "neither" in problem
    # the question says the file name's word beside the reading, and asks both members
    qs = [q for q in Q.consolidate(b)["questions"] if {_id(name), _id(conc)} & {t["id"] for t in q.get("targets") or ()}]
    said = [s for q in qs for s in q.get("electrolyte_disagreements") or ()]
    assert said and all(f"says '{word}'" in s and value in s for s in said)
    assert any(f"says '{word}'" in q["text"] for q in qs)
    targets = {t["id"] for q in qs for t in q.get("targets") or ()}
    assert {_id(name), _id(conc)} <= targets


def test_the_review_page_shows_the_file_names_word_beside_the_reading(bdir, src):
    from isaac_api.local_import import review_decisions as RD

    _apply(bdir, src, _finding("0.1 M KOH", 3, runs=(RUN_A,)))
    b = M.load(bdir)
    qs = Q.consolidate(b)["questions"]
    decisions = RD.question_decisions(b, qs, [])
    shown = [e for d in decisions for e in d["evidence"] if e["label"] == "The file name and the reading disagree"]
    assert shown and "says 'acid'" in shown[0]["text"] and "0.1 M KOH" in shown[0]["text"]


def test_a_name_on_neither_list_is_not_checked(bdir, src):
    _apply(bdir, src, _finding("0.1 M KCl", 21, runs=(RUN_A,)))
    b = M.load(bdir)
    assert _green(_value(b, NAME, "run-001"), "KCl") and _green(_value(b, CONC, "run-001"), 0.1)


def test_a_run_with_no_medium_word_is_not_checked(bdir, src):
    _apply(bdir, src, _finding("0.1 M KOH", 3, runs=(RUN_K,)))
    b = M.load(bdir)
    assert _green(_value(b, NAME, "run-007"), "KOH") and _green(_value(b, CONC, "run-007"), 0.1)


# --- both members stop together, across a candidate and a missing value ------------------------------------------------


@pytest.mark.parametrize("hold", [NAME, CONC])
def test_a_deferred_member_stops_the_other_member(bdir, src, hold):
    """The scientist defers ONE member (a decision that states no value): it cannot fill, so the other does not either,
    whichever of the two is the candidate and which the missing value."""
    b = M.load(bdir)
    M.decide(bdir, target_ids=[_id(_value(b, hold))], decision="defer", value=None, **BY)
    _apply(bdir, src, _finding("0.1 M KOH", 3))
    b = M.load(bdir)
    other = CONC if hold == NAME else NAME
    o = _value(b, other)
    assert _unfilled(o) and _unfilled(_value(b, hold))
    ctx = B.fill_context(b)
    problem = B.split_pair_problem(b, _kind(o), o, other, ctx)
    assert problem and "neither part fills" in problem
    # after loading, the reason is said for the member that waits
    assert B.validate_bundle(b) == []


def test_a_conflict_on_the_name_candidate_stops_the_concentration(bdir, src):
    """A disagreement of the sources about the NAME (a conflict naming its candidate) keeps the name asked; before the
    fix the concentration, a missing value, still filled. Now neither does."""
    _apply(bdir, src, _finding("0.1 M KOH", 3))
    b = M.load(bdir)
    name = _value(b, NAME)
    assert _green(name, "KOH") and _green(_value(b, CONC), 0.1)
    b["candidates"][b["candidates"].index(name)]["extracted_state"] = B.STATE_CONFLICTING  # in memory, re-derived
    got = B.apply_derivations(json.loads(json.dumps(b)))
    assert _unfilled(_value(got, NAME)) and _unfilled(_value(got, CONC))


def test_an_open_second_name_reading_of_the_run_stops_the_concentration(bdir, src):
    """Another candidate of the name for the same run with no value (what a second reader of the run's names gives) is
    a dissent of the name: the name is asked, and so the concentration."""
    _apply(bdir, src, _finding("0.1 M KOH", 3))
    b = M.load(bdir)
    name = _value(b, NAME)
    twin = json.loads(json.dumps(name))
    twin["candidate_id"] = "cand-9999"
    twin["engine_candidate_id"] = name["engine_candidate_id"] + "#second"
    for i, e in enumerate(twin["evidence"]):
        e["evidence_id"] = f"cand-9999.e{i + 1:03d}"
    twin.pop("fill", None)
    b["candidates"].append(twin)
    got = B.apply_derivations(json.loads(json.dumps(b)))
    assert _unfilled(next(c for c in got["candidates"] if c["candidate_id"] == name["candidate_id"]))
    assert _unfilled(_value(got, CONC))
    # each says the reason: the name its own (the open second reading), the concentration the name's
    ctx = B.fill_context(got)
    conc = _value(got, CONC)
    problem = B.split_pair_problem(got, "missing_value", conc, CONC, ctx)
    assert "name" in problem and "cand-9999" in problem and "open" in problem
    own = M._why_reading_not_filled(got, ctx, "candidate", name, _readings_of(got, name))
    assert "cand-9999" in own and "open" in own


def test_both_fill_when_nothing_stops_either(bdir, src):
    _apply(bdir, src, _finding("0.1 M KOH", 3))
    b = M.load(bdir)
    ctx = B.fill_context(b)
    for path in (NAME, CONC):
        o = _value(b, path)
        assert B.split_pair_problem(b, _kind(o), o, path, ctx) is None


# --- the run's own logbook section weighed over a beamtime-wide line (isaac.fill.electrolyte_by_section.v1) --------------

NOTES = "2099 SYNTHETIC semantics notes.txt"
GENERAL_KOH = "In ALL synthetic experiments we used 0.1 M KOH from the same synthetic solution"
SECTION_NAOH = "SYNTHETIC: sample 2 ran in 0.1 M NaOH, pH = 13"
SECTION_ACID = "SYNTHETIC: sample 2 was first noted in 0.5 M H2SO4"


@pytest.fixture(scope="module")
def sec_src(tmp_path_factory) -> Path:
    """The corpus with its notes given a GENERAL line before the first Sample heading (KOH for all experiments) and two
    lines in Sample 2's OWN section (NaOH, and an acid note), plus the memo."""
    folder = tmp_path_factory.mktemp("split-sec-src") / (FOLDER + "_Sections")
    shutil.copytree(SEMANTICS, folder)
    notes = folder / NOTES
    lines = notes.read_text(encoding="utf-8-sig").split("\n")
    at = lines.index("SYNTHETIC: held at room temperature throughout")
    lines[at + 1:at + 1] = ["", GENERAL_KOH]
    at = lines.index("Operator: Operator Beta (synthetic)")
    lines[at + 1:at + 1] = [SECTION_NAOH, SECTION_ACID]
    notes.write_text("\ufeff" + "\n".join(lines), encoding="utf-8")
    (folder / MEMO).write_text("\n".join(MEMO_LINES.get(n, f"synthetic memo filler line {n}") for n in range(1, 26))
                               + "\n", encoding="utf-8")
    return folder


def _notes_line(src: Path, text: str) -> int:
    return (src / NOTES).read_text(encoding="utf-8-sig").split("\n").index(text) + 1


@pytest.fixture(scope="module")
def sec_grouped(sec_src, tmp_path_factory) -> Path:
    out = tmp_path_factory.mktemp("split-sec") / "bundle"
    assert cli.main(["import", str(sec_src), "--out", str(out)]) == 0
    M.group(out)
    b = M.load(out)
    assert B.naming_check(b) in B.NAMING_SETTLED
    heads = b["experiment"]["logbook_sections"][0]["heading_lines"]
    assert _notes_line(sec_src, GENERAL_KOH) < min(heads) < _notes_line(sec_src, SECTION_NAOH)  # general / own section
    return out


@pytest.fixture()
def sdir(sec_grouped, tmp_path) -> Path:
    target = tmp_path / "bundle"
    shutil.copytree(sec_grouped, target)
    return target


def _sec_finding(src: Path, value, text: str, *, runs=(RUN_B,), path: str = WHOLE) -> dict:
    return {"field_path": path, "value": value,
            "applies_to": {"scope": "runs", "runs": list(runs)} if runs else {"scope": "experiment"},
            "source": {"path": NOTES, "locator": f"line {_notes_line(src, text)}"}, "quote": text,
            "strength": "stated", "reasoning": "synthetic"}


def _with_general_candidate(b: dict, src: Path) -> dict:
    """The real beamtime's beamtime candidate, citing the notes' general line (no value, not proposable)."""
    out = _with_beamtime_candidate(b, GENERAL_KOH)
    c = out["candidates"][-1]
    notes = next(x for x in out["sources"] if x["relative_path"] == NOTES)
    c["evidence"][0].update({"source_id": notes["source_id"], "relative_path": NOTES,
                             "locator": f"line {_notes_line(src, GENERAL_KOH)}", "literal_value": GENERAL_KOH})
    return out


def _weighed(o: dict, value) -> bool:
    return (o["value_state"] == B.STATE_FILLED and o["fill"]["rule_id"] == B.FILL_ELECTROLYTE_SECTION_RULE_ID
            and o["fill"]["value"] == value)


def test_the_section_rule_is_registered_yellow_a_deduction():
    rule = B.FILL_ELECTROLYTE_SECTION_RULE_ID
    assert rule in B.FILL_RULES and B.FILL_RULE_COLOURS[rule] == B.COLOUR_YELLOW and rule in B.DEDUCTION_RULES
    assert rule not in B.GUESS_RULES and B.value_colour(B.STATE_FILLED, rule) == B.COLOUR_YELLOW
    schema = B.bundle_schema()
    assert rule in schema["$defs"]["fill"]["properties"]["rule_id"]["enum"]
    assert rule in schema["$defs"]["fill"]["properties"][B.WEIGHED_KEY]["properties"]["rule_id"]["enum"]
    assert RV._kind_of(rule) == "deduction" and rule in RV.RULE_WORDS


def test_the_runs_own_section_is_weighed_over_the_beamtime_candidate_yellow_both_members(sdir, sec_src):
    """The real shape: a beamtime candidate (no value, not proposable) whose literal is the general line naming KOH;
    a stated runs-scoped reading "0.1 M NaOH" of Sample 2's OWN section. Both members fill, YELLOW, on one derivation."""
    _apply(sdir, sec_src, _sec_finding(sec_src, "0.1 M NaOH", SECTION_NAOH))
    once = B.apply_derivations(_with_general_candidate(M.load(sdir), sec_src))
    name, conc = _value(once, NAME), _value(once, CONC)
    assert _weighed(name, "NaOH") and _weighed(conc, 0.1)  # both weighed: never one green beside one yellow
    for o in (name, conc):
        assert B.value_colour(o["value_state"], o["fill"]["rule_id"]) == B.COLOUR_YELLOW
        w = o["fill"][B.WEIGHED_KEY]
        assert w["section"]["quote"] == SECTION_NAOH and w["section"]["value"] == "0.1 M NaOH"
        assert f"line {_notes_line(sec_src, SECTION_NAOH)}" in w["section"]["where"]
        assert w["against"] == [{"kind": "candidate", "id": "cand-9990", "said": GENERAL_KOH,
                                 "where": f"{NOTES}, line {_notes_line(sec_src, GENERAL_KOH)}"}]
        assert o["fill"][B.SPLIT_KEY]["value"] == "0.1 M NaOH"
    words = B.weighed_words(name["fill"][B.WEIGHED_KEY])
    assert "0.1 M NaOH" in words and "0.1 M KOH" in words and words.endswith("I used the section.")
    assert B.validate_bundle(once) == []


def test_a_beamtime_scoped_reading_of_the_general_line_is_weighed_the_same(sdir, sec_src):
    _apply(sdir, sec_src, _sec_finding(sec_src, "0.1 M KOH", GENERAL_KOH, runs=()),
           _sec_finding(sec_src, "0.1 M NaOH", SECTION_NAOH))
    b = M.load(sdir)
    name, conc = _value(b, NAME), _value(b, CONC)
    assert _weighed(name, "NaOH") and _weighed(conc, 0.1)
    against = name["fill"][B.WEIGHED_KEY]["against"]
    assert against and all(a["kind"] == "reading" and a["said"] == GENERAL_KOH for a in against)
    # review M4: each set-aside reading as it was checked
    shas = {i["interpretation_id"]: i["quote_check"]["reading_sha256"] for i in b["ai_interpretations"]}
    assert all(a["reading_sha256"] == shas[a["id"]] for a in against)
    assert B.validate_bundle(b) == []
    # the beamtime line fills no other run either: it is contradicted (D6), so it is asked there
    assert _unfilled(_value(b, NAME, "run-007")) and _unfilled(_value(b, CONC, "run-007"))


def test_a_runs_scoped_reading_of_the_general_line_is_beamtime_wide_too(sdir, sec_src):
    """DEC-107: a reading of a line before any section is about the whole beamtime, even scoped to these runs."""
    _apply(sdir, sec_src, _sec_finding(sec_src, "0.1 M KOH", GENERAL_KOH), _sec_finding(sec_src, "0.1 M NaOH", SECTION_NAOH))
    b = M.load(sdir)
    assert _weighed(_value(b, NAME), "NaOH") and _weighed(_value(b, CONC), 0.1)


def test_a_section_line_scoped_to_another_samples_run_is_not_its_own_section(sdir, sec_src):
    """Review I3 (the reviewer's probe): Sample 2's section line, scoped by the reader to a Sample 3 run (run-007),
    filled run-007. Its section names ZZ2, not run-007's sample: not weighed, nothing fills."""
    _apply(sdir, sec_src, _sec_finding(sec_src, "0.1 M NaOH", SECTION_NAOH, runs=(RUN_K,)))
    once = B.apply_derivations(_with_general_candidate(M.load(sdir), sec_src))
    for path in (NAME, CONC):
        assert _unfilled(_value(once, path, "run-007"))


def test_a_finding_over_runs_of_several_samples_is_no_ones_section(sdir, sec_src):
    _apply(sdir, sec_src, _sec_finding(sec_src, "0.1 M NaOH", SECTION_NAOH, runs=(RUN_B, RUN_K)))
    once = B.apply_derivations(_with_general_candidate(M.load(sdir), sec_src))
    for rid in ("run-004", "run-007"):
        assert _unfilled(_value(once, NAME, rid)) and _unfilled(_value(once, CONC, rid))


def test_the_import_keeps_each_headings_text(sec_grouped):
    b = M.load(sec_grouped)
    [section] = b["experiment"]["logbook_sections"]
    assert [h["text"] for h in section["headings"]][:2] == ["Sample 1 ZZ1 in acid", "Sample 2 ZZ2 in base"]
    assert [h["line"] for h in section["headings"]] == section["heading_lines"]


def test_a_quote_must_sit_inside_one_section_in_every_file(sdir, sec_src, monkeypatch):
    """Review M3: every file and line a quote check names must pass, and a quote running into the next section does
    not; a bundle with no heading texts has no own section."""
    _apply(sdir, sec_src, _sec_finding(sec_src, "0.1 M NaOH", SECTION_NAOH))
    b = M.load(sdir)
    ctx = B.fill_context(b)
    [i] = _readings_of(b, _value(b, NAME))
    assert B.own_section_reading(i, ctx, "run-004") and not B.own_section_reading(i, ctx, "run-007")
    monkeypatch.setattr(B, "reading_quote_problem", lambda *_a, **_k: None)  # the lines below are edited by hand
    heads = sorted(h["line"] for h in b["experiment"]["logbook_sections"][0]["headings"])
    f = dict(i["quote_check"]["files"][0])
    across = {**i, "quote_check": {**i["quote_check"], "files": [{**f, "lines": [heads[1] + 2, heads[2] + 1]}]}}
    assert not B.own_section_reading(across, ctx, "run-004")
    twice = {**i, "quote_check": {**i["quote_check"], "files": [f, {**f, "lines": [heads[0] + 2, heads[0] + 2]}]}}
    assert not B.own_section_reading(twice, ctx, "run-004")  # a second place, in Sample 1's section
    assert not B.own_section_reading(i, {**ctx, "section_headings": {}}, "run-004")


def test_a_reading_not_from_the_runs_own_section_keeps_being_blocked(sdir, sec_src):
    _apply(sdir, sec_src, _finding("0.1 M NaOH", 19))  # the memo: no sample sections
    once = B.apply_derivations(_with_general_candidate(M.load(sdir), sec_src))
    assert _unfilled(_value(once, NAME)) and _unfilled(_value(once, CONC))


def test_something_of_the_run_itself_against_the_section_keeps_it_asked(sdir, sec_src):
    """Only beamtime-wide things are weighed: a reading of the run's own name (here from the memo) that differs is no
    beamtime-wide line, so nothing fills."""
    _apply(sdir, sec_src, _sec_finding(sec_src, "0.1 M NaOH", SECTION_NAOH),
           _finding("KOH", 3, path=NAME, runs=(RUN_B,)))
    once = B.apply_derivations(_with_general_candidate(M.load(sdir), sec_src))
    assert _unfilled(_value(once, NAME)) and _unfilled(_value(once, CONC))


def test_the_acid_base_check_still_applies_to_a_section(sdir, sec_src):
    _apply(sdir, sec_src, _sec_finding(sec_src, "0.5 M H2SO4", SECTION_ACID))  # a base-named run, an acid in its section
    once = B.apply_derivations(_with_general_candidate(M.load(sdir), sec_src))
    assert _unfilled(_value(once, NAME)) and _unfilled(_value(once, CONC))


def test_an_agreeing_general_line_leaves_the_section_green(sdir, sec_src):
    """Nothing is weighed when the general line agrees (the run reads KOH too): the stated rule fills, green."""
    _apply(sdir, sec_src, _sec_finding(sec_src, "0.1 M KOH", GENERAL_KOH))
    once = B.apply_derivations(_with_general_candidate(M.load(sdir), sec_src))
    # a reading of the general line itself is no section: green only by the stated rule, beside a tolerated candidate
    name = _value(once, NAME)
    assert name["fill"]["rule_id"] == B.FILL_READING_STATED_RULE_ID and name["fill"]["value"] == "KOH"


def test_the_review_lists_the_weighed_values_as_deductions_with_the_disagreement(sdir, sec_src):
    gid = _confirm_run_group(sdir)
    _answer_the_required(sdir, "ex_situ", gid)
    _reject_local_starts(sdir, "run-004")
    _apply(sdir, sec_src, _sec_finding(sec_src, "0.1 M KOH", GENERAL_KOH, runs=()),
           _sec_finding(sec_src, "0.1 M NaOH", SECTION_NAOH))
    R.build_records(sdir)
    draft = json.loads((sdir / "drafts" / f"{gid}.draft.json").read_text())
    for path, value in ((NAME, "NaOH"), (CONC, 0.1)):
        env = draft["fields"][path]
        assert env["value"] == value and env["status"] == "inferred" and B.evidence_colour(env["evidence"]) == "yellow"
        [d] = [e for e in env["evidence"] if e.get("source_type") == "derivation"]
        assert d["rule"] == B.FILL_ELECTROLYTE_SECTION_RULE_ID and "I used the section" in d["note"]
        assert d[B.WEIGHED_KEY]["section"]["quote"] == SECTION_NAOH and not d.get("guess")
    out = RV.review(sdir)
    rows = {f["path"]: f for f in out["fields"]}
    for path in (NAME, CONC):
        [v] = [v for v in rows[path]["values"] if v["rule_id"] == B.FILL_ELECTROLYTE_SECTION_RULE_ID]
        assert v["kind"] == "deduction" and v["colour"] == B.COLOUR_YELLOW and v["witness"]["quote"] == SECTION_NAOH
        said = " ".join(r["reason"] for r in v.get("reasons") or ())
        assert "0.1 M NaOH" in said and "0.1 M KOH" in said and "I used the section" in said
    text = RV.render(out)
    assert "I used the section" in text
    page = RP.render_page(RP.page_data(sdir))
    assert "I used the section" in page


# --- the run's own file names' acid / base word weighed between two readings (isaac.fill.electrolyte_by_file_word.v1) ----


def _by_word(o: dict, value) -> bool:
    return (o["value_state"] == B.STATE_FILLED and o["fill"]["rule_id"] == B.FILL_ELECTROLYTE_FILE_WORD_RULE_ID
            and o["fill"]["value"] == value)


def test_the_file_word_rule_is_registered_yellow_a_deduction():
    rule = B.FILL_ELECTROLYTE_FILE_WORD_RULE_ID
    assert rule in B.FILL_RULES and B.FILL_RULE_COLOURS[rule] == B.COLOUR_YELLOW and rule in B.DEDUCTION_RULES
    schema = B.bundle_schema()
    assert rule in schema["$defs"]["fill"]["properties"]["rule_id"]["enum"]
    assert rule in schema["$defs"]["fill"]["properties"][B.WEIGHED_KEY]["properties"]["rule_id"]["enum"]
    assert RV._kind_of(rule) == "deduction" and rule in RV.RULE_WORDS


def test_an_acid_run_with_a_stated_base_and_an_inferred_acid_takes_the_acid_yellow(bdir, src):
    """The real acid runs' shape: a stated "0.1 M KOH" from the general line and an inferred "0.5 M H2SO4" from a
    preparation line; the run's own file names say acid. The H2SO4 fills both members, yellow, with both quotes and the
    file word said."""
    _apply(bdir, src, _finding("0.1 M KOH", 3, runs=(RUN_A,)), _finding("0.5 M H2SO4", 7, runs=(RUN_A,), strength="inferred"))
    b = M.load(bdir)
    name, conc = _value(b, NAME, "run-001"), _value(b, CONC, "run-001")
    assert _by_word(name, "H2SO4") and _by_word(conc, 0.5)
    for o in (name, conc):
        assert B.value_colour(o["value_state"], o["fill"]["rule_id"]) == B.COLOUR_YELLOW
        w = o["fill"][B.WEIGHED_KEY]
        assert w["word"]["word"] == "acid" and RUN_A in w["word"]["file"]
        assert w["section"]["quote"] == MEMO_LINES[7] and [a["said"] for a in w["against"]] == [MEMO_LINES[3]]
        assert w["against"][0]["reading_sha256"]
    words = B.weighed_words(name["fill"][B.WEIGHED_KEY])
    assert "\u201cacid\u201d" in words and "0.1 M KOH" in words and "0.5 M H2SO4" in words and words.endswith(
        "I used the H2SO4.")
    assert B.validate_bundle(b) == []
    # only the run whose names say it: run-002 is acid too but read nothing, run-004's names say base
    assert _unfilled(_value(b, NAME, "run-002"))


def test_a_base_run_with_a_stated_base_and_an_inferred_acid_takes_the_base(bdir, src):
    _apply(bdir, src, _finding("0.1 M KOH", 3), _finding("0.5 M H2SO4", 7, strength="inferred"))
    b = M.load(bdir)
    assert _by_word(_value(b, NAME), "KOH") and _by_word(_value(b, CONC), 0.1)


def test_the_beamtime_candidate_alone_against_an_acid_reading_is_weighed_too(bdir, src):
    _apply(bdir, src, _finding("0.5 M H2SO4", 7, runs=(RUN_A,), strength="inferred"))
    once = B.apply_derivations(_with_beamtime_candidate(M.load(bdir), ALL_KOH))
    name = _value(once, NAME, "run-001")
    assert _by_word(name, "H2SO4") and _by_word(_value(once, CONC, "run-001"), 0.5)
    assert [a["kind"] for a in name["fill"][B.WEIGHED_KEY]["against"]] == ["candidate"]


@pytest.mark.parametrize("findings", [
    # the agreeing reading fails its own tie (its line says 0.1 M NaOH): never
    lambda: [_finding("0.1 M KOH", 3, runs=(RUN_A,)), _finding("0.5 M H2SO4", 19, runs=(RUN_A,), strength="inferred")],
    # both readings are of the file word's kind: the word decides nothing
    lambda: [_finding("0.1 M KOH", 3), _finding("0.1 M NaOH", 19, strength="inferred")],
    # a third electrolyte of no clear kind
    lambda: [_finding("0.1 M KOH", 3, runs=(RUN_A,)), _finding("0.5 M H2SO4", 7, runs=(RUN_A,), strength="inferred"),
             _finding("0.1 M KCl", 21, runs=(RUN_A,), strength="inferred")],
])
def test_the_file_word_decides_only_one_agreeing_reading_against_contradicted_ones(bdir, src, findings):
    _apply(bdir, src, *findings())
    b = M.load(bdir)
    for rid in ("run-001", "run-004"):
        for path in (NAME, CONC):
            assert (_value(b, path, rid).get("fill") or {}).get("rule_id") != B.FILL_ELECTROLYTE_FILE_WORD_RULE_ID


def test_an_answer_still_wins_over_the_file_word(bdir, src):
    b = M.load(bdir)
    M.decide(bdir, target_ids=[_id(_value(b, CONC, "run-001"))], decision="correct", value=0.1, **BY)
    _apply(bdir, src, _finding("0.1 M KOH", 3, runs=(RUN_A,)), _finding("0.5 M H2SO4", 7, runs=(RUN_A,), strength="inferred"))
    b = M.load(bdir)
    assert _unfilled(_value(b, NAME, "run-001"))  # the answer says 0.1, not the H2SO4's 0.5: the name stays asked


def test_the_review_says_the_file_word_and_both_lines(bdir, src):
    gid = _confirm_run_group(bdir, "run-001")
    _answer_the_required(bdir, "ex_situ", gid, run_id="run-001")
    _reject_local_starts(bdir, "run-001")
    _apply(bdir, src, _finding("0.1 M KOH", 3, runs=(RUN_A,)), _finding("0.5 M H2SO4", 7, runs=(RUN_A,), strength="inferred"))
    R.build_records(bdir)
    out = RV.review(bdir)
    rows = {f["path"]: f for f in out["fields"]}
    [v] = [v for v in rows[NAME]["values"] if v["rule_id"] == B.FILL_ELECTROLYTE_FILE_WORD_RULE_ID]
    assert v["kind"] == "deduction" and v["value"] == "H2SO4" and v["witness"]["quote"] == MEMO_LINES[7]
    said = " ".join(r["reason"] for r in v.get("reasons") or ())
    assert "acid" in said and "0.1 M KOH" in said and "I used the H2SO4" in said
    draft = json.loads((bdir / "drafts" / f"{gid}.draft.json").read_text())
    [d] = [e for e in draft["fields"][NAME]["evidence"] if e.get("source_type") == "derivation"]
    assert d["rule"] == B.FILL_ELECTROLYTE_FILE_WORD_RULE_ID and "I used the H2SO4" in d["note"]


# --- an older bundle ----------------------------------------------------------------------------------------------------


def test_a_rule_set_9_bundle_holding_an_unsplit_reading_is_stale_and_its_next_write_fills_it(bdir, src):
    _apply(bdir, src, _finding("0.1 M KOH", 3))
    b = M.load(bdir)
    # as a 1.29.0 build left it: the reading loaded, nothing filled
    for path in (NAME, CONC):
        o = _value(b, path)
        o.pop("fill", None)
        o["value_state"] = B.STATE_NEEDS_REVIEW if _kind(o) == "candidate" else B.STATE_MISSING
    b["fill_rule_set"], b["format_version"] = 9, "1.29.0"
    assert B.fill_rule_set_stale(b)
    M.save_bundle(bdir, b)
    M.decide(bdir, target_ids=[_id(_value(M.load(bdir), "context.temperature_K"))], decision="correct", value=298.0, **BY)
    saved = M.load(bdir)
    assert saved["fill_rule_set"] == 10 and saved["format_version"] == "1.30.0" and B.validate_bundle(saved) == []
    assert _green(_value(saved, NAME), "KOH") and _green(_value(saved, CONC), 0.1)


# --- the coordinator's real-beamtime audit of 2 Dec 2026 (synthetic reproductions of its two shapes) --------------------


def _section_head_above(b: dict, line: int) -> dict:
    return max((h for h in b["experiment"]["logbook_sections"][0]["headings"] if h["line"] < line), key=lambda h: h["line"])


@pytest.mark.parametrize("heading, token, fills", [
    ("Sample 7", "07", True),  # the real shape: a heading with no code, the sample's electrode number zero-padded
    ("Sample 7", "7", True),
    ("Sample 07", "7", True),
    ("Sample 1", "10", False),  # a number is never a part of another number
    ("Sample 1", "11", False),
    ("Sample 7", "17", False),
    ("Sample 7", "70", False),
    ("Sample 7 ZZ9 in base", "07", False),  # a heading naming its own code is matched by the code only
    ("Sample 7b", "07", False),  # a sub-sample, a decimal or several numbers name no one sample
    ("Sample 7.5", "07", False),
    ("Sample 7 and 8", "07", False),
    ("Sample 7, 8", "07", False),
    ("Sample 7-9", "07", False),
    ("Sample 7", None, False),  # no electrode number in the names
])
def test_a_heading_with_only_a_sample_number_is_the_section_of_the_runs_with_that_sample_number(
        sdir, sec_src, heading, token, fills):
    """Audit 1 (real shape): headings "Sample 1 JK3 in acid" … "Sample 7", "Sample 8"; a run whose sample's electrode
    number (group token) is "07" read "0.1 M NaOH, pH = 13" inside Sample 7's section, against the beamtime's
    "In ALL experiments we used 0.1 M KOH …". The section rule fills it: the heading's NUMBER is the sample's group
    token, leading zeros ignored, never a part of another number."""
    _apply(sdir, sec_src, _sec_finding(sec_src, "0.1 M NaOH", SECTION_NAOH))
    b = _with_general_candidate(M.load(sdir), sec_src)
    _section_head_above(b, _notes_line(sec_src, SECTION_NAOH))["text"] = heading
    run = next(r for r in b["runs"] if r["run_id"] == "run-004")
    run["group_token"] = token
    next(s for s in b["samples"] if s["sample_id"] == run["sample_id"])["group_token"] = token
    assert B.naming_check(b) in B.NAMING_SETTLED
    once = B.apply_derivations(b)
    name, conc = _value(once, NAME), _value(once, CONC)
    if fills:
        assert _weighed(name, "NaOH") and _weighed(conc, 0.1)
    else:
        assert _unfilled(name) and _unfilled(conc)


def test_the_heading_number_is_the_sample_group_token_not_its_sort_position(sdir, sec_src):
    """Review of loop 1: ``sample-NN`` is only the group's position after sorting, so electrode numbers 01, 03, 05 give
    sample-03 to electrode 05. A "Sample 3" heading is NOT electrode 05's section; a "Sample 5" heading is."""
    _apply(sdir, sec_src, _sec_finding(sec_src, "0.1 M NaOH", SECTION_NAOH))
    for heading, fills in (("Sample 3", False), ("Sample 5", True)):
        b = _with_general_candidate(M.load(sdir), sec_src)
        _section_head_above(b, _notes_line(sec_src, SECTION_NAOH))["text"] = heading
        run = next(r for r in b["runs"] if r["run_id"] == "run-004")
        sample = next(s for s in b["samples"] if s["sample_id"] == run["sample_id"])
        old_id = sample["sample_id"]
        for r in b["runs"]:
            if r.get("sample_id") == old_id:
                r["sample_id"] = "sample-03"
        sample["sample_id"], sample["group_token"] = "sample-03", "05"
        for r in b["runs"]:
            if r.get("sample_id") == "sample-03":
                r["group_token"] = "05"
        once = B.apply_derivations(b)
        name = _value(once, NAME)
        assert _weighed(name, "NaOH") if fills else _unfilled(name), heading


def test_a_heading_number_needs_the_naming_settled(sdir, sec_src, monkeypatch):
    """The group token is read by its position in the file name: before the naming is settled it binds no section."""
    _apply(sdir, sec_src, _sec_finding(sec_src, "0.1 M NaOH", SECTION_NAOH))
    b = _with_general_candidate(M.load(sdir), sec_src)
    _section_head_above(b, _notes_line(sec_src, SECTION_NAOH))["text"] = "Sample 7"
    run = next(r for r in b["runs"] if r["run_id"] == "run-004")
    run["group_token"] = "07"
    next(s for s in b["samples"] if s["sample_id"] == run["sample_id"])["group_token"] = "07"
    monkeypatch.setattr(B, "naming_check", lambda bundle: "counter_question_open")
    assert _unfilled(_value(B.apply_derivations(b), NAME))


def test_the_section_number_is_read_from_the_heading_and_the_group_token_only():
    assert B.heading_sample_number("Sample 7") == 7 and B.heading_sample_number("Sample 07 (bad)") == 7
    assert B.heading_sample_number("Sample 6 JK1 in base (bad)") == 6 and B.heading_sample_number("Notes") is None
    assert B.heading_sample_number("Sample 7 - in base") == 7
    for several in ("Sample 7b", "Sample 1.5", "Sample 7 and 8", "Samples 7, 8", "Sample 7/8", "Sample 7 to 9"):
        assert B.heading_sample_number(several) is None, several
    assert B.sample_token_number("07") == 7 and B.sample_token_number("10") == 10
    assert B.sample_token_number("ZZ2") is None and B.sample_token_number(None) is None


PREP_ACID = "SYNTHETIC: Fill cell with working solution (25 mL of 0.5 M H2SO4)"


def test_a_statement_closed_by_a_bracket_is_one_statement():
    """Audit 2: "(25 mL of 0.5 M H2SO4)" states 0.5 M H2SO4; the bracket closing the aside is no part of the word, and
    "25 mL" is no concentration. A formula's own brackets stay."""
    assert T.statement_mentions(PREP_ACID) == [{"word": "H2SO4", "number": "0.5", "unit": "M", "concentration_M": 0.5}]
    assert T.statements_in(PREP_ACID) == [T.electrolyte_split("0.5 M H2SO4")]
    assert T.split_tie_problem("0.5 M H2SO4", NAME, PREP_ACID) is None
    assert T.split_tie_problem("0.5 M H2SO4", CONC, PREP_ACID) is None
    assert [m["word"] for m in T.statement_mentions("(0.01 M Ca(OH)2)")] == ["Ca(OH)2"]
    assert [m["word"] for m in T.statement_mentions("0.01 M Ca(OH)2")] == ["Ca(OH)2"]


@pytest.fixture(scope="module")
def prep_src(sec_src, tmp_path_factory) -> Path:
    """The sectioned notes with a PREPARATION line before the first Sample heading, beside the general KOH line."""
    folder = tmp_path_factory.mktemp("split-prep-src") / (FOLDER + "_Prep")
    shutil.copytree(sec_src, folder)
    notes = folder / NOTES
    lines = notes.read_text(encoding="utf-8-sig").split("\n")
    at = lines.index(GENERAL_KOH)
    lines[at:at] = [PREP_ACID, ""]
    notes.write_text("﻿" + "\n".join(lines), encoding="utf-8")
    return folder


@pytest.fixture(scope="module")
def prep_grouped(prep_src, tmp_path_factory) -> Path:
    out = tmp_path_factory.mktemp("split-prep") / "bundle"
    assert cli.main(["import", str(prep_src), "--out", str(out)]) == 0
    M.group(out)
    heads = M.load(out)["experiment"]["logbook_sections"][0]["heading_lines"]
    assert _notes_line(prep_src, PREP_ACID) < _notes_line(prep_src, GENERAL_KOH) < min(heads)  # both general lines
    return out


@pytest.fixture()
def pdir(prep_grouped, tmp_path) -> Path:
    target = tmp_path / "bundle"
    shutil.copytree(prep_grouped, target)
    return target


def test_an_acid_run_reading_the_general_koh_and_an_acid_preparation_line_takes_the_acid_by_its_file_word(pdir, prep_src):
    """Audit 2 (real shape): an acid-named run (its name a candidate whose only literal is "acid", its concentration a
    missing value) read on BOTH members: stated "0.1 M KOH" from the general line and inferred "0.5 M H2SO4" from a
    preparation step ("… (25 mL of 0.5 M H2SO4)"), both before the first heading, beside the beamtime candidate naming
    KOH. The file word fills H2SO4 / 0.5, yellow."""
    _is_the_real_shape(M.load(pdir), "run-001", "acid")
    _apply(pdir, prep_src, _sec_finding(prep_src, "0.1 M KOH", GENERAL_KOH, runs=(RUN_A,)),
           {**_sec_finding(prep_src, "0.5 M H2SO4", PREP_ACID, runs=(RUN_A,)), "strength": "inferred"})
    b = _with_general_candidate(M.load(pdir), prep_src)
    once = B.apply_derivations(b)
    name, conc = _value(once, NAME, "run-001"), _value(once, CONC, "run-001")
    assert _by_word(name, "H2SO4") and _by_word(conc, 0.5)
    w = name["fill"][B.WEIGHED_KEY]
    assert w["word"]["word"] == "acid" and w["section"]["quote"] == PREP_ACID
    assert {a["said"] for a in w["against"]} == {GENERAL_KOH}
    assert B.validate_bundle(once) == []


def test_when_the_file_word_rule_refuses_the_reason_is_its_own(pdir, prep_src):
    """Audit 2: when the file-word rule was tried (the run's names say acid, a reading names a base) and refused,
    `after_loading` says the rule's own reason (here: the acid reading's quote does not state it), never only the
    acid / base check of the other reading."""
    _apply(pdir, prep_src, _sec_finding(prep_src, "0.1 M KOH", GENERAL_KOH, runs=(RUN_A,)),
           {**_sec_finding(prep_src, "0.5 M H2SO4", GENERAL_KOH, runs=(RUN_A,)), "strength": "inferred"})
    b = M.load(pdir)
    name = _value(b, NAME, "run-001")
    assert _unfilled(name)
    ctx = B.fill_context(b)
    refusal = B.file_word_refusal(b, _kind(name), name, ctx)
    assert refusal and "\u201cacid\u201d" in refusal and "H2SO4" in refusal and "word for word" in refusal
    by = M.after_loading(b, [_id(name)])["by_field"][NAME]
    assert any(B.FILL_ELECTROLYTE_FILE_WORD_RULE_ID in why and refusal in why for why in by["why_not_filled"]), by
    # not tried: a run whose names give no acid / base word
    k = _value(b, NAME, "run-007")
    assert B.file_word_refusal(b, _kind(k), k, ctx) is None


@pytest.mark.parametrize("quote, second", [
    ("0.1 M KOH/NaOH mix", "NaOH"),
    ("0.1 M KOH + KCl", "KCl"),
    ("0.1 M KOH and NaOH", "NaOH"),
    ("NaOH/KOH 0.1 M", "NaOH"),
    ("In ALL experiments we used 0.1 M KOH from Sigma", None),
    ("0.1 M KOH, pH = 13", None),
    ("0.1 M KOH and water", None),
    ("fill with 0.1 M KOH, purged with Ar", None),
])
def test_a_quote_joining_a_second_solute_is_never_split(quote, second):
    """Review of loop 1: a two-solute quote ("0.1 M KOH/NaOH mix") read only the first formula, so a "0.1 M KOH"
    reading tied and filled green. A formula joined to it by "/", "+", "&", ",", "and", "with" or "plus" refuses."""
    from isaac_api.local_import.reading_tie import second_solute, split_tie_problem

    assert second_solute(quote, "KOH") == second
    for path in (NAME, CONC):
        problem = split_tie_problem("0.1 M KOH", path, quote)
        assert (problem is not None and "second solute" in problem) if second else problem is None, (quote, path)
