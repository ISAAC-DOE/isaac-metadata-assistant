"""Condition labels: the record fields that tell apart records ISAAC keeps apart by condition. Stdlib only.

WHY
===

Grouping splits runs into records by the conditions their files state (``grouping.CONDITION_KEYS``): the
electrode, the filter, the cycling history. Before this module no record field carried them, so records of one
material at one potential exported with the same body and looked like duplicates on the portal. This module
PROPOSES five labels from the readings the grouping already used, and a scientist decides each one. Nothing is
written without a scientist decision. No schema changes:

* ``sample.sample_id`` — the schema: "Stable identifier of the PHYSICAL sample/electrode. Two records share a
  sample_id iff they measured the same physical object." Proposed from the file-name number that names the
  electrode, one id per electrode. WHICH number that is, is never assumed: it is the number the grouping takes as
  the electrode or sample-instance number (``sample_or_electrode_number``) where the files settle it (each such
  number is read beside one sample name), and otherwise the position a scientist gives in answer to ONE
  beamtime-level question (:data:`ELECTRODE_QUESTION_ID`, "which file-name number is the electrode?"). A
  ``set_counter_positions`` answer rules a position out; a ``set_not_counter_positions`` answer is shown as
  evidence, never read as "is the electrode". Not proposed when one number is read beside two sample names, or the
  group's files disagree (the not_proposed row then gives each reading and its file).
* ``system.configuration.beam_attenuator`` — the schema's open namespace for beamline settings, under the key the
  portal's pinned vocabulary lists for it (its allowed flat keys name ``beam_attenuator`` and no ``filter``). The
  value is ``filter<n>``: the filter count the stored rules read (``bl15.filenames.filter_count.v1``: ``filter10``,
  ``f10`` and ``Filter10`` state filter 10; the scan header's ``filter`` motor states the same number), written in
  the file names' own form. ``filter0`` is a count of 0: no filter. Proposed only where every reading agrees.
* ``context.electrochemistry.notes`` — the cycling or pretreatment history, a short sentence. Not
  ``sample.material.provenance``: the portal's pinned vocabulary makes that a closed list ("Origin of the
  material": commercial, synthesized, fabricated, ...), so a sentence there is refused. Not
  ``sample.material.notes``: that is about the material, which is the same before and after cycling. The history
  is the electrochemical treatment the electrode had before this measurement, and the grouping already classes it
  as an electrochemical condition beside the potential, so it goes with the record's other electrochemical
  conditions. The proposal splits the file-name token into words (``after1500Cycling`` -> "after 1500
  cycling") and words the number as the cycling's upper potential limit in mV ("after cycling up to 1500 mV")
  ONLY where the token itself writes the unit (``after1500mVCycling``; slice 5d, 28 Nov 2026). Where another file
  name or a logbook note writes the same number with mV or as cycles (C6, 22 Nov 2026), the wording stays the
  token's own and the question shows that line, so the scientist says which (:func:`history_reading`). It is a proposal:
  the scientist confirms or rewords it (docs/bl15-2-domain-questions-2026-09-16.md).
* ``links`` with rel ``follows``, basis ``same_sample_id`` — "after 1200" follows "before" and "after 1500"
  follows "after 1200", for one sample under otherwise equal conditions. The sample is the one the scientist
  confirmed (its ``sample.sample_id`` answer), else the electrode ISAAC proposes an id for. A stage is the
  scientist's own history answer where there is one, else the file-name token. The order comes from the run
  numbers, or, where those overlap or are missing, the file-creation instants the files state (SPEC ``#E``), or the
  start time a scientist gave where the file's own readings disagree or are missing (r9). A
  link needs its target's record id, which the export mints. So a decision records which RUN a group follows, and
  the export resolves it to that run's record id, exporting the earlier record first (:func:`order_by_follows`).
  The id is part of the later record's body: when the earlier record gets a new id, the later one does too. A link
  is written only when both records carry the same ``sample.sample_id``. Every chain ISAAC could not order is
  listed with its reason.
* ``tags`` — one lowercase hyphenated tag per beamtime, proposed from the folder name.

A scientist's answer to a disagreement on one of these readings (a ``resolve_conflict`` question on the filter,
the cycling token or the electrode number) settles that reading here: the label is then proposed from it, with the
decision as its evidence (:func:`feed_from_conflicts` records it the same way the scientist's earlier label answers
were given).

HOW AN ANSWER IS KEPT
=====================

As a per-run ``missing_values`` entry, a LABEL SLOT (:func:`is_label_slot`), with a ``confirm``, ``correct`` or
``reject`` decision on it (the tag and the electrode position: one beamtime-level slot each). Only bundle sections
and decision kinds that already exist are used, so the bundle format is unchanged. A label slot's eligibility is
derived here (:func:`slot_eligibility`): a scientist-confirmed value its label can hold. The writable set of every
other candidate and missing value is unchanged, so no stored eligibility moves. The electrode position is never a
record field (:func:`take_from_fields` drops it).

The questions (kind :data:`KIND`, scope ``experiment``) are new and never replace one: every existing question
keeps its id, kind, scope and targets.
"""

from __future__ import annotations

import json
import math
import re
import uuid
from pathlib import PurePosixPath
from typing import Any, Mapping, Sequence

from . import bundle as B

KIND = "condition_label"
RULE_ID = "isaac.labels.condition_labels.v1"

SAMPLE_ID_PATH = "sample.sample_id"
FILTER_PATH = "system.configuration.beam_attenuator"
HISTORY_PATH = "context.electrochemistry.notes"
#: A label slot at this path holds a proposed ``follows`` link: the run whose record it follows. The export
#: resolves it to that record's id (:func:`follows_link`); it is never a field of the draft.
FOLLOWS_PATH = "links"
TAGS_PATH = "tags"
#: A beamtime-level label slot at this path holds the scientist's answer to "which file-name number is the
#: electrode?": a 1-based token position. It is never a record field (:func:`take_from_fields` drops it).
POSITION_PATH = "electrode_file_name_position"
LABEL_PATHS = (SAMPLE_ID_PATH, FILTER_PATH, HISTORY_PATH, FOLLOWS_PATH, TAGS_PATH, POSITION_PATH)
#: label name -> path
LABELS = {"sample_id": SAMPLE_ID_PATH, "filter": FILTER_PATH, "history": HISTORY_PATH,
          "follows": FOLLOWS_PATH, "tag": TAGS_PATH, "electrode_position": POSITION_PATH}
LABEL_OF_PATH = {v: k for k, v in LABELS.items()}

FOLLOWS_REL, FOLLOWS_BASIS = "follows", "same_sample_id"
#: What each question takes (``decide --question``).
DECISIONS = {"sample_id": ("confirm", "correct", "reject"), "filter": ("confirm", "correct", "reject"),
             "history": ("confirm", "correct", "reject"), "follows": ("confirm", "reject"),
             "tag": ("confirm", "correct", "reject"), "electrode_position": ("correct", "reject")}
#: The partition of a label's RESIDUAL question: the groups ISAAC could not propose a value for, asked on their own
#: once every proposed group holds an answer (its own id: no existing question changes).
RESIDUAL = "not_proposed"
#: The id convention ISAAC proposes: scoped to the beamtime folder, so electrode 02 of another beamtime never
#: shares it. A scientist gives another with ``--decision correct --value``.
SAMPLE_ID_CONVENTION = "{beamtime}:{sample}-{electrode}"
SAMPLE_ID_PLACEHOLDERS = ("beamtime", "sample", "electrode")
FILTER_PLACEHOLDERS = ("filter",)
_PLACEHOLDER = re.compile(r"\{([a-z_]*)\}")
#: The portal's tag rule (schema ``tags.items``): 1..64 characters, no leading or trailing space.
_TAG = re.compile(r"\S(?:.*\S)?")
TAG_MAX = 64
TEXT_MAX = 300
#: ``bl15.filenames.filter_count.v1``: ``filter<n>``, ``f<n>`` and ``Filter<n>`` state filter number n.
_FILTER_NUMBER = re.compile(r"(?:filter|f)?(\d+)", re.IGNORECASE)
_HISTORY = re.compile(r"(?P<side>before|after)(?P<what>.*?)(?P<how>cycling|cycles|cycle|cv)", re.IGNORECASE)
_FILENAME_TOKEN = re.compile(r"filename token (\d+)(?: \[chars (\d+)\.\.(\d+)\])?")
HISTORY_KEYS = ("cycling_state", "before_after_state")
#: The engine reading a ``resolve_conflict`` question is about -> the label it settles (:func:`feed_from_conflicts`).
FEED_KEYS = {"filter": "filter", "cycling_state": "history", "sample_or_electrode_number": "sample_id"}
#: The readings whose disagreement questions point at a label question (``before_after_state`` is the same token).
POINT_KEYS = {**FEED_KEYS, "before_after_state": "history"}
ELECTRODE_KEY = "sample_or_electrode_number"
#: r9 MED: the reading the follows order falls back to (SPEC ``#E``, the file-creation instant), and the record field a
#: scientist's answer about it lands in
START_KEY, START_PATH = "acquisition_epoch", "timestamps.acquired_start_utc"

SLOT_LEAD = "A condition label ISAAC proposed from the files and a scientist answered (question "
SLOT_REASON = SLOT_LEAD + "{question}, rule " + RULE_ID + "): {what}."
#: 1.30.0: the rule a label proposed from the files fills its slot by, yellow (``bundle.FILL_CONDITION_LABEL_RULE``), and
#: the labels it fills (never the tag, a follows link or the electrode position: those are asked)
FILL_RULE_ID = "isaac.fill.condition_label_proposed.v1"
FILLED_LABEL_PATHS = (SAMPLE_ID_PATH, FILTER_PATH, HISTORY_PATH)
#: 1.30.0: the reason of a slot a save adds to hold such a fill (:func:`take_slots`); a decision on it replaces the fill
TAKEN_LEAD = "A condition label ISAAC proposed from the files, filled by rule until a scientist answers it (question "
TAKEN_REASON = TAKEN_LEAD + "{question}, rule " + FILL_RULE_ID + "): {what}."
_SLOT_QUESTION = re.compile("(?:" + re.escape(SLOT_LEAD) + "|" + re.escape(TAKEN_LEAD) + r")(Q-[0-9a-f]{10})")

NOT_WRITTEN_FOLLOWS = "Written without its follows link: {why}."
#: r8 recheck LOW 3: ISAAC's own stamp on a label decision, FIRST in its note (before any text of the scientist's):
#: ``[ISAAC label stamp {"call": <token>, ...}] ...``. ``call``: ONE answer to a whole question (no --only), with the
#: scientist's ``pattern`` as they gave it; ``fed``: recorded from a disagreement answer in that call's form.
STAMP = "[ISAAC label stamp "


def _stamped(stamp: Mapping | None, said: str, note: str | None) -> str:
    head = (STAMP + json.dumps(dict(stamp), sort_keys=True) + "] ") if stamp else ""
    return head + said + (f" {note}" if note else "")


def _stamp(d: Mapping | None) -> dict | None:
    """The stamp at the START of a decision's note (only there: text after it is never read), or ``None``."""
    n = str((d or {}).get("note") or "")
    if not n.startswith(STAMP):
        return None
    try:
        obj, end = json.JSONDecoder().raw_decode(n, len(STAMP))
    except ValueError:
        return None
    return obj if isinstance(obj, dict) and n[end:end + 1] == "]" else None
#: How many groups or files a sentence names before it counts the rest (the question's lists hold every one).
NAMED = 12


# --- slots --------------------------------------------------------------------------------------


def is_label_slot(m: Mapping) -> bool:
    """A missing value this module added to hold one run's (or, for the tag and the electrode position, the
    beamtime's) label answer."""
    return m.get("target_field_path") in LABEL_PATHS and str(m.get("reason") or "").startswith((SLOT_LEAD, TAKEN_LEAD))


def slot_question(m: Mapping) -> str | None:
    hit = _SLOT_QUESTION.match(str(m.get("reason") or "")) if is_label_slot(m) else None
    return hit.group(1) if hit else None


def _as_position(value: Any) -> int | None:
    """A 1-based file-name position given as a whole number (``2``, ``"2"``), or ``None``."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if value >= 1 else None
    if isinstance(value, float) and value.is_integer() and value >= 1:
        return int(value)
    if isinstance(value, str) and value.strip().isdigit() and int(value.strip()) >= 1:
        return int(value.strip())
    return None


def label_value_problem(path: str, value: Any) -> str | None:
    """Why ``value`` cannot be the label at ``path``, or ``None``."""
    if path in (SAMPLE_ID_PATH, HISTORY_PATH):
        if not isinstance(value, str) or not value.strip():
            return f"{path} takes a non-empty text"
        if value != value.strip() or len(value) > TEXT_MAX:
            return f"{path} takes a text of at most {TEXT_MAX} characters with no leading or trailing space"
        return None
    if path == FILTER_PATH:
        if isinstance(value, bool) or not isinstance(value, (str, int, float)):
            return f"{path} takes a number or a text"
        if isinstance(value, float) and not math.isfinite(value):
            return f"{path} takes a finite number"
        if isinstance(value, str) and (not value.strip() or value != value.strip() or len(value) > TEXT_MAX):
            return f"{path} takes a non-empty text with no leading or trailing space"
        return None
    if path == TAGS_PATH:
        if not (isinstance(value, list) and len(value) == 1 and isinstance(value[0], str)):
            return "the beamtime tag is one text"
        if not _TAG.fullmatch(value[0]) or len(value[0]) > TAG_MAX:
            return f"a tag is 1 to {TAG_MAX} characters with no leading or trailing space"
        return None
    if path == FOLLOWS_PATH:
        if not (isinstance(value, Mapping) and value.get("rel") == FOLLOWS_REL and value.get("basis") == FOLLOWS_BASIS
                and isinstance(value.get("follows_run_key"), str) and value["follows_run_key"]):
            return "a follows label names the run whose record it follows"
        return None
    if path == POSITION_PATH:
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            return "the electrode's file-name position is a whole number from 1 (the first token of the name)"
        return None
    return f"{path} is not a condition label"


def slot_eligibility(state: str, m: Mapping, value: Any) -> dict:
    """A label slot's eligibility: :func:`bundle.eligibility_for_official_record`'s rule with this module's write
    route and value check in place of the writable set. 1.30.0: a slot filled by :data:`FILL_RULE_ID` is eligible as a
    fill is (yellow, reviewed at the end)."""
    filled = state in B.FILL_STATES and m.get("target_field_path") in FILLED_LABEL_PATHS
    if (state != B.STATE_SCIENTIST_CONFIRMED and not filled) or value is None:
        return B.eligibility_for_official_record(state, target_field_path=m.get("target_field_path"), value=value,
                                                 writable_paths=frozenset())
    problem = label_value_problem(m.get("target_field_path"), value)
    if problem is not None:
        return {"eligible": False, "reason": f"{B.UNFIT_REASON_PREFIX}{problem}"}
    if filled:
        return {"eligible": True,
                "reason": (f"Filled by rule (yellow; {FILL_RULE_ID} or {EVIDENCE_RULE_ID}): a condition label ISAAC proposed from the files "
                           f"({RULE_ID}). The scientist reviews it at the end, and any answer replaces it. It still "
                           "becomes official only through a reviewed draft and `isaac export`.")}
    return {"eligible": True,
            "reason": ("Confirmed by a scientist: a condition label ISAAC proposed from the files "
                       f"({RULE_ID}). It still becomes official only through a reviewed draft and `isaac export`.")}


def slot_question_text(m: Mapping) -> str:
    return f"Condition label {m.get('target_field_path')} (question {slot_question(m)})"


# --- readings -----------------------------------------------------------------------------------


_ARCHIVE_SUFFIX = re.compile(r"\.(?:zip|tar|tgz|tar\.gz|tar\.bz2|tar\.xz|7z)$", re.IGNORECASE)


def beamtime_label(bundle: Mapping) -> str | None:
    """The beamtime folder's name (an archive's without its ``.zip``/``.tar.gz`` suffix)."""
    for x in ((bundle.get("source_root") or {}).get("label"), (bundle.get("experiment") or {}).get("label")):
        if isinstance(x, str) and x.strip():
            return _ARCHIVE_SUFFIX.sub("", x.strip()) or x.strip()
    return None


def proposed_tag(label: str | None) -> str | None:
    """The folder name, lowercase, every run of other characters one hyphen, at most :data:`TAG_MAX` characters."""
    if not label:
        return None
    tag = re.sub(r"[^0-9a-z]+", "-", label.casefold()).strip("-")
    if len(tag) > TAG_MAX:
        cut = tag[:TAG_MAX]
        tag = cut.rsplit("-", 1)[0] if "-" in cut else cut
    return tag or None


def filter_number(literal: Any) -> int | None:
    if isinstance(literal, bool):
        return None
    if isinstance(literal, int):
        return literal
    if isinstance(literal, float) and literal.is_integer():
        return int(literal)
    m = _FILTER_NUMBER.fullmatch(str(literal or "").strip())
    return int(m.group(1)) if m else None


def history_words(literal: str) -> str | None:
    """The file-name token in words, nothing interpreted: ``after1500Cycling`` -> ``after 1500 cycling``."""
    m = _HISTORY.fullmatch(str(literal or "").strip())
    if not m:
        return None
    what = m.group("what").strip("_- ")
    how = {"cv": "CV", "cycles": "cycles", "cycle": "cycle"}.get(m.group("how").casefold(), "cycling")
    return " ".join(x for x in (m.group("side").casefold(), what, how) if x)


# --- C6: what the number in a cycling token is ------------------------------------------------------------------
#
# The number in `after1200Cycling` was split into words and never interpreted ("after 1200 cycling"), which reads like
# a cycle count. A re-read of a real beamtime found it is the cycling's upper potential limit in mV (the logbook's
# activation CVs run to 1.2 V and then 1.5 V; `after1200mVCycling` writes the unit; the Notes say "After 1200mV CV").
# So the number is worded as a potential limit WHERE THE FILES SAY SO: the token writes the unit, another cycling token
# of the beamtime writes that number with mV, or a logbook note writes it with mV beside "cycling" or "CV". It is
# worded as cycles where a note writes that number of cycles, and stays neutral where nothing says which (or both do).
# Never a cycle count by default. Slice 5d (28 Nov 2026, finding 12) narrows the WORDING: a unit goes into the words
# only where the token itself writes it; another file name or a logbook note that writes the number with a unit is
# shown in the question's why (the token's own words proposed), so the scientist says which.
# Only the proposal's wording and its question's text change: the question id is the
# token's partition, as before, and nothing is recorded until the scientist confirms or corrects it.

_UNIT_IN_TOKEN = re.compile(r"^(?P<n>\d+(?:[.p]\d+)?)\s*(?P<u>mv|v)$", re.IGNORECASE)
_BARE_NUMBER = re.compile(r"^\d+$")
_NOTE_MV = re.compile(
    r"(?P<n>\d+(?:\.\d+)?)\s*(?P<u>mV|V)\b[\s-]*(?:CVs?|cycl\w*|activation)"
    r"|(?:cycl\w*|CVs?)\b[^.\n]{0,24}?\b(?:to|up\s+to|until)\s+(?P<n2>\d+(?:\.\d+)?)\s*(?P<u2>mV|V)\b",
    re.IGNORECASE)
_NOTE_CYCLES = re.compile(r"\b(?P<n>\d+)\s*(?:x\s*)?cycles\b", re.IGNORECASE)


def _millivolts(number: str, unit: str) -> int | None:
    try:
        value = float(number.replace("p", ".").replace("P", "."))
    except ValueError:
        return None
    mv = value if unit.casefold() == "mv" else value * 1000
    return int(round(mv)) if mv > 0 else None


def cycling_number_index(bundle: Mapping) -> dict[str, dict[int, list[str]]]:
    """``{"mV": {n: [where]}, "cycles": {n: [where]}}``: where this beamtime's files say what a cycling number is —
    another cycling token that writes ``n`` with its unit (``after1200mVCycling``), or a logbook note (a Data Quality
    Note's text) that writes ``n mV`` beside "cycling"/"CV", or ``n cycles``."""
    out: dict[str, dict[int, list[str]]] = {"mV": {}, "cycles": {}}
    from . import grouping as G

    for r in bundle.get("runs") or ():
        for t in G._stem_tokens(PurePosixPath(str(r.get("stem") or "")).name):
            m = _HISTORY.fullmatch(t)
            u = _UNIT_IN_TOKEN.fullmatch(m.group("what").strip("_- ")) if m else None
            if u and (mv := _millivolts(u.group("n"), u.group("u"))):
                where = f"the file name token {t!r}"
                if where not in out["mV"].setdefault(mv, []):
                    out["mV"][mv].append(where)
    for n in bundle.get("data_quality_notes") or ():
        text = str(n.get("text") or "")
        flat = " ".join(text.split())  # a multi-line Notes cell, quoted on one line
        quote = flat if len(flat) <= 80 else flat[:79] + "…"
        for m in _NOTE_MV.finditer(text):
            mv = _millivolts(m.group("n") or m.group("n2"), m.group("u") or m.group("u2"))
            if mv:
                out["mV"].setdefault(mv, []).append(f"the logbook note {quote!r} ({n.get('locator')})")
        for m in _NOTE_CYCLES.finditer(text):
            out["cycles"].setdefault(int(m.group("n")), []).append(f"the logbook note {quote!r} ({n.get('locator')})")
    return out


def history_reading(literal: str, index: Mapping[str, Mapping[int, Sequence[str]]] | None = None) -> tuple[str, str] | None:
    """``(wording, why)`` of a cycling token: the number as an upper potential limit in mV where the token itself
    writes the unit, else the token split into words (:func:`history_words`), with the reason in a sentence; where
    another file name or a logbook note writes the number with a unit (:func:`cycling_number_index`) the why names it
    and asks which (slice 5d, finding 12). ``None``: not a cycling token."""
    words = history_words(literal)
    if words is None:
        return None
    m = _HISTORY.fullmatch(str(literal).strip())
    what = m.group("what").strip("_- ")
    side = m.group("side").casefold()
    index = index or {"mV": {}, "cycles": {}}
    unit = _UNIT_IN_TOKEN.fullmatch(what)
    if unit and (mv := _millivolts(unit.group("n"), unit.group("u"))):
        return (f"{side} cycling up to {mv} mV",
                f"The token writes the unit itself, so its number is the cycling's upper potential limit ({mv} mV), "
                "not a cycle count.")
    if not _BARE_NUMBER.fullmatch(what):
        return words, ("It only splits the file-name token into words" + (
            f" ({what!r} names a stage, not a quantity)." if what else "."))
    n = int(what)
    mv_where, cycles_where = list(index["mV"].get(n) or ()), list(index["cycles"].get(n) or ())
    # slice 5d (finding 12): the wording names a unit ONLY when the token itself writes it (above). Where another file
    # name or a logbook note writes the same number with a unit, the proposal keeps the token's own words and the why
    # shows that line, so the scientist says which: a unit the token does not carry is never put in its words
    if mv_where and not cycles_where:
        return words, (f"It only splits the file-name token into words: the token writes no unit. "
                       + "; ".join(mv_where[:3]) + f" write{'s' if len(mv_where) == 1 else ''} {n} with mV, so {n} may "
                       "be the cycling's upper potential limit in mV rather than a cycle count; say which.")
    if cycles_where and not mv_where:
        return words, (f"It only splits the file-name token into words: the token writes no unit. "
                       + "; ".join(cycles_where[:3]) + f" write{'s' if len(cycles_where) == 1 else ''} {n} cycles, so "
                       f"{n} may be a number of cycles; say which.")
    if mv_where and cycles_where:
        return words, (f"The files say both: {n} mV ({'; '.join(mv_where[:2])}) and {n} cycles "
                       f"({'; '.join(cycles_where[:2])}), so the number is left as written; say which.")
    return words, (f"It only splits the file-name token into words: nothing in this beamtime's files says whether {n} "
                   "is a potential limit or a number of cycles, so say which.")


# --- 1.30.0: a bare number read by the beamtime's other written forms of it (one-sided evidence, yellow) -------------
#
# The owner's rule (DEC-106): resolve by common sense, yellow; ask only what is evenly split. A bare number
# (``after1500Cycling``) is asked because the token does not say mV or cycles. When EVERY other written form of the same
# number in this beamtime says which (another run's name ``after1500mVCycling``, a logbook note "After 1500mV CV") and
# NONE says the other or writes it bare beside cycling, the evidence is one-sided, not split: the history fills, yellow,
# with that reading (:data:`EVIDENCE_RULE_ID`), the token and the supporting lines as its witnesses. Mixed evidence, a
# second bare form, or no supporting line at all: asked, as before. :func:`history_reading` (the question's words) is
# unchanged.

EVIDENCE_RULE_ID = "isaac.fill.condition_label_by_evidence.v1"
#: 1.31.0 (loop 2): the filter a disagreement's I0 count rate settles (``common_sense.filter_rate_rule``), yellow
FILTER_RATE_RULE_ID = "isaac.fill.filter_by_i0_rate.v1"
#: a number written as a COUNT of cycles: "1500 cycles", "1500 CV cycles", "1500 x cycles", "x1500", "1500x", "1500 times"
_COUNT_FORMS = re.compile(r"\b(?P<n>\d+)\s*(?:x\s*)?(?:CVs?\s*)?(?:cycles?|times)\b|\bx\s*(?P<n2>\d+)\b|\b(?P<n3>\d+)\s*x\b",
                          re.IGNORECASE)
#: a number written beside cycling or a CV with NO unit ("after 1500 CV", "1500 cycling"): it says neither
#: cycling or a CV beside a count: the word itself, or a sweep rate ("x1500 at 50 mV/s" is 1500 CV sweeps)
_CYCLING_NEAR = re.compile(r"(?i)cycl|\bCVs?\b|\bsweeps?\b|m?V\s*/\s*s\b|m?V\s*s\s*-\s*1\b")
_NEAR_CHARS = 40
_BARE_FORMS = re.compile(r"\b(?P<n>\d+)\s*(?:CVs?|cycl\w*)\b", re.IGNORECASE)
_QUOTE_MAX = 300


def number_evidence(bundle: Mapping) -> dict[int, dict[str, list[dict]]]:
    """``{n: {"mV": [...], "count": [...], "bare": [...]}}``: every written form of a cycling number in this beamtime,
    each ``{file, locator, quote, where, canon}``: a run's cycling token that writes ``n`` with its unit (mV), as cycles
    (``after100Cycles``: a count) or bare (``canon`` its case-folded token, so a run's own token is never its own
    evidence); a logbook note (a Data Quality Note's text) that writes ``n mV`` (or V) beside cycling or a CV
    (:data:`_NOTE_MV`, as :func:`cycling_number_index` reads it), ``n`` as a count (:data:`_COUNT_FORMS`), or ``n``
    bare beside cycling or a CV (:data:`_BARE_FORMS`)."""
    from . import grouping as G

    out: dict[int, dict[str, list[dict]]] = {}

    def add(n: int | None, kind: str, row: dict) -> None:
        if n is None:
            return
        rows = out.setdefault(n, {"mV": [], "count": [], "bare": []})[kind]
        if all((r["file"], r["locator"], r["quote"]) != (row["file"], row["locator"], row["quote"]) for r in rows):
            rows.append(row)

    for r in bundle.get("runs") or ():
        stem = PurePosixPath(str(r.get("stem") or "")).name
        for t in G._stem_tokens(stem):
            m = _HISTORY.fullmatch(t)
            if not m:
                continue
            what = m.group("what").strip("_- ")
            row = {"file": stem, "locator": "file name", "quote": t, "where": f"the file name token {t!r} ({stem})",
                   "canon": t.casefold()}
            u = _UNIT_IN_TOKEN.fullmatch(what)
            if u:
                add(_millivolts(u.group("n"), u.group("u")), "mV", row)
            elif _BARE_NUMBER.fullmatch(what):
                add(int(what), "count" if m.group("how").casefold() in ("cycles", "cycle") else "bare", row)
    path_of = {s.get("source_id"): s.get("relative_path") for s in bundle.get("sources") or ()}
    for n in bundle.get("data_quality_notes") or ():
        text = str(n.get("text") or "")
        flat = " ".join(text.split())
        quote = flat if len(flat) <= _QUOTE_MAX else flat[:_QUOTE_MAX - 1] + "…"
        short = flat if len(flat) <= 80 else flat[:79] + "…"
        file = path_of.get(n.get("source_id")) or "(the logbook)"
        row = {"file": file, "locator": n.get("locator"), "quote": quote, "canon": None,
               "where": f"the logbook note {short!r} ({file}" + (f", {n.get('locator')})" if n.get("locator") else ")")}
        for m in _NOTE_MV.finditer(text):
            add(_millivolts(m.group("n") or m.group("n2"), m.group("u") or m.group("u2")), "mV", row)
        counted = set()
        for m in _COUNT_FORMS.finditer(text):
            g = next(k for k in ("n", "n2", "n3") if m.group(k))
            counted.add(m.start(g))
            # review of loop 1: "500 times", "x500", "500x" count cycles only beside cycling or a CV ("scanned 500
            # times" is no cycle count); "500 cycles" says so itself
            if not re.search(r"(?i)cycle", m.group(0)) and not _CYCLING_NEAR.search(
                    text[max(0, m.start() - _NEAR_CHARS):m.end() + _NEAR_CHARS]):
                continue
            add(int(m.group(g)), "count", row)
        for m in _BARE_FORMS.finditer(text):
            if m.start("n") not in counted:  # "1500 CV cycles" is a count, not also a bare form
                add(int(m.group("n")), "bare", row)
    return out


def history_by_evidence(literal: str, evidence: Mapping[int, Mapping[str, Sequence[Mapping]]]) -> dict | None:
    """``{wording, kind, why, lines}`` of a BARE-number cycling token that every other written form of its number in
    this beamtime reads ONE way (:func:`number_evidence`): all with mV, none as a count and none bare -> "<side>
    cycling up to <n> mV"; all as a count, none with mV and none bare -> "<side> <n> cycles". ``None`` otherwise: a
    token that is no bare number (:func:`history_reading` words it), no other form at all, or forms that disagree."""
    m = _HISTORY.fullmatch(str(literal or "").strip())
    if m is None or not _BARE_NUMBER.fullmatch(m.group("what").strip("_- ")):
        return None
    n, side, canon = int(m.group("what").strip("_- ")), m.group("side").casefold(), str(literal).strip().casefold()
    forms = evidence.get(n) or {}
    mv = list(forms.get("mV") or ())
    count = [r for r in forms.get("count") or () if r.get("canon") != canon]
    bare = [r for r in forms.get("bare") or () if r.get("canon") != canon]
    if bare or (mv and count) or not (mv or count):
        return None
    lines = (mv or count)[:NAMED]
    where = "; ".join(r["where"] for r in lines[:3]) + (f"; and {len(lines) - 3} more" if len(lines) > 3 else "")
    if mv:
        return {"kind": "mV", "wording": f"{side} cycling up to {n} mV", "lines": lines,
                "why": (f"Your file name says {literal!r}, with no unit; every other place this beamtime writes {n} "
                        f"beside cycling writes it with mV ({where}), and none writes it as a number of cycles, so it "
                        f"is read as cycling up to {n} mV ({EVIDENCE_RULE_ID}, yellow).")}
    return {"kind": "cycles", "wording": f"{side} {n} cycles", "lines": lines,
            "why": (f"Your file name says {literal!r}, with no unit; every other place this beamtime writes {n} beside "
                    f"cycling writes it as a number of cycles ({where}), and none writes it with mV, so it is read as "
                    f"{n} cycles ({EVIDENCE_RULE_ID}, yellow).")}


# --- 1.32.0 (loop 3 of the 2 Dec 2026 audit): the history the run's OWN logbook step row words -------------------------
#
# Measured on a real beamtime: runs named ``after1stCycling_..._step05`` and ``after2ndCycling_..._step07`` whose sample's
# logbook section has one row per step (Step 5 ... Step 12, File Number empty) saying "(after 1200mV cycling)" and
# "(after 1500mV cycling)". The file name's stage word says which cycling only by its order; the row says what it was.
# Where ONE row of the run's own sample section names the step its file name carries and states the cycling once with a
# unit on the token's own side, the history is worded from the row (:data:`STEP_ROW_RULE_ID`, yellow), the row quoted
# as its witness. Anything less certain (no such row, two rows, a row naming another run, two cyclings, another side,
# no unit) leaves the history proposed and filled exactly as before.

STEP_ROW_RULE_ID = "isaac.fill.condition_label_by_step_row.v1"
_STEP_TOKEN = re.compile(r"(?i)step0*(\d+)")
#: the cycling a row states WITH a unit, on its side: "after 1200mV cycling", "after 1.5 V CV", "after cycling up to 1500 mV"
_ROW_CYCLING = re.compile(
    r"(?i)\b(?P<side>before|after)\s+(?:(?P<n>\d+(?:\.\d+)?)\s*(?P<u>mV|V)\b[\s-]*(?:CVs?|cycl\w*)\b"
    r"|(?:cycl\w*|CVs?)\s+(?:up\s+)?to\s+(?P<n2>\d+(?:\.\d+)?)\s*(?P<u2>mV|V)\b)")
#: every side a row writes beside cycling or a CV, a unit or not ("before cycling", "after 1200mV cycling")
_ROW_SIDES = re.compile(r"(?i)\b(before|after)\b(?:[^()\n.;]|(?<=\d)\.(?=\d)){0,24}?(?:cycl\w*|\bCVs?\b)")
#: review of loop 3: every mention of cycling or a CV, side word or not ("after 1200mV cycling and 1500mV cycling",
#: "then cycled to 1500mV"), and every potential written right beside one ("1200mV cycling", "cycling to 1500 mV"): a
#: row naming two of either states no ONE cycling. A set-point elsewhere in the row ("Sets the working potential to
#: 0.85 V vs reference (after 1200mV cycling)") is no cycling's potential.
_ROW_CYCLING_WORDS = re.compile(r"(?i)cycl\w*|\bCVs?\b")
_ROW_CYCLING_POTENTIALS = (
    re.compile(r"(?i)(?<![\w.])(?P<n>\d+(?:\.\d+)?)\s*(?P<u>mV|V)\b[\s-]*(?:CVs?\b|cycl\w*)"),
    re.compile(r"(?i)(?:cycl\w*|\bCVs?\b)\s+(?:(?:up|again)\s+)*to\s+(?P<n>\d+(?:\.\d+)?)\s*(?P<u>mV|V)\b"))


def _row_cycling(text: str) -> tuple[str, int] | None:
    """``(side, mV)`` of the ONE cycling a logbook row states with a unit, else ``None`` (none, two, or a side another
    mention of cycling in the row contradicts)."""
    got = set()
    for m in _ROW_CYCLING.finditer(text):
        mv = _millivolts(m.group("n") or m.group("n2"), m.group("u") or m.group("u2"))
        if mv is None:
            return None
        got.add((m.group("side").casefold(), mv))
    sides = {m.group(1).casefold() for m in _ROW_SIDES.finditer(text)}
    if len(got) != 1 or sides != {next(iter(got))[0]}:
        return None
    potentials = {_millivolts(m.group("n"), m.group("u")) for pattern in _ROW_CYCLING_POTENTIALS
                  for m in pattern.finditer(text)}
    if len(potentials) != 1 or len(_ROW_CYCLING_WORDS.findall(text)) != 1:
        return None  # review of loop 3: a second cycling or potential with no side word of its own
    return next(iter(got))


def step_row_index(bundle: Mapping) -> dict[str, dict]:
    """``{run id: {step, side, mv, row, heading}}``: the ONE logbook Step row (``experiment.logbook_step_rows``, 1.32.0)
    of the run's own sample section that names the step its file name carries, where that row states the cycling once
    with a unit (:func:`_row_cycling`). The run's section is the one heading, over every logbook of the bundle, whose
    number is the run's sample number (its ``group_token``) and whose sample codes its file name carries, and every File
    Number row there names runs of that sample only. Refused for the run (absent): no or several step tokens in its
    name, no or several such sections, no or several rows of that step there, a row naming another run's file number,
    another row naming the run's own, or a row that states no cycling, or two, with a unit."""
    from . import grouping as G
    from .reading_tie import heading_codes, label_key

    exp = bundle.get("experiment") or {}
    rows = [r for r in exp.get("logbook_step_rows") or () if isinstance(r, Mapping) and isinstance(r.get("step"), int)
            and isinstance(r.get("line"), int)]
    if not rows:
        return {}
    heads: list[tuple[Any, int, int | None, str]] = []  # (source, heading line, next heading line, text)
    for sec in exp.get("logbook_sections") or ():
        hs = sorted((h["line"], str(h.get("text") or "")) for h in sec.get("headings") or ()
                    if isinstance(h, Mapping) and isinstance(h.get("line"), int))
        for k, (line, text) in enumerate(hs):
            heads.append((sec.get("source_id"), line, hs[k + 1][0] if k + 1 < len(hs) else None, text))

    def section_of(r: Mapping):
        for h in heads:
            if h[0] == r.get("source_id") and h[1] < r["line"] and (h[2] is None or r["line"] < h[2]):
                return h
        return None

    rows_in: dict[tuple, list[Mapping]] = {}
    for r in rows:
        h = section_of(r)
        if h is not None:
            rows_in.setdefault(h[:2], []).append(r)
    runs = [r for r in bundle.get("runs") or () if isinstance(r, Mapping)]
    sample_of_number: dict[int, set] = {}
    for r in runs:
        if isinstance(r.get("legacy_number"), int):
            sample_of_number.setdefault(r["legacy_number"], set()).add(B.sample_token_number(r.get("group_token")))
    out: dict[str, dict] = {}
    for run in runs:
        stem = PurePosixPath(str(run.get("stem") or "")).name
        tokens = G._stem_tokens(stem)
        steps = {int(m.group(1)) for t in tokens if (m := _STEP_TOKEN.fullmatch(t))}
        number = B.sample_token_number(run.get("group_token"))
        if len(steps) != 1 or len([t for t in tokens if _STEP_TOKEN.fullmatch(t)]) != 1 or number is None:
            continue
        step, codes = next(iter(steps)), {label_key(t) for t in tokens}
        mine = [h for h in heads if B.heading_sample_number(h[3]) == number and heading_codes(h[3]) <= codes]
        if len(mine) != 1:
            continue
        head = mine[0]
        here = rows_in.get(head[:2]) or []
        if any(r.get("file_number") is not None and sample_of_number.get(r["file_number"], {number}) != {number}
               for r in here):
            continue  # a row of this section names another sample's run: not this sample's section
        named = [r for r in here if r["step"] == step]
        legacy = run.get("legacy_number")
        if len(named) != 1 or (named[0].get("file_number") is not None and named[0]["file_number"] != legacy):
            continue
        if isinstance(legacy, int) and any(r is not named[0] and r.get("file_number") == legacy for r in rows):
            continue
        said = _row_cycling(str(named[0].get("text") or ""))
        if said is None:
            continue
        out[str(run.get("run_id"))] = {"step": step, "side": said[0], "mv": said[1], "row": dict(named[0]),
                                       "heading": head[3]}
    return out


def history_by_step_row(literal: str, run_ids: Sequence[str], index: Mapping[str, Mapping]) -> dict | None:
    """``{wording, why, line}`` of a cycling token whose every run reads ONE cycling from its own step row
    (:func:`step_row_index`) on the token's side: a stage word (``after1stCycling``) or a bare number the row writes
    with its unit (``after1200Cycling``, the row 1200 mV). ``None`` otherwise, and for a token that writes its unit."""
    m = _HISTORY.fullmatch(str(literal or "").strip())
    if m is None or history_words(literal) is None or not run_ids:
        return None
    what, side = m.group("what").strip("_- "), m.group("side").casefold()
    if _UNIT_IN_TOKEN.fullmatch(what):
        return None  # the token writes its unit itself: it settles its own wording
    hits = [index.get(str(r)) for r in run_ids]
    if any(h is None for h in hits) or len({(h["side"], h["mv"]) for h in hits}) != 1 or hits[0]["side"] != side:
        return None
    mv = hits[0]["mv"]
    if _BARE_NUMBER.fullmatch(what) and int(what) != mv:
        return None
    row = hits[0]["row"]
    # the quote is the cell that states the cycling, as written, at its own line (1.32.0 ``cells``); else the row's text
    cell = next((c for c in row.get("cells") or () if isinstance(c, Mapping) and _ROW_CYCLING.search(str(c.get("text")))),
                None)
    text = str(cell["text"]) if cell else " ".join(str(row.get("text") or "").split())
    quote = text if len(text) <= _QUOTE_MAX else text[:_QUOTE_MAX - 1] + "…"
    at = cell.get("line") if cell and isinstance(cell.get("line"), int) else row.get("line")
    locator = f"line {at} {row.get('locator')} (Step {hits[0]['step']})"
    steps = sorted({h["step"] for h in hits})
    wording = f"{side} cycling up to {mv} mV"
    return {"wording": wording, "steps": steps, "heading": hits[0]["heading"],
            "line": {"file": row.get("relative_path") or "(the logbook)", "locator": locator, "quote": quote},
            "why": (f"Your file name says {literal!r} and step {', '.join(map(str, steps))}; the logbook row for that "
                    f"step in {hits[0]['heading']!r} ({row.get('relative_path') or 'the logbook'}, {locator}) says "
                    f"{quote!r}, so it is read as {wording} ({STEP_ROW_RULE_ID}, yellow).")}


def history_settled(literal: str) -> bool:
    """1.30.0: whether the token settles its own wording, by :func:`history_reading`'s own test: every reading of a
    token whose number is BARE (``after1500Cycling``) ends "say which" (mV or cycles is the scientist's call, whatever
    another line writes), so it is asked, never filled; a stage word (``beforeCycling``, ``after1stCycling``) or a
    number written with its unit (``after1500mVCycling``) is settled by the token itself."""
    m = _HISTORY.fullmatch(str(literal or "").strip())
    if m is None or history_words(literal) is None:
        return False
    return not _BARE_NUMBER.fullmatch(m.group("what").strip("_- "))


def _own_name(e: Mapping, stem: str) -> bool:
    return (str(e.get("locator") or "").startswith("filename token")
            and PurePosixPath(str(e.get("relative_path") or "")).name == stem)


def _part(g: Mapping, category: str) -> Mapping:
    """One category of a group's basis, or ``{}`` (a hand-made basis may hold anything)."""
    basis = g.get("basis")
    part = basis.get(category) if isinstance(basis, Mapping) else None
    return part if isinstance(part, Mapping) else {}


def _basis(g: Mapping, category: str, key: str) -> Mapping | None:
    r = _part(g, category).get(key)
    return r if isinstance(r, Mapping) and r.get("kind") != "conflicting" else None


def _values(r: Mapping | None) -> list:
    if r is None:
        return []
    v = r.get("value")
    return list(v) if isinstance(v, list) else [v]


def _grouping_position(stem: str, locator_index: int, char_start: int | None) -> int:
    """The 1-based position grouping gives the token at ``char_start`` (``grouping._stem_tokens``: the positions a
    ``set_counter_positions`` answer names). The engine's own token index is the fallback."""
    from . import grouping as G

    if char_start is None:
        return locator_index + 1
    marked = G._SIGN.sub("\x00", str(stem))  # one character for one: offsets unchanged
    for n, m in enumerate(re.finditer(r"[^_\-\s.]+", marked), start=1):
        if m.start() <= char_start < m.end():
            return n
    return locator_index + 1


def _normalised(g: Mapping, *, drop: Sequence[str] = ()) -> dict:
    """The group's basis as conditions are COMPARED: each reading through ``grouping._comparable``, a filter through
    :func:`filter_number` (``10`` and ``filter10`` state one filter), without ``drop``."""
    from . import grouping as G

    out: dict[str, Any] = {}
    basis = g.get("basis") if isinstance(g.get("basis"), Mapping) else {}
    for category in sorted(basis):
        part = basis.get(category)
        if not isinstance(part, Mapping):
            out[category] = json.dumps(part, sort_keys=True, default=str)
            continue
        for key in sorted(part):
            if key in drop:
                continue
            r = part[key]
            if not isinstance(r, Mapping) or "kind" not in r:
                out[f"{category}.{key}"] = json.dumps(r, sort_keys=True, default=str)
            elif key == "filter" and r.get("kind") != "conflicting" and len(nums := {filter_number(v) for v in _values(r)}) == 1 \
                    and None not in nums:
                out[f"{category}.{key}"] = f"filter:{next(iter(nums))}"
            else:
                out[f"{category}.{key}"] = G._comparable(r)
    return out


def _where(locator: Any) -> str:
    """Where a reading was read, in a few words: ``file name``, ``scan header, scan 10``, or the locator itself."""
    loc = str(locator or "")
    if loc.startswith("filename"):
        return "file name"
    if "header" in loc:
        scan = re.search(r"\(scan (\d+)\)", loc)
        return "scan header" + (f", scan {scan.group(1)}" if scan else "")
    return loc


def readings_text(readings: Sequence[Mapping]) -> str:
    """``15 (SYN_1, scan header, scan 10); 20 (SYN_1, file name)``: each competing reading with its file."""
    return "; ".join(f"{r.get('value')} ({r.get('file')}" + (f", {r['where']}" if r.get("where") else "") + ")"
                     for r in readings)


class _Ctx:
    """What the bundle's decisions say, read once per proposal: the label answers, the electrode position a scientist
    gave, the counter answers, and the scientist's answers to disagreements on the readings a label is proposed from."""

    def __init__(self, bundle: Mapping):
        from . import grouping as G

        self.decisions = B._decisions_by_target(bundle.get("scientist_decisions") or ())
        self.slots = _slot_index(bundle)
        counter = G.counter_positions_in_force(bundle)  # slice 5f: or the counter deduced from a file sequence
        self.counter = counter
        self.cpos = list((counter or {}).get("positions") or ())
        self.exempt = (G.last_counter_exempt(r.get("stem") or "" for r in bundle.get("runs") or ())
                       if G.LAST_POSITION in self.cpos else frozenset())
        self.said_not = B.not_counter_positions(bundle)
        d = _answered(self.slots.get((POSITION_PATH, None)), self.decisions)
        #: ``(position or None for "no number is the electrode", decision)`` or ``None`` while unanswered
        self.position = ((None if d.get("decision") == "reject" else _as_position(d.get("value"))), d) if d else None
        self.conflicts: dict[tuple[str, str], list[Mapping]] = {}
        #: r9 MED: the disagreements on a run's file-creation instant (#E), by the candidate they are about
        self.start_conflicts: dict[str, list[Mapping]] = {}
        for cf in bundle.get("conflicts") or ():
            key = str(cf.get("engine_conflict_id") or "").rsplit("::", 1)[-1]
            if key in POINT_KEYS:
                for rid in cf.get("run_ids") or ():
                    self.conflicts.setdefault((rid, key), []).append(cf)
            elif key == START_KEY and cf.get("candidate_id"):
                self.start_conflicts.setdefault(str(cf["candidate_id"]), []).append(cf)
        #: r9 MED: a run's own start-time slot (no file states one), where a scientist may give it
        self.start_slots = {m.get("run_id"): m for m in bundle.get("missing_values") or ()
                            if m.get("target_field_path") == START_PATH and m.get("run_id") and not is_label_slot(m)}
        self.bundle = bundle

    def answer(self, path: str, rid: Any) -> Mapping | None:
        return _answered(self.slots.get((path, rid)), self.decisions)

    def group_answer(self, path: str, runs: Sequence[str]) -> Any:
        """The one value every run of a group holds a (non-reject) answer for at ``path``, else ``None``."""
        got = set()
        for rid in runs:
            d = self.answer(path, rid)
            if d is None or d.get("decision") == "reject":
                return None
            got.add(json.dumps(d.get("value"), sort_keys=True))
        return json.loads(next(iter(got))) if len(got) == 1 else None

    def counted(self, stem: str) -> set[int]:
        from . import grouping as G

        pos = G.stem_counter_positions(stem, self.cpos, self.exempt)
        out = {p for p in pos if p != G.LAST_POSITION}
        if G.LAST_POSITION in pos:
            out.add(len(G._stem_tokens(stem)))
        return out

    def choice(self, cf: Mapping) -> tuple[Any, Mapping] | None:
        """``(value, decision)`` a scientist chose for disagreement ``cf`` (``confirm``/``correct``), or ``None``."""
        d = self.decisions.get(("conflict", cf.get("conflict_id")))
        if d is None or d.get("decision") not in ("confirm", "correct"):
            return None
        v = d.get("value")
        if v is None and isinstance(d.get("chosen_reading_index"), int):
            rs = cf.get("readings") or ()
            v = rs[d["chosen_reading_index"]].get("value") if 0 <= d["chosen_reading_index"] < len(rs) else None
        return (v, d) if v not in (None, "") else None

    def rate(self, cf: Mapping) -> dict | None:
        """1.31.0 (loop 2): :func:`common_sense.filter_rate_rule` for filter disagreement ``cf``, read once per context;
        ``None`` when the scientist decided anything on it (any decision, a reject or defer included, is theirs), when
        no processed curve reads an I0 count rate, or when the rule refuses."""
        if self.decisions.get(("conflict", cf.get("conflict_id"))) is not None:
            return None
        if not hasattr(self, "_rates"):
            self._rates: dict = {}
            self._rate_view = None
            if any(isinstance(r, Mapping) and (r.get("acquisition") or {}).get("scans")
                   for r in self.bundle.get("processing_results") or ()):
                from . import common_sense as CS

                self._rate_view = CS.measured_view(self.bundle)
                self._rate_clusters = CS.filter_rate_clusters(self.bundle, self._rate_view)
        if self._rate_view is None:
            return None
        key = cf.get("conflict_id")
        if key not in self._rates:
            from . import common_sense as CS

            self._rates[key] = CS.filter_rate_rule(self.bundle, cf, view=self._rate_view, clusters=self._rate_clusters)
        return self._rates[key]

    def readings(self, runs: Sequence[str], key: str) -> list[dict]:
        """Each competing reading of ``key`` the disagreements on ``runs`` hold, with its first file."""
        out, seen = [], set()
        for rid in runs:
            for cf in self.conflicts.get((rid, key), ()):
                for r in cf.get("readings") or ():
                    w = next(iter(r.get("witnesses") or ()), None) or {}
                    row = {"value": r.get("value"), "file": w.get("relative_path"), "where": _where(w.get("locator")),
                           "conflict_id": cf.get("conflict_id")}
                    if (row["value"], row["file"]) not in seen:
                        seen.add((row["value"], row["file"]))
                        out.append(row)
        return out


class _Facts:
    """What one live group's basis and runs state, read once."""

    __slots__ = ("gid", "runs", "keys", "electrode", "position", "sample", "names", "names_said", "filter", "filter_said",
                 "filter_from", "history", "history_canon", "why_not", "readings", "decided", "run_interval",
                 "time_interval", "loose_key", "full_key", "stems", "sid", "ident", "stage", "stage_from",
                 "position_unsettled", "set_aside_at", "role", "time_why", "time_questions", "time_answers",
                 "filter_overruled", "filter_by_rate")

    def __init__(self, gid: str):
        self.gid = gid
        self.runs: list[str] = []
        self.keys: list[str] = []
        self.stems: list[str] = []
        self.electrode = self.position = self.sample = self.filter = self.history = self.history_canon = None
        self.names: set[str] = set()
        self.names_said: list[str] = []
        self.filter_said: list[str] = []
        self.why_not: dict[str, str] = {}
        self.readings: dict[str, list[dict]] = {}
        self.decided: dict[str, list[str]] = {}  # label -> the conflict decisions that settled its reading
        self.run_interval = self.time_interval = self.loose_key = self.full_key = None
        self.sid = self.ident = self.stage = self.stage_from = None
        self.filter_from: set[str] = set()
        #: review of #352, finding 4: the file-name filter(s) a standing rule outranked for this group, and the rule
        self.filter_overruled: dict | None = None
        #: 1.31.0 (loop 2): the filter disagreements of the group the I0 count rate settled (common_sense.filter_rate_rule)
        self.filter_by_rate: list[dict] = []
        self.position_unsettled = False
        self.set_aside_at: tuple[int, str] | None = None  # the position and token the grouping set aside
        self.role: str | None = None
        #: r9 MED: why the group has no one start instant (a sentence per run), the start-time questions that would
        #: settle it, and the scientist's start-time answers its instants come from
        self.time_why: list[str] = []
        self.time_questions: list[str] = []
        self.time_answers: list[str] = []


def _token_at(stem: str, char_start: int | None, char_end: int | None) -> str | None:
    if char_start is None or char_end is None:
        return None
    tok = str(stem)[char_start:char_end]
    return tok or None


def _settled_by_answers(ctx: _Ctx, f: _Facts, key: str) -> tuple[list[tuple[str, Any, Mapping, Mapping]], bool]:
    """For each run of ``f`` with a disagreement on ``key``, ``(run, value chosen, decision, conflict)``; and whether
    every such disagreement holds a scientist's choice (no run of the group has one: ``([], False)``)."""
    got, every, seen = [], True, False
    for rid in f.runs:
        for cf in ctx.conflicts.get((rid, key), ()):
            seen = True
            ch = ctx.choice(cf)
            if ch is None:
                every = False
            else:
                got.append((rid, ch[0], ch[1], cf))
    return got, (every and seen)


def _facts(bundle: Mapping, groups: Sequence[Mapping], ctx: _Ctx | None = None) -> list[_Facts]:
    from . import grouping as G

    ctx = ctx or _Ctx(bundle)
    runs_by_key = {r["run_key"]: r for r in bundle.get("runs") or ()}
    cands = {c["candidate_id"]: c for c in bundle.get("candidates") or ()}
    context = B.context_run_ids(bundle)
    # the group each run is in, as the questions scope a disagreement (its stored first run's group: the id never moves)
    group_of: dict[str, str] = {}
    for g in groups:
        for k in g.get("member_run_keys") or ():
            if (run := runs_by_key.get(k)) is not None:
                group_of.setdefault(run["run_id"], g["group_id"])
    out: list[_Facts] = []
    for g in groups:
        f = _Facts(g["group_id"])
        f.role = g.get("role")
        own: dict[str, dict[str, list]] = {}
        for k in g.get("member_run_keys") or ():
            run = runs_by_key.get(k)
            if run is None or run["run_id"] in context:
                continue
            f.runs.append(run["run_id"])
            f.keys.append(k)
            f.stems.append(str(run.get("stem") or ""))
            mine = own.setdefault(run["run_id"], {})
            for cid in run.get("candidate_ids") or ():
                c = cands.get(cid)
                if c is not None and c.get("statement_key"):
                    mine.setdefault(c["statement_key"], []).append(c)
        if not f.runs:
            continue
        stem_of = dict(zip(f.runs, f.stems))

        def written(key: str) -> list[str]:
            # the literal each measured run's OWN candidates hold for ``key`` (first observed literal)
            got = []
            for rid in f.runs:
                for c in own.get(rid, {}).get(key, ()):
                    if c.get("observed_literals"):
                        got.append(str(c["observed_literals"][0]))
            return got

        names = {x for x in written("sample_name")}
        f.names = {n.casefold() for n in names}
        f.names_said = sorted(names)
        one_name = sorted(names)[0] if len(f.names) == 1 else None
        _electrode(ctx, f, g, own, stem_of, written, one_name)
        _filter(ctx, f, g, own, written)
        _history(ctx, f, g, own, stem_of)
        # THE STAGE (for follows): the scientist's own history answer, else the file-name token
        typed = ctx.group_answer(HISTORY_PATH, f.runs)
        if isinstance(typed, str):
            f.stage, f.stage_from = typed.casefold(), "answer"
        elif f.history_canon is not None:
            f.stage, f.stage_from = f.history_canon, "file name"
        f.sid = ctx.group_answer(SAMPLE_ID_PATH, f.runs)
        # THE ORDER: run numbers, and the instants the files state (#E): a chain uses the first that orders it
        nums = [runs_by_key[k].get("legacy_number") for k in f.keys]
        if all(isinstance(n, int) and not isinstance(n, bool) for n in nums):
            f.run_interval = (min(nums), max(nums))
        epochs = [_start_of(ctx, f, rid, stem_of[rid], own.get(rid, {}).get(START_KEY, ()), group_of) for rid in f.runs]
        if epochs and None not in epochs:
            f.time_interval = (min(epochs), max(epochs))
        # THE KEYS conditions are compared by (normalised, r review M3): without the history and the electrode
        # (one sample's stages are told apart by its sample id), and in full (repeats of one condition)
        norm = _normalised(g)  # read once; each key leaves out its own readings
        f.full_key = json.dumps(norm, sort_keys=True)
        f.loose_key = json.dumps({k: v for k, v in norm.items() if k.rsplit(".", 1)[-1] not in (*HISTORY_KEYS, ELECTRODE_KEY)},
                                 sort_keys=True)
        out.append(f)
    # THE SAMPLE each group is of, for follows: the id a scientist confirmed for it; else the id its electrode's other
    # groups were given (one id per electrode); else its electrode, read from the files
    given: dict[str, set] = {}
    for f in out:
        if f.electrode is not None and isinstance(f.sid, str):
            given.setdefault(f.electrode.casefold(), set()).add(f.sid)
    for f in out:
        if isinstance(f.sid, str):
            f.ident = ("sid", f.sid)
        elif f.electrode is not None:
            ids = given.get(f.electrode.casefold()) or set()
            f.ident = ("sid", next(iter(ids))) if len(ids) == 1 else ("electrode", f.sample.casefold(), f.electrode.casefold())
    return out


def filter_evidence_by_run(bundle: Mapping) -> dict[str, dict]:
    """What each measured run's record group reads for the filter, for checking a filter a scientist gave
    (``answer_doubts``): ``run_id -> {"first_file", "fill", "readings", "from"}``. ``fill`` is the number every file
    reading of the group states (``None`` where a scientist's answer to a disagreement settled it: that is not a file
    value), ``readings`` the competing readings with their files, ``from`` where the number was read."""
    from . import questions as Q

    out: dict[str, dict] = {}
    for f in _facts(bundle, Q.live_groups(bundle), _Ctx(bundle)):
        for rid in f.runs:
            out[rid] = {"first_file": f.stems[0], "fill": f.filter if not f.decided.get("filter") else None,
                        "readings": list(f.readings.get("filter") or []), "from": sorted(f.filter_from)}
    return out


def _instant(value: Any) -> int | float | None:
    """The Unix instant a start-time value states: an ISO-8601 instant WITH its zone (as the export writes it), or the
    epoch seconds ``#E`` states. A time with no zone is no instant (§5: never assumed UTC): ``None``."""
    import datetime as dt

    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if not isinstance(value, str) or not value.strip():
        return None
    v = value.strip()
    if v.isdigit():
        return int(v)
    try:
        t = dt.datetime.fromisoformat(v[:-1] + "+00:00" if v.endswith(("Z", "z")) else v)
    except ValueError:
        return None
    if t.tzinfo is None or t.utcoffset() is None:
        return None
    s = t.timestamp()
    return int(s) if float(s).is_integer() else s


def _start_of(ctx: _Ctx, f: _Facts, rid: str, stem: str, cands: Sequence[Mapping], group_of: Mapping[str, str]
              ) -> int | float | None:
    """r9 MED: the instant run ``rid`` started, for the follows order. A scientist's answer about it (a decision on
    its ``#E`` candidate, on the disagreement between its ``#E`` readings, or on its own start-time slot) is the
    instant where there is one; else the one ``#E`` its file states, not in disagreement. ``None`` otherwise, with
    why in ``f.time_why`` and the question that settles it in ``f.time_questions``."""
    from . import questions as Q

    lits = [str(c["observed_literals"][0]) for c in cands
            if c.get("observed_literals") and c.get("extracted_state") != B.STATE_CONFLICTING]
    own = int(lits[0]) if len(lits) == 1 and lits[0].isdigit() else None  # the one #E the file states
    answers: list[tuple[Any, Mapping]] = []  # (value, decision); value None: rejected
    for c in cands:
        cfs = ctx.start_conflicts.get(str(c.get("candidate_id")), ())
        if ("candidate", str(c.get("candidate_id"))) not in ctx.decisions and \
                not any(("conflict", str(cf.get("conflict_id"))) in ctx.decisions for cf in cfs):
            continue
        d = B.candidate_decision(ctx.bundle, c, ctx.decisions, {c["candidate_id"]: [cf["conflict_id"] for cf in cfs]})
        if d is None or d.get("decision") in B.NEUTRAL_DECISIONS:
            continue
        if d.get("decision") == "reject":
            answers.append((None, d))
            continue
        target = d.get("target") or {}
        if target.get("kind") == "conflict":
            cf = next((x for x in cfs if x.get("conflict_id") == target.get("id")), None)
            ch = ctx.choice(cf) if cf is not None else None
            answers.append((ch[0] if ch else None, d))
        else:
            answers.append((B.final_value(c.get("value") if c.get("extracted_state") != B.STATE_CONFLICTING else None, d,
                                          c.get("readings")), d))
    slot = ctx.start_slots.get(rid)
    if slot is not None and (d := ctx.decisions.get(("missing_value", slot["value_id"]))) is not None \
            and d.get("decision") not in B.NEUTRAL_DECISIONS:
        answers.append((None if d.get("decision") == "reject" else d.get("value"), d))
    if answers:
        ids = [str(d.get("decision_id")) for _, d in answers]
        if any(d.get("decision") == "reject" for _, d in answers):
            f.time_why.append(f"a scientist rejected the start time of {stem} ({', '.join(ids)})")
            return None
        if any(v is None for v, _ in answers):
            f.time_why.append(f"a scientist's answer about the start time of {stem} ({', '.join(ids)}) gives no time")
            return None
        got = {_instant(v) for v, _ in answers}
        if None in got:
            f.time_why.append(f"the start time a scientist gave {stem} ({', '.join(ids)}) names no instant with its zone")
            return None
        if len(got) > 1:
            f.time_why.append(f"the scientist's answers give {stem} {len(got)} different start times ({', '.join(ids)})")
            return None
        if next(iter(got)) != own:
            # said beside a link only where the answer, not the file alone, gives the instant
            f.time_answers += [i for i in ids if i not in f.time_answers]
        return next(iter(got))
    if own is not None:
        return own
    open_q = []
    for c in cands:
        for cf in ctx.start_conflicts.get(str(c.get("candidate_id")), ()):
            first = (cf.get("run_ids") or [None])[0]
            scope = "experiment" if first is None else (f"group:{group_of[first]}" if first in group_of else f"run:{first}")
            open_q.append(Q._qid(scope, "resolve_conflict", cf["conflict_id"]))
    if open_q:
        f.time_questions += [q for q in open_q if q not in f.time_questions]
        f.time_why.append(f"{stem} states start times (#E) that disagree")
    elif any(c.get("extracted_state") == B.STATE_CONFLICTING for c in cands) or len(lits) > 1:
        f.time_why.append(f"the start times (#E) {stem} states disagree")
    else:
        f.time_why.append(f"{stem} states no file-creation instant (#E)")
    return None


def _electrode(ctx: _Ctx, f: _Facts, g: Mapping, own: Mapping, stem_of: Mapping, written, one_name: str | None) -> None:
    """THE ELECTRODE (sets ``f.electrode/position/sample`` or ``f.why_not['sample_id']``)."""
    from . import grouping as G
    from .questions import _qid

    pos_q = _qid("experiment", KIND, POSITION_PATH)
    el = _basis(g, "sample", ELECTRODE_KEY)
    raw_el = _part(g, "sample").get(ELECTRODE_KEY)
    aside = _part(g, "unclassified").get(ELECTRODE_KEY)
    # where the grouping's reading of the number sits in each run's own name
    positions, tokens = set(), set()
    for rid in f.runs:
        for c in own.get(rid, {}).get(ELECTRODE_KEY, ()):
            for e in c.get("evidence") or ():
                hit = _FILENAME_TOKEN.match(str(e.get("locator") or ""))
                if hit and _own_name(e, stem_of[rid]):
                    start = int(hit.group(2)) if hit.group(2) is not None else None
                    end = int(hit.group(3)) if hit.group(3) is not None else None
                    p = _grouping_position(stem_of[rid], int(hit.group(1)), start)
                    positions.add((rid, p))
                    tok = _token_at(stem_of[rid], start, end)
                    if tok:
                        tokens.add((p, tok))
    counted = sorted({p for rid, p in positions if p in ctx.counted(stem_of[rid])})
    if el is None and isinstance(aside, Mapping):
        f.position_unsettled = True
        if tokens:
            f.set_aside_at = sorted(tokens)[0]
    elif el is not None and counted:
        f.position_unsettled = True
    # A SCIENTIST'S ANSWER to "which file-name number is the electrode?" settles it for every group
    if ctx.position is not None:
        p, d = ctx.position
        if p is None:
            f.why_not["sample_id"] = (f"the scientist said no file-name number is the electrode or sample instance "
                                      f"({d.get('decision_id')}, question {pos_q}): give this group its id")
            return
        at = {rid: (G._stem_tokens(stem_of[rid])[p - 1] if len(G._stem_tokens(stem_of[rid])) >= p else None)
              for rid in f.runs}
        bad = [stem_of[rid] for rid, t in at.items() if t is None or not t.isdigit()]
        if bad:
            f.why_not["sample_id"] = (f"its file name {bad[0]} writes no number at position {p}, the electrode position "
                                      f"the scientist gave ({d.get('decision_id')})")
            return
        if len({t.casefold() for t in at.values()}) > 1:
            f.why_not["sample_id"] = (f"its files write different numbers at position {p}, the electrode position the "
                                      f"scientist gave ({d.get('decision_id')}): "
                                      + "; ".join(f"{t} ({stem_of[rid]})" for rid, t in list(at.items())[:4]))
            return
        if any(p in ctx.counted(stem_of[rid]) for rid in f.runs):
            f.why_not["sample_id"] = (f"position {p} is the electrode by the scientist's answer {d.get('decision_id')} and "
                                      f"a run counter by {(ctx.counter or {}).get('decision_id') or (ctx.counter or {}).get('deduced_by_rule')}: answer one of them again")
            return
        if one_name is None:
            f.why_not["sample_id"] = "its runs' file names do not state one sample name"
            return
        f.electrode, f.position, f.sample = next(iter(at.values())), p, one_name
        return
    if el is None and isinstance(raw_el, Mapping):
        # THE FILES' ELECTRODE READINGS DISAGREE: settled where a scientist chose one reading of each disagreement
        got, every = _settled_by_answers(ctx, f, ELECTRODE_KEY)
        toks, poss, ids = set(), set(), []
        for rid, value, d, cf in got:
            ids.append(d.get("decision_id"))
            reading = next((r for r in cf.get("readings") or () if str(r.get("value")) == str(value)), None)
            # the chosen reading as this run's own name writes it; a reading of another file (a merge) is taken as
            # chosen, at the same position of the name
            mine = [w for w in (reading or {}).get("witnesses") or () if _own_name(w, stem_of[rid])]
            wit = mine or [w for r in cf.get("readings") or () for w in r.get("witnesses") or () if _own_name(w, stem_of[rid])]
            hit = _FILENAME_TOKEN.match(str((wit[0] if wit else {}).get("locator") or ""))
            if hit is None:
                every = False
                continue
            start = int(hit.group(2)) if hit.group(2) is not None else None
            end = int(hit.group(3)) if hit.group(3) is not None else None
            poss.add(_grouping_position(stem_of[rid], int(hit.group(1)), start))
            toks.add((_token_at(stem_of[rid], start, end) if mine else None) or str(value))
        f.readings["sample_id"] = ctx.readings(f.runs, ELECTRODE_KEY)
        if every and len(toks) == 1 and len(poss) == 1 and one_name is not None and not (poss & set(counted)):
            f.electrode, f.position, f.sample = next(iter(toks)), next(iter(poss)), one_name
            f.decided["sample_id"] = ids
            return
        f.why_not["sample_id"] = "the files' electrode readings disagree" + (
            f": {readings_text(f.readings['sample_id'])}" if f.readings["sample_id"] else "")
        return
    if el is None:
        if isinstance(aside, Mapping):
            p, tok = f.set_aside_at or (None, None)
            f.why_not["sample_id"] = (
                ("the grouping set aside the file-name number at position " + f"{p} (here {tok})" if p else
                 "the grouping set aside the file name's sample number")
                + ": in this beamtime that number is read beside several sample names, so it does not name the electrode "
                f"on its own. Answer question {pos_q} (which file-name number is the electrode), or give this group its "
                "id with --only group:<id> --decision correct --value <id>")
        else:
            f.why_not["sample_id"] = "the file names state no electrode or sample-instance number"
        return
    lits = {x.casefold() for x in written(ELECTRODE_KEY)}
    pos = {p for _, p in positions}
    if len(lits) > 1:
        f.why_not["sample_id"] = "the files' electrode readings disagree"
    elif len(lits) != 1 or len(pos) != 1:
        f.why_not["sample_id"] = "its runs' file names do not state one electrode number at one position"
    elif counted:
        f.why_not["sample_id"] = (f"the number sits at file-name position {counted[0]}, which a set_counter_positions "
                                  f"answer names as a run counter: answer question {pos_q} (which file-name number is "
                                  "the electrode)")
    elif one_name is None:
        f.why_not["sample_id"] = "its runs' file names do not state one sample name"
    else:
        f.electrode = written(ELECTRODE_KEY)[0]
        f.position = next(iter(pos))
        f.sample = one_name


def _filter(ctx: _Ctx, f: _Facts, g: Mapping, own: Mapping, written) -> None:
    """THE FILTER: the number every reading of the group states (bl15.filenames.filter_count.v1, the header motor)."""
    fr = _basis(g, "conditions", "filter")
    raw = _part(g, "conditions").get("filter")
    if fr is None and raw:
        got, every = _settled_by_answers(ctx, f, "filter")
        f.readings["filter"] = ctx.readings(f.runs, "filter") or (
            [{"value": v, "file": f.stems[0], "where": None} for v in (raw.get("readings") or ())]
            if isinstance(raw, Mapping) else [])
        nums = {filter_number(v) for _, v, _, _ in got}
        settled_runs = {rid for rid, *_ in got}
        # a run with no disagreement of its own keeps its own file reading
        for rid in f.runs:
            if rid not in settled_runs:
                nums |= {filter_number(str(c["observed_literals"][0])) for c in own.get(rid, {}).get("filter", ())
                         if c.get("observed_literals") and c.get("extracted_state") != B.STATE_CONFLICTING}
        if every and len(nums) == 1 and None not in nums:
            f.filter = next(iter(nums))
            f.filter_said = sorted({str(v) for _, v, _, _ in got})
            f.filter_from = {"your answer to the disagreement"}
            f.decided["filter"] = [d.get("decision_id") for _, _, d, _ in got]
            return
        hit = _filter_by_rate(ctx, f, own)
        if hit is not None:
            # 1.31.0 (loop 2): the filter the curve's own scans record, which the I0 count rate settles
            f.filter, f.filter_by_rate = hit
            f.filter_said = [str(f.filter)]
            f.filter_from = {"scan header"}
            return
        f.why_not["filter"] = "the files' filter readings disagree" + (
            f": {readings_text(f.readings['filter'])}" if f.readings["filter"] else "")
        return
    if fr is None:
        f.why_not["filter"] = "the files state no filter"
        return
    nums = {filter_number(v) for v in _values(fr)}
    if len(nums) != 1 or None in nums:
        f.why_not["filter"] = "the files' filter readings do not state one number"
        return
    f.filter = next(iter(nums))
    f.filter_said = sorted({x for x in written("filter")})
    for rid in f.runs:
        for c in own.get(rid, {}).get("filter", ()):
            rule = (c.get("state_basis") or {}).get("resolved_by_rule")
            if rule:
                overruled = sorted({f"filter{filter_number(e.get('literal_value'))}" for e in c.get("evidence") or ()
                                    if filter_number(e.get("literal_value")) not in (None, f.filter)
                                    and str(e.get("locator") or "").startswith("filename")})
                if overruled:
                    f.filter_overruled = {"rule": rule, "file_name": sorted({*(f.filter_overruled or {}).get("file_name", ()),
                                                                             *overruled})}
            for e in c.get("evidence") or ():
                if filter_number(e.get("literal_value")) != f.filter:
                    continue  # C6: a file name the recorded filter outranks is not where this number was read
                loc = str(e.get("locator") or "")
                f.filter_from.add("file name" if loc.startswith("filename") else
                                  "scan header" if "header" in loc else "other")
    if any(ctx.conflicts.get((rid, "filter")) for rid in f.runs):
        # 1.31.0 (loop 2): a disagreement the I0 count rate settles to the filter the group reads (a file name a
        # standing rule outranked, most often) lets the label fill; one it does not settle leaves it asked
        hit = _filter_by_rate(ctx, f, own)
        if hit is not None and hit[0] == f.filter:
            f.filter_by_rate = hit[1]


def _filter_by_rate(ctx: "_Ctx", f: "_Facts", own: Mapping) -> tuple[int, list[dict]] | None:
    """``(filter, [rule results])`` when every open filter disagreement of the group's runs is settled by the I0 count
    rate (:meth:`_Ctx.rate`) or by the scientist's choice, and every run's filter (the settled one, or its own file
    reading where it has no disagreement) is one number; else ``None``."""
    nums: set = set()
    hits: list[dict] = []
    for rid in f.runs:
        cfs = ctx.conflicts.get((rid, "filter"), ())
        if not cfs:
            nums |= {filter_number(str(c["observed_literals"][0])) for c in own.get(rid, {}).get("filter", ())
                     if c.get("observed_literals") and c.get("extracted_state") != B.STATE_CONFLICTING}
            continue
        for cf in cfs:
            ch = ctx.choice(cf)
            if ch is not None:
                nums.add(filter_number(ch[0]))
                continue
            rr = ctx.rate(cf)
            if rr is None:
                return None
            nums.add(rr["filter"])
            hits.append(rr)
    if not hits or len(nums) != 1 or None in nums:
        return None
    return next(iter(nums)), hits


def _as_written(value: Any, names: Sequence[str]) -> str:
    """The token of ``names`` (file names, split as grouping splits them) that ``value`` is, case and all."""
    from . import grouping as G

    want = str(value).casefold()
    for n in names:
        for t in G._stem_tokens(PurePosixPath(str(n)).name):
            if t.casefold() == want:
                return t
    return str(value)


def _history(ctx: _Ctx, f: _Facts, g: Mapping, own: Mapping, stem_of: Mapping) -> None:
    """THE HISTORY: each run's own file-name token, as written."""
    hr = _basis(g, "conditions", "cycling_state")
    raw = _part(g, "conditions").get("cycling_state")
    if hr is None and raw:
        got, every = _settled_by_answers(ctx, f, "cycling_state")
        f.readings["history"] = ctx.readings(f.runs, "cycling_state")
        canon = {str(v).casefold() for _, v, _, _ in got}
        if every and len(canon) == 1:
            files = [stem_of[rid] for rid, *_ in got] + [w.get("relative_path") for *_, cf in got
                                                        for r in cf.get("readings") or () for w in r.get("witnesses") or ()]
            token = _as_written(got[0][1], files)
            if history_words(token) is not None:
                f.history, f.history_canon = token, token.casefold()
                f.decided["history"] = [d.get("decision_id") for _, _, d, _ in got]
                return
        f.why_not["history"] = "the files' cycling readings disagree" + (
            f": {readings_text(f.readings['history'])}" if f.readings["history"] else "")
        return
    if hr is None:
        f.why_not["history"] = "the file names state no cycling history"
        return
    said = []
    for rid in f.runs:
        for c in own.get(rid, {}).get("cycling_state", ()):
            said += [str(e.get("literal_value")) for e in c.get("evidence") or ()
                     if _own_name(e, stem_of[rid]) and e.get("literal_value")]
    canon = {s.casefold() for s in said}
    if len(canon) != 1:
        f.why_not["history"] = "its runs' file names do not write one cycling token"
    elif history_words(said[0]) is None:
        f.why_not["history"] = f"the file-name token {said[0]!r} is not a before/after cycling token"
    else:
        f.history, f.history_canon = said[0], next(iter(canon))


def _order(members: Sequence[_Facts]) -> tuple[list[_Facts] | None, str | None]:
    """``(members in time order, basis)``: by run numbers when they order every member, else by the file-creation
    instants; ``(None, reason)`` when neither does."""
    for basis, attr in (("run_numbers", "run_interval"), ("start_times", "time_interval")):
        ivs = [getattr(m, attr) for m in members]
        if None in ivs:
            continue
        ordered = sorted(members, key=lambda m: getattr(m, attr))
        if all(getattr(a, attr)[1] < getattr(b, attr)[0] for a, b in zip(ordered, ordered[1:])):
            return ordered, basis
    return None, None


def _run_number_is_electrode(f: _Facts) -> bool:
    """The group's run number IS its electrode number: the first number of its file name is the electrode (the position
    the scientist gave, or the one the grouping read), and the run number read from the name is that number (r8
    review H1: then a run-number tie between stages of one electrode is no question; the file-creation instants order
    them)."""
    from . import grouping as G

    if f.electrode is None or f.position is None or f.run_interval is None or not f.electrode.isdigit():
        return False
    toks = G._stem_tokens(f.stems[0])
    first = next((i for i, t in enumerate(toks, start=1) if t.isdigit()), None)
    return first == f.position and f.run_interval == (int(f.electrode), int(f.electrode))


def _shared_run_numbers(members: Sequence[_Facts]) -> list[int]:
    """The run numbers two of ``members`` share (their run-number intervals overlap)."""
    out = set()
    for a in members:
        for b in members:
            if a is not b and a.run_interval and b.run_interval and \
                    a.run_interval[0] <= b.run_interval[1] and b.run_interval[0] <= a.run_interval[1]:
                out |= set(range(max(a.run_interval[0], b.run_interval[0]), min(a.run_interval[1], b.run_interval[1]) + 1))
    return sorted(out)


def _unordered_reason(members: Sequence[_Facts], shared: Sequence[int]) -> str:
    """r9 MED: why neither the run numbers nor the start instants order ``members``, naming the start-time question
    that would settle it. Reached only past the DEC-46/Q16 hold, so a run number they share IS their electrode."""
    if all(m.run_interval for m in members):
        nums = (f"they share run number {', '.join(map(str, shared))}, which is their electrode number, so the run "
                "numbers do not order their stages" if shared else "their run numbers do not order them")
    else:
        nums = ("the run numbers of " + ", ".join(m.stems[0] for m in members if not m.run_interval)
                + " are missing")
    no_time = [m for m in members if m.time_interval is None]
    if no_time:
        times = "; ".join(w for m in no_time for w in m.time_why) or "; ".join(
            f"{m.stems[0]} states no one file-creation instant" for m in no_time)
        qs = [q for m in no_time for q in m.time_questions]
        tail = (f". Answer start-time question {', '.join(dict.fromkeys(qs))} (which start time is right) and the chain "
                "is proposed here" if qs else "")
        return f"{nums}, and {times}, so ISAAC cannot put them in one order{tail}"
    starts = [m.time_interval[0] for m in members]
    how = "two of them state the same start instant" if len(set(starts)) < len(starts) else "their start instants overlap"
    return f"{nums}, and {how}, so ISAAC cannot put them in one order"


def _interval(f: _Facts, basis: str | None) -> tuple | None:
    return f.run_interval if basis == "run_numbers" else f.time_interval if basis == "start_times" else None


def _chains(facts: Sequence[_Facts]) -> tuple[list[list[_Facts]], list[dict]]:
    """Groups of one sample under otherwise equal conditions, at different history stages, in time order; and every
    such set ISAAC could not order, with its reason (``held``: none is skipped without one)."""
    by_key: dict[str, list[_Facts]] = {}
    for f in facts:
        if f.ident is not None:
            by_key.setdefault(json.dumps([f.ident, f.loose_key]), []).append(f)
    chains, held = [], []

    def hold(members: Sequence[_Facts], reason: str) -> None:
        held.append({"group_ids": [m.gid for m in members], "first_files": [m.stems[0] for m in members],
                     "run_ids": [], "reason": reason})

    for members in by_key.values():
        if len(members) < 2:
            continue
        unstaged = [m for m in members if m.stage is None]
        if len(unstaged) == len(members) and all(m.why_not.get("history") == "the file names state no cycling history"
                                                for m in members):
            continue  # no history anywhere: repeats of one condition, not stages of one sample
        if unstaged:
            hold(members, "; ".join(f"{m.stems[0]} has no settled history stage ({m.why_not.get('history')})"
                                    for m in unstaged)
                 + ", so the order of stages is not certain. Settle its history (its history question, or the "
                 "disagreement on its file) and the chain is proposed")
            continue
        stages: dict[str, list[_Facts]] = {}
        for m in members:
            stages.setdefault(m.stage, []).append(m)
        same = [ms for ms in stages.values() if len(ms) > 1]
        if same:
            hold(members, "two of these groups are at the same history stage ("
                 + "; ".join(" and ".join(m.stems[0] for m in ms) for ms in same) + ")")
            continue
        shared = _shared_run_numbers(members)
        if shared and not all(_run_number_is_electrode(m) for m in members):
            # r8 review H1, DEC-46: two files of one run number at two stages: which came first is the beamline's
            # question (Q16). Both files are kept and neither is preferred, so no file time decides it here.
            tied = [m.stems[0] for m in members if m.run_interval and any(m.run_interval[0] <= n <= m.run_interval[1]
                                                                          for n in shared)]
            hold(members, f"{' and '.join(tied)} share run number {', '.join(map(str, shared))}, which is not their "
                 "electrode number: which of them came first is an open question for the beamline scientist (Q16, "
                 "DEC-46: both files are kept, and neither is preferred), so ISAAC proposes no order"
                 + ("" if any(m.position for m in members) else
                    f". If that number IS the electrode, answer question {ELECTRODE_QUESTION_ID}"))
            continue
        ordered, basis = _order(members)
        if ordered is None:
            hold(members, _unordered_reason(members, shared))
            continue
        # r8 review L2: the side of a stage is the file-name token's where there is one, never the typed sentence's
        sides = [(m.history_canon or m.stage).startswith("before") for m in ordered]
        if any(not a and b for a, b in zip(sides, sides[1:])):
            hold(members, "a 'before' measurement comes after an 'after' one in time")
            continue
        # r review M3: a group of these conditions whose sample is not settled, measured between them, may be the stage
        # in between
        lo, hi = _interval(ordered[0], basis)[0], _interval(ordered[-1], basis)[1]
        gap = [f for f in facts if f.ident is None and f.loose_key == members[0].loose_key
               and (iv := _interval(f, basis)) is not None and lo < iv[0] < hi]
        if gap:
            hold(members, f"{gap[0].stems[0]} has these conditions but no settled sample (electrode or sample id) and was "
                 "measured between them, so the order of stages is not certain")
            continue
        chains.append((ordered, basis))
    chains.sort(key=lambda c: _interval(c[0][0], c[1]))
    held += _off_condition(facts, [c for c, _ in chains], held)
    return [c for c, _ in chains], held


#: r9 LOW 1: the kind of a follows ``not_proposed`` row for a group that matches a chain on its sample and stage, but
#: not on its conditions (a held set of groups ISAAC could not order has no kind)
OFF_CONDITION = "conditions_differ"


def _shown(v: Any) -> str:
    try:
        r = json.loads(v) if isinstance(v, str) else v
    except ValueError:
        return str(v)
    r = r.get("value") if isinstance(r, Mapping) and "value" in r else r
    return ", ".join(map(str, r)) if isinstance(r, list) else str(r)


def _off_condition(facts: Sequence[_Facts], chains: Sequence[Sequence[_Facts]], held: Sequence[Mapping]) -> list[dict]:
    """r9 LOW 1: each group in no chain and no held set that is of the sample and at the stage of a group that is, and
    whose conditions differ from that group's only by a reading one of them states and the other does not (an extra
    file-name token): it is never linked, and that is said. A condition both state differently (another potential)
    is another chain's, not this one's, and is not listed."""
    listed = {m.gid for c in chains for m in c} | {g for h in held for g in h.get("group_ids") or ()}
    by_gid = {f.gid: f for f in facts}
    mates: dict[str, list[_Facts]] = {}
    for g in listed:
        m = by_gid.get(g)
        if m is not None and m.ident is not None and m.stage is not None:
            mates.setdefault(json.dumps([m.ident, m.stage]), []).append(m)
    if not mates:
        return []
    out = []
    for f in facts:
        if f.gid in listed or f.ident is None or f.stage is None:
            continue
        for m in mates.get(json.dumps([f.ident, f.stage]), ()):
            mine, theirs = json.loads(f.loose_key), json.loads(m.loose_key)
            if any(mine[k] != theirs[k] for k in mine.keys() & theirs.keys()):
                continue
            diff = [f"{k} {_shown(mine[k])!r} here, not stated there" for k in sorted(mine.keys() - theirs.keys())] + \
                   [f"{k} {_shown(theirs[k])!r} there, not stated here" for k in sorted(theirs.keys() - mine.keys())]
            if not diff:
                continue
            what = f"sample id {f.ident[1]}" if f.ident[0] == "sid" else f"electrode {f.ident[2]} of sample {f.ident[1]}"
            out.append({"group_ids": [f.gid], "first_files": [f.stems[0]], "run_ids": [], "kind": OFF_CONDITION,
                        "matches_group_id": m.gid, "matches_file": m.stems[0],
                        "reason": f"it matches {m.stems[0]} on its sample ({what}) and stage ({f.stage!r}), but not on "
                                  f"its conditions ({'; '.join(diff)}), so it is in none of that sample's chains and "
                                  "ISAAC links it to nothing. ISAAC does not guess whether it repeats that measurement"})
            break
    return out


# --- proposals and questions --------------------------------------------------------------------


def _qid(*parts: str) -> str:
    from . import questions as Q

    return Q._qid("experiment", KIND, *parts)


def question_id(label: str, partition: str | None = None) -> str:
    return _qid(LABELS[label], *([partition] if partition else []))


#: The beamtime-level question "which file-name number is the electrode / physical sample?" (a new id).
ELECTRODE_QUESTION_ID = question_id("electrode_position")


def _fill_sample_id(pattern: str, fill: Mapping[str, str]) -> str:
    return _PLACEHOLDER.sub(lambda m: str(fill[m.group(1)]), pattern)


def _held(f: _Facts, reason: str | None, label: str | None = None) -> dict:
    row = {"group_id": f.gid, "run_ids": list(f.runs), "first_file": f.stems[0], "reason": reason}
    if label and f.readings.get(label):
        row["readings"] = [dict(r) for r in f.readings[label]]
    return row


def _position_proposal(facts: Sequence[_Facts], ctx: _Ctx) -> dict | None:
    """The groups whose electrode the files do not settle (the grouping set the sample number aside, or a counter
    answer names its position), and each file-name position that could hold their electrode number, with evidence."""
    from . import grouping as G

    unsettled = [f for f in facts if f.position_unsettled]
    if not unsettled:
        return None
    cand: dict[int, dict] = {}
    by_number: dict[int, dict[str, set]] = {}
    ruled_out: set[int] = set()
    for f in unsettled:
        for stem in f.stems:
            counted = ctx.counted(stem)
            ruled_out |= counted
            for i, t in enumerate(G._stem_tokens(stem), start=1):
                if not t.isdigit() or i in counted:
                    continue
                c = cand.setdefault(i, {"position": i, "examples": []})
                if len(c["examples"]) < 3 and all(e["number"].casefold() != t.casefold() for e in c["examples"]):
                    c["examples"].append({"number": t, "file": stem})
                by_number.setdefault(i, {}).setdefault(t.casefold(), set()).update(f.names)
    rows = []
    for p in sorted(cand):
        nbn = by_number[p]
        c = {**cand[p], "numbers": len(nbn), "numbers_beside_several_sample_names": sum(1 for v in nbn.values() if len(v) > 1)}
        if p in ctx.said_not:
            c["said_not_a_counter"] = ctx.said_not[p].get("decision_id")
        rows.append(c)
    return {"label": "electrode_position", "partition": None, "items": [], "candidates": rows,
            "ruled_out": sorted(ruled_out), "groups": [f.gid for f in unsettled],
            "runs": [r for f in unsettled for r in f.runs], "first_files": [f.stems[0] for f in unsettled],
            "not_proposed": [], "answer": ctx.position}


def proposals(bundle: Mapping, groups: Sequence[Mapping] | None = None) -> list[dict]:
    """One entry per question: ``{label, partition, path, items: [{group_id, run_ids, value, fill, said}],
    not_proposed: [...], ...}``. Every value a proposal; nothing here is recorded."""
    from . import questions as Q

    groups = Q.live_groups(bundle) if groups is None else groups
    ctx = _Ctx(bundle)
    facts = _facts(bundle, groups, ctx)
    beamtime = beamtime_label(bundle)
    out: list[dict] = []
    if (pos := _position_proposal(facts, ctx)) is not None:
        out.append(pos)
    # sample ids: one per electrode; an electrode read beside two sample names (or a name with two ids) is asked
    objects: dict[str, set[str]] = {}
    given: dict[str, set[str]] = {}
    for f in facts:
        if f.electrode is not None:
            objects.setdefault(f.electrode.casefold(), set()).add(f.sample.casefold())
            if isinstance(f.sid, str):
                given.setdefault(f.electrode.casefold(), set()).add(f.sid)
    items, held = [], []
    for f in facts:
        el = f.electrode.casefold() if f.electrode is not None else None
        if el is None:
            held.append(_held(f, f.why_not.get("sample_id"), "sample_id"))
        elif len(objects[el]) > 1:
            held.append(_held(f, f"electrode number {f.electrode} is read beside more than one sample name "
                                 f"({', '.join(sorted(objects[el]))})"))
        elif beamtime is None:
            held.append(_held(f, "the beamtime folder has no name"))
        else:
            fill = {"beamtime": beamtime, "sample": f.sample, "electrode": f.electrode}
            ids = given.get(el) or set()
            said = {"electrode": f.electrode, "position": f.position, "sample": f.sample}
            if ctx.position is not None:
                said["position_from"] = ctx.position[1].get("decision_id")
            if f.decided.get("sample_id"):
                said["from_decisions"] = list(f.decided["sample_id"])
            if len(ids) == 1:
                said["as_given_for_this_electrode"] = True
            items.append({"group_id": f.gid, "run_ids": list(f.runs), "object": el,
                          "value": next(iter(ids)) if len(ids) == 1 else _fill_sample_id(SAMPLE_ID_CONVENTION, fill),
                          "fill": fill, "said": said, "first_file": f.stems[0]})
    items, more = _said_not_counter(bundle, facts, items)
    held += more
    if items or held:
        out.append({"label": "sample_id", "partition": None, "items": items, "not_proposed": held})
    items, held = [], []
    for f in facts:
        if f.filter is None:
            if f.why_not.get("filter") != "the files state no filter":
                held.append(_held(f, f.why_not.get("filter"), "filter"))
            continue
        said = {"literals": f.filter_said, "from": sorted(f.filter_from)}
        if f.decided.get("filter"):
            said["from_decisions"] = list(f.decided["filter"])
        if f.filter_overruled:
            said["overruled"] = dict(f.filter_overruled)
        if f.filter_by_rate:
            said["by_rate"] = {"conflict_ids": sorted(str(h["conflict_id"]) for h in f.filter_by_rate),
                               "why": " ".join(dict.fromkeys(h["why"] for h in f.filter_by_rate))}
        items.append({"group_id": f.gid, "run_ids": list(f.runs), "value": f"filter{f.filter}", "fill": {"filter": f.filter},
                      "said": said, "first_file": f.stems[0]})
    if items or held:
        out.append({"label": "filter", "partition": None, "items": items, "not_proposed": held})
    by_history: dict[str, list[dict]] = {}
    held_h = []
    numbers = cycling_number_index(bundle)
    forms = None  # 1.30.0: read once, only when a bare-number token is proposed
    for f in facts:
        if f.history is None:
            if f.why_not.get("history") != "the file names state no cycling history":
                held_h.append(_held(f, f.why_not.get("history"), "history"))
            continue
        said = {"token": f.history}
        if f.decided.get("history"):
            said["from_decisions"] = list(f.decided["history"])
        wording, why = history_reading(f.history, numbers)
        said["number"] = why
        if history_reading(f.history) and not history_settled(f.history):
            forms = number_evidence(bundle) if forms is None else forms
            ev = history_by_evidence(f.history, forms)
            if ev is not None:
                # 1.30.0: one-sided evidence settles the number (yellow, EVIDENCE_RULE_ID); the question says so
                wording, said["number"] = ev["wording"], ev["why"]
                said["by_evidence"] = {"kind": ev["kind"], "lines": [{k: r[k] for k in ("file", "locator", "quote")}
                                                                     for r in ev["lines"]]}
        by_history.setdefault(f.history_canon, []).append(
            {"group_id": f.gid, "run_ids": list(f.runs), "value": wording, "fill": {},
             "said": said, "first_file": f.stems[0]})
    # 1.32.0 (loop 3): a token whose every record reads ONE cycling from its runs' own logbook step rows is worded from
    # them (STEP_ROW_RULE_ID); all or none of a token's records, and never two stage words of one sample read the same
    steps = step_row_index(bundle) if by_history else {}
    by_row: dict[str, dict] = {}
    for canon, its in by_history.items() if steps else ():
        got = [history_by_step_row(its[0]["said"]["token"], item["run_ids"], steps)
               if not item["said"].get("by_evidence") else None for item in its]
        if all(got) and len({g["wording"] for g in got}) == 1:
            by_row[canon] = {"got": got, "samples": {B.sample_token_number(r.get("group_token"))
                                                     for r in bundle.get("runs") or ()
                                                     if r.get("run_id") in {x for i in its for x in i["run_ids"]}}}
    worded: dict[tuple, set] = {}
    for canon, hit in by_row.items():
        for n in hit["samples"]:
            worded.setdefault((n, hit["got"][0]["wording"]), set()).add(canon)
    for canon, hit in by_row.items():
        if any(len(worded[(n, hit["got"][0]["wording"])]) > 1 for n in hit["samples"]):
            continue  # two stage words of one sample would read the same cycling: the names say they differ
        for item, g in zip(by_history[canon], hit["got"]):
            item["value"], item["said"]["number"] = g["wording"], g["why"]
            item["said"]["by_step_row"] = {"steps": g["steps"], "heading": g["heading"], "line": g["line"]}
    for canon, its in by_history.items():
        # review minor (slice 5d, finding 12): ONE wording per question. When the scientist already worded this token
        # for some of its groups (an earlier proposal, a regroup since), the groups proposed now read the same: their
        # recorded words, never this build's newer wording beside them
        answered = {json.dumps(v, sort_keys=True) for item in its if isinstance(v := ctx.group_answer(HISTORY_PATH, item["run_ids"]), str)}
        if len(answered) == 1:
            words = json.loads(next(iter(answered)))
            for item in its:
                if item["value"] != words:
                    item["value"] = words
                    item["said"]["wording_from_answer"] = True
        out.append({"label": "history", "partition": f"history={canon}", "items": its, "not_proposed": [],
                    "token": its[0]["said"]["token"], "number": its[0]["said"]["number"]})
    if held_h:
        # the groups whose file names do not settle a history: asked on their own, one sentence per group
        out.append({"label": "history", "partition": "history=unsettled", "items": [], "not_proposed": held_h,
                    "token": None})
    chains, held_c = _chains(facts)
    items = []
    for chain in chains:
        basis = _order(chain)[1]
        for before, after in zip(chain, chain[1:]):
            items.append({"group_id": after.gid, "run_ids": list(after.runs),
                          "value": {"rel": FOLLOWS_REL, "basis": FOLLOWS_BASIS, "follows_run_key": before.keys[0],
                                    "order_basis": basis},
                          "fill": {}, "said": {"after": after.stems[0], "before": before.stems[0],
                                               "before_group_id": before.gid, "order_basis": basis,
                                               "before_interval": list(_interval(before, basis)),
                                               "after_interval": list(_interval(after, basis)),
                                               "stages_from": sorted({m.stage_from for m in (before, after)}),
                                               **({"start_time_answers": sorted({*before.time_answers, *after.time_answers})}
                                                  if basis == "start_times" and (before.time_answers or after.time_answers)
                                                  else {})},
                          "first_file": after.stems[0]})
    stale = _stale_follows(ctx, facts, items, held_c)
    if items or held_c or stale:
        # HIGH 2 (r8): asked whenever a chain was held too, so every reason is said; and (r8 recheck) whenever a
        # follows answer recorded earlier no longer holds, so it is asked again, never written silently
        out.append({"label": "follows", "partition": None, "items": items, "not_proposed": held_c,
                    "chains": [[m.gid for m in c] for c in chains], "stale": stale})
    tag = proposed_tag(beamtime)
    if tag and facts:
        out.append({"label": "tag", "partition": None, "not_proposed": [],
                    "items": [{"group_id": None, "run_ids": [], "value": [tag], "fill": {}, "said": {"folder": beamtime},
                               "first_file": None}]})
    # 1.30.0: which proposals fill their slots by rule, yellow (:data:`FILL_RULE_ID`)
    naming_settled = B.fills_apply(bundle) and B.naming_check(bundle) in B.NAMING_SETTLED
    for p in out:
        p["path"] = LABELS[p["label"]]
        p["question_id"] = question_id(p["label"], p["partition"])
        for i in p["items"]:
            i["fills"] = _fills(ctx, p, i, naming_settled)
    return out


#: 1.30.0: the readings each label that fills is proposed from (an open disagreement on one of them stops its fill)
_FILL_KEYS = {"sample_id": (ELECTRODE_KEY,), "filter": ("filter",), "history": HISTORY_KEYS}


def _fills(ctx: _Ctx, p: Mapping, item: Mapping, naming_settled: bool) -> bool:
    """1.30.0: whether proposal ``item`` of ``p`` fills its slots by :data:`FILL_RULE_ID`: a sample id once the naming
    is settled, never one another group's answer gave; a filter no standing rule took over a file name's; a history
    whose token settles its own wording (:func:`history_settled`), never one worded from an answer; never with a
    disagreement of the sources on a reading it rests on that the scientist did not settle, nor a value its field
    refuses. The tag, a follows link and the electrode position never fill."""
    label, said = p["label"], item.get("said") or {}
    if p.get("path") not in FILLED_LABEL_PATHS or not item.get("run_ids"):
        return False
    if label == "sample_id" and (not naming_settled or said.get("as_given_for_this_electrode")):
        return False
    if label == "filter" and said.get("overruled") and not said.get("by_rate"):
        return False  # 1.31.0 (loop 2): unless the I0 count rate settles it (FILTER_RATE_RULE_ID)
    if label == "history" and (said.get("wording_from_answer") or not (
            history_settled(str(said.get("token") or "")) or said.get("by_evidence") or said.get("by_step_row"))):
        return False
    if label_value_problem(p["path"], item.get("value")) is not None:
        return False
    settled = set((said.get("by_rate") or {}).get("conflict_ids") or ()) if label == "filter" else set()
    return not any(ctx.choice(cf) is None and str(cf.get("conflict_id")) not in settled for rid in item["run_ids"]
                   for key in _FILL_KEYS[label] for cf in ctx.conflicts.get((rid, key), ()))


def _stale_follows(ctx: _Ctx, facts: Sequence[_Facts], items: Sequence[Mapping], held: Sequence[Mapping]) -> list[dict]:
    """r8 recheck HIGH: each group whose recorded follows answer names a run the CURRENT chains do not put right before
    it (a hold since: a shared run number, DEC-46/Q16; a tie; a before after an after; or another order), with why.
    Such an answer is never written (:func:`follows_link`) and the follows question asks again."""
    now = {i["group_id"]: i["value"]["follows_run_key"] for i in items}
    held_why = {g: h["reason"] for h in held for g in h.get("group_ids") or ()}
    group_of_key = {k: f.gid for f in facts for k in f.keys}
    out = []
    for f in facts:
        got = {json.dumps(d.get("value"), sort_keys=True) for r in f.runs
               if (d := ctx.answer(FOLLOWS_PATH, r)) is not None and d.get("decision") != "reject"}
        if len(got) != 1:
            continue
        value = json.loads(next(iter(got)))
        key = value.get("follows_run_key") if isinstance(value, Mapping) else None
        if key is None or now.get(f.gid) == key:
            continue
        before = str(key).split("@", 1)[0]
        why = (held_why.get(f.gid) or
               ("the files and answers now put it after another group" if f.gid in now else
                "the files and answers no longer put it in a chain") + f" (it was answered to follow {before})")
        out.append({"group_id": f.gid, "run_ids": list(f.runs), "first_file": f.stems[0], "follows": before,
                    "follows_group_id": group_of_key.get(key), "reason": why})
    return out


def current_follows(bundle: Mapping) -> dict[str, str]:
    """``{group id: why its recorded follows answer no longer holds}`` against the CURRENT holds and order (r8
    recheck HIGH): what :func:`follows_link` checks before it writes a link. Read once per export or validate."""
    p = next((x for x in proposals(bundle) if x["label"] == "follows"), None)
    return {s["group_id"]: s["reason"] for s in (p or {}).get("stale") or ()}


def _said_not_counter(bundle: Mapping, facts: Sequence[_Facts], items: list[dict]) -> tuple[list[dict], list[dict]]:
    """r review L4: groups proposed ONE sample id under the SAME conditions whose file names differ at a digit position
    a scientist said is not a run counter (``set_not_counter_positions``: there the numbers name different samples,
    electrodes or conditions, ``grouping.said_not_counter_caution``). The conditions are equal, so the number names
    another sample: both are held, never given one id. ``(items kept, held)``."""
    from . import grouping as G

    said_not = B.not_counter_positions(bundle)
    if not said_not:
        return items, []
    by_gid = {f.gid: f for f in facts}
    buckets: dict[tuple, list[dict]] = {}
    for i in items:
        buckets.setdefault((i["value"], by_gid[i["group_id"]].full_key), []).append(i)
    out_held: dict[str, dict] = {}
    for (_, _), its in buckets.items():
        if len(its) < 2:
            continue
        toks = {i["group_id"]: G._stem_tokens(i["first_file"]) for i in its}
        for p in sorted(said_not):
            seen: dict[str, list[dict]] = {}
            for i in its:
                t = toks[i["group_id"]]
                if len(t) >= p and t[p - 1].isdigit():
                    seen.setdefault(t[p - 1], []).append(i)
            if len(seen) > 1:
                d = said_not[p].get("decision_id")
                for i in (x for group in seen.values() for x in group):
                    f = by_gid[i["group_id"]]
                    out_held.setdefault(i["group_id"], _held(f, (
                        f"under the same conditions as another group proposed {i['value']!r}, its file name differs at "
                        f"position {p}, which a scientist said is not a run counter ({d}): the number may name another "
                        "sample")))
    return [i for i in items if i["group_id"] not in out_held], list(out_held.values())


def _slot_index(bundle: Mapping) -> dict[tuple[str, str | None], Mapping]:
    """``(path, run_id) -> label slot`` (the tag's and the electrode position's run_id is ``None``)."""
    return {(m["target_field_path"], m.get("run_id")): m for m in bundle.get("missing_values") or () if is_label_slot(m)}


def answered_electrode_position(bundle: Mapping) -> int | None:
    """The 1-based file-name position a scientist said is the electrode (question :data:`POSITION_PATH`), or ``None``
    while unanswered, deferred or answered "no number is the electrode" (``reject``)."""
    d = _answered(_slot_index(bundle).get((POSITION_PATH, None)),
                  B._decisions_by_target(bundle.get("scientist_decisions") or ()))
    return None if d is None or d.get("decision") == "reject" else _as_position(d.get("value"))


def _answered(slot: Mapping | None, decisions: Mapping) -> Mapping | None:
    if slot is None:
        return None
    d = decisions.get(("missing_value", slot["value_id"]))
    return d if d is not None and d.get("decision") not in B.NEUTRAL_DECISIONS else None


_WHAT = {"history": "cycling history", "sample_id": "sample id", "filter": "filter", "follows": "follows link",
         "tag": "tag", "electrode_position": "electrode position"}


def _files(rows: Sequence[Mapping], n: int = NAMED) -> str:
    names = [r.get("first_file") or ", ".join(r.get("first_files") or ()) for r in rows]
    return ", ".join(names[:n]) + (f" and {len(names) - n} more" if len(names) > n else "")


def _held_text(rows: Sequence[Mapping], qid: str, every: bool = False) -> str:
    shown = rows if every else rows[:3]
    return ("; ".join(f"{h.get('first_file') or ' + '.join(h.get('first_files') or ())}: {h['reason']}" for h in shown)
            + ("" if len(shown) == len(rows) else f"; and {len(rows) - len(shown)} more (`isaac bundle show <bundle_dir> "
                                                   f"question {qid}` lists every one with its readings)"))


def _text(p: Mapping, n_groups: int, n_runs: int) -> str:
    items, label = p["items"], p["label"]
    ex = items[:3]
    more = (f" `isaac bundle show <bundle_dir> question {p['question_id']}` lists every group."
            if len(items) > len(ex) else "")
    if label == "sample_id":
        first: dict[str, Mapping] = {}
        for i in items:
            first.setdefault(i["object"], i)
        n_obj, ex = len(first), list(first.values())
        positions = sorted({i["said"].get("position") for i in ex if i["said"].get("position")})
        from_answer = next((i["said"]["position_from"] for i in ex if i["said"].get("position_from")), None)
        where = (f"file-name position {', '.join(map(str, positions))}, the electrode position the scientist gave "
                 f"({from_answer})" if from_answer else
                 f"the number the grouping takes as the electrode or sample-instance number (sample_or_electrode_number, "
                 f"file-name position {', '.join(map(str, positions))}; each such number is read beside one sample name)")
        text = (f"Sample ids for {n_obj} physical sample(s) ({n_groups} group(s), {n_runs} run(s)). ISAAC reads {where} "
                "and proposes one id per electrode, scoped to this beamtime folder: "
                + "; ".join(f"electrode {i['said']['electrode']} ({i['first_file']}) -> {i['value']!r}"
                            + (" (the id given for its other groups)" if i["said"].get("as_given_for_this_electrode") else "")
                            for i in ex) + "."
                + " A sample id names one physical object and must be the same on every record of it. Confirm to "
                "record these ids, or give your own convention with --decision correct --value, using {electrode}, "
                "{sample} and {beamtime} (e.g. \"{sample}-e{electrode}\"). If this electrode was measured in another "
                "beamtime too, give the id used there.")
    elif label == "filter":
        n_val = len({json.dumps(i["value"]) for i in items})

        def source(i: Mapping) -> str:
            said = i.get("said") or {}
            if said.get("from_decisions"):
                return f"your answer {', '.join(said['from_decisions'])} to the files' disagreement"
            got = set(said.get("from") or ())
            return ("file name and scan header" if {"file name", "scan header"} <= got else
                    "file name" if "file name" in got else
                    f"the scan header's filter motor reads {i['fill']['filter']}" if "scan header" in got else "files")
        zero = sum(1 for i in items if i["fill"].get("filter") == 0)
        settled = [i for i in items if (i.get("said") or {}).get("overruled")]
        text = (f"The filter for {n_groups} group(s) ({n_runs} run(s)), into system.configuration.beam_attenuator (the "
                "portal vocabulary's key for it): the filter count a file name (rule bl15.filenames.filter_count.v1) "
                f"or the scan headers' filter motor states, written filter<n> ({n_val} value(s)). "
                + "; ".join(f"{i['first_file']} -> {i['value']!r} ({source(i)})" for i in ex)
                + (f"; and {len(items) - len(ex)} more groups." if len(items) > len(ex) else ".") + more
                + (f" filter0 ({zero} group(s)) is a count of 0: no filter in the beam." if zero else "")
                + (f" {len(settled)} group(s) take the filter their acquisition files recorded over the one their file "
                   "name states, by ISAAC's rule (" + settled[0]["said"]["overruled"]["rule"] + "), not yet confirmed "
                   "by the scientist: " + "; ".join(
                       f"{i['first_file']} -> {i['value']!r} (the file name says "
                       + " or ".join(repr(v) for v in i["said"]["overruled"]["file_name"]) + ")" for i in settled)
                   + ". Check these before confirming all; answer them on their own with --only group:<id>."
                   if settled else "")
                + " Confirm to record these, or give the scientist's own wording with --decision correct --value, using "
                "{filter} for the number (e.g. \"{filter} filters\"); for the groups with no filter, their own words "
                "with --only group:<id> (several --only in one call) --decision correct --value \"<words>\".")
    elif label == "history":
        text = (f"The sample's cycling history for {n_groups} group(s) ({n_runs} run(s)) whose file names write "
                f"{p['token']!r}, into context.electrochemistry.notes. Proposed wording: {items[0]['value']!r}. "
                + (p.get("number") or "It only splits the file-name token into words.")
                + " Confirm it, or give your own sentence with --decision correct --value \"<sentence>\"." + more)
    elif label == "follows":
        text = (f"Links between records of the same sample measured in sequence ({len(items)} link(s) in "
                f"{len(p.get('chains') or ())} chain(s)). For one sample (its confirmed sample id, else its electrode) "
                "under otherwise equal conditions, each later history stage follows the one before it, in the order of "
                "the run numbers (or, where those do not order them, the file-creation instants the files state). A "
                "stage is the scientist's own history answer where there is one, else the file-name token: "
                + "; ".join(f"{i['said']['after']} follows {i['said']['before']}"
                            + (f" (ordered by the start time you gave: {', '.join(i['said']['start_time_answers'])})"
                               if i["said"].get("start_time_answers") else "") for i in items) + "."
                + " Each link goes into the later record (rel follows, basis same_sample_id), only when both records "
                "carry the same sample id. Confirm to record them, or reject.")
    else:
        text = (f"One tag for every record of this beamtime, from the folder name {ex[0]['said']['folder']!r}: "
                f"{ex[0]['value'][0]!r}. Confirm it, or give your own with --decision correct --value (lowercase, "
                "hyphenated, at most 64 characters).")
    return text


def _runs_of(path: str, item: Mapping) -> list:
    return list(item["run_ids"]) if path not in (TAGS_PATH, POSITION_PATH) else [None]


def _base_question(qid: str, p: Mapping, **kw) -> dict:
    from . import questions as Q

    return {
        "question_id": qid,
        "partition": kw.pop("partition", p["partition"]),
        "tier": Q.TIER_OPTIONAL,
        "blocking": False,
        "affects_record": True,
        "why": ("Optional: a label that tells this beamtime's records apart (without it, records of one sample at one "
                "potential can share one body). Proposed from the files; nothing is written until a scientist answers."),
        "kind": KIND,
        "label": p["label"],
        "scope": "experiment",
        "target_field_path": p["path"],
        **kw,
        "allowed_values": None,
        "rule_id": RULE_ID,
    }


def _position_question(p: Mapping, include_answered: bool) -> dict | None:
    answered = p.get("answer") is not None
    if answered and not include_answered:
        return None
    qid = p["question_id"]
    rows = p["candidates"]
    said_not = sorted({c["position"] for c in rows if c.get("said_not_a_counter")})
    said_not_d = sorted({c["said_not_a_counter"] for c in rows if c.get("said_not_a_counter")})

    def row(c: Mapping) -> str:
        eg = ", ".join(f"{e['number']} in {e['file']}" for e in c["examples"])
        return (f"position {c['position']} (e.g. {eg}; {c['numbers']} different number(s), "
                + (f"{c['numbers_beside_several_sample_names']} of them read beside more than one sample name)"
                   if c["numbers_beside_several_sample_names"] else "each read beside one sample name)"))
    text = (f"Which file-name number is the electrode or physical sample? The files do not settle it for "
            f"{len(p['groups'])} group(s) ({len(p['runs'])} run(s)), so ISAAC proposes no sample id for them. "
            + (f"The positions that write a number (tokens counted from 1, split at _ and -): "
               + "; ".join(row(c) for c in rows) + "." if rows else
               "No file-name position that writes a number is left (a counter answer rules out "
               + ", ".join(map(str, p["ruled_out"])) + ").")
            + (f" A counter answer rules out position(s) {', '.join(map(str, p['ruled_out']))}." if p["ruled_out"] and rows else "")
            + (f" A scientist said position(s) {', '.join(map(str, said_not))} are not run counters "
               f"({', '.join(said_not_d)}); that alone does not say which one is the electrode." if said_not else "")
            + " Answer with --decision correct --value <position>; ISAAC then proposes one sample id per electrode from "
            "the number at that position (question " + question_id("sample_id") + "). If no file-name number is the "
            "electrode, --decision reject, and give each group its id with that question.")
    q = _base_question(qid, p, text=text,
                       applies_to={"groups": len(p["groups"]), "runs": len(p["runs"]), "targets": 1},
                       targets=[{"kind": "experiment", "id": "experiment"}],
                       per_scope_targets={"experiment": ["experiment"]},
                       proposals=[], not_proposed=[], hints=[],
                       candidate_positions=[dict(c) for c in rows], ruled_out_positions=list(p["ruled_out"]),
                       allowed_decisions=list(DECISIONS["electrode_position"]),
                       answer_command=(f'isaac bundle decide <bundle_dir> --question {qid} --decision correct --value '
                                       '<position> --by "<your name>"'))
    q["why"] = ("Optional: a sample id needs the electrode's number, and the files do not say which file-name number it "
                "is. Nothing is written until a scientist answers.")
    if include_answered:
        q["answered"] = answered
        q["answered_groups"] = len(p["groups"]) if answered else 0
    return q


def _stale_text(p: Mapping) -> str:
    stale = p.get("stale") or ()
    if not stale:
        return ""
    return (f" {len(stale)} follows answer(s) recorded earlier no longer hold and are not written at export: "
            + "; ".join(f"{x['first_file']}: {x['reason']}" for x in stale) + ". Where a link is proposed for that group "
            "now, it is asked again here; answer it with --only group:<id> (a bulk confirm never overwrites an answer).")


def _held_ending(held: Sequence[Mapping]) -> str:
    """r9 review LOW: what follows the held rows, by their kind. A held set is settled by what its reason names; a group
    whose conditions differ from its chain's has nothing to settle (its conditions are what its files state)."""
    sets = any(h.get("kind") != OFF_CONDITION for h in held)
    off = any(h.get("kind") == OFF_CONDITION for h in held)
    return ((" Settle what each held set's reason names and its links are proposed here." if sets else "")
            + (" A group whose conditions differ from its chain's is not linked, and there is nothing to answer for it "
               "here." if off else ""))


def _held_chains_question(p: Mapping, include_answered: bool) -> dict:
    qid = p["question_id"]
    held = p["not_proposed"]
    sets = [h for h in held if h.get("kind") != OFF_CONDITION]
    off = len(held) - len(sets)
    text = ((f"No follows link is proposed now: "
             + (f"ISAAC could not order {len(sets)} set(s) of groups of one sample under otherwise equal conditions"
                if sets else "")
             + ("; " if sets and off else "")
             + (f"{off} group(s) match a chain on sample id and stage but not on their conditions" if off else "")
             + ". " + _held_text(held, qid, every=True) + "." + _held_ending(held) if held else
             "No follows link is proposed now.") + _stale_text(p))
    q = _base_question(qid, p, text=text, applies_to={"groups": len({g for h in held for g in h["group_ids"]}),
                                                      "runs": 0, "targets": 0},
                       targets=[], per_scope_targets={f"group:{g}": [] for h in held for g in h["group_ids"]},
                       stale_answers=[dict(x) for x in p.get("stale") or ()],
                       proposals=[], not_proposed=[dict(h) for h in held], hints=[], allowed_decisions=[],
                       informational=True, lands_in_record=False,
                       answer_command=("# nothing to answer here: settle what each held set's reason names, then its links "
                                       "are asked" if sets else "# nothing to answer here"))
    q["why"] = "Informational: why no follows link is proposed for these groups."
    if include_answered:
        q["answered"] = False
        q["answered_groups"] = 0
    return q


def label_questions(bundle: Mapping, *, decisions: Mapping | None = None, groups: Sequence[Mapping] | None = None,
                    include_answered: bool = False) -> list[dict]:
    """The consolidated condition-label questions. A question drops out of the open list once every group it
    PROPOSES a value for holds an answer (``include_answered`` keeps it, with ``answered: true``); the groups it
    could not propose for (``not_proposed``) are then asked by its RESIDUAL question (partition
    :data:`RESIDUAL`, its own id). The one question that proposes nothing (``history=unsettled``) is open while one
    of its groups holds no answer. The electrode-position question is open until answered; the follows question
    that proposes nothing is informational: it says why each chain was held."""
    decisions = B._decisions_by_target(bundle.get("scientist_decisions") or ()) if decisions is None else decisions
    slots = _slot_index(bundle)

    def answered(path: str, item: Mapping) -> bool:
        if path == FOLLOWS_PATH:
            # r8 recheck: an answer for another pair than the one proposed now is asked again
            ds = [_answered(slots.get((path, r)), decisions) for r in _runs_of(path, item)]
            return all(d is not None and (d.get("decision") == "reject" or (d.get("value") or {}).get("follows_run_key")
                                          == item["value"]["follows_run_key"]) for d in ds)
        return all(_answered(slots.get((path, r)), decisions) is not None for r in _runs_of(path, item))

    fills_on = B.fills_apply(bundle)

    def filled(path: str, item: Mapping) -> bool:
        # 1.30.0: a proposal that fills its slots by rule (FILL_RULE_ID), none of them decided: not asked
        return bool(fills_on and item.get("fills")) and all(
            (m := slots.get((path, r))) is not None and decisions.get(("missing_value", m["value_id"])) is None
            for r in item["run_ids"])

    out = []
    for p in proposals(bundle, groups):
        path = p["path"]
        if p["label"] == "electrode_position":
            if (q := _position_question(p, include_answered)) is not None:
                out.append(q)
            continue
        if p["label"] == "follows" and (not p["items"] or (
                p.get("stale") and not include_answered and all(answered(path, i) for i in p["items"]))):
            # nothing to propose, or every proposed link answered while an earlier answer no longer holds: said
            out.append(_held_chains_question(p, include_answered))
            continue
        stale_text = _stale_text(p)
        by_rule = [i for i in p["items"] if not answered(path, i) and filled(path, i)]
        open_items = [i for i in p["items"] if not answered(path, i) and i not in by_rule]
        open_held = [h for h in p["not_proposed"] if h.get("run_ids") and not answered(path, h)]
        is_open = bool(open_items) or (not p["items"] and bool(open_held))
        residual = bool(p["items"]) and p["label"] in ("sample_id", "filter") and any(h.get("run_ids") for h in p["not_proposed"])
        # asked once every proposed group holds an answer (the label's own question lists them until then)
        rq = _residual_question(p, open_held, include_answered) if residual and not open_items and (
            include_answered or open_held) else None
        if not is_open and not include_answered:
            if rq is not None:
                out.append(rq)
            continue
        shown = p["items"] if include_answered else open_items
        done = len(p["items"]) - len(open_items) - len(by_rule)
        held = p["not_proposed"] if include_answered else [h for h in p["not_proposed"] if h not in shown]
        runs = [r for i in shown for r in i["run_ids"]]
        held_runs = [r for h in held for r in h.get("run_ids") or ()]
        groups_n = len({i["group_id"] for i in shown if i["group_id"]})
        qid = p["question_id"]
        if shown:
            text = _text({**p, "items": shown}, groups_n, len(runs))
        else:
            what = {"history": "the cycling history", "sample_id": "the physical sample",
                    "filter": "the filter"}.get(p["label"], p["label"])
            text = (f"The files do not settle {what} of {len(held)} group(s) ({len(held_runs)} run(s)), so ISAAC "
                    f"proposes nothing for {path}. Give each its value with --only group:<id> --decision correct "
                    "--value \"<value>\" (several --only in one call), or reject it.")
        if done and not include_answered:
            text += f" {done} group(s) hold an answer already and are not asked again."
        if by_rule:
            rules = " and ".join(sorted({fill_rule_of(i) for i in by_rule}))
            text += (f" {len(by_rule)} group(s) are filled from the files by rule {rules} (yellow) and shown in "
                     "the end review, not asked; an answer here replaces the fill.")
        text += stale_text
        if held:
            text += (f" Not proposed for {len(held)} " + ("set(s) of groups" if p["label"] == "follows" else "group(s)")
                     + (f" ({n_off} of them one group that matches a chain on sample id and stage but not on its "
                        "conditions)" if p["label"] == "follows" and (n_off := sum(1 for h in held if h.get("kind")
                                                                                     == OFF_CONDITION)) else "")
                     + ": " + _held_text(held, qid, every=p["label"] == "follows") + " (not_proposed)."
                     + (" Answer one with --only group:<id> --decision correct --value <value>, or leave it."
                        if p["label"] != "follows" else " Those are not linked."))
        allowed = list(DECISIONS[p["label"]]) if shown else ["correct", "reject"]
        targets = ([{"kind": "experiment", "id": "experiment"}] if path == TAGS_PATH else
                   [{"kind": "run", "id": r} for r in runs + (held_runs if not shown else [])])
        q = _base_question(
            qid, p, text=text,
            applies_to={"groups": groups_n if shown or path == TAGS_PATH else len(held),
                        "runs": len(runs) if shown else len(held_runs), "targets": len(targets)},
            targets=targets,
            per_scope_targets=({"experiment": ["experiment"]} if path == TAGS_PATH else
                               {f"group:{i['group_id']}": list(i["run_ids"]) for i in (shown or held) if i.get("group_id")}),
            proposals=[{**{k: i[k] for k in ("group_id", "run_ids", "value", "said", "first_file", "fill", "object")
                           if k in i}, **({"filled_by_rule": fill_rule_of(i)} if i in by_rule else {})} for i in shown],
            not_proposed=[dict(h) for h in held],
            hints=[{"kind": "label_proposal", "literal": i["value"] if not isinstance(i["value"], list) else i["value"][0],
                    "group_id": i["group_id"], "first_file": i["first_file"], "rule_id": RULE_ID}
                   for i in shown[:5] if p["label"] != "follows"],
            allowed_decisions=allowed,
            answer_command=((f'isaac bundle decide <bundle_dir> --question {qid} --decision confirm --by "<your name>"'
                             "   # one group only: add --only group:<group_id>") if shown else
                            (f'isaac bundle decide <bundle_dir> --question {qid} --only group:<group_id> '
                             '--decision correct --value "<value>" --by "<your name>"')))
        if include_answered:
            q["answered"] = not is_open
            q["answered_groups"] = done
        if by_rule:
            q["filled_groups"] = len(by_rule)
        out.append(q)
        if rq is not None:
            out.append(rq)  # after the label's own question
    return out


def _residual_question(p: Mapping, open_held: Sequence[Mapping], include_answered: bool) -> dict:
    """MED 4 (r8): the groups of a label ISAAC proposed nothing for, still asked once every proposed group is answered
    (a new id, :data:`RESIDUAL`; the label's own question keeps its id)."""
    qid = question_id(p["label"], RESIDUAL)
    held = [h for h in p["not_proposed"] if h.get("run_ids")] if include_answered else list(open_held)
    runs = [r for h in held for r in h["run_ids"]]
    what = _WHAT[p["label"]]
    text = (f"{len(held)} group(s) still have no {what}: ISAAC could not propose one, so nothing is written for "
            f"{p['path']} on their records until you answer. " + _held_text(held, qid, every=len(held) <= NAMED)
            + f". Give each its value with --only group:<id> --decision correct --value \"<value>\" (several --only in "
            "one call when they take one value), or reject to record that it is not written.")
    q = _base_question(qid, {**p, "partition": RESIDUAL}, text=text,
                       applies_to={"groups": len(held), "runs": len(runs), "targets": len(runs)},
                       targets=[{"kind": "run", "id": r} for r in runs],
                       per_scope_targets={f"group:{h['group_id']}": list(h["run_ids"]) for h in held},
                       proposals=[], not_proposed=[dict(h) for h in held], hints=[],
                       allowed_decisions=["correct", "reject"],
                       answer_command=(f'isaac bundle decide <bundle_dir> --question {qid} --only group:<group_id> '
                                       '--decision correct --value "<value>" --by "<your name>"'),
                       residual_of=p["question_id"])
    if include_answered:
        q["answered"] = not open_held
        q["answered_groups"] = len(held) - len(open_held)
    return q


def question_by_id(bundle: Mapping, qid: str) -> dict | None:
    """The label question ``qid`` (open or answered), or ``None`` when ``qid`` is not one."""
    return next((q for q in label_questions(bundle, include_answered=True) if q["question_id"] == qid), None)


def for_group(q: Mapping, scope: str) -> Mapping:
    """r8 LOW: a label question as one group's list shows it (``--scope group:<id>``): only that group's row, with a
    pointer to the whole question. Its id, and the unscoped question, are unchanged (a copy is returned)."""
    gid = scope[len("group:"):]
    mine = [i for i in q.get("proposals") or () if i.get("group_id") == gid]
    held = [h for h in q.get("not_proposed") or () if h.get("group_id") == gid or gid in (h.get("group_ids") or ())]
    if not mine and not held:
        return q
    runs = [r for i in (*mine, *held) for r in i.get("run_ids") or ()]
    pointer = (f" The question asks {q['applies_to'].get('groups')} group(s) in all: `isaac bundle show <bundle_dir> "
               f"question {q['question_id']}` shows every one.")
    if mine:
        i = mine[0]
        value = i["value"]["follows_run_key"].split("@")[0] if isinstance(i["value"], Mapping) else i["value"]
        text = (f"For this group ({i['first_file']}) ISAAC proposes {value!r} for {q['target_field_path']}"
                + (f" (it follows {i['said'].get('before')})" if q.get("label") == "follows" else "")
                + f". Confirm it for this group with --only {scope}, or give another value with --only {scope} "
                "--decision correct --value <value>." + pointer)
    else:
        h = held[0]
        text = (f"ISAAC proposes no {_WHAT.get(q.get('label'), q.get('label'))} for this group "
                f"({h.get('first_file') or ' + '.join(h.get('first_files') or ())}): {h['reason']}."
                + ("" if q.get("label") == "follows" else
                   f" Give its value with --only {scope} --decision correct --value <value>, or leave it.") + pointer)
    return {**q, "text": text, "proposals": [dict(i) for i in mine], "not_proposed": [dict(h) for h in held],
            "targets": [{"kind": "run", "id": r} for r in runs] if q.get("targets") else [],
            "per_scope_targets": {scope: runs}, "hints": [h for h in q.get("hints") or () if h.get("group_id") == gid],
            "applies_to": {**q["applies_to"], "groups_in_this_scope": 1}, "scoped_to_group": gid}


# --- decide -------------------------------------------------------------------------------------


class LabelRefused(ValueError):
    pass


def _object(item: Mapping) -> Any:
    """The physical object a sample-id proposal is of: its electrode number, case-folded (``None``: not proposed)."""
    return str((item.get("said") or {}).get("electrode") or "").casefold() or None


def _pattern_values(asked: Mapping, items: Sequence[Mapping], value: str) -> dict[str, Any]:
    label = asked["label"]
    names = SAMPLE_ID_PLACEHOLDERS if label == "sample_id" else FILTER_PLACEHOLDERS
    used = _PLACEHOLDER.findall(value)
    if sorted({u for u in used if u not in names}) or value.count("{") != len(used) or value.count("}") != len(used):
        raise LabelRefused(f"--value {value!r}: the placeholders it takes are "
                           + ", ".join("{" + n + "}" for n in names) + " (and no other braces). Nothing was recorded.")
    if used and any(i.get("value") is None for i in items):
        raise LabelRefused(f"--value {value!r} uses placeholders, but ISAAC proposed nothing for this group, so there "
                           "is nothing to fill them with: give the value itself. Nothing was recorded.")
    key = "electrode" if label == "sample_id" else "filter"
    distinct = {json.dumps(i["value"]) for i in items}
    if len(distinct) > 1 and key not in used:
        raise LabelRefused(f"--value {value!r} would give {len(distinct)} different proposals one value: put "
                           "{" + key + "} in it, or answer one group with --only group:<id>. Nothing was recorded.")
    return {i["group_id"]: _fill_sample_id(value, i.get("fill") or {}) for i in items}


def _values_for(asked: Mapping, items: Sequence[Mapping], decision: str, value: Any, *, same_sample: bool = False) -> dict[str, Any]:
    """``group_id -> value`` this answer records (``None`` for ``reject``). Refused with the reason."""
    label = asked["label"]
    if decision == "reject":
        if value is not None:
            raise LabelRefused("`reject` takes no --value. Nothing was recorded.")
        return {i["group_id"]: None for i in items}
    if decision == "confirm":
        if value is not None:
            raise LabelRefused("`confirm` records the proposed values; to give your own, use --decision correct "
                               "--value. Nothing was recorded.")
        return {i["group_id"]: i["value"] for i in items}
    if value is None:
        raise LabelRefused("`correct` needs --value. Nothing was recorded.")
    if label == "tag":
        return {i["group_id"]: [value] if isinstance(value, str) else value for i in items}
    if label == "history":
        return {i["group_id"]: value for i in items}
    if not isinstance(value, str):
        # a number given with --json: one filter for groups proposed one value (or one group), never for several
        if label == "filter" and len({json.dumps(i["value"]) for i in items}) == 1:
            return {i["group_id"]: value for i in items}
        names = SAMPLE_ID_PLACEHOLDERS if label == "sample_id" else FILTER_PLACEHOLDERS
        raise LabelRefused(f"--value for question {asked['question_id']} is one text pattern using "
                           + ", ".join("{" + n + "}" for n in names) + ". Nothing was recorded.")
    out = _pattern_values(asked, items, value)
    if label == "sample_id" and not same_sample:
        by_value: dict[str, set] = {}
        for i in items:
            by_value.setdefault(out[i["group_id"]], set()).add(_object(i) or i["group_id"])
        clash = [v for v, objs in by_value.items() if len(objs) > 1]
        if clash:
            raise LabelRefused(f"--value {value!r} gives two physical samples the same id ({clash[0]!r}): a sample id "
                               "names one object. Put {electrode} in it"
                               + (", or, if the scientist says these groups are one physical sample, add --same-sample"
                                  if all(_object(i) is None for i in items) else "") + ". Nothing was recorded.")
    return out


def _onlys(only: Any) -> list[str] | None:
    if only is None:
        return None
    return [only] if isinstance(only, str) else list(dict.fromkeys(only))


#: r9 review MED: the scientist's second statement that lets ``--same-sample`` join two groups whose names or roles
#: differ (:func:`_same_sample_caution`); never two different parsed sample names (:func:`_same_sample_problem`)
NAMES_DIFFER_OK = "--names-differ-ok"


def _sample_tokens(f: _Facts) -> set[str]:
    """r9 LOW 2: the tokens of ``f``'s file names that can name a sample: each that starts with a letter and is no
    cycling-history or filter token (a token starting with a digit is a number or a quantity: 060mV, 3hrs)."""
    from . import grouping as G

    return {t.casefold() for s in f.stems for t in G._stem_tokens(s)
            if t[:1].isalpha() and not _HISTORY.search(t) and not re.fullmatch(r"(?:filter|f)\d+", t, re.IGNORECASE)}


def _same_sample_caution(a: _Facts, b: _Facts) -> str | None:
    """r9 LOW 2 / review MED: why ISAAC does not join groups ``a`` and ``b`` on ``--same-sample`` alone, or ``None``:
    one is a standard or reference measurement and the other is not (a role read from the files, which a scientist
    cannot correct), or their file names share no word that can name a sample (a powder beside an electrode). Each side
    is read on the same basis: the parsed sample names when both have one (equal names share), else the file-name
    tokens of both. Neither proves two samples (one powder may be written ``Ir_IV_Oxide`` and ``IrO2``): the scientist
    may record the join with :data:`NAMES_DIFFER_OK`."""
    from . import grouping as G

    if (a.role == G.ROLE_REFERENCE) != (b.role == G.ROLE_REFERENCE):
        ref, other = (a, b) if a.role == G.ROLE_REFERENCE else (b, a)
        return (f"ISAAC reads {ref.stems[0]} as a standard or reference measurement and {other.stems[0]} as "
                f"{'a ' + other.role if other.role else 'not one'}")
    if a.names and b.names:
        return None  # equal parsed names (different ones are a problem, never a caution)
    ta, tb = _sample_tokens(a), _sample_tokens(b)
    if ta and tb and not ta & tb:
        return (f"the file names {a.stems[0]} and {b.stems[0]} share no word that can name a sample "
                f"({', '.join(sorted(ta))} against {', '.join(sorted(tb))})")
    return None


def _same_sample_problem(a: _Facts, b: _Facts, position: int | None) -> str | None:
    """MED 3 (r8): why groups ``a`` and ``b`` cannot be one physical sample by their own file names, or ``None``: their
    parsed sample names differ, or the numbers at the electrode position (where it is known) differ. Firm: no second
    statement lifts it (r9 review MED); a softer difference is :func:`_same_sample_caution`."""
    from . import grouping as G

    if a.names and b.names and a.names != b.names:
        return (f"{a.stems[0]} is sample {'/'.join(a.names_said)} and {b.stems[0]} is sample "
                f"{'/'.join(b.names_said)}")
    for p in sorted({x for x in (position, a.position, b.position) if x}):
        ta = [t[p - 1] for t in (G._stem_tokens(s) for s in a.stems) if len(t) >= p]
        tb = [t[p - 1] for t in (G._stem_tokens(s) for s in b.stems) if len(t) >= p]
        if ta and tb and ta[0].isdigit() and tb[0].isdigit() and ta[0].casefold() != tb[0].casefold():
            return (f"{a.stems[0]} writes {ta[0]} and {b.stems[0]} writes {tb[0]} at file-name position {p}, where the "
                    "electrode number is")
    return None


def _decide_position(bundle: dict, asked: Mapping, *, decision: str, value: Any, only: Any, by: str,
                     orcid: str | None, note: str | None) -> dict:
    """``decide --question`` on the electrode-position question: one beamtime-level slot."""
    from . import mutations as M
    from . import questions as Q

    qid = asked["question_id"]
    if only is not None:
        raise LabelRefused(f"Question {qid} is asked once for the beamtime: answer it without --only. Nothing was recorded.")
    if decision not in DECISIONS["electrode_position"]:
        raise LabelRefused(f"`{decision}` does not answer question {qid} ({KIND}); use one of: correct (with --value "
                           "<position>), reject. Nothing was recorded.")
    candidates = [c["position"] for c in asked.get("candidate_positions") or ()]
    p = None
    if decision == "correct":
        p = _as_position(value)
        if p is None or p not in candidates:
            raise LabelRefused(f"--value {value!r} is not one of the file-name positions that write a number here ("
                               + (", ".join(map(str, candidates)) or "none") + f"; see question {qid}). Nothing was "
                               "recorded.")
    elif value is not None:
        raise LabelRefused("`reject` takes no --value. Nothing was recorded.")
    # r8 review L1: the groups whose electrode the files settled before this answer (it applies to them too)
    settled_before = sum(1 for f in _facts(bundle, Q.live_groups(bundle)) if f.electrode is not None)
    slot = _slot_index(bundle).get((POSITION_PATH, None))
    added = []
    if slot is None:
        n = max((int(m["value_id"].split("-", 1)[1]) for m in bundle.get("missing_values") or ()
                 if re.fullmatch(r"miss-\d+", str(m.get("value_id")))), default=0)
        slot = B._missing(n, None, POSITION_PATH, "record",
                          SLOT_REASON.format(question=qid, what="which file-name number is the electrode"), {}, frozenset())
        slot["eligibility_for_official_record"] = slot_eligibility(B.STATE_MISSING, slot, None)
        bundle.setdefault("missing_values", []).append(slot)
        added.append(slot["value_id"])
    said = f"Answered with question {qid} ({KIND}, {RULE_ID})."
    try:
        r = M.record_decision(bundle, target_ids=[slot["value_id"]], decision=decision, value=p, by=by, orcid=orcid,
                              note=f"{note} {said}" if note else said)
    finally:
        M.drop_unrecorded_slots(bundle, added)
    recorded = len(r.get("recorded") or ())
    now = next((x for x in proposals(bundle) if x["label"] == "sample_id"), None) or {"items": [], "not_proposed": []}
    objs = {i["object"] for i in now["items"]}
    sid_q = question_id("sample_id")
    if not recorded:
        statement = f"Nothing new recorded: question {qid} already holds that answer."
    elif p is not None:
        statement = (f"Recorded: the electrode is file-name number {p} (question {qid}). It applies to every group of the "
                     "beamtime" + (f", including the {settled_before} whose electrode the files had settled" if
                                   settled_before else "")
                     + f". The sample-id question {sid_q} now proposes {len(objs)} id(s) for {len(now['items'])} "
                     f"group(s); {len(now['not_proposed'])} group(s) still get none. Read them back and confirm there.")
        # r8 review L1: one id over groups with every condition the same is the sign of a wrong position (two
        # electrodes that share a step number there): name them
        key_of = {f.gid: f.full_key for f in _facts(bundle, Q.live_groups(bundle))}
        same: list[str] = []
        by_id: dict[str, list[Mapping]] = {}
        for i in now["items"]:
            by_id.setdefault(i["value"], []).append(i)
        for v, its in by_id.items():
            keys: dict[str, list[str]] = {}
            for i in its:
                keys.setdefault(key_of.get(i["group_id"], ""), []).append(i["first_file"])
            same += [f"{v!r} would cover {' and '.join(fs)}, whose conditions are all the same" for fs in keys.values()
                     if len(fs) > 1]
        if same:
            statement += (" Check this position: " + "; ".join(same[:NAMED]) + (" and more" if len(same) > NAMED else "")
                          + ". If those are two physical samples, this is not the electrode number.")
    else:
        statement = (f"Recorded: no file-name number is the electrode (question {qid}). Give each group its id with "
                     f"question {sid_q} (--only group:<id> --decision correct --value <id>).")
    return {"statement": statement, "question_id": qid, "label": "electrode_position", "path": POSITION_PATH,
            "groups_recorded": 0, "slots_recorded": recorded, "slots_unchanged": len(r.get("unchanged") or ()),
            "values": [p] if p is not None else [None], "values_total": 1}


def _file_of_run(bundle: Mapping) -> dict[str, str]:
    return {r["run_id"]: str(r.get("stem") or r["run_id"]) for r in bundle.get("runs") or ()}


def decide(bundle: dict, asked: Mapping, *, decision: str, value: Any, only: Any, by: str,
           orcid: str | None, note: str | None, same_sample: bool = False, stamp: Mapping | None = None,
           names_differ_ok: bool = False) -> dict:
    """``decide --question`` on a label question, under the caller's lock, on ``bundle`` in memory (the caller
    saves). ``confirm`` records the proposed values; ``correct`` records the scientist's value (for ids and filters a
    pattern, ``{electrode}`` / ``{filter}``); ``reject`` records that the label is not written.

    WITHOUT ``--only`` an answer writes ONLY slots that hold no answer yet: a run already answered keeps its answer,
    and a group whose answered runs hold another value than this answer gives is left out whole and named
    (``kept``), never overwritten. ``--only group:<id>`` answers that one group (its answered runs too: the scientist
    named it), and also a group ISAAC proposed nothing for (``correct`` or ``reject`` only); several ``--only`` answer
    each of those groups with the one value. A sample id given for one group is the electrode's: it is recorded for
    every group of that electrode.

    A SAMPLE ID NAMES ONE PHYSICAL OBJECT. Refused when runs of another electrode hold (or are proposed) the id. A
    group ISAAC could not place (``not_proposed``) takes an id other runs hold or are proposed only with
    ``same_sample``: the scientist's statement that it is the same physical sample, said in the reply and the
    decision's note. Even then it is refused when the two groups' own file names state another sample name, or
    another number at the electrode position (MED 3, r8): firmly. It is held, unless the scientist also gives
    ``names_differ_ok`` (``--names-differ-ok``, said in the note and the reply), when one is a standard or reference
    and the other is not, or their file names share no word that can name a sample (r9). A later bulk answer that gives an electrode the id such a
    group holds is recorded and names it (``shares_id_with``). One decision per run's slot, through
    :func:`mutations.record_decision`."""
    from . import mutations as M
    from . import questions as Q

    qid, path, label = asked["question_id"], asked["target_field_path"], asked["label"]
    if label == "electrode_position":
        if same_sample:
            raise LabelRefused("--same-sample goes with the sample-id question. Nothing was recorded.")
        return _decide_position(bundle, asked, decision=decision, value=value, only=only, by=by, orcid=orcid, note=note)
    if asked.get("informational"):
        rows = asked.get("not_proposed") or ()
        raise LabelRefused(f"Question {qid} proposes no link: it says why each chain was held (" + _held_text(rows, qid)
                           + ")." + _held_ending(rows) + " Nothing was recorded.")
    if decision not in DECISIONS[label] or (decision == "confirm" and not asked["proposals"]):
        raise LabelRefused(f"`{decision}` does not answer question {qid} ({KIND}); use one of: "
                           f"{', '.join(asked['allowed_decisions'])}. Nothing was recorded.")
    onlys = _onlys(only)
    if names_differ_ok and not same_sample:
        raise LabelRefused(f"{NAMES_DIFFER_OK} goes with --same-sample. Nothing was recorded.")
    if same_sample and (label != "sample_id" or not onlys or decision != "correct"):
        raise LabelRefused("--same-sample goes with the sample-id question, --only group:<id> and --decision correct "
                           "--value <id>. Nothing was recorded.")
    full = {i["group_id"]: i for i in asked["proposals"]}
    held = {h["group_id"]: {**h, "value": None, "said": {}, "fill": {}} for h in asked.get("not_proposed") or ()
            if h.get("group_id") and h.get("run_ids")}
    decisions = B._decisions_by_target(bundle.get("scientist_decisions") or ())
    slots = _slot_index(bundle)
    file_of = _file_of_run(bundle)

    def answer_of(rid: Any) -> Mapping | None:
        return _answered(slots.get((path, rid)), decisions)

    def named(gid: str) -> str:
        i = full.get(gid) or held.get(gid) or {}
        return f"{i.get('first_file') or gid}"

    if onlys is not None:
        items: list[dict] = []
        for sc in onlys:
            gid = sc[len("group:"):] if sc.startswith("group:") else None
            if label == "tag" or gid is None or (gid not in full and gid not in held):
                raise LabelRefused(f"Question {qid} has no group {sc!r}"
                                   + (" (it is asked once for the beamtime: answer it without --only)" if label == "tag" else "")
                                   + ". Nothing was recorded.")
            if gid in held and (decision == "confirm" or label == "follows"):
                raise LabelRefused(f"ISAAC proposed nothing for {named(gid)} ({held[gid]['reason']}), so there is nothing "
                                   "to confirm" + (": it is not linked." if label == "follows" else
                                                   "; give the value with --decision correct --value <value>.")
                                   + " Nothing was recorded.")
            mine = [full.get(gid) or held[gid]]
            if label == "sample_id" and decision == "correct" and _object(mine[0]) is not None:
                # AN ID IS THE OBJECT'S: given for one group, it is recorded for every group of that electrode
                mine = [i for i in asked["proposals"] if _object(i) == _object(mine[0])]
            items += [i for i in mine if all(i["group_id"] != x["group_id"] for x in items)]
    else:
        items = list(asked["proposals"])
        if not items:
            raise LabelRefused(f"Question {qid} proposes nothing: answer each group with --only group:<id> "
                               "--decision correct --value <value> (several --only in one call). Nothing was recorded.")
    values = _values_for(asked, items, decision, value, same_sample=same_sample)
    for v in values.values():
        if v is not None and (problem := label_value_problem(path, v)) is not None:
            raise LabelRefused(f"{problem}; {v!r} cannot be the label. Nothing was recorded.")
    # WHICH SLOTS THIS ANSWER WRITES (r: never an earlier answer, unless --only names its group)
    kept: list[dict] = []
    write: list[tuple[dict, list]] = []
    for i in items:
        runs = _runs_of(path, i)
        if onlys is not None:
            write.append((i, runs))
            continue
        v = values[i["group_id"]]
        theirs = {rid: d for rid in runs if (d := answer_of(rid)) is not None}
        differ = {rid: d for rid, d in theirs.items()
                  if (d.get("decision") == "reject") != (decision == "reject")
                  or json.dumps(d.get("value"), sort_keys=True) != json.dumps(v, sort_keys=True)}
        if differ:
            rid, d = next(iter(differ.items()))
            kept.append({"group_id": i["group_id"], "first_file": i.get("first_file"), "run_id": rid,
                         "file": file_of.get(rid), "decision_id": d.get("decision_id"),
                         "holds": d.get("value") if d.get("decision") != "reject" else None,
                         "decision": d.get("decision"), "this_answer": v})
            continue
        rest = [rid for rid in runs if rid not in theirs]
        if rest:
            write.append((i, rest))
    if not write:
        if kept:
            raise LabelRefused(_kept_sentence(qid, kept, nothing=True))
        raise LabelRefused(f"Every group of question {qid} holds an answer already; to change one, add --only "
                           "group:<id>. Nothing was recorded.")
    joined: list[dict] = []
    shares: list[dict] = []
    if label == "sample_id" and decision != "reject":
        mine = {r for i, runs in write for r in runs}
        # every proposal of the label, not only the asked question's (a residual question proposes none)
        every = asked["proposals"] if asked.get("partition") != RESIDUAL else next(
            (p["items"] for p in proposals(bundle) if p["label"] == label), [])
        obj_of_run = {r: _object(i) for i in every for r in i["run_ids"]}
        facts = None
        # who holds each id now (an answer), or is proposed it (a proposal not yet answered)
        holders: dict[str, list[tuple[Any, str, str]]] = {}
        for (p, rid), m in slots.items():
            d = _answered(m, decisions)
            if p == SAMPLE_ID_PATH and rid not in mine and d is not None and d.get("decision") != "reject":
                holders.setdefault(json.dumps(d.get("value")), []).append((obj_of_run.get(rid), rid, "holds"))
        if onlys is not None:
            for i in every:
                if answer_of(i["run_ids"][0]) is None and not set(i["run_ids"]) & mine:
                    holders.setdefault(json.dumps(i["value"]), []).append((_object(i), i["run_ids"][0], "is proposed"))
        # the groups of this one call that are given one id together (several --only with --same-sample)
        together: dict[str, list[dict]] = {}
        for i, _ in write:
            together.setdefault(json.dumps(values[i["group_id"]]), []).append(i)
        for i, _ in write:
            v, me = values[i["group_id"]], _object(i)
            others = list(holders.get(json.dumps(v), ()))
            if same_sample:
                others += [(None, x["run_ids"][0], "is given it in this answer") for x in together[json.dumps(v)]
                           if x["group_id"] != i["group_id"] and _object(x) is None]
            for other, rid, how in others:
                if me is not None and other is not None:
                    if me != other:
                        raise LabelRefused(f"{v!r} {'is already' if how == 'holds' else 'is proposed as'} the sample id of "
                                           f"electrode {other} ({file_of.get(rid, rid)}): a sample id names one physical "
                                           "object. Nothing was recorded.")
                    continue
                if onlys is not None and not same_sample:
                    raise LabelRefused(
                        f"{file_of.get(rid, rid)} {'already holds' if how == 'holds' else 'is proposed'} {v!r}, and ISAAC "
                        f"does not read {named(i['group_id'])} as that electrode "
                        f"({(held.get(i['group_id']) or {}).get('reason') or 'its electrode is not settled'}). "
                        "A sample id names one physical object. If the scientist says it IS the same physical sample, "
                        "add --same-sample; otherwise give it another id. Nothing was recorded.")
                if onlys is not None:
                    if facts is None:
                        ctx = _Ctx(bundle)
                        facts = {r: f for f in _facts(bundle, Q.live_groups(bundle), ctx) for r in f.runs}
                    a, b = facts.get(i["run_ids"][0]), facts.get(rid)
                    pos = ctx.position[0] if ctx.position else None
                    two = a is not None and b is not None and a is not b
                    problem = _same_sample_problem(a, b, pos) if two else None
                    if problem:
                        raise LabelRefused(
                            f"--same-sample refused: {problem}. Their own file names give two different samples (or "
                            f"electrode numbers), so {v!r} cannot name both; {NAMES_DIFFER_OK} does not lift this. "
                            f"Give {named(i['group_id'])} its own id; if the file names are wrong, say so in the "
                            "beamtime notes and ask the beamline. Nothing was recorded.")
                    caution = _same_sample_caution(a, b) if two else None
                    if caution and not names_differ_ok:
                        raise LabelRefused(
                            f"--same-sample held: {caution}. That does not prove they are two samples (one sample can "
                            f"be named two ways), but ISAAC does not give {named(i['group_id'])} and "
                            f"{file_of.get(rid, rid)} one id ({v!r}) on --same-sample alone. If the scientist confirms "
                            f"they are one physical sample all the same, add {NAMES_DIFFER_OK} too: it is recorded in "
                            "the decision's note. Otherwise give it its own id. Nothing was recorded.")
                    joined.append({"group_id": i["group_id"], "with_run": rid, "with_file": file_of.get(rid, rid),
                                   "value": v, **({"names_differ": caution} if caution else {})})
                else:
                    shares.append({"group_id": i["group_id"], "first_file": i.get("first_file"), "with_run": rid,
                                   "with_file": file_of.get(rid, rid), "value": v})
    numbers = [int(m["value_id"].split("-", 1)[1]) for m in bundle.get("missing_values") or ()
               if re.fullmatch(r"miss-\d+", str(m.get("value_id")))]
    n = max(numbers, default=0)
    what = {"sample_id": "the physical sample's id", "filter": "the filter setting", "history": "the sample's history",
            "follows": "the record this run's record follows", "tag": "the beamtime's tag"}[label]
    reason = SLOT_REASON.format(question=qid, what=what)
    targets: dict[str, list[str]] = {}
    value_of: dict[str, Any] = {}
    added: list[str] = []
    for i, runs in write:
        v = values[i["group_id"]]
        key = json.dumps(v, sort_keys=True)
        value_of[key] = v
        for rid in runs:
            slot = slots.get((path, rid))
            if slot is None:
                slot = B._missing(n, rid, path, "run" if rid is not None else "record", reason, {}, frozenset())
                slot["eligibility_for_official_record"] = slot_eligibility(B.STATE_MISSING, slot, None)
                n += 1
                bundle.setdefault("missing_values", []).append(slot)
                slots[(path, rid)] = slot
                added.append(slot["value_id"])
            targets.setdefault(key, []).append(slot["value_id"])
    recorded, unchanged = 0, 0
    said = f"Answered with question {qid} ({KIND}, {RULE_ID})."
    if onlys is None and stamp is None:
        # r8 review H2: what a later disagreement answer may repeat for a new group: ONE answer to the whole question,
        # and, for the scientist's own wording, the pattern exactly as they gave it (stamped first, LOW 3)
        stamp = {"call": uuid.uuid4().hex[:12], "question": qid,
                 **({"pattern": value} if decision == "correct" and isinstance(value, str) else {})}
    differ = list(dict.fromkeys(j["names_differ"] for j in joined if j.get("names_differ")))
    differ_text = (differ[0] + (f" (and {len(differ) - 1} more such difference(s) with the other runs of that id)"
                                if len(differ) > 1 else "")) if differ else ""
    if joined:
        said += (" The scientist stated this group is the same physical sample as "
                 + ", ".join(sorted({j["with_file"] for j in joined})) + " (--same-sample)."
                 + (f" They confirmed it although {differ_text} ({NAMES_DIFFER_OK})." if differ else ""))
    # answers worth a check (answer_doubts): each write says the doubts of the answers it recorded
    # (mutations.record_decision); a check that fails says nothing and never stops the save
    doubts: dict[str, dict] = {}
    try:
        for key, ids in targets.items():
            r = M.record_decision(bundle, target_ids=ids, decision=decision, value=value_of[key], by=by, orcid=orcid,
                                  note=_stamped(stamp, said, note))
            recorded += len(r.get("recorded") or ())
            unchanged += len(r.get("unchanged") or ())
            for d in r.get("doubts") or ():
                doubts.setdefault(d["doubt_id"], d)
    finally:
        M.drop_unrecorded_slots(bundle, added)
    contradicts = list(dict.fromkeys(d["statement"] for d in doubts.values() if d["kind"] == "contradicts_files"))
    groups = [i["group_id"] for i, _ in write if i["group_id"]]
    n_runs = sum(len(runs) for i, runs in write if i["group_id"])
    verb = {"confirm": "Recorded the proposed", "correct": "Recorded your", "reject": "Recorded: no"}[decision]
    statement = (f"{verb} {path} for " + (f"{len(groups)} group(s) ({n_runs} run(s))" if groups else "the beamtime")
                 + f", question {qid}.")
    if label == "follows" and decision != "reject":
        statement += " Each link is written at export, into the later record, when both records carry the same sample id."
    if unchanged and not recorded:
        statement = f"Nothing new recorded: every group question {qid} reaches already holds that answer."
    if joined:
        statement += (f" Recorded as the same physical sample as {joined[0]['with_file']} ({joined[0]['value']!r}), "
                      "as the scientist stated (--same-sample)."
                      + (f" Recorded although {differ_text}, as the scientist confirmed ({NAMES_DIFFER_OK}); "
                         "the decision's note says so." if differ else ""))
    if shares:
        statement += (" " + "; ".join(f"{x['first_file']} now shares {x['value']!r} with {x['with_file']}, which a "
                                      "scientist gave that id on its own" for x in shares[:3])
                      + ": they are one physical sample in the records. If they are not, give one of them another id "
                      "with --only group:<id>.")
    if contradicts:
        # led by answer_doubts.WRITE_LEAD, which a dry run says as "It would be recorded as you gave it."; built by
        # answer_doubts.label_sentence, so a bulk path strips it from the row (answer_doubts.without_sentence)
        from . import answer_doubts as AD

        statement += " " + AD.label_sentence(list(doubts.values()))
    if kept:
        statement += " " + _kept_sentence(qid, kept)
    # MED 4 (r8): a bulk answer says which groups it could not reach (an --only answer names its own groups)
    left = _still_without(bundle, asked) if recorded and onlys is None else []
    if left:
        rq = (question_id(label, RESIDUAL) if label in ("sample_id", "filter") and asked.get("proposals") else
              asked["question_id"] if label in ("sample_id", "filter") else question_id("history", "history=unsettled"))
        statement += (f" {len(left)} group(s) still have no {_WHAT[label]}: {_files(left)}. ISAAC could not propose one; "
                      f"answer them with question {rq} (--only group:<id> --decision correct --value <value>), or leave "
                      "them.")
    return {"statement": statement, "question_id": qid, "label": label, "path": path,
            "groups_recorded": len(groups), "slots_recorded": recorded, "slots_unchanged": unchanged,
            "values": [value_of[k] for k in list(value_of)[:5]], "values_total": len(value_of),
            **({"kept": kept} if kept else {}), **({"same_sample": joined} if joined else {}),
            **({"shares_id_with": shares} if shares else {}), **({"doubts": list(doubts.values())} if doubts else {}),
            **({"contradicts_files": contradicts} if contradicts else {}),
            **({"still_without": [{"group_id": h["group_id"], "first_file": h.get("first_file"), "reason": h.get("reason")}
                                  for h in left]} if left else {})}


def _still_without(bundle: Mapping, asked: Mapping) -> list[dict]:
    """MED 4 (r8): the groups of ``asked``'s label ISAAC proposed nothing for that hold no answer (after this one)."""
    label = asked["label"]
    if label not in ("sample_id", "filter", "history"):
        return []
    decisions = B._decisions_by_target(bundle.get("scientist_decisions") or ())
    slots = _slot_index(bundle)
    out = []
    for p in proposals(bundle):
        if p["label"] != label or (label == "history" and p["partition"] != "history=unsettled"):
            continue
        for h in p["not_proposed"]:
            if h.get("run_ids") and any(_answered(slots.get((p["path"], r)), decisions) is None for r in h["run_ids"]):
                out.append(h)
    return out


def _kept_sentence(qid: str, kept: Sequence[Mapping], nothing: bool = False) -> str:
    """The groups an answer left out because some of their runs already hold another answer."""
    shown = "; ".join(f"{k.get('first_file')}: {k.get('file') or k['run_id']} holds "
                      + (f"{k['holds']!r}" if k.get("holds") is not None else f"a {k['decision']}")
                      + f" ({k['decision_id']})" for k in kept[:3]) + ("; …" if len(kept) > 3 else "")
    return ((f"Nothing was recorded: " if nothing else f"Left out {len(kept)} group(s) whose runs already hold another "
             "answer, never overwritten: ") + shown + f". To change one, answer question {qid} with --only group:<id>.")


# --- the readings' own disagreement questions ----------------------------------------------------


def _conflict_key(cf: Mapping) -> str:
    return str(cf.get("engine_conflict_id") or "").rsplit("::", 1)[-1]


def point_conflicts_at_labels(questions: list[dict], bundle: Mapping, group_of: Mapping[str, str]) -> None:
    """MED 5 (r8): a ``resolve_conflict`` question on a reading a label is proposed from (the filter, the cycling
    token, the electrode number) says, in its ``why``, which label question writes the field for its group, and that
    settling it here feeds that question. Its id, kind, scope and targets are unchanged."""
    cfs = {cf["conflict_id"]: cf for cf in bundle.get("conflicts") or () if _conflict_key(cf) in POINT_KEYS}
    if not cfs:
        return
    labels_by_group: dict[tuple[str, str], str] = {}
    for q in questions:
        if q.get("kind") == KIND and not q.get("informational"):
            for sc in q.get("per_scope_targets") or ():
                if sc.startswith("group:"):
                    labels_by_group.setdefault((q["label"], sc[len("group:"):]), q["question_id"])
    for q in questions:
        if q.get("kind") != "resolve_conflict" or not q.get("targets"):
            continue
        cf = cfs.get(q["targets"][0].get("id"))
        if cf is None:
            continue
        label = POINT_KEYS[_conflict_key(cf)]
        gids = sorted({group_of[r] for r in cf.get("run_ids") or () if r in group_of})
        if not gids:
            continue
        gid = gids[0]
        # r8 recheck LOW 2: the question that will CARRY the value once settled: the label's own (never its residual,
        # which takes only --only answers); for the history, the group's own token question, else the unsettled one
        lq = (question_id(label) if label != "history" else
              labels_by_group.get((label, gid)) or question_id(label, "history=unsettled"))
        q["label_question"] = lq
        generic = str(q.get("why") or "").startswith("The sources disagree")
        if q.get("no_record_field"):
            # the classification (and so the counts) is unchanged; its words are true again
            q["no_record_field"] = f"the {_WHAT[label]} reading, which only the condition-label question {lq} writes"
        carry = (f"Once you settle it, question {lq} proposes the value from your answer for this group; confirm it "
                 f"there with --only group:{gid}" if label != "history" else
                 f"Once you settle it, the history question of the token you choose proposes it for this group (until "
                 f"then, question {lq} takes your own sentence with --only group:{gid})")
        said = (f"The sources disagree about the {_WHAT[label]} reading of this group. Settling it here records which "
                f"reading is right. It does not write {LABELS[label]} by itself. {carry}. Only when you answered that "
                "question once for all its groups (no --only), and that answer still stands for every one of them, "
                "does your answer here also record it for this group, in that answer's form; the reply says which.")
        # a why that says something of its own (e.g. "Already decided: ...") is kept, and this is added after it
        q["why"] = said if generic else f"{q.get('why')} {said}"


def _whole_call(bundle: Mapping, q: Mapping, mine: Sequence[Mapping], decisions: Mapping,
                slots: Mapping) -> tuple[str, Mapping, list[Mapping]] | None:
    """r8 recheck MED 1 + 2 (§5): ``(call token, its first decision, the groups it covers)`` when EVERY other group of
    question ``q`` (all but ``mine``) holds, on EVERY run's slot, the CURRENT answer of one whole-question call (or a
    label this route recorded from it), and that call is still the current answer on every slot it wrote; else
    ``None``. A group answered on its own (--only), a group that joined later, a run a regroup added, or a withdrawn
    or deferred answer all make it ``None``."""
    path = q["target_field_path"]
    others = [i for i in q["proposals"] if i not in mine]
    if not others:
        return None
    token = None
    for i in others:
        for r in _runs_of(path, i):
            m = slots.get((path, r))
            d = decisions.get(("missing_value", m["value_id"])) if m else None
            st = _stamp(d)
            if d is None or st is None or d.get("decision") in B.NEUTRAL_DECISIONS or d.get("decision") == "reject":
                return None
            t = st.get("call") or st.get("fed")
            if not t or (token is not None and t != token):
                return None
            token = t
    calls = [d for d in bundle.get("scientist_decisions") or () if (_stamp(d) or {}).get("call") == token]
    if not calls:
        return None
    for d0 in calls:
        now = decisions.get(((d0.get("target") or {}).get("kind"), (d0.get("target") or {}).get("id")))
        st = _stamp(now)
        if now is None or st is None or (st.get("call") or st.get("fed")) != token or \
                now.get("decision") in B.NEUTRAL_DECISIONS:
            return None
    return token, calls[0], others


def _form_of(label: str, call: Mapping) -> tuple[str, Any] | None:
    """What a new group may be given from ONE whole-question call (:func:`_whole_call`), or ``None``:
    ``("proposal", None)`` when it confirmed ISAAC's proposals; ``("pattern", <their pattern>)`` when it gave their
    own wording with a placeholder, as STAMPED on the decision; ``("literal", <sentence>)`` for one history sentence
    (every group of a history question writes one file-name token). Never a pattern rebuilt from a value."""
    if call.get("decision") == "confirm":
        return ("proposal", None)
    if call.get("decision") != "correct":
        return None
    if label == "history" and isinstance(call.get("value"), str):
        return ("literal", call["value"])
    pattern = (_stamp(call) or {}).get("pattern")
    names = SAMPLE_ID_PLACEHOLDERS if label == "sample_id" else FILTER_PLACEHOLDERS
    if isinstance(pattern, str) and any("{" + n + "}" in pattern for n in names):
        return ("pattern", pattern)
    return None


def feed_from_conflicts(bundle: dict, conflict_ids: Sequence[str], *, by: str, orcid: str | None,
                        note: str | None = None) -> dict | None:
    """MED 5 (r8): after a scientist settled a disagreement on a label's reading, record that label for the group
    through :func:`decide` (``--only group:<id>``) ONLY when the scientist answered that label question with one
    whole-question call that is still the current answer of every other group (:func:`_whole_call`), and only in
    that call's form (:func:`_form_of`). Otherwise nothing is recorded and the reply says where the label is now
    proposed. ``{statement, recorded: [...]}`` or ``None``."""
    cfs = [cf for cf in bundle.get("conflicts") or () if cf.get("conflict_id") in set(conflict_ids)
           and _conflict_key(cf) in FEED_KEYS]
    if not cfs:
        return None
    runs = {r for cf in cfs for r in cf.get("run_ids") or ()}
    labels = {FEED_KEYS[_conflict_key(cf)] for cf in cfs}
    said, recorded = [], []
    for q in label_questions(bundle, include_answered=True):
        if q["label"] not in labels or not q.get("proposals"):
            continue
        path = q["target_field_path"]
        mine = [i for i in q["proposals"] if set(i["run_ids"]) & runs]
        if not mine:
            continue
        decisions = B._decisions_by_target(bundle.get("scientist_decisions") or ())
        slots = _slot_index(bundle)
        call = _whole_call(bundle, q, mine, decisions, slots)
        for i in mine:
            if any(_answered(slots.get((path, r)), decisions) is not None for r in i["run_ids"]):
                continue
            form = _form_of(q["label"], call[1]) if call else None
            if form is None:
                said.append(f"{i['first_file']}: question {q['question_id']} now proposes {i['value']!r} for {path}; "
                            "answer it there")
                continue
            value = (None if form[0] == "proposal" else form[1] if form[0] == "literal" else
                     _fill_sample_id(form[1], i.get("fill") or {}))
            covered = [x["first_file"] for x in call[2]]
            named = ", ".join(covered[:NAMED]) + (f" and {len(covered) - NAMED} more" if len(covered) > NAMED else "")
            try:
                r = decide(bundle, q, decision="confirm" if form[0] == "proposal" else "correct", value=value,
                           only=f"group:{i['group_id']}", by=by, orcid=orcid,
                           stamp={"fed": call[0], "from": list(i["said"].get("from_decisions") or ())},
                           note=(f"Recorded from the scientist's answer to the files' disagreement on this reading, "
                                 f"in the form of their one answer to the whole question ({call[1].get('decision_id')})."
                                 + (f" {note}" if note else "")))
            except LabelRefused as exc:
                said.append(f"{i['first_file']}: {path} not recorded ({exc})")
                continue
            if r.get("slots_recorded"):
                recorded.append({"group_id": i["group_id"], "first_file": i["first_file"], "path": path,
                                 "question_id": q["question_id"], "value": value if value is not None else i["value"],
                                 "covered_by": call[1].get("decision_id"), "covered_groups": covered})
                said.append(f"{i['first_file']}: also recorded {path} = {recorded[-1]['value']!r} (question "
                            f"{q['question_id']}), in the form of your one answer to that whole question "
                            f"({call[1].get('decision_id')}), which covered {named}")
    if not said:
        return None
    return {"statement": "Condition labels: " + "; ".join(said) + ".", "recorded": recorded}


# --- validate -----------------------------------------------------------------------------------


SAME_RECORD_WARNING = "same_sample_and_conditions"
UNPROPOSED_WARNING = "label_not_proposed"
STALE_FOLLOWS_WARNING = "follows_answer_no_longer_holds"


def record_warnings(bundle: Mapping, fresh: Sequence[tuple[str, Mapping, Mapping]], exportable: Sequence[str]) -> list[dict]:
    """r8 LOW and MED 4: ``validate``'s warnings about labels (never a refusal):

    * two ready records that carry one sample id and every condition the same (a repeat ``SYN_01`` and ``SYN_01a``,
      say): the portal would hold two records it cannot tell apart;
    * a ready record without a label ISAAC could not propose (``not_proposed``), while nobody answered it;
    * r8 recheck HIGH: a record whose recorded follows answer the current holds and order no longer support: written
      without the link, and the follows question asks again."""
    ready = set(exportable)
    out: list[dict] = []
    stale = current_follows(bundle) if any(comp.get("follows") for _, _, comp in fresh) else {}
    first_file = {g["group_id"]: g["member_run_keys"][0].split("@", 1)[0] for g in bundle.get("record_groups") or ()
                  if g.get("member_run_keys")}
    for gid, _, comp in fresh:
        if comp.get("follows") and gid in stale:
            out.append({"code": STALE_FOLLOWS_WARNING, "group_id": gid, "path": FOLLOWS_PATH, "needs": FOLLOWS_PATH,
                        "targets": [], "command": f"isaac bundle show <bundle_dir> question {question_id('follows')}",
                        "text": (f"{first_file.get(gid, gid)} is written without its follows link: its recorded answer no "
                                 f"longer holds ({stale[gid]}). Question {question_id('follows')} asks it again.")})
    seen: dict[str, list[tuple[str, Mapping]]] = {}
    for gid, draft, _ in fresh:
        fields = draft.get("fields") or {}
        if gid not in ready or SAMPLE_ID_PATH not in fields:
            continue
        key = json.dumps({p: (fields[p] or {}).get("value") for p in sorted(fields)
                          if p.split(".", 1)[0] in ("sample", "system", "context")}, sort_keys=True, default=str)
        seen.setdefault(key, []).append((gid, draft))
    from . import questions as Q

    stem_of = {r["run_key"]: str(r.get("stem")) for r in bundle.get("runs") or ()}
    first = {g["group_id"]: stem_of.get(g["member_run_keys"][0], g["group_id"]) for g in Q.live_groups(bundle)
             if g.get("member_run_keys")}
    # r8 review L3: groups a scientist kept apart (keep_apart on a merge candidate: a declined merge) are deliberate
    kept = [set(mc.get("group_ids") or ()) for mc in bundle.get("merge_candidates") or ()
            if (mc.get("merge_candidate_id") or mc.get("id")) in B.kept_apart(bundle)]
    for same in seen.values():
        if len(same) < 2:
            continue
        gids = {g for g, _ in same}
        if any(gids <= k for k in kept):
            continue
        files = [first.get(g, g) for g, _ in same]
        sid = (same[0][1]["fields"][SAMPLE_ID_PATH] or {}).get("value")
        for gid, _ in same:
            out.append({"code": SAME_RECORD_WARNING, "group_id": gid, "path": SAMPLE_ID_PATH, "needs": SAMPLE_ID_PATH,
                        "targets": [], "command": f"isaac bundle show <bundle_dir> group {gid}",
                        "text": (f"{len(same)} ready records carry one sample id ({sid!r}) and every condition the same: "
                                 + ", ".join(files) + ". The portal cannot tell them apart. If these are intended "
                                 "repeats, leave them. If they are one measurement, merge their groups; if one differs, "
                                 "give it its own label.")})
    left: dict[str, list[tuple[str, str]]] = {}
    decisions = B._decisions_by_target(bundle.get("scientist_decisions") or ())
    slots = _slot_index(bundle)
    for p in proposals(bundle):
        if p["label"] not in ("sample_id", "filter", "history") or not p["not_proposed"]:
            continue
        rq = (question_id(p["label"], RESIDUAL) if p["label"] != "history" else question_id("history", "history=unsettled"))
        if p["label"] != "history" and not p["items"]:
            rq = p["question_id"]
        for h in p["not_proposed"]:
            if h.get("group_id") in ready and h.get("run_ids") and all(
                    _answered(slots.get((p["path"], r)), decisions) is None for r in h["run_ids"]):
                left.setdefault(h["group_id"], []).append((p["label"], rq, h.get("first_file"), h.get("reason")))
    for gid, rows in left.items():
        out.append({"code": UNPROPOSED_WARNING, "group_id": gid, "path": LABELS[rows[0][0]], "needs": LABELS[rows[0][0]],
                    "targets": [],
                    "command": (f'isaac bundle decide <bundle_dir> --question {rows[0][1]} --only group:{gid} --decision '
                                'correct --value "<value>" --by "<your name>"'),
                    "text": (f"{rows[0][2]} is written without its " + " and ".join(_WHAT[r[0]] for r in rows)
                             + ": ISAAC could not propose " + ("it" if len(rows) == 1 else "them") + " ("
                             + "; ".join(f"{_WHAT[r[0]]}: {r[3]}" for r in rows) + "). Answer "
                             + ", ".join(f"question {r[1]}" for r in rows) + f" with --only group:{gid}, or leave it.")})
    return out


# --- fills (1.30.0) -----------------------------------------------------------------------------
#
# A label this module PROPOSES that :func:`_fills` passes fills its slot, yellow, by :data:`FILL_RULE_ID`, through the
# same machinery as every other fill: ``bundle.apply_derivations`` derives its state (``filled``) and the validator
# re-derives it; ``records.compose_group`` writes it as ``inferred`` with its derivation entry and the file lines it was
# read from; the end review lists it under the deductions and its yes binds it; the final check before an upload counts
# it. A save adds the slot that holds it (:func:`take_slots`), since a label slot otherwise exists only to hold an
# answer. Its question is then not asked for that group (:func:`label_questions`), and any decision on the slot (a
# defer included) replaces the fill. Answer memory never learns a label.

#: what each label's slot holds, in a slot's reason
_SLOT_WHAT = {"sample_id": "the physical sample's id", "filter": "the filter setting", "history": "the sample's history",
              "follows": "the record this run's record follows", "tag": "the beamtime's tag"}


def taken(bundle: Mapping, groups: Sequence[Mapping] | None = None) -> dict[tuple[str, str], dict]:
    """``{(path, run id): {value, label, question_id, group_id, said, first_file}}``: each run's label that fills by
    :data:`FILL_RULE_ID` now (empty for a bundle this build does not fill)."""
    if not B.fills_apply(bundle):
        return {}
    out: dict[tuple[str, str], dict] = {}
    for p in proposals(bundle, groups):
        for i in p["items"]:
            if i.get("fills"):
                for rid in i["run_ids"]:
                    out[(p["path"], rid)] = {"value": i["value"], "label": p["label"], "question_id": p["question_id"],
                                             "group_id": i["group_id"], "said": i.get("said") or {},
                                             "first_file": i.get("first_file")}
    return out


def _taken_of(bundle: Mapping, ctx: Mapping) -> dict:
    """:func:`taken`, read once per fill context (``bundle.fill_context``)."""
    hit = ctx.get("_labels_taken") if isinstance(ctx, Mapping) else None
    if hit is None:
        hit = taken(bundle)
        if isinstance(ctx, dict):
            ctx["_labels_taken"] = hit
    return hit


def label_fill_for(bundle: Mapping, m: Mapping, decision: Mapping | None, ctx: Mapping) -> tuple | None:
    """``(rule id, value, (), ())`` of :data:`FILL_RULE_ID` for label slot ``m``, else ``None``: never with any decision
    on the slot (a defer included), never for a bundle this build does not fill."""
    if not ctx.get("apply") or decision is not None or m.get("target_field_path") not in FILLED_LABEL_PATHS:
        return None
    hit = _taken_of(bundle, ctx).get((m.get("target_field_path"), m.get("run_id")))
    if hit is None or label_value_problem(m["target_field_path"], hit["value"]) is not None:
        return None
    return fill_rule_of(hit), hit["value"], [], []


def fill_rule_of(hit: Mapping) -> str:
    """The rule a filled label fills by: :data:`EVIDENCE_RULE_ID` for a bare-number history the beamtime's other
    written forms settle, else :data:`FILL_RULE_ID`."""
    said = hit.get("said") or {}
    if said.get("by_rate"):
        return FILTER_RATE_RULE_ID  # 1.31.0 (loop 2): the filter the I0 count rate settles
    if said.get("by_step_row"):
        return STEP_ROW_RULE_ID  # 1.32.0 (loop 3): the history the run's own logbook step row words
    return EVIDENCE_RULE_ID if said.get("by_evidence") else FILL_RULE_ID


def _run_candidates(bundle: Mapping, ctx: Mapping) -> dict[str, dict[str, list[Mapping]]]:
    """``{run id: {statement key: [its own candidates]}}``, read once per fill context."""
    hit = ctx.get("_labels_cands") if isinstance(ctx, Mapping) else None
    if hit is None:
        cands = {c["candidate_id"]: c for c in bundle.get("candidates") or ()}
        hit = {}
        for r in bundle.get("runs") or ():
            mine = hit.setdefault(r["run_id"], {})
            for cid in r.get("candidate_ids") or ():
                c = cands.get(cid)
                if c is not None and c.get("statement_key"):
                    mine.setdefault(c["statement_key"], []).append(c)
        if isinstance(ctx, dict):
            ctx["_labels_cands"] = hit
    return hit


def _fill_lines(bundle: Mapping, m: Mapping, hit: Mapping, ctx: Mapping) -> list[dict]:
    """The file lines a filled label of run ``m["run_id"]`` was read from, as the run's own candidates hold them: the
    electrode number and the sample name of its file name (a sample id), the filter its file name or scan header states
    (a filter), the cycling token of its file name (a history): one line per locator and literal (the run's first file
    that states it), at most :data:`_FILL_LINES`."""
    rid, label = m.get("run_id"), hit["label"]
    own = _run_candidates(bundle, ctx).get(rid) or {}
    keys = {"sample_id": (ELECTRODE_KEY, "sample_name"), "filter": ("filter",), "history": HISTORY_KEYS}[label]
    number = filter_number(str(hit["value"])[len("filter"):]) if label == "filter" else None
    token = str((hit.get("said") or {}).get("token") or "").casefold()
    out: list[dict] = []
    # 1.32.0 (loop 3): the step row a history is worded from is always cited, after the token
    step_line = ((hit.get("said") or {}).get("by_step_row") or {}).get("line")
    cap = _FILL_LINES - (1 if step_line else 0)
    for key in keys:
        for c in own.get(key, ()):
            for e in c.get("evidence") or ():
                lit = e.get("literal_value")
                if e.get("relation") not in (None, "supports") or lit in (None, ""):
                    continue
                if label == "filter" and filter_number(lit) != number:
                    continue  # a reading the recorded filter outranks is not where this one was read
                if label == "history" and str(lit).casefold() != token:
                    continue
                if label == "sample_id" and not str(e.get("locator") or "").startswith("filename"):
                    continue
                row = {"source_file": e.get("relative_path") or "(unlocated)", "locator": e.get("locator"),
                       "quote": str(lit), "method_id": e.get("method_id") or c.get("rule_id")}
                if all((x["locator"], x["quote"]) != (row["locator"], row["quote"]) for x in out):
                    out.append(row)
                if len(out) >= cap:
                    break
            if len(out) >= cap:
                break
        if len(out) >= cap:
            break
    if step_line:
        out.append({"source_file": step_line.get("file") or "(unlocated)", "locator": step_line.get("locator"),
                    "quote": str(step_line.get("quote")), "method_id": STEP_ROW_RULE_ID})
        return out
    if len(out) >= _FILL_LINES:
        return out
    # 1.30.0: a history the beamtime's other written forms settle cites them too (another name, a logbook note)
    for r in ((hit.get("said") or {}).get("by_evidence") or {}).get("lines") or ():
        row = {"source_file": r.get("file") or "(unlocated)", "locator": r.get("locator"), "quote": str(r.get("quote")),
               "method_id": EVIDENCE_RULE_ID}
        if all((x["source_file"], x["locator"], x["quote"]) != (row["source_file"], row["locator"], row["quote"])
               for x in out):
            out.append(row)
    return out


#: the most file lines one filled label cites per run
_FILL_LINES = 4


def _fill_reason(hit: Mapping) -> str:
    """What a filled label rests on, in a sentence (the question's own reason for its proposal)."""
    said, label = hit.get("said") or {}, hit["label"]
    if label == "sample_id":
        where = (f"the electrode position the scientist gave ({said['position_from']})" if said.get("position_from") else
                 "the number the grouping takes as the electrode, read beside one sample name")
        return (f"one id per electrode: electrode {said.get('electrode')} of sample {said.get('sample')}, file-name "
                f"position {said.get('position')} ({where}), scoped to this beamtime folder ({SAMPLE_ID_CONVENTION})")
    if label == "filter" and said.get("by_rate"):
        return str(said["by_rate"].get("why") or "").rstrip(".")
    if label == "filter":
        got = ", ".join(said.get("from") or ()) or "the files"
        return f"{hit['value']}: every reading of the group states that filter ({got}; bl15.filenames.filter_count.v1)"
    if said.get("by_evidence") or said.get("by_step_row"):
        return str(said.get("number") or "").rstrip(".")
    return f"the file-name token {said.get('token')!r} in words. {said.get('number') or ''}".strip()


def label_fill_witnesses(bundle: Mapping, m: Mapping, ctx: Mapping) -> tuple[list[dict], str | None]:
    """``(witnesses, note)`` of a label slot :data:`FILL_RULE_ID` filled, as the composer cites it: each file line it was
    read from (the deterministic reader's literal at its locator), and in ``note`` what it rests on. Re-derived, never
    trusted from the bundle."""
    hit = _taken_of(bundle, ctx).get((m.get("target_field_path"), m.get("run_id")))
    if hit is None:
        return [], None
    out = [{"source_type": "document", "source_file": row["source_file"], "locator": row["locator"],
            "quote": row["quote"], "method": "deterministic_parser", "method_id": row["method_id"],
            "relation": "supports"} for row in _fill_lines(bundle, m, hit, ctx)]
    return out, (f"A condition label proposed from the files (question {hit['question_id']}): {_fill_reason(hit)}. "
                 "Any answer to that question replaces it.")


def label_fill_basis(bundle: Mapping, m: Mapping, ctx: Mapping) -> dict:
    """What the end review binds a filled label by (``bundle.fill_evidence_sha256``): its proposal's question, group and
    readings, and the file lines it was read from. Any change to them returns a reviewed label to ``filled``."""
    hit = _taken_of(bundle, ctx).get((m.get("target_field_path"), m.get("run_id")))
    if hit is None:
        return {}
    return {"question_id": hit["question_id"], "group_id": hit["group_id"],
            "said": json.loads(json.dumps(hit.get("said") or {}, sort_keys=True, default=str)),
            "lines": [[r["source_file"], r["locator"], r["quote"]] for r in _fill_lines(bundle, m, hit, ctx)]}


def fill_reason(bundle: Mapping, m: Mapping, ctx: Mapping) -> str | None:
    """The plain reason a filled label rests on (the end review shows it), or ``None``."""
    hit = _taken_of(bundle, ctx).get((m.get("target_field_path"), m.get("run_id")))
    return f"proposed from the files: {_fill_reason(hit)}" if hit else None


def take_slots(bundle: dict) -> bool:
    """1.30.0, on a save: add the label slot each label that fills now needs (:func:`taken`, reason
    :data:`TAKEN_REASON`), and remove each such slot that no longer fills and that nothing names (no decision, review,
    exposure, question or reading): a slot exists only to hold a fill or an answer. A slot keeps its id while it is
    needed. Returns whether ``missing_values`` changed."""
    want = taken(bundle)
    named = {str((e.get("target") or {}).get("id")) for key in ("scientist_decisions", "exposures", "questions",
                                                                "ai_interpretations")
             for e in bundle.get(key) or () if isinstance(e, Mapping) and (e.get("target") or {}).get("kind") == "missing_value"}
    named |= {str((i.get("target") or {}).get("id")) for d in B.review_decisions(bundle)
              for i in d.get(B.REVIEW_ITEMS_KEY) or () if isinstance(i, Mapping)}
    before = list(bundle.get("missing_values") or ())
    keep, have, changed = [], set(), False
    for m in before:
        if is_label_slot(m):
            k = (m["target_field_path"], m.get("run_id"))
            if str(m.get("reason") or "").startswith(TAKEN_LEAD) and k not in want and str(m["value_id"]) not in named:
                changed = True
                continue
            have.add(k)
        keep.append(m)
    numbers = [int(m["value_id"].split("-", 1)[1]) for m in before if re.fullmatch(r"miss-\d+", str(m.get("value_id")))]
    n = max(numbers, default=0)
    for (path, rid), hit in want.items():
        if (path, rid) in have:
            continue
        reason = TAKEN_REASON.format(question=hit["question_id"], what=_SLOT_WHAT[hit["label"]])
        slot = B._missing(n, rid, path, "run", reason, {}, frozenset())
        slot["eligibility_for_official_record"] = slot_eligibility(B.STATE_MISSING, slot, None)
        keep.append(slot)
        have.add((path, rid))
        n += 1
        changed = True
    if changed:
        bundle["missing_values"] = keep
    return changed


# --- records ------------------------------------------------------------------------------------


def take_from_fields(fields: dict, report: dict) -> dict:
    """Move the tag and the follows label out of a draft's ``fields`` (neither is a scalar field):
    ``{"tags": [..], "tags_evidence": [...], "follows": {...}}``. The electrode position (an answer about the file
    names, never a record field) is dropped."""
    out: dict[str, Any] = {}
    if fields.pop(POSITION_PATH, None) is not None:
        report["filled"] = [f for f in report["filled"] if f["path"] != POSITION_PATH]
    env = fields.pop(TAGS_PATH, None)
    if env is not None and isinstance(env.get("value"), list):
        out["tags"] = list(env["value"])
        out["tags_evidence"] = list(env.get("evidence") or ())
    env = fields.pop(FOLLOWS_PATH, None)
    if env is not None and isinstance(env.get("value"), Mapping):
        filled = next((f for f in report["filled"] if f["path"] == FOLLOWS_PATH), None)
        report["filled"] = [f for f in report["filled"] if f["path"] != FOLLOWS_PATH]
        out["follows"] = {**dict(env["value"]), "evidence": list(env.get("evidence") or ()),
                          "from": list((filled or {}).get("from") or ())}
    return out


def order_by_follows(fresh: Sequence[tuple[str, dict, dict]], run_group: Mapping[str, str]) -> list:
    """``fresh`` with every group a follows label names before the group that follows it (otherwise unchanged)."""
    by_gid = {gid: (gid, d, c) for gid, d, c in fresh}
    after: dict[str, str] = {}
    for gid, _, comp in fresh:
        f = comp.get("follows") or {}
        target = run_group.get(f.get("follows_run_key"))
        if target and target != gid and target in by_gid:
            after[gid] = target
    out, done, busy = [], set(), set()

    def visit(gid: str) -> None:
        if gid in done or gid in busy:
            return
        busy.add(gid)
        if gid in after:
            visit(after[gid])
        busy.discard(gid)
        done.add(gid)
        out.append(by_gid[gid])

    for gid, _, _ in fresh:
        visit(gid)
    return out


def follows_link(gid: str, draft: Mapping, composition: Mapping, *, run_group: Mapping[str, str],
                 drafts: Mapping[str, Mapping], minted: Mapping[str, str],
                 stale: Mapping[str, str] | None = None) -> tuple[dict | None, list | None, str | None]:
    """``(link, evidence, why_not)`` for group ``gid``'s follows label: the link to the record of the group that
    holds the run it names, minted earlier in this export (``minted``: group -> record id). ``(None, None, why)``
    when it cannot be written; ``(None, None, None)`` when the group has no follows label. ``stale``
    (:func:`current_follows`): the groups whose recorded answer the CURRENT holds and order no longer support; their
    link is never written (r8 recheck HIGH: an answer given before a hold, or before the electrode position changed)."""
    f = composition.get("follows")
    if not f:
        return None, None, None
    if stale and gid in stale:
        return None, None, (f"its recorded follows answer no longer holds: {stale[gid]}; question "
                            f"{question_id('follows')} asks it again")
    target_gid = run_group.get(f.get("follows_run_key"))
    if target_gid is None or target_gid == gid:
        return None, None, "the run it follows is in no scientist-confirmed record group now"
    if target_gid not in minted:
        stem = str(f.get("follows_run_key") or "").split("@", 1)[0]
        return None, None, f"the record it follows ({stem}, group {target_gid}) was not exported"
    mine_env = (draft.get("fields") or {}).get(SAMPLE_ID_PATH) or {}
    theirs_env = ((drafts.get(target_gid) or {}).get("fields") or {}).get(SAMPLE_ID_PATH) or {}
    mine, theirs = mine_env.get("value"), theirs_env.get("value")
    if mine is None or theirs is None or mine != theirs:
        return None, None, ("the two records do not carry the same sample id (basis same_sample_id)"
                            if mine is not None and theirs is not None else
                            "both records need a confirmed sample id (basis same_sample_id)")
    if "inferred" in (mine_env.get("status"), theirs_env.get("status")):
        # 1.30.0: a link carries no colour of its own, so a sample id filled by rule (yellow) is no basis for one until
        # the scientist confirms it (an answer, or the end review's yes)
        return None, None, ("both records need a confirmed sample id (basis same_sample_id): a sample id filled from "
                            "the file names is confirmed by the end review or an answer")
    basis_said = {"run_numbers": "the run numbers", "start_times": "the file-creation instants"}.get(
        f.get("order_basis"), "the run numbers")
    link = {"rel": FOLLOWS_REL, "target": minted[target_gid], "basis": FOLLOWS_BASIS,
            "notes": (f"Same sample ({mine}), measured after the target record; the order is from {basis_said}, "
                      "confirmed by a scientist.")}
    evidence = list(f.get("evidence") or ()) + [{
        "source_type": "derivation", "rule": RULE_ID,
        "statement": (f"group {gid} follows group {target_gid}: the label names run {f.get('follows_run_key')}, held "
                      f"by group {target_gid}, whose record is {minted[target_gid]}"),
        "missing_value_ids": list(f.get("from") or ())}]
    return link, evidence, None


def with_link(draft: Mapping, link: Mapping, evidence: Sequence[Mapping]) -> dict:
    out = json.loads(json.dumps(draft))
    out["links"] = [*(out.get("links") or ()), dict(link)]
    out.setdefault("block_evidence", {})[f"links:{link['rel']}|{link['target']}|{link['basis']}"] = list(evidence)
    return out


def order_records_by_links(paths: Sequence[Any], links_of: Mapping[str, Sequence[str]]) -> list:
    """Record files with each link's target before the record that links to it (otherwise in the given order):
    the portal looks a link's target up in the records it already holds."""
    by_id = {p.name[: -len(".json")]: p for p in paths}
    out, done, busy = [], set(), set()

    def visit(rid: str) -> None:
        if rid in done or rid in busy or rid not in by_id:
            return
        busy.add(rid)
        for t in links_of.get(rid) or ():
            visit(t)
        busy.discard(rid)
        done.add(rid)
        out.append(by_id[rid])

    for p in paths:
        visit(p.name[: -len(".json")])
    return out

