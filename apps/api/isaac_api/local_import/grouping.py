"""Propose ISAAC record groups from a Local Import Bundle's runs. Stdlib only.

WHY
===

An official ISAAC record is ONE RESULT: one sample, one technique, one set of conditions
(upstream wiki, "What an ISAAC record is"). The domain owner (Angel, 28 Oct 2026):
*"Multiple scans, multiple runs, or repeats of the same sample in a specific condition
create a single record."* So the unit of a record is a GROUP of runs, and a run is the
unit of acquisition. This module only PROPOSES (``status: "proposed"``); a scientist
confirms, splits or merges later (``scientist_decisions``).

THE RULE (``isaac.grouping.record_groups.v1``)
=============================================

Each candidate the engine attached to a run is read as a *reading* — ``value``
(normalised), ``literal`` (casefolded literal(s)), ``conflicting`` (the engine says the
sources disagree), or absent — and every statement key falls in ONE of three classes:

* ``condition`` (:data:`CONDITION_KEYS`, each with its justification) — part of what the
  result IS. Any difference, a conflict, or stated-for-one-run-only SPLITS.
* ``bookkeeping`` (:data:`BOOKKEEPING_KEYS`, each with its reason) — how the acquisition
  was filed (counters, timestamps, scan grids, repeat markers ...). Ignored for grouping;
  runs differing ONLY here form ONE proposed group, with a question listing the differing
  bookkeeping literals ("these N runs look like repeats — merge?").
* ``unknown`` (:data:`UNKNOWN_KEYS`, plus every key this module has never seen) — not
  decided by this build (unrecognised name tokens). A
  difference SPLITS, and the groups are linked by a ``merge_candidate`` naming the key,
  so a scientist merges with one decision. Nothing unknown is merged silently.

Known ENGINE MISREADINGS (:func:`engine_reading_issues`) are identified with their
evidence and never hard-split: the affected run is its own group, flagged
``blocked_by_engine_reading``, and offered in a merge candidate. The engine is not edited.

A proposed group needs, for every member: same role; no conflicting condition; a stated
sample identity; at least one scan; no engine-reading issue; equal condition AND unknown
readings. A merge candidate needs: same role, equal condition readings, no hard condition
conflict, scans. Ids are stable sha256 prefixes; order follows the bundle.

PROCESSED OUTPUTS ARE NOT GROUPED. Since bundle 1.2.0 the scientists' own Athena/Demeter
exports are kept in ``processed_outputs[]``, never in ``runs[]`` (``bundle.PROCESSED_ORIGIN_RULE_ID``),
so nothing here can put one in a record group. Their proposed links to runs are made by
``bundle.propose_processed_links`` and a link's record group is DERIVED from these groups'
membership (``bundle.apply_derivations``). :func:`_exported_file_misreads` is a different
case and unchanged: a zero-scan ENGINE run named like another run plus a data-file extension.
"""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any, Container, Iterable, Mapping, Sequence

GROUPING_RULE_ID = "isaac.grouping.record_groups.v1"
ROLE_RULE_ID = "isaac.grouping.run_role.v0"
UNREAD_RULE_ID = "isaac.grouping.unread_numbered_scans.v0"
ENGINE_RULE_ID = "isaac.grouping.engine_misreading.v0"
#: pq-002 (beamline scientist answers relayed by Krish, 17 Nov 2026): a new spot is NOT a new result, never a condition
SPOT_RULE_ID = "isaac.grouping.spot_not_a_condition.v0"
#: pq-003 (the same answers): stepNN is a sequence position, a condition; different steps never merge
STEP_RULE_ID = "isaac.grouping.step_is_sequence_position.v0"

ROLE_SAMPLE = "sample"
ROLE_REFERENCE = "reference"
ROLE_ALIGNMENT = "alignment"
_ROLE_ORDER = {ROLE_SAMPLE: 0, ROLE_REFERENCE: 1, ROLE_ALIGNMENT: 2}

CLASS_CONDITION = "condition"
CLASS_BOOKKEEPING = "bookkeeping"
CLASS_UNKNOWN = "unknown"

SAMPLE_KEYS: tuple[str, ...] = ("sample_name", "sample_or_electrode_number", "loading_or_thickness", "sample_name_stem")
TECHNIQUE_KEYS: tuple[str, ...] = ("acquisition_method",)
ENVIRONMENT_KEYS: tuple[str, ...] = ("environment_statement", "cell_type_statement", "reaction_statement")

#: Part of what the result IS. key -> why a difference makes a different record.
CONDITION_KEYS: Mapping[str, str] = {
    "sample_name": "sample identity: a different material is a different result",
    "sample_name_stem": "sample identity from the run's own name minus counters/repeat markers — used ONLY when the engine's sample number was a scan-index misreading and no source states the sample",
    "sample_or_electrode_number": "sample identity: a different electrode/specimen is a different result",
    "loading_or_thickness": "material: loading/thickness changes absorption and self-absorption",
    "acquisition_method": "technique: a different acquisition method is a different measurement",
    "environment_statement": "environment (operando / in situ / ex situ) changes the state measured",
    "cell_type_statement": "environment: the electrochemical cell defines the conditions",
    "reaction_statement": "environment: the reaction under study defines the experiment",
    "potential_magnitude": "condition: the applied potential sets the electrochemical state",
    "potential_reference_basis": "condition: a potential means nothing without its reference electrode",
    "electrolyte_or_medium": "condition: electrolyte/medium (incl. concentration) changes the state",
    "ph": "condition: pH changes the state",
    "gas_condition": "condition: gas atmosphere changes the state",
    "flow_rate": "condition: flow changes mass transport and the state",
    "cycling_state": "condition: electrochemical history (cycling) changes the sample",
    "before_after_state": "condition: before/after a treatment are different states",
    "dry_state": "condition: dry vs in electrolyte are different states",
    "temperature_statement": "condition: temperature changes the state",
    "filter": "detector setup: an attenuating filter changes the measured count rate and dose",
    "emission_energy": "detector setup: the HERFD emission energy selects which line is measured",
    # an SSRL XDC scan header's comment lines (bundle.XDC_COMMENT_RULE_ID): values that need review
    "scan_header_electrolyte": "condition: electrolyte/medium changes the state",
    "scan_header_electrolyte_concentration": "condition: electrolyte concentration changes the state",
    "scan_header_ph": "condition: pH changes the state",
    "scan_header_potential": "condition: the applied potential sets the electrochemical state",
    "scan_header_potential_scale": "condition: a potential means nothing without its reference scale",
    # a run name's OCV / OCP token (suggestions.OPEN_CIRCUIT_RULE_ID): a value that needs review
    "control_mode_statement": "condition: open circuit and a held potential are different electrochemical states",
    # pq-003 (beamline scientist answers relayed by Krish, 17 Nov 2026; STEP_RULE_ID)
    "step_number": ("condition: stepNN is the order of potential steps in one sequence; different steps are NEVER "
                    "merged, even at the same potential (step05 and step08 at 850 mV: after the 1st and the 2nd cycling)"),
}

#: How the acquisition was filed, not what was measured. key -> reason.
BOOKKEEPING_KEYS: Mapping[str, str] = {
    "measurement": "structural: says a measurement exists, not a value",
    "legacy_run_or_file_number": "file counter; duplicates are kept as separate runs",
    "repeat_marker": "marks a REPEAT of the same condition (`again`, `repeat`) — the thing that merges",
    "acquisition_timestamp": "when, not under which condition",
    "acquisition_epoch": "when, not under which condition",
    "counting_time": "acquisition setting (statistics), not a sample condition",
    "scan_command": "energy grid / dwell of the scan, not a sample condition",
    "energy_grid": "energy grid of the scan; the merge step handles differing grids",
    "scan_count": "how many scans, not a condition",
    "point_count": "how many points, not a condition",
    "detector_column": "columns present; channel choice is a processing step",
    "spec_file_declaration": "the file's own name declaration (its tokens are read separately)",
    "spec_user_string": "free SPEC comment; kept as evidence, not compared",
    "acquisition_target": "file relationship, not a condition",
    "motor_position": "every motor in the header; drifts between runs",
    "sample_position": "stage coordinates: a new spot of the same sample at the same condition is no new result (pq-002)",
    # pq-002 (beamline scientist answers relayed by Krish, 17 Nov 2026; SPOT_RULE_ID)
    "new_spot": ("a NEW SPOT is not a new result: each sample is measured at several spots under the same condition to "
                 "improve statistics, so spots of one condition merge (as raw mu); the spot is recorded per scan from "
                 "the stage motors Sx Sy Sz Sr"),
    "trigger": "acquisition trigger setting",
    "internal_declaration_vs_filename": "a run-level naming conflict; reported by the engine",
    "acquired_never_declared": "a run-level macro relationship; reported by the engine",
    "note_file_number_row": "notes cross-reference, not a condition",
    "quality_note": "data-quality remark; kept as evidence",
    "contributor_statement": "provenance, never a condition",
    "beamtime_dates": "beamtime context",
    "beamtime_purpose": "beamtime context",
    "beamsize": "beamtime instrument context",
    "spectrometer_configuration": "beamtime instrument context",
    "monochromator_calibration": "beamtime instrument context (used by calibration, not grouping)",
    "element": "absorber identity, used by processing; stated once per beamtime",
    "absorption_edge": "absorber edge, used by processing",
    "sample_preparation": "preparation prose; kept as evidence",
    "echem_procedure": "procedure prose; kept as evidence",
}
#: Backwards-compatible name (LOCAL-P v0).
NOT_A_CONDITION = BOOKKEEPING_KEYS

#: Not decided by this build — a scientist (Angel/Oscar) decides. key -> the question.
UNKNOWN_KEYS: Mapping[str, str] = {
    "unknown_token": "The acquisition file name carries tokens no naming profile recognises; do they mark a different condition?",
}


def classify_key(key: str, *, overrides: Mapping[str, str] | None = None) -> str:
    if overrides and key in overrides:
        return overrides[key]
    if key in CONDITION_KEYS:
        return CLASS_CONDITION
    if key in BOOKKEEPING_KEYS:
        return CLASS_BOOKKEEPING
    return CLASS_UNKNOWN


_UNKNOWN_TOKEN = "unknown_token"
_TOKEN_SPLIT = re.compile(r"[_\-\s.]+")
#: A minus that follows a separator (or starts the name) and precedes a digit is a SIGN, not a
#: separator: `x_-50mV` must not read as `x_50mV`. A hyphen between words (`Pt-C`, `E1-400mV`) still splits.
_SIGN = re.compile(r"(?:(?<=[_\s.])|^)-(?=\d)")


def _stem_tokens(stem: str) -> list[str]:
    """The name's tokens, keeping a sign on a signed number (:data:`_SIGN`)."""
    marked = _SIGN.sub("\x00", str(stem))
    return [t.replace("\x00", "-") for t in _TOKEN_SPLIT.split(marked) if t]


_ALIGN_PREFIXES = ("align", "rough")
_REFERENCE_PREFIXES = ("foil", "calib", "reference", "standard")
_REFERENCE_EXACT = frozenset({"ref", "std", "stds", "refs"})
#: THE ELEMENT-PREFIX ROLE RULE (its own rule id and basis, so a run the rule above classifies is unchanged): a token
#: that is an element symbol glued onto ``calib`` or ``foil`` (``SCALIB``: S + calib, ``FeFOIL``, ``CuFoil``).
ELEMENT_ROLE_RULE_ID = "isaac.grouping.run_role_element_prefix.v1"
ELEMENT_ROLE_BASIS = "element_name_token"
#: what may follow ``calib`` / ``foil``, the whole of it (``calib``, ``calibration``, ``calib2``, ``foil``, ``foils``,
#: ``foil01``): stricter than :data:`_REFERENCE_PREFIXES`, so ``Scalibur`` (S + ``calibur``) is not one
_ELEMENT_CALIB_REST = re.compile(r"calib(?:ration|rated|rate)?\d*")
_ELEMENT_FOIL_REST = re.compile(r"foils?\d*")
#: element + ``calib`` spellings that are a WORD, not an element's calibration: ``recalib`` (re-calibrated), and
#: ``No`` (nobelium) is never read (``nocalib``: no calibration)
_ELEMENT_CALIB_WORDS = frozenset({"recalib", "recalibration", "recalibrated", "recalibrate"})
_ELEMENT_CALIB_NOT = frozenset({"no"})
#: the elements an energy-calibration FOIL is commonly made of: ``Alfoil`` (a window or filter), ``Infoil``, ``Cfoil``,
#: ``Bfoil``, ``nofoil`` are not read
_FOIL_ELEMENTS = frozenset(e.casefold() for e in (
    "Ti V Cr Mn Fe Co Ni Cu Zn Zr Mo Ru Rh Pd Ag Hf Ta W Re Ir Pt Au Pb Se").split())
#: a word beside a foil that makes it something other than a reference (an electrode or its role, a cell part, a
#: window or filter, the sample itself): ``Ptfoil_electrode``, ``Aufoil_cathode``, ``Cufoil_window``, ``Nifoil_WE``.
#: Words are matched at a token's start; the electrode abbreviations WE / CE / RE only as a whole token.
_FOIL_NOT_REFERENCE = re.compile(
    r"^(?:electrode|working|counter|cathode|anode|cell|window|filter|kapton|tape|sample)|^(?:we|ce|re)$", re.IGNORECASE)
_ENGINE_ROLE = {"alignment": ROLE_ALIGNMENT, "standard_or_reference": ROLE_REFERENCE}
_NUMBERED_SCAN = re.compile(r"^(?P<stem>.+)\.(?P<index>\d{3})$")
_SCAN_FILE_INDEX = re.compile(r"_(\d+)\.[A-Za-z0-9]+$")
_NUMBER_UNIT = re.compile(r"^\s*([-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?)\s*([A-Za-z%]*)\s*$")
_EXPORT_EXT = re.compile(r"^(?P<base>.+)\.(dat|nor|xmu|txt|csv|chi)$", re.IGNORECASE)


# --- readings ------------------------------------------------------------------------------


def _norm_literal(text: Any) -> str | None:
    if text is None:
        return None
    s = str(text).strip().casefold()
    return s or None


def _canon(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, default=str)


def _literals(candidate: Mapping) -> list[str]:
    return sorted({x for x in (_norm_literal(v) for v in candidate.get("observed_literals") or ()) if x})


def standing_reading(candidate: Mapping) -> str | None:
    """The ONE value a standing rule (``bl15.resolution.STANDING_RESOLUTIONS``) used for ``candidate``, or ``None``:
    no rule applied, or the readings it used state more than one value (a per-scan quantity, such as positions)."""
    sr = candidate.get("standing_resolution")
    if not isinstance(sr, Mapping) or not sr.get("applied") or (candidate.get("state_basis") or {}).get(
            "resolved_by_rule") != sr.get("rule_id"):
        return None
    used = {str(row.get("value")) for row in sr.get("reading_used") or () if isinstance(row, Mapping)
            and row.get("value") is not None}
    return next(iter(used)) if len(used) == 1 else None


def _reading(candidate: Mapping, run: Mapping) -> dict | None:
    state = candidate.get("value_state") or candidate.get("extracted_state")
    if state == "rejected":
        return None
    if candidate.get("extracted_state") == "conflicting" or state == "conflicting":
        return {"kind": "conflicting", "readings": _literals(candidate)}
    if candidate.get("statement_key") == _UNKNOWN_TOKEN:
        acq = run.get("acquisition_source_id")
        toks = sorted(
            {
                x
                for x in (
                    _norm_literal(e.get("literal_value"))
                    for e in candidate.get("evidence") or ()
                    if acq is not None and e.get("source_id") == acq
                )
                if x
            }
        )
        return {"kind": "literal", "value": toks} if toks else None
    if candidate.get("value") is not None:
        return {"kind": "value", "value": candidate["value"]}
    if (used := standing_reading(candidate)) is not None:
        # C6: a standing rule chose the reading (the filter the acquisition files recorded over the one a file name
        # states): the runs are compared on the reading it used; both readings stay on the candidate and its conflict
        return {"kind": "value", "value": used}
    from .bundle import passing_reading_value

    if (passing := passing_reading_value(candidate)) is not None:
        # r5 B1: a cell named only in passing gives no value locally; the runs are partitioned as the import read them
        return {"kind": "value", "value": passing}
    lits = _literals(candidate)
    if not lits:
        return None
    return {"kind": "literal", "value": lits[0] if len(lits) == 1 else lits}


# --- engine misreadings --------------------------------------------------------------------


def _scan_file_indexes(run: Mapping) -> dict[str, int]:
    out = {}
    for s in run.get("scans") or ():
        if s.get("source_id") and s.get("source_id") == run.get("acquisition_source_id"):
            continue  # r5d: a scan inside the SPEC acquisition file itself: that file has no index of its own
        idx = s.get("scan_index")
        if idx is None:
            m = _SCAN_FILE_INDEX.search(str(s.get("relative_path") or ""))
            idx = int(m.group(1)) if m else None
        if s.get("source_id") and idx is not None:
            # r5d H1: a file holding several of the run's scans has no one index of its own
            out[s["source_id"]] = None if s["source_id"] in out else int(idx)
    return {sid: i for sid, i in out.items() if i is not None}


def _scan_index_misread(c: Mapping, run: Mapping) -> dict | None:
    """A conflict whose every scan-file witness is that scan file's own index token."""
    if c.get("evidence_truncated"):
        return None
    idx = _scan_file_indexes(run)
    ev = list(c.get("evidence") or ())
    on_scans = [e for e in ev if e.get("source_id") in idx]
    if not on_scans:
        return None
    for e in on_scans:
        lit = str(e.get("literal_value") or "").strip()
        if not lit.isdecimal() or int(lit) != idx[e["source_id"]]:  # c14m LOW-3: "²".isdigit(), int("²") raises
            return None
    rest = sorted({x for x in (_norm_literal(e.get("literal_value")) for e in ev if e.get("source_id") not in idx) if x})
    effective = None if not rest else ({"kind": "literal", "value": rest[0]} if len(rest) == 1 else {"kind": "conflicting", "readings": rest})
    return {
        "code": "scan_index_token_read_as_value",
        "rule_id": ENGINE_RULE_ID,
        "statement_key": c.get("statement_key"),
        "candidate_id": c.get("candidate_id"),
        "detail": "every scan-file witness is that scan file's own trailing index (`_001` -> 1)",
        "evidence": [{"source_id": e.get("source_id"), "locator": e.get("locator"), "literal": e.get("literal_value"), "scan_file_index": idx[e["source_id"]]} for e in on_scans[:10]],
        "effective_reading": effective,
    }


#: The unit each numeric key is stated in by its field. Unit-spelling normalisation is applied
#: ONLY when the one unit written is this one (never a conversion: `9.1754 keV` is not read).
FIELD_UNITS: Mapping[str, str] = {"emission_energy": "ev"}

#: Misreadings detected mechanically and unambiguously: the run still joins a PROPOSED group
#: (a scientist confirms every group) and the group records `merged_despite_engine_reading`.
MERGEABLE_MISREADINGS = frozenset(
    {
        "scan_index_token_read_as_value",
        "counter_token_read_as_sample_number",
        "same_value_different_unit_spelling",
        "auxiliary_macro_read_as_method",
        "exported_file_read_as_acquisition",
    }
)

#: Plain words for the confirm question, per misreading a proposed group was formed despite.
PLAIN_MISREADING = {
    "scan_index_token_read_as_value": "the importer read scan-file numbers (_001, _002) as a sample number",
    "counter_token_read_as_sample_number": ("the importer read a file-name number as the sample or electrode number, and "
                                            "the scientist said that position is a run counter"),
    "same_value_different_unit_spelling": "the importer saw one value written with and without its unit as a disagreement",
    "auxiliary_macro_read_as_method": "the importer read a helper macro the run also called as a second acquisition method",
    "exported_file_read_as_acquisition": "one member is not a measurement but an exported/processed file of it (kept as context; its data are not merged)",
    "sample_key_from_name_stem": "no source states the sample, so the runs were matched on their own file names with run counters and repeat markers removed",
}

_REPEAT_TOKEN = re.compile(r"^(again|repeat|rep\d*|redo)$", re.IGNORECASE)
#: SPOT_RULE_ID: a new-spot marker in a name (``newSpots``, ``newSpot``, the BL15-2 profile's ``new_spot`` aliases) is no
#: part of what a run measured: left out of the name key as a repeat marker is, so spots of one condition group together
_SPOT_TOKEN = re.compile(r"^new_?spots?$", re.IGNORECASE)
#: STEP_RULE_ID: a ``stepNN`` name token; compared by its number (``step05`` is ``step5``)
_STEP_TOKEN = re.compile(r"^(step)0*(\d+)$", re.IGNORECASE)
#: The counter position meaning "the LAST token of the name, whatever its length" (bundle 1.9.0;
#: ``decide --positions last``). Measured on a real beamtime: the counter was always the last token,
#: at positions 3..10, and a fixed position list also named a non-counter token of the longer names.
LAST_POSITION = -1


def last_counter_exempt(stems: Iterable[str]) -> frozenset[str]:
    """The names (casefolded) whose last token a ``last`` answer (:data:`LAST_POSITION`) does NOT make a
    counter: where names sharing a prefix (the name up to its trailing run of whole-number tokens) end
    in trailing runs of different lengths, only the LONGEST is read as ending in a counter. Measured in
    review: with ``…_pH2_3``, ``…_pH2_4`` and ``…_pH2_3_001`` beside each other, ``last`` joined the
    sample numbers 3 and 4 (the counter is the token after them, where there is one). Where every name
    of a prefix ends the same way — the beamtime ``last`` was built for: every name ends in a counter,
    the names of different lengths — nothing is exempt. Fail closed: an exempt token is no counter."""
    family: dict[tuple, set[int]] = {}
    shape: dict[str, tuple[tuple, int]] = {}
    for stem in stems:
        toks = [t.casefold() for t in _stem_tokens(stem or "")]
        j = len(toks)
        while j and toks[j - 1].isdigit():
            j -= 1
        shape[str(stem or "").casefold()] = (tuple(toks[:j]), len(toks) - j)
        family.setdefault(tuple(toks[:j]), set()).add(len(toks) - j)
    return frozenset(s for s, (head, n) in shape.items() if n and n < max(family[head]))


def stem_counter_positions(stem: str, positions: Iterable[int], exempt: Container[str] = ()) -> list[int]:
    """``positions`` for this name: :data:`LAST_POSITION` left out where :func:`last_counter_exempt` exempts it."""
    pos = list(positions)
    if LAST_POSITION in pos and str(stem or "").casefold() in exempt:
        return [p for p in pos if p != LAST_POSITION]
    return pos


def _is_counter_token(toks: Sequence[str], i: int, positions: set, known: set) -> bool:
    """Is the digit token ``toks[i]`` a COUNTER? Only when:

    * a scientist's ``set_counter_positions`` decision names its 1-based position, or
      :data:`LAST_POSITION` and it is the last token; or
    * it follows a repeat marker (``again_2``); or
    * it is the XDAC acquisition counter ``<digits>_<letter>`` at the end (``_098_A``), a
      fixed format of that exporter; or
    * it is the LAST token AND is zero-padded (``_001``, a scan index).

    Anything else — a bare ``_400`` (could be a potential), a leading ``3_`` or ``02_`` (could
    be an electrode) — is NOT a counter. A zero-padded LEADING number used to count as one,
    and so did any edge number equal to the run's ``legacy_number``: measured on a real
    beamtime, that merged two electrodes (``02_01_<cat>_…`` with ``05_01_<cat>_…``) into one
    record. The legacy number is not independent evidence: the importer reads it FROM the
    leading token (``bl15/relate.py`` ``_LEGACY``), so "equals the legacy number" was always
    true there. ``known`` is therefore not used to decide; a leading number is a question
    (``naming_counter_positions``) that one scientist answer settles."""
    t = toks[i]
    if not t.isdigit():
        return False
    if (i + 1) in positions or (LAST_POSITION in positions and i == len(toks) - 1):
        return True
    if i > 0 and _REPEAT_TOKEN.match(toks[i - 1]):
        return True
    if i == len(toks) - 2 and len(toks[-1]) == 1 and toks[-1].isalpha() and len(t) == 3:
        return True
    if i == len(toks) - 1:
        return len(t) >= 2 and t[0] == "0"
    return False


#: Suffixes after which an ALL-ZERO number is written several ways (casefolded). Only zero is
#: normalised: zero is zero under every convention, whereas `05V` may mean 0.5 V in some naming
#: schemes, and a token split off a decimal (`0.05V` → `0`, `05V`) has significant zeros.
_ZERO_UNITS = frozenset({"mv", "v", "ev", "kev", "ma", "ua", "mbar", "bar", "torr"})
_NUMBER_WITH_UNIT_TOKEN = re.compile(r"^([-+]?)(\d+)([A-Za-z]+)$")


def _unit_token(t: str) -> str:
    """``000mV`` → ``0mV`` (seen on real data beside ``0mV``); ``step05`` → ``step5`` (STEP_RULE_ID: one sequence
    position, two spellings); every other token unchanged.
    Measured hazard this avoids: stripping zeros from any number merged `0.05V` with `0.5V`."""
    step = _STEP_TOKEN.match(t)
    if step is not None:
        return f"{step.group(1)}{int(step.group(2))}"
    m = _NUMBER_WITH_UNIT_TOKEN.match(t)
    if m is None or m.group(3).casefold() not in _ZERO_UNITS or m.group(2).strip("0"):
        return t
    return f"{m.group(1)}0{m.group(3)}"


def name_stem_key(stem: str, *, loose: bool = False, counter_positions: Iterable[int] = (), known_counters: Iterable[int] = ()) -> str:
    """The name with counters (:func:`_is_counter_token`) and repeat markers removed,
    casefolded — never a material. An all-zero number-with-unit token reads as zero
    (:func:`_unit_token`). ``loose=True`` drops EVERY digit token; it is used only to
    find merge CANDIDATES that differ in a number that is not a counter."""
    toks = _stem_tokens(stem)
    positions = {int(x) for x in counter_positions}
    known = {int(x) for x in known_counters if x is not None}
    out = []
    for i, t in enumerate(toks):
        if _REPEAT_TOKEN.match(t) or _SPOT_TOKEN.match(t):
            continue
        if t.isdigit() and (loose or _is_counter_token(toks, i, positions, known)):
            continue
        out.append(_unit_token(t))
    return "_".join(out).casefold()


def counter_tokens(stem: str, *, counter_positions: Iterable[int] = (), known_counters: Iterable[int] = ()) -> list[str]:
    """The literal digit tokens of ``stem`` that were treated as counters (for the question)."""
    toks = _stem_tokens(stem)
    positions = {int(x) for x in counter_positions}
    known = {int(x) for x in known_counters if x is not None}
    return [t for i, t in enumerate(toks) if t.isdigit() and _is_counter_token(toks, i, positions, known)]


#: r5e M1: file-name tokens whose SHAPE alone reads as a condition, never as a sample: a set-point (``400mV``,
#: ``m800mV``, ``0p5VRHE``), a pH (``pH2``), a bare concentration (``1M``, ``100mM``) or an open-circuit word. r5e L1: a
#: temperature, a duration, a gas or a state word (``400C``, ``2h``, ``H2``, ``fresh``) can just as well name a sample
#: (``PtC_400C`` beside ``PtC_600C``), so it is a condition only when the run's own parser read it as one.
_CONDITION_TOKEN_SHAPES = (
    re.compile(r"[-m]?\d+(?:[p.]\d+)?(?:mV|V)(?:vs)?(?:RHE|SHE|NHE|SCE|MSE|AgAgCl|HgO|HgHgO)?", re.IGNORECASE),
    re.compile(r"pH\d+(?:[p.]\d+)?", re.IGNORECASE),
    re.compile(r"\d+(?:[p.]\d+)?(?:mM|uM|\u00b5M|M)"),
    re.compile(r"OC[VP]", re.IGNORECASE),
)
#: r5e M1/L1: a concentration written onto its electrolyte (``10MNaOH``, ``100mMHClO4``): a capital letter after the
#: unit, and a formula of three characters or more that :func:`template.electrolyte_formula` takes (``3MOF`` is a
#: material code, not 3 M of ``OF``)
_CONCENTRATION_ON_FORMULA = re.compile(r"\d+(?:[p.]\d+)?(?:mM|uM|\u00b5M|M)(?P<formula>[A-Z][A-Za-z0-9()]{2,})")


def _condition_shaped(token: str) -> bool:
    from .template import electrolyte_formula

    if any(p.fullmatch(token) for p in _CONDITION_TOKEN_SHAPES):
        return True
    m = _CONCENTRATION_ON_FORMULA.fullmatch(token)
    return m is not None and electrolyte_formula(m.group("formula"))


def sample_name_tokens(stem: str, *, read_as_condition: Container[str] = ()) -> list[str]:
    """r5e M1: the tokens of a run's file name that can name its SAMPLE, as written: every token that holds a letter,
    except one whose shape reads as a condition (:func:`_condition_shaped`), a repeat marker, or a token the run's own
    parser read as a condition or as bookkeeping (``read_as_condition``: casefolded literals; r5e L1: the only way a
    temperature, duration, gas or state word is left out). A bare number is never one: it is a counter, a step, or a
    number no profile reads. ONLY to compare names (which groups' file names share a sample reading); never a value,
    never a group key."""
    out = []
    for t in _stem_tokens(stem):
        if (not any(ch.isalpha() for ch in t) or _REPEAT_TOKEN.match(t) or _SPOT_TOKEN.match(t)
                or t.casefold() in read_as_condition
                or _condition_shaped(t)):
            continue
        out.append(t)
    return out


#: The extended-context concept the SSRL XDC reader gives a run's own ``.exp`` ``DATA_FILE`` line.
EXP_DATA_FILE_CONCEPT = "exp_data_file"
#: c16-r M4: a group flag — a member run's name and its own ``.exp`` DATA_FILE name different acquisitions (the
#: run was renamed, or the ``.exp`` copied); the run's name is used, and ``exp_data_file_differs`` names both.
EXP_NAME_DIFFERS_FLAG = "exp_data_file_differs_from_name"


def exp_data_files(bundle: Mapping) -> dict[str, str]:
    """``run_id -> DATA_FILE`` literal read from the run's own ``.exp`` (the first one; none for other readers)."""
    out: dict[str, str] = {}
    for e in bundle.get("extended_context") or ():
        if isinstance(e, Mapping) and e.get("concept") == EXP_DATA_FILE_CONCEPT and e.get("run_id") and str(e.get("raw_literal") or "").strip():
            out.setdefault(str(e["run_id"]), str(e["raw_literal"]).strip())
    return out


def exp_data_file_sources(bundle: Mapping) -> dict[str, str]:
    """``run_id -> the .exp file`` its :func:`exp_data_files` DATA_FILE was read from (r3c MED-3: two runs of one
    folder may take it from ONE template ``.exp``)."""
    out: dict[str, str] = {}
    for e in bundle.get("extended_context") or ():
        if (isinstance(e, Mapping) and e.get("concept") == EXP_DATA_FILE_CONCEPT and e.get("run_id")
                and str(e.get("raw_literal") or "").strip() and e.get("relative_path")):
            out.setdefault(str(e["run_id"]), str(e["relative_path"]))
    return out


def exp_data_file_agrees(stem: str, data_file: str | None) -> bool:
    """c16-r M4: whether a run's ``.exp`` ``DATA_FILE`` names the run's OWN acquisition: it equals the run's name
    without its trailing number (``x_dry_015`` with ``x_dry``), casefolded. A run renamed after acquisition whose
    ``.exp`` still names another acquisition does not agree, and its own name is used."""
    if not data_file:
        return False
    return data_file.strip().casefold() == re.sub(r"_\d+$", "", stem or "").casefold()


def base_name_key(stem: str, data_file: str | None = None) -> str:
    """The name a run shares with its repeats, casefolded (``000mV`` = ``0mV``), repeat markers (``again``, and a
    number after one) left out: the ``.exp`` ``DATA_FILE`` where one was read AND it names the run's own acquisition
    (:func:`exp_data_file_agrees`; c16-r M4: never another run's name), else the name without its last token
    when that token is a whole number (``x_dry_015`` and ``x_dry_016`` share ``x_dry``; ``x`` and ``x_again`` share
    ``x``), else the whole name. Used ONLY to offer merge candidates for runs whose sample no source states (one per
    base name, never one for the whole beamtime): never a sample key, never a group."""
    if not exp_data_file_agrees(stem, data_file):
        data_file = None
    toks = _stem_tokens(data_file if data_file else stem or "")
    toks = [t for i, t in enumerate(toks)
            if not _REPEAT_TOKEN.match(t) and not _SPOT_TOKEN.match(t)
            and not (i and t.isdigit() and _REPEAT_TOKEN.match(toks[i - 1]))]
    if not data_file and len(toks) > 1 and toks[-1].isdigit():
        toks = toks[:-1]
    return "_".join(_unit_token(t) for t in toks).casefold()


def last_token_positions(bundle: Mapping) -> list[int]:
    """The 1-based positions at which the last tokens of names that differ ONLY in that token, a whole number, sit
    (``x_dry_015`` / ``x_dry_016``: 3). What a "no" to the counter question asked about the last token names, since
    a not-a-counter answer takes whole-number positions only."""
    heads: dict[tuple, set[str]] = {}
    for run in bundle.get("runs") or ():
        toks = [_unit_token(t).casefold() for t in _stem_tokens(run.get("stem") or "")]
        if len(toks) > 1 and toks[-1].isdigit():
            heads.setdefault(tuple(toks[:-1]), set()).add(toks[-1])
    return sorted({len(head) + 1 for head, last in heads.items() if len(last) > 1})


def counter_answer_pair(bundle: Mapping, open_positions: Iterable[int], counter_positions: Iterable[int] = ()) -> list[str] | None:
    """Slice 5d (finding 13): two run names that a counter answer naming ``open_positions`` (beside the positions
    already said to be counters, ``counter_positions``) would make ONE name as grouping compares names — the same
    :func:`name_stem_key` with the open positions taken as counters, different keys without them (repeat and new-spot
    tokens and known counters skipped exactly as grouping skips them; :data:`LAST_POSITION` exempted where grouping
    exempts it). ``None`` when no two names are: no answer to the counter question can join or free a group by the
    naming rule, so the question has nothing to ask. Pure and linear in the runs."""
    opened = {int(p) for p in open_positions if isinstance(p, int) and not isinstance(p, bool)}
    if not opened:
        return None
    counters = {int(p) for p in counter_positions if isinstance(p, int) and not isinstance(p, bool)}
    runs = list(bundle.get("runs") or ())
    exempt = (last_counter_exempt(r.get("stem") or "" for r in runs) if LAST_POSITION in (opened | counters)
              else frozenset())
    seen: dict[str, dict[str, str]] = {}
    for run in runs:
        stem = str(run.get("stem") or "")
        known = _known_counters(run)
        with_open = name_stem_key(stem, counter_positions=stem_counter_positions(stem, sorted(opened | counters), exempt),
                                  known_counters=known)
        without = name_stem_key(stem, counter_positions=stem_counter_positions(stem, sorted(counters), exempt),
                                known_counters=known)
        # every name counts, even one the open positions do not change: `01_ZZ1_400mV` masked IS `ZZ1_400mV`
        by_without = seen.setdefault(with_open, {})
        by_without.setdefault(without, stem)
        if len(by_without) > 1:
            return list(by_without.values())[:2]
    return None


def counter_answer_acts(bundle: Mapping, question: Mapping, open_positions: Iterable[int],
                        counter_positions: Iterable[int] = ()) -> bool:
    """Slice 5d (finding 13, review I2): whether an answer to the counter question ``question`` naming
    ``open_positions`` could join or free a group: two names :func:`counter_answer_pair` finds, OR merge candidates the
    grouping itself said such an answer resolves (``candidates_resolved_by_position``: groups kept apart by another
    reading of the name, whose name keys are already equal). Only when neither holds is the question moot."""
    opened = [p for p in open_positions if isinstance(p, int) and not isinstance(p, bool)]
    resolved = question.get("candidates_resolved_by_position") if isinstance(question, Mapping) else None
    if isinstance(resolved, Mapping) and any(int(resolved.get(str(p)) or 0) > 0 for p in opened):
        return True
    return counter_answer_pair(bundle, opened, counter_positions) is not None


def _last_token_families(infos: Sequence[Mapping], gid_of_run: Mapping[str, str]) -> dict[tuple, dict[str, set]]:
    """Names that differ ONLY in their last token, a whole number, and sit in different proposed groups:
    ``{tokens before the last: {last token: group ids}}`` (two or more last tokens, two or more groups)."""
    families: dict[tuple, dict[str, set]] = {}
    for info in infos:
        toks = [_unit_token(t).casefold() for t in _stem_tokens(info["run"].get("stem") or "")]
        if len(toks) > 1 and toks[-1].isdigit():
            families.setdefault(tuple(toks[:-1]), {}).setdefault(toks[-1], set()).add(gid_of_run[info["run"]["run_key"]])
    return {head: f for head, f in families.items() if len(f) > 1 and len(set().union(*f.values())) > 1}


def _known_counters(run: Mapping) -> list[int]:
    out = []
    try:
        if run.get("legacy_number") is not None:
            out.append(int(run["legacy_number"]))
    except (TypeError, ValueError):
        pass
    return out


def _unit_spelling_misread(c: Mapping) -> dict | None:
    """A conflict whose readings are one number written with and without the field's own unit
    (`9175.4` / `9175.4 eV` for an emission energy)."""
    unit = FIELD_UNITS.get(c.get("statement_key") or "")
    if unit is None:
        return None
    lits = [str(x) for x in c.get("observed_literals") or () if str(x).strip()]
    if len(lits) < 2:
        return None
    nums, units = set(), set()
    for lit in lits:
        m = _NUMBER_UNIT.match(lit)
        if not m:
            return None
        nums.add(float(m.group(1)))
        units.add(m.group(2).casefold())
    if len(nums) != 1 or not (units - {""}) or (units - {""}) != {unit}:
        return None
    return {
        "code": "same_value_different_unit_spelling",
        "rule_id": ENGINE_RULE_ID,
        "statement_key": c.get("statement_key"),
        "candidate_id": c.get("candidate_id"),
        "detail": "the disagreeing readings are one number written with and without its unit",
        "evidence": [{"literal": lit} for lit in lits[:10]],
        "effective_reading": {"kind": "value", "value": nums.pop()},
    }


_TECHNIQUE_WORD = re.compile(
    r"(xas|xanes|exafs|xafs|herfd|xes|rixs|emission|kbeta|kalpha|vtc|xrf|xrd|saxs|waxs|diffraction|ptychograph|tomograph)",
    re.IGNORECASE,
)


def _auxiliary_macro_misread(c: Mapping) -> dict | None:
    """An ``acquisition_method`` conflict where exactly ONE reading names a technique
    (``Zz_XAS.mac``) and the others are helper macros a run also calls (``syn_helper.mac``).
    Measured on two real BL15-2 beamtimes: 56 of 92 and 67 of 87 runs."""
    if c.get("statement_key") != "acquisition_method":
        return None
    lits = sorted({str(x).strip() for x in c.get("observed_literals") or () if str(x).strip()})
    named = [x for x in lits if _TECHNIQUE_WORD.search(x)]
    if len(lits) < 2 or not named:
        return None
    if len(named) > 1:
        # A second technique-like macro (e.g. an emission scan beside XAS) may be a different
        # measurement: identified, never merged — a merge candidate at most.
        return {
            "code": "several_technique_macros",
            "rule_id": ENGINE_RULE_ID,
            "statement_key": "acquisition_method",
            "candidate_id": c.get("candidate_id"),
            "detail": "more than one disagreeing reading names a technique; the run may hold more than one kind of measurement",
            "evidence": [{"literal": x, "names_a_technique": x in named} for x in lits[:10]],
            "effective_reading": {"kind": "literal", "value": [_norm_literal(x) for x in named]},
        }
    return {
        "code": "auxiliary_macro_read_as_method",
        "rule_id": ENGINE_RULE_ID,
        "statement_key": "acquisition_method",
        "candidate_id": c.get("candidate_id"),
        "detail": "exactly one disagreeing reading names a technique; the others look like helper macros the run also calls",
        "evidence": [{"literal": x, "names_a_technique": x in named} for x in lits[:10]],
        "effective_reading": {"kind": "literal", "value": _norm_literal(named[0])},
    }


def _sample_number_consistency(run_readings: Sequence[Mapping[str, dict]]) -> dict | None:
    """Beamtime-level: does `sample_or_electrode_number` identify samples at all here?

    When at least two sample numbers are each read beside two or more DIFFERENT sample
    names, and they are at least half of the numbers read beside a name, the number is not
    a sample identifier in this beamtime (measured: a naming profile reading the run counter
    as the sample number). Reported with counts; the key is then treated as ``unknown``.
    """
    by_number: dict[str, set] = {}
    for r in run_readings:
        n, s = r.get("sample_or_electrode_number"), r.get("sample_name")
        if not n or not s or n["kind"] == "conflicting" or s["kind"] == "conflicting":
            continue
        by_number.setdefault(_canon(n.get("value")), set()).add(_canon(s.get("value")))
    several = [k for k, names in by_number.items() if len(names) > 1]
    if len(several) >= 2 and len(several) * 2 >= len(by_number):
        return {
            "code": "sample_number_inconsistent_with_sample_name",
            "rule_id": ENGINE_RULE_ID,
            "statement_key": "sample_or_electrode_number",
            "detail": f"{len(several)} of {len(by_number)} sample numbers are each read beside two or more different sample names",
            "numbers_with_several_names": len(several),
            "numbers_with_a_name": len(by_number),
            "reclassified_as": CLASS_UNKNOWN,
        }
    return None


#: COUNTER_RULE: the importer's ordinal rule (``bl15.filenames.bare_integer_ordinal.v1``) reads the SECOND bare number
#: of a name as the "sample or electrode number". That holds where a name LEADS with its run number (BL15-2, DEC-47);
#: measured on a real BL6-2c beamtime it read the run counter ``10`` of ``PtCCNPs_on_Au_3_10_m1000mV`` (electrode 3)
#: as the electrode. Once a scientist's ``set_counter_positions`` answer names the position that number sits at in
#: the run's own name, the reading is no sample identity: it is left out (the run is then matched on its name with
#: the counter removed, ``sample_key_from_name_stem``). The candidate itself is unchanged evidence.
COUNTER_READ_AS_SAMPLE_NUMBER = "counter_token_read_as_sample_number"
SAMPLE_NUMBER_KEY = "sample_or_electrode_number"
_FILENAME_TOKEN_LOCATOR = re.compile(r"filename token (\d+)(?: \[chars (\d+)\.\.(\d+)\])?")


def name_token_position(stem: str, locator: Any) -> int | None:
    """The 1-based position grouping gives (:func:`_stem_tokens`, the positions a ``set_counter_positions`` answer
    names) to the token a ``filename token N [chars a..b]`` locator points at in ``stem``, or ``None`` when the
    locator is not one. Without a character span, the engine's own index (0-based) + 1."""
    m = _FILENAME_TOKEN_LOCATOR.match(str(locator or ""))
    if m is None:
        return None
    if m.group(2) is None:
        return int(m.group(1)) + 1
    start = int(m.group(2))
    marked = _SIGN.sub("\x00", str(stem))  # one character for one: offsets unchanged
    for n, t in enumerate(re.finditer(r"[^_\-\s.]+", marked), start=1):
        if t.start() <= start < t.end():
            return n
    return int(m.group(1)) + 1


#: finding 12 (audit of 18 Nov 2026): the source types whose FILE NAME is never a reading of a run's conditions: the
#: scientists' own merge / average of a run (a rough reference result, ``bundle.is_quick_merge``)
PROCESSED_SOURCE_TYPES = frozenset({"processed_spectrum"})
CARE_CODE = "conflicting_condition"
CARE_SHOWN = 3


def _witness_words(e: Mapping, processed: bool) -> str:
    where = str(e.get("locator") or "")
    if processed:
        return f"the name of the scientists' own merge file {e.get('relative_path')}"
    if where.startswith("filename token"):
        return "the file name"
    if "header" in where:
        return "the scan header"
    return "a file"


def care_reasons(bundle: Mapping, group: Mapping) -> list[dict]:
    """Why ``group`` carries the care flag (``needs_care``: a ``conflicting_condition`` split reason), one row per
    condition: ``{"condition", "readings": [{"value", "from": [...]}], "why", "only_a_processed_output_name"}``.

    ``from`` says where each reading is written (the file name, the scan header, the name of the scientists' own
    merge file). ``only_a_processed_output_name`` is true when a reading is witnessed ONLY by the name of a
    processed output: that is no reading of the run (a build since 1.13.0 never takes it as one), so the flag is an
    artefact of an older import and a re-import drops it. Nothing is changed here; this only says why."""
    conds = [sr for sr in group.get("split_reasons") or () if isinstance(sr, Mapping) and sr.get("code") == CARE_CODE]
    from . import bundle as B

    # 1.23.0 (DEC-101): an OPEN disagreement of the sources about a condition of one of the group's runs carries the
    # care flag too (bundle.group_condition_conflicts): the attenuator a file name writes against the header's, a
    # cycling-history token against the file's first line. Found only by hand in a fresh session before.
    said_conds = {sr.get("condition") for sr in conds}
    extra = []
    for c in B.group_condition_conflicts(bundle, group):
        if c["condition"] in said_conds:
            continue
        said_conds.add(c["condition"])
        vals = list(dict.fromkeys(str(v) for v in c["readings"] if v is not None))
        extra.append({"condition": c["condition"], "readings": [{"value": v, "from": []} for v in vals],
                      "why": f"{c['condition']}: the sources disagree, reading "
                             + "; ".join(repr(v) for v in vals[:6]) + " (an open disagreement, no one decided it yet)",
                      "only_a_processed_output_name": False})
    if not conds:
        return extra
    cand = {c["candidate_id"]: c for c in bundle.get("candidates") or ()}
    processed = {s.get("source_id") for s in bundle.get("sources") or ()
                 if ((s.get("classification") or {}).get("source_type")) in PROCESSED_SOURCE_TYPES}
    processed |= {f.get("source_id") for po in bundle.get("processed_outputs") or () for f in po.get("files") or ()}
    basis = {k: v for cat in ("sample", "technique", "environment", "conditions", "unclassified")
             for k, v in ((group.get("basis") or {}).get(cat) or {}).items() if isinstance(v, Mapping)}
    out = []
    for sr in conds:
        key = sr.get("condition")
        by_value: dict[str, dict] = {}
        for cid in (basis.get(key) or {}).get("candidate_ids") or ():
            for e in (cand.get(cid) or {}).get("evidence") or ():
                lit = _norm_literal(e.get("literal_value"))
                if lit is None:
                    continue
                row = by_value.setdefault(lit, {"value": lit, "from": [], "_all_processed": True})
                is_processed = e.get("source_id") in processed
                row["_all_processed"] = row["_all_processed"] and is_processed
                words = _witness_words(e, is_processed)
                if words not in row["from"]:
                    row["from"].append(words)
        rows = sorted(by_value.values(), key=lambda r: r["value"])
        only = [r["value"] for r in rows if r.pop("_all_processed")]
        if not rows:  # the witnesses are not held (cut): the readings as the split reason gives them
            rows = [{"value": str(v), "from": []} for v in sr.get("readings") or ()]
        said = "; ".join(f"{r['value']!r}" + (f" ({', '.join(r['from'][:2])})" if r["from"] else "") for r in rows[:6])
        why = f"{key}: its files read {said}"
        if only and len(only) < len(rows):
            why += (f". The reading {', '.join(repr(v) for v in only)} is only the name of the scientists' own merge "
                    "file, which is no reading of the run: an older import took it as one, and importing the folder "
                    "again with this build drops it")
        out.append({"condition": key, "readings": rows, "why": why,
                    "only_a_processed_output_name": bool(only) and len(only) < len(rows)})
    return out + extra


def own_name_witnesses(candidate: Mapping, stem: str) -> list[Mapping]:
    """The candidate's evidence read from the run's OWN file name (a ``filename token`` locator on a file named
    ``stem``), not from a scan file's name inside its folder."""
    return [e for e in candidate.get("evidence") or ()
            if str(e.get("locator") or "").startswith("filename token")
            and str(e.get("relative_path") or "").rsplit("/", 1)[-1] == stem]


def _counter_read_as_sample_number(c: Mapping, run: Mapping, positions: Sequence[int], decision: Mapping) -> dict | None:
    """COUNTER_RULE: the issue when every own-name witness of a sample-number reading sits at a position the
    scientist named a run counter, else ``None``."""
    if c.get("statement_key") != SAMPLE_NUMBER_KEY:
        return None
    if c.get("evidence_truncated"):
        # witnesses were cut: taken only when the reading is ONE literal and every witness shown points at the same
        # engine token index (the witnesses not shown then read that literal at that index too)
        idx = {m.group(1) for e in c.get("evidence") or () if (m := _FILENAME_TOKEN_LOCATOR.match(str(e.get("locator") or "")))}
        if len({str(x) for x in c.get("observed_literals") or ()}) != 1 or len(idx) != 1 \
                or any(not _FILENAME_TOKEN_LOCATOR.match(str(e.get("locator") or "")) for e in c.get("evidence") or ()):
            return None
    stem = str(run.get("stem") or "")
    # a NUMBERED position only: a `last` answer is not applied here. Its exemption (last_counter_exempt) reads the
    # names of one prefix as a family, and dropping the reading there would join a name with no counter to the names
    # that have one (`…_pH2_3` with `…_pH2_3_001`, `…_pH2_3_002`; test_local_import_merge_conditions)
    counted = {p for p in positions if p != LAST_POSITION}
    own = own_name_witnesses(c, stem)
    at = {name_token_position(stem, e.get("locator")) for e in own}
    if not own or None in at or not at <= counted or len(at) != 1:
        return None
    (pos,) = at
    return {
        "code": COUNTER_READ_AS_SAMPLE_NUMBER,
        "rule_id": ENGINE_RULE_ID,
        "statement_key": SAMPLE_NUMBER_KEY,
        "candidate_id": c.get("candidate_id"),
        "position": pos,
        "decision_id": decision.get("decision_id"),
        "detail": (f"the number at file-name position {pos} was read as the sample or electrode number, and the "
                   f"scientist's set_counter_positions answer names position {pos} a run counter"),
        "evidence": [{"source_id": e.get("source_id"), "locator": e.get("locator"), "literal": e.get("literal_value")}
                     for e in own[:10]],
        "effective_reading": None,
    }


def engine_reading_issues(bundle: Mapping) -> dict:
    """Every known engine misreading in ``bundle``: per run and beamtime-level. No I/O."""
    cands = {c["candidate_id"]: c for c in bundle.get("candidates") or () if "candidate_id" in c}
    per_run: dict[str, list[dict]] = {}
    for run in bundle.get("runs") or ():
        for cid in run.get("candidate_ids") or ():
            c = cands.get(cid)
            if not c or c.get("extracted_state") != "conflicting":
                continue
            if classify_key(c.get("statement_key") or "") == CLASS_BOOKKEEPING:
                continue
            issue = _scan_index_misread(c, run) or _unit_spelling_misread(c) or _auxiliary_macro_misread(c)
            if issue:
                per_run.setdefault(run["run_key"], []).append(issue)
    decision = counter_positions_in_force(bundle)  # slice 5f: or the counter deduced from a file sequence
    cpos = list((decision or {}).get("positions") or ())
    if cpos:
        exempt = (last_counter_exempt(r.get("stem") or "" for r in bundle.get("runs") or ())
                  if LAST_POSITION in cpos else frozenset())
        for run in bundle.get("runs") or ():
            fixed = {i.get("candidate_id") for i in per_run.get(run["run_key"], ())}
            for cid in run.get("candidate_ids") or ():
                c = cands.get(cid)
                if not c or cid in fixed or c.get("extracted_state") == "conflicting":
                    continue
                issue = _counter_read_as_sample_number(
                    c, run, stem_counter_positions(run.get("stem") or "", cpos, exempt), decision)
                if issue:
                    per_run.setdefault(run["run_key"], []).append(issue)
    for run_key, issue in _exported_file_misreads(bundle):
        per_run.setdefault(run_key, []).append(issue)
    return {"per_run": per_run}


def _exported_file_misreads(bundle: Mapping) -> list[tuple[str, dict]]:
    out = []
    # stem -> EVERY run with scans carrying it: a name shared by several runs (different
    # folders) names no one of them, so the export is flagged and joined to none.
    stems: dict[str, list[str]] = {}
    for r in bundle.get("runs") or ():
        if int(r.get("scan_count") or 0) > 0:
            stems.setdefault(r.get("stem"), []).append(r["run_key"])
    for run in bundle.get("runs") or ():
        m = _EXPORT_EXT.match(str(run.get("stem") or ""))
        if int(run.get("scan_count") or 0) == 0 and m and m.group("base") in stems:
            keys = stems[m.group("base")]
            one = keys[0] if len(keys) == 1 else None
            out.append((run["run_key"],
                {
                    "code": "exported_file_read_as_acquisition",
                    "rule_id": ENGINE_RULE_ID,
                    "statement_key": None,
                    "detail": (
                        "a zero-scan run named like another run plus a data-file extension: likely the scientist's exported/processed file of that run"
                        if one else
                        f"a zero-scan run named like {len(keys)} runs plus a data-file extension: likely an exported/processed file, but of which run is ambiguous, so it is joined to none"
                    ),
                    "evidence": [{"stem": run.get("stem"), "source_id": run.get("acquisition_source_id"), "same_as_run_key": one, "ambiguous_run_keys": keys if one is None else []}],
                    "related_run_key": one,
                }
            ))
    return out


# --- per-run reading -----------------------------------------------------------------------


def _run_readings(run: Mapping, cands: Mapping[str, Mapping], issues: Sequence[Mapping]) -> tuple[dict[str, dict], dict[str, list]]:
    """(grouping readings by key, bookkeeping literals by key). Engine misreadings applied."""
    fixed = {i["candidate_id"]: i for i in issues if i.get("candidate_id")}
    out: dict[str, dict] = {}
    books: dict[str, list] = {}
    for cid in run.get("candidate_ids") or ():
        c = cands.get(cid)
        if c is None or not c.get("statement_key"):
            continue
        key = c["statement_key"]
        if classify_key(key) == CLASS_BOOKKEEPING:
            if key in ("legacy_run_or_file_number", "repeat_marker"):
                books.setdefault(key, []).extend(c.get("observed_literals") or [])
            continue
        if cid in fixed:
            r = fixed[cid]["effective_reading"]
            r = dict(r, engine_reading_issue=fixed[cid]["code"]) if r else None
        else:
            r = _reading(c, run)
        if r is None:
            continue
        prev = out.get(key)
        if prev is None:
            out[key] = {**r, "candidate_ids": [cid]}
            continue
        ids = prev["candidate_ids"] + [cid]
        if prev["kind"] != "conflicting" and r["kind"] != "conflicting" and _canon(prev.get("value")) == _canon(r.get("value")):
            out[key] = {**prev, "candidate_ids": ids}
        else:
            readings = sorted({_canon(x.get("value") if x["kind"] != "conflicting" else x.get("readings")) for x in (prev, r)})
            out[key] = {"kind": "conflicting", "readings": readings, "candidate_ids": ids}
    return out, books


def _comparable(reading: Mapping | None, key: str | None = None) -> str | None:
    """What a reading is compared as. STEP_RULE_ID: a ``step_number`` is compared by its sequence position
    (``step5`` and ``step05`` are step 5), never by its spelling."""
    if reading is None:
        return None
    if key == "step_number" and reading.get("kind") != "conflicting":
        pos = _sequence_position(reading)
        if pos is not None:
            return _canon({"kind": "step_position", "value": pos})
    return _canon({"kind": reading["kind"], "value": reading.get("value"), "readings": reading.get("readings")})


def _category(key: str, klass: str) -> str:
    if klass == CLASS_UNKNOWN:
        return "unclassified"
    if key in SAMPLE_KEYS:
        return "sample"
    if key in TECHNIQUE_KEYS:
        return "technique"
    if key in ENVIRONMENT_KEYS:
        return "environment"
    return "conditions"


# --- roles ---------------------------------------------------------------------------------


def _name_tokens(name: str) -> list[str]:
    return [t for t in _TOKEN_SPLIT.split(name.casefold()) if t]


def role_from_name(name: str) -> tuple[str, str] | None:
    """(role, token) when a name token marks a reference or alignment acquisition (a PROPOSAL the scientist confirms;
    the token is the basis shown).

    A token starting ``align``/``rough`` is alignment; one starting ``foil``/``calib``/``reference``/``standard`` or
    equal to ``ref``/``std`` is a reference. THE ELEMENT RULE (:func:`element_reference_token`): a token that is a
    chemical element symbol (the 118 of ``template.ELEMENT_SYMBOLS``, matched without case) followed by ``calib`` or
    ``foil`` and nothing else but a calibration ending or digits (``SCALIB_901``, ``FeFOIL``, ``CuFoil_01``) is a
    reference too, conservatively: not ``Scalibur`` or ``SCALE`` (no such word follows), not ``Recalib`` (a word,
    :data:`_ELEMENT_REFERENCE_WORDS`), and not in a name that also writes a condition (a potential, pH,
    concentration or open circuit: ``NiFoil_1MKOH_0p5V`` is a foil ELECTRODE measured as a sample)."""
    for tok in _name_tokens(name):
        if tok.startswith(_ALIGN_PREFIXES):
            return ROLE_ALIGNMENT, tok
    for tok in _name_tokens(name):
        if tok.startswith(_REFERENCE_PREFIXES) or tok in _REFERENCE_EXACT:
            return ROLE_REFERENCE, tok
    tok = element_reference_token(name)
    if tok is not None:
        return ROLE_REFERENCE, tok
    return None


def name_role(name: str) -> tuple[str, dict] | None:
    """``(role, role_basis)`` a NAME proposes (:func:`role_from_name`), or ``None``. The basis is the rule's own:
    ``name_token`` of :data:`ROLE_RULE_ID` for the prefix rules, ``element_name_token`` of
    :data:`ELEMENT_ROLE_RULE_ID` for the element rule (so a run the prefix rules classify keeps its basis)."""
    named = role_from_name(name)
    if named is None:
        return None
    if named[0] == ROLE_REFERENCE and element_reference_token(name) == named[1] and not _prefix_reference(named[1]):
        return named[0], {"rule_id": ELEMENT_ROLE_RULE_ID, "basis": ELEMENT_ROLE_BASIS, "token": named[1], "name": name}
    return named[0], {"rule_id": ROLE_RULE_ID, "basis": "name_token", "token": named[1], "name": name}


def _prefix_reference(tok: str) -> bool:
    return tok.startswith(_REFERENCE_PREFIXES) or tok in _REFERENCE_EXACT


def element_reference_token(name: str) -> str | None:
    """The first token of ``name`` (casefolded) that the ELEMENT rule reads as a reference, or ``None``:

    * an element symbol (``template.ELEMENT_SYMBOLS``, matched without case) + ``calib`` (``SCALIB``, ``Aucalib2``),
      any element but ``No``, and not the word ``recalib``;
    * a common calibration-foil element (:data:`_FOIL_ELEMENTS`) + ``foil`` (``FeFOIL``, ``CuFoil``), and only when
      no other token is an electrode / cathode / anode / WE / CE / RE / cell / window / filter / sample word
      (:data:`_FOIL_NOT_REFERENCE`) or an electrolyte formula (``NiFoil_KOH``);
    * never in a name that writes a condition (a potential, pH, concentration, open circuit)."""
    from .template import ELEMENT_SYMBOLS, electrolyte_formula

    symbols = {e.casefold() for e in ELEMENT_SYMBOLS}
    tokens = _name_tokens(name)
    found = foil = None
    for tok in tokens:
        for n in (1, 2):
            head, rest = tok[:n], tok[n:]
            if head in symbols and head not in _ELEMENT_CALIB_NOT and tok not in _ELEMENT_CALIB_WORDS \
                    and _ELEMENT_CALIB_REST.fullmatch(rest):
                found = tok
            elif head in _FOIL_ELEMENTS and _ELEMENT_FOIL_REST.fullmatch(rest):
                found, foil = tok, tok
        if found:
            break
    if found is None or any(_condition_shaped(t) for t in _stem_tokens(name)):
        return None
    if foil is not None and any(t != foil and (_FOIL_NOT_REFERENCE.match(t) or electrolyte_formula(orig))
                                for t, orig in zip(tokens, [x for x in re.split(r"[_\-\s.]+", str(name)) if x])):
        return None
    return found


#: THE XDC NOT-A-MEASUREMENT RULE (an SSRL EXAFS Data Collector run, BL4-3 style). The SPEC path marks an alignment
#: file ``run_candidate: false`` from its CONTENT (the engine classifier); an XDC scan has no such classifier, so
#: measured on a real BL4-3 beamtime every alignment, foil and calibration run (26 of 53) was asked the sample and
#: condition questions and an alignment scan was "the nearest group to a record". This rule marks a run as not a
#: measurement run, at import, ONLY from what EVERY scan's HEADER says: a comment line that starts ``Alignment``
#: (the collector's alignment mode writes "Alignment experiment"), an alignment-mode region or detector file
#: (``align.argn``, ``*.adet``), or a comment line that is only an element and ``foil`` (``Ti foil``,
#: ``Cu foil reference``). A header on one scan of several is not enough, and a region file NAMED for a foil
#: (``TiEdge_Foil.rgn``) is not either: a sample may be run on it. A NAME never takes a run out: it only proposes a
#: role (:data:`XDC_NAME_ROLE_RULE_ID`), as a SPEC name does.
XDC_NOT_MEASUREMENT_RULE_ID = "isaac.grouping.xdc_not_a_measurement.v1"
XDC_SOURCE_TYPE = "generic:ssrl_xdc_v1"
_ALIGN_HEADER_LINE = re.compile(r"^\s*alignment\b", re.IGNORECASE)
_ALIGN_HEADER_FILE = re.compile(r"(?:^align\w*\.\w+$|\.a(?:rgn|det)$)", re.IGNORECASE)
_FOIL_HEADER_LINE = re.compile(
    r"^\s*(?P<el>[A-Z][a-z]?)\s*-?\s*foils?(?:\s+(?:ref|reference|calib|calibration|for\s+calibration|for\s+energy\s+calibration))?\s*$")

#: THE XDC NAME ROLE RULE: what an XDC run's NAME proposes, a role only (``reference`` / ``alignment``, as
#: :func:`role_from_name` does for SPEC): the run stays a measurement, its group can become a record, and the
#: proposal is said as judged from the name (:data:`NAME_ROLE_NOTE`). Whole words only: ``align``/``alignment``,
#: ``calib``/``calibration``, ``foil`` (each with a number, or an element glued on: ``Tifoil``, ``SCALIB``), and
#: ``rough`` only beside a foil or an align word (``00_Tifoil_rough_072``); never ``aligned``, ``calibrated`` or
#: ``roughness``. Never a name that puts the foil, a substrate or a support beside a sample word or a condition
#: (``Cu_on_Ti_foil``, ``foil_supported_Pt_NPs``, ``NiFoil_pristine``, ``Cufoil_after_cycling``,
#: ``Pt_foil_annealed_500C``, a potential, a pH, a concentration, an electrode word). The standard words (``std``,
#: ``standard``, ``ref``, ``reference``) propose a reference as they do for SPEC: a standard is still measured.
XDC_NAME_ROLE_RULE_ID = "isaac.grouping.xdc_name_role.v1"
NAME_ROLE_NOTE = ("judged from the name only: say if this is a sample (`isaac bundle decide <bundle_dir> --target "
                  "<group id> --decision set_role --value sample --by \"<your name>\"`). Confirm the group and answer its "
                  "questions and it becomes a record like any other; reject it to leave it out")
_XDC_ALIGN_WORD = re.compile(r"^align(?:ment)?\d*$")
_XDC_ROUGH_WORD = re.compile(r"^rough\d*$")
_XDC_CALIB_REST = re.compile(r"calib(?:ration)?\d*")
_XDC_FOIL_REST = re.compile(r"foils?\d*")
#: a word beside the foil that makes the name a sample (a support, a substrate, a history or a state)
_SAMPLE_BESIDE = re.compile(
    r"^(?:on|onto|in|with|supported|support\w*|substrate\w*|pristine|fresh|after\w*|before\w*|anneal\w*|"
    r"cycl\w*|calcin\w*|treated|oxidi[sz]ed|reduced|used|aged|nps?|nanoparticles?)$")
_TEMPERATURE_TOKEN = re.compile(r"^\d+(?:[p.]\d+)?(?:c|k|degc|deg)$")


def _xdc_word(tok: str, rest: re.Pattern, elements: Container[str] | None) -> bool:
    """``tok`` is the word (``rest``) on its own, or glued onto an element symbol (``elements``; any of the 118 when
    ``None``)."""
    from .template import ELEMENT_SYMBOLS

    if rest.fullmatch(tok):
        return True
    symbols = elements if elements is not None else {e.casefold() for e in ELEMENT_SYMBOLS} - _ELEMENT_CALIB_NOT
    return any(tok[:n] in symbols and rest.fullmatch(tok[n:]) for n in (1, 2))


def xdc_name_role(stem: str) -> tuple[str, str] | None:
    """:data:`XDC_NAME_ROLE_RULE_ID`: ``(role, token)`` an XDC run's NAME proposes, or ``None``."""
    tokens = _name_tokens(stem)
    if not tokens:
        return None
    for tok in tokens:
        if tok in _REFERENCE_EXACT or tok.startswith(("reference", "standard")):
            return ROLE_REFERENCE, tok
    if any(_condition_shaped(t) for t in _stem_tokens(stem)) or any(
            _SAMPLE_BESIDE.match(t) or _TEMPERATURE_TOKEN.match(t) or _FOIL_NOT_REFERENCE.match(t) for t in tokens):
        return None
    foil = [t for t in tokens if _xdc_word(t, _XDC_FOIL_REST, _FOIL_ELEMENTS)]
    align = [t for t in tokens if _XDC_ALIGN_WORD.match(t)]
    if align:
        return ROLE_ALIGNMENT, align[0]
    rough = [t for t in tokens if _XDC_ROUGH_WORD.match(t)]
    if rough and foil:
        return ROLE_ALIGNMENT, rough[0]
    calib = [t for t in tokens if _xdc_word(t, _XDC_CALIB_REST, None)]
    if calib:
        return ROLE_REFERENCE, calib[0]
    if foil:
        return ROLE_REFERENCE, foil[0]
    return None


#: 1.16.0 (audit of 18 Nov 2026, rule 13): an XDC run whose NAME says it is a reference STANDARD proposes the role
#: ``reference`` (a proposal, said as judged from the name, as :data:`XDC_NAME_ROLE_RULE_ID`): a mineral name
#: (``ANATASE``, ``rutile``), ``elemental`` before an element symbol (``elemental_S``), a weight-percent dilution
#: (``0p8wtpc``, ``5wt``) or a dilution matrix (``sucrose``, ``sugar``, ``BN``, ``cellulose``) ONLY where every other
#: word is a stoichiometric formula (review of PR 346, I5) - and never beside a condition (a potential, a pH, an
#: electrolyte), a support, form or history word (``film``, ``postXAS``), or a temperature. A formula token alone
#: (``TiO2``) is not enough: ``IrTiO2`` is a sample.
XDC_STANDARD_NAME_RULE_ID = "isaac.grouping.xdc_standard_name.v1"
_STANDARD_MINERALS = frozenset({"anatase", "rutile", "brookite"})
_STANDARD_MATRICES = frozenset({"sucrose", "sugar", "bn", "cellulose"})
_STANDARD_DILUTION = re.compile(r"^\d+(?:[p.]\d+)?wt(?:pc|pct|%)?$")
#: review of PR 346, I5: a form, support or history word makes a name a sample's (``RuO2_rutile_film``,
#: ``TiO2_brookite_postXAS``)
_STANDARD_NOT = re.compile(r"^(?:films?|layers?|coat\w*|deposit\w*|thin|post\w*|pre\w*|electrode\w*|cell)$")
#: tokens that name no material (a counter, a size, a spot, a counting note)
_STANDARD_NEUTRAL = re.compile(r"^(?:\d+|\d+(?:p\d+)?x\d+(?:p\d+)?(?:mm|um)?|spot\w*|k\d+|i\d+|opt|lowcounts|std)$")
#: a stoichiometric formula as written (``Ti2O3``, ``CoSO4``, ``Na2S2O3``): element symbols with at least one count
_FORMULA = re.compile(r"^(?:[A-Z][a-z]?\d*)+$")


def xdc_standard_role(stem: str) -> tuple[str, str] | None:
    """:data:`XDC_STANDARD_NAME_RULE_ID`: ``(reference, token)`` when an XDC run's name says it is a reference
    standard, or ``None``."""
    from .template import ELEMENT_SYMBOLS

    tokens = _name_tokens(stem)
    if not tokens or any(_condition_shaped(t) for t in _stem_tokens(stem)) or any(
            _SAMPLE_BESIDE.match(t) or _TEMPERATURE_TOKEN.match(t) for t in tokens):
        return None
    if any(_STANDARD_NOT.match(t) for t in tokens):
        return None
    symbols = {e.casefold() for e in ELEMENT_SYMBOLS}
    for i, tok in enumerate(tokens):
        if tok in _STANDARD_MINERALS or (tok == "elemental" and i + 1 < len(tokens) and tokens[i + 1] in symbols):
            return ROLE_REFERENCE, tok
    # a dilution or a matrix is how ANY transmission pellet is made: it names a standard only when every other word of
    # the name is a stoichiometric formula (``0p7wtpc_Ti2O3``), never beside a sample's own name (``CoMOF_10wt_BN``)
    cue = next((t for t in tokens if t in _STANDARD_MATRICES or _STANDARD_DILUTION.match(t)), None)
    if cue is None:
        return None
    rest = [t for t in _stem_tokens(stem) if t.casefold() not in _STANDARD_MATRICES
            and not _STANDARD_DILUTION.match(t.casefold()) and not _STANDARD_NEUTRAL.match(t.casefold())]
    formulas = [t for t in rest if _is_formula(t, ELEMENT_SYMBOLS)]
    return (ROLE_REFERENCE, cue) if rest and len(formulas) == len(rest) else None


def _is_formula(token: str, elements: Container[str]) -> bool:
    """``Ti2O3`` / ``CoSO4``: element symbols, each with an optional count, at least one count written."""
    if not _FORMULA.fullmatch(token) or not re.search(r"\d", token):
        return False
    return all(sym in elements for sym in re.findall(r"[A-Z][a-z]?", token))


def _header_not_measurement(statement: Mapping) -> str | None:
    """The role ONE header statement of an XDC scan states (:data:`XDC_NOT_MEASUREMENT_RULE_ID`), or ``None``."""
    key, lit = statement.get("key"), str(statement.get("literal") or "").strip()
    if key == "free_text" or key == "header_line_8_literal":
        if _ALIGN_HEADER_LINE.match(lit):
            return ROLE_ALIGNMENT
        m = _FOIL_HEADER_LINE.match(lit)
        if m and m.group("el").casefold() in _FOIL_ELEMENTS:
            return ROLE_REFERENCE
        return None
    if key in ("region_file", "detector_file") and _ALIGN_HEADER_FILE.search(lit):
        return ROLE_ALIGNMENT
    return None


def xdc_not_a_measurement(stem: str, statements: Sequence[Mapping]) -> dict | None:
    """:data:`XDC_NOT_MEASUREMENT_RULE_ID`: ``{rule_id, role, basis, ...}`` when an XDC run named ``stem`` whose scan
    headers say ``statements`` (the reader's statements: ``key``, ``literal``, ``source_relative_path``, ``locator``)
    is an alignment, a reference foil or a calibration run BY EVERY SCAN'S HEADER, else ``None``: ``basis``
    ``scan_header``, with each scan's ``evidence`` (the first statement that says it). ``stem`` is only recorded."""
    by_scan: dict[str, list[Mapping]] = {}
    for st in statements:
        path = st.get("source_relative_path")
        if path is not None and st.get("key") != "exp_data_file":
            by_scan.setdefault(str(path), []).append(st)
    if not by_scan:
        return None
    roles: set[str] = set()
    evidence = []
    for path in sorted(by_scan):
        said = [(r, st) for st in by_scan[path] if (r := _header_not_measurement(st)) is not None]
        if not said:
            return None  # one scan that does not say it: the run stays a measurement
        roles |= {r for r, _ in said}
        r, st = said[0]
        evidence.append({"source_relative_path": path, "locator": st.get("locator"), "key": st.get("key"),
                         "literal": str(st.get("literal") or "").strip(), "role": r})
    if len(roles) != 1:
        return None  # the headers say different things: nothing is proposed
    return {"rule_id": XDC_NOT_MEASUREMENT_RULE_ID, "role": roles.pop(), "basis": "scan_header",
            "evidence": evidence[:10], "name": stem}


def run_role(run: Mapping, sources_by_id: Mapping[str, Mapping] | None = None) -> tuple[str, dict]:
    """The run's role and the evidence for it (``isaac.grouping.run_role.v0``).

    1. The engine's content-led classifier: ``source_type`` ``alignment`` -> alignment,
       ``standard_or_reference`` -> reference.
    2. Otherwise a stem token: starting ``align``/``rough`` -> alignment; starting
       ``foil``/``calib``/``reference``/``standard`` or equal to ``ref``/``std`` -> reference; an element
       symbol + ``calib``/``foil`` (``SCALIB``, ``FeFOIL``; :func:`role_from_name`) -> reference. An XDC run instead:
       its scan headers (:data:`XDC_NOT_MEASUREMENT_RULE_ID`), else its name (:data:`XDC_NAME_ROLE_RULE_ID`).
    3. Otherwise ``sample``.
    """
    stype = run.get("source_type")
    acq = (sources_by_id or {}).get(run.get("acquisition_source_id") or "", {})
    if stype in _ENGINE_ROLE:
        cls = acq.get("classification") or {}
        return _ENGINE_ROLE[stype], {
            "rule_id": ROLE_RULE_ID,
            "basis": "engine_classifier",
            "source_type": stype,
            "classifier_id": cls.get("classifier_id"),
            "classifier_reason": cls.get("reason"),
            "source_id": run.get("acquisition_source_id"),
        }
    if stype == XDC_SOURCE_TYPE:
        # XDC_NOT_MEASUREMENT_RULE_ID: every scan header says it is an alignment or a reference foil (the import
        # marked it not a measurement run); else XDC_NAME_ROLE_RULE_ID: what its name PROPOSES, said as judged from it
        said = (run.get("other_relationships") or {}).get("not_a_measurement")
        if isinstance(said, Mapping) and said.get("basis") == "scan_header" and said.get("role") in (ROLE_ALIGNMENT, ROLE_REFERENCE):
            return said["role"], {"rule_id": XDC_NOT_MEASUREMENT_RULE_ID, "basis": "scan_header",
                                  "evidence": list(said.get("evidence") or ())[:3], "name": run.get("stem"),
                                  "source_id": run.get("acquisition_source_id")}
        name = str(run.get("stem") or run.get("label") or "")
        named = xdc_name_role(name)
        if named:
            shared = name_role(name)
            if shared is not None and (shared[0], shared[1]["token"]) == named:
                # the SPEC rule reads the same word: its basis, unchanged (the groups row says it is judged from the name)
                return named[0], {**shared[1], "name": run.get("stem"), "source_id": run.get("acquisition_source_id")}
            return named[0], {"rule_id": XDC_NAME_ROLE_RULE_ID, "basis": "name_token", "token": named[1],
                              "name": run.get("stem"), "source_id": run.get("acquisition_source_id")}
        standard = xdc_standard_role(name)
        if standard:
            return standard[0], {"rule_id": XDC_STANDARD_NAME_RULE_ID, "basis": "name_token", "token": standard[1],
                                 "name": run.get("stem"), "source_id": run.get("acquisition_source_id")}
        return ROLE_SAMPLE, {"rule_id": ROLE_RULE_ID, "basis": "default_sample", "source_type": stype}
    named = name_role(str(run.get("stem") or run.get("label") or ""))
    if named:
        return named[0], {**named[1], "name": run.get("stem"), "source_id": run.get("acquisition_source_id")}
    return ROLE_SAMPLE, {"rule_id": ROLE_RULE_ID, "basis": "default_sample", "source_type": stype}


# --- grouping ------------------------------------------------------------------------------


def group_id_for(experiment_key: str, run_keys: Iterable[str]) -> str:
    h = hashlib.sha256((experiment_key + "\n" + "\n".join(sorted(run_keys))).encode("utf-8")).hexdigest()
    return "rg-" + h[:16]


def experiment_key_of(bundle: Mapping) -> str:
    """One ISAAC experiment = one beamtime folder: the source root's NAME (never a path)."""
    root = bundle.get("source_root") or {}
    return "experiment:" + str(root.get("label") or bundle.get("bundle_id") or "unnamed")


def _basis(readings_list: Sequence[Mapping[str, dict]], classes: Mapping[str, str]) -> dict:
    basis: dict = {"sample": {}, "technique": {}, "environment": {}, "conditions": {}, "unclassified": {}}
    for key in sorted({k for r in readings_list for k in r}):
        rs = [r[key] for r in readings_list if key in r]
        first = rs[0]
        entry: dict = {
            "value": None if first["kind"] == "conflicting" else first.get("value"),
            "kind": first["kind"],
            "key_class": classes[key],
            "candidate_ids": sorted({cid for r in rs for cid in r["candidate_ids"]}),
        }
        if first["kind"] == "conflicting":
            entry["readings"] = first.get("readings")
        if first.get("engine_reading_issue"):
            entry["engine_reading_issue"] = first["engine_reading_issue"]
        if first.get("sample_key_basis"):
            entry["sample_key_basis"] = first["sample_key_basis"]
            entry["value"] = first.get("value")
        if key == "step_number" and classes[key] == CLASS_CONDITION:
            # STEP_RULE_ID: the step number is the group's place in the potential sequence
            entry["sequence_position"] = _sequence_position(first)
            entry["rule_id"] = STEP_RULE_ID
        basis[_category(key, classes[key])][key] = entry
    return basis


def _sequence_position(reading: Mapping) -> int | None:
    """The step number a ``step_number`` reading states (``step05`` -> 5), or ``None`` when none is read."""
    for v in [reading.get("value"), *list(reading.get("readings") or ())]:
        m = re.search(r"(\d+)", str(v if not isinstance(v, Mapping) else v.get("value")))
        if m:
            return int(m.group(1))
    return None


def _shown(r: Mapping | None):
    if r is None:
        return None
    return {"conflicting": r.get("readings")} if r["kind"] == "conflicting" else r.get("value")


def _diff(a: Mapping[str, dict], b: Mapping[str, dict], classes: Mapping[str, str]) -> list[dict]:
    out = []
    for key in sorted(set(a) | set(b)):
        ca, cb = _comparable(a.get(key), key), _comparable(b.get(key), key)
        if ca == cb:
            continue
        if ca is None or cb is None:
            kind = "unknown_vs_known"
        elif a[key]["kind"] == "conflicting" or b[key]["kind"] == "conflicting":
            kind = "conflicting"
        else:
            kind = "differs"
        out.append({"condition": key, "key_class": classes[key], "category": _category(key, classes[key]), "kind": kind, "this": _shown(a.get(key)), "other": _shown(b.get(key))})
    return out


def propose(bundle: Mapping, *, max_split_reasons: int = 20, context: Mapping | None = None) -> dict:
    """Groups, merge candidates and engine-reading issues for ``bundle`` (deterministic; no I/O).

    ``context`` (a regroup passes the FULL bundle while ``bundle`` holds only the runs still
    to be proposed): the beamtime-level sample-number consistency check is computed over
    ``context``'s runs, so leaving runs out cannot change how a key is classified.

    ENFORCED: :func:`condition_violations` is run over the result; any proposed group it
    flags is dissolved (its runs are proposed alone and offered as a merge candidate,
    ``condition_check_failed``) and the dissolved groups are reported in
    ``violations_prevented``. The returned proposal therefore has no violation."""
    force: frozenset = frozenset()
    prevented: list[dict] = []
    for _ in range(4):
        result = _propose(bundle, max_split_reasons=max_split_reasons, _force_alone=force, _context=context)
        viol = condition_violations(bundle, result)
        if not viol:
            break
        prevented.extend(viol)
        bad = {v["group_id"] for v in viol}
        force = force | {k for g in result["record_groups"] if g["group_id"] in bad for k in g["member_run_keys"]}
    result["violations_prevented"] = prevented
    result["condition_violations"] = condition_violations(bundle, result)
    return result


def _propose(bundle: Mapping, *, max_split_reasons: int = 20, _force_alone: frozenset = frozenset(), _context: Mapping | None = None) -> dict:
    runs: Sequence[Mapping] = bundle.get("runs") or ()
    cands = {c["candidate_id"]: c for c in bundle.get("candidates") or () if "candidate_id" in c}
    sources = {s["source_id"]: s for s in bundle.get("sources") or () if "source_id" in s}
    exp_key = experiment_key_of(bundle)
    eng = engine_reading_issues(bundle)
    # slice 5f (DEC-105): the scientist's answer, else the counter deduced from a file sequence (yellow), read over the
    # whole beamtime (the context's runs on a regroup)
    counter_decision = counter_positions_in_force(_context or bundle)
    cpos = counter_decision["positions"] if counter_decision else ()
    # `last` is read against every name of the beamtime (the context's runs on a regroup), never this view's
    last_exempt = (last_counter_exempt(r.get("stem") or "" for r in (_context or bundle).get("runs") or ())
                   if LAST_POSITION in cpos else frozenset())

    # I6 (review of 5f): the runs the counter deduction SET ASIDE (an alignment, a standard's own numbering) are not read
    # under it: their numbers stay their own
    aside = ({str(a.get("stem")) for a in ((counter_decision or {}).get("deduction") or {}).get("runs_set_aside") or ()}
             if counter_decision and counter_decision.get("deduced_by_rule") else set())

    def cpos_of(run: Mapping) -> list[int]:
        if aside and str(run.get("stem") or "") in aside:
            return []
        return stem_counter_positions(run.get("stem") or "", cpos, last_exempt)

    raw = [_run_readings(run, cands, eng["per_run"].get(run["run_key"], [])) for run in runs]
    beamtime_issues = []
    overrides: dict[str, str] = {}
    if _context is not None:
        c_cands = {c["candidate_id"]: c for c in _context.get("candidates") or () if "candidate_id" in c}
        c_eng = engine_reading_issues(_context)
        c_raw = [_run_readings(run, c_cands, c_eng["per_run"].get(run["run_key"], [])) for run in _context.get("runs") or ()]
        sn = _sample_number_consistency([r for r, _ in c_raw])
    else:
        sn = _sample_number_consistency([r for r, _ in raw])
    if sn:
        beamtime_issues.append(sn)
        overrides["sample_or_electrode_number"] = CLASS_UNKNOWN

    def klass(key: str) -> str:
        return classify_key(key, overrides=overrides)

    data_files = exp_data_files(bundle)
    infos = []
    for index, (run, (readings, books)) in enumerate(zip(runs, raw)):
        role, role_basis = run_role(run, sources)
        classes = {k: klass(k) for k in readings}
        hard = sorted(k for k, r in readings.items() if r["kind"] == "conflicting" and classes[k] == CLASS_CONDITION)
        soft = sorted(k for k, r in readings.items() if r["kind"] == "conflicting" and classes[k] == CLASS_UNKNOWN)
        sample_known = any(k in readings and readings[k]["kind"] != "conflicting" and classes[k] == CLASS_CONDITION for k in SAMPLE_KEYS)
        scans = int(run.get("scan_count") or len(run.get("scans") or ()))
        issues = list(eng["per_run"].get(run["run_key"], []))
        if not sample_known and any(i["code"] in ("scan_index_token_read_as_value", COUNTER_READ_AS_SAMPLE_NUMBER)
                                    for i in issues):
            readings = dict(readings)
            readings["sample_name_stem"] = {
                "kind": "literal",
                "value": name_stem_key(run.get("stem") or "", counter_positions=cpos_of(run), known_counters=_known_counters(run)),
                "candidate_ids": [],
                "sample_key_basis": "name_stem",
                "_loose": name_stem_key(run.get("stem") or "", loose=True),
            }
            classes["sample_name_stem"] = CLASS_CONDITION
            sample_known = True
            issues.append({"code": "sample_key_from_name_stem", "rule_id": ENGINE_RULE_ID, "statement_key": "sample_name_stem", "evidence": [{"stem": run.get("stem"), "sample_key": readings["sample_name_stem"]["value"]}]})
        blocking = [i for i in issues if i["code"] not in MERGEABLE_MISREADINGS and i["code"] != "sample_key_from_name_stem"]
        blockers = []
        if hard:
            blockers.append("conflicting_condition")
        if soft:
            blockers.append("conflicting_unknown_key")
        if not sample_known:
            blockers.append("sample_identity_not_stated")
        if scans == 0:
            blockers.append("no_scans")
        if blocking:
            blockers.append("blocked_by_engine_reading")
        if run["run_key"] in _force_alone:
            blockers.append("condition_check_failed")
        name_key = name_stem_key(run.get("stem") or "", counter_positions=cpos_of(run), known_counters=_known_counters(run))
        data_file = data_files.get(str(run.get("run_id")))
        cond_sig = _canon({k: _comparable(r, k) for k, r in sorted(readings.items()) if classes[k] == CLASS_CONDITION})
        # For merge CANDIDATES only: the name-stem key with every digit token dropped.
        cond_sig_loose = _canon(
            {k: (_canon(["loose", r["_loose"]]) if k == "sample_name_stem" else _comparable(r, k)) for k, r in sorted(readings.items()) if classes[k] == CLASS_CONDITION}
        )
        unk_sig = _canon({k: _comparable(r) for k, r in sorted(readings.items()) if classes[k] == CLASS_UNKNOWN})
        infos.append(
            {
                "index": index, "run": run, "readings": readings, "books": books, "classes": classes,
                "role": role, "role_basis": role_basis, "hard": hard, "soft": soft, "blockers": blockers,
                "issues": issues, "blocking": blocking, "cond_sig": cond_sig, "cond_sig_loose": cond_sig_loose, "name_key": name_key, "unk_sig": unk_sig, "scans": scans,
                "base_name": base_name_key(run.get("stem") or "", data_file),
                # c16-r M4: a `.exp` DATA_FILE that names another acquisition than the run's own name (not used)
                "exp_differs": data_file if data_file and not exp_data_file_agrees(run.get("stem") or "", data_file) else None,
                "candidate_eligible": not hard and scans > 0,
            }
        )

    # Names must agree on every NON-counter token too: a differing number that is not a counter
    # keeps runs apart (they meet again as a merge candidate on the loose key).
    buckets: dict[Any, list[dict]] = {}
    for info in infos:
        key = ("merge", info["role"], info["cond_sig"], info["unk_sig"], info["name_key"]) if not info["blockers"] else ("alone", info["index"])
        buckets.setdefault(key, []).append(info)
    name_split: dict[tuple, set] = {}
    for info in infos:
        if not info["blockers"]:
            name_split.setdefault((info["role"], info["cond_sig"], info["unk_sig"]), set()).add(info["name_key"])
    merges_prevented_by_name_tokens = sum(1 for v in name_split.values() if len(v) > 1)

    groups = []
    for members in buckets.values():
        run_keys = [m["run"]["run_key"] for m in members]
        first = members[0]
        classes = {k: c for m in members for k, c in m["classes"].items()}
        flags: list[str] = []
        if any(m["run"].get("legacy_number_shared") for m in members):
            flags.append("duplicate_legacy_number")
        if any(m["books"].get("repeat_marker") for m in members):
            flags.append("repeat_marker_present")
        if not any(k in first["readings"] for k in TECHNIQUE_KEYS):
            flags.append("technique_not_stated")
        if len(members) > 1:
            flags.append("multi_run_group")
        if first["blocking"]:
            flags.append("blocked_by_engine_reading")
        differs = [{"run_key": m["run"]["run_key"], "stem": m["run"].get("stem"), "exp_data_file": m["exp_differs"]}
                   for m in members if m.get("exp_differs")]
        if differs:
            flags.append(EXP_NAME_DIFFERS_FLAG)
        despite = [
            {"kind": i["code"], "run_key": m["run"]["run_key"], "statement_key": i.get("statement_key"), "evidence": i.get("evidence"), "rule_id": i.get("rule_id")}
            for m in members
            for i in m["issues"]
            if i["code"] in MERGEABLE_MISREADINGS or i["code"] == "sample_key_from_name_stem"
        ]
        if despite and len(members) > 1:
            flags.append("merged_despite_engine_reading")
        g = {
            "group_id": group_id_for(exp_key, run_keys),
            "experiment_key": exp_key,
            "member_run_keys": run_keys,
            "member_run_ids": [m["run"].get("run_id") for m in members],
            "role": first["role"],
            "role_basis": first["role_basis"],
            "basis": _basis([m["readings"] for m in members], classes),  # members here are measurements; context runs join later
            "split_reasons": [],
            "status": "proposed",
            "questions": [],
            "flags": flags,
            "merge_candidate_ids": [],
            "engine_reading_issues": [i for m in members for i in m["issues"]],
            "merged_despite_engine_reading": despite if len(members) > 1 else [],
            "context_run_keys": [],
            **({"exp_data_file_differs": differs} if differs else {}),
            "counter_positions_basis": (counter_decision or {}).get("decision_id") if any("sample_name_stem" in m["readings"] for m in members) and counter_decision else None,
            "rule_id": GROUPING_RULE_ID,
            "_members": members,
        }
        groups.append(g)

    # An exported file read as a zero-scan acquisition joins its run's group as CONTEXT (no
    # scans merged), when every condition it states agrees with that run's.
    by_run = {m["run"]["run_key"]: g for g in groups for m in g["_members"]}
    for info in infos:
        exp_issue = next((i for i in info["issues"] if i["code"] == "exported_file_read_as_acquisition"), None)
        if not exp_issue or info["hard"]:
            continue
        target, own = by_run.get(exp_issue.get("related_run_key")), by_run.get(info["run"]["run_key"])
        if target is None or own is None or target is own or len(own["_members"]) != 1:
            continue
        ref = target["_members"][0]
        agree = all(
            k in ref["readings"] and _comparable(ref["readings"][k], k) == _comparable(r, k)
            for k, r in info["readings"].items()
            if info["classes"][k] == CLASS_CONDITION
        )
        if not agree:
            continue
        groups.remove(own)
        target["_members"].append(info)
        target["context_run_keys"].append(info["run"]["run_key"])
        target["member_run_keys"].append(info["run"]["run_key"])
        target["member_run_ids"].append(info["run"].get("run_id"))
        target["merged_despite_engine_reading"].append(
            {"kind": exp_issue["code"], "run_key": info["run"]["run_key"], "statement_key": None, "evidence": exp_issue.get("evidence"), "rule_id": exp_issue.get("rule_id")}
        )
        target["engine_reading_issues"].append(exp_issue)
        target["group_id"] = group_id_for(exp_key, target["member_run_keys"])
        for f in ("multi_run_group", "merged_despite_engine_reading", "export_kept_as_context"):
            if f not in target["flags"]:
                target["flags"].append(f)
        for k, v in list(by_run.items()):
            if v is own:
                by_run[k] = target
    groups.sort(key=lambda g: g["_members"][0]["index"])
    gid_of_run = {m["run"]["run_key"]: g["group_id"] for g in groups for m in g["_members"]}
    by_gid = {g["group_id"]: g for g in groups}

    qn = 0

    def _question(code: str, text: str, run_keys: list[str], **extra) -> dict:
        nonlocal qn
        qn += 1
        return {"question_id": f"rgq-{qn:04d}", "code": code, "text": text, "run_keys": run_keys, **extra}

    for g in groups:
        m0 = g["_members"][0]
        run = m0["run"]
        if len(g["_members"]) > 1:
            ctoks = [counter_tokens(m["run"].get("stem") or "", counter_positions=cpos_of(m["run"]), known_counters=_known_counters(m["run"])) for m in g["_members"] if m["run"]["run_key"] not in g["context_run_keys"]]
            note = ""
            if len({tuple(c) for c in ctoks}) > 1:
                note += " Their file names differ only in the numbers " + " / ".join("_".join(c) or "(none)" for c in ctoks) + ", read as run counters."
            if g["merged_despite_engine_reading"]:
                kinds = sorted({d["kind"] for d in g["merged_despite_engine_reading"]})
                note += " They were grouped even though " + "; and ".join(PLAIN_MISREADING[k] for k in kinds) + " — check that this is all that differs."
            g["questions"].append(
                _question(
                    "confirm_repeats_merge",
                    f"These {len(g['_members'])} runs agree on every condition and differ only in bookkeeping. "
                    "They look like repeats of the same measurement — merge them into one record?" + note,
                    g["member_run_keys"],
                    differing_bookkeeping=[
                        {
                            "run_key": m["run"]["run_key"],
                            "stem": m["run"].get("stem"),
                            "legacy_run_or_file_number": m["books"].get("legacy_run_or_file_number") or [],
                            "repeat_marker": m["books"].get("repeat_marker") or [],
                            "counter_tokens": counter_tokens(m["run"].get("stem") or "", counter_positions=cpos_of(m["run"]), known_counters=_known_counters(m["run"])),
                        }
                        for m in g["_members"]
                    ],
                )
            )
        if "conflicting_condition" in m0["blockers"]:
            for key in m0["hard"]:
                g["split_reasons"].append({"code": "conflicting_condition", "condition": key, "readings": m0["readings"][key].get("readings")})
            g["questions"].append(
                _question(
                    "resolve_conflicting_condition",
                    f"The sources disagree about {', '.join(m0['hard'])} for run {run.get('run_id')}. Which reading is right? Until then this run is its own group.",
                    [run["run_key"]],
                    conditions=m0["hard"],
                )
            )
        if "sample_identity_not_stated" in m0["blockers"]:
            g["split_reasons"].append({"code": "sample_identity_not_stated"})
            g["questions"].append(
                _question(
                    "state_sample_identity",
                    f"No source states which sample run {run.get('run_id')} measured, so it cannot be grouped automatically. Which sample is it?",
                    [run["run_key"]],
                )
            )
        if "no_scans" in m0["blockers"]:
            g["split_reasons"].append({"code": "no_scans"})
        if "blocked_by_engine_reading" in m0["blockers"]:
            g["split_reasons"].append({"code": "blocked_by_engine_reading", "issues": [i["code"] for i in m0["issues"]]})
        for key in m0["soft"]:
            g["split_reasons"].append({"code": "conflicting_unknown_key", "condition": key})

    # Condition differences between auto-eligible groups of the same sample and role.
    def _sample_sig(g: Mapping) -> str:
        r = g["_members"][0]["readings"]
        return _canon({k: _comparable(r.get(k)) for k in SAMPLE_KEYS})

    by_sample: dict[tuple, list[dict]] = {}
    for g in groups:
        if not g["_members"][0]["blockers"]:
            by_sample.setdefault((g["role"], _sample_sig(g)), []).append(g)
    for peers in by_sample.values():
        for i, g in enumerate(peers):
            ra = g["_members"][0]["readings"]
            classes = {**g["_members"][0]["classes"]}
            for h in peers:
                if h is g:
                    continue
                cls = {**classes, **h["_members"][0]["classes"]}
                diffs = [d for d in _diff(ra, h["_members"][0]["readings"], cls) if d["key_class"] == CLASS_CONDITION]
                if not diffs:
                    continue
                if len(g["split_reasons"]) < max_split_reasons:
                    g["split_reasons"].append({"code": "conditions_differ", "other_group_id": h["group_id"], "differences": diffs})
                else:
                    g["_dropped"] = g.get("_dropped", 0) + 1
                if all(d["kind"] == "unknown_vs_known" for d in diffs) and peers.index(h) > i:
                    keys = [d["condition"] for d in diffs]
                    q = _question(
                        "unknown_vs_known_condition",
                        f"Groups {g['group_id']} and {h['group_id']} agree on everything stated, but {', '.join(keys)} is stated for one and not the other. Same condition (merge) or not?",
                        g["member_run_keys"] + h["member_run_keys"],
                        conditions=keys,
                        group_ids=[g["group_id"], h["group_id"]],
                    )
                    g["questions"].append(q)
                    h["questions"].append(q)
        for g in peers:
            if g.get("_dropped"):
                g["split_reasons"].append({"code": "split_reasons_truncated", "limit": max_split_reasons, "omitted": g.pop("_dropped")})

    # Merge candidates: same role + equal CONDITION readings, more than one proposed group.
    merge_candidates: list[dict] = []
    classes_all: dict[str, dict] = {}
    pools: dict[tuple, list[dict]] = {}
    for info in infos:
        if info["candidate_eligible"]:
            pools.setdefault((info["role"], info["cond_sig_loose"]), []).append(info)  # names may differ: the reasons say how
    seen_sets = set()

    def _add_candidate(member_infos: list[dict], extra_reasons: list[dict] | None = None):
        gids = sorted({gid_of_run[m["run"]["run_key"]] for m in member_infos}, key=lambda x: [g["group_id"] for g in groups].index(x))
        if len(gids) < 2 or tuple(gids) in seen_sets:
            return
        seen_sets.add(tuple(gids))
        reasons: list[dict] = list(extra_reasons or [])
        unk_keys = sorted({k for m in member_infos for k, c in m["classes"].items() if c == CLASS_UNKNOWN})
        stems_by_group = {}
        for m in member_infos:
            stems_by_group.setdefault(gid_of_run[m["run"]["run_key"]], m["name_key"])
        if len(set(stems_by_group.values())) > 1:
            reasons.append(
                {
                    "code": "numeric_name_token_differs",
                    "values_by_group": stems_by_group,
                    "why_unknown": "the names differ in a number that is not in a counter position (it may be a sample, electrode or potential)",
                }
            )
        for m in member_infos:
            if "condition_check_failed" in m["blockers"]:
                reasons.append({"code": "condition_check_failed", "group_id": gid_of_run[m["run"]["run_key"]]})
        for key in unk_keys:
            vals = {}
            for m in member_infos:
                vals.setdefault(gid_of_run[m["run"]["run_key"]], _shown(m["readings"].get(key)))
            if len({_canon(v) for v in vals.values()}) > 1:
                why = UNKNOWN_KEYS.get(key) or next((i["detail"] for i in beamtime_issues if i.get("statement_key") == key), None) or "a key this build has not classified"
                reasons.append({"code": "unknown_key_differs", "key": key, "values_by_group": vals, "why_unknown": why})
        for m in member_infos:
            for issue in m["blocking"]:
                reasons.append({"code": "blocked_by_engine_reading", "group_id": gid_of_run[m["run"]["run_key"]], "issue": {k: v for k, v in issue.items() if k != "effective_reading"}})
            if "sample_identity_not_stated" in m["blockers"]:
                reasons.append({"code": "sample_identity_not_stated", "group_id": gid_of_run[m["run"]["run_key"]]})
            for key in m["soft"]:
                reasons.append({"code": "conflicting_unknown_key", "group_id": gid_of_run[m["run"]["run_key"]], "key": key})
        mcid = "mc-" + hashlib.sha256((exp_key + "\n" + "\n".join(gids)).encode()).hexdigest()[:16]
        caution = merge_candidate_caution(by_gid, runs_by_key, gids, data_files, exp_data_file_sources(bundle))
        nq = _question(
            "merge_candidate",
            "".join(f"CAUTION: {c['statement']} " for c in caution)
            + f"{len(gids)} groups agree on every condition this build classifies, and differ only in what it cannot decide "
            f"({', '.join(sorted({r['code'] for r in reasons})) or 'unclassified keys'}). Merge them into one record?",
            [k for gid in gids for k in by_gid[gid]["member_run_keys"]],
            merge_candidate_id=mcid,
            group_ids=gids,
        )
        mc = {"merge_candidate_id": mcid, "experiment_key": exp_key, "group_ids": gids, "status": "proposed", "reasons": reasons,
              "reason_code": merge_reason_code(reasons), "reason_codes": sorted({r["code"] for r in reasons}), "caution": caution,
              "question": nq, "rule_id": GROUPING_RULE_ID}
        merge_candidates.append(mc)
        for gid in gids:
            by_gid[gid]["merge_candidate_ids"].append(mcid)
            by_gid[gid]["questions"].append(nq)

    runs_by_key = {r["run_key"]: r for r in runs}
    for pool in pools.values():
        if all("sample_identity_not_stated" in m["blockers"] for m in pool):
            # NOTHING READ says which of these runs measured what: one candidate per shared base name (the `.exp`
            # DATA_FILE, or the name without its trailing number), never one for every such run of the beamtime
            # (measured on a real beamtime: one candidate lumped 29 unrelated groups, elemental S to electrochemistry)
            by_base: dict[str, list[dict]] = {}
            for m in pool:
                by_base.setdefault(m["base_name"], []).append(m)
            for members in by_base.values():
                _add_candidate(members)
        else:
            _add_candidate(pool)
    run_info = {i["run"]["run_key"]: i for i in infos}
    for info in infos:
        for issue in info["issues"]:
            if issue["code"] == "exported_file_read_as_acquisition" and issue.get("related_run_key") in run_info:
                _add_candidate([info, run_info[issue["related_run_key"]]], [{"code": "exported_file_read_as_acquisition", "group_id": gid_of_run[info["run"]["run_key"]]}])

    # ONE experiment-scope question when name numbers in a non-counter position block merges.
    experiment_questions = []
    pos_count: dict[int, int] = {}
    for mc in merge_candidates:
        for r in mc["reasons"]:
            if r["code"] == "numeric_name_token_differs":
                stems = [by_gid[g]["_members"][0]["run"].get("stem") or "" for g in mc["group_ids"]]
                for pos in _differing_number_positions(stems, counter_positions=cpos, last_exempt=last_exempt):
                    pos_count[pos] = pos_count.get(pos, 0) + 1
    # UP FRONT: names that differ only in their LAST token, a number, held in different groups (a BL4-3 style
    # beamtime, `<name>_015`, `<name>_016`): whether that token counts acquisitions is asked before any merge, not
    # first inside a merge refusal. Not when `last` (or every such position) is already declared a counter, nor
    # when the question above already asks every position those last tokens sit at.
    families = _last_token_families(infos, gid_of_run) if LAST_POSITION not in cpos else {}
    # c16-r M5: a position a scientist already ruled on (a counter, or not one) is not asked again: only the
    # families whose last token sits at a position still open count, so an answered bundle stays answered
    from .bundle import not_counter_positions

    ruled = set(cpos) | set(not_counter_positions(bundle))
    families = {head: f for head, f in families.items() if len(head) + 1 not in ruled}
    last_positions = sorted({len(head) + 1 for head in families})
    if families and not set(last_positions) <= set(pos_count):
        pos_count[LAST_POSITION] = len(families)
    q = deduced_counter_question(counter_question(pos_count, counter_decision), counter_decision, _context or bundle,
                                 groups)
    if q:
        experiment_questions.append(q)

    for g in groups:
        g.pop("_members", None)
    key_classes = {
        "condition": dict(CONDITION_KEYS),
        "bookkeeping": dict(BOOKKEEPING_KEYS),
        "unknown": dict(UNKNOWN_KEYS),
        "unknown_rule": "every statement key in none of the three lists is unknown",
        "beamtime_overrides": overrides,
    }
    return {
        "record_groups": groups,
        "merge_candidates": merge_candidates,
        "engine_reading_issues": {"per_run": eng["per_run"], "beamtime": beamtime_issues},
        "key_classes": key_classes,
        "experiment_questions": experiment_questions,
        "counter_positions_decision": counter_decision,
        "merges_prevented_by_name_tokens": merges_prevented_by_name_tokens,
        # only under a `last` answer (an undecided proposal is unchanged): the names it does not apply to
        **({"last_counter_exempt": sorted(last_exempt)} if LAST_POSITION in cpos else {}),
    }


def counter_positions_decision(bundle: Mapping) -> dict | None:
    """The scientist's latest experiment-scope ``set_counter_positions`` answer, or None.

    Positions are read ONLY through :func:`local_import.mutations.counter_positions` (the
    records agent's reader of ``scientist_decisions``); the matching entry supplies just its
    ``decision_id`` and decider for provenance. Positions are 1-based file-name token
    positions, or :data:`LAST_POSITION` (the last token); anything else is ignored."""
    from .mutations import counter_positions

    pos = counter_positions(bundle)
    if not pos or not all(isinstance(x, int) and not isinstance(x, bool) and (x > 0 or x == LAST_POSITION) for x in pos):
        return None
    entry: Mapping = {}
    for d in bundle.get("scientist_decisions") or ():
        if isinstance(d, Mapping) and d.get("decision") == "set_counter_positions" and list(d.get("positions") or []) == list(pos):
            entry = d
    by = entry.get("decided_by")
    name = by.get("name") if isinstance(by, Mapping) else by
    if not str(name or "").strip():
        return None  # a decision without a named decider is ignored
    return {
        "positions": sorted(set(pos)),
        "decided_by": name,
        "decision_id": entry.get("decision_id"),
    }


# --- slice 5f (DEC-105): the file-name counter DEDUCED from a file sequence ------------------------------------------
#
# THE FINDING (a fresh session on a real 94-run beamtime): the counter question alone held every group back and blocked
# every fill bound to a run by its name, while the logbook's "File Number" column listed the same numbers in order. A
# leading number that is a plain file sequence is a FACT the files show, not a judgement: it is deduced (yellow, shown in
# the review, any scientist answer to the counter question replaces it), never when a source says otherwise.

#: The rule that deduces a file-name position is a file sequence counter.
COUNTER_DEDUCTION_RULE_ID = "isaac.group.counter_from_sequence.v1"
COUNTER_DEDUCTION_RULE = (
    f"{COUNTER_DEDUCTION_RULE_ID}: a file-name token position (the leading one, or one a stated finding names) is a "
    "file sequence counter (yellow: worked out, not yet "
    "confirmed by the scientist) when ALL hold: no scientist answered the counter question (set_counter_positions, "
    "set_not_counter_positions or defer); the token at that position is a zero-padded whole number of one width in EVERY "
    "run name it judges (every sample run; a run with no number there is set aside only when it is no sample "
    "measurement, by its role or a standard/transmission/alignment word of its name, or its name has no digit-led "
    "token; a standard's own numbering is judged apart); its value is unique per run file, a repeat allowed where the name also carries a repeat marker "
    "(again, repeat, rep2, redo) or where two names differ once the number is masked (a number used twice by "
    "mistake for two conditions, at most one number in twenty numbers: said, and those groups are asked); where the runs' own headers give acquisition start times, no later scan carries a "
    "smaller number; and either the logbook or readme states the numbers as file numbers (a File Number column whose "
    "rows equal the names' numbers, or a checked stated reading of `grouping.counter_positions`), or every run has a "
    "start time, the order holds over every run and the numbers run without a gap. Never when two runs whose names differ only there are named as "
    "different samples by the logbook (a sample section, or a reading of the sample's name or id)."
)
#: The findings field the skill's reading pass writes for a logbook/readme that states the numbers as file numbers.
COUNTER_FINDING_PATH = "grouping.counter_positions"
_FILE_NUMBER_COLUMN = re.compile(r"file\s*(number|no\b|no\.|num|#)", re.IGNORECASE)
_START_PATH = "timestamps.acquired_start_utc"
_TABLE_LOCATOR = re.compile(r"\btable (\d+)\b")
_SAMPLE_NAME_PATHS = frozenset({"sample.sample_id", "sample.material.name"})


def counter_answered(bundle: Mapping) -> bool:
    """Whether any scientist answered the counter question (a position decision or a ``defer`` of it, named decider)."""
    from .bundle import NOT_COUNTER_DECISION, decider_name_problem

    for d in bundle.get("scientist_decisions") or ():
        if not (isinstance(d, Mapping) and d.get("target") == {"kind": "experiment", "id": "experiment"}):
            continue
        if decider_name_problem((d.get("decided_by") or {}).get("name")) is not None:
            continue
        if d.get("decision") in ("set_counter_positions", NOT_COUNTER_DECISION):
            return True
        if d.get("decision") == "defer":
            from .mutations import is_clock_zone_deferral

            if not is_clock_zone_deferral(d):
                return True
    return False


def _finding_positions(i: Mapping) -> list[int]:
    v = i.get("proposed_value")
    vals = v if isinstance(v, list) else [v]
    out = []
    for x in vals:
        if isinstance(x, bool):
            continue
        if isinstance(x, int) and x > 0:
            out.append(x)
        elif isinstance(x, str) and x.strip().isdigit() and int(x) > 0:
            out.append(int(x))
    return out


def counter_findings(bundle: Mapping) -> list[Mapping]:
    """The reading pass's findings on :data:`COUNTER_FINDING_PATH` (``ai_interpretations`` with that ``field_path``)."""
    return [i for i in bundle.get("ai_interpretations") or ()
            if isinstance(i, Mapping) and i.get("field_path") == COUNTER_FINDING_PATH]


def _start_times(bundle: Mapping) -> dict[str, str]:
    """``run_id -> start instant`` from the run's own file headers (a parser's UTC start reading), where it has exactly
    one; a run with none, or with two that differ, has no time here."""
    from datetime import datetime

    seen: dict[str, set] = {}
    for c in bundle.get("candidates") or ():
        if c.get("target_field_path") != _START_PATH or c.get("value") is None or c.get("run_id") is None:
            continue
        if not any(e.get("method") == "deterministic_parser" for e in c.get("evidence") or ()):
            continue
        try:
            t = datetime.fromisoformat(str(c["value"]).replace("Z", "+00:00"))
        except ValueError:
            continue
        if t.tzinfo is None:
            continue
        seen.setdefault(c["run_id"], set()).add(t)
    return {rid: next(iter(ts)) for rid, ts in seen.items() if len(ts) == 1}


def _logbook_samples(bundle: Mapping) -> dict[str, set]:
    """``run_id -> {what the logbook calls its sample}``: a logbook sample section that lists the run's file number, and
    every reading (a parser's or Claude's) of the sample's name or id whose source is not one of the run's own files."""
    from .bundle import _logbook_rule_ids

    runs = {r.get("run_id"): r for r in bundle.get("runs") or ()}
    own = {rid: {x for x in [r.get("acquisition_source_id"), *(sc.get("source_id") for sc in r.get("scans") or ())] if x}
           for rid, r in runs.items()}
    lexicon = _logbook_rule_ids()
    out: dict[str, set] = {}
    for c in bundle.get("candidates") or ():
        rid = c.get("run_id")
        if rid not in runs:
            continue
        legacy = runs[rid].get("legacy_number")
        for e in c.get("evidence") or ():
            for n in e.get("normalization") or ():
                to = n.get("to") if isinstance(n, Mapping) else None
                if isinstance(to, Mapping) and n.get("rule_id") in lexicon and to.get("section") and legacy in (
                        to.get("file_numbers") or ()):
                    out.setdefault(rid, set()).add(("section", str(to["section"]).strip().casefold()))
            if (c.get("target_field_path") in _SAMPLE_NAME_PATHS and c.get("value") is not None
                    and e.get("source_id") and e.get("source_id") not in own.get(rid, ())
                    and not str(e.get("locator") or "").strip().casefold().startswith("filename")):
                out.setdefault(rid, set()).add((c["target_field_path"], str(c["value"]).strip().casefold()))
    where = {("candidate", str(c.get("candidate_id"))): c for c in bundle.get("candidates") or ()}
    where.update({("missing_value", str(m.get("value_id"))): m for m in bundle.get("missing_values") or ()})
    for i in bundle.get("ai_interpretations") or ():
        t = i.get("target") if isinstance(i, Mapping) else None
        obj = where.get((str((t or {}).get("kind")), str((t or {}).get("id")))) if isinstance(t, Mapping) else None
        if not obj or obj.get("target_field_path") not in _SAMPLE_NAME_PATHS or obj.get("run_id") not in runs:
            continue
        cited = str(i.get("excerpt_locator") or "").strip().casefold()
        if (i.get("proposed_value") is not None and i.get("strength") != "contradicts_locator"
                and not cited.startswith("filename")):
            out.setdefault(obj["run_id"], set()).add((obj["target_field_path"], str(i["proposed_value"]).strip().casefold()))
    return out


#: Name words that mark a run as no sample measurement for the counter rule's set-aside (a standard, a pellet measured
#: in transmission, a foil, an alignment), beside the grouping's own role (:func:`run_role`).
_NOT_SAMPLE_WORDS = ("align", "transmission", "pellet", "std", "standard", "foil", "calib", "reference")


def _not_sample_run(run: Mapping, role: str) -> str | None:
    """Why ``run`` is no sample measurement here (its role, or a word of its name), else ``None``."""
    if role != ROLE_SAMPLE:
        return f"a {role} run"
    words = [t.casefold() for t in _stem_tokens(run.get("stem") or "")]
    hit = next((w for w in words for k in _NOT_SAMPLE_WORDS if k in w), None)
    if hit is None and len(words) == 1 and words[0] == "ref":
        hit = "ref"
    return f"named as a standard or alignment ('{hit}')" if hit else None


def _check_counter_position(bundle: Mapping, p: int, times: Mapping[str, Any], samples: Mapping[str, set],
                            stated: Sequence[Mapping]) -> tuple[dict | None, str]:
    """``(deduction, "")`` when :data:`COUNTER_DEDUCTION_RULE` holds for 1-based position ``p``, else ``(None, why not)``.

    THE RUNS JUDGED (the coordinator's real-beamtime check, 28 Nov 2026: 90 sample runs ``03_01_<label>_…`` beside an
    ``alignment`` run and transmission pellet standards, some with no leading number): the runs whose names HAVE a whole
    number at ``p``. A run without one is SET ASIDE only when it is no sample measurement (its role, or its name marks a
    standard, a transmission pellet, a foil or an alignment) or its name has no token that starts with a digit; a
    sample run with a digit-led name and no number there refuses the rule. When the runs judged fail only because of
    non-sample runs among them (a standard's own numbering), they are judged once more over the sample runs alone and
    the others are set aside. The deduction says how many runs it covers and which it set aside, and why."""
    runs = [r for r in bundle.get("runs") or () if isinstance(r, Mapping)]
    sources = {s.get("source_id"): s for s in bundle.get("sources") or () if isinstance(s, Mapping)}
    role = {r["run_id"]: run_role(r, sources)[0] for r in runs}
    toks = {r["run_id"]: _stem_tokens(r.get("stem") or "") for r in runs}

    def has(r):
        t = toks[r["run_id"]]
        return len(t) >= p and t[p - 1].isdigit()

    aside: list[dict] = []
    for r in runs:
        if has(r):
            continue
        why = _not_sample_run(r, role[r["run_id"]])
        if why is None and any(t[:1].isdigit() for t in toks[r["run_id"]]):
            return None, (f"not every run name has a whole number at position {p}: the sample run {r.get('stem')!r} "
                          "has none")
        aside.append({"stem": r.get("stem"), "why": (why or "its name has no number") + f", no number at position {p}"})
    judged = [r for r in runs if has(r)]
    block, why = _judge_counter_position(bundle, judged, p, times, samples, stated)
    others = [r for r in judged if _not_sample_run(r, role[r["run_id"]])]
    if block is None and others:
        sample_runs = [r for r in judged if not _not_sample_run(r, role[r["run_id"]])]
        block, why2 = _judge_counter_position(bundle, sample_runs, p, times, samples, stated)
        if block is None:
            return None, why
        aside += [{"stem": r.get("stem"), "why": f"{_not_sample_run(r, role[r['run_id']])}, judged apart from the "
                                                  f"sample runs' numbering"} for r in others]
    if block is None:
        return None, why
    block["runs_covered"] = block["runs"]
    block["runs_set_aside"] = aside
    if aside:
        shown = "; ".join(f"{a['stem']} ({a['why']})" for a in aside[:5]) + (f"; and {len(aside) - 5} more"
                                                                            if len(aside) > 5 else "")
        block["statement"] = block["statement"].replace(
            " Tell me if", f" It covers {block['runs']} of {len(runs)} runs; I set aside {len(aside)}: {shown}. Tell me if")
    else:
        block["statement"] = block["statement"].replace(" Tell me if", f" It covers all {len(runs)} runs. Tell me if")
    return block, ""


def _judge_counter_position(bundle: Mapping, runs: Sequence[Mapping], p: int, times: Mapping[str, Any],
                            samples: Mapping[str, set], stated: Sequence[Mapping]) -> tuple[dict | None, str]:
    """:data:`COUNTER_DEDUCTION_RULE` over ``runs`` (each with a whole number at ``p``)."""
    runs = list(runs)
    if len(runs) < 2:
        return None, f"fewer than two runs have a whole number at position {p}"
    toks = {r["run_id"]: _stem_tokens(r.get("stem") or "") for r in runs}
    at = {rid: (t[p - 1] if len(t) >= p else None) for rid, t in toks.items()}
    if any(v is None or not v.isdigit() for v in at.values()):
        return None, f"not every run name has a whole number at position {p}"
    widths = {len(v) for v in at.values()}
    if len(widths) != 1 or min(widths) < 2 or not any(v.startswith("0") for v in at.values()):
        return None, f"the number at position {p} is not zero-padded to one width in every run name"
    value = {rid: int(v) for rid, v in at.items()}
    by_value: dict[int, list[str]] = {}
    for rid, v in value.items():
        by_value.setdefault(v, []).append(rid)
    # a number two files share is a WRONG merge only when their names are the same once the number is masked (the
    # counter reading would make them one group); a number used twice by mistake for two DIFFERENT conditions
    # (…after1400… / …after1500…) stays two groups under it: said, and those groups are asked, never a refusal
    duplicates = []

    stem_by = {r["run_id"]: str(r.get("stem") or "") for r in runs}

    def masked(rid):
        # as grouping compares names under the counter reading (one unit spelling, spot and repeat tokens left out)
        return name_stem_key(stem_by[rid], counter_positions=[p])

    shared_by_repeat = 0
    for v, rids in by_value.items():
        plain = [rid for rid in rids if not any(_REPEAT_TOKEN.match(t) for t in toks[rid])]
        marked = [rid for rid in rids if rid not in plain]
        if marked and len(rids) > 1:
            # C2 (review of 5f): a repeat that SHARES its number with the original (01_…, 01_…_again) is evidence AGAINST
            # a per-file counter: counted as a shared number, and time order alone never deduces beside it
            shared_by_repeat += 1
            if len(rids) > 2:
                return None, (f"the number {v:0{min(widths)}d} at position {p} names {len(rids)} run files")
            stem_of = {r["run_id"]: r.get("stem") for r in runs}
            duplicates.append({"number": f"{v:0{min(widths)}d}", "run_ids": sorted(rids), "kind": "repeat_shares_number",
                               "stems": [stem_of[rid] for rid in sorted(rids)]})
            continue
        if len(plain) > 1:
            names = [masked(rid) for rid in plain]
            if len(set(names)) < len(names):
                return None, (f"the number {v:0{min(widths)}d} at position {p} names {len(plain)} run files with no "
                              "repeat marker whose names are otherwise the same")
            if len(plain) > 2:
                return None, (f"the number {v:0{min(widths)}d} at position {p} names {len(plain)} run files with no "
                              "repeat marker")
            stem_of = {r["run_id"]: r.get("stem") for r in runs}
            duplicates.append({"number": f"{v:0{min(widths)}d}", "run_ids": sorted(plain),
                               "stems": [stem_of[rid] for rid in sorted(plain)]})
    # a number used twice BY MISTAKE is rare (one in a real 90-file beamtime); numbers shared as a pattern (01_01_…,
    # 01_02_…, 02_01_…: the leading number names the electrode) are no file sequence
    if len(duplicates) > len(by_value) // 20:
        return None, (f"{len(duplicates)} number(s) at position {p} are each used for two run files: shared numbers "
                      "are a pattern here, not a file sequence")
    timed = sorted((value[rid], times[rid]) for rid in value if rid in times)
    latest_before = None
    i = 0
    while i < len(timed):
        j = i
        while j < len(timed) and timed[j][0] == timed[i][0]:
            j += 1
        if latest_before is not None and min(t for _, t in timed[i:j]) < latest_before:
            return None, f"a scan started later carries a smaller number at position {p} (the numbers are not in time order)"
        latest_before = max([t for _, t in timed[i:j]] + ([latest_before] if latest_before is not None else []))
        i = j
    # never when the logbook names two runs that differ only there as different samples
    keys: dict[str, list[str]] = {}
    for r in runs:
        # I4 (review of 5f): compared as grouping compares names (spot and repeat tokens out, one unit spelling)
        keys.setdefault(masked(r["run_id"]), []).append(r["run_id"])
    from .reading_tie import label_key

    def _shared_labels(x: str, y: str) -> set[str]:
        # the labels BOTH names write, never the token at the counter position (that is what tells them apart)
        tx = {label_key(t) for k, t in enumerate(toks[x]) if k != p - 1}
        ty = {label_key(t) for k, t in enumerate(toks[y]) if k != p - 1}
        return (tx & ty) - {""}

    def _without_shared(vals: set, shared: set) -> set:
        # a value that is only the two names' shared label (a bare-label reading `<L>`) is dropped, and only when the
        # run has another value of the same kind: a lone label still names its sample
        own = {v for v in vals if label_key(v) in shared}
        return (vals - own) or vals

    for rids in keys.values():
        named = [rid for rid in rids if samples.get(rid)]
        # two runs are named as DIFFERENT samples only when, for some kind, both have values and the sets share none
        # (a subset is no contradiction: the third fresh session, {material, label, id} beside {material})
        for a_i in range(len(named)):
            for b_i in range(a_i + 1, len(named)):
                x, y = named[a_i], named[b_i]
                a, b = samples[x], samples[y]
                shared = _shared_labels(x, y)
                for kind in {k for k, _ in a} & {k for k, _ in b}:
                    va = _without_shared({v for k, v in a if k == kind}, shared)
                    vb = _without_shared({v for k, v in b if k == kind}, shared)
                    if va and vb and not (va & vb):
                        return None, (f"the logbook names runs whose file names differ only at position {p} as "
                                      "different samples")
    basis, witness = None, None
    if p == 1:
        rows = [(r["run_id"], n) for r in runs for n in r.get("note_rows") or ()
                if isinstance(n, Mapping) and _FILE_NUMBER_COLUMN.search(str(n.get("locator") or ""))]
        agree = [(rid, n) for rid, n in rows if str(n.get("value") or "").strip().isdigit()
                 and int(str(n["value"]).strip()) == value[rid]]
        if len({rid for rid, _ in agree}) >= 2 and len(agree) == len(rows):
            basis = "file_number_column"
            n0 = agree[0][1]
            witness = {"source_id": n0.get("source_id"), "locator": n0.get("locator"), "runs_listed": len({r for r, _ in agree})}
    if basis is None:
        hit = next((i for i in stated if p in _finding_positions(i)), None)
        if hit is not None:
            basis = "stated_reading"
            witness = {"interpretation_id": hit.get("interpretation_id"), "source_path": hit.get("source_path"),
                       "excerpt_locator": hit.get("excerpt_locator"), "quote": hit.get("quote")}
    # time order ALONE is a file sequence only when the numbers also run without a gap (02, 03, 04 …): two electrodes
    # numbered 02 and 05, each measured once in order, rise with time too (measured on a real beamtime: they merged)
    consecutive = max(by_value) - min(by_value) + 1 == len(by_value)
    if basis is None and len(timed) == len(runs) and consecutive and not shared_by_repeat:
        basis = "acquisition_order"
        witness = {"runs_timed": len(timed)}
    if basis is None:
        return None, (f"no logbook or readme states the numbers at position {p} as file numbers, and "
                      + ("not every run has a start time to check the order against" if len(timed) != len(runs) else
                         "a repeat shares its number with the original, so the start times alone do not show a file "
                         "sequence" if shared_by_repeat else
                         "the numbers leave gaps, so their rising with the start times alone does not show a file "
                         "sequence"))
    example = sorted(runs, key=lambda r: value[r["run_id"]])[:2]
    because = {
        "file_number_column": "the logbook's File Number column lists the same numbers",
        "stated_reading": "the logbook states them as file numbers",
        "acquisition_order": "they rise with the scans' own start times in every run",
    }[basis]
    dup_said = "".join(f" File number {d['number']} is used for {len(d['run_ids'])} different runs ("
                       + ", ".join(map(str, d["stems"][:3])) + "): their groups stay apart and are asked."
                       for d in duplicates[:5])
    return {"rule_id": COUNTER_DEDUCTION_RULE_ID, "positions": [p], "basis": basis, "witness": witness,
            "colour": "yellow", "runs": len(runs), "duplicate_numbers": duplicates,
            "examples": [r.get("stem") for r in example],
            "statement": (f"I read the {position_words(p)} number of the file names as a file sequence counter because it is "
                          f"zero-padded in every name, one per file" + (" (but for the numbers said below)" if duplicates
                                                                        else "")
                          + f", never out of time order, and {because}.{dup_said} Tell me "
                          "if it is part of the sample name instead.")}, ""


def file_number_tables(bundle: Mapping) -> dict[str, set[str]]:
    """``run_id -> {"<source>:<table>"}``: the logbook File Number tables that list the run (I3, review of 5f: a run
    listed in one table belongs to that table's sample)."""
    out: dict[str, set[str]] = {}
    for r in bundle.get("runs") or ():
        for n in r.get("note_rows") or ():
            loc = str(n.get("locator") or "") if isinstance(n, Mapping) else ""
            m = _TABLE_LOCATOR.search(loc)
            if m and _FILE_NUMBER_COLUMN.search(loc):
                out.setdefault(r.get("run_id"), set()).add(f"{n.get('source_id')}:{m.group(1)}")
    return out


def deduction_joined_groups(bundle: Mapping, deduction: Mapping | None = None) -> dict[str, dict]:
    """C1/I3/I5 (review of 5f): ``group_id -> {"stems", "confirmed_by": "repeat_marker" | "file_number_table" | None,
    "why"}`` for every live record group whose runs the counter deduction JOINED (members whose names differ at the
    deduced position). A join is shown to be repeats of one measurement when every later member carries a repeat marker,
    or when the logbook's File Number column lists every joined run in ONE table (one sample's section); two tables,
    or a run the column does not list, show nothing, and such a group waits on the counter question."""
    from .bundle import LIVE_GROUP_STATUSES

    d = deduction if deduction is not None else deduction_in_use(bundle)
    if not d:
        return {}
    pos = [p for p in d.get("positions") or () if isinstance(p, int) and p > 0]
    runs = {r.get("run_key"): r for r in bundle.get("runs") or ()}
    tables = file_number_tables(bundle) if d.get("basis") == "file_number_column" else {}
    out: dict[str, dict] = {}
    for g in bundle.get("record_groups") or ():
        if g.get("status") not in LIVE_GROUP_STATUSES:
            continue
        members = [runs[k] for k in g.get("member_run_keys") or () if k in runs]
        toks = {m.get("run_id"): _stem_tokens(m.get("stem") or "") for m in members}
        if not any(len({t[p - 1] for t in toks.values() if len(t) >= p}) > 1 for p in pos):
            continue
        first = min(members, key=lambda m: tuple(int(t[p - 1]) if len(t) >= p and t[p - 1].isdigit() else 10 ** 9
                                                    for p in pos for t in [toks[m.get("run_id")]]))
        later = [m for m in members if m is not first]
        listed = [tables.get(m.get("run_id")) for m in members]
        one_table = bool(tables) and all(listed) and len(set().union(*listed)) == 1
        two_tables = len(set().union(*[x for x in listed if x])) > 1 if any(listed) else False
        marked = all(any(_REPEAT_TOKEN.match(t) for t in toks[m.get("run_id")]) for m in later)
        by = None if two_tables else "repeat_marker" if marked else "file_number_table" if one_table else None
        out[g["group_id"]] = {
            "stems": [m.get("stem") for m in members],
            "confirmed_by": by,
            "why": ("the logbook lists them in different File Number tables (different samples)" if two_tables else
                    "every later run carries a repeat marker" if by == "repeat_marker" else
                    "the logbook lists every one of them in one File Number table" if by else
                    "nothing shows they are repeats of one measurement (no repeat marker, and the logbook's File Number "
                    "column does not list them in one table)")}
    return out


def counter_deduction_check(bundle: Mapping) -> dict:
    """``{"deduced": block or None, "refused": {position: why not}}`` for :data:`COUNTER_DEDUCTION_RULE`. Pure. The
    positions checked: the leading one, and every position a stated finding of :data:`COUNTER_FINDING_PATH` names. An answered counter question deduces nothing."""
    if counter_answered(bundle):
        return {"deduced": None, "refused": {}, "answered": True}
    from .bundle import reading_quote_problem

    source_of = {s.get("source_id"): s for s in bundle.get("sources") or () if isinstance(s, Mapping)}
    stated = [i for i in counter_findings(bundle) if i.get("strength") == "stated"
              and reading_quote_problem(i, source_of) is None]
    # the LEADING position, or one a stated finding NAMES: never another position only because the counter question
    # asks it (a second number rising with time may be an electrode measured once each, in order)
    asked = {1}
    for i in stated:
        asked |= set(_finding_positions(i))
    times, samples = _start_times(bundle), _logbook_samples(bundle)
    deduced, refused = None, {}
    for p in sorted(asked):
        block, why = _check_counter_position(bundle, p, times, samples, stated)
        if block is None:
            refused[p] = why
        elif deduced is None:
            deduced = block
        else:
            deduced["positions"].append(p)
    return {"deduced": deduced, "refused": refused, "answered": False}


def deduction_in_use(bundle: Mapping) -> dict | None:
    """The deduction when it holds AND the grouping step stored it on its counter question (it joins two names), else
    None: what naming_check calls ``deduced`` and what holds the groups of a number used twice."""
    d = counter_deduction(bundle)
    if d is None:
        return None
    for gq in bundle.get("grouping_questions") or ():
        if isinstance(gq, Mapping) and gq.get("kind") == "naming_counter_positions" and gq.get("deduced") \
                and set(d["positions"]) & set(gq.get("positions") or ()):
            return d
    return None


def counter_deduction(bundle: Mapping) -> dict | None:
    """The :data:`COUNTER_DEDUCTION_RULE` block when it holds (no scientist answered the counter question), else None."""
    return counter_deduction_check(bundle)["deduced"]


def deduction_joins(bundle: Mapping, groups: Sequence[Mapping], positions: Iterable[int]) -> bool:
    """Whether the deduced counter positions JOINED runs: a proposed group holding two runs whose names differ there."""
    stem = {r.get("run_key"): _stem_tokens(r.get("stem") or "") for r in bundle.get("runs") or ()}
    pos = [p for p in positions if isinstance(p, int) and p > 0]
    for g in groups:
        toks = [stem.get(k) or [] for k in g.get("member_run_keys") or ()]
        for p in pos:
            if len({t[p - 1] for t in toks if len(t) >= p}) > 1:
                return True
    return False


def deduced_counter_question(q: dict | None, in_force: Mapping | None, bundle: Mapping | None = None,
                             groups: Sequence[Mapping] | None = None) -> dict | None:
    """The counter question with the deduction kept on it (``deduced``, ``deduced_positions``), so it stays listed — as
    information, with its reason — and a scientist can still answer it (any answer replaces the deduction). With no
    open position left, it names the deduced positions (``candidates_resolved_by_position`` 0: an answer joins nothing
    new). ``q`` unchanged when no deduction is in force."""
    d = (in_force or {}).get("deduction") if isinstance(in_force, Mapping) else None
    if not d:
        return q
    dpos = sorted(d["positions"])
    if bundle is not None and groups is not None and not deduction_joins(bundle, groups, dpos):
        return q  # the deduction joined no runs: there was nothing to ask, and nothing is listed
    if q is None:
        q = counter_question({p: 0 for p in dpos}, None)
    else:
        q = {**q, "positions": sorted(set(q["positions"]) | set(dpos), key=lambda p: (p == LAST_POSITION, p))}
        q["candidates_resolved_by_position"] = {**{str(p): 0 for p in dpos}, **q["candidates_resolved_by_position"]}
    q["deduced"] = {k: d[k] for k in ("rule_id", "positions", "basis", "witness", "statement", "colour")}
    q["deduced_positions"] = dpos
    return q


def counter_positions_in_force(bundle: Mapping) -> dict | None:
    """The scientist's counter answer (:func:`counter_positions_decision`), else the deduction
    (:func:`counter_deduction`) in the same shape, ``decided_by``/``decision_id`` None and ``deduced_by_rule`` set."""
    decision = counter_positions_decision(bundle)
    if decision is not None or counter_answered(bundle):
        return decision
    d = counter_deduction(bundle)
    if d is None:
        return None
    return {"positions": sorted(d["positions"]), "decided_by": None, "decision_id": None,
            "deduced_by_rule": COUNTER_DEDUCTION_RULE_ID, "deduction": d}


def _differing_number_positions(stems: Sequence[str], *, counter_positions: Iterable[int] = (),
                                last_exempt: Container[str] = ()) -> list[int]:
    """1-based token positions where same-length names differ only in all-digit tokens that are
    NOT already counters (the positions a set_counter_positions answer would have to name).

    Names are compared up to their first repeat marker (``again``, ``rep2`` …): a marker and
    what follows it are bookkeeping, and the positions before it are the same in every name.
    Measured on a real beamtime: `<n>_<m>_…` beside `<n+1>_<m>_…_again` got a merge candidate
    but no question, because the marker made the names different lengths."""
    # compared as the grouping key compares them (`000mV` = `0mV`, :func:`_unit_token`): measured
    # on a real beamtime, one set differing only in that spelling was left out of the question
    toks = [[_unit_token(x) for x in _stem_tokens(s)] for s in stems]
    heads = [t[: next((j for j, x in enumerate(t) if _REPEAT_TOKEN.match(x)), len(t))] for t in toks]
    if not toks or len({len(h) for h in heads}) != 1:
        return []
    positions = {int(x) for x in counter_positions}
    out = []
    for i in range(len(heads[0])):
        col = [t[i] for t in toks]
        if len(set(col)) > 1:
            if not all(c.isdigit() for c in col):
                return []
            if not all(_is_counter_token(t, i, set(stem_counter_positions(st, positions, last_exempt)), set()) for st, t in zip(stems, toks)):
                out.append(i + 1)
    return out


def position_words(p: int) -> str:
    """A counter position in words: ``3rd``, or ``last`` for :data:`LAST_POSITION`."""
    if p == LAST_POSITION:
        return "last"
    return f"{p}{'th' if 10 <= p % 100 <= 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(p % 10, 'th')}"


def counter_question(pos_count: Mapping[int, int], counter_decision: Mapping | None) -> dict | None:
    """The ONE experiment-scope question about counter positions (None when nothing to ask), :data:`LAST_POSITION`
    among them when names differ only in their last token (asked on its own, it is worded for that)."""
    if not pos_count:
        return None
    positions = sorted((int(p) for p in pos_count), key=lambda p: (p == LAST_POSITION, p))
    if positions == [LAST_POSITION]:
        return {
            "question_id": "rgq-experiment-counter-positions",
            "id": "rgq-experiment-counter-positions",
            "kind": "naming_counter_positions",
            "code": "set_counter_positions",
            "examples": ["XX_dry_015", "XX_dry_016"],
            "scope": "experiment",
            "target": "experiment",
            "text": "In this beamtime, is the last token of the file names a run counter? (e.g. XX_02_… vs XX_03_…). "
            "Some names are the same but for that last number, and no file states which sample they measured. If it "
            "counts acquisitions, answer `last`: each merge candidate of the runs that share the rest of the name can "
            "then be merged.",
            "positions": positions,
            "candidates_resolved_by_position": {str(LAST_POSITION): int(pos_count[LAST_POSITION])},
            "answer_shape": {"decision": "set_counter_positions", "target": {"kind": "experiment", "id": "experiment"}, "positions": positions, "decided_by": "<name>"},
            "already_decided": counter_decision,
        }
    return {
        "question_id": "rgq-experiment-counter-positions",
        "id": "rgq-experiment-counter-positions",
        "kind": "naming_counter_positions",
        "code": "set_counter_positions",
        "examples": ["XX_02_…", "XX_03_…"],
        "scope": "experiment",
        "target": "experiment",
        # r3a L1: several positions are each asked on their own, never as one "3rd / last" yes or no
        "text": ("In this beamtime, is the " + position_words(positions[0]) + " token of the file names a run counter? "
                 "(e.g. XX_02_… vs XX_03_…). If yes, runs whose names differ only there are proposed as one group."
                 if len(positions) == 1 else
                 "In this beamtime, which of these tokens of the file names are run counters? Each is asked on its own: "
                 + "; ".join(f"the {position_words(p)} token" for p in positions) + " (e.g. XX_02_… vs XX_03_…). Answer "
                 "with every position that is one (e.g. --positions "
                 + ",".join("last" if p == LAST_POSITION else str(p) for p in positions[:2])
                 + " for both, or one of them); runs whose names differ only in a counter are proposed as one group.")
        + ("" if LAST_POSITION in positions else
           " If the counter is always the LAST token, whatever the name's length, answer `last`."),
        "positions": positions,
        "candidates_resolved_by_position": {str(p): int(pos_count[p]) for p in positions},
        "answer_shape": {"decision": "set_counter_positions", "target": {"kind": "experiment", "id": "experiment"}, "positions": positions, "decided_by": "<name>"},
        "already_decided": counter_decision,
    }


def condition_violations(bundle: Mapping, proposal: Mapping) -> list[dict]:
    """INDEPENDENT re-check: every proposed group whose members disagree on a
    condition-class key. Re-reads each run from the bundle (engine misreadings applied the
    same way, synthesised name-stem keys excluded) and compares every condition key any
    measurement member states. Context runs (exported files) are compared on the keys they
    state. Empty means no group merges runs with differing conditions."""
    cands = {c["candidate_id"]: c for c in bundle.get("candidates") or () if "candidate_id" in c}
    runs = {r["run_key"]: r for r in bundle.get("runs") or ()}
    per_run = (proposal.get("engine_reading_issues") or {}).get("per_run") or {}
    overrides = (proposal.get("key_classes") or {}).get("beamtime_overrides") or {}
    cpos = ((proposal.get("counter_positions_decision") or {}).get("positions")) or ()
    last_exempt: Container[str] = ()
    if LAST_POSITION in cpos:
        last_exempt = (frozenset(proposal["last_counter_exempt"]) if "last_counter_exempt" in proposal
                       else last_counter_exempt(r.get("stem") or "" for r in runs.values()))
    out = []
    for g in proposal.get("record_groups") or ():
        context = set(g.get("context_run_keys") or ())
        reads = {k: _run_readings(runs[k], cands, per_run.get(k, []))[0] for k in g["member_run_keys"] if k in runs}
        keys = sorted({k for rk, r in reads.items() if rk not in context for k in r if classify_key(k, overrides=overrides) == CLASS_CONDITION})
        for key in keys:
            vals = {rk: _comparable(r.get(key), key) for rk, r in reads.items() if rk not in context or key in r}
            if len(set(vals.values())) > 1:
                out.append({"group_id": g["group_id"], "key": key, "values": vals})
        names = {
            rk: name_stem_key(runs[rk].get("stem") or "", counter_positions=stem_counter_positions(runs[rk].get("stem") or "", cpos, last_exempt),
                              known_counters=_known_counters(runs[rk]))
            for rk in g["member_run_keys"]
            if rk in runs and rk not in context
        }
        if len(set(names.values())) > 1:
            out.append({"group_id": g["group_id"], "key": "name_non_counter_tokens", "values": names})
    return out


def propose_record_groups(bundle: Mapping, *, max_split_reasons: int = 20) -> list[dict]:
    """The proposed ``record_groups[]`` for ``bundle`` (see :func:`propose` for the rest)."""
    return propose(bundle, max_split_reasons=max_split_reasons)["record_groups"]


# --- runs the import did not read ------------------------------------------------------------


def propose_unread_acquisition_groups(bundle: Mapping) -> list[dict]:
    """Groups for acquisitions the import engine has NO reader for (``isaac.grouping.unread_numbered_scans.v0``).

    Measured: SSRL BL4-3 XDAC exports (``<stem>.001``, ``<stem>.002``) are inventoried but
    not read, so the bundle has no run for them. Rule: unread files in one directory whose
    basename is ``<stem>.<NNN>`` (three digits) are the numbered scans of ONE acquisition.
    Nothing about sample or condition is known (no reader extracted it), so each
    acquisition is its own group and asks a question; acquisitions are never merged.

    These are NOT ``record_groups`` (they name no bundle ``run_key``); they are reported
    beside them so the processing step can still run and be compared with Athena.
    """
    exp_key = experiment_key_of(bundle)
    sources = {s.get("source_id"): s for s in bundle.get("sources") or ()}
    acqs: dict[tuple[str, str], list[dict]] = {}
    for u in bundle.get("unread_files") or ():
        path = u.get("relative_path")
        if not path:
            continue
        # Only files the walk read as TEXT (classifier confidence "content"). Measured on
        # BL4-3: a binary twin of every export (``binary/x.001``) is inventoried with
        # confidence "unknown" ("no content was supplied") and is not a second acquisition.
        cls = (sources.get(u.get("source_id")) or {}).get("classification") or {}
        if cls and cls.get("confidence") != "content":
            continue
        parent, _, base = str(path).rpartition("/")
        m = _NUMBERED_SCAN.match(base)
        if not m:
            continue
        acqs.setdefault((parent, m.group("stem")), []).append(
            {"source_id": u.get("source_id"), "relative_path": path, "scan_index": int(m.group("index"))}
        )
    out = []
    for (parent, stem), scans in sorted(acqs.items()):
        scans.sort(key=lambda s: s["scan_index"])
        key = f"unread:{parent}/{stem}" if parent else f"unread:{stem}"
        named = name_role(stem)
        role = named[0] if named else ROLE_SAMPLE
        out.append(
            {
                "group_id": group_id_for(exp_key, [key]),
                "group_kind": "unread_acquisition",
                "experiment_key": exp_key,
                "acquisition_key": key,
                "stem": stem,
                "member_run_keys": [],
                "member_scans": scans,
                "role": role,
                "role_basis": named[1] if named else {"rule_id": ROLE_RULE_ID, "basis": "default_sample"},
                "basis": {"sample": {}, "technique": {}, "environment": {}, "conditions": {}},
                "split_reasons": [{"code": "conditions_not_extracted_by_import"}],
                "status": "proposed",
                "questions": [
                    {
                        "question_id": f"ruq-{len(out) + 1:04d}",
                        "code": "conditions_not_extracted",
                        "text": f"The import has no reader for {stem}'s files, so its sample and conditions are unknown. Which sample and condition is it?",
                        "run_keys": [],
                    }
                ],
                "flags": ["no_bundle_run", "conditions_unknown"],
                "rule_id": UNREAD_RULE_ID,
            }
        )
    return out


UNREAD_NAME_RULE_ID = "isaac.grouping.unread_name_counters.v0"
_LEADING_COUNTER = re.compile(r"^\d+_")
_TRAILING_COUNTER = re.compile(r"_\d+(_[A-Za-z])?$")


def propose_unread_merge_candidates(groups: Sequence[Mapping], *, counter_positions: Iterable[int] = ()) -> list[dict]:
    """Merge CANDIDATES (never merges) among acquisitions no reader extracted conditions for.

    ``isaac.grouping.unread_name_counters.v0``: same role and the same name once EVERY digit
    token and repeat marker is removed. Each candidate records whether the names also agree
    on every non-counter token (``names_agree_on_non_counter_tokens``, counters per
    :func:`_is_counter_token`); only then may header agreement promote it to a group."""
    pools: dict[tuple, list[Mapping]] = {}
    for g in groups:
        stem = str(g.get("stem") or "")
        loose = name_stem_key(stem, loose=True)
        if loose and loose != stem.casefold():
            pools.setdefault((g.get("role"), g.get("experiment_key"), loose), []).append(g)
    counter_positions = list(counter_positions)
    last_exempt = last_counter_exempt(str(g.get("stem") or "") for g in groups) if LAST_POSITION in counter_positions else frozenset()
    out = []
    for (role, exp_key, _), members in pools.items():
        if len(members) < 2:
            continue
        gids = [m["group_id"] for m in members]
        strict = {m["group_id"]: name_stem_key(m.get("stem") or "", counter_positions=stem_counter_positions(m.get("stem") or "", counter_positions, last_exempt))
                  for m in members}
        agree = len(set(strict.values())) == 1
        mcid = "mc-" + hashlib.sha256((str(exp_key) + "\n" + "\n".join(sorted(gids))).encode()).hexdigest()[:16]
        reasons = [{"code": "names_differ_only_in_counters" if agree else "numeric_name_token_differs", "stems": [m.get("stem") for m in members], "values_by_group": strict}]
        out.append(
            {
                "merge_candidate_id": mcid,
                "experiment_key": exp_key,
                "group_ids": gids,
                "status": "proposed",
                "names_agree_on_non_counter_tokens": agree,
                "reasons": reasons,
                "question": {
                    "code": "merge_candidate",
                    "text": f"{len(gids)} acquisitions have the same name apart from numbers, and no reader extracted their conditions. Are they repeats of one measurement?",
                    "group_ids": gids,
                    "merge_candidate_id": mcid,
                },
                "rule_id": UNREAD_NAME_RULE_ID,
            }
        )
    return out


HEADER_RULE_ID = "isaac.grouping.unread_header_agreement.v0"
_HEADER_DATE = re.compile(r"\b(mon|tue|wed|thu|fri|sat|sun)\w*\s+[a-z]{3}\w*\s+\d{1,2}\s+\d{1,2}:\d{2}(:\d{2})?(\s+\d{4})?\b", re.IGNORECASE)


def header_statements(lines: Sequence[str] | None) -> list[str] | None:
    """The non-bookkeeping literal header statements of one scan export (None = unreadable).

    Kept: format line, detector/region files, beamline/mono line, gains, beam size, sample
    description. Dropped as bookkeeping: date/time lines, the ``PTS:``/``COLS:`` count line,
    and everything from ``Weights:`` on (per-scan weights and dark-current offsets)."""
    if not lines:
        return None
    out = []
    for raw in lines:
        line = " ".join(str(raw).split())
        if not line:
            continue
        if line.startswith("Weights:") or line.startswith("Offsets:") or line == "Data:":
            break
        if line.upper().startswith("PTS:"):
            continue
        if _HEADER_DATE.fullmatch(line):
            continue  # a line that is ONLY a timestamp is bookkeeping
        out.append(_HEADER_DATE.sub("<timestamp>", line))  # mixed line: compared without its timestamp
    return out


def promote_unread_by_headers(groups: Sequence[Mapping], candidates: Sequence[Mapping], read_header) -> tuple[list[dict], list[dict]]:
    """Turn a name-counter merge candidate into ONE proposed group when every scan's literal
    header statements agree (``isaac.grouping.unread_header_agreement.v0``).

    ``read_header(relative_path) -> list[str] | None`` (None when absent/unreadable). Any
    unreadable header -> the candidate stays (name-only evidence). Any disagreement -> it stays,
    with the differing statement positions. Returns (groups, remaining candidates)."""
    by_id = {g["group_id"]: g for g in groups}
    out_groups = [dict(g) for g in groups]
    remaining = []
    for mc in candidates:
        members = [by_id[g] for g in mc["group_ids"] if g in by_id]
        if not mc.get("names_agree_on_non_counter_tokens", True):
            remaining.append(mc)  # a differing non-counter number: headers cannot settle it
            continue
        heads = []
        for g in members:
            for sc in g.get("member_scans") or ():
                heads.append((g["group_id"], sc.get("relative_path"), header_statements(read_header(sc.get("relative_path")))))
        if not heads or any(h is None for _, _, h in heads):
            remaining.append({**mc, "reasons": mc["reasons"] + [{"code": "headers_unreadable_name_only_evidence"}]})
            continue
        ref = heads[0][2]
        differ = sorted({i for _, _, h in heads for i in range(max(len(h), len(ref))) if (h[i] if i < len(h) else None) != (ref[i] if i < len(ref) else None)})
        if differ:
            remaining.append({**mc, "reasons": mc["reasons"] + [{"code": "header_statements_disagree", "statement_positions": differ}]})
            continue
        keys = sorted(g["acquisition_key"] for g in members)
        merged = {
            **{k: v for k, v in members[0].items() if k not in ("group_id", "acquisition_key", "stem", "member_scans", "questions", "flags")},
            "group_id": group_id_for(members[0]["experiment_key"], keys),
            "acquisition_keys": keys,
            "stem": members[0]["stem"],
            "stems": [g["stem"] for g in members],
            "member_scans": [{**sc, "acquisition_key": g["acquisition_key"]} for g in members for sc in g.get("member_scans") or ()],
            "basis": {**members[0]["basis"], "header_statements": {"value": ref, "kind": "literal", "agreeing_scans": len(heads), "rule_id": HEADER_RULE_ID}},
            "flags": ["no_bundle_run", "conditions_unknown", "multi_acquisition_group", "merged_on_header_agreement"],
            "merged_from_candidate": mc["merge_candidate_id"],
            "questions": [
                {
                    "question_id": f"{mc['merge_candidate_id']}-confirm",
                    "code": "confirm_repeats_merge",
                    "text": f"These {len(members)} acquisitions have the same name apart from counters and identical header statements "
                    f"(region, detector, beamline, gains, beam size, sample description). They look like repeats — merge into one record? "
                    "No reader extracted their conditions, so check that nothing else differs.",
                    "run_keys": [],
                }
            ],
            "rule_id": HEADER_RULE_ID,
        }
        ids = {g["group_id"] for g in members}
        out_groups = [g for g in out_groups if g["group_id"] not in ids] + [merged]
    return out_groups, remaining


def _attr(obj: Any, *names: str, default: Any = None) -> Any:
    for n in names:
        if isinstance(obj, Mapping) and n in obj:
            return obj[n]
        if hasattr(obj, n):
            return getattr(obj, n)
    return default


def groups_from_generic_runs(runs: Iterable[Any], *, experiment_key: str, sources_by_path: Mapping[str, str] | None = None) -> list[dict]:
    """Adapter: groups for runs produced by a NON-engine reader (e.g. the SSRL XDC reader's
    ``collect_generic_runs(root) -> list[GenericRun]``). Duck-typed — each run needs a
    ``stem`` (or ``name``/``run_key``) and ``scans``; each scan a ``relative_path`` (or
    ``path``) and optionally ``scan_index``. As for unread acquisitions, no condition was
    extracted, so each run is its own group with a question; runs are never merged.
    """
    out = []
    for run in runs:
        stem = str(_attr(run, "stem", "name", "run_key", default="") or "")
        key = str(_attr(run, "run_key", default=None) or f"generic:{stem}")
        scans = []
        for i, sc in enumerate(_attr(run, "scans", default=()) or ()):
            rel = str(_attr(sc, "relative_path", "path", default="") or "")
            scans.append(
                {
                    "source_id": (sources_by_path or {}).get(rel) or _attr(sc, "source_id", default=None),
                    "relative_path": rel,
                    "scan_index": _attr(sc, "scan_index", "index", default=i + 1),
                }
            )
        named = name_role(stem)
        out.append(
            {
                "group_id": group_id_for(experiment_key, [key]),
                "group_kind": "generic_run",
                "experiment_key": experiment_key,
                "acquisition_key": key,
                "stem": stem,
                "member_run_keys": [],
                "member_scans": scans,
                "role": named[0] if named else ROLE_SAMPLE,
                "role_basis": named[1] if named else {"rule_id": ROLE_RULE_ID, "basis": "default_sample"},
                "basis": {"sample": {}, "technique": {}, "environment": {}, "conditions": {}},
                "split_reasons": [{"code": "conditions_not_extracted_by_import"}],
                "status": "proposed",
                "questions": [
                    {
                        "question_id": f"rgg-{len(out) + 1:04d}",
                        "code": "conditions_not_extracted",
                        "text": f"No condition was extracted for {stem}. Which sample and condition is it?",
                        "run_keys": [],
                    }
                ],
                "flags": ["no_bundle_run", "conditions_unknown"],
                "rule_id": GROUPING_RULE_ID,
            }
        )
    return out


def summarize_groups(groups: Sequence[Mapping]) -> dict:
    roles: dict[str, int] = {}
    for g in groups:
        roles[g.get("role", "?")] = roles.get(g.get("role", "?"), 0) + 1
    return {
        "groups": len(groups),
        "multi_run_groups": sum(1 for g in groups if len(g.get("member_run_keys") or ()) > 1),
        "runs_grouped": sum(len(g.get("member_run_keys") or ()) for g in groups),
        "by_role": dict(sorted(roles.items())),
        "with_questions": sum(1 for g in groups if g.get("questions")),
    }


#: Which reason a merge candidate is listed under (``reason_code``): the first of these it carries.
MERGE_REASON_ORDER = (
    "scientist_decided_merge", "matches_binding_group", "exported_file_read_as_acquisition", "condition_check_failed",
    "blocked_by_engine_reading", "sample_identity_not_stated", "numeric_name_token_differs", "unknown_key_differs",
    "conflicting_unknown_key",
)
#: A candidate with no reason: its groups agree on every condition classified, and nothing else was found.
AGREE_ON_CLASSIFIED = "agree_on_classified_conditions"
CAUTION_NAMES_DIFFER = "names_state_different_samples_or_conditions"
CAUTION_NOTHING_CLASSIFIED = "no_condition_classified"
#: Run labels a merge-candidate listing shows per group (the rest are counted).
RUN_LABELS_PER_GROUP = 5


def merge_reason_code(reasons: Sequence[Mapping]) -> str:
    """The one code a merge candidate is listed under (:data:`MERGE_REASON_ORDER`)."""
    codes = {r.get("code") for r in reasons or () if isinstance(r, Mapping) and r.get("code")}
    return next((c for c in MERGE_REASON_ORDER if c in codes), None) or (sorted(codes) or [AGREE_ON_CLASSIFIED])[0]


def merge_candidate_caution(groups_by_id: Mapping[str, Mapping], runs_by_key: Mapping[str, Mapping], group_ids: Sequence[str],
                            data_files: Mapping[str, str] | None = None,
                            data_file_sources: Mapping[str, str] | None = None) -> list[dict]:
    """Why saying yes to a merge candidate could make one WRONG record — empty when nothing says so.

    * its groups' file names differ in more than numbers and repeat markers (``name_stem_key(loose=True)``):
      measured on a real beamtime, one candidate of 29 groups would have combined elemental S, a dry MOF and
      the MOF at three potentials, whose names said so, because no source stated their samples;
    * no group states a sample, environment or condition the build classified: nothing read shows the
      runs are one measurement — unless (r3a M1) every run's own ``.exp`` names one acquisition (``data_files``,
      ``run_id -> DATA_FILE``: :func:`exp_data_files`), each its run's own (:func:`exp_data_file_agrees`): the
      caution then says that is what was read, and that it is still the scientist's call. r3c MED-3: only when each
      run's DATA_FILE comes from a DIFFERENT ``.exp`` (``data_file_sources``, ``run_id -> .exp path``:
      :func:`exp_data_file_sources`); one ``.exp`` that several of them take it from is a template, not evidence
      they are one measurement, and the caution says so and keeps that merging could make one wrong record."""
    groups = [groups_by_id[g] for g in group_ids if g in groups_by_id]
    stems_of: dict[str, str] = {}
    members: list[Mapping] = []
    for g in groups:
        context = set(g.get("context_run_keys") or ())
        for k in g.get("member_run_keys") or ():
            if k in runs_by_key and k not in context:
                members.append(runs_by_key[k])
                stems_of.setdefault(name_stem_key(runs_by_key[k].get("stem") or "", loose=True), runs_by_key[k].get("stem") or "")
    out = []
    if len(stems_of) > 1:
        shown = list(stems_of.values())[:3]
        out.append({
            "code": CAUTION_NAMES_DIFFER,
            "statement": f"These file names name different samples or conditions ({' / '.join(shown)}{' …' if len(stems_of) > 3 else ''}); "
                         "merging them would make one wrong record — check before saying yes.",
        })
    if groups and not any((g.get("basis") or {}).get(part) for g in groups for part in ("sample", "environment", "conditions")):
        named = [(data_files or {}).get(str(r.get("run_id"))) for r in members]
        own = [d for r, d in zip(members, named) if exp_data_file_agrees(r.get("stem") or "", d)]
        sources = [(data_file_sources or {}).get(str(r.get("run_id"))) for r in members]
        shared = sorted({x for x in sources if x and sources.count(x) > 1})
        one = len(members) > 1 and len(own) == len(members) and len({d.strip().casefold() for d in own}) == 1
        if one and shared:
            where = (f"one .exp in their folder ({shared[0]})" if len(shared) == 1 else
                     f"one .exp in each of their folders ({', '.join(shared[:3])}{', …' if len(shared) > 3 else ''})")
            out.append({
                "code": CAUTION_NOTHING_CLASSIFIED,
                "data_file": own[0].strip(), "data_file_shared": shared,
                "statement": f"This build classified no sample or condition for these runs; {where} names "
                             f"{own[0].strip()} (DATA_FILE); that is a template, not evidence they are one measurement, so "
                             "nothing read from their files shows they are the same measurement; merging them could make "
                             "one wrong record — check before saying yes.",
            })
        elif one and all(sources):
            out.append({
                "code": CAUTION_NOTHING_CLASSIFIED,
                "data_file": own[0].strip(),
                "statement": "This build classified no sample or condition for these runs; what was read is that each "
                             f"run's own .exp file names the same acquisition (DATA_FILE {own[0].strip()}), so they look "
                             "like repeats of one measurement. Nothing else read says so: check before saying yes.",
            })
        else:
            out.append({
                "code": CAUTION_NOTHING_CLASSIFIED,
                "statement": "This build classified no sample or condition for these runs, so nothing read from their files shows they "
                             "are the same measurement; merging them could make one wrong record — check before saying yes.",
            })
    return out


CAUTION_SAID_NOT_COUNTER = "said_not_a_counter"


def differing_name_positions(stems: Sequence[str]) -> list[int] | None:
    """The 1-based token positions where same-length names differ (compared as the grouping key compares them:
    :func:`_unit_token`), or ``None`` when the names have different lengths (a repeat marker, say)."""
    toks = [[_unit_token(x) for x in _stem_tokens(s)] for s in stems]
    if not toks or len({len(t) for t in toks}) != 1:
        return None
    return [i + 1 for i in range(len(toks[0])) if len({t[i] for t in toks}) > 1]


def _live_stems(bundle: Mapping, mc: Mapping) -> list[str]:
    """The first member run's file-name stem of each LIVE group a merge candidate names (one per group)."""
    from .bundle import LIVE_GROUP_STATUSES

    runs = {r["run_key"]: r for r in bundle.get("runs") or ()}
    groups = {g["group_id"]: g for g in bundle.get("record_groups") or ()}
    stems: list[str] = []
    for gid in mc.get("group_ids") or ():
        g = groups.get(gid) or {}
        keys = g.get("member_run_keys") or ()
        stem = (runs.get(keys[0]) or {}).get("stem") if keys and g.get("status") in LIVE_GROUP_STATUSES else None
        if stem and stem not in stems:
            stems.append(stem)
    return stems


def said_not_counter_caution(bundle: Mapping, mc: Mapping, said_not: Mapping[int, Mapping] | None = None) -> dict | None:
    """r4-b M2: the caution of an OPEN merge candidate whose groups' file names differ ONLY at positions a scientist
    said are NOT run/acquisition counters (``set_not_counter_positions``): there the numbers name distinct samples,
    electrodes or conditions, so merging the groups would make one wrong record. Read from the decisions each time
    (a not-counter answer changes no group and no stored candidate); ``None`` when it does not apply. Nothing is
    decided: the scientist keeps them apart (one command for all: :func:`said_not_counter_candidates`) or merges."""
    from .bundle import not_counter_positions

    said_not = not_counter_positions(bundle) if said_not is None else said_not
    if not said_not or mc.get("status") != "proposed" or merge_candidate_inert(bundle, mc):
        return None
    stems = _live_stems(bundle, mc)
    where = differing_name_positions(stems) if len(stems) >= 2 else None
    if not where or not set(where) <= set(said_not):
        return None
    toks = [_stem_tokens(s) for s in stems]
    if not all(t[p - 1].isdigit() for t in toks for p in where):
        return None
    ids = sorted({str(said_not[p].get("decision_id")) for p in where})
    shown = "position " + str(where[0]) + " is not a counter" if len(where) == 1 else (
        "positions " + ", ".join(map(str, where[:-1])) + f" and {where[-1]} are not counters")
    return {
        "code": CAUTION_SAID_NOT_COUNTER,
        "positions": where,
        "decision_ids": ids,
        "statement": (f"the scientist said {shown} ({', '.join(ids)}), and these file names differ only there "
                      f"({' / '.join(stems[:3])}{' …' if len(stems) > 3 else ''}): they name different samples, "
                      "electrodes or conditions, not repeats, so merging them would make one wrong record. Not decided: "
                      "keep them apart, or merge them only if you know they are one measurement."),
    }


def said_not_counter_candidates(bundle: Mapping) -> list[str]:
    """The ids of the open merge candidates :func:`said_not_counter_caution` cautions, in the bundle's order."""
    from .bundle import not_counter_positions

    said_not = not_counter_positions(bundle)
    if not said_not:
        return []
    return [str(mc.get("merge_candidate_id")) for mc in bundle.get("merge_candidates") or ()
            if said_not_counter_caution(bundle, mc, said_not) is not None]


def current_caution(bundle: Mapping, mc: Mapping) -> list[dict]:
    """A merge candidate's stored caution, and the one a not-counter answer given since adds (r4-b M2)."""
    extra = said_not_counter_caution(bundle, mc)
    return [*(c for c in mc.get("caution") or () if isinstance(c, Mapping)), *([extra] if extra else [])]


def merge_candidate_groups(bundle: Mapping, mc: Mapping, *, cap: int = RUN_LABELS_PER_GROUP) -> list[dict]:
    """Each group a merge candidate names, with its runs' file-name stems (at most ``cap``, the rest
    counted) — what a scientist needs to see before saying yes. File names only; no parser value."""
    runs = {r["run_key"]: r for r in bundle.get("runs") or ()}
    groups = {g["group_id"]: g for g in [*(bundle.get("superseded_record_groups") or ()), *(bundle.get("record_groups") or ())]}

    def labels(keys: Sequence[str]) -> dict:
        names = [runs[k].get("stem") or runs[k].get("label") or k for k in keys if k in runs]
        return {"runs": len(keys), "run_labels": names[:cap], "run_labels_omitted": max(0, len(names) - cap)}

    out = []
    for gid in mc.get("group_ids") or ():
        g = groups.get(gid) or {}
        out.append({"group_id": gid, "status": g.get("status"), "role": g.get("role"), **labels(list(g.get("member_run_keys") or ()))})
    if mc.get("run_keys"):
        out.append({"group_id": None, "status": None, "role": None, **labels(list(mc["run_keys"]))})
    return out


#: ``bundle list <dir> merge-candidates``: the ``not_listed`` key of a candidate that proposes nothing.
INERT_CANDIDATE = "fewer_than_two_live_groups"


def merge_candidate_inert(bundle: Mapping, mc: Mapping) -> str | None:
    """Why a stored merge candidate proposes NOTHING now, or ``None`` when it still proposes a merge.

    A merge needs two live parts: groups that can still become records (proposed or confirmed), plus
    the runs it names itself (``run_keys``, one part). A candidate whose groups a scientist has since
    rejected, split or merged down to fewer than two proposes nothing (polish c3: a candidate of 26
    rejected groups was still listed as ``proposed``). It is kept — same id, same stored record, so a
    decision naming it keeps its target — but it is not listed by default and its question is never asked."""
    from . import bundle as B

    status = {g["group_id"]: g.get("status") for g in bundle.get("record_groups") or ()}
    named = list(mc.get("group_ids") or ())
    live = [x for x in named if status.get(x) in B.LIVE_GROUP_STATUSES]
    if len(live) + (1 if mc.get("run_keys") else 0) >= 2:
        return None
    gone: dict[str, int] = {}
    for x in named:
        if x not in live:
            gone[status.get(x) or "no longer a record group"] = gone.get(status.get(x) or "no longer a record group", 0) + 1
    return (f"it proposes nothing: {len(live)} of its {len(named)} groups {'is' if len(live) == 1 else 'are'} live"
            + (f" ({', '.join(f'{n} {s}' for s, n in sorted(gone.items()))})" if gone else "")
            + ", and a merge needs at least two. It is kept under its id but not asked, and `bundle list <bundle_dir> "
            "merge-candidates` lists it only with --all.")


BINDING_RULE_ID = "isaac.grouping.binding_groups.v0"


def binding_merge_candidates(
    full_groups: Sequence[Mapping],
    fresh_groups: Sequence[Mapping],
    bind_of: Mapping[str, str],
    exports_of_binding: Mapping[str, str],
    *,
    experiment_key: str,
) -> list[dict]:
    """Merge CANDIDATES (never merges) that say where the proposal over the WHOLE bundle
    would have joined runs to a BINDING (scientist-confirmed) group —
    ``isaac.grouping.binding_groups.v0``. Pure; no I/O.

    ``full_groups``: the proposal over every run. ``fresh_groups``: the proposal over the
    runs not bound (and not an export of a bound run). ``bind_of``: bound run key -> its
    binding group. ``exports_of_binding``: a zero-scan export run key -> the binding group
    of the run it is an export of; offered to that group as a candidate with its
    ``run_keys``, never as context of another group.
    """
    fresh_of = {k: g["group_id"] for g in fresh_groups for k in g.get("member_run_keys") or ()}
    out: list[dict] = []
    seen: set[tuple] = set()

    def add(group_ids: list[str], run_keys: list[str], reason: dict) -> None:
        key = (tuple(group_ids), tuple(run_keys))
        if key in seen:
            return
        seen.add(key)
        mcid = "mc-" + hashlib.sha256((experiment_key + "\n" + "\n".join(group_ids + run_keys)).encode()).hexdigest()[:16]
        out.append({"merge_candidate_id": mcid, "experiment_key": experiment_key, "group_ids": group_ids,
                    "run_keys": run_keys, "status": "proposed", "reasons": [reason], "reason_code": reason["code"],
                    "reason_codes": [reason["code"]], "rule_id": BINDING_RULE_ID})

    for f in full_groups:
        members = list(f.get("member_run_keys") or ())
        for b in sorted({bind_of[k] for k in members if k in bind_of}):
            for fg in sorted({fresh_of[k] for k in members if k in fresh_of}):
                add([fg, b], [], {"code": "matches_binding_group", "group_id": b,
                                  "detail": f"over the whole bundle the grouping rule puts these runs with the runs of confirmed group {b}; they are proposed without it"})
    for rk, b in sorted(exports_of_binding.items()):
        add([b], [rk], {"code": "matches_binding_group", "group_id": b, "run_key": rk,
                        "detail": f"a zero-scan export of a run of confirmed group {b}; offered to that group as context, never merged into another"})
    return out
