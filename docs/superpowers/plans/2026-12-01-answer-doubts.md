# Answers Worth a Check Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Every answer a scientist records is checked against this beamtime's own files and the repo's shipped X-ray
table; a failing check is saved anyway, said once with its evidence, confirmable by id, and shown again in the review.

**Architecture:** One new module, `local_import/answer_doubts.py`, works out doubts from the bundle as it is (never
stored); `mutations.record_decision` calls it for the reply on every write path, and `review`, `review_page` and
`final_check` call it again from the current bundle. A scientist's "yes, it stands" is one append-only experiment
decision `confirm_doubts` (format 1.29.0) naming kind, target and normalised value, recorded by `isaac bundle doubts
--confirm`.

**Tech Stack:** Python 3.11 stdlib (`dataclasses`, `hashlib`, `datetime`, `re`), pytest, the existing local-import
modules; `readers/xray_tables.py` for edge energies and the element list.

**Spec:** `docs/superpowers/specs/2026-12-01-answer-doubts-design.md`

## Global Constraints

- The truth plane (`schema/`, `src/isaac_records/*`) is unchanged.
- Question ids stable; synthetic tests only (made-up beamtimes and samples).
- No doubt refuses, holds, or changes an answer, and none affects whether a record can be built, validated or exported.
- No range table that does not already exist; a check is a comparison with this beamtime's files or a lookup in `readers/xray_tables.py`.
- The checks are deterministic code. Claude only relays them.
- Earlier-answer fills and processing-method answers are not checked.
- `12` vs `12.0`, `Ir` vs `ir`, the same instant in two time zones, or a value equal to one of several disagreeing readings are not doubts.
- A doubt is raised once per answer; a confirmed doubt is never raised again for the same value on the same target.
- A doubt never alters a value, a colour, or a fill.
- Plain colleague voice in every sentence a scientist sees; no "doubt_id" (or any id) in the spoken sentence.
- Doubts and confirmations stay local review information: never written into draft evidence entries, records or sidecars.
- `SKILL.md` stays at most 250 lines (word-level change only).
- Tests run ONE FILE AT A TIME: `PYTHONPATH=$PWD/src:$PWD/apps/api /Users/krishverma/Documents/ISAAC/isaac-metadata-assistant/.venv/bin/python -m pytest -q $PWD/apps/api/tests/<file> --basetemp=/private/tmp/claude-501/ad-<name> -p no:warnings; rm -rf /private/tmp/claude-501/ad-<name>` (below: `RUN <file> <name>`).
- Never read `~/Documents/ISAAC/real-data` or `~/.isaac`. Commit only on the feature branch; never force-push.

## Review Focus

1. **Formatting-only differences raise nothing.** `12`/`"12.0"`, `"Ir"`/`" ir "`, `2100-01-01T00:10:00+00:00`/`2099-12-31T16:10:00-08:00`, `filter10`/`10`, and re-recording a confirmed value in another format. Pinned by Task 1 `test_formatting_only_differences_are_not_doubts` and Task 6 `test_a_confirmation_holds_for_the_same_value_written_another_way`.
2. **A re-import that only moves a locator keeps the confirmation; a value change ends it.** Pinned by Task 6 `test_a_moved_locator_keeps_the_confirmation_and_a_new_value_ends_it`.
3. **A corrected linked answer clears the doubt on the other side (check 4).** Pinned by Task 4 `test_correcting_the_formula_clears_the_absorber_doubt` and, through the review, Task 7 `test_the_review_and_the_page_show_open_then_confirmed`.
4. **Bulk answers with many doubts give one list, not many conversations.** Pinned by Task 5 `test_many_answers_with_doubts_give_one_list` (`decide --answers`, 9 answers, 18 doubts) and Task 5 `test_a_template_import_lists_its_doubts_once` (preview and apply).
5. **A dry run or preview shows doubts and stores nothing.** Pinned by Task 5 `test_a_dry_run_shows_the_doubt_and_writes_nothing` and the preview half of `test_a_template_import_lists_its_doubts_once`.

## Architecture

- **Module.** `apps/api/isaac_api/local_import/answer_doubts.py` (imported as `AD`). Reads only the bundle Mapping and
  `readers.xray_tables`; never the source files. `labels.py` gains one reader of the filter facts it already derives.
- **Write path.** `record_decision` (`mutations.py:3931`) already reaches every write: `decide`, `decide --answers`
  (`cli.cmd_bundle_decide.decide_many`), `decide_question` (incl. label questions via `labels.decide`, which calls
  `record_decision` at `labels.py:2024,2293`), workbook import (`workbook_answers._run`), site import
  (`question_site.run_call`), template import (`template.py:3199`). After the entries are appended it calls
  `AD.write_doubts(...)` for the targets it recorded (never the `unchanged` ones: raised once), drops confirmed ones,
  adds `result["doubts"]` (only when non-empty) and one sentence per doubt to `statement`. A dry run runs
  `record_decision` on a copy, so it shows doubts and stores nothing. Bulk paths add one `AD.bulk_summary` block.
- **Review path.** `AD.current_doubts(bundle)` walks every current answer (governing `correct` on a candidate or
  conflict, latest `confirm`/`correct` on a missing value, latest `set_absorber` on a group), runs the same checks
  against the bundle as it is now, dedupes by `doubt_id`, and splits open from confirmed. `review.review`,
  `review_page.page_data` and `review.final_check(records_dir, bundle_dir)` call it; none refuses.
- **Doubt shape.** Frozen dataclass `Doubt(doubt_id, kind, target, value, value_key, field_path, run_ids, statement,
  evidence)`; JSON is every field but `value_key`. `doubt_id = "doubt-" + sha256(json([kind, target.kind, target.id,
  value_key]))[:12]` (Settled 3: no evidence in it). Check 4's target is canonical: the material target when the
  material side is an answer, else the group; its `value_key` names both sides (`"<formula key>|<El> <edge>"`), so a
  change to either ends a confirmation and both write orders give one id.
- **Confirmation.** `isaac bundle doubts <bundle> --confirm <id> [--confirm <id> ...] --by "<name>"` appends ONE
  scientist decision `{"target": {"kind": "experiment", "id": "experiment"}, "decision": "confirm_doubts", "value":
  [{"kind", "target", "value", "value_key"}, ...]}` (precedent: `review.accept`, `review.accept_guesses`). Matched by
  `(kind, target.kind, target.id, value_key)`. `decide` refuses the kind. The enum is closed in
  `bundle-v1.schema.json`, so the format goes 1.28.0 → 1.29.0 (Settled 9's fallback); an older bundle has none.
- **Evidence per check** (details in each task): (1) other deterministic parser candidates of the same fact and a
  missing value's `beamtime_context_candidate_ids`, filter slots via `labels.filter_evidence_by_run`; (2) a v0 result's
  merge `grid_eV` (`processing/run.py:2775`) and the import's scanned-edge `literal` (`bundle.py:7390`); (3) every
  zoned parser `*_utc` value; (4) per-run material answer or parser value vs the group's `set_absorber` or agreeing,
  tabulated absorber suggestion.
- **Exposures.** A doubt quotes a parser value: `record_decision` appends `record_exposure(bundle, "candidate", cid,
  AD.EXPOSURE_COMMAND)` for each quoted candidate (saved with the write); `bundle doubts` and `review` record theirs
  through `M.record_exposures`. A dry run's copy is discarded (named residue in the contract note).

## File Structure

Under `apps/api/isaac_api/local_import/`:
- Create `answer_doubts.py` — Doubt, normalisation, the four checks, confirmations, current doubts, sentences, `confirm`, `listing`.
- `labels.py` — `filter_evidence_by_run`; `_contradictions` removed; `decide` reports doubts. `mutations.py` — `record_decision` computes doubts; `_would_say`; `_decide_arguments` refuses `confirm_doubts`. `cli.py` — `decide --answers` summary; `bundle doubts`.
- `workbook_answers.py`, `question_site_import.py`, `template.py` — carry each answer's doubts, one summary per import. `bundle.py` + `bundle-v1.schema.json` — `confirm_doubts`, validator check, format 1.29.0. `review.py`, `review_page.py` — show open/confirmed doubts; `final_check` names open ones.

Elsewhere: `.claude/skills/isaac-historical-import/reference/questions-and-decisions.md` and `SKILL.md` (words only);
`docs/local-import-bundle-contract.md`; `docs/superpowers/plans/ISAAC_PRODUCT_DECISIONS.md` (DEC-109). Tests: create
`apps/api/tests/test_local_import_answer_doubts.py` (checks) and `test_local_import_answer_doubts_paths.py` (write
paths, confirm, review); modify `test_local_import_template.py`, `test_local_import_polish_r8.py` (one test each) and
the 16 files pinning `"1.28.0"` (Task 6).

Shared test scaffolding (both new files): `from tests_support_records import BY, REPO_ROOT, pristine_bundle` (the
module-scoped import of the synthetic multi-operator corpus, `tests_support_records.py:117`; other test modules are
imported as modules, as `test_local_import_anchored_knowledge.py:27` does), a `bdir` fixture copying it
(`shutil.copytree(pristine_bundle, tmp_path / "b")`), `SKILL = REPO_ROOT / ".claude/skills/isaac-historical-import"`,
`_digest(d) = sha256((d / "bundle.json").read_bytes())`, the module aliases `AD, B, L, M, R, RV, RP, S, W, QSI, cli`,
and these local helpers (`_doubted`, Task 6, is shared by Task 7):

```python
def _start(b, run_id, *, local):  # the #E candidate (local=False, a zoned value) or the #D one (local=True, value None)
    return next(c for c in b["candidates"] if c["target_field_path"] == "timestamps.acquired_start_utc"
                and c["run_id"] == run_id and (c["value"] is None) == local)
def _miss(b, path, run_id):
    return next(m for m in b["missing_values"] if m["target_field_path"] == path and m["run_id"] == run_id)
def _with_group(bdir, *, grid_eV=(11100.0, 11400.0), runs=("run-001",)) -> str:
    """Hand-made group g1 over ``runs`` and result p1 whose merge step states ``grid_eV`` (shape of
    test_local_import_records._add_group, plus {"step": "merge", "outcome": {"n_scans": 1, "grid_eV": [...],
    "grid_from_source_id": <first scan's source_id>}}); saved; returns "g1". grid_eV=None: no merge step."""
```

Corpus facts the tests rely on (measured at d6ecf0dc): run-001's `#E` candidate value `2100-01-01T00:10:00+00:00`
at `01_01_ZZ1_acid_after500Cycling_filter10_100mV` / `line 2 header #E`; the latest file time is run-009's
`2100-01-01T01:30:00+00:00` (`08_03_ZZ3_alk_cycled_f30_1000mV`); each run's `#D` candidate has value `None`; every run
has a missing `sample.material.formula`; `xray_tables` Ir L3 = 11215.0, Pt L3 = 11564.0 eV, 98 elements.

---

### Task 1: Doubt model, normalisation, check 1 `contradicts_files`, the filter case moved onto it

**Files:** Create `answer_doubts.py`, `tests/test_local_import_answer_doubts.py`. Modify `labels.py`.

**Interfaces.** Consumes: `B.CONTRADICTS_LOCATOR`, `labels.filter_number`, `labels.readings_text`, `labels._facts`,
`labels._Ctx`, `questions.live_groups`. Produces:

```python
DOUBT_KINDS = ("contradicts_files", "edge_not_scanned", "outside_beamtime_times", "absorber_not_in_formula")
@dataclass(frozen=True)
class Doubt:
    doubt_id: str; kind: str; target: Mapping[str, str]; value: Any; value_key: str
    field_path: str | None; run_ids: tuple[str, ...]; statement: str; evidence: tuple[Mapping, ...]
    def as_json(self) -> dict: ...          # every field but value_key; tuples as lists
def same_answer(path: str | None, a: Any, b: Any) -> bool
def value_key(path: str | None, value: Any) -> str
def doubt_id(kind: str, target: Mapping, value_key: str) -> str           # "doubt-" + 12 hex
def make_doubt(kind: str, *, target: Mapping, value: Any, value_key: str, field_path: str | None,
               run_ids: Sequence[str], statement: str, evidence: Sequence[Mapping]) -> Doubt
class Index:                                  # built once per bundle read; every check takes index=None
    def __init__(self, bundle: Mapping): ...
def contradicts_files(bundle: Mapping, *, kind: str, obj: Mapping, decision: str, value: Any,
                      index: Index | None = None) -> list[Doubt]
# labels.py
def filter_evidence_by_run(bundle: Mapping) -> dict[str, dict]   # run_id -> {"first_file", "fill": int|None, "readings": [...], "from": [...]}
```

- [ ] **Failing tests** (`test_local_import_answer_doubts.py`):

```python
def test_formatting_only_differences_are_not_doubts():
    assert AD.same_answer("context.temperature_K", 12, "12.0")
    assert AD.same_answer("sample.material.name", "Ir", " ir ")
    assert AD.same_answer("timestamps.acquired_start_utc", "2100-01-01T00:10:00+00:00", "2099-12-31T16:10:00-08:00")
    assert AD.same_answer(L.FILTER_PATH, "filter10", 10)
    assert not AD.same_answer("context.temperature_K", 12, 12.5)
    assert not AD.same_answer("sample.material.name", "IrO2", "RuO2")
    assert AD.value_key("context.temperature_K", "12") == AD.value_key("context.temperature_K", 12.0)
    assert AD.value_key("timestamps.acquired_start_utc", "2099-12-31T16:10:00-08:00") == "2100-01-01T00:10:00+00:00"
def test_the_doubt_id_names_kind_target_and_value_never_the_evidence():
    t = {"kind": "candidate", "id": "cand-0004"}
    a = AD.make_doubt("contradicts_files", target=t, value="x", value_key="x", field_path=None, run_ids=(),
                      statement="s", evidence=[{"locator": "line 2"}])
    b = AD.make_doubt("contradicts_files", target=t, value="x", value_key="x", field_path=None, run_ids=(),
                      statement="s", evidence=[{"locator": "line 9"}])
    assert a.doubt_id == b.doubt_id and re.fullmatch(r"doubt-[0-9a-f]{12}", a.doubt_id)
    assert AD.doubt_id("contradicts_files", t, "y") != a.doubt_id and "value_key" not in a.as_json()
def test_a_correction_no_unshown_file_evidence_supports_is_a_doubt(bdir):
    b = M.load(bdir); d4 = _start(b, "run-001", local=True)
    [d] = AD.contradicts_files(b, kind="candidate", obj=d4, decision="correct", value="2100-03-05T00:00:00Z")
    assert d.kind == "contradicts_files" and d.target == {"kind": "candidate", "id": d4["candidate_id"]}
    assert d.evidence[0]["relative_path"] == "01_01_ZZ1_acid_after500Cycling_filter10_100mV"
    assert d.evidence[0]["locator"] == "line 2 header #E" and d.run_ids == ("run-001",)
    assert "01_01_ZZ1_acid_after500Cycling_filter10_100mV" in d.statement and "you said" in d.statement
    assert "doubt" not in d.statement and "cand-" not in d.statement
    assert AD.contradicts_files(b, kind="candidate", obj=d4, decision="correct", value="2099-12-31T16:10:00-08:00") == []
    assert AD.contradicts_files(b, kind="candidate", obj=d4, decision="confirm", value=None) == []
def test_the_value_the_question_showed_is_never_compared_with_itself(bdir):
    b = M.load(bdir); e2 = _start(b, "run-001", local=False)   # its only other evidence (#D) has no instant
    assert AD.contradicts_files(b, kind="candidate", obj=e2, decision="correct", value="2100-03-05T00:00:00Z") == []
def test_ai_readings_and_locator_contradictions_are_not_file_evidence(bdir):
    b = M.load(bdir); e2, d4 = _start(b, "run-001", local=False), _start(b, "run-001", local=True)
    b.setdefault("ai_interpretations", []).append(
        {"target": {"kind": "candidate", "id": e2["candidate_id"]}, "strength": B.CONTRADICTS_LOCATOR})
    assert AD.contradicts_files(b, kind="candidate", obj=d4, decision="correct", value="2100-03-05T00:00:00Z") == []
def test_a_missing_value_is_checked_against_its_beamtime_context(bdir):
    b = M.load(bdir); e2 = _start(b, "run-001", local=False)
    m = _miss(b, "timestamps.acquired_end_utc", "run-001"); m["beamtime_context_candidate_ids"] = [e2["candidate_id"]]
    assert AD.contradicts_files(b, kind="missing_value", obj=m, decision="correct", value="2100-01-01T00:10:00Z") == []
    [d] = AD.contradicts_files(b, kind="missing_value", obj=m, decision="correct", value="2100-02-01T00:00:00Z")
    assert d.evidence[0]["candidate_id"] == e2["candidate_id"]
def test_an_answer_equal_to_one_of_the_disagreeing_readings_is_not_a_doubt(bdir):
    b = M.load(bdir)
    for conf in b["conflicts"]:
        for r in conf["readings"]:
            assert AD.contradicts_files(b, kind="conflict", obj=conf, decision="correct", value=r["value"]) == []
```

- [ ] **Run** `RUN test_local_import_answer_doubts.py ad-t1` — expect FAIL (`ModuleNotFoundError: answer_doubts`).
- [ ] **Implement** in `answer_doubts.py`. Normalisation (the algorithm the signatures do not fix):
  - `same_answer`: `path == labels.FILTER_PATH` → both `filter_number` ints, equal; `path` ends `_utc` → both parse
    with `datetime.fromisoformat(s.replace("Z", "+00:00"))` and carry `tzinfo` → equal instants (else `False`);
    both numbers (int/float, not bool) or strings fully matching `^[-+]?\d+(\.\d+)?([eE][-+]?\d+)?$` → `float(a) ==
    float(b)`; both strings → `a.strip().casefold() == b.strip().casefold()`; else `json.dumps` equality (sort_keys).
  - `value_key`: the same normal form as text: filter → `str(int)`; `_utc` → `astimezone(timezone.utc).isoformat()`;
    number → `repr(float(x))`; string → `strip().casefold()`; else `json.dumps(sort_keys=True)`.
  - Comparable evidence for check 1: on a `_utc` path a reading counts only if it parses as a zoned instant; on any
    path `None` never counts. A candidate's readings are its `value` then its `observed_literals`; it counts only with a
    `deterministic_parser`/`supports` entry whose `relative_path` is set (that entry is the doubt's evidence:
    `{"candidate_id", "relative_path", "locator", "reading"}`).
  - Gating: candidate and conflict only on `decision == "correct"`; missing value on `confirm`/`correct`; `value is None`
    → `[]`. A conflict is checked as its candidate (excluding that candidate). An answer equal to any reading of a
    conflict on the same candidate is never a doubt (the files disagree; the scientist chose one). A doubt arises when
    comparable readings exist and the answer `same_answer`s none of them. `answer_doubts.py` imports `labels`,
    `review`, `suggestions` and `questions` lazily inside functions, as its peers do, so no import cycle forms.
  - Statement (check 1): `f"{relative_path} ({locator}) says {shown(reading)}, you said {shown(value)}"`, `shown` =
    `review.value_words(path, v)`. Filter slots (missing value at `labels.FILTER_PATH`): evidence from
    `labels.filter_evidence_by_run(bundle)[run_id]`; read = `[fill]` if `fill is not None` else filter numbers of
    `readings`; statement keeps today's wording: `f"{first_file}: you gave {value!r} (filter {n}), but the files read "
    + (readings_text(readings) if readings else f"{read[0]} ({', '.join(from) or 'files'})")`.
  - `labels.filter_evidence_by_run`: from `_facts(bundle, Q.live_groups(bundle), _Ctx(bundle))`, every run of each fact:
    `fill = f.filter if not f.decided.get("filter") else None` (a disagreement answer is not a file value), `readings
    = f.readings.get("filter") or []`, `from = sorted(f.filter_from)`, `first_file = f.stems[0]`.
  - `labels.decide`: delete `_contradictions` and the note sentence `" It contradicts the files: …"` (Settled 2:
    derived, not stored); collect `r.get("doubts")` of each `record_decision` call, dedupe by `doubt_id`, return
    `"doubts"` (when any) and `"contradicts_files": list(dict.fromkeys(statements of that kind))`; keep the reply
    sentence `" Recorded as you gave it, but it contradicts the files: " + "; ".join(those[:3]) + "."`.
    (Until Task 5 wires `record_decision`, `labels.decide` calls `AD.contradicts_files` itself on each written slot;
    Task 5 replaces that call with the reply's `doubts`.)
- [ ] **Run** `RUN test_local_import_answer_doubts.py ad-t1` — expect PASS; then `RUN test_local_import_polish_r8.py ad-r8`
  (keeps `test_a_typed_filter_the_files_contradict_is_named` passing) and `RUN test_local_import_condition_labels.py ad-cl` — PASS.
- [ ] **Commit** `git add apps/api/isaac_api/local_import/{answer_doubts,labels}.py apps/api/tests/test_local_import_answer_doubts.py`;
  `git commit -m` with message `"Answers worth a check: the doubt shape, normalisation and the files check (filter case moved onto it)\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"`
  (every commit below: the same form, its message ending with that Co-Authored-By line).

### Task 2: Check 2 `edge_not_scanned`

**Files:** Modify `answer_doubts.py`, `tests/test_local_import_answer_doubts.py`.

**Interfaces.** Consumes `xray_tables.edge_energy`, `xray_tables.source`, `suggestions.SCANNED_EDGE_ROLE`. Produces:

```python
EDGE_TABLE = "readers/xray_tables.py"
def scanned_range_of(entry: Mapping) -> tuple[float, float] | None      # parses "inside a scan from A to B eV"
def scanned_ranges(bundle: Mapping, group: Mapping, index: Index | None = None) -> list[dict]  # [{"range_eV": [lo, hi], "relative_path", "locator"}]
def edge_not_scanned(bundle: Mapping, *, group: Mapping, element: str, edge: str,
                     index: Index | None = None) -> list[Doubt]
```

- [ ] **Failing tests:**

```python
def test_an_absorber_edge_outside_the_scanned_grid_is_a_doubt(bdir):
    gid = _with_group(bdir); b = M.load(bdir); g = next(x for x in b["record_groups"] if x["group_id"] == gid)
    [d] = AD.edge_not_scanned(b, group=g, element="Pt", edge="L3")
    assert d.kind == "edge_not_scanned" and d.target == {"kind": "record_group", "id": "g1"} and d.value == "Pt L3"
    assert {"compared_with": 11564.0, "source": AD.EDGE_TABLE} in [dict(e) for e in d.evidence]
    assert any(e.get("range_eV") == [11100.0, 11400.0] for e in d.evidence)
    assert "11564 eV" in d.statement and "11100 to 11400 eV" in d.statement
    assert AD.edge_not_scanned(b, group=g, element="Ir", edge="L3") == []
    assert AD.edge_not_scanned(b, group=g, element="Pt", edge="M5") == []          # not in the table: not checked
def test_no_known_range_means_no_check(bdir):
    gid = _with_group(bdir, grid_eV=None); b = M.load(bdir); g = next(x for x in b["record_groups"] if x["group_id"] == gid)
    assert AD.edge_not_scanned(b, group=g, element="Pt", edge="L3") == []
def test_the_scanned_edge_evidence_the_import_keeps_gives_a_range(bdir):
    gid = _with_group(bdir, grid_eV=None); b = M.load(bdir); g = next(x for x in b["record_groups"] if x["group_id"] == gid)
    key = next(r["run_key"] for r in b["runs"] if r["run_id"] == "run-001")
    entry = {"element": "Ir", "edge": "L3", "source_path": "SYN_scan_001.xdi", "run_key": key, "role": S.SCANNED_EDGE_ROLE,
             "locator": "'Requested Energy' column, data rows 10..40",
             "literal": "finest steps (0.25 eV) from 11200 to 11240 eV, inside a scan from 11000 to 11500 eV"}
    assert AD.scanned_range_of(entry) == (11000.0, 11500.0)
    b["experiment"].setdefault("element_evidence", []).append(entry)
    assert AD.edge_not_scanned(b, group=g, element="Ir", edge="L3") == []
    [d] = AD.edge_not_scanned(b, group=g, element="Pt", edge="L3")
    assert any(e.get("relative_path") == "SYN_scan_001.xdi" for e in d.evidence)
```

- [ ] **Run** `RUN test_local_import_answer_doubts.py ad-t2` — expect FAIL (`AttributeError: edge_not_scanned`).
- [ ] **Implement.** Ranges: every result of the group (`group_id` match, not `B.processing_not_applicable`) whose merge
  step outcome carries `grid_eV` (evidence path: the source of `grid_from_source_id`, locator `"merge step energy
  grid"`), plus each scanned-edge entry for the group's `member_run_keys`; `scanned_range_of` = regex
  `r"inside a scan from ([-+]?\d+(?:\.\d+)?(?:e[-+]?\d+)?) to ([-+]?\d+(?:\.\d+)?(?:e[-+]?\d+)?) eV"` on `literal`.
  Doubt when `edge_energy` is not `None`, ranges exist, and the energy is outside `[min lo, max hi]` (the union span:
  fewer false alarms). `value = value_key = f"{element} {edge}"`, `field_path = None`, `run_ids` = the group's runs.
  Statement: `f"the {element} {edge} edge is at {E:g} eV ({EDGE_TABLE}), but {path} was scanned from {lo:g} to {hi:g} eV"`.
- [ ] **Run** `RUN test_local_import_answer_doubts.py ad-t2`, `RUN test_local_import_xray_tables.py ad-xt`,
  `RUN test_local_import_polish_c2a.py ad-c2a` — PASS.
- [ ] **Commit** `git add apps/api/isaac_api/local_import/answer_doubts.py apps/api/tests/test_local_import_answer_doubts.py`;
  message `"Answers worth a check: an absorber edge outside the scanned energy range\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"`.

### Task 3: Check 3 `outside_beamtime_times`

**Files:** Modify `answer_doubts.py`, `tests/test_local_import_answer_doubts.py`.

**Interfaces.** Produces:

```python
TIME_MARGIN = timedelta(days=1)
def file_time_span(bundle: Mapping, index: Index | None = None) -> tuple[tuple[datetime, dict], tuple[datetime, dict]] | None
def outside_beamtime_times(bundle: Mapping, *, kind: str, obj: Mapping, value: Any, index: Index | None = None) -> list[Doubt]
```

- [ ] **Failing tests:**

```python
def test_the_beamtime_file_times_span_its_first_and_last_header(bdir):
    (lo, lo_ev), (hi, hi_ev) = AD.file_time_span(M.load(bdir))
    assert lo == datetime(2100, 1, 1, 0, 10, tzinfo=timezone.utc) and lo_ev["relative_path"].startswith("01_01_ZZ1")
    assert hi == datetime(2100, 1, 1, 1, 30, tzinfo=timezone.utc) and hi_ev["relative_path"] == "08_03_ZZ3_alk_cycled_f30_1000mV"
    assert AD.TIME_MARGIN == timedelta(days=1)
@pytest.mark.parametrize(("value", "doubted"), [
    ("2099-12-30T00:00:00Z", True), ("2099-12-31T01:00:00Z", False), ("2100-01-02T01:29:00Z", False),
    ("2100-01-02T01:31:00Z", True), ("2099-12-31T17:00:00-08:00", False)])
def test_a_time_more_than_a_day_outside_the_files_is_a_doubt(bdir, value, doubted):
    b = M.load(bdir); d4 = _start(b, "run-001", local=True)
    got = AD.outside_beamtime_times(b, kind="candidate", obj=d4, value=value)
    assert [d.kind for d in got] == (["outside_beamtime_times"] if doubted else [])
def test_no_file_times_means_no_time_check(bdir):
    b = M.load(bdir)
    for c in b["candidates"]:
        if str(c["target_field_path"]).endswith("_utc"):
            c["value"] = None
    m = _miss(b, "timestamps.acquired_end_utc", "run-001")
    assert AD.outside_beamtime_times(b, kind="missing_value", obj=m, value="2001-01-01T00:00:00Z") == []
    assert AD.outside_beamtime_times(b, kind="missing_value", obj=_miss(b, "sample.sample_form", "run-001"), value="x") == []
```

- [ ] **Run** `RUN test_local_import_answer_doubts.py ad-t3` — expect FAIL.
- [ ] **Implement.** File times: candidates with a `_utc` path, a zoned parser `value`, a `deterministic_parser`/`supports`
  entry with a `relative_path`, not targeted by a `contradicts_locator` reading; never a decision, fill or reading.
  Doubt when the answer parses zoned and is `< lo - TIME_MARGIN` or `> hi + TIME_MARGIN`. Evidence: both end points
  `{"candidate_id", "relative_path", "locator", "reading"}`. Statement: `f"the files' own times run from {lo_words}
  ({lo_path}) to {hi_words} ({hi_path}); you said {value_words}, more than a day {'before' if early else 'after'}"`.
- [ ] **Run** `RUN test_local_import_answer_doubts.py ad-t3` — PASS.
- [ ] **Commit** `git add` the two files; message `"Answers worth a check: a time more than a day outside the beamtime's own file times\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"`.

### Task 4: Check 4 `absorber_not_in_formula`

**Files:** Modify `answer_doubts.py`, `tests/test_local_import_answer_doubts.py`.

**Interfaces.** Consumes `suggestions.absorber_decisions`, `suggestions.absorber_for_group`, `xray_tables.tables`,
`questions.live_groups`. Produces:

```python
MATERIAL_PATHS = ("sample.material.formula", "sample.material.name")
def formula_elements(text: Any) -> frozenset[str] | None
def absorber_not_in_formula(bundle: Mapping, *, kind: str, obj: Mapping, value: Any = None,
                            element: str | None = None, edge: str | None = None,
                            index: Index | None = None) -> list[Doubt]
```

- [ ] **Failing tests:**

```python
def test_only_a_whole_formula_is_read_as_one():
    assert AD.formula_elements("IrO2") == {"Ir", "O"} and AD.formula_elements("O") == {"O"}
    assert AD.formula_elements("Ir0.5Ru0.5O2") == {"Ir", "Ru", "O"}
    for text in ("iridium oxide on carbon", "Ir(OH)3", "Xx2", "", None, 12):
        assert AD.formula_elements(text) is None
def test_a_formula_without_the_answered_absorber_is_a_doubt_whichever_comes_second(bdir):
    gid = _with_group(bdir)
    M.decide(bdir, target_ids=[gid], decision="set_absorber", value=None, element="Ru", edge="K", **BY)
    b = M.load(bdir); m = _miss(b, "sample.material.formula", "run-001")
    [d] = AD.absorber_not_in_formula(b, kind="missing_value", obj=m, value="IrO2")
    assert d.target == {"kind": "missing_value", "id": m["value_id"]} and d.value == "IrO2"
    assert "Ru" in d.statement and "01_01_ZZ1_acid_after500Cycling_filter10_100mV" in d.statement
    assert AD.absorber_not_in_formula(b, kind="missing_value", obj=m, value="RuO2") == []
    assert AD.absorber_not_in_formula(b, kind="missing_value", obj=m, value="iridium oxide on carbon") == []
    M.decide(bdir, target_ids=[m["value_id"]], decision="correct", value="IrO2", **BY)
    b = M.load(bdir); g = next(x for x in b["record_groups"] if x["group_id"] == gid)
    [d2] = AD.absorber_not_in_formula(b, kind="record_group", obj=g, element="Ru", edge="K")
    assert d2.doubt_id == d.doubt_id                       # one doubt, whichever side was answered second
def test_correcting_the_formula_clears_the_absorber_doubt(bdir):
    gid = _with_group(bdir); m = _miss(M.load(bdir), "sample.material.formula", "run-001")["value_id"]
    M.decide(bdir, target_ids=[m], decision="correct", value="IrO2", **BY)
    M.decide(bdir, target_ids=[gid], decision="set_absorber", value=None, element="Ru", edge="K", **BY)
    M.decide(bdir, target_ids=[m], decision="correct", value="RuO2", **BY)
    g = next(x for x in M.load(bdir)["record_groups"] if x["group_id"] == gid)
    assert AD.absorber_not_in_formula(M.load(bdir), kind="record_group", obj=g, element="Ru", edge="K") == []
def test_an_untabulated_absorber_raises_nothing_and_a_mixed_group_names_the_run(bdir):
    gid = _with_group(bdir, runs=("run-001", "run-002")); b = M.load(bdir)
    g = next(x for x in b["record_groups"] if x["group_id"] == gid)
    m1, m2 = (_miss(b, "sample.material.formula", r)["value_id"] for r in ("run-001", "run-002"))
    assert AD.absorber_not_in_formula(b, kind="record_group", obj=g, element="Zz", edge="L3") == []   # untabulated
    M.decide(bdir, target_ids=[m1], decision="correct", value="IrO2", **BY)
    M.decide(bdir, target_ids=[m2], decision="correct", value="RuO2", **BY)
    [d] = AD.absorber_not_in_formula(M.load(bdir), kind="record_group", obj=g, element="Ru", edge="K")
    assert d.run_ids == ("run-001",) and d.target["id"] == m1
```

- [ ] **Run** `RUN test_local_import_answer_doubts.py ad-t4` — expect FAIL.
- [ ] **Implement.** `formula_elements`: string, `re.fullmatch(r"(?:[A-Z][a-z]?(?:\d+(?:\.\d+)?)?)+", text.strip())`,
  every symbol of `re.findall(r"[A-Z][a-z]?", …)` a key of `xray_tables.tables()["edges"]`, else `None`. Material per
  run: for each path in `MATERIAL_PATHS` (name only when `formula_elements` reads it), the answer (candidate governed
  by `correct`; missing value latest `confirm`/`correct`) else the candidate's parser `value`; fills never. Absorber per
  live group holding the run: latest `set_absorber` (answer), else the suggestion when `status == "agrees"` and its
  element is tabulated. A doubt needs at least one answered side; since `doubts_for` never runs check 4 for a
  candidate `confirm` (a file value) and `current_doubts` walks answers only, two file values never meet. Canonical target: the material target when the
  material side is an answer, else the group; `value` = the answered side's value; `value_key =
  f"{value_key(path, material)}|{element} {edge}"`; `field_path` = the material path; `run_ids` = (that run,).
  Statement: `f"{stem}: the material {material!r} has no {element} in it, but the absorber {'you gave' if answered
  else 'the files suggest'} for its group is {element} {edge}"` (`stem` = the run's `stem`).
- [ ] **Run** `RUN test_local_import_answer_doubts.py ad-t4`, `RUN test_local_import_anchored_knowledge.py ad-ak` — PASS.
- [ ] **Commit** `git add` the two files; message `"Answers worth a check: a formula that does not hold the absorber\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"`.

### Task 5: Wiring — every write path says its doubts, a dry run stores nothing

**Files:** Modify `answer_doubts.py`, `mutations.py`, `labels.py`, `cli.py`, `workbook_answers.py`,
`question_site_import.py`, `template.py`. Create `tests/test_local_import_answer_doubts_paths.py`. Modify
`tests/test_local_import_template.py`, `tests/test_local_import_polish_r8.py`.

**Interfaces.** Produces:

```python
# answer_doubts.py
WRITE_LEAD = "Recorded as you gave it. "; DRY_RUN_LEAD = "It would be recorded as you gave it. "
LINE_PREFIX = "Worth a check: "; DOUBTS_SAID = 5; EXPOSURE_COMMAND = "answer check"
def doubts_for(bundle: Mapping, *, kind: str, obj: Mapping, decision: str, value: Any, element: str | None = None,
               edge: str | None = None, index: Index | None = None) -> list[Doubt]       # checks 1-4, deduped
def confirmations(bundle: Mapping) -> dict[tuple[str, str, str, str], Mapping]          # stub {} until Task 6
def write_doubts(bundle: Mapping, recorded: Sequence[tuple[str, str, Mapping]], *, decision: str, value: Any,
                 element: str | None, edge: str | None) -> list[Doubt]                  # unconfirmed only
def doubt_sentence(doubts: Sequence[Doubt | Mapping]) -> str
def bulk_summary(entries: Sequence[Mapping], *, applied: bool = True) -> dict | None
#   entries: [{"where": str | None, "doubts": [doubt json]}] -> {"answers", "total", "items", "statement"} or None
```

`record_decision` gains no parameter: right before the "A PLAIN STATEMENT FIRST" block it computes
`AD.write_doubts(bundle, [(tid, kind, obj) for tid, (kind, obj) in zip(target_ids, planned) if tid in set(recorded)],
decision=decision, value=value, element=element, edge=edge)`; when non-empty: `result["doubts"] = [d.as_json() …]`,
`statement = f"{statement} {AD.doubt_sentence(doubts)}"`, and `record_exposure(bundle, "candidate", cid,
AD.EXPOSURE_COMMAND)` per quoted candidate. `_would_say` replaces `AD.WRITE_LEAD` with `AD.DRY_RUN_LEAD`.

- [ ] **Failing tests** (`test_local_import_answer_doubts_paths.py`; `_digest = sha256(bundle.json bytes)`):

```python
def test_decide_saves_the_answer_and_says_its_doubts(bdir):
    d4 = _start(M.load(bdir), "run-001", local=True)["candidate_id"]
    out = M.decide(bdir, target_ids=[d4], decision="correct", value="2100-03-05T00:00:00Z", **BY)
    assert out["recorded"] == [d4]
    assert sorted(d["kind"] for d in out["doubts"]) == ["contradicts_files", "outside_beamtime_times"]
    assert "Recorded as you gave it. Worth a check: " in out["statement"] and "doubt-" not in out["statement"]
    saved = M.load(bdir)
    assert saved["scientist_decisions"][-1]["value"] == "2100-03-05T00:00:00Z"
    assert "doubt-" not in (bdir / "bundle.json").read_text() and B.validate_bundle(saved) == []
def test_an_answer_the_files_support_says_nothing_and_a_replay_raises_nothing(bdir):
    d4 = _start(M.load(bdir), "run-001", local=True)["candidate_id"]
    ok = M.decide(bdir, target_ids=[d4], decision="correct", value="2099-12-31T16:10:00-08:00", **BY)
    assert "doubts" not in ok and "Worth a check" not in ok["statement"]
    M.decide(bdir, target_ids=[d4], decision="correct", value="2100-03-05T00:00:00Z", **BY)
    again = M.decide(bdir, target_ids=[d4], decision="correct", value="2100-03-05T00:00:00Z", **BY)
    assert again["unchanged"] == [d4] and "doubts" not in again
def test_a_dry_run_shows_the_doubt_and_writes_nothing(bdir):
    d4 = _start(M.load(bdir), "run-001", local=True)["candidate_id"]; before = _digest(bdir)
    out = M.decide(bdir, target_ids=[d4], decision="correct", value="2100-03-05T00:00:00Z", dry_run=True, **BY)
    assert out["dry_run"] and len(out["doubts"]) == 2 and _digest(bdir) == before
    assert "It would be recorded as you gave it. Worth a check: " in out["statement"]
    assert "Recorded as you gave it" not in out["statement"]
def test_many_answers_with_doubts_give_one_list(bdir, tmp_path, capsys):
    b = M.load(bdir); runs = [f"run-00{n}" for n in range(1, 10)]
    answers = [{"target": [_start(b, r, local=True)["candidate_id"]], "value": "2099-06-01T00:00:00Z"} for r in runs]
    (tmp_path / "answers.json").write_text(json.dumps(answers))
    assert cli.main(["bundle", "decide", str(bdir), "--answers", str(tmp_path / "answers.json"),
                     "--decision", "correct", "--by", BY["by"]]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["recorded"] == 9 and out["doubts"]["answers"] == 9 and out["doubts"]["total"] == 18
    assert out["statement"].count("worth a check") == 1 and "9 answers are worth a check" in out["statement"]
def test_each_bulk_path_carries_the_answers_doubts(bdir):
    d4 = _start(M.load(bdir), "run-001", local=True)["candidate_id"]
    plan = {"call": "target", "target_ids": [d4], "decision": "correct", "value": "2100-03-05T00:00:00Z", "note": "SYN"}
    assert len(W._outcome(dict(plan), bdir, by=BY["by"], orcid=None, dry_run=True)["doubts"]) == 2
    assert len(QSI._outcome(dict(plan), bdir, by=BY["by"], note="SYN", dry_run=True)["doubts"]) == 2
def test_the_bulk_summary_says_the_count_once():
    one = {"doubt_id": "doubt-aaaaaaaaaaaa", "kind": "contradicts_files", "target": {"kind": "candidate", "id": "c1"},
           "statement": "A says 1, you said 2"}
    two = {**one, "doubt_id": "doubt-bbbbbbbbbbbb", "kind": "outside_beamtime_times"}
    s = AD.bulk_summary([{"where": "'Runs'!C3", "doubts": [one, two]}, {"where": None, "doubts": []}])
    assert (s["answers"], s["total"]) == (1, 2) and s["statement"].startswith("1 answer is worth a check")
    assert s["items"][0]["where"] == "'Runs'!C3" and AD.bulk_summary([{"where": None, "doubts": []}]) is None
```

In `tests/test_local_import_polish_r8.py`, beside `test_a_typed_filter_the_files_contradict_is_named` (its `bdir`,
`_lq`, `_gid`, `E1`, `BY`):

```python
def test_a_label_answer_reports_the_filter_doubt_from_the_write(bdir):
    b = M.load(bdir)
    out = L.decide(b, _lq(b, "filter"), decision="correct", value="filter20", only=f"group:{_gid(b, E1[0])}",
                   note=None, **BY)
    assert out["doubts"] and {d["kind"] for d in out["doubts"]} == {"contradicts_files"}
    assert all(d["target"]["kind"] == "missing_value" for d in out["doubts"])
    assert len(out["contradicts_files"]) == 1 and "files read 10" in out["contradicts_files"][0]
    assert not any("contradicts the files" in (d.get("note") or "") for d in b["scientist_decisions"])
```

In `tests/test_local_import_template.py` (uses its `grouped`, `_export`, `_fill`, `_import`, `_row_of`, `_col`,
`_digest`, `_miss`):

```python
def test_a_template_import_lists_its_doubts_once(grouped, tmp_path, capsys):
    b = M.load(grouped); run1 = b["runs"][0]
    gid = next(g["group_id"] for g in b["record_groups"] if run1["run_key"] in g["member_run_keys"])
    M.decide(grouped, target_ids=[gid], decision="set_absorber", value=None, element="Ru", edge="K", by=WHO, orcid=None)
    xlsx = _export(grouped, tmp_path)
    filled = _fill(xlsx, tmp_path / "f.xlsx", {("File List", f"{_col('Sample Formula')}{_row_of(xlsx, run1['run_id'])}"): "IrO2"})
    before = _digest(grouped)
    code, preview, _ = _import(grouped, filled, capsys)
    assert code == 0 and _digest(grouped) == before
    assert [d["kind"] for d in preview["doubts"]["items"]] == ["absorber_not_in_formula"]
    code, applied, _ = _import(grouped, filled, capsys, "--apply")
    assert code == 0 and [d["kind"] for d in applied["doubts"]["items"]] == ["absorber_not_in_formula"]
    assert "1 answer is worth a check" in applied["doubts"]["statement"]
```

- [ ] **Run** `RUN test_local_import_answer_doubts_paths.py ad-t5`, `RUN test_local_import_template.py ad-tp`,
  `RUN test_local_import_polish_r8.py ad-r8` — expect FAIL (`KeyError: 'doubts'`).
- [ ] **Implement.**
  - `doubts_for`: dispatch — check 1 (all value kinds), check 3 (`_utc` paths), check 4 (material paths, or
    `decision == "set_absorber"` on a group), check 2 (`set_absorber` on a group); `kind` "processing_result",
    "experiment", "merge_candidate", "run", "source" → `[]`. `write_doubts` builds one `Index`, drops doubts whose
    `(kind, target.kind, target.id, value_key)` is in `confirmations(bundle)`, dedupes by id.
  - `doubt_sentence(ds)`: `WRITE_LEAD + " ".join(f"{LINE_PREFIX}{d.statement}." for d in ds[:DOUBTS_SAID])` +
    `f" (and {len(ds) - DOUBTS_SAID} more worth a check)"` when longer.
  - `bulk_summary`: `answers` = distinct targets, `total` = doubts; `statement = f"{answers} answer{'' if answers == 1
    else 's'} {'is' if answers == 1 else 'are'} worth a check (each {'recorded' if applied else 'would be recorded'}
    as given): " + "; ".join(f"{where + ': ' if where else ''}{statement}" for the first 5) + (f"; and {total - 5}
    more" if total > 5) + ". Read them to the scientist once and ask whether they are right."`; `items` = each doubt
    json plus `"where"`.
  - `decide_many` (`cli.py`): top-level `"doubts": AD.bulk_summary([{"where": f"answer {i + 1}", "doubts":
    (d.get("result") or {}).get("doubts") or []} …])` when not `None`, its statement appended.
  - `workbook_answers._outcome` and `question_site_import._outcome` return `"doubts": result.get("doubts")` when any;
    `workbook_answers.import_answers` adds `"doubts": AD.bulk_summary([{"where": f"'{p['tab']}'!{p['cell']}", …}],
    applied=apply)` and appends its statement; `render_report` prints a "Worth a check:" list. Site import: `where =
    row.get("title") or f"answer {row['entry']}"`, the `doubts` kept on each `row["decisions"]` entry.
  - `template.plan_and_record`: collect `res.get("doubts")` per call into `report["doubts_raw"]` with `where =
    cell["cell"]`; `import_template` returns `"doubts": AD.bulk_summary(report.pop("doubts_raw"), applied=apply)`
    when not `None`; its renderer prints the list.
  - `labels.decide`: drop Task 1's direct `AD.contradicts_files` call; read `r.get("doubts")` from each
    `record_decision` reply.
  - Existing suites: an exact-statement assertion that now carries a correct doubt is updated to the new sentence,
    never loosened to hide it; a doubt that is wrong by the four rules is a bug in `answer_doubts.py`.
- [ ] **Run** `RUN test_local_import_answer_doubts_paths.py ad-t5`, `RUN test_local_import_answer_doubts.py ad-t1`,
  `RUN test_local_import_template.py ad-tp`, then each of `test_local_import_audit_decide.py`,
  `test_local_import_polish_r8.py`, `test_local_import_condition_labels.py`, `test_local_import_workbook_answers.py`,
  `test_local_import_question_site.py`, `test_local_import_template_adopt.py`, `test_local_import_records.py`,
  `test_local_import_answer_memory.py` — PASS. Then the sweep, one file at a time:
  `for f in $PWD/apps/api/tests/test_local_import_*.py; do n=$(basename $f .py); PYTHONPATH=$PWD/src:$PWD/apps/api /Users/krishverma/Documents/ISAAC/isaac-metadata-assistant/.venv/bin/python -m pytest -q $f --basetemp=/private/tmp/claude-501/ad-$n -p no:warnings || echo "FAIL $n"; rm -rf /private/tmp/claude-501/ad-$n; done`.
- [ ] **Commit** `git add apps/api/isaac_api/local_import/{answer_doubts,mutations,labels,cli,workbook_answers,question_site_import,template}.py apps/api/tests/test_local_import_{answer_doubts_paths,template,polish_r8}.py`
  (plus any statement assertion updated by the sweep); message `"Answers worth a check: every write path saves the answer and says its doubts\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"`.

### Task 6: The confirmation decision (format 1.29.0) and `isaac bundle doubts`

**Files:** Modify `bundle.py`, `bundle-v1.schema.json`, `mutations.py`, `answer_doubts.py`, `cli.py`,
`tests/test_local_import_answer_doubts_paths.py`, and the 16 test files that pin `"1.28.0"`
(`grep -rln '1\.28\.0' apps/api/tests`).

**Interfaces.** Produces:

```python
# bundle.py
CONFIRM_DOUBTS_DECISION = "confirm_doubts"; MAX_DOUBTS_CONFIRMED = 500; FORMAT_VERSION = "1.29.0"
def doubt_confirmation_errors(d: Mapping) -> list[str]
# answer_doubts.py
def confirmations(bundle: Mapping) -> dict[tuple[str, str, str, str], Mapping]   # key -> the confirm_doubts entry
def current_doubts(bundle: Mapping) -> dict          # {"open": [Doubt], "confirmed": [(Doubt, Mapping)]}
def listing(bundle_dir: Path) -> dict                # {"open": [json], "confirmed": [json + confirmed_by/_utc/decision_id], "statement"}
def confirm(bundle_dir: Path, doubt_ids: Sequence[str], *, by: str, orcid: str | None = None,
            note: str | None = None, dry_run: bool = False) -> dict
# cli.py: isaac bundle doubts <bundle_dir> [--confirm <doubt_id>]... [--by NAME] [--orcid] [--note] [--dry-run]
def cmd_bundle_doubts(args) -> int
```

- [ ] **Failing tests:**

```python
def _doubted(bdir, value="2100-03-05T00:00:00Z"):
    d4 = _start(M.load(bdir), "run-001", local=True)["candidate_id"]
    return d4, M.decide(bdir, target_ids=[d4], decision="correct", value=value, **BY)["doubts"]
def test_confirming_by_id_keeps_the_value_and_moves_the_doubt_to_confirmed(bdir):
    d4, doubts = _doubted(bdir); ids = [d["doubt_id"] for d in doubts]
    out = AD.confirm(bdir, ids, by=BY["by"])
    assert out["recorded"] and out["statement"].startswith("Noted:") and "nothing was changed" in out["statement"]
    saved = M.load(bdir); entry = saved["scientist_decisions"][-1]
    assert entry["decision"] == "confirm_doubts" and entry["target"] == {"kind": "experiment", "id": "experiment"}
    assert {x["kind"] for x in entry["value"]} == {"contradicts_files", "outside_beamtime_times"}
    assert saved["format_version"] == "1.29.0" and B.validate_bundle(saved) == []
    now = AD.current_doubts(saved)
    assert now["open"] == [] and sorted(d.doubt_id for d, _ in now["confirmed"]) == sorted(ids)
    # a new decision (another decider: a note alone is not part of the replay signature) raises nothing confirmed
    again = M.decide(bdir, target_ids=[d4], decision="correct", value="2100-03-05T00:00:00Z",
                     by="Second Synthetic Scientist", orcid=None)
    assert again["recorded"] == [d4] and "doubts" not in again
    assert AD.confirm(bdir, ids, by=BY["by"])["recorded"] is False         # the same yes is recorded once
def test_a_confirmation_holds_for_the_same_value_written_another_way(bdir):
    d4, doubts = _doubted(bdir); AD.confirm(bdir, [d["doubt_id"] for d in doubts], by=BY["by"])
    out = M.decide(bdir, target_ids=[d4], decision="correct", value="2100-03-04T16:00:00-08:00", **BY)
    assert "doubts" not in out
def test_a_moved_locator_keeps_the_confirmation_and_a_new_value_ends_it(bdir):
    d4, doubts = _doubted(bdir); AD.confirm(bdir, [d["doubt_id"] for d in doubts], by=BY["by"])
    b = M.load(bdir)
    for c in b["candidates"]:
        for e in c["evidence"]:
            e["locator"] = e["locator"].replace("line 2", "line 4")
    assert AD.current_doubts(b)["open"] == [] and len(AD.current_doubts(b)["confirmed"]) == 2
    out = M.decide(bdir, target_ids=[d4], decision="correct", value="2100-04-01T00:00:00Z", **BY)
    assert len(out["doubts"]) == 2 and len(AD.current_doubts(M.load(bdir))["open"]) == 2
def test_an_unknown_id_records_nothing_and_decide_cannot_record_a_confirmation(bdir):
    _, doubts = _doubted(bdir); before = _digest(bdir)
    with pytest.raises(M.MutationRefused) as exc:
        AD.confirm(bdir, [doubts[0]["doubt_id"], "doubt-000000000000"], by=BY["by"])
    assert exc.value.code == 6 and "isaac bundle doubts" in str(exc.value) and _digest(bdir) == before
    with pytest.raises(M.MutationRefused, match="bundle doubts"):
        M.decide(bdir, target_ids=["experiment"], decision="confirm_doubts", value=None, **BY)
    assert AD.confirm(bdir, [doubts[0]["doubt_id"]], by=BY["by"], dry_run=True)["recorded"] is False
    assert _digest(bdir) == before
def test_the_cli_lists_and_confirms_several_ids(bdir, capsys):
    _, doubts = _doubted(bdir)
    assert cli.main(["bundle", "doubts", str(bdir)]) == 0
    listed = json.loads(capsys.readouterr().out)
    assert {d["doubt_id"] for d in listed["open"]} == {d["doubt_id"] for d in doubts}
    argv = ["bundle", "doubts", str(bdir), *sum((["--confirm", d["doubt_id"]] for d in doubts), [])]
    assert cli.main(argv) == 2                                            # --confirm needs --by
    assert cli.main([*argv, "--by", BY["by"]]) == 0 and json.loads(capsys.readouterr().out)["recorded"]
    assert cli.main(["bundle", "doubts", str(bdir), "--by", BY["by"]]) == cli.EXIT_USAGE
def test_a_malformed_confirmation_is_refused_by_the_validator():
    d = {"decision_id": "d-00001", "decision": "confirm_doubts", "target": {"kind": "experiment", "id": "experiment"},
         "value": [{"kind": "not_a_kind", "target": {"kind": "candidate", "id": "c1"}, "value": 1, "value_key": "1"}]}
    assert B.doubt_confirmation_errors(d) and B.doubt_confirmation_errors({**d, "value": []})
    assert B.doubt_confirmation_errors({**d, "target": {"kind": "candidate", "id": "c1"}})
```

- [ ] **Run** `RUN test_local_import_answer_doubts_paths.py ad-t6` — expect FAIL (`AttributeError: confirm`).
- [ ] **Implement.**
  - Schema: `"confirm_doubts"` joins `$defs.scientist_decision.properties.decision.enum` (description: "1.29.0:
    confirm_doubts on the experiment (`bundle doubts --confirm --by`, never decide): the scientist's yes that the listed
    answers worth a check stand"), `"1.29.0"` joins `format_version.enum` with a description sentence. `bundle.py`:
    `FORMAT_VERSION`, `_VERSION_ORDER`, `CHANGES_ADDED_IN["1.29.0"] = "1.29.0: confirm_doubts, the scientist's yes that
    an answer worth a check stands (DEC-109)"`, `DECISIONS_BY_KIND["experiment"]`, `DOUBT_KINDS` (re-exported by `AD`),
    and `doubt_confirmation_errors` wired beside `submit_decision_errors` in `validate_bundle` (`bundle.py:11822`):
    experiment target; `value` a list of 1..`MAX_DOUBTS_CONFIRMED` objects with exactly `kind` (in `DOUBT_KINDS`),
    `target` `{kind, id}`, `value`, `value_key` (string, ≤ 300 chars).
  - `_decide_arguments` refuses the kind: "An answer worth a check is confirmed by `isaac bundle doubts <bundle_dir>
    --confirm <id> --by \"<your name>\"`, after the list was read to the scientist; `decide` cannot record it. Nothing
    was recorded."
  - `confirm`: `decider_name_problem(by)` → code 2; under `M.locked`, every id open or confirmed in `current_doubts`,
    else code 6 naming the unknown ids and `isaac bundle doubts <bundle_dir>`; all confirmed already → `recorded:
    False, already_confirmed`; `dry_run` → `recorded: False`, nothing written; else ONE entry appended as
    `review.accept_guesses` does (`M._decider`, `M.now_utc`, MAX check, `method: "scientist_answer"`, `note`), saved.
    Statement: `f"Noted: {by} checked {n} answer(s) worth a check and says {'it stands' if n == 1 else 'they stand'};
    nothing was changed."`. `confirmations`: each item of each entry keyed `(kind, target.kind, target.id,
    value_key)`. `current_doubts`: one `Index`, every current answer, `doubts_for`, dedupe, split. `listing`: under
    `M.locked`, exposures through `M.record_exposures(bundle_dir, [(pairs, "bundle doubts")])`.
  - CLI: `bsub.add_parser("doubts", help="answers worth a check: list them, or record the scientist's yes that they
    stand (--confirm <id> --by)")`; `--confirm` `action="append"`; `--by`/`--orcid`/`--note`/`--dry-run` without
    `--confirm` → `EXIT_USAGE`; run through `_mutation`.
  - Format churn: `"1.28.0"` → `"1.29.0"` only where a test pins the CURRENT version (`B.FORMAT_VERSION == …`,
    `saved["format_version"] == …`, `_VERSION_ORDER[-1]`), never in a sentence about what 1.28.0 added.
- [ ] **Run** `RUN test_local_import_answer_doubts_paths.py ad-t6`, `RUN test_local_import_bundle.py ad-lb`,
  `RUN test_local_import_answer_memory_default_on.py ad-amd`, then each of the 16 version-pinning files — PASS.
- [ ] **Commit** `git add apps/api/isaac_api/local_import/{bundle,mutations,answer_doubts,cli}.py apps/api/isaac_api/local_import/bundle-v1.schema.json apps/api/tests/`;
  message `"Answers worth a check: confirm by id, by the scientist's name (bundle 1.29.0)\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"`.

### Task 7: The review, the review page and the final check show doubts, never refuse

**Files:** Modify `review.py`, `review_page.py`, `answer_doubts.py`, `tests/test_local_import_answer_doubts_paths.py`.

**Interfaces.** Produces:

```python
# answer_doubts.py
OPEN_PREFIX = "Worth a check: "; CONFIRMED_PREFIX = "Your answer, confirmed though "
def groups_of(bundle: Mapping, doubt: Doubt) -> list[str]        # live groups whose runs the doubt names (or its group)
def review_block(bundle: Mapping) -> dict | None                 # {"open": [json], "confirmed": [json + confirmed_by]}
def open_sentence(n: int) -> str                                 # "1 of your answers is still worth a check" / "N … are …"
# review.py: review() gains "doubts" (when review_block is not None); render() prints them;
#            final_check(records_dir, bundle_dir) gains "open_doubts" (bundle_dir given) outside the digest
# review_page.py: page rows gain "doubt": {"open": bool, "text": str}; records gain "doubts": [text]; data gains "doubts": {"open": n, "confirmed": m}
```

- [ ] **Failing tests** (`RPT` = `import test_local_import_review_page as RPT`, its `CLEAN_RUN = "run-007"`):

```python
def test_the_review_and_the_page_show_open_then_confirmed(pristine_bundle, tmp_path):
    bdir = tmp_path / "b"; shutil.copytree(pristine_bundle, bdir)
    assert cli.main(["bundle", "group", str(bdir)]) == 0
    gid = RPT._make_clean(bdir)
    M.decide(bdir, target_ids=[gid], decision="set_absorber", value=None, element="Ru", edge="K", **BY)
    m = _miss(M.load(bdir), "sample.material.formula", RPT.CLEAN_RUN)["value_id"]
    M.decide(bdir, target_ids=[m], decision="correct", value="IrO2", **BY)
    R.build_records(bdir)
    out = RV.review(bdir)
    [d] = [x for x in out["doubts"]["open"] if x["kind"] == "absorber_not_in_formula"]
    assert d["target"] == {"kind": "missing_value", "id": m} and out["doubts"]["confirmed"] == []
    assert AD.OPEN_PREFIX + d["statement"] in RV.render(out)
    rec = next(r for r in RP.page_data(bdir)["records"] if r["group_id"] == gid)
    row = next(r for r in rec["rows"] if r["path"] == "sample.material.formula")
    assert row["doubt"] == {"open": True, "text": AD.OPEN_PREFIX + d["statement"]}
    assert (row["colour"], row["label"]) == (B.COLOUR_GREEN, "answer")        # a doubt changes no colour
    AD.confirm(bdir, [d["doubt_id"]], by=BY["by"])
    out = RV.review(bdir)
    [c] = [x for x in out["doubts"]["confirmed"] if x["doubt_id"] == d["doubt_id"]]
    assert c["confirmed_by"] == BY["by"] and d["doubt_id"] not in {x["doubt_id"] for x in out["doubts"]["open"]}
    assert AD.CONFIRMED_PREFIX + d["statement"] in RV.render(out)
    assert AD.CONFIRMED_PREFIX in RP.visible_text(RP.render_page(RP.page_data(bdir)))
    M.decide(bdir, target_ids=[m], decision="correct", value="RuO2", **BY)   # a corrected linked answer
    left = RV.review(bdir).get("doubts") or {}
    assert not any(x["kind"] == "absorber_not_in_formula" for x in [*left.get("open", []), *left.get("confirmed", [])])
def test_the_final_check_names_open_doubts_and_keeps_its_digest(bdir, tmp_path):
    _doubted(bdir); records = tmp_path / "records"; records.mkdir()
    plain, with_bundle = RV.final_check(records), RV.final_check(records, bdir)
    assert plain["digest"] == with_bundle["digest"] and "open_doubts" not in plain
    assert len(with_bundle["open_doubts"]) == 2 and "still worth a check" in with_bundle["statement"]
    asked = RV.final_check_question({**with_bundle, "values": 1, "guesses": 1, "deductions": 0})
    assert "still worth a check" in asked and "doubt" not in asked
```

- [ ] **Run** `RUN test_local_import_answer_doubts_paths.py ad-t7` — expect FAIL (`KeyError: 'doubts'`).
- [ ] **Implement.** `review()`: `"doubts": AD.review_block(bundle)` when not `None` (outside `listing`/digest, beside
  `data_checks`); exposures of quoted candidates join `exposed`. `render()`: after the listing, one line each
  `OPEN_PREFIX + statement` and `CONFIRMED_PREFIX + statement`. `final_check`: when `bundle_dir` is given and open
  doubts exist, `"open_doubts"` (json) and `statement += " " + AD.open_sentence(n) + "."`; the digest payload is
  untouched; `final_check_question` appends `f" {AD.open_sentence(n)}."` when `check.get("open_doubts")`. `bundle
  upload` is unchanged (it never stops on a doubt). `review_page.page_data`: one `current_doubts` per page; a row gets
  `doubt` when `row["path"] == doubt.field_path` and `gid in groups_of(bundle, doubt)`; a doubt with no row (an
  absorber's) goes to `rec["doubts"]`; `_row` renders `<span class="doubt">…</span>` before the source; `_record`
  renders `rec["doubts"]` as `<ul class="plain doubts">`; colours, labels and counts unchanged.
- [ ] **Run** `RUN test_local_import_answer_doubts_paths.py ad-t7`, then `test_local_import_review_page.py`,
  `test_local_import_fill_review.py`, `test_local_import_guesses.py`, `test_local_import_final_review.py`,
  `test_local_import_anchored_knowledge.py` — PASS.
- [ ] **Commit** `git add apps/api/isaac_api/local_import/{review,review_page,answer_doubts}.py apps/api/tests/test_local_import_answer_doubts_paths.py`;
  message `"Answers worth a check: the review, the page and the final check show them and never refuse\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"`.

### Task 8: Skill text, contract note, DEC-109

**Files:** Modify `.claude/skills/isaac-historical-import/reference/questions-and-decisions.md`,
`.claude/skills/isaac-historical-import/SKILL.md`, `docs/local-import-bundle-contract.md`,
`docs/superpowers/plans/ISAAC_PRODUCT_DECISIONS.md`. Test: `tests/test_local_import_answer_doubts_paths.py`.

**Interfaces.** Consumes the `bundle doubts` parser (Task 6), which `test_local_skill_files.py` checks every
`<isaac> bundle …` span against.

- [ ] **Failing test:**

```python
def test_the_skill_says_read_once_confirm_on_yes_never_argue():
    ref = (SKILL / "reference" / "questions-and-decisions.md").read_text(encoding="utf-8")
    sec = ref[ref.index("## Answers worth a check"):]
    for words in ("once", "is that right?", "--confirm", "--by", "never argue", "never call it an error",
                  "are these right?", "new value"):
        assert words in sec, words
    skill = (SKILL / "SKILL.md").read_text(encoding="utf-8")
    assert len(skill.splitlines()) <= 250 and "worth a check" in skill
    contract = (REPO_ROOT / "docs/local-import-bundle-contract.md").read_text(encoding="utf-8")
    assert "What 1.29.0 added" in contract and "DEC-109" in contract
    dec = (REPO_ROOT / "docs/superpowers/plans/ISAAC_PRODUCT_DECISIONS.md").read_text(encoding="utf-8")
    assert "### DEC-109" in dec and "i agree w the warn and dont block" in dec and "Save it, flag it" in dec
```

- [ ] **Run** `RUN test_local_import_answer_doubts_paths.py ad-t8` — expect FAIL (`ValueError: substring not found`).
- [ ] **Implement.**
  - `questions-and-decisions.md`, new section `## Answers worth a check` after `## Recording`: a reply's `doubts`
    (plain `statement` lines) are read to the scientist ONCE with their evidence, then one question ("is that right?");
    on yes `<isaac> bundle doubts <bundle> --confirm <doubt_id> --by "<name>"` (several `--confirm` for several);
    on a new value, record the new answer (it is checked afresh); never argue twice, never call it an error, never
    retype evidence. After a bulk import or several answers: read the whole `doubts` list once and ask "are these
    right?"; yes to all confirms all; the ones named wrong get new answers. A confirm runs only on the scientist's
    explicit yes after the list was read. A doubt holds nothing up; the review shows the open ones again.
  - `SKILL.md`: line 182 only, words added in place (stays 249 lines): "Read `reference/questions-and-decisions.md`
    (including answers worth a check)."
  - Contract: `### What 1.29.0 added (answers worth a check — DEC-109)` at the end of §9, and `## 32. Answers worth a
    check (2026-12-01, DEC-109) — format 1.29.0 for the confirmation only` with **What changed.**: the four checks and
    their evidence; doubts derived, never stored or exported; `confirm_doubts`; the replies' `doubts` and bulk summary;
    the labels note no longer carries "It contradicts the files"; residue: a dry run or preview that quotes a file
    value records no exposure; check 2 has no range on results of the default engine `isaac.xas.v1` (its merge step
    states no grid), so it runs there only from scanned-edge evidence.
  - `ISAAC_PRODUCT_DECISIONS.md`: `### DEC-109` after DEC-108, quoting Krish verbatim: "i agree w the warn and dont
    block" and "Save it, flag it"; the Settled 1–9 calls; format 1.29.0; truth plane unedited; question ids unchanged.
- [ ] **Run** `RUN test_local_import_answer_doubts_paths.py ad-t8`, `RUN test_local_skill_files.py ad-sf`,
  `RUN test_local_import_question_context.py ad-qc`, `RUN test_local_import_polish_c14f.py ad-c14f`,
  `RUN test_local_import_review_fixes.py ad-rf` — PASS.
- [ ] **Commit** `git add .claude/skills/isaac-historical-import docs/local-import-bundle-contract.md docs/superpowers/plans/ISAAC_PRODUCT_DECISIONS.md apps/api/tests/test_local_import_answer_doubts_paths.py`;
  message `"Answers worth a check: the skill's rule, the contract note and DEC-109\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"`.

---

## Self-review

- **Coverage.** Goals → Tasks 1–4 (checks), 5 (saved anyway, every write path), 6 + 8 (once, confirm or correct), 7
  (review, page, final check). Non-goals: nothing refuses (5–7 assert saved values and exit 0); only the shipped table;
  no AI; fills and processing answers skipped by `doubts_for`; answer memory reads `confirm`/`correct` only
  (`answer_memory.py:622`). Settled 1, 4 → Task 1; 2, 8 → Architecture and Task 7; 3, 9 → Task 6; 5 → Task 2; 6 → Tasks
  5, 6; 7 → Task 4. Names are fixed in the Interfaces blocks and used unchanged in later tasks.
