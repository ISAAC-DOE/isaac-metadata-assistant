"""ISAAC Local Import Bundle v1 — builder, loader, validator, value states.

The contract is ``bundle-v1.schema.json`` (beside this file) plus the checks here
that JSON Schema cannot express: total size, per-string length, referential
integrity, and — the one that matters most — that every value's state is the one
:func:`derive_value_state` computes from parser output plus recorded decisions.
Human-readable contract: ``docs/local-import-bundle-contract.md``.

FOUR AUTHORITIES, KEPT APART (see :data:`AUTHORITIES`): what a source says; what
extraction or interpretation made of it; what a scientist confirmed; and what the
deterministic schema validators decide. A bundle carries the first three and is
judged by none of the official validators — it is not a record.

THE STATE RULE, IN ONE SENTENCE: parser output can produce only
:data:`PARSER_STATES`; a registered fill rule (:data:`FILL_RULES`, 1.18.0; since 1.19.0 one of
them rests on a CHECKED, stated AI reading) makes an undecided value ``filled``; an AI interpretation no
fill rule takes can lift a value to ``needs_review`` and never higher; only a ``scientist_decisions`` entry produces ``scientist_confirmed``
or ``rejected``, and a decision always wins over a fill. The validator recomputes this for every value and refuses a bundle
whose stored state disagrees, so a hand-edited ``"value_state":
"scientist_confirmed"`` is a schema-valid but contract-INVALID bundle.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import math
import re
from functools import lru_cache
from pathlib import Path, PurePosixPath
from typing import Any, Iterable, Mapping, Sequence

from .. import spec_file_scans as _sfs
from ..spec_file_scans import (  # re-exported: callers and tests use these names from this module
    SPEC_ENERGY_SCAN_COMMANDS,
    SPEC_FILE_SCANS_RULE_ID,
    exported_copy_of as _exported_copy_of,
    safe_relative as _safe_relative,
    spec_file_scans,
)

FORMAT_ID = "isaac.local-import-bundle"
#: 1.2.0 (additive): ``processed_outputs[]`` — the scientists' own Athena/Demeter outputs,
#: kept OUT of ``runs[]`` (see :func:`_processing_origin`).
#: 1.3.0 (additive): ``ai_interpretation.field_path`` / ``.run_ids`` (absorber readings on
#: record groups), the ``eligibility_rederived`` log, and a larger writable set
#: (:data:`WRITABLE_ADDED_IN`), so eligibility stored by an older build can be STALE.
#: 1.4.0 (additive): the ``set_clock_time_zone`` experiment decision (a 1.3.0 validator would
#: refuse a bundle that uses it), the ``confirm_clock_time_zone`` question kind, the optional
#: ``candidates[].local_clock`` block and ``scientist_decisions[].clock_zone_binding``, and the
#: import rule :data:`XDC_START_RULE_ID`. Nothing becomes newly writable
#: (``timestamps.acquired_start_utc`` already was), so :data:`WRITABLE_ADDED_IN` is unchanged.
#: 1.5.0 (additive): a larger writable set — ``context.electrochemistry.control_mode``
#: (:data:`WRITABLE_ADDED_IN`, :data:`LOCAL_ANSWER_FIELDS`), so eligibility stored by an older
#: build can be STALE, exactly as at 1.3.0. No section, field or enum of the bundle changes.
#: 1.6.0 (additive, DEC-91): three capture decisions a 1.5.0 validator would refuse —
#: ``keep_apart`` on the new target kind ``merge_candidate``, ``select_athena_version`` on a
#: processing result (with the derived ``athena_result_of_record``), and
#: ``set_not_counter_positions`` on the experiment (decision field ``not_counter_positions``) —
#: plus the optional ``superseded_merge_candidates`` section and a merge decision's combined
#: group (``merged_by_decision``). Nothing becomes newly writable, so no eligibility is STALE.
#: 1.7.0 (additive, DEC-92): a larger writable set — ``context.electrochemistry.current_setpoint_mA_cm2``
#: (:data:`CURRENT_SETPOINT_PATH`), the set-point the schema requires of a confirmed galvanostatic
#: run, so eligibility stored by an older build can be STALE, exactly as at 1.3.0 and 1.5.0. No
#: section, field or enum of the bundle changes.
#: 1.8.0 (bounds only): ``scientist_decisions`` and ``ai_interpretations`` may hold up to 200,000
#: entries (:data:`MAX_SCIENTIST_DECISIONS`, :data:`MAX_AI_INTERPRETATIONS`; 20,000 before, while
#: ``missing_values`` and ``exposures`` allowed 200,000). Both are append-only, so at the old bound
#: no further answer could ever be written. A 1.7.0 validator refuses a bundle past 20,000, hence
#: the version. Nothing becomes newly writable; the upgrade is disclosed (:data:`CHANGES_ADDED_IN`).
#: 1.9.0 (additive): a ``set_counter_positions`` decision may name ``-1`` among its ``positions`` —
#: the LAST filename token, whatever the name's length (``grouping.LAST_POSITION``, ``decide
#: --positions last``). Measured on a real beamtime: the counter was always the last token, at positions
#: 3..10, and no fixed list could say so. A merge decision may carry ``same_conditions_tokens`` (``decide
#: --same-conditions``): the file-name words the scientist said are labels, not conditions. A 1.8.0
#: validator refuses a bundle holding either, hence the version. Nothing becomes newly writable; the
#: upgrade is disclosed (:data:`CHANGES_ADDED_IN`).
#: 1.10.0 (additive): the optional ``vocabulary_requests`` section — an answer a scientist gave
#: (``decide``, a ``template import`` cell, a ``template adopt`` cell of their own sheet) that its
#: field refused ONLY because it is not on the field's allowed list (:func:`off_list_only`). It is
#: kept as a request for the vocabulary, never as a decision or a value, and ``bundle propose-terms``
#: drafts it. A 1.9.0 validator refuses a bundle holding the section, hence the version. Nothing
#: becomes newly writable; the upgrade is disclosed (:data:`CHANGES_ADDED_IN`).
#: 1.11.0 (additive): a second origin rule for ``processed_outputs[]`` — a file a generic reader read
#: whose ENGINE classification is ``processed_spectrum`` (:data:`ENGINE_ORIGIN_RULE_ID`, basis
#: ``engine_classification``: the scientists' quick merges, headerless two-column text) is a processed
#: output, never a run — and its link rule, :data:`LEGACY_LINK_RULE_ID` (match ``legacy_number``; link
#: notes ``spans_several_runs`` and ``run_has_no_scans``). A 1.10.0 validator refuses a bundle holding
#: either, hence the version. Nothing becomes newly writable; the upgrade is disclosed
#: (:data:`CHANGES_ADDED_IN`): a bundle imported before holds such files as runs until re-imported.
#: 1.12.0 (additive): the optional ``scan_notes`` section (:mod:`.scan_notes`) — what a file says about a run's
#: scans (``exclude`` / ``start_from`` / ``keep_only`` / ``flag``), as a Claude reading pass found it and the loader
#: found its quote in the cited file (:mod:`.reading_check`). An AI reading, never a decision: no record reads it,
#: and the processing step may cite it in a scan-selection proposal (``scan_notes.scan_notes_for_run``). A 1.11.0
#: validator refuses a bundle holding the section, hence the version. Nothing becomes newly writable; the upgrade
#: is disclosed (:data:`CHANGES_ADDED_IN`).
#: 1.13.0 (additive): a third processed-output origin rule, :data:`AVERAGE_TITLE_ORIGIN_RULE_ID` (basis
#: ``average_title``): beside SPEC acquisition runs, a file a GENERIC reader read whose own scan title states an average
#: of N spectra (a PyMca ``.mca`` average, which the engine calls a detector product) is a processed output linked by
#: legacy number, never a run; a file in a MERGE folder whose content says no such thing stays a run, with a note. A 1.12.0 validator refuses the new enum values, hence the
#: version. Nothing becomes newly writable; a 1.12.0 bundle keeps such files as runs until re-imported, and its first
#: save says so (:func:`average_title_runs`).
#: 1.14.0 (import rules only; the bundle's shape is unchanged): four readings a 1.13.0 build did not make at import —
#: a signed potential token in a file name (``bl15.filenames.signed_potential.v1``, and no set-point from a range, a
#: pulse or a trailing OCV), the technique from the instrument configuration (``suggestions.TECHNIQUE_RULE_ID``), a
#: pellet-standard field asked only where a source mentions it (``suggestions.MENTION_GATE_RULE_ID``), and a comment
#: line left over from an earlier run (``suggestions.STALE_COMMENT_RULE_ID``). Only a re-import applies them, and a
#: re-import keeps every id the earlier build gave (new candidates are numbered last; a newly filled slot keeps its
#: number). Nothing becomes newly writable; the upgrade is disclosed (:data:`CHANGES_ADDED_IN`). The version is bumped
#: so a bundle says which readings it was imported with.
#: 1.15.0 (additive): the ``export_despite_completeness`` record-group decision. A scientist's word that a record the
#: LOCAL record-completeness gate holds (``completeness.py``: a condition that keeps it apart from another record is
#: not in it, or it says what another record says) is exported anyway, for that record body
#: (``value``: ``{"body_sha256", "held_by"}``). Recorded by ``bundle export --allow-indistinguishable --by``; later
#: exports honour it while the body is the same. A 1.14.0 validator refuses the new enum value, hence the version.
#: Nothing becomes newly writable; the bundle's other shapes are unchanged.
#: 1.16.0 (import rules only, and two additive enum values): readings a 1.15.0 build did not make at import — the
#: potential an SSRL XDC run's NAME writes (``suggestions.NAME_POTENTIAL_RULE_ID``, a suggestion that needs review,
#: compared with the run's comment lines; open circuit, ``suggestions.OPEN_CIRCUIT_RULE_ID``, suggests the control
#: mode); a SPEC-format file whose scan title names the scans it was computed from is a processed output, kept by
#: :data:`AVERAGE_TITLE_ORIGIN_RULE_ID` and linked by :data:`TITLE_LINK_RULE_ID` (new enum values: an additive schema
#: change, so a 1.16.0 validator refuses such a bundle); a macro-driven run with no declaring block is no conflict
#: (:data:`NOT_A_CONFLICT_RULES`). Only a re-import applies them; new candidates are numbered after every other, a
#: comment-line candidate the name now answers keeps its id and targets no field, and a conflict no longer made keeps
#: its number unused. A file that is no longer a run takes its run's ids with it, so run, candidate and value ids after
#: it renumber (as at 1.11.0 and 1.13.0). Nothing becomes newly writable; the upgrade is disclosed
#: (:data:`CHANGES_ADDED_IN`).
#: 1.17.0 (additive; C4 and C7 of the 22 Nov 2026 plan, skill audit of 18 Nov 2026, findings 10 and 15): the optional
#: ``consents`` section — the scientist's answer to whether Claude may read this beamtime's files under the ISAAC usage
#: agreement, and the name it was given under (``mutations.record_consent``, ``bundle consent --by``), so a second
#: session reads it (``bundle status``) instead of asking again. Append-only; the latest entry holds. And a command that
#: only READS never writes ``bundle.json``: the parser values it prints are recorded in
#: ``mutations.PENDING_EXPOSURES_FILE`` beside it, read back by every load and folded into ``exposures`` by the next write
#: (the blind protocol, contract §11, is unchanged), so two readers never trip "the bundle changed since it was read" and
#: an older bundle is upgraded by the next write, never by a look. ``format_upgrades[].statement`` may be up to 4000
#: characters (3000 before: the statement of a 1.7.0 bundle's upgrade, which appends every later version's note, passed
#: it). A 1.16.0 validator refuses the new section and the longer statement, hence the version. Nothing becomes newly writable; the upgrade is disclosed (:data:`CHANGES_ADDED_IN`).
#: 1.18.0 (the project owner's decision of 2026-11-25, "fill first, review at the end",
#: ``docs/fill-first-design-2026-11-25.md``; DEC-96): the value state ``filled`` (:data:`STATE_FILLED`) and the
#: optional ``candidates[].fill`` / ``missing_values[].fill`` block. A value a registered fill rule supports
#: (:data:`FILL_RULES`: :data:`FILL_PARSER_EXACT_RULE_ID`, :data:`FILL_DOMAIN_RULE_ID`) and no scientist decided is
#: ``filled``: eligible, composed into a draft as ``inferred`` with a derivation entry naming its rule, and not asked.
#: Derived, never trusted: the validator re-derives it and refuses a stored ``filled`` no rule gives. A scientist
#: decision always wins. A 1.2.0-1.17.0 bundle whose values this build fills is STALE (:func:`stale_eligibility`)
#: until its next write, which logs each moved value in ``eligibility_rederived``; the upgrade is disclosed
#: (:data:`CHANGES_ADDED_IN`).
#: 1.19.0 (slice 2 of DEC-96, DEC-97): a reading a Claude reading pass gave keeps the quote check its load made
#: (``ai_interpretations[].quote_check``: result, checker, reading-pass id, and the checked file's path, source id and
#: ``content_sha256``, and ``reading_sha256`` over what the reading says) and its finding's scope
#: (``ai_interpretations[].scope``), and one fill rule rests on it (:data:`FILL_READING_STATED_RULE_ID`, a stated
#: reading whose quote itself states the value; ``fill.readings`` and ``fill.reading_pass_ids`` name the readings a fill
#: rests on or agrees with). An INFERRED reading never fills: an inference from indirect quotes is a judgment, so the
#: scientist is asked (it stays a suggestion on the question). A 1.18.0 validator refuses the new fields and the new
#: rule id, hence the version. :data:`FILL_RULE_SET` 2: a 1.18.0 bundle (rule set 1) is STALE where
#: a value moves, and its next write re-derives it; a reading without the block never fills, so an older bundle's
#: readings fill only once loaded again with the check (the checked reading is recorded beside the older one).
#: 1.20.0 (slice 3 of DEC-96, DEC-98): four rules over the folder, the people and the held potential
#: (:data:`FOLDER_FILL_RULES`): a sample measured in electrolyte under a potential its own files give takes the
#: environment convention the scientist gives ONCE for the beamtime (:data:`ENVIRONMENT_CONVENTION_DECISION`, the new
#: experiment decision; :data:`FILL_ENVIRONMENT_RULE_ID`); the facility and beamline
#: the folder name and the SPEC fingerprint agree on (:data:`FILL_FACILITY_RULE_ID`); the producing organization is that
#: facility (:data:`FILL_ORGANIZATION_RULE_ID`, the scientist's answer); the producing group is the PI the folder names
#: (:data:`FILL_GROUP_RULE_ID`). The import keeps the shared readme's header lines (``experiment.beamtime_header_lines``)
#: so the group rule can check them; a bundle imported before holds none, and the group rule fills it only once it is
#: imported again. A 1.19.0 validator refuses the new rule ids, the new decision and the new field, hence the version.
#: :data:`FILL_RULE_SET` 3: a rule set 2 bundle is STALE where a value moves.
#: 1.21.0 (slice 4 of DEC-96, DEC-99): the END REVIEW. ``isaac bundle review`` lists the values a rule filled that the
#: built records carry; on the scientist's yes ONE experiment decision ``review`` (:data:`REVIEW_DECISION`) binds each
#: listed fill by its target, value, rule and an evidence hash (``reviewed_fills``, :func:`fill_evidence_sha256`, the
#: clock-zone binding pattern), and each bound fill derives ``scientist_confirmed`` with the ``review`` block (basis
#: :data:`REVIEW_BASIS`). Any change to a bound item returns it to ``filled``. A 1.20.0 validator refuses the new
#: decision, its field and the block, hence the version; no rule changed, so :data:`FILL_RULE_SET` stays 3.
#: 1.22.0 (slice 5a of the 28 Nov 2026 design, DEC-100; ``docs/guesses-and-review-page-design-2026-11-28.md``): GUESSES
#: FILL, AS YELLOW. The value state ``guessed`` (:data:`STATE_GUESSED`) beside ``filled``: an INFERRED Claude reading
#: whose quote is checked against the file, which names this target and whose value its field takes, fills the value as
#: a guess (:data:`FILL_READING_INFERRED_RULE_ID`; never a sample's own label as its material, never the environment,
#: never where two readings disagree). It is eligible and composes as ``inferred`` like a fill, with a derivation entry
#: that marks it a guess and carries the reading's quote, file and line; it is not asked; the end review lists it under
#: its own heading. Every value has ONE colour (:func:`value_colour`, :data:`FILL_RULE_COLOURS`): green, yellow or red.
#: The final check before an upload (``bundle upload --guesses-ok``) records who sent yellow values unconfirmed, as the
#: experiment decision :data:`SUBMIT_WITH_GUESSES_DECISION`. A 1.21.0 validator refuses the new state, rule and
#: decision, hence the version; :data:`FILL_RULE_SET` 4: a rule set 3 bundle is STALE where a value moves.
#: 1.23.0 (slice 5b of the 28 Nov 2026 design, DEC-101): RECORD GROUPS AND CLEAN CURVES TAKEN BY RULE. A proposed record
#: group with no problem is taken as the grouping by :data:`GROUP_CLEAN_RULE_ID`, and an undecided processing result with
#: no warning goes into its record as the skill's processing by :data:`CURVE_CLEAN_RULE_ID`, each marked by the derived
#: block :data:`TAKEN_KEY` (``{"rule_id"}``) the validator re-derives; both are yellow until the scientist confirms or
#: approves them, and a scientist's decision always wins. A 1.22.0 validator does not re-derive the block and its
#: records never carry such a group or curve, hence the version; no value's fill rule changed (:data:`FILL_RULE_SET` 4).
#: 1.24.0 (slice 5c of the 28 Nov 2026 design, DEC-102): ANSWERS CARRY OVER, AS YELLOW. A sample-level value (an answer,
#: a fill or a guess) reaches the other runs of the same sample that have none of their own
#: (:data:`FILL_SAME_SAMPLE_RULE_ID`); a scientist's answer for one sample is offered as a guess to sibling samples whose
#: evidence is the same (:data:`FILL_SIBLING_ANSWER_RULE_ID`); and, when the scientist turned the answer memory on, an
#: earlier beamtime's answer whose scope matches fills yellow (:data:`FILL_EARLIER_ANSWER_RULE_ID`), the matching
#: entries kept in the optional section :data:`EARLIER_ANSWERS_KEY` so the validator re-derives it. Each fill block
#: names where it came from (``carried_from``). A 1.23.0 validator refuses the rules, the block key and the section,
#: hence the version; :data:`FILL_RULE_SET` 5: a rule set 4 bundle is STALE where a value moves.
#: 1.25.0 (slice 5d, the skill-friction findings of 28 Nov 2026, DEC-103): a reading's ``strength`` may be
#: :data:`CONTRADICTS_LOCATOR` — the reader says the PARSER's locator does not support the value read there. It names no
#: value of its own, fills nothing, blocks the fill of the value it names and is shown beside its question. A 1.24.0
#: validator refuses the strength, hence the version. :data:`FILL_RULE_SET` 6: a reading that is only a sample's own
#: label no longer stops a fill (:func:`bare_label_reading`), so a rule set 5 bundle is STALE where a value moves. The
#: taken block is re-derived under a narrower counter gate (``naming_question_open(regroup_only=True)``), so it is
#: checked only on a 1.25.0+ label (:data:`TAKEN_REVISED_AT`): an older label's next write re-derives it.
#: 1.26.0 (slice 5f, DEC-105): the file-name counter DEDUCED from a file sequence (:data:`grouping.COUNTER_DEDUCTION_RULE_ID`,
#: yellow): a zero-padded number unique per file and never out of time order, which the logbook states as file numbers
#: (or which rises with every run's start time), is a counter while no scientist answered the counter question; groups
#: are proposed under it, the question is listed as information with the reason (``deduced``), and the naming counts as
#: settled (:func:`naming_check` ``deduced``). The findings field ``grouping.counter_positions`` (a reading recorded on
#: the cited source) is the stated witness. A 1.25.0 validator derives other taken blocks and fills from the same bundle,
#: hence the version; :data:`FILL_RULE_SET` 7 (name-bound readings fill under the deduction), and the taken block is held
#: to this build's derivation from a 1.26.0 label (:data:`TAKEN_REVISED_AT`).
#: 1.27.0 (slice 5h, DEC-106): RESOLVE BY COMMON SENSE, AS YELLOW (``common_sense.py``). Three fill rules of missing
#: values: the environment ``operando`` for a run held at a potential in electrolyte while the scientist gave no
#: convention, ``in_situ`` where the beamtime's own words say so (:data:`FILL_OPERANDO_RULE_ID`); the one potential scale
#: the beamtime's logbook names (:data:`FILL_SCALE_RULE_ID`); the reaction's drive and catalysis for a held electrochemical
#: run (:data:`FILL_REACTION_KIND_RULE_ID`). The taken block of a record group may carry ``common_sense`` notes (a
#: condition the evidence weighs, :data:`CONDITION_WEIGHT_RULE_ID`; a file number two differently named runs share,
#: :data:`DUPLICATE_NUMBER_RULE_ID`; a logbook remark kept, :data:`LOGBOOK_REMARK_RULE_ID`), and a processed curve whose
#: only warnings are QC warnings or review flags is taken by :data:`CURVE_WARNED_RULE_ID` with its ``warnings``. A 1.26.0
#: validator refuses the rule ids and the block keys, hence the version; :data:`FILL_RULE_SET` 8, and the taken block is
#: held to this build's derivation from a 1.27.0 label (:data:`TAKEN_REVISED_AT`).
#: 1.28.0 (slice 5i, DEC-107): ANCHORED KNOWLEDGE, the middle ground between the deterministic rules and Claude's own
#: knowledge. A reading's ``strength`` may be :data:`KNOWLEDGE` (Claude's general knowledge), only for the fields of
#: :data:`KNOWLEDGE_FIELDS` (the producing group, the organization, the facility's full name, a stated formula's long name)
#: and only with an ``anchor``: the exact token in the files it rests on (a folder-name token, or a word of a file at a
#: locator) and the check the load made of it (:func:`knowledge_anchor_problem`; no anchor, refused at load). A checked
#: one fills a missing value YELLOW, as a guess, by :data:`FILL_KNOWLEDGE_RULE_ID`, after every other rule, a group that
#: extends the folder's surname replacing the folder's fill. A run's corroboration that it was electrochemical cites its
#: own section before a beamtime-wide line about the same fact (:func:`run_corroboration`). A 1.27.0 validator refuses
#: the strength, the block and the rule, hence the version; :data:`FILL_RULE_SET` 9.
#: 1.29.0 (DEC-109): ANSWERS WORTH A CHECK, CONFIRMED. An answer the beamtime's own files say otherwise about is saved as
#: given and said once with its evidence (``answer_doubts``; derived, never stored). The scientist's yes that such an
#: answer stands, after the list was read to them, is ONE experiment decision :data:`CONFIRM_DOUBTS_DECISION`
#: (``bundle doubts --confirm <id> --by``; never ``decide``) whose ``value`` lists each confirmed doubt by kind, target
#: and value key (:func:`doubt_confirmation_errors`). It changes no value, colour or fill, and stops applying the moment
#: the answer's value changes. A 1.28.0 validator refuses the decision kind, hence the version; an older bundle holds
#: none, so it reads as having no confirmations. No fill rule changed (:data:`FILL_RULE_SET` 9).
#: 1.30.0: THE ELECTROLYTE READ AS A WHOLE, SPLIT BY RULE. A Claude reading of ``context.electrochemistry.electrolyte``
#: (offered unsplit on its name and concentration since 1.19.0, and never filled) whose value is one plain statement
#: (``0.1 M KOH``, ``1 mM NaOH``, ``0.1 mol L-1 KOH``) is split by :data:`FILL_ELECTROLYTE_SPLIT_RULE_ID` and each part
#: fills its member under the reading's own rule, green when stated, yellow (a guess) when inferred, under every gate a
#: single-field reading has, a disagreement on either member stopping both (:func:`split_problem`). The fill block names
#: the split (:data:`SPLIT_KEY`). A 1.29.0 validator refuses the block key, hence the version; :data:`FILL_RULE_SET` 10:
#: a rule set 9 bundle holding such a reading is STALE, and its next write fills it (no reading need be loaded again).
#: Also 1.30.0: A CONDITION LABEL PROPOSED FROM THE FILES FILLS, YELLOW (:data:`FILL_CONDITION_LABEL_RULE_ID`, DEC-106):
#: the sample id per electrode, the filter every reading states and a cycling history whose token settles its wording
#: fill a label slot a save adds for them (``labels.take_slots``) and are not asked; a bare cycling number fills only when
#: the beamtime's other lines all read it one way (:data:`FILL_CONDITION_LABEL_EVIDENCE_RULE_ID`), and a split or a
#: disagreement is still asked. The schema's rule enum gains the id (same version, same rule set).
#: Also 1.30.0: THE TAKEN BLOCKS ARE HELD TO THE 1.30.0 DERIVATION (:data:`TAKEN_REVISED_AT`, the remark decisions of
#: 2 Dec 2026): ``logbook_inferred_note_applied`` is no longer a hard curve flag, and more phrases recognise a logbook
#: remark, so a 1.27.0-1.29.0 label's stored ``taken_by_rule`` blocks are STALE, never INVALID, until its next write.
#: 1.31.0 (loop 2 of the 2 Dec 2026 audit): THE FILTER BY THE I0 COUNT RATE (:data:`FILL_FILTER_RATE_RULE_ID`,
#: yellow): a filter disagreement whose curve's scans state one filter, and whose I0 count rate matches this beamtime's
#: runs that agree on it and is far from every other reading's, fills the filter label and is a ``common_sense`` note on
#: the group's taken block. The schema's fill and note rule enums gain the id, and a 1.30.0 build derives other fills
#: and taken blocks from the same bundle, hence the version; :data:`FILL_RULE_SET` 11, and the taken block is held to
#: this build's derivation from a 1.31.0 label (:data:`TAKEN_REVISED_AT`): a 1.30.0 bundle is STALE, never INVALID,
#: until its next write re-derives it.
#: 1.32.0 (loop 3 of the 2 Dec 2026 audit): THE HISTORY BY THE RUN'S OWN STEP ROW
#: (:data:`FILL_CONDITION_LABEL_STEP_ROW_RULE_ID`, yellow): the import keeps every Step row of the logbook's tables, a
#: File Number or not (``experiment.logbook_step_rows``), and a run whose file name carries a step token that one row of
#: its own sample section names, which states the cycling with a unit, has its history worded from that row. The schema
#: gains the section and the fill rule enum the id, hence the version; :data:`FILL_RULE_SET` 12: a rule set 11 bundle is
#: STALE where a value moves, and only a bundle imported again holds the rows the rule reads.
FORMAT_VERSION = "1.32.0"
#: The electrochemical control mode. Its allowed values are the official schema's enum (read at
#: runtime by :func:`value_problem`); the schema's conditional rules key the set-point a record
#: requires on it (:func:`required_record_paths`). Never defaulted, never derived.
CONTROL_MODE_PATH = "context.electrochemistry.control_mode"
#: The commanded current DENSITY of a galvanostatic run (``number``, mA per cm², the unit in the
#: name; the schema requires it when ``control_mode`` is ``galvanostatic``). Never defaulted, never
#: derived — in particular never computed from a total current and an electrode area.
CURRENT_SETPOINT_PATH = "context.electrochemistry.current_setpoint_mA_cm2"
#: Paths this build can write that the build of an older format version could not. A value at
#: one of them whose stored eligibility differs from this build's is STALE, not tampered.
WRITABLE_ADDED_IN: Mapping[str, frozenset] = {
    "1.3.0": frozenset({"context.electrochemistry.potential_setpoint_V"}),
    "1.5.0": frozenset({CONTROL_MODE_PATH}),
    "1.7.0": frozenset({CURRENT_SETPOINT_PATH}),
}
#: Missing values of a path made writable AT or AFTER this version are numbered after every other
#: path's (:func:`_value_id_order`), so a re-import by a newer build keeps every value id an
#: import by the 1.4.0 build gave the same files (answers keyed by value id still reach their field).
VALUE_IDS_APPEND_FROM = "1.5.0"
#: Import-time rules a format version added: ``version -> ((run source_type, rule id), ...)``. A
#: bundle an older build imported has none of that rule's candidates on such runs, and nothing but
#: a re-import adds them; the first save by this build says so in its ``format_upgrades`` entry.
IMPORT_RULES_ADDED_IN: Mapping[str, tuple] = {
    "1.4.0": (("generic:ssrl_xdc_v1", "ssrl_xdc_scan_start_v1"),),
}
_VERSION_ORDER = ("1.0.0", "1.1.0", "1.2.0", "1.3.0", "1.4.0", "1.5.0", "1.6.0", "1.7.0", "1.8.0", "1.9.0", "1.10.0", "1.11.0", "1.12.0", "1.13.0", "1.14.0", "1.15.0", "1.16.0", "1.17.0", "1.18.0", "1.19.0", "1.20.0", "1.21.0", "1.22.0", "1.23.0", "1.24.0", "1.25.0", "1.26.0", "1.27.0", "1.28.0", "1.29.0", "1.30.0", "1.31.0", "1.32.0")
#: A change a format version made that moves no eligibility and adds no import rule, but that the
#: first save by a newer build still DISCLOSES in its ``format_upgrades`` entry (never silently).
CHANGES_ADDED_IN: Mapping[str, str] = {
    "1.8.0": ("1.8.0 raises the bounds on scientist_decisions and ai_interpretations from 20,000 to 200,000 "
              "entries (append-only logs; at 20,000 no further answer could be written)"),
    "1.9.0": ("1.9.0 lets a counter answer name the LAST token (--positions last) and a merge say its names differ only "
              "in labels (--same-conditions)"),
    "1.10.0": ("1.10.0 keeps an answer off its field's list as a vocabulary request (never a decision or a value) for "
               "`bundle propose-terms`"),
    "1.11.0": ("1.11.0 keeps a file the engine reads as a processed spectrum (the scientists' quick merges) as a "
               "processed output linked by legacy number, never a run; a bundle imported before holds such files as runs "
               "until re-imported"),
    "1.12.0": "1.12.0 keeps a reading pass's notes about a run's scans (scan_notes) as AI readings, never decisions",
    "1.13.0": ("1.13.0 keeps a file whose scan title states an average of several spectra beside SPEC acquisitions (the "
               "scientists' averages, e.g. a .mca) as a processed output linked by legacy number, never a run; a bundle "
               "imported before holds such files as runs until re-imported; and takes the scientist's set_role decision for a record group (sample, reference or "
               "alignment)"),
    "1.14.0": ("1.14.0 reads at import, only on a re-import: a signed potential in a file name "
               "(bl15.filenames.signed_potential.v1; none from a range, a pulse or a trailing OCV), the technique from the "
               "instrument (isaac.suggest.technique_from_configuration.v1), pellet fields only where mentioned "
               "(isaac.import.optional_field_asked_where_mentioned.v1), stale comment lines "
               "(isaac.import.comment_possibly_stale.v1); a re-import keeps every id the earlier build gave"),
    "1.15.0": ("1.15.0 keeps the scientist's export_despite_completeness decision on a record group: a record the local "
               "record-completeness gate holds is exported anyway, for that record body, by `bundle export "
               "--allow-indistinguishable --by`"),
    "1.16.0": ("1.16.0 reads at import, only on a re-import: an SSRL XDC run's name potential, a suggestion "
               "(isaac.suggest.name_potential.v1, isaac.suggest.name_open_circuit.v1); a SPEC-format file whose scan "
               "title names other scans is a processed output, never a run (bl15.classify.processed_scan_title.v1, "
               "isaac.processed_output.link_by_title_scans.v0; later run, candidate, value and some question ids then "
               "name other runs, and answers import refuses such a row as stale); no "
               "conflict (its id kept, unused) for comment-line events (isaac.import.comment_lines_are_events.v1), "
               "positions within motor resolution (isaac.import.position_within_motor_resolution.v1) or an "
               "overwritten macro (isaac.import.macro_run_line.v1); suggestions only: the clock zone from #E/#D (isaac.suggest.clock_zone_from_epoch_pair.v1), a "
               "BL4-3 standard's role (isaac.grouping.xdc_standard_name.v1), the scanned edge "
               "(isaac.suggest.absorber_from_scanned_range.v1)"),
    "1.17.0": ("1.17.0 keeps the scientist's consent to Claude reading these files, and their name (consents; `bundle "
               "consent`, `bundle status`); a read no longer writes bundle.json: the values it prints go to "
               "exposures.pending.jsonl, folded in by the next write"),
    "1.18.0": ("1.18.0 fills, without asking, a value a registered rule supports and no scientist decided (value state "
               "filled, rules isaac.fill.parser_exact.v1, isaac.fill.stored_convention.v1, "
               "isaac.fill.domain_from_acquisition.v1): it goes into a draft as inferred, naming its rule, for review at "
               "the end, and any decision wins over it"),
    "1.19.0": ("1.19.0 keeps each Claude reading's quote check (quote_check) and scope; a stated reading whose checked "
               "quote itself states the value fills it (isaac.fill.reading_stated.v1), never an inferred one, a sample's "
               "own label as its material, or a beamtime reading on a run-level or sample field; an older reading fills "
               "only once its findings are loaded again"),
    "1.20.0": ("1.20.0 asks once for the beamtime whether its measurements held at a potential were operando or in "
               "situ (set_environment_convention) and fills each such run with the answer "
               "(isaac.fill.environment_from_held_potential.v1, DEC-98); the facility and "
               "beamline the folder name and the SPEC fingerprint agree on (isaac.fill.facility_from_folder.v1); the "
               "producing organization as that facility (isaac.fill.organization_from_facility.v1); and the producing "
               "group from the PI the folder names (isaac.fill.group_from_folder_pi.v1), which needs the readme's "
               "header lines the import now keeps, so a bundle imported before takes it only once imported again"),
    "1.21.0": ("1.21.0 adds the end review (`bundle review`): the scientist's yes over the values a rule filled in the "
               "built records is ONE review decision binding each value, its rule and its evidence; a bound value is "
               "scientist_confirmed (basis reviewed_final_records) until any of them changes, when it is filled again "
               "(DEC-99)"),
    "1.22.0": ("1.22.0 fills a value an inferred Claude reading gives, whose quote was checked against the file, as a "
               "GUESS (value state guessed, rule isaac.fill.reading_inferred.v1, DEC-100): yellow, never green; it goes "
               "into a draft as inferred, marked a guess, is listed apart in the end review, and the final check before "
               "an upload asks the scientist about every yellow value (submit_with_guesses); a record whose potentials "
               "have no stated scale now asks the scale before it can be exported"),
    "1.23.0": ("1.23.0 takes a clean proposed group and a clean curve by rule (DEC-101), yellow until confirmed; a "
               "decision wins"),
    "1.24.0": ("1.24.0 carries answers over, yellow (DEC-102): within a sample, to sibling samples, and from earlier "
               "beamtimes with the answer memory on; any answer beats them"),
    # kept short: an older bundle's upgrade note appends every later note, within format_upgrades' 8000 characters (6000 before 1.26.0)
    "1.25.0": "1.25.0: strength contradicts_locator; a bare label no longer stops a fill (DEC-103)",
    "1.26.0": "1.26.0: the file-name counter deduced from a file sequence, yellow until confirmed (DEC-105)",
    "1.27.0": "1.27.0: common sense, yellow: operando, the logbook's one scale, reaction kind, weighed conditions (DEC-106)",
    "1.28.0": "1.28.0: anchored knowledge, yellow: the group, organization or facility long name, a formula's name (DEC-107)",
    "1.29.0": "1.29.0: confirm_doubts, the scientist's yes that an answer worth a check stands (DEC-109)",
    "1.30.0": ("1.30.0: an electrolyte read as a whole, one plain statement, is split into name and concentration "
               "(isaac.fill.electrolyte_split.v1) and fills both as its reading would; a condition label proposed "
               "from the files fills yellow, not asked (isaac.fill.condition_label_proposed.v1; a bare cycling number "
               "the beamtime's other lines all read one way, isaac.fill.condition_label_by_evidence.v1)"),
    "1.31.0": ("1.31.0: a filter disagreement the I0 count rate settles takes the filter the curve's own scans record, "
               "yellow, not asked (isaac.fill.filter_by_i0_rate.v1)"),
    "1.32.0": ("1.32.0: the import keeps every Step row of the logbook's tables (experiment.logbook_step_rows), and a "
               "run whose file name carries a step its own sample section's row names, with the cycling written with a "
               "unit, has its history worded from that row, yellow, not asked (isaac.fill.condition_label_by_step_row.v1; "
               "only a bundle imported again holds the rows)"),
}
#: A field composed into a draft only beside another of the SAME run (interim decision for the
#: set-point, pending domain-owner review; ``records.compose_group`` applies it). The CURRENT
#: set-point has no entry (DEC-92): its unit, mA per cm², is fixed by its name and no schema field
#: declares a reference it is relative to, as ``potential_scale`` is for a potential; the schema
#: requires nothing beside it, and an electrode area would matter only to DERIVE a density from a
#: total current, which is never done.
COMPOSES_ONLY_WITH: Mapping[str, str] = {
    "context.electrochemistry.potential_setpoint_V": "context.electrochemistry.potential_scale",
}
SCHEMA_FILE = Path(__file__).with_name("bundle-v1.schema.json")
BUNDLE_FILE = "bundle.json"

OFFICIAL_RECORD_NOTICE = (
    "This is an ISAAC Local Import Bundle, NOT an official ISAAC record and not a "
    "validated one. It holds what the deterministic readers extracted from your files "
    "and the evidence for each value. Nothing in it has been confirmed by a scientist "
    "unless a scientist_decisions entry says so, and nothing in it has been checked "
    "against the official ISAAC schema. An official record is produced only by "
    "`isaac export` from a reviewed draft."
)

# --- bounds ------------------------------------------------------------------
#
# Generous but finite. Each is tied to a ceiling the engine already enforces, so a
# bundle built from any reading the engine accepts fits, and a bundle that does not
# fit was produced (or edited) by something else.

#: One run per acquisition at most, and the walk inventories at most
#: ``ArchiveLimits.max_entries`` (5,000) entries — 4x the measured 1,192-file corpus.
MAX_RUNS = 5_000
#: The engine's own ``historical_import.MAX_CANDIDATES_PER_SESSION`` (4,000); the
#: measured real corpus produces ~1,000. A truncated engine reading says so in
#: ``bounds.candidates_truncated_by_engine``.
MAX_CANDIDATES = 4_000
#: Witnesses kept per value. The engine keeps a window of 5 supporting statements
#: (``MAX_STATEMENTS_PER_CANDIDATE``) plus every disagreement reading; 256 clears the
#: largest disagreement measured on the fixtures by two orders of magnitude, and a
#: window past it sets ``evidence_truncated`` with ``evidence_total`` — never silent.
MAX_EVIDENCE_PER_CANDIDATE = 256
#: Longest string kept verbatim. The engine's longest stored prose is the readings
#: note (``READINGS_NOTE_MAX_CHARS`` = 12,000); a longer string (a pathological
#: one-line note) is clamped with a visible marker and counted in
#: ``bounds.strings_truncated``.
MAX_STRING_CHARS = 20_000
#: The bounds on the two append-only logs (1.8.0; 20,000 before). The schema's ``maxItems`` is the
#: same number (a test pins it); a write that would pass it is refused up front, with the reason
#: (``mutations.log_full_message``), before anything is appended.
MAX_SCIENTIST_DECISIONS = 200_000
MAX_AI_INTERPRETATIONS = 200_000
#: Vocabulary requests (1.10.0): one per refused answer (a ``decide`` call, a sheet's cell). Append-only;
#: a repeat of the same answer by the same person from the same place records nothing.
MAX_VOCABULARY_REQUESTS = 20_000
#: bundle.json ceiling. The 9-run fixture is ~1 MB; the real 1,192-file corpus is
#: estimated at well under 16 MB. 64 MiB is a laptop-safe JSON load.
MAX_BUNDLE_BYTES = 64 * 1024 * 1024
#: Distinct literal values listed on a candidate; past it ``observed_literals_truncated``.
MAX_OBSERVED_LITERALS = 8
#: Generic-reader statements kept per run (as source-recorded extended context); the
#: rest are counted in ``runs[].reader.statements_total``, never dropped silently.
MAX_GENERIC_STATEMENTS_PER_RUN = 200

_TRUNCATION_MARKER = " …[truncated by bundle bounds: {n} characters in the original]"

# --- processed outputs (1.2.0) ---------------------------------------------------
#
# A PROCESSED OUTPUT IS A REFERENCE RESULT, NEVER AN ACQUISITION. The XDI reader reads the
# scientists' own Athena/Demeter outputs (``.nor``, ``.xmu``, ``.peak`` ...). Each one is
# the scientist's processing of scans that are already in the bundle as runs, so making it
# a run as well made the grouping step propose record groups (future ISAAC records) out of
# processed files, double-counting measurements. They are kept in ``processed_outputs[]``
# instead: evidence, and the thing ISAAC's own processing is checked against.
#
# THE RULE (``isaac.processed_output.origin.v0``, :func:`classify_processing_origin`) is the
# file's OWN statement, not its extension and not the format. Line 1 decides: an exact
# application token in :data:`PROCESSING_APPLICATIONS` makes it a processed output; only
# OTHER applications named keeps it a run whatever its fields say (a disagreement is
# recorded); no application named falls back to a non-empty ``Demeter.output_filetype`` or
# ``Athena.*`` fields. XDI is also a raw-data format at some beamlines.

PROCESSED_OUTPUT_KIND = "processed_output_of_the_scientist"
PROCESSED_ORIGIN_RULE_ID = "isaac.processed_output.origin.v0"
#: Casefolded application names, as written on an XDI file's first line. Measured on the
#: real corpus (28 Oct 2026): every XDI file names one of these two.
PROCESSING_APPLICATIONS = frozenset({"athena", "demeter"})
#: Header statements of a processed output recorded as what the file states about itself.
_PROCESSED_STATED_KEYS = {
    "Element.symbol": "element_symbol",
    "Element.edge": "element_edge",
    "Demeter.output_filetype": "demeter_output_filetype",
}

# THE LINK RULE (``isaac.processed_output.link_by_run_stem.v0``, :func:`propose_processed_links`)
# — PROPOSES, never merges. A processed output's name stem (its file name minus the processed
# extension, as the reader groups it) against run ``stem``s, case-sensitively, nothing else
# normalised:
#   1. ``exact``                 — a run has exactly this name (ANY such run, even zero-scan,
#      also blocks rule 2); only a run candidate with at least one scan is linked;
#   2. ``scan_selection_suffix`` — stem == run stem + "_" + N or N-M, and every number is a
#      scan the run HAS (its stated scan indices, else 1..scan_count). Another number may be
#      another sample or condition, so it links nothing.
# Exactly ONE fitting run -> one proposed link (its record group derived from live
# ``record_groups[]`` membership). Several -> no link, noted as ambiguous. None -> unlinked,
# the honest outcome when the scientist renamed the file. The validator re-runs it.
LINK_RULE_ID = "isaac.processed_output.link_by_run_stem.v0"
_SCAN_SELECTION_SUFFIX = re.compile(r"^(?P<base>.+)_(?P<sel>\d+(?:-\d+)?)$")

# THE SECOND ORIGIN RULE (1.11.0, ``isaac.processed_output.origin.engine_classification.v0``): the ENGINE's own
# content classification, never a folder or a file name. ``bl15.classify`` calls a file ``processed_spectrum`` when it
# carries no header and every opening line is two numbers — the scientists' quick merges at the beamline (measured on a
# real BL15-2 beamtime: 32 such files in a ``MERGE/`` folder, each made a run of its own by the two-column reader, so
# 32 measurements nobody performed got record groups and questions). A file a GENERIC reader read whose engine class
# is ``processed_spectrum`` is a processed output (basis ``engine_classification``), never a run. The folder it sits
# in is context only: the same file anywhere else is classified, and kept, the same way. ``.mca`` files are the
# engine's ``detector_product`` and are not touched by this rule.
#
# ONLY BESIDE SPEC ACQUISITIONS (review H1): the rule applies only when the bundle also holds an engine SPEC
# acquisition run (:func:`quick_merges_apply`), the setting the quick merges were measured in. A root of headerless
# two-column files alone (another facility's energy/mu exports) keeps them as runs, each with a note
# (:data:`ENGINE_PROCESSED_NOTE_KIND`) saying the engine reads it as a processed spectrum and a scientist says which it
# is. The validator re-derives the condition from the stored runs.
ENGINE_ORIGIN_RULE_ID = "isaac.processed_output.origin.engine_classification.v0"
ENGINE_PROCESSED_SOURCE_TYPE = "processed_spectrum"
SPEC_ACQUISITION_SOURCE_TYPE = "spec_acquisition"
ENGINE_PROCESSED_NOTE_KIND = "engine_reads_processed_spectrum"

# THE THIRD ORIGIN RULE (1.13.0, ``isaac.processed_output.origin.average_title.v0``): the file's OWN CONTENT says it is
# an average. Measured on a real BL15-2 beamtime: beside the 32 headerless quick merges, its ``MERGE/`` folder held two
# PyMca ``.mca`` averages whose scan title reads ``#S 1 Average of 11 from Norm. …``. The engine calls an ``.mca`` a
# detector product, so the engine rule above leaves it alone, and the generic MCA reader made each a run: a record group
# and questions for a measurement nobody performed, and processing said ``bl15_2_energy_column_missing``. Beside SPEC
# acquisitions (:func:`quick_merges_apply`, as for the engine rule), a file a generic reader read whose scan title is
# that average title (:func:`is_average_title`: ``<n> Average of <N> from <name>``) is a processed output, linked by
# legacy number; the validator re-derives it from the title statement the output keeps. A FOLDER NAME IS NEVER
# EVIDENCE (review of PR #335, the lesson of #333): any other file in a folder named ``MERGE`` stays a run, with a note
# (:data:`MERGE_FOLDER_NOTE_KIND`) asking whether it is the scientists' quick merge; the scientist rejects its group
# (a quick merge, never a record) or confirms it (a measurement).
AVERAGE_TITLE_ORIGIN_RULE_ID = "isaac.processed_output.origin.average_title.v0"
MERGE_FOLDER_NAME = "merge"
MERGE_FOLDER_NOTE_KIND = "in_merge_folder"
#: PyMca's own scan title for an average of N spectra (the mca reader keeps ``#S`` as statement ``scan_title``)
_AVERAGE_TITLE = re.compile(r"^(?:S\s+)?\d+\s+Average of \d+ from\s+\S", re.IGNORECASE)

# ITS LINK RULE (``isaac.processed_output.link_by_legacy_number.v0``, :func:`_link_by_legacy_number`) — applied to
# engine-classified outputs ONLY (an XDI output keeps :data:`LINK_RULE_ID`). The whole-number tokens a name STARTS with
# are read: the LAST is the electrode number and must equal the run's second token (both absent counts as equal: a
# run ``01_IrO2_…`` and an output ``01_IrO2_…_0p2wtpc`` name none); the others are legacy numbers, matched against
# each run's own ``legacy_number``. One legacy number and exactly ONE fitting run with scans -> a proposed link.
# Several legacy numbers (``43_44_04_…``) -> ``spans_several_runs`` with every fitting run, no link. Several fitting
# runs (a legacy number two runs share) -> ``ambiguous``. One fitting run without scans -> ``run_has_no_scans``. No
# leading number -> unlinked. The rest of the two names (``f10`` / ``filter10_again``) is said in the link's
# ``assumption`` and never decides anything. The validator re-runs it.
LEGACY_LINK_RULE_ID = "isaac.processed_output.link_by_legacy_number.v0"
_WHOLE_NUMBER = re.compile(r"^[0-9]+$")

# --- value states --------------------------------------------------------------

STATE_SOURCE_RECORDED = "source_recorded"
STATE_CANDIDATE_EXTRACTED = "candidate_extracted"
STATE_NEEDS_REVIEW = "needs_review"
STATE_CONFLICTING = "conflicting"
STATE_SCIENTIST_CONFIRMED = "scientist_confirmed"
STATE_REJECTED = "rejected"
STATE_UNMAPPED = "unmapped"
STATE_MISSING = "missing"
#: 1.18.0 (DEC-96, the owner's decision of 2026-11-25): a value a registered fill rule (:data:`FILL_RULES`)
#: supports and no scientist decided. Eligible (:func:`eligibility_for_official_record`), composed as ``inferred``
#: with a derivation entry naming the rule (``records.compose_group``), not asked (``questions.consolidate``), and
#: reviewed by the scientist at the end. NEVER a parser ``extracted_state`` (:data:`PARSER_STATES`): only
#: :func:`derive_value_state` gives it, and the validator re-derives it.
STATE_FILLED = "filled"
#: 1.22.0 (DEC-100, the owner's direction of 2026-11-28: inferred values "should be inputted and pretty much ready to
#: send, but obviously editable and discernible to the user"): a value the skill GUESSED from the evidence — an
#: inferred Claude reading whose quote was checked (:data:`FILL_READING_INFERRED_RULE_ID`) — and no scientist decided.
#: It behaves as :data:`STATE_FILLED` does (eligible, composed as ``inferred``, not asked, reviewable) but is never
#: green (:func:`value_colour`): the review lists it apart and the final check before an upload names it. Only
#: :func:`derive_value_state` gives it, and the validator re-derives it; any decision (a defer included) beats it.
STATE_GUESSED = "guessed"
#: The states of a value a registered rule supplies and no scientist decided (a fill or a guess).
FILL_STATES = frozenset({STATE_FILLED, STATE_GUESSED})

VALUE_STATES = frozenset(
    {
        STATE_SOURCE_RECORDED,
        STATE_CANDIDATE_EXTRACTED,
        STATE_NEEDS_REVIEW,
        STATE_CONFLICTING,
        STATE_FILLED,
        STATE_GUESSED,
        STATE_SCIENTIST_CONFIRMED,
        STATE_REJECTED,
        STATE_UNMAPPED,
        STATE_MISSING,
    }
)
#: What parser output ALONE can yield for a value. ``scientist_confirmed`` and
#: ``rejected`` are absent by construction.
PARSER_STATES = frozenset(
    {
        STATE_CANDIDATE_EXTRACTED,
        STATE_NEEDS_REVIEW,
        STATE_CONFLICTING,
        STATE_UNMAPPED,
        STATE_MISSING,
    }
)
#: The states an AI interpretation may lift to ``needs_review``. A conflict is NOT
#: in it: an interpretation cannot settle a disagreement between sources, so it stays
#: ``conflicting`` until a scientist chooses.
_AI_LIFTABLE = frozenset({STATE_MISSING, STATE_UNMAPPED, STATE_CANDIDATE_EXTRACTED})

#: The parser states a fill rule may fill (never ``conflicting``, ``unmapped`` or ``source_recorded``): a value the
#: readers extracted, a build-time suggestion the readers HOLD for review only because it is a suggestion (the
#: technique rule, :func:`fill_rule_for`), and a missing value a rule supplies (``system.domain``).
_FILLABLE = frozenset({STATE_CANDIDATE_EXTRACTED, STATE_NEEDS_REVIEW, STATE_MISSING})

# --- fill rules (1.18.0, DEC-96) ---------------------------------------------------------------------------------
#
# THE OWNER'S DECISION (2026-11-25, docs/fill-first-design-2026-11-25.md): do not ask what the evidence already
# answers. A value a REGISTERED rule supports, and that no scientist decided, is filled; the scientist reviews the
# final records at the end and changes anything. CLAUDE.md §5 ("a field may be inferred only by a documented/stored
# rule") holds by construction: every fill names its rule here, carries its evidence into the draft, and is
# re-derived by the validator. A scientist decision (any, a defer included) always wins over a fill.

#: A value a deterministic reader read from the files, with no disagreement (see :data:`FILL_PARSER_EXACT_RULE`).
FILL_PARSER_EXACT_RULE_ID = "isaac.fill.parser_exact.v1"
FILL_PARSER_EXACT_RULE = (
    f"{FILL_PARSER_EXACT_RULE_ID}: a value a deterministic reader of this build, or this build's own instrument-"
    "configuration rule, read from the files with no disagreement, no contradicting witness and no other open or "
    "differing reading of the same field for the same run is filled (a reader's own term mapping, such as the logbook "
    "lexicon, is a reading); never an inferred value, a convention another beamtime resolved, a file-name number read by its position before the naming is settled, the potential "
    "scale, the control mode, a local clock time, a beamtime fact on a run-level field, or a value an AI reading "
    "disagrees with."
)
#: ``system.domain`` = ``experimental`` from the acquisition files (see :data:`FILL_DOMAIN_RULE`).
FILL_DOMAIN_RULE_ID = "isaac.fill.domain_from_acquisition.v1"
FILL_DOMAIN_RULE = (
    f"{FILL_DOMAIN_RULE_ID}: system.domain is experimental when every run of the import (a reference or alignment "
    "scan included) was read by a beamline acquisition reader (SPEC, SSRL XDC, XDI, MCA, XES table) and no file is a "
    "calculation output; otherwise nothing is filled."
)
#: A value a REVIEWED stored convention of the engine derived (see :data:`FILL_STORED_CONVENTION_RULE`).
FILL_STORED_CONVENTION_RULE_ID = "isaac.fill.stored_convention.v1"
#: The stored conventions :data:`FILL_STORED_CONVENTION_RULE_ID` fills, each reviewed by the domain owner. ONE today:
#: DEC-70, a measurement whose own file name says it was dry or had no electrolyte (``NoElectrolyte`` is read as the
#: medium ``none`` by the file-name reader's own ``bl15.filenames.electrolyte_negation.v1``: no second environment
#: rule) is ``ex_situ``; confirmed by the domain owner on 2026-10-12 and by the scientist on a real beamtime. NOT the
#: DEC-71 logbook lexicon (``bl15.notes.*_statement.v1``): its readings are excluded until a reading rule (slice 2)
#: checks the sentence it rests on.
STORED_CONVENTION_RULES = frozenset({"bl15.environment.dry_sample_is_ex_situ.v1"})
FILL_STORED_CONVENTION_RULE = (
    f"{FILL_STORED_CONVENTION_RULE_ID}: a value one of the engine's reviewed stored conventions derived from what a "
    "file states (today only bl15.environment.dry_sample_is_ex_situ.v1, DEC-70: a measurement whose own file name says "
    "dry or NoElectrolyte is ex_situ) is filled under every exclusion of isaac.fill.parser_exact.v1, naming the "
    "convention."
)
#: 1.19.0 (slice 2 of DEC-96, DEC-97): a value a CHECKED Claude reading states (see :data:`FILL_READING_STATED_RULE`).
FILL_READING_STATED_RULE_ID = "isaac.fill.reading_stated.v1"
FILL_READING_STATED_RULE = (
    f"{FILL_READING_STATED_RULE_ID}: a value a Claude reading pass gives a field with strength stated, whose quote the "
    "loader found in the file it cites, whose stored quote check names the bytes the import read (the bundle's own "
    "source hash) and the reading as it was checked, and whose quote itself states the value (the number or a declared "
    "unit conversion of it, the list member or a registered synonym, every significant word of free text), is filled "
    "where its field takes it and no other reading, file value or open reading of that field for that run (or the "
    "beamtime) disagrees, under every exclusion of isaac.fill.parser_exact.v1; never an inferred or unchecked reading, a "
    "sample's own label as its material, a beamtime-scoped reading on a run-level or sample field (or with any "
    "target dissenting), a reading bound to runs by their names before the naming is settled, a time, the potential "
    "scale or the control mode."
)
#: 1.22.0 (DEC-100, superseding DEC-97's refusal): a value an INFERRED Claude reading gives fills as a GUESS
#: (:data:`STATE_GUESSED`, yellow), never as a green fill (see :data:`FILL_READING_INFERRED_RULE`).
FILL_READING_INFERRED_RULE_ID = "isaac.fill.reading_inferred.v1"
FILL_READING_INFERRED_RULE = (
    f"{FILL_READING_INFERRED_RULE_ID}: a value a Claude reading pass gives a field with strength inferred, whose quote "
    "the loader found in the file it cites, whose stored quote check names the bytes the import read and the reading as "
    "it was checked, and whose scope reaches this target as for isaac.fill.reading_stated.v1, is filled as a GUESS (value "
    "state guessed: yellow, listed apart in the end review and named in the final check before an upload) where its "
    "field takes it, a listed field's value is on its list, no stated reading fills it, and no other reading of this "
    "target, file value or open reading of that field for that run (or the beamtime) disagrees, under every exclusion of "
    "isaac.fill.parser_exact.v1; never a sample's own label or code as its material, the environment (the environment "
    "convention question settles that), a time, the potential scale or the control mode."
)
#: The fill rules that rest on an AI reading (each needs the reading's stored quote check, :func:`reading_quote_problem`).
#: DEC-97 kept an INFERRED reading out (a replay on a real beamtime filled 62 wrong values from inferences: sample labels
#: taken as material names, and "in situ" from indirect lines); 1.22.0 (DEC-100) fills it as a GUESS, yellow, with those
#: classes refused by rule (:func:`reading_inferred_fill_for`).
READING_FILL_RULES = frozenset({FILL_READING_STATED_RULE_ID, FILL_READING_INFERRED_RULE_ID})
#: 1.30.0: the electrolyte AS A WHOLE, the object the schema splits into two required members. A Claude reading of it is
#: kept on each member unsplit (``finding_field_path``, ``suggestions.FIELD_EXPANSIONS``); since 1.30.0 a value that is
#: one plain statement is split by :data:`FILL_ELECTROLYTE_SPLIT_RULE` and each part fills its member.
ELECTROLYTE_PATH = "context.electrochemistry.electrolyte"
ELECTROLYTE_MEMBERS = ("context.electrochemistry.electrolyte.name",
                       "context.electrochemistry.electrolyte.concentration_M")
#: 1.30.0: the rule that SPLITS such a reading. It is no fill rule of its own: the part fills under the reading's own
#: rule (a stated reading green, isaac.fill.reading_stated.v1; an inferred one yellow, as a guess,
#: isaac.fill.reading_inferred.v1), and the fill block names the split in :data:`SPLIT_KEY`.
FILL_ELECTROLYTE_SPLIT_RULE_ID = "isaac.fill.electrolyte_split.v1"
FILL_ELECTROLYTE_SPLIT_RULE = (
    f"{FILL_ELECTROLYTE_SPLIT_RULE_ID}: a Claude reading of the electrolyte as a whole whose value is, as a whole, one "
    "plain statement (a positive plain decimal, a molar unit M, mM, mol/L, mol L-1 or mol·L⁻¹, and one electrolyte "
    "formula of real element symbols, in either order) is split into the name (the formula as written) and the "
    "concentration in mol/L (mM divided by 1000), and each part fills its member under the reading's own rule only when "
    "it is word for word in the checked quote and no reading, file value or answer of either member for that run (or "
    "the beamtime) says otherwise; never two solutes, a pH, a range, a value with no unit, a word that is not a formula "
    "or anything written around the statement, which stay asked for the scientist to split."
)
#: 1.30.0: the fill block's key naming the split a reading fill rests on ``{rule_id, field_path, value, member}``.
SPLIT_KEY = "split"
#: 1.30.0 (the owner's standing rule, resolve by common sense, yellow, the disagreement shown; DEC-106 / DEC-107: a
#: run's own section is cited before a beamtime-wide line): a split electrolyte reading of the run's OWN logbook section
#: weighed over a beamtime-wide line that names another electrolyte (see :data:`FILL_ELECTROLYTE_SECTION_RULE`).
FILL_ELECTROLYTE_SECTION_RULE_ID = "isaac.fill.electrolyte_by_section.v1"
FILL_ELECTROLYTE_SECTION_RULE = (
    f"{FILL_ELECTROLYTE_SECTION_RULE_ID}: a stated, runs-scoped split reading of the electrolyte as a whole "
    f"({FILL_ELECTROLYTE_SPLIT_RULE_ID}) whose checked quote is in the run's OWN section of a logbook (after a Sample "
    "heading, never a line before the first one) fills both members, YELLOW, a deduction, when the only things against "
    "it are beamtime-wide (a beamtime-scoped reading, a reading of a line before any section, or a beamtime candidate "
    "the engine reads no value from) and every other gate of isaac.fill.reading_stated.v1 holds with them set aside; "
    "the section is cited before the general line, both are quoted and the disagreement is said; never where anything "
    "of the run itself, an answer or a disagreement of the sources stands against it, and never past the acid / base "
    "check of the run's own file name."
)
#: 1.30.0: the fill block's key naming what :data:`FILL_ELECTROLYTE_SECTION_RULE_ID` weighed ``{section, against}``.
WEIGHED_KEY = "weighed"
#: 1.30.0: two readings of a run's electrolyte disagree and the run's own file names' acid / base word agrees with
#: exactly one of them (see :data:`FILL_ELECTROLYTE_FILE_WORD_RULE`).
FILL_ELECTROLYTE_FILE_WORD_RULE_ID = "isaac.fill.electrolyte_by_file_word.v1"
FILL_ELECTROLYTE_FILE_WORD_RULE = (
    f"{FILL_ELECTROLYTE_FILE_WORD_RULE_ID}: where the split electrolyte readings of a run (stated or inferred, each "
    "checked) disagree and the run's own file names say one kind of medium (acid, or base / alkaline), the one reading "
    "whose electrolyte is clearly that kind (on the acid / base lists) fills both members, YELLOW, a deduction, when "
    "every other reading or beamtime candidate the run has about it is clearly the other kind, the agreeing reading "
    "states both parts word for word in its own quote and every other gate of its own rule holds with the "
    "contradicted ones set aside; the file word, both quotes and the choice are said; never where a third electrolyte, "
    "an answer or a disagreement of the sources stands against it."
)
#: 1.30.0: the two rules that weigh the evidence of a split electrolyte reading (both yellow, both a deduction)
ELECTROLYTE_WEIGHT_RULES = frozenset({FILL_ELECTROLYTE_SECTION_RULE_ID, FILL_ELECTROLYTE_FILE_WORD_RULE_ID})
#: 1.30.0: why a reading of the electrolyte as a whole that is not one plain statement never fills (unchanged since 1.19.0)
UNSPLIT_REFUSAL = "offered unsplit on several fields (the scientist splits it)"
#: 1.30.0: THE ACID / BASE SAFETY CHECK of a split, in ONE place and kept small. The words a run's own FILE NAME uses for
#: its medium (the file-name reader's ``electrolyte_or_medium`` token, compared without case) ...
FILE_NAME_ACID_WORDS = frozenset({"acid", "acidic"})
FILE_NAME_BASE_WORDS = frozenset({"base", "basic", "alkaline", "alk"})
#: ... and the electrolyte formulas that are CLEARLY an acid or a base (as the split writes the name). A name on neither
#: list gets no check (a bicarbonate, a buffer salt, a neutral salt such as KCl or Na2SO4).
CLEAR_ACID_ELECTROLYTES = frozenset({"H2SO4", "HClO4", "HCl", "HNO3", "H3PO4", "HBr"})
CLEAR_BASE_ELECTROLYTES = frozenset({"KOH", "NaOH", "LiOH", "CsOH", "RbOH", "NH4OH", "Ca(OH)2", "Sr(OH)2", "Ba(OH)2",
                                     "Li2CO3", "Na2CO3", "K2CO3", "Cs2CO3"})
#: 1.22.0 (fix round, the real-beamtime replay R2): a run's set-point from ONE potential token of its own file name, read by
#: the file-name reader, which leaves it for review (see :data:`FILL_SETPOINT_NAME_RULE`). A deduction: yellow.
FILL_SETPOINT_NAME_RULE_ID = "isaac.fill.setpoint_from_file_name.v1"
FILL_SETPOINT_NAME_RULE = (
    f"{FILL_SETPOINT_NAME_RULE_ID}: a run's potential set-point is the one potential token its own file name writes "
    "(<digits>mV, <digits>p<digits>V or <digits>V, a leading lower-case m or a minus sign for a negative potential), "
    "read by the file-name reader from that one token only (the same token written twice is one token, read once), "
    "when the value read is exactly what the token states, no differing potential token, reading, answer or "
    "disagreement of the sources stands against it and under every exclusion "
    "of isaac.fill.parser_exact.v1; it is a deduction (yellow), never a cycling-history token, a token whose sign the "
    "reader could not tell, a range or a pulse, and the potential still goes into a record only beside its scale."
)
#: 1.22.0 (fix round, R1a): the control mode a run's own set-point implies (see :data:`FILL_CONTROL_MODE_RULE`).
FILL_CONTROL_MODE_RULE_ID = "isaac.fill.control_mode_from_setpoint.v1"
FILL_CONTROL_MODE_RULE = (
    f"{FILL_CONTROL_MODE_RULE_ID}: a run held at a potential set-point its own files give (a file value or a reading the "
    "record can carry, filled, guessed or confirmed) and with no current set-point is potentiostatic, and a run whose name carries an "
    "open-circuit token (OCV or OCP) with no potential after it is open_circuit; a deduction (yellow), never where a "
    "reading, an answer, a file value or a disagreement of the sources says another mode, and never both."
)
# --- answers carry over (1.24.0, slice 5c, DEC-102) ------------------------------------------------------------------
#
# THE OWNER'S DIRECTION (2026-11-28): "a pretty good managed library memory system where... if a scientist does answer,
# then... you're able to build and use that memory for future... within that experiment and other files... if he
# answers to one question... if that answer applies to other questions, then it should all be autofilled too". A carried
# value is YELLOW (the scientist's call, never green), any decision on the target beats it, and it never goes over a
# conflict, a different reading of the target, or this beamtime's own evidence. The derivation is in ``carry_over.py``.

#: Within a beamtime: a sample-level value of one run reaches the runs of the same sample that have none of their own.
FILL_SAME_SAMPLE_RULE_ID = "isaac.fill.same_sample.v1"
FILL_SAME_SAMPLE_RULE = (
    f"{FILL_SAME_SAMPLE_RULE_ID}: a sample-level value (the material's name, formula or provenance, the sample form) that "
    "a run of a sample holds as a scientist's answer, a fill or a guess is filled, yellow, for every other run of the "
    "same sample (the same stated sample name and loading in the grouping, the electrode number aside) that has no value "
    "of its own (nothing read for it, or only the sample's own label), when every such value of that sample agrees; "
    "never over a decision, a conflict, another reading of the field, or another rule's fill, and never chained from "
    "a carried value."
)
#: Within a beamtime: a scientist's answer for one sample offered as a GUESS to its sibling samples.
FILL_SIBLING_ANSWER_RULE_ID = "isaac.fill.sibling_answer.v1"
FILL_SIBLING_ANSWER_RULE = (
    f"{FILL_SIBLING_ANSWER_RULE_ID}: the scientist's answer to a sample-level field for one sample is offered as a GUESS "
    "(yellow) to every other sample of the beamtime with no value of its own for that field whose evidence for it is the "
    "same: the same describing line of the files, or a label of the same family (labels that differ only by a trailing "
    "number) with no evidence of its own pointing elsewhere; the answer's own sample label is replaced by the sibling's "
    "where the answer writes it; never green, never where two siblings' answers would give it different values, never "
    "over a decision, a conflict, a reading of the field or another rule's fill."
)
#: Across beamtimes: an earlier answer the answer memory holds (on by default since its 1.1.0, DEC-108), matched by its scope.
FILL_EARLIER_ANSWER_RULE_ID = "isaac.fill.earlier_answer.v1"
FILL_EARLIER_ANSWER_RULE = (
    f"{FILL_EARLIER_ANSWER_RULE_ID}: while the answer memory on this computer is on (the default; the scientist can "
    "turn it off), an answer they confirmed on an "
    "earlier beamtime whose scope matches this beamtime (the facility and beamline, the same sample, the folder's PI or "
    "the confirmed group or organization) is filled, yellow, naming that beamtime and date, where nothing else fills the "
    "value; never where earlier answers disagree, where this beamtime's own files read the field otherwise (that is "
    "asked), over a decision, a conflict or a rule that reads the files, and never a processing-method answer."
)
#: The rules whose value is carried over from an answer (or a value) given elsewhere; each fill block names its source.
CARRY_RULES = frozenset({FILL_SAME_SAMPLE_RULE_ID, FILL_SIBLING_ANSWER_RULE_ID, FILL_EARLIER_ANSWER_RULE_ID})
#: The key of a carried fill's source in its ``fill`` block.
CARRIED_FROM_KEY = "carried_from"
#: 1.24.0: the optional top-level section holding the earlier answers (the answer memory's matching entries) this
#: bundle's derivation reads, written by every write while the memory is on and removed while it is off.
EARLIER_ANSWERS_KEY = "earlier_answers"

# --- anchored knowledge (1.28.0, slice 5i, DEC-107) ------------------------------------------------------------------
#
# THE OWNER'S DIRECTION (2026-11-29): "the skill should be a mix between deterministic and also AI, so find a medium that
# combines them that gets the best results." A folder named <FACILITY>_<BEAMLINE>_<date>_<Surname>_<topic> fills
# "<Surname> group" from the folder; the scientist's answer is "<Firstname> <Surname> group", a first name no file holds
# and common knowledge for that facility's staff. Claude may say what it KNOWS, only for a few fields where knowledge is
# safe, always ANCHORED on a token the files hold, and it fills yellow, never over anything the files or the scientist say.

#: 1.28.0: the reading strength of Claude's general knowledge (never a reading of a file: it rests on an anchor token).
KNOWLEDGE = "knowledge"
#: 1.28.0: the fields knowledge may fill, and why each is safe. NEVER a measured or scientific value (a potential, an
#: energy, a concentration, a pH, QC, a timestamp, a composition, the environment, a scan decision).
KNOWLEDGE_FIELDS: Mapping[str, str] = {
    "attribution.produced_by.group": "the producing group, the PI written in full ('<Firstname> <Surname> group')",
    "attribution.produced_by.organization": "the producing organization's full name",
    "system.facility.facility_name": "the facility's full name",
    "system.facility.organization": "the organization that runs the facility",
    "sample.material.name": "the standard long name of a chemical formula a file states ('TiO2': 'titanium dioxide')",
}
#: 1.28.0: the field knowledge names only as the long name of a formula the files themselves state
KNOWLEDGE_FORMULA_FIELD = "sample.material.name"
#: 1.28.0: the anchor checker (``reading_check.check_anchor``, run by ``annotate --from-readings``)
ANCHOR_CHECKER_ID = "isaac.anchor_check.v1"
#: 1.28.0: where an anchor may be: a token of the imported folder's name, or a word of a file at a locator
ANCHOR_WHERE = ("folder_name", "file")
#: 1.28.0: the longest anchor token
MAX_ANCHOR_TOKEN = 120
FILL_KNOWLEDGE_RULE_ID = "isaac.fill.anchored_knowledge.v1"
FILL_KNOWLEDGE_RULE = (
    f"{FILL_KNOWLEDGE_RULE_ID}: a value Claude gives from its general knowledge (reading strength knowledge) fills a "
    "missing value (or a field the files read no value of), YELLOW, as a guess, only for the producing group, the organization, the facility's full name, the "
    "facility's organization or the standard long name of a formula the files state, and only when it is anchored on the "
    "exact token it rests on (a token of the imported folder's name, or a word of a file at a locator) and the check "
    "found that token there; never over a stated reading, a parser value, another rule's fill, a carried answer or any "
    "decision (a group that EXTENDS the folder's '<Surname> group', the same surname, replaces that yellow fill; one "
    "naming another person blocks it, asked), never where a file or a reading states another value, never where two "
    "knowledge readings disagree (asked), never a measured or scientific value."
)

#: 1.22.0: the rules whose fill is a GUESS (:data:`STATE_GUESSED`), not a fill (:data:`STATE_FILLED`). 1.24.0: the
#: sibling-answer offer (DEC-102: "offered as a yellow guess").
GUESS_RULES = frozenset({FILL_READING_INFERRED_RULE_ID, FILL_SIBLING_ANSWER_RULE_ID, FILL_KNOWLEDGE_RULE_ID})
#: 1.22.0: the fields an inferred reading never guesses: the environment (DEC-98's convention question settles it; the
#: slice 2 replay guessed "in situ" from lines that state no environment), plus every field no reading fills
#: (:func:`reading_never_fills`).
GUESS_NEVER_FILLS = frozenset({"context.environment"})
#: 1.19.0: the quote checker whose stored result a reading fill may rest on (``reading_check``, run by ``annotate
#: --from-readings``; its result is kept on each reading as ``quote_check``). A block naming another checker never fills.
QUOTE_CHECKER_ID = "isaac.reading_check.v1"
#: The most readings a ``fill`` block lists as its witnesses (by interpretation id, sorted).
MAX_FILL_READINGS = 50
#: 1.20.0 (slice 3 of DEC-96, DEC-98): ``context.environment`` for a sample measurement held at a potential its own
#: files give, with the convention the scientist gave ONCE for the beamtime (:data:`ENVIRONMENT_CONVENTION_DECISION`;
#: see :data:`FILL_ENVIRONMENT_RULE`). WHY A QUESTION AND NOT A FIXED VALUE: the beamline scientist answered operando for
#: every potential-held run of one real beamtime, set-points below the reaction onset included, while another real
#: beamtime's own metadata sheet calls the same class of runs in situ. Which word a beamtime uses is the scientist's
#: convention, asked once; the rule then saves asking it per run. The potential scale plays no part in it.
FILL_ENVIRONMENT_RULE_ID = "isaac.fill.environment_from_held_potential.v1"
FILL_ENVIRONMENT_RULE = (
    f"{FILL_ENVIRONMENT_RULE_ID}: a sample measurement whose own files give one potential set-point (a deterministic "
    "file-name or header reading with a value, its sources agreeing, no conflict and no contradicting witness) and that "
    "another reading shows to be electrochemical (a stated electrolyte, pH, cell type, reaction or control mode of the "
    "run or the beamtime, a scientist's answer to one, a checked stated reading of one, or a quote-checked reading of "
    "any strength whose quote names chronoamperometry, chronopotentiometry or a potentiostat) takes the environment the "
    "scientist gave once for the "
    "beamtime's potential-held measurements (operando or in situ, DEC-98), none when they said it differs by "
    "measurement; never a reference, standard or alignment run, a run no record is built from, a run whose name holds "
    "an environment word or says open "
    "circuit, dry, as-is or no electrolyte, one that anything says had no electrolyte, one with a file value, answer or "
    "stated reading of its environment that differs, or one whose set-point is disputed, and the potential scale plays "
    "no part in it."
)
#: 1.20.0: ``system.facility.facility_name`` / ``.beamline`` where the folder name and the SPEC fingerprint agree
#: (DEC-96 superseded DEC-88's "facility hints stay hints"; DEC-88's set-point gate is kept).
FILL_FACILITY_RULE_ID = "isaac.fill.facility_from_folder.v1"
FILL_FACILITY_RULE = (
    f"{FILL_FACILITY_RULE_ID}: the facility and the beamline the imported folder's name writes (the facility word right "
    "before its BL token) are filled for every run when the SPEC headers' own fingerprint names that same facility and "
    "beamline, as the fingerprint spells them; never when the two disagree, only one of them is there, the fingerprint "
    "matches several beamlines or facilities, the folder states no branch the fingerprint states, or a reading or "
    "answer names another facility or beamline."
)
#: 1.20.0: ``attribution.produced_by.organization`` = the facility :data:`FILL_FACILITY_RULE_ID` identified.
FILL_ORGANIZATION_RULE_ID = "isaac.fill.organization_from_facility.v1"
FILL_ORGANIZATION_RULE = (
    f"{FILL_ORGANIZATION_RULE_ID}: the organization that produced the data is the facility the folder name and the SPEC "
    "fingerprint agree on (the beamline scientist's answer of 2026-11-25: the producing organisation is the facility "
    "named in the beamtime folder), filled once for the beamtime; never when no facility is identified so, the facility "
    "is disputed, or a reading or answer names another organization."
)
#: 1.20.0: ``attribution.produced_by.group`` from the PI a ``<FACILITY>_<BEAMLINE>_<YYYY-MM>_<Surname>_<project>``
#: folder names (the owner's direction: asking "is this the X group?" of a folder that names X wastes the scientist's
#: time). Supersedes, in docs, the skill's "never name the group from the folder name".
FILL_GROUP_RULE_ID = "isaac.fill.group_from_folder_pi.v1"
FILL_GROUP_RULE = (
    f"{FILL_GROUP_RULE_ID}: a beamtime folder named <FACILITY>_<BEAMLINE>_<YYYY-MM>_<Surname>_<project> names its PI, so "
    "the producing group is '<full name> group' when exactly one full name ending in that surname is in the files (a "
    "header line, the readme, a contributor or a checked stated reading), else '<Surname> group' as the folder writes "
    "it; only in a bundle whose import kept the readme's header lines, and never when the token is no surname, the "
    "readme's header or a SPEC data path names another surname in that place, or a reading or answer names another "
    "group."
)
#: The four rules of slice 3 (1.20.0).
FOLDER_FILL_RULES = frozenset({FILL_ENVIRONMENT_RULE_ID, FILL_FACILITY_RULE_ID, FILL_ORGANIZATION_RULE_ID,
                               FILL_GROUP_RULE_ID})
# --- common sense, as yellow (1.27.0, slice 5h, DEC-106; the derivation is in ``common_sense.py``) --------------------
#
# THE OWNER'S DIRECTION (2026-11-29): "Resolve as much of the questions as you can by yourself. Use common sense." Each
# rule is YELLOW, names its reason and evidence, is listed in the end review and the final check, and any answer beats
# it; where the evidence is absent or evenly split, the question is still asked.

#: 1.27.0: ``context.environment`` = ``operando`` for a run held at a potential in electrolyte, before any convention.
FILL_OPERANDO_RULE_ID = "isaac.fill.operando_from_held_potential.v1"
FILL_OPERANDO_RULE = (
    f"{FILL_OPERANDO_RULE_ID}: a sample measurement that qualifies for isaac.fill.environment_from_held_potential.v1 "
    "(its own files give one potential set-point, another reading shows it was electrochemical, and every refusal of "
    "that rule holds) while the scientist gave NO convention for the beamtime is filled, yellow, with the word the "
    "beamtime's own notes or sheet use (in situ, or operando), else with the convention the scientists gave for "
    "potential-held runs at the facility and beamline the folder and the SPEC headers agree on "
    "(common_sense.OPERANDO_CONVENTIONS: SSRL BL15-2, operando); anywhere else it is asked; never where the notes say "
    "both (asked), where a reading of the run's "
    "environment says another word, or once the scientist answered the convention question (operando, in situ or "
    "per_run: their answer decides)."
)
#: 1.27.0: ``context.electrochemistry.potential_scale`` = the one scale the beamtime's logbook names.
FILL_SCALE_RULE_ID = "isaac.fill.scale_from_beamtime.v1"
FILL_SCALE_RULE = (
    f"{FILL_SCALE_RULE_ID}: the potential scale of a run that holds a potential set-point the record can carry is filled, "
    "yellow, with the ONE scale (RHE, SHE, Ag/AgCl, SCE, Hg/HgO, Hg/HgSO4) the beamtime's own notes name anywhere (the "
    "logbook, the readme, a sheet, or a checked reading of one of them; 'vs reference' names none): the run's own section "
    "when it names it, else the only scale this logbook names; never when the notes name none or more than one, the field "
    "does not take it, or any value, reading or disagreement of the scale for the run or the beamtime differs."
)
#: 1.27.0: ``context.reaction.drive`` / ``.catalysis`` for a held run with an electrochemical reaction.
FILL_REACTION_KIND_RULE_ID = "isaac.fill.reaction_kind_from_electrochemistry.v1"
FILL_REACTION_KIND_RULE = (
    f"{FILL_REACTION_KIND_RULE_ID}: a sample measurement held at a set potential its own files give, shown "
    "electrochemical, never dry, as-is, open circuit or without electrolyte, every reaction stated for which (by a file "
    "or an answer) is an electrochemical one (OER, HER, ORR, CO2RR, ...), takes the reaction drive electrochemical and "
    "the catalysis heterogeneous (the schema's own words: a solid catalyst, electrodes included), yellow; never the "
    "catalysis of a sample stated as a solution or dispersion, never an ex situ run (it needs neither), and never where "
    "a value, reading or disagreement of the field differs."
)
#: 1.27.0: the three missing-value rules of slice 5h (their witnesses: :func:`common_sense_fill_witnesses`).
COMMON_SENSE_FILL_RULES = frozenset({FILL_OPERANDO_RULE_ID, FILL_SCALE_RULE_ID, FILL_REACTION_KIND_RULE_ID})
SCALE_FILL_PATH = "context.electrochemistry.potential_scale"
#: 1.27.0: the notes a taken group's block may carry (``common_sense``), each naming one of these rules.
CONDITION_WEIGHT_RULE_ID = "isaac.fill.condition_by_evidence_weight.v1"
CONDITION_WEIGHT_RULE = (
    f"{CONDITION_WEIGHT_RULE_ID}: an open disagreement of the sources about a condition of a group's run (not a "
    "record field, never the sample's identity) where the evidence has a clear weight is taken by that weight, yellow, "
    "and holds the group no more: the measured I0 count rate matches one filter reading and is far from the other (or "
    "the filter changed within the run and each scan's rate matches its own header's filter: the headers', per scan); "
    "or two independent kinds of source (the file name, the acquisition's own record, the logbook) agree on one reading "
    "and the other reading has one kind only, not among them. The disagreement stays shown in the review; an even split "
    "is asked."
)
#: 1.31.0 (loop 2 of the 2 Dec 2026 audit): THE FILTER BY THE I0 COUNT RATE, a deduction, yellow
#: (``common_sense.filter_rate_rule``). Measured on a real beamtime: files named filter35 whose curve's scan headers record
#: the filter motor at 20, and runs whose other scans (never merged) moved the filter; I0 sits after the filter there,
#: so the I0 count rate per second (same I0 gain) separates the settings by about six times. Thresholds below.
FILL_FILTER_RATE_RULE_ID = "isaac.fill.filter_by_i0_rate.v1"
#: the run's rate matches a setting when within this fraction of that setting's median rate ...
FILTER_RATE_MATCH = 0.15
#: ... every other reading's setting must read at least this factor away from it ...
FILTER_RATE_SEPARATION = 2.0
#: ... and each setting compared needs this many runs of the beamtime whose file name and scan headers both state it
FILTER_RATE_MIN_RUNS = 2
FILL_FILTER_RATE_RULE = (
    f"{FILL_FILTER_RATE_RULE_ID}: a disagreement about the filter of a run (its file name against its scan headers, or "
    "scan headers against each other) on which the scientist said nothing (no decision of any kind, a defer included) "
    "is settled, yellow, for the filter every scan the record's curve is made from records in its header, and that "
    "filter fills system.configuration.beam_attenuator and holds the group no more, when those scans state one filter "
    "and one I0 gain and the curve names its edge, their median I0 count rate per second is within "
    f"{FILTER_RATE_MATCH:.0%} of the median of this beamtime's runs at that gain and edge whose file name and scan "
    f"headers both state that filter ({FILTER_RATE_MIN_RUNS} runs or more, each within {FILTER_RATE_MATCH:.0%} of that "
    "median) and of no other filter's, those groups' rates fall strictly as the filter number rises (the filter sits "
    "before I0), and every other reading that claims the record's scans (a file name, a header of a merged scan, a "
    "reading with no witness) names a filter whose own such runs, at the same gain and edge and "
    f"{FILTER_RATE_MIN_RUNS} or more, read at least {FILTER_RATE_SEPARATION:g} times away; a reading only the headers "
    "of scans the curve is not made from state is shown, not weighed; never with no curve, two gains, no edge, too few "
    "or too scattered runs, a rate between settings, rates that do not fall with the filter, or any answer of the "
    "scientist on the filter, which replaces it."
)
DUPLICATE_NUMBER_RULE_ID = "isaac.group.duplicate_number_distinct_names.v1"
DUPLICATE_NUMBER_RULE = (
    f"{DUPLICATE_NUMBER_RULE_ID}: a deduced file number two runs share, whose names differ in the rest, holds neither "
    "run's group: they are two measurements, both kept, yellow, the shared number named in the review."
)
LOGBOOK_REMARK_RULE_ID = "isaac.group.logbook_remark_kept.v1"
LOGBOOK_REMARK_RULE = (
    f"{LOGBOOK_REMARK_RULE_ID}: a logbook remark that something went wrong with a measurement (the potentiostat jumped, "
    "bad, did not work) keeps its record, yellow, the remark quoted in the review and in the record's notes; only a "
    "remark that says to discard it is asked."
)
COMMON_SENSE_NOTE_RULES: Mapping[str, str] = {CONDITION_WEIGHT_RULE_ID: CONDITION_WEIGHT_RULE,
                                              FILL_FILTER_RATE_RULE_ID: FILL_FILTER_RATE_RULE,  # 1.31.0
                                              DUPLICATE_NUMBER_RULE_ID: DUPLICATE_NUMBER_RULE,
                                              LOGBOOK_REMARK_RULE_ID: LOGBOOK_REMARK_RULE}
#: the key of those notes in a taken group's block, and of a warned curve's warnings
COMMON_SENSE_KEY = "common_sense"
WARNINGS_KEY = "warnings"

# --- condition labels proposed from the files, as yellow (1.30.0, DEC-106; the derivation is in ``labels.py``) --------
#
# THE OWNER'S STANDING RULES (2026-11-29, DEC-106): values worked out by a rule fill yellow and go to the end review;
# the scientist's one yes confirms them and any answer replaces them; ask only what cannot be inferred or is evenly
# split. A condition label ``labels.py`` PROPOSES from the files (one sample id per electrode, the filter every reading
# states, a cycling history whose wording the token itself settles) was asked anyway, one confirm per label, and every
# record held by the completeness gate until then. Such a label fills its slot instead, yellow, its file-name token or
# header line as its witness; a label whose readings disagree, that the files do not settle, or whose wording is a
# genuine question (a bare number: mV or cycles) is still asked.

#: 1.30.0: a condition label ``labels.proposals`` proposes and no reading disputes (``labels.label_fill_for``).
FILL_CONDITION_LABEL_RULE_ID = "isaac.fill.condition_label_proposed.v1"
FILL_CONDITION_LABEL_RULE = (
    f"{FILL_CONDITION_LABEL_RULE_ID}: a condition label ISAAC proposes from the files (isaac.labels.condition_labels.v1) "
    "fills its record field, yellow, for every run of the group it is proposed for: sample.sample_id, once the file "
    "naming is settled, one id per electrode from the file-name number the grouping takes as the electrode (each such "
    "number read beside one sample name); system.configuration.beam_attenuator, filter<n> where every reading of the "
    "group states one number and no standing rule outranked a file name's; context.electrochemistry.notes, the "
    "cycling token in words where the token itself settles them (a stage word, or a number written with its unit); "
    "never where the readings disagree or a disagreement is open, a label ISAAC could not propose, a bare number the "
    "token writes with no unit (mV or cycles is the scientist's call: asked), a wording taken from an answer, the tag "
    "or a follows link (asked), and never over any decision on the slot; the label's question is not asked for it and "
    "any answer to it replaces the fill."
)
#: 1.30.0: a BARE cycling number (``after1500Cycling``) the beamtime's other written forms of it settle
#: (``labels.history_by_evidence``): one-sided evidence, not an even split (DEC-106), so it fills, yellow.
FILL_CONDITION_LABEL_EVIDENCE_RULE_ID = "isaac.fill.condition_label_by_evidence.v1"
FILL_CONDITION_LABEL_EVIDENCE_RULE = (
    f"{FILL_CONDITION_LABEL_EVIDENCE_RULE_ID}: a cycling history whose file-name token writes a bare number "
    "(after1500Cycling) fills context.electrochemistry.notes, yellow, as cycling up to that number in mV when every other "
    "place this beamtime writes that number beside cycling or a CV (another run's cycling token, a logbook note) writes "
    "it with mV or V, or as that number of cycles when every such place writes it as a count, citing the token and those "
    "lines, under every other condition of isaac.fill.condition_label_proposed.v1; never when any such place writes it "
    "the other way or bare (no unit), when no other place writes it at all (asked: mV or cycles is the scientist's "
    "call), over a wording taken from an answer, or over any decision on the slot."
)
#: 1.32.0 (loop 3 of the 2 Dec 2026 audit): a cycling history worded from the run's OWN logbook step row
#: (``labels.history_by_step_row``): the row says what the file name's stage word or bare number does not, so it fills,
#: yellow, a deduction, the row quoted as its witness.
FILL_CONDITION_LABEL_STEP_ROW_RULE_ID = "isaac.fill.condition_label_by_step_row.v1"
FILL_CONDITION_LABEL_STEP_ROW_RULE = (
    f"{FILL_CONDITION_LABEL_STEP_ROW_RULE_ID}: a cycling history whose file-name token is a stage word (after1stCycling) "
    "or a bare number (after1200Cycling) fills context.electrochemistry.notes, yellow, as '<before|after> cycling up to "
    "<n> mV', when every run of the record carries one step token (step05) and that step is named by exactly one Step row "
    "of the logbook section of the run's own sample (the one heading whose number is the run's sample number and whose "
    "codes its file name carries; every File Number row there names runs of that sample), that row names no other run's "
    "file number and no other row names the run's, and the row states the cycling once with a unit (after 1200mV "
    "cycling) on the token's own side (a bare number the same number); every record of that token reads one wording and "
    "two stage words of one sample never read the same; it cites the token and the row, under every other condition of "
    "isaac.fill.condition_label_proposed.v1; never over a wording taken from an answer or any decision on the slot, which "
    "replaces it; otherwise the history is proposed and filled as before."
)
#: 1.30.0: the rules a condition label's slot fills by (``labels.label_fill_for``)
LABEL_FILL_RULES = frozenset({FILL_CONDITION_LABEL_RULE_ID, FILL_CONDITION_LABEL_EVIDENCE_RULE_ID,
                              FILL_FILTER_RATE_RULE_ID,  # 1.31.0 (loop 2): the filter by the I0 count rate
                              FILL_CONDITION_LABEL_STEP_ROW_RULE_ID})  # 1.32.0 (loop 3): the history by the step row

#: THE REGISTERED FILL RULES, ``rule id -> rule text``. A stored ``fill.rule_id`` outside it is refused by the schema.
FILL_RULES: Mapping[str, str] = {
    FILL_PARSER_EXACT_RULE_ID: FILL_PARSER_EXACT_RULE,
    FILL_STORED_CONVENTION_RULE_ID: FILL_STORED_CONVENTION_RULE,
    FILL_DOMAIN_RULE_ID: FILL_DOMAIN_RULE,
    FILL_READING_STATED_RULE_ID: FILL_READING_STATED_RULE,
    FILL_ENVIRONMENT_RULE_ID: FILL_ENVIRONMENT_RULE,
    FILL_FACILITY_RULE_ID: FILL_FACILITY_RULE,
    FILL_ORGANIZATION_RULE_ID: FILL_ORGANIZATION_RULE,
    FILL_GROUP_RULE_ID: FILL_GROUP_RULE,
    FILL_READING_INFERRED_RULE_ID: FILL_READING_INFERRED_RULE,
    FILL_SETPOINT_NAME_RULE_ID: FILL_SETPOINT_NAME_RULE,
    FILL_CONTROL_MODE_RULE_ID: FILL_CONTROL_MODE_RULE,
    FILL_SAME_SAMPLE_RULE_ID: FILL_SAME_SAMPLE_RULE,
    FILL_SIBLING_ANSWER_RULE_ID: FILL_SIBLING_ANSWER_RULE,
    FILL_EARLIER_ANSWER_RULE_ID: FILL_EARLIER_ANSWER_RULE,
    FILL_OPERANDO_RULE_ID: FILL_OPERANDO_RULE,
    FILL_SCALE_RULE_ID: FILL_SCALE_RULE,
    FILL_REACTION_KIND_RULE_ID: FILL_REACTION_KIND_RULE,
    FILL_KNOWLEDGE_RULE_ID: FILL_KNOWLEDGE_RULE,
    FILL_ELECTROLYTE_SECTION_RULE_ID: FILL_ELECTROLYTE_SECTION_RULE,  # 1.30.0
    FILL_ELECTROLYTE_FILE_WORD_RULE_ID: FILL_ELECTROLYTE_FILE_WORD_RULE,  # 1.30.0
    FILL_CONDITION_LABEL_RULE_ID: FILL_CONDITION_LABEL_RULE,
    FILL_CONDITION_LABEL_EVIDENCE_RULE_ID: FILL_CONDITION_LABEL_EVIDENCE_RULE,
    FILL_CONDITION_LABEL_STEP_ROW_RULE_ID: FILL_CONDITION_LABEL_STEP_ROW_RULE,  # 1.32.0 (loop 3)
    FILL_FILTER_RATE_RULE_ID: FILL_FILTER_RATE_RULE,  # 1.31.0 (loop 2)
}

# --- one colour for every value (1.22.0, DEC-100) ----------------------------------------------------------------
#
# THE OWNER'S DIRECTION (2026-11-28): "green means done and certain; a guess is never green". Every value of a record
# has ONE colour, from ONE function (:func:`value_colour`), which `bundle review`, `bundle status` and the final check
# before an upload all use:
#
# * GREEN: the scientist confirmed it (an answer, or the end review), or a rule READ it from the files: a reader read it
#   (parser_exact, which counts the build's own instrument-configuration technique rule as a read), a line states it word
#   for word (reading_stated), the folder name and the scan headers agree (facility_from_folder), every run is a
#   beamline acquisition file (domain_from_acquisition), or a reviewed stored convention of the engine derived it from
#   what a file name states (stored_convention, DEC-70: reviewed by the domain owner and confirmed by a scientist on a
#   real beamtime, so it is kept green although it is a convention);
# * YELLOW: a GUESS (reading_inferred), and a rule that DEDUCES a value rather than reading it: the group from the
#   folder's PI name (group_from_folder_pi), the organization from the facility (organization_from_facility), and the
#   environment from the held potential (environment_from_held_potential: the convention is the scientist's answer, but
#   which runs it reaches is the rule's deduction);
# * RED: a value the record needs that is missing, conflicting or deferred.
COLOUR_GREEN, COLOUR_YELLOW, COLOUR_RED = "green", "yellow", "red"
COLOURS = (COLOUR_GREEN, COLOUR_YELLOW, COLOUR_RED)
#: Each registered fill rule's colour (pinned by a test: every rule in :data:`FILL_RULES` has exactly one).
FILL_RULE_COLOURS: Mapping[str, str] = {
    FILL_PARSER_EXACT_RULE_ID: COLOUR_GREEN,
    FILL_STORED_CONVENTION_RULE_ID: COLOUR_GREEN,
    FILL_DOMAIN_RULE_ID: COLOUR_GREEN,
    FILL_READING_STATED_RULE_ID: COLOUR_GREEN,
    FILL_FACILITY_RULE_ID: COLOUR_GREEN,
    FILL_ENVIRONMENT_RULE_ID: COLOUR_YELLOW,
    FILL_ORGANIZATION_RULE_ID: COLOUR_YELLOW,
    FILL_GROUP_RULE_ID: COLOUR_YELLOW,
    FILL_READING_INFERRED_RULE_ID: COLOUR_YELLOW,
    FILL_SETPOINT_NAME_RULE_ID: COLOUR_YELLOW,
    FILL_CONTROL_MODE_RULE_ID: COLOUR_YELLOW,
    # 1.24.0 (DEC-102): a carried value is yellow, never green: it is the scientist's call whether it applies here
    FILL_SAME_SAMPLE_RULE_ID: COLOUR_YELLOW,
    FILL_SIBLING_ANSWER_RULE_ID: COLOUR_YELLOW,
    FILL_EARLIER_ANSWER_RULE_ID: COLOUR_YELLOW,
    # 1.27.0 (DEC-106): common sense is yellow, never green: the scientist acknowledges it at the final check
    FILL_OPERANDO_RULE_ID: COLOUR_YELLOW,
    FILL_SCALE_RULE_ID: COLOUR_YELLOW,
    FILL_REACTION_KIND_RULE_ID: COLOUR_YELLOW,
    # 1.28.0 (DEC-107): Claude's general knowledge is yellow, a guess, never green
    FILL_KNOWLEDGE_RULE_ID: COLOUR_YELLOW,
    # 1.30.0: the run's own section weighed over a beamtime-wide line: a deduction, yellow, never green
    FILL_ELECTROLYTE_SECTION_RULE_ID: COLOUR_YELLOW,
    # 1.30.0: the run's own file names' acid / base word weighed between two readings: a deduction, yellow
    FILL_ELECTROLYTE_FILE_WORD_RULE_ID: COLOUR_YELLOW,
    # 1.30.0: a condition label proposed from the files is a deduction (which number names the electrode, the label's
    # wording), never read word for word: yellow
    FILL_CONDITION_LABEL_RULE_ID: COLOUR_YELLOW,
    # 1.30.0: one-sided evidence read for a bare cycling number: a deduction, yellow
    FILL_CONDITION_LABEL_EVIDENCE_RULE_ID: COLOUR_YELLOW,
    # 1.32.0 (loop 3): a cycling history the run's own logbook step row words: a deduction, yellow
    FILL_CONDITION_LABEL_STEP_ROW_RULE_ID: COLOUR_YELLOW,
    # 1.31.0 (loop 2): the filter the I0 count rate settles between readings: a deduction, yellow
    FILL_FILTER_RATE_RULE_ID: COLOUR_YELLOW,
}
#: The rules whose fill is yellow because the rule DEDUCES the value (not a guess, not a read).
DEDUCTION_RULES = frozenset(r for r, c in FILL_RULE_COLOURS.items() if c == COLOUR_YELLOW) - GUESS_RULES


#: 1.23.0 (slice 5b, DEC-101; item 9 of the real-beamtime replay of slice 5a): RED means what BLOCKS the record (a value
#: it needs that nobody knows); a field the record could carry but does not need, and that nothing states, is the fourth,
#: NEUTRAL state: grey, "not stated — optional". It is never counted as needing the scientist.
COLOUR_GREY = "grey"
#: Every colour :func:`count_colours` counts, in the order a page shows them.
ALL_COLOURS = (*COLOURS, COLOUR_GREY)


def value_colour(value_state: str | None, rule_id: str | None = None, *, needed: bool = True) -> str | None:
    """THE colour of one value (module comment above): ``green``, ``yellow`` or ``red``, else ``None`` (a value the
    record does not need and does not carry). ``value_state`` is the value's derived state; ``rule_id`` the rule that
    filled it (``fill.rule_id``), read only for a fill or a guess; ``needed`` whether the record needs the value (a
    required field, or one the composer lists as missing). A scientist's confirmation is green whatever rule filled the
    value before (the end review's included). A guess is never green. An unknown rule is yellow, never green."""
    if value_state == STATE_SCIENTIST_CONFIRMED:
        return COLOUR_GREEN
    if value_state == STATE_GUESSED:
        return COLOUR_YELLOW
    if value_state == STATE_FILLED:
        return FILL_RULE_COLOURS.get(str(rule_id), COLOUR_YELLOW)
    return COLOUR_RED if needed else None


def is_yellow(obj: Mapping) -> bool:
    """A candidate or missing value whose colour is yellow (a guess, or a deduction no scientist confirmed)."""
    return value_colour(obj.get("value_state"), (obj.get("fill") or {}).get("rule_id")) == COLOUR_YELLOW


#: 1.22.0 (review M3): the key a derivation entry carries when it records an ABSENCE, never a value: today only the
#: DEC-76 ``context.temperature_basis = not_reported`` entry (``records.compose_group``: no source and no answer states a
#: temperature). It asserts nothing about the sample a review could confirm and any answer replaces it, so it is green;
#: any OTHER derivation that names no registered fill rule is yellow, never green.
ABSENCE_DERIVATION_KEY = "states_absence"


def evidence_colour(entries: Sequence[Mapping]) -> str | None:
    """THE colour of ONE field as a draft or an evidence sidecar keeps it (its ``evidence`` entries), by
    :func:`value_colour`; ``None`` for no entries. Review C1: EACH derivation is coloured on its own. A derivation naming
    a registered fill rule is green only when a ``user_confirmation`` names ITS value (``target_id`` equal to its
    ``candidate_id`` / ``value_id``: the end review of that very value); otherwise it has its rule's colour (``guess:
    true`` or a guess rule: yellow). An answer confirms the value it answers (its own ``target_id``) and never
    green-washes a fill beside it. A derivation naming no registered rule is yellow, unless it records an absence
    (:data:`ABSENCE_DERIVATION_KEY`). A field with no derivation (an answer, or a value read by a reader) is green. The
    field is yellow while ANY of its derivations is."""
    entries = [e for e in entries or () if isinstance(e, Mapping)]
    if not entries:
        return None
    confirmed = {str(e.get("target_id")) for e in entries
                 if e.get("source_type") == "user_confirmation" and e.get("target_id") is not None}
    colours = set()
    for e in entries:
        if e.get("source_type") != "derivation":
            continue
        rule = e.get("rule")
        if rule in FILL_RULES:
            if str(e.get("candidate_id") or e.get("value_id")) in confirmed:
                colours.add(value_colour(STATE_SCIENTIST_CONFIRMED))
            else:
                colours.add(value_colour(STATE_GUESSED if e.get("guess") is True or rule in GUESS_RULES
                                         else STATE_FILLED, rule))
        elif e.get(ABSENCE_DERIVATION_KEY) is True:
            colours.add(COLOUR_GREEN)
        else:
            colours.add(COLOUR_YELLOW)  # a derivation nothing registers: never green
    return COLOUR_YELLOW if COLOUR_YELLOW in colours else COLOUR_GREEN


#: the draft statuses a record does not carry (``export.DROPPED_STATUSES`` and a missing value)
_NOT_CARRIED = frozenset({"missing", "rejected", "needs_confirmation"})


def record_field_colours(fields: Mapping[str, Mapping], report: Mapping) -> dict[str, str]:
    """``{path: colour}`` for ONE record: each field the draft carries (a value, a carried status) coloured from its
    evidence (:func:`evidence_colour`), and each field the composer lists as needed and lacking (``missing_required``,
    ``disagreements``) red."""
    out: dict[str, str] = {}
    for path, env in fields.items():
        if isinstance(env, Mapping) and env.get("value") is not None and env.get("status") not in _NOT_CARRIED:
            out[path] = evidence_colour(env.get("evidence") or ()) or COLOUR_GREEN
    # 1.23.0 (DEC-101): the parts a processing result supplies (the curve, its QC status, its E0) and the grouping: green
    # when the scientist approved the curve / confirmed the group, yellow when a rule took it (:data:`TAKEN_KEY`)
    for path, colour in (report.get("taken_colours") or {}).items():
        out[path] = colour
    for m in [*(report.get("missing_required") or ()), *(report.get("disagreements") or ())]:
        out[m["path"]] = value_colour(STATE_MISSING, needed=True)
    # 1.23.0 (item 9): an optional field nothing states is grey, never red
    for path in report.get("optional_unknown") or ():
        out.setdefault(path, COLOUR_GREY)
    return out


def count_colours(colour_maps: Iterable[Mapping[str, str]]) -> dict[str, int]:
    """THE ONE AGGREGATION (review C1): ``{green, yellow, red, grey}``, how many fields of each colour over several
    records' ``{path: colour}`` maps. ``bundle status`` counts with it, and the final check counts its yellow values with
    it. 1.23.0: grey (not stated, optional) is counted apart and never as needing the scientist."""
    out = {c: 0 for c in ALL_COLOURS}
    for colours in colour_maps:
        for colour in colours.values():
            if colour in out:
                out[colour] += 1
    return out


# --- record groups and clean curves taken by rule (1.23.0, slice 5b, DEC-101) ----------------------------------------
#
# THE OWNER'S DIRECTION (2026-11-28): fill first, ask only what is missing, conflicting or a judgement call; "curves
# without warning go in, but they should be marked yellow because they still need the final approval ... ready to
# submit, but it's up to the user". A proposed record group with NO PROBLEM is taken as the grouping, and an undecided
# processing result with NO WARNING goes into its record as the skill's processing, each by a registered rule and each
# YELLOW (the review lists it under its own heading, the final check names it, and the scientist's yes covers it). The
# derived block TAKEN_KEY ({"rule_id"}) marks it; the validator re-derives it, never trusts it. A scientist's decision on
# the group or the result ALWAYS wins (a confirm, an approval, a reject, a defer: any of them); a group with a problem
# and a curve with a warning are still put to the scientist.

#: The rule that takes a clean proposed record group as the grouping.
GROUP_CLEAN_RULE_ID = "isaac.group.proposed_clean.v1"
GROUP_CLEAN_RULE = (
    f"{GROUP_CLEAN_RULE_ID}: a record group the grouping rule proposed is taken as the grouping (yellow: the skill's "
    "choice, not yet confirmed by the scientist) when no scientist decided anything about its status, it is a sample "
    "group, it has no split reason that marks a problem (a condition its runs' files read two ways, a sample no source "
    "states, no scans, an engine misreading, a key no rule classifies, conditions not extracted), no care flag (no open "
    "disagreement of the sources about a condition of one of its runs), no condition violation, no open merge candidate "
    "names it, it was not merged despite an engine misreading, and the file-name counter question is not open; any "
    "decision of the scientist on the group replaces it, and a group with any problem is asked."
)
#: The rule that takes a clean processed curve into its record as the skill's processing.
CURVE_CLEAN_RULE_ID = "isaac.processing.clean_curve.v1"
CURVE_CLEAN_RULE = (
    f"{CURVE_CLEAN_RULE_ID}: the LATEST result of ISAAC's documented processing protocol for a record group, with a "
    "curve (a normalised spectrum among its output files), QC verdict pass with no QC reason, no review flag beyond the "
    "draft protocol's standing one (protocol_draft_unreviewed), no open "
    "question, nothing a bulk approval refuses and nothing that makes it unusable, no decision of the scientist on it, "
    "and no other result of its group approved, goes into the group's draft as the skill's processing (yellow: "
    "processed by the skill's documented protocol, not yet approved by the scientist): its series, steps and E0; never "
    "its QC status, which only a person states (the end review's yes approves it valid, or decide --qc-status). The "
    "scientist's approve or reject always replaces it, and a curve with any warning is put to the scientist with its "
    "plot and reasons."
)
#: 1.27.0 (slice 5h, DEC-106): a processed curve whose only warnings are QC warnings or review flags goes in too.
CURVE_WARNED_RULE_ID = "isaac.processing.warned_curve.v1"
CURVE_WARNED_RULE = (
    f"{CURVE_WARNED_RULE_ID}: the LATEST result of ISAAC's documented processing protocol for a record group whose only "
    "warnings are a QC verdict of warn, the reasons its QC names, or a review flag (never a QC fail, no curve, an "
    "unusable curve, a caveat that needs its own approval, an open question, another approved or a newer result, or "
    "processing not ISAAC's own) goes into the group's draft as the skill's processing, yellow, under every other "
    "condition of isaac.processing.clean_curve.v1, its warnings kept on it (``warnings``) and shown in the review and "
    "the final check; the end review's yes approves it only if the scientist leaves it in, and any approve or reject "
    "replaces it."
)
#: The derived block a taken group or result carries: ``{"rule_id": ...}`` (1.27.0: a group's may carry
#: ``common_sense`` notes, a warned curve's its ``warnings``).
TAKEN_KEY = "taken_by_rule"
#: The taking rules and their colour (all yellow: a choice the skill made, not a fact the files state).
TAKEN_RULES: Mapping[str, str] = {GROUP_CLEAN_RULE_ID: COLOUR_YELLOW, CURVE_CLEAN_RULE_ID: COLOUR_YELLOW,
                                  CURVE_WARNED_RULE_ID: COLOUR_YELLOW}
TAKEN_RULE_TEXT: Mapping[str, str] = {GROUP_CLEAN_RULE_ID: GROUP_CLEAN_RULE, CURVE_CLEAN_RULE_ID: CURVE_CLEAN_RULE,
                                      CURVE_WARNED_RULE_ID: CURVE_WARNED_RULE}
#: 1.27.0: the rules that take a curve into its record (clean, or with QC warnings only)
CURVE_TAKEN_RULES = frozenset({CURVE_CLEAN_RULE_ID, CURVE_WARNED_RULE_ID})
#: The format a bundle STORES the taken block at (:data:`TAKEN_KEY`).
TAKEN_FROM_FORMAT = "1.23.0"
#: 1.25.0 (slice 5d, finding 13): the format whose taken rule this build derives (a counter question no answer can act
#: on no longer holds a group). A 1.23.0/1.24.0 label's stored blocks were derived by the older gate: the validator
#: does not hold them to this build's (STALE, never INVALID), and the next write, which raises the label, re-derives.
#: 1.30.0 (2 Dec 2026): ``logbook_inferred_note_applied`` is no longer a hard curve flag (such a curve is taken as a
#: warned curve) and more phrases recognise a logbook remark (a group's ``common_sense`` notes move), so a 1.27.0-
#: 1.29.0 label's stored blocks are STALE, never INVALID, and its next write re-derives them.
TAKEN_REVISED_AT = "1.31.0"  # 1.31.0: the filter by the I0 count rate (a common_sense note); 1.30.0: the remark decisions; 1.27.0: slice 5h, common sense and warned curves; 1.26.0: the counter gate
#: The QC status the END REVIEW's yes states for each clean curve it listed (the scientist's word, bound by the
#: listing's digest: ``review.accept``); never written by the rule itself.
CURVE_REVIEW_QC_STATUS = "valid"
#: The review flags EVERY result of the draft protocol carries (the protocol is not yet reviewed by the processing
#: reviewers: said with every curve, an approved one included): a standing caveat, never a warning about THIS curve.
STANDING_REVIEW_FLAGS = frozenset({"protocol_draft_unreviewed"})
#: The split-reason codes that mark a PROBLEM with a proposed group (grouping.py). ``conditions_differ`` (it differs from
#: another group of the same sample) and ``split_reasons_truncated`` say why groups are apart, not that one is unsure.
GROUP_PROBLEM_CODES = frozenset({"conflicting_condition", "conflicting_unknown_key", "sample_identity_not_stated",
                                 "no_scans", "blocked_by_engine_reading", "condition_check_failed",
                                 "conditions_not_extracted_by_import"})
#: The conflict states that are still open (no scientist resolved them).
_OPEN_CONFLICT_STATES = frozenset({STATE_CONFLICTING, STATE_NEEDS_REVIEW})


#: 1.27.0: the most common-sense notes (or warnings) one taken block keeps
MAX_COMMON_SENSE_NOTES = 50


def taken_revised_at(version: str | None) -> bool:
    """Whether a bundle labelled ``version`` is derived under this build's taking rules (:data:`TAKEN_REVISED_AT`:
    common sense and warned curves since 1.27.0; the 1.30.0 remark rules): an older label keeps the older blocks until
    its next write raises it."""
    if version not in _VERSION_ORDER:
        return False
    return _VERSION_ORDER.index(version) >= _VERSION_ORDER.index(TAKEN_REVISED_AT)


def taken_stored_at(version: str | None) -> bool:
    """Whether a bundle labelled ``version`` STORES the taken block (:data:`TAKEN_FROM_FORMAT` or later)."""
    if version not in _VERSION_ORDER:
        return False
    return _VERSION_ORDER.index(version) >= _VERSION_ORDER.index(TAKEN_FROM_FORMAT)


def taken_rule(obj: Mapping | None) -> str | None:
    """The rule that took a record group or a processing result (:data:`TAKEN_KEY`), else ``None``."""
    block = obj.get(TAKEN_KEY) if isinstance(obj, Mapping) else None
    rule = block.get("rule_id") if isinstance(block, Mapping) else None
    return rule if rule in TAKEN_RULES else None


def group_builds_record(group: Mapping) -> bool:
    """Whether a record group becomes a draft: the scientist confirmed it, or :data:`GROUP_CLEAN_RULE_ID` took it."""
    return group.get("status") == STATE_SCIENTIST_CONFIRMED or (
        group.get("status") == "proposed" and taken_rule(group) == GROUP_CLEAN_RULE_ID)


def group_colour(group: Mapping) -> str:
    """A record group's colour: green when the scientist confirmed it, yellow when the rule took it, red otherwise (a
    group that needs the scientist before it becomes a record)."""
    if group.get("status") == STATE_SCIENTIST_CONFIRMED:
        return COLOUR_GREEN
    return TAKEN_RULES[GROUP_CLEAN_RULE_ID] if taken_rule(group) == GROUP_CLEAN_RULE_ID else COLOUR_RED


def curve_colour(result: Mapping) -> str:
    """A processing result's colour: green when the scientist approved it, yellow when the rule took it, red otherwise
    (a curve that waits for the scientist)."""
    if result.get("state") == STATE_SCIENTIST_CONFIRMED:
        return COLOUR_GREEN
    return COLOUR_YELLOW if taken_rule(result) in CURVE_TAKEN_RULES else COLOUR_RED


def group_condition_conflicts(bundle: Mapping, group: Mapping) -> list[dict]:
    """1.23.0 (DEC-101; the fresh-session finding of 28 Nov 2026, found only by hand): the OPEN disagreements of the
    sources about a CONDITION of one of the group's runs (an attenuator the file name writes and the header writes
    otherwise, a cycling-history token against the file's first line), each ``{"conflict_id", "condition", "readings":
    [value, ...], "run_ids"}``. A disagreement a scientist resolved, and one about bookkeeping (a file counter, a time,
    a motor position), is not one. Such a group carries the care flag (``needs_care``) and is never taken by rule."""
    from .grouping import CLASS_BOOKKEEPING, classify_key  # local: grouping imports this module

    runs = {r.get("run_key"): r.get("run_id") for r in bundle.get("runs") or ()}
    mine = {runs.get(k) for k in [*(group.get("member_run_keys") or ()), *(group.get("context_run_keys") or ())]} - {None}
    if not mine:
        return []
    cand = {c.get("candidate_id"): c for c in bundle.get("candidates") or ()}
    out = []
    for c in bundle.get("conflicts") or ():
        # open: no scientist decided it (an engine's proposed resolution leaves it for review: still open)
        if c.get("value_state") not in _OPEN_CONFLICT_STATES:
            continue
        if not (set(c.get("run_ids") or ()) & mine):
            continue
        key = _conflict_condition(c, cand, classify_key, CLASS_BOOKKEEPING)
        if key is None:
            continue
        # slice 5f (re-review): one value written with and without its unit (9175.4 / 9175.4 eV, the engine's
        # same_value_different_unit_spelling), or one environment in two words (NoElectrolyte / dry / ex_situ): no
        # disagreement about a condition
        path = (cand.get(c.get("candidate_id")) or {}).get("target_field_path")
        if unit_only_conflict(c, path) or _engine_unit_spelling(cand.get(c.get("candidate_id"))) or condition_readings_agree(
                [r.get("value") for r in c.get("readings") or () if isinstance(r, Mapping)]):
            continue
        out.append({"conflict_id": c.get("conflict_id"), "condition": key,
                    "readings": [r.get("value") for r in c.get("readings") or () if isinstance(r, Mapping)],
                    # slice 5f: where each reading came from, so every hold shows both readings and their sources
                    "witnesses": [{"value": r.get("value"),
                                   "from": [" @ ".join(str(x) for x in (w.get("relative_path"), w.get("locator")) if x)
                                            for w in r.get("witnesses") or () if isinstance(w, Mapping)][:3]}
                                  for r in c.get("readings") or () if isinstance(r, Mapping)],
                    "run_ids": sorted(set(c.get("run_ids") or ()) & mine)})
    # the group's own grouping basis reading a condition two ways (kind conflicting) is one too
    for cat in ("sample", "technique", "environment", "conditions", "unclassified"):
        section = (group.get("basis") or {}).get(cat) if isinstance(group.get("basis"), Mapping) else None
        for key, part in (section.items() if isinstance(section, Mapping) else ()):
            if (isinstance(part, Mapping) and part.get("kind") == "conflicting" and classify_key(str(key)) != CLASS_BOOKKEEPING
                    and not condition_readings_agree(list(part.get("readings") or ()))):
                if not any(o["condition"] == key for o in out):
                    out.append({"conflict_id": None, "condition": str(key),
                                "readings": list(part.get("readings") or ()),
                                "witnesses": _basis_witnesses(bundle, part, cand), "run_ids": sorted(mine)})
    return out


def _basis_witnesses(bundle: Mapping, part: Mapping, cand: Mapping) -> list[dict]:
    """Slice 5f: for a group basis read two ways, each candidate's value and where it was read (file and locator)."""
    path_of = {s.get("source_id"): s.get("relative_path") for s in bundle.get("sources") or () if isinstance(s, Mapping)}
    out = []
    for cid in part.get("candidate_ids") or ():
        c = cand.get(cid) or {}
        where = [" @ ".join(str(x) for x in (path_of.get(e.get("source_id")) or e.get("source_id"), e.get("locator")) if x)
                 for e in c.get("evidence") or () if isinstance(e, Mapping) and e.get("method") != "ai_interpretation"]
        out.append({"value": c.get("value") if c.get("value") is not None else (c.get("observed_literals") or [None])[0],
                    "from": where[:3]})
    return out[:10]


#: The conflict kinds that are bookkeeping, never a condition: two runs sharing a file counter, a macro that declares a
#: file never acquired (or the reverse).
_BOOKKEEPING_CONFLICT_KINDS = frozenset({"duplicate_legacy_number", "acquired_never_declared",
                                         "macro_declared_never_acquired"})
#: The record-field root whose disagreement is about a CONDITION (a time, who produced it, the facility, a sample's
#: id are not: they are asked as disagreements of their own, never a reason to doubt the grouping).
_CONDITION_ROOT = "context."
_NAME_TOKEN_SPLIT = re.compile(r"[_\-\s.]+")


def _conflict_condition(c: Mapping, cand: Mapping, classify_key, bookkeeping: str) -> str | None:
    """The CONDITION an open conflict is about, in the files' key or the record's field, else ``None`` (bookkeeping)."""
    kind = c.get("kind")
    if kind in _BOOKKEEPING_CONFLICT_KINDS:
        return None
    if kind == "internal_declaration_vs_filename":
        # the file's own first line names the measurement otherwise: a condition only when the names differ in a word
        # (after500Cycling against beforeCycling), never only in a counter's digits
        names = [str(r.get("value") or "") for r in c.get("readings") or () if isinstance(r, Mapping)]
        tokens = [set(t for t in _NAME_TOKEN_SPLIT.split(n) if t) for n in names]
        differ = set().union(*tokens) - set.intersection(*tokens) if tokens else set()
        return "the measurement's name in its first line" if any(re.search(r"[A-Za-z]", t) for t in differ) else None
    key = c.get("subject") or (cand.get(c.get("candidate_id")) or {}).get("statement_key")
    if not key:
        return None
    key = str(key)
    if "." in key:
        return key if key.startswith(_CONDITION_ROOT) else None
    return None if classify_key(key) == bookkeeping else key


def group_problems(bundle: Mapping, group: Mapping, *, counter_open: bool | None = None,
                   open_merges: Mapping[str, int] | None = None, duplicate_runs: Mapping[str, str] | None = None,
                   joined: Mapping[str, Mapping] | None = None, notes_out: list | None = None,
                   view: Any = None) -> list[str]:
    """1.23.0 (:data:`GROUP_CLEAN_RULE`): why a PROPOSED record group is asked rather than taken by rule, in plain words
    (``[]``: it is clean). ``counter_open`` and ``open_merges`` (group id -> open merge candidates naming it) may be read
    once by a caller deriving many groups. 1.27.0 (DEC-106): what common sense resolves is no problem: a disagreement
    about a condition the evidence weighs (``common_sense.condition_weight``) and a deduced file number two differently
    named runs share (``common_sense.duplicate_number_notes``); each such resolution is appended to ``notes_out``."""
    from . import common_sense as CS

    out = []
    notes: list[dict] = []
    weighed, unweighed = [], False
    for c in group_condition_conflicts(bundle, group):
        w = CS.condition_weight(bundle, c, view=view, group=group)
        if w is None:
            unweighed = True
        else:
            weighed.append(w)
    weighed_conditions = {w["condition"] for w in weighed}
    if not group.get("member_run_keys"):
        out.append("it holds no measurement")
    if (group.get("role") or "sample") != "sample":
        out.append("it is a reference or alignment group, not a sample measurement")
    for sr in group.get("split_reasons") or ():
        code = sr.get("code") if isinstance(sr, Mapping) else None
        if code == "conflicting_condition" and (sr.get("condition") in weighed_conditions
                                                or condition_readings_agree(list(sr.get("readings") or ()))):
            continue  # 1.27.0: weighed by the evidence, or one value in two spellings (dry / ex_situ)
        if code in GROUP_PROBLEM_CODES:
            out.append({"conflicting_condition": "its files read a condition two ways",
                        "conflicting_unknown_key": "its files read a key no rule classifies two ways",
                        "sample_identity_not_stated": "no source states which sample it measured",
                        "no_scans": "none of its runs lists a scan",
                        "blocked_by_engine_reading": "the reader misread part of a file name",
                        "condition_check_failed": "its conditions could not be checked",
                        "conditions_not_extracted_by_import": "its conditions were not read by the import",
                        }[code])
    if group.get("condition_violations"):
        out.append("its runs' conditions differ")
    # slice 5f (re-review): one value written with and without its unit is no misreading of a file name
    if any(not (isinstance(d, Mapping) and d.get("kind") == "same_value_different_unit_spelling")
           for d in group.get("merged_despite_engine_reading") or ()):
        out.append("its runs were grouped although the reader misread part of a file name")
    if unweighed:
        out.append("the sources disagree about a condition of one of its runs")
    notes.extend(weighed)
    if counter_open is None:
        counter_open = naming_question_open(bundle, regroup_only=True)
    if counter_open:
        out.append("the file-name counter question is not answered yet")
    if joined is None:
        from .grouping import deduction_joined_groups

        joined = deduction_joined_groups(bundle)
    j = joined.get(group.get("group_id"))
    if j is not None and not j.get("confirmed_by"):
        # C1 (review of 5f): the deduced counter joined runs nothing shows are repeats (three electrodes measured once
        # each rise with time too): the group waits on the counter question; fills and other groups are released
        out.append("the deduced counter joined its runs and nothing shows they are repeats of one measurement: the "
                   "file-name counter question decides it")
    if duplicate_runs is None:
        duplicate_runs = deduced_duplicate_runs(bundle)
    if duplicate_runs:
        mine = {r.get("run_id") for r in bundle.get("runs") or () if r.get("run_key") in set(group.get("member_run_keys") or ())}
        nums = sorted({duplicate_runs[rid] for rid in mine if rid in duplicate_runs})
        dup_notes = CS.duplicate_number_notes(bundle, mine, duplicate_runs) if nums else []
        if nums and not dup_notes:
            out.append(f"its file number {', '.join(nums)} is also used for another run (the counter was deduced)")
        notes.extend(dup_notes)
    if open_merges is None:
        open_merges = open_merge_counts(bundle)
    if open_merges.get(group.get("group_id")):
        out.append("it may be the same measurement as another group (an open merge question)")
    # review C1: a logbook remark that says to DISCARD one of its runs holds the group until the scientist answers
    keys = set(group.get("member_run_keys") or ())
    rids = {r.get("run_id") for r in bundle.get("runs") or () if r.get("run_key") in keys}
    for r in CS.discard_remarks_of(bundle, rids):
        out.append(f"a logbook remark says not to use it ({r['where']}): \u201c{r['text']}\u201d")
    if notes_out is not None:
        notes_out.extend(notes)
    return list(dict.fromkeys(out))


def deduced_duplicate_runs(bundle: Mapping) -> dict[str, str]:
    """Slice 5f: ``run_id -> file number`` for the runs that share a file number while the counter is DEDUCED
    (``grouping.counter_deduction`` ``duplicate_numbers``): their groups are asked, never taken by rule."""
    from .grouping import deduction_in_use

    d = deduction_in_use(bundle)
    return {rid: x["number"] for x in (d or {}).get("duplicate_numbers") or () for rid in x["run_ids"]}


def open_merge_counts(bundle: Mapping) -> dict[str, int]:
    """``{group id: open merge candidates naming it}`` (a merge candidate still ``proposed``)."""
    out: dict[str, int] = {}
    for mc in bundle.get("merge_candidates") or ():
        if isinstance(mc, Mapping) and mc.get("status") == "proposed":
            for gid in mc.get("group_ids") or ():
                out[gid] = out.get(gid, 0) + 1
    return out


def curve_warnings(bundle: Mapping, result: Mapping, approved_groups: set | None = None,
                   latest: Mapping[str, Mapping] | None = None) -> list[str]:
    """1.23.0 (:data:`CURVE_CLEAN_RULE`): why an UNDECIDED processing result is put to the scientist rather than taken
    by rule, in plain words (``[]``: it is clean). ``approved_groups`` (groups with an approved result) and ``latest``
    (group id -> its latest result) may be read once by a caller deriving many results."""
    from .mutations import bulk_approve_problem, unusable_curve_reasons  # local: mutations imports this module

    out = []
    if result.get("source") != "isaac_protocol":
        out.append("it is not ISAAC's own processing")
    if processing_not_applicable(result):
        out.append("the protocol does not apply to this data")
    files = (result.get("outputs") or {}).get("files") or ()
    if not any(isinstance(f, Mapping) and "normalized" in str(f.get("role") or "") for f in files):
        out.append("it made no normalised curve")
    qc = result.get("qc") or {}
    if qc.get("verdict") != "pass":
        out.append(f"its QC verdict is {qc.get('verdict') or 'not given'}")
    if qc.get("reasons"):
        out.append("its QC names " + ", ".join(str(r) for r in qc["reasons"]))
    flags = [f for f in result.get("review_flags") or () if f not in STANDING_REVIEW_FLAGS]
    if flags:
        out.append("it carries a review flag (" + ", ".join(str(f) for f in flags) + ")")
    if result.get("questions"):
        out.append("it has an open question")
    if unusable_curve_reasons(result):
        out.append("its curve is not a usable spectrum")
    problem = bulk_approve_problem(result)
    if problem:
        out.append(problem)
    if approved_groups is None:
        approved_groups = {r.get("group_id") for r in bundle.get("processing_results") or ()
                           if r.get("state") == STATE_SCIENTIST_CONFIRMED}
    if result.get("group_id") in approved_groups:
        out.append("another result of its group is approved")
    if latest is None:
        latest = {}
        for r in bundle.get("processing_results") or ():
            if r.get("source") == "isaac_protocol":
                latest[r.get("group_id")] = r
    if latest.get(result.get("group_id")) is not result:
        out.append("a newer result of its group exists")
    return list(dict.fromkeys(out))


def _derive_taken(bundle: dict, status_of: Mapping, state_of: Mapping) -> None:
    """1.23.0 (DEC-101): the :data:`TAKEN_KEY` block of every record group and processing result, from the bundle and
    the decisions only (the validator re-derives it). Only a bundle labelled 1.23.0+ stores it (:func:`taken_stored_at`):
    an older one keeps none, and its next save takes what this build takes."""
    store = taken_stored_at(bundle.get("format_version"))
    groups = bundle.get("record_groups") or ()
    results = bundle.get("processing_results") or ()
    if not store:
        for o in [*groups, *results]:
            o.pop(TAKEN_KEY, None)
        return
    # slice 5d (finding 13): a group waits on the counter question only while an answer could still join or free it
    counter_open = naming_question_open(bundle, regroup_only=True)
    merges = open_merge_counts(bundle)
    dups = deduced_duplicate_runs(bundle)
    from .grouping import deduction_joined_groups

    joined = deduction_joined_groups(bundle)
    from . import common_sense as CS

    view = CS.measured_view(bundle) if any(isinstance(c, Mapping) and str(c.get("subject") or "") == "filter"
                                for c in bundle.get("conflicts") or ()) else None
    revised = taken_revised_at(bundle.get("format_version"))
    remarks = CS.logbook_remarks(bundle) if revised else []
    key_of = {r.get("run_id"): r.get("run_key") for r in bundle.get("runs") or ()}
    for g in groups:
        decided = status_of.get(("record_group", g["group_id"])) is not None
        notes: list[dict] = []
        if not decided and g.get("status") == "proposed" and not group_problems(
                bundle, g, counter_open=counter_open, open_merges=merges, duplicate_runs=dups, joined=joined,
                notes_out=notes, view=view):
            block: dict = {"rule_id": GROUP_CLEAN_RULE_ID}
            # 1.27.0 (DEC-106): what common sense resolved for this group, and the logbook remarks it keeps (never
            # the ones that say to discard: those are asked)
            keys = set(g.get("member_run_keys") or ())
            notes += [{k: v for k, v in r.items() if k != "discard"} for r in remarks
                      if not r["discard"] and {key_of.get(x) for x in r["run_ids"]} & keys]
            if notes and revised:
                block[COMMON_SENSE_KEY] = notes[:MAX_COMMON_SENSE_NOTES]
            g[TAKEN_KEY] = block
        else:
            g.pop(TAKEN_KEY, None)
    approved = {r.get("group_id") for r in results if r.get("state") == STATE_SCIENTIST_CONFIRMED}
    latest: dict = {}
    for r in results:
        if r.get("source") == "isaac_protocol":
            latest[r.get("group_id")] = r
    for r in results:
        decided = state_of.get(("processing_result", processing_id(r))) is not None
        warnings = curve_warnings(bundle, r, approved, latest) if not decided else ["decided"]
        soft, hard = CS.curve_warning_split(warnings, r)
        if not decided and r.get("state") in PROCESSING_UNDECIDED_STATES and not warnings:
            r[TAKEN_KEY] = {"rule_id": CURVE_CLEAN_RULE_ID}
        elif (revised and not decided and r.get("state") in PROCESSING_UNDECIDED_STATES and soft and not hard):
            # 1.27.0 (DEC-106): a curve whose only warnings are QC warnings or review flags goes in too, yellow
            r[TAKEN_KEY] = {"rule_id": CURVE_WARNED_RULE_ID, WARNINGS_KEY: soft[:MAX_COMMON_SENSE_NOTES]}
        else:
            r.pop(TAKEN_KEY, None)


#: THE FILL RULE SET a bundle was derived under, stored as ``fill_rule_set`` by every writer of a bundle this build
#: fills. Raised whenever a rule is added or any rule's exclusions change, so a bundle an earlier rule set wrote (same
#: format label) is STALE, never INVALID, and its next write re-derives and logs each moved value
#: (:func:`fill_rule_set_stale`). 1: slice 1 of DEC-96 (parser_exact, stored_convention, domain_from_acquisition).
#: 2: slice 2 (DEC-97, format 1.19.0): the reading rule, a sample's own label never filled as its material (any rule),
#: an electrolyte name carrying a concentration or a pH never filled (any rule), and a run's own AI reading that differs now stops a
#: beamtime-wide fill reaching that run (:func:`fill_run_blocks`), as a run's own differing file reading already did.
#: 3: slice 3 (DEC-98, format 1.20.0): the held-potential environment, the folder's facility and beamline, the
#: organization from the facility and the group from the folder's PI (:data:`FOLDER_FILL_RULES`).
#: 4: slice 5a (DEC-100, format 1.22.0): an inferred reading fills as a guess (:data:`FILL_READING_INFERRED_RULE_ID`).
#: 5: slice 5c (DEC-102, format 1.24.0): answers carry over (:data:`CARRY_RULES`).
#: 6: slice 5d (DEC-103, format 1.25.0): a reading that is only a sample's own label no longer dissents
#: (:func:`bare_label_reading`), and a ``contradicts_locator`` reading dissents (:data:`CONTRADICTS_LOCATOR`).
#: 7: slice 5f (DEC-105, format 1.26.0): a reading bound to its run by the run's name fills once the counter is deduced
#: from a file sequence (:data:`NAMING_SETTLED` ``deduced``), and unit-only spellings of one value agree.
#: 8: slice 5h (DEC-106, format 1.27.0): common sense, as yellow (operando from the held potential, the one scale the
#: logbook names, the reaction kind of a held electrochemical run; ``common_sense.py``).
#: 9: slice 5i (DEC-107, format 1.28.0): anchored knowledge, yellow (:data:`FILL_KNOWLEDGE_RULE_ID`), and a run's own
#: section cited before a beamtime-wide line about the same fact (:func:`run_corroboration`).
#: 10: format 1.30.0: a reading of the electrolyte as a whole that is one plain statement is split
#: (:data:`FILL_ELECTROLYTE_SPLIT_RULE_ID`) and fills both members, and its parts are what it states in every dissent.
#: 11: format 1.31.0: the filter a disagreement's I0 count rate settles (:data:`FILL_FILTER_RATE_RULE_ID`) fills the filter
#: label, so a rule set 10 bundle is STALE where a value moves, and its next write re-derives it.
#: 12: format 1.32.0: a cycling history the run's own logbook step row words (:data:`FILL_CONDITION_LABEL_STEP_ROW_RULE_ID`)
#: fills the history label, so a rule set 11 bundle is STALE where a value moves, and its next write re-derives it.
FILL_RULE_SET = 12
#: The format a bundle STORES fills at. A 1.2.0-1.17.0 bundle (one the next save raises to this build's version) is
#: derived with fills too, so its stored states disagree with this build's: STALE, not INVALID (:func:`stale_eligibility`).
FILLS_FROM_FORMAT = "1.18.0"
#: :data:`FILL_DOMAIN_RULE_ID`: the run source types an acquisition reader gives (the engine's SPEC reader and the
#: generic SSRL XDC, XDI, MCA and XES-table readers). A headerless two-column run is NOT one: such a file may be a
#: computed or exported spectrum as well as a measurement, so it blocks the fill.
ACQUISITION_RUN_SOURCE_TYPES = frozenset({
    "spec_acquisition", "generic:ssrl_xdc_v1", "generic:xdi_v1", "generic:mca_v1", "generic:xes_tab_v1"})
#: :data:`FILL_DOMAIN_RULE_ID`: the READERS that read a beamline acquisition. The rule rests on the reader that read
#: each run's acquisition file, not on the classifier's run type: a reference pellet (``standard_or_reference``) or an
#: alignment scan (``alignment``) the SPEC reader read is a beamline measurement too (measured on a real BL15-2
#: beamtime: 90 + 3 + 1 runs, every one read by ``bl15_spec_acquisition_v1``). The headerless two-column reader
#: (``two_column_reader_v1``) is NOT one.
ACQUISITION_READER_IDS = frozenset({
    "bl15_spec_acquisition_v1", "ssrl_xdc_reader_v1", "xdi_reader_v1", "mca_reader_v1", "xes_tab_reader_v1"})
#: The one file-name reading whose meaning depends on token POSITIONS (the order of the bare numbers in a name):
#: ``bl15.filenames.bare_integer_ordinal.v1`` makes the first bare integer the legacy number and the second the
#: sample/electrode number. Every other file-name reading is recognised by its own SHAPE or word, wherever it sits
#: (``bl15/filenames.py``: "WHY NOT POSITIONAL"; ``dry``, ``NoElectrolyte`` by the medium/state lexicon, ``100mV`` by
#: its unit), so a misread counter position cannot change it. A position-read value is filled only once the naming is
#: settled (:func:`naming_check`).
POSITION_DEPENDENT_NAME_RULES = frozenset({"bl15.filenames.bare_integer_ordinal.v1"})
#: :data:`FILL_DOMAIN_RULE_ID`: source classifications that are a calculation's output. The classifier gives none
#: today (``bl15.classify``), so the rule rests on the run readers above; a classification added here blocks it.
CALCULATION_OUTPUT_SOURCE_TYPES: frozenset = frozenset()
DOMAIN_PATH = "system.domain"
DOMAIN_FILL_VALUE = "experimental"
#: :data:`FILL_PARSER_EXACT_RULE_ID` never fills these (the review's findings, adopted): the potential scale (a
#: judgment unless a file or logbook line states it, DEC-88's gate) and the control mode (``control_mode_by_run``,
#: which the questions read, counts only confirmed modes, so questions and composer stay in agreement).
PARSER_EXACT_NEVER_FILLS = frozenset({"context.electrochemistry.potential_scale", CONTROL_MODE_PATH})

#: ``SemanticCandidate.review_status`` -> the bundle's extracted state. THE ONE
#: MAPPING from the existing contract; see the contract doc's table.
REVIEW_STATUS_TO_STATE: Mapping[str, str] = {
    "sources_conflict": STATE_CONFLICTING,
    "unmapped": STATE_UNMAPPED,
    "ready": STATE_CANDIDATE_EXTRACTED,
    "needs_review": STATE_NEEDS_REVIEW,
    # A disagreement a STORED rule resolved is not a scientist's confirmation in this
    # bundle: it is shown as extracted (when it carries a sendable value) or held for
    # review. See `_extracted_state_of`.
    "resolved": STATE_NEEDS_REVIEW,
}

AUTHORITIES: Mapping[str, str] = {
    "source_evidence": (
        "What a file literally says, at a locator: sources[], every evidence[] entry's "
        "literal_value, extended_context[], data_quality_notes[], contributors[]. "
        "Never rewritten; normalisation is recorded beside the literal, not over it."
    ),
    "extraction_interpretation": (
        "What the deterministic readers, stored rules and (later) AI interpretations "
        "made of the evidence: candidates[] values, conflicts[] recommendations, "
        "ai_interpretations[]. Since 1.18.0 (DEC-96) a value a registered fill rule "
        "supports (fill.rule_id) and no scientist decided is filled: it goes into a draft "
        "as inferred, naming its rule, and the scientist reviews it at the end. Since "
        "1.19.0 (DEC-97) one of those rules rests on a stated AI reading whose quote check "
        "is stored on it and ties it to the bundle's own source bytes, and whose quote "
        "itself states the value (isaac.fill.reading_stated.v1), never an inferred reading "
        "and never a beamtime reading on a run-level or sample field. Anything else stays a "
        "suggestion; an unchecked AI interpretation alone can raise a value to "
        "needs_review and never higher."
    ),
    "scientist_confirmation": (
        "scientist_decisions[] only. The sole source of scientist_confirmed and "
        "rejected, and a decision always wins over a fill. Recorded by the local user; "
        "this build cannot verify identity, and decided_by.basis says so."
    ),
    "deterministic_schema_validation": (
        "The official ISAAC schema and validators (`isaac validate --official`, "
        "`isaac export`). They judge official RECORDS, not this bundle; "
        "validation.official_record_validation is therefore not_applicable here. This "
        "bundle is checked only against its own bundle-v1 contract."
    ),
}


# --- small helpers ---------------------------------------------------------------


@lru_cache(maxsize=1)
def bundle_schema() -> dict:
    """The bundle-v1 JSON Schema, parsed."""
    return json.loads(SCHEMA_FILE.read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def bundle_validator():
    """r6h H4: ONE compiled validator of :func:`bundle_schema` per process (its references resolved once), reused by
    every :func:`validate_bundle`: a long-running process (the local server, a test run) builds it once. The
    validation itself is unchanged: every save still checks the whole bundle against the whole schema."""
    from jsonschema import Draft202012Validator

    return Draft202012Validator(bundle_schema())


def _rule_id(rule_text: object) -> str | None:
    """``bl15.spec.epoch_to_utc_iso.v1`` out of ``"bl15.spec.epoch_to_utc_iso.v1: ..."``."""
    if not isinstance(rule_text, str) or not rule_text.strip():
        return None
    head = rule_text.split(":", 1)[0].strip()
    return head if re.fullmatch(r"[A-Za-z0-9_.\-]+", head) else None


def _reader_version(reader_id: str) -> str | None:
    match = re.search(r"_v(\d+)$", reader_id)
    return match.group(1) if match else None


_XDI_LINE1 = re.compile(r"^#[ \t]+XDI/\d+\.\d+(?:[ \t]+(?P<apps>\S.*?))?[ \t]*$")


def xdi_line1_applications(literal: object) -> list[tuple[str, str | None]]:
    """``[(name, version)]`` for each whitespace-separated ``Name/version`` token an XDI
    first line lists after ``XDI/x.y`` (XDI lets several applications sign a file)."""
    m = _XDI_LINE1.match(literal.strip()) if isinstance(literal, str) else None
    if not m or not m.group("apps"):
        return []
    out = []
    for tok in m.group("apps").split():
        name, _, version = tok.partition("/")
        if name:
            out.append((name, version or None))
    return out


def classify_processing_origin(
    applications: Sequence[tuple[str, str | None]], *, demeter_output_filetype: object, has_athena_fields: bool
) -> tuple[dict | None, dict | None]:
    """``(origin, disagreement)`` by ``isaac.processed_output.origin.v0`` — the ONE rule, used
    for a fresh import and for recognising a pre-1.2.0 bundle that still holds them as runs.

    * line 1 names, as an exact token (case ignored), an application in
      :data:`PROCESSING_APPLICATIONS` -> processed output (basis ``line_1``);
    * line 1 names only OTHER applications -> NOT a processed output, whatever the fields
      say; if ``Demeter.output_filetype`` / ``Athena.*`` fields are present the file
      disagrees with itself, and the disagreement is returned to be recorded, not resolved;
    * line 1 names nothing -> processed output only when it carries a non-empty
      ``Demeter.output_filetype`` or ``Athena.*`` fields (basis ``fields``).
    """
    filetype = demeter_output_filetype.strip() if isinstance(demeter_output_filetype, str) else ""
    named = [(n, v) for n, v in applications if n.casefold() in PROCESSING_APPLICATIONS]
    foreign = [n for n, _ in applications if n.casefold() not in PROCESSING_APPLICATIONS]
    if named:
        basis = "line_1"
    elif foreign:
        if filetype or has_athena_fields:
            return None, {
                "kind": "processing_statement_disagrees",
                "locator": "line:1",
                "detail": (
                    f"line 1 names {', '.join(foreign)}, not Athena or Demeter, but the header also "
                    "carries " + " and ".join(x for x, on in (("Demeter.output_filetype", bool(filetype)), ("Athena.* fields", has_athena_fields)) if on)
                    + "; kept as an acquisition, nothing decided"
                ),
                "severity": "note",
            }
        return None, None
    elif filetype or has_athena_fields:
        basis = "fields"
    else:
        return None, None
    return {
        "rule_id": PROCESSED_ORIGIN_RULE_ID,
        "basis": basis,
        "processed_by": named[0][0] if named else None,
        "application_version": named[0][1] if named else None,
        "line_1_applications": [f"{n}/{v}" if v else n for n, v in applications][:10],
        "names_a_processing_application": bool(named),
        "has_demeter_output_filetype": bool(filetype),
        "has_athena_fields": bool(has_athena_fields),
    }, None


def _processing_origin(scan: Mapping, line1: object) -> tuple[dict | None, dict | None]:
    """:func:`classify_processing_origin` for one file the XDI reader read (``line1`` is its
    literal first line)."""
    hints = scan.get("role_hints") if isinstance(scan.get("role_hints"), Mapping) else {}
    return classify_processing_origin(
        xdi_line1_applications(line1),
        demeter_output_filetype=hints.get("demeter_output_filetype"),
        has_athena_fields=bool(hints.get("has_athena_fields")),
    )


def engine_processing_origin() -> dict:
    """The ``processing_origin`` of a file the engine classified ``processed_spectrum`` (:data:`ENGINE_ORIGIN_RULE_ID`).
    Such a file states nothing about itself (no header), so every statement-derived field is empty or false; the
    classification itself is the source's ``classification`` in ``sources[]``, which the validator checks."""
    return {
        "rule_id": ENGINE_ORIGIN_RULE_ID,
        "basis": "engine_classification",
        "processed_by": None,
        "application_version": None,
        "line_1_applications": [],
        "names_a_processing_application": False,
        "has_demeter_output_filetype": False,
        "has_athena_fields": False,
    }


def in_merge_folder(rel: Any) -> bool:
    """True when a relative path sits under a folder named ``MERGE`` (any case): a PROPOSAL only
    (:data:`MERGE_FOLDER_NOTE_KIND`), never evidence that a file is processed."""
    parts = str(rel or "").replace("\\", "/").split("/")[:-1]
    return any(p.casefold() == MERGE_FOLDER_NAME for p in parts)


def is_average_title(literal: Any, *, widened: bool = True) -> bool:
    """True for a scan title that names the scans it was computed from (:data:`AVERAGE_TITLE_ORIGIN_RULE_ID`): an
    average of N spectra, and (1.16.0, ``bl15.classify.PROCESSED_TITLE_RULE_ID``) an arithmetic expression over named
    scans or a normalised copy of one. The engine's own test, so a SPEC-format file and a PyMca ``.mca`` are judged
    alike. ``widened=False``: the 1.13.0 test alone (``Average of N from``), for a bundle an older build imported
    (review of PR 346, C1: the 1.16.0 rule is never applied to what an older build kept)."""
    from ..bl15.classify import is_processed_scan_title

    return isinstance(literal, str) and (bool(_AVERAGE_TITLE.match(literal.strip()))
                                         or (widened and is_processed_scan_title(literal)))


def merge_folder_note(rel: str) -> dict:
    """The note on a run whose file sits in a MERGE folder while its content does not say it is processed."""
    return {
        "kind": MERGE_FOLDER_NOTE_KIND,
        "locator": None,
        "detail": ("In a MERGE folder: is this the scientists' quick merge? Its content does not say so (not a "
                   "headerless two-column spectrum, no average title), so it is kept as a run. If it is a quick merge, "
                   "reject its group (never a record); if it is a measurement, confirm it."),
        "severity": "note",
        "source_relative_path": rel,
        "scan_index": None,
    }


def average_title_processing_origin() -> dict:
    """The ``processing_origin`` of a file kept by :data:`AVERAGE_TITLE_ORIGIN_RULE_ID`: its average title is the basis
    (kept as a statement of the processed output); it names no application."""
    return {
        "rule_id": AVERAGE_TITLE_ORIGIN_RULE_ID,
        "basis": "average_title",
        "processed_by": None,
        "application_version": None,
        "line_1_applications": [],
        "names_a_processing_application": False,
        "has_demeter_output_filetype": False,
        "has_athena_fields": False,
    }


def quick_merges_apply(runs: Sequence[Mapping]) -> bool:
    """Whether :data:`ENGINE_ORIGIN_RULE_ID` applies: the runs include an engine SPEC acquisition."""
    return any(r.get("source_type") == SPEC_ACQUISITION_SOURCE_TYPE for r in runs)


def engine_processed_note(rel: str) -> dict:
    """The note on a run kept although the engine reads its file as a processed spectrum (no SPEC run beside it)."""
    return {
        "kind": ENGINE_PROCESSED_NOTE_KIND,
        "locator": None,
        "detail": ("The engine reads this file as a processed spectrum (no header; every line two numbers). This import "
                   "holds no SPEC acquisition beside it, so it is kept as a run: a scientist says whether it is a "
                   "measurement or a processed result."),
        "severity": "note",
        "source_relative_path": rel,
        "scan_index": None,
    }


def quick_merge_runs(bundle: Mapping) -> list[str]:
    """Run ids of GENERIC runs every scan of which the engine classified ``processed_spectrum``, in a bundle that also
    holds SPEC acquisition runs: what :data:`ENGINE_ORIGIN_RULE_ID` makes processed outputs. Non-empty only for a bundle
    an older build imported (a 1.11.0 import holds none: the validator refuses one)."""
    runs = bundle.get("runs") or ()
    if not quick_merges_apply(runs):
        return []
    type_of = {s.get("source_id"): (s.get("classification") or {}).get("source_type") for s in bundle.get("sources") or ()}
    return [r["run_id"] for r in runs if str(r.get("source_type") or "").startswith("generic:") and r.get("scans")
            and all(type_of.get(s.get("source_id")) == ENGINE_PROCESSED_SOURCE_TYPE for s in r["scans"])]


def average_title_runs(bundle: Mapping, *, widened: bool | None = None) -> list[str]:
    """Run ids of GENERIC runs every scan file of which states an average title (a run-scoped ``scan_title`` statement,
    :func:`is_average_title`), in a bundle that also holds SPEC acquisition runs: what
    :data:`AVERAGE_TITLE_ORIGIN_RULE_ID` makes processed outputs. Non-empty only for a bundle a build older than 1.13.0
    imported (a 1.13.0 import holds none: the validator refuses one). ``widened`` (default: the bundle was imported by
    1.16.0 or later): whether the 1.16.0 title test applies, never to what an older build imported."""
    if widened is None:
        widened = _imported_by_at_least(bundle, "1.16.0")
    runs = bundle.get("runs") or ()
    if not quick_merges_apply(runs):
        return []
    titled = {(e.get("run_id"), e.get("relative_path")) for e in bundle.get("extended_context") or ()
              if e.get("concept") == "scan_title" and is_average_title(e.get("raw_literal"), widened=widened)}
    return [r["run_id"] for r in runs if str(r.get("source_type") or "").startswith("generic:") and r.get("scans")
            and all((r["run_id"], s.get("relative_path")) in titled for s in r["scans"])]


_SCAN_LOCATOR = re.compile(r"^line (\d+) header #S \(scan (\S+)\)$")


def processed_title_runs(bundle: Mapping) -> list[str]:
    """1.16.0 (``bl15.classify.PROCESSED_TITLE_RULE_ID``): the runs of this bundle that a 1.16.0 import keeps as
    processed outputs: generic runs whose scan title only the widened test reads as computed from other scans, and SPEC
    runs whose FIRST ``#S`` title names other scans (its ``scan_command`` statement). Non-empty only for a bundle an
    older build imported; the upgrade statement names them ("re-import to keep them as processed outputs")."""
    from ..bl15.classify import is_processed_scan_title

    runs = bundle.get("runs") or ()
    if not quick_merges_apply(runs):
        return []
    generic = set(average_title_runs(bundle, widened=True)) - set(average_title_runs(bundle, widened=False))
    first: dict[str, tuple[int, str]] = {}
    for c in bundle.get("candidates") or ():
        if c.get("statement_key") != "scan_command" or not c.get("run_id"):
            continue
        for e in c.get("evidence") or ():
            m = _SCAN_LOCATOR.match(str(e.get("locator") or ""))
            if m and isinstance(e.get("literal_value"), str):
                line = int(m.group(1))
                if c["run_id"] not in first or line < first[c["run_id"]][0]:
                    first[c["run_id"]] = (line, f"{m.group(2)} {e['literal_value']}")
    engine = {rid for rid, (_, title) in first.items() if is_processed_scan_title(title)}
    return [r["run_id"] for r in runs if r["run_id"] in generic or r["run_id"] in engine]


def _imported_by_at_least(bundle: Mapping, version: str) -> bool:
    """True when a build of at least ``version`` imported this bundle: its version is that or later, and no
    ``format_upgrades`` entry raised it from an earlier one (an upgrade keeps what the older import made)."""
    at = _VERSION_ORDER.index(version)
    stored = bundle.get("format_version")
    if stored not in _VERSION_ORDER or _VERSION_ORDER.index(stored) < at:
        return False
    for u in bundle.get("format_upgrades") or ():
        frm = u.get("from_format_version")
        if frm not in _VERSION_ORDER or _VERSION_ORDER.index(frm) < at:
            return False
    return True


def _engine_origin_errors(bundle: Mapping, po: Mapping, f: Mapping, source_of: Mapping) -> list[str]:
    """What the validator can RE-DERIVE about a file kept by :data:`ENGINE_ORIGIN_RULE_ID` (review M2).

    The classification itself cannot be re-run here: ``bl15.classify`` reads the file's opening lines, and a bundle
    holds no file content (only its name, size and sha256), so the validator has nothing to classify. What it checks
    instead is everything the bundle does hold: the source exists, is classified ``processed_spectrum``, is the SAME
    file (path and sha256), and the processed output states nothing a headerless file could not (no statement, no
    header literal, no extended-context entry) — an XDI output relabelled engine-classified fails on its statements."""
    pid, rel = po.get("processed_output_id"), f.get("relative_path")
    src = source_of.get(f.get("source_id")) if f.get("source_id") is not None else None
    out = []
    if src is None or (src.get("classification") or {}).get("source_type") != ENGINE_PROCESSED_SOURCE_TYPE:
        out.append(f"consistency: processed output {pid} file {rel} is kept by {ENGINE_ORIGIN_RULE_ID} but its source is "
                   f"not classified {ENGINE_PROCESSED_SOURCE_TYPE}")
    elif src.get("relative_path") != rel or (f.get("sha256") and src.get("content_sha256") != f.get("sha256")):
        out.append(f"consistency: processed output {pid} file {rel} is not the file its source {f.get('source_id')} records")
    states = po.get("states") or {}
    if (any(states.get(k) for k in states) or (po.get("reader") or {}).get("statements_total")
            or po.get("extended_context_entry_ids")):
        out.append(f"consistency: processed output {pid} is kept by {ENGINE_ORIGIN_RULE_ID} but states something about "
                   "itself, which a headerless processed spectrum cannot")
    return out


def _average_title_origin_errors(bundle: Mapping, po: Mapping, f: Mapping, source_of: Mapping) -> list[str]:
    """What the validator re-derives about a file kept by :data:`AVERAGE_TITLE_ORIGIN_RULE_ID`: the source exists, is
    the SAME file (path and sha256), and the output keeps that file's ``scan_title`` statement, an average title."""
    pid, rel = po.get("processed_output_id"), f.get("relative_path")
    src = source_of.get(f.get("source_id")) if f.get("source_id") is not None else None
    if src is None:
        return [f"consistency: processed output {pid} file {rel} is kept by {AVERAGE_TITLE_ORIGIN_RULE_ID} but names no source"]
    if src.get("relative_path") != rel or (f.get("sha256") and src.get("content_sha256") != f.get("sha256")):
        return [f"consistency: processed output {pid} file {rel} is not the file its source {f.get('source_id')} records"]
    own = set(po.get("extended_context_entry_ids") or ())
    if not any(e.get("entry_id") in own and e.get("relative_path") == rel and e.get("concept") == "scan_title"
               and is_average_title(e.get("raw_literal")) for e in bundle.get("extended_context") or ()):
        return [f"consistency: processed output {pid} file {rel} is kept by {AVERAGE_TITLE_ORIGIN_RULE_ID} but keeps no "
                "average title from it"]
    return []


def is_quick_merge(po: Mapping) -> bool:
    """True for a processed output kept as the scientists' quick merge: every file's origin is the engine's
    classification (:data:`ENGINE_ORIGIN_RULE_ID`) or its average title (:data:`AVERAGE_TITLE_ORIGIN_RULE_ID`). Both are
    linked by legacy number and apply only beside a SPEC acquisition run."""
    files = po.get("files") or ()
    return bool(files) and all((f.get("processing_origin") or {}).get("rule_id") in (ENGINE_ORIGIN_RULE_ID, AVERAGE_TITLE_ORIGIN_RULE_ID)
                               for f in files)


def is_engine_classified(po: Mapping) -> bool:
    """True for a processed output kept by :data:`ENGINE_ORIGIN_RULE_ID` (every file's origin says so)."""
    files = po.get("files") or ()
    return bool(files) and all((f.get("processing_origin") or {}).get("rule_id") == ENGINE_ORIGIN_RULE_ID for f in files)


def legacy_processed_runs(bundle: Mapping) -> list[str]:
    """Run ids of a PRE-1.2.0 bundle (no ``processed_outputs`` section) that are XDI files
    whose own header, by :func:`classify_processing_origin`, makes them the scientists'
    processed outputs — read back from the run's recorded statements. Empty for 1.2.0+."""
    if "processed_outputs" in bundle:
        return []
    xdi_runs = {r["run_id"] for r in bundle.get("runs") or () if r.get("source_type") == "generic:xdi_v1"}
    if not xdi_runs:
        return []
    per_file: dict[tuple[str, Any], dict] = {}
    for e in bundle.get("extended_context") or ():
        if e.get("run_id") not in xdi_runs:
            continue
        f = per_file.setdefault((e["run_id"], e.get("relative_path")), {"line1": None, "filetype": None, "athena": False})
        concept = str(e.get("concept") or "")
        if concept == "xdi_version":
            f["line1"] = e.get("raw_literal")
        elif concept == "Demeter.output_filetype":
            f["filetype"] = e.get("raw_literal")
        elif concept.startswith("Athena."):
            f["athena"] = True
    hits = []
    for (run_id, _), f in per_file.items():
        origin, _ = classify_processing_origin(
            xdi_line1_applications(f["line1"]), demeter_output_filetype=f["filetype"], has_athena_fields=f["athena"]
        )
        if origin and run_id not in hits:
            hits.append(run_id)
    return hits


def legacy_refusal(bundle: Mapping) -> str | None:
    """Why grouping or composing records must refuse this bundle, or ``None``."""
    hits = legacy_processed_runs(bundle)
    if not hits:
        return None
    return (
        f"This bundle (format {bundle.get('format_version')}) holds {len(hits)} of the scientists' own "
        "processed outputs (Athena/Demeter XDI) as runs, so grouping would make record groups of "
        "processed files. Re-import the folder with this build (`isaac import <folder> --out <new dir>`) "
        "to separate the scientists' processed outputs; nothing was written."
    )


def _scan_numbers(run: Mapping) -> tuple[set[int], str]:
    """The scan numbers a run HAS: its scans' own ``scan_index`` values when any is stated,
    else ``1..scan_count`` (basis named, so a reader sees which)."""
    stated = {s["scan_index"] for s in run.get("scans") or () if isinstance(s.get("scan_index"), int) and not isinstance(s.get("scan_index"), bool)}
    if stated:
        return stated, "scan_indices"
    return set(range(1, int(run.get("scan_count") or 0) + 1)), "scan_count"


#: ``input_scan_numbers``'s basis when the run states no scan index: each scan's number is read from its file name
#: (``<stem>_004.txt`` is scan 4), never counted from its place in the list (c11-r).
SCAN_NUMBERS_FROM_FILE_NAME = "file_name"
#: ``SYN_004.txt`` -> 4: the number before a file name's extension (``bl15.relate``'s rule: read, never by position).
_FILE_SCAN_NUMBER = re.compile(r"_(\d+)\.[^./]+\Z")


def file_scan_number(relative_path: Any) -> int | None:
    """The scan number a scan file's name states (``.../SYN_dir/SYN_004.txt`` -> 4), else ``None``."""
    name = PurePosixPath(str(relative_path or "").replace("\\", "/")).name
    m = _FILE_SCAN_NUMBER.search(name)
    return int(m.group(1)) if m else None


def input_scan_numbers(inputs: Sequence[Mapping], run_of: Mapping[Any, Any] | None = None) -> tuple[list[int | None], str | None]:
    """``(the scan number of each of a processing result's inputs, basis)``, in order.

    An input's own ``scan`` (the run's ``scan_index``) when ANY input states one (basis ``"stated"``; an input that
    states none stays ``None``: its number is not known). When none does — a run kept as one file per scan
    (``<stem>_dir/<stem>_004.txt``) — each scan's number is READ FROM ITS FILE NAME (basis
    :data:`SCAN_NUMBERS_FROM_FILE_NAME`), never counted from its place in the list: files 001, 002, 004 are scans
    1, 2, 4, and an unpadded ``S_10`` sorted before ``S_2`` is still scan 10. When any input's name states no
    number, or two inputs of one run (``run_of``: ``source_id`` -> run) state the same one, NO number is known
    (every entry ``None``, basis ``None``): a caller then says nothing about which scans were merged.
    ``(.., None)`` for no input."""
    if not inputs:
        return [], None
    stated = [i.get("scan") if isinstance(i.get("scan"), int) and not isinstance(i.get("scan"), bool) else None
              for i in inputs]
    if any(n is not None for n in stated):
        return stated, "stated"
    seen: set[tuple[Any, int]] = set()
    out: list[int | None] = []
    for i in inputs:
        n = file_scan_number(i.get("relative_path"))
        key = ((run_of or {}).get(i.get("source_id")), n)
        if n is None or key in seen:
            return [None] * len(inputs), None
        seen.add(key)
        out.append(n)
    return out, SCAN_NUMBERS_FROM_FILE_NAME


def all_scan_numbers_known(numbers: Sequence[int | None]) -> bool:
    """True only when every input's scan number is known (:func:`input_scan_numbers`): the one rule under which a
    scan may be said merged, not merged, or absent."""
    return bool(numbers) and all(n is not None for n in numbers)


# --- scans kept inside the SPEC file itself (r5d H1) ---------------------------------------------
#
# The engine takes a SPEC run's scans from its `<stem>_dir/` folder of one-scan exports. Some runs have
# no such folder: their scans exist only as `#S` blocks of the SPEC acquisition file. Such a run's scans
# are then those blocks: each energy scan (`gscan`, the command `bl15.spec.gscan_grid` reads as an energy
# grid) with at least one data row and a `#S` number used once in the file, listed as
# `{relative_path: <the SPEC file>, scan_index: <its #S number>}`. Every other block is named and left out.

# The splitter (`spec_file_scans`, the rule id, the energy-scan commands, the exported-copy test and the
# source-type gate) lives in ONE module, `isaac_api.spec_file_scans`, so this rule and the HERFD selector's
# inputs (`historical_import`) split a SPEC file into the same scans. Imported at the top of this module.


def _spec_file_scan_rows(root: Path | None, row: Mapping | None) -> tuple[tuple[list[int], list[dict]] | None, str | None]:
    """``((scan numbers, left out), None)`` for the SPEC file the walk listed as ``row``, or ``(None, why)``.

    Read through the engine's own reader (``bl15.archive.read_source_text``), so a folder, a ZIP with or without
    its "compress this folder" wrapper, and a ZIP inside the folder are read exactly as the walk read them, with
    its refusals and its sha256 check."""
    if root is None or not row:
        return None, "the imported folder or ZIP was not given to this build"
    from ..bl15 import archive
    from ..bl15.inventory import ArchiveInventory, SourceRecord

    try:
        record = SourceRecord(archive_path=row["archive_path"], basename=row.get("basename") or "",
                              extension=row.get("extension") or "", size_bytes=int(row.get("size_bytes") or 0),
                              content_sha256=str(row.get("content_sha256") or ""), parent_dir=row.get("parent_dir") or "",
                              depth=int(row.get("depth") or 0))
        text, refusal = archive.read_source_text(ArchiveInventory(root_label="", entries=(record,)), record.archive_path,
                                                 source_root=root)
    except Exception as exc:  # never let one unreadable file stop the import
        return None, f"it could not be read ({type(exc).__name__})"
    if text is None:
        return None, f"it could not be read as the walk read it ({refusal})"
    return spec_file_scans(text), None


def _spec_file_title(root: Path | None, row: Mapping | None) -> tuple[int, str] | None:
    """``(line number, title)`` of the FIRST ``#S`` line of the file the walk listed as ``row`` (the text after
    ``#S``), read as :func:`_spec_file_scan_rows` reads, or ``None``."""
    if root is None or not row:
        return None
    from ..bl15 import archive
    from ..bl15.inventory import ArchiveInventory, SourceRecord

    try:
        record = SourceRecord(archive_path=row["archive_path"], basename=row.get("basename") or "",
                              extension=row.get("extension") or "", size_bytes=int(row.get("size_bytes") or 0),
                              content_sha256=str(row.get("content_sha256") or ""), parent_dir=row.get("parent_dir") or "",
                              depth=int(row.get("depth") or 0))
        text, _refusal = archive.read_source_text(ArchiveInventory(root_label="", entries=(record,)), record.archive_path,
                                                  source_root=root)
    except Exception:  # never let one unreadable file stop the import
        return None
    for number, line in enumerate((text or "").splitlines()[:200], start=1):
        if line.startswith("#S ") or line.startswith("#S\t"):
            return number, line[2:].strip()[:MAX_STRING_CHARS]
    return None


#: 1.20.0: how many of the shared readme's first lines the import looks at, and keeps at most, for
#: ``experiment.beamtime_header_lines`` (:func:`_readme_header_lines`)
README_HEADER_SCAN_LINES = 20
README_HEADER_MAX_LINES = 8
#: a readme line kept: a comment line (``# 2031-01_Surname``, the real readmes' first line, which the readme reader
#: assigns no concept), or a line that labels the PI, the group or the users
_README_HEADER_LINE = re.compile(r"^\s*#|^\s*(?:pi|principal investigator|group|users?|proposal)"
                                 r"(?:\s*[:=]|\s+[-\u2013\u2014]\s|(?-i:[-\u2013\u2014](?=[A-Z])))"
                                 r"|^\s*\d{4}-\d{2}_[^\s/\\]+\s*$", re.IGNORECASE)


def _readme_header_lines(root: Path | None, manifest: Sequence[Mapping], sid_of: Mapping) -> list[dict] | None:
    """1.20.0 (:data:`FILL_GROUP_RULE_ID`): ``experiment.beamtime_header_lines`` — the header lines of the archive's
    shared readme (``shared_readme``) among its first :data:`README_HEADER_SCAN_LINES` lines, each with its source,
    path and line, at most :data:`README_HEADER_MAX_LINES`. The readme reader assigns them no concept (a date and a
    name read out of ``# 2025-04_SYNPI`` would be a guess about which is which), so they are kept as literals only, for
    the group rule to check the folder's PI against. ``None`` without ``root`` (nothing was read)."""
    if root is None:
        return None
    from ..bl15 import archive
    from ..bl15.inventory import ArchiveInventory, SourceRecord

    out: list[dict] = []
    for row in manifest:
        if row.get("source_type") != "shared_readme":
            continue
        try:
            record = SourceRecord(archive_path=row["archive_path"], basename=row.get("basename") or "",
                                  extension=row.get("extension") or "", size_bytes=int(row.get("size_bytes") or 0),
                                  content_sha256=str(row.get("content_sha256") or ""),
                                  parent_dir=row.get("parent_dir") or "", depth=int(row.get("depth") or 0))
            text, _refusal = archive.read_source_text(ArchiveInventory(root_label="", entries=(record,)),
                                                      record.archive_path, source_root=root)
        except Exception:  # never let one unreadable file stop the import
            continue
        for number, line in enumerate((text or "").lstrip("\ufeff").splitlines()[:README_HEADER_SCAN_LINES], start=1):
            if line.strip() and _README_HEADER_LINE.match(line) and len(out) < README_HEADER_MAX_LINES:
                out.append({"source_id": sid_of.get(row["archive_path"]), "relative_path": _safe_relative(row["archive_path"]),
                            "locator": f"line {number}", "literal": line.strip()[:500]})
    return out


#: 1.27.0 (slice 5h, DEC-106; review I5): every reference-electrode name a beamtime's notes may use, each with the scale it
#: names (the field's own spelling where the field has it: NHE is a scale the field cannot take, and still a scale named),
#: case-insensitive except the bare SHE ("she" in a sentence is no electrode); "vs reference" names none
REFERENCE_NAMES: tuple[tuple[re.Pattern, str], ...] = (
    (re.compile(r"(?i)\breversible\s+hydrogen\s+electrode\b|(?<![A-Za-z/])rhe(?![A-Za-z])"), "RHE"),
    (re.compile(r"(?i)\bnormal\s+hydrogen\s+electrode\b|(?<![A-Za-z/])nhe(?![A-Za-z])"), "NHE"),
    (re.compile(r"(?i:\bstandard\s+hydrogen\s+electrode\b)|(?<![A-Za-z/])SHE(?![A-Za-z])"), "SHE"),
    (re.compile(r"(?i)(?<![A-Za-z])ag\s*[/|]\s*agcl(?![A-Za-z])|\bsilver[\s/|-]+silver\s+chloride\b"), "Ag/AgCl"),
    (re.compile(r"(?i)(?<![A-Za-z/])sce(?![A-Za-z])|\bcalomel\b"), "SCE"),
    (re.compile(r"(?i)(?<![A-Za-z/])mse(?![A-Za-z])|(?<![A-Za-z])hg\s*[/|]\s*hg2?so4(?![A-Za-z])"
                r"|\bmercur\w*\s+(?:\(I\)\s+)?sulfate\b"), "Hg/HgSO4"),
    (re.compile(r"(?i)(?<![A-Za-z])hg\s*[/|]\s*hgo(?![A-Za-z])|\bmercur\w*\s+oxide\b"), "Hg/HgO"),
)
VS_REFERENCE = re.compile(r"(?i)\bvs\.?\s+(?:the\s+)?reference\b")
MAX_REFERENCE_LINES = 500
MAX_LOGBOOK_FILE_ROWS = 5000
#: 1.32.0: the most procedure and notes cells one ``logbook_step_rows`` row keeps
MAX_STEP_ROW_CELLS = 20
#: 1.28.0: the most logbooks, and sample headings per logbook, ``experiment.logbook_sections`` keeps
MAX_LOGBOOK_SECTION_FILES, MAX_LOGBOOK_SECTIONS = 50, 2000
#: 1.30.0: the longest heading text ``logbook_sections[].headings`` keeps
MAX_HEADING_TEXT = 200


def reference_scales(text: Any) -> set[str]:
    """The scales a line names (:data:`REFERENCE_NAMES`), ``set()`` for none ("vs reference" names none)."""
    return {scale for rx, scale in REFERENCE_NAMES if rx.search(str(text or ""))}


def _logbook_lines(root: Path | None, manifest: Sequence[Mapping], sid_of: Mapping) -> tuple[list[dict] | None, ...]:
    """1.27.0 (:data:`FILL_SCALE_RULE_ID`, :data:`CONDITION_WEIGHT_RULE_ID`): two experiment sections read from the
    beamtime's own logbook (``beamtime_notes``) and shared readme, so the common-sense rules need no reading pass:

    * ``potential_reference_lines``: every line that names a potential reference (:data:`REFERENCE_NAMES`, or "vs
      reference"), with its source, path, line, the line as written, the scale it names (``None`` for none or several)
      and the File Number rows of its ``Sample N`` section (``None`` before any section, or in the readme);
    * ``logbook_file_rows``: every row of a ``Step / File Number / E-chem Procedure / Notes`` table that names a file
      number, with the row's procedure and notes cells as written (review I6: "after 1500 mV cycling" in a row).

    * 1.28.0 ``logbook_sections``: per logbook, the lines its ``Sample N`` headings are on, so a reading whose quote
      sits before the first heading (a protocol or general part) is known to be about the whole beamtime even when it
      was scoped to runs (:func:`run_corroboration`); 1.30.0 each heading's text too (``headings``), so a section is
      known by the sample it names (:func:`own_section_reading`).
    * 1.32.0 ``logbook_step_rows``: every row of such a table with a ``Step`` number, a File Number or not, with the
      line of its Step cell, its file number (``None`` for an empty cell) and its procedure and notes cells as written,
      so a run whose file name carries the step (``step05``) is known by its own section's row
      (``labels.history_by_step_row``, :data:`FILL_CONDITION_LABEL_STEP_ROW_RULE_ID`).

    ``(None, None, None, None)`` without ``root`` (nothing was read)."""
    if root is None:
        return None, None, None, None
    from ..bl15 import archive
    from ..bl15 import notes as N
    from ..bl15.inventory import ArchiveInventory, SourceRecord

    out: list[dict] = []
    file_rows: list[dict] = []
    step_rows: list[dict] = []  # 1.32.0: every Step row, a File Number or not (logbook_step_rows)
    sections: list[dict] = []  # 1.28.0: where each logbook's sample sections start (logbook_sections)
    for row in manifest:
        kind = row.get("source_type")
        if kind not in ("beamtime_notes", "shared_readme"):
            continue
        try:
            record = SourceRecord(archive_path=row["archive_path"], basename=row.get("basename") or "",
                                  extension=row.get("extension") or "", size_bytes=int(row.get("size_bytes") or 0),
                                  content_sha256=str(row.get("content_sha256") or ""),
                                  parent_dir=row.get("parent_dir") or "", depth=int(row.get("depth") or 0))
            text, _refusal = archive.read_source_text(ArchiveInventory(root_label="", entries=(record,)),
                                                      record.archive_path, source_root=root)
            lines = (text or "").lstrip("\ufeff").splitlines()
            rows: list[tuple[int, int]] = []
            cells: dict[tuple[int, int], dict] = {}
            if kind == "beamtime_notes" and text:
                for e in N.read_beamtime_notes(record, text).evidence:
                    loc = str(e.locator or "")
                    m = re.match(r"line (\d+)", loc)
                    tr = re.search(r"table (\d+) row (\d+)", loc)
                    if e.concept == "note_file_number_row" and m and isinstance(e.normalized_value, int):
                        rows.append((int(m.group(1)), int(e.normalized_value)))
                    if tr:
                        cell = cells.setdefault((int(tr.group(1)), int(tr.group(2))), {"parts": []})
                        if (e.concept == "step_number" and isinstance(e.normalized_value, int)
                                and not isinstance(e.normalized_value, bool) and "column `Step`" in loc and m):
                            cell["step"], cell["step_line"] = int(e.normalized_value), int(m.group(1))
                        elif e.concept == "note_file_number_row" and isinstance(e.normalized_value, int):
                            cell["file_number"] = int(e.normalized_value)
                            cell["line"] = int(m.group(1)) if m else None
                        elif e.concept in ("echem_procedure", "quality_note") and isinstance(e.raw_literal, str):
                            cell["parts"].append(e.raw_literal.strip())
                            # 1.32.0: each cell with the line it is on, so a step row's quote is the cell as written
                            cell.setdefault("cells", []).append({"line": int(m.group(1)) if m else None,
                                                                 "text": e.raw_literal.strip()[:1000]})
        except Exception:  # never let one unreadable file stop the import
            continue
        for (t, r), cell in sorted(cells.items()):
            if "file_number" in cell and len(file_rows) < MAX_LOGBOOK_FILE_ROWS:
                file_rows.append({"source_id": sid_of.get(row["archive_path"]),
                                  "relative_path": _safe_relative(row["archive_path"]),
                                  "locator": f"table {t} row {r}", "file_number": cell["file_number"],
                                  "text": " ".join(dict.fromkeys(cell["parts"]))[:1000]})
            if "step" in cell and kind == "beamtime_notes" and len(step_rows) < MAX_LOGBOOK_FILE_ROWS:
                step_rows.append({"source_id": sid_of.get(row["archive_path"]),
                                  "relative_path": _safe_relative(row["archive_path"]),
                                  "locator": f"table {t} row {r}", "step": cell["step"], "line": cell["step_line"],
                                  "file_number": cell.get("file_number"),
                                  "text": " ".join(dict.fromkeys(cell["parts"]))[:1000],
                                  "cells": list({json.dumps(c, sort_keys=True): c
                                                 for c in cell.get("cells") or ()}.values())[:MAX_STEP_ROW_CELLS]})
        headings = [n for n, line in enumerate(lines, start=1) if N._SAMPLE_HEADING.match(line.strip())]
        if kind == "beamtime_notes" and len(sections) < MAX_LOGBOOK_SECTION_FILES:
            sections.append({"source_id": sid_of.get(row["archive_path"]),
                             "relative_path": _safe_relative(row["archive_path"]),
                             "heading_lines": headings[:MAX_LOGBOOK_SECTIONS],
                             # 1.30.0 (review I3): each heading as written, so a section is known by the sample it names
                             "headings": [{"line": n, "text": lines[n - 1].strip()[:MAX_HEADING_TEXT]}
                                          for n in headings[:MAX_LOGBOOK_SECTIONS]]})
        for number, line in enumerate(lines, start=1):
            scales = sorted(reference_scales(line))
            if (not scales and not VS_REFERENCE.search(line)) or len(out) >= MAX_REFERENCE_LINES:
                continue
            start = max((h for h in headings if h <= number), default=None)
            end = min((h for h in headings if h > number), default=10 ** 9)
            numbers = (sorted({v for at, v in rows if start <= at < end}) if start is not None and kind == "beamtime_notes"
                       else None)
            out.append({"source_id": sid_of.get(row["archive_path"]), "relative_path": _safe_relative(row["archive_path"]),
                        "locator": f"line {number}", "literal": line.strip()[:500],
                        "scale": scales[0] if len(scales) == 1 else None, "file_numbers": numbers})
    return out, file_rows, sections, step_rows


def _titled_processed_output(row: Mapping, sid_of: Mapping, title: tuple[int, str]) -> tuple[dict, dict]:
    """The processed output (and its one ``scan_title`` statement) of a SPEC-format file the engine classified as a
    processed spectrum by its scan title (:func:`_spec_file_title`)."""
    rel = row["archive_path"]
    key = f"spec_title:{rel}"
    po_id = "po-" + hashlib.sha256(f"processed:{key}".encode("utf-8")).hexdigest()[:16]
    basename = str(row.get("basename") or PurePosixPath(rel).name)
    ext = str(row.get("extension") or "")
    stem = basename[: -(len(ext) + 1)] if ext and basename.endswith("." + ext) else basename
    entry = {
        "entry_id": f"{key}#p0", "concept": "scan_title", "raw_literal": title[1], "source_id": sid_of.get(rel),
        "relative_path": _safe_relative(rel), "locator": f"line:{title[0]}", "normalized_value": None, "unit": None,
        "normalization_rule_id": None, "parser_id": "bl15_content_led_classifier_v1", "scope": "processed_output",
        "official_path": None, "value_state": STATE_SOURCE_RECORDED, "is_official_field_value": False, "run_id": None,
        "processed_output_id": po_id,
    }
    po = {
        "processed_output_id": po_id, "output_key": key, "label": stem,
        "directory": str(row.get("parent_dir") or ""), "role": "reference_result", "is_acquisition": False,
        "becomes_a_record": False,
        "statement": ("The scientists' own processed spectrum in SPEC format, as its scan title states: it names the "
                      "scans it was computed from (an average, a sum or a normalised copy), not a command. A rough "
                      "reference result and evidence: never a run, never a record group, never preferred for a record."),
        "reader": {"reader_id": "bl15_content_led_classifier_v1", "profile": "spec_scan_title",
                   "profile_version": None, "statements_total": 1, "statements_kept": 1},
        "files": [{
            "source_id": sid_of.get(rel), "relative_path": rel, "sha256": row.get("content_sha256"),
            "size_bytes": row.get("size_bytes"), "extension": ext, "columns": [], "points": None,
            "processing_origin": average_title_processing_origin(),
        }],
        "states": {"processed_by": [], "element_symbol": [], "element_edge": [], "demeter_output_filetype": []},
        "anomalies": [], "extended_context_entry_ids": [entry["entry_id"]], "proposed_links": [], "link_note": None,
        "value_state": STATE_SOURCE_RECORDED,
    }
    return po, entry


def _scan_dir_present_empty(root: Path | None, acquisition_path: str, stem: str) -> bool:
    """True only when the run's `<stem>_dir` folder is SEEN and holds no file but OS metadata files.

    Read the same way in a folder and a ZIP: anything below the folder counts, at any depth, so a `_dir` holding
    only empty subfolders and OS metadata files (``.DS_Store``, ``__MACOSX/``) is empty in both. A folder import is
    looked at directly (symlinks are not followed, and one counts as content); a ZIP by its member names,
    re-deriving the "compress this folder" wrapper the walk strips, and the folder is seen there when a directory
    entry or any member lies under it. A ZIP with no member under it, a ZIP inside the folder, or anything that
    cannot be looked at answers False: the folder was not seen, so nothing is said about it."""
    if root is None or not isinstance(acquisition_path, str) or "!/" in acquisition_path:
        return False
    import os
    import zipfile

    from ..bl15 import archive
    from ..bl15.relate import SCAN_DIR_SUFFIX

    parent = acquisition_path.rsplit("/", 1)[0] if "/" in acquisition_path else ""
    dir_rel = f"{parent + '/' if parent else ''}{stem}{SCAN_DIR_SUFFIX}"
    try:
        root = Path(root)
        if root.is_dir():
            folder = root / dir_rel
            if folder.is_symlink() or not folder.is_dir():
                return False
            for here, dirs, files in os.walk(folder, followlinks=False):
                rel = Path(here).relative_to(folder).as_posix()
                for name in files + [d for d in dirs if (Path(here) / d).is_symlink()]:
                    if not archive.is_os_metadata(f"{rel}/{name}"):
                        return False
            return True
        with zipfile.ZipFile(root) as zf:
            infos = zf.infolist()
    except Exception:  # never let a look at a folder stop the import
        return False
    files = [i.filename for i in infos if not i.is_dir() and not archive.is_os_metadata(i.filename)]
    prefix = archive.common_root_prefix(files)
    wanted = f"{prefix}/{dir_rel}/" if prefix else f"{dir_rel}/"
    under = [i for i in infos if i.filename.startswith(wanted)]
    if not under:
        return False
    return not any(not i.is_dir() and not archive.is_os_metadata(i.filename) for i in under)


def spec_file_scans_statement(numbers: Sequence[int], left_out: Sequence[Mapping], why: str | None = None, *,
                              scan_dir_empty: bool = False) -> str:
    """What :data:`SPEC_FILE_SCANS_RULE_ID` did for one run, in words (``why``: its SPEC file was not read;
    ``scan_dir_empty``: its `<stem>_dir` folder exists and is empty)."""
    lead = ("Its `<stem>_dir` folder exists but holds no scan file"
            if scan_dir_empty else "No scan file was found in a `<stem>_dir` folder")
    if why:
        return f"{lead}, and its SPEC file was not read for its own scans: {why}."
    said = (f"{lead}, so this run's scans are the {len(numbers)} energy "
            f"scan(s) inside its SPEC file: #S {', '.join(str(n) for n in numbers)}.") if numbers else (
            f"{lead}, and its SPEC file holds no energy scan with data rows.")
    if left_out:
        said += " Left out: " + "; ".join(f"#S {x['scan']} ({x['why']})" for x in left_out[:20]) + (
            f"; and {len(left_out) - 20} more" if len(left_out) > 20 else "") + "."
    return said


def _selection_numbers(sel: str) -> set[int] | None:
    """``"7"`` -> {7}; ``"1-5"`` -> {1..5}; a reversed or oversized range -> ``None``."""
    a, _, b = sel.partition("-")
    lo, hi = int(a), int(b) if b else int(a)
    if hi < lo or hi - lo > 10_000:
        return None
    return set(range(lo, hi + 1))


#: 1.16.0: a quick merge or average whose scan title NAMES the scans it was computed from (``A 3.1 X + A 1.1 X``,
#: ``Average of 8 from A 1.1 X to A 8.1 X``: ``bl15.classify.processed_title_scans``) is linked to the ONE run with
#: scans whose stem is that name and which has every scan named (its scan indices, else 1..scan_count). Content,
#: never a folder or a file name; tried before :data:`LEGACY_LINK_RULE_ID`, which applies when the title names none.
TITLE_LINK_RULE_ID = "isaac.processed_output.link_by_title_scans.v0"


def processed_titles(entries: Iterable[Mapping]) -> dict[str, list[str]]:
    """``{processed_output_id: [scan titles]}`` from the outputs' own ``scan_title`` statements (extended context)."""
    out: dict[str, list[str]] = {}
    for e in entries:
        if e.get("processed_output_id") and e.get("concept") == "scan_title" and isinstance(e.get("raw_literal"), str):
            out.setdefault(e["processed_output_id"], []).append(e["raw_literal"])
    return out


def _link_by_title_scans(po: dict, runs: Sequence[Mapping], titles: Sequence[str]) -> bool:
    """:data:`TITLE_LINK_RULE_ID` for ONE output, in place: ``True`` when its titles name scans (the rule decided,
    linked or not), ``False`` when they name none (another rule decides)."""
    from ..bl15.classify import processed_title_scans

    named = [t for title in titles for t in processed_title_scans(title)]
    stems = list(dict.fromkeys(name for name, _ in named))
    if not named or (len(stems) == 1 and not any(r.get("stem") == stems[0] for r in runs)):
        return False  # it names no scan, or a file that is no run here (renamed since): the legacy rule decides
    po["proposed_links"] = []
    po["link_note"] = None
    wanted = sorted({n for _, n in named})
    literal = ",".join(str(n) for n in wanted)
    if len(stems) > 1:
        hits = [r for r in runs if r.get("stem") in stems]
        po["link_note"] = {
            "code": "spans_several_runs", "match": "title_scans", "run_keys": sorted(r["run_key"] for r in hits)[:20],
            "detail": f"Its scan title combines scans of {len(stems)} files ({', '.join(stems[:4])}), so none is linked.",
        }
        return True
    same = [r for r in runs if r.get("stem") == stems[0]]
    fitting = []
    for r in same:
        have, why = _scan_numbers(r)
        if r.get("run_candidate") and int(r.get("scan_count") or 0) > 0 and set(wanted) <= have:
            fitting.append((r, why))
    if len(fitting) == 1:
        run, why = fitting[0]
        po["proposed_links"].append({
            "rule_id": TITLE_LINK_RULE_ID, "status": "proposed", "match": "title_scans",
            "scan_selection_literal": literal, "scan_selection_basis": why,
            "assumption": (f"its scan title names scans {literal} of {stems[0]}"
                           + (f"; the run states no scan index, so its {int(run.get('scan_count') or 0)} scans are taken "
                              f"to be numbered 1..{int(run.get('scan_count') or 0)}" if why == "scan_count" else "")),
            "run_id": run["run_id"], "run_key": run["run_key"], "run_stem": run["stem"], "group_id": None,
        })
    elif len(fitting) > 1:
        po["link_note"] = {
            "code": "ambiguous", "match": "title_scans", "run_keys": sorted(r["run_key"] for r, _ in fitting)[:20],
            "detail": f"{len(fitting)} runs are named {stems[0]} and have scans {literal}; none is chosen.",
        }
    else:
        po["link_note"] = {
            "code": "no_run_named_like_it", "match": "title_scans", "run_keys": sorted(r["run_key"] for r in same)[:20],
            "detail": (f"Its scan title names scans {literal} of {stems[0]}, and no run with scans is named so and has "
                       "them all; it stays unlinked."),
        }
    return True


def propose_processed_links(processed_outputs: Sequence[dict], runs: Sequence[Mapping],
                            context: Iterable[Mapping] = ()) -> None:
    """Fill each processed output's ``proposed_links`` / ``link_note`` in place by
    :data:`LINK_RULE_ID`. Deterministic; proposes only; never touches a run or a group.
    The validator re-runs this over the stored runs and refuses a bundle that disagrees.
    ``context``: the extended-context entries, whose ``scan_title`` statements :data:`TITLE_LINK_RULE_ID` reads."""
    titles = processed_titles(context)
    named: dict[str, list[Mapping]] = {}
    for r in runs:
        if isinstance(r.get("stem"), str):
            named.setdefault(r["stem"], []).append(r)

    def with_scans(rs):
        return [r for r in rs if r.get("run_candidate") and int(r.get("scan_count") or 0) > 0]

    for po in processed_outputs:
        if is_quick_merge(po):
            # 1.11.0: an output the ENGINE classified is linked by its legacy number, never by its stem (1.13.0: and one
            # kept by its MERGE folder); 1.16.0: by the scans its own title names first
            if not _link_by_title_scans(po, runs, titles.get(po.get("processed_output_id")) or ()):
                _link_by_legacy_number(po, runs)
            continue
        stem = po["label"]
        po["proposed_links"] = []
        po["link_note"] = None
        match, suffix, basis, hits = None, None, None, []
        if stem in named:
            # ANY run carrying this exact name (zero-scan included) blocks the suffix rule
            match, hits = "exact", with_scans(named[stem])
            if not hits:
                po["link_note"] = {
                    "code": "exact_name_run_has_no_scans",
                    "match": "exact",
                    "run_keys": sorted(r["run_key"] for r in named[stem])[:20],
                    "detail": "A run has exactly this name but no scan, so nothing is linked.",
                }
                continue
        else:
            m = _SCAN_SELECTION_SUFFIX.match(stem)
            base_runs = with_scans(named.get(m.group("base"), [])) if m else []
            wanted = _selection_numbers(m.group("sel")) if m else None
            if base_runs and wanted:
                fitting = []
                for r in base_runs:
                    have, why = _scan_numbers(r)
                    if wanted <= have:
                        fitting.append((r, why))
                if fitting:
                    match, suffix, hits = "scan_selection_suffix", m.group("sel"), [r for r, _ in fitting]
                    basis = fitting[0][1] if len(fitting) == 1 else None
        if len(hits) == 1:
            run = hits[0]
            po["proposed_links"].append(
                {
                    "rule_id": LINK_RULE_ID,
                    "status": "proposed",
                    "match": match,
                    "scan_selection_literal": suffix,
                    "scan_selection_basis": basis,
                    # stated, never hidden: a run that states no scan index is taken to
                    # number its scans 1..scan_count
                    "assumption": (
                        f"the run states no scan index; its {int(run.get('scan_count') or 0)} scans are taken to be numbered 1..{int(run.get('scan_count') or 0)}"
                        if basis == "scan_count" else None
                    ),
                    "run_id": run["run_id"],
                    "run_key": run["run_key"],
                    "run_stem": run["stem"],
                    "group_id": None,  # derived from record_groups[] by apply_derivations
                }
            )
        elif len(hits) > 1:
            po["link_note"] = {
                "code": "ambiguous",
                "match": match,
                "run_keys": sorted(r["run_key"] for r in hits)[:20],
                "detail": f"{len(hits)} runs fit the name this output points to; none is chosen.",
            }
        else:
            po["link_note"] = {
                "code": "no_run_named_like_it",
                "match": None,
                "run_keys": [],
                "detail": (
                    "No run's name equals this output's name, or equals it minus a trailing "
                    "scan selection whose every number is a scan that run has; it stays unlinked."
                ),
            }


def _leading_numbers(name: object) -> list[str]:
    """The whole-number tokens a name STARTS with, as written (``04_01_ZZ3_x`` -> ["04", "01"]; ``IrO2_x`` -> [])."""
    out = []
    for tok in str(name or "").split("_"):
        if not _WHOLE_NUMBER.match(tok):
            break
        out.append(tok)
    return out


def _run_electrode(run: Mapping) -> str | None:
    """A run's electrode number: its stem's SECOND token when the stem starts with two whole numbers, else ``None``."""
    toks = str(run.get("stem") or "").split("_")
    return toks[1] if len(toks) > 1 and _WHOLE_NUMBER.match(toks[0]) and _WHOLE_NUMBER.match(toks[1]) else None


def _same_number(a: str | None, b: str | None) -> bool:
    return (a is None and b is None) or (a is not None and b is not None and int(a) == int(b))


def _rest_differs(output_name: str, run_stem: str) -> tuple[list[str], list[str]]:
    """The words after the leading numbers that only the output has, and only the run has (order kept)."""
    a = str(output_name).split("_")[len(_leading_numbers(output_name)):]
    b = str(run_stem).split("_")[len(_leading_numbers(run_stem)):]
    return [t for t in a if t and t not in b], [t for t in b if t and t not in a]


def _shared_words(output_name: str, run_stem: str) -> list[str]:
    """The words after the leading numbers that both names carry (order of the output's name)."""
    a = str(output_name).split("_")[len(_leading_numbers(output_name)):]
    b = set(str(run_stem).split("_")[len(_leading_numbers(run_stem)):])
    return [t for t in dict.fromkeys(a) if t and t in b]


def _link_by_legacy_number(po: dict, runs: Sequence[Mapping]) -> None:
    """:data:`LEGACY_LINK_RULE_ID` for ONE engine-classified processed output, in place. Proposes only."""
    name = str(po["label"])
    po["proposed_links"] = []
    po["link_note"] = None
    lead = _leading_numbers(name)
    if not lead:
        po["link_note"] = {
            "code": "no_run_named_like_it", "match": None, "run_keys": [],
            "detail": "Its name starts with no number, so no legacy number names a run; it stays unlinked.",
        }
        return
    electrode = lead[-1] if len(lead) >= 2 else None
    legacy = lead[:-1] if len(lead) >= 2 else lead

    def numbered(n: str) -> list[Mapping]:
        return [r for r in runs if isinstance(r.get("legacy_number"), int) and not isinstance(r.get("legacy_number"), bool)
                and r["legacy_number"] == int(n)]

    def fitting(n: str) -> list[Mapping]:
        return [r for r in numbered(n) if _same_number(_run_electrode(r), electrode)]

    said_electrode = f" and electrode number {electrode}" if electrode is not None else " (and no electrode number)"
    if len(legacy) > 1:
        hits = [r for n in legacy for r in fitting(n)]
        po["link_note"] = {
            "code": "spans_several_runs", "match": "legacy_number",
            "run_keys": sorted({r["run_key"] for r in hits})[:20],
            "detail": (f"Its name starts with {len(legacy)} legacy numbers ({', '.join(legacy)}){said_electrode}: it spans "
                       f"several runs ({len(hits)} fit), so none is linked."),
        }
        return
    n = legacy[0]
    same, hits = numbered(n), fitting(n)
    if len(hits) > 1:
        po["link_note"] = {
            "code": "ambiguous", "match": "legacy_number", "run_keys": sorted(r["run_key"] for r in hits)[:20],
            "detail": f"{len(hits)} runs carry legacy number {n}{said_electrode}; none is chosen.",
        }
    elif len(hits) == 1:
        run = hits[0]
        if int(run.get("scan_count") or 0) <= 0:
            po["link_note"] = {
                "code": "run_has_no_scans", "match": "legacy_number", "run_keys": [run["run_key"]],
                "detail": f"Run {run['stem']} carries legacy number {n}{said_electrode} but lists no scan, so nothing is linked.",
            }
            return
        only_output, only_run = _rest_differs(name, run.get("stem") or "")
        shared = _shared_words(name, run.get("stem") or "")
        if electrode is None and not shared:
            # review M3: one number names a run only beside a shared name word (``01_IrO2_ref`` is not ``01_RuO2_pellet``)
            po["link_note"] = {
                "code": "no_run_named_like_it", "match": "legacy_number", "run_keys": [run["run_key"]],
                "detail": (f"Run {run['stem']} carries legacy number {n}, but neither name carries an electrode number and "
                           "the two share no name word after the number, so the number alone links nothing; it stays "
                           "unlinked."),
            }
            return
        differs = ("The rest of the two names agrees." if not (only_output or only_run) else
                   f"The rest of the two names differs (this output: {', '.join(only_output) or 'nothing more'}; the run: "
                   f"{', '.join(only_run) or 'nothing more'}); a name difference decides nothing.")
        po["proposed_links"].append(
            {
                "rule_id": LEGACY_LINK_RULE_ID,
                "status": "proposed",
                "match": "legacy_number",
                "scan_selection_literal": None,
                "scan_selection_basis": None,
                "assumption": (f"linked by the leading numbers of its name alone: {n} is read as the run's legacy number"
                               + (f" and {electrode} as its electrode number (the run's second token)" if electrode is not None
                                  else f"; neither name carries an electrode number, and they share the name word(s) "
                                       f"{', '.join(shared)}") + f". {differs}"),
                "run_id": run["run_id"],
                "run_key": run["run_key"],
                "run_stem": run["stem"],
                "group_id": None,  # derived from record_groups[] by apply_derivations
            }
        )
    else:
        po["link_note"] = {
            "code": "no_run_named_like_it", "match": "legacy_number" if same else None,
            "run_keys": sorted(r["run_key"] for r in same)[:20],
            "detail": (f"{len(same)} run(s) carry legacy number {n}, but none{said_electrode.replace(' and', ' with', 1)}; "
                       "it stays unlinked." if same else f"No run carries legacy number {n}; it stays unlinked."),
        }


def processed_output_counts(processed_outputs: Sequence[Mapping]) -> dict[str, int]:
    """The ``counts`` keys for ``processed_outputs[]`` (present only when the section is)."""
    return {
        "processed_outputs": len(processed_outputs),
        "processed_output_files": sum(len(p.get("files") or ()) for p in processed_outputs),
        "processed_outputs_linked": sum(1 for p in processed_outputs if p.get("proposed_links")),
        "processed_outputs_unlinked": sum(1 for p in processed_outputs if not p.get("proposed_links")),
    }


#: Record-group statuses that hold their runs: a run belongs to at most ONE such group.
#: ``merged`` is NOT one (review R-1): nothing applies a decision's ``merge_with`` and only a
#: confirmed group becomes a record, so a merged group is history, like rejected and split.
LIVE_GROUP_STATUSES = frozenset({"proposed", "scientist_confirmed"})
#: Statuses that BIND a scientist's choice: their runs are never re-proposed.
BINDING_GROUP_STATUSES = frozenset({"scientist_confirmed"})
#: Decided statuses kept as the record of that decision; they do not hold their runs.
HISTORY_GROUP_STATUSES = frozenset({"rejected", "split", "merged"})


def _derive_processed_links(bundle: Mapping) -> None:
    """A proposed link's ``group_id`` is DERIVED: the live record group (status in
    :data:`LIVE_GROUP_STATUSES`) whose ``member_run_keys`` holds the linked run, else
    ``None``. A rejected or split group is history and is never named."""
    pos = bundle.get("processed_outputs")
    if not pos:
        return
    group_of: dict[str, str] = {}
    for g in bundle.get("record_groups") or ():
        if g.get("status") in LIVE_GROUP_STATUSES:
            for key in g.get("member_run_keys") or ():
                group_of.setdefault(key, g["group_id"])
    for po in pos:
        for link in po.get("proposed_links") or ():
            link["group_id"] = group_of.get(link["run_key"])


def _derive_merge_candidate_ids(bundle: Mapping) -> None:
    """A record group's ``merge_candidate_ids`` is a DERIVED pointer (review N-1): the stored
    merge candidates naming that group, in their order. Not part of any decision."""
    if not bundle.get("record_groups"):
        return
    of: dict[str, list[str]] = {}
    for mc in bundle.get("merge_candidates") or ():
        for gid in mc.get("group_ids") or ():
            of.setdefault(gid, []).append(mc.get("merge_candidate_id"))
    for g in bundle["record_groups"]:
        if "merge_candidate_ids" in g or g["group_id"] in of:
            g["merge_candidate_ids"] = of.get(g["group_id"], [])


def _clamp_strings(obj: Any, counter: list[int]) -> Any:
    """Every string longer than :data:`MAX_STRING_CHARS`, clamped VISIBLY and counted."""
    if isinstance(obj, str):
        if len(obj) <= MAX_STRING_CHARS:
            return obj
        counter[0] += 1
        marker = _TRUNCATION_MARKER.format(n=len(obj))
        return obj[: MAX_STRING_CHARS - len(marker)] + marker
    if isinstance(obj, list):
        return [_clamp_strings(v, counter) for v in obj]
    if isinstance(obj, dict):
        return {k: _clamp_strings(v, counter) for k, v in obj.items()}
    return obj


def _iter_strings(obj: Any) -> Iterable[str]:
    """Every string ``obj`` holds (dict keys too). r6h H4: walked with a stack, not recursive generators (every save
    walks the whole bundle: a 28 MB one took 0.8 s that way), in no particular order."""
    stack = [obj]
    pop, push = stack.pop, stack.extend
    while stack:
        o = pop()
        if isinstance(o, str):
            yield o
        elif isinstance(o, dict):
            yield from o.keys()
            push(o.values())
        elif isinstance(o, list):
            push(o)


def encode(bundle: Mapping) -> bytes:
    """The exact bytes ``bundle.json`` holds."""
    return (json.dumps(bundle, indent=1, ensure_ascii=False, sort_keys=False) + "\n").encode(
        "utf-8"
    )


# --- the state machine -----------------------------------------------------------


#: Decisions that CONFIRM a value (value targets: candidate, missing value, conflict).
CONFIRMING_DECISIONS = frozenset({"confirm", "correct", "choose_reading", "provide_value", "approve"})
#: Decisions that settle nothing: the target keeps the state its evidence supports.
NEUTRAL_DECISIONS = frozenset({"defer"})
#: 1.29.0 (DEC-109): the scientist's yes that the listed answers worth a check stand (``bundle doubts --confirm
#: <id> --by``; never ``decide``), on the experiment; :func:`doubt_confirmation_errors` holds its shape.
CONFIRM_DOUBTS_DECISION = "confirm_doubts"
#: The most doubts one confirmation lists (a bulk import's whole list, read once, fits well inside it).
MAX_DOUBTS_CONFIRMED = 500
#: The kinds of answer worth a check (``answer_doubts``, which re-exports this tuple): one check each.
DOUBT_KINDS = ("contradicts_files", "edge_not_scanned", "outside_beamtime_times", "absorber_not_in_formula")
#: The longest value key a confirmation keeps; ``answer_doubts.value_key`` stands for a longer one by its hash.
MAX_DOUBT_VALUE_KEY_CHARS = 300
#: Which decisions each target kind accepts. ``isaac bundle decide`` refuses the rest.
DECISIONS_BY_KIND: Mapping[str, frozenset[str]] = {
    "candidate": frozenset({"confirm", "correct", "reject", "defer"}),
    "missing_value": frozenset({"confirm", "correct", "reject", "defer"}),
    "conflict": frozenset({"confirm", "correct", "reject", "defer"}),
    # set_scan_decision (isaac.xas.v1): a scientist's keep / drop of named scans, overriding the scan-decision rule
    "record_group": frozenset({"confirm", "split", "merge", "reject", "defer", "approve_calibration", "set_absorber",
                               "set_scan_decision", "set_dose_reading", "set_role", "export_despite_completeness"}),
    "processing_result": frozenset({"approve", "reject", "needs_changes", "defer", "select_athena_version"}),
    # `defer` (1.9.x polish): "I don't know" to the counter question — recorded, changes no grouping
    "experiment": frozenset({"set_counter_positions", "set_clock_time_zone", "set_not_counter_positions", "defer",
                             "set_dose_reading", "set_environment_convention", "review", "submit_with_guesses",
                             CONFIRM_DOUBTS_DECISION}),
    # 1.6.0: a merge candidate is decided only to say its groups are DISTINCT; merging stays a
    # record-group decision (``merge --merge-with``)
    "merge_candidate": frozenset({"keep_apart"}),
}
#: The processing-result decisions that set its STATE (approve / reject / needs_changes / defer).
#: ``select_athena_version`` (1.6.0) records which listed Athena version is the scientist's result
#: of record; it never moves the state, the QC status or any processed value.
PROCESSING_STATE_DECISIONS = frozenset({"approve", "reject", "needs_changes", "defer"})
ATHENA_SELECT_DECISION = "select_athena_version"
#: isaac.xas.v1 (processing/engine_xas.py): the scientist's keep / drop of named scans of a record group; value
#: ``{"decision": "keep"|"drop", "scans": [scan id, ...]}``. It moves no group status; the group is re-processed.
SCAN_DECISION = "set_scan_decision"
#: isaac.xas.v1 (processing/engine_xas.py, isaac.xas.dose_damage.v3): the scientist's reading of a within-spot change,
#: for one record group or (target ``experiment``) the whole beamtime; a group's own reading wins
DOSE_READING_DECISION = "set_dose_reading"
DOSE_READINGS = ("beam_damage", "not_beam_damage", "first_scan_settling")
#: 1.20.0 (DEC-98): the scientist's answer, ONCE for the beamtime (target ``experiment``), to "the measurements taken in
#: electrolyte while the cell was held at a potential: operando or in situ?". ``operando`` / ``in_situ``: every such
#: run (:func:`environment_basis`) is filled with it under :data:`FILL_ENVIRONMENT_RULE_ID`; ``per_run``: it differs by
#: measurement, nothing is filled and each run's environment is asked. Latest wins. Never a per-run answer: answer
#: memory never learns it (it reads value decisions only).
ENVIRONMENT_CONVENTION_DECISION = "set_environment_convention"
ENVIRONMENT_CONVENTION_PER_RUN = "per_run"
ENVIRONMENT_CONVENTIONS = ("operando", "in_situ", ENVIRONMENT_CONVENTION_PER_RUN)
#: the conventions that fill (each a member of ``context.environment``'s own list)
ENVIRONMENT_CONVENTION_FILLS = ("operando", "in_situ")


def environment_convention_problem(value: Any) -> str | None:
    """Why a set_environment_convention value is not one of :data:`ENVIRONMENT_CONVENTIONS` (None when it is)."""
    if value not in ENVIRONMENT_CONVENTIONS:
        return "set_environment_convention needs --value operando, in_situ or per_run"
    return None


#: 1.20.0 (round 3, I-1): the key a ``set_environment_convention`` decision keeps the runs it was asked about under
#: (their environment value ids, sorted), so a later reading or regroup that brings more runs under it is SAID
#: (:func:`environment_convention_extension`), never silent
ENVIRONMENT_CONVENTION_COVERS_KEY = "environment_convention_covers"


def environment_convention_covers_now(bundle: Mapping) -> list[str]:
    """The environment value ids the convention question reaches now (filled by it included), sorted: what a
    ``set_environment_convention`` decision records it was given for."""
    return sorted(t["value_id"] for t in environment_convention_targets(bundle, include_filled=True))


def environment_convention_extension(bundle: Mapping, ctx: Mapping | None = None) -> list[str]:
    """Round 3, I-1: the runs' environment value ids the scientist's operando / in situ answer now reaches that it was
    NOT given for (more runs qualified after it: a later reading, a regroup), sorted; ``[]`` when there is no such
    answer. Extending within the beamtime is allowed (one answer for the beamtime, every fill reviewed at the end), but
    it is said: ``bundle status`` counts them and the question re-opens, optional, under its own id."""
    conv = environment_convention_decision(bundle)
    if conv is None or conv.get("value") not in ENVIRONMENT_CONVENTION_FILLS:
        return []
    covered = set(conv.get(ENVIRONMENT_CONVENTION_COVERS_KEY) or ())
    now = environment_convention_targets(bundle, ctx, include_filled=True)
    return sorted(t["value_id"] for t in now if t["value_id"] not in covered)


def environment_convention_decision(bundle: Mapping) -> Mapping | None:
    """The scientist's latest ``set_environment_convention`` for the beamtime (target ``experiment``), or ``None``."""
    return next((d for d in reversed(bundle.get("scientist_decisions") or ())
                 if isinstance(d, Mapping) and d.get("decision") == ENVIRONMENT_CONVENTION_DECISION
                 and (d.get("target") or {}).get("kind") == "experiment"
                 and environment_convention_problem(d.get("value")) is None), None)


#: 1.13.0: the scientist's word on what a record group IS — a sample, a reference (a standard or foil) or an alignment
#: scan — over the role grouping proposed (a file name's ``foil`` / ``align`` token, a header, the engine's class).
#: Latest wins; :func:`apply_derivations` sets the group's ``role`` and ``role_basis`` from it. It moves no status.
ROLE_DECISION = "set_role"
#: 1.15.0: "export it anyway" for a record the local record-completeness gate holds (``completeness.py``)
EXPORT_ANYWAY_DECISION = "export_despite_completeness"
#: 1.17.0 (``consents``): what a consent entry is consent TO — Claude, the model service, reading the files of the
#: imported folder and every command output on this bundle (flow B of the skill's data-flow-and-consent.md) — and the
#: agreement it is given under (the memory index's DEC-86). Fixed values: the schema holds them as constants.
CONSENT_SCOPE = "claude_reads_files"
CONSENT_AGREEMENT = "ISAAC usage agreement"


def current_consent(bundle: Mapping) -> dict | None:
    """The consent entry that holds now: the LATEST of ``consents`` (append-only; a withdrawal follows the consent it
    withdraws), or ``None`` when none was recorded (1.17.0)."""
    entries = [c for c in bundle.get("consents") or () if isinstance(c, Mapping)]
    return dict(entries[-1]) if entries else None


def export_anyway_problem(value: Any) -> str | None:
    """Why an export_despite_completeness value is malformed (None when it is ``{"body_sha256": <64 hex>,
    "held_by": [<reason>, ...]}``)."""
    if not isinstance(value, Mapping) or not re.fullmatch(r"[0-9a-f]{64}", str(value.get("body_sha256") or "")):
        return "export_despite_completeness needs the record body it was decided for (body_sha256)"
    held = value.get("held_by")
    if not isinstance(held, list) or not held or not all(isinstance(h, str) and h for h in held):
        return "export_despite_completeness needs the reasons the record was held for (held_by)"
    return None
ROLES = ("sample", "reference", "alignment")
ROLE_DECISION_RULE_ID = "isaac.record_group.role.scientist_decision.v0"


def role_problem(value: Any) -> str | None:
    """Why a set_role value is not one of :data:`ROLES` (None when it is)."""
    if value not in ROLES:
        return f"set_role needs --value {', '.join(ROLES[:-1])} or {ROLES[-1]}"
    return None


def _derive_roles(bundle: dict) -> None:
    """1.13.0: each record group's ``role`` from the scientist's latest ``set_role`` on it, else on the group it came
    from (review of PR #335): a group whose runs are all runs of a decided group (identical after a regroup, or a part
    of a split; never a merge, which holds more) takes that group's role, the latest such decision winning. The role
    grouping proposed is kept beside it (``role_basis.proposed_role`` / ``proposed_basis``)."""
    made = {id(d): i for i, d in enumerate(bundle.get("scientist_decisions") or ())}
    role_of = _decisions_by_target(
        [d for d in bundle.get("scientist_decisions") or () if d.get("decision") == ROLE_DECISION and d.get("value") in ROLES]
    )
    groups = [*(bundle.get("superseded_record_groups") or ()), *(bundle.get("record_groups") or ())]
    members_of = {g.get("group_id"): set(g.get("member_run_keys") or ()) for g in groups}
    decided = [(gid, d) for (kind, gid), d in role_of.items() if kind == "record_group"]
    for g in bundle.get("record_groups") or ():
        own = role_of.get(("record_group", g.get("group_id")))
        mine = set(g.get("member_run_keys") or ())
        carried = [(gid, d) for gid, d in decided if gid != g.get("group_id") and mine and mine <= members_of.get(gid, set())]
        if own is None and not carried:
            continue
        rd, came_from = (own, None) if own is not None else max(carried, key=lambda x: made.get(id(x[1]), -1))[::-1]
        basis = g.get("role_basis") if isinstance(g.get("role_basis"), Mapping) else {}
        proposed = ({"proposed_role": basis.get("proposed_role"), "proposed_basis": basis.get("proposed_basis")}
                    if basis.get("basis") == "scientist_decision" else {"proposed_role": g.get("role"), "proposed_basis": basis})
        g["role"] = rd["value"]
        g["role_basis"] = {"rule_id": ROLE_DECISION_RULE_ID, "basis": "scientist_decision",
                           "decision_id": rd.get("decision_id"), **({"carried_from_group": came_from} if came_from else {}),
                           **proposed}


def dose_reading_problem(value: Any) -> str | None:
    """Why a set_dose_reading value is not one of :data:`DOSE_READINGS` (None when it is)."""
    if value not in DOSE_READINGS:
        return f"set_dose_reading needs --value {', '.join(DOSE_READINGS[:-1])} or {DOSE_READINGS[-1]}"
    return None


def scan_decision_problem(value: Any) -> str | None:
    """Why a set_scan_decision value is not ``{"decision": keep|drop, "scans": [scan id, ...]}`` (None when it is)."""
    if not isinstance(value, Mapping) or value.get("decision") not in ("keep", "drop"):
        return "set_scan_decision needs --value keep or --value drop"
    scans = value.get("scans")
    if not isinstance(scans, list) or not scans or not all(isinstance(x, str) and x.strip() for x in scans):
        return "set_scan_decision needs --scans <scan id>[,<scan id>...] (the ids `bundle show processing-result` lists)"
    return None
KEEP_APART_DECISION = "keep_apart"
NOT_COUNTER_DECISION = "set_not_counter_positions"
#: The flag and the processing result's own question while no Athena version is selected.
ATHENA_UNSELECTED_FLAG = "athena_result_of_record_not_selected"
ATHENA_QUESTION_CODE = "which_athena_version_is_result_of_record"
#: Record-group status from its decision (``None`` = no decision, or ``defer``).
GROUP_STATUS_BY_DECISION: Mapping[str | None, str] = {
    None: "proposed",
    "confirm": "scientist_confirmed",
    "split": "split",
    "merge": "merged",
    "reject": "rejected",
}
#: The record-group decisions that set its status.
GROUP_STATUS_DECISIONS = frozenset({"confirm", "split", "merge", "reject", "defer"})
#: What a processing result may say about itself without a scientist's decision.
PROCESSING_UNDECIDED_STATES = frozenset({STATE_CANDIDATE_EXTRACTED, STATE_NEEDS_REVIEW})
#: ``processing_result.applicability.status``: the protocol could not be applied to the group.
#: Such a result is an explicit outcome, NOT a curve: it carries no QC verdict and no output
#: file, and no decision (approve, reject, needs_changes, defer) is accepted on it.
NOT_APPLICABLE = "not_applicable"
#: The group lists no scan: nothing to process.
NA_NO_SCANS = "no_scans"
#: No energy axis or no absorption signal could be formed from the scan's columns.
NA_NO_XAS_CHANNEL = "no_xas_channel"
#: Why a group without an approvable processing result cannot become a record.
NO_PROTOCOL_COVERS = "no ISAAC processing protocol covers this data yet"


def processing_not_applicable(result: Mapping) -> bool:
    """True when the processing protocol could not be applied (``applicability.status``)."""
    return isinstance(result, Mapping) and (result.get("applicability") or {}).get("status") == NOT_APPLICABLE


def processing_blocked_groups(bundle: Mapping) -> dict[str, Mapping]:
    """``{group_id: latest result}`` for groups whose LATEST ``isaac_protocol`` result says
    the protocol does not apply. Latest = last in ``processing_results`` (``isaac process``
    stores the kept, decided results first and the fresh run after them). Older results
    (e.g. a rejected ``fail`` from before this rule) are kept and never deleted, but they do
    not make the group approvable. A group with an APPROVED (non-not-applicable) result is
    never blocked: the record composer uses that approved curve."""
    latest: dict[str, Mapping] = {}
    approved: set = set()
    for r in bundle.get("processing_results") or ():
        if r.get("source") == "isaac_protocol":
            latest[r.get("group_id")] = r
        if r.get("state") == STATE_SCIENTIST_CONFIRMED and not processing_not_applicable(r):
            approved.add(r.get("group_id"))  # an approved curve exists: the record uses it
    return {gid: r for gid, r in latest.items() if processing_not_applicable(r) and gid not in approved}


def processing_id(result: Mapping) -> str:
    """The id a decision names a processing result by: ``result_id`` if LOCAL-P set
    one, else ``<group_id>:<protocol_id>@<protocol_version>``."""
    rid = result.get("result_id")
    if isinstance(rid, str) and rid:
        return rid
    return f"{result.get('group_id')}:{result.get('protocol_id')}@{result.get('protocol_version')}"


def _decisions_by_target(decisions: Sequence[Mapping]) -> dict[tuple[str, str], Mapping]:
    """The LAST decision per target — a later answer supersedes an earlier one. A
    ``defer`` is a decision too: it withdraws an earlier confirmation."""
    out: dict[tuple[str, str], Mapping] = {}
    for d in decisions:
        target = d.get("target") if isinstance(d, Mapping) else None
        if isinstance(target, Mapping):
            out[(str(target.get("kind")), str(target.get("id")))] = d
    return out


def processing_state_decisions(bundle: Mapping) -> dict[tuple[str, str], Mapping]:
    """The LAST state-setting decision per processing result (:data:`PROCESSING_STATE_DECISIONS`).
    A ``select_athena_version`` answer (1.6.0) is not one: choosing the result of record never
    approves, rejects or reopens a result, and never supersedes the approval a record cites."""
    return _decisions_by_target([
        d for d in bundle.get("scientist_decisions") or ()
        if isinstance(d, Mapping) and (d.get("target") or {}).get("kind") == "processing_result"
        and d.get("decision") in PROCESSING_STATE_DECISIONS
    ])


# --- 1.6.0 capture decisions (DEC-91): result of record, keep apart, not a counter -------------


def athena_version_ids(result: Mapping) -> list[str]:
    """The Athena version ids a processing result lists (``athena_versions[].version_id``)."""
    return [str(v.get("version_id")) for v in result.get("athena_versions") or () if isinstance(v, Mapping) and v.get("version_id")]


#: What identifies an Athena version across re-processing. Its ``version_id`` is POSITIONAL
#: (``<group>-vNN``, numbered over the projects sorted by path and group name,
#: processing/athena.py), so adding or removing a project file renumbers it; these three facts
#: from its own provenance do not move.
ATHENA_IDENTITY_KEYS = ("prj_relative_path", "athena_group", "data_sha256_prefix")


def athena_version_identity(version: Mapping) -> dict:
    prov = version.get("provenance") if isinstance(version, Mapping) else None
    prov = prov if isinstance(prov, Mapping) else {}
    return {k: prov.get(k) for k in ATHENA_IDENTITY_KEYS}


#: c10-r: a SET of the scientist's per-scan Athena groups (``provenance.per_scan_set``) is identified by its members:
#: its ``data_sha256_prefix`` is ``set-`` + a hash of each member's data and parameters (processing/athena.py
#: ``set_identity``), while its project file and Athena group are its FIRST member's. A selection recorded on one
#: curve therefore never resolves to a set that holds it (nor a set's to one curve), whatever the other two say.
ATHENA_SET_IDENTITY_PREFIX = "set-"


def _athena_is_set(version: Mapping) -> bool:
    prov = version.get("provenance") if isinstance(version, Mapping) else None
    return isinstance(prov, Mapping) and isinstance(prov.get("per_scan_set"), Mapping)


def _athena_same_version(version: Mapping, want: Mapping) -> bool:
    """``version`` is the curve (or set) ``want`` names: the same identity, and a set only for a set's identity."""
    named_set = str(want.get("data_sha256_prefix") or "").startswith(ATHENA_SET_IDENTITY_PREFIX)
    return athena_version_identity(version) == want and _athena_is_set(version) is named_set


#: c10-r: set by ``isaac process`` on a fresh result that replaced one whose latest ``select_athena_version`` it no
#: longer resolves (the project files, or how ISAAC reads them, changed): {decision_id, value, decided_by, statement}.
#: The selection is not carried over to another curve; the question is asked again. Dropped once a selection resolves.
ATHENA_NOT_CARRIED_OVER = "athena_selection_not_carried_over"


def athena_not_carried_over(result: Mapping, decision: Mapping) -> bool:
    """``True`` when re-processing recorded that ``decision`` no longer resolves on ``result`` (and asks again)."""
    note = result.get(ATHENA_NOT_CARRIED_OVER) if isinstance(result, Mapping) else None
    return isinstance(note, Mapping) and note.get("decision_id") == decision.get("decision_id")


def latest_athena_selection(bundle: Mapping, result: Mapping) -> Mapping | None:
    """The LATEST ``select_athena_version`` decision on this result, whatever it names."""
    pid, out = processing_id(result), None
    for d in bundle.get("scientist_decisions") or ():
        if d.get("decision") == ATHENA_SELECT_DECISION and d.get("target") == {"kind": "processing_result", "id": pid}:
            out = d
    return out


def athena_resolve(result: Mapping, decision: Mapping) -> str | None:
    """The version id ``decision`` selects in ``result`` NOW: the version with the provenance the
    decision recorded (``athena_version_provenance``), wherever re-processing numbered it; for a
    decision without one, its value when listed. ``None`` when the result holds no such version."""
    prov = decision.get("athena_version_provenance")
    if isinstance(prov, Mapping):
        want = {k: prov.get(k) for k in ATHENA_IDENTITY_KEYS}
        hits = [str(v.get("version_id")) for v in result.get("athena_versions") or ()
                if isinstance(v, Mapping) and _athena_same_version(v, want)]
        return hits[0] if len(hits) == 1 else None
    return decision.get("value") if decision.get("value") in athena_version_ids(result) else None


def athena_selection(bundle: Mapping, result: Mapping) -> Mapping | None:
    """The LATEST ``select_athena_version`` decision on this result when it resolves to one of the
    result's versions (:func:`athena_resolve`), else ``None``. Only the latest counts: an earlier
    selection never stands in for a later one that no longer resolves (the validator refuses that,
    and ``isaac process`` keeps the old result rather than let it happen)."""
    d = latest_athena_selection(bundle, result)
    return d if d is not None and athena_resolve(result, d) is not None else None


def athena_question(result: Mapping) -> dict:
    """The processing result's own question while no version is selected (as ``isaac process`` writes it)."""
    ids = athena_version_ids(result)
    return {
        "code": ATHENA_QUESTION_CODE,
        "text": f"{len(ids)} different Athena versions of this measurement exist. Which one is the result of record? None is selected until you choose.",
        "version_ids": ids,
    }


def _derive_athena_selection(bundle: Mapping) -> None:
    """DERIVED on every save from the decisions (latest wins): ``athena_result_of_record`` (a listed
    version id, else ``None``) and its ``athena_result_of_record_basis``; the unselected flag and the
    result's own question are present exactly while nothing is selected. A result that lists no
    Athena versions is untouched. Nothing else on the result — state, QC, outputs — is read or set."""
    for r in bundle.get("processing_results") or ():
        if not athena_version_ids(r):
            continue
        d = athena_selection(bundle, r)
        flags = [f for f in r.get("review_flags") or () if f != ATHENA_UNSELECTED_FLAG]
        questions = [q for q in r.get("questions") or () if not (isinstance(q, Mapping) and q.get("code") == ATHENA_QUESTION_CODE)]
        if d is None:
            r["athena_result_of_record"] = None
            r.pop("athena_result_of_record_basis", None)
            had_flag = ATHENA_UNSELECTED_FLAG in (r.get("review_flags") or ())
            # kept IN PLACE when already there, so a bundle with no selection is re-derived byte-identical
            r["review_flags"] = list(r.get("review_flags") or []) if had_flag else flags + [ATHENA_UNSELECTED_FLAG]
            if not any(isinstance(q, Mapping) and q.get("code") == ATHENA_QUESTION_CODE for q in r.get("questions") or ()):
                r["questions"] = questions + [athena_question(r)]
        else:
            now = athena_resolve(r, d)
            r["athena_result_of_record"] = now
            r["athena_result_of_record_basis"] = {
                "decision_id": d.get("decision_id"),
                "decided_by": (d.get("decided_by") or {}).get("name"),
                "statement": "the scientist's statement of which listed Athena version is the result of record; "
                             "it changes no QC status and no processed value",
            }
            if now != d.get("value"):
                # RE-POINTED, and said so: re-processing renumbered the versions; the SAME version (same
                # project file, Athena group and data hash) now has another id
                r["athena_result_of_record_basis"]["repointed"] = {
                    "decision_value": d.get("value"), "now": now,
                    "note": "re-processing renumbered the Athena versions; the version this decision selected "
                            "(same project file, Athena group and data hash) is now " + str(now),
                }
            # A CHANGE AFTER THE APPROVAL IS SAID, never silent (it is not wired into export): the
            # approval was given while another version (or none) was the result of record.
            decisions = list(bundle.get("scientist_decisions") or ())
            pid = processing_id(r)
            approve_at = next((i for i in range(len(decisions) - 1, -1, -1)
                               if decisions[i].get("target") == {"kind": "processing_result", "id": pid}
                               and decisions[i].get("decision") == "approve"), None)
            if approve_at is not None:
                # compared on the version's IDENTITY (ids are positional and may have moved)
                prior = next((x for x in reversed(decisions[:approve_at])
                              if x.get("decision") == ATHENA_SELECT_DECISION
                              and x.get("target") == {"kind": "processing_result", "id": pid}), None)

                def _ident(x):
                    p = x.get("athena_version_provenance")
                    return json.dumps(p if isinstance(p, Mapping) else {"value": x.get("value")}, sort_keys=True)

                if prior is None or _ident(prior) != _ident(d):
                    r["athena_result_of_record_basis"]["changed_after_approval"] = {
                        "approval_decision_id": decisions[approve_at].get("decision_id"),
                        "selected_at_approval": None if prior is None else prior.get("value"),
                        "selected_at_approval_provenance": None if prior is None else prior.get("athena_version_provenance"),
                        "note": "the result of record was selected or changed after this result was approved; "
                                "the approval and the record's processed values are unchanged by it",
                    }
            r["review_flags"] = flags
            r["questions"] = questions
            r.pop(ATHENA_NOT_CARRIED_OVER, None)  # answered again: the earlier, unresolved selection is history


def kept_apart(bundle: Mapping) -> dict[str, Mapping]:
    """``{merge_candidate_id: its latest keep_apart decision}``."""
    return {tid: d for (kind, tid), d in _decisions_by_target(bundle.get("scientist_decisions") or ()).items()
            if kind == "merge_candidate" and d.get("decision") == KEEP_APART_DECISION}


def _derive_merge_candidate_status(bundle: Mapping) -> None:
    """A merge candidate's ``status`` is ``kept_apart`` (with ``kept_apart_by_decision_id``) exactly
    while a keep_apart decision names it; otherwise it stays as the grouping step wrote it. The
    groups it names are not touched: keeping apart is what the proposal already does."""
    ka = kept_apart(bundle)
    for mc in bundle.get("merge_candidates") or ():
        d = ka.get(mc.get("merge_candidate_id"))
        if d is not None:
            mc["status"] = "kept_apart"
            mc["kept_apart_by_decision_id"] = d.get("decision_id")
        elif mc.get("status") == "kept_apart":
            mc["status"] = "proposed"
            mc.pop("kept_apart_by_decision_id", None)


def not_counter_positions(bundle: Mapping) -> dict[int, Mapping]:
    """``{position: decision}`` for each 1-based filename token position a scientist stated is NOT a
    run/acquisition counter (``set_not_counter_positions``), unless a LATER ``set_counter_positions``
    names it as one (latest statement per position wins)."""
    out: dict[int, Mapping] = {}
    for d in bundle.get("scientist_decisions") or ():
        if d.get("target") != {"kind": "experiment", "id": "experiment"} or decider_name_problem((d.get("decided_by") or {}).get("name")):
            continue
        if d.get("decision") == NOT_COUNTER_DECISION:
            for p in d.get("not_counter_positions") or ():
                out[int(p)] = d
        elif d.get("decision") == "set_counter_positions":
            for p in d.get("positions") or ():
                out.pop(int(p), None)
    return out


def context_run_ids(bundle: Mapping) -> set[str]:
    """r2-a L4: the runs a record group keeps beside its measurements as CONTEXT (``context_run_keys``: e.g. the
    scientist's exported ``.dat`` of a run, read as an acquisition), so they are never counted as measurement runs."""
    keys = {k for g in bundle.get("record_groups") or () if isinstance(g, Mapping)
            and g.get("status") in LIVE_GROUP_STATUSES for k in g.get("context_run_keys") or ()}  # review L2: live only
    return {r["run_id"] for r in bundle.get("runs") or () if r.get("run_key") in keys} if keys else set()


def _interpreted_targets(interpretations: Sequence[Mapping]) -> set[tuple[str, str]]:
    out: set[tuple[str, str]] = set()
    for i in interpretations:
        target = i.get("target") if isinstance(i, Mapping) else None
        if isinstance(target, Mapping):
            out.add((str(target.get("kind")), str(target.get("id"))))
    return out


def derive_value_state(
    extracted_state: str,
    *,
    decision: Mapping | None,
    interpreted: bool,
    fill_rule: str | None = None,
    reviewed: bool = False,
) -> str:
    """The state a value is in, from what the parser found plus what was recorded. IN THIS ORDER:

    1. a scientist decision decides: ``reject`` -> ``rejected``; ``confirm``,
       ``correct``, ``choose_reading``, ``provide_value`` or ``approve`` ->
       ``scientist_confirmed``; ``needs_changes`` -> ``needs_review``; ``defer``
       decides no state, but it is still a decision: it blocks a fill (step 2);
    2. otherwise, with no decision at all, a registered fill rule (``fill_rule``, from
       :func:`fill_rule_for`, 1.18.0) makes ``candidate_extracted`` / ``needs_review`` / ``missing``
       ``filled`` — never a conflict. The rule itself already refuses a value an AI reading
       DISAGREES with, so an AGREEING reading never stops a fill and a disagreeing one always does.
       Since 1.19.0 (DEC-97) one rule rests on a CHECKED, stated AI reading itself (:data:`READING_FILL_RULES`);
       1.21.0 (DEC-99): a fill the scientist's END REVIEW still binds (``reviewed``: :func:`review_binding_holds`,
       the same rule, value and evidence hash) is ``scientist_confirmed`` instead; any change returns it to ``filled``;
       1.22.0 (DEC-100): a fill by a GUESS rule (:data:`GUESS_RULES`, an inferred reading) is ``guessed``, never
       ``filled``, under the same conditions (no decision, never a conflict; reviewed: ``scientist_confirmed``);
    3. otherwise an AI interpretation lifts ``missing``/``unmapped``/
       ``candidate_extracted`` to ``needs_review`` — never higher, and never a conflict;
    4. otherwise the parser's own state stands.

    ``extracted_state`` outside :data:`PARSER_STATES` is refused: that is how a
    parser-produced ``scientist_confirmed`` (or ``filled``) is made impossible rather than unlikely.
    A ``fill_rule`` outside :data:`FILL_RULES` is refused the same way.
    """
    if extracted_state not in PARSER_STATES:
        raise ValueError(f"{extracted_state!r} is not a state parser output can produce")
    if fill_rule is not None and fill_rule not in FILL_RULES:
        raise ValueError(f"{fill_rule!r} is not a registered fill rule")
    kind = decision.get("decision") if decision is not None else None
    if kind is not None and kind not in NEUTRAL_DECISIONS:
        if kind == "reject":
            return STATE_REJECTED
        if kind == "needs_changes":
            return STATE_NEEDS_REVIEW
        if kind in CONFIRMING_DECISIONS:
            return STATE_SCIENTIST_CONFIRMED
    if fill_rule is not None and decision is None and extracted_state in _FILLABLE:
        if reviewed:
            return STATE_SCIENTIST_CONFIRMED
        return STATE_GUESSED if fill_rule in GUESS_RULES else STATE_FILLED
    if interpreted and extracted_state in _AI_LIFTABLE:
        return STATE_NEEDS_REVIEW
    return extracted_state


def eligibility_for_official_record(
    value_state: str,
    *,
    target_field_path: str | None,
    value: Any,
    writable_paths: frozenset[str],
) -> dict:
    """``{eligible, reason}``.

    Eligible ONLY when a scientist confirmed the value OR a registered fill rule filled it
    (``filled``, 1.18.0, DEC-96: the owner's decision of 2026-11-25, which replaces the earlier
    "only scientist-confirmed" rule), there is a value, and this build has a write route for its
    target path. Any other state is not eligible: a ``candidate_extracted`` value no rule fills,
    and anything an AI reading alone gave. A filled value goes into a draft as ``inferred`` with a
    derivation entry naming its rule, and the scientist reviews it at the end. "Eligible" means
    "may be carried into a draft for review and ``isaac export``" — never "is official". For a
    filled value ``value`` is the value its rule fills.
    """
    if value_state not in (STATE_SCIENTIST_CONFIRMED, *FILL_STATES):
        return {
            "eligible": False,
            "reason": (
                f"Not confirmed by a scientist and filled by no rule (state: {value_state}). Only a "
                "scientist-confirmed or rule-filled value can go toward an official record."
            ),
        }
    said = ("Confirmed" if value_state == STATE_SCIENTIST_CONFIRMED else
            "Guessed" if value_state == STATE_GUESSED else "Filled")
    if value is None:
        return {"eligible": False, "reason": f"{said}, but there is no value to carry."}
    if not target_field_path or target_field_path not in writable_paths:
        return {
            "eligible": False,
            "reason": (
                f"{said}, but this build has no write path for its official field, so "
                "it stays evidence."
            ),
        }
    problem = value_problem(target_field_path, value)
    if problem is not None:
        return {"eligible": False, "reason": f"{UNFIT_REASON_PREFIX if said == 'Confirmed' else said + ', but the value does not fit the official field: '}{problem}"}
    if value_state == STATE_GUESSED:
        return {
            "eligible": True,
            "reason": (
                "Guessed from the evidence (an inferred reading whose quote was checked; no scientist decided it) and "
                "this build can write its official field. It goes into a draft as inferred, marked a guess and naming "
                "its rule; it is yellow until the scientist confirms it in the end review or the final check, and it "
                "becomes official only through a reviewed draft and `isaac export`."
            ),
        }
    if value_state == STATE_FILLED:
        return {
            "eligible": True,
            "reason": (
                "Filled by a registered rule from the evidence (no scientist decided it) and this build can write "
                "its official field. It goes into a draft as inferred, naming its rule; the scientist reviews it at "
                "the end, and it becomes official only through a reviewed draft and `isaac export`."
            ),
        }
    return {
        "eligible": True,
        "reason": (
            "Confirmed by a scientist and this build can write its official field. It "
            "still becomes official only through a reviewed draft and `isaac export`."
        ),
    }


#: How :func:`eligibility_for_official_record` begins the reason of a confirmed value its field refuses.
UNFIT_REASON_PREFIX = "Confirmed, but the value does not fit the official field: "


# --- which fill rule supports a value (1.18.0, DEC-96) ------------------------------------------------------------


def fills_apply(bundle: Mapping) -> bool:
    """Whether this build derives fills for ``bundle``: a bundle the next save labels with this build's version, i.e.
    one that holds ``processed_outputs`` (every 1.2.0+ bundle; ``mutations.save_bundle`` raises exactly those). A
    1.0.0 / 1.1.0 bundle without it keeps its older label on a save and is never filled. A 1.2.0-1.17.0 bundle is
    derived with fills, so until its next write its stored states disagree with this build's: STALE
    (:func:`stale_eligibility`), never INVALID."""
    return "processed_outputs" in bundle


def fill_rule_set_stale(bundle: Mapping) -> bool:
    """Whether ``bundle`` STORES fills (1.18.0+) derived under another fill rule set than this build's
    (an OLDER :data:`FILL_RULE_SET`, or none recorded): its stored fills may disagree with this build's, which is
    STALE, not INVALID, and its next write re-derives and logs each moved value. A NEWER rule set is not stale: this
    build cannot derive it, and the validator refuses it as it refuses a newer format."""
    stored = bundle.get("fill_rule_set")
    older = stored is None or (isinstance(stored, int) and not isinstance(stored, bool) and stored < FILL_RULE_SET)
    return fills_apply(bundle) and fill_stored_at(bundle.get("format_version")) and older


#: 1.22.0: the format a bundle STORES guesses at (:data:`STATE_GUESSED`).
GUESSES_FROM_FORMAT = "1.22.0"


def guesses_stored_at(version: str | None) -> bool:
    """Whether a bundle labelled ``version`` STORES guesses (:data:`GUESSES_FROM_FORMAT` or later)."""
    if version not in _VERSION_ORDER:
        return False
    return _VERSION_ORDER.index(version) >= _VERSION_ORDER.index(GUESSES_FROM_FORMAT)


def fill_stored_at(version: str | None) -> bool:
    """Whether a bundle labelled ``version`` STORES fills (:data:`FILLS_FROM_FORMAT` or later)."""
    if version not in _VERSION_ORDER:
        return False
    return _VERSION_ORDER.index(version) >= _VERSION_ORDER.index(FILLS_FROM_FORMAT)


def naming_question_open(bundle: Mapping, *, regroup_only: bool = False) -> bool:
    """Whether this beamtime's naming question (the grouping step's ``naming_counter_positions`` question, stored in
    ``grouping_questions``) still has a position no scientist ruled on (a counter, ``set_counter_positions``, or not
    one, ``set_not_counter_positions``). Read from the grouping step's own question and the decisions only — never
    from ``questions.consolidate`` — with the same "open position" rule the consolidated question uses. While it is
    open, a value read from a file-name token is never filled: a misread naming convention would fill every run
    wrongly.

    ``regroup_only`` (slice 5d, finding 13): only an open position an answer could ACT ON in the grouping — two names
    that differ only there, as grouping compares them (:func:`grouping.counter_answer_pair`). With none, no answer can
    join or free a group, so the counter question is not asked (questions.consolidate marks it informational) and no
    group waits on it; the default (the fill gate) is unchanged, because a number read from that token by position
    (an electrode number) is still wrong if the token is a counter."""
    from .grouping import LAST_POSITION, counter_answer_acts, counter_deduction, last_token_positions

    said_counter: set = set()
    for d in bundle.get("scientist_decisions") or ():
        if (isinstance(d, Mapping) and d.get("decision") == "set_counter_positions"
                and d.get("target") == {"kind": "experiment", "id": "experiment"}
                and decider_name_problem((d.get("decided_by") or {}).get("name")) is None):
            said_counter = {p for p in d.get("positions") or () if isinstance(p, int) and not isinstance(p, bool)}
    said_not = set(not_counter_positions(bundle))
    ruled = said_counter | said_not
    gqs = [gq for gq in bundle.get("grouping_questions") or ()
           if isinstance(gq, Mapping) and gq.get("kind") == "naming_counter_positions"]
    if gqs:
        # slice 5f (DEC-105): a position the counter deduction covers is settled (yellow) while no scientist answered
        ruled |= set((counter_deduction(bundle) or {}).get("positions") or ())
    for gq in gqs:
        asked = [int(p) for p in gq.get("positions") or () if isinstance(p, int) and not isinstance(p, bool)]
        if not asked:
            return True  # a counter question that names no position: open until a scientist answers it
        if LAST_POSITION in asked and LAST_POSITION in said_counter:
            asked = [p for p in asked if p != LAST_POSITION]
        last_at = last_token_positions(bundle) if LAST_POSITION in asked else []
        open_last = [p for p in last_at if p not in ruled]
        still = [p for p in asked if p not in ruled and not (p == LAST_POSITION and last_at and not open_last)]
        if still and (not regroup_only or counter_answer_acts(bundle, gq, still, said_counter)):
            return True
    return False


def naming_check(bundle: Mapping) -> str:
    """Where this beamtime's naming (counter-position) question stands, read from the grouping step's stored
    questions and the decisions only: ``counter_question_open`` (a position no scientist ruled on), ``decided`` (a
    ``set_counter_positions`` / ``set_not_counter_positions`` decision exists and nothing is open), ``grouped_no_counter
    _question`` (the grouping step has run, ``grouping_questions`` is stored, and it found no counter ambiguity), or
    ``not_grouped`` (the grouping step has not run: the import alone cannot say). A file-name value read by its
    position (:data:`POSITION_DEPENDENT_NAME_RULES`) is filled only at ``decided`` or ``grouped_no_counter_question``,
    so eligibility moves blocked -> filled as the workflow advances (import, then ``bundle group``, then the counter
    answer). ``bundle status`` shows it."""
    if naming_question_open(bundle):
        return "counter_question_open"
    if any(isinstance(d, Mapping) and d.get("decision") in ("set_counter_positions", NOT_COUNTER_DECISION)
           and d.get("target") == {"kind": "experiment", "id": "experiment"}
           and decider_name_problem((d.get("decided_by") or {}).get("name")) is None
           for d in bundle.get("scientist_decisions") or ()):
        return "decided"
    if not isinstance(bundle.get("grouping_questions"), list):
        return "not_grouped"
    from .grouping import deduction_in_use

    # slice 5f (DEC-105): the counter deduced from a file sequence (yellow; any scientist answer replaces it), where it
    # settles a position the grouping step stored on its counter question
    return "deduced" if deduction_in_use(bundle) else "grouped_no_counter_question"


#: :func:`naming_check` outcomes under which a position-read file-name value may be filled (``deduced``: slice 5f,
#: :data:`grouping.COUNTER_DEDUCTION_RULE_ID`, the counter worked out from a file sequence, yellow until confirmed).
NAMING_SETTLED = frozenset({"decided", "grouped_no_counter_question", "deduced"})


def _position_dependent(e: Mapping) -> bool:
    """A file-name witness whose value depends on token positions (:data:`POSITION_DEPENDENT_NAME_RULES`)."""
    return _read_from_file_name(e) and any(
        isinstance(n, Mapping) and n.get("rule_id") in POSITION_DEPENDENT_NAME_RULES for n in e.get("normalization") or ())


def _bound_by_name_number(e: Mapping) -> bool:
    """A LOGBOOK witness that reaches its run only through a number read by POSITION from the run's file name, the
    sample/electrode number (``group_token``, the name's second bare integer): a sample section that lists no file
    numbers (``historical_import``: ``logbook_by_sample`` / ``_section_reaches``, the reading's ``to`` holds a
    ``section``, an integer ``sample_number`` and no ``file_numbers``; the candidate's rule then says "the number is the
    only link"), or a beamtime sentence naming samples (``named_samples``, mapped onto the runs by the same token,
    ``named_applies``). If that position is a run counter, the binding is wrong for every run it reaches, so such a
    value is filled only once the naming is settled (:func:`naming_check`).

    NOT position-gated, and why (round 4, checked against the code): a section that LISTS file numbers binds a run
    through its ``legacy_number`` — the logbook's own File Number column equal to the number the name leads with. That
    is a literal agreement of two sources, not a reading of the token's role, and no counter decision can change which
    number is the legacy number: ``runs[].legacy_number`` is read once at import by the engine (``bl15/relate.py``,
    the leading token) and nothing rewrites it; ``set_counter_positions`` / ``set_not_counter_positions`` are read only
    by grouping (which runs are repeats of one measurement). Pinned by ``test_local_import_fill_first.py``."""
    lexicon = _logbook_rule_ids()
    for n in e.get("normalization") or ():
        to = n.get("to") if isinstance(n, Mapping) else None
        if not isinstance(to, Mapping) or n.get("rule_id") not in lexicon:
            continue
        number = to.get("sample_number")
        if to.get("section") and not to.get("file_numbers") and isinstance(number, int) and not isinstance(number, bool):
            return True
        if not to.get("section") and to.get("named_samples"):
            return True
    return False


def _read_from_file_name(e: Mapping) -> bool:
    """A witness read from a FILE NAME (a ``filename`` / ``filename token N`` locator, or a file-name reader)."""
    locator = str(e.get("locator") or "").strip().lower()
    return locator.startswith("filename") or "filename" in str(e.get("method_id") or "").lower()


def _same_fill_value(path: str | None, a: Any, b: Any) -> bool:
    from .records import same_value  # local: records imports this module

    return same_value(path, a, b)


def run_reader_id(bundle: Mapping, run: Mapping, source_of: Mapping | None = None) -> str | None:
    """The reader that read ``run``'s acquisition: a generic run's own reader, else the reader block of the engine
    run's acquisition source."""
    own = (run.get("reader") or {}).get("reader_id")
    if own:
        return own
    if source_of is None:
        source_of = {s.get("source_id"): s for s in bundle.get("sources") or ()}
    return ((source_of.get(run.get("acquisition_source_id")) or {}).get("reader") or {}).get("reader_id")


def _acquisition_only(bundle: Mapping) -> bool:
    """:data:`FILL_DOMAIN_RULE_ID`'s evidence: at least one run, every run's acquisition read by an acquisition reader
    (:data:`ACQUISITION_READER_IDS`: a reference or alignment scan the SPEC reader read counts), and no source
    classified as a calculation output."""
    runs = list(bundle.get("runs") or ())
    source_of = {s.get("source_id"): s for s in bundle.get("sources") or ()}
    if not runs or any(run_reader_id(bundle, r, source_of) not in ACQUISITION_READER_IDS for r in runs):
        return False
    return not any((s.get("classification") or {}).get("source_type") in CALCULATION_OUTPUT_SOURCE_TYPES
                   for s in bundle.get("sources") or ())


def fill_context(bundle: Mapping, decision_of: Mapping | None = None) -> dict:
    """What :func:`fill_rule_for` reads from the whole bundle, read once per derivation."""
    if decision_of is None:
        decision_of = _decisions_by_target(bundle.get("scientist_decisions") or ())
    where = _target_place_index(bundle)
    labels_by_run = _sample_labels_by_run(bundle)
    ai = _ai_index(bundle, where, labels_by_run)
    apply = fills_apply(bundle)
    source_of = {src.get("source_id"): src for src in bundle.get("sources") or () if isinstance(src, Mapping)}
    ctx = {
        "apply": apply,
        "ai": ai,
        "naming_settled": apply and naming_check(bundle) in NAMING_SETTLED,
        "readings_of": _readings_of(bundle, decision_of) if apply else {},
        "acquisition_only": apply and _acquisition_only(bundle),
        # slice 5f (DEC-105): a conflict only in writing the field's own unit names no disagreement for a fill
        "conflict_ids_of": conflict_ids_by_candidate(bundle),
        "real_conflict_ids_of": _real_conflict_ids(bundle),
        "disputed": _disputed(bundle),
        "writable": _writable_paths(),
        "domain_stated": {c.get("value") for c in bundle.get("candidates") or ()
                          if c.get("target_field_path") == DOMAIN_PATH and c.get("value") is not None},
        # 1.19.0 (DEC-97): the readings a reading fill may rest on, and every reading of a field for a run
        **(_reading_context(bundle, source_of, labels_by_run) if apply else {"checked": {}, "checked_inferred": {}, "ai_field": {},
                                                             "run_sources": {}, "target_of": {}, "knowledge": {},
                                                             "knowledge_by_path": {}, "targets_at": {},
                                                             "medium_words": {}, "heading_lines": {},
                                                             "section_headings": {}, "finding_samples": {},
                                                             "sample_numbers": {}}),
        "source_of": source_of,
        # D3 / D5: each run's own sample labels, and whether the beamtime has exactly one sample
        "sample_labels": labels_by_run if apply else {},
        "one_sample": apply and _one_sample(bundle),
    }
    # D6: a beamtime finding one of whose targets dissents fills none of them
    ctx["dissented_findings"] = (_dissented_findings(bundle, ctx, decision_of)
                                 if apply and (ctx["checked"] or ctx["checked_inferred"]) else set())
    # 1.20.0 (DEC-98): the held potential per run, the facility the folder and the fingerprint agree on, the folder's PI
    ctx["decision_of"] = decision_of
    ctx["env_convention"] = environment_convention_decision(bundle) if apply else None
    ctx["held_potential"] = _held_potential_facts(bundle, ctx, decision_of) if apply else {}
    ctx["facility"] = facility_identified(bundle, ctx) if apply else None
    ctx["fingerprint_by_run"] = _fingerprint_witness_index(bundle, ctx["facility"])
    ctx["group"] = group_from_folder(bundle, ctx) if apply else None
    ctx["_bundle"] = bundle  # 1.27.0: the common-sense rules read the beamtime's own words (common_sense.py)
    return ctx


def _ai_index(bundle: Mapping, where: Mapping, labels_by_run: Mapping, exclude: frozenset = frozenset()) -> dict:
    """``(kind, id) -> [value]`` of every AI reading of a target that can disagree with a fill (``fill_context``'s
    ``ai``); ``exclude``: interpretation ids left out (1.30.0: the beamtime-wide readings the section rule weighs)."""
    ai: dict[tuple[str, str], list] = {}
    for i in bundle.get("ai_interpretations") or ():
        target = i.get("target") if isinstance(i, Mapping) else None
        if isinstance(target, Mapping):
            if exclude and str(i.get("interpretation_id")) in exclude:
                continue
            key = (str(target.get("kind")), str(target.get("id")))
            rid, path = where.get(key, (None, None))
            if label_reading_no_dissent(i, path, rid, labels_by_run):
                continue  # slice 5d (finding 2, review I4): the name token's label, read as such, is no dissent
            if i.get("strength") == KNOWLEDGE:
                continue  # 1.28.0 (DEC-107): knowledge never stops what the files give (its own rule weighs it)
            # slice 5d (finding 3): a reading that says the parser's locator does not support the value dissents
            # from that value (``None`` states no value: it blocks the fill, ``_ai_disagrees``)
            # 1.30.0: a split electrolyte reading states its PART for the member it reached (reading_value)
            ai.setdefault(key, []).append(None if i.get("strength") == CONTRADICTS_LOCATOR else reading_value(i, path))
    return ai


def reading_quote_problem(i: Mapping, source_of: Mapping) -> str | None:
    """1.19.0 (design item 6): why the STORED quote check of the AI reading ``i`` does not let a fill rest on it, else
    ``None``. A reading fills only when its ``quote_check`` block says the check PASSED, by :data:`QUOTE_CHECKER_ID`, in
    a named reading pass, over the very quote the reading keeps (``quote_sha256``), and every file it names is one of
    the bundle's own sources at the same path with the same ``content_sha256``: a file the import did not read has no
    hash tying it to the bundle, and a block whose hash is not the source's is stale or forged (the validator refuses
    the latter, :func:`quote_check_errors`). A reading WITHOUT the block (an older bundle, ``annotate --target``, a check
    that did not run) never fills."""
    qc = i.get("quote_check")
    if not isinstance(qc, Mapping):
        return "no stored quote check (an older bundle, `annotate --target`, or a load that did not check the quotes)"
    if qc.get("result") != "pass":
        return "its quote check did not pass"
    if qc.get("checker") != QUOTE_CHECKER_ID:
        return f"checked by {qc.get('checker')!r}, not {QUOTE_CHECKER_ID}"
    if not isinstance(qc.get("reading_pass_id"), str) or not qc["reading_pass_id"]:
        return "its quote check names no reading pass"
    quote = i.get("quote")
    if not isinstance(quote, str) or not quote.strip() or (
            hashlib.sha256(quote.encode("utf-8")).hexdigest() != qc.get("quote_sha256")):
        return "the quote it keeps is not the quote that was checked"
    files = [f for f in qc.get("files") or () if isinstance(f, Mapping)]
    if not files:
        return "its quote check names no file"
    for f in files:
        src = source_of.get(f.get("source_id")) if f.get("source_id") is not None else None
        if src is None:
            return "its quote is in a file the import did not read: no hash ties it to this bundle"
        if src.get("relative_path") != f.get("path") or not src.get("content_sha256") or (
                src.get("content_sha256") != f.get("content_sha256")):
            return "its quote check names bytes that are not this bundle's source"
    named = {f.get("source_id") for f in files}
    if any(r.get("source_id") not in named for r in i.get("source_refs") or () if isinstance(r, Mapping)):
        return "it cites a source its quote check did not read"
    if qc.get("reading_sha256") != reading_sha256(i):
        return "the reading is not the one that was checked (reading_sha256)"
    if qc.get("reading_pass_id") != reading_pass_id_of((i.get("model") or {}).get("model_id"), qc.get("findings_sha256")):
        return "its reading-pass id is not the one its model and findings give"
    return None


#: D4: what ``quote_check.reading_sha256`` covers: everything a reading SAYS (its target, value, strength, scope and
#: fields, its citation, its quote) and where its quote was checked (each file's path, source id, bytes and lines).
READING_SHA_FIELDS = ("target", "proposed_value", "strength", "scope", "field_path", "finding_field_path", "run_ids",
                      "source_refs", "excerpt_locator", "source_path", "quote")


def reading_sha256(i: Mapping) -> str:
    """D4 (review I1): the sha256 of a reading as it was checked (:data:`READING_SHA_FIELDS`, and the checked files'
    ``path``, ``source_id``, ``content_sha256`` and ``lines``), in canonical JSON. Written by ``annotate --from-readings
    --apply``, recomputed by the validator: a hand edit of the value, the strength or the scope, or a block copied onto
    another target, no longer matches. It catches an edit or a copy, NOT someone who deliberately recomputes the hashes:
    a bundle is a local file, and nothing in it is signed."""
    qc = i.get("quote_check") if isinstance(i.get("quote_check"), Mapping) else {}
    payload = {k: i.get(k) for k in READING_SHA_FIELDS}
    payload["files"] = [{k: f.get(k) for k in ("path", "source_id", "content_sha256", "lines")}
                        for f in qc.get("files") or () if isinstance(f, Mapping)]
    if isinstance(i.get("anchor"), Mapping):  # 1.28.0: a knowledge reading's anchor is part of what it says
        payload["anchor"] = {k: i["anchor"].get(k) for k in ANCHOR_KEYS if i["anchor"].get(k) is not None}
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def reading_pass_id_of(model_id: Any, findings_sha256: Any) -> str:
    """THE READING PASS's id: ``rp-`` and the first 32 hex digits of the sha256 of the model id, a newline and the
    findings' canonical sha256 (``mutations.findings_sha256``). Deterministic, so the validator recomputes it."""
    digest = hashlib.sha256(f"{model_id}\n{findings_sha256}".encode("utf-8")).hexdigest()
    return f"rp-{digest[:32]}"


def quote_check_errors(i: Mapping, source_of: Mapping) -> list[str]:
    """1.19.0: the CONTRACT errors of an AI reading's stored ``quote_check`` block (the validator's; the schema checks
    its shape): the quote it keeps is not the one checked, or a file it names by a bundle source id is not that source
    (another path, or another ``content_sha256``: stale or forged), or a file at a source's path is named with no source
    id. A failed or unchecked reading is not an error (it never fills); a file the import did not read is not one either
    (it cannot fill: :func:`reading_quote_problem`)."""
    qc = i.get("quote_check")
    if not isinstance(qc, Mapping):
        return []
    iid = i.get("interpretation_id")
    out = []
    quote = i.get("quote")
    if not isinstance(quote, str) or hashlib.sha256(quote.encode("utf-8")).hexdigest() != qc.get("quote_sha256"):
        out.append(f"interpretation: {iid} quote_check.quote_sha256 is not the sha256 of the quote it keeps")
    by_path = {src.get("relative_path"): src for src in source_of.values()}
    for f in qc.get("files") or ():
        sid = f.get("source_id")
        if sid is None:
            if f.get("path") in by_path:
                out.append(f"interpretation: {iid} quote_check names {f.get('path')!r}, a source of this bundle, without "
                           "its source id")
            continue
        src = source_of.get(sid)
        if src is None:
            out.append(f"reference: interpretation {iid} quote_check names unknown source {sid}")
        elif src.get("relative_path") != f.get("path"):
            out.append(f"interpretation: {iid} quote_check names {sid} at {f.get('path')!r}, but that source is "
                       f"{src.get('relative_path')!r}")
        elif src.get("content_sha256") != f.get("content_sha256"):
            out.append(f"interpretation: {iid} quote_check content_sha256 for {sid} is not the bundle's own "
                       "sources[].content_sha256 (a stale or edited check)")
    if qc.get("reading_sha256") != reading_sha256(i):
        out.append(f"interpretation: {iid} quote_check.reading_sha256 is not the sha256 of the reading it keeps (its "
                   "target, value, strength, scope, citation or quote was edited, or the block was copied from another "
                   "reading)")
    if qc.get("reading_pass_id") != reading_pass_id_of((i.get("model") or {}).get("model_id"), qc.get("findings_sha256")):
        out.append(f"interpretation: {iid} quote_check.reading_pass_id is not rp- + sha256(model id, newline, "
                   "findings_sha256)")
    return out


def _reading_context(bundle: Mapping, source_of: Mapping, labels_by_run: Mapping | None = None,
                     exclude: frozenset = frozenset()) -> dict:
    """1.19.0: ``checked`` — ``(kind, id) -> [reading]`` for every AI reading of a candidate or missing value whose stored
    quote check holds (:func:`reading_quote_problem`) and whose strength is ``stated``; ``ai_field`` —
    ``(run_id, path) -> [(target, value)]`` for EVERY AI reading of a candidate or missing value (checked or not: an
    unchecked reading can still disagree); ``run_sources`` — ``run_id -> {source ids}`` of each run's own files (its
    acquisition and scans), for :func:`reading_scope_problem`'s naming gate."""
    where = {("candidate", str(c.get("candidate_id"))): (c.get("run_id"), c.get("target_field_path"))
             for c in bundle.get("candidates") or ()}
    where.update({("missing_value", str(m.get("value_id"))): (m.get("run_id"), m.get("target_field_path"))
                  for m in bundle.get("missing_values") or ()})
    target_of = {("candidate", str(c.get("candidate_id"))): c for c in bundle.get("candidates") or ()}
    target_of.update({("missing_value", str(m.get("value_id"))): m for m in bundle.get("missing_values") or ()})
    checked: dict[tuple[str, str], list] = {}
    checked_inferred: dict[tuple[str, str], list] = {}  # 1.22.0 (DEC-100): what a guess may rest on
    ai_field: dict[tuple, list] = {}
    knowledge: dict[tuple[str, str], list] = {}  # 1.28.0 (DEC-107)
    knowledge_by_path: dict[tuple, list] = {}
    if labels_by_run is None:
        labels_by_run = _sample_labels_by_run(bundle)
    for i in bundle.get("ai_interpretations") or ():
        t = i.get("target") if isinstance(i, Mapping) else None
        if not isinstance(t, Mapping):
            continue
        key = (str(t.get("kind")), str(t.get("id")))
        if key not in where:
            continue
        if exclude and str(i.get("interpretation_id")) in exclude:
            continue  # 1.30.0: a beamtime-wide reading the section rule weighs (weighed_context)
        rid, path = where[key]
        if i.get("strength") == CONTRADICTS_LOCATOR:
            continue  # slice 5d: a locator contradiction speaks of ITS target only (fill_context), and fills nothing
        if i.get("strength") == KNOWLEDGE:
            # 1.28.0 (DEC-107): Claude's general knowledge is weighed by its own rule only (knowledge_refusal), never a
            # reading of the files a fill rests on or a dissent of one
            knowledge.setdefault(key, []).append(i)
            if path:
                knowledge_by_path.setdefault((rid, path), []).append(i)
            continue
        # slice 5d (finding 2, review I4): the name token's label read as such is no dissent (it stays in the checked
        # pools, where fill_value_problem refuses it and says why); a label read from anywhere else still dissents
        if path and not label_reading_no_dissent(i, path, rid, labels_by_run):
            ai_field.setdefault((rid, path), []).append((key, reading_value(i, path)))  # 1.30.0: a split part
        if i.get("strength") == "stated" and reading_quote_problem(i, source_of) is None:
            checked.setdefault(key, []).append(i)
        elif i.get("strength") == "inferred" and reading_quote_problem(i, source_of) is None:
            checked_inferred.setdefault(key, []).append(i)  # 1.22.0: a GUESS at most, never a green fill
    run_sources = {r.get("run_id"): {x for x in [r.get("acquisition_source_id"),
                                                 *(sc.get("source_id") for sc in r.get("scans") or ())] if x}
                   for r in bundle.get("runs") or ()}
    # 1.30.0: every target of a field for a run (or the beamtime), for a split reading's other member (split_problem)
    targets_at: dict[tuple, list] = {}
    for key, (rid, path) in where.items():
        if path in ELECTROLYTE_MEMBERS:
            targets_at.setdefault((rid, path), []).append(key)
    heading_lines = {x.get("source_id"): [int(n) for n in x.get("heading_lines") or ()]
                     for x in (bundle.get("experiment") or {}).get("logbook_sections") or () if isinstance(x, Mapping)}
    # 1.30.0 (review I3): each logbook's headings as written, and the samples each finding's runs belong to
    section_headings = {x.get("source_id"): [(int(h.get("line")), str(h.get("text") or "")) for h in x.get("headings") or ()
                                             if isinstance(h, Mapping) and isinstance(h.get("line"), int)]
                        for x in (bundle.get("experiment") or {}).get("logbook_sections") or ()
                        if isinstance(x, Mapping) and x.get("headings")}
    sample_of = {r.get("run_id"): r.get("sample_id") for r in bundle.get("runs") or () if isinstance(r, Mapping)}
    finding_samples: dict[tuple, set] = {}
    for i in bundle.get("ai_interpretations") or ():
        t = i.get("target") if isinstance(i, Mapping) else None
        if isinstance(t, Mapping) and i.get("finding_id") and i.get("scope") == "runs":
            rid = where.get((str(t.get("kind")), str(t.get("id"))), (None, None))[0]
            if rid is not None:
                finding_samples.setdefault(_finding_key(i), set()).add(sample_of.get(rid) or rid)
    # audit 2 Dec 2026: each run's sample NUMBER, for a heading that names only one. Review of loop 1: the number is the
    # sample's own ``group_token`` (the electrode number its file names carry), never the ``sample-NN`` counter, which is
    # only the group's sort position; and since that token is read by its position in the name, only once the naming is
    # settled (:func:`naming_check`, as :func:`_bound_by_name_number`)
    sample_numbers: dict = {}
    if naming_check(bundle) in NAMING_SETTLED:
        token_of = {s.get("sample_id"): s.get("group_token") for s in bundle.get("samples") or () if isinstance(s, Mapping)}
        for r in bundle.get("runs") or ():
            if isinstance(r, Mapping):
                n = sample_token_number(r.get("group_token") or token_of.get(r.get("sample_id")))
                if n is not None:
                    sample_numbers[r.get("run_id")] = n
    return {"checked": checked, "checked_inferred": checked_inferred, "ai_field": ai_field, "run_sources": run_sources,
            "target_of": target_of, "knowledge": knowledge, "knowledge_by_path": knowledge_by_path,
            "targets_at": targets_at, "medium_words": run_medium_words(bundle), "heading_lines": heading_lines,
            "section_headings": section_headings, "finding_samples": finding_samples, "sample_numbers": sample_numbers}


def _readings_of(bundle: Mapping, decision_of: Mapping) -> dict[tuple[str | None, str], list[tuple[str, Any]]]:
    """``(run_id, path) -> [(candidate id, value)]`` of every candidate a scientist has not REJECTED (rejected
    readings witness nothing). One other reading of the same field for the same run (or the beamtime) whose value
    differs or is none — an open #D local start beside an #E epoch, say — means no fill: the design's "one dissenting
    witness means no fill". For a BEAMTIME value only another beamtime reading counts here; a run's own dissent blocks
    it for that run (:func:`fill_run_blocks`)."""
    conflict_ids_of = conflict_ids_by_candidate(bundle)
    out: dict[tuple[str | None, str], list[tuple[str, Any]]] = {}
    for c in bundle.get("candidates") or ():
        path = c.get("target_field_path")
        if not path:
            continue
        d = candidate_decision(bundle, c, decision_of, conflict_ids_of)
        if d is not None and d.get("decision") == "reject":
            continue
        out.setdefault((c.get("run_id"), path), []).append((c.get("candidate_id"), c.get("value")))
    return out


def _other_reading_dissents(c: Mapping, ctx: Mapping) -> bool:
    return _field_dissents(c.get("run_id"), c.get("target_field_path"), c.get("candidate_id"), c.get("value"), ctx)


def _field_dissents(rid: str | None, path: str | None, own_id: str | None, value: Any, ctx: Mapping) -> bool:
    """Whether another undecided-or-confirmed reading (a candidate no scientist rejected) of ``path`` for run ``rid`` —
    or for the beamtime — other than ``own_id`` is open (no value) or states another value than ``value``: ONE dissent
    means no fill. A BEAMTIME value is refused only by another beamtime reading: a run's own open or differing reading
    blocks it for that run alone (:func:`fill_run_blocks`), so the groups without such a run still take it."""
    readings = ctx["readings_of"]
    pools = ([readings.get((None, path), [])] if rid is None
             else [readings.get((rid, path), []), readings.get((None, path), [])])
    return any(cid != own_id and (v is None or not _same_fill_value(path, v, value))
               for pool in pools for cid, v in pool)


def fill_run_blocks(bundle: Mapping, decision_of: Mapping | None = None) -> dict[str, dict[str, list[tuple]]]:
    """``{composer path: {run_id: [(kind, target id, value, decision kind or None)]}}``: every RUN-level candidate and
    missing value of a field, with its governing decision. What a BEAMTIME-wide fill cannot reach for a run
    (:func:`runs_a_fill_cannot_reach`); the composer (``records.compose_group``) and the questions
    (``questions.group_unusable_fills``) both read it, so they agree."""
    from .records import FIELD_REMAP  # local: records imports this module

    if decision_of is None:
        decision_of = _decisions_by_target(bundle.get("scientist_decisions") or ())
    conflict_ids_of = conflict_ids_by_candidate(bundle)
    out: dict[str, dict[str, list[tuple]]] = {}
    dk: dict[tuple[str, str], str | None] = {}
    where: dict[tuple[str, str], tuple] = {}
    for kind, section, key in (("candidate", "candidates", "candidate_id"), ("missing_value", "missing_values", "value_id")):
        for o in bundle.get(section) or ():
            path, rid = o.get("target_field_path"), o.get("run_id")
            if not path or rid is None:
                continue
            d = (candidate_decision(bundle, o, decision_of, conflict_ids_of) if kind == "candidate"
                 else decision_of.get((kind, o[key])))
            out.setdefault(FIELD_REMAP.get(path, path), {}).setdefault(rid, []).append(
                (kind, o[key], o.get("value") if kind == "candidate" else None, (d or {}).get("decision")))
            dk[(kind, str(o[key]))] = (d or {}).get("decision")
            where[(kind, str(o[key]))] = (FIELD_REMAP.get(path, path), rid, o[key])
    # 1.19.0 (FILL_RULE_SET 2): A RUN'S OWN AI READING is one of its readings too: a reading of the run's own target that
    # states another value stops a beamtime-wide fill for that run (``("reading", target id, value, its target's
    # decision)``), so a group is never composed with a beamtime value its own run's reading contradicts
    for i in bundle.get("ai_interpretations") or ():
        t = i.get("target") if isinstance(i, Mapping) else None
        at = where.get((str((t or {}).get("kind")), str((t or {}).get("id")))) if isinstance(t, Mapping) else None
        if at is None or i.get("proposed_value") is None:
            continue
        p, rid, tid = at
        out[p][rid].append(("reading", tid, i.get("proposed_value"), dk.get((t["kind"], str(t["id"])))))
    return out


def runs_a_fill_cannot_reach(rows_by_run: Mapping[str, Sequence[tuple]], path: str, value: Any) -> dict[str, list[str]]:
    """``{run_id: [the run's own target ids that stop it]}`` for a BEAMTIME-wide fill of ``value`` at ``path``: a run
    with a scientist's decision on its own target for the field (a ``defer`` included: a decision always wins; a
    ``reject`` of a reading is no statement about the value), or with an undecided reading of its own that is open
    (no value) or differs. Such a run takes no fill; its group is asked."""
    out: dict[str, list[str]] = {}
    for rid, rows in rows_by_run.items():
        why = list(dict.fromkeys(
            tid for kind, tid, v, dk in rows
            if dk != "reject" and (dk is not None
                                   or (kind in ("candidate", "reading")
                                       and (v is None or not _same_fill_value(path, v, value))))))
        if why:
            out[rid] = why
    return out


def _disputed(bundle: Mapping) -> set[tuple[str | None, str]]:
    """``(run_id, path)`` pairs the SOURCES DISAGREE about: a conflicting candidate's, and every run a conflict names
    (with its candidate's path). A fill never applies there, even to another candidate of the same run and field (an
    epoch start time beside an open #D / #E disagreement, say): the scientist is asked."""
    path_of = {c.get("candidate_id"): c.get("target_field_path") for c in bundle.get("candidates") or ()}
    # slice 5f (DEC-105): a disagreement only in writing the field's own unit ("9175.4" / "9175.4 eV") is none
    unit_only = {cf.get("candidate_id") for cf in bundle.get("conflicts") or ()
                 if unit_only_conflict(cf, path_of.get(cf.get("candidate_id")))}
    out: set[tuple[str | None, str]] = set()
    for c in bundle.get("candidates") or ():
        if (c.get("extracted_state") == STATE_CONFLICTING and c.get("target_field_path")
                and c.get("candidate_id") not in unit_only):
            out.add((c.get("run_id"), c["target_field_path"]))
    for cf in bundle.get("conflicts") or ():
        path = path_of.get(cf.get("candidate_id"))
        if path and cf.get("candidate_id") not in unit_only:
            for rid in cf.get("run_ids") or [None]:
                out.add((rid, path))
    return out


def _real_conflict_ids(bundle: Mapping) -> dict[str, list[str]]:
    """:func:`conflict_ids_by_candidate` without the conflicts that are only a unit spelling (:func:`unit_only_conflict`)."""
    path_of = {c.get("candidate_id"): c.get("target_field_path") for c in bundle.get("candidates") or ()}
    out: dict[str, list[str]] = {}
    for c in bundle["conflicts"]:
        if not unit_only_conflict(c, path_of.get(c.get("candidate_id"))):
            out.setdefault(c.get("candidate_id"), []).append(c["conflict_id"])
    return out


#: slice 5f (re-review): unit words a bare reading may carry when the conflict names no field (an emission energy)
_BARE_UNIT_WORDS = frozenset({"v", "mv", "ev", "kev", "mev", "k", "m", "mm", "s", "ms", "min", "ma", "ua", "nm"})
_BARE_NUMBER_UNIT = re.compile(r"^\s*([-+]?(?:\d+\.?\d*|\.\d+))\s*([A-Za-z]+)?\s*$")
#: one environment in two words: a measurement with no electrolyte, or dry, is ex situ (DEC-70)
_EX_SITU_WORDS = frozenset({"exsitu", "noelectrolyte", "dry", "dried"})


def _readings_one_number_one_unit(vals: Sequence[Any]) -> bool:
    """The readings are ONE number, written with and without a single unit word (``9175.4`` / ``9175.4 eV``)."""
    nums, units = set(), set()
    for v in vals:
        if isinstance(v, bool):
            return False
        if isinstance(v, (int, float)):
            nums.add(float(v))
            continue
        m = _BARE_NUMBER_UNIT.match(str(v)) if v is not None else None
        if m is None:
            return False
        nums.add(float(m.group(1)))
        if m.group(2):
            if m.group(2).casefold() not in _BARE_UNIT_WORDS:
                return False
            units.add(m.group(2).casefold())
    return len(vals) >= 2 and len(nums) == 1 and len(units) == 1


def _engine_unit_spelling(candidate: Mapping | None) -> bool:
    """The grouping engine's own tag on the conflict's candidate (``same_value_different_unit_spelling``)."""
    if not isinstance(candidate, Mapping):
        return False
    from .grouping import _unit_spelling_misread

    return _unit_spelling_misread(candidate) is not None


def condition_readings_agree(vals: Sequence[Any]) -> bool:
    """Slice 5f (re-review): readings of one condition that are one value in two spellings: one number with and without
    its unit, or one environment (``NoElectrolyte``, ``dry`` and ``ex_situ`` are ex situ)."""
    # 1.27.0: a group basis keeps a reading JSON-encoded ('"dry"', '"ex_situ"'): it is the same word
    vals = [v[1:-1] if isinstance(v, str) and len(v) >= 2 and v[0] == v[-1] == '"' else v for v in vals if v is not None]
    if len(vals) < 2:
        return False
    if _readings_one_number_one_unit(vals):
        return True
    words = {re.sub(r"[\s_\-]+", "", str(v)).casefold() for v in vals}
    words = {"exsitu" if any(w.startswith(x) for x in _EX_SITU_WORDS) else w for w in words}
    return len(words) == 1 and "exsitu" in words


def unit_only_conflict(cf: Mapping, path: str | None) -> bool:
    """Slice 5f (DEC-105): a conflict whose readings are ONE value written with and without the field's own unit
    (``records.unit_only_equal``: "9175.4" and "9175.4 eV" for an eV field): no disagreement of the sources."""
    if not isinstance(cf, Mapping):
        return False
    vals = [r.get("value") for r in cf.get("readings") or () if isinstance(r, Mapping)]
    if not path:
        # re-review: a conflict that names no field (an emission energy): one number with and without one unit word
        return _readings_one_number_one_unit(vals)
    from .records import unit_only_equal

    if len(vals) < 2 or any(v is None for v in vals):
        return False
    return all(_same_fill_value(path, vals[0], v) for v in vals[1:]) and any(
        unit_only_equal(path, vals[0], v) for v in vals[1:])


def _ai_disagrees(ctx: Mapping, key: tuple[str, str], path: str | None, value: Any) -> bool:
    """An AI reading of this target that does not state ``value`` (another value, or none): it blocks a fill. A
    reading that states the same value does not."""
    return any(not (v is not None and _same_fill_value(path, v, value)) for v in ctx["ai"].get(key, ()))


def _technique_suggestion(candidate: Mapping) -> bool:
    """The build's own instrument-configuration rule (1.14.0, ``suggestions.TECHNIQUE_RULE_ID``): one beamtime
    candidate for ``system.technique``, VALUED only when every run that records the technique states the same one,
    and held for review only because the readers mark every build-time suggestion so. It is THIS build's rule about
    THESE files (not a convention another beamtime resolved), so :data:`FILL_PARSER_EXACT_RULE_ID` counts it."""
    return (candidate.get("statement_key") == "technique_from_configuration"
            and _rule_id(candidate.get("rule")) == "isaac.suggest.technique_from_configuration.v1"
            and candidate.get("target_field_path") == "system.technique" and candidate.get("run_id") is None)


def _derive_rule_ids(c: Mapping) -> set[str]:
    """The rule ids of every ``derive`` step on the candidate's file witnesses (a value an engine rule derived)."""
    return {n.get("rule_id") for e in c.get("evidence") or () if e.get("method") != "ai_interpretation"
            for n in e.get("normalization") or () if isinstance(n, Mapping) and n.get("step") == "derive"}


def _inferred_derive_rule_ids(c: Mapping) -> set[str]:
    """The ``derive`` steps that are INFERENCE, not reading: one whose rule is not the SAME witness's own reading
    (normalize) rule, or one of the registered inference conventions (:data:`STORED_CONVENTION_RULES`). A reader
    that maps its own term to the vocabulary writes a normalize step and then a derive step under ONE rule id (the
    DEC-71 logbook lexicon, identified by its rule ids, :func:`_logbook_rule_ids`: a logbook flow-cell statement ->
    ``flow_cell`` under ``bl15.notes.cell_type_statement.v1``): that is the reader reading, and counts as a reading."""
    out: set[str] = set()
    lexicon = _logbook_rule_ids()
    for e in c.get("evidence") or ():
        if e.get("method") == "ai_interpretation":
            continue
        steps = [n for n in e.get("normalization") or () if isinstance(n, Mapping)]
        own = {n.get("rule_id") for n in steps if n.get("step") != "derive"}
        for n in steps:
            rid = n.get("rule_id")
            if n.get("step") != "derive":
                continue
            if rid in STORED_CONVENTION_RULES or not (rid in own and rid in lexicon):
                out.add(rid)
    return out


def _fill_exclusions_pass(bundle: Mapping, c: Mapping, ctx: Mapping) -> bool:
    """THE EXCLUSIONS every candidate fill rule shares (:data:`FILL_PARSER_EXACT_RULE`,
    :data:`FILL_STORED_CONVENTION_RULE`). Every exclusion is a test (``test_local_import_fill_first.py``)."""
    from .records import RUN_ONLY_PATHS  # local: records imports this module

    path, value = c.get("target_field_path"), c.get("value")
    sb = c.get("state_basis") or {}
    if sb.get("review_status") == "resolved" or sb.get("resolved_by_rule") is not None or c.get("standing_resolution"):
        return False  # a convention rule or standing resolution confirmed on ANOTHER beamtime
    if sb.get("unresolved_reason") is not None or sb.get("not_proposable_reason") in HELD_REASONS:
        return False  # a disagreement, or a beamtime-wide / passing-mention hold
    if path in PARSER_EXACT_NEVER_FILLS:
        return False
    if is_local_clock_start(c) or c.get("local_clock") or any(
            isinstance(n, Mapping) and n.get("step") in (LOCAL_CLOCK_READ_STEP, LOCAL_CLOCK_CONVERT_STEP)
            for e in c.get("evidence") or () for n in e.get("normalization") or ()):
        return False  # a local clock time: its zone is the scientist's statement, never inferred
    if c.get("run_id") is None and path in RUN_ONLY_PATHS:
        return False  # DEC-69: a beamtime fact never fills a run-level field
    witnesses = [e for e in c.get("evidence") or () if e.get("method") != "ai_interpretation"]
    if not witnesses or any(e.get("relation") == "contradicts" for e in witnesses):
        return False
    if any(passing_witness_term(c, e) is not None for e in witnesses):
        return False  # a cell named only in passing
    if ctx.get("real_conflict_ids_of", ctx["conflict_ids_of"]).get(c.get("candidate_id")):
        return False  # a conflict names it: the sources disagree somewhere about it
    disputed = ctx["disputed"]
    if (c.get("run_id"), path) in disputed or (None, path) in disputed or (
            c.get("run_id") is None and any(p == path for _, p in disputed)):
        return False  # the sources disagree about this field for this run (or the beamtime): asked, never filled
    if _other_reading_dissents(c, ctx):
        return False  # another reading of the same field for this run is open or differs: one dissent, no fill
    if not ctx["naming_settled"] and any(_position_dependent(e) or _bound_by_name_number(e)
                                         for e in witnesses if e.get("relation") == "supports"):
        return False  # a file-name number read by its POSITION (or a logbook line bound to its run only through one)
        #               before the naming is settled (naming_check)
    if _ai_disagrees(ctx, ("candidate", str(c.get("candidate_id"))), path, value):
        return False
    if fill_value_problem(path, value, c.get("run_id"), ctx) is not None:
        return False  # 1.19.0: a sample's own label as its material; an electrolyte name carrying a concentration
    return value_problem(path, value) is None  # a value its field refuses is asked, never filled


def _candidate_fillable(c: Mapping, ctx: Mapping) -> bool:
    path = c.get("target_field_path")
    return (c.get("kind") == "field" and bool(path) and c.get("value") is not None and "[]" not in path
            and path in ctx["writable"])


def parser_exact_applies(bundle: Mapping, c: Mapping, ctx: Mapping) -> bool:
    """:data:`FILL_PARSER_EXACT_RULE`, for ONE undecided candidate: STRICTLY a deterministic reading (determinism
    ``deterministic``, no ``derive`` step of an engine rule; this build's own technique rule is the one derived value
    it counts), then the shared exclusions."""
    from .suggestions import TECHNIQUE_RULE_ID  # local: suggestions imports this module

    if not _candidate_fillable(c, ctx):
        return False
    sb = c.get("state_basis") or {}
    extracted = c.get("extracted_state")
    technique = extracted == STATE_NEEDS_REVIEW and _technique_suggestion(c)
    if extracted != STATE_CANDIDATE_EXTRACTED and not technique:
        return False
    if sb.get("determinism") != "deterministic":
        return False  # an inferred value (a stored convention's): isaac.fill.stored_convention.v1, if it is one
    if _inferred_derive_rule_ids(c) - ({TECHNIQUE_RULE_ID} if technique else set()):
        return False  # a value an engine rule INFERRED is not a reading (a reader's own term mapping is one)
    return _fill_exclusions_pass(bundle, c, ctx)


def stored_convention_applies(bundle: Mapping, c: Mapping, ctx: Mapping) -> str | None:
    """:data:`FILL_STORED_CONVENTION_RULE`, for ONE undecided candidate: the convention's rule id when the
    candidate's value is what one of :data:`STORED_CONVENTION_RULES` derived (its own rule, and every ``derive`` step
    names it), then the shared exclusions; else ``None``."""
    if not _candidate_fillable(c, ctx) or c.get("extracted_state") != STATE_CANDIDATE_EXTRACTED:
        return None
    rid = _rule_id(c.get("rule"))
    if rid not in STORED_CONVENTION_RULES or not (_derive_rule_ids(c) <= {rid}):
        return None
    return rid if _fill_exclusions_pass(bundle, c, ctx) else None


# --- the reading rule (1.19.0, slice 2 of DEC-96, DEC-97) -----------------------------------------------------------


def reading_run_level(path: str, ctx: Mapping) -> bool:
    """DEC-69 FOR READINGS (design item 3, review I2/I3): whether a reading scoped to the WHOLE beamtime may never fill
    ``path``, nor a beamtime-level target of it: ``records.RUN_ONLY_PATHS`` (environment, reaction, cell type) and the
    composer's name for each (``records.FIELD_REMAP``), every ``context.reaction.*`` field, the run's measurement
    conditions (the potential and current set-points, the potential scale, the control mode), and every ``sample.*``
    field — a beamtime statement about ONE sample must not fill every sample — unless the beamtime has exactly one
    sample (``ctx["one_sample"]``: every measurement run has the same sample id and the same file-name sample token),
    when a statement about the beamtime's sample is a statement about every run's. Only a reading scoped to the runs it
    names fills these, on those runs."""
    from .records import FIELD_REMAP, RUN_ONLY_PATHS  # local: records imports this module

    if path in RUN_ONLY_PATHS or path in {FIELD_REMAP.get(p, p) for p in RUN_ONLY_PATHS}:
        return True
    if path.startswith("context.reaction.") or path in (
            "context.electrochemistry.potential_setpoint_V", CURRENT_SETPOINT_PATH,
            "context.electrochemistry.potential_scale", CONTROL_MODE_PATH):
        return True
    return path.startswith("sample.") and not ctx.get("one_sample")


def reading_never_fills(path: str | None) -> bool:
    """The fields no reading fills (the review's exclusions, adopted for slice 1, kept for readings): the potential scale
    and the control mode (:data:`PARSER_EXACT_NEVER_FILLS`), and any time (a ``*_utc`` field: a time a file states is
    on its clock, whose zone is the scientist's statement, never inferred)."""
    return not path or path in PARSER_EXACT_NEVER_FILLS or path.endswith("_utc")


def reading_scope_problem(i: Mapping, obj: Mapping, path: str, ctx: Mapping) -> str | None:
    """Why the checked reading ``i`` may not fill ``obj`` (its target) for its scope, else ``None``. DEC-69 (design item
    3): a reading scoped to the whole beamtime (``scope: experiment``) never fills a run-level field
    (:func:`reading_run_level`), and no beamtime-level target of one is ever filled by a reading; and one target of
    such a finding dissenting means it fills none (:func:`_dissented_findings`, review I4). A reading scoped to the runs
    it names fills only those runs' own targets (its targets are theirs by construction,
    ``suggestions.readings_to_interpretations``). THE NAMING GATE: a runs-scoped reading whose quote is in a file that
    is NOT one of the run's own files (a logbook, a readme) was bound to the run by the READER, through the run's name
    (the reader matched "sample 3" to the names it took the sample number from): as with a logbook section bound only
    by the name's sample number (:func:`_bound_by_name_number`), it fills only once the naming is settled
    (:func:`naming_check`). A quote in the run's own acquisition file needs no name to reach it. A reading with no scope
    recorded (written before 1.19.0) never fills, nor one offered unsplit on several fields unless 1.30.0's split rule
    splits it (:func:`split_problem`)."""
    scope = i.get("scope")
    if scope not in ("experiment", "runs"):
        return "no scope recorded"
    if i.get("finding_field_path"):
        problem = split_problem(i, obj, path, ctx)  # 1.30.0: one plain statement is split by rule; anything else is not
        if problem is not None:
            return problem
    run_level = reading_run_level(path, ctx)
    rid = obj.get("run_id")
    if run_level and (scope == "experiment" or rid is None):
        return "DEC-69: a beamtime reading never fills a run-level or sample field"
    if scope == "experiment" and _finding_key(i) in ctx.get("dissented_findings", ()):
        return "another target of the same beamtime finding dissents: it fills none"
    if scope == "runs":
        if rid is None:
            return "a reading of named runs fills only those runs"
        files = {f.get("source_id") for f in (i.get("quote_check") or {}).get("files") or ()}
        if not ctx["naming_settled"] and not files <= ctx["run_sources"].get(rid, set()):
            return "bound to its run by the run's name, before the naming is settled"
    return None


def reading_split(i: Mapping) -> dict | None:
    """1.30.0: the split (:func:`reading_tie.electrolyte_split`) of a reading offered unsplit on the electrolyte's
    members, else ``None`` (any other reading, or a value that is not one plain statement)."""
    if not isinstance(i, Mapping) or i.get("finding_field_path") != ELECTROLYTE_PATH:
        return None
    from .reading_tie import electrolyte_split

    return electrolyte_split(i.get("proposed_value"))


def reading_value(i: Mapping, path: str | None) -> Any:
    """1.30.0: what the reading ``i`` says for the member ``path`` it reached: the part of a split electrolyte reading
    (:data:`FILL_ELECTROLYTE_SPLIT_RULE`), else its ``proposed_value`` as it is. Every comparison of a reading with a
    value (a fill, a dissent) reads it through this."""
    v = i.get("proposed_value") if isinstance(i, Mapping) else None
    if path in ELECTROLYTE_MEMBERS and isinstance(i, Mapping) and i.get("finding_field_path") == ELECTROLYTE_PATH:
        from .reading_tie import split_part

        part = split_part(v, str(path))
        if part is not None:
            return part
    return v


def split_problem(i: Mapping, obj: Mapping, path: str, ctx: Mapping) -> str | None:
    """1.30.0: why the reading ``i``, offered unsplit on several fields, may not fill its member ``path`` of ``obj``,
    else ``None``. Only a reading of the electrolyte as a whole whose value is one plain statement is split
    (:data:`FILL_ELECTROLYTE_SPLIT_RULE`); anything else keeps :data:`UNSPLIT_REFUSAL`. A split reading is ONE
    statement about both members, so it fills neither while the OTHER member of the same run (or the beamtime) is read,
    given or answered otherwise: a conflict is never settled by a reading, half of it included."""
    got = reading_split(i)
    if got is None or path not in ELECTROLYTE_MEMBERS:
        return UNSPLIT_REFUSAL
    from .reading_tie import split_part

    rid = obj.get("run_id")
    medium = medium_disagreement(got["name"], (ctx.get("medium_words") or {}).get(rid, ()))
    if medium is not None:
        return medium["reason"]
    value = i.get("proposed_value")
    decision_of = ctx.get("decision_of") or {}
    bundle = ctx.get("_bundle")
    for other in ELECTROLYTE_MEMBERS:
        if other == path:
            continue
        part = split_part(value, other)
        said = f"the electrolyte's {other.rsplit('.', 1)[-1].replace('_', ' ')}"
        pools = [(rid, other)] + ([(None, other)] if rid is not None else [])
        for p in pools:
            if any(v is None or not _same_fill_value(other, v, part) for _, v in (ctx.get("ai_field") or {}).get(p, ())):
                return f"{said} is read otherwise for this run: one statement, so neither part fills"
            if any(v is not None and not _same_fill_value(other, v, part) for _, v in (ctx.get("readings_of") or {}).get(p, ())):
                return f"{said} is given otherwise by a file for this run: one statement, so neither part fills"
            for key in (ctx.get("targets_at") or {}).get(p, ()):
                o = (ctx.get("target_of") or {}).get(key)
                if o is None:
                    continue
                d = (candidate_decision(bundle, o, decision_of, ctx.get("conflict_ids_of")) if key[0] == "candidate"
                     and bundle is not None else decision_of.get(key))
                if d is None or d.get("decision") in NEUTRAL_DECISIONS:
                    continue
                final = final_value(o.get("value") if key[0] == "candidate" else None, d, o.get("readings"))
                if d.get("decision") == "reject" or final is None or not _same_fill_value(other, final, part):
                    return f"{said} was answered otherwise for this run: one statement, so neither part fills"
    return None


def split_tolerates(c: Mapping, split_value: Any) -> bool:
    """1.30.0 (the coordinator's real-beamtime finding, 2 Dec 2026; review C1): whether the BEAMTIME parser candidate
    ``c`` does not stand against a RUNS-scoped split electrolyte reading of ``split_value``, ON POSITIVE AGREEMENT
    ONLY. ``c`` is beamtime-scoped (no run), has no value and the engine marks it not proposable (a sentence it records
    but reads no value from, e.g. "In ALL experiments we used 0.1 M KOH …"); its observed literals state at least one
    concentration with a word (:func:`reading_tie.statement_mentions`: ``0.1 M KOH``, ``0.5 M sulfuric acid``, ``KOH
    0.1 M``), EVERY such statement is the reading's name (without case) and concentration, and no word of them is
    another formula of the acid / base lists (without case). Anything it cannot read so — no statement, a word that is
    not the reading's name, ``KOH (1 M)`` — still dissents. Every other candidate and field is unchanged."""
    from .reading_tie import electrolyte_split, mention_agrees, statement_mentions

    got = electrolyte_split(split_value)
    if got is None or c.get("run_id") is not None or c.get("value") is not None:
        return False
    if (c.get("state_basis") or {}).get("proposable") is not False:
        return False
    listed = {n.casefold() for n in CLEAR_ACID_ELECTROLYTES | CLEAR_BASE_ELECTROLYTES} - {got["name"].casefold()}
    mentions = []
    for literal in c.get("observed_literals") or ():
        mentions += statement_mentions(literal)
        if {w.casefold() for w in re.findall(r"[A-Za-z][A-Za-z0-9()]*", str(literal))} & listed:
            return False
    return bool(mentions) and all(mention_agrees(m, got) for m in mentions)


def electrolyte_class(name: Any) -> str | None:
    """1.30.0: ``"acid"`` or ``"base"`` for a name on :data:`CLEAR_ACID_ELECTROLYTES` / :data:`CLEAR_BASE_ELECTROLYTES`,
    else ``None`` (no check)."""
    return "acid" if name in CLEAR_ACID_ELECTROLYTES else "base" if name in CLEAR_BASE_ELECTROLYTES else None


def medium_word_class(word: Any) -> str | None:
    """1.30.0: ``"acid"`` or ``"base"`` for a file name's medium word (:data:`FILE_NAME_ACID_WORDS`,
    :data:`FILE_NAME_BASE_WORDS`), else ``None``."""
    w = str(word or "").strip().casefold()
    return "acid" if w in FILE_NAME_ACID_WORDS else "base" if w in FILE_NAME_BASE_WORDS else None


def run_medium_words(bundle: Mapping) -> dict[str, list[tuple[str, str]]]:
    """1.30.0: ``run_id -> [(word, file)]``: the medium word each run's OWN file names write, as the file-name reader
    read it (a deterministic witness of an ``electrolyte_or_medium`` candidate cited at a file-name token), for the
    acid / base safety check of a split (:func:`medium_disagreement`)."""
    out: dict[str, list[tuple[str, str]]] = {}
    for c in bundle.get("candidates") or ():
        rid = c.get("run_id")
        if not rid or c.get("statement_key") != "electrolyte_or_medium":
            continue
        for e in c.get("evidence") or ():
            if (e.get("method") == "deterministic_parser" and str(e.get("locator") or "").casefold().startswith(
                    ("filename", "file name")) and medium_word_class(e.get("literal_value")) is not None):
                pair = (str(e.get("literal_value")), str(e.get("relative_path") or ""))
                if pair not in out.setdefault(rid, []):
                    out[rid].append(pair)
    return out


def medium_disagreement(name: Any, words: Sequence[tuple[str, str]]) -> dict | None:
    """1.30.0: the acid / base safety check of a split: ``{word, file, name, said, reason}`` when the run's own file
    name says ``acid`` and the split name is a clear base, or says ``base`` / ``alkaline`` and it is a clear acid; else
    ``None`` (a consistent pair, or a name or word neither list holds)."""
    kind = electrolyte_class(name)
    if kind is None:
        return None
    for word, file in words:
        other = medium_word_class(word)
        if other is not None and other != kind:
            said = "an acid" if kind == "acid" else "a base"
            return {"word": word, "file": file, "name": name, "said": said,
                    "reason": (f"the run's own file name says '{word}' ({file}), and the reading names {name}, {said}: "
                               "they disagree, so neither the name nor the concentration fills (asked with both)")}
    return None


def electrolyte_disagreements(bundle: Mapping) -> dict[str, list[str]]:
    """1.30.0: ``target id -> [sentence]`` for each electrolyte member target a split reading reached on a run whose
    own file name says the other kind of medium (:func:`medium_disagreement`): what a question and the review page say
    beside it, the file name's word and the reading, so the scientist sees why it is asked."""
    words = run_medium_words(bundle)
    if not words:
        return {}
    where = {("candidate", str(c.get("candidate_id"))): c.get("run_id") for c in bundle.get("candidates") or ()}
    where.update({("missing_value", str(m.get("value_id"))): m.get("run_id") for m in bundle.get("missing_values") or ()})
    out: dict[str, list[str]] = {}
    for i in bundle.get("ai_interpretations") or ():
        got = reading_split(i)
        t = i.get("target") if isinstance(i, Mapping) else None
        if got is None or not isinstance(t, Mapping):
            continue
        rid = where.get((str(t.get("kind")), str(t.get("id"))))
        found = medium_disagreement(got["name"], words.get(rid, ()))
        if found is None:
            continue
        where_read = ", ".join(str(x) for x in (i.get("source_path"), i.get("excerpt_locator")) if x)
        sentence = (f"The file name {found['file']} says '{found['word']}', but a reading of "
                    f"{where_read or 'the files'} says '{i.get('proposed_value')}' ({found['name']} is {found['said']}): "
                    "they disagree, so the electrolyte is asked.")
        if sentence not in out.setdefault(str(t.get("id")), []):
            out[str(t.get("id"))].append(sentence)
    return out


def split_pair_problem(bundle: Mapping, kind: str, obj: Mapping, path: str, ctx: Mapping) -> str | None:
    """1.30.0: ONE STATEMENT, BOTH MEMBERS, decided TOGETHER from the inputs. Why a part of a split electrolyte reading
    may not fill member ``path`` of ``obj`` because of the OTHER member, else ``None``. The other member's own target(s)
    for the same run (a candidate or a missing value, whichever the run has) are judged by their OWN gates only — what
    :func:`fill_rule_for` gives them with this pairing switched off (``ctx["_split_nopair"]``), never their stored or
    derived fill — and the scientist's decision on them: one must end up holding the agreeing part. So the pair fills
    both or neither on the first derivation, whatever the order, and whatever keeps one member from filling (a conflict,
    another reading, a deferral, a gate of its own) keeps the other unfilled too; the refusal names that reason.
    Memoised per target in ``ctx`` (the answer depends on the inputs only)."""
    if ctx.get("_split_nopair"):
        return None
    from .reading_tie import split_part

    key = (kind, str(obj.get("candidate_id") if kind == "candidate" else obj.get("value_id")))
    cache = ctx.setdefault("_split_pair", {})
    if key in cache:
        return cache[key]
    readings = [i for i in (*((ctx.get("checked") or {}).get(key) or ()), *((ctx.get("checked_inferred") or {}).get(key) or ()))
                if reading_split(i) is not None]
    if not readings:
        return None
    value = readings[0].get("proposed_value")
    rid = obj.get("run_id")
    decision_of = ctx.get("decision_of") or {}
    problem = None
    for other in ELECTROLYTE_MEMBERS:
        if other == path:
            continue
        part = split_part(value, other)
        said = f"the electrolyte's {other.rsplit('.', 1)[-1].replace('_', ' ')}"
        held, why = False, None
        targets = (ctx.get("targets_at") or {}).get((rid, other), ())
        for skey in targets:
            o = (ctx.get("target_of") or {}).get(skey)
            if o is None:
                continue
            d = (candidate_decision(bundle, o, decision_of, ctx.get("conflict_ids_of")) if skey[0] == "candidate"
                 else decision_of.get(skey))
            if d is not None:
                final = final_value(o.get("value") if skey[0] == "candidate" else None, d, o.get("readings"))
                if d.get("decision") not in NEUTRAL_DECISIONS and final is not None and _same_fill_value(other, final, part):
                    held = True
                else:
                    why = why or ("the scientist deferred it" if d.get("decision") in NEUTRAL_DECISIONS
                                  else "the scientist answered it otherwise")
                continue
            ctx["_split_nopair"] = True  # its OWN gates: never this pairing, never its derived state
            try:
                got = fill_rule_for(bundle, skey[0], o, None, ctx)
                if (got is not None and got[0] in ELECTROLYTE_WEIGHT_RULES and not ctx.get("_weighing")
                        and _same_fill_value(other, got[1], part)):
                    why = why or "it rests on the evidence weighed (the run's own section, or its file names' word)"
                    continue  # both parts are then weighed, yellow (never one green beside one weighed)
                if got is not None and _same_fill_value(other, got[1], part):
                    held = True
                elif got is not None:
                    why = why or f"another rule fills it with {got[1]!r}"
                else:
                    why = why or own_fill_refusal(bundle, skey[0], o, ctx)
            finally:
                ctx["_split_nopair"] = False
        if not targets:
            why = "the run has no place for it"
        if not held:
            problem = f"{said} of the same statement cannot fill for this run ({why}): one statement, so neither part fills"
            break
    cache[key] = problem
    return problem


def own_fill_refusal(bundle: Mapping, kind: str, obj: Mapping, ctx: Mapping) -> str:
    """1.30.0: why no reading fills ``obj`` (its stated readings' gate, else its inferred readings', else that it has
    none), for a split pair's refusal to name."""
    key = (kind, str(obj.get("candidate_id") if kind == "candidate" else obj.get("value_id")))
    if (ctx.get("checked") or {}).get(key):
        if (why := reading_fill_refusal(bundle, kind, obj, ctx)) is not None:
            return why
    if (ctx.get("checked_inferred") or {}).get(key):
        return guess_refusal(bundle, kind, obj, ctx) or "it is not filled"
    return "no checked reading of it"


def _pair_usable(bundle: Mapping, kind: str, obj: Mapping, path: str, ctx: Mapping,
                 usable: list[Mapping]) -> list[Mapping]:
    """1.30.0: ``usable`` without its split readings when :func:`split_pair_problem` stops them (a reading of the
    member itself still fills as it always did)."""
    if path not in ELECTROLYTE_MEMBERS or not any(reading_split(i) is not None for i in usable):
        return usable
    if split_pair_problem(bundle, kind, obj, path, ctx) is None:
        return usable
    return [i for i in usable if reading_split(i) is None]


def _quote_line(i: Mapping) -> tuple[Any, int | None, str]:
    """``(source id, first line, file)`` of a checked reading's quote, from its stored quote check (its first file)."""
    places = _quote_places(i)
    if not places:
        return None, None, str(i.get("source_path") or "")
    sid, first, _last, file = places[0]
    return sid, first, file


def _quote_places(i: Mapping) -> list[tuple[Any, int | None, int | None, str]]:
    """1.30.0 (review M3): ``[(source id, first line, last line, file)]`` for EVERY file a reading's quote check found
    the quote in."""
    qc = i.get("quote_check") if isinstance(i.get("quote_check"), Mapping) else {}
    out = []
    for f in (qc.get("files") or ()) if isinstance(qc, Mapping) else ():
        if not isinstance(f, Mapping):
            continue
        lines = [int(n) for n in f.get("lines") or () if isinstance(n, int)]
        out.append((f.get("source_id"), min(lines) if lines else None, max(lines) if lines else None,
                    str(f.get("path") or i.get("source_path") or "")))
    return out


def own_section_reading(i: Mapping, ctx: Mapping, rid: Any = None) -> bool:
    """1.30.0 (DEC-107's own-section test; review I3, M3): whether a CHECKED runs-scoped reading quotes run ``rid``'s
    OWN section of a logbook: every file its quote check found the quote in is a logbook with sample sections whose
    heading texts the import kept (``logbook_sections[].headings``), the quote's lines all sit inside ONE section (after
    its heading, before the next), that section's heading names one of the run's own sample labels
    (:func:`sample_labels`: its file-name sample token, sample id, heading code), and the finding names runs of ONE
    sample only. A line before the first heading is never a section; a bundle imported before 1.30.0 keeps no heading
    text, so no reading of it is a section until it is imported again."""
    from .reading_tie import heading_codes, label_key

    if i.get("scope") != "runs" or reading_quote_problem(i, ctx.get("source_of") or {}) is not None:
        return False
    places = _quote_places(i)
    labels = sample_labels(rid, ctx) if rid is not None else set()
    if not places or not labels:
        return False
    if len((ctx.get("finding_samples") or {}).get(_finding_key(i)) or ()) > 1:
        return False  # one finding about runs of several samples is no one sample's section
    for sid, first, last, _file in places:
        heads = sorted((ctx.get("section_headings") or {}).get(sid) or ())
        if not heads or first is None or last is None:
            return False
        above = [h for h in heads if h[0] < first]
        if not above:
            return False  # before the first heading: a general line
        line, text = above[-1]
        nxt = next((h[0] for h in heads if h[0] > line), None)
        if nxt is not None and last >= nxt:
            return False  # the quote runs into the next section
        words = {label_key(w) for w in re.findall(r"[A-Za-z0-9][A-Za-z0-9_.-]*", text)}
        codes = heading_codes(text)
        named = codes | {w for w in words if len(w) >= 3 and any(ch.isalpha() for ch in w)}
        if named & labels:
            continue
        # audit 2 Dec 2026: a heading that names only a NUMBER ("Sample 7") is the section of the runs whose sample id
        # gives that number ("sample-07"), leading zeros ignored, never a part of another number; a heading that names
        # its own code is matched by the code only
        number = heading_sample_number(text)
        # (review of loop 1: a zero-padded "Sample 07" reads the code "7", which is that same number)
        if number is not None and not codes - {str(number)} and number == (ctx.get("sample_numbers") or {}).get(rid):
            continue
        return False
    return True


#: audit 2 Dec 2026: a logbook sample heading's number (``Sample 7``, ``Sample 07 (bad)``), and a sample id that is a
#: sample number (``sample-07``, ``<folder>:sample_10``)
#: (review of loop 1) never a sub-sample or a decimal (``Sample 7b``, ``Sample 1.5``) and never a heading naming more
#: than one number (``Sample 7 and 8``, ``Samples 7, 8``, ``Sample 7-9``)
_HEADING_NUMBER = re.compile(
    r"(?i)\s*sample\s*#?\s*(\d+)(?![\w.])(?!\s*(?:,|&|/|\+|-|\u2013|and\b|or\b|to\b)\s*#?\s*\d)")


def heading_sample_number(text: Any) -> int | None:
    """The sample NUMBER a logbook heading starts with (``Sample 7 …`` -> 7), else ``None``."""
    m = _HEADING_NUMBER.match(str(text or ""))
    return int(m.group(1)) if m else None


def sample_token_number(token: Any) -> int | None:
    """A sample's ``group_token`` as a NUMBER when it is bare digits (``05`` -> 5), else ``None``."""
    t = str(token if token is not None else "").strip()
    return int(t) if t.isdigit() else None


def beamtime_wide_reading(i: Mapping, ctx: Mapping) -> bool:
    """1.30.0: a reading about the whole beamtime: scoped to it, or quoting a logbook line before its first section
    (:func:`_quotes_general_line`, DEC-107)."""
    return i.get("scope") == "experiment" or _quotes_general_line(i, ctx.get("heading_lines") or {})


def beamtime_wide_candidate(c: Mapping) -> bool:
    """1.30.0: a beamtime candidate the engine records but reads no value from (no run, no value, not proposable)."""
    return (isinstance(c, Mapping) and c.get("run_id") is None and c.get("value") is None
            and (c.get("state_basis") or {}).get("proposable") is False)


def _context_without(bundle: Mapping, ctx: Mapping, exclude: frozenset, drop_candidate) -> dict:
    """1.30.0: ``ctx`` with the readings ``exclude`` names and the electrolyte members' beamtime candidates
    ``drop_candidate`` accepts set aside, every other input kept (what a rule that weighs the evidence judges in)."""
    where = ctx.get("target_of") or {}
    w = dict(ctx)
    labels = ctx.get("sample_labels") or _sample_labels_by_run(bundle)
    w.update(_reading_context(bundle, ctx.get("source_of") or {}, labels, exclude=exclude))
    w["ai"] = _ai_index(bundle, _target_place_index(bundle), labels, exclude=exclude)
    readings_of = dict(ctx.get("readings_of") or {})
    for path in ELECTROLYTE_MEMBERS:
        if (None, path) in readings_of:
            readings_of[(None, path)] = [(cid, v) for cid, v in readings_of[(None, path)]
                                         if not drop_candidate(where.get(("candidate", str(cid))) or {})]
    w["readings_of"] = readings_of
    w["_weighing"] = True
    w["_split_pair"] = {}
    w["_split_nopair"] = False
    w["_excluded_wide"] = exclude
    return w


def weighed_context(bundle: Mapping, ctx: Mapping) -> dict:
    """1.30.0: ``ctx`` with the BEAMTIME-WIDE things said about the electrolyte set aside (the readings of its members
    :func:`beamtime_wide_reading` says are about the whole beamtime, and the :func:`beamtime_wide_candidate` file
    readings of its members), every other input kept: what :data:`FILL_ELECTROLYTE_SECTION_RULE_ID` judges in. Built
    once per derivation."""
    if "_weighed_ctx" in ctx:
        return ctx["_weighed_ctx"]
    where = ctx.get("target_of") or {}
    exclude = frozenset(
        str(i.get("interpretation_id")) for i in bundle.get("ai_interpretations") or ()
        if isinstance(i, Mapping) and isinstance(i.get("target"), Mapping)
        and (where.get((str(i["target"].get("kind")), str(i["target"].get("id")))) or {}).get("target_field_path")
        in ELECTROLYTE_MEMBERS and beamtime_wide_reading(i, ctx))
    w = _context_without(bundle, ctx, exclude, beamtime_wide_candidate)
    ctx["_weighed_ctx"] = w  # type: ignore[index]
    return w


def weighed_split_fill_for(bundle: Mapping, kind: str, obj: Mapping, ctx: Mapping) -> tuple | None:
    """1.30.0: :data:`FILL_ELECTROLYTE_SECTION_RULE` for ONE undecided electrolyte member the stated rule did not fill:
    the fill tuple (rule, value, readings, passes, None, split block, weighed block), else ``None``."""
    path = obj.get("target_field_path")
    if ctx.get("_weighing") or path not in ELECTROLYTE_MEMBERS or not ctx.get("apply"):
        return None
    key = (kind, str(obj.get("candidate_id") if kind == "candidate" else obj.get("value_id")))
    own = [i for i in (ctx.get("checked") or {}).get(key) or () if reading_split(i) is not None
           and own_section_reading(i, ctx, obj.get("run_id"))]
    if not own or len({json.dumps(reading_split(i), sort_keys=True) for i in own}) != 1:
        return None
    w = weighed_context(bundle, ctx)
    got = reading_fill_for(bundle, kind, obj, w)
    if got is None or not _same_fill_value(path, got[1], reading_value(own[0], path)):
        return None
    against = weighed_against(bundle, obj, path, own[0], ctx)
    if not against:
        return None  # nothing beamtime-wide stood against it: the stated rule decides (it did not fill for another reason)
    sid, first, file = _quote_line(own[0])
    block = {"rule_id": FILL_ELECTROLYTE_SECTION_RULE_ID,
             "section": {"value": str(own[0].get("proposed_value"))[:300], "quote": str(own[0].get("quote"))[:300],
                         "where": f"{file}, line {first}" if first is not None else file},
             "against": against[:MAX_WEIGHED_AGAINST]}
    readings = [i for i in got[2] if i in own] or own
    return _with_readings(FILL_ELECTROLYTE_SECTION_RULE_ID, got[1], readings, split_block(readings, path), weighed=block)


#: 1.30.0: the most beamtime-wide items a weighed fill names
MAX_WEIGHED_AGAINST = 5


def weighed_against(bundle: Mapping, obj: Mapping, path: str, own: Mapping, ctx: Mapping,
                    excluded: frozenset | None = None, drop_candidate=None) -> list[dict]:
    """1.30.0: the beamtime-wide things that say ANOTHER electrolyte than the run's own section, for either member of
    ``obj``'s run: ``[{kind, id, said, where}]`` (a reading: its value and quote; a candidate: its literal), sorted."""
    from .reading_tie import split_part

    rid = obj.get("run_id")
    value = own.get("proposed_value")
    out: list[dict] = []
    where_of = ctx.get("target_of") or {}
    if excluded is None:
        excluded = (ctx.get("_weighed_ctx") or {}).get("_excluded_wide") or frozenset()
    for i in bundle.get("ai_interpretations") or ():
        if not isinstance(i, Mapping) or str(i.get("interpretation_id")) not in excluded:
            continue
        t = i.get("target") or {}
        o = where_of.get((str(t.get("kind")), str(t.get("id")))) or {}
        member = o.get("target_field_path")
        if member not in ELECTROLYTE_MEMBERS or o.get("run_id") not in (rid, None):
            continue
        if _same_fill_value(member, reading_value(i, member), split_part(value, member)):
            continue
        sid, first, file = _quote_line(i)
        out.append({"kind": "reading", "id": str(i.get("interpretation_id")),
                    "said": str(i.get("quote") or i.get("proposed_value"))[:300],
                    "where": f"{file}, line {first}" if first is not None else (file or "the files"),
                    # review M4: the set-aside reading as it was checked, so a later edit of it shows
                    **({"reading_sha256": (i.get("quote_check") or {}).get("reading_sha256")}
                       if (i.get("quote_check") or {}).get("reading_sha256") else {})})
    for member in ELECTROLYTE_MEMBERS:
        for cid, _v in (ctx.get("readings_of") or {}).get((None, member), ()):
            c = where_of.get(("candidate", str(cid))) or {}
            if (drop_candidate(c) if drop_candidate is not None
                    else beamtime_wide_candidate(c) and not split_tolerates(c, value)):
                e = next(iter(c.get("evidence") or ()), {})
                out.append({"kind": "candidate", "id": str(cid),
                            "said": str(next(iter(c.get("observed_literals") or ()), ""))[:300],
                            "where": ", ".join(str(x) for x in (e.get("relative_path"), e.get("locator")) if x)
                            or "the files"})
    seen, unique = set(), []
    for x in sorted(out, key=lambda x: (x["kind"], x["id"])):
        # one finding reaches both members (two readings): said once, by what it says and where
        if (x["kind"], x["said"], x["where"]) not in seen:
            seen.add((x["kind"], x["said"], x["where"]))
            unique.append(x)
    return unique


def _candidate_classes(c: Mapping) -> set:
    """1.30.0: the acid / base kinds the electrolytes a beamtime candidate's literals state are (without case)."""
    from .reading_tie import statement_mentions

    by_word = {n.casefold(): n for n in CLEAR_ACID_ELECTROLYTES | CLEAR_BASE_ELECTROLYTES}
    out = set()
    for literal in c.get("observed_literals") or ():
        for m in statement_mentions(literal):
            out.add(electrolyte_class(by_word.get(str(m["word"]).casefold())))
    return out


def file_word_split_fill_for(bundle: Mapping, kind: str, obj: Mapping, ctx: Mapping) -> tuple | None:
    """1.30.0: :data:`FILL_ELECTROLYTE_FILE_WORD_RULE` for ONE undecided electrolyte member no other rule filled: the
    fill tuple (rule, value, readings, passes, None, split block, weighed block), else ``None``."""
    return _file_word(bundle, kind, obj, ctx)[0]


def file_word_refusal(bundle: Mapping, kind: str, obj: Mapping, ctx: Mapping) -> str | None:
    """Audit 2 Dec 2026: why :data:`FILL_ELECTROLYTE_FILE_WORD_RULE` did not fill ``obj`` when it was TRIED (the run's
    own file names say one kind of medium, and a reading or a beamtime candidate of the run names the other kind), in
    plain words; ``None`` when it filled or was not tried."""
    return _file_word(bundle, kind, obj, ctx)[1]


def _file_word(bundle: Mapping, kind: str, obj: Mapping, ctx: Mapping) -> tuple[tuple | None, str | None]:
    """``(fill, refusal)`` of :func:`file_word_split_fill_for` (a refusal only once the rule was tried)."""
    path = obj.get("target_field_path")
    rid = obj.get("run_id")
    if ctx.get("_weighing") or path not in ELECTROLYTE_MEMBERS or rid is None or not ctx.get("apply"):
        return None, None
    words = (ctx.get("medium_words") or {}).get(rid) or ()
    kinds = {medium_word_class(w) for w, _f in words} - {None}
    if len(kinds) != 1:
        return None, None  # no word, or the run's names say both
    word_kind = next(iter(kinds))
    say = f"the run's own file names say \u201c{words[0][0]}\u201d ({word_kind})"
    pools = (ctx.get("checked") or {}, ctx.get("checked_inferred") or {})
    readings = [i for m in ELECTROLYTE_MEMBERS for skey in (ctx.get("targets_at") or {}).get((rid, m), ())
                for pool in pools for i in pool.get(skey) or () if reading_split(i) is not None]
    statements: dict = {}
    for i in readings:
        got = reading_split(i)
        statements.setdefault((got["name"], got["concentration_M"]), []).append(i)
    agree = [st for st in statements if electrolyte_class(st[0]) == word_kind]
    contra = [st for st in statements if electrolyte_class(st[0]) not in (None, word_kind)]
    where = ctx.get("target_of") or {}

    def drop(c: Mapping) -> bool:
        classes = _candidate_classes(c)
        return beamtime_wide_candidate(c) and bool(classes) and classes.isdisjoint({word_kind, None})

    against_candidates = [cid for m in ELECTROLYTE_MEMBERS for cid, _v in (ctx.get("readings_of") or {}).get((None, m), ())
                          if drop(where.get(("candidate", str(cid))) or {})]
    if not contra and not against_candidates:
        return None, None  # nothing contradicted: the reading rules decide (the rule was not tried)
    if not agree:
        return None, f"{say}, and no reading of the run names an electrolyte of that kind"
    if len(agree) > 1:
        return None, (f"{say}, and more than one reading names one of that kind ("
                      + ", ".join(f"{c:g} M {n}" for n, c in agree[:3]) + "): the word does not choose between them")
    unclear = [st for st in statements if st not in agree and st not in contra]
    if unclear:
        return None, f"{say}, and a reading names {unclear[0][0]}, which is not clearly an acid or a base"
    key = (kind, str(obj.get("candidate_id") if kind == "candidate" else obj.get("value_id")))
    mine = [i for pool in pools for i in pool.get(key) or ()
            if reading_split(i) is not None and (reading_split(i)["name"], reading_split(i)["concentration_M"]) == agree[0]]
    own = [i for i in mine if reading_ties(i, str(path))]
    if not own:
        from .reading_tie import split_tie_problem

        problem = next((p for i in mine for m in ELECTROLYTE_MEMBERS
                        if (p := split_tie_problem(i.get("proposed_value"), m, i.get("quote"))) is not None),
                       "no reading of this member names it")
        return None, (f"{say}, and the reading naming {agree[0][0]} does not state it word for word in its quote "
                      f"({problem})")
    exclude = frozenset(str(i.get("interpretation_id")) for st in contra for i in statements[st])
    cache = ctx.setdefault("_file_word_ctx", {})
    if rid not in cache:
        cache[rid] = _context_without(bundle, ctx, exclude, drop)
    w = cache[rid]
    stated = any(i.get("strength") == "stated" for i in own)
    got = reading_fill_for(bundle, kind, obj, w) if stated else None
    got = got or reading_inferred_fill_for(bundle, kind, obj, w)
    if got is None or not _same_fill_value(path, got[1], reading_value(own[0], path)):
        why = own_fill_refusal(bundle, kind, obj, w) if got is None else f"it fills {got[1]!r} instead"
        return None, (f"{say}; with the readings it contradicts set aside, the {agree[0][0]} reading still does not "
                      f"fill ({why})")
    sid, first, file = _quote_line(own[0])
    block = {"rule_id": FILL_ELECTROLYTE_FILE_WORD_RULE_ID,
             "section": {"value": str(own[0].get("proposed_value"))[:300], "quote": str(own[0].get("quote"))[:300],
                         "where": f"{file}, line {first}" if first is not None else file},
             "word": {"word": str(words[0][0])[:40], "file": str(words[0][1])[:500]},
             "against": weighed_against(bundle, obj, str(path), own[0], ctx, excluded=exclude,
                                        drop_candidate=drop)[:MAX_WEIGHED_AGAINST]}
    if not block["against"]:
        return None, f"{say}, and nothing the {agree[0][0]} reading is weighed against was found"
    used = [i for i in got[2] if i in own] or own
    return _with_readings(FILL_ELECTROLYTE_FILE_WORD_RULE_ID, got[1], used, split_block(used, path), weighed=block), None


def weighed_words(block: Mapping) -> str:
    """1.30.0: the disagreement a weighed fill says, in plain words: the run's own section, the general line, the
    choice."""
    section = block.get("section") or {}
    against = block.get("against") or []
    if block.get("rule_id") == FILL_ELECTROLYTE_FILE_WORD_RULE_ID:
        from .reading_tie import electrolyte_split

        word = block.get("word") or {}
        others = "; ".join(f"{a.get('where')} says \u201c{a.get('said')}\u201d" for a in against[:2])
        name = (electrolyte_split(section.get("value")) or {}).get("name") or section.get("value")
        return (f"Your file names say \u201c{word.get('word')}\u201d ({word.get('file')}); {others}; "
                f"{section.get('where')} says \u201c{section.get('quote')}\u201d; I used the {name}.")
    general = "; ".join(f"the general line ({a.get('where')}) says \u201c{a.get('said')}\u201d" for a in against[:2])
    return (f"Your logbook's own section for this sample ({section.get('where')}) says "
            f"\u201c{section.get('value')}\u201d; {general}; I used the section.")


def split_block(readings: Sequence[Mapping], path: str | None) -> dict | None:
    """1.30.0: the fill block's :data:`SPLIT_KEY` entry when a reading fill of member ``path`` rests on a split reading
    (the first such reading by id): its rule, the field the reading named, the whole value and the member filled."""
    if path not in ELECTROLYTE_MEMBERS:
        return None
    split = sorted((i for i in readings if reading_split(i) is not None), key=lambda i: str(i.get("interpretation_id")))
    if not split:
        return None
    return {"rule_id": FILL_ELECTROLYTE_SPLIT_RULE_ID, "field_path": ELECTROLYTE_PATH,
            "value": str(split[0].get("proposed_value"))[:300], "member": str(path).rsplit(".", 1)[-1]}


def _finding_key(i: Mapping) -> tuple:
    """ONE finding of one reading pass (every target it reached shares it)."""
    return ((i.get("quote_check") or {}).get("reading_pass_id"), i.get("finding_id"))


def sample_labels(run_id: str | None, ctx: Mapping) -> set[str]:
    """D3: the run's own sample LABELS, as :func:`reading_tie.label_key` keys: its file-name sample token (what the
    file-name reader read for the sample's name or id), its ``sample_id`` and ``group_token``, and the code a logbook
    sample heading (``Sample 3 ZZ9 in base (SYNTHETIC)``) gives it. A beamtime value (``run_id`` ``None``): every run's."""
    labels = ctx.get("sample_labels") or {}
    if run_id is None:
        return set().union(*labels.values()) if labels else set()
    return set(labels.get(run_id, ()))


def bare_label_reading(path: str | None, value: Any, run_id: str | None, labels_by_run: Mapping[str, set[str]]) -> bool:
    """Slice 5d (finding 2): whether an AI reading of a ``sample.material.*`` field is only a sample's own LABEL (the
    whole value, without case or punctuation, is the run's file-name sample token, sample id or heading code: ``ZZ1``).
    A bare label is no reading of the material: it is never a suggestion, never a value and never a dissent (a run of
    ``None``: any run's label). A value of which the label is one word (``ZZ1 film``) is not bare."""
    from .reading_tie import label_key

    if not (path and path.startswith("sample.material.") and isinstance(value, str)):
        return False
    key = label_key(value)
    if not key:
        return False
    labels = set().union(*labels_by_run.values()) if run_id is None and labels_by_run else set(labels_by_run.get(run_id, ()))
    return key in labels


def _cites_file_name(i: Mapping) -> bool:
    """An AI reading that cites a FILE NAME (its locator ``filename …`` / ``file name …``)."""
    ref = (i.get("source_refs") or [{}])[0] if isinstance(i.get("source_refs"), list) else {}
    loc = str(i.get("excerpt_locator") or (ref or {}).get("locator") or "").strip().casefold()
    return loc.startswith(("filename", "file name"))


def label_reading_no_dissent(i: Mapping, path: str | None, run_id: str | None,
                             labels_by_run: Mapping[str, set[str]]) -> bool:
    """Slice 5d (finding 2, reviews I4 and minor 5): a reading that is only the run's own label
    (:func:`bare_label_reading`) made blind by the spot check AND from the file name: the honest reading of the name
    token, no reading of the material, so no dissent. Any other label reading (a logbook writing ``IrO2``, which is
    also the label; a blind reading of a logbook line) still dissents: a formula label can be the material."""
    return bare_label_reading(path, i.get("proposed_value"), run_id, labels_by_run) and (
        spot_check_reading(i) and _cites_file_name(i))


def sample_labels_by_run(bundle: Mapping) -> dict[str, set[str]]:
    """The public name of :func:`_sample_labels_by_run` (``questions`` reads it for :func:`bare_label_reading`)."""
    return _sample_labels_by_run(bundle)


def spot_check_reading(i: Mapping) -> bool:
    """Slice 5d (finding 2): an AI reading made BLIND, one target at a time, for the spot check (``annotate --target
    --blind``: no finding id, ``blind`` true). It is a check of the parser, never a suggestion or a value for the
    question: it is held against the parser by ``reveal`` and left out of every hint."""
    return isinstance(i, Mapping) and i.get("blind") is True and not i.get("finding_id")


#: Slice 5d (finding 3, format 1.25.0): the strength of a reading that says the PARSER's locator does not support the
#: value read there (the line a cell type was read from is an unrelated note). Never a value: it blocks a fill of
#: the target it names (a dissent), is shown beside its question, and fills nothing.
CONTRADICTS_LOCATOR = "contradicts_locator"


def _target_place_index(bundle: Mapping) -> dict[tuple[str, str], tuple[str | None, str | None]]:
    """``(kind, id) -> (run_id, target_field_path)`` of every candidate and missing value."""
    where = {("candidate", str(c.get("candidate_id"))): (c.get("run_id"), c.get("target_field_path"))
             for c in bundle.get("candidates") or ()}
    where.update({("missing_value", str(m.get("value_id"))): (m.get("run_id"), m.get("target_field_path"))
                  for m in bundle.get("missing_values") or ()})
    return where


def _sample_labels_by_run(bundle: Mapping) -> dict[str, set[str]]:
    from .reading_tie import heading_codes, label_key

    out: dict[str, set[str]] = {}
    for r in bundle.get("runs") or ():
        out[r.get("run_id")] = {label_key(x) for x in (r.get("sample_id"), r.get("group_token")) if x} - {""}
    for c in bundle.get("candidates") or ():
        rid = c.get("run_id")
        if rid not in out:
            continue
        sample_field = (c.get("statement_key") in ("sample_name", "sample_or_electrode_number", "sample_id")
                        or (c.get("target_field_path") or "") in ("sample.material.name", "sample.sample_id"))
        for e in c.get("evidence") or ():
            if e.get("method") == "ai_interpretation":
                continue
            if sample_field and _read_from_file_name(e) and isinstance(e.get("literal_value"), str):
                out[rid].add(label_key(e["literal_value"]))
            for n in e.get("normalization") or ():
                to = n.get("to") if isinstance(n, Mapping) else None
                if isinstance(to, Mapping) and isinstance(to.get("section"), str):
                    out[rid] |= heading_codes(to["section"])
    return {rid: labels - {""} for rid, labels in out.items()}


def _one_sample(bundle: Mapping) -> bool:
    """D5: the beamtime has exactly ONE sample: every measurement run has the same ``sample_id`` and the same file-name
    sample token (and at least one run says which), and (re-review hardening c: ``sample_id`` comes from the file name)
    the logbook's sample headings, as the readers read them or a reading quotes them, give at most one sample code."""
    from .reading_tie import heading_codes

    codes: set[str] = set()
    for c in bundle.get("candidates") or ():
        for e in c.get("evidence") or ():
            for n in e.get("normalization") or ():
                to = n.get("to") if isinstance(n, Mapping) else None
                if isinstance(to, Mapping) and isinstance(to.get("section"), str):
                    codes |= heading_codes(to["section"])
    for i in bundle.get("ai_interpretations") or ():
        if isinstance(i, Mapping) and isinstance(i.get("quote"), str):
            codes |= heading_codes(i["quote"])
    if len(codes) > 1:
        return False
    token_of: dict[str, set] = {}
    for c in bundle.get("candidates") or ():
        if c.get("statement_key") == "sample_name" and c.get("run_id"):
            token_of.setdefault(c["run_id"], set()).update(
                e.get("literal_value") for e in c.get("evidence") or () if _read_from_file_name(e))
    seen = {(r.get("sample_id"), tuple(sorted(map(str, token_of.get(r.get("run_id"), ())))))
            for r in bundle.get("runs") or () if r.get("run_candidate")}
    return len(seen) == 1 and next(iter(seen)) != (None, ())


def fill_value_problem(path: str | None, value: Any, run_id: str | None, ctx: Mapping, quotes: Sequence[str] = ()) -> str | None:
    """Why ``value`` is never FILLED at ``path`` for ``run_id`` by ANY rule (a file rule or a reading), else ``None``:
    a sample's own label as its material (D3: a ``sample.material.*`` value equal, without case or punctuation, to the
    run's file-name sample token, sample id or logbook heading code, or to a heading code in the reading's own quotes;
    and, re-review I2, one ANY of whose words is such a label: ``ZZ1 film`` is the sample's label and one word, never
    its material — a sample named after its material is then asked, which is acceptable — or whose run-together text
    holds one of 3 or more characters with a letter: ``ZZ 1 film``), and an electrolyte name that
    carries a concentration or a pH (M2)."""
    from .reading_tie import electrolyte_name_problem, heading_codes, label_key, words

    if not path:
        return None
    if path.startswith("sample.material.") and isinstance(value, str):
        labels = sample_labels(run_id, ctx)
        for q in quotes:
            labels |= heading_codes(q)
        joined = label_key(value)
        if joined and (joined in labels or any(w in labels for w in words(value)) or any(
                len(lab) >= 3 and any(ch.isalpha() for ch in lab) and lab in joined for lab in labels)):
            # ...and one whose run-together text holds a label of 3 or more characters with a letter ("ZZ 1 film")
            return "a sample's own label is not its material"
    if path == "context.electrochemistry.electrolyte.name":
        return electrolyte_name_problem(value)
    return None


def reading_ties(i: Mapping, path: str) -> bool:
    """D2: the reading's quote, AS STORED (possibly truncated), states its value (:func:`reading_tie.tie_problem`)."""
    from .reading_tie import split_tie_problem, tie_problem

    if reading_split(i) is not None and path in ELECTROLYTE_MEMBERS:
        # 1.30.0: EVERY part is word for word in the quote (isaac.fill.electrolyte_split.v1): one statement, so a
        # reading whose concentration the quote does not state fills its name neither
        return all(split_tie_problem(i.get("proposed_value"), m, i.get("quote")) is None for m in ELECTROLYTE_MEMBERS)
    return tie_problem(path, i.get("proposed_value"), i.get("quote"), allowed_values(path)) is None


def _reading_candidate_ok(bundle: Mapping, c: Mapping, ctx: Mapping, value: Any) -> bool:
    """The shared exclusions (:func:`_fill_exclusions_pass`) as they apply to a reading of a CANDIDATE: never a value a
    convention of another beamtime resolved, a disagreement or a held value, a local clock time, a candidate with a
    contradicting witness or a cell named in passing, one a conflict names, one whose file value is a position-read
    name number before the naming is settled, and never against the candidate's own file value."""
    return _reading_candidate_refusal(bundle, c, ctx, value) is None


def _reading_candidate_refusal(bundle: Mapping, c: Mapping, ctx: Mapping, value: Any) -> str | None:
    """:func:`_reading_candidate_ok`'s reason (1.30.0: said, so a refused fill names its gate), else ``None``."""
    sb = c.get("state_basis") or {}
    if sb.get("review_status") == "resolved" or sb.get("resolved_by_rule") is not None or c.get("standing_resolution"):
        return "a stored resolution or another beamtime's convention settled its value"
    if sb.get("unresolved_reason") is not None or sb.get("not_proposable_reason") in HELD_REASONS:
        return "its sources are held for review (" + str(sb.get("unresolved_reason") or sb.get("not_proposable_reason"))[:120] + ")"
    if c.get("extracted_state") not in _FILLABLE or c.get("kind") != "field":
        return f"its parser state is {c.get('extracted_state')} ({c.get('kind')})"
    if is_local_clock_start(c) or c.get("local_clock") or any(
            isinstance(n, Mapping) and n.get("step") in (LOCAL_CLOCK_READ_STEP, LOCAL_CLOCK_CONVERT_STEP)
            for e in c.get("evidence") or () for n in e.get("normalization") or ()):
        return "it is a time on the instrument's local clock"
    witnesses = [e for e in c.get("evidence") or () if e.get("method") != "ai_interpretation"]
    if any(e.get("relation") == "contradicts" for e in witnesses) or any(
            passing_witness_term(c, e) is not None for e in witnesses):
        return "a file contradicts it, or names it only in passing"
    if (ids := ctx.get("real_conflict_ids_of", ctx["conflict_ids_of"]).get(c.get("candidate_id"))):
        return f"a disagreement of the sources names it ({', '.join(map(str, ids[:3]))})"
    if not ctx["naming_settled"] and any(_position_dependent(e) or _bound_by_name_number(e)
                                         for e in witnesses if e.get("relation") == "supports"):
        return "its file value is read from a position in the run's name, before the naming is settled"
    if c.get("value") is None or _same_fill_value(c.get("target_field_path"), c.get("value"), value):
        return None
    return f"the parser read {c.get('value')!r}, not the reading's {value!r}"


def _target_dissents(bundle: Mapping, key: tuple[str, str], obj: Mapping, value: Any, ctx: Mapping,
                     decision: Mapping | None) -> bool:
    """D6: whether ONE target disagrees with ``value``: a scientist's decision on it that rejects it or gives another
    value (a defer is no statement), an AI reading of it, its own file value, another reading of the field for its run
    (or the beamtime), an AI reading of another target of the field for its run (or the beamtime), or the sources
    disagreeing about the field."""
    path, rid = obj.get("target_field_path"), obj.get("run_id")
    if decision is not None and decision.get("decision") not in NEUTRAL_DECISIONS:
        if decision.get("decision") == "reject":
            return True
        final = final_value(obj.get("value") if key[0] == "candidate" else None, decision, obj.get("readings"))
        if final is None or not _same_fill_value(path, final, value):
            return True
    if _ai_disagrees(ctx, key, path, value):
        return True
    if key[0] == "candidate" and obj.get("value") is not None and not _same_fill_value(path, obj.get("value"), value):
        return True
    if _field_dissents(rid, path, obj.get("candidate_id") if key[0] == "candidate" else None, value, ctx):
        return True
    pools = [(rid, path)] + ([(None, path)] if rid is not None else [])
    if any(t != key and not _same_fill_value(path, v, value) for p in pools for t, v in ctx["ai_field"].get(p, ())):
        return True
    disputed = ctx["disputed"]
    return (rid, path) in disputed or (None, path) in disputed or (rid is None and any(p == path for _, p in disputed))


def _dissented_findings(bundle: Mapping, ctx: Mapping, decision_of: Mapping) -> set[tuple]:
    """D6 (review I4): the beamtime-scoped findings (``(reading pass, finding id)``) one of whose targets dissents
    (:func:`_target_dissents`): such a finding fills NONE of its targets. Readings only; slice 1's per-run scoping of a
    file value's beamtime fill is unchanged."""
    out: set[tuple] = set()
    pools = [ctx["checked"].items(), (ctx.get("checked_inferred") or {}).items()]  # 1.22.0: a guess's finding too
    for key, readings in (kv for pool in pools for kv in pool):
        obj = ctx["target_of"].get(key)
        if obj is None:
            continue
        decision = (candidate_decision(bundle, obj, decision_of, ctx["conflict_ids_of"]) if key[0] == "candidate"
                    else decision_of.get(key))
        for i in readings:
            if i.get("scope") != "experiment" or _finding_key(i) in out:
                continue
            if _target_dissents(bundle, key, obj, reading_value(i, obj.get("target_field_path")), ctx, decision):
                out.add(_finding_key(i))
            elif (got := reading_split(i)) is not None and medium_disagreement(
                    got["name"], (ctx.get("medium_words") or {}).get(obj.get("run_id"), ())) is not None:
                out.add(_finding_key(i))  # 1.30.0: a run's own file name says the other kind of medium: it dissents
    return out


def reading_fill_for(bundle: Mapping, kind: str, obj: Mapping, ctx: Mapping) -> tuple[str, Any, list[Mapping]] | None:
    """:data:`FILL_READING_STATED_RULE` for ONE undecided candidate or missing value: ``(rule id, value, the readings it
    rests on)``, else ``None``. The readings are the CHECKED ``stated`` ones of this target (:func:`reading_quote_problem`)
    whose quote itself states the value (:func:`reading_ties`) and whose scope lets them fill it
    (:func:`reading_scope_problem`); every AI reading of the target, checked or not, must state the same value; never a
    value no rule fills (:func:`fill_value_problem`); and the same dissent rules as every fill: another reading of the
    field for the run (or the beamtime), a file value, or an AI reading of another target of the field for the run (or
    the beamtime), open or differing, means no fill; nor where the sources disagree. An INFERRED reading never fills
    under this rule; 1.22.0 (DEC-100): it may fill as a GUESS (:func:`reading_inferred_fill_for`)."""
    if reading_fill_refusal(bundle, kind, obj, ctx) is not None:
        return None
    key = (kind, str(obj.get("candidate_id") if kind == "candidate" else obj.get("value_id")))
    readings = ctx["checked"].get(key) or []
    path = str(obj.get("target_field_path"))
    value = reading_value(readings[0], path)  # 1.30.0: a split electrolyte reading's part for this member
    usable = [i for i in readings if reading_ties(i, path) and reading_scope_problem(i, obj, path, ctx) is None]
    usable = _pair_usable(bundle, kind, obj, path, ctx, usable)  # 1.30.0: one statement, both members
    if not usable:
        return None
    return FILL_READING_STATED_RULE_ID, value, usable, split_block(usable, path)


def _runs_split_value(readings: Sequence[Mapping]) -> Any:
    """1.30.0: the whole statement of the first RUNS-scoped split electrolyte reading among ``readings``, else ``None``."""
    return next((i.get("proposed_value") for i in readings
                 if i.get("scope") == "runs" and reading_split(i) is not None), None)


def reading_fill_refusal(bundle: Mapping, kind: str, obj: Mapping, ctx: Mapping) -> str | None:
    """1.30.0: why :data:`FILL_READING_STATED_RULE` does not fill ``obj`` from its checked stated readings, in plain
    words, else ``None`` (THE gate list of :func:`reading_fill_for`, which reads it; the pairing of a split electrolyte
    reading's two members is decided after it, :func:`split_pair_problem`)."""
    key = (kind, str(obj.get("candidate_id") if kind == "candidate" else obj.get("value_id")))
    readings = ctx["checked"].get(key) or []
    path = obj.get("target_field_path")
    if not readings:
        return "no checked stated reading"
    if not path or "[]" in path or path not in ctx["writable"] or reading_never_fills(path):
        return "a field no reading fills"
    value = reading_value(readings[0], path)
    if value is None or value_problem(path, value) is not None:
        return "the field does not take the reading's value"
    if _ai_disagrees(ctx, key, path, value):
        return "another reading of this target says otherwise"
    usable = [i for i in readings if reading_ties(i, path) and reading_scope_problem(i, obj, path, ctx) is None]
    if not usable:
        scope = next((p for i in readings if (p := reading_scope_problem(i, obj, path, ctx))), None)
        return scope or "its quote does not itself state the value"
    if (why := fill_value_problem(path, value, obj.get("run_id"), ctx, [str(i.get("quote")) for i in readings])):
        return why
    return reading_target_refusal(bundle, kind, key, obj, value, ctx, split_value=_runs_split_value(usable))


def _reading_target_open(bundle: Mapping, kind: str, key: tuple[str, str], obj: Mapping, value: Any,
                         ctx: Mapping) -> bool:
    """The dissent rules a READING fill shares (a stated reading's and, 1.22.0, a guess's): a candidate's own exclusions
    and file value (:func:`_reading_candidate_ok`), a missing value still missing, no other reading of the field for its
    run (or the beamtime) open or differing, no candidate of the same field for its run carrying the value already, no
    AI reading of another target of the field for its run (or the beamtime) disagreeing, and no disagreement of the
    sources about it."""
    return reading_target_refusal(bundle, kind, key, obj, value, ctx) is None


def reading_target_refusal(bundle: Mapping, kind: str, key: tuple[str, str], obj: Mapping, value: Any,
                           ctx: Mapping, split_value: Any = None) -> str | None:
    """:func:`_reading_target_open`'s reason, in plain words naming what stands against the fill (1.30.0), else
    ``None``. ``split_value``: the whole statement of a RUNS-scoped split electrolyte reading the fill rests on, for
    which a beamtime candidate :func:`split_tolerates` is no dissent (that one exemption; nothing else moves)."""
    path = obj.get("target_field_path")
    rid = obj.get("run_id")
    own = obj.get("candidate_id") if kind == "candidate" else None
    if kind == "candidate":
        if (why := _reading_candidate_refusal(bundle, obj, ctx, value)) is not None:
            return why
    elif obj.get("extracted_state", STATE_MISSING) != STATE_MISSING:
        return f"it is no longer missing ({obj.get('extracted_state')})"
    if _field_dissents(rid, path, own, value, ctx):
        readings = ctx["readings_of"]
        pools = [readings.get((None, path), [])] if rid is None else [readings.get((rid, path), []),
                                                                      readings.get((None, path), [])]
        cand_of = ctx.get("target_of") or {}
        others = [(cid, v) for pool in pools for cid, v in pool
                  if cid != own and (v is None or not _same_fill_value(path, v, value))
                  and not (split_value is not None and path in ELECTROLYTE_MEMBERS
                           and split_tolerates(cand_of.get(("candidate", str(cid))) or {}, split_value))]
        if others:
            cid, v = others[0]
            return (f"another file reading of this field for this run (or the beamtime), {cid}, "
                    + ("is open (no value)" if v is None else f"reads {v!r}"))
    if kind == "missing_value" and any(ctx["readings_of"].get((rid, path), ())):
        return "a candidate of the same field for this run carries it"  # never two fills
    pools = [(rid, path)] + ([(None, path)] if rid is not None else [])
    for p in pools:
        for t, v in ctx["ai_field"].get(p, ()):
            if t != key and not _same_fill_value(path, v, value):
                return f"an AI reading of another target of this field ({t[1]}) says {v!r}"
    disputed = ctx["disputed"]
    if (rid, path) in disputed or (None, path) in disputed or (rid is None and any(p == path for _, p in disputed)):
        return "the sources disagree about this field for this run"
    return None


def guess_never_fills(path: str | None) -> bool:
    """1.22.0: the fields no GUESS fills: every field no reading fills (:func:`reading_never_fills`: the potential scale,
    the control mode, a time) and :data:`GUESS_NEVER_FILLS` (the environment, by its composer's name too)."""
    from .records import FIELD_REMAP  # local: records imports this module

    return reading_never_fills(path) or path in GUESS_NEVER_FILLS or FIELD_REMAP.get(str(path), path) in GUESS_NEVER_FILLS


def guess_refusal(bundle: Mapping, kind: str, obj: Mapping, ctx: Mapping) -> str | None:
    """1.22.0 (DEC-100): why the checked INFERRED readings of ``obj`` do not fill it as a guess
    (:data:`FILL_READING_INFERRED_RULE`), else ``None``; ``"no checked inferred reading"`` when there is nothing to guess
    from. In this order: a field no guess fills (the environment, a time, the scale, the control mode), a value no
    reading gives, the field's own list or type refusing it, ANY reading of this target stating another value (two
    inferred readings that disagree included), no reading whose scope reaches this target, a value no rule ever fills
    (a sample's own label or code as its material), then the dissent rules every reading fill shares."""
    key = (kind, str(obj.get("candidate_id") if kind == "candidate" else obj.get("value_id")))
    readings = (ctx.get("checked_inferred") or {}).get(key) or []
    path = obj.get("target_field_path")
    if not readings:
        return "no checked inferred reading"
    if not path or "[]" in path or path not in ctx["writable"]:
        return "not a field this build writes"
    if guess_never_fills(path):
        return "a field no guess fills (the environment convention question, a time, the scale or the control mode)"
    value = reading_value(readings[0], path)  # 1.30.0: a split electrolyte reading's part for this member
    if value is None:
        return "the reading gives no value"
    allowed = allowed_values(path)
    if value_problem(path, value) is not None or (allowed is not None and value not in allowed):
        return "the field does not take the value (not on its list, or not its type)"
    if _ai_disagrees(ctx, key, path, value):
        return "readings of this value disagree"
    if not any(reading_scope_problem(i, obj, path, ctx) is None for i in readings):
        return "no reading names this target in a scope that reaches it"
    if path in ELECTROLYTE_MEMBERS and all(reading_split(i) is not None for i in readings) and not any(
            reading_ties(i, path) and reading_scope_problem(i, obj, path, ctx) is None for i in readings):
        # 1.30.0 (review I2): a guess of a split electrolyte rests only on a quote that states both parts word for word
        return "its quote does not state the electrolyte (both its name and its concentration) word for word"
    if fill_value_problem(path, value, obj.get("run_id"), ctx, [str(i.get("quote")) for i in readings]):
        return "a sample's own label or code is not its material"
    scoped = [i for i in readings if reading_scope_problem(i, obj, path, ctx) is None]
    if (why := reading_target_refusal(bundle, kind, key, obj, value, ctx,
                                      split_value=_runs_split_value(scoped))) is not None:
        return "another reading, a file value or a disagreement of the sources stands against it: " + why
    usable = [i for i in readings if reading_scope_problem(i, obj, path, ctx) is None]
    if path in ELECTROLYTE_MEMBERS and usable and all(reading_split(i) is not None for i in usable):
        if (pair := split_pair_problem(bundle, kind, obj, path, ctx)) is not None:
            return pair  # 1.30.0: one statement, both members
    return None


def reading_inferred_fill_for(bundle: Mapping, kind: str, obj: Mapping,
                              ctx: Mapping) -> tuple[str, Any, list[Mapping]] | None:
    """1.22.0 (DEC-100): :data:`FILL_READING_INFERRED_RULE` for ONE undecided candidate or missing value no other rule
    fills: ``(rule id, value, the readings it rests on)``, else ``None`` (:func:`guess_refusal` says why)."""
    if guess_refusal(bundle, kind, obj, ctx) is not None:
        return None
    key = (kind, str(obj.get("candidate_id") if kind == "candidate" else obj.get("value_id")))
    path = str(obj.get("target_field_path"))
    usable = [i for i in ctx["checked_inferred"][key] if reading_scope_problem(i, obj, path, ctx) is None
              and (reading_split(i) is None or reading_ties(i, path))]  # 1.30.0 (review I2): a split guess ties
    usable = _pair_usable(bundle, kind, obj, path, ctx, usable)  # 1.30.0: one statement, both members
    if not usable:
        return None
    return FILL_READING_INFERRED_RULE_ID, reading_value(usable[0], path), usable, split_block(usable, path)


def _agreeing_readings(kind: str, obj: Mapping, value: Any, ctx: Mapping) -> list[Mapping]:
    """The CHECKED stated readings of ``obj`` whose quote states ``value``: listed on a file rule's fill as witnesses
    (design item 6: a file fill and a reading fill that agree are one fill, under the file rule)."""
    key = (kind, str(obj.get("candidate_id") if kind == "candidate" else obj.get("value_id")))
    path = obj.get("target_field_path")
    return [i for i in ctx["checked"].get(key) or ()
            if _same_fill_value(path, reading_value(i, path), value) and reading_ties(i, str(path))]


def _with_readings(rule_id: str, value: Any, readings: Sequence[Mapping], split: Mapping | None = None,
                   weighed: Mapping | None = None) -> tuple:
    """``(rule id, value, reading ids, reading-pass ids)``: what :func:`_set_fill` stores (sorted, at most
    :data:`MAX_FILL_READINGS` of each). 1.30.0: with a reading rule's :data:`SPLIT_KEY` block as the sixth item, and
    the section rule's :data:`WEIGHED_KEY` block as the seventh."""
    ids = sorted({str(i.get("interpretation_id")) for i in readings})[:MAX_FILL_READINGS]
    passes = sorted({str((i.get("quote_check") or {}).get("reading_pass_id")) for i in readings})[:MAX_FILL_READINGS]
    if weighed and rule_id in ELECTROLYTE_WEIGHT_RULES:
        return rule_id, value, ids, passes, None, dict(split) if split else None, dict(weighed)
    if split and rule_id in READING_FILL_RULES:
        return rule_id, value, ids, passes, None, dict(split)
    return rule_id, value, ids, passes


# --- anchored knowledge (1.28.0, slice 5i, DEC-107) -------------------------------------------------------------------

_FORMULA_TOKEN = re.compile(r"(?:[A-Z][a-z]?(?:\d+(?:\.\d+)?|[xyz])?)+")


def looks_like_formula(token: Any) -> bool:
    """1.28.0: a chemical formula as a file writes it (``TiO2``, ``IrO2``, ``NiO``, ``LaNiO3``): element symbols
    (:data:`ELEMENT_SYMBOLS`), each with an optional count, at least two symbols or one count (``In`` or ``Pt`` alone is
    no formula a long name may be given for)."""
    if not isinstance(token, str) or not _FORMULA_TOKEN.fullmatch(token):
        return False
    symbols = re.findall(r"[A-Z][a-z]?", token)
    return all(sym in ELEMENT_SYMBOLS for sym in symbols) and (len(symbols) >= 2 or bool(re.search(r"\d", token)))


def _names_word(text: Any, word: Any) -> bool:
    """Whether ``text`` holds ``word`` as a whole word, without case."""
    return (isinstance(text, str) and isinstance(word, str) and bool(word.strip())
            and re.search(rf"(?i)(?<![\w]){re.escape(word.strip())}(?![\w])", text) is not None)


def folder_name_tokens(label: Any) -> list[str]:
    """1.28.0: the tokens of the imported folder's name an anchor may be (``SSRL_BL152_2031-01_Quillfeather_X``:
    ``SSRL``, ``BL152``, ``2031-01``, ``Quillfeather``, ``X``; a ZIP's name without ``.zip``), each part of a dashed
    token too."""
    text = str(label or "").strip()
    if text.lower().endswith(".zip"):
        text = text[:-4]
    out: list[str] = []
    for t in _folder_tokens(text):
        out.append(t)
        out += [x for x in re.split(r"[-.]", t) if x and x != t]
    return list(dict.fromkeys(out))


def anchor_in_folder_name(token: Any, label: Any) -> bool:
    """1.28.0: whether ``token`` is, without case, one of :func:`folder_name_tokens` of ``label``."""
    if not isinstance(token, str) or not token.strip():
        return False
    return token.strip().casefold() in {t.casefold() for t in folder_name_tokens(label)}


#: 1.28.0: the anchor's keys a knowledge reading's check covers (everything but the check itself)
ANCHOR_KEYS = ("token", "where", "path", "source_id", "locator", "content_sha256", "lines", "folder_label", "line_text")


def knowledge_reading_sha256(i: Mapping) -> str:
    """1.28.0: the sha256 of a KNOWLEDGE reading as its anchor was checked: :data:`READING_SHA_FIELDS` and the anchor's
    :data:`ANCHOR_KEYS`, in canonical JSON. Written by ``annotate --from-readings --apply``, recomputed by the
    validator."""
    anchor = i.get("anchor") if isinstance(i.get("anchor"), Mapping) else {}
    payload = {k: i.get(k) for k in READING_SHA_FIELDS}
    payload["anchor"] = {k: anchor.get(k) for k in ANCHOR_KEYS if anchor.get(k) is not None}
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


#: 1.28.0 (review C1): the SHAPES a knowledge value may take, so nothing measured rides in through a free-text field
_GIVEN_NAME = r"[A-Z][a-zà-ÿ'’-]*\.?"
KNOWLEDGE_GROUP_SHAPE = re.compile(rf"^(?P<given>(?:{_GIVEN_NAME} ){{1,4}})(?P<surname>[A-Z][A-Za-zÀ-ÿ'’-]+) "
                                   r"(?P<kind>group|lab|Lab)$")
KNOWLEDGE_NAME_SHAPE = re.compile(r"^[A-Za-z][A-Za-z&'’.-]*(?: [A-Za-z&'’.-]+){0,11}$")
#: 1.28.0 (re-review): numbers written out, pH and unit words: never in an organization or facility name
NOT_A_NAME_WORD = re.compile(
    r"(?i)(?<![A-Za-z])(?:zero|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|"
    r"fifteen|sixteen|seventeen|eighteen|nineteen|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|hundred|"
    r"thousand|million|half|ph|volts?|millivolts?|mv|ev|kev|amps?|amperes?|ma|mm|nm|um|wt|mol|molar|kelvin|celsius|"
    r"degrees?|hours?|minutes?|seconds?|percent|ppm)(?![A-Za-z])|(?<![A-Za-z])(?-i:V|K|M|C)(?![A-Za-z])")
_ROMAN = r"\((?:I|II|III|IV|V|VI|VII|VIII)(?:,(?:I|II|III|IV|V|VI|VII|VIII))?\)"
KNOWLEDGE_MATERIAL_SHAPE = re.compile(rf"^[a-z]+(?:{_ROMAN})?(?:[ -][a-z]+(?:{_ROMAN})?){{0,7}}$")
#: 1.28.0 (review I3): the element words a material's long name may use, by element symbol (a small table: a formula
#: whose element is not in it is never named from knowledge)
ELEMENT_WORDS: Mapping[str, tuple[str, ...]] = {
    "Ti": ("titanium",), "Ir": ("iridium",), "Ru": ("ruthenium",), "Pt": ("platinum",), "Ni": ("nickel",),
    "Fe": ("iron",), "Co": ("cobalt",), "Mn": ("manganese",), "Cu": ("copper",), "Zn": ("zinc",),
    "La": ("lanthanum",), "Ce": ("cerium",), "Sr": ("strontium",), "Ba": ("barium",), "Ca": ("calcium",),
    "Mg": ("magnesium",), "Al": ("aluminium", "aluminum"), "Si": ("silicon",), "Mo": ("molybdenum",),
    "W": ("tungsten",), "V": ("vanadium",), "Cr": ("chromium",), "Pd": ("palladium",), "Au": ("gold",),
    "Ag": ("silver",), "Rh": ("rhodium",), "Sn": ("tin",), "Bi": ("bismuth",), "Zr": ("zirconium",),
    "Nb": ("niobium",), "Ta": ("tantalum",), "Y": ("yttrium",), "Li": ("lithium",), "Na": ("sodium",),
    "K": ("potassium",), "Ga": ("gallium",), "In": ("indium",), "Pb": ("lead",), "C": ("carbon",),
    "N": ("nitrogen",), "H": ("hydrogen",), "S": ("sulfur", "sulphur"), "P": ("phosphorus",), "O": ("oxygen",),
}
#: the anion and compound words, and the elements each names
COMPOUND_WORDS: Mapping[str, frozenset] = {
    "oxide": frozenset({"O"}), "monoxide": frozenset({"O"}), "dioxide": frozenset({"O"}), "trioxide": frozenset({"O"}),
    "tetroxide": frozenset({"O"}), "tetraoxide": frozenset({"O"}), "pentoxide": frozenset({"O"}),
    "sesquioxide": frozenset({"O"}), "peroxide": frozenset({"O"}), "hydroxide": frozenset({"O", "H"}),
    "oxyhydroxide": frozenset({"O", "H"}), "sulfide": frozenset({"S"}), "sulphide": frozenset({"S"}),
    "disulfide": frozenset({"S"}), "sulfate": frozenset({"S", "O"}), "sulphate": frozenset({"S", "O"}),
    "nitride": frozenset({"N"}), "nitrate": frozenset({"N", "O"}), "carbide": frozenset({"C"}),
    "carbonate": frozenset({"C", "O"}), "phosphide": frozenset({"P"}), "phosphate": frozenset({"P", "O"}),
    "hydride": frozenset({"H"}), "titanate": frozenset({"Ti", "O"}), "chloride": frozenset({"Cl"}),
    "fluoride": frozenset({"F"}),
}
_ELEMENT_OF_WORD = {w: sym for sym, words in ELEMENT_WORDS.items() for w in words}


def formula_elements(token: Any) -> set[str]:
    """The element symbols a formula writes (``TiO2`` -> ``{Ti, O}``)."""
    return set(re.findall(r"[A-Z][a-z]?", str(token or "")))


def long_name_elements(value: Any) -> set[str] | None:
    """1.28.0 (review I3): the elements a material's long name names, by :data:`ELEMENT_WORDS` and
    :data:`COMPOUND_WORDS`, or ``None`` when a word is neither (it is not a chemical name this build can check)."""
    out: set[str] = set()
    for word in re.split(r"[ -]+", re.sub(_ROMAN, "", str(value or ""))):
        if not word:
            continue
        if word in _ELEMENT_OF_WORD:
            out.add(_ELEMENT_OF_WORD[word])
        elif word in COMPOUND_WORDS:
            out |= COMPOUND_WORDS[word]
        else:
            return None
    return out


def group_shape_problem(value: Any) -> str | None:
    """1.28.0 (review C1, I1): a group from knowledge is "<one to four given names> <Surname> group" (or ``lab``): the
    PI's name, nothing else (no digits, no second person, no condition)."""
    if not isinstance(value, str) or not KNOWLEDGE_GROUP_SHAPE.match(value.strip()) or re.search(r"\d", value):
        return ("a group from knowledge is the PI's name and 'group' ('<one to four given names> <Surname> group', or "
                "'lab'): no digits, no second person, nothing measured")
    return None


def knowledge_group_surname(value: Any) -> str | None:
    m = KNOWLEDGE_GROUP_SHAPE.match(str(value or "").strip())
    return m.group("surname") if m else None


def _initials(value: str) -> str:
    return "".join(w[0] for w in re.findall(r"[A-Za-z][A-Za-z'’.-]*", value) if w[0].isupper())


def knowledge_value_problem(path: Any, value: Any, token: Any, where: Any) -> str | None:
    """1.28.0: why a knowledge value may not be given for ``path`` on the anchor ``token`` (found ``where``), else
    ``None``: only :data:`KNOWLEDGE_FIELDS`, and only in the SHAPE each takes (review C1): a group "<given names>
    <Surname> group|lab" (:func:`group_shape_problem`; whose person it names is weighed by the fill, so one naming
    another person is kept, as a disagreement); an organization or facility name in words only (no digits, no units)
    that writes its anchor or whose capitalised words' initials are it (review I2: "ZZLS" for "Zz Zeta Light Source"); a
    material's long name in lower-case chemical words, hyphens and Roman-numeral parentheses only, for a FORMULA a file
    states, naming exactly that formula's elements (review I3: TiO2 is titanium and an oxide)."""
    if path not in KNOWLEDGE_FIELDS:
        allowed = ", ".join(KNOWLEDGE_FIELDS)
        return (f"knowledge never gives {path}: it may give only {allowed}. Anything measured or scientific (a "
                "potential, an energy, a concentration, a pH, QC, a time, a composition, the environment, a scan "
                "decision) is read from the files or asked")
    if not isinstance(value, str) or not value.strip() or value != value.strip():
        return "a knowledge value is a name, written as text"
    if (problem := value_problem(str(path), value)) is not None:
        return problem
    if path == GROUP_FILL_PATH:
        return group_shape_problem(value)
    if path == KNOWLEDGE_FORMULA_FIELD:
        if where != "file":
            return "a material's long name rests on the formula a FILE states (anchor where: file), never on a name"
        if not looks_like_formula(token):
            return f"the anchor {token!r} is not a chemical formula (a material's long name is given only for one)"
        if not KNOWLEDGE_MATERIAL_SHAPE.match(value):
            return ("a material's long name from knowledge is lower-case chemical words only ('titanium dioxide', "
                    "'iron(III) oxide'): no digits, %, units, commas or conditions")
        words = re.split(r"[ -]+", re.sub(_ROMAN, "", value))
        if len(words) != len(set(words)):
            return f"{value!r} repeats a word: a long name names each part once"
        named = long_name_elements(value)
        if named is None:
            return (f"{value!r} holds a word that is not a chemical name this build can check against {token!r} (element "
                    "names and oxide, hydroxide, sulfide, ... only)")
        if named != formula_elements(token):
            return f"{value!r} does not name the elements of {token!r} ({', '.join(sorted(formula_elements(token)))})"
        return None
    # the organization, the facility's name or organization: words only, and the anchor in it or its initials
    if not KNOWLEDGE_NAME_SHAPE.match(value) or re.search(r"\d", value) or NOT_A_NAME_WORD.search(value):
        return ("an organization or facility name from knowledge is words only: no digits, numbers written out, pH or "
                "units")
    t = str(token or "").strip()
    if not (_names_word(value, t) or (len(t) >= 2 and _initials(value).casefold() == re.sub(r"[^A-Za-z]", "", t).casefold())):
        return (f"the anchor {t!r} is neither a word of {value!r} nor its initials: an organization or facility name "
                "rests on the token that names it")
    return None


def _folder_label_of(bundle: Mapping) -> str:
    return str((bundle.get("source_root") or {}).get("label") or "")


def knowledge_anchor_problem(i: Mapping, bundle: Mapping, source_of: Mapping, path: Any = None) -> str | None:
    """1.28.0 (DEC-107): why the KNOWLEDGE reading ``i`` may not fill (its anchor), else ``None``: an anchor naming its
    token and where it is; the check ``annotate --from-readings`` made of it passed, by :data:`ANCHOR_CHECKER_ID`, over
    this very reading (``reading_sha256``), in the reading pass its model and findings give; a folder-name token IS a
    token of the bundle's own folder name (re-read here); a file's token is in one of the bundle's own sources with the
    bytes the import read; and the value is one knowledge may give (:func:`knowledge_value_problem`)."""
    if i.get("strength") != KNOWLEDGE:
        return "not a knowledge reading"
    a = i.get("anchor")
    if not isinstance(a, Mapping):
        return "no anchor: a knowledge reading names the exact token in the files it rests on"
    token = a.get("token")
    if not isinstance(token, str) or not token.strip():
        return "its anchor names no token"
    check = a.get("check")
    if not isinstance(check, Mapping) or check.get("result") != "pass":
        return "its anchor was not checked, or the check did not find the token"
    if check.get("checker") != ANCHOR_CHECKER_ID:
        return f"its anchor was checked by {check.get('checker')!r}, not {ANCHOR_CHECKER_ID}"
    if check.get("reading_sha256") != knowledge_reading_sha256(i):
        return "the reading is not the one whose anchor was checked (reading_sha256)"
    if check.get("reading_pass_id") != reading_pass_id_of((i.get("model") or {}).get("model_id"),
                                                           check.get("findings_sha256")):
        return "its reading-pass id is not the one its model and findings give"
    where = a.get("where")
    if where == "folder_name":
        if not anchor_in_folder_name(token, _folder_label_of(bundle)):
            return f"the anchor {token!r} is not a token of the imported folder's name"
    elif where == "file":
        src = source_of.get(a.get("source_id")) if a.get("source_id") is not None else None
        if src is None:
            return "its anchor is in a file the import did not read: no hash ties it to this bundle"
        if src.get("relative_path") != a.get("path") or not src.get("content_sha256") or (
                src.get("content_sha256") != a.get("content_sha256")):
            return "its anchor check names bytes that are not this bundle's source"
    else:
        return "its anchor says neither folder_name nor file"
    return knowledge_value_problem(path, i.get("proposed_value"), token, where) if path is not None else None


def knowledge_anchor_errors(i: Mapping, bundle: Mapping, source_of: Mapping, path_of: Mapping) -> list[str]:
    """1.28.0: the CONTRACT errors of a knowledge reading (the validator's): no anchor; a checked anchor whose reading,
    pass id, folder token or source bytes no longer match (an edit, a copy, a stale check); a field knowledge never
    gives. A reading whose anchor check did not pass is no error (it never fills)."""
    if i.get("strength") != KNOWLEDGE:
        return [f"interpretation: {i.get('interpretation_id')} carries an anchor but its strength is not "
                f"{KNOWLEDGE}"] if i.get("anchor") is not None else []
    iid = i.get("interpretation_id")
    a = i.get("anchor")
    if not isinstance(a, Mapping):
        return [f"interpretation: {iid} has strength {KNOWLEDGE} and no anchor (the exact token in the files it rests on)"]
    out = []
    t = i.get("target") or {}
    path = path_of.get((str(t.get("kind")), str(t.get("id"))))
    if path is not None and path not in KNOWLEDGE_FIELDS:
        out.append(f"interpretation: {iid} gives {path} from knowledge, which knowledge never gives")
    elif path is not None and (problem := knowledge_value_problem(path, i.get("proposed_value"), a.get("token"),
                                                                  a.get("where"))) is not None:
        out.append(f"interpretation: {iid} gives a value knowledge may not give: {problem}")
    check = a.get("check") if isinstance(a.get("check"), Mapping) else {}
    if check.get("result") != "pass":
        return out
    if check.get("reading_sha256") != knowledge_reading_sha256(i):
        out.append(f"interpretation: {iid} anchor.check.reading_sha256 is not the sha256 of the reading it keeps (its "
                   "target, value, scope or anchor was edited, or the block was copied from another reading)")
    if check.get("reading_pass_id") != reading_pass_id_of((i.get("model") or {}).get("model_id"),
                                                           check.get("findings_sha256")):
        out.append(f"interpretation: {iid} anchor.check.reading_pass_id is not rp- + sha256(model id, newline, "
                   "findings_sha256)")
    if a.get("where") == "folder_name" and not anchor_in_folder_name(a.get("token"), _folder_label_of(bundle)):
        out.append(f"interpretation: {iid} anchor {a.get('token')!r} is not a token of the imported folder's name")
    if a.get("where") == "file" and a.get("source_id") is not None:
        src = source_of.get(a.get("source_id"))
        if src is None:
            out.append(f"reference: interpretation {iid} anchor names unknown source {a.get('source_id')}")
        elif src.get("relative_path") != a.get("path") or src.get("content_sha256") != a.get("content_sha256"):
            out.append(f"interpretation: {iid} anchor names {a.get('source_id')} at {a.get('path')!r} with bytes that "
                       "are not the bundle's own source (a stale or edited check)")
    return out


def _knowledge_value_key(path: Any, value: Any) -> str:
    return " ".join(value.split()).casefold() if isinstance(value, str) else json.dumps(value, sort_keys=True)


def knowledge_refusal(bundle: Mapping, kind: str, obj: Mapping, ctx: Mapping, *, over_group: Any = None) -> str | None:
    """1.28.0 (DEC-107): why the knowledge readings of ``obj`` do not fill it (:data:`FILL_KNOWLEDGE_RULE`), else
    ``None``; ``"no knowledge reading"`` when there is none. ``over_group``: the folder's yellow '<Surname> group' this
    one would replace (it must extend it: the same surname, more words). In this order: only a MISSING value (never over
    a parser value) of :data:`KNOWLEDGE_FIELDS`; an anchor whose check holds (:func:`knowledge_anchor_problem`); every
    knowledge reading of the field for the run (or the beamtime) giving ONE value (two that disagree: asked); a scope that
    reaches the target; nothing else of the field for the run (or the beamtime) stating another value (a file, a reading,
    an answer, a disagreement of the sources); a group naming the folder's PI and never another full name the files give;
    a material's formula the run's own files do not state otherwise."""
    key = (kind, str(obj.get("candidate_id") if kind == "candidate" else obj.get("value_id")))
    readings = (ctx.get("knowledge") or {}).get(key) or []
    if not readings:
        return "no knowledge reading"
    path = obj.get("target_field_path")
    if kind == "candidate" and obj.get("value") is not None:
        return "knowledge never fills over a value the files give"
    if path not in KNOWLEDGE_FIELDS:
        return f"knowledge never gives {path}"
    if kind == "missing_value" and (obj.get("extracted_state", STATE_MISSING) != STATE_MISSING or is_answer_slot(obj)):
        return "not a missing value"
    if path not in ctx["writable"]:
        return "not a field this build writes"
    source_of = ctx.get("source_of") or {}
    problems = [knowledge_anchor_problem(i, bundle, source_of, path) for i in readings]
    usable = [i for i, p in zip(readings, problems) if p is None]
    if not usable:
        return next(p for p in problems if p)
    rid = obj.get("run_id")
    pools = [(rid, path)] + ([(None, path)] if rid is not None else [])
    field = ctx.get("knowledge_by_path") or {}
    values = {_knowledge_value_key(path, i.get("proposed_value")) for p in pools for i in field.get(p, ())
              if i.get("proposed_value") is not None}
    if rid is None:  # a beamtime value: every knowledge reading of the field, on any run, must agree
        values |= {_knowledge_value_key(path, i.get("proposed_value")) for (_, p), rs in field.items() if p == path
                   for i in rs if i.get("proposed_value") is not None}
    if len(values) > 1:
        return "two knowledge readings of this field disagree: asked"
    value = usable[0].get("proposed_value")
    if not any(reading_scope_problem(i, obj, str(path), ctx) is None for i in usable):
        return "no knowledge reading names this target in a scope that reaches it"
    if rid is not None and not ctx["naming_settled"] and not any(
            i.get("scope") != "runs" or (i.get("anchor") or {}).get("source_id") in ctx["run_sources"].get(rid, set())
            for i in usable):
        # the naming gate of a reading (reading_scope_problem): bound to its run by the run's name
        return "bound to its run by the run's name, before the naming is settled"
    if _ai_disagrees(ctx, key, path, value):
        return "a reading of the files gives this value otherwise"
    if not _reading_target_open(bundle, kind, key, obj, value, ctx):
        return "a file, a reading or a disagreement of the sources states this field otherwise"
    if rid is None and _path_disputed(bundle, ctx, str(path), lambda v: _same_fill_value(path, v, value)):
        return "a file, an answer or a reading names another value for this field"
    if path == GROUP_FILL_PATH:
        pi = folder_pi(bundle)
        surname = knowledge_group_surname(value)
        if pi is not None and (surname or "").casefold() != pi["surname"].casefold():
            return f"it names another person than the folder's PI {pi['surname']!r}: asked"
        if pi is None and not any((surname or "").casefold() == str((i.get("anchor") or {}).get("token")).casefold()
                                  for i in usable):
            return "it does not name the person its anchor names"
        found = ctx.get("group") or {}
        person = value.rsplit(" ", 1)[0]
        if found.get("full_name") and not same_person(found["full_name"], person):
            return f"the files name the PI in full otherwise ({found.get('full_name')!r})"
        other = sorted(n for n in files_full_names(bundle, ctx, surname) if not same_person(n, person))
        if other:
            return f"a file names another person of that surname ({other[0]!r}): asked"
        if over_group is not None:
            folder_person = str(over_group).rsplit(" ", 1)[0]
            longer = len(person) > len(folder_person)
            if _same_text(value, over_group) or not longer or not (len(folder_person.split()) == 1
                                                                   or same_person(folder_person, person)):
                return "it does not extend the folder's group (the same person, named in full)"
    if path == KNOWLEDGE_FORMULA_FIELD:
        tokens = {str((i.get("anchor") or {}).get("token")) for i in usable}
        stated = [v for (_, v) in (ctx.get("readings_of") or {}).get((rid, "sample.material.formula"), ()) if v is not None]
        if stated and not any(_same_text(v, t) for v in stated for t in tokens):
            return "the run's own files state another formula"
        # review I3: the formula is one stated FOR these runs: their formula value, or a line naming their sample
        if not any(formula_stated_for(i, rid, ctx, stated) for i in usable):
            return "the anchor's formula is not stated for this sample (its line names another sample, or none)"
    return None


def formula_stated_for(i: Mapping, rid: Any, ctx: Mapping, stated: Sequence[Any] = ()) -> bool:
    """1.28.0 (review I3): whether a knowledge reading's anchor formula is stated FOR run ``rid``: the run's own formula
    value is it, or the anchor's line names the run's sample (its label or a ``Sample N <code>`` heading code), and
    names no other sample of the beamtime."""
    from .reading_tie import heading_codes, label_key

    a = i.get("anchor") or {}
    token = a.get("token")
    if any(_same_text(v, token) for v in stated):
        return True
    line = a.get("line_text")
    if not isinstance(line, str) or rid is None:
        return False
    keys = {label_key(w) for w in re.findall(r"[A-Za-z0-9][A-Za-z0-9_.-]*", line)} | heading_codes(line)
    keys.discard("")
    mine = sample_labels(rid, ctx)
    others = set().union(*(v for r, v in (ctx.get("sample_labels") or {}).items() if r != rid)) - mine
    return bool(keys & mine) and not (keys & others)


def same_person(a: Any, b: Any) -> bool:
    """1.28.0: two full names of one person: the same surname and given names that agree word for word, an initial
    standing for its name ("D. Quillfeather" and "Dora Quillfeather"); never two different given names."""
    wa, wb = str(a or "").split(), str(b or "").split()
    if not wa or not wb or wa[-1].casefold() != wb[-1].casefold():
        return False
    for x, y in zip(wa[:-1], wb[:-1]):
        x, y = x.rstrip(".").casefold(), y.rstrip(".").casefold()
        if not (x == y or (len(x) == 1 and y.startswith(x)) or (len(y) == 1 and x.startswith(y))):
            return False
    return True


def files_full_names(bundle: Mapping, ctx: Mapping, surname: Any) -> set[str]:
    """1.28.0 (review minor): every full name ending in ``surname`` the files give at a labelled position (``PI:``,
    ``Users:``, "group of ...", in the readme's header lines or a checked reading's quote) or as a contributor: another
    such person stops a knowledge group of that surname. Never any capitalised words (round 5 of the group rule)."""
    if not isinstance(surname, str) or not surname:
        return set()
    out: set[str] = set()
    for p, _t, _kind in _labelled_people(_people_texts(bundle, ctx)):
        if _ends_in(p, surname) and len(p.split()) > 1:
            out.add(p)
    for t in _contributor_texts(bundle):
        if _ends_in(t["name"], surname) and len(t["name"].split()) > 1:
            out.add(t["name"])
    return out


def knowledge_fill_for(bundle: Mapping, kind: str, obj: Mapping, ctx: Mapping, *,
                       over_group: Any = None) -> tuple | None:
    """1.28.0 (DEC-107): ``(rule id, value, reading ids, reading-pass ids)`` of :data:`FILL_KNOWLEDGE_RULE_ID` for ONE
    undecided missing value, else ``None`` (:func:`knowledge_refusal` says why)."""
    if knowledge_refusal(bundle, kind, obj, ctx, over_group=over_group) is not None:
        return None
    key = (kind, str(obj.get("candidate_id") if kind == "candidate" else obj.get("value_id")))
    path = obj.get("target_field_path")
    usable = [i for i in ctx["knowledge"][key]
              if knowledge_anchor_problem(i, bundle, ctx.get("source_of") or {}, path) is None
              and reading_scope_problem(i, obj, str(path), ctx) is None]
    ids = sorted({str(i.get("interpretation_id")) for i in usable})[:MAX_FILL_READINGS]
    passes = sorted({str(((i.get("anchor") or {}).get("check") or {}).get("reading_pass_id")) for i in usable})
    return FILL_KNOWLEDGE_RULE_ID, usable[0].get("proposed_value"), ids, passes[:MAX_FILL_READINGS]


def knowledge_group_dissents(bundle: Mapping, ctx: Mapping) -> bool:
    """1.28.0: a knowledge reading of the producing group whose anchor holds and that names ANOTHER person than the
    folder's PI: it is a disagreement, so the folder's group is not filled either (asked)."""
    pi = folder_pi(bundle)
    if pi is None:
        return False
    source_of = ctx.get("source_of") or {}
    for (_, path), readings in (ctx.get("knowledge_by_path") or {}).items():
        if path != GROUP_FILL_PATH:
            continue
        for i in readings:
            if (knowledge_anchor_problem(i, bundle, source_of, path) is None
                    and (knowledge_group_surname(i.get("proposed_value")) or "").casefold() != pi["surname"].casefold()):
                return True
    return False


def knowledge_anchor_witness(i: Mapping) -> dict:
    """1.28.0: the draft evidence of a knowledge fill's anchor: the folder's name, or the file and locator, with the
    token as its quote, and the reading it rests on."""
    a = i.get("anchor") or {}
    folder = a.get("where") == "folder_name"
    return {"source_type": "file_listing" if folder else "document",
            "source_file": str(a.get("folder_label") or "(the imported folder)") if folder else str(a.get("path") or "(unlocated)"),
            "locator": "the imported folder's name" if folder else a.get("locator"),
            "quote": str(a.get("token")), "method": "ai_interpretation",
            "method_id": (i.get("model") or {}).get("model_id"), "relation": "supports",
            "interpretation_id": i.get("interpretation_id"), "strength": KNOWLEDGE,
            "reading_pass_id": (a.get("check") or {}).get("reading_pass_id"),
            "anchor_check": {"result": (a.get("check") or {}).get("result"), "checker": (a.get("check") or {}).get("checker"),
                             **({"content_sha256": a.get("content_sha256")} if not folder else {})}}


def knowledge_reason(i: Mapping) -> str:
    """1.28.0: the plain reason of a knowledge fill: "from Claude's general knowledge, anchored on '<token>' in
    <where>"."""
    a = i.get("anchor") or {}
    where = ("the folder name" if a.get("where") == "folder_name"
             else ", ".join(str(x) for x in (a.get("path"), a.get("locator")) if x) or "a file")
    return f"from Claude's general knowledge, anchored on '{a.get('token')}' in {where}"


# --- folder and people, and the held potential (1.20.0, slice 3 of DEC-96, DEC-98) ----------------------------------
#
# Four rules over what the import already holds: the run's own set-point beside corroboration that it was
# electrochemical, with the beamtime's environment convention the scientist gave once (the environment); the folder
# name beside the SPEC headers' fingerprint (the facility and beamline, and the producing organization); and the PI
# the folder names, beside a second source (the producing group). Each is a MISSING value's rule: a field a reader or a
# reading already gives keeps its own rule, and any candidate of the field for the run leaves the missing value to it
# (never two fills). Every rule refuses where anything dissents, and a decision always wins.

ENVIRONMENT_PATH = "context.environment"
POTENTIAL_SETPOINT_PATH = "context.electrochemistry.potential_setpoint_V"
FACILITY_NAME_FILL_PATH = "system.facility.facility_name"
BEAMLINE_FILL_PATH = "system.facility.beamline"
ORGANIZATION_FILL_PATH = "attribution.produced_by.organization"
GROUP_FILL_PATH = "attribution.produced_by.group"
#: the fields whose dispute (another value, or a scientist's reject) stops the facility and organization rules
FACILITY_DISPUTE_PATHS = (FACILITY_NAME_FILL_PATH, BEAMLINE_FILL_PATH, ORGANIZATION_FILL_PATH)
#: :data:`FILL_ENVIRONMENT_RULE_ID`'s corroboration: a field whose stated value says the run was electrochemical.
ECHEM_CORROBORATION_PATHS = frozenset({
    "context.electrochemistry.electrolyte.name", "context.electrochemistry.electrolyte.concentration_M",
    "context.electrochemistry.pH", "context.electrochemistry.cell_type", "context.electrochemistry.reaction",
    "context.reaction.name", CONTROL_MODE_PATH})
#: the electrolyte fields a "no electrolyte" value of blocks the rule (and never corroborates)
_ELECTROLYTE_PATHS = frozenset({"context.electrochemistry.electrolyte.name",
                                "context.electrochemistry.electrolyte.concentration_M"})
#: values that state nothing, so they corroborate nothing (they block nothing either)
_STATES_NOTHING = frozenset({"not_reported", "not reported", "unknown", "not_applicable", "not applicable", "n/a"})
#: the control mode that means no potential was held (a name's OCV / OCP, ``suggestions.OPEN_CIRCUIT_RULE_ID``)
OPEN_CIRCUIT_MODE = "open_circuit"
_ECHEM_CONTROL_WORD = re.compile(r"(?i)chrono-?amperometr|chrono-?potentiometr|potentiostat")
#: run classifications that are never a sample measurement (``grouping.run_role`` reads the same two)
NOT_A_SAMPLE_SOURCE_TYPES = frozenset({"standard_or_reference", "alignment"})
#: A run's own NAME token (split on ``_``, ``-``, spaces and dots) that names an environment, or says no potential
#: was held, or no electrolyte was there: the run is then never filled, and its environment is asked. Conservative: any
#: environment word (``insitu``, ``exsitu``, ``operando``, ``postmortem``, ``air``, ``ambient``, ``pristine``,
#: ``vacuum``), open circuit (``OCV``, ``OCP``, ``atOCV``, ``OCV1``), the dry convention's tokens (DEC-70: ``dry``,
#: ``dried``, ``NoElectrolyte``) and as-is. Never ``after`` (a potential-held run is named ``after500Cycling_100mV``).
_ENVIRONMENT_NAME_TOKEN = re.compile(
    r"(?i)^(?:(?:at)?oc[vp]|dry|dried|noelectrolyte\w*|noelec\w*|asis|asreceived|insitu|exsitu|operando|"
    r"inoperando|postmortem|air|ambient|pristine|vacuum|uhv|opencircuit\w*)\d*$")  # round 3: digits after any word
#: two name tokens that together are one such word
_ENVIRONMENT_NAME_PAIRS = frozenset({("as", "is"), ("as", "received"), ("open", "circuit"), ("in", "situ"),
                                     ("ex", "situ"), ("post", "mortem"), ("in", "operando")})


def _name_says_environment(run: Mapping) -> str | None:
    """The token (or the two tokens) of the run's own name (its stem and label) that names an environment, open
    circuit, dry, no electrolyte or as-is (:data:`_ENVIRONMENT_NAME_TOKEN`), else ``None``."""
    for text in (run.get("stem"), run.get("label")):
        toks = [t for t in re.split(r"[_\s·.,;()\-]+", str(text or "")) if t]
        for i, tok in enumerate(toks):
            if _ENVIRONMENT_NAME_TOKEN.match(tok):
                return tok
            nxt = toks[i + 1].casefold() if i + 1 < len(toks) else ""
            if (tok.casefold(), nxt) in _ENVIRONMENT_NAME_PAIRS:
                return f"{tok} {toks[i + 1]}"
    return None


def says_no_electrolyte(value: Any) -> bool:
    """Whether a value of an electrolyte field says there was NO electrolyte: ``none``, ``None (dry)``, ``dry``,
    ``dried``, ``no electrolyte``, ``without`` (``without electrolyte``), ``not used``, ``n/a``, ``NoElectrolyte``, or a
    concentration of zero. Conservative: a word that may say so blocks (the run is then asked)."""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return value == 0
    if not isinstance(value, str):
        return False
    words = re.findall(r"[a-z]+", value.casefold())
    text = " ".join(words)
    if text in ("n a", "na"):  # n/a, N/A
        return True
    return bool(set(words) & {"none", "dry", "dried", "nil", "noelectrolyte", "without"}) or any(
        p in text for p in ("no electrolyte", "no liquid", "not used"))


def _says_no_held_potential(c: Mapping, value: Any) -> str | None:
    """What a candidate of a run (its governing ``value``) states that means no potential was held, or there was no
    electrolyte: the dry state, the medium ``none`` (NoElectrolyte), the as-is state, the control mode open circuit, an
    electrolyte value of none or dry, else ``None``."""
    sk = c.get("statement_key")
    tos = {str(n.get("to")).casefold() for e in c.get("evidence") or () if e.get("method") != "ai_interpretation"
           for n in e.get("normalization") or () if isinstance(n, Mapping) and n.get("to") is not None}
    literals = {str(x).casefold() for x in c.get("observed_literals") or ()}
    if sk == "dry_state":
        return "the run's name says it was dry"
    if sk == "electrolyte_or_medium" and (c.get("value") == "none" or "none" in tos
                                          or any(lit.startswith("noelectrolyte") for lit in literals)):
        return "the run's name says there was no electrolyte"
    if sk == "before_after_state" and (c.get("value") == "as_is" or "as_is" in tos):
        return "the run's name says it was measured as-is"
    if c.get("target_field_path") == CONTROL_MODE_PATH and OPEN_CIRCUIT_MODE in (value, c.get("value")):
        return "the run's control mode is open circuit"
    if c.get("target_field_path") in _ELECTROLYTE_PATHS and (says_no_electrolyte(value) or says_no_electrolyte(c.get("value"))):
        return "the run's electrolyte is none"
    return None


def _no_held_potential_value(path: Any, value: Any) -> str | None:
    """What an ANSWER or a READING at ``path`` says that means no potential was held or no electrolyte was there."""
    if path == CONTROL_MODE_PATH and value == OPEN_CIRCUIT_MODE:
        return "open circuit"
    if path in _ELECTROLYTE_PATHS and says_no_electrolyte(value):
        return "no electrolyte"
    return None


def _corroborates(path: Any, value: Any) -> bool:
    """A value at ``path`` that says the run was electrochemical (never one that states nothing, or no electrolyte)."""
    if path not in ECHEM_CORROBORATION_PATHS or value is None or _no_held_potential_value(path, value):
        return False
    return not (isinstance(value, str) and value.strip().casefold() in _STATES_NOTHING)


#: round 4: words of a sentence that make it no statement of what WAS done (a plan, an intent, a condition)
_INTENT_WORDS = frozenset({"planned", "plan", "plans", "planning", "will", "would", "should", "intended",
                           "intend", "intends", "could", "unable", "future", "might", "may", "hope", "hoped",
                           "proposed", "propose", "want", "wanted"})
#: round 5: "next" says a plan only with what comes next ("next beamtime"; "the next scan ran under …" is no plan)
_NEXT_PLANS = frozenset({"beamtime", "time", "week", "visit"})
#: round 4: words (or word pairs) of a quote that say some measurement it speaks of was NOT under potential control in
#: electrolyte. Round 5: dry, ex situ and no electrolyte block anywhere in the quote (``dry`` right before a purge gas
#: or a box is a purge, not a dry sample); open circuit (OCV, OCP) and as-is block too, except an open-circuit step tied
#: to the chronoamperometry that FOLLOWS it in the same sentence ("OCV for 5 min, then chronoamperometry").
_NOT_HELD_WORDS = frozenset({"dry", "dried", "exsitu", "noelectrolyte"})
_NOT_HELD_PAIRS = frozenset({("ex", "situ"), ("no", "electrolyte"), ("without", "electrolyte")})
_DRY_PURGE = frozenset({"n2", "nitrogen", "ar", "argon", "gas", "air", "box", "he", "helium"})
_OPEN_CIRCUIT_WORDS = frozenset({"ocv", "ocp", "opencircuit"})
_AS_IS_WORDS = frozenset({"asis", "asreceived"})
#: an open-circuit step tied to the control step after it: "<OCV> … then / followed by / before … <control>", or
#: "<control> … after … <OCV>"
_OCV_THEN_CONTROL = re.compile(r"(?i)\b(?:ocv|ocp|open[ -]?circuit)\b.*?\b(?:then|followed by|before)\b.*?"
                               r"(?:chrono-?amperometr|chrono-?potentiometr|potentiostat)")
_CONTROL_AFTER_OCV = re.compile(r"(?i)(?:chrono-?amperometr|chrono-?potentiometr|potentiostat)\w*\s+(?:\S+\s+){0,3}?"
                                r"after\s+(?:\S+\s+){0,3}?(?:ocv|ocp|open[ -]?circuit)\b")
#: a sample a quote names: "sample ZZ9", "samples ZZ1": the code CASE-SENSITIVE (round 5: a code has a digit, or is two
#: or more capitals; "samples were measured" names none)
_QUOTE_SAMPLE = re.compile(r"\b(?i:samples?)\s*(?:#\s*)?([A-Za-z]*\d[\w\-]*|[A-Z]{2,}[\w\-]*)")
_MONTH_NAMES = frozenset({"jan", "january", "feb", "february", "mar", "march", "apr", "april", "may", "jun", "june",
                          "jul", "july", "aug", "august", "sep", "sept", "september", "oct", "october", "nov",
                          "november", "dec", "december"})


def _quote_sentences(quote: Any) -> list[str]:
    from .reading_tie import _plain

    text = re.sub(r"n['’]t\b", " not", _plain(quote), flags=re.IGNORECASE)
    return re.split(r";|\.(?!\d)|\n\s*\n", text)


def _intent_in(words: Sequence[str]) -> bool:
    """A word of a plan or intent among ``words`` (round 5: "May" with a day or a year beside it is a date; "next" only
    with beamtime / time / week / visit)."""
    for n, w in enumerate(words):
        if w == "may":
            before = words[n - 1] if n else ""
            after = words[n + 1] if n + 1 < len(words) else ""
            if re.fullmatch(r"\d{1,2}|\d{4}", after) or re.fullmatch(r"\d{1,2}", before):
                continue  # a date: "3 May 2031", "May 3"
            return True
        if w in _INTENT_WORDS:
            return True
        if w == "next" and n + 1 < len(words) and words[n + 1] in _NEXT_PLANS:
            return True
    return False


def _control_clause_conditional(sentence: str) -> bool:
    """Round 5: whether the clause that names the control is itself conditional ("chronoamperometry only if the cell
    held", "if it held, chronoamperometry"). The sentence is cut into clauses at a comma and at "then"; the clause with
    the control word must not hold "if" or "unless". An "if" governing another clause ("if it drifted it was reset, then
    chronoamperometry continued") does not stop it. A sentence that STARTS with "if" and has no "then" is one condition
    over all of it."""
    low = sentence.casefold()
    clauses = re.split(r",|\bthen\b", low)
    # round 6: a leading "<word>:" or date prefix ("Note:", "3 May:", "SYNTHETIC:") is set aside before the leading-if test
    opening = re.sub(r"^\s*(?:[^\s:]+(?:\s+[^\s:]+){0,2})\s*:\s*", "", low, count=1)
    if re.match(r"\s*(?:if|unless)\b", opening) and not re.search(r"\bthen\b", low):
        return True
    for clause in clauses:
        if _ECHEM_CONTROL_WORD.search(clause) and re.search(r"\b(?:if|unless)\b", clause):
            return True
    return False


def _control_sentence(quote: Any) -> str | None:
    """The first sentence of ``quote`` that names chronoamperometry, chronopotentiometry or a potentiostat, with no
    negation in it (``reading_tie``'s negations), no word of a plan or an intent (round 4: "planned for the next
    beamtime", "could not"; round 5: never a date's "May", and "next" only for a later visit), and the control's own
    clause not conditional (:func:`_control_clause_conditional`); else ``None``."""
    from .reading_tie import NEGATIONS

    for sentence in _quote_sentences(quote):
        words = re.findall(r"[0-9a-z]+", sentence.casefold())
        if (_ECHEM_CONTROL_WORD.search(sentence) and not any(w in NEGATIONS for w in words)
                and not _intent_in(words) and not _control_clause_conditional(sentence)):
            return sentence
    return None


def _quote_names_echem_control(quote: Any) -> bool:
    """:func:`_control_sentence` finds one."""
    return _control_sentence(quote) is not None


def _control_clause(sentence: str) -> str:
    """Round 6: the clause of ``sentence`` (cut at ``,``, ``;`` and "then") that names the control."""
    return next((c for c in re.split(r"[,;]|\bthen\b", sentence, flags=re.IGNORECASE) if _ECHEM_CONTROL_WORD.search(c)),
                sentence)


def _samples_named(text: str, known: set[str]) -> set[str]:
    """The sample labels ``text`` names: ``sample <code>`` (a case-sensitive code), a ``Sample <n> <code>`` heading, or
    a known label written as a word, as ``reading_tie.label_key`` keys (each with a letter)."""
    from .reading_tie import heading_codes, label_key

    named = {label_key(m.group(1)) for m in _QUOTE_SAMPLE.finditer(text)} | heading_codes(text)
    named |= {k for tok in re.findall(r"[A-Za-z0-9][A-Za-z0-9\-_]*", text) if (k := label_key(tok)) in known}
    return {n for n in named if n and any(ch.isalpha() for ch in n)}


def _quote_says_not_held(quote: Any) -> bool:
    """Round 4: the quote holds a word saying some measurement was dry, ex situ, without electrolyte, as-is or at open
    circuit (``ZZ1 was measured dry after the hold``). Round 5: ``dry`` right before a purge gas or a box (``dry N2``)
    is no dry sample; an open-circuit step tied to the control that follows it in the same sentence ("OCV for 5 min,
    then chronoamperometry at 1.4 V", "chronoamperometry after OCV") is no open-circuit measurement. Anywhere else in
    the quote, an open-circuit or as-is word still stops it (conservative: never only in the matched sentence)."""
    from .reading_tie import words

    ws = words(quote)
    pairs = list(zip(ws, ws[1:]))
    for n, w in enumerate(ws):
        if w in _NOT_HELD_WORDS and not (w == "dry" and n + 1 < len(ws) and ws[n + 1] in _DRY_PURGE):
            return True
    if any(p in _NOT_HELD_PAIRS for p in pairs):
        return True
    if set(ws) & _AS_IS_WORDS or any(p in (("as", "is"), ("as", "received")) for p in pairs):
        return True
    for sentence in _quote_sentences(quote):
        sw = words(sentence)
        says_ocv = bool(set(sw) & _OPEN_CIRCUIT_WORDS) or ("open", "circuit") in set(zip(sw, sw[1:]))
        if says_ocv and not (_OCV_THEN_CONTROL.search(sentence) or _CONTROL_AFTER_OCV.search(sentence)):
            return True
    return False


def _value_says_not_held(path: Any, value: Any) -> bool:
    """A value a reading carries that says dry, ex situ, no electrolyte or open circuit (at any field)."""
    if value is None:
        return False
    if isinstance(value, str) and value.strip().casefold() in ("ex_situ", "ex situ", "exsitu", OPEN_CIRCUIT_MODE):
        return True
    return says_no_electrolyte(value) if isinstance(value, str) or path in _ELECTROLYTE_PATHS else False


def _quote_corroboration(i: Mapping, path: Any, ctx: Mapping) -> tuple[bool, set[str] | None]:
    """Round 4: ``(corroborates, runs)`` for a quote-checked reading's QUOTE (whatever its strength). It corroborates
    only when ALL hold: a sentence names the instrument's control with no negation and no intent word
    (:func:`_quote_names_echem_control`); the whole quote says nothing dry, ex situ, without electrolyte, as-is or at
    open circuit (:func:`_quote_says_not_held`); the reading's own value says none of those either. ``runs``: ``None``
    when the quote names no sample (it corroborates the reading's own scope); else only the runs carrying a sample label
    it names (``sample ZZ9``, or a run's own label such as ``ZZ1``; slice 2's ``sample_labels``) — none when no run
    carries it ("protocol for sample ZZ9 only" corroborates no ZZ1 run)."""
    quote = i.get("quote")
    sentence = _control_sentence(quote) if isinstance(quote, str) else None
    if sentence is None:
        return False, None
    if _quote_says_not_held(quote) or _value_says_not_held(path, i.get("proposed_value")):
        return False, None
    labels_of = ctx.get("sample_labels") or {}
    known = {lab for labs in labels_of.values() for lab in labs if len(lab) >= 2 and any(ch.isalpha() for ch in lab)}
    # round 6: the samples are read from the CONTROL'S OWN CLAUSE; a sample named anywhere else in the quote ("ZZ1 held
    # at OCV, then chronoamperometry on ZZ2") means the quote speaks of several samples in several states, so it
    # corroborates nothing. A "sample <code>" with a code (a digit, or two or more capitals: case-sensitive) names a
    # sample, known or not: an unknown code names ANOTHER sample, so it corroborates no run here ("for sample ZZ9 only")
    clause = _control_clause(sentence)
    start = quote.find(clause) if clause in quote else -1
    outside = (quote[:start] + " " + quote[start + len(clause):]) if start >= 0 else quote.replace(sentence, " ")
    if _samples_named(outside, known):
        return False, None
    named = _samples_named(clause, known)
    if not named:
        return True, None
    return True, {rid for rid, labs in labels_of.items() if labs & named}


def _checked_reading(i: Mapping, ctx: Mapping) -> bool:
    return (isinstance(i, Mapping) and i.get("strength") == "stated"
            and reading_quote_problem(i, ctx["source_of"]) is None)


def _setpoint_reading_ok(c: Mapping, ctx: Mapping) -> bool:
    """:data:`FILL_ENVIRONMENT_RULE_ID`'s first condition, for ONE candidate: the run's OWN set-point, read by a
    deterministic reader from the run's files (a file-name token or a header line), with a finite value, its sources
    agreeing, not conflicting, not held, no conflict naming it, no contradicting witness, no other reading of the
    set-point for the run open or differing, and no AI reading of it disagreeing. A scientist's confirm or correct
    leaves it a set-point; a reject was never passed here. The scale is not looked at (DEC-88's gate is the
    composer's, for the set-point itself)."""
    value = c.get("value")
    rid = c.get("run_id")
    if c.get("kind") != "field" or rid is None or c.get("target_field_path") != POTENTIAL_SETPOINT_PATH:
        return False
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return False
    sb = c.get("state_basis") or {}
    if c.get("extracted_state") == STATE_CONFLICTING or sb.get("agreement") != "sources_agree":
        return False
    if sb.get("determinism") != "deterministic" or sb.get("unresolved_reason") is not None:
        return False
    if sb.get("not_proposable_reason") in HELD_REASONS or sb.get("review_status") == "resolved" or c.get(
            "standing_resolution") or sb.get("resolved_by_rule") is not None:
        return False
    witnesses = [e for e in c.get("evidence") or () if e.get("method") != "ai_interpretation"]
    if not witnesses or any(e.get("relation") == "contradicts" or e.get("method") != "deterministic_parser"
                            for e in witnesses):
        return False
    if not any(e.get("relation") == "supports" for e in witnesses):
        return False
    if ctx.get("real_conflict_ids_of", ctx["conflict_ids_of"]).get(c.get("candidate_id")):
        return False
    disputed = ctx["disputed"]
    if (rid, POTENTIAL_SETPOINT_PATH) in disputed or (None, POTENTIAL_SETPOINT_PATH) in disputed:
        return False
    if _field_dissents(rid, POTENTIAL_SETPOINT_PATH, c.get("candidate_id"), value, ctx):
        return False
    if not ctx["naming_settled"] and any(_position_dependent(e) for e in witnesses if e.get("relation") == "supports"):
        return False
    return not _ai_disagrees(ctx, ("candidate", str(c.get("candidate_id"))), POTENTIAL_SETPOINT_PATH, value)


def _held_potential_facts(bundle: Mapping, ctx: Mapping, decision_of: Mapping) -> dict:
    """:data:`FILL_ENVIRONMENT_RULE_ID`'s evidence, read once: ``{"runs": {run_id: {setpoints, corroboration, blocked,
    env_readings}}, "beamtime": {corroboration, blocked, env_readings}}``. ``setpoints``: the run's own set-point
    candidates (:func:`_setpoint_reading_ok`); ``corroboration``: ``(kind, id)`` of what shows the run (or the beamtime)
    was electrochemical — a candidate no scientist rejected, a scientist's answer, or a checked stated reading, with a
    value at :data:`ECHEM_CORROBORATION_PATHS` (:func:`_corroborates`), or a checked stated reading whose quote names
    the instrument's control (:func:`_quote_names_echem_control`); ``blocked``: why the rule never reaches that run (not
    a sample measurement; an environment word in its name; anything — its name, a file value, an answer or a reading of
    the run or of the beamtime — saying open circuit, dry, as-is or no electrolyte); ``env_readings``: ``(target,
    value, strength)`` of every AI reading of the run's (or the beamtime's) environment."""
    from .grouping import run_role

    source_of = ctx["source_of"]
    conflict_ids_of = ctx["conflict_ids_of"]
    runs = {r.get("run_id"): r for r in bundle.get("runs") or () if isinstance(r, Mapping)}
    facts = {rid: {"setpoints": [], "corroboration": [], "blocked": None, "env_readings": []} for rid in runs}
    beamtime = {"corroboration": [], "blocked": None, "env_readings": []}
    ref_paths: dict[tuple, str | None] = {}  # 1.28.0 (review of slice 5h): the field each corroboration speaks to
    ref_classes: dict[tuple, set] = {}  # 1.28.0 (review I5): the electrolyte kind (acid / base) each one says
    ref_values: dict[tuple, Any] = {}  # 1.28.0 (re-review): the value each one gives, and its words
    ref_said: dict[tuple, str] = {}
    general: set[tuple] = set()  # 1.28.0 (review I5): readings quoting a logbook line before any sample section
    heading_lines = {x.get("source_id"): [int(n) for n in x.get("heading_lines") or ()]
                     for x in (bundle.get("experiment") or {}).get("logbook_sections") or () if isinstance(x, Mapping)}

    def at(rid):
        return beamtime if rid is None else facts.get(rid)

    def block(rid, why):
        f = at(rid)
        if f is not None and f["blocked"] is None:
            f["blocked"] = why

    def corroborate(rid, ref, path=None, said=None, value=None):
        f = at(rid)
        if f is not None:
            f["corroboration"].append(ref)
            ref_paths.setdefault(ref, path)
            if path in _ELECTROLYTE_FACT_PATHS:
                ref_classes.setdefault(ref, electrolyte_kinds(path, said))
                ref_values.setdefault(ref, value if value is not None else said)
                ref_said.setdefault(ref, str(said or "")[:200])

    context = context_run_ids(bundle)
    for rid, r in runs.items():
        if r.get("source_type") in NOT_A_SAMPLE_SOURCE_TYPES or run_role(r, source_of)[0] != "sample":
            block(rid, "a reference, standard or alignment run, not a sample measurement")
        if not r.get("run_candidate") or rid in context:
            block(rid, "not a measurement run a record is built from (or kept only as context)")  # round 3, I-2
        said = _name_says_environment(r)
        if said:
            block(rid, f"the run's own name says {said!r}")
    key_to_run = {r.get("run_key"): rid for rid, r in runs.items()}
    for g in bundle.get("record_groups") or ():
        if g.get("status") in LIVE_GROUP_STATUSES and g.get("role") not in (None, "sample"):
            for k in g.get("member_run_keys") or ():
                if key_to_run.get(k) is not None:
                    block(key_to_run[k], f"its record group's role is {g.get('role')}")
    for c in bundle.get("candidates") or ():
        rid, path = c.get("run_id"), c.get("target_field_path")
        d = candidate_decision(bundle, c, decision_of, conflict_ids_of)
        rejected = d is not None and d.get("decision") == "reject"
        value = None if rejected else final_value(c.get("value"), d, c.get("readings"))
        said = _says_no_held_potential(c, value) if not rejected else None
        if said:
            block(rid, said)
            continue
        if rejected:
            continue
        if path == POTENTIAL_SETPOINT_PATH and rid in facts and _setpoint_reading_ok(c, ctx):
            facts[rid]["setpoints"].append(str(c.get("candidate_id")))
        if _corroborates(path, value):
            corroborate(rid, ("candidate", str(c.get("candidate_id"))), path, value)
    for m in bundle.get("missing_values") or ():
        path, rid = m.get("target_field_path"), m.get("run_id")
        if path not in ECHEM_CORROBORATION_PATHS:
            continue
        d = decision_of.get(("missing_value", str(m.get("value_id"))))
        if d is None or d.get("decision") not in CONFIRMING_DECISIONS:
            continue
        value = final_value(None, d)
        said = _no_held_potential_value(path, value)
        if said:
            block(rid, f"a scientist answered {said}")
        elif _corroborates(path, value):
            corroborate(rid, ("decision", str(d.get("decision_id"))), path, value)
    for i in bundle.get("ai_interpretations") or ():
        t = i.get("target") if isinstance(i, Mapping) else None
        if not isinstance(t, Mapping):
            continue
        key = (str(t.get("kind")), str(t.get("id")))
        obj = ctx["target_of"].get(key)
        if obj is None:
            continue
        rid, path, v = obj.get("run_id"), obj.get("target_field_path"), i.get("proposed_value")
        where = None if i.get("scope") == "experiment" else rid
        # round 3, I-3: a reading whose QUOTE passed the check corroborates through its quote's own words, whatever its
        # strength (an inferred VALUE does not make the checked words untrue: they say the data were taken under the
        # instrument's control); its value corroborates only when the reading is stated
        quote_checked = isinstance(i, Mapping) and reading_quote_problem(i, ctx["source_of"]) is None
        by_quote, quote_runs = _quote_corroboration(i, path, ctx) if quote_checked else (False, None)
        ref = ("reading", str(i.get("interpretation_id")))
        if _quotes_general_line(i, heading_lines):
            general.add(ref)

        reading_words = f"{v} {i.get('quote') or ''}"  # what the reading says, for its electrolyte kind

        def by_the_quote():
            if quote_runs is None:
                corroborate(where, ref, path, reading_words, v)
            else:  # the quote names samples: only their runs (and only the reading's own run, for a runs-scoped one)
                for r in sorted(quote_runs):
                    if where is None or r == where:
                        corroborate(r, ref, path, reading_words, v)

        if path == ENVIRONMENT_PATH:
            f = at(rid)
            if f is not None:
                f["env_readings"].append((key, v, i.get("strength")))
            if by_quote:
                by_the_quote()
            continue
        said = _no_held_potential_value(path, v)
        if said:
            block(where, f"a reading says {said}")  # any strength: conservative
            continue
        if _checked_reading(i, ctx) and _corroborates(path, v):
            corroborate(where, ref, path, reading_words, v)
        elif by_quote:
            by_the_quote()
    # 1.28.0 (review I5): the electrolyte kind each run's OWN name and own file values say ("acid" in the name)
    run_kinds: dict[str, set] = {}
    for rid, r in runs.items():
        run_kinds[rid] = electrolyte_kinds(None, r.get("stem"))
    for c in bundle.get("candidates") or ():
        rid = c.get("run_id")
        if rid in run_kinds and c.get("target_field_path") in _ELECTROLYTE_FACT_PATHS:
            for lit in [c.get("value"), *(c.get("observed_literals") or ())]:
                run_kinds[rid] |= electrolyte_kinds(c.get("target_field_path"), lit)
    return {"runs": facts, "beamtime": beamtime, "ref_paths": ref_paths, "ref_classes": ref_classes,
            "general": general, "run_kinds": run_kinds, "ref_values": ref_values, "ref_said": ref_said}


#: 1.28.0 (review I5): the words that say an electrolyte is acidic or basic, as a whole word (an underscore or a digit
#: is a boundary: ``01_ZZ1_acid_...``)
_ACID_WORDS = re.compile(r"(?i)(?<![A-Za-z])(?:acid|acidic|h2so4|hclo4|hcl|hno3|h3po4)(?![A-Za-z])")
_BASE_WORDS = re.compile(r"(?i)(?<![A-Za-z])(?:base|basic|alkaline|alk|koh|naoh|lioh|csoh|rboh)(?![A-Za-z])")


def electrolyte_kinds(path: Any, said: Any) -> set[str]:
    """1.28.0 (review I5): ``{"acid"}``, ``{"base"}``, both or neither: what a value, a quote or a run's name says the
    electrolyte is (an acid or base word or formula; a pH below 6 or above 8)."""
    out: set[str] = set()
    if path == "context.electrochemistry.pH" and isinstance(said, (int, float)) and not isinstance(said, bool):
        return {"acid"} if said < 6 else {"base"} if said > 8 else set()
    text = str(said or "")
    if _ACID_WORDS.search(text):
        out.add("acid")
    if _BASE_WORDS.search(text):
        out.add("base")
    return out


def _quotes_general_line(i: Mapping, heading_lines: Mapping[Any, list[int]]) -> bool:
    """1.28.0 (review I5): whether a checked reading's quote is on a line of a logbook BEFORE its first ``Sample N``
    heading (a protocol or general part): it is about the whole beamtime even when it was scoped to runs."""
    qc = i.get("quote_check") if isinstance(i.get("quote_check"), Mapping) else {}
    f = next(iter(qc.get("files") or ()), {}) if isinstance(qc, Mapping) else {}
    if not isinstance(f, Mapping) or f.get("source_id") not in heading_lines:
        return False
    lines = f.get("lines") or ()
    if not lines:
        return False
    heads = heading_lines[f["source_id"]]
    return not heads or int(lines[0]) < min(heads)


#: 1.28.0 (review of slice 5h): the fields that speak to ONE fact (the electrolyte: its name, concentration and pH)
_ELECTROLYTE_FACT_PATHS = frozenset({"context.electrochemistry.electrolyte.name",
                                     "context.electrochemistry.electrolyte.concentration_M",
                                     "context.electrochemistry.electrolyte", "context.electrochemistry.pH"})


def _corroboration_fact(path: Any) -> Any:
    return "electrolyte" if path in _ELECTROLYTE_FACT_PATHS else path


def run_corroboration(held: Mapping, rid: str | None) -> list[tuple]:
    """1.28.0 (review of slice 5h): what shows run ``rid`` was electrochemical, as a fill CITES it: the run's own
    corroboration first, then the beamtime-wide one, but never a beamtime-wide item about a fact the run's own section
    already speaks to (a logbook's "In ALL experiments we used 0.1 M KOH" is never cited for a run whose own section
    states 0.5 M H2SO4: that run cites its section). A general line is cited only for the runs no section speaks to."""
    facts = (held.get("runs") or {}).get(rid) or {}
    beamtime = held.get("beamtime") or {}
    paths = held.get("ref_paths") or {}
    is_general = held.get("general") or set()
    classes = held.get("ref_classes") or {}
    mine = (held.get("run_kinds") or {}).get(rid) or set()
    # review I5: a reading of a line before any sample section is general even when it was scoped to these runs
    own = [r for r in facts.get("corroboration") or () if r not in is_general]
    spoken = {_corroboration_fact(paths.get(r)) for r in own if paths.get(r) is not None}

    def contradicted(r) -> bool:  # the run's own name or file values say another electrolyte kind ("acid" vs KOH)
        said = classes.get(r) or set()
        return bool(said) and len(mine) == 1 and said.isdisjoint(mine)

    every = [*(r for r in facts.get("corroboration") or () if r in is_general), *(beamtime.get("corroboration") or ())]
    general = [r for r in every
               if (paths.get(r) is None or _corroboration_fact(paths.get(r)) not in spoken) and not contradicted(r)]
    cited = list(dict.fromkeys([*own, *general]))
    if "electrolyte" in spoken:
        return cited

    def electrolyte(r) -> bool:
        return _corroboration_fact(paths.get(r)) == "electrolyte"

    # 1.28.0 (re-review): a section-less run of a series cites the ONE electrolyte its sibling sections state, over a
    # general line
    if not own:
        siblings = [r for r in _sibling_electrolyte(held) if not contradicted(r)]
        if siblings:
            cited = [*(r for r in cited if not electrolyte(r)), *siblings[:2]]
    if any(electrolyte(r) for r in cited):
        return cited
    # its only electrolyte statements are general lines its own name or values contradict: cite a general line that
    # AGREES with the run, else the contradicted one, which the reason then says plainly (corroboration_note)
    dropped = [r for r in every if electrolyte(r) and contradicted(r)]
    if dropped:
        agree = [r for r in _general_electrolyte(held) if not contradicted(r) and (classes.get(r) or set()) == mine]
        cited.append(agree[0] if agree else dropped[0])
    return list(dict.fromkeys(cited))


def _sibling_electrolyte(held: Mapping) -> list[tuple]:
    """The electrolyte statements the runs' OWN sections make (never a general line), when every one gives ONE value
    (read once per derivation, kept on ``held``); ``[]`` when none, or when they differ."""
    if "_siblings" in held:
        return held["_siblings"]
    paths, values, is_general = held.get("ref_paths") or {}, held.get("ref_values") or {}, held.get("general") or set()
    refs: list[tuple] = []
    for rid in sorted(held.get("runs") or {}):
        refs += [r for r in (held["runs"][rid].get("corroboration") or ())
                 if r not in is_general and _corroboration_fact(paths.get(r)) == "electrolyte"]
    refs = list(dict.fromkeys(refs))
    said = {" ".join(str(values.get(r)).split()).casefold() for r in refs if values.get(r) is not None}
    out = refs if refs and len(said) == 1 else []
    if isinstance(held, dict):
        held["_siblings"] = out
    return out


def _general_electrolyte(held: Mapping) -> list[tuple]:
    """Every general electrolyte line the derivation read (a reading before any sample section, or a beamtime item),
    in order, read once per derivation."""
    if "_general_electrolyte" in held:
        return held["_general_electrolyte"]
    paths, is_general = held.get("ref_paths") or {}, held.get("general") or set()
    refs = [r for rid in sorted(held.get("runs") or {}) for r in held["runs"][rid].get("corroboration") or ()
            if r in is_general]
    refs += list((held.get("beamtime") or {}).get("corroboration") or ())
    out = [r for r in dict.fromkeys(refs) if _corroboration_fact(paths.get(r)) == "electrolyte"]
    if isinstance(held, dict):
        held["_general_electrolyte"] = out
    return out


def corroboration_note(held: Mapping, rid: str | None) -> str | None:
    """1.28.0 (re-review): what a reason says when a run's cited electrolyte is a general line its own name or values
    contradict (nothing better was found): plainly, and marked to check; else ``None``."""
    mine = (held.get("run_kinds") or {}).get(rid) or set()
    classes = held.get("ref_classes") or {}
    if len(mine) != 1:
        return None
    for r in run_corroboration(held, rid):
        said = classes.get(r) or set()
        if said and said.isdisjoint(mine):
            quote = (held.get("ref_said") or {}).get(r) or ""
            return (f"check the electrolyte: it rests on the run's own name or values ({next(iter(mine))}) and a general "
                    f"logbook line that contradicts them (\u201c{quote.strip()[:120]}\u201d)")
    return None


def run_corroboration_any(held: Mapping, rid: str | None) -> list[tuple]:
    """1.28.0: EVERY item that shows run ``rid`` was electrochemical (its own, then the beamtime's), whether or not a
    fill cites it (:func:`run_corroboration`): what a rule's eligibility rests on, unchanged by what it cites."""
    facts = (held.get("runs") or {}).get(rid) or {}
    return list(dict.fromkeys([*(facts.get("corroboration") or ()), *((held.get("beamtime") or {}).get("corroboration")
                                                                      or ())]))


def environment_basis(m: Mapping, ctx: Mapping, *, require_corroboration: bool = True) -> dict | None:
    """Whether ONE missing ``context.environment`` of a run QUALIFIES for :data:`FILL_ENVIRONMENT_RULE_ID` (asked once
    by the environment-convention question, and filled by its answer): ``{"setpoints", "corroboration",
    "env_readings"}``, else ``None``. Neither the run nor the beamtime blocked, the run's own set-point, corroboration,
    no candidate of the environment for the run or the beamtime (a file or sheet value, the dry convention's
    ``ex_situ`` included: it decides), and the sources not disagreeing about it. Its value is the convention's
    (:func:`environment_fill_basis`)."""
    rid = m.get("run_id")
    if m.get("target_field_path") != ENVIRONMENT_PATH or rid is None or is_answer_slot(m):
        return None
    if m.get("extracted_state", STATE_MISSING) != STATE_MISSING or ENVIRONMENT_PATH not in ctx["writable"]:
        return None
    held = ctx.get("held_potential") or {}
    facts = (held.get("runs") or {}).get(rid)
    beamtime = held.get("beamtime") or {}
    if not facts or facts["blocked"] or beamtime.get("blocked") or not facts["setpoints"]:
        return None
    corroboration = run_corroboration(held, rid)  # 1.28.0: the run's own section before a general line
    note = corroboration_note(held, rid)
    if not run_corroboration_any(held, rid) and require_corroboration:
        return None  # 1.27.0: the common-sense series rule asks without it (common_sense.series_context)
    if ctx["readings_of"].get((rid, ENVIRONMENT_PATH)) or ctx["readings_of"].get((None, ENVIRONMENT_PATH)):
        return None
    disputed = ctx["disputed"]
    if (rid, ENVIRONMENT_PATH) in disputed or (None, ENVIRONMENT_PATH) in disputed:
        return None
    env_readings = [*facts["env_readings"], *(beamtime.get("env_readings") or ())]
    if any(strength == "stated" and v is not None for _, v, strength in env_readings):
        return None  # round 3: a STATED reading of this run's environment: asked on its own, never covered by the convention
    return {"setpoints": list(facts["setpoints"]), "corroboration": corroboration, "env_readings": env_readings,
            **({"corroboration_note": note} if note else {})}


def environment_fill_basis(m: Mapping, ctx: Mapping) -> dict | None:
    """:data:`FILL_ENVIRONMENT_RULE_ID` for ONE undecided missing environment: its basis (:func:`environment_basis`)
    with the ``value`` and the ``convention`` decision, when the scientist gave the beamtime's convention as operando or
    in situ and no STATED reading of the run's (or the beamtime's) environment gives another value, else ``None``. An
    INFERRED reading that differs no longer stops it: the scientist settled the convention."""
    conv = ctx.get("env_convention")
    value = (conv or {}).get("value")
    if value not in ENVIRONMENT_CONVENTION_FILLS or value_problem(ENVIRONMENT_PATH, value) is not None:
        return None
    basis = environment_basis(m, ctx)
    if basis is None:
        return None
    if any(strength == "stated" and not (v is not None and _same_fill_value(ENVIRONMENT_PATH, v, value))
           for _, v, strength in basis["env_readings"]):
        return None
    return {**basis, "value": value, "convention": conv}


def environment_convention_targets(bundle: Mapping, ctx: Mapping | None = None, *,
                                   include_filled: bool = False) -> list[dict]:
    """The runs the environment-convention question asks about: ``[{value_id, run_id, setpoints, corroboration,
    env_readings}]`` for each run's missing environment that qualifies (:func:`environment_basis`), no scientist decided,
    no other rule filled, of a measurement run (``run_candidate``) not kept as context; ``include_filled``: also those
    the convention filled already."""
    if ctx is None:
        ctx = fill_context(bundle)
    if not ctx.get("apply"):
        return []
    decision_of = ctx["decision_of"]
    runs = {r.get("run_id"): r for r in bundle.get("runs") or ()}
    context = context_run_ids(bundle)
    out = []
    for m in bundle.get("missing_values") or ():
        if m.get("target_field_path") != ENVIRONMENT_PATH or m.get("run_id") is None:
            continue
        if decision_of.get(("missing_value", str(m.get("value_id")))) is not None:
            continue
        run = runs.get(m["run_id"]) or {}
        if not run.get("run_candidate") or m["run_id"] in context:
            continue
        rule = ((m.get("fill") or {}).get("rule_id")
                if m.get("value_state") in FILL_STATES or is_reviewed_fill(m) else None)  # 1.21.0: reviewed too
        if rule is not None and not (include_filled and rule in (FILL_ENVIRONMENT_RULE_ID, FILL_OPERANDO_RULE_ID)):
            continue
        basis = environment_basis(m, ctx)
        if basis is not None:
            out.append({"value_id": m["value_id"], "run_id": m["run_id"], **basis})
    return out


# the folder: <FACILITY>_<BEAMLINE>_... (the facility word right before the BL token, as the facility hints read it)


def _folder_tokens(label: str) -> list[str]:
    from .template import _DASHES, join_split_beamline

    return [t for t in re.split(r"[_\s/,;()]+", join_split_beamline(_DASHES.sub("-", label))) if t]


def folder_facility(bundle: Mapping) -> dict | None:
    """:data:`FILL_FACILITY_RULE_ID`'s evidence: ``{facility, beamline, folder_label, folder_facility,
    folder_beamline, matches}`` when the imported folder's name writes a facility word right before a BL token and the
    SPEC headers' fingerprint (``experiment.acquisition_system.fingerprint``) names that facility and that beamline in
    every match it has; ``beamline`` is ``None`` (only the facility is identified) when the folder writes no branch the
    fingerprint states. ``None`` when either source is missing or they disagree."""
    from .template import _BEAMLINE_TOKEN, _FACILITY_TOKEN, beamline_form, same_beamline

    label = str((bundle.get("source_root") or {}).get("label") or "")
    fp = ((bundle.get("experiment") or {}).get("acquisition_system") or {}).get("fingerprint") or {}
    matches = [m for m in fp.get("matches") or () if isinstance(m, Mapping) and m.get("facility") and m.get("beamline")]
    if not label or not matches or fp.get("disagrees_with_folder_name"):
        return None
    tokens = _folder_tokens(label)
    at = next((n for n, tok in enumerate(tokens) if _BEAMLINE_TOKEN.fullmatch(tok)), None)
    if not at or not _FACILITY_TOKEN.fullmatch(tokens[at - 1]):
        return None
    facility_word, beamline_word = tokens[at - 1], tokens[at]
    if {str(m["facility"]).casefold() for m in matches} != {facility_word.casefold()}:
        return None
    if not all(_beamline_agrees(m, beamline_word) for m in matches):
        return None
    beamline = None
    if len({beamline_form(m["beamline"]) for m in matches}) == 1 and all(
            same_beamline(m["beamline"], beamline_word) for m in matches):
        beamline = str(matches[0]["beamline"])
    return {"facility": str(matches[0]["facility"]), "beamline": beamline, "folder_label": label,
            "folder_facility": facility_word, "folder_beamline": beamline_word, "matches": matches}


def _same_text(a: Any, b: Any) -> bool:
    return isinstance(a, str) and isinstance(b, str) and " ".join(a.split()).casefold() == " ".join(b.split()).casefold()


def _path_disputed(bundle: Mapping, ctx: Mapping, path: str, agrees, *, reject_disputes: bool = False) -> bool:
    """Whether anything in the bundle names ANOTHER value at ``path`` (any run, or the beamtime): a valued candidate no
    scientist rejected, a scientist's answer (a defer is no statement), or an AI reading, whose value ``agrees``
    refuses. ``reject_disputes``: a scientist's reject of any target at ``path`` disputes it too (the facility: a
    rejected fill says the identity is wrong somewhere, so it is wrong everywhere)."""
    decision_of = ctx["decision_of"]
    for c in bundle.get("candidates") or ():
        if c.get("target_field_path") != path:
            continue
        d = candidate_decision(bundle, c, decision_of, ctx["conflict_ids_of"])
        if d is not None and d.get("decision") == "reject":
            if reject_disputes:
                return True
            continue
        v = final_value(c.get("value"), d, c.get("readings"))
        if v is not None and not agrees(v):
            return True
    for m in bundle.get("missing_values") or ():
        if m.get("target_field_path") != path:
            continue
        d = decision_of.get(("missing_value", str(m.get("value_id"))))
        if d is None or d.get("decision") in NEUTRAL_DECISIONS:
            continue
        if d.get("decision") == "reject":
            if reject_disputes:
                return True
            continue
        v = final_value(None, d)
        if v is not None and not agrees(v):
            return True
    return any(v is not None and not agrees(v) for (_, p), pool in ctx["ai_field"].items() if p == path for _, v in pool)


def facility_identified(bundle: Mapping, ctx: Mapping) -> dict | None:
    """The facility (and beamline) :func:`folder_facility` identifies, unless anything disputes it: another facility
    name or beamline in a candidate, an answer or a reading (:func:`_path_disputed`), a scientist's REJECT of any
    facility name, beamline or producing-organization target (review I2: a rejected fill disputes the facility for the
    whole beamtime), or the sources disagreeing about either field. Read once per derivation (``ctx["facility"]``)."""
    from .template import same_beamline, without_branch

    found = folder_facility(bundle)
    if found is None:
        return None
    if _path_disputed(bundle, ctx, FACILITY_NAME_FILL_PATH, lambda v: _same_text(v, found["facility"]),
                      reject_disputes=True):
        return None

    def beamline_agrees(v):
        return any(same_beamline(m["beamline"], v) or (not m.get("branch_stated")
                                                         and same_beamline(m["beamline"], without_branch(v)))
                   for m in found["matches"])

    if _path_disputed(bundle, ctx, BEAMLINE_FILL_PATH, beamline_agrees, reject_disputes=True):
        return None
    if _path_disputed(bundle, ctx, ORGANIZATION_FILL_PATH, lambda v: True, reject_disputes=True):
        return None  # a rejected organization fill (another organization stops only the organization rule)
    if any(p in FACILITY_DISPUTE_PATHS[:2] for _, p in ctx["disputed"]):
        return None
    return found


def _fingerprint_witness_index(bundle: Mapping, found: Mapping | None, n: int = 3) -> dict[str, list[dict]]:
    """``{run_id: [up to n witnesses]}``: each run's own header statements the fingerprint matched (a detector column or
    the SPEC account), read ONCE per derivation (review I4: never one scan of every candidate per filled value)."""
    if not found:
        return {}
    channels = {ch for m in found["matches"] for ch in m.get("channels_seen") or ()}
    accounts = {a.casefold() for m in found["matches"] for a in m.get("accounts_seen") or ()}
    out: dict[str, list[dict]] = {}
    for c in bundle.get("candidates") or ():
        rid = c.get("run_id")
        if rid is None or c.get("statement_key") not in ("detector_column", "spec_user_string"):
            continue
        have = out.setdefault(rid, [])
        if len(have) >= n:
            continue
        for e in c.get("evidence") or ():
            lit = e.get("literal_value")
            if e.get("method") == "ai_interpretation" or not isinstance(lit, str):
                continue
            account = spec_account(lit)
            if lit in channels or (account is not None and account.casefold() in accounts):
                have.append(_source_witness(e.get("relative_path"), e.get("locator"), lit,
                                            ACQUISITION_FINGERPRINT_RULE_ID))
                break
    return {rid: ws for rid, ws in out.items() if ws}


# the PI: <FACILITY>_<BEAMLINE>_<YYYY-MM>_<Surname>_<project>

_PI_FOLDER = re.compile(r"^(?P<facility>[A-Z][A-Za-z]{1,9}(?:-[A-Z0-9]{1,4})?)_(?P<beamline>BL[-.]?\d+(?:[-.]\d+)?[a-z]?)_"
                        r"(?P<month>\d{4}-(?:0[1-9]|1[0-2]))_(?P<pi>[^_\s]+)_(?P<project>\S.*)$", re.IGNORECASE)
#: a surname as a folder writes one: letters (any script), an inner hyphen or apostrophe, a capital first
_SURNAME = re.compile(r"^[^\W\d_]+(?:['’\-][^\W\d_]+)*$")
#: words that sit where a PI would and are not one: technique, project and housekeeping words, months, and a group's
#: own words (``Mehta-Lab`` names a lab, not a surname)
NOT_A_SURNAME = frozenset({
    "beamtime", "beamtimes", "data", "test", "tests", "testing", "project", "projects", "sample", "samples", "run",
    "runs", "scan", "scans", "merge", "merged", "raw", "processed", "synthetic", "operando", "insitu", "exsitu",
    "echem", "electrochem", "electrochemistry", "catalysis", "catalyst", "catalysts", "battery", "batteries", "spectra",
    "spectrum", "commissioning", "calibration", "calib", "standard", "standards", "reference", "references", "ref",
    "user", "users", "staff", "general", "proposal", "group", "groups", "lab", "labs", "laboratory", "team", "teams",
    "center", "centre", "misc", "backup", "archive", "final", "old", "new", "copy", "trial", "practice", "setup",
    "alignment", "align", "foil", "foils", "pellet", "pellets",
    "january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november",
    "december", "jan", "feb", "mar", "apr", "jun", "jul", "aug", "sep", "sept", "oct", "nov", "dec", "part", "day",
    "night", "shift", "week", "remote", "mailin", "mail", "other", "unknown", "none", "tbd", "pi"})
#: the element symbols, for :func:`reads_as_chemistry` (``Pt``, ``IrOx``, ``TiON``, ``Cu-Zn`` are no surnames)
ELEMENT_SYMBOLS = frozenset("""H He Li Be B C N O F Ne Na Mg Al Si P S Cl Ar K Ca Sc Ti V Cr Mn Fe Co Ni Cu Zn Ga Ge As
Se Br Kr Rb Sr Y Zr Nb Mo Tc Ru Rh Pd Ag Cd In Sn Sb Te I Xe Cs Ba La Ce Pr Nd Pm Sm Eu Gd Tb Dy Ho Er Tm Yb Lu Hf Ta
W Re Os Ir Pt Au Hg Tl Pb Bi Po At Rn Fr Ra Ac Th Pa U Np Pu Am Cm Bk Cf Es Fm Md No Lr""".split())
def _formula_symbols(part: str) -> list[str] | None:
    """The element symbols ``part`` is made of, each optionally followed by digits or x / y / z (``IrOx`` -> Ir, O;
    ``NiFe2O4`` -> Ni, Fe, O), else ``None``: every symbol starts with a capital, so ``Brown`` is not one."""
    pos, out = 0, []
    while pos < len(part):
        if not part[pos].isupper():
            return None
        two = part[pos:pos + 2]
        sym = two if len(two) == 2 and two[1].islower() and two in ELEMENT_SYMBOLS else part[pos]
        if sym not in ELEMENT_SYMBOLS:
            return None
        pos += len(sym)
        pos += len(re.match(r"[0-9.]*[xyzδ]?[0-9.]*", part[pos:]).group(0))
        out.append(sym)
    return out or None


def reads_as_chemistry(token: str) -> bool:
    """Review C1: whether ``token`` reads as an element symbol or a formula — each hyphen part a run of element
    symbols, each optionally followed by digits or x / y / z (``Pt``, ``Co``, ``IrOx``, ``TiON``, ``Cu-Zn``)."""
    parts = [p for p in re.split(r"['’\-]", token) if p]
    return bool(parts) and all(_formula_symbols(p) for p in parts)


def surname_like(token: Any) -> bool:
    """A folder token that looks like a surname: letters with an inner hyphen or apostrophe at most, a capital first
    and a lower-case letter somewhere (an acronym such as ``SSRL`` or ``XAS`` is not one), not an element symbol or a
    formula (:func:`reads_as_chemistry`), and no part of it a technique, project, housekeeping or group word
    (:data:`NOT_A_SURNAME`, ``suggestions.names_a_technique``)."""
    from .suggestions import names_a_technique

    if not isinstance(token, str) or len(token) < 2 or not _SURNAME.match(token) or not token[0].isupper():
        return False
    if not any(ch.islower() for ch in token) or reads_as_chemistry(token):
        return False
    parts = [p.casefold() for p in re.split(r"['’\-]", token) if p]
    if token.casefold() in NOT_A_SURNAME or any(p in NOT_A_SURNAME for p in parts):
        return False
    return not names_a_technique(token)


def _another_pi(token: str, surname: str) -> bool:
    """A token right after the beamtime's month in a readme header or a data path that may name ANOTHER PI: letters
    (an inner hyphen or apostrophe at most), whatever their case (``# 2031-01_OTHERPERSON`` names one too), not the
    folder's surname, and not a technique, project or housekeeping word."""
    from .suggestions import names_a_technique

    if token.casefold() == surname.casefold() or len(token) < 2 or not _SURNAME.match(token):
        return False
    return token.casefold() not in NOT_A_SURNAME and not names_a_technique(token)


def folder_pi(bundle: Mapping) -> dict | None:
    """``{surname, folder_label, month}`` when the imported folder's name is
    ``<FACILITY>_<BEAMLINE>_<YYYY-MM>_<Surname>_<project>`` and its fourth token looks like a surname
    (:func:`surname_like`), else ``None``."""
    from .template import _DASHES, join_split_beamline

    label = str((bundle.get("source_root") or {}).get("label") or "")
    m = _PI_FOLDER.match(join_split_beamline(_DASHES.sub("-", label.strip())))
    if not m or not surname_like(m.group("pi")):
        return None
    return {"surname": m.group("pi"), "folder_label": label, "month": m.group("month"),
            "project": m.group("project").strip()}


#: a readme header (``# 2031-01_Surname``) or a SPEC data path (``/data/fifteen/2031-01_Surname/...``): the token
#: right after the beamtime's month, which is where the folder writes its PI
_MONTH_THEN_TOKEN = re.compile(r"(?:^|[/\\#\s])(\d{4}-\d{2})[_\s]+([^_\s/\\]+)")
#: round 4: a readme line that is the month token ALONE, with or without a leading ``#`` (``2031-01_Quillfeather ``)
_README_MONTH_LINE = re.compile(r"^\s*#?\s*\d{4}-\d{2}_[^_\s/\\]+\s*$")
#: round 5: the month token and the folder's own project: ``# 2031-01_Quillfeather_ZzTestCat``
_README_MONTH_PROJECT_LINE = re.compile(r"^\s*#?\s*\d{4}-\d{2}_[^_\s/\\]+_(?P<project>[^\s/\\]+)\s*$")
#: a LABELLED position that names people: ``PI:``, ``Principal investigator:``, ``Users:``, ``User:``, ``Group:``,
#: ``Proposal:`` (a line of the readme, possibly behind ``#``), or "group of <name>" in any text
_LABELS = r"pi|principal investigator|users?|group|proposal"
#: a label's separator: ``:`` or ``=``, or a dash with spaces round it (``# PI - Bob Smith``, ``PI – Bob Smith``)
_LABEL_SEP = r"(?:\s*[:=]\s*|\s+[-\u2013\u2014]\s+|(?-i:[-\u2013\u2014](?=[A-Z])))"  # round 5: ``PI-Bob Smith``
_PEOPLE_LABEL = re.compile(rf"(?i)(?:^|[#;,.(]\s*|\s)(?P<label>{_LABELS}){_LABEL_SEP}"
                           rf"(?P<who>[^\n]*?)(?=[;,]\s*(?:{_LABELS}){_LABEL_SEP}|$)", re.MULTILINE)
_GROUP_OF = re.compile(r"(?i)\bgroup of\s+(?P<who>[^\n.;,()]+)")
#: round 5: a trailing comma segment of a labelled line that names an institution, not a person
_INSTITUTION = re.compile(r"(?i)\b(?:university|universit[äé]t|institute|institut|lab|laboratory|laboratories|center|"
                          r"centre|inc|college|national|school|department|dept)\b")
#: the labels whose people NAME the PI: they take precedence (round 3, C-1); a users or group line only backs one up
PI_LABELS = frozenset({"pi", "principal investigator"})
#: a person's name as a labelled position writes it: capitalised words or initials, one to four
_PERSON = re.compile(r"^(?:[A-ZÀ-ÖØ-Þ][\w'’\-]*\.?\s+){0,3}[A-ZÀ-ÖØ-Þ][\w'’\-]*$")
#: words a byline never begins with: titles and roles
_NOT_A_GIVEN_NAME = frozenset({"dr", "prof", "professor", "mr", "mrs", "ms", "miss", "sir", "the", "pi", "operator",
                               "operators", "sample", "group", "lab", "beamline", "user", "users", "by", "and", "of",
                               "for", "with", "from", "to", "in", "at", "on", "contact", "scientist", "student"})


def _people_in(segment: str, *, any_case: bool = False) -> list[str]:
    """The people a labelled segment names (``Bob Smith, Cy Jones``; ``Ada Quillfeather (synthetic)``): split at
    ``,`` ``;`` ``&`` ``/`` and ``and``, a parenthesis and what follows it dropped, a title left off; each a capitalised
    name of one to four words. ``any_case`` (a PI line): ``bob smith`` names a person too."""
    out = []
    for part in re.split(r"[,;&/]|\band\b", segment):
        part = part.split("(", 1)[0].strip().rstrip(".:")
        words = part.split()
        while words and words[0].rstrip(".").casefold() in _NOT_A_GIVEN_NAME:
            words = words[1:]
        run = []
        for w in words:  # the name is the leading run of capitalised words ("Bo Quillfeather prepared it")
            if not (w[:1].isupper() or (any_case and w[:1].isalpha())):
                break
            run.append(w)
        words = run[:4]
        name = " ".join(words)
        shaped = _PERSON.match(name) if not any_case else re.fullmatch(r"(?:[^\W\d_][\w'’\-]*\.?\s+){0,3}[^\W\d_][\w'’\-]*", name)
        if name and shaped and not any(w.rstrip(".").casefold() in _NOT_A_GIVEN_NAME for w in words):
            out.append(name)
    return out


def _labelled_people(texts: Sequence[Mapping]) -> list[tuple[str, Mapping, str]]:
    """``[(person, the text it is in, label)]`` for every person a LABELLED position of ``texts`` names (review I5: a
    full name is read only from ``PI:``, ``Users:``, ``Group:``, "group of …", never from any capitalised words);
    ``label`` is ``pi`` for a PI or principal-investigator line (any case: ``# PI: bob smith`` names one), else
    ``users`` / ``group``."""
    out = []
    for t in texts:
        lit = str(t.get("literal") or "")
        for m in _PEOPLE_LABEL.finditer(lit):
            label = m.group("label").casefold()
            kind = "pi" if label in PI_LABELS else ("group" if label == "group" else "users")
            segments = m.group("who").split(",")
            while len(segments) > 1 and _INSTITUTION.search(segments[-1]):
                segments.pop()  # round 5: "PI: Ada Quillfeather, University of …" names one person, and a place
            people = _people_in(",".join(segments), any_case=kind == "pi")
            if kind == "pi" and len(people) > 1:
                kind = "pi_several"  # round 4: several people on one PI line: the field holds one group, so it is asked
            out += [(p, t, kind) for p in people]
        for m in _GROUP_OF.finditer(lit):
            out += [(p, t, "group") for p in _people_in(m.group("who"))]
    return out


def _ends_in(name: str, surname: str) -> bool:
    words = name.split()
    return bool(words) and words[-1].casefold() == surname.casefold()


def _beamtime_name_texts(bundle: Mapping) -> list[dict]:
    """Every literal the import holds that may name the beamtime and its PI, with where it is: the readme's header lines
    (``experiment.beamtime_header_lines``) and each SPEC ``#F`` declaration (a data path)."""
    out = [dict(h, kind="readme_header") for h in (bundle.get("experiment") or {}).get("beamtime_header_lines") or ()
           if isinstance(h, Mapping) and isinstance(h.get("literal"), str)]
    src = {s.get("source_id"): s for s in bundle.get("sources") or ()}
    seen: set = set()
    for e in bundle.get("extended_context") or ():
        if e.get("concept") == "spec_file_declaration" and isinstance(e.get("raw_literal"), str):
            k = (e.get("source_id"), e.get("locator"), e["raw_literal"])
            if k not in seen:
                seen.add(k)
                out.append({"kind": "data_path", "source_id": e.get("source_id"), "locator": e.get("locator"),
                            "relative_path": e.get("relative_path") or (src.get(e.get("source_id")) or {}).get(
                                "relative_path"), "literal": e["raw_literal"]})
    return out


def _people_texts(bundle: Mapping, ctx: Mapping) -> list[dict]:
    """Every text a labelled position may be read from, with where it is: the readme's header lines and every checked
    stated reading's quote. Never a SPEC header statement: ``#C spec  User = <account>`` names an account, not a
    person."""
    out = [dict(h, kind="readme_header") for h in (bundle.get("experiment") or {}).get("beamtime_header_lines") or ()
           if isinstance(h, Mapping) and isinstance(h.get("literal"), str)]
    for i in bundle.get("ai_interpretations") or ():
        if _checked_reading(i, ctx) and isinstance(i.get("quote"), str):
            out.append({"kind": "reading", "interpretation_id": i.get("interpretation_id"), "literal": i["quote"]})
    return out


def _contributor_texts(bundle: Mapping) -> list[dict]:
    src = {s.get("source_id"): s for s in bundle.get("sources") or ()}
    out = []
    for p in bundle.get("contributors") or ():
        ev = next(iter(p.get("evidence") or ()), {}) if isinstance(p, Mapping) else {}
        if isinstance(p, Mapping) and isinstance(p.get("name"), str):
            out.append({"kind": "contributor", "source_id": ev.get("source_id"), "locator": ev.get("locator"),
                        "relative_path": (src.get(ev.get("source_id")) or {}).get("relative_path"),
                        "literal": p["name"], "name": p["name"].split("(", 1)[0].strip()})
    return out


def group_from_folder(bundle: Mapping, ctx: Mapping) -> dict | None:
    """:data:`FILL_GROUP_RULE_ID`'s evidence: ``{value, surname, folder_label, full_name, name_witnesses,
    agreeing}``, else ``None``. Only in a bundle whose import kept the readme's header lines, and only beside a SECOND
    source that agrees with the folder's surname (review C1): the readme's month header (``# 2031-01_Surname``), a SPEC
    ``#F`` data path with ``<YYYY-MM>_<Surname>``, a contributor whose name ends in it, or a full name ending in it at a
    labelled position (``PI:``, ``Users:``, ``Group:``, "group of …"; review I5: never any capitalised words). The value
    is "<full name> group" when exactly one such full name is found, else "<Surname> group". Never when the readme's
    header or a data path names another surname-like token right after the beamtime's month (two candidate PIs), when a
    labelled position names people and none ends in the folder's surname (review C2) — a PI or principal-investigator
    line takes precedence (round 3, C-1: any case; when one names people, one must end in the folder's surname, and a
    users or group line only backs it up, never overrides it) — or when a candidate, an answer or a reading names
    another group."""
    if "beamtime_header_lines" not in (bundle.get("experiment") or {}):
        return None  # imported before 1.20.0: the readme's header was not kept, so it cannot be checked
    pi = folder_pi(bundle)
    if pi is None:
        return None
    surname = pi["surname"]
    agreeing = []
    for t in _beamtime_name_texts(bundle):
        for _month, token in _MONTH_THEN_TOKEN.findall(t["literal"]):
            if token.casefold() == surname.casefold():
                # a readme line agrees only as the month token ALONE (``# 2031-01_Surname`` or ``2031-01_Surname``,
                # round 4); a data path agrees wherever it writes it
                if t.get("kind") != "readme_header" or _README_MONTH_LINE.match(t["literal"]) or (
                        (mp := _README_MONTH_PROJECT_LINE.match(t["literal"]))
                        and mp.group("project").casefold() == pi["project"].casefold()):
                    agreeing.append(t)  # round 5: also ``2031-01_Surname_<the folder's project>``
            elif _another_pi(token, surname):
                return None  # another PI in the same place: two candidate PIs, asked
    labelled = _labelled_people(_people_texts(bundle, ctx))
    if any(kind == "pi_several" for _, _, kind in labelled):
        return None  # round 4: a PI line names several people (the field holds one group): asked
    pi_people = [(p, t) for p, t, kind in labelled if kind == "pi"]
    backing = [(p, t) for p, t, kind in labelled if kind != "pi"]
    if pi_people and not any(_ends_in(p, surname) for p, _ in pi_people):
        return None  # round 3, C-1: a PI line names people, none of them the folder's PI: asked (a users line never overrides it)
    if not pi_people and backing and not any(_ends_in(p, surname) for p, _ in backing):
        return None  # a users / group line names people, none of them the folder's PI: asked

    def full_names(pairs):
        found: dict[str, list[dict]] = {}
        for p, t in pairs:
            words = p.split()
            if (_ends_in(p, surname) and len(words) > 1 and _PERSON.match(p)
                    and any(len(w.rstrip(".")) > 1 for w in words[:-1])):
                found.setdefault(p, []).append(t)
        return found

    contributors = [t for t in _contributor_texts(bundle) if _ends_in(t["name"], surname)]
    names = full_names(pi_people)
    if not names:  # a users or group line, or a contributor, may name the PI in full only when no PI line does
        names = full_names(backing)
        for t in contributors:
            if _PERSON.match(t["name"]) and len(t["name"].split()) > 1:
                names.setdefault(t["name"], []).append(t)
    if not (agreeing or contributors or names or any(_ends_in(p, surname) for p, _ in pi_people)):
        return None  # the folder's token alone: asked (the folder name stays a hint on the question)
    full = next(iter(names)) if len(names) == 1 else None
    value = f"{full or surname} group"
    if value_problem(GROUP_FILL_PATH, value) is not None:
        return None
    if _path_disputed(bundle, ctx, GROUP_FILL_PATH, lambda v: _same_text(v, value)):
        return None
    if any(p == GROUP_FILL_PATH for _, p in ctx["disputed"]):
        return None
    return {"value": value, "surname": surname, "folder_label": pi["folder_label"], "full_name": full,
            "name_witnesses": names.get(full, []) if full else [], "agreeing": agreeing + contributors[:2]}


def _beamtime_target_dissents(obj: Mapping, path: str, value: Any, ctx: Mapping) -> bool:
    """For a folder rule's missing value: a candidate of the field for its run (or the beamtime) carries it (never two
    fills), or one is open or differs, or an AI reading of it or of another target of the field disagrees, or the
    sources disagree about the field."""
    rid = obj.get("run_id")
    pools = [(rid, path)] + ([(None, path)] if rid is not None else [])
    if any(ctx["readings_of"].get(p) for p in pools):
        return True
    key = ("missing_value", str(obj.get("value_id")))
    if _ai_disagrees(ctx, key, path, value):
        return True
    if any(t != key and not _same_fill_value(path, v, value) for p in pools for t, v in ctx["ai_field"].get(p, ())):
        return True
    disputed = ctx["disputed"]
    return (rid, path) in disputed or (None, path) in disputed


def folder_fill_for(bundle: Mapping, obj: Mapping, ctx: Mapping) -> tuple[str, Any] | None:
    """``(rule id, value)`` of the slice 3 rule (:data:`FOLDER_FILL_RULES`) that supports ONE undecided missing value,
    else ``None``."""
    path = obj.get("target_field_path")
    if not path or path not in ctx["writable"] or obj.get("extracted_state", STATE_MISSING) != STATE_MISSING:
        return None
    if is_answer_slot(obj):
        return None
    if path == ENVIRONMENT_PATH:
        basis = environment_fill_basis(obj, ctx)
        if basis:
            return FILL_ENVIRONMENT_RULE_ID, basis["value"]
        from .common_sense import operando_fill_basis  # 1.27.0 (DEC-106): before any convention, operando

        basis = operando_fill_basis(obj, ctx)
        return (FILL_OPERANDO_RULE_ID, basis["value"]) if basis else None
    if path in (FACILITY_NAME_FILL_PATH, BEAMLINE_FILL_PATH, ORGANIZATION_FILL_PATH):
        found = ctx.get("facility")
        if not found:
            return None
        witnessed = ctx.get("fingerprint_by_run") or {}
        rid = obj.get("run_id")
        if not (witnessed.get(rid) if rid is not None else witnessed):
            return None  # review I3: the run's own files carry no statement the fingerprint matched
        value = found["beamline"] if path == BEAMLINE_FILL_PATH else found["facility"]
        rule = FILL_ORGANIZATION_RULE_ID if path == ORGANIZATION_FILL_PATH else FILL_FACILITY_RULE_ID
        if value is None or value_problem(path, value) is not None or _beamtime_target_dissents(obj, path, value, ctx):
            return None
        if path == ORGANIZATION_FILL_PATH and _path_disputed(bundle, ctx, path, lambda v: _same_text(v, value)):
            return None
        return rule, value
    if path == GROUP_FILL_PATH:
        found = ctx.get("group")
        if not found or _beamtime_target_dissents(obj, path, found["value"], ctx):
            return None
        if knowledge_group_dissents(bundle, ctx):
            return None  # 1.28.0 (DEC-107): knowledge naming another person than the folder's PI: asked
        return FILL_GROUP_RULE_ID, found["value"]
    return None


def _source_witness(rel: Any, locator: Any, quote: Any, method_id: Any, relation: str = "supports") -> dict:
    return {"source_type": "document", "source_file": str(rel or "(unlocated)"), "locator": locator,
            "quote": str(quote), "method": "deterministic_parser", "method_id": method_id, "relation": relation}


def _candidate_witnesses(c: Mapping, n: int = 3) -> list[dict]:
    """Up to ``n`` of a candidate's supporting FILE witnesses, as draft evidence (the file, locator, literal, reader)."""
    return [_source_witness(e.get("relative_path"), e.get("locator"), e.get("literal_value"), e.get("method_id"))
            for e in c.get("evidence") or () if e.get("method") != "ai_interpretation"
            and e.get("relation") == "supports" and e.get("literal_value") is not None][:n]


def _reading_witness(i: Mapping) -> dict:
    qc = i.get("quote_check") or {}
    f = next(iter(qc.get("files") or ()), {})
    return {"source_type": "document", "source_file": f.get("path") or i.get("source_path") or "(unlocated)",
            "locator": i.get("excerpt_locator"), "quote": i.get("quote"), "method": "ai_interpretation",
            "method_id": (i.get("model") or {}).get("model_id"), "relation": "supports",
            "interpretation_id": i.get("interpretation_id"), "strength": i.get("strength"),
            "reading_pass_id": qc.get("reading_pass_id"),
            "quote_check": {"result": qc.get("result"), "checker": qc.get("checker"),
                            "content_sha256": f.get("content_sha256"), "at": f.get("at")}}


def _decision_witness(d: Mapping, question: str) -> dict:
    return {"source_type": "user_confirmation", "question": question,
            "answer": d.get("value") if isinstance(d.get("value"), str) else json.dumps(d.get("value")),
            "timestamp": d.get("decided_utc"), "decision_id": d.get("decision_id"),
            "decided_by": (d.get("decided_by") or {}).get("name"),
            "identity": (d.get("decided_by") or {}).get("identity", "local_unverified")}


def _folder_witness(label: str) -> dict:
    return {"source_type": "file_listing", "source_file": label, "locator": "the imported folder's name",
            "quote": label, "method": "deterministic_parser", "method_id": "folder_name", "relation": "supports"}


def _witness_index(bundle: Mapping, ctx: Mapping) -> dict:
    """The id indexes :func:`folder_fill_witnesses` reads, built ONCE per fill context and kept on it (review I4: a
    whole-bundle scan per filled value made 3,600 runs take minutes)."""
    idx = ctx.get("_witness_index")
    if idx is None:
        idx = ctx["_witness_index"] = {
            "cands": {str(c.get("candidate_id")): c for c in bundle.get("candidates") or ()},
            "readings": {str(i.get("interpretation_id")): i for i in bundle.get("ai_interpretations") or ()},
            "decisions": {str(d.get("decision_id")): d for d in bundle.get("scientist_decisions") or ()},
        }
    return idx


#: the environment-convention question as a draft's confirmation names it
ENVIRONMENT_CONVENTION_ASK = ("The measurements taken in electrolyte while the cell was held at a potential: is their "
                              "measurement environment operando or in situ?")


def folder_fill_witnesses(bundle: Mapping, obj: Mapping, ctx: Mapping, run_ids: Iterable[str]) -> tuple[list[dict], str]:
    """``(witnesses, note)`` of a value a slice 3 rule filled (:data:`FOLDER_FILL_RULES`), as the composer cites it:
    the set-point's file witnesses, the corroboration and the scientist's convention answer (the environment); the
    folder's name and the run's own SPEC header lines the fingerprint matched (the facility, beamline and
    organization); the folder's name, the readme, data path or contributor that agrees and where the full name was
    read (the group)."""
    rule = (obj.get("fill") or {}).get("rule_id")
    idx = _witness_index(bundle, ctx)
    cands, readings, decisions = idx["cands"], idx["readings"], idx["decisions"]
    out: list[dict] = []
    if rule == FILL_ENVIRONMENT_RULE_ID:
        basis = environment_fill_basis(obj, ctx) or {"setpoints": [], "corroboration": [], "convention": None}
        for cid in basis["setpoints"]:
            out += _candidate_witnesses(cands.get(cid) or {})
        for kind, ref in basis["corroboration"][:5]:
            if kind == "candidate" and ref in cands:
                out += _candidate_witnesses(cands[ref], 1)
            elif kind == "reading" and ref in readings:
                out.append(_reading_witness(readings[ref]))
            elif kind == "decision" and ref in decisions:
                d = decisions[ref]
                out.append(_decision_witness(d, f"What is {(d.get('target') or {}).get('id')}?"))
        if basis.get("convention"):
            out.append(_decision_witness(basis["convention"], ENVIRONMENT_CONVENTION_ASK))
        conv = basis.get("convention") or {}
        given_for = conv.get(ENVIRONMENT_CONVENTION_COVERS_KEY)
        note = (f"the run's own files give the potential set-point (candidate {', '.join(basis['setpoints'])}) and "
                f"{len(basis['corroboration'])} reading(s) or answer(s) show it was electrochemical "
                f"({', '.join(r for _, r in basis['corroboration'][:5])}); the scientist gave the beamtime's convention "
                f"for such measurements as {basis.get('value')} ({conv.get('decision_id')}"
                + (f", given for {len(given_for)} measurement(s)" if isinstance(given_for, list) else "")
                + ("; this one qualified only after that answer" if isinstance(given_for, list)
                   and obj.get("value_id") not in given_for else "")
                + "); the potential scale plays no part")
        return out, _with_note(note, basis)
    if rule in (FILL_FACILITY_RULE_ID, FILL_ORGANIZATION_RULE_ID):
        found = ctx.get("facility") or {}
        by_run = ctx.get("fingerprint_by_run") or {}
        if found:
            out.append(_folder_witness(found["folder_label"]))
            rids = [obj["run_id"]] if obj.get("run_id") else sorted(r for r in run_ids if r in by_run)
            for rid in rids[:3]:
                out += by_run.get(rid, [])[:1 if len(rids) > 1 else 3]
        note = (f"the folder's name writes {found.get('folder_facility')} {found.get('folder_beamline')} and the SPEC "
                f"headers' fingerprint names {found.get('facility')} {found.get('beamline') or ''}".rstrip()
                + ("; the producing organization is the facility named in the beamtime folder (the beamline "
                   "scientist's answer, 2026-11-25)" if rule == FILL_ORGANIZATION_RULE_ID else ""))
        return out, note
    if rule == FILL_GROUP_RULE_ID:
        found = ctx.get("group") or {}
        if found:
            out.append(_folder_witness(found["folder_label"]))
            for t in found["agreeing"][:3]:
                out.append(_source_witness(t.get("relative_path"), t.get("locator"), t["literal"], t.get("kind")))
            for t in found["name_witnesses"][:3]:
                if t.get("kind") == "reading" and str(t.get("interpretation_id")) in readings:
                    out.append(_reading_witness(readings[str(t["interpretation_id"])]))
                else:
                    out.append(_source_witness(t.get("relative_path"), t.get("locator"), t["literal"], t.get("kind")))
        note = (f"the folder's name writes the PI {found.get('surname')!r} in its <FACILITY>_<BEAMLINE>_<YYYY-MM>_"
                "<Surname>_<project> place, and another source agrees" + (
                    f"; the full name {found.get('full_name')!r} is read from a labelled position in the files"
                    if found.get("full_name") else "; no single full name is in the files"))
        return out, note
    return [], ""


# --- the set-point from the file name and the control mode (1.22.0, fix round of DEC-100) -------------------------

#: the file-name reader's id and the rules by which it reads a potential token (``bl15/filenames.py``)
FILENAME_READER_ID = "bl15_filename_tokens_v1"
FILENAME_POTENTIAL_RULES = frozenset({"bl15.filenames.millivolt_to_volt.v1", "bl15.filenames.p_decimal_volt.v1",
                                      "bl15.filenames.bare_volt.v1", "bl15.filenames.signed_potential.v1"})
#: ONE potential token as a file name writes it, read independently of the reader: a lower-case ``m`` or ``-`` is a
#: minus sign (``m800mV`` is -0.8 V); a capital ``M`` is no sign, so ``M800mV`` matches nothing and fills nothing
_NAME_POTENTIAL = re.compile(r"^(?P<sign>m|-)?(?:(?P<mv>\d+)m[vV]|(?P<ip>\d+)p(?P<fp>\d+)[vV]|(?P<v>\d+)[vV])$")
_SETPOINT_RULE_SAME = 1e-9


def name_token_potential(literal: Any) -> float | None:
    """The potential, in volts, ONE file-name token states (:data:`_NAME_POTENTIAL`), else ``None`` (a cycling-history
    token such as ``after1200mVCycling``, a range, a capital ``M``, anything else)."""
    m = _NAME_POTENTIAL.match(str(literal or ""))
    if m is None:
        return None
    if m.group("mv") is not None:
        value = int(m.group("mv")) / 1000
    elif m.group("ip") is not None:
        value = float(f"{m.group('ip')}.{m.group('fp')}")
    else:
        value = float(m.group("v"))
    return -value if m.group("sign") and value else value


def setpoint_from_name_applies(bundle: Mapping, c: Mapping, ctx: Mapping) -> bool:
    """:data:`FILL_SETPOINT_NAME_RULE` for ONE undecided candidate: a run's set-point every witness of which is the
    file-name reader reading ONE token of the run's own name by a potential rule, the token stating exactly the value
    read (the sign included: a reader that dropped an ``m`` is never trusted), then the shared exclusions
    (:func:`_fill_exclusions_pass`: a conflict, a contradicting witness, another reading or an AI reading that differs,
    a decision)."""
    if c.get("target_field_path") != POTENTIAL_SETPOINT_PATH or c.get("run_id") is None or not _candidate_fillable(c, ctx):
        return False
    if c.get("extracted_state") not in (STATE_CANDIDATE_EXTRACTED, STATE_NEEDS_REVIEW):
        return False
    value = c.get("value")
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    witnesses = [e for e in c.get("evidence") or () if e.get("method") != "ai_interpretation"]
    if not witnesses:
        return False
    for e in witnesses:
        rules = {n.get("rule_id") for n in e.get("normalization") or () if isinstance(n, Mapping)}
        if e.get("method_id") != FILENAME_READER_ID or not rules or not rules <= FILENAME_POTENTIAL_RULES:
            return False
    literals = {str(e.get("literal_value")) for e in witnesses}
    if len(literals) != 1:
        return False  # several tokens: never one set-point
    said = name_token_potential(next(iter(literals)))
    if said is None or abs(said - float(value)) > _SETPOINT_RULE_SAME:
        return False  # the token does not state the value read (a sign dropped, a cycling token): no fill
    return _fill_exclusions_pass(bundle, c, ctx)


def _mode_target_open(c_or_m: Mapping, key: tuple[str, str], rid: str, value: str, ctx: Mapping) -> bool:
    """No reading, AI reading or disagreement of the sources states another control mode for the run (or the
    beamtime)."""
    if _ai_disagrees(ctx, key, CONTROL_MODE_PATH, value):
        return False
    pools = [(rid, CONTROL_MODE_PATH), (None, CONTROL_MODE_PATH)]
    if any(t != key and not _same_fill_value(CONTROL_MODE_PATH, v, value) for p in pools for t, v in ctx["ai_field"].get(p, ())):
        return False
    disputed = ctx["disputed"]
    if (rid, CONTROL_MODE_PATH) in disputed or (None, CONTROL_MODE_PATH) in disputed:
        return False
    if allowed_values(CONTROL_MODE_PATH) is not None and value not in allowed_values(CONTROL_MODE_PATH):
        return False
    return value_problem(CONTROL_MODE_PATH, value) is None


def _run_setpoints(bundle: Mapping, rid: str, path: str, ctx: Mapping, *, answers: bool = True) -> list[tuple[str, Any]]:
    """``[(target id, value)]`` of the values the record can carry at ``path`` for run ``rid``: a CANDIDATE as derived
    NOW (``apply_derivations`` derives every candidate before any missing value, so this reads the same in every
    derivation), filled, guessed or confirmed, eligible, with a value; a MISSING value from its own decision (a confirming
    one with a value its field takes) or, undecided, from the reading rules that would fill it — never from its stored
    state, which the derivation of missing values is still rewriting (an order the validator would not reproduce)."""
    out = []
    for c in bundle.get("candidates") or ():
        if c.get("run_id") == rid and c.get("target_field_path") == path and (
                c.get("eligibility_for_official_record") or {}).get("eligible"):
            v = fill_value(c) if c.get("value_state") in FILL_STATES or is_reviewed_fill(c) else c.get("value")
            if v is not None and c.get("value_state") in (*FILL_STATES, STATE_SCIENTIST_CONFIRMED):
                out.append((str(c.get("candidate_id")), v))
    decision_of = ctx.get("decision_of") or {}
    for m in bundle.get("missing_values") or ():
        if m.get("run_id") != rid or m.get("target_field_path") != path:
            continue
        d = decision_of.get(("missing_value", m.get("value_id")))
        if d is not None:
            v = final_value(None, d) if d.get("decision") in CONFIRMING_DECISIONS and answers else None
            if v is not None and value_problem(path, v) is None:
                out.append((str(m.get("value_id")), v))
            continue
        got = reading_fill_for(bundle, "missing_value", m, ctx) or reading_inferred_fill_for(bundle, "missing_value", m, ctx)
        if got:
            out.append((str(m.get("value_id")), got[1]))
    return out


def control_mode_fill_for(bundle: Mapping, m: Mapping, ctx: Mapping) -> tuple[str, str] | None:
    """:data:`FILL_CONTROL_MODE_RULE`, potentiostatic half, for ONE undecided missing control mode of a run:
    ``(rule id, "potentiostatic")`` when the run has a set-point the record can carry and no current set-point, no
    candidate of the run (or the beamtime) states a mode (an open-circuit token, a header), and nothing disagrees."""
    rid = m.get("run_id")
    if rid is None or m.get("extracted_state", STATE_MISSING) != STATE_MISSING or CONTROL_MODE_PATH not in ctx["writable"]:
        return None
    if ctx["readings_of"].get((rid, CONTROL_MODE_PATH)) or ctx["readings_of"].get((None, CONTROL_MODE_PATH)):
        return None  # a file states a mode (or an open-circuit token suggests one): it is read or asked, never deduced
    value = "potentiostatic"
    if not _mode_target_open(m, ("missing_value", str(m.get("value_id"))), rid, value, ctx):
        return None
    # the set-point must come from the run's own files: a file value or a reading, filled, guessed or confirmed (a
    # candidate the scientist confirmed OR CORRECTED counts, since it is still the file's value the run carries); never
    # an answer to a MISSING set-point alone (answers=False). Any current set-point, answered or read, stops it
    if (not _run_setpoints(bundle, rid, POTENTIAL_SETPOINT_PATH, ctx, answers=False)
            or _run_setpoints(bundle, rid, CURRENT_SETPOINT_PATH, ctx)):
        return None
    if any(v is not None for _, v in ctx["readings_of"].get((rid, CURRENT_SETPOINT_PATH), ())):
        return None  # a current set-point is read for the run: galvanostatic or mixed is the scientist's call
    return FILL_CONTROL_MODE_RULE_ID, value


def open_circuit_mode_applies(bundle: Mapping, c: Mapping, ctx: Mapping) -> bool:
    """:data:`FILL_CONTROL_MODE_RULE`, open-circuit half, for ONE undecided candidate: the build's own open-circuit
    suggestion (``suggestions.OPEN_CIRCUIT_RULE_ID``: an OCV / OCP token with no potential after it), with no set-point
    of the run read, no contradicting witness, no conflict, and nothing that states another mode."""
    from .suggestions import CONTROL_MODE_VALUE, OPEN_CIRCUIT_RULE_ID  # local: suggestions imports this module

    rid = c.get("run_id")
    if (c.get("target_field_path") != CONTROL_MODE_PATH or rid is None or c.get("value") != CONTROL_MODE_VALUE
            or _rule_id(c.get("rule")) != OPEN_CIRCUIT_RULE_ID or c.get("kind") != "field"
            or c.get("extracted_state") not in _FILLABLE or CONTROL_MODE_PATH not in ctx["writable"]):
        return False
    if any(e.get("relation") == "contradicts" for e in c.get("evidence") or ()) or ctx.get("real_conflict_ids_of", ctx["conflict_ids_of"]).get(
            c.get("candidate_id")):
        return False
    if any(v is not None for _, v in ctx["readings_of"].get((rid, POTENTIAL_SETPOINT_PATH), ())):
        return False  # a potential is read for the run too: never both
    if _other_reading_dissents(c, ctx):
        return False
    return _mode_target_open(c, ("candidate", str(c.get("candidate_id"))), rid, CONTROL_MODE_VALUE, ctx)


def fill_rule_for(bundle: Mapping, kind: str, obj: Mapping, decision: Mapping | None,
                  ctx: Mapping) -> tuple | None:
    """``(rule id, value, reading ids, reading-pass ids)`` of the registered fill rule that supports ``obj`` (a
    candidate or a missing value), or ``None``. Never for a value a scientist decided (any decision, a defer included:
    a decision always wins), and never for a bundle this build does not fill (:func:`fills_apply`). A FILE rule comes
    first; a checked reading that agrees with it is listed as its witness (one fill, under the file rule), and one that
    disagrees blocks it (``_ai_disagrees``); a reading rule (1.19.0) fills only where no file rule does. 1.20.0: the
    slice 3 rules (:func:`folder_fill_for`) are file rules of missing values, tried before the reading rule."""
    if not ctx["apply"] or decision is not None:
        return None
    path = obj.get("target_field_path")
    if kind == "candidate":
        if parser_exact_applies(bundle, obj, ctx):
            return _with_readings(FILL_PARSER_EXACT_RULE_ID, obj.get("value"),
                                  _agreeing_readings(kind, obj, obj.get("value"), ctx))
        if stored_convention_applies(bundle, obj, ctx):
            return _with_readings(FILL_STORED_CONVENTION_RULE_ID, obj.get("value"),
                                  _agreeing_readings(kind, obj, obj.get("value"), ctx))
        got = reading_fill_for(bundle, kind, obj, ctx)
        if got is None and path == ENVIRONMENT_PATH:
            # 1.27.0 (DEC-106): the beamtime's own word (operando or in situ) its logbook states, for a held run; after
            # a checked stated reading (green), never before it (review minor)
            from .common_sense import operando_candidate_basis

            if operando_candidate_basis(bundle, obj, ctx):
                return _with_readings(FILL_OPERANDO_RULE_ID, obj.get("value"),
                                      _agreeing_readings(kind, obj, obj.get("value"), ctx))
        if got is None and setpoint_from_name_applies(bundle, obj, ctx):  # 1.22.0 (R2): a deduction, after a read
            return _with_readings(FILL_SETPOINT_NAME_RULE_ID, obj.get("value"),
                                  _agreeing_readings(kind, obj, obj.get("value"), ctx))
        if got is None and open_circuit_mode_applies(bundle, obj, ctx):  # 1.22.0 (R1a)
            return _with_readings(FILL_CONTROL_MODE_RULE_ID, obj.get("value"),
                                  _agreeing_readings(kind, obj, obj.get("value"), ctx))
        if got is None and (weighed := weighed_split_fill_for(bundle, kind, obj, ctx)) is not None:
            return weighed  # 1.30.0: the run's own section weighed over a beamtime-wide line, yellow
        if got is None and (weighed := file_word_split_fill_for(bundle, kind, obj, ctx)) is not None:
            return weighed  # 1.30.0: the run's own file names' acid / base word weighed between readings, yellow
        got = got or reading_inferred_fill_for(bundle, kind, obj, ctx)
        if got:
            return _with_readings(*got)
        # 1.28.0 (DEC-107): a candidate the files give NO value (a label read, no material): anchored knowledge, yellow
        return knowledge_fill_for(bundle, kind, obj, ctx)
    if kind == "missing_value" and path == DOMAIN_PATH and obj.get("extracted_state", STATE_MISSING) == STATE_MISSING:
        if not ctx["acquisition_only"] or ctx["domain_stated"] - {DOMAIN_FILL_VALUE}:
            return None  # a file states another domain: asked, never overridden
        if path not in ctx["writable"] or value_problem(path, DOMAIN_FILL_VALUE) is not None:
            return None
        if _ai_disagrees(ctx, ("missing_value", str(obj.get("value_id"))), path, DOMAIN_FILL_VALUE):
            return None
        return _with_readings(FILL_DOMAIN_RULE_ID, DOMAIN_FILL_VALUE,
                              _agreeing_readings(kind, obj, DOMAIN_FILL_VALUE, ctx))
    if kind == "missing_value" and path == CONTROL_MODE_PATH:
        got = control_mode_fill_for(bundle, obj, ctx)  # 1.22.0 (R1a): potentiostatic from the run's own set-point
        if got:
            return _with_readings(got[0], got[1], _agreeing_readings(kind, obj, got[1], ctx))
    if kind == "missing_value":
        got = folder_fill_for(bundle, obj, ctx)  # 1.20.0 (DEC-98): the folder, the people and the held potential
        if got and got[0] == FILL_GROUP_RULE_ID:
            # 1.28.0 (DEC-107): knowledge that EXTENDS the folder's '<Surname> group' (the PI named in full) replaces it
            known = knowledge_fill_for(bundle, kind, obj, ctx, over_group=got[1])
            if known:
                return known
        if got:
            return _with_readings(got[0], got[1], _agreeing_readings(kind, obj, got[1], ctx))
        got = reading_fill_for(bundle, kind, obj, ctx)
        if got is None and (weighed := weighed_split_fill_for(bundle, kind, obj, ctx)) is not None:
            return weighed  # 1.30.0: the run's own section weighed over a beamtime-wide line, yellow
        if got is None and (weighed := file_word_split_fill_for(bundle, kind, obj, ctx)) is not None:
            return weighed  # 1.30.0: the run's own file names' acid / base word weighed between readings, yellow
        if got is None:
            # 1.27.0 (DEC-106): common sense, yellow, after a stated reading and before a guess
            cs = common_sense_fill_for(bundle, obj, ctx)
            if cs:
                return _with_readings(cs[0], cs[1], _agreeing_readings(kind, obj, cs[1], ctx))
        got = got or reading_inferred_fill_for(bundle, kind, obj, ctx)
        if got:
            return _with_readings(*got)  # 1.22.0: a guess only where no rule fills it
        # 1.28.0 (DEC-107): Claude's anchored knowledge, yellow, only where nothing else fills it
        return knowledge_fill_for(bundle, kind, obj, ctx)
    return None


def common_sense_fill_for(bundle: Mapping, obj: Mapping, ctx: Mapping) -> tuple[str, Any] | None:
    """1.27.0 (DEC-106): ``(rule id, value)`` of the scale or reaction-kind rule (``common_sense.py``) that supports ONE
    undecided missing value, else ``None``."""
    from . import common_sense as CS

    path = obj.get("target_field_path")
    if path == SCALE_FILL_PATH:
        basis = CS.scale_fill_basis(bundle, obj, ctx)
        return (FILL_SCALE_RULE_ID, basis["value"]) if basis else None
    if path in CS.REACTION_KIND_VALUES:
        basis = CS.reaction_kind_fill_basis(bundle, obj, ctx)
        return (FILL_REACTION_KIND_RULE_ID, basis["value"]) if basis else None
    return None


def _with_note(reason: str, basis: Mapping) -> str:
    """1.28.0 (re-review): a reason with its corroboration note (:func:`corroboration_note`), said plainly."""
    note = basis.get("corroboration_note")
    return f"{reason}; {note}" if note else reason


def common_sense_basis(bundle: Mapping, obj: Mapping, ctx: Mapping) -> dict | None:
    """The basis the common-sense rule that filled ``obj`` rests on (its reason in ``"reason"``), re-derived."""
    from . import common_sense as CS

    rule = (obj.get("fill") or {}).get("rule_id")
    path = obj.get("target_field_path")
    if rule == FILL_OPERANDO_RULE_ID:
        b = (CS.operando_candidate_basis(bundle, obj, ctx) if obj.get("candidate_id") is not None
             else CS.operando_fill_basis(obj, ctx))
        return {**b, "reason": _with_note(CS.operando_reason(b), b)} if b else None
    if rule == FILL_SCALE_RULE_ID:
        b = CS.scale_fill_basis(bundle, obj, ctx)
        return {**b, "reason": CS.scale_reason(b)} if b else None
    if rule == FILL_REACTION_KIND_RULE_ID:
        b = CS.reaction_kind_fill_basis(bundle, obj, ctx)
        return {**b, "reason": _with_note(CS.reaction_kind_reason(str(path), b), b)} if b else None
    return None


def common_sense_fill_witnesses(bundle: Mapping, obj: Mapping, ctx: Mapping) -> tuple[list[dict], str]:
    """``(witnesses, note)`` of a value a 1.27.0 common-sense rule filled, as the composer cites it: the set-point and
    the corroboration (operando, reaction kind), the reaction stated (reaction kind), the logbook lines that name the
    scale (scale); ``note`` is the rule's reason in plain words."""
    basis = common_sense_basis(bundle, obj, ctx) or {}
    idx = _witness_index(bundle, ctx)
    cands, readings, decisions = idx["cands"], idx["readings"], idx["decisions"]
    out: list[dict] = []
    for cid in basis.get("setpoints") or ():
        out += _candidate_witnesses(cands.get(cid) or {}, 1)
    for kind, ref in [c for c in basis.get("corroboration") or () if c[0] != "series"][:4]:
        if kind == "candidate" and ref in cands:
            out += _candidate_witnesses(cands[ref], 1)
        elif kind == "reading" and ref in readings:
            out.append(_reading_witness(readings[ref]))
        elif kind == "decision" and ref in decisions:
            d = decisions[ref]
            out.append(_decision_witness(d, f"What is {(d.get('target') or {}).get('id')}?"))
    for item in basis.get("reaction_refs") or ():  # review I2: what states the reaction (a file line, an answer, a reading)
        kind, ref = item if isinstance(item, (list, tuple)) else ("candidate", item)
        if kind == "candidate" and ref in cands:
            out += _candidate_witnesses(cands[ref], 1)
        elif kind == "reading" and ref in readings:
            out.append(_reading_witness(readings[ref]))
        elif kind == "decision" and ref in decisions:
            d = decisions[ref]
            out.append(_decision_witness(d, f"What is {(d.get('target') or {}).get('id')}?"))
    for ref in basis.get("readings") or ():
        if ref in readings:
            out.append(_reading_witness(readings[ref]))
    for line in basis.get("lines") or ():  # 1.27.0: the logbook lines naming the scale, as the import kept them
        out.append(_source_witness(line.get("path"), line.get("locator"), line.get("text"),
                                   "isaac.import.potential_reference_lines.v1"))
    return out, str(basis.get("reason") or "")


def fill_value(obj: Mapping) -> Any:
    """The value a ``filled`` candidate or missing value carries (its ``fill`` block), else ``None``."""
    f = obj.get("fill")
    return f.get("value") if isinstance(f, Mapping) else None


# --- the end review (1.21.0, slice 4 of DEC-96, DEC-99) ----------------------------------------------------------
#
# THE OWNER'S DIRECTION (2026-11-25): "at the end, when the user has the final version of the record output, we can just
# have them review that". `isaac bundle review` lists every value a rule filled that the built records carry; the
# scientist's yes is ONE experiment decision, `review`, that BINDS each listed fill (the clock-zone binding pattern:
# a confirmation records what it was made under, and stops counting the moment any part of it changes). A bound fill
# derives `scientist_confirmed`, with the `review` block naming the decision and the basis `reviewed_final_records`.
# A scientist's own decision on the target always beats the review (no fill is derived beside a decision, so nothing
# is bound). Answer memory never learns it: it reads value decisions only, and a review is none.

#: The experiment decision the end review records (``bundle review --accept --apply``; never ``decide``).
REVIEW_DECISION = "review"
#: What a bound, reviewed fill's ``review.basis`` says: the scientist confirmed it by reviewing the final records.
REVIEW_BASIS = "reviewed_final_records"
#: The key a review decision keeps its bound items under: ``[{target: {kind, id}, value, rule_id, evidence_sha256}]``.
REVIEW_ITEMS_KEY = "reviewed_fills"
#: The key a review decision keeps the bundle version (``mutations.bundle_version``) the scientist reviewed under.
REVIEW_VERSION_KEY = "reviewed_bundle_version"
#: The most items one review decision binds (the schema's bound on ``reviewed_fills``).
MAX_REVIEW_ITEMS = 50_000
_SHA256_HEX = re.compile(r"^[0-9a-f]{64}$")
#: the evidence fields a candidate's file witness is bound by (never a derived field such as a local-clock step)
_REVIEW_EVIDENCE_KEYS = ("source_id", "relative_path", "locator", "literal_value", "relation", "method_id", "method")


def _canonical_sha256(payload: Any) -> str:
    return hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False, default=str).encode("utf-8")).hexdigest()


def fill_evidence_sha256(bundle: Mapping, kind: str, obj: Mapping, ctx: Mapping) -> str:
    """THE EVIDENCE HASH a review binds a fill by: the sha256, in canonical JSON, of what the fill rests on — its
    ``fill`` block (rule, value, the readings it names), each named reading's own ``reading_sha256``, and per kind: a
    candidate's file witnesses (source, path, locator, literal, relation, reader); for a missing value, what its rule
    read (the environment's set-points, corroboration and convention answer; the facility the folder and the
    fingerprint agree on and the run's matched header lines; the group's surname, full name and agreeing lines; the
    readers of every run for the domain). Re-derived on every derivation, never stored on the value: a change to any
    of it returns a reviewed fill to ``filled``."""
    fill = dict(obj.get("fill") or {})
    readings: Mapping = {}
    if fill.get("readings"):
        readings = ctx.get("_readings_by_id")  # built once per fill context, never per bound item
        if readings is None:
            readings = {str(i.get("interpretation_id")): i for i in bundle.get("ai_interpretations") or ()
                        if isinstance(i, Mapping)}
            if isinstance(ctx, dict):
                ctx["_readings_by_id"] = readings
    payload: dict[str, Any] = {
        "kind": kind,
        "target_field_path": obj.get("target_field_path"),
        "run_id": obj.get("run_id"),
        "fill": fill,
        "readings": [reading_sha256(readings[r]) if r in readings else None for r in fill.get("readings") or ()],
    }
    rule = fill.get("rule_id")
    if kind == "candidate":
        payload["value"] = obj.get("value")
        payload["evidence"] = [{k: e.get(k) for k in _REVIEW_EVIDENCE_KEYS} for e in obj.get("evidence") or ()
                               if isinstance(e, Mapping)]
    elif rule == FILL_ENVIRONMENT_RULE_ID:
        basis = environment_fill_basis(obj, ctx) or {}
        conv = basis.get("convention") or {}
        idx = _witness_index(bundle, ctx)

        def cand_said(cid: Any) -> list:
            c = idx["cands"].get(str(cid)) or {}
            return [cid, c.get("value"), [[e.get("relative_path"), e.get("locator"), e.get("literal_value")]
                                          for e in c.get("evidence") or () if e.get("relation") == "supports"]]

        def corroboration_said(kind: Any, ref: Any) -> list:
            if kind == "candidate":
                return [kind, *cand_said(ref)]
            if kind == "reading":
                i = idx["readings"].get(str(ref)) or {}
                return [kind, ref, i.get("proposed_value"), i.get("quote"), (i.get("quote_check") or {}).get("result")]
            d = idx["decisions"].get(str(ref)) or {}
            return [kind, ref, d.get("decision"), d.get("value")]

        # the VALUES of the set-points and of the corroboration, not only their ids (review 8): a set-point read again
        # as another number, or a corroborating quote edited, is a change to what the scientist reviewed
        payload["basis"] = {"setpoints": [cand_said(c) for c in basis.get("setpoints") or ()],
                            "corroboration": [corroboration_said(k, r) for k, r in basis.get("corroboration") or ()],
                            "convention": [conv.get("decision_id"), conv.get("value")]}
    elif rule in (FILL_FACILITY_RULE_ID, FILL_ORGANIZATION_RULE_ID):
        found = ctx.get("facility") or {}
        payload["basis"] = {k: found.get(k) for k in ("folder_label", "folder_facility", "folder_beamline", "facility",
                                                      "beamline")}
        rid = obj.get("run_id")
        if rid is not None:
            payload["fingerprint_lines"] = (ctx.get("fingerprint_by_run") or {}).get(rid, [])
    elif rule == FILL_GROUP_RULE_ID:
        found = ctx.get("group") or {}
        payload["basis"] = {k: found.get(k) for k in ("value", "surname", "folder_label", "full_name", "agreeing",
                                                      "name_witnesses")}
    elif rule == FILL_CONTROL_MODE_RULE_ID:
        # 1.22.0: the run's set-points (and current set-points) the deduction read, with their values
        rid = obj.get("run_id")
        payload["basis"] = {"setpoints": sorted(map(list, _run_setpoints(bundle, rid, POTENTIAL_SETPOINT_PATH, ctx,
                                                                         answers=False))),
                            "currents": sorted(map(list, _run_setpoints(bundle, rid, CURRENT_SETPOINT_PATH, ctx)))}
    elif rule == FILL_DOMAIN_RULE_ID:
        source_of = ctx.get("source_of") or {}
        payload["basis"] = sorted({str(run_reader_id(bundle, r, source_of)) for r in bundle.get("runs") or ()})
    elif rule == FILL_KNOWLEDGE_RULE_ID:
        # 1.28.0: the anchors the knowledge rests on (each reading's sha above covers its anchor too)
        payload["basis"] = sorted(json.dumps({k: ((readings.get(r) or {}).get("anchor") or {}).get(k) for k in ANCHOR_KEYS},
                                             sort_keys=True, default=str) for r in fill.get("readings") or ())
    elif rule in LABEL_FILL_RULES:
        # 1.30.0: what the label rests on (the proposal's readings and the file lines it was read from)
        from .labels import label_fill_basis

        payload["basis"] = label_fill_basis(bundle, obj, ctx)
    elif rule in COMMON_SENSE_FILL_RULES:
        # 1.27.0: what the common-sense rule rests on (its set-points, corroboration, words, scales, reactions)
        basis = common_sense_basis(bundle, obj, ctx) or {}
        payload["basis"] = {k: basis.get(k) for k in ("setpoints", "corroboration", "words", "where", "reactions",
                                                      "reaction_refs", "own_section", "value", "lines", "series")}
    return _canonical_sha256(payload)


def review_item(bundle: Mapping, kind: str, obj: Mapping, ctx: Mapping) -> dict:
    """The ``reviewed_fills`` entry a review records for ONE filled value: its target, value, rule and evidence hash."""
    fill = obj.get("fill") or {}
    tid = obj.get("candidate_id") if kind == "candidate" else obj.get("value_id")
    return {"target": {"kind": kind, "id": str(tid)}, "value": fill.get("value"), "rule_id": fill.get("rule_id"),
            "evidence_sha256": fill_evidence_sha256(bundle, kind, obj, ctx)}


def review_decisions(bundle: Mapping) -> list[Mapping]:
    """Every ``review`` decision of the beamtime, in the order recorded."""
    return [d for d in bundle.get("scientist_decisions") or ()
            if isinstance(d, Mapping) and d.get("decision") == REVIEW_DECISION
            and (d.get("target") or {}).get("kind") == "experiment"]


def review_bindings(bundle: Mapping) -> dict[tuple[str, str], tuple[Mapping, Mapping]]:
    """``{(kind, id): (item, review decision)}``: each target's LATEST binding (a later review of the same target
    replaces an earlier one; a review that does not name a target leaves its earlier binding in force)."""
    out: dict[tuple[str, str], tuple[Mapping, Mapping]] = {}
    for d in review_decisions(bundle):
        for item in d.get(REVIEW_ITEMS_KEY) or ():
            t = item.get("target") if isinstance(item, Mapping) else None
            if isinstance(t, Mapping):
                out[(str(t.get("kind")), str(t.get("id")))] = (item, d)
    return out


def review_binding_holds(bundle: Mapping, kind: str, obj: Mapping, fill: Sequence | None, item: Mapping | None,
                         ctx: Mapping) -> bool:
    """Whether the bound review ``item`` still describes the fill a value has NOW: the same rule, the same value and the
    same evidence hash. ``False`` when there is no fill (a decision on the target, a rule that no longer applies) or no
    item: the value is then whatever its own derivation gives."""
    if not fill or not isinstance(item, Mapping):
        return False
    if item.get("rule_id") != fill[0] or json.dumps(item.get("value"), sort_keys=True) != json.dumps(fill[1], sort_keys=True):
        return False
    probe = dict(obj)
    _set_fill(probe, fill)
    return item.get("evidence_sha256") == fill_evidence_sha256(bundle, kind, probe, ctx)


def is_reviewed_fill(obj: Mapping) -> bool:
    """A value a rule filled that the scientist confirmed in the end review (``review`` block, state confirmed)."""
    return obj.get("value_state") == STATE_SCIENTIST_CONFIRMED and isinstance(obj.get("review"), Mapping)


def review_changed_since(bundle: Mapping) -> list[dict]:
    """The items a review bound that no longer count, read from ``bundle`` as derived: ``[{kind, id, decision_id,
    now}]``, ``now`` the value's state today (``filled``: its value, rule or evidence changed since; another state: its
    rule no longer fills it). An item whose target a scientist has since decided is not listed: their decision is the
    answer now."""
    bound = review_bindings(bundle)
    if not bound:
        return []
    decision_of = _decisions_by_target(bundle.get("scientist_decisions") or ())
    out = []
    for kind, section, key in (("candidate", "candidates", "candidate_id"), ("missing_value", "missing_values", "value_id")):
        for obj in bundle.get(section) or ():
            hit = bound.get((kind, str(obj.get(key))))
            if hit is None or is_reviewed_fill(obj) and (obj.get("review") or {}).get("decision_id") == hit[1].get("decision_id"):
                continue
            if kind == "candidate":
                if candidate_decision(bundle, obj, decision_of) is not None:
                    continue
            elif decision_of.get((kind, str(obj.get(key)))) is not None:
                continue
            out.append({"kind": kind, "id": obj.get(key), "decision_id": hit[1].get("decision_id"),
                        "now": obj.get("value_state")})
    return out


#: Which rules can fill which kind of target (a candidate's value, or a missing value), and, for the rules of one field,
#: that field: a review item naming any other pairing reviewed something no rule could have filled (review 5)
REVIEW_RULES_BY_KIND: Mapping[str, frozenset] = {
    "candidate": frozenset({FILL_PARSER_EXACT_RULE_ID, FILL_STORED_CONVENTION_RULE_ID, FILL_READING_STATED_RULE_ID,
                            FILL_READING_INFERRED_RULE_ID, FILL_SETPOINT_NAME_RULE_ID, FILL_CONTROL_MODE_RULE_ID,
                            FILL_OPERANDO_RULE_ID, FILL_KNOWLEDGE_RULE_ID} | ELECTROLYTE_WEIGHT_RULES | CARRY_RULES),
    "missing_value": frozenset({FILL_DOMAIN_RULE_ID, FILL_READING_STATED_RULE_ID, FILL_READING_INFERRED_RULE_ID,
                                FILL_CONTROL_MODE_RULE_ID, FILL_KNOWLEDGE_RULE_ID} | LABEL_FILL_RULES
                               | ELECTROLYTE_WEIGHT_RULES | FOLDER_FILL_RULES | CARRY_RULES | COMMON_SENSE_FILL_RULES),
}
REVIEW_RULE_PATHS: Mapping[str, frozenset] = {
    FILL_DOMAIN_RULE_ID: frozenset({DOMAIN_PATH}),
    FILL_ENVIRONMENT_RULE_ID: frozenset({ENVIRONMENT_PATH}),
    FILL_OPERANDO_RULE_ID: frozenset({ENVIRONMENT_PATH}),
    FILL_SCALE_RULE_ID: frozenset({SCALE_FILL_PATH}),
    FILL_REACTION_KIND_RULE_ID: frozenset({"context.reaction.drive", "context.reaction.catalysis"}),
    FILL_FACILITY_RULE_ID: frozenset({FACILITY_NAME_FILL_PATH, BEAMLINE_FILL_PATH}),
    FILL_ORGANIZATION_RULE_ID: frozenset({ORGANIZATION_FILL_PATH}),
    FILL_GROUP_RULE_ID: frozenset({GROUP_FILL_PATH}),
    FILL_SETPOINT_NAME_RULE_ID: frozenset({POTENTIAL_SETPOINT_PATH}),
    FILL_CONTROL_MODE_RULE_ID: frozenset({CONTROL_MODE_PATH}),
    # 1.24.0: the two in-beamtime carry rules reach only the sample-level fields (carry_over.SAMPLE_CARRY_FIELDS)
    FILL_SAME_SAMPLE_RULE_ID: frozenset({"sample.sample_form", "sample.material.name", "sample.material.formula",
                                         "sample.material.provenance"}),
    FILL_SIBLING_ANSWER_RULE_ID: frozenset({"sample.sample_form", "sample.material.name", "sample.material.formula",
                                            "sample.material.provenance"}),
    # 1.28.0 (DEC-107): knowledge reaches only its own fields
    FILL_KNOWLEDGE_RULE_ID: frozenset(KNOWLEDGE_FIELDS),
    FILL_ELECTROLYTE_SECTION_RULE_ID: frozenset(ELECTROLYTE_MEMBERS),  # 1.30.0
    FILL_ELECTROLYTE_FILE_WORD_RULE_ID: frozenset(ELECTROLYTE_MEMBERS),  # 1.30.0
    # 1.30.0: a proposed condition label fills only the three label fields (labels.FILLED_LABEL_PATHS)
    FILL_CONDITION_LABEL_RULE_ID: frozenset({"sample.sample_id", "system.configuration.beam_attenuator",
                                             "context.electrochemistry.notes"}),
    FILL_CONDITION_LABEL_EVIDENCE_RULE_ID: frozenset({"context.electrochemistry.notes"}),
    FILL_CONDITION_LABEL_STEP_ROW_RULE_ID: frozenset({"context.electrochemistry.notes"}),  # 1.32.0 (loop 3)
    FILL_FILTER_RATE_RULE_ID: frozenset({"system.configuration.beam_attenuator"}),  # 1.31.0 (loop 2)
}


def _review_item_fillable(bundle: Mapping, kind: str, obj: Mapping, rule: str, value: Any,
                          readings_of_target: Mapping[tuple[str, str], Sequence[Mapping]]) -> bool:
    """Whether ``rule`` could ever have filled ``obj`` (round 2, minor 1), from TIMELESS facts only (round 4): a review
    decision is append-only history no command can repair, so nothing a later build may change — the vocabulary
    (``value_problem``), the never-fills lists, a candidate's stored value (a newer hold rule may clear it) — may make
    it an error. Such an item simply no longer binds (it derives ``filled`` or ``missing`` and is said as changed
    since). What stays: the rule fills that kind of target (:data:`REVIEW_RULES_BY_KIND`) and, for a rule of one field,
    that field (:data:`REVIEW_RULE_PATHS`); and the reading rule needs a STATED reading of this very target carrying
    its quote check (readings and their checks are only ever added). ``value`` is not judged here."""
    path = obj.get("target_field_path")
    if rule not in REVIEW_RULES_BY_KIND.get(kind, frozenset()):
        return False
    if rule in REVIEW_RULE_PATHS and path not in REVIEW_RULE_PATHS[rule]:
        return False
    if rule == FILL_KNOWLEDGE_RULE_ID:
        # 1.28.0: the knowledge rule needs a knowledge reading of this target with its anchor
        key = (kind, str(obj.get("candidate_id") if kind == "candidate" else obj.get("value_id")))
        return any(i.get("strength") == KNOWLEDGE and isinstance(i.get("anchor"), Mapping)
                   for i in readings_of_target.get(key, ()))
    if rule in READING_FILL_RULES or rule in ELECTROLYTE_WEIGHT_RULES:
        # the reading rule needs a STATED reading of this target with its check; 1.22.0, a guess an INFERRED one;
        # 1.30.0, the section rule a stated one, the file-word rule either
        strengths = ({"inferred"} if rule == FILL_READING_INFERRED_RULE_ID else {"stated", "inferred"}
                     if rule == FILL_ELECTROLYTE_FILE_WORD_RULE_ID else {"stated"})
        key = (kind, str(obj.get("candidate_id") if kind == "candidate" else obj.get("value_id")))
        return any(i.get("strength") in strengths and isinstance(i.get("quote_check"), Mapping)
                   for i in readings_of_target.get(key, ()))
    return True


# --- the final check before an upload (1.22.0, DEC-100) -----------------------------------------------------------
#
# THE OWNER'S DIRECTION (2026-11-28): "before submitting, a final check: these N values are guesses, submit anyway?".
# `bundle upload` lists every YELLOW value the records to be sent carry (a guess, or a deduction no scientist confirmed:
# value_colour), and sends nothing until the scientist's yes is given as `--guesses-ok <digest>` over exactly that list
# (the review's listing-digest pattern). The yes is kept as ONE experiment decision, submit_with_guesses, naming who,
# when, the digest and every listed item: the bundle's audit of what was sent unconfirmed. It confirms nothing (each
# value stays yellow), so answer memory never learns it and no state moves.

#: The experiment decision the final check records (``bundle upload --guesses-ok --by``; never ``decide``).
SUBMIT_WITH_GUESSES_DECISION = "submit_with_guesses"
#: The keys a submit_with_guesses decision keeps: the listing digest, the items and the records the check covered.
SUBMIT_DIGEST_KEY, SUBMIT_ITEMS_KEY, SUBMIT_RECORDS_KEY = "guesses_digest", "guesses_sent", "guesses_records"
_DIGEST16 = re.compile(r"^[0-9a-f]{16}$")


def submit_decision_errors(d: Mapping) -> list[str]:
    """Why the decision ``d`` breaks the final check's contract (validator): a submit_with_guesses is for the
    experiment, has no ``value``, and carries a 16-hex digest and at least one listed item and record; no other decision
    carries those keys."""
    did = d.get("decision_id")
    keys = [k for k in (SUBMIT_DIGEST_KEY, SUBMIT_ITEMS_KEY, SUBMIT_RECORDS_KEY) if d.get(k) is not None]
    if d.get("decision") != SUBMIT_WITH_GUESSES_DECISION:
        return [f"decision: {did} carries {', '.join(keys)}, which only {SUBMIT_WITH_GUESSES_DECISION} does"] if keys else []
    out = []
    if (d.get("target") or {}).get("kind") != "experiment":
        out.append(f"decision: {did} {SUBMIT_WITH_GUESSES_DECISION} is for the experiment")
    if d.get("value") is not None:
        out.append(f"decision: {did} {SUBMIT_WITH_GUESSES_DECISION} carries a value; it lists its items "
                   f"({SUBMIT_ITEMS_KEY}) and has none")
    if not isinstance(d.get(SUBMIT_DIGEST_KEY), str) or not _DIGEST16.match(d[SUBMIT_DIGEST_KEY]):
        out.append(f"decision: {did} {SUBMIT_WITH_GUESSES_DECISION} needs the 16-hex digest of the listing it accepted")
    if not d.get(SUBMIT_ITEMS_KEY) or not d.get(SUBMIT_RECORDS_KEY):
        out.append(f"decision: {did} {SUBMIT_WITH_GUESSES_DECISION} lists no value or no record")
    return out


_DOUBT_ITEM_KEYS = frozenset({"kind", "target", "value", "value_key"})


def doubt_confirmation_errors(d: Mapping) -> list[str]:
    """Why the decision ``d`` breaks the confirmation's contract (validator, 1.29.0): a confirm_doubts is for the
    experiment, and its ``value`` lists 1 to :data:`MAX_DOUBTS_CONFIRMED` doubts, each exactly ``kind`` (one of
    :data:`DOUBT_KINDS`), ``target`` (``{kind, id}``), ``value`` and ``value_key`` (text of at most
    :data:`MAX_DOUBT_VALUE_KEY_CHARS` characters)."""
    if not isinstance(d, Mapping) or d.get("decision") != CONFIRM_DOUBTS_DECISION:
        return []
    did, out = d.get("decision_id"), []
    if (d.get("target") or {}).get("kind") != "experiment":
        out.append(f"decision: {did} {CONFIRM_DOUBTS_DECISION} is for the experiment")
    items = d.get("value")
    if not isinstance(items, list) or not 1 <= len(items) <= MAX_DOUBTS_CONFIRMED:
        return out + [f"decision: {did} {CONFIRM_DOUBTS_DECISION} lists 1 to {MAX_DOUBTS_CONFIRMED} doubts in its value"]
    for n, item in enumerate(items):
        target = item.get("target") if isinstance(item, Mapping) else None
        key = item.get("value_key") if isinstance(item, Mapping) else None
        if not (isinstance(item, Mapping) and set(item) == _DOUBT_ITEM_KEYS and item.get("kind") in DOUBT_KINDS
                and isinstance(target, Mapping) and set(target) == {"kind", "id"}
                and all(isinstance(target.get(k), str) and target.get(k) for k in ("kind", "id"))
                and isinstance(key, str) and len(key) <= MAX_DOUBT_VALUE_KEY_CHARS):
            out.append(f"decision: {did} {CONFIRM_DOUBTS_DECISION} item {n} is not a doubt (exactly kind, target "
                       f"{{kind, id}}, value and a value_key of at most {MAX_DOUBT_VALUE_KEY_CHARS} characters)")
    return out


def submit_decisions(bundle: Mapping) -> list[Mapping]:
    """Every submit_with_guesses decision of the beamtime, in the order recorded."""
    return [d for d in bundle.get("scientist_decisions") or ()
            if isinstance(d, Mapping) and d.get("decision") == SUBMIT_WITH_GUESSES_DECISION]


def review_decision_errors(bundle: Mapping, d: Mapping) -> list[str]:
    """Why the decision ``d`` breaks the review contract (validator): a review is for the experiment, has no ``value``,
    binds at least one item, each naming a candidate or missing value of this bundle, a registered rule that can fill
    that kind of target and that field, and a 64-hex evidence hash, and none of them a target a scientist had already
    decided when the review was recorded (no fill was there to bind: a decision beats a fill); no other decision carries
    ``reviewed_fills``."""
    did = d.get("decision_id")
    items = d.get(REVIEW_ITEMS_KEY)
    if d.get("decision") != REVIEW_DECISION:
        return [f"decision: {did} carries {REVIEW_ITEMS_KEY}, which only {REVIEW_DECISION} does"] if items is not None else []
    out = []
    if (d.get("target") or {}).get("kind") != "experiment":
        out.append(f"decision: {did} {REVIEW_DECISION} is for the experiment")
    if d.get("value") is not None:
        out.append(f"decision: {did} {REVIEW_DECISION} carries a value; a review binds its items ({REVIEW_ITEMS_KEY}) "
                   "and has none")
    if not isinstance(items, list) or not items:
        return out + [f"decision: {did} {REVIEW_DECISION} binds no item ({REVIEW_ITEMS_KEY})"]
    objs = {"candidate": {str(c.get("candidate_id")): c for c in bundle.get("candidates") or ()},
            "missing_value": {str(m.get("value_id")): m for m in bundle.get("missing_values") or ()}}
    # the targets a scientist had decided BEFORE this review (a conflict's decision reaches its candidate)
    decided_before: set[tuple[str, str]] = set()
    cand_of_conflict = {str(c.get("conflict_id")): str(c.get("candidate_id")) for c in bundle.get("conflicts") or ()}
    for e in bundle.get("scientist_decisions") or ():
        if e is d:
            break
        t = e.get("target") if isinstance(e, Mapping) else None
        if not isinstance(t, Mapping) or e.get("decision") == REVIEW_DECISION:
            continue
        kind, tid = str(t.get("kind")), str(t.get("id"))
        decided_before.add((kind, tid))
        if kind == "conflict" and tid in cand_of_conflict:
            decided_before.add(("candidate", cand_of_conflict[tid]))
    readings_of_target: dict[tuple[str, str], list[Mapping]] = {}
    for i in bundle.get("ai_interpretations") or ():
        t = i.get("target") if isinstance(i, Mapping) else None
        if isinstance(t, Mapping):
            readings_of_target.setdefault((str(t.get("kind")), str(t.get("id"))), []).append(i)
    for item in items:
        t = item.get("target") if isinstance(item, Mapping) else None
        kind, tid = str((t or {}).get("kind")), str((t or {}).get("id"))
        obj = objs.get(kind, {}).get(tid) if isinstance(t, Mapping) else None
        if obj is None:
            out.append(f"decision: {did} reviews {kind} {tid}, which does not exist in this bundle")
            continue
        rule = item.get("rule_id")
        if rule not in FILL_RULES:
            out.append(f"decision: {did} reviews {tid} under {rule!r}, not a registered fill rule")
        elif not _review_item_fillable(bundle, kind, obj, rule, item.get("value"), readings_of_target):
            out.append(f"decision: {did} reviews {tid} ({obj.get('target_field_path')}) under {rule}, which never fills "
                       "it: no such fill was there to review")
        if (kind, tid) in decided_before:
            out.append(f"decision: {did} reviews {tid}, which a scientist had already decided: no fill was there to "
                       "review (a decision beats a fill)")
        if not _SHA256_HEX.fullmatch(str(item.get("evidence_sha256") or "")):
            out.append(f"decision: {did} reviews {tid} with no evidence hash (evidence_sha256)")
    return out


def unusable_answer_reason(obj: Mapping, writable: frozenset[str] | None = None) -> str | None:
    """For a candidate or missing value: its eligibility reason when a SCIENTIST-CONFIRMED value can never
    go into the record although its field is one an answer reaches (not an array path, a path this build
    writes) — the field refuses the value (:data:`UNFIT_REASON_PREFIX`: off its allowed values, the wrong
    type, not a zoned UTC instant, non-finite) or there is no value to carry — else ``None``. Such a value
    is answered but not usable: it needs a new answer (``correct``), so ``questions`` ASKS IT AGAIN under its
    question's own id (the ONE definition it uses). ``decide`` refuses an unfit value now; an older build
    stored some."""
    if obj.get("value_state") != STATE_SCIENTIST_CONFIRMED:
        return None
    fit = obj.get("eligibility_for_official_record") or {}
    if fit.get("eligible", True):
        return None
    path = obj.get("target_field_path")
    if path and ("[]" in path or path not in (writable if writable is not None else _writable_paths())):
        return None  # no answer can ever land there: never asked again (nothing would land)
    return str(fit.get("reason") or "not eligible for the official record")


def value_unfit_reason(obj: Mapping) -> str | None:
    """:func:`unusable_answer_reason` narrowed to a value its official FIELD refuses (off the field's
    allowed values, the wrong type, not a zoned UTC instant, non-finite), without the prefix, else ``None``."""
    reason = unusable_answer_reason(obj)
    return reason[len(UNFIT_REASON_PREFIX):] if reason and reason.startswith(UNFIT_REASON_PREFIX) else None


@lru_cache(maxsize=1)
def _vendored_schema() -> dict | None:
    from ..schema_locator import resolve_schema_path

    try:
        return json.loads(resolve_schema_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


#: The one upstream vocabulary category the portal does not check (``portal/ontology._SKIP_CATEGORIES``
#: at the pinned commit): a list there is not a list a record is held to.
_PORTAL_UNCHECKED_CATEGORIES = frozenset({"descriptors.theoretical_metric"})


@lru_cache(maxsize=1)
def _pinned_vocabulary() -> dict[str, tuple] | None:
    """``dotted path -> allowed values`` from the repository's VERBATIM copy of the portal vocabulary at
    the commit the local export validates against (``schema_proposal_rules.PORTAL_SNAPSHOT_FILE``,
    ``a1cb1c8`` = ``portal.PINNED_COMMIT``; a test pins the two together and, when the pinned validator is
    installed, pins the copy byte for byte to its ``data/vocabulary.json``). ``None`` when it cannot be read.

    A FILE IN THE REPOSITORY, never the installed validator: eligibility is stored in bundle.json and
    re-derived by every reader, so it must not depend on what a machine happens to have installed."""
    from ..schema_proposal_rules import PORTAL_SNAPSHOT_FILE

    try:
        vocab = json.loads(Path(PORTAL_SNAPSHOT_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    out: dict[str, tuple] = {}
    for section in vocab.values() if isinstance(vocab, Mapping) else ():
        if not isinstance(section, Mapping):
            continue
        for key, entry in section.items():
            if (key not in _PORTAL_UNCHECKED_CATEGORIES and isinstance(entry, Mapping)
                    and isinstance(entry.get("values"), list) and entry["values"]):
                out[key] = tuple(entry["values"])
    return out


def allowed_values(path: str | None) -> list | None:
    """THE values a field takes, or ``None`` when no fixed list closes it — the ONE source for what is
    OFFERED (``questions`` ``allowed_values`` / ``field_allowed_values``, the template's and the local web
    screen's ``rule_for_path``) and what is CHECKED (:func:`value_problem`, so ``decide`` and eligibility).

    The list the EXPORT validates against: ``isaac bundle export`` gates on the portal's pinned schema
    (``a1cb1c8``) AND the portal's own ``validate_record_full``, whose vocabulary layer refuses a string
    off the vocabulary list for its path. At the pinned commit every such list equals the pinned schema's
    ``enum`` where it has one (a test pins this against the installed validator), so the list is the
    pinned vocabulary's entry for ``path`` and, for a path the vocabulary has none for, the vendored
    schema's ``enum`` (which equals the pinned schema's there). The vendored schema is the WEBSITE's
    schema, reported for information only; since 2026-11-16 it is the pinned commit's own document, so
    its lists are the pinned schema's (before that, the July copy lacked ``EPR`` and the
    ``not_reported`` cell type)."""
    if not path:
        return None
    vocab = _pinned_vocabulary()
    if vocab is not None and path in vocab:
        return list(vocab[path])
    node = _schema_node(path)
    enum = node.get("enum") if isinstance(node, Mapping) else None
    return list(enum) if isinstance(enum, list) else None


@lru_cache(maxsize=1)
def _list_moved_paths() -> frozenset[str]:
    """Paths whose :func:`allowed_values` differ from the vendored schema's ``enum`` (or which only the
    pinned vocabulary closes): an older build checked them against the vendored ``enum`` alone, so a
    value stored there may be eligible now and was not, or the reverse (:func:`allowed_list_rederivations`)."""
    out = set()
    for path in (_pinned_vocabulary() or {}):
        node = _schema_node(path)
        enum = node.get("enum") if isinstance(node, Mapping) else None
        if not isinstance(enum, list) or list(enum) != allowed_values(path):
            out.add(path)
    # The comparison above is against TODAY's vendored enum. A bundle written by an older build was
    # judged against the vendored enum OF ITS DAY, and the 2026-11-16 re-vendoring (to the portal's
    # pinned commit, ``schema/PROVENANCE.md``) widened two enums so they now equal the pinned lists.
    # Without this, a stored ``EPR`` an older build left ineligible stopped being recognised as a
    # list move and was reported as an INVALID bundle instead of a STALE one. Listing a path here only
    # makes :func:`allowed_list_rederivations` re-check it; a value whose stored eligibility already
    # agrees with this build is never reported.
    out |= _ENUMS_WIDENED_BY_THE_2026_11_16_REVENDORING
    return frozenset(out)


#: Paths whose vendored ``enum`` the 2026-11-16 re-vendoring widened (``system.technique`` +8 values,
#: ``context.electrochemistry.cell_type`` + ``not_reported``): an older build's list for them was narrower.
_ENUMS_WIDENED_BY_THE_2026_11_16_REVENDORING = frozenset({"system.technique", "context.electrochemistry.cell_type"})


def allowed_list_rederivations(bundle: Mapping) -> list[dict]:
    """Scientist-confirmed values whose STORED eligibility differs from this build's ONLY because the
    allowed values of their field are now the export target's list (:func:`allowed_values`), not the
    vendored schema's ``enum`` alone: e.g. ``EPR`` for ``system.technique`` (eligible now), or a sample
    form off the portal's list (not eligible now). Same shape as :func:`stale_eligibility`'s entries.
    Cheap — no re-derivation: on those paths eligibility is exactly "confirmed, a value, written, and
    :func:`value_problem` finds nothing"."""
    moved = _list_moved_paths()
    if not moved:
        return []
    writable = _writable_paths()
    decision_of = None
    out = []
    for kind, section, key in (("candidate", "candidates", "candidate_id"), ("missing_value", "missing_values", "value_id")):
        for obj in bundle.get(section) or ():
            path = obj.get("target_field_path")
            if path not in moved or path not in writable or obj.get("value_state") != STATE_SCIENTIST_CONFIRMED:
                continue
            if decision_of is None:
                decision_of = _decisions_by_target(bundle.get("scientist_decisions") or ())
            d = candidate_decision(bundle, obj, decision_of) if kind == "candidate" else decision_of.get((kind, obj[key]))
            value = final_value(obj.get("value") if kind == "candidate" else None, d, obj.get("readings"))
            if value is None:
                continue
            before = bool((obj.get("eligibility_for_official_record") or {}).get("eligible"))
            now = value_problem(path, value) is None
            if before == now:
                continue
            out.append({"kind": kind, "id": obj[key], "target_field_path": path, "run_id": obj.get("run_id"),
                        "value_state": STATE_SCIENTIST_CONFIRMED, "eligible_before": before, "eligible_now": now,
                        "decision_id": (d or {}).get("decision_id"),
                        "reason": (f"this build checks {path} against the list the export is validated against (the "
                                   "portal's pinned vocabulary), not an older build's narrower list: "
                                   + (f"{value!r} is on it, eligible now" if now else
                                      f"{value!r} is not on it, not eligible now — answer the field again with one of "
                                      "its allowed values"))[:600]})
    return out


def _schema_node(path: str) -> Mapping | None:
    node: Any = _vendored_schema()
    for segment in path.split("."):
        if not isinstance(node, Mapping):
            return None
        if segment.endswith("[]"):
            segment = segment[:-2]
            node = (node.get("properties") or {}).get(segment)
            node = node.get("items") if isinstance(node, Mapping) else None
        else:
            node = (node.get("properties") or {}).get(segment)
    return node if isinstance(node, Mapping) else None


_JSON_TYPES = {
    "string": lambda v: isinstance(v, str),
    "number": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool),
    "integer": lambda v: isinstance(v, int) and not isinstance(v, bool),
    "boolean": lambda v: isinstance(v, bool),
    "array": lambda v: isinstance(v, list),
    "object": lambda v: isinstance(v, dict),
    "null": lambda v: v is None,
}


def non_finite_numbers(obj: Any, where: str = "") -> Iterable[tuple[str, float]]:
    """``(json path, value)`` for every NaN / Infinity / -Infinity in ``obj``. Python's ``json``
    reads and writes them as the bare tokens ``NaN`` / ``Infinity``, which are NOT standard JSON:
    a bundle holding one is not portable JSON, and no ISAAC field takes one."""
    if isinstance(obj, float) and not math.isfinite(obj):
        yield where or "(root)", obj
    elif isinstance(obj, Mapping):
        for k, v in obj.items():
            yield from non_finite_numbers(v, f"{where}/{k}" if where else str(k))
    elif isinstance(obj, (list, tuple)):
        for i, v in enumerate(obj):
            yield from non_finite_numbers(v, f"{where}/{i}" if where else str(i))


def non_finite_problem(value: Any) -> str | None:
    """The one wording for a value that is or holds a non-finite number, else ``None``."""
    bad = next(iter(non_finite_numbers(value)), None)
    if bad is None:
        return None
    return (f"{bad[1]!r} is not a finite number: NaN, Infinity and -Infinity are not standard JSON "
            "numbers and no ISAAC field takes one")


#: Sections a bundle only ever appends to (their indices never move): a non-finite number in one is
#: identified by its path. Every other section is derived from them, so its copies follow the source.
APPEND_ONLY_SECTIONS = ("scientist_decisions", "ai_interpretations", "exposures")


def new_non_finite_paths(bundle: Mapping, stored: Mapping | None) -> list[str]:
    """Non-finite numbers ``bundle`` holds that the STORED file did not: what a write would ADD. One in
    an append-only section is new when its path was not non-finite in ``stored``; one elsewhere is new
    when that whole section held none in ``stored`` (a derived copy of an old one may move between
    entries, but cannot appear in a section that had none unless a new source did)."""
    old = {p for p, _ in non_finite_numbers(stored)} if stored is not None else set()
    old_sections = {p.split("/", 1)[0] for p in old}
    out = []
    for path, _ in non_finite_numbers(bundle):
        section = path.split("/", 1)[0]
        if (path not in old) if section in APPEND_ONLY_SECTIONS else (section not in old_sections):
            out.append(path)
    return out


def non_finite_findings(bundle: Mapping) -> list[str]:
    """One line per non-finite number ``bundle`` holds — what `bundle check` NAMES. For a decision's
    value it says whether a later decision on the same target replaced it."""
    decisions = bundle.get("scientist_decisions") or ()
    out = []
    for path, value in non_finite_numbers(bundle):
        line = f"{path} holds {value!r}"
        parts = path.split("/")
        if parts[0] == "scientist_decisions" and len(parts) > 1 and parts[1].isdecimal() and int(parts[1]) < len(decisions):
            d = decisions[int(parts[1])]
            t = d.get("target") or {}
            later = [x.get("decision_id") for x in decisions[int(parts[1]) + 1:] if (x.get("target") or {}) == t]
            line += (f" (decision {d.get('decision_id')} on {t.get('kind')} {t.get('id')}: "
                     + (f"replaced by the later decision {later[-1]})" if later else
                        "still the latest answer, and never eligible — answer that target again)"))
        out.append(line)
    return out


def value_problem(path: str, value: Any) -> str | None:
    """Why ``value`` cannot stand at ``path`` (review L3), or ``None``.

    The ``*_utc`` rule (a zoned ISO instant — a local time with no zone is refused,
    the engine's own ``is_zoned_utc_value``), then the field's :func:`allowed_values` (the list the
    export validates against — the same list every question and form offers) and the vendored
    schema's ``type`` at that path, read at runtime. An open namespace the schema does not
    declare gets no check, and none is invented. FAILS CLOSED: when the vendored schema or the pinned
    vocabulary cannot be read, every value has a problem — nothing is eligible against a list nobody checked.
    """
    from .. import historical_import as hist

    if not hist.is_zoned_utc_value(path, value):
        return f"{path} needs a UTC instant with a zone; {value!r} is not one"
    # NEVER ELIGIBLE, for any field: Python reads `--value NaN --json` (and 1e999) as a float the
    # schema's `number` type check would otherwise accept.
    if (problem := non_finite_problem(value)) is not None:
        return f"{path}: {problem}"
    if not isinstance(_vendored_schema(), Mapping):
        return (f"the vendored official schema could not be read, so {value!r} cannot be checked against "
                f"{path}; nothing is eligible until it can")
    if _pinned_vocabulary() is None:
        return (f"the pinned portal vocabulary could not be read, so {value!r} cannot be checked against "
                f"{path}; nothing is eligible until it can")
    allowed = allowed_values(path)
    if allowed is not None and value not in allowed:
        return f"{value!r} is not one of the schema's allowed values for {path}"
    node = _schema_node(path)
    if node is None:
        return None
    declared = node.get("type")
    types = declared if isinstance(declared, list) else [declared] if isinstance(declared, str) else []
    if types and not any(_JSON_TYPES.get(t, lambda v: True)(value) for t in types):
        return f"{path} must be {' or '.join(types)}; got {type(value).__name__}"
    return None


def off_list_only(path: str | None, value: Any) -> bool:
    """``True`` when :func:`value_problem` refuses ``value`` at ``path`` ONLY because it is not on the field's
    :func:`allowed_values` list: a non-empty string, the field closed by a fixed list, and every other check
    (the ``*_utc`` rule, a finite number, the schema's ``type``, both lists readable) passes. Such an answer
    is a word the vocabulary lacks (1.10.0 keeps it as a vocabulary request); any other refusal is not."""
    if not path or not isinstance(value, str) or not value.strip():
        return False
    allowed = allowed_values(path)
    if allowed is None or value in allowed:
        return False
    problem = value_problem(path, value)
    if problem is None or problem != f"{value!r} is not one of the schema's allowed values for {path}":
        return False
    node = _schema_node(path)
    declared = node.get("type") if isinstance(node, Mapping) else None
    types = declared if isinstance(declared, list) else [declared] if isinstance(declared, str) else []
    if types and "array" in types and isinstance(node.get("items"), Mapping):
        types = [node["items"].get("type")] if isinstance(node["items"].get("type"), str) else []
    return not types or "string" in types


def final_value(base_value: Any, decision: Mapping | None, readings: Sequence | None = None) -> Any:
    """The value a target carries once its decision is applied."""
    if decision is None or decision.get("decision") in NEUTRAL_DECISIONS:
        return base_value
    kind = decision.get("decision")
    if kind == "reject":
        return None
    if kind in ("provide_value", "correct"):
        return decision.get("value")
    if kind == "choose_reading":
        idx = decision.get("chosen_reading_index")
        if isinstance(idx, int) and readings and 0 <= idx < len(readings):
            return readings[idx]
        return decision.get("value")
    return decision.get("value") if decision.get("value") is not None else base_value


_final_value = final_value  # LOCAL-1 name, kept


def candidate_decision(bundle: Mapping, candidate: Mapping, decision_of=None, conflict_ids_of=None) -> Mapping | None:
    """The decision that governs a candidate: the LATER of one naming the candidate and
    one naming its conflict (a person resolving a conflict decides its value).

    ``decision_of`` (:func:`_decisions_by_target`) and ``conflict_ids_of`` (:func:`conflict_ids_by_candidate`),
    when a caller built them once for this bundle, save re-reading the whole decision log and conflict list."""
    if decision_of is None:
        decision_of = _decisions_by_target(bundle.get("scientist_decisions") or ())
    own = decision_of.get(("candidate", candidate["candidate_id"]))
    if conflict_ids_of is None:
        conflict_ids = [c["conflict_id"] for c in bundle["conflicts"] if c.get("candidate_id") == candidate["candidate_id"]]
    else:
        conflict_ids = conflict_ids_of.get(candidate["candidate_id"], ())
    via = [decision_of.get(("conflict", cid)) for cid in conflict_ids]
    options = [d for d in [own, *via] if d is not None]
    if own is not None and len(options) > 1 and any(
            c["conflict_id"] in conflict_ids and c.get("kind") == MACRO_SETPOINT_CONFLICT_KIND
            and decision_of.get(("conflict", c["conflict_id"])) is not None for c in bundle["conflicts"]):
        # r5f M7: THE MACRO CONFLICT'S OWN ANSWER WINS over a bare confirm (or a defer) of the candidate: confirming the
        # file name's reading must not silently undo the scientist's answer to "macro or file name?". Any other later
        # decision on the candidate (a correction with a value, a rejection) is the scientist's new word and governs.
        if (own.get("decision") == "defer" or (own.get("decision") == "confirm" and own.get("value") is None)):
            options = [d for d in options if d is not own]
    if not options:
        return None
    if len(options) == 1:
        return options[0]
    decisions = list(bundle.get("scientist_decisions") or ())
    return max(options, key=lambda d: decisions.index(d) if d in decisions else -1)


def conflict_ids_by_candidate(bundle: Mapping) -> dict[str, list[str]]:
    """``{candidate_id: [conflict_id, ...]}`` in bundle order: the conflicts :func:`candidate_decision` reads."""
    out: dict[str, list[str]] = {}
    for c in bundle["conflicts"]:
        out.setdefault(c.get("candidate_id"), []).append(c["conflict_id"])
    return out


# --- the SSRL XDC scan start time, and the instrument clock's time zone (1.4.0) ---------------
#
# THE RULE (``ssrl_xdc_scan_start_v1``, applied at import by :func:`_xdc_start_candidate`): one
# ``timestamps.acquired_start_utc`` candidate per run the ``ssrl_xdc_v1`` reader found. Each scan's
# line 2 is a LOCAL clock time ("Tue Jul 14 10:23:45 2099") and names no zone; there is no epoch
# line. The run's start is the EARLIEST parsed scan time. A scan whose time did not parse, or whose
# weekday does not fall on its date, is not used (the reader already flagged it).
#
# THE ZONE is a scientist's statement: ``set_clock_time_zone`` on the experiment, the IANA name of
# the time zone the INSTRUMENT CLOCK that wrote the headers was set to. No file states it, and
# nothing here assumes it from where the facility is. Until it is stated the candidate carries no
# value. Once stated, :func:`apply_derivations` converts the local time on every save
# (``local_clock_to_utc_via_confirmed_zone_v1``, zoneinfo, DST-aware); a time the zone makes
# ambiguous (the fall-back hour) or nonexistent (the spring-forward gap) gets NO value.
#
# THE BINDING: ``confirm`` without ``--value`` stores no value, and the composed value is the
# candidate's LIVE value — which a later zone decision changes. So a confirmation records the zone
# and the converted value it was made under (``clock_zone_binding``), and a candidate whose current
# zone or value differs from its binding is NOT eligible until it is confirmed again.

XDC_PROFILE_ID = "ssrl_xdc_v1"
XDC_RUN_SOURCE_TYPE = f"generic:{XDC_PROFILE_ID}"
XDC_START_RULE_ID = "ssrl_xdc_scan_start_v1"
XDC_START_RULE = (
    f"{XDC_START_RULE_ID}: the run's acquisition start is the EARLIEST timestamp written on line 2 of "
    "its SSRL EXAFS Data Collector 2.0 or 4.0 scan files, read as the instrument clock's local time. A scan "
    "whose line-2 time does not parse, or names a weekday its date does not fall on, is not used. The "
    "header names no time zone and states no epoch, so the time becomes a UTC value only under a "
    "time zone a scientist confirms for that clock."
)
XDC_START_STATEMENT_KEY = "acquisition_timestamp"
XDC_START_PATH = "timestamps.acquired_start_utc"
CLOCK_ZONE_DECISION = "set_clock_time_zone"
CLOCK_ZONE_RULE_ID = "local_clock_to_utc_via_confirmed_zone_v1"
#: Normalisation steps on the supporting witness: the literal read as a naive local time, then
#: (with a zone) that local time converted to UTC.
LOCAL_CLOCK_READ_STEP = "read_local_clock"
LOCAL_CLOCK_CONVERT_STEP = "local_clock_to_utc"
CLOCK_ZONE_COMMAND = (
    'isaac bundle decide <bundle_dir> --target experiment --decision set_clock_time_zone '
    '--value <IANA time-zone name> --by "<your name>"'
)
CLOCK_ZONE_QUESTION = "What time zone was the instrument clock that wrote these scan headers set to?"
_XDC_TIME_FORMAT = "%a %b %d %H:%M:%S %Y"
_XDC_UNUSABLE_TIME = {"timestamp_unparsed": "its line-2 time does not parse",
                      "timestamp_weekday_mismatch": "the weekday it names does not fall on its date"}
LOCAL_CLOCK_AWAITING = "awaiting_clock_time_zone"
LOCAL_CLOCK_CONVERTED = "converted"
LOCAL_CLOCK_AMBIGUOUS = "ambiguous_in_zone"
LOCAL_CLOCK_NONEXISTENT = "nonexistent_in_zone"


#: THE COMMENT RULE (``ssrl_xdc_header_comment_v1``, applied at import by :func:`_xdc_comment_candidates`): the
#: comment lines of an ``ssrl_xdc_v1`` scan header (lines 9-12, the free-text lines the reader keeps before
#: ``Weights:``; on the BL4-3 headers seen these are the ``.exp`` COMMENTS2-4 on lines 9-11, and COMMENTS1 is line 8,
#: which there holds the gain and which the reader keeps as ``header_line_8_literal``, unread: ``readers.ssrl_xdc``)
#: are free text a scientist typed at the beamline, e.g. ``0.1 M HClO4, pH 1.3, -0.3 V vs RHE``. What a line states in a PLAIN form
#: (``questions.header_comment_readings``, a whitelist: a whole segment of the line that is one set-point, pH or
#: electrolyte statement, and nothing else in the line that makes it doubtful) becomes ONE candidate per run and field
#: that NEEDS REVIEW: never proposable, never confirmed until a scientist confirms (or corrects) it. A field a line
#: only mentions (``100mM NaClO4 pH1.3 He``, ``eta = 300 mV``) is a candidate with NO value that quotes the line: the
#: scientist states the value. A gas or atmosphere word is not read (no write route).
XDC_COMMENT_RULE_ID = "ssrl_xdc_header_comment_v1"
XDC_COMMENT_RULE = (
    f"{XDC_COMMENT_RULE_ID}: a comment line of the run's SSRL EXAFS Data Collector 2.0 or 4.0 scan headers (lines 9-12, the "
    "free text before Weights:; line 8, the experiment file's COMMENTS1, is not read) that writes an electrolyte and its concentration, a pH, or a potential (and its "
    "scale) in a plain form is read into a candidate that NEEDS REVIEW; a line that only mentions one gives a "
    "candidate with no value that quotes the line. A slit size written with its axis letters (1v x 3H mm) is no "
    "potential: no value is read from a line that writes one. The line is free text, so the value is never proposed "
    "or confirmed until a scientist confirms or corrects it."
)
XDC_COMMENT_LINES = range(9, 13)
#: the reader's key for those lines (line 8, ``header_line_8_literal``: COMMENTS1, the gain on the BL4-3 headers seen,
#: is never read)
XDC_COMMENT_STATEMENT_KEY = "free_text"
#: statement key per field (each a grouping CONDITION key: a different value is a different record)
XDC_COMMENT_KEYS: Mapping[str, str] = {
    "context.electrochemistry.electrolyte.name": "scan_header_electrolyte",
    "context.electrochemistry.electrolyte.concentration_M": "scan_header_electrolyte_concentration",
    "context.electrochemistry.pH": "scan_header_ph",
    "context.electrochemistry.potential_setpoint_V": "scan_header_potential",
    "context.electrochemistry.potential_scale": "scan_header_potential_scale",
}
XDC_COMMENT_REASON = (
    "Read by a pattern from a free-text comment line of the scan header (written at the beamline, not a field "
    "the instrument fills in). A scientist confirms it, or corrects it, before any record carries it."
)


#: c16-r M1: ``counts`` key — the XDC runs whose comment lines were NOT read into candidates, because their readings
#: would have passed :data:`MAX_CANDIDATES` (absent when every run was read).
HEADER_COMMENT_RUNS_NOT_READ = "header_comment_runs_not_read"


def header_comment_runs_not_read_text(n: int) -> str:
    """The summary's line for :data:`HEADER_COMMENT_RUNS_NOT_READ`."""
    return (f"{n} SSRL XDC run(s) had their scan-header comment lines NOT read into values (rule {XDC_COMMENT_RULE_ID}): "
            f"reading them would pass the bound of {MAX_CANDIDATES} candidates. Their lines are kept as context; ask the "
            "scientist for the electrolyte, pH and potential of those runs as for any missing value.")


def is_header_comment_candidate(candidate: Mapping) -> bool:
    """A candidate of :data:`XDC_COMMENT_RULE_ID` (a value read from a scan-header comment line)."""
    return _rule_id(candidate.get("rule")) == XDC_COMMENT_RULE_ID


def is_xdc_comment_line(key: Any, locator: Any) -> bool:
    """Whether a scan-header statement (its reader ``key``, its ``line:N`` locator) is one of the comment lines
    :data:`XDC_COMMENT_RULE_ID` reads (:data:`XDC_COMMENT_LINES`). ONE test for the rule and for every reading of
    the same lines (``template.header_potential_readings``), so the two never read different lines."""
    loc = str(locator or "")
    if key != XDC_COMMENT_STATEMENT_KEY or not loc.startswith("line:"):
        return False
    try:
        return int(loc.split(":", 1)[1]) in XDC_COMMENT_LINES
    except ValueError:
        return False


#: why a comment line's value-less set-point candidate targets no field once the run's NAME offers the set-point
SETPOINT_IN_NAME_REASON = (
    "The comment line mentions a potential in no form the reader takes a value from, and the file name of the same run "
    "states the set-point (see that suggestion, where this line is shown too): this line no longer asks for it.")


def _xdc_comment_candidates(g, run_scans: Sequence[Mapping], run_id: str, first_n: int, sid_of: Mapping,
                            writable, *, stale: Sequence[Mapping] | None = None,
                            setpoint_withheld: str | None = None, setpoint_in_name: bool = False) -> list[dict]:
    """The :data:`XDC_COMMENT_RULE_ID` candidates of ONE ``ssrl_xdc_v1`` run (ids ``cand-<first_n>`` on), one per
    field its scans' comment lines state, in :data:`XDC_COMMENT_KEYS` order. Every scan stating it is evidence;
    scans that state DIFFERENT values give a candidate with no value (it says which). Built through the engine's
    own candidate type and :func:`_candidate_record`, so its shape is every other candidate's.

    ``stale`` (``suggestions.stale_comment_flags``): the run's comment lines flagged as possibly left over from an
    earlier run. A potential (set-point, scale) read ONLY from such lines is not offered: the candidate has no value
    and says why, also when the line was one the rule reads no value from anyway. Every other field is read as before.


    ``setpoint_withheld`` (``suggestions.comment_differs_reason``): the run's NAME writes another potential than its
    comment line, so the line's set-point is not offered either; the reason names both and the scientist says which.
    ``setpoint_in_name`` (``suggestions.name_setpoint_value``): the run's name offers the set-point, so a comment line
    that only MENTIONS a potential (no value read from it) no longer asks for the same number: its candidate keeps its
    id but targets no field (:data:`SETPOINT_IN_NAME_REASON`), and the line is evidence on the name's candidate."""
    from .. import historical_import as hist
    from . import suggestions as _suggest
    from .questions import header_comment_readings, header_unread_text

    scans = {sc.get("relative_path") for sc in run_scans}
    found: dict[str, list[tuple]] = {}
    for st in g.statements:
        rel, loc = st.get("source_relative_path"), str(st.get("locator") or "")
        if rel not in scans or not is_xdc_comment_line(st.get("key"), loc) or not isinstance(st.get("literal"), str):
            continue
        for reading in header_comment_readings(st["literal"]):
            found.setdefault(reading["path"], []).append((st.get("scan_index"), rel, loc, st["literal"], reading))
    out: list[dict] = []
    for path, key in XDC_COMMENT_KEYS.items():
        hits = sorted(found.get(path) or (), key=lambda h: (h[0] is None, h[0] or 0, h[2]))
        if not hits:
            continue
        values = list(dict.fromkeys(json.dumps(h[4]["value"]) for h in hits))
        value = hits[0][4]["value"] if len(values) == 1 and not any(h[4].get("ambiguous") for h in hits) else None
        # whatever the line parsed to: a line the rule reads no value from is flagged too (its reason said nothing)
        left_over = (_suggest.stale_comment_reason(stale, [h[3] for h in hits])
                     if stale and path in _suggest.STALE_FIELDS else None)
        if left_over is not None:
            value = None
        withheld = setpoint_withheld if path == SETPOINT_FIELD else None
        if withheld is not None:
            value = None
        # the name's candidate holds the set-point: this value-less one stays (its id stands) as evidence only
        named = path == SETPOINT_FIELD and value is None and setpoint_in_name and left_over is None and withheld is None
        bundle_cid = f"cand-{first_n + len(out):04d}"
        evidence = []
        for index, rel, loc, literal, reading in hits[:MAX_EVIDENCE_PER_CANDIDATE]:
            evidence.append({
                "evidence_id": f"{bundle_cid}.e{len(evidence) + 1:03d}",
                "source_id": sid_of.get(rel),
                "relative_path": _safe_relative(rel) if rel in sid_of else None,
                "locator_kind": "source_file" if rel in sid_of else "described",
                "locator": loc,
                "statement_key": key,
                "literal_value": reading["literal"],
                "method": "deterministic_parser",
                "method_id": XDC_COMMENT_RULE_ID,
                "relation": "supports" if value is not None and len(evidence) == 0 else "context",
                "reading_index": None,
                "normalization": [{"step": "normalize", "rule_id": XDC_COMMENT_RULE_ID, "from": reading["literal"],
                                   "to": reading["value"], "unit": reading["unit"]}],
            })
        ambiguous = [h for h in hits if h[4].get("ambiguous")]
        if left_over is not None and ambiguous:  # a stale line's own reason names both potentials already
            _i, a_rel, a_loc, a_line, _reading = ambiguous[0]
            said = header_unread_text(path, a_line, a_loc, a_rel)
            reason = f"{left_over} As before: {said}."
        elif left_over is not None:
            reason = left_over
        elif withheld is not None:
            reason = withheld
        elif named:
            reason = SETPOINT_IN_NAME_REASON
        elif ambiguous:
            # r1d: the line mentions the field in no form the whitelist reads: it is quoted, and the scientist says
            _i, a_rel, a_loc, a_line, _reading = ambiguous[0]
            said = header_unread_text(path, a_line, a_loc, a_rel)
            reason = f"{said[:1].upper()}{said[1:]}."
        elif value is None:
            reason = ("The scans' comment lines state different values ("
                      + "; ".join(dict.fromkeys(h[4]["literal"] for h in hits[:4])) + "): a scientist says which is right.")
        else:
            reason = XDC_COMMENT_REASON
        engine = hist.SemanticCandidate(
            candidate_id=f"{g.run_key}::{XDC_COMMENT_RULE_ID}::{key}",
            kind=hist.CANDIDATE_KIND_FIELD,
            determinism=hist.DETERMINISM_DETERMINISTIC,
            rule=XDC_COMMENT_RULE,
            supporting_source_ids=tuple(dict.fromkeys(h[1] for h in hits)),
            target_field_path=None if named else path,
            proposed_value=value,
            not_proposable_reason=reason,
            supporting_statement_total=len(hits),
            distinct_sources=len({h[1] for h in hits}),
        )
        out.append(_candidate_record(engine, bundle_cid=bundle_cid, run_id=run_id, key=key, evidence=evidence,
                                     total=len(hits), writable=writable))
    return out


def scanned_edge_evidence(xdc_runs: Sequence[tuple], runs_by_id: Mapping[str, Mapping], sid_of: Mapping) -> list[dict]:
    """``experiment.element_evidence`` entries of ``suggestions.SCANNED_EDGE_RULE_ID``: ONE per SSRL XDC run whose
    scans that name an edge all name the same one (role ``scanned_range``, with the run's ``run_key`` and its first
    such scan as the place)."""
    from . import suggestions as _suggest

    out = []
    for run_id, g, run_scans in xdc_runs:
        named = [(sc, e) for sc in g.scans if (e := _suggest.scanned_edge(sc.get("energy_check"))) is not None
                 and sc.get("relative_path") in {s.get("relative_path") for s in run_scans}]
        pairs = {(e["element"], e["edge"]) for _, e in named}
        if len(pairs) != 1 or run_id not in runs_by_id:
            continue
        sc, e = named[0]
        rows = (sc.get("energy_check") or {}).get("finest_window_rows") or [None, None]
        out.append({
            "element": e["element"], "edge": e["edge"], "source_path": sc["relative_path"],
            "source_id": sid_of.get(sc["relative_path"]), "run_key": runs_by_id[run_id]["run_key"],
            "locator": f"'Requested Energy' column, data rows {rows[0]}..{rows[1]}",
            "literal": (f"finest steps ({e['step_eV']:g} eV) from {e['window_eV'][0]:g} to {e['window_eV'][1]:g} eV, "
                        f"inside a scan from {e['range_eV'][0]:g} to {e['range_eV'][1]:g} eV"),
            "role": _suggest.SCANNED_EDGE_ROLE, "scans_naming_it": len(named),
            "rule": (f"{_suggest.SCANNED_EDGE_RULE_ID}: the finest-step window of the scan's energy grid brackets the "
                     f"{e['element']} {e['edge']} edge ({e['energy_eV']:g} eV, readers.xray_tables), with a pre-edge "
                     "and a post-edge region around it. A suggestion for the scientist to confirm, never a value."),
        })
    return out


def _awaiting_zone_reason() -> str:
    return (
        "The scan header writes a local clock time, names no time zone and states no epoch, so it is "
        "not a UTC value and no zone is assumed. It becomes a UTC value only after a scientist "
        "confirms the time zone the instrument clock that wrote these headers was set to: "
        f"{CLOCK_ZONE_COMMAND}"
    )


_OFFSET_SHAPE = re.compile(r"[+-]\s*\d|^\d|^(?:UTC|GMT|UT)\s*[+-]", re.IGNORECASE)


def clock_zone_problem(value: Any) -> str | None:
    """Why ``value`` cannot be the instrument clock's time zone, or ``None``. THE ONE RULE both
    ``decide`` and the validator apply. ACCEPTED: ``UTC``, and any Area/Location name ``zoneinfo``
    knows — canonical names and the IANA links that keep that form (``US/Pacific``,
    ``Asia/Calcutta``) alike. REFUSED, never mapped: a non-string or empty value; a fixed offset
    (``-08:00``, ``UTC-8``, ``Etc/GMT+8``: it cannot say whether daylight saving applied on a scan's
    date); a name with no Area/Location form (an abbreviation such as ``PST`` or ``EST``, or a
    one-word name such as ``Japan``); another fixed ``Etc/`` zone; and a name ``zoneinfo`` does not know."""
    from zoneinfo import available_timezones

    if not isinstance(value, str) or not value.strip():
        return "set_clock_time_zone needs --value: the IANA time-zone name the instrument clock was set to, as text"
    if value == "UTC":
        return None
    if _OFFSET_SHAPE.search(value):
        return (f"{value!r} is a fixed UTC offset, not a time zone: an offset cannot say whether daylight "
                "saving time applied on each scan's date. Give the IANA name (Area/Location) of the zone "
                "the instrument clock was set to")
    if "/" not in value:
        return (f"{value!r} has no Area/Location form: an abbreviation (PST, EST, ...) or a one-word name is "
                "refused, because it does not reliably say which region's daylight-saving rules applied. Give the "
                "Area/Location name the instrument clock was set to (an IANA link such as US/Pacific is accepted), "
                "or UTC")
    if value.startswith("Etc/"):
        return f"{value!r} is a fixed zone under Etc/; give UTC or the Area/Location name the instrument clock was set to"
    if value not in available_timezones():
        return f"{value!r} is not a time-zone name this build's time-zone database (zoneinfo) knows"
    return None


def clock_zone_decision(bundle: Mapping) -> Mapping | None:
    """The LATEST ``set_clock_time_zone`` decision (earlier ones are kept and superseded), or ``None``."""
    found = None
    for d in bundle.get("scientist_decisions") or ():
        if isinstance(d, Mapping) and d.get("decision") == CLOCK_ZONE_DECISION:
            found = d
    return found


def is_local_clock_start(candidate: Mapping) -> bool:
    """A start-time candidate of :data:`XDC_START_RULE_ID` (its value waits on the clock's zone)."""
    return _rule_id(candidate.get("rule")) == XDC_START_RULE_ID and candidate.get("target_field_path") == XDC_START_PATH


def local_clock_to_utc(local_iso: str, zone: str) -> tuple[str, str | None]:
    """``(status, utc)`` for a naive local time in ``zone`` (rule :data:`CLOCK_ZONE_RULE_ID`).
    ``status`` is :data:`LOCAL_CLOCK_CONVERTED` with ``YYYY-MM-DDTHH:MM:SSZ``, or
    :data:`LOCAL_CLOCK_AMBIGUOUS` (both offsets valid: the fall-back fold) /
    :data:`LOCAL_CLOCK_NONEXISTENT` (the spring-forward gap) with ``None``. Never fold=0 silently."""
    from datetime import datetime, timezone
    from zoneinfo import ZoneInfo

    tz = ZoneInfo(zone)
    naive = datetime.fromisoformat(local_iso)
    first, second = naive.replace(tzinfo=tz, fold=0), naive.replace(tzinfo=tz, fold=1)
    if first.utcoffset() != second.utcoffset():
        back = first.astimezone(timezone.utc).astimezone(tz).replace(tzinfo=None)
        return (LOCAL_CLOCK_AMBIGUOUS if back == naive else LOCAL_CLOCK_NONEXISTENT), None
    return LOCAL_CLOCK_CONVERTED, first.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _local_clock_witness(candidate: Mapping) -> Mapping | None:
    return next((e for e in candidate.get("evidence") or () if e.get("relation") == "supports"
                 and e.get("method") == "deterministic_parser"), None)


def read_xdc_literal(literal: Any) -> str | None:
    """The naive local time an XDC line-2 literal states, as ISO, by the READER'S OWN rule (format
    ``Www Mmm dd hh:mm:ss yyyy`` and the weekday must fall on the date), or ``None``."""
    from datetime import datetime

    if not isinstance(literal, str):
        return None
    try:
        parsed = datetime.strptime(literal, _XDC_TIME_FORMAT)
    except ValueError:
        return None
    return parsed.isoformat() if parsed.strftime("%a") == literal[:3] else None


def local_clock_witness_problems(candidate: Mapping) -> list[str]:
    """What is wrong with a start-time candidate's witnesses, re-read from their LITERALS (never
    from a stored local time): each parser witness's literal must read under the reader's rule and
    its ``read_local_clock`` step must say exactly that; exactly one witness ``supports``, and it is
    the EARLIEST (ties: the lower scan index, i.e. the earlier witness — they are in scan order)."""
    cid = candidate.get("candidate_id")
    problems: list[str] = []
    parsed: list[tuple[str, int, Mapping]] = []
    witnesses = [e for e in candidate.get("evidence") or () if e.get("method") == "deterministic_parser"]
    for i, e in enumerate(witnesses):
        iso = read_xdc_literal(e.get("literal_value"))
        read = [n for n in e.get("normalization") or () if n.get("step") == LOCAL_CLOCK_READ_STEP]
        if iso is None:
            problems.append(f"{cid} witness {e.get('evidence_id')} literal {e.get('literal_value')!r} is not a usable line-2 time")
            continue
        if len(read) != 1 or read[0].get("from") != e.get("literal_value") or read[0].get("to") != iso or read[0].get("rule_id") != XDC_START_RULE_ID:
            problems.append(f"{cid} witness {e.get('evidence_id')} {LOCAL_CLOCK_READ_STEP} step does not say what its literal reads ({iso})")
        if e.get("relation") not in ("supports", "context"):
            problems.append(f"{cid} witness {e.get('evidence_id')} relation {e.get('relation')!r} is neither supports nor context")
        parsed.append((iso, i, e))
    supports = [e for e in witnesses if e.get("relation") == "supports"]
    if len(supports) != 1:
        problems.append(f"{cid} has {len(supports)} supporting witnesses; exactly one (the earliest scan) supports the start")
    elif parsed and min(parsed, key=lambda t: (t[0], t[1]))[2] is not supports[0]:
        problems.append(f"{cid} supporting witness {supports[0].get('evidence_id')} is not the earliest scan time")
    return problems


#: Why a start-time candidate is not proposable to the WEBSITE once converted: true of every status.
NOT_PROPOSABLE_TO_WEBSITE = (
    "Not proposable to the website: its UTC value rests on a scientist's statement of the instrument "
    "clock's time zone (set_clock_time_zone), and the website's proposal route has no clock-zone "
    "decision to carry, so the value would travel without the evidence it rests on. It is decided "
    "in this local import instead."
)


def local_clock_start(candidate: Mapping, zone_decision: Mapping | None) -> dict:
    """What a start-time candidate derives to under ``zone_decision``: ``status``, ``value``, the
    zone and its decision id, the witness's literal and local time (RE-READ from the literal, never
    taken from a stored step), why it is not proposable (``reason`` / ``summary``) and what the
    conversion did (``explanation``). Pure: reads the candidate's own witness, writes nothing."""
    witness = _local_clock_witness(candidate)
    literal = (witness or {}).get("literal_value")
    local_iso = read_xdc_literal(literal)
    zone = zone_decision.get("value") if zone_decision is not None else None
    out = {"status": LOCAL_CLOCK_AWAITING, "value": None, "zone": None, "zone_decision_id": None,
           "literal": literal, "local_time": local_iso,
           "reason": _awaiting_zone_reason(),
           "summary": ("This time names no time zone, so it is not a UTC value. It becomes one only after "
                       "you confirm the instrument clock's time zone (set_clock_time_zone)."),
           "explanation": ("Waiting on the instrument clock's time zone: no file states it, and none is "
                           "assumed.")}
    if zone_decision is None or local_iso is None or clock_zone_problem(zone) is not None:
        return out
    out["zone"], out["zone_decision_id"] = zone, zone_decision.get("decision_id")
    status, utc = local_clock_to_utc(local_iso, zone)
    out["status"], out["value"] = status, utc
    who = f"{zone} ({zone_decision.get('decision_id')})"
    if status == LOCAL_CLOCK_CONVERTED:
        out["reason"] = NOT_PROPOSABLE_TO_WEBSITE
        out["summary"] = ("Not sent to the website: this UTC value rests on the clock time zone a scientist "
                          "stated here, which the website cannot carry.")
        out["explanation"] = (f"The scan header writes the local clock time {literal!r} and names no zone. It was "
                              f"converted to {utc} under the instrument clock's time zone a scientist confirmed, "
                              f"{who}, by rule {CLOCK_ZONE_RULE_ID}. Confirm it, or correct it.")
    elif status == LOCAL_CLOCK_AMBIGUOUS:
        out["reason"] = (f"AMBIGUOUS: the scan header's local clock time {literal!r} happens twice in {who} "
                         "(the daylight-saving fall-back hour), so it is two different UTC instants and none "
                         "is chosen; there is no value to propose. Give the UTC start with correct --value "
                         "YYYY-MM-DDTHH:MM:SSZ.")
        out["summary"] = ("This local time happens twice in the confirmed zone (the fall-back hour); no UTC "
                          "value is chosen. Give it with correct.")
        out["explanation"] = out["reason"]
    else:
        out["reason"] = (f"NONEXISTENT: the scan header's local clock time {literal!r} does not exist in {who} "
                         "(it falls in the daylight-saving spring-forward gap), so no UTC value is given and "
                         "there is none to propose. Check the zone, or give the UTC start with correct --value "
                         "YYYY-MM-DDTHH:MM:SSZ.")
        out["summary"] = ("This local time does not exist in the confirmed zone (the spring-forward gap); no "
                          "UTC value is given. Check the zone, or give it with correct.")
        out["explanation"] = out["reason"]
    return out


def _derive_local_clock_starts(bundle: dict) -> None:
    """Re-derive every start-time candidate's value, conversion step, reasons and ``local_clock``
    block from its witness and the LATEST zone decision. Idempotent; part of :func:`apply_derivations`."""
    zone_d = clock_zone_decision(bundle)
    for c in bundle.get("candidates") or ():
        if not is_local_clock_start(c):
            continue
        got = local_clock_start(c, zone_d)
        c["value"] = got["value"]
        witness = _local_clock_witness(c)
        if witness is not None:
            steps = [n for n in witness["normalization"] if n.get("step") != LOCAL_CLOCK_CONVERT_STEP]
            if got["status"] == LOCAL_CLOCK_CONVERTED:
                steps.append({"step": LOCAL_CLOCK_CONVERT_STEP, "rule_id": CLOCK_ZONE_RULE_ID, "from": got["local_time"],
                              "to": got["value"], "unit": None, "zone": got["zone"],
                              "zone_decision_id": got["zone_decision_id"]})
            witness["normalization"] = steps
        sb = c["state_basis"]
        sb["not_proposable_reason"], sb["not_proposable_summary"] = got["reason"], got["summary"]
        block = dict(c.get("local_clock") or {})
        block.update({"status": got["status"], "zone": got["zone"], "zone_decision_id": got["zone_decision_id"],
                      "local_time": got["local_time"], "literal": got["literal"], "explanation": got["explanation"]})
        c["local_clock"] = block


def local_clock_binding_problem(candidate: Mapping, decision: Mapping | None, zone_decision: Mapping | None) -> str | None:
    """Why a CONFIRMED start-time candidate may not carry its value, or ``None``. A ``correct``
    states its own UTC value and needs no binding; a ``confirm`` carries the candidate's live value,
    so it must have been made under the zone and the converted value that hold now."""
    if decision is None or decision.get("decision") != "confirm":
        return None
    binding = decision.get("clock_zone_binding")
    cid = candidate.get("candidate_id")
    again = f'isaac bundle decide <bundle_dir> --target {cid} --decision confirm --by "<your name>"'
    if not isinstance(binding, Mapping):
        return ("Confirmed, but not under a confirmed instrument-clock time zone, so the confirmation is not "
                f"bound to a converted value. Confirm it again once the zone is set: {again}")
    if decision.get("value") is not None and decision.get("value") != binding.get("value"):
        return ("Confirmed with a value of its own, which is not the value the instrument clock's time zone gives; "
                "a value a scientist supplies is a correction: isaac bundle decide <bundle_dir> --target "
                f"{cid} --decision correct --value YYYY-MM-DDTHH:MM:SSZ --by \"<your name>\"")
    zone_now = zone_decision.get("value") if zone_decision is not None else None
    if binding.get("zone") != zone_now or binding.get("value") != candidate.get("value"):
        return (f"Confirmed under the instrument clock's time zone {binding.get('zone')} "
                f"({binding.get('zone_decision_id')}) as {binding.get('value')}, but the clock time zone changed "
                f"after it was confirmed: it is now {zone_now} ({(zone_decision or {}).get('decision_id')}), "
                + (f"giving {candidate.get('value')}. Confirm it again: {again}" if candidate.get("value") is not None else
                   "under which its local time is not a single instant (ambiguous or nonexistent), so there is nothing "
                   "to confirm. Correct it with the UTC start: isaac bundle decide <bundle_dir> --target "
                   f"{cid} --decision correct --value YYYY-MM-DDTHH:MM:SSZ --by \"<your name>\""))
    return None


# --- the clock's offset from a SPEC #E / #D pair (1.16.0; audit of 18 Nov 2026, rule 4) ------------------------------

#: A SPEC header writes the file's creation instant twice: ``#E <unix epoch>`` (UTC by definition) and, on the next
#: line, ``#D <local wall time>``. Their difference is the offset of the clock that wrote it. Where every pair of the
#: import gives an offset one IANA zone has at that instant (its daylight-saving change included), and the SPEC
#: headers name the facility (``acquisition_system.fingerprint``), the facility's zone is SUGGESTED for the clock-zone
#: question, with the pairs as evidence. Never applied: the scientist confirms it. Pairs that fit no zone, or no
#: facility, suggest nothing and the question asks as before.
CLOCK_OFFSET_RULE_ID = "isaac.suggest.clock_zone_from_epoch_pair.v1"
#: The zone of a facility the SPEC fingerprint names (``ACQUISITION_FINGERPRINTS``): a fact about the facility,
#: offered only when the files' own offsets agree with it
FACILITY_ZONES: Mapping[str, str] = {"SSRL": "America/Los_Angeles"}
_EPOCH_LOCATOR = re.compile(r"^line (\d+) header #E$")
_FILE_D_LOCATOR = re.compile(r"^line (\d+) header #D$")


def spec_clock_pairs(bundle: Mapping) -> list[dict]:
    """Every run's ``#E`` / ``#D`` pair (``#D`` on the line after ``#E`` of the same file): ``{run_id, relative_path,
    epoch_literal, epoch_locator, utc, local_literal, local_locator, offset_minutes}``, the offset rounded to 15 min.
    A ``#D`` that does not parse gives no pair."""
    from datetime import datetime, timezone

    epochs: dict[tuple, dict] = {}
    locals_: dict[tuple, dict] = {}
    for c in bundle.get("candidates") or ():
        for e in c.get("evidence") or ():
            loc, rel = str(e.get("locator") or ""), e.get("relative_path")
            if c.get("statement_key") == "acquisition_epoch" and (m := _EPOCH_LOCATOR.match(loc)):
                epochs.setdefault((c.get("run_id"), rel), {"line": int(m.group(1)), "e": e})
            elif c.get("statement_key") == "acquisition_timestamp" and (m := _FILE_D_LOCATOR.match(loc)):
                locals_.setdefault((c.get("run_id"), rel, int(m.group(1))), e)
    out = []
    for (run_id, rel), got in sorted(epochs.items(), key=lambda kv: (str(kv[0][0]), str(kv[0][1]))):
        d = locals_.get((run_id, rel, got["line"] + 1))
        try:
            epoch = float(str(got["e"].get("literal_value")).strip())
            utc = datetime.fromtimestamp(epoch, tz=timezone.utc)
            local = datetime.strptime(" ".join(str(d.get("literal_value")).split()), _XDC_TIME_FORMAT) if d else None
        except (TypeError, ValueError, OverflowError, OSError):
            continue
        if local is None:
            continue
        minutes = round((local - utc.replace(tzinfo=None)).total_seconds() / 900) * 15
        out.append({"run_id": run_id, "relative_path": rel, "epoch_literal": f"#E {got['e'].get('literal_value')}",
                    "epoch_locator": got["e"].get("locator"), "utc": utc.isoformat(),
                    "local_literal": f"#D {d.get('literal_value')}", "local_locator": d.get("locator"),
                    "offset_minutes": minutes})
    return out


def _zone_fits(zone: str, pairs: Sequence[Mapping]) -> bool:
    from datetime import datetime
    from zoneinfo import ZoneInfo

    z = ZoneInfo(zone)
    return all(datetime.fromisoformat(p["utc"]).astimezone(z).utcoffset().total_seconds() / 60 == p["offset_minutes"]
               for p in pairs)


def clock_zone_suggestion(bundle: Mapping, waiting: Sequence[Mapping] = ()) -> dict | None:
    """:data:`CLOCK_OFFSET_RULE_ID`: ``{value, offsets, pairs, facility, reason}`` (``value`` ``None`` when nothing is
    offered), or ``None`` when the import holds no ``#E`` / ``#D`` pair. ``waiting``: the start-time candidates the
    clock-zone question waits on. A zone is offered only when the pairs come from the SAME acquisition system (run
    source type) as those (review of PR 346, I4): one computer's clock is not another's, so otherwise the pairs are
    shown as a labelled hint and nothing is suggested."""
    pairs = spec_clock_pairs(bundle)
    if not pairs:
        return None
    type_of = {r["run_id"]: r.get("source_type") for r in bundle.get("runs") or ()}
    pair_systems = {type_of.get(p["run_id"]) for p in pairs}
    waiting_systems = {type_of.get(c.get("run_id")) for c in waiting}
    same_system = not waiting_systems or bool(pair_systems & waiting_systems)
    offsets = sorted({p["offset_minutes"] for p in pairs})
    said = ", ".join(f"{m / 60:+g} h" for m in offsets)
    example = pairs[0]
    seen = (f"{len(pairs)} SPEC file(s) write their creation instant both as UTC and as local clock time (e.g. "
            f"{example['epoch_literal']!r} and {example['local_literal']!r} in {example['relative_path']}, "
            f"{example['epoch_locator']} and {example['local_locator']}): the clock ran at {said} from UTC")
    fp = (bundle.get("experiment") or {}).get("acquisition_system", {}).get("fingerprint") or {}
    facilities = sorted({m.get("facility") for m in fp.get("matches") or () if m.get("facility")})
    zone = FACILITY_ZONES.get(facilities[0]) if len(facilities) == 1 else None
    value = zone if zone is not None and _zone_fits(zone, pairs) and same_system else None
    if not same_system:
        reason = (f"{seen}. Those are the SPEC computer's clock; the start times waiting on this answer were written by "
                  "another instrument's clock, which may differ, so no zone is suggested from them.")
    elif value is not None:
        reason = (f"{seen}, which is exactly {value} on each of those dates (daylight saving included), and the SPEC "
                  f"headers name {facilities[0]} (the beamline fingerprint). Suggested, not applied: confirm it, or "
                  "give the zone the clock was set to.")
    elif zone is not None:
        reason = (f"{seen}, which {zone} (the zone of {facilities[0]}, which the SPEC headers name) does not give on "
                  "every one of those dates, so no zone is suggested.")
    else:
        reason = f"{seen}; the SPEC headers name no single facility, so no zone is suggested."
    return {"rule_id": CLOCK_OFFSET_RULE_ID, "value": value, "offsets_minutes": offsets, "pairs": pairs[:5],
            "pairs_total": len(pairs), "facility": facilities[0] if len(facilities) == 1 else None, "reason": reason}


def clock_zone_question(bundle: Mapping) -> dict | None:
    """THE ONE beamtime-scope question about the instrument clock's zone, or ``None`` when no
    start-time candidate waits on it or a ``set_clock_time_zone`` decision exists. It states how
    many runs the answer unblocks, ONE example literal with its file, that no file states a zone,
    and the exact command. It never guesses a zone from where the facility is (CLAUDE.md §5); 1.16.0
    (:data:`CLOCK_OFFSET_RULE_ID`): where the import's own SPEC ``#E`` / ``#D`` pairs give the clock's offset and
    it is the named facility's zone on every date, that zone is SUGGESTED (``suggestion``), with the pairs as
    evidence, never applied."""
    if clock_zone_decision(bundle) is not None:
        return None
    waiting = [c for c in bundle.get("candidates") or () if is_local_clock_start(c)]
    if not waiting:
        return None
    runs = sorted({c["run_id"] for c in waiting if c.get("run_id")})
    example = _local_clock_witness(waiting[0]) or {}
    where = example.get("relative_path") or "(unlocated)"
    text = (
        f"{len(runs)} run(s) state their start only in the instrument clock's local time, e.g. "
        f"{example.get('literal_value')!r} in {where} ({example.get('locator')}). No file in this import "
        "states the clock's time zone, and none is assumed, so these start times stay out of the record. "
        f"{CLOCK_ZONE_QUESTION} Give its IANA name (Area/Location, or UTC; not an offset or an "
        "abbreviation). Answering converts these start times to UTC (where the zone gives exactly one instant) "
        f"for you to confirm: "
        f"{CLOCK_ZONE_COMMAND}"
    )
    suggestion = clock_zone_suggestion(bundle, waiting)
    if suggestion is not None:
        text += f" {suggestion['reason']}"
        if suggestion["value"] is not None:
            text += (" To confirm it: isaac bundle decide <bundle_dir> --target experiment --decision "
                     f'set_clock_time_zone --value {suggestion["value"]} --by "<your name>"')
    return {"text": text, "run_ids": runs, "candidate_ids": [c["candidate_id"] for c in waiting],
            "example": {"literal": example.get("literal_value"), "relative_path": example.get("relative_path"),
                        "source_id": example.get("source_id"), "locator": example.get("locator")},
            "suggestion": suggestion}


def local_clock_reconfirm(bundle: Mapping) -> list[dict]:
    """Start-time candidates a scientist CONFIRMED whose confirmation no longer counts (the binding
    check of :func:`local_clock_binding_problem`, e.g. the clock zone changed after it was given):
    ``[{candidate_id, run_id, reason}]``. Read from ``bundle`` as derived; writes nothing."""
    zone_d = clock_zone_decision(bundle)
    decision_of = _decisions_by_target(bundle.get("scientist_decisions") or ())
    out = []
    for c in bundle.get("candidates") or ():
        if not is_local_clock_start(c) or c.get("value_state") != STATE_SCIENTIST_CONFIRMED:
            continue
        problem = local_clock_binding_problem(c, candidate_decision(bundle, c, decision_of), zone_d)
        if problem is not None:
            out.append({"candidate_id": c["candidate_id"], "run_id": c.get("run_id"), "reason": problem})
    return out


def clock_zone_status(bundle: Mapping) -> dict | None:
    """The recorded instrument-clock zone and what hangs on it, for ``summary.md`` and ``decide``:
    ``None`` when the bundle has no start-time candidate and no zone decision."""
    zone_d = clock_zone_decision(bundle)
    starts = [c for c in bundle.get("candidates") or () if is_local_clock_start(c)]
    if zone_d is None and not starts:
        return None
    stale = local_clock_reconfirm(bundle)
    return {
        "zone": zone_d.get("value") if zone_d else None,
        "zone_decision_id": zone_d.get("decision_id") if zone_d else None,
        "start_time_candidates": len(starts),
        "confirmations_no_longer_counting": len(stale),
        "candidate_ids_to_confirm_again": [x["candidate_id"] for x in stale],
    }


def local_clock_binding(candidate: Mapping, zone_decision: Mapping) -> dict:
    """The ``clock_zone_binding`` a confirmation of a start-time candidate records."""
    got = local_clock_start(candidate, zone_decision)
    return {"zone": got["zone"], "zone_decision_id": got["zone_decision_id"], "value": got["value"],
            "rule_id": CLOCK_ZONE_RULE_ID}


def _xdc_start_candidate(g, run_scans: Sequence[Mapping], run_id: str, bundle_cid: str, sid_of: Mapping, writable) -> tuple[dict, dict | None] | None:
    """``(candidate, order_anomaly or None)`` for ONE ``ssrl_xdc_v1`` run, or ``None`` when no scan
    has a usable line-2 time. Built through the engine's own candidate type and
    :func:`_candidate_record`, so its shape is every other candidate's."""
    from .. import historical_import as hist

    unusable: dict[str, str] = {}
    for a in g.anomalies:
        if a.get("kind") in _XDC_UNUSABLE_TIME and a.get("locator") == "line:2":
            unusable.setdefault(a.get("source_relative_path"), _XDC_UNUSABLE_TIME[a["kind"]])
    used, excluded = [], []
    for sc in run_scans:
        rel = sc.get("relative_path")
        literal, naive = sc.get("timestamp_literal"), sc.get("timestamp_naive")
        reason = unusable.get(rel) or (None if naive else "it has no line-2 time")
        if reason is None and read_xdc_literal(literal) != naive:
            # the reader's own parse, re-checked: a stored naive time is never trusted blind
            reason = "its line-2 literal does not read as the stored local time (format or weekday)"
        if reason is not None:
            excluded.append({"relative_path": rel, "source_id": sid_of.get(rel), "scan_index": sc.get("scan_index"),
                             "literal": literal, "reason": f"not used: {reason}"})
            continue
        used.append((sc.get("scan_index"), rel, literal, naive))
    if not used:
        return None
    earliest = min(used, key=lambda u: (u[3], u[0] if u[0] is not None else -1))
    index_order = [u[1] for u in sorted(used, key=lambda u: (u[0] is None, u[0] or 0))]
    time_order = [u[1] for u in sorted(used, key=lambda u: (u[3], u[0] if u[0] is not None else -1))]
    order_note = None
    anomaly = None
    if index_order != time_order:
        order_note = ("The scans' line-2 times are not in scan-index order. Every scan is kept as evidence in "
                      "scan-index order; nothing was reordered. The start is the earliest time, from "
                      f"{earliest[1]} (scan {earliest[0]}).")
        anomaly = {"kind": "scan_time_order_differs_from_index_order", "locator": "run", "detail": order_note,
                   "severity": "note", "source_relative_path": None, "scan_index": None}
    # THE WINDOW (bundle bound MAX_EVIDENCE_PER_CANDIDATE): scan-index order, and the earliest
    # scan's witness is ALWAYS in it (it is the start); what is left out is counted, never silent.
    in_order = sorted(used, key=lambda u: (u[0] is None, u[0] or 0))
    window = in_order[:MAX_EVIDENCE_PER_CANDIDATE]
    if earliest not in window:
        window = [u for u in in_order if u in window[: MAX_EVIDENCE_PER_CANDIDATE - 1] or u is earliest]
    evidence = []
    for index, rel, literal, naive in window:
        evidence.append({
            "evidence_id": f"{bundle_cid}.e{len(evidence) + 1:03d}",
            "source_id": sid_of.get(rel),
            "relative_path": _safe_relative(rel) if rel in sid_of else None,
            "locator_kind": "source_file" if rel in sid_of else "described",
            "locator": "line:2",
            "statement_key": XDC_START_STATEMENT_KEY,
            "literal_value": literal,
            "method": "deterministic_parser",
            "method_id": XDC_START_RULE_ID,
            # the earliest scan's time IS the start; the others are context for it, never contradictions
            "relation": "supports" if rel == earliest[1] else "context",
            "reading_index": None,
            "normalization": [{"step": LOCAL_CLOCK_READ_STEP, "rule_id": XDC_START_RULE_ID, "from": literal, "to": naive, "unit": None}],
        })
    rows = tuple({"scan": index, "item": None, "source": rel, "value": naive, "source_ids": [sid_of.get(rel)], "locators": ["line:2"]}
                 for index, rel, _, naive in window) if len(used) > 1 else ()
    engine = hist.SemanticCandidate(
        candidate_id=f"{g.run_key}::{XDC_START_RULE_ID}",
        kind=hist.CANDIDATE_KIND_FIELD,
        determinism=hist.DETERMINISM_DETERMINISTIC,
        rule=XDC_START_RULE,
        supporting_source_ids=tuple(rel for _, rel, _, _ in used),
        target_field_path=XDC_START_PATH,
        proposed_value=None,
        not_proposable_reason=_awaiting_zone_reason(),
        supporting_statement_total=len(used),
        distinct_sources=len({rel for _, rel, _, _ in used}),
        variation=rows,
        variation_basis="per_scan" if rows else None,
        variation_total=len(used) if rows else None,
        variation_scans=len(used) if rows else None,
    )
    cand = _candidate_record(engine, bundle_cid=bundle_cid, run_id=run_id, key=XDC_START_STATEMENT_KEY,
                             evidence=evidence, total=len(used), writable=writable)
    cand["local_clock"] = {
        "rule_id": XDC_START_RULE_ID,
        "conversion_rule_id": CLOCK_ZONE_RULE_ID,
        "timezone_stated": "not_stated",
        "start_rule": "earliest",
        "start_source_id": sid_of.get(earliest[1]),
        "start_relative_path": _safe_relative(earliest[1]),
        "scans_used": len(used),
        "excluded_scans": excluded[:MAX_EVIDENCE_PER_CANDIDATE],
        "excluded_scans_total": len(excluded),
        "order_note": order_note,
    }
    return cand, anomaly


def _set_fill(obj: dict, fill: tuple | None) -> None:
    """``obj["fill"] = {rule_id, value}`` for a filled value, else no ``fill`` key (1.18.0). 1.19.0: with
    ``readings`` and ``reading_pass_ids`` when checked AI readings support it (a reading rule's own, or readings that
    agree with a file rule's value), each sorted."""
    if fill is None:
        obj.pop("fill", None)
        return
    obj["fill"] = {"rule_id": fill[0], "value": fill[1]}
    if len(fill) > 2 and fill[2]:
        obj["fill"]["readings"] = list(fill[2])
        obj["fill"]["reading_pass_ids"] = list(fill[3])
    if len(fill) > 4 and fill[4]:
        # 1.24.0 (DEC-102): a carried value names where it came from (carry_over.py)
        obj["fill"][CARRIED_FROM_KEY] = dict(fill[4])
    if len(fill) > 5 and fill[5]:
        # 1.30.0: a part of a split electrolyte reading names the split (isaac.fill.electrolyte_split.v1)
        obj["fill"][SPLIT_KEY] = dict(fill[5])
    if len(fill) > 6 and fill[6]:
        # 1.30.0: the run's own section weighed over a beamtime-wide line names both (isaac.fill.electrolyte_by_section.v1)
        obj["fill"][WEIGHED_KEY] = json.loads(json.dumps(fill[6]))


def apply_derivations(bundle: dict) -> dict:
    """Recompute every DERIVED state in place and return ``bundle``.

    The single derivation both the writers (``import``, ``decide``, ``annotate``) and
    the validator use: candidate and missing-value states and eligibility, conflict
    states, record-group status, processing-result state, readiness and counts.
    """
    decision_of = _decisions_by_target(bundle.get("scientist_decisions") or ())
    interpreted = _interpreted_targets(bundle.get("ai_interpretations") or ())
    writable = _writable_paths()
    # the start-time candidates' values follow the clock's zone decision (latest wins), every save
    _derive_local_clock_starts(bundle)
    zone_d = clock_zone_decision(bundle)
    eligible = 0
    conflict_ids_of = conflict_ids_by_candidate(bundle)  # r6h H4: read once, not once per candidate
    # 1.20.0: each record group's status and role BEFORE the fills, which read them (the held-potential rule leaves a
    # reference or alignment group's runs alone, and only a live group's role counts): derived from the decisions and
    # the groups only, so the order changes no status
    status_of = _decisions_by_target(
        [d for d in bundle.get("scientist_decisions") or () if d.get("decision") in GROUP_STATUS_DECISIONS]
    )
    merge_decided: list[tuple[Mapping, dict]] = []
    for g in bundle.get("record_groups") or ():
        # only a STATUS decision moves a group's status (a calibration approval does not)
        d = status_of.get(("record_group", g["group_id"]))
        kind = d.get("decision") if d is not None else None
        g["status"] = GROUP_STATUS_BY_DECISION.get(None if kind == "defer" else kind, "proposed")
        if kind == "merge":
            merge_decided.append((d, g))
    if merge_decided:
        # A MERGE IS `merged` ONLY ONCE IT WAS APPLIED (polish c3): while no other live group holds any of
        # its runs (no regroup combined them yet, or the regroup could not), the group is exactly what it
        # was — proposed, under its own id — and the merge decision is pending (`isaac bundle group
        # --regroup` applies it, or says in merge_decisions_not_combined why not). Before, the decision
        # alone made it `merged`, so a merge the regroup could not combine still retired the group and the
        # regroup re-proposed its runs under a new id. Latest merge first: a combined group merged on
        # again, but not yet combined, is pending and still holds the runs of the group it was made from.
        pending = {id(g) for _, g in merge_decided}
        held = {k for g in bundle["record_groups"] if g.get("status") in LIVE_GROUP_STATUSES and id(g) not in pending
                for k in g.get("member_run_keys") or ()}
        made = {id(d): i for i, d in enumerate(bundle.get("scientist_decisions") or ())}
        for d, g in sorted(merge_decided, key=lambda dg: -made.get(id(dg[0]), -1)):
            runs = set(g.get("member_run_keys") or ())
            if not held & runs:
                g["status"] = "proposed"
                held |= runs
    _derive_roles(bundle)
    fill_ctx = fill_context(bundle, decision_of)  # 1.18.0: which registered fill rule supports each undecided value
    # 1.21.0 (DEC-99): the end review's bindings, each target's latest; a bound fill whose rule, value and evidence
    # still match is scientist_confirmed (basis reviewed_final_records), any change returns it to filled
    bound = review_bindings(bundle) if fill_ctx["apply"] else {}

    def _reviewed(kind: str, obj: Mapping, fill: Sequence | None) -> Mapping | None:
        hit = bound.get((kind, str(obj.get("candidate_id") if kind == "candidate" else obj.get("value_id"))))
        if hit is None or not review_binding_holds(bundle, kind, obj, fill, hit[0], fill_ctx):
            return None
        return hit[1]

    def _set_review(obj: dict, review_d: Mapping | None) -> None:
        if review_d is None:
            obj.pop("review", None)
        else:
            obj["review"] = {"decision_id": review_d.get("decision_id"), "basis": REVIEW_BASIS}

    for c in bundle["candidates"]:
        key = ("candidate", c["candidate_id"])
        d = candidate_decision(bundle, c, decision_of, conflict_ids_of)
        fill = fill_rule_for(bundle, "candidate", c, d, fill_ctx)
        review_d = _reviewed("candidate", c, fill) if fill and d is None else None
        state = derive_value_state(c["extracted_state"], decision=d, interpreted=key in interpreted,
                                   fill_rule=fill[0] if fill else None, reviewed=review_d is not None)
        c["value_state"] = state
        by_fill = state in FILL_STATES or (review_d is not None and state == STATE_SCIENTIST_CONFIRMED)
        _set_fill(c, fill if by_fill else None)
        _set_review(c, review_d if by_fill and state == STATE_SCIENTIST_CONFIRMED else None)
        c["eligibility_for_official_record"] = eligibility_for_official_record(
            state,
            target_field_path=c["target_field_path"],
            value=fill[1] if by_fill else final_value(c["value"], d, c.get("readings")),
            writable_paths=writable,
        )
        if state == STATE_SCIENTIST_CONFIRMED and is_local_clock_start(c):
            # THE BINDING: a confirmation made under one zone never carries a value converted under another
            problem = local_clock_binding_problem(c, d, zone_d)
            if problem is not None:
                c["eligibility_for_official_record"] = {"eligible": False, "reason": problem}
        eligible += c["eligibility_for_official_record"]["eligible"]
    from .labels import is_label_slot, label_fill_for, slot_eligibility

    for m in bundle["missing_values"]:
        key = ("missing_value", m["value_id"])
        d = decision_of.get(key)
        # 1.30.0: a condition label's slot fills only by its own rule (a label proposed from the files)
        fill = (label_fill_for(bundle, m, d, fill_ctx) if is_label_slot(m)
                else fill_rule_for(bundle, "missing_value", m, d, fill_ctx))
        review_d = _reviewed("missing_value", m, fill) if fill and d is None else None
        state = derive_value_state(STATE_MISSING, decision=d, interpreted=key in interpreted,
                                   fill_rule=fill[0] if fill else None, reviewed=review_d is not None)
        m["value_state"] = state
        by_fill = state in FILL_STATES or (review_d is not None and state == STATE_SCIENTIST_CONFIRMED)
        _set_fill(m, fill if by_fill else None)
        _set_review(m, review_d if by_fill and state == STATE_SCIENTIST_CONFIRMED else None)
        if is_label_slot(m):
            # a condition label's slot (labels.py): its own write route and value check, never the writable set
            m["eligibility_for_official_record"] = slot_eligibility(state, m, fill[1] if by_fill else final_value(None, d))
        else:
            m["eligibility_for_official_record"] = eligibility_for_official_record(
                state,
                target_field_path=m["target_field_path"],
                value=fill[1] if by_fill else final_value(None, d),
                writable_paths=writable,
            )
        eligible += m["eligibility_for_official_record"]["eligible"]
    # 1.24.0 (DEC-102): ANSWERS CARRY OVER, after every other rule (a carried value never goes over another rule's fill,
    # and is never chained from a carried value): within the sample, to sibling samples, from earlier beamtimes
    from .carry_over import carry_fills

    carried = carry_fills(bundle, fill_ctx, decision_of, conflict_ids_of) if fill_ctx["apply"] else {}
    for (kind, tid), (obj, fill) in carried.items():
        before = obj["eligibility_for_official_record"]["eligible"]
        review_d = _reviewed(kind, obj, fill)
        extracted = obj["extracted_state"] if kind == "candidate" else STATE_MISSING
        state = derive_value_state(extracted, decision=None, interpreted=(kind, tid) in interpreted,
                                   fill_rule=fill[0], reviewed=review_d is not None)
        if state == STATE_FILLED and (fill[4] or {}).get("source") == "guess":
            state = STATE_GUESSED  # review minor 3: a guess carried to another run of its sample stays a guess
        obj["value_state"] = state
        _set_fill(obj, fill)
        _set_review(obj, review_d if state == STATE_SCIENTIST_CONFIRMED else None)
        obj["eligibility_for_official_record"] = eligibility_for_official_record(
            state, target_field_path=obj["target_field_path"], value=fill[1], writable_paths=writable)
        eligible += obj["eligibility_for_official_record"]["eligible"] - before
    for conflict in bundle["conflicts"]:
        d = decision_of.get(("conflict", conflict["conflict_id"]))
        base = STATE_NEEDS_REVIEW if conflict.get("resolution") else STATE_CONFLICTING
        conflict["value_state"] = derive_value_state(base, decision=d, interpreted=False)
    state_of = processing_state_decisions(bundle)
    for r in bundle.get("processing_results") or ():
        d = state_of.get(("processing_result", processing_id(r)))
        kind = d.get("decision") if d is not None else None
        if kind is None or kind in NEUTRAL_DECISIONS:
            if r.get("state") not in PROCESSING_UNDECIDED_STATES:
                r["state"] = STATE_NEEDS_REVIEW  # nothing but a decision confirms it
        elif kind == "approve":
            r["state"] = STATE_SCIENTIST_CONFIRMED
        elif kind == "reject":
            r["state"] = STATE_REJECTED
        else:
            r["state"] = STATE_NEEDS_REVIEW
    _derive_processed_links(bundle)
    _derive_merge_candidate_ids(bundle)
    _derive_merge_candidate_status(bundle)
    _derive_athena_selection(bundle)
    # 1.23.0 (DEC-101): the clean groups and clean curves a rule takes, AFTER every status, state, merge-candidate status
    # and Athena flag above (each is read by the rules), so one derivation gives what a second gives
    _derive_taken(bundle, status_of, state_of)
    bundle["readiness"]["eligible_value_count"] = eligible
    states = [c["value_state"] for c in bundle["candidates"]]
    counts = bundle.get("counts") or {}
    counts.update(
        {
            "sources": len(bundle["sources"]),
            "unread_files": len(bundle["unread_files"]),
            "runs": len(bundle["runs"]),
            "run_candidates": sum(1 for r in bundle["runs"] if r["run_candidate"]),
            "runs_sharing_a_legacy_number": sum(1 for r in bundle["runs"] if r["legacy_number_shared"]),
            "samples": len(bundle["samples"]),
            "contributors": len(bundle["contributors"]),
            "candidates": len(bundle["candidates"]),
            "conflicts": len(bundle["conflicts"]),
            "missing_values": len(bundle["missing_values"]),
            "extended_context": len(bundle["extended_context"]),
            "data_quality_notes": len(bundle["data_quality_notes"]),
            "questions": len(bundle["questions"]),
            "candidate_extracted": states.count(STATE_CANDIDATE_EXTRACTED),
            "needs_review": states.count(STATE_NEEDS_REVIEW),
            "conflicting_candidates": states.count(STATE_CONFLICTING),
            "unmapped": states.count(STATE_UNMAPPED),
            "scientist_confirmed": states.count(STATE_SCIENTIST_CONFIRMED),
            "rejected": states.count(STATE_REJECTED),
        }
    )
    if fill_stored_at(bundle.get("format_version")):
        # 1.18.0: candidates AND missing values a rule filled (an older label has no such count: no fill is stored there)
        counts["filled"] = states.count(STATE_FILLED) + sum(
            1 for m in bundle["missing_values"] if m["value_state"] == STATE_FILLED)
    else:
        counts.pop("filled", None)
    if guesses_stored_at(bundle.get("format_version")):
        # 1.22.0 (DEC-100): candidates AND missing values guessed from a checked inferred reading (yellow)
        counts["guessed"] = states.count(STATE_GUESSED) + sum(
            1 for m in bundle["missing_values"] if m["value_state"] == STATE_GUESSED)
    else:
        counts.pop("guessed", None)
    if "processed_outputs" in bundle:  # absent in a 1.0/1.1 bundle: no counts are expected
        counts.update(processed_output_counts(bundle["processed_outputs"]))
    bundle["counts"] = counts
    bundle["readiness"]["blocking"] = {
        "conflicts": sum(1 for c in bundle["conflicts"] if c["value_state"] in (STATE_CONFLICTING, STATE_NEEDS_REVIEW)),
        "needs_review": counts["needs_review"],
        "missing": sum(1 for m in bundle["missing_values"] if m["value_state"] == STATE_MISSING),
        "unread_files": len(bundle["unread_files"]),
    }
    if bundle["readiness"]["stage"] != "unreadable":
        bundle["readiness"]["stage"] = "in_review" if bundle.get("scientist_decisions") else "extracted"
    return bundle


# --- what the official record REQUIRES (for missing-value questions) -------------------

#: Paths `isaac export` or the composer sets itself, never asked of a scientist.
COMPOSER_SET_PATHS = frozenset(
    {"isaac_record_version", "record_id", "record_type", "record_domain", "source_type", "timestamps.created_utc"}
)
#: The sections a composed XAS characterization record carries. The vendored schema
#: requires none of them at its root; once present, each one's own ``required`` applies.
RECORD_SECTIONS = ("sample", "system", "context", "measurement")


def required_record_paths(schema: Mapping | None = None, *, record_type: str = "evidence",
                          control_mode: str | None = None) -> tuple[str, ...]:
    """Dotted paths an official record of this shape MUST carry, read from the schema.

    The root's ``required``, the ``required`` of every section in
    :data:`RECORD_SECTIONS`, recursed through required object children, plus the
    schema's own conditional rules that apply: ``record_type == evidence`` requires
    ``descriptors``; a rule keyed on ``context.electrochemistry.control_mode`` (``const``)
    requires what its ``then`` names when ``control_mode`` is that value (in the official
    schema: potentiostatic -> the potential set-point, galvanostatic -> the current set-point).
    The modes are read from the rules, not listed here, so they follow a schema refresh.
    ``control_mode`` is the value a record CARRIES (a confirmed, eligible answer); ``None`` —
    nothing confirmed — adds nothing. Nothing is transcribed except which sections a record carries.
    """
    if schema is None:
        from ..schema_locator import resolve_schema_path

        schema = json.loads(resolve_schema_path().read_text(encoding="utf-8"))
    out: list[str] = []

    def walk(node: Mapping, prefix: str, keys: Iterable[str]) -> None:
        props = node.get("properties") if isinstance(node, Mapping) else None
        for key in keys:
            child = props.get(key) if isinstance(props, Mapping) else None
            path = f"{prefix}.{key}" if prefix else key
            child_required = child.get("required") if isinstance(child, Mapping) else None
            if isinstance(child, Mapping) and child.get("type") == "object" and child_required:
                walk(child, path, child_required)
            elif path not in out:
                out.append(path)

    walk(schema, "", [k for k in schema.get("required") or () if k not in RECORD_SECTIONS])
    walk(schema, "", RECORD_SECTIONS)
    for rule in schema.get("allOf") or ():
        cond = json.dumps(rule.get("if") or {}, sort_keys=True)
        then = rule.get("then") or {}
        if '"record_type": {"const": "evidence"}' in cond and record_type == "evidence":
            for key in then.get("required") or ():
                walk(schema, "", [key])
        keyed = _control_mode_rule(rule)
        if keyed is not None and control_mode == keyed[0]:
            for key in keyed[1]:
                path = f"context.electrochemistry.{key}"
                if path not in out:
                    out.append(path)
    return tuple(p for p in out if p not in COMPOSER_SET_PATHS)


class SchemaRuleNotUnderstood(ValueError):
    """A schema ``allOf`` rule keyed on the control mode has a shape this build cannot interpret.
    Raised rather than skipped: a requirement that is silently not applied lets a record export
    without a value the schema requires (fail closed)."""


def _control_mode_if(mode: Any) -> dict:
    """The ONE ``if`` shape understood: ``context.electrochemistry.control_mode`` ``const``, and nothing else."""
    return {"properties": {"context": {"properties": {"electrochemistry": {
        "properties": {"control_mode": {"const": mode}}, "required": ["control_mode"]}},
        "required": ["electrochemistry"]}}, "required": ["context"]}


def _control_mode_rule(rule: Any) -> tuple[str, tuple[str, ...]] | None:
    """``(mode, required electrochemistry keys)`` for an ``allOf`` rule whose ``if`` names
    ``control_mode``; ``None`` for a rule whose ``if`` does not. Raises
    :class:`SchemaRuleNotUnderstood` for any other shape: an ``enum`` instead of a ``const``, extra
    conditions, an ``else``, or a ``then`` that requires anything but electrochemistry members."""
    cond = rule.get("if") if isinstance(rule, Mapping) else None
    if '"control_mode"' not in json.dumps(cond, sort_keys=True):
        return None
    node: Any = cond
    for key in ("context", "electrochemistry", "control_mode"):
        node = (node.get("properties") or {}).get(key) if isinstance(node, Mapping) else None
    mode = node.get("const") if isinstance(node, Mapping) else None
    if not isinstance(mode, str) or cond != _control_mode_if(mode):
        raise SchemaRuleNotUnderstood(
            "a schema rule keyed on context.electrochemistry.control_mode has a condition this build cannot "
            f"interpret (only one control_mode const and nothing else is understood): {json.dumps(cond, sort_keys=True)[:300]}")
    then = rule.get("then")
    required = None
    if isinstance(then, Mapping) and set(then) == {"properties"} and set(then["properties"] or {}) == {"context"}:
        ctx = then["properties"]["context"]
        if isinstance(ctx, Mapping) and set(ctx) == {"properties"} and set(ctx["properties"] or {}) == {"electrochemistry"}:
            ec = ctx["properties"]["electrochemistry"]
            if isinstance(ec, Mapping) and set(ec) == {"required"}:
                required = ec["required"]
    if (set(rule) - {"if", "then"} or not isinstance(required, list)
            or not all(isinstance(k, str) and k for k in required)):
        raise SchemaRuleNotUnderstood(
            f"the schema rule for control_mode {mode!r} requires something this build cannot interpret (only "
            f"context.electrochemistry members are understood): {json.dumps({k: v for k, v in rule.items() if k != 'if'}, sort_keys=True)[:300]}")
    return mode, tuple(required)


def control_mode_by_run(bundle: Mapping) -> dict[str | None, str]:
    """``run_id -> control mode`` for the set-point requirement the QUESTIONS state.

    Two sources, and nothing else, each counted only when a scientist CONFIRMED it and it fits
    the schema (the composer's own eligibility rule): a parser's candidate for
    :data:`CONTROL_MODE_PATH` under its governing decision (a rejected, unconfirmed or off-enum
    one counts for nothing; a correction counts as corrected), and a scientist's answer to that
    run's missing value. A mode is NEVER derived from a set-point being present, or the reverse; a run
    with neither has no entry, and nothing is defaulted (1.22.0: a mode the control-mode deduction FILLED counts as filled,
    as the composer composes it). The composer does not use this: it
    reads the mode the composed draft carries (``records.compose_group``)."""
    out: dict[str | None, str] = {}
    decision_of = _decisions_by_target(bundle.get("scientist_decisions") or ())

    def eligible_value(extracted_state: str, base: Any, d: Mapping | None, readings: Any = None) -> str | None:
        # derived HERE from the decision (not read from the stored eligibility, which a save
        # re-derives only after the questions are rebuilt)
        state = derive_value_state(extracted_state, decision=d, interpreted=False)
        value = final_value(base, d, readings)
        fit = eligibility_for_official_record(state, target_field_path=CONTROL_MODE_PATH, value=value,
                                              writable_paths=frozenset({CONTROL_MODE_PATH}))
        return value if fit["eligible"] and isinstance(value, str) else None

    def filled(o: Mapping) -> str | None:
        # 1.22.0 (DEC-100, R1a): a mode a rule FILLED (the control-mode deduction), as stored, counts as the composer
        # composes it, so the questions and the composer stay in agreement
        if (o.get("value_state") in FILL_STATES or is_reviewed_fill(o)) and (
                o.get("eligibility_for_official_record") or {}).get("eligible") and isinstance(fill_value(o), str):
            return fill_value(o)
        return None

    for cand in bundle.get("candidates") or ():
        if cand.get("target_field_path") == CONTROL_MODE_PATH:
            d = candidate_decision(bundle, cand, decision_of)
            value = filled(cand) if d is None else None
            if value is None:
                value = eligible_value(cand.get("extracted_state") or STATE_NEEDS_REVIEW, cand.get("value"), d,
                                       cand.get("readings"))
            if value is not None:
                out[cand["run_id"]] = value
    for m in bundle.get("missing_values") or ():
        if m.get("target_field_path") != CONTROL_MODE_PATH or m.get("run_id") in out:
            continue
        d = decision_of.get(("missing_value", m["value_id"]))
        if d is None and filled(m) is not None:
            out[m["run_id"]] = filled(m)
            continue
        value = eligible_value(STATE_MISSING, None, d)
        if value is not None:
            out[m["run_id"]] = value
    return out


def _writable_paths() -> frozenset[str]:
    """Paths this build has a write route for: the proposal targets PLUS the record's
    schema-closed required enums (``system.domain``, ``system.technique``), which the
    record answers route writes (``field_paths._record_enum_fields``). Without the second
    half ``system.domain`` — required by every record — could never be answered."""
    from .. import field_paths  # local: keep this module import-light

    return (
        frozenset(field_paths.PROPOSAL_TARGET_PATHS)
        | frozenset(field_paths._record_enum_fields())
        | frozenset(UPSTREAM_TARGET_FIELDS)
        | frozenset(LOCAL_ANSWER_FIELDS)
    )


#: DEC-76: the local export targets the schema the PORTAL enforces (upstream, pinned), so
#: the fields that schema adds and a scientist must supply are answerable here too. These
#: are NOT website write paths (the website has no route that writes them; since 2026-11-16 its
#: vendored schema, the same pinned document, declares them).
#: ``path -> scope``.
UPSTREAM_TARGET_FIELDS: Mapping[str, str] = {
    "attribution.produced_by.group": "record",
    "attribution.produced_by.organization": "record",
    "context.reaction.drive": "run",
    "context.reaction.catalysis": "run",
}
#: Fields BOTH schemas declare (vendored and the pinned portal schema) that the website
#: has no write route for, and that a beamtime's documents often state: answerable locally so
#: a scientist's answer (or a cited AI reading of their notes) has a target. ``path -> scope``.
#: ``electrolyte`` is an object requiring ``name`` AND ``concentration_M``: a record with one
#: and not the other fails the schema at export, which is the gate working.
LOCAL_ANSWER_FIELDS: Mapping[str, str] = {
    "context.electrochemistry.electrolyte.name": "run",
    "context.electrochemistry.electrolyte.concentration_M": "run",
    "context.electrochemistry.pH": "run",
    "context.electrochemistry.potential_scale": "run",
    # The as-commanded potential (``number``, volts, on ``potential_scale``). Parsers already
    # propose it from file names (e.g. ``100mV``); a run whose files state none had no
    # missing value, so a cited reading of the scientist's notes had nowhere to land.
    "context.electrochemistry.potential_setpoint_V": "run",
    # 1.5.0. How the cell was driven (the schema's enum, e.g. potentiostatic / open_circuit). RUN
    # scope, like potential_scale: one beamtime can hold an open-circuit reference, potential
    # holds and dry samples with no cell at all, so it is never asked once for the whole
    # beamtime. The schema keys the set-point requirement on it (``required_record_paths``).
    CONTROL_MODE_PATH: "run",
    # 1.7.0 (DEC-92). The commanded current DENSITY (``number``, mA/cm²) the schema requires of a
    # confirmed galvanostatic run; without a write route such a record could never complete. RUN
    # scope, like the potential set-point. Stored exactly as answered: never computed from a total
    # current and an area, never defaulted, never derived from the mode (or the mode from it).
    CURRENT_SETPOINT_PATH: "run",
}
#: THE ONE SHAPE CHECK for an absorber (``set_absorber`` / ``approve_calibration`` decisions,
#: and a reading pass's ``system.element`` / ``system.edge`` findings): an element SYMBOL's
#: shape (one capital, optional lower-case letter; not a periodic-table lookup) and an edge
#: from K, L1-L3, M1-M5, exactly as written.
ABSORBER_ELEMENT_PATTERN = re.compile(r"[A-Z][a-z]?")
ABSORBER_EDGE_PATTERN = re.compile(r"K|L[1-3]|M[1-5]")


def is_absorber_element(value: Any) -> bool:
    return isinstance(value, str) and ABSORBER_ELEMENT_PATTERN.fullmatch(value) is not None


def is_absorber_edge(value: Any) -> bool:
    return isinstance(value, str) and ABSORBER_EDGE_PATTERN.fullmatch(value) is not None


#: A reading pass's absorber findings (no record field: recorded on record GROUPS), path -> half.
ABSORBER_READING_FIELDS: Mapping[str, str] = {"system.element": "element", "system.edge": "edge"}


#: The portal requires a producer (``PRODUCED_BY_MISSING``); asked as a required value.
PORTAL_REQUIRED_PATHS = ("attribution.produced_by.group", "attribution.produced_by.organization")
#: When a run states a reaction, the upstream ``context.reaction`` object requires these.
REACTION_REQUIRED_PATHS = ("context.reaction.drive", "context.reaction.catalysis")


def ex_situ_run_ids(bundle: Mapping, decision_of: Mapping | None = None) -> set[str]:
    """Slice 5f (the third fresh session): the runs whose environment is ``ex_situ`` — stated by a file, filled or
    deduced by a rule, or answered — and not disputed (a conflicting or rejected reading does not count; an answer of
    another environment wins). No reaction ran in such a measurement (dry, as-is, no electrolyte), so the reaction's
    drive and catalysis are not required for it (records.py leaves the reaction out of its record)."""
    if decision_of is None:
        decision_of = _decisions_by_target(bundle.get("scientist_decisions") or ())
    said: dict[str, set] = {}
    for kind, rows, key in (("candidate", bundle.get("candidates") or (), "candidate_id"),
                            ("missing_value", bundle.get("missing_values") or (), "value_id")):
        for o in rows:
            if o.get("target_field_path") != ENVIRONMENT_PATH or o.get("run_id") is None:
                continue
            d = decision_of.get((kind, str(o.get(key))))
            if d is not None and d.get("decision") in ("correct", "confirm"):
                value = d.get("value") if d.get("decision") == "correct" else o.get("value")
            elif d is not None and d.get("decision") == "reject":
                continue
            elif kind == "candidate" and o.get("value_state") not in (STATE_CONFLICTING, "rejected"):
                value = o.get("value")
            else:
                value = (o.get("fill") or {}).get("value")
            if value is not None:
                said.setdefault(o["run_id"], set()).add(value)
    return {rid for rid, vals in said.items() if vals == {"ex_situ"}}


def _target_scope(path: str | None) -> str | None:
    from .. import historical_import as hist  # local: keep this module import-light

    return hist._target_scope(path)


def _extracted_state_of(candidate) -> str:
    """Map ONE engine candidate onto the bundle's parser states (the doc's table)."""
    status = candidate.review_status
    if status == "resolved":
        # A STORED rule (a confirmed convention rule or the domain owner's standing
        # resolution) chose the value. Shown as extracted when it carries a sendable
        # value; otherwise held for review. Never scientist_confirmed in THIS bundle:
        # that confirmation was not made here, about these files.
        return STATE_CANDIDATE_EXTRACTED if candidate.proposable else STATE_NEEDS_REVIEW
    return REVIEW_STATUS_TO_STATE.get(status, STATE_NEEDS_REVIEW)


# --- a notes statement about the WHOLE beamtime is context, not a run's value (polish c6-a) -------------
#
# The engine applies a logbook sentence written before any sample section (`bl15.notes`: no
# `section`, no file numbers, names no sample) to every measurement, as a READY proposal; the
# hosted engine and its state are untouched. Locally such a value is never a silent extracted
# value of a run (the skill's Rule 6): measured on a real beamtime, a sentence that only mentioned
# a cell in passing became the cell type of 93 runs, asked about in 5 groups.
# It is HELD for review here — `not_proposable_reason` says why, so the validator's re-derivation
# (`review_status_from_basis`) gives `needs_review` — and every group it reaches is asked, with the
# sentence. A sample section's own statement (which overrides the beamtime's for its runs) and one
# naming particular samples are not held. The stored shape is unchanged (no format bump): an
# older build's bundle, where the value is extracted, stays valid, and is held IN MEMORY by every reader
# (`mutations.load`, the CLI's list/show/check, `local_bundles.read_bundle`; a read writes nothing) and on disk by
# the next save (`mutations.save_bundle`), which logs each such value in `eligibility_rederived` (c6-r).

BEAMTIME_WIDE_REASON = (
    "Read only from a notes statement about the whole beamtime: it sits before any sample section of the "
    "notes, so no section lists this run, and it names no sample. A beamtime-wide statement is context, "
    "not a value of this run, until a scientist says it applies here (the engine proposed it for every run; "
    "this local build holds it for review)."
)
BEAMTIME_WIDE_SUMMARY = (
    "read only from a notes statement about the whole beamtime, not from this run's own files: confirm it "
    "only if it applies here."
)


def _logbook_rule_ids() -> frozenset[str]:
    from ..bl15 import conditions as cond  # local: bl15 imports historical_import

    return frozenset(rule for _path, rule, _name in cond.FIELDS.values())


def beamtime_wide_statement(candidate: Mapping) -> bool:
    """True when ``candidate`` would carry a value as READY and its ONLY file evidence is a notes (logbook)
    sentence about the whole beamtime: every witness is normalised by a logbook rule
    (``bl15.conditions.FIELDS``) into a reading with no sample ``section``, no file numbers and no named
    samples. An AI interpretation is not file evidence and is not counted either way."""
    sb = candidate.get("state_basis") or {}
    if candidate.get("kind") != "field" or candidate.get("value") is None or not sb.get("proposable"):
        return False
    if sb.get("resolved_by_rule") is not None or sb.get("unresolved_reason") is not None:
        return False
    rules = _logbook_rule_ids()
    witnesses = [e for e in candidate.get("evidence") or () if e.get("method") != "ai_interpretation"]
    if not witnesses:
        return False
    for e in witnesses:
        readings = [n.get("to") for n in e.get("normalization") or ()
                    if n.get("rule_id") in rules and isinstance(n.get("to"), Mapping)]
        if not readings or any(r.get("section") or r.get("file_numbers") or r.get("named_samples") for r in readings):
            return False
    return True


def _hold_for_review(candidate: dict) -> None:
    sb = candidate["state_basis"]
    sb.update(review_status="needs_review", proposable=False, not_proposable_reason=BEAMTIME_WIDE_REASON,
              not_proposable_summary=BEAMTIME_WIDE_SUMMARY)
    candidate["extracted_state"] = STATE_NEEDS_REVIEW
    if candidate.get("value_state") in (STATE_CANDIDATE_EXTRACTED, *FILL_STATES):
        # no decision and no AI interpretation governs it (either would have given another state); 1.18.0: a value a
        # fill rule filled has no decision either, and a held value is never filled (HELD_REASONS)
        candidate["value_state"] = STATE_NEEDS_REVIEW
        candidate.pop("fill", None)
        candidate["eligibility_for_official_record"] = eligibility_for_official_record(
            STATE_NEEDS_REVIEW, target_field_path=candidate.get("target_field_path"), value=candidate.get("value"),
            writable_paths=frozenset())


# --- a cell named only in passing is not the cell type (r5 B1) ------------------------------------------------
#
# The logbook rule (`bl15.notes`, the truth plane, untouched) reads ANY prose line that names a cell option as a
# cell-type statement. Measured on a real beamtime: a line saying where some unrelated items were kept "with the flow
# cell" became the cell type of every run, offered as one bulk confirm and cited as the record's evidence, while the
# line that states the cell ("Flow cell = <rate>") sat in a section with no file numbers. Locally a sentence that names the
# cell only IN PASSING (it is about something else) gives no value: the candidate keeps the sentence and its reading
# (the evidence is unchanged) and carries `value: null`, so the question quotes the sentence and asks (no confirm),
# and a scientist's answer is cited as theirs, never as the sentence's. A sentence ABOUT the cell or the measurement
# ("Flow cell = 5 ml/min", "Cell: H-cell", "measured in a flow cell", "we used a beaker cell") is read as before.
# Only an undecided value is cleared (a confirm already recorded keeps the value it confirmed). Applied where the
# beamtime-wide hold is: at import (`_candidate_record`) and in memory on every read (`hold_beamtime_wide_statements`).

@lru_cache(maxsize=1)
def _cell_type_rule_id() -> str | None:
    """The logbook cell-type rule's id (``bl15.notes.cell_type_statement.v1``), read from the conditions table."""
    from ..bl15 import conditions as cond  # local: bl15 imports historical_import

    return next((rule for path, rule, _name in cond.FIELDS.values() if path == "context.electrochemistry.cell_type"), None)


# THE RULE (r5 review M1/M2): a line names the cell IN PASSING when a POSITIVE marker says it is about something else;
# a line shaped like a statement of the cell is read; anything else is asked (no value), never guessed.

#: A to-do or reminder line: "TODO: flow cell needs a gasket", "Note: flow cell leaked", "Remember to fill the flow cell".
_PASSING_LEAD = re.compile(r"^[\W_]*(?:to\s?-?do|note|n\.?b\.?|remember|reminder|ask|check|fixme|tbd)\b", re.IGNORECASE)
#: A verb of handling the apparatus, not of measuring in it: kept, stored, rinsed, cleaned, replaced, leaked, needs ...
_PASSING_VERB = re.compile(r"\b(?:kept|keep|keeps|keeping|stored|store|stores|storing|rinse\w*|clean\w*|replac\w*|broke|"
                           r"broken|leak\w*|bring|brought|fill|fills|filling|filled(?!\s+with)|needs?|repair\w*|borrow\w*|"
                           r"return\w*|order\w*|lost|ship\w*|pack\w*|wash\w*|dismantl\w*|disassembl\w*|clog\w*|crack\w*)\b",
                           re.IGNORECASE)
#: The cell is the object of a place word: "... kept with the flow cell", "beside the H-cell", "old data from the flow cell".
_PLACE_BEFORE = re.compile(r"\b(?:with|beside|next\s+to|near|by|behind|beneath|under|from)\s+"
                           r"(?:(?:the|a|an|our|this|that)\s+)?(?:[\w'’-]+\s+){0,2}$", re.IGNORECASE)
#: ...or of a storage place anywhere in the line: "in the drawer", "on the shelf", "on the USB stick".
_STORAGE = re.compile(r"\b(?:drawer|box|cabinet|cupboard|shelf|fridge|freezer|bag|usb|stick|hard\s+drive|folder)\b",
                      re.IGNORECASE)
#: The line is a label for the cell: "Cell: H-cell", "Cell type = flow cell", "Setup - beaker cell".
_CELL_LABEL = re.compile(r"^[\W_]*(?:electrochemical\s+|echem\s+)?(?:cell(?:\s+type)?|set-?up|configuration|apparatus|reactor)"
                         r"\s*[:=–—-]", re.IGNORECASE)
_MEASURE_WORDS = (r"measur\w*|collect\w*|record\w*|acquir\w*|perform\w*|conduct\w*|carried\s+out|done|run|ran|runs|"
                  r"operat\w*|experiment\w*|spectr\w*|scans?|scanned|xas|xanes|exafs|herfd|electrochem\w*|in[\s-]situ|"
                  r"operando|samples?|electrodes?|cycl\w*|polari[sz]\w*|held|tested")
#: "... measured in a flow cell", "spectra collected with the H-cell", "samples were run in a beaker cell".
_MEASURED_IN = re.compile(rf"\b(?:{_MEASURE_WORDS})\b(?:\s+[\w'’-]+){{0,3}}?\s+(?:in|into|inside|with|using|via|on)\s+"
                          rf"(?:(?:a|an|the|our|same|this|that)\s+)?(?:[\w-]+\s+)?$", re.IGNORECASE)
#: "we used a flow cell", "using an H-cell", "assembled the beaker cell".
_USED = re.compile(r"\b(?:use[ds]?|using|assembl\w*|mount\w*|load\w*|built|installed|switched\s+to|chang\w*\s+to)"
                   r"\s+(?:(?:a|an|the|our|same|this|that|new)\s+)?(?:[\w-]+\s+)?$", re.IGNORECASE)
#: "The cell is a flow cell", "Cell was a flow cell".
_COPULA = re.compile(r"\b(?:is|was|were|are)\s+(?:(?:a|an|the)\s+)?(?:[\w-]+\s+){0,2}$", re.IGNORECASE)
#: a leading label ("Electrolyte:", "SYNTHETIC:") before a short header
_LEAD_LABEL = re.compile(r"^[\W_]*(?:[A-Za-z][\w ]{0,24}:\s*)?")
#: words that do not count toward a short header's modifiers
_FREE_WORDS = frozenset({"a", "an", "the", "our", "one", "this", "same", "in", "at", "inside", "into", "of", "for"})
#: how many modifier words a one-line header may put before the cell ("Custom PEEK flow cell", "0.1 M KOH in flow cell")
HEADER_MODIFIERS = 3


def _states_the_cell(sentence: str, before: str) -> bool:
    """The line is shaped like a statement of the cell: a label for it, a measurement made in or with it, "used a
    ...", "is a ...", or a short header that opens with at most :data:`HEADER_MODIFIERS` modifier words before it."""
    if _CELL_LABEL.match(sentence) or _MEASURED_IN.search(before) or _USED.search(before) or _COPULA.search(before):
        return True
    words = [w for w in re.findall(r"[\w.'’+/-]+", before[_LEAD_LABEL.match(before).end():])
             if w.casefold() not in _FREE_WORDS]
    return len(words) <= HEADER_MODIFIERS


def cell_named_in_passing(sentence: Any, term: Any) -> bool:
    """True when ``sentence`` (a logbook line the cell-type rule read) names the cell ``term`` only IN PASSING. Decided
    from POSITIVE markers first: a to-do or reminder lead, a verb of handling (kept, stored, rinsed, leaked, needs ...),
    or the cell as the object of a place word ("kept with the flow cell", "in the drawer"); then a line shaped like a
    statement of the cell (:func:`_states_the_cell`) is read; anything else is asked (``True``: no value, never a guess).
    When the term is not found in the line, nothing is judged (``False``)."""
    if not isinstance(sentence, str) or not isinstance(term, str) or not term.strip():
        return False
    at = sentence.casefold().find(term.casefold())
    if at < 0:
        return False
    before = sentence[:at]
    if _PASSING_LEAD.match(sentence) or _PASSING_VERB.search(sentence) or _STORAGE.search(sentence):
        return True
    if _PLACE_BEFORE.search(before) and not _MEASURED_IN.search(before):
        return True
    return not _states_the_cell(sentence, before)


def _passing_readings(candidate: Mapping) -> list[tuple[str, str]]:
    """``[(sentence, term)]`` of every file witness of ``candidate`` when EACH is a logbook cell-type reading that
    names the cell only in passing (:func:`cell_named_in_passing`); ``[]`` otherwise (one witness that states the
    cell is enough to keep the value). An AI interpretation is not file evidence and is not counted either way."""
    if candidate.get("target_field_path") != "context.electrochemistry.cell_type" or candidate.get("kind") != "field":
        return []
    witnesses = [e for e in candidate.get("evidence") or () if e.get("method") != "ai_interpretation"]
    out = []
    for e in witnesses:
        term = passing_witness_term(candidate, e)
        if term is None:
            return []
        out.append((str(e.get("literal_value")), term))
    return out


def passing_witness_term(candidate: Mapping, e: Mapping) -> str | None:
    """The cell term ONE witness of a cell-type candidate names only in passing (:func:`cell_named_in_passing`),
    or ``None`` when it is not a logbook cell-type reading or the sentence is about the cell. ``records`` cites such a
    witness as context, never as support for the value of record."""
    if candidate.get("target_field_path") != "context.electrochemistry.cell_type" or e.get("method") == "ai_interpretation":
        return None
    rule = _cell_type_rule_id()
    reading = next((n.get("to") for n in e.get("normalization") or ()
                    if n.get("rule_id") == rule and n.get("step") == "normalize" and isinstance(n.get("to"), Mapping)), None)
    if reading is None or not cell_named_in_passing(e.get("literal_value"), reading.get("term")):
        return None
    return str(reading.get("term"))


def passing_reading_value(candidate: Mapping) -> Any:
    """The value the logbook rule read from a sentence that names the cell only in passing (its ``derive`` step),
    for a candidate :func:`clear_passing_cell_mentions` cleared — what the IMPORT recorded, so a question's scope
    (DEC-91: read only from what the import recorded) and a regroup's partition do not move with this local hold.
    ``None`` for any other candidate."""
    if (candidate.get("state_basis") or {}).get("not_proposable_reason") != PASSING_MENTION_REASON:
        return None
    rule = _cell_type_rule_id()
    for e in candidate.get("evidence") or ():
        for n in e.get("normalization") or ():
            if n.get("rule_id") == rule and n.get("step") == "derive" and isinstance(n.get("to"), str):
                return n["to"]
    return None


#: the parser states a passing mention's value may be cleared from (never a conflict: that is the scientist's to settle)
_PASSING_CLEARABLE = (STATE_CANDIDATE_EXTRACTED, STATE_NEEDS_REVIEW)

PASSING_MENTION_REASON = (
    "The notes name this cell only in passing, in a sentence about something else (a to-do or a reminder, handling or "
    "storing the apparatus, or a line not shaped like a statement of the cell). It is not read as the cell type: "
    "it is kept as evidence and quoted, and no value is read from it (the engine proposed one; this local build does not)."
)


def passing_mention_summary(readings: Sequence[tuple[str, str]]) -> str:
    """The one-line ``not_proposable_summary`` of a cleared cell-type candidate: the sentence, quoted."""
    sentence, term = readings[0]
    shown = sentence if len(sentence) <= 160 else sentence[:159] + "…"
    return (f"the notes name a {term.strip().lower()} only in passing, in a sentence about something else ('{shown}'): "
            "no value is read from it.")


def clear_passing_cell_mentions(bundle: dict) -> list[str]:
    """Clear the value of every UNDECIDED cell-type candidate whose every file witness names the cell only in
    passing (:func:`_passing_readings`), in place; the ids cleared. The candidate keeps its evidence and literal;
    ``value`` becomes ``None``, held for review with :data:`PASSING_MENTION_REASON`. A candidate a scientist decided
    (confirmed, corrected, rejected) is never touched. Idempotent. Counts do not move (it was already held for
    review, or moves exactly as :func:`hold_beamtime_wide_statements` counts it)."""
    decision_of = conflict_ids_of = None
    cleared = []
    for c in bundle.get("candidates") or ():
        if (c.get("value") is None or c.get("target_field_path") != "context.electrochemistry.cell_type"
                or c.get("extracted_state") not in _PASSING_CLEARABLE):
            continue
        readings = _passing_readings(c)
        if not readings:
            continue
        if decision_of is None:  # built once, and only when a candidate needs them
            decision_of = _decisions_by_target(bundle.get("scientist_decisions") or ())
            conflict_ids_of = conflict_ids_by_candidate(bundle)
        d = candidate_decision(bundle, c, decision_of, conflict_ids_of)
        if d is not None and d.get("decision") not in NEUTRAL_DECISIONS:
            continue
        _clear_passing_mention(c, readings)
        cleared.append(c["candidate_id"])
    return cleared


def _clear_passing_mention(candidate: dict, readings: Sequence[tuple[str, str]]) -> None:
    sb = candidate["state_basis"]
    sb.update(review_status="needs_review", proposable=False, not_proposable_reason=PASSING_MENTION_REASON,
              not_proposable_summary=passing_mention_summary(readings))
    candidate["value"] = None
    candidate["extracted_state"] = STATE_NEEDS_REVIEW
    if candidate.get("value_state") in (STATE_CANDIDATE_EXTRACTED, *FILL_STATES):
        candidate["value_state"] = STATE_NEEDS_REVIEW
        candidate.pop("fill", None)
    candidate["eligibility_for_official_record"] = eligibility_for_official_record(
        candidate.get("value_state") or STATE_NEEDS_REVIEW, target_field_path=candidate.get("target_field_path"),
        value=None, writable_paths=frozenset())


def hold_beamtime_wide_statements(bundle: dict) -> list[str]:
    """Hold every extracted candidate :func:`beamtime_wide_statement` finds for review, in place; the ids
    held. Idempotent (a held candidate is no longer proposable). The counts a held value moves
    (``counts.candidate_extracted`` / ``needs_review``, ``readiness.blocking.needs_review``) move with it, so a
    READ-ONLY command that holds in memory (``cli``'s list/show/check, ``local_bundles.read_bundle``) shows
    what :func:`apply_derivations` would store, and the held bundle validates as the stored one does.
    r5 B1: then clears the value a sentence that names the cell only in passing gave
    (:func:`clear_passing_cell_mentions`), counted the same way."""
    held, moved, unfilled, unguessed = [], 0, 0, 0
    for c in bundle.get("candidates") or ():
        if c.get("extracted_state") == STATE_CANDIDATE_EXTRACTED and beamtime_wide_statement(c):
            was = c.get("value_state")
            _hold_for_review(c)
            moved += was == STATE_CANDIDATE_EXTRACTED and c.get("value_state") == STATE_NEEDS_REVIEW
            unfilled += was == STATE_FILLED and c.get("value_state") == STATE_NEEDS_REVIEW
            unguessed += was == STATE_GUESSED and c.get("value_state") == STATE_NEEDS_REVIEW
            held.append(c["candidate_id"])
    was = {c["candidate_id"]: c.get("value_state") for c in bundle.get("candidates") or ()
           if c.get("value_state") in (STATE_CANDIDATE_EXTRACTED, *FILL_STATES)}
    for cid in clear_passing_cell_mentions(bundle):
        # the ids returned stay the beamtime-wide holds (`held_statement` counts those)
        moved += was.get(cid) == STATE_CANDIDATE_EXTRACTED
        unfilled += was.get(cid) == STATE_FILLED
        unguessed += was.get(cid) == STATE_GUESSED
    counts = bundle.get("counts")
    if unguessed and isinstance(counts, dict) and isinstance(counts.get("guessed"), int):
        counts["guessed"] -= unguessed  # 1.22.0: a guessed value held for review is no longer a guess, nor eligible
    if (moved or unfilled or unguessed) and isinstance(counts, dict) and isinstance(counts.get("candidate_extracted"), int):
        counts["candidate_extracted"] -= moved
        counts["needs_review"] = int(counts.get("needs_review") or 0) + moved + unfilled + unguessed
        if unfilled and isinstance(counts.get("filled"), int):
            counts["filled"] -= unfilled  # 1.18.0: a filled value held for review is no longer filled, nor eligible
        readiness = bundle.get("readiness") or {}
        if (unfilled or unguessed) and isinstance(readiness.get("eligible_value_count"), int):
            readiness["eligible_value_count"] -= unfilled + unguessed
        blocking = readiness.get("blocking")
        if isinstance(blocking, dict):
            blocking["needs_review"] = counts["needs_review"]
    return held


#: the reasons a value is held for review by this local build, not by the engine (c6-a, r5 B1)
HELD_REASONS = frozenset({BEAMTIME_WIDE_REASON, PASSING_MENTION_REASON})

#: ``eligibility_rederived[].reason`` for a value a save HOLDS that the stored file gave as extracted (M2, c6-r).
BEAMTIME_WIDE_REDERIVED_REASON = "Held for review by this build; an older build stored it as an extracted value. " + BEAMTIME_WIDE_REASON
#: ...and for a cell-type value read from a sentence that names the cell only in passing (r5 B1)
PASSING_MENTION_REDERIVED_REASON = ("No value is read by this build; an older build stored it as an extracted value. "
                                    + PASSING_MENTION_REASON)


def held_statement(n: int) -> str:
    """The one line a save prints to stderr (and ``bundle check`` says) when it holds ``n`` such values."""
    return f"held {n} value(s) read only from a beamtime-wide notes sentence for review"


def log_beamtime_wide_holds(bundle: dict, stored: Mapping | None, *, to_version: str) -> list[str]:
    """Log in ``eligibility_rederived`` every candidate ``bundle`` now holds for review (:data:`BEAMTIME_WIDE_REASON`)
    that ``stored`` — the file AS STORED, read under the caller's lock — gives as an extracted value (an older
    build's bundle, held by :func:`hold_beamtime_wide_statements`); the ids logged. Run after
    :func:`apply_derivations`, so ``value_state`` and ``eligible_now`` are what is written. The per-value log, not
    ``format_upgrades``: the hold moves stored states value by value and changes no format or writable path (a
    ``format_upgrades`` entry marks a format upgrade done and drives the composition's disclosure rule)."""
    if not stored:
        return []
    was = {c.get("candidate_id"): c for c in stored.get("candidates") or () if isinstance(c, Mapping)
           and c.get("extracted_state") == STATE_CANDIDATE_EXTRACTED and (beamtime_wide_statement(c) or _passing_readings(c))}
    if not was:
        return []
    from datetime import datetime, timezone

    at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    decision_of = _decisions_by_target(bundle.get("scientist_decisions") or ())
    log = bundle.setdefault("eligibility_rederived", [])
    logged = []
    for c in bundle.get("candidates") or ():
        before = was.get(c["candidate_id"])
        if before is None or (c.get("state_basis") or {}).get("not_proposable_reason") not in HELD_REASONS:
            continue
        d = candidate_decision(bundle, c, decision_of)
        log.append({"kind": "candidate", "id": c["candidate_id"], "target_field_path": c.get("target_field_path") or "",
                    "from_format_version": str(stored.get("format_version")), "to_format_version": to_version,
                    "rederived_utc": at, "value_state": c["value_state"],
                    "eligible_before": bool((before.get("eligibility_for_official_record") or {}).get("eligible")),
                    "eligible_now": bool(c["eligibility_for_official_record"]["eligible"]),
                    "decision_id": (d or {}).get("decision_id"),
                    "reason": (PASSING_MENTION_REDERIVED_REASON if c["state_basis"]["not_proposable_reason"] == PASSING_MENTION_REASON
                               else BEAMTIME_WIDE_REDERIVED_REASON)})
        logged.append(c["candidate_id"])
    return logged


# --- the builder -----------------------------------------------------------------


class BundleBoundsExceeded(ValueError):
    """The reading cannot be expressed inside the bundle's bounds. Nothing is written."""


#: The classifier id stamped on a source the analysis-file readers recognised (``.larix``,
#: ``.pxp``): decided by the file's own extension AND whether its structure could be read.
ANALYSIS_CLASSIFIER_ID = "local_import_analysis_file_classifier_v1"
#: ``scope`` of an ``extended_context`` entry read from an analysis file. Such an entry has no
#: ``run_id`` and no ``processed_output_id``: an analysis file is never a run, never a record
#: group and never a processed output.
ANALYSIS_SCOPE = "analysis_file"


#: ``unread_files[].reason_code`` of a ``.zip`` found among the members of a ZIP given AS THE ROOT (2026-11-09).
#: The engine opens a ZIP inside a FOLDER one level deep (§21) but never a ZIP inside a ZIP root, and the row
#: used to carry the generic "no reader for this kind of source" text, which wrongly said ZIPs cannot be read.
ZIP_INSIDE_ZIP_REASON_CODE = "zip_inside_zip_not_opened"
ZIP_INSIDE_ZIP_REASON = (
    "This ZIP is inside the ZIP that was imported, and a ZIP inside a ZIP is not opened, so none of its files "
    "were read. To read them, unzip the imported ZIP and import the unzipped folder instead: a ZIP inside a "
    "folder is opened."
)
#: The code a not-opened inner ZIP's row has before it is named: the engine has no reader for a ``.zip``. Only
#: that one is renamed; a row the engine refused for a reason of its own keeps that reason.
_ZIP_INSIDE_ZIP_REPLACES = frozenset({"no_reader_for_source_type"})


def _zip_inside_zip_rows(generic: Any, unread: list[dict], sources: list[dict]) -> None:
    """For a ZIP ROOT only: name each inner ZIP's unread row for what it is (:data:`ZIP_INSIDE_ZIP_REASON_CODE`).

    Only a member whose bytes OPEN as a ZIP (``generic.zip_members``, decided on the staged bytes by the test a
    folder import's nested walk passes) is renamed, since only that one an import of the unzipped folder opens; a
    ``.zip``-named file that is not a ZIP keeps the row it had. The row must be a real member's (it has a
    ``source_id``) that no reader read. Its source's ``reader.refused_reason`` is set to the same sentence, so
    ``bundle show source`` and ``unread_files`` say one thing; the row stays, and nothing else changes."""
    openable = set(getattr(generic, "zip_members", None) or ())
    if not openable:
        return
    by_sid = {s.get("source_id"): s for s in sources}
    for row in unread:
        if (row.get("source_id") and row.get("relative_path") in openable
                and row.get("reason_code") in _ZIP_INSIDE_ZIP_REPLACES):
            row["reason_code"] = ZIP_INSIDE_ZIP_REASON_CODE
            row["reason"] = ZIP_INSIDE_ZIP_REASON
            src = by_sid.get(row["source_id"])
            if src is not None and not (src.get("reader") or {}).get("content_read"):
                src["reader"]["refused_reason"] = ZIP_INSIDE_ZIP_REASON


def zip_inside_zip_count(bundle: Mapping) -> int:
    """How many ZIPs inside an imported ZIP were listed and not opened (``unread_files`` rows)."""
    return sum(1 for u in bundle.get("unread_files") or () if u.get("reason_code") == ZIP_INSIDE_ZIP_REASON_CODE)


def _staging_failure_rows(generic: Any, unread: list[dict]) -> None:
    """A ZIP member (of a ZIP inside the folder, or of a ZIP given as the root) the generic readers were
    never given (it could not be staged, or its staged bytes did not match the walk's digest) stays in
    ``unread_files`` with that reason rather than the generic "no reader for this type"."""
    by_path = {u["relative_path"]: u for u in unread}
    for failure in getattr(generic, "staging_failures", None) or ():
        row = by_path.get(failure.get("relative_path"))
        if row is not None:
            row["reason_code"] = "member_not_staged"
            row["reason"] = str(failure.get("reason") or "the member was not offered to the readers")


def _analysis_file_context(
    generic: Any,
    sources: list[dict],
    unread: list[dict],
    readers_seen: set[str],
    classifiers_seen: set[str],
) -> list[dict]:
    """Record what the analysis-file readers (Larch session, Igor experiment) found.

    Mutates ``sources`` (each file's classification and reader block) and ``unread`` (a file the
    reader could not open stays listed, now with ``reader_refused`` and the reader's own
    reason), and returns the ``extended_context`` entries. EVIDENCE ONLY: every entry is
    ``source_recorded`` with a verbatim literal and a locator, none maps to an official field,
    and none carries a run or a processed output.
    """
    by_path = {s["relative_path"]: s for s in sources}
    unread_by_path = {u["relative_path"]: u for u in unread}
    entries: list[dict] = []
    for af in getattr(generic, "analysis_files", None) or ():
        src = by_path.get(af.relative_path)
        if src is None:
            continue
        sid = src["source_id"]
        classifiers_seen.add(ANALYSIS_CLASSIFIER_ID)
        src["classification"] = {
            "source_type": f"analysis_file:{af.kind}",
            "reason": (
                "a scientist's analysis file, by its extension. It is evidence about their "
                "processing, never a run, a record group or a processed output."
            ),
            "confidence": "content" if af.refused_reason is None else "path",
            "overridable": True,
            "classifier_id": ANALYSIS_CLASSIFIER_ID,
        }
        if af.refused_reason is not None:
            src["reader"] = {
                "reader_id": af.reader_id,
                "content_read": False,
                "statements_read": 0,
                "statements_suppressed": 0,
                "partial": False,
                "skipped_total": 0,
                "refused_reason": af.refused_reason,
            }
            row = unread_by_path.get(af.relative_path)
            if row is not None:
                row["source_type"] = src["classification"]["source_type"]
                row["reason_code"] = "reader_refused"
                row["reason"] = af.refused_reason
            continue
        readers_seen.add(af.reader_id)
        src["reader"] = {
            "reader_id": af.reader_id,
            "content_read": True,
            "statements_read": len(af.entries),
            "statements_suppressed": af.suppressed_total,
            "partial": af.partial,
            "skipped_total": af.skipped_total,
            "refused_reason": None,
        }
        for n, e in enumerate(af.entries, 1):
            entries.append(
                {
                    "entry_id": f"{af.reader_id}:{sid}#{n}",
                    "concept": str(e["concept"]),
                    "raw_literal": e["literal"],
                    "source_id": sid,
                    "relative_path": _safe_relative(af.relative_path),
                    "locator": e["locator"],
                    "normalized_value": None,
                    "unit": None,
                    "normalization_rule_id": None,
                    "parser_id": af.reader_id,
                    "scope": ANALYSIS_SCOPE,
                    "official_path": None,
                    "value_state": STATE_SOURCE_RECORDED,
                    "is_official_field_value": False,
                    "run_id": None,
                }
            )
    return entries


# --- what a reader did with each source (c8-b) -----------------------------------------------------------
#: ``unread_files`` keeps its meaning (a file NO reader claimed). A file a run reader CLAIMED but never opened — a
#: scan's companion (``.rgn``/``.det``/``.exp``, a same-named folder's files, the ``binary/`` original) — is
#: listed apart with this reason code (``bundle list <dir> unread --all``), never counted as unread.
NOT_OPENED_REASON_CODE = "companion_not_opened"
#: A companion's role by suffix, as the SSRL XDC reader names it (``readers.ssrl_xdc.COMPANION_ROLES``).
_COMPANION_ROLES = {".rgn": "region", ".det": "detector", ".exp": "experiment"}
_COMPANION_ROLE_WORDS = {"region": "region file", "detector": "detector file", "experiment": "experiment file",
                         "binary_original": "binary original of a scan", "other_context": "context file"}


def _companion_role(rel: str) -> str:
    p = PurePosixPath(rel)
    if p.parent.name == "binary":
        return "binary_original"
    return _COMPANION_ROLES.get(p.suffix.lower(), "other_context")


def generic_source_uses(bundle: Mapping) -> dict[str, dict]:
    """``source_id -> how a generic run reader used it``, derived from the runs and processed outputs alone (so an
    older bundle, whose stored reader block says "no reader", is described correctly too): ``{"as": "scan" |
    "companion" | "processed_output", "reader_id", "run_id" | "processed_output_id", "role"}``. The first use wins."""
    sid_of = {s.get("relative_path"): s.get("source_id") for s in bundle.get("sources") or ()}
    out: dict[str, dict] = {}
    for r in bundle.get("runs") or ():
        reader = (r.get("reader") or {}).get("reader_id")
        if not reader:
            continue  # an engine run: its sources' own reader blocks already say what read them
        for sc in r.get("scans") or ():
            sid = sc.get("source_id") or sid_of.get(sc.get("relative_path"))
            if sid:
                out.setdefault(sid, {"as": "scan", "reader_id": reader, "run_id": r["run_id"],
                                     "scan_index": sc.get("scan_index")})
        for rel in (r.get("other_relationships") or {}).get("companions") or ():
            sid = sid_of.get(rel)
            if sid:
                out.setdefault(sid, {"as": "companion", "reader_id": reader, "run_id": r["run_id"],
                                     "role": _companion_role(str(rel))})
    for po in bundle.get("processed_outputs") or ():
        reader = (po.get("reader") or {}).get("reader_id")
        for f in po.get("files") or ():
            sid = f.get("source_id") or sid_of.get(f.get("relative_path"))
            if sid and reader:
                out.setdefault(sid, {"as": "processed_output", "reader_id": reader,
                                     "processed_output_id": po.get("processed_output_id")})
    return out


def _says_no_reader(block: Mapping) -> bool:
    return not block.get("reader_id") and not block.get("content_read")


def source_reader_block(bundle: Mapping, src: Mapping, uses: Mapping[str, dict] | None = None,
                        statements: Mapping[str, int] | None = None) -> dict:
    """The source's ``reader`` block, corrected when a generic run reader READ it (a scan, a processed output) or
    claimed it without opening it (a companion) but the stored block still says no reader read anything (every
    bundle before c8-b). Same keys as the stored block (``bundle-v1``); a block that names a reader is returned as
    stored. ``statements``: the evidence statements kept per source id from that reader (counted when omitted)."""
    block = dict(src.get("reader") or {})
    use = (uses if uses is not None else generic_source_uses(bundle)).get(src.get("source_id"))
    if use is None or not _says_no_reader(block):
        return block
    if statements is None:
        statements = _kept_statements(bundle, use["reader_id"], {src.get("source_id")})
    kept = int(statements.get(src.get("source_id"), 0))
    if use["as"] == "companion" and not kept:  # a run's own `.exp` whose DATA_FILE line was read is a read file
        return {**block, "reader_id": None, "content_read": False,
                "refused_reason": (f"No reader opened this file: {use['reader_id']} kept it beside run {use['run_id']} as its "
                                   f"{_COMPANION_ROLE_WORDS.get(use.get('role'), 'context file')} (its name, size and digest "
                                   "are recorded; its contents are not read).")}
    return {**block, "reader_id": use["reader_id"], "content_read": True,
            "statements_read": int(block.get("statements_read") or 0) + kept, "refused_reason": None}


def _kept_statements(bundle: Mapping, reader_id: str | None, sids: set | None = None) -> dict[str, int]:
    out: dict[str, int] = {}
    for e in bundle.get("extended_context") or ():
        sid = e.get("source_id")
        if (reader_id is None or e.get("parser_id") == reader_id) and (sids is None or sid in sids):
            out[sid] = out.get(sid, 0) + 1
    return out


def source_read_as(bundle: Mapping, src: Mapping, uses: Mapping[str, dict] | None = None) -> dict | None:
    """For ``bundle show source``: which reader read this file and what it gave, in plain words — the run it is a
    scan of (and the candidates its statements back, by id and field: no value), the processed output it is part
    of, or the run it was kept beside unopened. ``None`` for a file no generic run reader touched."""
    sid = src.get("source_id")
    use = (uses if uses is not None else generic_source_uses(bundle)).get(sid)
    if use is None:
        return None
    kept = _kept_statements(bundle, use["reader_id"], {sid}).get(sid, 0)
    if use["as"] == "companion" and kept:
        return {"reader_id": use["reader_id"], "as": "companion", "role": use.get("role"), "run_id": use["run_id"],
                "opened": True, "gave": [f"{kept} statement(s) kept as evidence (extended context): the run's base name "
                                         "(DATA_FILE), used only to offer merge candidates"]}
    if use["as"] == "companion":
        return {"reader_id": None, "kept_by": use["reader_id"], "as": "companion", "role": use.get("role"),
                "run_id": use["run_id"], "opened": False,
                "statement": (f"Kept beside run {use['run_id']} as its "
                              f"{_COMPANION_ROLE_WORDS.get(use.get('role'), 'context file')}; no reader opened it. "
                              f"Not counted as unread: `isaac bundle list <dir> unread --all` lists these files.")}
    backs = sorted({(c["candidate_id"], c.get("target_field_path")) for c in bundle.get("candidates") or ()
                    for e in c.get("evidence") or () if e.get("source_id") == sid and e.get("method") == "deterministic_parser"})
    gave = [f"{kept} statement(s) from its header kept as evidence (extended context)"]
    if use["as"] == "scan":
        gave.insert(0, f"scan {use.get('scan_index')} of run {use['run_id']}" if use.get("scan_index") is not None
                    else f"a scan of run {use['run_id']}")
    else:
        gave.insert(0, f"a file of processed output {use['processed_output_id']} (a reference result, not a run)")
    gave += [f"evidence for {cid} ({path})" for cid, path in backs[:10]]
    out = {"reader_id": use["reader_id"], "as": use["as"], "opened": True, "gave": gave,
           **({"run_id": use["run_id"]} if use.get("run_id") else {}),
           **({"processed_output_id": use["processed_output_id"]} if use.get("processed_output_id") else {})}
    if len(backs) > 10:
        out["candidates_more"] = len(backs) - 10
    return out


def files_not_opened(bundle: Mapping) -> list[dict]:
    """The files a run reader claimed but no reader opened (companions and binary originals), as ``unread_files``-
    shaped rows with :data:`NOT_OPENED_REASON_CODE`, in source order. Never part of ``unread_files``."""
    uses = generic_source_uses(bundle)
    unread = {u.get("source_id") for u in bundle.get("unread_files") or ()}
    rows = []
    for s in bundle.get("sources") or ():
        use = uses.get(s.get("source_id"))
        if use is None or use["as"] != "companion" or s.get("source_id") in unread or (s.get("reader") or {}).get("content_read"):
            continue
        rows.append({"relative_path": s.get("relative_path"), "source_id": s.get("source_id"),
                     "source_type": (s.get("classification") or {}).get("source_type"),
                     "reason_code": NOT_OPENED_REASON_CODE,
                     "reason": source_reader_block(bundle, s, uses)["refused_reason"],
                     "run_id": use["run_id"], "role": use.get("role"), "kept_by": use["reader_id"], "local_only": True})
    return rows


def _mark_generic_reads(bundle: dict, statements_by_path: Mapping[str, int]) -> None:
    """At build: every source a generic run reader read or kept gets the reader block that says so
    (:func:`source_reader_block`), its statement count from everything that reader read in it."""
    uses = generic_source_uses(bundle)
    by_sid = {s["source_id"]: s for s in bundle["sources"]}
    counts = {sid: int(statements_by_path.get(by_sid[sid]["relative_path"], 0)) for sid in uses if sid in by_sid}
    for sid, use in uses.items():
        src = by_sid.get(sid)
        if src is not None:
            src["reader"] = source_reader_block(bundle, src, uses, counts)


def _split_locator(locator: str, archive_paths: Sequence[str]):
    from ..bl15 import reconstruct as rc  # local: bl15 imports historical_import

    return rc.split_statement_locator(locator, archive_paths)


def _candidate_record(c, *, bundle_cid: str, run_id: str | None, key: str, evidence: list[dict], total: int, writable) -> dict:
    """ONE bundle candidate from ONE engine :class:`SemanticCandidate` and its evidence window —
    the single shape every candidate has, whichever rule produced it."""
    extracted = _extracted_state_of(c)
    state = derive_value_state(extracted, decision=None, interpreted=False)
    distinct: list = []
    for e in evidence:
        if e["literal_value"] not in distinct:
            distinct.append(e["literal_value"])
    literals = distinct[:MAX_OBSERVED_LITERALS]
    record = {
        "candidate_id": bundle_cid,
        "engine_candidate_id": c.candidate_id,
        "kind": c.kind,
        "run_id": run_id,
        "scope": "run" if run_id else "beamtime",
        "statement_key": key,
        "target_field_path": c.target_field_path,
        "target_write_scope": _target_scope(c.target_field_path) or UPSTREAM_TARGET_FIELDS.get(c.target_field_path) or LOCAL_ANSWER_FIELDS.get(c.target_field_path),
        "value": c.proposed_value,
        "observed_literals": literals,
        # THE CAP IS STATED, never silent (review L3).
        "observed_literals_total": len(distinct),
        "observed_literals_truncated": len(distinct) > len(literals),
        # THE ONE INDEX SPACE for choosing a reading: the engine's RAW
        # disagreement readings, in order, duplicates kept (review L3).
        "readings": [r.get("value") for r in c.disagreement],
        "standing_resolution": dict(c.standing_resolution) if c.standing_resolution else None,
        "extracted_state": extracted,
        "value_state": state,
        "state_basis": {
            "review_status": c.review_status,
            "agreement": c.agreement,
            "determinism": c.determinism,
            "proposable": c.proposable,
            "unresolved_reason": c.unresolved_reason,
            "not_proposable_reason": c.not_proposable_reason,
            "not_proposable_summary": _local_plain_reason(c),
            "resolved_by_rule": c.resolved_by_rule,
        },
        "rule": c.rule,
        "evidence": evidence,
        "evidence_total": total,
        "evidence_truncated": total > len(evidence),
        "distinct_sources": c.distinct_sources,
        "variation": (
            {
                "basis": c.variation_basis,
                "rows_total": c.variation_total if c.variation_total is not None else len(c.variation),
                "scans": c.variation_scans,
                "rows": [dict(v) for v in c.variation],
            }
            if c.variation
            else None
        ),
        "eligibility_for_official_record": eligibility_for_official_record(
            state,
            target_field_path=c.target_field_path,
            value=c.proposed_value,
            writable_paths=writable,
        ),
    }
    if extracted == STATE_CANDIDATE_EXTRACTED and beamtime_wide_statement(record):
        _hold_for_review(record)  # a beamtime-wide notes statement is context, not this run's value
    if record["value"] is not None and record["extracted_state"] in _PASSING_CLEARABLE and (readings := _passing_readings(record)):
        _clear_passing_mention(record, readings)  # r5 B1: a cell named only in passing gives no value
    return record


# --- what the build applies vs what the files show (2026-10-29) ----------------------------------
#
# The engine reads every import with ONE acquisition system and ONE naming convention, both
# BL15-2's (`bl15.signals.BL152_VORTEX`, `bl15.profiles`), whatever the files are. Their ids
# name CODE and stay. Their display names named a beamline, so a Beamline 4-3 or 6-2c bundle
# read as if its data were BL15-2 exports. A name is now shown only where the facility hint
# would show it (`suggestions.facility_hints`, DEC-88): when some run's scan headers carry
# the system's detector column names. Column names are still not proof of the beamline, and
# the statement says so. The hosted engine and its state are untouched.

ACQUISITION_SYSTEM_APPLIED_AS = "build_default"
#: A filename-token statement's locator prefix (`bl15.filenames`).
_FILENAME_TOKEN_LOCATOR = "filename token "


def acquisition_system_observed(bundle: Mapping, system: Mapping) -> tuple[int, list[str]]:
    """``(runs, column names)``: how many runs' scan headers name one of ``system``'s detector
    columns, read from each run's channel summary (``signal_selection.channels[].scans_present``,
    the ``#L`` header of its scans) and its ``detector_column`` statements' literals."""
    wanted = set(system.get("candidate_channels") or ())
    if not wanted:
        return 0, []
    detector_literals: dict[str | None, set[str]] = {}
    for c in bundle.get("candidates") or ():
        if c.get("statement_key") == "detector_column":
            seen = {str(v) for v in (c.get("observed_literals") or ())} | ({str(c["value"])} if c.get("value") is not None else set())
            detector_literals.setdefault(c.get("run_id"), set()).update(seen & wanted)
    runs, names = 0, set()
    for r in bundle.get("runs") or ():
        found = set(detector_literals.get(r["run_id"], ()))
        sel = r.get("signal_selection") or {}
        if sel.get("system_id") == system.get("system_id"):
            found |= {ch.get("channel") for ch in sel.get("channels") or () if ch.get("scans_present") and ch.get("channel") in wanted}
        if found:
            runs += 1
            names |= found
    return runs, sorted(names)


def _acquisition_system_section(engine_system: Mapping, runs_seen: int, columns: list[str]) -> dict:
    """``experiment.acquisition_system``: the system this build applies to every import, its
    name only when some run's scan headers carry its column names, and what was seen."""
    system = {k: v for k, v in dict(engine_system).items() if k in {"system_id", "display_name", "candidate_channels"}}
    channels = ", ".join(str(c) for c in system.get("candidate_channels") or ()) or "none listed"
    if runs_seen:
        statement = (
            "The acquisition system this build reads every import with; system_id names that code. "
            f"{runs_seen} run(s)' scan headers have its detector column names ({', '.join(columns)}): "
            "column naming only, not proof of the beamline."
        )
    else:
        system.pop("display_name", None)
        statement = (
            "The acquisition system this build reads every import with; system_id names that code, "
            f"not these files. No run's scan headers have its detector column names ({channels}), so "
            "its name is not shown."
        )
    system.update({
        "applied_as": ACQUISITION_SYSTEM_APPLIED_AS,
        "runs_with_its_columns": runs_seen,
        "columns_seen": list(columns),
        "statement": statement,
    })
    return system


# --- the acquisition fingerprint: a beamline HINT from the SPEC headers (r5d H2) -------------------
#
# A folder's name is one hint about the beamline. The SPEC headers give another: the account the SPEC
# session ran under (`#C spec  User = <account>`) and the detector column names (`#L`). Each known
# fingerprint below was measured on SPEC files of that beamline (account and column names only). A match
# is a HINT, never an answer: an account or a column name can move between beamlines. The build still
# applies its one default acquisition system; when the fingerprint names another beamline, the bundle says
# so plainly and the beamline question quotes both hints. The scientist says which beamline it was.

ACQUISITION_FINGERPRINT_RULE_ID = "spec_acquisition_fingerprint_v1"
#: ``(fingerprint_id, facility, beamline, SPEC accounts, detector columns, system_id of the build's system
#: it describes or None)``. Accounts are compared case-folded, after any ``DOMAIN\\`` prefix.
ACQUISITION_FINGERPRINTS: tuple[dict, ...] = (
    {"fingerprint_id": "ssrl_bl152_spec", "facility": "SSRL", "beamline": "BL15-2", "branch_stated": True,
     "spec_accounts": ("specadm", "fifteen"), "channels": ("vortDT", "vortDT2", "vortDT3", "vortDT4"),
     "system_id": "ssrl_bl152_spec_vortex_channels"},
    {"fingerprint_id": "ssrl_bl62_spec", "facility": "SSRL", "beamline": "BL6-2", "branch_stated": False,
     "spec_accounts": ("b_user62",), "channels": ("FF1", "FF2", "FF3", "DTC_FF1", "DTC_FF2", "DTC_FF3"),
     "system_id": None},
)
_SPEC_USER_LITERAL = re.compile(r"(?i)^\s*spec\s+user\s*=\s*(.*?)\s*$")
_MAX_FINGERPRINT_ACCOUNTS = 20


def spec_account(literal: Any) -> str | None:
    """The account a ``#C spec  User = <account>`` literal names, as written (``None`` for another literal)."""
    m = _SPEC_USER_LITERAL.match(str(literal or ""))
    return (m.group(1) or None) if m else None


def _account_key(account: str) -> str:
    return account.replace("/", "\\").rsplit("\\", 1)[-1].strip().casefold()


# --- what is not a disagreement (1.16.0; audit of 18 Nov 2026, rules 2 and 5) ------------------------------------------

#: A SPEC ``#C`` line is an EVENT LOG entry: ``#C <date>.  do run3.mac.`` (a macro started), ``#C <date>.  gap reset
#: from A to B.`` (a motor redefined). Two such lines are two events, never two readings of one field; the session
#: line (``#C spec  User = <account>``) and any other line still state a reading, and two different ones still
#: disagree.
COMMENT_EVENT_RULE_ID = "isaac.import.comment_lines_are_events.v1"
#: A position the header reads back and the macro commanded, equal within the motor's resolution (1e-3 of its unit:
#: ``Sx -21.2782`` and ``Sx -21.27825``), is one position, not two. Positions further apart (another spot) still
#: disagree, as before.
POSITION_RESOLUTION_RULE_ID = "isaac.import.position_within_motor_resolution.v1"
#: An acquisition whose own ``#C`` lines name a macro that ran it (``do run3.mac``) was macro-driven: when no macro in
#: the import declares it (the macro's text may have been overwritten since; nothing here checks that), that is no
#: "acquired, never declared" conflict.
MACRO_RUN_LINE_RULE_ID = "isaac.import.macro_run_line.v1"
NOT_A_CONFLICT_RULES = (COMMENT_EVENT_RULE_ID, POSITION_RESOLUTION_RULE_ID, MACRO_RUN_LINE_RULE_ID)
POSITION_RESOLUTION = 1e-3
NOT_A_CONFLICT_REASONS = {
    COMMENT_EVENT_RULE_ID: (f"{COMMENT_EVENT_RULE_ID}: these SPEC comment lines are an event log (a macro started, a "
                            "motor redefined), not competing readings of one value; they are kept as evidence."),
    POSITION_RESOLUTION_RULE_ID: (f"{POSITION_RESOLUTION_RULE_ID}: the positions agree within the motor's resolution "
                                  f"({POSITION_RESOLUTION:g} of its unit), so they are one position, kept as evidence."),
    MACRO_RUN_LINE_RULE_ID: (f"{MACRO_RUN_LINE_RULE_ID}: a macro named in its own comment line ran it; no macro in the "
                             "import declares it, which is not a conflict."),
}
#: ``counts`` key: the engine disagreements these rules do not make conflicts (their conflict ids stay unused)
NOT_A_CONFLICT_COUNT = "disagreements_not_conflicts"


def not_a_conflict_text(n: int) -> str:
    return (f"{n} disagreement(s) the engine found are not conflicts ({', '.join(NOT_A_CONFLICT_RULES)}): comment lines "
            "that are events, positions equal within motor resolution, macro-driven runs no macro still declares. "
            "Their readings stay evidence on their candidates.")
#: the event verbs, after the date: `do <macro>` and `<motor> reset from <a> to <b>` (review of PR 346, I2: any other
#: dated line, `potential set to 1.2 V` or `changed sample to B`, is still a reading)
_EVENT_LINE = re.compile(r"^\w{3}\s+\w{3}\s+\d{1,2}\s+\d{1,2}:\d{2}:\d{2}\s+\d{4}\.\s+"
                         r"(?:do\s+\S+?\.?|\S+\s+reset\s+from\s+\S+\s+to\s+\S+?\.?)\s*$")
_POSITION_READING = re.compile(r"^\s*(\S+)\s+([-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?)\s*$")
_MACRO_RUN_LINE = re.compile(r"^\w{3}\s+\w{3}\s+\d{1,2}\s+\d{1,2}:\d{2}:\d{2}\s+\d{4}\.\s+do\s+\S+")


def macro_driven_paths(evidence_by_source: Mapping[str, Sequence]) -> set[str]:
    """The files whose own ``#C`` lines say a macro ran them (:data:`MACRO_RUN_LINE_RULE_ID`)."""
    return {path for path, items in evidence_by_source.items()
            if any(getattr(i, "concept", None) == "spec_user_string" and _MACRO_RUN_LINE.match(str(getattr(i, "raw_literal", "") or ""))
                   for i in items)}


def _one_position(numbers: Sequence[float]) -> bool:
    """Whether ``numbers`` are one position: their whole spread (max - min) is under :data:`POSITION_RESOLUTION`
    (never a chain of small steps: review of PR 346)."""
    return max(numbers) - min(numbers) < POSITION_RESOLUTION - 1e-12


def not_a_conflict(key: Any, readings: Sequence[Any], engine_conflict: Mapping | None = None, *,
                   macro_driven: bool = False) -> str | None:
    """The rule (:data:`NOT_A_CONFLICT_RULES`) by which an engine disagreement is NOT a conflict, or ``None``. The
    readings stay evidence on their candidate; only the conflict (and its question) is not made."""
    if isinstance(engine_conflict, Mapping) and engine_conflict.get("kind") == "acquired_never_declared":
        return MACRO_RUN_LINE_RULE_ID if macro_driven else None
    if key == "spec_user_string":
        settings = {str(r) for r in readings if not _EVENT_LINE.match(str(r or ""))}
        return COMMENT_EVENT_RULE_ID if len(settings) <= 1 else None
    if key in ("sample_position", "motor_position"):
        by_motor: dict[str, list[float]] = {}
        for r in readings:
            m = _POSITION_READING.match(str(r or ""))
            if not m:
                return None  # a reading that is not `<motor> <number>`: compared as the engine compared it
            by_motor.setdefault(m.group(1), []).append(float(m.group(2)))
        if by_motor and all(_one_position(v) for v in by_motor.values()):
            return POSITION_RESOLUTION_RULE_ID
    return None


def acquisition_fingerprint(evidence_by_source: Mapping[str, Sequence]) -> dict | None:
    """``experiment.acquisition_system.fingerprint``: the SPEC accounts and the known fingerprints' detector
    columns the SPEC headers state, and each known fingerprint they match (:data:`ACQUISITION_FINGERPRINTS`).
    ``None`` when no SPEC header states an account or a known column."""
    accounts: dict[str, set[str]] = {}
    channels: dict[str, set[str]] = {}
    known = {ch for fp in ACQUISITION_FINGERPRINTS for ch in fp["channels"]}
    for path, items in evidence_by_source.items():
        for item in items:
            concept = getattr(item, "concept", None)
            if concept == "spec_user_string":
                account = spec_account(getattr(item, "raw_literal", None))
                if account:
                    accounts.setdefault(account, set()).add(path)
            elif concept == "detector_column" and getattr(item, "raw_literal", None) in known:
                channels.setdefault(item.raw_literal, set()).add(path)
    if not accounts and not channels:
        return None
    matches = []
    for fp in ACQUISITION_FINGERPRINTS:
        wanted = {a.casefold() for a in fp["spec_accounts"]}
        seen_accounts = sorted(a for a in accounts if _account_key(a) in wanted)
        seen_channels = [c for c in fp["channels"] if c in channels]
        if not seen_accounts and not seen_channels:
            continue
        matches.append({
            "fingerprint_id": fp["fingerprint_id"], "facility": fp["facility"], "beamline": fp["beamline"],
            "branch_stated": fp["branch_stated"], "system_id": fp["system_id"],
            "accounts_seen": seen_accounts, "account_files": len(set().union(*(accounts[a] for a in seen_accounts))),
            "channels_seen": seen_channels, "channel_files": len(set().union(*(channels[c] for c in seen_channels))),
        })
    return {
        "rule_id": ACQUISITION_FINGERPRINT_RULE_ID,
        "spec_accounts": [{"literal": a, "files": len(p)} for a, p in sorted(accounts.items(), key=lambda kv: (-len(kv[1]), kv[0]))][
            :_MAX_FINGERPRINT_ACCOUNTS],
        "channels_seen": sorted(channels),
        "matches": matches,
    }


def fingerprint_said(m: Mapping) -> str:
    """One match in words: what the SPEC headers state, and whose data it was measured on."""
    parts = []
    if m.get("accounts_seen"):
        parts.append("the SPEC account " + " / ".join(f"'{a}'" for a in m["accounts_seen"])
                     + f" in {m.get('account_files')} file(s)")
    if m.get("channels_seen"):
        parts.append("the detector columns " + ", ".join(m["channels_seen"]) + f" in {m.get('channel_files')} file(s)")
    where = f"{m['facility']} {m['beamline']} data" + ("" if m.get("branch_stated") else " (branch not stated)")
    return f"{' and '.join(parts)}, as in {where}"


def _fingerprint_section(fp: dict, system: Mapping, folder_label: str | None) -> dict:
    """``fp`` with whether it agrees with the build's default system, and a plain statement."""
    from .template import beamline_form  # local: template imports bundle

    ids = {m["system_id"] for m in fp["matches"]}
    fp["contradicts_build_default"] = bool(fp["matches"]) and system.get("system_id") not in ids
    names = sorted({m["beamline"] for m in fp["matches"]})
    said = "; ".join(fingerprint_said(m) for m in fp["matches"])
    if not fp["matches"]:
        fp["statement"] = ("The SPEC headers name no account or column of a known beamline fingerprint, so they give "
                           "no beamline hint.")
        return fp
    statement = f"The SPEC headers state {said}."
    if len(names) > 1:
        statement += f" They match more than one beamline ({', '.join(names)})."
    folder_beamline = _folder_beamline(folder_label)
    if folder_beamline and not any(_beamline_agrees(m, folder_beamline) for m in fp["matches"]):
        fp["disagrees_with_folder_name"] = {"folder_name": folder_label, "beamline": folder_beamline,
                                            "compared_as": beamline_form(folder_beamline)}
        statement += f" The folder's name '{folder_label}' names '{folder_beamline}': the two hints disagree."
    if fp["contradicts_build_default"]:
        statement += (" This build still reads every import with its default BL15-2 acquisition system and naming "
                      "convention, which these headers do not match.")
    if fp.get("disagrees_with_folder_name") or len(names) > 1:
        fp["statement"] = statement + (" Both are hints, never answers: the scientist says which beamline it was "
                                       "(the beamline question).")
    else:
        # 1.20.0 (DEC-98): where the folder's name names the same facility and beamline, the two together are the
        # evidence of isaac.fill.facility_from_folder.v1; alone, the headers are a hint
        fp["statement"] = statement + (" Where the folder's name names the same facility and beamline, "
                                       f"{FILL_FACILITY_RULE_ID} fills them, for the scientist to review at the end; "
                                       "otherwise this is a hint, never an answer, and the scientist says which "
                                       "beamline it was (the beamline question).")
    return fp


_FOLDER_BEAMLINE = re.compile(r"(?i)(?<![a-z0-9])BL[-.]?\d+(?:[-.]\d+)?[a-z]?(?![a-z0-9])")


def _folder_beamline(label: str | None) -> str | None:
    """The first ``BL…`` token of a folder's name (``SSRL_BL152_2019`` -> ``BL152``), else ``None``."""
    from .template import join_split_beamline

    m = _FOLDER_BEAMLINE.search(join_split_beamline(str(label or "")).replace("_", " "))
    return m.group(0) if m else None


def _beamline_agrees(match: Mapping, value: str) -> bool:
    """A fingerprint names ``value``'s beamline: the same one, or (its branch not stated) any branch of it."""
    from .template import same_beamline, without_branch

    return same_beamline(match["beamline"], value) or (
        not match.get("branch_stated") and same_beamline(match["beamline"], without_branch(value)))


def _naming_profile_shown(entry: dict, acquisition_system_seen: bool) -> dict:
    """A build-default binding scoped to the acquisition system shows its convention's name
    only when the acquisition system is shown (:func:`_acquisition_system_section`), and its
    selector says, either way, that the convention was applied by default, not detected:
    detector column names say nothing about how files were named."""
    if entry.get("basis") != "build_default" or entry.get("scope") != "acquisition_system":
        return entry
    selector = entry.get("selector_description") or "every source"
    if acquisition_system_seen:
        return {
            **entry,
            "selector_description": (
                f"{selector} (this build's default naming convention, applied whatever the files are; "
                "not detected from these files, and column naming is not proof of beamline or convention)"
            ),
        }
    return {
        **entry,
        "display_name": None,
        "selector_description": (
            f"{selector} (this build's default naming convention, applied whatever the files are and "
            "bound to its default acquisition system, which no run's scan headers show; not detected "
            "from these files, so its name is not shown)"
        ),
    }


def _mark_reused_file_name_tokens(extended: list[dict], sources: Sequence[Mapping], runs: Sequence[Mapping]) -> None:
    """A filename-token statement from a file whose NAME recurs in several folders and that is
    no run's acquisition or scan file gets that fact added to its locator, in place.

    Such a name is reused (a macro or setup file copied from run folder to run folder, sometimes
    from another experiment: `AgL3_xas_exp1.exp` beside Ti data), so its tokens describe no one
    run and need not describe this beamtime. A COUNT, not a classifier: nothing here decides
    what the name means, and the statement, its literal and its id are unchanged."""
    run_files = {r.get("acquisition_source_id") for r in runs} | {
        s.get("source_id") for r in runs for s in r.get("scans") or ()
    }
    folders_of: dict[str, set[str]] = {}
    for s in sources:
        rel = s.get("relative_path")
        if isinstance(rel, str) and rel:
            p = PurePosixPath(rel)
            folders_of.setdefault(p.name, set()).add(str(p.parent))
    for e in extended:
        rel, loc = e.get("relative_path"), e.get("locator")
        if not (isinstance(rel, str) and isinstance(loc, str) and loc.startswith(_FILENAME_TOKEN_LOCATOR)):
            continue
        if e.get("source_id") in run_files:
            continue
        n = len(folders_of.get(PurePosixPath(rel).name, ()))
        if n >= 2:
            e["locator"] = (
                f"{loc}; this file name recurs in {n} folders of this import and the file is no run's "
                "scan, so the name is reused and its tokens need not describe this run or beamtime"
            )


def build_bundle(
    reading,
    candidates: Sequence,
    *,
    evidence_by_source: Mapping[str, Sequence],
    source_kind: str,
    created_utc: str,
    bundle_id: str | None = None,
    local_root_hint: str | None = None,
    profile_request: str = "auto",
    isaac_commit: str | None = None,
    tool_version: str = "0.1.0",
    generic: Any = None,
    source_root: str | Path | None = None,
) -> dict:
    """Build a v1 bundle from ONE :func:`historical_import.read_local_archive` result.

    Deterministic given its inputs (``bundle_id`` and ``created_utc`` aside). Raises
    :class:`BundleBoundsExceeded` rather than silently dropping runs or candidates.
    ``source_root`` (the folder or ZIP read): a SPEC run with no scan file in a ``<stem>_dir`` folder
    lists the energy scans inside its SPEC file (:data:`SPEC_FILE_SCANS_RULE_ID`); without it, it lists none.
    """
    from isaac_records.ids import new_record_id

    if len(reading.units) > MAX_RUNS:
        raise BundleBoundsExceeded(f"{len(reading.units)} runs exceeds the bound of {MAX_RUNS}.")
    if len(candidates) > MAX_CANDIDATES:
        raise BundleBoundsExceeded(
            f"{len(candidates)} candidates exceeds the bound of {MAX_CANDIDATES}."
        )

    writable = _writable_paths()
    manifest = list(reading.manifest)
    archive_paths = [row["archive_path"] for row in manifest]
    sid_of = {path: f"src-{i:04d}" for i, path in enumerate(archive_paths, 1)}
    reading_rows = {row["archive_path"]: row for row in reading.reading}
    default_assignment = {
        "profile_ids": [reading.profile_id],
        "profile_versions": [reading.profile_version],
        "binding_ids": ["build-default"],
        "ambiguous": False,
    }

    # -- evidence index: (concept, full locator) -> SourceEvidence ------------------
    from ..bl15 import reconstruct as rc

    ev_index: dict[tuple[str, str], Any] = {}
    for items in evidence_by_source.values():
        for item in items:
            ev_index.setdefault((item.concept, rc.statement_locator(item)), item)

    # -- sources + unread ------------------------------------------------------------
    sources: list[dict] = []
    unread: list[dict] = []
    readers_seen: set[str] = set()
    classifiers_seen: set[str] = set()
    for row in manifest:
        path = row["archive_path"]
        rr = reading_rows.get(path, {})
        parser_id = rr.get("parser_id")
        if parser_id:
            readers_seen.add(parser_id)
        if row.get("classifier_id"):
            classifiers_seen.add(row["classifier_id"])
        convention = row.get("convention")
        assignment = (
            {
                "profile_ids": list(convention.get("profile_ids") or []),
                "profile_versions": [_profile_version(pid) for pid in convention.get("profile_ids") or []],
                "binding_ids": list(convention.get("binding_ids") or []),
                "ambiguous": bool(convention.get("ambiguous")),
            }
            if isinstance(convention, Mapping)
            else dict(default_assignment)
        )
        content_read = bool(parser_id) and rr.get("refused_reason") is None
        sources.append(
            {
                "source_id": sid_of[path],
                "relative_path": path,
                "basename": row.get("basename") or "",
                "extension": row.get("extension") or "",
                "parent_dir": row.get("parent_dir") or "",
                "depth": int(row.get("depth") or 0),
                "size_bytes": row.get("size_bytes"),
                "content_sha256": row.get("content_sha256"),
                "sha256_basis": "computed_by_the_walk_over_the_bytes_read_on_this_machine",
                "local_only": True,
                "classification": {
                    "source_type": row.get("source_type") or "unknown",
                    "reason": row.get("reason"),
                    "confidence": row.get("confidence"),
                    "overridable": row.get("overridable"),
                    "classifier_id": row.get("classifier_id"),
                },
                "reader": {
                    "reader_id": parser_id,
                    "content_read": content_read,
                    "statements_read": int(rr.get("statements_read") or 0),
                    "statements_suppressed": int(rr.get("statements_suppressed") or 0),
                    "partial": bool(rr.get("partial")),
                    "skipped_total": int(rr.get("skipped_total") or 0),
                    "refused_reason": rr.get("refused_reason"),
                },
                "naming_profile": assignment,
            }
        )
        if not content_read:
            if not parser_id and (rr.get("refused_reason") or "").startswith("This build has no reader"):
                code = "no_reader_for_source_type"
            elif not parser_id:
                code = "content_unavailable"
            else:
                code = "reader_refused"
            unread.append(
                {
                    "relative_path": path,
                    "source_id": sid_of[path],
                    "source_type": row.get("source_type"),
                    "reason_code": code,
                    "reason": rr.get("refused_reason")
                    or "No reader produced statements from this file's contents.",
                    "local_only": True,
                }
            )
    for refusal in reading.inventory.get("refused") or ():
        clean = sanitized_refusal(refusal)
        unread.append(
            {
                "relative_path": clean["archive_path"],
                "source_id": None,
                "source_type": None,
                "reason_code": clean["reason"],
                "reason": clean["detail"],
                "local_only": True,
            }
        )

    # -- runs -----------------------------------------------------------------------------
    rel_state = dict(reading.relationships or {})
    # KEYED BY POSITION AND BY RELATIVE PATH, NEVER BY STEM (real-data finding R1): two
    # acquisitions with the same file name in different folders are two engine units
    # with the SAME stem and the SAME engine candidate ids. The stem stays a label.
    rel_list = [u for u in rel_state.get("units") or () if isinstance(u, Mapping)]
    rel_by_path = {u.get("acquisition_path"): u for u in rel_list if u.get("acquisition_path")}
    run_ids = [f"run-{i:03d}" for i in range(1, len(reading.units) + 1)]
    run_of_acquisition = {u.acquisition_path: run_ids[i] for i, u in enumerate(reading.units) if u.acquisition_path}
    runs_of_stem: dict[str, list[str]] = {}
    for i, u in enumerate(reading.units):
        runs_of_stem.setdefault(u.stem, []).append(run_ids[i])
    run_of_stem = {stem: rids[0] for stem, rids in runs_of_stem.items() if len(rids) == 1}
    by_legacy: dict[int, list[str]] = {}
    for i, u in enumerate(reading.units):
        if u.legacy_number is not None:
            by_legacy.setdefault(u.legacy_number, []).append(run_ids[i])

    # candidates, in engine order: each unit's are consecutive (read_archive_at extends
    # them unit by unit), so they are assigned by POSITION, not by their engine id.
    # A CANDIDATE THIS BUILD NEWLY READS IS NUMBERED AFTER EVERY OTHER (1.14.0): a run's set-point read only from a
    # signed file-name token (`m800mV`; bl15.filenames.signed_potential.v1) did not exist for the build before, so it
    # takes its id at the END (after the XDC rules' candidates) and every id that build gave names what it named.
    from ..bl15 import filenames as _fn

    signed_rule = _rule_id(_fn.RULE_SIGNED_POTENTIAL)

    def _newly_read(c) -> bool:
        if not c.candidate_id.endswith("::potential_magnitude"):
            return False
        witnesses, _total = _evidence_for(c, "cand-0000", "potential_magnitude", archive_paths, sid_of, ev_index)
        return bool(witnesses) and all(any(n.get("rule_id") == signed_rule for n in e["normalization"]) for e in witnesses)

    deferred = [_newly_read(c) for c in candidates]
    _numbers = iter(range(1, len(candidates) + 1))
    cand_bundle_ids: list = [None if late else f"cand-{next(_numbers):04d}" for late in deferred]
    run_of_index: dict[int, str] = {}
    unit_cand_ids: list[list[str]] = []
    used: set[int] = set()
    cursor = 0
    for ui, u in enumerate(reading.units):
        mine: list[str] = []
        for cid in u.candidate_ids:
            idx = next(
                (j for j in range(cursor, len(candidates)) if j not in used and candidates[j].candidate_id == cid),
                None,
            )
            if idx is None:
                continue
            used.add(idx)
            cursor = idx + 1
            run_of_index[idx] = run_ids[ui]
            if cand_bundle_ids[idx] is not None:  # a newly read one joins its run when it gets its id (below)
                mine.append(cand_bundle_ids[idx])
        unit_cand_ids.append(mine)
    shared_ids_set = set(reading.shared_candidate_ids)
    shared_bundle_ids = [cand_bundle_ids[j] for j, c in enumerate(candidates)
                         if j not in used and c.candidate_id in shared_ids_set and cand_bundle_ids[j] is not None]

    # samples, from the relationship groups
    samples: list[dict] = []
    sample_of_stem: dict[str, str] = {}
    for i, group in enumerate(rel_state.get("groups") or (), 1):
        if not isinstance(group, Mapping):
            continue
        sample_id = f"sample-{i:02d}"
        stems = [s for s in group.get("stems") or () if s in runs_of_stem]
        for s in stems:
            sample_of_stem[s] = sample_id
        samples.append(
            {
                "sample_id": sample_id,
                "group_token": group.get("group_token"),
                "run_ids": [rid for s in stems for rid in runs_of_stem[s]],
                "legacy_low": group.get("legacy_low"),
                "legacy_high": group.get("legacy_high"),
                "contiguous": group.get("contiguous"),
                "sample_name_readings": [],
                "basis": (
                    "Grouped by the filename's group token under the naming profile. A "
                    "grouping of runs, not a confirmed sample identity."
                ),
            }
        )

    # contributors (EVIDENCE about people; never the naming profile, never an actor)
    contributors: dict[str, dict] = {}

    def _add_contributor(row: Mapping, run_id: str | None) -> str | None:
        name = row.get("name")
        if not isinstance(name, str) or not name.strip():
            return None
        entry = contributors.get(name)
        if entry is None:
            entry = contributors[name] = {
                "contributor_id": f"person-{len(contributors) + 1:03d}",
                "name": name,
                "labels": [],
                "scope": "run" if run_id else "beamtime",
                "run_ids": [],
                "evidence": [],
                "role": "provenance",
                "is_actor": False,
                "is_naming_profile": False,
                "value_state": STATE_SOURCE_RECORDED,
            }
        label = row.get("label")
        if isinstance(label, str) and label not in entry["labels"]:
            entry["labels"].append(label)
        if run_id and run_id not in entry["run_ids"]:
            entry["run_ids"].append(run_id)
        if run_id is None:
            entry["scope"] = "beamtime"
        witness = {
            "source_id": sid_of.get(row.get("source_path")),
            "locator": row.get("locator"),
            "section": row.get("section"),
            "basis": row.get("basis"),
        }
        if witness not in entry["evidence"]:
            entry["evidence"].append(witness)
        return entry["contributor_id"]

    # data-quality notes, deduplicated by (source, locator) across runs
    dq_notes: dict[tuple, dict] = {}

    def _add_note(row: Mapping, run_id: str | None) -> str:
        key = (row.get("source_path"), row.get("locator"), row.get("text"))
        note = dq_notes.get(key)
        if note is None:
            note = dq_notes[key] = {
                "note_id": f"dq-{len(dq_notes) + 1:03d}",
                "text": str(row.get("text") or ""),
                "run_ids": [],
                "source_id": sid_of.get(row.get("source_path")),
                "locator": row.get("locator"),
                "label": row.get("label"),
                "writes_qc_status": False,
                "legacy_number_shared": bool(row.get("legacy_number_shared")),
                "value_state": STATE_SOURCE_RECORDED,
            }
        if run_id and run_id not in note["run_ids"]:
            note["run_ids"].append(run_id)
        return note["note_id"]

    runs: list[dict] = []
    conflicts_of_run: dict[str, list] = {}
    spec_root = Path(source_root) if source_root is not None else None
    row_of = {row["archive_path"]: row for row in manifest}
    unit_stems = {u.stem for u in reading.units}
    for ui, u in enumerate(reading.units):
        run_id = run_ids[ui]
        rel = rel_by_path.get(u.acquisition_path) or (rel_list[ui] if ui < len(rel_list) else {})
        conflicts_of_run[run_id] = list(rel.get("conflicts") or ())
        shares = [r for r in by_legacy.get(u.legacy_number, []) if r != run_id] if u.legacy_number is not None else []
        contributor_ids = []
        beamtime_rows = [dict(c) for c in reading.beamtime_contributors if isinstance(c, Mapping)]
        for person in u.contributors:
            if dict(person) in beamtime_rows:
                continue  # the engine appends the beamtime's own people to every unit; listed once below
            cid = _add_contributor(person, run_id)
            if cid and cid not in contributor_ids:
                contributor_ids.append(cid)
        note_ids = [_add_note(n, run_id) for n in u.data_quality_notes]
        other = {
            key: rel.get(key)
            for key in ("duplicate_copies", "suppressed_duplicate_acquisitions", "processed_products", "internal_declaration")
            if rel.get(key)
        }
        scans = [
            {
                "source_id": sid_of.get(s.get("path")),
                "relative_path": s.get("path"),
                "scan_index": s.get("scan_index"),
            }
            for s in rel.get("scans") or ()
            if isinstance(s, Mapping) and _safe_relative(s.get("path"))
        ]
        scan_count = u.scan_count
        if not scans and _sfs.in_file_scans_apply(source_type=u.source_type, run_candidate=u.run_candidate,
                                                  scan_count=scan_count, acquisition_path=u.acquisition_path,
                                                  known_paths=sid_of):
            # r5d H1: no `<stem>_dir` scan file: the energy scans inside the SPEC file are the run's scans. A
            # standard or reference measurement (a reference pellet) is read the same way; an alignment file is not.
            copy_of = _exported_copy_of(u.stem, unit_stems)
            found, why = ((None, f"it is named like run {copy_of!r} plus a data-file extension, so it is read as that "
                                 "run's exported copy (its scans are not listed again)")
                          if copy_of else _spec_file_scan_rows(spec_root, row_of.get(u.acquisition_path)))
            if found is not None:
                numbers, left_out = found
                scans = [{"source_id": sid_of[u.acquisition_path], "relative_path": u.acquisition_path, "scan_index": n}
                         for n in numbers]
                scan_count = len(scans)
            else:
                numbers, left_out = [], []
            if found is not None or spec_root is not None:
                empty_dir = _scan_dir_present_empty(spec_root, u.acquisition_path, u.stem)
                other["scans_in_spec_file"] = {
                    "rule_id": SPEC_FILE_SCANS_RULE_ID,
                    "scans": list(numbers),
                    "left_out": left_out[:50],
                    **({"why": why} if why else {}),
                    **({"scan_dir_present_empty": True} if empty_dir else {}),
                    "statement": spec_file_scans_statement(numbers, left_out, why, scan_dir_empty=empty_dir),
                }
        runs.append(
            {
                "run_id": run_id,
                # THE STABLE KEY: the acquisition file's own name and its bytes, never
                # the legacy number (two acquisitions may share one).
                "run_key": u.acquisition_identity or f"{u.stem}@{u.acquisition_path}",
                "label": u.label,
                "stem": u.stem,
                "source_type": u.source_type,
                "run_candidate": u.run_candidate,
                "legacy_number": u.legacy_number,
                "legacy_number_shared": u.legacy_number_shared,
                "shares_legacy_number_with": shares,
                "group_token": u.group_token,
                "sample_id": sample_of_stem.get(u.stem),
                "acquisition_source_id": sid_of.get(u.acquisition_path),
                "scans": scans,
                "scan_count": scan_count,
                "declared_by": [
                    {
                        "macro_source_id": sid_of.get(d.get("macro_path")),
                        "macro_path": d.get("macro_path"),
                        "block_index": d.get("block_index"),
                        "declared_target": d.get("declared_target"),
                        "acquired": d.get("acquired"),
                    }
                    for d in rel.get("declared_by") or ()
                    if isinstance(d, Mapping) and _safe_relative(d.get("macro_path"))
                ],
                "note_rows": [
                    {
                        "source_id": sid_of.get(n.get("source_path")),
                        "locator": str(n.get("locator") or ""),
                        "value": n.get("value"),
                    }
                    for n in rel.get("note_rows") or ()
                    if isinstance(n, Mapping)
                ],
                "other_relationships": other,
                "candidate_ids": unit_cand_ids[ui],
                "shares_file_name_with": [r for r in runs_of_stem[u.stem] if r != run_id],
                "conflict_ids": [],  # filled below
                "contributor_ids": contributor_ids,
                "data_quality_note_ids": note_ids,
                "naming_profile": dict(u.applicability),
                "signal_selection": dict(u.signal_selection) if u.signal_selection else None,
            }
        )
    for person in reading.beamtime_contributors:
        _add_contributor(person, None)
    for note in reading.unbound_data_quality_notes:
        _add_note(note, None)
    # -- runs the GENERIC readers found (LOCAL-3), in files the engine did not read ------
    generic_statements: list[dict] = []
    generic_claimed: set[str] = set()
    processed_outputs: list[dict] = []
    xdc_runs: list[tuple] = []  # (run_id, generic run, its scans): ssrl_xdc_scan_start_v1 applies

    def _statement_entry(g, k: int, st: Mapping, *, run_id: str | None, po_id: str | None) -> dict:
        path = st.get("source_relative_path")
        entry = {
            # "#p" for a processed output's statements: a stem group split file by file
            # (one stated, one unstated XDI file) must not mint one entry id twice.
            "entry_id": f"{g.run_key}#{'p' if po_id else 's'}{k}",
            "concept": str(st.get("key") or ""),
            "raw_literal": st.get("literal") if isinstance(st.get("literal"), str) else json.dumps(st.get("literal")),
            "source_id": sid_of.get(path),
            "relative_path": _safe_relative(path) if path in sid_of else None,
            "locator": st.get("locator"),
            "normalized_value": None,
            "unit": None,
            "normalization_rule_id": None,
            "parser_id": g.reader_id or g.profile,
            "scope": "processed_output" if po_id else "run",
            "official_path": None,
            "value_state": STATE_SOURCE_RECORDED,
            "is_official_field_value": False,
            "run_id": run_id,
        }
        if po_id:
            entry["processed_output_id"] = po_id
        return entry

    def _reader_block(g, n_statements: int) -> dict:
        return {
            "reader_id": g.reader_id or g.profile,
            "profile": g.profile,
            "profile_version": _reader_version(g.profile) or _reader_version(g.reader_id or ""),
            "statements_total": n_statements,
            "statements_kept": min(n_statements, MAX_GENERIC_STATEMENTS_PER_RUN),
        }

    generic_read: dict[str, int] = {}  # statements each generic run reader read per file (c8-b: the source's reader block)
    beside_spec = quick_merges_apply(runs)  # the engine's runs only, so far
    if generic is not None:
        for claim in getattr(generic, "claims", None) or ():
            generic_claimed.add(claim["relative_path"])
        for g in getattr(generic, "runs", None) or ():
            for st in g.statements:
                rel = st.get("source_relative_path")
                generic_read[rel] = generic_read.get(rel, 0) + 1
        for g in getattr(generic, "runs", None) or ():
            all_scans = [sc for sc in g.scans if _safe_relative(sc.get("relative_path"))]
            line1 = {st.get("source_relative_path"): st.get("literal") for st in g.statements if st.get("key") == "xdi_version"}
            judged = {
                sc["relative_path"]: _processing_origin(sc, line1.get(sc["relative_path"]))
                for sc in all_scans
                if (g.role_hints or {}).get("kind") == PROCESSED_OUTPUT_KIND
            }
            origin = {p: o for p, (o, _) in judged.items()}
            # 1.11.0 (ENGINE_ORIGIN_RULE_ID): beside the engine's SPEC acquisitions, a file the ENGINE classified as a
            # processed spectrum is the scientists' processed output, whatever generic reader read it and wherever it
            # sits; with no SPEC acquisition it stays a run, and the engine's reading is noted on it
            engine_noted = []
            for sc in all_scans:
                rel = sc["relative_path"]
                if origin.get(rel) is None and (row_of.get(rel) or {}).get("source_type") == ENGINE_PROCESSED_SOURCE_TYPE:
                    if beside_spec:
                        origin[rel] = engine_processing_origin()
                    else:
                        engine_noted.append(engine_processed_note(rel))
                elif origin.get(rel) is None and beside_spec and any(
                        st.get("source_relative_path") == rel and st.get("key") == "scan_title"
                        and is_average_title(st.get("literal")) for st in g.statements):
                    # 1.13.0 (AVERAGE_TITLE_ORIGIN_RULE_ID): a file whose own scan title says it is an average of N
                    # spectra (a PyMca .mca average) beside SPEC acquisitions is the scientists' processed output
                    origin[rel] = average_title_processing_origin()
                elif origin.get(rel) is None and beside_spec and in_merge_folder(rel):
                    # a MERGE folder alone is a PROPOSAL, never evidence: the file stays a run, and the note asks
                    engine_noted.append(merge_folder_note(rel))
            # a file whose line 1 names another application but whose fields mention
            # Athena/Demeter stays an acquisition; the disagreement is recorded on it
            disagreements = [
                {**d, "source_relative_path": p, "scan_index": None} for p, (o, d) in judged.items() if d is not None
            ]
            processed_paths = {p for p, o in origin.items() if o is not None}
            # -- the scientist's processed output: evidence and a reference result ---------
            if processed_paths:
                po_id = "po-" + hashlib.sha256(f"processed:{g.run_key}".encode("utf-8")).hexdigest()[:16]
                po_statements = [st for st in g.statements if st.get("source_relative_path") in processed_paths]
                kept = po_statements[:MAX_GENERIC_STATEMENTS_PER_RUN]
                stated: dict[str, list[dict]] = {name: [] for name in ("processed_by", *_PROCESSED_STATED_KEYS.values())}
                for st in kept:
                    name = _PROCESSED_STATED_KEYS.get(str(st.get("key") or ""))
                    if name:
                        stated[name].append(
                            {
                                "literal": st.get("literal"),
                                "source_id": sid_of.get(st.get("source_relative_path")),
                                "locator": st.get("locator"),
                            }
                        )
                files = []
                for sc in all_scans:
                    rel = sc["relative_path"]
                    if rel not in processed_paths:
                        continue
                    o = origin[rel]
                    if o["processed_by"]:
                        stated["processed_by"].append(
                            {
                                "literal": o["processed_by"] + (f"/{o['application_version']}" if o["application_version"] else ""),
                                "source_id": sid_of.get(rel),
                                "locator": "line:1",
                            }
                        )
                    files.append(
                        {
                            "source_id": sid_of.get(rel),
                            "relative_path": rel,
                            "sha256": sc.get("sha256"),
                            "size_bytes": sc.get("size_bytes"),
                            "extension": sc.get("extension"),
                            "columns": list(sc.get("columns") or [])[:50],
                            "points": sc.get("points"),
                            "processing_origin": o,
                        }
                    )
                entries = [_statement_entry(g, k, st, run_id=None, po_id=po_id) for k, st in enumerate(kept)]
                generic_statements.extend(entries)
                by_engine = all(f["processing_origin"]["rule_id"] == ENGINE_ORIGIN_RULE_ID for f in files)
                by_title = all(f["processing_origin"]["rule_id"] == AVERAGE_TITLE_ORIGIN_RULE_ID for f in files)
                processed_outputs.append(
                    {
                        "processed_output_id": po_id,
                        "output_key": g.run_key,
                        "label": g.label,
                        "directory": g.directory,
                        "role": "reference_result",
                        "is_acquisition": False,
                        "becomes_a_record": False,
                        "statement": (
                            "The scientists' own processed spectrum, as the engine classifies its content (no header; "
                            "every line two numbers): a quick merge, a rough reference result and evidence: never a run, "
                            "never a record group, never preferred for a record."
                            if by_engine else
                            "The scientists' own average of several spectra, as its scan title states (\"Average of N "
                            "from …\"): a quick merge, a rough reference result and evidence: never a run, never a record "
                            "group, never preferred for a record."
                            if by_title else
                            "The scientists' own processed output, as its header states. A "
                            "reference result and evidence: never a run, never a record group."
                        ),
                        "reader": _reader_block(g, len(po_statements)),
                        "files": files,
                        "states": stated,
                        "anomalies": [a for a in g.anomalies if a.get("source_relative_path") in processed_paths][:50],
                        "extended_context_entry_ids": [e["entry_id"] for e in entries],
                        "proposed_links": [],
                        "link_note": None,
                        "value_state": STATE_SOURCE_RECORDED,
                    }
                )
            # -- an acquisition (everything else the generic readers found) -----------------
            run_scans = [sc for sc in all_scans if sc["relative_path"] not in processed_paths]
            if processed_paths and not run_scans:
                continue
            run_statements = [st for st in g.statements if st.get("source_relative_path") not in processed_paths]
            run_id = f"run-{len(runs) + 1:03d}"
            scans = [
                {
                    "source_id": sid_of.get(sc.get("relative_path")),
                    "relative_path": sc.get("relative_path"),
                    "scan_index": sc.get("scan_index"),
                }
                for sc in run_scans
            ]
            first = scans[0]["source_id"] if scans else None
            # grouping.XDC_NOT_MEASUREMENT_RULE_ID: an XDC alignment, reference-foil or calibration run (its name, or
            # every scan header) is not a measurement run, as the SPEC classifier marks an alignment file
            not_measured = None
            if g.profile == XDC_PROFILE_ID and scans:
                from .grouping import xdc_not_a_measurement

                # the scans' own header statements only: the experiment file's EXPT_TYPE is no scan's header
                not_measured = xdc_not_a_measurement(
                    g.label, [st for st in run_statements if st.get("key") != "exp_expt_type"])
            runs.append(
                {
                    "run_id": run_id,
                    "run_key": g.run_key,
                    "label": g.label,
                    "stem": g.label,
                    "source_type": f"generic:{g.profile}",
                    "run_candidate": bool(scans) and not_measured is None,
                    "legacy_number": None,
                    "legacy_number_shared": False,
                    "shares_legacy_number_with": [],
                    "shares_file_name_with": [],
                    "group_token": None,
                    "sample_id": None,
                    "acquisition_source_id": first,
                    "scans": scans,
                    "scan_count": len(scans),
                    "declared_by": [],
                    "note_rows": [],
                    "other_relationships": {
                        "companions": [c.get("relative_path") for c in g.companions if _safe_relative(c.get("relative_path"))],
                        "anomalies": (disagreements + engine_noted
                                      + [a for a in g.anomalies if a.get("source_relative_path") not in processed_paths])[:50],
                        "header_differences": list(g.header_differences)[:50],
                        **({"not_a_measurement": not_measured} if not_measured else {}),
                    },
                    "candidate_ids": [],
                    "conflict_ids": [],
                    "contributor_ids": [],
                    "data_quality_note_ids": [],
                    "naming_profile": {},
                    "signal_selection": None,
                    "reader": _reader_block(g, len(run_statements)),
                }
            )
            # STATEMENTS ARE SOURCE EVIDENCE, NEVER FIELD VALUES: no statement maps to an
            # official field unless an explicit, tested rule says so. There is exactly ONE such
            # rule, ssrl_xdc_scan_start_v1 (an ssrl_xdc_v1 run's line-2 scan times ->
            # timestamps.acquired_start_utc, valueless until the clock's zone is confirmed; built
            # below as a candidate). The statements themselves stay extended context either way.
            for k, st in enumerate(run_statements[:MAX_GENERIC_STATEMENTS_PER_RUN]):
                generic_statements.append(_statement_entry(g, k, st, run_id=run_id, po_id=None))
            if g.profile == XDC_PROFILE_ID and run_scans:
                xdc_runs.append((run_id, g, run_scans))
        # ANALYSIS FILES (.larix, .pxp): evidence in extended_context, never a run.
        generic_statements.extend(
            _analysis_file_context(generic, sources, unread, readers_seen, classifiers_seen)
        )
        _staging_failure_rows(generic, unread)
        if generic_claimed:
            unread = [u for u in unread if u["relative_path"] not in generic_claimed]
    if source_kind == "zip":
        _zip_inside_zip_rows(generic, unread, sources)
    # 1.16.0 (bl15.classify.PROCESSED_TITLE_RULE_ID): a SPEC-format file the ENGINE classified as a processed spectrum
    # because its scan title names the scans it was computed from (no generic reader reads it) is the scientists'
    # average, kept by AVERAGE_TITLE_ORIGIN_RULE_ID beside SPEC acquisitions, as a PyMca .mca average is
    if quick_merges_apply(runs):
        kept = {f["relative_path"] for po in processed_outputs for f in po["files"]}
        for row in manifest:
            rel = row.get("archive_path")
            if (row.get("source_type") != ENGINE_PROCESSED_SOURCE_TYPE or rel in kept or rel in generic_claimed
                    or rel not in sid_of):
                continue
            title = _spec_file_title(source_root, row)
            if title is None or not is_average_title(title[1]):
                continue
            po, entry = _titled_processed_output(row, sid_of, title)
            processed_outputs.append(po)
            generic_statements.append(entry)
            unread = [u for u in unread if u.get("relative_path") != rel]
    propose_processed_links(processed_outputs, runs, generic_statements)
    runs_by_id = {r["run_id"]: r for r in runs}

    # -- candidates -------------------------------------------------------------------
    decisions: list = []  # a freshly built bundle has none
    out_candidates: list[dict] = []
    windows_truncated = [0]
    conflicts: list[dict] = []
    # conflict ids are numbered by POSITION, counting a disagreement this build no longer reports (1.16.0: an event-log
    # comment line, a position within motor resolution, a macro-driven run with no declaring block), so every other
    # conflict keeps the id the build before gave it
    conflict_seq = [0]

    def _next_conflict_id() -> str:
        conflict_seq[0] += 1
        return f"conf-{conflict_seq[0]:03d}"

    # 1.16.0 (NOT_A_CONFLICT_RULES): the acquisitions whose own `#C` lines say a macro ran them
    macro_driven = macro_driven_paths(evidence_by_source)
    acq_path_of = {s["source_id"]: s["relative_path"] for s in sources}
    not_conflicts: dict[str, int] = {}
    named_techniques: list[tuple] = []  # the engine's technique candidates (suggestions.TECHNIQUE_RULE_ID below)
    late_conflicts: list[tuple] = []  # a newly read candidate's conflict takes its id after every other conflict
    newly_read_ids: set[str] = set()  # candidates the build before did not give (their slots keep their numbers)

    def _add_engine_candidate(ci: int, c, bundle_cid: str, *, late: bool) -> None:
        run_id = run_of_index.get(ci)
        statements = list(c.supporting_statements)
        key = (
            statements[0].get("key")
            if statements and isinstance(statements[0].get("key"), str)
            else c.candidate_id.split("::", 1)[-1]
        )
        engine_conflict = None
        if "::conflict::" in c.candidate_id and run_id:
            try:
                idx = int(c.candidate_id.rsplit("::", 1)[-1])
                engine_conflict = conflicts_of_run.get(run_id, [])[idx]
            except (ValueError, IndexError):
                engine_conflict = None
        dropped = None
        # only where no record field is at stake (a comment line, a stage position, a macro relationship): a value a
        # record could carry is never moved by these rules
        if c.disagreement and c.target_field_path is None:
            run = runs_by_id.get(run_id) if run_id else None
            dropped = not_a_conflict(key, [r.get("value") for r in c.disagreement], engine_conflict,
                                     macro_driven=bool(run) and acq_path_of.get(run.get("acquisition_source_id")) in macro_driven)
        if dropped is not None:
            # 1.16.0 (NOT_A_CONFLICT_RULES): not a disagreement. The readings stay this candidate's evidence (the engine's
            # window, its total said); the conflict id it took is kept, unused, so every later conflict keeps its own
            not_conflicts[dropped] = not_conflicts.get(dropped, 0) + 1
            c = dataclasses.replace(c, disagreement=(), unresolved_reason=None,
                                    not_proposable_reason=NOT_A_CONFLICT_REASONS[dropped])
            if not late:
                _next_conflict_id()
        evidence, total = _evidence_for(
            c, bundle_cid, key, archive_paths, sid_of, ev_index
        )
        if total > len(evidence):
            windows_truncated[0] += 1
        extracted = _extracted_state_of(c)
        out_candidates.append(
            _candidate_record(c, bundle_cid=bundle_cid, run_id=run_id, key=key, evidence=evidence, total=total, writable=writable)
        )
        if c.target_field_path == "system.technique":
            named_techniques.append((len(out_candidates) - 1, c, bundle_cid, run_id, key, evidence, total))
        if c.disagreement and (extracted == STATE_CONFLICTING or c.resolved_by_rule):
            # A disagreement a STORED rule resolved is still a conflict entry (review
            # L4): every reading is kept, and the rule that chose is carried beside it.
            if late:
                late_conflicts.append((c, bundle_cid, run_id, engine_conflict))
            else:
                conflicts.append(
                    _conflict_from_candidate(
                        _next_conflict_id(), c, bundle_cid, run_id, engine_conflict,
                        archive_paths, sid_of,
                    )
                )

    for ci, c in enumerate(candidates):
        if not deferred[ci]:
            _add_engine_candidate(ci, c, cand_bundle_ids[ci], late=False)

    # ssrl_xdc_scan_start_v1, then ssrl_xdc_header_comment_v1, continuing the cand sequence. FIRST over the runs reader
    # ssrl_xdc 1.0.0 found too, THEN over the runs only a later reader finds (its ``late_runs``: a 2.0-only or bare
    # NAME.NNN series), so a candidate an import by the earlier build gave keeps its id and a late run's only ADD ids.
    late_keys = set(getattr(generic, "late_run_keys", None) or ()) if generic is not None else set()
    not_read: set[str] = set()  # runs whose header comment lines are not read into candidates (c16-r M1)
    comment_args: dict[str, tuple] = {}  # run_id -> how its comment-line candidates were built (first id, arguments)
    # suggestions.STALE_COMMENT_RULE_ID: a comment line identical to an earlier run's under another name potential is
    # flagged on the run, and the potential it states is not offered
    from . import suggestions as _suggest

    stale_comments = _suggest.stale_comment_flags(xdc_runs)
    for run_id, flags in stale_comments.items():
        runs_by_id[run_id]["other_relationships"]["anomalies"] = (
            runs_by_id[run_id]["other_relationships"]["anomalies"] + flags)[:50]
    # suggestions.NAME_POTENTIAL_RULE_ID: what each run's NAME states about the potential, beside its comment lines
    name_reviews = _suggest.name_potential_review(
        runs, {run_id: _suggest.xdc_comment_lines(g, run_scans) for run_id, g, run_scans in xdc_runs})
    for late in (False, True):
        phase = [t for t in xdc_runs if (t[1].run_key in late_keys) is late]
        for run_id, g, run_scans in phase:
            if late and len(out_candidates) >= MAX_CANDIDATES:
                not_read.add(run_id)  # a late run never pushes an import over the bound: its header is not read
                continue
            built = _xdc_start_candidate(g, run_scans, run_id, f"cand-{len(out_candidates) + 1:04d}", sid_of, writable)
            if built is None:
                continue  # no scan states a usable time: the run's start stays a missing value
            cand, order_anomaly = built
            out_candidates.append(cand)
            runs_by_id[run_id]["candidate_ids"].append(cand["candidate_id"])
            if order_anomaly is not None:
                runs_by_id[run_id]["other_relationships"]["anomalies"].append(order_anomaly)
        # ssrl_xdc_header_comment_v1: what the comment lines state, AFTER every start-time candidate of the phase.
        # c16-r M1: these readings never refuse an import. A run whose readings would pass MAX_CANDIDATES is not read
        # this way (its lines stay in extended_context, as before the rule), and the bundle counts it
        # (counts.header_comment_runs_not_read, said in the summary): a large XDC beamtime imports as it did before.
        for run_id, g, run_scans in phase:
            if not_read:
                not_read.add(run_id)  # in run order: once one run is left out, every later one is too
                continue
            comment_args[run_id] = (g, run_scans, len(out_candidates) + 1, dict(
                stale=stale_comments.get(run_id),
                setpoint_withheld=_suggest.comment_differs_reason(name_reviews.get(run_id) or {})))
            cands = _xdc_comment_candidates(g, run_scans, run_id, len(out_candidates) + 1, sid_of, writable,
                                            **comment_args[run_id][3])
            if len(out_candidates) + len(cands) > MAX_CANDIDATES:
                not_read.add(run_id)
                continue
            for cand in cands:
                out_candidates.append(cand)
                runs_by_id[run_id]["candidate_ids"].append(cand["candidate_id"])
    comment_runs_not_read = len(not_read)
    # the candidates this build newly reads from the engine (a signed set-point), numbered after every other
    for ci, c in enumerate(candidates):
        if deferred[ci]:
            cand_bundle_ids[ci] = f"cand-{len(out_candidates) + 1:04d}"
            _add_engine_candidate(ci, c, cand_bundle_ids[ci], late=True)
            newly_read_ids.add(cand_bundle_ids[ci])
            if run_of_index.get(ci) in runs_by_id:
                runs_by_id[run_of_index[ci]]["candidate_ids"].append(cand_bundle_ids[ci])
            elif c.candidate_id in shared_ids_set:
                shared_bundle_ids.append(cand_bundle_ids[ci])
    # suggestions.TECHNIQUE_RULE_ID: the technique the INSTRUMENT configuration states, one suggestion for the beamtime
    # (after every other candidate, so each keeps its id). Where it has a VALUE, a candidate that rests only on a
    # macro's or a script's NAME is kept as evidence and no longer asks for the technique of each run; where it has
    # none (the runs differ, or one records something else) every run's own technique reading stays as it was.
    from . import suggestions as _suggest

    technique = (_suggest.technique_candidate(
        runs, _suggest.technique_readings(runs, out_candidates, xdc_runs),
        {s["source_id"]: s["relative_path"] for s in sources}, f"cand-{len(out_candidates) + 1:04d}", writable)
        if len(out_candidates) < MAX_CANDIDATES else None)
    # candidate id -> the field it targeted for the build before and no longer does (macro-name candidates of the
    # technique; a comment line's value-less set-point once the run's name offers one)
    detargeted_ids: dict[str, str] = {}
    if technique is not None:
        out_candidates.append(technique)
        shared_bundle_ids.append(technique["candidate_id"])
        newly_read_ids.add(technique["candidate_id"])
        for ci, c, bundle_cid, run_id, key, evidence, total in named_techniques:
            if technique["value"] is not None and _suggest.is_code_named_technique(out_candidates[ci]):
                detargeted_ids[bundle_cid] = "system.technique"
                out_candidates[ci] = _candidate_record(
                    dataclasses.replace(c, target_field_path=None, not_proposable_reason=_suggest.NOT_A_TECHNIQUE_REASON),
                    bundle_cid=bundle_cid, run_id=run_id, key=key, evidence=evidence, total=total, writable=writable)
    # after every other candidate, so each keeps its id; never past the bound (a name's reading is then not offered)
    for cand in _suggest.name_potential_candidates(
            runs, out_candidates, name_reviews, {s["source_id"]: s["relative_path"] for s in sources},
            len(out_candidates) + 1, writable, room=max(0, MAX_CANDIDATES - len(out_candidates))):
        out_candidates.append(cand)
        newly_read_ids.add(cand["candidate_id"])
        runs_by_id[cand["run_id"]]["candidate_ids"].append(cand["candidate_id"])
        if cand["target_field_path"] == SETPOINT_FIELD and cand["value"] is not None and cand["run_id"] in comment_args:
            # the run's comment candidates again, from the same first id: the same list, the set-point one detargeted
            g, run_scans, first_n, kwargs = comment_args[cand["run_id"]]
            for again in _xdc_comment_candidates(g, run_scans, cand["run_id"], first_n, sid_of, writable,
                                                 setpoint_in_name=True, **kwargs):
                at = int(again["candidate_id"].split("-")[1]) - 1
                if out_candidates[at]["target_field_path"] != again["target_field_path"]:
                    detargeted_ids[again["candidate_id"]] = out_candidates[at]["target_field_path"]
                out_candidates[at] = again
    if len(out_candidates) > MAX_CANDIDATES:
        raise BundleBoundsExceeded(f"{len(out_candidates)} candidates exceeds the bound of {MAX_CANDIDATES}.")

    # corpus-level conflicts (no candidate carries them)
    for cc in rel_state.get("corpus_conflicts") or ():
        if not isinstance(cc, Mapping):
            continue
        readings = []
        involved: list[str] = []
        for i, r in enumerate(cc.get("readings") or ()):
            path = r.get("source_path")
            stem_run = (run_of_acquisition.get(path) or run_of_stem.get(path)) if isinstance(path, str) else None
            if stem_run and stem_run not in involved:
                involved.append(stem_run)
            readings.append(
                {
                    "reading_index": i,
                    "value": r.get("value"),
                    "witnesses": [
                        {
                            "source_id": sid_of.get(path),
                            "relative_path": _safe_relative(path),
                            "locator": str(r.get("locator") or ""),
                            "source_role": r.get("source_role"),
                        }
                    ],
                }
            )
        if len(readings) < 2:
            # A one-sided "conflict" (a macro target that was never acquired) is a
            # relationship fact, recorded as such on the bundle rather than dropped.
            readings.append(
                {
                    "reading_index": len(readings),
                    "value": None,
                    "witnesses": [
                        {
                            "source_id": None,
                            "relative_path": None,
                            "locator": "absent: no source in this archive states the counterpart",
                            "source_role": None,
                        }
                    ],
                }
            )
        conflicts.append(
            {
                "conflict_id": _next_conflict_id(),
                "engine_conflict_id": cc.get("conflict_id"),
                "kind": str(cc.get("kind") or "corpus_conflict"),
                "subject": cc.get("subject"),
                "candidate_id": None,
                "run_ids": involved,
                "readings": readings,
                "explanation": cc.get("explanation"),
                "recommendation": cc.get("recommendation"),
                "value_state": STATE_CONFLICTING,
            }
        )
    # SAME FILE NAME, DIFFERENT FOLDERS (R1): both runs are kept; the pair is a review
    # item, because it may be one acquisition copied twice or two that were named alike.
    for stem, rids in runs_of_stem.items():
        if len(rids) < 2:
            continue
        readings = []
        for i, rid in enumerate(rids):
            run = runs_by_id[rid]
            readings.append(
                {
                    "reading_index": i,
                    "value": next((s["relative_path"] for s in sources if s["source_id"] == run["acquisition_source_id"]), None),
                    "witnesses": [
                        {
                            "source_id": run["acquisition_source_id"],
                            "relative_path": next((s["relative_path"] for s in sources if s["source_id"] == run["acquisition_source_id"]), None),
                            "locator": "the acquisition file",
                            "source_role": None,
                        }
                    ],
                }
            )
        conflicts.append(
            {
                "conflict_id": _next_conflict_id(),
                "engine_conflict_id": None,
                "kind": "same_file_name_different_folders",
                "subject": stem,
                "candidate_id": None,
                "run_ids": list(rids),
                "readings": readings,
                "explanation": (
                    f"{len(rids)} acquisition files share the name {stem!r} in different folders. "
                    "Each is kept as its own run. They may be one measurement copied twice "
                    "(possible duplicate data) or different measurements named alike; nothing "
                    "here decides which."
                ),
                "recommendation": None,
                "resolution": None,
                "value_state": STATE_CONFLICTING,
            }
        )
    # r5f M7: a macro's declared name that states another set-point than the file acquired in its place
    for extra in _macro_setpoint_conflicts(runs, conflicts, out_candidates, sources):
        conflicts.append({**extra, "conflict_id": _next_conflict_id()})
    for c, bundle_cid, run_id, engine_conflict in late_conflicts:
        conflicts.append(_conflict_from_candidate(_next_conflict_id(), c, bundle_cid, run_id, engine_conflict,
                                                  archive_paths, sid_of))
    for conflict in conflicts:
        for rid in conflict["run_ids"]:
            if rid in runs_by_id:
                runs_by_id[rid]["conflict_ids"].append(conflict["conflict_id"])

    # sample-name readings
    for sample in samples:
        rids = set(sample["run_ids"])
        names: list[str] = []
        for cand in out_candidates:
            if cand["run_id"] in rids and cand["statement_key"] == "sample_name":
                for v in [cand["value"], *cand["observed_literals"]]:
                    if isinstance(v, str) and v not in names:
                        names.append(v)
        sample["sample_name_readings"] = names

    # -- missing values: a writable target no source states. Nothing is defaulted. -----
    missing: list[dict] = []
    targets_by_run: dict[str | None, set[str]] = {}
    beamtime_targets: dict[str, list[str]] = {}
    for cand in out_candidates:
        if cand["target_field_path"]:
            targets_by_run.setdefault(cand["run_id"], set()).add(cand["target_field_path"])
            if cand["run_id"] is None:
                beamtime_targets.setdefault(cand["target_field_path"], []).append(cand["candidate_id"])
    any_target = set().union(*targets_by_run.values()) if targets_by_run else set()
    reason = (
        "No source in this archive states a value for this field. It stays missing: "
        "nothing is defaulted, and a beamtime-level statement is never copied onto a "
        "run (DEC-69)."
    )
    # FIRST every run but the LATE ones (runs reader ssrl_xdc 1.0.0 did not find: ``late_keys``), THEN the late ones:
    # a late run's missing values (and a record-scope one only it lacks) are numbered after every other, so the value
    # ids an import by the earlier build gave the same files stand.
    record_asked: set[str] = set()
    # suggestions.MENTION_GATE_RULE_ID: a field of one beamtime's standard (a diluted pellet) is asked of a run only
    # where one of that run's own sources mentions it
    run_texts = _suggest.run_source_texts(runs, out_candidates, generic_statements)
    numbered = 0  # value ids are numbered by POSITION, counting a value that is not asked: every other id stands
    # VALUE IDS STAND (1.14.0): numbered by the position the BUILD BEFORE gave. A slot this build newly FILLS (a
    # candidate that build did not give: `newly_read_ids`) keeps its number, unused; a slot this build newly ASKS (a
    # candidate that build gave and this one does not target there: `detargeted_ids`) is numbered after every other.
    before_by_run: dict[str | None, set[str]] = {}
    for cand in out_candidates:
        was = detargeted_ids.get(cand["candidate_id"], cand["target_field_path"])
        if was and cand["candidate_id"] not in newly_read_ids:
            before_by_run.setdefault(cand["run_id"], set()).add(was)
    any_before = set().union(*before_by_run.values()) if before_by_run else set()
    newly_asked: list[tuple] = []

    def _record_asked(by_run: Mapping, anywhere: set, phase_runs: Sequence[Mapping], path: str) -> bool:
        return (any(r["run_candidate"] and path not in by_run.get(r["run_id"], set()) for r in phase_runs)
                and (path not in anywhere or by_run.get(None, set()).isdisjoint({path})))

    for late in (False, True):
        phase_runs = [r for r in runs if (r["run_key"] in late_keys) is late]
        for path in sorted(writable, key=_value_id_order):
            scope = _target_scope(path) or UPSTREAM_TARGET_FIELDS.get(path) or LOCAL_ANSWER_FIELDS.get(path)
            if scope == "record":
                # ONE record-scope question, asked whenever ANY run that becomes a record lacks
                # a reading for it (real-data finding D3): "some run states it" used to suppress
                # the question, leaving the other runs' records with no way to be answered.
                if path in record_asked:
                    continue
                now = _record_asked(targets_by_run, any_target, phase_runs, path)
                before = _record_asked(before_by_run, any_before, phase_runs, path)
                if now and not before:
                    record_asked.add(path)
                    newly_asked.append((None, path, "record"))
                elif now or before:
                    record_asked.add(path)
                    if now:
                        missing.append(_missing(numbered, None, path, "record", reason, beamtime_targets, writable))
                    numbered += 1
                continue
            for run in phase_runs:
                if not run["run_candidate"]:
                    continue
                filled = path in targets_by_run.get(run["run_id"], set())
                was_filled = path in before_by_run.get(run["run_id"], set())
                if not filled and was_filled:
                    newly_asked.append((run["run_id"], path, "run"))
                elif not filled:
                    if _suggest.asks_field(path, run_texts.get(run["run_id"])):
                        missing.append(_missing(numbered, run["run_id"], path, "run", reason, beamtime_targets, writable))
                    numbered += 1
                elif not was_filled:
                    numbered += 1
    for run_id, path, scope in newly_asked:
        if run_id is None or _suggest.asks_field(path, run_texts.get(run_id)):
            missing.append(_missing(numbered, run_id, path, scope, reason, beamtime_targets, writable))
        numbered += 1

    unmapped = [
        {
            "candidate_id": cand["candidate_id"],
            "run_id": cand["run_id"],
            "statement_key": cand["statement_key"],
            "reason": cand["state_basis"]["not_proposable_summary"]
            or cand["state_basis"]["not_proposable_reason"],
        }
        for cand in out_candidates
        if cand["value_state"] == STATE_UNMAPPED
    ]

    extended = []
    for entry in reading.extended_context_entries:
        src = entry.get("source")
        extended.append(
            {
                "entry_id": str(entry.get("entry_id") or ""),
                "concept": str(entry.get("concept") or ""),
                "raw_literal": entry.get("raw_literal"),
                "source_id": sid_of.get(src),
                "relative_path": _safe_relative(src),
                "locator": entry.get("locator"),
                "normalized_value": entry.get("normalized_value"),
                "unit": entry.get("unit"),
                "normalization_rule_id": _rule_id(entry.get("normalization_rule")),
                "parser_id": entry.get("parser_id"),
                "scope": entry.get("scope"),
                "official_path": entry.get("official_path"),
                "value_state": STATE_SOURCE_RECORDED,
                "is_official_field_value": False,
            }
        )

    _mark_reused_file_name_tokens(extended, sources, runs)

    questions: list[dict] = []  # built by refresh_questions() once the bundle exists

    # -- the acquisition system the build applies, and what the files show of it -------------
    acq_runs, acq_columns = acquisition_system_observed(
        {"candidates": out_candidates, "runs": runs}, dict(reading.acquisition_system)
    )
    acquisition_system = _acquisition_system_section(reading.acquisition_system, acq_runs, acq_columns)
    header_lines = _readme_header_lines(spec_root, manifest, sid_of)  # 1.20.0
    reference_lines, logbook_rows, logbook_sections, logbook_steps = _logbook_lines(spec_root, manifest, sid_of)  # 1.27.0 (DEC-106)
    fingerprint = acquisition_fingerprint(evidence_by_source)
    if fingerprint is not None:  # r5d H2: the SPEC headers' own beamline hint, beside the folder's name
        acquisition_system["fingerprint"] = _fingerprint_section(fingerprint, acquisition_system, reading.root_label)

    # -- naming profiles ---------------------------------------------------------------
    naming = [
        {
            "binding_id": str(b.get("binding_id") or ""),
            "profile_id": str(b.get("profile_id") or ""),
            "profile_version": b.get("profile_version"),
            "display_name": b.get("profile_display_name"),
            "scope": b.get("scope"),
            "basis": b.get("basis"),
            "selector_description": (b.get("selector") or {}).get("description")
            if isinstance(b.get("selector"), Mapping)
            else None,
            "source_count": int(reading.convention_counts.get(b.get("profile_id"), 0)),
        }
        for b in reading.bindings
        if isinstance(b, Mapping)
    ]
    naming = [_naming_profile_shown(n, bool(acq_runs)) for n in naming]

    # -- counts / readiness ---------------------------------------------------------------
    states = [c["value_state"] for c in out_candidates]
    counts = {
        "sources": len(sources),
        "unread_files": len(unread),
        "runs": len(runs),
        "run_candidates": sum(1 for r in runs if r["run_candidate"]),
        "runs_sharing_a_legacy_number": sum(1 for r in runs if r["legacy_number_shared"]),
        "samples": len(samples),
        "contributors": len(contributors),
        "candidates": len(out_candidates),
        "candidate_extracted": states.count(STATE_CANDIDATE_EXTRACTED),
        "needs_review": states.count(STATE_NEEDS_REVIEW),
        "conflicting_candidates": states.count(STATE_CONFLICTING),
        "unmapped": states.count(STATE_UNMAPPED),
        "conflicts": len(conflicts),
        "missing_values": len(missing),
        "extended_context": len(extended),
        "data_quality_notes": len(dq_notes),
        "questions": len(questions),
        **processed_output_counts(processed_outputs),
        **({HEADER_COMMENT_RUNS_NOT_READ: comment_runs_not_read} if comment_runs_not_read else {}),
        **({NOT_A_CONFLICT_COUNT: sum(not_conflicts.values())} if not_conflicts else {}),
    }
    eligible = sum(1 for c in out_candidates if c["eligibility_for_official_record"]["eligible"])
    readiness = {
        "stage": "extracted" if sources else "unreadable",
        "is_official_record": False,
        "official_record_ready": False,
        "eligible_value_count": eligible,
        "blocking": {
            "conflicts": len(conflicts),
            "needs_review": counts["needs_review"],
            "missing": len(missing),
            "unread_files": len(unread),
        },
        "next_step": (
            "Review the conflicts and the values that need review with the scientist who "
            "ran the beamtime, and look at the unread files. No value here is confirmed by a "
            "scientist; a value a registered rule filled from the evidence (value state filled) "
            "is not asked and goes into a draft as inferred, for the scientist to review at the end."
        ),
    }

    inv = dict(reading.inventory or {})
    source_root = {
        "label": reading.root_label,
        "kind": source_kind,
        "local_only": True,
        "entry_count": int(inv.get("entry_count") or 0),
        "total_bytes": int(inv.get("total_bytes") or 0),
        "refused_count": len(inv.get("refused") or ()),
        "truncated_reason": inv.get("truncated_reason"),
        "duplicate_group_count": int(inv.get("duplicate_group_count") or 0),
    }
    if local_root_hint:
        source_root["local_root_hint"] = local_root_hint

    profiles_used = sorted(
        {(b["profile_id"], b["profile_version"]) for b in naming}, key=lambda t: (t[0], str(t[1]))
    )
    bundle = {
        "format": FORMAT_ID,
        "format_version": FORMAT_VERSION,
        "fill_rule_set": FILL_RULE_SET,  # 1.18.0: the fill rules this import was derived under
        "is_official_record": False,
        "official_record_notice": OFFICIAL_RECORD_NOTICE,
        "bundle_id": bundle_id or new_record_id(),
        "created_utc": created_utc,
        "generator": {
            "tool": "isaac import",
            "tool_version": tool_version,
            "engine": "isaac_api.historical_import.read_archive_at",
            "isaac_commit": isaac_commit,
            "walker_id": reading.walker_id,
            "classifier_ids": sorted(classifiers_seen),
            "readers": [
                {"reader_id": r, "version": _reader_version(r)} for r in sorted(readers_seen)
            ],
            "naming_profiles": [
                {"profile_id": p, "profile_version": v} for p, v in profiles_used
            ],
            "profile_request": profile_request,
        },
        "source_root": source_root,
        "sources": sources,
        "unread_files": unread,
        "experiment": {
            "label": reading.root_label,
            "context_candidate_ids": shared_bundle_ids,
            "element_evidence": [
                {**dict(e), "source_id": sid_of.get(e.get("source_path"))}
                for e in reading.element_evidence
            ] + scanned_edge_evidence(xdc_runs, runs_by_id, sid_of),
            "temperature_statements": [
                {**dict(t), "source_id": sid_of.get(t.get("source_path"))}
                for t in reading.temperature_statements
            ],
            "acquisition_system": acquisition_system,
            "beamtime_contributor_ids": [
                p["contributor_id"] for p in contributors.values() if p["scope"] == "beamtime"
            ],
            # 1.20.0: the readme's header lines, for the group rule (FILL_GROUP_RULE_ID)
            **({"beamtime_header_lines": header_lines} if header_lines is not None else {}),
            # 1.27.0 (DEC-106): the logbook's lines naming a potential reference, for the scale rule (FILL_SCALE_RULE_ID)
            **({"potential_reference_lines": reference_lines} if reference_lines is not None else {}),
            **({"logbook_file_rows": logbook_rows} if logbook_rows is not None else {}),
            # 1.28.0: where each logbook's sample sections start (a general line is before the first)
            **({"logbook_sections": logbook_sections} if logbook_sections is not None else {}),
            # 1.32.0: every Step row of the logbook's tables, a File Number or not (the step-row history rule)
            **({"logbook_step_rows": logbook_steps} if logbook_steps is not None else {}),
            "statement": (
                "Experiment-level context the sources state for the whole beamtime. "
                "Context, not run values: nothing here is copied onto a run."
            ),
        },
        "samples": samples,
        "runs": runs,
        "contributors": list(contributors.values()),
        "naming_profiles": naming,
        "candidates": out_candidates,
        "conflicts": conflicts,
        "missing_values": missing,
        "unmapped_statements": unmapped,
        "extended_context": extended + generic_statements,
        "data_quality_notes": list(dq_notes.values()),
        "questions": questions,
        "ai_interpretations": [],
        "scientist_decisions": decisions,
        # Filled by later steps: LOCAL-P (grouping, processing) and the mutation commands.
        "record_groups": [],
        "processing_results": [],
        "exposures": [],
        # 1.2.0: the scientists' own processed outputs — reference results, never runs.
        "processed_outputs": processed_outputs,
        "validation": {
            "bundle_schema": {
                "status": "valid",
                "schema_id": bundle_schema()["$id"],
                "checked_utc": created_utc,
            },
            "official_record_validation": {
                "status": "not_applicable",
                "reason": (
                    "A bundle is not an official record. Official validation runs on an "
                    "exported record (`isaac validate <record> --official`)."
                ),
            },
            "statement": (
                "Checked against bundle-v1 (schema plus bounds, state and reference "
                "consistency) when written. `isaac bundle check <dir>` re-checks it."
            ),
        },
        "readiness": readiness,
        "counts": counts,
        "bounds": {
            "max_runs": MAX_RUNS,
            "max_candidates": MAX_CANDIDATES,
            "max_evidence_per_candidate": MAX_EVIDENCE_PER_CANDIDATE,
            "max_string_chars": MAX_STRING_CHARS,
            "max_bundle_bytes": MAX_BUNDLE_BYTES,
            "strings_truncated": 0,
            "evidence_windows_truncated": windows_truncated[0],
            "candidates_truncated_by_engine": bool(reading.candidates_truncated),
            "engine_candidate_total": int(reading.candidate_total),
        },
        "authorities": dict(AUTHORITIES),
    }
    _mark_generic_reads(bundle, generic_read)
    refresh_questions(bundle)
    apply_derivations(bundle)
    counter = [0]
    bundle = _clamp_strings(bundle, counter)
    bundle["bounds"]["strings_truncated"] = counter[0]
    if len(encode(bundle)) > MAX_BUNDLE_BYTES:
        raise BundleBoundsExceeded(
            f"The bundle would exceed {MAX_BUNDLE_BYTES} bytes; nothing was written."
        )
    return bundle


def _run_order(bundle: Mapping) -> dict[str | None, tuple]:
    """Sort key per run id: by record group (when LOCAL-P has grouped), then run order.
    Record-scope (``None``) sorts first."""
    by_key = {r["run_key"]: r["run_id"] for r in bundle["runs"]}
    order: dict[str | None, tuple] = {None: (-1, -1)}
    for gi, g in enumerate(bundle.get("record_groups") or ()):
        for key in g.get("member_run_keys") or ():
            rid = by_key.get(key)
            if rid is not None and rid not in order:
                order[rid] = (gi, len(order))
    base = len(bundle.get("record_groups") or ())
    for i, r in enumerate(bundle["runs"]):
        order.setdefault(r["run_id"], (base, i))
    return order


def _required_for(path: str, required: Sequence[str]) -> str | None:
    for req in required:
        if path == req or path.startswith(req + "."):
            return req
    return None


def refresh_questions(bundle: dict) -> dict:
    """(Re)build ``questions[]``: conflicts, needs-review values with a field, and —
    since 1.1.0 — ``missing_value`` questions ONLY for values the official record
    REQUIRES (:func:`required_record_paths`), ordered by record (record groups when
    present, else runs), record-scope first. Answered targets keep their question; a
    question is about a value, not about whether it has been answered. The ONE exception is the
    beamtime-scope ``confirm_clock_time_zone`` question (1.4.0), which is about a fact no file
    states and is asked only while no ``set_clock_time_zone`` decision exists."""
    _derive_local_clock_starts(bundle)  # so a prompt below quotes what the zone decision gives now
    questions: list[dict] = []
    macro_questions: list[dict] = []  # r5f M7: last, so no older question's position (its q-id) moves
    for conflict in bundle["conflicts"]:
        (macro_questions if conflict["kind"] == MACRO_SETPOINT_CONFLICT_KIND else questions).append(
            {
                "question_id": "",
                "kind": "resolve_conflict",
                "target": {"kind": "conflict", "id": conflict["conflict_id"]},
                "run_id": conflict["run_ids"][0] if conflict["run_ids"] else None,
                "prompt": (
                    f"The sources disagree ({conflict['kind']}"
                    + (f", {conflict['subject']}" if conflict["subject"] else "")
                    + "). Which reading is right? Nothing has been chosen for you."
                ),
                "options": [r["value"] for r in conflict["readings"]],
            }
        )
    reconfirm = {x["candidate_id"]: x["reason"] for x in local_clock_reconfirm(bundle)}
    for cand in bundle["candidates"]:
        if cand["extracted_state"] == STATE_NEEDS_REVIEW and cand["target_field_path"] and is_local_clock_start(cand):
            # A LOCAL clock literal is never offered as an answer for a *_utc field: before a zone the
            # question has no option and says it waits on the zone; after, its one option is the UTC value.
            clock = cand.get("local_clock") or {}
            if cand["candidate_id"] in reconfirm:
                prompt = f"{cand['target_field_path']}: {reconfirm[cand['candidate_id']]}"
            elif clock.get("status") == LOCAL_CLOCK_AWAITING:
                prompt = (f"{cand['target_field_path']}: waits on the instrument clock's time zone (no file states it); "
                          "nothing can be confirmed until it is stated (see the confirm_clock_time_zone question).")
            else:
                prompt = f"{cand['target_field_path']}: {clock.get('explanation') or cand['state_basis']['not_proposable_summary']}"
            questions.append(
                {
                    "question_id": "",
                    "kind": "confirm_value",
                    "target": {"kind": "candidate", "id": cand["candidate_id"]},
                    "run_id": cand["run_id"],
                    "prompt": prompt,
                    "options": [cand["value"]] if cand["value"] is not None else [],
                }
            )
            continue
        if cand["extracted_state"] == STATE_NEEDS_REVIEW and cand["target_field_path"]:
            questions.append(
                {
                    "question_id": "",
                    "kind": "confirm_value",
                    "target": {"kind": "candidate", "id": cand["candidate_id"]},
                    "run_id": cand["run_id"],
                    "prompt": (
                        f"{cand['target_field_path']}: "
                        + (cand["state_basis"]["not_proposable_summary"] or "needs your review.")
                    ),
                    "options": list(cand["observed_literals"]),
                }
            )
    zone_question = clock_zone_question(bundle)
    if zone_question is not None:
        questions.append(
            {
                "question_id": "",
                "kind": "confirm_clock_time_zone",
                "target": {"kind": "experiment", "id": "experiment"},
                "run_id": None,
                "prompt": zone_question["text"],
                "options": [],  # NO suggested value: no file states the zone
            }
        )
    control_mode = control_mode_by_run(bundle)
    reaction_runs = {
        cand["run_id"] for cand in bundle["candidates"]
        if cand["target_field_path"] in ("context.electrochemistry.reaction", "context.reaction.name")
    }
    ex_situ = ex_situ_run_ids(bundle)  # slice 5f: no reaction ran, so drive and catalysis are not required
    order = _run_order(bundle)
    missing_qs = []
    required_by_mode: dict[str | None, tuple[str, ...]] = {}  # r5f: the schema is read once per control mode, not per value
    for m in bundle["missing_values"]:
        mode = control_mode.get(m["run_id"])
        if mode not in required_by_mode:
            required_by_mode[mode] = required_record_paths(control_mode=mode) + PORTAL_REQUIRED_PATHS
        required = required_by_mode[mode]
        if m["run_id"] in reaction_runs and m["run_id"] not in ex_situ:
            required = required + REACTION_REQUIRED_PATHS
        req = _required_for(m["target_field_path"], required)
        if req is None:
            continue
        missing_qs.append(
            (
                order.get(m["run_id"], (10**9, 10**9)),
                m["value_id"],
                {
                    "question_id": "",
                    "kind": "missing_value",
                    "target": {"kind": "missing_value", "id": m["value_id"]},
                    "run_id": m["run_id"],
                    "prompt": (
                        f"{m['target_field_path']} is required by the official record "
                        f"({req}) and no source states it. What is it? Leave it missing if "
                        "nobody knows; nothing is defaulted."
                    ),
                    "options": [],
                    "required_by": req,
                },
            )
        )
    questions.extend(q for _, _, q in sorted(missing_qs, key=lambda t: (t[0], t[1])))
    questions.extend(macro_questions)
    for i, q in enumerate(questions, 1):
        q["question_id"] = f"q-{i:04d}"
    bundle["questions"] = questions
    bundle.setdefault("counts", {})["questions"] = len(questions)
    return bundle


def _profile_version(profile_id: str) -> str | None:
    from ..bl15 import profiles as prof

    registered = prof.profile_for(profile_id)
    return registered.profile_version if registered is not None else None


def sanitized_refusal(refusal: Mapping) -> dict:
    """ONE walk refusal with an absolute or escaping member name WITHHELD — the name and
    the walker's detail (which quotes it) both. Used for bundle.json AND
    reading.full.json, so neither file carries what the other withholds (review L1)."""
    raw_path = refusal.get("archive_path")
    safe = _safe_relative(raw_path)
    detail = str(refusal.get("detail") or refusal.get("reason") or "refused by the walk")
    if raw_path and safe is None:
        detail = (
            f"Refused by the walk ({refusal.get('reason')}): the member's name is "
            "absolute or escapes the archive root, so it is withheld. Nothing was read "
            "from it and nothing was extracted."
        )
    return {"archive_path": safe, "reason": str(refusal.get("reason") or "refused"), "detail": detail}


def full_reading(reading, candidates) -> dict:
    """``reading.full.json``: the raw engine state, under the SAME minimisation and bounds
    as the bundle — refusals sanitised, strings clamped visibly, total size capped."""
    state = reading.to_state()
    inv = dict(state.get("inventory") or {})
    inv["refused"] = [sanitized_refusal(r) for r in inv.get("refused") or ()]
    state["inventory"] = inv
    full = {
        "note": (
            "Raw engine state (ArchiveReading.to_state() and every candidate's to_state()), "
            "kept for lookup. NOT the bundle contract; bundle.json is. It holds parser "
            "values: reading it directly is an exposure the CLI cannot record."
        ),
        "reading": state,
        "candidates": [c.to_state() for c in candidates],
    }
    counter = [0]
    full = _clamp_strings(full, counter)
    full["strings_truncated"] = counter[0]
    if len(encode(full)) > MAX_BUNDLE_BYTES:
        raise BundleBoundsExceeded(f"reading.full.json would exceed {MAX_BUNDLE_BYTES} bytes; nothing was written.")
    return full


def _plain_reason(candidate) -> str | None:
    from .. import historical_import as hist

    return hist.plain_reason_of(candidate)


#: The engine's "this build cannot write it" is about the WEBSITE's write routes. For a field
#: only the local path answers (UPSTREAM_TARGET_FIELDS, LOCAL_ANSWER_FIELDS) it is not true here.
LOCAL_WRITE_PATH_REASON = (
    "The website cannot write this field yet, but this local import can: confirm or correct it, "
    "and a confirmed value goes toward the record."
)


def _hosted_technique_reason() -> str | None:
    """The engine's short reason for an acquisition-method reading — written for the HOSTED website
    ("yours to choose in Add to Experiment", a step this local import does not have)."""
    from ..bl15 import evidence as ev
    from ..bl15 import mapping as mp

    return mp.CONCEPT_SUMMARIES.get(ev.CONCEPT_ACQUISITION_METHOD)


#: The same reason in THIS import's words: the technique is chosen here, by answering its question.
LOCAL_TECHNIQUE_REASON = ("The files name a method, not one of the schema's techniques, so the technique is yours "
                          "to choose here, from its allowed values.")


def _local_summary(path: str | None, summary: str | None) -> str | None:
    """The short reason a LOCAL question shows, in this import's own words. The hosted website's
    wording is unchanged (the engine's text, kept whole in ``not_proposable_reason``)."""
    from .. import historical_import as hist

    if summary == hist.PLAIN_REASON_NO_WRITE_PATH and (path in UPSTREAM_TARGET_FIELDS or path in LOCAL_ANSWER_FIELDS):
        return LOCAL_WRITE_PATH_REASON
    if summary is not None and summary == _hosted_technique_reason():
        return LOCAL_TECHNIQUE_REASON
    return summary


def _local_plain_reason(candidate) -> str | None:
    return _local_summary(candidate.target_field_path, _plain_reason(candidate))


def _value_id_order(path: str) -> tuple[int, str]:
    """Missing values are numbered in path order, except that a path made writable at or after
    :data:`VALUE_IDS_APPEND_FROM` comes after every older path (in the order its version was
    added): adding a writable field never renumbers the value ids an older build gave."""
    start = _VERSION_ORDER.index(VALUE_IDS_APPEND_FROM)
    for version, paths in WRITABLE_ADDED_IN.items():
        at = _VERSION_ORDER.index(version)
        if path in paths and at >= start:
            return (at - start + 1, path)
    return (0, path)


#: The reason a per-run ANSWER SLOT says it exists (``mutations.run_answer_targets``): the import asked the field
#: once for the whole beamtime, and the scientist answered it for some runs only. :func:`is_answer_slot` reads it.
ANSWER_SLOT_REASON = (
    "The files state this field only once for the whole beamtime (question {question}), not for this run. A "
    "scientist answered it for this run's group alone ({how}), so this slot holds that answer. The beamtime-wide "
    "reading is never copied onto the run (DEC-69)."
)
_ANSWER_SLOT_LEAD = ANSWER_SLOT_REASON.split("{question}", 1)[0]
_ANSWER_SLOT_QUESTION = re.compile(re.escape(_ANSWER_SLOT_LEAD) + r"(Q-[0-9a-f]{10})\)")


def is_answer_slot(m: Mapping) -> bool:
    """A missing value ``mutations.run_answer_targets`` added: one run's answer to a field the import asks once for
    the whole beamtime. It belongs to THAT run only (``records.compose_group`` fills a group from slots only when
    every member run is covered)."""
    return (m.get("run_id") is not None and m.get("target_write_scope") == "run"
            and str(m.get("reason") or "").startswith(_ANSWER_SLOT_LEAD))


def answer_slot_question(m: Mapping) -> str | None:
    """The id of the beamtime-wide question an answer slot answers for its run (its reason names it), or ``None``."""
    hit = _ANSWER_SLOT_QUESTION.match(str(m.get("reason") or "")) if is_answer_slot(m) else None
    return hit.group(1) if hit else None


def _missing(n, run_id, path, scope, reason, beamtime_targets, writable) -> dict:
    return {
        "value_id": f"miss-{n + 1:04d}",
        "run_id": run_id,
        "target_field_path": path,
        "target_write_scope": scope,
        "value": None,
        "extracted_state": STATE_MISSING,
        "value_state": STATE_MISSING,
        "reason": reason,
        "beamtime_context_candidate_ids": list(beamtime_targets.get(path, [])),
        "eligibility_for_official_record": eligibility_for_official_record(
            STATE_MISSING, target_field_path=path, value=None, writable_paths=writable
        ),
    }


def _normalization_of(item) -> list[dict]:
    if item is None or not getattr(item, "normalization_rule", None):
        return []
    normalized = item.normalized_value
    if normalized is None or normalized == item.raw_literal:
        return []
    rule_id = _rule_id(item.normalization_rule) or "unnamed_stored_rule"
    return [
        {
            "step": "normalize",
            "rule_id": rule_id,
            "from": item.raw_literal,
            "to": normalized,
            "unit": getattr(item, "unit", None),
        }
    ]


def _witness_pairs(reading: Mapping, archive_paths: Sequence[str]) -> list[tuple[str | None, str, str]]:
    """``[(archive_path or None, locator-within, full locator)]`` for ONE disagreement reading."""
    locators = [loc for loc in reading.get("locators") or () if isinstance(loc, str)]
    source_ids = [s for s in reading.get("source_ids") or () if isinstance(s, str)]
    out = []
    for i, loc in enumerate(locators):
        split = _split_locator(loc, archive_paths)
        if split is not None:
            out.append((split[0], split[1], loc))
            continue
        if len(source_ids) == 1:
            path = source_ids[0]
        elif len(source_ids) == len(locators):
            path = source_ids[i]
        else:
            path = None
        full = f"{path} · {loc}" if path else loc
        out.append((path, loc, full))
    if not out:
        for path in source_ids:
            out.append((path, "", path))
    return out


def _evidence_for(c, bundle_cid, key, archive_paths, sid_of, ev_index) -> tuple[list[dict], int]:
    """EVERY witness the engine kept for a candidate — never flattened to one origin."""
    full: list[dict] = []
    derived_by_rule = bool(c.resolved_by_rule) and c.unresolved_reason is None and c.proposed_value is not None

    def entry(path, within, full_loc, literal, relation, reading_index):
        item = ev_index.get((key, full_loc))
        method = "stored_rule" if derived_by_rule else "deterministic_parser"
        method_id = c.resolved_by_rule if derived_by_rule else (item.parser_id if item is not None else None)
        # A "path" that is not a manifest file (e.g. "(the macros in this import)", or a
        # measurement stem) is a DESCRIPTION, typed as such, never a relative_path.
        is_file = bool(path) and path in sid_of
        return {
            "evidence_id": f"{bundle_cid}.e{len(full) + 1:03d}",
            "source_id": sid_of.get(path) if is_file else None,
            "relative_path": _safe_relative(path) if is_file else None,
            "locator_kind": "source_file" if is_file else ("described" if path else "unlocated"),
            "locator": (within or full_loc) if is_file else (full_loc or within),
            "statement_key": key,
            "literal_value": literal,
            "method": method,
            "method_id": method_id,
            "relation": relation,
            "reading_index": reading_index,
            "normalization": _normalization_of(item),
        }

    if c.disagreement:
        for ri, reading in enumerate(c.disagreement):
            value = reading.get("value")
            used = {
                row.get("value")
                for row in (c.standing_resolution or {}).get("reading_used") or ()
                if isinstance(row, Mapping)
            }
            relation = (
                "supports"
                if (c.proposed_value is not None and value == c.proposed_value) or value in used
                else "contradicts"
            )
            for path, within, full_loc in _witness_pairs(reading, archive_paths):
                full.append(entry(path, within, full_loc, value, relation, ri))
        total = len(full)
    else:
        for st in c.supporting_statements:
            loc = str(st.get("locator") or "")
            split = _split_locator(loc, archive_paths)
            path, within = (split if split is not None else (None, loc))
            full.append(entry(path, within, loc, st.get("value"), "supports", None))
        total = max(len(full), c.supporting_statement_total or 0)
    # THE ENGINE'S OWN DERIVATION, RECORDED (real-data finding): a value a NAMED engine rule
    # produced from the statements (a lexicon member picked out of a structured reading, a
    # stored rule such as dry sample -> ex_situ) is not a literal and not the reader's
    # normalisation. It is recorded as a `derive` step naming that rule, so the validator
    # can VERIFY it (rule id == the candidate's rule; `from` == a witnessed reading) instead
    # of accepting an unexplained value. A value with no named rule gets no step, and the
    # validator still refuses it.
    if c.proposed_value is not None and not derived_by_rule:
        probe = {"rule": c.rule, "evidence": full}
        key_value = json.dumps(c.proposed_value, sort_keys=True)
        rid = _rule_id(c.rule)
        if key_value not in witnessed_values(probe) and rid:
            for e in full:
                if e["relation"] != "supports":
                    continue
                source = e["normalization"][-1]["to"] if e["normalization"] else e["literal_value"]
                e["normalization"].append({"step": "derive", "rule_id": rid, "from": source, "to": c.proposed_value, "unit": None})
    window = full[:MAX_EVIDENCE_PER_CANDIDATE]
    return window, max(total, len(full))


def witnessed_values(candidate: Mapping) -> set[str]:
    """Every value a candidate's evidence VOUCHES for (JSON-canonical): each witness's
    literal, each recorded reader normalisation's output, and each ``derive`` step's output
    — but a ``derive`` step only when it names the candidate's OWN rule and starts from a
    reading a witness actually states (so a hand-added step cannot launder a value)."""
    base: set[str] = set()
    for e in candidate["evidence"]:
        if e["method"] == "ai_interpretation":
            continue
        base.add(json.dumps(e["literal_value"], sort_keys=True))
        for n in e["normalization"]:
            if n.get("step") != "derive":
                base.add(json.dumps(n["to"], sort_keys=True))
    out = set(base)
    own = _rule_id(candidate.get("rule"))
    for e in candidate["evidence"]:
        for n in e["normalization"]:
            if n.get("step") == "derive" and own and n.get("rule_id") == own and json.dumps(n["from"], sort_keys=True) in base:
                out.add(json.dumps(n["to"], sort_keys=True))
    return out


#: A file-name token that states a potential: ``800mV``, ``m800mV`` (minus), ``1p2V``, ``0.5V``. Read only for the
#: macro-versus-file-name comparison below, and only when the whole token reads cleanly.
_POTENTIAL_NAME_TOKEN = re.compile(r"^(?P<neg>m|n|neg|minus|-)?(?P<int>\d+)(?:[p.](?P<frac>\d+))?(?P<milli>m?)V$", re.IGNORECASE)
MACRO_SETPOINT_CONFLICT_KIND = "macro_setpoint_disagrees"
_MACRO_RUN_NUMBER = re.compile(r"^run0*(\d+)\.mac$", re.IGNORECASE)
SETPOINT_FIELD = "context.electrochemistry.potential_setpoint_V"
START_FIELD = "timestamps.acquired_start_utc"


def _potential_token_volts(token: str) -> float | None:
    """The volts a file-name potential token states (``m800mV`` -> -0.8), or ``None`` when it is not one."""
    m = _POTENTIAL_NAME_TOKEN.match(token)
    if not m:
        return None
    value = float(f"{m['int']}.{m['frac'] or '0'}")
    value = value / 1000 if m["milli"] else value
    return round(-value if m["neg"] else value, 6)


def _start_epoch(run_id: str, by_run: Mapping[str, Sequence[Mapping]]) -> float | None:
    """The one UTC start the run's candidates give (a ``#E`` epoch), or ``None`` (none, a local clock time, or two
    that differ): the timing the macro link needs."""
    from datetime import datetime

    found = set()
    for c in by_run.get(run_id, ()):
        v = c.get("value")
        if c.get("target_field_path") == START_FIELD and isinstance(v, str):
            try:
                t = datetime.fromisoformat(v.replace("Z", "+00:00"))
            except ValueError:
                continue
            if t.tzinfo is not None:
                found.add(t.timestamp())
    return found.pop() if len(found) == 1 else None


def _macro_setpoint_conflicts(runs: Sequence[Mapping], conflicts: Sequence[Mapping], candidates: Sequence[Mapping],
                              sources: Sequence[Mapping]) -> list[dict]:
    """r5f M7: ``macro_setpoint_disagrees`` conflicts (without ``conflict_id``), one per macro whose declared name was
    never acquired (``macro_declared_never_acquired``) but whose ACQUIRED counterpart states another set-point.

    The link is made only when all of these hold, else nothing is raised (the macro's own conflict stays as it was):
    the macro is ``run<N>.mac``; it declares ONE name and no file it declared was acquired; the macros ``run<N-1>`` and
    ``run<N+1>`` of the SAME FOLDER each declared exactly ONE acquired file, with a UTC start (a ``#E`` epoch), and no
    other macro of that folder has the same number; exactly ONE acquired run of that folder no macro declared started
    between those two times; its file name equals the declared name except for ONE token, which on both sides is a
    potential that reads cleanly in volts and differs; and its set-point candidate holds the file name's reading.
    A run number alone, or a time alone, links nothing. The new conflict hangs on the counterpart's set-point
    candidate, so the question reaches the record. Its answer is the scientist's (``--decision confirm --value <one
    reading>`` or ``correct``) and governs the candidate (:func:`candidate_decision`); the macro's own conflict and every
    id stay unchanged."""
    by_run: dict[str, list[Mapping]] = {}
    for c in candidates:
        if c.get("run_id"):
            by_run.setdefault(c["run_id"], []).append(c)
    path_of = {s["source_id"]: s["relative_path"] for s in sources}

    def key_of(macro_path: str | None) -> tuple[str, int] | None:
        """``(folder, N)`` of a ``run<N>.mac`` path, else ``None``: run numbers of different folders are not mixed."""
        p = PurePosixPath(macro_path or "")
        m = _MACRO_RUN_NUMBER.match(p.name)
        return (p.parent.as_posix(), int(m[1])) if m else None

    paths_of_key: dict[tuple[str, int], set[str]] = {}
    for sp in path_of.values():
        if (k := key_of(sp)) is not None:
            paths_of_key.setdefault(k, set()).add(sp)
    acquired_by_macro: dict[str, list[Mapping]] = {}
    for r in runs:
        for d in r.get("declared_by") or ():
            if d.get("acquired") and d.get("macro_path"):
                acquired_by_macro.setdefault(d["macro_path"], []).append(r)
    never_by_macro: dict[str, int] = {}
    for cf in conflicts:
        if cf.get("kind") == "macro_declared_never_acquired":
            wp = ((cf["readings"][0]["witnesses"] or [{}])[0]).get("relative_path")
            never_by_macro[wp] = never_by_macro.get(wp, 0) + 1

    def declared_start(key: tuple[str, int]) -> float | None:
        """The UTC start of the ONE acquired file the macro with this key declared, else ``None``."""
        paths = paths_of_key.get(key) or set()
        if len(paths) != 1:
            return None
        found = acquired_by_macro.get(next(iter(paths))) or []
        if len(found) != 1 or len(found[0].get("declared_by") or ()) != 1:
            return None
        return _start_epoch(found[0]["run_id"], by_run)

    undeclared = [r for r in runs if r.get("run_candidate") and not r.get("declared_by")]
    out: list[dict] = []
    taken: set[str] = set()
    for cf in conflicts:
        if cf.get("kind") != "macro_declared_never_acquired" or not cf.get("subject"):
            continue
        w = (cf["readings"][0]["witnesses"] or [{}])[0]
        key = key_of(w.get("relative_path"))
        if (key is None or len(paths_of_key.get(key) or ()) != 1 or acquired_by_macro.get(w["relative_path"])
                or never_by_macro.get(w["relative_path"]) != 1):
            continue
        folder, n = key
        lo, hi = declared_start((folder, n - 1)), declared_start((folder, n + 1))
        if lo is None or hi is None or not lo < hi:
            continue
        inside = [r for r in undeclared if PurePosixPath(path_of.get(r.get("acquisition_source_id")) or "").parent.as_posix() == folder
                  and (t := _start_epoch(r["run_id"], by_run)) is not None and lo < t < hi]
        if len(inside) != 1 or inside[0]["run_id"] in taken:
            continue
        run = inside[0]
        mine, theirs = str(cf["subject"]).split("_"), str(run["stem"]).split("_")
        differ = [i for i in range(len(mine)) if len(mine) == len(theirs) and mine[i] != theirs[i]]
        if len(differ) != 1:
            continue
        said, found = _potential_token_volts(mine[differ[0]]), _potential_token_volts(theirs[differ[0]])
        cand = next((c for c in by_run.get(run["run_id"], ()) if c.get("target_field_path") == SETPOINT_FIELD), None)
        if said is None or found is None or said == found or cand is None or not (isinstance(cand.get("value"), (int, float))
                                                                 and abs(cand["value"] - found) < 1e-9):
            continue
        taken.add(run["run_id"])
        out.append({
            "engine_conflict_id": None,
            "kind": MACRO_SETPOINT_CONFLICT_KIND,
            "subject": SETPOINT_FIELD,
            "candidate_id": cand["candidate_id"],
            "run_ids": [run["run_id"]],
            "readings": [
                {"reading_index": 0, "value": found,
                 "witnesses": [{"source_id": run["acquisition_source_id"], "relative_path": path_of.get(run["acquisition_source_id"]),
                                "locator": "filename", "source_role": "human_label"}]},
                {"reading_index": 1, "value": said,
                 "witnesses": [{"source_id": w.get("source_id"), "relative_path": w.get("relative_path"),
                                "locator": w.get("locator") or "newfile", "source_role": "planned_acquisition"}]},
            ],
            "explanation": (f"The macro {w.get('relative_path')} started a file named {cf['subject']!r} (set-point {said} V); the file "
                            f"acquired in its place, started between run{n - 1} and run{n + 1} in time, is named "
                            f"{run['stem']!r} (set-point {found} V). The macro's number, the time slot and the name (but for the "
                            "potential) tie the two to one measurement, and they disagree. Which one is right is the scientist's call."),
            "recommendation": None,
            "resolution": None,
            "value_state": STATE_CONFLICTING,
        })
    return out


def _conflict_from_candidate(conflict_id, c, bundle_cid, run_id, engine_conflict, archive_paths, sid_of) -> dict:
    roles: dict[tuple[str, str], str] = {}
    if isinstance(engine_conflict, Mapping):
        for r in engine_conflict.get("readings") or ():
            roles[(str(r.get("source_path")), str(r.get("locator")))] = r.get("source_role")
    readings = []
    for ri, reading in enumerate(c.disagreement):
        witnesses = []
        for path, within, _full in _witness_pairs(reading, archive_paths):
            witnesses.append(
                {
                    "source_id": sid_of.get(path) if path else None,
                    "relative_path": _safe_relative(path),
                    "locator": within or _full,
                    "source_role": roles.get((str(path), str(within))),
                }
            )
        if not witnesses:
            witnesses.append(
                {"source_id": None, "relative_path": None, "locator": "unlocated", "source_role": None}
            )
        readings.append({"reading_index": ri, "value": reading.get("value"), "witnesses": witnesses})
    return {
        "conflict_id": conflict_id,
        "engine_conflict_id": engine_conflict.get("conflict_id")
        if isinstance(engine_conflict, Mapping)
        else c.candidate_id,
        "kind": str(engine_conflict.get("kind"))
        if isinstance(engine_conflict, Mapping)
        else "field_disagreement",
        "subject": engine_conflict.get("subject")
        if isinstance(engine_conflict, Mapping)
        else c.target_field_path or c.candidate_id.split("::", 1)[-1],
        "candidate_id": bundle_cid,
        "run_ids": [run_id] if run_id else [],
        "readings": readings,
        "explanation": engine_conflict.get("explanation")
        if isinstance(engine_conflict, Mapping)
        else c.rule,
        "recommendation": engine_conflict.get("recommendation")
        if isinstance(engine_conflict, Mapping)
        else None,
        "resolution": (
            {
                "resolved_by_rule": c.resolved_by_rule,
                "standing_resolution": dict(c.standing_resolution) if c.standing_resolution else None,
                "authority": "stored_rule_not_a_scientist_decision_about_these_files",
            }
            if c.resolved_by_rule
            else None
        ),
        "value_state": STATE_NEEDS_REVIEW if c.resolved_by_rule else STATE_CONFLICTING,
    }


# --- loader + validator ---------------------------------------------------------------


class BundleInvalid(ValueError):
    """A bundle file that cannot be read or does not meet the v1 contract."""

    def __init__(self, errors: Sequence[str]):
        super().__init__("; ".join(errors[:5]))
        self.errors = list(errors)


def bundle_path(location: Path) -> Path:
    location = Path(location)
    return location / BUNDLE_FILE if location.is_dir() else location


def load_bundle(location: Path) -> dict:
    """Read ``bundle.json`` (or the dir holding it). Refuses oversize BEFORE parsing."""
    path = bundle_path(location)
    try:
        size = path.stat().st_size
    except OSError as exc:
        raise BundleInvalid([f"cannot read {path.name}: {type(exc).__name__}"]) from exc
    if size > MAX_BUNDLE_BYTES:
        raise BundleInvalid([f"{path.name} is {size} bytes, over the bound of {MAX_BUNDLE_BYTES}"])
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise BundleInvalid([f"{path.name} is not readable JSON: {exc}"]) from exc
    if not isinstance(data, dict):
        raise BundleInvalid([f"{path.name} does not hold a JSON object"])
    return data


def _added_since(version: str | None) -> frozenset:
    """Writable paths added after ``version`` (all of them for an unknown version)."""
    at = _VERSION_ORDER.index(version) if version in _VERSION_ORDER else -1
    out: set = set()
    for v, paths in WRITABLE_ADDED_IN.items():
        if _VERSION_ORDER.index(v) > at:
            out |= paths
    return frozenset(out)


def stale_eligibility(bundle: Mapping) -> list[dict]:
    """Values whose STORED eligibility differs from this build's derivation ONLY because this
    build can write a field the storing build could not (:data:`WRITABLE_ADDED_IN`), or because an
    older build stored a non-finite answer as eligible, which this build never does. Each with
    its id, path, state, before/now and why. Also every value :func:`allowed_list_rederivations`
    names (its field's allowed values are now the export target's list). Empty for a bundle of this
    format version holding no non-finite answer and no such value."""
    added = _added_since(bundle.get("format_version"))
    has_non_finite = next(iter(non_finite_numbers(bundle.get("scientist_decisions") or ())), None) is not None
    moved = allowed_list_rederivations(bundle)
    # 1.18.0: a bundle an older build stored, which the next save labels 1.18.0+, is derived WITH fills; and a 1.18.0+
    # bundle an earlier fill rule set derived is re-derived under this build's (fill_rule_set_stale)
    older_label = fills_apply(bundle) and not fill_stored_at(bundle.get("format_version"))
    # 1.24.0 (DEC-102): a value carried over from an answer whose field's list moved moves with it (a carried copy of a
    # value now refused is no longer filled, and one now accepted is): re-derived, as a fill rule change is
    fill_pending = older_label or fill_rule_set_stale(bundle) or bool(moved and fills_apply(bundle))
    if not added and not has_non_finite and not fill_pending:
        return moved
    expected = apply_derivations(json.loads(json.dumps(bundle)))
    decision_of = _decisions_by_target(bundle.get("scientist_decisions") or ())
    out = []
    for kind, section, key in (("candidate", "candidates", "candidate_id"), ("missing_value", "missing_values", "value_id")):
        for obj, e in zip(bundle[section], expected[section]):
            path = obj.get("target_field_path")
            before = bool((obj.get("eligibility_for_official_record") or {}).get("eligible"))
            now = bool(e["eligibility_for_official_record"]["eligible"])
            moved_fill = (bool(FILL_STATES & {e["value_state"], obj.get("value_state")})
                          and (e["value_state"] != obj.get("value_state")
                               or json.dumps(e.get("fill"), sort_keys=True) != json.dumps(obj.get("fill"), sort_keys=True)))
            if fill_pending and moved_fill:
                stored_by = (f"the storing build ({bundle.get('format_version')})" if older_label else
                             f"the fill rule set that stored it ({bundle.get('fill_rule_set', 'none recorded')}; this "
                             f"build's is {FILL_RULE_SET})" if fill_rule_set_stale(bundle) else
                             "the build that stored it, under its field's older list of allowed values")
                if e["value_state"] in FILL_STATES:
                    rule_id = (e.get("fill") or {}).get("rule_id")
                    why = (f"this build fills it by rule {rule_id} (DEC-96: a value a registered rule supports and no "
                           f"scientist decided is filled, not asked); {stored_by} stored it as {obj.get('value_state')}"
                           ": " + ("eligible now" if now else "not eligible now") + "; it goes into a draft as inferred, "
                           "naming its rule, and any decision wins over it")
                else:
                    why = (f"this build's fill rules no longer fill it ({stored_by} filled it by rule "
                           f"{(obj.get('fill') or {}).get('rule_id')}): it is {e['value_state']} now and "
                           + ("eligible" if now else "not eligible") + "; it is asked again")
                out.append({"kind": kind, "id": obj[key], "target_field_path": path, "run_id": obj.get("run_id"),
                            "value_state": e["value_state"], "eligible_before": before, "eligible_now": now,
                            "decision_id": None, "fill_moved": True, "reason": why[:600]})
                continue
            d = candidate_decision(bundle, obj, decision_of) if kind == "candidate" else decision_of.get((kind, obj[key]))
            if before and not now and d is not None and non_finite_problem(
                    final_value(obj.get("value") if kind == "candidate" else None, d, obj.get("readings"))) is not None:
                # an older build accepted `--json --value=NaN`; this build never makes a non-finite number eligible
                out.append({"kind": kind, "id": obj[key], "target_field_path": path, "run_id": obj.get("run_id"),
                            "value_state": e["value_state"], "eligible_before": before, "eligible_now": now,
                            "decision_id": d.get("decision_id"),
                            "reason": ("an older build stored this non-finite number (NaN or infinity) as eligible; this build "
                                       "never does: not eligible now — answer the field again with a number")})
                continue
            if path in added and before != now:
                reason = f"this build can now write {path}"
                if e["value_state"] == STATE_SCIENTIST_CONFIRMED:
                    reason += ("; a scientist confirmed it while the storing build could not write the field: "
                               + ("eligible now" if now else "not eligible now"))
                    if now and path in COMPOSES_ONLY_WITH:
                        reason += f"; composes only beside a confirmed {COMPOSES_ONLY_WITH[path].rsplit('.', 1)[-1]}"
                out.append({"kind": kind, "id": obj[key], "target_field_path": path, "run_id": obj.get("run_id"),
                            "value_state": e["value_state"], "eligible_before": before, "eligible_now": now,
                            "decision_id": (d or {}).get("decision_id"), "reason": reason[:600]})
    named = {(x["kind"], x["id"]) for x in out}
    return out + [x for x in moved if (x["kind"], x["id"]) not in named]


def changes_since(version: str | None) -> list[str]:
    """:data:`CHANGES_ADDED_IN` statements of the versions after ``version`` (all of them for an unknown one)."""
    at = _VERSION_ORDER.index(version) if version in _VERSION_ORDER else -1
    return [text for v, text in CHANGES_ADDED_IN.items() if _VERSION_ORDER.index(v) > at]


def import_rules_missing(bundle: Mapping) -> list[tuple[str, str]]:
    """``[(run source_type, rule id)]`` for import rules a LATER format added
    (:data:`IMPORT_RULES_ADDED_IN`) that this bundle has runs for and no candidate of: an older
    build imported it, and only a re-import applies the rule. Empty for a bundle of this version."""
    version = bundle.get("format_version")
    at = _VERSION_ORDER.index(version) if version in _VERSION_ORDER else -1
    have = {_rule_id(c.get("rule")) for c in bundle.get("candidates") or ()}
    kinds = {r.get("source_type") for r in bundle.get("runs") or ()}
    out = []
    for v, rules in IMPORT_RULES_ADDED_IN.items():
        if _VERSION_ORDER.index(v) > at:
            out += [(st, rid) for st, rid in rules if st in kinds and rid not in have]
    return out


def upgrade_statement(from_version: str | None, newly_writable: Iterable[str],
                      rules_missing: Iterable[tuple[str, str]] = (), quick_merge_run_ids: Sequence[str] = (),
                      average_title_run_ids: Sequence[str] = (), processed_title_run_ids: Sequence[str] = ()) -> str:
    """THE ONE SENTENCE every surface prints about an upgrade of an older bundle. ``quick_merge_run_ids``
    (:func:`quick_merge_runs`): runs an older build made of the scientists' quick merges, which only a re-import
    keeps as processed outputs (review L5); ``average_title_run_ids`` (:func:`average_title_runs`, 1.13.0) the same for
    the files whose scan title states an average."""
    if list(newly_writable):
        text = (f"upgraded from {from_version}; fields this build can newly write have no answer slots on runs that "
                "lacked a parsed value — re-import to get them")
    else:
        text = f"upgraded from {from_version}"
    for source_type, rule_id in rules_missing:
        text += (f"; its {source_type.split(':', 1)[-1]} runs were imported before rule {rule_id} existed and carry "
                 "none of its candidates — re-import to get them")
    for change in changes_since(from_version):
        text += f"; {change}"
    ids = list(quick_merge_run_ids)
    if ids:
        text += (f"; {len(ids)} of its runs ({', '.join(ids[:5])}{', ...' if len(ids) > 5 else ''}) are files the engine "
                 "reads as processed spectra beside SPEC acquisitions (the scientists' quick merges), kept as runs by the "
                 "build that imported it — re-import to keep them as processed outputs")
    folder = [i for i in average_title_run_ids if i not in ids]
    if folder:
        text += (f"; {len(folder)} of its runs ({', '.join(folder[:5])}{', ...' if len(folder) > 5 else ''}) are files whose "
                 "scan title states an average, beside SPEC acquisitions (the scientists' averages), kept as runs by the build that "
                 "imported it — re-import to keep them as processed outputs")
    titled = [i for i in processed_title_run_ids if i not in ids and i not in folder]
    if titled:
        text += (f"; {len(titled)} of its runs ({', '.join(titled[:5])}{', ...' if len(titled) > 5 else ''}) are files whose "
                 "scan title names the scans it was computed from (1.16.0), kept as runs by the build that imported it "
                 "— re-import to keep them as processed outputs")
    return text


def record_format_upgrade(bundle: dict, *, from_version: str | None, to_version: str, decisions_before: int) -> dict:
    """Append ONE ``format_upgrades`` entry: an older bundle first written (re-derived) by this
    build. ``decisions_before`` is how many scientist decisions it held then, so a composition can
    tell an answer given under the old build's wording from one given after."""
    from datetime import datetime, timezone

    newly = sorted(_added_since(from_version))
    entry = {
        "from_format_version": str(from_version),
        "to_format_version": to_version,
        "derived_by_format_version": FORMAT_VERSION,
        "upgraded_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "decisions_before": int(decisions_before),
        "newly_writable_paths": newly,
        "statement": upgrade_statement(from_version, newly, import_rules_missing(bundle), quick_merge_runs(bundle),
                                       average_title_runs(bundle), processed_title_runs(bundle)),
    }
    bundle.setdefault("format_upgrades", []).append(entry)
    return entry


def needs_format_upgrade(bundle: Mapping) -> bool:
    """True when this build has not yet re-derived an older bundle (and logged it)."""
    if (not _added_since(bundle.get("format_version")) and not import_rules_missing(bundle)
            and not changes_since(bundle.get("format_version"))):
        return False
    return not any(u.get("derived_by_format_version") == FORMAT_VERSION for u in bundle.get("format_upgrades") or ())


def refresh_local_write_summaries(bundle: dict) -> int:
    """A candidate whose short reason is the engine's "this build cannot write it yet" while this
    local build DOES write its path gets :data:`LOCAL_WRITE_PATH_REASON` (the engine's full text
    stays in ``not_proposable_reason``). The import does this; an older bundle gets it on save."""
    n = 0
    for c in bundle.get("candidates") or ():
        sb = c.get("state_basis") or {}
        summary = sb.get("not_proposable_summary")
        local = _local_summary(c.get("target_field_path"), summary)
        if local != summary:
            sb["not_proposable_summary"] = local  # also the hosted "Add to Experiment" wording (LOCAL_TECHNIQUE_REASON)
            n += 1
    return n


def upgraded_before(bundle: Mapping, path: str | None, decision: Mapping | None) -> Mapping | None:
    """The ``format_upgrades`` entry under which ``decision`` (governing a value at ``path``) was
    made BEFORE this build re-derived the bundle, when ``path`` is one the old build could not
    write; else ``None``. Decision ids are sequential (``d-<n>``)."""
    if not path or not decision:
        return None
    try:
        n = int(str(decision.get("decision_id")).rsplit("-", 1)[-1])
    except ValueError:
        return None
    for u in bundle.get("format_upgrades") or ():
        if path in (u.get("newly_writable_paths") or ()) and n <= int(u.get("decisions_before") or 0):
            return u
    return None


def older_build_merged_groups(bundle: Mapping, expected: Mapping | None = None) -> list[str]:
    """Record groups an OLDER build stored as ``merged`` for a merge decision no regroup has applied yet:
    before polish c3 the decision alone made a group ``merged``; this build derives it ``proposed`` (the
    merge pending) until a regroup combines its runs. That stored status was right under the rule that
    wrote it, so it is valid history, never an error; the next save re-derives it (:func:`apply_derivations`)."""
    if not any(g.get("status") == "merged" for g in bundle.get("record_groups") or ()):
        return []
    if expected is None:
        expected = apply_derivations(json.loads(json.dumps(bundle)))
    latest = _decisions_by_target([d for d in bundle.get("scientist_decisions") or () if d.get("decision") in GROUP_STATUS_DECISIONS])
    return [g["group_id"] for g, e in zip(bundle.get("record_groups") or (), expected.get("record_groups") or ())
            if g.get("status") == "merged" and e.get("status") == "proposed"
            and (latest.get(("record_group", g["group_id"])) or {}).get("decision") == "merge"]


def validate_allowing_stale(bundle: Any, *, max_errors: int = 50) -> tuple[list[str], list[dict]]:
    """``(errors, stale)``: :func:`validate_bundle` with every STALE eligibility (and the count
    it moves) taken as this build re-derives it. ``errors`` empty and ``stale`` non-empty means
    the bundle is valid except that an older build stored it: any mutation re-derives it."""
    errors = validate_bundle(bundle, max_errors=max_errors)
    if not errors or not isinstance(bundle, dict):
        return errors, []
    try:
        stale = stale_eligibility(bundle)
    except (KeyError, TypeError, ValueError):
        return errors, []
    if not stale:
        return errors, []
    fixed = json.loads(json.dumps(bundle))
    expected = apply_derivations(json.loads(json.dumps(bundle)))
    ids = {(s["kind"], s["id"]) for s in stale}
    filled_ids = {(s["kind"], s["id"]) for s in stale if s.get("fill_moved")}
    for kind, section, key in (("candidate", "candidates", "candidate_id"), ("missing_value", "missing_values", "value_id")):
        for obj, e in zip(fixed[section], expected[section]):
            if (kind, obj[key]) in ids:
                obj["eligibility_for_official_record"] = e["eligibility_for_official_record"]
            if (kind, obj[key]) in filled_ids:
                # 1.18.0: the value this build fills, taken as this build derives it (state, fill block)
                obj["value_state"] = e["value_state"]
                if "fill" in e:
                    obj["fill"] = e["fill"]
                else:
                    obj.pop("fill", None)
    fixed["readiness"]["eligible_value_count"] = expected["readiness"]["eligible_value_count"]
    if filled_ids:
        # ...and only the counts a fill moves (the candidates' state counts and the missing values still missing)
        for k in ("candidate_extracted", "needs_review", "unmapped", "conflicting_candidates", "scientist_confirmed",
                  "rejected", "filled", "guessed"):
            if k in expected["counts"]:
                fixed["counts"][k] = expected["counts"][k]
        fixed["readiness"]["blocking"]["missing"] = expected["readiness"]["blocking"]["missing"]
        fixed["readiness"]["blocking"]["needs_review"] = expected["readiness"]["blocking"]["needs_review"]
    return validate_bundle(fixed, max_errors=max_errors), stale


def record_rederivation(bundle: dict, stale: Sequence[Mapping], *, to_version: str) -> None:
    """Append ``stale`` to ``bundle['eligibility_rederived']`` (the log a composition reads)."""
    if not stale:
        return
    from datetime import datetime, timezone

    at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    log = bundle.setdefault("eligibility_rederived", [])
    for s in stale:
        log.append({"kind": s["kind"], "id": s["id"], "target_field_path": s["target_field_path"],
                    "from_format_version": str(bundle.get("format_version")), "to_format_version": to_version,
                    "rederived_utc": at, "value_state": s["value_state"], "eligible_before": s["eligible_before"],
                    "eligible_now": s["eligible_now"], "decision_id": s.get("decision_id"), "reason": s["reason"]})


def validate_bundle(bundle: Any, *, max_errors: int = 50, encoded: bytes | None = None) -> list[str]:
    """Every way ``bundle`` breaks the v1 contract. Empty means valid. ``encoded``: :func:`encode` of this same
    ``bundle``, when the caller already has it (the size bound is read from it, so a save encodes once)."""
    errors: list[str] = []
    validator = bundle_validator()
    for err in sorted(validator.iter_errors(bundle), key=lambda e: list(e.absolute_path)):
        where = "/".join(str(p) for p in err.absolute_path) or "(root)"
        errors.append(f"schema: {where}: {err.message[:300]}")
        if len(errors) >= max_errors:
            return errors
    if not isinstance(bundle, dict) or errors:
        return errors
    # A non-finite number (NaN, Infinity) is NOT an error here: an older build could store one as an
    # answer (`decide --json --value=NaN`), and the decision log is append-only, so an error would make
    # the bundle unwritable for good. It is never eligible (value_problem), `bundle check` NAMES each one
    # (non_finite_findings), and no write may ADD one (new_non_finite_paths, mutations.save_bundle).

    size = len(encoded if encoded is not None else encode(bundle))
    if size > MAX_BUNDLE_BYTES:
        errors.append(f"bounds: bundle is {size} bytes, over {MAX_BUNDLE_BYTES}")
    for s in _iter_strings(bundle):
        if len(s) > MAX_STRING_CHARS:
            errors.append(f"bounds: a string of {len(s)} characters exceeds {MAX_STRING_CHARS}")
            break
    for c in bundle["candidates"]:
        if len(c["evidence"]) > MAX_EVIDENCE_PER_CANDIDATE:
            errors.append(f"bounds: {c['candidate_id']} carries more than {MAX_EVIDENCE_PER_CANDIDATE} evidence entries")
        if c["evidence_total"] < len(c["evidence"]):
            errors.append(f"bounds: {c['candidate_id']} evidence_total is below the evidence it carries")
        if c["evidence_truncated"] != (c["evidence_total"] > len(c["evidence"])):
            errors.append(f"bounds: {c['candidate_id']} evidence_truncated disagrees with evidence_total")

    # identifiers + references
    def _unique(rows, key, label):
        seen = set()
        for row in rows:
            if row[key] in seen:
                errors.append(f"reference: duplicate {label} {row[key]}")
            seen.add(row[key])
        return seen

    source_ids = _unique(bundle["sources"], "source_id", "source_id")
    run_ids = _unique(bundle["runs"], "run_id", "run_id")
    cand_ids = _unique(bundle["candidates"], "candidate_id", "candidate_id")
    conflict_ids = _unique(bundle["conflicts"], "conflict_id", "conflict_id")
    missing_ids = _unique(bundle["missing_values"], "value_id", "value_id")
    _unique(bundle["questions"], "question_id", "question_id")
    for s in bundle["sources"]:
        if _safe_relative(s["relative_path"]) is None:
            errors.append(f"paths: {s['source_id']} relative_path is absolute or escapes the root")
    for u in bundle["unread_files"]:
        if u["relative_path"] is not None and _safe_relative(u["relative_path"]) is None:
            errors.append("paths: an unread_files entry has an absolute or escaping path")
    # 1.12.0: a scan note names runs and (when the cited file is one) a source of THIS bundle, once each
    note_ids: set = set()
    for n in bundle.get("scan_notes") or ():
        if n["scan_note_id"] in note_ids:
            errors.append(f"reference: duplicate scan_note_id {n['scan_note_id']}")
        note_ids.add(n["scan_note_id"])
        if [r for r in n["run_ids"] if r not in run_ids]:
            errors.append(f"reference: scan note {n['scan_note_id']} names a run not in this bundle")
        if n["source_id"] is not None and n["source_id"] not in source_ids:
            errors.append(f"reference: scan note {n['scan_note_id']} names source {n['source_id']}, not in this bundle")
    held_ids = {g.get("group_id") for g in bundle.get("record_groups") or ()} | {
        g.get("group_id") for g in bundle.get("superseded_record_groups") or ()
    }
    not_applicable_ids = set()
    for r in bundle.get("processing_results") or ():
        if r.get("group_id") not in held_ids:
            errors.append(f"reference: processing result {processing_id(r)} names group {r.get('group_id')}, in neither record_groups nor superseded_record_groups")
        if processing_not_applicable(r):
            # RECOMPUTED, not trusted: a not-applicable result is no curve and carries no verdict
            pid = processing_id(r)
            not_applicable_ids.add(pid)
            if (r.get("qc") or {}).get("verdict") is not None:
                errors.append(f"consistency: processing result {pid} is not_applicable but carries a QC verdict")
            if (r.get("outputs") or {}).get("files"):
                errors.append(f"consistency: processing result {pid} is not_applicable but lists output files")
            if r.get("preferred_for_record"):
                errors.append(f"consistency: processing result {pid} is not_applicable but is preferred_for_record")
            code = r["applicability"].get("reason_code")
            if (code == NA_NO_SCANS) != (not r.get("inputs")):
                errors.append(f"consistency: processing result {pid} reason {code} disagrees with its {len(r.get('inputs') or ())} listed inputs")
            if code == NA_NO_XAS_CHANNEL:
                # the result's OWN record must show no channel formed from a scan that was read
                cc = r.get("channel_choice")
                read = [i for i in r.get("inputs") or () if not i.get("skip_reason")]
                if not isinstance(cc, Mapping) or (cc.get("energy") is not None and cc.get("mode") is not None):
                    errors.append(f"consistency: processing result {pid} says no_xas_channel but its channel_choice formed one (or is absent)")
                if not read:
                    errors.append(f"consistency: processing result {pid} says no_xas_channel but no scan was read")
                if any(i.get("used") for i in r.get("inputs") or ()):
                    errors.append(f"consistency: processing result {pid} says no_xas_channel but marks a scan used")
        for f in (r.get("outputs") or {}).get("files") or ():
            if _safe_relative(f.get("relative_path")) is None:
                errors.append(f"paths: processing result {processing_id(r)} names an output outside the bundle")
    for d in bundle["scientist_decisions"]:
        if d["target"]["kind"] == "processing_result" and d["target"]["id"] in not_applicable_ids:
            errors.append(
                f"decision: {d['decision_id']} decides processing result {d['target']['id']}, which is not_applicable "
                f"({NO_PROTOCOL_COVERS}); there is nothing to {d.get('decision')}"
            )
    for c in bundle["candidates"]:
        if c["run_id"] is not None and c["run_id"] not in run_ids:
            errors.append(f"reference: {c['candidate_id']} names unknown run {c['run_id']}")
        for e in c["evidence"]:
            if e["source_id"] is not None and e["source_id"] not in source_ids:
                errors.append(f"reference: {e['evidence_id']} names unknown source {e['source_id']}")
            if e["relative_path"] is not None and _safe_relative(e["relative_path"]) is None:
                errors.append(f"paths: {e['evidence_id']} path is absolute or escapes the root")
    for r in bundle["runs"]:
        for cid in r["candidate_ids"]:
            if cid not in cand_ids:
                errors.append(f"reference: {r['run_id']} names unknown candidate {cid}")
        for rid in r["shares_legacy_number_with"]:
            if rid not in run_ids:
                errors.append(f"reference: {r['run_id']} shares a legacy number with unknown {rid}")
        if bool(r["shares_legacy_number_with"]) != r["legacy_number_shared"]:
            errors.append(f"consistency: {r['run_id']} legacy_number_shared disagrees with shares_legacy_number_with")
    for d in bundle["scientist_decisions"]:
        problem = decider_name_problem((d.get("decided_by") or {}).get("name"))
        if problem:
            errors.append(f"decision: {d['decision_id']} {problem}")
        if d.get("decision") in ("approve_calibration", "set_absorber") and not (
            is_absorber_element(d.get("element")) and is_absorber_edge(d.get("edge"))
        ):
            errors.append(f"decision: {d['decision_id']} {d['decision']} needs an element and an edge (K, L1-L3, M1-M5)")
        if d.get("decision") == SCAN_DECISION:
            problem = scan_decision_problem(d.get("value"))
            if problem is not None or (d.get("target") or {}).get("kind") != "record_group":
                errors.append(f"decision: {d['decision_id']} {problem or 'set_scan_decision is for a record group'}")
        if d.get("decision") == EXPORT_ANYWAY_DECISION:
            problem = export_anyway_problem(d.get("value"))
            if problem is not None or (d.get("target") or {}).get("kind") != "record_group":
                errors.append(f"decision: {d['decision_id']} {problem or 'export_despite_completeness is for a record group'}")
        if d.get("decision") == ROLE_DECISION:
            problem = role_problem(d.get("value"))
            if problem is not None or (d.get("target") or {}).get("kind") != "record_group":
                errors.append(f"decision: {d['decision_id']} {problem or 'set_role is for a record group'}")
        if d.get("decision") == ENVIRONMENT_CONVENTION_DECISION:
            problem = environment_convention_problem(d.get("value"))
            if problem is not None or (d.get("target") or {}).get("kind") != "experiment":
                errors.append(f"decision: {d['decision_id']} {problem or 'set_environment_convention is for the experiment'}")
        # 1.21.0 (DEC-99): the end review binds items that exist, under a registered rule, with an evidence hash
        errors.extend(review_decision_errors(bundle, d))
        errors.extend(submit_decision_errors(d))  # 1.22.0 (DEC-100): the final check's yes
        errors.extend(doubt_confirmation_errors(d))  # 1.29.0 (DEC-109): the yes that an answer worth a check stands
        if d.get("decision") == DOSE_READING_DECISION:
            problem = dose_reading_problem(d.get("value"))
            if problem is not None or (d.get("target") or {}).get("kind") not in ("record_group", "experiment"):
                errors.append(f"decision: {d['decision_id']} {problem or 'set_dose_reading is for a record group or the experiment'}")
        if d.get("decision") == CLOCK_ZONE_DECISION:
            problem = clock_zone_problem(d.get("value"))
            if problem is not None:
                errors.append(f"decision: {d['decision_id']} {problem}")
        # 1.6.0 (DEC-91): each capture decision only on its own target kind, with its own field
        allowed = DECISIONS_BY_KIND.get(d["target"]["kind"])
        if d.get("decision") in (ATHENA_SELECT_DECISION, KEEP_APART_DECISION, NOT_COUNTER_DECISION) and (
                allowed is None or d["decision"] not in allowed):
            errors.append(f"decision: {d['decision_id']} {d['decision']} is not a decision for a {d['target']['kind']}")
        if d.get("decision") == NOT_COUNTER_DECISION:
            pos = d.get("not_counter_positions")
            if not isinstance(pos, list) or not pos or any(not isinstance(p, int) or isinstance(p, bool) or p < 1 for p in pos):
                errors.append(f"decision: {d['decision_id']} {NOT_COUNTER_DECISION} needs not_counter_positions (1-based positions)")
        elif "not_counter_positions" in d:
            errors.append(f"decision: {d['decision_id']} carries not_counter_positions, which only {NOT_COUNTER_DECISION} does")
        if d.get("decision") == ATHENA_SELECT_DECISION and d["target"]["kind"] == "processing_result":
            r = next((x for x in bundle.get("processing_results") or () if processing_id(x) == d["target"]["id"]), None)
            if (r is not None and latest_athena_selection(bundle, r) is d and athena_resolve(r, d) is None
                    and not athena_not_carried_over(r, d)):  # c10-r: re-processing said so, and asks again
                errors.append(f"decision: {d['decision_id']} selects {d.get('value')!r}, which is not one of the Athena versions "
                              f"{d['target']['id']} lists ({', '.join(athena_version_ids(r)) or 'none'}), by id or by its recorded provenance")
    for c in bundle["candidates"]:
        if is_local_clock_start(c):
            # THE WITNESSES ARE RE-READ FROM THEIR LITERALS (ssrl_xdc_scan_start_v1), never trusted
            errors.extend(f"provenance: {p}" for p in local_clock_witness_problems(c))
    for i in bundle["ai_interpretations"]:
        half = ABSORBER_READING_FIELDS.get(i.get("field_path"))
        if half is None:
            continue
        if i["target"]["kind"] != "record_group":
            errors.append(f"interpretation: {i['interpretation_id']} reads {i['field_path']} but targets a {i['target']['kind']}, not a record group")
        if not (is_absorber_element if half == "element" else is_absorber_edge)(i.get("proposed_value")):
            errors.append(f"interpretation: {i['interpretation_id']} {i['field_path']} {i.get('proposed_value')!r} is not an absorber {half}")
    # 1.19.0 (DEC-97): A STORED QUOTE CHECK IS TIED TO THIS BUNDLE'S OWN SOURCES. Its shape is the schema's; here, the
    # quote it keeps is the one checked, and every file it names by a source id is that source at its path with its
    # content_sha256 — so a stale or edited check is refused, never filled from (bundle.reading_quote_problem)
    qc_sources = {src["source_id"]: src for src in bundle["sources"]}
    for i in bundle["ai_interpretations"]:
        errors.extend(quote_check_errors(i, qc_sources))
    # 1.28.0 (DEC-107): a knowledge reading names its anchor, and a checked one still matches the folder or the source
    knowledge_paths = {k: v[1] for k, v in _target_place_index(bundle).items()}
    for i in bundle["ai_interpretations"]:
        errors.extend(knowledge_anchor_errors(i, bundle, qc_sources, knowledge_paths))
    groups_by_id = {g["group_id"]: g for g in [*(bundle.get("record_groups") or ()), *(bundle.get("superseded_record_groups") or ())]}
    key_of_run = {r["run_id"]: r["run_key"] for r in bundle["runs"]}
    for i in bundle["ai_interpretations"]:
        if i.get("run_ids") is None:
            continue
        if i["target"]["kind"] != "record_group" or i.get("field_path") not in ABSORBER_READING_FIELDS:
            errors.append(f"interpretation: {i['interpretation_id']} names run_ids, which only a record-group absorber reading carries")
            continue
        members = set((groups_by_id.get(i["target"]["id"]) or {}).get("member_run_keys") or ())
        outside = [x for x in i["run_ids"] if key_of_run.get(x) not in members]
        if outside:
            errors.append(f"interpretation: {i['interpretation_id']} names run(s) {outside[:3]} that are not in group {i['target']['id']}")
    ids_of = {"candidate": {c["candidate_id"] for c in bundle["candidates"]},
              "missing_value": {m["value_id"] for m in bundle["missing_values"]}}
    decision_ids = {d["decision_id"] for d in bundle["scientist_decisions"]}
    for r in bundle.get("eligibility_rederived") or ():
        if r["id"] not in ids_of[r["kind"]]:
            errors.append(f"reference: eligibility_rederived names unknown {r['kind']} {r['id']}")
        if r.get("decision_id") is not None and r["decision_id"] not in decision_ids:
            errors.append(f"reference: eligibility_rederived names unknown decision {r['decision_id']}")
    for u in bundle.get("format_upgrades") or ():
        if u["decisions_before"] > len(bundle["scientist_decisions"]):
            errors.append("consistency: a format_upgrades entry counts more decisions than the bundle holds")
    for g in bundle.get("record_groups") or ():
        if g.get("status") == "proposed" and g.get("condition_violations"):
            errors.append(f"consistency: proposed record group {g['group_id']} carries condition violations")
    run_keys = {r["run_key"] for r in bundle["runs"]}
    group_ids = _unique(bundle.get("record_groups") or [], "group_id", "group_id")
    targets = {
        "candidate": cand_ids,
        "conflict": conflict_ids,
        "missing_value": missing_ids,
        "source": source_ids,
        "run": run_ids,
        "record_group": group_ids | {g["group_id"] for g in bundle.get("superseded_record_groups") or ()},
        "processing_result": {processing_id(r) for r in bundle.get("processing_results") or ()},
        "experiment": {"experiment"},
        # 1.6.0: a merge candidate a regroup replaced is kept in superseded_merge_candidates while a
        # decision names it, exactly as a record group is
        "merge_candidate": {mc.get("merge_candidate_id") for mc in bundle.get("merge_candidates") or ()}
        | {mc.get("merge_candidate_id") for mc in bundle.get("superseded_merge_candidates") or ()},
    }
    for entry in [
        *bundle["scientist_decisions"],
        *bundle["ai_interpretations"],
        *bundle["questions"],
        *(bundle.get("exposures") or ()),
    ]:
        t = entry["target"]
        if t["id"] not in targets.get(t["kind"], set()):
            errors.append(f"reference: a {t['kind']} target {t['id']} does not exist")

    # PROCESSED OUTPUTS (1.2.0): references, and the one invariant that matters — a file
    # that is a processed output is never also a run's scan (so never a record group's).
    _unique(bundle.get("consents") or [], "consent_id", "consent_id")  # 1.17.0
    po_ids = _unique(bundle.get("processed_outputs") or [], "processed_output_id", "processed_output_id")
    run_scan_paths = {s.get("relative_path") for r in bundle["runs"] for s in r.get("scans") or ()}
    runs_by_id_v = {r["run_id"]: r for r in bundle["runs"]}
    source_of = {s.get("source_id"): s for s in bundle.get("sources") or ()}
    # 1.11.0: an engine run's legacy number is re-derived from its own stem (bl15's rule), never trusted: the
    # legacy-number link rule reads it, so a forged number would forge a link the re-run rule then agrees with
    from ..bl15.applicability import legacy_number_of

    for r in bundle["runs"]:
        if not str(r.get("source_type") or "").startswith("generic:") and isinstance(r.get("stem"), str):
            if r.get("legacy_number") != legacy_number_of(r["stem"]):
                errors.append(f"consistency: run {r['run_id']} legacy_number {r.get('legacy_number')} is not what its stem "
                              f"{r['stem']!r} states ({legacy_number_of(r['stem'])})")
    if _imported_by_at_least(bundle, "1.11.0"):
        for rid in quick_merge_runs(bundle):
            errors.append(f"consistency: run {rid} is a file the engine classifies {ENGINE_PROCESSED_SOURCE_TYPE} beside "
                          f"SPEC acquisition runs, which {ENGINE_ORIGIN_RULE_ID} keeps as a processed output, never a run")
    if _imported_by_at_least(bundle, "1.16.0"):
        for rid in processed_title_runs(bundle):
            errors.append(f"consistency: run {rid} is a file whose scan title names the scans it was computed from, "
                          f"which {AVERAGE_TITLE_ORIGIN_RULE_ID} keeps as a processed output, never a run")
    if _imported_by_at_least(bundle, "1.13.0"):
        for rid in average_title_runs(bundle):
            errors.append(f"consistency: run {rid} is a file whose scan title states an average beside SPEC acquisition "
                          f"runs, which {AVERAGE_TITLE_ORIGIN_RULE_ID} keeps as a processed output, never a run")
    for po in bundle.get("processed_outputs") or ():
        pid = po["processed_output_id"]
        for f in po["files"]:
            if f["source_id"] is not None and f["source_id"] not in source_ids:
                errors.append(f"reference: processed output {pid} names unknown source {f['source_id']}")
            if _safe_relative(f["relative_path"]) is None:
                errors.append(f"paths: processed output {pid} has an absolute or escaping path")
            if f["relative_path"] in run_scan_paths:
                errors.append(f"consistency: processed output {pid} file {f['relative_path']} is also a run's scan")
            if (f.get("processing_origin") or {}).get("rule_id") == ENGINE_ORIGIN_RULE_ID:
                errors.extend(_engine_origin_errors(bundle, po, f, source_of))
            elif (f.get("processing_origin") or {}).get("rule_id") == AVERAGE_TITLE_ORIGIN_RULE_ID:
                errors.extend(_average_title_origin_errors(bundle, po, f, source_of))
        if is_quick_merge(po) and not quick_merges_apply(bundle["runs"]):
            rule = ENGINE_ORIGIN_RULE_ID if is_engine_classified(po) else AVERAGE_TITLE_ORIGIN_RULE_ID
            errors.append(f"consistency: processed output {pid} is kept by {rule}, which applies only "
                          "beside a SPEC acquisition run, and this bundle holds none")
        for link in po["proposed_links"]:
            if link["run_id"] not in run_ids or link["run_key"] not in run_keys:
                errors.append(f"reference: processed output {pid} links to unknown run {link['run_id']}")
        if len(po["proposed_links"]) > 1:
            errors.append(f"consistency: processed output {pid} proposes more than one link")
        for link in po["proposed_links"]:
            run = runs_by_id_v.get(link["run_id"])
            if run is not None and (run["run_key"] != link["run_key"] or run.get("stem") != link["run_stem"]):
                errors.append(f"consistency: processed output {pid} link names run {link['run_id']} by another run's key or stem")
    # THE LINK RULE IS RE-RUN, NEVER TRUSTED: a stored link (or its absence) must be exactly
    # what `propose_processed_links` gives over the stored runs (the derived group_id aside).
    if bundle.get("processed_outputs"):
        again = json.loads(json.dumps(bundle["processed_outputs"]))
        # TITLE_LINK_RULE_ID is re-run only for a bundle a 1.16.0 build imported: an older one keeps the links it was
        # given (review of PR 346, C1)
        propose_processed_links(again, bundle["runs"],
                                bundle["extended_context"] if _imported_by_at_least(bundle, "1.16.0") else ())

        def _bare(links):
            return [{k: v for k, v in link.items() if k != "group_id"} for link in links]

        for po, e in zip(bundle["processed_outputs"], again):
            if _bare(po["proposed_links"]) != _bare(e["proposed_links"]) or po["link_note"] != e["link_note"]:
                by_title = any((x.get("link_note") or {}).get("match") == "title_scans"
                               or any(link.get("rule_id") == TITLE_LINK_RULE_ID for link in x.get("proposed_links") or ())
                               for x in (po, e))
                rule = (TITLE_LINK_RULE_ID if by_title else LEGACY_LINK_RULE_ID) if is_quick_merge(po) else LINK_RULE_ID
                errors.append(f"consistency: processed output {po['processed_output_id']} link is not what {rule} gives over the stored runs")
    # A RUN IS IN AT MOST ONE LIVE GROUP (proposed / confirmed / merged); rejected and split
    # groups are history and do not hold their runs.
    live_of: dict[str, list[str]] = {}
    for g in bundle.get("record_groups") or ():
        if g.get("status") in LIVE_GROUP_STATUSES:
            for key in g["member_run_keys"]:
                live_of.setdefault(key, []).append(g["group_id"])
    for key, gids in live_of.items():
        if len(gids) > 1:
            errors.append(f"consistency: run {key} is in more than one live record group ({', '.join(gids[:5])})")
    for e in bundle["extended_context"]:
        if e.get("processed_output_id") is not None:
            if e["processed_output_id"] not in po_ids:
                errors.append(f"reference: extended_context {e['entry_id']} names unknown processed output {e['processed_output_id']}")
            if e.get("run_id") is not None:
                errors.append(f"consistency: extended_context {e['entry_id']} is attributed to a processed output AND a run")

    frs = bundle.get("fill_rule_set")
    if isinstance(frs, int) and not isinstance(frs, bool) and frs > FILL_RULE_SET:
        # 1.18.0: a NEWER fill rule set than this build derives, refused as a newer format is: never rewritten
        errors.append(f"format: fill_rule_set {frs} is newer than this build's ({FILL_RULE_SET}): this build cannot "
                      "derive its fills; use a newer build")
        return errors[:max_errors]
    # THE STATE RULE — recomputed, never trusted. ONE derivation (`apply_derivations`)
    # is used both to write a bundle and to check one.
    for c in bundle["candidates"]:
        if c["extracted_state"] not in PARSER_STATES:
            errors.append(f"state: {c['candidate_id']} extracted_state {c['extracted_state']} is not a parser state")
    for m in bundle["missing_values"]:
        if m["value"] is not None:
            errors.append(f"state: {m['value_id']} carries a value; a missing value's value is always null")
    errors.extend(_provenance_errors(bundle))
    if errors:
        return errors[:max_errors]
    for g in bundle.get("record_groups") or ():
        for key in g["member_run_keys"]:
            if key not in run_keys:
                errors.append(f"reference: record group {g['group_id']} names unknown run_key {key}")
    # MERGE CANDIDATES (review N-2): name stored groups and runs; groups point only at them
    mc_ids = [mc.get("merge_candidate_id") for mc in bundle.get("merge_candidates") or ()]
    for mc in bundle.get("merge_candidates") or ():
        if not set(mc.get("group_ids") or ()) <= group_ids:
            errors.append(f"reference: merge candidate {mc.get('merge_candidate_id')} names a group not in record_groups")
        if not set(mc.get("run_keys") or ()) <= run_keys:
            errors.append(f"reference: merge candidate {mc.get('merge_candidate_id')} names a run not in runs")
    for g in bundle.get("record_groups") or ():
        stale = [x for x in g.get("merge_candidate_ids") or () if x not in mc_ids]
        if stale:
            errors.append(f"reference: record group {g['group_id']} lists merge candidate(s) {', '.join(stale[:3])} that do not exist")
    expected = apply_derivations(json.loads(json.dumps(bundle)))
    for c, e in zip(bundle["candidates"], expected["candidates"]):
        if c["value_state"] != e["value_state"]:
            errors.append(
                f"state: {c['candidate_id']} is {c['value_state']} but its evidence and "
                f"decisions support only {e['value_state']}"
            )
        if c["eligibility_for_official_record"]["eligible"] != e["eligibility_for_official_record"]["eligible"]:
            errors.append(f"eligibility: {c['candidate_id']} eligibility disagrees with its state")
        if json.dumps(c.get("fill"), sort_keys=True) != json.dumps(e.get("fill"), sort_keys=True):
            # 1.18.0: a fill is re-derived, never trusted (a hand-written fill no rule gives is refused)
            errors.append(f"state: {c['candidate_id']} fill {c.get('fill')!r} is not what the registered fill rules give "
                          f"({e.get('fill')!r})")
        if json.dumps(c.get("review"), sort_keys=True) != json.dumps(e.get("review"), sort_keys=True):
            # 1.21.0: a review block is re-derived from the review's binding, never trusted
            errors.append(f"state: {c['candidate_id']} review {c.get('review')!r} is not what the end review's binding "
                          f"gives ({e.get('review')!r})")
        if is_local_clock_start(c):
            # THE CONVERSION IS RE-RUN, NEVER TRUSTED: value, steps, reasons and block are what the
            # witness and the latest zone decision give.
            for part in ("value", "evidence", "state_basis", "local_clock"):
                if json.dumps(c.get(part), sort_keys=True) != json.dumps(e.get(part), sort_keys=True):
                    errors.append(f"consistency: {c['candidate_id']} {part} is not what {XDC_START_RULE_ID} and the clock's zone decision give")
    for m, e in zip(bundle["missing_values"], expected["missing_values"]):
        if m["value_state"] != e["value_state"]:
            errors.append(f"state: {m['value_id']} is {m['value_state']} but only {e['value_state']} is supported")
        if m["eligibility_for_official_record"]["eligible"] != e["eligibility_for_official_record"]["eligible"]:
            errors.append(f"eligibility: {m['value_id']} eligibility disagrees with its state")
        if json.dumps(m.get("fill"), sort_keys=True) != json.dumps(e.get("fill"), sort_keys=True):
            errors.append(f"state: {m['value_id']} fill {m.get('fill')!r} is not what the registered fill rules give "
                          f"({e.get('fill')!r})")
        if json.dumps(m.get("review"), sort_keys=True) != json.dumps(e.get("review"), sort_keys=True):
            errors.append(f"state: {m['value_id']} review {m.get('review')!r} is not what the end review's binding "
                          f"gives ({e.get('review')!r})")
    for c, e in zip(bundle["conflicts"], expected["conflicts"]):
        if c["value_state"] != e["value_state"]:
            errors.append(f"state: {c['conflict_id']} is {c['value_state']} but only {e['value_state']} is supported")
    older_merged = set(older_build_merged_groups(bundle, expected))
    # 1.23.0: only a 1.23.0+ label stores the taken block; on an older label the block is not derived, and one found
    # there is no older build's (none wrote it): the next write, which raises the label, re-derives it
    taken_checked = taken_stored_at(bundle.get("format_version")) and not (
        bundle.get("format_version") in _VERSION_ORDER
        and _VERSION_ORDER.index(bundle["format_version"]) < _VERSION_ORDER.index(TAKEN_REVISED_AT))
    for g, e in zip(bundle.get("record_groups") or (), expected.get("record_groups") or ()):
        if g["status"] != e["status"] and g["group_id"] not in older_merged:
            errors.append(f"state: record group {g['group_id']} is {g['status']} but only {e['status']} is supported")
        if taken_checked and json.dumps(g.get(TAKEN_KEY), sort_keys=True) != json.dumps(e.get(TAKEN_KEY), sort_keys=True):
            # 1.23.0 (DEC-101): a group taken by rule is re-derived, never trusted
            errors.append(f"state: record group {g['group_id']} {TAKEN_KEY} {g.get(TAKEN_KEY)!r} is not what "
                          f"{GROUP_CLEAN_RULE_ID} gives ({e.get(TAKEN_KEY)!r})")
    for po, e in zip(bundle.get("processed_outputs") or (), expected.get("processed_outputs") or ()):
        if [l["group_id"] for l in po["proposed_links"]] != [l["group_id"] for l in e["proposed_links"]]:
            errors.append(f"consistency: processed output {po['processed_output_id']} link group disagrees with record_groups")
    for r, e in zip(bundle.get("processing_results") or (), expected.get("processing_results") or ()):
        if r["state"] != e["state"]:
            errors.append(f"state: processing result for {r['group_id']} is {r['state']} but only {e['state']} is supported")
        if taken_checked and json.dumps(r.get(TAKEN_KEY), sort_keys=True) != json.dumps(e.get(TAKEN_KEY), sort_keys=True):
            errors.append(f"state: processing result {processing_id(r)} {TAKEN_KEY} {r.get(TAKEN_KEY)!r} is not what "
                          f"{CURVE_CLEAN_RULE_ID} gives ({e.get(TAKEN_KEY)!r})")
        for part in ("athena_result_of_record", "athena_result_of_record_basis", "review_flags", "questions"):
            if json.dumps(r.get(part), sort_keys=True) != json.dumps(e.get(part), sort_keys=True):
                errors.append(f"state: processing result {processing_id(r)} {part} is not what its select_athena_version decisions give")
    for mc, e in zip(bundle.get("merge_candidates") or (), expected.get("merge_candidates") or ()):
        if (mc.get("status"), mc.get("kept_apart_by_decision_id")) != (e.get("status"), e.get("kept_apart_by_decision_id")):
            errors.append(f"state: merge candidate {mc.get('merge_candidate_id')} is {mc.get('status')} but its decisions give {e.get('status')}")
    if bundle["readiness"]["eligible_value_count"] != expected["readiness"]["eligible_value_count"]:
        errors.append("consistency: readiness.eligible_value_count disagrees with the candidates")
    for key, want in expected["counts"].items():
        if bundle["counts"].get(key) != want:
            errors.append(f"consistency: counts.{key} is {bundle['counts'].get(key)} but the bundle holds {want}")
    if bundle["readiness"]["blocking"] != expected["readiness"]["blocking"]:
        errors.append("consistency: readiness.blocking disagrees with the bundle's own sections")
    return errors[:max_errors]


MAX_DECIDER_NAME_CHARS = 200


def decider_name_problem(name: object) -> str | None:
    """Why ``name`` cannot stand as the person who decided, or ``None``. The ONE rule both
    ``decide --by`` and the validator apply: a non-empty string after strip, at most
    :data:`MAX_DECIDER_NAME_CHARS`, with no control characters."""
    if not isinstance(name, str) or not name.strip():
        return "has no decider name (decided_by.name is empty)"
    if len(name.strip()) > MAX_DECIDER_NAME_CHARS:
        return f"has a decider name longer than {MAX_DECIDER_NAME_CHARS} characters"
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in name):
        return "has a control character in its decider name"
    return None


def review_status_from_basis(candidate: Mapping) -> tuple[str, bool]:
    """``(review_status, proposable)`` re-derived from a candidate's OWN facts, exactly as
    ``SemanticCandidate`` derives them — so a tampered ``extracted_state`` (or
    ``review_status``) cannot stand on its own word (review L2)."""
    sb = candidate["state_basis"]
    proposable = (
        candidate["kind"] == "field"
        and sb["unresolved_reason"] is None
        and sb["not_proposable_reason"] is None
        and candidate["target_field_path"] is not None
    )
    if sb["resolved_by_rule"] is not None:
        return "resolved", proposable
    if sb["unresolved_reason"] is not None:
        return "sources_conflict", proposable
    if proposable:
        return "ready", proposable
    if candidate["kind"] == "field" and candidate["target_field_path"] is None:
        return "unmapped", proposable
    return "needs_review", proposable


def _extracted_from_status(status: str, proposable: bool) -> str:
    if status == "resolved":
        return STATE_CANDIDATE_EXTRACTED if proposable else STATE_NEEDS_REVIEW
    return REVIEW_STATUS_TO_STATE.get(status, STATE_NEEDS_REVIEW)


def _provenance_errors(bundle: Mapping) -> list[str]:
    """What a hand edit could otherwise get past the state rule (review L2)."""
    errors: list[str] = []
    writable = _writable_paths()
    decision_of = _decisions_by_target(bundle.get("scientist_decisions") or ())
    conflict_for: dict[str, list[str]] = {}
    macro_for: dict[str, list[str]] = {}
    for conflict in bundle["conflicts"]:
        if conflict.get("candidate_id"):
            conflict_for.setdefault(conflict["candidate_id"], []).append(conflict["conflict_id"])
            if conflict.get("kind") == MACRO_SETPOINT_CONFLICT_KIND:
                macro_for.setdefault(conflict["candidate_id"], []).append(conflict["conflict_id"])
    by_id = {c["candidate_id"]: c for c in bundle["candidates"]}
    for cid in conflict_for:
        c = by_id.get(cid)
        if c is None:
            errors.append(f"reference: a conflict names unknown candidate {cid}")
        elif c["state_basis"]["unresolved_reason"] is None and c["state_basis"]["resolved_by_rule"] is None:
            # r5f M7: a macro-versus-file-name set-point conflict hangs on the run's set-point candidate, whose own
            # sources agree: the disagreement is between the file name and a macro, which the candidate's evidence does
            # not hold. It is the only conflict allowed to, and only on that field.
            others = [x for x in conflict_for[cid] if x not in macro_for.get(cid, ())]
            if others or c.get("target_field_path") != SETPOINT_FIELD:
                errors.append(f"consistency: {cid} has a conflict entry but records no disagreement")
    for c in bundle["candidates"]:
        cid = c["candidate_id"]
        status, proposable = review_status_from_basis(c)
        sb = c["state_basis"]
        if sb["review_status"] != status or sb["proposable"] != proposable:
            errors.append(f"state: {cid} state_basis says {sb['review_status']}/{sb['proposable']} but its own facts give {status}/{proposable}")
        if c["extracted_state"] != _extracted_from_status(status, proposable):
            errors.append(f"state: {cid} extracted_state {c['extracted_state']} is not what its state_basis supports")
        if proposable and c["target_field_path"] not in writable:
            errors.append(f"state: {cid} is proposable at a path this build cannot write")
        disagreeing = any(e["reading_index"] is not None or e["relation"] == "contradicts" for e in c["evidence"]) or bool(c.get("readings"))
        if disagreeing and sb["unresolved_reason"] is None and sb["resolved_by_rule"] is None:
            errors.append(f"state: {cid} carries disagreeing witnesses but records no disagreement")
        if sb["unresolved_reason"] is not None and c["value"] is not None:
            errors.append(f"state: {cid} records a disagreement yet carries a chosen value")
        if (sb["unresolved_reason"] is not None or (sb["resolved_by_rule"] and c.get("readings"))) and cid not in conflict_for:
            errors.append(f"consistency: {cid} is a disagreement with no conflicts[] entry")
        decided = candidate_decision(bundle, c, decision_of, conflict_for)  # r6h H4: the index built above
        if c["value"] is not None and (decided is None or decided.get("decision") in NEUTRAL_DECISIONS):
            if json.dumps(c["value"], sort_keys=True) not in witnessed_values(c):
                errors.append(f"provenance: {cid} carries a value no witness states and no recorded normalisation produced")
    return errors


def check_bundle(location: Path) -> list[str]:
    """Load and validate. Errors as strings; empty means the bundle meets v1."""
    try:
        bundle = load_bundle(location)
    except BundleInvalid as exc:
        return exc.errors
    return validate_bundle(bundle)
