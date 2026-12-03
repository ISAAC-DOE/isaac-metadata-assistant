"""``isaac import`` and ``isaac bundle`` — the local-first CLI (slice LOCAL-1).

Runs on a scientist's own machine with NO server and NO database. The reading is
:func:`isaac_api.historical_import.read_local_archive` — the hosted site's own
reconstruction chain, not a second parser — and the output is an ISAAC Local Import
Bundle (``docs/local-import-bundle-contract.md``), which is NOT an official record.

COMMANDS
========

``isaac import <folder-or-zip> --out <dir> [--profile auto|<id>] [--force] [--record-local-root]``
    Read the folder or ZIP and write the bundle directory:
    ``bundle.json`` (the full, validated v1 bundle), ``summary.md`` (compact,
    scientist-readable), ``runs.json``, ``conflicts.json``, ``questions.json``,
    ``unread_files.json`` and ``reading.full.json`` (the raw engine state, for lookup).
    Refuses a non-empty ``--out`` unless ``--force`` (which overwrites ONLY those seven
    files and deletes nothing). Refuses an ``--out`` inside the folder being read.
    The local path is never written into the bundle unless ``--record-local-root``.

``isaac bundle list <dir> runs|conflicts|candidates|questions|unread|groups|merge-candidates|processed-outputs|processing-results|athena-merges|scan-notes [--limit N] [--offset M] [--state S]``
    A bounded page as JSON, with ``total`` and how many were omitted before and after.
    Never truncates silently. ``processing-results``: one compact row per result (id, group, verdict,
    applicability, key QC flags and metrics, a ``scans`` line saying which scans were used, plot path, Athena
    agreement, state); an Athena project in ``unread`` is marked ``athena_project`` and ``athena_note`` says once that none is ever read,
    and the files a run reader kept unopened (companions) are counted in ``not_listed`` and listed with ``--all``;
    ``--state`` filters it
    by state as it filters ``candidates`` by value_state. ``groups`` and ``runs`` print one row per line: a
    ``groups`` row carries up to three member file stems (``files``, ``files_more``), ``scans``, ``reader`` and,
    when the group can never export as it stands, ``cannot_export_reason`` (``no_scans`` or
    ``processing_not_applicable:<code>``, counted over the whole list in ``cannot_export``); a ``runs`` row
    carries the run's file ``stem`` (and ``path`` when two runs share a stem).

``isaac bundle show <dir> run|conflict|candidate|source|question <id>``
    One object as JSON. ``processing-result <result_id> [--full]``: one processing result, compact (QC, flags,
    steps' outcomes, Athena comparison and every Athena version with its id; lists are counted, not printed), its
    ``scan_selection`` proposal (status, stable window, observations, each scan with a remark: proposal, reasons,
    sentence) and its ``scientist_quick_merges`` (a rough reference: file, match, verdict, assumptions, key metrics);
    ``--full`` adds every scan row and the metrics.

``isaac bundle check <dir>``
    Re-validate the bundle against v1: schema, bounds, references, and the state rule.

``isaac bundle status <dir> [--json]``
    Where the import stands, in about seven plain lines (``status.py``): who, consent, runs and groups, records
    exportable at the last validate, open questions, the last processing, and what to do next. Reads only.

``isaac bundle consent <dir> --by "<name>" [--withdraw] [--note TEXT]``
    Record the scientist's answer to whether Claude may read this beamtime's files (1.17.0 ``consents``), so a later
    session reads it with ``bundle status`` instead of asking again.

A COMMAND THAT ONLY READS NEVER WRITES ``bundle.json`` (1.17.0): the parser values it prints are recorded in
``exposures.pending.jsonl`` beside it and folded in by the next write (``mutations.record_exposures``).

``isaac bundle propose-terms <dir> [--out FILE] [--force | --merge]``
    Values outside a fixed list (the vendored schema's enum or the portal vocabulary
    snapshot's list), grouped by field with counts and file/locator citations, and one
    draft per term in the website's portal-payload format. Sent nowhere; each draft needs
    a description written by a person. Records an exposure for every parser value shown.

LOCAL-2 (``docs/local-import-bundle-contract.md`` §9-§12): ``annotate`` (AI reading; ``--target``
never above needs_review, ``--from-readings`` kept with its quote check, which can fill under a reading rule, 1.19.0;
``--blind`` honoured only before exposure), ``decide``
(identity ``local_unverified``; ``--orcid`` is a claimed credit value), ``crosscheck-plan``,
``excerpt``, ``reveal`` (records an exposure), ``build-records``, ``validate``,
``export`` and ``upload --dry-run``. Every mutation re-derives, re-validates and writes
atomically under a lock, or writes nothing.

``isaac bundle site export <dir> --out <folder> [--suggestions FILE] [--include optional|deferred|approvals] [--site-template <folder>]``
and ``isaac bundle site import <dir> <answers.json> --site-data <site-data.json> [--apply]``: the question
site (``question_site``, ``question_site_import``; ``docs/question-site-contract.md``). The export writes the open
questions as plain cards outside every git working tree; the import reads the site's answers back as ``bundle decide``
calls, a preview unless ``--apply``.

``isaac bundle annotate <dir> --from-readings <findings.json> --model M [--root <folder>] [--apply]`` and
``isaac bundle check-readings <dir> <findings.json> [--root <folder>]``: every finding's quote is checked against
the file it cites under the imported folder (``reading_check``); a finding whose quote is not found, whose run
reference names no run, or whose value is off its field's list is never recorded. ``scan_note`` findings become
scan notes (1.12.0, ``scan_notes``), listed by ``bundle list <dir> scan-notes`` and shown on ``bundle show <dir> run``.
``check-readings`` exits 1 when any quote was not found.

EXIT CODES
==========

====  ===========================================================================
 0    success (``check``: the bundle meets v1)
 1    ``check``: the bundle does NOT meet v1 (errors printed)
 2    usage error (bad arguments, unknown profile)
 3    input refused: not found, not a folder or ZIP, a symbolic link, unreadable
 4    output refused: ``--out`` not empty (no ``--force``), is a file, or is inside
      the source folder
 5    bounds exceeded, or the built bundle failed its own validation — nothing written
 6    not found: no bundle at ``<dir>``, or no object with that id
 1    (also) ``validate``/``export``: some draft is not exportable / was not exported. ``export`` exits 1
      even when it WROTE some records: its reply's ``outcome`` says "N record(s) ready (U unchanged since their export, W written), refused M group(s)"
====  ===========================================================================

NOTHING IS EXECUTED. Macros and scripts in the archive are read as text by the
``bl15`` readers; no source is run, imported, or opened by any other program.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Sequence

EXIT_OK = 0
EXIT_INVALID = 1
EXIT_USAGE = 2
EXIT_INPUT_REFUSED = 3
EXIT_OUTPUT_REFUSED = 4
EXIT_BOUNDS = 5
EXIT_NOT_FOUND = 6

#: The files ``isaac import`` writes, and the only ones ``--force`` overwrites.
BUNDLE_FILES = (
    "bundle.json",
    "summary.md",
    "runs.json",
    "conflicts.json",
    "questions.json",
    "unread_files.json",
    "reading.full.json",
)

LIST_KINDS = ("runs", "conflicts", "candidates", "questions", "unread", "groups", "merge-candidates", "processed-outputs",
              "processing-results", "athena-merges", "scan-notes")
SHOW_KINDS = ("run", "conflict", "candidate", "source", "question", "group", "merge-candidate", "processed-output",
              "processing-result")
DEFAULT_LIMIT = 20
MAX_LIMIT = 200
#: The target size of summary.md (bytes). Sections are windowed to stay near it.
SUMMARY_TARGET_BYTES = 6_000
_SUMMARY_RUN_ROWS = 25
_SUMMARY_LIST_ROWS = 10
#: Files of one folder with one reason that summary.md's "Unread files" prints as ONE line with a count.
_SUMMARY_COLLAPSE_FILES = 3
_LOCAL_SOURCE_ID = "local-source"


def _now_utc() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _err(message: str) -> None:
    print(message, file=sys.stderr)


def _isaac_commit() -> str | None:
    """The checkout's HEAD commit, read from ``.git`` files. ``None`` if not derivable.

    No subprocess: reading three small files is enough, and a missing or unusual
    ``.git`` simply yields ``None`` rather than a guess.
    """
    try:
        from .. import workspace as ws

        git = ws.REPO_ROOT / ".git"
        if git.is_file():  # a worktree: "gitdir: <path>"
            text = git.read_text(encoding="utf-8").strip()
            if not text.startswith("gitdir:"):
                return None
            git = (git.parent / text.split(":", 1)[1].strip()).resolve()
        head = (git / "HEAD").read_text(encoding="utf-8").strip()
        if not head.startswith("ref:"):
            sha = head
        else:
            ref = head.split(":", 1)[1].strip()
            common = git
            commondir = git / "commondir"
            if commondir.is_file():
                common = (git / commondir.read_text(encoding="utf-8").strip()).resolve()
            sha = None
            for base in (git, common):
                candidate = base / ref
                if candidate.is_file():
                    sha = candidate.read_text(encoding="utf-8").strip()
                    break
            if sha is None:
                packed = common / "packed-refs"
                if packed.is_file():
                    for line in packed.read_text(encoding="utf-8").splitlines():
                        parts = line.strip().split(" ")
                        if len(parts) == 2 and parts[1] == ref:
                            sha = parts[0]
                            break
        if sha and len(sha) >= 7 and all(ch in "0123456789abcdef" for ch in sha):
            return sha
    except (OSError, ValueError):
        return None
    return None


def _rules_for_profile(profile: str) -> tuple[list, str] | None:
    """``(rules, recorded request)`` for ``--profile``; ``None`` for an unknown id."""
    from ..bl15 import profiles as prof

    if profile == "auto":
        return [], "auto"
    registered = prof.profile_for(profile)
    if registered is None:
        return None
    if registered.profile_id == prof.DEFAULT_PROFILE_ID:
        # Explicitly naming the build default reads exactly as `auto` does; no binding
        # is minted, so the reading is byte-identical to the server's default.
        return [], f"{registered.profile_id} (the build default; read as auto)"
    from .. import convention_rules as cr

    rule = cr.new_rule(
        rule_id="local-cli-profile",
        kind=cr.KIND_PROFILE_BINDING,
        scope=cr.SCOPE_IMPORT,
        body={"profile_id": registered.profile_id, "profile_version": registered.profile_version},
        selector={},
        confirmed_utc=_now_utc(),
        existing=[],
        import_id="local",
    )
    return [rule], f"{registered.profile_id} v{registered.profile_version} (requested on the command line)"


def _is_within(child: Path, parent: Path) -> bool:
    try:
        child.resolve().relative_to(parent.resolve())
        return True
    except ValueError:
        return False


def _atomic_write(path: Path, data: bytes) -> None:
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
        # mkstemp creates 0600; a bundle is an ordinary readable file (review minor).
        os.chmod(tmp, 0o644)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _json_bytes(obj: Any) -> bytes:
    return (json.dumps(obj, indent=1, ensure_ascii=False) + "\n").encode("utf-8")


# --- summary.md -------------------------------------------------------------------------


def _clip(text: Any, n: int = 80) -> str:
    s = "" if text is None else str(text)
    s = s.replace("|", "/").replace("\n", " ")
    return s if len(s) <= n else s[: n - 1] + "…"


def render_summary(bundle: Mapping) -> str:
    """The compact, scientist-readable summary. Windowed sections, every window counted."""
    from . import bundle as B

    counts = bundle["counts"]
    root = bundle["source_root"]
    readiness = bundle["readiness"]
    lines: list[str] = []
    add = lines.append
    add(f"# ISAAC import summary: {_clip(root['label'], 60)}")
    add("")
    decisions = list(bundle.get("scientist_decisions") or ())
    add("> **This is not a validated official ISAAC record.** It is what the deterministic")
    if decisions:
        add("> readers extracted from your files, with the evidence for each value, and the")
        add(f"> {len(decisions)} decision(s) a scientist has recorded since (see Counts). A value is confirmed only")
        add("> where one of those decisions says so, and nothing here has been checked against the")
        add("> official ISAAC schema (`isaac bundle validate` does that).")
    else:
        add("> readers extracted from your files, with the evidence for each value. Nothing")
        add("> here is confirmed by a scientist, and nothing has been checked against the")
        add("> official ISAAC schema.")
    add("")
    add(
        f"Bundle `{bundle['bundle_id']}` · {bundle['created_utc']} · "
        f"{bundle['format']} {bundle['format_version']} · {root['kind']}"
    )
    for u in bundle.get("format_upgrades") or ():
        add("")
        add(f"> **Bundle {u['statement']}** (by a {u['derived_by_format_version']} build, {u['upgraded_utc']}).")
    clock = B.clock_zone_status(bundle)
    if clock is not None:
        add("")
        if clock["zone"] is None:
            add(f"Instrument clock time zone: **not stated** — {clock['start_time_candidates']} scan start time(s) are "
                "local clock times with no zone and stay out of the record until a scientist states the zone "
                "(`--target experiment --decision set_clock_time_zone`). None is assumed.")
        else:
            add(f"Instrument clock time zone: **{clock['zone']}** (decision {clock['zone_decision_id']}), applied to "
                f"{clock['start_time_candidates']} scan start time(s).")
        if clock["confirmations_no_longer_counting"]:
            add(f"> **{clock['confirmations_no_longer_counting']} start-time confirmation(s) no longer count**: the clock "
                "time zone changed after they were confirmed. Confirm again: "
                + ", ".join(clock["candidate_ids_to_confirm_again"][:20]) + ".")
    add("")
    add("## Counts")
    add("")
    unread = bundle["unread_files"]
    athena = [u for u in unread if _is_athena_project(u)]
    add(
        f"- Files: {counts['sources']} inventoried, {counts['unread_files']} unread or refused"
        + (f" (walk stopped: {root['truncated_reason']})" if root.get("truncated_reason") else "")
    )
    if athena:
        add(f"  - {_athena_listed_only(len(athena))} (the import has no reader for them, so they stay in the unread count)")
    if n_kept := len(B.files_not_opened(bundle)):
        add(f"  - {_not_opened_text(n_kept)}, not counted as unread: `isaac bundle list <dir> unread --all` lists them")
    add(
        f"- Runs: {counts['runs']} ({counts['runs_sharing_a_legacy_number']} share a legacy "
        f"number with another run; all are kept)"
    )
    quick = [p for p in bundle.get("processed_outputs") or [] if B.is_engine_classified(p)]
    folder = [p for p in bundle.get("processed_outputs") or [] if B.is_quick_merge(p) and not B.is_engine_classified(p)]
    pos = [p for p in bundle.get("processed_outputs") or [] if not B.is_quick_merge(p)]
    if pos:
        n_files = sum(len(p["files"]) for p in pos)
        linked = sum(1 for p in pos if p["proposed_links"])
        assumed = sum(1 for p in pos for link in p["proposed_links"] if link.get("assumption"))
        add(
            f"- {_processed_files_text(n_files)} from the scientists (Athena/Demeter), kept as reference "
            f"results, not records ({len(pos)} output(s) by name; {linked} with a proposed link to a run "
            f"by the name rule (same name, or same name plus a selection of that run's own scans), "
            f"{len(pos) - linked} unlinked"
            + (f"; {assumed} of them assume scans are numbered 1..N because the run states no scan index" if assumed else "")
            + "). Not counted as runs; no question is asked about them."
        )
    if quick:
        add(f"- {_quick_merges_text(quick)}")
    if folder:
        add(f"- {_merge_folder_text(folder)}")
    add(
        f"- Values: {counts['candidates']} — {counts['candidate_extracted']} extracted, "
        f"{counts['needs_review']} need review, {counts['conflicting_candidates']} conflicting, "
        f"{counts['unmapped']} unmapped (kept as evidence)"
    )
    add(
        f"- Conflicts: {counts['conflicts']}{_conflict_breakdown(bundle)} · Missing values: {counts['missing_values']} "
        f"(nothing defaulted) · Questions: {counts['questions']}"
    )
    if counts.get(B.HEADER_COMMENT_RUNS_NOT_READ):
        add(f"  - {B.header_comment_runs_not_read_text(counts[B.HEADER_COMMENT_RUNS_NOT_READ])}")
    if counts.get(B.NOT_A_CONFLICT_COUNT):
        add(f"  - {B.not_a_conflict_text(counts[B.NOT_A_CONFLICT_COUNT])}")
    add(f"- People named in the sources: {counts['contributors']} (evidence, not the naming profile)")
    groups = bundle.get("record_groups") or []
    if groups or bundle.get("processing_results"):
        # live groups are counted; a merged, rejected or split group is decision history, said apart
        live = [g for g in groups if g["status"] in B.LIVE_GROUP_STATUSES]
        history: dict[str, int] = {}
        for g in groups:
            if g["status"] not in B.LIVE_GROUP_STATUSES:
                history[g["status"]] = history.get(g["status"], 0) + 1
        add(
            f"- Record groups: {len(live)} ({sum(1 for g in live if g['status'] == 'scientist_confirmed')} "
            f"confirmed)"
            + (f" and {len(groups) - len(live)} kept as decision history ("
               + ", ".join(f"{n} {k}" for k, n in sorted(history.items())) + ")" if history else "")
            + f" · processing results: {len(bundle.get('processing_results') or [])}"
        )
    if bundle.get("processing_results"):
        # Counts only. A group the protocol does not apply to is reported apart from the QC
        # verdicts: it was not judged, so it is never counted as a fail.
        from .processing.run import summarize

        for line in summarize(bundle["processing_results"])["lines"]:
            add(f"- Processing: {line}")
    if decisions:
        add(f"- Scientist decisions recorded: {len(decisions)} ({_decision_breakdown(decisions)})")
    add(
        "- This summary shows no parser value except in conflicts, so a blind cross-check "
        "(`isaac bundle crosscheck-plan`) is still possible after reading it."
    )
    add("")

    samples = bundle["samples"]
    if samples:
        add("## Run groups")
        add("")
        for s in samples[:_SUMMARY_LIST_ROWS]:
            # COUNTS ONLY, never the readings themselves: summary.md is read before any
            # blind cross-check, so it must not show a non-conflicting parser value.
            # Runs whose file names carry no group token are in no file-name group: said so, never "group None".
            add(
                (f"- group {s['group_token']}: " if s["group_token"] is not None else "- not in a file-name group: ")
                + f"{len(s['run_ids'])} runs "
                f"({', '.join(s['run_ids'][:6])}{'…' if len(s['run_ids']) > 6 else ''}); "
                f"{len(s['sample_name_readings'])} distinct sample-name reading(s)"
            )
        if len(samples) > _SUMMARY_LIST_ROWS:
            add(f"- … {len(samples) - _SUMMARY_LIST_ROWS} more groups")
        add("")

    runs = bundle["runs"]
    add("## Runs")
    add("")
    add("| Run | Legacy | Scans | Conflicts | Flag |")
    add("|---|---|---|---|---|")
    for r in runs[:_SUMMARY_RUN_ROWS]:
        flag = "shares legacy no." if r["legacy_number_shared"] else ""
        if not r["run_candidate"]:
            said = (r.get("other_relationships") or {}).get("not_a_measurement") or {}
            flag = (flag + "; " if flag else "") + "not a run (" + _clip(said.get("role") or r["source_type"], 20) + ")"
        add(
            f"| {r['run_id']} | {r['legacy_number'] if r['legacy_number'] is not None else '—'} "
            f"| {r['scan_count']} | {len(r['conflict_ids'])} | {flag} |"
        )
    if len(runs) > _SUMMARY_RUN_ROWS:
        add(f"\n{len(runs) - _SUMMARY_RUN_ROWS} more runs: `isaac bundle list <dir> runs --offset {_SUMMARY_RUN_ROWS}`")
    add("")

    add("## Needs review")
    add("")
    conflicts = bundle["conflicts"]
    for cf in conflicts[:_SUMMARY_LIST_ROWS]:
        where = ",".join(cf["run_ids"]) or "beamtime"
        add(f"- {cf['conflict_id']} ({where}): {_clip(cf['kind'], 40)} — {len(cf['readings'])} readings kept")
    if len(conflicts) > _SUMMARY_LIST_ROWS:
        add(f"- … {len(conflicts) - _SUMMARY_LIST_ROWS} more conflicts: `isaac bundle list <dir> conflicts`")
    by_target: dict[str, int] = {}
    for c in bundle["candidates"]:
        if c["value_state"] == "needs_review" and c["target_field_path"]:
            by_target[c["target_field_path"]] = by_target.get(c["target_field_path"], 0) + 1
    ordered = sorted(by_target.items(), key=lambda kv: (-kv[1], kv[0]))
    for path, n in ordered[:_SUMMARY_LIST_ROWS]:
        add(f"- `{path}`: {n} value(s) need review")
    if len(ordered) > _SUMMARY_LIST_ROWS:
        add(f"- … {len(ordered) - _SUMMARY_LIST_ROWS} more fields: `isaac bundle list <dir> questions`")
    add("")

    add("## Unread files")
    add("")
    if not unread:
        add("Every inventoried file had a reader.")
    if n_kept:
        add(f"- Not counted here: {_not_opened_text(n_kept)}; a run reader claimed them, so they are not unread "
            "(`isaac bundle list <dir> unread --all` lists them).")
    if athena:
        # an Athena project is listed, never read: said once here
        add(f"- {_athena_listed_only(len(athena))} (`isaac bundle list <dir> unread` lists each).")
    others = [u for u in unread if not _is_athena_project(u)]
    # one line per FOLDER and reason, with the number of files: ten files of one folder that no reader reads
    # are one finding, not ten identical lines
    by_folder: dict[tuple[str, str], list[str]] = {}
    for u in others:
        path = str(u["relative_path"] or "")
        folder, _, name = path.rpartition("/")
        by_folder.setdefault((folder, str(u["reason_code"])), []).append(name or "(name withheld)")
    # (one or two files stay as lines of their own: a name is more use than a count)
    lines_for: list[tuple[str, list[str]]] = []
    for (folder, reason), names in by_folder.items():
        if len(names) < _SUMMARY_COLLAPSE_FILES:
            lines_for += [((folder, reason), [n]) for n in names]
        else:
            lines_for.append(((folder, reason), names))
    shown = lines_for[:_SUMMARY_LIST_ROWS]
    for (folder, reason), names in shown:
        if len(names) == 1:
            add(f"- {_clip((folder + '/' if folder else '') + names[0], 60)} — {reason}")
        else:
            # the END of the folder name (the start is the same for every folder of a tree)
            where = (folder if len(folder) <= 70 else "…" + folder[-69:]) + "/" if folder else "(top level)"
            add(f"- {where.replace('|', '/')}: {len(names)} files — {reason}")
    left = len(others) - sum(len(n) for _, n in shown)
    if left > 0:
        add(f"- … {left} more: `isaac bundle list <dir> unread`")
    add("")

    add("## Readiness")
    add("")
    add(
        f"Stage: {readiness['stage']}. Values eligible for an official record: "
        f"{readiness['eligible_value_count']} (scientist-confirmed values, and values a registered rule filled from "
        "the evidence). Official record ready: no."
    )
    add("")
    if decisions or readiness["eligible_value_count"]:
        # the stored next step says no value is confirmed: untrue once a scientist has decided some (or a rule filled some)
        filled = counts.get("filled") or 0
        add(f"{readiness['eligible_value_count']} value(s) are eligible for an official record"
            + (f" ({filled} filled by a rule from the evidence, not asked: they go into the records as inferred, naming "
               "the rule, for the scientist to review at the end; the rest because a scientist decided them)" if filled
               else " because a scientist decided them") + "; "
            f"{counts['needs_review']} still need review and {counts['conflicts']} conflict(s) are listed. This summary describes "
            "the import and the decisions recorded in the bundle. It does not know whether a record has been exported (that is "
            "kept in the folder you exported to, as `isaac-export/index.json`): `isaac bundle build-records` shows each "
            "group's draft, `isaac bundle validate` whether it can export, and `isaac bundle export <dir> --out <folder>` writes the records.")
    else:
        add(readiness["next_step"])
    add("")
    return "\n".join(lines)


def _decision_breakdown(decisions: Sequence[Mapping]) -> str:
    """``2 confirm on record group, 1 approve on processing result`` — what the recorded decisions are, counted."""
    n: dict[tuple[str, str], int] = {}
    for d in decisions:
        key = (str(d.get("decision")), str((d.get("target") or {}).get("kind")).replace("_", " "))
        n[key] = n.get(key, 0) + 1
    return ", ".join(f"{c} {dec} on {kind}" for (dec, kind), c in sorted(n.items(), key=lambda kv: (-kv[1], kv[0])))


def _conflict_breakdown(bundle: Mapping) -> str:
    """Why the conflict count differs from the count of values in the ``conflicting`` state, or ``""`` when it
    does not: a conflict about a value that is still ``needs_review`` (or decided since), or one about files
    rather than one value (the same file name in two folders), is a conflict without a conflicting value."""
    cand = {c["candidate_id"]: c for c in bundle.get("candidates") or ()}
    on_state: dict[str, int] = {}
    about_no_value = 0
    for cf in bundle.get("conflicts") or ():
        c = cand.get(cf.get("candidate_id") or "")
        if c is None:
            about_no_value += 1
        else:
            on_state[c["value_state"]] = on_state.get(c["value_state"], 0) + 1
    conflicting = on_state.pop("conflicting", 0)
    if not on_state and not about_no_value:
        return ""
    values = bundle["counts"]["conflicting_candidates"]
    parts = [f"{conflicting} where the sources disagree on a value" if conflicting == values else
             f"{conflicting} on {values} value(s) the sources disagree about"]
    said = {"needs_review": "that need review (not conflicting)", "scientist_confirmed": "a scientist has decided",
            "rejected": "a scientist rejected"}
    parts += [f"{n} on value(s) {said.get(state, 'in state ' + state)}" for state, n in sorted(on_state.items())]
    if about_no_value:
        parts.append(f"{about_no_value} about files, not one value")
    return " (" + "; ".join(parts) + ")"


def _consolidated(bundle: Mapping) -> dict:
    from . import questions as Q

    return Q.consolidate(bundle)


def section_payloads(bundle: Mapping) -> dict[str, bytes]:
    """The derived files regenerated from ``bundle.json`` on import and on every mutation."""
    return {
        "summary.md": render_summary(bundle).encode("utf-8"),
        "runs.json": _json_bytes({"total": len(bundle["runs"]), "runs": bundle["runs"]}),
        "conflicts.json": _json_bytes({"total": len(bundle["conflicts"]), "conflicts": bundle["conflicts"]}),
        # v2 (LOCAL-4): CONSOLIDATED — asked once, at the right scope, blocking first. The
        # fine-grained v1 list stays in bundle.json, where decisions key on its targets.
        "questions.json": _json_bytes(_consolidated(bundle)),
        "unread_files.json": _json_bytes(
            {"total": len(bundle["unread_files"]), "unread_files": bundle["unread_files"]}
        ),
    }


# --- import ----------------------------------------------------------------------------


def cmd_import(args) -> int:
    from .. import historical_import as hist
    from . import bundle as B

    source = Path(args.path).expanduser()
    out = Path(args.out).expanduser()

    resolved = _rules_for_profile(args.profile)
    if resolved is None:
        from ..bl15 import profiles as prof

        _err(f"Unknown naming profile {args.profile!r}. Registered: auto, {', '.join(sorted(prof.PROFILES))}.")
        return EXIT_USAGE
    rules, profile_request = resolved

    if out.exists() and not out.is_dir():
        _err("--out names a file, not a directory. Nothing was written.")
        return EXIT_OUTPUT_REFUSED
    if out.is_dir() and any(out.iterdir()) and not args.force:
        _err("--out is not empty. Pass --force to overwrite the bundle files in it. Nothing was written.")
        return EXIT_OUTPUT_REFUSED
    if source.is_dir() and not source.is_symlink() and _is_within(out, source):
        _err(
            "--out is inside the folder being read, so the next import would read the bundle "
            "as a source. Choose a directory outside it. Nothing was written."
        )
        return EXIT_OUTPUT_REFUSED

    evidence: dict = {}
    try:
        reading, candidates = hist.read_local_archive(
            source, source_id=_LOCAL_SOURCE_ID, rules=rules, evidence_sink=evidence
        )
    except hist.UnsupportedImport as refusal:
        _err(f"Refused ({refusal.error}): {refusal.message}")
        return EXIT_INPUT_REFUSED
    inventory = reading.inventory or {}
    root_refusals = [r for r in inventory.get("refused") or () if not r.get("archive_path")]
    if not reading.manifest and root_refusals:
        _err(f"Refused ({root_refusals[0].get('reason')}): {root_refusals[0].get('detail')}")
        return EXIT_INPUT_REFUSED

    from .. import __version__

    # GENERIC READERS (LOCAL-3): claim the files the engine did not read. A folder is walked by
    # `collect_all_generic`; a ZIP given as the root by `collect_all_generic_zip`, over the members
    # the engine's own ZIP walk accepts and under the same relative paths (`read_local_archive`
    # has already refused a root that is neither a folder nor a ZIP).
    from .readers import collect_all_generic, collect_all_generic_zip

    engine_read = [
        row["archive_path"]
        for row in reading.reading
        if row.get("parser_id") and row.get("refused_reason") is None
    ]
    try:
        if source.is_dir():
            generic = collect_all_generic(source, skip=engine_read)
        else:
            generic = collect_all_generic_zip(source, skip=engine_read)
    except ValueError as exc:
        _err(f"Refused (generic readers): {exc}")
        return EXIT_INPUT_REFUSED

    try:
        bundle = B.build_bundle(
            reading,
            candidates,
            evidence_by_source=evidence,
            source_kind="folder" if source.is_dir() else "zip",
            created_utc=_now_utc(),
            local_root_hint=str(source.resolve()) if args.record_local_root else None,
            profile_request=profile_request,
            isaac_commit=_isaac_commit(),
            tool_version=__version__,
            generic=generic,
            source_root=source,
        )
    except B.BundleBoundsExceeded as exc:
        _err(f"Bounds exceeded: {exc}")
        return EXIT_BOUNDS
    from .carry_over import refresh_earlier_answers

    if B.fills_apply(bundle) and refresh_earlier_answers(bundle):
        B.apply_derivations(bundle)  # 1.24.0 (DEC-102): the answer memory's matching answers, while it is on
    errors = B.validate_bundle(bundle) + [
        f"json: {p} is not a finite number (NaN or infinity is not standard JSON)" for p in B.new_non_finite_paths(bundle, None)]
    if errors:
        _err("The built bundle failed its own v1 validation; nothing was written:")
        for e in errors[:20]:
            _err(f"  - {e}")
        return EXIT_BOUNDS

    try:
        full = B.full_reading(reading, candidates)
    except B.BundleBoundsExceeded as exc:
        _err(f"Bounds exceeded: {exc}")
        return EXIT_BOUNDS
    payloads = {
        "bundle.json": B.encode(bundle),
        **section_payloads(bundle),
        "reading.full.json": B.encode(full),
    }
    replaced = (out / "bundle.json").is_file()  # --force over an earlier bundle: its answers do not carry over
    out.mkdir(parents=True, exist_ok=True)
    # STAGE EVERY FILE FIRST, then move each into place: a failure while writing leaves
    # --out exactly as it was, and nothing else in --out is ever touched.
    staging = Path(tempfile.mkdtemp(prefix=".isaac-bundle-", dir=str(out.parent)))
    try:
        for name in BUNDLE_FILES:
            _atomic_write(staging / name, payloads[name])
        for name in BUNDLE_FILES:
            os.replace(staging / name, out / name)
    finally:
        shutil.rmtree(staging, ignore_errors=True)

    c = bundle["counts"]
    print(f"Wrote an ISAAC Local Import Bundle to {out}")
    print(
        f"  {c['sources']} files, {c['runs']} runs, {c['candidates']} values "
        f"({c['conflicts']} conflicts{_conflict_breakdown(bundle)}, {c['needs_review']} need review, "
        f"{c['missing_values']} missing, {c['unread_files']} unread file{'s' if c['unread_files'] != 1 else ''})"
    )
    if c.get(B.HEADER_COMMENT_RUNS_NOT_READ):
        print(f"  {B.header_comment_runs_not_read_text(c[B.HEADER_COMMENT_RUNS_NOT_READ])}")
    if n_inner := B.zip_inside_zip_count(bundle):
        print(
            f"  {n_inner} ZIP file{'s' if n_inner != 1 else ''} inside the imported ZIP {'were' if n_inner != 1 else 'was'} "
            f"not opened (a ZIP inside a ZIP is not opened): to read {'their' if n_inner != 1 else 'its'} files, unzip "
            "the imported ZIP and import the unzipped folder instead"
        )
    if replaced:
        # c16-r L1: a re-import is a NEW bundle
        from .records import REIMPORT_CAVEAT

        print(f"  It replaces the bundle that was in {out}: {REIMPORT_CAVEAT}.")
    if n_athena := sum(1 for u in bundle["unread_files"] if _is_athena_project(u)):
        print(f"  {_athena_listed_only(n_athena)}")
    if n_kept := len(B.files_not_opened(bundle)):
        print(f"  {_not_opened_text(n_kept)}, not counted as unread: `isaac bundle list {out} unread --all` lists them")
    n_quick = sum(len(p["files"]) for p in bundle.get("processed_outputs") or [] if B.is_engine_classified(p))
    n_folder = sum(len(p["files"]) for p in bundle.get("processed_outputs") or []
                   if B.is_quick_merge(p) and not B.is_engine_classified(p))
    if c.get("processed_output_files") and c["processed_output_files"] > n_quick + n_folder:
        print(
            f"  {_processed_files_text(c['processed_output_files'] - n_quick - n_folder)} from the scientists (Athena/Demeter), "
            "kept as reference results, not records"
        )
    if n_quick:
        print(f"  {_processed_files_text(n_quick)} the engine reads as processed spectra (the scientists' quick merges), "
              "kept as rough reference results, not records or runs")
    if n_folder:
        print(f"  {_processed_files_text(n_folder)} whose scan title states an average, beside the SPEC acquisitions "
              "(the scientists' averages), kept as rough reference results, not records or runs")
    print("  This is NOT a validated official ISAAC record. Start with summary.md.")
    return EXIT_OK


# --- bundle list / show / check -------------------------------------------------------


def _load(dir_arg: str):
    from . import bundle as B

    path = B.bundle_path(Path(dir_arg).expanduser())
    if not path.is_file():
        _err(f"No bundle.json at {dir_arg}.")
        return None, EXIT_NOT_FOUND
    try:
        bundle = B.load_bundle(path)
    except B.BundleInvalid as exc:
        _err(f"Unreadable bundle: {exc}")
        return None, EXIT_INVALID
    # what `mutations.load` reads (M1, c6-r): an older build's beamtime-wide notes value is held for review
    # IN MEMORY, so list/show agree with `bundle questions` and the web page. A read writes nothing.
    B.hold_beamtime_wide_statements(bundle)
    return bundle, EXIT_OK


def _short(value: Any, n: int = 200) -> Any:
    if isinstance(value, str) and len(value) > n:
        return value[: n - 1] + "…"
    if isinstance(value, (dict, list)):
        text = json.dumps(value, ensure_ascii=False)
        return value if len(text) <= n else text[: n - 1] + "…"
    return value


def _row(kind: str, obj: Mapping, group_status: Mapping | None = None) -> dict:
    if kind == "runs":
        return {
            "run_id": obj["run_id"],
            # the FILE STEM, the name a scientist recognises (a label reorders and drops tokens, and two runs can
            # share one); `annotate --from-readings` takes it, or the run id, to name a run
            "stem": obj.get("stem"),
            "label": obj["label"],
            "legacy_number": obj["legacy_number"],
            "legacy_number_shared": obj["legacy_number_shared"],
            "run_candidate": obj["run_candidate"],
            "scan_count": obj["scan_count"],
            "candidates": len(obj["candidate_ids"]),
            "conflicts": len(obj["conflict_ids"]),
        }
    if kind == "conflicts":
        return {
            "conflict_id": obj["conflict_id"],
            "kind": obj["kind"],
            "subject": _short(obj["subject"], 120),
            "run_ids": obj["run_ids"],
            "readings": len(obj["readings"]),
            "value_state": obj["value_state"],
        }
    if kind == "candidates":
        return {
            "candidate_id": obj["candidate_id"],
            "run_id": obj["run_id"],
            "statement_key": obj["statement_key"],
            "target_field_path": obj["target_field_path"],
            "value_state": obj["value_state"],
            "value": _short(obj["value"]),
            "evidence_total": obj["evidence_total"],
        }
    if kind == "groups":
        # PLAIN FIELDS ONLY — no basis values, so no exposure; `show group` prints those.
        return {
            "group_id": obj["group_id"],
            "status": obj["status"],
            "member_run_ids": list(obj.get("member_run_ids") or [])[:50],
            "members": len(obj["member_run_keys"]),
            "role": obj.get("role"),
            "split_reasons": len(obj.get("split_reasons") or []),
            "conditions_named": sorted((obj.get("basis") or {}).get("conditions") or {})[:20],
        }
    if kind == "merge-candidates":
        # the groups' run labels (file names, no parser value) are added by cmd_bundle_list
        return {
            "merge_candidate_id": obj.get("merge_candidate_id") or obj.get("id"),
            "status": obj.get("status"),
            "group_ids": list(obj.get("group_ids") or [])[:50],
            "reason_code": _mc_reason_code(obj),
            "caution": [c.get("statement") for c in obj.get("caution") or () if isinstance(c, Mapping)],
        }
    if kind == "processed-outputs":
        # what the files state about themselves, and the proposed link; no parser value
        return {
            "processed_output_id": obj["processed_output_id"],
            "label": obj["label"],
            "files": len(obj["files"]),
            "processed_by": sorted({s["literal"] for s in obj["states"]["processed_by"] if s["literal"]})[:10],
            "proposed_link": (obj["proposed_links"] or [None])[0],
            "link_note": (obj["link_note"] or {}).get("code"),
        }
    if kind == "processing-results":
        # COMPACT: what a reviewer needs to pick and decide a result; the full result (inputs, steps,
        # every metric) stays in processing/processing_results.json and `bundle.json`
        from . import bundle as B

        app = obj.get("applicability") or {}
        qc = obj.get("qc") or {}
        failure = obj.get("failure") or {}
        files = (obj.get("outputs") or {}).get("files") or ()
        comparison = obj.get("comparison") or {}
        channel = obj.get("channel_choice") if isinstance(obj.get("channel_choice"), Mapping) else {}
        return {
            "result_id": B.processing_id(obj),
            "group_id": obj.get("group_id"),
            "group_status": (group_status or {}).get(obj.get("group_id")),
            "source": obj.get("source"),
            "state": obj.get("state"),
            "verdict": qc.get("verdict"),
            "qc_reasons": list(qc.get("reasons") or [])[:10],
            "applicability": f"not_applicable:{app.get('reason_code')}" if B.processing_not_applicable(obj) else "applies",
            "failure": (f"{failure.get('code')}: {_short(failure.get('detail'), 120)}" if failure.get("detail") else failure.get("code")) or None,
            "channel": _short(channel.get("signal_name") or channel.get("mode"), 120) if channel else None,
            "flags": [f for f in obj.get("review_flags") or () if f not in _EVERY_RESULT_FLAGS][:20],
            "metrics": {k: (qc.get("metrics") or {}).get(k) for k in _RESULT_METRICS if k in (qc.get("metrics") or {})},
            "scans": _scans_line(obj),
            "output_files": len(files),
            "plot": next((f.get("relative_path") for f in files if f.get("role") == "plot"), None),
            "athena_agreement": comparison.get("verdict"),
            # the scientists' quick beamtime merges, the answer key ISAAC's curve is checked against (never the record's truth), and the scan-selection
            # proposal in a few words (never applied); the full blocks are in `bundle show <dir> processing-result <id>`
            **({"quick_merge_agreement": qm} if (qm := quick_merge_agreement(obj)) else {}),
            **({"scan_selection": sb} if (sb := scan_selection_brief(obj)) else {}),
            # isaac.xas.v1 (the vendored xas-analysis engine): the protocol and the scan decisions in a few words
            **({"protocol": obj.get("protocol_id")} if obj.get("protocol_id") not in (None, "isaac.xas.v0") else {}),
            **({"scan_decisions": sd} if (sd := _engine_brief(obj)) else {}),
            **({"engine_fallback": ef} if (ef := (obj.get("engine") or {}).get("reason")) and obj.get("protocol_id") == "isaac.xas.v0" else {}),
            "athena_versions": len(obj.get("athena_versions") or ()),
            # the ids `decide --decision select_athena_version --value <version_id>` takes, with what names them
            **({"athena_version_choices": [_athena_version_brief(v) for v in obj["athena_versions"]]} if obj.get("athena_versions") else {}),
        }
    if kind == "questions":
        return {
            "question_id": obj["question_id"],
            "kind": obj["kind"],
            "target": obj["target"],
            "run_id": obj["run_id"],
            "prompt": _short(obj["prompt"], 240),
        }
    row = {
        "relative_path": obj["relative_path"],
        "source_id": obj["source_id"],
        "source_type": obj["source_type"],
        "reason_code": obj["reason_code"],
    }
    if _is_athena_project(obj):
        row["athena_project"] = True  # a short marker; what it means is said once, on the page (athena_note)
    if obj.get("kept_by"):
        # `unread --all`: a companion a run reader kept unopened (bundle.files_not_opened), with its run and role
        row.update(run_id=obj.get("run_id"), role=obj.get("role"), kept_by=obj.get("kept_by"))
    return row


#: How many member file names a ``bundle list <dir> groups`` row shows (the rest are counted).
GROUP_ROW_FILES = 3
#: ``cannot_export_reason`` codes on a ``bundle list <dir> groups`` row, said once on the page.
CANNOT_EXPORT_NOTE = ("Such a group can never become an exportable record as it stands; leave it out of a bulk confirm. "
                      "no_scans: none of its runs lists a scan. processing_not_applicable:<code>: no ISAAC processing "
                      "protocol covers this data yet. not_a_measurement_run: every run is a reference standard, an "
                      "alignment or a calibration scan, so the import asks nothing about its sample or conditions and "
                      "the required fields in cannot_export_fields have nowhere to hold an answer; its curve can be "
                      "approved, but it does not become a record. processing_result_has_no_curve: every processing "
                      "result it has made no curve (a failure, such as a file with no energy axis), so there is nothing "
                      "to approve; a result with a curve lifts it.")


def group_list_extras(bundle: Mapping) -> dict[str, dict]:
    """``{group_id: fields}`` a ``bundle list <dir> groups`` row adds: a few member FILE NAMES (the run's stem,
    the name a scientist recognises), the scan count, the reader (the runs' source type) and, when known,
    ``cannot_export_reason``. File names and counts only — no parser value, so no exposure."""
    from . import bundle as B
    from . import grouping as G
    from . import questions as Q

    runs = {r["run_key"]: r for r in bundle.get("runs") or ()}
    not_measured = Q.not_a_measurement_groups(bundle)  # r5 B4: said up front, not only once its curve is approved
    reasons = Q.cannot_export_reasons(bundle, not_measured)  # r6 I2: the one order `bundle group` says them in
    out: dict[str, dict] = {}
    for g in bundle.get("record_groups") or ():
        members = [runs[k] for k in g.get("member_run_keys") or () if k in runs]
        stems = [str(r.get("stem") or r["run_id"]) for r in members]
        scans = sum(int(r.get("scan_count") or 0) for r in members)
        row: dict[str, Any] = {"files": stems[:GROUP_ROW_FILES]}
        if len(stems) > GROUP_ROW_FILES:
            row["files_more"] = len(stems) - GROUP_ROW_FILES
        row["scans"] = scans
        row["reader"] = ", ".join(dict.fromkeys(str(r.get("source_type")) for r in members)) or None
        # a member joined as CONTEXT (the scientist's exported/processed file of a run, its data not merged) is
        # marked on the row too, not only by `show group`
        exported = [str(runs[k].get("stem") or runs[k]["run_id"]) for k in g.get("context_run_keys") or () if k in runs]
        if exported:
            row["exported_file"] = exported[:GROUP_ROW_FILES]
            row["exported_file_note"] = "the scientist's exported/processed file of a run: context, its data not merged"
        care = [sr.get("condition") for sr in g.get("split_reasons") or ()
                if isinstance(sr, Mapping) and sr.get("code") == "conflicting_condition"]
        # 1.23.0 (DEC-101): an open disagreement of the sources about a condition of one of its runs, too
        care += [c["condition"] for c in B.group_condition_conflicts(bundle, g)]
        if care:
            # r8 MED 6: the group merges scans its files read at different conditions (no reading printed here)
            row["needs_care"] = {"code": "conflicting_condition", "conditions": sorted({str(c) for c in care}),
                                 "note": ("it merges scans read at different " + ", ".join(sorted({str(c) for c in care}))
                                          + f": check it before a bulk confirm (`isaac bundle show <bundle_dir> group "
                                          f"{g['group_id']}` gives the readings)")}
            # finding 12 (audit of 18 Nov 2026): a flag raised only by the NAME of the scientists' own merge file (an
            # older import read it as a second reading of the run) says so; no reading is printed here
            if any(r["only_a_processed_output_name"] for r in G.care_reasons(bundle, g)):
                row["needs_care"]["from_a_merge_file_name"] = (
                    "one of the two readings is only the name of the scientists' own merge file, which is no reading of "
                    "the run: an older import took it as one; importing the folder again with this build drops it")
        basis = g.get("role_basis") if isinstance(g.get("role_basis"), Mapping) else {}
        if g.get("role") in (G.ROLE_REFERENCE, G.ROLE_ALIGNMENT) and basis.get("basis") in ("name_token", "element_name_token"):
            # a role a NAME proposes (SPEC or XDC) is a proposal: said as judged from the name, never as a fact
            row["role_proposed"] = {"role": g["role"], "judged_from": "file name", "token": basis.get("token"),
                                    "note": G.NAME_ROLE_NOTE}
        elif basis.get("basis") == "scientist_decision":
            row["role_set_by_scientist"] = {"role": g.get("role"), "decision_id": basis.get("decision_id")}
        if g.get("status") == "proposed":
            # 1.23.0 (DEC-101): a clean group is TAKEN as the grouping (yellow, the scientist may still change it);
            # a group with a problem is asked, and the row says why
            if B.taken_rule(g) == B.GROUP_CLEAN_RULE_ID:
                row["taken_by_rule"] = {"rule_id": B.GROUP_CLEAN_RULE_ID, "colour": B.COLOUR_YELLOW,
                                        "note": "taken as proposed: no problem found; a confirm, split, merge or reject "
                                                "replaces it"}
            else:
                row["asked_because"] = B.group_problems(bundle, g)
        reason = reasons.get(g["group_id"])
        if reason is not None:
            row["cannot_export_reason"] = reason
            if "asked_because" in row:
                # slice 5f: it can never become a record, so it is not asked (its reasons are information)
                row["asked"] = False
            if reason == "not_a_measurement_run":
                row["cannot_export_fields"] = not_measured[g["group_id"]]
        out[g["group_id"]] = row
    return out


def _is_athena_project(unread_row: Mapping) -> bool:
    """An unread row that is an Athena project (``.prj``): listed as a file, never read by any command."""
    return str(unread_row.get("relative_path") or "").lower().endswith(ATHENA_PROJECT_SUFFIXES)


def _not_opened_text(n: int) -> str:
    """What the summary and the import output say about the files a run reader kept unopened (c8-b), apart from unread."""
    return (f"{n} file{'s' if n != 1 else ''} kept beside a run without any reader opening "
            f"{'them' if n != 1 else 'it'} (companion and binary files)")


def _processed_files_text(n: int) -> str:
    return f"{n} processed file{'s' if n != 1 else ''}"


def _quick_merges_text(quick) -> str:
    """bundle 1.11.0: the summary's line for the processed outputs the ENGINE classified (the scientists' quick merges)."""
    n_files = sum(len(p["files"]) for p in quick)
    linked = sum(1 for p in quick if p["proposed_links"])
    codes = [(p["link_note"] or {}).get("code") for p in quick if not p["proposed_links"]]
    spans, ambiguous = codes.count("spans_several_runs"), codes.count("ambiguous")
    return (f"{_processed_files_text(n_files)} the engine reads as processed spectra (no header; every line two numbers: "
            "the scientists' quick merges), kept as rough reference results, not records "
            f"({linked} with a proposed link to a run by legacy number, {len(quick) - linked} unlinked"
            + (f", {spans} of them spanning several runs" if spans else "")
            + (f", {ambiguous} naming a legacy number several runs share" if ambiguous else "")
            + "). Not counted as runs; no question is asked about them; `isaac process` compares each linked one with "
            "ISAAC's merge as a rough reference, never as the result of record.")


def _merge_folder_text(folder) -> str:
    """bundle 1.13.0: the summary's line for the processed outputs whose scan title states an average (e.g. .mca)."""
    n_files = sum(len(p["files"]) for p in folder)
    linked = sum(1 for p in folder if p["proposed_links"])
    return (f"{_processed_files_text(n_files)} whose scan title states an average of several spectra, beside the SPEC "
            "acquisitions (the scientists' averages, e.g. .mca files), kept as rough reference results, not records "
            f"({linked} with a proposed link to a run by legacy number, {len(folder) - linked} unlinked). Not counted as "
            "runs; no question is asked about them.")


def _athena_listed_only(n: int) -> str:
    """What the summary and the import output say about Athena projects (the stored unread_files keep them): they are
    listed, and never read, by the import or by any later command (ISAAC never uses Athena)."""
    return f"{n} Athena project{'s are' if n != 1 else ' is'} listed as files and never read (ISAAC does not use Athena)"


def _mc_reason_code(obj: Mapping) -> str | None:
    """A merge candidate's ``reason_code`` (stored since 1.9.0; derived from its reasons for an older one)."""
    from . import grouping as G

    return obj.get("reason_code") or G.merge_reason_code(obj.get("reasons") or ())


def _source_view(bundle: Mapping, obj: Mapping) -> Mapping:
    """``bundle show source``: the stored source with a reader block that says what a generic run reader did with
    it (c8-b: a scan the SSRL XDC reader read said "no reader for this kind of source"), and ``read_as``: which
    reader, the run or processed output, and what it gave (ids and fields, no value)."""
    from . import bundle as B

    uses = B.generic_source_uses(bundle)
    read_as = B.source_read_as(bundle, obj, uses)
    if read_as is None:
        return obj
    return {**obj, "reader": B.source_reader_block(bundle, obj, uses), "read_as": read_as}


def _group_view(bundle: Mapping, obj: Mapping) -> Mapping:
    """``bundle show group``: the stored group, without the question of a merge candidate that proposes
    nothing now (:func:`grouping.merge_candidate_inert`; polish c3) — that question is never asked."""
    from . import grouping as G

    inert = {mc.get("merge_candidate_id") for mc in bundle.get("merge_candidates") or ()
             if mc.get("merge_candidate_id") in set(obj.get("merge_candidate_ids") or ()) and G.merge_candidate_inert(bundle, mc)}
    if not inert:
        return obj
    return {**obj, "questions": [q for q in obj.get("questions") or ()
                                 if not (isinstance(q, Mapping) and q.get("merge_candidate_id") in inert)]}


def _merge_candidate_view(bundle: Mapping, obj: Mapping) -> dict:
    """``bundle show merge-candidate``: what the candidate proposes, its groups' run labels, its caution
    and its reasons by code — no reading's value (those stay in bundle.json), so no exposure."""
    from . import grouping as G
    from . import questions as Q

    shown_keys = ("code", "group_id", "decision_id", "key", "why_unknown", "detail")
    inert = G.merge_candidate_inert(bundle, obj)
    return {
        "merge_candidate_id": obj.get("merge_candidate_id"),
        "status": obj.get("status"),
        "rule_id": obj.get("rule_id"),
        "reason_code": _mc_reason_code(obj),
        "reason_codes": obj.get("reason_codes") or sorted({r.get("code") for r in obj.get("reasons") or () if r.get("code")}),
        "caution": G.current_caution(bundle, obj),
        "groups": G.merge_candidate_groups(bundle, obj, cap=50),
        # never asked once it proposes nothing (polish c3): why is said instead; r4-b M2: a not-counter answer given
        # since the candidate was made adds its caution in front, as the stored ones are
        "question": None if inert else ("".join(f"CAUTION: {said['statement']} " for said in [G.said_not_counter_caution(bundle, obj)]
                                                if said) + str((obj.get("question") or {}).get("text") or "")) or None,
        **({"proposes_nothing": inert} if inert else {}),
        "reasons": [{k: r[k] for k in shown_keys if k in r} for r in obj.get("reasons") or ()],
        "kept_apart_by_decision_id": obj.get("kept_apart_by_decision_id"),
        "answer_with": [] if inert else [
            f"isaac bundle decide <bundle_dir> --target {(obj.get('group_ids') or ['<group>'])[0]} --decision merge "
            f"--merge-with {' '.join((obj.get('group_ids') or [])[1:]) or '<group>'} --by \"<your name>\"  &&  isaac bundle group <bundle_dir> --regroup",
            f"isaac bundle decide <bundle_dir> --target {obj.get('merge_candidate_id')} --decision keep_apart --by \"<your name>\"",
        ] + ([f"{Q.keep_apart_said_not_counter_command(G.said_not_counter_candidates(bundle))}   # every open candidate whose names differ only at positions "
              "said not to be counters, this one included"] if G.said_not_counter_caution(bundle, obj) else []),
        "notice": "Readings' values are not printed here; `isaac bundle show <bundle_dir> group <group_id>` prints a group's.",
    }


#: ``bundle list <dir> processing-results``: the ``not_listed`` reason of a result whose record group no longer exists or
#: is no longer live (C7), and what it means.
GROUP_NOT_LIVE = "group_no_longer_live"
GROUP_NOT_LIVE_NOTE = ("results of record groups that no longer exist or are no longer live (a regroup replaced them, or "
                       "they were merged, rejected or split): nothing to review; pass --all to list them")

_LIST_SECTION = {
    "groups": "record_groups",
    "merge-candidates": "merge_candidates",
    "runs": "runs",
    "conflicts": "conflicts",
    "candidates": "candidates",
    "questions": "questions",
    "unread": "unread_files",
    "processed-outputs": "processed_outputs",
    "processing-results": "processing_results",
    "scan-notes": "scan_notes",
}
#: ``bundle list <dir> unread``: an Athena project is listed as a file and never read (ISAAC does not use Athena).
ATHENA_PROJECT_SUFFIXES = (".prj",)
ATHENA_NOTE = "Athena project: listed as a file and never read, by the import or by any later command (ISAAC does not use Athena)"
#: ``bundle list <dir> unread``: what the files counted under ``not_listed.companion_not_opened`` are (c8-b).
NOT_OPENED_NOTE = ("files a run reader kept beside a run without any reader opening them (its companion files: "
                   ".rgn/.det/.exp, a same-named folder's files, the binary/ originals): not unread, since a reader "
                   "claimed them, and not read either. Pass --all to list them, each with its run and role")
#: Metrics a ``processing-results`` row carries (the rest are in ``processing/processing_results.json``).
_RESULT_METRICS = ("scans_listed", "scans_used", "points", "e0_eV", "edge_step", "pre_edge_noise", "scan_spread",
                   "glitch_points", "glitch_points_on_edge", "glitch_points_off_edge", "glitch_points_unjudged", "outlier_scans",
                   "nonfinite_dropped")
#: Review flags every draft-protocol result carries: left off the compact row (they say nothing per result).
_EVERY_RESULT_FLAGS = frozenset({"protocol_draft_unreviewed"})
_SHOW_SECTION = {
    "group": ("record_groups", "group_id"),
    "run": ("runs", "run_id"),
    "conflict": ("conflicts", "conflict_id"),
    "candidate": ("candidates", "candidate_id"),
    "source": ("sources", "source_id"),
    "question": ("questions", "question_id"),
    "merge-candidate": ("merge_candidates", "merge_candidate_id"),
    "processed-output": ("processed_outputs", "processed_output_id"),
}


def _exposed_by_show(kind: str, obj: Mapping) -> list[tuple[str, str]]:
    """Which targets' parser values ``bundle show <kind>`` prints."""
    if kind == "candidate":
        return [("candidate", obj["candidate_id"])]
    if kind == "conflict":
        return [("conflict", obj["conflict_id"])]
    if kind == "run" and obj.get("signal_selection"):
        return [("run", obj["run_id"])]
    if kind == "question" and obj["target"]["kind"] in ("candidate", "conflict") and obj.get("options"):
        return [(obj["target"]["kind"], obj["target"]["id"])]
    if kind == "processed-output":
        # it prints the files' own header literals (element, edge ...): an exposure of the
        # sources that state them and of the run it proposes to link to
        ids = [("source", f["source_id"]) for f in obj.get("files") or () if f.get("source_id")]
        ids += [("run", link["run_id"]) for link in obj.get("proposed_links") or ()]
        return ids
    if kind == "group":
        # a group's basis prints the readings it was grouped by: each is an exposure
        ids: list[tuple[str, str]] = []
        for section in ("sample", "technique", "environment", "conditions"):
            entries = (obj.get("basis") or {}).get(section)
            if isinstance(entries, Mapping):
                for entry in entries.values():
                    for cid in (entry.get("candidate_ids") or []) if isinstance(entry, Mapping) else []:
                        if ("candidate", cid) not in ids:
                            ids.append(("candidate", cid))
        return ids
    return []


def _more(left: int, next_offset: int) -> dict:
    """``{"more": "5 more: --offset 20"}`` when a page leaves rows after it: how to read the rest, said plainly
    (``omitted_after`` alone was missed on a real beamtime), or ``{}``."""
    return {"more": f"{left} more: --offset {next_offset}"} if left > 0 else {}


def cmd_bundle_list(args) -> int:
    if args.limit < 1 or args.limit > MAX_LIMIT or args.offset < 0:
        _err(f"--limit must be 1..{MAX_LIMIT} and --offset must be >= 0.")
        return EXIT_USAGE
    bundle, code = _load(args.bundle_dir)
    if bundle is None:
        return code
    if args.kind == "athena-merges":
        return _list_athena_merges(args)
    rows = list(bundle.get(_LIST_SECTION[args.kind]) or [])
    not_listed: dict[str, int] = {}
    if args.kind == "groups" and not args.all:
        # LIVE GROUPS ONLY by default (1.9.0): a merged, rejected or split group is the history of a
        # decision, not a record (before, a merge left 62 groups listed for 61 runs). --all lists them too.
        from . import bundle as B

        for r in rows:
            if r.get("status") not in B.LIVE_GROUP_STATUSES:
                not_listed[r.get("status")] = not_listed.get(r.get("status"), 0) + 1
        rows = [r for r in rows if r.get("status") in B.LIVE_GROUP_STATUSES]
    elif args.kind == "merge-candidates" and not args.all:
        # polish c3: a candidate with fewer than two LIVE groups proposes nothing (grouping.merge_candidate_inert);
        # it is kept, counted here, and listed with --all
        from . import grouping as G

        inert = [r for r in rows if G.merge_candidate_inert(bundle, r)]
        if inert:
            not_listed[G.INERT_CANDIDATE] = len(inert)
            rows = [r for r in rows if not G.merge_candidate_inert(bundle, r)]
    elif args.kind == "unread":
        # c8-b: `unread` keeps its meaning (no reader claimed the file). The files a run reader kept beside a run
        # WITHOUT opening them (companions, binary originals) are counted here and listed with --all.
        from . import bundle as B

        kept = B.files_not_opened(bundle)
        if args.all:
            rows += kept
        elif kept:
            not_listed[B.NOT_OPENED_REASON_CODE] = len(kept)
    elif args.kind == "processing-results" and not args.all:
        # C7 (skill audit of 18 Nov 2026, finding 13): a result of a group that no longer exists (a regroup replaced it)
        # or is no longer live (merged, rejected, split) is the history of a decision, not a curve to review: counted
        # here, listed with --all, and still shown by `bundle show <dir> processing-result <id>`
        from . import bundle as B

        live = {g["group_id"] for g in bundle.get("record_groups") or () if g.get("status") in B.LIVE_GROUP_STATUSES}
        dead = [r for r in rows if r.get("group_id") not in live]
        if dead:
            not_listed[GROUP_NOT_LIVE] = len(dead)
            rows = [r for r in rows if r.get("group_id") in live]
    elif args.all and args.kind not in ("groups", "merge-candidates", "processing-results"):
        _err("--all applies only to `groups`, `merge-candidates`, `processing-results` and `unread`.")
        return EXIT_USAGE
    if args.state:
        if args.kind not in ("candidates", "processing-results"):
            _err("--state applies only to `candidates` and `processing-results`.")
            return EXIT_USAGE
        key = "value_state" if args.kind == "candidates" else "state"
        rows = [r for r in rows if r.get(key) == args.state]
    total = len(rows)
    page = rows[args.offset : args.offset + args.limit]
    status = {g["group_id"]: g.get("status") for g in bundle.get("record_groups") or ()}
    if args.kind == "scan-notes":
        from . import scan_notes as SN

        items = [SN.list_row(bundle, r) for r in page]
    else:
        items = [_row(args.kind, r, status) for r in page]
    if getattr(args, "reasons", False):
        if args.kind != "processing-results":
            _err("--reasons applies only to `processing-results`.")
            return EXIT_USAGE
        for item, r in zip(items, page):
            item["scans"] = scan_reasons(r)
    cannot_export: dict[str, int] = {}
    if args.kind == "groups":
        extras = group_list_extras(bundle)
        for item in items:
            item.update(extras.get(item["group_id"]) or {})
        for r in rows:  # counted over every listed group, not only this page
            reason = (extras.get(r["group_id"]) or {}).get("cannot_export_reason")
            if reason:
                cannot_export[reason] = cannot_export.get(reason, 0) + 1
    if args.kind == "runs" and page:
        # a stem two runs share (the same name in two folders) is told apart by the file's relative path
        from . import suggestions as S

        stems: dict[str, int] = {}
        for r in bundle.get("runs") or ():
            stems[str(r.get("stem"))] = stems.get(str(r.get("stem")), 0) + 1
        paths = S.run_paths(bundle) if any(stems.get(str(i.get("stem")), 0) > 1 for i in items) else {}
        for item in items:
            if stems.get(str(item.get("stem")), 0) > 1:
                item["path"] = paths.get(item["run_id"])
    if args.kind == "merge-candidates":
        from . import grouping as G

        for item, r in zip(items, page):
            item["groups"] = G.merge_candidate_groups(bundle, r)
            if said := G.said_not_counter_caution(bundle, r):  # r4-b M2: given since the candidate was made
                item["caution"] = [*item["caution"], said["statement"]]
    if args.kind == "candidates":
        if args.no_values:
            for item in items:
                item.pop("value", None)
        elif page:
            # THE PRINT IS AN EXPOSURE: recorded durably BEFORE anything is printed.
            from . import mutations as M

            try:
                M.expose_and_load(Path(args.bundle_dir), [("candidate", r["candidate_id"]) for r in page], "bundle list candidates")
            except M.MutationRefused as exc:
                _err(f"Nothing printed: {exc}")
                return exc.code
    payload = {
        "kind": args.kind,
        "total": total,
        "offset": args.offset,
        "limit": args.limit,
        "returned": len(page),
        "omitted_before": min(args.offset, total),
        "omitted_after": max(0, total - args.offset - len(page)),
        **_more(total - args.offset - len(page), args.offset + len(page)),
        **({"not_listed": dict(sorted(not_listed.items())),
            "not_listed_note": ("groups that are decision history (merged, rejected, split), not records: pass --all to list them"
                                if args.kind == "groups" else
                                NOT_OPENED_NOTE if args.kind == "unread" else
                                GROUP_NOT_LIVE_NOTE if args.kind == "processing-results" else
                                "merge candidates with fewer than two live groups left (the others were rejected, split or "
                                "merged): they propose nothing and are not asked; pass --all to list them")}
           if not_listed else {}),
        **({"cannot_export": dict(sorted(cannot_export.items(), key=lambda kv: (-kv[1], kv[0]))),
            "cannot_export_note": CANNOT_EXPORT_NOTE} if cannot_export else {}),
        **({"athena_note": ATHENA_NOTE} if args.kind == "unread" and any(i.get("athena_project") for i in items) else {}),
        "items": items,
    }
    # ONE LINE PER ROW for groups and runs (1.9.x polish): a 10-group page with file names, scans and reader
    # stays near 4 KB, and a row reads as a table row. Still one JSON document.
    print(_dumps_rows_inline(payload) if args.kind in INLINE_ROW_KINDS else json.dumps(payload, indent=1, ensure_ascii=False))
    return EXIT_OK


def scan_reasons(result: Mapping) -> dict:
    """Slice 5f: a result's scan decisions in one block (``list processing-results --reasons``): how many scans were
    kept and dropped, the kept scans' ids, and each dropped scan with who decided (the rule or the scientist) and its
    reasons, as the result's own decision table states them. ``{"table": None}`` for a result with no table (a legacy
    result)."""
    from .processing import engine_xas as EX

    table = result.get(EX.DECISIONS_KEY) if isinstance(result.get(EX.DECISIONS_KEY), Mapping) else None
    if table is None:
        return {"table": None, "note": "this result has no scan-decision table (a legacy or non-ISAAC result)"}
    kept, dropped = [], []
    for row in table.get("rows") or ():
        if not isinstance(row, Mapping):
            continue
        if row.get("decision") == "keep":
            kept.append(str(row.get("scan_id")))
            continue
        reasons = []
        for x in row.get("reasons") or ():
            if isinstance(x, Mapping):
                reasons.append({k: x[k] for k in ("code", "reason", "detail", "source") if k in x})
            else:
                reasons.append({"reason": str(x)})
        dropped.append({"scan_id": row.get("scan_id"), "run": row.get("run"), "decided_by": row.get("decided_by"),
                        "reasons": reasons,
                        **({"note": (row.get("override") or {}).get("note")} if row.get("override") else {})})
    return {"kept": len(kept), "dropped": len(dropped), "kept_scans": kept, "dropped_scans": dropped,
            "rule": table.get("rule_id")}


def _list_athena_merges(args) -> int:
    """r7 K1: ``bundle list <dir> athena-merges``: the scientist's Athena merges that match no group, as the last
    ``isaac process`` found them (one compact row each: label, projects, near-name hints, the groups sharing its
    project), paged. Read from ``processing/processing_results.json`` so nobody opens that file by hand."""
    from . import mutations as M

    if args.state or args.all:
        _err("--state and --all do not apply to `athena-merges`.")
        return EXIT_USAGE
    path = Path(args.bundle_dir) / "processing" / "processing_results.json"
    try:
        athena = json.loads(path.read_text(encoding="utf-8")).get("athena")
    except (OSError, ValueError, AttributeError):
        athena = None
    processed = isinstance(athena, Mapping)
    athena = athena if processed else {}
    rows = [i for i in athena.get("unmatched_merges") or () if isinstance(i, Mapping)]
    found = int(athena.get("unmatched_merges_total") or len(rows))  # review L5: the list may be capped
    page = rows[args.offset : args.offset + args.limit]
    refs = athena.get("unmatched_reference_channels") or {}
    payload = {
        "kind": args.kind, "total": len(rows), "offset": args.offset, "limit": args.limit, "returned": len(page),
        "omitted_before": min(args.offset, len(rows)), "omitted_after": max(0, len(rows) - args.offset - len(page)),
        **_more(len(rows) - args.offset - len(page), args.offset + len(page)),
        "statement": ("The scientist's Athena merges whose name matches no group, as the last `isaac process` listed "
                      "them. ISAAC used none of them. Near groups are hints only: ask the scientist which group each is for. "
                      "Tie one in a params file's athena_match; set one that is no group's aside in athena_ignore."
                      if processed else "Not processed yet, so no Athena merge was listed: run `isaac process "
                      "<bundle_dir> --source <folder>` first."),
        **({"capped": f"{found} merges match no group; the first {len(rows)} are kept and listed"}
           if found > len(rows) else {}),
        **({"reference_channels_not_listed": refs.get("count")} if refs.get("count") else {}),
        **({"athena_ignore": athena["athena_ignore"]} if athena.get("athena_ignore") else {}),
        "items": [M.unmatched_merge_row(i) for i in page],
    }
    print(json.dumps(payload, indent=1, ensure_ascii=False))
    return EXIT_OK


def _athena_version_brief(v: Mapping) -> dict:
    from pathlib import PurePosixPath

    prov = v.get("provenance") or {}
    path = prov.get("prj_relative_path")
    return {
        "version_id": v.get("version_id"),
        "project": prov.get("prj_file_name") or (PurePosixPath(str(path)).name if path else None),
        "group": prov.get("athena_group"),
        "label": _short(prov.get("athena_label"), 80),
    }


#: ``bundle show processing-result``: NO RAW ARRAYS. A list of numbers longer than this (per-scan values,
#: flagged points) is replaced by its length; a range such as ``grid_eV`` [lo, hi] stays.
_SHOW_MAX_NUMBERS = 4
#: ... and any other list (source ids, flags) longer than this.
_SHOW_MAX_LIST = 20


def _compact(value: Any) -> Any:
    """``value`` with every long list replaced by ``"<n> values (not shown)"``."""
    if isinstance(value, Mapping):
        return {k: _compact(v) for k, v in value.items()}
    if isinstance(value, list):
        numbers = all(isinstance(v, (int, float)) and not isinstance(v, bool) or v is None for v in value)
        if len(value) > (_SHOW_MAX_NUMBERS if numbers else _SHOW_MAX_LIST):
            return f"{len(value)} values (not shown)"
        return [_compact(v) for v in value]
    return value


def _scan_ranges(scans: Sequence[int]) -> str:
    """[1, 3, 4, 5, 8] -> "1,3-5,8" (a scan selection, short enough to print whole)."""
    out: list[str] = []
    nums = sorted({int(n) for n in scans})
    i = 0
    while i < len(nums):
        j = i
        while j + 1 < len(nums) and nums[j + 1] == nums[j] + 1:
            j += 1
        out.append(str(nums[i]) if i == j else f"{nums[i]}-{nums[j]}")
        i = j + 1
    return ",".join(out)


def _scans_line(r: Mapping) -> str | None:
    """Which scans a processing result used, in a few words (the full sentence is ``qc.statements``).

    ISAAC's curve: ``5 of 11 scans used; 6 skipped (scan_lacks_chosen_columns)``. The scientist's Athena curve:
    the scans its label or its per-scan groups name, or that the project does not say."""
    inputs = list(r.get("inputs") or ())
    if r.get("source") == "scientist_athena":
        ref = inputs[0] if inputs else {}
        basis, scans = ref.get("scans_basis"), ref.get("scans")
        comparison = r.get("comparison") or {}
        if basis is None and "athena_scan_selection" in comparison:
            # a result stored before ``scans_basis`` existed (a decided result is never rewritten): the same
            # facts from its comparison, which has always carried the label's selection
            scans = comparison["athena_scan_selection"]
            basis = "label" if scans else "not_stated"
        runs = ((ref.get("per_scan_set") or {}).get("runs") or []) if isinstance(ref.get("per_scan_set"), Mapping) else []
        if basis == "per_scan_set" and scans and len(runs) == len(scans) and len(set(runs)) > 1:
            # r6 G2: members of several runs (scan numbers restart in each run): each run's scans named apart
            by_run: dict[str, list] = {}
            for run_, n in zip(runs, scans):
                by_run.setdefault(str(run_), []).append(n)
            each = "; ".join(f"scan{'s' if len(set(v)) > 1 else ''} {_scan_ranges(v)} of run {k}" for k, v in by_run.items())
            return f"{len(scans)} per-scan groups from {len(by_run)} runs: {each} (averaged by ISAAC)"
        if basis == "per_scan_set" and scans:
            return f"scans {_scan_ranges(scans)} (the scientist's per-scan groups, averaged by ISAAC)"
        if basis == "label" and scans:
            return f"scans {_scan_ranges(scans)} (named by the Athena label; the project does not list scan files)"
        if basis == "not_stated":
            return "the project does not say which scans"
        return None
    m = (r.get("qc") or {}).get("metrics") or {}
    if m.get("scans_listed") is None or m.get("scans_used") is None:
        return None
    why: dict[str, int] = {}
    for i in inputs:
        if i.get("skip_reason"):
            why[str(i["skip_reason"]).split(":")[0]] = why.get(str(i["skip_reason"]).split(":")[0], 0) + 1
    left = ("; " + ", ".join(f"{n} skipped ({code})" for code, n in sorted(why.items()))) if why else ""
    return f"{m['scans_used']} of {m['scans_listed']} scans used{left}"


#: Athena's null marker (processing.athena.ATHENA_NULL_MARKER, repeated so this module imports no processing code)
A_NULL = "@&^^null^^&@"


def _calibration_view(bundle: Mapping, r: Mapping) -> dict | None:
    """c12-cal: what a result's energy reference is (usable / listed scans, proposed or not, one sentence) and, for
    each element/edge already named for the group (the approved or proposed reference, else the group's absorber),
    the shift approving it would apply. Read from the stored step, so an older result is said the same way."""
    from .processing import protocol as PP
    from .processing import reference as REF
    from .suggestions import absorber_decisions

    steps = {s.get("step"): s for s in r.get("steps") or () if isinstance(s, Mapping)}
    cal = steps.get("calibration")
    if r.get("source") != "isaac_protocol" or cal is None:
        return None
    from .processing import engine_xas as EX

    if r.get("protocol_id") == EX.PROTOCOL_ID:
        # isaac.xas.v1 aligns every scan to ONE beamtime reference and applies no absolute calibration (the mono is
        # staff-calibrated): v0's in-scan-reference reading would say "no energy reference" beside that alignment
        story = EX.energy_story(r)
        return {"absolute_calibration": story["absolute_calibration"], "alignment": story["alignment"],
                "applied_shift_eV": 0.0}
    said = REF.reading(cal)
    warn = ((steps.get("qc") or {}).get("params") or {}).get("warn_energy_shift_eV") or PP.DEFAULT_PARAMS["qc"]["warn_energy_shift_eV"]
    from .mutations import calibration_approvals

    named = []
    ref = (cal.get("outcome") or {}).get("reference") or {}
    approval = calibration_approvals(bundle).get(r.get("group_id"))
    if approval is not None:  # the latest approval, even when it was recorded after this result was processed
        named.append((approval["element"], approval["edge"], "approved"))
    elif ref.get("element") and ref.get("edge"):
        named.append((ref["element"], ref["edge"], "approved" if ref.get("basis") == "scientist_decision" else "proposed"))
    absorber = absorber_decisions(bundle).get(r.get("group_id"))
    if not named and absorber is not None:
        named.append((absorber["element"], absorber["edge"], "group_absorber"))
    would = []
    if said["reference_edge_usable"]:  # r5 A7: a disagreeing reference still shows what an approval would do
        for element, edge, basis in named:
            w = REF.would_apply(cal, element, edge, warn_eV=float(warn))
            would.append({"element": element, "edge": edge, "basis": basis,
                          **{k: w[k] for k in ("tabulated_edge_eV", "shown", "needs_size_confirmation",
                                               "needs_calibrant_confirmation", "statement") if k in w}})
    # c12-r: the shift the CURVE carries (outcome.applied), said beside what an approval would do: a result approved
    # under an older build may carry one the current rules would not apply (it is kept on re-processing: decided)
    from . import bundle as B

    o = cal.get("outcome") or {}
    carried = REF.carried_shift(cal, approval, warn_eV=warn, group_id=r.get("group_id"), result_id=B.processing_id(r))
    out = {k: said[k] for k in ("reference_source", "reference_scans_usable", "reference_scans_listed",
                                "measured_reference_e0_eV", "reference_e0_spread_eV", "reference_proposed",
                                "reference_statement")}
    for k in ("calibration_proposed", "reference_calibrant"):  # r1 H1: whether ISAAC offers the group's own edge
        if k in said:
            out[k] = said[k]
    if said["reference_e0_spread_eV"] is None and said["reference_scans_usable"] == 1:
        out["reference_e0_spread_note"] = ("The spread is null: fewer than 2 usable reference scans. The stored qc.json "
                                           "and params.json say 0.0: they predate this rule and are hashed into the "
                                           "result id, so they are not rewritten.")
    out["applied_shift_eV"] = float(o.get("applied_shift_eV") or 0.0) if o.get("applied") else 0.0
    if carried is not None:
        out["carried_shift"] = {k: carried[k] for k in ("shown", "confirmed", "statement")}
    return out | {"would_apply": would}


#: ``show processing-result``: how many per-scan rows of a scan-selection proposal are printed (``--full`` prints all).
#: Scans proposed for leaving out or for a look always come first; plain includes are said as one range line.
SELECTION_ROWS_SHOWN = 20
#: ... and how many of a group's linked quick merges.
QUICK_MERGES_SHOWN = 10
#: The quick-merge metrics ``show processing-result`` prints (the rest with ``--full``).
_QUICK_MERGE_METRICS = ("rms_norm", "e0_delta_eV", "e0_isaac_eV", "e0_found_in_it_eV", "edge_step_isaac",
                        "edge_step_scientist", "overlap_points", "points")
#: The proposals a scan-selection row can carry that ask the scientist something.
_SEL_EXCLUDE, _SEL_LOOK, _SEL_INCLUDE = "exclude_proposed", "needs_look", "include"
#: ``show processing-result``: how many items of a free list (observations, evolving metrics, assumptions, reasons, a
#: list of file names) are printed, and how long one sentence may be (``--full`` prints all of each).
LIST_ITEMS_SHOWN = 8
TEXT_SHOWN = 400


def _as_list(value: Any) -> list:
    """A stored list as a list: ``None`` is empty, a lone value is one item. A malformed bundle never crashes ``show``
    and a string is never split into its characters."""
    if value is None:
        return []
    if isinstance(value, (list, tuple)):
        return list(value)
    return [value]


def _bounded(items: Sequence, *, full: bool, cap: int = LIST_ITEMS_SHOWN) -> list:
    """``items`` (each sentence cut at :data:`TEXT_SHOWN`), at most ``cap`` of them with a last item counting the
    rest; everything with ``full``."""
    items = list(items)
    if full:
        return items
    out = [_short(x, TEXT_SHOWN) for x in items[:cap]]
    if len(items) > cap:
        out.append(f"... and {len(items) - cap} more (pass --full)")
    return out


def _selection_rows(r: Mapping) -> list[Mapping]:
    """The rows of ``r``'s scan-selection proposal that are objects (a malformed row is left out, never a crash)."""
    sel = r.get("scan_selection")
    if not isinstance(sel, Mapping):
        return []
    return [x for x in _as_list(sel.get("scans")) if isinstance(x, Mapping)]


def _selection_numbers(r: Mapping) -> list:
    """The scan number of each row of ``r``'s scan-selection proposal (one row per input, in input order), or the
    row's own ``scan``; ``None`` where no number is known."""
    from . import bundle as B

    sel = r.get("scan_selection")
    raw = _as_list(sel.get("scans")) if isinstance(sel, Mapping) else []
    rows = _selection_rows(r)
    inputs = [x for x in _as_list(r.get("inputs")) if isinstance(x, Mapping)]
    # inputs pair with rows by position, so only when no row was malformed (else each row's own ``scan``)
    numbers = (B.input_scan_numbers(inputs)[0] if len(inputs) == len(rows) == len(raw)
               else [None] * len(rows))
    out = []
    for row, n in zip(rows, numbers):
        own = row.get("scan")
        out.append(n if isinstance(n, int) else own if isinstance(own, int) and not isinstance(own, bool) else None)
    return out


def _scans_named(nums: Sequence, files: Sequence[str], *, full: bool = False) -> str:
    """Scans said by number ("1,3-4") when every one has a number and none repeats, else by file name: at most
    :data:`LIST_ITEMS_SHOWN` names and a count of the rest, unless ``full``."""
    if nums and all(isinstance(n, int) and not isinstance(n, bool) for n in nums) and len(set(nums)) == len(nums):
        return f"scan{'s' if len(nums) > 1 else ''} {_scan_ranges(nums)}"
    files = list(files)
    if full or len(files) <= LIST_ITEMS_SHOWN:
        return ", ".join(files)
    return ", ".join(files[:LIST_ITEMS_SHOWN]) + f", and {len(files) - LIST_ITEMS_SHOWN} more (pass --full)"


def scan_selection_brief(r: Mapping) -> str | None:
    """A ``list processing-results`` row's scan-selection line: "proposes leaving out 3 of 9 merged scans (scans
    1,3-4)", with the scans to look at; ``None`` for a result with no proposal."""
    sel = r.get("scan_selection")
    if not isinstance(sel, Mapping):
        return None
    if sel.get("status") != "evaluated":
        return "not evaluated (nothing proposed)"
    rows = _selection_rows(r)
    nums = _selection_numbers(r)
    merged = [k for k, x in enumerate(rows) if x.get("proposal") in (_SEL_INCLUDE, _SEL_LOOK, _SEL_EXCLUDE)]

    def named(kind):
        ks = [k for k in merged if rows[k].get("proposal") == kind]
        return ks, _scans_named([nums[k] for k in ks], [str(rows[k].get("file")) for k in ks])

    exc, exc_named = named(_SEL_EXCLUDE)
    look, look_named = named(_SEL_LOOK)
    parts = []
    if exc:
        parts.append(f"proposes leaving out {len(exc)} of {len(merged)} merged scans ({exc_named})")
    if look:
        parts.append(f"{len(look)} to look at ({look_named})")
    line = "; ".join(parts) if parts else f"nothing proposed ({len(merged)} merged scans judged)"
    return _short(line + ("; not applied" if parts else ""), 240)


def quick_merge_agreement(r: Mapping) -> str | None:
    """A ``list processing-results`` row's agreement with the scientists' quick beamtime merges (a ROUGH reference):
    each linked merge's verdict, or ``None`` when none is linked."""
    from .processing.quick_merge import RESULT_KEY

    qms = [q for q in _as_list(r.get(RESULT_KEY)) if isinstance(q, Mapping)]
    if not qms:
        return None
    return ", ".join(str(q.get("verdict") or "no verdict") for q in qms[:QUICK_MERGES_SHOWN]) + (
        f", and {len(qms) - QUICK_MERGES_SHOWN} more" if len(qms) > QUICK_MERGES_SHOWN else "") + " (rough reference)"


def _scan_selection_view(r: Mapping, *, full: bool = False) -> dict | None:
    """``show processing-result``'s ``scan_selection``: status, the stable window, the edge-step observation, and per
    scan its proposal, reasons and sentence. No metric unless ``full``; rows bounded by :data:`SELECTION_ROWS_SHOWN`
    (the scans proposed for leaving out or a look first, plain includes said as one line)."""
    sel = r.get("scan_selection")
    if not isinstance(sel, Mapping):
        return None
    rows = _selection_rows(r)
    nums = _selection_numbers(r)
    out: dict = {"rule_id": sel.get("rule_id"), "status": sel.get("status"),
                 **({"detail": sel["detail"]} if sel.get("detail") else {}),
                 "open": bool(sel.get("open")), "applied": False,
                 "series": sel.get("series_id") or sel.get("series_meaning"), "e0_series_eV": sel.get("e0_series_eV")}
    counts: dict[str, int] = {}
    for x in rows:
        counts[str(x.get("proposal"))] = counts.get(str(x.get("proposal")), 0) + 1
    out["counts"] = counts
    of_file = {str(x.get("file")): n for x, n in zip(rows, nums)}
    window = _as_list(sel.get("stable_window"))
    out["stable_window"] = (_scans_named([of_file.get(str(f), f if isinstance(f, int) else None) for f in window],
                                         [str(f) for f in window], full=full) if window else None)
    if sel.get("evolving_metrics"):
        out["evolving_metrics"] = _bounded(_as_list(sel["evolving_metrics"]), full=full)
    # the edge-step observation: never a reason
    out["observations"] = _bounded(_as_list(sel.get("group_observations")), full=full)
    if full:
        out["edge_step_change"] = sel.get("edge_step_change")
        out["merge_snr"] = sel.get("merge_snr")
        out["change_point"] = sel.get("change_point")

    def row(x, n):
        said = "; ".join(str(s) for s in _as_list(x.get("said")))
        return {"scan": n, "file": x.get("file"), "proposal": x.get("proposal"),
                "reasons": _bounded(_as_list(x.get("reasons")), full=full),
                "said": said if full else _short(said, TEXT_SHOWN),
                **({"exclude_as": x.get("exclude_as")} if x.get("proposal") in (_SEL_EXCLUDE, _SEL_LOOK) else {}),
                **({"metrics": _compact(x.get("metrics") if isinstance(x.get("metrics"), Mapping) else {})}
                   if full else {})}

    rank = {_SEL_EXCLUDE: 0, _SEL_LOOK: 1}
    order = sorted(range(len(rows)), key=lambda k: (rank.get(rows[k].get("proposal"), 2), k))
    plain = [k for k in order if rows[k].get("proposal") == _SEL_INCLUDE and not rows[k].get("reasons")]
    shown = order if full else [k for k in order if k not in plain]
    if not full and plain:
        # by number one range line ("scans 5,7-10"); by file name at most LIST_ITEMS_SHOWN names and a count
        out["included_without_remark"] = _scans_named([nums[k] for k in plain], [str(rows[k].get("file")) for k in plain])
    cap = len(shown) if full else SELECTION_ROWS_SHOWN
    out["scans"] = [row(rows[k], nums[k]) for k in sorted(shown[:cap])]
    if len(shown) > cap:
        out["scans_not_shown"] = len(shown) - cap
        out["scans_not_shown_note"] = ("only scans with a remark are listed; the rest are counted here (pass --full "
                                       "for every row); the qc.statements.scan_selection sentence names every scan "
                                       "proposed for leaving out or a look")
    return out


def _quick_merges_view(r: Mapping, *, full: bool = False) -> list | None:
    """``show processing-result``'s ``scientist_quick_merges``: each linked quick merge (a ROUGH reference, never the
    answer key): file, how it was matched, role, verdict, assumptions and the key metrics."""
    from .processing.quick_merge import RESULT_KEY

    qms = [q for q in _as_list(r.get(RESULT_KEY)) if isinstance(q, Mapping)]
    if not qms:
        return None
    rows = _selection_rows(r)
    of_file = {str(x.get("file")): n for x, n in zip(rows, _selection_numbers(r))}
    out = []
    for q in qms[: len(qms) if full else QUICK_MERGES_SHOWN]:
        mb = q.get("matched_by") if isinstance(q.get("matched_by"), Mapping) else {}
        m = q.get("metrics") if isinstance(q.get("metrics"), Mapping) else {}
        raw = q.get("raw_comparison") if isinstance(q.get("raw_comparison"), Mapping) else {}
        view = {
            "processed_output_id": q.get("processed_output_id"), "file": q.get("relative_path"),
            "matched_by": {k: mb.get(k) for k in ("rule_id", "run_id", "status") if mb.get(k) is not None},
            "role": q.get("role"), "preferred_for_record": False, "treated_as_truth": False,
            "verdict": q.get("verdict"), **({"reason": q["reason"]} if q.get("reason") else {}),
            "normalization": q.get("normalization"), "assumptions": _bounded(_as_list(q.get("assumptions")), full=full),
            "metrics": ({k: v for k, v in m.items() if not isinstance(v, (list, dict))} if full
                        else {k: m[k] for k in _QUICK_MERGE_METRICS if k in m}),
            **({"raw_comparison": {k: raw.get(k) for k in ("median_ratio_to_isaac_merged_mu", "relative_rms_residual")}}
               if raw else {}),
            **({"tolerances": q["tolerances"]} if q.get("tolerances") else {}),
            "statement": q.get("statement"),
        }
        hint = q.get("scan_subset_hint")
        if isinstance(hint, Mapping):
            left = [str(f) for f in _as_list(hint.get("scans_not_in_it"))]
            view["scan_subset_hint"] = {
                **{k: hint.get(k) for k in ("tried", "subsets_tried", "subsets_that_rebuild", "applied") if k in hint},
                **({"scans_not_in_it": _scans_named([of_file.get(f) for f in left], left, full=full)} if left else {}),
                **({"statement": hint["statement"]} if hint.get("statement") else {}),
            }
        out.append(view)
    if len(qms) > len(out):
        out.append({"not_shown": len(qms) - len(out), "note": "pass --full to print every linked quick merge"})
    return out


def _processing_result_view(bundle: Mapping, r: Mapping, *, full: bool = False) -> dict:
    """One processing result, compact: what a reviewer needs to decide it and to pick an Athena version.
    Arrays (per-scan lists, flagged points) are counted, not printed; the result as the run first wrote it is in ``result_file`` (written once, never rewritten: the current
    sentences are in this output)."""
    from pathlib import PurePosixPath

    from . import bundle as B

    inputs = list(r.get("inputs") or ())
    skipped: dict[str, list] = {}
    for i in inputs:
        if i.get("skip_reason"):
            skipped.setdefault(str(i["skip_reason"]), []).append(i.get("source_id"))
    files = (r.get("outputs") or {}).get("files") or ()
    run_dir = next((PurePosixPath(f["relative_path"]).parent.as_posix() for f in files if f.get("relative_path")), None)
    status = {g["group_id"]: g.get("status") for g in bundle.get("record_groups") or ()}
    channel = r.get("channel_choice") if isinstance(r.get("channel_choice"), Mapping) else {}
    versions = []
    for v in r.get("athena_versions") or ():
        prov = v.get("provenance") or {}
        cmp_ = v.get("comparison") or {}
        versions.append({
            **_athena_version_brief(v),
            "project": prov.get("prj_relative_path") or prov.get("prj_file_name"),
            **{k: prov.get(k) for k in ("is_merge", "already_normalized") if prov.get(k) is not None},
            **({"scan_selection": _scan_ranges(prov["scan_selection"])} if prov.get("scan_selection") else {}),
            "flags": list(v.get("flags") or ()),
            "comparison": {"verdict": cmp_.get("verdict"), "flags": list(cmp_.get("flags") or ()),
                           **({"reason": cmp_["reason"]} if cmp_.get("reason") else {}),
                           "metrics": _compact({k: x for k, x in (cmp_.get("metrics") or {}).items() if not isinstance(x, (list, dict))})},
        })
    cmp_ = r.get("comparison") or None
    note = None
    if r.get("source") != "scientist_athena" and "scans_skipped_lacking_chosen_columns" not in ((r.get("qc") or {}).get("statements") or {}):
        # a decided result is never rewritten, so one stored before the sentence existed has none: said here instead
        from types import SimpleNamespace

        from .processing.run import _skipped_scans_statement

        note = _skipped_scans_statement(inputs, SimpleNamespace(energy=channel.get("energy"), signal_name=channel.get("signal_name")),
                                        sum(1 for i in inputs if i.get("used")))
    calibration = _calibration_view(bundle, r)
    qc = r.get("qc")
    said = (qc or {}).get("statements") if isinstance(qc, Mapping) else None
    if isinstance(said, Mapping) and any(isinstance(v, str) and A_NULL in v for v in said.values()):
        # c12-cal: a decided result is never rewritten, so one stored before Athena's null marker was said in words
        # still carries it; said here instead
        qc = {**qc, "statements": {k: (v.replace(f"it records the group as made from the file '{A_NULL}'",
                                                 "the project does not name its source file") if isinstance(v, str) else v)
                                   for k, v in said.items()}}
    view = _compact({
        "result_id": B.processing_id(r),
        "group_id": r.get("group_id"),
        "group_status": status.get(r.get("group_id")),
        "source": r.get("source"),
        "state": r.get("state"),
        "preferred_for_record": r.get("preferred_for_record"),
        "applicability": r.get("applicability"),
        "failure": r.get("failure"),
        "qc": qc,
        "review_flags": list(r.get("review_flags") or ()),
        "channel": {k: channel.get(k) for k in ("mode", "signal_name", "energy", "i0") if channel.get(k) is not None} or None,
        "inputs": {"listed": len(inputs), "used": sum(1 for i in inputs if i.get("used")), "skipped": skipped},
        "scans": _scans_line(r),
        # slice 5d (finding 15): the agreement with the scientists' quick beamtime merges (a ROUGH reference) in one
        # line in the normal view, as `list processing-results` gives it (the blocks are `scientist_quick_merges`)
        **({"quick_merge_agreement": qm} if (qm := quick_merge_agreement(r)) else {}),
        **({"scans_note": note} if note else {}),
        **({"calibration": calibration} if calibration else {}),
        "steps": [{"step": s.get("step"), "flags": list(s.get("flags") or ()), "outcome": s.get("outcome"),
                   # r6 G3: how the scientist's Athena curve was made (stored values, Athena's re-fit, as stored)
                   **({"reproduced_with": s["params"]["reproduced_with"]}
                      if isinstance(s.get("params"), Mapping) and s["params"].get("reproduced_with") else {})}
                  for s in r.get("steps") or ()],
        "outputs": {"e0_eV": (r.get("outputs") or {}).get("e0_eV"), "edge_step": (r.get("outputs") or {}).get("edge_step"),
                    "points": (r.get("outputs") or {}).get("points"),
                    "files": [{"role": f.get("role"), "relative_path": f.get("relative_path")} for f in files]},
        "comparison": ({"verdict": cmp_.get("verdict"), "flags": cmp_.get("flags"), "athena_ref": cmp_.get("athena_ref"),
                        **({"reason": cmp_["reason"]} if cmp_.get("reason") else {}), "metrics": cmp_.get("metrics")} if cmp_ else None),
        "athena_versions": versions,
        # r6 review LOW 1 / M1: how larch's reading differs from the curve used, and a tie the scientist made
        **({k: r[k] for k in ("renormalised_from_project", "athena_match_tie") if r.get(k)}),
        "athena_result_of_record": r.get("athena_result_of_record"),
        "questions": r.get("questions") or [],
        "result_file": f"{run_dir}/result.json" if run_dir else None,
    })
    # added after the compaction: bounded by their own row limits (SELECTION_ROWS_SHOWN, QUICK_MERGES_SHOWN), so
    # ``--full`` can print every row without a long list being counted away
    spots = _spots_view(r)
    if spots:
        view["spots"] = spots
    # pq-001: a curve read without absev while the beamline is not known needs review: said on its own line
    beamline_check = ((r.get("qc") or {}).get("statements") or {}).get("absev_missing_beamline_unconfirmed")
    if beamline_check:
        view["beamline_check"] = beamline_check
    selection = _scan_selection_view(r, full=full)
    if selection is not None:
        view["scan_selection"] = selection
    quick = _quick_merges_view(r, full=full)
    if quick is not None:
        view["scientist_quick_merges"] = quick
    # isaac.xas.v1: the engine, the energy reference and its evidence, the shift table, the decision table and the
    # normalisation convention, in plain words (engine_xas.show_blocks); a v0 result says why v0 made it
    from .processing import engine_xas as EX

    view.update(EX.show_blocks(r, full=full))
    return view


def _engine_brief(r: Mapping) -> str | None:
    from .processing import engine_xas as EX

    return EX.list_brief(r)


def _spots_view(r: Mapping) -> list[str]:
    """pq-002 (beamline scientist answers relayed by Krish, 17 Nov 2026): each merged scan's spot in plain words, from
    the stage motors its header states (a new spot of one condition is merged, never a new result)."""
    out = []
    for i in r.get("inputs") or ():
        sp = i.get("spot") if isinstance(i, Mapping) else None
        if i.get("used") and isinstance(sp, Mapping):
            where = ", ".join(f"{m}={sp[m]:g}" for m in ("Sx", "Sy", "Sz", "Sr") if isinstance(sp.get(m), (int, float)))
            out.append(f"{i.get('relative_path')}: {sp.get('label')} ({where})")
        elif i.get("used") and i.get("spot_not_read"):
            out.append(f"{i.get('relative_path')}: spot not read ({i['spot_not_read']})")
    return out


#: ``bundle list`` kinds printed one row per line (see :func:`_dumps_rows_inline`).
INLINE_ROW_KINDS = ("groups", "runs")


def _dumps_rows_inline(payload: Mapping) -> str:
    """``payload`` as indented JSON, except that each of its ``items`` is printed on ONE line."""
    rows = [json.dumps(item, ensure_ascii=False) for item in payload["items"]]
    head = json.dumps({k: v for k, v in payload.items() if k != "items"}, indent=1, ensure_ascii=False)
    if not rows:
        return head[:-2] + ',\n "items": []\n}'
    return head[:-2] + ',\n "items": [\n  ' + ",\n  ".join(rows) + "\n ]\n}"


def cmd_bundle_show(args) -> int:
    bundle, code = _load(args.bundle_dir)
    if bundle is None:
        return code
    if args.kind == "processing-result":
        from . import bundle as B

        r = next((x for x in bundle.get("processing_results") or () if B.processing_id(x) == args.id), None)
        if r is None:
            _err(f"No processing-result with id {args.id!r} in this bundle (`bundle list <dir> processing-results` lists them).")
            return EXIT_NOT_FOUND
        print(json.dumps(_processing_result_view(bundle, r, full=getattr(args, "full", False)), indent=1, ensure_ascii=False))
        return EXIT_OK
    section, key = _SHOW_SECTION[args.kind]
    for obj in bundle.get(section) or ():
        if obj.get(key) == args.id:
            exposed = _exposed_by_show(args.kind, obj)
            context: list = []
            if args.kind == "merge-candidate":
                # QUESTION CONTEXT (question_context): its groups' runs' conditions side by side; each value an exposure
                from . import question_context as QC

                context, more = QC.merge_candidate_context(bundle, obj, Path(args.bundle_dir))
                exposed = list(dict.fromkeys([*exposed, *more]))
            if exposed:
                from . import mutations as M

                try:
                    M.expose_and_load(Path(args.bundle_dir), exposed, f"bundle show {args.kind}")
                except M.MutationRefused as exc:
                    _err(f"Nothing printed: {exc}")
                    return exc.code
            if args.kind == "merge-candidate":
                obj = _merge_candidate_view(bundle, obj)
                if context:
                    obj = {**obj, "context": context}
            elif args.kind == "group":
                obj = _group_view(bundle, obj)
            elif args.kind == "source":
                obj = _source_view(bundle, obj)
            elif args.kind == "run" and bundle.get("scan_notes"):
                from . import scan_notes as SN

                if notes := SN.scan_notes_for_run(bundle, obj["run_id"]):
                    conflicts = SN.scan_note_conflicts(bundle, obj["run_id"])
                    obj = {**obj, "scan_notes": notes, "scan_notes_note": SN.NOTE,
                           **({"scan_note_conflicts": conflicts} if conflicts else {})}
            print(json.dumps(obj, indent=1, ensure_ascii=False))
            return EXIT_OK
    if args.kind == "question":
        # the id `bundle questions` prints (a consolidated question) is not a fine-grained one
        return _show_consolidated_question(args)
    _err(f"No {args.kind} with id {args.id!r} in this bundle.")
    return EXIT_NOT_FOUND


def _question_exposures(page: Sequence[Mapping], bundle: Mapping) -> list[tuple[str, str]]:
    """The parser values a page of consolidated questions prints: each hint's candidate, each
    resolve-conflict question's conflict, and every candidate whose extracted value a confirm question's
    TEXT states (``questions.confirm_value_shown``: all of them, not only the hinted ones — H1, c6-r). What
    `bundle questions` and `bundle show question` record, as the web page records its own."""
    from . import questions as Q

    shown = [("candidate", h["candidate_id"]) for q in page for h in q["hints"] if h.get("candidate_id")]
    shown += [("conflict", q["targets"][0]["id"]) for q in page if q["kind"] == "resolve_conflict"]
    shown += [("candidate", cid) for q in page for cid in Q.confirm_value_shown(bundle, q)]
    # r8: a condition-label question's not_proposed rows quote the readings of the files' disagreements
    shown += [("conflict", r["conflict_id"]) for q in page if q.get("kind") == "condition_label"
              for h in q.get("not_proposed") or () for r in h.get("readings") or () if r.get("conflict_id")]
    return list(dict.fromkeys(shown))


def _show_consolidated_question(args) -> int:
    """``bundle show <dir> question <Q-…>`` for a consolidated question id: that one question, compact as
    in `bundle questions`, with the exposures `bundle questions` would record for it, written before printing."""
    from . import mutations as M
    from . import question_context as QC
    from . import questions as Q

    def run():
        bundle = M.load(Path(args.bundle_dir))
        payload = Q.consolidate(bundle)
        q = Q.question(payload, args.id)
        extra: dict = {}
        if q is None or q["kind"] in Q.RESOLVABLE_WHEN_ANSWERED:
            # AN ANSWERED QUESTION (or an open one with answered targets: an optional-values field answered) is shown
            # under the id it was asked with, with what its answered targets carry now
            seen = Q.answered_question(bundle, args.id, open_payload=payload)
            if seen is not None and (q is None or seen["answered_targets"]):
                extra = {k: seen[k] for k in ("status", "answered_targets", "current_answers", "current_answers_total", "statement") if k in seen}
                q = q or seen
        if q is None:
            # r8: an answered condition-label question is still shown under its id, with every group it holds
            from . import labels as L

            q = L.question_by_id(bundle, args.id)
        if q is None:
            raise M.MutationRefused(
                f"No question with id {args.id!r} in this bundle (`isaac bundle questions <dir>` lists the ids).", code=EXIT_NOT_FOUND)
        shown = _question_exposures([q], bundle)
        # QUESTION CONTEXT (question_context), in full: evidence beside the question, never its answer; its file
        # values are recorded with the question's own, in ONE write, before printing
        context_shown: list = []
        context = QC.context_for(q, QC.Index(bundle, Path(args.bundle_dir)), context_shown)
        _expose_each(Path(args.bundle_dir), [(shown, "bundle show question"),
                                             (list(dict.fromkeys(context_shown)), QC.EXPOSURE_COMMAND)])
        return {**{k: v for k, v in _compact_question(q).items() if k not in extra}, **extra,
                **({"context": QC.with_files(context, Path(args.bundle_dir)), "context_note": QC.NOTE} if context else {})}

    return _mutation(run)


def _print_non_finite(bundle) -> None:
    """NAME every non-finite number bundle.json holds (an answer an older build accepted): the file is
    not standard JSON there, and none of them is ever eligible. A write never adds one."""
    from . import bundle as B

    found = B.non_finite_findings(bundle)
    if not found:
        return
    print(f"  NON-FINITE: bundle.json holds {len(found)} NaN/Infinity number(s), stored by an older build; they are "
          "not standard JSON and never eligible. The decision log is append-only, so they stay; a new answer replaces one:")
    for line in found[:50]:
        print(f"    - {line}")
    if len(found) > 50:
        print(f"    ... and {len(found) - 50} more")


def cmd_bundle_check(args) -> int:
    from . import bundle as B

    path = B.bundle_path(Path(args.bundle_dir).expanduser())
    if not path.is_file():
        _err(f"No bundle.json at {args.bundle_dir}.")
        return EXIT_NOT_FOUND
    errors = B.check_bundle(path)
    stale: list = []
    if errors:
        try:
            errors, stale = B.validate_allowing_stale(B.load_bundle(path))
        except B.BundleInvalid:
            pass
    if errors:
        print(f"INVALID: the bundle does not meet {B.FORMAT_ID} {B.FORMAT_VERSION} ({len(errors)} error(s) shown):")
        for e in errors:
            print(f"  - {e}")
        return EXIT_INVALID
    if stale:
        # STALE is not INVALID: an older build stored it, and this build can write more fields.
        # There is no exit code of its own (§10), so it is non-zero (EXIT_INVALID) and says so.
        bundle = B.load_bundle(path)
        print(f"STALE: this bundle (format {bundle.get('format_version')}) was stored by an older build; it is otherwise "
              f"valid against {B.FORMAT_ID} {B.FORMAT_VERSION}, but {len(stale)} value(s) are eligible differently under this build:")
        for x in stale[:50]:
            print(f"  - {x['kind']} {x['id']} ({x['target_field_path']}, {x['value_state']}): "
                  f"eligible {str(x['eligible_before']).lower()} -> {str(x['eligible_now']).lower()}: {x['reason']}")
        if len(stale) > 50:
            print(f"  ... and {len(stale) - 50} more")
        print("  Remedy: any change re-derives it under this build and logs each value in `eligibility_rederived`; "
              "`isaac bundle build-records` does that under the bundle lock before composing.")
        if B.needs_format_upgrade(bundle):
            print(f"  On that write: {B.upgrade_statement(bundle.get('format_version'), B._added_since(bundle.get('format_version')), B.import_rules_missing(bundle), B.quick_merge_runs(bundle), B.average_title_runs(bundle), B.processed_title_runs(bundle))}.")
        else:  # the same format: only the export target's allowed values re-derive them (bundle.allowed_list_rederivations)
            print("  On that write: the format stays the same; only these values' eligibility is re-derived and logged.")
        _print_non_finite(bundle)
        print("  Exit code 1 (EXIT_INVALID): the CLI has no exit code of its own for STALE.")
        return EXIT_INVALID
    bundle = B.load_bundle(path)
    # the value states as this build reads them (M1, c6-r): a beamtime-wide notes value an older build stored as
    # extracted is held for review in memory (nothing is written); the next change stores it and logs it
    held = B.hold_beamtime_wide_statements(bundle)
    states: dict[str, int] = {}
    for c in bundle["candidates"]:
        states[c["value_state"]] = states.get(c["value_state"], 0) + 1
    b = bundle["bounds"]
    print(f"VALID: meets {B.FORMAT_ID} {B.FORMAT_VERSION} (schema, bounds, references, value states).")
    print(f"  value states: {', '.join(f'{k} {v}' for k, v in sorted(states.items()))}")
    if (bundle.get("counts") or {}).get("filled"):
        # 1.18.0: candidates AND missing values a registered rule filled (counts.filled), not asked
        print(f"  filled by a rule (candidates and missing values, not asked): {bundle['counts']['filled']}")
    if (bundle.get("counts") or {}).get("guessed"):
        # 1.22.0 (DEC-100): guessed from a checked inferred reading (yellow), not asked
        print(f"  guessed from a Claude reading (yellow, not asked; listed apart in the review): {bundle['counts']['guessed']}")
    print(
        f"  bounds: {len(bundle['runs'])}/{b['max_runs']} runs, "
        f"{len(bundle['candidates'])}/{b['max_candidates']} candidates, "
        f"{b['evidence_windows_truncated']} evidence windows truncated, "
        f"{b['strings_truncated']} strings clamped"
    )
    for u in bundle.get("format_upgrades") or ():
        print(f"  {u['statement']} (by a {u['derived_by_format_version']} build, {u['upgraded_utc']}).")
    if held:
        print(f"  This build {B.held_statement(len(held))} (in memory: nothing is written), and the value states above "
              "count them so. An older build stored them as extracted: the next change to the bundle stores them held "
              "and logs each in `eligibility_rederived`.")
    older_merged = B.older_build_merged_groups(bundle)
    if older_merged:
        print(f"  {len(older_merged)} record group(s) ({', '.join(older_merged[:5])}{' …' if len(older_merged) > 5 else ''}) are "
              "stored as merged by an older build, for a merge decision no regroup has applied yet: valid history. This "
              "build reads them as proposed with the merge pending; the next change to the bundle rewrites them so, and "
              "`isaac bundle group <bundle_dir> --regroup` applies the merge or says why not.")
    _print_non_finite(bundle)
    print("  This bundle is not an official ISAAC record; official validation does not apply to it.")
    return EXIT_OK


# --- LOCAL-2: mutations, records, upload -------------------------------------------------


def _print(obj: Any) -> None:
    if isinstance(obj, str):  # a page already written as text (`bundle questions --plain`)
        print(obj, end="")
        return
    print(json.dumps(obj, indent=1, ensure_ascii=False))


def _mutation(fn) -> int:
    from . import mutations as M
    from . import records as R

    try:
        result = fn()
    except M.OffListRefused as exc:
        if exc.kept is None:
            _err(str(exc))
            return exc.code
        # r5f L6: `--as-said` KEPT the scientist's word as a vocabulary request: that is what was asked, so it exits 0
        # and says so FIRST. No decision and no value was recorded, and the statement says that too.
        _print({"vocabulary_request_kept": exc.kept["request_id"], "decision_recorded": False,
                "statement": exc.kept_statement(exc.kept.get("reach") or "")})
        return EXIT_OK
    except (M.MutationRefused, R.RecordsRefused) as exc:
        _err(str(exc))
        return exc.code
    if result is not None:
        _print(result)
    return EXIT_OK


def _read_findings(path: str) -> Any:
    from . import mutations as M

    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise M.MutationRefused(f"The findings file cannot be read as JSON: {type(exc).__name__}", code=EXIT_NOT_FOUND) from exc


def cmd_bundle_status(args) -> int:
    """``isaac bundle status <dir> [--json]``: where the import stands (:mod:`.status`). Reads only: nothing is written,
    and nothing it prints is a parser value."""
    from . import mutations as M
    from . import status as ST

    try:
        out = ST.status(Path(args.bundle_dir).expanduser(), shown_as=args.bundle_dir)
    except M.MutationRefused as exc:
        _err(str(exc))
        return exc.code
    if args.json:
        _print(out)
    else:
        print("\n".join(out["lines"]))
    return EXIT_OK


def cmd_bundle_consent(args) -> int:
    """``isaac bundle consent <dir> --by "<name>" [--withdraw] [--note ...]`` (1.17.0, ``mutations.record_consent``)."""
    from . import mutations as M

    return _mutation(lambda: M.record_consent(Path(args.bundle_dir).expanduser(), by=args.by, withdraw=args.withdraw,
                                              note=args.note))


def cmd_bundle_doubts(args) -> int:
    """``isaac bundle doubts <dir> [--confirm <id>]... [--by NAME] [--orcid] [--note] [--dry-run]`` (1.29.0,
    ``answer_doubts``): with no ``--confirm``, the answers worth a check now (reads only); with ``--confirm``, the
    scientist's yes, after the list was read to them, that the named answers stand (``--by`` required)."""
    from . import answer_doubts as AD

    bundle_dir = Path(args.bundle_dir).expanduser()
    if not args.confirm:
        given = [flag for flag, v in (("--by", args.by), ("--orcid", args.orcid), ("--note", args.note))
                 if v is not None] + (["--dry-run"] if args.dry_run else [])
        if given:
            _err(f"{', '.join(given)} {'goes' if len(given) == 1 else 'go'} with --confirm <id>: the answers worth a "
                 "check the scientist said stand. Nothing was recorded.")
            return EXIT_USAGE
        return _mutation(lambda: AD.listing(bundle_dir))
    return _mutation(lambda: AD.confirm(bundle_dir, args.confirm, by=args.by, orcid=args.orcid, note=args.note,
                                        dry_run=args.dry_run))


def cmd_bundle_check_readings(args) -> int:
    """``isaac bundle check-readings <dir> <findings.json> [--root <folder>]``: every finding's quote held against the
    file it cites (:mod:`.reading_check`), the report ``annotate --from-readings`` prints. Reads only. Exit 0 when
    every quote was found, 1 when any was not."""
    from . import mutations as M

    def run():
        with M.locked(Path(args.bundle_dir)):
            bundle = M.load(Path(args.bundle_dir))
        root = M.quote_root(bundle, args.root)
        if root is None:
            raise M.MutationRefused(M.NO_QUOTE_ROOT.replace(" Nothing was recorded.", ""), code=EXIT_USAGE)
        out = M.check_readings(bundle, _read_findings(args.findings), root)
        out.pop("_by_finding", None)
        return out

    try:
        report = run()
    except M.MutationRefused as exc:
        _err(str(exc))
        return exc.code
    _print(report)
    return EXIT_OK if not report["failed"] else EXIT_INVALID


def cmd_bundle_annotate(args) -> int:
    from . import mutations as M

    def refuse(message: str):
        raise M.MutationRefused(message)

    if args.from_readings:
        if args.target or args.value is not None or args.blind:
            return _mutation(lambda: refuse("--from-readings takes its targets and values from the file, and a reading pass is not blind; drop --target/--value/--blind."))

        def run():
            return M.annotate_from_readings(Path(args.bundle_dir), _read_findings(args.from_readings), model_id=args.model,
                                            apply=args.apply, root=args.root)

        return _mutation(run)
    if args.root:
        return _mutation(lambda: refuse("--root goes with --from-readings: it is the folder the findings' quotes are checked against."))
    if args.apply:
        return _mutation(lambda: refuse("--apply goes with --from-readings; a single --target reading is recorded at once."))
    if not args.target:
        return _mutation(lambda: refuse("annotate needs --target, or --from-readings <findings.json>."))
    return _mutation(
        lambda: M.annotate(
            Path(args.bundle_dir),
            target_id=args.target,
            value=M.parse_value(args.value, args.json),
            excerpt_locator=args.excerpt_locator,
            source_id=args.source_id,
            model_id=args.model,
            blind=args.blind,
            rationale=args.rationale or "",
        )
    )


def _targets_from(args) -> list[str]:
    from . import mutations as M

    # c15b M2: --target may be given once per target (a template import offers one command for a whole cell)
    targets = list(args.target) if isinstance(args.target, list) else [args.target] if args.target else []
    if args.targets_file:
        try:
            text = Path(args.targets_file).read_text(encoding="utf-8")
        except OSError as exc:
            raise M.MutationRefused(f"--targets-file cannot be read: {type(exc).__name__}", code=6) from exc
        try:
            parsed = json.loads(text)
            ids = parsed if isinstance(parsed, list) else parsed.get("targets", [])
        except ValueError:
            ids = [line.strip() for line in text.splitlines() if line.strip() and not line.startswith("#")]
        if not all(isinstance(i, str) for i in ids):
            raise M.MutationRefused("--targets-file must list target ids.")
        targets.extend(ids)
    return targets


def cmd_bundle_questions(args) -> int:
    from . import answer_memory as AM
    from . import mutations as M
    from . import plain_asks as PA
    from . import question_context as QC
    from . import questions as Q

    if args.limit < 1 or args.limit > MAX_LIMIT or args.offset < 0:
        _err(f"--limit must be 1..{MAX_LIMIT} and --offset must be >= 0.")
        return EXIT_USAGE
    if getattr(args, "detail", False) and not getattr(args, "plain", False):
        _err("--detail goes with --plain (the JSON page always carries each question's full text).")
        return EXIT_USAGE

    no_context = getattr(args, "no_context", False) or getattr(args, "plain", False)

    def run():
        bundle = M.load(Path(args.bundle_dir))
        reports: dict = {}  # composed once: consolidate's reports are reused by the minimum below
        payload = Q.consolidate(bundle, compositions_out=reports)
        rows = Q.filter_questions(payload, scope=args.scope, blocking_only=args.blocking_only, reports=reports)
        # slice 5f: every condition that holds a group back is named with the question that settles it
        # (`groups_held`, on every page, --blocking-only too: a held group builds no record), and each listed question
        # that holds one says how many (`holds_groups`); the file-name counter question first: it is the gate
        held = Q.held_groups(bundle, payload)
        holds: dict[str, int] = {}
        for h in held:
            if h.get("informational"):
                continue  # a group that can never become a record is not asked
            for r in h["held_by"]:
                holds[r["question_id"]] = holds.get(r["question_id"], 0) + 1
        rows = [{**q, "holds_groups": holds[q["question_id"]]} if q["question_id"] in holds else q for q in rows]
        kept = [q for q in rows if not (args.skip_deferred and q.get("deferred"))]
        if getattr(args, "distinguishing_only", False):
            kept = [q for q in kept if q.get("completeness")]  # the local completeness tier (completeness.py)
        # r3a L5: a question about runs no live record group holds builds no record: counted, listed on request (or
        # when a run's own scope is asked for); the local questions screen hides them the same way (r3c LOW-3)
        kept, outside = Q.hide_outside_live_groups(kept, scope=args.scope, include=args.include_outside_live_groups)
        # C3: a question no answer takes to a record is counted in one line, listed on request
        kept, unreachable = Q.hide_not_reaching_a_record(kept, include=getattr(args, "include_unreachable", False))
        # r6 I1: a per-group question a listed beamtime-wide question answers at once is counted, listed on request
        kept, folded = Q.fold_answered_at_once(kept, scope=args.scope, include=getattr(args, "each_group", False))
        page = kept[args.offset : args.offset + args.limit]
        minimum = Q.minimum_answers_for_one_group(payload, bundle, scope=args.scope, bundle_dir=Path(args.bundle_dir),
                                                  reports=reports)
        # EARLIER ANSWERS (answer_memory, on by default): an additive hint on the page's questions, after the counts and
        # the paging, so no id, count, blocking status or text changes; nothing when the memory is off. A READ: it
        # never writes the memory (only a write remembers, answer_memory.after_write)
        page = AM.annotate(page, bundle)
        earlier = AM.exposures(page)
        minimum = AM.annotate_minimum(minimum, payload, bundle, exposed=earlier)
        # PLAIN ASKS (plain_asks): each question's one-sentence ask, options and suggestion, ADDED beside its text
        page = PA.annotate(page, bundle, Path(args.bundle_dir), payload)
        # QUESTION CONTEXT (question_context): the evidence beside each question (quotes, values, plots, images, file
        # names), compact; additive, after the counts and the paging. --no-context leaves it out
        context_shown: list = []
        # --plain prints no context, so it records no exposure for any
        if not no_context:
            page, context_shown = QC.annotate(page, bundle, Path(args.bundle_dir), full=False)
            page = [{**q, "context": QC.with_files(q["context"], Path(args.bundle_dir))} if q.get("context") else q
                    for q in page]
            minimum, more = QC.annotate_minimum(minimum, payload, bundle, Path(args.bundle_dir), full=False)
            minimum = _minimum_with_files(minimum, Path(args.bundle_dir))
            context_shown += more
        # HINTS SHOW PARSER LITERALS: that is an exposure, recorded before printing — and so do the values the
        # nearest record's warnings state (c7-r MED-4)
        shown = list(_question_exposures(page, bundle)) + Q.minimum_exposures(minimum)
        # ...and so does every earlier answer shown (answer_memory), and every file value a context states
        # (question_context), each under its own command: all recorded in ONE write, in that order
        _expose_each(Path(args.bundle_dir), [(shown, "bundle questions"),
                                             (list(dict.fromkeys(earlier)), AM.EXPOSURE_COMMAND),
                                             (list(dict.fromkeys(context_shown)), QC.EXPOSURE_COMMAND)])
        report = {
            "format": payload["format"], "format_version": payload["format_version"],
            "blocking_basis": payload["blocking_basis"],
            # THE SCOPE'S counts (every question --scope selects, before --blocking-only / --skip-deferred), and the
            # whole bundle's under their own name
            "counts": Q.scope_counts(payload, args.scope, reports),
            **({"counts_whole_bundle": payload["counts"]} if args.scope else {}),
            # finding 1: the LOCAL completeness gate, said beside the counts (its questions are listed right after the
            # blocking ones, each with `completeness`)
            **({"record_completeness": payload["record_completeness"]} if payload.get("record_completeness") else {}),
            "total": len(kept), "offset": args.offset, "limit": args.limit, "returned": len(page),
            "omitted_before": min(args.offset, len(kept)),
            "omitted_after": max(0, len(kept) - args.offset - len(page)),
            **_more(len(kept) - args.offset - len(page), args.offset + len(page)),
            **({"skipped_deferred": sum(1 for q in rows if q.get("deferred"))} if args.skip_deferred else {}),
            **Q.hidden_outside_live_groups(outside, "--include-outside-live-groups"),
            **Q.not_listed(unreachable, "--include-unreachable"),
            **Q.folded_answered_at_once(folded, "--each-group"),
            "minimum_for_one_group": minimum,
            # slice 5f: every group held back, each reason with the question (id) and command that settles it
            "groups_held": {"total": sum(1 for h in held if not h.get("informational")),
                            "not_asked": sum(1 for h in held if h.get("informational")),
                            "groups": held[:20], "more": max(0, len(held) - 20),
                            "questions_first": Q.held_question_ids(held)[:20],
                            "note": ("a proposed group no rule took is held by these; each `question_id` is a question "
                                     "listed here, a merge candidate, or `held-<group>` (a decision on the group "
                                     "itself). " + ("The file-name counter question holds them: ask it FIRST and "
                                                    "alone, then regroup." if any(r.get("first") for h in held
                                                                                  for r in h["held_by"]) else ""))},
            **({} if no_context else {"context_note": QC.NOTE + " `bundle show <dir> question <id>` shows the "
                                                           "full context; --no-context leaves it out."}),
            **({"questions": page} if args.with_targets else _compact_page(page)),
            "plain_asks": {"note": "each question's `ask`, `answer` (its options) and `suggested` are its plain form; `text` "
                                   "is the full wording for the tool (`--plain` prints the plain form; `--plain --detail` "
                                   "adds the full text)",
                           "without_ask": PA.missing(page)},
        }
        return PA.render(report, detail=args.detail) if getattr(args, "plain", False) else report

    return _mutation(run)


def _expose_each(bundle_dir: Path, batches) -> None:
    """Record each ``(targets, command)`` batch's exposures as ``mutations.expose_and_load`` records one, all in ONE
    write and in order (a large bundle is validated and written once, not once per command)."""
    from . import mutations as M

    batches = [(list(targets), command) for targets, command in batches if targets]
    if not batches:
        return
    M.record_exposures(bundle_dir, batches)  # 1.17.0: beside bundle.json, which a read never writes


def _minimum_with_files(minimum, bundle_dir: Path):
    """The minimum's contexts with each plot's and image's file to open with Read (question_context.with_files)."""
    from . import question_context as QC

    if not minimum:
        return minimum
    for m in minimum.get("questions") or ():
        if m.get("context"):
            m["context"] = QC.with_files(m["context"], bundle_dir)
    for k, items in (minimum.get("decision_context") or {}).items():
        minimum["decision_context"][k] = QC.with_files(items, bundle_dir)
    return minimum


#: How many of a long id list a compact question keeps (the count says how many there are).
_COMPACT_KEEP = 5
#: Keys a compact question leaves out when they hold nothing (null, false, empty).
_COMPACT_DROP_EMPTY = frozenset({"partition", "hints", "field_hints", "answers_differ", "allowed_values", "asked_again",
                                 "targets_without_a_value", "targets_with_an_unfit_value"})


def _compact_page(page: Sequence[Mapping]) -> dict:
    """THE DEFAULT PAGE: each question compact (:func:`_compact_question`), and what repeats from question to
    question said ONCE — the allowed values per field (``allowed_values_by_field``: a question's ``allowed_values``
    / ``field_allowed_values`` are there, under its field) and each kind's allowed decisions
    (``allowed_decisions_by_kind``: a question lists ``allowed_decisions`` only where it differs) — and each hint
    kind's standing note (``hint_notes``: a hint carries ``note`` only where it says something else)."""
    from . import questions as Q

    notes: dict[str, str] = {}

    def lean(hints):
        out = []
        for h in hints or ():
            kind, note = h.get("kind"), h.get("note")
            if isinstance(kind, str) and isinstance(note, str) and notes.setdefault(kind, note) == note:
                h = {k: v for k, v in h.items() if k != "note"}
            out.append(h)
        return out

    by_field: dict[str, list] = {}
    deprecated: dict[str, dict] = {}  # r5e M5: each field's deprecated terms, once, beside its allowed values
    by_kind = {q["kind"]: list(Q.ALLOWED_DECISIONS.get(q["kind"], ())) for q in page}
    out = []
    for q in page:
        c = _compact_question(q)
        if c.get("allowed_values") and c.get("target_field_path"):
            by_field[c["target_field_path"]] = c.pop("allowed_values")
        for f, values in (c.pop("field_allowed_values", None) or {}).items():
            by_field[f] = values
        if c.get("deprecated_values") and c.get("target_field_path"):
            deprecated[c["target_field_path"]] = c.pop("deprecated_values")
        deprecated.update(c.pop("field_deprecated_values", None) or {})
        if c.get("allowed_decisions") == by_kind.get(c["kind"]):
            del c["allowed_decisions"]
        if c.get("hints"):
            c["hints"] = lean(c["hints"])
        if c.get("field_hints"):
            c["field_hints"] = {f: lean(hs) for f, hs in c["field_hints"].items()}
        if c.get("earlier_answers"):
            c["earlier_answers"] = lean(c["earlier_answers"])
        out.append(c)
    return {"targets": ("counted: each question's targets_count, scopes_count and groups_count (--with-targets lists "
                        "them; `decide --question` resolves them itself); allowed values are listed once per field "
                        "in allowed_values_by_field (a deprecated one is named in deprecated_values_by_field: still allowed, "
                        "never offered), allowed decisions once per kind in allowed_decisions_by_kind, and "
                        "each hint kind's note once in hint_notes"),
            "allowed_values_by_field": dict(sorted(by_field.items())),
            **({"deprecated_values_by_field": dict(sorted(deprecated.items()))} if deprecated else {}),
            "allowed_decisions_by_kind": by_kind,
            "hint_notes": notes, "questions": out}


def _compact_question(q: Mapping) -> dict:
    """A question as `bundle questions` prints it by default: its target id lists (``targets``,
    ``per_scope_targets``, an optional-values question's per-field ids, the groups it blocks) are COUNTED, not
    listed — `decide --question` resolves them itself, and they were most of the page. ``--with-targets`` prints
    them in full."""
    out = {k: v for k, v in q.items() if k not in ("targets", "per_scope_targets", "blocks_group_ids", "stated_utc_candidates")
           # nothing said by an empty value: left out (the full question, --with-targets, keeps every key)
           and not (k in _COMPACT_DROP_EMPTY and not v)}
    if isinstance(out.get("applies_to"), Mapping) and not out["applies_to"].get("runs_outside_live_groups"):
        out["applies_to"] = {k: v for k, v in out["applies_to"].items() if k != "runs_outside_live_groups"}
    pst = q.get("per_scope_targets") or {}
    if isinstance(out.get("completeness"), Mapping):  # its group ids are counted (`groups`), like every target list
        out["completeness"] = {k: v for k, v in out["completeness"].items() if k != "group_ids"}
    out["targets_count"] = len(q.get("targets") or ())
    out["scopes_count"] = len(pst)
    # the groups it REACHES (applies_to.groups: a beamtime-wide question reaches every live group, c10-m), less those
    # that keep their own, differing answer (c10-r: as `decide` says it, "N of M"; groups_total is M)
    applies = q.get("applies_to") or {}
    out["groups_count"] = applies.get("groups_reached", applies.get("groups", sum(1 for s in pst if s.startswith("group:"))))
    if "groups_reached" in applies:
        out["groups_total"] = applies.get("groups")
    if q.get("kind") == "optional_values" and isinstance(q.get("fields"), Mapping):
        out["fields"] = {f: len(ids) for f, ids in q["fields"].items()}
    scopes = q.get("confirmable_scopes")
    if isinstance(scopes, list) and len(scopes) > _COMPACT_KEEP:
        out["confirmable_scopes"] = scopes[:_COMPACT_KEEP]
        out["confirmable_scopes_count"] = len(scopes)
    return out


def _positions(raw: str | None):
    from . import mutations as M

    from .grouping import LAST_POSITION

    if raw is None:
        return None
    try:
        return [LAST_POSITION if x.strip().casefold() == "last" else int(x) for x in raw.split(",") if x.strip()]
    except ValueError as exc:
        raise M.MutationRefused("--positions must be whole numbers or `last` (the last token, whatever the name's length) "
                                "separated by commas, e.g. 2,3 or last.") from exc


def _earlier_answer_note(args) -> str | None:
    """``--from-earlier-answer``: the note saying the value was confirmed from an earlier beamtime's answer, checked
    against the question it answers (its field) and the value given (answer_memory.provenance_note)."""
    from . import answer_memory as AM
    from . import mutations as M
    from . import questions as Q

    if not args.from_earlier_answer:
        return args.note
    value = M.parse_value(args.value, args.json)
    field = None
    if args.question:
        payload = Q.consolidate(M.load(Path(args.bundle_dir)), include_answered=True, explain_counter=False)
        asked = Q.question(payload, args.question)
        if asked is None:
            raise M.MutationRefused(f"No question {args.question!r} in this bundle. Nothing was recorded.")
        field = AM.field_of_question(asked, args.field)
    elif args.decision == "set_clock_time_zone":
        field = AM.CLOCK_ZONE_FIELD
    else:
        raise M.MutationRefused("--from-earlier-answer goes with --question <id> (or --target experiment --decision "
                                "set_clock_time_zone). Nothing was recorded.")
    try:
        return AM.provenance_note(args.from_earlier_answer, decision=args.decision, value=value, field=field,
                                  note=args.note)
    except AM.MemoryRefused as exc:
        raise M.MutationRefused(str(exc), code=exc.code) from None


def cmd_bundle_decide(args) -> int:
    from . import answer_doubts as AD
    from . import answer_memory as AM
    from . import mutations as M

    def run():
        # an answer a person gives NOW is remembered for later beamtimes while the memory is on (answer_memory, on by
        # default): the decisions this write adds and, the first time the memory sees this bundle, its earlier ones
        before = AM.snapshot(Path(args.bundle_dir))
        result = decide_many() if getattr(args, "answers", None) else decide()
        learned = AM.after_write(Path(args.bundle_dir), before) if isinstance(result, dict) else None
        return {**result, "answer_memory": learned} if learned is not None else result

    def decide_many():
        # 1.24.0 (slice 5c, item 5): several answers, ONE write (mutations.one_write)
        try:
            answers = json.loads(Path(args.answers).expanduser().read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise M.MutationRefused(f"--answers is not a readable JSON file ({exc.__class__.__name__}). Nothing was "
                                    "recorded.") from None
        if not isinstance(answers, list) or not answers or not all(isinstance(a, dict) for a in answers):
            raise M.MutationRefused("--answers holds a JSON list of answers, each an object. Nothing was recorded.")
        if args.question or args.target or args.targets_file or args.from_earlier_answer:
            raise M.MutationRefused("--answers names its questions and targets itself; --question, --target, "
                                    "--targets-file and --from-earlier-answer go without it. Nothing was recorded.")
        if getattr(args, "expected_version", None):
            raise M.MutationRefused("--expected-version goes with --target, --targets-file or --question, not with "
                                    "--answers. Nothing was recorded.")

        def step(a: Mapping):
            bad = sorted(set(a) - {"question", "target", "decision", "value", "field", "only", "note"})
            if bad or bool(a.get("question")) == bool(a.get("target")):
                raise M.MutationRefused(f"an answer names exactly one of question or target, and only question, target, "
                                        f"decision, value, field, only, note ({', '.join(bad) or 'neither or both'}). "
                                        "Nothing was recorded for it.")
            decision = a.get("decision") or args.decision
            note = a.get("note") or args.note
            if a.get("question"):
                only = a.get("only")
                return M.decide_question(Path(args.bundle_dir), question_id=str(a["question"]),
                                         only=only if isinstance(only, str) else None,
                                         only_scopes=list(only) if isinstance(only, list) else None,
                                         field=a.get("field"), decision=decision, value=a.get("value"), by=args.by,
                                         orcid=args.orcid, note=note)
            targets = a["target"] if isinstance(a["target"], list) else [a["target"]]
            return M.decide(Path(args.bundle_dir), target_ids=[str(t) for t in targets], decision=decision,
                            value=a.get("value"), by=args.by, orcid=args.orcid, note=note)

        def guarded(a: Mapping):
            try:
                return {"answer": a, "result": step(a)}
            except M.MutationRefused as exc:
                return {"answer": a, "refused": str(exc), "code": exc.code}

        done = M.one_write(Path(args.bundle_dir), [(lambda a=a: guarded(a)) for a in answers])
        for d in done:  # each answer's doubts are said once, in the one list below, not again in its own line
            r = d.get("result")
            if isinstance(r, dict) and r.get("doubts"):
                r["statement"] = AD.without_sentence(r.get("statement"), r["doubts"])
        refused = [d for d in done if "refused" in d]
        statement = (f"{len(done) - len(refused)} of {len(done)} answer(s) recorded with one write of the bundle"
                     + (f"; {len(refused)} refused (each says why; nothing was recorded for them)" if refused else "")
                     + ".")
        # answers worth a check: ONE list for every answer of the file, each line naming its answer
        doubts = AD.bulk_summary([{"where": f"answer {i + 1}", "doubts": (d.get("result") or {}).get("doubts") or []}
                                  for i, d in enumerate(done)])
        if doubts is not None:
            statement = f"{statement} {doubts['statement']}"
        return {"answers": len(done), "recorded": len(done) - len(refused), "refused": len(refused),
                "results": done, **({"doubts": doubts} if doubts is not None else {}), "statement": statement}

    def decide():
        note = _earlier_answer_note(args)
        try:
            split = json.loads(args.split_into) if args.split_into else None
        except ValueError as exc:
            raise M.MutationRefused(f"--split-into is not valid JSON: {exc}") from exc
        targets = _targets_from(args)
        positions = _positions(args.positions)
        if args.question and getattr(args, "accept_shift", None) is not None:
            raise M.MutationRefused("--accept-shift goes with --target <group id> --decision approve_calibration. "
                                    "Nothing was recorded.")
        if args.same_sample and not args.question:
            raise M.MutationRefused("--same-sample goes with --question <the sample-id question> --only group:<id>. "
                                    "Nothing was recorded.")
        if getattr(args, "names_differ_ok", False) and not args.same_sample:
            raise M.MutationRefused("--names-differ-ok goes with --same-sample. Nothing was recorded.")
        if args.same_reading and not args.question:
            raise M.MutationRefused("--same-reading goes with --question <id> (a question that names a "
                                    "same_reading_group). Nothing was recorded.")
        if args.question:
            # the question is resolved to its targets under the write's own lock (mutations.decide_question,
            # shared with the local questions screen)
            return M.decide_question(
                Path(args.bundle_dir),
                question_id=args.question,
                # r8: several --only answer each named scope with the one decision (all or nothing)
                only=args.only[0] if args.only and len(args.only) == 1 else None,
                only_scopes=list(args.only) if args.only and len(args.only) > 1 else None,
                field=args.field,
                extra_targets=targets,
                same_reading=args.same_reading,
                same_sample=args.same_sample,
                names_differ_ok=getattr(args, "names_differ_ok", False),
                decision=args.decision,
                value=M.parse_value(args.value, args.json),
                by=args.by,
                orcid=args.orcid,
                note=note,
                split_into=split,
                merge_with=args.merge_with,
                qc_status=args.qc_status,
                qc_note=args.qc_note,
                element=args.element,
                edge=args.edge,
                positions=positions,
                same_conditions=args.same_conditions,
                as_said=args.as_said,
                expected_version=getattr(args, "expected_version", None),
            )
        value = M.parse_value(args.value, args.json)
        if getattr(args, "scans", None) is not None or args.decision == "set_scan_decision":
            if args.decision != "set_scan_decision":
                raise M.MutationRefused("--scans goes with --target <group id> --decision set_scan_decision --value "
                                        "keep|drop. Nothing was recorded.")
            value = {"decision": value, "scans": [x.strip() for x in str(args.scans or "").split(",") if x.strip()]}
        return M.decide(
            Path(args.bundle_dir),
            target_ids=targets,
            decision=args.decision,
            value=value,
            by=args.by,
            orcid=args.orcid,
            note=note,
            split_into=split,
            merge_with=args.merge_with,
            qc_status=args.qc_status,
            qc_note=args.qc_note,
            element=args.element,
            edge=args.edge,
            positions=positions,
            same_conditions=args.same_conditions,
            as_said=args.as_said,
            accept_shift=getattr(args, "accept_shift", None),
            e0_measured=getattr(args, "e0_measured", False),
            expected_version=getattr(args, "expected_version", None),
        )

    return _mutation(run)


def cmd_bundle_crosscheck_plan(args) -> int:
    from . import mutations as M

    def run():
        plan = M.crosscheck_plan(M.load(Path(args.bundle_dir)))
        items = plan["items"]
        plan["offset"], plan["limit"] = args.offset, args.limit
        plan["items"] = items[args.offset : args.offset + args.limit]
        plan["returned"] = len(plan["items"])
        plan["omitted_before"] = min(args.offset, len(items))
        plan["omitted_after"] = max(0, len(items) - args.offset - plan["returned"])
        plan.update(_more(plan["omitted_after"], args.offset + plan["returned"]))
        return plan

    return _mutation(run)


def cmd_bundle_fields(args) -> int:
    """``isaac bundle fields <dir>`` (slice 5d, finding 9): the field paths a findings file may name in this bundle,
    with their plain names and how many runs each reaches. Reads only; prints no value."""
    from . import mutations as M
    from . import suggestions as S

    def run():
        with M.locked(Path(args.bundle_dir)):
            bundle = M.load(Path(args.bundle_dir))
        return S.loadable_fields(bundle)

    return _mutation(run)


def cmd_bundle_excerpt(args) -> int:
    from . import mutations as M

    return _mutation(lambda: M.excerpt(M.load(Path(args.bundle_dir)), args.id, source=args.source))


def cmd_bundle_reveal(args) -> int:
    from . import mutations as M

    return _mutation(lambda: M.reveal(Path(args.bundle_dir), args.id))


#: How many drafts and skipped groups ``bundle build-records`` prints in full by default (``--full`` prints all).
BUILD_ROWS_SHOWN = 3


def compact_build(result: Mapping) -> dict:
    """``bundle build-records``'s reply as counts: drafts complete / incomplete, why (counted), which required
    fields are missing (counted), the first :data:`BUILD_ROWS_SHOWN` drafts and where the rest are. Measured on a
    real BL6-2c bundle: 78 drafts and 116 skipped groups printed 52 KB."""
    from . import records as R

    drafts = list(result.get("drafts") or ())
    skipped = list(result.get("skipped_groups") or ())
    if len(drafts) <= BUILD_ROWS_SHOWN and len(skipped) <= BUILD_ROWS_SHOWN:
        return dict(result)
    rows = [{"verdict": "complete" if d.get("complete") else "incomplete",
             "processing_blocker": d.get("processing_blocker") or ("processing_not_applicable" if d.get("blocked") else None),
             "missing_required": d.get("missing_required")} for d in drafts]
    by_reason, by_field = R.refusal_counts(rows)
    disagreeing = sum(1 for d in drafts if d.get("disagreements"))
    if disagreeing:
        by_reason["disagreements"] = disagreeing
    by_status: dict[str, int] = {}
    for g in skipped:
        by_status[g.get("status")] = by_status.get(g.get("status"), 0) + 1
    out = {k: v for k, v in result.items() if k not in ("drafts", "skipped_groups")}
    out.update(
        drafts_total=len(drafts),
        complete=sum(1 for d in drafts if d.get("complete")),
        incomplete=sum(1 for d in drafts if not d.get("complete")),
        by_reason=by_reason,
        missing_required_by_field=by_field,
        drafts=drafts[:BUILD_ROWS_SHOWN],
        drafts_omitted=max(0, len(drafts) - BUILD_ROWS_SHOWN),
        skipped_groups_total=len(skipped),
        skipped_by_status=dict(sorted(by_status.items(), key=lambda kv: str(kv[0]))),
        skipped_reason=_skipped_reason(result),
        full_list=(f"{R.DRAFTS_DIR}/index.json lists every draft and skipped group; pass --full to print them all. "
                   "`isaac bundle validate <bundle_dir>` says why each draft is not exportable."),
    )
    return out


def _skipped_reason(result: Mapping) -> str:
    """Slice 5f: why groups were skipped, true since groups can be taken by rule (1.23.0): a group becomes a draft when
    the scientist confirmed it or the clean-group rule took it; the gate holding the others is named (the file-name
    counter question first, as it holds every group while it is open)."""
    from . import bundle as B

    reasons = [str(g.get("reason") or "") for g in result.get("skipped_groups") or ()]
    counter = sum(1 for r in reasons if "counter question" in r)
    base = ("a record group becomes a draft when the scientist confirmed it or the clean-group rule took it "
            f"({B.GROUP_CLEAN_RULE_ID}, yellow)")
    if counter:
        return (base + f"; {counter} group(s) wait on the file-name counter question, which holds every group while it "
                "is open: ask it first (`isaac bundle questions <bundle_dir> --scope experiment`), then "
                "`isaac bundle group <bundle_dir> --regroup`")
    return base + "; each skipped group's `reason` says what holds it (`isaac bundle list <bundle_dir> groups`)"


def cmd_bundle_build_records(args) -> int:
    from . import records as R

    def run():
        result = R.build_records(Path(args.bundle_dir), test_marker=args.test_marker, full=args.full)
        return result if args.full else compact_build(result)

    return _mutation(run)


def cmd_bundle_review(args) -> int:
    """``isaac bundle review <dir> [--field <path>] [--limit N] [--json]``: the end review of the built records (1.21.0,
    DEC-99; :mod:`.review`). Reads only. ``--accept --by "<name>"`` previews the ONE review decision over every value
    it lists; ``--apply`` records it."""
    from . import mutations as M
    from . import review as RV

    bundle_dir = Path(args.bundle_dir).expanduser()
    if args.limit is not None and (args.limit < 1 or args.limit > MAX_LIMIT):
        _err(f"--limit must be 1..{MAX_LIMIT}.")
        return EXIT_USAGE
    if args.accept and args.limit is not None:
        _err("--accept records every value the review lists, so it does not take --limit: show the whole list first "
             "(`isaac bundle review <bundle_dir>`). Nothing was recorded.")
        return EXIT_USAGE
    if (args.apply or args.by or args.version or args.listing) and not args.accept:
        _err("--apply, --by, --listing and --version go with --accept. Nothing was recorded.")
        return EXIT_USAGE
    if args.out and not args.html:
        _err("--out goes with --html. Nothing was written.")
        return EXIT_USAGE
    if args.html:
        if args.accept or args.field or args.limit is not None:
            _err("--html writes the whole page; it does not take --accept, --field or --limit. Nothing was written.")
            return EXIT_USAGE
        from . import review_page as RP

        try:
            out = RP.write_page(bundle_dir, Path(args.out).expanduser() if args.out else None)
        except RV.ReviewRefused as exc:
            _err(str(exc))
            return exc.code
        except M.MutationRefused as exc:
            _err(str(exc))
            return exc.code
        code = EXIT_OK
        if not out.get("records"):
            # slice 5f: no record built: the page is still written (it shows what waits), and the exit and the reason
            # are review --json's (exit 1, "built no record"), so the two agree
            try:
                RV.review(bundle_dir, limit=1, shown_as=args.bundle_dir)
            except RV.ReviewRefused as exc:
                out = {**out, "no_record": str(exc),
                       "statement": out["statement"] + " " + str(exc)}
                code = exc.code
            except M.MutationRefused:
                pass
        if args.json:
            _print(out)
        else:
            print(out["statement"])
        if code != EXIT_OK:
            _err(out["no_record"])
        return code
    try:
        if args.accept:
            out = RV.accept(bundle_dir, by=args.by, orcid=args.orcid, note=args.note, fields=args.field,
                            apply=args.apply, listing=args.listing, expected_version=args.version,
                            shown_as=args.bundle_dir)
            _print(out)
            return EXIT_OK
        out = RV.review(bundle_dir, fields=args.field, limit=args.limit, shown_as=args.bundle_dir)
    except RV.ReviewRefused as exc:
        _err(str(exc))
        return exc.code
    except M.MutationRefused as exc:
        _err(str(exc))
        return exc.code
    if args.json:
        _print(out)
    else:
        print(RV.render(out))
    return EXIT_OK


def cmd_bundle_validate(args) -> int:
    """Exit 0 only when EVERY draft is exportable and there is at least one; 1 otherwise (each verdict printed)."""
    from . import records as R

    holder: dict = {}

    def run():
        holder["r"] = R.validate_records(Path(args.bundle_dir), full=args.full)
        return holder["r"]

    code = _mutation(run)
    verdicts = holder["r"]["verdicts"] if code == EXIT_OK else {}
    if code == EXIT_OK and (not verdicts or any(v != "exportable" for v in verdicts.values())):
        return EXIT_INVALID
    return code


#: r6h H1: how many REPEATED "ok" rows ``bundle export`` and ``bundle upload --dry-run`` print by default (``--full``
#: prints every row). A refused, withdrawn, replaced or restored row, and one with something of its own to say, is
#: always printed in full.
OK_ROWS_SHOWN = 3


def _said_key(text: Any) -> str:
    """A warning or note as said once (``records.group_by_text``): its question id is the one part that differs."""
    from . import records as R

    return R.fold_key(text)


def _repeated_texts(texts_per_row: Sequence[Sequence[Any]]) -> set[str]:
    """The texts (:func:`_said_key`) more than :data:`OK_ROWS_SHOWN` rows carry: what the reply's by-text summary
    says once with its count. A row carrying any other text (its own, or one only a few rows share) is listed."""
    counts: dict[str, int] = {}
    for texts in texts_per_row:
        for key in {_said_key(t) for t in texts}:
            counts[key] = counts.get(key, 0) + 1
    return {k for k, n in counts.items() if n > OK_ROWS_SHOWN}


def _lines_every_row_says(summaries: Sequence[Sequence[Any]]) -> list[str]:
    """The summary lines every one of two or more refused rows carries word for word, in the first row's order."""
    if len(summaries) < 2:
        return []
    common = set.intersection(*({str(x) for x in s} for s in summaries))
    return [str(x) for x in summaries[0] if str(x) in common]


def compact_export(result: Mapping) -> dict:
    """r6h H1: ``bundle export``'s DEFAULT reply. Every refused, withdrawn, replaced or restored row is listed in
    full, and so is every record with something of its own to say (a warning no more than :data:`OK_ROWS_SHOWN`
    records carry, more warnings than a row shows, a refreshed evidence file, an artifact refused). Only the REPEATED "ok" rows (written
    or unchanged, nothing of their own) are cut to the first :data:`OK_ROWS_SHOWN`; the counts, ``warnings_by_text``
    and ``portal_warnings`` already say what they carry. ``schemas_used`` (and the rows' one statement) is said once
    at the top when every row has the same; summary lines every refused row repeats are said once
    (``refused_every_summary_says``). ``refused_by_reason`` and ``missing_required_by_field`` are always there when a
    group was refused. Measured on a real BL15-2 bundle: 88 unchanged records printed 169 KB."""
    from . import records as R

    exported = [dict(r) for r in result.get("exported") or ()]
    refused = [dict(r) for r in result.get("refused") or ()]
    top: dict[str, Any] = {}
    if exported and all("schemas_used" in r for r in exported) and len(
            {json.dumps(r["schemas_used"], sort_keys=True) for r in exported}) == 1:
        top["schemas_used"] = exported[0]["schemas_used"]
        for r in exported:
            del r["schemas_used"]
    if exported and all("statement" in r for r in exported) and len({r["statement"] for r in exported}) == 1:
        top["records_statement"] = exported[0]["statement"]
        for r in exported:
            del r["statement"]
    common = _repeated_texts([r.get("warnings") or () for r in exported])

    def has_its_own(r: Mapping) -> bool:
        return bool(r.get("export") not in ("new", "unchanged") or r.get("replaces_record_id") or r.get("restored_from_withdrawn")
                    or r.get("evidence_refreshed") or r.get("withdrawn") or r.get("warnings_omitted")
                    or any(not isinstance(a, str) for a in r.get("artifacts") or ())
                    or not {_said_key(t) for t in r.get("warnings") or ()} <= common)

    ok = [r for r in exported if not has_its_own(r)]
    keep = {id(r) for r in ok[:OK_ROWS_SHOWN]} | {id(r) for r in exported if has_its_own(r)}
    rows = [r for r in exported if id(r) in keep]
    shared = _lines_every_row_says([r.get("summary") or () for r in refused])
    if shared:
        for r in refused:
            r["summary"] = [x for x in r.get("summary") or () if str(x) not in set(shared)]
    out: dict[str, Any] = {}
    for k, v in result.items():
        if k == "exported":
            out.update(top)
            out["exported"] = rows
            if len(rows) < len(exported):
                out.update(
                    exported_shown=len(rows), exported_omitted=len(exported) - len(rows),
                    exported_full_list=(
                        "Each record left out here is ready with nothing of its own to say: written or unchanged, "
                        "replacing nothing, carrying only warnings many ready records carry (warnings_by_text, "
                        "portal_warnings, each with its record count). A replaced or restored record, and one with a warning of its own, is always "
                        "listed. Pass --full for every row; <out>/isaac-export/index.json lists every record id."))
        elif k == "refused":
            if refused:
                by_reason, by_field = R.refusal_counts(refused)
                out.update(refused_total=len(refused), refused_by_reason=by_reason, missing_required_by_field=by_field)
                if shared:
                    out["refused_every_summary_says"] = shared
            out["refused"] = refused
        else:
            out[k] = v
    return out


def compact_upload(plan: Sequence[Mapping]) -> dict:
    """r6h H1: ``bundle upload --dry-run``'s DEFAULT ``records``: every record that replaces an earlier one, or carries
    a note no more than :data:`OK_ROWS_SHOWN` records carry, in full; of the rest (the same two requests, only the body size and hash differ)
    the first :data:`OK_ROWS_SHOWN`; with the counts and the total body size. ``notes_by_text`` says the shared notes."""
    common = _repeated_texts([p.get("notes") or () for p in plan])

    def has_its_own(p: Mapping) -> bool:
        return bool(p.get("replaces_record_ids") or not {_said_key(t) for t in p.get("notes") or ()} <= common)

    ok = [p for p in plan if not has_its_own(p)]
    keep = {id(p) for p in ok[:OK_ROWS_SHOWN]} | {id(p) for p in plan if has_its_own(p)}
    rows = [p for p in plan if id(p) in keep]
    out: dict[str, Any] = {"records_total": len(plan),
                           "body_bytes_total": sum(int((p.get("requests") or [{}])[0].get("body_bytes") or 0) for p in plan)}
    if len(rows) < len(plan):
        out.update(records_shown=len(rows), records_omitted=len(plan) - len(rows),
                   records_full_list=("Each record left out here would be sent the same way as those shown (POST validate, "
                                      "then POST records only if it publishes); only its body size and sha256 differ, and its "
                                      "notes are ones many records carry (notes_by_text, with the count). A record that replaces an "
                                      "earlier one, or has a note of its own, is always listed. Pass --full for every row."))
    out["records"] = rows
    return out


def cmd_bundle_export(args) -> int:
    """Exit 0 only when nothing was refused; 1 when any draft was not exported."""
    from . import records as R

    holder: dict = {}

    def run():
        holder["r"] = R.export_records(Path(args.bundle_dir), Path(args.out),
                                       allow_indistinguishable=getattr(args, "allow_indistinguishable", False),
                                       by=getattr(args, "by", None), orcid=getattr(args, "orcid", None))
        return holder["r"] if args.full else compact_export(holder["r"])

    code = _mutation(run)
    if code == EXIT_OK and holder["r"]["refused"]:
        return EXIT_INVALID
    return code


def cmd_bundle_upload(args) -> int:
    """1.22.0 (DEC-100): THE FINAL CHECK comes first. When any record to be sent carries a yellow value (a guess, or a
    deduction no scientist confirmed: ``bundle.evidence_colour``), it lists them and sends nothing until the scientist's
    yes is given as ``--guesses-ok <digest> --by <name> --bundle <bundle_dir>`` over exactly that list; the yes is
    recorded in the bundle as one ``submit_with_guesses`` decision. Then the dry run, as before."""
    from . import records as R
    from . import review as RV

    if not args.dry_run:
        _err("uploads are disabled in this build. Use --dry-run to see what would be sent.")
        return EXIT_USAGE
    if not Path(args.records_dir).is_dir():
        _err(f"No records directory at {args.records_dir}.")
        return EXIT_NOT_FOUND
    if (args.by or args.orcid) and not args.guesses_ok:
        _err("--by and --orcid go with --guesses-ok (the scientist's yes to sending the guesses). Nothing was sent.")
        return EXIT_USAGE
    try:
        check = RV.final_check(Path(args.records_dir), Path(args.bundle).expanduser() if args.bundle else None)
    except RV.ReviewRefused as exc:
        _err(str(exc))
        return exc.code
    accepted = None
    if check["values"] and not args.guesses_ok:
        stale = (f" The records are older than your answers ({len(check['stale_records'])} record(s)): run "
                 "`isaac bundle build-records` and `isaac bundle export` again first." if check["stale_records"] else "")
        _print({"dry_run": True, "network_calls": 0, "sent": False,
                "statement": (check["statement"] + stale + " Nothing would be sent until the scientist says to send "
                              "them as they are (--guesses-ok with the digest below) or checks them first (`isaac "
                              "bundle review`). " + RV.UPLOAD_NOTE),
                "question": RV.final_check_question(check),
                "final_check": check,
                "final_check_words": RV.render_final_check(check, records_dir=args.records_dir, bundle=args.bundle)})
        return EXIT_INVALID
    if check["values"] and args.guesses_ok:
        if not args.bundle:
            _err("--guesses-ok needs --bundle <bundle_dir>: the bundle the records were exported from, where the yes is "
                 "recorded. Nothing was recorded.")
            return EXIT_USAGE
        try:
            accepted = RV.accept_guesses(Path(args.records_dir), Path(args.bundle).expanduser(), digest=args.guesses_ok,
                                         by=args.by, orcid=args.orcid)
        except RV.ReviewRefused as exc:
            _err(str(exc))
            return exc.code
    plan = R.upload_plan(Path(args.records_dir), args.portal_url)
    # r5f L3: the statement leads ("N records, 2 requests each, to <portal>") and says each distinct note and each
    # portal warning once (a note differing only in its question id is one note); a record's own notes stay in `records`
    summary = R.upload_summary(plan, Path(args.records_dir), args.portal_url)
    # r6h H1: by default the repeated rows are cut to the first few (every replacing record, and every one with a note
    # of its own, is listed); --full prints every row
    _print({"dry_run": True, "network_calls": 0, "statement": summary["statement"],
            **{k: v for k, v in summary.items() if k != "statement"},
            # 1.22.0 (DEC-100): what the final check found, and the yes when it was given
            "final_check": ({"values": check["values"], "digest": check["digest"], "statement": check["statement"],
                             **({"recorded": accepted["recorded"], "decision_id": accepted.get("decision_id"),
                                 **({"already_recorded": True} if accepted.get("already_recorded") else {}),
                                 "accepted_statement": accepted["statement"]} if accepted else {})}),
            "upload_note": RV.UPLOAD_NOTE,
            **({"records_total": len(plan), "records": plan} if args.full else compact_upload(plan))})
    return EXIT_OK


def cmd_bundle_propose_terms(args) -> int:
    """Off-vocabulary values in the bundle, as draft term proposals (``propose_terms``)."""
    from .. import schema_locator
    from .. import schema_proposal_rules as SR
    from . import mutations as M
    from . import propose_terms as P

    bundle, code = _load(args.bundle_dir)
    if bundle is None:
        return code
    out_path = Path(args.out).expanduser() if args.out else None
    if args.merge and (out_path is None or args.force):
        _err("--merge updates the drafts file named by --out, and replaces nothing: give --out, and not --force.")
        return EXIT_USAGE
    earlier = None
    if out_path is not None:
        if out_path.is_dir():
            _err(f"--out {args.out} is a directory; name a file.")
            return EXIT_OUTPUT_REFUSED
        if out_path.exists() and args.merge:
            try:
                earlier = json.loads(out_path.read_text(encoding="utf-8"))
            except (OSError, ValueError) as exc:
                _err(f"--out {args.out} cannot be read as JSON ({type(exc).__name__}), so --merge cannot update it. "
                     "Nothing was written.")
                return EXIT_OUTPUT_REFUSED
        elif out_path.exists() and not args.force:
            _err(f"--out {args.out} already exists; pass --merge to update it (new terms added, counts and citations "
                 "updated, a description in the file kept) or --force to replace it. Nothing was written.")
            return EXIT_OUTPUT_REFUSED
        if not out_path.parent.is_dir():
            _err(f"The folder for --out {args.out} does not exist. Nothing was written.")
            return EXIT_OUTPUT_REFUSED
    try:
        sources = SR.load_sources_at(schema_locator.resolve_schema_path())
    except (OSError, ValueError) as exc:
        _err(f"The vocabulary could not be read ({exc}); nothing was compared and nothing was written.")
        return EXIT_INVALID
    report = P.propose_terms(bundle, sources)
    change = None
    if earlier is not None:
        try:
            report, change = P.merge_reports(earlier, report, sources)
        except P.MergeRefused as exc:
            _err(f"--merge: {exc}. Nothing was written.")
            return EXIT_OUTPUT_REFUSED
    if report["exposed_candidates"]:
        # THE OUTPUT CARRIES PARSER VALUES: recorded as an exposure BEFORE anything is printed
        # or written, as `bundle list candidates` does (contract §11).
        try:
            M.expose_and_load(
                Path(args.bundle_dir), [("candidate", cid) for cid in report["exposed_candidates"]], P.COMMAND
            )
        except M.MutationRefused as exc:
            _err(f"Nothing printed or written: {exc}")
            return exc.code
    text = json.dumps(report, indent=1, ensure_ascii=False) + "\n"
    if out_path is None:
        sys.stdout.write(text)
        return EXIT_OK
    _atomic_write(out_path, text.encode("utf-8"))
    totals = report["totals"]
    cover = P.covered(report)
    merged = ""
    if change is not None:
        kept = change["descriptions_kept"]
        answered_kept = change.get("descriptions_kept_for_answered_terms") or 0
        merged = (f" Updated the earlier file: {len(change['added'])} term(s) added, {change['updated']} updated, "
                  + ("a description in the file was kept (who wrote it is not known), " if kept == 1 else
                     f"{kept} descriptions in the file were kept (who wrote them is not known), " if kept else "")
                  + (f"{answered_kept} description(s) of terms answered since kept only in case the scientist asks for "
                     "the word again (not to be filed), " if answered_kept else "")
                  + f"{change['carried_over']} carried over (no longer found in the bundle: not current, never proposed). "
                  "No draft is marked ready to send.")
    print(
        f"Wrote {out_path}: {totals['terms']} term(s) outside the vocabulary in {totals['fields']} field(s), "
        f"{totals['occurrences']} occurrence(s) (a request, reading or value each) covering {cover['runs']} run(s)"
        + (f" and {cover['cells']} sheet cell(s)" if cover["cells"] else "")
        + f", {totals['drafts']} draft proposal(s)."
        + (f" {totals['answered_since']} term(s) the scientist asked for now hold an allowed value for every run named: "
           "answered since, not drafted." if totals.get("answered_since") else "")
        + (f" {totals['partly_answered']} draft(s) are partly answered (each says how)." if totals.get("partly_answered") else "")
        + (f" {totals['answered_before_request']} draft(s) name runs that held an allowed value before the word was asked "
           "for: ask the scientist whether they still want the term." if totals.get("answered_before_request") else "")
        + (f" {totals['order_unclear']} draft(s) name runs whose allowed value cannot be placed before or after the word: "
           "ask the scientist." if totals.get("order_unclear") else "")
        + (f" {totals['need_one_word']} term(s) need a one-word form (ask)." if totals.get("need_one_word") else "")
        + f"{merged} Nothing was sent; "
        "each draft needs a description in your words before it can go to the ISAAC portal."
    )
    return EXIT_OK


def cmd_bundle_group(args) -> int:
    from . import mutations as M

    return _mutation(lambda: M.group(Path(args.bundle_dir), regroup=args.regroup))


def cmd_process(args) -> int:
    from . import mutations as M

    return _mutation(
        lambda: M.process(
            Path(args.bundle_dir),
            source=args.source,
            group_ids=args.group or None,
            athena=not args.no_athena,
            params_file=args.params_file,
        )
    )


def cmd_bundle_template_export(args) -> int:
    """``isaac bundle template export``: the metadata template, answer cells empty."""
    from . import template as T

    try:
        result = T.export_template(Path(args.bundle_dir), Path(args.out), suggestions=not args.no_suggestions, force=args.force)
    except T.TemplateRefused as exc:
        _err(str(exc))
        return exc.code
    if args.json:
        _print(result)
    else:
        print(T.render_export_summary(result))
    return EXIT_OK


def cmd_bundle_template_adopt(args) -> int:
    """``isaac bundle template adopt``: the scientist's own filled ISAAC template, as this bundle's template.
    Their values go into answer cells only where no file reading contradicts them; every other one is on
    the Disagreements sheet, awaiting their ruling."""
    from . import template as T

    try:
        result = T.adopt_template(Path(args.bundle_dir), Path(args.xlsx), Path(args.out), force=args.force,
                                  suggestions=not args.no_suggestions, by=args.by, orcid=args.orcid)
    except T.TemplateRefused as exc:
        _err(str(exc))
        return exc.code
    if args.json:
        _print(result)
    else:
        print(T.render_adopt_summary(result))
    return EXIT_OK


def cmd_bundle_template_import(args) -> int:
    """``isaac bundle template import``: preview by default; ``--apply`` records decisions."""
    from . import mutations as M
    from . import template as T

    before = _memory_snapshot(args)
    try:
        report = T.import_template(Path(args.bundle_dir), Path(args.xlsx), by=args.by, orcid=args.orcid,
                                   apply=args.apply, supersede=args.supersede)
    except T.TemplateRefused as exc:
        _err(str(exc))
        return exc.code
    except M.MutationRefused as exc:
        _err(str(exc))
        return exc.code
    learned = _learned_after_import(args, before)
    if args.json:
        _print({**report, "answer_memory": learned} if learned is not None else report)
    else:
        print(T.render_report(report, full=args.full))
        if learned is not None:
            print(learned["statement"])
    return EXIT_OK


def _memory_snapshot(args):
    """Before an APPLIED import: the bundle's decision ids (answer_memory.snapshot); ``None`` for a preview."""
    from . import answer_memory as AM

    return AM.snapshot(Path(args.bundle_dir)) if getattr(args, "apply", False) else None


def _learned_after_import(args, before) -> dict | None:
    """After an APPLIED import (the scientist's own sheet, recorded under --by), the answer memory remembers the
    decisions THIS import added (answer_memory; nothing when it is off, for a preview or a replay)."""
    from . import answer_memory as AM

    return AM.after_write(Path(args.bundle_dir), before) if getattr(args, "apply", False) else None


def cmd_bundle_answers_import(args) -> int:
    """``isaac bundle answers import``: a scientist's filled-in question workbook (its YOUR ANSWER column), read back
    as the exact ``bundle decide`` calls it stands for. Preview by default; ``--apply`` records them."""
    from . import mutations as M
    from . import template as T
    from . import workbook_answers as W

    before = _memory_snapshot(args)
    try:
        report = W.import_answers(Path(args.bundle_dir), Path(args.xlsx), by=args.by, orcid=args.orcid,
                                  apply=args.apply, folder=args.folder, bundle_arg=args.bundle_dir,
                                  supersede=args.supersede, folder_differs_ok=args.folder_differs_ok)
    except T.TemplateRefused as exc:  # W.AnswersRefused, and the workbook reader's own refusals
        _err(str(exc))
        return exc.code
    except M.MutationRefused as exc:
        _err(str(exc))
        return exc.code
    learned = _learned_after_import(args, before)
    if args.json:
        _print({**report, "answer_memory": learned} if learned is not None else report)
    else:
        print(W.render_report(report))
        if learned is not None:
            print(learned["statement"])
    return EXIT_OK


def cmd_bundle_site_export(args) -> int:
    """``isaac bundle site export``: the bundle's open questions as plain cards for the question site
    (``question_site``): ``<out>/data/site-data.json`` and the images its cards show."""
    from . import mutations as M
    from . import question_site as S

    try:
        report = S.export_site(Path(args.bundle_dir), Path(args.out),
                               suggestions=Path(args.suggestions) if args.suggestions else None,
                               include=args.include or (),
                               site_template=Path(args.site_template) if args.site_template else None,
                               quiet=bool(args.json))
    except S.SiteRefused as exc:
        _err(str(exc))
        return exc.code
    except M.MutationRefused as exc:
        _err(str(exc))
        return exc.code
    if args.json:
        _print(report)
    else:
        print(S.render_export(report))
    return EXIT_OK


def cmd_bundle_site_import(args) -> int:
    """``isaac bundle site import``: the question site's answers.json, read back as the ``bundle decide`` calls it
    stands for (``question_site_import``). Preview by default; ``--apply`` records them."""
    from . import mutations as M
    from . import question_site as S
    from . import question_site_import as SI

    try:
        report = SI.import_answers(Path(args.bundle_dir), Path(args.answers), site_data=Path(args.site_data),
                                   apply=args.apply, remember=args.remember, bundle_arg=args.bundle_dir,
                                   notes_read=args.note_read or ())
    except S.SiteRefused as exc:
        _err(str(exc))
        return exc.code
    except M.MutationRefused as exc:
        _err(str(exc))
        return exc.code
    if args.json:
        _print(report)
    else:
        print(SI.render_report(report))
    return EXIT_OK


# --- argparse ---------------------------------------------------------------------------


def build_parser(prog: str = "isaac") -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog=prog, description="ISAAC local-first import: reads a folder or ZIP on this machine into a Local Import Bundle, without starting the web application.")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("import", help="read a folder or ZIP into an ISAAC Local Import Bundle")
    p.add_argument("path", help="the folder or .zip to read")
    p.add_argument("--out", required=True, help="directory to write the bundle into")
    p.add_argument("--profile", default="auto", help="naming profile id, or auto (default)")
    p.add_argument("--force", action="store_true", help="overwrite the bundle files in a non-empty --out")
    p.add_argument(
        "--record-local-root",
        action="store_true",
        help="also record this machine's absolute path to the source as source_root.local_root_hint (off by default)",
    )
    p.set_defaults(func=cmd_import)

    p = sub.add_parser("process", help="run the draft XAS processing protocol over the bundle's record groups")
    p.add_argument("bundle_dir")
    p.add_argument("--source", help="the folder that was imported (if the bundle does not record it)")
    p.add_argument("--group", action="append", help="process only this group id (repeatable)")
    p.add_argument("--no-athena", action="store_true", help="do not read the scientist's Athena projects")
    p.add_argument("--params-file", help="JSON overrides for the protocol's parameters")
    p.set_defaults(func=cmd_process)

    p = sub.add_parser("bundle", help="inspect an ISAAC Local Import Bundle")
    bsub = p.add_subparsers(dest="bundle_command", required=True)
    q = bsub.add_parser("list", help="a bounded, paginated list")
    q.add_argument("bundle_dir")
    q.add_argument("kind", choices=LIST_KINDS)
    q.add_argument("--limit", type=int, default=DEFAULT_LIMIT)
    q.add_argument("--offset", type=int, default=0)
    q.add_argument("--state", help="candidates: filter by value_state; processing-results: filter by state")
    q.add_argument("--no-values", action="store_true", help="candidates only: omit parser values (records no exposure)")
    q.add_argument("--reasons", action="store_true", help="processing-results only: every result's kept and dropped "
                   "scans, each drop with its reasons, in one call (no `show` per result)")
    q.add_argument("--all", action="store_true", help="groups: also list merged, rejected and split groups (decision history); "
                   "merge-candidates: also list those with fewer than two live groups (they propose nothing); "
                   "processing-results: also list the results of groups that no longer exist or are not live; "
                   "unread: also list the files a run reader kept without opening them (companions, binaries)")
    q.set_defaults(func=cmd_bundle_list)
    q = bsub.add_parser("show", help="one object by id")
    q.add_argument("bundle_dir")
    q.add_argument("kind", choices=SHOW_KINDS)
    q.add_argument("id")
    q.add_argument("--full", action="store_true",
                   help="processing-result only: every scan-selection row and linked quick merge, with their metrics "
                        "(default: the scans with a remark and the key metrics)")
    q.set_defaults(func=cmd_bundle_show)
    q = bsub.add_parser("check", help="re-validate a bundle against v1")
    q.add_argument("bundle_dir")
    q.set_defaults(func=cmd_bundle_check)

    q = bsub.add_parser("status", help="where this import stands, in a few plain lines: who, consent, runs, records, "
                                       "open questions, processing, what to do next (reads only)")
    q.add_argument("bundle_dir")
    q.add_argument("--json", action="store_true", help="print the facts behind the lines as JSON")
    q.set_defaults(func=cmd_bundle_status)

    q = bsub.add_parser("consent", help="record the scientist's answer: may Claude read this beamtime's files (ISAAC "
                                        "usage agreement), and the name it was given under")
    q.add_argument("bundle_dir")
    q.add_argument("--by", required=True, help="the scientist's name, as they gave it")
    q.add_argument("--withdraw", action="store_true", help="record that the consent is withdrawn (it holds from now on)")
    q.add_argument("--note", help="optional: what they said, in a few words (e.g. a limit on what may be read)")
    q.set_defaults(func=cmd_bundle_consent)

    q = bsub.add_parser("doubts", help="answers worth a check: list them, or record the scientist's yes that they "
                                       "stand (--confirm <id> --by)")
    q.add_argument("bundle_dir")
    q.add_argument("--confirm", action="append", metavar="DOUBT_ID",
                   help="an answer worth a check the scientist said stands, by the id the list gives; give it again for "
                        "more (only on their explicit yes, after the list was read to them)")
    q.add_argument("--by", help="with --confirm: the scientist's name, as they gave it")
    q.add_argument("--orcid", help="with --confirm: the scientist's ORCID, claimed for credit")
    q.add_argument("--note", help="with --confirm: the scientist's own words, kept with the decision")
    q.add_argument("--dry-run", action="store_true", help="with --confirm: say what would be noted, record nothing")
    q.set_defaults(func=cmd_bundle_doubts)

    q = bsub.add_parser("annotate", help="record an AI interpretation (--target: never above needs_review; "
                                         "--from-readings: quotes checked and kept, a checked reading can fill)")
    q.add_argument("bundle_dir")
    q.add_argument("--target", help="one target id (or use --from-readings)")
    q.add_argument("--from-readings", help="a Claude reading pass's findings file (isaac.reading_findings): one interpretation per target it names")
    q.add_argument("--apply", action="store_true", help="with --from-readings: record them (default: show what would be recorded)")
    q.add_argument("--root", help="with --from-readings: the folder you imported, which every finding's quote is checked against "
                                  "(default: the bundle's recorded root, if it has one); --apply refuses without one")
    q.add_argument("--value")
    q.add_argument("--json", action="store_true", help="parse --value as JSON")
    q.add_argument("--excerpt-locator")
    q.add_argument("--source-id")
    q.add_argument("--model", required=True)
    q.add_argument("--blind", action="store_true")
    q.add_argument("--rationale")
    q.set_defaults(func=cmd_bundle_annotate)

    q = bsub.add_parser("fields", help="the field paths a findings file may name in this bundle, with plain names (reads only, no values)")
    q.add_argument("bundle_dir")
    q.set_defaults(func=cmd_bundle_fields)

    q = bsub.add_parser("check-readings", help="check every quote of a findings file against the file it cites (reads only)")
    q.add_argument("bundle_dir")
    q.add_argument("findings", help="a reading pass's findings file (isaac.reading_findings)")
    q.add_argument("--root", help="the folder you imported (default: the bundle's recorded root, if it has one)")
    q.set_defaults(func=cmd_bundle_check_readings)

    q = bsub.add_parser("decide", help="record a scientist decision (identity: local_unverified)")
    q.add_argument("bundle_dir")
    q.add_argument("--target", action="append",
                   help="a target id; give it once per target to decide several at once (all or nothing)")
    q.add_argument("--targets-file")
    q.add_argument("--expected-version",
                   help="the bundle_version the listing you answer from printed (`bundle review`): refused, nothing "
                        "recorded, if the bundle changed since (a stale targets file is never applied silently)")
    q.add_argument("--question", help="answer a consolidated question: one decision per target, each listed")
    q.add_argument("--only", action="append",
                   help="with --question: only this scope (group:<id> or run:<id>) — a per-group override; give it once "
                        "per scope to answer several with the one decision (all or nothing)")
    q.add_argument("--field", help="with --question on an optional-values question: the one field being answered")
    q.add_argument("--same-reading", action="store_true",
                   help="with --question on a question that names a same_reading_group: answer every open question of "
                        "that group with the same decision and value (one decision per target, each listed)")
    q.add_argument("--same-sample", action="store_true",
                   help="with --question on the sample-id question and --only group:<id>: the scientist states this "
                        "group is the same physical sample as the runs that already hold (or are proposed) that id")
    q.add_argument("--names-differ-ok", action="store_true",
                   help="with --same-sample: the scientist confirms the join although one group is a standard or "
                        "reference and the other is not, or their file names share no sample word (recorded in the "
                        "decision's note); never two different parsed sample names")
    q.add_argument("--decision", required=True,
                   help="candidate / missing value / conflict: confirm correct reject defer; record group: confirm split merge "
                        "reject defer approve_calibration set_absorber set_scan_decision (with --value keep|drop and "
                        "--scans: the scientist's keep / drop of those scans, isaac.xas.v1) set_dose_reading (with --value "
                        "beam_damage|first_scan_settling|not_beam_damage: what the white-line change after the first scan "
                        "at a spot is; also --target experiment, or --question on the dose question) set_role (with --value "
                        "sample|reference|alignment: what the group is, over the role grouping proposed); processing result: approve "
                        "reject needs_changes defer, "
                        "or select_athena_version --value <one of its athena_versions[].version_id> (the result of record, "
                        "bound to that version's project file, group and data hash, so a renumbering re-processing keeps it; "
                        "changes no QC status and no processed value); merge candidate (mc-...): keep_apart (the groups are "
                        "distinct; no group changes); --target experiment: set_counter_positions (with --positions), "
                        "set_not_counter_positions (with --positions, or --question on the counter question: those positions "
                        "are not counters; grouping is unchanged), set_clock_time_zone (with --value) or defer (with --question on the "
                        "counter question or the instrument clock's time zone question: \"I don't know\"; no --value). "
                        "MERGING two groups takes three steps: (1) --target <group> --decision merge --merge-with <group...>; "
                        "(2) isaac bundle group <dir> --regroup, which proposes ONE combined group (flag "
                        "merged_by_scientist_decision) only when nothing recorded tells them apart: no confirmed run, one role, "
                        "every recorded reading and confirmed run answer equal (runs measured under different conditions are "
                        "never combined), and file names that agree once repeat markers (again, repeat, redo ...) and the positions "
                        "declared run counters (set_counter_positions) are left out — or, where they still differ, the same "
                        "sample.material.name confirmed for every run AND the merge recorded with --same-conditions (the words "
                        "the names differ in are labels, not conditions), no differing token stating a quantity (400mV, "
                        "0p5wt, T300); "
                        "otherwise its merge_decisions_not_combined entry gives the reason and next_commands that move it on; "
                        "(3) --target <combined group> --decision confirm")
    q.add_argument("--value", help="the value; for set_clock_time_zone the IANA name (Area/Location, or UTC) of the time zone "
                                   "the INSTRUMENT CLOCK that wrote the scan headers was set to (no offset, no abbreviation)")
    q.add_argument("--json", action="store_true", help="parse --value as JSON")
    q.add_argument("--as-said", action="store_true",
                   help="with --decision confirm or correct and --value: the value is the scientist's OWN word, as they said it. If it is refused only for "
                        "not being on the field's allowed list, it is kept as a vocabulary request in --by's name (still "
                        "exit 2, no decision, no value). Without it an off-list value keeps nothing. Never for a word "
                        "they did not say")
    q.add_argument("--by", required=True)
    q.add_argument("--orcid")
    q.add_argument("--note")
    q.add_argument("--answers", metavar="FILE",
                   help="several answers with ONE write of the bundle (1.24.0): a JSON list, each {\"question\": <id>, "
                        "\"value\": ..., and optionally \"decision\" (default: --decision), \"field\", \"only\", "
                        "\"note\"} or {\"target\": [<ids>], ...}; recorded in order, exactly as one decide per answer "
                        "would record them")
    q.add_argument("--from-earlier-answer", metavar="ENTRY_ID",
                   help="with --question and --decision correct --value <that value> (or set_clock_time_zone): the "
                        "person answering now confirms an earlier beamtime's answer (an earlier_answers hint's "
                        "entry_id); recorded as their own decision, its note says where the value came from")
    q.add_argument("--split-into", help="record groups: JSON list of lists of run keys, one list per group to make, "
                   "naming every run of the group once")
    q.add_argument("--merge-with", nargs="*", help="record groups: group ids to merge with")
    q.add_argument("--same-conditions", action="store_true",
                   help="with --decision merge: the scientist states the runs measured the same sample under the SAME "
                        "conditions — the words their file names differ in (stored on the decision) are labels, not "
                        "conditions. Refused when the names state different quantities")
    q.add_argument("--qc-status", help="processing result + approve: measurement.qc.status, from the pinned vocabulary")
    q.add_argument("--qc-note", help="with --qc-status: what is compromised or failed, and why")
    q.add_argument("--element", help="record group + approve_calibration (the calibration reference) or set_absorber (the absorber): an element, e.g. Ir")
    q.add_argument("--edge", help="with --element: the edge (K, L1-L3, M1-M5)")
    q.add_argument("--e0-measured", action="store_true", dest="e0_measured",
                   help="with --decision approve on an Athena result flagged athena_e0_possibly_fixed: the "
                        "scientist states this E0 was measured from the group's own edge, not set in Athena")
    q.add_argument("--accept-shift", type=float, dest="accept_shift",
                   help="with approve_calibration: the shift in eV the scientist accepts, exactly as the reply showed it "
                        "(e.g. -8.6); needed when the shift is above the protocol's warning level")
    q.add_argument("--scans", help="--target <group id> --decision set_scan_decision --value keep|drop: the scans, by the "
                                   "scan ids (or file names) `bundle show processing-result` lists, comma-separated; "
                                   "the scientist's keep / drop overrides the scan-decision rule (isaac.xas.v1)")
    q.add_argument("--positions", help="--target experiment + set_counter_positions or set_not_counter_positions: "
                                       "1-based filename token positions, e.g. 2 or 2,3; set_counter_positions also takes "
                                       "last (the last token, whatever the name's length), e.g. last or 3,last")
    q.set_defaults(func=cmd_bundle_decide)

    q = bsub.add_parser("questions", help="consolidated questions: asked once, at the right scope, blocking first")
    q.add_argument("bundle_dir")
    q.add_argument("--scope", help="experiment | group:<id> | run:<id>")
    q.add_argument("--blocking-only", action="store_true",
                   help="only what blocks export (with --scope group:<id>: what blocks THAT group's record)")
    q.add_argument("--skip-deferred", action="store_true",
                   help="leave out questions whose every target was deferred (still counted: counts.deferred)")
    q.add_argument("--with-targets", action="store_true",
                   help="list each question's target ids (targets, per_scope_targets); by default they are counted")
    q.add_argument("--include-outside-live-groups", action="store_true",
                   help="also list questions whose every target is in a run no live record group holds (a rejected "
                        "group's runs: no record is built from them); by default they are counted, not listed")
    q.add_argument("--each-group", action="store_true",
                   help="also list each per-group question a beamtime-wide question answers at once (e.g. the start "
                        "time), and each per-electrode or per-measurement sample question a sample question asks once; "
                        "by default they are counted, not listed")
    q.add_argument("--include-unreachable", action="store_true",
                   help="also list the questions no answer takes to a record (for information only, a disagreement "
                        "about a value no record field holds, one settled already, one only about groups that cannot "
                        "become a record); by default they are counted in one line (not_listed), not listed")
    q.add_argument("--distinguishing-only", action="store_true",
                   help="only the questions that put a condition into a record that keeps it apart from another record "
                        "of its sample (the local completeness tier: after the blocking ones, before the optional ones)")
    q.add_argument("--no-context", action="store_true",
                   help="leave out each question's context (the quotes, values, plots and images beside it; "
                        "`bundle show <dir> question <id>` prints it in full)")
    q.add_argument("--plain", action="store_true",
                   help="print each question as plain text: its one-sentence ask, who it is about, its options, its "
                        "suggestion and its id (the JSON page has the same in `ask`, `answer`, `suggested`); it prints no "
                        "context, so it records none as shown")
    q.add_argument("--detail", action="store_true",
                   help="with --plain: also each question's full text (what the JSON page's `text` says)")
    q.add_argument("--limit", type=int, default=DEFAULT_LIMIT)
    q.add_argument("--offset", type=int, default=0)
    q.set_defaults(func=cmd_bundle_questions)

    q = bsub.add_parser("crosscheck-plan", help="high-value targets to cross-check (ids and locators, no values)")
    q.add_argument("bundle_dir")
    q.add_argument("--limit", type=int, default=50)
    q.add_argument("--offset", type=int, default=0)
    q.set_defaults(func=cmd_bundle_crosscheck_plan)

    q = bsub.add_parser("excerpt", help="raw source text at a target's locators (no parser value)")
    q.add_argument("bundle_dir")
    q.add_argument("id")
    q.add_argument("--source", help="the folder or ZIP that was imported")
    q.set_defaults(func=cmd_bundle_excerpt)

    q = bsub.add_parser("reveal", help="show a parser value and compare AI readings (records an exposure)")
    q.add_argument("bundle_dir")
    q.add_argument("id")
    q.set_defaults(func=cmd_bundle_reveal)

    q = bsub.add_parser(
        "propose-terms",
        help="values outside the vocabulary, as draft term proposals for the ISAAC portal (local; nothing is sent)",
    )
    q.add_argument("bundle_dir")
    q.add_argument("--out", help="write the drafts to this JSON file instead of printing them")
    q.add_argument("--force", action="store_true", help="replace --out if it exists")
    q.add_argument("--merge", action="store_true",
                   help="update an existing --out file instead: add new terms, update counts and citations, keep any "
                        "description written in it")
    q.set_defaults(func=cmd_bundle_propose_terms)

    q = bsub.add_parser("group", help="propose record groups (one record = one sample, technique, set of conditions)")
    q.add_argument("bundle_dir")
    q.add_argument("--regroup", action="store_true", help="replace undecided groups; decided ones are kept")
    q.set_defaults(func=cmd_bundle_group)

    q = bsub.add_parser("build-records", help="compose one ISAAC draft per confirmed record group")
    q.add_argument("bundle_dir")
    q.add_argument("--test-marker", action="store_true", help="SELF-TESTS ONLY: write the fixed self-test marker into the series and QC notes")
    q.add_argument("--full", action="store_true", help="print every draft and skipped group (default: counts and the first few; drafts/index.json has them all)")
    q.set_defaults(func=cmd_bundle_build_records)

    q = bsub.add_parser("review", help="the end review: every value a rule filled in the built records, by field, with "
                                       "why, and the scans kept and dropped (reads only); --accept records the "
                                       "scientist's yes")
    q.add_argument("bundle_dir")
    q.add_argument("--field", action="append",
                   help="only this field; give it again for more (its full path, either as the record composes it, "
                        "e.g. context.reaction.name, or as `bundle questions` prints it, e.g. "
                        "context.electrochemistry.reaction)")
    q.add_argument("--limit", type=int, help="show at most N fields (the listing; never with --accept)")
    q.add_argument("--json", action="store_true", help="print the listing as JSON, with the ids")
    q.add_argument("--accept", action="store_true",
                   help="the scientist says the listed values are right: preview the ONE review decision (--apply "
                        "records it)")
    q.add_argument("--by", help="with --accept: the name of the person who reviewed the records")
    q.add_argument("--orcid")
    q.add_argument("--note", help="with --accept: the scientist's own words, kept with the decision")
    q.add_argument("--apply", action="store_true", help="with --accept: record the review (default: preview)")
    q.add_argument("--listing", help="with --accept: the listing digest `bundle review` printed (needed with --apply; "
                                     "refused if the values changed since they were shown)")
    q.add_argument("--version", help="with --accept: the bundle_version the listing printed; refused if the bundle "
                                     "changed since")
    q.add_argument("--html", action="store_true",
                   help="write the review page: one self-contained file with every field of every record, coloured "
                        "(default <bundle_dir>/review/index.html; open it for the scientist)")
    q.add_argument("--out", help="with --html: where to write the page")
    q.set_defaults(func=cmd_bundle_review)

    q = bsub.add_parser("validate", help="validate drafts: draft, export dry-run, official, exactness, offline portal")
    q.add_argument("bundle_dir")
    q.add_argument("--full", action="store_true", help="print every warning (default: exportable groups' first, then the first few)")
    q.set_defaults(func=cmd_bundle_validate)

    q = bsub.add_parser("export", help="write official records that pass every gate")
    q.add_argument("bundle_dir")
    q.add_argument("--out", required=True)
    q.add_argument("--full", action="store_true", help="print every exported row in full (default: every refused, withdrawn, "
                   "replaced row and every row with a warning of its own; of the repeated ones the first few)")
    q.add_argument("--allow-indistinguishable", action="store_true",
                   help="write the records the local completeness gate holds anyway (a record without a condition that "
                        "keeps it apart from another record of its sample, or one that says exactly what another says); "
                        "needs --by: the decision is kept in the bundle, so later exports keep those records")
    q.add_argument("--by", help="the scientist's name, for --allow-indistinguishable (a local, unverified statement)")
    q.add_argument("--orcid", help="optional ORCID iD claimed with --by")
    q.set_defaults(func=cmd_bundle_export)

    q = bsub.add_parser("upload", help="DRY RUN ONLY: what would be sent to the portal")
    q.add_argument("records_dir")
    q.add_argument("--dry-run", action="store_true")
    q.add_argument("--portal-url")
    q.add_argument("--full", action="store_true", help="print every record's requests (default: every replacing record and "
                   "every one with a note of its own; of the repeated ones the first few)")
    q.add_argument("--bundle", help="the bundle the records were exported from (where the final check's yes is recorded)")
    q.add_argument("--guesses-ok", dest="guesses_ok", metavar="DIGEST",
                   help="the scientist's yes to sending the guesses the final check listed, as the digest it printed; "
                        "refused if the list changed since")
    q.add_argument("--by", help="with --guesses-ok: the name of the person who said to send the guesses")
    q.add_argument("--orcid", help="optional ORCID iD claimed with --by")
    q.set_defaults(func=cmd_bundle_upload)

    q = bsub.add_parser("template", help="the ISAAC metadata template: export it, fill it once, import the answers")
    tsub = q.add_subparsers(dest="template_command", required=True)
    t = tsub.add_parser("export", help="write the template (answer cells empty; suggestions on their own sheet)")
    t.add_argument("bundle_dir")
    t.add_argument("--out", required=True, help="the .xlsx file to write")
    t.add_argument("--force", action="store_true", help="replace an existing --out file")
    t.add_argument("--no-suggestions", action="store_true", help="leave the ISAAC Suggestions sheet empty (records no exposure)")
    t.add_argument("--json", action="store_true", help="print the full result as JSON, with every column's mapping")
    t.set_defaults(func=cmd_bundle_template_export)
    t = tsub.add_parser("adopt", help="the scientist's OWN filled copy of ISAAC's metadata template, as this bundle's "
                                      "template: their values where no file contradicts them, the rest on a Disagreements sheet")
    t.add_argument("bundle_dir")
    t.add_argument("xlsx", help="their filled copy of ISAAC's metadata template (no _isaac sheet)")
    t.add_argument("--out", required=True, help="the .xlsx file to write (a template `template import` reads)")
    t.add_argument("--force", action="store_true", help="replace an existing --out file")
    t.add_argument("--no-suggestions", action="store_true", help="leave the ISAAC Suggestions sheet empty")
    t.add_argument("--by", help="the name of the person whose sheet it is: a value of theirs that is not on its field's "
                                "list is kept as a vocabulary request in that name; pass it only after they say the sheet is theirs. "
                                "Without it, nothing is kept")
    t.add_argument("--orcid")
    t.add_argument("--json", action="store_true", help="print the full result as JSON (every disagreement, row and run)")
    t.set_defaults(func=cmd_bundle_template_adopt)
    t = tsub.add_parser("import", help="read a filled template: preview by default, --apply to record decisions")
    t.add_argument("bundle_dir")
    t.add_argument("xlsx")
    t.add_argument("--by", required=True, help="the name of the person whose answers these are")
    t.add_argument("--orcid")
    t.add_argument("--apply", action="store_true", help="record the decisions (default: preview, nothing written)")
    t.add_argument("--supersede", action="store_true", help="record a cell even where an earlier decision gives a different value")
    t.add_argument("--json", action="store_true", help="print the full report as JSON")
    t.add_argument("--full", action="store_true",
                   help="list every decision and cell (default: one line per cell or column, problems in full)")
    t.set_defaults(func=cmd_bundle_template_import)

    q = bsub.add_parser("answers", help="a scientist's filled-in question workbook (the YOUR ANSWER column of each tab)")
    asub = q.add_subparsers(dest="answers_command", required=True)
    a = asub.add_parser("import", help="read the answers back as bundle decide calls: preview by default, --apply to "
                                       "record them (free-text rows and Athena merges are reported, never applied)")
    a.add_argument("bundle_dir")
    a.add_argument("xlsx", help="the filled question workbook (.xlsx)")
    a.add_argument("--by", required=True, help="the name of the person whose answers these are")
    a.add_argument("--orcid")
    a.add_argument("--apply", action="store_true",
                   help="record the decisions (default: preview, nothing written); refused for a bundle inside a "
                        "folder named _runs… (apply to a copy first)")
    a.add_argument("--folder", help="the beamtime folder whose rows are this bundle's (default: the folder name the "
                                    "bundle records); it must be a folder the workbook names")
    a.add_argument("--folder-differs-ok", action="store_true",
                   help="with --folder: the user confirms these rows are this bundle's although the bundle records "
                        "another folder name")
    a.add_argument("--supersede", action="store_true",
                   help="record an answer even where the target already holds a DIFFERENT scientist decision (by "
                        "default that row is refused and the existing decision is named)")
    a.add_argument("--json", action="store_true", help="print the full report as JSON")
    a.set_defaults(func=cmd_bundle_answers_import)

    q = bsub.add_parser("site", help="the question site: export the open questions as plain cards, import its answers")
    ssub = q.add_subparsers(dest="site_command", required=True)
    e = ssub.add_parser("export", help="write the cards (data/site-data.json and its images) for the question site")
    e.add_argument("bundle_dir")
    e.add_argument("--out", required=True,
                   help="the folder to write (data/ inside it); outside every git working tree: it holds real data")
    e.add_argument("--suggestions", help="a JSON file of extra hints for the cards (never values): see "
                                         "docs/question-site-contract.md")
    e.add_argument("--include", action="append", choices=("optional", "deferred", "approvals"),
                   help="optional: also the questions not needed to export; deferred: also the ones answered \"I "
                        "don't know\" earlier; approvals: also one yes / no card per record group to confirm and per "
                        "merged curve to approve (give it once per kind)")
    e.add_argument("--site-template", help="the site's own files, copied beside data/ so the folder deploys as it is "
                                           "(default: this repository's apps/question-site, when it exists)")
    e.add_argument("--json", action="store_true", help="print the full report as JSON")
    e.set_defaults(func=cmd_bundle_site_export)
    i = ssub.add_parser("import", help="read the site's answers.json back as bundle decide calls: preview by default, "
                                       "--apply to record them (notes are reported, never applied)")
    i.add_argument("bundle_dir")
    i.add_argument("answers", help="the answers.json downloaded from the question site")
    i.add_argument("--site-data", required=True, help="the site-data.json the site was showing (the export's data/ file)")
    i.add_argument("--apply", action="store_true",
                   help="record the decisions (default: preview, nothing written); refused for a bundle inside a "
                        "folder named _runs… (apply to a copy first)")
    i.add_argument("--remember", action="store_true",
                   help="no longer needed (kept so older commands still run): an applied import is remembered like "
                        "any other answer while the answer memory is on; with this flag the report also says why "
                        "nothing was remembered")
    i.add_argument("--note-read", action="append", metavar="CARD_ID",
                   help="an answer with a note on a card for several measurements is held (the note may name "
                        "exceptions); give the card's id here once the note has been read and names none, to apply "
                        "the answer as it was given (once per card)")
    i.add_argument("--json", action="store_true", help="print the full report as JSON")
    i.set_defaults(func=cmd_bundle_site_import)

    p = sub.add_parser("answer-memory", help="answers confirmed on earlier beamtimes, carried to later ones as guesses "
                                             "to check: on by default, on this computer only; `off` stops it")
    msub = p.add_subparsers(dest="memory_command", required=True)
    m = msub.add_parser("on", help="turn it back on: your answers are remembered on this computer only")
    m.add_argument("--by", required=True, help="your name: you agree to keep your answers on this computer")
    m.set_defaults(func=cmd_answer_memory)
    m = msub.add_parser("off", help="turn it off, and it stays off: nothing is remembered or used (kept entries stay "
                                    "until forgotten)")
    m.set_defaults(func=cmd_answer_memory)
    m = msub.add_parser("status", help="on or off (and whether that is the default), where the file is, how many "
                                       "answers it keeps")
    m.set_defaults(func=cmd_answer_memory)
    m = msub.add_parser("told", help="note that the scientist was told, once, that the memory is on (it is not said "
                                     "again); never turns it on or off")
    m.add_argument("--by", required=True, help="the scientist's name: who was told")
    m.set_defaults(func=cmd_answer_memory)
    m = msub.add_parser("list", help="the remembered answers, newest first")
    m.add_argument("--field", help="only this field (or clock_time_zone)")
    m.add_argument("--beamtime", help="only answers from this beamtime folder name")
    m.add_argument("--limit", type=int, default=50)
    m.add_argument("--offset", type=int, default=0)
    m.set_defaults(func=cmd_answer_memory)
    m = msub.add_parser("forget", help="remove remembered answers: by id, by beamtime folder name, or all")
    m.add_argument("--entry", action="append", default=[], help="an entry id (am-...); give it once per entry")
    m.add_argument("--beamtime", help="every answer remembered from this beamtime folder name")
    m.add_argument("--all", action="store_true", dest="all_entries", help="every remembered answer")
    m.set_defaults(func=cmd_answer_memory)
    m = msub.add_parser("learn", help="also remember a bundle's answers now (normally automatic): the scientist's "
                                      "explicit yes, including answers they forgot or recorded while it was off")
    m.add_argument("bundle_dir")
    m.add_argument("--by", required=True, help="the scientist's name: their yes to remember this bundle's recorded "
                                               "answers")
    m.set_defaults(func=cmd_answer_memory)
    return parser


def cmd_answer_memory(args) -> int:
    """``isaac answer-memory on|off|status|told|list|forget|learn`` (answer_memory). On by default (1.1.0), on this
    computer only; ``off`` stops it and stays off until ``on``."""
    from . import answer_memory as AM
    from . import bundle as B
    from . import mutations as M

    try:
        cmd = args.memory_command
        if cmd == "on":
            out = AM.set_enabled(True, by=args.by)
        elif cmd == "off":
            out = AM.set_enabled(False)
        elif cmd == "status":
            out = AM.status()
        elif cmd == "told":
            out = AM.record_notice(by=args.by)
        elif cmd == "list":
            if args.limit < 1 or args.limit > MAX_LIMIT or args.offset < 0:
                _err(f"--limit must be 1..{MAX_LIMIT} and --offset must be >= 0.")
                return EXIT_USAGE
            out = AM.list_entries(field=args.field, beamtime=args.beamtime, limit=args.limit, offset=args.offset)
        elif cmd == "forget":
            out = AM.forget(entry_ids=args.entry, beamtime=args.beamtime, all_entries=args.all_entries)
        else:
            if not AM.is_enabled():
                _err("The answer memory is off on this computer (the scientist turned it off): nothing was remembered. "
                     "Only they turn it back on (`isaac answer-memory on --by \"<your name>\"`).")
                return EXIT_USAGE
            if B.decider_name_problem(args.by) is not None:
                _err("`answer-memory learn` needs --by \"<the scientist's name>\": it is their yes to remember this "
                     "bundle's recorded answers. Nothing was remembered.")
                return EXIT_USAGE
            if not _bundle_exists(args.bundle_dir):
                _err(f"No bundle.json in {Path(args.bundle_dir).name!r}.")
                return 6
            out = AM.learn_from_bundle(Path(args.bundle_dir))
    except AM.MemoryRefused as exc:
        _err(str(exc))
        return exc.code
    except M.MutationRefused as exc:
        _err(str(exc))
        return exc.code
    _print(out)
    return EXIT_OK


def _bundle_exists(bundle_dir: str) -> bool:
    from . import bundle as B

    return B.bundle_path(Path(bundle_dir)).is_file()


def main(argv: Sequence[str] | None = None) -> int:
    from .. import schema_locator

    schema_locator.enable_local_cli_override()
    parser = build_parser()
    try:
        args = parser.parse_args(list(argv) if argv is not None else None)
    except SystemExit as exc:  # argparse's own usage error
        return EXIT_USAGE if exc.code not in (0, None) else EXIT_OK
    return int(args.func(args))


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
