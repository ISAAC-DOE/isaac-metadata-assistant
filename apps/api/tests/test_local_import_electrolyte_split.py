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
  review and the review page show them; an in-situ record whose electrolyte is now filled no longer warns about it.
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
RUN1 = "01_01_ZZ1_acid_after500Cycling_filter10_100mV"
RUN2 = "02_01_ZZ1_acid_after500Cycling_filter10_200mV"
WHOLE = "context.electrochemistry.electrolyte"
NAME = "context.electrochemistry.electrolyte.name"
CONC = "context.electrochemistry.electrolyte.concentration_M"

#: The invented memo: each quote below is on the line named (1-based).
MEMO_LINES = {
    1: "# SYNTHETIC FIXTURE -- NOT INSTRUMENT OUTPUT. Every value below is invented.",
    3: "In ALL synthetic experiments we used 0.1 M KOH from the same synthetic solution",
    5: "the synthetic acid runs were measured in 1 mM NaOH (SYNTHETIC)",
    7: "the synthetic cell held 0.5 M H2SO4 for the acid runs (SYNTHETIC)",
    9: "the synthetic electrolyte was 0.1 M KOH + 0.1 M KCl",
    11: "the synthetic electrolyte was 0.1 KOH (SYNTHETIC)",
    13: "synthetic runs used 0.1 mol L-1 KOH",
    15: "synthetic runs used 0.1 mol·L⁻¹ KOH",
    17: "the synthetic electrolyte, 0.1 M NaOH, pH = 13",
    19: "the synthetic electrolyte was 0.1 M NaOH (SYNTHETIC)",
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
    (folder / MEMO).write_text("\n".join(MEMO_LINES.get(n, f"synthetic memo filler line {n}") for n in range(1, 22))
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


def _finding(value, line: int, *, path: str = WHOLE, runs=(RUN1,), strength="stated", quote: str | None = None) -> dict:
    return {"field_path": path, "value": value,
            "applies_to": {"scope": "runs", "runs": list(runs)} if runs else {"scope": "experiment"},
            "source": {"path": MEMO, "locator": f"line {line}"},
            "quote": quote if quote is not None else MEMO_LINES[line], "strength": strength, "reasoning": "synthetic"}


def _apply(bdir: Path, src: Path, *findings) -> dict:
    return M.annotate_from_readings(bdir, {"format": S.READINGS_FORMAT, "findings": list(findings)}, model_id=MODEL,
                                    apply=True, root=src)


def _value(b: dict, path: str, run_id: str = "run-001") -> dict:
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
    assert _unfilled(_value(b, NAME, "run-002")) and _unfilled(_value(b, CONC, "run-002"))
    # neither member is asked for run-001 any more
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
    _apply(bdir, src, _finding("0.1 M KOH", 3), _finding("0.5 M H2SO4", 7, strength="inferred"))
    b = M.load(bdir)
    name, conc = _value(b, NAME), _value(b, CONC)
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
    as an unsplit-free reading of the name would."""
    assert not B.reading_run_level(NAME, {"one_sample": False}) and not B.reading_run_level(CONC, {"one_sample": False})
    _apply(bdir, src, _finding("0.1 M KOH", 3, runs=()))
    b = M.load(bdir)
    for r in ("run-001", "run-004", "run-007", "run-009"):
        assert _green(_value(b, NAME, r), "KOH") and _green(_value(b, CONC, r), 0.1)
    assert B.validate_bundle(b) == []


def test_one_dissenting_run_stops_a_whole_beamtime_reading(bdir, src):
    _apply(bdir, src, _finding("0.1 M KOH", 3, runs=()), _finding("0.5 M H2SO4", 7, runs=(RUN2,)))
    b = M.load(bdir)
    for r in ("run-001", "run-002", "run-007"):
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


def _answer_the_required(bdir: Path, environment: str = "ex_situ") -> None:
    b = M.load(bdir)

    def miss(path, run_id):
        return next(m["value_id"] for m in b["missing_values"] if m["target_field_path"] == path and m["run_id"] == run_id)

    def cand(path, run_id):
        return next(c["candidate_id"] for c in b["candidates"] if c["target_field_path"] == path and c["run_id"] == run_id)

    M.decide(bdir, target_ids=["g1"], decision="confirm", value=None, **BY)
    M.decide(bdir, target_ids=["p1"], decision="approve", value=None, qc_status="valid", **BY)
    M.decide(bdir, target_ids=[cand("sample.material.name", "run-001")], decision="correct", value="ZZ1 synthetic", **BY)
    M.decide(bdir, target_ids=[cand("system.technique", None)], decision="correct", value="HERFD-XAS", **BY)
    for path, value in [("attribution.produced_by.group", "SYN group"),
                        ("attribution.produced_by.organization", "SYN University")]:
        M.decide(bdir, target_ids=[miss(path, None)], decision="correct", value=value, **BY)
    for path, value in [("sample.sample_form", "pellet"), ("context.environment", environment),
                        ("context.temperature_K", 298.0)]:
        M.decide(bdir, target_ids=[miss(path, "run-001")], decision="correct", value=value, **BY)


def _built(ungrouped: Path, src: Path, *, environment: str = "ex_situ", strength: str = "stated") -> dict:
    _add_group(ungrouped)
    _answer_the_required(ungrouped, environment)
    _reject_local_starts(ungrouped, "run-001")
    # the logbook's beamtime-wide line ("In ALL ... experiments"): a beamtime reading, which needs no naming to reach a run
    _apply(ungrouped, src, _finding("0.1 M KOH", 3, strength=strength, runs=()))
    return R.build_records(ungrouped)


def test_the_draft_carries_both_members_with_the_quote_and_the_split(ungrouped, src, fake_upstream_env):
    from isaac_records.draft_validator import validate_draft
    from isaac_records.export import export_draft

    _built(ungrouped, src)
    b = M.load(ungrouped)
    assert _green(_value(b, NAME), "KOH") and _green(_value(b, CONC), 0.1)
    draft = json.loads((ungrouped / "drafts" / "g1.draft.json").read_text())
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


def test_the_end_review_lists_both_with_the_quote(ungrouped, src):
    _built(ungrouped, src)
    out = RV.review(ungrouped)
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


def test_a_split_guess_is_counted_as_a_guess_in_the_review_and_the_final_check(ungrouped, src, fake_upstream_env):
    _built(ungrouped, src, strength="inferred")
    out = RV.review(ungrouped)
    rows = {f["path"]: f for f in out["fields"]}
    for path in (NAME, CONC):
        [v] = rows[path]["values"]
        assert v["kind"] == "guess" and v["colour"] == B.COLOUR_YELLOW and v["witness"]["quote"] == MEMO_LINES[3]
    records = ungrouped.parent / "records"
    res = R.export_records(ungrouped, records, run_portal=_portal)
    assert not res["refused"] and res["exported"], res["refused"]
    check = RV.final_check(records, ungrouped)
    mine = {i["path"]: i for i in check["items"] if i["path"] in (NAME, CONC)}
    assert set(mine) == {NAME, CONC}
    assert (mine[NAME]["value"], mine[CONC]["value"]) == ("KOH", 0.1)
    for i in mine.values():
        assert i["kind"] == "guess" and i["guess"] is True and i["rule_id"] == B.FILL_READING_INFERRED_RULE_ID
        assert i["quote"] == MEMO_LINES[3]
    # each split part is one guess: the count is the items', and the two parts are two of them
    assert check["guesses"] == sum(1 for i in check["items"] if i["kind"] == "guess") >= 2
    assert check["values"] == check["guesses"] + check["deductions"] + check.get("unknown", 0)


def test_the_review_page_shows_the_electrolyte_with_its_quote(ungrouped, src):
    _built(ungrouped, src)
    page = RP.render_page(RP.page_data(ungrouped))
    assert "KOH" in page and "0.1 M KOH from the same synthetic solution" in page


def test_an_in_situ_record_whose_electrolyte_is_filled_no_longer_warns_about_it(ungrouped, src):
    _add_group(ungrouped)
    _answer_the_required(ungrouped, "in_situ")
    _reject_local_starts(ungrouped, "run-001")
    b = M.load(ungrouped)
    for path, value in ((B.CONTROL_MODE_PATH, "potentiostatic"), ("context.electrochemistry.cell_type", "h_cell")):
        target = next(m["value_id"] for m in b["missing_values"] if m["target_field_path"] == path and m["run_id"] == "run-001")
        M.decide(ungrouped, target_ids=[target], decision="correct", value=value, **BY)
    before = [w for w in R.build_records(ungrouped)["warnings"] if w["code"] == R.IN_SITU_WARNING]
    assert len(before) == 1 and "electrolyte" in before[0]["text"]
    _apply(ungrouped, src, _finding("0.1 M KOH", 3, runs=()))
    after = [w for w in R.build_records(ungrouped).get("warnings") or () if w["code"] == R.IN_SITU_WARNING]
    assert after == []  # electrolyte, cell type and control mode all carried: nothing what it was measured in is absent
    draft = json.loads((ungrouped / "drafts" / "g1.draft.json").read_text())
    assert draft["fields"][NAME]["value"] == "KOH" and draft["fields"][CONC]["value"] == 0.1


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
