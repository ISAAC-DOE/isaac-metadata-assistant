"""Slice 5i (bundle format 1.28.0, fill rule set 9, DEC-107): ANCHORED KNOWLEDGE, the middle ground between the
deterministic rules and Claude's own knowledge.

The owner's direction (29 Nov 2026): "the skill should be a mix between deterministic and also AI, so find a medium that
combines them that gets the best results." A reading of strength ``knowledge`` (Claude's general knowledge) is allowed
only for a few fields where knowledge is safe, only with an ANCHOR (the exact token of the files it rests on, checked to
be there), and fills YELLOW, as a guess, by ``isaac.fill.anchored_knowledge.v1``, never over anything the files or the
scientist say.

SYNTHETIC data only: the committed multi-operator corpus (year 2100, samples ZZ1..ZZ3) under invented folder names
(``ZZLS`` is an invented facility; "Quillfeather", "Zelda", "Brambleton" are invented people); every memo line invented.
Also (the review of slice 5h): a run's electrochemistry corroboration cites its own section before a beamtime-wide line.
"""

from __future__ import annotations

import copy
import json
import shutil
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_local_import_common_sense as CST  # noqa: E402
import test_local_import_review_page as RPT  # noqa: E402

from isaac_api.local_import import bundle as B  # noqa: E402
from isaac_api.local_import import cli  # noqa: E402
from isaac_api.local_import import mutations as M  # noqa: E402
from isaac_api.local_import import questions as Q  # noqa: E402
from isaac_api.local_import import records as R  # noqa: E402
from isaac_api.local_import import review as RV  # noqa: E402
from isaac_api.local_import import review_page as RP  # noqa: E402
from isaac_api.local_import import suggestions as S  # noqa: E402

from tests_support_records import SEMANTICS, fake_upstream_env, pristine_bundle  # noqa: E402,F401

#: an invented facility (no fingerprint names it, so nothing deterministic fills the facility or the organization)
FOLDER = "ZZLS_BL152_2031-01_Quillfeather_ZzTestCat"
MEMO = "SYN_knowledge_memo.txt"
MODEL = "syn-reader-model"
BY = {"by": "SYN Scientist", "orcid": None}
GROUP, ORG = B.GROUP_FILL_PATH, B.ORGANIZATION_FILL_PATH
FACILITY, FAC_ORG = "system.facility.facility_name", "system.facility.organization"
MATERIAL, FORMULA = "sample.material.name", "sample.material.formula"
SETPOINT, ENV = "context.electrochemistry.potential_setpoint_V", "context.environment"
#: a readme that agrees with the folder's PI and names no full name: the folder fills "Quillfeather group"
README = "# 2031-01_Quillfeather\n\nZz\n"
MEMO_LINES = {
    1: "# SYNTHETIC FIXTURE -- NOT INSTRUMENT OUTPUT. Every value below is invented.",
    3: "SYNTHETIC: sample ZZ1 is TiO2 powder pressed on carbon paper",
    5: "SYNTHETIC: the cell was lent by Brambleton for the week",
    7: "SYNTHETIC: sample ZZ2 is IrO2 on glassy carbon",
}
RUNS_ZZ1 = ["run-001", "run-002", "run-003"]


@pytest.fixture(scope="module", autouse=True)
def _vendored_schema_basis(tmp_path_factory):
    """No portal validator installed (as in CI), so the question set does not depend on the machine."""
    d = tmp_path_factory.mktemp("no-validator")
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("ISAAC_PORTAL_VALIDATOR_DIR", str(d))
        mp.setenv("ISAAC_PORTAL_VALIDATOR_PYTHON", str(d / "python"))
        yield


def _import(root: Path, folder: str = FOLDER, readme: str | None = README) -> tuple[Path, Path]:
    src = root / folder
    shutil.copytree(SEMANTICS, src)
    if readme is not None:
        (src / "readme.txt").write_text(readme, encoding="utf-8")
    (src / MEMO).write_text("\n".join(MEMO_LINES.get(n, f"synthetic memo filler line {n}") for n in range(1, 10)) + "\n",
                            encoding="utf-8")
    out = root / "bundle"
    assert cli.main(["import", str(src), "--out", str(out)]) == 0
    return src, out


@pytest.fixture(scope="module")
def imported(tmp_path_factory) -> tuple[Path, Path]:
    return _import(tmp_path_factory.mktemp("knowledge"))


@pytest.fixture()
def bdir(imported, tmp_path) -> Path:
    target = tmp_path / "bundle"
    shutil.copytree(imported[1], target)
    return target


@pytest.fixture()
def src(imported) -> Path:
    return imported[0]


def _known(path: str, value, anchor: dict | None, *, scope=None) -> dict:
    f = {"field_path": path, "value": value, "strength": B.KNOWLEDGE,
         "applies_to": scope or {"scope": "experiment"}, "reasoning": "synthetic: what Claude knows"}
    if anchor is not None:
        f["anchor"] = anchor
    return f


def _folder(token: str) -> dict:
    return {"token": token, "where": "folder_name"}


def _line(token: str, n: int) -> dict:
    return {"token": token, "where": "file", "path": MEMO, "locator": f"line {n}"}


def _apply(bdir: Path, src: Path, *findings, apply: bool = True) -> dict:
    return M.annotate_from_readings(bdir, {"format": S.READINGS_FORMAT, "findings": list(findings)}, model_id=MODEL,
                                    apply=apply, root=src)


def _miss(b: dict, path: str, run_id: str | None) -> dict:
    return next(m for m in b["missing_values"] if m["target_field_path"] == path and m["run_id"] == run_id
                and not B.is_answer_slot(m))


def _cand(b: dict, path: str, run_id: str) -> dict:
    return next(c for c in b["candidates"] if c["target_field_path"] == path and c["run_id"] == run_id)


def _fill(o: dict) -> tuple:
    return (o.get("fill") or {}).get("rule_id"), (o.get("fill") or {}).get("value"), o.get("value_state")


def _refused(done: dict) -> list[str]:
    return [s.get("refused") for s in done["skipped"]]


def _sample_runs(b: dict, label: str) -> list[str]:
    return sorted(r["run_id"] for r in b["runs"] if f"_{label}_" in r["stem"])


# --- 0. the version, the registry, the schema ----------------------------------------------------------------------


def test_the_format_is_1_28_0_rule_set_9_and_knowledge_is_a_yellow_guess_of_its_own():
    assert B.FORMAT_VERSION == "1.32.0" == B._VERSION_ORDER[-1] and B.FILL_RULE_SET == 12
    assert "DEC-107" in B.CHANGES_ADDED_IN["1.28.0"]
    rule = B.FILL_KNOWLEDGE_RULE_ID
    assert rule == "isaac.fill.anchored_knowledge.v1" and B.FILL_RULES[rule].startswith(rule + ": ")
    assert B.FILL_RULE_COLOURS[rule] == B.COLOUR_YELLOW and rule in B.GUESS_RULES and rule not in B.DEDUCTION_RULES
    assert set(B.KNOWLEDGE_FIELDS) == {GROUP, ORG, FACILITY, FAC_ORG, MATERIAL}
    schema = B.bundle_schema()
    assert rule in schema["$defs"]["fill"]["properties"]["rule_id"]["enum"]
    ai = schema["$defs"]["ai_interpretation"]
    assert B.KNOWLEDGE in ai["properties"]["strength"]["enum"] and "anchor" in ai["properties"]
    assert ai["allOf"][0]["then"] == {"required": ["anchor"]}
    assert RV.KNOWLEDGE_LABEL == "From my general knowledge" == RP.LABELS["knowledge"]
    assert RP.COLOUR_OF_LABEL["knowledge"] == B.COLOUR_YELLOW and "knowledge" in RV.FINAL_KINDS


# --- 1. the group: the PI in full, anchored on the folder's surname ----------------------------------------------------


def test_a_group_full_name_anchored_on_the_folder_fills_yellow_and_replaces_the_folder_fill(bdir, src):
    b = M.load(bdir)
    assert _fill(_miss(b, GROUP, None)) == (B.FILL_GROUP_RULE_ID, "Quillfeather group", B.STATE_FILLED)
    done = _apply(bdir, src, _known(GROUP, "Zelda Quillfeather group", _folder("Quillfeather")))
    assert done["applied"] and done["interpretations"] == 1 and done["quote_check"]["failed"] == 0
    b = M.load(bdir)
    m = _miss(b, GROUP, None)
    assert _fill(m) == (B.FILL_KNOWLEDGE_RULE_ID, "Zelda Quillfeather group", B.STATE_GUESSED)
    assert B.is_yellow(m) and m["eligibility_for_official_record"]["eligible"]
    [i] = [i for i in b["ai_interpretations"] if i["strength"] == B.KNOWLEDGE]
    assert i["anchor"]["token"] == "Quillfeather" and i["anchor"]["where"] == "folder_name"
    assert i["anchor"]["check"]["checker"] == B.ANCHOR_CHECKER_ID and "quote_check" not in i
    assert B.knowledge_reason(i) == "from Claude's general knowledge, anchored on 'Quillfeather' in the folder name"
    assert B.validate_bundle(b) == []
    # no group question is asked: the value goes to the review
    assert not [q for q in Q.consolidate(b)["questions"] if q.get("target_field_path") == GROUP and q.get("blocking")]


def test_a_knowledge_group_equal_to_the_folders_leaves_the_folder_fill(bdir, src):
    _apply(bdir, src, _known(GROUP, "Quillfeather group", _folder("Quillfeather")))
    assert _fill(_miss(M.load(bdir), GROUP, None))[0] == B.FILL_GROUP_RULE_ID


def test_a_group_naming_another_person_is_a_disagreement_and_asked(bdir, src):
    """Anchored on a real word of a file (the memo names "Brambleton"), but not the folder's PI: neither fills."""
    done = _apply(bdir, src, _known(GROUP, "Yorick Brambleton group", _line("Brambleton", 5)))
    assert done["applied"] and done["interpretations"] == 1
    b = M.load(bdir)
    m = _miss(b, GROUP, None)
    assert "fill" not in m and m["value_state"] not in B.FILL_STATES
    ctx = B.fill_context(b)
    assert "another person" in B.knowledge_refusal(b, "missing_value", m, ctx)


def test_a_full_name_the_files_give_otherwise_beats_knowledge(tmp_path):
    src, out = _import(tmp_path, readme="# 2031-01_Quillfeather\n# PI: Ada Quillfeather (synthetic)\n")
    assert _fill(_miss(M.load(out), GROUP, None))[:2] == (B.FILL_GROUP_RULE_ID, "Ada Quillfeather group")
    _apply(out, src, _known(GROUP, "Zelda Quillfeather group", _folder("Quillfeather")))
    b = M.load(out)
    assert _fill(_miss(b, GROUP, None))[:2] == (B.FILL_GROUP_RULE_ID, "Ada Quillfeather group")
    assert "in full otherwise" in B.knowledge_refusal(b, "missing_value", _miss(b, GROUP, None), B.fill_context(b))


def test_two_knowledge_readings_that_disagree_fill_nothing(bdir, src):
    _apply(bdir, src, _known(GROUP, "Zelda Quillfeather group", _folder("Quillfeather")),
           _known(GROUP, "Zora Quillfeather group", _folder("Quillfeather")),
           _known(ORG, "Zz Zeta Light Source", _folder("ZZLS")),
           _known(ORG, "ZZLS National Laboratory", _folder("ZZLS")))
    b = M.load(bdir)
    # the group keeps the folder's own fill (both name its PI); the organization, which nothing else fills, is asked
    assert _fill(_miss(b, GROUP, None))[0] == B.FILL_GROUP_RULE_ID
    org = _miss(b, ORG, None)
    assert "fill" not in org and "disagree" in B.knowledge_refusal(b, "missing_value", org, B.fill_context(b))
    assert any(q for q in Q.consolidate(b)["questions"] if q.get("target_field_path") == ORG
               or ORG in (q.get("fields") or {}))


def test_a_decision_always_wins(bdir, src):
    b = M.load(bdir)
    vid = _miss(b, GROUP, None)["value_id"]
    M.decide(bdir, target_ids=[vid], decision="correct", value="Quillfeather group", **BY)
    _apply(bdir, src, _known(GROUP, "Zelda Quillfeather group", _folder("Quillfeather")))
    m = _miss(M.load(bdir), GROUP, None)
    assert m["value_state"] == B.STATE_SCIENTIST_CONFIRMED and "fill" not in m
    # a decision of another group's target (here: an answer naming another organization) disputes a beamtime field
    b = M.load(bdir)
    M.decide(bdir, target_ids=[_miss(b, ORG, None)["value_id"]], decision="correct", value="SYN University", **BY)
    _apply(bdir, src, _known(ORG, "Zz Zeta Light Source", _folder("ZZLS")))
    org = _miss(M.load(bdir), ORG, None)
    assert org["value_state"] == B.STATE_SCIENTIST_CONFIRMED and "fill" not in org


# --- 2. refused at load ---------------------------------------------------------------------------------------------


def test_refused_without_an_anchor_or_with_one_that_is_not_there(bdir, src):
    done = _apply(bdir, src, _known(GROUP, "Zelda Quillfeather group", None),
                  _known(GROUP, "Zelda Quillfeather group", {"where": "folder_name"}),
                  _known(GROUP, "Zelda Quillfeather group", _folder("Quillfeathers")),  # not a token of the name
                  _known(GROUP, "Zelda Brambleton group", _folder("Brambleton")),  # in a file, not in the folder name
                  _known(ORG, "Zz Zeta Light Source", _line("ZZLS", 5)),  # not on that line
                  _known(ORG, "Zz Zeta Light Source", {"token": "ZZLS", "where": "elsewhere"}))
    assert _refused(done) == ["no_anchor", "no_anchor", "anchor_not_found", "anchor_not_found", "anchor_not_found",
                              "no_anchor"]
    assert done["interpretations"] == 0
    b = M.load(bdir)
    assert not [i for i in b["ai_interpretations"] if i.get("strength") == B.KNOWLEDGE]
    assert _fill(_miss(b, GROUP, None))[0] == B.FILL_GROUP_RULE_ID


def test_refused_for_a_field_knowledge_never_gives(bdir, src):
    """Never a measured or scientific value: a potential, the environment, a formula's composition."""
    done = _apply(bdir, src, _known(SETPOINT, 1.2, _folder("Quillfeather"), scope={"scope": "runs", "runs": ["run-001"]}),
                  _known(ENV, "operando", _folder("ZzTestCat"), scope={"scope": "runs", "runs": ["run-001"]}),
                  _known(FORMULA, "TiO2", _line("TiO2", 3), scope={"scope": "samples", "samples": ["ZZ1"]}))
    assert _refused(done) == ["knowledge_not_allowed"] * 3
    assert "never gives" in done["skipped"][0]["reason"] and "measured" in done["skipped"][0]["reason"]


def test_the_validator_refuses_a_knowledge_reading_without_an_anchor_or_with_an_edited_one(bdir, src):
    _apply(bdir, src, _known(GROUP, "Zelda Quillfeather group", _folder("Quillfeather")))
    b = M.load(bdir)
    i = next(i for i in b["ai_interpretations"] if i["strength"] == B.KNOWLEDGE)
    edited = copy.deepcopy(b)
    j = next(x for x in edited["ai_interpretations"] if x["interpretation_id"] == i["interpretation_id"])
    j["proposed_value"] = "Zara Quillfeather group"
    assert any("anchor.check.reading_sha256" in e for e in B.validate_bundle(edited))
    edited = copy.deepcopy(b)
    j = next(x for x in edited["ai_interpretations"] if x["interpretation_id"] == i["interpretation_id"])
    j["anchor"]["token"] = "ZzOther"
    assert any("is not a token of the imported folder's name" in e for e in B.validate_bundle(edited))
    edited = copy.deepcopy(b)
    next(x for x in edited["ai_interpretations"] if x["interpretation_id"] == i["interpretation_id"]).pop("anchor")
    assert any("anchor" in e for e in B.validate_bundle(edited))


def test_knowledge_is_no_dissent_of_what_the_files_give(bdir, src):
    """A knowledge reading that differs from a file rule's value never blocks it: the file rule fills, knowledge waits."""
    b = M.load(bdir)
    before = {m["value_id"]: _fill(m) for m in b["missing_values"] if m.get("fill")}
    _apply(bdir, src, _known(GROUP, "Yorick Brambleton group", _line("Brambleton", 5)))
    after = {m["value_id"]: _fill(m) for m in M.load(bdir)["missing_values"] if m.get("fill")}
    moved = {k for k in before if before[k] != after.get(k)}
    assert moved == {_miss(b, GROUP, None)["value_id"]}  # only the folder's group, which it disagrees with


def test_never_when_a_file_or_a_reading_states_another_value(bdir, src):
    """A checked stated reading of the organization (the memo's own words) and a knowledge one that differs: the
    knowledge never fills."""
    memo_org = {"field_path": ORG, "value": "the cell was lent by Brambleton", "applies_to": {"scope": "experiment"},
                "source": {"path": MEMO, "locator": "line 5"}, "quote": MEMO_LINES[5], "strength": "inferred",
                "reasoning": "synthetic"}
    _apply(bdir, src, memo_org, _known(ORG, "Zz Zeta Light Source", _folder("ZZLS")))
    b = M.load(bdir)
    org = _miss(b, ORG, None)
    assert (org.get("fill") or {}).get("rule_id") != B.FILL_KNOWLEDGE_RULE_ID
    assert B.knowledge_refusal(b, "missing_value", org, B.fill_context(b)) is not None


# --- 3. organization and facility long names --------------------------------------------------------------------------


def test_the_organization_and_the_facilitys_full_name_from_knowledge(bdir, src):
    b = M.load(bdir)
    assert "fill" not in _miss(b, ORG, None) and "fill" not in _miss(b, FACILITY, "run-001")  # no fingerprint agrees
    done = _apply(bdir, src, _known(ORG, "Zz Zeta Light Source", _folder("ZZLS")),
                  _known(FACILITY, "Zz Zeta Light Source", _folder("ZZLS")),
                  _known(FAC_ORG, "ZZLS Zeta Accelerator Laboratory", _folder("ZZLS")))  # the anchor is a word of it
    assert done["applied"] and not done["skipped"]
    b = M.load(bdir)
    assert _fill(_miss(b, ORG, None)) == (B.FILL_KNOWLEDGE_RULE_ID, "Zz Zeta Light Source", B.STATE_GUESSED)
    runs = sorted({m["run_id"] for m in b["missing_values"] if m["target_field_path"] == FACILITY and m["run_id"]})
    assert runs and all(_fill(_miss(b, FACILITY, r))[:2] == (B.FILL_KNOWLEDGE_RULE_ID, "Zz Zeta Light Source")
                        for r in runs)
    assert _fill(_miss(b, FAC_ORG, runs[0]))[1] == "ZZLS Zeta Accelerator Laboratory"
    assert B.validate_bundle(b) == []


def test_knowledge_never_beats_the_facility_the_folder_and_the_headers_agree_on(tmp_path):
    """SSRL BL15-2 is the corpus's own fingerprint: the facility rule fills green and knowledge never replaces it."""
    src, out = _import(tmp_path, folder="SSRL_BL152_2031-01_Quillfeather_ZzTestCat")
    _apply(out, src, _known(FACILITY, "SSRL Zz Light Source", _folder("SSRL")))
    b = M.load(out)
    assert _fill(_miss(b, FACILITY, "run-001"))[0] == B.FILL_FACILITY_RULE_ID


# --- 4. a formula's long name, only when the formula is stated ----------------------------------------------------------


def test_a_material_long_name_only_for_a_formula_a_file_states(bdir, src):
    """A memo line binds to the sample's runs by their names: once the naming is settled (grouped, no counter question),
    as for any reading; before, the knowledge waits as a stated reading would."""
    zz1 = {"scope": "samples", "samples": ["ZZ1"]}
    early = _apply(bdir, src, _known(MATERIAL, "titanium dioxide", _line("TiO2", 3), scope=zz1))
    assert early["interpretations"] >= 1 and not early["skipped"]
    b = M.load(bdir)
    c = _cand(b, MATERIAL, _sample_runs(b, "ZZ1")[0])
    assert "fill" not in c and "naming" in B.knowledge_refusal(b, "candidate", c, B.fill_context(b))
    M.group(bdir)
    assert B.naming_check(M.load(bdir)) in B.NAMING_SETTLED
    b = M.load(bdir)
    zz1 = _sample_runs(b, "ZZ1")
    assert zz1 and all(_cand(b, MATERIAL, r)["value"] is None for r in zz1)  # the files read only the label
    done = _apply(bdir, src, _known(MATERIAL, "titanium dioxide", _line("TiO2", 3),
                                    scope={"scope": "samples", "samples": ["ZZ1"]}))
    assert done["applied"] and not done["skipped"], done["skipped"]
    b = M.load(bdir)
    for r in zz1:
        assert _fill(_cand(b, MATERIAL, r)) == (B.FILL_KNOWLEDGE_RULE_ID, "titanium dioxide", B.STATE_GUESSED), r
    others = [r["run_id"] for r in b["runs"] if r["run_id"] not in zz1 and r.get("run_candidate")]
    assert all((_cand(b, MATERIAL, r).get("fill") or {}).get("rule_id") != B.FILL_KNOWLEDGE_RULE_ID for r in others)
    assert B.validate_bundle(b) == []


def test_no_material_long_name_when_the_formula_is_not_stated(bdir, src):
    zz1 = {"scope": "samples", "samples": ["ZZ1"]}
    done = _apply(bdir, src,
                  _known(MATERIAL, "titanium dioxide", _line("TiO2", 9), scope=zz1),  # not within 3 lines of line 9
                  _known(MATERIAL, "titanium dioxide", _folder("ZzTestCat"), scope=zz1),  # a name, not a stated formula
                  _known(MATERIAL, "zz test cat", _line("Brambleton", 5), scope=zz1),  # no formula at all
                  _known(MATERIAL, "TiO2", _line("TiO2", 3), scope=zz1))  # the formula again, no long name
    assert _refused(done) == ["anchor_not_found", "knowledge_not_allowed", "knowledge_not_allowed",
                              "knowledge_not_allowed"]


def test_no_material_long_name_where_the_run_states_another_formula(bdir, src):
    M.group(bdir)
    _apply(bdir, src, _known(MATERIAL, "titanium dioxide", _line("TiO2", 3), scope={"scope": "samples", "samples": ["ZZ1"]}))
    b = M.load(bdir)
    rid = _sample_runs(b, "ZZ1")[0]
    c = _cand(b, MATERIAL, rid)
    assert _fill(c)[0] == B.FILL_KNOWLEDGE_RULE_ID
    # the run's own files now state another formula (an in-memory candidate of the formula, as a reader would give)
    edited = copy.deepcopy(b)
    f = copy.deepcopy(c)
    f.update(candidate_id="cand-9999", target_field_path=FORMULA, statement_key="sample_formula", value="IrO2",
             engine_candidate_id="syn::sample_formula", readings=[], fill=None)
    f.pop("fill", None)
    edited["candidates"].append(f)
    ctx = B.fill_context(edited)
    assert "another formula" in B.knowledge_refusal(edited, "candidate", _cand(edited, MATERIAL, rid), ctx)


# --- 5. the review, the page, the final check; the draft and the export ---------------------------------------------


def test_the_review_and_the_page_say_from_my_general_knowledge(pristine_bundle, tmp_path):  # noqa: F811
    bdir = tmp_path / "b"
    shutil.copytree(pristine_bundle, bdir)
    assert cli.main(["bundle", "group", str(bdir)]) == 0
    RPT._make_clean(bdir)
    done = _apply(bdir, SEMANTICS, _known(ORG, "ZzTest Multi Operator Institute", _folder("operator")))
    assert done["applied"] and done["interpretations"] == 1, done
    R.build_records(bdir)
    out = RV.review(bdir)
    [v] = [v for f in out["fields"] if f["path"] == ORG for v in f["values"]]
    assert v["kind"] == "knowledge" and v["colour"] == B.COLOUR_YELLOW and v["label"] == RV.KNOWLEDGE_LABEL
    assert v["witness"]["quote"] == "operator" and v["witness"]["by"] == "the folder name"
    assert v["reasons"][0]["reason"] == "from Claude's general knowledge, anchored on 'operator' in the folder name"
    assert out["values_by_kind"]["knowledge"] >= 1
    text = RV.render(out)
    assert f"{RV.KNOWLEDGE_LABEL} — anchored on your files" in text and "from my general knowledge" in text
    page = RP.render_page(RP.page_data(bdir))
    assert RV.KNOWLEDGE_LABEL in RP.visible_text(page) and "ZzTest Multi Operator Institute" in page


def test_the_draft_validates_the_export_passes_and_the_final_check_lists_it(pristine_bundle, tmp_path,  # noqa: F811
                                                                            fake_upstream_env):  # noqa: F811
    from isaac_records.draft_validator import validate_draft

    bdir = tmp_path / "b"
    shutil.copytree(pristine_bundle, bdir)
    assert cli.main(["bundle", "group", str(bdir)]) == 0
    gid = RPT._make_clean(bdir)
    RPT._add_curve(bdir, gid)
    _apply(bdir, SEMANTICS, _known(ORG, "ZzTest Multi Operator Institute", _folder("operator")))
    RPT._answer_what_blocks(bdir, gid)
    M.decide(bdir, target_ids=["p-zz"], decision="approve", value=None, qc_status="valid", **BY)
    R.build_records(bdir)
    draft = json.loads((bdir / "drafts" / f"{gid}.draft.json").read_text())
    env = draft["fields"][ORG]
    assert env["value"] == "ZzTest Multi Operator Institute" and env["status"] == "inferred"
    derivation = next(e for e in env["evidence"] if e.get("source_type") == "derivation")
    assert derivation["rule"] == B.FILL_KNOWLEDGE_RULE_ID and derivation["knowledge"] is True
    assert derivation["guess"] is True and derivation["anchor"] == {"token": "operator", "where": "folder_name"}
    witness = next(e for e in env["evidence"] if e.get("source_type") == "file_listing")
    assert witness["quote"] == "operator" and witness["strength"] == B.KNOWLEDGE
    report = validate_draft(draft)
    assert [e for e in report.errors if "attribution" in e[0]] == []
    out = tmp_path / "records"
    exported = R.export_records(bdir, out, run_portal=RPT._portal)
    assert exported["exported"], exported
    record = json.loads(next(p for p in out.glob("*.json") if not p.name.endswith(".evidence.json")
                             and p.name != R.EXPORT_INDEX).read_text())
    assert record["attribution"]["produced_by"]["organization"] == "ZzTest Multi Operator Institute"
    check = RV.final_check(out)
    [item] = [i for i in check["items"] if i["path"] == ORG]
    assert item["kind"] == "knowledge" and item["guess"] is True and item["quote"] == "operator"
    assert check["knowledge"] == 1 and "1 from my general knowledge" in check["statement"]
    text = RV.render_final_check(check, records_dir=str(out))
    assert "from my general knowledge" in text and "from my general knowledge" in RV.final_check_question(check)


def test_a_carried_answer_beats_knowledge_and_knowledge_is_never_carried(bdir, src):
    """A carry rule may replace a knowledge fill (never another rule's), and a knowledge fill is never a carry source."""
    from isaac_api.local_import import carry_over as CO

    M.group(bdir)
    _apply(bdir, src, _known(MATERIAL, "titanium dioxide", _line("TiO2", 3), scope={"scope": "samples", "samples": ["ZZ1"]}))
    b = M.load(bdir)
    c = _cand(b, MATERIAL, _sample_runs(b, "ZZ1")[0])
    assert _fill(c)[0] == B.FILL_KNOWLEDGE_RULE_ID
    ctx = B.fill_context(b)
    decision_of = B._decisions_by_target(b["scientist_decisions"])
    conflicts = B.conflict_ids_by_candidate(b)
    assert CO._open(b, "candidate", c, "ZzTest titania", ctx, decision_of, conflicts)
    guessed = {**c, "fill": {**c["fill"], "rule_id": B.FILL_READING_INFERRED_RULE_ID}}
    assert not CO._open(b, "candidate", guessed, "ZzTest titania", ctx, decision_of, conflicts)
    sample_of = {r["run_id"]: "zz1" for r in b["runs"]}
    assert not CO._sources(b, decision_of, conflicts, sample_of).get(("zz1", MATERIAL))


# --- 6. the review of 5h: a run's own section before a beamtime-wide line ----------------------------------------------


def test_a_run_cites_its_own_sections_electrolyte_never_a_general_line_it_contradicts(tmp_path):
    notes = CST._notes(head=("In ALL experiments we used 0.1 M KOH", ""), lines_4=("0.5 M H2SO4 electrolyte",))
    root, out = CST._import(tmp_path, notes=notes)
    general = notes.index("In ALL experiments we used 0.1 M KOH") + 1
    own = notes.index("0.5 M H2SO4 electrolyte") + 1
    b = M.load(out)
    zz4 = [r["stem"] for r in b["runs"] if "_ZZ4_" in r["stem"]]
    findings = [
        {"field_path": "context.electrochemistry.electrolyte.name", "value": "KOH", "applies_to": {"scope": "experiment"},
         "source": {"path": CST.F.NOTES, "locator": f"line {general}"}, "quote": "In ALL experiments we used 0.1 M KOH",
         "strength": "stated", "reasoning": "synthetic: a beamtime-wide line"},
        {"field_path": "context.electrochemistry.electrolyte.name", "value": "H2SO4",
         "applies_to": {"scope": "runs", "runs": zz4}, "source": {"path": CST.F.NOTES, "locator": f"line {own}"},
         "quote": "0.5 M H2SO4 electrolyte", "strength": "stated", "reasoning": "synthetic: the ZZ4 section"}]
    done = M.annotate_from_readings(out, {"format": S.READINGS_FORMAT, "findings": findings}, model_id=MODEL,
                                    apply=True, root=root)
    assert done["applied"] and done["quote_check"]["failed"] == 0, done
    b = M.load(out)
    ctx = B.fill_context(b)
    held = ctx["held_potential"]
    by_id = {str(i["interpretation_id"]): i for i in b["ai_interpretations"]}

    def cited(rid):
        return [by_id[ref]["quote"] for kind, ref in B.run_corroboration(held, rid) if kind == "reading"]

    rid4 = CST._rid(b, "14_")
    assert "0.5 M H2SO4 electrolyte" in cited(rid4)
    assert "In ALL experiments we used 0.1 M KOH" not in cited(rid4)
    # review I5 and the re-review: ZZ1's own name says acid, so the KOH line is cited for it only because nothing
    # agrees, and the reason says so plainly; ZZ2 (base), whose section names no electrolyte, cites it as it is
    assert "check the electrolyte" in B.corroboration_note(held, CST._rid(b, "01_"))
    assert "In ALL experiments we used 0.1 M KOH" in cited(CST._rid(b, "06_"))
    assert B.corroboration_note(held, CST._rid(b, "06_")) is None
    # and the fill's witnesses say the same: the run's own line, never the general one it contradicts
    m = CST._miss(b, ENV, rid4)
    if (m.get("fill") or {}).get("rule_id") in B.COMMON_SENSE_FILL_RULES:
        quotes = [w.get("quote") for w in B.common_sense_fill_witnesses(b, m, ctx)[0]]
        assert "In ALL experiments we used 0.1 M KOH" not in quotes


# --- 7. the independent review of 5i ----------------------------------------------------------------------------------


@pytest.mark.parametrize("path,value,anchor", [
    # C1: nothing measured rides in through a free-text field
    (MATERIAL, "titanium dioxide with 5 wt% Ir, 2 nm thick, annealed at 450 C", _line("TiO2", 3)),
    (MATERIAL, "titanium dioxide, rutile", _line("TiO2", 3)),
    (GROUP, "Quillfeather group 1.6 V vs RHE, pH 13", _folder("Quillfeather")),
    (GROUP, "Zelda Quillfeather group at 1.6 V", _folder("Quillfeather")),
    (GROUP, "Quillfeather group", _folder("Quillfeather")),  # no given name: that is the folder's own fill
    (ORG, "ZZLS 1.6 V Light Source", _folder("ZZLS")),
    (FACILITY, "Zz Zeta Light Source, pH 13", _folder("ZZLS")),
    # I1: a second person is no extension of the PI
    (GROUP, "Zelda Quillfeather and Yorick Brambleton group", _folder("Quillfeather")),
    # I2: an organization or facility rests on the token that names it, never a date or the topic
    (ORG, "Zz Zeta Light Source", _folder("2031-01")),
    (FACILITY, "Zz Zeta Light Source", _folder("ZzTestCat")),
    # I3: the long name names exactly the formula's elements
    (MATERIAL, "iridium dioxide", _line("TiO2", 3)),
    (MATERIAL, "titanium", _line("TiO2", 3)),
])
def test_review_values_knowledge_may_not_give_are_refused_at_load(bdir, src, path, value, anchor):
    scope = {"scope": "samples", "samples": ["ZZ1"]} if path == MATERIAL else None
    done = _apply(bdir, src, _known(path, value, anchor, scope=scope))
    assert _refused(done) == ["knowledge_not_allowed"], done["skipped"]
    assert done["interpretations"] == 0


def test_review_shapes_knowledge_may_give():
    ok = B.knowledge_value_problem
    assert ok(GROUP, "Zelda Quillfeather group", "Quillfeather", "folder_name") is None
    assert ok(GROUP, "Zelda A. Quillfeather lab", "Quillfeather", "folder_name") is None
    assert ok(ORG, "Zz Zeta Light Source", "ZZLS", "folder_name") is None  # its initials
    assert ok(MATERIAL, "iron(III) oxide", "Fe2O3", "file") is None
    assert ok(MATERIAL, "cobalt oxyhydroxide", "CoOOH", "file") is None
    assert ok(MATERIAL, "lanthanum nickel oxide", "LaNiO3", "file") is None


def test_review_the_validator_refuses_a_value_of_the_wrong_shape(bdir, src):
    _apply(bdir, src, _known(ORG, "Zz Zeta Light Source", _folder("ZZLS")))
    b = M.load(bdir)
    edited = copy.deepcopy(b)
    j = next(x for x in edited["ai_interpretations"] if x["strength"] == B.KNOWLEDGE)
    j["proposed_value"] = "Zz Zeta Light Source at 1.6 V"
    j["anchor"]["check"]["reading_sha256"] = B.knowledge_reading_sha256(j)  # the hashes recomputed: the shape still holds
    assert any("a value knowledge may not give" in e for e in B.validate_bundle(edited))


def test_review_a_formula_stated_for_another_sample_never_names_this_one(bdir, src):
    """I3: line 7 states IrO2 for ZZ2; offered on ZZ1 (whose line 3 says TiO2) it never fills ZZ1, and fills ZZ2."""
    M.group(bdir)
    done = _apply(bdir, src, _known(MATERIAL, "iridium dioxide", _line("IrO2", 7),
                                    scope={"scope": "samples", "samples": ["ZZ1", "ZZ2"]}))
    assert done["applied"] and not done["skipped"], done["skipped"]
    b = M.load(bdir)
    ctx = B.fill_context(b)
    for r in _sample_runs(b, "ZZ1"):
        c = _cand(b, MATERIAL, r)
        assert (c.get("fill") or {}).get("rule_id") != B.FILL_KNOWLEDGE_RULE_ID
        assert "not stated for this sample" in B.knowledge_refusal(b, "candidate", c, ctx)
    for r in _sample_runs(b, "ZZ2"):
        assert _fill(_cand(b, MATERIAL, r))[:2] == (B.FILL_KNOWLEDGE_RULE_ID, "iridium dioxide"), r


def test_review_a_group_naming_another_person_is_loaded_as_a_disagreement_and_asked(bdir, src):
    """I4: anchored on the folder's own token, a group naming someone else is kept (never dropped silently), blocks the
    folder's fill, never fills, and the group question is asked."""
    done = _apply(bdir, src, _known(GROUP, "Yorick Brambleton group", _folder("Quillfeather")))
    assert done["applied"] and done["interpretations"] == 1 and done["knowledge_disagreements"] == ["finding-001"]
    assert "another person" in done["knowledge_disagreements_statement"]
    b = M.load(bdir)
    [i] = [i for i in b["ai_interpretations"] if i["strength"] == B.KNOWLEDGE]
    assert i["rationale"].startswith("Names another person than the folder's PI 'Quillfeather'")
    m = _miss(b, GROUP, None)
    assert "fill" not in m and m["value_state"] not in B.FILL_STATES
    assert any(q for q in Q.consolidate(b)["questions"] if q.get("target_field_path") == GROUP
               or GROUP in (q.get("fields") or {}))
    assert B.validate_bundle(b) == []


def test_review_a_contributor_of_that_surname_with_another_name_stops_the_knowledge_group(bdir, src):
    _apply(bdir, src, _known(GROUP, "Zelda Quillfeather group", _folder("Quillfeather")))
    b = M.load(bdir)
    assert _fill(_miss(b, GROUP, None))[0] == B.FILL_KNOWLEDGE_RULE_ID
    for name, filled in (("Ada Quillfeather (synthetic)", False), ("Z. Quillfeather (synthetic)", True)):
        x = copy.deepcopy(b)
        x["contributors"].append({"contributor_id": "person-099", "name": name, "labels": ["Operator"],
                                  "scope": "beamtime", "run_ids": [], "evidence": [], "role": "provenance",
                                  "is_actor": False, "is_naming_profile": False, "value_state": "source_recorded"})
        m = _miss(B.apply_derivations(x), GROUP, None)
        assert ((m.get("fill") or {}).get("rule_id") == B.FILL_KNOWLEDGE_RULE_ID) is filled, name
    assert B.same_person("A. Quillfeather", "Ada Quillfeather") and not B.same_person("Ada Quillfeather", "Zelda Quillfeather")


def test_review_minor_the_anchor_keeps_the_folders_spelling_and_the_preview_says_anchor(bdir, src):
    preview = _apply(bdir, src, _known(GROUP, "Zelda Quillfeather group", _folder("quillfeather")), apply=False)
    assert preview["quote_check"]["results"][0]["at"] == "anchor found in the folder name"
    assert "knowledge anchor where it says" in preview["quote_check"]["statement"]
    _apply(bdir, src, _known(GROUP, "Zelda Quillfeather group", _folder("quillfeather")))
    [i] = [i for i in M.load(bdir)["ai_interpretations"] if i["strength"] == B.KNOWLEDGE]
    assert i["anchor"]["token"] == "Quillfeather"


def test_review_a_general_line_scoped_to_runs_is_general_and_never_cited_against_the_runs_name(tmp_path):
    """I5: "In ALL experiments we used 0.1 M KOH" (before any sample section) read as a reading SCOPED to every run: an
    acid run (its name says acid) never cites it, a base run with no electrolyte section of its own does."""
    notes = CST._notes(head=("In ALL experiments we used 0.1 M KOH", ""))
    root, out = CST._import(tmp_path, notes=notes)
    general = notes.index("In ALL experiments we used 0.1 M KOH") + 1
    b = M.load(out)
    [sections] = b["experiment"]["logbook_sections"]
    assert sections["heading_lines"] and general < min(sections["heading_lines"])
    stems = [r["stem"] for r in b["runs"] if r.get("run_candidate")]
    finding = {"field_path": "context.electrochemistry.electrolyte.name", "value": "KOH",
               "applies_to": {"scope": "runs", "runs": stems},
               "source": {"path": CST.F.NOTES, "locator": f"line {general}"},
               "quote": "In ALL experiments we used 0.1 M KOH", "strength": "stated", "reasoning": "synthetic"}
    done = M.annotate_from_readings(out, {"format": S.READINGS_FORMAT, "findings": [finding]}, model_id=MODEL,
                                    apply=True, root=root)
    assert done["applied"] and done["quote_check"]["failed"] == 0, done
    b = M.load(out)
    held = B.fill_context(b)["held_potential"]
    koh = {("reading", str(i["interpretation_id"])) for i in b["ai_interpretations"]}
    assert koh <= held["general"]
    acid, base = CST._rid(b, "01_"), CST._rid(b, "06_")
    # its name says acid: nothing agrees, so the line is cited with a note to check it (never an empty citation)
    assert "(acid)" in B.corroboration_note(held, acid)
    assert koh & set(B.run_corroboration(held, base))  # no section of its own speaks to it, and it agrees
    assert koh & set(B.run_corroboration_any(held, acid))  # eligibility unchanged: only what is cited moves


# --- 8. the re-review of 5i ---------------------------------------------------------------------------------------------

EL = "context.electrochemistry.electrolyte.name"


def _held(runs: dict, *, general=(), values=None, kinds=None, beamtime=()) -> dict:
    """A synthetic held-potential index (bundle._held_potential_facts' shape): every ref an electrolyte statement."""
    refs = {r for c in runs.values() for r in c} | set(beamtime)
    values = values or {}
    return {"runs": {rid: {"corroboration": list(c)} for rid, c in runs.items()},
            "beamtime": {"corroboration": list(beamtime)}, "ref_paths": {r: EL for r in refs},
            "ref_values": {r: values.get(r) for r in refs},
            "ref_classes": {r: B.electrolyte_kinds(EL, values.get(r)) for r in refs},
            "ref_said": {r: f"we used {values.get(r)}" for r in refs},
            "general": set(general), "run_kinds": kinds or {}}


def test_re_review_a_contradicted_run_cites_an_agreeing_general_line_else_says_so_plainly():
    koh, h2so4 = ("reading", "g-koh"), ("reading", "g-h2so4")
    values = {koh: "KOH", h2so4: "H2SO4"}
    held = _held({"acid": [koh], "other": [h2so4]}, general=[koh, h2so4], values=values,
                 kinds={"acid": {"acid"}, "other": {"base"}})
    assert B.run_corroboration(held, "acid") == [h2so4]  # the agreeing protocol line, never the KOH one
    assert B.corroboration_note(held, "acid") is None
    held = _held({"acid": [koh]}, general=[koh], values=values, kinds={"acid": {"acid"}})
    assert B.run_corroboration(held, "acid") == [koh]  # never an empty citation ...
    note = B.corroboration_note(held, "acid")  # ... and the reason says what it rests on, to check
    assert note.startswith("check the electrolyte") and "(acid)" in note and "we used KOH" in note
    assert B.run_corroboration_any(held, "acid") == [koh]


def test_re_review_a_section_less_series_run_prefers_its_sibling_sections_electrolyte():
    a, b2, g = ("reading", "zz1-sec"), ("reading", "zz2-sec"), ("reading", "general")
    values = {a: "NaOH", b2: "NaOH", g: "KOH"}
    held = _held({"r1": [a], "r2": [b2], "r3": [g]}, general=[g], values=values)
    assert B.run_corroboration(held, "r3") == [a, b2]  # the two flow-cell sections' one NaOH, over the general line
    values[b2] = "H2SO4"  # the sections disagree: no sibling preference, the general line is cited
    held = _held({"r1": [a], "r2": [b2], "r3": [g]}, general=[g], values=values)
    assert B.run_corroboration(held, "r3") == [g]


def test_re_review_the_fill_reason_says_when_the_electrolyte_rests_on_a_contradicted_line(tmp_path):
    notes = CST._notes(head=("In ALL experiments we used 0.1 M KOH", "Acid runs were measured in 0.5 M H2SO4", ""))
    root, out = CST._import(tmp_path, notes=notes)
    b = M.load(out)
    held_runs = [r["stem"] for r in b["runs"] if r.get("run_candidate")]
    zz4 = [s for s in held_runs if "_ZZ4_" in s]

    def finding(value, line, runs):
        n = notes.index(line) + 1
        return {"field_path": EL, "value": value, "applies_to": {"scope": "runs", "runs": runs},
                "source": {"path": CST.F.NOTES, "locator": f"line {n}"}, "quote": line, "strength": "stated",
                "reasoning": "synthetic"}

    koh = finding("KOH", "In ALL experiments we used 0.1 M KOH", held_runs)
    done = M.annotate_from_readings(out, {"format": S.READINGS_FORMAT, "findings": [koh]}, model_id=MODEL,
                                    apply=True, root=root)
    assert done["applied"] and done["quote_check"]["failed"] == 0, done
    b = M.load(out)
    ctx = B.fill_context(b)
    acid = CST._rid(b, "01_")
    m = CST._miss(b, ENV, acid)
    assert (m.get("fill") or {}).get("rule_id") == B.FILL_OPERANDO_RULE_ID
    reason = B.common_sense_basis(b, m, ctx)["reason"]
    assert "check the electrolyte" in reason and "In ALL experiments we used 0.1 M KOH" in reason
    # with the protocol's acid line read too (here for ZZ4 only, where it is contradicted), the acid run cites it
    h2 = finding("H2SO4", "Acid runs were measured in 0.5 M H2SO4", zz4)
    M.annotate_from_readings(out, {"format": S.READINGS_FORMAT, "findings": [koh, h2]}, model_id=MODEL, apply=True,
                             root=root)
    b = M.load(out)
    ctx = B.fill_context(b)
    by_id = {str(i["interpretation_id"]): i for i in b["ai_interpretations"]}
    cited = [by_id[r]["quote"] for k, r in B.run_corroboration(ctx["held_potential"], acid) if k == "reading"]
    assert "Acid runs were measured in 0.5 M H2SO4" in cited and "In ALL experiments we used 0.1 M KOH" not in cited
    assert "check the electrolyte" not in B.common_sense_basis(b, CST._miss(b, ENV, acid), ctx)["reason"]


@pytest.mark.parametrize("path,value,anchor", [
    (ORG, "ZZLS Thirteen Laboratory", _folder("ZZLS")),
    (ORG, "ZZLS pH Laboratory", _folder("ZZLS")),
    (FACILITY, "ZZLS Millivolt Source", _folder("ZZLS")),
    (MATERIAL, "titanium titanium dioxide", _line("TiO2", 3)),
])
def test_re_review_minor_numbers_written_out_units_and_repeated_words_are_refused(bdir, src, path, value, anchor):
    scope = {"scope": "samples", "samples": ["ZZ1"]} if path == MATERIAL else None
    assert _refused(_apply(bdir, src, _known(path, value, anchor, scope=scope))) == ["knowledge_not_allowed"]


def test_re_review_minor_a_lab_is_a_group_shape():
    assert B.knowledge_value_problem(GROUP, "Zelda Quillfeather Lab", "Quillfeather", "folder_name") is None
    assert B.knowledge_group_surname("Zelda Quillfeather Lab") == "Quillfeather"
