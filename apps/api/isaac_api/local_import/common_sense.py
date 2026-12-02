"""RESOLVE BY COMMON SENSE, AS YELLOW (slice 5h, DEC-106; bundle format 1.27.0, fill rule set 8).

THE OWNER'S DIRECTION (Krish, 29 Nov 2026): "all these needs you questions i feel like a lot of it can be observed…
remember we mark them as yellow and they can be submitted, it's up to the user because they acknowledge the issues if
they don't check it, plus the record can always be edited again so it's okay. Resolve as much of the questions as you
can by yourself. Use common sense."

Every resolution here is YELLOW, carries its reason and evidence, is listed in the end review (`bundle review`) and the
final check before an upload, and any scientist answer beats it. Nothing is invented with no evidence at all: where the
evidence is absent or evenly split, the question is still asked.

* :func:`operando_fill_basis` (``isaac.fill.operando_from_held_potential.v1``): a run held at a set potential in an
  electrolyte, shown electrochemical, takes ``operando`` while the scientist gave no convention, unless the beamtime's
  own words say ``in situ`` (then ``in_situ``); both words: asked.
* :func:`scale_fill_basis` (``isaac.fill.scale_from_beamtime.v1``): a run that holds a potential takes the ONE potential
  scale the beamtime's logbook names; none or several: asked.
* :func:`reaction_kind_fill_basis` (``isaac.fill.reaction_kind_from_electrochemistry.v1``): a run held at a potential in
  electrolyte with a stated electrochemical reaction takes drive ``electrochemical`` and catalysis ``heterogeneous`` (the
  schema's own words: "a solid catalyst, electrodes included").
* :func:`condition_weight` (``isaac.fill.condition_by_evidence_weight.v1``): a disagreement about a condition of a run
  where the evidence has a clear weight (the measured count rate matches one filter reading and not the other; or two
  independent kinds of source agree against one) is taken by the weight, and the group with it.
* :func:`duplicate_number_notes` (``isaac.group.duplicate_number_distinct_names.v1``): a file number two runs share,
  whose names differ in the rest, holds neither group.
* :func:`logbook_remarks` (``isaac.group.logbook_remark_kept.v1``): a logbook remark that something went wrong keeps its
  record, quoted; only a remark that says to discard it is still asked.
* :func:`curve_warning_split` (``isaac.processing.warned_curve.v1``): a processed curve whose only warnings are QC
  warnings or review flags goes into its record, yellow, the warnings shown.

Pure: reads the bundle (and the fill context it is given), writes nothing. Stdlib only.
"""

from __future__ import annotations

import re
from typing import Any, Iterable, Mapping, Sequence

from . import bundle as B

# --- 1. the environment: operando unless the beamtime's own words say in situ ------------------------------------------

#: the words a beamtime's own sheet, logbook or readme uses for its potential-held measurements
_IN_SITU = re.compile(r"(?i)\bin[\s_\-]?situ\b")
_OPERANDO = re.compile(r"(?i)\boperando\b")
#: the source types whose words are the beamtime's own (``bl15.classify``): the logbook, the shared readme, a sheet
LOGBOOK_SOURCE_TYPES = frozenset({"beamtime_notes", "shared_readme", "metadata_sheet", "spreadsheet", "document"})
_MAX_WHERE = 5


def _source_type(src: Mapping | None) -> str | None:
    return ((src or {}).get("classification") or {}).get("source_type")


def _logbook_source_ids(bundle: Mapping) -> set[str]:
    """The sources whose words are the beamtime's own notes: the logbook, the readme, a metadata sheet (never an
    acquisition file, a scan export or a macro)."""
    return {str(s.get("source_id")) for s in bundle.get("sources") or ()
            if isinstance(s, Mapping) and _source_type(s) in LOGBOOK_SOURCE_TYPES}


def _beamtime_texts(bundle: Mapping, ctx: Mapping) -> list[dict]:
    """Every literal of the beamtime's OWN notes this bundle keeps, each ``{"text", "where", "run_ids"}``: the readme's
    header lines, the logbook's data-quality notes, its extended-context lines, the literals of candidates read from it,
    and the quotes of Claude readings whose check passed against one of its files. Read once per fill context."""
    cached = ctx.get("_beamtime_texts") if isinstance(ctx, Mapping) else None
    if cached is not None:
        return cached
    path_of = {str(s.get("source_id")): s.get("relative_path") for s in bundle.get("sources") or () if isinstance(s, Mapping)}
    notes = _logbook_source_ids(bundle)
    out: list[dict] = []
    for h in (bundle.get("experiment") or {}).get("beamtime_header_lines") or ():
        if isinstance(h, Mapping) and h.get("literal"):
            out.append({"text": str(h["literal"]), "where": f"{h.get('relative_path') or 'the readme'} {h.get('locator') or ''}".strip(),
                        "run_ids": None})
    # 1.27.0: the logbook's lines that name a potential reference, kept by the import with their section's file numbers
    run_of_number: dict[int, list[str]] = {}
    for r in bundle.get("runs") or ():
        if isinstance(r.get("legacy_number"), int):
            run_of_number.setdefault(r["legacy_number"], []).append(r["run_id"])
    for h in (bundle.get("experiment") or {}).get("potential_reference_lines") or ():
        if isinstance(h, Mapping) and h.get("literal"):
            nums = h.get("file_numbers")
            runs = sorted({rid for n in nums or () for rid in run_of_number.get(n, ())}) if nums is not None else None
            out.append({"text": str(h["literal"]), "where": f"{h.get('relative_path') or 'the logbook'} {h.get('locator') or ''}".strip(),
                        "run_ids": runs or None, "path": h.get("relative_path"), "locator": h.get("locator")})
    for n in bundle.get("data_quality_notes") or ():
        if isinstance(n, Mapping) and n.get("text"):
            out.append({"text": str(n["text"]), "where": f"{path_of.get(str(n.get('source_id'))) or 'the logbook'} {n.get('locator') or ''}".strip(),
                        "run_ids": list(n.get("run_ids") or ()) or None})
    for e in bundle.get("extended_context") or ():
        if isinstance(e, Mapping) and str(e.get("source_id")) in notes and isinstance(e.get("raw_literal"), str):
            out.append({"text": e["raw_literal"], "where": f"{e.get('relative_path')} {e.get('locator') or ''}".strip(),
                        "run_ids": None})
    for c in bundle.get("candidates") or ():
        for ev in c.get("evidence") or ():
            if (isinstance(ev, Mapping) and str(ev.get("source_id")) in notes and ev.get("method") != "ai_interpretation"
                    and isinstance(ev.get("literal_value"), str)):
                out.append({"text": ev["literal_value"], "where": f"{ev.get('relative_path')} {ev.get('locator') or ''}".strip(),
                            "run_ids": [c.get("run_id")] if c.get("run_id") else None})
    source_of = ctx.get("source_of") or {}
    for i in bundle.get("ai_interpretations") or ():
        if not isinstance(i, Mapping) or not i.get("quote") or B.reading_quote_problem(i, source_of) is not None:
            continue
        files = [f for f in (i.get("quote_check") or {}).get("files") or () if isinstance(f, Mapping)]
        if not any(str(f.get("source_id")) in notes for f in files):
            continue
        t = i.get("target") if isinstance(i.get("target"), Mapping) else {}
        target = (ctx.get("target_of") or {}).get((str(t.get("kind")), str(t.get("id")))) or {}
        runs = list(i.get("run_ids") or ()) or ([target["run_id"]] if target.get("run_id") else [])
        out.append({"text": str(i["quote"]), "where": f"{i.get('source_path')} {i.get('excerpt_locator') or ''}".strip(),
                    "run_ids": runs or None, "interpretation_id": i.get("interpretation_id")})
    if isinstance(ctx, dict):
        ctx["_beamtime_texts"] = out
    return out


def beamtime_environment_words(bundle: Mapping, ctx: Mapping) -> dict[str, list[str]]:
    """``{"operando": [where, ...], "in_situ": [where, ...]}``: where the beamtime's OWN notes (and any environment value
    a file or sheet of it states) say each word."""
    out: dict[str, list[str]] = {"operando": [], "in_situ": []}
    for t in _beamtime_texts(bundle, ctx):
        for key, rx in (("in_situ", _IN_SITU), ("operando", _OPERANDO)):
            if rx.search(t["text"]) and t["where"] not in out[key]:
                out[key].append(t["where"])
    for c in bundle.get("candidates") or ():
        if c.get("target_field_path") == B.ENVIRONMENT_PATH and c.get("value") in out:
            d = (ctx.get("decision_of") or {}).get(("candidate", str(c.get("candidate_id"))))
            if d is not None and d.get("decision") == "reject":
                continue
            where = next((f"{e.get('relative_path')} {e.get('locator') or ''}".strip() for e in c.get("evidence") or ()
                          if isinstance(e, Mapping)), str(c.get("candidate_id")))
            if where not in out[c["value"]]:
                out[c["value"]].append(where)
    return out


#: what the series rule says of a run held at a potential with no logbook section of its own
SERIES_BECAUSE = ("the same electrochemical series as the other held runs of this beamtime; its own logbook says "
                  "nothing")


_SECTION_LOCATOR = re.compile(r"\(in `|\(file number \d+\)|table \d+ row \d+")


def _section_evidence(e: Mapping) -> bool:
    """A notes witness that speaks of a SECTION (a ``Sample N`` heading's statement, a File Number row, a table cell),
    never a line about the whole beamtime."""
    if _SECTION_LOCATOR.search(str(e.get("locator") or "")):
        return True
    return any(isinstance(n, Mapping) and isinstance(n.get("to"), Mapping)
               and (n["to"].get("section") or n["to"].get("file_numbers") or n["to"].get("named_samples"))
               for n in e.get("normalization") or ())


def _logbook_bound_runs(bundle: Mapping, ctx: Mapping) -> set[str]:
    """The runs that have a logbook section of their OWN: a File Number row that names them, a quality note that names
    them, a candidate whose notes evidence is their section (a ``Sample N`` statement, a table row), or a reference line
    of their section. A beamtime-wide line, a reference line before any section, or a reading reaching every run is no
    section of a run's own (the coordinator's diagnosis on the real beamtime)."""
    cached = ctx.get("_bound_runs") if isinstance(ctx, Mapping) else None
    if cached is not None:
        return cached
    notes = _logbook_source_ids(bundle)
    out = {r["run_id"] for r in bundle.get("runs") or () if r.get("note_rows") or r.get("data_quality_note_ids")}
    for n in bundle.get("data_quality_notes") or ():
        out.update(n.get("run_ids") or ())
    for c in bundle.get("candidates") or ():
        if c.get("run_id") and any(isinstance(e, Mapping) and str(e.get("source_id")) in notes and _section_evidence(e)
                                   for e in c.get("evidence") or () if e.get("method") != "ai_interpretation"):
            out.add(c["run_id"])
    run_of_number: dict[int, list[str]] = {}
    for r in bundle.get("runs") or ():
        if isinstance(r.get("legacy_number"), int):
            run_of_number.setdefault(r["legacy_number"], []).append(r["run_id"])
    for h in (bundle.get("experiment") or {}).get("potential_reference_lines") or ():
        for n in (h.get("file_numbers") or ()) if isinstance(h, Mapping) else ():
            out.update(run_of_number.get(n, ()))
    if isinstance(ctx, dict):
        ctx["_bound_runs"] = out
    return out


def _all_reactions(bundle: Mapping, ctx: Mapping, held: set[str] | None = None) -> set[str]:
    return set(_reaction_values(bundle, ctx, held))


def _reaction_values(bundle: Mapping, ctx: Mapping, held: set[str] | None = None) -> dict[str, list[tuple[str, str]]]:
    """Every reaction value this bundle holds for the held runs (``held``; every run when ``None``) or the beamtime, in
    any state that is not rejected or conflicting: a file value or an answer (as decided), and a quote-checked reading
    (stated or inferred) of the reaction — what the reading rules fill or guess (the coordinator's follow-up: on the
    real beamtime OER is held only as inferred readings)."""
    names: dict[str, list[tuple[str, str]]] = {}
    rids = {r.get("run_id") for r in bundle.get("runs") or ()} if held is None else set(held)
    decisions = {str(d.get("decision_id")) for d in bundle.get("scientist_decisions") or ()}
    for rid in rids | {None}:
        for ref, v in _run_reactions(bundle, rid, ctx):
            names.setdefault(str(v), []).append(("decision" if ref in decisions else "candidate", ref))
    for pool in ("checked", "checked_inferred"):
        for key, readings in (ctx.get(pool) or {}).items():
            obj = (ctx.get("target_of") or {}).get(key) or {}
            if obj.get("target_field_path") not in REACTION_PATHS or obj.get("run_id") not in rids | {None}:
                continue
            d = (ctx.get("decision_of") or {}).get(key)
            if d is not None and d.get("decision") == "reject":
                continue
            for i in readings:
                if i.get("proposed_value") is not None:
                    names.setdefault(str(i["proposed_value"]), []).append(("reading", str(i.get("interpretation_id"))))
    return {k: list(dict.fromkeys(v)) for k, v in names.items()}


def series_context(bundle: Mapping, ctx: Mapping) -> dict | None:
    """1.27.0 (DEC-106, the coordinator's real-beamtime follow-up): the beamtime's held runs form ONE electrochemical
    series when every held run that has a logbook section of its own is shown electrochemical (its electrolyte, cell,
    reaction or control: the held-potential corroboration), there is at least one, every reaction the beamtime states
    is electrochemical and they are one value, and no run held at a potential is said to be dry, as-is, open circuit
    or without electrolyte (a non-electrochemical setup). ``{"runs", "reaction"}`` (``reaction`` the one stated, or
    ``None``), else ``None``."""
    if isinstance(ctx, Mapping) and "_series" in ctx:
        return ctx["_series"]
    held = ctx.get("held_potential") or {}
    facts = held.get("runs") or {}
    beamtime = held.get("beamtime") or {}
    out = None
    if not beamtime.get("blocked"):
        bound = _logbook_bound_runs(bundle, ctx)
        setup_blocked = [f for f in facts.values() if f["setpoints"] and f["blocked"]
                         and not str(f["blocked"]).startswith(("a reference", "not a measurement", "its record group"))]
        sectioned = [rid for rid, f in facts.items() if f["setpoints"] and not f["blocked"] and rid in bound]
        held_ids = {rid for rid, f in facts.items() if f["setpoints"] and not f["blocked"]}
        values = _reaction_values(bundle, ctx, held_ids)
        names = set(values)
        if (sectioned and not setup_blocked and names <= ELECTROCHEMICAL_REACTIONS and len(names) <= 1
                and all(facts[r]["corroboration"] or beamtime.get("corroboration") for r in sectioned)):
            reaction = next(iter(names)) if names else None
            # review I2: what states the reaction, and a couple of the series' own witnesses (what shows those runs
            # electrochemical), so a fill resting on the series cites them
            witnesses = list(dict.fromkeys(ref for r in sorted(sectioned)[:2]
                                           for ref in B.run_corroboration(held, r)[:2]))
            out = {"runs": sorted(sectioned), "reaction": reaction,
                   "reaction_refs": (values.get(reaction) or [])[:3] if reaction else [], "witnesses": witnesses}
    if isinstance(ctx, dict):
        ctx["_series"] = out
    return out


def _series_basis(bundle: Mapping, rid: str, ctx: Mapping) -> dict | None:
    """The series rule for ONE run held at its own set-point with NO logbook section of its own and nothing that shows
    it electrochemical by itself: ``{"corroboration": [("series", <runs>)], "series": ...}``, else ``None``."""
    facts = ((ctx.get("held_potential") or {}).get("runs") or {}).get(rid)
    if not facts or facts["blocked"] or not facts["setpoints"] or rid in _logbook_bound_runs(bundle, ctx):
        return None
    series = series_context(bundle, ctx)
    if series is None:
        return None
    return {"corroboration": [*series["witnesses"], ("series", f"{len(series['runs'])} held runs")], "series": series}


#: review I4: the environment convention the scientists GAVE for potential-held runs, by facility and beamline (the
#: beamline scientists' answer recorded for a real SSRL BL15-2 beamtime: every potential-held run operando, DEC-98).
#: The operando default reaches only a beamtime whose folder and SPEC headers name that facility and beamline
#: (``bundle.facility_identified``); anywhere else, with no word in the beamtime's own notes, the convention is asked.
OPERANDO_CONVENTIONS: Mapping[tuple[str, str], dict] = {
    ("SSRL", "BL15-2"): {"value": "operando",
                         "given": "the convention the scientists gave for potential-held runs at this beamline "
                                  "(SSRL BL15-2: operando)"},
}


def convention_here(ctx: Mapping) -> dict | None:
    """The stored convention of the beamline the folder and the SPEC headers agree on, else ``None``."""
    found = ctx.get("facility") or {}
    return OPERANDO_CONVENTIONS.get((str(found.get("facility") or ""), str(found.get("beamline") or "")))


def operando_fill_basis(m: Mapping, ctx: Mapping) -> dict | None:
    """:data:`bundle.FILL_OPERANDO_RULE_ID` for ONE undecided missing environment, else ``None``: the run qualifies as
    held at a potential in electrolyte and shown electrochemical (:func:`bundle.environment_basis`, every refusal of the
    convention rule kept), NO scientist gave the beamtime's convention (their answer, or per_run, decides), the
    beamtime's own words do not say BOTH words (an even split: asked), and no reading of the run's environment says
    another value. The value is ``in_situ`` when the beamtime's own words say in situ (and not operando), else
    ``operando`` (the scientists' answer for this beamtime family)."""
    bundle = ctx.get("_bundle")
    conv = ctx.get("env_convention")
    basis = B.environment_basis(m, ctx)
    series = None
    if basis is None and bundle is not None:
        # 1.27.0 (the real-beamtime follow-up): a run with no section of its own in a single electrochemical series
        loose = B.environment_basis(m, ctx, require_corroboration=False)
        series = _series_basis(bundle, m.get("run_id"), ctx) if loose is not None and not loose["corroboration"] else None
        if series is not None:
            basis = {**loose, "corroboration": series["corroboration"]}
    if basis is None:
        return None
    if conv is not None:
        # the scientist's word for the beamtime decides: the convention rule fills the runs it covers; a series run it
        # does not reach takes that word (operando or in situ), and per_run fills nothing
        if series is None or conv.get("value") not in B.ENVIRONMENT_CONVENTION_FILLS:
            return None
        return {**basis, "value": conv["value"], "words": [],
                "because": f"{SERIES_BECAUSE}; you gave this beamtime's word as {conv['value']}", "series": True}
    words = beamtime_environment_words(bundle, ctx) if bundle is not None else {"operando": [], "in_situ": []}
    said = {k for k, v in words.items() if v}
    if said == {"operando", "in_situ"}:
        return None  # the beamtime's own words say both: evenly split, asked
    here = convention_here(ctx)
    if not said and here is None:
        return None  # review I4: no word in the beamtime's notes and no convention given for this beamline: asked
    value = "in_situ" if said == {"in_situ"} else ("operando" if said == {"operando"} else here["value"])
    if B.value_problem(B.ENVIRONMENT_PATH, value) is not None:
        return None
    if any(v is not None and not B._same_fill_value(B.ENVIRONMENT_PATH, v, value) for _, v, _s in basis["env_readings"]):
        return None  # a reading of the run's environment says another word: asked
    because = (f"the beamtime's own notes say in situ ({'; '.join(words['in_situ'][:3])})" if value == "in_situ"
               and said else (f"the beamtime's own notes say operando ({'; '.join(words['operando'][:3])})" if said
                              else here["given"]))
    if series is not None:
        because = f"{SERIES_BECAUSE}; {because}"
    return {**basis, "value": value, "words": words.get(value, [])[:_MAX_WHERE], "because": because,
            **({"series": True} if series is not None else {})}


def operando_candidate_basis(bundle: Mapping, c: Mapping, ctx: Mapping) -> dict | None:
    """:data:`bundle.FILL_OPERANDO_RULE_ID` for ONE undecided environment CANDIDATE: the beamtime's own logbook or sheet
    states the word (operando or in situ) for a run held at its own set-point in electrolyte and shown electrochemical
    (the logbook lexicon's reading, held for review, DEC-71), no scientist gave the convention, the beamtime's own words
    are not split between the two, and nothing else reads the run's environment otherwise. Its value is the word the
    beamtime states."""
    if ctx.get("env_convention") is not None or c.get("target_field_path") != B.ENVIRONMENT_PATH:
        return None
    value, rid = c.get("value"), c.get("run_id")
    if value not in B.ENVIRONMENT_CONVENTION_FILLS or rid is None or ENVIRONMENT_PATH_NOT_FILLABLE(c):
        return None
    notes = _logbook_source_ids(bundle)
    if not any(isinstance(e, Mapping) and str(e.get("source_id")) in notes and e.get("relation") != "contradicts"
               for e in c.get("evidence") or ()):
        return None  # only the beamtime's own notes or sheet speak for the beamtime's word
    if any(isinstance(e, Mapping) and e.get("relation") == "contradicts" for e in c.get("evidence") or ()):
        return None
    if (ctx.get("real_conflict_ids_of") or ctx.get("conflict_ids_of") or {}).get(c.get("candidate_id")):
        return None
    held = ctx.get("held_potential") or {}
    facts = (held.get("runs") or {}).get(rid)
    beamtime = held.get("beamtime") or {}
    if not facts or facts["blocked"] or beamtime.get("blocked") or not facts["setpoints"]:
        return None
    corroboration = B.run_corroboration(held, rid)  # 1.28.0: the run's own section before a general line
    if not B.run_corroboration_any(held, rid) or B._other_reading_dissents(c, ctx):
        return None
    if B._ai_disagrees(ctx, ("candidate", str(c.get("candidate_id"))), B.ENVIRONMENT_PATH, value):
        return None
    words = beamtime_environment_words(bundle, ctx)
    if {k for k, v in words.items() if v} == {"operando", "in_situ"}:
        return None
    return {"setpoints": list(facts["setpoints"]), "corroboration": corroboration, "env_readings": [],
            **({"corroboration_note": n} if (n := B.corroboration_note(held, rid)) else {}),
            "value": value, "words": words.get(value, [])[:_MAX_WHERE],
            "because": f"the beamtime's own notes say {value.replace('_', ' ')} ({'; '.join(words.get(value, [])[:3])})"}


def ENVIRONMENT_PATH_NOT_FILLABLE(c: Mapping) -> bool:  # noqa: N802 - a named predicate
    """A candidate state no fill may take (conflicting, unmapped, recorded only)."""
    return c.get("extracted_state") not in (B.STATE_CANDIDATE_EXTRACTED, B.STATE_NEEDS_REVIEW)


def operando_reason(basis: Mapping) -> str:
    """Review I3: what the run IS (held at a set potential in an electrolyte: an electrochemical measurement), never a
    claim that a reaction ran at that potential."""
    refs = [r for k, r in (basis.get("corroboration") or ()) if k != "series"]
    return (f"held at a set potential in an electrolyte (an electrochemical measurement; its own files give the "
            f"set-point: {', '.join(basis.get('setpoints') or [])}"
            + (f"; shown electrochemical by {', '.join(refs[:5])}" if refs else "") + f"); {basis.get('because')}; "
            f"so {basis.get('value')} (yellow, and any answer replaces it)")


# --- 2. the potential scale the logbook names ----------------------------------------------------------------------------

def logbook_scales(bundle: Mapping, ctx: Mapping) -> dict[str, list[dict]]:
    """``{scale: [{"where", "run_ids", "text"}]}``: every potential scale the beamtime's own notes NAME, with where
    (``vs reference`` names none)."""
    cached = ctx.get("_logbook_scales") if isinstance(ctx, Mapping) else None
    if cached is not None:
        return cached
    out: dict[str, list[dict]] = {}
    for t in _beamtime_texts(bundle, ctx):
        # review I5: every reference-electrode name, in any case or spelling, even one the field cannot take (NHE)
        for word in sorted(B.reference_scales(t["text"])):
            out.setdefault(word, []).append({"where": t["where"], "run_ids": t["run_ids"], "text": t["text"],
                                             "interpretation_id": t.get("interpretation_id"), "path": t.get("path"),
                                             "locator": t.get("locator")})
    # review I5: a value of the scale a file or sheet gives for ANY run is a scale named too
    for c in bundle.get("candidates") or ():
        d = (ctx.get("decision_of") or {}).get(("candidate", str(c.get("candidate_id"))))
        if c.get("target_field_path") == B.SCALE_FILL_PATH and not (d is not None and d.get("decision") == "reject"):
            v = c.get("value")
            names = B.reference_scales(v) or ({str(v)} if v is not None else {"(a value no reader could read)"})
            for word in names:
                out.setdefault(word, []).append({"where": str(c.get("candidate_id")), "run_ids": [c.get("run_id")]
                                                 if c.get("run_id") else None, "text": str(v), "interpretation_id": None,
                                                 "path": None, "locator": None})
    if isinstance(ctx, dict):
        ctx["_logbook_scales"] = out
    return out


def scale_fill_basis(bundle: Mapping, m: Mapping, ctx: Mapping) -> dict | None:
    """:data:`bundle.FILL_SCALE_RULE_ID` for ONE undecided missing potential scale of a run, else ``None``: the run holds
    a potential set-point the record can carry (a scale is needed only beside one), the beamtime's logbook names EXACTLY
    ONE scale (``vs reference`` names none; two names: asked), the field takes it, and nothing dissents (another reading
    or value of the scale for the run or the beamtime, a disagreement of the sources). ``own_section``: the run's own
    logbook section names it."""
    path, rid = m.get("target_field_path"), m.get("run_id")
    if path != B.SCALE_FILL_PATH or rid is None or m.get("extracted_state", B.STATE_MISSING) != B.STATE_MISSING:
        return None
    if path not in ctx["writable"] or B.is_answer_slot(m):
        return None
    if not B._run_setpoints(bundle, rid, B.POTENTIAL_SETPOINT_PATH, ctx):
        return None
    scales = logbook_scales(bundle, ctx)
    if len(scales) != 1:
        return None
    (value, where), = scales.items()
    if B.value_problem(path, value) is not None or B._beamtime_target_dissents(m, path, value, ctx):
        return None
    # a scientist's answer of another scale for any run of this beamtime splits the evidence: asked
    for d in (ctx.get("decision_of") or {}).values():
        t = d.get("target") or {}
        obj = (ctx.get("target_of") or {}).get((str(t.get("kind")), str(t.get("id"))))
        if (obj is not None and obj.get("target_field_path") == path and d.get("decision") in B.CONFIRMING_DECISIONS
                and (v := B.final_value(obj.get("value"), d)) is not None and not B._same_fill_value(path, v, value)):
            return None
    own = [w for w in where if w["run_ids"] and rid in w["run_ids"]]
    return {"value": value, "where": list(dict.fromkeys(w["where"] for w in where))[:_MAX_WHERE], "own_section": bool(own),
            "readings": sorted({str(w["interpretation_id"]) for w in where if w.get("interpretation_id")}),
            # 1.27.0: the logbook lines the import kept (``experiment.potential_reference_lines``), as witnesses
            "lines": [{"path": w["path"], "locator": w["locator"], "text": w["text"]} for w in where if w.get("path")][:3]}


def scale_reason(basis: Mapping) -> str:
    where = "; ".join(basis.get("where") or ())
    if basis.get("own_section"):
        return f"this run's own logbook section names {basis.get('value')} ({where}), the only scale this logbook names"
    return (f"the only scale this logbook names is {basis.get('value')} ({where}); this run's own section says only "
            "'vs reference' or names none")


# --- 3. the reaction's drive and catalysis ---------------------------------------------------------------------------

#: the reaction tokens that are electrochemical (the schema's context.reaction.name list, electrochemistry part)
ELECTROCHEMICAL_REACTIONS = frozenset({"CO2RR", "CORR", "OER", "HER", "ORR", "HOR", "NRR", "N2RR", "NO3RR",
                                       "urea_synthesis", "AOR", "FOR", "UOR", "CER", "H2O2_electrosynthesis",
                                       "water_splitting"})
#: the field -> its value, in the schema's own words (catalysis: "heterogeneous (a solid catalyst, electrodes included)")
REACTION_KIND_VALUES: Mapping[str, str] = {"context.reaction.drive": "electrochemical",
                                           "context.reaction.catalysis": "heterogeneous"}
REACTION_PATHS = ("context.electrochemistry.reaction", "context.reaction.name")
#: a sample form that may be a dissolved catalyst: catalysis is then the scientist's word
_NOT_SOLID_FORMS = frozenset({"solution", "liquid", "dispersion", "suspension", "colloid", "ink"})


def _run_reactions(bundle: Mapping, rid: str, ctx: Mapping) -> list[tuple[str, Any]]:
    """``[(candidate or decision id, reaction)]`` stated for the run (or the beamtime): a candidate no scientist rejected,
    its value as decided, or a scientist's answer to a missing reaction."""
    decision_of = ctx.get("decision_of") or {}
    conflict_ids_of = ctx.get("conflict_ids_of")
    out = []
    for c in bundle.get("candidates") or ():
        if c.get("target_field_path") in REACTION_PATHS and c.get("run_id") in (rid, None):
            d = B.candidate_decision(bundle, c, decision_of, conflict_ids_of)
            if d is not None and d.get("decision") == "reject":
                continue
            if c.get("extracted_state") == B.STATE_CONFLICTING and d is None:
                continue
            v = B.final_value(c.get("value"), d, c.get("readings"))
            if v is not None:
                out.append((str(c.get("candidate_id")), v))
    for m in bundle.get("missing_values") or ():
        if m.get("target_field_path") in REACTION_PATHS and m.get("run_id") in (rid, None):
            d = decision_of.get(("missing_value", str(m.get("value_id"))))
            if d is not None and d.get("decision") in B.CONFIRMING_DECISIONS:
                v = B.final_value(None, d)
                if v is not None:
                    out.append((str(d.get("decision_id")), v))
    return out


def reaction_kind_fill_basis(bundle: Mapping, m: Mapping, ctx: Mapping) -> dict | None:
    """:data:`bundle.FILL_REACTION_KIND_RULE_ID` for ONE undecided missing reaction drive or catalysis of a run, else
    ``None``: the run is held at its own set-point in an electrolyte and shown electrochemical, never blocked (a
    reference or alignment run, a run whose name or files say dry, as-is, open circuit or no electrolyte: an ex situ
    run keeps the 5f behaviour, needing neither), every reaction stated for it is electrochemical (one at least), the
    sample is not stated as a solution (catalysis only), and nothing dissents."""
    path, rid = m.get("target_field_path"), m.get("run_id")
    if path not in REACTION_KIND_VALUES or rid is None or m.get("extracted_state", B.STATE_MISSING) != B.STATE_MISSING:
        return None
    if path not in ctx["writable"] or B.is_answer_slot(m):
        return None
    held = ctx.get("held_potential") or {}
    facts = (held.get("runs") or {}).get(rid)
    beamtime = held.get("beamtime") or {}
    if not facts or facts["blocked"] or beamtime.get("blocked") or not facts["setpoints"]:
        return None
    corroboration = B.run_corroboration(held, rid)  # 1.28.0: the run's own section before a general line
    series_note = None
    if not B.run_corroboration_any(held, rid):
        sb = _series_basis(bundle, rid, ctx)  # 1.27.0: a run with no section of its own in one electrochemical series
        if sb is None:
            return None
        corroboration, series_note = sb["corroboration"], SERIES_BECAUSE
    if any(v is not None and str(v) == "ex_situ" for _, v in [*ctx["readings_of"].get((rid, B.ENVIRONMENT_PATH), ()),
                                                               *ctx["readings_of"].get((None, B.ENVIRONMENT_PATH), ())]):
        return None
    # a scientist's answer of the run's environment other than operando / in situ (ex situ, in silico): no reaction ran
    decision_of = ctx.get("decision_of") or {}
    for kind, rows, key in (("candidate", bundle.get("candidates") or (), "candidate_id"),
                            ("missing_value", bundle.get("missing_values") or (), "value_id")):
        for o in rows:
            if o.get("target_field_path") != B.ENVIRONMENT_PATH or o.get("run_id") not in (rid, None):
                continue
            d = decision_of.get((kind, str(o.get(key))))
            if d is not None and d.get("decision") in B.CONFIRMING_DECISIONS:
                v = B.final_value(o.get("value") if kind == "candidate" else None, d)
                if v is not None and v not in B.ENVIRONMENT_CONVENTION_FILLS:
                    return None
    reactions = _run_reactions(bundle, rid, ctx)
    names = {str(v) for _, v in reactions}
    decisions = {str(d.get("decision_id")) for d in bundle.get("scientist_decisions") or ()}
    refs = [("decision" if r in decisions else "candidate", r) for r, _ in reactions]
    if not names:
        # 1.27.0: its section states the cell or electrolyte but no reaction (or it has no section): the beamtime's one
        # stated reaction, when every reaction it states is that one electrochemical value
        series = series_context(bundle, ctx)
        if series is None or series["reaction"] is None:
            return None
        names = {series["reaction"]}
        refs = list(series.get("reaction_refs") or ())
        series_note = series_note or ("the beamtime's one stated reaction; this run's own section names none")
    if not names <= ELECTROCHEMICAL_REACTIONS:
        return None
    if path == "context.reaction.catalysis":
        forms = {str(v).casefold() for _, v in [*ctx["readings_of"].get((rid, "sample.sample_form"), ()),
                                                *ctx["readings_of"].get((None, "sample.sample_form"), ())] if v is not None}
        if forms & _NOT_SOLID_FORMS:
            return None
    value = REACTION_KIND_VALUES[path]
    if B.value_problem(path, value) is not None or _kind_dissents(m, path, value, ctx):
        return None
    return {"value": value, "reactions": sorted(names), "reaction_refs": refs[:_MAX_WHERE],
            "setpoints": list(facts["setpoints"]), "corroboration": corroboration,
            **({"corroboration_note": n} if not series_note and (n := B.corroboration_note(held, rid)) else {}),
            **({"series": series_note} if series_note else {})}


#: words of a reading or value of the reaction's drive / catalysis that say the same as the rule's value (an
#: off-list "electrocatalysis" is the schema's heterogeneous catalysis on an electrode; "electrochemically driven" is
#: the drive electrochemical)
_KIND_AGREES = {"context.reaction.drive": ("electrochem", "electrocatal", "potential"),
                "context.reaction.catalysis": ("electrocatal", "heterogen", "solid catalyst", "electrode")}
_KIND_DISAGREES = ("photo", "thermal", "plasma", "mechano", "bio", "homogen", "enzym", "uncatal")


def _kind_agrees(path: str, v: Any, value: str) -> bool:
    if v is None:
        return False
    if B._same_fill_value(path, v, value):
        return True
    words = str(v).casefold()
    return any(w in words for w in _KIND_AGREES.get(path, ())) and not any(w in words for w in _KIND_DISAGREES)


def _kind_dissents(m: Mapping, path: str, value: str, ctx: Mapping) -> bool:
    """:func:`bundle._beamtime_target_dissents` for the reaction-kind rule, with one difference: a value or reading
    that says the same thing in other words (an off-list "electrocatalysis") agrees rather than dissents."""
    rid = m.get("run_id")
    pools = [(rid, path), (None, path)]
    if any(not _kind_agrees(path, v, value) for p in pools for _, v in ctx["readings_of"].get(p, ())):
        return True
    key = ("missing_value", str(m.get("value_id")))
    if any(not _kind_agrees(path, v, value) for v in ctx["ai"].get(key, ())):
        return True
    if any(not _kind_agrees(path, v, value) for p in pools for _t, v in ctx["ai_field"].get(p, ())):
        return True
    return (rid, path) in ctx["disputed"] or (None, path) in ctx["disputed"]


def reaction_kind_reason(path: str, basis: Mapping) -> str:
    """Review I3: what the measurement IS and which reaction the beamtime states, never that the reaction ran at the
    held potential (a hold at 0.1 V vs RHE runs no OER)."""
    what = ("its drive is the applied potential" if path == "context.reaction.drive"
            else "the electrode is a solid catalyst (the schema: heterogeneous, electrodes included)")
    return (f"held at a set potential in an electrolyte (an electrochemical measurement); the reaction studied is "
            f"{', '.join(basis.get('reactions') or ())}, an electrochemical one: {what}"
            + (f" ({basis['series']})" if basis.get("series") else ""))


# --- 4. a condition the evidence weighs ------------------------------------------------------------------------------

#: the witness kinds that are independent of each other: the file NAME a person typed, the ACQUISITION's own record
#: (its headers, its exports, the #F line, the macro that declared it: one chain, the instrument's), the LOGBOOK
_KIND_NAME, _KIND_ACQUISITION, _KIND_LOGBOOK, _KIND_OTHER = "the file name", "the acquisition's own record", "the logbook", "another file"
_ALNUM = re.compile(r"[a-z]+|\d+")


def _witness_kind(w: Mapping, notes: set[str]) -> str:
    """The independent kind of source a witness is. Review I6: the file NAME, the file's own first line (``#F``) and
    the macro's planned name are ONE source (SPEC copies the typed name into ``#F``)."""
    loc = str(w.get("locator") or "").lower()
    role = str(w.get("source_role") or "")
    if str(w.get("source_id")) in notes:
        return _KIND_LOGBOOK
    if (role in ("human_label", "planned_acquisition") or loc.startswith(("filename", "#f")) or "header #f" in loc
            or "newfile" in loc):
        return _KIND_NAME
    if role == "instrument_header" or "header" in loc or loc.startswith("#"):
        return _KIND_ACQUISITION
    if role == "absence_of_a_source":
        return ""
    return _KIND_OTHER


def _only_tokens(name: Any, other: Any) -> list[str]:
    """The tokens of ``name`` (as written: their case splits the words) that ``other`` does not have."""
    theirs = _name_tokens(other)
    return [t for t in re.split(r"[_\-\s.]+", str(name or "")) if t and t.casefold() not in theirs]


def _name_tokens(value: Any) -> set[str]:
    return {t.casefold() for t in re.split(r"[_\-\s.]+", str(value or "")) if t}


_TOKEN_PARTS = re.compile(r"[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z]+|[A-Z]+|\d+")


def _stems(token: str) -> list[str]:
    """A name token's words (camel case split: ``after1500mVCycling`` -> after, 1500, m, V, Cycling) and numbers, each
    word by its first four letters; one-letter parts (a unit's letters) are left out."""
    parts = _TOKEN_PARTS.findall(str(token))
    return [p if p.isdigit() else p.casefold()[:4] for p in parts if p.isdigit() or len(p) > 1]


def _note_supports(token: str, text: str) -> bool:
    """Whether a logbook text writes ``token``'s words and numbers: every number as a WHOLE number (review I6: "500" is
    not in "1500"), every word by its first four letters, at least one word."""
    parts = _ALNUM.findall(text.casefold())
    numbers, words = {p for p in parts if p.isdigit()}, [p for p in parts if not p.isdigit()]
    stems = _stems(token)
    if not stems or not any(not st.isdigit() for st in stems):
        return False
    return all((st in numbers) if st.isdigit() else any(w.startswith(st) for w in words) for st in stems)


def _logbook_support(bundle: Mapping, run_ids: Sequence[str], token: str) -> list[str]:
    """Where the logbook's own words for these runs write ``token`` (its words and numbers, e.g. ``after1500mVCycling``
    in "after 1500 mV cycling"): a quality note naming them, and (review I6) their File Number rows' procedure and
    notes cells (``experiment.logbook_file_rows``)."""
    path_of = {str(s.get("source_id")): s.get("relative_path") for s in bundle.get("sources") or ()}
    out = []
    for n in bundle.get("data_quality_notes") or ():
        if isinstance(n, Mapping) and set(n.get("run_ids") or ()) & set(run_ids) and _note_supports(token, str(n.get("text") or "")):
            out.append(f"{path_of.get(str(n.get('source_id'))) or 'the logbook'} {n.get('locator') or ''}".strip())
    numbers = {r.get("legacy_number") for r in bundle.get("runs") or () if r.get("run_id") in set(run_ids)
               and isinstance(r.get("legacy_number"), int)}
    for row in (bundle.get("experiment") or {}).get("logbook_file_rows") or ():
        if isinstance(row, Mapping) and row.get("file_number") in numbers and _note_supports(token, str(row.get("text") or "")):
            out.append(f"{row.get('relative_path') or 'the logbook'} {row.get('locator')} (file {row['file_number']}): "
                       f"“{row.get('text')}”")
    return list(dict.fromkeys(out))


def _grouping_reading(bundle: Mapping, group: Mapping | None, condition: str, conflict: Mapping) -> str | None:
    """Review I6: the reading the GROUPING used for this condition (a weight may only confirm it): for the name in a
    file's first line, the file name's; else the group basis's own value for the key; ``None`` when not known."""
    if conflict.get("kind") == "internal_declaration_vs_filename":
        for r in conflict.get("readings") or ():
            if isinstance(r, Mapping) and any(isinstance(w, Mapping) and (w.get("source_role") == "human_label"
                                                                          or str(w.get("locator") or "") == "filename")
                                              for w in r.get("witnesses") or ()):
                return str(r.get("value"))
        return None
    basis = (group or {}).get("basis") if isinstance((group or {}).get("basis"), Mapping) else {}
    for section in basis.values():
        part = section.get(condition) if isinstance(section, Mapping) else None
        if isinstance(part, Mapping) and part.get("kind") != "conflicting":
            v = part.get("value")
            if v is None and len(part.get("readings") or ()) == 1:
                v = part["readings"][0]
            if v is not None:
                return str(v).strip('"')
    return None


def _same_reading(a: Any, b: Any) -> bool:
    from .labels import filter_number

    fa, fb = filter_number(a), filter_number(b)
    if fa is not None and fb is not None:
        return fa == fb
    return str(a).strip('"').casefold() == str(b).strip('"').casefold()


def measured_view(bundle: Mapping) -> Any:
    """``data_checks._View`` whose result per group never depends on a derived taken block (the group derivation reads
    it before the curves are derived): the one approved usable v1 result, else the latest usable one."""
    from . import data_checks as DC

    # built by hand: the witness reads the groups, their results, the scans and the run stems only (never the labels,
    # which compose every group and would make each group's derivation cost the whole bundle)
    view = DC._View.__new__(DC._View)
    view.bundle = bundle
    view.groups = DC._live_groups(bundle)
    view.by_gid = {g["group_id"]: g for g in view.groups}
    view.results_of = DC._results_by_group(bundle)
    view.result = {}
    view.labels = {}
    view.run_stem = {r.get("run_id"): r.get("stem") for r in bundle.get("runs") or () if isinstance(r, Mapping)}
    for gid in view.by_gid:
        mine = [r for r in view.results_of.get(gid, ()) if DC._usable(r)]
        approved = [r for r in mine if r.get("state") == B.STATE_SCIENTIST_CONFIRMED]
        view.result[gid] = approved[0] if len(approved) == 1 else (mine[-1] if mine else None)
    return view


def condition_weight(bundle: Mapping, entry: Mapping, *, view: Any = None, group: Mapping | None = None) -> dict | None:
    """:data:`bundle.CONDITION_WEIGHT_RULE_ID` for ONE open disagreement about a condition of a group's run
    (:func:`bundle.group_condition_conflicts`' entry), else ``None`` (asked). ``{"rule_id", "conflict_id",
    "condition", "value", "over", "why"}`` when the evidence has a clear weight:

    * the measured I0 count rate (``data_checks.filter_witness``) matches one filter reading and is far from the other
      (``matches``), or the filter changed within the run and each scan's rate matches its own header's filter
      (``changed_within_run``: the value is per scan, the headers');
    * two independent kinds of source (the file name, the acquisition's own record, the logbook) agree on one reading
      and the other reading has one kind only, not among them.

    * the name in a file's first line (``#F``) against the file name (one source: review I6): the logbook's own words
      for that file (a quality note, its File Number row) write the file name's reading and not the other.

    Only ever in favour of the reading the grouping USED (:func:`_grouping_reading`; unknown: asked). Never a
    disagreement about the sample's identity, a basis read two ways (no conflict id), or an even split."""
    cid = entry.get("conflict_id")
    condition = str(entry.get("condition") or "")
    if cid is None or "sample" in condition.casefold():
        return None
    conflict = next((c for c in bundle.get("conflicts") or () if isinstance(c, Mapping) and c.get("conflict_id") == cid), None)
    if conflict is None:
        return None
    readings = [r for r in conflict.get("readings") or () if isinstance(r, Mapping)]
    if len(readings) < 2:
        return None
    used = _grouping_reading(bundle, group, condition, conflict)
    if used is None:
        # review I6: what the grouping used is not known: a weight cannot confirm it. 1.31.0 (loop 2): except the
        # filter the scans of the record's curve record, where the I0 count rate settles it (filter_rate_rule); the
        # grouping read the filter two ways, so there is nothing for the rule to contradict
        if condition == "filter" or str(conflict.get("subject") or "") == "filter":
            rr = filter_rate_rule(bundle, conflict, view=view)
            if rr is not None:
                return {"rule_id": B.FILL_FILTER_RATE_RULE_ID, "conflict_id": cid, "condition": condition,
                        "value": rr["value"], "over": rr["over"], "why": rr["why"]}
        return None
    measured = any(isinstance(r, Mapping) and (r.get("acquisition") or {}).get("scans")
                   for r in bundle.get("processing_results") or ())
    if measured and (condition == "filter" or str(conflict.get("subject") or "") == "filter"):
        from .data_checks import filter_witness

        w = filter_witness(bundle, conflict, view if view is not None else measured_view(bundle))
        if w and w.get("verdict") == "matches":
            m = w["matches"]
            took = next((x for x in w["readings"] if x["filter"] == m), None)
            others = [x for x in w["readings"] if x["filter"] != m]
            if took is not None and others and _same_reading(took["value"], used):
                return {"rule_id": B.CONDITION_WEIGHT_RULE_ID, "conflict_id": cid, "condition": condition,
                        "value": str(took["value"]), "over": [str(x["value"]) for x in others],
                        "why": (f"I took filter {m}: the measured I0 count rate ({w['rate_per_s']:g} per s) matches "
                                f"filter {m}, the reading of {took['source']}; "
                                + "; ".join(f"{x['source']} said {x['value']}" for x in others))}
        if w and w.get("verdict") == "changed_within_run" and any(_same_reading(x["filter"], used)
                                                                   for x in w.get("by_header") or ()):
            per = "; ".join(f"scan(s) {','.join(str(n) for n in x['scans'])} at filter {x['filter']}"
                            for x in w.get("by_header") or ())
            return {"rule_id": B.CONDITION_WEIGHT_RULE_ID, "conflict_id": cid, "condition": condition,
                    "value": f"per scan: {per}", "over": [str(r.get("value")) for r in readings],
                    "why": (f"I took the filter per scan ({per}): the filter changed within the run and each scan's "
                            "measured I0 count rate matches its own header's filter")}
    notes = _logbook_source_ids(bundle)
    if conflict.get("kind") == "internal_declaration_vs_filename":
        names = list(dict.fromkeys(str(r.get("value")) for r in readings))
        if len(names) != 2 or used not in names:
            return None
        other = next(n for n in names if n != used)
        runs = list(conflict.get("run_ids") or ())
        mine_only, other_only = _only_tokens(used, other), _only_tokens(other, used)
        support = [w for t in mine_only for w in _logbook_support(bundle, runs, t)]
        if (mine_only and all(_logbook_support(bundle, runs, t) for t in mine_only)
                and not any(_logbook_support(bundle, runs, t) for t in other_only)):
            return {"rule_id": B.CONDITION_WEIGHT_RULE_ID, "conflict_id": cid, "condition": condition, "value": used,
                    "over": [other],
                    "why": (f"I took {used!r} (the file name, as the grouping did): the logbook's own words for this "
                            f"file say so ({'; '.join(support[:2])}); the file's first line said {other!r}")}
        return None
    kinds: dict[str, set[str]] = {}
    for r in readings:
        v = str(r.get("value"))
        ks = {k for k in (_witness_kind(w, notes) for w in r.get("witnesses") or () if isinstance(w, Mapping)) if k}
        kinds.setdefault(v, set()).update(ks)
    if len(kinds) != 2:
        return None
    (a, ka), (b, kb) = sorted(kinds.items(), key=lambda kv: -len(kv[1]))
    if len(ka) >= 2 and len(kb) == 1 and not (ka & kb) and _same_reading(a, used):
        return {"rule_id": B.CONDITION_WEIGHT_RULE_ID, "conflict_id": cid, "condition": condition, "value": a,
                "over": [b],
                "why": (f"I took {a!r}: {' and '.join(sorted(ka))} say so; {next(iter(kb))} said {b!r}")}
    return None


# --- 4b. the filter, by the I0 count rate (1.31.0, loop 2 of the 2 Dec 2026 audit) -----------------------------------
#
# MEASURED ON A REAL BEAMTIME (BL15-2, Apr 2025): three files named filter35 whose every scan header records the filter
# motor at 20; a fourth whose first scans record 35 and 5 and whose curve's scans record 20; and runs whose last few
# scans (never merged into the curve) moved the filter (15, 10). The filter sits before I0 there, so the I0 count rate
# per second at one I0 gain separates the settings by large factors: runs whose name and headers both say filter20 read
# 50,600-51,800 per s, filter35 8,195-8,250 per s, the filter35-named files' curve scans 51,000-51,300 per s, and each
# scan's own rate matches its own header (a scan at 35 reads about 8,200 per s): the headers are right, the names not. :func:`filter_rate_rule` turns that into a documented, conservative rule
# (:data:`bundle.FILL_FILTER_RATE_RULE`): the value is ALWAYS what the headers of the curve's own scans record; the rate
# only says whether that recording is believable against every other reading.

#: a filter token of a file name (bl15.filenames.filter_count.v1 and filter_doubled_prefix.v1: filter<n>, f<n>, ffilter<n>)
_NAME_FILTER = re.compile(r"^(?:ffilter|filter|f)(\d+)$", re.IGNORECASE)
#: the scan a header witness reads: ``(scan 7)`` in an acquisition file's locator, ``_007.dat`` for a scan export
_SCAN_IN_LOCATOR = re.compile(r"\(scan (\d+)\)")
_SCAN_IN_EXPORT = re.compile(r"_(\d{3,})\.dat$", re.IGNORECASE)


def _name_filters(stem: Any) -> set[int]:
    return {int(m.group(1)) for t in str(stem or "").split("_") if (m := _NAME_FILTER.match(t))}


def _gain_key(g: Any) -> str | None:
    try:
        g = float(g)
    except (TypeError, ValueError):
        return None
    return f"{g:.4g}" if g > 0 else None


def _rate(x: Mapping) -> float | None:
    try:
        r = float(x.get("i0_per_s"))
    except (TypeError, ValueError):
        return None
    return r if r > 0 else None


def _fmt(x: float) -> str:
    return f"{x:,.0f}"


def _scan_ranges(nums: Iterable[int]) -> str:
    ns = sorted(set(nums))
    parts, i = [], 0
    while i < len(ns):
        j = i
        while j + 1 < len(ns) and ns[j + 1] == ns[j] + 1:
            j += 1
        parts.append(str(ns[i]) if i == j else f"{ns[i]}-{ns[j]}")
        i = j + 1
    return ", ".join(parts)


def _edge_key(result: Mapping) -> str | None:
    """The absorption edge a processed curve was normalised at (``Ir L3``), or ``None`` when it does not say: the rates
    of two edges (two energies) are never compared, since the filters' transmission depends on the energy."""
    n = (result or {}).get("normalization") or {}
    element, edge = n.get("element"), n.get("edge")
    return f"{element} {edge}" if element and edge else None


def filter_rate_clusters(bundle: Mapping, view: Any) -> dict[tuple[int, str, str], dict]:
    """``{(filter, gain key, edge): {"median", "runs": [stems], "rates": [per-run medians], "tight"}}``: this
    beamtime's runs whose file name states exactly one filter, every listed scan of whose result records that same
    filter in its header at one I0 gain, whose curve names its edge, and which no filter disagreement names. Each run
    counts once (the median of its scans' I0 count rates). ``tight``: every run's rate is within
    :data:`bundle.FILTER_RATE_MATCH` of the group's median (review of loop 2: a median alone hides two runs far apart)."""
    import statistics

    from .data_checks import _open_filter_conflicts
    from .labels import filter_number

    stem_of = view.run_stem
    disputed = {stem_of.get(r) for c in _open_filter_conflicts(bundle) for r in c.get("run_ids") or ()}
    seen: set[str] = set()
    per_run: dict[str, list[tuple[int | None, str | None, float | None, str | None]]] = {}
    for gid in view.by_gid:
        r = view.result.get(gid) or {}
        edge = _edge_key(r)
        for x in (r.get("acquisition") or {}).get("scans") or ():
            if not isinstance(x, Mapping) or str(x.get("scan_id")) in seen or not x.get("run"):
                continue
            seen.add(str(x.get("scan_id")))
            per_run.setdefault(str(x["run"]), []).append((filter_number(x.get("filter")), _gain_key(x.get("i0_gain")),
                                                         _rate(x), edge))
    runs: dict[tuple[int, str, str], list[tuple[str, float]]] = {}
    for stem, scans in per_run.items():
        if stem in disputed:
            continue
        filters, gains, edges = {f for f, *_ in scans}, {g for _f, g, *_ in scans}, {e for *_, e in scans}
        named = _name_filters(stem)
        if (len(filters) != 1 or None in filters or len(gains) != 1 or None in gains or named != filters
                or len(edges) != 1 or None in edges):
            continue
        rates = [r for _f, _g, r, _e in scans if r is not None]
        if not rates or len(rates) != len(scans):
            continue
        runs.setdefault((next(iter(filters)), next(iter(gains)), next(iter(edges))), []).append(
            (stem, statistics.median(rates)))
    out = {}
    for k, v in sorted(runs.items()):
        med = statistics.median(r for _s, r in v)
        out[k] = {"median": med, "runs": sorted(s for s, _r in v), "rates": [r for _s, r in v],
                  "tight": all(abs(r / med - 1.0) <= B.FILTER_RATE_MATCH for _s, r in v)}
    return out


def _falls_with_filter(at: Mapping[int, Mapping]) -> bool:
    """Whether the I0 rate of this beamtime's agreeing groups (2 runs or more) falls strictly as the filter number rises:
    the physics the rule rests on (the filter sits before I0, and a higher number attenuates more). If it does not, the
    filter is not upstream of I0 here, or the numbers are not ordered by attenuation, and the rate says nothing."""
    meds = [c["median"] for _f, c in sorted(at.items()) if len(c["runs"]) >= B.FILTER_RATE_MIN_RUNS]
    return all(a > b for a, b in zip(meds, meds[1:]))


def _decided_conflicts(bundle: Mapping) -> set[str]:
    """The conflicts a scientist said anything on (a defer or a reject included; review of loop 2): the rule never acts
    on those, on any path (the group, the label), as ``labels._Ctx.rate`` already refused."""
    return {cid for (kind, cid) in B._decisions_by_target(bundle.get("scientist_decisions") or ()) if kind == "conflict"}


def _witness_scan(w: Mapping) -> int | None:
    m = _SCAN_IN_LOCATOR.search(str(w.get("locator") or "")) or _SCAN_IN_EXPORT.search(str(w.get("relative_path") or ""))
    return int(m.group(1)) if m else None


def filter_rate_rule(bundle: Mapping, conflict: Mapping, *, view: Any = None,
                     clusters: Mapping[tuple[int, str, str], Mapping] | None = None) -> dict | None:
    """:data:`bundle.FILL_FILTER_RATE_RULE_ID` for ONE filter disagreement, or ``None`` (today's behaviour: asked).

    ``{"rule_id", "conflict_id", "run_ids", "filter", "value", "over", "rate_per_s", "gain", "scans", "cluster",
    "against", "outside", "why"}`` where ``value`` is the reading the conflict writes for the filter the curve's scans
    record. Refused (``None``) when: the disagreement's runs have no usable processed curve; a kept scan states no
    filter, no rate or another gain than the rest, or the kept scans state two filters; the beamtime holds fewer than
    :data:`bundle.FILTER_RATE_MIN_RUNS` runs whose name and headers both state that filter at that gain; the rate is not
    within :data:`bundle.FILTER_RATE_MATCH` of their median, or is within it of another filter's runs; a reading that
    claims the curve's scans (a file name, a header of a kept scan, a reading no scan can be told for) names a filter
    whose own such runs are too few or read less than :data:`bundle.FILTER_RATE_SEPARATION` times away; or the readings
    are not filter numbers. A reading only the headers of scans the curve is not made from state is named, not weighed:
    the record's curve does not hold those scans."""
    import statistics

    from .labels import filter_number

    if not isinstance(conflict, Mapping):
        return None
    if str(conflict.get("conflict_id")) in _decided_conflicts(bundle):
        return None  # review of loop 2: any decision of the scientist on it (a defer included) is theirs
    view = view if view is not None else measured_view(bundle)
    stems = [s for s in (view.run_stem.get(r) for r in conflict.get("run_ids") or ()) if s]
    if not stems:
        return None
    kept: list[Mapping] = []
    seen: set[str] = set()
    edges: set = set()
    for gid in view.by_gid:
        r = view.result.get(gid) or {}
        for x in (r.get("acquisition") or {}).get("scans") or ():
            if (isinstance(x, Mapping) and x.get("run") in stems and x.get("kept") is True
                    and str(x.get("scan_id")) not in seen):
                seen.add(str(x.get("scan_id")))
                kept.append(x)
                edges.add(_edge_key(r))
    if not kept or len(edges) != 1 or None in edges:
        return None
    edge = next(iter(edges))
    filters = {filter_number(x.get("filter")) for x in kept}
    gains = {_gain_key(x.get("i0_gain")) for x in kept}
    rates = [_rate(x) for x in kept]
    if len(filters) != 1 or None in filters or len(gains) != 1 or None in gains or None in rates:
        return None
    f, gain = next(iter(filters)), next(iter(gains))
    rate = statistics.median(rates)
    kept_scans = {n for x in kept if isinstance(n := x.get("scan"), int)}
    clusters = clusters if clusters is not None else filter_rate_clusters(bundle, view)
    at_gain = {ff: c for (ff, g, e), c in clusters.items() if g == gain and e == edge}
    mine = at_gain.get(f)
    if mine is None or len(mine["runs"]) < B.FILTER_RATE_MIN_RUNS or not mine["tight"]:
        return None
    if not _falls_with_filter(at_gain):
        return None  # review of loop 2: the physics guard (the rate falls as the filter number rises)

    def near(c: Mapping) -> bool:
        return abs(rate / c["median"] - 1.0) <= B.FILTER_RATE_MATCH

    if not near(mine) or any(near(c) for ff, c in at_gain.items() if ff != f):
        return None
    readings = [r for r in conflict.get("readings") or () if isinstance(r, Mapping)]
    value = None
    over, against, outside = [], [], []
    for rd in readings:
        v = filter_number(rd.get("value"))
        if v is None:
            return None
        if v == f:
            value = str(rd.get("value"))
            continue
        over.append(str(rd.get("value")))
        claims, off_curve = False, []
        for w in rd.get("witnesses") or ():
            if not isinstance(w, Mapping):
                continue
            n = _witness_scan(w)
            if "header" in str(w.get("locator") or "") and n is not None and n not in kept_scans:
                off_curve.append(n)
            else:
                claims = True  # a file name, a header of a kept scan, or a reading no scan can be told for
        if off_curve and not claims:
            outside.append({"filter": v, "scans": sorted(set(off_curve))})
            continue
        # a file name, a header of a kept scan, or a reading no scan can be told for (no witness at all included)
        theirs = at_gain.get(v)
        if theirs is None or len(theirs["runs"]) < B.FILTER_RATE_MIN_RUNS or not theirs["tight"]:
            return None
        apart = max(theirs["median"], mine["median"]) / min(theirs["median"], mine["median"])
        if apart < B.FILTER_RATE_SEPARATION:
            return None
        against.append({"filter": v, "median": round(theirs["median"], 1), "runs": len(theirs["runs"]),
                        "factor": round(apart, 2), "scans": sorted(set(off_curve))})
    if value is None or not over:
        return None
    scans_said = _scan_ranges(kept_scans) if kept_scans else str(len(kept))
    why = (f"I took filter {f}: every scan the record's curve is made from (scan(s) {scans_said}) records filter {f} in "
           f"its header, and their I0 count rate ({_fmt(rate)} per s at I0 gain {gain}, {edge}) is within "
           f"{B.FILTER_RATE_MATCH:.0%} of this beamtime's runs whose file name and headers both say filter {f} "
           f"({_fmt(mine['median'])} per s, median of {len(mine['runs'])} runs)")
    for a in against:
        why += (f"; such runs at filter {a['filter']} read {_fmt(a['median'])} per s ({a['runs']} runs), "
                f"{a['factor']:g} times apart, so the reading filter {a['filter']} does not fit"
                + (f" (scan(s) {_scan_ranges(a['scans'])} do record it, but the curve is not made from them)"
                   if a["scans"] else ""))
    for o in outside:
        why += (f"; scan(s) {_scan_ranges(o['scans'])} record filter {o['filter']}, but the curve is not made from "
                "them")
    why += f" ({B.FILL_FILTER_RATE_RULE_ID}, yellow: you can correct it)"
    return {"rule_id": B.FILL_FILTER_RATE_RULE_ID, "conflict_id": conflict.get("conflict_id"),
            "run_ids": list(conflict.get("run_ids") or ()), "filter": f, "value": value, "over": over,
            "rate_per_s": round(rate, 1), "gain": gain, "edge": edge, "scans": sorted(kept_scans),
            "cluster": {"median": round(mine["median"], 1), "runs": len(mine["runs"])},
            "against": against, "outside": outside, "why": why}


# --- 5. a file number two runs share, their names differing ----------------------------------------------------------


def duplicate_number_notes(bundle: Mapping, run_ids: Iterable[str], duplicate_runs: Mapping[str, str]) -> list[dict]:
    """:data:`bundle.DUPLICATE_NUMBER_RULE_ID`: for the group's runs that share a deduced file number with another run
    whose name differs in the rest (the counter deduction allows only such a pair), one note each, naming the other
    run; ``[]`` when a sharing run's name is the same apart from the number (asked)."""
    stems = {r.get("run_id"): str(r.get("stem") or "") for r in bundle.get("runs") or ()}
    by_number: dict[str, list[str]] = {}
    for rid, num in duplicate_runs.items():
        by_number.setdefault(num, []).append(rid)
    out = []
    for rid in sorted(set(run_ids) & set(duplicate_runs)):
        num = duplicate_runs[rid]
        others = [o for o in by_number.get(num, ()) if o != rid]
        if not others or any(_rest(stems.get(o)) == _rest(stems.get(rid)) for o in others):
            return []  # the same name apart from the number: whether it is a repeat is asked
        out.append({"rule_id": B.DUPLICATE_NUMBER_RULE_ID, "run_id": rid, "number": num,
                    "why": (f"file number {num} is used by {stems.get(rid)} and by {', '.join(stems.get(o) or o for o in others)}: "
                            "their names differ in the rest, so they are two measurements; I kept both")})
    return out


def _rest(stem: Any) -> list[str]:
    toks = [t for t in re.split(r"[_\-\s.]+", str(stem or "")) if t]
    return toks[1:] if toks and toks[0].isdigit() else toks


# --- 6. a logbook remark that something went wrong ------------------------------------------------------------------

#: a remark that says to DISCARD the measurement (follow the scan-note / exclude path; asked)
DISCARD_WORDS = re.compile(r"(?i)\b(?:discard\w*|do\s*n[o']?t\s+use|don'?t\s+use|not\s+to\s+be\s+used|exclude\w*|"
                           r"throw\s+(?:it\s+)?away|delete\w*|ignore\s+(?:this|it|the\s+(?:file|run|scan|data))|"
                           r"unusable|remove\s+(?:this|it|the\s+(?:file|run|scan|data)))\b")
#: a remark that says something went wrong: phrases that carry their own negation ("did not work", "no good"), and
#: words that do so only when nothing negates them just before (review minor: "no problem", "not noisy", "without
#: issues", "never drifted" say nothing went wrong)
WRONG_PHRASES = re.compile(r"(?i)\b(?:did\s*n[o']?t\s+work|does\s*n[o']?t\s+work|not\s+work\w*|no\s+good|"
                           r"did\s*n[o']?t\s+(?:hold|converge|stabili[sz]e))\b")
#: 2 Dec 2026: an instrument or a sample going wrong, in a scientist's words ("the potentiostat went a bit crazy and did
#: 2.5V (max)"). PHRASES where the bare word is ordinary ("dropped the potential to 0.06 V", "broke vacuum", "(max of the
#: series)"); negation-aware like :data:`WRONG_WORDS` ("nothing went wrong", "never ran away" say nothing went wrong)
TROUBLE_PHRASES = re.compile(
    r"(?i)\b(?:went\s+(?:a\s+(?:bit|little)\s+|completely\s+|totally\s+|kind\s+of\s+)?(?:crazy|wrong|haywire|nuts|wild)"
    r"|ran\s+away|run\s*away|fell\s+(?:off|out|apart)|came\s+(?:off|loose|apart)"
    # a potentiostat that ran to its limit ("did 2.5V (max)"), never a planned maximum ("held at 1.6V (max)", "step 6
    # at 1.8 V (max)", "reached 2.0 V (max)", "CA at 10 mA (max)")
    r"|(?:did|jumped\s+to|went\s+to|shot\s+(?:up\s+)?to)\s+[-+]?\d+(?:\.\d+)?\s*[mµu]?[VA]\s*\(max(?:imum)?\)"
    r"|hit\s+(?:the\s+|its\s+)?(?:limit|compliance|maximum|max)"
    # "no signal", never "no edge shift", "no signal change", "no edge jump issues" (and never "no counts" alone)
    r"|no\s+(?:signal|edge|beam)(?!\s+(?:shift|change|jump|loss|lost|drop|issue|problem|differen|move))"
    r"|lost\s+(?:the\s+|all\s+)?(?:signal|beam|contact|connection|control|counts|sample|catalyst|film)"
    # a signal that dropped SUDDENLY, or died; never "white line intensity dropped at 1.4 V" or "the signal dropped as
    # Ir oxidised" (that is the science); the beam dropped, never "top-up beam dropped to 450 mA" (the ring's current)
    r"|(?:signal|counts|intensity|i0|flux)\s+(?:suddenly|unexpectedly)\s+dropped"
    r"|beam\s+(?:suddenly\s+|unexpectedly\s+)?dropped(?!\s+to\s+\d+(?:\.\d+)?\s*m?A\b)"
    r"|(?:signal|beam|counts|intensity|i0|flux)\s+(?:suddenly\s+|unexpectedly\s+)?(?:died|disappeared|vanished)"
    r"|dropped\s+(?:out|off)"
    r"|(?:cell|electrode|window|membrane|sample|capillary|film|wire|connection|seal)\s+(?:\w+\s+)?broke)(?!\w)")
WRONG_WORDS = re.compile(r"(?i)\b(?:bad|failed|fail\w*|broken|jump\w*|glitch\w*|crash\w*|lost|bubbles?|leak\w*|noisy|"
                         r"noise|drift\w*|spike\w*|abort\w*|stopped|wrong|problem\w*|issue\w*|error\w*|weak"
                         # 2 Dec 2026: words that say trouble on their own (negation-aware, as the others)
                         # ("saturated" is not one: "saturated KCl" is a reference electrode)
                         r"|crazy|haywire|overload\w*|unstable|instabilit\w*|detached|delaminat\w*|shorted)\b")
_NEGATOR_WORDS = frozenset({"no", "not", "without", "never", "nothing", "none", "neither", "nor"})
#: a clause boundary a negation never reaches across (review minor: "sample not stable, data noisy" and "Nothing
#: changed but it drifted" both say something went wrong)
_CLAUSE_BREAK = re.compile(r"(?i)[,;:.!?()]|\b(?:but|however|although|though|yet|and then)\b")


def _negated(before: str) -> bool:
    """Whether the words just before a went-wrong word negate it: a negator within the three words before it, in the
    same clause ("no problem", "not noisy", "without issues"), or a word ending in n't right before it."""
    clause = _CLAUSE_BREAK.split(before)[-1]
    # 2 Dec 2026: three words ("no edge jump issues", "no counts lost"), never across a clause boundary
    words = re.findall(r"[A-Za-z']+", clause)[-3:]
    return any(w.casefold() in _NEGATOR_WORDS or w.casefold().endswith("n't") for w in words)


#: a remark that names SCANS (re-review: "probably need to discard first 2 scans or so", "Discard the first scan"):
#: it is about the scan selection, never the whole file, measurement or sample
NAMES_SCANS = re.compile(r"(?i)\b(?:first|last|initial|final|opening|early|earlier)\s+(?:\d+\s+|few\s+|two\s+|three\s+|"
                         r"four\s+|five\s+|couple\s+(?:of\s+)?)?(?:sweeps?|scans?)\b"
                         r"|\b(?:scans?|sweeps?)\s*(?:#|no\.?|nos\.?|number)?\s*\d+(?:\s*(?:[-\u2013,&]|and|to)\s*\d+)*\b"
                         r"|\bscan\s+#\s*\d+")


def says_discard(text: Any) -> bool:
    return bool(DISCARD_WORDS.search(str(text or "")))


def names_scans(text: Any) -> bool:
    return bool(NAMES_SCANS.search(str(text or "")))


def discards_file(text: Any) -> bool:
    """A remark that says to discard the FILE, measurement or sample (held and asked), not some of its scans (a scan
    note: the group is kept, the remark quoted, and the scans it names are the scan selection's)."""
    return says_discard(text) and not names_scans(text)


def says_went_wrong(text: Any) -> bool:
    """A remark that says something went wrong, negation-aware ("no problem" is none)."""
    t = str(text or "")
    if WRONG_PHRASES.search(t):
        return True
    return any(not _negated(t[:m.start()]) for rx in (TROUBLE_PHRASES, WRONG_WORDS) for m in rx.finditer(t))


def logbook_remarks(bundle: Mapping) -> list[dict]:
    """:data:`bundle.LOGBOOK_REMARK_RULE_ID`: every logbook remark that says something went wrong with measurements
    (a sample heading's failure qualifier, a "did not work!" line under it, a row's Notes cell such as "potentiostat
    jumped"), each ``{"rule_id", "note_id", "text", "where", "run_ids", "discard"}``. ``discard``: the remark says to
    discard the measurement (only then is it asked)."""
    from .questions import sample_failure_notes

    path_of = {str(s.get("source_id")): s.get("relative_path") for s in bundle.get("sources") or ()}
    sample_level = {n.get("note_id") for n in sample_failure_notes(bundle)}
    out = []
    for n in bundle.get("data_quality_notes") or ():
        if not isinstance(n, Mapping) or not n.get("run_ids"):
            continue
        text = str(n.get("text") or "").strip()
        if not text or not (n.get("note_id") in sample_level or says_went_wrong(text) or says_discard(text)):
            continue
        scans = says_discard(text) and names_scans(text)
        out.append({"rule_id": B.LOGBOOK_REMARK_RULE_ID, "note_id": n.get("note_id"), "text": text,
                    "where": f"{path_of.get(str(n.get('source_id'))) or 'the logbook'} {n.get('locator') or ''}".strip(),
                    "run_ids": sorted(n["run_ids"]), "discard": discards_file(text),
                    # re-review: it names scans to leave out: the group is kept; the scans are the scan selection's
                    **({"scans": True} if scans else {})})
    return out


#: what the review says of a remark that names scans to leave out
SCAN_REMARK_SAID = ("it names scans to leave out, not the whole file: the record is kept, and the scans it names are "
                    "the scan selection's (the reading pass records them as a scan note; processing then drops them, "
                    "each with its reason shown)")


def remark_sentence(r: Mapping) -> str:
    """Review I1: what a record's notes carry of a remark: the remark, quoted, and where; never a workflow instruction."""
    return f"Logbook remark ({r.get('where')}): \u201c{r.get('text')}\u201d."


def remark_said(n: Mapping) -> str:
    """How the review and the final check say a remark a group keeps: quoted, and, when it names scans, what happens
    to them."""
    return (f"Logbook remark ({n.get('where')}): \u201c{n.get('text')}\u201d"
            + (f" ({SCAN_REMARK_SAID})" if n.get("scans") else ""))


def discard_remarks_of(bundle: Mapping, run_ids: Iterable[str], remarks: Sequence[Mapping] | None = None) -> list[dict]:
    """Review C1: the remarks that say to DISCARD one of these runs (they hold its group until the scientist answers)."""
    mine = set(run_ids)
    return [r for r in (logbook_remarks(bundle) if remarks is None else remarks) if r["discard"] and set(r["run_ids"]) & mine]


# --- 7. a processed curve with a warning -----------------------------------------------------------------------------

#: the curve warnings (bundle.curve_warnings' own words, by their start) that the warned-curve rule takes over: the QC
#: verdict, its reasons and the review flags; every other warning still puts the curve to the scientist
_SOFT_WARNING_STARTS = ("its QC verdict is warn", "its QC names ", "it carries a review flag")


#: review I7: the review flags and QC reasons that keep a curve asked whatever else it carries (the processing did not
#: do what was asked, or its scan selection is too unusual to take without a look). 2 Dec 2026:
#: ``logbook_inferred_note_applied`` (scans left out on an INFERRED reading of a logbook line, "probably need to discard
#: first 2 scans or so") is no longer one: such a curve is taken like a warned curve, the flag kept and said in words
#: (which scans, on my reading of which line), so the scientist's one yes covers it unless they leave it out, and
#: ``set_scan_decision`` still overrides it. See :data:`INFERRED_NOTE_FLAG`; a 1.27.0-1.29.0 label's taken blocks are
#: not held to this (``bundle.TAKEN_REVISED_AT`` 1.30.0).
HARD_CURVE_FLAGS = frozenset({"override_not_applied", "outside_foil_timeline", "most_scans_dropped",
                              "kept_scan_not_merged"})
#: the QC reason an inferred logbook note applied puts on a curve (processing.engine_xas)
INFERRED_NOTE_FLAG = "logbook_inferred_note_applied"


def curve_warning_split(warnings: Sequence[str], result: Mapping) -> tuple[list[str], list[str]]:
    """``(soft, hard)``: the warnings the warned-curve rule takes the curve over (a QC ``warn``, its reasons, a review
    flag) and those that still put it to the scientist (a QC ``fail``, no curve, an unusable curve, a bulk-approval
    caveat that needs its own approval, an open question, a newer or approved result, not ISAAC's own processing)."""
    soft, hard = [], []
    verdict = (result.get("qc") or {}).get("verdict")
    flags = set(result.get("review_flags") or ()) | set((result.get("qc") or {}).get("reasons") or ())
    if flags & HARD_CURVE_FLAGS:
        return [], list(warnings) + [f"it carries {', '.join(sorted(flags & HARD_CURVE_FLAGS))}, which needs a look"]
    for w in warnings:
        if verdict != "fail" and str(w).startswith(_SOFT_WARNING_STARTS):
            soft.append(w)
        else:
            hard.append(w)
    return soft, hard
