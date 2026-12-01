# ISAAC Product Decision Register

**Canonical, multi-session.** One row per decision. Update this file in the same PR as any slice
that changes a row. Never restate a decision elsewhere — link to its ID.

**Created:** 2026-09-12 · **Last updated:** 2026-09-23 (§B7 added — hosted-QA redesign and Angel's 2026-09-22 answers)

> ## REVISION 2026-09-12 — IMPLEMENTATION AUTHORIZED
> Krish approved moving from planning into implementation. The planning gate is **CLEARED**.
> External-owner, security, migration and data-governance boundaries are **UNCHANGED**.
> Eight decisions moved from `PROPOSED`/`OPEN` to `CONFIRMED`; three were *narrowed*, and two were
> **reversed or hardened against my planning recommendation** — those two are marked `SUPERSEDES MY
> PROPOSAL` so a reader can see that the owner overrode the plan rather than ratifying it.
> Source: `2026-09-12-plan-review-and-revisions.md`.

**Status vocabulary:** `HARD CONSTRAINT` · `CONFIRMED CURRENT` · `USER PREFERENCE` · `PROPOSED` ·
`OPEN — NEEDS KRISH` · `OPEN — NEEDS EXTERNAL OWNER` · `SUPERSEDED` · `REJECTED` ·
`CONFLICTING EVIDENCE` · `UNKNOWN`

**Rule this register exists to enforce:** a decision recorded here is *evidence that the decision
was taken*, not evidence that it was correct or that it was delivered. Where the basis is an owner
instruction relayed in-session, the row says so, because this repository cannot witness a
conversation.

---

## A. Carried forward — hard constraints this scope change does NOT touch

| ID | Decision | Status | Basis / evidence |
|---|---|---|---|
| **D1** | One Run → exactly one ISAAC record | HARD CONSTRAINT | scalar conditions + per-record QC make multi-Run records scientifically wrong |
| **D2** | Inherit by reference; overrides explicit | HARD CONSTRAINT | avoids copied/stale shared values |
| **D3** | `submitted` is stored; other workflow status is derived | CONFIRMED CURRENT | `workflow.py::derive_workflow` |
| **D4** | Submit N records atomically | HARD CONSTRAINT | partial submission misrepresents completeness |
| **D5** | References + hashes, never file bytes, in the official record | HARD CONSTRAINT | schema models pointers; `assets[]` header states "NO BYTES, EVER" |
| **D7** | Runs / revisions as relational rows with JSONB documents | CONFIRMED architecture | avoids rewriting one Experiment blob per keystroke |
| **T1** | Deterministic validation is the truth plane; the Record Validator **stays** and is not weakened | HARD CONSTRAINT | `CLAUDE.md` §1–§3, §13; reaffirmed by the 2026-09-12 directive |
| **T2** | No model output in the truth path | HARD CONSTRAINT | `ai-integration-decision-packet.md` §6 |
| **T3** | No external agent performs final Submit | HARD CONSTRAINT / REJECTED alternative | scientist is final authority |
| **T4** | Client-supplied identity is never authoritative | HARD CONSTRAINT | `identity-trust-contract.md`; Dean 2026-08-12 |
| **T5** | Missing facts stay missing; ambiguity stays visibly uncertain until a scientist accepts | HARD CONSTRAINT | `CLAUDE.md` §5 |
| **T6** | Fail closed when identity or provider trust is absent; no fake `Connected` | HARD CONSTRAINT | §6/§9 of the AI packet |
| **T7** | Graphify is memory/query, never truth | CONFIRMED CURRENT (Graphify-as-truth REJECTED) | `CLAUDE.md` §7 |
| **T8** | Tutorial / worked-example sessions are never persisted as ordinary experiments | HARD CONSTRAINT | enforced in three places; observed intact this session |
| **R1** | `POST /ingestion/csv/preview` has **no apply route**, by decision | CONFIRMED CURRENT — **a committed human decision, NOT residual work** | `routes.py:11917`; re-verified 2026-09-12 |
| **R2** | Claude embedded inside ISAAC via MCP | **REJECTED as technically false** | MCP is client→server; ISAAC cannot call Claude over that connection |
| **R3** | A public/personal Claude Artifact as a production workaround | REJECTED | private Team artifact / deep link only, if approved |
| **R4** | Replacing the SLAC deployment with Railway/Vercel | REJECTED | personal deploys are legacy, pending Krish's retirement decision |
| **R5** | `Submit Anyway` | REJECTED | — |
| **R6** | MCP Submit / delete / migration / governance tools | REJECTED | — |
| **R7** | One continuously expanding record page | REJECTED / SUPERSEDED | 2026-09-03 UX direction; the four-workspace split implements the replacement |
| **R8** | Preserve existing developer-owned service identities (GitHub/Railway/Vercel) | HARD CONSTRAINT | `CLAUDE.md` §17 |

## B. New — taken by the 2026-09-12 scope directive

| ID | Decision | Status | Basis | Consequence |
|---|---|---|---|---|
| **DEC-01** | ISAAC narrows to two scientist jobs — capture new science, recover historical science — converging on one Experiment Library | **USER PREFERENCE / CONFIRMED by owner directive 2026-09-12** | owner instruction relayed in-session; **repository cannot witness it** | several working capabilities stop being first-class; none is deleted by that fact |
| **DEC-02** | The ISAAC website stays the canonical durable workspace; Claude is one interaction surface, not the product | **CONFIRMED by owner directive** | same | the settling test: a scientist must understand an Experiment from ISAAC alone six months later, without the Claude conversation |
| **DEC-03** | The Experiment Library becomes the website home and a core responsibility | **CONFIRMED by owner directive** | same | requires a list-payload extension before any screen work — see **DEC-07** |
| **DEC-04** | Evidence Graph is removed from **primary scientist navigation**; underlying provenance relationships are retained | **CONFIRMED 2026-09-12** | directive §40; my measurement: the Graph workspace is the most control-dense surface in the record screen (34 buttons, 145 text elements) | depth of removal is **DEC-11**; backend removal requires dependency analysis first |
| **DEC-05** | Final labels for top-level and Experiment-level navigation | **CONFIRMED 2026-09-12** — top level `Experiments / Historical Import / Settings`; Experiment `Overview / Runs / Capture / Review / Record` | my proposal: `Experiments` / `Historical Import` / `Settings`, and `Overview / Runs / Capture / Review / Record` | must be reconciled with the app's established language (prior direction used `Lab Records`, `Experiment Details`, `Capture & Proposals`, `Review Evidence`, `Review Export`) |
| **DEC-06** | Folder storage shape | **OPEN — engineering, resolved in the data-model workstream** | strong prior: **no new table** (a feature needing a migration does not work until an operator acts — a hard stop no agent can lift) | if a new table is required, it needs a new committed `CLAUDE.md` §15 sentence **plus** an owner-approved packet **plus** an operator action |
| **DEC-07** | Extend `GET /api/experiments` before redesigning the Library screen | **CONFIRMED 2026-09-12** — with the added constraint: **do not invent `Last Updated` if the backend cannot provide it**; server counts are totals, never client array lengths | measured: the payload carries no run count, no technique/beamline, and **no `updated_utc`** — so "sort by Last Updated" is not implementable today | this is the first implementation slice; the screen cannot be honest without it |
| **DEC-08** | `Review` becomes its own Experiment workspace, consolidating proposals, ambiguities, conflicts, unmapped notes, missing info and export readiness | **PROPOSED** | those six live in four different places today | the largest single IA simplification available; prerequisite for one review experience across all ingestion sources |
| **DEC-09** | Whether a cross-Experiment "Needs Review" queue is first-class navigation | **CONFIRMED 2026-09-12 — it is NOT.** `Needs Review` and `Recent` are **Library views/filters**, not top-level destinations | promoting a lens to a peer destination is what produced the current 21-destination census | recommendation: start as a filter chip on `Experiments`, promote only on evidence of use |
| **DEC-10** | Native ISAAC microphone capture is **retained** and polished, with its role stated | **CONFIRMED 2026-09-12** | four PRs of recent work; an orphaned-microphone defect was found and fixed; playback shipped | role: manual recording + typed/pasted transcript + fallback + foundation for a future approved provider. **Automatic transcription must never be implied** — every provider answers `501` and `audio_ref` is an integer no provider can dereference |
| **DEC-11** | Depth of Evidence Graph removal | **CONFIRMED 2026-09-12, ORDERED:** (1) add provenance parity outside the Graph; (2) prove `derived_from`/source relationships stay discoverable; (3) remove from primary navigation; (4) **if the dependency recheck is still clean, delete the unused frontend visualization/lib/CSS/tests**; (5) preserve backend/source provenance structures; (6) old `?view=graph` deep links degrade safely | dependency analysis pending | deletion is not a substitute for understanding |
| **DEC-12** | Historical Import raw-source retention model | **CONFIRMED 2026-09-12: Option A (reference-first) now; Option C (ephemeral parse) for parser development; Option B deferred; Option D ruled out for real data** | Option A costs zero new code and reuses the shipped `assets[]` pointer-only feature; Option C mirrors the already-approved "one short-lived read, sanitized output only" pattern; Option B needs infra approval and there is no corpus to justify it; **Option D — a live model reading real scientific files — is exactly what Dean's D1–D9 deferral withholds** | revisit if the corpus arrives with a reproducibility requirement Option A cannot meet |
| **DEC-13** | BL15-2 as the first Historical Import pilot | **THE PILOT DECISION IS CLOSED — CONFIRMED 2026-09-12.** What remains blocked is the **corpus and expert ground truth only** (`EXT-10`), which is a data availability problem, not a product question. Build the shell, source model, provenance, Review integration, parser *interfaces* and synthetic harness **now**; format-specific parser behaviour waits for representative data | **measured 2026-09-12: this repository contains no historical BL15-2 material at all** — zero `.mac`, zero `.xlsx`/`.xls`; everything beamline-shaped in `examples/` is generated by `scripts/make_synthetic_examples.py` with fictional people and a fictional year-2099 session; `openpyxl` is not a dependency | **no `.mac` parser may be designed before a representative file exists.** §5 forbids designing against assumptions. The first Pillar 2 deliverable is a data request |
| **DEC-14** | Capture is a sidebar destination, **not** a workflow step | **CONFIRMED (carried forward)** | no derivable criterion for "capture is finished"; `notes >= 1` would invent one and nag records that need none; `workflow.py:128-149` already argued this for submission | no tick, no lock, no ordering, no `aria-current="step"` |
| **DEC-15** | The ambiguity / candidate model is **unified** across live voice, historical import, assistant output and CSV ingestion | **CONFIRMED 2026-09-12** | they are one problem: multiple sources offer candidate information not yet accepted as truth | the alternative — four ambiguity systems — is the outcome to design against. A justified reason not to unify must be named, not assumed |
| **DEC-16** | Ambiguity is an **assistant-side (draft/sidecar) construct**; a single value must be chosen before export unless the official schema natively represents uncertainty at that path | **CONFIRMED 2026-09-12 — and the verification landed:** the schema's ONLY uncertainty path is `$.descriptors.outputs[].descriptors[].uncertainty`, which is descriptor-only, so `context.temperature_K` has no such sibling. **Never encode "425 maybe 430" as a continuous range to fit the schema** | §5 forbids inventing range semantics | if the schema has no native representation, the candidate set never reaches an official record — and that is correct, not a limitation |
| **DEC-17** | Orchestrator model for this programme | **CONFIRMED + NARROWED 2026-09-12: Fable 5.1 is PRIMARY.** Opus 5 is a **disclosed fallback only when Fable is unavailable and the substitution is approved** — it must be recorded in the ledger session header, orchestrator-only discipline preserved, and **no other model may be silently substituted** | owner selected "proceed on Opus 5" when told this session is `claude-opus-5[1m]` and not Fable 5.1 | `CLAUDE.md` §10 already ratifies an Opus orchestrator as the standing fallback; orchestrator-only discipline retained |
| **DEC-18** | Sub-agent ceiling for this programme | **CONFIRMED + SHARPENED 2026-09-12: five TOTAL subordinate agents per top-level session** — not five per sub-agent, not five plus nested, not five implementers plus extra reviewers. **Nested spawning is forbidden.** Reviewers count. **Do not immediately spend all five — reserve review capacity.** If the programme needs more, checkpoint in the ledger and resume in a new top-level session with a fresh ceiling of five | owner: "spawn only 5 subagents don't let them spend 5 more" | **five total, not five concurrent**; nested spawning forbidden and the constraint was relayed to every running agent. Reviewer agents count. Consequence already paid: Impeccable's `critique` ran single-context and is bannered `⚠️ DEGRADED` |

## B2. Decisions added or hardened by the 2026-09-12 revision

Five of these did not exist in the planning package. **Two of them override what I recommended**,
and they are marked so a reader can see the owner corrected the plan rather than ratifying it.

| ID | Decision | Status | Basis / consequence |
|---|---|---|---|
| **DEC-19** | **Project Memory and Statistics are demoted out of primary scientist navigation.** Project Memory moves under `Settings → Advanced/Developer`; useful `My Stats` information may merge into the Library; `General ISAAC` information moves to Settings. | **CONFIRMED 2026-09-12** | I *raised* Project Memory as a question (`UX-015`) because the original directive did not name it. The owner answered it. **Capability and tests are PRESERVED** — demotion is a navigation decision; deletion would be a separate one. Measured stake: ~7,800 lines and **578 test cases**, the largest single test mass in the app, for a graph of this repository's own source code. |
| **DEC-20** | **Folders v1 is a migration-free VIRTUAL NESTED PATH-LABEL model on Experiment application state** — not a Drive-style container model. A path **materializes when at least one Experiment is assigned to it**. | **CONFIRMED + NARROWED 2026-09-12** | v1 **must** support: assign/create a folder path while creating, moving or importing · nested paths · breadcrumbs · browse · cross-folder search · clear/move. v1 **must not pretend** to have: durable empty folder entities · folder ACLs · sharing · folder ownership · **atomic folder rename**. Those need a separate persistence/identity decision *if later shown necessary*. **This supersedes my "ship create/move/delete, defer rename" framing** — the honest v1 has no durable folder entity to delete. Invariant unchanged: folder state must never reach an exported record or sidecar, and must not alter scientific metadata, record identity, Run values, validation result, or `content_signature`. |
| **DEC-21** | **A submitted snapshot is IMMUTABLE. The Experiment workspace may accumulate "Current Working Changes" after submission and later create the next immutable snapshot.** | **CONFIRMED + CORRECTED 2026-09-12** | **SUPERSEDES MY PROPOSAL.** I recommended reinterpreting the operation as *"keep editing, then submit again"* — which is mechanically what happens, but describing it that way **understates the modelling requirement**. The UI must explicitly distinguish **`Last Submitted Revision`** from **`Current Working Changes`** and expose revision history. **Never describe the historical submitted revision as mutable.** Tasks: `REV-001`, `REV-002`. The rename trap must be surfaced, not hidden: a rename does **not** move `content_signature`, so submit → rename → resubmit yields `409 already_submitted`. |
| **DEC-22** | **Claude/LLM semantic reconstruction over REAL historical scientific files is BLOCKED pending institutional data/provider/egress approval — not rejected.** | **CONFIRMED 2026-09-12** | Build the provider-neutral seam and the synthetic/authorized test path **now** (`HIST-003a`, unblocked). Activate for real data only after approval (`HIST-003b`, blocked). **Do NOT use personal Claude uploads or a personal self-service connector as a governance workaround for real SLAC data.** This is a narrowing of my Option-D "ruled out" language: ruled out *for now*, by governance, with the seam built. |
| **DEC-23** | **Authless remote MCP is REJECTED for production ISAAC scientific data**, even though Anthropic documents it as supported. | **CONFIRMED 2026-09-12** | **SUPERSEDES MY PROPOSAL.** I surfaced vendor-permitted authless MCP as *"a stronger, cheaper argument to put to Dean"* (`MCP-009`). The owner rejected that framing: **trusted attribution is load-bearing**, so vendor permission is not a reason to drop it. Authless mode may be used **only for explicitly approved local/synthetic/non-sensitive smoke testing** — never as a governance shortcut. `MCP-009` is therefore **REJECTED as a production route** and survives only as the local-smoke-test caveat. |
| **DEC-24** | **"Zero migrations" is a migration-free TARGET, not a promise.** | **CONFIRMED + SOFTENED 2026-09-12** | My plan asserted zero migrations across all 31 PRs "by design rather than luck". That stands as an intent, but must not become pressure to force a requirement into an unsuitable existing structure. If fresh implementation evidence proves a safe requirement cannot be represented in existing approved state: **stop that slice**, document the evidence, add the required committed authorization sentence, prepare forward/rollback/test evidence and an operator packet, **do not apply it yourself**, and continue unrelated unblocked work. Never rewrite an applied migration. |

## B3. Decisions taken by the 2026-09-15 owner direction

**Eleven decisions, and TWO OF THEM REVERSE A DECISION IN THE TABLE ABOVE.** They are recorded as
reversals rather than folded in silently, because `DEC-19` and `DEC-05` are exactly the kind of
committed row a future session builds against.

**PROVENANCE, stated because a repository cannot witness a conversation.** Every row here reaches
the repository as an **owner instruction relayed in-session**, the same evidentiary class as
`DEC-01`…`DEC-24`. No transcript, packet or evidence file backs it, and authorship witnesses
nothing — every commit here is authored by the project owner with Claude co-authored, so a commit
author cannot distinguish a granted direction from an assumed one. What a reader CAN check
mechanically is the boundary: each row is dated, names what it does and does not cover, and
carries the measurement it rests on where one exists. **Only Krish can confirm the instruction was
given.**

| ID | Decision | Status | Basis | Consequence |
|---|---|---|---|---|
| **DEC-25** | **Statistics RETURNS to the primary scientist sidebar.** | **CONFIRMED 2026-09-15 — REVERSES the Statistics half of `DEC-19`** | owner instruction: *"Return Statistics to the primary sidebar … This is a newer product-owner decision and supersedes the earlier plan to demote it completely."* | **`UX-017`'s measurement is NOT retracted — it becomes the acceptance bar.** It measured the SCREEN (3,820 px, 422 visible text elements) and concluded the slot was unearned; that was an answer about a screen, and the slot is a question about a destination. So the promotion carries an obligation, written into `LeftNav.tsx` beside the item: **Statistics earns the slot only once the page is scientist-first.** Shipped in `d7780b53`; the redesign is a separate slice. |
| **DEC-26** | **Project Memory STAYS OUT of primary scientist navigation.** | **RE-AFFIRMED 2026-09-15** | owner: *"Do NOT return Project Memory to the primary scientist sidebar"* — it is source-code/Graphify/developer memory tooling, not a scientist's day-to-day job | The other half of `DEC-19` is untouched. Capability and its ~578 test cases are preserved; this remains a navigation decision and not a deletion one. `statistics-nav.test.tsx` now pins the ASYMMETRY — one of the two 2026-09-13 demotions is reversed and the other is not — so a future session cannot "tidy up" by treating them alike. |
| **DEC-27** | **Governance & Safety is demoted out of primary navigation, to Settings.** | **CONFIRMED 2026-09-15** | owner: *"evaluate moving it under Settings rather than keeping it as another primary scientist destination … The desired top-level navigation should remain extremely small."* | **This is decided by the same reasoning that previously KEPT it.** The prior ground was that the authorizing direction enumerated it in neither list, so removal would be "a product decision nobody took"; the new direction takes it. **No capability moves** — the route is unchanged, `?tab=validator` and `?tab=schema` deep links still resolve, and Data & Privacy already carried a reciprocal link, which is §19's "provide the capability elsewhere FIRST" and now has its own assertion. |
| **DEC-28** | **`Settings & API` -> `Settings`**, and Settings reorganises toward `Overview / Privacy & Governance / Integrations / Advanced`. | **CONFIRMED 2026-09-15** (rename shipped in `d7780b53`; the regroup is a slice) | owner: the area *"remains too cluttered"*; developer-heavy material goes to Advanced | The `& API` named the page's CONTENTS in the DESTINATION's label — and those contents are what is being reorganised. **The route and every `?tab=` deep link are deliberately NOT moved**; the rename and the route are asserted separately so a later tidy-up that renames the route fails a test instead of breaking a bookmark. That guard has now caught two renames. **A nested tablist is banned** by `settings-page.test.tsx`, so the regroup uses sections, not tabs-in-tabs. |
| **DEC-29** | **The Runs split-screen is APPROVED and retained; the right pane becomes a READABLE RECORD MAP.** | **CONFIRMED 2026-09-15** | owner: *"I like that split-screen architecture … but it's not really readable. I can't clearly distinguish what fields are done, what fields aren't done, what my values were for those fields"* | The architecture is ratified; only the pane's content is at issue. Required states — Filled / Missing / Needs Review / Invalid / Inherited / Not Applicable — **icon or shape plus text, never colour alone**, with the current value shown where one is honestly held. **`Not Shown Here` is retained and is not a defect**: `run.fields` carries only the five `RUN_FIELDS`, so the QC verdict, series and descriptors answered through Complete Metadata are genuinely not visible to this payload, and claiming "nothing yet" about them would be this product's signature defect. |
| **DEC-30** | **A validation blocker must name its field and offer the fix; `Check Failed` alone is not acceptable.** | **CONFIRMED 2026-09-15** | owner: *"I don't even know what it's asking … you should point to the specific field … and there could be a button right next to it that points to the agent, and then the agent will have the context"* | Each finding gets a subject, a state word, the server's own sentence **verbatim**, and a `Go to field` **only where a real destination exists** — a non-action must not look clickable. `FindingList` is the ONE shared renderer (Runs and Validate & Review), so both surfaces move together. **`kind` is optional on the wire and must be read as such**: absent, the row says nothing about its subject rather than inferring one from the message text. |
| **DEC-31** | **Contextual `Ask ISAAC` becomes a general pattern beside blockers and fields.** | **CONFIRMED 2026-09-15** | owner: *"if they want more information, then they can ask the agent … and then he'll tell you, okay, this, this, this needs to be done"* | It carries only safe structured context — experiment id, run id, field path, validation code, current value, message. It is **advisory**: it may not validate, accept, submit, fill a field, or decide scientific truth. **There is no LLM in any deployment** (`/api/assistant/ask` is a bounded deterministic resolver; every provider answers `501`), so an unanswerable question must refuse honestly — a fabricated explanation is forbidden, and `ASSISTANT_NO_MODEL_CLAIM` stays on the panel. |
| **DEC-32** | **The browser tab must carry the ISAAC mark, reusing the EXISTING logo.** | **CONFIRMED 2026-09-15** | owner: *"Nerve already has a recognizable browser-tab icon. ISAAC should too … Reuse the existing ISAAC logo already displayed in the upper-left application header. Do not design a new brand/logo."* | The mark is measured, not chosen: `TopBar.tsx`'s `Brand()` renders the lucide `AudioWaveform` glyph, white, on a 30×30 `border-radius: 8px` tile filled `var(--action)`. **The deployment base path `/krish/` is the trap** — a root-relative icon href 404s there, so the build must be inspected rather than assumed. |
| **DEC-33** | **Historical Import gets a familiar file-selection UI**; real file-byte ingestion may be implemented **application-side** but stays **disabled by default** until governance enables it. | **CONFIRMED 2026-09-15 — this is a NEW authorization** | owner: the reference-only Source experience *"is insufficient as the ordinary scientist workflow"* | **The existing guards are RECONCILED, not deleted.** `POST /api/uploads` is an unconditional 403 and `upload-claim-parity.test.tsx` pins that claim **and its polarity**. The honest shape is a capability-driven path: size- and type-bounded, traversal-safe, separate from official record bytes, discoverable through capability state, **disabled in governed production** — and where browser-only local staging is honest, files may be listed as `Local only — not sent to ISAAC` **without transmitting a byte**. A button that merely fails after being clicked is forbidden. `Record a reference` survives as the secondary path. |
| **DEC-34** | **Proposal creation must be discoverable.** | **CONFIRMED 2026-09-15 — and the owner's premise was measured and found FALSE, in the product's favour** | owner: *"there's no way to actually add an ingestion proposal. I understand maybe it's not hooked up to the backend, maybe it's blocked"* | **It is NOT blocked.** Measured at `dbf9d121`: `POST /api/experiments/{id}/proposals` is registered and documented (`routes.py`, `post_proposal`), requiring `note_id`, `target_field_path`, `proposed_value`, `rule`, conditional `run_id` and the record's `If-Match`. **So this was a UI gap, not a capability gap**, and the correct outcome is a real form — not a disabled placeholder. **Creation and ACCEPTANCE must never be conflated:** acceptance answers `409 human_actor_required` in every default deployment because no trusted authentication boundary exists (`EXT-01`), which is a configuration fact no application change can close. |
| **DEC-35** | **Visible prose is reduced product-wide; long explanation moves behind accessible disclosure.** And **Impeccable is required for every significant UI redesign.** | **CONFIRMED 2026-09-15** | owner: *"the text is still stopping midway through half the block"* — the earlier `38em -> 68ch` change did NOT close it | Defaults: one sentence of page introduction, one line of card description. **Never disclose-away a blocking error, a scientific uncertainty, a destructive consequence, a security/privacy state, or a required action** — those stay visible. Disclosures must be keyboard- and screen-reader-accessible, **never hover-only**. The dead-whitespace defect is **per-composition**, not one global CSS constant — a prior instance in this repository was a `max-width` media query fixing the wrong box entirely. **Impeccable's mechanical detector is non-functional here** (missing parsers AND `.tsx` routed to a regex engine with no accessibility ruleset), so a `0 findings` from it is a non-answer unless a negative control says otherwise; its in-browser overlay is a different code path and does work. |

### `DEC-33` in detail — what it actually reverses, found 2026-09-15

**`DEC-33` is not a green field. It REVERSES A RECORDED, REASONED DECLINE, and a future session
must be able to see that rather than discover it the way I did.**

`screens/HistoricalImport.tsx` (~line 640) carries a comment stating that a previous session
**built a multi-file picker and reverted it**. Its argument, quoted because it is a good one:

> *"A `Choose Files…` button is an upload affordance whatever it does underneath — a scientist who
> picked twelve files would reasonably believe twelve files had been uploaded. Recording their
> names while they believe that is worse than asking them to type, because it is a false
> impression the product created on purpose."*

Two committed guards enforce it:

* `historical-import.test.tsx` §1 — the screen renders **no** `input[type="file"]`, declares no
  `type="file"` in its source, and has no `onDrop`, `FormData` or `multipart`. Its stated subject:
  *"the destination cannot accept bytes and does not say it can"*.
* `upload-claim-parity.test.tsx` — **exactly two** non-test files under `apps/web/src` declare a
  file input, both named, so a third anywhere fails whatever it does.

**THE DECLINE WAS RIGHT ON ITS OWN TERMS AND THE OWNER HAS ANSWERED ITS OBJECTION DIRECTLY.** The
objection was a false impression; the instruction supplies the mitigation — staged files must read
`Local only — not sent to ISAAC` — and says explicitly: *"Do not merely delete the guards.
Reconcile them."* So the decline is superseded, not refuted, and is left standing in the source
beside its reversal.

**THE MECHANISM IS MEASURED AND NEEDS NO BACKEND CHANGE, NO NEW CAPABILITY AND NO GOVERNANCE
CHANGE** — which is what makes the reconciliation honest rather than a loosening. `POST
/api/imports/{id}/sources` already accepts `kind: "reference"` with `filename`, `reference`,
`media_type`, `size_bytes` and `sha256`, stores them verbatim, **fetches nothing**, and records the
entry as `parse_state: "no_content_path"`. A browser file picker supplies exactly those from the
chosen `File` — `name`, `type`, `size` — **without reading or transmitting a byte**. Proved over
HTTP against a local backend on 2026-09-15: the entry lands with the real filename, real size, a
genuine SHA-256, and `parse_state: "no_content_path"`.

**ONE PRECISION THAT MUST NOT DRIFT.** The route's own description says `sha256` *"is checked for
SHAPE only … and is **never computed**"*, and that **no surface may describe it as verified,
checked or matched**. A browser-computed digest does not change that: it is computed by the
CLIENT, over bytes the server never sees, and remains the caller's claim. It may be labelled as
computed in the reader's browser; it may **never** be labelled verified by ISAAC.

**THE GUARD RECONCILIATION, stated before it is written so it cannot be quietly weakened:** §1
inverts from *"the affordance cannot exist"* to *"the affordance exists **and** no bytes are ever
transmitted **and** every staged row carries the not-sent disclosure"*. That is a **stronger**
claim than the one it replaces — the old guard banned the affordance, the new one bans the actual
harm. `upload-claim-parity`'s file-input census goes two → three, with the third named and its
disclosure pinned. **Neither guard may be deleted, and neither may be weakened without the
replacement truth assertion landing in the same change.**

### `DEC-17` — the orchestrator fallback, disclosed for this session

`DEC-17` requires that an Opus orchestrator be **recorded in the ledger session header** rather
than silently substituted. Recorded here too: the 2026-09-15 session ran on **Opus 5
(`claude-opus-5[1m]`)**, not Fable 5.1, under `CLAUDE.md` §10's ratified standing fallback, with
orchestrator-only discipline preserved. `DEC-18`'s ceiling of **five subordinate agents total**
was applied: four implementation lanes and one reserved for independent review.

## B4. Decisions taken by the 2026-09-17 owner direction — the metadata-hierarchy policy

**Ten decisions. Nine are new; `DEC-46` narrows a claim this repository has been making wrongly.**

**PROVENANCE, same class as `B3` and stated for the same reason.** Every row reaches the
repository as an **owner instruction relayed in-session** — for `DEC-47`, an owner relay of a
**domain owner's** (Angel's) confirmation. No transcript, packet or evidence file backs any of
it, and authorship witnesses nothing. What a reader can check mechanically is the boundary:
each row is dated, names what it does and does **not** cover, and separates the decision from
the measurement it rests on. **Only Krish can confirm the instruction was given**, and for
`DEC-47` only Angel can confirm the domain content.

| ID | Decision | Status | Basis | Consequence |
|---|---|---|---|---|
| **DEC-38** | **ISAAC v1.05 is the metadata BASELINE, not the maximum.** A field being absent from the official schema is not a reason to discard the information. | **CONFIRMED 2026-09-17** | owner direction | This **reverses nothing in the truth plane** and must not be read as doing so. `CLAUDE.md` §1 is untouched: the vendored schema remains the sole authority on what a valid *official record* is, `isaac validate --official` remains the verdict, and nothing outside it may make a record exportable. What changes is the **disposition of the remainder**: 40 of the BL15-2 corpus's 45 concepts cannot reach an official field, and `DEC-38` says the correct response is structured retention, not loss. |
| **DEC-39** | **Do NOT mutate the upstream schema per experiment.** And **do not discard useful metadata** to make it fit. | **CONFIRMED 2026-09-17** | owner direction | These are one decision because each alone produces a bad outcome: mutating gives per-experiment schemas that nothing can validate against, discarding gives clean records that have lost the science. `schema/isaac_record_v1.json` stays vendored and byte-stable per `schema/PROVENANCE.md`; refreshing it means refreshing from upstream, never editing in place. |
| **DEC-40** | **Experiment/sample-level and Run-specific metadata stay DISTINCT, related by inheritance with EXPLICIT overrides.** | **CONFIRMED 2026-09-17** | owner direction; answers domain question **Q2** | A Run that does not state a value **inherits** it and says so; a Run that states a different one **overrides** it and says so. **Neither is duplication, and an override is never silent** — a reader must be able to see which of the two a value is. This is the shape `resolved_run_draft` already has for the run-level fields; the decision extends the posture to imported campaign context rather than inventing a second mechanism. |
| **DEC-41** | **The four-level placement hierarchy.** For any piece of metadata, in order: **(1)** a native official ISAAC field where one genuinely fits; **(2)** a schema-approved configuration/extension point; **(3)** Run / series conditions where the value is genuinely per-acquisition; **(4)** a structured **ISAAC Extended Context** companion. | **CONFIRMED 2026-09-17** | owner direction | **Level 4 is a companion artifact, not a record field** — the same architectural class as the existing evidence sidecar (`CLAUDE.md` §4), which already carries what the official record cannot. It is **structured**, not a prose dump: every entry keeps its concept, its raw literal, its source and its locator, exactly as `bl15/evidence.py` already records them. Two rules that make the hierarchy honest rather than a shrug: **never skip a level to reach 4** when a real field exists, and **level 4 never gates export** — a record is exportable or not on the official schema alone. This resolves domain questions **Q10**, **Q13**, **Q19**, **Q20** — and settles the *placement* half of **Q18**, whose *substance* (loading and thickness are two distinct concepts) is answered by the beamtime document, not by this decision. |
| **DEC-42** | **`acid` and `base` are preserved as STRUCTURED HISTORICAL CONTEXT, and where the beamtime document's general claim conflicts with its own sample-specific evidence, the SAMPLE-SPECIFIC evidence wins — with the general claim preserved as superseded.** | **CONFIRMED 2026-09-17** | owner direction; answers domain question **Q5** | The filename tokens `acid`/`base` are the scientist's own vocabulary and are kept verbatim as the literal, with the electrolyte identity attached as a separate, separately-sourced statement. **The conflict is real and is preserved, not resolved by deletion:** the document states one blanket electrolyte sentence and then names different electrolytes in individual sample sections. The blanket sentence becomes a superseded shared-context candidate carrying its own locator; **this is a precedence rule for a document that disagrees with itself, and is NOT the answer to `Q15`**, which is about three *different* sources disagreeing and remains Angel's. |
| **DEC-43** | ~~**`context.temperature_K = 298` is APPROVED as a nominal room-temperature assumption for the BL15-2 Angel profile**, and **only** for it.~~ **SUPERSEDED 2026-09-22 — struck, not deleted.** The domain owner (Angel), relayed by the project owner, withdrew the automatic value: missing temperature stays missing, and "room temperature" may mean 293 K as easily as 298 K. **No temperature value is inserted or proposed automatically.** A source's own words ("room temperature", "RT") are preserved verbatim as a `temperature_statement` in the extended context and are never converted to a number. A numeric NOMINAL value may be offered only by a **reviewed, versioned profile rule that names its convention** (NTP-style 293.15 K or SATP-style 298.15 K, [`docs/evidence/temperature-convention-research-2026-09-22.md`](../../evidence/temperature-convention-research-2026-09-22.md)), labelled nominal/inferred, never measured, and requiring scientist confirmation; **none is enabled by default** (`bl15/nominal.py`'s `REVIEWED_NOMINAL_RULES == ()`). See [`docs/historical-import-semantics-2026-09-22.md`](../../historical-import-semantics-2026-09-22.md). | ~~**CONFIRMED 2026-09-17 — a narrow, profile-scoped exception, and the ONLY value in this programme this repository supplies without a source**~~ **SUPERSEDED 2026-09-22** | owner direction (2026-09-17); superseded by the domain owner's answer, relayed 2026-09-22 | **Four conditions, all binding.** (i) Provenance must record it as **nominal / assumed / domain-supplied and NOT measured** — a record that shows 298 K without that qualifier is a defect, not a rounding. (ii) It applies to the **BL15-2 Angel profile only**; no other profile, corpus, or future import inherits it, and a profile that does not match must leave the field absent and stay blocked. (iii) It **does not generalize to any other required-but-absent field** — `CLAUDE.md` §5 is otherwise untouched and no second such default may be added by analogy with this one. (iv) The corpus states no temperature anywhere: the measurement behind the original blocker stands, and this decision supplies the value a scientist would have supplied, on that scientist's authority, not on the parser's. |
| **DEC-44** | **A durable Experiment Activity / Audit History is a product requirement**, recording actor, action, object, field, before, after, timestamp and **source channel** (`web` \| `mcp` \| `historical_import` \| `system`). **Statistics may SUMMARIZE this history; Statistics must never be its source of truth.** | **CONFIRMED 2026-09-17** | owner direction | **Measured 2026-09-17, and it decides the architecture: the change feed cannot serve this.** `change_feed` reports *current* state at a cursor position — it carries no actor, no before/after pair, no channel, and it deliberately **collapses** repeated changes to one entry per object per position, which is exactly the property an audit log must not have. So this needs a **separate append-only activity/event model**, not an extension of the feed. Two existing assets do transfer and must be reused rather than re-invented: the five append-only submission-lifecycle tables are the precedent for append-only-with-no-`DELETE` (`db_write._APPEND_ONLY_TABLES`), and `revision_history.py` is the precedent for a read module that is separate from its write module. **Blocked on `EXT-01`** for the *actor* column only — every other column is recordable today, and a history whose actor reads `unattributed` is more useful than no history. App-side tasks are filed in the ledger; **none of this is Hao's to build.** |
| **DEC-45** | **Do NOT build sharing or ACLs now.** The identity contract must nonetheless be **sufficient to support them later**, and **no authorization decision may ever be derived from an untrusted forwarded header.** | **CONFIRMED 2026-09-17** | owner direction | The second clause is not new policy — it is `docs/identity-trust-contract.md` §7 and `CLAUDE.md` §15 restated as a *forward* constraint so that a future sharing feature cannot quietly relax it. What "sufficient" requires, concretely: a **stable canonical principal** (Dean 2026-08-12: the Authentik **username**, which is not reassigned — **one key, not a username/UID pair**), a **trust basis** recorded beside every stamped actor (the `trust_basis == verified_edge_assertion` gate `record_attribution.py` already implements), and a **channel** on every recorded act. `DEC-44`'s event model must carry all three from day one, because retrofitting an actor onto an append-only history is not possible. |
| **DEC-46** | **File `32` is TWO DISTINCT ACQUISITIONS, not a duplicate. Preserve both and preserve the disagreement. Never overwrite one with the other.** | **CONFIRMED 2026-09-17 — and it RETIRES this repository's own "two duplicate 32 files" wording** | owner direction + the beamtime document | The corpus holds `…after1400Cycling…` and `…after1500Cycling…` under the same legacy number. **The document narrows it, and the measurement is sharper than "the table disagrees":** Sample 3's step 10 carries File Number 32 and records the condition as **after 1500 mV cycling**, and the string `1400` occurs **zero times in the entire document** — not merely in that table. The same sample does record a *different, lower* cycling voltage elsewhere, so it is not that the document names only one; **1400 specifically appears nowhere.** *(Procedure prose and the other cycling value are withheld per the characterization document's §0 disclosure boundary; `1500` is reproduced because it is a token of the filenames the authorizing brief quoted verbatim.)* **That is a narrowing, not an answer** — whether `runNo` was deliberately reused, whether the 1400 file is superseded or mislabelled, and whether `runNo` is unique at all are `Q16` and remain **Angel's**. Until then the import preserves both acquisitions and surfaces the conflict; **preferring either one is forbidden**, including by "the document says so". |
| **DEC-47** | **Angel has CONFIRMED the BL15-2 filename convention**: `runNo_sample/electrodeNo_sampleName_loading_electrolyte_gas_condition_pH_flowRate_filter_Potential`. The second token is a **sample/electrode instance number**. **Stop asking.** | **CONFIRMED 2026-09-17 — domain-owner answer relayed by the project owner** | Angel, relayed | **This is a vocabulary, not a grammar, and the parser stays PROFILE-BASED and tolerant.** The measured corpus still omits tokens, reorders them, spells potentials two ways and contains at least one typo, so a positional regex would still be wrong — the confirmation changes what the tokens **mean**, not how they are **found**. Closes `Q1` **and nothing else** — `Q3`, `Q4`, `Q5` and `Q18`'s substance are closed by the beamtime document, and `Q5`'s internal conflict by `DEC-42`; the remaining Angel set is **eight**: `Q6`, `Q7`, `Q8`, `Q9`, `Q11`, `Q14`, `Q15`, `Q16`. |

## B5. Decisions taken by the 2026-09-17 owner direction, second continuation

**Three decisions. Two unblock work that was recorded as waiting on Krish; the third overturns a
technical premise this repository's own ledger had written down, and is recorded as a decision rather
than as an implementation detail because the ledger's version of it would have stopped the work.**

**Provenance, stated because a repository cannot witness a conversation.** All three reach the
repository as an **owner instruction relayed in-session** — the same evidentiary class as `DEC-38`…`DEC-47`
and as the Dean answers §15 of `CLAUDE.md` records as *"OPERATOR TESTIMONY … not an observation by
this repository"*. No evidence file or transcript backs them, and authorship witnesses nothing: every
commit here is authored by the project owner with Claude co-authored, so a commit author cannot
distinguish a granted decision from an assumed one. What a reader **can** check is the boundary — each
row is dated, names what it does and does not cover, and forbids an earlier slice from citing it.
**Only Krish can confirm the instruction was given.**

| ID | Decision | Status | Source | Reasoning and boundary |
|---|---|---|---|---|
| **DEC-48** | **Do NOT add or prioritize a dedicated Authentik logout link.** It is not part of the core scientist workflow. It remains available as a later Settings / session-management decision. | **CONFIRMED 2026-09-17** | owner direction | **This CLOSES an item that was explicitly recorded as open and Krish's.** `CLAUDE.md` §15 says of Dean's Q9 answer: *"`/outpost.goauthentik.io/sign_out` is a valid logout path. Whether ISAAC should surface it is a product decision Dean was not asked and did not make — still open, and Krish's."* It is now answered: **not now.** Two things this does NOT do. It does not retract Dean's answer — the path is still valid and still recorded, so a future session building session management starts from a known-good endpoint rather than re-asking. And it does not authorize *removing* anything: no logout affordance exists to remove. **The honest framing of the deferral is that a scientist on a shared workstation currently has no in-app way to end a session**, which is a real gap and is deliberately accepted as lower priority than the capture workflow — recorded here so the acceptance is a decision on the record rather than an oversight nobody noticed. |
| **DEC-49** | **The Activity / Audit history persists in the EXPERIMENT STATE DOCUMENT, not in a new table. Migration `0006` is NOT to be written.** | **CONFIRMED 2026-09-17 — and it OVERTURNS a premise this repository's own ledger had committed** | owner direction (*"Build the application-side audit/activity foundation now"*) + the measured `proposals` precedent | **The ledger's `ACT-001` row says the model *"Needs migration `0006`, which means it needs an approval packet and an operator act"*. That is FALSE, and it is the kind of false premise that silently converts buildable work into blocked work** — a feature needing `0006` would be a feature that does not function until an operator acts, and no such authorization exists. The `proposals` precedent settles it: `proposals.STATE_KEY = "proposals"` is a top-level key in the experiment state document, and its own comment block records that **no migration is required, because `Experiment.from_state` reads every optional key with `.get` and a default**, so a document written before the feature existed hydrates to an empty value. `CLAUDE.md` §15's 2026-08-29 extension made that choice **deliberately**: it records **four** separate occasions on which a table reached `db_write.OWNED_TABLES` before any committed sentence named it, and says *"a fifth is avoidable by not needing one."* **`db_write.OWNED_TABLES` is therefore UNCHANGED by the activity work, and no migration file is added.** Two consequences stated rather than left to be discovered: activity is durable **exactly where the experiment document is durable and no more**, and an activity event is **structurally** inert to export (it is outside `draft`, so `export.transform` cannot see it, it is in no submission content signature, and in no run's `resolved_run_draft`) rather than inert by assertion. |
| **DEC-50** | **Build `ACT-001`…`ACT-004` NOW. Do not wait for trusted identity. Until a trusted boundary exists, record the actor honestly as `unattributed` — never guessed, and never derived from a forwarded header.** | **CONFIRMED 2026-09-17** | owner direction | This is `DEC-44` released for implementation, and it names the split precisely: **only `ACT-005`** — populating the actor from a trusted boundary — is externally blocked, on `EXT-01` (Hao). Everything else is recordable today with no external dependency: timestamp, channel (`web` \| `mcp` \| `historical_import` \| `system`), action, object type and id, experiment, run, field path, before, after, and a source/provenance reference. **A history whose actor reads `unattributed` is more useful than no history**, and it is *honest*, which the alternative is not: `CLAUDE.md` §15 records Dean's 2026-08-12 answer that the Service is a plain ClusterIP with no NetworkPolicy, so *"the presence of `X-authentik-username` ALONE DOES NOT PROVE AUTHENTICATED EDGE TRAVERSAL"* — an actor read from that header would be a **forgeable** claim rendered as a fact. `record_attribution.py`'s `trust_basis == verified_edge_assertion` gate is the seam, it already exists, and **no verifier in this build mints that basis**, so the seam stays unset by construction rather than by policy. Per `DEC-45`, the event model must carry the stable principal, the trust basis and the channel **from day one**, because retrofitting an actor onto an append-only history is not possible. **Append-only: no `DELETE`, no `UPDATE`, ever. Activity history is the source of truth; Statistics may summarize it and must never replace it.** Sharing and ACLs remain **NOT** authorized (`DEC-45`). |

## B6. Decision taken by the 2026-09-18 owner direction — where Activity lives

**One decision, and it was found to be ALREADY SATISFIED by the shipped code. That is recorded as
the finding rather than smoothed over, because "the decision is already implemented" and "the
decision was implemented in response to the decision" are different facts, and only the first is
true here.**

**Provenance.** An **owner instruction relayed in-session**, 2026-09-18 — the same evidentiary class
as `DEC-38`…`DEC-50` and subject to the same caveat: no evidence file backs it, authorship witnesses
nothing, and **only Krish can confirm the instruction was given.** What a reader can check
mechanically is the boundary and the compliance measurement, both given below.

| ID | Decision | Status | Source | Reasoning and boundary |
|---|---|---|---|---|
| **DEC-51** | **Activity belongs INSIDE each Experiment. It must NOT become a primary global scientist-sidebar destination.** The global navigation stays simple. | **CONFIRMED 2026-09-18 — and MEASURED as already satisfied at `938e4829`** | owner direction | The scientist's global navigation is four destinations — `Experiments`, `Historical Import`, `Statistics`, `Settings & API` (`apps/web/src/components/LeftNav.tsx`'s `ITEMS`) — and **Activity is not among them and must not be added.** Where it actually lives: the **fifth Experiment-scoped workspace**, `RECORD_VIEW_IDS = ['fields','runs','capture','graph','activity']` (`apps/web/src/lib/routes.ts:128`), reachable at `?view=activity` and mounted at `apps/web/src/screens/RecordWorkbench.tsx`. **Verified mechanically, not assumed:** `LeftNav.tsx`'s `ITEMS` has no activity entry, and `ROUTES` declares no global activity path. **It is a DESTINATION, not a workflow step** — it carries no tick, no lock and no `aria-current="step"`, because there is no derivable criterion for *"the history is finished"*. That is the argument `workflow.py:128-149` already makes for submission and the capture group makes for itself, so this is a reuse of a settled precedent rather than a new exception. **The alternative the owner permitted — a dedicated Experiment-level tab instead of `Overview → View all activity` — is the shape that shipped**, and it shipped on the sidebar-destination mechanism the other four workspaces already use, so the five destinations are one system rather than four plus an exception. |

### What `DEC-51` does NOT change

- **No global navigation item is added, now or later, without a new decision.** `DEC-25`'s standing
  obligation on `Statistics` is the precedent for how expensive a sidebar slot is.
- **It authorizes no second Activity surface.** A `Recent Activity` summary elsewhere (for example on
  `Statistics`, per `ACT-004`) is a **summary that links into** this destination, never a competing
  copy of it — `DEC-44`'s *"Statistics summarizes Activity; Statistics is never the source of truth"*
  governs, unchanged.
- **It does not make Activity a workflow step**, and a future slice that gives it a completion state
  would be inventing a criterion nobody defined (`CLAUDE.md` §5).
- **The truth plane is untouched**, exactly as under `DEC-50`.

### What `DEC-48`…`DEC-50` do NOT change

- **No new table, no migration, no operator act.** `db_write.OWNED_TABLES` unchanged. `DEC-49` is
  specifically a decision *not* to need one.
- **No authorization is derived from any forwarded header**, for any purpose, ever (`DEC-45`,
  `docs/identity-trust-contract.md` §7).
- **`ACT-005` stays blocked** on `EXT-01`. Building the seam is not wiring it, and a seam that is
  built must not be described as connected (`ai-integration-decision-packet.md` §6's *no fake
  `Connected` state*, applied to identity).
- **No sharing, no ACLs, no per-experiment collaborator model** is built. `DEC-45` is unchanged;
  `DEC-50` only requires that the activity model not *foreclose* them.
- **The truth plane is untouched.** Activity is not evidence, not a confirmation, and not a field
  value; it cannot make a failing record pass or a passing record fail.

### What `DEC-38`…`DEC-43` do NOT change, stated because the truth plane is the thing most at risk here

A hierarchy that ends in "keep it somewhere else" is one careless slice away from becoming a
hierarchy that ends in "put it in the record anyway". So, explicitly:

- **Official validation is unchanged.** `schema/isaac_record_v1.json` + `official.py` remain the
  only authority on record validity. Nothing in level 2, 3 or 4 can make a failing record pass.
- **Export gating is unchanged.** `export.py` still refuses what it refused yesterday.
- ~~**The no-guessing rule is unchanged** except for the single, named, profile-scoped `DEC-43`
  exception — which is a *scientist-supplied* value, recorded as assumed, not a parser inference.~~
  **Corrected 2026-09-22: the no-guessing rule is now unchanged WITHOUT exception.** `DEC-43` is
  superseded; no value is supplied without a source, and a nominal temperature can only ever be
  offered by a reviewed, convention-naming rule — none of which is enabled — for a scientist to confirm.
- **The extended-context companion is an ASSISTANT artifact**, exactly as the evidence sidecar is,
  *"unless mentors approve it as an official ISAAC convention"* (`CLAUDE.md` §4). It is not an
  ISAAC standard and this repository must not describe it as one.

## B7. Decisions taken by the 2026-09-22 owner direction — hosted-QA redesign and Angel's BL15 answers

**Sixteen decisions, `DEC-52`…`DEC-67`. Two supersede earlier rows — `DEC-43` (by `DEC-63`) and
the "Angel-style" profile framing behind `DEC-47`'s implementation (by `DEC-60`) — and are recorded
as supersessions rather than folded in.**

**Provenance, per row.** `DEC-52`…`DEC-61` are **owner instructions relayed in-session** (the
2026-09-22 direction, which cites Krish's hosted QA of build `0a12f7ae9010`). `DEC-62`…`DEC-66` are
**domain-owner (Angel) answers relayed by the project owner**, dated 2026-09-22. `DEC-67` is an
**engineering decision taken by the orchestrator** inside `DEC-65`'s conflict model, on measured
evidence, and narrowed after an independent review. Same evidentiary class as `B3`–`B6` for the
relayed rows: no transcript backs them, authorship witnesses nothing, and **only Krish can confirm
the instruction was given — and for the domain rows, only Angel can confirm the content.** The
screenshots the direction cites **did not arrive** with the message; every UI finding was instead
reproduced locally from `main` at `0a12f7ae`, then confirmed read-only on hosted, and is listed in
[`docs/evidence/owner-qa-issue-inventory-2026-09-22.md`](../../evidence/owner-qa-issue-inventory-2026-09-22.md).

| ID | Decision | Status | Source | Reasoning and boundary |
|---|---|---|---|---|
| **DEC-52** | **Capture is a focused Experiment section, and Runs live under Capture.** The Experiment sidebar reads `DATA CAPTURE` (Capture · Proposals · Runs) / `WORKFLOW` (five server-derived steps) / `WORKSPACES` (Activity · Evidence Trail). `Record Fields` is **removed** from workspace navigation; its route stays and is reached through the `Record Created` step. | CONFIRMED 2026-09-22 | owner | Extends `DEC-14` (Capture is a destination, never a step) and `DEC-51` (Activity inside the Experiment). Two labels reaching one place was the defect. |
| **DEC-53** | **Each capture method opens a focused task view**, never an inline expansion beneath four cards. | CONFIRMED 2026-09-22 | owner | Measured before: 1795 px empty, 4297 px after `Start Writing`; `Start Writing` and `Open Recorder` opened the same inline panel. |
| **DEC-54** | **Focused capture views pair the task with a live Record Map** (task left, sticky map right, stacked when narrow). | CONFIRMED 2026-09-22 | owner | Reuses `DEC-29`'s Record Map; never the full schema wall by default. |
| **DEC-55** | **Voice Capture's primary production path is Claude → ISAAC MCP**, rendered from real capability state (`mcp.posture`); the local MediaRecorder is a **secondary** "Record locally instead" path. | CONFIRMED 2026-09-22 | owner | `DEC-10`'s native recorder is retained, not deleted; its role narrows to fallback. **No fake `Connected`** (T6): "Connected" renders only if ISAAC can verify a connection. |
| **DEC-56** | **Normal scientist views hide raw schema paths by default**; the path lives behind accessible `?` help or advanced detail. | CONFIRMED 2026-09-22 | owner | Exceptions: developer/settings surfaces, copyable API references, evidence where the exact path is the point. `UX-014`'s rule that a path is never *removed* stands — it is *relocated*. |
| **DEC-57** | **Semantic states use one shared icon + text + colour primitive** (success/warning/danger/info/neutral), never colour alone. | CONFIRMED 2026-09-22 | owner | "Sources Agree" renders only where source evidence says they agree. |
| **DEC-58** | **Workflow rows carry two independent signals: completion STATE and current LOCATION.** | CONFIRMED 2026-09-22 | owner | Measured before: `Complete Metadata` drew as current on Runs, Capture, Activity and `/export`. |
| **DEC-59** | **Proposal acceptance is preflighted from capability state**; when success is known impossible the Accept action is locked with a compact reason. | CONFIRMED 2026-09-22 | owner | `409 human_actor_required` is **unchanged** and still handled; no actor is faked (`EXT-01`). |
| **DEC-60** | **Parsing/convention profiles are independent of scientist/operator identity.** One Experiment may use several convention profiles and several operators; a profile applies at facility, beamline, acquisition system, Experiment, Run subset, source family or source; the operator is **provenance**. | CONFIRMED 2026-09-22 | owner | **Supersedes the "Angel-style" framing** of `ssrl_bl152_angel` as an architectural unit; the id survives as a historical alias. `DEC-47`'s *vocabulary* is unchanged. |
| **DEC-61** | **Historical "learning" means reviewed, versioned convention reuse** — scoped (only here / this Experiment / profile), never silently promoted, stored migration-free. | CONFIRMED 2026-09-22 | owner | Not model retraining. Actor recorded honestly `unattributed` until `EXT-01` (`DEC-50`). |
| **DEC-62** | **Missing scientific facts remain empty by default.** A suggestion requires an explicit, reviewed rule. | CONFIRMED 2026-09-22 | **Angel** (relayed) | Restates T5 with the domain owner's own reasoning. |
| **DEC-63** | **`DEC-43` (nominal 298 K for the BL15-2 profile) is SUPERSEDED.** No automatic insert and no automatic proposal. A literal "room temperature" is preserved verbatim; a numeric nominal may be *offered* only by a reviewed profile rule that names its convention, labelled nominal, confirmed by the scientist, never labelled measured. | CONFIRMED 2026-09-22 — **SUPERSEDES `DEC-43`** | **Angel** + targeted research | Research: `docs/evidence/temperature-convention-research-2026-09-22.md` — 298.15 K (SATP) and 293.15 K (NTP / dictionary "room temperature") are both real conventions answering different questions; neither is evidence of an unrecorded temperature. |
| **DEC-64** | **The HERFD primary signal is selected per Run from evidence.** `vortDT` is common, not universal; dual-element channel→element mapping is representable; ambiguity stays unresolved for review. | CONFIRMED 2026-09-22 | **Angel** | Resolves `Q11` conditionally. Any threshold is measured, tested and reviewable. |
| **DEC-65** | **Run 32 remains unresolved; historical source conflicts have no universal precedence.** Source fact · normalized reading · suggested resolution (non-authoritative) · scientist-confirmed resolution are distinct, and only the last is authoritative. | CONFIRMED 2026-09-22 | **Angel** (does not know; asked ISAAC to brainstorm) | `Q16` becomes "domain owner does not know → permanently preserved conflict"; `Q15` becomes a policy. A confirmed resolution of a record field still goes forward as a proposal behind the actor gate. |
| **DEC-66** | **Free-text quality phrases are Data Quality Notes and never become `qc.status` automatically.** | CONFIRMED 2026-09-22 | **Angel** (did not know what "QC" meant in the question) | `Q14` → intentionally left missing pending explicit domain rules. The schema field is untouched. |
| **DEC-67** | **A value expected once per scan item (a detector column, a motor, a file-name token, a scan's own target) that differs across ESTABLISHED scans is VARIATION, not a conflict.** A measurement-level reading (e.g. a macro's planned value) is ALWAYS compared with each scan-level reading of the same concept, and readings whose scan correspondence is not established are compared as one measurement — so a planned-vs-recorded disagreement is always a conflict. Named and versioned (`bl15.mapping.cardinality.v2`). `emission_energy`, `energy_grid`, `counting_time` and `scan_command` stay **per-measurement until Angel says otherwise**. | CONFIRMED 2026-09-23 — engineering decision inside `DEC-65`, **narrowed after the final independent review** found v1 could hide a planned-vs-recorded disagreement (C1) | measured: on the synthetic multi-operator corpus v1 turned 36 of 43 field "conflicts" into variation; the review then showed v1 also silenced a genuine one-scan disagreement, so v2 restores the comparison and reverts four concepts pending the domain owner | **Never suppresses a genuine disagreement** (mutation-tested: measurement-vs-scan, one scan two sources, unverified scan correspondence). Which acquisition quantities are legitimately per-scan, and whether the real corpus's `acquisition_timestamp` / `sample_position` conflicts are genuine, are **Angel's**; they stay surfaced as conflicts meanwhile. Evidence: `docs/evidence/bl15-real-regression-2026-09-22.md`. |

### What `DEC-52`…`DEC-67` do NOT change
- **The truth plane is untouched.** Official validation, export gating, provenance, actor trust,
  immutable submitted snapshots, no-guessing and no agent final Submit are unchanged.
- **No new table, no migration, no operator act** (`DEC-49` precedent).
- ~~**`Q6`, `Q7`, `Q8` remain Angel's** — his reply did not address them — and **`Q21`** (which acquisition quantities are legitimately per-scan) is new.~~ — **answered 2026-10-12; see `B8` (`DEC-68`…`DEC-75`).** Kept struck rather than deleted: it was true of the 2026-09-22 reply.
- **No production provider, MCP endpoint, identity boundary or real-byte ingestion is enabled.**
  `EXT-01`, `EXT-02`, `EXT-13` are unchanged; the new `historical_file_ingestion` capability
  defaults to **disabled**.

## B8. Decisions taken from the domain owner's 2026-10-12 answers

**Eight decisions, `DEC-68`…`DEC-75`. One narrows an earlier row — `DEC-67`'s "until Angel
says otherwise" — by confirming it, and is recorded as a confirmation rather than folded in.**

**Provenance, per row.** `DEC-68`…`DEC-74` are **domain-owner (Angel) answers relayed by the
project owner**, dated 2026-10-12 — two messages that day, the second a follow-up about the
logbook — the same evidentiary class as `DEC-47` and `DEC-62`…`DEC-66`: no transcript backs
them, authorship witnesses nothing, and **only Krish can confirm the relay — and only Angel
the content.** `DEC-75` is an **engineering decision taken by the implementing slice** inside
`DEC-68`, on measured evidence. The answers are quoted in
[`docs/bl15-2-domain-questions-2026-09-16.md`](../../bl15-2-domain-questions-2026-09-16.md)
§"RECONCILED 2026-10-12".

| ID | Decision | Status | Source | Reasoning and boundary |
|---|---|---|---|---|
| **DEC-68** | **A value is taken from the metadata the import reads, or left blank for a person to choose.** **SUPERSEDED 2026-11-25 by `DEC-96`** for the local import: a value a registered rule supports is filled, and the person reviews it at the end. For every measurement offered as a Run, the import states which of the environment, reaction and cell type it leaves for a person, why, and where to set them. | CONFIRMED 2026-10-12 | **Angel** (relayed) | Restates T5/`DEC-62` in the domain owner's words. `left_for_a_person` is served on the session view and in the Add report; it fills nothing (`fills_anything: false`). |
| **DEC-69** | **The environment, reaction and cell type the domain owner gave for ONE beamtime (operando, OER, three_electrode) are never filled in for any archive.** They are facts about that beamtime, not readings a file states. | CONFIRMED 2026-10-12 | **Angel** (relayed) | Recorded in the domain-question registry as answers (`Q6`/`Q7`/`Q8` → `conditionally_resolved`), never as defaults. **Open tension, not resolved here:** *three_electrode* for the whole experiment sits beside the beamtime document's statement that samples 7–8 used a flowing configuration — the domain owner's to say. |
| **DEC-70** | **SUPERSEDED IN PART 2026-11-25 by `DEC-96`:** the proposal is now filled under `isaac.fill.stored_convention.v1`, reviewed at the end; the rule is unchanged. **A measurement whose own filename says it was dry or had no electrolyte — and says nothing else about the conditions — gets an `ex_situ` environment PROPOSAL** (`bl15.environment.dry_sample_is_ex_situ.v1`, determinism `inferred`). "As-is" alone does not qualify; only identity tokens may stand beside it, and any other token (pH, gas, flow, electrolyte, potential, cycling, unrecognised), or a header declaring another name, leaves it for a person. | CONFIRMED 2026-10-12 | **Angel** (*"ex_situ for the dry or reference standard samples"*) | Never written: a proposal, acceptance behind the unchanged `409 human_actor_required` gate. Reference standards and alignment scans are never Runs (unchanged), so they receive nothing. |
| **DEC-71** | **SUPERSEDED IN PART 2026-11-25 by `DEC-96`:** a lexicon reading is filled, not proposed; the lexicon and its safeguards are unchanged. **The logbook is read for the environment, reaction and cell type** by a bounded, versioned lexicon (`bl15.notes.environment_statement.v1`, `…reaction_statement.v1`, `…cell_type_statement.v1`) that maps ONLY an explicit term naming exactly one of the vendored schema's own options, read at runtime, to a PROPOSAL citing the sentence. Section scope overrides beamtime scope for that section only; a beamtime sentence naming samples applies only to those, and only where the logbook's numbering and the filenames' sample token agree (else to none); two options in one scope are a conflict; a term with no option, several, or in a negating or hedged sentence fills nothing and is kept verbatim; an abbreviation in an all-capitals clause and a term in a path or file name are not statements; a Notes cell is never read; a dry-filename `ex_situ` and a logbook environment that disagree are a conflict. | CONFIRMED 2026-10-12 | **Angel** (follow-up the same day) | **Schema-vocabulary gap, for the domain owner and upstream:** `cell_type` has no member for a two-electrode cell, a battery or a generic electrolyzer. Requesting one is upstream's (`CLAUDE.md` §1). |
| **DEC-72** | **Where a run file's planned motor move disagrees with the position the raw acquisition file recorded, the RECORDED position is the reading used** — a standing domain-owner rule, `bl15.resolution.recorded_motor_position.v1`, in the confirmed-resolution layer. Both readings are kept verbatim; nothing is written (no official field — Q19). | CONFIRMED 2026-10-12 | **Angel** (relayed) | Applies only to a plan-versus-recording disagreement; two RECORDINGS that disagree stay an open conflict, and a relative move is never compared. Requires `bl15.mapping.cardinality.v3`: `sample_position` is per motor and per scan — under v2 the four stage motors were compared with each other. |
| **DEC-73** | **`Q21` answered: acquisition settings are one value per measurement.** Emission energy, energy grid, counting time, scan command and filter: a difference within one measurement is a conflict for review; different measurements are never compared. | CONFIRMED 2026-10-12 — **confirms `DEC-67`'s narrowing** | **Angel** (relayed) | The warrant now says so plainly, without a question id or a date. A deliberate change is said by the domain owner to belong in the logbook or run files. |
| **DEC-74** | **Acquisition-timestamp disagreements are real discrepancies** and stay conflicts. | CONFIRMED 2026-10-12 | **Angel** (*"those should be real discrepancies"*) | Nothing picks one; the warrant says so. |
| **DEC-75** | **The reaction and the cell type are run-writable closed enums a person chooses in the Run editor** (`routes.RUN_CHOSEN_ENUM_PATH_NAMES`), through `PATCH …/runs/{id}`, with values restricted to the vendored schema's own enum (read at runtime; `422 not_an_allowed_value` off-list, also at proposal acceptance). They are NOT added to the extractor's `FIELD_MAP`. | CONFIRMED 2026-10-12 — engineering decision inside `DEC-68` | measured: before, both paths answered `422 unrecognized_field` and the editor had no control, so a person could not select them | `context.environment`'s pre-existing acceptance of an off-enum value at the run edit route is **unchanged** and named. Run-writable 5 → 7; note-mappable 25 → 27; proposal targets 18 → 20. In the Run editor they sit in their own "Electrochemistry · if it applies" group and are **not counted** toward a run's "All Recorded" (orchestrator decision, 2026-10-12: only an electrochemical measurement has them and the schema requires neither); the fill count stays over the other five, atmosphere included. A run with the required context plus both validates and submits. |

### What `DEC-68`…`DEC-75` do NOT change
- **The truth plane is untouched.** Official validation, export gating, provenance, actor trust,
  no-guessing and no agent final Submit are unchanged; no file under `src/isaac_records/` or
  `schema/` was modified.
- **No new table, no migration, no dependency, no operator act** (`DEC-49` precedent).
- **No value is written by an import.** Every value reaches a record only as a proposal whose
  acceptance keeps its trusted-actor gate.
- **No production provider, MCP endpoint, identity boundary or real-byte ingestion is enabled.**
  `EXT-01`, `EXT-02`, `EXT-13` are unchanged.

## B9. Decisions taken by the 2026-10-28 owner direction — the local-first Claude skill

**Provenance.** `DEC-76`…`DEC-87` come from the project owner (Krish) in the 2026-10-28 session. `DEC-88`, `DEC-89`, `DEC-90` and `DEC-91` come from the 2026-10-29 session; `DEC-88`'s potential-scale rule is interim, pending domain-owner review.
The domain owner (Angel) supplied the content of `DEC-79`…`DEC-81` in Slack, as relayed by Krish.
The orchestrator was Opus 5.5, under the `DEC-17` disclosed fallback.

| ID | Decision | Status | Source | Reasoning and boundary |
|---|---|---|---|---|
| **DEC-76** | **The local skill exports to the schema the official ISAAC portal enforces**, pinned at upstream commit `a1cb1c8`. ISAAC's own deterministic validators run against that pinned schema, alongside the portal's validator run offline. ~~The vendored v1.05 schema (July) stays the website's authority, unchanged.~~ **SUPERSEDED 2026-11-16 by `DEC-95` — struck, not deleted:** the vendored schema is now the portal's pinned `a1cb1c8` document, and it remains the website's authority. | DECIDED 2026-10-28 | orchestrator, under the owner's goal: export only after ISAAC and offline-portal validation | The vendored schema *forbids* `attribution.produced_by`; the portal *requires* it (`PRODUCED_BY_MISSING`). No record could pass both, so the goal was unsatisfiable as written. The truth plane is not edited. Every report names which schema each verdict used. Refreshing the vendored schema remains **Krish's decision** (taken 2026-11-16: `DEC-95`). |
| **DEC-77** | **One ISAAC record per sample + technique + condition group, inside one experiment per beamtime folder.** Repeats, extra scans and repeated runs at the same conditions merge into that one record. It is not one record per file, and not one record per experiment. | DECIDED 2026-10-28 | owner and domain owner; the upstream record contract ("one result, one record") | The portal rejects a whole-experiment record (`DUPLICATE_DESCRIPTOR_NAME`). Groups are *proposed* by code and *confirmed* by a scientist. An unknown or differing condition splits a group and is never merged silently. |
| **DEC-78** | **A record's spectrum is a processed product**: calibration, deglitch, merge, normalize, quality checks. It follows the versioned protocol `isaac.xas.v0` (`docs/xas-processing-protocol-v0.md`), whose status is `draft_unreviewed` until a beamline scientist approves it. | DECIDED 2026-10-28 | domain owner (Angel) | Glitches are flagged, never dropped by default. Every parameter is logged. Processed values are gated on a scientist's approval. Oscar's protocol supersedes `isaac.xas.v0` when it arrives. |
| **DEC-79** | **The scientists' own processed outputs are preferred** (Athena `.prj`, XDI exports) where they exist. ISAAC's protocol is also run and compared against them. | DECIDED 2026-10-28 | owner | A disagreement is a review item, never an override. |
| **DEC-80** | **No upload of any kind in this phase.** `isaac bundle upload` is dry-run only: it reports what it *would* send to `POST /portal/api/records` and refuses otherwise. | DECIDED 2026-10-28 | owner ("we're going for function") | The portal API key belongs to the scientist, is read only from the environment, and is never printed or asked for. |
| **DEC-81** | **Claude Code is the first supported assistant for the local workflow.** Claude Desktop and a simpler scientist installer come later. | DECIDED 2026-10-28 | owner | Claude Code can run the CLI on local folders. |
| **DEC-82** | **Real SSRL data may be read by Claude in this session**, to polish the skill. The data stays outside the repository and is never committed. | APPROVED 2026-10-28 | owner (project owner approval). Angel gave data-owner consent in Slack. | SLAC's institutional question (H5) remains open. See `docs/local-first-data-flows.md`. |
| **DEC-83** | **Schema Proposals is a website section** that drafts and tracks vocabulary proposals in the upstream portal's `add_term` / `add_category` format. ISAAC never approves or applies a proposal. | DECIDED 2026-10-28 | owner | Proposals are stored in the temporary workspace on hosted, which is disclosed. Identity is unverified, so `proposed_by` is null. |
| **DEC-84** | **AI readings are suggestions.** They can never be stronger than `needs_review`. Only a scientist decision yields `scientist_confirmed`, and a local decision's identity is `local_unverified`. ORCID is credit, never authentication. **SUPERSEDED IN PART 2026-11-25 by `DEC-96`:** a value a registered fill rule supports is `filled` (eligible, `inferred`); only a scientist decision still yields `scientist_confirmed`. **Narrowed further by `DEC-97` (1.19.0):** a STATED Claude reading whose quote check is stored on it and whose quote itself states the value is the evidence of one registered rule (`isaac.fill.reading_stated.v1`); an inferred or unchecked reading is still never above `needs_review`. | DECIDED 2026-10-28 | owner direction; identity contract §9.1 | See `docs/local-import-bundle-contract.md` and `docs/orcid-account-linking-design.md`. |
| **DEC-85** | **The six-step design of `isaac.xas.v0` is the working protocol**: read channels → calibrate only with a scientist's approval → flag glitches (never drop) → merge → normalize → QC, with the scientists' own Athena results preferred and compared. | APPROVED 2026-10-28 | project owner (Krish), after the protocol TL;DR | This approves the **approach**, not the scientific values. `protocol_status` stays `draft_unreviewed` and the seven `protocol_questions` (energy column, new spot, step numbers, foil shift, Athena E0 frame, dead time, Athena version of record) remain for Angel/Oscar. Every per-group scientist approval in §10 of the protocol still applies. |
| **DEC-85 addendum** | **Processing engine `isaac.xas.v1` 1.1.0 (2026-11-28):** a standard's mode is the engine's own measurement test; a glitch that does not track the sample's edge is not used (no alignment claimed); the beamtime zero is the earliest fine-grid anchors; a joint, sign-consistent dose test (a question, never a drop by itself); a spot split by the shape screen is judged as a whole (dropped only with two or more kept scans there that are not the run's first, else asked); plain failure reasons; a scoped verification statement beside `draft_unreviewed`, which is unchanged. The time-smoothed drift was measured and left off. Details and numbers: `docs/xas-processing-protocol-v0.md`, "What version 1.1.0 changed". | IMPLEMENTED 2026-11-28 | implementer's change under the processing brief, not a scientist's decision | `protocol_status` stays `draft_unreviewed`; the approach of DEC-85 is unchanged. |
| **DEC-86** | **Maximum-quality output comes first.** Claude may read more of a scientist's data where that improves the result. Permission is granted at a higher level, by the ISAAC usage agreement scientists sign, not by per-file friction. | DECIDED 2026-10-28 | project owner | The agreement does not exist yet. Until it does, the skill's one data-flow question (Step 1) stays. Nothing here permits sending data anywhere other than the Claude model service, committing real data, or uploading. |
| **DEC-87** | **Maximum inference: the skill reads every file and shows each finding as a cited suggestion beside the question it answers.** **SUPERSEDED IN PART 2026-11-25 by `DEC-96`:** a finding a registered fill rule supports is filled, not only shown; the reading pass and its citations stand. The design has five parts. (1) A Claude reading pass over all of a beamtime's documents, images, spreadsheets and run names produces one findings file, loaded with `annotate --from-readings`. (2) The absorber is suggested from the scientists' processed-output headers and confirmed once with `set_absorber`. (3) Facility hints come from ~~the acquisition-system match~~ the scan headers' detector column names, when they name a known system's columns (corrected 2026-10-29: the acquisition system is a build default, not a match; see `DEC-88`), and the folder name. (4) A metadata-template round trip is answered once per beamtime. (5) Readers cover nested ZIPs, Larch sessions and Igor experiments. Electrolyte, pH and potential scale become answerable. | DECIDED 2026-10-28 | project owner ("start and finish… this should be how we approach it") | Everything AI-read is `needs_review` at most and cited to a file, locator and quote. Only a scientist decision is `scientist_confirmed` (`DEC-84`). A finding is never assigned to a beamtime by guess. Element and edge stay sidecar-only (`implicit[]`), because the schema has no field for them. Template answer cells always start empty, and a raw template can never be imported. Measured on two real beamtimes: missing key fields 48.3% → 13.5% and 40.1% → 10.5% (`docs/evidence/local-import-real-corpus-coverage-2026-10-28.md`). |
| **DEC-88** | **The reading pass runs on every beamtime, and its element/edge and potential findings have somewhere to land.** **SUPERSEDED IN PART 2026-11-25 by `DEC-96`:** the facility-hint half (hints only); the set-point gate is KEPT. **Built in `DEC-98` (1.20.0):** a folder hint and a SPEC fingerprint that agree fill the facility and beamline. Element and edge findings become AI interpretations on record groups. They feed the `confirm_absorber` question beside any file evidence and never change its file-based status. `context.electrochemistry.potential_setpoint_V` becomes locally answerable. The facility hint names the detector columns it saw instead of claiming a match. The bundle format moves to 1.3.0, and a bundle from the earlier build reports `STALE`, not `INVALID`. **Interim, not yet the domain owner's call:** a potential setpoint is composed only beside a confirmed `potential_scale` for the same run or the whole beamtime. `control_mode` stays a follow-up. | DECIDED 2026-10-29 (rollout); scale rule INTERIM pending Oscar/Angel | project owner ("Roll out to all six"); the scale rule was proposed by the orchestrator after independent review | Every quote was checked against its cited file before anything was applied: 232 of 239 found by script, 7 hand-checked, 3 citations corrected. Measured over all six real beamtimes (7,689 key-field cells): missing 70.0% → 22.2% (`docs/evidence/local-import-real-corpus-coverage-2026-10-28.md`). The setpoint rule exists because the number alone does not say what it is relative to (`CLAUDE.md` §5). |
| **DEC-89** | **A Beamline 4-3 scan's local start time becomes `timestamps.acquired_start_utc` only through a scientist-confirmed clock time zone.** Rule `ssrl_xdc_scan_start_v1` gives each XDC 4.0 run one start-time candidate: the earliest scan's line-2 literal, with every usable scan as evidence and no value. A beamtime decision `set_clock_time_zone` (an IANA name; offsets and abbreviations refused) records the zone of the instrument clock that wrote the headers. Rule `local_clock_to_utc_via_confirmed_zone_v1` then converts each start, and a time in a daylight-saving fold or gap gets no value. Each converted value still needs the scientist's confirmation, bound to the zone and value it was made under. Bundle format 1.4.0. | DECIDED 2026-10-29 | project owner ("Build the reader", "take it to completion"); the zone-confirmation design was the orchestrator's, after independent review | No file states the clock's zone, so none is assumed and none is suggested (`CLAUDE.md` §5): a zone inferred from the facility's location would be a guess. Measured on the two real Beamline 4-3 beamtimes: start time read for 114 of 114 runs, previously 0; missing key fields over all six beamtimes 22.2% → 20.7% (`docs/evidence/local-import-real-corpus-coverage-2026-10-28.md`). A merged record's start time (earliest run?) is left to the protocol review. |
| **DEC-90** | **`context.electrochemistry.control_mode` becomes locally answerable, so a scientist's answer has somewhere to land.** It joins `LOCAL_ANSWER_FIELDS` at run scope, like `potential_scale`: every run that becomes a record gets a missing value for it, asked per record group, never once for the beamtime. Its allowed values are read from the official schema's `enum` at runtime; none is listed in code. The schema's conditional rules key the set-point requirement on it: a draft whose confirmed mode is `potentiostatic` is incomplete without a composed `potential_setpoint_V`, and the modes are read from the rules too. The metadata template gains an ISAAC-added Control Mode column (template 1.2.0; a 1.1.0 workbook is still read). Bundle format 1.5.0; a 1.4.0 bundle whose stored eligibility moves reports `STALE`, not `INVALID`, as at 1.3.0. Missing values of the new field are numbered after every older field's, so older value ids do not move. | DECIDED 2026-10-29 (prep work only) | project owner ("continue with the work that doesn't need the answers"); the design was the orchestrator's, mirroring `DEC-88` | The owner authorized preparation, not a scientific choice, and none is taken: what a mode may be is the schema's enum, and which mode each run used is the beamline scientist's answer. Nothing is defaulted or inferred: ~~a mode is never derived from a set-point being present~~ (narrowed in `DEC-100`, confirmed 2026-11-28: a run held at a set potential is potentiostatic by definition, so the mode is a yellow, reviewable deduction that any answer beats), nor a set-point from a mode (`CLAUDE.md` §5). An answer outside the enum is stored, confirmed but not eligible, and listed under `not_composed`. Measured on all six real beamtimes (counts only): every question id, kind, scope, target field and blocking flag of the previous build is unchanged, no question id is new, and every older missing-value and candidate id is unchanged; the 725 new control-mode missing values are all asked, as a field of 692 existing per-group optional questions. Missing key fields stay 20.7%: the coverage metric does not count control mode. ~~Not built: a write route for `current_setpoint_mA_cm2`, so a record confirmed `galvanostatic` stays blocked until it has one.~~ Built in `DEC-92`. |
| **DEC-91** | **A scientist's answers can be captured without moving any other question, and three statements that had nowhere to land now do.** (1) *Question ids survive answers.* A consolidated question's scope and partition — so its `Q-` id — are read only from what the import recorded and from the record groups, never from answers: answering one question, or one group of it, leaves every other open question's id unchanged, and the question for the remaining groups keeps its id (its text says when answers given so far differ). Before, one answered group re-asked a `sample=unrecorded` or shared-field question group by group under new ids. An answer may still ADD a withheld question (a clock zone unlocks its start-time confirmations; a control mode makes its set-point required), never rename one. (2) *`keep_apart` on a merge candidate* records that its groups are distinct; the candidate's derived status becomes `kept_apart` and nothing else changes. (3) *`merge` is applied:* `merge --merge-with`, then `group --regroup` proposes ONE combined group (`merged_by_decision`) only when nothing recorded tells them apart — the check fails closed: one role, no confirmed run, every recorded reading and confirmed run-level answer equal, and identical file-name tokens, with NO exception by token shape (three review rounds showed every shape rule leaks: decimals, unlisted units, unitless values) — else keeps a `scientist_decided_merge` candidate naming why; then `confirm` the combined group. A combined group that was itself rejected or merged is not proposed again. Before, the regroup only carried a candidate no decision could act on — a defect. (4) *`select_athena_version`* names which listed Athena version is the result of record (any other value is refused), bound to the version's own provenance (project file, Athena group, data hash) because version ids are positional and move when a project file is added or removed; it never moves the result's state, QC status or processed values, and the result's own question drops out. (5) *`set_not_counter_positions`* says filename positions are not run counters; grouping is unchanged by it, and an answered counter question drops out. Bundle format 1.6.0 (widened enums, optional fields, the optional `superseded_merge_candidates`); nothing newly writable, so nothing is STALE and a 1.5.0 bundle stays valid. | DECIDED 2026-10-29 (prep work only) | project owner ("do the work that doesnt require the answers"); the four gaps were found by a preview-only intake tool mapping the domain owner's workbook answers to `decide` calls; the design was the orchestrator's | These are capture mechanisms; no scientific decision is taken and nothing is defaulted. Keeping apart claims nothing about a group (each is still confirmed on its own); a merge is not combined across ANY differing file-name token (`0.05V`/`0.5V`, `1.02`/`1.03`, `05_mM`, `400`/`500`, even `02`/`03` were all measured), because "not read as a condition" is not "only a file name"; saying a number position is a run counter is the counter question (`set_counter_positions`), after which the grouping step joins those runs itself; "no counter" is honest about grouping: it changes no group and leaves every merge candidate open; the Athena selection is the scientist's statement, carried beside the approval, never instead of it (CLAUDE.md §5). Measured on all six real beamtimes (counts only): rebuilt at 1.6.0, all six are VALID and every question id (4,817), missing-value id (18,217), candidate id (8,205), record-group id and merge-candidate id of the 1.5.0 build is unchanged, no question id is new, and only the counter question's text changed (it now names the "no counter" answer). On a scratch copy, answering one record group of a `sample=unrecorded` question with a dummy TEST value left all 1,248 open ids of one beamtime and 1,381 of another unchanged (the answered question kept its id with one group fewer); the previous build gave +98 and +110 new ids for the same answer. Not built: a `defer` that withdraws a `keep_apart`; a combined group across a differing stated condition. |
| **DEC-92** | **`context.electrochemistry.current_setpoint_mA_cm2` becomes locally answerable, so a record confirmed `galvanostatic` can complete.** Since `DEC-90` a confirmed `galvanostatic` mode makes the schema require the current set-point, and the field had no write route, so such a record stayed blocked for good. It joins `LOCAL_ANSWER_FIELDS` at run scope, like `potential_setpoint_V`: every run that becomes a record gets a missing value for it, numbered after the control mode's so no older value id moves. Eligibility checks it against the vendored schema's `type` (`number`) at runtime, so text such as `"5 mA"`, or `-5` given without `--json`, is confirmed but never composed and is listed under `not_composed`; the questions' answer commands add `--json`. It is required only through the schema's own `galvanostatic` rule, which `required_record_paths` already reads. **No companion gate**, unlike the potential's scale (`COMPOSES_ONLY_WITH`). The metadata template gains an ISAAC-added `Current Set-point (mA/cm2)` column (template 1.3.0; a 1.2.0 or 1.1.0 workbook is still read). Bundle format 1.7.0; an older bundle whose stored eligibility moves reports `STALE`, not `INVALID`, as at 1.3.0 and 1.5.0. | DECIDED 2026-10-29 (capture mechanism only) | project owner ("build anything … finish all of them"); the design was the orchestrator's, mirroring `DEC-88` and `DEC-90` | No scientific decision is taken and nothing is defaulted or inferred: no current is computed from a total current and an electrode area, none from the mode, and no mode from a current (`CLAUDE.md` §5). *Why no companion gate:* the potential's gate exists because the schema says a potential is "on the scale declared by potential_scale", so the number means nothing without it. For the current density the unit (mA per cm²) is in the field's name, the vendored schema declares nothing it is relative to (the node is only `{"type": "number"}`), and no schema rule requires anything beside it. The optional `sample.geometry.geometric_area_cm2` would matter only to turn a total current into a density, which is a derivation and is never done: the scientist gives the density itself. *For Oscar/Angel:* the schema does not say, for this field, whether the density is per geometric or per electrochemically active area, nor its sign convention. The pinned schema's read-out descriptor `current_density_mA_cm2` is geometric and IUPAC-signed, but that is a different field. The value is stored exactly as given and neither is checked. |
| **DEC-93** | **Schema Proposals gains a third type, an ISAAC-side *schema change request* for a new FIELD, and a term can be proposed from where the gap is found.** (1) The upstream portal defines exactly two proposal types, `add_term` and `add_category` (`portal/database.py` `create_proposal`, `portal/ontology.py` `apply_approved_proposal`, the Propose a Change form in `portal/app.py`, all at `a1cb1c8`). It has none for a field, so ISAAC invents no portal payload. A `schema_change` (kind `add_field`) names a parent block the vendored schema declares (derived, never listed), a field name, a type, required or not, and optionally a unit, an example (checked against the type), a scope and a migration note. `gate0.problem` is required, because the upstream process (`governance/README.md`) blocks a change without a gate-0 proposal. Its export is `GET .../{id}/change-request`: Markdown and JSON shaped after the upstream change files, labelled "not a portal proposal". `portal-payload` refuses it with `409 no_portal_payload`. It lives in the same Propose a Change tab and Proposals list. (2) A "Propose this term" link appears on three surfaces where a scientist sees an off-list value: Validator schema errors (the value is read from the checked record, never parsed from the message), an ingestion proposal outside its field's list, and a run override holding an off-list value. The link is offered only for a portal term list, and never for a spelling the server would refuse as a duplicate (`in situ` for `in_situ`). (3) `isaac bundle propose-terms` lists off-list confirmed values, parser values and AI readings in a local bundle, by field with counts and file/locator citations. It drafts each clean term in the website's own portal-payload format, with an empty description, `ready_to_send: false`, and nothing sent. | DECIDED 2026-10-29 | project owner ("people can propose change in the original portal … if they want to add another thing to the ISAAC schema … someone else will take care of approving"); the design is the orchestrator's | Same honesty as `DEC-83`: nothing is approved, applied or sent, `proposed_by` is null (identity is unverified), and hosted storage is temporary. The upstream repository has GitHub issues turned off (measured 2026-10-29), so the export is a document, not an issue. The rules live in a FastAPI-free module (`schema_proposal_rules.py`) so the local CLI imports no web framework. Measured on copies of the six real bundles (counts only): 618 off-list occurrences of 16 values in 4 fields, all AI readings, giving 2 drafts (one potential-scale term that neither list has). The reaction and cell-type terms the coverage note names are not in any bundle; the reading pass recorded them only in its findings file (`not_found`), which the command does not read. Not built: proposals to change or remove an existing field; a record-description or run-editor link (both offer only the list's own values, so no off-list value can be entered there). |

### DEC-94
*(2026-10-29; project owner: "You can build anything your goal is to finish all of them")*

**Decided; independently reviewed (three rounds, MERGE-after-fixes, all fixed).** The website gains a **local-only** destination, *Local Imports*: an
import-progress overview of every bundle in one folder, and one bundle's consolidated questions,
answered in the browser. It exists only when the API process is started with
`ISAAC_LOCAL_BUNDLES_DIR` naming that folder, on the scientist's own computer: otherwise
`create_app` registers no route for it (the ordinary JSON 404, absent from OpenAPI — the MCP
transport's arrangement), and the nav item needs a local build with `VITE_ISAAC_LOCAL_IMPORTS=1`
as well. The boot refuses the variable beside `ISAAC_BASE_PATH`.

- **Same code as the CLI.** An answer is `mutations.decide_question` — which `isaac bundle decide
  --question` now also calls — so the route and the command leave a bundle byte-identical (tested).
  Identity `local_unverified`, the typed `by` name. The three 1.6.0 capture decisions (`keep_apart`,
  `merge`, `select_athena_version`) go through `mutate` + `record_decision`, limited to that list.
- **No lost concurrent write.** Every write names the `bundle_version` (sha256 of `bundle.json`) it
  was shown: 428 without one, 412 when the stored bundle moved, checked under the bundle's own lock,
  where the question is also resolved to its targets.
- **Values are typed by the metadata template's parser** (`template.parse_answer`): a number field
  takes a number (what `--json` would store), a closed list takes one of its values exactly. This
  is STRICTER than the CLI, which stores an off-list value as confirmed-but-ineligible; the screen
  refuses it. No path reaches `scientist_confirmed` that the CLI could not take.
- **"Same for all groups" previews first** (a dry run through the same code, writing nothing) and
  writes only against the version that preview was read at. One group's answer writes at once.
- **Reading the questions records exposures** (the blind protocol) for every parser value shown, at
  least what `isaac bundle questions` records.
- **Only this computer, by its own name, from ISAAC's own pages** (after review, H1/M1/M3): loopback
  client, loopback `Host` with the server's port (421 otherwise — DNS rebinding), `Origin` on the CORS
  allowlist, and a required `X-ISAAC-Local: 1` header, so a cross-origin simple request cannot read or
  record anything. The boot also refuses a detectable non-loopback `--host`.
- **"Same for all" never decides for the groups** (after the owner's browser test on a real 53-group
  beamtime, where some groups' files said `ex_situ` and others `in_situ`): where the groups' own
  suggestions differ no scope is pre-chosen, a per-group table shows each group's own suggestion and
  quote with an Accept for that group alone, and the preview flags every group whose own files suggest
  a different value, with a count.

**Not built:** a missing-value share (no command computes one; the page says so); `defer`/`reject`
controls; regrouping from the browser (the screen names `isaac bundle group --regroup`); human
browser and assistive-technology QA.

### DEC-95
*(2026-11-16; project owner Krish approved re-vendoring the official schema to the portal's pinned commit)*

**Decided; independently reviewed (PR #323).** `schema/isaac_record_v1.json` is re-vendored verbatim
from upstream `ISAAC-DOE/isaac-ai-ready-record` at `a1cb1c861f3e6eb506da33f27196b43312f240f6`
(`a1cb1c8`), the commit the local import's offline portal check pins
(`local_import/portal.PINNED_COMMIT`). This **supersedes `DEC-76`'s schema clause** ("The vendored
v1.05 schema (July) stays the website's authority, unchanged"): the vendored schema stays the
website's authority, and it is now the same document the skill and the portal validate against.

- `isaac_record_version` is still 1.05. The new document is a strict superset of the July one: no
  path removed; `attribution.produced_by`, `context.temperature_basis`, `context.modulation`,
  `system.session` and others added; `temperature_K` may be null only with basis `not_reported`;
  `cell_type` gains `not_reported`; `system.technique` 37 → 45 values. Every record valid before
  stays valid; the skill's self-test records, invalid under July, are now valid.
- The upstream examples are re-vendored at the same commit (10 → 14). Provenance and the
  byte-identity check are in `schema/PROVENANCE.md`.
- §13 truth-path changes the new fields required: `transform` merges the attribution block instead
  of replacing it and writes `temperature_K: null` only for an answered `not_reported` basis; the
  draft validator refuses `produced_by` inside the attribution block; the audit counts
  `produced_by` (and the two new list fields) and skips nulls. Exports change only for drafts
  carrying the new fields.
- **Not changed:** the hosted website serves the July schema until it is redeployed from this
  release. No UI captures the new fields.

### DEC-96
*(2026-11-25; project owner Krish: "Don't ask obvious or inferred questions", after a beamline scientist answered every
blocking question of a real beamtime on the question site — 24 cards, 23 with a suggestion, every suggestion correct —
and said the skill should find this itself "without further input")*

**Decided by the project owner; built in slices; slice 1 is local bundle format 1.18.0.** Fill first, review at the
end: a value a **registered fill rule** supports, and that no scientist decided, is filled from the evidence and not
asked; the skill asks only what nothing states, what the sources disagree about, and what needs the scientist's
qualitative judgment; at the end the scientist reviews the final records and changes anything. Design:
`docs/fill-first-design-2026-11-25.md` (its "Review findings adopted" section is binding).

- **Slice 1 (1.18.0).** The value state `filled` (never a parser state; derived and re-derived by the validator, which
  refuses a stored `filled` no rule gives). Three rules: `isaac.fill.parser_exact.v1` (strictly an undisputed
  deterministic reading, a reader's own term mapping such as the logbook lexicon included, with the exclusions the
  reviews named, among them no other open or differing reading of the same field for the same run; a beamtime-wide
  fill does not reach a run whose own reading dissents or whose target a scientist decided, a defer included), `isaac.fill.stored_convention.v1` (a value a reviewed engine convention derived, from an
  explicit allowlist: today DEC-70's dry sample → `ex_situ`) and `isaac.fill.domain_from_acquisition.v1`
  (`system.domain` = `experimental` when every run was read by a beamline acquisition reader). A filled value is eligible, composes as `inferred` with a derivation
  entry naming its rule (the `temperature_basis` shape `draft_validator` already accepts), composes into a group only
  when every measured run has it, is not asked, and stays addressable by `decide`, workbook and site import, where a
  correction wins. A 1.2.0–1.17.0 bundle is STALE until its next write, which logs each filled value. Contract: §6 and
  §9 "What 1.18.0 added".
- **Supersedes, explicitly:**
  - **`DEC-84`** — "AI readings are suggestions; never stronger than `needs_review`; only a scientist decision yields
    `scientist_confirmed`". Its first half is superseded for any value a registered rule fills (slice 2 adds the
    reading rules); an AI reading on its own still lifts to `needs_review` only, and its last half stands: only a
    scientist decision yields `scientist_confirmed`, and a local decision's identity is `local_unverified`.
  - **`DEC-87`** — "everything AI-read is `needs_review` at most" and "only a scientist decision is
    `scientist_confirmed`" as the reason nothing is filled: a rule-supported value is now filled (cited to its evidence,
    named by its rule), not shown as a suggestion awaiting a confirmation. Its reading pass, citations and
    quote checks stand.
  - **`DEC-88`, the facility-hint half** — facility hints are no longer bound to stay hints forever (slice 3 fills the
    facility where the folder token and the SPEC fingerprint agree). **Its set-point gate is KEPT:** a
    `potential_setpoint_V` composes only beside a confirmed (or filled) `potential_scale` of the same run or the whole
    beamtime, and the scale is never filled by `parser_exact` (it stays a question unless a file or logbook line states
    it).
  - **`DEC-68`** — "a value is taken from the metadata the import reads, or left blank for a person to choose": a value
    a registered rule supports is now filled rather than left for a person, and the person reviews it at the end.
  - **`DEC-70`, its "a proposal a person accepts or rejects"** — the dry-sample `ex_situ` reading
    (`bl15.environment.dry_sample_is_ex_situ.v1`) is now FILLED under `isaac.fill.stored_convention.v1`, named as that
    convention, and reviewed at the end; the rule itself, what qualifies and what does not, is unchanged. The
    scientist confirmed exactly this value on the real beamtime the owner's decision rests on.
  - **`DEC-71`, its "to a PROPOSAL"** — a logbook-lexicon reading (an explicit term naming exactly one schema option,
    mapped by the reader under its own rule) is a reading and is now FILLED under `isaac.fill.parser_exact.v1`, reviewed
    at the end; every one of DEC-71's safeguards (negation, hedging, ambiguity, scope, passing mention, a disagreeing
    dry-filename reading as a conflict) is unchanged. (Round 2 of the slice excluded it; a replay of a real beamtime
    showed 15 correct cell-type fills lost, and the owner's coordinator asked for them back.)
  - The contract's §4 item 2 and §6 eligibility rule, `bundle.AUTHORITIES`, and (slice 4) SKILL.md rules 2, 4, 5, 8
    and 9.
- **Kept, explicitly: `DEC-69`.** No beamtime fact fills a run-level field (environment, reaction, cell type):
  `parser_exact` refuses a beamtime-scope value at `records.RUN_ONLY_PATHS`, and the composer still refuses one.
- **The truth plane is unchanged.** `schema/` and `src/isaac_records/*` are not edited; CLAUDE.md §5 ("a field may be
  inferred only by a documented/stored rule") holds by construction — every fill names its registered rule and carries
  its evidence, and the draft validator refuses an `inferred` field without a stated derivation rule.
- **Not in slice 1:** reading fills (slice 2), folder and people fills (slice 3), the end review, `bundle status`'s
  "not yet reviewed" line, SKILL.md and the question site (slice 4), the replay harness (slice 5).

### DEC-97
*(2026-11-25; slice 2 of `DEC-96`, under the same owner decision; design `docs/fill-first-design-2026-11-25.md`,
review findings 3, 6 and 9. Revised the same day by the orchestrator after a replay on a real beamtime, outside the
repository, and an independent review: the first version filled 21 values right and 62 wrong.)*

**Fills from checked, STATED Claude readings; local bundle format 1.19.0, fill rule set 2.** Extends `DEC-96`; every
supersession `DEC-96` lists stands, and this narrows `DEC-84` and `DEC-87` further.

- **A reading stays checkable later.** `annotate --from-readings --apply` stores, on each interpretation, the quote
  check it made (`quote_check`: result, checker `isaac.reading_check.v1`, the reading-pass id, the findings' sha256,
  the kept quote's sha256, a `reading_sha256` over the reading itself — target, value, strength, scope, citation,
  quote, files and lines — and the checked file's path, source id, `content_sha256` and lines) and the finding's
  scope. The reading-pass id is DETERMINISTIC — `rp-` + 32 hex of sha256(model id, newline, sha256 of the findings
  as parsed in canonical JSON) — so it can be recomputed from the findings file and the model id and needs no clock
  or random number. The bundle validator recomputes `reading_sha256` and the pass id, and refuses a block whose hash
  is not the bundle's own `sources[].content_sha256` or whose kept quote is not the one checked, so a value edited by
  hand, a flipped strength or a block copied onto another target cannot fill. **This catches edits and copies, not
  someone who deliberately recomputes the hashes:** nothing in a local bundle is signed. A reading without the block
  (an older bundle, `annotate --target`) NEVER fills.
- **One rule, `isaac.fill.reading_stated.v1`.** A `stated` reading whose stored check holds fills the field it names
  only when **its quote itself states the value** (the lexical tie, checked against the quote as stored): the number
  with its field's own unit or a declared conversion (never with another unit, never inside a heading such as
  "Sample 1", bare only for a unitless field such as the pH; so "room temperature" never fills a temperature); the list
  member's own words or a registered synonym (explicit, small, in code, each tested), with no negation earlier in the
  same clause; every significant word of free text.
  And only where its field takes the value, no other reading, file value or open reading of the field for the run (or
  the beamtime) disagrees — slice 1's dissent rule, plus any AI reading of the field for the run — under the slice 1
  exclusions (no conflict, no potential scale, no control mode, no time, no local clock, no position-read name number
  before the naming is settled).
- **An inferred reading never fills** (the orchestrator's decision D1, after the replay filled 13 wrong
  environments from two quotes that state none): an inference from indirect quotes is a judgment, so the scientist is
  asked, and the reading stays a suggestion shown with the question. The first version's
  `isaac.fill.reading_inferred.v1` is removed.
- **A sample's own label is not its material** (D3, the replay's other 49 wrong fills: a sample heading's code read
  as the material). A `sample.material.*` value equal, without case or punctuation, to the run's file-name sample token,
  sample id or a logbook sample heading's code — or with any word that is one ("ZZ1 film") — is never filled, by any
  rule. Nor is an electrolyte name carrying a
  concentration or a pH.
- **DEC-69 for readings (design item 3, reviews I2–I4).** A reading scoped to the whole beamtime never fills a
  run-level field (environment, reaction and every `context.reaction.*` field, cell type, and the run's measurement
  conditions: set-points, scale, control mode), nor any `sample.*` field unless the beamtime has exactly one sample; and
  one dissenting target stops the whole beamtime finding (readings only; slice 1's per-run scoping of file values is
  unchanged). Only a reading scoped to the runs it names fills run-level fields, on those runs. A runs-scoped reading
  whose quote is in a file other than the run's own reached the run through the reader's matching of a statement to run
  NAMES, so it waits for the naming (`naming_check`), as a logbook section bound only by the name's sample number does.
- **Precedence unchanged.** Any decision, a defer included, beats a fill. A file rule and a reading that agree are
  ONE fill under the file rule, with the reading listed as a witness; if they disagree there is no fill.
- **Answer memory** never learns a reading fill; a correction by `decide`, workbook or site import is recorded and wins.
  A question that leaves out filled runs says which, and how to correct one (`decide --target`); a site card lists them.
- **Supersedes, explicitly:** `DEC-84`'s "AI readings never above `needs_review`" now holds for every reading but a
  checked, stated one whose quote states the value; `DEC-87`'s "everything AI-read is `needs_review` at most"
  likewise; the contract's §4 item 2, §6 and §20 text, and `bundle.AUTHORITIES` (updated in place, marked).
- **The truth plane is unchanged.** The composed draft carries each reading's quote as a `document` witness with
  `method: ai_interpretation` and the derivation entry `{"source_type": "derivation", "rule":
  "isaac.fill.reading_stated.v1", …, "reading_pass_ids"}`, the shapes `draft_validator` already accepts.
- **Not decided here:** whether a checked logbook line that states the potential scale may fill it (DEC-88's gate is
  kept: readings never fill the scale or the control mode in this slice), and whether readings may fill times.

### DEC-98
*(2026-11-25; slice 3 of `DEC-96`, under the same owner decision; design `docs/fill-first-design-2026-11-25.md`,
slice 3 "Folder and people". Revised the same day after an independent review and a replay on real data, outside the
repository.)*

**Fills from the folder, the people and the held potential; local bundle format 1.20.0, fill rule set 3.** Extends
`DEC-96` and `DEC-97`; every supersession they list stands. Contract: §9 "What 1.20.0 added".

- **The environment of a potential-held measurement is a per-beamtime convention, asked ONCE.** The motivation: the
  beamline scientist answered `operando` for every potential-held run of one real beamtime, set-points below the
  reaction onset included, and `ex_situ` only for its dry, no-electrolyte runs; the project owner adopted that as the
  scientist's convention for that beamtime. The replay then found another real beamtime whose own filled metadata
  sheet calls the same class of runs `in situ`. So "held potential ⇒ operando" is not a universal rule: it would write
  a wrong value on every run of a beamtime that uses the other word. What is built instead:
  - a run **qualifies** when its own files give a set-point (a deterministic file-name or header reading with a value,
    its sources agreeing, no conflict, no contradicting witness, not rejected), something shows it was electrochemical
    (a valued electrolyte, pH, cell type, reaction or control mode of the run or the beamtime, a scientist's answer to
    one, a checked stated reading of one, or a quote-checked reading of any strength whose quote names
    chronoamperometry, chronopotentiometry or a potentiostat: the quote's words, never an inferred value — and only a
    quote that states no plan or condition, mentions nothing dry, ex situ, without electrolyte, as-is or at open
    circuit, and, when it names a sample, only for that sample's runs), it is a
    sample measurement a record is built from, and nothing blocks it (an environment word, open circuit, dry, as-is or
    no electrolyte in its own name; anything saying open circuit or no electrolyte; any candidate or stated reading of
    its environment, which keeps it asked on its own);
  - **one experiment-scope question** asks "N measurements were taken in electrolyte while the cell was held at a
    potential: is their measurement environment operando or in situ?", answered `operando`, `in_situ` or `per_run`
    (it differs by measurement) with the new experiment decision `set_environment_convention`; while it is open, each
    run's own environment question it reaches is covered by it (not blocking, its id unchanged);
  - `operando` / `in_situ`: `isaac.fill.environment_from_held_potential.v1` fills every qualifying run with that value,
    citing the run's set-point, the corroboration and the answer; a run whose STATED reading, file value or decision
    gives another environment stays asked; an inferred reading no longer blocks once the convention is given.
    `per_run`: nothing is filled, and each run is asked as before;
  - **the answer is bound to the runs it was asked about** (the decision keeps their ids): runs that qualify later take
    it too, but `bundle status` says how many and the question re-opens, optional, under its own id until the
    scientist answers again;
  - answer memory never learns the convention as a run's answer. The potential scale plays no part in it.
- **Three rules over the folder and the people.** `isaac.fill.facility_from_folder.v1`: the facility name and beamline
  the folder name and the SPEC fingerprint agree on, for every run whose own header lines carry the fingerprint (the
  fingerprint's spelling). `isaac.fill.organization_from_facility.v1`: the producing organization is that facility —
  the beamline scientist answered on 2026-11-25 that the producing organisation is the facility named in the beamtime
  folder. A scientist rejecting any facility, beamline or organization fill disputes the facility for the whole
  beamtime, and both rules stop. `isaac.fill.group_from_folder_pi.v1`: a
  `<FACILITY>_<BEAMLINE>_<YYYY-MM>_<Surname>_<project>` folder names its PI; the group is filled only when a second
  source agrees (the readme's month header, a SPEC data path, a contributor, or a full name at a labelled position
  such as `PI:`), as "<full name> group" when exactly one labelled full name is found, else "<Surname> group"; a PI
  line takes precedence (in any case: when it names people, one must be the folder's PI; a users or group line only
  backs it up; several people on a PI line mean ask); never when the token reads as chemistry or a lab's name, the readme, a data path or a labelled line
  names another person, or a reading or answer names another group. The owner's direction: when the folder literally names the PI, asking
  "is this the X group?" wastes the scientist's time.
- **The import keeps the shared readme's header lines** (`experiment.beamtime_header_lines`), as literals only, so the
  group rule can check the folder's PI against them; a bundle imported before takes the group fill once imported
  again.
- **Touches, explicitly:**
  - **`DEC-88`** — its facility-hint half, already superseded by `DEC-96`, is now built: two hints that agree are
    filled, one hint or two that disagree still only show. **Its set-point gate is KEPT:** the environment rule reads
    the set-point's presence, never its scale, and a set-point still composes only beside a confirmed or filled
    scale.
  - **`DEC-69`, kept.** No beamtime answer is copied onto a run as a default: the convention is the scientist's own
    answer for this beamtime, applied per run only to the runs whose own files give a set-point. A beamtime-wide
    reading may corroborate that the beamtime was electrochemical; it never is the value.
  - **`DEC-70`, unchanged.** A dry or no-electrolyte run keeps its `ex_situ` (stored convention); the new rule never
    reaches such a run.
  - **`DEC-90`, unchanged.** No control mode is derived from a set-point, nor a set-point from a mode; the environment
    rule fills only the environment.
  - **SKILL.md rule 9** ("a name in the folder name is a hint to offer, never an answer") is superseded for the group
    and the facility, in docs only; SKILL.md itself is rewritten in slice 4.
- **Precedence unchanged.** Any decision, a defer included, beats a fill; a candidate of the field for the run leaves
  the missing value to it; a disagreeing reading blocks the fill; a merged group composes a fill only when every
  measured run has the same filled or confirmed value.
- **The truth plane is unchanged.** The composed draft carries each fill as `inferred` with the derivation entry
  `{"source_type": "derivation", "rule": <rule id>, …, "note"}` and its witnesses (the set-point's file token, the
  corroborating quote or answer, the convention answer, the folder's name as a `file_listing`, the run's own header
  line the fingerprint matched, the agreeing readme line), the shapes `draft_validator` already accepts.
- **Not decided here:** whether a galvanostatic run (a held current) belongs to the same convention — the rule needs a
  potential set-point today, so such a run is asked; and whether a file name's `acid` / `base` alone should count as
  corroboration (it does not: the reader gives it no value).

### DEC-99
*(2026-11-26; slice 4 of `DEC-96`, under the same owner decision; design `docs/fill-first-design-2026-11-25.md`, "The
end review" and review findings 9–11. The project owner's direction of 2026-11-25: "at the end, when the user has the
final version of the record output, we can just have them review that".)*

**The end review; local bundle format 1.21.0, fill rule set 3 (unchanged).** Extends `DEC-96`, `DEC-97` and `DEC-98`;
every supersession they list stands. Contract: §9 "What 1.21.0 added".

- **`isaac bundle review <dir>`**, after `build-records`, reads only and lists every value a rule filled that the built
  records carry, by field: the value, how many records carry it, the rule in plain words, the shortest witness that
  shows why, and for the environment convention the scientist's answer and how many measurements it reached; and,
  separately, the processing rule's scan keep / drop decisions with their reasons, as the processing results store
  them. Plain wording, no ids; `--json` carries them.
- **The scientist's yes is ONE decision.** `bundle review --accept --by "<name>"` previews, `--apply` records an
  experiment decision `review` that binds each listed fill by its target, value, rule and an evidence hash (the
  clock-zone binding pattern). A bound fill derives `scientist_confirmed`, basis `reviewed_final_records`, and composes
  as a confirmed value (`verified`, its rule still named in the evidence). `decide` cannot record a review.
  **Only what was shown is accepted:** `--apply` needs the listing digest `bundle review` printed (over exactly the
  values it listed and its field filter) and is refused when the listing has changed since; several `--field`s are one
  listing and one decision (found by an independent review and a real-data run: an accept bound nine values after a
  listing of one).
- **A review never outlives what it reviewed.** Any later change to a bound item's value, rule or evidence returns
  exactly that item to `filled`; `bundle status` says how many reviewed values changed since, and the next review lists
  them again. The validator re-derives the review block and refuses a review naming a target that does not exist.
- **Precedence unchanged:** a decision on the target (a defer included) beats a fill and so beats the review. Export
  never waits for the review: an unreviewed fill exports as `inferred`.
- **Answer memory never learns a review** (`DEC-96` finding 9): it is no answer to any one value.
- **The skill** (SKILL.md, rewritten): fill what a registered rule supports (the code does it; Claude never writes a
  value); ask only what is missing, conflicting or a judgment call (the potential scale when nothing states it, the
  environment convention, the dose question, an absorber with two possible edges, anything deferred); a reading is
  evidence (a stated reading whose quote checks can fill; an inferred one never does); who produced the data may be
  filled from the folder when a second source agrees, else asked once with the suggestion; and every import ends with
  the review. Step 4 is a field-by-field checklist of what a logbook usually answers; Step 7 asks only what remains
  (the blocking list, then the environment convention as one question); Step 10 is the review.
- **Supersedes, explicitly:**
  - **`DEC-84`** — for a fill the scientist reviewed: it is `scientist_confirmed` by the scientist's review decision,
    which `DEC-84`'s surviving half ("only a scientist decision yields `scientist_confirmed`") allows; a local
    decision's identity stays `local_unverified`.
  - **`DEC-87`** — its "only a scientist decision is `scientist_confirmed`" now includes the end review over filled
    values; its reading pass, citations and quote checks stand.
  - **SKILL.md rules 2, 4, 5, 8 and 9** (as `DEC-96` and `DEC-98` announced): "run `decide` only with an answer given in
    this conversation" stands inside the new rule 2; "no guessing", "your reading is a suggestion", "beamtime-wide facts
    are context" and "a name in the folder name is a hint, never an answer" are replaced as above (`DEC-69` itself is
    unchanged and the code still enforces it).
- **The truth plane is unchanged.** `schema/` and `src/isaac_records/*` are not edited; a reviewed field carries its
  witnesses, its derivation entry and a `user_confirmation`, shapes `draft_validator` already accepts.
- **Not decided here:** moving record groups into the end review (design finding 7, still one bulk question), and a
  per-value accept.

### DEC-100
*(2026-11-28; slice 5a of `docs/guesses-and-review-page-design-2026-11-28.md`, goals 1, 2, 5 and the potential-scale
half of 6. The project owner's direction of 2026-11-28: inferred values "should be inputted and pretty much ready to
send, but obviously editable and discernible to the user"; green means done and certain, and a guess is never green.)*

**Guesses fill, as yellow; one colour per value; a final check before an upload; local bundle format 1.22.0, fill rule
set 4.** Extends `DEC-96`–`DEC-99`; every supersession they list stands. Contract: §9 "What 1.22.0 added".

- **An inferred reading fills as a GUESS.** A Claude reading of strength `inferred` whose quote check passed (the same
  check as `reading_stated`) and whose scope reaches the target (the same scope tie) fills the value under the new rule
  `isaac.fill.reading_inferred.v1`, in the new value state `guessed`: eligible, composed into the draft as `inferred` with
  a derivation entry marked `guess` that carries the reading's quote, file and line, left out of the questions, listed
  apart in the end review. **Never:** a sample's own label or code as its material, the environment (the convention
  question settles it), a time, the scale or the control mode, a value off its field's list, where any two readings of
  the target disagree, beside a rule that fills it, over a conflict, or over any decision (a defer included). These are
  the two classes behind the 62 wrong fills of `DEC-97`'s replay (sample labels taken as material names; "in situ"
  inferred from indirect lines), now refused by rule rather than by refusing every inference.
- **One colour per value** (`bundle.value_colour`, its per-rule table beside `FILL_RULES`, pinned by a test): green =
  confirmed by the scientist, or read (`parser_exact`, `reading_stated`, `facility_from_folder`,
  `domain_from_acquisition`, and `stored_convention`, kept green because `DEC-70`'s convention was reviewed by the domain
  owner); yellow = a guess, or a deduction (`group_from_folder_pi`, `organization_from_facility`,
  `environment_from_held_potential`: the convention is the scientist's answer, but which runs it reaches is the rule's
  deduction); red = needed and missing, conflicting or deferred. `bundle review`, `bundle status` and the final check all
  use it.
- **The final check before an upload.** `bundle upload --dry-run` lists every yellow value the records to be sent carry
  (field, value, how many records, the quote or rule) and sends nothing until `--guesses-ok <digest>` matches exactly
  that list; the scientist's yes is ONE experiment decision `submit_with_guesses` (who, when, the digest, every listed
  item), the bundle's audit of what was sent unconfirmed. It confirms nothing. A record with a red value it needs still
  never uploads.
- **The official record carries no mark of a guess**: the vendored schema has no record-level free-text note, so no
  guess is written into an official field; the final check says the portal copy will not show which values were
  guesses, and the bundle and the evidence sidecar keep it.
- **The potential scale is a must-answer** when a record holds applied potentials and nothing states their scale (the
  same question id): a wrong scale is a scientific error, and the potentials are a goal of the records.
- **The skill** (SKILL.md): the reading pass still marks strength honestly — `stated` only word for word — because an
  inferred reading now fills yellow, and calling it stated would make a guess look certain; the end review shows guesses
  first, apart; the final check asks the scientist one plain question ("These N values are my guesses from your files.
  Send them as they are, or check them first?") and only on their yes runs the upload with `--guesses-ok`.
- **Supersedes, explicitly:**
  - **`DEC-97`'s refusal of inferred readings** ("an inferred reading never fills", and its removal of
    `isaac.fill.reading_inferred.v1`): an inferred reading now fills, as a yellow guess only. Its quote check, its
    lexical tie for a stated reading, its label rule and its scope rules stand.
  - **`DEC-99`'s skill rule 5** ("an inferred one never does"): replaced as above.
- **The truth plane is unchanged.** `schema/` and `src/isaac_records/*` are not edited; a guess composes as `inferred`
  with a derivation entry, the shape `draft_validator` already accepts, and `isaac export` passes it.
- **Not decided here (later slices of the design):** the review page, answers carried over to siblings and later
  beamtimes, and taking proposed record groups as the grouping without a confirmation.
- **Fix round (2026-11-28, the orchestrator's direction after an independent review and a replay of a real
  beamtime):** every answer names the value it confirms, so an answer never green-washes a guess pooled beside it; a
  derivation no rule registers is yellow (the DEC-76 temperature placeholder, an absence, is green by its mark); status
  and the final check count with one function; the final check also lists records with no evidence file, refuses a yes
  against a bundle the export index does not name or against records older than the answers, records a yes once per
  list, and says plainly that it only records the yes and that the scientist uploads through the portal, which never
  runs the check; the export index flags records holding yellow values. Two yellow DEDUCTION rules join:
  `isaac.fill.setpoint_from_file_name.v1` (a run's one signed potential token in its own name) and
  `isaac.fill.control_mode_from_setpoint.v1` (potentiostatic from the run's own set-point with no current set-point;
  open_circuit from an OCV / OCP token). **This narrows `DEC-90`** ("no control mode is derived from a set-point") for a
  yellow, reviewable deduction only: a mode a reading, file value or answer states always wins, and the mode is never
  green until the scientist confirms it. **Confirmed 2026-11-28:** asked, the owner answered "whatever you think is best",
  and the orchestrator's decision is to KEEP it as a yellow deduction — a held set potential is potentiostatic control by
  definition; it stays reviewable, and any answer beats it. A group question that blocks only
  for the scale is covered by the beamtime scale question; a shared field asked per group with the same suggestion is
  asked once for the beamtime; a reading about a sample reaches every run of it.

### DEC-101
*(2026-11-28; slice 5b of `docs/guesses-and-review-page-design-2026-11-28.md`, goals 3 and the record-groups half of 6.
The project owner's direction of 2026-11-28: two outputs, "the ISAAC record itself, and an easy way for the scientist to
go through every field of every record and see whether it looks right"; and for processing, "curves without warning go
in, but they should be marked yellow because they still need the final approval … ready to submit, but it's up to the
user".)*

**Record groups and clean curves are taken by rule, yellow; the review page; local bundle format 1.23.0, fill rule set
4 (unchanged).** Extends `DEC-96`–`DEC-100`; every supersession they list stands. Contract: §9 "What 1.23.0 added".

- **A clean proposed record group is taken as the grouping** (`isaac.group.proposed_clean.v1`): no decision on it, a
  sample group, no split reason that marks a problem, no care flag, no condition violation, no open merge candidate, not
  merged despite an engine misreading, and the counter question not open. It builds a record without a confirmation and
  is yellow until the scientist confirms it; any decision on the group (a defer included) replaces the rule; a group
  with a problem is asked, and the group list says why (`asked_because`).
- **Condition conflicts mark a group needs_care**: an open disagreement of the sources about a condition of one of its
  runs (an attenuator the file name writes against the header's, a cycling-history token against the file's first line)
  now carries the care flag, which a fresh test session had found only by hand. A disagreement a scientist resolved,
  and one about bookkeeping, does not.
- **A clean curve goes into its record as the skill's processing** (`isaac.processing.clean_curve.v1`): the group's
  latest ISAAC result, with a normalised curve, QC pass with no reason, no review flag or open question, nothing a bulk
  approval refuses (the draft protocol's standing `protocol_draft_unreviewed` flag aside), and no decision on it: its
  series, steps and E0 go into the draft, yellow, the E0's `generated_utc` the time the skill processed it (read from
  the processing results file, never made up). **Its QC status is never written by the rule** (`CLAUDE.md` §5 lists QC
  status among the values never guessed, and the owner did not authorise that): the record lacks exactly that one item,
  shown on the review page under its own plain ask ("Is the processed curve good to use?"). A curve with any warning is
  still put to the scientist with its plot and reasons; the scientist's approve or reject always wins.
- **The end review's one yes covers what it lists.** `bundle review --accept --apply` records, bound by the same listing
  digest, a `confirm` of each grouping it showed and an `approve` with `qc_status: valid` (the scientist's word, their
  yes to the curve shown; its files bound) of each clean curve it showed, each noting the review (basis
  `reviewed_final_records`). A bulk-approval refusal still stops a warned curve. After that yes the groupings and curves
  are green, the QC status is the scientist's, the records export complete, and the record's "approved by a scientist"
  is true; until then a curve the rule took is said "not yet approved by the scientist" in the record's processing
  story. The listing says plainly that its yes approves these curves and groupings. *(Review of slice 5b, C1/C2,
  28 Nov 2026; this replaces a first build that wrote the QC status by rule.)*
- **Both feed one colour** (green confirmed or approved, yellow taken by rule), the review listing ("Grouping I chose",
  "Curves I processed"), `bundle status` and the final check, which lists a grouping still yellow at export (a curve
  cannot reach export unapproved: it has no QC status) and needs the same yes as a yellow value.
- **Red means what blocks.** A field the record could carry but does not need, and that nothing states, is grey ("not
  stated — optional"), counted apart and never as needing the scientist.
- **The review page** (`isaac bundle review <bundle> --html`): one self-contained local file (no network, light and
  dark, prints), what needs the scientist first, the guesses to glance at, then every field of every record with a
  colour marker that carries a text label, its value and where it came from, and the processed curve's plot and scans.
  Changes are made by telling Claude; the page is written again.
- **Also:** a spot judged as a whole is no longer called "spots that disagree with no majority" in a bulk-approval
  refusal; a field asked once for the beamtime is asked as such ("Which reaction was studied in this beamtime? It
  applies to 79 measurements"); the attribution field reads "organization" everywhere; the final check's first listing
  already says when the records are older than the answers (the export index keeps the bundle's folder relative to the
  records folder).
- **The truth plane is unchanged.** A taken curve's evidence is a derivation entry naming its rule, a shape
  `draft_validator` already accepts.
- **Not decided here:** ~~answers carried over to siblings and later beamtimes (design goal 4)~~ — decided in `DEC-102`.

### DEC-102
*(2026-11-28; slice 5c of `docs/guesses-and-review-page-design-2026-11-28.md`, goal 4. The project owner's direction
of 2026-11-28, in his words: "a pretty good managed library memory system where… if a scientist does answer, then…
you're able to build and use that memory for future… within that experiment and other files… if he answers to one
question… if that answer applies to other questions, then it should all be autofilled too". Autofilled values are
yellow — a value the scientist can confirm or change — never green, and any answer beats them.)*

**Answers carry over, yellow; several answers are recorded with one write; local bundle format 1.24.0, fill rule set 5.**
Extends `DEC-96`–`DEC-101`; every supersession they list stands. Contract: §9 "What 1.24.0 added".

- **Within the sample** (`isaac.fill.same_sample.v1`, yellow): a sample-level value (the material's name, formula and
  provenance, the sample form — the fields the sample question asks once per sample) that one run of a sample holds — the
  scientist's answer, a fill or a guess — reaches every other run of the same sample (the grouping's stated sample
  identity, the electrode number aside) that has no value of its own, when every such value of the sample agrees. Green
  stays green only for the run it was read or answered for. Never over a decision (a defer included), a conflict, another
  reading of the field for that run, or another rule's fill; never chained from a carried value.
- **To sibling samples** (`isaac.fill.sibling_answer.v1`, a yellow GUESS): the scientist's ANSWER for one sample is
  offered to every other sample with no value of its own whose evidence for the field is the same — the same describing
  line of the files, or a label of the same family (labels that differ only by a trailing number: ZZ-A1, ZZ-A2, ZZ-A3)
  with no evidence of its own pointing elsewhere. Where the answer writes the source sample's own label, the sibling's
  replaces it ("ZzTestCat beads (ZZ-A1)" → "ZzTestCat beads (ZZ-A2)"); otherwise it is copied. Never where two
  siblings' answers would give it different values, never where one run of the sibling holds something of its own (the
  sample is then asked as a whole). The review page says "From your answer for sample ZZ-A1".
- **From earlier beamtimes** (`isaac.fill.earlier_answer.v1`, yellow): with the opt-in answer memory ON (superseded 2026-11-29 by `DEC-108`: on by default), an answer the
  scientist confirmed on an earlier beamtime FILLS instead of only hinting, matched by the existing scopes — the facility
  and beamline (confirmed, or read from the files by the green folder-and-header rule), the same sample name with the same
  group, and the people facts (the group's full name, the organization) by the folder's PI token, added as a scope key
  (`answer_memory.SCOPE_PI`). Its evidence names the earlier beamtime, who answered and the date. This beamtime's own files
  win: a reading of the field that differs, a parser value, a conflict or a decision means no fill, and the question stays
  asked with the earlier answer beside it; earlier answers that disagree fill nothing. The one replacement of another
  rule's fill: an earlier answer that names the folder's PI replaces the group deduction "Quillfeather group" with the full
  name "Firstname Quillfeather group" (both yellow). Opt-in is unchanged; processing-method answers still never go into
  the memory. The matching entries are kept in the bundle (`earlier_answers`, refreshed by every write while the memory
  is on, removed while it is off) so the validator re-derives the fills from the bundle alone; only matching entries
  are copied.
- **Seen everywhere with their source.** `bundle status` counts them ("Carried over from your answers"), the review
  listing gives each its source ("from your answer for another measurement of sample ZZ1", "from beamtime <folder>,
  <date>"), the review page labels them "Carried over", and the final check lists them with the same words. The record
  carries no mark (the truth plane is unchanged): the derivation entry names the rule and `carried_from`.
- **Several answers, one write** (design item 5): `decide --answers <file>`, `bundle answers import --apply` and the
  question site's import record every answer with ONE write of the bundle (`mutations.one_write`). Each answer is
  recorded and re-derived exactly as it is alone — no narrower re-derivation was found provably equivalent, so the full
  one is kept — and only the validation and the atomic write wait for the end, under the same lock. A step that fails,
  or a final validation that refuses, replays every answer one by one with its own write, so a refusal is never
  half-applied. The result is the same bundle, byte for byte apart from the times. Measured on synthetic bundles (99 and
  198 runs, contract §9). The end review's accept already wrote once; it no longer reads the bundle back.
- **Open choices taken by the builder:** the sibling offer is a guess (`guessed`), the two other carries are fills
  (`filled`), all three yellow; a scientist's answer that writes a sample's own label is carried with the label (the
  label-as-material refusal is for a rule reading a label, not for the scientist's words); the environment convention and
  the potential scale are not carried from earlier beamtimes, because the memory does not record them (only the fields of
  `answer_memory.FIELD_SCOPES` and the sample facts).
- **The truth plane is unchanged.** A carried value composes as `inferred` with a derivation entry naming its rule.
- **Review fix round (28 Nov 2026, independent review I1, I2 and minors):** a PI match needs the same facility word in both folder names and no confirmed group or organization that disagrees (`answer_memory._same_pi`); a sibling is a SAMPLE group on both sides (never a reference, alignment or standard), a label family is never a generic stem (S, sample, spot, electrode, pellet, film, one letter) or a chemical formula (Co3O4), and an answer that is only the sample's label is never offered as the sibling's label; a label followed by a decimal (ZZ1.5) is another token; a guess carried within its sample stays a guess (`guessed`); and with the memory turned off a READ drops the kept earlier answers in memory and re-derives (`carry_over.drop_earlier_answers_when_off`, in `mutations.load` and `local_bundles.read_bundle`), so the review, the page and an export never fill from them.

### DEC-103
*(2026-11-28; slice 5d: the friction a fresh Claude session hit when it ran the skill on a real beamtime with only
SKILL.md and the folder, written down by that session, and the independent review of the fix. The orchestrator's
brief, from the project owner's standing direction to make the skill usable end to end.)*

**Readings that check, readings that dissent, and rules that keep a guess inside its section; local bundle format
1.25.0, fill rule set 6.** Extends `DEC-96`–`DEC-102`. Contract: §9 "What 1.25.0 added".

- **A reading may say a parser's locator does not support its value** (strength `contradicts_locator`; `value` optional).
  It names no value of its own, fills nothing, stops every fill of the value read at that file and line on the runs it
  names, and is shown beside the question (and in its context, labelled as not supporting the value).
- **A spot-check reading is a check, never a suggestion.** One that differs from the files' value still stops the fill,
  and is now shown apart ("a spot-check reading read X here"), never as a suggestion.
- **A sample's own label is never a material suggestion.** Read from the file name or by the spot check, it is no
  dissent either (the honest reading of the name token). Read from anywhere else (a logbook writing `IrO2`, which is
  also the label), it still dissents — a formula label can be the material — and is shown as "also the sample's label".
- **A vocabulary mapping is not a disagreement.** `NoElectrolyte`, "no electrolyte", "without electrolyte" and "dry" are
  the file's words for `ex_situ` (not "as is" / "as received": they say the sample's history, not where it was
  measured); the spot check compares them as the term, a finding writes the term, `inferred`.
- **Scoping rules narrowed (reading guidance):** an electrode named in a section applies to that section's runs only; a
  general statement covers the runs no section contradicts, a section's own statement wins for its runs, and a
  contradiction is a disagreement shown to the scientist, never silently scoped.
- **A table that MAY BE derived from the folder names fills nothing.** A `.csv`/`.tsv` whose rows name run folders and
  hold nothing the names do not (every other cell rebuilt from the name's tokens) is reported for the scientist to
  confirm; its readings are suggestions until then. A hand-kept run sheet with a column of its own is not.
- **What can now fill, or be taken, that could not before** (named because they move values, not only words):
  - an inferred reading of the material is guessed where a label reading from the name or the spot check used to stop
    it (fill rule set 6: a rule set 5 bundle is STALE where a value moves);
  - a number written as text (`"13"` for a pH) is read as the number, so a stated reading of it now fills green;
  - a counter question no answer can act on (no two names an answer would join, as grouping compares names) no longer
    holds its groups, so they can be taken by rule (`isaac.group.proposed_clean.v1`);
  - a motor or alignment scan inside a run file no longer counts toward `most_scans_dropped`, so a curve it alone made
    warn can now be taken by rule (`isaac.processing.clean_curve.v1`).
- **Smaller changes, no rule:** times are compared as times in `reveal`; `isaac bundle fields` lists the loadable fields;
  `did_you_mean` reads `.` and `_` alike and stays in the field's block (or the block it misspells); the load says what
  it filled right away; the counter question is asked first when open; a history label names a unit only where its token
  writes one (narrowing the C6 wording), and one question proposes one wording per token; `review` with no built record
  says why, exit 1; the `.docx` extractor keeps colours, highlighting, headers and footers, and a stored quote never
  carries its markers.
- **Not changed:** the potential scale is still never filled by a reading (it is asked, a stated reading named as such
  beside it); the truth plane (`schema/`, `src/isaac_records`) is unedited; question ids are unchanged.

### DEC-104
*(2026-11-28; slice 5e: what the measured data itself can check or add. The orchestrator's brief, from a read-only
study of that day's processing of six real beamtimes; the numbers below are that study's, and no real data, file or
name is in the repository.)*

**What the measured data checks or adds: measured, defined quantities and consistency evidence, never an
interpretation; no format bump.** Extends `DEC-101`–`DEC-103`. Contract: §30.

- **The attenuator from the I0 count rate.** Each processed scan keeps its header's filter, emission setting and I0
  gain and its I0 count rate per second (`acquisition.scans`). The rate each filter reads is derived per beamtime from
  the data (never written in); when a run's file name and headers disagree about its filter, the run's rate is set
  beside that ladder and shown on the conflict's question and the review page as a measured witness. *Basis:* at the
  beamline measured the filter sat before I0, and I0's rate separated filters 0, 10, 20 and 35 by large factors (about
  3e5, 1.8e5, 5e4 and 8e3 per s); on one beamtime 34 scans in 4 groups disagreed with their names, all real. Each scan
  is judged against the rung of its OWN header's filter: when a run's headers change filter within it, the witness
  says whether each scan's rate matches its own header (`changed_within_run`); only with one header value is the run
  judged as a whole, file name against header (`matches`, `cannot_exclude` when the other reading has no rung in the
  beamtime, `cannot_tell`). The scientist still answers the conflict.
- **An I0 gain change** inside a group or between one sample's records is shown and said in the record's notes; it
  scales the raw edge step, not the normalised curve. Rates at another stated gain are scaled before they are
  compared. The gain is read from the scan's `i0gain` DATA column (median per scan) first, as the real files carry
  it; a zero or negative `#P` value (`srs0g=0`, `I0gain=0`) is no gain, and an `srs*g` key is never read (a nonzero
  one may be a sensitivity code). Every scaling says its assumption: the gain is an A/V sensitivity, so the I0
  reading scales as one over it. *Basis:* one sample's series changed gain once (the edge step doubled), real, the logbook agreed.
- **White-line energy and intensity descriptors, L3 edges only**: the sub-grid parabola vertex of the merged
  normalised curve in −5…+20 eV of the tabulated edge, and its normalised height; sigma from the scan-to-scan scatter
  (`reported`, or `not_reported` below two scans), the normalisation-window spread in the notes, "no self-absorption
  correction" in the definition. Never at a K edge and never when the maximum sits on the window's edge. *Basis:*
  valid on 334 of 334 Ir and Pt L3 groups; the window fails at a Ti K edge in 21 of 28 groups.
- **`edge_shift` relative to the beamtime's own standard**: E0 of the curve minus E0 of the one reference group of
  the same absorber and edge in the same bundle with a curve in its records (`relative_to` its label); any emission
  or filter difference between them is said in the definition; with none, or several, no shift is written, nor when
  either curve has no per-scan energy alignment (route `none`, an untrusted glitch, `no_energy_reference`): the
  reason is recorded instead. Never across beamtimes.
- **E0's uncertainty** from the grid step at E0 (step / √12) and the kept scans' own E0 spread (sd / √n), in
  quadrature, instead of `not_reported` where computable.
- **The emission analyser setting** and its detuning from the absorber's tabulated line, as
  `measurement.series[].conditions` (no correction). *Basis:* a 0.4 eV detuning explained part of one cross-beamtime
  white-line offset.
- **Review-page and review-listing information, never a value or a block:** a standard repeated within the
  beamtime (E0 and white-line spread against its noise); a logbook "did not work" note beside the measured evidence
  (once per note, distinct potentials and records counted apart), a "still evolving" note beside every scan's own
  white line, the scans it left out included (marked so; a scan aligned on the screening grid is interpolated onto
  the merge grid for this); each series' edge step, last over first, gain-corrected, no cause stated; a series whose spectrum
  barely changes across its named potentials, asked as a plain question. *Basis:* the repeated standards were real;
  one "bad" sample's white line was flat (0.30 eV range against 0.77–1.93 eV for the others); 8 of 31 series showed no
  response and only one was confirmed bad, so it is never an error.
- **Not done:** a cross-beamtime energy note. Nothing the bundle or the answer memory keeps holds another beamtime's
  measured value, so there is nothing to compare with; the review page says so.
- **Open choices taken by the builder:** the white-line intensity is the curve's grid maximum (the value the engine's
  window-spread is measured on), its energy the vertex; sigma is the standard error (sd / √n) of the kept scans' own
  values, each scan mapped onto the merged curve's normalisation by one scale and offset; an `edge_shift` uses E0 (the
  vocabulary has no white-line-shift name) and names its standard by label, not record id (the standard's record id
  is minted at export); the potential-response question fires within 3× the series' own noise or below half the
  median range of the beamtime's other series; the rate ladder matches within 1.5× and needs the other reading 2×
  away and two rungs 2× apart.
- **Not changed:** the truth plane (`schema/`, `src/isaac_records`), question ids, the bundle format (1.25.0), the
  protocol version (the new blocks sit outside every hashed file, so no run id moves), and the rule that nothing here
  corrects, interprets or drops a scan.

### What `DEC-76`…`DEC-84` do NOT change
- **The website's truth plane.** `schema/` and the `src/isaac_records` validators and export are unedited. *(True for `DEC-76`…`DEC-84`; `DEC-95` later re-vendored `schema/` and edited the truth plane, disclosed there.)* The only change in `src/isaac_records/cli.py` is the additive `import` / `bundle` dispatch.
- **One hosted read changes, and it is a bug fix.** When an archive has acquisition files with the
  same name but different bytes in different folders, `historical_import.read_archive_at` now pairs
  each unit with its own file by position. Before, both units took the second file's path and
  identity. Found on real BL6-2c data and measured by the final review on a synthetic duplicate
  corpus: digest `93bf88…` on `main` versus `1d5990…` on this branch. Golden digests for every
  committed fixture are unchanged. A hosted test pins the new behaviour.
- No migration, no production MCP, no identity boundary, no real-file ingestion on the hosted site.
- `EXT-01`, `EXT-02` and `EXT-13` are unchanged.

## C. Open — external owners

These are not ours to decide. Full detail in
[`2026-09-12-isaac-blockers-and-risks.md`](2026-09-12-isaac-blockers-and-risks.md).

| ID | Question | Owner | Status |
|---|---|---|---|
| **EXT-01** | Trusted authentication boundary (the Service is a plain ClusterIP with no NetworkPolicy; forwarded identity headers are forgeable in-cluster) | Dean / SLAC infra | **OPEN** — reconfirmed 2026-08-12. Hosted `submission.blockers` reads exactly `["no_attributable_actor"]` |
| **EXT-02** | Remote MCP reachability and OAuth in production | Dean / SLAC infra | **OPEN** — `GET /krish/api/mcp` returned **404** on 2026-09-12 while `docs/` cites that URL as live |
| **EXT-03** | Registering an organization-wide remote MCP connector | **Claude organization Owner / Primary Owner — identity UNKNOWN; do not assume this is Dean** | **OPEN.** Note `DEC-23`: a self-service personal connector is **not** an acceptable substitute for real SLAC data |
| **EXT-04** | D1–D9: model provider, credential, billing, egress, retention, data policy, transcription provider | Dean — **DEFERRED 2026-08-12**: *"leave AI integration as future work rather than increasing scope at this point"* | **DEFERRED.** Implementation against deterministic fakes is separately owner-authorized; a production provider is not |
| **EXT-05** | Is scientific speech/data approved to flow through the organization's Claude environment? | institution / Dean | **OPEN — and new.** Created by the Claude-Voice architecture. Distinct from EXT-04: Claude-mediated capture may need no ISAAC-owned ASR, but it does need this answer |
| **EXT-06** | **G2** — hosted per-record display | Dean | **CLOSED BY DEFAULT.** Hosted `record_display: "closed"`, observed 2026-09-12 |
| **EXT-07** | **G3** — the five withheld aggregates | Dean | **OPEN** — withheld pending his answer |
| **EXT-08** | Migration `0005` approval, application, backfill, Stage-2b cutover | Krish (approval) + operator (application) | **OPEN.** Observed 2026-09-12: hosted `run_projection.last_pass.unavailable: 3` — all three hosted experiments have an unreadable run projection |
| **EXT-09** | Six `system.configuration.*` classifications | Angel / domain owner | **OPEN** — blocks nothing else; two question packets prepared |
| **EXT-10** | Representative BL15-2 corpus + expert ground truth | Krish + Angel | **OPEN — gates Pillar 2.** See **DEC-13** |
| **EXT-11** | Authenticated hosted QA, true 200% zoom, real-microphone check, hosted narrow widths | Krish | **OPEN.** *Partially advanced 2026-09-12*: rollout verified (hosted `commit` = `2f9a1133`), and that is the **rollout**, not the QA. No CDP method can drive true zoom; `resize_window` does not move the rendered viewport |
| **EXT-12** | Personal deployment retirement (Vercel + Railway) | Krish | **OPEN** — both still live and public; Railway has a persistent volume, so deleting destroys what pausing preserves |
| **EXT-13** | **Governance decision to enable REAL historical file bytes** — retention period, storage location, data classification, and deletion path for uploaded scientific files | institution / SLAC data governance, via Hao | **OPEN — and it is the gate `DEC-33` names.** `POST /api/uploads` is an unconditional **403** today and `upload-claim-parity.test.tsx` pins that claim and its polarity. Application-side implementation is owner-authorized; **enabling it is not an application decision** |

### Addressee change, 2026-09-17 — Hao, not Dean

**Dean's name stays on every committed row above**, because those rows record who answered or
deferred at the time and rewriting them would falsify the history. **New asks, packets and
unblock requests go to Hao.** The operator package for this handoff is
[`docs/hao-production-unblock-package-2026-09-17.md`](../../hao-production-unblock-package-2026-09-17.md);
the paste-ready discovery prompt is
[`docs/hao-production-ai-execution-prompt-2026-09-17.md`](../../hao-production-ai-execution-prompt-2026-09-17.md).

### DEC-105
*(2026-11-28; slice 5f: the file-name counter, and what a second fresh-session run found. The orchestrator's brief,
from a fresh Claude session that ran the skill on a real 94-run beamtime with only SKILL.md and the folder; no real
data, file or name is in the repository.)*

**The file-name counter is deduced from a file sequence (yellow), and the counter question, when it is still asked,
is the gate: asked first and alone.** Format 1.26.0, fill rule set 7. Extends `DEC-101`–`DEC-104`. Contract: §9
"What 1.26.0 added".

- **The finding.** One unanswered counter question held every group back and blocked every fill from readings bound
  to runs by their names: 0 values filled, no record. The logbook's File Number column listed the same numbers in
  order. With the question answered (simulated) the beamtime went from 13 blocking questions to 2 and every record built.
- **The rule** (`isaac.group.counter_from_sequence.v1`): a zero-padded number unique per file (a repeat only with a
  repeat marker), never out of the scans' own time order, that the logbook states as file numbers (a File Number
  column, or a stated reading `grouping.counter_positions`) or that rises with every run's start time, is a counter.
  Never when the logbook names two runs that differ only there as different samples. Yellow; shown in the review;
  any scientist answer to the counter question replaces it.
- **Also:** a value written with and without the field's own unit is one value; every condition that holds a group
  back has a question id and a command (`groups_held`); the environment-convention question has its plain ask;
  `review --html` with no record exits 1 as `review --json` does and still writes the page; `list processing-results
  --reasons`; the skill runs the spot check unless the scientist says to skip it (it is cheap).
- **An ex situ measurement ran no reaction.** For a run whose environment is `ex_situ` — stated, answered, or filled
  by a rule (a YELLOW fill, such as a dry run's ex situ, lifts it too; the end review lists that yellow environment)
  — `context.reaction.drive` and `.catalysis` are not required, and its record carries no `context.reaction` unless
  both are given. An answered reaction left out this way is said in the end review and on its page, and that run's
  drive and catalysis are offered (not blocking); a reaction from a fill or a beamtime fact is left out unsaid.
- **Not changed:** the truth plane (`schema/`, `src/isaac_records`) is unedited; question ids are unchanged.

### DEC-106
*(2026-11-29; slice 5h: resolve by common sense. The owner's direction, after a fresh session on a real 94-run
beamtime still asked what its files indicate; no real data, file or name is in the repository.)*

**Resolve by common sense, as yellow; ask only what nothing indicates.** Format 1.27.0, fill rule set 8. Extends
`DEC-98`, `DEC-100`–`DEC-105`. Contract: §9 "What 1.27.0 added".

- **The owner's words (Krish, 29 Nov 2026), quoted:** "all these needs you questions i feel like a lot of it can be
  observed… remember we mark them as yellow and they can be submitted, it's up to the user because they acknowledge
  the issues if they don't check it, plus the record can always be edited again so it's okay. Resolve as much of the
  questions as you can by yourself. Use common sense."
- **The rules.** Operando for a run held at a potential in electrolyte while no convention is given, in situ where the
  beamtime's own notes say so (`isaac.fill.operando_from_held_potential.v1`; the scientists' own answer for this
  beamtime family was operando, another beamtime's sheet said in situ: the beamtime's own words come first); the one
  potential scale the logbook names (`isaac.fill.scale_from_beamtime.v1`); drive `electrochemical` and catalysis
  `heterogeneous` for a held electrochemical reaction (`isaac.fill.reaction_kind_from_electrochemistry.v1`); a
  condition disagreement with a clear weight of evidence, a duplicated file number with different names, and a
  logbook remark that something went wrong each stop holding their group (`isaac.fill.condition_by_evidence_weight.v1`,
  `isaac.group.duplicate_number_distinct_names.v1`, `isaac.group.logbook_remark_kept.v1`); a curve whose only warnings
  are QC warnings goes in (`isaac.processing.warned_curve.v1`).
- **The bounds.** Every one is yellow, carries its reason and evidence, is listed in the review and the final check,
  and any scientist answer beats it. Never a value with no evidence at all; an even split (both words, two scales,
  one witness against one), a disagreement about the sample's identity, a remark that says to discard, and a curve
  with a QC fail or a caveat that needs its own approval are still asked. The final check is where the scientist
  acknowledges the yellow values; the records stay editable.
- **Measured** on a synthetic beamtime shaped like the real one (22 runs, a deduced counter, one number used twice, an
  RHE section and vs-reference sections, a potentiostat remark, a sample marked bad, a filter disagreement): from 15
  blocking questions, 25 that need care and 3 held groups (before) to 12, 24 and 1 (the environment convention, the
  reaction's drive and catalysis, the logbook remark and the two groups of the shared file number no longer asked);
  and, once the import keeps the logbook's reference lines, 11, 24 and 1 (the scale is filled with no reading); with
  measured count rates 11, 24 and 0 (the filter group is taken). On the real beamtime (the coordinator's run of the
  branch, fresh-session readings, no answers): 79 of 93 groups taken, 3 blocking left (the environment, drive and
  catalysis of runs with no logbook section, and the catalysis of two sibling samples), which the series rule below
  addresses.
- **Follow-up (the coordinator, same day):** the import keeps the logbook's potential-reference lines; a held run with
  no logbook section of its own in a beamtime whose held runs form one electrochemical series takes the operando and
  reaction-kind fills; a section stating its cell or electrolyte but no reaction takes the beamtime's one stated
  reaction; an off-list reading that says the same ("electrocatalysis") no longer stops the catalysis; a resolved
  question is said as "I worked this out: …; tell me if it's wrong". What is left is what nothing in those files indicates: the material names (only
  sample labels), the sample form, the technique, the people (no folder PI or facility fingerprint in the synthetic
  files), and the instrument clock's zone.
- **Independent review (same day), all fixed:** a remark that says to discard holds its group and is asked; a remarked
  record's curve is approved on its own, never by the one yes, and the record's notes carry only the quoted remark;
  reaction-kind fills cite what states the reaction; reasons never claim a reaction ran at the held potential; the
  operando default is scoped to the beamline where the scientists gave it (SSRL BL15-2), asked elsewhere; every
  reference-electrode name counts toward an even split; a weight only confirms the reading the grouping used, with the
  file name and its `#F` line as one source and whole numbers; five processing flags keep a curve asked.
- **Not changed:** the truth plane (`schema/`, `src/isaac_records`) is unedited; question ids are unchanged.

### DEC-107
*(2026-11-29; slice 5i: anchored knowledge. The owner's direction, after a real beamtime's folder named its PI by
surname and the scientist answered with the PI's full name; no real data, file or name is in the repository.)*

**Anchored knowledge: the middle ground between the deterministic rules and Claude's own knowledge.** Format 1.28.0,
fill rule set 9. Extends `DEC-98`, `DEC-100`, `DEC-106`. Contract: §9 "What 1.28.0 added".

- **The owner's words (Krish, 29 Nov 2026), quoted:** "the skill should be a mix between deterministic and also AI, so
  find a medium that combines them that gets the best results."
- **The case.** A folder `<FACILITY>_<BEAMLINE>_<date>_<Surname>_<topic>`: the folder rule fills "<Surname> group"
  (yellow); the scientist's answer was "<Firstname> <Surname> group"; no file contains the first name, but it is
  common knowledge for that facility's staff. A purely deterministic rule cannot reach it; an unbounded AI reading
  could say anything.
- **The decision.** A reading may have strength `knowledge` (Claude's general knowledge) only for the fields where
  knowledge is safe — the producing group (the PI in full), the organization, the facility's full name and
  organization, and a material's standard long name for a formula a file states — and only with an ANCHOR, the exact
  token of the files it rests on (a folder-name token, a word of a file at a locator), which the load checks is really
  there; no anchor, refused. A checked one fills YELLOW, as a guess, labelled "From my general knowledge", after every
  other rule (`isaac.fill.anchored_knowledge.v1`). It never beats a stated reading, a parser value, a carried answer or
  any decision, never fills against what a file states, and two that disagree are asked. A group that extends the
  folder's surname replaces the folder's fill; one naming another person is a disagreement, asked.
- **The bounds.** Never anything measured or scientific (potentials, energies, concentrations, pH, QC, timestamps,
  compositions, the environment, scan decisions); never anything the files could state; never with any doubt. The
  review, the review page and the final check show it under its own label, so the scientist sees which values rest on
  Claude's knowledge rather than on their files.
- **Also (the review of 5h):** the corroboration a fill cites for a run is its own section's before a beamtime-wide
  logbook line about the same fact; a general line ("In ALL experiments …") is cited only for runs no section speaks to.
- **Independent review of 5i (all fixed):** every knowledge value has a shape (a group is only the PI's name and
  "group"; names are words only; a long name is chemical words naming exactly the formula's elements, for a formula
  stated for that sample); a name rests on a token that names it (a word of it, or its initials); a group naming another
  person is kept as a disagreement and asked; a general logbook line scoped to runs is still general, and never cited
  against a run's own name.
- **Not changed:** the truth plane (`schema/`, `src/isaac_records`) is unedited; question ids are unchanged.

### DEC-108
*(2026-11-29; the answer memory on by default. The owner's direction; synthetic tests only, no real data, file or name
is in the repository.)*

**Answers carry over to later beamtimes automatically; the off switch stays.** Memory file `isaac.answer_memory` 1.1.0;
no bundle format bump, no fill rule change. Supersedes the opt-in half of `DEC-102` ("Opt-in stays"). Contract: §31.

- **The owner's words (Krish, 29 Nov 2026), quoted:** "the skill should automatically be able to carry over answers to
  later beamtimes, dont let it just be something u have to mnaually call, althought th eoption to should be there".
- **The decision.** No memory file means ON, on this computer only: the first write that remembers something creates
  it (`enabled_basis: "default"`). Claude does not ask; it tells the scientist once, when `answer-memory status` shows
  `enabled: true` and `notice_given: false`, then records that with `answer-memory told --by <name>` (so the notice
  never depends on whether some write made the file), and runs `answer-memory off` on a no. `off` writes a file that
  stays off until the scientist's own `on`; Claude never turns it on.
- **What carries over, precisely.** Every beamtime answered from now on carries over automatically. A beamtime answered
  before this change carries over the next time anything is recorded in it (the first write to a bundle the memory has
  never seen also remembers that bundle's existing person answers), or right away with `answer-memory learn <bundle>
  --by`; one never written again does not carry over by itself, and nothing scans folders for old bundles (Claude
  offers `learn` on the bundle folders the scientist points to). After the first write only each write's new
  decisions. Never a decision recorded while the memory was off, never anything the scientist forgot (`forget` keeps
  the bundle seen, tombstones a forgotten entry, keeps a forgotten beamtime's name hashed, and writes a memory to keep
  them even when there was no file), never a dry run, a preview or a read. `learn` stays the manual option.
- **Independent review (MERGE-after-fixes, all fixed):** the self-test (`scripts/isaac_selftest.sh`, which setup tells
  every new user to run) keeps its synthetic answers in its own memory and checks the scientist's file was not
  touched; the notice is kept by `told`; `forget` with no file keeps what was forgotten (`--all` also holds back every
  earlier answer); `seen_bundles` and `forgotten_beamtimes` keep a folder name only as its sha256; a value corrected
  while the memory was off withdraws the remembered one at the bundle's next write; a held-back answer says why (off,
  the 1.0.0 upgrade, a forget of everything); a memory file of another major version is refused untouched.
- **Named residue:** tombstones are entry ids, not per bundle id (a re-import of a forgotten beamtime is held back by its
  hashed folder name instead); the Local Imports website does not show the memory's state or its notice.
- **The earlier format.** A 1.0.0 (opt-in) file keeps its on/off value; its bundles count as seen and nothing decided
  under it is learned automatically (an answer missing from it was forgotten, withdrawn, or recorded before the
  scientist opted in under the promise that it would stay out unless they said `learn`). `forget --all` of an
  unreadable file leaves an empty memory that is OFF, so a forget-everything never turns into remember-everything.
- **Unchanged:** yellow only, never over this beamtime's own files, a decision or a conflict; disagreeing earlier
  answers are asked; processing-method answers are never remembered; under pytest without `ISAAC_ANSWER_MEMORY`
  nothing is read or written. The truth plane is unedited; question ids are unchanged.

### DEC-109
*(2026-12-01; answers worth a check. The owner's direction; synthetic tests only, no real data, file or name is in the
repository.)*

**Warn, don't block: an answer the beamtime's own files say otherwise about is saved as given and flagged once.**
Format 1.29.0, for the confirmation only; no fill rule change (fill rule set 9). Extends `DEC-96` (fill first, review at
the end) and `DEC-100` (the final check). Spec `docs/superpowers/specs/2026-12-01-answer-doubts-design.md`; contract
§9 "What 1.29.0 added" and §32.

- **The owner's words (Krish, 1 Dec 2026), quoted:** "i agree w the warn and dont block", then "Save it, flag it".
- **The decision.** Every answer is checked, by deterministic code, against this beamtime's own files and the X-ray
  table the repo ships: it differs from a file value of the same fact the question did not show; its absorber edge
  lies outside the scanned energies; its time is more than a day outside the beamtime's own file times; the sample's
  formula does not hold the absorbing element. A failing check is a doubt. The answer is saved anyway; the reply says
  "Recorded as you gave it. Worth a check: …" with the evidence; Claude reads it once and asks "is that right?" (after
  several answers, the whole list once: "are these right?"). On yes, `isaac bundle doubts --confirm <id> --by <name>`
  records it; on a new value the new answer is recorded and checked afresh. Claude never argues twice, never calls
  it an error, never says an id. No doubt refuses, holds or changes an answer, and none affects whether a record
  builds, validates or exports.
- **Settled after the builder check (Claude's calls, 1 Dec 2026; Krish may override):**
  1. A correction of the value the question showed is not a doubt: an answer is compared only with file evidence the
     question did not show (another target or scope for the same fact, or the beamtime evidence of a missing value).
  2. Doubts are worked out from the current bundle, never stored as a snapshot; the reply, the listing, the review,
     its page and the final check compute them again, so a later correction or a re-import clears them correctly.
     The review and its page show the open ones (the page as one "Left for you" item and beside each value) and the
     confirmed ones ("Your answer, confirmed though …"); the final check names each open one. None of them refuses.
  3. A confirmation is tied to kind, target and value, not the evidence: a moved locator keeps it, a changed value
     ends it; the `doubt_id` is a stable hash of the same three.
  4. Only deterministic file evidence counts for the files check: parser values whose own line supports them — never
     Claude's readings, anchored knowledge, fills, or values flagged `contradicts_locator`.
  5. The scanned energy range comes only from evidence the bundle already holds (a processing result's merge grid,
     the import's scanned-edge evidence); with none, the edge check does not run.
  6. Bulk answers are confirmed together: one list, one question; the confirm takes several ids, and runs only on the
     scientist's explicit yes after the list was read to them.
  7. The formula check compares `sample.material.formula` (and `sample.material.name` only where it reads entirely as
     a formula) with the absorber of every record group holding that sample's runs, only when at least one side is
     the scientist's answer.
  8. Doubts and confirmations stay local review information: never in a draft's evidence, a record or a sidecar.
  9. Confirmations are ordinary decision entries of a new kind (`confirm_doubts`); the kind needed the format raised
     to 1.29.0, and an older bundle reads as having no confirmations.
- **Named residue:** a dry run or preview that quotes a file value records no exposure of it; the default engine
  `isaac.xas.v1` states no merge energy grid, so the edge check runs there only from the scanned-edge evidence.
- **Not changed:** the truth plane (`schema/`, `src/isaac_records`) is unedited; question ids are unchanged; every
  value, colour and fill is as before.

### DEC-36 — Settings is grouped, not collapsed: "Advanced" is a label on a flat tablist
*(2026-09-15, in response to the owner's "Settings simplified with developer material under
Advanced")*

**Decided.** The seven Settings tabs are reordered into two groups — the four scientist-facing
tabs, then API Access, Endpoint Explorer and Connect Your Agent behind a neutral divider and the
word ADVANCED. All seven remain `role="tab"` children of ONE tablist, keep their own deep links,
and keep their accessible names unchanged; the group reaches assistive technology as an
`aria-describedby` **description**.

**Rejected, on measured grounds rather than taste:** collapsing the three developer tabs into a
single "Advanced" tab holding three disclosures. `ApiDocs` alone renders two `search` landmarks,
`a11y-landmarks-headings-and-tabs.test.tsx` already pins that exactly one region is named
"Endpoint Explorer", and `querySelectorAll` reaches inside a closed `<details>` — so stacking the
three collides those landmarks whether or not they are visibly collapsed. It would also relocate
the a11y baseline cells of two separately-keyed scanned surfaces (`settings-api`,
`settings-explorer`), and `settings-explorer`'s count already tracks the live OpenAPI document's
own growth.

**Reopenable.** If the grouping is not enough, the collapse is a decision to take deliberately,
with the landmark collision solved first. The reasoning is recorded at `SETTINGS_TABS` in
`apps/web/src/screens/SettingsPage.tsx` so it is not rediscovered.

**Withdrawn en route, and recorded because the mistake generalises:** the group was first added as
an `aria-label` suffix ("API Access — Advanced"), by analogy with the mode chip, whose accessible
name opens with its visible text and then adds its claims. **A tab's name is its handle** —
`getByRole('tab', { name })` matches exactly — and 98 assertions across three suites broke at once.
A description is announced after the name and changes no handle.

---

### DEC-37 — Adding a whole import is ONE server operation, and it applies nothing
*(2026-09-15, `HIST-005`)*

**Decided.** `POST /api/imports/{import_id}/add-to-experiment` sends every proposable candidate of
one import to review on one record, as OPEN proposals with their notes, inside one `record_lock`
and one save. The record holds the whole batch or none of it. **No value is written** — the fields
of the record and of every run are byte-identical afterwards, which is asserted rather than
claimed.

**Rejected:** a client-side loop over the existing per-candidate operation. It needs no backend
change and is retry-safe, and it was still wrong for the reason
`routes._mint_transcript_proposals` had already written down for the transcript case: N requests,
each with its own `If-Match`, means a closed tab or a `412` partway through leaves a record holding
part of an import with **no surface able to say which part**. The scientist's act is one act.

**Decided — partial success is split by whether the caller can fix it.** A candidate that is
intrinsically unproposable (sources disagree, structural, no write path in this build) is reported
with the server's own reason and skipped; the review screen already shows that reason, so nothing
is a surprise. A candidate that needs a run when none was named refuses the **whole batch**, because
sending only the rest would silently leave the run's values behind.

**Decided — `run_id` behaves differently here than on the per-candidate operation, deliberately.**
There, a run given for a record-scoped target is refused, because the caller named one candidate.
Here one run is given for a whole import and applied only to the candidates a run owns, because a
record-scoped candidate in the same batch is not a mistake. The difference is stated on the
operation, in the API client, and on the screen.

**Consequence, stated rather than left to be found:** `historical_import.UNBUILT_STEP` is now
`None`. The constant and the `session_view` mechanism are KEPT, so a future unbuilt step declares
itself in the same list the surface renders from and cannot be shown as available by omission.
`furthest_step` can now reach `add_to_experiments`, on the strict criterion that every proposable
candidate has been sent — and it drops back to `review` when a re-reconstruction mints new ones.

