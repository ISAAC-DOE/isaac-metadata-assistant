# Earlier answers (on by default, this computer only)

Read this when a question shows `earlier_answers`, or when `answer-memory status` says `notice_given: false`.

ISAAC remembers what a scientist confirmed on earlier beamtimes and uses it on later ones. It is on by default, on
this computer only; they can turn it off. A matching earlier answer FILLS the value, yellow
(`isaac.fill.earlier_answer.v1`): never green, never over this beamtime's own files, an answer or a conflict, and the
review says where it came from ("from beamtime <folder>, <date>"). Where earlier answers disagree, or this beamtime's
files say otherwise, nothing is filled: the question stays, with the earlier answers beside it.

**Telling them.** Do not ask. When `<isaac> answer-memory status` shows `enabled: true` and `notice_given: false`, tell
them once, in one sentence: "I'll remember the answers you confirm, on this computer only, so later beamtimes start
with them filled in for you to check; say if you'd rather I didn't." Then run
`<isaac> answer-memory told --by "<name>"`, so it is not said again.

- If they'd rather not: `<isaac> answer-memory off`. It stays off.
- `enabled: false` (they turned it off): say nothing about it and never turn it on yourself. Only they say
  `<isaac> answer-memory on --by "<name>"`.
- What carries over: every beamtime answered from now on, automatically (each answer recorded with `--by`, and every
  applied workbook, template or question-site import, is remembered at that moment). A beamtime answered before this
  carries over the next time anything is recorded in it, or right away with
  `<isaac> answer-memory learn <bundle> --by "<name>"`. Never "I don't know", a reject, my readings, a dry run, a
  preview, or anything recorded while it was off.
- If they mention earlier beamtimes already answered with ISAAC on this computer and point you to their bundle folders,
  offer to run `<isaac> answer-memory learn <bundle> --by "<name>"` on each (with their name). Do not go looking for
  folders yourself.
- `learn` also keeps, on their yes, what they recorded while it was off or what they forgot.
- They can see it (`<isaac> answer-memory list`), stop it (`<isaac> answer-memory off`) or forget answers
  (`<isaac> answer-memory forget --entry <id>`, `--beamtime <folder name>`, `--all`). A forgotten answer does not
  come back on its own.

**A filled earlier answer** is in the review with the others (yellow, "from beamtime <folder>, <date>"): read it out
there; their yes in the review confirms it, a `decide` replaces it. Do not ask it again before the review.

**Using a hint** (a question still asked). A matching question gains `earlier_answers` and one `earlier_answers_statement`.

- Say it as last time's answer, never as this beamtime's: "On SYN_2100-01 you said the ZZ1 sample is a pellet: same here?"
- Record it only on their yes, as their own answer: the question's `answer_command` with
  `--decision correct --value <that exact value> --from-earlier-answer <entry_id>`
  (the clock zone: `--decision set_clock_time_zone --value <it> --from-earlier-answer <entry_id>`).
- `disagrees: true`: read every value back with who and when, and ask which applies. Never pick one.
- Hints and fills appear only for the same scope: a sample fact for the same sample name and the same group (confirmed,
  or the same PI in both folders' names); a beamline fact for the same facility and beamline; the group and the
  organization for the same PI in the folder's name (or the same confirmed organization or group). Processing-method
  answers are never remembered: they belong to the versioned protocol.
