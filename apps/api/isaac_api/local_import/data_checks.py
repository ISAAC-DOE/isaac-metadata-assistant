"""WHAT THE MEASURED DATA SAYS ACROSS ONE BEAMTIME (slice 5e, DEC-104). Stdlib only; reads the bundle, writes nothing.

Each processed group carries what its own scans state (``processing/measured.py``: each scan's header settings and
I0 count rate, the I0 gain, the white line, E0's uncertainty). This module reads those blocks across the groups of
ONE beamtime (one bundle) and says what they show together. Everything here is INFORMATION: evidence beside a
question or on the review page, never a value, never a decision, never a flag that blocks. The scientist decides.

* :func:`filter_witnesses`: when a run's file name and its scan headers state different attenuator (filter)
  settings, the run's I0 count rate per second is compared with the rate the beamtime's OTHER scans read at each
  filter (the ladder is derived from this beamtime's data, never written in: at the beamline measured on 28 Nov
  2026 the filter sat before I0 and I0's rate separated the settings by large factors). A measured witness on the
  existing conflict; which reading is right stays the scientist's word.
* :func:`gain_changes`: an I0 amplifier gain change inside one group, or between the groups of one sample.
* :func:`repeated_standards`: the same standard measured more than once in the beamtime: the spread of its E0 and
  white-line energy against their own noise.
* :func:`logbook_vs_data`: a logbook note that says a sample did not work, or that the first scans were still
  changing, beside what the data measured (the white line across the sample's potentials against the other
  samples'; the per-scan white line in scan order). Evidence only: it never overrides the logbook.
* :func:`edge_step_trends`: each sample series' raw edge step, last over first, and gain-corrected where every group
  states its gain. No cause is stated.
* :func:`potential_responses`: a series whose spectrum barely changes across the potentials its names state is put
  to the scientist as a plain question, never as an error.
* :func:`standard_for`: the beamtime's own standard for a group's ``edge_shift`` descriptor (records.py): the one
  reference group of the same absorber and edge in THIS bundle with a usable curve. Never another beamtime's.

NOT DONE: a cross-beamtime energy note (the same standard's white line against an earlier beamtime's). Nothing the
bundle or the opt-in answer memory keeps holds another beamtime's measured value (the memory keeps scientists'
answers only), so there is nothing to compare with: :data:`CROSS_BEAMTIME_SKIPPED` says so where the checks are shown.
"""

from __future__ import annotations

import math
import re
import statistics
from typing import Any, Iterable, Mapping, Sequence

from . import bundle as B

RULE_ID = "isaac.data_checks.beamtime.v1"
V1 = "isaac.xas.v1"
#: a run's rate matches a filter's rung when within this factor of the rung's median
MATCH_FACTOR = 1.5
#: another reading's rung must sit at least this factor away for the rate to say which reading it matches; and the
#: ladder must hold two rungs this far apart (the filter moves I0 at this beamline at all)
SEPARATION_FACTOR = 2.0
#: a rung needs this many scans to be matched
MIN_RUNG_SCANS = 2
#: a series' white-line (or E0) range is "barely changes" when within this many times its own scan-to-scan noise ...
FLAT_NOISE_MULT = 3.0
#: ... or below this fraction of the median range of the beamtime's other series (two or more of them)
FLAT_RELATIVE = 0.5
#: a series needs this many distinct named potentials for the potential-response question
MIN_POTENTIALS = 3
#: a repeated standard's spread is "beyond its noise" above this many times its largest sigma
REPEAT_NOISE_MULT = 3.0
#: logbook words that say a sample did not work, and that the first scans were still changing
BAD_WORDS = re.compile(r"\b(?:did\s*n[o']?t\s+work|does\s*n[o']?t\s+work|not\s+work(?:ing)?|bad|failed|no\s+good|"
                       r"useless|broken|discard(?:ed)?\s+(?:the\s+)?sample)\b", re.IGNORECASE)
EVOLVING_WORDS = re.compile(r"\b(?:evolv\w*|still\s+chang\w*|settl\w*|stabili[sz]\w*|not\s+(?:yet\s+)?stable|"
                            r"drift\w*)\b", re.IGNORECASE)
MAX_ROWS = 12

CROSS_BEAMTIME_SKIPPED = ("A cross-beamtime energy check is not made: nothing this beamtime's bundle or the answer "
                          "memory keeps holds another beamtime's measured white line or edge (the memory keeps "
                          "scientists' answers only), so there is nothing to compare with.")
NOT_A_DECISION = "This is measured evidence, not a decision: you decide."
#: slice 5g (the review page): what every check shares, said ONCE above them on the page (each item's ``brief`` leaves it
#: out; its ``said`` keeps it, for every other reader)
SHARED_SAID = ("Checks of the measured data across this beamtime, for your look. They are evidence beside your files "
               "and your logbook, never over them: none changes a value, holds a record back or states a cause. You "
               "decide.")
#: slice 5g: the I0 gain assumption, said once for every check that scales by a stated gain
GAIN_ASSUMPTION = ("Where scans state different I0 gains, the gain is taken to be the I0 amplifier's A/V sensitivity, "
                   "so the I0 reading scales as one over it: count rates are scaled to one gain before they are "
                   "compared, and an edge step is compared once the gain is taken out. The normalised curves are "
                   "unaffected, and nothing is corrected.")


# --- reading the bundle ----------------------------------------------------------------------------------------------


def _num(x: Any) -> float | None:
    if isinstance(x, bool):
        return None
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def _usable(r: Mapping) -> bool:
    return (r.get("protocol_id") == V1 and not B.processing_not_applicable(r) and r.get("state") != B.STATE_REJECTED
            and bool((r.get("outputs") or {}).get("files")))


def _results_by_group(bundle: Mapping) -> dict[str, list[Mapping]]:
    out: dict[str, list[Mapping]] = {}
    for r in bundle.get("processing_results") or ():
        if isinstance(r, Mapping):
            out.setdefault(str(r.get("group_id")), []).append(r)
    return out


def curve_of_record(bundle: Mapping, gid: str, mine: Sequence[Mapping] | None = None) -> Mapping | None:
    """The v1 result a group's record composes from, as records.py chooses it: the one approved result, else the
    one the clean-curve rule took. ``None`` otherwise (two approved, none, a waiting curve). ``mine``: the group's
    results, when the caller has them indexed."""
    if mine is None:
        mine = [r for r in bundle.get("processing_results") or () if r.get("group_id") == gid]
    approved = [r for r in mine if r.get("state") == B.STATE_SCIENTIST_CONFIRMED and not B.processing_not_applicable(r)]
    if len(approved) == 1:
        return approved[0] if _usable(approved[0]) else None
    if approved:
        return None
    taken = [r for r in mine if B.taken_rule(r) == B.CURVE_CLEAN_RULE_ID and _usable(r)]
    return taken[0] if taken else None


def latest_curve(bundle: Mapping, gid: str, mine: Sequence[Mapping] | None = None) -> Mapping | None:
    """The v1 result the checks read for a group: its curve of record, else its latest usable one (waiting or
    not): the checks are information, so a curve that still waits for the scientist is read too."""
    if mine is None:
        mine = [r for r in bundle.get("processing_results") or () if r.get("group_id") == gid]
    got = curve_of_record(bundle, gid, mine)
    if got is not None:
        return got
    usable = [r for r in mine if _usable(r)]
    return usable[-1] if usable else None


def _live_groups(bundle: Mapping) -> list[Mapping]:
    return [g for g in bundle.get("record_groups") or () if isinstance(g, Mapping)
            and g.get("status") in B.LIVE_GROUP_STATUSES and isinstance(g.get("group_id"), str)]


def _basis(g: Mapping, cat: str) -> Mapping:
    b = g.get("basis") if isinstance(g.get("basis"), Mapping) else {}
    part = b.get(cat)
    return part if isinstance(part, Mapping) else {}


def sample_key(g: Mapping) -> str | None:
    """The sample a group measures, as its grouping basis reads it (every sample reading, joined)."""
    vals = []
    for k, part in sorted(_basis(g, "sample").items()):
        if isinstance(part, Mapping) and part.get("kind") != "conflicting" and part.get("value") is not None:
            v = part["value"]
            vals.append(f"{k}={'+'.join(sorted(map(str, v))) if isinstance(v, list) else v}".lower())
    return "; ".join(vals) or None


def sample_words(g: Mapping) -> str | None:
    """The sample a group measures in the files' own words (its sample readings' values), for a sentence."""
    vals = []
    for _k, part in sorted(_basis(g, "sample").items()):
        if isinstance(part, Mapping) and part.get("kind") != "conflicting" and part.get("value") is not None:
            v = part["value"]
            vals.append("/".join(sorted(map(str, v))) if isinstance(v, list) else str(v))
    return " ".join(dict.fromkeys(vals)) or None


def _literal(part: Mapping, candidates: Mapping[str, Mapping] | None) -> str:
    """A basis reading as the files write it: the most common literal of its candidates' evidence whose letters match
    the reading (the reading itself when none does)."""
    from collections import Counter

    v = part["value"]
    values = sorted(map(str, v)) if isinstance(v, list) else [str(v)]
    lits: Counter = Counter()
    for cid in part.get("candidate_ids") or ():
        for e in (candidates or {}).get(cid, {}).get("evidence") or ():
            lit = e.get("literal_value") if isinstance(e, Mapping) and e.get("method") != "ai_interpretation" else None
            if isinstance(lit, str) and lit.strip():
                lits[lit.strip()] += 1
    said = []
    for x in values:
        same = [lit for lit, _n in lits.most_common() if lit.casefold() == x.casefold()]
        said.append(same[0] if same else x)
    return "/".join(said)


def _usable_parts(g: Mapping, cat: str) -> list[tuple[str, Mapping]]:
    return [(k, part) for k, part in sorted(_basis(g, cat).items())
            if isinstance(part, Mapping) and part.get("kind") != "conflicting" and part.get("value") is not None]


#: the sample readings said first and last ("IrTiO2, 0p5nm, electrode 07": the name, then the rest, the number last)
_SAMPLE_FIRST, _SAMPLE_LAST = ("sample_name",), ("sample_or_electrode_number",)


def sample_said(g: Mapping, candidates: Mapping[str, Mapping] | None = None) -> str | None:
    """slice 5g: the sample a group measures AS THE FILES WRITE IT ("JK2, electrode 03"; "IrTiO2, 0p5nm, electrode
    07"): each sample reading's literal from its candidates' evidence, the name first, the electrode or specimen number
    last and said as such. Words only: nothing reads this as a value."""
    parts = _usable_parts(g, "sample")
    parts.sort(key=lambda kp: (0 if kp[0] in _SAMPLE_FIRST else 2 if kp[0] in _SAMPLE_LAST else 1, kp[0]))
    said = [f"electrode {_literal(part, candidates)}" if k in _SAMPLE_LAST else _literal(part, candidates)
            for k, part in parts]
    return ", ".join(dict.fromkeys(said)) or None


def _token_position(part: Mapping, candidates: Mapping[str, Mapping] | None) -> int:
    for cid in part.get("candidate_ids") or ():
        for e in (candidates or {}).get(cid, {}).get("evidence") or ():
            m = re.search(r"filename token (\d+)", str((e or {}).get("locator") or ""))
            if m:
                return int(m.group(1))
    return 999


#: a condition read from a header (a bare number) is said with its name
_CONDITION_NAMES = {"filter": "filter", "emission_energy": "emission", "potential_magnitude": "potential",
                    "scan_header_potential": "potential", "ph": "pH", "temperature_statement": "temperature",
                    "step_number": "step", "flow_rate": "flow"}


def conditions_said(g: Mapping, candidates: Mapping[str, Mapping] | None = None) -> list[str]:
    """slice 5g (review, minor): the conditions a group's grouping basis reads (the potential, the cycling history,
    the filter, ...) as the files write them: a file-name token as it is ("800mV", "after500Cycling"), a header
    value with its name ("filter 10"), in the file name's order: what tells two records of one sample apart, for the
    review page's record summary. Words only."""
    out = []
    for k, part in sorted(_usable_parts(g, "conditions"), key=lambda kp: (_token_position(kp[1], candidates), kp[0])):
        lit = next((str(e.get("literal_value")).strip() for cid in part.get("candidate_ids") or ()
                    for e in (candidates or {}).get(cid, {}).get("evidence") or ()
                    if isinstance(e, Mapping) and "filename token" in str(e.get("locator") or "")
                    and isinstance(e.get("literal_value"), str) and e["literal_value"].strip()), None)
        v = part["value"]
        out.append(lit if lit and not re.fullmatch(r"[\d.,+-]+", lit) else f"{_CONDITION_NAMES.get(k, k.replace('_', ' '))} "
                          f"{'/'.join(map(str, v)) if isinstance(v, list) else v}")
    return list(dict.fromkeys(out))


def named_potential(g: Mapping) -> float | None:
    """The potential a group's file names state (``potential_magnitude``, as the grouping read it), or ``None``."""
    part = _basis(g, "conditions").get("potential_magnitude")
    return _num(part.get("value")) if isinstance(part, Mapping) and part.get("kind") == "value" else None


def _labels(bundle: Mapping) -> dict[str, str]:
    from .records import group_labels

    try:
        return group_labels(bundle)
    except Exception:  # noqa: BLE001 - a label is a nicety
        return {}


class _View:
    """The groups, their results and labels, read once."""

    def __init__(self, bundle: Mapping):
        self.bundle = bundle
        self.groups = _live_groups(bundle)
        self.by_gid = {g["group_id"]: g for g in self.groups}
        idx = _results_by_group(bundle)
        self.results_of = idx
        self.result = {gid: latest_curve(bundle, gid, idx.get(gid, [])) for gid in self.by_gid}
        self.labels = _labels(bundle)
        self.run_stem = {r.get("run_id"): r.get("stem") for r in bundle.get("runs") or () if isinstance(r, Mapping)}
        self.cands = {c.get("candidate_id"): c for c in bundle.get("candidates") or () if isinstance(c, Mapping)}

    def label(self, gid: str) -> str:
        return self.labels.get(gid) or "a record group"

    def words(self, key: str) -> str:
        """A sample key in the files' own words (the first group of that sample says it)."""
        g = next((g for g in self.groups if sample_key(g) == key), None)
        return (sample_words(g) if g is not None else None) or key

    def said(self, key: str) -> str:
        """slice 5g: a sample key as the files write it (:func:`sample_said`), for the review page's short lines."""
        g = next((g for g in self.groups if sample_key(g) == key), None)
        return (sample_said(g, self.cands) if g is not None else None) or self.words(key)

    def series(self, role: str = "sample") -> dict[str, list[str]]:
        """``{sample key: [group ids]}`` of the groups of ``role`` with a v1 result."""
        out: dict[str, list[str]] = {}
        for g in self.groups:
            if g.get("role", "sample") != role or self.result.get(g["group_id"]) is None:
                continue
            k = sample_key(g)
            if k:
                out.setdefault(k, []).append(g["group_id"])
        return out

    def gain_ref(self) -> float | None:
        """The I0 gain most scans state (rates of scans at another stated gain are scaled to it), or ``None``."""
        if not hasattr(self, "_gref"):
            gains = [g for gid in self.by_gid for x in self.scans(gid) if (g := _num(x.get("i0_gain"))) and g > 0]
            self._gref = statistics.mode(gains) if gains else None
        return self._gref

    def rate(self, x: Mapping) -> float | None:
        """A scan's I0 count rate per second, scaled to :meth:`gain_ref` when it states another gain: the I0 reading
        scales as one over the amplifier gain the header states, so rates at two gains compare only once scaled."""
        r, g, ref = _num(x.get("i0_per_s")), _num(x.get("i0_gain")), self.gain_ref()
        if r is None:
            return None
        return r * g / ref if g and ref and g > 0 else r

    def scans(self, gid: str) -> list[Mapping]:
        r = self.result.get(gid) or {}
        return [x for x in (r.get("acquisition") or {}).get("scans") or () if isinstance(x, Mapping)]

    def first_time(self, gid: str) -> str | None:
        times = sorted(str(x["time_local"]) for x in self.scans(gid) if x.get("kept") and x.get("time_local"))
        return times[0] if times else None

    def gain(self, gid: str) -> float | None:
        stated = ((self.result.get(gid) or {}).get("acquisition") or {}).get("i0_gain") or {}
        vals = stated.get("stated") or []
        return _num(vals[0]) if len(vals) == 1 else None

    def white_line(self, gid: str) -> Mapping:
        wl = (self.result.get(gid) or {}).get("white_line")
        return wl if isinstance(wl, Mapping) and wl.get("applies") else {}

    def e0(self, gid: str) -> tuple[float | None, float | None]:
        e = (self.result.get(gid) or {}).get("e0") or {}
        return _num(e.get("e0_eV")), _num((e.get("uncertainty") or {}).get("sigma_eV"))

    def step(self, gid: str) -> float | None:
        return _num(((self.result.get(gid) or {}).get("outputs") or {}).get("edge_step"))


def _fmt_rate(x: float) -> str:
    return f"{x:,.0f}" if x >= 100 else f"{x:.3g}"


def _g(x: float) -> str:
    return f"{x:.3g}"


# --- 1. the attenuator, from the I0 count rate -----------------------------------------------------------------------


def _is_filter_conflict(c: Mapping, cand: Mapping[str, Mapping]) -> bool:
    if str(c.get("subject") or "") == "filter":
        return True
    cc = cand.get(c.get("candidate_id")) or {}
    return cc.get("statement_key") == "filter"


def _reading_source(reading: Mapping) -> str:
    locs = " ".join(str(w.get("locator") or "") for w in reading.get("witnesses") or () if isinstance(w, Mapping))
    if "header" in locs:
        return "the scan headers"
    if "filename" in locs:
        return "the file name"
    return "another file"


def ladder(view: _View, exclude_runs: Iterable[str] = ()) -> dict[int, dict]:
    """``{filter: {median, min, max, scans}}``: the I0 count rate per second each header-stated filter setting reads
    over this beamtime's scans, leaving out the runs in ``exclude_runs`` (stems)."""
    from .labels import filter_number

    skip = set(exclude_runs)
    seen: set[str] = set()
    rates: dict[int, list[float]] = {}
    for gid in view.by_gid:
        for x in view.scans(gid):
            sid = str(x.get("scan_id"))
            if sid in seen or x.get("run") in skip:
                continue
            seen.add(sid)
            f, rate = filter_number(x.get("filter")), view.rate(x)
            if f is None or rate is None or rate <= 0:
                continue
            rates.setdefault(f, []).append(rate)
    return {f: {"median": statistics.median(v), "min": min(v), "max": max(v), "scans": len(v)}
            for f, v in sorted(rates.items())}


def _factor(a: float, b: float) -> float:
    return max(a / b, b / a) if a > 0 and b > 0 else math.inf


def _open_filter_conflicts(bundle: Mapping) -> list[Mapping]:
    cand = {c.get("candidate_id"): c for c in bundle.get("candidates") or () if isinstance(c, Mapping)}
    return [c for c in bundle.get("conflicts") or () if isinstance(c, Mapping) and _is_filter_conflict(c, cand)]


def _scan_list(nums: Sequence[Any]) -> str:
    ns = sorted(n for n in nums if isinstance(n, int))
    if not ns:
        return "?"
    parts, start, prev = [], ns[0], ns[0]
    for n in ns[1:] + [None]:
        if n is not None and n == prev + 1:
            prev = n
            continue
        parts.append(f"{start}" if start == prev else f"{start}-{prev}")
        if n is not None:
            start = prev = n
    return ", ".join(parts)


def filter_witness(bundle: Mapping, conflict: Mapping, view: _View | None = None) -> dict | None:
    """The count-rate witness on ONE filter conflict, or ``None`` when its runs have no I0 rate measured (no v1
    result reads them, or no count-time column).

    Each scan is judged against the rung of ITS OWN header's filter (independent review on the real beamtimes, 28 Nov
    2026: a run whose filter changed within it read as one median gave a wrong verdict). When the run's scans state
    more than one filter in their headers, ``verdict`` is ``changed_within_run`` (every scan with a rung matches its own
    header's filter) or ``cannot_tell``; only with one header value is the run judged as a whole, file name against
    header: ``matches`` (that reading's rung, the other's far), ``cannot_exclude`` (it matches one reading's rung and the
    other reading has no rung in this beamtime to compare with) or ``cannot_tell``."""
    from .labels import filter_number

    view = view or _View(bundle)
    runs = [s for s in (view.run_stem.get(r) for r in conflict.get("run_ids") or ()) if s]
    if not runs:
        return None
    seen: set = set()
    scans: list[tuple[Any, int | None, float]] = []           # (scan number, its header's filter, its rate)
    for gid in view.by_gid:
        for x in view.scans(gid):
            if x.get("run") in runs and str(x.get("scan_id")) not in seen and (r := view.rate(x)) and r > 0:
                seen.add(str(x.get("scan_id")))
                scans.append((x.get("scan"), filter_number(x.get("filter")), r))
    if not scans:
        return None
    conflicted = {view.run_stem.get(r) for c in _open_filter_conflicts(bundle) for r in c.get("run_ids") or ()}
    lad = ladder(view, exclude_runs={s for s in conflicted if s} | set(runs))
    rate = statistics.median(r for _n, _f, r in scans)
    readings = []
    for rd in conflict.get("readings") or ():
        if not isinstance(rd, Mapping):
            continue
        f = filter_number(rd.get("value"))
        rung = lad.get(f) if f is not None else None
        readings.append({"value": rd.get("value"), "filter": f, "source": _reading_source(rd),
                         "rung": rung, "factor": round(_factor(rate, rung["median"]), 2) if rung else None})
    separated = any(_factor(a["median"], b["median"]) >= SEPARATION_FACTOR
                    for i, a in enumerate(lad.values()) for b in list(lad.values())[i + 1:])
    out: dict = {"rule_id": RULE_ID, "conflict_id": conflict.get("conflict_id"),
                 "run_ids": list(conflict.get("run_ids") or ()), "runs": runs, "scans": len(scans),
                 "rate_per_s": round(rate, 1), "ladder": lad, "readings": readings, "matches": None}
    ref = view.gain_ref()
    scaled = ref is not None and any(_num(x.get("i0_gain")) not in (None, ref) for gid in view.by_gid
                                     for x in view.scans(gid))
    rungs = "; ".join(f"filter {f}: {_fmt_rate(r['median'])} per s ({r['scans']} scan{'s' if r['scans'] != 1 else ''})"
                      for f, r in lad.items()) or "no other scan states a filter with a count time"
    gain_said = (f"; rates at another stated I0 gain are scaled to gain {_g(ref)}, assuming the gain is the I0 "
                 "amplifier's A/V sensitivity (the I0 reading scales as one over it)" if scaled else "")
    ladder_said = f"This beamtime's other scans, by the filter their headers state: {rungs}{gain_said}."
    own = sorted({f for _n, f, _r in scans if f is not None})
    if len(own) > 1:
        # THE FILTER CHANGED WITHIN THE RUN: each scan against the rung of its own header's filter
        parts, all_match, judged = [], True, 0
        out["by_header"] = []
        for f in own:
            mine = [(n, r) for n, ff, r in scans if ff == f]
            med = statistics.median(r for _n, r in mine)
            rung = lad.get(f)
            fac = _factor(med, rung["median"]) if rung else None
            ok = rung is not None and rung["scans"] >= MIN_RUNG_SCANS and fac <= MATCH_FACTOR
            if rung is not None:
                judged += 1
                all_match &= ok
            out["by_header"].append({"filter": f, "scans": [n for n, _r in mine], "rate_per_s": round(med, 1),
                                     "matches_own_header": ok if rung is not None else None})
            parts.append(f"scan(s) {_scan_list([n for n, _r in mine])} (headers: filter {f}): {_fmt_rate(med)} per s, "
                         + ("which matches" if ok else "which does not match" if rung else "no rung for")
                         + f" filter {f}" + (f" ({_fmt_rate(rung['median'])} per s)" if rung else " in this beamtime"))
        both_headers = all(x["source"] == "the scan headers" for x in readings)
        if judged and all_match and separated:
            out["verdict"] = "changed_within_run"
            unmatched = [x for x in out["by_header"] if x["matches_own_header"] is None]
            if unmatched:
                # re-review: never "each scan matches" when some scan's filter had nothing to be compared with
                matched = [x for x in out["by_header"] if x["matches_own_header"]]
                tail = (" The filter changed within the run: scan(s) "
                        + _scan_list([n for x in matched for n in x["scans"]])
                        + " match their own header's filter; scan(s) "
                        + "; ".join(f"{_scan_list(x['scans'])} (filter {x['filter']})" for x in unmatched)
                        + " could not be compared, as no other scan of this beamtime is at that filter"
                        + ("; both readings are scan headers, of different scans" if both_headers else "") + ".")
            else:
                tail = (" Each scan's rate matches its own header's filter (it changed within the run)"
                        + ("; both readings are scan headers, of different scans" if both_headers else "") + ".")
        else:
            out["verdict"] = "cannot_tell"
            tail = (" The scans' rates do not each match their own header's filter, so the rate cannot say which "
                    "reading is right." if separated else
                    f" The filter settings here do not separate I0's rate by a factor of {SEPARATION_FACTOR:g}, so the "
                    "rate cannot say which reading is right.")
        head = (f"The scans of {', '.join(runs)} state different filters in their own headers, so each is judged "
                f"against its own: " + "; ".join(parts) + ". " + ladder_said)
        out["statement"] = head + tail + " " + NOT_A_DECISION
        # slice 5g: the review page's line, without the ladder and the gain assumption it says once above the checks
        out["brief"] = (f"The scans of {', '.join(runs)} state different filters in their own headers; each against "
                        "its own: " + "; ".join(parts) + "." + tail)
        out["gain_scaled"] = scaled
        return out
    near = [x for x in readings if x["rung"] and x["rung"]["scans"] >= MIN_RUNG_SCANS and x["factor"] <= MATCH_FACTOR]
    one = len({x["filter"] for x in near}) == 1
    others = [x for x in readings if near and x["filter"] != near[0]["filter"]]
    far = one and all(x["rung"] is not None and x["factor"] >= SEPARATION_FACTOR for x in others)
    missing = [x for x in others if x["rung"] is None]
    if near and one and separated and far:
        out["verdict"], out["matches"] = "matches", near[0]["filter"]
    elif near and one and separated and missing and all(x["rung"] is None or x["factor"] >= SEPARATION_FACTOR
                                                        for x in others):
        out["verdict"], out["matches"] = "cannot_exclude", near[0]["filter"]
    else:
        out["verdict"] = "cannot_tell"
    head = (f"I0 count rate of {', '.join(runs)}: {_fmt_rate(rate)} per s (median over {len(scans)} scan(s), all "
            f"stating filter {own[0] if own else '?'} in their headers). " + ladder_said)
    if out["verdict"] == "matches":
        m = near[0]
        tail = f" The rate matches filter {m['filter']}, the reading of {m['source']}."
    elif out["verdict"] == "cannot_exclude":
        m = near[0]
        tail = (f" The rate matches filter {m['filter']}, the reading of {m['source']}; no other scan of this beamtime "
                f"is recorded at filter {', '.join(str(x['filter']) for x in missing)}, so that reading cannot be "
                "excluded.")
    elif not separated:
        tail = (" The filter settings here do not separate I0's rate by a factor of "
                f"{SEPARATION_FACTOR:g} (the attenuator may not sit before I0), so the rate cannot say which reading "
                "is right.")
    else:
        tail = " The rate does not single out one reading's filter, so it cannot say which is right."
    out["statement"] = head + tail + " " + NOT_A_DECISION
    out["brief"] = (f"{', '.join(runs)}: I0 count rate {_fmt_rate(rate)} per s (median of {len(scans)} scan(s), "
                    f"headers stating filter {own[0] if own else '?'})." + tail)
    out["gain_scaled"] = scaled
    return out


def filter_witnesses(bundle: Mapping, view: _View | None = None) -> list[dict]:
    view = view or _View(bundle)
    out = []
    for c in _open_filter_conflicts(bundle):
        if c.get("value_state") not in (B.STATE_CONFLICTING, B.STATE_NEEDS_REVIEW):
            continue
        w = filter_witness(bundle, c, view)
        if w:
            out.append(w)
    return out


# --- 2. the I0 gain ---------------------------------------------------------------------------------------------------


def gain_changes(view: _View) -> list[dict]:
    out = []
    for gid in view.by_gid:
        blk = ((view.result.get(gid) or {}).get("acquisition") or {}).get("i0_gain") or {}
        if blk.get("changes_within"):
            out.append({"check": "i0_gain_change", "title": "I0 gain changes inside one record", "groups": [gid],
                        "said": f"{view.label(gid)}: {blk.get('statement')}",
                        "brief": f"{view.label(gid)}: {blk.get('statement')}"})
    for key, gids in view.series().items():
        with_gain = [(view.first_time(g) or "", g, view.gain(g)) for g in gids if view.gain(g) is not None]
        if len({round(math.log10(abs(x[2])), 6) for x in with_gain if x[2]}) < 2:
            continue
        with_gain.sort()
        parts, prev = [], None
        for _t, g, gain in with_gain:
            if gain != prev:
                parts.append([gain, []])
                prev = gain
            parts[-1][1].append(g)
        steps = {g: view.step(g) for _t, g, _ in with_gain}
        rows = [{"record": view.label(g), "i0_gain": gain, "edge_step": steps.get(g)} for _t, g, gain in with_gain]
        said = (f"The I0 amplifier gain changes between the records of one sample ({view.words(key)}): "
                + "; then ".join(f"{_g(gain)} for {', '.join(view.label(g) for g in gs[:4])}"
                                 + (f" and {len(gs) - 4} more" if len(gs) > 4 else "") for gain, gs in parts)
                + ". A gain change scales the raw IF/I0, so the raw edge step, by the gain ratio ("
                + ", ".join(f"x{parts[i + 1][0] / parts[i][0]:.3g}" for i in range(len(parts) - 1))
                + "; assuming the gain is the I0 amplifier's A/V sensitivity, so the I0 reading scales as one over it); the normalised curves are unaffected. Nothing is corrected.")
        ratios = ", ".join(f"x{parts[i + 1][0] / parts[i][0]:.3g}" for i in range(len(parts) - 1))
        brief = (f"{view.said(key)}: the I0 gain changes between its records: "
                 + "; then ".join(f"{_g(gain)} for {', '.join(view.label(g) for g in gs[:4])}"
                                  + (f" and {len(gs) - 4} more" if len(gs) > 4 else "") for gain, gs in parts)
                 + f". The raw edge step scales by the gain ratio ({ratios}).")
        out.append({"check": "i0_gain_change", "title": "I0 gain changes within one sample", "groups": [g for _t, g, _ in with_gain],
                    "sample": key, "rows": rows[:MAX_ROWS], "said": said, "brief": brief, "gain_scaled": True})
    return out


def series_gain_note(bundle: Mapping, gid: str) -> str | None:
    """The record's note when the I0 gain of its sample's series changes between records (records.py)."""
    view = _View(bundle)
    for item in gain_changes(view):
        if item.get("sample") and gid in item["groups"]:
            return item["said"]
    return None


# --- 3. a standard measured more than once ----------------------------------------------------------------------------


def repeated_standards(view: _View) -> list[dict]:
    out = []
    for key, gids in view.series(role="reference").items():
        by_edge: dict[str, list[str]] = {}
        for g in gids:
            nm = (view.result.get(g) or {}).get("normalization") or {}
            by_edge.setdefault(f"{nm.get('element')} {nm.get('edge')}", []).append(g)
        for edge, gs in by_edge.items():
            if len(gs) < 2:
                continue
            e0s = [(g, *view.e0(g)) for g in gs if view.e0(g)[0] is not None]
            wls = [(g, _num(view.white_line(g).get("energy_eV")), _num(view.white_line(g).get("energy_sigma_eV")))
                   for g in gs if view.white_line(g)]
            parts, beyond = [], False
            for what, vals in (("E0", e0s), ("white-line energy", wls)):
                vs = [v for _g_, v, _s in vals if v is not None]
                if len(vs) < 2:
                    continue
                spread = max(vs) - min(vs)
                sig = max((s for *_x, s in vals if s is not None), default=None)
                over = sig is not None and spread > REPEAT_NOISE_MULT * sig
                beyond |= over
                parts.append(f"{what} spreads {spread:.2f} eV over {len(vs)} measurements ({min(vs):.2f}-{max(vs):.2f} eV)"
                             + (f", beyond {REPEAT_NOISE_MULT:g} x its largest sigma ({sig:.3f} eV)" if over else
                                f", within {REPEAT_NOISE_MULT:g} x its largest sigma ({sig:.3f} eV)" if sig is not None
                                else ", no sigma to compare with"))
            if not parts:
                continue
            out.append({"check": "repeated_standard", "title": "A standard measured more than once",
                        "groups": gs, "sample": key, "beyond_noise": beyond,
                        "rows": [{"record": view.label(g), "e0_eV": view.e0(g)[0],
                                  "white_line_eV": _num(view.white_line(g).get("energy_eV"))} for g in gs][:MAX_ROWS],
                        "said": (f"The standard {view.words(key)} ({edge}) was measured {len(gs)} times in this beamtime: "
                                 + "; ".join(parts) + ". Shown for your look; nothing is changed."),
                        "brief": f"{view.said(key)} ({edge}), measured {len(gs)} times: " + "; ".join(parts) + "."})
    return out


# --- 4. the potential response, and 5. the edge-step trend ------------------------------------------------------------


def _series_points(view: _View, gids: Sequence[str]) -> tuple[list[tuple[float, float, str]], str, float | None]:
    """``(points, quantity, noise)``: ``(potential, value, group)`` per group with a named potential, the white-line
    energy when every group has one (else E0), and that quantity's median scan-to-scan noise."""
    have_wl = all(view.white_line(g) for g in gids)
    pts, noise = [], []
    for g in gids:
        p = named_potential(view.by_gid[g])
        if p is None:
            continue
        if have_wl:
            wl = view.white_line(g)
            v, n = _num(wl.get("energy_eV")), _num(wl.get("energy_sd_eV"))
        else:
            v, n = view.e0(g)
        if v is not None:
            pts.append((p, v, g))
            if n is not None:
                noise.append(n)
    return pts, ("white-line energy" if have_wl else "E0"), (statistics.median(noise) if noise else None)


def _ranges(view: _View) -> dict[str, dict]:
    out = {}
    for key, gids in view.series().items():
        pts, what, noise = _series_points(view, gids)
        if len({p for p, _v, _g in pts}) < MIN_POTENTIALS:
            continue
        vs = [v for _p, v, _g in pts]
        out[key] = {"points": sorted(pts), "quantity": what, "noise": noise, "range": max(vs) - min(vs)}
    return out


def potential_responses(view: _View, ranges: Mapping[str, dict] | None = None) -> list[dict]:
    ranges = _ranges(view) if ranges is None else ranges
    out = []
    for key, s in ranges.items():
        others = [o["range"] for k, o in ranges.items() if k != key and o["quantity"] == s["quantity"]]
        by_noise = s["noise"] is not None and s["range"] <= FLAT_NOISE_MULT * s["noise"]
        by_others = len(others) >= 2 and s["range"] < FLAT_RELATIVE * statistics.median(others)
        if not (by_noise or by_others):
            continue
        pots = sorted({p for p, _v, _g in s["points"]})
        why = []
        if by_noise:
            why.append(f"within {FLAT_NOISE_MULT:g} x its own scan-to-scan noise ({s['noise']:.3f} eV)")
        if by_others:
            why.append(f"under {FLAT_RELATIVE:g} x the median range of the beamtime's other series "
                       f"({statistics.median(others):.2f} eV over {len(others)})")
        out.append({"check": "potential_response", "title": "A series that barely changes with potential",
                    "groups": [g for _p, _v, g in s["points"]], "sample": key,
                    "question": "The spectrum barely changes across these potentials; is that expected?",
                    "rows": [{"potential_V": p, s["quantity"].replace(" ", "_").replace("-", "_") + "_eV": round(v, 3),
                              "record": view.label(g)} for p, v, g in s["points"]][:MAX_ROWS],
                    "said": (f"Sample {view.words(key)}: the {s['quantity']} spans {s['range']:.2f} eV across {len(pots)} named "
                             f"potentials ({pots[0]:g} to {pots[-1]:g} V), " + " and ".join(why)
                             + ". The spectrum barely changes across these potentials; is that expected? A question "
                               "for you to look at, never an error."),
                    "brief": (f"{view.said(key)}: the {s['quantity']} spans {s['range']:.2f} eV across {len(pots)} "
                              f"named potentials ({pots[0]:g} to {pots[-1]:g} V), " + " and ".join(why) + ".")})
    return out


def edge_step_trends(view: _View) -> list[dict]:
    out = []
    for key, gids in view.series().items():
        pts = sorted((view.first_time(g) or "", g, view.step(g), view.gain(g)) for g in gids if view.step(g))
        if len(pts) < 2:
            continue
        (_t0, g0, s0, k0), (_t1, g1, s1, k1) = pts[0], pts[-1]
        raw = s1 / s0
        corrected = raw * (k0 / k1) if k0 and k1 else None
        all_gain = all(p[3] for p in pts)
        out.append({"check": "edge_step_trend", "title": "The edge step over a series", "groups": [p[1] for p in pts],
                    "sample": key, "ratio_last_over_first": round(raw, 3),
                    "gain_corrected_ratio": round(corrected, 3) if corrected is not None else None,
                    "rows": [{"record": view.label(g), "edge_step": s, "i0_gain": k} for _t, g, s, k in pts][:MAX_ROWS],
                    "said": (f"Sample {view.words(key)}: the raw edge step of its last record ({view.label(g1)}) over its first "
                             f"({view.label(g0)}), in measurement order over {len(pts)} records, is {raw:.2f}"
                             + (f"; {corrected:.2f} once the I0 gain each states is taken out (assuming the gain is the I0 amplifier's A/V sensitivity, so the I0 reading scales as one over it: the raw "
                                "IF/I0 scales with the stated gain)" if corrected is not None and all_gain else
                                "; not every record states its I0 gain, so it is not gain-corrected")
                             + ". No cause is stated."),
                    "brief": (f"{view.said(key)}: raw edge step, last over first over {len(pts)} records in "
                              f"measurement order, {raw:.2f}"
                              + (f"; {corrected:.2f} with the I0 gain taken out" if corrected is not None and all_gain
                                 else "; not gain-corrected, as not every record states its I0 gain") + "."),
                    "gain_scaled": corrected is not None and all_gain})
    return out


# --- 6. the logbook beside the data -----------------------------------------------------------------------------------


def _note_text(n: Mapping) -> str:
    return " ".join(str(n.get(k) or "") for k in ("reason", "quote"))


def logbook_vs_data(view: _View, ranges: Mapping[str, dict] | None = None) -> list[dict]:
    ranges = _ranges(view) if ranges is None else ranges
    out = []
    bad_seen: dict[tuple, dict] = {}            # one item per note, naming every record it reaches
    for gid in view.by_gid:
        r = view.result.get(gid) or {}
        notes = [n for n in (r.get("logbook_notes") or {}).get("notes") or () if isinstance(n, Mapping)]
        g = view.by_gid[gid]
        key = sample_key(g)
        for n in notes:
            text = _note_text(n)
            quote = str(n.get("quote") or n.get("reason") or "")[:200]
            if BAD_WORDS.search(text):
                nk = (n.get("scan_note_id") or None, quote, str(n.get("reason") or ""), key)
                if nk in bad_seen:
                    if gid not in bad_seen[nk]["groups"]:
                        bad_seen[nk]["groups"].append(gid)
                    continue
                s = ranges.get(key) if key else None
                others = [o["range"] for k, o in ranges.items() if k != key and s and o["quantity"] == s["quantity"]]
                if s:
                    pots = len({p for p, _v, _g in s["points"]})
                    data = (f"the {s['quantity']} across this sample's {pots} distinct named potentials "
                            f"({len(s['points'])} records) spans {s['range']:.2f} eV"
                            + (f"; the other samples' series span {min(others):.2f}-{max(others):.2f} eV" if others
                               else ""))
                else:
                    wl = view.white_line(gid)
                    data = ("no series of this sample over three or more potentials to compare"
                            + (f"; this record's white line is {wl['energy_eV']:.2f} eV, intensity {wl['intensity']:.2f}"
                               if wl else ""))
                item = {"check": "logbook_vs_data", "title": "The logbook says a sample did not work",
                        "groups": [gid], "sample": key, "quote": quote,
                        "said": (f"Sample {view.words(key) if key else view.label(gid)}: the logbook reads "
                                 f"“{quote}”. What the data measured: {data}. Evidence beside the logbook, "
                                 "never over it."),
                        "brief": (f"{view.said(key) if key else view.label(gid)}: the logbook reads “{quote}”. "
                                  f"The data: {data}.")}
                bad_seen[nk] = item
                out.append(item)
            elif n.get("action") == "start_from" or EVOLVING_WORDS.search(text):
                per = [x for x in r.get("measured_per_scan") or () if isinstance(x, Mapping) and x.get("run") == n.get("run")]
                what = "white_line_eV" if any(x.get("white_line_eV") is not None for x in per) else "e0_eV"
                dropped = {x.get("scan") for x in per if x.get("kept") is False}
                # re-review: a scan ANOTHER note of this run excludes ("went to open circuit") is not one of the
                # later scans the trend is measured against; a scan that could not be aligned is said, never omitted
                excluded = {sc for o in notes if o is not n and o.get("run") == n.get("run")
                            and o.get("action") == "exclude" for sc in o.get("scans") or () if isinstance(sc, int)}
                measured = {x.get("scan") for x in per}
                unaligned = sorted({x.get("scan") for x in (r.get("scan_decisions") or {}).get("rows") or ()
                                    if isinstance(x, Mapping) and x.get("run") == n.get("run")
                                    and isinstance(x.get("scan"), int) and x.get("scan") not in measured})
                vals = [(x.get("scan"), _num(x.get(what))) for x in per if _num(x.get(what)) is not None]
                vals.sort(key=lambda t: (t[0] is None, t[0]))
                if len(vals) < 2:
                    continue
                cut = min(n.get("scans") or [0]) if n.get("action") == "start_from" else None
                later = [v for s, v in vals if cut is not None and isinstance(s, int) and s >= cut and s not in excluded]
                early = [(s, v) for s, v in vals if cut is not None and isinstance(s, int) and s < cut]
                label = "white-line energy" if what == "white_line_eV" else "E0"
                trend = ", ".join(f"scan {s}" + (" (excluded by another note)" if s in excluded else " (left out)"
                                                 if s in dropped else "") + f": {v:.2f}" for s, v in vals[:MAX_ROWS])
                if unaligned:
                    trend += f" eV; scan(s) {_scan_list(unaligned)}: not aligned, so not measured"
                extra = ""
                if early and len(later) >= 2:
                    m, sd = statistics.mean(later), statistics.stdev(later)
                    extra = (f"; the scans before scan {cut} differ from the later scans' mean ({m:.2f} eV over "
                             f"{len(later)} scan(s)" + (", without the excluded" if excluded else "") + f", scatter {sd:.3f} eV) by " + ", ".join(f"{v - m:+.2f}" for _s, v in early) + " eV")
                out.append({"check": "logbook_vs_data", "title": "The logbook says the first scans were still changing",
                            "groups": [gid], "sample": key, "quote": quote,
                            "rows": [{"scan": s, "kept": s not in dropped,
                                      label.replace(" ", "_").replace("-", "_") + "_eV": v} for s, v in vals][:MAX_ROWS],
                            "said": (f"{view.label(gid)}: the logbook reads “{quote}”. The per-scan {label} "
                                     f"in scan order ({n.get('run')}): {trend}{'' if unaligned else ' eV'}{extra}. "
                                     "Evidence beside the logbook, "
                                     "never over it."),
                            "brief": (f"{view.label(gid)}: the logbook reads “{quote}”. Per-scan {label} "
                                      f"({n.get('run')}): {trend}{'' if unaligned else ' eV'}{extra}.")})
    return out


# --- the whole beamtime -----------------------------------------------------------------------------------------------


def beamtime_checks(bundle: Mapping) -> dict:
    """Every check over the bundle: ``{items, filter_witnesses, skipped, statement}``. ``items`` each ``{check, title,
    said, groups, ...}``; none blocks anything."""
    view = _View(bundle)
    ranges = _ranges(view)
    witnesses = filter_witnesses(bundle, view)
    items: list[dict] = [{"check": "filter_count_rate", "title": "The attenuator, from the I0 count rate",
                          "groups": [], "said": w["statement"], "brief": w.get("brief") or w["statement"],
                          "gain_scaled": bool(w.get("gain_scaled")), "witness": w} for w in witnesses]
    for fn in (gain_changes, repeated_standards):
        items += fn(view)
    items += logbook_vs_data(view, ranges)
    items += edge_step_trends(view)
    items += potential_responses(view, ranges)
    for it in items:
        it.setdefault("blocks", False)
        it.setdefault("brief", it.get("said"))
    # slice 5g: what the items share, for the review page to say ONCE: the count-rate ladder the filter checks compare
    # with (every filter witness reads the same one: the beamtime's scans less every run whose filter is in question),
    # and the gain assumption when any item scales by a stated gain
    conflicted = {view.run_stem.get(r) for c in _open_filter_conflicts(bundle) for r in c.get("run_ids") or ()}
    shared = {"said": SHARED_SAID,
              "ladder": ladder(view, exclude_runs={x for x in conflicted if x}) if witnesses else {},
              **({"gain_reference": view.gain_ref()} if any(w.get("gain_scaled") for w in witnesses) else {}),
              **({"gain_assumption": GAIN_ASSUMPTION} if any(it.get("gain_scaled") for it in items) else {})}
    return {"rule_id": RULE_ID, "items": items, "filter_witnesses": witnesses, "shared": shared,
            "skipped": [{"check": "cross_beamtime_energy", "why": CROSS_BEAMTIME_SKIPPED}],
            "statement": (f"{len(items)} thing(s) the measured data shows across this beamtime, for your look; none "
                          "of them changes a value or holds a record back.") if items else
                         "Nothing across this beamtime's measured data needs your look."}


# --- the beamtime's own standard (records.py: edge_shift) -------------------------------------------------------------


def standard_for(bundle: Mapping, gid: str, result: Mapping) -> dict:
    """The beamtime's own standard for a group's ``edge_shift``: ``{group_id, result, label, e0_eV, sigma_eV,
    mismatches}`` when exactly ONE reference group of the same absorber and edge in THIS bundle has a curve of record
    (approved, or taken by the clean-curve rule) with an E0; else ``{why_not}``. Never across beamtimes: only this
    bundle's groups are read."""
    g = next((x for x in _live_groups(bundle) if x["group_id"] == gid), None)
    if g is None or g.get("role", "sample") == "reference":
        return {"why_not": "the record is itself a standard"}
    nm = result.get("normalization") or {}
    edge = (nm.get("element"), nm.get("edge"))
    if None in edge:
        return {"why_not": "no absorber edge for this curve"}
    found = []
    idx = _results_by_group(bundle)
    for s in _live_groups(bundle):
        if s.get("role") != "reference" or s["group_id"] == gid:
            continue
        r = curve_of_record(bundle, s["group_id"], idx.get(s["group_id"], []))
        if r is None:
            continue
        snm = r.get("normalization") or {}
        if (snm.get("element"), snm.get("edge")) != edge or _num((r.get("e0") or {}).get("e0_eV")) is None:
            continue
        found.append((s, r))
    if not found:
        return {"why_not": f"this beamtime has no standard of {edge[0]} {edge[1]} with a curve in its records"}
    if len(found) > 1:
        return {"why_not": (f"this beamtime has {len(found)} standards of {edge[0]} {edge[1]} with a curve; none is "
                            "chosen for you")}
    s, r = found[0]
    labels = _labels(bundle)
    mismatch = []
    a, b = (result.get("acquisition") or {}), (r.get("acquisition") or {})
    ea, eb = (a.get("emission") or {}).get("stated_eV"), (b.get("emission") or {}).get("stated_eV")
    if ea is not None and eb is not None and abs(float(ea) - float(eb)) > 0.05:
        mismatch.append(f"the emission analyser was at {float(ea):g} eV for this sample and {float(eb):g} eV for the "
                        "standard")
    elif (ea is None) != (eb is None):
        mismatch.append("only one of the two states an emission analyser setting")
    fa, fb = a.get("attenuator_filter"), b.get("attenuator_filter")
    if fa and fb and sorted(fa) != sorted(fb):
        mismatch.append(f"the filter was {', '.join(f'{x:g}' for x in fa)} for this sample and "
                        f"{', '.join(f'{x:g}' for x in fb)} for the standard")
    e0 = r.get("e0") or {}
    return {"group_id": s["group_id"], "result": r, "result_id": B.processing_id(r),
            "label": sample_words(s) or labels.get(s["group_id"]) or "the standard",
            "run_label": labels.get(s["group_id"]), "e0_eV": _num(e0.get("e0_eV")),
            "sigma_eV": _num((e0.get("uncertainty") or {}).get("sigma_eV")), "mismatches": mismatch}
