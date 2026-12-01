# The concise review page — design (1 Dec 2026)

Approved by Krish (project owner) on 1 Dec 2026, after a mock built from the real BL15-2 2025-04 IrOxBase beamtime
("I like this much better", then "I approve the design").

## Why

Krish ran the import end to end on a real 94-run beamtime and found the end-of-import review page unusable: "When it
says 'needs you', there's nothing actionable … all this context doesn't really give me any of the context. A lot of the
context was in that Word document … 1,000 questions is unreasonable. A couple, 20 questions, then sure."

Measured on that page (1.6 MB): 2,981 field rows that are 26 distinct fields; 862 KB of per-record field tables, 265 KB
of measured-number explanations repeated per record, 297 KB of curve drawings. The open asks named a question and a
count but no evidence and no way to answer; four "what form" asks overlapped; three "is X one record?" asks did not
say what the files read two ways.

## Goals

- The page opens with a short numbered list of what is left (roughly 20 or fewer for a whole beamtime). Each item is
  answerable from the page alone: what is asked, in plain words; the evidence (quoted file line with its file name and
  line, values per measurement, what the records already say, an earlier beamtime's answer); and how to answer: a
  sentence the scientist can say to Claude, mapping to a decision ISAAC can actually record.
- Repeated values are grouped: one line per field across all records, each value with its record count and source.
- Per-record detail on demand, showing only what is that record's own.
- The page is a fraction of today's size.
- Kept guarantees: every value shows its source and colour (with a text label); no id or code in visible text; no URL,
  no network, one self-contained file; nothing is sent anywhere; reads only (exposures aside).

## Non-goals / anti-goals

- No change to the truth plane (`schema/`, `src/isaac_records/*`), to question ids, to `answer_doubts.py`,
  `mutations.record_decision` or `labels.py`. No new decision kinds.
- The page never answers or changes anything; answers happen in the Claude chat.
- Never suggest an answer sentence that maps to no real decision (for example "split one run into two records by
  scan": a split is by runs only).
- Never present evidence that is not in the bundle; an AI reading is said to be one.

## Approaches

- **A (chosen): rebuild the page in place.** Same command, file and module (`review_page.py`). `page_data` keeps every
  key it has (other tests and the answer-doubts branch read them) and gains `decisions`, `filled` and per-record
  `own_rows`; `render_page` is rewritten.
- B: a second, concise page beside the old one. Rejected: two review pages, the confusion we are removing.
- C: build the page from `bundle review`'s grouped listing. Rejected: it lists only rule fills, so answers and values
  read from the files would lose their place on the page.

## The page, top to bottom

1. **Header.** Beamtime name; one line: N records from M runs, K things left, everything else filled with its source;
   three labelled counts (to answer / to glance at / fields filled); "This page is a file on your computer. Nothing on
   it is sent anywhere; you answer in the Claude chat." Then the existing state notes (older format, not built, stale).
2. **Left for you** (numbered). One item per decision, each: title (the ask), a line on why it is asked and what it
   covers, an evidence list (`dl`: "From the logbook" quotes with file + line; "What ISAAC knows": the values this
   field already has on the other records, per value with counts and how they were set; "Earlier beamtimes": the
   answer memory's earlier answer, when there is one; a small table of per-measurement values when the question's
   context has one), "To answer, say for example" with 1–3 sentences, the measurements it covers behind a disclosure,
   and a slot for per-item notes. Sources of items:
   - blocking questions, worded by `plain_asks` and evidenced by `question_context` (the same evidence the chat
     questions carry). Questions asking the same field (`target_field_path` + kind) with no differing suggestion are
     shown as ONE item listing the samples they cover; each question keeps its id (shown nowhere).
   - red fields no question asks (`needs_first`), the processing of records with no curve, curves with a warning,
     curves with a logbook remark (approved one by one), and groupings still asked. A grouping whose files read a
     condition two ways shows each reading with where it was read (for example "filter 20: scan headers, scans 7, 8, 9,
     … line 614") and the measured-data check about that run when there is one. Its answer sentences map to real
     decisions: one record with a chosen value (confirm + correct the conflict), leave scans out (set_scan_decision),
     leave the measurement out (reject).
   - "Worth a check" (answer-doubts, Task 7 of `feat/answer-doubts`): rows carrying `doubt` with `open: True` are listed
     as one item; each note also shows beside its value. The page renders these keys when present; it computes none.
   - the completeness hold that answers still leave, as one line under the items ("after you answer these, …").
3. **Taken in by your one "looks right".** What the end review's single yes approves (clean curves, groupings the rule
   took, curves taken with a warning) and the yellow values (guesses, knowledge, worked out, carried over) grouped by
   field and value with counts and their source, each in one line.
4. **What the records say.** Two tables, one line per field: "the same on every record" (one value) and "different
   between records" (each value with its record count, the most common source shown, other sources behind "where each
   came from"). Grey (not stated, optional) fields in one collapsed line. Values with many distinct entries (start
   times, sample IDs) show the first few and "and N more".
5. **The N records.** One collapsed line each (sample, conditions, curve state, measurements). Opened: only the record's
   own values (those not on every record), what it still needs, its curve drawing, its measured numbers (value ±
   uncertainty), the scans left out and why, its warnings.
6. **More, for a look** (collapsed): the measured-data checks, the standards and alignment scans that never become
   records, "how each measured number is made" said once (each distinct method with numbers masked, shown once with
   the record it is quoted from; a record whose method differs keeps its own), the file-name counter deduction, answers
   not in a record.
7. **What happens next**, and a short legend of the four colours and their labels.

## Calls I made (Krish handed me the how)

- Merging questions is display only: Claude still records each question by id.
- "Say for example" sentences are built per question kind from the question's own answer options and suggestion; the
  first example uses the question's suggestion, else the value most records already carry for that field when it is
  one of the options, else the first option. They are labelled as examples.
- The environment question shows what the records already carry (for the real beamtime: operando on 84, set by the
  held-potential rule and confirmed). Why that question is still open after the fill is a separate finding, reported
  as a follow-up, not fixed here.
- Size: the curve stays drawn per record (SVG, decimated); per-record field tables are replaced by the grouped tables
  plus the record's own rows; measured-number methods are said once.
- Function renames are listed in the PR for the answer-doubts branch; `page_data`'s keys and row shape
  (`path`, `field`, `value`, `colour`, `label`, `source`, `section`, and the coming `doubt`) are unchanged.
- Builder check skipped: Krish approved and asked for the work to be finished overnight; the independent code review
  covers the gap.

## Testing

Synthetic bundles only (`pristine_bundle`, hand-made page data), one test file at a time with its own `--basetemp`
under `/private/tmp/claude-501/`, deleted afterwards. New tests pin: decisions first with evidence + say sentences;
overlapping questions shown once; grouped field lines with counts and sources; record detail holds only own rows;
doubt rows render; no ids, no URLs; page size on a synthetic 90-record beamtime well under today's.
