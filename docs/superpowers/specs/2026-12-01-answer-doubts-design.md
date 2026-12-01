# Answers worth a check: warn, don't block (design, 1 Dec 2026)

Status: approach approved by Krish, 1 Dec 2026 ("i agree w the warn and dont block", then "Save it, flag it").
Scope: the local import skill (`apps/api/isaac_api/local_import/`, `.claude/skills/isaac-historical-import/`).
The truth plane (`schema/`, `src/isaac_records/*`) is unchanged.

## Intent

A scientist sometimes gives an answer that is wrong: a typo, the wrong sample, a date from another trip,
an edge that was never scanned. Today almost nothing notices. The only check of its kind is the filter
label question (`labels._contradictions`, `labels.py:1965`): it records the answer and appends "it contradicts
the files" to the note and the reply, and nothing shows it later.

We want ISAAC to notice when an answer looks wrong, say so once with the evidence, and keep going. The
scientist's word wins: the files can be wrong and the scientist often knows better. Scientist time is the
bottleneck, so this must never stall a session or a bulk import, and must not nag.

## Goals

- Every recorded answer is checked against what ISAAC can verify from **this beamtime's own files** and
  **tables already in the repo**. A failing check is a **doubt**.
- The answer is **saved anyway** (approved: "Save it, flag it"). The reply carries each doubt in plain
  words with its evidence (file and line, or the number it was compared with).
- Claude reads each doubt out **once**, asks "is that right?", and on yes records a **confirmation**; on a
  new value it records the new answer, which is checked afresh.
- The end review shows, per value: an open doubt ("worth a check: …"), or a confirmed one ("you said this one
  stands: <statement>"; worded so in Task 7's fix round, it was "your answer, confirmed though <evidence>"). The final "send these?" check names open doubts but does not stop.
- Every write path is covered: answers in the chat (`decide`, `decide --answers`), workbook import,
  question-site import, template import, label questions.

## Non-goals

- Blocking. No doubt refuses, holds, or changes an answer, and none affects whether a record can be built,
  validated or exported.
- Invented science. No range table that does not already exist (no "typical temperature" or "typical
  potential" ranges). A check is either a comparison with this beamtime's files or a lookup in a table the
  repo already ships (`readers/xray_tables.py`).
- An AI judgment. The checks are deterministic code. Claude only relays them.
- Checking earlier-answer fills (yellow guesses from other beamtimes). They are already never placed over
  this beamtime's own files; once the scientist confirms one it becomes an answer and is checked then.
- Checking processing-method answers (they go to the versioned protocol).

## Anti-goals (a failure even if it works)

- **False alarms.** `12` vs `12.0`, `Ir` vs `ir`, the same instant written in two time zones, or a value
  that equals one of several disagreeing readings are not doubts. A noisy check teaches people to ignore it.
- **Nagging.** A doubt is raised once per answer. A confirmed doubt is never raised again for the same
  value on the same target. A bulk import with 40 doubts gets one list, not 40 conversations.
- **Silent change.** A doubt never alters a value, a colour, or a fill.

## The checks (first version)

Each check yields zero or more doubts `{doubt_id, kind, target, value, statement, evidence[]}`. `doubt_id`
is a stable hash of kind, target, value and evidence, so the same doubt for the same answer has the same id
on every run.

1. **`contradicts_files`**: the bundle holds file evidence for this same target (the candidate's `value`,
   `observed_literals` or `readings`, with `relative_path` and `locator`), and the answer matches none of
   them after normalising (numbers by value, strings by case and surrounding spaces, `*_utc` by instant).
   Not a doubt when the question exists because the files disagree and the answer equals one of the
   readings, or when the decision is `confirm` of the file value itself. This generalises `_contradictions`;
   the filter case moves onto it with the same wording in spirit and keeps its test passing.
2. **`edge_not_scanned`**: an absorber answer (element and edge) whose tabulated edge energy
   (`xray_tables.edge_energy`) lies outside the energy range actually scanned by the runs it applies to.
   Evidence: the edge energy and the scanned range with the file it was read from. Edges not in the table
   (beyond K, L1–L3) are not checked.
3. **`outside_beamtime_times`**: a `*_utc` answer more than one day before the earliest or after the latest
   timestamp the beamtime's own files state. The one-day margin absorbs a clock-zone mix-up. Evidence: the
   earliest/latest file times and their files. No file times: no check.
4. **`absorber_not_in_formula`**: the sample's material, where its text parses entirely as a chemical
   formula (element symbols with optional counts, e.g. `IrO2`, `Ir0.5Ru0.5O2`), does not contain the
   absorber element answered for the same sample, or the other way round when the formula is answered
   second. Names that are not pure formulas (`iridium oxide on carbon`) are not checked.

Further checks can be added later behind the same shape.

## How it fits

- **One place computes doubts**: a new module (e.g. `local_import/answer_doubts.py`) with one entry point
  taking the bundle, the target, the decision and the value. It reads only the bundle and the shipped
  tables, never the source files again.
- **One place runs them on write**: `mutations.record_decision` (`mutations.py:3931`), the step every path
  reaches (template import and label questions call it directly), computes the doubts for the reply. Dry
  runs and previews show doubts too. Doubts are derived, not stored (see "Settled", 2).
- **Replies**: the result JSON gains `doubts`, and its `statement` adds one line per doubt, e.g. "Recorded
  as you gave it. Worth a check: the scan header of Ir_foil_001.dat (line 3) says 12 April, you said
  14 April." Bulk paths (workbook, site import, template, `--answers`) print one summary list of doubts.
- **Confirming**: an append-only confirmation naming the `doubt_id`(s), who and when, written like every
  other decision. It never changes the value. How it is spelled on the command line is the builder's call
  (a flag on re-recording the same answer, or a small `bundle doubts` command that lists and confirms);
  it must work by `doubt_id` so Claude never retypes evidence.
- **Correcting**: an ordinary new answer; the old doubts no longer apply to the current value.
- **Review**: `review.py` and `review_page.py` (`field_source`, `review_page.py:97`) show "worth a check:
  <statement>" for an open doubt and "you said this one stands: <statement>" for a confirmed one,
  computed from the bundle beside the value (not through the draft's evidence entries; see "Settled", 8). `final_check` (`review.py:1226`)
  lists open doubts in its question; it never refuses.
- **Format**: see "Settled", 9.
- **Skill text**: `reference/questions-and-decisions.md` gets the rule (read each doubt once with its
  evidence, one question, confirm on yes, record the new value on a correction, never argue twice, never
  call it an error). `SKILL.md` is at 249 of 250 lines: at most a word-level change there.
- **Answer memory**: unchanged. A remembered value carries no doubt to another beamtime.

## Constraints

- Truth plane unchanged; question ids stable; synthetic tests only (made-up beamtimes and samples).
- Plain colleague voice in every sentence a scientist sees; no jargon such as "doubt_id" in the spoken
  sentence.
- Tests one file at a time with their own basetemp.

## Approaches considered

1. **Save it, flag it** (chosen). Saved at once, said at once, confirmed or corrected; open ones resurface
   in the review. Never holds up a session or a bulk import.
2. **Confirm before saving.** A doubtful answer is refused until confirmed, like `--names-differ-ok`. Rejected:
   every doubt costs a round trip and a workbook import would stop on each flagged row; that is blocking.
3. **Check only at review time.** Cheapest, but the scientist hears about a typo an hour later, after
   other answers may have been built on it. Rejected as the only mechanism; the review still re-shows open
   doubts.

## Settled after the builder check (Claude's calls, 1 Dec 2026; Krish may override)

1. **A correction of the value the question showed is not a doubt.** The scientist saw that file value and
   changed it on purpose; repeating it back is nagging. Check 1 compares an answer only with file evidence
   the question did **not** show: evidence on another target or scope for the same fact (the filter case),
   or file evidence attached to a missing value (`beamtime_context_candidate_ids`). A `correct` of a
   candidate is checked against the other evidence for that fact, never against the candidate it replaces.
2. **Doubts are worked out from the current bundle, not stored as a snapshot.** The write computes them for
   the reply; the review, the review page and `final_check` compute them again from the bundle as it is now,
   so a later correction of a linked answer (check 4) or a re-import clears or changes them correctly.
   Nothing new is stored on the answer itself.
3. **A confirmation is tied to kind, target and value, not to the evidence.** It is an append-only
   decision ("checked: still right", who, when) naming the doubt kind, target and value. It stays valid
   across a re-import that only moves a locator, and stops applying the moment the value changes. The
   `doubt_id` shown to Claude is a stable hash of kind, target and value for the same reason.
4. **Only deterministic file evidence counts for check 1**: parser values whose own line supports them.
   Not Claude's reading-pass readings, not anchored knowledge, not convention fills, not parser values
   flagged `contradicts_locator`. This keeps the check free of AI judgment and of known-suspect values.
5. **The scanned energy range comes only from evidence the bundle already holds**: a processing result's
   energy grid where processing has run, and the scanned-edge evidence the import already records
   (`bundle.scanned_edge_evidence`). No format change for ranges; where no range is known, check 2 does not
   run. An absorber answer applies to the runs of the record group it targets.
6. **Bulk answers are confirmed together.** After a bulk import or several answers at once, Claude reads the
   whole list once and asks one question ("are these right?"); the scientist can say yes to all or name the
   ones that are wrong. The confirm command therefore takes several doubt ids. A confirm is only ever run on
   the scientist's explicit yes after the list was read to them.
7. **Check 4 compares `sample.material.formula`, and `sample.material.name` only where it reads entirely as
   a formula**, from any source (an answer or the files), against the absorber of every record group that
   holds that sample's runs. A doubt arises only when at least one of the two sides is the scientist's
   answer: ISAAC does not raise doubts between two file values here. Where a group's runs carry different
   materials, each is checked and the doubt names the run.
8. **Doubts and confirmations stay local review information.** They are not written into the draft's
   evidence entries, so they do not reach exported records or their evidence sidecars. Whether a "confirmed
   though…" note should become permanent provenance is a later decision.
9. **No bundle format change is needed**: confirmations are ordinary decision entries of a new kind, and
   doubts are derived. If the decision kind needs the format version raised, an older bundle reads as having
   no confirmations.

## Left to the builder

- Module and function names, the exact CLI spelling of a confirmation, the normalisation helpers (reuse
  `bundle.value_problem`, `hist.is_zoned_utc_value` and the label `readings` where they fit).
- Where exactly in `record_decision` the computation sits, as long as every path above passes through it
  and dry runs store nothing.
- Exact wording of each statement, in the plain voice above.
