"""Slice 5h (bundle format 1.27.0, fill rule set 8, DEC-106): RESOLVE BY COMMON SENSE, AS YELLOW.

The owner's direction (29 Nov 2026): "Resolve as much of the questions as you can by yourself. Use common sense." Each
rule below fills (or takes) YELLOW, names its reason and evidence, is listed in the end review and the final check, and
any scientist answer beats it; where the evidence is absent or evenly split, the question is still asked.

SYNTHETIC data only: samples ZZ1-ZZ4, every value invented, the year 2099/2100. The beamtime is shaped like the real
one: about twenty numbered files with a File Number column (the counter is deduced), one number used twice for two
different potentials, an "RHE electrode" section and "vs reference" sections, OER held at potentials in acid and base,
a row note "potentiostat jumped", a sample heading marked (bad) with "did not work!", and one file named filter35 whose
headers both record filter 20.
"""

from __future__ import annotations

import copy
import json
import shutil
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_local_import_data_checks as DCT  # noqa: E402
import test_local_import_logbook_section_facts as F  # noqa: E402
import test_local_import_review_page as RPT  # noqa: E402

from isaac_api.local_import import bundle as B  # noqa: E402
from isaac_api.local_import import cli  # noqa: E402
from isaac_api.local_import import common_sense as CS  # noqa: E402
from isaac_api.local_import import mutations as M  # noqa: E402
from isaac_api.local_import import questions as Q  # noqa: E402
from isaac_api.local_import import records as R  # noqa: E402
from isaac_api.local_import import review as RV  # noqa: E402
from isaac_api.local_import import status as ST  # noqa: E402
from isaac_api.local_import import suggestions as S  # noqa: E402

from tests_support_records import fake_upstream_env, pristine_bundle  # noqa: E402,F401

BY = {"by": "SYN Scientist", "orcid": None}
ENV = B.ENVIRONMENT_PATH
SCALE = B.SCALE_FILL_PATH
DRIVE, CATALYSIS = "context.reaction.drive", "context.reaction.catalysis"
MODEL = "syn-reader-model"


# --- a synthetic beamtime shaped like the real one --------------------------------------------------------------------


def _units() -> dict[str, list[int]]:
    out: dict[str, list[int]] = {}

    def u(n, s, name, elec, pot, filt="filter10", f=(10, 10), extra=""):
        out[f"{n:02d}_{s:02d}_{name}_{elec}_OER_{extra}{filt}_{pot}"] = list(f)
    for n, p in zip(range(1, 6), ["100mV", "100mV", "400mV", "700mV", "1200mV"]):
        u(n, 1, "ZZ1", "acid", p)
    for n, p in zip(range(6, 11), ["100mV", "400mV", "700mV", "1200mV", "1500mV"]):
        u(n, 2, "ZZ2", "base", p)
    for n, p in zip(range(11, 14), ["100mV", "400mV", "700mV"]):
        u(n, 3, "ZZ3", "base", p)
    u(14, 4, "ZZ4", "base", "100mV", "filter20", (20, 20))
    u(15, 4, "ZZ4", "base", "400mV", "filter35", (35, 35))
    # THE NAME SAYS filter35; BOTH SCANS' HEADERS SAY filter 20
    u(16, 4, "ZZ4", "base", "700mV", "filter35", (20, 20))
    for n, p in ((17, "1200mV"), (18, "1500mV"), (19, "1600mV")):
        u(n, 4, "ZZ4", "base", p)
    out["19_04_ZZ4_base_OER_filter10_1700mV"] = [10, 10]  # file number 19 used twice, for another potential
    for n, p in ((20, "1800mV"), (21, "1900mV")):
        u(n, 4, "ZZ4", "base", p)
    return out


UNITS = _units()


def _rows(nums, volts, notes=None):
    notes = notes or {}
    return F._table([(i + 1, f"{n:02d}", f"Sets the working potential to {v}", notes.get(n, ""))
                     for i, (n, v) in enumerate(zip(nums, volts))])


def _notes(*, head=(), heading_3="Sample 3 ZZ3 in base (bad)", remark_3="did not work!", note_08="potentiostat jumped",
           note_05="", rhe="RHE electrode", reaction_2="OER", reaction_4="OER", lines_4=(), reaction="OER",
           section_lines=()) -> list[str]:
    vs = lambda *v: [f"{x} V vs reference" for x in v]  # noqa: E731
    return ["SYNTHETIC notes -- invented, no real beamtime, no real person.", "", "Beam January 1-2, 2099", "", *head,
            "Sample 1 ZZ1 in acid", *([rhe] if rhe else []), *section_lines, *([reaction] if reaction else []),
            *_rows([1, 2, 3, 4, 5], ["0.1 V", "0.1 V", "0.4 V", "0.7 V", "1.2 V"], {2: "again", 5: note_05}), "",
            "Sample 2 ZZ2 in base", *section_lines, *([reaction_2] if reaction_2 and reaction else []),
            *_rows([6, 7, 8, 9, 10], vs("0.1", "0.4", "0.7", "1.2", "1.5"), {8: note_08}), "",
            heading_3, remark_3, *section_lines, *([reaction] if reaction else []),
            *_rows([11, 12, 13], vs("0.1", "0.4", "0.7")), "",
            "Sample 4 ZZ4 in base", *lines_4, *section_lines, *([reaction_4] if reaction_4 and reaction else []),
            *_rows([14, 15, 16, 17, 18, 19, 19, 20, 21], vs("0.1", "0.4", "0.7", "1.2", "1.5", "1.6", "1.7", "1.8", "1.9"),
                   {16: "FILTER 35 from here"}), ""]


#: the folder names the facility and beamline the SPEC headers' fingerprint (vortDT) agrees on: SSRL BL15-2, where the
#: scientists gave the operando convention (review I4: the operando default reaches only such a beamtime)
FOLDER = "SSRL_BL152_2099-01_Zzsynth_SYNrealshape"


def _import(tmp: Path, *, units=None, notes=None, first_lines=None, folder=FOLDER) -> tuple[Path, Path]:
    root = tmp / folder
    root.mkdir(parents=True)
    for hour, (stem, filters) in enumerate((units or UNITS).items(), 1):
        F._unit(root, stem, filters, hour)
    for stem, line in (first_lines or {}).items():
        p = root / stem
        p.write_text(p.read_text().replace(f"#F {stem}\n", f"#F {line}\n", 1))
    (root / F.NOTES).write_text("\r\n".join(notes if notes is not None else _notes()) + "\r\n", encoding="utf-8")
    out = tmp / "out"
    assert cli.main(["import", str(root), "--out", str(out)]) == 0
    M.group(out)
    return root, out


@pytest.fixture(scope="module")
def beamtime(tmp_path_factory) -> tuple[Path, Path]:
    return _import(tmp_path_factory.mktemp("realshape"))


@pytest.fixture()
def bdir(beamtime, tmp_path) -> Path:
    target = tmp_path / "bundle"
    shutil.copytree(beamtime[1], target)
    return target


def _rid(b, prefix):
    return next(r["run_id"] for r in b["runs"] if r["stem"].startswith(prefix))


def _miss(b, path, rid):
    return next(m for m in b["missing_values"] if m["target_field_path"] == path and m["run_id"] == rid)


def _group_of(b, rid):
    key = next(r["run_key"] for r in b["runs"] if r["run_id"] == rid)
    return next(g for g in b["record_groups"] if key in g["member_run_keys"] and g["status"] in B.LIVE_GROUP_STATUSES)


def _held_runs(b) -> list[str]:
    return sorted(r["run_id"] for r in b["runs"] if r.get("run_candidate"))


def _rules(b, path) -> dict[str, str | None]:
    return {m["run_id"]: (m.get("fill") or {}).get("rule_id") for m in b["missing_values"]
            if m["target_field_path"] == path and m["run_id"]}


def _env_q(b):
    return next((q for q in Q.consolidate(b)["questions"] if q["kind"] == Q.ENV_CONVENTION_KIND), None)


def _scale_reading(out: Path, root: Path, runs: list[str], value="RHE", line_text="RHE electrode", notes=None) -> dict:
    n = (notes or _notes()).index(line_text) + 1
    finding = {"field_path": SCALE, "value": value, "applies_to": {"scope": "runs", "runs": runs},
               "source": {"path": F.NOTES, "locator": f"line {n}"}, "quote": line_text, "strength": "stated",
               "reasoning": "synthetic: the section names its reference electrode"}
    done = M.annotate_from_readings(out, {"format": S.READINGS_FORMAT, "findings": [finding]}, model_id=MODEL,
                                    apply=True, root=root)
    assert done["applied"] and done["quote_check"]["failed"] == 0, done
    return done


ZZ1 = [s for s in UNITS if s.startswith(("01_", "02_", "03_", "04_", "05_"))]


# --- 0. the version and the registry -----------------------------------------------------------------------------------


def test_the_format_is_1_27_0_rule_set_8_and_every_new_rule_is_yellow_with_its_words():
    assert B.FORMAT_VERSION == "1.32.0" == B._VERSION_ORDER[-1] and B.FILL_RULE_SET == 12
    assert "DEC-106" in B.CHANGES_ADDED_IN["1.27.0"] and B.TAKEN_REVISED_AT == "1.31.0"  # 1.31.0: the filter by the I0 count rate; 1.30.0: the remark decisions
    assert B.COMMON_SENSE_FILL_RULES == {B.FILL_OPERANDO_RULE_ID, B.FILL_SCALE_RULE_ID, B.FILL_REACTION_KIND_RULE_ID}
    assert B.FILL_OPERANDO_RULE_ID == "isaac.fill.operando_from_held_potential.v1"
    assert B.FILL_SCALE_RULE_ID == "isaac.fill.scale_from_beamtime.v1"
    assert B.FILL_REACTION_KIND_RULE_ID == "isaac.fill.reaction_kind_from_electrochemistry.v1"
    assert B.CONDITION_WEIGHT_RULE_ID == "isaac.fill.condition_by_evidence_weight.v1"
    for rule in B.COMMON_SENSE_FILL_RULES:
        assert rule in B.FILL_RULES and B.FILL_RULE_COLOURS[rule] == B.COLOUR_YELLOW and rule in B.DEDUCTION_RULES
        assert rule in RV.RULE_WORDS and B.FILL_RULES[rule].startswith(rule)
    assert B.TAKEN_RULES[B.CURVE_WARNED_RULE_ID] == B.COLOUR_YELLOW and B.CURVE_WARNED_RULE_ID in RV.RULE_WORDS
    assert set(B.COMMON_SENSE_NOTE_RULES) <= set(RV.RULE_WORDS)
    schema = json.dumps(B.bundle_schema())
    assert all(r in schema for r in [*B.COMMON_SENSE_FILL_RULES, *B.COMMON_SENSE_NOTE_RULES])


# --- 1. what the real-shaped beamtime still asks ------------------------------------------------------------------------


def test_the_real_shaped_beamtime_asks_only_what_nothing_indicates(beamtime):
    """Before slice 5h this beamtime asked the environment convention, the reaction's drive and catalysis, the logbook
    remark about ZZ3, and held three groups (the filter, and the shared file number twice). Now none of those is asked;
    what is left is what no file indicates (the material names, the sample form, the technique, the people, the scale
    without a reading) and the one group whose filter disagreement is an even split."""
    _, out = beamtime
    b = M.load(out)
    assert B.validate_bundle(b) == [] and B.naming_check(b) == "deduced"
    p = Q.consolidate(b)
    asked = [q for q in p["questions"] if q["tier"] != Q.TIER_OPTIONAL and not q.get("informational")]
    kinds = {q["kind"] for q in asked}
    assert Q.ENV_CONVENTION_KIND not in kinds and Q.QUALITY_REMARK_KIND not in kinds
    assert not [q for q in asked if q.get("target_field_path") in (DRIVE, CATALYSIS, ENV)]
    env = _env_q(b)
    assert env["informational"] is True and env["resolved_by"]["rule_id"] == B.FILL_OPERANDO_RULE_ID
    [remark] = [q for q in p["questions"] if q["kind"] == Q.QUALITY_REMARK_KIND]
    assert remark["informational"] is True and remark["resolved_by"]["rule_id"] == B.LOGBOOK_REMARK_RULE_ID
    assert "Reject a group to leave it out" in remark["not_asked_because"]
    facts = ST.status(out)["facts"]["record_groups"]
    assert facts["asked"] == 1 and facts["taken_by_rule"] == facts["live"] - 1
    held = [g for g in b["record_groups"] if g["status"] in B.LIVE_GROUP_STATUSES and not B.taken_rule(g)]
    assert [_group_of(b, _rid(b, "16_"))["group_id"]] == [g["group_id"] for g in held]


def test_nothing_previously_green_becomes_yellow(beamtime):
    """The new rules fill only values that were MISSING (red) and take only groups and curves that were asked: no
    candidate a reader read changes its rule, and no green fill turns yellow."""
    b = M.load(beamtime[1])
    assert not [c for c in b["candidates"] if (c.get("fill") or {}).get("rule_id") in B.COMMON_SENSE_FILL_RULES]
    for m in b["missing_values"]:
        if (m.get("fill") or {}).get("rule_id") in B.COMMON_SENSE_FILL_RULES:
            assert m.get("extracted_state", B.STATE_MISSING) == B.STATE_MISSING and B.is_yellow(m)
    # every value a reader read is still green where it was (the reaction the logbook states, read word for word)
    rx = [c for c in b["candidates"] if c["target_field_path"] == "context.electrochemistry.reaction"]
    assert rx and all(B.value_colour(c["value_state"], (c.get("fill") or {}).get("rule_id")) == B.COLOUR_GREEN
                      for c in rx)


# --- 2. the environment ------------------------------------------------------------------------------------------------


def test_a_run_held_at_a_potential_in_electrolyte_is_operando_yellow_with_its_reason(beamtime):
    b = M.load(beamtime[1])
    rules = _rules(b, ENV)
    assert set(rules.values()) == {B.FILL_OPERANDO_RULE_ID}
    m = _miss(b, ENV, _rid(b, "08_"))
    assert m["fill"]["value"] == "operando" and m["value_state"] == B.STATE_FILLED and B.is_yellow(m)
    basis = B.common_sense_basis(b, m, B.fill_context(b))
    assert "the convention the scientists gave for potential-held runs at this beamline" in basis["reason"]
    assert "held at a set potential in an electrolyte (an electrochemical measurement" in basis["reason"]
    assert "reaction ran" not in basis["reason"] and "nothing" not in basis["reason"]


def test_the_beamtimes_own_words_in_situ_are_used_instead(tmp_path):
    """A logbook line before any section says in situ: the logbook lexicon reads it for every run (held for review,
    DEC-71); for a run held at a potential in electrolyte the rule takes the beamtime's own word, yellow."""
    _, out = _import(tmp_path, notes=_notes(head=("All potential holds were measured in situ in the flow cell.", "")))
    b = M.load(out)
    env = [c for c in b["candidates"] if c["target_field_path"] == ENV and c["run_id"]]
    assert env and {c["value"] for c in env} == {"in_situ"}
    assert {(c.get("fill") or {}).get("rule_id") for c in env} == {B.FILL_OPERANDO_RULE_ID}
    assert all(B.is_yellow(c) for c in env) and B.validate_bundle(b) == []
    basis = B.common_sense_basis(b, env[0], B.fill_context(b))
    assert "the beamtime's own notes say in situ" in basis["reason"]
    assert not [q for q in Q.consolidate(b)["questions"] if q.get("target_field_path") == ENV and q["blocking"]]


def test_both_words_in_the_beamtimes_notes_are_an_even_split_and_stay_asked(tmp_path):
    _, out = _import(tmp_path, notes=_notes(head=("Some holds in situ, some operando.", "")))
    b = M.load(out)
    filled = [o for o in [*b["candidates"], *b["missing_values"]] if o["target_field_path"] == ENV
              and (o.get("fill") or {}).get("rule_id") == B.FILL_OPERANDO_RULE_ID]
    assert filled == []
    assert [q for q in Q.consolidate(b)["questions"]
            if (q.get("target_field_path") == ENV or q["kind"] == Q.ENV_CONVENTION_KIND) and not q.get("informational")]


@pytest.mark.parametrize("answer, rule, value", [("in_situ", B.FILL_ENVIRONMENT_RULE_ID, "in_situ"),
                                                 ("operando", B.FILL_ENVIRONMENT_RULE_ID, "operando"),
                                                 ("per_run", None, None)])
def test_the_scientists_convention_answer_beats_the_operando_rule(bdir, answer, rule, value):
    M.decide_question(bdir, question_id=Q.ENV_CONVENTION_QUESTION_ID, decision=B.ENVIRONMENT_CONVENTION_DECISION,
                      value=answer, **BY)
    b = M.load(bdir)
    assert B.validate_bundle(b) == [] and set(_rules(b, ENV).values()) == {rule}
    assert {(m.get("fill") or {}).get("value") for m in b["missing_values"] if m["target_field_path"] == ENV
            and m["run_id"]} == {value}
    # the answer was given for every run the rule had filled
    assert len(B.environment_convention_decision(b)[B.ENVIRONMENT_CONVENTION_COVERS_KEY]) == len(_held_runs(b))


def test_an_answer_for_one_runs_environment_beats_the_rule_for_that_run(bdir):
    b = M.load(bdir)
    rid = _rid(b, "06_")
    M.decide(bdir, target_ids=[_miss(b, ENV, rid)["value_id"]], decision="correct", value="in_situ", **BY)
    b = M.load(bdir)
    assert _miss(b, ENV, rid)["value_state"] == B.STATE_SCIENTIST_CONFIRMED and "fill" not in _miss(b, ENV, rid)
    assert _rules(b, ENV)[_rid(b, "07_")] == B.FILL_OPERANDO_RULE_ID


# --- 3. the potential scale ----------------------------------------------------------------------------------------------


def test_the_import_keeps_the_logbooks_reference_lines_and_the_scale_fills_without_a_reading(beamtime):
    """INVERTED by the coordinator's follow-up (A): this pinned "with no reading, the scale is still asked". The import
    now keeps every logbook line that names a potential reference (``experiment.potential_reference_lines``, with its
    section's File Number rows), so the one scale the logbook names fills without a reading pass."""
    b = M.load(beamtime[1])
    lines = b["experiment"]["potential_reference_lines"]
    rhe = next(h for h in lines if h["literal"] == "RHE electrode")
    assert rhe["scale"] == "RHE" and rhe["file_numbers"] == [1, 2, 3, 4, 5] and rhe["locator"] == "line 6"
    assert {h["scale"] for h in lines if "vs reference" in h["literal"]} == {None}
    assert set(_rules(b, SCALE).values()) == {B.FILL_SCALE_RULE_ID}
    ctx = B.fill_context(b)
    assert "this run's own logbook section names RHE" in B.common_sense_basis(b, _miss(b, SCALE, _rid(b, "02_")), ctx)["reason"]
    assert "the only scale this logbook names is RHE" in B.common_sense_basis(b, _miss(b, SCALE, _rid(b, "09_")), ctx)["reason"]
    assert not [q for q in Q.consolidate(b)["questions"] if q["blocking"] and q.get("target_field_path") == SCALE]


def test_a_logbook_that_names_no_scale_keeps_the_scale_asked(tmp_path):
    _, out = _import(tmp_path, notes=_notes(rhe=None))
    b = M.load(out)
    assert set(_rules(b, SCALE).values()) == {None}
    assert [q for q in Q.consolidate(b)["questions"] if q["blocking"] and q.get("target_field_path") == SCALE]


def test_two_scales_in_the_logbooks_own_lines_are_an_even_split_without_any_reading(tmp_path):
    _, out = _import(tmp_path, notes=_notes(head=("Reference electrode: Ag/AgCl for the base samples.", "")))
    b = M.load(out)
    assert {h["scale"] for h in b["experiment"]["potential_reference_lines"]} >= {"RHE", "Ag/AgCl"}
    assert set(_rules(b, SCALE).values()) == {None}


def test_the_one_scale_the_logbook_names_fills_every_run_with_a_potential(beamtime, bdir):
    root = beamtime[0]
    _scale_reading(bdir, root, ZZ1)
    b = M.load(bdir)
    assert B.validate_bundle(b) == [] and set(_rules(b, SCALE).values()) == {B.FILL_SCALE_RULE_ID}
    ctx = B.fill_context(b)
    own = _miss(b, SCALE, _rid(b, "01_"))
    other = _miss(b, SCALE, _rid(b, "06_"))
    assert own["fill"]["value"] == other["fill"]["value"] == "RHE" and B.is_yellow(other)
    assert "this run's own logbook section names RHE" in B.common_sense_basis(b, own, ctx)["reason"]
    assert "the only scale this logbook names is RHE" in B.common_sense_basis(b, other, ctx)["reason"]
    assert not [q for q in Q.consolidate(b)["questions"] if q["blocking"] and q.get("target_field_path") == SCALE]


def test_two_scales_named_are_an_even_split_and_nothing_is_filled(tmp_path):
    """The reading pass reads every line of the logbook (DEC-87): one line names RHE, another Ag/AgCl."""
    notes = _notes(head=("The spare reference is an Ag/AgCl electrode.", ""))
    root, out = _import(tmp_path, notes=notes)
    _scale_reading(out, root, ZZ1, notes=notes)
    _scale_reading(out, root, [s for s in UNITS if s.startswith("06_")], value="Ag/AgCl",
                   line_text="The spare reference is an Ag/AgCl electrode.", notes=notes)
    b = M.load(out)
    assert set(_rules(b, SCALE).values()) == {None}
    assert set(CS.logbook_scales(b, B.fill_context(b))) >= {"RHE", "Ag/AgCl"}


def test_an_answer_of_another_scale_beats_the_rule_and_splits_it_for_the_rest(beamtime, bdir):
    _scale_reading(bdir, beamtime[0], ZZ1)
    b = M.load(bdir)
    M.decide(bdir, target_ids=[_miss(b, SCALE, _rid(b, "06_"))["value_id"]], decision="correct", value="Ag/AgCl", **BY)
    b = M.load(bdir)
    assert _miss(b, SCALE, _rid(b, "06_"))["value_state"] == B.STATE_SCIENTIST_CONFIRMED
    assert _rules(b, SCALE)[_rid(b, "07_")] is None  # the evidence is split now: asked


# --- 4. the reaction's drive and catalysis --------------------------------------------------------------------------------


SECTIONLESS = {"22_05_ZZ5_base_filter10_100mV": [10, 10], "23_05_ZZ5_base_filter10_1200mV": [10, 10]}


def test_a_run_with_no_section_of_its_own_takes_the_series_environment_and_reaction_kind(tmp_path):
    """The coordinator's real-beamtime follow-up (B): runs of a sample with NO logbook section, held at set potentials
    in the same series as the other held runs, every one of which states its electrolyte and the one reaction (OER)."""
    _, out = _import(tmp_path, units={**UNITS, **SECTIONLESS})
    b = M.load(out)
    ctx = B.fill_context(b)
    for prefix in ("22_", "23_"):
        rid = _rid(b, prefix)
        assert not ctx["held_potential"]["runs"][rid]["corroboration"]  # nothing of its own shows it electrochemical
        for path, value in ((ENV, "operando"), (DRIVE, "electrochemical"), (CATALYSIS, "heterogeneous")):
            m = _miss(b, path, rid)
            assert m["fill"]["value"] == value and B.is_yellow(m), (prefix, path)
            assert CS.SERIES_BECAUSE in B.common_sense_basis(b, m, ctx)["reason"]
    assert B.validate_bundle(b) == []


def test_runs_reached_only_by_beamtime_wide_lines_and_a_reaction_held_only_as_an_inferred_reading(tmp_path):
    """The coordinator's diagnosis on the real beamtime: the section-less runs were counted as having a section because
    a reading reached them (here: the RHE line, read for them too), and the reaction (OER) was held only as an inferred
    reading, never as a stated candidate. Neither is a section of the runs' own, and the inferred reading is the
    beamtime's one reaction value."""
    head = ("Oxygen bubbles formed at the anode during every hold.", "")
    notes = _notes(head=head, reaction=None, section_lines=("Cell: H-cell",))
    root, out = _import(tmp_path, units={**UNITS, **SECTIONLESS}, notes=notes)
    _scale_reading(out, root, [*SECTIONLESS], notes=notes)  # a reading that reaches the section-less runs
    n = notes.index(head[0]) + 1
    finding = {"field_path": "context.electrochemistry.reaction", "value": "OER",
               "applies_to": {"scope": "runs", "runs": [s for s in UNITS if s.startswith(("01_", "06_"))]},
               "source": {"path": F.NOTES, "locator": f"line {n}"}, "quote": head[0], "strength": "inferred",
               "reasoning": "synthetic: oxygen at the anode under a held potential suggests OER"}
    done = M.annotate_from_readings(out, {"format": S.READINGS_FORMAT, "findings": [finding]}, model_id=MODEL,
                                    apply=True, root=root)
    assert done["applied"] and done["quote_check"]["failed"] == 0
    b = M.load(out)
    ctx = B.fill_context(b)
    assert not [c for c in b["candidates"] if c["target_field_path"] in CS.REACTION_PATHS and c.get("value")]
    assert CS._all_reactions(b, ctx) == {"OER"}
    series = CS.series_context(b, ctx)
    assert series is not None and series["reaction"] == "OER"
    for prefix in ("22_", "23_"):
        rid = _rid(b, prefix)
        assert rid not in CS._logbook_bound_runs(b, ctx) and rid not in series["runs"]
        for path, value in ((ENV, "operando"), (DRIVE, "electrochemical"), (CATALYSIS, "heterogeneous")):
            assert _miss(b, path, rid)["fill"]["value"] == value, (prefix, path)
    # a sectioned run with its cell but no reaction of its own takes the beamtime's one reaction too
    assert _rules(b, CATALYSIS)[_rid(b, "17_")] == B.FILL_REACTION_KIND_RULE_ID
    assert B.validate_bundle(b) == []


def test_a_held_run_that_names_another_reaction_refuses_the_series(tmp_path):
    _, out = _import(tmp_path, units={**UNITS, **SECTIONLESS}, notes=_notes(reaction_2="HER"))
    b = M.load(out)
    for prefix in ("22_", "23_"):
        rid = _rid(b, prefix)
        assert _rules(b, ENV)[rid] is None and _rules(b, DRIVE)[rid] is None and _rules(b, CATALYSIS)[rid] is None
    # the runs whose own sections state their reaction keep theirs
    assert _rules(b, DRIVE)[_rid(b, "06_")] == B.FILL_REACTION_KIND_RULE_ID


def test_a_section_with_its_electrolyte_but_no_reaction_takes_the_beamtimes_one_reaction(tmp_path):
    # the section states its cell (an H-cell: electrochemical), but names no reaction
    _, out = _import(tmp_path, notes=_notes(reaction_4=None, lines_4=("Cell: H-cell",)))
    b = M.load(out)
    rid = _rid(b, "17_")
    assert not [c for c in b["candidates"] if c["run_id"] == rid and c["target_field_path"] in CS.REACTION_PATHS]
    for path in (DRIVE, CATALYSIS):
        m = _miss(b, path, rid)
        assert m["fill"]["rule_id"] == B.FILL_REACTION_KIND_RULE_ID
        assert "the beamtime's one stated reaction" in B.common_sense_basis(b, m, B.fill_context(b))["reason"]


def test_an_off_list_reading_that_says_the_same_does_not_stop_the_catalysis(bdir):
    b = M.load(bdir)
    m = _miss(b, CATALYSIS, _rid(b, "03_"))
    x = copy.deepcopy(b)
    x["ai_interpretations"].append({"interpretation_id": "ai-syn-cat", "target": {"kind": "missing_value", "id": m["value_id"]},
                                    "proposed_value": "electrocatalysis", "strength": "inferred", "source_path": F.NOTES,
                                    "excerpt_locator": "line 7"})
    assert CS.reaction_kind_fill_basis(x, m, B.fill_context(x)) is not None
    x["ai_interpretations"][-1]["proposed_value"] = "homogeneous"
    assert CS.reaction_kind_fill_basis(x, m, B.fill_context(x)) is None


def test_a_held_electrochemical_run_takes_drive_and_catalysis_in_the_schemas_own_words(beamtime):
    b = M.load(beamtime[1])
    for path, value in ((DRIVE, "electrochemical"), (CATALYSIS, "heterogeneous")):
        assert value in B.allowed_values(path)
        assert set(_rules(b, path).values()) == {B.FILL_REACTION_KIND_RULE_ID}
        m = _miss(b, path, _rid(b, "10_"))
        assert m["fill"]["value"] == value and B.is_yellow(m)
        assert "OER" in B.common_sense_basis(b, m, B.fill_context(b))["reason"]


def test_an_answer_beats_the_reaction_kind_and_a_stated_solution_keeps_the_catalysis_asked(bdir):
    b = M.load(bdir)
    rid = _rid(b, "03_")
    M.decide(bdir, target_ids=[_miss(b, DRIVE, rid)["value_id"]], decision="correct", value="photoelectrochemical", **BY)
    b = M.load(bdir)
    assert _miss(b, DRIVE, rid)["value_state"] == B.STATE_SCIENTIST_CONFIRMED
    assert _rules(b, CATALYSIS)[rid] == B.FILL_REACTION_KIND_RULE_ID
    # a sample stated as a solution: the catalysis may be homogeneous, so the rule refuses (in memory)
    x = copy.deepcopy(b)
    x["candidates"].append({**next(c for c in x["candidates"] if c["run_id"] == rid),
                            "candidate_id": "cand-syn-form", "target_field_path": "sample.sample_form",
                            "value": "solution"})
    assert CS.reaction_kind_fill_basis(x, _miss(x, CATALYSIS, rid), B.fill_context(x)) is None


def test_an_answer_of_ex_situ_for_the_runs_environment_keeps_its_reaction_kind_unfilled(bdir):
    b = M.load(bdir)
    rid = _rid(b, "04_")
    M.decide(bdir, target_ids=[_miss(b, ENV, rid)["value_id"]], decision="correct", value="ex_situ", **BY)
    b = M.load(bdir)
    assert _rules(b, DRIVE)[rid] is None and _rules(b, CATALYSIS)[rid] is None
    assert _rules(b, DRIVE)[_rid(b, "03_")] == B.FILL_REACTION_KIND_RULE_ID


def test_an_ex_situ_run_takes_no_reaction_kind(tmp_path):
    units = {**UNITS, "22_04_ZZ4_dry_filter10": [10, 10]}
    _, out = _import(tmp_path, units=units)
    b = M.load(out)
    dry = _rid(b, "22_")
    assert dry in B.ex_situ_run_ids(b)
    assert not [m for m in b["missing_values"] if m["run_id"] == dry
                and (m.get("fill") or {}).get("rule_id") in B.COMMON_SENSE_FILL_RULES]


# --- 5. a condition the evidence weighs ---------------------------------------------------------------------------------


def _with_count_rates(bdir: Path, rate16: float = 5.1e4) -> dict:
    """Synthetic processing results whose scans carry the I0 count rate (as isaac.xas.v1 writes them): filter 10 at
    1.8e5, filter 20 at 5e4 (file 14), filter 35 at 8e3 (file 15), and file 16 (named filter35, headers 20) at rate16."""
    b = M.load(bdir)
    plan = {"01_": (10.0, 1.8e5), "03_": (10.0, 1.8e5), "14_": (20.0, 5e4), "15_": (35.0, 8e3), "16_": (20.0, rate16)}
    for prefix, (filt, rate) in plan.items():
        rid = _rid(b, prefix)
        stem = next(r["stem"] for r in b["runs"] if r["run_id"] == rid)
        res = DCT._result(_group_of(b, rid)["group_id"], stem, filt=filt, rate=rate, state="candidate_extracted")
        res["result_id"] = f"proc-syn-{prefix[:2]}"
        res.update(protocol_status="draft_unreviewed", inputs=[], steps=[], comparison=None,
                   qc={"metrics": {}, "verdict": "pass"})
        b["processing_results"].append(res)
    M.save_bundle(bdir, b)
    return M.load(bdir)


def test_without_a_measured_witness_the_filter_disagreement_is_an_even_split_and_asked(beamtime):
    b = M.load(beamtime[1])
    g = _group_of(b, _rid(b, "16_"))
    [c] = [x for x in B.group_condition_conflicts(b, g) if x["condition"] == "filter"]
    assert CS.condition_weight(b, c) is None
    assert "the sources disagree about a condition of one of its runs" in B.group_problems(b, g)


def test_the_count_rate_matching_one_reading_takes_it_and_the_group(bdir):
    b = _with_count_rates(bdir)
    assert B.validate_bundle(b) == []
    g = _group_of(b, _rid(b, "16_"))
    assert B.taken_rule(g) == B.GROUP_CLEAN_RULE_ID
    [note] = [n for n in g[B.TAKEN_KEY][B.COMMON_SENSE_KEY] if n["rule_id"] == B.CONDITION_WEIGHT_RULE_ID]
    assert note["value"] == "20" and note["over"] == ["35"]
    assert note["why"].startswith("I took filter 20: the measured I0 count rate") and "said 35" in note["why"]
    # the disagreement stays visible: the conflict is still open, only the group is no longer held by it
    assert [x for x in B.group_condition_conflicts(b, g) if x["condition"] == "filter"]


def test_a_rate_between_the_readings_cannot_tell_and_the_group_stays_asked(bdir):
    b = _with_count_rates(bdir, rate16=2e4)
    assert B.taken_rule(_group_of(b, _rid(b, "16_"))) is None


def test_two_independent_sources_against_one_take_the_two(tmp_path):
    """The file name and the logbook's own note for that file say after 500 cycles; the file's first line says before
    cycling: the two kinds of source take it. Without the logbook's note it is one against one: asked."""
    stem = "05_01_ZZ1_acid_OER_after500Cycling_filter10_1200mV"
    units = {(stem if k.startswith("05_") else k): v for k, v in UNITS.items()}
    first = {stem: "05_01_ZZ1_acid_OER_beforeCycling_filter10_1200mV"}
    _, out = _import(tmp_path / "two", units=units, first_lines=first, notes=_notes(note_05="measured after 500 cycles"))
    b = M.load(out)
    g = _group_of(b, _rid(b, "05_"))
    notes = [n for n in (g.get(B.TAKEN_KEY) or {}).get(B.COMMON_SENSE_KEY) or ()
             if n["rule_id"] == B.CONDITION_WEIGHT_RULE_ID]
    assert B.taken_rule(g) == B.GROUP_CLEAN_RULE_ID and notes and notes[0]["value"] == stem
    assert "the file name" in notes[0]["why"] and "the logbook" in notes[0]["why"]
    _, out = _import(tmp_path / "one", units=units, first_lines=first)
    b = M.load(out)
    assert B.taken_rule(_group_of(b, _rid(b, "05_"))) is None


def test_the_samples_identity_and_a_basis_read_two_ways_are_never_weighed():
    assert CS.condition_weight({"conflicts": []}, {"conflict_id": "c1", "condition": "sample_name"}) is None
    assert CS.condition_weight({"conflicts": []}, {"conflict_id": None, "condition": "filter"}) is None
    even = {"conflicts": [{"conflict_id": "c1", "kind": "field_disagreement", "subject": "emission_energy",
                           "readings": [{"value": "1", "witnesses": [{"locator": "filename token 3"}]},
                                        {"value": "2", "witnesses": [{"locator": "line 4 header #P0"}]}]}],
            "sources": [], "data_quality_notes": []}
    assert CS.condition_weight(even, {"conflict_id": "c1", "condition": "emission_energy"}) is None


# --- 6. a file number two runs share ---------------------------------------------------------------------------------


def test_a_file_number_two_differently_named_runs_share_takes_both_groups(beamtime):
    b = M.load(beamtime[1])
    a, c = (r["run_id"] for r in b["runs"] if r["stem"].startswith("19_"))
    assert set(B.deduced_duplicate_runs(b)) == {a, c}
    for rid in (a, c):
        g = _group_of(b, rid)
        [note] = g[B.TAKEN_KEY][B.COMMON_SENSE_KEY]
        assert note["rule_id"] == B.DUPLICATE_NUMBER_RULE_ID and note["number"] == "19"
        assert "1600mV" in note["why"] and "1700mV" in note["why"] and "I kept both" in note["why"]


def test_a_shared_number_whose_names_are_the_same_otherwise_is_asked():
    b = {"runs": [{"run_id": "r1", "stem": "19_ZZ_a"}, {"run_id": "r2", "stem": "19_ZZ_a"}]}
    assert CS.duplicate_number_notes(b, ["r1"], {"r1": "19", "r2": "19"}) == []


# --- 7. a logbook remark that something went wrong -----------------------------------------------------------------------


def test_a_remark_keeps_its_record_yellow_with_the_remark_quoted(beamtime):
    b = M.load(beamtime[1])
    g = _group_of(b, _rid(b, "08_"))
    [note] = g[B.TAKEN_KEY][B.COMMON_SENSE_KEY]
    assert note["rule_id"] == B.LOGBOOK_REMARK_RULE_ID and note["text"] == "potentiostat jumped"
    g3 = _group_of(b, _rid(b, "11_"))
    assert {n["text"] for n in g3[B.TAKEN_KEY][B.COMMON_SENSE_KEY]} >= {"did not work!"}


def test_a_remark_that_says_to_discard_is_still_asked(tmp_path):
    _, out = _import(tmp_path, notes=_notes(remark_3="did not work, discard these"))
    b = M.load(out)
    [q] = [q for q in Q.consolidate(b)["questions"] if q["kind"] == Q.QUALITY_REMARK_KIND]
    assert not q.get("informational") and q["tier"] == Q.TIER_CONFLICT
    g3 = _group_of(b, _rid(b, "11_"))
    assert not [n for n in (g3.get(B.TAKEN_KEY) or {}).get(B.COMMON_SENSE_KEY) or () if "discard" in n.get("text", "")]


def test_the_records_carry_the_fills_and_the_remarks_and_pass_draft_validation(beamtime, bdir):
    from isaac_records.draft_validator import validate_draft

    _scale_reading(bdir, beamtime[0], ZZ1)
    R.build_records(bdir)
    b = M.load(bdir)
    gid = _group_of(b, _rid(b, "08_"))["group_id"]
    draft = json.loads((bdir / "drafts" / f"{gid}.draft.json").read_text())
    comp = json.loads((bdir / "drafts" / f"{gid}.composition.json").read_text())
    assert comp["logbook_remarks"][0]["text"] == "potentiostat jumped"
    assert comp["grouping"]["common_sense"][0]["rule_id"] == B.LOGBOOK_REMARK_RULE_ID
    rec_paths = {ENV: B.FILL_OPERANDO_RULE_ID, SCALE: B.FILL_SCALE_RULE_ID, DRIVE: B.FILL_REACTION_KIND_RULE_ID,
                 CATALYSIS: B.FILL_REACTION_KIND_RULE_ID}
    for path, rule in rec_paths.items():
        env = draft["fields"][R.FIELD_REMAP.get(path, path)] if R.FIELD_REMAP.get(path, path) in draft["fields"] \
            else draft["fields"][path]
        derivation = next(e for e in env["evidence"] if e.get("source_type") == "derivation")
        assert derivation["rule"] == rule and env["status"] == "inferred", path
        assert comp["field_colours"][R.FIELD_REMAP.get(path, path) if R.FIELD_REMAP.get(path, path) in
                                     comp["field_colours"] else path] == B.COLOUR_YELLOW
    grouping = draft["block_evidence"][R.GROUPING_EVIDENCE_KEY][0]
    assert grouping["common_sense"][0]["text"] == "potentiostat jumped"
    report = validate_draft(draft)
    bad = [e for e in report.errors if any(p in e[0] for p in ("environment", "potential_scale", "reaction"))]
    assert bad == []
    # the review lists them (as deductions, with their words) and the remark
    out = RV.review(bdir)
    rows = {(f["path"], v["rule_id"]) for f in out["fields"] for v in f["values"]}
    assert {(R.FIELD_REMAP.get(p, p), r) for p, r in rec_paths.items()} <= rows | {(p, r) for p, r in rec_paths.items()}
    assert {x["text"] for x in out["logbook_remarks"]} >= {"potentiostat jumped", "did not work!"}
    text = RV.render(out)
    assert "“potentiostat jumped”" in text and "common sense" in text


# --- 8. warned curves, the review's yes and the final check -------------------------------------------------------------


@pytest.fixture()
def clean(pristine_bundle, tmp_path):  # noqa: F811
    target = tmp_path / "b"
    shutil.copytree(pristine_bundle, target)
    assert cli.main(["bundle", "group", str(target)]) == 0
    return target, RPT._make_clean(target)


def test_a_warned_curve_is_listed_with_its_warning_and_the_yes_keeps_it(clean):
    bdir, gid = clean
    RPT._add_curve(bdir, gid, verdict="warn")
    R.build_records(bdir)
    out = RV.review(bdir)
    [curve] = out["curves"]
    assert curve["rule_id"] == B.CURVE_WARNED_RULE_ID and curve["warnings"]
    assert out["warned_curves"]["total"] == 1 and "say which to leave out" in out["warned_curves"]["ask"]
    assert "looks right" in out["warned_curves"]["ask"] and "WARNING:" in RV.render(out)
    RV.accept(bdir, by=BY["by"], listing=out["listing"], apply=True)
    b = M.load(bdir)
    r = RPT._result(b, "p-zz")
    assert r["state"] == B.STATE_SCIENTIST_CONFIRMED and B.TAKEN_KEY not in r
    [d] = [d for d in b["scientist_decisions"] if d["target"]["id"] == "p-zz"]
    assert d["qc_status"] == "valid" and d["qc_note"].startswith("Kept in the end review with its warning(s)")


def test_a_warned_curve_the_scientist_leaves_out_is_not_in_the_record(clean):
    bdir, gid = clean
    RPT._add_curve(bdir, gid, verdict="warn")
    M.decide(bdir, target_ids=["p-zz"], decision="reject", value=None, **BY)
    R.build_records(bdir)
    comp = json.loads((bdir / "drafts" / f"{gid}.composition.json").read_text())
    assert B.TAKEN_KEY not in RPT._result(M.load(bdir), "p-zz") and comp["processing"]["used"] is None


def test_a_warned_curve_kept_by_the_yes_exports_with_its_warning_in_the_records_qc(clean, tmp_path,
                                                                                    fake_upstream_env):  # noqa: F811
    """Like a clean curve, a taken curve's QC status is a person's word (CLAUDE.md §5): the record waits for it. The
    review's yes gives it (valid) and keeps the warning in the record's own QC evidence, so the export says it."""
    bdir, gid = clean
    RPT._add_curve(bdir, gid, verdict="warn")
    RPT._answer_what_blocks(bdir, gid)
    R.build_records(bdir)
    comp = json.loads((bdir / "drafts" / f"{gid}.composition.json").read_text())
    assert "measurement.qc.status" in {m["path"] for m in comp["missing_required"]}
    RV.accept(bdir, by=BY["by"], listing=RV.review(bdir)["listing"], apply=True)
    R.build_records(bdir)
    out = tmp_path / "records"
    exported = R.export_records(bdir, out, run_portal=RPT._portal)
    assert exported["exported"], exported
    record = json.loads(next(p for p in out.glob("*.json") if not p.name.endswith(".evidence.json")
                             and p.name != R.EXPORT_INDEX).read_text())
    assert record["measurement"]["qc"]["status"] == "valid"
    assert "Kept in the end review with its warning(s)" in record["measurement"]["qc"]["evidence"]


def test_the_final_check_lists_each_common_sense_note_and_fill(tmp_path):
    """A record whose evidence carries the 1.27.0 derivations: each is listed, yellow."""
    rd = tmp_path / "records"
    rd.mkdir()
    (rd / "rec1.json").write_text(json.dumps({"context": {"environment": "operando"}}))
    note = {"rule_id": B.LOGBOOK_REMARK_RULE_ID, "text": "potentiostat jumped", "where": "notes line 9"}
    ev = {"context.environment": [{"source_type": "derivation", "rule": B.FILL_OPERANDO_RULE_ID, "value_id": "m1"}],
          R.GROUPING_EVIDENCE_KEY: [R.taken_derivation(B.GROUP_CLEAN_RULE_ID, group_id="g1", runs=1,
                                                       common_sense=[note])],
          R.CURVE_EVIDENCE_KEY: [R.taken_derivation(B.CURVE_WARNED_RULE_ID, result_id="p1", group_id="g1",
                                                    warnings=["its QC verdict is warn"])]}
    (rd / "rec1.evidence.json").write_text(json.dumps({"evidence": ev}))
    check = RV.final_check(rd)
    rules = {i["rule_id"] for i in check["items"]}
    assert {B.FILL_OPERANDO_RULE_ID, B.LOGBOOK_REMARK_RULE_ID, B.CURVE_WARNED_RULE_ID} <= rules
    text = RV.render_final_check(check, records_dir=str(rd))
    assert "potentiostat jumped" in text and "its QC verdict is warn" in text


# --- 9. the plain asks of what was worked out -----------------------------------------------------------------------------


def test_a_question_common_sense_resolved_is_said_as_what_was_worked_out(beamtime):
    from isaac_api.local_import import plain_asks as PA
    from isaac_api.local_import import plain_questions as P

    _, out = beamtime
    b = M.load(out)
    payload = Q.consolidate(b)
    page = [q for q in payload["questions"] if q.get("resolved_by")]
    assert {q["kind"] for q in page} == {Q.ENV_CONVENTION_KIND, Q.QUALITY_REMARK_KIND}
    shown = {q["kind"]: q for q in PA.annotate(page, b, out, payload)}
    env = shown[Q.ENV_CONVENTION_KIND]
    assert env["ask"].startswith("I worked this out: the 22 measurements (")
    assert ("held at a potential in electrolyte were operando, because the convention the scientists gave for "
            "potential-held runs at this beamline") in env["ask"]
    assert env["ask"].endswith("tell me if it's wrong.") and "?" not in env["ask"] and P.not_plain(env["ask"]) is None
    assert env["suggested"]["value"] == "operando" and {o["value"] for o in env["answer"]["options"]} >= {"in_situ", "per_run"}
    remark = shown[Q.QUALITY_REMARK_KIND]
    assert remark["ask"].startswith("I worked this out: the records this logbook remark is about are kept")
    assert remark["plain_detail"] == P.RESOLVED_DETAIL


# --- 10. reference and alignment groups ---------------------------------------------------------------------------------


def test_a_reference_group_that_can_never_be_a_record_is_not_asked(tmp_path):
    units = {**UNITS, "22_Ir_foil_filter10": [10, 10]}
    _, out = _import(tmp_path, units=units)
    b = M.load(out)
    foil = _rid(b, "22_")
    g = _group_of(b, foil)
    assert (g.get("role") or "sample") != "sample" and B.taken_rule(g) is None
    held = Q.held_groups(b, Q.consolidate(b))
    assert all(h.get("informational") for h in held if h["group_id"] == g["group_id"])
    assert g["group_id"] not in {x for x in Q.held_question_ids(held)}


# --- the independent review of 5h (C1, I1-I7, minors) ---------------------------------------------------------------------


def test_c1_a_row_remark_that_says_not_to_use_a_file_holds_its_group_and_is_asked(tmp_path):
    notes = _notes()
    i = notes.index("\t09")  # the File Number cell of file 09: its Notes cell is four lines below
    notes[i + 3] = "\tbad scans, do not use"
    _, out = _import(tmp_path, notes=notes)
    b = M.load(out)
    g = _group_of(b, _rid(b, "09_"))
    assert B.taken_rule(g) is None
    assert any("a logbook remark says not to use it" in p and "bad scans, do not use" in p for p in B.group_problems(b, g))
    [q] = [q for q in Q.consolidate(b)["questions"] if q["kind"] == Q.QUALITY_REMARK_KIND and not q.get("informational")]
    assert q["tier"] == Q.TIER_CONFLICT and "It says not to use them" in q["text"]
    assert {"kind": "record_group", "id": g["group_id"]} in q["targets"]
    # kept by the scientist: the record carries the remark, quoted
    M.decide_question(out, question_id=q["question_id"], decision="confirm", value=None, only=f"group:{g['group_id']}",
                      **BY)
    R.build_records(out)
    comp = json.loads((out / "drafts" / f"{g['group_id']}.composition.json").read_text())
    assert comp["logbook_remarks"][0]["text"] == "bad scans, do not use"


def test_i1_a_remarked_records_curve_is_not_approved_by_the_one_yes_and_its_notes_carry_only_the_remark(clean):
    bdir, gid = clean
    b = M.load(bdir)
    rid = next(r["run_id"] for r in b["runs"] if r["run_key"] in next(g for g in b["record_groups"]
                                                                       if g["group_id"] == gid)["member_run_keys"])
    src = next(s["source_id"] for s in b["sources"] if "notes" in str(s.get("relative_path")).lower()) \
        if any("notes" in str(s.get("relative_path")).lower() for s in b["sources"]) else b["sources"][0]["source_id"]
    b["data_quality_notes"].append({"note_id": "dq-999", "text": "SYNTHETIC: did not work", "run_ids": [rid],
                                    "source_id": src, "locator": "line 99 table 9 row 1 column `Notes` (file number 99)",
                                    "label": "Data Quality Note", "writes_qc_status": False,
                                    "legacy_number_shared": False, "value_state": "source_recorded"})
    M.save_bundle(bdir, b)
    RPT._add_curve(bdir, gid)
    R.build_records(bdir)
    draft = json.loads((bdir / "drafts" / f"{gid}.draft.json").read_text())
    said = draft["series"][0].get("notes") or ""
    assert "“SYNTHETIC: did not work”" in said and "you decide" not in said and "Kept" not in said
    out = RV.review(bdir)
    [curve] = out["curves"]
    assert curve["remarks"] == ["SYNTHETIC: did not work"] and out["curves_one_by_one"]["result_ids"] == ["p-zz"]
    RV.accept(bdir, by=BY["by"], listing=out["listing"], apply=True)
    r = RPT._result(M.load(bdir), "p-zz")
    assert r["state"] != B.STATE_SCIENTIST_CONFIRMED  # not approved by the one yes: approved on its own, or rejected


def test_i2_a_series_fill_cites_what_states_the_reaction_and_the_series_own_witnesses(tmp_path):
    head = ("Oxygen bubbles formed at the anode during every hold.", "")
    notes = _notes(head=head, reaction=None, section_lines=("Cell: H-cell",))
    root, out = _import(tmp_path, units={**UNITS, **SECTIONLESS}, notes=notes)
    n = notes.index(head[0]) + 1
    finding = {"field_path": "context.electrochemistry.reaction", "value": "OER",
               "applies_to": {"scope": "runs", "runs": [s for s in UNITS if s.startswith("01_")]},
               "source": {"path": F.NOTES, "locator": f"line {n}"}, "quote": head[0], "strength": "inferred",
               "reasoning": "synthetic"}
    M.annotate_from_readings(out, {"format": S.READINGS_FORMAT, "findings": [finding]}, model_id=MODEL, apply=True,
                             root=root)
    b = M.load(out)
    ctx = B.fill_context(b)
    m = _miss(b, DRIVE, _rid(b, "22_"))
    witnesses, note = B.common_sense_fill_witnesses(b, m, ctx)
    assert any(w.get("method") == "ai_interpretation" and w.get("quote") == head[0] for w in witnesses)
    assert any(w.get("quote") and "H-cell" in str(w.get("quote")) for w in witnesses)  # another series run's cell
    assert "an electrochemical measurement" in note and "while running" not in note and CS.SERIES_BECAUSE in note


def test_i4_elsewhere_with_no_word_in_the_notes_the_convention_is_asked(tmp_path):
    _, out = _import(tmp_path, folder="SYN_unknown_beamline_beamtime")
    b = M.load(out)
    assert set(_rules(b, ENV).values()) == {None}
    q = _env_q(b)
    assert q["blocking"] is True and not q.get("informational")
    # the beamtime's own word still fills, anywhere
    _, out2 = _import(tmp_path / "w", folder="SYN_unknown_beamline_beamtime",
                      notes=_notes(head=("Every hold was measured operando.", "")))
    assert {(c.get("fill") or {}).get("rule_id") for c in M.load(out2)["candidates"]
            if c["target_field_path"] == ENV and c["run_id"]} == {B.FILL_OPERANDO_RULE_ID}


@pytest.mark.parametrize("line, split", [("Reference: reversible hydrogen electrode", False), ("rhe throughout", False),
                                         ("Potentials vs NHE in the base cells", True),
                                         ("the saturated calomel electrode was also used", True),
                                         ("MSE for the acid cell", True)])
def test_i5_every_reference_name_in_any_case_counts(tmp_path, line, split):
    _, out = _import(tmp_path, notes=_notes(head=(line, "")))
    b = M.load(out)
    assert set(_rules(b, SCALE).values()) == ({None} if split else {B.FILL_SCALE_RULE_ID})
    assert B.reference_scales("she said so") == set() and B.reference_scales("vs SHE") == {"SHE"}


def test_i5_a_scale_candidate_on_any_run_splits_the_evidence(beamtime):
    b = copy.deepcopy(M.load(beamtime[1]))
    rid = _rid(b, "12_")
    b["candidates"].append({**next(c for c in b["candidates"] if c["run_id"] == rid),
                            "candidate_id": "cand-syn-scale", "target_field_path": SCALE, "value": "Ag/AgCl"})
    assert CS.scale_fill_basis(b, _miss(b, SCALE, _rid(b, "06_")), B.fill_context(b)) is None


def test_i6_whole_numbers_and_the_logbook_rows_and_only_the_reading_the_grouping_used(tmp_path):
    assert not CS._note_supports("after500Cycling", "after 1500 mV cycling")
    assert CS._note_supports("after1500mVCycling", "Sets the working potential to 0.1 V (after 1500 mV cycling)")
    stem = "05_01_ZZ1_acid_OER_after1500mVCycling_filter10_1200mV"
    units = {(stem if k.startswith("05_") else k): v for k, v in UNITS.items()}
    notes = [x.replace("Sets the working potential to 1.2 V", "Sets the working potential to 1.2 V (after 1500 mV cycling)")
             for x in _notes()]
    _, out = _import(tmp_path, units=units, notes=notes,
                     first_lines={stem: "05_01_ZZ1_acid_OER_beforeCycling_filter10_1200mV"})
    b = M.load(out)
    assert any(r["file_number"] == 5 and "after 1500 mV cycling" in r["text"]
               for r in b["experiment"]["logbook_file_rows"])
    g = _group_of(b, _rid(b, "05_"))
    [note] = [n for n in g[B.TAKEN_KEY][B.COMMON_SENSE_KEY] if n["rule_id"] == B.CONDITION_WEIGHT_RULE_ID]
    assert note["value"] == stem and "(after 1500 mV cycling)" in note["why"]
    # the file's first line and the file name are one source: no "two against one" from them alone
    assert CS._witness_kind({"locator": "#F", "source_role": "instrument_header"}, set()) == CS._KIND_NAME


def test_i6_a_weight_against_the_reading_the_grouping_used_keeps_asking(bdir):
    b = _with_count_rates(bdir)
    g = copy.deepcopy(_group_of(b, _rid(b, "16_")))
    [c] = [x for x in B.group_condition_conflicts(b, g) if x["condition"] == "filter"]
    assert CS.condition_weight(b, c, group=g)["value"] == "20"
    for section in g["basis"].values():
        if isinstance(section, dict) and "filter" in section:
            section["filter"] = {**section["filter"], "value": "35", "kind": "literal"}
    assert CS.condition_weight(b, c, group=g) is None


@pytest.mark.parametrize("flag", sorted(CS.HARD_CURVE_FLAGS))
def test_i7_these_flags_keep_a_curve_asked(clean, flag):
    bdir, gid = clean
    RPT._add_curve(bdir, gid, verdict="warn", flags=(flag,))
    r = RPT._result(M.load(bdir), "p-zz")
    assert B.TAKEN_KEY not in r and B.curve_colour(r) == B.COLOUR_RED


def test_i7_a_qc_fail_keeps_a_curve_asked(clean):
    bdir, gid = clean
    RPT._add_curve(bdir, gid, verdict="fail")
    assert B.TAKEN_KEY not in RPT._result(M.load(bdir), "p-zz")


def test_minor_the_convention_counts_the_series_runs_too(tmp_path):
    _, out = _import(tmp_path, units={**UNITS, **SECTIONLESS})
    b = M.load(out)
    q = _env_q(b)
    assert q["informational"] and q["resolved_by"]["measurements"] == len(_held_runs(b)) == len(UNITS) + 2


def test_minor_a_checked_stated_reading_of_the_environment_stays_green_over_the_rule(tmp_path):
    line = "Measured in situ in the flow cell."
    notes = _notes(section_lines=())
    notes.insert(notes.index("RHE electrode") + 1, line)  # in sample 1's own section
    root, out = _import(tmp_path, notes=notes)
    finding = {"field_path": ENV, "value": "in_situ", "applies_to": {"scope": "runs", "runs": ZZ1[:1]},
               "source": {"path": F.NOTES, "locator": f"line {notes.index(line) + 1}"}, "quote": line,
               "strength": "stated", "reasoning": "synthetic: the line says in situ"}
    M.annotate_from_readings(out, {"format": S.READINGS_FORMAT, "findings": [finding]}, model_id=MODEL, apply=True,
                             root=root)
    b = M.load(out)
    c = next(c for c in b["candidates"] if c["target_field_path"] == ENV and c["run_id"] == _rid(b, "01_"))
    # green (the line read word for word), never the yellow common-sense rule
    assert c["fill"]["rule_id"] != B.FILL_OPERANDO_RULE_ID and not B.is_yellow(c)
    assert B.FILL_RULE_COLOURS[c["fill"]["rule_id"]] == B.COLOUR_GREEN
    other = next(o for o in [*b["candidates"], *b["missing_values"]] if o["target_field_path"] == ENV
                 and o["run_id"] == _rid(b, "06_"))
    # another sample's run, with no line of its own: the rule, with the beamtime's own word
    assert other["fill"] == {"rule_id": B.FILL_OPERANDO_RULE_ID, "value": "in_situ"}


@pytest.mark.parametrize("text, wrong", [("no problem", False), ("not noisy", False), ("without issues", False),
                                         ("potentiostat jumped", True), ("did not work", True), ("bad", True),
                                         ("No issues; the second scan drifted", True)])
def test_minor_went_wrong_words_are_negation_aware(text, wrong):
    assert CS.says_went_wrong(text) is wrong


def test_minor_the_review_says_each_values_own_reason(beamtime, bdir):
    R.build_records(bdir)
    out = RV.review(bdir)
    [scale] = [v for f in out["fields"] if f["path"] == SCALE for v in f["values"]]
    said = {x["reason"].split(" (")[0] for x in scale["reasons"]}
    assert any(r.startswith("this run's own logbook section names RHE") for r in said)
    assert any(r.startswith("the only scale this logbook names is RHE") for r in said)
    assert "Here: " in RV.render(out)


# --- the re-review: a remark that names scans is the scan selection's, never a whole-record question --------------------


def _with_row_note(note: str) -> list[str]:
    notes = _notes()
    i = notes.index("\t09")  # the File Number cell of file 09: its Notes cell is four lines below
    notes[i + 3] = f"\t{note}"
    return notes


@pytest.mark.parametrize("note", ["probably need to discard first 2 scans or so.",
                                  "Discard the first scan - potential wasn't applied as I loaded the new setup"])
def test_a_remark_that_names_scans_keeps_the_group_and_asks_nothing(tmp_path, note):
    _, out = _import(tmp_path, notes=_with_row_note(note))
    b = M.load(out)
    g = _group_of(b, _rid(b, "09_"))
    assert B.taken_rule(g) == B.GROUP_CLEAN_RULE_ID
    [kept] = [n for n in g[B.TAKEN_KEY][B.COMMON_SENSE_KEY] if n["rule_id"] == B.LOGBOOK_REMARK_RULE_ID]
    assert kept["text"] == note and kept["scans"] is True
    assert CS.SCAN_REMARK_SAID in CS.remark_said(kept) and "“" + note + "”" in CS.remark_said(kept)
    assert not [q for q in Q.consolidate(b)["questions"] if q["kind"] == Q.QUALITY_REMARK_KIND and not q.get("informational")]
    assert not any("says not to use it" in p for p in B.group_problems(b, g))


def test_a_remark_that_rejects_the_file_is_still_held_and_asked(tmp_path):
    _, out = _import(tmp_path, notes=_with_row_note("do not use this file"))
    b = M.load(out)
    g = _group_of(b, _rid(b, "09_"))
    assert B.taken_rule(g) is None and any("says not to use it" in p for p in B.group_problems(b, g))
    assert [q for q in Q.consolidate(b)["questions"] if q["kind"] == Q.QUALITY_REMARK_KIND and not q.get("informational")]


@pytest.mark.parametrize("text, scans", [("discard scans 1-3", True), ("discard scan #4", True),
                                         ("discard the last scan", True), ("discard this sample", False),
                                         ("bad scans, do not use", False)])
def test_what_a_discard_remark_rejects(text, scans):
    assert CS.says_discard(text) and CS.discards_file(text) is (not scans)


@pytest.mark.parametrize("text", ["sample not stable, data noisy", "Nothing changed but it drifted"])
def test_a_negation_never_reaches_across_a_comma_or_but(text):
    assert CS.says_went_wrong(text)


def test_hg_bar_hgo_is_a_scale_name():
    assert B.reference_scales("vs Hg|HgO") == {"Hg/HgO"} == B.reference_scales("vs Hg/HgO")
