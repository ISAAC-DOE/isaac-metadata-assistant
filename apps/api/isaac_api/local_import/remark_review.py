"""THE LOGBOOK REMARKS AT THE END REVIEW (2 Dec 2026). A derived listing: nothing here is stored in the bundle.

The owner's rule: a logbook remark that something went wrong keeps its records and is quoted
(``isaac.group.logbook_remark_kept.v1``). On a real beamtime the end review then held 15 remarked curves out of the
scientist's one yes, each approved one by one. Two kinds:

* **A remark the processing already carried out** (:func:`remark_done`): "Discard the first scan - potential wasn't
  applied", and the scan rule dropped scan 1 for that very note. Asking again is a wasted question: the curve goes into
  the one yes like any taken curve (yellow), with the remark and "done: scan 1 left out" beside it.
* **Every other remark** (:func:`decisions`): ONE decision per remark over every record it is on ("10 records of ZZ9
  carry the logbook remarks 'bad' and 'did not work!': keep them or leave them out?"), answered with ONE command each
  way. Keep approves their curves with the QC status in the scientist's words; leave out rejects their record groups.

HOW "CARRIED OUT" IS DECIDED, from stored data only, never by matching free text loosely. Every one must hold:

1. the remark says to discard and names scans (``common_sense.logbook_remarks`` ``scans``), never the whole file;
2. a scan note of the reading pass (``bundle["scan_notes"]``, action exclude / start_from / keep_only) cites the SAME
   file (its source) and the SAME line as the remark's logbook row, names one of its runs, and its quote and the
   remark are the same words (one holds the other); and EVERY clause of the remark that says something went wrong or
   says to discard names scans (:func:`only_scan_instructions`), whatever the quote covers;
3. every run of the remark in this curve's group has such a note, and the curve's own logbook block
   (``logbook_notes``, isaac.xas.v1) lists that note as applied, with the scans it drops;
4. each of those scans is DROPPED in the curve's scan decisions (``isaac.xas.scan_decision.v1`` rows), with the
   logbook reason of that note (its action, its quote). A scan the scientist kept is not done.

Anything else (no note, another line, a flag, a scan kept, a remark that says more than the scans) stays a decision:
when in doubt, it is asked.
"""

from __future__ import annotations

import hashlib
from pathlib import PurePosixPath
import re
from typing import Any, Iterable, Mapping, Sequence

#: the scan-note actions that leave scans out (``scan_notes.ACTIONS`` without ``flag``)
SCAN_ACTIONS = ("exclude", "start_from", "keep_only")
#: ``processing.engine_xas.LOGBOOK_KEY`` / ``DECISIONS_KEY`` (not imported: processing is an optional extra)
LOGBOOK_BLOCK = "logbook_notes"
DECISIONS_KEY = "scan_decisions"
#: where the skill writes a decision's targets file (SKILL.md rule 1: lists it writes go in ``<bundle>-notes/``)
NOTES_DIR = "<bundle_dir>-notes"
QC_STATUS_SLOT = "<valid|compromised|failed>"
WORDS_SLOT = "<the scientist's words>"
NAME_SLOT = "<your name>"
#: ``bundle review`` fills it with the bundle_version it listed (``decide --expected-version``): a targets file written
#: from an older listing is refused, never applied silently
VERSION_SLOT = "<bundle_version>"
#: what the review and the page say of a remarked curve the one yes does not approve
DECIDED_WITH_REMARK = ("not approved by your one yes: it is decided with its logbook remark (one decision per remark: "
                       "keep the records, their curves approved with the QC status in your words, or leave them out)")


def _norm(text: Any) -> str:
    from .reading_check import normalise

    return normalise(str(text or "")).casefold()


def remark_key(text: Any) -> str:
    """The same remark, whatever its whitespace or case ("BAD " and "bad")."""
    return _norm(text)


def _line(locator: Any) -> tuple[int, int] | None:
    from .reading_check import line_locator

    return line_locator(str(locator or ""))


def short_where(bundle: Mapping, remark: Mapping) -> str:
    """``"<file>, line N"`` of a remark's logbook row (its file name, never a source id), else its stored ``where``."""
    note = _dq_note(bundle, remark.get("note_id"))
    if note is not None:
        path = next((s.get("relative_path") for s in bundle.get("sources") or ()
                     if s.get("source_id") == note.get("source_id")), None)
        span = _line(note.get("locator"))
        if path and span:
            return f"{PurePosixPath(str(path)).name}, line {span[0]}"
    return str(remark.get("where") or "the logbook")


def _dq_note(bundle: Mapping, note_id: Any) -> Mapping | None:
    if not note_id:
        return None
    return next((n for n in bundle.get("data_quality_notes") or ()
                 if isinstance(n, Mapping) and n.get("note_id") == note_id), None)


def record_remarks(bundle: Mapping, comp: Mapping, remarks: Sequence[Mapping] | None = None) -> list[dict]:
    """A built record's remarks (its composition's ``logbook_remarks``), each with the bundle's own identity
    (``note_id``, ``run_ids``, ``scans``) when it is found (by its text and place)."""
    from . import common_sense as CS

    every = CS.logbook_remarks(bundle) if remarks is None else remarks
    by = {(r.get("text"), r.get("where")): r for r in every}
    out = []
    for x in comp.get("logbook_remarks") or ():
        if not isinstance(x, Mapping) or not x.get("text"):
            continue
        full = by.get((x.get("text"), x.get("where")))
        out.append({**dict(full), "text": str(x["text"])} if full else
                   {"text": str(x["text"]), "where": x.get("where"), "run_ids": []})
    return out


def remark_span(note: Mapping | None, text: Any) -> tuple[int, int] | None:
    """The lines a remark's logbook row covers: its locator's line(s), and, for a cell whose text runs over several
    lines (loop 3 of the 2 Dec 2026 audit: "After 1500mV CV" on line 1236, "Take 3 scans per spot ..., probably need to
    discard first 2 scans or so." on line 1237, located at the row's first line), one more line per line break in the
    remark's own text. Never wider: a scan note on any other line is another line's reading."""
    span = _line((note or {}).get("locator"))
    if span is None:
        return None
    extra = str(text or "").strip().count("\n")
    return span[0], max(span[1], span[0] + extra)


def linked_scan_notes(bundle: Mapping, remark: Mapping) -> list[Mapping]:
    """The scan notes that are the reading pass's reading of THIS remark: same file and line, one of its runs, the same
    words (:mod:`module docstring <.remark_review>` 2)."""
    note = _dq_note(bundle, remark.get("note_id"))
    span = remark_span(note, remark.get("text"))
    text = _norm(remark.get("text"))
    if note is None or span is None or not text:
        return []
    path = next((s.get("relative_path") for s in bundle.get("sources") or ()
                 if s.get("source_id") == note.get("source_id")), None)
    runs = set(remark.get("run_ids") or ())
    out = []
    for n in bundle.get("scan_notes") or ():
        if not isinstance(n, Mapping) or n.get("action") not in SCAN_ACTIONS or not runs & set(n.get("run_ids") or ()):
            continue
        same_file = (n.get("source_id") == note.get("source_id") if n.get("source_id") and note.get("source_id")
                     else bool(path) and n.get("source_path") == path)
        nspan = _line(n.get("locator"))
        if not same_file or nspan is None or nspan[1] < span[0] or nspan[0] > span[1]:
            continue
        quote = _norm(n.get("quote"))
        if quote and (text in quote or quote in text):
            out.append(n)
    return out


def only_scan_instructions(text: Any) -> bool:
    """Whether EVERY clause of a remark that says something went wrong or says to discard also names scans
    (``common_sense``'s clause boundaries): "Discard the first scan - potential wasn't applied" and "After 1500mV CV
    Take 3 scans per spot to account for CV time, probably need to discard first 2 scans or so." do (a clause that
    only describes procedure never blocks); "Discard the first scan, then the cell leaked badly" does not, whatever a
    scan note quotes of it."""
    from . import common_sense as CS

    for clause in CS._CLAUSE_BREAK.split(str(text or "")):
        if (CS.says_went_wrong(clause) or CS.says_discard(clause)) and not CS.names_scans(clause):
            return False
    return True


def scan_words(nums: Sequence[int]) -> str:
    """``"scan 1"``, ``"scans 1 and 2"``, ``"scans 1, 2 and 3"``."""
    nums = sorted(nums)
    listed = (", ".join(map(str, nums[:-1])) + f" and {nums[-1]}") if len(nums) > 1 else str(nums[0])
    return f"scan{'s' if len(nums) > 1 else ''} {listed}"


def done_words(scans_by_run: Mapping[str, Sequence[int]]) -> str:
    """``"done: scan 1 left out"``, ``"done: scans 1 and 2 left out"``; per file when its files differ."""
    scans = scan_words

    sets = {tuple(sorted(v)) for v in scans_by_run.values()}
    if len(sets) == 1:
        nums = next(iter(sets))
        each = f" of each of its {len(scans_by_run)} files" if len(scans_by_run) > 1 else ""
        return f"done: {scans(nums)} left out{each}"
    return "done: " + "; ".join(f"{scans(v)} of {k} left out" for k, v in sorted(scans_by_run.items()))


def remark_done(bundle: Mapping, remark: Mapping, result: Mapping) -> dict | None:
    """``{"scans": {run stem: [scan numbers]}, "done": words}`` when the curve ``result`` already carried out every
    instruction ``remark`` gives (the module docstring's four conditions), else ``None``."""
    from . import approved_curve as AC

    if not remark.get("scans") or remark.get("discard") or not only_scan_instructions(remark.get("text")):
        return None
    block = result.get(LOGBOOK_BLOCK)
    table = result.get(DECISIONS_KEY)
    if not isinstance(block, Mapping) or not isinstance(table, Mapping):
        return None
    try:
        group_runs = set(AC.processed_run_ids(bundle, result))
    except Exception:  # noqa: BLE001 - a result whose group cannot be read is asked
        return None
    runs = [rid for rid in remark.get("run_ids") or () if rid in group_runs]
    notes = linked_scan_notes(bundle, remark)
    if not runs or not notes:
        return None
    stems = {r.get("run_id"): r.get("stem") for r in bundle.get("runs") or ()}
    entries = [e for e in block.get("notes") or () if isinstance(e, Mapping)]
    rows = [r for r in table.get("rows") or () if isinstance(r, Mapping)]
    out: dict[str, set] = {}
    for rid in runs:
        mine = [n for n in notes if rid in (n.get("run_ids") or ())]
        stem = stems.get(rid)
        if not mine or not stem:
            return None
        for n in mine:
            e = next((e for e in entries if e.get("scan_note_id") == n.get("scan_note_id") and e.get("run") == stem), None)
            if e is None or not e.get("applied") or not e.get("drops"):
                return None
            for num in e["drops"]:
                row = next((r for r in rows if r.get("run") == stem and r.get("scan") == num), None)
                if row is None or row.get("decision") != "drop":
                    return None
                if not any(isinstance(x, Mapping) and x.get("source") == "logbook"
                           and x.get("code") == f"logbook_{n.get('action')}" and _norm(x.get("quote")) == _norm(n.get("quote"))
                           for x in row.get("reasons") or ()):
                    return None
                out.setdefault(stem, set()).add(num)
    if not out:
        return None
    scans = {k: sorted(v) for k, v in out.items()}
    return {"scans": scans, "done": done_words(scans),
            "scan_note_ids": sorted({str(n.get("scan_note_id")) for n in notes if n.get("scan_note_id")})}


#: review of loop 3: the scans a remark's own words name. "the first scan" -> {1}, "first 2 scans" / "first two scans"
#: -> {1, 2}, "scans 1 and 2" / "scans 1-3" -> those; ``None`` when the words name no scans, or several sets
_NUMBER_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6}
_FIRST_N = re.compile(r"(?i)\bfirst\s+(?:(?P<n>\d+|one|two|three|four|five|six)\s+)?scans?\b")
_SCAN_LIST = re.compile(r"(?i)\bscans?\s+(?P<a>\d+)(?:\s*(?:-|–|to)\s*(?P<b>\d+)|(?P<more>(?:\s*(?:,|and|&)\s*\d+)+))?")


def stated_scans(text: Any) -> frozenset[int] | None:
    """The scan numbers a remark's words name (:data:`_FIRST_N`, :data:`_SCAN_LIST`), else ``None``."""
    sets: set[frozenset[int]] = set()
    t = str(text or "")
    for m in _FIRST_N.finditer(t):
        raw = (m.group("n") or "1").casefold()
        n = _NUMBER_WORDS.get(raw) or (int(raw) if raw.isdigit() else None)
        if n:
            sets.add(frozenset(range(1, n + 1)))
    for m in _SCAN_LIST.finditer(t):
        a = int(m.group("a"))
        if m.group("b"):
            sets.add(frozenset(range(a, int(m.group("b")) + 1)))
        else:
            sets.add(frozenset({a, *map(int, re.findall(r"\d+", m.group("more") or ""))}))
    return next(iter(sets)) if len(sets) == 1 else None


def split_remarks(bundle: Mapping, comp: Mapping, result: Mapping | None,
                  remarks: Sequence[Mapping] | None = None) -> tuple[list[dict], list[dict]]:
    """``(open, done)`` of a taken curve's record remarks: ``done`` ``[{"text", "where", "done", "scans"}]`` the ones
    the processing carried out (:func:`remark_done`), ``open`` (full remarks) the ones the scientist decides."""
    open_, done = [], []
    for r in record_remarks(bundle, comp, remarks):
        d = remark_done(bundle, r, result) if result is not None else None
        if d is None:
            open_.append(r)
        else:
            done.append({"text": r["text"], "where": short_where(bundle, r), "done": d["done"], "scans": d["scans"],
                         "scan_note_ids": d["scan_note_ids"]})
    return open_, done


def warning_is_done_remark(result: Mapping, done: Sequence[Mapping]) -> bool:
    """Loop 3 of the 2 Dec 2026 audit: whether a taken curve's ONLY warning is the inferred logbook note its own done
    remark is the reading of ("probably need to discard first 2 scans or so", carried out: scans 1 and 2 dropped). Then
    the warning and the remark are ONE fact, already stated in the one yes beside the curve ("done: scans 1 and 2 left
    out"): not a warning to ask about as well. Holds only when the QC verdict is pass or warn, every QC reason is
    :data:`common_sense.INFERRED_NOTE_FLAG`, no review flag but the standing one, and EVERY applied inferred note that dropped scans
    is the scan note of a done remark (:func:`remark_done` ``scan_note_ids``); anything else stays a warning."""
    from . import bundle as B
    from . import common_sense as CS

    if not done:
        return False
    qc = result.get("qc") or {}
    reasons = set(qc.get("reasons") or ())
    flags = set(result.get("review_flags") or ()) - B.STANDING_REVIEW_FLAGS
    if qc.get("verdict") not in ("pass", "warn") or reasons != {CS.INFERRED_NOTE_FLAG} or flags:
        return False
    block = result.get(LOGBOOK_BLOCK)
    if not isinstance(block, Mapping):
        return False
    inferred = [e for e in block.get("notes") or () if isinstance(e, Mapping) and e.get("applied")
                and e.get("strength") == "inferred" and e.get("drops")]
    carried = {i for d in done for i in d.get("scan_note_ids") or ()}
    # review of loop 3: the inferred reading is the remark's only when the remark's own words name exactly the scans
    # that were dropped ("first 2 scans": scans 1 and 2); a remark naming other scans, or none, leaves the warning
    for d in done:
        said = stated_scans(d.get("text"))
        if said is None or any(set(v) != said for v in (d.get("scans") or {}).values()):
            return False
    return bool(inferred) and all(str(e.get("scan_note_id")) in carried for e in inferred)


def record_sample(bundle: Mapping, gid: str, draft: Mapping) -> str | None:
    """The record's sample as the page names it (its sample, else what its files write); ``None`` when unknown."""
    fields = draft.get("fields") or {}

    def value(path: str) -> Any:
        env = fields.get(path)
        return env.get("value") if isinstance(env, Mapping) else None

    sample = value("sample.material.name") or value("sample.sample_id")
    if sample is not None:
        return str(sample)
    try:
        from . import data_checks as DC

        g = next((x for x in bundle.get("record_groups") or () if x.get("group_id") == gid), None)
        cands = {c.get("candidate_id"): c for c in bundle.get("candidates") or () if isinstance(c, Mapping)}
        said = DC.sample_said(g, cands) if g is not None else None
    except Exception:  # noqa: BLE001 - no sample named: the decision names its records instead
        said = None
    return str(said) if said else None


def _plural(n: int, one: str, many: str | None = None) -> str:
    return f"{n} {one if n == 1 else (many or one + 's')}"


def on_records(r: Mapping, n: int) -> str:
    """``" on ZZ1_05 and ZZ1_06"`` when a remark is on only some of a decision's ``n`` records, else ``""``."""
    names = list(r.get("records") or ())
    if not names or len(names) >= n:
        return ""
    return " on " + (", ".join(names[:-1]) + " and " + names[-1] if len(names) > 1 else names[0])


def _quoted(remarks: Sequence[Mapping], n: int) -> str:
    """EVERY remark, quoted with its place, and the records that carry it when not all do (never "and N more": the
    keep covers each of them)."""
    parts = [f"“{r['text']}” ({r['where']}){on_records(r, n)}" for r in remarks]
    return ", ".join(parts[:-1]) + " and " + parts[-1] if len(parts) > 1 else parts[0]


def _ask(n: int, sample: str | None, remarks: Sequence[Mapping]) -> str:
    one = n == 1
    who = _plural(n, "record") + (f" of {sample}" if sample else "")
    return (f"{who} {'carries' if one else 'carry'} the logbook remark{'s' if len(remarks) > 1 else ''} "
            f"{_quoted(remarks, n)}: keep {'it' if one else 'them'} ({'its curve' if one else 'their curves'} approved, "
            f"QC status in your words) or leave {'it' if one else 'them'} out?")


def decisions(rows: Sequence[Mapping]) -> list[dict]:
    """ONE decision per remark. ``rows``: ``[{"group_id", "result_id", "record", "sample", "remarks": [{"text",
    "where", "note_id"?}]}]``, one per taken curve whose record carries a remark the processing did not carry out.

    Two records are one decision when they share a remark row (its ``note_id``), or carry the same remark words
    (whitespace and case aside) on the same sample; so each record is in exactly ONE decision (a record with two
    remarks joins both). Largest first. Each decision gives its result ids and group ids, the ask, and the two commands
    (a targets file the skill writes in ``<bundle>-notes/``)."""
    parent = list(range(len(rows)))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    seen: dict[tuple, int] = {}
    for i, row in enumerate(rows):
        sample = remark_key(row.get("sample")) if row.get("sample") else None
        for r in row.get("remarks") or ():
            keys = [("note", r["note_id"])] if r.get("note_id") else []
            if sample:
                keys.append(("words", remark_key(r.get("text")), sample))
            if not keys:  # no row and no sample: its own words on its own record
                keys.append(("own", remark_key(r.get("text")), row.get("group_id")))
            for k in keys:
                if k in seen:
                    parent[find(i)] = find(seen[k])
                else:
                    seen[k] = i
    comps: dict[int, list[Mapping]] = {}
    for i, row in enumerate(rows):
        comps.setdefault(find(i), []).append(row)
    out = []
    for members in comps.values():
        remarks: list[dict] = []
        for row in members:
            name = str(row.get("record") or row["group_id"])
            for r in row.get("remarks") or ():
                text, where = str(r.get("text") or "").strip(), str(r.get("where") or "the logbook")
                same = next((x for x in remarks if remark_key(x["text"]) == remark_key(text) and x["where"] == where), None)
                if same is None:
                    remarks.append({"text": text, "where": where, "records": [name]})
                elif name not in same["records"]:
                    same["records"].append(name)
        samples = {remark_key(row.get("sample")) for row in members}
        sample = members[0].get("sample") if len(samples) == 1 and members[0].get("sample") else None
        result_ids = [str(row["result_id"]) for row in members]
        group_ids = [str(row["group_id"]) for row in members]
        did = "rm-" + hashlib.sha256(("|".join(sorted(remark_key(r["text"]) for r in remarks)) + "#"
                                      + "|".join(sorted(group_ids))).encode()).hexdigest()[:10]
        keep_file = f"{NOTES_DIR}/{did}.keep.txt"
        out_file = f"{NOTES_DIR}/{did}.leave-out.txt"
        keep_cmd = (f"isaac bundle decide <bundle_dir> --targets-file {keep_file} --decision approve --qc-status "
                    f"{QC_STATUS_SLOT} --qc-note \"{WORDS_SLOT}\" --by \"{NAME_SLOT}\" --expected-version {VERSION_SLOT}")
        out_cmd = (f"isaac bundle decide <bundle_dir> --targets-file {out_file} --decision reject --note "
                   f"\"{WORDS_SLOT}\" --by \"{NAME_SLOT}\" --expected-version {VERSION_SLOT}")
        n = len(members)
        out.append({
            "decision_id": did, "remark": remarks[0]["text"], "where": remarks[0]["where"], "remarks": remarks,
            "sample": sample, "records": [str(row.get("record") or row["group_id"]) for row in members],
            "result_ids": result_ids, "group_ids": group_ids,
            "ask": _ask(n, sample, remarks),
            # review I2: each remark the decision covers, with the records that carry it
            "remark_records": {r["text"]: list(r["records"]) for r in remarks},
            "keep": {"targets_file": keep_file, "targets": result_ids, "command": keep_cmd,
                     "said": f"approves the {_plural(n, 'curve')} with the QC status and note the scientist gives"},
            "leave_out": {"targets_file": out_file, "targets": group_ids, "command": out_cmd,
                          "said": f"rejects the {_plural(n, 'record group')}, so {'it is' if n == 1 else 'they are'} "
                                  "not a record of this import"},
            "keep_command": keep_cmd, "leave_out_command": out_cmd,
            "how": ("Write each id of `keep.targets` (or `leave_out.targets`), one per line, to its `targets_file` "
                    "(under <bundle>-notes/), then run its command once. Every decision moves the bundle_version: "
                    "run `bundle review --json` again before the next one (a stale command is refused)."),
        })
    out.sort(key=lambda d: (-len(d["result_ids"]), d["remark"].casefold(), d["records"][0]))
    return out


def curve_rows(bundle: Mapping, composed: Iterable[tuple], labels: Mapping[str, str], results: Mapping[str, Mapping],
               *, remarks: Sequence[Mapping] | None = None) -> dict[str, dict]:
    """``{group_id: {"open", "done", "row"}}`` for every TAKEN curve (``processing.by_rule``) whose record carries a
    remark: what :func:`split_remarks` says, and the :func:`decisions` row when one remark is still open."""
    from . import common_sense as CS

    every = CS.logbook_remarks(bundle) if remarks is None else remarks
    out: dict[str, dict] = {}
    for gid, draft, comp in composed:
        proc = comp.get("processing") or {}
        res = results.get(proc.get("result")) if proc.get("result") else None
        if not (proc.get("by_rule") and draft.get("series") and res is not None and comp.get("logbook_remarks")):
            continue
        open_, done = split_remarks(bundle, comp, res, every)
        row = ({"group_id": gid, "result_id": proc["result"], "record": labels.get(gid, gid),
                "sample": record_sample(bundle, gid, draft),
                "remarks": [{"text": r["text"], "where": short_where(bundle, r), "note_id": r.get("note_id")}
                            for r in open_]} if open_ else None)
        out[gid] = {"open": open_, "done": done, "row": row}
    return out


def inferred_note_words(bundle: Mapping, result: Mapping) -> list[str]:
    """What a curve's ``logbook_inferred_note_applied`` says, in words (2 Dec 2026): for each logbook note the
    processing applied as an INFERRED reading, the scans it actually left out and the line it read, e.g. "scans 1 and 2
    left out on my reading of the logbook line “probably need to discard first 2 scans” (notes.txt, line 91)". ``[]``
    when the result lists no such note (the caller then says the flag in its general words)."""
    block = result.get(LOGBOOK_BLOCK)
    table = result.get(DECISIONS_KEY)
    if not isinstance(block, Mapping):
        return []
    rows = [r for r in (table.get("rows") if isinstance(table, Mapping) else None) or () if isinstance(r, Mapping)]
    notes = {n.get("scan_note_id"): n for n in bundle.get("scan_notes") or () if isinstance(n, Mapping)}
    entries = [e for e in block.get("notes") or () if isinstance(e, Mapping) and e.get("applied")
               and e.get("strength") == "inferred" and e.get("drops")]
    runs = {e.get("run") for e in entries}
    out = []
    for e in entries:
        dropped = [num for num in e["drops"] if any(r.get("run") == e.get("run") and r.get("scan") == num
                                                     and r.get("decision") == "drop" for r in rows)]
        if not dropped:
            continue
        n = notes.get(e.get("scan_note_id")) or {}
        file = PurePosixPath(str(n["source_path"])).name if n.get("source_path") else None
        where = ", ".join(str(x) for x in (file, n.get("locator")) if x) or "the logbook"
        quote = str(e.get("quote") or n.get("quote") or "").strip()
        of = f" of {e.get('run')}" if len(runs) > 1 else ""
        out.append(f"{scan_words(dropped)}{of} left out on my reading of the logbook line "
                   + (f"\u201c{quote}\u201d " if quote else "") + f"({where})")
    return list(dict.fromkeys(out))
