"""Answers carry over (bundle format 1.24.0, slice 5c of the 28 Nov 2026 design, DEC-102).

THE OWNER'S DIRECTION (Krish, 2026-11-28): "a pretty good managed library memory system where... if a scientist does
answer, then... you're able to build and use that memory for future... within that experiment and other files... if he
answers to one question... if that answer applies to other questions, then it should all be autofilled too". Every
carried value is YELLOW (a value the scientist can confirm or change, never green), and any answer beats it.

Three rules, each derived on every write and re-derived by the validator (``bundle.apply_derivations`` calls
:func:`carry_fills` after every other rule, so a carried value never goes over another rule's fill and is never chained
from another carried value):

* :data:`bundle.FILL_SAME_SAMPLE_RULE_ID` (yellow, ``filled``): a sample-level value (:data:`SAMPLE_CARRY_FIELDS`) one
  run of a sample holds — a scientist's answer, a fill or a guess — reaches every other run of the SAME sample (the
  grouping's stated sample identity, the electrode number aside: ``questions._group_sample_identity``, the sample
  question's own key) that has no value of its own, when every such value of the sample agrees.
* :data:`bundle.FILL_SIBLING_ANSWER_RULE_ID` (yellow, ``guessed``): the scientist's ANSWER for one sample is offered to
  every other sample with no value of its own whose evidence for the field is the same — the same describing line of
  the files, or a label of the same family (labels that differ only by a trailing number, ``ZZ-A1`` / ``ZZ-A2``) with no
  evidence of its own pointing elsewhere. Where the answer writes the source sample's own label, the sibling's label
  replaces it ("ZzTestCat beads (ZZ-A1)" -> "ZzTestCat beads (ZZ-A2)").
* :data:`bundle.FILL_EARLIER_ANSWER_RULE_ID` (yellow, ``filled``): with the answer memory ON (the default since its 1.1.0), an answer from an
  earlier beamtime whose scope matches (``answer_memory.earlier_answers_for``) fills where nothing else does. The
  matching memory entries are kept in the bundle (:data:`bundle.EARLIER_ANSWERS_KEY`, refreshed by every write,
  :func:`refresh_earlier_answers`) so the derivation never reads a file outside the bundle. This beamtime's own evidence
  wins: a reading of the field that differs, a conflict or a decision means no fill (the question stays asked, with the
  earlier answer as its hint); earlier answers that disagree fill nothing.

Never: over a decision (a defer included), a conflict, a candidate whose own value is a reading of the field (other
than the sample's own label, which is no material), an AI reading of the target that differs, or a value its field
refuses. The one replacement of another rule's fill: an earlier answer naming the folder's PI replaces the group
deduction ``isaac.fill.group_from_folder_pi.v1`` ("Quillfeather group" -> "Firstname Quillfeather group"), both yellow.
"""

from __future__ import annotations

import json
import re
from typing import Any, Iterable, Mapping, Sequence

from . import bundle as B

#: The sample-level fields a value carries over between runs and samples: what the material is and the form it was in
#: (``questions.SAMPLE_FAMILY_FIELDS``: the fields asked once per sample; a test pins the two equal).
SAMPLE_CARRY_FIELDS = frozenset({"sample.sample_form", "sample.material.name", "sample.material.formula",
                                 "sample.material.provenance"})
#: The decisions that give a value (an ANSWER).
_ANSWERING = frozenset({"confirm", "correct", "provide_value", "choose_reading"})
#: A label's family: its text before a trailing number (``ZZ-A1`` -> ``zz-a``), the stem holding a letter.
_TRAILING_NUMBER = re.compile(r"^(?P<stem>.*[A-Za-z].*?)[-_ .]?(?P<number>\d+)$")
#: Review I2 (b): stems too generic to make samples a family ("S1"/"S2", "sample 1", "spot 2", "pellet 3" ...).
GENERIC_STEMS = frozenset({"s", "sample", "samples", "spot", "spots", "electrode", "electrodes", "pellet", "pellets",
                           "film", "films", "run", "scan", "point", "position", "pos", "ref", "reference", "std",
                           "standard", "foil", "blank", "test", "no", "nr", "num", "number", "id", "sp", "el", "e", "p"})

KIND_SAME_SAMPLE = "same_sample"
KIND_SIBLING = "sibling_answer"
KIND_EARLIER = "earlier_answer"


def label_family(label: Any) -> str | None:
    """The family of a sample label (its text before a trailing number, case aside), else ``None``."""
    if not isinstance(label, str):
        return None
    m = _TRAILING_NUMBER.match(label.strip())
    if not m:
        return None
    stem = m.group("stem").casefold().rstrip("-_ .")
    if len(re.sub(r"[^a-z]", "", stem)) < 2 or stem in GENERIC_STEMS:
        return None  # review I2 (b): one letter, or a generic word, is no family
    if B.reads_as_chemistry(label.strip()):
        return None  # review I2 (b): Co3O4 / Co3O5: the digits of a formula are a stoichiometry, not a number
    return stem


def substitute_label(value: Any, source_label: str | None, target_label: str | None) -> Any:
    """``value`` with the source sample's own label, written as a whole token, replaced by the target's."""
    if not (isinstance(value, str) and source_label and target_label) or source_label == target_label:
        return value
    # review minor 2: "ZZ1.5 wt%" names no "ZZ1" (a decimal point and a digit go on with the token)
    pattern = re.compile(rf"(?<![A-Za-z0-9]){re.escape(source_label)}(?![A-Za-z0-9]|\.\d)", re.IGNORECASE)
    return pattern.sub(lambda _m: target_label, value)


# --- what one beamtime holds ------------------------------------------------------------------------------------------


def sample_of_run(bundle: Mapping) -> dict[str, str]:
    """``run_id -> sample key``: the stated sample identity of the run's live record group (the sample question's own
    key, the electrode number aside); a run of no live group, or of a group that states no sample, has none."""
    from .questions import _group_sample_identity, live_groups

    out: dict[str, str | None] = {}
    for g in live_groups(bundle):
        key = _group_sample_identity(g)
        for rid in g.get("member_run_ids") or ():
            if rid in out and out[rid] != key:
                out[rid] = None  # a run in two groups that state different samples: no sample
            else:
                out[rid] = key
    return {rid: k for rid, k in out.items() if k is not None}


def sample_role_runs(bundle: Mapping) -> set[str]:
    """Review I2 (a): the runs whose every live record group is a SAMPLE (never a reference, alignment, foil or
    standard): only these give or take a sibling's answer."""
    from .questions import live_groups

    out: set[str] = set()
    other: set[str] = set()
    for g in live_groups(bundle):
        role = g.get("role") or "sample"
        for rid in g.get("member_run_ids") or ():
            (out if role == "sample" else other).add(rid)
    return out - other


def run_labels(bundle: Mapping) -> dict[str, str]:
    """``run_id -> the sample label as its file name writes it`` (``ZZ-A1``), when one is read."""
    seen: dict[str, set[str]] = {}
    for c in bundle.get("candidates") or ():
        rid = c.get("run_id")
        if not rid or c.get("statement_key") != "sample_name":
            continue
        for e in c.get("evidence") or ():
            lit = e.get("literal_value")
            if B._read_from_file_name(e) and isinstance(lit, str) and lit.strip():
                seen.setdefault(rid, set()).add(lit.strip())
    return {rid: next(iter(v)) for rid, v in seen.items() if len(v) == 1}


def _sample_label(runs: Iterable[str], labels: Mapping[str, str], key: str) -> str:
    said = {labels[r] for r in runs if r in labels}
    if len(said) == 1:
        return next(iter(said))
    try:
        return str(json.loads(key).get("sample_name") or key)
    except (ValueError, AttributeError):
        return key


def _evidence_keys(obj: Mapping) -> set[tuple]:
    """The describing lines a candidate rests on (its source and locator), never a file name and never an AI reading."""
    return {(e.get("source_id"), e.get("locator")) for e in obj.get("evidence") or ()
            if isinstance(e, Mapping) and e.get("method") != "ai_interpretation" and not B._read_from_file_name(e)}


def _oid(kind: str, obj: Mapping) -> str:
    return str(obj.get("candidate_id") if kind == "candidate" else obj.get("value_id"))


def _objects(bundle: Mapping, paths: frozenset | set | None = None) -> Iterable[tuple[str, Mapping]]:
    for c in bundle.get("candidates") or ():
        if paths is None or c.get("target_field_path") in paths:
            yield "candidate", c
    for m in bundle.get("missing_values") or ():
        if paths is None or m.get("target_field_path") in paths:
            yield "missing_value", m


def _decision(bundle: Mapping, kind: str, obj: Mapping, decision_of: Mapping, conflict_ids_of: Mapping) -> Mapping | None:
    if kind == "candidate":
        return B.candidate_decision(bundle, obj, decision_of, conflict_ids_of)
    return decision_of.get((kind, _oid(kind, obj)))


def _own_value_is_none(path: str, obj: Mapping, kind: str, ctx: Mapping) -> bool:
    """A candidate whose value is no reading of the field: none at all, or the sample's own label (no material)."""
    if kind != "candidate":
        return True
    value = obj.get("value")
    if value is None:
        return True
    return path.startswith("sample.material.") and B.fill_value_problem(path, value, obj.get("run_id"), ctx) is not None


def _open(bundle: Mapping, kind: str, obj: Mapping, value: Any, ctx: Mapping, decision_of: Mapping,
          conflict_ids_of: Mapping, *, replaceable: frozenset = frozenset()) -> bool:
    """Whether ``obj`` can take the carried ``value``: no decision, no other rule's fill (unless its rule is
    ``replaceable``), no conflict, no value of its own (other than ``value`` itself or the sample's own label), and no
    AI reading or other reading of the field for the run that differs."""
    path = obj.get("target_field_path")
    if _decision(bundle, kind, obj, decision_of, conflict_ids_of) is not None:
        return False
    from .labels import is_label_slot

    if B.is_answer_slot(obj) or is_label_slot(obj):
        return False
    rule = (obj.get("fill") or {}).get("rule_id")
    # 1.28.0 (DEC-107): Claude's anchored knowledge never beats a carried answer: a carry replaces it
    if obj.get("value_state") in B.FILL_STATES and rule not in replaceable and rule != B.FILL_KNOWLEDGE_RULE_ID:
        return False
    if B.is_reviewed_fill(obj):
        return False
    extracted = obj.get("extracted_state") if kind == "candidate" else B.STATE_MISSING
    if extracted not in B._FILLABLE:
        return False
    if kind == "candidate":
        if conflict_ids_of.get(obj.get("candidate_id")):
            return False
        if not _own_value_is_none(path, obj, kind, ctx) and not B._same_fill_value(path, obj.get("value"), value):
            return False
    for proposed in (ctx.get("ai") or {}).get((kind, _oid(kind, obj)), ()):
        if proposed is not None and not B._same_fill_value(path, proposed, value):
            return False  # a reading of this very target says otherwise
    target_of = ctx.get("target_of") or {}
    pools = [(ctx.get("readings_of") or {}).get((obj.get("run_id"), path), ())]
    if obj.get("run_id") is not None:
        pools.append((ctx.get("readings_of") or {}).get((None, path), ()))
    for cid, other in (x for pool in pools for x in pool):
        if cid == obj.get("candidate_id"):
            continue
        mate = target_of.get(("candidate", str(cid))) or {}
        if conflict_ids_of.get(cid) or mate.get("extracted_state") == B.STATE_CONFLICTING:
            return False  # the field is in a conflict for this run (or the beamtime): never carried over it
        if other is None:
            continue
        probe = {"value": other, "run_id": obj.get("run_id")}
        if not _own_value_is_none(path, probe, "candidate", ctx) and not B._same_fill_value(path, other, value):
            return False  # another reading of the field for this run differs
    if path not in (ctx.get("writable") or ()) or B.value_problem(path, value) is not None:
        return False
    if path == "context.electrochemistry.electrolyte.name" and B.fill_value_problem(path, value, None, ctx):
        return False
    return True


def _bare_label(path: str, value: Any, run_id: str, ctx: Mapping) -> bool:
    """Review I2 (c): a material value that is, as a whole, the run's own sample label or code (``ZZ2`` for ZZ2): the
    5a label-as-material refusal (``bundle.fill_value_problem``) for a value that is ONLY the label. A value that names
    the label among other words ("ZzTestCat beads (ZZ2)", the scientist's own wording carried with the label swapped)
    is kept."""
    from .reading_tie import label_key

    if not (path.startswith("sample.material.") and isinstance(value, str)):
        return False
    return bool(label_key(value)) and label_key(value) in B.sample_labels(run_id, ctx)


def _decided_by(d: Mapping) -> str | None:
    name = (d.get("decided_by") or {}).get("name")
    return name if isinstance(name, str) and name.strip() else None


def _sources(bundle: Mapping, decision_of: Mapping, conflict_ids_of: Mapping,
             sample_of: Mapping[str, str]) -> dict[tuple[str, str], list[dict]]:
    """``(sample key, path) -> [source]``: every value a run of the sample holds for a sample-level field — a
    scientist's answer (a confirming decision with a value), or another rule's fill or guess (a carried value never)."""
    out: dict[tuple[str, str], list[dict]] = {}
    for kind, obj in _objects(bundle, SAMPLE_CARRY_FIELDS):
        rid = obj.get("run_id")
        key = sample_of.get(rid) if rid else None
        if key is None:
            continue
        path = obj["target_field_path"]
        if not (obj.get("eligibility_for_official_record") or {}).get("eligible"):
            continue  # a value its own record cannot take (an answer asked again, one with no write route) carries nothing
        d = _decision(bundle, kind, obj, decision_of, conflict_ids_of)
        src: dict[str, Any] = {"target": f"{kind}:{_oid(kind, obj)}", "run_id": rid}
        if d is not None:
            if d.get("decision") not in _ANSWERING:
                continue
            value = B.final_value(obj.get("value") if kind == "candidate" else None, d, obj.get("readings"))
            if value is None:
                continue
            src.update(source="answer", value=value, decision_id=d.get("decision_id"), by=_decided_by(d))
        else:
            rule = (obj.get("fill") or {}).get("rule_id")
            if rule is None or rule in B.CARRY_RULES or rule == B.FILL_KNOWLEDGE_RULE_ID:
                continue  # 1.28.0: knowledge is never carried (each value's own anchor is checked)
            if obj.get("value_state") not in B.FILL_STATES and not B.is_reviewed_fill(obj):
                continue
            src.update(source="guess" if obj.get("value_state") == B.STATE_GUESSED else "fill",
                       value=B.fill_value(obj), rule_id=rule)
            if B.is_reviewed_fill(obj):
                src["source"] = "review"
        out.setdefault((key, path), []).append(src)
    return out


def _one_value(path: str, sources: Sequence[Mapping]) -> bool:
    first = sources[0]["value"]
    return all(B._same_fill_value(path, s["value"], first) for s in sources[1:])


def _representative(sources: Sequence[Mapping]) -> Mapping:
    """The source a carried value names: an answer before a fill, then the first by target."""
    order = {"answer": 0, "review": 1, "fill": 2, "guess": 3}
    return sorted(sources, key=lambda s: (order.get(s["source"], 9), s["target"]))[0]


def _carried(kind: str, src: Mapping, sample: str, **more: Any) -> dict:
    out = {"kind": kind, "source": src["source"], "from_target": src["target"], "from_run_id": src["run_id"],
           "sample": sample}
    for k in ("decision_id", "rule_id", "by"):
        if src.get(k) is not None:
            out[k] = src[k]
    out.update({k: v for k, v in more.items() if v is not None})
    return out


def carry_fills(bundle: Mapping, ctx: Mapping, decision_of: Mapping,
                conflict_ids_of: Mapping) -> dict[tuple[str, str], tuple[Mapping, tuple]]:
    """``{(kind, id): (obj, fill)}`` for every value a carry rule fills NOW, ``fill`` the 5-tuple
    ``(rule id, value, (), (), carried_from)`` ``bundle._set_fill`` stores. Read from the bundle as derived by every other
    rule (``bundle.apply_derivations`` calls it after them)."""
    out: dict[tuple[str, str], tuple[Mapping, tuple]] = {}
    sample_of = sample_of_run(bundle)
    if sample_of:
        _same_sample(bundle, ctx, decision_of, conflict_ids_of, sample_of, out)
    _earlier(bundle, ctx, decision_of, conflict_ids_of, out)
    return out


def _same_sample(bundle: Mapping, ctx: Mapping, decision_of: Mapping, conflict_ids_of: Mapping,
                 sample_of: Mapping[str, str], out: dict) -> None:
    labels = run_labels(bundle)
    runs_of: dict[str, list[str]] = {}
    for rid, key in sample_of.items():
        runs_of.setdefault(key, []).append(rid)
    label_of = {key: _sample_label(runs, labels, key) for key, runs in runs_of.items()}
    sources = _sources(bundle, decision_of, conflict_ids_of, sample_of)
    targets: dict[tuple[str, str], list[tuple[str, Mapping]]] = {}
    for kind, obj in _objects(bundle, SAMPLE_CARRY_FIELDS):
        key = sample_of.get(obj.get("run_id")) if obj.get("run_id") else None
        if key is not None:
            targets.setdefault((key, obj["target_field_path"]), []).append((kind, obj))
    # 1. within the sample
    for (key, path), srcs in sorted(sources.items()):
        if not _one_value(path, srcs):
            continue  # the sample's own values differ: each run keeps its own, nothing is carried
        src = _representative(srcs)
        for kind, obj in targets.get((key, path), ()):
            if _open(bundle, kind, obj, src["value"], ctx, decision_of, conflict_ids_of):
                out[(kind, _oid(kind, obj))] = (obj, (B.FILL_SAME_SAMPLE_RULE_ID, src["value"], (), (),
                                                      _carried(KIND_SAME_SAMPLE, src, label_of[key])))
    # 2. to sibling samples: an ANSWER only, to a sample with no value of its own for the field
    answered: dict[str, list[tuple[str, Mapping]]] = {}
    for (key, path), srcs in sources.items():
        answers = [s for s in srcs if s["source"] == "answer"]
        if answers and _one_value(path, srcs):
            answered.setdefault(path, []).append((key, _representative(answers)))
    samples = sample_role_runs(bundle)
    sample_keys = {key for key, runs in runs_of.items() if set(runs) <= samples}
    answered = {path: [(k, src) for k, src in given if k in sample_keys] for path, given in answered.items()}
    for path, given in sorted(answered.items()):
        evidence = {key: set().union(*(_evidence_keys(o) for k, o in targets.get((key, path), ()) if k == "candidate"))
                    for key in runs_of}
        for key in sorted(runs_of):
            if key not in sample_keys:
                continue  # review I2 (a): a reference, alignment or standard is never offered a sample's answer
            if (key, path) in sources:
                continue  # the sample has a value of its own (it is carried within it, or kept)
            mine = targets.get((key, path)) or []
            if not mine:
                continue
            offers = []
            for skey, src in given:
                if skey == key:
                    continue
                same_line = bool(evidence[skey]) and bool(evidence[key]) and evidence[key] <= evidence[skey]
                fam_s, fam_t = label_family(label_of[skey]), label_family(label_of[key])
                same_family = (not evidence[key] and fam_s is not None and fam_s == fam_t
                               and label_of[skey].casefold() != label_of[key].casefold())
                if not (same_line or same_family):
                    continue
                value = substitute_label(src["value"], label_of[skey], label_of[key])
                if any(_bare_label(path, value, rid, ctx) for rid in runs_of[key]):
                    continue  # review I2 (c): a bare label ("ZZ1") is no material, so "ZZ2" is never offered
                offers.append((label_of[skey], src, value, "same_line" if same_line else "label_family"))
            if not offers:
                continue
            first = sorted(offers, key=lambda o: (o[0], o[1]["target"]))[0]
            if not all(B._same_fill_value(path, o[2], first[2]) for o in offers):
                continue  # two siblings' answers would give it different values: asked
            fills = [(kind, obj) for kind, obj in mine
                     if _open(bundle, kind, obj, first[2], ctx, decision_of, conflict_ids_of)]
            if len(fills) != len(mine):
                continue  # one of its runs holds something of its own: the sample is asked as a whole
            for kind, obj in fills:
                out[(kind, _oid(kind, obj))] = (obj, (B.FILL_SIBLING_ANSWER_RULE_ID, first[2], (), (),
                                                      _carried(KIND_SIBLING, first[1], first[0], basis=first[3],
                                                               to_sample=label_of[key])))


def _earlier(bundle: Mapping, ctx: Mapping, decision_of: Mapping, conflict_ids_of: Mapping, out: dict) -> None:
    section = bundle.get(B.EARLIER_ANSWERS_KEY)
    entries = (section or {}).get("entries") if isinstance(section, Mapping) else None
    if not entries:
        return
    from . import answer_memory as AM

    fields = {e.get("field") for e in entries if isinstance(e, Mapping)}
    actx = AM.Context(bundle, read_fills=True)
    surname = ((ctx.get("group") or {}).get("surname") or (B.folder_pi(bundle) or {}).get("surname"))
    by_field: dict[str, list[Mapping]] = {}
    for e in entries:
        by_field.setdefault(e.get("field"), []).append(e)
    for kind, obj in _objects(bundle, fields):
        key = (kind, _oid(kind, obj))
        if key in out:
            continue  # this beamtime's own answers come first
        path = obj["target_field_path"]
        rid = obj.get("run_id")
        hints = AM.earlier_answers_for(by_field.get(path) or (), actx, path, [[rid] if rid else []])
        if len(hints) != 1:
            continue  # none, or earlier answers that disagree: asked, with them as hints
        h = hints[0]
        value = h["value"]
        replaceable = frozenset()
        if (path == B.GROUP_FILL_PATH and surname and isinstance(value, str)
                and re.search(rf"(?i)(?<![\w]){re.escape(surname)}(?![\w])", value)):
            replaceable = frozenset({B.FILL_GROUP_RULE_ID})  # the same PI, named in full by the earlier answer
        if not _open(bundle, kind, obj, value, ctx, decision_of, conflict_ids_of, replaceable=replaceable):
            continue
        out[key] = (obj, (B.FILL_EARLIER_ANSWER_RULE_ID, value, (), (),
                          {"kind": KIND_EARLIER, "source": "earlier_answer", "entry_id": h.get("entry_id"),
                           "beamtime": h.get("beamtime"), "decided_utc": h.get("decided_utc"), "date": h.get("date"),
                           "by": h.get("by"), "matched_on": h.get("matched_on")}))


# --- the answer memory's entries a bundle keeps (written by every write) -----------------------------------------------


def drop_earlier_answers_when_off(bundle: dict) -> bool:
    """Review minor 1: a READ of a bundle that keeps earlier answers while the memory is now OFF drops them IN MEMORY
    and re-derives, so nothing read (the review, the page, an export) fills from them; the next write removes them on
    disk. ``True`` when it dropped them."""
    if B.EARLIER_ANSWERS_KEY not in bundle:
        return False
    from . import answer_memory as AM

    if AM.memory_on():
        return False
    bundle.pop(B.EARLIER_ANSWERS_KEY, None)
    if B.fills_apply(bundle) and isinstance(bundle.get("candidates"), list):
        B.apply_derivations(bundle)
    return True


def refresh_earlier_answers(bundle: dict) -> bool:
    """Keep in ``bundle`` the answer memory's entries that match it (:data:`bundle.EARLIER_ANSWERS_KEY`), or remove the
    section when the memory is off (or nothing matches). ``True`` when the section changed (the caller re-derives)."""
    from . import answer_memory as AM

    entries = AM.active_entries()
    selected = AM.matching_entries(bundle, entries) if entries else []
    old = bundle.get(B.EARLIER_ANSWERS_KEY)
    if not selected:
        if old is None:
            return False
        bundle.pop(B.EARLIER_ANSWERS_KEY, None)
        return True
    new = {"statement": EARLIER_STATEMENT, "entries": selected}
    if old == new:
        return False
    bundle[B.EARLIER_ANSWERS_KEY] = new
    return True


EARLIER_STATEMENT = ("Answers the scientist confirmed on earlier beamtimes, from the answer memory on this computer, whose "
                     "scope matches this beamtime; each fills a value yellow (isaac.fill.earlier_answer.v1) where "
                     "nothing in this beamtime does. Refreshed by every write; removed while the memory is off.")


# --- in words ----------------------------------------------------------------------------------------------------------


def source_words(carried: Mapping | None) -> str | None:
    """Where a carried value came from, said to the scientist: "from your answer for sample ZZ-A1", "from beamtime
    <folder>, 3 Nov 2026"."""
    if not isinstance(carried, Mapping):
        return None
    kind = carried.get("kind")
    sample = carried.get("sample")
    if kind == KIND_EARLIER:
        who = f", answered by {carried['by']}" if carried.get("by") else ""
        return f"from beamtime {carried.get('beamtime')}, {carried.get('date') or carried.get('decided_utc')}{who}"
    if kind == KIND_SIBLING:
        return f"from your answer for sample {sample}"
    src = carried.get("source")
    if src == "answer":
        return f"from your answer for another measurement of sample {sample}"
    if src == "review":
        return f"from a value you reviewed for another measurement of sample {sample}"
    if src == "guess":
        return f"from my guess for another measurement of sample {sample}"
    return f"from what the files give for another measurement of sample {sample}"


def carried_of(obj: Mapping) -> Mapping | None:
    """The ``carried_from`` block of a carried value, else ``None``."""
    fill = obj.get("fill")
    return fill.get(B.CARRIED_FROM_KEY) if isinstance(fill, Mapping) else None


def carried_counts(bundle: Mapping) -> dict[str, int]:
    """How many values each carry rule fills now (not yet confirmed): ``{same_sample, sibling_answer, earlier_answer}``."""
    out = {KIND_SAME_SAMPLE: 0, KIND_SIBLING: 0, KIND_EARLIER: 0}
    for _kind, obj in _objects(bundle):
        c = carried_of(obj)
        if c and obj.get("value_state") in B.FILL_STATES and c.get("kind") in out:
            out[c["kind"]] += 1
    return out
