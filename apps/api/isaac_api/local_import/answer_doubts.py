"""Answers worth a check: an answer a scientist gave that this beamtime's own files say otherwise about. Stdlib only.

WHY
===

A scientist sometimes types a wrong answer: a typo, the wrong sample, a date from another trip. ISAAC saves it all the
same (the scientist's word wins: the files can be wrong too), and says once, with the evidence, where the files say
otherwise. Such a finding is a DOUBT (:class:`Doubt`). No doubt refuses, holds or changes an answer, and none affects
whether a record can be built, validated or exported.

Doubts are worked out from the bundle as it is, never stored. They read only the bundle (and, for later checks, the
X-ray tables the repo ships), never the source files again. The checks are deterministic code; Claude only relays them.

WHAT IS NOT A DOUBT
===================

A difference of form only: ``12`` and ``"12.0"``, ``Ir`` and `` ir ``, one instant written in two time zones,
``filter10`` and ``10`` (:func:`same_answer`). An answer equal to one of the readings the files disagree on (the
scientist chose one). A correction of the value the question showed: the scientist saw it and changed it on purpose,
so an answer is compared only with file evidence the question did NOT show.

CHECK 1, ``contradicts_files``
==============================

The answer matches none of the deterministic file readings ISAAC holds for the same fact elsewhere: the other parser
candidates of the same field and run (a correction of a candidate is never compared with the candidate it replaces,
nor with another reading that states the value it showed), the beamtime-level candidates a missing value carries
(``beamtime_context_candidate_ids``), and, for a filter label, the filter the run's record group reads
(:func:`labels.filter_evidence_by_run`). Only a parser value whose own line supports it counts: never a Claude reading, anchored knowledge, a fill, or a parser value a reading says its locator
does not support (``contradicts_locator``).

CHECK 2, ``edge_not_scanned``
=============================

An absorber answer (element and edge) whose edge energy (``readers/xray_tables.py``) lies outside the energy range
this record group was scanned over. The range comes only from evidence the bundle already holds: the energy grid of a
processing result's merge step, and the scanned-edge evidence the import records for the group's runs. Where no range
is known the check does not run, and an edge the table does not hold is not checked.

CHECK 3, ``outside_beamtime_times``
===================================

A start or end time more than a day (:data:`TIME_MARGIN`) before the earliest, or after the latest, time this
beamtime's own files state. The file times are the zoned ``*_utc`` values the parser states with a supporting line of
its own (the same deterministic-evidence rule as check 1); with none, the check does not run.

CHECK 4, ``absorber_not_in_formula``
====================================

A run's material formula (``sample.material.formula``, and ``sample.material.name`` only where the whole name reads
as a formula, :func:`formula_elements`) that does not hold the absorbing element of a record group holding that run. The
material is the scientist's answer, else the value the parser states (never a fill or a Claude reading); the absorber
is the group's latest ``set_absorber``, else the files' suggestion where every witness agrees. A doubt only when at
least one side is the scientist's answer: ISAAC does not set two file values against each other. An absorber the
X-ray table does not hold is not checked. When both sides are answers, the doubt is the same one whichever was given
last: it names the material answer as its target, and its value key names both sides, so a change to either is a new
doubt.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from . import bundle as B

#: one definition, in :mod:`bundle` (the validator reads it too)
DOUBT_KINDS = B.DOUBT_KINDS

_NUMBER = re.compile(r"[-+]?\d+(\.\d+)?([eE][-+]?\d+)?")
#: the evidence a file reading counts on: a parser's own line supporting it
_FILE_METHOD, _FILE_RELATION = "deterministic_parser", "supports"


@dataclass(frozen=True)
class Doubt:
    """One answer worth a check. ``doubt_id`` names kind, target and value (never the evidence): the same doubt about
    the same answer has the same id on every run, and a moved locator does not change it. ``value_key`` is the
    answer's normal form (:func:`value_key`); ``statement`` is the plain sentence said to the scientist. A doubt one
    run of several holds also states ``about`` (the sentence without the run's name) and ``run_words`` (how the run is
    named), so one answer for many runs is said once, naming the runs (:func:`said_lines`)."""

    doubt_id: str
    kind: str
    target: Mapping[str, str]
    value: Any
    value_key: str
    field_path: str | None
    run_ids: tuple[str, ...]
    statement: str
    evidence: tuple[Mapping, ...]
    about: str | None = None
    run_words: str | None = None

    def as_json(self) -> dict:
        """Every field but ``value_key``; tuples as lists; ``about`` and ``run_words`` only when stated."""
        return {"doubt_id": self.doubt_id, "kind": self.kind, "target": dict(self.target), "value": self.value,
                "field_path": self.field_path, "run_ids": list(self.run_ids), "statement": self.statement,
                "evidence": [dict(e) for e in self.evidence],
                **({"about": self.about} if self.about is not None else {}),
                **({"run_words": self.run_words} if self.run_words is not None else {})}


# --- normalisation ------------------------------------------------------------------------------------------------------


def _filter_n(value: Any) -> int | None:
    """The filter number ``value`` states (``labels.filter_number``), or the one number a short text writes."""
    from . import labels as L

    n = L.filter_number(value) if value is not None else None
    if n is None and isinstance(value, str) and len(found := re.findall(r"\d+", value)) == 1:
        n = int(found[0])
    return n


def _instant(value: Any) -> datetime | None:
    """A zoned instant, or ``None`` (a time with no zone is no instant: never assumed UTC)."""
    if not isinstance(value, str):
        return None
    try:
        t = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    return t if t.tzinfo is not None and t.utcoffset() is not None else None


def _number_like(value: Any) -> bool:
    if isinstance(value, bool):
        return False
    return isinstance(value, (int, float)) or (isinstance(value, str) and _NUMBER.fullmatch(value.strip()) is not None)


def _utc_path(path: str | None) -> bool:
    return isinstance(path, str) and path.endswith("_utc")


def same_answer(path: str | None, a: Any, b: Any) -> bool:
    """Whether ``a`` and ``b`` state the same answer at ``path``, whatever their form."""
    from . import labels as L

    if path == L.FILTER_PATH:
        na, nb = _filter_n(a), _filter_n(b)
        return na is not None and na == nb
    if _utc_path(path):
        ta, tb = _instant(a), _instant(b)
        return ta is not None and tb is not None and ta == tb
    if _number_like(a) and _number_like(b):
        return float(a) == float(b)
    if isinstance(a, str) and isinstance(b, str):
        return a.strip().casefold() == b.strip().casefold()
    return json.dumps(a, sort_keys=True, default=str) == json.dumps(b, sort_keys=True, default=str)


def _capped(key: str) -> str:
    """``key``, or, past :data:`bundle.MAX_DOUBT_VALUE_KEY_CHARS` (the most a confirmation keeps), ``"sha256:"`` and the
    first 32 hex characters of its sha256: a doubt on a long answer can still be confirmed, and two long answers of
    one normal form still share a key."""
    if len(key) <= B.MAX_DOUBT_VALUE_KEY_CHARS:
        return key
    return "sha256:" + hashlib.sha256(key.encode("utf-8")).hexdigest()[:32]


def value_key(path: str | None, value: Any) -> str:
    """The normal form of ``value`` at ``path`` as text: answers :func:`same_answer` calls the same share it. A normal
    form longer than a confirmation keeps is stood for by its hash (:func:`_capped`)."""
    from . import labels as L

    if path == L.FILTER_PATH and (n := _filter_n(value)) is not None:
        return str(n)
    if _utc_path(path) and (t := _instant(value)) is not None:
        return t.astimezone(timezone.utc).isoformat()
    if _number_like(value):
        return repr(float(value))
    if isinstance(value, str):
        return _capped(value.strip().casefold())
    return _capped(json.dumps(value, sort_keys=True, default=str))


def doubt_id(kind: str, target: Mapping, value_key: str) -> str:
    raw = json.dumps([kind, target.get("kind"), target.get("id"), value_key])
    return "doubt-" + hashlib.sha256(raw.encode("utf-8")).hexdigest()[:12]


def make_doubt(kind: str, *, target: Mapping, value: Any, value_key: str, field_path: str | None,
               run_ids: Sequence[str], statement: str, evidence: Sequence[Mapping], about: str | None = None,
               run_words: str | None = None) -> Doubt:
    if kind not in DOUBT_KINDS:
        raise ValueError(f"unknown doubt kind {kind!r}")
    if not target.get("kind") or not target.get("id"):
        raise ValueError(f"a doubt names its target's kind and id, got {dict(target)!r}")
    t = {"kind": str(target["kind"]), "id": str(target["id"])}
    value_key = _capped(value_key)   # a composite key (check 4 names both sides) is held to the same bound
    return Doubt(doubt_id=doubt_id(kind, t, value_key), kind=kind, target=t, value=value, value_key=value_key,
                 field_path=field_path, run_ids=tuple(run_ids), statement=statement,
                 evidence=tuple(dict(e) for e in evidence), about=about, run_words=run_words)


# --- the bundle, read once ----------------------------------------------------------------------------------------------


_UNSET = object()


class Index:
    """What the checks read from one bundle, read once: build it once per bundle read and pass it to every check.
    The bundle-wide reads a check needs (the files' time span, the decision log, the absorber answers, the live record
    groups, the runs) are each worked out on first use and kept, so a listing or a write costs one read of each
    whatever the number of answers it checks (final review I-2). An Index describes the bundle as it was when built:
    build a new one after a change."""

    def __init__(self, bundle: Mapping):
        self.bundle = bundle
        self.candidates: dict[str, Mapping] = {}
        #: (field path, run id or None) -> the candidates of that fact
        self.by_fact: dict[tuple[str | None, str | None], list[Mapping]] = {}
        for c in bundle.get("candidates") or ():
            if isinstance(c, Mapping) and c.get("candidate_id"):
                self.candidates[c["candidate_id"]] = c
                self.by_fact.setdefault((c.get("target_field_path"), c.get("run_id")), []).append(c)
        #: candidate id -> the disagreements on it; conflict id -> the disagreement
        self.conflicts_of: dict[str, list[Mapping]] = {}
        self.conflicts: dict[str, Mapping] = {}
        for cf in bundle.get("conflicts") or ():
            if cf.get("candidate_id"):
                self.conflicts_of.setdefault(cf["candidate_id"], []).append(cf)
            if cf.get("conflict_id"):
                self.conflicts[str(cf["conflict_id"])] = cf
        #: the candidates a reading says the parser's own line does not support
        self.suspect = {str(t.get("id")) for i in bundle.get("ai_interpretations") or ()
                        if isinstance(i, Mapping) and i.get("strength") == B.CONTRADICTS_LOCATOR
                        and isinstance(t := i.get("target"), Mapping) and t.get("kind") == "candidate"}
        self._filters: dict[str, dict] | None = None
        self._time_span: Any = _UNSET
        self._answers: _Answers | None = None
        self._absorbers: dict[str, Mapping] | None = None
        self._live: list[Mapping] | None = None
        self._groups_of_key: dict[Any, list[Mapping]] | None = None
        self._runs: dict[str, Mapping] | None = None
        self._suggestions: dict[str, dict] = {}

    @property
    def filters(self) -> dict[str, dict]:
        """``labels.filter_evidence_by_run``, read on first use (it reads the record groups)."""
        if self._filters is None:
            from . import labels as L

            self._filters = L.filter_evidence_by_run(self.bundle)
        return self._filters

    @property
    def time_span(self) -> tuple[tuple[datetime, dict], tuple[datetime, dict]] | None:
        """:func:`file_time_span`, worked out once."""
        if self._time_span is _UNSET:
            self._time_span = file_time_span(self.bundle, self)
        return self._time_span

    @property
    def answers(self) -> _Answers:
        """The decision log as check 4 reads it (:class:`_Answers`), read once."""
        if self._answers is None:
            self._answers = _Answers(self.bundle)
        return self._answers

    @property
    def absorbers(self) -> Mapping[str, Mapping]:
        """``suggestions.absorber_decisions``: each group's latest ``set_absorber``, read once. Never changed in place
        (a check that weighs an answer not yet saved lays it over a copy)."""
        if self._absorbers is None:
            from . import suggestions as S

            self._absorbers = dict(S.absorber_decisions(self.bundle))
        return self._absorbers

    @property
    def live_groups(self) -> list[Mapping]:
        """``questions.live_groups`` with a group id: the groups that can still become records, read once."""
        if self._live is None:
            from . import questions as Q

            self._live = [g for g in Q.live_groups(self.bundle) if isinstance(g, Mapping) and g.get("group_id")]
        return self._live

    def groups_of_run_key(self, key: Any) -> list[Mapping]:
        """The live groups holding the run of ``key``."""
        if self._groups_of_key is None:
            self._groups_of_key = {}
            for g in self.live_groups:
                for k in dict.fromkeys(g.get("member_run_keys") or ()):
                    self._groups_of_key.setdefault(k, []).append(g)
        return self._groups_of_key.get(key, [])

    @property
    def runs(self) -> dict[str, Mapping]:
        """run id -> run."""
        if self._runs is None:
            self._runs = {r.get("run_id"): r for r in self.bundle.get("runs") or ()
                          if isinstance(r, Mapping) and r.get("run_id")}
        return self._runs

    def suggestion(self, group: Mapping) -> dict:
        """``suggestions.absorber_for_group`` of ``group``, worked out once per group."""
        gid = str(group.get("group_id"))
        if gid not in self._suggestions:
            from . import suggestions as S

            self._suggestions[gid] = S.absorber_for_group(self.bundle, group)
        return self._suggestions[gid]


# --- check 1: contradicts_files ----------------------------------------------------------------------------------------


def _converted_with_a_zone(cand: Mapping) -> bool:
    """Whether a line of ``cand`` was converted from a local clock time with a zone the scientist gave."""
    return any(isinstance(n, Mapping) and n.get("step") == B.LOCAL_CLOCK_CONVERT_STEP
               for e in cand.get("evidence") or () if isinstance(e, Mapping)
               for n in e.get("normalization") or ())


def _file_reading(index: Index, cand: Mapping, path: str | None) -> tuple[dict, list[Any]] | None:
    """The value ``cand`` plainly states as file evidence at ``path``, with the parser line that supports it, and the
    forms the files write it in (the value, then its observed literals: an answer matching any of them matches the
    file). ``None`` when the parser states no value (its raw literals alone are no stated value: ``12 K`` is not
    ``12``), the candidate is suspect, no parser line supports it, or, on a ``*_utc`` path, the value is no zoned
    instant."""
    cid, reading = cand.get("candidate_id"), cand.get("value")
    if reading is None or cid in index.suspect or (_utc_path(path) and _instant(reading) is None):
        return None
    if B.is_local_clock_start(cand) or _converted_with_a_zone(cand):
        return None   # a local clock time the scientist's zone answer converted is no file time: the file has no zone
    lines = [e for e in cand.get("evidence") or () if e.get("method") == _FILE_METHOD
             and e.get("relation") == _FILE_RELATION and e.get("relative_path")]
    if not lines:
        return None
    e = next((e for e in lines if e.get("literal_value") is not None
              and same_answer(path, e.get("literal_value"), reading)), lines[0])
    forms = [reading, *(x for x in cand.get("observed_literals") or () if x is not None)]
    return ({"candidate_id": cid, "relative_path": e.get("relative_path"), "locator": e.get("locator"),
             "reading": reading}, forms)


def _disagreeing_readings(index: Index, cid: str | None) -> list[Any]:
    return [r.get("value") for cf in index.conflicts_of.get(cid or "", ()) for r in cf.get("readings") or ()]


def _filter_doubt(index: Index, slot: Mapping, value: Any, target: Mapping) -> list[Doubt]:
    """A filter label answer the run's own filter readings do not state (the r8 filter case, same wording)."""
    from . import labels as L

    n = _filter_n(value)
    ev = index.filters.get(slot.get("run_id"))
    if n is None or ev is None:
        return []
    readings = list(ev.get("readings") or ())
    read = [ev["fill"]] if ev.get("fill") is not None else [
        x for x in (L.filter_number(r.get("value")) for r in readings) if x is not None]
    if not read or n in read:
        return []
    statement = (f"{ev.get('first_file')}: you gave {value!r} (filter {n}), but the files read "
                 + (L.readings_text(readings) if readings else f"{read[0]} ({', '.join(ev.get('from') or ()) or 'files'})"))
    evidence = ([{"candidate_id": None, "relative_path": r.get("file"), "locator": r.get("where"), "reading": r.get("value")}
                 for r in readings] if readings else
                [{"candidate_id": None, "relative_path": ev.get("first_file"),
                  "locator": ", ".join(ev.get("from") or ()) or None, "reading": read[0]}])
    rid = slot.get("run_id")
    return [make_doubt("contradicts_files", target=target, value=value, value_key=value_key(L.FILTER_PATH, value),
                       field_path=L.FILTER_PATH, run_ids=(rid,) if rid else (), statement=statement, evidence=evidence)]


def contradicts_files(bundle: Mapping, *, kind: str, obj: Mapping, decision: str, value: Any,
                      index: Index | None = None) -> list[Doubt]:
    """Check 1 on one answer: ``decision`` with ``value`` on ``obj`` (a ``candidate``, ``conflict`` or
    ``missing_value``). Candidates and disagreements are checked on ``correct`` only, missing values on ``confirm`` and
    ``correct``; nothing is checked without a value. At most one doubt, whose evidence is every file reading the answer
    does not match (the statement names the first). A candidate counts as file evidence only where its parser states a
    value (:func:`_file_reading`)."""
    from . import labels as L
    from . import review as RV

    if value is None:
        return []
    if kind in ("candidate", "conflict"):
        if decision != "correct":
            return []
    elif kind == "missing_value":
        if decision not in ("confirm", "correct"):
            return []
    else:
        return []
    index = index or Index(bundle)
    if kind == "candidate":
        own_id, path = obj.get("candidate_id"), obj.get("target_field_path")
        target, run_ids = {"kind": "candidate", "id": own_id}, ([obj["run_id"]] if obj.get("run_id") else [])
    elif kind == "conflict":
        own_id = obj.get("candidate_id")
        cand = index.candidates.get(own_id or "")
        if cand is None:
            return []
        target, run_ids = {"kind": "conflict", "id": obj.get("conflict_id")}, list(obj.get("run_ids") or ())
        path = cand.get("target_field_path")
        obj = cand
    else:
        own_id, target = None, {"kind": "missing_value", "id": obj.get("value_id")}
        run_ids, path = ([obj["run_id"]] if obj.get("run_id") else []), obj.get("target_field_path")
        if path == L.FILTER_PATH:
            return _filter_doubt(index, obj, value, target)
    if path == L.FILTER_PATH and _filter_n(value) is None:
        return []   # a filter label with no filter number ("none", "open") states nothing a reading can contradict
    # an answer equal to one of the readings the files disagree on: the scientist chose one (compared by normal form
    # too: a local time with no zone is no instant, yet the scientist may pick it as written)
    key = value_key(path, value)
    if any(same_answer(path, value, r) or value_key(path, r) == key
           for r in _disagreeing_readings(index, own_id) if r is not None):
        return []
    if kind == "missing_value":
        # the same fact: a run-level answer meets only its own run's readings, a record-level one only its runs'
        runs = set(run_ids) | {r for r in obj.get("run_ids") or () if r}
        others = [c for i in obj.get("beamtime_context_candidate_ids") or ()
                  if (c := index.candidates.get(i)) is not None and (c.get("run_id") is None or c.get("run_id") in runs)]
    else:
        others = [c for c in index.by_fact.get((path, obj.get("run_id")), ()) if c.get("candidate_id") != own_id]
    read = [r for c in others if (r := _file_reading(index, c, path)) is not None]
    if kind == "candidate" and (shown := obj.get("value")) is not None:
        # a reading that states the value the question showed (one instant written in the epoch line and in the
        # converted clock time, say) is that value again: a correction of it is not set against it (Settled 1)
        shown_key = value_key(path, shown)
        read = [r for r in read if not (same_answer(path, r[0]["reading"], shown)
                                        or value_key(path, r[0]["reading"]) == shown_key)]
    if not read or any(same_answer(path, value, f) for _, forms in read for f in forms):
        return []
    evidence = [e for e, _ in read]
    first = evidence[0]
    statement = (f"{first['relative_path']} ({first['locator']}) says {RV.value_words(path, first['reading'])}, "
                 f"you said {RV.value_words(path, value)}")
    return [make_doubt("contradicts_files", target=target, value=value, value_key=key, field_path=path,
                       run_ids=run_ids, statement=statement, evidence=evidence)]


# --- check 2: edge_not_scanned -----------------------------------------------------------------------------------------

EDGE_TABLE = "readers/xray_tables.py"
_SCAN_NUMBER = r"[-+]?\d+(?:\.\d+)?(?:e[-+]?\d+)?"
_SCANNED_RANGE = re.compile(rf"inside a scan from ({_SCAN_NUMBER}) to ({_SCAN_NUMBER}) eV", re.IGNORECASE)


def scanned_range_of(entry: Mapping) -> tuple[float, float] | None:
    """The scan range (eV) a scanned-edge evidence entry's ``literal`` states ("... inside a scan from A to B eV"), or
    ``None`` when it states none, or only one energy (a fixed-energy scan, ``A == B``, scans over no edge)."""
    literal = entry.get("literal") if isinstance(entry, Mapping) else None
    m = _SCANNED_RANGE.search(literal) if isinstance(literal, str) else None
    if m is None:
        return None
    try:
        lo, hi = float(m.group(1)), float(m.group(2))
    except ValueError:
        return None
    return (lo, hi) if lo < hi else None


def scanned_ranges(bundle: Mapping, group: Mapping, index: Index | None = None) -> list[dict]:
    """The energy ranges ``group`` was scanned over, from evidence the bundle holds: ``[{"range_eV": [lo, hi],
    "relative_path", "locator"}]``. A processing result of the group (one that applies) with a merge step energy grid,
    and each scanned-edge entry of the group's runs. A range of one energy (``lo == hi``) is none."""
    out: list[dict] = []
    gid, keys = group.get("group_id"), set(group.get("member_run_keys") or ())
    path_of = {s.get("source_id"): s.get("relative_path") for s in bundle.get("sources") or () if isinstance(s, Mapping)}
    for res in bundle.get("processing_results") or ():
        if not isinstance(res, Mapping) or res.get("group_id") != gid or B.processing_not_applicable(res):
            continue
        for step in res.get("steps") or ():
            outcome = step.get("outcome") if isinstance(step, Mapping) and step.get("step") == "merge" else None
            grid = outcome.get("grid_eV") if isinstance(outcome, Mapping) else None
            if (isinstance(grid, (list, tuple)) and len(grid) == 2
                    and all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in grid) and grid[0] < grid[1]):
                out.append({"range_eV": [float(grid[0]), float(grid[1])],
                            "relative_path": path_of.get(outcome.get("grid_from_source_id")),
                            "locator": "merge step energy grid"})
    from . import suggestions as _suggest

    experiment = bundle.get("experiment")
    for ev in (experiment.get("element_evidence") if isinstance(experiment, Mapping) else None) or ():
        if (isinstance(ev, Mapping) and ev.get("role") == _suggest.SCANNED_EDGE_ROLE and ev.get("run_key") in keys
                and (rng := scanned_range_of(ev)) is not None):
            out.append({"range_eV": [rng[0], rng[1]], "relative_path": ev.get("source_path"), "locator": ev.get("locator")})
    return out


def edge_not_scanned(bundle: Mapping, *, group: Mapping, element: str, edge: str,
                     index: Index | None = None) -> list[Doubt]:
    """Check 2: the absorber ``element`` ``edge`` answered for ``group`` lies outside the span of the ranges the group was
    scanned over (the union: fewer false alarms). No known range, or an edge the X-ray table does not hold: no doubt.
    Never raises on missing or unreadable data."""
    try:
        from .readers import xray_tables as X

        energy = X.edge_energy(element, edge)
        gid = group.get("group_id")
        if energy is None or not gid:
            return []
        ranges = scanned_ranges(bundle, group, index)
        if not ranges:
            return []
        lo, hi = min(r["range_eV"][0] for r in ranges), max(r["range_eV"][1] for r in ranges)
        if lo <= energy <= hi:
            return []
        keys = set(group.get("member_run_keys") or ())
        run_ids = [r["run_id"] for r in bundle.get("runs") or () if r.get("run_key") in keys and r.get("run_id")]
        # a file is named only when its own range is the whole span; else the sentence names no file
        where = next((r["relative_path"] for r in ranges
                      if r.get("relative_path") and r["range_eV"] == [lo, hi]), None)
        scanned = f"{where} was scanned" if where else "the scans cover"
        statement = (f"the tabulated {element} {edge} edge is at {energy:g} eV, but {scanned} "
                     f"{'from ' if where else ''}{lo:g} to {hi:g} eV")
        evidence = [{"compared_with": energy, "source": EDGE_TABLE}, *ranges]
        value = f"{element} {edge}"
        return [make_doubt("edge_not_scanned", target={"kind": "record_group", "id": gid}, value=value, value_key=value,
                           field_path=None, run_ids=run_ids, statement=statement, evidence=evidence)]
    except (AttributeError, KeyError, OSError, TypeError, ValueError):
        return []


# --- check 3: outside_beamtime_times -----------------------------------------------------------------------------------

#: how far outside the files' own times an answer may lie before it is worth a check (a trip can run over midnight)
TIME_MARGIN = timedelta(days=1)


def file_time_span(bundle: Mapping, index: Index | None = None) -> tuple[tuple[datetime, dict], tuple[datetime, dict]] | None:
    """The earliest and the latest time this beamtime's files state, each with the evidence that holds it
    (``{"candidate_id", "relative_path", "locator", "reading"}``); ``None`` when the files state no zoned time. Only
    deterministic parser values count (:func:`_file_reading`), never a decision, fill or Claude reading."""
    try:
        index = index or Index(bundle)
        found: list[tuple[datetime, dict]] = []
        for cand in index.candidates.values():
            try:   # one malformed candidate is skipped; it must not switch the whole check off
                path = cand.get("target_field_path")
                if not _utc_path(path) or (read := _file_reading(index, cand, path)) is None:
                    continue
                if (t := _instant(read[0]["reading"])) is not None:
                    found.append((t, read[0]))
            except (AttributeError, KeyError, OSError, OverflowError, TypeError, ValueError):
                continue
        if not found:
            return None
        return min(found, key=lambda x: x[0]), max(found, key=lambda x: x[0])
    except (AttributeError, KeyError, OSError, OverflowError, TypeError, ValueError):
        return None


def outside_beamtime_times(bundle: Mapping, *, kind: str, obj: Mapping, value: Any,
                           index: Index | None = None) -> list[Doubt]:
    """Check 3 on one answer ``value`` on ``obj`` (a ``candidate``, ``conflict`` or ``missing_value``): a zoned time
    more than :data:`TIME_MARGIN` outside the span of the files' own times. A time with no zone, an answer on another
    field, or no file times: no doubt. Never raises on missing or unreadable data."""
    try:
        from . import review as RV

        if kind == "candidate":
            path, target = obj.get("target_field_path"), {"kind": "candidate", "id": obj.get("candidate_id")}
            run_ids = [obj["run_id"]] if obj.get("run_id") else []
        elif kind == "conflict":
            index = index or Index(bundle)
            cand = index.candidates.get(obj.get("candidate_id") or "")
            if cand is None:
                return []
            path, target = cand.get("target_field_path"), {"kind": "conflict", "id": obj.get("conflict_id")}
            run_ids = list(obj.get("run_ids") or ())
        elif kind == "missing_value":
            path, target = obj.get("target_field_path"), {"kind": "missing_value", "id": obj.get("value_id")}
            run_ids = [obj["run_id"]] if obj.get("run_id") else []
        else:
            return []
        if not _utc_path(path) or (answered := _instant(value)) is None:
            return []
        index = index or Index(bundle)
        span = index.time_span
        if span is None:
            return []
        (lo, lo_ev), (hi, hi_ev) = span
        early = answered < lo - TIME_MARGIN
        if not early and not answered > hi + TIME_MARGIN:
            return []
        statement = (f"the files' own times run from {RV.value_words(path, lo_ev['reading'])} ({lo_ev['relative_path']}) "
                     f"to {RV.value_words(path, hi_ev['reading'])} ({hi_ev['relative_path']}); "
                     f"you said {RV.value_words(path, value)}, more than a day {'before' if early else 'after'}")
        return [make_doubt("outside_beamtime_times", target=target, value=value, value_key=value_key(path, value),
                           field_path=path, run_ids=run_ids, statement=statement, evidence=[lo_ev, hi_ev])]
    except (AttributeError, KeyError, OSError, OverflowError, TypeError, ValueError):
        return []


# --- check 4: absorber_not_in_formula ----------------------------------------------------------------------------------

MATERIAL_PATHS = ("sample.material.formula", "sample.material.name")
#: a whole formula: element symbols, each with an optional count (``Ir0.5Ru0.5O2``); no brackets, charges or words
_FORMULA = re.compile(r"(?:[A-Z][a-z]?(?:\d+(?:\.\d+)?)?)+")
_SYMBOL = re.compile(r"[A-Z][a-z]?")
#: what a formula holds that an acronym of one-letter symbols does not: a count, or a two-letter symbol
_COUNT_OR_TWO_LETTERS = re.compile(r"\d|[A-Z][a-z]")
_ANSWER_DECISIONS = ("confirm", "correct")


def formula_elements(text: Any) -> frozenset[str] | None:
    """The element symbols ``text`` names when the whole of it reads as a formula, each symbol one the X-ray table
    (``readers/xray_tables.py``) holds; ``None`` otherwise (``"iridium oxide on carbon"``, ``"Ir(OH)3"``, ``"Xx2"``).
    Case matters: ``Co`` is cobalt, ``CO2`` carbon and oxygen. Text made only of one-letter symbols with no count is
    no formula: it is how acronyms are written (``BSCF``, ``PBSCF``, ``CP`` for carbon paper), and reading one as a
    formula is a false alarm on a standard material name; the price is that ``CO``, ``BN`` or ``C`` is not read."""
    try:
        if not isinstance(text, str) or _FORMULA.fullmatch(text.strip()) is None:
            return None
        if not _COUNT_OR_TWO_LETTERS.search(text.strip()):
            return None
        from .readers import xray_tables as X

        known = X.tables()["edges"]
        found = frozenset(_SYMBOL.findall(text.strip()))
        return found if found and all(el in known for el in found) else None
    except (AttributeError, KeyError, OSError, TypeError, ValueError):
        return None


def _formula_key(text: Any) -> str:
    """A formula's normal form for a doubt's key: stripped, never casefolded (``Co`` is cobalt, ``CO`` is not)."""
    return text.strip() if isinstance(text, str) else value_key(None, text)


def _tabulated(element: Any) -> bool:
    from .readers import xray_tables as X

    return isinstance(element, str) and element in X.tables()["edges"]


class _Answers:
    """The decision log read once for check 4: the latest decision per target, the conflicts per candidate, and the
    missing values per fact."""

    def __init__(self, bundle: Mapping):
        self.decision_of = B._decisions_by_target(bundle.get("scientist_decisions") or ())
        self.conflict_ids_of: dict[str, list[str]] = {}
        for c in bundle.get("conflicts") or ():
            if isinstance(c, Mapping) and c.get("conflict_id"):
                self.conflict_ids_of.setdefault(c.get("candidate_id"), []).append(c["conflict_id"])
        self.missing: dict[tuple[Any, Any], list[Mapping]] = {}
        for m in bundle.get("missing_values") or ():
            if isinstance(m, Mapping) and m.get("value_id"):
                self.missing.setdefault((m.get("target_field_path"), m.get("run_id")), []).append(m)


def _materials_of_run(bundle: Mapping, index: Index, answers_of: _Answers, run_id: str) -> list[dict]:
    """The materials ``run_id`` holds at :data:`MATERIAL_PATHS` that read as a formula: ``[{path, material, elements,
    target (the answer's, or None for a file value), evidence}]``. An answer: a candidate's governing ``correct``, or
    any decision on its disagreement (a confirm there names the reading chosen; the answer targets the disagreement),
    and a missing value's latest ``confirm``/``correct``; a rejected candidate is no material. Else the value a parser
    states (:func:`_file_reading`), only when no undecided disagreement holds differing readings for it, and only when
    the files state one material for the fact. Fills never."""
    out: list[dict] = []
    for path in MATERIAL_PATHS:
        answers: list[dict] = []
        read: list[dict] = []
        for cand in index.by_fact.get((path, run_id), ()):
            gov = B.candidate_decision(bundle, cand, answers_of.decision_of, answers_of.conflict_ids_of)
            kind = gov.get("decision") if gov is not None else None
            if kind == "reject":
                continue
            t = (gov or {}).get("target") or {}
            # a scientist's answer: a correction of the candidate, or any decision on its disagreement (a confirm there
            # carries the reading chosen), read as the bundle reads it (``final_value``)
            if kind == "correct" or (t.get("kind") == "conflict" and kind not in B.NEUTRAL_DECISIONS):
                cf = index.conflicts.get(str(t.get("id")))
                readings = cand.get("readings") or [r.get("value") for r in (cf or {}).get("readings") or ()
                                                    if isinstance(r, Mapping)]
                chosen = B.final_value(cand.get("value"), gov, readings)
                if chosen is not None:
                    answers.append({"material": chosen, "target": {"kind": t.get("kind"), "id": t.get("id")}})
                continue
            if _open_disagreement(index, answers_of, cand, path):
                continue   # the files disagree on it and no one has chosen: no file material to set against an answer
            if (r := _file_reading(index, cand, path)) is not None:
                read.append(r[0])
        for m in answers_of.missing.get((path, run_id), ()):
            d = answers_of.decision_of.get(("missing_value", str(m["value_id"])))
            if d is not None and d.get("decision") in _ANSWER_DECISIONS and d.get("value") is not None:
                answers.append({"material": d["value"], "target": {"kind": "missing_value", "id": m["value_id"]}})
        if not answers and len({value_key(path, r["reading"]) for r in read}) == 1:
            answers = [{"material": read[0]["reading"], "target": None, "evidence": read[0]}]
        for a in answers:
            if (elements := formula_elements(a["material"])) is not None:
                out.append({"path": path, "elements": elements, **a})
    return out


def _open_disagreement(index: Index, answers_of: _Answers, cand: Mapping, path: str) -> bool:
    """Whether a disagreement on ``cand`` that no one has decided holds readings that differ (by normal form). A
    disagreement with no decision, or only a neutral one (a ``defer``, :data:`bundle.NEUTRAL_DECISIONS`), is open."""
    for cf in index.conflicts_of.get(cand.get("candidate_id") or "", ()):
        d = answers_of.decision_of.get(("conflict", str(cf.get("conflict_id"))))
        if d is not None and d.get("decision") not in B.NEUTRAL_DECISIONS:
            continue
        keys = {value_key(path, r.get("value")) for r in cf.get("readings") or ()
                if isinstance(r, Mapping) and r.get("value") is not None}
        if len(keys) > 1:
            return True
    return False


def _run_words(bundle: Mapping, run: Mapping) -> str | None:
    """How the sentence names a run: its stem, else its label, else the file it was acquired in (never an id)."""
    if run.get("stem") or run.get("label"):
        return run.get("stem") or run.get("label")
    path_of = {x.get("source_id"): x.get("relative_path") for x in bundle.get("sources") or () if isinstance(x, Mapping)}
    ids = [run.get("acquisition_source_id"), *(x.get("source_id") for x in run.get("scans") or () if isinstance(x, Mapping))]
    return next((path_of[i] for i in ids if path_of.get(i)), None)


def _absorber_of_group(index: Index, group: Mapping, answered: Mapping[str, Mapping]) -> dict | None:
    """``{element, edge, answered, evidence}``: the group's latest ``set_absorber``, else the files' suggestion where
    every witness agrees; ``None`` when neither, or when the X-ray table does not hold the element."""
    d = answered.get(group["group_id"])
    if d is not None:
        el, ed = absorber_form(d.get("element"), d.get("edge"))   # an answer in any case is the same absorber
        got = {"element": el, "edge": ed, "answered": True,
               "evidence": {"group_id": group["group_id"], "absorber": f"{el} {ed}",
                            "from": "the scientist's answer"}}
    else:
        sug = index.suggestion(group)
        if sug.get("status") != "agrees":
            return None
        got = {"element": sug.get("element"), "edge": sug.get("edge"), "answered": False,
               "evidence": {"group_id": group["group_id"], "absorber": f"{sug.get('element')} {sug.get('edge')}",
                            "from": "the files' suggestion",
                            "witnesses": [{"relative_path": w.get("relative_path"), "locator": w.get("locator")}
                                          for w in sug.get("witnesses") or () if isinstance(w, Mapping)][:3]}}
    return got if _tabulated(got["element"]) and isinstance(got["edge"], str) else None


def _formula_doubt(bundle: Mapping, run: Mapping, material: Mapping, absorber: Mapping, group_id: str) -> Doubt | None:
    """The doubt one material and one absorber make, or ``None`` (the absorber is in the formula, or neither side is
    the scientist's answer)."""
    element, edge, answered = absorber["element"], absorber["edge"], absorber["answered"]
    if element in material["elements"] or (material["target"] is None and not answered):
        return None
    path, value = material["path"], material["material"]
    if material["target"] is not None:
        target, shown = material["target"], value
    else:
        target, shown = {"kind": "record_group", "id": group_id}, f"{element} {edge}"
    stem = _run_words(bundle, run)
    about = (f"the material {value!r} has no {element} in it, but the absorber "
             f"{'you gave' if answered else 'the files suggest'} for its group is {element} {edge}")
    statement = f"{stem + ': ' if stem else 'one run of this group: '}{about}"
    mat_ev = {"field_path": path, "run_id": run.get("run_id"), "material": value,
              "elements": sorted(material["elements"]),
              "from": "the scientist's answer" if material["target"] is not None else "the files"}
    if material.get("evidence"):
        mat_ev.update({k: material["evidence"].get(k) for k in ("candidate_id", "relative_path", "locator")})
    return make_doubt("absorber_not_in_formula", target=target, value=shown,
                      value_key=f"{_formula_key(value)}|{element} {edge}", field_path=path,
                      run_ids=(run["run_id"],), statement=statement,
                      evidence=[mat_ev, absorber["evidence"], {"source": EDGE_TABLE}], about=about, run_words=stem)


def absorber_not_in_formula(bundle: Mapping, *, kind: str, obj: Mapping, value: Any = None,
                            element: str | None = None, edge: str | None = None,
                            index: Index | None = None) -> list[Doubt]:
    """Check 4 on one answer. A material answer ``value`` on ``obj`` (a ``candidate``, ``conflict`` or
    ``missing_value`` at :data:`MATERIAL_PATHS`) is compared with the absorber of every live record group holding its
    run; an absorber answer ``element`` ``edge`` on ``obj`` (a ``record_group``; with neither given, the group's
    latest ``set_absorber``) with the material of each of the group's runs, every run checked on its own. One doubt per
    material and absorber that do not meet; none where neither side is the scientist's answer. Never raises on
    missing or unreadable data."""
    try:
        index = index or Index(bundle)
        runs = index.runs
        answered: Mapping[str, Mapping] = index.absorbers
        pairs: list[tuple[Mapping, dict, dict, str]] = []
        if kind == "record_group":
            gid = obj.get("group_id")
            if not gid or not any(g.get("group_id") == gid for g in index.live_groups):
                return []   # a rejected, split or merged group becomes no record
            if element is not None or edge is not None:
                if not isinstance(element, str) or not isinstance(edge, str):
                    return []
                answered = {**answered, gid: {"element": element, "edge": edge}}   # the answer laid over a copy
            absorber = _absorber_of_group(index, obj, answered)
            if absorber is None:
                return []
            keys, answers_of = set(obj.get("member_run_keys") or ()), index.answers
            for run in runs.values():
                if run.get("run_key") in keys:
                    pairs += [(run, m, absorber, gid) for m in _materials_of_run(bundle, index, answers_of, run["run_id"])]
        elif kind in ("candidate", "conflict", "missing_value"):
            if value is None:
                return []
            if kind == "conflict":
                cand = index.candidates.get(obj.get("candidate_id") or "")
                if cand is None:
                    return []
                path, run_id, target = cand.get("target_field_path"), cand.get("run_id"), {
                    "kind": "conflict", "id": obj.get("conflict_id")}
            else:
                path, run_id = obj.get("target_field_path"), obj.get("run_id")
                target = {"kind": kind, "id": obj.get("candidate_id") if kind == "candidate" else obj.get("value_id")}
            run = runs.get(run_id)
            elements = formula_elements(value)
            if path not in MATERIAL_PATHS or run is None or elements is None or not target["id"]:
                return []
            material = {"path": path, "material": value, "elements": elements, "target": target}
            for g in index.groups_of_run_key(run.get("run_key")):
                if (absorber := _absorber_of_group(index, g, answered)) is not None:
                    pairs.append((run, material, absorber, g["group_id"]))
        else:
            return []
        out: dict[str, Doubt] = {}
        for run, material, absorber, gid in pairs:
            if (d := _formula_doubt(bundle, run, material, absorber, gid)) is not None:
                out.setdefault(d.doubt_id, d)
        return list(out.values())
    except (AttributeError, KeyError, OSError, TypeError, ValueError):
        return []


# --- the write paths ---------------------------------------------------------------------------------------------------

#: how a write's reply says its doubts: the answer is recorded as given, then one line per doubt
WRITE_LEAD = "Recorded as you gave it. "
#: the same, said by a dry run or a preview, which records nothing
DRY_RUN_LEAD = "It would be recorded as you gave it. "
LINE_PREFIX = "Worth a check: "
#: how many doubts one reply names; the rest are counted
DOUBTS_SAID = 5
#: the exposure a doubt records for each parser value its sentence quotes
EXPOSURE_COMMAND = "answer check"
#: the targets no check reads (a processing result, the experiment's own decisions, a merge, a run, a source)
_UNCHECKED_KINDS = ("processing_result", "experiment", "merge_candidate", "run", "source")
_VALUE_KINDS = ("candidate", "conflict", "missing_value")


def absorber_form(element: Any, edge: Any) -> tuple[str | None, str | None]:
    """An absorber answer in the X-ray table's own form, whatever case it was typed in: ``("pt", "l3")`` gives
    ``("Pt", "L3")``. ``None`` for a half that is no text."""
    el = element.strip() if isinstance(element, str) else ""
    ed = edge.strip() if isinstance(edge, str) else ""
    return (el[:1].upper() + el[1:].lower() if el else None), (ed.upper() if ed else None)


def doubts_for(bundle: Mapping, *, kind: str, obj: Mapping, decision: str, value: Any, element: str | None = None,
               edge: str | None = None, index: Index | None = None) -> list[Doubt]:
    """Every doubt one answer raises, deduplicated by id: ``decision`` with ``value`` (or, for ``set_absorber`` on a
    record group, ``element`` ``edge``) on ``obj``, a target of ``kind``. A value answer (``confirm`` or ``correct``
    on a candidate, disagreement or missing value) meets checks 1, 3 and 4; an absorber answer checks 2 and 4. A
    ``confirm`` of a candidate is an answer only when it carries a value of its own, other than the one the parser
    states (a guess the scientist confirmed): it is then checked as a correction. A confirm on a disagreement picks a
    file reading: only check 4 reads it. The other kinds of target are never checked."""
    if kind in _UNCHECKED_KINDS:
        return []
    index = index or Index(bundle)
    found: list[Doubt] = []
    if kind == "record_group":
        if decision != "set_absorber":
            return []
        el, ed = absorber_form(element, edge)
        if el is None or ed is None:
            return []
        found += edge_not_scanned(bundle, group=obj, element=el, edge=ed, index=index)
        found += absorber_not_in_formula(bundle, kind="record_group", obj=obj, element=el, edge=ed, index=index)
    elif kind in _VALUE_KINDS:
        if value is None or decision not in _ANSWER_DECISIONS:
            return []
        effective = decision
        if kind == "candidate" and decision == "confirm":
            if obj.get("value") is not None and same_answer(obj.get("target_field_path"), value, obj.get("value")):
                return []   # the value the parser states, confirmed: no answer of the scientist's own
            effective = "correct"
        found += contradicts_files(bundle, kind=kind, obj=obj, decision=effective, value=value, index=index)
        if not (kind == "conflict" and effective == "confirm"):
            found += outside_beamtime_times(bundle, kind=kind, obj=obj, value=value, index=index)
        found += absorber_not_in_formula(bundle, kind=kind, obj=obj, value=value, index=index)
    out: dict[str, Doubt] = {}
    for d in found:
        out.setdefault(d.doubt_id, d)
    return list(out.values())


def confirmations(bundle: Mapping) -> dict[tuple[str, str, str, str], Mapping]:
    """The doubts a scientist has confirmed ("checked: still right"), by ``(kind, target kind, target id, value
    key)``: each item of each :data:`bundle.CONFIRM_DOUBTS_DECISION` entry, mapped to that entry (the first yes kept).
    Tied to the value, never the evidence: a moved locator keeps it, a new value is a new key. An older bundle (before
    1.29.0) holds no such entry, so it reads as having none."""
    out: dict[tuple[str, str, str, str], Mapping] = {}
    for d in bundle.get("scientist_decisions") or ():
        if not isinstance(d, Mapping) or d.get("decision") != B.CONFIRM_DOUBTS_DECISION:
            continue
        for item in d.get("value") if isinstance(d.get("value"), list) else ():
            target = item.get("target") if isinstance(item, Mapping) else None
            if isinstance(target, Mapping):
                out.setdefault((str(item.get("kind")), str(target.get("kind")), str(target.get("id")),
                                str(item.get("value_key"))), d)
    return out


def _key(d: Doubt) -> tuple[str, str, str, str]:
    return (d.kind, str(d.target.get("kind")), str(d.target.get("id")), d.value_key)


def write_doubts(bundle: Mapping, recorded: Sequence[tuple[str, str, Mapping]], *, decision: str, value: Any,
                 element: str | None, edge: str | None) -> list[Doubt]:
    """The doubts the answers just recorded raise (``recorded``: ``(target id, kind, target)``), read from the bundle
    as it now is with one :class:`Index`, with no doubt the scientist has already confirmed for that value on that
    target, each once. A decision no check reads builds nothing. A check that fails says nothing: any error gives
    ``[]``, and the answer stands."""
    if decision not in (*_ANSWER_DECISIONS, "set_absorber") or not recorded:
        return []
    try:
        index = Index(bundle)
        confirmed = confirmations(bundle)
        out: dict[str, Doubt] = {}
        for _tid, kind, obj in recorded:
            for d in doubts_for(bundle, kind=kind, obj=obj, decision=decision, value=value, element=element, edge=edge,
                                index=index):
                if _key(d) not in confirmed:
                    out.setdefault(d.doubt_id, d)
        return list(out.values())
    except Exception:  # noqa: BLE001 - a check never blocks a write: the answer stands, nothing is said
        return []


def _field(d: Doubt | Mapping, name: str) -> Any:
    return d.get(name) if isinstance(d, Mapping) else getattr(d, name, None)


#: how many run names a line shared by several runs names before it counts the rest
_RUNS_NAMED = 3


def _runs_said(names: Sequence[str | None]) -> str:
    """``4 runs (A, B, C and 1 more)``: the runs one shared line is about, by name (never an id)."""
    named = list(dict.fromkeys(n for n in names if n))
    n = len(names)
    if not named:
        return f"{n} runs"
    shown = named[:_RUNS_NAMED]
    rest = n - len(shown)
    if rest:
        words = ", ".join(shown) + f" and {rest} more"
    else:
        words = shown[0] if len(shown) == 1 else ", ".join(shown[:-1]) + f" and {shown[-1]}"
    return f"{n} runs ({words})"


def said_lines(doubts: Sequence[Doubt | Mapping], where: Callable[[Any], Any] = lambda d: None) -> list[str]:
    """The lines a list of doubts is said in, in order, each once. Doubts of one kind and one run-free sentence
    (``about``) from the same answer (``where``) are ONE line naming their runs ("4 runs (A, B, C and 1 more): the
    material ..."); any other sentence several doubts share is said once. A line from an answer with a ``where``
    starts with it."""
    groups: dict[tuple, list] = {}
    for d in doubts:
        about = _field(d, "about")
        key = (where(d), _field(d, "kind"), "about", about) if about else (where(d), None, "said", _field(d, "statement"))
        groups.setdefault(key, []).append(d)
    out: list[str] = []
    for (w, *_rest), ds in groups.items():
        about = _field(ds[0], "about")
        if about and len(ds) > 1:
            text = f"{_runs_said([_field(d, 'run_words') for d in ds])}: {about}"
        else:
            text = str(_field(ds[0], "statement"))
        out.append(f"{w}: {text}" if w else text)
    return list(dict.fromkeys(out))


def doubt_sentence(doubts: Sequence[Doubt | Mapping]) -> str:
    """What a write's reply says of its doubts: :data:`WRITE_LEAD`, then one line each (:func:`said_lines`: one answer
    for several runs is said once, naming them), at most :data:`DOUBTS_SAID`, the rest counted. ``""`` for none."""
    said = said_lines(doubts)
    if not said:
        return ""
    text = WRITE_LEAD + " ".join(f"{LINE_PREFIX}{s}." for s in said[:DOUBTS_SAID])
    if len(said) > DOUBTS_SAID:
        text += f" (and {len(said) - DOUBTS_SAID} more worth a check)"
    return text


#: how a label answer (``labels.decide``) leads the files' contradictions it says, after :data:`WRITE_LEAD`
LABEL_CONTRADICTS = "It contradicts the files: "
#: how many contradictions a label answer's sentence names
LABEL_SAID = 3


def label_sentence(doubts: Sequence[Doubt | Mapping]) -> str:
    """What a label answer's reply says of its doubts: :data:`WRITE_LEAD`, then "It contradicts the files: " and the
    first :data:`LABEL_SAID` distinct sentences of its ``contradicts_files`` doubts. ``""`` for none."""
    contradicts = list(dict.fromkeys(str(_field(d, "statement")) for d in doubts
                                     if _field(d, "kind") == "contradicts_files"))
    if not contradicts:
        return ""
    return WRITE_LEAD + LABEL_CONTRADICTS + "; ".join(contradicts[:LABEL_SAID]) + "."


def without_sentence(statement: Any, doubts: Sequence[Doubt | Mapping]) -> Any:
    """``statement`` without the doubt sentence a write appended to it (as written, or as a dry run says it), whether
    a decide's (:func:`doubt_sentence`) or a label answer's (:func:`label_sentence`): a bulk path says every doubt
    once, in its own list (:func:`bulk_summary`), never again in each answer's line."""
    if not isinstance(statement, str) or not doubts:
        return statement
    for said in (doubt_sentence(doubts), label_sentence(doubts)):
        if not said:
            continue
        for form in (said, DRY_RUN_LEAD + said[len(WRITE_LEAD):]):
            statement = statement.replace(" " + form, "").replace(form, "")
    return statement


def bulk_summary(entries: Sequence[Mapping], *, applied: bool = True) -> dict | None:
    """ONE list of the doubts several answers raised (a workbook, the question site, a template, ``--answers``):
    ``entries`` are ``[{"where": the cell or answer, or None, "doubts": [doubt json]}]``. ``{"answers": the answers
    with a doubt (distinct ``where``; with none, distinct targets), "total": the doubts, "items": each doubt with its
    "where" (every per-run doubt, so each can be confirmed by id), "statement"}``, or ``None`` when no answer raised
    one. The statement says each line once (:func:`said_lines`: one answer for many runs is one line naming them), at
    most five, and asks for them to be read to the scientist once."""
    items: list[dict] = []
    seen: set[tuple[Any, str]] = set()
    for entry in entries:
        where = entry.get("where")
        for d in entry.get("doubts") or ():
            if d.get("doubt_id") is not None:   # the same doubt twice from one answer is listed once
                if (where, d["doubt_id"]) in seen:
                    continue
                seen.add((where, d["doubt_id"]))
            items.append({**d, "where": where})
    if not items:
        return None
    # an answer is one answer the scientist gave (a cell, a card, an answer of the file); with no ``where``, a target
    answers = len({("where", d["where"]) if d.get("where") else
                   ("target", str((d.get("target") or {}).get("kind")), str((d.get("target") or {}).get("id")))
                   for d in items})
    parts = said_lines(items, where=lambda d: d.get("where"))
    one = answers == 1
    statement = (f"{answers} answer{'' if one else 's'} {'is' if one else 'are'} worth a check (each "
                 f"{'recorded' if applied else 'would be recorded'} as given): " + "; ".join(parts[:5])
                 + (f"; and {len(parts) - 5} more" if len(parts) > 5 else "")
                 + ". Read them to the scientist once and ask whether they are right.")
    return {"answers": answers, "total": len(items), "items": items, "statement": statement}


def without_summary(statement: Any, summary: Mapping | None) -> Any:
    """A bulk report's statement without its :func:`bulk_summary` sentence, for a text report that prints the list
    itself (:func:`bulk_lines`): the doubts are printed once."""
    if not isinstance(statement, str) or not summary:
        return statement
    return statement.replace(" " + summary["statement"], "").replace(summary["statement"], "")


def bulk_lines(summary: Mapping | None, *, applied: bool = True) -> list[str]:
    """The plain-text list a bulk path's report prints: a ``Worth a check:`` heading and one line per sentence."""
    if not summary:
        return []
    n = summary["answers"]
    out = ["", f"Worth a check: {n} answer{'' if n == 1 else 's'}, each {'recorded' if applied else 'would be recorded'} "
               "as given (read them to the scientist once and ask whether they are right):"]
    out += [f"  {line}" for line in said_lines(summary.get("items") or (), where=lambda d: d.get("where"))]
    return out


# --- the review path and the confirmation (1.29.0, DEC-109) ------------------------------------------------------------

#: the exposure command of the parser values the list of answers worth a check quotes
LISTING_COMMAND = "bundle doubts"


def _current_answers(bundle: Mapping, index: Index) -> list[tuple[str, Mapping, Mapping]]:
    """``(kind, target, decision)`` for every answer that stands now: the governing ``confirm``/``correct`` of a
    candidate (on the candidate, or on its disagreement), the latest ``confirm``/``correct`` of a missing value, and the
    latest ``set_absorber`` of a live record group. Fills and earlier-answer suggestions are no answers."""
    decision_of, conflict_ids_of = index.answers.decision_of, index.answers.conflict_ids_of
    out: list[tuple[str, Mapping, Mapping]] = []
    for cand in index.candidates.values():
        try:
            gov = B.candidate_decision(bundle, cand, decision_of, conflict_ids_of)
        except (AttributeError, KeyError, TypeError, ValueError):
            continue
        if gov is None or gov.get("decision") not in _ANSWER_DECISIONS:
            continue
        t = gov.get("target") or {}
        if t.get("kind") == "candidate":
            out.append(("candidate", cand, gov))
        elif t.get("kind") == "conflict" and (cf := index.conflicts.get(str(t.get("id")))) is not None:
            out.append(("conflict", cf, gov))
    for m in bundle.get("missing_values") or ():
        if isinstance(m, Mapping) and m.get("value_id"):
            d = decision_of.get(("missing_value", str(m["value_id"])))
            if d is not None and d.get("decision") in _ANSWER_DECISIONS:
                out.append(("missing_value", m, d))
    live = {g["group_id"]: g for g in index.live_groups}
    for gid, d in index.absorbers.items():
        if gid in live:
            out.append(("record_group", live[gid], d))
    return out


def current_doubts(bundle: Mapping, index: Index | None = None) -> dict:
    """Every doubt the answers that stand now raise, worked out from the bundle as it is (Settled 2), with one
    :class:`Index` (``index``, or one built here), each once: ``{"open": [Doubt], "confirmed": [(Doubt, the
    confirm_doubts entry)]}``. A check that fails on one answer says nothing about it; the others are still read."""
    index = index or Index(bundle)
    confirmed = confirmations(bundle)
    found: dict[str, Doubt] = {}
    for kind, obj, d in _current_answers(bundle, index):
        try:
            for doubt in doubts_for(bundle, kind=kind, obj=obj, decision=str(d.get("decision")), value=d.get("value"),
                                    element=d.get("element"), edge=d.get("edge"), index=index):
                found.setdefault(doubt.doubt_id, doubt)
        except Exception:  # noqa: BLE001 - a check never blocks a read: that answer says nothing
            continue
    out: dict = {"open": [], "confirmed": []}
    for doubt in found.values():
        entry = confirmed.get(_key(doubt))
        if entry is None:
            out["open"].append(doubt)
        else:
            out["confirmed"].append((doubt, entry))
    return out


def _answers(doubts: Sequence[Doubt | Mapping]) -> int:
    """How many answers the doubts are about. One answer may raise several doubts (one target), and one answer given
    for several runs raises one doubt per run that :func:`said_lines` says as ONE line naming the runs (one kind, one
    run-free sentence ``about``): both count once. So the count is of the groups that a shared target or a shared
    line joins (the bundle keeps no record of which targets one answer reached, so this is as near as it can tell)."""
    parent: dict[tuple, tuple] = {}

    def root(x: tuple) -> tuple:
        while parent.setdefault(x, x) != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for d in doubts:
        t = _field(d, "target") or {}
        tk = ("target", str(t.get("kind")), str(t.get("id")))
        root(tk)
        about = _field(d, "about")
        if about:
            parent[root(tk)] = root(("line", str(_field(d, "kind")), str(about)))
    return len({root(x) for x in list(parent) if x[0] == "target"})


def _stands(n: int) -> str:
    return "it stands" if n == 1 else "they stand"


def confirmed_json(doubt: Doubt, entry: Mapping) -> dict:
    """A confirmed doubt as the listing gives it: the doubt, who said it stands, when, and the decision that says so."""
    return {**doubt.as_json(), "confirmed_by": (entry.get("decided_by") or {}).get("name"),
            "confirmed_utc": entry.get("decided_utc"), "decision_id": entry.get("decision_id")}


#: what the list says when no answer is worth a check (whichever check could have raised one)
NOTHING_OPEN = "Nothing is worth a check now."


def listing_statement(open_doubts: Sequence[Doubt], confirmed: Sequence[tuple[Doubt, Mapping]]) -> str:
    """The plain sentence of the list: the open answers, one line each (:func:`said_lines`), at most five, and how
    many the scientist already said stand. No id."""
    k = _answers([d for d, _ in confirmed])
    earlier = (f" {k} answer{'' if k == 1 else 's'} checked earlier: the scientist said {_stands(k)}." if k else "")
    if not open_doubts:
        return NOTHING_OPEN + earlier
    n, lines = _answers(open_doubts), said_lines(open_doubts)
    return (f"{n} answer{'' if n == 1 else 's'} {'is' if n == 1 else 'are'} worth a check (each recorded as given): "
            + "; ".join(lines[:DOUBTS_SAID]) + (f"; and {len(lines) - DOUBTS_SAID} more" if len(lines) > DOUBTS_SAID else "")
            + ". Read them to the scientist once and ask whether they are right." + earlier)


def listing(bundle_dir: Path) -> dict:
    """``isaac bundle doubts <bundle_dir>``: the answers worth a check now, ``{"open": [doubt json], "confirmed":
    [doubt json + confirmed_by, confirmed_utc, decision_id], "statement"}``. Reads only: the parser values the list
    quotes are recorded as shown (:data:`LISTING_COMMAND`) beside ``bundle.json``, under the same lock as the read and
    through the helper meant for use under it (``mutations.record_exposures`` takes the lock itself, and the lock is
    not re-entrant)."""
    from . import mutations as M

    bundle_dir = Path(bundle_dir)
    with M.locked(bundle_dir):
        bundle = M.load(bundle_dir)
        now = current_doubts(bundle)
        shown = [d for d in now["open"]] + [d for d, _ in now["confirmed"]]
        quoted = list(dict.fromkeys(e.get("candidate_id") for d in shown for e in d.evidence
                                    if isinstance(e, Mapping) and e.get("candidate_id")))
        before = len(bundle.setdefault("exposures", []))
        for cid in quoted:
            M.record_exposure(bundle, "candidate", cid, LISTING_COMMAND)
        M.append_pending_exposures(bundle_dir, bundle, bundle["exposures"][before:])
    return {"open": [d.as_json() for d in now["open"]],
            "confirmed": [confirmed_json(d, e) for d, e in now["confirmed"]],
            "statement": listing_statement(now["open"], now["confirmed"])}


# --- the review, the review page and the final check (Task 7): they show the doubts and never refuse -----------------

#: how a review, the review page and the final check begin an open doubt's line, and one the scientist said stands
OPEN_PREFIX = LINE_PREFIX
CONFIRMED_PREFIX = "You said this one stands: "


def groups_of(bundle: Mapping, doubt: Doubt | Mapping, index: Index | None = None) -> list[str]:
    """The live record groups a doubt is about: the group it targets (an absorber answer), else every live group
    holding one of the runs it names. ``[]`` when none (its run is in no group that becomes a record). ``index``: the
    bundle's :class:`Index`, so many doubts read the groups once."""
    index = index or Index(bundle)
    live = index.live_groups
    t = _field(doubt, "target") or {}
    if t.get("kind") == "record_group":
        return [str(g["group_id"]) for g in live if str(g["group_id"]) == str(t.get("id"))]
    keys = {r.get("run_key") for rid in _field(doubt, "run_ids") or () if (r := index.runs.get(rid)) is not None
            and r.get("run_key")}
    return [str(g["group_id"]) for g in live if keys & set(g.get("member_run_keys") or ())]


def open_sentence(n: int) -> str:
    """``1 of your answers is still worth a check`` (no full stop: the caller ends the sentence)."""
    return f"{n} of your answers {'is' if n == 1 else 'are'} still worth a check"


def quoted_candidates(doubts: Sequence[Doubt | Mapping]) -> list[str]:
    """The parser values the doubts' sentences quote (each evidence entry's ``candidate_id``), each once: what a read
    that shows them records as shown."""
    return list(dict.fromkeys(str(e["candidate_id"]) for d in doubts for e in _field(d, "evidence") or ()
                              if isinstance(e, Mapping) and e.get("candidate_id")))


def review_block(bundle: Mapping) -> dict | None:
    """What ``bundle review`` shows of the answers worth a check, worked out from the bundle as it is (Settled 2):
    ``{"open": [doubt json], "confirmed": [doubt json + confirmed_by, confirmed_utc, decision_id], "answers": the open
    answers (:func:`_answers`), "lines": the open ones, one line per answer, "confirmed_lines", "statement"}``, or
    ``None`` when no answer is worth a check and none was confirmed. Outside the listing and its digest: it binds
    nothing, holds nothing and refuses nothing; a check that fails gives ``None``."""
    try:   # the whole block: whatever part of it fails, the review goes on without it
        now = current_doubts(bundle)
        if not now["open"] and not now["confirmed"]:
            return None
        confirmed = [d for d, _ in now["confirmed"]]
        return {"open": [d.as_json() for d in now["open"]],
                "confirmed": [confirmed_json(d, e) for d, e in now["confirmed"]],
                "answers": _answers(now["open"]), "lines": said_lines(now["open"]),
                "confirmed_lines": said_lines(confirmed),
                "statement": listing_statement(now["open"], now["confirmed"])}
    except Exception:  # noqa: BLE001 - the review never stops on a check
        return None


def _brief(d: Doubt) -> dict:
    """A doubt as the confirmation's reply names it: no parser value, so the reply shows nothing new."""
    return {"doubt_id": d.doubt_id, "kind": d.kind, "target": dict(d.target), "field_path": d.field_path,
            "run_ids": list(d.run_ids)}


def confirm(bundle_dir: Path, doubt_ids: Sequence[str], *, by: str, orcid: str | None = None,
            note: str | None = None, dry_run: bool = False) -> dict:
    """``isaac bundle doubts <bundle_dir> --confirm <id>... --by "<name>"``: the scientist's yes, after the list was
    read to them, that the answers worth a check named stand (Settled 6: several at once, only on their explicit yes).
    Refused, recording nothing, without a name (code 2), or when an id names no answer worth a check in the bundle as
    it is now (code 6: unknown, or the answer changed since the list was read). The ones not yet confirmed are
    appended as ONE :data:`bundle.CONFIRM_DOUBTS_DECISION` entry (who, when, each doubt's kind, target, value and value
    key); the same yes again records nothing. It changes no value, colour or fill. ``dry_run``: says what would be
    noted and writes nothing."""
    import shlex

    from . import mutations as M

    problem = B.decider_name_problem(by)
    if problem:
        raise M.MutationRefused(f"--by is required with --confirm: the name of the scientist who said the answers stand "
                                f"(this one {problem}). Nothing was recorded.", code=2)
    if orcid is not None and not M.ORCID_RE.fullmatch(orcid):
        raise M.MutationRefused("--orcid must look like 0000-0000-0000-0000 (last character may be X).", code=2)
    bundle_dir = Path(bundle_dir)
    q = shlex.quote(str(bundle_dir))
    ids = list(dict.fromkeys(str(i).strip() for i in doubt_ids or () if i is not None and str(i).strip()))
    if not ids:
        raise M.MutationRefused(f"Name at least one answer worth a check with --confirm <id> (`isaac bundle doubts {q}` "
                                "lists them). Nothing was recorded.", code=2)
    name = str(by).strip()
    with M.locked(bundle_dir):
        bundle = M.load(bundle_dir)
        now = current_doubts(bundle)
        open_by = {d.doubt_id: d for d in now["open"]}
        done_by = {d.doubt_id: (d, e) for d, e in now["confirmed"]}
        unknown = [i for i in ids if i not in open_by and i not in done_by]
        if unknown:
            raise M.MutationRefused(
                f"{len(unknown)} of the ids given name no answer worth a check in this bundle now "
                f"({', '.join(unknown[:5])}{', ...' if len(unknown) > 5 else ''}): the answer may have changed since the "
                f"list was read. Run `isaac bundle doubts {q}` for the list as it is now, read it to the scientist again, "
                "and confirm from that. Nothing was recorded.", code=6)
        new = [open_by[i] for i in ids if i in open_by]
        already = [i for i in ids if i in done_by]
        if not new:
            first = done_by[already[0]][1]
            k = _answers([done_by[i][0] for i in already])
            return {"recorded": False, "already_confirmed": already,
                    "statement": (f"Already noted: {(first.get('decided_by') or {}).get('name')} said {_stands(k)}; "
                                  "nothing was recorded again.")}
        if len(new) > B.MAX_DOUBTS_CONFIRMED:
            raise M.MutationRefused(f"{len(new)} answers worth a check are more than one yes records "
                                    f"({B.MAX_DOUBTS_CONFIRMED}); confirm them a few at a time. Nothing was recorded.",
                                    code=5)
        n = _answers(new)
        said = f"{name} checked {n} answer{'' if n == 1 else 's'} worth a check and says {_stands(n)}"
        out: dict = {"confirmed": [_brief(d) for d in new], **({"already_confirmed": already} if already else {})}
        if dry_run:
            return {"recorded": False, "dry_run": True, **out,
                    "statement": f"It would be noted that {said}; nothing was recorded."}
        decisions = bundle.setdefault("scientist_decisions", [])
        if len(decisions) + 1 > B.MAX_SCIENTIST_DECISIONS:
            raise M.MutationRefused(M.log_full_message("scientist_decisions", len(decisions), 1,
                                                       B.MAX_SCIENTIST_DECISIONS), code=5)
        entry = {
            "decision_id": f"d-{len(decisions) + 1:05d}",
            "target": {"kind": "experiment", "id": "experiment"},
            "decision": B.CONFIRM_DOUBTS_DECISION,
            "value": [{"kind": d.kind, "target": dict(d.target), "value": d.value, "value_key": d.value_key} for d in new],
            "chosen_reading_index": None,
            "decided_by": M._decider(name, orcid),
            "decided_utc": M.now_utc(),
            "method": "scientist_answer",
            "note": note,
            "batch_id": None,
        }
        decisions.append(entry)
        M.save_bundle(bundle_dir, bundle)
    return {"recorded": True, "decision_id": entry["decision_id"], **out,
            "statement": f"Noted: {said}; nothing was changed."}
