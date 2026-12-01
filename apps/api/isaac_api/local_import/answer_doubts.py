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
candidates of the same field and run (a correction of a candidate is never compared with the candidate it replaces),
the beamtime-level candidates a missing value carries (``beamtime_context_candidate_ids``), and, for a filter label,
the filter the run's record group reads (:func:`labels.filter_evidence_by_run`). Only a parser value whose own line
supports it counts: never a Claude reading, anchored knowledge, a fill, or a parser value a reading says its locator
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
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Mapping, Sequence

from . import bundle as B

DOUBT_KINDS = ("contradicts_files", "edge_not_scanned", "outside_beamtime_times", "absorber_not_in_formula")

_NUMBER = re.compile(r"[-+]?\d+(\.\d+)?([eE][-+]?\d+)?")
#: the evidence a file reading counts on: a parser's own line supporting it
_FILE_METHOD, _FILE_RELATION = "deterministic_parser", "supports"


@dataclass(frozen=True)
class Doubt:
    """One answer worth a check. ``doubt_id`` names kind, target and value (never the evidence): the same doubt about
    the same answer has the same id on every run, and a moved locator does not change it. ``value_key`` is the
    answer's normal form (:func:`value_key`); ``statement`` is the plain sentence said to the scientist."""

    doubt_id: str
    kind: str
    target: Mapping[str, str]
    value: Any
    value_key: str
    field_path: str | None
    run_ids: tuple[str, ...]
    statement: str
    evidence: tuple[Mapping, ...]

    def as_json(self) -> dict:
        """Every field but ``value_key``; tuples as lists."""
        return {"doubt_id": self.doubt_id, "kind": self.kind, "target": dict(self.target), "value": self.value,
                "field_path": self.field_path, "run_ids": list(self.run_ids), "statement": self.statement,
                "evidence": [dict(e) for e in self.evidence]}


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


def value_key(path: str | None, value: Any) -> str:
    """The normal form of ``value`` at ``path`` as text: answers :func:`same_answer` calls the same share it."""
    from . import labels as L

    if path == L.FILTER_PATH and (n := _filter_n(value)) is not None:
        return str(n)
    if _utc_path(path) and (t := _instant(value)) is not None:
        return t.astimezone(timezone.utc).isoformat()
    if _number_like(value):
        return repr(float(value))
    if isinstance(value, str):
        return value.strip().casefold()
    return json.dumps(value, sort_keys=True, default=str)


def doubt_id(kind: str, target: Mapping, value_key: str) -> str:
    raw = json.dumps([kind, target.get("kind"), target.get("id"), value_key])
    return "doubt-" + hashlib.sha256(raw.encode("utf-8")).hexdigest()[:12]


def make_doubt(kind: str, *, target: Mapping, value: Any, value_key: str, field_path: str | None,
               run_ids: Sequence[str], statement: str, evidence: Sequence[Mapping]) -> Doubt:
    if kind not in DOUBT_KINDS:
        raise ValueError(f"unknown doubt kind {kind!r}")
    if not target.get("kind") or not target.get("id"):
        raise ValueError(f"a doubt names its target's kind and id, got {dict(target)!r}")
    t = {"kind": str(target["kind"]), "id": str(target["id"])}
    return Doubt(doubt_id=doubt_id(kind, t, value_key), kind=kind, target=t, value=value, value_key=value_key,
                 field_path=field_path, run_ids=tuple(run_ids), statement=statement,
                 evidence=tuple(dict(e) for e in evidence))


# --- the bundle, read once ----------------------------------------------------------------------------------------------


class Index:
    """What the checks read from one bundle, read once: build it once per bundle read and pass it to every check."""

    def __init__(self, bundle: Mapping):
        self.bundle = bundle
        self.candidates: dict[str, Mapping] = {}
        #: (field path, run id or None) -> the candidates of that fact
        self.by_fact: dict[tuple[str | None, str | None], list[Mapping]] = {}
        for c in bundle.get("candidates") or ():
            if c.get("candidate_id"):
                self.candidates[c["candidate_id"]] = c
                self.by_fact.setdefault((c.get("target_field_path"), c.get("run_id")), []).append(c)
        #: candidate id -> the disagreements on it
        self.conflicts_of: dict[str, list[Mapping]] = {}
        for cf in bundle.get("conflicts") or ():
            if cf.get("candidate_id"):
                self.conflicts_of.setdefault(cf["candidate_id"], []).append(cf)
        #: the candidates a reading says the parser's own line does not support
        self.suspect = {str(t.get("id")) for i in bundle.get("ai_interpretations") or ()
                        if isinstance(i, Mapping) and i.get("strength") == B.CONTRADICTS_LOCATOR
                        and isinstance(t := i.get("target"), Mapping) and t.get("kind") == "candidate"}
        self._filters: dict[str, dict] | None = None

    @property
    def filters(self) -> dict[str, dict]:
        """``labels.filter_evidence_by_run``, read on first use (it reads the record groups)."""
        if self._filters is None:
            from . import labels as L

            self._filters = L.filter_evidence_by_run(self.bundle)
        return self._filters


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
    # an answer equal to one of the readings the files disagree on: the scientist chose one (compared by normal form
    # too: a local time with no zone is no instant, yet the scientist may pick it as written)
    key = value_key(path, value)
    if any(same_answer(path, value, r) or value_key(path, r) == key
           for r in _disagreeing_readings(index, own_id) if r is not None):
        return []
    if kind == "missing_value":
        others = [index.candidates[c] for c in obj.get("beamtime_context_candidate_ids") or () if c in index.candidates]
    else:
        others = [c for c in index.by_fact.get((path, obj.get("run_id")), ()) if c.get("candidate_id") != own_id]
    read = [r for c in others if (r := _file_reading(index, c, path)) is not None]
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
    ``None`` when it states none."""
    literal = entry.get("literal") if isinstance(entry, Mapping) else None
    m = _SCANNED_RANGE.search(literal) if isinstance(literal, str) else None
    if m is None:
        return None
    try:
        lo, hi = float(m.group(1)), float(m.group(2))
    except ValueError:
        return None
    return (lo, hi) if lo <= hi else None


def scanned_ranges(bundle: Mapping, group: Mapping, index: Index | None = None) -> list[dict]:
    """The energy ranges ``group`` was scanned over, from evidence the bundle holds: ``[{"range_eV": [lo, hi],
    "relative_path", "locator"}]``. A processing result of the group (one that applies) with a merge step energy grid,
    and each scanned-edge entry of the group's runs."""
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
                    and all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in grid) and grid[0] <= grid[1]):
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
            path = cand.get("target_field_path")
            if not _utc_path(path) or (read := _file_reading(index, cand, path)) is None:
                continue
            if (t := _instant(read[0]["reading"])) is not None:
                found.append((t, read[0]))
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
        span = file_time_span(bundle, index)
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
