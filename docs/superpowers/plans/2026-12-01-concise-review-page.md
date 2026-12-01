# Concise Review Page Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Rebuild `isaac bundle review --html` so it opens with a short numbered list of answerable decisions (evidence + "say for example"), groups repeated values by field, and shows per-record detail on demand, at a fraction of today's size.

**Architecture:** `page_data` keeps every key it returns today and gains `decisions`, `filled`, `methods` and per-record `own_rows`. Two new pure modules build them: `review_decisions.py` (the open items from the questions, the red fields, the groupings, the curves and the doubt rows) and `review_summary.py` (fields grouped across records, a record's own rows, measured-number methods said once). `render_page` is rewritten around them; the CSS keeps the four colour tokens and markers.

**Tech Stack:** Python 3.11, stdlib only (html, re); pytest.

**Spec:** `docs/superpowers/specs/2026-12-01-concise-review-page-design.md`

## Global Constraints

- Truth plane unchanged (`schema/`, `src/isaac_records/*`); question ids unchanged; no edit to `answer_doubts.py`, `mutations.record_decision`, `labels.py`; no new decision kind.
- Every value shown carries a colour marker with its text label (`_marker`) and its source; no id or code in visible text (`_IDS` in the tests); no URL (`iter_urls` empty), one inline `<script>` (`PRINT_SCRIPT`), no external resource.
- Plain colleague voice in every visible sentence; "say for example" sentences only for decisions ISAAC records (`confirm`/`correct` on a value or conflict, `set_scan_decision`, `reject`, `set_environment_convention`, approve/reject a curve, process).
- Reads only, plus exposures under `EXPOSURE_COMMAND` for every file value or earlier answer the page prints.
- Tests: synthetic only; one file at a time, `--basetemp=/private/tmp/claude-501/<name>`, deleted afterwards; run with `PYTHONPATH=$PWD/src:$PWD/apps/api:$PWD/apps/api/tests <main>/.venv/bin/python -m pytest -p no:cacheprovider`.
- Row shape unchanged (`path, field, value, colour, label, source, section`, optional `doubt: {"open": bool, "text": str}` from `feat/answer-doubts`).

## Review Focus

1. A beamtime with NO open item: the page says so plainly and still shows the grouped values and the one-yes box (test in Task 3).
2. Questions that cannot be read (`questions_unread`): the page says the list may be missing some, never "nothing left" (Task 3).
3. A field with dozens of distinct values (start times, sample IDs): one line, first values and "and N more", never a wall (Task 2).
4. Evidence text with HTML characters (`<`, `&`, quotes) in a quote, a file name or a value: escaped (Task 3).
5. A record whose values are all shared: its detail says it has nothing of its own beyond the shared values, and still shows its curve (Task 2).

---

### Task 1: Decisions (`review_decisions.py`) and their place in `page_data`

**Files:** Create `apps/api/isaac_api/local_import/review_decisions.py`. Modify `review_page.py` (`page_data`). Test: `apps/api/tests/test_local_import_review_decisions.py`.

**Interfaces — Produces:**
```python
# a decision: {"kind": str, "title": str, "about": str, "evidence": [Evidence], "say": [str], "say_note": str | None,
#              "measurements": [str], "picture": dict | None, "notes": [str], "later": str | None}
# Evidence: {"label": str, "text": str | None, "quotes": [{"quote": str, "where": str, "note": str | None}],
#            "table": {"columns": [str], "rows": [[str]], "total": int} | None}
KINDS = ("question", "field", "grouping", "curve_warned", "curve_remark", "unprocessed", "doubts")
def question_decisions(questions: Sequence[Mapping], records: Sequence[Mapping]) -> list[dict]
def field_decisions(needs_first: Sequence[Mapping], records: Sequence[Mapping]) -> list[dict]
def grouping_decisions(bundle: Mapping, groups: Sequence[Mapping], checks: Mapping) -> list[dict]
def curve_decisions(records: Sequence[Mapping]) -> list[dict]
def doubt_decision(records: Sequence[Mapping]) -> dict | None
def known_values(records: Sequence[Mapping], path: str) -> list[dict]   # [{"value", "records", "how"}], most first
def say_examples(q: Mapping, known: Sequence[Mapping]) -> list[str]
def all_decisions(...) -> list[dict]   # in this order: question, field, grouping, unprocessed, curve_warned, curve_remark, doubts
```
`questions` are the blocking questions after `answer_memory.annotate`, `plain_asks.annotate` and `question_context.annotate(full=True)`. Questions with the same `(kind, target_field_path)` and no `suggested` are one decision (title: the plain ask of the field over all their samples, e.g. "What form were these 3 samples in?" listing each sample's ask in `about`; measurements unioned). Evidence from context: `quote` → quotes (`where` = `"<file>, <locator>"`, note "an AI reading of the files; the quote is as the reader gave it" when `origin == "ai_reading"`); `values` → table; `example_files` → text; `plot`/`image` → skipped. `known_values` → an evidence "What the records already say". `earlier_answers_statement` → evidence "Earlier beamtimes". Grouping evidence: each conflict reading with up to 3 places (`witnesses[*].from`, scan numbers as written), plus the measured-data check whose `brief` names the group's label. Grouping say: «<label>: one record, its <condition> is <reading>» for each reading, «<label>: leave scans … out» only when the check names scans per reading, «leave <label> out»; `say_note`: "A run cannot be split into two records by scan."
`page_data` gains `"decisions": RD.all_decisions(...)` and records the context/earlier-answer exposures.

- [ ] **Step 1: Failing tests** in `test_local_import_review_decisions.py`:
  - `test_questions_about_the_same_field_are_one_decision_with_every_sample` (3 hand-made blocking questions on `sample.sample_form`, no suggestion → 1 decision; `about` names all 3; measurements are the union).
  - `test_a_decision_quotes_its_logbook_line_with_file_and_line` (context quote `{"kind": "quote", "path": "ZZ_log.txt", "locator": "line 12", "quote": "ZZ pellet", "origin": "ai_reading"}` → evidence quote `where == "ZZ_log.txt, line 12"`, note says AI reading).
  - `test_a_decision_says_what_the_records_already_carry` (records with `sample form` film on 2 → evidence text names "film" and "2 records").
  - `test_say_examples_come_from_the_questions_own_options` (choice options powder/pellet/film; known film → first example contains "film"; every example word is an option label).
  - `test_a_grouping_read_two_ways_shows_each_reading_and_never_offers_a_split_by_scan` (synthetic bundle via `pristine_bundle` + `bundle group`; the grouped fixture's asked group → evidence lists both readings; no say sentence contains "split").
  - `test_doubt_rows_become_one_worth_a_check_item` (records with a row `doubt: {"open": True, "text": "Worth a check: ZZ"}` twice, one closed → one decision of kind "doubts" listing "Worth a check: ZZ" once).
- [ ] **Step 2: Run** `... pytest apps/api/tests/test_local_import_review_decisions.py --basetemp=/private/tmp/claude-501/rd-t1` — expect FAIL (module missing).
- [ ] **Step 3: Implement** the module and the `page_data` hook.
- [ ] **Step 4: Run** the same — PASS; then `test_local_import_review_page.py` — still 60 passed (no render change yet).
- [ ] **Step 5: Commit** "Review page: open decisions with their evidence and how to answer".

### Task 2: Grouped values and a record's own rows (`review_summary.py`)

**Files:** Create `apps/api/isaac_api/local_import/review_summary.py`. Modify `review_page.py` (`page_data`). Test: `apps/api/tests/test_local_import_review_summary.py`.

**Interfaces — Produces:**
```python
def filled_fields(records: Sequence[Mapping]) -> dict   # {"same": [Line], "differ": [Line], "optional": [{"field", "records"}]}
# Line: {"field", "section", "path", "values": [{"value", "records", "colour", "label", "source", "sources": int,
#        "doubts": [str]}], "total_values": int}   values most records first; MAX_VALUES = 8 shown
def own_rows(rec: Mapping, same_paths: set[tuple[str, str]]) -> list[dict]   # rows whose (path, value) is not shared
def methods_once(records: Sequence[Mapping]) -> list[dict]   # [{"what", "how", "from": record label, "records": n}]
```
"same" = one value on every record that carries the field, and the field carried by all records. A record's measured rows drop `how` when its masked method (digits → `#`) is in `methods_once`. `page_data` gains `"filled"`, `"methods"`, and each record `"own_rows"`.

- [ ] **Step 1: Failing tests:** `test_a_value_on_many_records_is_one_line_with_its_count_and_source`; `test_a_field_with_many_values_shows_the_first_and_counts_the_rest` (40 start times → 8 values, `total_values == 40`); `test_a_records_own_rows_leave_out_what_every_record_shares`; `test_a_record_with_nothing_of_its_own_has_no_own_rows`; `test_a_method_said_once_names_the_record_it_is_quoted_from`; `test_a_doubt_on_a_value_travels_to_its_grouped_line`.
- [ ] **Step 2: Run** — FAIL. **Step 3: Implement.** **Step 4: Run** — PASS. **Step 5: Commit** "Review page: values grouped by field, a record's own values, methods said once".

### Task 3: The new page (`render_page`) and the existing page tests

**Files:** Modify `review_page.py` (render functions, CSS, `write_page["needs_you"] = len(decisions)`). Modify `apps/api/tests/test_local_import_review_page.py` and the other page-text tests that assert old headings. Test: `test_local_import_review_page.py` (new tests at the end).

Page order and headings (exact): `<h1>Review: {beamtime}</h1>`; "Left for you"; "Taken in by your one “looks right”"; "What the records say" with "The same on every record" / "Different between records"; "The {n} records"; "More, for a look"; "What happens next" (keeps "How to change something", "Tell Claude in the chat", "through the ISAAC portal"); "How to read this page" (compact legend, all four markers). Local line: "This page is a file on your computer. Nothing on it is sent anywhere; you answer in the Claude chat." Empty list: "Nothing is left for you to answer." (or, with `questions_unread`, "The questions could not be read just now, so this list may be missing some.").

- [ ] **Step 1: Failing tests:** `test_the_page_opens_with_the_numbered_decisions_before_anything_else`; `test_each_decision_shows_its_evidence_and_a_sentence_to_say`; `test_a_value_on_every_record_is_said_once_not_once_per_record` (a value on N synthetic records appears once in the visible text of "What the records say" and nowhere in record details); `test_with_nothing_left_the_page_says_so_and_still_shows_the_values`; `test_evidence_text_is_escaped`; `test_a_page_of_90_records_is_a_fraction_of_the_old_size` (the 5g_9 synthetic 90-record data: < 400 KB); `test_the_page_says_nothing_is_sent_anywhere`.
- [ ] **Step 2: Run** — FAIL. **Step 3: Implement** the render. **Step 4:** update old tests whose headings moved (keep their intent: ids absent, markers labelled, curve drawn, asks first). Run each page-touching test file in turn (`review_page`, `fill_review`, `final_review`, `review_fixes`, `measured_engine`, `carry_over`, `common_sense`, `counter_and_polish`, `data_checks`, `anchored_knowledge`, `skill_friction_processing`) — PASS.
- [ ] **Step 5: Commit** "Review page: decisions first, grouped values, records on demand".

### Task 4: Skill text, docs, verification on a synthetic beamtime, review, PR

- [ ] Update `.claude/skills/isaac-historical-import/` where it describes the review page (what the page shows, "answer in the chat with the sentence it gives"), and `docs/local-import-bundle-contract.md` if it names page sections.
- [ ] Render the page for a synthetic bundle in the browser pane (light, dark, 375 px) and fix what the look shows; run the impeccable detector on the generated HTML.
- [ ] Independent review (fresh reviewer subagent on the branch diff); fix findings.
- [ ] Push `feat/review-page-concise`, open the PR listing renamed/removed functions for `feat/answer-doubts`; ask Krish before merging.
