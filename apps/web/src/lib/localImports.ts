/*
 * LOCAL IMPORTS — the wire contract, the copy, and the pure helpers of the local-only
 * questions screen (`screens/LocalImports.tsx`) over `/api/local-bundles/*`
 * (`apps/api/isaac_api/local_bundles.py`).
 *
 * TWO GATES, AND THE NAV ITEM NEEDS BOTH:
 *
 *   1. THIS BUILD. `localImportsBuildEnabled()` is true only in a LOCAL build (`!isHostedBuild`)
 *      started with `VITE_ISAAC_LOCAL_IMPORTS=1`. A hosted image is built without it, so a hosted
 *      bundle never even asks the server — no request, no nav item, nothing to explain.
 *   2. THIS SERVER. The API registers the routes only when it was started with
 *      `ISAAC_LOCAL_BUNDLES_DIR`; otherwise `GET /api/local-bundles` is the ordinary 404 and the
 *      item stays absent. `useLocalImportsAvailable` asks once per session.
 *
 * Nothing here computes a question, a verdict or an eligibility: every one of them is the
 * server's, which is the command line's (`isaac bundle questions` / `decide`).
 */

import { useEffect, useState } from 'react';
import { api, isHostedBuild } from './api';

// --- the wire -----------------------------------------------------------------------------

export interface LocalBeamlineReading {
  value: unknown;
  basis: string | null;
}

export interface LocalBundleCheck {
  status: 'VALID' | 'STALE' | 'INVALID';
  errors: string[];
  error_count: number;
  stale_values: number;
  statement: string;
  /** Values this read held for review IN MEMORY (an older build's beamtime-wide notes values), as `bundle check` says. */
  held_in_memory?: number;
  held_statement?: string;
}

export interface LocalBundleHeader {
  name: string;
  source_label?: string | null;
  source_kind?: string | null;
  format_version?: string | null;
  bundle_id?: string | null;
  beamline?: LocalBeamlineReading[];
  bundle_version: string | null;
  modified_utc?: string | null;
}

export interface LocalBundleSummary extends LocalBundleHeader {
  check: LocalBundleCheck;
  counts?: Record<string, number | null>;
  record_groups?: number;
  scientist_decisions?: number;
  readiness?: { stage?: string | null; eligible_value_count?: number | null; blocking?: Record<string, number> | null };
}

export interface ApiLocalBundleList {
  local_only: true;
  directory_name: string;
  bundles: LocalBundleSummary[];
  not_bundles: number;
  statement: string;
}

export interface LocalValidationReport {
  group_id: string;
  verdict: string | null;
  /** What `export` does with it: `held_by_record_completeness` when the local gate holds a record validation passes. */
  export_verdict?: string | null;
  record_completeness?: { gate: string | null; ready: boolean; held_by: string[] };
  missing_required: string[];
  written_utc: string;
  older_than_bundle: boolean;
}

/** `questions.question_counts`: the tier-3 counts are split so none is counted twice. */
export interface LocalQuestionCounts {
  total: number;
  blocking: number;
  conflicts_affecting_a_record: number;
  optional: number;
  /** Disagreements about something no record field holds: settling one changes no record. */
  conflicts_without_a_record_field?: number;
  /** Disagreements every run of which already holds the scientist's decision for the field: not asked again. */
  conflicts_covered_by_decisions?: number;
  /** Questions whose every target is in a run no live record group holds: no record is built from them. */
  outside_live_groups?: number;
  /** Listed for information only: no answer can reach a record from them yet. Counted apart from the rest. */
  informational?: number;
  /** Questions whose every target was deferred ("I don't know"): still asked, and still counted above. */
  deferred?: number;
  /** Targets answered with a value the record cannot take, asked again. */
  asked_again?: number;
  /** The scope these counts are for (`bundle questions --scope`). */
  scope?: string;
}

/** A question that names one needed answer for the nearest group (`minimum_for_one_group.questions[]`). */
export interface LocalMinimumQuestion {
  question_id: string;
  fields: string[];
  only: string | null;
  deferred?: boolean;
  required_because?: Record<string, string>;
}

/** A question worth answering for the nearest group, never blocking (`minimum_for_one_group.recommended[]`). */
export interface LocalMinimumRecommendation {
  question_id: string | null;
  fields: string[];
  only: string | null;
  blocking: false;
  why: string;
  /** `why` as the page says it: the same sentences, less the command-line instruction. */
  why_page?: string | null;
}

export interface LocalProgress {
  check: LocalBundleCheck;
  runs: number | null;
  run_candidates: number | null;
  record_groups: { total: number; by_status: Record<string, number> };
  processing_results: { total: number; by_state: Record<string, number> };
  scientist_decisions: number;
  values: Record<string, number | null>;
  readiness: { stage?: string | null; eligible_value_count?: number | null; blocking?: Record<string, number> | null; official_record_ready: false };
  missing_share: null;
  missing_share_statement: string;
  questions: (Partial<LocalQuestionCounts> & { unavailable?: string }) | null;
  /** `group_id` is null when every live group has nothing left here (`statement` says so). */
  minimum_for_one_group: {
    group_id: string | null;
    blocking_questions: number;
    plus_decisions: string[];
    /** The open questions that fill the fields the record composer lists as missing (one per field). */
    questions?: LocalMinimumQuestion[];
    /** Fields the composer requires that no open question asks, with why and the command that settles it. */
    unasked_required?: { path: string; answerable: boolean; reason: string; command: string; targets?: number }[];
    /** Every field the record composer lists as missing for the group now (answers and processing alike). */
    missing_required_now?: string[];
    /** Not blocking and not counted: worth answering, with the warning that explains it (`warnings`). */
    recommended?: LocalMinimumRecommendation[];
    warnings?: string[];
    warnings_total?: number;
    /** The group's processing QC verdict is fail: said, never hidden. */
    processing_qc?: string;
    blocked?: string;
    groups_with_nothing_left?: number;
    groups_without_an_applicable_processing_protocol?: number;
    statement?: string;
    /** BEAMTIME CONTEXT for the group's own decisions (`question_context`): confirming it (its runs' conditions side
     *  by side) and approving its processing result (the plot, the scan proposals, the quick-merge comparison). */
    decision_context?: { confirm_the_group?: LocalContextItem[]; approve_its_processing_result?: LocalContextItem[] };
  } | null;
  blocks_export: string[];
  /** Live groups that can never export as they stand, counted by `cannot_export_reason` (`bundle list <dir> groups`);
   *  they count toward nothing in `blocks_export`. Absent from an older server. */
  cannot_export?: { total: number; live_groups: number; by_reason: Record<string, number>; statement: string | null };
  /** The scientist's own Athena merges that match no record group (`bundle list <dir> athena-merges`), read-only. */
  athena_merges?: LocalAthenaMerges | null;
  last_validation: { reports: LocalValidationReport[]; statement: string };
  /** `{group_id: name}` for the groups this reply mentions: each group's first member file. Absent from an older
   *  server, where a group is named by its first run instead. */
  group_names?: Record<string, string>;
}

/** One of the scientist's Athena merges that matches no record group: a near group is a hint, never a match. */
export interface LocalAthenaMerge {
  athena_label: string;
  projects: string[];
  athena_group?: string | null;
  near_groups: { group_id: string; group_name?: string | null; differs_in?: unknown }[];
  groups_in_project: string[];
  groups_in_project_more?: number;
  not_this_group?: string[];
}

export interface LocalAthenaMerges {
  total: number;
  items: LocalAthenaMerge[];
  statement: string;
}

export interface ApiLocalBundleProgress {
  bundle: LocalBundleHeader;
  progress: LocalProgress;
}

export type LocalSuggestionWho = 'parser' | 'stored_rule' | 'ai_reading' | 'file_reading' | 'hint';

export interface LocalSuggestion {
  who: LocalSuggestionWho;
  who_label: string;
  hint_kind: string;
  value: unknown;
  relative_path: string | null;
  locator: string | null;
  quote: string | null;
  model_id: string | null;
  field: string | null;
  note: string | null;
  acceptable: boolean;
  confirmed: false;
  candidate_id?: string;
  targets?: number;
  run_names?: string[];
}

/** What ONE scope's (group's) own files, or the AI readings made for it, suggest. Never confirmed. */
export interface LocalOwnSuggestion {
  value: unknown;
  who: LocalSuggestionWho;
  who_label: string;
  model_id: string | null;
  relative_path: string | null;
  locator: string | null;
  quote: string | null;
  confirmed: false;
  targets: number;
  /** True only when the cited file is one of this scope's own runs' files; false for a file of another run (or a shared document); null when not recorded. */
  from_own_files: boolean | null;
  provenance_label: string;
}

export interface LocalScope {
  scope: string;
  kind: 'experiment' | 'group' | 'run';
  label: string;
  target_count: number;
  run_names: string[];
  run_count?: number;
  group_id?: string;
  run_id?: string;
  group_status?: string;
  own_suggestions?: LocalOwnSuggestion[];
  own_suggestions_total?: number;
  /** Targets are per RUN: the runs' own suggestions differ within this group. */
  mixed?: boolean;
  /** Every run with a suggestion suggests exactly this one value. */
  has_unanimous_value?: boolean;
  unanimous_value?: unknown;
  /** …and every such suggestion cites one of the group's own runs' files. */
  unanimous_from_own_files?: boolean;
  per_target?: { target_id: string; run_id: string | null; run_name: string | null; own_suggestions: LocalOwnSuggestion[] }[];
}

export interface LocalValueRule {
  allowed: unknown[] | null;
  numeric: boolean;
  integer: boolean;
  in_schema: boolean;
  unit: string | null;
  target_count?: number;
}

export type LocalAnswerKind =
  | 'field_value'
  | 'optional_values'
  | 'confirm_value'
  | 'conflict'
  | 'counter_positions'
  | 'clock_zone'
  | 'absorber'
  | 'start_times'
  | 'informational'
  | 'other';

export interface LocalQuestionDisplay {
  folder: string;
  beamtime: string | null;
  beamline: LocalBeamlineReading[];
  answer_kind: LocalAnswerKind;
  settles_many: boolean;
  scopes: LocalScope[];
  record_run_names: string[];
  targets_described: number;
  targets_total: number;
  /** The groups' own suggestions name more than one value: the screen asks for an explicit scope. */
  suggestions_differ: boolean;
  suggestions: LocalSuggestion[];
  suggestions_total: number;
  distinct_extracted_values: { value: unknown; targets: number }[];
  field_suggestions: Record<string, LocalSuggestion[]>;
  value_rule: LocalValueRule | null;
  fields: Record<string, LocalValueRule>;
  suggested_absorber: { element: string; edge: string; basis: string } | null;
  suggestion_statement: string;
  /** The beamtime question that fills this field for every record (`covered_by`), by id and its own words; the id
   *  is null when it is no question ("an answered beamtime value"). */
  covered_by?: { question_id: string | null; text: string };
  /** A confirm question: how many of its targets carry no value, counted by the page's server for every confirm
   *  question (a start time asked again after a clock-zone change has no `targets_without_a_value` of its own). */
  targets_without_a_value?: number;
  /** A disagreement question's own conflict: its kind, subject and readings, as the bundle states them. */
  conflict?: { conflict_id: string; kind: string | null; subject: string | null; readings: string[] };
  /** The question and its reason as the page says them: the command line's sentences, less its own instructions. */
  text?: string | null;
  why?: string | null;
  /** The answer memory (on by default, on this computer only): what a scientist confirmed on an EARLIER beamtime for the same sample, beamline or group
   *  (`answer_memory`). A hint, never an answer: "Use this" fills the answer box and never submits. */
  earlier_answers?: LocalEarlierAnswer[];
  earlier_answers_statement?: string | null;
}

/** One earlier beamtime's answer to this question's field, for the same scope. Never confirmed for this beamtime. */
export interface LocalEarlierAnswer {
  field: string;
  value: unknown;
  /** "Earlier answer: pellet — Angel, 17 Nov 2026, beamtime … (same sample ZZ3)" */
  said: string;
  entry_id: string;
  by: string | null;
  date: string | null;
  beamtime: string | null;
  matched_on: string | null;
  /** Earlier answers for this field differ: every one is shown and none is preferred. */
  disagrees: boolean;
}

/** "I don't know" (`defer`): who said it and when; the question is still asked and still counted. */
export interface LocalDeferral {
  by: string | null;
  decided_utc: string | null;
  decision_id?: string | null;
  targets?: number;
}

/** One answer the record cannot take (`asked_again[]`): what was answered, for which target, and why not. */
export interface LocalAskedAgain {
  answered: unknown;
  target?: { kind?: string; id?: string };
  reason?: string | null;
  field?: string;
  decision_id?: string | null;
}

export interface LocalQuestion {
  question_id: string;
  tier: number;
  blocking: boolean;
  why: string;
  kind: string;
  scope: string;
  partition?: string | null;
  target_field_path: string | null;
  text: string;
  applies_to: { groups: number; runs: number; targets: number };
  targets: { kind: string; id: string }[];
  per_scope_targets: Record<string, string[]>;
  allowed_values: unknown[] | null;
  allowed_decisions: string[];
  positions?: number[];
  fields?: Record<string, string[]>;
  answer_command: string;
  /** Every target's latest decision is `defer`. */
  deferred?: LocalDeferral;
  /** The beamtime question (or "an answered beamtime value") that makes this one not blocking. */
  covered_by?: string;
  /** The answers already given for this field differ (`questions.consolidate`, L2): answer per group. */
  answers_differ?: boolean;
  /** Targets whose answer the record cannot take, asked again under the same id, each with why. */
  asked_again?: LocalAskedAgain[];
  /** A confirm question none of whose targets carries a value: it asks for one. */
  no_value?: boolean;
  /** A confirm question: how many targets carry no value, and how many a value their field refuses. */
  targets_without_a_value?: number;
  targets_with_an_unfit_value?: number;
  /** No answer here can reach a record: shown, never answered. */
  informational?: boolean;
  /** Why a question is asked again, as a code (e.g. `clock_zone_changed_after_confirmation`). */
  reason?: string;
  /** A per-group start-time question the beamtime-wide one (`stated_utc_start_times`) answers at once; it stays
   *  answerable on its own. */
  answered_at_once_by?: string;
  /** `stated_utc_start_times`: the groups with an open start-time question it does not reach, and why. */
  not_reached?: { group_id: string; question_id: string; reason: string }[];
  /** `stated_utc_start_times`: the largest gap from a file's creation to its first scan, and the most left in. */
  largest_file_to_first_scan_s?: number;
  max_file_to_first_scan_s?: number;
  /** BEAMTIME CONTEXT (`question_context`): what the files, the readings and the processing hold for this question,
   *  shown under it so the person has what they need to answer. Evidence, never the answer: nothing is set by it. */
  context?: LocalContextItem[];
  display: LocalQuestionDisplay;
}

/** One item of a question's context, each with where it came from (`source`). */
export type LocalContextItem =
  | (LocalContextBase & { kind: 'quote'; origin: 'ai_reading' | 'parser' | 'document'; path: string | null; locator: string | null; quote: string; field?: string | null; strength?: string | null })
  | (LocalContextBase & { kind: 'values'; columns: string[]; rows: string[][]; rows_total: number; note?: string })
  | (LocalContextBase & { kind: 'plot'; path?: string; base?: 'bundle'; group_id: string; result_id?: string; alt?: string; qc_verdict?: string; not_shown?: string })
  | (LocalContextBase & { kind: 'image'; path: string; base: 'bundle' | 'notes' | 'source'; alt?: string; document?: string; text_before?: string; not_shown?: string })
  | (LocalContextBase & { kind: 'example_files'; names: string[]; total: number })
  | (LocalContextBase & { kind: 'table_row'; path: string | null; locator: string | null; cells: Record<string, string> });

export interface LocalContextBase {
  label: string;
  source: string;
}

/** One distinct latest answer an ANSWERED question's targets hold (`questions.answered_question`): the decision, its
 *  value (or element and edge, or counter positions), how many targets hold it, and who gave it when. */
export interface LocalCurrentAnswer {
  /** An optional-values question: the field this answer is for. */
  field?: string;
  decision: string;
  value: unknown;
  element?: string;
  edge?: string;
  positions?: number[];
  targets: number;
  by: string | null;
  decided_utc: string | null;
  decision_id: string | null;
}

/** A question every target of which has an answer — what `isaac bundle show question` shows as `status: answered`. */
export interface LocalAnsweredQuestion extends LocalQuestion {
  status: 'answered';
  answered_targets: number;
  current_answers: LocalCurrentAnswer[];
  statement: string;
}

export interface ApiLocalAnsweredQuestions {
  bundle: LocalBundleHeader;
  total: number;
  offset: number;
  limit: number;
  returned: number;
  omitted_before: number;
  omitted_after: number;
  questions: LocalAnsweredQuestion[];
  /** The exposures `isaac bundle show question` records for the questions shown, recorded by this read. */
  exposures_recorded: number;
  identity: 'local_unverified';
  statement: string;
}

export interface LocalMergeCandidate {
  merge_candidate_id: string;
  group_ids: string[];
  groups: { group_id: string; run_names: string[]; status?: string }[];
  question: string | null;
  reasons: string[];
}

export interface LocalAthenaSelection {
  processing_id: string;
  group_id: string | null;
  run_names: string[];
  versions: { version_id: string; project_file?: string | null; athena_group?: string | null }[];
}

export interface ApiLocalQuestions {
  bundle: LocalBundleHeader;
  /** The scope's counts when a scope was asked for (`bundle questions --scope`), else the whole bundle's. */
  counts: LocalQuestionCounts;
  counts_whole_bundle?: LocalQuestionCounts;
  blocking_basis: { schema: string; source: string; commit: string | null };
  total: number;
  offset: number;
  limit: number;
  returned: number;
  omitted_before: number;
  omitted_after: number;
  minimum_for_one_group: LocalProgress['minimum_for_one_group'];
  questions: LocalQuestion[];
  /** `{group_id: name}` for the groups this page mentions (see `LocalProgress.group_names`). */
  group_names?: Record<string, string>;
  capture: { merge_candidates: LocalMergeCandidate[]; athena_selections: LocalAthenaSelection[] };
  exposures_recorded: number;
  identity: 'local_unverified';
  statement: string;
}

export interface LocalAnswerInput {
  decision: string;
  value?: string;
  by: string;
  only?: string;
  only_scopes?: string[];
  field?: string;
  element?: string;
  edge?: string;
  positions?: number[];
  note?: string;
  expected_version: string;
  dry_run?: boolean;
  /** The earlier answer ("Use this") the person confirms, sent only while the box still holds exactly its value. */
  from_earlier_answer?: string;
}

export interface LocalPreviewScope {
  scope: string;
  label: string;
  run_names: string[];
  run_count: number;
  target_ids: string[];
  own_suggestions: LocalOwnSuggestion[];
  compared: boolean;
  differs: boolean;
  /** The runs (targets) whose OWN suggestions exclude the value being written. */
  differing_targets: { target_id: string; run_id: string | null; run_name: string | null; own_suggestions: LocalOwnSuggestion[] }[];
}

/** What a counter answer would do on the next regroup (`mutations.counter_answer_preview`). Nothing is regrouped. */
export interface LocalRegroupPreview {
  groups_joined: number;
  into: number;
  groups_split: number;
  merge_decisions_unblocked?: { decision_id: string; group_ids: string[] }[];
  statement: string;
}

export interface ApiLocalAnswerPreview {
  dry_run: true;
  by_scope: LocalPreviewScope[];
  scopes_total: number;
  scopes_whose_files_suggest_otherwise: number;
  question_id: string;
  would_record: string[];
  unchanged: string[];
  target_ids: string[];
  value: unknown;
  bundle_version: string;
  /** What `isaac bundle decide --dry-run` says the write would do ("Would record: …"). */
  would_say?: string | null;
  regroup_preview?: LocalRegroupPreview;
  /** Per-group absorber answers a whole-question re-answer leaves as they are. */
  kept_per_group_answers?: { group_id: string; element: string; edge: string }[];
  statement: string;
}

export interface ApiLocalAnswerRecorded {
  dry_run: false;
  question_id: string;
  result: {
    recorded: string[];
    unchanged: string[];
    batch_id: string | null;
    statement?: string;
    regroup_preview?: LocalRegroupPreview;
    kept_per_group_answers?: { group_id: string; element: string; edge: string }[];
  };
  value: unknown;
  bundle_version: string;
  identity: 'local_unverified';
  statement: string;
}

export interface LocalDecisionInput {
  target: string;
  decision: 'keep_apart' | 'merge' | 'select_athena_version';
  value?: string;
  merge_with?: string[];
  by: string;
  expected_version: string;
}

export interface ApiLocalDecisionRecorded {
  result: { recorded: string[]; unchanged: string[]; statement?: string };
  bundle_version: string;
  identity: 'local_unverified';
  statement: string;
}

// --- the gates ------------------------------------------------------------------------------

/** True only in a LOCAL build started with `VITE_ISAAC_LOCAL_IMPORTS=1`. Read at call time. */
export function localImportsBuildEnabled(): boolean {
  if (isHostedBuild) return false;
  return (import.meta.env.VITE_ISAAC_LOCAL_IMPORTS as string | undefined) === '1';
}

let availability: Promise<boolean> | null = null;
let available = false;

/**
 * Does THIS server serve local bundles? Never throws.
 *
 * Only a YES is remembered for the session. A failed check — the API not up yet when the page
 * first loaded, a refusal, a 404 from a server started without the folder — is forgotten, so the
 * next check asks again; while one check is in flight every caller shares it.
 */
export function localImportsAvailableOnce(): Promise<boolean> {
  if (!localImportsBuildEnabled()) return Promise.resolve(false);
  if (available) return Promise.resolve(true);
  if (!availability) {
    availability = api.listLocalBundles().then(
      () => {
        available = true;
        return true;
      },
      () => {
        availability = null;
        return false;
      },
    );
  }
  return availability;
}

/** Test seam: forget the cached answer. */
export function __resetLocalImportsAvailability(): void {
  availability = null;
  available = false;
}

/** When a "no" is asked again, in ms after the first check (then on focus / coming back online only). */
export const AVAILABILITY_RETRY_MS = [3_000, 10_000, 30_000] as const;

/**
 * `true` once the server has said it serves local bundles; `false` before, and in every hosted
 * build. A "no" is checked again a few times with backoff, and whenever the window regains focus
 * or comes back online, so the nav item appears once the API is up.
 */
export function useLocalImportsAvailable(): boolean {
  const [yes, setYes] = useState(available);
  useEffect(() => {
    if (!localImportsBuildEnabled()) return undefined;
    let alive = true;
    let attempt = 0;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const check = () => {
      if (timer !== undefined) clearTimeout(timer);
      timer = undefined;
      void localImportsAvailableOnce().then((ok) => {
        if (!alive) return;
        setYes(ok);
        if (!ok && attempt < AVAILABILITY_RETRY_MS.length) {
          timer = setTimeout(check, AVAILABILITY_RETRY_MS[attempt]);
          attempt += 1;
        }
      });
    };
    const again = () => {
      if (!available) check();
    };
    check();
    window.addEventListener('focus', again);
    window.addEventListener('online', again);
    return () => {
      alive = false;
      if (timer !== undefined) clearTimeout(timer);
      window.removeEventListener('focus', again);
      window.removeEventListener('online', again);
    };
  }, []);
  return yes;
}

// --- the server's limits, and its reasons ---------------------------------------------------

/**
 * The request limits `apps/api/isaac_api/local_bundles.py` enforces (`LocalAnswerRequest` /
 * `LocalDecisionRequest`), so the page refuses what the server would, before sending it.
 */
export const LOCAL_LIMITS = {
  /** `by: str = Field(max_length=200)` */
  nameMax: 200,
  /** `element: str | None = Field(default=None, max_length=3)` */
  elementMax: 3,
  /** `note: str | None = Field(default=None, max_length=2_000)` */
  noteMax: 2_000,
  /** `value: str | None = Field(default=None, max_length=20_000)` (an answer's value) */
  valueMax: 20_000,
} as const;

/**
 * `text` cut to at most `max` UTF-16 units (so at most `max` characters as the server counts them),
 * ending in "…" when cut, never splitting a surrogate pair.
 */
/** A context table cut to its first rows says how many there are. */
export function contextRowsText(shown: number, total: number): string | null {
  return total > shown ? `Showing ${shown} of ${total}.` : null;
}

/** The image types the page shows inline: PNG and JPEG only. Never an SVG, which can carry script. */
export const SHOWN_IMAGE_TYPES: readonly string[] = ['image/png', 'image/jpeg'];

/** The context images the page can show inline: a PNG or JPEG plot in the bundle or image in its notes folder. An
 *  item the API says is `not_shown` (an SVG, a result with no plot) and an image of the beamtime folder itself are
 *  never fetched. */
export function servedContextFile(item: LocalContextItem): { path: string; base: 'bundle' | 'notes' } | null {
  if (item.kind !== 'plot' && item.kind !== 'image') return null;
  if (item.not_shown || !item.path || !/\.(png|jpe?g)$/i.test(item.path)) return null;
  return item.base === 'bundle' || item.base === 'notes' ? { path: item.path, base: item.base } : null;
}

export function clampText(text: string, max: number): string {
  if (text.length <= max) return text;
  let end = max - 1;
  const code = text.charCodeAt(end - 1);
  if (code >= 0xd800 && code <= 0xdbff) end -= 1;
  return `${text.slice(0, end)}…`;
}

const FIELD_NAME: Record<string, string> = {
  by: 'Your name',
  value: 'The answer',
  note: 'The note',
  element: 'Element',
  edge: 'Edge',
  only: 'The group',
  only_scopes: 'The groups',
  field: 'The field',
  positions: 'The positions',
  expected_version: 'The bundle version',
};

/**
 * The server's own reason for a refusal, or `undefined`. Reads every shape this API answers with:
 * `{message}` (the routes' own refusals), `{detail: "…"}`, `{detail: {error, message}}` (the
 * 403/421 guards, raised as `HTTPException`) and FastAPI's 422 `{detail: [{loc, msg}]}`, each
 * item named by the field it is about. An HTML page (`htmlIntercept`) has no reason of ISAAC's.
 */
export function localReasonOf(err: unknown): string | undefined {
  if (typeof err !== 'object' || err === null) return undefined;
  if ((err as { htmlIntercept?: unknown }).htmlIntercept === true) return undefined;
  const body = (err as { body?: unknown }).body;
  if (typeof body !== 'object' || body === null) return undefined;
  const text = (v: unknown) => (typeof v === 'string' && v.trim() !== '' ? v : undefined);
  const b = body as { message?: unknown; detail?: unknown };
  const own = text(b.message);
  if (own) return own;
  const detail = b.detail;
  if (text(detail)) return text(detail);
  if (Array.isArray(detail)) {
    const parts = detail
      .map((d) => {
        if (typeof d !== 'object' || d === null) return undefined;
        const msg = text((d as { msg?: unknown }).msg);
        if (!msg) return undefined;
        const loc = (d as { loc?: unknown }).loc;
        const path = Array.isArray(loc) ? loc.filter((p) => p !== 'body').map(String) : [];
        const name = path.length ? (FIELD_NAME[path[0]] ?? path.join('.')) : '';
        return name ? `${name}: ${msg}` : msg;
      })
      .filter((m): m is string => m !== undefined);
    return parts.length ? parts.join('; ') : undefined;
  }
  if (typeof detail === 'object' && detail !== null) return text((detail as { message?: unknown }).message);
  return undefined;
}

/** The server's refusal CODE (`error`), wherever the body carries it, or `undefined`. */
export function localReasonCodeOf(err: unknown): string | undefined {
  if (typeof err !== 'object' || err === null) return undefined;
  const body = (err as { body?: unknown }).body as { error?: unknown; detail?: unknown } | undefined;
  if (body && typeof body === 'object') {
    if (typeof body.error === 'string') return body.error;
    const d = body.detail as { error?: unknown } | undefined;
    if (d && typeof d === 'object' && typeof d.error === 'string') return d.error;
  }
  const reason = (err as { reason?: unknown }).reason;
  return typeof reason === 'string' ? reason : undefined;
}

/** A bundle check status in plain words; the raw code stays available beside it. */
export const CHECK_STATUS_LABEL: Record<LocalBundleCheck['status'], string> = {
  VALID: 'Checks out',
  STALE: 'Made by an older ISAAC — refresh it',
  INVALID: 'Has errors',
};

// --- remembering the name typed ---------------------------------------------------------------

const NAME_KEY = 'isaac.localImports.by';

/** The name typed last time on this computer, or ''. Never throws. */
export function rememberedName(): string {
  try {
    return (window.localStorage.getItem(NAME_KEY) ?? '').slice(0, LOCAL_LIMITS.nameMax);
  } catch {
    return '';
  }
}

/** Remember (or, for '', forget) the name. Never throws: a blocked storage just does not remember. */
export function rememberName(name: string): void {
  try {
    if (name.trim()) window.localStorage.setItem(NAME_KEY, name);
    else window.localStorage.removeItem(NAME_KEY);
  } catch {
    // storage blocked or full: the name is still used for this page
  }
}

/** The command that proposes the groups again — a step the command line does, not this page. */
export function regroupCommand(bundleName: string): string {
  return `isaac bundle group "<folder of bundles>/${bundleName}" --regroup`;
}

// --- copy ------------------------------------------------------------------------------------

export const LOCAL_IMPORTS_COPY = {
  lead: 'Answer what only you know about each imported beamtime. Every answer is saved into its bundle with your name.',
  notInThisBuild: 'Local Imports opens when ISAAC is started on your computer with a folder of import bundles.',
  notOnThisServer: 'No folder of import bundles is open.',
  howToStart: 'Start ISAAC for a folder of bundles:',
  startCommand:
    'ISAAC_LOCAL_BUNDLES_DIR=<folder of bundles> .venv/bin/uvicorn isaac_api.app:app --app-dir apps/api --host 127.0.0.1 --port 8000',
  overviewTitle: 'Import Progress',
  noBundles: 'No bundle folders were found in this folder. `isaac import <beamtime folder> --out <folder>/<name>` makes one.',
  openQuestions: 'Answer Questions',
  backToAll: 'All local imports',
  questionsTitle: 'Questions',
  yourName: 'Your name',
  yourNameHint: 'Saved with every answer.',
  nameNeeded: 'Type your name before answering: every answer records who gave it.',
  backToQuestion: 'Back to the question',
  jumpLabel: 'Jump to',
  settlesManyTitle: 'Answer Once for the Whole Beamtime',
  settlesManyLead: 'One answer here settles many records. Each is previewed group by group before it is written.',
  suggestedNotConfirmed: 'Suggested — not confirmed',
  contextHeading: 'What the beamtime holds for this',
  contextConfirmGroup: 'Before you confirm this group',
  contextApproveCurve: 'Before you approve its curve',
  contextNote: 'From the files, my readings of them and the processing, to help you answer. None of it is the answer, and nothing here is recorded.',
  contextImageLoading: 'Loading the image…',
  contextImageFailed: 'The image could not be shown here.',
  contextImageInFolder: 'In the beamtime folder:',
  contextNotShown: 'Not shown:',
  earlierHeading: 'From an earlier beamtime',
  earlierUse: 'Use this',
  earlierFilled: 'Filled in the answer box. Nothing is recorded until you answer.',
  earlierNote: 'Remembered on this computer from an answer given before. It is not confirmed for this beamtime: check it applies, then answer.',
  noSuggestion: 'No suggestion. No file in this import states it.',
  otherReadings: 'Other readings and hints',
  allowedAnswers: 'Allowed answers',
  acceptSuggestion: 'Accept suggestion',
  sameForAll: 'Same for all of these groups',
  thisGroupOnly: 'This group only',
  previewTitle: 'This will write one answer to each of these',
  noReadingChip: 'No Reading',
  previewNoReading: 'no reading in its files — this answer will be recorded for it too',
  previewHasReading: 'its files suggest',
  previewCancelled: 'Nothing was written.',
  previewIds: 'Technical ids (for the command line)',
  chooseGroup: 'Choose which group this answer is for.',
  informational: 'For your information: no answer to this can go into a record yet.',
  groupGone: 'The group chosen before is no longer asked about here (it may have been answered). Choose a group.',
  goneElsewhere: 'This question was already answered (perhaps in another window or on the command line). Nothing was written; the questions are being read again.',
  answeredHere: 'Answered:',
  previewWrite: 'Write these answers',
  previewCancel: 'Cancel',
  preview: 'Preview',
  answer: 'Answer',
  refreshed: 'Refreshed from the bundle.',
  staleWrite:
    'The bundle changed since this page read it. Nothing was written, and what you typed is kept: check the question against what is read now, and answer again.',
  refreshing: 'Reading the questions again…',
  refreshFailed:
    'The questions could not be read again, so what you see may not include it. Reload the page to read them.',
  chooseScope:
    'Choose whether this answer is for every group or for one group: the groups’ own files suggest different values.',
  chooseScopeUnrecorded:
    'Choose whether this answer is for every group or for one group: the files of these groups name no sample, so they may be different samples.',
  chooseScopeAnswersDiffer:
    'Choose whether this answer is for every group or for one group: answers already given for this field in other groups differ.',
  suggestionsDiffer:
    'The groups’ own files suggest different values. Nothing is chosen for you: answer group by group below, or choose one answer for every group.',
  perGroupTitle: 'Group by Group',
  groupOwnSuggestion: 'This group’s own suggestion — not confirmed',
  groupOtherSuggestion: 'A reading for this group’s runs — not confirmed',
  mixedTitle: 'Runs Within the Group Disagree',
  mixedNote:
    'The runs of each of these groups suggest different values, so no answer is offered for the whole group: answer it yourself.',
  nothingSuggestedRows: 'Groups whose files suggest nothing',
  groupNoSuggestion: 'Nothing in this group’s files suggests a value.',
  answerThisGroup: 'Answer this group',
  filesSuggestOtherwise: 'Its files suggest otherwise',
  captureTitle: 'Grouping and Processing Decisions',
  mergeTitle: 'Merge or Keep Apart',
  athenaTitle: 'Athena Version of Record',
  keepApart: 'Keep apart',
  mergeThem: 'Merge these groups',
  mergeAfter:
    'A merge takes effect only once the groups are proposed again. That step is done in the command line, not on this page: run this command, then reload this page.',
  counterAfter: 'After you answer, group the files again on the command line, then reload this page:',
  counterMeans: 'If it is, files whose names differ only in that number are put in one group, as repeats.',
  counterYes: 'Yes, it counts repeats',
  counterNo: 'No, it doesn’t',
  counterWhich: 'Which of these numbers count repeats?',
  counterChecked: 'The checked numbers count repeats',
  counterNone: 'None of them does',
  copyCommand: 'Copy command',
  copied: 'Copied.',
  copyRefused: 'Your browser did not allow copying. Select the command and copy it.',
  selectAthena: 'Use this version',
  athenaQuestion: 'Which Athena version is the final result for',
  nearestRecord: 'Closest to done',
  unaskedRequiredOne: 'required field no question asks yet',
  unaskedRequiredMany: 'required fields no question asks yet',
  conflictsWithoutField: 'disagreement(s) about something no record field holds (settling one changes no record)',
  conflictsCovered: 'disagreement(s) already settled by a scientist’s decision for those runs (not asked again)',
  outsideLiveGroups: 'question(s) about runs no record group holds (no record is built from them)',
  informationalCount: 'listed for information only (no answer can reach a record from them yet)',
  deferredCount: 'deferred (“I don’t know”); they are still counted above',
  notCountedAbove: 'Neither blocking nor counted as optional',
  nearestQuestions: 'The answers it needs',
  nearestRecommended: 'Recommended for it (not blocking, not counted)',
  nearestWarnings: 'Warnings',
  nearestMissingNow: 'Missing from its record now',
  notOnThisPage: 'not on this page of questions',
  deferredChip: 'Not Known Yet',
  defer: 'I don’t know',
  deferHint: 'I don’t know yet; it stays open.',
  reject: 'Reject',
  rejectHint: 'Nothing goes in this field.',
  coveredBy: 'Filled for every record by',
  wouldSay: 'What the command line says this would record',
  regroupPreview: 'On the next regroup',
  keptPerGroup: 'Left as they are',
  showAnswered: 'Show answered questions',
  hideAnswered: 'Hide answered questions',
  answeredTitle: 'Answered Questions',
  answeredLead:
    'Every value these questions ask has an answer. A later answer replaces it, with the same checks as the command line’s `isaac bundle decide --question`; giving the same answer again records nothing new. A change is previewed before it is written.',
  readingAnswered: 'Reading the answered questions…',
  noAnswered: 'No answered questions match.',
  answeredChip: 'Answered',
  currentAnswers: 'Current answer',
  changeAnswer: 'Change answer',
  keepAnswer: 'Keep this answer',
  previewNothing: 'Nothing new would be written: every value already holds this answer',
  failedToRead: 'The server refused to read this.',
  notIsaac: 'Something other than this ISAAC server answered (a web page, not data). Check that the server on this computer is running, then try again.',
  retry: 'Retry',
  chipBlocks: 'Blocks Export',
  chipOptional: 'Optional',
  chipAffectsRecord: 'Affects a Record',
  lastValidation: 'Last validation',
  blocksExport: 'What still blocks export',
  startTimesUse: 'Use Each File’s Creation Time',
  startTimesExamples: 'For example',
  startTimesNotReached: 'Not covered here — answer these groups on their own',
  startTimesEachGroup: 'Answer group by group instead',
  questionDetails: 'Full wording',
  details: 'Details',
  recordField: 'Record field',
  countsDetails: 'More about these counts',
  checkedAgainst: 'Checked against the ISAAC record rules.',
  mergeAsk: 'Should these groups be one record? Merge them, or keep them apart.',
  runsListed: 'Runs',
  optionalTitle: 'Optional and for information',
  optionalLead: 'None of these blocks export.',
  cannotExport: 'Cannot become records as they stand',
  athenaMergesTitle: 'Your Athena merges that match no group',
  validationAllPass: 'Every report passes.',
} as const;

export const KIND_LABEL: Record<string, string> = {
  missing_value: 'Not Stated in Any File',
  resolve_conflict: 'Where the Files Disagree',
  confirm_value: 'Extracted Values to Confirm',
  confirm_absorber: 'Absorbing Element and Edge',
  naming_counter_positions: 'Run Counters in File Names',
  clock_time_zone: 'Instrument Clock Time Zone',
  optional_values: 'Optional Values',
  stated_utc_start_times: 'Start Times',
};

/** The order kinds are shown in, after the "answer once" section. */
export const KIND_ORDER = [
  'missing_value',
  'resolve_conflict',
  'confirm_value',
  'confirm_absorber',
  'naming_counter_positions',
  'clock_time_zone',
  'optional_values',
] as const;

export const WHO_LABEL: Record<LocalSuggestionWho, string> = {
  parser: 'ISAAC’s parser',
  stored_rule: 'A stored rule',
  ai_reading: 'An AI reading of the files',
  file_reading: 'The files',
  hint: 'A hint',
};

/**
 * The per-group table's buckets and its bulk actions. Targets are per RUN, so a group is counted under
 * a value only when every run with a suggestion suggests exactly that value (`has_unanimous_value`);
 * a group whose runs disagree goes to `mixed`. `ownFiles` lists, per value, ONLY the unanimous groups
 * whose every suggestion cites one of their own runs' files — a reading quoted from another run's file
 * never puts a group in a bulk action.
 */
export function groupBySuggestion(scopes: LocalScope[]): {
  withSuggestion: LocalScope[];
  mixed: LocalScope[];
  without: LocalScope[];
  counts: { value: unknown; key: string; groups: number }[];
  ownFiles: Record<string, string[]>;
} {
  const counts = new Map<string, { value: unknown; key: string; groups: number }>();
  const ownFiles: Record<string, string[]> = {};
  const unanimous = scopes.filter((sc) => sc.has_unanimous_value && !sc.mixed);
  for (const sc of unanimous) {
    const key = JSON.stringify(sc.unanimous_value);
    const c = counts.get(key) ?? { value: sc.unanimous_value, key, groups: 0 };
    c.groups += 1;
    counts.set(key, c);
    if (sc.unanimous_from_own_files) (ownFiles[key] ??= []).push(sc.scope);
  }
  const ordered = [...counts.values()].sort((a, b) => b.groups - a.groups || a.key.localeCompare(b.key));
  const rank = new Map(ordered.map((c, i) => [c.key, i]));
  const withSuggestion = [...unanimous].sort(
    (a, b) => (rank.get(JSON.stringify(a.unanimous_value)) ?? 0) - (rank.get(JSON.stringify(b.unanimous_value)) ?? 0),
  );
  const mixed = scopes.filter((sc) => sc.mixed);
  const without = scopes.filter((sc) => !sc.mixed && !sc.has_unanimous_value);
  return { withSuggestion, mixed, without, counts: ordered, ownFiles };
}

export const ABSORBER_EDGES = ['K', 'L1', 'L2', 'L3', 'M1', 'M2', 'M3', 'M4', 'M5'] as const;

// --- pure helpers ----------------------------------------------------------------------------

export interface QuestionSection {
  id: string;
  title: string;
  questions: LocalQuestion[];
}

/** Blocking first, then the server's own order (tier, scope, path, id). */
function blockingFirst(qs: LocalQuestion[]): LocalQuestion[] {
  return qs
    .map((q, i) => ({ q, i }))
    .sort((a, b) => Number(b.q.blocking) - Number(a.q.blocking) || a.i - b.i)
    .map(({ q }) => q);
}

/**
 * The screen's sections: the questions one answer settles for many records first, then one
 * section per question type in `KIND_ORDER`, each blocking-first. Every question lands in
 * exactly one section; a kind this screen does not know gets a section of its own at the end,
 * so nothing the server asked is dropped.
 */
export function sectionQuestions(questions: LocalQuestion[]): QuestionSection[] {
  const settles = blockingFirst(questions.filter((q) => q.display.settles_many));
  const rest = questions.filter((q) => !q.display.settles_many);
  const sections: QuestionSection[] = [];
  if (settles.length) {
    sections.push({ id: 'settles-many', title: LOCAL_IMPORTS_COPY.settlesManyTitle, questions: settles });
  }
  const kinds = [...KIND_ORDER, ...new Set(rest.map((q) => q.kind).filter((k) => !(KIND_ORDER as readonly string[]).includes(k)))];
  for (const kind of kinds) {
    const qs = blockingFirst(rest.filter((q) => q.kind === kind));
    if (qs.length) sections.push({ id: `kind-${kind}`, title: KIND_LABEL[kind] ?? kind, questions: qs });
  }
  return sections;
}

/**
 * The questions page in the order a person works through it: `main`, the sections that block export or change a
 * record (tiers 1 and 2), and `optional`, the rest (tier 3: optional values, disagreements no record field holds,
 * questions for information only), shown folded. A per-group start-time question that a beamtime question on this
 * page answers at once (`answered_at_once_by`) is not a section entry of its own: it is listed under that question
 * (`nested`), where it stays answerable. Every question lands exactly once.
 */
export function pageSections(questions: LocalQuestion[]): {
  main: QuestionSection[];
  optional: QuestionSection[];
  nested: Map<string, LocalQuestion[]>;
  order: string[];
} {
  const ids = new Set(questions.map((q) => q.question_id));
  const nested = new Map<string, LocalQuestion[]>();
  const listed: LocalQuestion[] = [];
  for (const q of questions) {
    const parent = q.answered_at_once_by;
    if (parent && parent !== q.question_id && ids.has(parent)) {
      nested.set(parent, [...(nested.get(parent) ?? []), q]);
    } else {
      listed.push(q);
    }
  }
  const main = sectionQuestions(listed.filter((q) => q.blocking || q.tier <= 2));
  const optional = sectionQuestions(listed.filter((q) => !(q.blocking || q.tier <= 2))).map((sec) => ({
    ...sec,
    id: `optional-${sec.id}`,
  }));
  const order = [...main, ...optional].flatMap((sec) =>
    sec.questions.flatMap((q) => [q.question_id, ...(nested.get(q.question_id) ?? []).map((n) => n.question_id)]),
  );
  return { main, optional, nested, order };
}

/** A value as text, for display only (never sent back). */
export function shownValue(value: unknown): string {
  if (value === null || value === undefined) return '—';
  if (typeof value === 'string') return value;
  return JSON.stringify(value);
}

/** The text sent as an answer for a suggestion's value (the server types it). */
export function answerText(value: unknown): string {
  return typeof value === 'string' ? value : JSON.stringify(value);
}

/** Every scope key a write with `only` may name: a group or run, never the whole beamtime. */
export function perGroupScopes(q: LocalQuestion): LocalScope[] {
  return q.display.scopes.filter((s) => s.kind !== 'experiment');
}

/** Map target ids to the scopes (with run names) the question lists them under. */
export function describeTargets(q: LocalQuestion, ids: string[]): { scope: LocalScope | null; ids: string[] }[] {
  const out: { scope: LocalScope | null; ids: string[] }[] = [];
  const wanted = new Set(ids);
  const placed = new Set<string>();
  for (const s of q.display.scopes) {
    const mine = (q.per_scope_targets[s.scope] ?? []).filter((id) => wanted.has(id));
    if (mine.length) {
      out.push({ scope: s, ids: mine });
      mine.forEach((id) => placed.add(id));
    }
  }
  const rest = ids.filter((id) => !placed.has(id));
  if (rest.length) out.push({ scope: null, ids: rest });
  return out;
}

/** The IANA zone names this browser knows, for the clock-zone suggestion list. Empty when unknown. */
export function ianaZones(): string[] {
  const intl = Intl as unknown as { supportedValuesOf?: (key: string) => string[] };
  try {
    return typeof intl.supportedValuesOf === 'function' ? intl.supportedValuesOf('timeZone') : [];
  } catch {
    return [];
  }
}

/** The one sentence the screen says about the nearest record group (`minimum_for_one_group`), led by the group's
 *  name: "Closest to done: <name>. 7 answers left." A decision already made is not in `plus_decisions`, so none is
 *  named twice, and a null group says that nothing is left here. The answers marked "I don't know" are said among
 *  them, and the required fields no question asks are NAMED, never counted as answers to give. */
export function nearestRecordText(m: NonNullable<LocalProgress['minimum_for_one_group']>, name: string): string {
  if (m.group_id === null) return m.statement ?? 'No group has anything left to answer here.';
  const unasked = m.unasked_required ?? [];
  const answers = m.questions ? m.questions.length : m.blocking_questions;
  const deferred = (m.questions ?? []).filter((q) => q.deferred).length;
  const parts: string[] = [];
  if (answers > 0 || unasked.length === 0) {
    parts.push(
      `${answers} ${answers === 1 ? 'answer' : 'answers'} left` +
        (deferred > 0 ? ` (${deferred} marked “${LOCAL_IMPORTS_COPY.defer}”)` : '') +
        '.',
    );
  }
  if (unasked.length > 0) {
    const words = unasked.length === 1 ? LOCAL_IMPORTS_COPY.unaskedRequiredOne : LOCAL_IMPORTS_COPY.unaskedRequiredMany;
    parts.push(`${unasked.length} ${words}: ${unasked.map((u) => fieldWords(u.path)).join(', ')}.`);
  }
  if (m.plus_decisions.length > 0) parts.push(`Also needed: ${m.plus_decisions.join('; ')}.`);
  if (m.blocked) parts.push(`${m.blocked}.`);
  return `${LOCAL_IMPORTS_COPY.nearestRecord}: ${name}. ${parts.join(' ')}`;
}

/** Last path segments that say nothing alone ("group", "name"): their parent is named with them. */
const VAGUE_FIELD = new Set(['name', 'group', 'organization', 'value', 'type', 'status', 'id']);

/** A record field path in plain words: its last segment ("sample.sample_form" → "sample form"), with its parent
 *  when the last segment alone says nothing ("attribution.produced_by.group" → "produced by group"). */
export function fieldWords(path: string): string {
  const segs = path.split('.').map((x) => x.replace(/\[\]$/, '').replace(/_/g, ' '));
  const last = segs[segs.length - 1] ?? path;
  return VAGUE_FIELD.has(last) && segs.length > 1 ? `${segs[segs.length - 2]} ${last}` : last;
}

/** The short line naming the open questions the blocking / optional split leaves out (the server's tier-3 split:
 *  `questions.question_counts`: informational, a conflict the runs' own decisions cover, a conflict no record field
 *  holds, outside every live group), so the numbers add up to the total, and the deferred ones, which overlap the others and are said as such; or null when
 *  all are zero or the server does not send them. */
export function notCountedText(c: LocalProgress['questions'] | LocalQuestionCounts | undefined): string | null {
  const fieldless = c?.conflicts_without_a_record_field ?? 0;
  const covered = c?.conflicts_covered_by_decisions ?? 0;
  const outside = c?.outside_live_groups ?? 0;
  const informational = c?.informational ?? 0;
  const deferred = c?.deferred ?? 0;
  const parts = [
    ...(covered > 0 ? [`${covered} ${LOCAL_IMPORTS_COPY.conflictsCovered}`] : []),
    ...(fieldless > 0 ? [`${fieldless} ${LOCAL_IMPORTS_COPY.conflictsWithoutField}`] : []),
    ...(outside > 0 ? [`${outside} ${LOCAL_IMPORTS_COPY.outsideLiveGroups}`] : []),
    ...(informational > 0 ? [`${informational} ${LOCAL_IMPORTS_COPY.informationalCount}`] : []),
  ];
  const said = [
    ...(parts.length > 0 ? [`${LOCAL_IMPORTS_COPY.notCountedAbove}: ${parts.join('; ')}.`] : []),
    ...(deferred > 0 ? [`Of the open questions, ${deferred} ${LOCAL_IMPORTS_COPY.deferredCount}.`] : []),
  ];
  return said.length > 0 ? said.join(' ') : null;
}

/** The open-question counts in one line, every tier named, so they add up to the total with `notCountedText`. */
export function countsText(c: Partial<LocalQuestionCounts>): string {
  const conflicts = c.conflicts_affecting_a_record ?? 0;
  return `${c.blocking ?? 0} blocking export, ${conflicts} ${conflicts === 1 ? 'conflict' : 'conflicts'} affecting a record, ${c.optional ?? 0} optional`;
}

/** "Marked “I don’t know” by {by}, {date}" for a deferred question (the date of the latest defer, as recorded in UTC). */
export function deferredText(d: LocalDeferral): string {
  const date = d.decided_utc ? d.decided_utc.slice(0, 10) : 'date not recorded';
  return `Marked “${LOCAL_IMPORTS_COPY.defer}” by ${d.by ?? 'a name not recorded'}, ${date}`;
}

/** One current answer in plain words: what was answered, by whom, when, and for how many targets —
 *  "ex_situ — by A. Scientist, 2099-01-01 00:00 UTC, for 3 values". */
export function currentAnswerText(a: LocalCurrentAnswer, kind: string): string {
  const what = (() => {
    switch (a.decision) {
      case 'confirm':
        return a.value === null || a.value === undefined
          ? 'Confirmed the extracted value'
          : `Confirmed the extracted value ${shownValue(a.value)}`;
      case 'reject':
        return 'Rejected: no value goes into the record';
      case 'set_absorber':
        return `Element ${a.element ?? '—'}, edge ${a.edge ?? '—'}`;
      case 'set_counter_positions':
        return `Positions ${(a.positions ?? []).join(', ')} are run counters`;
      case 'set_not_counter_positions':
        return 'None of these positions is a run counter';
      case 'set_clock_time_zone':
        return `The instrument clock was set to ${shownValue(a.value)}`;
      default:
        return shownValue(a.value);
    }
  })();
  const field = a.field ? `${a.field}: ` : '';
  const when = a.decided_utc ? `${a.decided_utc.slice(0, 16).replace('T', ' ')} UTC` : 'date not recorded';
  const unit = kind === 'confirm_absorber' ? 'group' : 'value';
  const many =
    kind === 'naming_counter_positions' || kind === 'clock_time_zone'
      ? 'for the whole beamtime'
      : `for ${a.targets} ${unit}${a.targets === 1 ? '' : 's'}`;
  return `${field}${what} — by ${a.by ?? 'a name not recorded'}, ${when}, ${many}`;
}

/** The scope a minimum's answer is given at, in words: "group <id>", "run <id>", or null for the question as asked. */
export function onlyWords(only: string | null): string | null {
  if (!only) return null;
  if (only.startsWith('group:')) return `group ${only.slice('group:'.length)}`;
  if (only.startsWith('run:')) return `run ${only.slice('run:'.length)}`;
  return only;
}

/** `why` split around a question id it names (`covered_by`), so the id can be shown as a link to that card. */
export function splitAtId(text: string, id: string | null | undefined): [string, string] | null {
  if (!id) return null;
  const at = text.indexOf(id);
  return at < 0 ? null : [text.slice(0, at), text.slice(at + id.length)];
}

/** The id a question's card carries, so a link can reach it. */
export function questionCardId(questionId: string): string {
  return `li-q-${questionId}`;
}
