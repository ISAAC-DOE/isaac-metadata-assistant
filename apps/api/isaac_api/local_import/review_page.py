"""``isaac bundle review <dir> --html [--out <path>]``: THE REVIEW PAGE (1.23.0, slice 5b of the 28 Nov 2026 design, DEC-101).

The owner's direction (2026-11-28): two outputs, the ISAAC record itself and "an easy way for the scientist to go through
every field of every record and see whether it looks right", colour-coded: green = read word for word from the files or
the scientist's own answer; yellow = the skill's guess or something it worked out (a grouping it chose, a curve it
processed), ready to send but not confirmed; red = the record needs it and it is unknown. A fourth, neutral state, grey,
is a field the record could carry but does not need and nothing states ("not stated — optional").

ONE self-contained HTML file (default ``<bundle>/review/index.html``): no network, no external font, script or image
(each processed curve is drawn as a small inline SVG from its normalised file; the full plots stay in the bundle's
processing folder), works opened from disk, prints, light and dark. It is a page to READ:
plain colleague wording, never an id, every colour carried by a text label too. Nothing is changed from the page: the
scientist tells Claude in the chat, Claude records the answer and rebuilds, and the page is written again.

Slice 5g (28 Nov 2026, the real 94-run page): summary before detail. A short legend; "What needs you first" with one
line per ask (its count; long lists of names behind "show the N"); what the end review's one yes approves (the clean
curves and the groupings the rule took) said ONCE in its own box at the end, never as red asks; the standards and
alignment groups that never become records in a collapsed note; the local completeness check said only for what the
open asks do not settle; the measured-data checks with their shared explanation once; every record collapsed with a
one-line summary, its fields under plain headings, what needs you first, the derivation behind "why". Nothing here
changes a value: it changes how things are said and shown.

1 Dec 2026 (the concise page; ``docs/superpowers/specs/2026-12-01-concise-review-page-design.md``): the owner found the
page unusable on a real 94-run beamtime ("When it says 'needs you', there's nothing actionable"; 2,981 field rows that
were 26 fields). It now opens with "Left for you": a short numbered list of decisions (``review_decisions``), each
with what is asked, the evidence to answer it (the quoted file line with its file and line, what the other records
already say, an earlier beamtime's answer) and a few words to say to Claude; then what the one "looks right" takes
in; then "What the records say", one line per field across all the records (``review_summary``); then one collapsed
line per record, opening to only what is its own; the measured-number methods said once.

It reads the bundle as validated and the records as they compose NOW (``records.fresh_compositions``); it writes only
the page and, as every read that shows parser values does (1.17.0), the exposures beside ``bundle.json``.
"""

from __future__ import annotations

import base64
import hashlib
import html
import json
import math
import re
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from . import bundle as B
from . import review as RV

#: where the page is written by default, inside the bundle folder
PAGE_DIR = "review"
PAGE_FILE = "index.html"
EXPOSURE_COMMAND = "bundle review --html"
#: the largest plot file read (bytes); a bigger one is named, not embedded
MAX_PLOT_BYTES = 4 * 1024 * 1024
#: slice 5g (item 9): a curve is DRAWN on the page as a small inline SVG from its normalised file, at most this many
#: points; a plot PNG is embedded only for a curve with no normalised file, only when it is this small, and only while
#: the page's PNG budget lasts (else it is named). The full plots stay in the bundle's processing folder.
SVG_MAX_POINTS = 260
MAX_INLINE_PNG_BYTES = 48 * 1024
PNG_BUDGET_BYTES = 2 * 1024 * 1024
#: each colour's text label, and what it means (never colour alone)
LABELS: Mapping[str, str] = {"read": "From your files", "answer": "Your answer", "guess": "My guess",
                             "knowledge": RV.KNOWLEDGE_LABEL,  # 1.28.0 (DEC-107)
                             "worked": "Worked out", "carried": "Carried over", "needs": "Needs you",
                             "optional": "Not stated — optional"}
COLOUR_OF_LABEL: Mapping[str, str] = {"read": B.COLOUR_GREEN, "answer": B.COLOUR_GREEN, "guess": B.COLOUR_YELLOW,
                                      "knowledge": B.COLOUR_YELLOW,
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
    <date>"). 1.30.0: a part split from a reading of the electrolyte as a whole says so, with the whole."""
    label, out = _field_source(entries, colour)
    split = next((d.get(B.SPLIT_KEY) for d in entries or () if isinstance(d, Mapping)
                  and d.get("source_type") == "derivation" and isinstance(d.get(B.SPLIT_KEY), Mapping)), None)
    if split is not None and label in ("read", "guess", "worked"):
        from .records import split_words

        out = {**out, "text": f"{out.get('text')}. {split_words(split)}"}
    weighed = next((d.get(B.WEIGHED_KEY) for d in entries or () if isinstance(d, Mapping)
                    and d.get("source_type") == "derivation" and isinstance(d.get(B.WEIGHED_KEY), Mapping)), None)
    if weighed is not None:
        out = {**out, "text": f"{out.get('text')} {B.weighed_words(weighed)}"}  # 1.30.0: the disagreement, in words
    return label, out


def _field_source(entries: Sequence[Mapping], colour: str) -> tuple[str, dict]:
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
        known = next((d for d in derivations if d.get("knowledge") is True or d.get("rule") == B.FILL_KNOWLEDGE_RULE_ID),
                     None)
        if known is not None:
            # 1.28.0 (DEC-107): "From my general knowledge", the anchor token and where it is
            a = known.get("anchor") or {}
            where = ("the folder name" if a.get("where") == "folder_name"
                     else ", ".join(str(x) for x in (a.get("path"), a.get("locator")) if x))
            return "knowledge", {"text": str(known.get("note") or RV.RULE_WORDS[B.FILL_KNOWLEDGE_RULE_ID]),
                                 **({"quote": str(a["token"])} if a.get("token") else {}),
                                 **({"where": where} if where else {})}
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


def _recorded_file(bundle_dir: Path, f: Mapping) -> Path | None:
    """A result's output file inside the bundle whose bytes are the ones recorded (``None`` otherwise)."""
    from . import records as R

    path = R.contained_file(bundle_dir, str(f.get("relative_path") or ""))
    if path is None:
        return None
    try:
        data = path.read_bytes()
    except OSError:
        return None
    if f.get("sha256") and hashlib.sha256(data).hexdigest() != f.get("sha256"):
        return None
    return path


def _plot_uri(bundle_dir: Path, result: Mapping, *, max_bytes: int = MAX_PLOT_BYTES) -> str | None:
    """The curve's plot file as a data URI, when the result lists one inside the bundle whose bytes are the ones
    recorded and it is at most ``max_bytes``."""
    for f in (result.get("outputs") or {}).get("files") or ():
        if not (isinstance(f, Mapping) and "plot" in str(f.get("role") or "")):
            continue
        path = _recorded_file(bundle_dir, f)
        if path is None:
            continue
        data = path.read_bytes()
        if len(data) > max_bytes:
            continue
        kind = "image/svg+xml" if path.suffix.lower() == ".svg" else "image/png"
        return f"data:{kind};base64,{base64.b64encode(data).decode('ascii')}"
    return None


def _plot_files(result: Mapping) -> list[str]:
    """The bundle-relative paths of the result's full plots (said on the page: the page shows a small drawing)."""
    return [str(f.get("relative_path")) for f in (result.get("outputs") or {}).get("files") or ()
            if isinstance(f, Mapping) and "plot" in str(f.get("role") or "") and f.get("relative_path")]


def _normalised_points(bundle_dir: Path, result: Mapping) -> list[tuple[float, float]]:
    """The normalised curve's ``(energy, norm)`` points from the result's recorded ``normalized`` file (``[]`` when
    there is none, its bytes are not the recorded ones, or it cannot be read)."""
    f = next((f for f in (result.get("outputs") or {}).get("files") or ()
              if isinstance(f, Mapping) and f.get("role") == "normalized"), None)
    path = _recorded_file(bundle_dir, f) if f is not None else None
    if path is None:
        return []
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []
    pts: list[tuple[float, float]] = []
    cols = None
    for line in lines:
        cells = [c.strip() for c in line.split(",")]
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if cols is None:
            try:
                float(cells[0])
            except ValueError:
                cols = cells
                continue
            cols = []
        try:
            e = float(cells[0])
            y = float(cells[cols.index("norm")] if "norm" in cols else cells[1])
        except (ValueError, IndexError):
            continue
        if math.isfinite(e) and math.isfinite(y):
            pts.append((e, y))
    return pts


def decimate(points: Sequence[tuple[float, float]], n: int = SVG_MAX_POINTS) -> list[tuple[float, float]]:
    """At most ``n`` of ``points`` (sorted by energy) for the drawing: per bucket its lowest and its highest point, so
    the white-line maximum and every dip stay in the drawing (review, minor); the first and last points always."""
    pts = sorted(points)
    if len(pts) <= n:
        return pts
    k = math.ceil(len(pts) / max(1, n // 2))
    out: list[tuple[float, float]] = []
    for i in range(0, len(pts), k):
        b = pts[i:i + k]
        out += sorted({min(b, key=lambda p: p[1]), max(b, key=lambda p: p[1])})
    if out[0] != pts[0]:
        out.insert(0, pts[0])
    if out[-1] != pts[-1]:
        out.append(pts[-1])
    return out


#: the drawing's frame (viewBox units); the page shows it at most 560 px wide and never under 400 px (it scrolls
#: sideways in its own box on a phone), so its 12-unit text reads at 10 to 14 px
SVG_W, SVG_H, SVG_LEFT, SVG_RIGHT, SVG_TOP, SVG_BOTTOM = 480, 190, 40, 10, 10, 28


def curve_svg(points: Sequence[tuple[float, float]], *, e0: Any = None) -> str | None:
    """slice 5g (item 9): the normalised curve as a small inline SVG (a few kB, where a full plot PNG is ~120 kB):
    the curve, its energy range, the edge-step levels 0 and 1, the curve's maximum, and E0 when the result states one.
    ``None`` for fewer than two points or no energy range. Drawn from the recorded file's numbers only; the full plots
    stay in the bundle's processing folder."""
    pts = decimate(points)
    if len(pts) < 2:
        return None
    w, h, left, right, top, bottom = SVG_W, SVG_H, SVG_LEFT, SVG_RIGHT, SVG_TOP, SVG_BOTTOM
    e_lo, e_hi = pts[0][0], pts[-1][0]
    if e_hi <= e_lo:
        return None
    ys = [v for _e, v in pts]
    y_max = max(ys)
    y_lo, y_hi = min(0.0, min(ys)), max(1.0, y_max)
    pad = (y_hi - y_lo) * 0.05 or 0.05
    y_lo, y_hi = y_lo - pad, y_hi + pad

    def x(e: float) -> float:
        return left + (e - e_lo) / (e_hi - e_lo) * (w - left - right)

    def y(v: float) -> float:
        return top + (y_hi - v) / (y_hi - y_lo) * (h - top - bottom)

    # whole pixels: the drawing is a thumbnail (the full plots stay in the bundle's processing folder)
    line = " ".join(f"{x(e):.0f},{y(v):.0f}" for e, v in pts)
    ticks = [(0, "0"), (1, "1")] + ([(y_max, f"{y_max:.2f}")] if y_max > 1.08 else [])
    parts = [f'<line class="pa" x1="{left}" y1="{y(v):.1f}" x2="{w - right}" y2="{y(v):.1f}"/>'
             f'<text class="pt" x="{left - 5}" y="{y(v) + 4:.1f}" text-anchor="end">{_e(t)}</text>' for v, t in ticks]
    label = f"The normalised curve from {e_lo:,.0f} to {e_hi:,.0f} eV, highest at {y_max:.2f}"
    e0v = e0 if isinstance(e0, (int, float)) and not isinstance(e0, bool) and e_lo <= e0 <= e_hi else None
    if e0v is not None:
        # the E0 label sits low, beside the edge's foot (never on the white line, which rises just after E0)
        anchor = "end" if x(e0v) > w * 0.7 else "start"
        tx = x(e0v) - 4 if anchor == "end" else x(e0v) + 4
        parts.append(f'<line class="pe" x1="{x(e0v):.1f}" y1="{top}" x2="{x(e0v):.1f}" y2="{h - bottom}"/>'
                     f'<text class="pt" x="{tx:.1f}" y="{y(0) - 6:.1f}" text-anchor="{anchor}">E0 {e0v:,.1f} eV</text>')
        label += f"; E0 at {e0v:,.1f} eV"
    parts.append(f'<polyline class="pl" points="{line}"/>')
    parts.append(f'<text class="pt" x="{left}" y="{h - 8}">{e_lo:,.0f} eV</text>'
                 f'<text class="pt" x="{w - right}" y="{h - 8}" text-anchor="end">{e_hi:,.0f} eV</text>'
                 f'<text class="pt" x="{(left + w - right) / 2:.0f}" y="{h - 8}" text-anchor="middle">energy</text>')
    return (f'<svg class="curve-svg" viewBox="0 0 {w} {h}" role="img" aria-label="{_e(label)}.">'
            + "".join(parts) + "</svg>")


class _PlotBudget:
    """The bytes of plot PNG the page may still embed (only for a curve with no normalised file to draw from)."""

    def __init__(self, total: int = PNG_BUDGET_BYTES):
        self.left = total


def _picture(bundle_dir: Path, result: Mapping, budget: _PlotBudget) -> dict:
    """``{"svg"?, "plot"?, "files"}``: the curve drawn small from its normalised file; else, while the page's PNG
    budget lasts, a small plot file embedded; and always the bundle-relative paths of its full plots."""
    out: dict = {"files": _plot_files(result)}
    svg = curve_svg(_normalised_points(bundle_dir, result), e0=(result.get("outputs") or {}).get("e0_eV"))
    if svg is not None:
        out["svg"] = svg
        return out
    uri = _plot_uri(bundle_dir, result, max_bytes=min(MAX_INLINE_PNG_BYTES, budget.left))
    if uri is not None:
        budget.left -= len(uri)
        out["plot"] = uri
    return out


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
    independent answer key ISAAC's curve is checked against, never the record's truth), or ``None`` when no quick merge is linked to it."""
    from .processing.quick_merge import MERGE_KEY_NOTE, RESULT_KEY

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
            + ". " + MERGE_KEY_NOTE)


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


def waiting_curve(bundle: Mapping, gid: str) -> tuple[Mapping | None, list[str]]:
    """The group's latest undecided curve put to the scientist, and why (``(None, [])`` when none waits)."""
    mine = [r for r in bundle.get("processing_results") or () if r.get("group_id") == gid
            and r.get("state") in B.PROCESSING_UNDECIDED_STATES and not B.processing_not_applicable(r)]
    if not mine or B.taken_rule(mine[-1]) or any(r.get("state") == B.STATE_SCIENTIST_CONFIRMED
                                                 for r in bundle.get("processing_results") or ()
                                                 if r.get("group_id") == gid):
        return None, []
    why = B.curve_warnings(bundle, mine[-1])
    return (mine[-1], why) if why else (None, [])


#: review I5: each warning code a curve can carry (its QC reasons, its review flags), in plain words
WARNING_WORDS: Mapping[str, str] = {
    "single_scan": "it rests on a single scan",
    "most_scans_dropped": "most of its scans were left out",
    "spots_disagree": "its spots disagree, with no majority (every spot kept)",
    "logbook_inferred_note_applied": "a logbook note was applied as I read it, not yet confirmed by you",
    "no_energy_reference": "no energy reference: no scan of the beamtime was aligned",
    "dose_reading_question": "an open question: beam damage, or the first scan still settling",
    "outlier_scans": "a scan stands out from the others", "outlier_scans_flagged": "a scan stands out from the others",
    "only_scan_with_edge": "only one of its scans shows the edge",
    "edge_from_single_scan": "its edge comes from a single scan",
    "scan_selection_proposed": "scans I propose to leave out, not yet confirmed by you",
    "absev_missing_beamline_unconfirmed": "scans read without an absev column while the beamline is not confirmed",
    "athena_named_by_scientist": "an Athena curve tied to it by the params file, not by its name",
    "scan_range_truncated": "a scan stops short of the others",
    "scan_never_reaches_edge": "a scan never reaches the edge",
    "merged_scan_has_zero_signal_points": "the merged curve has points with no signal",
    "reference_edges_disagree": "the energy reference's edges disagree",
    "reference_edge_in_too_few_scans": "the energy reference's edge is in too few scans",
    "not_an_energy_scan": "it is not an energy scan",
    "too_few_points_to_evaluate": "it has too few points to check",
}
_VERDICT_WORDS = {"warn": "its quality checks gave a warning", "fail": "its quality checks failed"}


def _code_words(code: Any) -> str:
    c = str(code)
    return WARNING_WORDS.get(c) or c.replace("_", " ")


def curve_warning_words(bundle: Mapping, result: Mapping) -> list[str]:
    """Review I5: why a curve waits for the scientist, in plain words (what happened, which scans), never an id or a
    code: read from the result itself (its QC verdict and reasons, its review flags, the scans the rule left out)."""
    from .mutations import SPOT_AS_A_WHOLE_WORDS, spots_judged_as_a_whole, unusable_curve_reasons

    out: list[str] = []
    if result.get("source") != "isaac_protocol":
        out.append("it is not the skill's own processing")
    files = (result.get("outputs") or {}).get("files") or ()
    if not any(isinstance(f, Mapping) and "normalized" in str(f.get("role") or "") for f in files):
        out.append("it made no normalised curve")
    qc = result.get("qc") or {}
    if qc.get("verdict") != "pass":
        out.append(_VERDICT_WORDS.get(str(qc.get("verdict")), "its quality checks were not run"))
    codes = [*(qc.get("reasons") or ()), *(f for f in result.get("review_flags") or () if f not in B.STANDING_REVIEW_FLAGS)]
    for c in dict.fromkeys(map(str, codes)):
        if c == "logbook_inferred_note_applied":
            # 2 Dec 2026: which scans my reading of which logbook line left out (the general words when none is listed)
            from . import remark_review as RR

            out.extend(RR.inferred_note_words(bundle, result) or [_code_words(c)])
            continue
        out.append(SPOT_AS_A_WHOLE_WORDS if c == "spots_disagree" and spots_judged_as_a_whole(result) else _code_words(c))
    if result.get("questions"):
        out.append("it has an open question")
    if unusable_curve_reasons(result):
        out.append("its curve is not a usable spectrum")
    dropped = _scans(result)["dropped"]
    if dropped:
        out.append("left out: " + "; ".join(f'{d["scan"]}' + (f' ({"; ".join(d["reasons"])})' if d["reasons"] else "")
                                            for d in dropped[:8])
                   + (f"; and {len(dropped) - 8} more" if len(dropped) > 8 else ""))
    return list(dict.fromkeys(out)) or ["it waits for your look"]


#: 1.27.0 (DEC-106): a taken curve whose record carries a logbook remark is approved on its own (review.py)
ONE_BY_ONE_ASK = ("Keep this record (its curve approved, the QC status in your words) or leave it out: its record "
                  "has a logbook remark that something went wrong, so the one “looks right” does not approve it. It "
                  "is asked once, with every record that carries the same remark (Left for you).")
#: review I3: a record whose group has no processing result yet
NO_CURVE_ASK = "This record has no processed curve yet: ask Claude to process it."


def process_command(gid: str) -> str:
    return f"isaac process <bundle_dir> --source <the beamtime folder you imported> --group {gid}"


def _left_out_ask(proc: Mapping, path: str) -> str:
    """Review I2: what a curve taken by rule could not give the record (its measured values without a processing time,
    say), and what to do: never the end review's yes."""
    first = {"descriptors.outputs": ("e0",), "measurement.series": ("series", "merged_series")}.get(path, ())
    said = [proc.get(k) for k in first] + list(proc.values())
    why = next((str(v)[len("not used: "):] for v in said if isinstance(v, str) and v.startswith("not used: ")), None)
    what = {"descriptors.outputs": "The curve's measured values", "measurement.series": "The processed curve"}.get(
        path, "Part of the processed curve")
    return (f"{what} could not go into the record" + (f": {why}" if why else "")
            + ". Ask Claude to process this record again.")


def _curve_warnings(bundle: Mapping, gid: str) -> list[str]:
    """Why the group's latest undecided curve is put to the scientist (``[]`` when none waits)."""
    return waiting_curve(bundle, gid)[1]


def _record_title(bundle: Mapping, gid: str, draft: Mapping, label: str) -> dict:
    fields = draft.get("fields") or {}

    def value(path: str) -> Any:
        env = fields.get(path)
        return env.get("value") if isinstance(env, Mapping) else None

    sample = value("sample.material.name") or value("sample.sample_id")
    scale = value("context.electrochemistry.potential_scale")
    cond = [RV.value_words(p, value(p), scale) for p in CONDITION_PATHS if value(p) is not None]
    tags = [str(t) for t in draft.get("tags") or () if isinstance(t, str)]
    from . import data_checks as DC

    g = next((x for x in bundle.get("record_groups") or () if x.get("group_id") == gid), None)
    cands = {c.get("candidate_id"): c for c in bundle.get("candidates") or () if isinstance(c, Mapping)}
    # slice 5g: a record with no sample stated is named as its files write the sample ("ZZ3, electrode 03"); and its
    # summary says the conditions its file names write (the potential, the cycling, the filter), so two records whose
    # fields read alike still differ at a glance (review, minor). Words only, never a value
    files_say = DC.sample_said(g, cands) if g is not None and sample is None else None
    return {"sample": str(sample) if sample is not None else None, "files_say": files_say,
            "conditions": cond + tags, "files_conditions": DC.conditions_said(g, cands) if g is not None else [],
            "label": label}


#: slice 5g (item 7): the plain headings a record's fields are grouped under, in order, by the start of their path
SECTIONS: Sequence[tuple[str, tuple[str, ...]]] = (
    ("Sample", ("sample.",)),
    ("Conditions", ("context.",)),
    ("Measurement", ("system.", "measurement.", "timestamps.", "grouping")),
    ("Attribution", ("attribution.",)),
    ("Processing", ("measurement.series", "measurement.qc", "descriptors.")),
)
_PROCESSING_PATHS = ("measurement.series", "measurement.qc", "descriptors.")


def section_of(path: str) -> str:
    if path.startswith(_PROCESSING_PATHS):
        return "Processing"
    for name, starts in SECTIONS:
        if path.startswith(starts):
            return name
    return "Other"


#: the order a record's rows are shown in: what needs the scientist, then what is mine to check, then what is certain
_COLOUR_ORDER = {B.COLOUR_RED: 0, B.COLOUR_YELLOW: 1, B.COLOUR_GREEN: 2, B.COLOUR_GREY: 3}
#: slice 5g (item 1): a clean curve taken by rule waits only for the end review's one yes
END_YES_CURVE_ASK = "Your one “looks right” at the end approves this curve (QC status valid)."
WARNED_CURVE_ASK = "The processed curve has a warning: look at it, then approve it or say what to change."
#: slice 5g (item 2): why a group can never become a record, in plain words (``questions.cannot_export_reasons``)
NOT_RECORD_WORDS: Mapping[str, str] = {
    "not_a_measurement_run": "its runs are not sample measurements",
    "no_scans": "none of its runs lists a scan",
    "processing_result_has_no_curve": "no processed curve could be made from it",
}
ROLE_WORDS: Mapping[str, str] = {"reference": "a reference standard", "alignment": "an alignment scan"}


def _not_record_why(group: Mapping, reason: str | None) -> str:
    said = [ROLE_WORDS[str(group.get("role"))]] if group.get("role") in ROLE_WORDS else []
    if reason:
        said.append("no ISAAC processing protocol covers its data" if reason.startswith("processing_not_applicable")
                    else NOT_RECORD_WORDS.get(reason, reason.replace("_", " ")))
    return "; ".join(said) or "it can never become a record"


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
    budget = _PlotBudget()
    # 2 Dec 2026 (remark_review): each taken curve's remarks, split into those the processing carried out (in the one
    # yes, "done" beside them) and those the scientist decides (one decision per remark)
    from . import remark_review as RR

    remarked = RR.curve_rows(bundle, composed, labels, results)
    # loop 3 of the 2 Dec 2026 audit: the curves the yes approves, keeps with a warning, or leaves waiting are THE
    # selection ``review --json`` and ``--accept`` read (``review.curve_selection``), never worked out here again
    sel = RV.curve_selection(bundle, composed, labels)
    taken_of = {c["group_id"]: c for c in sel["curves"]}
    waiting_of = {c["group_id"]: c for c in sel["waiting"]}
    for gid, draft, comp in composed:
        colours = R.field_colours(comp)
        rows: list[dict] = []
        scale = ((draft.get("fields") or {}).get("context.electrochemistry.potential_scale") or {}).get("value")
        for path, env in sorted((draft.get("fields") or {}).items(), key=lambda kv: (RV.field_words(kv[0]), kv[0])):
            colour = colours.get(path)
            if colour not in (B.COLOUR_GREEN, B.COLOUR_YELLOW) or not isinstance(env, Mapping):
                continue
            label, source = field_source(env.get("evidence") or (), colour)
            rows.append({"path": path, "field": RV.field_words(path), "value": RV.value_words(path, env.get("value"), scale),
                         "colour": colour, "label": label, "source": source, "section": section_of(path)})
        for f in comp.get("filled") or ():
            exposed += [(obj_kind[i], i) for i in f.get("from") or () if i in obj_kind]
        proc = comp.get("processing") or {}
        r = results.get(proc.get("result")) if proc.get("result") else None
        curve_taken = r is not None and bool(draft.get("series")) and bool(proc.get("by_rule"))
        w = waiting_of.get(gid)
        waiting, warned = (results[w["result_id"]], list(w["why"])) if w else (None, [])
        # review I3: a group with NO processing result at all (joined after processing ran) waits for processing:
        # one line, never three "is the curve right?" asks about a curve that does not exist
        unprocessed = r is None and not warned and not any(
            x.get("group_id") == gid for x in bundle.get("processing_results") or ())
        # 1.27.0 (DEC-106, review I1 of slice 5h): a taken curve whose record carries a logbook remark that something
        # went wrong is NOT approved by the one yes: it is approved on its own (review.py ``curves_one_by_one``)
        rm = remarked.get(gid) if curve_taken else None
        remarks = [str(x["text"]) for x in (rm or {}).get("open") or ()]
        remarks_done = [{k: x[k] for k in ("text", "where", "done")} for x in (rm or {}).get("done") or ()]
        needs = []
        for m in [*(comp.get("missing_required") or ()), *(comp.get("disagreements") or ())]:
            if any(n["path"] == m["path"] for n in needs):
                continue
            from_curve = m.get("from") == "an approved processing result"
            if from_curve and unprocessed and not m.get("blocked"):
                if not any(n.get("unprocessed") for n in needs):
                    needs.append({"path": "measurement.series", "field": "processed curve", "value": "—",
                                  "colour": B.COLOUR_RED, "label": "needs", "ask": NO_CURVE_ASK, "unprocessed": True,
                                  "command": process_command(gid), "section": "Processing",
                                  "source": {"text": "no processing result for this record's measurements"}})
                continue
            why = ("your files disagree about it" if m in (comp.get("disagreements") or ()) else
                   "from an approved curve" if from_curve else "nobody stated it")
            row = {"path": m["path"], "field": RV.field_words(m["path"]), "value": "—", "colour": B.COLOUR_RED,
                   "label": "needs", "from_curve": from_curve, "ask": _curve_ask(m["path"]) if from_curve else _ask(m["path"]),
                   "source": {"text": why}, "section": section_of(m["path"])}
            if from_curve and curve_taken and m["path"] == "measurement.qc.status" and remarks:
                row.update(ask=ONE_BY_ONE_ASK, one_by_one=True,
                           source={"text": "its record has a logbook remark: " + "; ".join(f"“{x}”" for x in remarks)})
            elif from_curve and curve_taken and m["path"] == "measurement.qc.status":
                # slice 5g (item 1): approved by the end review's one yes (DEC-101): said once, at the end of the page.
                # Review I2: ONLY the QC status; anything else a taken curve leaves out stays an ask
                row.update(ask=END_YES_CURVE_ASK, end_yes=True,
                           source={"text": "a curve I processed, with no warning, waiting for your look" + "".join(
                               f"; its logbook remark “{x['text']}” is already carried out ({x['done']})"
                               for x in remarks_done)})
            elif from_curve and curve_taken:
                row.update(ask=_left_out_ask(proc, m["path"]))
            elif from_curve and warned:
                row.update(ask=WARNED_CURVE_ASK, curve_warned=True, source={"text": "its processed curve has a warning"})
            needs.append(row)
        optional = [{"path": p, "field": RV.field_words(p), "value": "—", "colour": B.COLOUR_GREY, "label": "optional",
                     "source": {"text": "not stated in your files"}, "section": section_of(p)}
                    for p in comp.get("optional_unknown") or ()]
        grouping = comp.get("grouping") or {}
        member_stems = [labels.get(gid)] if gid in labels else []
        runs = len(comp.get("member_run_ids") or ())
        group_row = {"path": "grouping", "field": "which measurements make this record", "value": _plural(runs, "measurement"),
                     "colour": B.COLOUR_YELLOW if grouping.get("by_rule") else B.COLOUR_GREEN,
                     "label": "worked" if grouping.get("by_rule") else "answer", "section": "Measurement",
                     "source": {"text": (RV.RULE_WORDS[B.GROUP_CLEAN_RULE_ID] + "".join(
                         # 1.27.0 (DEC-106): what common sense resolved, said beside the grouping
                         f" {n.get('why') or 'Logbook remark: ' + chr(8220) + str(n.get('text')) + chr(8221)}"
                         for n in grouping.get("common_sense") or ())) if grouping.get("by_rule")
                                else "you confirmed this grouping"}}
        curve = None
        if r is not None and draft.get("series"):
            scans = _scans(r)
            by_rule = bool(proc.get("by_rule"))
            curve = {"colour": B.COLOUR_YELLOW if by_rule else B.COLOUR_GREEN, "label": "worked" if by_rule else "answer",
                     # 1.27.0 (DEC-106): a curve taken with a warning names its rule, and its warnings in plain
                     # words (what happened, which scans; never a code), shown beside it
                     "source": RV.RULE_WORDS.get(proc["by_rule"], RV.RULE_WORDS[B.CURVE_CLEAN_RULE_ID]) if by_rule
                     else "you approved this curve",
                     # loop 3: the selection's words (none when the warning is only a done remark's own note)
                     "warnings": list((taken_of.get(gid) or {}).get("warning_words") or ())
                     if by_rule and (taken_of.get(gid) or {}).get("warnings") else [],
                     **_picture(bundle_dir, r, budget), "scans": scans,
                     "statement": _statement(r, scans), **({"quick_merge": qm} if (qm := _quick_merge_line(r)) else {}),
                     **({"remarks_done": remarks_done} if remarks_done else {}),
                     "measured": measured_rows(draft)}
        counts = B.count_colours([colours])
        records.append({"title": _record_title(bundle, gid, draft, labels.get(gid, "a record")), "measurements": runs,
                        "rows": rows, "needs": needs, "optional": optional, "grouping": group_row, "curve": curve,
                        "curve_waits": warned,
                        **({"waiting_picture": _picture(bundle_dir, waiting, budget)} if waiting is not None else {}),
                        "counts": counts, "files": member_stems, "group_id": gid,
                        "grouping_by_rule": bool(grouping.get("by_rule")), "curve_by_rule": curve_taken,
                        "curve_remarks": remarks, "curve_remarks_done": remarks_done,
                        **({"remark_row": rm["row"]} if rm and rm.get("row") else {})})
    records.sort(key=lambda x: (x["title"]["sample"] or "~", x["title"]["conditions"], x["title"]["label"]))
    # Task 7 (DEC-109): the answers worth a check, worked out from the bundle as it is, beside their values; the parser
    # values their sentences quote are shown, so recorded as shown
    doubts = attach_doubts(bundle, records)
    exposed += [("candidate", c) for c in doubts.pop("quoted")]
    if exposed:
        M.record_exposures(bundle_dir, [(sorted(set(exposed)), EXPOSURE_COMMAND)])
    # what needs the scientist first: the red items, by field, each with its one-line ask; then the open questions. A
    # curve the end review's yes approves, and a warned curve (said once as its own line), are not listed here
    first: dict[str, dict] = {}
    for rec in records:
        for n in rec["needs"]:
            if n.get("end_yes") or n.get("curve_warned") or n.get("one_by_one"):
                continue
            row = first.setdefault("processing:none" if n.get("unprocessed") else n["path"],
                                   {"field": n["field"], "ask": n["ask"], "records": 0, "path": n["path"],
                                    "why": (n.get("source") or {}).get("text"),
                                    "from_curve": n.get("from_curve", False),
                                    **({"unprocessed": True} if n.get("unprocessed") else {})})
            row["records"] += 1
    questions_left: list[dict] = []
    questions_unread = False
    completeness: dict = {"held": 0}
    informational: set[str] = set()
    payload: Mapping = {}
    decision_questions: list[dict] = []
    try:
        reports: dict = {}
        payload = Q.consolidate(bundle, compositions_out=reports)
        blocking = [q for q in payload.get("questions") or () if q.get("blocking")]
        asks = _plain_asks(bundle, bundle_dir, payload, blocking)
        from .records import FIELD_REMAP

        questions_left = open_asks(bundle, blocking, asks)
        # 1 Dec 2026 (the concise page): each blocking question with the evidence the chat questions carry
        decision_questions, batches = _decision_questions(bundle, bundle_dir, payload, blocking, asks)
        if any(t for t, _ in batches):
            M.record_exposures(bundle_dir, [(list(dict.fromkeys(t)), c) for t, c in batches if t])
        for q in blocking:
            for path in (q.get("target_field_path"), q.get("field")):
                if path:
                    first.pop(FIELD_REMAP.get(path, path), None)  # its question asks it: said once, as the question
        # the local completeness check, which can still hold a complete record at export (completeness.py): said only
        # for what the open asks above do not settle
        completeness = held_after_asks(_gates(bundle, reports), payload.get("questions") or (),
                                       [rec["group_id"] for rec in records])
        informational = {h["group_id"] for h in Q.held_groups(bundle, payload) if h.get("informational")}
    except Exception:  # noqa: BLE001 - the page still shows the records, and says the questions could not be read
        questions_unread = True
        # review (minor): without the questions, a non-sample group is a note only when none of its conditions is
        # read two ways (a disagreement in it may affect a record, so it stays an ask)
        informational = {g["group_id"] for g in bundle.get("record_groups") or ()
                         if (g.get("role") or "sample") != "sample" and not _condition_conflicts(bundle, g)}
    asked_groups, not_records = [], []
    never = _never_reasons(bundle)
    for g in bundle.get("record_groups") or ():
        if g.get("status") == "proposed" and not B.group_builds_record(g):
            if g["group_id"] in informational:
                # slice 5g (item 2): a reference or alignment group that can never become a record is not an ask
                not_records.append({"label": labels.get(g["group_id"], "a group"),
                                    "why": _not_record_why(g, never.get(g["group_id"]))})
                continue
            asked_groups.append({"label": labels.get(g["group_id"], "a group"), "why": _group_why(bundle, g),
                                 "group_id": g["group_id"]})
    waiting_curves = [{"label": rec["title"]["label"], "why": rec["curve_waits"],
                       **({"picture": rec["waiting_picture"]} if rec.get("waiting_picture") else {})}
                      for rec in records if rec["curve_waits"]]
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
    # slice 5g (item 1): what the end review's ONE yes approves and confirms (DEC-101), said once at the end
    label_of = {rec["group_id"]: rec["title"]["label"] for rec in records}
    order = {rec["group_id"]: i for i, rec in enumerate(records)}

    def in_page_order(cs: Sequence[Mapping]) -> list[Mapping]:
        return sorted(cs, key=lambda c: order.get(c["group_id"], len(order)))

    end_yes = {"curves": [label_of[c["group_id"]] for c in in_page_order(sel["yes"])],
               "groupings": [rec["title"]["label"] for rec in records if rec.get("grouping_by_rule")],
               # 1.27.0 (DEC-106): the curves taken WITH a warning: the one yes keeps them unless one is left out
               "warned": [{"label": label_of[c["group_id"]], "why": list(c.get("warning_words") or ())}
                          for c in in_page_order(sel["yes_warned"])],
               # 2 Dec 2026 (remark_review): the curves whose logbook remark the processing already carried out
               "remarks_done": [{"label": rec["title"]["label"], "remarks": rec["curve_remarks_done"]} for rec in records
                                if rec.get("curve_by_rule") and not rec["curve_remarks"] and rec.get("curve_remarks_done")]}
    one_by_one = [{"label": rec["title"]["label"], "remarks": rec["curve_remarks"]} for rec in records
                  if rec["curve_remarks"]]
    pictures = {rec["title"]["label"]: {k: v for k, v in (rec.get("curve") or {}).items() if k in ("svg", "plot", "files")}
                for rec in records if rec["curve_remarks"]}
    # 2 Dec 2026 (remark_review): ONE decision per remark, over every record it is on (the page's record names)
    by_gid = {rec["group_id"]: rec for rec in records}
    remark_decisions = RR.decisions([{**rec["remark_row"], "record": rec["title"]["label"]} for rec in records
                                     if rec.get("remark_row")])
    for d in remark_decisions:
        d["pictures"] = [{"label": by_gid[g]["title"]["label"], **pictures.get(by_gid[g]["title"]["label"], {})}
                         for g in d["group_ids"][:2] if pictures.get(by_gid[g]["title"]["label"])]
    from . import review_decisions as RD

    from . import review_summary as RS

    # loop 3 of the 2 Dec 2026 audit: the optional fields no record needs, ONE "add if you know" block (the same items
    # ``review --json`` gives as ``optional_additions``), never a question to answer
    try:
        optional = RV.optional_additions(bundle, composed, payload or None)
    except Exception:  # noqa: BLE001 - the page still shows the records
        optional = None

    # 1 Dec 2026 (the concise page): each field once across the records, a record's own values, the methods once
    filled = RS.filled_fields(records)
    same = RS.same_keys(filled)
    for rec in records:
        rec["own_rows"] = RS.own_rows(rec, same)
    shown_groupings = RD.grouping_exposures(bundle, asked_groups)
    if shown_groupings:  # the readings a grouping decision prints are file values (as `bundle questions` records)
        M.record_exposures(bundle_dir, [(shown_groupings, EXPOSURE_COMMAND)])
    decisions = RD.all_decisions(bundle, decision_questions, records, sorted(first.values(), key=lambda r: (-r["records"], r["field"])),
                                 asked_groups, checks, waiting=waiting_curves,
                                 remarked=[{**x, "picture": pictures.get(x["label"]) or {}} for x in one_by_one],
                                 remark_decisions=remark_decisions,
                                 doubts=doubts)
    return {"beamtime": str(folder), "built": built, "decisions": decisions, "filled": filled, "doubts": doubts,
            "methods": RS.methods_once(records),
            "runs": len(bundle.get("runs") or ()), "stale": bool(stale), "records": records, "totals": totals,
            "needs_first": sorted(first.values(), key=lambda r: (-r["records"], r["field"])),
            "questions_left": questions_left, "questions_unread": questions_unread,
            "completeness_held": completeness["held"], "completeness": completeness,
            "groups_asked": asked_groups, "not_records": not_records, "curves_waiting": waiting_curves,
            "end_yes": end_yes, "curves_one_by_one": one_by_one, "remark_decisions": remark_decisions,
            "optional_additions": optional,
            "guesses": sorted(guesses.values(), key=lambda r: (r["label"] not in ("guess", "knowledge"),
                                                               r["label"] != "guess", -r["records"], r["field"])),
            "older_format": B.needs_format_upgrade(bundle), "format": bundle.get("format_version"),
            "data_checks": checks,
            # slice 5f (DEC-105): the counter deduced from a file sequence (yellow), said in plain words
            "counter_deduction": _counter_said(bundle),
            # slice 5f (final review): the scientist's answers an ex situ record leaves out, said
            "answers_not_in_records": [x["statement"] for x in R.ex_situ_dropped_answers(bundle, composed)]}


def attach_doubts(bundle: Mapping, records: Sequence[dict]) -> dict:
    """Task 7 (DEC-109): put each answer worth a check beside its value. A doubt reaches every record of the live
    groups it is about (``answer_doubts.groups_of``); there it is the ``doubt`` (``{"open", "text"}``) of the row of
    its field, and, with no such row (an absorber's, a filter label's) or when an open note already holds that row, one
    of the record's ``doubts``. Open: "Worth a check: …"; one the scientist said stands: "You said this one stands:
    …". One answer for several runs of a record is one line naming them. Changes no colour, label or count. Returns
    ``{"open": open answers, "confirmed": confirmed answers, "lines": the open ones, one per answer, "quoted": the
    parser values the sentences quote}``, counting only the doubts about a live record group (one whose runs are in
    no group concerns no record the page shows, so it is not left for the scientist here); a check that fails leaves
    the page without notes."""
    from . import answer_doubts as AD
    from .records import FIELD_REMAP

    out: dict = {"open": 0, "confirmed": 0, "lines": [], "quoted": []}
    # the whole block in one try (fix round 1, I-1): whatever part fails, the page shows the records without notes,
    # and no record is left with half of them (the notes are put on copies first, then onto the records)
    try:
        index = AD.Index(bundle)
        now = AD.current_doubts(bundle, index)
        groups = {d.doubt_id: AD.groups_of(bundle, d, index) for d in [*now["open"], *(d for d, _ in now["confirmed"])]}
        # final review M-4: a doubt about no live record group concerns no record to send: not left for you here
        live_open = [d for d in now["open"] if groups[d.doubt_id]]
        confirmed = [d for d, _ in now["confirmed"] if groups[d.doubt_id]]
        by_gid = {rec["group_id"]: rec for rec in records}
        placed: list[tuple[dict, dict | None, dict]] = []   # (record, row or None, note)
        taken: set[int] = set()
        for is_open, ds in ((True, live_open), (False, confirmed)):
            prefix = AD.OPEN_PREFIX if is_open else AD.CONFIRMED_PREFIX
            per: dict[tuple, list] = {}
            for d in ds:
                for gid in groups[d.doubt_id]:
                    if gid in by_gid:
                        path = FIELD_REMAP.get(d.field_path, d.field_path) if d.field_path else None
                        per.setdefault((gid, path), []).append(d)
            for (gid, path), group in per.items():
                rec = by_gid[gid]
                note = {"open": is_open, "text": ". ".join(prefix + line for line in AD.said_lines(group))}
                row = next((r for r in rec["rows"] if r["path"] == path), None) if path else None
                if row is not None and row.get("doubt") is None and id(row) not in taken:
                    taken.add(id(row))
                    placed.append((rec, row, note))
                else:
                    placed.append((rec, None, note))
        result = {"open": AD._answers(live_open), "confirmed": AD._answers(confirmed),
                  "lines": AD.said_lines(live_open), "quoted": AD.quoted_candidates([*live_open, *confirmed])}
    except Exception:  # noqa: BLE001 - the page still shows the records
        return out
    for rec, row, note in placed:
        if row is not None:
            row["doubt"] = note
        else:
            rec.setdefault("doubts", []).append(note)
    out.update(result)
    return out


def _decision_questions(bundle: Mapping, bundle_dir: Path, payload: Mapping, blocking: Sequence[Mapping],
                        asks: Sequence[str]) -> tuple[list[dict], list[tuple[list, str]]]:
    """The blocking questions as the decisions read them: with the earlier-answer hint (``answer_memory``), the plain
    ask, options and suggestion (``plain_asks``) and the evidence (``question_context``, in full), each with the page's
    one-line ask; and the exposures of what they print, each batch under its own command (as ``bundle questions``)."""
    from . import answer_memory as AM
    from . import plain_asks as PA
    from . import question_context as QC
    from .cli import _question_exposures

    qs = AM.annotate(list(blocking), bundle)
    earlier = AM.exposures(qs)
    try:
        qs = PA.annotate(qs, bundle, bundle_dir, payload)
    except Exception:  # noqa: BLE001 - the decision then has the page's ask and no options
        pass
    shown: list = []
    try:
        qs, shown = QC.annotate(qs, bundle, bundle_dir, full=True)
    except Exception:  # noqa: BLE001 - the decision then has no quoted evidence
        pass
    # the ask in one line: a long list of names it carries is the decision's measurements, shown on request
    qs = [{**q, "ask": short_ask(ask)[0]} for q, ask in zip(qs, asks)]
    try:
        hinted = list(_question_exposures(qs, bundle))
    except Exception:  # noqa: BLE001
        hinted = []
    return qs, [(hinted, EXPOSURE_COMMAND), (list(earlier), AM.EXPOSURE_COMMAND), (list(shown), QC.EXPOSURE_COMMAND)]


def _condition_conflicts(bundle: Mapping, g: Mapping) -> list:
    try:
        return list(B.group_condition_conflicts(bundle, g))
    except Exception:  # noqa: BLE001
        return []


_GENERIC_DISAGREEMENT = ("disagree about a condition", "read a condition two ways")


def _group_why(bundle: Mapping, g: Mapping) -> list[str]:
    """Why a grouping is asked, naming the condition its files read two ways (review, minor) instead of "a
    condition"."""
    from . import completeness as CP

    problems = list(B.group_problems(bundle, g) or ())
    named = list(dict.fromkeys(CP.words(str(c.get("condition"))) for c in _condition_conflicts(bundle, g)))
    if named:
        problems = [p for p in problems if not any(x in p for x in _GENERIC_DISAGREEMENT)]
        problems.insert(0, f"its files read {', '.join(named)} two ways")
    return problems or ["it waits for your look"]


def _never_reasons(bundle: Mapping) -> dict[str, str]:
    from . import questions as Q

    try:
        return Q.cannot_export_reasons(bundle)
    except Exception:  # noqa: BLE001 - the words are a nicety
        return {}


def _gates(bundle: Mapping, reports: Mapping) -> dict:
    """The local completeness gate per group, from the compositions ``questions.consolidate`` already made."""
    from . import completeness as CP

    try:
        return CP.gates(bundle, reports)
    except Exception:  # noqa: BLE001 - the page then says nothing about it
        return {}


def held_after_asks(gate_of: Mapping[str, Mapping], questions: Sequence[Mapping],
                    record_ids: Iterable[str] | None = None) -> dict:
    """slice 5g (item 4): the local completeness check AFTER the open asks are answered: ``{"held", "held_records",
    "held_groupings", "conditions": {words: groups}, "questions"}``: the groups still held by a distinguishing
    condition no BLOCKING question fills (a blocking question marked with ``completeness`` fills its conditions for
    its groups), counted apart as the page's records (``record_ids``; all of them when ``None``) and the groupings
    still asked (review I4), and how many later answers fill them (``completeness.answers_needed`` over the questions
    that are not blocking). Pure."""
    from . import completeness as CP

    settled = {(gid, c) for q in questions if q.get("blocking") and isinstance(q.get("completeness"), Mapping)
               for gid in q["completeness"].get("group_ids") or () for c in q["completeness"].get("conditions") or ()}
    held, by_words, held_ids = 0, {}, []
    for gid, gate in gate_of.items():
        if gate.get("ready"):
            continue
        left = [r for r in gate.get("conditions") or () if r.get("state") == CP.OPEN and (gid, r.get("condition")) not in settled]
        if not left:
            continue
        held += 1
        held_ids.append(gid)
        for w in dict.fromkeys(CP.words(str(r.get("condition"))) for r in left):
            by_words[w] = by_words.get(w, 0) + 1
    later = [q for q in questions if q.get("completeness") and not q.get("blocking") and not q.get("informational")]
    recs = set(record_ids) if record_ids is not None else set(held_ids)
    on_page = sum(1 for g in held_ids if g in recs)
    return {"held": held, "held_records": on_page, "held_groupings": held - on_page,
            "conditions": dict(sorted(by_words.items(), key=lambda kv: (-kv[1], kv[0]))),
            "questions": CP.answers_needed(later)["answers"] if later else 0}


def _run_of_targets(bundle: Mapping) -> dict[str, Any]:
    out: dict[str, Any] = {c["candidate_id"]: c.get("run_id") for c in bundle.get("candidates") or () if "candidate_id" in c}
    out.update({m["value_id"]: m.get("run_id") for m in bundle.get("missing_values") or () if "value_id" in m})
    return out


#: an ask's parenthesis this long (or naming this many items) is a list of names: folded behind "show the N"
_LONG_PAREN = re.compile(r"\s*\(([^()]{48,}|[^()]*,[^()]*,[^()]*)\)")


def short_ask(ask: str) -> tuple[str, str | None]:
    """slice 5g (item 5): ``(the ask in one line, the list it named or None)``: a long parenthesis (file names, "files
    88-91", "no. 01, 02, …") is taken out of the line and shown behind a disclosure."""
    m = _LONG_PAREN.search(ask)
    if m is None:
        return ask, None
    return (ask[:m.start()] + ask[m.end():]).strip(), m.group(1).strip()


def open_asks(bundle: Mapping, blocking: Sequence[Mapping], asks: Sequence[str]) -> list[dict]:
    """slice 5g (items 3 and 5): the blocking questions as the page's asks: ``{"ask", "about", "questions",
    "measurements", "listed"?}``, one per distinct ask (one line each, with the count; the measurements it names, to
    show behind "show the N measurements"). While the beamtime's environment convention is open, a measurement's own
    environment question is shown only for the measurements the convention does not reach (none: not shown). Pure."""
    runs = {r.get("run_id"): r for r in bundle.get("runs") or ()}
    run_of = _run_of_targets(bundle)
    env_q = next((q for q in blocking if q.get("kind") == "environment_convention"), None)
    covered = set(env_q.get("covers_value_ids") or ()) if env_q is not None else set()

    def stems(ids: Sequence[str]) -> list[str]:
        rids = list(dict.fromkeys(r for i in ids if (r := run_of.get(i)) is not None))
        return [str((runs.get(r) or {}).get("stem") or r) for r in rids]

    by_ask: dict[str, dict] = {}
    for q, ask in zip(blocking, asks):
        ids = [str(t.get("id")) for t in q.get("targets") or () if t.get("kind") in ("candidate", "missing_value")]
        about = int((q.get("applies_to") or {}).get("runs") or 0)
        if q.get("kind") == "environment_convention":
            ids = list(q.get("covers_value_ids") or ())
        elif env_q is not None and q.get("target_field_path") == B.ENVIRONMENT_PATH:
            left = [i for i in ids if i not in covered]
            if not left:
                continue  # the convention asks every measurement it asks about: one ask, not two
            # counted from what it still asks (a question built from several measurements' questions sums their
            # counts as they were before the convention took its share)
            ids = left
            about = len(stems(left)) or about
        line, listed = short_ask(ask)
        row = by_ask.setdefault(line, {"ask": line, "about": 0, "questions": 0, "measurements": []})
        row["about"] += about
        row["questions"] += 1
        row["measurements"] += [s for s in stems(ids) if s not in row["measurements"]]
        if listed and not row.get("listed"):
            row["listed"] = listed
    return list(by_ask.values())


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


def _plural(n: int, one: str, many: str | None = None) -> str:
    return f"{n} {one if n == 1 else (many or one + 's')}"


def _marker(colour: str, label: str) -> str:
    return (f'<span class="mark mark-{_e(colour)}"><span class="dot" aria-hidden="true"></span>'
            f'{_e(LABELS.get(label, label))}</span>')


#: a source's words longer than this show their first clause, the rest behind "why"
_SHORT_SOURCE = 90


def _source(src: Mapping) -> str:
    """Where a value came from: one short line (the file and line, or the rule's first clause), the full derivation
    and its quote behind a "why" disclosure (slice 5g, item 7)."""
    text = str(src.get("text") or "")
    where, quote = src.get("where"), src.get("quote")
    head = re.split(r"[:;]| \(", text, maxsplit=1)[0].strip() if text else ""
    if where:
        line = f'<span class="where">{_e(where)}</span>'
    elif head and len(head) <= _SHORT_SOURCE:
        line = _e(head[:1].upper() + head[1:])
    else:
        line = ""
    more = quote or (text and (where or head != text or len(head) > _SHORT_SOURCE))
    if not more:
        return line
    inner = _e(text[:1].upper() + text[1:]) if text else ""
    if quote:
        inner += f'<q>{_e(quote)}</q>'
    return f'{line}<details class="why"><summary>why</summary><p>{inner}</p></details>'


def _row(r: Mapping) -> str:
    ask = f'<span class="ask">{_e(r["ask"])}</span>' if r.get("ask") else ""
    note = _doubt_note(r)
    cmd = ""  # a record's own process command names its group id: kept in the data for Claude, never shown
    return (f'<tr class="c-{_e(r["colour"])}"><td class="m">{_marker(r["colour"], r["label"])}</td>'
            f'<th scope="row">{_e(r["field"])}</th><td class="v">{_e(r["value"])}{note}</td>'
            f'<td class="s">{ask}{_source(r["source"])}{cmd}</td></tr>')


def _picture_html(p: Mapping, alt: str) -> str:
    if p.get("svg"):
        fig = p["svg"]
    elif p.get("plot"):
        fig = f'<img src="{p["plot"]}" alt="{_e(alt)}">'
    else:
        fig = '<p class="muted">No drawing of this curve could be made from its files.</p>'
    files = list(dict.fromkeys(Path(f).name for f in p.get("files") or ()))
    note = (f'<p class="muted small">The full plot (each scan, the merged curve and the normalised result) is in the '
            f'bundle\'s processing folder for this record: {_e(", ".join(files))}.</p>' if files else "")
    return f'<figure class="pic">{fig}{note}</figure>'


def _measured_table(rows: Sequence[Mapping], *, with_how: bool = True) -> str:
    if not rows:
        return ""
    body = "".join(f'<tr><th scope="row">{_e(r["what"])}</th><td class="v">{_e(r["value"])}'
                   + (f'<span class="where">relative to {_e(r["relative_to"])}</span>' if r.get("relative_to") else "")
                   + f'</td><td class="v">{_e(r["uncertainty"])}</td>'
                   + (f'<td class="s">{_e(r["how"])}</td>' if with_how else "") + "</tr>"
                   for r in rows)
    return ('<h3>Measured from this curve</h3><div class="tablewrap"><table class="fields measured"><thead><tr>'
            '<th scope="col">What</th><th scope="col">Value</th><th scope="col">Uncertainty</th>'
            + ('<th scope="col">How it was made</th>' if with_how else "") + f'</tr></thead><tbody>{body}</tbody></table></div>')


def _rate(x: Any) -> str:
    return f"{x:,.0f}" if isinstance(x, (int, float)) and x >= 100 else f"{x:.3g}" if isinstance(x, (int, float)) else "—"


def _checks_section(checks: Mapping) -> list[str]:
    """slice 5e (DEC-104): the beamtime's measured-data checks, for a look. Never counted as needing you. slice 5g
    (item 6): what they share is said once at the top (the count-rate ladder as a small table, the gain assumption);
    each item is one or two lines with its numbers, under its check's title."""
    items = [i for i in checks.get("items") or () if isinstance(i, Mapping)]
    shared = checks.get("shared") if isinstance(checks.get("shared"), Mapping) else {}
    out = ['<h2>What the measured data shows</h2>',
           f'<p class="lede">{_e(shared.get("said") or "Checks of the measured data across this beamtime, for your look. They are evidence: none changes a value or holds a record back.")}</p>']
    if checks.get("unread"):
        out.append("<p>The measured-data checks could not be read just now.</p>")
    lad = shared.get("ladder") or {}
    if items and lad:
        rows = "".join(f'<tr><th scope="row">filter {_e(f)}</th><td class="v">{_rate(r.get("median"))}</td>'
                       f'<td class="v">{_rate(r.get("min"))} – {_rate(r.get("max"))}</td><td class="v">{_e(r.get("scans"))}</td></tr>'
                       for f, r in lad.items())
        ref = shared.get("gain_reference")
        out.append('<div class="shared"><p>The I0 count rate per second at each filter setting, as this beamtime\'s '
                   "scans state it in their headers (leaving out every run whose filter is in question)"
                   + (f"; rates at another stated I0 gain are scaled to gain {ref:.3g}" if isinstance(ref, (int, float)) else "")
                   + '. Each filter check below compares a run\'s rate with these:</p><div class="tablewrap">'
                   '<table class="fields ladder"><thead><tr><th scope="col">Filter</th><th scope="col">Median per s</th>'
                   '<th scope="col">Range</th><th scope="col">Scans</th></tr></thead><tbody>'
                   f'{rows}</tbody></table></div></div>')
    if items and shared.get("gain_assumption"):
        out.append(f'<p class="muted">{_e(shared["gain_assumption"])}</p>')
    if items:
        by_title: dict[str, list[Mapping]] = {}
        for i in items[:80]:
            by_title.setdefault(str(i.get("title") or ""), []).append(i)
        for title, its in by_title.items():
            lis = []
            for i in its:
                recs = i.get("records") or []
                q = f'<span class="ask">{_e(i["question"])}</span>' if i.get("question") else ""
                lis.append(f'<li class="check">{q}{_e(i.get("brief") or i.get("said") or "")}'
                           + (f' <span class="muted">({_e(", ".join(recs[:4]))}'
                              + (f" and {len(recs) - 4} more" if len(recs) > 4 else "") + ")</span>" if recs else "")
                           + "</li>")
            out.append(f'<h3>{_e(title)} <span class="muted">({len(its)})</span></h3><ul class="plain checks">'
                       + "".join(lis) + "</ul>")
    elif not checks.get("unread"):
        out.append("<p>Nothing across this beamtime's measured data needs your look.</p>")
    for sk in checks.get("skipped") or ():
        out.append(f'<p class="muted">{_e(sk.get("why") or "")}</p>')
    return out


CSS = """
:root{--bg:#fbfbf9;--fg:#1d1f21;--muted:#5b6066;--line:#dcdcd6;--panel:#ffffff;--focus:#1f5fbf;--quote:#f3f3ef;
--g:#1f7a3f;--g-bg:#e6f3ea;--y:#8a6100;--y-bg:#fbf1d6;--r:#b3261e;--r-bg:#fbe7e5;--n:#5b6066;--n-bg:#ececea}
@media (prefers-color-scheme:dark){:root:not([data-theme="light"]){--bg:#16181a;--fg:#e8e8e4;--muted:#a5aaaf;
--line:#33373b;--panel:#1d2023;--focus:#7fb0ff;--quote:#24272a;--g:#7fd49a;--g-bg:#1d3324;--y:#f0c96a;--y-bg:#3a2f12;
--r:#ff9a92;--r-bg:#3d1f1c;--n:#a5aaaf;--n-bg:#2a2d30}}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--fg);font:15px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,
"Helvetica Neue",Arial,sans-serif;font-variant-numeric:tabular-nums}
::selection{background:var(--focus);color:var(--bg)}
main{max-width:1080px;margin:0 auto;padding:28px 16px 72px}
h1{font-size:1.5rem;line-height:1.3;margin:0 0 6px;text-wrap:balance;overflow-wrap:anywhere}
h2{font-size:1.15rem;margin:44px 0 6px;text-wrap:balance}
h3{font-size:1rem;margin:20px 0 4px;line-height:1.4;text-wrap:balance}
p{margin:6px 0;max-width:75ch}
.muted,.where{color:var(--muted)}.small{font-size:.86rem}
.lede{color:var(--muted);margin:0 0 4px}
.status{display:flex;flex-wrap:wrap;gap:6px 18px;margin:12px 0 0;padding:0;list-style:none}
.status li{display:flex;align-items:center;gap:8px}
.local{font-size:.86rem;color:var(--muted);margin-top:10px}
.counts{display:flex;flex-wrap:wrap;gap:6px 16px;margin:8px 0;max-width:none}
.count,.mark{display:inline-flex;align-items:center;gap:6px;white-space:nowrap}
.dot{width:9px;height:9px;border-radius:2px;display:inline-block;flex:none}
.mark{font-size:.8rem;font-weight:600;padding:1px 8px 1px 6px;border-radius:4px}
.mark-green .dot,.dot-green{background:var(--g)}.mark-yellow .dot,.dot-yellow{background:var(--y)}
.mark-red .dot,.dot-red{background:var(--r)}.mark-grey .dot,.dot-grey{background:var(--n)}
.mark.mark-green{background:var(--g-bg);color:var(--g)}.mark.mark-yellow{background:var(--y-bg);color:var(--y)}
.mark.mark-red{background:var(--r-bg);color:var(--r)}.mark.mark-grey{background:var(--n-bg);color:var(--n)}
ul.plain{margin:6px 0;padding:0;list-style:none}ul.plain li{margin:6px 0}
ul.plain li,details.names p,.rm,.rt,.rc,.pic p,td,th,dd,blockquote{overflow-wrap:anywhere}
details>summary{cursor:pointer;color:var(--muted);font-size:.88rem;width:fit-content;max-width:100%}
details>summary:hover{color:var(--fg)}
details.why,details.names{margin-top:4px}
details.why p,details.names p{font-size:.9rem;margin:4px 0}
.where{display:block;font-size:.85rem}
q{font-style:normal;quotes:"\\201C" "\\201D"}q::before{content:open-quote}q::after{content:close-quote}
details.why q{display:block}
.legend-box{margin-top:10px}
.legend{display:grid;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));gap:6px 20px;margin:8px 0 0;padding:0;
list-style:none}.legend li{display:flex;flex-direction:column;gap:2px}.legend li span.muted{font-size:.9rem}
ol.decisions{list-style:none;margin:10px 0 0;padding:0;counter-reset:d}
li.decision{counter-increment:d;background:var(--panel);border:1px solid var(--line);border-radius:8px;
padding:16px 18px 14px;margin:12px 0;display:grid;grid-template-columns:2rem minmax(0,1fr);column-gap:10px}
li.decision::before{content:counter(d);font-weight:700;color:var(--r);font-size:1.05rem;line-height:1.4}
li.decision h3{margin:0 0 4px}
.about{color:var(--muted);font-size:.92rem;margin:0 0 8px}
dl.ev{margin:6px 0 0}
dl.ev dt{color:var(--muted);font-size:.82rem;font-weight:600;margin-top:10px}
dl.ev dd{margin:2px 0 0;min-width:0}dl.ev dd p{margin:0 0 4px}
blockquote{margin:2px 0 6px;padding:6px 10px;background:var(--quote);border-radius:4px;max-width:75ch}
blockquote p{margin:0}.cite{display:block;font-size:.82rem;color:var(--muted);margin-top:2px}
.tablewrap{overflow-x:auto;max-width:100%}
table.mini{border-collapse:collapse;font-size:.88rem;margin:2px 0}
table.mini th,table.mini td{text-align:left;padding:3px 14px 3px 0;border-top:1px solid var(--line);vertical-align:top}
table.mini thead th{border-top:0;color:var(--muted);font-weight:600;font-size:.82rem}
.say{margin-top:12px;padding:10px 12px;border:1px dashed var(--line);border-radius:6px}
.say p{margin:2px 0}.say-h{font-size:.86rem;color:var(--muted);font-weight:600}
.say q{font-weight:600}
.doubt{display:block;font-size:.86rem;margin-top:4px;padding:4px 8px;border-radius:4px;background:var(--n-bg)}
.doubt.open{background:var(--y-bg)}
ul.notes{margin:8px 0}
.pics{margin-top:8px}
.box{background:var(--panel);border:1px solid var(--line);border-radius:8px;padding:12px 18px;margin-top:12px}
.box h2{margin-top:4px}
ul.glance li{display:flex;flex-wrap:wrap;gap:4px 10px;align-items:baseline}ul.glance li details{flex-basis:100%}
.note{background:var(--panel);border:1px solid var(--line);border-radius:6px;padding:10px 14px;margin:12px 0}
h3.sub{margin:22px 0 2px;font-size:.95rem}
table.fill{width:100%;border-collapse:collapse;margin:8px 0;table-layout:fixed}
table.fill th,table.fill td{text-align:left;vertical-align:top;padding:8px 12px 8px 0;border-top:1px solid var(--line)}
table.fill thead th{border-top:0;color:var(--muted);font-size:.82rem;font-weight:600}
table.fill th[scope=row]{width:20%;font-weight:600}table.fill td.s{width:34%;font-size:.88rem}
.vgroup{display:flex;flex-wrap:wrap;gap:4px 10px;align-items:baseline;margin:0 0 4px}
.vals{display:flex;flex-wrap:wrap;gap:2px 14px}.val .n{color:var(--muted);font-size:.84rem}
details.record{background:var(--panel);border:1px solid var(--line);border-radius:6px;margin:6px 0}
details.record>summary{padding:8px 14px;display:grid;grid-template-columns:minmax(0,1fr) auto;gap:0 16px;
list-style:none;color:var(--fg);font-size:1rem;width:auto}
details.record>summary::-webkit-details-marker{display:none}
details.record>summary .rt::before{content:"";display:inline-block;width:0;height:0;margin-right:8px;
vertical-align:middle;border-left:6px solid var(--muted);border-top:5px solid transparent;
border-bottom:5px solid transparent;transition:transform .15s ease-out}
details.record[open]>summary .rt::before{transform:rotate(90deg)}
.rt{font-weight:700}.by-files{font-weight:400;font-size:.85rem}.rc{grid-column:1;font-size:.92rem}
.rm{grid-column:1;color:var(--muted);font-size:.85rem}
.rn{grid-column:2;grid-row:1/4;align-self:center;font-size:.86rem;text-align:right}.need{color:var(--r);font-weight:600}
.rb{padding:0 14px 14px}
table.fields{width:100%;border-collapse:collapse;margin:6px 0}
table.fields th,table.fields td{text-align:left;vertical-align:top;padding:7px 8px;border-top:1px solid var(--line)}
table.fields thead th{font-size:.8rem;color:var(--muted);font-weight:600;border-top:0}
table.fields th[scope=row]{font-weight:600}
td.m{white-space:nowrap}td.v{overflow-wrap:anywhere}td.s{overflow-wrap:anywhere}
table.rec{table-layout:fixed}table.rec col.c1{width:9.5rem}table.rec col.c2{width:22%}table.rec col.c3{width:24%}
thead.sr{position:absolute;width:1px;height:1px;overflow:hidden;clip-path:inset(50%);white-space:nowrap}
table.ladder{max-width:560px}
.ask{display:block;font-weight:600}
.pic{margin:8px 0;overflow-x:auto}
.curve img{max-width:100%;height:auto;border:1px solid var(--line);border-radius:4px;background:#fff}
.curve-svg{display:block;width:100%;max-width:520px;min-width:320px;height:auto;border:1px solid var(--line);border-radius:4px;
background:var(--bg)}.curve-svg .pl{fill:none;stroke:var(--fg);stroke-width:1.6;stroke-linejoin:round}
.curve-svg .pa{stroke:var(--line);stroke-width:1}.curve-svg .pe{stroke:var(--y);stroke-width:1;stroke-dasharray:4 3}
.curve-svg .pt{fill:var(--muted);font-size:12px}
ul.own li{display:grid;grid-template-columns:auto minmax(0,1fr) minmax(0,34%);gap:2px 12px;align-items:baseline;
margin:4px 0;padding-top:6px;border-top:1px solid var(--line)}.of{color:var(--muted)}.osrc{font-size:.86rem}
details.more{margin:8px 0}details.more>summary{font-size:.95rem}
ul.checks li{margin:8px 0}
ol.steps li{margin:4px 0}
:focus-visible{outline:2px solid var(--focus);outline-offset:2px}
@media (max-width:720px){li.decision{grid-template-columns:1.4rem minmax(0,1fr);padding:14px 12px}
details.record>summary{grid-template-columns:1fr}.rn{grid-column:1;grid-row:auto;text-align:left}
table.fill,table.fill tbody,table.fill tr,table.fill td,table.fill th{display:block;width:auto!important}
table.fill thead{display:none}table.fill tr{border-top:1px solid var(--line);padding:6px 0}
table.fill th,table.fill td{border:0;padding:2px 0}
table.rec thead{display:none}table.rec tr{display:grid;grid-template-columns:auto 1fr;gap:2px 8px;
border-top:1px solid var(--line);padding:6px 0}table.rec th,table.rec td{border:0;padding:2px 4px;width:auto}
table.rec td.v{grid-column:2}table.rec td.s{grid-column:1/3}table.rec,table.rec tbody{display:block}
table.rec colgroup{display:none}.curve-svg{min-width:0}ul.own li{grid-template-columns:auto minmax(0,1fr)}
.osrc{grid-column:1/3}}
@media (prefers-reduced-motion:reduce){details.record>summary .rt::before{transition:none}}
@media print{:root,:root:not([data-theme="light"]){--bg:#fff;--fg:#000;--muted:#444;--line:#999;--panel:#fff;--quote:#f3f3f3;
--g:#1f7a3f;--g-bg:#e6f3ea;--y:#7a5600;--y-bg:#fbf1d6;--r:#b3261e;--r-bg:#fbe7e5;--n:#444;--n-bg:#ececea}
body{background:#fff;color:#000;font-size:12px}main{max-width:none;padding:0}
details.record,li.decision{break-inside:avoid-page;border-color:#999}details.record>summary{padding:6px 0}
details>*:not(summary){display:block!important}details.optional>table{display:table!important}
details.why>summary,details.names>summary{display:none}.how-change{display:none}}
"""


#: A printed page shows every record in full: each closed section is opened before printing and closed again after
#: (inline; nothing is fetched). The print CSS above also shows a closed section's body where the browser allows it.
PRINT_SCRIPT = ("<script>(function(){var o=[];addEventListener('beforeprint',function(){o=[].slice.call("
                "document.querySelectorAll('details:not([open])'));o.forEach(function(d){d.open=true})});"
                "addEventListener('afterprint',function(){o.forEach(function(d){d.open=false})})})()</script>")

#: slice 5g (item 8): the four states, each with its text labels (never colour alone)
LEGEND: Sequence[tuple[str, tuple[str, ...], str]] = (
    (B.COLOUR_GREEN, ("read", "answer"), "Certain: read word for word from your files, or your own answer."),
    (B.COLOUR_YELLOW, ("guess", "knowledge", "worked", "carried"),
     "Mine to check: a guess, something from my general knowledge (anchored on a word of your files), something I "
     "worked out, or carried over from an answer. Ready to send, not confirmed."),
    (B.COLOUR_RED, ("needs",), "The record needs it and nobody knows it yet."),
    (B.COLOUR_GREY, ("optional",), "Not stated in your files, and the record does not need it."),
)


#: review I4: what to answer for each distinguishing condition the completeness check still wants
def _condition_answer(words: str) -> str:
    return f"give {words} for each record, or say to leave it out on purpose"


def _held_summary(data: Mapping) -> dict:
    """1 Dec 2026: the records the completeness check would still hold back, for the page's first lines, or ``{}``
    when nothing is held: ``then`` follows "then" in the lede and the status line, ``alone`` is the lede's clause when
    nothing else is left, ``noun`` names it as a thing, ``li`` is the status line. The detail and what to answer are in
    "Left for you" (``_decisions_section``): with no later question it says to tell Claude in the chat."""
    held = int(data.get("completeness_held") or 0)
    if not held:
        return {}
    cp = data.get("completeness") or {}
    later = int(cp.get("questions") or 0)
    recs = int(cp.get("held_records", held) or 0)
    what = "what tells records of the same sample apart"
    if later:
        then = noun = f"{_plural(later, 'question')} on {what}"
        alone = f"nothing to answer now, then {then}"
    else:  # review I1: nothing asks it later, so the scientist tells Claude
        then, noun = f"you tell Claude {what}", f"telling Claude {what}"
        alone = f"what is left is to tell Claude {what}"
    before = f", before {_plural(recs, 'record')} {'is' if recs == 1 else 'are'} ready" if recs else ""
    li = (f'<li><span class="mark mark-red"><span class="dot" aria-hidden="true"></span>Then</span> '
          f'{_e(then)}{_e(before)}. <a href="#left">What to answer</a></li>')
    return {"then": then, "alone": alone, "noun": noun, "li": li, "records": recs, "groupings": held - recs,
            "later": later}


def _doubt_note(r: Mapping) -> str:
    """A value's "worth a check" note (feat/answer-doubts: ``row["doubt"]``), shown beside it."""
    d = r.get("doubt")
    if not isinstance(d, Mapping) or not d.get("text"):
        return ""
    return f'<span class="doubt{" open" if d.get("open") else ""}">{_e(d["text"])}</span>'


def _counts(c: Mapping, *, big: bool = False, tag: str = "p") -> str:
    parts = []
    for colour, words in ((B.COLOUR_GREEN, "certain"), (B.COLOUR_YELLOW, "to glance at"), (B.COLOUR_RED, "need you"),
                          (B.COLOUR_GREY, "not stated, optional")):
        parts.append(f'<span class="count"><span class="dot dot-{colour}" aria-hidden="true"></span>'
                     f'{int(c.get(colour) or 0)} {words}</span>')
    return f'<{tag} class="counts{" big" if big else ""}">{"".join(parts)}</{tag}>'


def _list_disclosure(names: Sequence[str], what: str = "measurement", *, listed: str | None = None) -> str:
    if not names and not listed:
        return ""
    n = len(names)
    body = _e(", ".join(names)) if names else _e(listed)
    return (f'<details class="names"><summary>show the {_plural(n, what) if n else "list"}</summary>'
            f"<p>{body}</p></details>")


def _quote_html(q: Mapping) -> str:
    cite = ", ".join(x for x in (q.get("where"), q.get("note")) if x)
    return (f'<blockquote><p>{_e(q.get("quote"))}</p>'
            + (f'<span class="cite">{_e(cite[:1].upper() + cite[1:])}</span>' if cite else "") + "</blockquote>")


#: an evidence table shows this many rows; the rest it holds are one click away
MINI_ROWS = 6


def _mini_table(t: Mapping) -> str:
    head = "<thead><tr>" + "".join(f'<th scope="col">{_e(c)}</th>' for c in t.get("columns") or ()) + "</tr></thead>"
    rows = ["<tr>" + "".join(f"<td>{_e(c)}</td>" for c in r) + "</tr>" for r in t.get("rows") or ()]
    total = max(int(t.get("total") or 0), len(rows))
    table = (f'<div class="tablewrap"><table class="mini">{head}<tbody>{"".join(rows[:MINI_ROWS])}</tbody></table></div>')
    if len(rows) > MINI_ROWS:
        table += (f'<details class="names"><summary>show {len(rows) - MINI_ROWS} more</summary><div class="tablewrap">'
                  f'<table class="mini">{head}<tbody>{"".join(rows[MINI_ROWS:])}</tbody></table></div></details>')
    if total > len(rows):
        table += (f'<p class="muted small">{_plural(total - len(rows), "more row")} not shown here; ask Claude to list '
                  "them.</p>")
    return table


def _decision_html(d: Mapping) -> str:
    ev = []
    for e in d.get("evidence") or ():
        body = (f"<p>{_e(e['text'])}</p>" if e.get("text") else "") + "".join(_quote_html(q) for q in e.get("quotes") or ())
        if e.get("table"):
            body += _mini_table(e["table"])
        ev.append(f'<dt>{_e(e.get("label"))}</dt><dd>{body}</dd>')
    pics = "".join(f'<div class="pics"><p class="small"><b>{_e(p.get("label"))}</b></p>'
                   + _picture_html(p, f"The processed curve of {p.get('label')}") + "</div>" for p in d.get("pictures") or ())
    says = list(d.get("say") or ())
    say = ('<div class="say"><p class="say-h">To answer, say for example</p><p>'
           + " · ".join(f"<q>{_e(s)}</q>" for s in says) + "</p>" if says else
           '<div class="say"><p class="say-h">To answer</p><p>Say it in your own words.</p>')
    if d.get("say_note"):
        say += f'<p class="small muted">{_e(d["say_note"])}</p>'
    say += "</div>"
    notes = ('<ul class="plain notes">' + "".join(f'<li class="doubt open">{_e(n)}</li>' for n in d["notes"]) + "</ul>"
             if d.get("notes") else "")
    return (f'<li class="decision"><div class="dn"><h3>{_e(d.get("title"))}</h3>'
            + (f'<p class="about">{_e(d["about"])}</p>' if d.get("about") else "")
            + (f'<dl class="ev">{"".join(ev)}</dl>' if ev else "") + notes + pics + say
            + _list_disclosure(d.get("measurements") or ()) + "</div></li>")


def _decisions_from_asks(data: Mapping, records: Sequence[Mapping]) -> list[dict]:
    """The decisions from a page's older keys (``needs_first``, ``questions_left``, ``groups_asked``, the waiting
    curves) when it has no ``decisions``: the same items, without the evidence only the questions carry."""
    from . import review_decisions as RD

    fields = RD.field_decisions(data.get("needs_first") or (), records)
    asked = [RD._decision("question", str(q.get("ask")), measurements=q.get("measurements") or ())
             for q in data.get("questions_left") or ()]
    return [*asked, *[d for d in fields if d["kind"] == "field"],
            *RD.grouping_decisions({}, data.get("groups_asked") or (), {}),
            *[d for d in fields if d["kind"] == "unprocessed"],
            *RD.curve_decisions(data.get("curves_waiting") or (), data.get("curves_one_by_one") or (),
                                data.get("remark_decisions"))]


def _decisions_section(data: Mapping, ds: Sequence[Mapping]) -> list[str]:
    """LEFT FOR YOU: the numbered decisions, each answerable from the page (1 Dec 2026)."""
    out = ['<h2 id="left">Left for you</h2>']
    if data.get("questions_unread"):
        out.append("<p><b>The questions could not be read just now</b>, so this list may be missing some. Ask Claude "
                   "to show the open questions.</p>")
    if ds:
        out.append('<p class="muted">Answer in the chat, in your own words or with the words an item gives. Claude '
                   "records each answer, builds the records again and writes this page again.</p>")
        out.append('<ol class="decisions">' + "".join(_decision_html(d) for d in ds) + "</ol>")
    elif data.get("completeness_held"):
        # review M3: never "nothing left" above records still held back
        out.append("<p>Nothing to answer now; some records would still be held back when they are written (below).</p>")
    elif not data.get("questions_unread"):
        n = len((data.get("end_yes") or {}).get("curves") or ())
        out.append("<p>Nothing is left for you to answer." + (
            f" Your one “looks right” at the end approves the {_plural(n, 'processed curve')} (below).</p>" if n else
            "</p>"))
    held = int(data.get("completeness_held") or 0)
    if held:
        cp = data.get("completeness") or {}
        conds = cp.get("conditions") or {}
        recs = int(cp.get("held_records", held) or 0)
        grps = int(cp.get("held_groupings") or 0)
        who = " and ".join(x for x in (
            (_plural(recs, "record") + (" on this page" if grps else "")) if recs else "",
            f"{_plural(grps, 'grouping')} still asked above" if grps else "") if x)
        later = int(cp.get("questions") or 0)
        lis = "".join(f"<li><b>{_e(w[:1].upper() + w[1:])}</b> (in {n}): {_e(_condition_answer(w))}.</li>"
                      for w, n in list(conds.items())[:8])
        out.append(f'<div class="note"><p><b>{"After you answer these, " if ds else ""}{_e(who)} would still be '
                   "held back when the records are written.</b> Each is one of several records of the same sample, and "
                   "nothing in it says yet what tells it apart from the others. "
                   + (f"Claude asks {_plural(later, 'question')} for these next." if later else "Tell Claude in the chat.")
                   + (" What to answer:</p>" f'<ul class="plain">{lis}</ul>' if lis else "</p>") + "</div>")
    return out


def _one_yes_section(data: Mapping) -> list[str]:
    """What the end review's ONE yes approves and confirms (DEC-101), and the values to glance at, each in one line."""
    ey = data.get("end_yes") or {}
    curves, groups = list(ey.get("curves") or ()), list(ey.get("groupings") or ())
    guesses = list(data.get("guesses") or ())
    if not curves and not groups and not guesses:
        return []
    out = ['<h2>Taken in by your one “looks right”</h2><div class="box yes">',
           "<p>When everything above is answered, Claude asks you once whether the records look right. Your yes "
           "confirms what is below; say what to change first if something is wrong.</p>"]
    what = []
    if curves:
        what.append(f"approves {'this processed curve' if len(curves) == 1 else f'these {len(curves)} processed curves'}"
                    " (QC status valid)")
    if groups:
        what.append(f"confirms {'the grouping' if len(groups) == 1 else f'the {len(groups)} groupings'} I chose")
    if what:
        out.append(f"<p>Your one “looks right” {' and '.join(what)}.</p>" + _list_disclosure(
            list(dict.fromkeys(curves + groups)), "record"))
    warned = list(ey.get("warned") or ())
    if warned:
        lis = "".join(f'<li><b>{_e(w["label"])}</b>: {_e("; ".join(w["why"]))}.</li>' for w in warned)
        out.append(f"<p>{'One of these curves was' if len(warned) == 1 else f'{len(warned)} of these curves were'} "
                   "taken with a warning: say which to leave out first, or your yes keeps "
                   f'{"it" if len(warned) == 1 else "them"}.</p><details class="names"><summary>show the '
                   f'{_plural(len(warned), "curve")} with a warning</summary><ul class="plain">{lis}</ul></details>')
    done = list(ey.get("remarks_done") or ())
    if done:
        # 2 Dec 2026 (remark_review): a logbook remark the processing already carried out: not asked again, said here
        lis = "".join(f'<li><b>{_e(x["label"])}</b>: “{_e(r["text"])}” <span class="muted">({_e(r["where"])})</span>; '
                      f'{_e(r["done"])}.</li>' for x in done for r in x["remarks"])
        out.append(f"<p>{'One of these curves has' if len(done) == 1 else f'{len(done)} of these curves have'} a logbook "
                   "remark that the processing already carried out, so it is not asked again:</p>"
                   f'<ul class="plain">{lis}</ul>')
    if guesses:
        out.append('<ul class="plain glance">' + "".join(
            f'<li>{_marker(B.COLOUR_YELLOW, g["label"])} <span><b>{_e(g["field"])}</b>: {_e(g["value"])} '
            f'<span class="muted">({_plural(g["records"], "record")})</span></span>{_source(g["source"])}</li>'
            for g in guesses[:60]) + "</ul>")
        if len(guesses) > 60:
            out.append(f'<p class="muted">…and {len(guesses) - 60} more, each in its record.</p>')
    out.append("</div>")
    return out


def _optional_section(data: Mapping) -> list[str]:
    """Loop 3 of the 2 Dec 2026 audit: the optional fields no record needs and no file states (``review.optional_additions``),
    in ONE box: add if you know. Not numbered with "Left for you", never a question, nothing waits on it."""
    oa = data.get("optional_additions") or {}
    items = list(oa.get("items") or ())
    if not items:
        return []
    lis = "".join(
        f'<li>{_marker(B.COLOUR_GREY, "optional")} <span><b>{_e(it["field"])}</b> '
        f'<span class="muted">({_plural(int(it.get("records") or 0), "record")})</span>'
        + ("" if it.get("question_ids") else f' <span class="muted">— {_e(it.get("how") or "")}</span>')
        + "</span></li>" for it in items)
    return ['<h2 id="optional">Add if you know (optional)</h2><div class="box">',
            "<p>No file states these and no record needs them: the records are written without them, and nothing "
            "waits on them. If you know any of them, say it once in the chat and Claude records it for the "
            "records it fits.</p>", f'<ul class="plain glance">{lis}</ul></div>']


def _value_cell(values: Sequence[Mapping], total: int) -> tuple[str, str]:
    """``(values, sources)`` HTML for one grouped field: the values under their label (colour and words), each with
    its record count; the source of each label's values, and every value's own source behind "where each came from"."""
    by_label: dict[tuple, list[Mapping]] = {}
    for v in values:
        by_label.setdefault((v["colour"], v["label"]), []).append(v)
    cells, srcs, each = [], [], []
    for (colour, label), vs in by_label.items():
        chips = "".join(f'<span class="val">{_e(v["value"])} <span class="n">{v["records"]}</span></span>' for v in vs)
        cells.append(f'<div class="vgroup">{_marker(colour, label)}<span class="vals">{chips}</span></div>')
        srcs.append(_source(vs[0]["source"]))
        for v in vs:
            each.append(f"<li><b>{_e(v['value'])}</b>: {_source(v['source'])}"
                        + (f' <span class="muted">(and {_plural(v["sources"] - 1, "other source")})</span>'
                           if v["sources"] > 1 else "") + "</li>")
    doubts = "".join(f'<span class="doubt open">{_e(t)}</span>' for v in values for t in v.get("doubts") or ())
    doubts += "".join(f'<span class="doubt">{_e(t)}</span>' for v in values for t in v.get("confirmed") or ())
    more = (f'<span class="muted small">and {_plural(total - len(values), "more value")}, each in its record</span>'
            if total > len(values) else "")
    src = "".join(f'<div class="src1">{s}</div>' for s in dict.fromkeys(srcs))
    distinct = {json.dumps(v["source"], sort_keys=True) for v in values}
    if len(distinct) > 1 or any(v["sources"] > 1 for v in values):
        src += f'<details class="why"><summary>where each came from</summary><ul class="plain">{"".join(each)}</ul></details>'
    return "".join(cells) + more + doubts, src


def _filled_section(filled: Mapping, n_records: int) -> list[str]:
    """WHAT THE RECORDS SAY: one line per field across all the records."""
    out = ["<h2>What the records say</h2>",
           f'<p class="muted">Every value of the {_plural(n_records, "record")}, grouped: each line is one field, with '
           "how many records carry each value and where it came from.</p>"]
    for title, key, col in (("The same on every record that has it", "same", "Value (records)"),
                            ("Different between records", "differ", "Values (records)")):
        lines = filled.get(key) or ()
        if not lines:
            continue
        rows = []
        for x in lines:
            cell, src = _value_cell(x["values"], x["total_values"])
            if x.get("missing"):
                cell += (f'<span class="muted small">not on {_plural(len(x["missing"]), "record")}: '
                         f'{_e(", ".join(x["missing"]))}</span>')
            rows.append(f'<tr><th scope="row">{_e(x["field"])}</th><td class="v">{cell}</td><td class="s">{src}</td></tr>')
        out.append(f'<h3 class="sub">{title}</h3><table class="fill"><thead><tr><th scope="col">Field</th>'
                   f'<th scope="col">{col}</th><th scope="col">Where it came from</th></tr></thead><tbody>'
                   + "".join(rows) + "</tbody></table>")
    opt = filled.get("optional") or ()
    if opt:
        out.append(f'<details class="names optional"><summary>{_plural(len(opt), "field")} no file states, and the '
                   'record does not need</summary><p>' + _e("; ".join(f"{o['field']} ({_plural(o['records'], 'record')})"
                                                                     for o in opt)) + "</p></details>")
    return out


def _curve_line(rec: Mapping) -> str:
    c = rec.get("curve")
    if c:
        kept = c["scans"]["kept"]
        dropped = len(c["scans"]["dropped"])
        return (_marker(c["colour"], c["label"]) + f' {_plural(kept, "scan")} kept'
                + (f", {dropped} left out" if dropped else "") + (" · a warning" if c.get("warnings") else ""))
    if rec.get("curve_waits"):
        return _marker(B.COLOUR_RED, "needs") + " a warning, waits for you"
    if any(n.get("path") == "measurement.series" for n in rec.get("needs") or ()):
        return _marker(B.COLOUR_RED, "needs") + " no curve yet"
    return '<span class="muted">no curve</span>'


def _record_detail(rec: Mapping) -> str:
    """What is the record's own: its values not on every record, what it still needs, its curve (1 Dec 2026)."""
    body = []
    needs = sorted(rec.get("needs") or (), key=lambda r: r["field"])
    if needs:
        # what it still needs: one row each, with what to say
        body.append('<table class="fields rec"><colgroup><col class="c1"><col class="c2"><col class="c3"><col></colgroup>'
                    '<thead class="sr"><tr><th scope="col">Colour</th><th scope="col">Field</th><th scope="col">Value</th>'
                    '<th scope="col">Where it came from</th></tr></thead><tbody>' + "".join(_row(r) for r in needs)
                    + "</tbody></table>")
    own = rec.get("own_rows") if rec.get("own_rows") is not None else rec.get("rows")
    notes = [d for d in rec.get("doubts") or () if isinstance(d, Mapping) and d.get("text")]
    if notes:
        # Task 7 (DEC-109): an answer worth a check with no value row of its own (an absorber's, a filter label's)
        body.append('<ul class="plain doubts">' + "".join(
            f'<li class="doubt{" open" if d.get("open") else ""}">{_e(d["text"])}</li>' for d in notes) + "</ul>")
    if own:
        body.append(_own_values(own))
    elif not needs and not notes:
        body.append('<p class="muted">Nothing of its own beyond the values every record shares.</p>')
    g = rec.get("grouping")
    if g:
        body.append(f'<p class="small">{_marker(g["colour"], g["label"])} <span class="of">{_e(g["field"])}</span> '
                    f'{_e(g["value"])}</p>{_source(g["source"])}')
    c = rec.get("curve")
    if c:
        drops = "".join(f'<li>{_e(d["scan"])} left out by {_e(d["by"])}'
                        + (f': {_e("; ".join(d["reasons"]))}' if d["reasons"] else "") + "</li>"
                        for d in c["scans"]["dropped"])
        body.append('<section class="curve">'
                    f'<p>{_marker(c["colour"], c["label"])} {_e(str(c["source"])[:1].upper() + str(c["source"])[1:])}. '
                    f'<span class="muted">{_e(c["statement"])}</span></p>'
                    + (f'<p class="quick-merge small">{_e(c["quick_merge"])}</p>' if c.get("quick_merge") else "")
                    + ('<ul class="plain warnings">' + "".join(f"<li><b>Warning:</b> {_e(w)}.</li>"
                                                              for w in c.get("warnings") or ()) + "</ul>"
                       if c.get("warnings") else "")
                    + _picture_html(c, "The processed curve: each scan, the merged curve and the normalised result")
                    + _measured_list(c.get("measured") or ())
                    + (f'<p class="small">{_plural(len(c["scans"]["dropped"]), "scan")} left out:</p><ul class="small">{drops}</ul>'
                       if drops else "") + "</section>")
    elif rec.get("curve_waits"):
        body.append('<section class="curve"><p>' + _marker(B.COLOUR_RED, "needs") + " It has a warning, so I did not "
                    "put it in: " + _e("; ".join(rec["curve_waits"])) + ".</p>"
                    + (_picture_html(rec["waiting_picture"], "The processed curve that has a warning")
                       if rec.get("waiting_picture") else "") + "</section>")
    return "".join(body)


def _measured_list(rows: Sequence[Mapping]) -> str:
    """The numbers measured from a record's curve, one line each (how each is made is said once, under "More")."""
    if not rows:
        return ""
    lis = "".join(f'<li><span class="of">{_e(r["what"])}</span> {_e(r["value"])}'
                  + (f' <span class="muted">{_e(r["uncertainty"])}</span>' if r.get("uncertainty") not in (None, "", "—") else "")
                  + (f' <span class="muted">relative to {_e(r["relative_to"])}</span>' if r.get("relative_to") else "")
                  + "</li>" for r in rows)
    return f'<p class="small"><b>Measured from this curve</b></p><ul class="plain meas small">{lis}</ul>'


def _own_values(rows: Sequence[Mapping]) -> str:
    """A record's own values, one line per colour and source: "field: value; field: value", then where they came from
    (one record's answers are one line, not one row each)."""
    groups: dict[tuple, list[Mapping]] = {}
    for r in sorted(rows, key=lambda r: (_COLOUR_ORDER.get(r["colour"], 9), r["field"])):
        src = r.get("source") or {}
        groups.setdefault((r["colour"], r["label"], src.get("where"), src.get("quote"), src.get("text")), []).append(r)
    lis = []
    for (colour, label, *_), rs in groups.items():
        vals = "; ".join(f'<span class="ov"><span class="of">{_e(r["field"])}</span> {_e(r["value"])}</span>'
                         + _doubt_note(r) for r in rs)
        lis.append(f'<li class="c-{_e(colour)}">{_marker(colour, label)}<span class="ovs">{vals}</span>'
                   f'<span class="osrc">{_source(rs[0].get("source") or {})}</span></li>')
    return f'<ul class="plain own">{"".join(lis)}</ul>'


def _record(rec: Mapping) -> str:
    """One record: a one-line summary, its own values on a click."""
    t = rec["title"]
    head = _e(t["sample"] or t.get("files_say") or "sample not stated")
    by_files = (' <span class="muted by-files">(as the file names write it)</span>'
                if not t["sample"] and t.get("files_say") else "")
    cond = " · ".join(_e(c) for c in t["conditions"]) or "conditions not stated"
    if t.get("files_conditions"):
        cond += f' <span class="muted">· file names: {" · ".join(_e(c) for c in t["files_conditions"])}</span>'
    needs = len(rec.get("needs") or ())
    from . import review_decisions as RD

    doubted = any(d.get("open") for d in RD._doubt_notes(rec))
    summary = (f'<summary><span class="rt">{head}{by_files}</span><span class="rc">{cond}</span>'
               f'<span class="rm">{_plural(rec["measurements"], "measurement")} · {_e(t["label"])}</span>'
               f'<span class="rn">{_curve_line(rec)}'
               + (f' <span class="need">{_plural(needs, "value")} needed</span>' if needs else "")
               + (' <span class="muted">an answer worth a check</span>' if doubted else "") + "</span></summary>")
    return f'<details class="record">{summary}<div class="rb">{_record_detail(rec)}</div></details>'


def _more_section(data: Mapping, methods: Sequence[Mapping]) -> list[str]:
    out = []
    checks = data.get("data_checks")
    if checks and (checks.get("items") or checks.get("skipped") or checks.get("unread")):
        n = len([i for i in checks.get("items") or () if isinstance(i, Mapping)])
        out.append(f'<details class="more"><summary>What the measured data shows ({_plural(n, "check")}): evidence, '
                   'nothing held back</summary>' + "".join(_checks_section(checks)) + "</details>")
    nr = data.get("not_records") or []
    if nr:
        lis = "".join(f'<li><b>{_e(x["label"])}</b>: {_e(x["why"])}</li>' for x in nr[:200])
        out.append(f'<details class="more not-records"><summary>Not records (standards and alignment): '
                   f'{_plural(len(nr), "group")}, nothing to answer</summary><p class="muted">These measurements never '
                   'become a record of their own; they stay in the bundle as evidence (a standard can still give a '
                   f'record its edge shift).</p><ul class="plain">{lis}</ul></details>')
    if methods:
        lis = "".join(f'<li><b>{_e(m["what"])}</b> <span class="muted">({_plural(m["records"], "record")}; quoted from '
                      f'{_e(m["from"])})</span><p>{_e(m["how"])}</p></li>' for m in methods)
        out.append('<details class="more methods"><summary>How each measured number is made (said once for all the '
                   f'curves)</summary><ul class="plain">{lis}</ul></details>')
    if data.get("counter_deduction"):
        out.append('<details class="more"><summary>Worked out from the file names</summary><p>'
                   f'{_marker(B.COLOUR_YELLOW, "worked")} {_e(data["counter_deduction"])}</p></details>')
    if data.get("answers_not_in_records"):
        out.append('<details class="more"><summary>Your answers not in a record</summary><ul class="plain">'
                   + "".join(f"<li>{_e(x)}</li>" for x in data["answers_not_in_records"][:40]) + "</ul></details>")
    return (["<h2>More, for a look</h2>", *out] if out else [])


def _legend() -> str:
    lis = "".join("<li><span>" + " ".join(_marker(colour, k) for k in keys) + f'</span><span class="muted">{_e(words)}</span></li>'
                  for colour, keys, words in LEGEND)
    return ('<details class="legend-box"><summary>How to read this page</summary>'
            f'<ul class="legend">{lis}</ul></details>')


def _next_box(example: str, *, held: bool = False) -> str:
    """What happens next, and how to change something (``held``: records the completeness check still holds back)."""
    return ('<section class="box how"><h2>What happens next</h2><ol class="steps">'
            "<li>Answer the items under “Left for you” in the chat. Claude records each answer and builds the "
            "records again; then open this page again.</li>"
            + ("<li>Then tell Claude what tells records of the same sample apart, as “Left for you” says. Those "
               "records are held back until you do; “looks right” does not stand in for it.</li>" if held else "") +
            "<li>For everything else, say “looks right”. A yellow value you leave as it is goes in as it is.</li>"
            "<li>Before anything is sent, Claude runs a final check and asks you once about every yellow value still "
            "left.</li><li>You upload the records yourself, through the ISAAC portal.</li></ol>"
            '<div class="how-change"><h3>How to change something</h3><p>Tell Claude in the chat, in your own words, '
            f"for example: <i>the form of sample {_e(example)} is powder</i>, or <i>the curve of the second "
            "measurement looks wrong</i>.</p></div></section>")


def render_page(data: Mapping) -> str:
    """The page, as one self-contained HTML document (module docstring; the concise layout of 1 Dec 2026)."""
    from . import review_summary as RS

    records = list(data.get("records") or ())
    # the grouped lines are made from the records as they are now, so a note added to a row anywhere is on its line
    filled = RS.filled_fields(records)
    same = RS.same_keys(filled)
    for rec in records:  # always from the rows as they are now (review M1: a note added after page_data)
        rec["own_rows"] = RS.own_rows(rec, same)
    methods = data.get("methods") if data.get("methods") is not None else RS.methods_once(records)
    ds = list(data["decisions"] if data.get("decisions") is not None else _decisions_from_asks(data, records))
    if not any(d.get("kind") == "doubts" for d in ds):
        from . import review_decisions as RD

        if (late := RD.doubt_decision(records)) is not None:  # review M1: notes added after page_data
            ds.append(late)
    unread = bool(data.get("questions_unread"))
    runs = int(data.get("runs") or 0)
    n_rec = len(records)
    yellow = sum(1 for k in ("same", "differ") for x in filled.get(k) or () for v in x["values"]
                 if v["colour"] == B.COLOUR_YELLOW)
    from_runs = f" from {_plural(runs, 'run')}" if runs else ""
    hs = _held_summary(data)
    left = (f"{_plural(len(ds), 'thing')} {'is' if len(ds) == 1 else 'are'} left for you" if ds else
            "nothing is left for you to answer")
    if hs:  # 1 Dec 2026: never "everything else is filled" above records still held back for a condition
        left = f"{left}, then {hs['then']}" if ds else hs["alone"]
    if unread:  # review I1: never "nothing left" when the questions could not be read
        left = ((f"at least {left}" if ds else "what is left for you is not known yet"
                 + (f", beyond {hs['noun']}" if hs else ""))
                + " (the questions could not be read just now, so there may be more)")
    parts = [f'<h1>Review: {_e(data.get("beamtime"))}</h1>',
             f'<p class="lede">{_plural(n_rec, "record")}{from_runs}: {left}. Everything else is filled, and each '
             "value says where it came from.</p>",
             '<ul class="status">'
             f'<li><span class="mark mark-red"><span class="dot" aria-hidden="true"></span>To answer</span> '
             f'{"at least " if unread else ""}{_plural(len(ds), "item")}, listed first</li>' + hs.get("li", "") +
             f'<li><span class="mark mark-yellow"><span class="dot" aria-hidden="true"></span>To glance at</span> '
             f'{_plural(yellow, "value")}, taken in by your one “looks right”</li>'
             f'<li>{_plural(len(filled.get("same") or ()) + len(filled.get("differ") or ()), "field")} filled</li></ul>',
             '<p class="local">This page is a file on your computer. Nothing on it is sent anywhere; you answer in the '
             "Claude chat.</p>", _legend()]
    if data.get("older_format"):
        parts.append(f'<p class="note"><b>This beamtime was saved by an older version of the skill ({_e(data.get("format"))}).</b> '
                     "Ask Claude to build the records again: it brings the beamtime up to date, takes the groupings and "
                     "curves that need nothing from you, and writes this page again.</p>")
    if not data.get("built"):
        parts.append("<p><b>No record is built yet.</b> The records below are what would be built now.</p>"
                     if records else "<p><b>No record is built yet</b>, so there is nothing to review here.</p>")
    elif data.get("stale"):
        parts.append("<p><b>Your answers changed the records since they were last built.</b> Ask Claude to build them "
                     "again; this page already shows them as they would be.</p>")
    parts += _decisions_section(data, ds)
    parts += _one_yes_section(data)
    parts += _optional_section(data)
    if records:
        parts += _filled_section(filled, n_rec)
        parts.append(f"<h2>The {_plural(n_rec, 'record')}</h2>")
        parts.append('<p class="muted">One line each. Click one to see what is only its own (values not on every '
                     "record, what it still needs, its curve); the values above are not repeated.</p>")
        parts += [_record(rec) for rec in records]
    parts += _more_section(data, methods)
    example = next((r["title"]["sample"] for r in records if r["title"].get("sample")), None) or next(
        (str(r["title"]["files_say"]).split(",")[0] for r in records if r["title"].get("files_say")), None) or "X"
    parts.append(_next_box(example, held=bool(hs)))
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
            "needs_you": len(data["decisions"]), "questions_unread": bool(data.get("questions_unread")),
            # 1 Dec 2026: the records still held back for a distinguishing condition, and the questions asked next
            **{f"held_back_{k}": (_held_summary(data) or {}).get(k, 0) for k in ("records", "groupings")},
            "held_back_questions": (_held_summary(data) or {}).get("later", 0),
            "statement": (f"The review page is written: {target}. Open it for the scientist (on a Mac: open "
                          f"{json.dumps(str(target))})." + _held_statement(data))}


def _held_statement(data: Mapping) -> str:
    """1 Dec 2026: the write's statement names the records still held back, so a chat summary does not stop at the
    items "Left for you" lists first."""
    hs = _held_summary(data)
    if not hs:
        return ""
    asked = (f"Claude asks {_plural(hs['later'], 'question')} on it next" if hs["later"] else
             "the scientist tells Claude in the chat")
    who = " and ".join(x for x in ((_plural(hs["records"], "record") if hs["records"] else ""),
                                    (_plural(hs["groupings"], "grouping") if hs["groupings"] else "")) if x)
    one = hs["records"] + hs["groupings"] == 1
    return (f" {who} {'is' if one else 'are'} still held back until it is known what tells records of the same "
            f"sample apart; {asked}.")


def visible_text(page: str) -> str:
    """The text a reader sees (tags, the style block and data URIs stripped): what a test checks for ids."""
    body = re.sub(r"<style>.*?</style>", " ", page, flags=re.S)
    body = re.sub(r"<[^>]+>", " ", body)
    return html.unescape(body)


def iter_urls(page: str) -> Iterable[str]:
    stripped = re.sub(r"data:[a-z/+.-]+;base64,[A-Za-z0-9+/=]+", "", page)
    return re.findall(r"""(?:https?:)?//[^\s"'<>)]+""", stripped)
