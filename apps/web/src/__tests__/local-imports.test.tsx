import { describe, it, expect, afterEach, beforeEach, vi } from 'vitest';
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { render, screen, fireEvent, waitFor, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';

import { AppRoutes } from '../App';
import { LABELS } from '../lib/labels';
import { ROUTES } from '../lib/routes';
import { stubFetchRoutes, type RouteEntry } from '../test/apiFixtures';
import {
  CHECK_STATUS_LABEL,
  LOCAL_IMPORTS_COPY as COPY,
  __resetLocalImportsAvailability,
  pageSections,
  sectionQuestions,
  type ApiLocalBundleList,
  type ApiLocalBundleProgress,
  type ApiLocalAnsweredQuestions,
  type ApiLocalQuestions,
  type LocalAnsweredQuestion,
  type LocalQuestion,
  currentAnswerText,
  countsText,
  questionCardId,
} from '../lib/localImports';
import { cardTitle } from '../lib/plainQuestions';

/**
 * Local Imports — the local-only questions screen and progress overview. SYNTHETIC
 * fixtures only (names and values invented for these tests). Pinned by behaviour:
 *
 *   · absent from navigation in a hosted-like build (flag unset) and when the server does
 *     not serve local bundles, and in the first case no request is made at all;
 *   · every suggestion is labelled not confirmed; a hint cannot be accepted;
 *   · the answer control fits the question (a select for a closed list, a number with its
 *     unit, an IANA zone, element + edge, counter positions);
 *   · "same for all" previews exactly the targets the server says it would write, and only
 *     "Write these answers" writes, against the version the preview was read at;
 *   · after a write the questions are read again from the server; a 412 says nothing was
 *     written and reads them again.
 */

const VERSION = 'sha256:' + 'a'.repeat(64);
const VERSION_2 = 'sha256:' + 'b'.repeat(64);

const header = {
  name: 'synthetic-beamtime',
  source_label: 'SYN_2099_beamtime',
  source_kind: 'folder',
  format_version: '1.6.0',
  bundle_id: 'SYNTHETIC',
  beamline: [{ value: 'SYN-1', basis: 'candidate_extracted' }],
  bundle_version: VERSION,
  modified_utc: '2099-01-01T00:00:00Z',
};

function display(over: Partial<LocalQuestion['display']> = {}): LocalQuestion['display'] {
  return {
    folder: 'synthetic-beamtime',
    beamtime: 'SYN_2099_beamtime',
    beamline: header.beamline,
    answer_kind: 'field_value',
    settles_many: false,
    scopes: [],
    record_run_names: [],
    targets_described: 0,
    targets_total: 0,
    suggestions_differ: false,
    suggestions: [],
    suggestions_total: 0,
    distinct_extracted_values: [],
    field_suggestions: {},
    value_rule: null,
    fields: {},
    suggested_absorber: null,
    suggestion_statement: 'A suggestion is NOT confirmed: nothing is recorded until you answer.',
    ...over,
  };
}

function question(over: Partial<LocalQuestion> & { display?: LocalQuestion['display'] }): LocalQuestion {
  return {
    question_id: 'Q-0000000000',
    tier: 1,
    blocking: true,
    why: 'WHY-SAID-BY-SERVER',
    kind: 'missing_value',
    scope: 'experiment',
    target_field_path: 'context.environment',
    text: 'What is the environment?',
    applies_to: { groups: 2, runs: 2, targets: 2 },
    targets: [],
    per_scope_targets: {},
    allowed_values: null,
    allowed_decisions: ['confirm', 'correct', 'reject', 'defer'],
    answer_command: 'isaac bundle decide <bundle_dir> --question Q-0000000000 --decision correct --value <value> --by "<your name>"',
    display: display(),
    ...over,
  };
}

const MIXED_E1 = {
  value: 'in_situ', who: 'parser' as const, who_label: "Read from the file by ISAAC's parser", model_id: null,
  relative_path: 'SYN_run_E1.dat', locator: 'line 3', quote: 'SYNTHETIC E1 in situ', confirmed: false as const, targets: 1,
  from_own_files: true, provenance_label: "This group's own files",
};
const MIXED_E2 = { ...MIXED_E1, value: 'ex_situ', relative_path: 'SYN_run_E2.dat', quote: 'SYNTHETIC E2 ex situ' };

const envQ = question({
  question_id: 'Q-env0000001',
  text: 'What is the environment (context.environment)? Applies to 2 group(s) — answer once, or per group.',
  targets: [
    { kind: 'missing_value', id: 'miss-0001' },
    { kind: 'missing_value', id: 'miss-0002' },
  ],
  per_scope_targets: {
    'group:g1': ['miss-0001'], 'group:g2': ['miss-0002'], 'group:g3': ['miss-0003'], 'group:g4': ['miss-0004'],
    'group:g5': ['miss-0005', 'miss-0006'],
  },
  allowed_values: ['operando', 'in_situ', 'ex_situ'],
  display: display({
    settles_many: true,
    suggestions_differ: true,
    targets_described: 2,
    targets_total: 2,
    scopes: [
      {
        scope: 'group:g1', kind: 'group', group_id: 'g1', label: 'Record group g1', target_count: 1, run_names: ['SYN_run_A'], run_count: 1,
        own_suggestions: [{ value: 'ex_situ', who: 'ai_reading', who_label: 'Suggested by an AI reading of the files', model_id: 'synthetic-model',
          relative_path: 'notes/SYN_log.txt', locator: 'line 4', quote: 'SYNTHETIC QUOTE measured ex situ', confirmed: false, targets: 1,
          from_own_files: true, provenance_label: "This group's own files" }],
        own_suggestions_total: 1, mixed: false, has_unanimous_value: true, unanimous_from_own_files: true, unanimous_value: 'ex_situ',
      },
      {
        scope: 'group:g2', kind: 'group', group_id: 'g2', label: 'Record group g2', target_count: 1, run_names: ['SYN_run_B'], run_count: 1,
        own_suggestions: [{ value: 'in_situ', who: 'parser', who_label: "Read from the file by ISAAC's parser", model_id: null,
          relative_path: 'SYN_run_B.dat', locator: 'header line 2', quote: 'SYNTHETIC in situ cell', confirmed: false, targets: 1,
          from_own_files: true, provenance_label: "This group's own files" }],
        own_suggestions_total: 1, mixed: false, has_unanimous_value: true, unanimous_from_own_files: true, unanimous_value: 'in_situ',
      },
      {
        scope: 'group:g3', kind: 'group', group_id: 'g3', label: 'Record group g3', target_count: 1, run_names: ['SYN_run_C'], run_count: 1,
        own_suggestions: [{ value: 'in_situ', who: 'ai_reading', who_label: 'Suggested by an AI reading of the files', model_id: 'synthetic-model',
          relative_path: 'SYN_run_B.dat', locator: 'line 10', quote: 'SYNTHETIC names run C', confirmed: false, targets: 1,
          from_own_files: false, provenance_label: "A reading for this group's runs, quoted from a file that is not one of its runs (SYN_run_B.dat)" }],
        own_suggestions_total: 1, mixed: false, has_unanimous_value: true, unanimous_value: 'in_situ', unanimous_from_own_files: false,
      },
      {
        scope: 'group:g4', kind: 'group', group_id: 'g4', label: 'Record group g4', target_count: 1, run_names: ['SYN_run_D'], run_count: 1,
        own_suggestions: [], own_suggestions_total: 0, mixed: false, has_unanimous_value: false, unanimous_from_own_files: false,
      },
      {
        scope: 'group:g5', kind: 'group', group_id: 'g5', label: 'Record group g5', target_count: 2, run_names: ['SYN_run_E1', 'SYN_run_E2'], run_count: 2,
        own_suggestions: [MIXED_E1, MIXED_E2], own_suggestions_total: 2,
        mixed: true, has_unanimous_value: false, unanimous_from_own_files: false,
        per_target: [
          { target_id: 'miss-0005', run_id: 'run-E1', run_name: 'SYN_run_E1', own_suggestions: [MIXED_E1] },
          { target_id: 'miss-0006', run_id: 'run-E2', run_name: 'SYN_run_E2', own_suggestions: [MIXED_E2] },
        ],
      },
    ],
    record_run_names: ['SYN_run_A', 'SYN_run_B'],
    suggestions: [
      {
        who: 'ai_reading', who_label: 'Suggested by an AI reading of the files', hint_kind: 'ai_suggestion', value: 'ex_situ',
        relative_path: 'notes/SYN_log.txt', locator: 'line 4', quote: 'SYNTHETIC QUOTE measured ex situ', model_id: 'synthetic-model',
        field: null, note: null, acceptable: true, confirmed: false, targets: 2,
      },
      {
        who: 'hint', who_label: 'A hint about what is asked, never an answer', hint_kind: 'folder_name', value: 'SYN_2099_beamtime',
        relative_path: null, locator: "the imported folder's name", quote: null, model_id: null, field: null,
        note: 'A folder name is a HINT, never an answer.', acceptable: false, confirmed: false,
      },
    ],
    value_rule: { allowed: ['operando', 'in_situ', 'ex_situ'], numeric: false, integer: false, in_schema: true, unit: null },
  }),
});

const tempQ = question({
  question_id: 'Q-temp000001',
  kind: 'optional_values',
  blocking: false,
  tier: 3,
  scope: 'group:g1',
  target_field_path: null,
  text: '1 optional field(s) no parser read a value for: context.temperature_K.',
  targets: [{ kind: 'missing_value', id: 'miss-0100' }],
  per_scope_targets: { 'group:g1': ['miss-0100'] },
  fields: { 'context.temperature_K': ['miss-0100'] },
  display: display({
    answer_kind: 'optional_values',
    scopes: [{ scope: 'group:g1', kind: 'group', group_id: 'g1', label: 'Record group g1', target_count: 1, run_names: ['SYN_run_A'] }],
    fields: { 'context.temperature_K': { allowed: null, numeric: true, integer: false, in_schema: true, unit: 'K', target_count: 1 } },
  }),
});

const zoneQ = question({
  question_id: 'Q-zone000001',
  kind: 'clock_time_zone',
  blocking: false,
  tier: 3,
  target_field_path: 'timestamps.acquired_start_utc',
  text: 'Which time zone was the instrument clock set to?',
  targets: [{ kind: 'experiment', id: 'experiment' }],
  per_scope_targets: { experiment: ['experiment'] },
  allowed_decisions: ['set_clock_time_zone'],
  display: display({ answer_kind: 'clock_zone', settles_many: true }),
});

const absorberQ = question({
  question_id: 'Q-abs0000001',
  kind: 'confirm_absorber',
  blocking: false,
  tier: 3,
  scope: 'group:g2',
  target_field_path: null,
  text: 'Which is the absorber of this group?',
  targets: [{ kind: 'record_group', id: 'g2' }],
  per_scope_targets: { 'group:g2': ['g2'] },
  allowed_decisions: ['set_absorber', 'defer'],
  display: display({
    answer_kind: 'absorber',
    scopes: [{ scope: 'group:g2', kind: 'group', group_id: 'g2', label: 'Record group g2', target_count: 1, run_names: ['SYN_run_B'] }],
    suggested_absorber: { element: 'Zz', edge: 'K', basis: 'stated in the files (not confirmed)' },
  }),
});

const counterQ = question({
  question_id: 'Q-count00001',
  kind: 'naming_counter_positions',
  blocking: false,
  tier: 2,
  target_field_path: null,
  text: 'Which filename positions are run counters?',
  positions: [2, 3],
  targets: [{ kind: 'experiment', id: 'experiment' }],
  per_scope_targets: { experiment: ['experiment'] },
  allowed_decisions: ['set_counter_positions', 'set_not_counter_positions'],
  display: display({ answer_kind: 'counter_positions', settles_many: true }),
});

function questionsBody(qs: LocalQuestion[], version = VERSION): ApiLocalQuestions {
  return {
    bundle: { ...header, bundle_version: version },
    counts: { total: qs.length, blocking: qs.filter((q) => q.blocking).length, conflicts_affecting_a_record: 0, optional: qs.filter((q) => !q.blocking).length },
    blocking_basis: { schema: 'vendored v1.05', source: 'schema/isaac_record_v1.json', commit: null },
    total: qs.length,
    offset: 0,
    limit: 200,
    returned: qs.length,
    omitted_before: 0,
    omitted_after: 0,
    minimum_for_one_group: null,
    questions: qs,
    capture: { merge_candidates: [], athena_selections: [] },
    exposures_recorded: 0,
    identity: 'local_unverified',
    statement: 'SERVER-SAID: answers stay on this computer.',
  };
}

const listBody: ApiLocalBundleList = {
  local_only: true,
  directory_name: 'synthetic-bundles',
  not_bundles: 0,
  statement: 'SERVER-SAID: nothing is uploaded.',
  bundles: [
    {
      ...header,
      check: { status: 'STALE', errors: [], error_count: 0, stale_values: 3, statement: 'SERVER-SAID: stored by an older build.' },
      counts: { runs: 2 },
      record_groups: 2,
      scientist_decisions: 0,
      readiness: { stage: 'extracted', eligible_value_count: 0, blocking: null },
    },
  ],
};

const progressBody: ApiLocalBundleProgress = {
  bundle: header,
  progress: {
    check: listBody.bundles[0].check,
    runs: 2,
    run_candidates: 2,
    record_groups: { total: 2, by_status: { proposed: 2 } },
    processing_results: { total: 0, by_state: {} },
    scientist_decisions: 0,
    values: {},
    readiness: { stage: 'extracted', eligible_value_count: 0, blocking: null, official_record_ready: false },
    missing_share: null,
    missing_share_statement: 'SERVER-SAID: no missing share is computed.',
    questions: { total: 5, blocking: 1, conflicts_affecting_a_record: 0, optional: 4 },
    minimum_for_one_group: null,
    blocks_export: ['SERVER-SAID: 1 blocking question(s) are open.'],
    last_validation: { reports: [], statement: '' },
  },
};

const QPATH = '/api/local-bundles/synthetic-beamtime/questions';
const APATH = (id: string) => `POST /api/local-bundles/synthetic-beamtime/questions/${id}/answer`;

/** A dry-run answer naming exactly `scopes` of envQ. */
function previewOf(scopes: string[], value: unknown = 'in_situ') {
  const by = envQ.display.scopes.filter((sc) => scopes.includes(sc.scope));
  const ids = by.flatMap((sc) => envQ.per_scope_targets[sc.scope]);
  return {
    dry_run: true, question_id: envQ.question_id, would_record: ids, unchanged: [], target_ids: ids, value, bundle_version: VERSION,
    statement: 'SERVER-SAID: nothing was written.', scopes_total: by.length, scopes_whose_files_suggest_otherwise: 0,
    by_scope: by.map((sc) => ({ scope: sc.scope, label: sc.label, run_names: sc.run_names, run_count: sc.run_names.length,
      target_ids: envQ.per_scope_targets[sc.scope], own_suggestions: sc.own_suggestions ?? [], compared: true, differs: false,
      differing_targets: [] })),
  };
}

function recordedBody(id: string, recorded: string[], version = VERSION_2) {
  return { dry_run: false, question_id: id, result: { recorded, unchanged: [], batch_id: null }, value: 'x',
    bundle_version: version, identity: 'local_unverified', statement: 'SERVER-SAID: recorded.' };
}

function renderAt(path: string) {
  return render(
    <MemoryRouter initialEntries={[path]} future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
      <AppRoutes />
    </MemoryRouter>,
  );
}

function bodyOf(init?: RequestInit): Record<string, unknown> {
  return JSON.parse(String(init?.body ?? '{}')) as Record<string, unknown>;
}

beforeEach(() => {
  __resetLocalImportsAvailability();
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.unstubAllEnvs();
  vi.restoreAllMocks();
});

describe('the destination is absent unless this is a local build on a server that serves it', () => {
  it('in a build without the local flag: no nav item, and no request is made', async () => {
    const calls = stubFetchRoutes({});
    renderAt(ROUTES.experiments);
    const nav = screen.getByRole('navigation', { name: 'Primary' });
    await waitFor(() => expect(within(nav).getByRole('link', { name: LABELS.navExperiments })).toBeInTheDocument());
    expect(within(nav).queryByRole('link', { name: LABELS.navLocalImports })).toBeNull();
    expect(calls.filter((c) => c.includes('local-bundles'))).toEqual([]);
  });

  it('the page itself, reached by address in such a build, says so and asks nothing', () => {
    const calls = stubFetchRoutes({});
    renderAt(ROUTES.localImports);
    expect(screen.getByRole('heading', { level: 1 }).textContent).toBe(LABELS.navLocalImports);
    expect(screen.getByText(COPY.notInThisBuild)).toBeInTheDocument();
    expect(calls.filter((c) => c.includes('local-bundles'))).toEqual([]);
  });

  it('in a local build whose server does not serve local bundles: no nav item', async () => {
    vi.stubEnv('VITE_ISAAC_LOCAL_IMPORTS', '1');
    const calls = stubFetchRoutes({ 'GET /api/local-bundles': { status: 404, body: { detail: 'Not Found' } } });
    renderAt(ROUTES.localImports);
    expect(await screen.findByText(COPY.notOnThisServer)).toBeInTheDocument();
    const nav = screen.getByRole('navigation', { name: 'Primary' });
    expect(within(nav).queryByRole('link', { name: LABELS.navLocalImports })).toBeNull();
    expect(calls.filter((c) => c === 'GET /api/local-bundles').length).toBeGreaterThan(0);
  });

  it('with both: the nav item appears after Historical Import and the overview shows progress', async () => {
    vi.stubEnv('VITE_ISAAC_LOCAL_IMPORTS', '1');
    stubFetchRoutes({
      'GET /api/local-bundles': { body: listBody },
      'GET /api/local-bundles/synthetic-beamtime/progress': { body: progressBody },
    });
    renderAt(ROUTES.localImports);
    const nav = screen.getByRole('navigation', { name: 'Primary' });
    const link = await within(nav).findByRole('link', { name: LABELS.navLocalImports });
    expect(link).toHaveAttribute('aria-current', 'page');
    const labels = within(nav).getAllByRole('link').map((a) => a.textContent);
    expect(labels.indexOf(LABELS.navLocalImports)).toBe(labels.indexOf(LABELS.navImports) + 1);
    expect(await screen.findByText('SERVER-SAID: 1 blocking question(s) are open.')).toBeInTheDocument();
    // the check status in plain words; the raw code stays available in the chip's title
    const chip = screen.getByText(CHECK_STATUS_LABEL.STALE).closest('.li-chip') as HTMLElement;
    expect(chip).toHaveAttribute('title', expect.stringMatching(/^STALE: /));
    expect(screen.queryByText('STALE')).toBeNull();
    expect(screen.getByText(/^SYN_2099_beamtime · /)).toBeInTheDocument();
    // the "missing-value share" row said only that it is not available: it is gone
    expect(screen.queryByText('SERVER-SAID: no missing share is computed.')).toBeNull();
    expect(screen.queryByText(/Missing-value share/)).toBeNull();
  });
});

describe('the questions screen', () => {
  function stubQuestions(extra: Record<string, RouteEntry> = {}, qs: LocalQuestion[] = [envQ, tempQ, zoneQ, absorberQ, counterQ]) {
    vi.stubEnv('VITE_ISAAC_LOCAL_IMPORTS', '1');
    return stubFetchRoutes({
      'GET /api/local-bundles': { body: listBody },
      [`GET ${QPATH}`]: { body: questionsBody(qs) },
      ...extra,
    });
  }

  it('groups the questions: one-answer-settles-many first, then by type, blocking first', () => {
    const sections = sectionQuestions([tempQ, absorberQ, envQ, zoneQ]);
    expect(sections.map((s) => s.id)).toEqual(['settles-many', 'kind-confirm_absorber', 'kind-optional_values']);
    expect(sections[0].questions.map((q) => q.question_id)).toEqual([envQ.question_id, zoneQ.question_id]);
  });

  it('shows the fields a scientist needs, with every suggestion marked not confirmed', async () => {
    stubQuestions();
    renderAt(ROUTES.localImportBundle('synthetic-beamtime'));
    const card = (await screen.findByRole('heading', { name: cardTitle(envQ) })).closest('li') as HTMLElement;
    const c = within(card);
    // beamline, beamtime and folder are said ONCE, in the bundle header, not on every card
    expect(screen.getByText(/^SYN_2099_beamtime · beamline SYN-1 \(candidate_extracted\) · /)).toBeInTheDocument();
    expect(c.queryByText('Beamline')).toBeNull();
    expect(c.queryByText('Folder')).toBeNull();
    expect(c.queryByText('Beamtime')).toBeNull();
    expect(c.getByText('SYN_run_A, SYN_run_B')).toBeInTheDocument();
    expect(c.getByText('WHY-SAID-BY-SERVER')).toBeInTheDocument();
    expect(c.getAllByText(COPY.suggestedNotConfirmed).length).toBeGreaterThan(0);
    expect(c.getByText('notes/SYN_log.txt')).toBeInTheDocument();
    // the suggestion ITSELF carries the label, not only the section heading above it
    const item = c.getByText('notes/SYN_log.txt').closest('.li-suggestion') as HTMLElement;
    expect(within(item).getByText(COPY.suggestedNotConfirmed)).toBeInTheDocument();
    expect(within(item).getByText('SYNTHETIC QUOTE measured ex situ')).toBeInTheDocument();
    expect(c.getByText('line 4')).toBeInTheDocument();
    // who made it is said once (no "An AI reading …: Suggested by an AI reading …")
    expect(within(item).getByText('Suggested by an AI reading of the files (synthetic-model)')).toBeInTheDocument();
    expect(within(item).queryByText(/An AI reading of the files/)).toBeNull();
    // the folder-name hint is shown, and cannot be accepted
    expect(c.getByText('A folder name is a HINT, never an answer.')).toBeInTheDocument();
    const accept = c.getAllByRole('button').filter((b) => b.textContent?.startsWith(COPY.acceptSuggestion));
    expect(accept.map((b) => b.textContent)).toEqual([`${COPY.acceptSuggestion}: ex_situ`]);
    // a closed list is a select of exactly the allowed values
    const select = c.getByLabelText('Your answer') as HTMLSelectElement;
    expect([...select.options].map((o) => o.value)).toEqual(['', 'operando', 'in_situ', 'ex_situ']);
  });

  it('an informational question shows a note and no answer controls, scope choice or command', async () => {
    const infoQ = question({
      question_id: 'Q-info000001',
      kind: 'confirm_value',
      blocking: false,
      tier: 3,
      target_field_path: 'assets[].uri',
      text: 'What is assets[].uri?',
      per_scope_targets: { 'group:g1': ['cand-0001'], 'group:g2': ['cand-0002'] },
      allowed_decisions: [],
      answer_command: '# nothing to answer: no answer for assets[].uri reaches the record',
      display: display({
        answer_kind: 'informational',
        scopes: [
          { scope: 'group:g1', kind: 'group', group_id: 'g1', label: 'Record group g1', target_count: 1, run_names: ['SYN_run_A'], run_count: 1,
            own_suggestions: [], own_suggestions_total: 0, mixed: false, has_unanimous_value: false, unanimous_from_own_files: false, unanimous_value: null },
          { scope: 'group:g2', kind: 'group', group_id: 'g2', label: 'Record group g2', target_count: 1, run_names: ['SYN_run_B'], run_count: 1,
            own_suggestions: [], own_suggestions_total: 0, mixed: false, has_unanimous_value: false, unanimous_from_own_files: false, unanimous_value: null },
        ],
      }),
    });
    stubQuestions({}, [infoQ]);
    renderAt(ROUTES.localImportBundle('synthetic-beamtime'));
    const card = (await screen.findByRole('heading', { name: cardTitle(infoQ) })).closest('li') as HTMLElement;
    const c = within(card);
    expect(c.getByTestId('li-informational')).toHaveTextContent(COPY.informational);
    expect(c.queryByRole('button', { name: COPY.answer })).toBeNull();
    expect(c.queryByRole('textbox')).toBeNull();
    expect(c.queryByRole('radio')).toBeNull();
    expect(c.queryByText('Command-line equivalent')).toBeNull();
  });

  it('offers a number with its unit, an IANA zone, element and edge, and counter positions', async () => {
    stubQuestions();
    renderAt(ROUTES.localImportBundle('synthetic-beamtime'));
    const value = await screen.findByLabelText('Value (in K)');
    expect(value).toHaveAttribute('inputmode', 'decimal');
    expect(screen.getByLabelText(/Time zone the instrument clock was set to/)).toBeInTheDocument();
    expect((screen.getByLabelText('Element') as HTMLInputElement).value).toBe('Zz');
    expect((screen.getByLabelText('Edge') as HTMLSelectElement).value).toBe('K');
    // no counter position is pre-checked: which positions are counters is the scientist's answer
    expect(screen.getByRole('checkbox', { name: 'The second number' })).not.toBeChecked();
    expect(screen.getByRole('checkbox', { name: 'The third number' })).not.toBeChecked();
    expect(screen.getByRole('button', { name: COPY.counterNone })).toBeInTheDocument();
  });

  it('needs a name before it sends anything: the name field is focused and the error said again on every try', async () => {
    const calls = stubQuestions();
    renderAt(ROUTES.localImportBundle('synthetic-beamtime'));
    const card = (await screen.findByRole('heading', { name: cardTitle(envQ) })).closest('li') as HTMLElement;
    const accept = within(card).getByRole('button', { name: `${COPY.acceptSuggestion}: ex_situ` });
    fireEvent.click(accept);
    const nameField = screen.getByLabelText(COPY.yourName);
    const first = await screen.findByTestId('li-name-error');
    expect(first).toHaveAttribute('role', 'alert');
    expect(first).toHaveTextContent(COPY.nameNeeded);
    expect(nameField).toHaveFocus();
    expect(nameField).toHaveAttribute('aria-invalid', 'true');
    expect(nameField.getAttribute('aria-describedby')).toContain(first.id);
    // a second try re-announces: a NEW alert element (same words), and focus goes back to the field
    accept.focus();
    fireEvent.click(accept);
    await waitFor(() => expect(screen.getByTestId('li-name-error')).not.toBe(first));
    expect(nameField).toHaveFocus();
    expect(calls.filter((k) => k.startsWith('POST'))).toEqual([]);
  });

  it('after the name error, "Back to the question" returns to the control that was used, and stays once the name is typed', async () => {
    stubQuestions();
    renderAt(ROUTES.localImportBundle('synthetic-beamtime'));
    const card = (await screen.findByRole('heading', { name: cardTitle(envQ) })).closest('li') as HTMLElement;
    const accept = within(card).getByRole('button', { name: `${COPY.acceptSuggestion}: ex_situ` });
    accept.focus();
    fireEvent.click(accept);
    await screen.findByTestId('li-name-error');
    // typing the name clears the error; the way back is still offered, because that is when it is needed
    fireEvent.change(screen.getByLabelText(COPY.yourName), { target: { value: 'Synthetic Scientist' } });
    expect(screen.queryByTestId('li-name-error')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: COPY.backToQuestion }));
    expect(accept).toHaveFocus();
    expect(screen.queryByRole('button', { name: COPY.backToQuestion })).toBeNull();
  });

  it('where the clicked button took no focus (Safari, Firefox on macOS), "Back to the question" returns to that question\'s own heading', async () => {
    stubQuestions();
    renderAt(ROUTES.localImportBundle('synthetic-beamtime'));
    const heading = await screen.findByRole('heading', { name: cardTitle(envQ) });
    const card = heading.closest('li') as HTMLElement;
    // the click does not focus the button: the active element is <body>
    (document.activeElement as HTMLElement | null)?.blur();
    fireEvent.click(within(card).getByRole('button', { name: `${COPY.acceptSuggestion}: ex_situ` }));
    await screen.findByTestId('li-name-error');
    fireEvent.click(screen.getByRole('button', { name: COPY.backToQuestion }));
    expect(heading).toHaveFocus();
  });

  it('"Back to the question" is dropped once the filters change', async () => {
    stubQuestions();
    renderAt(ROUTES.localImportBundle('synthetic-beamtime'));
    const card = (await screen.findByRole('heading', { name: cardTitle(envQ) })).closest('li') as HTMLElement;
    const accept = within(card).getByRole('button', { name: `${COPY.acceptSuggestion}: ex_situ` });
    accept.focus();
    fireEvent.click(accept);
    expect(await screen.findByRole('button', { name: COPY.backToQuestion })).toBeInTheDocument();
    fireEvent.click(screen.getByRole('checkbox', { name: 'Only questions that block export' }));
    await waitFor(() => expect(screen.queryByRole('button', { name: COPY.backToQuestion })).toBeNull());
  });

  it('a modified click on a section link is left to the browser', async () => {
    stubQuestions();
    renderAt(ROUTES.localImportBundle('synthetic-beamtime'));
    const nav = await screen.findByRole('navigation', { name: COPY.jumpLabel });
    const links = within(nav).getAllByRole('link');
    // fireEvent returns false when the click's default was prevented
    expect(fireEvent.click(links[1], { ctrlKey: true })).toBe(true);
    expect(fireEvent.click(links[1], { metaKey: true })).toBe(true);
    expect(fireEvent.click(links[1], { shiftKey: true })).toBe(true);
    expect(fireEvent.click(links[1])).toBe(false);
  });

  it('lists the question sections with their counts, each a link that moves focus to its heading', async () => {
    stubQuestions();
    renderAt(ROUTES.localImportBundle('synthetic-beamtime'));
    const nav = await screen.findByRole('navigation', { name: COPY.jumpLabel });
    // the sections that block export or change a record are listed; the rest are one folded group, said once
    const { main: sections, optional } = pageSections([envQ, tempQ, zoneQ, absorberQ, counterQ]);
    const folded = optional.reduce((n, x) => n + x.questions.length, 0);
    const links = within(nav).getAllByRole('link');
    expect(links.map((l) => l.textContent)).toEqual([
      ...sections.map((x) => `${x.title} (${x.questions.length})`),
      ...(folded > 0 ? [`${COPY.optionalTitle} (${folded})`] : []),
      COPY.answeredTitle,
    ]);
    fireEvent.click(links[0]);
    expect(screen.getByRole('heading', { level: 3, name: new RegExp(`^${sections[0].title}`) })).toHaveFocus();
    // the folded group opens when its link is followed, and its summary takes the focus
    expect(folded).toBeGreaterThan(0);
    fireEvent.click(links[sections.length]);
    const group = document.getElementById('li-optional') as HTMLDetailsElement;
    expect(group.open).toBe(true);
    expect(group.querySelector('summary')).toHaveFocus();
  });

  it('a page emptied by answering its last questions moves to the last page there still is', async () => {
    vi.stubEnv('VITE_ISAAC_LOCAL_IMPORTS', '1');
    const page = (offset: number, qs: LocalQuestion[], total: number) => ({
      ...questionsBody(qs),
      total,
      offset,
      limit: 2,
      returned: qs.length,
      omitted_before: offset,
      omitted_after: Math.max(0, total - offset - qs.length),
    });
    let firstPage = true;
    const calls = stubFetchRoutes({
      'GET /api/local-bundles': { body: listBody },
      [`GET ${QPATH}`]: () => {
        const body = firstPage ? page(0, [envQ, tempQ], 3) : page(0, [envQ, tempQ], 2);
        return { body };
      },
      // the second page was answered elsewhere in the meantime: the server returns it empty, offset unclamped
      [`GET ${QPATH}?offset=2`]: () => ({ body: page(2, [], 2) }),
    });
    renderAt(ROUTES.localImportBundle('synthetic-beamtime'));
    await screen.findByRole('heading', { name: cardTitle(envQ) });
    firstPage = false;
    fireEvent.click(screen.getByRole('button', { name: 'Next questions' }));
    // the empty page is replaced by the last real one; "Questions 3–2 of 2." is never left on screen
    await waitFor(() => expect(calls.filter((k) => k.startsWith(`GET ${QPATH}`)).length).toBe(3));
    expect(await screen.findByRole('heading', { name: cardTitle(envQ) })).toBeInTheDocument();
    expect(screen.queryByText(/Questions 3–2 of 2/)).toBeNull();
  });

  it('where the groups’ suggestions differ, no scope is chosen for you and nothing is sent until one is', async () => {
    const calls = stubQuestions({}, [envQ]);
    renderAt(ROUTES.localImportBundle('synthetic-beamtime'));
    fireEvent.change(await screen.findByLabelText(COPY.yourName), { target: { value: 'Synthetic Scientist' } });
    const card = screen.getByRole('heading', { name: cardTitle(envQ) }).closest('li') as HTMLElement;
    expect(within(card).getByRole('radio', { name: `${COPY.sameForAll} (5)` })).not.toBeChecked();
    expect(within(card).getByRole('radio', { name: COPY.thisGroupOnly })).not.toBeChecked();
    expect(within(card).getByText(COPY.suggestionsDiffer)).toBeInTheDocument();
    fireEvent.change(within(card).getByLabelText('Your answer'), { target: { value: 'in_situ' } });
    fireEvent.click(within(card).getByRole('button', { name: COPY.answer }));
    expect(await within(card).findByRole('alert')).toHaveTextContent(COPY.chooseScope);
    expect(calls.filter((k) => k.startsWith('POST'))).toEqual([]);
  });

  it('the per-group table shows each group’s own suggestion and accepts it for that group alone — after a preview', async () => {
    const posts: Record<string, unknown>[] = [];
    stubQuestions({
      [APATH(envQ.question_id)]: (init) => {
        const body = bodyOf(init);
        posts.push(body);
        if (body.dry_run) return { body: previewOf(['group:g2']) };
        return { body: { dry_run: false, question_id: envQ.question_id, result: { recorded: ['miss-0002'], unchanged: [], batch_id: null },
          value: 'in_situ', bundle_version: VERSION_2, identity: 'local_unverified', statement: 'SERVER-SAID: recorded.' } };
      },
    }, [envQ]);
    renderAt(ROUTES.localImportBundle('synthetic-beamtime'));
    fireEvent.change(await screen.findByLabelText(COPY.yourName), { target: { value: 'Synthetic Scientist' } });
    const table = screen.getAllByRole('table')[0];
    const row = within(table).getByText('SYN_run_B', { selector: '.li-run-names' }).closest('tr') as HTMLElement;
    expect(row).toHaveTextContent('SYNTHETIC in situ cell');
    expect(row).toHaveTextContent('SYN_run_B.dat @ header line 2');
    fireEvent.click(within(row).getByRole('button', { name: 'Accept in_situ for SYN_run_B' }));
    // nothing is written by the click: a dry run first, for that group alone
    const preview = await screen.findByRole('group', { name: /This will write one answer to each of these/ });
    expect(posts).toHaveLength(1);
    expect(posts[0]).toMatchObject({ decision: 'correct', value: 'in_situ', only: 'group:g2', dry_run: true, expected_version: VERSION });
    expect(within(preview).getByTestId('li-preview-runs')).toHaveTextContent('Run SYN_run_B');
    fireEvent.click(within(preview).getByRole('button', { name: COPY.previewWrite }));
    await waitFor(() => expect(posts).toHaveLength(2));
    expect(posts[1]).toMatchObject({ decision: 'correct', value: 'in_situ', only: 'group:g2', dry_run: false });
  });

  it('"same for all" previews every target, flags groups whose own files say otherwise, and reports the server’s count', async () => {
    const posts: Record<string, unknown>[] = [];
    const headers: (string | null)[] = [];
    let reads = 0;
    let releaseRead: () => void = () => undefined;
    stubQuestions({
      [`GET ${QPATH}`]: async (init) => {
        headers.push(new Headers(init?.headers).get('X-ISAAC-Local'));
        reads += 1;
        if (reads === 2) await new Promise<void>((resolve) => (releaseRead = resolve));
        return { body: questionsBody([envQ], reads === 1 ? VERSION : VERSION_2) };
      },
      [APATH(envQ.question_id)]: (init) => {
        const body = bodyOf(init);
        posts.push(body);
        if (body.dry_run) {
          return {
            body: {
              dry_run: true, question_id: envQ.question_id, would_record: ['miss-0001', 'miss-0002'], unchanged: [],
              target_ids: ['miss-0001', 'miss-0002'], value: 'in_situ', bundle_version: VERSION,
              statement: 'SERVER-SAID: nothing was written.', scopes_total: 2, scopes_whose_files_suggest_otherwise: 1,
              by_scope: [
                { scope: 'group:g1', label: 'Record group g1', run_names: ['SYN_run_A'], run_count: 1, target_ids: ['miss-0001'],
                  own_suggestions: envQ.display.scopes[0].own_suggestions, compared: true, differs: true,
                  differing_targets: [{ target_id: 'miss-0001', run_id: 'run-A', run_name: 'SYN_run_A', own_suggestions: envQ.display.scopes[0].own_suggestions }] },
                { scope: 'group:g2', label: 'Record group g2', run_names: ['SYN_run_B'], run_count: 1, target_ids: ['miss-0002'],
                  own_suggestions: envQ.display.scopes[1].own_suggestions, compared: true, differs: false, differing_targets: [] },
              ],
            },
          };
        }
        // the server recorded ONE (the other was already answered the same way) — not the preview's two
        return {
          body: {
            dry_run: false, question_id: envQ.question_id, result: { recorded: ['miss-0002'], unchanged: ['miss-0001'], batch_id: null },
            value: 'in_situ', bundle_version: VERSION_2, identity: 'local_unverified', statement: 'SERVER-SAID: recorded.',
          },
        };
      },
    }, [envQ]);
    renderAt(ROUTES.localImportBundle('synthetic-beamtime'));
    fireEvent.change(await screen.findByLabelText(COPY.yourName), { target: { value: 'Synthetic Scientist' } });
    const card = screen.getByRole('heading', { name: cardTitle(envQ) }).closest('li') as HTMLElement;
    fireEvent.click(within(card).getByRole('radio', { name: `${COPY.sameForAll} (5)` }));
    fireEvent.change(within(card).getByLabelText('Your answer'), { target: { value: 'in_situ' } });
    fireEvent.click(within(card).getByRole('button', { name: COPY.answer }));
    const preview = await within(card).findByRole('group', { name: /This will write one answer to each of these/ });
    expect(within(preview).getByTestId('li-preview-differs')).toHaveTextContent('1 of these 2 groups’ files suggest ex_situ, not in_situ');
    // each group is named by its first file, never by its id
    expect(preview).not.toHaveTextContent('Record group');
    const flagged = within(preview).getByText('SYN_run_A', { selector: 'li' });
    expect(flagged).toHaveTextContent(COPY.filesSuggestOtherwise);
    expect(flagged).toHaveTextContent('notes/SYN_log.txt @ line 4');
    expect(flagged).toHaveTextContent('Run SYN_run_A'); // the RUN whose own file differs is named
    expect(within(preview).getByText('SYN_run_B', { selector: 'li' })).not.toHaveTextContent(COPY.filesSuggestOtherwise);
    expect(posts).toEqual([
      { decision: 'correct', by: 'Synthetic Scientist', expected_version: VERSION, value: 'in_situ', dry_run: true },
    ]);
    fireEvent.click(within(preview).getByRole('button', { name: COPY.previewWrite }));
    await waitFor(() => expect(reads).toBe(2));
    expect(posts[1]).toEqual({ decision: 'correct', by: 'Synthetic Scientist', expected_version: VERSION, value: 'in_situ', dry_run: false });
    const note = await screen.findByTestId('li-announcement');
    expect(note).toHaveTextContent('Recorded 1 answer(s)');
    expect(note).not.toHaveTextContent(COPY.refreshed); // not before the re-read has arrived
    releaseRead();
    await waitFor(() => expect(screen.getByTestId('li-announcement')).toHaveTextContent(COPY.refreshed));
    expect(screen.getByTestId('li-announcement')).toHaveTextContent('Recorded 1 answer(s)');
    // the question is still asked (other groups are open): focus stays on THIS card, on its "Answered" line
    await waitFor(() => expect(within(card).getByText(/Answered: Recorded 1 answer\(s\)/)).toHaveFocus());
    expect(headers).toEqual(['1', '1']);
  });

  it('"this group only" writes at once, for that group alone', async () => {
    const posts: Record<string, unknown>[] = [];
    stubQuestions({
      [APATH(envQ.question_id)]: (init) => {
        posts.push(bodyOf(init));
        return {
          body: {
            dry_run: false, question_id: envQ.question_id, result: { recorded: ['miss-0002'], unchanged: [], batch_id: null },
            value: 'in_situ', bundle_version: VERSION_2, identity: 'local_unverified', statement: 'SERVER-SAID: recorded.',
          },
        };
      },
    }, [envQ]);
    renderAt(ROUTES.localImportBundle('synthetic-beamtime'));
    fireEvent.change(await screen.findByLabelText(COPY.yourName), { target: { value: 'Synthetic Scientist' } });
    const card = screen.getByRole('heading', { name: cardTitle(envQ) }).closest('li') as HTMLElement;
    fireEvent.click(within(card).getByRole('radio', { name: COPY.thisGroupOnly }));
    fireEvent.change(within(card).getByRole('combobox', { name: 'Which group' }), { target: { value: 'group:g2' } });
    expect(within(card).getByTestId('li-selected-group')).toHaveTextContent('in_situ');
    expect(within(card).getByTestId('li-selected-group')).toHaveTextContent('SYN_run_B.dat @ header line 2');
    fireEvent.change(within(card).getByLabelText('Your answer'), { target: { value: 'in_situ' } });
    fireEvent.click(within(card).getByRole('button', { name: COPY.answer }));
    await waitFor(() => expect(posts).toHaveLength(1));
    expect(posts[0]).toEqual({
      decision: 'correct', by: 'Synthetic Scientist', expected_version: VERSION, only: 'group:g2', value: 'in_situ', dry_run: false,
    });
  });

  it('a stale version writes nothing, says so, and reads the questions again', async () => {
    let reads = 0;
    stubQuestions({
      [`GET ${QPATH}`]: async () => {
        reads += 1;
        // the re-read takes a moment, as a real one does, so a reload that blanked the screen would show
        if (reads === 2) await new Promise((resolve) => setTimeout(resolve, 30));
        return { body: questionsBody([tempQ]) };
      },
      [APATH(tempQ.question_id)]: {
        status: 412,
        body: { error: 'stale_bundle_version', message: 'SERVER-SAID: changed.', current_version: VERSION_2 },
      },
    }, [tempQ]);
    renderAt(ROUTES.localImportBundle('synthetic-beamtime'));
    fireEvent.change(await screen.findByLabelText(COPY.yourName), { target: { value: 'Synthetic Scientist' } });
    fireEvent.change(screen.getByLabelText('Value (in K)'), { target: { value: '295' } });
    fireEvent.click(screen.getByRole('button', { name: COPY.answer }));
    await waitFor(() => expect(reads).toBe(2));
    // said on the card that was refused
    const card = screen.getByRole('heading', { name: cardTitle(tempQ) }).closest('li') as HTMLElement;
    expect(await within(card).findByRole('alert')).toHaveTextContent(COPY.staleWrite);
    expect(within(card).getByRole('alert')).not.toHaveTextContent(/command|another window/);
    // once the re-read has ARRIVED, the card was not unmounted by it: what was typed is still there
    await waitFor(() => expect(screen.getByTestId('li-announcement')).toHaveTextContent(COPY.refreshed));
    expect(screen.getByLabelText('Value (in K)')).toHaveValue('295');
  });

  it('a refusal is shown in the server’s own words beside the question', async () => {
    stubQuestions({
      [APATH(tempQ.question_id)]: {
        status: 422,
        body: { error: 'value_refused', message: "SERVER-SAID: context.temperature_K: not a number: 'warm'." },
      },
    }, [tempQ]);
    renderAt(ROUTES.localImportBundle('synthetic-beamtime'));
    fireEvent.change(await screen.findByLabelText(COPY.yourName), { target: { value: 'Synthetic Scientist' } });
    fireEvent.change(screen.getByLabelText('Value (in K)'), { target: { value: 'warm' } });
    fireEvent.click(screen.getByRole('button', { name: COPY.answer }));
    expect(await screen.findByRole('alert')).toHaveTextContent("SERVER-SAID: context.temperature_K: not a number: 'warm'.");
  });

  it('orders groups by suggested value with counts, collapses the groups with none, and leads with run names', async () => {
    stubQuestions({}, [envQ]);
    renderAt(ROUTES.localImportBundle('synthetic-beamtime'));
    expect(await screen.findByTestId('li-suggestion-counts')).toHaveTextContent(
      'in_situ: 2 group(s) · ex_situ: 1 group(s) · runs disagree within the group: 1 group(s) · nothing suggested: 1 group(s)',
    );
    const [table] = screen.getAllByRole('table');
    const heads = within(table).getAllByRole('rowheader').map((h) => h.textContent);
    // led by run names; the group's id is never shown, only kept as the row's tooltip
    expect(heads).toEqual(['SYN_run_B', 'SYN_run_C', 'SYN_run_A']);
    const first = within(table).getAllByRole('rowheader')[0];
    expect(first.firstElementChild).toHaveClass('li-run-names');
    expect(first.querySelector('.li-group-id')).toBeNull();
    expect(first).toHaveAttribute('title', 'group g2');
    for (const b of within(table).getAllByRole('button')) expect(b).toHaveClass('li-accept');
    // the group with nothing suggested is behind a disclosure with its count
    const summary = screen.getByText(`${COPY.nothingSuggestedRows} (1)`);
    expect(summary.closest('details')).not.toHaveAttribute('open');
    expect(summary.closest('details')).toHaveTextContent('SYN_run_D');
  });

  it('a reading quoted from another run’s file is not called the group’s own, and is left out of the bulk accept', async () => {
    const posts: Record<string, unknown>[] = [];
    stubQuestions({
      [APATH(envQ.question_id)]: (init) => {
        posts.push(bodyOf(init));
        return { body: { dry_run: true, question_id: envQ.question_id, would_record: ['miss-0002'], unchanged: [], target_ids: ['miss-0002'],
          value: 'in_situ', bundle_version: VERSION, statement: 'SERVER-SAID: nothing was written.', scopes_total: 1,
          scopes_whose_files_suggest_otherwise: 0,
          by_scope: [{ scope: 'group:g2', label: 'Record group g2', run_names: ['SYN_run_B'], run_count: 1, target_ids: ['miss-0002'],
            own_suggestions: envQ.display.scopes[1].own_suggestions, compared: true, differs: false, differing_targets: [] }] } };
      },
    }, [envQ]);
    renderAt(ROUTES.localImportBundle('synthetic-beamtime'));
    fireEvent.change(await screen.findByLabelText(COPY.yourName), { target: { value: 'Synthetic Scientist' } });
    const [table] = screen.getAllByRole('table');
    const rowC = within(table).getByText('SYN_run_C', { selector: '.li-run-names' }).closest('tr') as HTMLElement;
    expect(within(rowC).getByText(COPY.groupOtherSuggestion)).toBeInTheDocument();
    expect(within(rowC).queryByText(COPY.groupOwnSuggestion)).toBeNull();
    expect(rowC).toHaveTextContent("A reading for this group's runs, quoted from a file that is not one of its runs (SYN_run_B.dat)");
    const rowB = within(table).getByText('SYN_run_B', { selector: '.li-run-names' }).closest('tr') as HTMLElement;
    expect(within(rowB).getByText(COPY.groupOwnSuggestion)).toBeInTheDocument();
    // in_situ is suggested for g2 (own file) and g3 (another run's file): the bulk names g2 alone
    fireEvent.click(screen.getByRole('button', { name: 'Accept in_situ for the 1 group(s) whose own files all suggest it' }));
    await waitFor(() => expect(posts).toHaveLength(1));
    expect(posts[0]).toMatchObject({ decision: 'correct', value: 'in_situ', only_scopes: ['group:g2'], dry_run: true, expected_version: VERSION });
    expect(posts[0]).not.toHaveProperty('only');
    expect(await screen.findByRole('group', { name: /This will write one answer to each of these/ })).toHaveTextContent('miss-0002');
  });

  it('the stylesheet lets an "Accept <long value>" button wrap (no sideways scroll) and stacks the table on a phone', () => {
    const css = readFileSync(join(process.cwd(), 'src', 'screens', 'local-imports.css'), 'utf8');
    expect(css).not.toMatch(/\.li-nowrap/);
    expect(css).toMatch(/\.li-accept\s*\{\s*white-space:\s*normal;\s*overflow-wrap:\s*anywhere;/);
    expect(css).toMatch(/\.li-choices \.btn\s*\{[^}]*overflow-wrap:\s*anywhere;/);
    expect(css).toMatch(/\.li-actions \.btn\s*\{[^}]*white-space:\s*normal;[^}]*overflow-wrap:\s*anywhere;/);
    expect(css).toMatch(/@media \(max-width: 720px\)\s*\{[^}]*\.li-table-groups thead\s*\{\s*display:\s*none;/);
  });

  it('a group whose runs disagree is never counted under one value, offered no whole-group accept, and shows each run', async () => {
    stubQuestions({}, [envQ]);
    renderAt(ROUTES.localImportBundle('synthetic-beamtime'));
    const mixed = await screen.findByTestId('li-mixed-groups');
    const perRun = within(mixed).getByTestId('li-per-run');
    expect(perRun).toHaveTextContent('Run SYN_run_E1');
    expect(perRun).toHaveTextContent('SYNTHETIC E1 in situ');
    expect(perRun).toHaveTextContent('Run SYN_run_E2');
    expect(perRun).toHaveTextContent('SYNTHETIC E2 ex situ');
    expect(within(mixed).queryByRole('button', { name: /^Accept/ })).toBeNull();
    expect(within(mixed).getByRole('button', { name: /Answer this group/ })).toBeInTheDocument();
    // the bulk accepts name only unanimous own-file groups: ex_situ -> g1, in_situ -> g2 (never g5)
    expect(screen.getByRole('button', { name: 'Accept in_situ for the 1 group(s) whose own files all suggest it' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Accept ex_situ for the 1 group(s) whose own files all suggest it' })).toBeInTheDocument();
  });
});

describe('audit fixes', () => {
  function stub(routes: Record<string, RouteEntry>, qs: LocalQuestion[]) {
    vi.stubEnv('VITE_ISAAC_LOCAL_IMPORTS', '1');
    return stubFetchRoutes({
      'GET /api/local-bundles': { body: listBody },
      [`GET ${QPATH}`]: { body: questionsBody(qs) },
      ...routes,
    });
  }
  async function open(name = 'Synthetic Scientist') {
    renderAt(ROUTES.localImportBundle('synthetic-beamtime'));
    fireEvent.change(await screen.findByLabelText(COPY.yourName), { target: { value: name } });
  }
  const cardOf = (q: LocalQuestion) => screen.getByRole('heading', { name: cardTitle(q) }).closest('li') as HTMLElement;
  const withoutScope = (q: LocalQuestion, scope: string): LocalQuestion => ({
    ...q,
    per_scope_targets: Object.fromEntries(Object.entries(q.per_scope_targets).filter(([k]) => k !== scope)),
    display: { ...q.display, scopes: q.display.scopes.filter((sc) => sc.scope !== scope) },
  });

  it('F1: a group answered "this group only" and no longer listed is not sent again: a new choice is required', async () => {
    const posts: Record<string, unknown>[] = [];
    let reads = 0;
    // g4 has one run: "this group only" writes at once
    stub({
      [`GET ${QPATH}`]: () => {
        reads += 1;
        return { body: questionsBody([reads === 1 ? envQ : withoutScope(envQ, 'group:g4')], reads === 1 ? VERSION : VERSION_2) };
      },
      [APATH(envQ.question_id)]: (init) => {
        posts.push(bodyOf(init));
        return { body: recordedBody(envQ.question_id, ['miss-0004'], VERSION_2) };
      },
    }, [envQ]);
    await open();
    let card = cardOf(envQ);
    fireEvent.click(within(card).getByRole('radio', { name: COPY.thisGroupOnly }));
    fireEvent.change(within(card).getByRole('combobox', { name: 'Which group' }), { target: { value: 'group:g4' } });
    fireEvent.change(within(card).getByLabelText('Your answer'), { target: { value: 'operando' } });
    fireEvent.click(within(card).getByRole('button', { name: COPY.answer }));
    await waitFor(() => expect(reads).toBe(2));
    await waitFor(() => expect(screen.getByTestId('li-announcement')).toHaveTextContent(COPY.refreshed));
    card = cardOf(envQ);
    const which = within(card).getByRole('combobox', { name: 'Which group' }) as HTMLSelectElement;
    // what is shown is what would be sent: nothing chosen
    expect(which.value).toBe('');
    expect([...which.options].map((o) => o.value)).not.toContain('group:g4');
    expect(within(card).getByTestId('li-group-gone')).toHaveTextContent(COPY.groupGone);
    fireEvent.click(within(card).getByRole('button', { name: COPY.answer }));
    expect(await within(card).findByRole('alert')).toHaveTextContent(COPY.groupGone);
    expect(posts).toHaveLength(1);
    expect(posts[0]).toMatchObject({ only: 'group:g4' });
  });

  it('F2: a second quick answer is sent with the version the first write returned, before any re-read lands', async () => {
    const posts: { path: string; body: Record<string, unknown> }[] = [];
    let reads = 0;
    const holds: (() => void)[] = [];
    stub({
      [`GET ${QPATH}`]: async () => {
        reads += 1;
        if (reads > 1) await new Promise<void>((resolve) => holds.push(resolve));
        return { body: questionsBody([tempQ, absorberQ], VERSION) };
      },
      [APATH(tempQ.question_id)]: (init) => {
        posts.push({ path: 'temp', body: bodyOf(init) });
        return { body: recordedBody(tempQ.question_id, ['miss-0100'], VERSION_2) };
      },
      [APATH(absorberQ.question_id)]: (init) => {
        posts.push({ path: 'abs', body: bodyOf(init) });
        return { body: recordedBody(absorberQ.question_id, ['g2'], 'sha256:' + 'c'.repeat(64)) };
      },
    }, [tempQ, absorberQ]);
    await open();
    fireEvent.change(screen.getByLabelText('Value (in K)'), { target: { value: '295' } });
    fireEvent.click(within(cardOf(tempQ)).getByRole('button', { name: COPY.answer }));
    await waitFor(() => expect(posts).toHaveLength(1));
    await waitFor(() => expect(reads).toBe(2)); // the re-read is in flight, held
    fireEvent.click(within(cardOf(absorberQ)).getByRole('button', { name: COPY.acceptSuggestion }));
    await waitFor(() => expect(posts).toHaveLength(2));
    expect(posts[0].body.expected_version).toBe(VERSION);
    expect(posts[1].body.expected_version).toBe(VERSION_2);
    // the OLDER re-read (still carrying VERSION) lands last: the newer version is still the one used
    holds.forEach((h) => h());
    await waitFor(() => expect(screen.getByTestId('li-announcement')).toHaveTextContent(COPY.refreshed));
    // both cards' messages are said; neither replaced the other
    expect(screen.getByTestId('li-announcement')).toHaveTextContent(`Recorded 1 answer(s) to “${tempQ.text.slice(0, 20)}`);
    expect(screen.getByTestId('li-announcement')).toHaveTextContent(`Recorded 1 answer(s) to “${absorberQ.text.slice(0, 20)}`);
  });

  it('F2: a 412 is said on the card that got it, and another card’s "Recorded" stays', async () => {
    stub({
      [APATH(tempQ.question_id)]: { body: recordedBody(tempQ.question_id, ['miss-0100'], VERSION_2) },
      [APATH(absorberQ.question_id)]: { status: 412, body: { error: 'stale_bundle_version', message: 'SERVER-SAID: changed.', current_version: VERSION_2 } },
    }, [tempQ, absorberQ]);
    await open();
    fireEvent.change(screen.getByLabelText('Value (in K)'), { target: { value: '295' } });
    fireEvent.click(within(cardOf(tempQ)).getByRole('button', { name: COPY.answer }));
    await waitFor(() => expect(within(cardOf(tempQ)).getByText(/Answered: Recorded 1 answer/)).toBeInTheDocument());
    fireEvent.click(within(cardOf(absorberQ)).getByRole('button', { name: COPY.acceptSuggestion }));
    expect(await within(cardOf(absorberQ)).findByRole('alert')).toHaveTextContent(COPY.staleWrite);
    await waitFor(() => expect(screen.getByTestId('li-announcement')).toHaveTextContent(COPY.refreshed));
    expect(within(cardOf(tempQ)).getByText(/Answered: Recorded 1 answer/)).toBeInTheDocument();
    expect(within(cardOf(tempQ)).queryByText(COPY.staleWrite)).toBeNull();
    expect(screen.getByTestId('li-announcement')).not.toHaveTextContent(COPY.staleWrite);
  });

  it('F3: accepting one group’s value previews every run, marking the runs with no reading', async () => {
    const reading = { ...MIXED_E1, value: 'ex_situ', relative_path: 'SYN_run_F1.dat', quote: 'SYNTHETIC F1 ex situ' };
    const g6 = {
      scope: 'group:g6', kind: 'group' as const, group_id: 'g6', label: 'Record group g6', target_count: 2,
      run_names: ['SYN_run_F1', 'SYN_run_F2'], run_count: 2, own_suggestions: [reading], own_suggestions_total: 1,
      mixed: false, has_unanimous_value: true, unanimous_value: 'ex_situ', unanimous_from_own_files: true,
      per_target: [
        { target_id: 'miss-0601', run_id: 'run-F1', run_name: 'SYN_run_F1', own_suggestions: [reading] },
        { target_id: 'miss-0602', run_id: 'run-F2', run_name: 'SYN_run_F2', own_suggestions: [] },
      ],
    };
    const q = { ...envQ, per_scope_targets: { ...envQ.per_scope_targets, 'group:g6': ['miss-0601', 'miss-0602'] },
      display: { ...envQ.display, scopes: [...envQ.display.scopes, g6] } };
    const posts: Record<string, unknown>[] = [];
    stub({
      [APATH(envQ.question_id)]: (init) => {
        posts.push(bodyOf(init));
        return { body: { ...previewOf([]), would_record: ['miss-0601', 'miss-0602'], target_ids: ['miss-0601', 'miss-0602'], value: 'ex_situ',
          scopes_total: 1, by_scope: [{ scope: 'group:g6', label: 'Record group g6', run_names: g6.run_names, run_count: 2,
            target_ids: ['miss-0601', 'miss-0602'], own_suggestions: [reading], compared: true, differs: false, differing_targets: [] }] } };
      },
    }, [q]);
    await open();
    const row = screen.getByText('SYN_run_F1, SYN_run_F2', { selector: '.li-run-names' }).closest('tr') as HTMLElement;
    fireEvent.click(within(row).getByRole('button', { name: 'Accept ex_situ for SYN_run_F1' }));
    const preview = await screen.findByRole('group', { name: /This will write one answer to each of these/ });
    expect(posts).toEqual([expect.objectContaining({ only: 'group:g6', dry_run: true })]);
    const runs = within(preview).getByTestId('li-preview-runs');
    const f1 = within(runs).getByText('Run SYN_run_F1').closest('li') as HTMLElement;
    const f2 = within(runs).getByText('Run SYN_run_F2').closest('li') as HTMLElement;
    expect(f1).toHaveTextContent('its files suggest ex_situ');
    expect(f2).toHaveAttribute('data-no-reading', 'true');
    expect(f2).toHaveTextContent(COPY.previewNoReading);
    // run names, not ids, in the list; the ids are behind a disclosure
    const ids = within(preview).getByText(COPY.previewIds).closest('details') as HTMLElement;
    expect(ids).not.toHaveAttribute('open');
    expect(ids).toHaveTextContent('miss-0601');
  });

  it('F4: a 403 refusal shows the server’s reason and never sign-in copy', async () => {
    stub({
      [`GET ${QPATH}`]: { status: 403, body: { detail: { error: 'origin_not_allowed', message: "SERVER-SAID: This page's origin may not use local bundles." } } },
    }, []);
    renderAt(ROUTES.localImportBundle('synthetic-beamtime'));
    const refused = await screen.findByTestId('li-refused');
    expect(refused).toHaveTextContent("SERVER-SAID: This page's origin may not use local bundles.");
    expect(refused).toHaveTextContent('HTTP 403');
    expect(screen.queryByText(/Sign-In Required/i)).toBeNull();
    expect(screen.queryByText(/sign-in/i)).toBeNull();
    // the region is named even though the Questions heading does not exist in this state
    expect(screen.getByRole('region', { name: COPY.questionsTitle })).toBeInTheDocument();
  });

  it('F4: a 422 validation error shows what the server said, named by field', async () => {
    stub({
      [APATH(tempQ.question_id)]: {
        status: 422,
        body: { detail: [{ type: 'string_too_long', loc: ['body', 'by'], msg: 'String should have at most 200 characters', input: 'x' }] },
      },
    }, [tempQ]);
    await open();
    fireEvent.change(screen.getByLabelText('Value (in K)'), { target: { value: '295' } });
    fireEvent.click(screen.getByRole('button', { name: COPY.answer }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Your name: String should have at most 200 characters');
  });

  it('F4: the page holds the server’s limits — name 200, element 3 — and keeps a generated note under 2,000', async () => {
    const posts: Record<string, unknown>[] = [];
    const longPath = 'notes/' + 'p'.repeat(3_000) + '.txt';
    const fq = question({
      question_id: 'Q-note000001', scope: 'group:g1', per_scope_targets: { 'group:g1': ['miss-0700'] },
      targets: [{ kind: 'missing_value', id: 'miss-0700' }],
      display: display({
        scopes: [{ scope: 'group:g1', kind: 'group', group_id: 'g1', label: 'Record group g1', target_count: 1, run_names: ['SYN_run_A'] }],
        suggestions: [{ who: 'parser', who_label: 'ISAAC’s parser', hint_kind: 'x', value: 'ex_situ', relative_path: longPath, locator: 'line 1',
          quote: null, model_id: null, field: null, note: null, acceptable: true, confirmed: false }],
      }),
    });
    stub({
      [APATH(fq.question_id)]: (init) => {
        posts.push(bodyOf(init));
        return { body: recordedBody(fq.question_id, ['miss-0700']) };
      },
    }, [fq, absorberQ]);
    await open();
    expect(screen.getByLabelText(COPY.yourName)).toHaveAttribute('maxlength', '200');
    expect(screen.getByLabelText('Element')).toHaveAttribute('maxlength', '3');
    fireEvent.click(within(cardOf(fq)).getByRole('button', { name: `${COPY.acceptSuggestion}: ex_situ` }));
    await waitFor(() => expect(posts).toHaveLength(1));
    const note = String(posts[0].note);
    expect(note.length).toBeLessThanOrEqual(2_000);
    expect(note.startsWith('Accepted the suggestion shown')).toBe(true);
    expect(note.endsWith('…')).toBe(true);
  });

  it('F5: a question answered elsewhere (404 not_found_in_bundle) says so and reads the questions again', async () => {
    let reads = 0;
    stub({
      [`GET ${QPATH}`]: () => {
        reads += 1;
        return { body: questionsBody(reads === 1 ? [tempQ, absorberQ] : [absorberQ]) };
      },
      [APATH(tempQ.question_id)]: { status: 404, body: { error: 'not_found_in_bundle', message: "SERVER-SAID: No open question 'Q-temp000001'." } },
    }, [tempQ, absorberQ]);
    await open();
    fireEvent.change(screen.getByLabelText('Value (in K)'), { target: { value: '295' } });
    fireEvent.click(within(cardOf(tempQ)).getByRole('button', { name: COPY.answer }));
    await waitFor(() => expect(reads).toBe(2));
    await waitFor(() => expect(screen.getByTestId('li-announcement')).toHaveTextContent(COPY.refreshed));
    expect(screen.getByTestId('li-announcement')).toHaveTextContent(COPY.goneElsewhere);
    expect(screen.queryByRole('heading', { name: cardTitle(tempQ) })).toBeNull();
    // focus moves to the next open question, not the page heading
    await waitFor(() => expect(screen.getByRole('heading', { name: cardTitle(absorberQ) })).toHaveFocus());
  });

  it('F6: two failed re-reads in a row each say so — "Reading the questions again…" never sticks', async () => {
    let reads = 0;
    stub({
      [`GET ${QPATH}`]: () => {
        reads += 1;
        return reads === 1 ? { body: questionsBody([tempQ]) } : { status: 503, body: { detail: 'down' } };
      },
      [APATH(tempQ.question_id)]: { body: recordedBody(tempQ.question_id, ['miss-0100']) },
    }, [tempQ]);
    await open();
    fireEvent.change(screen.getByLabelText('Value (in K)'), { target: { value: '295' } });
    fireEvent.click(screen.getByRole('button', { name: COPY.answer }));
    await waitFor(() => expect(screen.getByTestId('li-announcement')).toHaveTextContent(COPY.refreshFailed));
    fireEvent.click(screen.getByRole('button', { name: COPY.answer }));
    await waitFor(() => expect(reads).toBe(3));
    await waitFor(() => expect(screen.getByTestId('li-announcement')).toHaveTextContent(COPY.refreshFailed));
    expect(screen.getByTestId('li-announcement')).not.toHaveTextContent(COPY.refreshing);
  });

  it('F7: a failed availability check is not remembered — the nav item appears once the API answers', async () => {
    vi.stubEnv('VITE_ISAAC_LOCAL_IMPORTS', '1');
    let up = false;
    stubFetchRoutes({
      'GET /api/local-bundles': () => (up ? { body: listBody } : { status: 503, body: { detail: 'starting' } }),
      'GET /api/local-bundles/synthetic-beamtime/progress': { body: progressBody },
    });
    renderAt(ROUTES.localImports);
    const nav = screen.getByRole('navigation', { name: 'Primary' });
    await screen.findByRole('button', { name: 'Retry' }).catch(() => undefined);
    expect(within(nav).queryByRole('link', { name: LABELS.navLocalImports })).toBeNull();
    up = true;
    window.dispatchEvent(new Event('focus'));
    expect(await within(nav).findByRole('link', { name: LABELS.navLocalImports })).toBeInTheDocument();
  });

  it('Cancel on a preview writes nothing, says so, and returns focus to the button that opened it', async () => {
    const posts: Record<string, unknown>[] = [];
    stub({
      [APATH(envQ.question_id)]: (init) => {
        posts.push(bodyOf(init));
        return { body: previewOf(['group:g2']) };
      },
    }, [envQ]);
    await open();
    const accept = screen.getByRole('button', { name: 'Accept in_situ for SYN_run_B' });
    accept.focus();
    fireEvent.click(accept);
    const preview = await screen.findByRole('group', { name: /This will write one answer to each of these/ });
    fireEvent.click(within(preview).getByRole('button', { name: COPY.previewCancel }));
    await waitFor(() => expect(accept).toHaveFocus());
    expect(within(cardOf(envQ)).getByTestId('li-card-status')).toHaveTextContent(COPY.previewCancelled);
    expect(posts.every((p) => p.dry_run === true)).toBe(true);
  });

  it('Enter in a value field answers (a form), and Previous/Next move focus to the questions heading', async () => {
    const posts: Record<string, unknown>[] = [];
    const page = (offset: number) => ({ ...questionsBody([tempQ]), total: 400, offset, limit: 200, returned: 1,
      omitted_before: offset, omitted_after: offset === 0 ? 199 : 0 });
    stub({
      [`GET ${QPATH}`]: (_init, key) => ({ body: page(key?.includes('offset=200') ? 200 : 0) }),
      [APATH(tempQ.question_id)]: (init) => {
        posts.push(bodyOf(init));
        return { body: recordedBody(tempQ.question_id, ['miss-0100']) };
      },
    }, [tempQ]);
    await open();
    const field = screen.getByLabelText('Value (in K)');
    fireEvent.change(field, { target: { value: '295' } });
    fireEvent.submit(field.closest('form') as HTMLFormElement);
    await waitFor(() => expect(posts).toHaveLength(1));
    expect(posts[0]).toMatchObject({ value: '295', field: 'context.temperature_K' });
    expect(within(field.closest('form') as HTMLElement).getByRole('button', { name: COPY.answer })).toHaveAttribute('type', 'submit');
    fireEvent.click(screen.getByRole('button', { name: 'Next questions' }));
    await waitFor(() => expect(screen.getByRole('heading', { level: 2, name: /Questions/ })).toHaveFocus());
  });

  it('keeps the name across reloads, and survives a storage that throws', async () => {
    stub({}, [tempQ]);
    const first = renderAt(ROUTES.localImportBundle('synthetic-beamtime'));
    fireEvent.change(await screen.findByLabelText(COPY.yourName), { target: { value: 'Synthetic Scientist' } });
    first.unmount();
    renderAt(ROUTES.localImportBundle('synthetic-beamtime'));
    expect(await screen.findByLabelText(COPY.yourName)).toHaveValue('Synthetic Scientist');
    vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {
      throw new Error('blocked');
    });
    fireEvent.change(screen.getByLabelText(COPY.yourName), { target: { value: 'Another Name' } });
    expect(screen.getByLabelText(COPY.yourName)).toHaveValue('Another Name');
  });

  it('copy: plain words, and the regroup step is named as a command-line step with a copy button', async () => {
    const writeText = vi.fn(async () => undefined);
    vi.stubGlobal('navigator', { ...navigator, clipboard: { writeText } });
    stub({}, [counterQ, envQ]);
    await open();
    const page = document.body.textContent ?? '';
    expect(page).not.toMatch(/answer slot|exposure\(s\)|blind cross-check|Blocking is judged against|result of record|\btargets\b/);
    expect(page).not.toMatch(/Nearest record|Fewest answers to one record/);
    const card = cardOf(counterQ);
    expect(card).toHaveTextContent(COPY.counterAfter);
    expect(card).not.toHaveTextContent('set_not_counter_positions');
    const command = within(card).getByLabelText('Command that groups the files again');
    expect(command).toHaveTextContent('isaac bundle group "<folder of bundles>/synthetic-beamtime" --regroup');
    fireEvent.click(within(card).getByRole('button', { name: /Copy command/ }));
    await waitFor(() => expect(writeText).toHaveBeenCalledWith('isaac bundle group "<folder of bundles>/synthetic-beamtime" --regroup'));
    expect(await within(card).findByText(COPY.copied)).toBeInTheDocument();
  });
});

describe('review round 2: the minimum’s unasked fields and the counts the split leaves out are shown', () => {
  const minimum = {
    group_id: 'g2',
    blocking_questions: 0,
    plus_decisions: ['confirm the group'],
    questions: [],
    unasked_required: [
      { path: 'sample.sample_form', answerable: false, reason: 'SERVER-SAID: reason', command: 'isaac bundle decide …' },
      { path: 'context.environment', answerable: false, reason: 'SERVER-SAID: reason', command: 'isaac bundle decide …' },
    ],
  };
  const notCounted =
    'Neither blocking nor counted as optional: 2 disagreement(s) about something no record field holds (settling one ' +
    'changes no record); 1 question(s) about runs no record group holds (no record is built from them).';

  it('the progress overview names the unasked fields and the two counts', async () => {
    vi.stubEnv('VITE_ISAAC_LOCAL_IMPORTS', '1');
    stubFetchRoutes({
      'GET /api/local-bundles': { body: listBody },
      'GET /api/local-bundles/synthetic-beamtime/progress': {
        body: {
          ...progressBody,
          progress: {
            ...progressBody.progress,
            questions: { total: 8, blocking: 1, conflicts_affecting_a_record: 0, optional: 4, conflicts_without_a_record_field: 2, outside_live_groups: 1 },
            minimum_for_one_group: minimum,
            group_names: { g2: 'SYN_run_B' },
          },
        },
      },
    });
    renderAt(ROUTES.localImports);
    expect(await screen.findByTestId('li-not-counted')).toHaveTextContent(notCounted);
    expect(
      screen.getByText(/Closest to done: SYN_run_B\. 2 required fields no question asks yet: sample form, environment\. Also needed: confirm the group\./),
    ).toBeInTheDocument();
  });

  it('the questions page shows the two counts beside its own, and nothing when both are zero', async () => {
    vi.stubEnv('VITE_ISAAC_LOCAL_IMPORTS', '1');
    const body = questionsBody([envQ]);
    stubFetchRoutes({
      'GET /api/local-bundles': { body: listBody },
      [`GET ${QPATH}`]: { body: { ...body, counts: { ...body.counts, conflicts_without_a_record_field: 2, outside_live_groups: 1 }, minimum_for_one_group: minimum, group_names: { g2: 'SYN_run_B' } } },
    });
    const view = renderAt(ROUTES.localImportBundle('synthetic-beamtime'));
    expect(await screen.findByTestId('li-not-counted')).toHaveTextContent(notCounted);
    expect(screen.getByText(/Closest to done: SYN_run_B\. 2 required fields no question asks yet: sample form, environment/)).toBeInTheDocument();
    view.unmount();
    __resetLocalImportsAvailability();
    stubFetchRoutes({
      'GET /api/local-bundles': { body: listBody },
      [`GET ${QPATH}`]: { body: { ...body, counts: { ...body.counts, conflicts_without_a_record_field: 0, outside_live_groups: 0 } } },
    });
    renderAt(ROUTES.localImportBundle('synthetic-beamtime'));
    expect(await screen.findByRole('heading', { level: 2, name: /Questions/ })).toBeInTheDocument();
    expect(screen.queryByTestId('li-not-counted')).toBeNull();
  });
});

describe('countsText', () => {
  it('says "1 conflict" in the singular and "2 conflicts" in the plural', () => {
    expect(countsText({ blocking: 0, conflicts_affecting_a_record: 1, optional: 3 })).toBe(
      '0 blocking export, 1 conflict affecting a record, 3 optional',
    );
    expect(countsText({ blocking: 1, conflicts_affecting_a_record: 2, optional: 3 })).toBe(
      '1 blocking export, 2 conflicts affecting a record, 3 optional',
    );
  });
});

describe('polish c7-w: the page says what the command line says', () => {
  function stubWith(extra: Record<string, RouteEntry>, body: ApiLocalQuestions) {
    vi.stubEnv('VITE_ISAAC_LOCAL_IMPORTS', '1');
    return stubFetchRoutes({ 'GET /api/local-bundles': { body: listBody }, [`GET ${QPATH}`]: { body }, ...extra });
  }
  async function cardOf(q: LocalQuestion) {
    // two cards may share a plain title (a beamtime question and one group's copy of it): found by the card's own id
    await screen.findAllByRole('heading', { name: cardTitle(q) });
    return document.getElementById(questionCardId(q.question_id)) as HTMLElement;
  }

  it('a deferred question says who deferred it and when, and Defer is given through the same answer path', async () => {
    const deferredQ = { ...tempQ, deferred: { by: 'Synthetic Scientist', decided_utc: '2099-01-02T03:04:05Z', decision_id: 'd-00001', targets: 1 } };
    const posts: Record<string, unknown>[] = [];
    stubWith({
      [APATH(tempQ.question_id)]: (init) => {
        posts.push(bodyOf(init));
        const r = recordedBody(tempQ.question_id, ['miss-0100']);
        return { body: { ...r, result: { ...r.result, statement: 'SERVER-SAID: deferred for 1 runs: temperature.' } } };
      },
    }, questionsBody([deferredQ]));
    renderAt(ROUTES.localImportBundle('synthetic-beamtime'));
    const card = await cardOf(tempQ);
    expect(within(card).getByTestId('li-deferred')).toHaveTextContent('Marked “I don’t know” by Synthetic Scientist, 2099-01-02. It stays open and still counts.');
    expect(within(card).getByText(COPY.deferredChip, { selector: '.li-chip' })).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText(COPY.yourName), { target: { value: 'Synthetic Scientist' } });
    const defer = within(card).getByRole('button', { name: COPY.defer });
    // the explanation is said once for the page; each card's button points to it
    expect(defer).toHaveAccessibleDescription(`“${COPY.defer}” means: ${COPY.deferHint}`);
    expect(screen.getAllByTestId('li-decisions-hint')).toHaveLength(1);
    fireEvent.click(defer);
    await waitFor(() => expect(posts).toHaveLength(1));
    // one target: written at once, with the field, the name and the version, exactly as an answer is
    expect(posts[0]).toEqual({ decision: 'defer', by: 'Synthetic Scientist', expected_version: VERSION, field: 'context.temperature_K', dry_run: false });
    // decide's own statement is said, not only a count
    expect(await within(card).findByText(/Answered: .*SERVER-SAID: deferred for 1 runs: temperature\./)).toBeInTheDocument();
  });

  it('Defer and Reject are offered exactly where allowed_decisions lists them', async () => {
    stubWith({}, questionsBody([tempQ, absorberQ, zoneQ, counterQ]));
    renderAt(ROUTES.localImportBundle('synthetic-beamtime'));
    const temp = await cardOf(tempQ);
    expect(within(temp).getByRole('button', { name: COPY.defer })).toBeInTheDocument();
    expect(within(temp).getByRole('button', { name: COPY.reject })).toBeInTheDocument();
    const abs = await cardOf(absorberQ);
    expect(within(abs).getByRole('button', { name: COPY.defer })).toBeInTheDocument();
    expect(within(abs).queryByRole('button', { name: COPY.reject })).toBeNull();
    for (const q of [zoneQ, counterQ]) {
      const c = await cardOf(q);
      expect(within(c).queryByRole('button', { name: COPY.defer })).toBeNull();
      expect(within(c).queryByRole('button', { name: COPY.reject })).toBeNull();
    }
  });

  it('a dry run shows decide’s "Would record" statement and the regroup preview before anything is written', async () => {
    const posts: Record<string, unknown>[] = [];
    stubWith({
      [APATH(counterQ.question_id)]: (init) => {
        posts.push(bodyOf(init));
        return {
          body: {
            dry_run: true, question_id: counterQ.question_id, would_record: ['experiment'], unchanged: [], target_ids: ['experiment'],
            value: null, bundle_version: VERSION, statement: 'SERVER-SAID: nothing was written.', scopes_total: 1,
            scopes_whose_files_suggest_otherwise: 0,
            by_scope: [{ scope: 'experiment', label: 'The whole beamtime', run_names: [], run_count: 0, target_ids: ['experiment'],
              own_suggestions: [], compared: false, differs: false, differing_targets: [] }],
            would_say: 'Would record: SERVER-SAID positions 2 are counters. Nothing was written.',
            regroup_preview: { groups_joined: 2, into: 1, groups_split: 0, merge_decisions_unblocked: [],
              statement: 'SERVER-SAID: on the next regroup this answer would join 2 of the current groups into 1.' },
          },
        };
      },
    }, questionsBody([counterQ]));
    renderAt(ROUTES.localImportBundle('synthetic-beamtime'));
    fireEvent.change(await screen.findByLabelText(COPY.yourName), { target: { value: 'Synthetic Scientist' } });
    const card = await cardOf(counterQ);
    fireEvent.click(within(card).getByRole('checkbox', { name: 'The second number' }));
    fireEvent.click(within(card).getByRole('button', { name: COPY.counterChecked }));
    const preview = await within(card).findByRole('group', { name: /This will write one answer to each of these/ });
    expect(within(preview).getByTestId('li-preview-would-say')).toHaveTextContent('Would record: SERVER-SAID positions 2 are counters.');
    expect(within(preview).getByTestId('li-preview-regroup')).toHaveTextContent('would join 2 of the current groups into 1');
    expect(posts).toEqual([{ decision: 'set_counter_positions', by: 'Synthetic Scientist', expected_version: VERSION, positions: [2], dry_run: true }]);
  });

  it('the nearest group lists each needed question by field and group, linked to its card, with its warnings', async () => {
    const minimum = {
      group_id: 'g1',
      blocking_questions: 2,
      plus_decisions: ['confirm the group'],
      questions: [
        { question_id: envQ.question_id, fields: ['context.environment'], only: 'group:g1', deferred: true },
        { question_id: 'Q-elsewhere01', fields: ['sample.sample_form'], only: null },
      ],
      unasked_required: [],
      missing_required_now: ['context.environment', 'sample.sample_form', 'measurement.series'],
      recommended: [{ question_id: tempQ.question_id, fields: ['context.temperature_K'], only: null, blocking: false as const,
        why: 'SERVER-SAID: the file names state a temperature the record will not carry.' }],
      warnings: ['SERVER-SAID: the file names state a temperature the record will not carry.'],
      processing_qc: 'its processing QC verdict is fail (SERVER-SAID reason)',
    };
    stubWith({}, { ...questionsBody([envQ, tempQ]), minimum_for_one_group: minimum, group_names: { g1: 'SYN_run_A' } });
    renderAt(ROUTES.localImportBundle('synthetic-beamtime'));
    const nearest = await screen.findByTestId('li-nearest');
    expect(within(nearest).getByText(/Closest to done: SYN_run_A\. 2 answers left \(1 marked “I don’t know”\)\. Also needed: confirm the group\./)).toBeInTheDocument();
    const listed = within(nearest).getByTestId('li-nearest-questions');
    const link = within(listed).getByRole('link', { name: 'measurement environment' });
    expect(link).toHaveAttribute('href', `#li-q-${envQ.question_id}`);
    expect(link.closest('li')).toHaveTextContent('for SYN_run_A (not known yet)');
    // a question on another page is named, never linked to nothing
    expect(within(listed).queryByRole('link', { name: 'sample form' })).toBeNull();
    expect(within(listed).getByText(/sample form/).closest('li')).toHaveTextContent(COPY.notOnThisPage);
    expect(within(nearest).getByTestId('li-nearest-recommended')).toHaveTextContent('SERVER-SAID: the file names state a temperature');
    expect(within(nearest).getByText(/Processing QC: its processing QC verdict is fail/)).toBeInTheDocument();
    expect(within(nearest).getByText(/measurement\.series/)).toBeInTheDocument();
    fireEvent.click(link);
    await waitFor(() => expect(screen.getByRole('heading', { name: cardTitle(envQ) })).toHaveFocus());
  });

  it('a covered question links the beamtime question it names, in that question’s words', async () => {
    const coveredQ = question({
      question_id: 'Q-covered001',
      blocking: false,
      tier: 3,
      scope: 'group:g1',
      text: 'What is the environment of group g1?',
      why: `Not blocking: answer the experiment-wide question ${envQ.question_id}. SERVER-SAID rest.`,
      covered_by: envQ.question_id,
      display: display({ covered_by: { question_id: envQ.question_id, text: envQ.text } }),
    });
    stubWith({}, questionsBody([envQ, coveredQ]));
    renderAt(ROUTES.localImportBundle('synthetic-beamtime'));
    const card = await cardOf(coveredQ);
    // the beamtime question is named as its own card names it (on this page: its plain title)
    const link = within(card).getByRole('link', { name: `“${cardTitle(envQ)}”` });
    expect(link).toHaveAttribute('href', `#li-q-${envQ.question_id}`);
    expect(link.closest('.li-why')).toHaveTextContent('Not blocking: answer the experiment-wide question');
    expect(link.closest('.li-why')).toHaveTextContent('SERVER-SAID rest.');
    expect(link.closest('.li-why')).not.toHaveTextContent(envQ.question_id);
  });

  it('the overview’s counts add up, informational and deferred named, and bundle check’s held line is said', async () => {
    vi.stubEnv('VITE_ISAAC_LOCAL_IMPORTS', '1');
    const held = 'SERVER-SAID: This build held 2 value(s) read only from a beamtime-wide notes sentence for review.';
    stubFetchRoutes({
      'GET /api/local-bundles': {
        body: { ...listBody, bundles: [{ ...listBody.bundles[0], check: { status: 'VALID', errors: [], error_count: 0, stale_values: 0,
          statement: 'SERVER-SAID: meets the format.', held_in_memory: 2, held_statement: held } }] },
      },
      'GET /api/local-bundles/synthetic-beamtime/progress': {
        body: { ...progressBody, progress: { ...progressBody.progress,
          questions: { total: 10, blocking: 1, conflicts_affecting_a_record: 2, optional: 3, informational: 4, conflicts_without_a_record_field: 0,
            outside_live_groups: 0, deferred: 1 } } },
      },
    });
    renderAt(ROUTES.localImports);
    expect(await screen.findByText('10. 1 answer blocks a record. 2 disagreements change a record. 3 are optional.')).toBeInTheDocument();
    expect(screen.getByTestId('li-not-counted')).toHaveTextContent(`4 ${COPY.informationalCount}`);
    expect(screen.getByTestId('li-not-counted')).toHaveTextContent(`Of the open questions, 1 ${COPY.deferredCount}.`);
    expect(screen.getByTestId('li-held')).toHaveTextContent(held);
  });
});

describe('polish c8-web: an answered question can be seen and changed, as `decide --question` changes it', () => {
  const AQPATH = `GET ${QPATH}/answered`;
  const answeredEnv: LocalAnsweredQuestion = {
    ...question({
      question_id: 'Q-envdone001',
      text: 'What is the environment (context.environment)?',
      scope: 'group:g1',
      applies_to: { groups: 1, runs: 2, targets: 2 },
      targets: [
        { kind: 'missing_value', id: 'miss-0201' },
        { kind: 'missing_value', id: 'miss-0202' },
      ],
      per_scope_targets: { 'group:g1': ['miss-0201', 'miss-0202'] },
      allowed_values: ['operando', 'in_situ', 'ex_situ'],
      display: display({
        targets_described: 2,
        targets_total: 2,
        scopes: [{ scope: 'group:g1', kind: 'group', group_id: 'g1', label: 'Record group g1', target_count: 2, run_names: ['SYN_run_A', 'SYN_run_B'] }],
        value_rule: { allowed: ['operando', 'in_situ', 'ex_situ'], numeric: false, integer: false, in_schema: true, unit: null },
      }),
    }),
    status: 'answered',
    answered_targets: 2,
    current_answers: [
      { decision: 'correct', value: 'ex_situ', targets: 2, by: 'Synthetic Scientist', decided_utc: '2099-01-02T03:04:05Z', decision_id: 'd-00009' },
    ],
    statement: 'SERVER-SAID: a later answer replaces these.',
  };
  const answeredAbs: LocalAnsweredQuestion = {
    ...absorberQ,
    question_id: 'Q-absdone001',
    text: 'Which is the absorber of these groups?',
    targets: [{ kind: 'record_group', id: 'g1' }, { kind: 'record_group', id: 'g2' }],
    per_scope_targets: { 'group:g1': ['g1'], 'group:g2': ['g2'] },
    display: display({
      answer_kind: 'absorber',
      scopes: [
        { scope: 'group:g1', kind: 'group', group_id: 'g1', label: 'Record group g1', target_count: 1, run_names: ['SYN_run_A'] },
        { scope: 'group:g2', kind: 'group', group_id: 'g2', label: 'Record group g2', target_count: 1, run_names: ['SYN_run_B'] },
      ],
    }),
    status: 'answered',
    answered_targets: 2,
    current_answers: [
      { decision: 'set_absorber', value: null, element: 'Zz', edge: 'K', targets: 1, by: 'Synthetic Scientist', decided_utc: '2099-01-01T00:00:00Z', decision_id: 'd-1' },
      { decision: 'set_absorber', value: null, element: 'Yy', edge: 'L3', targets: 1, by: 'Synthetic Scientist', decided_utc: '2099-01-01T00:05:00Z', decision_id: 'd-2' },
    ],
    statement: 'SERVER-SAID: a later answer replaces these.',
  };
  function answeredBody(qs: LocalAnsweredQuestion[], exposures = 3, version = VERSION_2): ApiLocalAnsweredQuestions {
    return {
      bundle: { ...header, bundle_version: version }, total: qs.length, offset: 0, limit: 200, returned: qs.length,
      omitted_before: 0, omitted_after: 0, questions: qs, exposures_recorded: exposures, identity: 'local_unverified',
      statement: 'SERVER-SAID: a later answer replaces these.',
    };
  }
  function stubWith(extra: Record<string, RouteEntry>) {
    vi.stubEnv('VITE_ISAAC_LOCAL_IMPORTS', '1');
    return stubFetchRoutes({ 'GET /api/local-bundles': { body: listBody }, [`GET ${QPATH}`]: { body: questionsBody([tempQ]) }, ...extra });
  }
  async function openAnswered() {
    const toggle = await screen.findByRole('button', { name: COPY.showAnswered });
    expect(toggle).toHaveAttribute('aria-expanded', 'false');
    fireEvent.click(toggle);
    expect(screen.getByRole('button', { name: COPY.hideAnswered })).toHaveAttribute('aria-expanded', 'true');
    return screen.findByRole('list', { name: COPY.answeredTitle });
  }
  async function answeredCard(q: LocalQuestion) {
    const list = await screen.findByRole('list', { name: COPY.answeredTitle });
    return (await within(list).findByRole('heading', { name: cardTitle(q) })).closest('li') as HTMLElement;
  }

  it('answered questions are read only when asked for, each with its current answers in plain words', async () => {
    const calls = stubWith({ [AQPATH]: { body: answeredBody([answeredEnv, answeredAbs]) } });
    renderAt(ROUTES.localImportBundle('synthetic-beamtime'));
    await screen.findByRole('heading', { name: cardTitle(tempQ) });
    // reading them records exposures, so nothing is asked until the person opens the section
    expect(calls.some((c) => c.startsWith(AQPATH))).toBe(false);
    await openAnswered();
    expect(calls.filter((c) => c.startsWith(AQPATH))).toHaveLength(1);
    const env = await answeredCard(answeredEnv);
    expect(within(env).getByText(COPY.answeredChip, { selector: '.li-chip' })).toBeInTheDocument();
    expect(within(env).getByTestId('li-current-answers')).toHaveTextContent(
      'ex_situ — by Synthetic Scientist, 2099-01-02 03:04 UTC, for 2 values',
    );
    const abs = await answeredCard(answeredAbs);
    const answers = within(abs).getByTestId('li-current-answers');
    expect(answers).toHaveTextContent('2 different answers');
    expect(answers).toHaveTextContent('Element Zz, edge K — by Synthetic Scientist, 2099-01-01 00:00 UTC, for 1 group');
    expect(answers).toHaveTextContent('Element Yy, edge L3');
    // the command is shown as code, not between backticks
    const exposures = screen.getByText(/questions’ suggestions were shown to you/);
    expect(exposures).toHaveTextContent('(3)');
    expect(exposures).toHaveTextContent('as the command line’s isaac bundle show question does');
    expect(within(exposures).getByText('isaac bundle show question', { selector: 'code' })).toBeInTheDocument();
    // the controls are there only once "Change answer" is chosen
    expect(within(env).queryByRole('button', { name: COPY.answer })).toBeNull();
    const change = within(env).getByRole('button', { name: COPY.changeAnswer });
    expect(change).toHaveAttribute('aria-expanded', 'false');
    expect(change).toHaveAttribute('aria-controls');
    fireEvent.click(change);
    expect(within(env).getByRole('button', { name: COPY.keepAnswer })).toHaveAttribute('aria-expanded', 'true');
    expect(within(env).getByRole('button', { name: COPY.answer })).toBeVisible();
  });

  it('a change is always previewed, and written with the version the answered read moved the bundle to', async () => {
    const posts: Record<string, unknown>[] = [];
    const calls = stubWith({
      [AQPATH]: { body: answeredBody([answeredEnv]) },
      [APATH(answeredEnv.question_id)]: (init) => {
        const b = bodyOf(init);
        posts.push(b);
        if (b.dry_run) {
          return { body: {
            dry_run: true, question_id: answeredEnv.question_id, would_record: ['miss-0201', 'miss-0202'], unchanged: [],
            target_ids: ['miss-0201', 'miss-0202'], value: 'in_situ', bundle_version: VERSION_2, statement: 'SERVER-SAID: nothing was written.',
            scopes_total: 1, scopes_whose_files_suggest_otherwise: 0,
            by_scope: [{ scope: 'group:g1', label: 'Record group g1', run_names: ['SYN_run_A', 'SYN_run_B'], run_count: 2,
              target_ids: ['miss-0201', 'miss-0202'], own_suggestions: [], compared: true, differs: false, differing_targets: [] }],
            would_say: "Would record: SERVER-SAID 'in_situ' recorded for 2 runs. Nothing was written.",
          } };
        }
        const r = recordedBody(answeredEnv.question_id, ['miss-0201', 'miss-0202'], 'sha256:' + 'c'.repeat(64));
        return { body: { ...r, result: { ...r.result, statement: "SERVER-SAID: 'in_situ' recorded for 2 runs." } } };
      },
    });
    renderAt(ROUTES.localImportBundle('synthetic-beamtime'));
    fireEvent.change(await screen.findByLabelText(COPY.yourName), { target: { value: 'Synthetic Scientist' } });
    await openAnswered();
    const card = await answeredCard(answeredEnv);
    fireEvent.click(within(card).getByRole('button', { name: COPY.changeAnswer }));
    fireEvent.change(within(card).getByLabelText('Your answer'), { target: { value: 'in_situ' } });
    fireEvent.click(within(card).getByRole('button', { name: COPY.answer }));
    const preview = await within(card).findByRole('group', { name: /This will write one answer to each of these/ });
    expect(within(preview).getByTestId('li-preview-would-say')).toHaveTextContent("Would record: SERVER-SAID 'in_situ' recorded for 2 runs.");
    // one group of two runs, yet previewed; and named with the version the answered read returned (its exposures)
    expect(posts).toEqual([{ decision: 'correct', value: 'in_situ', by: 'Synthetic Scientist', expected_version: VERSION_2, dry_run: true }]);
    fireEvent.click(within(preview).getByRole('button', { name: COPY.previewWrite }));
    expect(await within(card).findByText(/Answered: .*SERVER-SAID: 'in_situ' recorded for 2 runs\./)).toBeInTheDocument();
    expect(posts[1]).toEqual({ decision: 'correct', value: 'in_situ', by: 'Synthetic Scientist', expected_version: VERSION_2, dry_run: false });
    // both lists are read again from the bundle; nothing is marked on the strength of the click
    await waitFor(() => expect(calls.filter((c) => c.startsWith(AQPATH))).toHaveLength(2));
    await waitFor(() => expect(calls.filter((c) => c === `GET ${QPATH}`).length).toBeGreaterThanOrEqual(2));
  });

  it('a repeat of the recorded answer says nothing new would be written, and offers no write', async () => {
    stubWith({
      [AQPATH]: { body: answeredBody([answeredEnv]) },
      [APATH(answeredEnv.question_id)]: { body: {
        dry_run: true, question_id: answeredEnv.question_id, would_record: [], unchanged: ['miss-0201', 'miss-0202'],
        target_ids: ['miss-0201', 'miss-0202'], value: 'ex_situ', bundle_version: VERSION_2, statement: 'SERVER-SAID: nothing was written.',
        scopes_total: 0, scopes_whose_files_suggest_otherwise: 0, by_scope: [],
        would_say: 'Nothing would be recorded: SERVER-SAID already recorded. Nothing was written.',
      } },
    });
    renderAt(ROUTES.localImportBundle('synthetic-beamtime'));
    fireEvent.change(await screen.findByLabelText(COPY.yourName), { target: { value: 'Synthetic Scientist' } });
    await openAnswered();
    const card = await answeredCard(answeredEnv);
    fireEvent.click(within(card).getByRole('button', { name: COPY.changeAnswer }));
    fireEvent.change(within(card).getByLabelText('Your answer'), { target: { value: 'ex_situ' } });
    fireEvent.click(within(card).getByRole('button', { name: COPY.answer }));
    const preview = await within(card).findByRole('group', { name: new RegExp(COPY.previewNothing) });
    expect(within(preview).getByText('2 value(s) already answered the same way, so not written again.')).toBeInTheDocument();
    expect(within(preview).getByTestId('li-preview-would-say')).toHaveTextContent('Nothing would be recorded');
    expect(within(preview).queryByRole('button', { name: COPY.previewWrite })).toBeNull();
    expect(within(preview).getByRole('button', { name: COPY.previewCancel })).toBeInTheDocument();
  });

  it('a whole re-answer of the absorber question names the per-group answers it leaves, before and after writing', async () => {
    const kept = [{ group_id: 'g2', element: 'Yy', edge: 'L3' }];
    stubWith({
      [AQPATH]: { body: answeredBody([answeredAbs]) },
      [APATH(answeredAbs.question_id)]: (init) =>
        bodyOf(init).dry_run
          ? { body: {
              dry_run: true, question_id: answeredAbs.question_id, would_record: ['g1'], unchanged: [], target_ids: ['g1'], value: null,
              bundle_version: VERSION_2, statement: 'SERVER-SAID: nothing was written.', scopes_total: 1, scopes_whose_files_suggest_otherwise: 0,
              by_scope: [{ scope: 'group:g1', label: 'Record group g1', run_names: ['SYN_run_A'], run_count: 1, target_ids: ['g1'],
                own_suggestions: [], compared: false, differs: false, differing_targets: [] }],
              would_say: 'Would record: SERVER-SAID Ww K for 1 group. 1 group(s) answered on their own were left as they are (g2 keeps Yy L3). Nothing was written.',
              kept_per_group_answers: kept,
            } }
          : { body: { ...recordedBody(answeredAbs.question_id, ['g1']), result: { recorded: ['g1'], unchanged: [], batch_id: null,
              statement: 'SERVER-SAID Ww K for 1 group. 1 group(s) answered on their own were left as they are (g2 keeps Yy L3).',
              kept_per_group_answers: kept } } },
    });
    renderAt(ROUTES.localImportBundle('synthetic-beamtime'));
    fireEvent.change(await screen.findByLabelText(COPY.yourName), { target: { value: 'Synthetic Scientist' } });
    await openAnswered();
    const card = await answeredCard(answeredAbs);
    fireEvent.click(within(card).getByRole('button', { name: COPY.changeAnswer }));
    expect(within(card).getByRole('radio', { name: new RegExp(COPY.sameForAll) })).toBeChecked();
    fireEvent.change(within(card).getByLabelText('Element'), { target: { value: 'Ww' } });
    fireEvent.change(within(card).getByLabelText('Edge'), { target: { value: 'K' } });
    fireEvent.click(within(card).getByRole('button', { name: COPY.answer }));
    const preview = await within(card).findByRole('group', { name: /This will write one answer to each of these/ });
    expect(within(preview).getByTestId('li-preview-kept')).toHaveTextContent('group g2 keeps Yy L3');
    fireEvent.click(within(preview).getByRole('button', { name: COPY.previewWrite }));
    expect(await within(card).findByTestId('li-recorded-kept')).toHaveTextContent('group g2 keeps Yy L3');
    expect(within(card).getByText(/Answered: .*g2 keeps Yy L3/)).toBeInTheDocument();
  });

  it('a stale version on a change says nothing was written and reads both lists again', async () => {
    const calls = stubWith({
      [AQPATH]: { body: answeredBody([answeredEnv]) },
      [APATH(answeredEnv.question_id)]: { status: 412, body: { error: 'stale_bundle_version', message: 'SERVER-SAID: stale.', current_version: VERSION } },
    });
    renderAt(ROUTES.localImportBundle('synthetic-beamtime'));
    fireEvent.change(await screen.findByLabelText(COPY.yourName), { target: { value: 'Synthetic Scientist' } });
    await openAnswered();
    const card = await answeredCard(answeredEnv);
    fireEvent.click(within(card).getByRole('button', { name: COPY.changeAnswer }));
    fireEvent.change(within(card).getByLabelText('Your answer'), { target: { value: 'in_situ' } });
    fireEvent.click(within(card).getByRole('button', { name: COPY.answer }));
    expect(await within(card).findByRole('alert')).toHaveTextContent(COPY.staleWrite);
    await waitFor(() => expect(calls.filter((c) => c.startsWith(AQPATH))).toHaveLength(2));
  });

  it('an answer’s words: the absorber per group, the counter and the clock for the whole beamtime, a field named', () => {
    const base = { value: null, targets: 1, by: null, decided_utc: null, decision_id: null };
    expect(currentAnswerText({ ...base, decision: 'set_counter_positions', positions: [2, 3] }, 'naming_counter_positions')).toBe(
      'Positions 2, 3 are run counters — by a name not recorded, date not recorded, for the whole beamtime',
    );
    expect(currentAnswerText({ ...base, decision: 'set_clock_time_zone', value: 'UTC' }, 'clock_time_zone')).toMatch(
      /^The instrument clock was set to UTC — .*for the whole beamtime$/,
    );
    expect(currentAnswerText({ ...base, decision: 'correct', value: 295, field: 'context.temperature_K', targets: 3 }, 'optional_values')).toMatch(
      /^context\.temperature_K: 295 — .*for 3 values$/,
    );
    expect(currentAnswerText({ ...base, decision: 'reject' }, 'confirm_value')).toMatch(/^Rejected: no value goes into the record/);
  });
});

describe('skill rounds 5–7 on the page', () => {
  const startQ = question({
    question_id: 'Q-e54ec10987',
    kind: 'stated_utc_start_times',
    tier: 2,
    blocking: false,
    scope: 'experiment',
    target_field_path: 'timestamps.acquired_start_utc',
    text: 'One answer for the start time of 2 groups. SYNTHETIC full wording, or add --only group:<id> here for one group.',
    applies_to: { groups: 2, runs: 2, targets: 2 },
    targets: [{ kind: 'conflict', id: 'conf-1' }, { kind: 'conflict', id: 'conf-2' }],
    per_scope_targets: { 'group:g1': ['conf-1'], 'group:g2': ['conf-2'] },
    allowed_decisions: ['confirm'],
    largest_file_to_first_scan_s: 42,
    max_file_to_first_scan_s: 600,
    not_reached: [{ group_id: 'g3', question_id: 'Q-g3start0001', reason: 'its files state no UTC instant (no #E line)' }],
    display: display({
      answer_kind: 'start_times',
      settles_many: true,
      text: 'One answer for the start time of 2 groups. SYNTHETIC full wording.',
      scopes: [
        { scope: 'group:g1', kind: 'group', label: 'Record group g1', target_count: 1, run_names: ['SYN_run_A'], group_id: 'g1' },
        { scope: 'group:g2', kind: 'group', label: 'Record group g2', target_count: 1, run_names: ['SYN_run_B'], group_id: 'g2' },
      ],
      suggestions: [
        { who: 'hint', who_label: 'A hint', hint_kind: 'utc_reading', value: '2099-01-01T00:20:00+00:00', relative_path: 'SYN_run_A',
          locator: 'line 2 header #E', quote: '4070908800', model_id: null, field: null, note: null, acceptable: false, confirmed: false },
      ],
      suggestions_total: 1,
    }),
  });
  const groupStartQ = question({
    question_id: 'Q-g1start0001',
    kind: 'resolve_conflict',
    tier: 2,
    blocking: false,
    scope: 'group:g1',
    target_field_path: 'timestamps.acquired_start_utc',
    text: 'SYNTHETIC: the sources disagree about the start of group g1.',
    answered_at_once_by: 'Q-e54ec10987',
    applies_to: { groups: 1, runs: 1, targets: 1 },
    per_scope_targets: { 'group:g1': ['conf-1'] },
    display: display({ answer_kind: 'conflict' }),
  });

  function stubStart(routes: Record<string, RouteEntry> = {}) {
    vi.stubEnv('VITE_ISAAC_LOCAL_IMPORTS', '1');
    return stubFetchRoutes({
      'GET /api/local-bundles': { body: listBody },
      [`GET ${QPATH}`]: { body: questionsBody([startQ, groupStartQ, envQ]) },
      ...routes,
    });
  }

  it('the beamtime start-time question is one card with one action, and each group is answerable under it', async () => {
    stubStart();
    renderAt(ROUTES.localImportBundle('synthetic-beamtime'));
    const title = await screen.findByRole('heading', { name: /^Use the time each file was created as the start time of 2 groups\?$/ });
    const card = title.closest('li') as HTMLElement;
    const c = within(card);
    expect(c.getByText(/first scan began at most 42 s later; a run whose first scan began more than 10 min later is left out/)).toBeInTheDocument();
    expect(within(c.getByTestId('li-start-examples')).getByText('2099-01-01T00:20:00+00:00')).toBeInTheDocument();
    // one primary action, and no scope radio (the per-group questions are the one-group path)
    expect([...card.querySelectorAll('.btn-primary')].filter((b) => !b.closest('.li-nested'))).toHaveLength(1);
    expect(c.getByRole('button', { name: COPY.startTimesUse })).toBeInTheDocument();
    expect(c.queryByRole('radio')).toBeNull();
    // what it does not reach is named, the full wording is kept one click away, without the command-line instruction
    expect(within(c.getByTestId('li-start-not-reached')).getByText(/no #E line/)).toBeInTheDocument();
    expect(c.getByText('One answer for the start time of 2 groups. SYNTHETIC full wording.')).toBeInTheDocument();
    expect(card).not.toHaveTextContent('--only');
    // the per-group question is listed under it (once), and still answers on its own
    const nested = c.getByText(new RegExp(`^${COPY.startTimesEachGroup}`)).closest('details') as HTMLElement;
    const inner = within(nested).getByRole('heading', { name: cardTitle(groupStartQ) }).closest('li') as HTMLElement;
    expect(within(inner).getByRole('button', { name: COPY.answer })).toBeInTheDocument();
    expect(screen.getAllByRole('heading', { name: cardTitle(groupStartQ) })).toHaveLength(1);
  });

  it('the start-time answer is previewed group by group, never said to have "no reading", and written on request', async () => {
    const posts: Record<string, unknown>[] = [];
    stubStart({
      [APATH(startQ.question_id)]: (init) => {
        const body = bodyOf(init);
        posts.push(body);
        if (body.dry_run) {
          return { body: {
            dry_run: true, question_id: startQ.question_id, would_record: ['conf-1', 'conf-2'], unchanged: [],
            target_ids: ['conf-1', 'conf-2'], value: null, bundle_version: VERSION, statement: 'SERVER-SAID: nothing was written.',
            scopes_total: 2, scopes_whose_files_suggest_otherwise: 0, would_say: 'SERVER-SAID: Would record the start time of 2 group(s).',
            by_scope: startQ.display.scopes.map((sc) => ({ scope: sc.scope, label: sc.label, run_names: sc.run_names, run_count: 1,
              target_ids: startQ.per_scope_targets[sc.scope], own_suggestions: [], compared: false, differs: false, differing_targets: [] })),
          } };
        }
        return { body: { ...recordedBody(startQ.question_id, []), result: { statement: 'SERVER-SAID: Recorded the start time of 2 group(s).' } } };
      },
    });
    renderAt(ROUTES.localImportBundle('synthetic-beamtime'));
    fireEvent.change(await screen.findByLabelText(COPY.yourName), { target: { value: 'Synthetic Scientist' } });
    fireEvent.click(await screen.findByRole('button', { name: COPY.startTimesUse }));
    const write = await screen.findByRole('button', { name: COPY.previewWrite });
    const box = write.closest('.li-preview, [tabindex]') as HTMLElement;
    expect(posts[0]).toMatchObject({ decision: 'confirm', dry_run: true, expected_version: VERSION });
    expect(posts[0]).not.toHaveProperty('only');
    expect(box).not.toHaveTextContent('Record group');
    expect(box).toHaveTextContent('SYN_run_A');
    expect(box).toHaveTextContent('SYN_run_B');
    expect(box).not.toHaveTextContent(COPY.previewNoReading);
    expect(box).not.toHaveTextContent('Value:');
    fireEvent.click(write);
    await waitFor(() => expect(posts).toHaveLength(2));
    expect(posts[1]).toMatchObject({ decision: 'confirm', expected_version: VERSION });
    expect(posts[1]).not.toHaveProperty('dry_run', true);
  });

  it('progress says the groups that cannot export once, lists unmatched Athena merges, and states validation compactly', async () => {
    vi.stubEnv('VITE_ISAAC_LOCAL_IMPORTS', '1');
    stubFetchRoutes({
      'GET /api/local-bundles': { body: listBody },
      'GET /api/local-bundles/synthetic-beamtime/progress': {
        body: { ...progressBody, progress: { ...progressBody.progress,
          cannot_export: { total: 1, live_groups: 2, by_reason: { no_scans: 1 },
            statement: 'SERVER-SAID: 1 of the 2 live group(s) cannot become a record as they stand (no_scans for 1).' },
          athena_merges: { total: 3, statement: 'SERVER-SAID: merges that match no group.', items: [
            { athena_label: 'SYN merge 200mV', projects: ['SYN.prj'], near_groups: [{ group_id: 'g1', group_name: 'SYN_group_g1' }], groups_in_project: ['g1'] },
          ] },
          last_validation: { statement: 'SERVER-SAID: last validate.', reports: [
            { group_id: 'g1', verdict: 'incomplete', missing_required: ['sample.sample_form'], written_utc: '2099-01-01T00:00:00Z', older_than_bundle: true },
            { group_id: 'g2', verdict: 'incomplete', missing_required: ['sample.sample_form'], written_utc: '2099-01-01T00:00:00Z', older_than_bundle: false },
            { group_id: 'g3', verdict: 'exportable', missing_required: [], written_utc: '2099-01-01T00:00:00Z', older_than_bundle: false },
            // review of PR 342, finding 7: validation passed, and the local completeness gate holds it
            { group_id: 'g4', verdict: 'exportable', export_verdict: 'held_by_record_completeness', missing_required: [],
              record_completeness: { gate: 'isaac.local.record_completeness.v1', ready: false, held_by: ['indistinguishable_from_another_record'] },
              written_utc: '2099-01-01T00:00:00Z', older_than_bundle: false },
          ] },
          group_names: { g1: 'SYN_run_A', g2: 'SYN_run_B', g3: 'SYN_run_C', g4: 'SYN_run_D' },
        } },
      },
    });
    renderAt(ROUTES.localImports);
    // a plain sentence per reason first; the server's own sentence (with its reason code) is behind Details
    const cannot = await screen.findByTestId('li-cannot-export');
    expect(cannot).toHaveTextContent(/^1 group has no scans\./);
    expect(within(cannot).getByText(COPY.details, { selector: 'summary' })).toBeInTheDocument();
    expect(cannot).toHaveTextContent(/1 of the 2 live group\(s\) cannot become a record/);
    const merges = screen.getByTestId('li-athena-merges');
    expect(merges).toHaveTextContent(`${COPY.athenaMergesTitle} (3)`);
    expect(merges).toHaveTextContent('SYN merge 200mV');
    // named from the page's one set of unique names (group_names), as every other surface is (2026-11-17 review)
    expect(merges).toHaveTextContent('near: SYN_run_A (a hint, not a match)');
    expect(merges).toHaveTextContent('Showing 1 of 3.');
    expect(within(merges).queryByRole('button')).toBeNull(); // read-only
    // the counts once; the two groups that share a verdict and a missing set are one row
    const validation = screen.getByTestId('li-last-validation');
    expect(within(validation).getByText(`${COPY.lastValidation}: 2 incomplete, 1 exportable, 1 held by record completeness`)).toBeInTheDocument();
    expect(within(validation).getAllByRole('listitem')).toHaveLength(3);
    expect(validation).toHaveTextContent('2 groups: SYN_run_A, SYN_run_B');
    expect(validation).toHaveTextContent('1 of 4 reports are older than the bundle');
  });
});

describe('plain words on the questions page (2026-11-17, owner: “reads like an engineer wrote it”)', () => {
  const sampleQ = (id: string, partition: string, said: string) =>
    question({
      question_id: id,
      target_field_path: 'sample.sample_form',
      partition,
      text: `What is the sample form (sample.sample_form)? No source in this import states it. Applies to 3 group(s) with the same sample reading (${said}, as the files write it) — answer once, or per group.`,
      applies_to: { groups: 3, runs: 3, targets: 3 },
    });
  const zz1 = sampleQ('Q-sample0001', 'sample={"sample_name": "zz1", "sample_or_electrode_number": "06"}', "sample name 'ZZ1', sample or electrode number '06'");
  const zz2 = sampleQ('Q-sample0002', 'sample={"sample_name": "zz2"}', "sample name 'ZZ2'");

  function stubPage(qs: LocalQuestion[], over: Partial<ApiLocalQuestions> = {}) {
    vi.stubEnv('VITE_ISAAC_LOCAL_IMPORTS', '1');
    stubFetchRoutes({
      'GET /api/local-bundles': { body: listBody },
      [`GET ${QPATH}`]: { body: { ...questionsBody(qs), ...over } },
    });
  }

  it('leads with one plain count line and a plain check line; the tier-3 counts and the rules id are behind Details', async () => {
    const body = questionsBody([envQ]);
    stubPage([envQ], {
      counts: { ...body.counts, blocking: 110, optional: 485, informational: 361, conflicts_without_a_record_field: 189 },
      blocking_basis: { schema: 'local_export_target', source: 'SERVER-SAID source', commit: null },
    });
    renderAt(ROUTES.localImportBundle('synthetic-beamtime'));
    expect(await screen.findByTestId('li-count-line')).toHaveTextContent('110 answers block a record. 485 are optional.');
    const more = screen.getByTestId('li-not-counted');
    expect(more.tagName).toBe('DETAILS');
    expect(more).not.toHaveAttribute('open');
    expect(more).toHaveTextContent(`189 ${COPY.conflictsWithoutField}`);
    expect(more).toHaveTextContent(`361 ${COPY.informationalCount}`);
    expect(screen.getByText(new RegExp(COPY.checkedAgainst.replace('.', '\\.')))).toBeInTheDocument();
    // the rules' internal name is only inside the closed disclosure
    const code = screen.getByText('local_export_target');
    expect(code.closest('details')).not.toBeNull();
    expect(code.closest('details')).not.toHaveAttribute('open');
  });

  it('a question is asked in plain words; its field path and the full server wording are behind Details', async () => {
    stubPage([envQ]);
    renderAt(ROUTES.localImportBundle('synthetic-beamtime'));
    const heading = await screen.findByRole('heading', { name: 'Was this done operando, in situ or ex situ? None of your files say.' });
    const card = heading.closest('li') as HTMLElement;
    const details = within(card).getByTestId('li-question-details');
    expect(details.tagName).toBe('DETAILS');
    expect(details).not.toHaveAttribute('open');
    expect(details).toHaveTextContent('context.environment');
    expect(details).toHaveTextContent(envQ.text);
    expect(details).toHaveTextContent('WHY-SAID-BY-SERVER');
    // nothing outside Details names the field path
    const outside = Array.from(card.querySelectorAll('code')).filter((c) => !c.closest('details'));
    expect(outside.map((c) => c.textContent)).not.toContain('context.environment');
  });

  it('defer and reject are explained once for the page, not on every card', async () => {
    stubPage([envQ, tempQ]);
    renderAt(ROUTES.localImportBundle('synthetic-beamtime'));
    const hint = await screen.findByTestId('li-decisions-hint');
    expect(hint).toHaveTextContent('“I don’t know” means: I don’t know yet; it stays open.');
    expect(hint).toHaveTextContent('“Reject” means: Nothing goes in this field.');
    expect(screen.getAllByText(/it stays open\./)).toHaveLength(1);
    for (const b of screen.getAllByRole('button', { name: COPY.defer })) expect(b).toHaveAttribute('aria-describedby', 'li-defer-hint');
    for (const b of screen.getAllByRole('button', { name: COPY.reject })) expect(b).toHaveAttribute('aria-describedby', 'li-reject-hint');
  });

  it('the same question asked per sample is one card with a row per sample, each answered as its own question', async () => {
    const posts: Record<string, unknown>[] = [];
    vi.stubEnv('VITE_ISAAC_LOCAL_IMPORTS', '1');
    stubFetchRoutes({
      'GET /api/local-bundles': { body: listBody },
      [`GET ${QPATH}`]: { body: questionsBody([zz1, zz2]) },
      [APATH(zz2.question_id)]: (init) => {
        posts.push(bodyOf(init));
        return { body: recordedBody(zz2.question_id, ['miss-zz2']) };
      },
    });
    renderAt(ROUTES.localImportBundle('synthetic-beamtime'));
    const title = await screen.findByRole('heading', { level: 4, name: 'What form was the sample in? None of your files say.' });
    const card = title.closest('li') as HTMLElement;
    expect(card).toHaveAttribute('data-testid', 'li-repeated');
    expect(card).toHaveTextContent('Asked once for each sample: 2 samples.');
    expect(screen.getAllByTestId('li-repeated')).toHaveLength(1);
    // each row is titled by its sample, in the files' own spelling
    const row1 = within(card).getByRole('heading', { level: 5, name: 'Sample ZZ1, no. 06' }).closest('li') as HTMLElement;
    const row2 = within(card).getByRole('heading', { level: 5, name: 'Sample ZZ2' }).closest('li') as HTMLElement;
    expect(row1.id).toBe(questionCardId(zz1.question_id));
    expect(row2.id).toBe(questionCardId(zz2.question_id));
    // a row answers its own question, through the same path as any card
    fireEvent.change(screen.getByLabelText(COPY.yourName), { target: { value: 'Synthetic Scientist' } });
    fireEvent.change(within(row2).getByLabelText('Your answer'), { target: { value: 'SYN powder' } });
    fireEvent.click(within(row2).getByRole('button', { name: COPY.answer }));
    await waitFor(() => expect(posts).toHaveLength(1));
    expect(posts[0]).toMatchObject({ decision: 'correct', value: 'SYN powder', by: 'Synthetic Scientist' });
  });

  it('the counter question asks about the number in plain words, with an example from the files', async () => {
    const one = question({
      ...counterQ,
      positions: [1],
      text: 'In this beamtime, is the 1st token of the file names a run counter? (e.g. the 1st token: [03]_01_SYN_acid_060mV (no two names here differ only there)). If none of the open positions is a counter, say so with set_not_counter_positions: grouping is unchanged.',
    });
    stubPage([one]);
    renderAt(ROUTES.localImportBundle('synthetic-beamtime'));
    const heading = await screen.findByRole('heading', { name: 'Is the first number in these file names a repeat counter?' });
    const card = heading.closest('li') as HTMLElement;
    expect(within(card).getByTestId('li-counter-example')).toHaveTextContent('For example: 03_01_SYN_acid_060mV (the number asked about is 03).');
    expect(within(card).getByRole('button', { name: COPY.counterYes })).toBeInTheDocument();
    expect(within(card).getByRole('button', { name: COPY.counterNo })).toBeInTheDocument();
    // the decision's name is only in the full wording, behind Details
    for (const el of within(card).getAllByText(/set_not_counter_positions/)) expect(el.closest('details')).not.toBeNull();
  });

  it('names groups by the name the server sends, never by their id', async () => {
    stubPage([envQ], { group_names: { g1: 'SYN_sample_A_1p2V', g2: 'SYN_sample_B_1p2V' } });
    renderAt(ROUTES.localImportBundle('synthetic-beamtime'));
    await screen.findByLabelText(COPY.yourName);
    const card = (await screen.findByRole('heading', { name: cardTitle(envQ) })).closest('li') as HTMLElement;
    fireEvent.click(within(card).getByRole('radio', { name: COPY.thisGroupOnly }));
    const options = within(within(card).getByRole('combobox', { name: 'Which group' })).getAllByRole('option').map((o) => o.textContent);
    expect(options).toContain('SYN_sample_A_1p2V');
    expect(options).toContain('SYN_sample_B_1p2V');
    expect(options.join(' ')).not.toMatch(/Record group|\bg1\b/);
  });

  // --- 2026-11-17 review fixes -----------------------------------------------------------------

  const unrecordedQ = question({
    ...envQ,
    question_id: 'Q-unrec00001',
    target_field_path: 'sample.sample_form',
    partition: 'sample=unrecorded',
    allowed_values: null,
    text:
      'What is the sample form (sample.sample_form)? No source in this import states it. Applies to 5 group(s) that record no ' +
      'sample reading — answer once ONLY if they are all the same sample; otherwise answer per group (--only group:<id>).',
    display: { ...envQ.display, suggestions_differ: false, value_rule: null },
  });

  it('groups whose files name no sample: the warning is beside the title, and no scope is chosen for the person (review 1)', async () => {
    const posts: Record<string, unknown>[] = [];
    vi.stubEnv('VITE_ISAAC_LOCAL_IMPORTS', '1');
    stubFetchRoutes({
      'GET /api/local-bundles': { body: listBody },
      [`GET ${QPATH}`]: { body: questionsBody([unrecordedQ]) },
      [APATH(unrecordedQ.question_id)]: (init) => {
        posts.push(bodyOf(init));
        return { body: recordedBody(unrecordedQ.question_id, ['miss-0001']) };
      },
    });
    renderAt(ROUTES.localImportBundle('synthetic-beamtime'));
    const heading = await screen.findByRole('heading', { name: 'What form was the sample in? None of your files say.' });
    const card = heading.closest('li') as HTMLElement;
    const warning = within(card).getByTestId('li-question-warning');
    expect(warning).toHaveTextContent('may be different samples');
    expect(warning).toHaveTextContent('only if they are all the same sample. Otherwise answer each group on its own.');
    expect(warning.closest('details')).toBeNull();
    // "Same for all of these groups" is not pre-selected: one value is never written to groups that may differ
    const radios = within(card).getAllByRole('radio');
    expect(radios.length).toBeGreaterThan(1);
    for (const r of radios) expect(r).not.toBeChecked();
    fireEvent.change(screen.getByLabelText(COPY.yourName), { target: { value: 'Synthetic Scientist' } });
    fireEvent.change(within(card).getByLabelText('Your answer'), { target: { value: 'SYN powder' } });
    fireEvent.click(within(card).getByRole('button', { name: COPY.answer }));
    // the reason said is this card's own: never "the groups' own files suggest different values" (re-review 2)
    expect(await within(card).findByText(COPY.chooseScopeUnrecorded)).toBeInTheDocument();
    expect(within(card).queryByText(COPY.chooseScope)).toBeNull();
    expect(posts).toHaveLength(0);
  });

  it('asked again and answers that differ are said beside the title, not behind Details (review 1)', async () => {
    const againQ = question({
      ...envQ,
      question_id: 'Q-again00001',
      answers_differ: true,
      asked_again: [{ answered: 'SYN_word', target: { kind: 'missing_value', id: 'miss-0001' }, reason: 'not one of the allowed values' }],
      display: { ...envQ.display, suggestions_differ: false },
    });
    stubPage([againQ]);
    renderAt(ROUTES.localImportBundle('synthetic-beamtime'));
    const heading = await screen.findByRole('heading', { name: cardTitle(againQ) });
    const card = heading.closest('li') as HTMLElement;
    const warnings = within(card).getAllByTestId('li-question-warning');
    expect(warnings.map((w) => w.textContent)).toEqual([
      'Answers already given for this field in other groups differ. Answer each group on its own, unless they really are all the same.',
      'Asked again: 1 answer already given here cannot go into the record: “SYN_word” (not one of the allowed values). Answer again with a value the record can take.',
    ]);
    for (const w of warnings) expect(w.closest('details')).toBeNull();
    for (const r of within(card).getAllByRole('radio')) expect(r).not.toBeChecked();
    // Answer without a scope says why no scope was chosen: the answers differ, not the files (re-review 2)
    fireEvent.change(screen.getByLabelText(COPY.yourName), { target: { value: 'Synthetic Scientist' } });
    fireEvent.change(within(card).getByLabelText('Your answer'), { target: { value: 'in_situ' } });
    fireEvent.click(within(card).getByRole('button', { name: COPY.answer }));
    expect(await within(card).findByText(COPY.chooseScopeAnswersDiffer)).toBeInTheDocument();
    expect(within(card).queryByText(COPY.chooseScope)).toBeNull();
  });

  it('a start time asked again after the clock’s zone changed is never asked to confirm, and says why beside the title (re-review 1)', async () => {
    const zoneAgainQ = question({
      question_id: 'Q-zoneagain1', kind: 'confirm_value', blocking: false, tier: 3, scope: 'group:g1',
      target_field_path: 'timestamps.acquired_start_utc', reason: 'clock_zone_changed_after_confirmation',
      text: 'The instrument clock’s time zone changed after start time cand-1 was confirmed, so that confirmation no longer counts, and under the zone now recorded its local time is not a single instant (ambiguous or nonexistent): there is nothing to confirm. Correct it with the UTC start.',
      applies_to: { groups: 1, runs: 1, targets: 1 }, targets: [{ kind: 'candidate', id: 'cand-1' }],
      per_scope_targets: { 'group:g1': ['cand-1'] },
      display: display({ answer_kind: 'confirm_value', targets_without_a_value: 1,
        scopes: [{ scope: 'group:g1', kind: 'group', group_id: 'g1', label: 'Record group g1', target_count: 1, run_names: ['SYN_run_A'] }] }),
    });
    stubPage([zoneAgainQ]);
    renderAt(ROUTES.localImportBundle('synthetic-beamtime'));
    const heading = await screen.findByRole('heading', { name: /^When did the measurement start\? .*nothing to confirm\. Give it in UTC\.$/ });
    const card = heading.closest('li') as HTMLElement;
    const warning = within(card).getByTestId('li-question-warning');
    expect(warning).toHaveTextContent('time zone was changed after this was confirmed, so that confirmation no longer counts');
    // on the card itself, not behind its Details (an optional question's section may itself be a disclosure)
    expect(warning.closest('li')).toBe(card);
    expect(warning.closest('[data-testid="li-question-details"]')).toBeNull();
  });

  it('a merged card of disagreements counts groups, not questions, and each row is its own question (review 3)', async () => {
    const posts: { id: string; body: Record<string, unknown> }[] = [];
    const scopeOf = (g: string, run: string) => ({ scope: `group:${g}`, kind: 'group' as const, group_id: g, label: `Record group ${g}`, target_count: 1, run_names: [run] });
    const cf = (id: string, g: string, run: string, subject: string | null, readings: string[]) =>
      question({
        question_id: id, kind: 'resolve_conflict', tier: 2, blocking: false, scope: `group:${g}`, target_field_path: 'system.technique',
        text: `SYNTHETIC: the sources disagree (field_disagreement, ${subject ?? 'system.technique'}).`,
        applies_to: { groups: 1, runs: 1, targets: 1 }, targets: [{ kind: 'conflict', id: `conf-${id}` }],
        per_scope_targets: { [`group:${g}`]: [`conf-${id}`] },
        display: display({ answer_kind: 'conflict', scopes: [scopeOf(g, run)],
          conflict: { conflict_id: `conf-${id}`, kind: 'field_disagreement', subject, readings } }),
      });
    const qs = [cf('Q-cf1', 'g1', 'SYN_run_A', 'SYN header line', ['SYN-XAS', 'SYN-XES']),
      cf('Q-cf2', 'g1', 'SYN_run_A', 'SYN file name', ['SYN-XAS', 'SYN-RIXS']), cf('Q-cf3', 'g2', 'SYN_run_B', null, ['a', 'b'])];
    vi.stubEnv('VITE_ISAAC_LOCAL_IMPORTS', '1');
    stubFetchRoutes({
      'GET /api/local-bundles': { body: listBody },
      [`GET ${QPATH}`]: { body: { ...questionsBody(qs), group_names: { g1: 'SYN_run_A', g2: 'SYN_run_B' } } },
      ...Object.fromEntries(qs.map((x) => [APATH(x.question_id), (init?: RequestInit) => {
        posts.push({ id: x.question_id, body: bodyOf(init) });
        return { body: recordedBody(x.question_id, [`conf-${x.question_id}`]) };
      }])),
    });
    renderAt(ROUTES.localImportBundle('synthetic-beamtime'));
    const title = await screen.findByRole('heading', { level: 4, name: 'Your files disagree about the technique. Which is right?' });
    const card = title.closest('li') as HTMLElement;
    expect(within(card).getByTestId('li-repeated-count')).toHaveTextContent('Asked once for each group: 2 groups, 3 questions. Answer each one below.');
    const rows = ['SYN_run_A: SYN header line', 'SYN_run_A: SYN file name', 'SYN_run_B'].map(
      (name) => within(card).getByRole('heading', { level: 5, name }).closest('li') as HTMLElement,
    );
    expect(rows.map((r) => r.id)).toEqual(qs.map((x) => questionCardId(x.question_id)));
    // the merged card's list item carries no label of its own: its heading names it
    expect(card).not.toHaveAttribute('aria-labelledby');
    fireEvent.change(screen.getByLabelText(COPY.yourName), { target: { value: 'Synthetic Scientist' } });
    fireEvent.change(within(rows[1]).getByLabelText('Or another value'), { target: { value: 'SYN-HERFD' } });
    fireEvent.click(within(rows[1]).getByRole('button', { name: COPY.answer }));
    await waitFor(() => expect(posts).toHaveLength(1));
    expect(posts[0].id).toBe('Q-cf2');
  });

  it('each Details names what it holds details of, for a screen reader (review 8)', async () => {
    stubPage([envQ, tempQ]);
    renderAt(ROUTES.localImportBundle('synthetic-beamtime'));
    await screen.findByRole('heading', { name: cardTitle(envQ) });
    const summaries = Array.from(document.querySelectorAll('[data-testid="li-question-details"] > summary'));
    expect(summaries.length).toBeGreaterThanOrEqual(2);
    const said = summaries.map((x) => x.textContent);
    expect(said).toContain(`${COPY.details}: ${cardTitle(envQ)}`);
    expect(said).toContain(`${COPY.details}: ${cardTitle(tempQ)}`);
    expect(new Set(said).size).toBe(said.length);
    // the visible word stays "Details": the context is for a screen reader only
    for (const x of summaries) expect(x.querySelector('.sr-only')).not.toBeNull();
  });
});

describe('earlier answers (the answer memory, on by default): a hint with "Use this", never a value', () => {
  const EARLIER_PELLET = {
    field: 'sample.sample_form', value: 'pellet', entry_id: 'am-syn00000001', by: 'SYN Angel', date: '17 Nov 2099',
    beamtime: 'SYN_2099_beamtime_A', matched_on: 'same sample syn1', disagrees: false,
    said: 'Earlier answer: pellet — SYN Angel, 17 Nov 2099, beamtime SYN_2099_beamtime_A (same sample syn1)',
  };
  const EARLIER_POWDER = {
    ...EARLIER_PELLET, value: 'powder', entry_id: 'am-syn00000002', by: 'SYN Bob', beamtime: 'SYN_2099_beamtime_C',
    said: 'Earlier answer: powder — SYN Bob, 3 Oct 2099, beamtime SYN_2099_beamtime_C (same sample syn1)',
  };
  function formQ(earlier: (typeof EARLIER_PELLET)[]): LocalQuestion {
    return question({
      question_id: 'Q-form000001',
      scope: 'group:g1',
      target_field_path: 'sample.sample_form',
      text: 'What is the sample form (sample.sample_form)?',
      targets: [{ kind: 'missing_value', id: 'miss-0300' }],
      per_scope_targets: { 'group:g1': ['miss-0300'] },
      allowed_values: ['pellet', 'powder', 'film'],
      display: display({
        targets_described: 1,
        targets_total: 1,
        scopes: [{ scope: 'group:g1', kind: 'group', group_id: 'g1', label: 'Record group g1', target_count: 1, run_names: ['SYN_run_A'] }],
        value_rule: { allowed: ['pellet', 'powder', 'film'], numeric: false, integer: false, in_schema: true, unit: null },
        ...(earlier.length > 0
          ? { earlier_answers: earlier.map((e) => ({ ...e, disagrees: earlier.length > 1 })), earlier_answers_statement: 'SERVER-SAID' }
          : {}),
      }),
    });
  }
  function stubWith(q: LocalQuestion, posts: Record<string, unknown>[]) {
    vi.stubEnv('VITE_ISAAC_LOCAL_IMPORTS', '1');
    return stubFetchRoutes({
      'GET /api/local-bundles': { body: listBody },
      [`GET ${QPATH}`]: { body: questionsBody([q]) },
      [APATH(q.question_id)]: (init) => {
        posts.push(bodyOf(init));
        return { body: recordedBody(q.question_id, ['miss-0300']) };
      },
    });
  }
  async function cardOf(q: LocalQuestion) {
    await screen.findAllByRole('heading', { name: cardTitle(q) });
    return document.getElementById(questionCardId(q.question_id)) as HTMLElement;
  }

  it('shows the earlier answer in plain words; "Use this" fills the box and sends nothing', async () => {
    const posts: Record<string, unknown>[] = [];
    const q = formQ([EARLIER_PELLET]);
    const calls = stubWith(q, posts);
    renderAt(ROUTES.localImportBundle('synthetic-beamtime'));
    const card = await cardOf(q);
    const block = within(card).getByTestId('li-earlier-answers');
    expect(block).toHaveTextContent(COPY.earlierHeading);
    expect(block).toHaveTextContent(EARLIER_PELLET.said);
    expect(block).toHaveTextContent(COPY.earlierNote);
    expect(within(block).queryByTestId('li-earlier-disagree')).toBeNull();
    const box = within(card).getByLabelText('Your answer') as HTMLSelectElement;
    expect(box.value).toBe('');
    fireEvent.change(screen.getByLabelText(COPY.yourName), { target: { value: 'Synthetic Scientist' } });
    const before = calls.length;
    fireEvent.click(within(block).getByRole('button', { name: `${COPY.earlierUse}: pellet` }));
    // the box holds the earlier value; nothing was sent and nothing was recorded
    expect(box.value).toBe('pellet');
    expect(within(card).getByTestId('li-card-status')).toHaveTextContent(COPY.earlierFilled);
    expect(calls.slice(before).some((c) => c.startsWith('POST'))).toBe(false);
    expect(posts).toHaveLength(0);
    // the person answers: a normal `correct`, by them, saying it was confirmed from the earlier answer
    fireEvent.click(within(card).getByRole('button', { name: COPY.answer }));
    await waitFor(() => expect(posts).toHaveLength(1));
    expect(posts[0]).toEqual({
      decision: 'correct', value: 'pellet', by: 'Synthetic Scientist', expected_version: VERSION,
      from_earlier_answer: 'am-syn00000001', dry_run: false,
    });
  });

  it('an edited value is the person’s own: no earlier-answer provenance is sent', async () => {
    const posts: Record<string, unknown>[] = [];
    const q = formQ([EARLIER_PELLET]);
    stubWith(q, posts);
    renderAt(ROUTES.localImportBundle('synthetic-beamtime'));
    const card = await cardOf(q);
    fireEvent.change(screen.getByLabelText(COPY.yourName), { target: { value: 'Synthetic Scientist' } });
    fireEvent.click(within(card).getByRole('button', { name: `${COPY.earlierUse}: pellet` }));
    fireEvent.change(within(card).getByLabelText('Your answer'), { target: { value: 'film' } });
    fireEvent.click(within(card).getByRole('button', { name: COPY.answer }));
    await waitFor(() => expect(posts).toHaveLength(1));
    expect(posts[0]).toEqual({ decision: 'correct', value: 'film', by: 'Synthetic Scientist', expected_version: VERSION, dry_run: false });
  });

  it('disagreeing earlier answers are all shown, said to disagree, and none is chosen', async () => {
    const posts: Record<string, unknown>[] = [];
    const q = formQ([EARLIER_PELLET, EARLIER_POWDER]);
    stubWith(q, posts);
    renderAt(ROUTES.localImportBundle('synthetic-beamtime'));
    const card = await cardOf(q);
    const block = within(card).getByTestId('li-earlier-answers');
    expect(block).toHaveTextContent(EARLIER_PELLET.said);
    expect(block).toHaveTextContent(EARLIER_POWDER.said);
    expect(within(block).getByTestId('li-earlier-disagree')).toHaveTextContent('different answers for the sample form');
    expect(within(block).getAllByRole('button', { name: new RegExp(`^${COPY.earlierUse}:`) })).toHaveLength(2);
    expect((within(card).getByLabelText('Your answer') as HTMLSelectElement).value).toBe('');
    expect(posts).toHaveLength(0);
  });

  it('a question without earlier answers shows no earlier-answer block', async () => {
    const q = formQ([]);
    stubWith(q, []);
    renderAt(ROUTES.localImportBundle('synthetic-beamtime'));
    const card = await cardOf(q);
    expect(within(card).queryByTestId('li-earlier-answers')).toBeNull();
  });
});

describe('beamtime context under a question: quotes, values and images, each with its source, never an answer', () => {
  const CONTEXT: NonNullable<LocalQuestion['context']> = [
    { kind: 'quote', label: 'The logbook on the electrolyte', source: 'an AI reading of the files (not file evidence)',
      origin: 'ai_reading', path: 'SYN_2099 logbook.txt', locator: 'line 59', quote: 'SYNTHETIC fill the cell with 0.1 M ZZOH' },
    { kind: 'values', label: 'What each run’s files state', source: "ISAAC's parser, from the file names and scan headers",
      columns: ['Run', 'Potential (from the name)', 'Scan files'],
      rows: [['SYN_01_ZZ1_100mV', "'100mV' (read as 0.1 V)", '2'], ['SYN_02_ZZ1_200mV', "'200mV' (read as 0.2 V)", '2']],
      rows_total: 9 },
    { kind: 'plot', label: "ISAAC's merged curve for SYN_01_ZZ1_100mV", source: "ISAAC's processing (a draft protocol)",
      path: 'processing/rg-syn/r-syn/plot.png', base: 'bundle', group_id: 'rg-syn',
      alt: 'Processing plot of the merged XAS curve for SYN_01_ZZ1_100mV.' },
    { kind: 'image', label: "An image from the beamtime's documents", source: 'an image file in the imported folder',
      path: 'photos/SYN_cell.png', base: 'source', alt: 'Image from photos/SYN_cell.png.' },
    { kind: 'table_row', label: "The logbook's step table, for SYN_01_ZZ1_100mV", source: "ISAAC's parser",
      path: 'SYN_2099 logbook.txt', locator: 'line 19 table 0 row 1 column `File Number`', cells: { 'File Number': '01' } },
    { kind: 'example_files', label: 'Some of the file names', source: "the imported folder's file names",
      names: ['SYN_01_ZZ1_100mV', 'SYN_02_ZZ1_200mV'], total: 9 },
  ];
  function ctxQ(context?: LocalQuestion['context']): LocalQuestion {
    return question({ question_id: 'Q-ctx0000001', scope: 'experiment', ...(context ? { context } : {}) });
  }
  function stubWith(q: LocalQuestion, body: ApiLocalQuestions = questionsBody([q]), blob = new Blob(['SYN'], { type: 'image/png' })) {
    vi.stubEnv('VITE_ISAAC_LOCAL_IMPORTS', '1');
    const calls = stubFetchRoutes({
      'GET /api/local-bundles': { body: listBody },
      [`GET ${QPATH}`]: { body },
    });
    const inner = globalThis.fetch;
    const files: { url: string; headers: Record<string, string> }[] = [];
    vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === 'string' ? input : input instanceof URL ? input.href : input.url;
      if (url.includes('/file?')) {
        files.push({ url, headers: (init?.headers ?? {}) as Record<string, string> });
        return { ok: true, status: 200, headers: { get: () => null }, blob: async () => blob } as unknown as Response;
      }
      return inner(input, init);
    }));
    vi.stubGlobal('URL', Object.assign(URL, { createObjectURL: vi.fn(() => 'blob:syn-plot'), revokeObjectURL: vi.fn() }));
    return { calls, files };
  }
  async function cardOf(q: LocalQuestion) {
    await screen.findAllByRole('heading', { name: cardTitle(q) });
    return document.getElementById(questionCardId(q.question_id)) as HTMLElement;
  }

  it('quotes say their file and line, values are a table, and every item says where it came from', async () => {
    const q = ctxQ(CONTEXT);
    stubWith(q);
    renderAt(ROUTES.localImportBundle('synthetic-beamtime'));
    const card = await cardOf(q);
    const block = within(card).getByTestId('li-context');
    expect(within(block).getByRole('heading', { name: COPY.contextHeading })).toBeInTheDocument();
    expect(block).toHaveTextContent(COPY.contextNote);
    const quote = within(block).getByTestId('li-context-quote');
    expect(quote).toHaveTextContent('SYNTHETIC fill the cell with 0.1 M ZZOH');
    expect(quote).toHaveTextContent('SYN_2099 logbook.txt, line 59');
    expect(quote).toHaveTextContent('From an AI reading of the files (not file evidence).');
    const table = within(block).getByRole('table', { name: 'What each run’s files state' });
    expect(within(table).getAllByRole('columnheader').map((h) => h.textContent)).toEqual(['Run', 'Potential (from the name)', 'Scan files']);
    expect(within(table).getByRole('rowheader', { name: 'SYN_01_ZZ1_100mV' })).toBeInTheDocument();
    expect(within(block).getByTestId('li-context-values')).toHaveTextContent('Showing 2 of 9.');
    expect(within(block).getByTestId('li-context-table_row')).toHaveTextContent('File Number');
    expect(within(block).getByTestId('li-context-example_files')).toHaveTextContent('SYN_02_ZZ1_200mV');
    // the context fills no answer: the answer box is still empty
    expect(within(card).queryByDisplayValue('in_situ')).toBeNull();
  });

  it('a plot is fetched with the local header and shown with its alt text; a beamtime-folder image is only named', async () => {
    const q = ctxQ(CONTEXT);
    const { files } = stubWith(q);
    renderAt(ROUTES.localImportBundle('synthetic-beamtime'));
    const card = await cardOf(q);
    const img = await within(card).findByRole('img', { name: 'Processing plot of the merged XAS curve for SYN_01_ZZ1_100mV.' });
    expect(img).toHaveAttribute('src', 'blob:syn-plot');
    expect(files).toHaveLength(1);
    expect(files[0].url).toContain('/api/local-bundles/synthetic-beamtime/file?path=processing%2Frg-syn%2Fr-syn%2Fplot.png&base=bundle');
    expect(files[0].headers['X-ISAAC-Local']).toBe('1');
    const image = within(card).getByTestId('li-context-image');
    expect(image).toHaveTextContent(`${COPY.contextImageInFolder} photos/SYN_cell.png`);
    expect(within(image).queryByRole('img')).toBeNull();
  });

  it('passes the axe rules for images, tables and lists', async () => {
    const q = ctxQ(CONTEXT);
    stubWith(q);
    renderAt(ROUTES.localImportBundle('synthetic-beamtime'));
    const card = await cardOf(q);
    await within(card).findByRole('img');
    const axe = (await import('axe-core')).default;
    const results = await axe.run(within(card).getByTestId('li-context'), {
      runOnly: { type: 'rule', values: ['image-alt', 'th-has-data-cells', 'td-headers-attr', 'list', 'listitem',
        'definition-list', 'dlitem', 'heading-order', 'empty-table-header'] },
      resultTypes: ['violations'],
    });
    expect(results.violations.map((v) => `${v.id} × ${v.nodes.length}`)).toEqual([]);
  });

  it('the nearest group says its runs side by side before it is confirmed, and its curve before it is approved', async () => {
    const q = ctxQ();
    const body = questionsBody([q]);
    body.minimum_for_one_group = {
      group_id: 'rg-syn', blocking_questions: 0, plus_decisions: ['confirm the group', 'approve its processing result'],
      decision_context: { confirm_the_group: [CONTEXT[1]], approve_its_processing_result: [CONTEXT[2]] },
    };
    const { files } = stubWith(q, body);
    renderAt(ROUTES.localImportBundle('synthetic-beamtime'));
    const nearest = await screen.findByTestId('li-nearest');
    expect(within(nearest).getByRole('heading', { name: COPY.contextConfirmGroup })).toBeInTheDocument();
    expect(within(nearest).getByRole('table', { name: 'What each run’s files state' })).toBeInTheDocument();
    expect(within(nearest).getByRole('heading', { name: COPY.contextApproveCurve })).toBeInTheDocument();
    expect(await within(nearest).findByRole('img', { name: 'Processing plot of the merged XAS curve for SYN_01_ZZ1_100mV.' })).toBeInTheDocument();
    expect(files).toHaveLength(1);
  });

  it('an SVG and a result with no plot are said not shown, and neither is fetched', async () => {
    const q = ctxQ([
      { kind: 'plot', label: "ISAAC's merged curve for SYN_01_ZZ1_100mV", source: "ISAAC's processing (a draft protocol)",
        group_id: 'rg-syn', not_shown: 'this result has no plot' },
      { kind: 'image', label: "An image from the beamtime's documents", source: 'a document, extracted by ISAAC',
        path: 'extracted/abc/001_00.png', base: 'notes', not_shown: 'SVG' },
      { kind: 'image', label: "An image from the beamtime's documents", source: 'a document, extracted by ISAAC',
        path: 'extracted/abc/002_00.svg', base: 'notes', alt: 'Image from a document.' },
    ]);
    const { files } = stubWith(q);
    renderAt(ROUTES.localImportBundle('synthetic-beamtime'));
    const card = await cardOf(q);
    const said = within(card).getAllByTestId('li-context-not-shown').map((p) => p.textContent);
    expect(said).toEqual([`${COPY.contextNotShown} this result has no plot.`, `${COPY.contextNotShown} SVG.`]);
    expect(within(card).queryByRole('img')).toBeNull();
    expect(files).toHaveLength(0);
  });

  it('a served file that is not a PNG or JPEG is never shown as one', async () => {
    const q = ctxQ([CONTEXT[2]]);
    const { files } = stubWith(q, questionsBody([q]), new Blob(['<svg/>'], { type: 'image/svg+xml' }));
    renderAt(ROUTES.localImportBundle('synthetic-beamtime'));
    const card = await cardOf(q);
    expect(await within(card).findByText(COPY.contextImageFailed)).toBeInTheDocument();
    expect(files).toHaveLength(1);
    expect(within(card).queryByRole('img')).toBeNull();
    expect(URL.createObjectURL).not.toHaveBeenCalled();
  });

  it('a question with no context shows no context block and fetches no file', async () => {
    const q = ctxQ();
    const { files } = stubWith(q);
    renderAt(ROUTES.localImportBundle('synthetic-beamtime'));
    const card = await cardOf(q);
    expect(within(card).queryByTestId('li-context')).toBeNull();
    expect(files).toHaveLength(0);
  });
});
