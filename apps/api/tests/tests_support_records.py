"""Shared synthetic helpers for the record-composition tests (not a test module)."""

from __future__ import annotations

import contextlib
import json
import sys
from pathlib import Path

import pytest

import isaac_api.workspace as ws
from isaac_api.local_import import cli
from isaac_api.local_import import mutations as M
from isaac_api.local_import import portal as P

REPO_ROOT = ws.REPO_ROOT
SEMANTICS = REPO_ROOT / "tests/fixtures/bl15/semantics/multi_operator_corpus"
BY = dict(by="Synthetic Scientist", orcid=None)


def upstream_like_schema() -> dict:
    """The vendored schema plus the upstream shapes the composer writes (synthetic)."""
    schema = json.loads((REPO_ROOT / "schema" / "isaac_record_v1.json").read_text())
    props = schema["properties"]
    props["attribution"]["properties"]["produced_by"] = {
        "type": "object", "additionalProperties": False,
        "properties": {"group": {"type": "string"}, "organization": {"type": "string"},
                       "people": {"type": "array", "items": {"type": "string"}}},
    }
    ctx = props["context"]
    ctx["properties"]["temperature_K"] = {"type": ["number", "null"]}
    ctx["properties"]["temperature_basis"] = {"type": "string", "enum": ["stated", "room_temperature", "not_reported"]}
    return schema


@contextlib.contextmanager
def without_name_deductions():
    """1.22.0 (DEC-100 fix round): the two yellow DEDUCTIONS from a run's own file name — its one potential token as its
    set-point (``isaac.fill.setpoint_from_file_name.v1``) and the control mode that set-point implies
    (``isaac.fill.control_mode_from_setpoint.v1``) — switched OFF. For a module whose subject is not those rules and
    whose synthetic runs (every one with a potential in its name) were written for set-points that are asked: it then
    measures what it always measured, on set-points no rule fills. The rules themselves are pinned in
    ``test_local_import_guesses.py`` and in the modules about the set-point and the control mode."""
    from isaac_api.local_import import bundle as B

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(B, "setpoint_from_name_applies", lambda *a, **k: False)
        mp.setattr(B, "control_mode_fill_for", lambda *a, **k: None)
        mp.setattr(B, "open_circuit_mode_applies", lambda *a, **k: False)
        yield


@contextlib.contextmanager
def without_label_fills():
    """1.30.0: the condition labels proposed from the files (``isaac.fill.condition_label_proposed.v1``) switched OFF,
    for a module whose subject is how a label QUESTION is answered (its decide, feed and refusal mechanics) and whose
    synthetic runs were written for labels that are asked. The rule itself is pinned in
    ``test_local_import_labels_taken.py``."""
    from isaac_api.local_import import labels as L

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(L, "_fills", lambda *a, **k: False)
        yield


@contextlib.contextmanager
def without_carry_over():
    """1.24.0 (DEC-102): the three CARRY-OVER rules (``isaac.fill.same_sample.v1``, ``isaac.fill.sibling_answer.v1``,
    ``isaac.fill.earlier_answer.v1``) switched OFF, for a module whose subject is not them and whose synthetic samples
    (ZZ1, ZZ2, ZZ3: one label family) were written for a sample answered while its siblings stay asked. The rules
    themselves are pinned in ``test_local_import_carry_over.py``."""
    from isaac_api.local_import import carry_over as CO

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(CO, "carry_fills", lambda *a, **k: {})
        yield


#: the three deduction hooks as this build defines them, read when this helper module is first imported (before any
#: module's ``without_name_deductions`` fixture replaces them)
_NAME_DEDUCTION_HOOKS = ("setpoint_from_name_applies", "control_mode_fill_for", "open_circuit_mode_applies")


def _original_hooks() -> dict:
    from isaac_api.local_import import bundle as B

    return {name: getattr(B, name) for name in _NAME_DEDUCTION_HOOKS}


_ORIGINAL_HOOKS = _original_hooks()


@contextlib.contextmanager
def name_deductions_on():
    """1.23.0 (item 11 of the 5a re-review): the two name deductions switched back ON inside a module whose autouse
    fixture switched them off, for ONE rules-on smoke test. Everything the test reads or writes must be made inside
    the block: a bundle saved with the rules off would be re-derived differently here."""
    from isaac_api.local_import import bundle as B

    with pytest.MonkeyPatch.context() as mp:
        for name, fn in _ORIGINAL_HOOKS.items():
            mp.setattr(B, name, fn)
        yield


@pytest.fixture(scope="module")
def name_deductions_off():
    """:func:`without_name_deductions` for a whole module (``pytestmark = pytest.mark.usefixtures(...)`` or an autouse
    fixture that requests it)."""
    with without_name_deductions():
        yield


@pytest.fixture()
def fake_upstream_env(tmp_path_factory, monkeypatch):
    up = tmp_path_factory.mktemp("upstream")
    (up / "portal").mkdir()
    (up / "portal" / "validation.py").write_text("# synthetic stand-in; never executed\n")
    (up / "schema").mkdir()
    (up / ".git").mkdir()
    (up / ".git" / "HEAD").write_text("a1cb1c8" + "0" * 33 + "\n")
    (up / "schema" / "isaac_record_v1.json").write_text(json.dumps(upstream_like_schema()))
    monkeypatch.setenv(P.DIR_ENV, str(up))
    monkeypatch.setenv(P.PYTHON_ENV, sys.executable)
    return up


@pytest.fixture(scope="module")
def pristine_bundle(tmp_path_factory):
    out = tmp_path_factory.mktemp("pristine") / "bundle"
    assert cli.main(["import", str(SEMANTICS), "--out", str(out)]) == 0
    return out


def decide_everything(bdir: Path, *, add_group: bool = True) -> None:
    """Confirm group g1 / approve p1 (both must exist) and answer every required value."""
    b = M.load(bdir)

    def miss(path, run_id):
        return next(m["value_id"] for m in b["missing_values"] if m["target_field_path"] == path and m["run_id"] == run_id)

    def cand(path, run_id):
        return next(c for c in b["candidates"] if c["target_field_path"] == path and c["run_id"] == run_id)

    M.decide(bdir, target_ids=["g1"], decision="confirm", value=None, **BY)
    M.decide(bdir, target_ids=["p1"], decision="approve", value=None, qc_status="valid", **BY)
    M.decide(bdir, target_ids=[cand("sample.material.name", "run-001")["candidate_id"]], decision="correct", value="ZZ1 synthetic", **BY)
    M.decide(bdir, target_ids=[cand("system.technique", None)["candidate_id"]], decision="correct", value="HERFD-XAS", **BY)
    for path, value in [("system.domain", "experimental"), ("attribution.produced_by.group", "Synthetic group"),
                        ("attribution.produced_by.organization", "Synthetic University")]:
        M.decide(bdir, target_ids=[miss(path, None)], decision="correct", value=value, **BY)
    for path, value in [("sample.sample_form", "powder"), ("context.environment", "ex_situ")]:
        M.decide(bdir, target_ids=[miss(path, "run-001")], decision="correct", value=value, **BY)


def stored_by_an_older_build(bdir: Path, kind: str, target_id: str, value, *, decision: str = "correct") -> None:
    """Append ONE decision as a build before the 2026-10-29 audit stored it — one `decide` now refuses
    (a value its official field refuses: contract §25) — and save. The bundle stays valid: such a value
    is confirmed and never eligible, which is what composition and `check` must still handle."""
    held = M.load(bdir)
    decisions = held.setdefault("scientist_decisions", [])
    decisions.append({
        "decision_id": f"d-{len(decisions) + 1:05d}", "target": {"kind": kind, "id": target_id}, "decision": decision,
        "value": value, "chosen_reading_index": None,
        "decided_by": {"name": BY["by"], "basis": "self_reported_local_user", "identity": "local_unverified",
                       "orcid_claimed": None},
        "decided_utc": "2026-10-28T00:00:00Z", "method": "scientist_answer", "note": None, "batch_id": None})
    M.save_bundle(bdir, held)


def refused_then_stored(bdir: Path, kind: str, target_id: str, value, *, decision: str = "correct") -> str:
    """`decide` refuses ``value`` (returns its message); then it is stored as an older build stored it."""
    with pytest.raises(M.MutationRefused) as exc:
        M.decide(bdir, target_ids=[target_id], decision=decision, value=value, **BY)
    stored_by_an_older_build(bdir, kind, target_id, value, decision=decision)
    return str(exc.value)
