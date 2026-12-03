# Condition labels (Step 7, the "values still proposed" message)

Read this before you send the "values still proposed" message.

Grouping keeps records apart by electrode, filter and cycling history. Without these labels such records can export
with the same body. ISAAC proposes each label from the readings the grouping used. Each is a `condition_label`
question at experiment scope.

**Labels the files settle are filled, not asked** (yellow, rule `isaac.fill.condition_label_proposed.v1`): a sample
id per electrode (once the file naming is settled), a filter every reading states, and a history whose token settles
its own words (`beforeCycling`, `after1500mVCycling`). They go into the records as inferred, show in the end review
under "Worked out by a rule", and the review's yes confirms them. Do not put them in the "values still proposed"
message. The question keeps its id: an answer to it (confirm, correct, reject, defer) replaces the fill.

**A bare number by its evidence** (yellow, rule `isaac.fill.condition_label_by_evidence.v1`): `after1500Cycling` fills
"after cycling up to 1500 mV" when every other place this beamtime writes 1500 beside cycling (another run's name
`after1500mVCycling`, a logbook note "After 1500mV CV") writes it with mV, and none as cycles; "after 1500 cycles" in
the reverse case. The review says which lines it rests on.

**A history its own logbook step row words** (yellow, rule `isaac.fill.condition_label_by_step_row.v1`):
`after1stCycling_..._step05` fills "after cycling up to 1200 mV" when the one Step 5 row of that sample's logbook
section says "(after 1200mV cycling)", names no other run, and states one cycling with its unit. The review quotes the
row. Two rows of that step, a row naming another run, no unit, or two stages of one sample reading the same cycling:
the token's own words, as before.

**A filter the I0 count rate settles** (yellow, rule `isaac.fill.filter_by_i0_rate.v1`): when a run's file name and
its scan headers disagree about the filter (or its scans moved the filter part-way), the record takes the filter the
scans of its curve record, if their I0 count rate matches this beamtime's runs whose name and headers both state that
filter (within 15%, same I0 gain and edge, 2 runs or more each within 15% of their median), the rates fall as the filter
number rises, and every other reading's runs read at least 2 times away. Scans outside the curve that state another
filter are named, not weighed. It fills, is not asked, and the end review shows the rates. Do not ask about those runs'
filter. Without a processed curve, too few or scattered runs, two gains, a rate between settings, rates that do not fall
with the filter, or once the scientist answered or deferred that disagreement, it is asked as before.

**Still asked:** a history with a bare number no other line settles, or whose lines disagree (mV in one, cycles in
another, or another bare "1500 CV"), a group whose
readings disagree or a disagreement is open, a filter the acquisition file recorded over the file name's (unless the I0 count rate settles it), every
`not_proposed` group, the tag and the follows links. Most take one call:
`<isaac> bundle decide <bundle> --question <Q> --decision confirm --by "<name>"`.

| Label | Proposed as | Their own wording |
|---|---|---|
| **Sample id** (`sample.sample_id`) | one id per electrode: `<folder>:<sample>-<electrode>` | `--decision correct --value "{sample}-e{electrode}"` (also `{beamtime}`) |
| **Filter** | `filter<n>`, the count a file name or the scan header states; `filter0` is no filter | `--value "{filter} filters"` |
| **History** | one question per file-name token (`beforeCycling`, `after1500Cycling`), split into words | `--decision correct --value "<their sentence>"` |
| **Tag** | one tag for the beamtime, from the folder name | `--decision correct --value <tag>` |
| **Follows** | for one sample under equal conditions, each later stage follows the one before | confirm or reject only |

Rules:

- **Sample id.** One id names one physical object, on every record of it. Two electrodes never get one id (refused).
  One electrode's own id: add `--only group:<id>`.
- **Filter.** Never invent a material such as "Al". If they type a value the files contradict, it is recorded and the
  reply names the contradiction: say it.
- **History.** A unit is named when the file-name token itself writes it (`after1500mVCycling` → "after cycling
  up to 1500 mV"), or when the beamtime's other lines all write that number one way (filled yellow, above). A bare
  number still asked keeps the token's words ("after 1500 cycling"): never say yourself whether it is mV or cycles.
  Show the lines the question's reason names and ask which. Record their sentence.
- **Follows.** Read every pair back. A chain ISAAC could not order is listed with its reason (`not_proposed`); two
  stages that share a run number are held, because the files do not say which came first. The link is written only
  when both records carry the same CONFIRMED sample id: a sample id filled from the file names counts once the end
  review (or an answer) confirms it.
- **Electrode position** (asked only when the files do not settle which file-name number is the electrode): ask
  "which file-name number is the electrode or physical sample?". Record `--decision correct --value <position>`, or
  `reject` if no number is. ISAAC never assumes it.

Groups ISAAC proposed nothing for:

- They are in `not_proposed`, with the reason and the readings. Reasons: the files' readings disagree; one number sits
  beside two sample names; a position was said not to be a counter.
- Answer one with `--only group:<id> --decision correct --value <value>`, or leave it. Several groups, one value:
  give `--only` once per group.
- A group takes a sample id that other runs hold only when the scientist says it is the same physical sample: add
  `--same-sample`, after saying that back. If the reply holds it because the two file names share no sample word, read
  the reason back and add `--names-differ-ok` only on their confirmation. Two different parsed sample names are never joined.
- After a bulk confirm the reply says "N group(s) still have no <label>: <files>", and a follow-up question keeps asking them.

How answers behave here:

- Without `--only`, an answer never changes an earlier one: it writes only runs with no answer, and names the groups
  it left (`kept`). To change a group, answer it with `--only group:<id>`.
- `reject` records that the label is not written.
- `<isaac> bundle show <bundle> question <Q>` lists every group of a label question.
- A disagreement question on one of these readings (filter, cycling token, electrode number) says which label
  question writes the field. Settle the disagreement there; the label question then proposes the value.
- Adding a label changes a record's body, so a record exported before gets a new id on the next export.
- `validate` warns when a ready record lacks a label ISAAC could not propose, and when two ready records carry one
  sample id and every condition the same.
- A filled label counts as in the record for the completeness gate, like any other fill. A record whose label is
  still asked (a bare-number history no other line settles, a disagreement) stays held until it is answered or declined.
- Answer memory never carries a label to another beamtime.
