import './screens.css';
import './local-imports.css';
import { createContext, useCallback, useContext, useEffect, useId, useMemo, useRef, useState, type ReactNode } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { AppShell } from '../components/AppShell';
import { TopBar } from '../components/TopBar';
import { LeftNav } from '../components/LeftNav';
import { BackendDown, LoadingPanel } from '../components/FetchStates';
import { Copy } from '../components/icons';
import { InlineCode } from '../components/InlineCode';
import { LABELS } from '../lib/labels';
import { api, type ApiError } from '../lib/api';
import { useFetch } from '../lib/useFetch';
import { statusOf } from '../lib/mutationErrors';
import { LOCAL_BUNDLE_PARAM, ROUTES } from '../lib/routes';
import {
  ABSORBER_EDGES,
  CHECK_STATUS_LABEL,
  KIND_LABEL,
  LOCAL_IMPORTS_COPY as COPY,
  LOCAL_LIMITS,
  answerText,
  clampText,
  currentAnswerText,
  deferredText,
  fieldWords,
  groupBySuggestion,
  ianaZones,
  localImportsBuildEnabled,
  localReasonCodeOf,
  localReasonOf,
  nearestRecordText,
  notCountedText,
  perGroupScopes,
  questionCardId,
  regroupCommand,
  rememberName,
  rememberedName,
  pageSections,
  shownValue,
  splitAtId,
  type ApiLocalAnsweredQuestions,
  type ApiLocalAnswerPreview,
  type ApiLocalAnswerRecorded,
  type ApiLocalQuestions,
  type LocalAnswerInput,
  type LocalAnsweredQuestion,
  type LocalAthenaSelection,
  type LocalBeamlineReading,
  type LocalBundleCheck,
  type LocalBundleSummary,
  type LocalMergeCandidate,
  type LocalOwnSuggestion,
  type LocalProgress,
  type LocalScope,
  type LocalContextItem,
  type LocalQuestion,
  type LocalSuggestion,
  type LocalValidationReport,
  type LocalValueRule,
  type QuestionSection,
  contextRowsText,
  servedContextFile,
  SHOWN_IMAGE_TYPES,
} from '../lib/localImports';
import {
  cannotExportLines,
  clusterRepeats,
  clusterRowLabels,
  clusterSize,
  questionWarnings,
  counterExample,
  earlierAnswerLines,
  fieldNoun,
  countLine,
  groupName,
  onlyName,
  plainQuestion,
  positionWords,
  sampleLabel,
  scopeName,
  cardTitle,
  type EarlierAnswerLine,
  type GroupNames,
  type QuestionCluster,
} from '../lib/plainQuestions';

/** `{group_id: name}` for the groups the page mentions, so every group is named, never shown by its id. */
const GroupNamesCtx = createContext<GroupNames>({});
const useGroupNames = () => useContext(GroupNamesCtx);

/**
 * A "Details" disclosure's summary that says, to a screen reader, what it holds details OF: a page has many, and a
 * list of identical "Details" names tells them nothing. The visible word stays "Details".
 */
function DetailsSummary({ about }: { about: string }) {
  return (
    <summary>
      {COPY.details}
      <span className="sr-only">: {about}</span>
    </summary>
  );
}

/**
 * LOCAL IMPORTS — the import progress of every bundle in the folder this server was started
 * with, and one bundle's questions (`?bundle=<folder name>`).
 *
 * WHAT THIS SCREEN WILL NOT DO, each pinned by a test:
 *
 *   1. IT NEVER CLAIMS AN ANSWER IT HAS NOT READ BACK. After a write it reads the questions
 *      again from the bundle; nothing is marked answered on the strength of the click.
 *   2. A SUGGESTION IS NEVER SHOWN AS AN ANSWER. Every one is labelled "Suggested — not
 *      confirmed" with who made it; a hint (a folder name, a related reading) cannot be
 *      accepted at all.
 *   3. AN ANSWER FOR MORE THAN ONE RUN NEVER WRITES BLIND. "Same for all", a bulk accept, and
 *      accepting a value for one group first ask the server what the answer would be written to
 *      (a dry run that writes nothing) and list every group and run, marking the runs whose files
 *      have no reading; only "Write these answers" writes, against the version that list was read at.
 *   4. IT SENDS NOTHING ANYWHERE. Every request goes to the server on this computer, which
 *      writes the bundle with the command line's own code.
 */
export function LocalImports() {
  const [params] = useSearchParams();
  const bundle = params.get(LOCAL_BUNDLE_PARAM);
  const enabled = localImportsBuildEnabled();
  return (
    <AppShell
      variant="full"
      topBar={<TopBar variant="home" />}
      sidebar={<LeftNav active="localImports" />}
      mainPad="pad"
      width="wide"
    >
      <div className="li-screen">
        <header className="li-head">
          <h1 className="page-title">{LABELS.navLocalImports}</h1>
          <p className="li-lead"><InlineCode text={COPY.lead} /></p>
        </header>
        {!enabled ? (
          <div className="li-notice" role="note">
            <p>{COPY.notInThisBuild}</p>
          </div>
        ) : bundle ? (
          <BundleQuestions name={bundle} />
        ) : (
          <Overview />
        )}
      </div>
    </AppShell>
  );
}

// --- shared bits -------------------------------------------------------------------------------

function NotServed() {
  return (
    <div className="li-notice" role="note">
      <p>{COPY.notOnThisServer}</p>
      <p>{COPY.howToStart}</p>
      <pre className="li-command">{COPY.startCommand}</pre>
    </div>
  );
}

function CheckChip({ check }: { check: LocalBundleCheck }) {
  return (
    <span className="li-chip" title={`${check.status}: ${check.statement}`} data-status={check.status}>
      <span className="sr-only">Bundle check: </span>
      {CHECK_STATUS_LABEL[check.status] ?? check.status}
    </span>
  );
}

function beamlineText(readings: LocalBeamlineReading[] | undefined): string {
  if (!readings || readings.length === 0) return 'Not recorded in this bundle';
  return readings.map((r) => `${shownValue(r.value)} (${r.basis ?? 'unknown basis'})`).join('; ');
}

/** The beamtime and beamline in one line: "BL15-2 2099 · beamline 15-2 (stated)". */
function bundleFacts(source: string | null | undefined, readings: LocalBeamlineReading[] | undefined): string {
  const beamline = readings && readings.length > 0 ? `beamline ${beamlineText(readings)}` : 'beamline not recorded';
  return `${source ?? 'Beamtime not named'} · ${beamline}`;
}

function namesText(names: string[], total?: number, limit = 6): string {
  if (names.length === 0) return '—';
  const shown = names.slice(0, limit).join(', ');
  const more = (total ?? names.length) - Math.min(limit, names.length);
  return more > 0 ? `${shown}, and ${more} more` : shown;
}

/**
 * A read that failed. A refusal (any 4xx) or a page that is not ISAAC's is said in the server's own
 * words (or as "not this server") — never as a sign-in problem: this page runs only on this
 * computer, where there is no sign-in. A server that is down or broken gets the shared down state.
 */
function LocalFailure({ error, onRetry }: { error: ApiError; onRetry?: () => void }) {
  const refused = error.htmlIntercept || (error.status !== undefined && error.status >= 400 && error.status < 500);
  if (!refused) return <BackendDown error={error} onRetry={onRetry} />;
  const reason = error.htmlIntercept ? COPY.notIsaac : localReasonOf(error);
  return (
    <div className="li-notice" role="alert" data-testid="li-refused">
      <p>
        {COPY.failedToRead}
        {error.status ? ` (HTTP ${error.status})` : ''}
      </p>
      {reason && <p>{reason}</p>}
      {onRetry && (
        <p className="li-actions">
          <button type="button" className="btn btn-secondary" onClick={onRetry}>
            {COPY.retry}
          </button>
        </p>
      )}
    </div>
  );
}

/** A command the person runs in the command line, with a copy button. */
function CommandBlock({ command, label }: { command: string; label: string }) {
  const [said, setSaid] = useState('');
  async function copy() {
    try {
      await navigator.clipboard.writeText(command);
      setSaid(COPY.copied);
    } catch {
      setSaid(COPY.copyRefused);
    }
  }
  return (
    <div className="li-command-block" role="group" aria-label={label}>
      <pre className="li-command">{command}</pre>
      <p className="li-actions">
        <button type="button" className="btn btn-secondary" onClick={copy}>
          <Copy size={14} strokeWidth={2} aria-hidden="true" /> {COPY.copyCommand}
          <span className="sr-only">: {command}</span>
        </button>
        <span className="li-meta" role="status">
          {said}
        </span>
      </p>
    </div>
  );
}

// --- the overview --------------------------------------------------------------------------------

function Overview() {
  const list = useFetch(() => api.listLocalBundles(), []);
  if (list.status === 'loading') return <LoadingPanel label="Reading the local bundles…" />;
  if (list.status === 'error') {
    if (list.error.status === 404) return <NotServed />;
    return <LocalFailure error={list.error} onRetry={list.reload} />;
  }
  const { bundles, not_bundles: notBundles, directory_name: dir } = list.data;
  return (
    <section className="li-panel" aria-labelledby="li-overview-title">
      <h2 id="li-overview-title" className="li-h2">
        {COPY.overviewTitle}
      </h2>
      <p className="li-meta">
        {bundles.length} {bundles.length === 1 ? 'bundle' : 'bundles'} in {dir}
        {notBundles ? ` (${notBundles} other entr${notBundles === 1 ? 'y is' : 'ies are'} not a bundle)` : ''}.
      </p>
      {bundles.length === 0 ? (
        <p className="li-note"><InlineCode text={COPY.noBundles} /></p>
      ) : (
        <ul className="li-list">
          {bundles.map((b) => (
            <BundleCard key={b.name} bundle={b} />
          ))}
        </ul>
      )}
    </section>
  );
}

function BundleCard({ bundle }: { bundle: LocalBundleSummary }) {
  const titleId = useId();
  return (
    <li className="li-card" aria-labelledby={titleId}>
      <div className="li-card-head">
        <h3 id={titleId} className="li-h3">
          {bundle.name}
        </h3>
        <CheckChip check={bundle.check} />
        <Link className="btn btn-primary li-card-action" to={ROUTES.localImportBundle(bundle.name)}>
          {COPY.openQuestions}
          <span className="sr-only"> for {bundle.name}</span>
        </Link>
      </div>
      <p className="li-meta" title={bundle.format_version ? `Bundle format ${bundle.format_version}` : undefined}>
        {bundleFacts(bundle.source_label, bundle.beamline)} · {bundle.counts?.runs ?? '—'} runs ·{' '}
        {bundle.scientist_decisions ?? 0} answers recorded
      </p>
      {bundle.check.status !== 'VALID' && <p className="li-note">{bundle.check.statement}</p>}
      {bundle.check.held_statement && (
        <p className="li-note" data-testid="li-held">
          {bundle.check.held_statement}
        </p>
      )}
      <ProgressBlock name={bundle.name} />
    </li>
  );
}

function ProgressBlock({ name }: { name: string }) {
  const progress = useFetch(() => api.getLocalBundleProgress(name), [name]);
  if (progress.status === 'loading') return <p className="li-meta">Reading progress…</p>;
  if (progress.status === 'error') {
    return <p className="li-note">Progress could not be read: {localReasonOf(progress.error) ?? progress.error.message}</p>;
  }
  const p = progress.data.progress;
  const notCounted = notCountedText(p.questions);
  const cannot = p.cannot_export;
  const names = p.group_names ?? {};
  return (
    <GroupNamesCtx.Provider value={names}>
    <div className="li-progress">
      <dl className="li-dl">
        <dt>Questions open</dt>
        <dd>
          {p.questions && typeof p.questions.total === 'number'
            ? `${p.questions.total.toLocaleString('en-US')}. ${countLine(p.questions)}`
            : 'Not available for this bundle'}
          {notCounted && (
            <details className="li-details" data-testid="li-not-counted">
              <summary>{COPY.countsDetails}</summary>
              <p className="li-meta">{notCounted}</p>
            </details>
          )}
        </dd>
        <dt>Record groups</dt>
        <dd>
          {p.record_groups.total
            ? Object.entries(p.record_groups.by_status)
                .map(([s, n]) => `${n} ${s.replace(/_/g, ' ')}`)
                .join(', ')
            : 'None proposed yet'}
          {cannot && cannot.total > 0 && cannot.statement && (
            <div className="li-meta" data-testid="li-cannot-export">
              {cannotExportLines(cannot.by_reason).join(' ')}
              <details className="li-details">
                <DetailsSummary about="why these groups cannot become records" />
                <p className="li-meta">
                  <InlineCode text={cannot.statement} />
                </p>
              </details>
            </div>
          )}
        </dd>
        <dt>Processing results</dt>
        <dd>
          {p.processing_results.total
            ? Object.entries(p.processing_results.by_state)
                .map(([s, n]) => `${n} ${s.replace(/_/g, ' ')}`)
                .join(', ')
            : 'None yet'}
        </dd>
      </dl>
      {p.minimum_for_one_group && (
        // the questions page shows it in full; here it is one line, opened on request
        <details className="li-details" data-testid="li-nearest-folded">
          <summary>
            {COPY.nearestRecord}: {p.minimum_for_one_group.group_id === null ? 'none' : groupName(p.minimum_for_one_group.group_id, names)}
          </summary>
          <NearestRecord m={p.minimum_for_one_group} />
        </details>
      )}
      {p.blocks_export.length > 0 && (
        <>
          <h4 className="li-h4">{COPY.blocksExport}</h4>
          <ul className="li-bullets">
            {p.blocks_export.map((s) => (
              <li key={s}>
                <InlineCode text={s} />
              </li>
            ))}
          </ul>
        </>
      )}
      {p.athena_merges && p.athena_merges.total > 0 && <AthenaMerges merges={p.athena_merges} />}
      {p.last_validation.reports.length > 0 && <LastValidation reports={p.last_validation.reports} />}
    </div>
    </GroupNamesCtx.Provider>
  );
}

/** The scientist's Athena merges that match no record group (`bundle list <dir> athena-merges`): read-only. */
function AthenaMerges({ merges }: { merges: NonNullable<LocalProgress['athena_merges']> }) {
  const names = useGroupNames();
  return (
    <details className="li-details" data-testid="li-athena-merges">
      <summary>
        {COPY.athenaMergesTitle} ({merges.total})
      </summary>
      <p className="li-meta">{merges.statement}</p>
      <ul className="li-bullets">
        {merges.items.map((m, i) => (
          <li key={`${m.athena_label}-${i}`}>
            <strong>{m.athena_label || 'Unnamed merge'}</strong>
            {m.projects.length > 0 && <span className="li-meta"> — {m.projects.join(', ')}</span>}
            {m.near_groups.length > 0 && (
              <span className="li-meta">
                {' '}
                · near: {m.near_groups.map((g) => groupName(g.group_id, names, g.group_name ? [g.group_name] : undefined)).join(', ')} (a hint, not a match)
              </span>
            )}
          </li>
        ))}
      </ul>
      {merges.total > merges.items.length && (
        <p className="li-meta">
          Showing {merges.items.length} of {merges.total}.
        </p>
      )}
    </details>
  );
}

/**
 * What the last `isaac bundle validate` wrote, said compactly: the counts once, then one row per distinct verdict and
 * missing set (the groups that share it are counted on that row, never repeated), and how many reports are older
 * than the bundle.
 */
function LastValidation({ reports }: { reports: LocalProgress['last_validation']['reports'] }) {
  const names = useGroupNames();
  const rows = new Map<string, { verdict: string; missing: string[]; groups: string[] }>();
  // what export does with each: a record the local completeness gate holds is never shown as exportable
  const shown = (r: LocalValidationReport) => r.export_verdict ?? r.verdict ?? 'no verdict';
  for (const r of reports) {
    const verdict = shown(r);
    const key = JSON.stringify([verdict, r.missing_required]);
    const row = rows.get(key) ?? { verdict, missing: r.missing_required, groups: [] };
    row.groups.push(r.group_id);
    rows.set(key, row);
  }
  const counts = new Map<string, number>();
  for (const r of reports) counts.set(shown(r), (counts.get(shown(r)) ?? 0) + 1);
  const older = reports.filter((r) => r.older_than_bundle).length;
  const said = [...counts.entries()].map(([v, n]) => `${n} ${v.replace(/_/g, ' ')}`).join(', ');
  return (
    <details className="li-details" data-testid="li-last-validation">
      <summary>
        {COPY.lastValidation}: {said}
      </summary>
      {older > 0 && (
        <p className="li-meta">
          {older} of {reports.length} {reports.length === 1 ? 'report is' : 'reports are'} older than the bundle, so
          answers given since are not reflected.
        </p>
      )}
      <ul className="li-bullets">
        {[...rows.values()].map((row) => (
          <li key={`${row.verdict}-${row.groups[0]}`}>
            {row.verdict.replace(/_/g, ' ')}
            {row.missing.length ? ` — missing: ${row.missing.map(fieldWords).join(', ')}` : ''}
            <span className="li-meta">
              {' '}
              · {row.groups.length === 1 ? groupName(row.groups[0], names) : `${row.groups.length} groups: ${namesText(row.groups.map((g) => groupName(g, names)), undefined, 3)}`}
            </span>
          </li>
        ))}
      </ul>
    </details>
  );
}

// --- one bundle's questions -------------------------------------------------------------------

/** Where focus goes once the questions have been read again after a write. */
interface FocusPlan {
  /** The card that wrote (a question id, or a capture decision's id). */
  id: string;
  /** Every card's id, in the order shown, when it wrote. */
  order: string[];
}

interface WriteHandlers {
  name: string;
  by: string;
  version: string;
  /**
   * No name typed: the name field is focused and its error said (again, on every attempt). `from` is the control
   * that was used, which the error offers to return to — the name field can be far above the question.
   */
  needName: (from?: HTMLElement | null) => void;
  /** A write the server recorded: say it, adopt the version it returned, read the questions again. */
  onWritten: (id: string, message: string, versions: { sentWith: string; now?: string }) => void;
  /** Read the questions again after a refusal (412, or a question answered elsewhere). */
  onReread: (id: string, message: string | null) => void;
  /** A READ that recorded exposures moved the bundle to `now` (the answered questions): writes are sent with it. */
  adoptVersion: (now: string) => void;
}

function BundleQuestions({ name }: { name: string }) {
  const [blockingOnly, setBlockingOnly] = useState(false);
  const [kind, setKind] = useState('');
  const [offset, setOffset] = useState(0);
  const [by, setByState] = useState(rememberedName);
  const [nameError, setNameError] = useState(0);
  const [announcement, setAnnouncement] = useState('');
  const questionsHeading = useRef<HTMLHeadingElement>(null);
  const nameRef = useRef<HTMLInputElement>(null);
  const sectionRef = useRef<HTMLElement>(null);
  const questions = useFetch(
    () => api.getLocalBundleQuestions(name, { blockingOnly, kind: kind || undefined, offset }),
    [name, blockingOnly, kind, offset],
  );
  const byId = useId();

  const setBy = (v: string) => {
    setByState(v);
    rememberName(v);
    if (v.trim()) setNameError(0);
  };
  const [returnTo, setReturnTo] = useState<HTMLElement | null>(null);
  const needName = useCallback((from?: HTMLElement | null) => {
    // Safari and Firefox on macOS do not focus a clicked button, so `from` can be <body>: only a control inside a card is worth returning to
    setReturnTo(from && from !== document.body && from.closest('[data-card-id]') ? from : null);
    setNameError((n) => n + 1);
    nameRef.current?.focus();
  }, []);
  const backToQuestion = () => {
    const back = returnTo;
    setReturnTo(null);
    if (!back || !back.isConnected) return;
    back.scrollIntoView?.({ block: 'center' });
    back.focus();
  };

  /*
   * THE VERSION A WRITE RETURNED IS USED AT ONCE. Every write answers with the bundle's new
   * `bundle_version`; waiting for the background read to bring it meant a second quick answer was
   * sent with the old one and refused (412). The version a write was SENT with is remembered as
   * superseded, so a read that arrives with it (older than the write) cannot put it back.
   */
  const [versions, setVersions] = useState<{ superseded: string[]; adopted: string | null }>({
    superseded: [],
    adopted: null,
  });
  const shownData = questions.status === 'data' ? questions.data : null;
  const dataVersion = shownData?.bundle.bundle_version ?? '';
  const version =
    versions.adopted !== null && versions.superseded.includes(dataVersion) ? versions.adopted : dataVersion;
  const versionRef = useRef(version);
  versionRef.current = version;
  // the answered questions are read on their own, and recording their exposures moves the bundle: that version is
  // the one the next write names, as a write's own is (the version it replaces is remembered as superseded)
  const adoptVersion = useCallback((now: string) => {
    const was = versionRef.current;
    if (now && now !== was) setVersions((cur) => ({ superseded: [...cur.superseded, was].slice(-50), adopted: now }));
  }, []);
  // every write (or refusal) also reads the answered questions again, when they are shown
  const [writes, setWrites] = useState(0);

  const order = useMemo(() => {
    if (shownData === null) return [];
    const d = shownData;
    return [
      ...pageSections(d.questions).order,
      ...d.capture.merge_candidates.map((m) => m.merge_candidate_id),
      ...d.capture.athena_selections.map((a) => a.processing_id),
    ];
  }, [shownData]);
  const orderRef = useRef(order);
  orderRef.current = order;

  /*
   * AFTER A WRITE THE QUESTIONS ARE READ AGAIN SILENTLY — the cards stay mounted, so what a person
   * typed survives — and "Refreshed" is said only once that read has ARRIVED; a read that fails
   * says so instead. Messages from several quick writes are all said (none replaces another), and
   * only the LATEST read speaks, so an earlier one cannot leave "Reading…" on the page.
   */
  const { reloadSilent } = questions;
  const pendingMessages = useRef<string[]>([]);
  const pendingPlan = useRef<FocusPlan | null>(null);
  const ticket = useRef(0);
  const [focusPlan, setFocusPlan] = useState<FocusPlan | null>(null);
  const reread = useCallback(
    (message: string | null, plan: FocusPlan | null) => {
      if (message) pendingMessages.current.push(message);
      if (plan) pendingPlan.current = plan;
      setWrites((n) => n + 1);
      const mine = ++ticket.current;
      setAnnouncement([...pendingMessages.current, COPY.refreshing].join(' '));
      void reloadSilent().then((outcome) => {
        if (mine !== ticket.current) return;
        const said = pendingMessages.current;
        pendingMessages.current = [];
        const next = pendingPlan.current;
        pendingPlan.current = null;
        if (outcome === 'applied') {
          setAnnouncement([...said, COPY.refreshed].join(' '));
          if (next) setFocusPlan(next);
        } else if (outcome === 'failed') {
          setAnnouncement([...said, COPY.refreshFailed].join(' '));
        } else {
          setAnnouncement(said.join(' '));
        }
      });
    },
    [reloadSilent],
  );
  const onWritten = useCallback(
    (id: string, message: string, v: { sentWith: string; now?: string }) => {
      setReturnTo(null);
      const now = v.now;
      if (now && now !== v.sentWith) {
        setVersions((cur) => ({ superseded: [...cur.superseded, v.sentWith].slice(-50), adopted: now }));
      }
      reread(message, { id, order: orderRef.current });
    },
    [reread],
  );
  const onReread = useCallback(
    (id: string, message: string | null) => reread(message, message ? { id, order: orderRef.current } : null),
    [reread],
  );

  /*
   * FOCUS KEEPS THE PERSON'S PLACE. Once the questions have been read again: the card that wrote, if
   * it is still asked (its "Answered" line); else the next open question after it (or the one before
   * it, at the end of the list); only when none is left, the Questions heading.
   */
  useEffect(() => {
    if (!focusPlan || shownData === null) return;
    setFocusPlan(null);
    const root = sectionRef.current;
    if (!root) return;
    const cards = new Map(
      [...root.querySelectorAll<HTMLElement>('[data-card-id]')].map((el) => [el.dataset.cardId ?? '', el]),
    );
    const own = cards.get(focusPlan.id);
    if (own) {
      reveal(own);
      (own.querySelector<HTMLElement>('[data-li-recorded]') ?? own.querySelector<HTMLElement>('[data-li-title]'))?.focus();
      return;
    }
    const at = focusPlan.order.indexOf(focusPlan.id);
    const candidates = at < 0 ? [] : [...focusPlan.order.slice(at + 1), ...focusPlan.order.slice(0, at).reverse()];
    // the next question in view first; else the next one in a folded group, which is opened for it
    const titles = candidates.map((id) => cards.get(id)?.querySelector<HTMLElement>('[data-li-title]')).filter(
      (el): el is HTMLElement => el != null,
    );
    const next = titles.find((el) => !el.closest('details:not([open])')) ?? titles[0];
    if (next) {
      reveal(next);
      next.focus();
      return;
    }
    questionsHeading.current?.focus();
  }, [focusPlan, shownData]);

  /* Previous / Next questions: once the new page has arrived, focus its heading. */
  const pageFocus = useRef(false);
  const onPage = useCallback((next: number) => {
    setReturnTo(null);
    pageFocus.current = true;
    setOffset(next);
  }, []);
  // Answering the last questions on the last page leaves that page empty (the server does not clamp the offset):
  // go to the last page there still is, rather than show "Questions 51–50 of 50." and no cards.
  useEffect(() => {
    if (shownData && shownData.returned === 0 && shownData.offset > 0 && shownData.total > 0) {
      // only when that is another page: setting the same offset changes nothing, and would leave the focus request pending
      const last = lastPageOffset(shownData.total, shownData.limit);
      if (last !== shownData.offset) onPage(last);
    }
  }, [shownData, onPage]);
  useEffect(() => {
    if (pageFocus.current && shownData !== null) {
      pageFocus.current = false;
      questionsHeading.current?.focus();
    }
  }, [shownData]);

  const hasData = shownData !== null;
  return (
    <section
      className="li-panel"
      ref={sectionRef}
      aria-labelledby={hasData ? 'li-questions-title' : undefined}
      aria-label={hasData ? undefined : COPY.questionsTitle}
    >
      <p className="li-meta">
        <Link to={ROUTES.localImports}>{COPY.backToAll}</Link>
      </p>
      {shownData && <BundleHead data={shownData} />}
      <p className="sr-only" role="status" aria-live="polite">
        {announcement}
      </p>
      {announcement && (
        <div className="li-notice" data-testid="li-announcement">
          <p>{announcement}</p>
        </div>
      )}
      <div className="li-controls">
      <div className="li-field li-name">
        <label htmlFor={byId}>{COPY.yourName}</label>
        <input
          id={byId}
          ref={nameRef}
          className="input"
          value={by}
          autoComplete="name"
          maxLength={LOCAL_LIMITS.nameMax}
          onChange={(e) => setBy(e.target.value)}
          aria-invalid={nameError ? true : undefined}
          aria-describedby={`${byId}-hint${nameError ? ` ${byId}-err` : ''}`}
        />
        <p id={`${byId}-hint`} className="li-hint">
          <InlineCode text={COPY.yourNameHint} />
        </p>
        {nameError > 0 && (
          // keyed by the attempt, so a repeat click is announced again
          <p key={nameError} id={`${byId}-err`} className="li-error" role="alert" data-testid="li-name-error">
            {COPY.nameNeeded}
          </p>
        )}
        {/* stays once the name is typed (which clears the error): that is when it is needed */}
        {returnTo?.isConnected && (
          <p className="li-actions">
            <button type="button" className="btn btn-secondary" onClick={backToQuestion}>
              {COPY.backToQuestion}
            </button>
          </p>
        )}
      </div>
      <div className="li-filters" role="group" aria-label="Filter the questions">
        <label className="li-check">
          <input
            type="checkbox"
            checked={blockingOnly}
            onChange={(e) => {
              setBlockingOnly(e.target.checked);
              setOffset(0);
              setReturnTo(null);
            }}
          />
          Only questions that block export
        </label>
        <div className="li-filter-field">
          <label htmlFor={`${byId}-kind`}>Question type</label>
          <select
            id={`${byId}-kind`}
            className="input li-select"
            value={kind}
            onChange={(e) => {
              setKind(e.target.value);
              setOffset(0);
              setReturnTo(null);
            }}
          >
            <option value="">All types</option>
            {Object.entries(KIND_LABEL).map(([k, label]) => (
              <option key={k} value={k}>
                {label}
              </option>
            ))}
          </select>
        </div>
      </div>
      </div>
      {questions.status === 'loading' && <LoadingPanel label="Reading the questions…" />}
      {questions.status === 'error' &&
        (questions.error.status === 404 && localReasonCodeOf(questions.error) !== 'bundle_not_found' ? (
          <NotServed />
        ) : questions.error.status === 404 ? (
          <div className="li-notice" role="alert">
            <p>{localReasonOf(questions.error) ?? 'No bundle by that name.'}</p>
          </div>
        ) : (
          <LocalFailure error={questions.error} onRetry={questions.reload} />
        ))}
      {questions.status === 'data' && (
        <QuestionsBody
          data={questions.data}
          headingRef={questionsHeading}
          handlers={{ name, by, version, needName, onWritten, onReread, adoptVersion }}
          onPage={onPage}
          kind={kind}
          writes={writes}
        />
      )}
    </section>
  );
}

function QuestionsBody({
  data,
  headingRef,
  handlers,
  onPage,
  kind,
  writes,
}: {
  data: ApiLocalQuestions;
  headingRef: React.RefObject<HTMLHeadingElement>;
  handlers: WriteHandlers;
  onPage: (offset: number) => void;
  kind: string;
  writes: number;
}) {
  const { main: sections, optional, nested } = useMemo(() => pageSections(data.questions), [data.questions]);
  const optionalCount = optional.reduce((n, sec) => n + sec.questions.length, 0);
  // a section inside the folded group is a level below it
  const sectionView = (s: QuestionSection, folded = false) => {
    const Heading = folded ? 'h4' : 'h3';
    return (
      <section key={s.id} className="li-section" aria-labelledby={`li-sec-${s.id}`}>
        <Heading id={`li-sec-${s.id}`} className="li-h3" tabIndex={-1}>
          {s.title} <span className="li-count">({s.questions.length})</span>
        </Heading>
        {s.id === 'settles-many' && <p className="li-note">{COPY.settlesManyLead}</p>}
        <ol className="li-list">
          {clusterRepeats(s.questions).map((x) =>
            'by' in x ? (
              <RepeatedCard key={`repeated:${x.questions[0].question_id}`} cluster={x} handlers={handlers} />
            ) : (
              <QuestionCard key={x.question_id} q={x} handlers={handlers} nested={nested.get(x.question_id)} />
            ),
          )}
        </ol>
      </section>
    );
  };
  const pageQuestions = useMemo(() => new Map(data.questions.map((q) => [q.question_id, q])), [data.questions]);
  return (
    <GroupNamesCtx.Provider value={data.group_names ?? {}}>
    <PageQuestions.Provider value={pageQuestions}>
      <h2 id="li-questions-title" className="li-h2" tabIndex={-1} ref={headingRef}>
        {COPY.questionsTitle}
      </h2>
      <p className="li-note" data-testid="li-count-line">
        {countLine(data.counts)}
      </p>
      {notCountedText(data.counts) && (
        <details className="li-details" data-testid="li-not-counted">
          <summary>{COPY.countsDetails}</summary>
          <p className="li-meta">{notCountedText(data.counts)}</p>
        </details>
      )}
      {/* said ONCE for the page; every card's two buttons point here (aria-describedby) */}
      <p className="li-hint" data-testid="li-decisions-hint">
        <span id="li-defer-hint">“{COPY.defer}” means: {COPY.deferHint}</span>{' '}
        <span id="li-reject-hint">“{COPY.reject}” means: {COPY.rejectHint}</span>
      </p>
      {sections.length + (optionalCount > 0 ? 1 : 0) > 1 && <SectionJumps sections={sections} optional={optionalCount} />}
      {data.minimum_for_one_group && <NearestRecord m={data.minimum_for_one_group} bundle={data.bundle.name} />}
      {data.total === 0 && <p className="li-note">No open questions match.</p>}
      {sections.map((sec) => sectionView(sec))}
      {optionalCount > 0 && (
        <details className="li-details li-optional" id="li-optional">
          <summary>
            {COPY.optionalTitle} <span className="li-count">({optionalCount})</span>
          </summary>
          <p className="li-meta">{COPY.optionalLead}</p>
          {optional.map((sec) => sectionView(sec, true))}
        </details>
      )}
      {(data.omitted_before > 0 || data.omitted_after > 0) && (
        <p className="li-actions">
          <span className="li-meta">
            Questions {data.offset + 1}–{data.offset + data.returned} of {data.total}.
          </span>
          {data.omitted_before > 0 && (
            <button type="button" className="btn btn-secondary" onClick={() => onPage(Math.max(0, data.offset - data.limit))}>
              Previous questions
            </button>
          )}
          {data.omitted_after > 0 && (
            <button type="button" className="btn btn-secondary" onClick={() => onPage(data.offset + data.limit)}>
              Next questions
            </button>
          )}
        </p>
      )}
      <AnsweredSection kind={kind} writes={writes} handlers={handlers} />
      <CaptureSection data={data} handlers={handlers} />
    </PageQuestions.Provider>
    </GroupNamesCtx.Provider>
  );
}

/** The bundle the questions are for, in one line. */
function BundleHead({ data }: { data: ApiLocalQuestions }) {
  const b = data.bundle;
  return (
    <div className="li-bundle-head">
      <h2 className="li-h2">{b.name}</h2>
      <p className="li-meta">
        {bundleFacts(b.source_label, b.beamline)} · {COPY.checkedAgainst}
      </p>
      <details className="li-details">
        <DetailsSummary about="the record rules these questions are checked against" />
        <p className="li-meta">
          Record rules: <code>{data.blocking_basis.schema}</code>
          {data.blocking_basis.source ? <> · {data.blocking_basis.source}</> : null}
        </p>
      </details>
      {data.exposures_recorded > 0 && (
        <p className="li-meta">
          ISAAC noted in the bundle that you were shown {data.exposures_recorded}{' '}
          {data.exposures_recorded === 1 ? 'suggestion' : 'suggestions'}.
        </p>
      )}
    </div>
  );
}

/**
 * A list of this page's question sections, each a link to its heading. A bundle's questions can run to a hundred
 * cards on one page; this names the sections and their counts up front and moves focus to the one chosen.
 */
function SectionJumps({ sections, optional }: { sections: QuestionSection[]; optional: number }) {
  const go = (e: React.MouseEvent, id: string) => {
    // a modified click (new tab, window) is the browser's own
    if (e.metaKey || e.ctrlKey || e.shiftKey || e.altKey || e.button !== 0) return;
    const heading = document.getElementById(id);
    if (!heading) return;
    e.preventDefault();
    const target = heading instanceof HTMLDetailsElement ? (heading.querySelector('summary') ?? heading) : heading;
    reveal(target);
    target.scrollIntoView?.({ block: 'start' });
    target.focus();
  };
  return (
    <nav className="li-jumps" aria-label={COPY.jumpLabel}>
      <span className="li-meta">{COPY.jumpLabel}:</span>
      <ul>
        {sections.map((s) => (
          <li key={s.id}>
            <a href={`#li-sec-${s.id}`} onClick={(e) => go(e, `li-sec-${s.id}`)}>
              {s.title} ({s.questions.length})
            </a>
          </li>
        ))}
        {optional > 0 && (
          <li>
            <a href="#li-optional" onClick={(e) => go(e, 'li-optional')}>
              {COPY.optionalTitle} ({optional})
            </a>
          </li>
        )}
        <li>
          <a href="#li-answered-title" onClick={(e) => go(e, 'li-answered-title')}>
            {COPY.answeredTitle}
          </a>
        </li>
      </ul>
    </nav>
  );
}

/**
 * THE ANSWERED QUESTIONS — what `isaac bundle show question` shows as `status: answered` — read only when the person
 * asks for them (reading them records that command's exposures), each with its current answers and a "Change answer"
 * that goes through the same preview and write as every answer: the server answers it again with `decide --question`.
 */
function AnsweredSection({ kind, writes, handlers }: { kind: string; writes: number; handlers: WriteHandlers }) {
  const [open, setOpen] = useState(false);
  const regionId = useId();
  return (
    <section className="li-section" aria-labelledby="li-answered-title">
      <h3 id="li-answered-title" className="li-h3" tabIndex={-1}>
        {COPY.answeredTitle}
      </h3>
      <p className="li-actions">
        <button
          type="button"
          className="btn btn-secondary"
          aria-expanded={open}
          aria-controls={regionId}
          onClick={() => setOpen((o) => !o)}
        >
          {open ? COPY.hideAnswered : COPY.showAnswered}
        </button>
      </p>
      <div id={regionId} className="li-answered">
        {open && <AnsweredList key={kind} kind={kind} writes={writes} handlers={handlers} />}
      </div>
    </section>
  );
}

function AnsweredList({ kind, writes, handlers }: { kind: string; writes: number; handlers: WriteHandlers }) {
  const [offset, setOffset] = useState(0);
  const { name, adoptVersion } = handlers;
  const answered = useFetch<ApiLocalAnsweredQuestions>(
    () => api.getLocalBundleAnsweredQuestions(name, { kind: kind || undefined, offset }),
    [name, kind, offset],
  );
  const { reloadSilent } = answered;
  const seenWrites = useRef(writes);
  useEffect(() => {
    if (seenWrites.current === writes) return;
    seenWrites.current = writes;
    void reloadSilent();
  }, [writes, reloadSilent]);
  const data = answered.status === 'data' ? answered.data : null;
  useEffect(() => {
    if (data && data.exposures_recorded > 0 && data.bundle.bundle_version) adoptVersion(data.bundle.bundle_version);
  }, [data, adoptVersion]);
  const rangeRef = useRef<HTMLParagraphElement>(null);
  const pageFocus = useRef(false);
  useEffect(() => {
    if (pageFocus.current && data !== null) {
      pageFocus.current = false;
      rangeRef.current?.focus();
    }
  }, [data]);
  const onPage = (next: number) => {
    pageFocus.current = true;
    setOffset(next);
  };
  // a "Change answer" that defers can empty the last answered page: go to the last page there still is
  useEffect(() => {
    if (data && data.returned === 0 && data.offset > 0 && data.total > 0) {
      const last = lastPageOffset(data.total, data.limit);
      if (last === data.offset) return; // same offset: nothing would change, and the focus request would stay pending
      pageFocus.current = true;
      setOffset(last);
    }
  }, [data]);

  if (answered.status === 'loading') return <LoadingPanel label={COPY.readingAnswered} />;
  if (answered.status === 'error') return <LocalFailure error={answered.error} onRetry={answered.reload} />;
  const d = answered.data;
  return (
    <>
      <p className="li-note"><InlineCode text={COPY.answeredLead} /></p>
      {d.exposures_recorded > 0 && (
        <p className="li-meta">
          This page noted in the bundle that these questions’ suggestions were shown to you ({d.exposures_recorded}), as
          the command line’s <code className="mono inline-code">isaac bundle show question</code> does.
        </p>
      )}
      <p className="li-meta" tabIndex={-1} ref={rangeRef} data-testid="li-answered-range">
        {d.total === 0
          ? COPY.noAnswered
          : `Answered questions ${d.offset + 1}–${d.offset + d.returned} of ${d.total}.`}
      </p>
      {d.questions.length > 0 && (
        <ol className="li-list" aria-label={COPY.answeredTitle}>
          {d.questions.map((q) => (
            <QuestionCard key={q.question_id} q={q} answered={q} handlers={handlers} />
          ))}
        </ol>
      )}
      {(d.omitted_before > 0 || d.omitted_after > 0) && (
        <p className="li-actions">
          {d.omitted_before > 0 && (
            <button type="button" className="btn btn-secondary" onClick={() => onPage(Math.max(0, d.offset - d.limit))}>
              Previous answered questions
            </button>
          )}
          {d.omitted_after > 0 && (
            <button type="button" className="btn btn-secondary" onClick={() => onPage(d.offset + d.limit)}>
              Next answered questions
            </button>
          )}
        </p>
      )}
    </>
  );
}

/** The offset of the last page of `total` items, `limit` to a page. */
function lastPageOffset(total: number, limit: number): number {
  return limit > 0 ? Math.floor((total - 1) / limit) * limit : 0;
}

/** `text` whole when it fits in `max` characters; else cut at the last word that fits, with an ellipsis. */
function clipAtWord(text: string, max: number): string {
  if (text.length <= max) return text;
  const cut = text.slice(0, max);
  const space = cut.lastIndexOf(' ');
  return `${(space > max / 2 ? cut.slice(0, space) : cut).replace(/[\s,;:—–-]+$/, '')}…`;
}

/** Opens every folded section (`<details>`) around `el`, so it can be seen and focused. */
function reveal(el: Element | null | undefined) {
  for (let d = el?.closest('details'); d; d = d.parentElement?.closest('details') ?? null) d.open = true;
}

/** The questions on this page by id, so a link can reach a card; null outside the questions page. */
const PageQuestions = createContext<ReadonlyMap<string, LocalQuestion> | null>(null);

/**
 * A link to one question's card on this page, which moves focus to its text. A question not on this page (another
 * page, a filter) is named without a link, and said to be elsewhere; outside the questions page, it is only named.
 */
function CardLink({ id, children }: { id: string; children: ReactNode }) {
  const page = useContext(PageQuestions);
  if (page === null) return <>{children}</>;
  if (!page.has(id)) {
    return (
      <>
        {children} <span className="li-meta">({COPY.notOnThisPage})</span>
      </>
    );
  }
  return (
    <a
      href={`#${questionCardId(id)}`}
      onClick={(e) => {
        const card = document.getElementById(questionCardId(id));
        if (!card) return;
        e.preventDefault();
        reveal(card);
        card.scrollIntoView?.({ block: 'start' });
        card.querySelector<HTMLElement>('[data-li-title]')?.focus();
      }}
    >
      {children}
    </a>
  );
}

/**
 * The nearest record group (`minimum_for_one_group`), as the command line gives it: the sentence, each answer it
 * needs by field and group (each a link to its card), what is recommended with its warning, the processing QC
 * verdict when it failed, and every field its record is missing now.
 */
function NearestRecord({ m, bundle }: { m: NonNullable<LocalProgress['minimum_for_one_group']>; bundle?: string }) {
  const names = useGroupNames();
  const qs = m.questions ?? [];
  const recommended = m.recommended ?? [];
  // the warnings are the recommendations' own words; said alone only when no recommendation carries them
  const warnings = recommended.length === 0 ? (m.warnings ?? []) : [];
  const missing = m.missing_required_now ?? [];
  return (
    <div className="li-progress" data-testid="li-nearest">
      <p className="li-note">
        <InlineCode text={nearestRecordText(m, m.group_id === null ? '' : groupName(m.group_id, names))} />
      </p>
      {m.processing_qc && <p className="li-warning">Processing QC: {m.processing_qc}.</p>}
      {qs.length > 0 && (
        <>
          <p className="li-meta">{COPY.nearestQuestions}:</p>
          <ul className="li-bullets" data-testid="li-nearest-questions">
            {qs.map((x) => (
              <li key={x.question_id}>
                <CardLink id={x.question_id}>{x.fields.map(fieldNoun).join(', ') || x.question_id}</CardLink>
                {onlyName(x.only, names) ? ` — for ${onlyName(x.only, names)}` : ''}
                {x.deferred ? ` (${COPY.deferredChip.toLowerCase()})` : ''}
              </li>
            ))}
          </ul>
        </>
      )}
      {recommended.length > 0 && (
        <>
          <p className="li-meta">{COPY.nearestRecommended}:</p>
          <ul className="li-bullets" data-testid="li-nearest-recommended">
            {recommended.map((r, i) => (
              <li key={`${r.question_id ?? 'none'}-${i}`}>
                {r.question_id ? (
                  <CardLink id={r.question_id}>{r.fields.map(fieldNoun).join(', ')}</CardLink>
                ) : (
                  r.fields.map(fieldNoun).join(', ')
                )}
                {onlyName(r.only, names) ? ` — for ${onlyName(r.only, names)}` : ''}: <span className="li-warning"><InlineCode text={r.why_page ?? r.why} /></span>
              </li>
            ))}
          </ul>
        </>
      )}
      {warnings.length > 0 && (
        <>
          <p className="li-meta">
            {COPY.nearestWarnings}
            {m.warnings_total && m.warnings_total > warnings.length ? ` (${warnings.length} of ${m.warnings_total})` : ''}:
          </p>
          <ul className="li-bullets" data-testid="li-nearest-warnings">
            {warnings.map((w) => (
              <li key={w} className="li-warning">
                <InlineCode text={w} />
              </li>
            ))}
          </ul>
        </>
      )}
      {bundle && m.decision_context?.confirm_the_group && (
        <QuestionContext items={m.decision_context.confirm_the_group} bundle={bundle} heading={COPY.contextConfirmGroup} />
      )}
      {bundle && m.decision_context?.approve_its_processing_result && (
        <QuestionContext items={m.decision_context.approve_its_processing_result} bundle={bundle} heading={COPY.contextApproveCurve} />
      )}
      {missing.length > 0 && (
        <details className="li-details">
          <summary>
            {COPY.nearestMissingNow} ({missing.length})
          </summary>
          <p className="li-meta">{missing.map((f) => `${fieldWords(f)} (${f})`).join(', ')}</p>
        </details>
      )}
    </div>
  );
}

/** `why`, with the beamtime question it names (`covered_by`) as a link to that card, in that question's words. */
function WhyText({ q }: { q: LocalQuestion }) {
  const page = useContext(PageQuestions);
  const cover = q.display.covered_by;
  const why = q.display.why ?? q.why;
  const parts = splitAtId(why, cover?.question_id);
  if (!cover || !cover.question_id || !parts) return <InlineCode text={why} />;
  // named as its own card is titled, when it is on this page; else in the server's words
  const covering = page?.get(cover.question_id);
  return (
    <>
      <InlineCode text={parts[0]} />
      <CardLink id={cover.question_id}>“{covering ? cardTitle(covering) : cover.text}”</CardLink>
      <InlineCode text={parts[1]} />
    </>
  );
}

// --- one question -----------------------------------------------------------------------------

function SuggestionItem({ s }: { s: LocalSuggestion }) {
  const value = shownValue(s.value);
  // the quote is shown only when it says more than the value it was read as
  const quote = s.quote && s.quote.trim() !== value ? s.quote : null;
  return (
    <div className="li-suggestion">
      <p className="li-suggestion-head">
        {s.acceptable && <span className="li-chip">{COPY.suggestedNotConfirmed}</span>}
        <span className="li-value">
          <span className="sr-only">Value: </span>
          <code>{value}</code>
        </span>
        <span className="li-meta">
          {s.who_label}
          {s.model_id ? ` (${s.model_id})` : ''}
        </span>
        {s.targets && s.targets > 1 ? <span className="li-meta">for {s.targets} of the values asked about</span> : null}
      </p>
      <p className="li-meta li-source">
        <span className="sr-only">File: </span>
        <span>{s.relative_path ?? 'file not recorded'}</span>
        {s.locator ? (
          <>
            {' · '}
            <span className="sr-only">Where in the file: </span>
            <span>{s.locator}</span>
          </>
        ) : null}
        {s.run_names && s.run_names.length > 0 ? ` · run ${namesText(s.run_names)}` : ''}
      </p>
      {quote && (
        <blockquote className="li-quote">
          <span className="sr-only">Quoted from the file: </span>
          {quote}
        </blockquote>
      )}
      {s.note && <p className="li-hint">{s.note}</p>}
    </div>
  );
}

/** One scope's own suggestion(s), each with who made it, its file and its quote. Never confirmed. */
function OwnSuggestions({ own, total }: { own: LocalOwnSuggestion[]; total?: number }) {
  if (own.length === 0) return <p className="li-meta">{COPY.groupNoSuggestion}</p>;
  return (
    <ul className="li-choices">
      {own.map((o, i) => (
        <li key={i} className="li-own">
          <span className="li-chip">{o.from_own_files === true ? COPY.groupOwnSuggestion : COPY.groupOtherSuggestion}</span>{' '}
          <code>{shownValue(o.value)}</code>
          {o.targets > 1 ? ` (for ${o.targets} runs)` : ''} — {o.who_label}
          {o.model_id ? ` (${o.model_id})` : ''}
          {o.relative_path || o.locator ? `, ${o.relative_path ?? 'file not recorded'} @ ${o.locator ?? 'no locator'}` : ''}
          <span className="li-provenance">{o.provenance_label}</span>
          {o.quote && (
            <blockquote className="li-quote">
              <span className="sr-only">Quoted from the file: </span>
              {o.quote}
            </blockquote>
          )}
        </li>
      ))}
      {total !== undefined && total > own.length && (
        <li className="li-meta">
          and {total - own.length} more suggestion(s) for this group
        </li>
      )}
    </ul>
  );
}

function ValueInput({
  id,
  rule,
  value,
  onChange,
  label,
}: {
  id: string;
  rule: LocalValueRule | null;
  value: string;
  onChange: (v: string) => void;
  label: string;
}) {
  const allowed = rule?.allowed ?? null;
  return (
    <div className="li-field">
      <label htmlFor={id}>
        {label}
        {rule?.unit ? ` (in ${rule.unit})` : ''}
      </label>
      {allowed ? (
        <select id={id} className="input li-select" value={value} onChange={(e) => onChange(e.target.value)}>
          <option value="">Choose one…</option>
          {allowed.map((a) => (
            <option key={answerText(a)} value={answerText(a)}>
              {shownValue(a)}
            </option>
          ))}
        </select>
      ) : (
        <span className="li-with-unit">
          <input
            id={id}
            className="input"
            value={value}
            maxLength={LOCAL_LIMITS.valueMax}
            inputMode={rule?.numeric ? 'decimal' : undefined}
            onChange={(e) => onChange(e.target.value)}
          />
          {rule?.unit && <span aria-hidden="true">{rule.unit}</span>}
        </span>
      )}
      {rule?.numeric && <p className="li-hint">A number{rule.integer ? ' (a whole number)' : ''}.</p>}
    </div>
  );
}

/** A form whose Enter (in its text field) does what its submit button does. */
function AnswerForm({ onAnswer, children }: { onAnswer: () => void; children: ReactNode }) {
  return (
    <form
      className="li-form"
      noValidate
      onSubmit={(e) => {
        e.preventDefault();
        onAnswer();
      }}
    >
      {children}
    </form>
  );
}

/**
 * Each run of one scope, from the QUESTION's own description of it, with what its files suggest —
 * and, marked, the runs whose files have no reading at all, which the answer is written to as well.
 * `null` when the question does not describe the scope run by run.
 */
function RunReadings({ scope }: { scope: LocalScope | undefined }) {
  if (!scope) return null;
  const perRun =
    (scope.per_target ?? []).length > 0
      ? (scope.per_target ?? []).map((t) => ({ key: t.target_id, name: t.run_name, own: t.own_suggestions }))
      : scope.target_count === 1 && scope.run_names.length === 1
        ? [{ key: scope.scope, name: scope.run_names[0], own: scope.own_suggestions ?? [] }]
        : [];
  if (perRun.length === 0) return null;
  const notListed = scope.target_count - perRun.length;
  return (
    <ul className="li-choices li-run-readings" data-testid="li-preview-runs">
      {perRun.map((r) => (
        <li key={r.key} data-no-reading={r.own.length === 0 ? 'true' : undefined}>
          <span className="li-run-names">Run {r.name ?? 'without a name'}</span>
          {r.own.length === 0 ? (
            <span className="li-meta">
              <span className="li-chip">{COPY.noReadingChip}</span> {COPY.previewNoReading}
            </span>
          ) : (
            <span className="li-meta">
              {COPY.previewHasReading} {[...new Set(r.own.map((o) => shownValue(o.value)))].join(' or ')}
            </span>
          )}
        </li>
      ))}
      {notListed > 0 && <li className="li-meta">and {notListed} more run(s) not listed here</li>}
    </ul>
  );
}

function PreviewBox({
  preview,
  scopes,
  busy,
  onWrite,
  onCancel,
  boxRef,
  titleId,
  readings = true,
}: {
  preview: ApiLocalAnswerPreview;
  scopes: LocalScope[];
  busy: boolean;
  onWrite: () => void;
  onCancel: () => void;
  boxRef: React.RefObject<HTMLDivElement>;
  titleId: string;
  /** The question compares each run's own reading with the answer (a field value): only then is a run said to have none. */
  readings?: boolean;
}) {
  const names = useGroupNames();
  const differing = preview.by_scope.filter((g) => g.differs);
  const otherValues = [
    ...new Set(
      differing.flatMap((g) => g.differing_targets.flatMap((t) => t.own_suggestions.map((o) => shownValue(o.value)))),
    ),
  ].filter((v) => v !== shownValue(preview.value));
  const byKey = new Map(scopes.map((sc) => [sc.scope, sc]));
  // a repeat of the answer already recorded (decide records nothing for it): nothing to write, so no Write button
  const nothingNew = preview.would_record.length === 0 && !preview.regroup_preview;
  // a few groups: every run is listed; many: each group's runs behind its own disclosure
  const inline = preview.by_scope.length <= 3;
  return (
    <div className="li-preview" role="group" tabIndex={-1} ref={boxRef} aria-labelledby={titleId}>
      <p id={titleId} className="li-preview-title">
        {nothingNew ? (
          `${COPY.previewNothing}.`
        ) : (
          <>
            {COPY.previewTitle} ({preview.by_scope.length} {preview.by_scope.length === 1 ? 'group' : 'groups'},{' '}
            {preview.would_record.length} value(s)):
          </>
        )}
      </p>
      {differing.length > 0 && (
        <p className="li-warning" data-testid="li-preview-differs">
          {differing.length} of these {preview.scopes_total} groups’ files suggest {otherValues.join(' or ')}, not{' '}
          {shownValue(preview.value)}. Writing this answer for all of them would record {shownValue(preview.value)} for those
          groups too.
        </p>
      )}
      <ul className="li-bullets">
        {preview.by_scope.map((g) => (
          <li key={g.scope} className={g.differs ? 'li-differs' : undefined}>
            {scopeName({ ...g, kind: g.scope === 'experiment' ? 'experiment' : g.scope.startsWith('group:') ? 'group' : 'run' }, names)}
            {g.run_names.length > 1 ? ` — ${namesText(g.run_names, g.run_count)}` : ''}
            {g.differs && (
              <>
                {' '}
                <span className="li-chip">{COPY.filesSuggestOtherwise}</span>
                <ul className="li-choices">
                  {g.differing_targets.map((t) => (
                    <li key={t.target_id}>
                      <span className="li-run-names">Run {t.run_name ?? 'without a name'}</span>
                      <OwnSuggestions own={t.own_suggestions} />
                    </li>
                  ))}
                </ul>
              </>
            )}
            {!g.compared && g.own_suggestions.length > 0 && <OwnSuggestions own={g.own_suggestions} />}
            {!readings ? null : inline ? (
              <RunReadings scope={byKey.get(g.scope)} />
            ) : (
              byKey.get(g.scope) && (
                <details className="li-details">
                  <summary>Its runs</summary>
                  <RunReadings scope={byKey.get(g.scope)} />
                </details>
              )
            )}
          </li>
        ))}
      </ul>
      {preview.unchanged.length > 0 && (
        <p className="li-meta">{preview.unchanged.length} value(s) already answered the same way, so not written again.</p>
      )}
      {preview.would_say && (
        <p className="li-note" data-testid="li-preview-would-say">
          <span className="li-meta">{COPY.wouldSay}:</span> {preview.would_say}
        </p>
      )}
      {preview.regroup_preview && (
        <p className="li-warning" data-testid="li-preview-regroup">
          {COPY.regroupPreview}: {preview.regroup_preview.statement}
        </p>
      )}
      {preview.kept_per_group_answers && preview.kept_per_group_answers.length > 0 && (
        <>
          <p className="li-meta">{COPY.keptPerGroup}:</p>
          <ul className="li-bullets" data-testid="li-preview-kept">
            {preview.kept_per_group_answers.map((k) => (
              <li key={k.group_id}>
                {groupName(k.group_id, names)} keeps {k.element} {k.edge}
              </li>
            ))}
          </ul>
        </>
      )}
      <p className="li-meta">
        {preview.value !== null && preview.value !== undefined && (
          <>
            Value: <code>{shownValue(preview.value)}</code>.{' '}
          </>
        )}
        {preview.statement}
      </p>
      <details className="li-details">
        <summary>{COPY.previewIds}</summary>
        <p className="li-meta li-ids">
          Written to: {preview.would_record.join(', ') || 'none'}
          {preview.unchanged.length > 0 ? `. Unchanged: ${preview.unchanged.join(', ')}` : ''}.
        </p>
      </details>
      <p className="li-actions">
        {!nothingNew && (
          <button type="button" className="btn btn-primary" disabled={busy} onClick={onWrite}>
            {COPY.previewWrite}
          </button>
        )}
        <button type="button" className="btn btn-secondary" disabled={busy} onClick={onCancel}>
          {COPY.previewCancel}
        </button>
      </p>
    </div>
  );
}

function PerGroupRow({
  g,
  busy,
  confirm,
  onAcceptOne,
  onAnswerThis,
}: {
  g: LocalScope;
  busy: boolean;
  confirm: boolean;
  onAcceptOne: (g: LocalScope, value: unknown) => void;
  onAnswerThis: (g: LocalScope) => void;
}) {
  const names = useGroupNames();
  const name = scopeName(g, names);
  const perRun = g.mixed && (g.per_target ?? []).length > 0;
  return (
    <tr>
      <th scope="row" className="li-col-group" title={g.group_id ? `group ${g.group_id}` : undefined}>
        <span className="li-run-names">{namesText(g.run_names, g.run_count, 3)}</span>
      </th>
      <td className="li-col-suggestion">
        {perRun ? (
          <ul className="li-choices" data-testid="li-per-run">
            {(g.per_target ?? []).map((t) => (
              <li key={t.target_id}>
                <span className="li-run-names">Run {t.run_name ?? 'without a name'}</span>
                <OwnSuggestions own={t.own_suggestions} />
              </li>
            ))}
          </ul>
        ) : (
          <OwnSuggestions own={g.own_suggestions ?? []} total={g.own_suggestions_total} />
        )}
      </td>
      <td className="li-col-actions">
        <ul className="li-choices">
          {/* one value for the whole group only where its runs agree; a mixed group is answered by the person */}
          {g.has_unanimous_value && !g.mixed && (
            <li>
              <button
                type="button"
                className="btn btn-secondary li-accept"
                disabled={busy}
                title={`${confirm ? 'Confirm' : 'Accept'} ${shownValue(g.unanimous_value)}`}
                onClick={() => onAcceptOne(g, g.unanimous_value)}
              >
                {confirm ? 'Confirm' : 'Accept'} {shownValue(g.unanimous_value)}
                <span className="sr-only"> for {name}</span>
              </button>
            </li>
          )}
          <li>
            <button type="button" className="btn btn-secondary li-accept" disabled={busy} onClick={() => onAnswerThis(g)}>
              {COPY.answerThisGroup}
              <span className="sr-only"> ({name})</span>
            </button>
          </li>
        </ul>
      </td>
    </tr>
  );
}

function PerGroupTable({
  groups,
  busy,
  titleId,
  confirm,
  onAcceptOne,
  onAcceptMany,
  onAnswerThis,
}: {
  groups: LocalScope[];
  busy: boolean;
  titleId: string;
  confirm: boolean;
  onAcceptOne: (g: LocalScope, value: unknown) => void;
  onAcceptMany: (value: unknown, scopes: string[]) => void;
  onAnswerThis: (g: LocalScope) => void;
}) {
  const { withSuggestion, mixed, without, counts, ownFiles } = groupBySuggestion(groups);
  const head = (
    <thead>
      <tr>
        <th scope="col">Runs (group)</th>
        <th scope="col">What its readings suggest</th>
        <th scope="col" className="li-col-actions">
          Answer
        </th>
      </tr>
    </thead>
  );
  const row = (g: LocalScope) => (
    <PerGroupRow key={g.scope} g={g} busy={busy} confirm={confirm} onAcceptOne={onAcceptOne} onAnswerThis={onAnswerThis} />
  );
  return (
    <div className="li-per-group" role="group" aria-labelledby={titleId}>
      <p className="li-warning">{COPY.suggestionsDiffer}</p>
      <h5 id={titleId} className="li-h5">
        {COPY.perGroupTitle} ({groups.length})
      </h5>
      <p className="li-meta" data-testid="li-suggestion-counts">
        {[
          ...counts.map((c) => `${shownValue(c.value)}: ${c.groups} group(s)`),
          ...(mixed.length ? [`runs disagree within the group: ${mixed.length} group(s)`] : []),
          `nothing suggested: ${without.length} group(s)`,
        ].join(' · ')}
      </p>
      {counts.some((c) => (ownFiles[c.key] ?? []).length > 0) && (
        <ul className="li-choices">
          {counts
            .filter((c) => (ownFiles[c.key] ?? []).length > 0)
            .map((c) => (
              <li key={c.key}>
                <button
                  type="button"
                  className="btn btn-secondary"
                  disabled={busy}
                  onClick={() => onAcceptMany(c.value, ownFiles[c.key])}
                >
                  {confirm ? 'Confirm' : 'Accept'} {shownValue(c.value)} for the {ownFiles[c.key].length} group(s) whose own files
                  all suggest it
                </button>
              </li>
            ))}
          <li className="li-hint">
            Each lists exactly those groups in a preview before anything is written. A group counts only when every
            one of its runs that suggests anything suggests this value from its own files.
          </li>
        </ul>
      )}
      {withSuggestion.length > 0 && (
        <table className="li-table li-table-groups">
          {head}
          <tbody>{withSuggestion.map(row)}</tbody>
        </table>
      )}
      {mixed.length > 0 && (
        <>
          <h5 className="li-h5">
            {COPY.mixedTitle} ({mixed.length})
          </h5>
          <p className="li-hint">{COPY.mixedNote}</p>
          <table className="li-table li-table-groups" data-testid="li-mixed-groups">
            {head}
            <tbody>{mixed.map(row)}</tbody>
          </table>
        </>
      )}
      {without.length > 0 && (
        <details className="li-details">
          <summary>
            {COPY.nothingSuggestedRows} ({without.length})
          </summary>
          <table className="li-table li-table-groups">
            {head}
            <tbody>{without.map(row)}</tbody>
          </table>
        </details>
      )}
    </div>
  );
}

interface SubmitScope {
  /** Exactly this one group (`only`). */
  scope?: string;
  /** Exactly these groups (`only_scopes`), always through the preview. */
  scopes?: string[];
  /** Preview first even for one group (an accepted value is written to every run of the group). */
  preview?: boolean;
}

function QuestionCard({
  q,
  handlers,
  answered,
  nested,
  row,
}: {
  q: LocalQuestion;
  handlers: WriteHandlers;
  /** An ANSWERED question: its current answers are shown, and its controls only once "Change answer" is chosen. */
  answered?: LocalAnsweredQuestion;
  /** The per-group questions this beamtime question answers at once: listed under it, each answerable on its own. */
  nested?: LocalQuestion[];
  /** A ROW of a per-sample card (`PerSampleCard`): the sample it is for, as its title; `chip` when its rows differ
   *  in whether they block. The card above it asks the question once. */
  row?: { label: string; chip: boolean };
}) {
  const d = q.display;
  const startTimes = d.answer_kind === 'start_times';
  const uid = useId();
  const names = useGroupNames();
  const fullText = d.text ?? q.text;
  // the plain layer (lib/plainQuestions): the server's own words stay one click away, under Details
  const plain = startTimes ? null : plainQuestion(q);
  // a question asked of one sample or one group says which, under its title (a row's title already is that)
  const sample =
    row !== undefined
      ? null
      : (sampleLabel(q) ??
        (q.scope.startsWith('group:') && !startTimes
          ? `For ${scopeName(d.scopes[0] ?? { kind: 'group', scope: q.scope, run_names: [], label: 'a group' }, names)}`
          : null));
  const Title = row !== undefined ? 'h5' : 'h4';
  // an answered card is its own card (the same question may come back as an open one, e.g. after a defer)
  const cardKey = answered ? `answered:${q.question_id}` : q.question_id;
  const [changing, setChanging] = useState(false);
  const showControls = answered === undefined || changing;
  const [kept, setKept] = useState<{ group_id: string; element: string; edge: string }[]>([]);
  const groups = perGroupScopes(q);
  const multi = groups.length > 1;
  // what changes how to answer, said beside the title (never behind Details): lib/plainQuestions.questionWarnings
  const warnings = startTimes ? [] : questionWarnings(q);
  // U1: where the groups' own files suggest different values, no scope is chosen for the person. Nor where the
  // question itself says one answer for all may be wrong (2026-11-17 review): groups whose files name no sample may
  // be different samples, and answers already given elsewhere differ. The person chooses; nothing is pre-selected.
  const perGroupFirst = q.partition === 'sample=unrecorded' || q.answers_differ === true;
  const [scopeMode, setScopeMode] = useState<'all' | 'one' | null>(multi && (d.suggestions_differ || perGroupFirst) ? null : 'all');
  // which group "This group only" is for: none until the person chooses one
  const [only, setOnly] = useState('');
  const [groupGone, setGroupGone] = useState(false);
  const [value, setValue] = useState('');
  const optionalFields = Object.keys(d.fields);
  const [field, setField] = useState(optionalFields[0] ?? '');
  // EARLIER ANSWERS (the answer memory, on by default): "Use this" only FILLS the answer box; the person still answers. While the
  // box holds exactly that value, the answer says it was confirmed from the earlier one (`from_earlier_answer`).
  const earlier = earlierAnswerLines(q);
  const [fromEarlier, setFromEarlier] = useState<EarlierAnswerLine | null>(null);
  const canUseEarlier = ['field_value', 'confirm_value', 'conflict', 'clock_zone', 'optional_values'].includes(d.answer_kind);
  function fillFromEarlier(line: EarlierAnswerLine) {
    if (d.answer_kind === 'optional_values') {
      if (!optionalFields.includes(line.field)) return;
      setField(line.field);
    }
    setValue(line.answer);
    setFromEarlier(line);
    setError(null);
    setStatus(COPY.earlierFilled);
  }
  const [positions, setPositions] = useState<number[]>([]);
  const [element, setElement] = useState(d.suggested_absorber?.element ?? '');
  const [edge, setEdge] = useState(d.suggested_absorber?.edge ?? '');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<{ text: string; n: number } | null>(null);
  const [status, setStatus] = useState('');
  const [recorded, setRecorded] = useState<string | null>(null);
  const [preview, setPreview] = useState<{ input: LocalAnswerInput; result: ApiLocalAnswerPreview } | null>(null);
  const previewRef = useRef<HTMLDivElement>(null);
  const errorRef = useRef<HTMLParagraphElement>(null);
  const titleRef = useRef<HTMLHeadingElement>(null);
  const opener = useRef<HTMLElement | null>(null);
  const valueId = `${uid}-v`;
  const zones = useMemo(() => (d.answer_kind === 'clock_zone' ? ianaZones() : []), [d.answer_kind]);

  /*
   * THE CHOSEN GROUP MUST STILL BE ASKED ABOUT. A question's id does not change when one of its
   * groups is answered, so after answering group A "this group only" the card stays mounted with A
   * chosen while A is no longer listed — the dropdown showed the first remaining group while the
   * next Answer sent A, which the server refused. The choice is cleared (a new one is required),
   * and the dropdown and what is sent read the same value.
   */
  const onlyListed = groups.some((g) => g.scope === only);
  const chosen = onlyListed ? only : '';
  useEffect(() => {
    if (only !== '' && !onlyListed) {
      setOnly('');
      setGroupGone(true);
    }
  }, [only, onlyListed]);

  useEffect(() => {
    if (preview) previewRef.current?.focus();
  }, [preview]);
  useEffect(() => {
    if (error) errorRef.current?.focus();
  }, [error]);

  const say = (text: string) => setError((cur) => ({ text, n: (cur?.n ?? 0) + 1 }));

  const acceptable = d.suggestions.filter((s) => s.acceptable);
  const others = d.suggestions.filter((s) => !s.acceptable);
  const fieldSuggestions = field ? (d.field_suggestions[field] ?? []) : [];
  const rule = d.answer_kind === 'optional_values' ? (d.fields[field] ?? null) : d.value_rule;
  const selected = groups.find((g) => g.scope === chosen);
  const perGroupTable = multi && d.suggestions_differ && (d.answer_kind === 'field_value' || d.answer_kind === 'confirm_value');

  function fail(err: unknown) {
    const code = localReasonCodeOf(err);
    if (statusOf(err) === 412) {
      // said HERE, on the card that was refused — another card's "Recorded" is not replaced
      say(COPY.staleWrite);
      handlers.onReread(cardKey, null);
      return;
    }
    if (statusOf(err) === 404 && code === 'not_found_in_bundle') {
      say(COPY.goneElsewhere);
      handlers.onReread(cardKey, COPY.goneElsewhere);
      return;
    }
    say(localReasonOf(err) ?? 'The answer could not be recorded. Nothing was written.');
  }

  // a long question is shortened at a word with an ellipsis, so the message never ends mid-word
  const shortText = clipAtWord(startTimes ? startTitle(q) : (d.text ?? q.text), 80);
  function recordedMessage(n: number) {
    return `Recorded ${n} answer(s) to “${shortText}”.`;
  }

  function written(result: ApiLocalAnswerRecorded, sentWith: string) {
    // decide's own plain statement ("Fe K recorded for 9 groups.", "Nothing new recorded: …"), as the command line
    // prints it; the server's count only when it says none. What a counter answer would do on the regroup follows.
    const said = result.result.statement?.trim();
    const base = said ? `“${shortText}”: ${said}` : recordedMessage(result.result.recorded.length);
    const regroup = result.result.regroup_preview?.statement;
    const message = regroup ? `${base} ${regroup}` : base;
    setRecorded(message);
    // a whole re-answer of the absorber question leaves the groups answered on their own as they are: named
    setKept(result.result.kept_per_group_answers ?? []);
    if (answered) setChanging(false);
    handlers.onWritten(cardKey, message, { sentWith, now: result.bundle_version });
  }

  async function submit(decision: string, extra: Partial<LocalAnswerInput> = {}, how: SubmitScope = {}) {
    setError(null);
    setStatus('');
    opener.current = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    if (!handlers.by.trim()) {
      // a clicked button may not hold focus (Safari, Firefox on macOS): then this card's own title is the place to come back to
      const el = opener.current;
      handlers.needName(el && el !== document.body && el.closest('[data-card-id]') ? el : titleRef.current);
      return;
    }
    if (how.scope === undefined && how.scopes === undefined && multi && scopeMode === null) {
      // the reason no scope was chosen for the person, said as it is (never another case's reason)
      say(
        q.partition === 'sample=unrecorded'
          ? COPY.chooseScopeUnrecorded
          : q.answers_differ === true
            ? COPY.chooseScopeAnswersDiffer
            : COPY.chooseScope,
      );
      return;
    }
    if (how.scope === undefined && how.scopes === undefined && multi && scopeMode === 'one' && !chosen) {
      say(groupGone ? COPY.groupGone : COPY.chooseGroup);
      return;
    }
    if (extra.element !== undefined && extra.element.trim().length > LOCAL_LIMITS.elementMax) {
      say(`Element: at most ${LOCAL_LIMITS.elementMax} characters (a chemical symbol, for example Fe).`);
      return;
    }
    const oneScope = how.scopes ? undefined : (how.scope ?? (multi && scopeMode === 'one' ? chosen : undefined));
    const input: LocalAnswerInput = {
      decision,
      by: handlers.by.trim(),
      expected_version: handlers.version,
      ...(oneScope ? { only: oneScope } : {}),
      ...(how.scopes ? { only_scopes: how.scopes } : {}),
      ...(d.answer_kind === 'optional_values' ? { field } : {}),
      ...extra,
      ...(extra.note !== undefined ? { note: clampText(extra.note, LOCAL_LIMITS.noteMax) } : {}),
      // only while the box still holds exactly the earlier answer "Use this" filled in (an edit makes it the person's own)
      ...(fromEarlier &&
      (decision === 'correct' || decision === 'set_clock_time_zone') &&
      extra.value === fromEarlier.answer &&
      (d.answer_kind !== 'optional_values' || field === fromEarlier.field)
        ? { from_earlier_answer: fromEarlier.entryId }
        : {}),
    };
    // every answer that writes to more than one run — several groups, a group of several runs, an
    // accepted value, or targets this page did not describe one by one — is previewed first, listing
    // every group and run; only an answer for exactly one run is written at once
    const oneGroup = oneScope ? groups.find((g) => g.scope === oneScope) : undefined;
    // a CHANGED answer always is: it replaces what is recorded, and the preview says what decide would do
    const needsPreview =
      answered !== undefined ||
      how.preview === true ||
      how.scopes !== undefined ||
      (oneScope !== undefined && (oneGroup?.target_count ?? 1) > 1) ||
      (oneScope === undefined && (multi || d.settles_many || d.targets_described < d.targets_total));
    setBusy(true);
    try {
      if (needsPreview) {
        const result = await api.previewLocalAnswer(handlers.name, q.question_id, input);
        setPreview({ input, result });
      } else {
        const result = await api.answerLocalQuestion(handlers.name, q.question_id, input);
        written(result, input.expected_version);
      }
    } catch (err) {
      fail(err);
    } finally {
      setBusy(false);
    }
  }

  async function confirmPreview() {
    if (!preview) return;
    setBusy(true);
    setError(null);
    const sentWith = preview.result.bundle_version;
    try {
      const result = await api.answerLocalQuestion(handlers.name, q.question_id, {
        ...preview.input,
        expected_version: sentWith,
      });
      setPreview(null);
      // the SERVER's count of what it recorded, never the preview's
      written(result, sentWith);
    } catch (err) {
      setPreview(null);
      fail(err);
    } finally {
      setBusy(false);
    }
  }

  function cancelPreview() {
    setPreview(null);
    setStatus(COPY.previewCancelled);
    // back to the control that opened the preview, if it is still there; else the question itself
    const back = opener.current;
    requestAnimationFrame(() => {
      if (back && back.isConnected && !(back as HTMLButtonElement).disabled) back.focus();
      else titleRef.current?.focus();
    });
  }

  // "I don't know" and "reject", through the same answer path and checks as every other answer — offered exactly
  // where the question's `allowed_decisions` lists them (never on a question listed for information only)
  const otherDecisions =
    d.answer_kind === 'informational' ? [] : (['defer', 'reject'] as const).filter((x) => q.allowed_decisions.includes(x));

  const answerButton = (primary = true) => (
    <p className="li-actions">
      <button type="submit" className={`btn ${primary ? 'btn-primary' : 'btn-secondary'}`} disabled={busy}>
        {COPY.answer}
      </button>
    </p>
  );

  const answerControls: ReactNode = (() => {
    switch (d.answer_kind) {
      case 'informational':
        return (
          <p className="li-hint" data-testid="li-informational">
            {COPY.informational}
          </p>
        );
      case 'start_times':
        return (
          <p className="li-actions">
            <button type="button" className="btn btn-primary" disabled={busy} onClick={() => submit('confirm')}>
              {COPY.startTimesUse}
            </button>
          </p>
        );
      case 'confirm_value':
        return (
          <>
            {d.distinct_extracted_values.length > 0 && (
              <p className="li-actions">
                <button type="button" className="btn btn-primary" disabled={busy} onClick={() => submit('confirm')}>
                  {COPY.acceptSuggestion}
                </button>
                <span className="li-meta">
                  Confirms each run’s own extracted value:{' '}
                  {d.distinct_extracted_values.map((v) => `${shownValue(v.value)} (${v.targets})`).join(', ')}.
                </span>
              </p>
            )}
            <AnswerForm onAnswer={() => submit('correct', { value })}>
              <ValueInput id={valueId} rule={rule} value={value} onChange={setValue} label={d.distinct_extracted_values.length > 0 ? 'Or correct it' : 'Your answer'} />
              {answerButton(d.distinct_extracted_values.length === 0)}
            </AnswerForm>
          </>
        );
      case 'conflict':
        return (
          <>
            {acceptable.length > 0 && (
              <ul className="li-choices">
                {acceptable.map((s, i) => (
                  <li key={i}>
                    <button
                      type="button"
                      className="btn btn-secondary"
                      disabled={busy}
                      onClick={() => submit('confirm', { value: answerText(s.value) })}
                    >
                      Use this reading: {shownValue(s.value)}
                    </button>
                  </li>
                ))}
              </ul>
            )}
            <AnswerForm onAnswer={() => submit('correct', { value })}>
              <ValueInput id={valueId} rule={rule} value={value} onChange={setValue} label="Or another value" />
              {answerButton()}
            </AnswerForm>
          </>
        );
      case 'optional_values':
        return (
          <AnswerForm onAnswer={() => submit('correct', { value })}>
            <div className="li-field">
              <label htmlFor={`${uid}-f`}>Field</label>
              <select id={`${uid}-f`} className="input li-select" value={field}
                onChange={(e) => {
                  // a value typed for one field is never sent for another (a list's box would show "Choose one…")
                  setField(e.target.value);
                  setValue('');
                }}
              >
                {optionalFields.map((f) => (
                  <option key={f} value={f}>
                    {f}
                  </option>
                ))}
              </select>
            </div>
            {fieldSuggestions.map((s, i) => (
              <SuggestionItem key={i} s={s} />
            ))}
            <ValueInput id={valueId} rule={rule} value={value} onChange={setValue} label="Value" />
            {answerButton()}
          </AnswerForm>
        );
      case 'counter_positions': {
        const asked = q.positions ?? [];
        const example = counterExample(fullText);
        return (
          <>
            {example && (
              <p className="li-meta" data-testid="li-counter-example">
                For example: <code>{example.name}</code> (the number asked about is {example.part}).
              </p>
            )}
            <p className="li-hint">{COPY.counterMeans}</p>
            {asked.length === 1 ? (
              <p className="li-actions">
                <button
                  type="button"
                  className="btn btn-primary"
                  disabled={busy}
                  onClick={() => submit('set_counter_positions', { positions: asked })}
                >
                  {COPY.counterYes}
                </button>
                <button type="button" className="btn btn-secondary" disabled={busy} onClick={() => submit('set_not_counter_positions')}>
                  {COPY.counterNo}
                </button>
              </p>
            ) : (
              <>
                <fieldset className="li-fieldset">
                  <legend>{COPY.counterWhich}</legend>
                  {asked.map((p) => (
                    <label key={p} className="li-check">
                      <input
                        type="checkbox"
                        checked={positions.includes(p)}
                        onChange={(e) =>
                          setPositions((cur) => (e.target.checked ? [...cur, p].sort((a, b) => a - b) : cur.filter((x) => x !== p)))
                        }
                      />
                      The {positionWords(p)} number
                    </label>
                  ))}
                </fieldset>
                <p className="li-actions">
                  <button
                    type="button"
                    className="btn btn-primary"
                    disabled={busy || positions.length === 0}
                    onClick={() => submit('set_counter_positions', { positions })}
                  >
                    {COPY.counterChecked}
                  </button>
                  <button type="button" className="btn btn-secondary" disabled={busy} onClick={() => submit('set_not_counter_positions')}>
                    {COPY.counterNone}
                  </button>
                </p>
              </>
            )}
            <p className="li-hint">{COPY.counterAfter}</p>
            <CommandBlock command={regroupCommand(handlers.name)} label="Command that groups the files again" />
          </>
        );
      }
      case 'clock_zone':
        return (
          <AnswerForm onAnswer={() => submit('set_clock_time_zone', { value })}>
            <div className="li-field">
              <label htmlFor={`${uid}-z`}>Time zone the instrument clock was set to (IANA name, e.g. America/Los_Angeles, or UTC)</label>
              <input id={`${uid}-z`} className="input" list={`${uid}-zones`} value={value} onChange={(e) => setValue(e.target.value)} />
              {zones.length > 0 && (
                <datalist id={`${uid}-zones`}>
                  {zones.map((z) => (
                    <option key={z} value={z} />
                  ))}
                </datalist>
              )}
              <p className="li-hint">No file states it, so nothing is suggested.</p>
            </div>
            {answerButton()}
          </AnswerForm>
        );
      case 'absorber':
        return (
          <AnswerForm onAnswer={() => submit('set_absorber', { element, edge })}>
            {d.suggested_absorber && (
              <p className="li-meta">
                <span className="li-chip">{COPY.suggestedNotConfirmed}</span> Element {d.suggested_absorber.element}, edge{' '}
                {d.suggested_absorber.edge} — {d.suggested_absorber.basis}.
              </p>
            )}
            <div className="li-row">
              <div className="li-field">
                <label htmlFor={`${uid}-el`}>Element</label>
                <input
                  id={`${uid}-el`}
                  className="input li-short"
                  value={element}
                  maxLength={LOCAL_LIMITS.elementMax}
                  onChange={(e) => setElement(e.target.value)}
                />
              </div>
              <div className="li-field">
                <label htmlFor={`${uid}-ed`}>Edge</label>
                <select id={`${uid}-ed`} className="input li-select" value={edge} onChange={(e) => setEdge(e.target.value)}>
                  <option value="">Choose…</option>
                  {ABSORBER_EDGES.map((e) => (
                    <option key={e} value={e}>
                      {e}
                    </option>
                  ))}
                </select>
              </div>
            </div>
            <p className="li-actions">
              <button type="submit" className="btn btn-primary" disabled={busy}>
                {d.suggested_absorber && element === d.suggested_absorber.element && edge === d.suggested_absorber.edge
                  ? COPY.acceptSuggestion
                  : COPY.answer}
              </button>
            </p>
          </AnswerForm>
        );
      case 'field_value':
      default:
        return (
          <>
            {acceptable.length > 0 && (
              <ul className="li-choices">
                {acceptable.map((s, i) => (
                  <li key={i}>
                    <button
                      type="button"
                      className="btn btn-secondary"
                      disabled={busy}
                      onClick={() =>
                        submit('correct', {
                          value: answerText(s.value),
                          note: `Accepted the suggestion shown (${s.who_label}${s.relative_path ? `, ${s.relative_path}` : ''}${s.locator ? ` @ ${s.locator}` : ''}).`,
                        })
                      }
                    >
                      {COPY.acceptSuggestion}: {shownValue(s.value)}
                    </button>
                  </li>
                ))}
              </ul>
            )}
            <AnswerForm onAnswer={() => submit('correct', { value })}>
              <ValueInput id={valueId} rule={rule} value={value} onChange={setValue} label="Your answer" />
              {answerButton()}
            </AnswerForm>
          </>
        );
    }
  })();

  return (
    <li
      className="li-card li-question"
      id={answered ? `${questionCardId(q.question_id)}-answered` : questionCardId(q.question_id)}
      aria-labelledby={`${uid}-t`}
      data-card-id={cardKey}
    >
      <div className="li-card-head">
        {(row === undefined || row.chip) && (
          <span className="li-chip">
            {answered ? COPY.answeredChip : q.blocking ? COPY.chipBlocks : q.tier === 2 ? COPY.chipAffectsRecord : COPY.chipOptional}
          </span>
        )}
        {q.deferred && <span className="li-chip">{COPY.deferredChip}</span>}
        {/* the section heading names the kind; an answered card and a nested one are not under it */}
        {(answered !== undefined || q.answered_at_once_by !== undefined) && (
          <span className="li-meta">{KIND_LABEL[q.kind] ?? q.kind}</span>
        )}
      </div>
      <Title id={`${uid}-t`} className={`${row !== undefined ? 'li-h5' : 'li-h4'} li-question-text`} tabIndex={-1} ref={titleRef} data-li-title>
        {startTimes ? startTitle(q) : row !== undefined ? row.label : plain ?? <InlineCode text={fullText} />}
      </Title>
      {sample && (
        <p className="li-meta" data-testid="li-sample">
          {sample}
        </p>
      )}
      {warnings.map((w, i) => (
        <p key={i} className="li-warning" data-testid="li-question-warning">
          {w}
        </p>
      ))}
      {q.deferred && (
        <p className="li-meta" data-testid="li-deferred" title={q.deferred.decided_utc ?? undefined}>
          {deferredText(q.deferred)}. It stays open and still counts.
        </p>
      )}
      {recorded && (
        <p className="li-recorded" tabIndex={-1} data-li-recorded>
          {COPY.answeredHere} {recorded}
        </p>
      )}
      {recorded && kept.length > 0 && (
        <>
          <p className="li-meta">{COPY.keptPerGroup}:</p>
          <ul className="li-bullets" data-testid="li-recorded-kept">
            {kept.map((k) => (
              <li key={k.group_id}>
                {groupName(k.group_id, names)} keeps {k.element} {k.edge}
              </li>
            ))}
          </ul>
        </>
      )}
      {answered && (
        <div className="li-current" data-testid="li-current-answers">
          <h5 className="li-h5">
            {COPY.currentAnswers}
            {answered.current_answers.length > 1 ? ` (${answered.current_answers.length} different answers)` : ''}
          </h5>
          <ul className="li-bullets">
            {answered.current_answers.map((a, i) => (
              <li key={a.decision_id ?? i}>{currentAnswerText(a, q.kind)}</li>
            ))}
          </ul>
        </div>
      )}
      {startTimes ? (
        <StartTimesFacts q={q} />
      ) : (
        <>
          <p className="li-meta li-facts">{reachText(q)}</p>
          {/* a question another one fills is said so, with a link to it: the one "why" a person acts on */}
          {d.covered_by && (
            <p className="li-why">
              <WhyText q={q} />
            </p>
          )}
          <details className="li-details" data-testid="li-question-details">
            <DetailsSummary about={row !== undefined ? `${cardTitle(q)} (${row.label})` : (plain ?? fullText)} />
            {q.target_field_path && (
              <p className="li-meta">
                {COPY.recordField}: <code>{q.target_field_path}</code>
              </p>
            )}
            {(plain !== null || row !== undefined) && (
              <p className="li-meta">
                <InlineCode text={fullText} />
              </p>
            )}
            {!d.covered_by && (
              <p className="li-meta">
                <WhyText q={q} />
              </p>
            )}
          </details>
        </>
      )}
      {!startTimes && d.record_run_names.length > 0 && (
        <details className="li-details li-runs">
          <summary>
            {COPY.runsListed} ({d.record_run_names.length === d.targets_total || d.targets_described === d.targets_total ? d.record_run_names.length : `${d.record_run_names.length}+`})
          </summary>
          <p className="li-meta">{d.record_run_names.join(', ')}</p>
        </details>
      )}

      {!startTimes && (acceptable.length > 0 || others.length > 0) && (
        <div className="li-suggestions">
          {acceptable.map((s, i) => (
            <SuggestionItem key={i} s={s} />
          ))}
          {d.suggestions_total > d.suggestions.length && (
            <p className="li-meta">
              Showing {d.suggestions.length} of {d.suggestions_total} suggestions and hints.
            </p>
          )}
          {others.length > 0 && (
            <details className="li-details">
              <summary>
                {COPY.otherReadings} ({others.length})
              </summary>
              {others.map((s, i) => (
                <SuggestionItem key={i} s={s} />
              ))}
            </details>
          )}
        </div>
      )}

      {answered && d.answer_kind !== 'informational' && (
        <p className="li-actions">
          <button
            type="button"
            className="btn btn-secondary"
            aria-expanded={changing}
            aria-controls={`${uid}-change`}
            onClick={() => setChanging((c) => !c)}
          >
            {changing ? COPY.keepAnswer : COPY.changeAnswer}
          </button>
        </p>
      )}

      <div id={`${uid}-change`} className="li-change" hidden={!showControls}>
      {perGroupTable && (
        <PerGroupTable
          groups={groups}
          busy={busy}
          titleId={`${uid}-pg`}
          confirm={d.answer_kind === 'confirm_value'}
          onAcceptOne={(g, v) =>
            d.answer_kind === 'confirm_value'
              ? // offered only where every run's own extracted value IS v, so confirming confirms v
                submit('confirm', {}, { scope: g.scope, preview: true })
              : submit(
                  'correct',
                  {
                    value: answerText(v),
                    note: `Accepted the value every run of this group with a reading suggests (${(g.own_suggestions ?? [])
                      .map((o) => `${o.provenance_label}; ${o.who_label}${o.relative_path ? `, ${o.relative_path}` : ''}${o.locator ? ` @ ${o.locator}` : ''}`)
                      .join(' | ')}).`,
                  },
                  { scope: g.scope, preview: true },
                )
          }
          onAcceptMany={(value, scopes) =>
            d.answer_kind === 'confirm_value'
              ? submit('confirm', {}, { scopes })
              : submit('correct', { value: answerText(value) }, { scopes })
          }
          onAnswerThis={(g) => {
            setScopeMode('one');
            setOnly(g.scope);
            setGroupGone(false);
            document.getElementById(valueId)?.focus();
          }}
        />
      )}

      {q.context && q.context.length > 0 && <QuestionContext items={q.context} bundle={handlers.name} />}

      {multi && d.answer_kind !== 'informational' && !startTimes && (
        <fieldset className="li-fieldset">
          <legend>Answer for</legend>
          <label className="li-radio">
            <input type="radio" name={`${uid}-scope`} checked={scopeMode === 'all'} onChange={() => setScopeMode('all')} />
            {COPY.sameForAll} ({groups.length})
          </label>
          <label className="li-radio">
            <input type="radio" name={`${uid}-scope`} checked={scopeMode === 'one'} onChange={() => setScopeMode('one')} />
            {COPY.thisGroupOnly}
          </label>
          {scopeMode === 'one' && (
            <>
              <select
                className="input li-select"
                aria-label="Which group"
                value={chosen}
                onChange={(e) => {
                  setOnly(e.target.value);
                  setGroupGone(false);
                }}
              >
                <option value="">Choose a group…</option>
                {groups.map((g) => (
                  <option key={g.scope} value={g.scope}>
                    {scopeName(g, names)}
                    {g.run_count && g.run_count > 1 ? ` (${g.run_count} runs)` : ''}
                  </option>
                ))}
              </select>
              {groupGone && !chosen && (
                <p className="li-hint" data-testid="li-group-gone">
                  {COPY.groupGone}
                </p>
              )}
              {selected && (
                <div className="li-selected-group" data-testid="li-selected-group">
                  <OwnSuggestions own={selected.own_suggestions ?? []} total={selected.own_suggestions_total} />
                </div>
              )}
            </>
          )}
        </fieldset>
      )}

      {earlier.lines.length > 0 && (
        <div className="li-earlier" data-testid="li-earlier-answers">
          <h5 className="li-h5">{COPY.earlierHeading}</h5>
          {earlier.disagree && (
            <p className="li-warning" data-testid="li-earlier-disagree">
              {earlier.disagree}
            </p>
          )}
          <ul className="li-bullets">
            {earlier.lines.map((line) => (
              <li key={`${line.field}:${line.entryId}`}>
                <span>{line.text}</span>{' '}
                {canUseEarlier && (
                  <button
                    type="button"
                    className="btn btn-secondary li-quiet"
                    disabled={busy}
                    aria-label={`${COPY.earlierUse}: ${line.answer}`}
                    onClick={() => fillFromEarlier(line)}
                  >
                    {COPY.earlierUse}
                  </button>
                )}
              </li>
            ))}
          </ul>
          <p className="li-hint">{COPY.earlierNote}</p>
        </div>
      )}

      {answerControls}

      {otherDecisions.length > 0 && (
        <div className="li-form" role="group" aria-label="Or record that you do not know, or reject">
          <p className="li-actions">
            {otherDecisions.includes('defer') && (
              <button
                type="button"
                className="btn btn-secondary li-quiet"
                disabled={busy}
                aria-describedby="li-defer-hint"
                title={COPY.deferHint}
                onClick={() => submit('defer')}
              >
                {COPY.defer}
              </button>
            )}
            {otherDecisions.includes('reject') && (
              <button
                type="button"
                className="btn btn-secondary li-quiet"
                disabled={busy}
                aria-describedby="li-reject-hint"
                title={COPY.rejectHint}
                onClick={() => submit('reject')}
              >
                {COPY.reject}
              </button>
            )}
          </p>
        </div>
      )}
      </div>

      {error && (
        <p key={error.n} className="li-error" role="alert" tabIndex={-1} ref={errorRef}>
          {error.text}
        </p>
      )}
      <p className="li-meta" role="status" data-testid="li-card-status">
        {status}
      </p>

      {preview && (
        <PreviewBox
          preview={preview.result}
          scopes={q.display.scopes}
          busy={busy}
          onWrite={confirmPreview}
          onCancel={cancelPreview}
          boxRef={previewRef}
          titleId={`${uid}-pv`}
          readings={d.answer_kind === 'field_value' || d.answer_kind === 'confirm_value' || d.answer_kind === 'optional_values'}
        />
      )}

      {startTimes && <StartTimesMore q={q} />}
      {nested && nested.length > 0 && (
        <details className="li-details li-nested">
          <summary>
            {COPY.startTimesEachGroup} ({nested.length})
          </summary>
          <ol className="li-list">
            {nested.map((n) => (
              <QuestionCard key={n.question_id} q={n} handlers={handlers} />
            ))}
          </ol>
        </details>
      )}
    </li>
  );
}

/**
 * THE SAME QUESTION, ASKED ONCE PER SAMPLE OR PER GROUP (e.g. the sample form for each sample the files name, or the
 * cell type for each group): one card that asks it once, with a row per sample or group. Each row is that sample's or
 * group's own question, answered through the same controls, preview and checks as any other card: only its title
 * (the sample or group) and its chip (shown when the rows differ) change.
 */
function RepeatedCard({ cluster, handlers }: { cluster: QuestionCluster; handlers: WriteHandlers }) {
  const uid = useId();
  const names = useGroupNames();
  const qs = cluster.questions;
  const first = qs[0];
  const uniform = qs.every((q) => q.blocking === first.blocking && q.tier === first.tier);
  const rowLabel = (q: LocalQuestion) =>
    cluster.by === 'sample'
      ? (sampleLabel(q) ?? q.question_id)
      : scopeName(q.display.scopes[0] ?? { kind: 'group', scope: q.scope, run_names: [], label: 'a group' }, names);
  // one label per row, each telling its row apart (a group can hold several disagreements about one field)
  const labels = clusterRowLabels(cluster, rowLabel);
  // how many groups (or samples), not how many questions
  const size = clusterSize(cluster);
  return (
    <li className="li-card li-question li-repeated" data-testid="li-repeated">
      {uniform && (
        <div className="li-card-head">
          <span className="li-chip">{first.blocking ? COPY.chipBlocks : first.tier === 2 ? COPY.chipAffectsRecord : COPY.chipOptional}</span>
        </div>
      )}
      <h4 id={`${uid}-t`} className="li-h4 li-question-text">
        <InlineCode text={cardTitle(first)} />
      </h4>
      <p className="li-meta" data-testid="li-repeated-count">
        Asked once for each {cluster.by}: {size} {size === 1 ? cluster.by : `${cluster.by}s`}
        {qs.length > size ? `, ${qs.length} questions` : ''}. Answer each one below.
      </p>
      <ol className="li-list li-repeated-rows">
        {qs.map((q, i) => (
          <QuestionCard key={q.question_id} q={q} handlers={handlers} row={{ label: labels[i], chip: !uniform }} />
        ))}
      </ol>
    </li>
  );
}

/** Who a question reaches, in a few words: "9 group(s), 9 run(s)", with the values only where they differ. */
function reachText(q: LocalQuestion): string {
  const { groups, runs, targets } = q.applies_to;
  const n = (k: number, one: string) => `${k.toLocaleString('en-US')} ${one}${k === 1 ? '' : 's'}`;
  if (runs === 0) return groups > 0 ? `${n(groups, 'group')} · the whole beamtime` : 'The whole beamtime';
  // values are counted only where they outnumber the runs (a run with several values); fewer says nothing useful
  return `For ${n(groups, 'group')}, ${n(runs, 'run')}${targets > runs ? `, ${n(targets, 'value')}` : ''}`;
}

/**
 * BEAMTIME CONTEXT under a question (`question_context`): the lines the files and my readings hold, the values each
 * run's files state, the group's processing plot and the documents' images — each with where it came from. It helps
 * the person answer; it is never the answer, and nothing in it is recorded or chosen.
 */
function QuestionContext({ items, bundle, heading }: { items: LocalContextItem[]; bundle: string; heading?: string }) {
  const headingId = useId();
  return (
    <section className="li-context" aria-labelledby={headingId} data-testid="li-context">
      <h5 className="li-h5" id={headingId}>
        {heading ?? COPY.contextHeading}
      </h5>
      <p className="li-hint">{COPY.contextNote}</p>
      <ul className="li-context-list">
        {items.map((item, n) => (
          <li key={`${item.kind}:${n}`} className="li-context-item" data-testid={`li-context-${item.kind}`}>
            <p className="li-context-label">{item.label}</p>
            <ContextBody item={item} bundle={bundle} />
            <p className="li-context-source">From {item.source}.</p>
          </li>
        ))}
      </ul>
    </section>
  );
}

function ContextBody({ item, bundle }: { item: LocalContextItem; bundle: string }) {
  switch (item.kind) {
    case 'quote':
      return (
        <figure className="li-context-quote">
          <blockquote>{item.quote}</blockquote>
          <figcaption>
            {item.path ?? 'a file'}
            {item.locator ? `, ${item.locator}` : ''}
          </figcaption>
        </figure>
      );
    case 'values': {
      const more = contextRowsText(item.rows.length, item.rows_total);
      return (
        <div className="li-context-table-wrap">
          <table className="li-context-table">
            <caption className="sr-only">{item.label}</caption>
            <thead>
              <tr>
                {item.columns.map((c) => (
                  <th key={c} scope="col">
                    {c}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {item.rows.map((row, r) => (
                <tr key={r}>
                  {row.map((cell, c) => (c === 0 ? <th key={c} scope="row">{cell}</th> : <td key={c}>{cell}</td>))}
                </tr>
              ))}
            </tbody>
          </table>
          {more && <p className="li-hint">{more}</p>}
          {item.note && <p className="li-hint">{item.note}</p>}
        </div>
      );
    }
    case 'plot':
    case 'image': {
      if (item.not_shown) {
        return (
          <p className="li-hint" data-testid="li-context-not-shown">
            {COPY.contextNotShown} {item.not_shown}.
          </p>
        );
      }
      const served = servedContextFile(item);
      if (!served || !item.path) {
        return (
          <p className="li-hint">
            {COPY.contextImageInFolder} <code>{item.path}</code>
          </p>
        );
      }
      return <ContextImage bundle={bundle} path={served.path} base={served.base} alt={item.alt ?? item.label} />;
    }
    case 'example_files':
      return (
        <>
          <ul className="li-bullets">
            {item.names.map((n) => (
              <li key={n}>
                <code>{n}</code>
              </li>
            ))}
          </ul>
          {contextRowsText(item.names.length, item.total) && <p className="li-hint">{contextRowsText(item.names.length, item.total)}</p>}
        </>
      );
    case 'table_row':
      return (
        <dl className="li-context-cells">
          {Object.entries(item.cells).map(([k, v]) => (
            <div key={k}>
              <dt>{k}</dt>
              <dd>{v}</dd>
            </div>
          ))}
          <div>
            <dt>Where</dt>
            <dd>
              {item.path ?? 'the logbook'}
              {item.locator ? `, ${item.locator}` : ''}
            </dd>
          </div>
        </dl>
      );
    default:
      return null;
  }
}

/** One plot or image, fetched with the local header (an `<img src>` cannot send it) and shown from an object URL —
 *  only a PNG or JPEG (`SHOWN_IMAGE_TYPES`), re-typed as that image: never an SVG, which would run as a page. */
function ContextImage({ bundle, path, base, alt }: { bundle: string; path: string; base: 'bundle' | 'notes'; alt: string }) {
  const [src, setSrc] = useState<string | null>(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    let url: string | null = null;
    let live = true;
    setSrc(null);
    setFailed(false);
    api
      .getLocalBundleFile(bundle, path, base)
      .then((blob) => {
        if (!live) return;
        const type = (blob.type || '').split(';')[0].trim().toLowerCase();
        if (typeof URL.createObjectURL !== 'function' || !SHOWN_IMAGE_TYPES.includes(type)) {
          setFailed(true);
          return;
        }
        url = URL.createObjectURL(new Blob([blob], { type }));
        setSrc(url);
      })
      .catch(() => live && setFailed(true));
    return () => {
      live = false;
      if (url && typeof URL.revokeObjectURL === 'function') URL.revokeObjectURL(url);
    };
  }, [bundle, path, base]);
  if (failed) return <p className="li-hint">{COPY.contextImageFailed}</p>;
  if (!src) return <p className="li-hint" role="status">{COPY.contextImageLoading}</p>;
  return <img className="li-context-image" src={src} alt={alt} loading="lazy" />;
}

/** The beamtime start-time question, asked as the choice it is. */
function startTitle(q: LocalQuestion): string {
  return `Use the time each file was created as the start time of ${q.applies_to.groups} groups?`;
}

/**
 * The beamtime-wide start-time question (`stated_utc_start_times`) in a few lines, from its own fields: what it
 * records, its reach, and the groups it does not reach with why. Its full wording is one click away.
 */
function StartTimesFacts({ q }: { q: LocalQuestion }) {
  const d = q.display;
  const gap = q.largest_file_to_first_scan_s;
  const max = q.max_file_to_first_scan_s;
  const canExport = (q.applies_to as { groups_that_can_export?: number }).groups_that_can_export;
  return (
    <>
      <p className="li-why">
        Each SPEC file states when it was created (#E, in UTC). This records that instant, from each group’s own file,
        as its start time.
        {gap !== undefined ? ` The first scan began at most ${Math.round(gap)} s later` : ''}
        {gap !== undefined && max !== undefined
          ? `; a run whose first scan began more than ${Math.round(max / 60)} min later is left out.`
          : gap !== undefined
            ? '.'
            : ''}
      </p>
      <p className="li-meta li-facts">
        {reachText(q)}
        {canExport !== undefined ? ` · ${canExport.toLocaleString('en-US')} of them can become records` : ''}
      </p>
      {d.suggestions.length > 0 && (
        <div className="li-examples">
          <p className="li-meta">{COPY.startTimesExamples}:</p>
          <ul className="li-bullets" data-testid="li-start-examples">
            {d.suggestions.map((x, i) => (
              <li key={i}>
                <code>{shownValue(x.value)}</code>
                <span className="li-meta">
                  {' '}
                  · {x.relative_path ?? 'file not recorded'}
                  {x.locator ? `, ${x.locator}` : ''}
                </span>
              </li>
            ))}
          </ul>
          {q.applies_to.groups > d.suggestions.length && (
            <p className="li-meta">and {q.applies_to.groups - d.suggestions.length} more, each from its own file.</p>
          )}
        </div>
      )}
    </>
  );
}

/** What the start-time card keeps one click away: the groups it does not reach, and its full wording. */
function StartTimesMore({ q }: { q: LocalQuestion }) {
  const names = useGroupNames();
  const notReached = q.not_reached ?? [];
  const text = q.display.text ?? q.text;
  return (
    <>
      {notReached.length > 0 && (
        <details className="li-details" data-testid="li-start-not-reached">
          <summary>
            {COPY.startTimesNotReached} ({notReached.length})
          </summary>
          <ul className="li-bullets">
            {notReached.map((x) => (
              <li key={x.question_id}>
                <CardLink id={x.question_id}>{groupName(x.group_id, names)}</CardLink>: <InlineCode text={x.reason} />
              </li>
            ))}
          </ul>
        </details>
      )}
      {text && (
        <details className="li-details" data-testid="li-question-details">
          <DetailsSummary about={startTitle(q)} />
          {q.target_field_path && (
            <p className="li-meta">
              {COPY.recordField}: <code>{q.target_field_path}</code>
            </p>
          )}
          <p className="li-meta">
            <InlineCode text={text} />
          </p>
        </details>
      )}
    </>
  );
}

// --- capture decisions -------------------------------------------------------------------------

function CaptureSection({ data, handlers }: { data: ApiLocalQuestions; handlers: WriteHandlers }) {
  const { merge_candidates: merges, athena_selections: athena } = data.capture;
  if (merges.length === 0 && athena.length === 0) return null;
  return (
    <section className="li-section" aria-labelledby="li-capture-title">
      <h3 id="li-capture-title" className="li-h3">
        {COPY.captureTitle}
      </h3>
      {merges.length > 0 && (
        <>
          <h4 className="li-h4">{COPY.mergeTitle}</h4>
          <p className="li-hint">{COPY.mergeAfter}</p>
          <CommandBlock command={regroupCommand(handlers.name)} label="Command that proposes the groups again" />
          <ol className="li-list">
            {merges.map((m) => (
              <MergeCard key={m.merge_candidate_id} m={m} handlers={handlers} />
            ))}
          </ol>
        </>
      )}
      {athena.length > 0 && (
        <>
          <h4 className="li-h4">{COPY.athenaTitle}</h4>
          <ol className="li-list">
            {athena.map((a) => (
              <AthenaCard key={a.processing_id} a={a} handlers={handlers} />
            ))}
          </ol>
        </>
      )}
    </section>
  );
}

function useDecision(id: string, handlers: WriteHandlers) {
  const cardRef = useRef<HTMLLIElement>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<{ text: string; n: number } | null>(null);
  const [recorded, setRecorded] = useState<string | null>(null);
  const say = (text: string) => setError((cur) => ({ text, n: (cur?.n ?? 0) + 1 }));
  async function record(input: Omit<Parameters<typeof api.recordLocalDecision>[1], 'by' | 'expected_version'>, done: string) {
    setError(null);
    if (!handlers.by.trim()) {
      // as in a question card: a button that was not focused by the click falls back to this card's own title
      const el = document.activeElement;
      handlers.needName(
        el instanceof HTMLElement && el !== document.body && el.closest('[data-card-id]')
          ? el
          : cardRef.current?.querySelector<HTMLElement>('[data-li-title]'),
      );
      return;
    }
    setBusy(true);
    const sentWith = handlers.version;
    try {
      const result = await api.recordLocalDecision(handlers.name, { ...input, by: handlers.by.trim(), expected_version: sentWith });
      // decide's own plain statement, as the command line prints it; the page's own sentence only when it says none
      const said = result.result.statement?.trim() || done;
      setRecorded(said);
      handlers.onWritten(id, said, { sentWith, now: result.bundle_version });
    } catch (err) {
      if (statusOf(err) === 412) {
        say(COPY.staleWrite);
        handlers.onReread(id, null);
      } else if (statusOf(err) === 404 && localReasonCodeOf(err) === 'not_found_in_bundle') {
        say(COPY.goneElsewhere);
        handlers.onReread(id, COPY.goneElsewhere);
      } else {
        say(localReasonOf(err) ?? 'The decision could not be recorded. Nothing was written.');
      }
    } finally {
      setBusy(false);
    }
  }
  const feedback = (
    <>
      {recorded && (
        <p className="li-recorded" tabIndex={-1} data-li-recorded>
          {COPY.answeredHere} {recorded}
        </p>
      )}
      {error && (
        <p key={error.n} className="li-error" role="alert">
          {error.text}
        </p>
      )}
    </>
  );
  return { busy, record, feedback, cardRef };
}

function MergeCard({ m, handlers }: { m: LocalMergeCandidate; handlers: WriteHandlers }) {
  const { busy, record, feedback, cardRef } = useDecision(m.merge_candidate_id, handlers);
  const names = useGroupNames();
  const [first, ...rest] = m.group_ids;
  const named = m.group_ids.map((id) => groupName(id, names, m.groups.find((g) => g.group_id === id)?.run_names)).join(', ');
  return (
    <li className="li-card" data-card-id={m.merge_candidate_id} ref={cardRef}>
      <p className="li-question-text" tabIndex={-1} data-li-title>
        {COPY.mergeAsk}
      </p>
      <ul className="li-bullets">
        {m.groups.map((g) => (
          <li key={g.group_id}>
            {groupName(g.group_id, names, g.run_names)}: {namesText(g.run_names)}
          </li>
        ))}
      </ul>
      <details className="li-details">
        <DetailsSummary about={`merging ${named}`} />
        {m.question && (
          <p className="li-meta">
            <InlineCode text={m.question} />
          </p>
        )}
        <p className="li-meta li-ids">Groups: {m.group_ids.join(', ')}</p>
      </details>
      <p className="li-actions">
        <button
          type="button"
          className="btn btn-secondary"
          disabled={busy}
          onClick={() => record({ target: m.merge_candidate_id, decision: 'keep_apart' }, `Recorded: ${named} stay apart.`)}
        >
          {COPY.keepApart}
        </button>
        {first && rest.length > 0 && (
          <button
            type="button"
            className="btn btn-secondary"
            disabled={busy}
            onClick={() => record({ target: first, decision: 'merge', merge_with: rest }, `Recorded: merge ${named}.`)}
          >
            {COPY.mergeThem}
          </button>
        )}
      </p>
      {feedback}
    </li>
  );
}

function AthenaCard({ a, handlers }: { a: LocalAthenaSelection; handlers: WriteHandlers }) {
  const { busy, record, feedback, cardRef } = useDecision(a.processing_id, handlers);
  const [version, setVersion] = useState(a.versions[0]?.version_id ?? '');
  const id = useId();
  return (
    <li className="li-card" data-card-id={a.processing_id} ref={cardRef}>
      <p className="li-question-text" tabIndex={-1} data-li-title>
        {COPY.athenaQuestion} {a.processing_id}
        {a.run_names.length ? ` (runs ${namesText(a.run_names)})` : ''}?
      </p>
      <div className="li-field">
        <label htmlFor={id}>Athena version</label>
        <select id={id} className="input li-select" value={version} onChange={(e) => setVersion(e.target.value)}>
          {a.versions.map((v) => (
            <option key={v.version_id} value={v.version_id}>
              {v.version_id}
              {v.project_file ? ` — ${v.project_file}` : ''}
              {v.athena_group ? ` (${v.athena_group})` : ''}
            </option>
          ))}
        </select>
      </div>
      <p className="li-actions">
        <button
          type="button"
          className="btn btn-primary"
          disabled={busy || !version}
          onClick={() =>
            record({ target: a.processing_id, decision: 'select_athena_version', value: version }, `Recorded: ${version} is the final result.`)
          }
        >
          {COPY.selectAthena}
        </button>
      </p>
      {feedback}
    </li>
  );
}
