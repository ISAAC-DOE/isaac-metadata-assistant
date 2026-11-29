"""``isaac bundle review <dir> --html [--out <path>]``: THE REVIEW PAGE (1.23.0, slice 5b of the 28 Nov 2026 design, DEC-101).

The owner's direction (2026-11-28): two outputs, the ISAAC record itself and "an easy way for the scientist to go through
every field of every record and see whether it looks right", colour-coded: green = read word for word from the files or
the scientist's own answer; yellow = the skill's guess or something it worked out (a grouping it chose, a curve it
processed), ready to send but not confirmed; red = the record needs it and it is unknown. A fourth, neutral state, grey,
is a field the record could carry but does not need and nothing states ("not stated — optional").

ONE self-contained HTML file (default ``<bundle>/review/index.html``): no network, no external font, script or image
(the curve's plot is embedded as a data URI), works opened from disk, prints, light and dark. It is a page to READ:
plain colleague wording, never an id, every colour carried by a text label too. Nothing is changed from the page: the
scientist tells Claude in the chat, Claude records the answer and rebuilds, and the page is written again.

It reads the bundle as validated and the records as they compose NOW (``records.fresh_compositions``); it writes only
the page and, as every read that shows parser values does (1.17.0), the exposures beside ``bundle.json``.
"""

from __future__ import annotations

import base64
import hashlib
import html
import json
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from . import bundle as B
from . import review as RV

#: where the page is written by default, inside the bundle folder
PAGE_DIR = "review"
PAGE_FILE = "index.html"
EXPOSURE_COMMAND = "bundle review --html"
#: the largest plot embedded (bytes); a bigger one is named, not embedded
MAX_PLOT_BYTES = 4 * 1024 * 1024
#: each colour's text label, and what it means (never colour alone)
LABELS: Mapping[str, str] = {"read": "From your files", "answer": "Your answer", "guess": "My guess",
                             "worked": "Worked out", "carried": "Carried over", "needs": "Needs you",
                             "optional": "Not stated — optional"}
COLOUR_OF_LABEL: Mapping[str, str] = {"read": B.COLOUR_GREEN, "answer": B.COLOUR_GREEN, "guess": B.COLOUR_YELLOW,
                                      "worked": B.COLOUR_YELLOW, "carried": B.COLOUR_YELLOW, "needs": B.COLOUR_RED,
                                      "optional": B.COLOUR_GREY}
COLOUR_WORDS: Mapping[str, str] = {
    B.COLOUR_GREEN: "certain: read word for word from your files, or your own answer",
    B.COLOUR_YELLOW: "my guess or something I worked out: ready to send, but not confirmed by you",
    B.COLOUR_RED: "the record needs it and nobody knows it yet",
    B.COLOUR_GREY: "not stated in the files, and the record does not need it",
}
#: the condition fields a record's heading names, in order
CONDITION_PATHS = ("context.electrochemistry.potential_setpoint_V", "context.electrochemistry.electrolyte.name",
                   "context.environment", "context.electrochemistry.control_mode")


# --- reading the evidence of one field ---------------------------------------------------------------------------------


def _day(utc: Any) -> str | None:
    if not isinstance(utc, str):
        return None
    try:
        t = datetime.strptime(utc[:19], "%Y-%m-%dT%H:%M:%S")
    except ValueError:
        return None
    return f"{t.day} {t.strftime('%b %Y')}"


def _where(e: Mapping) -> str:
    return ", ".join(str(x) for x in (e.get("source_file"), e.get("locator")) if x)


def _quote_of(entries: Sequence[Mapping]) -> Mapping | None:
    quoted = [e for e in entries if isinstance(e, Mapping) and e.get("source_type") in ("document", "file_listing",
                                                                                       "spreadsheet") and e.get("quote")]
    return min(quoted, key=lambda e: len(str(e.get("quote")))) if quoted else None


def field_source(entries: Sequence[Mapping], colour: str) -> tuple[str, dict]:
    """``(label key, source)`` of ONE field from its evidence: ``source`` is ``{"text", "quote"?, "where"?}``, the
    words that say where the value came from (a quote with its file and line, the rule in plain words, "your answer on
    <date>")."""
    entries = [e for e in entries or () if isinstance(e, Mapping)]
    derivations = [e for e in entries if e.get("source_type") == "derivation"]
    answers = [e for e in entries if e.get("source_type") == "user_confirmation"]
    quote = _quote_of(entries)
    if colour == B.COLOUR_YELLOW:
        # 1.24.0 (DEC-102): a value carried over says where from ("From your answer for sample ZZ-A1", "From beamtime
        # <folder>, 3 Nov 2026"), never a quote of another value
        confirmed = {str(a.get("target_id")) for a in answers if a.get("target_id") is not None}
        carried = next((d for d in derivations if d.get("rule") in B.CARRY_RULES
                        and str(d.get("candidate_id") or d.get("value_id")) not in confirmed), None)
        if carried is not None:
            from .carry_over import source_words

            said = carried.get("source") or source_words(carried.get(B.CARRIED_FROM_KEY)) or "carried over from an answer"
            return "carried", {"text": said[:1].upper() + said[1:]}
        guess = next((d for d in derivations if d.get("guess") is True or d.get("rule") in B.GUESS_RULES), None)
        if guess is not None:
            q = guess.get("quote") or (quote or {}).get("quote")
            where = _where(guess) if guess.get("quote") else _where(quote or {})
            return "guess", {"text": RV.RULE_WORDS.get(str(guess.get("rule")), "my reading of your files"),
                             **({"quote": str(q)} if q else {}), **({"where": where} if where else {})}
        rule = next((d.get("rule") for d in derivations if d.get("rule") in B.FILL_RULES or d.get("rule") in B.TAKEN_RULES),
                    None)
        out = {"text": RV.RULE_WORDS.get(str(rule), "worked out from other values")}
        if quote is not None:
            out.update(quote=str(quote.get("quote")), where=_where(quote))
        return "worked", out
    if answers and not derivations:
        a = answers[-1]
        day = _day(a.get("timestamp"))
        return "answer", {"text": f"your answer on {day}" if day else "your answer"}
    reviewed = [a for a in answers if a.get("question") and "review" in str(a.get("question")).lower()]
    if reviewed:
        day = _day(reviewed[-1].get("timestamp"))
        return "answer", {"text": f"you confirmed it in the review on {day}" if day else "you confirmed it in the review"}
    if answers:
        day = _day(answers[-1].get("timestamp"))
        return "answer", {"text": f"your answer on {day}" if day else "your answer"}
    if any(d.get(B.ABSENCE_DERIVATION_KEY) is True for d in derivations):
        return "read", {"text": "no file and no answer states it, so the record says it is not reported"}
    rule = next((d.get("rule") for d in derivations if d.get("rule") in B.FILL_RULES), None)
    out = {"text": RV.RULE_WORDS.get(str(rule), "read from your files") if rule else "read from your files"}
    if quote is not None:
        out.update(quote=str(quote.get("quote")), where=_where(quote))
    return "read", out


# --- the page's data ---------------------------------------------------------------------------------------------------


def _ask(path: str) -> str:
    from . import plain_questions as P

    try:
        return P.ask_for(path, B.allowed_values(path))
    except Exception:  # noqa: BLE001 - a field with no wording: plainly
        return f"What is the {RV.field_words(path)}?"


def _plot_uri(bundle_dir: Path, result: Mapping) -> str | None:
    """The curve's plot as a data URI, when the result lists one inside the bundle whose bytes are the ones recorded."""
    from . import records as R

    for f in (result.get("outputs") or {}).get("files") or ():
        if not (isinstance(f, Mapping) and "plot" in str(f.get("role") or "")):
            continue
        path = R.contained_file(bundle_dir, str(f.get("relative_path") or ""))
        if path is None:
            continue
        try:
            data = path.read_bytes()
        except OSError:
            continue
        if len(data) > MAX_PLOT_BYTES or (f.get("sha256") and hashlib.sha256(data).hexdigest() != f.get("sha256")):
            continue
        kind = "image/svg+xml" if path.suffix.lower() == ".svg" else "image/png"
        return f"data:{kind};base64,{base64.b64encode(data).decode('ascii')}"
    return None


def _scans(result: Mapping) -> dict:
    table = result.get("scan_decisions") if isinstance(result.get("scan_decisions"), Mapping) else {}
    rows = [x for x in table.get("rows") or () if isinstance(x, Mapping)]

    def said(x: Mapping) -> dict:
        return {"scan": f"{x.get('run') or x.get('file') or ''} scan {x.get('scan')}".strip(),
                "by": "you" if x.get("decided_by") == "scientist" else "the rule",
                "reasons": [str(y.get("said")) for y in x.get("reasons") or () if isinstance(y, Mapping) and y.get("said")]}

    return {"kept": sum(1 for x in rows if x.get("decision") == "keep"),
            "dropped": [said(x) for x in rows if x.get("decision") == "drop"]}


def _statement(result: Mapping, scans: Mapping) -> str:
    """The processing's verification statement, in one line."""
    qc = result.get("qc") or {}
    verdict = qc.get("verdict")
    said = {"pass": "its quality checks passed", "warn": "its quality checks gave a warning",
            "fail": "its quality checks failed"}.get(str(verdict), "its quality checks were not run")
    reasons = ", ".join(str(r).replace("_", " ") for r in qc.get("reasons") or ())
    return (f"Processed by the skill's documented protocol (version {result.get('protocol_version')}): {said}" + (f" ({reasons})" if reasons else "")
            + f"; {scans['kept']} scan(s) kept, {len(scans['dropped'])} dropped.")


def _quick_merge_line(result: Mapping) -> str | None:
    """slice 5d (finding 15): how the curve compares with the scientists' own quick beamtime merge(s), in one line (a
    ROUGH reference, never the answer key), or ``None`` when no quick merge is linked to it."""
    from .processing.quick_merge import RESULT_KEY

    qms = [q for q in result.get(RESULT_KEY) or () if isinstance(q, Mapping)]
    if not qms:
        return None
    words = {"agree": "agrees with", "differs": "differs from", "not_comparable": "could not be compared with"}
    parts = []
    for q in qms[:5]:
        name = Path(str(q.get("relative_path") or "your quick merge")).name
        verdict = str(q.get("verdict") or "")
        parts.append(f"{words.get(verdict, 'compared with')} {name}" + ("" if verdict in words else
                                                                        f" ({verdict or 'no verdict'})"))
    more = f", and {len(qms) - 5} more" if len(qms) > 5 else ""
    return ("Your quick merge: this curve " + "; ".join(parts) + more
            + ". A rough reference only, never the answer key.")


#: slice 5e (DEC-104): the curve's measured values in plain words (the review page shows every one a record carries)
DESCRIPTOR_WORDS: Mapping[str, str] = {"edge_position": "Edge position (E0)", "white_line_energy": "White-line energy",
                                       "white_line_intensity": "White-line intensity",
                                       "edge_shift": "Edge shift from this beamtime's standard"}
CONDITION_WORDS: Mapping[str, str] = {"emission_energy_eV": "Emission analyser setting",
                                      "emission_line": "Tabulated emission line it is compared with",
                                      "emission_line_tabulated_eV": "That line's tabulated energy",
                                      "emission_detuning_eV": "Setting minus the tabulated line"}


def _number(v: Any, unit: str | None) -> str:
    if isinstance(v, float):
        text = f"{v:.4g}" if abs(v) < 100 else f"{v:.2f}"
    else:
        text = str(v)
    return f"{text} {unit}" if unit and unit not in ("mu_normalized",) else (
        f"{text} (edge-step units)" if unit == "mu_normalized" else text)


def measured_rows(draft: Mapping) -> list[dict]:
    """Every descriptor and series condition the record carries, in plain words, with its uncertainty and how it was
    made: nothing goes into a record the scientist did not see here."""
    rows = []
    for out in draft.get("descriptors_outputs") or ():
        for d in (out.get("descriptors") or ()) if isinstance(out, Mapping) else ():
            if not isinstance(d, Mapping):
                continue
            u = d.get("uncertainty") if isinstance(d.get("uncertainty"), Mapping) else {}
            sig = u.get("sigma")
            unc = (f"± {_number(sig, u.get('unit') or d.get('unit'))}" if isinstance(sig, (int, float)) else "not reported")
            rel = d.get("relative_to")
            rel_words = (rel.get("reference_label") if isinstance(rel, Mapping) else rel) if rel else None
            rows.append({"what": DESCRIPTOR_WORDS.get(str(d.get("name")), str(d.get("name"))),
                         "value": _number(d.get("value"), d.get("unit")), "uncertainty": unc,
                         **({"relative_to": str(rel_words)} if rel_words else {}),
                         "how": " ".join(x for x in (str(d.get("definition") or ""), str(u.get("notes") or "")) if x)})
    seen = set()
    for sr in draft.get("series") or ():
        for k, v in ((sr.get("conditions") or {}).items() if isinstance(sr, Mapping) else ()):
            if k in seen:
                continue
            seen.add(k)
            unit = "eV" if k.endswith("_eV") else None
            rows.append({"what": CONDITION_WORDS.get(k, k), "value": _number(v, unit), "uncertainty": "—",
                         "how": "As the kept scans' headers state it (an acquisition condition; nothing is corrected)."})
    return rows


def _curve_warnings(bundle: Mapping, gid: str) -> list[str]:
    """Why the group's latest undecided curve is put to the scientist (``[]`` when none waits)."""
    mine = [r for r in bundle.get("processing_results") or () if r.get("group_id") == gid
            and r.get("state") in B.PROCESSING_UNDECIDED_STATES and not B.processing_not_applicable(r)]
    if not mine or B.taken_rule(mine[-1]) or any(r.get("state") == B.STATE_SCIENTIST_CONFIRMED
                                                 for r in bundle.get("processing_results") or ()
                                                 if r.get("group_id") == gid):
        return []
    return B.curve_warnings(bundle, mine[-1])


def _record_title(bundle: Mapping, gid: str, draft: Mapping, label: str) -> dict:
    fields = draft.get("fields") or {}

    def value(path: str) -> Any:
        env = fields.get(path)
        return env.get("value") if isinstance(env, Mapping) else None

    sample = value("sample.material.name") or value("sample.sample_id")
    scale = value("context.electrochemistry.potential_scale")
    cond = [RV.value_words(p, value(p), scale) for p in CONDITION_PATHS if value(p) is not None]
    tags = [str(t) for t in draft.get("tags") or () if isinstance(t, str)]
    return {"sample": str(sample) if sample is not None else None, "conditions": cond + tags, "label": label}


def page_data(bundle_dir: Path) -> dict:
    """Everything the page shows, as data (``render_page`` makes the HTML). READS ONLY (the exposures aside)."""
    from . import mutations as M
    from . import questions as Q
    from . import records as R

    bundle_dir = Path(bundle_dir)
    with M.locked(bundle_dir):
        bundle = RV._load(bundle_dir)
    folder = (bundle.get("source_root") or {}).get("label") or bundle_dir.name
    marker = bool((bundle.get("self_test") or {}).get("test_marker"))
    composed = R.fresh_compositions(bundle_dir, bundle, test_marker=marker)
    built = RV._drafts_built(bundle_dir)
    stale = [gid for gid, draft, _ in composed if not (bundle_dir / R.DRAFTS_DIR / f"{gid}.draft.json").is_file()
             or R._on_disk_differs(bundle_dir, gid, draft, {})]
    labels = R.group_labels(bundle)
    results = {B.processing_id(r): r for r in bundle.get("processing_results") or ()}
    records: list[dict] = []
    exposed: list[tuple[str, str]] = []
    obj_kind = {**{c["candidate_id"]: "candidate" for c in bundle["candidates"]},
                **{m["value_id"]: "missing_value" for m in bundle["missing_values"]}}
    for gid, draft, comp in composed:
        colours = R.field_colours(comp)
        rows: list[dict] = []
        for path, env in sorted((draft.get("fields") or {}).items(), key=lambda kv: (RV.field_words(kv[0]), kv[0])):
            colour = colours.get(path)
            if colour not in (B.COLOUR_GREEN, B.COLOUR_YELLOW) or not isinstance(env, Mapping):
                continue
            label, source = field_source(env.get("evidence") or (), colour)
            scale = ((draft.get("fields") or {}).get("context.electrochemistry.potential_scale") or {}).get("value")
            rows.append({"path": path, "field": RV.field_words(path), "value": RV.value_words(path, env.get("value"), scale),
                         "colour": colour, "label": label, "source": source})
        for f in comp.get("filled") or ():
            exposed += [(obj_kind[i], i) for i in f.get("from") or () if i in obj_kind]
        needs = []
        for m in [*(comp.get("missing_required") or ()), *(comp.get("disagreements") or ())]:
            if any(n["path"] == m["path"] for n in needs):
                continue
            why = ("your files disagree about it" if m in (comp.get("disagreements") or ()) else
                   "from an approved curve" if m.get("from") == "an approved processing result" else "nobody stated it")
            needs.append({"path": m["path"], "field": RV.field_words(m["path"]), "value": "—", "colour": B.COLOUR_RED,
                          "label": "needs", "ask": (_curve_ask(m["path"]) if m.get("from") == "an approved processing result"
                                                    else _ask(m["path"])), "source": {"text": why}})
        optional = [{"path": p, "field": RV.field_words(p), "value": "—", "colour": B.COLOUR_GREY, "label": "optional",
                     "source": {"text": "not stated in your files"}} for p in comp.get("optional_unknown") or ()]
        grouping = comp.get("grouping") or {}
        member_stems = [labels.get(gid)] if gid in labels else []
        runs = len(comp.get("member_run_ids") or ())
        group_row = {"field": "which measurements make this record", "value": f"{runs} measurement(s)",
                     "colour": B.COLOUR_YELLOW if grouping.get("by_rule") else B.COLOUR_GREEN,
                     "label": "worked" if grouping.get("by_rule") else "answer",
                     "source": {"text": (RV.RULE_WORDS[B.GROUP_CLEAN_RULE_ID] + "".join(
                         # 1.27.0 (DEC-106, the one edit here): what common sense resolved, said beside the grouping
                         f" {n.get('why') or 'Logbook remark: ' + chr(8220) + str(n.get('text')) + chr(8221)}"
                         for n in grouping.get("common_sense") or ())) if grouping.get("by_rule")
                                else "you confirmed this grouping"}}
        proc = comp.get("processing") or {}
        curve = None
        r = results.get(proc.get("result")) if proc.get("result") else None
        if r is not None and draft.get("series"):
            scans = _scans(r)
            by_rule = bool(proc.get("by_rule"))
            curve = {"colour": B.COLOUR_YELLOW if by_rule else B.COLOUR_GREEN, "label": "worked" if by_rule else "answer",
                     # 1.27.0 (DEC-106): a curve taken with a warning names its rule and its warnings
                     "source": (RV.RULE_WORDS.get(proc["by_rule"], RV.RULE_WORDS[B.CURVE_CLEAN_RULE_ID])
                                + ("".join(f" Warning: {w}." for w in proc.get("warnings") or ()))) if by_rule
                     else "you approved this curve", "plot": _plot_uri(bundle_dir, r), "scans": scans,
                     "statement": _statement(r, scans), **({"quick_merge": qm} if (qm := _quick_merge_line(r)) else {}),
                     "measured": measured_rows(draft)}
        warned = _curve_warnings(bundle, gid) if curve is None else []
        counts = B.count_colours([colours])
        records.append({"title": _record_title(bundle, gid, draft, labels.get(gid, "a record")), "measurements": runs,
                        "rows": rows, "needs": needs, "optional": optional, "grouping": group_row, "curve": curve,
                        "curve_waits": warned, "counts": counts, "files": member_stems})
    records.sort(key=lambda x: (x["title"]["sample"] or "~", x["title"]["conditions"], x["title"]["label"]))
    if exposed:
        M.record_exposures(bundle_dir, [(sorted(set(exposed)), EXPOSURE_COMMAND)])
    # what needs the scientist first: the red items, by field, each with its one-line ask; then the open questions
    first: dict[str, dict] = {}
    for rec in records:
        for n in rec["needs"]:
            row = first.setdefault(n["path"], {"field": n["field"], "ask": n["ask"], "records": 0})
            row["records"] += 1
    questions_left = []
    questions_unread = False
    completeness_held = 0
    try:
        payload = Q.consolidate(bundle)
        blocking = [q for q in payload.get("questions") or () if q.get("blocking")]
        asks = _plain_asks(bundle, bundle_dir, payload, blocking)
        from .records import FIELD_REMAP

        by_ask: dict[str, dict] = {}
        for q, ask in zip(blocking, asks):
            row = by_ask.setdefault(ask, {"ask": ask, "about": 0, "questions": 0})
            row["about"] += int((q.get("applies_to") or {}).get("runs") or 0)
            row["questions"] += 1
            path = q.get("target_field_path")
            if path:
                first.pop(FIELD_REMAP.get(path, path), None)  # its question asks it: said once, as the question
        questions_left = list(by_ask.values())
        # the local completeness check, which can still hold a complete record at export (completeness.py)
        completeness_held = int((payload.get("record_completeness") or {}).get("held") or 0)
    except Exception:  # noqa: BLE001 - the page still shows the records, and says the questions could not be read
        questions_unread = True
    asked_groups = []
    for g in bundle.get("record_groups") or ():
        if g.get("status") == "proposed" and not B.group_builds_record(g):
            asked_groups.append({"label": labels.get(g["group_id"], "a group"),
                                 "why": B.group_problems(bundle, g) or ["it waits for your look"]})
    waiting_curves = [{"label": rec["title"]["label"], "why": rec["curve_waits"]} for rec in records if rec["curve_waits"]]
    guesses: dict[tuple, dict] = {}
    for rec in records:
        for row in rec["rows"]:
            if row["colour"] != B.COLOUR_YELLOW:
                continue
            key = (row["field"], row["value"], row["label"])
            g = guesses.setdefault(key, {"field": row["field"], "value": row["value"], "label": row["label"],
                                         "source": row["source"], "records": 0})
            g["records"] += 1
    totals = B.count_colours([R.field_colours(c) for _, _, c in composed])
    # slice 5e (DEC-104): what the measured data shows across the beamtime: information, never a value or a block
    try:
        from . import data_checks as DC

        checks = DC.beamtime_checks(bundle)
        for it in checks["items"]:
            it["records"] = [labels.get(g, "a record group") for g in it.get("groups") or ()]
    except Exception:  # noqa: BLE001 - the page still shows the records
        checks = {"items": [], "skipped": [], "unread": True}
    return {"beamtime": str(folder), "built": built, "stale": bool(stale), "records": records, "totals": totals,
            "needs_first": sorted(first.values(), key=lambda r: (-r["records"], r["field"])),
            "questions_left": questions_left, "questions_unread": questions_unread,
            "completeness_held": completeness_held, "groups_asked": asked_groups, "curves_waiting": waiting_curves,
            "guesses": sorted(guesses.values(), key=lambda r: (r["label"] != "guess", -r["records"], r["field"])),
            "older_format": B.needs_format_upgrade(bundle), "format": bundle.get("format_version"),
            "data_checks": checks,
            # slice 5f (DEC-105): the counter deduced from a file sequence (yellow), said in plain words
            "counter_deduction": _counter_said(bundle),
            # slice 5f (final review): the scientist's answers an ex situ record leaves out, said
            "answers_not_in_records": [x["statement"] for x in R.ex_situ_dropped_answers(bundle, composed)]}


def _counter_said(bundle: Mapping) -> str | None:
    try:
        from . import grouping as G

        d = G.counter_deduction(bundle)
        joined = G.deduction_joined_groups(bundle, d) if d else {}
    except Exception:  # noqa: BLE001 - the page stands without it
        return None
    if not d:
        return None
    # the groups it JOINED, named (review of 5f, minor): a wrong merge is visible at the end review
    return d["statement"] + (" It joined: " + "; ".join(" + ".join(map(str, j["stems"])) for j in list(joined.values())[:10])
                             + "." if joined else " It joined no runs.")


def _curve_ask(path: str) -> str:
    return {"measurement.series": "Is the processed curve right? Approve it, or say what to change.",
            "measurement.qc.status": "Is the processed curve good to use?",
            "descriptors.outputs": "Is the processed curve right? Approve it, or say what to change."}.get(
        path, "Is the processed curve right?")


def _plain_asks(bundle: Mapping, bundle_dir: Path, payload: Mapping, questions: Sequence[Mapping]) -> list[str]:
    """Each question's one-line ask, in the question site's plain wording (never its id); its field's plain ask when
    there is no plain wording."""
    try:
        from . import plain_asks as PA

        annotated = PA.annotate(list(questions), bundle, bundle_dir, payload)
    except Exception:  # noqa: BLE001
        annotated = list(questions)
    out = []
    for q in annotated:
        path = q.get("target_field_path")
        out.append(str(q.get("ask") or (_ask(str(path)) if path else "A question about this beamtime (ask Claude to "
                                                                      "show it)")))
    return out


# --- the HTML ---------------------------------------------------------------------------------------------------------


def _e(x: Any) -> str:
    return html.escape(str(x), quote=True)


def _marker(colour: str, label: str) -> str:
    return (f'<span class="mark mark-{_e(colour)}"><span class="dot" aria-hidden="true"></span>'
            f'{_e(LABELS.get(label, label))}</span>')


def _source(src: Mapping) -> str:
    out = _e(src.get("text") or "")
    if src.get("quote"):
        out += f'<q>{_e(src["quote"])}</q>'
    if src.get("where"):
        out += f'<span class="where">{_e(src["where"])}</span>'
    return out


def _row(r: Mapping) -> str:
    ask = f'<span class="ask">{_e(r["ask"])}</span>' if r.get("ask") else ""
    return (f'<tr class="c-{_e(r["colour"])}"><td class="m">{_marker(r["colour"], r["label"])}</td>'
            f'<th scope="row">{_e(r["field"])}</th><td class="v">{_e(r["value"])}</td>'
            f'<td class="s">{ask}{_source(r["source"])}</td></tr>')


def _counts(c: Mapping, *, big: bool = False) -> str:
    parts = []
    for colour, label in ((B.COLOUR_GREEN, "certain"), (B.COLOUR_YELLOW, "to glance at"), (B.COLOUR_RED, "need you"),
                          (B.COLOUR_GREY, "not stated, optional")):
        parts.append(f'<span class="count mark-{colour}"><span class="dot" aria-hidden="true"></span>'
                     f'<b>{int(c.get(colour) or 0)}</b> {label}</span>')
    return f'<p class="{"counts big" if big else "counts"}">' + "".join(parts) + "</p>"


def _record(rec: Mapping, open_: bool) -> str:
    t = rec["title"]
    head = _e(t["sample"] or "sample not stated")
    cond = " · ".join(_e(c) for c in t["conditions"]) or "conditions not stated"
    body = ['<table class="fields"><thead><tr><th scope="col">Colour</th><th scope="col">Field</th>'
            '<th scope="col">Value</th><th scope="col">Where it came from</th></tr></thead><tbody>']
    body += [_row(r) for r in rec["needs"]]
    body.append(_row(rec["grouping"]))
    body += [_row(r) for r in rec["rows"]]
    body.append("</tbody></table>")
    if rec["optional"]:
        body.append(f'<details class="optional"><summary>{len(rec["optional"])} field(s) not stated — optional, '
                    'nothing needed</summary><table class="fields"><tbody>'
                    + "".join(_row(r) for r in rec["optional"]) + "</tbody></table></details>")
    c = rec.get("curve")
    if c:
        drops = "".join(f'<li>{_e(d["scan"])} left out by {_e(d["by"])}'
                        + (f': {_e("; ".join(d["reasons"]))}' if d["reasons"] else "") + "</li>"
                        for d in c["scans"]["dropped"])
        plot = (f'<img src="{c["plot"]}" alt="The processed curve: each scan, the merged curve and the normalised result">'
                if c.get("plot") else '<p class="muted">No plot file was made for this curve.</p>')
        body.append(f'<section class="curve"><h4>The processed curve {_marker(c["colour"], c["label"])}</h4>'
                    f'<p>{_e(c["source"])}</p><p class="statement">{_e(c["statement"])}</p>'
                    + (f'<p class="quick-merge">{_e(c["quick_merge"])}</p>' if c.get("quick_merge") else "")
                    + f'{plot}'
                    f'<p>{c["scans"]["kept"]} scan(s) kept' + (f', {len(c["scans"]["dropped"])} left out:</p><ul>{drops}</ul>'
                                                              if drops else ", none left out.</p>")
                    + _measured_table(c.get("measured") or ()) + "</section>")
    elif rec.get("curve_waits"):
        body.append('<section class="curve"><h4>The processed curve ' + _marker(B.COLOUR_RED, "needs")
                    + '</h4><p>It has a warning, so I did not put it in: '
                    + _e("; ".join(rec["curve_waits"])) + ".</p></section>")
    n = rec["counts"]
    summary = (f'<summary><span class="rt">{head}</span><span class="rc">{cond}</span>'
               f'<span class="rm">{rec["measurements"]} measurement(s) · {_e(t["label"])}</span>'
               f'<span class="rn">{_counts(n)}</span></summary>')
    return f'<details class="record"{" open" if open_ else ""}>{summary}<div class="rb">{"".join(body)}</div></details>'


def _measured_table(rows: Sequence[Mapping]) -> str:
    if not rows:
        return ""
    body = "".join(f'<tr><th scope="row">{_e(r["what"])}</th><td class="v">{_e(r["value"])}'
                   + (f'<span class="where">relative to {_e(r["relative_to"])}</span>' if r.get("relative_to") else "")
                   + f'</td><td class="v">{_e(r["uncertainty"])}</td><td class="s">{_e(r["how"])}</td></tr>'
                   for r in rows)
    return ('<h4>Measured from this curve</h4><table class="fields measured"><thead><tr><th scope="col">What</th>'
            '<th scope="col">Value</th><th scope="col">Uncertainty</th><th scope="col">How it was made</th></tr>'
            f"</thead><tbody>{body}</tbody></table>")


def _checks_section(checks: Mapping) -> list[str]:
    """slice 5e (DEC-104): the beamtime's measured-data checks, for a look. Never counted as needing you."""
    items = [i for i in checks.get("items") or () if isinstance(i, Mapping)]
    out = ['<h2>What the measured data shows</h2>',
           '<p class="lede">Checks of the measured data across this beamtime, for your look. They are evidence: none '
           "changes a value or holds a record back.</p>"]
    if checks.get("unread"):
        out.append("<p>The measured-data checks could not be read just now.</p>")
    if items:
        lis = []
        for i in items[:60]:
            recs = i.get("records") or []
            q = f'<span class="ask">{_e(i["question"])}</span>' if i.get("question") else ""
            lis.append(f'<li class="check"><b>{_e(i.get("title") or "")}</b>{q} {_e(i.get("said") or "")}'
                       + (f' <span class="muted">({_e(", ".join(recs[:6]))}'
                          + (f" and {len(recs) - 6} more" if len(recs) > 6 else "") + ")</span>" if recs else "")
                       + "</li>")
        out.append('<ul class="plain checks">' + "".join(lis) + "</ul>")
    elif not checks.get("unread"):
        out.append("<p>Nothing across this beamtime's measured data needs your look.</p>")
    for sk in checks.get("skipped") or ():
        out.append(f'<p class="muted">{_e(sk.get("why") or "")}</p>')
    return out


CSS = """
:root{--bg:#fbfbf9;--fg:#1d1f21;--muted:#5b6066;--line:#dcdcd6;--panel:#ffffff;--focus:#1f5fbf;
--g:#1f7a3f;--g-bg:#e6f3ea;--y:#8a6100;--y-bg:#fbf1d6;--r:#b3261e;--r-bg:#fbe7e5;--n:#5b6066;--n-bg:#ececea}
@media (prefers-color-scheme:dark){:root:not([data-theme="light"]){--bg:#16181a;--fg:#e8e8e4;--muted:#a5aaaf;
--line:#33373b;--panel:#1d2023;--focus:#7fb0ff;--g:#7fd49a;--g-bg:#1d3324;--y:#f0c96a;--y-bg:#3a2f12;--r:#ff9a92;
--r-bg:#3d1f1c;--n:#a5aaaf;--n-bg:#2a2d30}}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--fg);font:15px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,
"Helvetica Neue",Arial,sans-serif;font-variant-numeric:tabular-nums}
::selection{background:var(--focus);color:var(--bg)}
main{max-width:1120px;margin:0 auto;padding:24px 16px 64px}
h1{font-size:1.6rem;line-height:1.2;margin:0 0 4px;text-wrap:balance}
h2{font-size:1.15rem;margin:32px 0 8px}
h4{font-size:1rem;margin:16px 0 6px;display:flex;gap:10px;align-items:center}
p{margin:6px 0;max-width:75ch}
.muted,.where{color:var(--muted)}
.lede{color:var(--muted);margin-bottom:12px}
.counts{display:flex;flex-wrap:wrap;gap:6px 16px;margin:8px 0;max-width:none}
.counts.big{font-size:1.05rem}
.count,.mark{display:inline-flex;align-items:center;gap:6px;white-space:nowrap}
.dot{width:10px;height:10px;border-radius:2px;display:inline-block;flex:none}
.mark{font-size:.82rem;font-weight:600;padding:1px 8px 1px 6px;border-radius:4px}
.mark-green .dot{background:var(--g)}.mark-yellow .dot{background:var(--y)}.mark-red .dot{background:var(--r)}
.mark-grey .dot{background:var(--n)}
.mark.mark-green{background:var(--g-bg);color:var(--g)}.mark.mark-yellow{background:var(--y-bg);color:var(--y)}
.mark.mark-red{background:var(--r-bg);color:var(--r)}.mark.mark-grey{background:var(--n-bg);color:var(--n)}
ul.plain{margin:6px 0;padding:0;list-style:none}ul.plain li{margin:5px 0}
.ask{display:block;font-weight:600}
q{display:block;font-style:normal;quotes:"\\201C" "\\201D"}
q::before{content:open-quote}q::after{content:close-quote}
.where{display:block;font-size:.85rem}
details.record{background:var(--panel);border:1px solid var(--line);border-radius:6px;margin:10px 0}
details.record>summary{cursor:pointer;padding:10px 14px;display:grid;grid-template-columns:1fr auto;gap:2px 16px;
list-style:none}
details.record>summary::-webkit-details-marker{display:none}
.rt{font-weight:700;font-size:1.05rem}.rc{grid-column:1}.rm{grid-column:1;color:var(--muted);font-size:.9rem}
.rn{grid-column:2;grid-row:1/4;align-self:center}.rn .counts{margin:0;justify-content:flex-end;font-size:.85rem}
.rb{padding:0 14px 14px}
table.fields{width:100%;border-collapse:collapse;margin:6px 0}
table.fields th,table.fields td{text-align:left;vertical-align:top;padding:7px 8px;border-top:1px solid var(--line)}
table.fields thead th{font-size:.8rem;color:var(--muted);font-weight:600;border-top:0}
table.fields th[scope=row]{font-weight:600;width:22%}
td.m{width:1%;white-space:nowrap}td.v{width:24%;overflow-wrap:anywhere}td.s{overflow-wrap:anywhere}
details.optional{margin-top:8px}details.optional summary{cursor:pointer;color:var(--muted)}
.curve img{max-width:100%;height:auto;border:1px solid var(--line);border-radius:4px;background:#fff}
.statement{color:var(--muted)}
ul.checks li{margin:8px 0}
.how{background:var(--panel);border:1px solid var(--line);border-radius:6px;padding:12px 16px;margin-top:24px}
:focus-visible{outline:2px solid var(--focus);outline-offset:2px}
@media (max-width:720px){details.record>summary{grid-template-columns:1fr}.rn{grid-column:1;grid-row:auto}
.rn .counts{justify-content:flex-start}table.fields thead{display:none}table.fields tr{display:grid;
grid-template-columns:auto 1fr;gap:2px 8px;border-top:1px solid var(--line);padding:6px 0}table.fields th,
table.fields td{border:0;padding:2px 4px;width:auto}td.s{grid-column:1/3}}
@media print{body{background:#fff;color:#000;font-size:11px}main{max-width:none;padding:0}
details.record{break-inside:avoid-page;border-color:#999}details.record>summary{padding:6px 0}
details>*:not(summary){display:block!important}details.optional>table{display:table!important}
.how{display:none}}
"""


#: A printed page shows every record in full: each closed section is opened before printing and closed again after
#: (inline; nothing is fetched). The print CSS above also shows a closed section's body where the browser allows it.
PRINT_SCRIPT = ("<script>(function(){var o=[];addEventListener('beforeprint',function(){o=[].slice.call("
                "document.querySelectorAll('details:not([open])'));o.forEach(function(d){d.open=true})});"
                "addEventListener('afterprint',function(){o.forEach(function(d){d.open=false})})})()</script>")


def render_page(data: Mapping) -> str:
    """The page, as one self-contained HTML document (module docstring)."""
    t = data["totals"]
    parts = [f'<h1>Review of the records: {_e(data["beamtime"])}</h1>',
             f'<p class="lede">{len(data["records"])} record(s). Every field of every record, with where it came from. '
             "Green is certain, yellow is mine to check, red needs you, grey is optional and not stated.</p>",
             _counts(t, big=True),
             '<ul class="plain">' + "".join(f'<li>{_marker(c, k)} {_e(COLOUR_WORDS[c])}</li>' for k, c in
                                            (("read", B.COLOUR_GREEN), ("guess", B.COLOUR_YELLOW),
                                             ("needs", B.COLOUR_RED), ("optional", B.COLOUR_GREY))) + "</ul>"]
    if data.get("older_format"):
        parts.append(f'<p><b>This beamtime was saved by an older version of the skill ({_e(data.get("format"))}).</b> '
                     "Ask Claude to build the records again: it brings the beamtime up to date, takes the groupings and "
                     "curves that need nothing from you, and writes this page again.</p>")
    if not data["built"]:
        parts.append("<p><b>No record is built yet.</b> The records below are what would be built now.</p>"
                     if data["records"] else "<p><b>No record is built yet</b>, so there is nothing to review here.</p>")
    elif data["stale"]:
        parts.append("<p><b>Your answers changed the records since they were last built.</b> Ask Claude to build them "
                     "again; this page already shows them as they would be.</p>")
    first = ['<h2>What needs you first</h2>']
    items = [f'<li>{_marker(B.COLOUR_RED, "needs")} <b>{_e(r["field"])}</b>: {_e(r["ask"])} '
             f'<span class="muted">({r["records"]} record(s))</span></li>' for r in data["needs_first"]]
    items += [f'<li>{_marker(B.COLOUR_RED, "needs")} {_e(q["ask"])}'
              + (f' <span class="muted">(asked {q["questions"]} times, one for each measurement)</span>'
                 if q.get("questions", 1) > 1 else
                 f' <span class="muted">({q["about"]} measurement(s))</span>' if q.get("about") else "") + "</li>"
              for q in data["questions_left"]]
    items += [f'<li>{_marker(B.COLOUR_RED, "needs")} The grouping of {_e(g["label"])}: '
              f'{_e("; ".join(g["why"]))}. Is it one record?</li>' for g in data["groups_asked"][:30]]
    if len(data["groups_asked"]) > 30:
        items.append(f'<li class="muted">…and {len(data["groups_asked"]) - 30} more groupings.</li>')
    items += [f'<li>{_marker(B.COLOUR_RED, "needs")} The curve of {_e(c["label"])} has a warning: '
              f'{_e("; ".join(c["why"]))}.</li>' for c in data["curves_waiting"]]
    if data.get("questions_unread"):
        first.append("<p><b>The questions could not be read just now</b>, so this list may be missing some. Ask Claude "
                     "to run <code>isaac bundle questions</code> to see them.</p>")
    if data.get("completeness_held"):
        n = data["completeness_held"]
        first.append(f"<p>{n} record{'s' if n != 1 else ''} may still be held back when the records are written: "
                     "the local completeness check wants each condition that tells two records of one sample apart "
                     "to be in the record, or declined.</p>")
    first.append('<ul class="plain">' + "".join(items) + "</ul>" if items else
                 "<p>Nothing to answer here.</p>" if data.get("questions_unread") or data.get("completeness_held") else
                 "<p>Nothing. Every record has what it needs.</p>")
    parts += first
    if data["guesses"]:
        parts.append("<h2>Guesses to glance at</h2>")
        parts.append('<ul class="plain">' + "".join(
            f'<li>{_marker(B.COLOUR_YELLOW, g["label"])} <b>{_e(g["field"])}</b>: {_e(g["value"])} '
            f'<span class="muted">({g["records"]} record(s))</span> — {_source(g["source"])}</li>'
            for g in data["guesses"][:60]) + "</ul>")
    if data.get("answers_not_in_records"):
        parts.append("<h2>Your answers not in a record</h2>")
        parts.append('<ul class="plain">' + "".join(f"<li>{_e(x)}</li>" for x in data["answers_not_in_records"][:40])
                     + "</ul>")
    if data.get("counter_deduction"):
        parts.append("<h2>Worked out from the file names</h2>")
        parts.append(f'<ul class="plain"><li>{_marker(B.COLOUR_YELLOW, "worked out")} {_e(data["counter_deduction"])}'
                     "</li></ul>")
    if data.get("data_checks"):
        parts += _checks_section(data["data_checks"])
    if data["records"]:
        parts.append("<h2>The records</h2>")
        parts += [_record(rec, open_=bool(rec["needs"]) or len(data["records"]) <= 3) for rec in data["records"]]
    example = next((r["title"]["sample"] for r in data["records"] if r["title"].get("sample")), None) or "X"
    parts.append('<section class="how"><h2>How to change something</h2><p>Tell Claude in the chat, in your own words, '
                 f"for example: <i>the form of sample {_e(example)} is powder</i>, or <i>the curve of the second "
                 "measurement looks wrong</i>. Claude records your answer and builds the records again; then open this page again.</p>"
                 "<p>Your one yes to the review approves the curves I processed and the groupings I chose; a yellow value you "
                 "leave as it is goes in as it is, and before anything is sent Claude asks you once about every yellow "
                 "value still left.</p></section>")
    return ("<!doctype html>\n<html lang=\"en\"><head><meta charset=\"utf-8\">"
            "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">"
            f"<title>Record review</title><style>{CSS}</style></head><body><main>"
            + "".join(parts) + "</main>" + PRINT_SCRIPT + "</body></html>\n")


def write_page(bundle_dir: Path, out: Path | None = None) -> dict:
    """Write the page (default ``<bundle>/review/index.html``) and say where, with the counts."""
    from .cli import _atomic_write

    bundle_dir = Path(bundle_dir)
    data = page_data(bundle_dir)
    target = Path(out) if out is not None else bundle_dir / PAGE_DIR / PAGE_FILE
    target.parent.mkdir(parents=True, exist_ok=True)
    _atomic_write(target, render_page(data).encode("utf-8"))
    return {"page": str(target), "records": len(data["records"]), "totals": data["totals"],
            "needs_you": len(data["needs_first"]) + len(data["questions_left"]) + len(data["groups_asked"])
            + len(data["curves_waiting"]),
            "statement": (f"The review page is written: {target}. Open it for the scientist (on a Mac: open "
                          f"{json.dumps(str(target))}).")}


def visible_text(page: str) -> str:
    """The text a reader sees (tags, the style block and data URIs stripped): what a test checks for ids."""
    import re

    body = re.sub(r"<style>.*?</style>", " ", page, flags=re.S)
    body = re.sub(r"<[^>]+>", " ", body)
    return html.unescape(body)


def iter_urls(page: str) -> Iterable[str]:
    import re

    stripped = re.sub(r"data:[a-z/+.-]+;base64,[A-Za-z0-9+/=]+", "", page)
    return re.findall(r"""(?:https?:)?//[^\s"'<>)]+""", stripped)
