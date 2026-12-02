"""Consolidated questions (``questions.json`` v2, LOCAL-4): ask each thing ONCE, at the
right scope, blocking first.

``bundle.questions[]`` (v1) stays the fine-grained list — one entry per missing value,
conflict and needs-review value — because decisions and references key on those targets.
This module CONSOLIDATES it for a person:

* **Scope hierarchy experiment > record group > run.** A missing value whose answer is
  plausibly shared (:data:`SHARED_PATHS`: facility, beamline, producer, technique,
  environment, reaction, cell type, electrolyte, ...) is asked ONCE at experiment scope —
  "applies to N groups — answer once, or per group" — and the answer becomes one decision
  per target (each listed). It is NOT consolidated when the bundle already records
  DIFFERENT values for that field (a differing recorded condition): then it is asked per
  group.
* **Run-level questions inside a record group collapse to the group** (a record is per group).
* **Identical questions are merged.** Order: export-blocking (required by the schema the
  local export targets — the pinned upstream schema when installed, else the vendored one,
  stated in ``blocking_basis``), then conflicts that affect a record, then optional. Once record
  groups exist, "blocking" is what THE RECORD COMPOSER requires (``records.compose_group``, the list
  ``build-records`` and ``validate`` report) for a LIVE group the question reaches
  (:func:`_agree_with_composer`): a conditional field blocks only once the composer requires it, and a
  question about runs no live group holds blocks nothing. A conflict no record field holds is counted
  apart (``conflicts_without_a_record_field``), and a question whose every target was deferred carries
  ``deferred`` and is asked after the others.
* Each question carries plain text, why it blocks, hints (a literal and its locator — a
  hint, never an answer), allowed values where a fixed list closes the field
  (``bundle.allowed_values``: exactly what ``decide`` accepts and the export validates against), and the exact ``isaac bundle decide --question`` command that answers it — always a
  TEMPLATE with placeholders, never a value read from the files or an AI.
* A ``confirm_value`` question whose candidates carry no value asks "What is X?", cites the
  text the files hold, and does not offer ``confirm``. One about a path no answer can reach the
  record from (an array path; a path with no write route) is ``informational``: listed under its
  id, answerable by nothing. A scientist's answer the record cannot take
  (``eligibility_for_official_record``) is ASKED AGAIN under the question's own id, with why.

Question ids are content-derived (``Q-<sha1(scope|kind|subject)[:10]>``), so they are stable
across rebuilds; an answered target simply drops out. **That holds across answers too
(DEC-91):** a question's scope and partition are read only from what the import recorded and
from the record groups, never from answers, so answering one question (or some of its
targets) leaves every other open question's id unchanged. What an answer can still do is ADD a
question that was withheld until it existed — the documented unlocks: a stated clock zone
unlocks the start-time confirmations it gives; a stated control mode makes its set-point
required (that missing value moves from the optional question to a blocking one); a later zone
change re-asks the confirmations it undid; and (1.20.0, DEC-98) an answer to an electrochemical field is
corroboration, so runs held at a potential then qualify and the beamtime's environment-convention question
(:data:`ENV_CONVENTION_QUESTION_ID`, fixed by scope, kind and field) is ADDED. None of these renames an existing
question.

An ANSWERED question keeps its id too: ``consolidate(include_answered=True)`` puts its answered targets back,
so ``decide --question`` re-answers it (a later decision replaces an earlier one) and ``bundle show question``
shows it with its current answers (:func:`answered_question`). Every kind that drops out of the open list once
answered (:data:`RESOLVABLE_WHEN_ANSWERED`): the value kinds, the absorber question (its answered groups back
in), the counter question (its answered positions back in, even after the regroup that applied them) and the
clock-zone question. A conflict none of whose readings its field
takes (zoneless ``#D`` times for a ``*_utc`` field, readings off a closed list) is answered with ``correct``,
and shows the UTC readings the bundle holds for that run (:func:`_conflict_answer`).
"""

from __future__ import annotations

import functools
import hashlib
import json
import operator
import re
from collections import Counter
from decimal import Decimal
from pathlib import Path
from typing import Any, Container, Iterable, Mapping, Sequence

from . import bundle as B
from . import suggestions as S
from .grouping import LAST_POSITION, last_token_positions

FORMAT_ID = "isaac.questions"
FORMAT_VERSION = "2.0.0"

#: Fields whose answer is plausibly the same for a whole beamtime. Prefix match.
SHARED_PATHS = (
    "system.facility.",
    "system.technique",
    "system.domain",
    "attribution.produced_by.",
    "context.environment",
    "context.reaction.",
    "context.electrochemistry.reaction",
    "context.electrochemistry.cell_type",
    "context.electrochemistry.electrolyte",
)
TIER_BLOCKING, TIER_CONFLICT, TIER_OPTIONAL = 1, 2, 3
#: A required schema OBJECT with no required members is asked for by its primary field.
REQUIRED_AS_FIELD = {"sample.material": "sample.material.name"}
#: A missing value an AI reading lifted to needs_review is still unanswered: it is asked,
#: with the reading as a hint. Only a scientist decision takes it out of the list.
_UNANSWERED = (B.STATE_MISSING, B.STATE_NEEDS_REVIEW)
_HINTS_PER_QUESTION = 5
#: How many other questions ``same_statement_as`` / ``same_reading_as`` name (the count is in the text).
_CROSS_REFERENCES = 10
#: The decisions that answer each kind of question. ``decide --question`` refuses any other,
#: so answering e.g. an absorber question with ``confirm`` can never bulk-confirm the record
#: GROUPS it targets (the absorber question's targets are groups).
ALLOWED_DECISIONS: Mapping[str, tuple[str, ...]] = {
    "missing_value": ("confirm", "correct", "reject", "defer"),
    "optional_values": ("confirm", "correct", "reject", "defer"),
    "confirm_value": ("confirm", "correct", "reject", "defer"),
    "resolve_conflict": ("confirm", "correct", "reject", "defer"),
    # `defer` records "I don't know": the question stays, marked deferred; grouping is unchanged by it
    "naming_counter_positions": ("set_counter_positions", B.NOT_COUNTER_DECISION, "defer"),
    "clock_time_zone": (B.CLOCK_ZONE_DECISION, "defer"),  # c8-a: `defer` records "I don't know" (mutations.clock_zone_deferral)
    "confirm_absorber": ("set_absorber", "defer"),
    # r6 I1: `confirm` records, for each group it reaches, the UTC instant that group's own file states
    "stated_utc_start_times": ("confirm",),
    # finding 4 (audit of 18 Nov 2026): the beamtime-wide dose reading (isaac.xas.dose_damage.v2)
    "dose_reading": (B.DOSE_READING_DECISION,),
    # C6: keep the records despite the logbook's remark (confirm the groups, recorded WITH this question's id), or leave
    # them out (reject). No `defer`: a group's defer makes it a proposal again, which is a grouping act, not this answer
    "logbook_quality_remark": ("confirm", "reject"),
    # 1.20.0 (DEC-98): the beamtime's environment convention for its potential-held measurements, answered once
    "environment_convention": (B.ENVIRONMENT_CONVENTION_DECISION,),
}
#: A ``confirm_value`` question whose targets carry NO value (the files hold text, no value this
#: build derives from it): there is nothing to confirm, so ``confirm`` is not offered. The kind —
#: and so the question id — is unchanged; only the decisions, text and command differ.
VALUELESS_DECISIONS: tuple[str, ...] = ("correct", "reject", "defer")
#: A question about a field the record builder never fills from an answer (an array path, or a
#: path this build has no write route for): kept under its id, answered by nothing.
INFORMATIONAL_DECISIONS: tuple[str, ...] = ()
#: Why the record builder can never fill a path from a scientist's answer, or ``None``.
_ARRAY_PATH_REASON = ("an array path: the record builder composes it only from structured blocks (an approved "
                      "processing result, the evidence sidecar), never from a confirmed value")
_NO_WRITE_PATH_REASON = "this build has no write path for this official field, so a confirmed value stays evidence"
#: The question kinds that ask for a record VALUE (the ones the record composer's missing list can concern).
VALUE_KINDS = ("missing_value", "optional_values", "confirm_value", "resolve_conflict")
#: The kinds an ANSWERED question of is still found under its id (``consolidate(include_answered=True)``):
#: ``decide --question`` re-answers it and ``bundle show question`` shows it with ``status`` and its answers.
RESOLVABLE_WHEN_ANSWERED = VALUE_KINDS + ("confirm_absorber", "naming_counter_positions", "clock_time_zone",
                                          "stated_utc_start_times", "dose_reading", "logbook_quality_remark",
                                          "environment_convention")
#: r6 I1: the beamtime-wide start-time question (:func:`_stated_utc_start_question`): one answer for every group whose
#: start-time disagreement the files settle with an instant they state in UTC. Its targets are conflicts.
STATED_UTC_START_KIND = "stated_utc_start_times"
#: The rules whose value is an instant a FILE STATES in UTC or as an epoch (SPEC ``#E``). Never a local clock time
#: converted with a zone a scientist gave (bundle.CLOCK_ZONE_RULE_ID: BL4-3 XDC, DEC-87..89).
UTC_STATED_RULES = frozenset({"bl15.spec.epoch_to_utc_iso.v1"})
#: The fewest groups the beamtime-wide start-time question is asked for (one group asks its own question).
_STATED_UTC_MIN_GROUPS = 2
#: The grouping step's one counter question id (grouping.counter_question): the consolidated id derives from it.
_COUNTER_GQ_ID = "rgq-experiment-counter-positions"
#: ``records.compose_group``'s ``from`` for a required value only an answer supplies (the others come from an
#: approved processing result).
FROM_AN_ANSWER = "a scientist's answer"
#: When a CONDITIONALLY required field is required: the composer requires it only once the record carries this.
_REQUIRED_WHEN = {
    **{p: "a reaction (context.reaction.name) is in the record: confirmed or answered" for p in B.REACTION_REQUIRED_PATHS},
    "context.electrochemistry.potential_setpoint_V": "the record carries a confirmed potentiostatic control mode",
    "context.electrochemistry.current_setpoint_mA_cm2": "the record carries a confirmed galvanostatic control mode",
}
_OUTSIDE_LIVE_GROUPS = ("Not blocking: every target is in a run no live record group holds (its group was rejected, merged "
                        "or split, or it was never grouped), so no record is built from it.")


def compositions(bundle: Mapping, bundle_dir: Path | None = None, *,
                 decision_of: Mapping[tuple[str, str], Mapping] | None = None,
                 fill_blocks: Mapping | None = None) -> dict[str, dict]:
    """``{group_id: composition report}`` for every LIVE record group, whatever its status: THE
    ``records.compose_group`` computation ``build-records`` and ``validate`` use, so "blocking" and the nearest
    group are judged by what the composer actually requires, never by a second reading of the schema.

    Without ``bundle_dir`` no processing file is read: the composer then sees no processing result, so its
    processing-derived entries (series, QC status, outputs) are not meaningful and callers use only the
    entries ``from`` :data:`FROM_AN_ANSWER`. ``decision_of``: :func:`bundle._decisions_by_target` of this bundle, when
    the caller already built it."""
    from . import records as R

    view = bundle if bundle_dir is not None else {**bundle, "processing_results": []}
    where = Path(bundle_dir) if bundle_dir is not None else Path(".")  # never read without a processing result
    # THE SAME INPUT, smaller: compose_group reads only its members' and the beamtime-wide (run_id null) candidates
    # and missing values — every other one it skips — so each group is composed from exactly those (in bundle
    # order), with everything else (decisions, conflicts, processing) whole. Per group that is linear in the
    # group, not in the whole import.
    run_key_to_id = {r["run_key"]: r["run_id"] for r in bundle["runs"]}
    by_run: dict[Any, dict[str, list]] = {}
    for kind in ("candidates", "missing_values"):
        for n, obj in enumerate(bundle[kind]):
            by_run.setdefault(obj.get("run_id"), {"candidates": [], "missing_values": []})[kind].append((n, obj))
    # THE WHOLE-BUNDLE READS (decision log, conflicts, processing) once for every group, never once per group
    index = R.composition_index(view, decision_of=decision_of, fill_blocks=fill_blocks)
    out = {}
    for g in live_groups(bundle):
        runs = [None] + [run_key_to_id[k] for k in g.get("member_run_keys") or () if k in run_key_to_id]
        part = {}
        for kind in ("candidates", "missing_values"):
            rows = [x for r in dict.fromkeys(runs) for x in (by_run.get(r) or {}).get(kind, ())]
            rows.sort(key=_first)  # bundle order: each run's rows already are, so this merges them
            part[kind] = [o for _, o in rows]
        out[g["group_id"]] = R.compose_group({**view, **part}, g, where, index)[1]
    return out


_first = operator.itemgetter(0)


#: r2-a M2: why a companion (:data:`bundle.COMPOSES_ONLY_WITH`) is required now, beside the required field it goes in with
ASKED_WITH_COMPANION = ("the record requires {path}, which goes into the record only beside a confirmed {companion} for "
                        "every run it comes from (the number alone does not say what it is relative to); {companion} is "
                        "asked now with it, so the scientist is not asked twice")


def _companions_missing(report: Mapping) -> list[dict]:
    """r2-a M2: the companion of each required field the composer lists as missing (a set-point nobody answered) when
    the record carries no companion either (no confirmed potential scale): answering the field alone would only hold
    it back and list the companion next (c12-q), so the companion is required NOW, beside it, with why. Never one the
    composer already lists or the record already carries."""
    paths = {m["path"] for m in report.get("missing_required") or () if m.get("from") == FROM_AN_ANSWER}
    filled = {f["path"] for f in report.get("filled") or ()}
    return [{"path": companion, "from": FROM_AN_ANSWER, "asked_with": path,
             "required_because": ASKED_WITH_COMPANION.format(path=path, companion=companion)}
            for path, companion in B.COMPOSES_ONLY_WITH.items()
            if path in paths and companion not in paths and companion not in filled]


def _answer_missing(report: Mapping) -> list[str]:
    """The composer's missing-required paths only an answer supplies, then each one's missing companion
    (:func:`_companions_missing`)."""
    return ([m["path"] for m in report.get("missing_required") or () if m.get("from") == FROM_AN_ANSWER]
            + [m["path"] for m in _companions_missing(report)])


def _required_because(report: Mapping) -> dict[str, str]:
    """``{path: why}`` for each conditionally required path (the composer's, then :func:`_companions_missing`)."""
    return {m["path"]: m["required_because"]
            for m in list(report.get("missing_required") or ()) + _companions_missing(report) if m.get("required_because")}


@functools.lru_cache(maxsize=4096)
def _composer_path(path: str) -> str:
    """The path the record composer writes an answer at ``path`` to (records.FIELD_REMAP, REQUIRED_AS_FIELD)."""
    from .records import FIELD_REMAP

    return REQUIRED_AS_FIELD.get(path, FIELD_REMAP.get(path, path))


def _fills(question_path: str | None, missing: str) -> bool:
    """Whether an answer at ``question_path`` fills the composer's missing ``missing`` path."""
    if not question_path:
        return False
    p = _composer_path(question_path)
    return p == missing or p.startswith(missing + ".")


def _required_when(path: str | None) -> str | None:
    """When a CONDITIONALLY required field is required (:data:`_REQUIRED_WHEN`, or a member an optional object
    requires once the record carries it: ``records.required_members_with``), or ``None``."""
    if not path:
        return None
    if path in _REQUIRED_WHEN:
        return _REQUIRED_WHEN[path]
    from .records import required_members_with

    leaf = path.rsplit(".", 1)[-1]
    for obj, members in required_members_with(path):
        if path == f"{obj}.{leaf}" and leaf in members and len(members) > 1:
            return (f"the record carries another member of {obj} (the schema requires {' and '.join(members)} "
                    "together)")
    return None


def scoped_answer_command(q: Mapping, field: str, group_id: str | None = None) -> str:
    """The ``decide --question`` command that answers ``field`` of question ``q`` — for ``group_id`` alone when the
    question reaches other groups too. A template: a placeholder for the value, never one read from the files."""
    pst = q.get("per_scope_targets") or {}
    only = f"group:{group_id}" if group_id and f"group:{group_id}" in pst and len(pst) > 1 else None
    if q["kind"] == "confirm_value" and "confirm" in (q.get("allowed_decisions") or ALLOWED_DECISIONS[q["kind"]]):
        decision = "--decision confirm"
    else:
        decision = ("--decision correct --value " + ("<one of its allowed values>" if _eligible_values(field) else "<value>")
                    + (" --json" if _is_numeric(B._schema_node(field)) else ""))
    return (f"isaac bundle decide <bundle_dir> --question {q['question_id']}"
            + (f" --field {field}" if q["kind"] == "optional_values" else "") + (f" --only {only}" if only else "")
            + f' {decision} --by "<your name>"')


def command_for_targets(payload: Mapping, target_ids: Sequence[str], path: str, group_id: str | None = None) -> str | None:
    """:func:`scoped_answer_command` for the open question that asks ``path`` of any of ``target_ids``, or ``None``."""
    wanted = set(target_ids)
    if not wanted:
        return None
    for q in payload["questions"]:
        # a group's own question, never the beamtime-wide one that asks the same targets for many groups (the
        # potential-scale question, finding 1 of the 18 Nov 2026 audit): this command is for ONE record's warning
        if q["kind"] not in VALUE_KINDS or q.get("informational") or q.get("beamtime_wide"):
            continue
        for field, ids in _value_paths(q):
            if field == path and wanted.intersection(ids):
                return scoped_answer_command(q, field, group_id)
    return None


def _value_paths(q: Mapping) -> list[tuple[str, list[str]]]:
    """``[(field path, target ids)]`` a value question asks about (an optional-values question: per field)."""
    if q["kind"] == "optional_values":
        return [(f, list(ids)) for f, ids in (q.get("fields") or {}).items()]
    return [(q["target_field_path"], [t["id"] for t in q["targets"]])] if q.get("target_field_path") else []


def _never_lands(path: str | None, writable: frozenset[str]) -> str | None:
    """Why no answer at ``path`` can reach a record (``records.compose_group`` skips every ``[]``
    path; ``bundle.eligibility_for_official_record`` refuses a path outside the write routes)."""
    if not path:
        return None
    if "[]" in path:
        return _ARRAY_PATH_REASON
    if path not in writable:
        return _NO_WRITE_PATH_REASON
    return None


def _is_shared(path: str) -> bool:
    return any(path == p.rstrip(".") or path.startswith(p) for p in SHARED_PATHS)


def _target_schema() -> tuple[dict | None, dict]:
    """The schema blocking is judged against, and a statement of which one."""
    from . import portal as P

    where = P.locate()
    upstream = P.upstream_schema(where) if where.get("available") else None
    if upstream is not None:
        return upstream, {"schema": "local_export_target", "source": f"ISAAC-DOE/isaac-ai-ready-record at {where.get('commit')} (shipped copy)",
                          "commit": where.get("commit")}
    return B._vendored_schema(), {
        "schema": "vendored v1.05 (the pinned upstream validator is not installed)",
        "source": "schema/isaac_record_v1.json",
        "commit": None,
    }


def _node(schema: Mapping | None, path: str) -> Mapping | None:
    node: Any = schema
    for seg in path.split("."):
        if not isinstance(node, Mapping):
            return None
        node = (node.get("properties") or {}).get(seg.rstrip("[]"))
        if seg.endswith("[]") and isinstance(node, Mapping):
            node = node.get("items")
    return node if isinstance(node, Mapping) else None


def _eligible_values(path: str) -> list | None:
    """:func:`bundle.allowed_values` — THE list a field takes, the one ``bundle.value_problem`` (so
    ``decide`` and eligibility) refuses outside of and the export validates against — or ``None``
    when no fixed list closes the field. Every list a question offers is this one."""
    return B.allowed_values(path)


def _extracted_value_problem(candidate: Mapping | None, writable: frozenset[str]) -> str | None:
    """Why ``decide`` would refuse to CONFIRM a candidate's extracted value (its field refuses it:
    ``bundle.value_problem``), or ``None``. A path this build does not write is not checked (``decide``
    does not check it either); a value-less candidate is the caller's other case."""
    if not candidate or candidate.get("value") is None or B.is_local_clock_start(candidate):
        return None  # a local clock time is confirmed as the UTC value its stated zone gives it, not as stored
    path = candidate.get("target_field_path")
    if not path or path not in writable:
        return None
    return B.value_problem(path, candidate["value"])


def _is_numeric(node: Mapping | None) -> bool:
    return isinstance(node, Mapping) and node.get("type") in ("number", "integer", ["number", "null"])


def _label(path: str) -> str:
    return path.rsplit(".", 1)[-1].replace("_", " ")


#: The unit a field's own NAME fixes (the record carries the bare number in that unit), by name suffix.
#: Longest first.
_UNIT_BY_SUFFIX = (("_mA_cm2", "mA/cm²"), ("_eV", "eV"), ("_mm", "mm"), ("_V", "V"), ("_K", "K"), ("_M", "M"))
#: Fields KNOWN to carry no unit in their name, by path, with the unit the target schema states for the record
#: (``None``: it states none). Only these take the unit their reading was normalised to — and, when the schema
#: states one, only that unit. Any other field without a unit suffix is said with no unit: a reading's own unit
#: (``wt%`` for a mass fraction) need not be the one the record carries (L2, c6-r).
_UNIT_NOT_IN_NAME: Mapping[str, str | None] = {"context.electrochemistry.pH": None}
#: The longest file literal a question's text quotes (the hints carry it in full).
_QUOTED_LITERAL_CHARS = 240


def _unit_of(path: str, candidate: Mapping) -> str | None:
    leaf = path.rsplit(".", 1)[-1]
    for suffix, unit in _UNIT_BY_SUFFIX:
        if leaf.endswith(suffix):
            return unit
    if path not in _UNIT_NOT_IN_NAME:
        return None
    units = [n.get("unit") for e in candidate.get("evidence") or () for n in e.get("normalization") or () if n.get("unit")]
    reading = str(units[-1]) if units else None
    schema_unit = _UNIT_NOT_IN_NAME[path]
    return reading if reading is not None and (schema_unit is None or reading == schema_unit) else None


def _shown_value(value: Any, unit: str | None) -> str:
    """``value`` exactly as ``confirm`` records it, in backticks, with the field's unit for a number."""
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, sort_keys=True)
    number = isinstance(value, (int, float)) and not isinstance(value, bool)
    return f"`{text}`" + (f" {unit}" if unit and number else "")


def _quoted(literal: str) -> str:
    s = str(literal)
    return "'" + (s if len(s) <= _QUOTED_LITERAL_CHARS else s[: _QUOTED_LITERAL_CHARS - 1] + "…") + "'"


def _confirmed_value_text(path: str, cands: Sequence[Mapping]) -> str:
    """What ``confirm`` records for these candidates, said back with the text each was read from (HIGH2, c6-a):
    "The files give `0.06` V (from: '060mV'); `confirm` records exactly that." — one value — or each distinct
    value with its count. A value read only from a beamtime-wide notes statement says so."""
    seen: dict[str, list] = {}
    for c in cands:
        key = json.dumps(c["value"], sort_keys=True, default=str)
        if key not in seen:
            lit = (c.get("observed_literals") or [None])[0]
            # a start time is the UTC value the stated clock zone gives the header's LOCAL time, not the text itself
            source = ("from the local clock time {} under the stated time zone" if B.is_local_clock_start(c) else "from: {}")
            if B.is_header_comment_candidate(c):
                # c16-r: read by PATTERN from free text — the whole line, where it is, and what to check
                ev = next((e for e in c.get("evidence") or () if e.get("literal_value")), None) or {}
                lit = ev.get("literal_value", lit)
                where = str(ev.get("locator") or "").replace("line:", "line ")
                source = ("read by pattern from the comment line {}"
                          + (f" ({where} of {ev['relative_path']})" if where and ev.get("relative_path") else "")
                          + f"; check it is {HEADER_CHECK.get(path, 'what this scan was measured with')}")
            seen[key] = [_shown_value(c["value"], _unit_of(path, c)), lit, 0, source]
        seen[key][2] += 1
    if not seen:
        return ""
    said = [f"{shown}" + (f" ({source.format(_quoted(lit))})" if lit is not None else "") for shown, lit, _n, source in seen.values()]
    if len(said) == 1:
        text = f" The files give {said[0]}; `confirm` records exactly that."
    else:
        text = (f" The files give {len(said)} different values: "
                + "; ".join(f"{s} for {n} target(s)" for s, (_v, _l, n, _s) in zip(said, seen.values()))
                + ". `confirm` records each target's own value.")
    if any((c.get("state_basis") or {}).get("not_proposable_reason") == B.BEAMTIME_WIDE_REASON for c in cands):
        text += f" It is {B.BEAMTIME_WIDE_SUMMARY}"
    return text


#: c16-r: what a scientist checks a value read from a scan-header comment line against, per field.
HEADER_CHECK = {
    "context.electrochemistry.potential_setpoint_V": "the potential held during this scan",
    "context.electrochemistry.potential_scale": "the reference scale of the potential held during this scan",
    "context.electrochemistry.pH": "the pH of the electrolyte during this scan",
    "context.electrochemistry.electrolyte.name": "the electrolyte the sample was in during this scan",
    "context.electrochemistry.electrolyte.concentration_M": "the electrolyte's concentration during this scan",
}


def _passing_sentences(ids: Sequence[str], cand_by_id: Mapping[str, Mapping], source_path_of: Mapping[str, Any]) -> str:
    """r5 B1: the sentence(s) behind value-less cell-type targets that name the cell only in passing
    (:data:`bundle.PASSING_MENTION_REASON`), quoted with where they are: ``'…' (notes.txt @ line 12)``. Empty unless
    EVERY target is such a candidate."""
    said: list[str] = []
    for i in ids:
        c = cand_by_id.get(i) or {}
        if (c.get("state_basis") or {}).get("not_proposable_reason") != B.PASSING_MENTION_REASON:
            return ""
        ev = next((e for e in c.get("evidence") or () if e.get("method") != "ai_interpretation"), None) or {}
        where = source_path_of.get(ev.get("source_id")) or ev.get("relative_path")
        line = str(ev.get("locator") or "").split(" cell type statement")[0]
        one = _quoted(ev.get("literal_value")) + (f" ({where} @ {line})" if where and line else "")
        if one not in said:
            said.append(one)
    return "; ".join(said[:3]) + (f" (and {len(said) - 3} more)" if len(said) > 3 else "")


def _confirmable_candidates(targets: Sequence[Mapping], cand_by_id: Mapping[str, Mapping],
                            writable: frozenset[str]) -> list[Mapping]:
    """The candidate targets ``confirm`` can record: each carries a value its field takes (not value-less, not
    unfit: ``_extracted_value_problem``). Their values are what :func:`_confirmed_value_text` prints."""
    return [c for t in targets if t.get("kind") == "candidate" and (c := cand_by_id.get(t.get("id"))) is not None
            and c.get("value") is not None and _extracted_value_problem(c, writable) is None]


def confirm_value_shown(bundle: Mapping, q: Mapping) -> list[str]:
    """The candidates whose extracted VALUE question ``q``'s text prints (H1, c6-r): for a ``confirm_value``
    question that offers ``confirm``, every confirmable target — its text states each distinct value with its
    count, so a value shared by several targets is shown for each of them. Every one is an exposure, recorded
    by ``bundle questions`` / ``bundle show question`` before printing (as the web page records its own).
    Empty for any other question (a value-less, unfit or informational one prints no extracted value)."""
    if q.get("kind") != "confirm_value" or "confirm" not in (q.get("allowed_decisions") or ALLOWED_DECISIONS["confirm_value"]):
        return []
    cand_by_id = {c["candidate_id"]: c for c in bundle.get("candidates") or ()}
    return [c["candidate_id"] for c in _confirmable_candidates(q.get("targets") or (), cand_by_id, B._writable_paths())]


def _ordinal(n: int) -> str:
    return f"{n}{'th' if 10 <= n % 100 <= 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"


def sample_number_words(stem: str, witness: Mapping | None, *, electrode_position: int | None = None) -> tuple[str, str] | None:
    """How a question names a ``sample_or_electrode_number`` reading of the run named ``stem`` (``witness``: one of its
    evidence entries): ``None`` keeps "sample or electrode number", which the reading is only where the files settle it —
    a name that LEADS with its run number and has this number second (``05_06_…``: the importer's ordinal rule,
    confirmed by the domain owner, DEC-47), or the position a scientist said is the electrode. Otherwise
    ``("file-name number", where it sits; that nobody said yet what it is)``: measured on a real BL6-2c beamtime, the
    ordinal rule read the run counter ``10`` of ``PtCCNPs_on_Au_3_10_m1000mV`` (electrode 3) as the electrode, and
    the question called it the electrode number."""
    from . import grouping as G

    ev = witness or {}
    own = str(ev.get("relative_path") or "").rsplit("/", 1)[-1] == stem
    pos = G.name_token_position(stem, ev.get("locator")) if own else None
    toks = G._stem_tokens(stem)
    if pos is not None and (pos == electrode_position or (pos == 2 and toks and toks[0].isdigit())):
        return None
    pending = "whether it names an electrode or counts runs is not yet said"
    if pos is not None:
        return "file-name number", f"the {_ordinal(pos)} token of {stem}; {pending}"
    where = str(ev.get("relative_path") or "").rsplit("/", 1)[-1]
    return "file-name number", (f"read from the file name {where}; " if where else "") + pending


def _sample_reading_text(groups: Sequence[str], written: Mapping[str, Sequence[tuple]]) -> str:
    """The sample reading a partition's groups share, as the FILES write it (the partition key is lowercased):
    "sample name 'ZZ1', sample or electrode number '01'"; a key the groups spell differently lists each spelling.
    An entry may carry a third item, a note said after the spellings (:func:`sample_number_words`)."""
    spellings: dict[str, list[str]] = {}
    notes: dict[str, str] = {}
    for gid in groups:
        for key, literal, *note in written.get(gid) or ():
            if literal not in spellings.setdefault(key, []):
                spellings[key].append(literal)
            if note and note[0] and key not in notes:
                notes[key] = note[0]
    return ", ".join(f"{key.replace('_', ' ')} " + " or ".join(_quoted(s) for s in lits[:3]) + ("…" if len(lits) > 3 else "")
                     + (f" ({notes[key]})" if key in notes else "")
                     for key, lits in spellings.items())


def left_out_filled_text(left: Sequence[tuple[str | None, str]], stem_of_run: Mapping[str, str],
                         guess_quotes: Mapping[str, str] | None = None) -> str:
    """1.19.0 (re-review M1): the sentence a question ends with when it leaves out targets a registered rule FILLED
    (``questions skip filled values``): how many, for which runs (their file stems; ``the beamtime`` for a beamtime
    value), and how to correct one (``decide --target``, or the end review). ``""`` when it leaves none out. 1.22.0
    (review M4): the GUESSED ones (``guess_quotes``: target id -> the quote the guess rests on) are said apart: "the
    skill guessed it from <quote>"."""
    if not left:
        return ""
    guess_quotes = guess_quotes or {}
    filled = [(r, t) for r, t in left if t not in guess_quotes]
    guessed = [(r, t) for r, t in left if t in guess_quotes]

    def runs_of(pairs: Sequence[tuple[str | None, str]]) -> str:
        names = sorted({stem_of_run.get(r) or r if r else "the beamtime" for r, _ in pairs})
        return ", ".join(names[:5]) + (f" and {len(names) - 5} more" if len(names) > 5 else "")

    def change(ids: Sequence[str]) -> str:
        return (f"to change one, `isaac bundle decide <bundle_dir> --target {ids[0]} --decision correct --value <value> "
                '--by "<your name>"`' + (f" (its id; the others: {', '.join(ids[1:4])}{'…' if len(ids) > 4 else ''})"
                                          if len(ids) > 1 else ""))

    out = ""
    if filled:
        ids = [tid for _, tid in filled]
        out += (f" Left out, because a rule filled the value from the evidence: {len(ids)} value(s), for "
                f"{runs_of(filled)}; " + change(ids) + ", or change it in the end review.")
    if guessed:
        ids = [tid for _, tid in guessed]
        quote = guess_quotes[ids[0]]
        out += (f" Left out, because the skill guessed it from \"{quote}\": {len(ids)} value(s), for "
                f"{runs_of(guessed)}; a guess, not yet confirmed; " + change(ids) + ", or check it in the end review.")
    return out


def guess_quotes_of(bundle: Mapping) -> dict[str, str]:
    """1.22.0 (review M4): ``{target id: the quote its guess rests on}`` for every GUESSED value of ``bundle``."""
    quote_of = {str(i.get("interpretation_id")): i.get("quote") for i in bundle.get("ai_interpretations") or ()
                if isinstance(i, Mapping)}
    out: dict[str, str] = {}
    for o in [*(bundle.get("candidates") or ()), *(bundle.get("missing_values") or ())]:
        if o.get("value_state") == B.STATE_GUESSED:
            q = next((quote_of[r] for r in (o.get("fill") or {}).get("readings") or () if quote_of.get(r)), None)
            out[str(o.get("candidate_id") or o.get("value_id"))] = str(q or "a Claude reading of the files")[:200]
    return out


def _qid(*parts: str) -> str:
    return "Q-" + hashlib.sha1("|".join(parts).encode("utf-8")).hexdigest()[:10]


#: The counter question's id (the grouping step's experiment-wide question; DEC-91: never changes).
COUNTER_QUESTION_ID = _qid("experiment", "naming_counter_positions", _COUNTER_GQ_ID)
#: r4-b M2: one command keeps apart every open merge candidate whose names differ only at positions a scientist said
#: are not counters (``grouping.said_not_counter_candidates``), resolved through the counter question's id
KEEP_APART_SAID_NOT_COUNTER_COMMAND = (f"isaac bundle decide <bundle_dir> --question {COUNTER_QUESTION_ID} "
                                       f"--decision {B.KEEP_APART_DECISION} --by \"<your name>\"")
#: The instrument clock's time-zone question's id (the same inputs as always).
CLOCK_QUESTION_ID = _qid("experiment", "clock_time_zone", "instrument_clock")


def keep_apart_said_not_counter_command(candidate_ids: Sequence[str]) -> str:
    """r4-c L3: :data:`KEEP_APART_SAID_NOT_COUNTER_COMMAND` pinned to the merge candidates a reply listed (one ``--target``
    each): run later, it keeps apart exactly those, or is refused, naming what changed, when the cautioned ones differ."""
    return KEEP_APART_SAID_NOT_COUNTER_COMMAND + "".join(f" --target {i}" for i in candidate_ids)


def consolidate(bundle: Mapping, *, compositions_out: dict | None = None, include_answered: bool = False,
                explain_counter: bool = True, answered_out: set | None = None) -> dict:
    """``questions.json`` v2 for ``bundle``. Pure: reads the bundle, writes nothing.

    ``compositions_out``, when given, receives the composer's report per live group that "blocking" was judged
    by (:func:`compositions`, no processing file read), for :func:`minimum_answers_for_one_group` to reuse on
    this same, unchanged bundle instead of composing every group again.

    ``include_answered`` puts the targets a scientist ANSWERED back into the questions that asked them (a value
    question the import asked: a missing value, a needs-review or blocking extracted candidate, a conflict), and
    keeps an answered absorber, counter or clock-zone question (:data:`RESOLVABLE_WHEN_ANSWERED`). The
    buckets, and so the ids, are the same ones (DEC-91: a question's scope and partition never depend on an
    answer), so an answered question is found under the id it was asked with: what ``decide --question`` resolves
    when the question is no longer open, and what ``bundle show question`` shows (:func:`answered_question`).

    ``explain_counter=False`` (with ``include_answered``): an answered counter question's text says only
    "Answered." — whether the current groups follow the answer needs a regroup preview (``grouping.propose``),
    which a caller that only resolves targets (``decide --question``, the template) does not need.

    ``answered_out``, when given (with ``include_answered``), receives the id of each value target that is in the
    payload ONLY because it was answered (the plain payload does not ask it): what a caller that needs both payloads
    reads instead of consolidating twice (r4-c HIGH-1, ``template._question_command``)."""
    from .template import deprecated_terms

    schema, basis = _target_schema()
    # THE SET-POINT A CONTROL MODE NEEDS (1.5.0): the target schema's conditional rules make the
    # set-point required for some modes, so a run whose mode a file states or a scientist confirmed
    # (bundle.control_mode_by_run) has its set-point asked as BLOCKING. A run with no mode adds
    # nothing, and no mode is ever derived from a set-point (or the reverse).
    control_mode = B.control_mode_by_run(bundle)
    required_by_mode: dict[str | None, list[str]] = {}

    def required_base(mode: str | None) -> list[str]:
        if mode not in required_by_mode:
            base = list(B.required_record_paths(schema, control_mode=mode)) + list(B.PORTAL_REQUIRED_PATHS)
            if basis["schema"] == "local_export_target":
                # DEC-76: the pinned schema accepts an unknown temperature as null + not_reported,
                # which the composer writes; asking for it is optional there, never blocking.
                base = [p for p in base if p != "context.temperature_K"]
            required_by_mode[mode] = base
        return required_by_mode[mode]
    groups = live_groups(bundle)
    run_by_key = {r["run_key"]: r["run_id"] for r in bundle["runs"]}
    run_by_id = {r["run_id"]: r for r in bundle["runs"]}
    cand_by_id = {c["candidate_id"]: c for c in bundle["candidates"]}
    writable = B._writable_paths()
    source_path_of = {x["source_id"]: x.get("relative_path") for x in bundle.get("sources") or ()}
    ai_hints = _ai_hint_index(bundle)
    group_of: dict[str, str] = {}
    for g in groups:
        for key in g.get("member_run_keys") or ():
            rid = run_by_key.get(key)
            if rid and rid not in group_of:
                group_of[rid] = g["group_id"]
    # GROUPED: the record composer decides what blocks (a run no live group holds becomes no record)
    has_groups = bool(bundle.get("record_groups"))
    # r5 B5: A RUN KEPT AS CONTEXT (`context_run_keys`: the scientist's exported file of a run, its data not merged) is
    # no measurement run and goes into no record: nothing is asked about it, and it is in no count or reach. Its group
    # stays its scope holder (`group_of`), so no surviving question's scope, and so its id, moves (DEC-91).
    context = B.context_run_ids(bundle)

    def outside(runs) -> int:
        return sum(1 for r in runs if r not in group_of) if has_groups else 0
    group_order = {g["group_id"]: i for i, g in enumerate(groups)}
    run_order = {r["run_id"]: i for i, r in enumerate(bundle["runs"])}
    reaction_runs = {c["run_id"] for c in bundle["candidates"] if c["target_field_path"] in ("context.electrochemistry.reaction", "context.reaction.name")}

    def required_for(path: str, run_id: str | None) -> str | None:
        req = [REQUIRED_AS_FIELD.get(r, r) for r in required_base(control_mode.get(run_id))]
        if run_id in reaction_runs and run_id not in ex_situ:
            # slice 5f: an ex situ measurement (dry, as-is, no electrolyte) ran no reaction
            req += list(B.REACTION_REQUIRED_PATHS)
        return B._required_for(path, req)

    # A SAMPLE PARTITION: groups whose grouping basis records the SAME sample reading share
    # their sample questions (never across a differing reading; never for an empty basis).
    sample_key_of_group: dict[str, str] = {}
    # ...and that reading as the FILES write it (the key above is lowercased), for the question's text (LOW5)
    sample_written_of_group: dict[str, list[tuple]] = {}
    from .grouping import SAMPLE_NUMBER_KEY, own_name_witnesses
    from .labels import answered_electrode_position

    electrode_at = answered_electrode_position(bundle)
    stem_of_run = {r["run_id"]: str(r.get("stem") or "") for r in bundle["runs"]}
    for g in groups:
        sample = (g.get("basis") or {}).get("sample")
        if isinstance(sample, Mapping) and sample:
            canon = {k: (v.get("value") if isinstance(v, Mapping) else v) for k, v in sorted(sample.items())}
            sample_key_of_group[g["group_id"]] = json.dumps(canon, sort_keys=True)
            written = []
            for k, v in sorted(sample.items()):
                ids = v.get("candidate_ids") if isinstance(v, Mapping) else None
                lit = next((lits[0] for i in ids or () if (lits := (cand_by_id.get(i) or {}).get("observed_literals"))), None)
                shown = lit if lit is not None else canon[k]
                if shown is not None and not isinstance(shown, (list, dict)):
                    words = None
                    if k == SAMPLE_NUMBER_KEY and ids:
                        # never "electrode" for a number the files do not settle as one (sample_number_words)
                        c = cand_by_id.get(ids[0]) or {}
                        stem = stem_of_run.get(c.get("run_id"), "")
                        witness = next(iter(own_name_witnesses(c, stem)), None) or next(iter(c.get("evidence") or ()), None)
                        words = sample_number_words(stem, witness, electrode_position=electrode_at)
                    written.append((words[0], str(shown), words[1]) if words else (k, str(shown)))
            sample_written_of_group[g["group_id"]] = written

    # what the FILES record for each field (a differing recorded condition blocks experiment-wide
    # propagation). ID STABILITY (DEC-91): the scope and partition of a question — and so its id —
    # are read ONLY from what the import recorded, never from the answers given since. An answer
    # given for some targets therefore takes exactly those targets out and leaves the question for
    # the rest under the SAME id; answers that already differ are stated in its text instead.
    recorded: dict[str, set[str]] = {}
    for c in bundle["candidates"]:
        # r5 B1: a cell named only in passing gives no value locally, but the IMPORT recorded one: counted as it was
        value = c["value"] if c["value"] is not None else B.passing_reading_value(c)
        if c["target_field_path"] and value is not None:
            recorded.setdefault(c["target_field_path"], set()).add(json.dumps(value, sort_keys=True))
    answered: dict[str, set[str]] = {}
    decisions = B._decisions_by_target(bundle.get("scientist_decisions") or ())
    # slice 5f: the runs measured ex situ (no reaction ran), read with the decisions already indexed, and those whose
    # reaction a scientist answered (their drive and catalysis are offered, not blocking)
    ex_situ = B.ex_situ_run_ids(bundle, decisions)
    reaction_answered = {o.get("run_id") for kind, rows, key in (("candidate", bundle["candidates"], "candidate_id"),
                                                                  ("missing_value", bundle["missing_values"], "value_id"))
                         for o in rows if o.get("run_id") in ex_situ
                         and o.get("target_field_path") in ("context.reaction.name", "context.electrochemistry.reaction")
                         and (decisions.get((kind, str(o.get(key)))) or {}).get("decision") in ("correct", "confirm")}
    # ASKED AGAIN: a scientist's answer the record cannot take (bundle.eligibility_for_official_record,
    # e.g. "ex situ" where the schema allows ex_situ) leaves its target unanswered for the record, so
    # it is asked again — in the SAME bucket, so under the SAME id — with the reason stated. A
    # start time whose clock zone changed is asked again by its own question below; a path no answer
    # can ever reach (an array path, no write route) is never asked again (nothing would land).
    reconfirm_ids = {x["candidate_id"] for x in B.local_clock_reconfirm(bundle)}
    conflict_again: dict[str, dict] = {}

    def not_eligible_answer(obj: Mapping, kind: str) -> dict | None:
        # the ONE definition of "answered, but the record cannot take it" (bundle.unusable_answer_reason)
        if B.unusable_answer_reason(obj, writable) is None:
            return None
        fit = obj.get("eligibility_for_official_record") or {}
        if kind == "candidate":
            if obj["candidate_id"] in reconfirm_ids:
                return None
            d = B.candidate_decision(bundle, obj, decisions)
            value, tid = B.final_value(obj["value"], d, obj.get("readings")), obj["candidate_id"]
            via = (d or {}).get("target") or {}
            if via.get("kind") == "conflict":
                # answered by settling a conflict: THAT question (its id) is asked again
                conflict_again[via.get("id")] = {"target": {"kind": "conflict", "id": via.get("id")}, "answered": value,
                                                 "decision_id": (d or {}).get("decision_id"), "reason": fit.get("reason"),
                                                 "candidate_id": tid}
                return None
        else:
            d = decisions.get(("missing_value", obj["value_id"]))
            value, tid = B.final_value(None, d), obj["value_id"]
        return {"target": {"kind": kind, "id": tid}, "answered": value, "decision_id": (d or {}).get("decision_id"),
                "reason": fit.get("reason")}

    path_of_value = {m["value_id"]: m["target_field_path"] for m in bundle["missing_values"]}
    unfit_values = {m["value_id"] for m in bundle["missing_values"] if not_eligible_answer(m, "missing_value")}
    for (kind, tid), d in decisions.items():
        if kind == "missing_value" and d.get("value") is not None and tid in path_of_value and tid not in unfit_values:
            answered.setdefault(path_of_value[tid], set()).add(json.dumps(d["value"], sort_keys=True))

    def scope_of_run(run_id: str | None) -> str:
        if run_id is None:
            return "experiment"
        gid = group_of.get(run_id)
        return f"group:{gid}" if gid else f"run:{run_id}"

    related: dict[str, list[dict]] = {}
    for c in bundle["candidates"]:
        if c["target_field_path"]:
            related.setdefault(c["target_field_path"], []).append(c)
    # r5e M1: a sample field's related readings by the sample reading of the group their run is in (None: no group, or
    # a group that records no sample reading), each list in bundle order; built once per sample field, on first use
    related_by_sample: dict[str, dict[str | None, list[tuple[int, dict]]]] = {}

    def related_hints(path: str, partition: str | None, runs: set[str]) -> list[dict]:
        """The related readings a question shows (the first :data:`_HINTS_PER_QUESTION`). r5e M1: for a sample field,
        never another sample's: a reading made for a group whose own sample reading differs from the question's is
        left out (``CC1`` beside a question about the groups of another sample)."""
        if not path.startswith("sample."):
            return related.get(path, [])[:_HINTS_PER_QUESTION]
        if path not in related_by_sample:
            by_key: dict[str | None, list[tuple[int, dict]]] = {}
            for i, c in enumerate(related.get(path, [])):
                by_key.setdefault(sample_key_of_group.get(group_of.get(c["run_id"])), []).append((i, c))
            related_by_sample[path] = by_key
        own = {sample_key_of_group.get(group_of.get(r)) for r in runs}
        if partition and partition.startswith("sample=") and partition != "sample=unrecorded":
            own.add(partition[len("sample="):])
        by_key = related_by_sample[path]
        kept = sorted((x for k in own | {None} for x in by_key.get(k, ())[:_HINTS_PER_QUESTION]), key=lambda x: x[0])
        return [c for _, c in kept[:_HINTS_PER_QUESTION]]

    buckets: dict[tuple, dict] = {}
    # 1.19.0 (re-review M1): the FILLED targets each question leaves out (not asked: a rule filled them), by the
    # question's key, so its text names the runs it leaves out and how to correct one
    filled_left_out: dict[tuple, list[tuple[str | None, str]]] = {}
    guess_quotes = guess_quotes_of(bundle)  # 1.22.0 (review M4): a guess is said as one, with its quote

    def add(key: tuple, *, kind: str, path: str | None, target: dict, run_id: str | None, scope: str,
            blocking: str | None, partition: str | None = None, field: str | None = None, again: dict | None = None):
        q = buckets.get(key)
        if q is None:
            q = buckets[key] = {
                "kind": kind,
                "scope": scope,
                "partition": partition,
                "target_field_path": path,
                "required_by": blocking,
                "targets": [],
                # LINEAR, not quadratic: membership is checked against this set (order is the list's)
                "target_keys": set(),
                "per_scope_targets": {},
                "fields": {},
                "runs": set(),
                "asked_again": [],
            }
        if field is not None:
            q["fields"].setdefault(field, []).append(target["id"])
        tkey = (target["kind"], target["id"])
        if tkey not in q["target_keys"]:
            q["target_keys"].add(tkey)
            q["targets"].append(target)
            if again is not None:
                q["asked_again"].append({**again, **({"field": field} if field is not None else {})})
        q["per_scope_targets"].setdefault(scope_of_run(run_id), []).append(target["id"])
        if run_id:
            q["runs"].add(run_id)
        if blocking and not q["required_by"]:
            q["required_by"] = blocking

    # c7-r LOW-8: AN ANSWER SLOT THAT HOLDS NO ANSWER (deferred, its answer replaced by a defer) is not asked once the
    # beamtime-wide target of its field is answered with a value: that answer fills its run, so the slot is dead. It
    # stays in the bundle (the decision log names it), and `decide --question` still finds it among the answered.
    # 1.18.0: ONLY a scientist's beamtime-wide answer makes a slot dead. A beamtime-wide FILL does not: a slot a
    # scientist deferred under it stays asked, and the composer does not carry the fill onto its run
    # (bundle.runs_a_fill_cannot_reach; a decision, a defer included, always beats a fill)
    beamtime_answered = {o.get("target_field_path") for o in [*bundle["candidates"], *bundle["missing_values"]]
                         if o.get("run_id") is None and o.get("value_state") == B.STATE_SCIENTIST_CONFIRMED
                         and not B.is_reviewed_fill(o)}  # 1.21.0: a reviewed fill is still a fill here, as composed

    def dead_slot(m: Mapping) -> bool:
        if m["target_field_path"] not in beamtime_answered or not B.is_answer_slot(m):
            return False
        d = decisions.get(("missing_value", m["value_id"]))
        return d is None or d.get("decision") in B.NEUTRAL_DECISIONS

    from .labels import is_label_slot, label_questions

    for m in bundle["missing_values"]:
        if is_label_slot(m):
            continue  # a condition label's answer: asked and shown by its own question (labels.label_questions)
        if (m["target_field_path"] in B.REACTION_REQUIRED_PATHS and m["run_id"] in ex_situ and not include_answered
                and ("missing_value", m["value_id"]) not in decisions and m["run_id"] not in reaction_answered):
            # slice 5f: an ex situ measurement ran no reaction: its drive and catalysis are not asked — unless the
            # scientist ANSWERED its reaction: then they are offered (not blocking), to keep the answer in the record
            continue
        again = None
        back = False  # asked here only because it was answered (answered_out)
        left_filled = False  # 1.19.0: not asked because a rule filled it; its question says so
        if not include_answered and dead_slot(m):
            continue
        if answered_out is not None and include_answered and dead_slot(m):
            back = True
        if m["value_state"] not in _UNANSWERED:
            again = not_eligible_answer(m, "missing_value")
            # 1.18.0 (DEC-96): a FILLED value is not asked, but it stays ADDRESSABLE: with include_answered it is in
            # the question that would ask it, under the same id, so `decide --question`, a workbook row and a site
            # card can still record a correction, and the correction wins
            if again is None and not (include_answered and m.get("extracted_state", B.STATE_MISSING) in _UNANSWERED
                                      and (("missing_value", m["value_id"]) in decisions
                                           or m["value_state"] in B.FILL_STATES or B.is_reviewed_fill(m))):
                if include_answered or m["value_state"] not in B.FILL_STATES or B.is_answer_slot(m):
                    continue
                left_filled = True
            back = back or again is None
        path, rid = m["target_field_path"], m["run_id"]
        if rid in context:
            continue
        if rid is not None and group_of and rid not in group_of:
            run = run_by_id.get(rid)
            if run is not None and not run["run_candidate"]:
                continue
        if back and answered_out is not None:
            answered_out.add(m["value_id"])
        blocking = required_for(path, rid)
        partition = None
        if B.is_answer_slot(m):
            # c7-r: AN ANSWER SLOT IS ITS RUN'S OWN (a deferred one is asked for its group), never a target inside the
            # beamtime question: `--only group:<id>` on that question then always answers EVERY run of the group
            # (mutations.group_answer_targets), a merged group's too, not only the run that holds a slot
            scope = scope_of_run(rid)
        elif _is_shared(path) and len(recorded.get(path, ())) <= 1:
            scope = "experiment"
        elif path.startswith("sample.") and sample_key_of_group.get(group_of.get(rid)):
            scope, partition = "experiment", f"sample={sample_key_of_group[group_of[rid]]}"
        elif path.startswith("sample.") and not recorded.get(path) and rid in group_of:
            # Nothing in the import records ANY reading for this field and the group has no
            # sample basis: asked once with the choice stated — never across a recorded,
            # differing reading.
            scope, partition = "experiment", "sample=unrecorded"
        else:
            scope = scope_of_run(rid)
        if left_filled:
            key = (scope, "missing_value", path, partition) if blocking else (scope, "optional_values", None, partition)
            filled_left_out.setdefault(key, []).append((rid, m["value_id"]))
            continue
        if blocking:
            add((scope, "missing_value", path, partition), kind="missing_value", path=path, partition=partition,
                target={"kind": "missing_value", "id": m["value_id"]}, run_id=rid, scope=scope, blocking=blocking, again=again)
        else:
            # OPTIONAL values are one question per scope, listing each field (answered per
            # field with --field), so they never outnumber the blocking ones.
            add((scope, "optional_values", None, partition), kind="optional_values", path=None, partition=partition,
                target={"kind": "missing_value", "id": m["value_id"]}, run_id=rid, scope=scope, blocking=None, field=path,
                again=again)

    zone_decided = B.clock_zone_decision(bundle) is not None
    # 1.18.0: a FILL THE GROUP CANNOT TAKE (its runs filled with different values, or not every measured run has one)
    # is asked like the value it was read as, blocking or not: the record composer fills nothing for it until a
    # scientist answers (records.compose_group), so a question must ask it
    # 1.18.0: each field's run-level targets and decisions, read ONCE for the questions and the compositions below
    fill_blocks = B.fill_run_blocks(bundle, decisions) if has_groups else None
    unusable_fills = group_unusable_fills(bundle, group_of, context, decisions, fill_blocks) if has_groups else set()
    for c in bundle["candidates"]:
        path = c["target_field_path"]
        if not path or c["run_id"] in context:
            continue
        again = None
        state = c["value_state"]
        left_filled = False  # 1.19.0: not asked because a rule filled it; its question says so
        held_fill = c["candidate_id"] in unusable_fills
        if held_fill and (state in B.FILL_STATES or B.is_reviewed_fill(c)):
            state = c.get("extracted_state")  # asked as it was read, never as answered
        if state not in (B.STATE_NEEDS_REVIEW, B.STATE_CANDIDATE_EXTRACTED):
            again = not_eligible_answer(c, "candidate")
            if again is None:
                # ANSWERED (include_answered): asked as it was extracted, before the answer
                state = c.get("extracted_state")
                # 1.18.0: ...and a FILLED candidate likewise (not asked, still addressable, see above)
                if not (include_answered and state in (B.STATE_NEEDS_REVIEW, B.STATE_CANDIDATE_EXTRACTED)
                        and (c["value_state"] in B.FILL_STATES or B.is_reviewed_fill(c)
                             or B.candidate_decision(bundle, c, decisions) is not None)):
                    if include_answered or c["value_state"] not in B.FILL_STATES:
                        continue
                    left_filled = True
                if answered_out is not None:
                    answered_out.add(c["candidate_id"])
        if not zone_decided and B.is_local_clock_start(c):
            continue  # nothing to confirm until the clock's zone is stated: the zone question asks that
        blocking = required_for(path, c["run_id"])
        if again is None and state == B.STATE_CANDIDATE_EXTRACTED and not blocking and not held_fill:
            continue  # an extracted optional value is not asked about (one a scientist answered unfitly is)
        scope = scope_of_run(c["run_id"])
        if left_filled:
            filled_left_out.setdefault((scope, "confirm_value", path, None), []).append((c["run_id"], c["candidate_id"]))
            continue
        add((scope, "confirm_value", path, None), kind="confirm_value", path=path, partition=None,
            target={"kind": "candidate", "id": c["candidate_id"]}, run_id=c["run_id"], scope=scope, blocking=blocking,
            again=again)

    if has_groups:
        _move_outside_optional_targets(buckets, bundle, group_of, add, answered_out)

    # M6 (c15c): WHAT A RUN ALREADY HOLDS A SCIENTIST'S DECISION FOR: ``(run_id, composer path) -> [decision]``, from
    # every candidate and missing value of the run whose value a scientist confirmed or corrected (and the record can
    # take), alias-aware as the composer writes it (_composer_path). Built once, and only when a conflict names a run.
    # r4-b M1: ...and a BEAMTIME-WIDE decision (a candidate or missing value with no run) reaches every run a live record
    # group holds (records.compose_group proposes it for every group), except at a run-only path (DEC-69): held under
    # run None and counted for each such run. With no record groups yet, it reaches every run.
    from .records import RUN_ONLY_PATHS
    held_by_run: dict[tuple[str | None, str], list[tuple[Mapping, Any]]] | None = None
    beamtime_decision_ids: set[str] = set()

    def held(run_id: str, path: str) -> list[tuple[Mapping, Any]]:
        """``[(decision, the value it gives)]`` the run holds for ``path``: its own, then a beamtime-wide one."""
        nonlocal held_by_run
        if held_by_run is None:
            held_by_run = {}
            conflict_ids_of = B.conflict_ids_by_candidate(bundle)
            for kind, objs in (("candidate", bundle["candidates"]), ("missing_value", bundle["missing_values"])):
                for o in objs:
                    if ((o.get("value_state") in B.FILL_STATES or B.is_reviewed_fill(o)) and o.get("target_field_path")
                            and not (o.get("run_id") is None and o["target_field_path"] in RUN_ONLY_PATHS)):
                        # 1.18.0: a FILL is held like an answer (the composer pools it the same way); its "decision"
                        # names the rule, never a person
                        fill = o.get("fill") or {}
                        tid = o.get("candidate_id") or o.get("value_id")
                        held_by_run.setdefault((o.get("run_id"), _composer_path(o["target_field_path"])), []).append(
                            ({"decision_id": f"fill:{fill.get('rule_id')}", "target": {"kind": kind, "id": tid}},
                             fill.get("value")))
                        continue
                    if (not o.get("target_field_path") or o.get("value_state") != B.STATE_SCIENTIST_CONFIRMED
                            or B.unusable_answer_reason(o, writable)
                            or (o.get("run_id") is None and o["target_field_path"] in RUN_ONLY_PATHS)):
                        continue
                    d = (B.candidate_decision(bundle, o, decisions, conflict_ids_of) if kind == "candidate"
                         else decisions.get(("missing_value", o["value_id"])))
                    if d is not None and d.get("decision") in B.CONFIRMING_DECISIONS:
                        value = B.final_value(o.get("value") if kind == "candidate" else None, d, o.get("readings"))
                        held_by_run.setdefault((o.get("run_id"), _composer_path(o["target_field_path"])), []).append((d, value))
                        if o.get("run_id") is None:
                            beamtime_decision_ids.add(str(d.get("decision_id")))
        key = _composer_path(path)
        beamtime = held_by_run.get((None, key), []) if (run_id in group_of or not has_groups) else []
        return held_by_run.get((run_id, key), []) + beamtime

    members_by_group: dict[str, list[str]] | None = None

    def members_of(gid: str) -> list[str]:
        """The runs of live group ``gid`` (each run in the one group ``group_of`` names), built once."""
        nonlocal members_by_group
        if members_by_group is None:
            members_by_group = {}
            for rid, g in group_of.items():
                members_by_group.setdefault(g, []).append(rid)
        return members_by_group.get(gid, [])

    covered_conflicts: dict[str, list[str]] = {}
    conflicts_out = []
    for cf in bundle["conflicts"]:
        if (cf["value_state"] not in (B.STATE_CONFLICTING, B.STATE_NEEDS_REVIEW) and cf["conflict_id"] not in conflict_again
                and not (include_answered and ("conflict", cf["conflict_id"]) in decisions)):
            continue
        rids = cf["run_ids"]
        if rids and all(r in context for r in rids):
            continue  # r5 B5: only about runs kept as context, which no record holds
        if (answered_out is not None and cf["value_state"] not in (B.STATE_CONFLICTING, B.STATE_NEEDS_REVIEW)
                and cf["conflict_id"] not in conflict_again):
            answered_out.add(cf["conflict_id"])
        scope = scope_of_run(rids[0]) if rids else "experiment"  # the stored first run: the id never moves
        rids = [r for r in rids if r not in context]
        cand = cand_by_id.get(cf.get("candidate_id") or "")
        path = cand["target_field_path"] if cand else None
        # D6: a disagreement about a field the record REQUIRES blocks the record exactly as
        # a missing value does (a beamtime-scope one blocks every record).
        required = required_for(path, rids[0] if rids else None) if path else None
        affects = any(r in group_of for r in rids) or (not group_of and bool(rids)) or (required and not rids)
        if path and rids and cf["kind"] != B.MACRO_SETPOINT_CONFLICT_KIND:
            # r5f M7: never for a macro-versus-file-name set-point conflict: a decision on the set-point candidate (the file
            # name's reading, confirmed) is no answer to "macro or file name?", so it does not cover it
            # a decision that IS this conflict's own answer settles it already (it is then not open): not counted here
            own = {"kind": "conflict", "id": cf["conflict_id"]}
            by_run = [[(d, v) for d, v in held(r, path) if d.get("target") != own] for r in rids]
            # ...and every decision reaching its runs gives ONE value (r4-c MED-1: one run too, its own decision against
            # the beamtime one), counting the other runs of their live groups, whose decisions the record pools with them
            # (records.compose_group): runs decided differently still disagree, and the record fills nothing
            mates = [m for g in dict.fromkeys(group_of[r] for r in rids if r in group_of) for m in members_of(g)
                     if m not in rids]
            values = {json.dumps(v, sort_keys=True, default=str)
                      for ds in [*by_run, *(held(m, path) for m in mates)] for d, v in ds if d.get("target") != own}
            if all(by_run) and len(values) == 1:
                covered_conflicts[cf["conflict_id"]] = sorted({str(d.get("decision_id")) for ds in by_run for d, _ in ds})
        conflicts_out.append((scope, cf, affects, path, required))

    questions: list[dict] = []
    reach_index: dict | None = None
    passing_of: dict[str, str] = {}  # r6 I5: {question id: the in-passing sentence(s) its text quotes}
    for (scope, kind, path, partition), q in buckets.items():
        if kind == "optional_values":
            qid = _qid(scope, kind, partition or "")
            # A number given without --json is stored as text, which the schema's type check
            # then keeps out of the record (bundle.value_problem): say which fields need it.
            numeric_fields = sorted(f for f in q["fields"] if _is_numeric(_node(schema, f)))
            if scope == "experiment" and has_groups and reach_index is None:
                from .mutations import reach_index as _reach_index
                reach_index = _reach_index(bundle)  # r4-c HIGH-2: built once, for every field of every partition
            field_reach = _optional_field_reach(bundle, q["fields"], reach_index) if scope == "experiment" and has_groups else {}
            left = filled_left_out.get((scope, kind, path, partition)) or []
            questions.append(
                {
                    "question_id": qid,
                    "tier": TIER_OPTIONAL,
                    "blocking": False,
                    "why": "Optional: the record can be exported without these.",
                    "kind": kind,
                    "scope": scope,
                    "partition": partition,
                    "target_field_path": None,
                    "text": (f"{len(q['fields'])} optional field(s) no parser read a value for: {', '.join(sorted(q['fields']))}. Answer any you know."
                             + (f" Asked once for the groups with the same sample reading ({reading}, as the files write it)."
                                if partition and partition.startswith("sample=") and partition != "sample=unrecorded"
                                and (reading := _sample_reading_text(sorted({group_of[r] for r in q["runs"] if r in group_of}),
                                                                     sample_written_of_group)) else "")
                             + (_field_hints_text(fh) if (fh := _optional_field_hints(bundle, q["fields"], ai_hints)) else "")
                             + (S.beamline_hints_sentence(bundle) if "system.facility.beamline" in q["fields"] else "")
                             + _asked_again_text(q["asked_again"], {f: _eligible_values(f) for f in q["fields"]})
                             + _field_reach_text(field_reach)),
                    "asked_again": q["asked_again"],
                    **({"field_reach": field_reach} if field_reach else {}),
                    "applies_to": {"groups": len({group_of[r] for r in q["runs"] if r in group_of}), "runs": len(q["runs"]), "targets": len(q["targets"]),
                                   "runs_outside_live_groups": outside(q["runs"])},
                    "targets": q["targets"],
                    "per_scope_targets": q["per_scope_targets"],
                    "fields": {f: ids for f, ids in sorted(q["fields"].items())},
                    # bundle.allowed_values — the one list `decide` and eligibility (bundle.value_problem)
                    # refuse outside of and the export validates against — for each field it closes
                    "field_allowed_values": {f: a for f in sorted(q["fields"]) if (a := _eligible_values(f))},
                    # r5e M5: the deprecated terms those lists still hold (allowed; never offered), per field
                    **({"field_deprecated_values": dv} if (dv := {f: d for f in sorted(q["fields"])
                                                                  if (d := deprecated_terms(f, _eligible_values(f)))})
                       else {}),
                    "hints": [],
                    "field_hints": fh,
                    "allowed_values": None,
                    "answer_command": (f'isaac bundle decide <bundle_dir> --question {qid} --field <field path> --decision correct --value <value> --by "<your name>"'
                                       + (f"   # a number ({', '.join(numeric_fields)}): add --json, e.g. --value -0.8 --json" if numeric_fields else "")),
                }
            )
            if left:
                questions[-1]["text"] += left_out_filled_text(left, stem_of_run, guess_quotes)
                questions[-1]["left_out_as_filled"] = [{"run_id": r, "target_id": t} for r, t in left]
            continue
        node = _node(schema, path)
        passing_said = None
        # THE ONE LIST (H1): what is offered is exactly what `decide` accepts and the export validates
        # against (bundle.allowed_values) — a vocabulary-controlled field included (D4).
        enum = _eligible_values(path)
        numeric = _is_numeric(node)
        n_groups = len({group_of[r] for r in q["runs"] if r in group_of})
        if kind == "missing_value":
            text = f"What is the {_label(path)} ({path})? No source in this import states it."
            if scope == "experiment" and len(q["per_scope_targets"]) > 1:
                text += (f" Applies to {n_groups} group(s)" if n_groups else f" Applies to {len(q['runs'])} run(s), not yet grouped")
                if partition == "sample=unrecorded":
                    text += (" that record no sample reading — answer once ONLY if they are all the same sample;"
                             " otherwise answer per group (--only group:<id>).")
                else:
                    reading = _sample_reading_text(sorted({group_of[r] for r in q["runs"] if r in group_of}),
                                                   sample_written_of_group) if partition else ""
                    text += ((" with the same sample reading" + (f" ({reading}, as the files write it)" if reading else ""))
                             if partition else "") + " — answer once, or per group."
                if outside(q["runs"]):
                    text += (f" {outside(q['runs'])} of its {len(q['runs'])} run(s) are in no live record group (rejected, "
                             "merged or split, or never grouped): no record is built from them.")
            given = answered.get(path) or set()
            answers_differ = bool(given) and len(given | recorded.get(path, set())) > 1
            if answers_differ:
                # the question keeps its id (DEC-91); what the answers so far say is stated instead
                text += (f" Answers already given for this field elsewhere differ ({len(given)} distinct value(s) answered"
                         + (", besides what the files record" if recorded.get(path) else "")
                         + "): answer per group (--only group:<id>) unless they truly are all the same.")
            if enum:
                # c8-b LOW: a closed list may hold nothing that fits (a metal foil is none of the sample forms); the
                # vocabulary is not widened here, the question says what to do then
                text += (" If none of the allowed values fits, never pick the nearest one: if the scientist keeps "
                         "their own word, keep it as a vocabulary request (--value \"<their exact word>\" --as-said; "
                         "it records no decision); use --decision defer only if they do not know.")
            decision = "correct"
        else:
            decision = "confirm"
            answers_differ = False
        # WHAT A confirm_value QUESTION CAN BE ANSWERED WITH. A target whose candidate carries NO value
        # (the files hold text this build derives no value from) has nothing to confirm — `decide`
        # refuses `confirm` on it — so the question asks for the value instead, cites the text the
        # files hold, and never offers `confirm`. A path no answer can reach is informational.
        valueless = [t["id"] for t in q["targets"] if t["kind"] == "candidate" and (cand_by_id.get(t["id"]) or {}).get("value") is None]
        never = _never_lands(path, writable) if kind == "confirm_value" else None
        # A target whose EXTRACTED value its field refuses (bundle.value_problem — e.g. an older build
        # stored a confirm of it, now asked again) cannot be confirmed either: `decide` refuses that
        # confirm, so it is offered only `correct` (or reject / defer), exactly like a value-less one.
        unfit = ({t["id"]: why for t in q["targets"] if t["kind"] == "candidate" and t["id"] not in valueless
                  and (why := _extracted_value_problem(cand_by_id.get(t["id"]), writable)) is not None}
                 if kind == "confirm_value" and not never else {})
        unconfirmable = set(valueless) | set(unfit)
        decisions_offered = None
        own_literals: list[dict] = []
        if kind == "confirm_value":
            own_literals = _own_literal_hints(source_path_of, [cand_by_id[i] for i in (t["id"] for t in q["targets"]) if i in cand_by_id])
            summary = next((s for t in q["targets"] if (s := ((cand_by_id.get(t["id"]) or {}).get("state_basis") or {}).get("not_proposable_summary"))), None)
            if never:
                text = (f"For information only: the files hold a reading for the {_label(path)} ({path}), and no answer here can "
                        f"reach the record ({never}). The reading stays evidence; nothing is asked.")
                decisions_offered = list(INFORMATIONAL_DECISIONS)
            elif (len(valueless) == len(q["targets"])
                  and all(B.is_header_comment_candidate(cand_by_id.get(i) or {}) for i in valueless)):
                # r1d: a scan-header comment line that mentions the field in no form the rule reads: quoted, and asked
                lines = list(dict.fromkeys((e.get("literal_value"), e.get("locator"), e.get("relative_path"))
                                           for i in valueless for e in (cand_by_id[i].get("evidence") or ())[:1]))
                said = header_unread_text(path, *lines[0]) if lines else "a scan-header comment line mentions it"
                text = (f"What is the {_label(path)} ({path})? {said[:1].upper()}{said[1:]}"
                        + (f" ({len(lines) - 1} more comment line(s) like it: see the hints)" if len(lines) > 1 else "")
                        + ". No value was read from it, so this asks for one (no_value): give the value (correct), reject "
                        "it if no value is stated for this scan, or defer it.")
                decision = "correct"
                decisions_offered = list(VALUELESS_DECISIONS)
            elif len(valueless) == len(q["targets"]) and (passing := _passing_sentences(valueless, cand_by_id, source_path_of)):
                # r5 B1: the notes name the cell only in passing: the sentence is quoted and the value asked, never offered
                text = (f"What is the {_label(path)} ({path})? No parser read a statement of it for these runs. The notes "
                        f"name a cell only in passing, in a sentence about something else: {passing}. No value is read from that sentence: "
                        "give the value yourself (correct) if you know it, or reject or defer it.")
                decision = "correct"
                decisions_offered = list(VALUELESS_DECISIONS)
                passing_said = passing
            elif len(valueless) == len(q["targets"]):
                text = (f"What is the {_label(path)} ({path})? The files hold text for it (see the hints) but no value this "
                        "build can carry" + (f": {summary.rstrip('.')}" if summary else "")
                        + ". No value was read, so this asks for one (no_value): give the value yourself (correct), or "
                        "reject or defer it.")
                decision = "correct"
                decisions_offered = list(VALUELESS_DECISIONS)
            elif len(unconfirmable) == len(q["targets"]):
                text = (f"What is the {_label(path)} ({path})? The value extracted from the files does not fit the field ("
                        + next(iter(unfit.values())).rstrip(".")
                        + "), so there is nothing to confirm: give the value yourself (correct), or reject or defer it.")
                decision = "correct"
                decisions_offered = list(VALUELESS_DECISIONS)
            else:
                # HIGH2 (c6-a): the question states exactly what `confirm` records — the value and its unit
                # (exactly the candidates `confirm_value_shown` names, so each value printed is recorded as an exposure)
                confirmable = _confirmable_candidates(q["targets"], cand_by_id, writable)
                text = (f"Is the extracted {_label(path)} ({path}) right?" + _confirmed_value_text(path, confirmable)
                        + " Confirm it, or correct it." + _macro_reading_note(bundle, q["targets"], scope_of_run))
                if valueless:
                    text += (f" {len(valueless)} of its {len(q['targets'])} target(s) carry no value ({', '.join(valueless[:5])}"
                             f"{'…' if len(valueless) > 5 else ''}): confirm refuses them; answer those with correct --value, "
                             "per group (--only group:<group_id>).")
                if unfit:
                    names = sorted(unfit)
                    text += (f" {len(unfit)} of its {len(q['targets'])} target(s) carry an extracted value the field refuses "
                             f"({', '.join(names[:5])}{'…' if len(names) > 5 else ''}): confirm refuses them too; answer those "
                             "with correct --value, per group (--only group:<group_id>).")
        hints = []
        if path.startswith("attribution.produced_by."):
            hints.append({"kind": "folder_name", "literal": bundle["source_root"]["label"], "locator": "the imported folder's name",
                          "note": "A PI or group name in a folder name is a HINT to ask about, never an answer."})
        if path.startswith("system.facility."):
            hints += S.facility_hints(bundle)
            text += S.beamline_hints_sentence(bundle) if path == "system.facility.beamline" else ""  # r5d H2
        ai = ai_hints([t["id"] for t in q["targets"]], scopes=q["per_scope_targets"])
        # the text THIS question's own targets hold comes first (a value-less question is answered from it)
        against = ai_hints.contradicted([t["id"] for t in q["targets"]]) if hasattr(ai_hints, "contradicted") else []
        hints = own_literals + ai + against + hints
        if ai and not never:
            text += _ai_sentence(ai)
        text += _contradiction_sentence(against)  # slice 5d (finding 3)
        mine = {t["id"] for t in q["targets"]}
        shown_own = {h.get("candidate_id") for h in own_literals}
        # r6 I5: a sentence named in passing is quoted once: a related reading of that same sentence is not repeated
        own_lines = {(h.get("literal"), h.get("source_id"), h.get("locator")) for h in own_literals} if passing_said else set()
        for c in related_hints(path, partition, q["runs"]):
            ev0 = next((e for e in c["evidence"] if e["method"] != "ai_interpretation"), None) or {}
            if own_lines and (c["observed_literals"] or [None])[0] and (
                    (c["observed_literals"][0], ev0.get("source_id"), ev0.get("locator")) in own_lines):
                continue
            if c["observed_literals"] and c["candidate_id"] not in shown_own:
                ev = next((e for e in c["evidence"] if e["method"] != "ai_interpretation"), None)
                hints.append({"kind": "related_reading", "candidate_id": c["candidate_id"], "literal": c["observed_literals"][0],
                              "locator": (ev or {}).get("locator"), "source_id": (ev or {}).get("source_id"),
                              # a reading of the same field ELSEWHERE in the import (another run or group) is
                              # context, not this question's own evidence
                              "of_this_question": c["candidate_id"] in mine})
        # TECHNIQUE_HINT_RULE_ID: a macro or script name is never a technique hint (the reading stays evidence)
        hints, code_left_out = S.technique_hints(path, hints)
        if code_left_out:
            if not any(h.get("kind") in S.LITERAL_HINT_KINDS for h in hints):
                text = text.replace(" (see the hints)", "", 1)
            text += S.technique_hints_left_out_sentence(code_left_out)
        text += _asked_again_text(q["asked_again"], {path: enum})
        left = filled_left_out.get((scope, kind, path, partition)) or []
        text += left_out_filled_text(left, stem_of_run, guess_quotes)
        value_arg = "<value>" + (" --json" if numeric else "")
        qid = _qid(scope, kind, path, partition or "")
        if passing_said:
            passing_of[qid] = passing_said
        blocking_here = bool(q["required_by"]) and not never
        per_group_note = ("   # answers given so far DIFFER: answer per group with --only group:<group_id>" if answers_differ
                          else "   # per group: add --only group:<group_id>" if len(q["per_scope_targets"]) > 1 else "")
        # the scopes a `confirm` is accepted for: every target there carries a value its field takes
        confirmable_scopes = sorted(sc for sc, ids in q["per_scope_targets"].items() if not unconfirmable.intersection(ids))
        if never:
            command = f"# nothing to answer: no answer to {qid} can reach the record ({never})"
        elif decision == "confirm" and unconfirmable:
            # A MIXED question: `decide` checks every target and refuses the whole answer when one cannot be
            # confirmed, so a confirm is offered only per scope where every target can be (confirmable_scopes)
            command = (f'isaac bundle decide <bundle_dir> --question {qid} --decision confirm --only <scope> --by "<your name>"'
                       + "   # confirm only a scope in confirmable_scopes"
                       + (f" ({', '.join(confirmable_scopes[:3])}{'…' if len(confirmable_scopes) > 3 else ''})" if confirmable_scopes else
                          " (none: answer every scope with --decision correct --value <value>)")
                       + "; answer the others with --decision correct --value <value>")
        else:
            command = (f'isaac bundle decide <bundle_dir> --question {qid} --decision {decision}'
                       + (f" --value {value_arg}" if decision == "correct" else "")
                       + ' --by "<your name>"' + per_group_note)
        entry = {
            "question_id": qid,
            "partition": partition,
            "tier": TIER_BLOCKING if blocking_here else TIER_OPTIONAL,
            "blocking": blocking_here,
            "why": (f"The record cannot be exported without it: the target schema requires {q['required_by']}."
                    if blocking_here else
                    f"Informational: {never}." if never else "Optional: the record can be exported without it."),
            "kind": kind,
            "scope": scope,
            "target_field_path": path,
            "text": text,
            "applies_to": {"groups": n_groups, "runs": len(q["runs"]), "targets": len(q["targets"]),
                           "runs_outside_live_groups": outside(q["runs"])},
            "targets": q["targets"],
            "per_scope_targets": q["per_scope_targets"],
            "hints": hints,
            **({"code_hints_left_out": code_left_out} if code_left_out else {}),
            "allowed_values": enum,
            # r5e M5: the deprecated terms the list still holds (allowed; never offered)
            **({"deprecated_values": dv} if (dv := deprecated_terms(path, enum)) else {}),
            # L2: the answers already given for this field differ — an agent following
            # answer_command should answer per group (--only), not once for all
            "answers_differ": answers_differ,
            "answer_command": command,
        }
        if kind == "confirm_value":
            entry["targets_without_a_value"] = len(valueless)
            entry["targets_with_an_unfit_value"] = len(unfit)
            entry["confirmable_scopes"] = confirmable_scopes if "confirm" in (decisions_offered if decisions_offered is not None
                                                                              else ALLOWED_DECISIONS[kind]) else []
            entry["lands_in_record"] = not never
            if never:
                entry["informational"] = True
        if left:
            entry["left_out_as_filled"] = [{"run_id": r, "target_id": t} for r, t in left]
        if q["asked_again"]:
            entry["asked_again"] = q["asked_again"]
            entry["reason"] = "answer_not_eligible_for_official_record"
        if decisions_offered is not None:
            entry["allowed_decisions"] = decisions_offered
        if kind == "confirm_value" and valueless and len(valueless) == len(q["targets"]) and not never:
            # r3a M6: a confirm_value question (the kind keeps its id) whose targets hold NO value asks for one
            entry["no_value"] = True
        questions.append(entry)
    for scope, cf, affects, path, required in conflicts_out:
        cf_runs = [r for r in cf["run_ids"] if r not in context]
        enum = _eligible_values(path) if path else None
        again = [conflict_again[cf["conflict_id"]]] if cf["conflict_id"] in conflict_again else []
        # A DISAGREEMENT NO RECORD FIELD HOLDS (a comment line, a unit spelling, a file-name declaration) cannot
        # change a record, whichever reading is chosen: it is counted apart, never as affecting a record.
        no_field = (None if required else "something no record field holds (e.g. a comment line or a unit spelling)" if not path
                    else (f"{path}, which no record field takes an answer for ({lands})" if (lands := _never_lands(path, writable)) else None))
        reaches = bool(required) or (bool(affects) and no_field is None)
        qid = _qid(scope, "resolve_conflict", cf["conflict_id"])
        answer = _conflict_answer(qid, cf, path, enum, writable, related, source_path_of, _is_numeric(_node(schema, path)) if path else False)
        conflict_hints, code_left_out = S.technique_hints(path, answer["hints"])  # TECHNIQUE_HINT_RULE_ID
        n_groups = len({group_of[r] for r in cf_runs if r in group_of})
        applies = {"groups": n_groups, "runs": len(cf_runs), "targets": 1}
        if not cf["run_ids"] and reaches and has_groups:
            # A BEAMTIME-WIDE disagreement (no run named) fills every record built: it reaches every live group, as
            # the composer counts it (blocks_groups), never "0 groups"
            applies = {"groups": len(groups), "runs": sum(1 for r in group_of if r not in context), "targets": 1,
                       "beamtime_wide": True}
        questions.append(
            {
                **({"asked_again": again, "reason": "answer_not_eligible_for_official_record"} if again else {}),
                "question_id": qid,
                "partition": None,
                "tier": TIER_BLOCKING if required else (TIER_CONFLICT if reaches else TIER_OPTIONAL),
                "blocking": bool(required),
                "affects_record": reaches,
                **({"no_record_field": no_field} if no_field else {}),
                # slice 5f (DEC-105): one value written with and without the field's own unit is no disagreement
                **({"unit_only": True, "informational": True, "allowed_decisions": []}
                   if (unit_only := B.unit_only_conflict(cf, path)) and not required else
                   {"unit_only": True} if unit_only else {}),
                "why": ("One value, written with and without its unit: no disagreement, nothing to answer."
                        if unit_only and not required else
                        "The sources write ONE value, once with the field's own unit and once without: no disagreement; "
                        "confirm it to record it." if unit_only else
                        f"The record cannot be exported until this is settled: the target schema requires {required}."
                        if required else
                        f"The sources disagree about {no_field}: settling it records which reading is right, as "
                        "evidence, and changes no record." if no_field else
                        "The sources disagree; a record built from these runs carries whichever reading you choose."
                        if affects else "The sources disagree about something outside any record group."),
                "kind": "resolve_conflict",
                "scope": scope,
                "target_field_path": path,
                "text": (("The sources write one value, with and without its unit (" if unit_only else "The sources disagree (")
                         + f"{cf['kind']}{', ' + str(cf['subject']) if cf['subject'] else ''}). "
                         # r5f M7: a macro-versus-file-name set-point conflict says what it found (names, run, time slot)
                         + (f"{cf['explanation']} " if cf["kind"] == B.MACRO_SETPOINT_CONFLICT_KIND and cf.get("explanation") else "")
                         + answer["text"] + (S.technique_hints_left_out_sentence(code_left_out) if code_left_out else "")
                         + _asked_again_text(again, {path: enum} if path else {})),
                "applies_to": applies,
                "targets": [{"kind": "conflict", "id": cf["conflict_id"]}],
                "per_scope_targets": {scope: [cf["conflict_id"]]},
                "hints": conflict_hints,
                **({"code_hints_left_out": code_left_out} if code_left_out else {}),
                "allowed_values": enum,
                **answer["fields"],
                "answer_command": ("# nothing to answer: one value, written with and without its unit"
                                   if unit_only and not required else answer["command"]),
            }
        )

    # THE GROUPING STEP'S OWN EXPERIMENT-SCOPE QUESTIONS (e.g. which filename positions are
    # run counters). Answered with a set_counter_positions decision, then a regroup.
    # DEC-91: a position is ANSWERED once a scientist stated it is a counter (the latest
    # set_counter_positions) or is not one (set_not_counter_positions); the question asks only about
    # the positions still open and drops out when none is — under the SAME id throughout.
    from .mutations import counter_positions

    answered_positions = any(d.get("decision") in ("set_counter_positions", B.NOT_COUNTER_DECISION)
                             for d in bundle.get("scientist_decisions") or ())
    said_counter = set(counter_positions(bundle) or ())
    said_not = B.not_counter_positions(bundle)
    counter_gqs = [gq for gq in bundle.get("grouping_questions") or ()
                   if isinstance(gq, Mapping) and gq.get("kind") == "naming_counter_positions"]
    if include_answered and not counter_gqs and (said_counter or said_not):
        # ANSWERED: the grouping step no longer lists the question (a regroup applied the answer, or it never asked it
        # and the answer was given straight to `decide`), but its id is the one it would be asked with, so it is still
        # found. Worded from what the regroup preview SHOWS, and only that (L4, c6-r): while the next regroup would
        # still change a group or free a merge, the answer is not applied to the current groups yet. The preview
        # proposes every group again (`grouping.propose`: ~0.6 s on 180 synthetic runs), so it is computed only when
        # the text is shown (`explain_counter`); a caller resolving targets alone gets the plain "Answered."
        pending: Mapping = {}
        if said_counter and explain_counter:
            from .mutations import counter_answer_preview

            pending = counter_answer_preview(bundle)
        applied_now = not (pending.get("groups_joined") or pending.get("groups_split") or pending.get("merge_decisions_unblocked"))
        counter_gqs = [{"id": _COUNTER_GQ_ID, "kind": "naming_counter_positions",
                        "positions": sorted(p for p in said_counter | set(said_not) if p > 0),
                        "text": "Which filename token positions are run or acquisition counters? ("
                                + ("Answered." if said_counter and not explain_counter else
                                   "Answered; the current groups already follow it, so the grouping step has nothing left "
                                   "to ask." if applied_now else
                                   "Answered, and not applied yet to the current groups. "
                                   + str(pending.get("statement") or "")) + ")"}]
    # slice 5f (DEC-105): the counter deduced from a file sequence (yellow) settles the positions it covers while no
    # scientist answered; the question stays listed, as information with the reason, and any answer replaces it
    from .grouping import counter_deduction

    deduction = counter_deduction(bundle) if counter_gqs else None
    dpos = set((deduction or {}).get("positions") or ())
    from .grouping import deduction_joined_groups

    # C1 (review of 5f): groups the deduction joined that nothing shows are repeats wait on this question: it is asked
    unconfirmed = sorted(gid for gid, j in deduction_joined_groups(bundle).items() if not j["confirmed_by"]) \
        if deduction else []
    for gq in counter_gqs:
        asked_positions = [int(p) for p in gq.get("positions") or () if isinstance(p, int)]
        # `last` is answered "no" when every position those last tokens sit at is said not to be a counter
        last_at = last_token_positions(bundle) if LAST_POSITION in asked_positions else []
        # c16-r M5: a last-token position ruled either way (a counter, or not one) is answered
        ruled_at = set(said_counter) | set(said_not)
        open_last = [p for p in last_at if p not in ruled_at]
        open_positions = [p for p in asked_positions if p not in said_counter and p not in said_not and p not in dpos
                          and not (p == LAST_POSITION and last_at and not open_last)]
        deduced_here = [p for p in asked_positions if p in dpos]
        if asked_positions and not open_positions and not include_answered and not deduced_here:
            continue  # every position it asks about is answered: it drops out of the open list
        qid = _qid("experiment", "naming_counter_positions", str(gq.get("id") or gq.get("text") or ""))
        text = str(gq.get("text") or "Which filename token positions are run or acquisition counters?")
        # REAL NAMES, NOT A PATTERN: the file names this bundle holds, the asked token marked
        examples = _counter_examples(bundle, open_positions or asked_positions, ruled=ruled_at)
        # slice 5d (finding 13): two names an answer naming the open positions would make one name (as grouping
        # compares names); none: no answer can join or free a group, so the question has nothing to ask (informational)
        from .grouping import counter_answer_acts, counter_answer_pair

        pair = counter_answer_pair(bundle, open_positions, said_counter) if open_positions else None
        # review I2: also not moot when grouping said an answer resolves merge candidates (another reading of the
        # name keeps them apart though their name keys agree)
        moot = bool(open_positions) and not counter_answer_acts(bundle, gq, open_positions, said_counter)
        if _COUNTER_PLACEHOLDER in text:
            # r5 B2: real names only; with none to show, the pattern goes (it marks the 2nd token, whatever is asked)
            text = text.replace(_COUNTER_PLACEHOLDER, "(e.g. " + "; ".join(
                f"the {_ordinal(p)} token: " + (" vs ".join(ex["differ"]) if ex["differ"] else
                                               f"{ex['one']} (no two names differ in this token alone)")
                + (f", while it is not a number in {ex['elsewhere']}" if ex["elsewhere"] else "")
                for p, ex in examples.items()) + ")" if examples else
                "(" + ", ".join(f"the {_ordinal(p)} token" for p in (open_positions or asked_positions)) + ")")
        example_names = {str(p): ex["differ"] + ([ex["one"]] if ex.get("one") else []) + ([ex["elsewhere"]] if ex["elsewhere"] else [])
                         for p, ex in examples.items()}
        if pair and not any(ex["differ"] for p, ex in examples.items() if p in open_positions):
            # no two names differ in ONE open token alone, but two differ only in the open tokens together: show them
            text += (f" Together, these tokens are the only difference between {_marked_tokens(pair[0], open_positions)} "
                     f"and {_marked_tokens(pair[1], open_positions)}: if they are "
                     "counters, those runs are proposed as one group.")
            example_names["together"] = [_marked_tokens(x, open_positions) for x in pair]
        if moot:
            text += (" Nothing to ask now: no two file names here differ only in these tokens (compared as grouping "
                     "compares names), so no answer would join or free a group; it is listed for information only. A "
                     "number read from one of these tokens by its position (an electrode number, say) is still not "
                     "filled until the token is settled: its own question asks it.")
        if deduced_here:
            text += (f" {deduction['statement']} (rule {deduction['rule_id']}, yellow: shown in the review). "
                     + (f"It joined {len(unconfirmed)} group(s) whose runs nothing shows are repeats (no repeat marker, "
                        "not listed in one File Number table): they wait on your answer, so it is asked."
                        if unconfirmed else
                        "So it is not asked; an answer to it replaces this reading." if not open_positions else
                        "The other positions are still asked."))
        if asked_positions and not open_positions and not deduced_here:
            text += " Already answered: every position it asks about (" + ", ".join(map(_position_shown, asked_positions)) + ")."
        elif len(open_positions) < len(asked_positions) and not (deduced_here and not open_positions):
            text += (" Already answered: position(s) " + ", ".join(_position_shown(p) for p in asked_positions if p not in open_positions)
                     + f"; still open: {', '.join(map(_position_shown, open_positions))}.")
        text += (" If none of the open positions is a counter (the numbers name distinct samples, electrodes or "
                 "conditions, or are a plain sequence that does not mark repeats), say so with "
                 f"{B.NOT_COUNTER_DECISION}: grouping is unchanged by that answer and each merge candidate stays open.")
        questions.append(
            {
                "question_id": qid,
                "partition": None,
                "tier": TIER_CONFLICT,
                "blocking": False,
                "why": "It decides which runs are repeats of one measurement, and so how many records there are.",
                "kind": "naming_counter_positions",
                "scope": "experiment",
                "target_field_path": None,
                "text": text,
                # answered (include_answered): the positions a no-counter answer names again, never one said to be a counter
                "positions": open_positions or [p for p in asked_positions if p not in said_counter] or asked_positions,
                # what a "no" names: the open last-token positions (never one already said to be a counter)
                **({"last_token_positions": open_last or [p for p in last_at if p not in said_counter] or last_at}
                   if last_at and LAST_POSITION in asked_positions else {}),
                **({"example_names": example_names} if example_names else {}),
                # r7 J7: a run kept as context (an exported copy of another run) is no run of its own here
                "applies_to": {"groups": len(groups), "runs": sum(r["run_id"] not in context for r in bundle["runs"]),
                               "targets": 1},
                "targets": [{"kind": "experiment", "id": "experiment"}],
                "per_scope_targets": {"experiment": ["experiment"]},
                "hints": [{"kind": "grouping", "literal": ([n for names in example_names.values() for n in names] if example_names
                                                           else gq.get("examples") or gq.get("options")),
                           "locator": "file names in this bundle, the asked token in [brackets]" if example_names else "the grouping step"}],
                "allowed_values": None,
                "answered": answered_positions,
                # slice 5d (finding 13): an open question no answer can act on is not asked
                **({"informational": True, "nothing_to_regroup": True} if moot else {}),
                # slice 5f: deduced, and nothing else open: listed for information with the reason
                **({"informational": True, "deduced": {k: deduction[k] for k in ("rule_id", "positions", "basis",
                                                                                  "statement", "colour")}}
                   if deduced_here and not open_positions and not unconfirmed else
                   {"deduced": {k: deduction[k] for k in ("rule_id", "positions", "basis", "statement", "colour")}}
                   if deduced_here else {}),
                # r2-a M3: while a position is open the answer decides which runs are repeats, and a regroup keeps
                # decided groups: it is asked before any group is confirmed, so it sorts first (`order` below)
                "order_critical": (not (asked_positions and not open_positions) and not moot) or bool(
                    deduced_here and unconfirmed),
                **({"holds_joined_groups": unconfirmed} if deduced_here and unconfirmed else {}),
                **({"deferred": deferred} if (deferred := counter_deferral(bundle)) else {}),
                "answer_command": (
                    'isaac bundle decide <bundle_dir> --target experiment --decision set_counter_positions '
                    '--positions <n[,m] or last> --by "<your name>"  &&  isaac bundle group <bundle_dir> --regroup'
                    f'   # none is a counter: isaac bundle decide <bundle_dir> --question {qid} --decision {B.NOT_COUNTER_DECISION} --by "<your name>"'
                    f'   # not known: isaac bundle decide <bundle_dir> --question {qid} --decision defer --by "<your name>"'
                ),
            }
        )

    # THE INSTRUMENT CLOCK'S TIME ZONE (1.4.0): asked once for the beamtime while local-clock start
    # times wait on it. No value is suggested: no file states one (CLAUDE.md §5).
    zq = B.clock_zone_question(bundle)
    if zq is None and include_answered and B.clock_zone_decision(bundle) is not None:
        # ANSWERED: the question as it was asked, before any zone was stated (the same text, so the same id)
        zq = B.clock_zone_question({**bundle, "scientist_decisions": [
            d for d in bundle.get("scientist_decisions") or () if d.get("decision") != B.CLOCK_ZONE_DECISION]})
    if zq is not None:
        qid = CLOCK_QUESTION_ID
        questions.append(
            {
                "question_id": qid,
                "partition": None,
                "tier": TIER_OPTIONAL,
                "blocking": False,
                "why": ("Optional: the record can be exported without a start time, but these runs' start times "
                        "stay out of it until the clock's time zone is stated."),
                "kind": "clock_time_zone",
                "scope": "experiment",
                "target_field_path": B.XDC_START_PATH,
                "text": zq["text"],
                "applies_to": {"groups": len({group_of[r] for r in zq["run_ids"] if r in group_of and r not in context}),
                               "runs": sum(1 for r in zq["run_ids"] if r not in context), "targets": 1},
                "targets": [{"kind": "experiment", "id": "experiment"}],
                "per_scope_targets": {"experiment": ["experiment"]},
                "hints": [{"kind": "local_clock_literal", **zq["example"],
                           "note": "The header's own words: a local clock time with no zone. A hint about WHAT is asked, never an answer."}]
                + [{"kind": "clock_offset_pair", "rule_id": B.CLOCK_OFFSET_RULE_ID, **p,
                    "note": ("A SPEC header writes one instant as UTC (#E) and as local clock time (#D): their difference "
                             "is the offset of the clock that wrote it."
                             + ("" if (zq.get("suggestion") or {}).get("value") is not None else
                                " It is the SPEC computer's clock; the clock this question asks about may differ."))}
                   for p in ((zq.get("suggestion") or {}).get("pairs") or ())],
                "allowed_values": None,
                "suggested_value": (zq.get("suggestion") or {}).get("value"),
                **({"suggestion": {k: v for k, v in zq["suggestion"].items() if k != "pairs"}} if zq.get("suggestion") else {}),
                "answer_command": (f'isaac bundle decide <bundle_dir> --question {qid} --decision {B.CLOCK_ZONE_DECISION} '
                                   '--value <IANA time-zone name> --by "<your name>"'),
                **({"deferred": deferred} if (deferred := _clock_zone_deferral(bundle)) else {}),
            }
        )

    # A START TIME CONFIRMED UNDER ANOTHER CLOCK ZONE is asked again: its confirmation no longer
    # counts (bundle.local_clock_binding_problem), and it must not vanish from the list.
    again: dict[str, list[dict]] = {}
    for x in B.local_clock_reconfirm(bundle):
        again.setdefault(scope_of_run(x["run_id"]), []).append(x)
    value_of = {c["candidate_id"]: c["value"] for c in bundle["candidates"]}
    for scope, every in again.items():
        # where the zone now gives NO single instant (ambiguous / nonexistent) there is nothing to
        # confirm: each such start is asked on its own, answered with `correct --value`
        for x in [x for x in every if value_of.get(x["candidate_id"]) is None]:
            cid = x["candidate_id"]
            qid = _qid(scope, "confirm_value", B.XDC_START_PATH, "clock_zone_changed_no_instant", cid)
            questions.append(
                {
                    "question_id": qid,
                    "partition": None,
                    "tier": TIER_OPTIONAL,
                    "blocking": False,
                    "why": "Optional, but a confirmed start time no longer counts: the instrument clock's time zone changed after it was confirmed.",
                    "kind": "confirm_value",
                    "reason": "clock_zone_changed_after_confirmation",
                    "scope": scope,
                    "target_field_path": B.XDC_START_PATH,
                    "text": (f"The instrument clock's time zone changed after start time {cid} was confirmed, so that "
                             "confirmation no longer counts, and under the zone now recorded its local time is not a single "
                             "instant (ambiguous or nonexistent): there is nothing to confirm. Correct it with the UTC start."),
                    "applies_to": {"groups": 1 if x["run_id"] in group_of else 0, "runs": 1, "targets": 1},
                    "targets": [{"kind": "candidate", "id": cid}],
                    "per_scope_targets": {scope: [cid]},
                    "hints": [{"kind": "why_asked_again", "literal": x["reason"], "candidate_id": cid}],
                    "allowed_values": None,
                    "allowed_decisions_note": "correct (with a UTC value), reject or defer; confirm is refused: there is no value to confirm",
                    "answer_command": (f'isaac bundle decide <bundle_dir> --question {qid} --decision correct '
                                       '--value YYYY-MM-DDTHH:MM:SSZ --by "<your name>"'),
                }
            )
        items = [x for x in every if value_of.get(x["candidate_id"]) is not None]
        if not items:
            continue
        qid = _qid(scope, "confirm_value", B.XDC_START_PATH, "clock_zone_changed")
        values = {x["candidate_id"]: value_of[x["candidate_id"]] for x in items}
        questions.append(
            {
                "question_id": qid,
                "partition": None,
                "tier": TIER_OPTIONAL,
                "blocking": False,
                "why": "Optional, but a confirmed start time no longer counts: the instrument clock's time zone changed after it was confirmed.",
                "kind": "confirm_value",
                "reason": "clock_zone_changed_after_confirmation",
                "scope": scope,
                "target_field_path": B.XDC_START_PATH,
                "text": (f"The instrument clock's time zone changed after {len(items)} start time(s) here were confirmed, so "
                         "those confirmations no longer count. Under the zone now recorded the start is "
                         + ", ".join(f"{v} ({cid})" for cid, v in values.items())
                         + ". Confirm it again, or correct it."),
                "applies_to": {"groups": len({group_of[x["run_id"]] for x in items if x["run_id"] in group_of}),
                               "runs": len({x["run_id"] for x in items}), "targets": len(items)},
                "targets": [{"kind": "candidate", "id": x["candidate_id"]} for x in items],
                "per_scope_targets": {scope: [x["candidate_id"] for x in items]},
                "hints": [{"kind": "why_asked_again", "literal": x["reason"], "candidate_id": x["candidate_id"]} for x in items[:_HINTS_PER_QUESTION]],
                "allowed_values": None,
                "answer_command": f'isaac bundle decide <bundle_dir> --question {qid} --decision confirm --by "<your name>"',
            }
        )

    questions += _absorber_questions(bundle, groups, include_answered=include_answered)
    if has_groups:
        questions += _quality_remark_questions(bundle, groups, include_answered=include_answered)

    def order(q):
        scope = q["scope"]
        if scope == "experiment":
            s = (0, 0)
        elif scope.startswith("group:"):
            s = (1, group_order.get(scope[6:], 10**9))
        else:
            s = (2, run_order.get(scope[4:], 10**9))
        # an informational question (nothing to answer) sorts after every question that has an answer; a
        # DEFERRED one ("I don't know") after every one not deferred in its tier, so it is not asked again first.
        # r2-a M3: the open counter question (not deferred) before every other, whatever its tier: confirmed groups
        # cannot be joined later (measured: 28th of 43 in the experiment scope, after 27 blocking questions)
        first = not (q.get("order_critical") and not q.get("deferred"))
        # r6h H2: within a tier, a disagreement about anything else before the (often many) start-time ones: a macro's
        # set-point was 40th of 93, behind 39 start-time conflicts
        # (the beamtime-wide start-time question too: after the other disagreements, before the per-group ones by scope)
        start_time = (q["kind"] in ("resolve_conflict", STATED_UTC_START_KIND)
                      and (q["target_field_path"] or "").startswith("timestamps."))
        # finding 1 (audit of 18 Nov 2026): the questions that put a DISTINGUISHING condition into a record
        # (``completeness``) come right after the blocking ones and before every other, whatever their tier number
        rank = 0 if q["tier"] == TIER_BLOCKING else (1 if q.get("completeness") else 2)
        return (first, rank, q["tier"], start_time, bool(q.get("informational")), bool(q.get("deferred")), s,
                q["target_field_path"] or "", q["question_id"])

    completeness = None
    if has_groups:
        reports = compositions(bundle, decision_of=decisions, fill_blocks=fill_blocks)
        if compositions_out is not None:
            compositions_out.update(reports)
        # r7 J2: EVERY live group that cannot become a record as it stands (processing_not_applicable:<code>, no_scans,
        # not_a_measurement_run: the cannot_export_reason `bundle list <dir> groups` gives), not only the last kind
        live_ids = {g["group_id"] for g in groups}
        cannot_export = {gid: why for gid, why in cannot_export_reasons(
            bundle, not_a_measurement_groups(bundle, groups, reports=reports)).items() if gid in live_ids}
        basis = {**basis, "record_composer": _agree_with_composer(
            questions, bundle, group_of, cand_by_id, reports, decision_of=decisions, cannot_export=cannot_export)}
    reading_said = _note_shared_evidence(questions, cand_by_id, bundle, passing_of)
    _note_same_reading_groups(questions, cand_by_id, bundle)
    _note_shared_reading_groups(questions, cand_by_id, bundle, reading_said)
    _note_shared_sample_tokens(questions, bundle)
    _note_agreeing_field_hints(questions, bundle)
    _mark_deferred(questions, decisions)
    _covered_by_run_decisions(questions, covered_conflicts, beamtime_decision_ids)
    _fold_into_file_restart(questions, bundle, decisions)
    _say_the_one_group(questions)
    # 1.20.0 (DEC-98): the beamtime's environment convention, asked ONCE for its potential-held measurements; while it is
    # open, each run's own environment question it reaches is covered by it (its id unchanged)
    env_q = _environment_convention_question(bundle, include_answered=include_answered)
    if env_q is not None:
        questions.append(env_q)
        if B.environment_convention_decision(bundle) is None:
            _cover_by_environment_convention(questions, env_q)
    if has_groups:
        beamtime_start = _stated_utc_start_question(questions, bundle, group_of, run_by_id, decisions)
        if beamtime_start is not None:
            questions.append(beamtime_start)
        # C1: a sample field asked once per electrode or once per run is asked ONCE per sample (its own id; every
        # member keeps its id and stays answerable). Which sample questions exist, and which members they have, is
        # read from the bundle WITH its answered targets back in (DEC-91): a sample question answered for some of its
        # members keeps its id, and an answer never makes a new one appear
        universe = None
        if not include_answered and _sample_family_field_answered(bundle, group_of):
            universe = {q["question_id"]: q for q in consolidate(bundle, include_answered=True,
                                                                 explain_counter=False)["questions"]
                        # item 10 of the 5a replay: a BEAMTIME question is no sample question (its "sample" is
                        # the whole beamtime); _beamtime_family_questions rebuilds it below, under the same id
                        if q.get("sample_family")
                        and (q["sample_family"].get("basis") != BEAMTIME_FAMILY_KEY)}
        questions += _sample_family_questions(questions, bundle, sample_written_of_group, universe=universe)
        # 1.22.0 (fix round of DEC-100, the real-beamtime replay R1b): a field asked per group with the SAME suggestion
        # everywhere (the reaction, its catalysis and drive, the control mode where the deduction cannot reach, the
        # cell) is asked ONCE for the beamtime, on the sample-question pattern: its own id, each group's question kept
        questions += _beamtime_family_questions(questions, bundle)
        # the condition labels (labels.py): new questions, each with its own id; no other question changes
        questions += label_questions(bundle, decisions=decisions, groups=groups, include_answered=include_answered)
        # r8 MED 5: a disagreement on a reading a label is proposed from points at that label's question (its why only)
        from .labels import point_conflicts_at_labels

        point_conflicts_at_labels(questions, bundle, group_of)
        # finding 1: ONE beamtime-wide question for the potential scale (its own id), reaching only the groups whose
        # names or files state a potential; then the local completeness tier is marked on every question that fills
        # a condition grouping used to keep two records apart
        scale_q = _potential_scale_question(questions, bundle, groups, group_of, context)
        if scale_q is not None:
            questions.append(scale_q)
            _cover_by_scale_question(questions, scale_q)
        # finding 4: the dose-reading question of the processing results, asked ONCE for the beamtime (its own id)
        dose_q = _dose_reading_question(bundle, groups, include_answered=include_answered)
        if dose_q is not None:
            questions.append(dose_q)
        # finding 1: the local completeness gate per group, and its tier on the questions
        from . import completeness as CP

        gate_of = CP.gates(bundle, reports, decisions, [g["group_id"] for g in groups if g["group_id"] not in cannot_export])
        for q in questions:
            q.setdefault("allowed_decisions", list(ALLOWED_DECISIONS.get(q["kind"], ())))
        CP.mark_questions(questions, bundle, gate_of, group_of)
        completeness = {**CP.summary(gate_of), **CP.answers_needed(questions)}
    questions.sort(key=order)
    _quote_passing_once(questions, passing_of)
    _say_electrolyte_disagreements(bundle, questions)
    for q in questions:
        q.setdefault("allowed_decisions", list(ALLOWED_DECISIONS.get(q["kind"], ())))
    return {
        "format": FORMAT_ID,
        "format_version": FORMAT_VERSION,
        "bundle_id": bundle.get("bundle_id"),
        "blocking_basis": basis,
        "counts": question_counts(questions, fine_grained_v1=len(bundle.get("questions") or ())),
        **({"record_completeness": completeness} if completeness is not None else {}),
        "questions": questions,
    }


def _say_electrolyte_disagreements(bundle: Mapping, questions: list[dict]) -> None:
    """1.30.0: a question asking an electrolyte member whose split reading a run's own file name disagrees with
    (``bundle.electrolyte_disagreements``: the name says acid, the reading a base, or the other way) says so, with the
    file name's word and the reading, in its text and in ``electrolyte_disagreements`` (the review page shows it)."""
    said = B.electrolyte_disagreements(bundle)
    if not said:
        return
    for q in questions:
        found = list(dict.fromkeys(s for t in q.get("targets") or () for s in said.get(str(t.get("id")), ())))
        if found:
            q["electrolyte_disagreements"] = found[:5]
            q["text"] = str(q.get("text") or "") + " " + found[0] + (
                f" ({len(found) - 1} more like it)" if len(found) > 1 else "")


#: finding 4 (audit of 18 Nov 2026): the processing rule isaac.xas.dose_damage.v2 asks, per result, whether a change
#: after the first scan at each spot is beam damage or a first scan still settling, and a bulk approval refuses each
#: such result. Before this it was only found by having a bulk approval refused. ONE experiment-scope question, its
#: id from its kind and rule only (DEC-91); answered with ``set_dose_reading`` on the experiment.
DOSE_QUESTION_KIND = "dose_reading"
#: The rule that asks it now (processing.engine_xas.DOSE_RULE_ID; processing is optional, so it is restated here).
DOSE_RULE_ID = "isaac.xas.dose_damage.v3"
DOSE_QUESTION_FLAG = "dose_reading_question"  # processing.engine_xas.DOSE_QUESTION_FLAG (processing is optional)
#: Question ids stay stable: the id is the one first minted, under v2, and does not move when the rule's version does
#: (the answer is a ``set_dose_reading`` decision on the experiment, which no rule version changes).
_DOSE_ID_RULE = "isaac.xas.dose_damage.v2"
DOSE_QUESTION_ID = _qid("experiment", DOSE_QUESTION_KIND, _DOSE_ID_RULE)
_DOSE_EXAMPLES = 3
DOSE_READING_WORDS = {
    "beam_damage": "the beam changes the sample at a spot: keep the first scan at each spot",
    "first_scan_settling": "the first scan at a spot is still settling: drop the first scan at each spot",
    "not_beam_damage": "neither: the rule drops nothing for it",
}


def dose_question_results(bundle: Mapping, groups: Sequence[Mapping] | None = None) -> list[tuple[Mapping, Mapping]]:
    """``[(group, result)]``: each live group whose current curve (:func:`curve_result`) still carries the open
    dose-reading question and that has no dose reading of its own (a group's ``set_dose_reading``)."""
    own = {(d.get("target") or {}).get("id") for d in bundle.get("scientist_decisions") or ()
           if d.get("decision") == B.DOSE_READING_DECISION and (d.get("target") or {}).get("kind") == "record_group"}
    out = []
    for g in (groups if groups is not None else live_groups(bundle)):
        if g["group_id"] in own:
            continue
        r = curve_result(bundle, g["group_id"])
        if r is None or r.get("state") == B.STATE_SCIENTIST_CONFIRMED:
            continue
        flags = set(r.get("review_flags") or ()) | set((r.get("qc") or {}).get("reasons") or ())
        if DOSE_QUESTION_FLAG in flags or (isinstance(r.get("dose_damage"), Mapping)
                                           and r["dose_damage"].get("outcome") == "question"):
            out.append((g, r))
    return out


def beamtime_dose_reading(bundle: Mapping) -> Mapping | None:
    """The scientist's latest ``set_dose_reading`` for the whole beamtime (target ``experiment``), or ``None``."""
    return next((d for d in reversed(bundle.get("scientist_decisions") or ())
                 if d.get("decision") == B.DOSE_READING_DECISION and (d.get("target") or {}).get("kind") == "experiment"),
                None)


def _dose_observation(result: Mapping) -> str:
    """What the rule saw, without its command: the result's own sentence from "at N of M spots" to why it cannot tell."""
    said = str((result.get("dose_damage") or {}).get("statement") or "")
    said = said.split("QUESTION: ", 1)[-1]
    return said.split(" Either it is", 1)[0].strip()


def _dose_reading_question(bundle: Mapping, groups: Sequence[Mapping], *, include_answered: bool = False) -> dict | None:
    """The beamtime-wide dose-reading question, or ``None``: asked while a live group's current result carries the
    open question and no beamtime reading is recorded. Once answered it is kept only for ``include_answered`` (so
    ``decide --question`` still resolves it and ``bundle show question`` shows it); the results processed before the
    answer keep their flag until ``isaac process`` runs again, which the answer's reply says."""
    open_ = dose_question_results(bundle, groups)
    answered = beamtime_dose_reading(bundle)
    if not open_ or (answered is not None and not include_answered):
        return None
    stem_of = {r["run_key"]: str(r.get("stem") or "") for r in bundle.get("runs") or ()}
    first = {g["group_id"]: stem_of.get((g.get("member_run_keys") or [None])[0], g["group_id"]) for g, _ in open_}
    hints = [{"kind": "processing_observation", "group_id": g["group_id"], "file": first[g["group_id"]],
              "result_id": B.processing_id(r), "literal": _dose_observation(r),
              "note": "What ISAAC's draft processing rule measured: an observation, never the answer."}
             for g, r in open_[:_DOSE_EXAMPLES]]
    runs = {k for g, _ in open_ for k in g.get("member_run_keys") or ()}
    qid = DOSE_QUESTION_ID
    values = "|".join(B.DOSE_READINGS)
    example = f" For example {first[open_[0][0]['group_id']]}: {_dose_observation(open_[0][1])}." if open_ else ""
    return {
        "question_id": qid,
        "partition": None,
        "tier": TIER_OPTIONAL,
        "blocking": False,
        "why": ("Not a record field: it decides which scans the merged curve of these groups keeps. Until it is "
                f"answered, a bulk approval refuses the {len(open_)} result(s) that carry it."),
        "kind": DOSE_QUESTION_KIND,
        "scope": "experiment",
        "target_field_path": None,
        "rule_id": DOSE_RULE_ID,
        "group_ids": [g["group_id"] for g, _ in open_],
        "text": (("Answered. " if answered is not None else "")
                 + f"In {len(open_)} record group(s) the white line changes after the first scan at each spot, and the "
                 f"processing rule cannot tell why.{example} Is it beam damage, or the first scan still settling? "
                 + " ".join(f"`{k}`: {v}." for k, v in DOSE_READING_WORDS.items())
                 + " One answer for the beamtime; a group that differs gets its own (the same decision with --target "
                   "<group id>). Nothing is decided until a scientist says, a bulk approval refuses these results "
                   "meanwhile, and after the answer `isaac process` must run again for the curves to follow it."),
        "applies_to": {"groups": len(open_), "runs": len(runs), "targets": 1},
        "targets": [{"kind": "experiment", "id": "experiment"}],
        "per_scope_targets": {"experiment": ["experiment"]},
        "hints": hints,
        "allowed_values": list(B.DOSE_READINGS),
        **({"answered": {"value": answered.get("value"), "decision_id": answered.get("decision_id")}}
           if answered is not None else {}),
        "answer_command": (f"isaac bundle decide <bundle_dir> --question {qid} --decision {B.DOSE_READING_DECISION} "
                           f'--value {values} --by "<your name>"  &&  isaac process <bundle_dir> --source <the beamtime '
                           "folder you imported>   # one group differs: isaac bundle decide <bundle_dir> --target "
                           f'<group id> --decision {B.DOSE_READING_DECISION} --value {values} --by "<your name>"'),
    }


#: 1.20.0 (DEC-98): ONE experiment-scope question, its id from its kind and field only (DEC-91): the measurements taken
#: in electrolyte while the cell was held at a potential (``bundle.environment_convention_targets``) — operando or in
#: situ? Answered with ``set_environment_convention`` on the experiment (``operando`` / ``in_situ``: the rule
#: ``bundle.FILL_ENVIRONMENT_RULE_ID`` fills every such run; ``per_run``: each run's environment is asked).
ENV_CONVENTION_KIND = "environment_convention"
ENV_CONVENTION_QUESTION_ID = _qid("experiment", ENV_CONVENTION_KIND, B.ENVIRONMENT_PATH)
_ENV_CONVENTION_EXAMPLES = 3
ENV_CONVENTION_WORDS = {
    "operando": "measured while the reaction ran under the potential (the cell held at it during the scan)",
    "in_situ": "measured in the cell, in electrolyte, under the potential, which this beamtime calls in situ",
    "per_run": "it differs by measurement: nothing is filled, and each measurement's environment is asked on its own",
}


def _environment_convention_question(bundle: Mapping, *, include_answered: bool = False) -> dict | None:
    """The beamtime-wide environment-convention question, or ``None``: asked while at least one potential-held run
    (``bundle.environment_convention_targets``) has no environment and no convention is recorded. Once answered it is
    kept only for ``include_answered`` (``decide --question`` re-answers it, ``bundle show question`` shows it)."""
    answered = B.environment_convention_decision(bundle)
    ctx = B.fill_context(bundle)
    # round 3, I-1: an operando / in situ answer that now reaches runs it was not given for re-opens the question,
    # OPTIONAL, under its own id: the fill goes on (one answer for the beamtime), and it is said
    extension = B.environment_convention_extension(bundle, ctx) if answered is not None else []
    if answered is not None and not include_answered and not extension:
        return None
    targets = B.environment_convention_targets(bundle, ctx, include_filled=True)
    resolved: list[dict] = []
    if answered is None:
        # 1.27.0 (DEC-106): runs the operando rule filled are no longer asked: listed with the reason
        rule_of = {m.get("value_id"): (m.get("fill") or {}).get("rule_id") for m in bundle.get("missing_values") or ()
                   if m.get("value_state") in B.FILL_STATES or B.is_reviewed_fill(m)}  # reviewed in the end review too
        # review minor: every run the operando rule filled, the series runs no convention target covers included
        resolved = [{"value_id": m["value_id"], "run_id": m["run_id"]} for m in bundle.get("missing_values") or ()
                    if m.get("target_field_path") == B.ENVIRONMENT_PATH and m.get("run_id")
                    and rule_of.get(m.get("value_id")) == B.FILL_OPERANDO_RULE_ID]
        targets = [t for t in targets if rule_of.get(t["value_id"]) is None]
        if not targets and resolved:
            return _environment_convention_resolved(bundle, ctx, resolved)
    if not targets:
        return None
    runs = {r["run_id"]: r for r in bundle.get("runs") or ()}
    cands = {c["candidate_id"]: c for c in bundle.get("candidates") or ()}
    readings = {i.get("interpretation_id"): i for i in bundle.get("ai_interpretations") or ()}
    decisions = {d.get("decision_id"): d for d in bundle.get("scientist_decisions") or ()}

    def stem(rid):
        return str((runs.get(rid) or {}).get("stem") or rid)

    named = _measurements_named([stem(t["run_id"]) for t in targets],
                                [(runs.get(t["run_id"]) or {}).get("legacy_number") for t in targets])
    examples, hints, seen = [], [], set()
    for t in targets[:_ENV_CONVENTION_EXAMPLES]:
        c = cands.get(t["setpoints"][0]) or {}
        ev = next((e for e in c.get("evidence") or () if e.get("method") != "ai_interpretation"), {})
        examples.append(f"{stem(t['run_id'])} at {c.get('value'):g} V" if isinstance(c.get("value"), (int, float))
                        else stem(t["run_id"]))
        hints.append({"kind": "file_literal", "candidate_id": c.get("candidate_id"), "run_id": t["run_id"],
                      "literal": ev.get("literal_value"), "relative_path": ev.get("relative_path"),
                      "locator": ev.get("locator"), "note": "the run's own set-point, as its file states it"})
    for t in targets:
        for kind, ref in t["corroboration"]:
            if (kind, ref) in seen or len(seen) >= _ENV_CONVENTION_EXAMPLES:
                continue
            seen.add((kind, ref))
            if kind == "reading" and ref in readings:
                i = readings[ref]
                hints.append({"kind": "reading", "interpretation_id": ref, "literal": i.get("quote"),
                              "relative_path": i.get("source_path"), "locator": i.get("excerpt_locator"),
                              "note": "a checked reading of the files: why these runs count as electrochemical"})
            elif kind == "candidate" and ref in cands:
                c = cands[ref]
                ev = next((e for e in c.get("evidence") or () if e.get("method") != "ai_interpretation"), {})
                hints.append({"kind": "file_literal", "candidate_id": ref, "literal": ev.get("literal_value"),
                              "relative_path": ev.get("relative_path"), "locator": ev.get("locator"),
                              "note": f"{c.get('target_field_path')}: why these runs count as electrochemical"})
            elif kind == "decision" and ref in decisions:
                hints.append({"kind": "answer", "decision_id": ref, "literal": decisions[ref].get("value"),
                              "note": "a scientist's answer: why these runs count as electrochemical"})
    earlier = sorted({str(v) for t in targets for _, v, s in t["env_readings"] if v is not None and s != "stated"})
    earlier_runs = [(t["run_id"], v) for t in targets for _, v, s in t["env_readings"] if v is not None and s != "stated"]
    for v in earlier[:2]:
        hints.append({"kind": "earlier_reading", "literal": v,
                      "note": f"an earlier reading suggested {v} for some of these runs: a hint only, never the answer"})
    n = len(targets)
    qid = ENV_CONVENTION_QUESTION_ID
    values = "|".join(B.ENVIRONMENT_CONVENTIONS)
    if extension:
        given_for = answered.get(B.ENVIRONMENT_CONVENTION_COVERS_KEY)
        newly = [stem(t["run_id"]) for t in targets if t["value_id"] in set(extension)]
        return {
            "question_id": qid, "partition": None, "tier": TIER_OPTIONAL, "blocking": False,
            "why": ("Optional: your answer already fills these measurements too (one answer for the beamtime); this says "
                    "so, and lets you confirm it for them or answer per measurement."),
            "kind": ENV_CONVENTION_KIND, "scope": "experiment", "target_field_path": None, "field": B.ENVIRONMENT_PATH,
            "rule_id": B.FILL_ENVIRONMENT_RULE_ID,
            "text": (f"Answered ({answered.get('value')}, {answered.get('decision_id')}"
                     + (f", for {len(given_for)} measurement(s)" if isinstance(given_for, list) else "")
                     + f"). {len(extension)} more measurement{'s' if len(extension) != 1 else ''} now take your answer "
                     f"(for example {', '.join(newly[:_ENV_CONVENTION_EXAMPLES])}"
                     + (f" and {len(newly) - _ENV_CONVENTION_EXAMPLES} more" if len(newly) > _ENV_CONVENTION_EXAMPLES else "")
                     + "): they qualified after it. Answer again with the same value to confirm it for them, or per_run "
                       "to have each measurement asked on its own."),
            "applies_to": {"runs": n, "targets": 1, "runs_since_the_answer": len(extension)},
            "targets": [{"kind": "experiment", "id": "experiment"}],
            "per_scope_targets": {"experiment": ["experiment"]},
            "covers_value_ids": [t["value_id"] for t in targets],
            "extends_to_value_ids": list(extension),
            "hints": hints,
            "allowed_values": list(B.ENVIRONMENT_CONVENTIONS),
            "answered": {"value": answered.get("value"), "decision_id": answered.get("decision_id")},
            "answer_command": (f"isaac bundle decide <bundle_dir> --question {qid} --decision "
                               f'{B.ENVIRONMENT_CONVENTION_DECISION} --value {values} --by "<your name>"'),
        }
    return {
        "question_id": qid,
        "partition": None,
        "tier": TIER_BLOCKING if answered is None else TIER_OPTIONAL,
        "blocking": answered is None,
        "why": ("Required: every record needs its measurement environment, and one answer here gives it for all of "
                f"these {n} measurements (each run's own environment question is covered by this one meanwhile)."),
        "kind": ENV_CONVENTION_KIND,
        "scope": "experiment",
        "target_field_path": None,
        "field": B.ENVIRONMENT_PATH,
        "rule_id": B.FILL_ENVIRONMENT_RULE_ID,
        "text": (("Answered. " if answered is not None else "")
                 + f"{n} measurement{'s were' if n != 1 else ' was'} taken in electrolyte while the cell was held at a "
                 f"potential ({named}; for example {'; '.join(examples)}). Is their measurement environment operando or "
                 "in situ? " + " ".join(f"`{k}`: {v}." for k, v in ENV_CONVENTION_WORDS.items())
                 + " One answer for the beamtime: a measurement whose own files, an answer or a stated reading give "
                   "another environment is still asked on its own."),
        "applies_to": {"runs": n, "targets": 1},
        # slice 5f (third fresh session): which measurements, named ("files 88-91", or their file names)
        "measurements": named,
        "targets": [{"kind": "experiment", "id": "experiment"}],
        "per_scope_targets": {"experiment": ["experiment"]},
        "covers_value_ids": [t["value_id"] for t in targets],
        "earlier_reading_runs": earlier_runs,
        "hints": hints,
        "allowed_values": list(B.ENVIRONMENT_CONVENTIONS),
        **({"answered": {"value": answered.get("value"), "decision_id": answered.get("decision_id")}}
           if answered is not None else {}),
        "answer_command": (f"isaac bundle decide <bundle_dir> --question {qid} --decision "
                           f'{B.ENVIRONMENT_CONVENTION_DECISION} --value {values} --by "<your name>"'),
    }


def _environment_convention_resolved(bundle: Mapping, ctx: Mapping, resolved: Sequence[Mapping]) -> dict:
    """1.27.0 (DEC-106): the environment-convention question, INFORMATIONAL, when every potential-held run took the
    operando rule's value (``bundle.FILL_OPERANDO_RULE_ID``, yellow): what was filled, why, and how to change it."""
    from .common_sense import beamtime_environment_words

    runs = {r["run_id"]: r for r in bundle.get("runs") or ()}
    stems = [str((runs.get(t["run_id"]) or {}).get("stem") or t["run_id"]) for t in resolved]
    named = _measurements_named(stems, [(runs.get(t["run_id"]) or {}).get("legacy_number") for t in resolved])
    value_of = {m.get("value_id"): B.fill_value(m) for m in bundle.get("missing_values") or ()}
    checked_of = {m.get("value_id"): B.is_reviewed_fill(m) for m in bundle.get("missing_values") or ()}
    values = sorted({str(value_of.get(t["value_id"])) for t in resolved})
    # the end review (1.21.0) confirmed some or all of these fills: said so (they are no longer "yellow: check it")
    n_checked = sum(1 for t in resolved if checked_of.get(t["value_id"]))
    all_checked = n_checked == len(resolved)
    from .common_sense import convention_here

    words = beamtime_environment_words(bundle, ctx)
    here = convention_here(ctx)
    because = (f"the beamtime's own notes say in situ ({'; '.join(words['in_situ'][:3])})" if values == ["in_situ"]
               and words["in_situ"] else f"the beamtime's own notes say operando ({'; '.join(words['operando'][:3])})"
               if words["operando"] else (here or {}).get("given") or "the beamtime's own word")
    qid = ENV_CONVENTION_QUESTION_ID
    choices = "|".join(B.ENVIRONMENT_CONVENTIONS)
    n = len(resolved)
    # the review (and the final check) list only what a BUILT record carries: a record group the scientist confirmed or
    # the clean-group rule took (``bundle.group_builds_record``) holds its member runs by run_key. A filled run in no
    # such group is not shown there: say so, by name, instead of sending the scientist to look for it.
    # a CONTEXT run is a member of its group too (grouping adds it to member_run_keys and context_run_keys), but
    # compose_group fills nothing on it, so the review never lists it: it is not "in a record" for this purpose
    in_record_keys = {k for g in bundle.get("record_groups") or () if B.group_builds_record(g)
                      for k in g.get("member_run_keys") or () if k not in set(g.get("context_run_keys") or ())}
    key_of = {rid: r.get("run_key") for rid, r in runs.items()}
    open_ = [t for t in resolved if not checked_of.get(t["value_id"])]
    listed = [t for t in open_ if key_of.get(t["run_id"]) in in_record_keys]
    unlisted = [t for t in open_ if key_of.get(t["run_id"]) not in in_record_keys]
    unlisted_names = _measurements_named([str((runs.get(t["run_id"]) or {}).get("stem") or t["run_id"]) for t in unlisted],
                                         [(runs.get(t["run_id"]) or {}).get("legacy_number") for t in unlisted])
    status, shown_in = _environment_status(n, n_checked, len(listed), unlisted_names, len(unlisted))
    colour = B.COLOUR_GREEN if all_checked else B.COLOUR_YELLOW
    if all_checked:
        why = ("Not asked: I filled it by common sense and you checked it in the review. Answer to change it for the "
               "whole beamtime.")
    else:
        why = ("Not asked: I filled it by common sense" + (". You checked some of it in the review" if n_checked else " (yellow)")
               + f". {shown_in}; answer to change it for the whole beamtime.")
    return {
        "question_id": qid, "partition": None, "tier": TIER_OPTIONAL, "blocking": False, "informational": True,
        "why": why,
        "kind": ENV_CONVENTION_KIND, "scope": "experiment", "target_field_path": None, "field": B.ENVIRONMENT_PATH,
        "rule_id": B.FILL_OPERANDO_RULE_ID,
        "resolved_by": {"rule_id": B.FILL_OPERANDO_RULE_ID, "value": values[0] if len(values) == 1 else values,
                        "colour": colour, "because": because, "measurements": n,
                        "checked_in_review": n_checked, "not_in_a_record_yet": len(unlisted)},
        "not_asked_because": (f"I filled {', '.join(values)} for {n} measurement{'s' if n != 1 else ''} held at a "
                              f"potential in electrolyte ({named}): {because}"
                              + (" (you checked it in the review)" if all_checked else "")),
        "text": (f"I filled the environment of {n} measurement{'s' if n != 1 else ''} held at a potential in electrolyte "
                 f"({named}) as {', '.join(values)}: {because}. {status} To give this "
                 "beamtime's own word instead, answer operando, in_situ, or per_run (each measurement asked on its own)."),
        "applies_to": {"runs": n, "targets": 1}, "measurements": named,
        "targets": [{"kind": "experiment", "id": "experiment"}],
        "per_scope_targets": {"experiment": ["experiment"]},
        # the measurements the convention covers (all filled by the operando rule meanwhile: no question of theirs is asked)
        "covers_value_ids": [t["value_id"] for t in resolved], "filled_value_ids": [t["value_id"] for t in resolved],
        "hints": [{"kind": "beamtime_words", "literal": w, "note": f"the beamtime's notes say {k} here"}
                  for k, ws in words.items() for w in ws[:2]],
        "allowed_values": list(B.ENVIRONMENT_CONVENTIONS),
        "answer_command": (f"isaac bundle decide <bundle_dir> --question {qid} --decision "
                           f'{B.ENVIRONMENT_CONVENTION_DECISION} --value {choices} --by "<your name>"'),
    }


def _environment_status(n: int, n_checked: int, n_listed: int, unlisted_names: str, n_unlisted: int) -> tuple[str, str]:
    """What the environment-convention text says about the review, true for every mix of the ``n`` filled runs:
    ``n_checked`` confirmed in the end review, ``n_listed`` still yellow in a built record (the review lists them) and
    ``n_unlisted`` still yellow in no built record (it does not; ``unlisted_names`` names them). Returns
    ``(status sentence(s), the line for why)``. Pure."""
    if n_checked == n:
        return "You checked it in the review.", ""
    first = f"You checked {n_checked} of them in the review. " if n_checked else ""
    one = n_unlisted == 1
    rest = ""
    if n_listed:
        rest = ("It is yellow: check it in the review." if not n_checked and not n_unlisted else
                f"{n_listed} of them {'is' if n_listed == 1 else 'are'} yellow: check {'it' if n_listed == 1 else 'them'} "
                "in the review.")
    if n_unlisted:
        if not n_checked and not n_listed:  # nothing is in a record yet, nothing checked: no names to repeat
            rest = (f"{'It is' if n == 1 else 'They are'} yellow, but {'it is' if n == 1 else 'they are'} in no record "
                    f"yet, so the review does not show {'it' if n == 1 else 'them'}.")
        else:
            others = f"The other one ({unlisted_names})" if one else f"The other {n_unlisted} ({unlisted_names})"
            rest = (rest + " " if rest else "") + (f"{others} {'is' if one else 'are'} yellow"
                                                   f"{' too' if n_listed else ''}, but {'it is' if one else 'they are'} in "
                                                   f"no record yet, so the review does not show {'it' if one else 'them'}.")
    if not n_unlisted:
        shown = ("It is listed" if not n_checked else "The rest is listed") + " in the review and the final check"
    elif not n_listed:
        shown = (("It is" if not n_checked else "The rest is") + " in no record yet, so the review and the final check "
                 "do not list it")
    else:
        shown = "Those in a record are listed in the review and the final check; the others are in no record yet"
    return (first + rest).strip(), shown


def _measurements_named(stems: Sequence[str], numbers: Sequence[Any]) -> str:
    """Slice 5f: the measurements a beamtime question covers, named: every file name up to eight; beyond, the file
    numbers as ranges ("files 88-91, 93") when every one has a number, else the first eight and how many more."""
    if len(stems) <= 8:
        return ", ".join(stems)
    nums = sorted({int(x) for x in numbers if isinstance(x, int) and not isinstance(x, bool)})
    if len(nums) == len(stems):
        spans, start = [], nums[0]
        for a, b in zip(nums, nums[1:] + [None]):
            if b != a + 1:
                spans.append(f"{start}-{a}" if a != start else f"{a}")
                start = b
        return "files " + ", ".join(spans)
    return ", ".join(stems[:8]) + f" and {len(stems) - 8} more"


def _cover_by_scale_question(questions: list[dict], scale_q: Mapping) -> None:
    """1.22.0 (fix round of DEC-100, the real-beamtime replay R1): while the beamtime's potential-scale question blocks, a
    group's own question that blocks ONLY for the scale (``required_fields`` is the scale alone), every scale target of
    which the beamtime question asks, is COVERED by it: no longer blocking (``covered_by`` names it; its id, scope and
    targets unchanged; still answerable, e.g. for a group quoted against another scale). Without this, one missing
    fact blocked once per group (65 optional-value questions on a real beamtime)."""
    if not scale_q.get("blocking"):
        return
    qid = scale_q["question_id"]
    asked = {t["id"] for t in scale_q.get("targets") or ()}
    for q in questions:
        if q is scale_q or not q.get("blocking") or q.get("required_fields") != [SCALE_PATH]:
            continue
        mine = dict(_value_paths(q)).get(SCALE_PATH) or [t["id"] for t in q.get("targets") or ()
                                                         if q.get("target_field_path") == SCALE_PATH]
        if not mine or not set(mine) <= asked:
            continue
        q.update(blocking=False, tier=TIER_OPTIONAL, covered_by=qid)
        q["why"] = (f"Not blocking: the record needs only the potential scale from it, and question {qid} asks the scale "
                    "once for the beamtime; answer that one (or this one, for a group quoted against another scale).")
        q["text"] += f" The scale is covered by question {qid}, which asks it once for the beamtime."


def _cover_by_environment_convention(questions: list[dict], env_q: Mapping) -> None:
    """While the environment convention is open, a run's own environment question that it reaches is COVERED by it:
    a question all of whose targets it asks is no longer blocking (``covered_by`` names it; its id unchanged); one that
    also asks other runs keeps those only (``covered_by_convention`` lists the ones it leaves out). An answer of
    ``per_run`` gives every one back, as asked before."""
    pending = set(env_q.get("covers_value_ids") or ())
    qid = env_q["question_id"]
    for q in questions:
        if q is env_q or q.get("kind") not in VALUE_KINDS:
            continue
        mine = {t["id"] for t in q.get("targets") or () if t.get("kind") == "missing_value" and t["id"] in pending}
        if not mine:
            continue
        if all(t.get("kind") == "missing_value" and t["id"] in pending for t in q.get("targets") or ()):
            q.update(blocking=False, tier=TIER_OPTIONAL, covered_by=qid)
            q["why"] = (f"Not blocking: every measurement it asks about was held at a potential, and question {qid} asks "
                        "their environment once for the beamtime; answer that one.")
            q["text"] += f" Covered by question {qid}, which asks these measurements' environment once."
            continue
        q["targets"] = [t for t in q["targets"] if t["id"] not in mine]
        q["per_scope_targets"] = {sc: [i for i in ids if i not in mine] for sc, ids in (q.get("per_scope_targets") or {}).items()
                                  if [i for i in ids if i not in mine]}
        if q.get("fields"):
            q["fields"] = {f: [i for i in ids if i not in mine] for f, ids in q["fields"].items() if [i for i in ids if i not in mine]}
        if isinstance(q.get("applies_to"), dict):
            q["applies_to"]["targets"] = len(q["targets"])
        q["covered_by_convention"] = sorted(mine)
        q["text"] += (f" {len(mine)} of its measurements, held at a potential, are asked once by question {qid}, and "
                      "left out here.")


#: finding 1 (audit of 18 Nov 2026): the id of the beamtime-wide potential-scale question (DEC-91: from its scope,
#: kind, field and partition only; a new id, no existing question changes).
POTENTIAL_SCALE_PARTITION = "stated_potentials"
#: Fewer groups than this stating a potential: each group's own question is the one question.
_SCALE_MIN_GROUPS = 2
_SCALE_EXAMPLES = 5


def _states_a_potential(bundle: Mapping, group: Mapping, run_ids: Sequence[str]) -> list[str]:
    """What says group ``group`` was held at a potential: the potential its grouping basis holds (read from its
    file names or scan headers), else the potential tokens its files' names or headers state (``records``). ``[]``:
    nothing states one (open circuit, dry, a reference), so the beamtime-wide scale question never reaches it."""
    conds = (group.get("basis") or {}).get("conditions") if isinstance(group.get("basis"), Mapping) else None
    conds = conds if isinstance(conds, Mapping) else {}
    said = [(f"{v:g} V" if isinstance(v, (int, float)) and not isinstance(v, bool) else str(v))
            for k in ("potential_magnitude", "scan_header_potential")
            if isinstance(conds.get(k), Mapping) and (v := conds[k].get("value")) is not None]
    if said:
        return said
    from .records import _stated_potentials

    return [str(x.get("literal")) for x in _stated_potentials(bundle, set(run_ids)) if x.get("literal")]


def _scale_suggestion_clause(hints: Sequence[Mapping]) -> str:
    """Slice 5d (finding 11): what the scale question's text says about a suggestion, matching the hints it carries.
    No hint: nothing in the files suggests one. An AI reading (a logbook line, say): it is named, with its file, as a
    suggestion only, never as what the files state."""
    ai = [h for h in hints if h.get("kind") == "ai_suggestion" and h.get("literal") not in (None, "")]
    other = [h for h in hints if h.get("kind") != "ai_suggestion" and h.get("literal") not in (None, "")]
    if not ai and not other:
        return ", so nothing in the files suggests one"
    parts = []
    if ai:
        values = list(dict.fromkeys(str(h["literal"]) for h in ai))
        files = list(dict.fromkeys(str(h.get("source_path")) for h in ai if h.get("source_path")))
        parts.append(f"an AI reading{'s' if len(ai) > 1 else ''} of "
                     + (", ".join(files[:2]) if files else "the files")
                     + f" suggest{'' if len(ai) > 1 else 's'} {' or '.join(values[:3])} (a suggestion to check, not "
                     "file evidence)")
    if other:
        values = list(dict.fromkeys(str(h["literal"]) for h in other))
        parts.append(f"a hint from the files suggests {' or '.join(values[:3])}")
    stated = next((h for h in ai if h.get("strength") == "stated" and h.get("quote")), None)
    # slice 5d (finding 10): a STATED reading is said as one (its quote), and why it is still asked: no reading fills
    # the scale (bundle.reading_never_fills), so the scientist confirms it
    tail = (f"; the reading quotes {str(stated['quote'])[:120]!r}, and no reading fills the scale: confirm it or "
            "correct it" if stated else "")
    return " in a name or header; " + " and ".join(parts) + tail


def potential_scale_question_id() -> str:
    return _qid("experiment", "missing_value", SCALE_PATH, POTENTIAL_SCALE_PARTITION)


def _potential_scale_question(questions: Sequence[Mapping], bundle: Mapping, groups: Sequence[Mapping],
                              group_of: Mapping[str, str], context: Container[str] = ()) -> dict | None:
    """ONE question for the beamtime: "all potential holds here are quoted against which reference scale?".

    Its targets are exactly the potential-scale targets the per-group questions already ask (so an answer here is
    the same decision on the same targets, and each group's question then no longer asks the scale), of the groups
    whose names or files state a potential ONLY: a group that states none (open circuit, dry, a reference) is never
    reached (DEC-90). ``None`` with fewer than :data:`_SCALE_MIN_GROUPS` such groups. Nothing is suggested unless
    the groups' own questions already carry a hint: no file states a scale here, and none is invented; the text says
    which (:func:`_scale_suggestion_clause`, slice 5d finding 11)."""
    run_by_key = {r["run_key"]: r for r in bundle.get("runs") or ()}
    members = {g["group_id"]: [run_by_key[k]["run_id"] for k in g.get("member_run_keys") or ()
                               if k in run_by_key and run_by_key[k]["run_id"] not in context] for g in groups}
    asked: dict[str, list[str]] = {}
    hints: list[dict] = []
    for q in questions:
        scope = str(q.get("scope") or "")
        if not scope.startswith("group:") or q.get("kind") not in VALUE_KINDS or q.get("outside_live_groups"):
            continue
        ids = dict(_value_paths(q)).get(SCALE_PATH)
        if ids:
            asked.setdefault(scope[len("group:"):], []).extend(i for i in ids if i not in asked.get(scope[len("group:"):], ()))
            for h in ((q.get("field_hints") or {}).get(SCALE_PATH) or ())[:1]:
                if len(hints) < _SCALE_EXAMPLES:
                    hints.append({**h, "group_id": scope[len("group:"):]})
    stated = {gid: said for g in groups if (gid := g["group_id"]) in asked
              and (said := _states_a_potential(bundle, g, members.get(gid, ())))}
    # 1.22.0 (fix round): ID STABILITY (DEC-91) now that the scale blocks: the question exists while ANY group it reaches
    # is still asked, counting the groups already answered for the threshold (one group answered must not make the
    # beamtime question vanish and its last group be asked under its own id only)
    scale_runs = {m.get("run_id") for m in bundle.get("missing_values") or () if m.get("target_field_path") == SCALE_PATH}
    reached = {g["group_id"] for g in groups if g["group_id"] not in asked
               and scale_runs & set(members.get(g["group_id"], ()))
               and _states_a_potential(bundle, g, members.get(g["group_id"], ()))}
    if not stated or len(stated) + len(reached) < _SCALE_MIN_GROUPS:
        return None
    qid = potential_scale_question_id()
    stem_of = {r["run_id"]: str(r.get("stem") or "") for r in bundle.get("runs") or ()}
    first = {gid: stem_of.get((members.get(gid) or [None])[0], gid) for gid in stated}
    examples = [f"{first[gid]} ({stated[gid][0]})" for gid in list(stated)[:_SCALE_EXAMPLES]]
    allowed = _eligible_values(SCALE_PATH)
    not_reached = len([g for g in groups if g["group_id"] not in stated])
    targets = [i for gid in stated for i in asked[gid]]
    # 1.22.0 (DEC-100): BLOCKING when a group it reaches holds a potential the record cannot carry without its scale (the
    # composer lists the scale as missing for it, and its own question blocks on it): the same id, now a must-answer
    blocks = sorted({scope[len("group:"):] for q in questions if q.get("blocking")
                     and (scope := str(q.get("scope") or "")).startswith("group:") and scope[len("group:"):] in stated
                     and SCALE_PATH in (q.get("required_fields") or ())})
    return {
        "question_id": qid,
        "partition": POTENTIAL_SCALE_PARTITION,
        "tier": TIER_BLOCKING if blocks else TIER_OPTIONAL,
        "blocking": bool(blocks),
        **({"blocks_groups": len(blocks), "blocks_group_ids": blocks, "required_fields": [SCALE_PATH]} if blocks else {}),
        "why": (("The records cannot be exported without it: their measurements were held at a potential, and a "
                 "potential goes into a record only beside the reference scale it is quoted against, which no file "
                 f"here states (a wrong scale is a scientific error); it blocks {len(blocks)} record group(s).")
                if blocks else
                ("Optional for the schema, needed to say what was measured: a potential goes into a record only beside "
                 "the reference scale it is quoted against, and no file here states one.")),
        "kind": "missing_value",
        "scope": "experiment",
        "target_field_path": SCALE_PATH,
        "beamtime_wide": True,
        "text": (f"All potential holds in this beamtime are quoted against which reference scale? The names or scan "
                 f"headers of {len(stated)} record groups state a potential (e.g. {'; '.join(examples)}), and none "
                 f"states the scale{_scale_suggestion_clause(hints)}, and no record carries its potential until a "
                 f"scientist says it. One answer here reaches those {len(stated)} groups only"
                 + (f": the other {not_reached} (no potential stated: open circuit, dry, a reference) are not reached"
                    if not_reached else "")
                 + ". If some groups were quoted against another scale, answer those with --only group:<group id>, "
                   "or each on its own question."
                 + (f" Allowed values: {', '.join(map(str, allowed))}." if allowed else "")),
        "applies_to": {"groups": len(stated), "runs": sum(len(members.get(g, ())) for g in stated), "targets": len(targets),
                       "groups_not_reached": not_reached},
        "targets": [{"kind": "missing_value", "id": i} for i in targets],
        "per_scope_targets": {f"group:{gid}": list(asked[gid]) for gid in stated},
        "hints": hints,
        "allowed_values": allowed,
        "allowed_decisions": list(VALUELESS_DECISIONS),
        "answer_command": (f"isaac bundle decide <bundle_dir> --question {qid} --decision correct --value "
                           f'<one of its allowed values> --by "<your name>"   # some groups only: add --only group:<group_id>'),
    }


#: r6 I1: the question id of the beamtime-wide start-time question (DEC-91: from its kind and field only).
STATED_UTC_START_QUESTION_ID = _qid("experiment", STATED_UTC_START_KIND, B.XDC_START_PATH)
#: How many groups the beamtime-wide start-time question names as examples (the rest are counted).
_STATED_UTC_EXAMPLES = 3
#: The reading states a value it may still settle a start with (a rejected reading never does).
_STATED_UTC_USABLE_STATES = (B.STATE_CANDIDATE_EXTRACTED, B.STATE_NEEDS_REVIEW, *B.FILL_STATES,
                             B.STATE_SCIENTIST_CONFIRMED)
#: r6 review M1: SPEC writes ``#E`` once, in the file header, when the file is CREATED (the header's ``#D`` is the same
#: instant); each scan writes its own ``#D`` later. A run whose first scan starts more than this long after its file
#: was created is left out: the file-creation instant is too far from the measurement to stand for its start.
MAX_FILE_TO_FIRST_SCAN_S = 600
#: How a SPEC ``#D`` line writes its local clock time (``Fri Apr 11 19:41:57 2025``).
_SPEC_D_FORMAT = "%a %b %d %H:%M:%S %Y"
_SCAN_LOCATOR = re.compile(r"\(scan (\d+)\)")


def file_to_first_scan_gap(conflict: Mapping, source_id: Any) -> float | None:
    """r6 review M1: seconds from the file-level ``#D`` (the file's creation, as ``#E`` states it) to the first scan's
    ``#D``, both read in ``source_id`` (the SPEC file that holds the ``#E`` line), or ``None`` when either is not
    there. Both are times of the same instrument clock, so no time zone is needed to subtract them."""
    from datetime import datetime

    file_t = scan_t = None
    first = None
    for r in conflict.get("readings") or ():
        try:
            t = datetime.strptime(" ".join(str(r.get("value") or "").split()), _SPEC_D_FORMAT)
        except ValueError:
            continue
        for w in r.get("witnesses") or ():
            if w.get("source_id") != source_id:
                continue
            loc = str(w.get("locator") or "")
            m = _SCAN_LOCATOR.search(loc)
            if m:
                if first is None or int(m.group(1)) < first:
                    first, scan_t = int(m.group(1)), t
            elif "#D" in loc:
                file_t = t if file_t is None else min(file_t, t)
    if file_t is None or scan_t is None:
        return None
    return (scan_t - file_t).total_seconds()


def _utc_reading_of(c: Mapping, source_path_of: Mapping[str, Any]) -> dict:
    ev = next((e for e in c.get("evidence") or () if e.get("method") != "ai_interpretation"), None) or {}
    return {"candidate_id": c["candidate_id"], "value": c["value"], "run_id": c.get("run_id"),
            "observed_literal": (c.get("observed_literals") or [None])[0], "locator": ev.get("locator"),
            "source_id": ev.get("source_id"), "relative_path": ev.get("relative_path") or source_path_of.get(ev.get("source_id")),
            "rule_id": next((n.get("rule_id") for n in ev.get("normalization") or () if n.get("rule_id")), None),
            "value_state": c.get("value_state")}


def stated_utc_reading(readings: Sequence[Mapping], runs: Sequence[str],
                       conflict: Mapping | None = None) -> tuple[dict | None, str | None]:
    """r6 I1: ``(the one UTC reading, None)`` that settles a start-time disagreement about ONE run, or ``(None, why
    not)``. ``readings``: the UTC readings the bundle holds for the run (as a conflict question's ``utc_readings``).
    Every usable one must give the SAME instant (r6 review L1), and it must be an instant the run's own file states in
    UTC or as an epoch (:data:`UTC_STATED_RULES`, SPEC ``#E``). A local clock time converted with a zone is never one
    (DEC-87..89). With ``conflict``: the run's first scan must start within :data:`MAX_FILE_TO_FIRST_SCAN_S` of the
    file's creation (:func:`file_to_first_scan_gap`; the reading then carries ``gap_s``)."""
    if len(runs) != 1:
        return None, f"the disagreement spans {len(runs)} runs, so answer it per group"
    held = [u for u in readings if u.get("value_state") in _STATED_UTC_USABLE_STATES]
    stated = [u for u in held if u.get("rule_id") in UTC_STATED_RULES]
    if not held:
        return None, "its files state no UTC instant for this start (no #E line), so give the UTC start yourself"
    values = list(dict.fromkeys(str(u.get("value")) for u in held))
    if len(values) > 1:
        return None, (f"its #E readings disagree ({len(values)} different instants), so say which is the start"
                      if len(stated) == len(held) else
                      f"its files hold {len(values)} different UTC readings for this run, so say which is the start")
    if not stated:
        return None, "its only UTC reading is not an instant a file states in UTC (#E)"
    if conflict is None:
        return stated[0], None
    gap = file_to_first_scan_gap(conflict, stated[0].get("source_id"))
    if gap is None:
        return None, ("its file's #D lines do not show both when the file was created and when the first scan "
                      "started, so say which instant is the start")
    if gap > MAX_FILE_TO_FIRST_SCAN_S or gap < 0:
        return None, (f"its first scan started {gap / 60:.0f} min after the file was created (more than "
                      f"{MAX_FILE_TO_FIRST_SCAN_S // 60} min), so say which instant is the start")
    return {**stated[0], "gap_s": gap}, None


def stated_utc_reach(bundle: Mapping) -> dict[str, dict]:
    """r6 I1: ``{conflict_id: {"group_id", "reading" (or None), "reason" (or None)}}`` for each start-time
    disagreement about the runs of a live record group (any state: the caller keeps the open ones), read from the
    bundle alone: what the beamtime-wide start-time question reaches (:func:`_stated_utc_start_question`) and what the
    records' start-time warning names (``records._start_time_conflict_warnings``). r6 review M2: a group holding more
    than one such disagreement is not reached: each run would keep its own start, and the record takes none."""
    context = B.context_run_ids(bundle)
    run_by_key = {r["run_key"]: r["run_id"] for r in bundle.get("runs") or ()}
    group_of: dict[str, str] = {}
    for g in live_groups(bundle):
        for k in g.get("member_run_keys") or ():
            rid = run_by_key.get(k)
            if rid and rid not in group_of:
                group_of[rid] = g["group_id"]
    source_path_of = {x["source_id"]: x.get("relative_path") for x in bundle.get("sources") or ()}
    start_cands = [c for c in bundle.get("candidates") or () if c.get("target_field_path") == B.XDC_START_PATH]
    starts = {c["candidate_id"] for c in start_cands}
    # only the runs a start-time disagreement names are read (linear: never a value check of every run's start)
    named = {r for cf in bundle.get("conflicts") or () if cf.get("candidate_id") in starts for r in cf.get("run_ids") or ()}
    utc_by_run: dict[str, list[dict]] = {}
    for c in start_cands:
        if (c.get("run_id") in named and c.get("value") is not None
                and B.value_problem(B.XDC_START_PATH, c["value"]) is None):
            utc_by_run.setdefault(c["run_id"], []).append(c)
    out: dict[str, dict] = {}
    per_group: dict[str, list[dict]] = {}
    for cf in bundle.get("conflicts") or ():
        rids = cf.get("run_ids") or ()
        if cf.get("candidate_id") not in starts or not rids or rids[0] not in group_of:
            continue
        runs = [r for r in rids if r not in context]
        if not runs:
            continue
        readings = [_utc_reading_of(c, source_path_of) for r in runs for c in utc_by_run.get(r, ())
                    if c["candidate_id"] != cf.get("candidate_id")]
        reading, why = stated_utc_reading(readings, runs, cf)
        gid = group_of[rids[0]]
        out[cf["conflict_id"]] = {"group_id": gid, "reading": reading, "reason": why}
        per_group.setdefault(gid, []).append({**cf, "run_ids": runs})
    for gid, cfs in per_group.items():
        if len(cfs) < 2:
            continue
        # r7 J1: the RUNS are counted, not the disagreements: one run whose file was started several times holds two
        # (its #E lines disagree, and so do its #D lines)
        runs = {r for cf in cfs for r in cf["run_ids"]}
        restart = next((said for cf in cfs if (said := file_restarts_said(cf))), None)
        if len(runs) > 1:
            why = (f"the group has {len(runs)} runs, each with its own start-time disagreement: say which run's start "
                   "the record takes")
        elif restart:
            why = f"{restart}: say which is the start"
        else:
            why = f"its run has {len(cfs)} start-time disagreements: say which instant is the start"
        for cf in cfs:
            out[cf["conflict_id"]] = {**out[cf["conflict_id"]], "reading": None, "reason": why}
    return out


def file_restarts(cf: Mapping) -> list[tuple[str, str]]:
    """r7 J1: ``[(locator, UTC instant), ...]`` when a start-time disagreement is between the ``#E`` lines of ONE file
    (the file was started again, in another session, and wrote another header), in line order; else ``[]``. Every
    reading must be a UTC instant the field takes (:func:`bundle.value_problem`)."""
    seen: list[tuple[str, str]] = []
    sources = set()
    for r in cf.get("readings") or ():
        if B.value_problem(B.XDC_START_PATH, r.get("value")) is not None:
            return []
        for w in r.get("witnesses") or ():
            loc = str(w.get("locator") or "")
            if "#E" not in loc:
                return []
            sources.add(w.get("source_id"))
            seen.append((loc, str(r.get("value"))))
    if len(seen) < 2 or len(sources) != 1:
        return []
    line = re.compile(r"line (\d+)")
    return sorted(seen, key=lambda x: int(m.group(1)) if (m := line.search(x[0])) else 0)


def file_restarts_said(cf: Mapping) -> str | None:
    """r7 J1: ``"its file was started 2 times (#E at line 2: …; line 152: …)"`` for :func:`file_restarts`, or ``None``.
    r7 review: the STARTS are the distinct #E instants; two #E lines with the same epoch are one start."""
    starts = file_restarts(cf)
    if not starts:
        return None
    by_value: dict[str, list[str]] = {}
    for loc, value in starts:
        by_value.setdefault(value, []).append(loc.replace(" header #E", ""))
    if len(by_value) < 2:
        return None
    return (f"its file was started {len(by_value)} times (#E at "
            + "; ".join(f"{' and '.join(locs)}: {value}" for value, locs in by_value.items()) + ")")


def _stated_utc_start_question(questions: list[dict], bundle: Mapping, group_of: Mapping[str, str],
                               run_by_id: Mapping[str, Mapping], decisions: Mapping) -> dict | None:
    """r6 I1: ONE beamtime-wide decision for the start time: "record the instant each run's own file states it was
    CREATED (#E, UTC) as its start".

    A BL15-2 SPEC file writes, in its header, when it was created: ``#E`` (a Unix epoch) and ``#D`` (the same instant
    as a local clock time with no zone). Each scan then writes its own ``#D``. They disagree, so every group asked its
    own start-time question (~90 per beamtime), each already offering the ``#E`` instant. This question asks it once:
    ``confirm`` records, for every group it reaches, the file-creation instant its own file states (each run keeps its
    own value; :func:`mutations.decide_question`). It says how long after that the first scan started (the largest gap,
    the same clock) and leaves out a run whose gap is above :data:`MAX_FILE_TO_FIRST_SCAN_S`.

    It reaches each live group's per-group start-time question that :func:`stated_utc_reach` settles; it names every
    group with an open start-time question it does not reach, with why. The per-group questions keep their ids and
    stay answerable (``answered_at_once_by`` names this one). Asked only for two or more groups; never for a local
    clock start awaiting a clock zone (those are no conflict, and their readings are not stated in UTC)."""
    reach = stated_utc_reach(bundle)
    reached: list[tuple[dict, dict]] = []
    missed: dict[str, dict] = {}
    no_record: set[str] = set()
    for q in questions:
        if (q.get("kind") != "resolve_conflict" or q.get("target_field_path") != B.XDC_START_PATH
                or not (q.get("affects_record") or q.get("all_groups_cannot_export")) or q.get("covered_by_decisions")
                or q.get("asked_by_question") or not str(q.get("scope") or "").startswith("group:")):
            continue
        r = reach.get(q["targets"][0]["id"])
        if r is None:
            continue
        if r["reading"] is None:
            gid = q["scope"][len("group:"):]
            if q.get("all_groups_cannot_export"):
                # r7 J3: a group that cannot become a record is not asked about (nothing to answer), only counted
                no_record.add(gid)
                continue
            if (d := decisions.get(("conflict", q["targets"][0]["id"]))) is not None and d.get("decision") not in B.NEUTRAL_DECISIONS:
                continue  # answered already: not an open start-time question
            m = missed.setdefault(gid, {"group_id": gid, "question_id": q["question_id"], "question_ids": [],
                                        "conflict_ids": [], "reason": r["reason"]})
            m["question_ids"].append(q["question_id"])
            m["conflict_ids"].append(q["targets"][0]["id"])
        else:
            reached.append((q, r["reading"]))
    not_reached = list(missed.values())
    if len({q["scope"] for q, _ in reached}) < _STATED_UTC_MIN_GROUPS:
        return None
    qid = STATED_UTC_START_QUESTION_ID
    context = B.context_run_ids(bundle)
    runs_of = {cf["conflict_id"]: [r for r in cf.get("run_ids") or () if r not in context] for cf in bundle["conflicts"]}
    # the live groups whose start-time disagreement is answered already (not asked here): each keeps its own answer
    asked_ids = {q["targets"][0]["id"] for q, _ in reached} | {i for x in not_reached for i in x["conflict_ids"]}
    path_of = {c["candidate_id"]: c.get("target_field_path") for c in bundle["candidates"]}
    answered_before = sorted({group_of[r] for cf in bundle["conflicts"]
                              if path_of.get(cf.get("candidate_id")) == B.XDC_START_PATH and cf["conflict_id"] not in asked_ids
                              and (d := decisions.get(("conflict", cf["conflict_id"]))) is not None
                              and d.get("decision") not in B.NEUTRAL_DECISIONS
                              for r in runs_of.get(cf["conflict_id"]) or () if r in group_of})
    targets, per_scope, candidates, runs = [], {}, {}, set()
    answered = 0
    for q, u in reached:
        cid = q["targets"][0]["id"]
        targets.append({"kind": "conflict", "id": cid})
        per_scope.setdefault(q["scope"], []).append(cid)
        candidates[cid] = u["candidate_id"]
        runs.update(runs_of.get(cid) or ())
        q["answered_at_once_by"] = qid
        q["text"] += answered_at_once_sentence(qid)
        if decisions.get(("conflict", cid)) is not None:
            answered += 1
    n_groups = len(per_scope)
    largest_gap = max(float(u.get("gap_s") or 0) for _, u in reached)
    stem_of = {rid: str(r.get("stem") or rid) for rid, r in run_by_id.items()}
    examples = []
    for q, u in reached[:_STATED_UTC_EXAMPLES]:
        rid = (runs_of.get(q["targets"][0]["id"]) or [None])[0]
        examples.append(f"{stem_of.get(rid, rid)}: {u['value']} (from {u.get('observed_literal')!r} at {u.get('locator')})")
    text = (f"One answer for the start time of {n_groups} groups. Each of their SPEC files states, in its header, when "
            "the file was created: as a UTC instant (#E, a Unix epoch converted exactly) and as a local clock time with "
            "no time zone (#D). Each scan then writes its own #D. These disagree, so each group asks its own start-time "
            "question. #E is when the file was created, not when the first scan started: in these runs the first scan "
            f"started at most {largest_gap:.0f} s later (both read on the same clock, so no time zone is needed). A run "
            f"whose first scan started more than {MAX_FILE_TO_FIRST_SCAN_S // 60} min later is left out. Confirm here only "
            "if the scientist chooses the file-creation instant as each record's start time: for each of these groups it "
            "records the #E instant its own file states. Each run keeps its own value. For example: "
            + "; ".join(examples) + (f"; and {len(reached) - len(examples)} more." if len(reached) > len(examples) else ".")
            + f" It reaches {n_groups} group(s) ({len(runs)} run(s)).")
    held = {g for q, _ in reached for g in q.get("cannot_export_groups") or ()}
    # r7 review: when NO group it reaches can become a record, it affects no record (optional, like each of them)
    none_export = bool(held) and len(held) >= n_groups
    if none_export:
        text += (f" None of these {n_groups} groups can become a record as they stand "
                 "(blocking_basis.record_composer.groups_that_cannot_export): nothing to answer unless one is to "
                 "become a record.")
    elif held:
        # r7 J2: how many of them can become a record (the targets are unchanged)
        text += (f" Only {n_groups - len(held)} of these {n_groups} groups can become a record; {len(held)} cannot "
                 "export as they stand (blocking_basis.record_composer.groups_that_cannot_export).")
    if not_reached:
        text += (f" It does not reach {len(not_reached)} group(s) with an open start-time question: "
                 + "; ".join(f"{x['group_id']} ({x['question_id']}): {x['reason']}" for x in not_reached[:5])
                 + (f"; and {len(not_reached) - 5} more (not_reached)" if len(not_reached) > 5 else "")
                 + ". Answer those per group.")
    else:
        text += " Every group with an open start-time question is reached."
    if no_record:
        text += (f" It leaves out {len(no_record)} other group(s) that cannot become a record as they stand: "
                 "nothing to answer for them.")
    if answered:
        text += (f" {answered} of them already hold an answer of their own: confirming here keeps it "
                 "(only an open group is recorded).")
    if answered_before:
        text += (f" {len(answered_before)} other group(s) already hold a start-time answer of their own and keep it "
                 "(answered_before).")
    text += (" Which instant a record's start should be (file creation or first scan) is for the protocol review "
             "(DEC-89). Each per-group question keeps its id and stays answerable: answer one of them to give that "
             "group another value, or add --only group:<id> here for one group.")
    hints = [{"kind": "utc_reading", "literal": u["value"], "candidate_id": u["candidate_id"], "locator": u.get("locator"),
              "source_id": u.get("source_id"), "relative_path": u.get("relative_path"),
              "observed_literal": u.get("observed_literal"), "group_id": q["scope"][len("group:"):]}
             for q, u in reached[:_STATED_UTC_EXAMPLES]]
    return {
        "question_id": qid,
        "partition": None,
        "tier": (TIER_BLOCKING if any(q.get("blocking") for q, _ in reached) else
                 TIER_OPTIONAL if none_export else TIER_CONFLICT),
        "blocking": any(bool(q.get("blocking")) for q, _ in reached),
        "affects_record": not none_export,
        "why": ("Not a record: no group it reaches can become a record as it stands. Nothing to answer unless one is "
                "to become a record." if none_export else
                "One scientist decision for the whole beamtime: a record built from these runs carries the start time "
                "you choose, and each group would otherwise be asked on its own."),
        "kind": STATED_UTC_START_KIND,
        "scope": "experiment",
        "target_field_path": B.XDC_START_PATH,
        "text": text,
        "applies_to": {"groups": n_groups, "runs": len(runs), "targets": len(targets),
                       **({"groups_that_can_export": n_groups - len(held)} if held else {})},
        "targets": targets,
        "per_scope_targets": per_scope,
        "stated_utc_candidates": candidates,
        "answers_at_once": len(reached),
        "largest_file_to_first_scan_s": largest_gap,
        "max_file_to_first_scan_s": MAX_FILE_TO_FIRST_SCAN_S,
        "not_reached": not_reached,
        **({"not_a_record": sorted(no_record)} if no_record else {}),
        **({"answered_before": answered_before} if answered_before else {}),
        "hints": hints,
        "allowed_values": None,
        "allowed_decisions": list(ALLOWED_DECISIONS[STATED_UTC_START_KIND]),
        "answer_command": (f'isaac bundle decide <bundle_dir> --question {qid} --decision confirm --by "<your name>"'
                           "   # one group only: add --only group:<group_id>"),
    }


def answered_at_once_sentence(qid: str) -> str:
    """The sentence a per-group question adds when a beamtime-wide question answers it at once (r6 review L3: the
    Local Imports page, which does not show that question, leaves it off: :func:`without_answered_at_once`)."""
    return f" Or answer every such group at once: question {qid}."


def without_answered_at_once(q: Mapping) -> Mapping:
    """``q`` as a screen that does not show the beamtime-wide question shows it: without :func:`answered_at_once_sentence`."""
    by = q.get("answered_at_once_by")
    if not by:
        return q
    return {**{k: v for k, v in q.items() if k != "answered_at_once_by"},
            "text": str(q.get("text") or "").replace(answered_at_once_sentence(by), "")}


def fold_answered_at_once(questions: Sequence[Mapping], *, scope: str | None, include: bool,
                          starts: bool = True) -> tuple[list, list]:
    """r6 I1: ``(listed, folded)``: with no ``--scope``, a per-group question that a listed beamtime-wide question
    answers at once (``answered_at_once_by``) is counted, not listed — unless ``include`` asks for each one. It keeps
    its id and stays answerable (``decide --question``, ``bundle show question``, ``--scope group:<id>``).

    C1: so is a per-electrode or per-group sample question that a listed sample question asks once
    (``asked_for_sample_by``), with no ``--scope`` or with ``--scope experiment``. ``starts=False`` folds only those
    (the local questions screen lists each per-group start-time question under its beamtime question itself)."""
    if include or (scope and scope != "experiment"):
        return list(questions), []
    listed_ids = {q["question_id"] for q in questions
                  if (starts and q.get("kind") == STATED_UTC_START_KIND and not scope) or q.get("sample_family")}
    folded = [q for q in questions
              if q.get("answered_at_once_by") in listed_ids or q.get("asked_for_sample_by") in listed_ids]
    gone = {q["question_id"] for q in folded}
    return [q for q in questions if q["question_id"] not in gone], folded


def folded_answered_at_once(folded: Sequence[Mapping], flag: str) -> dict:
    """The count and statement of a page that folds per-group questions into a beamtime-wide one, or ``{}``; C1: and
    of the sample questions it folds into one per sample (``asked_once_per_sample``)."""
    if not folded:
        return {}
    out: dict = {}
    starts = [q for q in folded if q.get("answered_at_once_by")]
    if starts:
        by = sorted({str(q.get("answered_at_once_by")) for q in starts})
        out.update({"answered_at_once": len(starts),
                    "answered_at_once_statement": (
                        f"{len(starts)} per-group start-time question(s) are not listed: question {', '.join(by)} answers "
                        f"them all at once (each group keeps the UTC instant its own file states). Each keeps its id and "
                        f"stays answerable; {flag} lists them.")})
    samples = [q for q in folded if q.get("asked_for_sample_by") and not q.get("answered_at_once_by")]
    if samples:
        by = sorted({str(q["asked_for_sample_by"]) for q in samples})
        out.update({"asked_once_per_sample": len(samples),
                    "asked_once_per_sample_statement": (
                        f"{len(samples)} sample question(s) asked once per electrode or per measurement are not listed: "
                        f"{len(by)} question(s) ask each sample once instead (one answer is recorded for every run of "
                        f"the sample). Each keeps its id and stays answerable; {flag} lists them.")})
    return out


def _covered_by_run_decisions(questions: list[dict], covered: Mapping[str, Sequence[str]],
                              beamtime_ids: Container[str] = ()) -> None:
    """M6 (c15c): a run's disagreement whose every run already holds a scientist's decision for its field (a sheet
    ruling, an answer to another question: ``covered``, conflict id -> those decision ids) is settled for the record by
    that decision; the record is composed from it, not from either reading. Unless it still blocks (the composer still
    lacks the field for a group it reaches), it is not a conflict affecting a record: ``affects_record`` false, tier
    optional, ``covered_by_decisions`` naming them, and a plain ``why``, counted apart
    (``conflicts_covered_by_decisions``) and never ``deferred`` (it is not waiting on an answer). Across several runs
    the decisions must give one value. Its id, scope and targets are unchanged. Runs after :func:`_mark_deferred`.

    r4-b M1: a beamtime-wide decision for the field (``beamtime_ids``) reaches every run a live group holds, so it covers
    them too (the record is composed from it); a run's own decision that differs still disagrees with it."""
    for q in questions:
        ids = covered.get(q["targets"][0]["id"]) if q["kind"] == "resolve_conflict" and q["targets"] else None
        if not ids or q["blocking"] or not q.get("affects_record"):
            continue
        runs = q["applies_to"].get("runs") if isinstance(q.get("applies_to"), Mapping) else None
        q.update(tier=TIER_OPTIONAL, affects_record=False, covered_by_decisions=list(ids))
        q.pop("deferred", None)
        said = f"{', '.join(ids[:5])}{'…' if len(ids) > 5 else ''}"
        if all(i in beamtime_ids for i in ids):
            q["why"] = (f"Already decided: the beamtime-wide answer for {q['target_field_path']} ({said}) reaches "
                        f"{'its run' if runs == 1 else 'each of its runs'}, and the record is composed from that answer, "
                        "not from either reading. Nothing to ask: to change the value, change that answer.")
            continue
        q["why"] = (f"Already decided: {'its run holds' if runs == 1 else 'each of its runs holds'} a scientist's decision "
                    f"for {q['target_field_path']} ({said}), and the record "
                    "is composed from that decision, not from either reading. Nothing to ask: to change the value, change "
                    "that decision.")


#: What a local-clock start-time question says when the bundle holds no UTC reading for its run (:func:`_conflict_answer`).
_NO_UTC_HELD = " No UTC reading of this start is held in the bundle: give the UTC start yourself (correct)."


def _fold_into_file_restart(questions: list[dict], bundle: Mapping, decisions: Mapping) -> None:
    """r7 J1: a SPEC file started more than once (in several sessions) writes an ``#E`` line each time. Its run then
    holds TWO start-time disagreements: its ``#E`` lines (UTC instants, :func:`file_restarts`) and its ``#D`` lines
    (local clock times). The ``#E`` question asks it: "this file was started N times (#E at …), which is the start?".
    The ``#D`` question said no UTC reading is held, which is false: it now names the ``#E`` question
    (``asked_by_question``, listed or answered already) and, unless it blocks or a decision covers it, is optional and
    affects no record on its own (answering the ``#E`` question gives the run its start). Ids, scopes and targets are
    unchanged (DEC-91)."""
    cands = {c["candidate_id"]: c for c in bundle.get("candidates") or ()}
    restarts: dict[tuple, tuple[str, str]] = {}  # the run(s) -> (the #E conflict id, what it says)
    for cf in bundle.get("conflicts") or ():
        if (cands.get(cf.get("candidate_id")) or {}).get("target_field_path") == B.XDC_START_PATH:
            if said := file_restarts_said(cf):
                restarts[tuple(sorted(cf.get("run_ids") or ()))] = (cf["conflict_id"], said)
    if not restarts:
        return
    run_ids = {cf["conflict_id"]: tuple(sorted(cf.get("run_ids") or ())) for cf in bundle.get("conflicts") or ()}
    for q in questions:
        if q["kind"] != "resolve_conflict" or not q["targets"] or q.get("target_field_path") != B.XDC_START_PATH:
            continue
        cid = q["targets"][0]["id"]
        hit = restarts.get(run_ids.get(cid, ()))
        if hit is None:
            continue
        restart_id, said = hit
        if restart_id == cid:
            ask = f"{said[0].upper()}{said[1:]}: which is the start? Confirm that one, or give the UTC start yourself (correct)."
            q["text"] = (q["text"].replace("Which reading is right?", ask, 1) if "Which reading is right?" in q["text"]
                         else f"{q['text']} {ask}")
            continue
        if _NO_UTC_HELD not in str(q.get("text") or ""):
            continue
        by = _qid(q["scope"], "resolve_conflict", restart_id)
        answered = (d := decisions.get(("conflict", restart_id))) is not None and d.get("decision") not in B.NEUTRAL_DECISIONS
        q["text"] = q["text"].replace(_NO_UTC_HELD, (
            f" The bundle does hold UTC readings for this run: {said}. Question {by} asks which is the start"
            + (" and is answered already" if answered else ": answer that one") + ", and this question needs no answer "
            "of its own."))
        q["asked_by_question"] = by
        if not q["blocking"] and not q.get("covered_by_decisions"):
            q.update(tier=TIER_OPTIONAL, affects_record=False)
            q.pop("deferred", None)
            q["why"] = (f"Asked by question {by}: the same run's #E lines give its UTC start, and the record takes the "
                        "one answered there. These #D readings name no time zone, so they cannot be recorded.")


def question_counts(questions: Sequence[Mapping], *, fine_grained_v1: int | None = None) -> dict:
    """The counts of a list of consolidated questions (the whole bundle's, or one scope's). The tier-3 ones are
    split so none is counted twice: informational > a conflict its runs' own decisions cover > a conflict no record
    field holds > outside every live group > optional. ``deferred`` overlaps the others: a deferred question is still counted where it is.

    C1: a member of a sample question in the same list (``asked_for_sample_by``) is counted once, as that sample
    question, and the members under ``asked_once_per_sample``."""
    families = {q["question_id"] for q in questions if q.get("sample_family")}
    asked_once = sum(1 for q in questions if q.get("asked_for_sample_by") in families)
    if asked_once:
        questions = [q for q in questions if q.get("asked_for_sample_by") not in families]
    rest = [q for q in questions if q["tier"] == TIER_OPTIONAL and not q.get("informational")]
    covered = [q for q in rest if q.get("covered_by_decisions")]
    rest = [q for q in rest if not q.get("covered_by_decisions")]
    fieldless = [q for q in rest if q["kind"] == "resolve_conflict" and q.get("no_record_field")]
    outside = [q for q in rest if q.get("outside_live_groups") and not q.get("no_record_field")]
    out = {
        "total": len(questions),
        "blocking": sum(q["tier"] == TIER_BLOCKING for q in questions),
        "conflicts_affecting_a_record": sum(q["tier"] == TIER_CONFLICT for q in questions),
        "optional": len(rest) - len(fieldless) - len(outside),
        # questions kept under their ids that no answer can reach the record from (an array path,
        # or a path this build has no write route for): listed, never answerable
        "informational": sum(bool(q.get("informational")) for q in questions),
        # disagreements about something no record field holds: settling one changes no record
        "conflicts_without_a_record_field": len(fieldless),
        # M6 (c15c): disagreements every run of which already holds the scientist's decision for the field: not asked
        "conflicts_covered_by_decisions": len(covered),
        # every target is in a run no live record group holds: no record is built from it
        "outside_live_groups": len(outside),
        # every target's latest decision is `defer` ("I don't know"): still asked, and still counted above
        "deferred": sum(bool(q.get("deferred")) for q in questions),
        # targets a scientist answered with a value the record cannot take, asked again
        "asked_again": sum(len(q.get("asked_again") or ()) for q in questions),
    }
    distinguishing = sum(1 for q in questions if q.get("completeness") and q["tier"] != TIER_BLOCKING)
    if distinguishing:
        # finding 1: questions (already counted above, in their own tier) whose answer puts a condition grouping
        # used to keep two records apart into a record: listed right after the blocking ones
        out["distinguishing"] = distinguishing
    if asked_once:
        out["asked_once_per_sample"] = asked_once
    if fine_grained_v1 is not None:
        out["fine_grained_v1"] = fine_grained_v1
    return out


def scope_counts(payload: Mapping, scope: str | None, reports: Mapping[str, Mapping] | None = None) -> dict:
    """:func:`question_counts` for the questions ``scope`` selects, where ``blocking`` means blocking THERE: in a
    group's scope, a question the composer says blocks only other groups counts as optional (exactly what
    ``filter_questions(..., blocking_only=True)`` leaves out). ``reports`` as :func:`filter_questions`."""
    rows = filter_questions(payload, scope=scope, reports=reports)
    if scope and scope.startswith("group:"):
        gid = scope[len("group:"):]
        rows = [{**q, "blocking": False, "tier": TIER_OPTIONAL}
                if q["blocking"] and "blocks_group_ids" in q and gid not in q["blocks_group_ids"] else q for q in rows]
    return {**question_counts(rows), **({"scope": scope} if scope else {})}


def _groups_keeping_own(bundle: Mapping, q: Mapping, groups: set[str], decision_of: Mapping | None = None) -> int:
    """How many of ``groups`` a beamtime-wide answer to ``q`` would NOT reach, as ``decide`` counts them
    (``mutations.groups_keeping_their_own_answer``): a member run keeps its own value for the field that differs from
    the value the beamtime target gives now (none yet: every group holding a value of its own)."""
    from . import mutations as M

    path = q.get("target_field_path")
    if not path or q.get("kind") == "optional_values" or "[]" in path:
        return 0
    # the decision log is read ONCE per consolidate (``decision_of``), never per question
    options = M._options_for(bundle, path, decision_of)
    found = [v for rid, _tid, v, _a in options if rid is None]
    kept = M.groups_keeping_their_own_answer(bundle, path, found[0] if found else None, options=options)
    return len({k["group_id"] for k in kept} & groups)


def _agree_with_composer(questions: list[dict], bundle: Mapping, group_of: Mapping[str, str],
                         cand_by_id: Mapping[str, Mapping], reports: Mapping[str, Mapping],
                         decision_of: Mapping | None = None, cannot_export: Mapping[str, str] | None = None) -> dict:
    """BLOCKING IS WHAT THE RECORD COMPOSER REQUIRES (records.compose_group, the list ``build-records`` and
    ``validate`` report): a value question blocks exactly when, for at least one LIVE record group it reaches,
    the composer lists one of its fields as missing and only an answer can supply it. So a conditionally
    required field (a reaction's drive and catalysis, a control mode's set-point) blocks only once the composer
    requires it, and a question whose targets are all in runs no live group holds (rejected, merged, split, or
    never grouped) blocks nothing. Ids, scopes and targets are untouched (DEC-91): only ``blocking``, ``tier``
    and ``why`` change, and what was decided is stated in ``blocks_groups`` / ``required_fields``.

    r6 I3: a group that cannot become a record as it stands is blocked by nothing: a question that would block only such
    groups is not blocking, and the returned basis names them once (``groups_that_cannot_export``). r7 J2: ``cannot_export``
    is every live group with a ``cannot_export_reason`` (:func:`cannot_export_reasons`: no processing protocol covers
    its data, no scan, or not a measurement run), ``{group_id: reason}``. A question that reaches some of them says how
    many of the groups it reaches can become a record (``applies_to.groups_that_can_export``). r7 J3: a disagreement
    that reaches only such groups affects no record (optional, ``affects_record`` false)."""
    from .records import RUN_ONLY_PATHS

    held_back_groups = set(cannot_export or ())

    missing = {gid: set(_answer_missing(rep)) for gid, rep in reports.items()}
    because_of = {gid: _required_because(rep) for gid, rep in reports.items()}
    # r5c C6: the composer lists the companion itself now (marked ``asked_with``); an older report does not
    companion_of = {gid: {m["path"] for m in list(rep.get("missing_required") or ()) + _companions_missing(rep)
                          if m.get("asked_with")} for gid, rep in reports.items()}
    filled = {gid: {f["path"] for f in rep.get("filled") or ()} for gid, rep in reports.items()}
    every = set(missing)
    order_of = {gid: i for i, gid in enumerate(missing)}
    run_of = {m["value_id"]: m["run_id"] for m in bundle["missing_values"]}
    conflict_runs = {cf["conflict_id"]: list(cf.get("run_ids") or ()) for cf in bundle["conflicts"]}

    def reached(kind: str, tid: str, path: str) -> set[str]:
        if kind == "conflict":
            rids = conflict_runs.get(tid) or []
            return every if not rids else {group_of[r] for r in rids if r in group_of}
        if kind == "candidate":
            rid = (cand_by_id.get(tid) or {}).get("run_id")
            if rid is None and path in RUN_ONLY_PATHS:
                return set()  # DEC-69: a beamtime fact never fills this run-level field
        elif kind == "missing_value":
            rid = run_of.get(tid)
        else:
            return set()
        if rid is None:
            return every
        return {group_of[rid]} if rid in group_of else set()

    def _at_beamtime(kind: str, tid: str) -> bool:
        """A target about the WHOLE beamtime (as ``mutations._beamtime_level``): no run, or a conflict naming none."""
        if kind == "conflict":
            return not conflict_runs.get(tid)
        if kind == "candidate":
            return tid in cand_by_id and (cand_by_id.get(tid) or {}).get("run_id") is None
        return kind == "missing_value" and tid in run_of and run_of.get(tid) is None

    needed_by: dict[str, set[str]] = {}

    def needs(path: str) -> set[str]:
        """The live groups the composer lists a field as missing for that an answer at ``path`` fills (once per path)."""
        if path not in needed_by:
            needed_by[path] = {g for g, ms in missing.items() if any(_fills(path, m) for m in ms)}
        return needed_by[path]

    changed = 0
    for q in questions:
        if q["kind"] not in VALUE_KINDS or q.get("informational") or q.get("no_record_field"):
            continue
        kinds = {t["id"]: t["kind"] for t in q["targets"]}
        groups_reached: set[str] = set()
        needing: set[str] = set()
        fields: set[str] = set()
        for path, ids in _value_paths(q):
            for tid in ids:
                gs = reached(kinds.get(tid, ""), tid, path)
                groups_reached |= gs
                hit = gs & needs(path)
                if hit:
                    needing |= hit
                    fields.add(path)
        if not groups_reached:
            q["outside_live_groups"] = True
        elif isinstance(q.get("applies_to"), dict) and len(groups_reached) > int(q["applies_to"].get("groups") or 0):
            # c10-m: THE REACH (what `decide` says an answer reaches): a beamtime-level target fills every live group,
            # so a question asked once for the beamtime applies to all of them, never "0 groups"
            q["applies_to"]["groups"] = len(groups_reached)
        if groups_reached and isinstance(q.get("applies_to"), dict) and any(
                _at_beamtime(kinds.get(t["id"], ""), t["id"]) for t in q["targets"]):
            # c10-r: ... except the groups that keep their own, differing answer for it (`decide` says "It reaches N of
            # the beamtime's M record groups"): `groups_reached` is N, beside the total M (absent when N is M)
            apart = _groups_keeping_own(bundle, q, groups_reached, decision_of)
            if apart:
                q["applies_to"]["groups_reached"] = len(groups_reached) - apart
        held_back = needing & held_back_groups
        needing -= held_back_groups
        held_reached = groups_reached & held_back_groups
        if held_reached and isinstance(q.get("applies_to"), dict):
            _say_cannot_export(q, groups_reached, held_reached, cannot_export or {})
        if needing:
            # which groups it blocks (`--scope group:<id> --blocking-only` lists it only for those)
            q["blocks_groups"], q["blocks_group_ids"] = len(needing), sorted(needing, key=lambda g: order_of.get(g, 0))
        if q["blocking"] and not needing:
            changed += 1
            q["blocking"] = False
            q["tier"] = TIER_CONFLICT if q["kind"] == "resolve_conflict" and groups_reached else TIER_OPTIONAL
            path = q["target_field_path"] or ""
            # r6h H2: WHY is read from the groups as composed now: a field they already carry is said first (before:
            # "no group has a confirmed potentiostatic control mode yet" for groups that had one and a set-point),
            # and a set-point's why names the control mode they carry
            modes = _control_modes(path, groups_reached, reports)
            if not groups_reached:
                q["why"] = _OUTSIDE_LIVE_GROUPS
            elif held_back:
                q.setdefault("cannot_export_groups", sorted(held_back))
                q["why"] = (f"Not blocking: the only record group(s) it would block ({', '.join(sorted(held_back)[:3])}"
                            + ("…" if len(held_back) > 3 else "") + ") cannot become a record as they stand ("
                            + _reasons_said(held_back, cannot_export or {}) + "; blocking_basis.record_composer "
                            "names them once).")
            elif all(any(_fills(path, f) or _fills(f, _composer_path(path)) for f in filled[g]) for g in groups_reached):
                q["why"] = (f"Not blocking: every record group this question reaches already has {path} in the record "
                            + ("composed for it now (from an answer or a source). The sources disagree about it: the "
                               "reading the scientist chooses here is what the record carries." if q["kind"] == "resolve_conflict"
                               else "composed for it now (from another answer, e.g. a beamtime-wide one, or a source). Answer "
                               "here only with the same thing: two confirmed values that differ fill nothing.")
                            + _modes_said(modes))
            elif (when := _required_when(path)) and (path not in _MODE_REQUIRING
                                                       or any(m != _MODE_REQUIRING[path] for m in modes)):
                # r6h review LOW 4: groups whose control modes differ: any group without the mode takes this branch
                q["required_when"] = when
                some = path in _MODE_REQUIRING and _MODE_REQUIRING[path] in modes
                q["why"] = (f"Not blocking now: a record requires {path} only once {when}, and "
                            + ("not every" if some else "no") + " record group this question reaches has that yet (what "
                            "`build-records` and `validate` check)." + _modes_said(modes)
                            + " Answer it if you know it; it blocks once that is so.")
            else:
                q["why"] = (f"Not blocking: the record composer (what `build-records` and `validate` check) does not "
                            f"require {path} for any record group this question reaches." + _modes_said(modes))
        elif not q["blocking"] and needing:
            changed += 1
            q["blocking"], q["tier"] = True, TIER_BLOCKING
            q["required_fields"] = sorted(fields)
            because = next((b for g in sorted(needing) for f in sorted(fields) if (b := because_of.get(g, {}).get(f))), None)
            if because and all(f in companion_of.get(g, ()) for g in needing for f in fields):
                # r2-a M2: required only beside a field nobody answered yet (the composer lists that one, not this)
                q["why"] = (f"The record cannot be exported without it: {because}; it blocks {len(needing)} record "
                            "group(s) this question reaches.")
            else:
                q["why"] = (f"The record cannot be exported without it: the record composer (what `build-records` and "
                            f"`validate` check) lists {', '.join(sorted(fields))} as missing for {len(needing)} record "
                            "group(s) this question reaches, and only an answer supplies it"
                            + (f" ({because})" if because else "") + ".")
            if because:
                q["required_because"] = because
    out = {"basis": "records.compose_group: the missing-required list build-records and validate report",
           "live_groups": len(every), "blocking_changed_to_agree": changed}
    for q in questions:
        # r7 J3: a disagreement that reaches only groups that cannot become a record affects no record
        held = q.get("cannot_export_groups")
        if (held and q.get("all_groups_cannot_export") and q["kind"] == "resolve_conflict"
                and q["tier"] == TIER_CONFLICT and not q["blocking"]):
            q.update(tier=TIER_OPTIONAL, affects_record=False)
            q["why"] = ("Not a record: every record group it reaches cannot become a record as it stands ("
                        + _reasons_said(held, cannot_export or {}) + "). Nothing to answer unless such a group is to "
                        "become a record.")
    if held_back_groups:
        by_group = {gid: (cannot_export or {})[gid] for gid in sorted(held_back_groups)}
        # bounded (r7 J2: a beamtime can hold a hundred such groups): the first few, the total and a count per reason
        out["groups_that_cannot_export"] = dict(list(by_group.items())[:_CANNOT_EXPORT_SHOWN])
        if len(by_group) > _CANNOT_EXPORT_SHOWN:
            out["groups_that_cannot_export_total"] = len(by_group)
        out["cannot_export_by_reason"] = dict(sorted(Counter(by_group.values()).items()))
        out["cannot_export_statement"] = (
            f"{len(held_back_groups)} of the {len(every)} live group(s) cannot become a record as they stand ("
            + _reasons_said(held_back_groups, by_group) + "). `bundle list <bundle_dir> groups` gives each its "
            "cannot_export_reason. No question counts as blocking for them; answer theirs only if such a group is to "
            "become a record.")
    return out


#: r7 J2: how many groups that cannot export ``blocking_basis.record_composer.groups_that_cannot_export`` names.
_CANNOT_EXPORT_SHOWN = 20
#: r7 J2: what each ``cannot_export_reason`` means, in a few words (:data:`cli.CANNOT_EXPORT_NOTE` says it in full).
_CANNOT_EXPORT_WORDS = {"no_scans": "none of its runs lists a scan",
                        "processing_not_applicable:no_xas_channel": (
                            "no energy axis or absorption signal was found in its columns; re-processing with the "
                            "channels named (`isaac process --params-file`, channels.*) can make it exportable"),
                        "not_a_measurement_run": "every run is a reference standard, an alignment or a calibration scan",
                        "processing_result_has_no_curve": (
                            "every processing result it has made no curve, so there is nothing to approve; `bundle "
                            "show <bundle_dir> group <id>` says why, and a result with a curve lifts it")}


def _reasons_said(gids: Iterable[str], reasons: Mapping[str, str]) -> str:
    """r7 J2: ``"no_scans for 54, processing_not_applicable:no_xas_channel for 67"``: the groups' cannot_export_reasons,
    counted, the commonest first."""
    count: dict[str, int] = {}
    for gid in gids:
        why = reasons.get(gid) or "cannot_export"
        count[why] = count.get(why, 0) + 1
    return ", ".join(f"{why} for {n}" + (f" ({_CANNOT_EXPORT_WORDS[why]})" if why in _CANNOT_EXPORT_WORDS else "")
                     for why, n in sorted(count.items(), key=lambda x: (-x[1], x[0])))


def _say_cannot_export(q: dict, reached: set[str], held: set[str], reasons: Mapping[str, str]) -> None:
    """r7 J2: a question that reaches groups that cannot become a record says how many of the groups it reaches can
    (``applies_to.groups_that_can_export``), once, in its text. Its targets, scope and id are unchanged (DEC-91)."""
    can = len(reached - held)
    q["applies_to"]["groups_that_can_export"] = can
    q["cannot_export_groups"] = sorted(held)
    if can == 0:
        q["all_groups_cannot_export"] = True
        said = (f" Not a record as it stands: {'its group' if len(reached) == 1 else f'all {len(reached)} groups it reaches'}"
                f" cannot export ({_reasons_said(held, reasons)}).")
    else:
        said = (f" Only {can} of the {len(reached)} groups it reaches can become a record; {len(held)} cannot export as "
                f"they stand ({_reasons_said(held, reasons)}).")
    q["text"] = str(q.get("text") or "") + said


#: r6h H2: the control mode that makes a set-point field required (:data:`_REQUIRED_WHEN`).
_MODE_REQUIRING = {"context.electrochemistry.potential_setpoint_V": "potentiostatic",
                   "context.electrochemistry.current_setpoint_mA_cm2": "galvanostatic"}


def _control_modes(path: str | None, groups: Iterable[str], reports: Mapping[str, Mapping]) -> list[str]:
    """r6h H2: the control modes the record groups ``groups`` carry as composed now (``records.compose_group``'s
    ``control_mode``; ``none confirmed`` for a group with none), for a set-point field only; ``[]`` otherwise."""
    if path not in _MODE_REQUIRING:
        return []
    return sorted({str((reports.get(g) or {}).get("control_mode") or "none confirmed") for g in groups})


def _modes_said(modes: Sequence[str]) -> str:
    return f" The control mode the record group(s) it reaches carry now: {', '.join(modes)}." if modes else ""


#: The experiment decisions that answer (or defer) the counter question, latest first wins.
COUNTER_QUESTION_DECISIONS = ("set_counter_positions", B.NOT_COUNTER_DECISION, "defer")
#: The pattern the grouping step's counter question shows (grouping.counter_question), replaced by real names.
_COUNTER_PLACEHOLDER = "(e.g. XX_02_… vs XX_03_…)"


def _ordinal(n: int) -> str:
    return "last" if n == LAST_POSITION else f"{n}{'th' if 10 <= n % 100 <= 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"


def _position_shown(p: int) -> str:
    """A counter position as the scientist answers it: ``3``, or ``last`` for the last token (never ``-1``)."""
    return "last" if p == LAST_POSITION else str(p)


def _marked_token(stem: str, position: int) -> str | None:
    """``stem`` with its ``position``-th token (1-based, split as grouping splits names: a sign on a number stays
    on it) in [brackets], every separator kept; ``None`` when the name has fewer tokens."""
    from .grouping import _SIGN

    marked = _SIGN.sub("\x00", str(stem))  # same length: the spans hold for the name itself
    spans = [m.span() for m in re.finditer(r"[^_\-\s.]+", marked)]
    if not 1 <= position <= len(spans):
        return None
    a, b = spans[position - 1]
    return f"{stem[:a]}[{stem[a:b]}]{stem[b:]}"


def _marked_tokens(stem: str, positions: Iterable[int]) -> str:
    """``stem`` with each of its ``positions``-th tokens (1-based; :data:`LAST_POSITION` the last) in [brackets]."""
    from .grouping import LAST_POSITION as LAST, _stem_tokens

    n = len(_stem_tokens(stem))
    out = str(stem)
    for p in sorted({n if p == LAST else p for p in positions}):
        out = _marked_token(out, p) or out
    return out


def _counter_examples(bundle: Mapping, positions: Sequence[int], ruled: Container[int] = ()) -> dict[int, dict]:
    """For each asked position: ``differ`` — two names of one merge candidate that differ ONLY there, in a number (what
    the question is asked for; r4-b M2: else two such names of the bundle, else none), the token marked — and ``elsewhere``, one name of the bundle where
    that token is not a number (or ``None``). Real names of this bundle, never a pattern. c16-r M5: the last-token
    example is never one whose last token sits at a position in ``ruled`` (already answered). r3a L1: a candidate of
    SAMPLE groups is the example where there is one (an alignment or reference run's names say little about how the
    samples' names count)."""
    from .grouping import ROLE_SAMPLE, _stem_tokens

    runs_by_key = {r["run_key"]: r for r in bundle.get("runs") or ()}
    groups = {g["group_id"]: g for g in bundle.get("record_groups") or ()}
    groups_of_run = {k: g for g in live_groups(bundle) for k in g.get("member_run_keys") or ()}
    candidates = sorted(bundle.get("merge_candidates") or (), key=lambda mc: not all(
        (groups.get(gid) or {}).get("role") == ROLE_SAMPLE for gid in mc.get("group_ids") or ()))
    out: dict[int, dict] = {}
    if LAST_POSITION in positions:
        # the last token: two names of one merge candidate that differ only there, in a number
        for mc in candidates:
            stems = []
            for gid in mc.get("group_ids") or ():
                keys = (groups.get(gid) or {}).get("member_run_keys") or ()
                stem = (runs_by_key.get(keys[0]) or {}).get("stem") if keys else None
                if stem and stem not in stems:
                    stems.append(stem)
            toks = [_stem_tokens(x) for x in stems[:2]]
            if (len(toks) == 2 and len(toks[0]) == len(toks[1]) > 1 and toks[0][:-1] == toks[1][:-1]
                    and toks[0][-1] != toks[1][-1] and all(t[-1].isdigit() for t in toks) and len(toks[0]) not in ruled):
                out[LAST_POSITION] = {"differ": [_marked_token(x, len(t)) for x, t in zip(stems, toks)], "elsewhere": None}
                break
    def only_there(stems: Sequence[str], p: int) -> list[str] | None:
        # r4-b M2: two names that differ ONLY at position p, in a number there (before: the candidate's first two
        # names, which could differ at another position too: `[01]_13_…` vs `[03]_12_…` asked about the 1st token)
        seen: dict[tuple, str] = {}
        for stem in stems:
            t = _stem_tokens(stem)
            if not 1 <= p <= len(t) or not t[p - 1].isdigit():
                continue
            key = (len(t), tuple(x for i, x in enumerate(t) if i != p - 1))
            other = seen.setdefault(key, stem)
            if other != stem and _stem_tokens(other)[p - 1] != t[p - 1]:
                return [other, stem]
        return None

    for mc in candidates:
        if not any(r.get("code") == "numeric_name_token_differs" for r in mc.get("reasons") or ()):
            continue
        stems = []
        for gid in mc.get("group_ids") or ():
            keys = (groups.get(gid) or {}).get("member_run_keys") or ()
            stem = (runs_by_key.get(keys[0]) or {}).get("stem") if keys else None
            if stem and stem not in stems:
                stems.append(stem)
        for p in positions:
            if p not in out and p != LAST_POSITION and (pair := only_there(stems, p)):
                out[p] = {"differ": [_marked_token(s, p) for s in pair], "elsewhere": None}
    # no merge candidate has such a pair: two names of the bundle that do (never a pair differing elsewhere too)
    every = list(dict.fromkeys(str(r["stem"]) for r in bundle.get("runs") or () if r.get("stem")))
    for p in positions:
        if p not in out and p != LAST_POSITION and (pair := only_there(every, p)):
            out[p] = {"differ": [_marked_token(s, p) for s in pair], "elsewhere": None}
    # r5 B2: still no pair: ONE real name with a number there, the token marked (never the `XX_02_…` pattern, which
    # marks the 2nd token whatever position is asked). A sample group's name first, as above.
    sample_first = [str(runs_by_key[k]["stem"]) for mc in candidates for gid in mc.get("group_ids") or ()
                    for k in ((groups.get(gid) or {}).get("member_run_keys") or ())[:1]
                    if k in runs_by_key and runs_by_key[k].get("stem")]
    sample_first += [str(r["stem"]) for r in bundle.get("runs") or ()
                     if r.get("stem") and (groups_of_run.get(r["run_key"]) or {}).get("role") == ROLE_SAMPLE]
    for p in positions:
        if p in out:
            continue
        for stem in dict.fromkeys([*sample_first, *every]):
            t = _stem_tokens(stem)
            at = len(t) if p == LAST_POSITION else p
            if 1 <= at <= len(t) and t[at - 1].isdigit() and not (p == LAST_POSITION and at in ruled):
                out[p] = {"differ": [], "one": _marked_token(stem, at), "elsewhere": None}
                break
    for p, ex in out.items():
        if p == LAST_POSITION:
            continue  # every name has a last token: there is no "elsewhere" to show
        other = next((r["stem"] for r in bundle.get("runs") or () if r.get("stem") and len(t := _stem_tokens(r["stem"])) >= p
                      and not t[p - 1].isdigit()), None)
        ex["elsewhere"] = _marked_token(other, p) if other else None
    return {p: out[p] for p in positions if p in out}


def _is_clock_zone_deferral(d: Mapping) -> bool:
    """:func:`mutations.is_clock_zone_deferral` (c8-a: a defer of the CLOCK question is not the counter question's)."""
    from .mutations import is_clock_zone_deferral

    return is_clock_zone_deferral(d)


def _clock_zone_deferral(bundle: Mapping) -> dict | None:
    """:func:`mutations.clock_zone_deferral`: the clock question's "I don't know", when it is the latest answer."""
    from .mutations import clock_zone_deferral

    return clock_zone_deferral(bundle)


def counter_deferral(bundle: Mapping) -> dict | None:
    """``{by, decided_utc, decision_id}`` when the LATEST answer to the counter question is ``defer`` ("I don't
    know"), else ``None``. A later set_counter_positions / set_not_counter_positions answer supersedes it. A
    defer moves no position and no group (grouping reads only the two position decisions)."""
    last = None
    for d in bundle.get("scientist_decisions") or ():
        if (isinstance(d, Mapping) and d.get("target") == {"kind": "experiment", "id": "experiment"}
                and d.get("decision") in COUNTER_QUESTION_DECISIONS and not _is_clock_zone_deferral(d)):
            last = d
    if last is None or last.get("decision") != "defer":
        return None
    return {"by": (last.get("decided_by") or {}).get("name"), "decided_utc": last.get("decided_utc"),
            "decision_id": last.get("decision_id")}


def _mark_deferred(questions: list[dict], decisions: Mapping[tuple[str, str], Mapping]) -> None:
    """"I DON'T KNOW" IS VISIBLE: a value question whose every target's latest decision is ``defer`` carries
    ``deferred`` (who, when) — still asked, still counted, sorted after the questions not deferred."""
    for q in questions:
        if q["kind"] not in VALUE_KINDS or not q["targets"]:
            continue
        ds = [decisions.get((t["kind"], t["id"])) for t in q["targets"]]
        if all(d is not None and d.get("decision") == "defer" for d in ds):
            last = max(ds, key=lambda d: (str(d.get("decided_utc") or ""), str(d.get("decision_id") or "")))
            q["deferred"] = {"by": (last.get("decided_by") or {}).get("name"), "decided_utc": last.get("decided_utc"),
                             "decision_id": last.get("decision_id"), "targets": len(ds)}


def _say_the_one_group(questions: list[dict]) -> None:
    """A question built at experiment scope whose every target is in ONE record group says that group.

    A sample field asked per sample reading (partition ``sample=<reading>``) is built at experiment scope, and
    when only one group holds that reading the question was labelled ``scope: experiment`` while applying to one
    group (BL6-2c: 69 ``sample.material.name`` and 69 ``sample.sample_form`` questions). The displayed ``scope``
    is now ``group:<id>``. THE ID IS UNCHANGED (DEC-91): ``_qid`` hashes the scope string the question was built
    at, which stays ``experiment`` and is kept as ``id_scope``; only the label moves."""
    for q in questions:
        pst = q.get("per_scope_targets") or {}
        if q["scope"] == "experiment" and len(pst) == 1:
            (only,) = pst
            if only.startswith("group:"):
                q["id_scope"] = q["scope"]
                q["scope"] = only


#: C1 (audit of 18 Nov 2026, finding 5; other beamtimes, rule 1): the kind tag a sample question's id is hashed with,
#: so it can never be the id of a question built per sample reading or per group
SAMPLE_FAMILY_TAG = "sample_family"
#: the ONLY sample fields asked once for several electrodes or runs of one sample: what the material is, and the form
#: it was in (review of #350, finding 4). A field that can differ from one object to the next (its geometry, the
#: electrode type, an ID, a library entry, a composition, a free-text note) is never grouped
SAMPLE_FAMILY_FIELDS = frozenset({"sample.sample_form", "sample.material.name", "sample.material.formula",
                                  "sample.material.provenance"})


def sample_family_field(path: str) -> bool:
    """Whether a sample question may ask ``path`` once for several electrodes or runs (:data:`SAMPLE_FAMILY_FIELDS`)."""
    return path in SAMPLE_FAMILY_FIELDS


def asked_for_sample_sentence(qid: str) -> str:
    """The sentence a per-electrode or per-group sample question adds when a sample question asks it once."""
    return f" Or answer the whole sample at once: question {qid}."


#: 1.22.0 (fix round, R1b): the fields a beamtime usually shares, asked ONCE for the beamtime when every group's own
#: question carries the same suggestion (or none): the reaction, its catalysis and drive, the control mode. Not the
#: cell: a cell named in a beamtime-wide or passing sentence is asked group by group on purpose (r5b, c6a).
ASK_ONCE_FIELDS = frozenset({"context.electrochemistry.reaction", "context.reaction.name", "context.reaction.catalysis",
                             "context.reaction.drive", B.CONTROL_MODE_PATH})
#: The partition key of a beamtime family question (``sample_family=beamtime``): one per field and kind.
BEAMTIME_FAMILY_KEY = "beamtime"


def asked_for_beamtime_sentence(qid: str) -> str:
    """The sentence a per-group question adds when a beamtime question asks it once (1.22.0)."""
    return f" Or answer it once for the whole beamtime: question {qid}."


def _suggestion_of(q: Mapping, cand_of: Mapping[str, Mapping]) -> tuple[bool, Any]:
    """``(one, value)``: whether ONE suggestion holds across the question's targets, and it (``None``: none at all). A
    confirm question's suggestion is its candidates' value; a missing value's is its single suggested value, if any."""
    if q.get("kind") == "confirm_value":
        values = {json.dumps((cand_of.get(t["id"]) or {}).get("value"), sort_keys=True) for t in q.get("targets") or ()
                  if t.get("kind") == "candidate"}
        if len(values) != 1:
            return False, None
        return True, json.loads(next(iter(values)))
    sug = q.get("suggested")
    value = sug.get("value") if isinstance(sug, Mapping) else sug
    return True, value


def _beamtime_family_questions(questions: list[dict], bundle: Mapping) -> list[dict]:
    """1.22.0 (fix round of DEC-100, R1b): ONE question for the beamtime per :data:`ASK_ONCE_FIELDS` field and kind, when
    two or more record groups are asked it on their own question with the SAME suggestion (the same value their files
    give, or none). Built on the sample-question pattern (:func:`_sample_family_questions`): its own id (hashed from the
    field and the kind, never from an answer), ``sample_family`` naming its members, each member keeping its id, scope
    and targets and staying answerable (``asked_for_sample_by`` names this question, so it is counted once). Its answer
    records the same decision on every member's targets (``decide --question``), each run keeping it as its own; a group
    whose question carries ANOTHER suggestion is not a member and is listed under ``exceptions``, asked on its own."""
    cand_of = {c["candidate_id"]: c for c in bundle.get("candidates") or ()}
    by_key: dict[tuple[str, str], list[tuple[dict, Any]]] = {}
    for q in questions:
        path, kind = q.get("target_field_path"), q.get("kind")
        if (path not in ASK_ONCE_FIELDS or kind not in ("missing_value", "confirm_value")
                or not str(q.get("scope") or "").startswith("group:") or not q.get("targets")
                or q.get("asked_for_sample_by") or q.get("sample_family")):
            continue
        if any(q.get(flag) for flag in ("informational", "outside_live_groups", "covered_by_decisions",
                                        "asked_by_question", "answered_at_once_by", "asked_again")):
            continue
        if any((((cand_of.get(t["id"]) or {}).get("state_basis") or {}).get("not_proposable_reason") in B.HELD_REASONS)
               for t in q["targets"] if t.get("kind") == "candidate"):
            continue  # a beamtime-wide or passing statement held for review: asked group by group on purpose (DEC-69)
        one, value = _suggestion_of(q, cand_of)
        if one:
            by_key.setdefault((path, kind), []).append((q, value))
    out: list[dict] = []
    for (path, kind), rows in sorted(by_key.items()):
        values = Counter(json.dumps(v, sort_keys=True, default=str) for _, v in rows)
        common, n = values.most_common(1)[0]
        members = sorted((q for q, v in rows if json.dumps(v, sort_keys=True, default=str) == common),
                         key=lambda q: q["question_id"])
        if n < 2:
            continue
        value = json.loads(common)
        apart = sorted((q for q, v in rows if json.dumps(v, sort_keys=True, default=str) != common),
                       key=lambda q: q["question_id"])
        qid = _qid("experiment", SAMPLE_FAMILY_TAG, kind, path, BEAMTIME_FAMILY_KEY)
        targets: list[dict] = []
        per_scope: dict[str, list[str]] = {}
        for m in members:
            targets += [t for t in m["targets"] if t not in targets]
            for sc, ids in (m.get("per_scope_targets") or {}).items():
                per_scope.setdefault(sc, []).extend(i for i in ids if i not in per_scope.get(sc, ()))
        gids = [sc[len("group:"):] for sc in per_scope if sc.startswith("group:")]
        runs = sum(int((m.get("applies_to") or {}).get("runs") or 0) for m in members)
        blocking = [m for m in members if m.get("blocking")]
        hints: list[dict] = []
        seen: set = set()
        for m in members:
            for h in m.get("hints") or ():
                hkey = (h.get("kind"), str(h.get("literal")), h.get("source_id"), h.get("locator"))
                if hkey not in seen and h.get("kind") != "related_reading":
                    seen.add(hkey)
                    hints.append(h)
        own = ", ".join(m["question_id"] for m in members[:5]) + (", …" if len(members) > 5 else "")
        said = f" The files of every one of them give {_quoted(str(value))}." if value is not None else ""
        text = (f"What is the {_label(path)} ({path}) of this beamtime's measurements? It is asked for {len(gids)} record "
                f"group(s) ({runs} run(s)) with the same suggestion.{said} One answer applies to each of them, each run "
                f"keeping it as its own value. If one differs, answer it on its own question ({own}) or add --only "
                "group:<group_id>: an answer given that way is kept, and this question never changes it."
                + (f" Asked on their own, because their files suggest something else: {len(apart)} group question(s) ("
                   + ", ".join(a["question_id"] for a in apart[:5]) + ("…" if len(apart) > 5 else "") + ")."
                   if apart else ""))
        confirm = kind == "confirm_value" and value is not None
        fam: dict[str, Any] = {
            "question_id": qid,
            "tier": min(m["tier"] for m in members),
            "blocking": bool(blocking),
            "why": (blocking or members)[0].get("why"),
            "kind": kind,
            "scope": "experiment",
            "partition": f"{SAMPLE_FAMILY_TAG}={BEAMTIME_FAMILY_KEY}",
            "target_field_path": path,
            "beamtime_wide": True,
            "text": text,
            "applies_to": {"groups": len(gids), "runs": runs, "targets": len(targets), "runs_outside_live_groups": 0},
            "targets": targets,
            "per_scope_targets": per_scope,
            "hints": hints[:_HINTS_PER_QUESTION],
            "allowed_values": members[0].get("allowed_values"),
            "allowed_decisions": list(members[0].get("allowed_decisions") or ALLOWED_DECISIONS.get(kind, ())),
            "answers_differ": False,
            "answer_command": ((f'isaac bundle decide <bundle_dir> --question {qid} --decision confirm --by "<your name>"'
                                "   # the value the files give; another: --decision correct --value <value>")
                               if confirm else
                               (f'isaac bundle decide <bundle_dir> --question {qid} --decision correct --value <value> '
                                '--by "<your name>"   # one group differs: add --only group:<group_id>')),
            "sample_family": {"sample": "the whole beamtime", "basis": BEAMTIME_FAMILY_KEY, "numbers": [],
                              "numbers_name_electrodes": False, "objects": None,
                              "named": f"every record group of the beamtime asked it ({len(gids)})",
                              "member_questions": [m["question_id"] for m in members]},
            "asked_once_for_beamtime": {"suggested": value, "groups": len(gids),
                                        "exceptions": [{"question_id": a["question_id"],
                                                        "scope": a.get("scope")} for a in apart]},
            "answers_at_once": len(members),
        }
        if kind == "confirm_value":
            fam.update(no_value=value is None, targets_without_a_value=len(targets) if value is None else 0,
                       targets_with_an_unfit_value=0, confirmable_scopes=[] if value is None else sorted(per_scope))
        ids = [g for m in blocking for g in m.get("blocks_group_ids") or ()]
        if blocking:
            fam["blocks_group_ids"] = list(dict.fromkeys(ids))
            fam["blocks_groups"] = len(fam["blocks_group_ids"])
        for m in members:
            m["asked_for_sample_by"] = qid
            m["text"] += asked_for_beamtime_sentence(qid)
        out.append(fam)
    return out


def _group_sample_identity(group: Mapping) -> str | None:
    """A record group's sample as the grouping recorded it, WITHOUT its electrode or specimen number: the canonical
    sample reading (``sample_name`` plus any other sample part, e.g. a loading), or ``None`` when the group states no
    sample name or a conflicting part. The number names the object measured, not the material (as the question
    site's sample identity, ``question_site._group_identity``)."""
    from .grouping import SAMPLE_NUMBER_KEY

    sample = (group.get("basis") or {}).get("sample")
    if not isinstance(sample, Mapping) or not sample:
        return None
    parts: dict[str, Any] = {}
    for key, part in sample.items():
        if key == SAMPLE_NUMBER_KEY:
            continue
        if isinstance(part, Mapping):
            if part.get("kind") == "conflicting":
                return None
            part = part.get("value")
        parts[key] = part
    name = parts.get("sample_name")
    if name in (None, "") or isinstance(name, (list, dict)):
        return None
    return json.dumps(parts, sort_keys=True, default=str)


def _asks_for_a_value(q: Mapping) -> bool:
    """A value question about one sample field that takes ONE answer for all its targets (a missing value, or a
    confirm question none of whose targets carries a value), with nothing that keeps it apart."""
    path, kind = q.get("target_field_path"), q.get("kind")
    if kind not in ("missing_value", "confirm_value") or not isinstance(path, str) or not sample_family_field(path):
        return False
    if "[]" in path or not q.get("targets"):
        return False
    # (``answers_differ`` is not a reason: it says answers to OTHER samples differ, which a sample question expects)
    # ID STABILITY (DEC-91): nothing that an answer or a processing result can change keeps a member out. A member
    # whose groups cannot export as they stand (``all_groups_cannot_export``), or whose answer the record could not
    # take (``asked_again``), stays a member, so the sample question keeps its id and its targets
    if any(q.get(flag) for flag in ("informational", "outside_live_groups", "covered_by_decisions",
                                    "asked_by_question", "answered_at_once_by")):
        return False
    if "correct" not in (q.get("allowed_decisions") or ALLOWED_DECISIONS.get(kind, ())):
        return False
    if kind == "confirm_value":
        total = len(q["targets"])
        return bool(q.get("no_value")) or int(q.get("targets_without_a_value") or 0) >= total
    return True


def _sample_family_field_answered(bundle: Mapping, group_of: Mapping[str, str]) -> bool:
    """Whether a scientist answered a value that a member of a sample question could have asked (so the open
    questions alone no longer show every member a sample question was built from): a :data:`SAMPLE_FAMILY_FIELDS`
    value of a run in a live group whose sample another live group shares, or whose sample the grouping does not
    state (the file-name token basis). A beamtime-wide value (no run), or one of a sample measured in ONE group,
    is never a member's, so it needs no second look."""
    answered = [o for o in (*(bundle.get("candidates") or ()), *(bundle.get("missing_values") or ()))
                if o.get("target_field_path") in SAMPLE_FAMILY_FIELDS and o.get("run_id") in group_of
                and o.get("value_state") in (B.STATE_SCIENTIST_CONFIRMED, B.STATE_REJECTED, *B.FILL_STATES)]
    if not answered:
        return False
    identity = {g["group_id"]: _group_sample_identity(g) for g in live_groups(bundle)}
    shared = Counter(identity.values())
    return any((key := identity.get(group_of[o["run_id"]])) is None or shared[key] > 1 for o in answered)


def _sample_family_questions(questions: list[dict], bundle: Mapping,
                             sample_written_of_group: Mapping[str, Sequence[tuple]], *,
                             universe: Mapping[str, Mapping] | None = None) -> list[dict]:
    """C1: ONE question per sample for a sample field asked once per electrode or once per run.

    A sample field (the form, the material's name) was asked once per sample READING, and the reading holds the
    electrode or specimen number (``JK2`` no. 02, 03, 04: three questions for one fact), or once per record group
    (every run's own ``JK3``: eight questions batched with ``--same-reading``). The questions of one field that ask
    for a value about groups of ONE sample (:func:`_group_sample_identity`: the grouping's sample reading without
    the number; or, where the files state no sample name, the same shared sample tokens of the file names,
    ``shared_sample_tokens``) become one question with its own id. Answered, it records the value on every target
    of every run of the sample, each run's own (``decide --question``, as any question asked for several groups).

    ID STABILITY (DEC-91): no existing question changes its id, scope, kind or targets. Each member keeps its id,
    stays answerable (``decide --question <member>``; an answer the site recorded under it imports as before) and
    carries ``asked_for_sample_by`` naming the sample question, which lists it instead (:func:`fold_answered_at_once`).
    The sample question's id is hashed from the field, the kind and the sample (read from the grouping, never from
    an answer), so it stays the same while its members are answered one by one. Never across two samples, two
    loadings or two fields; a question that names a group whose sample is not stated is never a member. Answers
    already given to ANOTHER sample (``answers_differ``) keep no question out: one answer per sample is what this
    asks.

    WHICH sample questions exist is read with the answered members back in: ``universe`` (the sample questions of
    ``consolidate(include_answered=True)``, by id; ``None`` when no sample-field value is answered, so the open
    questions are every member). A sample question exists here only if it exists there, and lists only members it
    has there: so one answered for some of its members keeps its id while one member is still open, and an answer
    never makes a new sample question appear (or a member move to one)."""
    from .grouping import SAMPLE_NUMBER_KEY

    groups = {g["group_id"]: g for g in live_groups(bundle)}
    identity = {gid: _group_sample_identity(g) for gid, g in groups.items()}
    families: dict[tuple[str, str, str], list[dict]] = {}
    if universe is not None:
        # the members are the ones each sample question has with the answered members back in, by id: what keeps a
        # member in (its field, kind and sample; for the ``tokens`` basis the shared file-name tokens, which an open
        # member alone may no longer show once the others are answered) is read there, never from what is still open
        family_of: dict[str, tuple[str, str, str]] = {}
        for fq in universe.values():
            fkey = (fq["target_field_path"], fq["kind"], str(fq["partition"])[len(SAMPLE_FAMILY_TAG) + 1:])
            for mid in (*fq["sample_family"]["member_questions"], *fq["sample_family"].get("kept_apart", ())):
                family_of[mid] = fkey
        for q in questions:
            if q["question_id"] in family_of and not q.get("sample_family"):
                families.setdefault(family_of[q["question_id"]], []).append(q)
    for q in questions if universe is None else ():
        if not _asks_for_a_value(q):
            continue
        gids = {s[len("group:"):] for s in q.get("per_scope_targets") or () if s.startswith("group:")}
        if not gids or not gids <= set(groups):
            continue
        keys = {identity[g] for g in gids}
        if len(keys) == 1 and None not in keys:
            key = "sample=" + next(iter(keys))
        elif keys == {None} and q.get("shared_sample_tokens") and q.get("same_reading_group"):
            key = "tokens=" + json.dumps([str(t).casefold() for t in q["shared_sample_tokens"]])
        else:
            continue
        families.setdefault((q["target_field_path"], q["kind"], key), []).append(q)
    out: list[dict] = []
    for (path, kind, key), members in families.items():
        qid = _qid("experiment", SAMPLE_FAMILY_TAG, kind, path, key)
        if universe is None and len(members) < 2:
            continue
        # a member whose earlier answer the record can no longer take (``asked_again``) stays a member (the sample
        # question's id and existence need it: DEC-91) but is KEPT APART: listed on its own with why, and none of its
        # targets is the sample question's, so answering the sample question never records over that electrode's
        # own question (review of 08fcd124, finding 1)
        apart = sorted((m for m in members if m.get("asked_again")), key=lambda m: m["question_id"])
        members = [m for m in members if not m.get("asked_again")]
        if not members:
            continue
        members.sort(key=lambda m: m["question_id"])
        targets: list[dict] = []
        per_scope: dict[str, list[str]] = {}
        for m in members:
            for t in m["targets"]:
                if t not in targets:
                    targets.append(t)
            for sc, ids in (m.get("per_scope_targets") or {}).items():
                per_scope.setdefault(sc, []).extend(i for i in ids if i not in per_scope.get(sc, ()))
        gids = [sc[len("group:"):] for sc in per_scope if sc.startswith("group:")]
        runs = sum(int((m.get("applies_to") or {}).get("runs") or 0) for m in members)
        # the sample as the FILES write it (the key above is lowercased); the electrode or specimen number, when the
        # files state one: a settled number (``SAMPLE_NUMBER_KEY``) or a file-name number nobody said is one yet
        # (``sample_number_words``: a third item). No other part of the reading is a number (finding 5)
        spelled: dict[str, list[str]] = {"sample_name": [], "loading_or_thickness": []}
        numbers: list[str] = []
        settled = True
        for g in gids:
            for entry in sample_written_of_group.get(g) or ():
                if len(entry) == 2 and entry[0] in spelled:
                    if entry[1] not in spelled[entry[0]]:
                        spelled[entry[0]].append(entry[1])
                elif (len(entry) == 2 and entry[0] == SAMPLE_NUMBER_KEY) or len(entry) == 3:
                    settled = settled and len(entry) == 2
                    if entry[1] not in numbers:
                        numbers.append(entry[1])
        names = spelled["sample_name"] + spelled["loading_or_thickness"]  # the name first ("IrTiO2, 2nm")
        numbers.sort()
        if universe is not None:
            said = universe[qid]["sample_family"]["sample"]
        elif key.startswith("tokens="):
            said = " ".join(str(t) for t in members[0]["shared_sample_tokens"])
        else:
            said = ", ".join(names) if names else json.loads(key[len("sample="):]).get("sample_name")
        blocking = [m for m in members if m.get("blocking")]
        hints: list[dict] = []
        seen: set = set()
        for m in members:
            for h in m.get("hints") or ():
                hkey = (h.get("kind"), str(h.get("literal")), h.get("source_id"), h.get("locator"))
                if hkey not in seen and h.get("kind") != "related_reading":
                    seen.add(hkey)
                    hints.append(h)
        ai = list(dict.fromkeys(str(h["literal"]) for h in hints if h.get("kind") == "ai_suggestion"))
        # WHAT one answer reaches, named (finding 4): the electrodes by their numbers ("the JK2 electrodes (no. 02, 03,
        # 04)", several things: ``objects``), the file-name numbers nobody said are electrodes, or the sample itself
        shown_numbers = ", ".join(numbers[:8]) + (", …" if len(numbers) > 8 else "")
        objects = f"the {said} electrodes (no. {shown_numbers})" if len(numbers) > 1 and settled else None
        if objects:
            named = subject = objects
        elif len(numbers) > 1:
            named = f"sample {said} (file-name numbers {shown_numbers})"
            subject = f"sample {said} (file-name numbers {shown_numbers}; whether they name electrodes is not yet said)"
        else:
            named = subject = f"sample {said}"
        own = ", ".join(m["question_id"] for m in members[:5]) + (", …" if len(members) > 5 else "")
        text = (f"What is the {_label(path)} ({path}) of {subject}? "
                + ("No source in this import states it. " if kind == "missing_value" else
                   "The files hold text for it (see the hints) but no value this build can carry. ")
                + f"One answer applies to each of {'them' if len(numbers) > 1 else 'its measurements'} ({len(gids)} "
                f"group(s), {runs} run(s)), each run keeping it as its own value. If one of them differs, answer that one on its own question (" + own + "; `bundle "
                "questions --each-group` lists them) or add --only group:<group_id>: an answer given that way is kept, "
                "and this question never changes it.")
        if kind == "missing_value" and members[0].get("allowed_values"):
            text += (" If none of the allowed values fits, never pick the nearest one: if the scientist keeps "
                     "their own word, keep it as a vocabulary request (--value \"<their exact word>\" --as-said; "
                     "it records no decision); use --decision defer only if they do not know.")
        if ai:
            text += (" An AI reading of the files suggests " + " or ".join(_quoted(a) for a in ai[:3])
                     + " (not file evidence: it needs your confirmation; see the hints).")
        # slice 5d (review I4, I5): the readings shown apart from the suggestions are said here too
        text += _contradiction_sentence([h for h in hints if h.get("kind") in _APART_KINDS])
        fam: dict[str, Any] = {
            "question_id": qid,
            "tier": min(m["tier"] for m in members),
            "blocking": bool(blocking),
            "why": (blocking or members)[0].get("why"),
            "kind": kind,
            "scope": "experiment",
            "partition": f"{SAMPLE_FAMILY_TAG}={key}",
            "target_field_path": path,
            "text": text,
            "applies_to": {"groups": len(gids), "runs": runs, "targets": len(targets), "runs_outside_live_groups": 0},
            "targets": targets,
            "per_scope_targets": per_scope,
            "hints": hints[:_HINTS_PER_QUESTION],
            "allowed_values": members[0].get("allowed_values"),
            "allowed_decisions": list(members[0].get("allowed_decisions") or ALLOWED_DECISIONS.get(kind, ())),
            "answers_differ": False,
            "answer_command": (f'isaac bundle decide <bundle_dir> --question {qid} --decision correct --value <value> '
                               '--by "<your name>"   # one group differs: add --only group:<group_id>'),
            "sample_family": {"sample": said, "basis": key.split("=", 1)[0], "numbers": numbers,
                              "numbers_name_electrodes": bool(numbers) and settled, "objects": objects,
                              "named": named,
                              "member_questions": [m["question_id"] for m in members],
                              **({"kept_apart": [m["question_id"] for m in apart]} if apart else {})},
            "answers_at_once": len(members),
        }
        for k in ("deprecated_values", "lands_in_record"):
            if k in members[0]:
                fam[k] = members[0][k]
        if kind == "confirm_value":
            fam.update(no_value=True, targets_without_a_value=len(targets), targets_with_an_unfit_value=0,
                       confirmable_scopes=[])
        ids = [g for m in blocking for g in m.get("blocks_group_ids") or ()]
        if blocking:
            fam["blocks_group_ids"] = list(dict.fromkeys(ids))
            fam["blocks_groups"] = len(fam["blocks_group_ids"])
        held = list(dict.fromkeys(g for m in members for g in m.get("cannot_export_groups") or ()))
        if held:
            fam["cannot_export_groups"] = held
            fam["applies_to"]["groups_that_can_export"] = len(gids) - len(held)
        if held and all(m.get("all_groups_cannot_export") for m in members):
            # (C3: then no answer to it reaches a record as the bundle stands, as for each of its members)
            fam["all_groups_cannot_export"] = True
        if all(m.get("deferred") for m in members):
            fam["deferred"] = {**members[0]["deferred"], "targets": len(targets)}
        for m in members:
            m["asked_for_sample_by"] = qid
            m["text"] += asked_for_sample_sentence(qid)
        out.append(fam)
    return out


def live_groups(bundle: Mapping) -> list[Mapping]:
    """The record groups that can still become records: not rejected, and not replaced by a split
    or a merge. Questions, and the nearest group to export, are only ever about these."""
    return [g for g in bundle.get("record_groups") or () if g.get("status") not in ("rejected", "split", "merged")]


def _own_literal_hints(path_of: Mapping[str, str | None], cands: Sequence[Mapping]) -> list[dict]:
    """The literal text each of a question's OWN candidates holds, with the file and locator it was
    read at (deduplicated by statement). What the files say — a hint, never an answer.
    ``path_of``: ``source_id -> relative_path``."""
    out: list[dict] = []
    seen: set = set()
    for c in cands:
        if not c.get("observed_literals"):
            continue
        ev = next((e for e in c.get("evidence") or () if e.get("method") != "ai_interpretation"), None) or {}
        key = (c["observed_literals"][0], ev.get("source_id"), ev.get("locator"))
        if key in seen:
            continue
        seen.add(key)
        out.append({"kind": "file_literal", "candidate_id": c["candidate_id"], "literal": c["observed_literals"][0],
                    "locator": ev.get("locator"), "source_id": ev.get("source_id"),
                    "relative_path": ev.get("relative_path") or path_of.get(ev.get("source_id")),
                    "carries_value": c.get("value") is not None,
                    "note": "The text the file holds for this field, as written. A hint about what to answer, never the answer."})
        if len(out) >= _HINTS_PER_QUESTION:
            break
    return out


def _asked_again_text(again: Sequence[Mapping], allowed_by_path: Mapping[str, list | None]) -> str:
    """The sentence that says why answered targets are asked again, or ``""``: each distinct answer
    once, with how many targets hold it and the reason it cannot go into the record."""
    if not again:
        return ""
    by_answer: dict[tuple, list[Mapping]] = {}
    for a in again:
        by_answer.setdefault((json.dumps(a["answered"], sort_keys=True, default=str), a.get("field"), a.get("reason")), []).append(a)
    parts = []
    for (_, field, reason), items in list(by_answer.items())[:3]:
        parts.append(f"{items[0]['answered']!r}" + (f" for {field}" if field else "")
                     + f" ({len(items)} target(s): {', '.join(a['target']['id'] for a in items[:3])}{'…' if len(items) > 3 else ''})"
                     + f": {reason or 'not eligible for the record'}")
    fields = {a.get("field") for a in again}
    allowed = [f"{p}: {', '.join(map(str, v))}" for p, v in allowed_by_path.items()
               if v and (len(allowed_by_path) == 1 or p in fields)]
    return (f" ASKED AGAIN: {len(again)} answer(s) already given here cannot go into the record — "
            + "; ".join(parts) + (f"; and {len(by_answer) - 3} other answer(s)" if len(by_answer) > 3 else "")
            + (f". Allowed values ({'; '.join(allowed)})" if allowed else "")
            + ". Answer again with a value the record can take.")


def _first_witness(reading: Mapping) -> Mapping:
    return (reading.get("witnesses") or [{}])[0] or {}


def _macro_reading_note(bundle: Mapping, targets: Sequence[Mapping], scope_of_run) -> str:
    """r5f M7: the macro's reading, in the question of the candidate it disagrees with: while a
    ``macro_setpoint_disagrees`` conflict on one of ``targets`` is open, the question says what the macro states and
    names the question that settles it (confirming the candidate does not)."""
    ids = {t["id"] for t in targets if t.get("kind") == "candidate"}
    notes = []
    for cf in bundle["conflicts"]:
        if (cf.get("kind") == B.MACRO_SETPOINT_CONFLICT_KIND and cf.get("candidate_id") in ids
                and cf["value_state"] in (B.STATE_CONFLICTING, B.STATE_NEEDS_REVIEW) and cf.get("run_ids")):
            file_reading, macro_reading = cf["readings"][0], cf["readings"][1]
            where = macro_reading["witnesses"][0].get("relative_path")
            qid = _qid(scope_of_run(cf["run_ids"][0]), "resolve_conflict", cf["conflict_id"])
            notes.append(f" The macro {where} states {macro_reading['value']} V for this measurement; the file name states "
                         f"{file_reading['value']} V. Confirming the value here does not settle that: answer {qid}.")
    return "".join(notes)


def _conflict_answer(qid: str, cf: Mapping, path: str | None, enum: list | None, writable: frozenset[str],
                     related: Mapping[str, Sequence[Mapping]], source_path_of: Mapping[str, Any], numeric: bool) -> dict:
    """What a conflict question asks, the hints it shows and the answer it offers: ``{"text", "hints", "fields",
    "command"}``.

    WHICH READINGS THE FIELD TAKES. ``decide`` refuses a reading its field refuses (``bundle.value_problem``: a
    ``*_utc`` field takes only a zoned instant, a closed field only its allowed values), so a conflict none of
    whose readings fits — ``#D`` local clock times with no zone, a macro name or a Python helper line read as a
    technique — cannot be answered with ``confirm --value <one reading>``. It says so, and offers ``correct``. For a
    ``*_utc`` field it shows the UTC instants the bundle ALREADY holds for the same run(s) (another statement in
    the files, e.g. a ``#E`` epoch line), each with its source: hints, never the answer — the command stays a
    template. A path this build does not write is not checked (``decide`` does not check it either). Neither the
    question's id nor its targets change (DEC-91)."""
    hints = []
    for r in cf["readings"][:_HINTS_PER_QUESTION]:
        w = _first_witness(r)
        hints.append({"kind": "reading", "literal": r["value"], "locator": w.get("locator"), "source_id": w.get("source_id"),
                      **({"relative_path": w["relative_path"]} if w.get("relative_path") else {})})
    default = {"text": "Which reading is right?", "hints": hints, "fields": {},
               "command": f'isaac bundle decide <bundle_dir> --question {qid} --decision confirm --value <one reading> --by "<your name>"'}
    if not path or path not in writable or not cf["readings"]:
        return default
    problems = [B.value_problem(path, r["value"]) for r in cf["readings"]]
    fit = sum(p is None for p in problems)
    for h, p in zip(hints, problems):
        h["fits_field"] = p is None
    fields: dict[str, Any] = {"readings_that_fit_the_field": fit}
    is_utc = path.endswith("_utc")
    utc: list[dict] = []
    if is_utc:
        runs = set(cf.get("run_ids") or ())
        for c in related.get(path, ()):
            if (c["candidate_id"] == cf.get("candidate_id") or c.get("value") is None
                    or (c.get("run_id") not in runs if runs else c.get("run_id") is not None)
                    or B.value_problem(path, c["value"]) is not None):
                continue
            ev = next((e for e in c.get("evidence") or () if e.get("method") != "ai_interpretation"), None) or {}
            rule = next((n.get("rule_id") for n in ev.get("normalization") or () if n.get("rule_id")), None)
            utc.append({"candidate_id": c["candidate_id"], "value": c["value"], "run_id": c.get("run_id"),
                        "observed_literal": (c.get("observed_literals") or [None])[0], "locator": ev.get("locator"),
                        "source_id": ev.get("source_id"),
                        "relative_path": ev.get("relative_path") or source_path_of.get(ev.get("source_id")),
                        "rule_id": rule, "value_state": c.get("value_state")})
        fields["utc_readings"] = utc
        hints += [{"kind": "utc_reading", "literal": u["value"], "candidate_id": u["candidate_id"], "locator": u["locator"],
                   "source_id": u["source_id"], "relative_path": u["relative_path"], "observed_literal": u["observed_literal"],
                   "note": ("A UTC instant this bundle already holds for the same run, from another statement in the files. "
                            "A hint: record it only once the scientist says it is the start.")} for u in utc]
    if fit == len(problems):
        return {**default, "hints": hints, "fields": fields}
    where = ", ".join(dict.fromkeys(str(_first_witness(r).get("locator")) for r in cf["readings"][:3]))
    if fit:
        bad = len(problems) - fit
        text = (f"{bad} of the {len(problems)} readings cannot be recorded as they stand ("
                + next(p for p in problems if p is not None).rstrip(".")
                + "): confirm only one that the field takes, or give the right value yourself (correct).")
        return {**default, "text": default["text"] + " " + text, "hints": hints, "fields": fields}
    if is_utc:
        text = (f"These readings are local clock times with no time zone (read at {where}), so they cannot be recorded: "
                f"{path} takes only a UTC instant, and `confirm --value <one reading>` is refused.")
        if utc:
            text += (f" The bundle already holds {len(utc)} UTC reading(s) for this run (utc_readings): "
                     + "; ".join(f"{u['value']} ({u['candidate_id']}, from {u['observed_literal']!r} at "
                                 f"{u['relative_path'] or u['source_id']} @ {u['locator']}"
                                 + (f", rule {u['rule_id']}" if u["rule_id"] else "") + ")" for u in utc[:3])
                     + ". If that is the start, answer with it (correct); otherwise give the UTC start yourself.")
        else:
            text += " No UTC reading of this start is held in the bundle: give the UTC start yourself (correct)."
        comment = ("   # the UTC reading(s) this bundle holds (utc_readings): "
                   + ", ".join(f"{u['value']} ({u['candidate_id']})" for u in utc[:3]) if utc else
                   "   # the local readings name no zone and are refused")
        placeholder = "<UTC instant, YYYY-MM-DDTHH:MM:SSZ>"
    elif enum:
        shown = ", ".join(map(str, enum[:8])) + (f", … ({len(enum)} in all)" if len(enum) > 8 else "")
        text = (f"None of these readings is a value {path} takes (allowed_values: {shown}), so none can be confirmed as "
                "it stands: answer with the allowed value that is right (correct), or reject or defer it.")
        comment = "   # one of allowed_values"
        placeholder = "<allowed value>"
    else:
        text = (f"None of these readings fits {path} (" + next(p for p in problems if p is not None).rstrip(".")
                + "): answer with the value that is right (correct), or reject or defer it.")
        comment = "   # a number: add --json" if numeric else ""
        placeholder = "<value>"
    return {"text": text, "hints": hints, "fields": fields,
            "command": (f"isaac bundle decide <bundle_dir> --question {qid} --decision correct --value {placeholder}"
                        + (" --json" if numeric and not is_utc else "") + f' --by "<your name>"{comment}')}


def hide_outside_live_groups(questions: Sequence[Mapping], *, scope: str | None, include: bool) -> tuple[list, list]:
    """r3a L5: ``(listed, hidden)``: a question whose answer reaches no live record group (``outside_live_groups``)
    builds no record, so it is counted, not listed — unless ``include`` asks for them, or a run's own scope is asked
    for. ONE rule for ``isaac bundle questions`` and the local questions screen (r3c LOW-3)."""
    if include or (scope or "").startswith("run:"):
        return list(questions), []
    hidden = [q for q in questions if q.get("outside_live_groups")]
    return [q for q in questions if not q.get("outside_live_groups")], hidden


def hidden_outside_live_groups(hidden: Sequence[Mapping], flag: str) -> dict:
    """The ``hidden_outside_live_groups`` count and statement of a page that hides them (``flag`` lists them), or
    ``{}``. r3c LOW-3: such a question is about runs in no live record group (a rejected group's) OR asks a value
    once for the beamtime on a field each record takes from its own runs (a beamtime value never fills it)."""
    if not hidden:
        return {}
    return {"hidden_outside_live_groups": len(hidden),
            "hidden_outside_live_groups_statement": (
                f"{len(hidden)} question(s) whose answer would reach no live record group are not listed (their runs "
                "are in none, e.g. a rejected group's, or the value is asked once for the beamtime on a field each "
                f"record takes from its own runs; no record is built from it): {flag} lists them")}


#: C3 (audit of 18 Nov 2026, finding 8): why a question that no answer takes to a record is counted, not listed, in
#: the order a question is judged (the first that holds is its reason)
NOT_LISTED_REASONS: tuple[tuple[str, str], ...] = (
    ("informational", "for information only (no record field takes an answer to it)"),
    ("no_record_field", "a disagreement about a value no record field holds"),
    ("covered_by_decisions", "settled already by decisions given for its runs"),
    ("asked_by_question", "answered through another question"),
    ("all_groups_cannot_export", "only about groups that cannot become a record as they stand (`bundle list "
                                 "<bundle_dir> groups` says why; some can after processing again)"),
)


def not_listed_reason(q: Mapping) -> str | None:
    """C3: why ``q`` is counted rather than listed (:data:`NOT_LISTED_REASONS`), or ``None`` when an answer to it
    can reach a record. A question that blocks a record is always listed, and so is one that holds a record back
    from export in the local completeness tier (``completeness``) or that a condition-label question is proposed
    from (``label_question``): answering either changes what a record says (review of #350, finding 1)."""
    if q.get("blocking") or q.get("completeness") or q.get("label_question"):
        return None
    for flag, reason in NOT_LISTED_REASONS:
        if flag == "no_record_field" and q.get("kind") != "resolve_conflict":
            continue
        if q.get(flag):
            return reason
    return None


def hide_not_reaching_a_record(questions: Sequence[Mapping], *, include: bool) -> tuple[list, list]:
    """C3: ``(listed, hidden)``: a question no answer takes to a record (:func:`not_listed_reason`) is counted, not
    listed — unless ``include`` asks for them. Each keeps its id and stays answerable and shown
    (``decide --question``, ``bundle show question``). ONE rule for ``isaac bundle questions`` and the local
    questions screen."""
    if include:
        return list(questions), []
    hidden = [q for q in questions if not_listed_reason(q)]
    gone = {q["question_id"] for q in hidden}
    return [q for q in questions if q["question_id"] not in gone], hidden


def not_listed(hidden: Sequence[Mapping], flag: str) -> dict:
    """The ``not_listed`` count, its reasons and its ONE-line statement for a page that hides them, or ``{}``."""
    if not hidden:
        return {}
    by: Counter = Counter(not_listed_reason(q) for q in hidden)
    order = [reason for _, reason in NOT_LISTED_REASONS if by.get(reason)]
    return {"not_listed": len(hidden), "not_listed_by_reason": {r: by[r] for r in order},
            "not_listed_statement": (f"{len(hidden)} not listed: " + "; ".join(f"{by[r]} {r}" for r in order)
                                     + f". As the bundle stands, an answer to them changes no record; {flag} lists "
                                     "them.")}


#: r3a M6: how a question that shares a reading with others is answered with them all at once (``decide
#: --question <id> --same-reading``).
SAME_READING_FLAG = "--same-reading"


#: r3c HIGH: how many members' file names a same-reading group's text names (the rest are counted)
SAME_READING_NAMES_SHOWN = 10


def file_name_readings(bundle: Mapping, run: Mapping, path: str) -> list[dict]:
    """``[{value, token, name}]``: what a run's OWN file and folder names read as for ``path`` — a set-point
    (``m600mV``), a pH (``pH13``; ``template.name_token_readings``) or a scale written onto a potential token
    (``0p5VRHE``) — ONLY to compare: never offered, never a value. ``[]`` for any other field. r3c HIGH: runs whose
    file names read differently never share a ``same_reading_group``, and ``--same-reading`` is refused for a value
    one of them contradicts."""
    from .template import NAME_TOKEN_PATHS, name_token_readings, run_names

    names = run_names(bundle, run)
    if path in NAME_TOKEN_PATHS:
        return name_token_readings(names, path)
    if path != SCALE_PATH:
        return []
    out: dict[str, dict] = {}
    for name in names:
        for token in re.split(r"[_\s]+", name or ""):
            got = header_potential(token) if _HEADER_POTENTIAL_TOKEN.match(token.strip(",;()")) else None
            if got and got.get("scale"):
                out.setdefault(got["scale"], {"value": got["scale"], "token": token, "name": name})
    return list(out.values())


def same_reading_members(bundle: Mapping, q: Mapping, cand_by_id: Mapping[str, Mapping],
                         runs: Mapping[str, Mapping] | None = None) -> list[dict]:
    """``[{question_id, run_id, file_name}]``: the run (and its first scan file) each of a question's targets is
    about, as a same-reading group names its members (r3c HIGH). ``runs``: the bundle's runs by id, when built."""
    if runs is None:
        runs = {r.get("run_id"): r for r in bundle.get("runs") or ()}
    out, seen = [], set()
    for t in q["targets"]:
        c = cand_by_id.get(t["id"]) or {}
        rid = c.get("run_id")
        if rid in seen:
            continue
        seen.add(rid)
        ev = next(iter(c.get("evidence") or ()), {})
        run = runs.get(rid) or {}
        out.append({"question_id": q["question_id"], "run_id": rid,
                    "file_name": ev.get("relative_path") or run.get("stem") or run.get("label")})
    return out


def _note_same_reading_groups(questions: list[dict], cand_by_id: Mapping[str, Mapping], bundle: Mapping) -> None:
    """r3a M6: per-run ``no_value`` questions about one field that quote the SAME scan-header comment line(s) (30
    runs' ``Sample A in 1M KOH 0Vrhe``), or that ``same_reading_as`` / ``same_statement_as`` already names together,
    share a ``same_reading_group`` key, and say how to answer them all at once (:data:`SAME_READING_FLAG`). Ids,
    scopes, kinds and targets are untouched: only ``same_reading_group``, ``same_reading_count``,
    ``same_reading_members`` and the text are added.

    r3c: the key is the FULL tuple of each target's evidence lines (never only the first: ``same_reading_as`` joins
    only questions whose every line agrees); the run's own FILE-NAME
    reading of the field (:func:`file_name_readings`: ``m600mV`` and ``m300mV`` are two groups, whatever line they
    share); and whether the question reaches a live record group (one about runs in none is never counted beside
    the listed ones). The text and ``same_reading_members`` name each member's file."""
    runs = {r.get("run_id"): r for r in bundle.get("runs") or ()}

    def lines_of(q: Mapping) -> tuple | None:
        lines = {tuple(str(e.get("literal_value") or "").strip() for e in (cand_by_id.get(t["id"]) or {}).get("evidence") or ())
                 for t in q["targets"]}
        got = next(iter(lines)) if len(lines) == 1 else None
        return got if got and "" not in got else None

    def name_key(q: Mapping) -> tuple:
        rids = sorted({(cand_by_id.get(t["id"]) or {}).get("run_id") or "" for t in q["targets"]})
        return tuple(sorted({repr(r["value"]) for rid in rids if rid in runs
                             for r in file_name_readings(bundle, runs[rid], q["target_field_path"])}))

    def key_of(q: Mapping) -> tuple:
        return (q["target_field_path"], name_key(q), bool(q.get("outside_live_groups")))

    asked = [q for q in questions if q.get("no_value") and q["targets"]
             and all(B.is_header_comment_candidate(cand_by_id.get(t["id"]) or {}) for t in q["targets"])]
    by_id = {q["question_id"]: q for q in asked}
    keys = {q["question_id"]: key_of(q) for q in asked}
    parent: dict[str, str] = {q["question_id"]: q["question_id"] for q in asked}

    def root(i: str) -> str:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    def join(a: str, b: str) -> None:
        if a in parent and b in parent and keys[a] == keys[b]:
            parent[root(a)] = root(b)

    first_of: dict[tuple, str] = {}
    for q in asked:
        if (lines := lines_of(q)) is not None:
            join(q["question_id"], first_of.setdefault((keys[q["question_id"]], lines), q["question_id"]))
        for other in (q.get("same_reading_as") or []) + (q.get("same_statement_as") or []):
            # r3c LOW-2: named together on their FIRST literal, joined only when every line agrees too
            if other in by_id and lines_of(by_id[other]) == lines_of(q):
                join(q["question_id"], other)
    groups: dict[str, list[dict]] = {}
    for q in asked:
        groups.setdefault(root(q["question_id"]), []).append(q)
    for members in groups.values():
        if len(members) < 2:
            continue
        ids = sorted(q["question_id"] for q in members)
        key = "SR-" + hashlib.sha256("\n".join(ids).encode()).hexdigest()[:10]
        lines = list(dict.fromkeys(got for q in members if (got := lines_of(q)) is not None))
        said = (f"the same comment line ({lines[0][0]!r})" if len(lines) == 1 and len(lines[0]) == 1 else
                f"the same comment lines ({', '.join(map(repr, lines[0]))})" if len(lines) == 1 else "the same reading")
        named = [m for q in sorted(members, key=lambda q: q["question_id"]) for m in same_reading_members(bundle, q, cand_by_id, runs)]
        files = list(dict.fromkeys(str(m["file_name"]) for m in named if m["file_name"]))
        shown = ", ".join(files[:SAME_READING_NAMES_SHOWN]) + (
            f", and {len(files) - SAME_READING_NAMES_SHOWN} more" if len(files) > SAME_READING_NAMES_SHOWN else "")
        readings = keys[members[0]["question_id"]][1]
        alike = (f"; their file names read alike for this field ({', '.join(readings)})" if readings else "")
        for q in members:
            q["same_reading_group"], q["same_reading_count"] = key, len(members)
            q["same_reading_members"] = named
            command = q["answer_command"].replace(f"--question {q['question_id']} ",
                                                  f"--question {q['question_id']} {SAME_READING_FLAG} ", 1)
            q["same_reading_command"] = command
            q["text"] += (f" {len(members) - 1} other question(s) ask the {_label(q['target_field_path'])} of {said} "
                          f"(same_reading_group {key}; the files: {shown}{alike}): if it is the same for all of them, "
                          f"answer all {len(members)} at once: {command}. For many runs, the template's File List "
                          "columns are the easy path (isaac bundle template export <bundle_dir> --out <file.xlsx>).")


def _quote_passing_once(questions: list[dict], passing_of: Mapping[str, str]) -> None:
    """r6 I5: a sentence that names a cell only in passing, behind many per-group questions, is QUOTED ONCE: by the
    first of them in list order. Each other one names that question instead (its own ``file_literal`` hint still holds
    the words, for ``bundle show question``). Ids, scopes, targets and hints are unchanged; only the text."""
    lead: dict[tuple, str] = {}
    for q in questions:
        said = passing_of.get(q["question_id"])
        if not said:
            continue
        key = (q.get("target_field_path"), said)
        first = lead.setdefault(key, q["question_id"])
        if first == q["question_id"]:
            continue
        q["text"] = q["text"].replace(
            f"in a sentence about something else: {said}.",
            f"in a sentence about something else: the same sentence question {first} quotes (this question's "
            "file_literal hint holds it too).", 1)


def _note_shared_evidence(questions: list[dict], cand_by_id: Mapping[str, Mapping], bundle: Mapping,
                          passing_of: Mapping[str, str] | None = None) -> dict[str, str]:
    """Per-group ``confirm_value`` questions about one field that rest on the SAME file statement (or the
    same literal reading) name each other (``same_statement_as`` / ``same_reading_as``), so one file line
    asked per group is visibly one statement. And where a BEAMTIME value for that field is open or already
    answered (it fills every record but DEC-69's run-only fields, records.compose_group), the per-group
    question does not block: answering the experiment-wide one fills this group's record too. Ids, scopes
    and targets are untouched (DEC-91): only text, ``blocking`` and ``tier`` change. Returns ``{question id: the
    same-reading sentence added to its text}`` (:func:`_note_shared_reading_groups` words it again when it groups them)."""
    from .records import RUN_ONLY_PATHS

    reading_said: dict[str, str] = {}

    def statement(q):
        out = set()
        for t in q["targets"]:
            c = cand_by_id.get(t["id"])
            if c is None or not c.get("observed_literals"):
                return None
            ev = next((e for e in c.get("evidence") or () if e.get("method") != "ai_interpretation"), None) or {}
            out.add((c["observed_literals"][0], ev.get("source_id"), ev.get("locator")))
        return frozenset(out) or None

    per_group = [q for q in questions if q["kind"] == "confirm_value" and q["scope"].startswith("group:")
                 and not q.get("informational") and q["targets"] and all(t["kind"] == "candidate" for t in q["targets"])]
    path_of_source = {x["source_id"]: x.get("relative_path") for x in bundle.get("sources") or ()}
    by_statement: dict[tuple, list[dict]] = {}
    by_reading: dict[tuple, list[dict]] = {}
    for q in per_group:
        st = statement(q)
        if st is None:
            continue
        by_statement.setdefault((q["target_field_path"], st), []).append(q)
        by_reading.setdefault((q["target_field_path"], frozenset(lit for lit, _, _ in st)), []).append(q)
    for (path, st), qs in by_statement.items():
        if len(qs) < 2:
            continue
        lit, src, loc = sorted(st, key=repr)[0]
        where = path_of_source.get(src) or src
        ids = [o["question_id"] for o in qs]
        for q in qs:
            # bounded (never one list of every other group per question: that grows as groups squared)
            q["same_statement_as"] = [i for i in ids[:_CROSS_REFERENCES + 1] if i != q["question_id"]][:_CROSS_REFERENCES]
            # r6 I5: a sentence named in passing is quoted by the question's own text (once: _quote_passing_once)
            q["text"] += (f" The same file statement ({where} @ {loc}"
                          + ("" if q["question_id"] in (passing_of or {}) else f": {lit!r}")
                          + f") is behind {len(qs) - 1} other group "
                          f"question(s) for this field (same_statement_as names up to {_CROSS_REFERENCES}): it is one statement in the files, asked per "
                          "group because each record carries its own answer.")
    for (path, lits), qs in by_reading.items():
        rest = [q for q in qs if "same_statement_as" not in q]
        if len(qs) < 2 or not rest:
            continue
        ids = [o["question_id"] for o in qs]
        for q in rest:
            q["same_reading_as"] = [i for i in ids[:_CROSS_REFERENCES + 1] if i != q["question_id"]][:_CROSS_REFERENCES]
            said = (f" {len(qs) - 1} other group(s) hold the same reading ({', '.join(sorted(map(repr, lits)))}) for this "
                    f"field in their own files (same_reading_as names up to {_CROSS_REFERENCES}): if they are the same thing, give each the same answer.")
            q["text"] += said
            reading_said[q["question_id"]] = said
    # a beamtime value for the field: open at experiment scope, or answered and eligible
    run_of = {m["value_id"]: m["run_id"] for m in bundle["missing_values"]}
    run_of.update({cid: c["run_id"] for cid, c in cand_by_id.items()})
    experiment_q = {q["target_field_path"]: q["question_id"] for q in questions
                    if q["scope"] == "experiment" and q["kind"] in ("confirm_value", "missing_value") and not q.get("informational")
                    and any(t["id"] in run_of and run_of[t["id"]] is None for t in q["targets"])}
    answered_beamtime = {c["target_field_path"] for c in bundle["candidates"]
                         if c["run_id"] is None and (c.get("eligibility_for_official_record") or {}).get("eligible")}
    answered_beamtime |= {m["target_field_path"] for m in bundle["missing_values"]
                          if m["run_id"] is None and (m.get("eligibility_for_official_record") or {}).get("eligible")}
    for q in per_group:
        path = q["target_field_path"]
        if not q["blocking"] or path in RUN_ONLY_PATHS or not (path in experiment_q or path in answered_beamtime):
            continue
        q["blocking"], q["tier"] = False, TIER_OPTIONAL
        q["covered_by"] = experiment_q.get(path) or "an answered beamtime value"
        q["why"] = (f"Not blocking: {path} is required, and a beamtime-wide value fills it for every record, this group's "
                    + (f"included — answer the experiment-wide question {experiment_q[path]}." if path in experiment_q
                       else "included, and one is already answered.")
                    + " Answer here only with the same thing: if this group's answer differs from the beamtime one, the "
                    "record builder fills nothing for this field (two confirmed values that differ fill nothing).")
    return reading_said


def _note_shared_reading_groups(questions: list[dict], cand_by_id: Mapping[str, Mapping], bundle: Mapping,
                                reading_said: Mapping[str, str]) -> None:
    """r4-b M3: per-group questions about one field that hold the SAME reading in their own files (``same_reading_as``
    / ``same_statement_as``, :func:`_note_shared_evidence`: many groups' one sample code for the material name, or one
    set-point) share a ``same_reading_group``, answered together with ``decide --question <id> --same-reading``, as the
    comment-line ones of :func:`_note_same_reading_groups` are (which runs first; a question it grouped is left as it
    is). Nothing is merged: every id, scope, kind and target is unchanged; only ``same_reading_group``,
    ``same_reading_count``, ``same_reading_members``, ``same_reading_command`` and the text are added. The r3c rule
    holds: the key holds each run's own FILE-NAME reading of the field (:func:`file_name_readings`), so runs whose file
    names read the field differently never share a group, and whether the question reaches a live record group.
    r4-c L2: the key holds each target's FULL list of observed literals, never only its first."""
    runs = {r.get("run_id"): r for r in bundle.get("runs") or ()}

    def lits_of(q: Mapping) -> frozenset | None:
        out = set()
        for t in q["targets"]:
            lits = (cand_by_id.get(t["id"]) or {}).get("observed_literals")
            if not lits:
                return None
            out.add(tuple(str(x) for x in lits))
        return frozenset(out) or None

    def name_key(q: Mapping) -> tuple:
        rids = sorted({(cand_by_id.get(t["id"]) or {}).get("run_id") or "" for t in q["targets"]})
        return tuple(sorted({repr(r["value"]) for rid in rids if rid in runs
                             for r in file_name_readings(bundle, runs[rid], q["target_field_path"])}))

    def passing(q: Mapping) -> bool:
        # r5 B1: a sentence that names the cell only in passing says nothing of any group's cell: never one answer for all
        return all(((cand_by_id.get(t["id"]) or {}).get("state_basis") or {}).get("not_proposable_reason")
                   == B.PASSING_MENTION_REASON for t in q["targets"])

    def values_of(q: Mapping) -> frozenset | None:
        # r5 B3: a per-group confirm whose every target carries ONE value read from ONE literal is keyed by that VALUE
        # (`0p8V` and `800mV` are both 0.8 V, and `confirm` records exactly the value), never by the token as written
        if (q.get("kind") != "confirm_value" or not str(q.get("scope") or "").startswith("group:") or q.get("informational")
                or q.get("no_value")
                or q.get("targets_with_an_unfit_value") or q.get("targets_without_a_value")
                or "confirm" not in (q.get("allowed_decisions") or ALLOWED_DECISIONS["confirm_value"])):
            return None
        out = set()
        for t in q["targets"]:
            c = cand_by_id.get(t["id"]) if t["kind"] == "candidate" else None
            if c is None or c.get("value") is None or len(c.get("observed_literals") or ()) != 1 \
                    or int(c.get("observed_literals_total") or 1) != 1:
                return None
            out.add(json.dumps(c["value"], sort_keys=True, default=str))
        return frozenset(out) or None

    shared: dict[tuple, list[dict]] = {}
    for q in questions:
        if q.get("same_reading_group") or passing(q):
            continue
        values = values_of(q)
        if values is None and not (q.get("same_reading_as") or q.get("same_statement_as")):
            continue
        if values is not None:
            shared.setdefault((q["target_field_path"], ("value", values), name_key(q), bool(q.get("outside_live_groups"))), []).append(q)
        elif (lits := lits_of(q)) is not None:
            shared.setdefault((q["target_field_path"], ("literal", lits), name_key(q), bool(q.get("outside_live_groups"))), []).append(q)
    for (path, (by, key_of), readings, _), members in shared.items():
        if len(members) < 2:
            continue
        lits = frozenset(t for q in members for t in (lits_of(q) or ()))
        ids = sorted(q["question_id"] for q in members)
        key = "SR-" + hashlib.sha256("\n".join(ids).encode()).hexdigest()[:10]
        named = [m for q in sorted(members, key=lambda q: q["question_id"])
                 for m in same_reading_members(bundle, q, cand_by_id, runs)]
        files = list(dict.fromkeys(str(m["file_name"]) for m in named if m["file_name"]))
        shown = ", ".join(files[:SAME_READING_NAMES_SHOWN]) + (
            f", and {len(files) - SAME_READING_NAMES_SHOWN} more" if len(files) > SAME_READING_NAMES_SHOWN else "")
        alike = f"; their file names read alike for this field ({', '.join(readings)})" if readings else ""
        for q in members:
            command = q["answer_command"].replace(f"--question {q['question_id']} ",
                                                  f"--question {q['question_id']} {SAME_READING_FLAG} ", 1)
            q["same_reading_group"], q["same_reading_count"] = key, len(members)
            q["same_reading_members"], q["same_reading_command"] = named, command
            written = ', '.join(sorted({repr(x) for t in lits for x in t}))
            if by == "value":
                value_shown = ", ".join(_shown_value(json.loads(v), _unit_of(path, cand_by_id.get(q["targets"][0]["id"]) or {}))
                                        for v in sorted(key_of))
                said = (f" {len(members)} questions share this value ({value_shown}; the files write it {written}) for this "
                        f"field, one per group (same_reading_group {key}; the files: {shown}{alike}); answer them together "
                        f"with {command} if it is the same thing for all of them, or each on its own if not.")
            else:
                said = (f" {len(members)} questions share this reading ({written}, as the files write "
                        f"it) for this field, one per group (same_reading_group {key}; the files: {shown}{alike}); answer them "
                        f"together with {command} if it is the same thing for all of them, or each on its own if not.")
            before = reading_said.get(q["question_id"])
            q["text"] = q["text"].replace(before, said, 1) if before and before in q["text"] else q["text"] + said


#: r5e M1: a sample question partitioned by the run's own file name (grouping's ``sample_name_stem``: no source states
#: the sample, so each group's whole name, condition tokens and all, is its partition)
_STEM_PARTITION_KEYS = frozenset({"sample_name_stem"})
#: r5e M1: the sample fields batched by the sample tokens of the names: what the MATERIAL is, which a bare number in
#: the name (an electrode, a step) does not change. Never an identifier such as ``sample.sample_id``.
SAMPLE_TOKEN_FIELDS = ("sample.material.name", "sample.sample_form")


def _stem_partition(partition: str | None) -> bool:
    if not partition or not partition.startswith("sample=") or partition == "sample=unrecorded":
        return False
    try:
        key = json.loads(partition[len("sample="):])
    except ValueError:
        return False
    return isinstance(key, Mapping) and set(key) == _STEM_PARTITION_KEYS


def _note_shared_sample_tokens(questions: list[dict], bundle: Mapping) -> None:
    """r5e M1: per-group ``missing_value`` questions about the material's name or form (:data:`SAMPLE_TOKEN_FIELDS`)
    whose partition is the group's whole file name (``sample_name_stem``) share a ``same_reading_group`` when their
    file names share every SAMPLE token
    (``grouping.sample_name_tokens``: ``Q4`` ``SYNcat`` ``5wp`` of ``Q4_06_SYNcat_5wp_pH2_000mV``; never a counter, a
    set-point, a pH, an electrolyte or another condition, nor a token the run's parser read as one). Then
    ``decide --question <id> --same-reading`` answers them together. Ids, scopes, kinds and targets are unchanged;
    only ``same_reading_group``, ``same_reading_count``, ``same_reading_members``, ``same_reading_command``,
    ``shared_sample_tokens`` and the text are added. Names whose sample tokens differ in any way (``Q4`` beside
    ``Q5``, ``5wt`` beside ``5wp``) never share a group: the scientist joins those by answering each."""
    from . import grouping as G

    asked = [q for q in questions if q["kind"] == "missing_value" and q.get("target_field_path") in SAMPLE_TOKEN_FIELDS
             and not q.get("same_reading_group") and _stem_partition(q.get("partition")) and q["targets"]]
    if len(asked) < 2:
        return
    runs = {r.get("run_id"): r for r in bundle.get("runs") or ()}
    run_of = {m["value_id"]: m["run_id"] for m in bundle["missing_values"]}
    # what each run's own parser read, from its file name, as a condition or as bookkeeping: never a sample token
    read_as: dict[str, set[str]] = {}
    for c in bundle["candidates"]:
        key = c.get("statement_key")
        if not c.get("run_id") or not key or key in G.SAMPLE_KEYS or G.classify_key(key) == G.CLASS_UNKNOWN:
            continue
        for e in c.get("evidence") or ():
            if str(e.get("locator") or "").startswith("filename token") and isinstance(e.get("literal_value"), str):
                read_as.setdefault(c["run_id"], set()).add(e["literal_value"].strip().casefold())
    tokens_of: dict[str, list[str]] = {}

    def tokens(rid: str) -> list[str]:
        if rid not in tokens_of:
            tokens_of[rid] = G.sample_name_tokens(str((runs.get(rid) or {}).get("stem") or ""),
                                                  read_as_condition=read_as.get(rid, ()))
        return tokens_of[rid]

    shared: dict[tuple, list[tuple[dict, list[str]]]] = {}
    for q in asked:
        rids = sorted({rid for t in q["targets"] if (rid := run_of.get(t["id"]))})
        written = [tokens(r) for r in rids]
        if not rids or not all(written):
            continue
        key = frozenset(tuple(t.casefold() for t in w) for w in written)
        shared.setdefault((q["target_field_path"], key, bool(q.get("outside_live_groups"))), []).append((q, rids))
    for (path, _key, _outside), members in shared.items():
        if len(members) < 2:
            continue
        ids = sorted(q["question_id"] for q, _ in members)
        group = "SR-" + hashlib.sha256("\n".join(ids).encode()).hexdigest()[:10]
        named = [{"question_id": q["question_id"], "run_id": rid, "file_name": (runs.get(rid) or {}).get("stem")}
                 for q, rids in sorted(members, key=lambda m: m[0]["question_id"]) for rid in rids]
        files = list(dict.fromkeys(str(m["file_name"]) for m in named if m["file_name"]))
        shown = ", ".join(files[:SAME_READING_NAMES_SHOWN]) + (
            f", and {len(files) - SAME_READING_NAMES_SHOWN} more" if len(files) > SAME_READING_NAMES_SHOWN else "")
        sample = list(dict.fromkeys(t for _, rids in members for r in rids for t in tokens(r)))
        said_tokens = " ".join(_quoted(t) for t in sample[:6]) + (" …" if len(sample) > 6 else "")
        for q, _rids in members:
            command = q["answer_command"].replace(f"--question {q['question_id']} ",
                                                  f"--question {q['question_id']} {SAME_READING_FLAG} ", 1)
            q["same_reading_group"], q["same_reading_count"] = group, len(members)
            q["same_reading_members"], q["same_reading_command"] = named, command
            q["shared_sample_tokens"] = sample
            q["text"] += (f" {len(members)} questions ask the {_label(path)} of groups whose file names share the same "
                          f"sample tokens ({said_tokens}; every part of the name that is no counter, set-point, pH, "
                          f"electrolyte or other condition; no parser read them as a sample), one per group "
                          f"(same_reading_group {group}; the files: {shown}). If the {_label(path)} is the same for all "
                          f"of them, answer them together: {command}. If not, answer each on its own.")


#: r5e H1: the per-group optional fields (asked per record group, never once for the beamtime: DEC-90) whose groups
#: are batched when their own AI readings of the field agree
AGREEING_HINT_FIELDS = ("context.electrochemistry.potential_scale", "context.electrochemistry.control_mode")


def _note_agreeing_field_hints(questions: list[dict], bundle: Mapping) -> None:
    """r5e H1: per-group optional questions keep their ids and stay one per group (DEC-90: one beamtime can hold
    open-circuit references, potential holds and dry samples), but for each field of :data:`AGREEING_HINT_FIELDS` the
    groups whose OWN AI readings of that field agree are batched: ``same_reading_by_field[field]`` names one group key,
    answered together with ``decide --question <id> --field <field> --same-reading``. A group is batched only when every
    hint it has for the field is an AI reading of one value, read for all its runs. It stays apart when its hints
    differ, when it has none, when it is a reference or alignment group or recorded ex situ
    (``mutations.misfit_groups``), and an open-circuit group (an ``OCV``/``OCP`` name token) is never batched with
    one that is not. Runs whose file names read the field differently (:func:`file_name_readings`) never share one."""
    from . import mutations as M

    asked = [q for q in questions if q["kind"] == "optional_values" and str(q.get("scope") or "").startswith("group:")
             and not q.get("outside_live_groups") and any(f in (q.get("fields") or {}) for f in AGREEING_HINT_FIELDS)
             and any((q.get("field_hints") or {}).get(f) for f in AGREEING_HINT_FIELDS)]
    if len(asked) < 2:
        return
    runs = {r.get("run_id"): r for r in bundle.get("runs") or ()}
    run_of = {m["value_id"]: m["run_id"] for m in bundle["missing_values"]}
    index = M.reach_index(bundle)
    # the groups no cell word describes (a standard, a foil, a run recorded ex situ): never batched in
    misfit = {x["group_id"] for x in M.misfit_groups(bundle, CONTROL_MODE_PATH, [q["scope"][len("group:"):] for q in asked],
                                                     index)}
    from .template import run_names

    def open_circuit(rids: Sequence[str]) -> bool:
        return any(_OPEN_CIRCUIT_TOKEN.match(t) for rid in rids if rid in runs
                   for name in run_names(bundle, runs[rid]) for t in re.split(r"[_\s.\-]+", name or ""))

    batches: dict[tuple, list[tuple[dict, list[str]]]] = {}
    for q in asked:
        if q["scope"][len("group:"):] in misfit:
            continue
        for f in AGREEING_HINT_FIELDS:
            hints = (q.get("field_hints") or {}).get(f) or ()
            ids = (q.get("fields") or {}).get(f) or ()
            if not hints or not ids or any(h.get("kind") != "ai_suggestion" or h.get("read_for") for h in hints):
                continue
            values = {json.dumps(h.get("literal"), sort_keys=True, default=str) for h in hints}
            if len(values) != 1:
                continue  # the group's own readings differ: asked on its own
            rids = sorted({rid for t in ids if (rid := run_of.get(t))})
            if not rids:
                continue
            names = tuple(sorted({repr(r["value"]) for rid in rids for r in file_name_readings(bundle, runs[rid], f)}))
            batches.setdefault((f, next(iter(values)), names, open_circuit(rids)), []).append((q, rids))
    for (f, value, _names, _ocv), members in batches.items():
        if len(members) < 2:
            continue
        ids = sorted(q["question_id"] for q, _ in members)
        group = "SR-" + hashlib.sha256((f + "\n" + "\n".join(ids)).encode()).hexdigest()[:10]
        named = [{"question_id": q["question_id"], "run_id": rid, "file_name": (runs.get(rid) or {}).get("stem")}
                 for q, rids in sorted(members, key=lambda m: m[0]["question_id"]) for rid in rids]
        files = list(dict.fromkeys(str(m["file_name"]) for m in named if m["file_name"]))
        shown = ", ".join(files[:SAME_READING_NAMES_SHOWN]) + (
            f", and {len(files) - SAME_READING_NAMES_SHOWN} more" if len(files) > SAME_READING_NAMES_SHOWN else "")
        for q, _rids in members:
            command = (f"isaac bundle decide <bundle_dir> --question {q['question_id']} {SAME_READING_FLAG} --field {f} "
                       f'--decision correct --value <one of its allowed values> --by "<your name>"')
            q.setdefault("same_reading_by_field", {})[f] = {
                "same_reading_group": group, "same_reading_count": len(members), "same_reading_members": named,
                "same_reading_command": command}
            q["text"] += (f" For the {_label(f)}, {len(members)} groups' own AI readings all suggest {json.loads(value)!r} "
                          f"(not file evidence; same_reading_group {group}; the files: {shown}). If the {_label(f)} is "
                          f"the same for all of them, answer them together: {command}. If not, answer each on its own.")


def _optional_field_reach(bundle: Mapping, fields: Mapping[str, Sequence[str]], index: dict | None = None) -> dict[str, dict]:
    """r4-b M4: for each field of an optional question asked for the whole beamtime, the live groups and runs an answer
    with ``--field`` reaches (``mutations.answer_reach``: the rest already hold their own answer, or no target here),
    and the groups the word would not describe (``mutations.misfit_groups``). Only the fields an answer reaches LESS
    than every group with, or that would land on a group it does not describe: ``{field: {groups, groups_total, runs,
    group_ids, misfit_groups?}}``. ``index``: the caller's ``mutations.reach_index`` of this bundle (r4-c HIGH-2)."""
    from . import mutations as M

    index = index if index is not None else M.reach_index(bundle)
    out = {}
    for f, ids in sorted(fields.items()):
        r = M.answer_reach(bundle, ids, f, index)
        bad = M.misfit_groups(bundle, f, r["group_ids"], index)
        if len(r["group_ids"]) < r["groups_total"] or bad or r["beamtime_fills_none"]:
            out[f] = {"groups": len(r["group_ids"]), "groups_total": r["groups_total"], "runs": len(r["run_ids"]),
                      "group_ids": r["group_ids"][:_CROSS_REFERENCES * 5], **({"misfit_groups": bad} if bad else {})}
    return out


def _field_reach_text(field_reach: Mapping[str, Mapping]) -> str:
    """The sentence for :func:`_optional_field_reach`: per field, what an answer here reaches, and any group it does
    not fit, said plainly."""
    if not field_reach:
        return ""
    parts = []
    for f, r in field_reach.items():
        part = (f"{f} reaches {r['groups']} of {r['groups_total']} group(s) ({r['runs']} run(s)"
                + (f": {', '.join(r['group_ids'][:8])}{', …' if len(r['group_ids']) > 8 else ''}" if r["group_ids"] else "")
                + (f"), the other {r['groups_total'] - r['groups']} already answered per group or not asked here"
                   if r["groups"] < r["groups_total"] else ")"))
        if r.get("misfit_groups"):
            part += (f" — careful: it would put a {f.rsplit('.', 1)[-1].replace('_', ' ')} on "
                     + "; ".join(f"{b['group_id']} ({b['why']})" for b in r["misfit_groups"][:8])
                     + ", which it does not describe; answer only the groups it fits (--only group:<id>)")
        parts.append(part)
    return " An answer here, per field: " + "; ".join(parts) + "."


def _ai_hint_index(bundle: Mapping):
    """``ids -> suggestions.ai_hints(bundle, ids)``, with the AI interpretations indexed by target once:
    each call reads only the interpretations of ``ids`` (in their bundle order, so the output is
    identical), never the whole list again — per question that was quadratic in a large import."""
    sources = list(bundle.get("sources") or ())  # r4-b L7: a hint names its file by the source's path
    run_of = {**{c["candidate_id"]: c.get("run_id") for c in bundle.get("candidates") or ()},
              **{m["value_id"]: m.get("run_id") for m in bundle.get("missing_values") or ()}}
    path_of = {**{c["candidate_id"]: c.get("target_field_path") for c in bundle.get("candidates") or ()},
               **{m["value_id"]: m.get("target_field_path") for m in bundle.get("missing_values") or ()}}
    value_of = {c["candidate_id"]: c.get("value") for c in bundle.get("candidates") or ()}
    filled_of = {**{c["candidate_id"]: (c.get("fill") or {}).get("value") for c in bundle.get("candidates") or () if c.get("fill")},
                 **{m["value_id"]: (m.get("fill") or {}).get("value") for m in bundle.get("missing_values") or () if m.get("fill")}}
    readings_of: dict[Any, list[Any]] = {}
    for i in bundle.get("ai_interpretations") or ():
        readings_of.setdefault((i.get("target") or {}).get("id"), []).append(i.get("proposed_value"))
    labels_by_run: dict | None = None
    interps: list = []
    # slice 5d: readings shown APART from the suggestions, never as one: a locator contradiction (finding 3), a
    # spot-check reading that differs from the files' value (finding 2, review I5: it stops the fill, so it is seen),
    # and a reading that is only the sample's label, read from anywhere but the name (review I4: it still dissents)
    apart: dict[Any, list[tuple[str, Mapping]]] = {}
    from .records import same_value

    for i in bundle.get("ai_interpretations") or ():
        tid = (i.get("target") or {}).get("id")
        if i.get("strength") == B.CONTRADICTS_LOCATOR:
            apart.setdefault(tid, []).append(("locator_contradicted", i))
            continue
        path = path_of.get(tid)
        if str(path or "").startswith("sample.material."):
            if labels_by_run is None:
                labels_by_run = B.sample_labels_by_run(bundle)
            if B.bare_label_reading(path, i.get("proposed_value"), run_of.get(tid), labels_by_run):
                # never a material suggestion; read from the name or the spot check it is no dissent either (silent)
                if not B.label_reading_no_dissent(i, path, run_of.get(tid), labels_by_run):
                    apart.setdefault(tid, []).append(("sample_label_reading", i))
                continue
        if B.spot_check_reading(i):
            # a blind spot-check reading checks the parser; it is never a suggestion. One that differs from the value
            # filled or read here, or that stands where nothing is, is shown apart (worded by that case)
            held = filled_of.get(tid) if tid in filled_of else value_of.get(tid)
            if held is None or not same_value(path, i.get("proposed_value"), held):
                apart.setdefault(tid, []).append(("spot_check_reading", i))
            continue
        interps.append(i)
    at: dict[Any, list[int]] = {}
    for n, i in enumerate(interps):
        at.setdefault((i.get("target") or {}).get("id"), []).append(n)

    def hints(ids: Sequence[str], scopes: Mapping[str, Sequence[str]] | None = None) -> list[dict]:
        wanted = set(ids)
        rows = sorted(n for tid in wanted for n in at.get(tid, ()))
        out = S.ai_hints({"ai_interpretations": [interps[n] for n in rows], "sources": sources}, wanted) if rows else []
        for i, h in enumerate(out):
            # A READING OF FEWER RUNS THAN THE QUESTION ASKS ABOUT says so: "applies to 82 groups" beside an AI
            # suggestion read from one file must never read as a beamtime-wide reading
            covered = {(interps[n].get("target") or {}).get("id") for n in rows
                       if repr(interps[n].get("proposed_value")) == repr(h["literal"])}
            if scopes and len(scopes) > 1 and len(out) > 1:
                # c10-m: SUGGESTIONS THAT DIFFER name the scopes they were read for, so a group in scope leads with
                # its own (filter_questions, the minimum's `only`); the unscoped order and text are unchanged.
                # c10-r: held OFF the hint's keys (_ScopedHint), so no output gains a key
                h = out[i] = _ScopedHint(h, [sc for sc, tids in scopes.items() if covered.intersection(tids)])
            runs_all = {run_of.get(t) for t in wanted}
            if None not in runs_all and len({run_of.get(t) for t in covered}) < len(runs_all):
                h["read_for"] = f"read for {len({run_of.get(t) for t in covered})} of {len(runs_all)} runs"
            elif len(covered) < len(wanted):
                h["read_for"] = f"read for {len(covered)} of {len(wanted)} targets"
        return out

    path_by_source = {s["source_id"]: s.get("relative_path") for s in sources}
    notes = {
        "locator_contradicted": ("An AI reading of the files says the line the parser read this value from does not "
                                 "state it ({why}). So the value is not filled from it: it is asked."),
        "spot_check_reading": ("A spot-check reading (read blind, before the parser's value was shown) read {value!r} "
                               "here; {case} It is a check, never a suggestion: confirm or correct the value."),
        "sample_label_reading": ("An AI reading gives {value!r}, which is also this sample's label in its file names. A "
                                 "label is not a material unless a file says so; {case}"),
    }

    def case_of(kind: str, tid: Any, i: Mapping) -> str:
        """Review minor 4: the note says what actually happened to this target, not a fixed sentence."""
        path, mine = path_of.get(tid), i.get("proposed_value")
        if kind == "spot_check_reading":
            if tid in filled_of:
                return f"the value filled here is {filled_of[tid]!r}, which differs: check it."
            if value_of.get(tid) is not None:
                return f"the files' value is {value_of[tid]!r}, which differs, so it is not filled."
            return "the files give no value here."
        others = [v for v in readings_of.get(tid, ()) if v is not None and not same_value(path, v, mine)]
        if value_of.get(tid) is not None and not same_value(path, value_of[tid], mine):
            others.append(value_of[tid])
        if others:
            return f"it differs from {others[0]!r}, so no value is filled: confirm or correct it."
        return "confirm or correct it."

    def contradicted(ids: Sequence[str]) -> list[dict]:
        """Slice 5d (findings 2, 3; review I4, I5): one hint per reading shown apart from the suggestions — a locator
        contradiction, a spot-check reading that differs, a reading that is only the sample's label — each with what
        it says and why the value is asked; never an ``ai_suggestion``."""
        out, seen = [], set()
        for tid in ids:
            for kind, i in apart.get(tid, ()):
                ref = (i.get("source_refs") or [{}])[0]
                key = (kind, repr(i.get("proposed_value")), i.get("source_path"), i.get("excerpt_locator"), i.get("quote"))
                if key in seen:
                    continue
                seen.add(key)
                out.append({"kind": kind, "literal": i.get("proposed_value"),
                            "locator": ref.get("locator") or i.get("excerpt_locator"), "source_id": ref.get("source_id"),
                            "source_path": i.get("source_path") or path_by_source.get(ref.get("source_id")),
                            "quote": i.get("quote"), "model_id": (i.get("model") or {}).get("model_id"),
                            "note": notes[kind].format(why=str(i.get("rationale") or "").strip()[:300] or "no reason given",
                                                       value=i.get("proposed_value"),
                                                       case=case_of(kind, tid, i) if kind != "locator_contradicted" else "")})
        return out

    hints.contradicted = contradicted  # type: ignore[attr-defined]
    return hints


#: Slice 5d: the hint kinds shown apart from the AI suggestions (:func:`_ai_hint_index`'s ``contradicted``).
_APART_KINDS = frozenset({"locator_contradicted", "spot_check_reading", "sample_label_reading"})


def _contradiction_sentence(hints: Sequence[Mapping]) -> str:
    """Slice 5d (findings 2, 3; review I4, I5): the sentence a value question adds for the readings shown apart from
    its suggestions (:func:`_ai_hint_index`'s ``contradicted``), one per kind."""
    out = ""
    h = next((x for x in hints if x.get("kind") == "locator_contradicted"), None)
    if h is not None:
        out += (f" An AI reading says {h.get('source_path') or 'the file'}"
                f"{' @ ' + str(h['locator']) if h.get('locator') else ''} does not state {h.get('literal')!r}"
                + (f" (it reads: {h['quote']!r})" if h.get("quote") else "")
                + ", so that value is not filled from it; confirm or correct it.")
    h = next((x for x in hints if x.get("kind") == "spot_check_reading"), None)
    if h is not None:
        out += f" A spot-check reading read {h.get('literal')!r} here (a check, not a suggestion; see the hints)."
    h = next((x for x in hints if x.get("kind") == "sample_label_reading"), None)
    if h is not None:
        out += (f" An AI reading gives {h.get('literal')!r}, which is also the sample's label in its file names "
                "(see the hints).")
    return out


class _ScopedHint(dict):
    """An AI suggestion hint that knows the scopes (``group:<id>``, ``experiment``) it was read for (c10-m), held as an
    ATTRIBUTE, never a key (c10-r): every output of the hint (``bundle questions``, the Local Imports page) is the
    plain hint as before; only :func:`led_by_scope` reads ``read_in_scopes``. A copy (``copy.deepcopy``) keeps it."""

    def __init__(self, hint: Mapping, scopes: Sequence[str]):
        super().__init__(hint)
        self.read_in_scopes = list(scopes)


def _ai_sentence(ai: Sequence[Mapping]) -> str:
    """The sentence a value question adds for its AI suggestions, led by ``ai[0]``. AN AI READING IS NOT FILE
    EVIDENCE: no parser read this value, so it is never worded as one the files state."""
    top = ai[0]
    cite = top.get("source_path") or "a file"  # r4-b L7: the file's name, never its source id
    return (f" An AI reading of the files suggests {top['literal']!r}"
            + (f", {top['read_for']}" if top.get("read_for") else "")
            + " (not file evidence: it needs your "
            f"confirmation), citing {cite}{' @ ' + str(top['locator']) if top.get('locator') else ''}"
            + (f"; {len(ai) - 1} other AI suggestion(s) differ" if len(ai) > 1 else "") + ".")


def led_by_scope(q: Mapping, scope: str) -> Mapping:
    """``q`` as a group in ``scope`` reads it (c10-m): when its AI suggestions differ and the leading one was not read
    for this group's runs, the one(s) that were lead — in its hints and its AI sentence. Otherwise ``q`` itself. The
    question id and the unscoped question are never changed (a copy is returned)."""
    hints = list(q.get("hints") or ())
    ai = _scoped_ai(hints)
    mine = [h for h in ai if scope in h.read_in_scopes]
    if len(ai) < 2 or not mine or mine[0] is ai[0]:
        return q
    led = mine + [h for h in ai if not any(h is m for m in mine)]
    order = iter(led)
    # the AI hints keep their place among the others, in the new order
    hints = [next(order) if any(h is a for a in ai) else h for h in hints]
    return {**q, "hints": hints, "text": q["text"].replace(_ai_sentence(ai), _ai_sentence(led), 1)}


def _scoped_ai(hints: Sequence[Mapping]) -> list[Mapping]:
    """The AI suggestions among ``hints`` that name the scopes they were read for (:func:`_ai_hint_index`)."""
    return [h for h in hints if h.get("kind") == "ai_suggestion" and isinstance(h, _ScopedHint)]


def _optional_field_hints(bundle: Mapping, fields: Mapping[str, Sequence[str]], ai_hints=None) -> dict[str, list[dict]]:
    """Per optional field: the AI readings of its targets, and the facility hints."""
    ai_hints = ai_hints or _ai_hint_index(bundle)
    out: dict[str, list[dict]] = {}
    for path, ids in sorted(fields.items()):
        hints = ai_hints(ids)
        if path.startswith("system.facility."):
            hints += S.facility_hints(bundle)
        if hints:
            out[path] = hints
    return out


def _field_hints_text(field_hints: Mapping[str, Sequence[Mapping]]) -> str:
    """How many optional fields have an AI reading and how many a hint from the files — never one word for both:
    an AI reading is not file evidence."""
    read = sorted(p for p, hs in field_hints.items() if any(h.get("kind") == "ai_suggestion" for h in hs))
    files = sum(1 for hs in field_hints.values() if any(h.get("kind") != "ai_suggestion" for h in hs))
    # slice 5d (finding 10): name the fields a reading gives a value for, and say why a reading does not fill them
    never = [p for p in read if B.reading_never_fills(p)]
    parts = ([f"{len(read)} an AI reading of the files gives a value for (not file evidence: {', '.join(read)})"] if read else []) + (
        [f"{files} a hint from the files"] if files else [])
    return (f" Of these, {' and '.join(parts)} (field_hints)."
            + (f" No reading fills {', '.join(never)} (the scientist's call): confirm the reading or correct it." if never else ""))


def _absorber_hints(items: Sequence[tuple[Mapping, dict]]) -> list[dict]:
    """FILE EVIDENCE FIRST — a processed-output summary, then each distinct beamtime-wide
    statement — then each distinct AI reading, labelled as an AI suggestion with its citation.
    Each list is capped on its own, so file evidence never crowds out an AI reading's
    disclosure (or the reverse)."""
    hints: list[dict] = []
    po = [w for _, s in items for w in s["witnesses"] if w["kind"] == "processed_output_header"]
    if po:
        n = len({w.get("processed_output_id") for w in po})
        el = next((w["element"] for w in po if w.get("element")), None)
        ed = next((w["edge"] for w in po if w.get("edge")), None)
        hints.append({"kind": "processed_output_header", "literal": f"{el or '?'} {ed or '?'}",
                      "locator": po[0].get("locator"), "relative_path": po[0].get("relative_path"), "source_id": po[0].get("source_id"),
                      "note": f"from {n} linked processed output(s) (e.g. this one; an output can be linked to runs of several groups); links are proposed by name, not confirmed"})
    scanned = [w for _, s in items for w in s["witnesses"] if w["kind"] == "scanned_range"]
    if scanned:
        w = scanned[0]
        hints.append({"kind": "scanned_range", "literal": f"{w.get('element') or '?'} {w.get('edge') or '?'}",
                      "locator": w.get("locator"), "relative_path": w.get("relative_path"), "source_id": w.get("source_id"),
                      "rule_id": w.get("rule_id"),
                      "note": (f"from the energy grid of {len(scanned)} run(s)' own scans (e.g. this one: "
                               f"{w.get('literal')}): the finest steps bracket this edge")})
    seen = set()
    for _, s in items:
        for w in s["witnesses"]:
            key = (w.get("source_id"), w.get("locator"))
            if w["kind"] == "beamtime_element_evidence" and key not in seen:
                seen.add(key)
                hints.append({"kind": w["kind"], "literal": f"{w.get('element') or '?'} {w.get('edge') or '?'}", "locator": w.get("locator"),
                              "source_id": w.get("source_id"), "relative_path": w.get("relative_path"), "note": "stated for the whole beamtime"})
    ai: dict[tuple, dict] = {}
    for g, s in items:
        for r in s.get("ai_readings") or ():
            key = (r["field"], repr(r["value"]), r.get("source_path"), r.get("locator"))
            h = ai.get(key)
            if h is None:
                h = ai[key] = {
                    "kind": "ai_suggestion",
                    "field": r["field"],
                    "literal": r["value"],
                    "locator": r.get("locator"),
                    "source_id": r.get("source_id"),
                    "source_path": r.get("source_path"),
                    "quote": r.get("quote"),
                    "strength": r.get("strength"),
                    "model_id": r.get("model_id"),
                    "groups": 0,
                    "differs_from_files": False,
                    "note": (f"The {r['half']}, suggested by an AI reading of the files; the quote is as the reader gave it. "
                             "Not file evidence: confirm it with set_absorber, or answer otherwise; it is never used on its own."),
                }
            h["groups"] += 1
            if r.get("read_for"):
                h.setdefault("read_for", []).append({"group_id": g["group_id"], "run_ids": r["run_ids"], "text": r["read_for"]})
            if s.get("ai_vs_files", {}).get(r["half"]) == "differs" and r["value"] not in s["readings"][r["half"]]:
                h["differs_from_files"] = True
    for h in ai.values():
        if h["differs_from_files"]:
            h["note"] += " It DIFFERS from what the files state; nothing has chosen between them."
        for part in h.get("read_for") or ():
            h["note"] += f" Group {part['group_id']}: {part['text']}."
    return hints[:_HINTS_PER_QUESTION] + list(ai.values())[:_HINTS_PER_QUESTION]


def _ai_pair(sug: Mapping) -> tuple[str, str] | None:
    """The one element and one edge the AI readings of a group name, or ``None``."""
    els = {r["value"] for r in sug.get("ai_readings") or () if r["half"] == "element"}
    eds = {r["value"] for r in sug.get("ai_readings") or () if r["half"] == "edge"}
    return (next(iter(els)), next(iter(eds))) if len(els) == 1 and len(eds) == 1 else None


def _answered_before_split(bundle: Mapping, groups: Sequence[Mapping], decided: Mapping[str, Mapping]) -> list[dict]:
    """c8-r: the absorber a scientist answered (set_absorber) for the group ``groups``' runs were SPLIT FROM (a split
    part's ``split_by_decision``, followed up a split of a part), one hint per answer naming the parts it covers.
    A HINT the scientist confirms for each part, never the part's answer: a split says the runs are not one
    measurement, so nothing decided for the whole is carried to a part on its own."""
    by_id = {g["group_id"]: g for g in bundle.get("record_groups") or ()}
    hints: dict[tuple, dict] = {}
    for g in groups:
        cur, seen = g, set()
        while (sp := cur.get("split_by_decision")) and sp.get("split_group_id") not in seen:
            pid = sp["split_group_id"]
            seen.add(pid)
            d = decided.get(pid)
            if d is not None:
                h = hints.setdefault((pid, d["element"], d["edge"]), {
                    "kind": "answered_before_split", "group_id": pid, "element": d["element"], "edge": d["edge"],
                    "literal": f"{d['element']} {d['edge']}", "by": (d.get("decided_by") or {}).get("name"),
                    "decision_id": d.get("decision_id"), "parts": [],
                    "note": (f"Answered for group {pid}, which these runs were split from: not this part's answer. "
                             "Type it into --element/--edge only once the scientist has said it holds for the part.")})
                h["parts"].append(g["group_id"])
                break
            cur = by_id.get(pid) or {}
    return list(hints.values())


def _before_split_text(hints: Sequence[Mapping]) -> str:
    """The sentence a split part's absorber question adds for :func:`_answered_before_split`'s hints (``""``: none)."""
    return "".join(
        f" Before group {h['group_id']} was split, {h['by'] or 'a scientist'} answered {h['literal']} for it (it "
        f"held the runs of {', '.join(h['parts'][:3])}{' …' if len(h['parts']) > 3 else ''}): that answer is not "
        "carried to the parts, each is a group of its own now; confirm it for each part with set_absorber, or answer "
        "otherwise." for h in hints[:_HINTS_PER_QUESTION])


def _measured_runs(group: Mapping) -> int:
    """r5 B5: how many runs of ``group`` are measurement runs (its members, less those kept as context)."""
    context = set(group.get("context_run_keys") or ())
    return sum(1 for k in group.get("member_run_keys") or () if k not in context)


def _absorber_questions(bundle: Mapping, groups: Sequence[Mapping], *, include_answered: bool = False) -> list[dict]:
    """The absorbing element and edge, asked ONCE per distinct suggestion over the groups
    the files agree on (or, where no file states it, the AI readings agree on), and per group
    where they disagree, are partial, or an AI reading differs from the files. Optional: the
    official schema has no absorber field (a confirmed one is carried in the evidence sidecar).

    A group a scientist answered (set_absorber) drops out; ``include_answered`` keeps it, in the SAME bucket:
    the buckets are read from the files' (and AI readings') suggestion only, never from an answer, so an answered
    question is found under the id it was asked with."""
    decided = S.absorber_decisions(bundle)
    by_pair: dict[tuple, list] = {}
    split: list[tuple[Mapping, dict]] = []
    for g in groups:
        if g["group_id"] in decided and not include_answered:
            continue
        sug = S.absorber_for_group(bundle, g)
        if sug["status"] == "agrees" and not sug["ai_disagrees_with_files"]:
            by_pair.setdefault((sug["element"], sug["edge"]), []).append((g, sug))
        elif sug["status"] == "none" and sug["ai_readings"] and _ai_pair(sug):
            by_pair.setdefault(_ai_pair(sug), []).append((g, sug))
        elif sug["status"] in ("disagrees", "partial", "agrees") or sug["ai_readings"]:
            split.append((g, sug))
    out = []
    for (element, edge), items in sorted(by_pair.items()):
        qid = _qid("experiment", "confirm_absorber", f"{element}|{edge}")
        from_files = [(g, s) for g, s in items if s["status"] == "agrees"]
        ai_only = len(items) - len(from_files)
        if not ai_only:
            own = sum(1 for _, s in items if s['group_specific_statements'])
            statements = items[0][1]['beamtime_wide_statements']
            # r4-b L3: the rest counted in groups, the statements apart ("the rest (2, …)" read as two groups of eight)
            only_grid = all(w["kind"] == "scanned_range" for _, s in items for w in s["witnesses"])
            text = (f"Element {element}, edge {edge} is suggested from the scans' energy grid for {len(items)} group(s) "
                    "(the finest energy steps of each group's own scans bracket that edge; no file states the absorber), "
                    "and no scan disagrees. "
                    "Is that the absorber? Answer once, or per group (a reference foil or blank cell may differ)."
                    if only_grid else
                    f"The files state element {element}, edge {edge} for {len(items)} group(s), and no file disagrees: "
                    f"{own} of them from processed outputs linked to their runs"
                    + (" or from their own scans' energy grid" if any(w["kind"] == "scanned_range" for _, s in items for w in s["witnesses"]) else "")
                    + (", "
                       f"the rest only from beamtime-wide statements: {len(items) - own} group(s), from {statements} "
                       "statement(s) (e.g. an acquisition macro's name). " if own < len(items) else ". ")
                    + "Is that the absorber? Answer once, or per group (a reference foil or blank cell may differ).")
        else:
            partial = sum(1 for _, s in items for r in s["ai_readings"] if r.get("read_for"))
            text = (f"Element {element}, edge {edge} is suggested for {len(items)} group(s): "
                    + (f"the files state it for {len(from_files)}; " if from_files else "")
                    + f"for {ai_only}, the import found no statement it counts as file evidence of the absorber (a processed-output header, or a beamtime-wide statement such as an acquisition macro's name; a scan header's region-file name, which processing reads only to propose a reference foil's edge, is not counted) and only an AI reading of the files suggests it "
                      "(needs your confirmation: an AI reading is not file evidence). "
                      "Is that the absorber? Answer once, or per group (a reference foil or blank cell may differ)."
                    + (f" {partial} AI reading(s) name only some of a group's runs (see the hints)." if partial else ""))
        # NEVER A READY-TO-RUN ANSWER: the command is a template whatever the files state, so an agent
        # cannot record the files' (or an AI's) suggestion on a vague "yes". The suggestion is a hint.
        before = _answered_before_split(bundle, [g for g, _ in items], decided)
        text += _before_split_text(before)
        suggested = {"kind": "suggested_absorber", "literal": f"{element} {edge}", "element": element, "edge": edge,
                     "basis": "stated in the files" if not ai_only else ("stated in the files for some groups, an AI reading for the rest"
                                                                         if from_files else "an AI reading of the files"),
                     "note": ("What this question suggests, never the answer: type it into --element/--edge only once the "
                              "scientist has said it is the absorber.")}
        out.append({
            "question_id": qid,
            "partition": None,
            "tier": TIER_OPTIONAL,
            "blocking": False,
            "why": "Optional: the official schema has no absorber field. A confirmed absorber is kept in the evidence sidecar.",
            "kind": "confirm_absorber",
            "scope": "experiment",
            "target_field_path": None,
            "text": text,
            "applies_to": {"groups": len(items), "runs": sum(_measured_runs(g) for g, _ in items), "targets": len(items)},
            "targets": [{"kind": "record_group", "id": g["group_id"]} for g, _ in items],
            "per_scope_targets": {f"group:{g['group_id']}": [g["group_id"]] for g, _ in items},
            # the file (or AI) evidence first, then the pair it adds up to — both hints, neither an answer
            "hints": _absorber_hints(items) + [suggested] + before,
            "allowed_values": None,
            "answer_command": (f'isaac bundle decide <bundle_dir> --question {qid} --decision set_absorber '
                               '--element <El> --edge <K|L1-L3|M1-M5> --by "<your name>"   # per group: add --only group:<group_id>'),
        })
    for g, sug in split:
        qid = _qid(f"group:{g['group_id']}", "confirm_absorber", "")
        if sug["status"] == "none":
            said = ", ".join(f"{r['half']} {r['value']}" for r in sug["ai_readings"])
            text = ("No file the import parsed states this group's absorber, and the AI readings of the files disagree "
                    f"or name only one half (AI readings: {said}). Nothing has chosen between them. Which is it?")
        elif sug["status"] == "agrees":
            text = (f"The files state element {sug['element']}, edge {sug['edge']} for this group, but an AI reading of the files "
                    f"differs ({', '.join(h for h, v in sug['ai_vs_files'].items() if v == 'differs')}). Nothing has chosen between them. Which is it?")
        else:
            text = (f"The files {'disagree about' if sug['status'] == 'disagrees' else 'only partly state'} this group's absorber "
                    f"(element readings {sug['readings']['element']}, edge readings {sug['readings']['edge']}). Which is it?")
            if sug["ai_disagrees_with_files"]:
                text += " An AI reading of the files also differs from them."
        for r in sug["ai_readings"]:
            if r.get("read_for"):
                text += f" The AI reading {r['half']} {r['value']} was {r['read_for']}."
        before = _answered_before_split(bundle, [g], decided)
        text += _before_split_text(before)
        out.append({
            "question_id": qid,
            "partition": None,
            "tier": TIER_OPTIONAL,
            "blocking": False,
            "why": "Optional: the official schema has no absorber field. A confirmed absorber is kept in the evidence sidecar.",
            "kind": "confirm_absorber",
            "scope": f"group:{g['group_id']}",
            "target_field_path": None,
            "text": text,
            "applies_to": {"groups": 1, "runs": _measured_runs(g), "targets": 1},
            "targets": [{"kind": "record_group", "id": g["group_id"]}],
            "per_scope_targets": {f"group:{g['group_id']}": [g["group_id"]]},
            "hints": _absorber_hints([(g, sug)]) + before,
            "allowed_values": None,
            "answer_command": f'isaac bundle decide <bundle_dir> --question {qid} --decision set_absorber --element <El> --edge <K|L1-L3|M1-M5> --by "<your name>"',
        })
    return out


# --- C6: a logbook remark that a SAMPLE failed is a QC question on that sample's record groups --------------------

#: The kind of the question (a new kind, with its own ids; no other question changes).
QUALITY_REMARK_KIND = "logbook_quality_remark"
#: The key a "keep them" answer's value carries: the question it answers (review of #352, finding 5). A group confirmed
#: for any other reason (a bulk confirm of the grouping) has not answered the remark, so the question stays open.
QUALITY_REMARK_ANSWER_KEY = "answers_logbook_remark"
_QUALITY_REMARK_WHY = ("The logbook has a remark under this sample's heading that may say it failed or was bad. Whether "
                       "its records are kept is the scientist's decision: nothing is dropped until they say so.")


def quality_remark_answered(bundle: Mapping, qid: str) -> set[str]:
    """The group ids kept in answer to question ``qid``: a confirm carrying its id, not undone since by a reject, split,
    merge or defer of the group. A later plain confirm (of the grouping) does not undo it (re-review of #352, B)."""
    kept: set[str] = set()
    for d in bundle.get("scientist_decisions") or ():
        t = d.get("target") or {}
        if t.get("kind") != "record_group":
            continue
        if (d.get("decision") == "confirm" and isinstance(d.get("value"), Mapping)
                and d["value"].get(QUALITY_REMARK_ANSWER_KEY) == qid):
            kept.add(t.get("id"))
        elif d.get("decision") in ("reject", "split", "merge", "defer"):
            kept.discard(t.get("id"))
    return kept


def quality_remark_question_id(source: str, locator: str) -> str:
    """The id of the QC question about the sample a logbook remark is about: from the kind and the remark's own source
    and locator (the first of its section), as the import recorded them (DEC-91), never from an answer."""
    return _qid("experiment", QUALITY_REMARK_KIND, f"{source}|{locator}")


def _line_of(locator: Any) -> int:
    m = re.match(r"lines? (\d+)", str(locator or ""))
    return int(m.group(1)) if m else 10 ** 9


def sample_failure_notes(bundle: Mapping) -> list[Mapping]:
    """The data-quality notes that say a whole SAMPLE failed and reach runs: a sample heading's qualifier that is a
    failure marker (``(bad)``), and a short line right under the heading that says the sample failed ("did not
    work!", ``bl15.notes.section_quality_remark.v1``). A row's Notes cell is about one file, and is not one of them."""
    from ..bl15 import notes as N

    out = []
    for n in bundle.get("data_quality_notes") or ():
        loc, text = str(n.get("locator") or ""), str(n.get("text") or "")
        if not n.get("run_ids"):
            continue
        if loc.endswith("sample heading qualifier") and text.strip().casefold() in N.FAILURE_MARKERS:
            out.append(n)
        elif loc.endswith(") quality remark") and text.strip():
            out.append(n)  # the notes reader kept it only because it is such a remark (bl15.notes.section_quality_remark.v1)
    return out


def _quality_remark_questions(bundle: Mapping, groups: Sequence[Mapping], *, include_answered: bool = False) -> list[dict]:
    """One question per sample the logbook says failed: its remarks quoted, where they are, and the live record groups
    holding its runs as targets. ``confirm`` keeps them as records, ``reject`` leaves them out (no record is built; the
    runs and their files stay in the bundle), ``defer`` says "I don't know". A group a scientist already confirmed is
    answered (``include_answered`` keeps it, under the same id); a rejected one is no longer live."""
    from .common_sense import discards_file

    notes = sample_failure_notes(bundle)
    # review C1: a row's Notes cell that says to DISCARD its file ("bad scans, do not use") is asked too
    seen = {n.get("note_id") for n in notes}
    notes = notes + [n for n in bundle.get("data_quality_notes") or () if n.get("run_ids") and n.get("note_id") not in seen
                     and discards_file(n.get("text"))]
    if not notes:
        return []
    path_of = {src.get("source_id"): src.get("relative_path") for src in bundle.get("sources") or ()}
    key_of = {r["run_id"]: r["run_key"] for r in bundle.get("runs") or ()}
    stem_of = {r["run_id"]: r.get("stem") for r in bundle.get("runs") or ()}
    by_sample: dict[tuple, list[Mapping]] = {}
    for n in notes:
        by_sample.setdefault((n.get("source_id"), tuple(sorted(n["run_ids"]))), []).append(n)
    out = []
    for (source_id, run_ids), its in by_sample.items():
        its = sorted(its, key=lambda n: _line_of(n.get("locator")))
        keys = {key_of[r] for r in run_ids if r in key_of}
        source = str(path_of.get(source_id) or source_id or "the logbook")
        qid = quality_remark_question_id(source, str(its[0].get("locator")))
        answered = quality_remark_answered(bundle, qid)
        targets = [g for g in groups if keys & set(g.get("member_run_keys") or ())
                   and (include_answered or g["group_id"] not in answered)]
        if not targets:
            continue
        quotes = "; ".join(f"{_quoted(str(n.get('text') or ''))} ({n.get('locator')})" for n in its)
        files = [stem_of[r] for r in run_ids if stem_of.get(r)]
        shown = ", ".join(files[:4]) + (f" and {len(files) - 4} more" if len(files) > 4 else "")
        heading = any(n.get("note_id") in seen for n in its)
        text = (f"The logbook ({source}) has this remark "
                + (f"under the sample's heading: {quotes}. It may say the sample failed or was bad." if heading else
                   f"for these files: {quotes}. It says not to use them.")
                + f" It reaches {len(run_ids)} measurement(s) ({shown}) in {len(targets)} record "
                "group(s). Nothing has been dropped. Keep them as records despite the remark (confirm: this also confirms the "
                "grouping of those runs), or leave them out "
                "(reject: no record is built from them, and the runs and their files stay in the bundle). Answer once, "
                "or per group. A group confirmed for any other reason has not answered this. To keep a group with a QC "
                "status, approve its processing result with --qc-status and a --qc-note in the scientist's words.")
        # 1.27.0 (DEC-106): a remark that something went wrong keeps the records, yellow, quoted in the review and the
        # records' notes: not asked. Only a remark that says to DISCARD the measurement is still asked.
        discard = any(discards_file(n.get("text")) for n in its)
        kept = {} if discard else {
            "informational": True,
            "resolved_by": {"rule_id": B.LOGBOOK_REMARK_RULE_ID, "colour": B.COLOUR_YELLOW, "value": "kept"},
            "not_asked_because": (f"I kept the records, yellow, with the remark quoted in the review and in their notes: "
                                  f"{quotes}. Reject a group to leave it out."),
        }
        out.append({
            "question_id": qid,
            "partition": None,
            "tier": TIER_CONFLICT if discard else TIER_OPTIONAL,
            "blocking": False,
            **kept,
            "why": _QUALITY_REMARK_WHY if discard else ("Not asked: the remark does not say to discard the "
                                                        "measurements, so I kept their records (yellow); you decide at "
                                                        "the review."),
            "kind": QUALITY_REMARK_KIND,
            "scope": "experiment",
            "target_field_path": None,
            "text": text,
            "applies_to": {"groups": len(targets), "runs": sum(_measured_runs(g) for g in targets),
                           "targets": len(targets)},
            "targets": [{"kind": "record_group", "id": g["group_id"]} for g in targets],
            "per_scope_targets": {f"group:{g['group_id']}": [g["group_id"]] for g in targets},
            "hints": [{"kind": "logbook_remark", "literal": n.get("text"), "locator": n.get("locator"),
                       "source": source, "note_id": n.get("note_id")} for n in its],
            "allowed_values": None,
            "answer_command": (f'isaac bundle decide <bundle_dir> --question {qid} --decision <confirm|reject> '
                               '--by "<your name>"   # per group: add --only group:<group_id>'),
        })
    return out


def _for_group(q: Mapping, scope: str, report: Mapping | None) -> Mapping | None:
    """r2-a L3: a question from outside a group's own scope as that group's list shows it, or ``None`` when nothing in
    it applies to the group: a conflict that affects no record and reaches no group, or an optional-values question
    every field of which the record composed for the group already carries (e.g. answered for its runs by a template).
    Otherwise its fields are only those still open for the group (a copy; its id and the unscoped question are
    unchanged). ``report``: the group's composition (``consolidate(compositions_out=...)``); without one the fields are
    left as they are."""
    if q["scope"] == scope:
        return q
    if q.get("kind") == "condition_label":
        # r8: one group's row of an experiment-wide label question, with a pointer to the whole question
        from .labels import for_group

        return for_group(q, scope)
    if (q.get("kind") == "resolve_conflict" and not q.get("affects_record") and not q.get("blocking")
            and not int((q.get("applies_to") or {}).get("groups") or 0)):
        return None
    if q.get("kind") != "optional_values" or report is None or not q.get("fields"):
        return q
    filled = [f["path"] for f in report.get("filled") or ()]
    open_fields = [f for f in q["fields"] if not any(_fills(f, p) for p in filled)]
    if len(open_fields) == len(q["fields"]):
        return q
    if not open_fields:
        return None
    lead = f"{len(q['fields'])} optional field(s) no parser read a value for: {', '.join(sorted(q['fields']))}."
    said = (f"{len(open_fields)} optional field(s) no parser read a value for and this group's record does not carry: "
            f"{', '.join(sorted(open_fields))}.")
    text = q["text"].replace(lead, said, 1)
    reach = {}
    if q.get("field_reach"):  # r4-b M4: the per-field reach, of the fields still open for the group only
        reach = {f: r for f, r in q["field_reach"].items() if f in open_fields}
        text = text.replace(_field_reach_text(q["field_reach"]), _field_reach_text(reach), 1)
    return {**{k: v for k, v in q.items() if k != "field_reach"},
            "fields": {f: ids for f, ids in q["fields"].items() if f in open_fields},
            "field_allowed_values": {f: a for f, a in (q.get("field_allowed_values") or {}).items() if f in open_fields},
            **({"field_hints": {f: h for f, h in q["field_hints"].items() if f in open_fields}} if q.get("field_hints") else {}),
            **({"field_reach": reach} if reach else {}),
            "text": text,
            "fields_already_in_this_groups_record": len(q["fields"]) - len(open_fields)}


def filter_questions(payload: Mapping, *, scope: str | None = None, blocking_only: bool = False,
                     skip_deferred: bool = False, reports: Mapping[str, Mapping] | None = None) -> list[dict]:
    """The questions ``scope`` selects. In a group's scope (r2-a L3) a question from outside it lists only what still
    applies to the group (:func:`_for_group`; ``reports``: ``consolidate``'s compositions, which say what the group's
    record already carries)."""
    qs = list(payload["questions"])
    if blocking_only:
        qs = [q for q in qs if q["blocking"]]
        if scope and scope.startswith("group:"):
            # blocking FOR THIS GROUP: where the record composer said which groups a question blocks, only those
            qs = [q for q in qs if "blocks_group_ids" not in q or scope[len("group:"):] in q["blocks_group_ids"]]
    if skip_deferred:
        qs = [q for q in qs if not q.get("deferred")]
    if scope:
        if scope.startswith("group:"):
            # D5: an experiment-scope question belongs to a group's list only when it
            # actually has a target for that group (or for the whole record).
            # r6 I1: the beamtime-wide start-time question is not; the group's own start-time question is
            qs = [
                q for q in qs
                if q["scope"] == scope
                or (q["scope"] == "experiment" and q.get("kind") != STATED_UTC_START_KIND and not q.get("sample_family")
                    and (scope in q["per_scope_targets"] or "experiment" in q["per_scope_targets"]))
            ]
            # c10-m: and it leads with the AI suggestion read for THIS group's runs
            qs = [led_by_scope(q, scope) for q in qs]
            report = (reports or {}).get(scope[len("group:"):])
            qs = [g for q in qs if (g := _for_group(q, scope, report)) is not None]
        elif scope.startswith("run:") or scope == "experiment":
            qs = [q for q in qs if q["scope"] == scope]
    return qs


def question(payload: Mapping, question_id: str) -> Mapping | None:
    return next((q for q in payload["questions"] if q["question_id"] == question_id), None)


def answered_question(bundle: Mapping, question_id: str, payload: Mapping | None = None,
                      open_payload: Mapping | None = None) -> dict | None:
    """A value question with its ANSWERED targets back in (``consolidate(include_answered=True)``, the same id),
    and what each target carries now: ``current_answers`` (each distinct latest decision once, with how many
    targets hold it, who, when, and — for an optional-values question — the field), ``answered_targets`` and
    ``status`` (``answered`` when no target is still open, else ``open``). ``None`` when no value question has that
    id even then. ``payload``: that ``include_answered`` payload, and ``open_payload`` the plain one, when the
    caller built them.

    Every kind of :data:`RESOLVABLE_WHEN_ANSWERED`: an absorber question's answer is each group's latest
    set_absorber (or defer), the counter question's the latest answer to it, the clock-zone question's the latest
    zone stated; an answer carries its ``element``/``edge`` or ``positions`` when it has them. Such a question is
    ``open`` while the open list still asks it (a counter position, a group not yet answered)."""
    # the regroup preview that words an answered counter question is computed only when that question is asked for
    payload = payload or consolidate(bundle, include_answered=True, explain_counter=question_id == COUNTER_QUESTION_ID)
    q = question(payload, question_id)
    if q is None or q["kind"] not in RESOLVABLE_WHEN_ANSWERED:
        return None
    decisions = B._decisions_by_target(bundle.get("scientist_decisions") or ())
    cand_by_id = {c["candidate_id"]: c for c in bundle["candidates"]}
    field_of = {i: f for f, ids in (q.get("fields") or {}).items() for i in ids}
    answers: dict[tuple, dict] = {}
    answered = 0
    for t in q["targets"]:
        if q["kind"] not in VALUE_KINDS and q["kind"] != STATED_UTC_START_KIND:
            d = _latest_answer_to(bundle, q["kind"], t)
        elif t["kind"] == "candidate":
            c = cand_by_id.get(t["id"])
            d = B.candidate_decision(bundle, c, decisions) if c is not None else None
        else:
            d = decisions.get((t["kind"], t["id"]))
        if d is None or d.get("decision") == "defer":
            continue
        answered += 1
        stated = {k: d[k] for k in ("element", "edge") if d.get(k)}
        if d.get("positions") or d.get("not_counter_positions"):
            stated["positions"] = list(d.get("positions") or d.get("not_counter_positions"))
        key = (field_of.get(t["id"]), d.get("decision"), json.dumps(d.get("value"), sort_keys=True, default=str),
               json.dumps(stated, sort_keys=True))
        a = answers.setdefault(key, {**({"field": key[0]} if key[0] else {}), "decision": d.get("decision"),
                                     "value": d.get("value"), **stated, "targets": 0, "by": None, "decided_utc": None,
                                     "decision_id": None})
        a["targets"] += 1
        if str(d.get("decided_utc") or "") >= str(a["decided_utc"] or ""):
            a.update(by=(d.get("decided_by") or {}).get("name"), decided_utc=d.get("decided_utc"), decision_id=d.get("decision_id"))
    still_open = (question(open_payload or consolidate(bundle), question_id) is not None
                  if answered < len(q["targets"]) or q["kind"] not in (*VALUE_KINDS, STATED_UTC_START_KIND) else False)
    current = sorted(answers.values(), key=lambda a: (str(a.get("field") or ""), -a["targets"]))
    if q["kind"] == STATED_UTC_START_KIND:
        # r6 I1: each run holds its own instant (one answer per run): a few are shown, all are counted. A later
        # confirm records only the groups still open; a group's own question changes that group.
        return {**q, "status": "open" if still_open else "answered", "answered_targets": answered,
                "current_answers": current[:_STATED_UTC_EXAMPLES], "current_answers_total": len(current),
                "statement": ("Each group holds its own start time. Confirming this question again records only the "
                              "groups still open; to change one group, answer that group's own start-time question.")}
    return {**q, "status": "open" if still_open else "answered", "answered_targets": answered,
            "current_answers": current,
            "statement": ("A later `decide --question` on this id replaces these answers (the same checks apply); "
                          "repeating one records nothing new.")}


def _latest_answer_to(bundle: Mapping, kind: str, target: Mapping) -> Mapping | None:
    """The latest decision that answers a question of ``kind`` (not a value kind) for ``target``: on a record
    group, only a decision the absorber question takes (a group's confirm is not an absorber answer)."""
    if kind == "clock_time_zone":
        return B.clock_zone_decision(bundle)
    allowed = COUNTER_QUESTION_DECISIONS if kind == "naming_counter_positions" else ALLOWED_DECISIONS.get(kind, ())
    want = {"kind": target["kind"], "id": target["id"]}
    return next((d for d in reversed(bundle.get("scientist_decisions") or ())
                 if isinstance(d, Mapping) and d.get("target") == want and d.get("decision") in allowed
                 and not _is_clock_zone_deferral(d)), None)


def targets_for(payload: Mapping, question_id: str, only: str | None = None, field: str | None = None) -> list[str]:
    q = question(payload, question_id)
    if q is None:
        return []
    ids = [t["id"] for t in q["targets"]]
    if q["kind"] == "optional_values":
        if not field:
            return []  # an optional-values question is answered one field at a time
        ids = list(q.get("fields", {}).get(field, []))
    if only:
        scoped = set(q["per_scope_targets"].get(only, []))
        ids = [i for i in ids if i in scoped]
    return ids


def group_unusable_fills(bundle: Mapping, group_of: Mapping[str, str], context: Container[str] = (),
                         decision_of: Mapping | None = None, blocks: Mapping | None = None) -> set[str]:
    """1.18.0: the targets to ASK because a live record group cannot take a fill, mirroring ``records.compose_group``
    step by step: per group and field, every fill is dropped beside a confirmed value (a beamtime-wide fill beside any),
    and a run-level fill for a run holding any decision on its own targets for the field; a beamtime-wide fill that
    stays does not reach a run with such a decision or with an open or differing reading of its own
    (``bundle.runs_a_fill_cannot_reach``). Then, when the values left disagree or some measured run is not covered:
    the run-level fills left, and the runs' own targets that stopped the beamtime-wide fill (the fill itself, which the
    other groups take, is not asked). ``consolidate`` asks each, an optional field included."""
    from .records import FIELD_REMAP, RUN_ONLY_PATHS

    runs_of: dict[str, set] = {}
    for rid, gid in group_of.items():
        if rid not in context:
            runs_of.setdefault(gid, set()).add(rid)
    if decision_of is None:
        decision_of = B._decisions_by_target(bundle.get("scientist_decisions") or ())
    if blocks is None:
        blocks = B.fill_run_blocks(bundle, decision_of)
    by_path: dict[str, list[tuple[str | None, bool, Any, str]]] = {}
    for kind, objs in (("candidate", bundle["candidates"]), ("missing_value", bundle["missing_values"])):
        for o in objs:
            state, path = o.get("value_state"), o.get("target_field_path")
            if not path or state not in (*B.FILL_STATES, B.STATE_SCIENTIST_CONFIRMED):
                continue
            if not (o.get("eligibility_for_official_record") or {}).get("eligible"):
                continue
            if o.get("run_id") is None and path in RUN_ONLY_PATHS:
                continue
            tid = o.get("candidate_id") or o.get("value_id")
            by_fill = state in B.FILL_STATES or B.is_reviewed_fill(o)  # 1.21.0: a reviewed fill composes as a fill
            if by_fill:
                value = B.fill_value(o)
            else:
                d = (B.candidate_decision(bundle, o, decision_of) if kind == "candidate"
                     else decision_of.get(("missing_value", tid)))
                value = B.final_value(o.get("value") if kind == "candidate" else None, d, o.get("readings"))
            by_path.setdefault(FIELD_REMAP.get(path, path), []).append((o.get("run_id"), by_fill, value, tid))
    # INDEXED ONCE (linear, not groups x values): per field, its beamtime rows and its rows per run, kept in bundle
    # order; only the fields some fill reaches are looked at
    indexed: dict[str, tuple[list, dict[str, list]]] = {}
    for path, all_rows in by_path.items():
        if not any(f for _, f, _, _ in all_rows):
            continue
        per_run: dict[str, list] = {}
        for n, row in enumerate(all_rows):
            if row[0] is not None:
                per_run.setdefault(row[0], []).append((n, row))
        indexed[path] = ([(n, row) for n, row in enumerate(all_rows) if row[0] is None], per_run)
    out: set[str] = set()
    for gid, members in runs_of.items():
        for path, (beamtime_rows, per_run) in indexed.items():
            mine = [x for r in members for x in per_run.get(r, ())]
            if not beamtime_rows and not mine:
                continue
            rows = [row for _, row in sorted(beamtime_rows + mine, key=lambda x: x[0])]  # bundle order, as before
            if not any(f for _, f, _, _ in rows):
                continue
            all_blocks = blocks.get(path, {})
            path_blocks = {r: all_blocks[r] for r in members if r in all_blocks}  # this group's runs only
            confirmed = {r for r, f, _, _ in rows if not f}
            decided = {r for r, rs in path_blocks.items() if any(dk not in (None, "reject") for _, _, _, dk in rs)}
            kept = [x for x in rows if not (x[1] and (None in confirmed or (x[0] is None and confirmed)
                                                      or x[0] in confirmed or x[0] in decided))]
            fills = [x for x in kept if x[1]]
            if not fills:
                continue
            beamtime = next((x for x in fills if x[0] is None), None)
            stopped = B.runs_a_fill_cannot_reach(path_blocks, path, beamtime[2]) if beamtime is not None else {}
            covered = {r for r, _, _, _ in kept} - {None}
            if beamtime is not None:
                covered |= members - set(stopped)
            elif any(r is None for r, _, _, _ in kept):
                covered |= members
            values = {json.dumps(v, sort_keys=True, default=str) for _, _, v, _ in kept}
            if len(values) > 1 or members - covered:
                out |= {tid for r, _, _, tid in fills if r is not None}
                out |= {tid for why in stopped.values() for tid in why}
    return out


def fills_asked(bundle: Mapping) -> set[str]:
    """The ids of FILLED values ``consolidate`` asks anyway (their group cannot take them: :func:`group_unusable_fills`)
    — what ``bundle status`` leaves out of "filled, not asked", so the two agree."""
    if not bundle.get("record_groups"):
        return set()
    group_of: dict[str, str] = {}
    run_by_key = {r["run_key"]: r["run_id"] for r in bundle.get("runs") or ()}
    for g in live_groups(bundle):
        for key in g.get("member_run_keys") or ():
            rid = run_by_key.get(key)
            if rid and rid not in group_of:
                group_of[rid] = g["group_id"]
    asked = group_unusable_fills(bundle, group_of, B.context_run_ids(bundle))
    return {o.get("candidate_id") or o.get("value_id") for o in [*bundle["candidates"], *bundle["missing_values"]]
            if o.get("value_state") in B.FILL_STATES and (o.get("candidate_id") or o.get("value_id")) in asked}


def filled_targets(bundle: Mapping, ids: Iterable[str]) -> list[str]:
    """The ids among ``ids`` (candidate or missing-value ids) whose value a registered rule FILLED (1.18.0, DEC-96)
    and no scientist decided: not asked, but an answer to them is recorded (it wins over the fill). A question whose
    every target is filled drops out of the open payload; an importer that finds a card's question only among the
    answered (``consolidate(include_answered=True)``) records its answer on these targets instead of calling it no
    longer asked."""
    wanted = set(ids)
    return [o.get("candidate_id") or o.get("value_id")
            for o in [*(bundle.get("candidates") or ()), *(bundle.get("missing_values") or ())]
            if (o.get("candidate_id") or o.get("value_id")) in wanted and o.get("value_state") in B.FILL_STATES]


def processing_blocked_groups(bundle: Mapping) -> dict[str, str]:
    """``{group_id: reason_code}`` for groups whose latest processing result says the
    protocol does not apply (:func:`bundle.processing_blocked_groups`): there is no curve to
    approve, so none is asked about. Only LIVE groups (:func:`live_groups`): a rejected, split or
    merged group will never be a record, so it blocks nothing."""
    live = {g["group_id"] for g in live_groups(bundle)}
    return {gid: r["applicability"]["reason_code"] for gid, r in B.processing_blocked_groups(bundle).items() if gid in live}


def scanless_groups(bundle: Mapping, groups: Sequence[Mapping]) -> set[str]:
    """The ids of ``groups`` whose runs list no scan at all (every member's ``scan_count`` is 0): nothing to
    process, so no processing result can be made and the group can never export as it stands. The rule
    ``bundle list <dir> groups`` states as ``cannot_export_reason: no_scans``; ``isaac process`` records such a
    group as not applicable (``no_scans``)."""
    runs = {r["run_key"]: r for r in bundle.get("runs") or ()}
    out = set()
    for g in groups:
        members = [runs[k] for k in g.get("member_run_keys") or () if k in runs]
        if members and not any(int(r.get("scan_count") or 0) for r in members):
            out.add(g["group_id"])
    return out


def not_a_measurement_groups(bundle: Mapping, groups: Sequence[Mapping] | None = None,
                             reports: Mapping[str, Mapping] | None = None) -> dict[str, list[str]]:
    """r5 B4: ``{group_id: [field path]}`` for each live group whose every run is marked NOT a measurement run
    (``run_candidate`` false: a reference standard, an alignment or a calibration scan) and whose record lacks a
    required field nothing in the import can hold an answer for (no candidate or missing value of that field in its
    runs, nor one for the whole beamtime; :func:`_unasked`'s ``answerable: false``). Such a group can be confirmed and
    its curve approved, yet it never exports as it stands: ``bundle list <dir> groups`` says so up front
    (``cannot_export_reason: not_a_measurement_run``). Only those groups are composed (usually none or a few)."""
    runs = {r["run_key"]: r for r in bundle.get("runs") or ()}
    picked = []
    for g in live_groups(bundle) if groups is None else groups:
        members = [runs[k] for k in g.get("member_run_keys") or () if k in runs]
        if members and all(r.get("run_candidate") is False for r in members):
            picked.append(g)
    if not picked:
        return {}
    if reports is None or any(g["group_id"] not in reports for g in picked):
        # r6 I3: the compositions consolidate already made are reused (the same bundle, unchanged)
        reports = compositions({**bundle, "record_groups": picked})
    # ONE index, built once (r5 review M3: a scan of every target per group and field was quadratic): each field path
    # to the runs holding a target for it (``None`` for a beamtime-wide one)
    holders: dict[str, set] = {}
    for o in [*(bundle.get("candidates") or ()), *(bundle.get("missing_values") or ())]:
        if o.get("target_field_path"):
            holders.setdefault(o["target_field_path"], set()).add(o.get("run_id"))
    filling: dict[str, set] = {}  # composer path -> the runs (or None) some target filling it is held by
    out: dict[str, list[str]] = {}
    for g in picked:
        rids = {runs[k]["run_id"] for k in g.get("member_run_keys") or () if k in runs}
        unfillable = []
        for p in _answer_missing(reports.get(g["group_id"]) or {}):
            if p not in filling:
                filling[p] = set().union(*(held for q, held in holders.items() if _fills(q, p)))
            if None not in filling[p] and not (filling[p] & rids):
                unfillable.append(p)
        if unfillable:
            out[g["group_id"]] = unfillable
    return out


#: finding 11: the ``cannot_export_reason`` of a live group whose every processing result has no curve
NO_CURVE_REASON = "processing_result_has_no_curve"


def groups_with_no_curve(bundle: Mapping) -> dict[str, str]:
    """``{group_id: why}`` for each record group that HAS processing results (ones the protocol applied to) and every
    one of them FAILED with no curve (a ``failure`` and no output file), however many times processed. ``why`` is the
    latest result's own cause (``mutations.no_curve_cause``). A group with no result yet is not one (it is simply not
    processed), nor is one with any curve, even a rejected one (a curve is possible)."""
    from .mutations import no_curve_cause

    by_group: dict[str, list[Mapping]] = {}
    for r in bundle.get("processing_results") or ():
        if isinstance(r, Mapping) and not B.processing_not_applicable(r):
            by_group.setdefault(r.get("group_id"), []).append(r)
    return {gid: no_curve_cause(rs[-1]) for gid, rs in by_group.items()
            if rs and all(r.get("failure") and not (r.get("outputs") or {}).get("files") for r in rs)}


def cannot_export_reasons(bundle: Mapping, not_measured: Mapping[str, Sequence[str]] | None = None) -> dict[str, str]:
    """r6 I2: ``{group_id: cannot_export_reason}`` for every record group that can never export as it stands, in the ONE
    order ``bundle list <dir> groups`` and ``bundle group`` both say it: ``processing_not_applicable:<code>`` (no ISAAC
    processing protocol covers its data), else ``no_scans`` (none of its runs lists a scan; r7 J8: also once
    ``isaac process`` has recorded it as not applicable for that reason, so the code is the same before and after), else
    ``not_a_measurement_run`` (:func:`not_a_measurement_groups`), else :data:`NO_CURVE_REASON` (finding 11 of the
    18 Nov 2026 audit: every processing result it has made no curve). ``not_measured``: that map, when the caller has
    it."""
    runs = {r["run_key"]: r for r in bundle.get("runs") or ()}
    blocked = B.processing_blocked_groups(bundle)
    if not_measured is None:
        not_measured = not_a_measurement_groups(bundle)
    no_curve = groups_with_no_curve(bundle)
    out: dict[str, str] = {}
    for g in bundle.get("record_groups") or ():
        members = [runs[k] for k in g.get("member_run_keys") or () if k in runs]
        na = blocked.get(g["group_id"])
        code = (na.get("applicability") or {}).get("reason_code") if na is not None else None
        if na is not None and code != B.NA_NO_SCANS:
            out[g["group_id"]] = f"processing_not_applicable:{code}"
        elif code == B.NA_NO_SCANS or (members and not sum(int(r.get("scan_count") or 0) for r in members)):
            # r7 J8: ONE code for a group with no scan, before `isaac process` and after it (which records it as
            # not applicable, no_scans)
            out[g["group_id"]] = "no_scans"
        elif g["group_id"] in not_measured:
            out[g["group_id"]] = "not_a_measurement_run"
        elif g["group_id"] in no_curve:
            # finding 11 (audit of 18 Nov 2026): every processing result the group has made NO CURVE (a failure, such
            # as a file with no energy axis): no record can be built from it as it stands, so nothing blocks for it
            out[g["group_id"]] = NO_CURVE_REASON
    return out


def not_a_measurement_reasons(bundle: Mapping, not_measured: Mapping[str, Sequence[str]]) -> tuple[dict[str, str], str]:
    """r6 I2: ``({group_id: cannot_export_reason}, the words)`` for the groups :func:`not_a_measurement_groups` names, as
    ``bundle list <dir> groups`` gives each (:func:`cannot_export_reasons`: a group that also lists no scan is said there
    as ``no_scans``). ONE sentence for ``bundle group`` and ``bundle questions``."""
    reasons = cannot_export_reasons(bundle, not_measured)
    by_group = {gid: reasons.get(gid, "not_a_measurement_run") for gid in sorted(not_measured)}
    by_reason: dict[str, list[str]] = {}
    for gid, reason in by_group.items():
        by_reason.setdefault(reason, []).append(gid)
    said = "; ".join(f"{reason} for {len(ids)}" + (f" ({', '.join(ids[:5])}{'…' if len(ids) > 5 else ''})"
                                                   if len(by_reason) > 1 else "")
                     for reason, ids in sorted(by_reason.items(), key=lambda x: x[0] != "not_a_measurement_run"))
    return by_group, (f"`bundle list <bundle_dir> groups` gives each its cannot_export_reason: {said}"
                      + (" (no_scans: none of its runs lists a scan)" if "no_scans" in by_reason else ""))


#: ``plus_decisions`` for a group that has scans and no processing result yet: nothing can be approved before it.
NOT_PROCESSED_YET = "run `isaac process` first: it has no processing result yet, so there is nothing to approve"


def curve_result(bundle: Mapping, gid: str) -> Mapping | None:
    """THE processing result a question about ``gid``'s curve concerns, chosen as :func:`_curve` chooses it: the
    approved one (the last, as ``_curve`` reads it), else the LATEST undecided result offered for approval (not a curve
    QC calls unusable), else the latest undecided one; never a rejected one. ``None`` when there is none."""
    from .mutations import unusable_curve_reasons

    mine = [r for r in bundle.get("processing_results") or () if r.get("group_id") == gid and not B.processing_not_applicable(r)]
    approved = [r for r in mine if r.get("state") == B.STATE_SCIENTIST_CONFIRMED]
    if approved:
        return approved[-1]
    open_ = [r for r in mine if r.get("state") in B.PROCESSING_UNDECIDED_STATES]
    offered = [r for r in open_ if not ((r.get("outputs") or {}).get("files") and unusable_curve_reasons(r))]
    return (offered or open_ or [None])[-1]


def _curve(bundle: Mapping, gid: str) -> dict:
    """What approving this group's processing could give it: ``{"state": "approved" | "curve" | "no_curve" |
    "unusable" | "none", "verdict", "reasons"}``. ``no_curve``: every undecided result lists no normalised spectrum
    (e.g. QC ``too_few_common_points``), so an approval supplies no series and the record stays incomplete.
    ``unusable`` (c8-r): every undecided result with a curve fails QC as NOT A USABLE SPECTRUM
    (:data:`mutations.UNUSABLE_CURVE_REASONS`), which ``decide`` refuses to approve — or the one approved result is
    such a curve (an older build's approval, ``approved: True``), which composes nothing."""
    from .mutations import reprocess_cannot_help, unusable_curve_reasons
    from .records import SPECTRUM_ROLES

    def unusable(r: Mapping) -> list[str]:
        return unusable_curve_reasons(r) if (r.get("outputs") or {}).get("files") else []

    mine = [r for r in bundle.get("processing_results") or () if r.get("group_id") == gid and not B.processing_not_applicable(r)]
    approved = [r for r in mine if r.get("state") == B.STATE_SCIENTIST_CONFIRMED]
    if len(approved) == 1 and unusable(approved[0]):
        return {"state": "unusable", "approved": True, "result_id": B.processing_id(approved[0]),
                "reasons": unusable(approved[0])}
    if approved:
        return {"state": "approved"}
    taken = [r for r in mine if B.taken_rule(r) in B.CURVE_TAKEN_RULES]
    if taken:
        # 1.23.0 (DEC-101): a clean curve the rule took goes into the record as the skill's processing (yellow): nothing
        # to approve before the record is built; the final check names it
        return {"state": "taken", "result_id": B.processing_id(taken[-1]), "verdict": (taken[-1].get("qc") or {}).get("verdict")}
    open_ = [r for r in mine if r.get("state") in B.PROCESSING_UNDECIDED_STATES]
    if not open_:
        return {"state": "none"}
    # never offered for approval (c8-a): a curve whose QC says it is not a usable spectrum
    offered = [r for r in open_ if not unusable(r)]
    if not offered:
        return {"state": "unusable", "result_id": B.processing_id(open_[-1]), "reasons": unusable(open_[-1]),
                "verdict": (open_[-1].get("qc") or {}).get("verdict")}
    open_ = offered
    # THE LATEST undecided result is the one an approval would name. With NO output file `decide --decision approve`
    # refuses it outright; with files but no normalised spectrum an approval supplies no series. Either way: no curve.
    latest = open_[-1]
    files = (latest.get("outputs") or {}).get("files") or ()
    roles = ("athena_normalized",) + SPECTRUM_ROLES
    qc = latest.get("qc") or {}
    return {"state": "curve" if any(f.get("role") in roles for f in files) else "no_curve", "result_id": B.processing_id(latest),
            "no_output_file": not files, "no_retry": reprocess_cannot_help(latest), "verdict": qc.get("verdict"),
            "reasons": list(qc.get("reasons") or ()) or sorted({i.get("skip_reason") for i in latest.get("inputs") or () if i.get("skip_reason")})}


def _unasked(bundle: Mapping, group: Mapping, path: str, report: Mapping) -> dict:
    """A field the composer requires for ``group`` that no open question asks: why, and the command that settles it."""
    gid = group["group_id"]
    runs = [r for r in bundle["runs"] if r["run_key"] in set(group.get("member_run_keys") or ())]
    rids = {r["run_id"] for r in runs}
    objs = [o for o in list(bundle["candidates"]) + list(bundle["missing_values"])
            if _fills(o.get("target_field_path"), path) and (o.get("run_id") in rids or o.get("run_id") is None)]
    held = [o.get("candidate_id") or o.get("value_id") for o in objs]
    reject = f'isaac bundle decide <bundle_dir> --target {gid} --decision reject --by "<your name>"'
    beamtime = [o for o in objs if o.get("run_id") is None]
    own = [o for o in objs if o.get("run_id") is not None
           and (B.is_answer_slot(o) or o.get("value_state") in (B.STATE_SCIENTIST_CONFIRMED, *B.FILL_STATES))]
    if beamtime and own:
        # c7-r MED-2: A BEAMTIME TARGET AND A RUN'S OWN ANSWER (an answer slot, or the run's own target). `--target` on
        # the beamtime one would rewrite every group of the beamtime; the group's own answer is changed through the
        # beamtime question for THIS group, or the beamtime question is answered again (for every group)
        qid = _beamtime_question_id(bundle, path, objs)
        if qid:
            differ = any(d.get("path") == path for d in report.get("disagreements") or ())
            why = (("the confirmed values for it differ inside this group: " if differ else "")
                   + "this group's own answer and the beamtime-wide answer both reach it, so the composer fills it only "
                   "when they agree")
            return {"path": path, "answerable": True, "reason": why, "targets": len(held), "question_id": qid,
                    "command": (f"isaac bundle decide <bundle_dir> --question {qid} --only group:{gid} --decision correct "
                                f'--value <value> --by "<your name>"   # this group only; or answer question {qid} '
                                "again without --only, which reaches every group of the beamtime")}
    if held:
        why = ("the confirmed values for it differ inside this group, so the composer fills nothing"
               if any(d.get("path") == path for d in report.get("disagreements") or ()) else
               "every value the import holds for it is already answered (e.g. rejected), or its answer cannot go into the record")
        more = f"   # and the same for {', '.join(held[1:4])}{'…' if len(held) > 4 else ''}" if len(held) > 1 else ""
        return {"path": path, "answerable": True, "reason": why, "targets": len(held),
                "command": f'isaac bundle decide <bundle_dir> --target {held[0]} --decision correct --value <value> --by "<your name>"{more}'}
    if runs and not any(r.get("run_candidate") for r in runs):
        kinds = sorted({str(r.get("source_type")) for r in runs if r.get("source_type")})
        why = (f"every run of this group is marked not a measurement run (run_candidate false"
               + (f"; source type {', '.join(kinds)}" if kinds else "")
               + f": e.g. a reference standard, an alignment or a calibration scan), so the import asks nothing about "
               f"{path} for it and there is nothing an answer could be stored on")
    else:
        why = f"the import holds no value for {path} and asks no question about it here, so no answer can fill it"
    return {"path": path, "answerable": False, "reason": why,
            "command": reject + "   # if it should not become a record; this build cannot fill this field for it"}


def _beamtime_question_id(bundle: Mapping, path: str, objs: Sequence[Mapping]) -> str | None:
    """The id of the question that asks ``path`` once for the whole beamtime: the one an answer slot among ``objs``
    names, else the (answered or open) question whose experiment scope lists a beamtime-level one of them."""
    for o in objs:
        qid = B.answer_slot_question(o) if "value_id" in o else None
        if qid:
            return qid
    ids = {o.get("candidate_id") or o.get("value_id") for o in objs if o.get("run_id") is None}
    ids |= {cf["conflict_id"] for cf in bundle.get("conflicts") or () if cf.get("candidate_id") in ids}
    for q in consolidate(bundle, include_answered=True, explain_counter=False)["questions"]:
        if q["kind"] not in VALUE_KINDS or q.get("informational"):
            continue
        experiment = set((q.get("per_scope_targets") or {}).get("experiment") or ())
        if any(_fills(field, path) and experiment.intersection(tids) & ids for field, tids in _value_paths(q)):
            return q["question_id"]
    return None


def _stated_candidate_ids(report: Mapping) -> list[str]:
    """The candidates whose values a group's stated-potential warnings print (``records.potential_warning_text``:
    the first three ``stated`` potentials, each a file-name literal and the volts it was read as)."""
    from .records import STATED_POTENTIAL_WARNING

    return [x["candidate_id"] for w in report.get("warnings") or () if w.get("code") == STATED_POTENTIAL_WARNING
            for x in (w.get("stated") or ())[:3] if x.get("candidate_id")]


def minimum_exposures(minimum: Mapping | None) -> list[tuple[str, str]]:
    """``[("candidate", id)]`` for every candidate whose value the minimum's texts state (``values_shown_from``)."""
    return [("candidate", cid) for cid in (minimum or {}).get("values_shown_from") or ()]


def _recommended(report: Mapping, usable: Sequence[tuple], gid: str) -> list[dict]:
    """For each of the composer's stated-potential warnings for group ``gid`` (``records``: the file names state a
    potential the record will not carry), the open question to answer for it — RECOMMENDED, never blocking —
    with the warning, its command made the question's (:func:`scoped_answer_command`), as ``why``."""
    from .records import IN_SITU_WARNING, STATED_POTENTIAL_WARNING, potential_warning_text

    out = []
    # c12-q: a field the composer REQUIRES (a confirmed set-point held back until its scale is answered) is asked in
    # the minimum's blocking ``questions``, never also recommended as "not blocking"
    required = set(_answer_missing(report))
    for w in report.get("warnings") or ():
        # r6h review LOW 3: an in-situ warning's fields are filtered one by one (``each``): a required electrolyte name
        # never hides the cell type and control mode it also names
        if w.get("code") not in (STATED_POTENTIAL_WARNING, IN_SITU_WARNING) or (not w.get("fields") and w["needs"] in required):
            continue
        if w.get("fields") and not [f for f in w["fields"] if f["path"] not in required]:
            continue
        # BOTH STEPS when the warning names two (no set-point read and no scale): one recommendation each, the
        # warning's text (with both commands made the questions') as the why of each. r6h H3: an in-situ record's
        # warning names each field it lacks (``fields``): one step each.
        each = [f for f in w.get("fields") or () if f["path"] not in required]
        steps = ([(f["path"], f.get("targets") or (), i) for i, f in enumerate(each)] if w.get("fields") else
                 [(w[need], w.get(tkey) or (), ckey) for need, tkey, ckey in
                  [("needs", "targets", "command")] + ([("also_needs", "also_targets", "also_command")] if w.get("also_needs") else [])])
        cmds, hits = {}, []
        for path, targets, ckey in steps:
            wanted = set(targets)
            hit = next(((q, field) for _, q, field, _, _ in usable
                        if field == path and wanted.intersection(dict(_value_paths(q)).get(field, ()))), None)
            hits.append((path, hit))
            if hit is not None:
                cmds[ckey] = scoped_answer_command(hit[0], hit[1], gid)
        if w.get("fields"):
            cmds = {"fields": [{**f, "command": cmds.get(i, f["command"])} for i, f in enumerate(each)]} if cmds else {}
        why = potential_warning_text({**w, **cmds}) if cmds else w["text"]
        for need, hit in hits:
            if hit is None:
                out.append({"question_id": None, "fields": [need], "only": None, "blocking": False, "why": why})
                continue
            q, field = hit
            # c10-m: ONE entry per question (both steps of one question are its fields), its why said once
            same = next((r for r in out if r["question_id"] == q["question_id"] and r["why"] == why), None)
            if same is not None:
                if field not in same["fields"]:
                    same["fields"].append(field)
                continue
            pst = q.get("per_scope_targets") or {}
            out.append({"question_id": q["question_id"], "fields": [field],
                        "only": f"group:{gid}" if f"group:{gid}" in pst and len(pst) > 1 else None, "blocking": False,
                        "why": why})
    return out


def minimum_answers_for_one_group(payload: Mapping, bundle: Mapping, scope: str | None = None,
                                  bundle_dir: Path | None = None, reports: Mapping[str, Mapping] | None = None) -> dict | None:
    """The fewest answers that stand between one record group and export, judged by THE RECORD COMPOSER
    (:func:`compositions`: the missing-required list ``build-records`` and ``validate`` report): for each field the
    composer lists as missing for the group that only an answer supplies, ONE open question that fills it
    (``questions``, each with the ``--only`` scope to answer it at), or — when no question asks it — an
    ``unasked_required`` item with why and the command that settles it; plus the decisions that group still needs:
    confirming it (unless a scientist already did) and approving its processing result (unless one is approved;
    :data:`NOT_PROCESSED_YET` when it has none yet, so there is nothing to approve).
    A decision already made is never named again. So answering exactly ``questions`` (at their ``only`` scope) and
    ``plus_decisions`` leaves the group with nothing missing.

    A group with NOTHING left here (no field missing, confirmed, its processing approved) is not "the nearest": it
    is counted in ``groups_with_nothing_left`` and the nearest group that still needs something is named. When none
    does, ``group_id`` is ``None`` and the statement says so.

    ``scope`` ``group:<id>`` (``bundle questions --scope``) names THAT group, never another; any other
    scope (``experiment``, a run) is not one group and leaves the choice open.

    A group no answer or approval can complete — the processing protocol does not apply to it, its processing
    result has no curve (e.g. QC ``too_few_common_points``) or is not a usable spectrum (c8-r: QC ``no_edge``,
    ``edge_step_implausible``, ``post_edge_not_at_1``), none of its runs lists a scan (:func:`scanless_groups`,
    before ``isaac process`` has recorded it as ``no_scans``), or a required field nothing can be stored on (no
    measurement run) — is never offered as "the nearest" while another exists, and one whose curve FAILED QC only
    after every group without one. When only such groups are left, ``blocked`` says why, never "approve its
    processing result". ``bundle_dir`` lets the composer read the approved processing files (a changed file then
    shows as what is missing); without it only the answer-supplied fields are composed.

    ``reports``: the reports :func:`consolidate` composed for this same, unchanged bundle (its
    ``compositions_out``), reused instead of composing every live group again. They read no processing file, which
    changes nothing used here except for a group with an approved processing result (its curve, QC status and
    outputs): with ``bundle_dir`` such a group, and any group the reports lack, is composed again here."""
    blocked = processing_blocked_groups(bundle)
    wanted = scope[len("group:"):] if isinstance(scope, str) and scope.startswith("group:") else None
    live = [g for g in live_groups(bundle) if wanted is None or g["group_id"] == wanted]
    if not live:
        return None
    scanless = scanless_groups(bundle, live)
    if reports is None:
        reports = compositions({**bundle, "record_groups": live}, bundle_dir)
    else:
        again = [g for g in live if g["group_id"] not in reports
                 or (bundle_dir is not None and _curve(bundle, g["group_id"])["state"] in ("approved", "taken"))]
        reports = {**{g["group_id"]: reports[g["group_id"]] for g in live if g["group_id"] in reports},
                   **(compositions({**bundle, "record_groups": again}, bundle_dir) if again else {})}
    # INDEXED once: (composer path, the groups each (question, field) reaches, or every group via a beamtime target)
    asks: list[tuple[str, dict, str, set, bool]] = []
    for q in payload["questions"]:
        if q["kind"] not in VALUE_KINDS or q.get("informational"):
            continue
        pst = q.get("per_scope_targets") or {}
        for field, ids in _value_paths(q):
            mine = set(ids)
            groups = {sc[len("group:"):] for sc, tids in pst.items() if sc.startswith("group:") and mine.intersection(tids)}
            asks.append((_composer_path(field), q, field, groups, bool(mine.intersection(pst.get("experiment", ())))))
    # ...and which of them each group can use (in that order): every beamtime-wide one, plus its own
    everywhere: list[int] = []
    asks_of: dict[str, list[int]] = {}
    for i, (_, _, _, groups, anywhere) in enumerate(asks):
        if anywhere:
            everywhere.append(i)
        else:
            for owner in groups:
                asks_of.setdefault(owner, []).append(i)
    best = None
    done: list[str] = []
    warned_done: list[str] = []
    stated_done: list[str] = []
    for n, g in enumerate(live):
        gid = g["group_id"]
        rep = reports[gid]
        chosen: dict[str, dict] = {}
        unasked: list[dict] = []
        usable = [asks[i] for i in sorted(everywhere + asks_of.get(gid, []))]
        because = _required_because(rep)
        for path in _answer_missing(rep):
            options, seen = [], set()
            for cpath, q, field, _, _ in usable:
                if (cpath == path or cpath.startswith(path + ".")) and q["question_id"] not in seen:
                    seen.add(q["question_id"])
                    options.append((not q["blocking"], bool(q.get("deferred")), q["scope"] != "experiment", q, field))
            if not options:
                unasked.append(_unasked(bundle, g, path, rep))
                continue
            *_, q, field = min(options, key=lambda o: o[:3])
            pst = q.get("per_scope_targets") or {}
            entry = chosen.setdefault(q["question_id"], {
                "question_id": q["question_id"], "fields": [],
                # answer it for THIS group: an experiment-scope question's other groups need not be answered now
                "only": f"group:{gid}" if q["scope"] == "experiment" and f"group:{gid}" in pst and "experiment" not in pst else None,
                **({"deferred": True} if q.get("deferred") else {})})
            if entry["only"] and "ai_suggestion" not in entry and (led := led_by_scope(q, entry["only"])) is not q:
                # c10-m: answered for THIS group, so the AI suggestion read for its runs is named (the question's own
                # text leads with the one read for the most runs)
                entry["ai_suggestion"] = _ai_sentence(_scoped_ai(led["hints"])).strip()
            entry["fields"].append(field if q["kind"] == "optional_values" else path)
            if path in because:
                # a CONDITIONAL requirement (an object the record carries requires this member; c12-q: a confirmed
                # set-point that goes in only beside its scale): why, said, and the command that answers it
                entry.setdefault("required_because", {})[path] = because[path]
                entry.setdefault("command", scoped_answer_command(q, field, gid))
        plus, hard, soft = [], [], None
        if not B.group_builds_record(g):  # 1.23.0 (DEC-101): a clean group the rule took is not asked
            plus.append("confirm the group")
        curve = _curve(bundle, gid)
        if gid in blocked:
            hard.append(f"{B.NO_PROTOCOL_COVERS} ({blocked[gid]}); this group cannot become a complete record until one does")
        elif curve["state"] == "none" and gid in scanless:
            # never "approve its processing result": there is no scan to process, so no result can ever be made
            # (`isaac process` records it as not applicable, no_scans). The same rule as `bundle list groups`.
            hard.append("none of its runs lists a scan, so there is nothing to process and no processing result can be "
                        "made: it cannot become a complete record as it stands; reject the group if it is not a measurement "
                        f'(`isaac bundle decide <bundle_dir> --target {gid} --decision reject --by "<your name>"`)')
        elif curve["state"] == "no_curve":
            # never "approve its processing result": with no output file `decide` refuses that approval, and without a
            # normalised spectrum it would supply no series. The real steps are named instead.
            pid = curve["result_id"]
            no_retry = curve.get("no_retry", False)  # r5f L1: its scans share too few points and no other scan has more
            hard.append(f"its processing result {pid} has no curve ("
                        + ("no output file" if curve["no_output_file"] else "no normalised spectrum")
                        + f"; QC {curve['verdict'] or 'not run'}{': ' + ', '.join(curve['reasons']) if curve['reasons'] else ''}), "
                        "so there is nothing to approve: "
                        + ("reject the result "
                           f'(`isaac bundle decide <bundle_dir> --target {pid} --decision reject --by "<your name>"`); '
                           "processing again cannot add points the scans do not have; or reject the group if it is not a measurement "
                           if no_retry else
                           "reject the result or mark it needs_changes "
                           f'(`isaac bundle decide <bundle_dir> --target {pid} --decision reject|needs_changes --by "<your name>"`) '
                           "and re-run `isaac process`, or reject the group if it is not a measurement ")
                        + f'(`isaac bundle decide <bundle_dir> --target {gid} --decision reject --by "<your name>"`)')
        elif curve["state"] == "unusable":
            # c8-r: never "approve its processing result": `decide` refuses to approve a curve that is not a usable
            # spectrum (and an older approval of one composes nothing). The steps records.processing_remedy names.
            from .mutations import reprocess_command

            pid, why = curve["result_id"], ", ".join(curve["reasons"])
            steps = (f'reject it or mark it needs_changes (`isaac bundle decide <bundle_dir> --target {pid} --decision '
                     f'reject|needs_changes --by "<your name>"`) and re-process the group with a setting the scientist '
                     f"chooses ({reprocess_command(gid)}), then approve the new result if its curve is usable; or reject "
                     f'the group if it is not a measurement (`isaac bundle decide <bundle_dir> --target {gid} --decision '
                     f'reject --by "<your name>"`)')
            hard.append(f"its approved processing result {pid} is not a usable spectrum (QC fails {why}), so nothing "
                        f"from it goes into the record: withdraw the approval — {steps}"
                        if curve.get("approved") else
                        f"its processing result {pid} is not offered for approval: its QC fails {why}, so its curve is "
                        f"not a usable spectrum: {steps}")
        elif curve["state"] == "taken":
            # 1.23.0 (DEC-101): a clean curve the rule took supplies the record's curve; when it still leaves a part
            # missing (no processing time on record for its E0), the scientist's approval is what supplies it
            struct = [m for m in rep.get("missing_required") or () if m.get("from") != FROM_AN_ANSWER]
            if struct:
                plus.append("approve its processing result")
        elif curve["state"] == "approved":
            struct = [m for m in rep.get("missing_required") or () if m.get("from") != FROM_AN_ANSWER]
            if bundle_dir is not None and struct:
                from .records import processing_remedy

                plus.append(f"processing: {processing_remedy(rep.get('processing') or {})}")
        elif curve["state"] == "none" and gid not in scanless:
            # never "approve its processing result" when there is none to approve: the group has scans but no
            # undecided result — none was ever made (no `isaac process` yet), or every one it had is rejected
            mine = [r for r in bundle.get("processing_results") or ()
                    if r.get("group_id") == gid and not B.processing_not_applicable(r)]
            if not mine:
                plus.append(NOT_PROCESSED_YET)
            else:
                from .mutations import reprocess_command

                plus.append(f"re-process it: every processing result it has is rejected ({reprocess_command(gid)})")
        elif gid not in scanless:
            plus.append("approve its processing result")
            if curve.get("verdict") == "fail":
                soft = f"its processing QC verdict is fail ({', '.join(curve['reasons']) or 'no reason given'})"
        cannot = [u for u in unasked if not u["answerable"]]
        if cannot:
            hard.append(f"{', '.join(u['path'] for u in cannot)}: {cannot[0]['reason']}")
        need = len(chosen) + sum(1 for u in unasked if u["answerable"])
        warned = _recommended(rep, usable, gid)
        stated = _stated_candidate_ids(rep) if warned else []
        if not need and not plus and not hard and wanted is None:
            done.append(gid)
            for r in warned:  # r6h H3: each why once, also when one warning recommends several questions
                if r["why"] not in warned_done:
                    warned_done.append(r["why"])
            stated_done += stated
            continue
        # c-e2e: among groups that need as many answers, a SAMPLE group comes before a reference or alignment group
        # (measured: a real BL4-3 beamtime named an alignment scan "the nearest group to a record")
        rank = (bool(hard), soft is not None, need + len(plus), (g.get("role") or "sample") != "sample", n)
        if best is None or rank < best["rank"]:
            best = {"rank": rank, "group_id": gid, "need": need, "plus": plus, "questions": list(chosen.values()),
                    "unasked": unasked, "hard": hard, "soft": soft, "missing": [m["path"] for m in list(rep.get("missing_required") or ()) + _companions_missing(rep)],
                    "recommended": warned, "stated": stated}
    if best is None:
        if not done:
            return None
        return {"group_id": None, "blocking_questions": 0, "plus_decisions": [], "groups_with_nothing_left": len(done),
                "statement": (f"{len(done)} record group(s) have no blocking question and no decision left here (confirmed, "
                              "processing approved): run `isaac bundle build-records`, `validate` and `export`."),
                **({"warnings": warned_done[:_HINTS_PER_QUESTION], "warnings_total": len(warned_done),
                    # the candidates whose parser values these warnings state: a page showing them records each
                    # as an exposure first (c7-r MED-4)
                    "values_shown_from": sorted(set(stated_done))} if warned_done else {})}
    out = {"group_id": best["group_id"], "blocking_questions": best["need"], "plus_decisions": best["plus"],
           "questions": best["questions"], "unasked_required": best["unasked"],
           "missing_required_now": best["missing"],
           "basis": "records.compose_group: the missing-required list build-records and validate report"}
    if best["recommended"]:
        # NOT BLOCKING, NOT COUNTED in blocking_questions: the record exports without it, but without the condition
        # its file names state (records: the stated-potential warning)
        out["recommended"] = best["recommended"]
        out["warnings"] = list(dict.fromkeys(r["why"] for r in best["recommended"]))  # each sentence once
        # the candidates whose parser values (a file-name literal, the volts it was read as) the warnings state: a
        # page or command showing them records each as an exposure first (c7-r MED-4)
        out["values_shown_from"] = sorted(set(best["stated"]))
    counter = next((q for q in payload["questions"] if q["kind"] == "naming_counter_positions" and q.get("order_critical")
                    and not q.get("deferred")), None)  # "I don't know" (defer) is an answer: never asked again first
    if counter is not None and not any(g.get("status") == B.STATE_SCIENTIST_CONFIRMED for g in live_groups(bundle)):
        # r2-a M3: NAMED BEFORE ANY GROUP IS CONFIRMED, not counted (it blocks no record): a regroup keeps decided
        # groups, so an answer given after a confirmation can no longer join them
        out["answer_first"] = {
            "question_id": counter["question_id"], "kind": counter["kind"],
            "why": ("Answer the counter question before confirming any group: it decides which runs are repeats of one "
                    "measurement, and a regroup keeps decided groups, so an answer given after a group is confirmed can "
                    "no longer join it."),
            "answer_command": counter["answer_command"]}
    if best["hard"]:
        out["blocked"] = "; ".join(best["hard"])
    if best["soft"]:
        out["processing_qc"] = best["soft"]
    if blocked:
        out["groups_without_an_applicable_processing_protocol"] = len(blocked)
    if done:
        out["groups_with_nothing_left"] = len(done)
    if wanted is not None:
        out["scope"] = scope
    return out


# --- a condition a run's file names or scan headers state that no candidate holds (c8-b) ----------------------------
#: A SCAN HEADER comment token that states a potential, with the scale written onto it (``0.5Vrhe``, ``-0.6V_RHE``,
#: ``500mV``). Only RECOGNISES the statement, to warn that the record will not carry it: nothing is read as a value.
_HEADER_POTENTIAL_TOKEN = re.compile(
    r"^(?P<v>(?:m|n|neg|minus|-|\+)?\d+(?:[p.]\d+)?m?V)(?:_?(?:vs)?_?(?P<scale>RHE|SHE|NHE|SCE|Ag/?AgCl|Hg/?HgSO4|Hg/?HgO|MSE))?$",
    re.IGNORECASE)
#: c8-r: each reference-electrode scale a header token may write, in ITS OWN spelling (``Hg/HgO``, never ``HG/HGO``).
_SCALE_SPELLING = {"rhe": "RHE", "she": "SHE", "nhe": "NHE", "sce": "SCE", "mse": "MSE",
                   "ag/agcl": "Ag/AgCl", "agagcl": "Ag/AgCl", "hg/hgo": "Hg/HgO", "hghgo": "Hg/HgO",
                   "hg/hgso4": "Hg/HgSO4", "hghgso4": "Hg/HgSO4"}
#: c8-r: the largest size (volts) a scan-header token with NO scale written onto it is taken to state a potential
#: at: an electrode potential is a few volts at most, while a header's ``800V``, ``1500V`` or ``12V`` is a detector
#: bias or a supply. A token with a scale (``12V_RHE``) is taken whatever its size.
HEADER_POTENTIAL_MAX_V = 3.0
#: A file-name token that states open circuit (no set-point is applied): ``OCV``, ``OCP``.
_OPEN_CIRCUIT_TOKEN = re.compile(r"^OC[VP]$", re.IGNORECASE)
CONTROL_MODE_PATH = "context.electrochemistry.control_mode"


def _token_volts(literal: str) -> float | None:
    """The volts a potential token's own spelling writes (``m600mV`` -0.6, ``0p5V`` 0.5, ``0.5Vrhe`` 0.5), used ONLY
    to say whether a file name and a scan header state the same potential. Never stored, never a value."""
    m = re.match(r"^(?P<sign>m|n|neg|minus|-|\+)?(?P<num>\d+(?:[p.]\d+)?)(?P<unit>m?V)", literal, re.IGNORECASE)
    if m is None:
        return None
    number = float(m.group("num").replace("p", ".").replace("P", "."))
    if m.group("unit").lower() == "mv":
        number /= 1000.0
    return -number if (m.group("sign") or "").lower() in ("m", "n", "neg", "minus", "-") else number


def header_potential(token: str) -> dict | None:
    """``{"literal", "scale"}`` when a SCAN HEADER comment token states a potential, else ``None`` (c8-r). A token
    with a scale written onto it (``0.5Vrhe``, ``0.1V_vs_Hg/HgO``) states one; a token with none only at the size a
    potential can have (|V| <= :data:`HEADER_POTENTIAL_MAX_V`) and not in brackets: ``800V``, ``12V``, ``5v`` or a
    parenthesised ``(1.2V)`` (a device's setting beside its name) are not. The scale keeps its own spelling. Only
    RECOGNISES the statement, for a warning: nothing is read as a value. r1d: a whole comment LINE is read by
    :func:`header_comment_readings` alone; this token rule names the scale a file-name token writes."""
    bare = token.strip(",;")
    bracketed = bare != bare.strip("()")
    bare = bare.strip("()")
    m = _HEADER_POTENTIAL_TOKEN.match(bare)
    if m is None:
        return None
    scale = _SCALE_SPELLING.get((m.group("scale") or "").lower())
    if scale is None:
        volts = _token_volts(bare)
        if bracketed or volts is None or abs(volts) > HEADER_POTENTIAL_MAX_V:
            return None
    return {"literal": bare, "scale": scale}


#: The reference-electrode scales the record's ``potential_scale`` takes (the official schema's enum), each
#: in the schema's spelling: a scale outside it (NHE, MSE) is kept as written and proposes no scale.
POTENTIAL_SCALES = ("RHE", "SHE", "Ag/AgCl", "SCE", "Hg/HgO", "Hg/HgSO4")
SCALE_PATH = "context.electrochemistry.potential_scale"


# --- THE COMMENT RULE'S GRAMMAR (r1d): a value only where a whole SEGMENT of the line is written plainly ------------
#
# A comment line is free text a scientist typed at the beamline. Patching a reader of free text against each
# misreading still left confidently wrong values (``1e-3 M KCl`` as 3 M, ``NiFe - 1.55 V`` as -1.55 V, ``eta = 300
# mV`` as a set-point), so the rule is a WHITELIST: the line is split into segments (:func:`comment_segments`), and
# a value is offered only where a whole segment is one statement in a strict grammar (a set-point, a pH, an
# electrolyte) and nothing else in the line can make it a different quantity. Every other line that mentions the
# field gives a candidate with NO value that quotes the line: the scientist says the value.

#: where a comment line splits into segments: ``,`` ``;`` ``|`` and runs of two or more spaces
_SEGMENT_SEPARATOR = re.compile(r"\s*[,;|]\s*|\s{2,}")
#: a segment that ENDS in a number standing alone (``-0``, ``pH 1``, ``1``): a separator after it with no space
#: before the next digit, or of spaces only, may be a comma decimal or a digit group (``-0,3 V``, ``pH 1,3``,
#: ``1  000 mV``), so neither side is read (``pH 1.3, 0.1 M HClO4`` is two statements)
_ENDS_IN_A_NUMBER = re.compile(r"(?:^|[^\w.])[-+\u2212\u2013]?[\d.]*\d$")
#: the scales a set-point segment may name after ``vs``, in the spelling the warnings use (only
#: :data:`POTENTIAL_SCALES` is proposed as the record's scale)
_SCALE_NAMES = {s.casefold(): s for s in (*POTENTIAL_SCALES, "NHE", "MSE", "Li/Li+")}
_SCALES = "|".join(re.escape(s) for s in sorted(_SCALE_NAMES.values(), key=len, reverse=True))
#: A SET-POINT segment, the whole of it: an optional label (``E``, ``E =``, ``E:``, ``potential``, ``potential:``,
#: ``held at``, ``at``, ``@``); a sign written onto the number (``+``, ``-``, U+2212, an en dash); a plain decimal
#: (``0.3``, ``.3``); ``V`` or ``mV``; and an optional scale (``vs RHE``, ``vs. Ag/AgCl``, ``versus SCE``, ``(RHE)``,
#: a bare ``RHE``).
_SETPOINT_SEGMENT = re.compile(
    r"(?:(?:E|potential)(?:\s*[=:]\s*|\s+)|held\s+at\s+|at\s+|@\s*)?"
    r"(?P<sign>[-+\u2212\u2013])?(?P<num>\d+(?:\.\d+)?|\.\d+)\s?(?P<unit>(?-i:mV|V|mv|v))"
    rf"(?:\s*(?:vs\.?|versus)\s*(?P<vs>{_SCALES})|\s*\((?P<paren>{_SCALES})\)|\s+(?P<bare>RHE))?",
    re.IGNORECASE)
#: a POTENTIAL-LIKE number anywhere in a line: one with a voltage unit (``V``, ``mV``, ``kV``, ``µV``) or a sign
#: (``-0.5``, ``± 0.01``). A set-point is offered only when its own number is the line's only one.
_POTENTIAL_LIKE = re.compile(r"(?<![\w.])(?P<sign>[-+\u2212\u2010-\u2015\u00b1~]\s?)?(?:\d+(?:[.,]\d+)?|[.,]\d+)"
                             r"(?P<unit>\s*(?:[kmu\u00b5\u03bc]?V|mv|v(?![a-z])))?")
#: words that say a line's potential may not be the one held during the scan (open circuit, a half-wave, onset or
#: over-potential, a step, amplitude or difference, a rate or a Tafel slope, a sweep, a current or galvanostatic
#: control, what came before or after, an offset, bias or gain, an iR drop, an edge, a cell voltage, a range, and a
#: reference electrode: ``RE: 3.5 M KCl, -0.4 V``)
_SETPOINT_CONTEXT = re.compile(
    r"(?i:OC[PV]|open[\s_-]*circuit|(?<![a-z])rest|E\s*(?:1/2|\u00bd)|onset|overpotential|(?<![a-z])eta(?![a-z])"
    r"|\u03b7|\u0394|(?<![a-z])delta|(?<![a-z])step|amplitude|(?<![a-z])rate|/\s*s(?![a-z])"
    r"|(?<![a-z])s\s*\^?\(?\s*[-\u2212\u207b]\s*[1\u00b9]|(?<![a-z])dec|tafel|(?<![a-z])(?:cv|lsv|cp)(?![a-z])"
    r"|(?<![a-z])sweep|(?<![a-z])scan|galvano|chronopot|(?<![a-z])current|(?<![a-z])pre|(?<![a-z])post"
    r"|(?<![a-z])(?:before|after|then|to|from)(?![a-z])|(?<![a-z])prior|(?<![a-z])activat|(?<![a-z])condition"
    r"|ex[\s_-]*situ|offset|(?<![a-z])bias|(?<![a-z])gain|(?<![a-z])amp|(?<![a-z])ir(?![a-z])|(?<![a-z])drop|edge"
    r"|cell|->|\u2192|(?<![a-z])ref(?:erence)?(?![a-z]))|(?<![A-Za-z])(?:dE|mA|RE)(?![a-z])")
#: any voltage a line writes (``-0.3 V``, ``0.5Vrhe``, ``300mV``): the line MENTIONS a potential
_VOLTS_MENTIONED = re.compile(r"\d\s*(?:m?V|mv|v(?![a-z]))")
#: A SLIT SIZE ``A x B`` (:func:`dimension_spans`): two unsigned numbers joined by ``x``, ``X``, ``\u00d7`` or ``*``,
#: one marked with the axis letter ``v`` (vertical) and the other ``h`` (horizontal), in either order and either case,
#: AND either a length unit (mm, um, \u00b5m, cm) right after it (``slits= 1v x 3H mm``, ``1 v x 3 h um``) or a slit,
#: beam or spot word earlier in its own segment (no ``,`` ``;`` ``|`` between) with nothing but a separator after it (``slits 1v x 3h, -0.3 V vs RHE``,
#: ``beam 3x1 (1 v x 3 H)``). Its ``1v`` is a SIZE, never a potential mention and never a set-point. Everything else
#: is doubtful and keeps the reading the build before gave (a mention, no value: the scientist is asked): no axis
#: letter on the other side (``0.6 V x 2 cycles``, ``10 x 1 mV``, ``1V x 3 mm``, ``3 x 1v``), an hour (``-0.3 V x 2h``,
#: ``0.5 V x 1 h``, ``chrono 0.9V x 2h``), a sign, a potential's label before it (``pot``, ``E =``, ``held at``), or
#: no unit and no slit word (``1 V x 3 H`` alone).
_DIM_NUMBER = r"(?:\d+(?:\.\d+)?|\.\d+)"
_DIMENSION = re.compile(
    rf"(?<![\w.]){_DIM_NUMBER}\s*(?P<a>[vVhH])(?![A-Za-z])?"
    rf"\s*\)?\s*[xX\u00d7*]\s*\(?\s*{_DIM_NUMBER}\s*(?P<b>[vVhH])(?![A-Za-z])"
    r"(?:\s*(?P<unit>mm|um|\u00b5m|cm)(?![A-Za-z]))?")
#: a potential's label right before a product (``pot 0.3 V x 1h``, ``E = 1v x 3h``): the product is doubtful
_DIMENSION_LABEL_BEFORE = re.compile(r"(?i:(?<![a-z])(?:pot(?:ential)?|held|hold|at|E)\s*[=:]?\s*\(?\s*|@\s*)$")
_DIMENSION_SIGN_BEFORE = re.compile(r"[-+\u2212\u2013]\s*\(?\s*$")
_DIMENSION_WORD_BEFORE = re.compile(r"(?i)(?<![a-z])(?:slits?|beam|spot)")
_DIMENSION_CLEAN_END = re.compile(r"\s*(?:$|[,;|)\]])")


def dimension_spans(text: str) -> list[tuple[int, int]]:
    """``[(start, end)]`` of every slit size (:data:`_DIMENSION`) in ``text``: unsigned, one side ``v`` and the other
    ``h``, no potential's label before it, and a length unit after it or a slit / beam / spot word before it in the
    same segment (then ending at a separator). Its numbers are sizes, so no part of it is a potential. Nothing else is listed: a doubtful
    product keeps the reading it had."""
    text = str(text or "")
    out = []
    for m in _DIMENSION.finditer(text):
        before = text[:m.start()]
        if ({m.group("a").casefold(), m.group("b").casefold()} != {"v", "h"} or _DIMENSION_SIGN_BEFORE.search(before)
                or _DIMENSION_LABEL_BEFORE.search(before)):
            continue
        segment = re.split(r"[,;|]", before)[-1]  # the word must be in the product's OWN segment ('beam on; 0.5 V x 2h')
        if m.group("unit") or (_DIMENSION_WORD_BEFORE.search(segment) and _DIMENSION_CLEAN_END.match(text, m.end())):
            out.append(m.span())
    return out


def _without_dimensions(text: str) -> str:
    """``text`` with every :func:`dimension_spans` span blanked to ``#`` (same length, no new separator)."""
    for start, end in dimension_spans(text):
        text = text[:start] + "#" * (end - start) + text[end:]
    return text


#: A pH segment, the whole of it: ``pH 1.3``, ``pH=12.5``, ``pH7``
_PH_SEGMENT = re.compile(r"pH\s*=?\s*(?P<v>\d{1,2}(?:\.\d+)?)")
_PH_MENTIONED = re.compile(r"(?<![A-Za-z])pH(?![a-z])")
#: a pH range or a comma decimal anywhere in the line (``pH 6.8-7.2``, ``pH 7 to 10``, ``pH 1,3``)
_PH_RANGE = re.compile(r"pH\s*[=:]?\s*\d+(?:\.\d+)?(?:,\d|\s*(?:[-\u2010-\u2015\u2212~]|to(?![a-z]))\s*\d)")
#: words that say a line's concentration may be a reference electrode's filling, a salt bridge, a standard, a
#: precursor or one part of a mixture, not the electrolyte (``salt bridge 3 M KCl``, ``Ag/AgCl 3M KCl``)
_ELECTROLYTE_CONTEXT = re.compile(
    r"(?i:Ag\s*/\s*AgCl|(?<![a-z])SCE(?![a-z])|Hg\s*/\s*Hg|(?<![a-z])ref|bridge|junction|filling|(?<![a-z])inner"
    r"|(?<![a-z])outer|standard|(?<![a-z])sat(?:\.|urated|(?![a-z]))|precursor|additive|(?<![a-z])and(?![a-z]))"
    r"|\+|(?<![A-Za-z])RE(?![A-Za-z])")
#: why a field a line mentions gives no value (the reading's ``why``)
HEADER_UNREAD_WHY = "not written in a form ISAAC reads exactly"
#: L1: why a line that also writes a slit size (:func:`dimension_spans`) gives no potential value
HEADER_SIZE_WHY = "the line also writes a size (such as 1v x 3h), so no potential is read from it"
#: what a line that mentions a field is said to mention, per field (:func:`header_unread_text`)
_HEADER_MENTIONS = {
    "context.electrochemistry.potential_setpoint_V": "a potential",
    "context.electrochemistry.pH": "a pH",
    "context.electrochemistry.electrolyte.name": "an electrolyte",
    "context.electrochemistry.electrolyte.concentration_M": "an electrolyte concentration",
}


def comment_segments(line: str) -> list[tuple[str, bool]]:
    """``[(segment, readable)]`` of a comment line: its text split at :data:`_SEGMENT_SEPARATOR`, each stripped. A
    segment beside a separator that has a number standing alone before it and a digit after it (``-0,3``, ``pH
    1,3``, ``1  000``) is NOT readable: the separator may be a comma decimal or a digit group."""
    text = str(line or "").strip()
    parts, seps, at = [], [], 0
    for m in _SEGMENT_SEPARATOR.finditer(text):
        parts.append(text[at:m.start()])
        seps.append(m.group(0))
        at = m.end()
    parts.append(text[at:])
    readable = [bool(p) for p in parts]
    for i, sep in enumerate(seps):
        joined = not sep[-1].isspace() or not sep.strip()  # ``1,3`` or ``1  000``; never ``pH 7, 10 mM``
        if joined and _ENDS_IN_A_NUMBER.search(parts[i]) and parts[i + 1][:1] in ".0123456789":
            readable[i] = readable[i + 1] = False
    return [(p, ok) for p, ok in zip(parts, readable) if p]


def header_setpoint(segment: str) -> dict | None:
    """``{"literal", "scale", "volts"}`` when ``segment`` is, as a whole, a set-point (:data:`_SETPOINT_SEGMENT`), else
    ``None``. ``scale`` is the one named, in :data:`_SCALE_NAMES`' spelling, or ``None``; with none named the size
    must be one a potential can have (|V| <= :data:`HEADER_POTENTIAL_MAX_V`): ``5 V`` alone is no set-point."""
    m = _SETPOINT_SEGMENT.fullmatch(segment.strip())
    if m is None:
        return None
    volts = Decimal(m.group("num")) / (1000 if m.group("unit").lower() == "mv" else 1)
    if m.group("sign") not in (None, "+"):
        volts = -volts
    written = m.group("vs") or m.group("paren") or m.group("bare")
    scale = _SCALE_NAMES[written.casefold()] if written else None
    if scale is None and abs(volts) > Decimal(str(HEADER_POTENTIAL_MAX_V)):
        return None
    return {"literal": segment.strip(), "scale": scale, "volts": float(volts) + 0.0}


def header_comment_readings(line: str) -> list[dict]:
    """What ONE scan-header comment line states for the record's fields (rule ``bundle.XDC_COMMENT_RULE_ID``):
    ``[{"path", "value", "literal", "unit"}]``, ``literal`` the WHOLE line (what the scientist checks the value
    against). Each becomes a candidate that NEEDS REVIEW, never a confirmed value. No gas is read (no write route).

    r1d, A WHITELIST: a value is offered only where a whole segment (:func:`comment_segments`) is one plain statement
    and the line gives no reason to doubt it —

    * the set-point (volts) and its scale: a segment :func:`header_setpoint` reads, the line's only potential-like
      number (:data:`_POTENTIAL_LIKE`), and none of :data:`_SETPOINT_CONTEXT`'s words in the line (OCP, onset, eta,
      a step, a rate, a sweep, galvanostatic, pre-/post-, then, an offset, a cell, a range, ...); the scale only
      when it is one the record takes (:data:`POTENTIAL_SCALES`); and no slit size in the line
      (:func:`dimension_spans`: ``slits= 1v x 3H mm``, whose ``1v`` is a size);
    * the pH: a segment ``pH 1.3`` / ``pH=1.3``, the line's only pH, with no range or comma decimal after it;
    * the electrolyte name and concentration (mol/L): the line's one segment ``template.electrolyte_statement``
      reads (the template's own grammar), the line's only concentration, and none of :data:`_ELECTROLYTE_CONTEXT`'s
      words (a reference, a bridge, a filling, a standard, ``+``, ``and``).

    A field the line MENTIONS (a voltage, ``pH``, a concentration) and gives no value for is a reading with NO
    value, ``ambiguous`` and ``why``: the scientist says the value. A number inside a slit size
    (:func:`dimension_spans`: ``slits= 1v x 3H mm``) is not a mention."""
    from .template import (_CONCENTRATION_IN_NAME, ELECTROLYTE_CONC_PATH, ELECTROLYTE_NAME_PATH, PH_PATH, POTENTIAL_PATH,
                           electrolyte_statement)

    text = str(line or "").strip()
    segments = [seg for seg, readable in comment_segments(text) if readable]
    out: list[dict] = []

    def unread(path: str, unit: str | None, why: str = HEADER_UNREAD_WHY) -> None:
        out.append({"path": path, "value": None, "literal": text, "unit": unit, "ambiguous": True, "why": why})

    stated = [got for seg in segments if (got := electrolyte_statement(seg)) is not None]
    if (len(stated) == 1 and len(list(_CONCENTRATION_IN_NAME.finditer(text))) == 1
            and _ELECTROLYTE_CONTEXT.search(text) is None):
        out.append({"path": ELECTROLYTE_NAME_PATH, "value": stated[0]["name"], "literal": text, "unit": None})
        out.append({"path": ELECTROLYTE_CONC_PATH, "value": stated[0]["concentration_M"], "literal": text, "unit": "M"})
    elif _CONCENTRATION_IN_NAME.search(text):
        unread(ELECTROLYTE_NAME_PATH, None)
        unread(ELECTROLYTE_CONC_PATH, "M")
    phs = [m for seg in segments if (m := _PH_SEGMENT.fullmatch(seg)) is not None]
    if len(phs) == 1 and len(_PH_MENTIONED.findall(text)) == 1 and _PH_RANGE.search(text) is None:
        out.append({"path": PH_PATH, "value": float(phs[0].group("v")), "literal": text, "unit": None})
    elif _PH_MENTIONED.search(text):
        unread(PH_PATH, None)
    pots = [got for seg in segments if (got := header_setpoint(seg)) is not None]
    like = sum(1 for m in _POTENTIAL_LIKE.finditer(text) if m.group("sign") or m.group("unit"))
    sized = bool(dimension_spans(text))
    if len(pots) == 1 and like == 1 and _SETPOINT_CONTEXT.search(text) is None and not sized:
        pot = pots[0]
        out.append({"path": POTENTIAL_PATH, "value": pot["volts"], "literal": text, "unit": "V", "scale": pot["scale"],
                    "segment": pot["literal"]})
        if pot["scale"] in POTENTIAL_SCALES:
            out.append({"path": SCALE_PATH, "value": pot["scale"], "literal": text, "unit": None})
    elif _VOLTS_MENTIONED.search(_without_dimensions(text) if sized else text):
        unread(POTENTIAL_PATH, "V", HEADER_SIZE_WHY if sized else HEADER_UNREAD_WHY)
    return out


def header_potentials_in_line(line: str) -> list[dict]:
    """``[{"literal", "scale", "volts"}]``: the potential a scan-header comment LINE states, for the warnings of a
    line no candidate holds (``stated_potentials_beyond_candidates``). The set-point :func:`header_comment_readings`
    reads (``literal`` its segment, ``-0.3 V vs RHE``; ``scale`` as named; ``volts`` ONLY to compare statements), or,
    for a line that mentions a potential it reads no value from, the whole line with no scale and no volts."""
    from .template import POTENTIAL_PATH

    got = next((r for r in header_comment_readings(line) if r["path"] == POTENTIAL_PATH), None)
    if got is None:
        return []
    if got["value"] is None:  # r3a H2: what it mentions, to compare only
        return [{"literal": got["literal"], "scale": None, "volts": None, "mentions": header_potential_mentions(line)}]
    return [{"literal": got["segment"], "scale": got["scale"], "volts": got["value"]}]


#: r3a H2: a potential a comment line MENTIONS, for COMPARISON only: a number with ``V`` or ``mV`` and an optional
#: scale written onto it or after ``vs`` (``0Vrhe``, ``0.5Vrhe``, ``-0.6 V_RHE``, ``-300 mV vs RHE``, ``0.5 V vs.
#: Ag/AgCl``). ``kV`` / ``µV`` are not potentials, and a word glued onto the unit (``5 Volts``) is not one. r3c MED-1:
#: never the tail of another number: an exponent (``1e-3 V``, ``x10^3 V``) or a comma decimal (``1,5 V``).
_POTENTIAL_MENTION = re.compile(
    r"(?<![\w.^])(?<!\d,)(?P<sign>[-+\u2212\u2013])?(?<![eE][-+\u2212])(?<!\^[-+\u2212])(?<!\d,)"
    r"(?P<num>\d+(?:\.\d+)?|\.\d+)\s*(?P<unit>mV|mv|V|v)"
    rf"(?:\s*(?:(?:vs\.?|versus)\s*|[_/(]\s*)?(?P<scale>{_SCALES})(?![A-Za-z])\)?|(?![A-Za-z]))", re.IGNORECASE)
#: r3c MED-1: a mention that is a RATE (``5 mV/s``, ``10 mV s-1``, ``mV s^-1``, ``mV·s``), not a potential
_MENTION_RATE_AFTER = re.compile(r"\s*(?:/\s*(?:s|min)(?![a-z])|s\s*\^?\s*[-\u2212]\s*1|[\u00b7\u22c5*]\s*s(?![a-z]))",
                                 re.IGNORECASE)
#: r3c MED-1: the words that make a voltage next to them something other than the set-point held: a detector's (PMT,
#: HV, gain, bias), an amplitude, an over-potential (eta, η), open circuit (OCP, OCV) or a rate. "Next to" is the word
#: right before the number (``PMT 900V``, ``eta = 300 mV``, ``OCP (0.95 V)``) or right after it (``50mV amplitude``,
#: ``1 V gain``, ``0.3V OCP``).
_MENTION_CONTEXT_WORDS = (r"amplitude|PMT|HV|gain|detector|bias|eta|\u03b7|over-?potential|OC[PV]|rate")
_MENTION_CONTEXT_BEFORE = re.compile(rf"(?:(?<![A-Za-z])(?:{_MENTION_CONTEXT_WORDS})|\u03b7)\s*(?:[=:~(]|of|at|is)?\s*\(?\s*$",
                                     re.IGNORECASE)
_MENTION_CONTEXT_AFTER = re.compile(rf"^\s*\)?\s*(?:(?:{_MENTION_CONTEXT_WORDS})(?![A-Za-z])|\u03b7)", re.IGNORECASE)
#: r3c MED-1: a mention larger than this, with no scale written onto it, is a supply or a detector setting
MENTION_MAX_V = 5.0
#: where a mention's QUOTE (the text around it, as written) stops: a space or a segment separator
_QUOTE_STOP = " \t,;|"


def _mention_quote(text: str, start: int, end: int) -> str:
    """The whole written token(s) a mention sits in (``(0.95 V)``, ``E=0.3V``), so it is never quoted cut short."""
    while start > 0 and text[start - 1] not in _QUOTE_STOP:
        start -= 1
    while end < len(text) and text[end] not in _QUOTE_STOP:
        end += 1
    return text[start:end].strip()


def header_potential_mentions(line: str) -> list[dict]:
    """``[{"literal", "quote", "scale", "volts"}]``: EVERY potential a comment line mentions
    (:data:`_POTENTIAL_MENTION`), in line order, ``literal`` as matched (``0Vrhe``) and ``quote`` the written token(s)
    around it. r3a H2: what a line the whitelist reads NO value from (``Sample A in 1M KOH 0Vrhe``) still says about
    the potential, so a file name (``m600mV``) or a typed value that differs is warned, never silently written. ONLY
    to compare: never a value, never offered, never stored as one; a line with several mentions keeps them all and
    none is picked. r3c MED-1: a voltage that is no set-point is not a mention: a rate (:data:`_MENTION_RATE_AFTER`),
    one beside a detector, amplitude, over-potential, open-circuit or rate word (:data:`_MENTION_CONTEXT_WORDS`), or
    one over :data:`MENTION_MAX_V` with no scale; nor is a number inside a slit size (:func:`dimension_spans`:
    ``slits= 1v x 3H mm``; a doubtful product such as ``3 x 1v`` or ``0.5 V x 1 h`` is still a mention)."""
    text = str(line or "")
    out = []
    sizes = dimension_spans(text)
    for m in _POTENTIAL_MENTION.finditer(text):
        if any(start < m.end() and m.start() < end for start, end in sizes):
            continue
        if (_MENTION_RATE_AFTER.match(text, m.end()) or _MENTION_CONTEXT_BEFORE.search(text[:m.start()])
                or _MENTION_CONTEXT_AFTER.search(text[m.end():])):
            continue
        volts = Decimal(m.group("num")) / (1000 if m.group("unit").lower() == "mv" else 1)
        if m.group("sign") not in (None, "+"):
            volts = -volts
        scale = _SCALE_NAMES[m.group("scale").casefold()] if m.group("scale") else None
        if scale is None and abs(volts) > Decimal(str(MENTION_MAX_V)):
            continue
        out.append({"literal": m.group(0).strip(), "quote": _mention_quote(text, m.start(), m.end()), "scale": scale,
                    "volts": float(volts) + 0.0})
    return out


def mentions_said(mentions: Sequence[Mapping]) -> str:
    """How a line's mentions are said: ``'0Vrhe'``, ``'0.5 V' and '1.6 V vs RHE'``."""
    lits = [repr(m["literal"]) for m in mentions]
    return lits[0] if len(lits) == 1 else ", ".join(lits[:-1]) + " and " + lits[-1]


def header_unread_text(path: str, line: str, locator: Any, relative_path: Any) -> str:
    """What a candidate with no value from a comment line says (r1d): the line, where it is, what it mentions, and
    that the scientist states the value."""
    where = str(locator or "").replace("line:", "line ")
    sizes = dimension_spans(line) if path == "context.electrochemistry.potential_setpoint_V" else []
    beside = ""
    if sizes:  # L1: the true cause: the line also writes a slit size, whose `v` is no volt
        text = str(line or "")
        beside = (" beside a size it writes (" + ", ".join(_quoted(text[a:b]) for a, b in sizes)
                  + ", whose v is an axis, not volts), so no potential is read from it")
    return (f"the comment line {_quoted(line)}" + (f" ({where} of {relative_path})" if where and relative_path else "")
            + f" mentions {_HEADER_MENTIONS.get(path, 'this field')}{beside}; ISAAC does not read a value from free "
            "text it cannot parse exactly; tell me the value held during this scan, or say it isn't stated")


def _generic_member_runs(bundle: Mapping, member_ids: set) -> list[Mapping]:
    """The member runs a GENERIC run reader found (an SSRL XDC scan set, ...): the engine's own runs carry their
    file-name potentials as candidates already (``records._stated_potentials``)."""
    return [r for r in bundle.get("runs") or () if r.get("run_id") in member_ids and (r.get("reader") or {}).get("reader_id")]


def _name_tokens(run: Mapping) -> list[str]:
    return [t for t in re.split(r"[_\s]+", str(run.get("stem") or run.get("label") or "")) if t]


def stated_potentials_beyond_candidates(bundle: Mapping, member_ids: set) -> list[dict]:
    """Each potential a member run's FILE NAME or SCAN HEADER comment states where no candidate holds it (a run a
    generic reader found, e.g. ``…_m600mV_096`` and header line ``… 0Vrhe``), shaped like
    ``records._stated_potentials``' items (``read_as_V`` None: nothing is read from it) plus ``stated_in`` (``file
    name`` or ``scan header``), ``locator``, ``run_id`` and the ``scale`` the header writes onto it. Each literal
    once per place, in run order. Warnings and counts only: no candidate, no value."""
    from .records import _POTENTIAL_TOKEN

    out: list[dict] = []
    seen: set[tuple[str, str]] = set()
    runs = _generic_member_runs(bundle, member_ids)
    run_ids = {r["run_id"] for r in runs}
    # c16b: a header line a set-point candidate already holds (``bundle.XDC_COMMENT_RULE_ID``) is stated by that candidate
    held = {(c.get("run_id"), e.get("relative_path"), e.get("locator")) for c in bundle.get("candidates") or ()
            if c.get("run_id") in run_ids and B.is_header_comment_candidate(c)
            and c.get("target_field_path") == "context.electrochemistry.potential_setpoint_V" for e in c.get("evidence") or ()}
    headers: dict[str, list[Mapping]] = {}
    for e in bundle.get("extended_context") or ():
        # c16-r: the comment rule's own lines (9-12; line 8, COMMENTS1, is not one)
        if (e.get("run_id") in run_ids and B.is_xdc_comment_line(e.get("concept"), e.get("locator"))
                and isinstance(e.get("raw_literal"), str) and (e["run_id"], e.get("relative_path"), e.get("locator")) not in held):
            headers.setdefault(e["run_id"], []).append(e)
    # a name token a candidate holds (``suggestions.NAME_POTENTIAL_RULE_ID``) is stated by that candidate
    named = {(c.get("run_id"), e.get("literal_value")) for c in bundle.get("candidates") or ()
             if c.get("run_id") in run_ids and c.get("target_field_path") == "context.electrochemistry.potential_setpoint_V"
             for e in c.get("evidence") or () if str(e.get("locator") or "").startswith("filename token")}
    for r in runs:
        first = next((sc.get("relative_path") for sc in r.get("scans") or () if sc.get("relative_path")), None)
        found = [("file name", tok, first, "file name", None, _token_volts(tok))
                 for tok in _name_tokens(r) if _POTENTIAL_TOKEN.match(tok) and (r["run_id"], tok) not in named]
        for e in headers.get(r["run_id"], ()):
            for got in header_potentials_in_line(e["raw_literal"]):  # `-0.3 V vs RHE` as well as `0.5Vrhe`
                found.append(("scan header", got["literal"], e.get("relative_path"), e.get("locator"), got["scale"], got["volts"]))
        for where, lit, rel, locator, scale, volts in found:
            if (r["run_id"], where + lit) in seen:
                continue
            seen.add((r["run_id"], where + lit))
            out.append({"literal": lit, "relative_path": rel, "candidate_id": None, "read_as_V": None, "value_state": None,
                        "stated_in": where, "locator": locator, "run_id": r["run_id"], "volts": volts,
                        **({"scale": scale} if scale else {})})
    # one item per literal and place across the group's runs (the text names a few; a group of 16 scans is one run)
    first_of: dict[tuple[str, str], dict] = {}
    for s in out:
        first_of.setdefault((s["stated_in"], s["literal"]), s)
    runs_of: dict[tuple[str, str], list[str]] = {}
    for x in out:
        runs_of.setdefault((x["stated_in"], x["literal"]), []).append(x["run_id"])
    return [{**s, "runs": runs_of[key]} for key, s in first_of.items()]


def stated_potential_notes(w: Mapping) -> str:
    """What a stated-potential warning adds about the potentials scan HEADERS state (c8-b): that a header states
    one, the scale written onto it (not read as a value), and every run whose file name and scan header state
    DIFFERENT potentials (``…_m600mV`` with ``0Vrhe``), named so the scientist decides which is right. ``""`` when
    the warning has no header statement."""
    stated = list(w.get("stated") or ())
    header = [s for s in stated if s.get("stated_in") == "scan header"]
    if not header:
        return ""
    scales = sorted({s["scale"] for s in header if s.get("scale")})
    lits = list(dict.fromkeys(stated_literal(s) for s in header))
    held = all(s.get("candidate_id") for s in header)  # c16b: the comment rule's candidates hold the lines
    read = held and any(s.get("read_as_V") is not None for s in header)  # r1d: a value, read from a plain form
    withheld = held and not read and any(s.get("withheld") for s in header)  # 1.16.0: plain, but not offered
    text = (f" {', '.join(lits[:3])}{', …' if len(lits) > 3 else ''} {'is' if len(lits) == 1 else 'are'} written in the "
            "scan header (a comment line), not the file name"
            + ((f", with the scale ({', '.join(scales)})" if scales else "")
               + "; read from that free-text line, the set-point" + (" and the scale" if scales else "")
               + " need your review (confirm or correct)" if read else
               "; its value is not offered (the file name writes another number, or the line is possibly an earlier "
               "run's), so the set-point is asked: the value held during the scan" if withheld else
               "; no value is read from that free-text line (not written in a plain form), so the set-point is asked: "
               "the value held during the scan" if held else
               f", with the scale ({', '.join(scales)}); no reader reads the set-point or the scale from it, so both "
               "are asked" if scales else "") + ".")
    by_run: dict[str, dict[str, list[tuple[str, str | None, float | None]]]] = {}
    for s in stated:
        # the volts each statement writes (c16-r: a header statement's literal is its whole comment line, so its volts
        # come with it; a file-name token's are its own spelling's)
        volts = s["volts"] if "volts" in s else _token_volts(s["literal"])
        for rid in s.get("runs") or ([s["run_id"]] if s.get("run_id") else []):
            by_run.setdefault(rid, {}).setdefault(s.get("stated_in") or "", []).append((stated_literal(s), s.get("scale"), volts))
            for m in s.get("mentions") or () if volts is None else ():
                # r3a H2: what a line read with NO value mentions (``0Vrhe``), each compared, none picked
                by_run[rid].setdefault("mentions", []).append((repr(m.get("quote") or m["literal"]), m.get("scale"), m["volts"]))
    differ, scales_differ = [], []
    for rid, places in by_run.items():
        names, heads = places.get("file name") or [], places.get("scan header") or []
        nv = {v for _, _, v in names if v is not None}
        hv = {v for _, _, v in heads if v is not None}
        odd = [x for x in places.get("mentions") or () if nv and round(x[2], 9) not in {round(v, 9) for v in nv}]
        if odd:
            # said plainly by what each writes: never "a potential" both state
            heads = list(dict.fromkeys(odd))
            said = (f"{rid}: the scan header writes {'/'.join(dict.fromkeys(lit for lit, _, _ in heads))}, "
                    f"the file name writes {'/'.join(dict.fromkeys(lit for lit, _, _ in names))}")
        elif not (nv and hv) or nv & hv:
            continue
        else:
            said = (f"{rid}: file name {'/'.join(dict.fromkeys(lit for lit, _, _ in names))}, "
                    f"scan header {'/'.join(dict.fromkeys(lit for lit, _, _ in heads))}")
        name_scales, head_scales = {sc for _, sc, _ in names}, {sc for _, sc, _ in heads}
        if name_scales == head_scales and None not in name_scales:
            # THE SAME NAMED SCALE: two numbers for one potential, a real disagreement
            differ.append(f"{said}; both on {written_scales(name_scales)}")
        else:
            # c8-r / c16-r M3: a scale missing on either side, or two scales: m600mV (no scale) and 0Vrhe may be ONE
            # potential written on two scales, so never "different potentials", never "disagree"
            scales_differ.append(f"{said} (file name: {written_scales(name_scales)}; scan header: {written_scales(head_scales)})")
    if differ:
        text += (f" The file name and the scan header state different potentials for {len(differ)} run(s) "
                 f"({'; '.join(differ[:3])}" + ("; …" if len(differ) > 3 else "") + "): ask the scientist which is right; "
                 "neither is used.")
    if scales_differ:
        text += (f" The file name and the scan header write different numbers for {len(scales_differ)} run(s) "
                 f"({'; '.join(scales_differ[:3])}" + ("; …" if len(scales_differ) > 3 else "")
                 + "), and nothing says both are on one scale: ask which applies; neither is used.")
    return text


def stated_literal(s: Mapping) -> str:
    """How a stated potential's literal is said in a warning: a scan header's in quotes (c16-r: it is the whole comment
    line the value was read from, ``'100mM NaClO4 -0.3 V vs RHE'``), a file-name token as it is (``m150mV``)."""
    return repr(s["literal"]) if s.get("stated_in") == "scan header" else str(s["literal"])


def written_scales(scales) -> str:
    """The reference scales a source writes, as said in a warning: ``RHE``, ``Ag/AgCl/RHE``, or ``no scale``."""
    named = sorted(sc for sc in scales if sc)
    return "/".join(named) if named else "no scale"


def open_circuit_warnings(bundle: Mapping, group: Mapping, member_ids: set, fields: Mapping) -> list[dict]:
    """A WARNING (never a refusal) for a group whose generic runs' FILE NAMES state open circuit (``OCV``) while its
    record carries no control mode: the condition that defines the record would be silently absent, and nothing
    tells it apart from a group measured under a set-point. The command is the control mode's open question's
    (``records.with_question_commands``). Warnings only: no value is read from the name."""
    from .records import STATED_POTENTIAL_WARNING

    if CONTROL_MODE_PATH in fields:
        return []
    stated, seen = [], set()
    for r in _generic_member_runs(bundle, member_ids):
        first = next((sc.get("relative_path") for sc in r.get("scans") or () if sc.get("relative_path")), None)
        for tok in _name_tokens(r):
            if _OPEN_CIRCUIT_TOKEN.match(tok) and tok not in seen:
                seen.add(tok)
                stated.append({"literal": tok, "relative_path": first, "candidate_id": None, "read_as_V": None,
                               "value_state": None, "stated_in": "file name", "run_id": r["run_id"]})
    if not stated:
        return []
    targets = [o.get("candidate_id") or o.get("value_id") for o in list(bundle["candidates"]) + list(bundle["missing_values"])
               if o.get("target_field_path") == CONTROL_MODE_PATH and o.get("run_id") in member_ids
               and o.get("value_state") in (B.STATE_MISSING, B.STATE_NEEDS_REVIEW, B.STATE_CANDIDATE_EXTRACTED)]
    command = (f'isaac bundle decide <bundle_dir> --target {targets[0]} --decision correct --value open_circuit --by "<your name>"'
               if targets else f"isaac bundle questions <bundle_dir> --scope group:{group['group_id']}   # answer {CONTROL_MODE_PATH} there")
    w = {"code": STATED_POTENTIAL_WARNING, "group_id": group["group_id"], "path": CONTROL_MODE_PATH,
         "needs": CONTROL_MODE_PATH, "stated": stated, "answered_V": [], "targets": targets, "command": command,
         "open_circuit": True}
    return [{**w, "text": open_circuit_text(w)}]


def open_circuit_text(w: Mapping) -> str:
    lits = "; ".join(s["literal"] + (f" in {s['relative_path']}" if s.get("relative_path") else "") for s in w["stated"][:3])
    return (f"the file names state open circuit ({lits}) but the record will not carry it until the control mode is "
            f"confirmed (open_circuit, if that is what was done; no set-point applies then): {w['command']}")


def stated_subject(w: Mapping) -> str:
    """Who states the potential a warning names: the file names (as before c8-b), only the scan headers, or both."""
    stated = list(w.get("stated") or ())
    header = [s.get("stated_in") == "scan header" for s in stated]
    # c10-m: a potential written in a scan header is never said to be the file name's
    return ("the scan headers state" if header and all(header) else
            "the file names and scan headers state" if any(header) else "the file names state")


def stated_opening(w: Mapping, lits: str) -> str:
    """How a stated-potential warning opens: ``<who> state a potential (<lits>) but the record will not carry it``.
    r3a H2: when a header line read with no value MENTIONS a potential its file name does not write (``0Vrhe`` beside
    ``m600mV``), "state a potential" would read as agreement: they "write different potentials" instead, and the
    notes (:func:`stated_potential_notes`) say which."""
    if _mentions_differ(list(w.get("stated") or ())):
        return f"the file names and scan headers write different potentials ({lits}), so the record carries none"
    return f"{stated_subject(w)} a potential ({lits}) but the record will not carry it"


def _mentions_differ(stated: Sequence[Mapping]) -> bool:
    """Whether a run's value-less header line mentions a potential its file name does not write (r3a H2)."""
    names: dict[str, set] = {}
    for s in stated:
        if s.get("stated_in") != "scan header" and (v := s["volts"] if "volts" in s else _token_volts(s["literal"])) is not None:
            for rid in s.get("runs") or ([s["run_id"]] if s.get("run_id") else []):
                names.setdefault(rid, set()).add(round(v, 9))
    return any(names.get(rid) and round(m["volts"], 9) not in names[rid]
               for s in stated if s.get("stated_in") == "scan header" and s.get("volts") is None
               for m in s.get("mentions") or () for rid in s.get("runs") or ([s["run_id"]] if s.get("run_id") else []))


def _move_outside_optional_targets(buckets: dict, bundle: Mapping, group_of: Mapping[str, str], add,
                                   answered_out: set | None = None) -> None:
    """c8-b: an OPTIONAL value of a run no live record group holds (its group rejected, merged or split, or never
    grouped) is asked in THAT RUN's own optional question, never inside an experiment- or group-scope question a
    live group answers (a template's Campaign Info answer filled the live runs, and the question went on listing
    facility_name for 19 rejected alignment runs). That run question is counted under ``outside_live_groups``.
    IDS DO NOT CHANGE OR DISAPPEAR: a question whose targets are ALL outside keeps them (and its id); only a
    question that keeps at least one target gives the others up. A run's question it moves to may be new.

    ``answered_out`` (:func:`consolidate`): a question that moves its OPEN targets only because its answered ones keep
    it (the plain payload, without the answered ones, keeps them and stays open) is noted ``("open", id, field)``."""
    run_of_value = {m["value_id"]: m["run_id"] for m in bundle["missing_values"]}
    for key, q in list(buckets.items()):
        scope, kind, _path, _partition = key
        if kind != "optional_values" or scope.startswith("run:"):
            continue
        out_ids = [t["id"] for t in q["targets"]
                   if t["kind"] == "missing_value" and run_of_value.get(t["id"]) is not None
                   and run_of_value[t["id"]] not in group_of]
        if not out_ids or len(out_ids) == len(q["targets"]):
            continue
        moving = set(out_ids)
        field_of = {tid: f for f, ids in q["fields"].items() for tid in ids}
        if answered_out is not None:
            open_ids = {t["id"] for t in q["targets"] if t["id"] not in answered_out}
            if open_ids and open_ids <= moving:
                qid = _qid(scope, kind, _partition or "")
                answered_out.update(("open", qid, field_of.get(tid)) for tid in open_ids)
        again_of = {a["target"]["id"]: a for a in q["asked_again"] if (a.get("target") or {}).get("id") in moving}
        q["targets"] = [t for t in q["targets"] if t["id"] not in moving]
        q["target_keys"] = {(t["kind"], t["id"]) for t in q["targets"]}
        q["asked_again"] = [a for a in q["asked_again"] if (a.get("target") or {}).get("id") not in moving]
        q["fields"] = {f: kept for f, ids in q["fields"].items() if (kept := [i for i in ids if i not in moving])}
        q["per_scope_targets"] = {s: kept for s, ids in q["per_scope_targets"].items()
                                  if (kept := [i for i in ids if i not in moving])}
        still = {run_of_value.get(t["id"]) for t in q["targets"] if t["kind"] == "missing_value"}
        q["runs"] = {r for r in q["runs"] if r in still}
        for tid in out_ids:
            rid = run_of_value[tid]
            again = again_of.get(tid)
            if again is not None:
                again = {k: v for k, v in again.items() if k != "field"}
            add((f"run:{rid}", "optional_values", None, None), kind="optional_values", path=None, partition=None,
                target={"kind": "missing_value", "id": tid}, run_id=rid, scope=f"run:{rid}", blocking=None,
                field=field_of.get(tid), again=again)


# --- slice 5f (DEC-105): every condition that holds a group back has a question with an id ----------------------------

#: The id prefix of a group's OWN question (a problem only a decision on the group settles: confirm, split or reject).
HELD_GROUP_PREFIX = "held-"


def held_groups(bundle: Mapping, payload: Mapping) -> list[dict]:
    """Slice 5f (finding: a group held back by a condition no listed question named): each PROPOSED record group no rule
    took and no decision settled, with every reason it is held and, for each, the question that settles it — its id
    (``question_id``: a question of ``payload``, a merge candidate's id, or ``held-<group id>`` for a problem only a
    decision on the group settles) and the command that answers it. Pure."""
    by_target: dict[tuple[str, str], Mapping] = {}
    counter_q = None
    for q in payload.get("questions") or ():
        if q.get("kind") == "naming_counter_positions" and not q.get("informational"):
            counter_q = q
        for t in q.get("targets") or ():
            by_target.setdefault((str(t.get("kind")), str(t.get("id"))), q)
    status_of = B._decisions_by_target([d for d in bundle.get("scientist_decisions") or ()
                                        if d.get("decision") in B.GROUP_STATUS_DECISIONS])
    by_id = {q["question_id"]: q for q in payload.get("questions") or ()}
    cannot = cannot_export_reasons(bundle, not_a_measurement_groups(bundle))
    counter_open = B.naming_question_open(bundle, regroup_only=True)
    merges = B.open_merge_counts(bundle)
    dups = B.deduced_duplicate_runs(bundle)
    from .grouping import deduction_joined_groups

    joined = deduction_joined_groups(bundle)
    dup_conflict: dict[str, str] = {}  # run id -> its duplicate-file-number conflict
    for cf in bundle.get("conflicts") or ():
        if cf.get("kind") == "duplicate_legacy_number":
            for rid in cf.get("run_ids") or ():
                dup_conflict.setdefault(rid, cf.get("conflict_id"))
    out = []
    for g in bundle.get("record_groups") or ():
        gid = g.get("group_id")
        if g.get("status") != "proposed" or B.taken_rule(g) or status_of.get(("record_group", gid)) is not None:
            continue
        problems = B.group_problems(bundle, g, counter_open=counter_open, open_merges=merges, duplicate_runs=dups,
                                    joined=joined)
        mine = {r.get("run_id") for r in bundle.get("runs") or () if r.get("run_key") in set(g.get("member_run_keys") or ())}
        rows = []
        own = []
        own_readings: list[dict] = []
        for p in problems:
            if "counter question" in p and counter_q is not None:
                rows.append({"reason": p, "question_id": counter_q["question_id"],
                             "answer_command": counter_q.get("answer_command"), "first": True})
            elif "sources disagree" in p:
                for cf in B.group_condition_conflicts(bundle, g):
                    q = by_target.get(("conflict", str(cf.get("conflict_id")))) if cf.get("conflict_id") else None
                    # slice 5f: every hold shows both readings and where each came from
                    shown = {"readings": cf.get("witnesses") or [{"value": v, "from": []} for v in cf["readings"]]}
                    if q is not None:
                        rows.append({"reason": f"{p}: {cf['condition']}", "question_id": q["question_id"],
                                     "answer_command": q.get("answer_command"), **shown})
                    else:
                        own.append(f"{p}: {cf['condition']}")
                        own_readings.append({"condition": cf["condition"], **shown})
            elif "is also used for another run" in p and any(
                    (q := by_target.get(("conflict", str(dup_conflict.get(rid))))) is not None for rid in mine):
                cid = next(dup_conflict[rid] for rid in sorted(mine) if rid in dup_conflict
                           and by_target.get(("conflict", str(dup_conflict[rid]))) is not None)
                q = by_target[("conflict", str(cid))]
                rows.append({"reason": p, "question_id": q["question_id"], "answer_command": q.get("answer_command")})
            elif "open merge question" in p:
                for mc in bundle.get("merge_candidates") or ():
                    if mc.get("status") == "proposed" and gid in (mc.get("group_ids") or ()):
                        ids = list(mc.get("group_ids") or ())
                        rows.append({"reason": p, "question_id": mc.get("merge_candidate_id"),
                                     "answer_command": (
                                         f"isaac bundle decide <bundle_dir> --target {ids[0]} --decision merge "
                                         f"--merge-with {' '.join(ids[1:])} --by \"<your name>\"  &&  isaac bundle group "
                                         f"<bundle_dir> --regroup   # or keep them apart: isaac bundle decide <bundle_dir> "
                                         f"--target {mc.get('merge_candidate_id')} --decision keep_apart --by \"<your name>\"")})
            else:
                own.append(p)
        if own:
            rows.append({"reason": "; ".join(own), "question_id": f"{HELD_GROUP_PREFIX}{gid}",
                         **({"readings": own_readings} if own_readings else {}),
                         "answer_command": (f"isaac bundle decide <bundle_dir> --target {gid} --decision confirm|reject "
                                            "--by \"<your name>\"   # or split it: --decision split --split-into ... "
                                            f"(`isaac bundle show <bundle_dir> group {gid}` shows it)")})
        if rows:
            entry = {"group_id": gid, "held_by": rows}
            # slice 5f (third fresh session): a group that can never become a record (a reference or alignment group,
            # a run that is not a measurement) is not asked, unless a disagreement in it affects a record
            never = cannot.get(gid) or ("not a sample measurement" if (g.get("role") or "sample") != "sample" else None)
            affects = any(q.get("affects_record") for r in rows for q in [by_id.get(r["question_id"]) or {}]
                          if q.get("kind") == "resolve_conflict")
            if never and not affects:
                entry.update(informational=True, not_asked_because=f"it can never become a record ({never})")
            out.append(entry)
    return out


def held_question_ids(held: Sequence[Mapping]) -> list[str]:
    """The ids of the questions of ``payload`` that hold a group (:func:`held_groups`), the counter question first."""
    first = [r["question_id"] for h in held for r in h["held_by"] if r.get("first") and not h.get("informational")]
    rest = [r["question_id"] for h in held for r in h["held_by"] if not r.get("first") and not h.get("informational")]
    return list(dict.fromkeys(first + rest))
