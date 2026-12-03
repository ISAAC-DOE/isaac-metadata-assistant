# Build, validate, export (Steps 8–9)

Read this at Step 8. The section "Reading summary.md" is for Step 2.

## Reading summary.md (Step 2)

- Do not quote its "Questions: N" (fine-grained items) or its "Run groups" (file-name groups, not records).
- The brackets after "Conflicts: N" say how many are real disagreements about a value and how many are something
  else (about files, or already decided). Say that split in words.
- The question count comes in Step 7 (`bundle questions` → `counts`).

## Build and validate

`<isaac> bundle build-records <bundle>` writes one draft per confirmed group, and per group taken as proposed by rule
(`taken_by_rule`, yellow), and lists every required value nobody supplied.

**Then the review page.** `<isaac> bundle review <bundle> --html` writes ONE file (default `<bundle>/review/index.html`;
`--out <path>` elsewhere) and prints where: open it for the scientist (`open <path>` on macOS). It works opened from
disk, sends nothing, and prints. It opens with **"Left for you"**: a short numbered list of the decisions still open
(each blocking question, a required value nobody stated, a grouping still asked, a curve with a warning, one item
per logbook remark over all the records it is on, records with no curve yet, an answer worth a check). Each item says what is asked in plain words, the evidence
to answer it (the quoted logbook or file line with its file and line, the values per measurement, what the other
records already say, an earlier beamtime's answer) and **"To answer, say for example"**: a few words the scientist can
say to you. Questions asking the same field are ONE item over all their measurements: record each question it
covers (`bundle questions` lists them). Then "Taken in by your one “looks right”" (the clean curves, the groupings I
chose, the yellow values, each in one line); "What the records say" (one line per field across all the records: the
same on every record, then different between records, each value with its record count, colour label and source);
"The N records", one collapsed line each, opening to only what is that record's own (its values not on every record,
what it still needs, its curve drawn small with the scans kept and left out, its measured numbers); "More, for a look"
(the measured-data checks, standards and alignment scans that are not records, how each measured number is made, said
once); then "What happens next". When the scientist answers an item in the chat, record it, build the records again
and write the page again.
Red is only what the record needs and nobody knows; grey is optional and not stated, nothing needed. Changes are made by
telling you in the chat: record the answer, build the records again, and write the page again.
**No record built:** `review --html` still writes the page (it shows what waits) and, like `review --json`, exits 1
with the same reason ("built no record"): say the reason, open the page, go back to the step it names. A counter
deduced from a file sequence is on the page under "Worked out from the file names": say it in the review.
`<isaac> bundle validate <bundle>` runs every check on each draft: the draft checks, an export dry run, the official
schema, and the offline portal check.

The reply of `validate` opens with:

- `exportable` / `not_exportable`;
- `by_reason`: verdicts and processing blockers, counted;
- `missing_required_by_field`;
- `not_exportable_first`: three groups with their plain reasons and the schema's first message;
- then `verdicts`, and `warnings`.

Explain the counts first ("all 78 lack the producing group; 70 wait for a curve approval; 5 have no protocol").
Open `validation/<group id>.json` only for a group those leave unexplained.
`nothing_validated` means no group is confirmed or taken by rule yet (often the file-name counter question still holds them all): go back to Step 5.

### Verdicts, in plain words, and the fix

| Verdict | Tell the scientist | Fix |
|---|---|---|
| `incomplete` | "These required facts are still missing: …" | answer the blocking questions (Step 7). `measurement.series`, `measurement.qc.status` and `descriptors.outputs` are missing until the group's curve is approved: the file's `processing_fix` says so, and the fix is Step 6. `processing_fix` is a template: never run it as it is |
| `invalid_official` | "A value is in the wrong form: …" (quote `first_official_error`) | correct that value |
| `portal_check_unavailable` | "The offline portal check is not installed, so this cannot count as ready." | `scripts/setup_isaac_local.sh` (it sets up the portal check shipped in `vendor/isaac-portal-validator/`), then `validate` again |
| `portal_check_degraded` | "The portal check ran only partly, so this cannot count as ready." | re-install the validator; if it persists, report it |
| `portal_hold` | "The portal would hold this record for a warning: …" | explain the warning; ask whether to fix or leave unexported |
| `portal_reject` | "The portal would reject this: …" | fix the stated value or leave it unexported |
| `exportable` | "Passes every check." | export |

**Record completeness** (`record_completeness`, gate `isaac.local.record_completeness.v1`) is a local gate beside the
verdicts and never changes one. A condition grouping used to keep two records of one sample apart (the potential,
the cycling history, the filter, which electrode) must be in the record or declined (`reject`) before `export` writes
it; two records that would say the same thing are held too. A condition label filled from the files (yellow, rules
`isaac.fill.condition_label_proposed.v1`, `isaac.fill.condition_label_by_evidence.v1`, `isaac.fill.condition_label_by_step_row.v1` and `isaac.fill.filter_by_i0_rate.v1`) counts as in the record, like any fill: such records are not held for it,
and the end review lists the label. A label still asked (a bare-number history no other line settles, a disagreement) keeps its record held.
- `validate` gives `ready_to_export`, what is open and `answer_first`. `bundle questions` lists those questions right
  after the blocking ones (each has `completeness`).
- `export` lists a held record under `refused` with `verdict: held_by_record_completeness` and
  `official_validation: passed`. Say "it passes validation but would be written without its potential" (or "these N
  records would be indistinguishable") and ask the question it names.
- Only when the scientist says to export anyway: `export --allow-indistinguishable --by "<name>"`. That is recorded
  in the bundle, so later exports keep those records.

Exit 1 from `validate` means at least one draft is not exportable. That is information, not an error.
After a fix, run `build-records` then `validate` again. Never hand-edit a draft or an evidence file. Never relax a check.

### Required because of another field

- An electrolyte name makes its `concentration_M` required (`required_because`).
- A potentiostatic record whose set-point is confirmed but whose potential scale is not: the set-point goes in only
  beside its scale, so the scale is listed as missing, never the set-point already answered.
- A set-point nobody answered lists its scale as missing too. Ask both at once.

### Warnings: a record can be exportable and still lack what defines it

A warning is not a refusal. It names something the record will be written without. Say each kind in words, with its
count. Ask only the kinds below marked **asked**, and only when Step 7 did not already ask them; their command is a
template: run it only with their answer. A warning about an optional fact nobody stated (a cell type, a pH, a data owner)
is never asked, even when its text says "Ask the scientist" (Rule 4): that fact waits in the review page's "add if you
know" block (`optional_additions` in `review --json`), which you point to once at the end review.

- Only the first 5 are printed, exportable groups' first (`group_exportable`), the serious ones first. `warnings_total`
  counts them; `warnings_full_list` says how: `validate --full` lists every one.
- **A potential the file names state** (`400mV`, `m800mV`) that the record will not carry until its scale is confirmed
  (**asked**). When no set-point was read either, the warning names both (`also_needs`, `also_command`): ask the
  set-point in volts and the scale together.
- **`potential_sources_disagree`** (**asked**): the run's name and its scan header write different numbers on the same scale. The
  scientist settles it. A scale missing on one side may be one potential on two scales: ask which applies.
- **`macro_setpoint_unanswered`** (**asked**): a macro and a file name state different set-points. Ask the question it names.
- **`in_situ_conditions_not_in_record`**: an in-situ or operando electrochemical record carries no electrolyte, cell
  type, pH or control mode. It quotes what the file names state (`10MNaOH`). The cell type and pH are optional: do not
  ask them, they wait in `optional_additions`. The electrolyte and the control mode are not: ask the question the
  warning names for them (one the record needs is already a blocking question). A name that gives no value fills
  nothing.
- **A name stating open circuit** (`OCV`) warns until the control mode is confirmed.
- **Start time left out**: see `start-times-and-clock.md`.
- **Portal warnings** (`portal_warnings`: a deprecated cell type, no data owner) never change a verdict: say each once,
  with its count; never ask them (a data owner waits in `optional_additions`).
- **`pending_vocabulary`**: a field still missing because the scientist's word waits on a vocabulary proposal. When
  the group is exportable, its statement adds "this does not block export; the record is
  written without it". Say that, never as a block.
- An unknown temperature is written as "not reported". Never press for one and never default one.

Re-importing to fix anything starts with no answers: decisions and filled sheets do not carry over. Do not suggest it.

## The end review (Step 10)

Read this at Step 10. The owner's direction: the scientist reviews the final records, not each value as it is found.

`<isaac> bundle review <bundle> --json` (after `build-records`; it reads only):

- `fields[]`: every value a rule filled that the built records carry and nobody has reviewed, by field. Per value:
  `value_words` (with its unit, and a potential with its scale: "0.06 V vs RHE"), `values` (how many runs' values) and
  `records` (how many records carry it) — say both words; `rule` (why, in plain words); `witness` (what shows it: the
  beamtime folder's name for the facility, organization and group, a header line only when it names them; "read from
  N of the beamline's own acquisition files" for the domain; a header number said as what its motor is; otherwise the
  shortest quote, `by` saying whether the files or a Claude reading); and for the environment `convention` (their
  answer, how many measurements it was given for, how many it reached). Each value also has its `colour` and `kind`:
  `guess` (yellow: your inferred reading, its witness the quote it rests on), `deduction` (yellow: a rule worked it out
  from other values, the group from the folder's PI or the organization from the facility, or the environment the
  convention reaches) or `read` (green). `values_by_kind` counts them. A value carried over from an answer (bundle
  1.24.0) also has its `source` ("from your answer for sample ZZ1", "from beamtime <folder>, <date>"), shown as its
  witness.
- `scan_decisions[]`: per record, the scans the processing rule kept and dropped, each drop with its reasons, and the
  curve's plot file. Read from the stored results; open a plot with Read if they ask.
- `groupings[]` and `curves[]`: the groups taken as proposed and the curves taken into their records by rule ("Grouping
  I chose", "Curves I processed", both yellow). **The same yes covers them:** `--accept --apply` also confirms each
  grouping and approves each curve listed with QC status valid (their word: say so when you ask), bound by the same
  digest. A curve with only a QC warning or a plain flag IS listed (1.27.0), with its `warnings`; `warned_curves` names
  the curves the yes keeps with their warning, as the page shows them (if they differ, run `bundle review` again
  before asking); say `warned_curves.ask` ("these N curves have a warning: say which to leave out, or 'looks right' keeps them"): a curve
  they leave out is rejected (`decide --target <result_id> --decision reject`) before the yes; the yes keeps the rest,
  its QC note naming the warnings. Any other warning is asked on its own (Step 6.7). `logbook_remarks[]`: each remark a
  record keeps, quoted; say them. A grouping's `common_sense` notes: say each as it is.
- **Logbook remarks on curves taken by rule** (2 Dec 2026). A remark the processing already carried out stays in the
  yes: the curve has `remarks_done` (`text`, `where`, `done`, e.g. "done: scans 1 and 2 left out"). That holds only
  when the remark is about scans, a scan note cites the same file and line in the same words, and the curve's scan
  decisions dropped each scan it names for that note; a scan the scientist kept, a flag, or a remark that also says
  something else stays a decision. Every other remark is in `remark_decisions[]`, ONE item per remark over all the
  records it is on (the same logbook row, or the same words on the same sample), every remark it covers quoted with the records that carry it when not all do (`remark_records`): `ask` ("10 records of ZZ9 carry the
  logbook remarks 'bad' and 'did not work!' (notes.txt, line 3): keep them (their curves approved, QC status in your
  words) or leave them out?"), `remarks` (each quote with its file and line), `records`, `result_ids`, `group_ids`, and
  `keep` / `leave_out` (`targets_file`, `targets`, `command`). Ask each once. Keep: write `keep.targets` (result ids)
  one per line to `keep.targets_file` in `<bundle>-notes/`, then run `keep_command` with their QC status
  (`valid|compromised|failed`) and their words as `--qc-note` (compromised and failed need one). Leave out: write
  `leave_out.targets` (group ids) to its file and run `leave_out_command`: the record groups are rejected, so those
  measurements are not records. Each command carries `--expected-version` with the listing's `bundle_version`: any write (the yes, another decision) makes it stale and it is refused, so run `bundle review --json` again before the next one. One of them differently: decide it on its own (`--target`). The yes never approves
  these curves; `curves_one_by_one.result_ids` lists them all.
- `reviewed_earlier`, `reviewed_changed_since`: values reviewed before, and reviewed values whose value, rule or
  evidence changed since: `listed_again` (filled again, in the listing), `filled_outside_records` (filled again, in no
  built record yet) and `now_asked` (no rule fills them any more: they are back among the questions). An old review
  never confirms a changed value.
- `doubts` (only when there are some): the answers worth a check as the bundle is now (DEC-109; "Answers worth a
  check" in `reference/questions-and-decisions.md`): `open` (each with its `doubt_id` and plain `statement`), `lines`
  (one per answer, its runs named: read these), `confirmed` (the ones the scientist said stand, with who). Read the
  open lines once and ask "are these right?"; on yes, `bundle doubts --confirm`. They are outside the listing and its
  digest: the yes to the review does not confirm them, and none holds anything back. The page lists the open ones
  under "Left for you" and shows each beside its value.
- `records_built_since_last_change: false`: the records changed since `build-records`. Build again first.
- `curves_waiting` (`total`, `result_ids`, `records`, `curves`, `ask`): the curves a warning keeps OUT of their record,
  which the page asks about under "Left for you". Ask its `ask` once, with the plots; the yes does not approve them.
- `listing`: the digest of exactly what is listed. The accept command in `next` carries it and counts only what the
  yes approves; it is the listing the page shows: if the page and `next` differ, write the page again before asking.
- `optional_additions` (`ask`, `blocks_nothing: true`, `items[]` with each `field`, `records` and an `example`): the
  page's "add if you know" block, the optional facts no file states (a cell type, a pH, a data owner). Never asked one
  by one: after the question below, say its `ask` once. Record one the scientist volunteers like any answer; it is not
  part of the listing or the yes.
- No record built (before `build-records`, or a `build-records` that built none because no group is confirmed or taken
  as proposed): refused, exit 1, and the message says why ("Nothing to review: `build-records` ran and built no record",
  the groups waiting, any curves waiting) and the step that builds one. Say it in words; go back to Step 5.

Show it in ONE message, by field, as a short list: "Environment: operando, in 12 records (you said such measurements
are operando; it reached 40 measurements)". **The guesses first, under their own heading** ("Guesses: my best reading
of your files, please check"), each with the quote it rests on; then the deductions; then what was read from the files.
Quote each witness. Say the scan drops with why. No ids, no rule ids.
`data_checks[]` (what the measured data shows across the beamtime) is information outside the accept digest: say it
after the values, as things to look at; it never holds a record back and the yes does not cover it.
Then ask: "Does all of this look right, or what should change?" A yes covers the guesses too: they turn green.

- **Yes:** run the command `next` gives: `<isaac> bundle review <bundle> --accept --by "<name>" --listing <digest>`
  shows what it would record; run it again with `--apply`. It records ONE review decision binding each listed value
  (its target, value, rule and a hash of its evidence), and only if the listing is still the one you showed: when the
  values changed since, it is refused ("the values changed since you were shown them"): run `bundle review` again and
  show the scientist the new listing. Each value is then confirmed by the scientist (basis `reviewed_final_records`).
  If any of them changes later it is filled again (or asked, when no rule fills it any more); `bundle status` says which.
- **Yes for some fields only:** `bundle review <bundle> --field <path> --field <path>` lists just those (one listing,
  one digest), and its `next` accepts just those: one decision. After an `--apply` the records changed, so run
  `build-records` again, then `bundle review` for what is left; never accept a second field from the first listing.
- **A change:** `decide --target <the value's id from the --json> --decision correct --value <their value>`, then
  `build-records` and `bundle review` again. A decision always wins over a fill and over a review. **A scan to keep or
  drop** instead of the rule's choice: Step 6.3 (`set_scan_decision`), re-process the group, show the new curve and
  approve it only on their yes; then `build-records` and review again.
- After the review: `build-records`, `validate` and `export` again, so the records carry the confirmation (an exported
  record that changed gets a new id; the old one moves to `isaac-export/superseded/`).
- Export never waits for the review: a value not yet reviewed goes out as inferred, naming its rule. Say so if they
  stop before reviewing.

## Record shape

When the scientist asks "what should this record hold?", answer from the upstream record contract, not from memory:
`vendor/isaac-portal-validator/a1cb1c8/data/record_contract.json` in the ISAAC folder (shipped with the repository)
and the wiki page "What an ISAAC record is".
One record is one result: one sample, one measurement, one set of conditions, the values it produced, the work they come from.

A record of an approved curve carries:

- the normalised curve and the merged raw average it was normalised from;
- the processing steps that were applied (alignment, merging, normalisation);
- its descriptors (DEC-104): the edge position (E0), its sigma from the grid step at the edge and the scan spread;
  at an L3 edge the white-line energy and intensity (each with its definition and a scan-to-scan sigma, or
  `not_reported`); and the `edge_shift` from this beamtime's own standard (`relative_to` its label) when exactly one
  standard of the same absorber and edge has a curve in its records and both were aligned to an energy reference,
  with any emission or filter difference said.
  Never against another beamtime. The edge step stays in the notes (the vocabulary has no edge-step name);
- the emission analyser setting, its tabulated line and the detuning, as each series' `conditions` (never a
  correction), and an I0 gain change within the sample's records in the notes;
- in its evidence file, a `processing` block: the energy reference, each scan's shift, each scan's keep or drop with
  who decided and why, the normalisation, the QC, and the processing files with their checksums.
  The same files are copied beside the record in `<ULID>.artifacts/`.

`validation/<group>.json` also holds `website_schema` and `schema_drift`. They are for information only and gate nothing.

## Export

`<isaac> bundle export <bundle> --out <records>` writes `<ULID>.json`, `<ULID>.evidence.json` and `<ULID>.artifacts/`
for exportable drafts only.

- **A carried-over value's origin is in the evidence file only.** Its derivation entry in `<ULID>.evidence.json` holds
  `carried_from`: for an earlier beamtime, that beamtime's folder name, the date and who answered; within the beamtime,
  the sample and the answer it came from. The record itself (`<ULID>.json`) never names them: it carries the value only.

- **Read `outcome`, never the exit code.** It exits 1 whenever any group is refused, even when it wrote records.
  `outcome`: "N record(s) ready (U unchanged since their export, W written), refused M group(s)".
- `records_ready` = N. `records_written` = W: new or replacing records only. When W is 0 say "nothing new was written".
- Do not read the `outcome` string out; it is long. Say: how many are ready, how many were refused and why
  (`refused_by_reason`, `missing_required_by_field`; `refused_every_summary_says` holds what every refused row repeats),
  then each warning kind with its record count ("87 records are written without their potential").
- Warnings by kind: `warnings_by_code` says each warning code once (records, variants, one example, the question to
  answer); relay those. `upload --dry-run` does the same in `notes_by_code`.
- Warnings: `warnings_by_text` and `portal_warnings` say each one once with its record count; a warning on SOME of the
  ready records lists every one of their `group_ids`. `exported[].warnings` lists a record's own;
  `records_written_with_warnings` counts those written now, `records_ready_with_warnings` every ready one.
- The reply lists in full every refused, withdrawn, replaced or restored row. Repeated ok rows are cut to the first 3
  (`exported_shown`, `exported_omitted`). `schemas_used` is said once at the top. `export --full` names every row.
- Each row has a `label`: the group's first file. Use it to name the record.
- **Exporting again is safe.** An unchanged record keeps its id (`export: unchanged`; `evidence_refreshed` when only
  its evidence file was rewritten). A changed one gets a new id and the old one moves to `isaac-export/superseded/`
  (`export: replaced`). One whose group is no longer exportable moves to `isaac-export/withdrawn/`. Say which.
- A confirmed follows label becomes a link in the later record, only when both records carry the same confirmed
  sample id (a filled one counts once the end review confirms it). When the earlier record is not exported, the later
  one is written without the link and says so.
- In the evidence file, a `#D` local clock time beside the UTC start has `relation: not_comparable` until the clock's
  zone is stated. It is never a contradiction.

## The upload dry run and the final check

`<isaac> bundle upload <records> --dry-run --bundle <bundle>`

**The final check comes first.** When any record carries a yellow value (a guess, or a value a rule worked out from
others, such as the group from the folder's PI or the organization from the facility, that the scientist has not
confirmed; a grouping or a curve taken by rule counts too), the dry run lists them, by field and value, with how many records carry each and the quote or rule it rests
on, and sends nothing (exit 1, `sent: false`). Ask ONE plain question, its `question`: "These N values are my guesses
from your files or worked out by a rule (G guesses, D worked out by a rule). Send them as they are, or check them
first?" A record with no readable evidence file is listed too ("I cannot tell"): what it holds cannot be told.
With `--bundle`, the `statement` also names each answer still worth a check ("1 of your answers is still worth a
check: …", `open_doubts`) and the question ends with the count: say them; they never stop the upload or change the
digest.

- **Send:** the same command with `--guesses-ok <digest> --by "<name>"` (the digest it printed). It is refused if the
  list changed since you showed it. It records one `submit_with_guesses` decision in the bundle (who, when, the list):
  the values stay yellow there; the yes is the audit of what was sent unconfirmed.
- **Check first:** `bundle review` (Step 10), then build, validate and export again. An answer changes this list only
  after a new `build-records` and `export`; a yes to an older export is refused ("the records are older than your
  answers").
- The yes needs the bundle the records were exported from (`--bundle`): the export index must name it for every record
  with a guess, else the yes is refused. The same yes to the same list is recorded once.
- Say plainly: this only records their yes. **This build sends nothing**; they upload the records folder through the
  ISAAC portal themselves, and the portal does not run this check. The export index flags each record holding yellow
  values (`unconfirmed_values`). The portal copy will not show which values were guesses: the ISAAC record has no place
  for that note.

- Its `statement` leads with "N records, 2 requests each, to <portal>", then each note and portal warning once.
- `records` lists in full every record that replaces an earlier one and every one with a note of its own; of the rest
  the first 3, with `records_total` and `records_omitted` (`--full` lists all).
- Name each record's `replaces_record_ids` and read its `replaces_statement`: a record already uploaded stays on the portal.
- State plainly: nothing was sent, this build cannot send, the key was not read.
- Never ask for or print a portal key. The records are in `<records>`; the portal upload is theirs to do.
