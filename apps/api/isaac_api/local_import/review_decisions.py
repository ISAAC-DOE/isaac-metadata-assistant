"""THE OPEN DECISIONS of the review page (1 Dec 2026, the concise review page; design
``docs/superpowers/specs/2026-12-01-concise-review-page-design.md``).

The project owner on the old page (1 Dec 2026): "When it says 'needs you', there's nothing actionable." Each decision
here says WHAT is asked (in plain words), the EVIDENCE to answer it (the quoted file line with its file and line, the
values per measurement, what the other records already say, an earlier beamtime's answer) and HOW to answer: a few
words the scientist can say to Claude, each one a decision ISAAC records (a value given or chosen, a grouping confirmed
or left out, scans left out, a curve kept or left out). The page never answers anything itself.

PURE: every function reads what it is given (the page's records, the questions as ``plain_asks``, ``answer_memory``
and ``question_context`` annotated them, the bundle) and returns data. Nothing here decides, sets or suggests a value:
an example sentence uses the question's own options, its own suggestion first, then a value the other records already
carry; it is labelled an example on the page. Questions merged into one decision keep their own ids (shown nowhere):
Claude records each.

A decision: ``{"kind", "title", "about", "evidence": [Evidence], "say": [str], "say_note", "measurements": [str],
"pictures": [{"label", ...picture}], "notes": [str]}``; Evidence: ``{"label", "text", "quotes": [{"quote", "where",
"note"}], "table": {"columns", "rows", "total"} | None}``.
"""

from __future__ import annotations

import re
from collections import Counter
from typing import Any, Mapping, Sequence

from . import bundle as B
from . import review as RV

KINDS = ("question", "field", "grouping", "unprocessed", "curve_warned", "curve_remark", "doubts")
#: the question kinds whose questions about the same field are shown as one decision
MERGEABLE = ("missing_value", "candidate", "confirm_value")
#: how a value on a record was set, in the page's words (the row's label)
HOW: Mapping[str, str] = {"answer": "your answer", "read": "read from your files", "guess": "my guess",
                          "knowledge": "from my general knowledge", "worked": "worked out by a rule",
                          "carried": "carried over from an answer"}
AI_NOTE = "an AI reading of the files; the quote is as the reader gave it"
MAX_SAY = 3
MAX_QUOTES = 3
MAX_TABLES = 2
MAX_PLACES = 3
MAX_ROWS = 12


def _plural(n: int, one: str, many: str | None = None) -> str:
    return f"{n} {one if n == 1 else (many or one + 's')}"


def _evidence(label: str, *, text: str | None = None, quotes: Sequence[Mapping] = (), table: Mapping | None = None) -> dict:
    return {"label": label, "text": text, "quotes": [dict(q) for q in quotes], "table": dict(table) if table else None}


def _where(path: Any, locator: Any) -> str:
    return ", ".join(str(x) for x in (path, locator) if x)


# --- what the records already say -----------------------------------------------------------------------------------


def known_values(records: Sequence[Mapping], path: str) -> list[dict]:
    """``[{"value", "records", "how"}]``: the values ``path`` carries on the page's records, most records first (``how``
    the way most of them were set)."""
    count: Counter = Counter()
    how: dict[str, Counter] = {}
    for rec in records:
        for row in rec.get("rows") or ():
            if row.get("path") == path:
                count[row["value"]] += 1
                how.setdefault(row["value"], Counter())[row.get("label")] += 1
    return [{"value": v, "records": n, "how": HOW.get(how[v].most_common(1)[0][0], "on the record")}
            for v, n in sorted(count.items(), key=lambda kv: (-kv[1], str(kv[0])))]


def _known_evidence(known: Sequence[Mapping]) -> dict | None:
    if not known:
        return None
    said = "; ".join(f"{k['value']} on {_plural(k['records'], 'record')} ({k['how']})" for k in known[:6])
    more = f"; and {len(known) - 6} more values" if len(known) > 6 else ""
    return _evidence("What the other records say", text=said + more + ".")


# --- how to answer --------------------------------------------------------------------------------------------------


def say_examples(q: Mapping, known: Sequence[Mapping]) -> list[str]:
    """A few answers to the question, in its own words: its options (its suggestion first, then a value the other
    records already carry, then its own order); a number with its unit; yes / no. ``[]`` for a free-text answer."""
    answer = q.get("answer") or {}
    kind = answer.get("kind")
    if kind == "yes_no":
        return ["yes", "no"]
    if kind == "number":
        return [f"… {answer['unit']}" if answer.get("unit") else "…"]
    options = [o for o in answer.get("options") or () if isinstance(o, Mapping)]
    if not options:
        return []
    label_of = {str(o.get("value")): str(o.get("label") or o.get("value")) for o in options}
    labels = list(label_of.values())
    first: list[str] = []
    sug = q.get("suggested") or {}
    for cand in (sug.get("value"), sug.get("label")):
        if cand is not None and (str(cand) in label_of or str(cand) in labels):
            first.append(label_of.get(str(cand), str(cand)))
            break
    for k in known:
        v = str(k.get("value"))
        if v in label_of or v in labels:
            first.append(label_of.get(v, v))
    return list(dict.fromkeys([*first, *labels]))[:MAX_SAY]


def _options_note(q: Mapping) -> str | None:
    answer = q.get("answer") or {}
    total = int(answer.get("options_total") or 0)
    shown = [str(o.get("label") or o.get("value")) for o in answer.get("options") or () if isinstance(o, Mapping)]
    if total > len(shown) and shown:
        return f"The choices include {', '.join(shown)}, and {total - len(shown)} more; Claude can list them all."
    return None


# --- the questions --------------------------------------------------------------------------------------------------


def _run_of_targets(bundle: Mapping) -> dict[str, Any]:
    out: dict[str, Any] = {c["candidate_id"]: c.get("run_id") for c in bundle.get("candidates") or () if "candidate_id" in c}
    out.update({m["value_id"]: m.get("run_id") for m in bundle.get("missing_values") or () if "value_id" in m})
    return out


def _stems(bundle: Mapping, ids: Sequence[str]) -> list[str]:
    runs = {r.get("run_id"): r for r in bundle.get("runs") or ()}
    run_of = _run_of_targets(bundle)
    rids = list(dict.fromkeys(r for i in ids if (r := run_of.get(i)) is not None))
    return [str((runs.get(r) or {}).get("stem") or r) for r in rids]


def _target_ids(q: Mapping) -> list[str]:
    if q.get("kind") == "environment_convention":
        return [str(i) for i in q.get("covers_value_ids") or ()]
    return [str(t.get("id")) for t in q.get("targets") or () if t.get("kind") in ("candidate", "missing_value")]


def _context_evidence(questions: Sequence[Mapping]) -> list[dict]:
    quotes: list[dict] = []
    tables: list[dict] = []
    files: list[str] = []
    dropped_tables = 0
    for q in questions:
        for it in q.get("context") or ():
            kind = it.get("kind")
            if kind == "quote" and it.get("quote"):
                note = AI_NOTE if it.get("origin") == "ai_reading" else None
                if it.get("relation") == "contradicts":
                    note = "an AI reading says this line does NOT state it"
                quote = {"quote": str(it["quote"]), "where": _where(it.get("path"), it.get("locator")), "note": note}
                if quote not in quotes:
                    quotes.append(quote)
            elif kind == "values" and it.get("rows"):
                label, cols = str(it.get("label") or "From the files"), list(it.get("columns") or ())
                same = next((t for t in tables if t["label"] == label and t["table"]["columns"] == cols), None)
                if same is not None:  # the same table for another question of the decision: its rows join
                    rows = same["table"]["rows"]
                    rows += [list(r) for r in it["rows"] if list(r) not in rows][:max(0, MAX_ROWS - len(rows))]
                    same["table"]["total"] += int(it.get("rows_total") or len(it["rows"]))
                elif len(tables) < MAX_TABLES:
                    tables.append(_evidence(label, text=it.get("note"), table={
                        "columns": cols, "rows": [list(r) for r in it["rows"]][:MAX_ROWS],
                        "total": int(it.get("rows_total") or len(it["rows"]))}))
                else:
                    dropped_tables += 1
            elif kind == "example_files" and it.get("names"):
                files += [str(n) for n in it["names"] if str(n) not in files]
    more = len(quotes) - MAX_QUOTES
    out = [_evidence("From the logbook and files", quotes=quotes[:MAX_QUOTES],
                     text=f"{_plural(more, 'more line')} from the files are about this; ask Claude to show them."
                     if more > 0 else None)] if quotes else []
    out += tables
    if dropped_tables:
        out.append(_evidence("More from the files", text=f"{_plural(dropped_tables, 'more table')} of values "
                             f"{'is' if dropped_tables == 1 else 'are'} about this; ask Claude to show them."))
    if files:
        out.append(_evidence("Files it is about", text=", ".join(files[:5])))
    return out


def _suggestion_evidence(q: Mapping) -> dict | None:
    sug = q.get("suggested") or {}
    if not sug.get("label") and sug.get("value") is None:
        return None
    ev = sug.get("evidence") or {}
    quotes = ([{"quote": str(ev["quote"]), "where": _where(ev.get("path") or ev.get("source_path"), ev.get("locator")),
                "note": None}] if ev.get("quote") else [])
    reason = str(sug.get("reason") or "")
    text = f"{sug.get('label') or sug.get('value')}" + (f": {reason}" if reason else "")
    return _evidence("What the files point to", text=text, quotes=quotes)


def _decision(kind: str, title: str, **kw: Any) -> dict:
    return {"kind": kind, "title": title, "about": kw.get("about") or "", "evidence": list(kw.get("evidence") or ()),
            "say": list(kw.get("say") or ()), "say_note": kw.get("say_note"), "measurements": list(kw.get("measurements") or ()),
            "pictures": list(kw.get("pictures") or ()), "notes": list(kw.get("notes") or ())}


def _environment_filtered(questions: Sequence[Mapping]) -> list[Mapping]:
    """While the beamtime's environment convention is asked, a measurement's own environment question is kept only
    for the measurements the convention does not reach (none: not shown) — as ``review_page.open_asks``."""
    env = next((q for q in questions if q.get("kind") == "environment_convention"), None)
    if env is None:
        return list(questions)
    covered = {str(i) for i in env.get("covers_value_ids") or ()}
    out: list[Mapping] = []
    for q in questions:
        if q is not env and q.get("target_field_path") == B.ENVIRONMENT_PATH:
            left = [t for t in q.get("targets") or () if str(t.get("id")) not in covered]
            if not left:
                continue
            q = {**q, "targets": left}
        out.append(q)
    return out


def question_decisions(bundle: Mapping, questions: Sequence[Mapping], records: Sequence[Mapping]) -> list[dict]:
    """The blocking questions as decisions: questions asking the same field (and with no suggestion of their own) are
    one decision over every sample they ask about."""
    buckets: dict[Any, list[Mapping]] = {}
    for i, q in enumerate(_environment_filtered(questions)):
        path = q.get("target_field_path")
        key = (q.get("kind"), path) if q.get("kind") in MERGEABLE and path and not q.get("suggested") else ("one", i)
        buckets.setdefault(key, []).append(q)
    out = []
    for qs in buckets.values():
        q0 = qs[0]
        path = q0.get("target_field_path") or (B.ENVIRONMENT_PATH if q0.get("kind") == "environment_convention" else None)
        known = known_values(records, path) if path else []
        measurements = list(dict.fromkeys(s for q in qs for s in _stems(bundle, _target_ids(q))))
        evidence = _context_evidence(qs)
        if (sug := _suggestion_evidence(q0)) is not None:
            evidence.insert(0, sug)
        disagree = list(dict.fromkeys(s for q in qs for s in q.get("electrolyte_disagreements") or ()))
        if disagree:
            # 1.30.0: the run's own file name and the reading disagree about the electrolyte (acid against base)
            evidence.insert(0, _evidence("The file name and the reading disagree", text=" ".join(disagree[:3])))
        if (k := _known_evidence(known)) is not None:
            evidence.append(k)
        earlier = list(dict.fromkeys(str(q["earlier_answers_statement"]) for q in qs if q.get("earlier_answers_statement")))
        if earlier:
            evidence.append(_evidence("Earlier beamtimes", text=" ".join(earlier)))
        examples = say_examples(q0, known)
        field = RV.field_words(str(path)) if path else ""
        details = [x for x in dict.fromkeys(str(q.get("plain_detail") or "") for q in qs) if x]
        # one detail said once; many (one per sample) are what the evidence below shows, so not repeated
        detail = details[0] if len(details) == 1 else ""
        if len(qs) == 1:
            covers = str(q0.get("about") or "")
            about = " ".join(x for x in (detail, f"It covers {covers[:1].lower() + covers[1:]}." if covers else "") if x)
            out.append(_decision("question", str(q0.get("ask")), about=about, evidence=evidence,
                                 say=examples or ([f"the {field} is …"] if field else []),
                                 say_note=_options_note(q0), measurements=measurements))
            continue
        title = f"What is the {field} of the {_plural(len(measurements), 'measurement')} below?"
        asks = list(dict.fromkeys(str(q.get("ask")) for q in qs))
        about = (f"{detail + ' ' if detail else ''}"
                 + (f"Asked for each of them; one answer can cover them all, or answer each." if len(asks) == 1 else
                    f"Asked {len(asks)} ways; one answer can cover them all, or answer each: " + " · ".join(asks)))
        if len(details) > 1:
            # each question's own words (a value it would confirm, what its files write): never hidden behind one yes
            evidence.insert(0, _evidence("What each one asks", table={
                "columns": ["Asked", "What the files say"],
                "rows": [[str(q.get("ask")), str(q.get("plain_detail") or "")] for q in qs], "total": len(qs)}))
        say = [*(f"all of them: {e}" for e in examples[:2]), "one each, in your own words"]
        out.append(_decision("question", title, about=about, evidence=evidence, say=say, say_note=_options_note(q0),
                             measurements=measurements))
    return out


# --- red fields no question asks, and records with no curve ------------------------------------------------------------


def field_decisions(needs_first: Sequence[Mapping], records: Sequence[Mapping]) -> list[dict]:
    out = []
    for r in needs_first:
        n = int(r.get("records") or 0)
        if r.get("unprocessed"):
            names = [rec["title"]["label"] for rec in records if any(x.get("unprocessed") for x in rec.get("needs") or ())]
            out.append(_decision("unprocessed", f"{_plural(n, 'record')} {'has' if n == 1 else 'have'} no processed "
                                 "curve yet", about="Its measurements have not been processed into a curve, so the "
                                 "record cannot carry one.", say=["process them"], measurements=names))
            continue
        path = r.get("path")
        names = [rec["title"]["label"] for rec in records
                 if any(x.get("path") == path for x in rec.get("needs") or ())] if path else []
        known = known_values(records, path) if path else []
        ev = [e for e in (_known_evidence(known),) if e]
        title = str(r.get("ask") or r.get("field"))
        if r.get("from_curve"):
            # a value an approved curve gives: the answer is the curve's approval, never a value typed in
            first = names[0] if names else "the measurement"
            out.append(_decision("field", title, about=f"It comes from the processed curve, which waits for your look "
                                 f"({_plural(n, 'record')}).", evidence=ev,
                                 say=[f"approve the curve of {first}", f"reject the curve of {first}"], measurements=names))
            continue
        why = ("Your files disagree about it, and no answer settles it" if "disagree" in str(r.get("why") or "")
               else "The record needs it, and none of your files or answers says it")
        out.append(_decision("field", title, about=f"{why} ({_plural(n, 'record')}).", evidence=ev,
                             say=[f"the {r.get('field')} is …" + (f" for all {n}" if n > 1 else "")], measurements=names))
    return out


# --- groupings still asked ------------------------------------------------------------------------------------------


_PLACE = re.compile(r"^(?P<file>.+?) @ (?P<line>line \d+)(?:.*?\((?P<scan>scan \d+)\))?")
_CHARS = re.compile(r"\s*\[chars [^\]]*\]")


_SOURCE_ID = re.compile(r"\bsrc-\d+\b")


def _place(said: str, label: str = "") -> str:
    """``"<file>, line N, scan M"`` from a witness (the file left out when it is the measurement's own); another
    place (a file-name token) with its file's own name and in words. Never a source id, a backtick or ``line:N``."""
    said = re.sub(r"\bline:(\d+)", r"line \1", str(said).replace("`", ""))
    if _SOURCE_ID.match(said):
        said = _SOURCE_ID.sub("", said, count=1).lstrip(" @")
        return _place(said, label) if " @ " in said else said
    said = _SOURCE_ID.sub("a file", said)
    m = _PLACE.match(said)
    if not m:
        file, _, where = said.partition(" @ ")
        file = None if label and file == label else file.rsplit("/", 1)[-1]
        return ", ".join(x for x in (file, _CHARS.sub("", where).replace("filename token", "the file name, word")) if x)
    file = None if label and m["file"] == label else m["file"].rsplit("/", 1)[-1]  # a scan file: its own name
    return ", ".join(x for x in (file, m["line"], m["scan"]) if x)


def _conflicts(bundle: Mapping, g: Mapping) -> list[dict]:
    try:
        return list(B.group_condition_conflicts(bundle, g))
    except Exception:  # noqa: BLE001 - the decision then says why it is asked, without the readings
        return []


def grouping_exposures(bundle: Mapping, groups: Sequence[Mapping]) -> list[tuple[str, str]]:
    """``[(kind, id)]``: what the grouping decisions print from the files (each conflict whose readings they show, each
    candidate of a group basis read two ways), to record as the page's exposures."""
    by_id = {g["group_id"]: g for g in bundle.get("record_groups") or ()}
    out: list[tuple[str, str]] = []
    for item in groups:
        g = by_id.get(item.get("group_id"))
        if g is None:
            continue
        basis = g.get("basis") if isinstance(g.get("basis"), Mapping) else {}
        for c in _conflicts(bundle, g):
            if c.get("conflict_id"):
                out.append(("conflict", str(c["conflict_id"])))
                continue
            for section in basis.values():
                part = section.get(c.get("condition")) if isinstance(section, Mapping) else None
                if isinstance(part, Mapping):
                    out += [("candidate", str(cid)) for cid in part.get("candidate_ids") or ()]
    return list(dict.fromkeys(out))


def grouping_decisions(bundle: Mapping, groups: Sequence[Mapping], checks: Mapping) -> list[dict]:
    """The groupings still asked. Those whose files read the same condition(s) two ways are one decision with each
    reading and where it was read, and the measured-data check about each run; the rest one each, with why."""
    from . import completeness as CP

    by_id = {g["group_id"]: g for g in bundle.get("record_groups") or ()}
    briefs = [str(i.get("brief") or i.get("said") or "") for i in checks.get("items") or () if isinstance(i, Mapping)]
    buckets: dict[tuple, list[tuple[Mapping, list[dict]]]] = {}
    for item in groups:
        g = by_id.get(item.get("group_id"))
        conf = _conflicts(bundle, g) if g is not None else []
        conds = tuple(dict.fromkeys(re.sub(r"^the ", "", CP.words(str(c.get("condition")))) for c in conf))
        buckets.setdefault(conds or ("", str(item.get("label"))), []).append((item, conf))
    out = []
    for key, members in buckets.items():
        labels = [str(item.get("label")) for item, _ in members]
        if not key[0]:
            item = members[0][0]
            out.append(_decision("grouping", f"Is {labels[0]} one record?", about="; ".join(item.get("why") or ()),
                                 say=[f"{labels[0]} is one record", f"leave {labels[0]} out"], measurements=labels))
            continue
        cond = " and ".join(key)
        rows, readings_of_first, measured = [], [], []
        for item, conf in members:
            for c in conf:
                for w in c.get("witnesses") or ():
                    places = [_place(str(s), str(item.get("label"))) for s in w.get("from") or ()]
                    rows.append([str(item.get("label")), str(w.get("value")),
                                 "; ".join(places[:MAX_PLACES]) + ("; …" if len(places) > MAX_PLACES else "")])
                    if item is members[0][0] and conf is members[0][1]:
                        readings_of_first.append(str(w.get("value")))
            measured += [b for b in briefs if str(item.get("label")) in b and b not in measured]
        n = len(members)
        title = (f"The files read the {cond} two ways for {labels[0]}: is it one record?" if n == 1 else
                 f"The files read the {cond} two ways for {n} measurements: keep each as one record?")
        evidence = [_evidence(f"Each reading of the {cond}, and where it was read",
                              table={"columns": ["Measurement", "Reading", "Where it was read"], "rows": rows,
                                     "total": len(rows)})]
        if measured:
            evidence.append(_evidence("What the measured data shows", text=" ".join(measured[:n])))
        first = labels[0]
        say = [f"{first}: one record, its {cond} is {v}" for v in list(dict.fromkeys(readings_of_first))[:2]]
        say.append(f"leave {first} out")
        note = ("A measurement is never split into two records by scan. To leave some of its scans out of the curve, "
                "say which, for example “leave out scans … of " + first + "”."
                + (" Say it for each measurement." if n > 1 else ""))
        out.append(_decision("grouping", title, about="Each reading below is a file's own words, with where it was read.",
                             evidence=evidence, say=say, say_note=note, measurements=labels))
    return out


# --- curves -----------------------------------------------------------------------------------------------------------


def remark_decision(rd: Mapping) -> dict:
    """2 Dec 2026 (``remark_review.decisions``): ONE item for one logbook remark over every record it is on: the quote
    with its file and line, the plots of one or two of its records, and what to say (keep them with a QC status in the
    scientist's words, or leave them out)."""
    from . import remark_review as RR

    records = [str(x) for x in rd.get("records") or ()]
    n = len(records) or len(rd.get("result_ids") or ())
    one = n == 1
    who = (records[0] if one and records else
           f"the {n} records of {rd['sample']}" if rd.get("sample") else f"these {n} records")
    many = len(rd.get("remarks") or ()) > 1
    title = (f"{_plural(n, 'record')}{' of ' + str(rd['sample']) if rd.get('sample') else ''} "
             f"{'carries' if one else 'carry'} {'logbook remarks' if many else 'a logbook remark'} that something went "
             f"wrong: keep {'it' if one else 'them'} or leave {'it' if one else 'them'} out?")
    return _decision(
        "curve_remark", title,
        about=(f"Keeping {'it' if one else 'them'} approves {'its processed curve' if one else 'their processed curves'} "
               "with the QC status you give (valid, compromised or failed, in your words); leaving "
               f"{'it' if one else 'them'} out takes {'the record' if one else 'the records'} out of this import. Your "
               "one “looks right” at the end does neither."),
        # review I2: EVERY remark the keep covers, and which records carry it when not all of them do
        evidence=[_evidence("The logbook remark" + ("s" if many else ""),
                            quotes=[{"quote": r["text"], "where": r["where"],
                                     "note": (RR.on_records(r, n).strip() or None)}
                                    for r in rd.get("remarks") or ()])],
        # review I5: an example never states a QC status (it is the scientist's word)
        say=[f"keep {who}, the QC status is …", f"leave {who} out"],
        say_note="One answer covers every record listed; to treat one of them differently, name it.",
        measurements=records,
        pictures=[dict(p) for p in rd.get("pictures") or ()][:2])


def curve_decisions(waiting: Sequence[Mapping], remarked: Sequence[Mapping] = (),
                    remark_decisions: Sequence[Mapping] | None = None) -> list[dict]:
    """The curves that wait for the scientist: ``waiting`` ``[{"label", "why": [str], "picture"?}]`` (a warning kept
    them out of their record); ``remark_decisions`` (``remark_review.decisions``, with ``pictures``): one item per
    logbook remark the processing did not carry out. ``remarked`` ``[{"label", "remarks": [str], "picture"?}]`` (an
    older page's data, with no ``remark_decisions``): one item per remark words, the same way."""
    out = []
    if waiting:
        first = waiting[0]["label"]
        out.append(_decision(
            "curve_warned", f"{_plural(len(waiting), 'processed curve')} {'has' if len(waiting) == 1 else 'have'} a "
            "warning: keep or leave out?", about="A curve with a warning is not put in its record until you look at it.",
            evidence=[_evidence("The warnings", table={"columns": ["Measurement", "Warning"], "rows": [
                [w["label"], "; ".join(w.get("why") or ())] for w in waiting], "total": len(waiting)})],
            say=[f"keep the curve of {first}", f"leave the curve of {first} out"],
            measurements=[w["label"] for w in waiting],
            pictures=[{"label": w["label"], **w["picture"]} for w in waiting[:6] if w.get("picture")]))
    if remark_decisions is None and remarked:
        from . import remark_review as RR

        by_words: dict[str, dict] = {}
        for r in remarked:
            key = " | ".join(sorted(RR.remark_key(x) for x in r.get("remarks") or ()))
            # review M3: an older page's data names records, never result ids
            d = by_words.setdefault(key, {"remarks": [{"text": x, "where": "the logbook"} for x in r.get("remarks") or ()],
                                          "records": [], "pictures": []})
            d["records"].append(r["label"])
            if r.get("picture") and len(d["pictures"]) < 2:
                d["pictures"].append({"label": r["label"], **r["picture"]})
        remark_decisions = list(by_words.values())
    out += [remark_decision(rd) for rd in remark_decisions or ()]
    return out


# --- answers worth a check (feat/answer-doubts fills ``row["doubt"]``) --------------------------------------------------


def _doubt_notes(rec: Mapping) -> list[Mapping]:
    """A record's notes: each row's ``doubt``, then the record's own (a doubt with no row of its own: an absorber's)."""
    return [*(r["doubt"] for r in rec.get("rows") or () if isinstance(r.get("doubt"), Mapping)),
            *(d for d in rec.get("doubts") or () if isinstance(d, Mapping))]


def doubt_decision(records: Sequence[Mapping], doubts: Mapping | None = None) -> dict | None:
    """ONE "worth a check" item for every open answer worth a check. ``doubts`` (``page_data``'s, from
    ``answer_doubts.current_doubts``): its ``lines`` are the notes, one per answer with its runs named, and its
    ``open`` the count of answers; without it, the open notes the records' rows and records carry. ``measurements``:
    the records whose values carry an open note. ``None`` when nothing is open."""
    from . import answer_doubts as AD

    names: list[str] = []
    row_notes: list[str] = []
    for rec in records:
        for d in _doubt_notes(rec):
            if d.get("open") and d.get("text"):
                if d["text"] not in row_notes:
                    row_notes.append(str(d["text"]))
                if rec["title"]["label"] not in names:
                    names.append(rec["title"]["label"])
    lines = list((doubts or {}).get("lines") or ())
    notes = [f"{AD.OPEN_PREFIX}{line}" for line in lines] if lines else row_notes
    if not notes:
        return None
    n = int((doubts or {}).get("open") or 0) if lines else len(notes)
    n = n or len(notes)
    one = n == 1
    return _decision("doubts", f"{_plural(n, 'answer')} of yours {'is' if one else 'are'} worth a check",
                     about=(f"{'It is' if one else 'Each is'} saved as you gave it and holds nothing back; something in "
                            "your files, or another of your answers, reads otherwise. Say whether "
                            f"{'it is' if one else 'they are'} right, or give the right value."),
                     say=(["yes, it is right", "no, it is …"] if one else
                          ["yes, they are all right", "the one about … is wrong: it is …"]),
                     measurements=names, notes=notes)


def all_decisions(bundle: Mapping, questions: Sequence[Mapping], records: Sequence[Mapping],
                  needs_first: Sequence[Mapping], groups: Sequence[Mapping], checks: Mapping, *,
                  waiting: Sequence[Mapping] = (), remarked: Sequence[Mapping] = (),
                  remark_decisions: Sequence[Mapping] | None = None, doubts: Mapping | None = None) -> list[dict]:
    """Every open decision, in the page's order. ``questions`` already worded (``ask``) and annotated; ``doubts`` the
    page's answers worth a check (:func:`doubt_decision`)."""
    fields = field_decisions(needs_first, records)
    out = [*question_decisions(bundle, questions, records), *[d for d in fields if d["kind"] == "field"],
           *grouping_decisions(bundle, groups, checks), *[d for d in fields if d["kind"] == "unprocessed"],
           *curve_decisions(waiting, remarked, remark_decisions)]
    if (d := doubt_decision(records, doubts)) is not None:
        out.append(d)
    return out
