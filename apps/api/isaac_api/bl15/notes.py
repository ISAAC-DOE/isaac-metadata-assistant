"""``readme.txt`` and the beamtime notes — the two human-written text sources.

Two readers, deliberately in one module: both read prose a person typed, both
depend on heading vocabulary measured from ONE document, and both produce
statements whose *scope is wider than a measurement*. Keeping them together makes
that shared property visible; splitting them would suggest the ``readme`` is a
format when it is one file.

**``.txt`` ONLY. A DOCX/PDF/TXT TRIO IS ONE SOURCE FAMILY, NOT THREE WITNESSES.**
The archive holds ``YYMMDD BL 15 IrOx NP HERFD acid base`` as ``.docx``, ``.pdf``
and ``.txt`` — the same document, saved three ways (characterization §3.6).
**This slice implements no DOCX and no PDF extraction**, and that is a scope
decision rather than an oversight: the ``.txt`` is a flattening of the ``.docx``
tables and carries the same content in a form that needs no dependency. When
DOCX/PDF extraction is built, the three must be recognised as **one** witness —
counting them as three would triple the apparent corroboration for every claim
in the document.

**THE RECOGNISER TABLES ARE MEASURED FROM ONE DOCUMENT AND ARE NAMED AS SUCH.**
:data:`PREPARATION_HEADINGS`, :data:`PURPOSE_HEADINGS`, :data:`TABLE_COLUMNS` and
:data:`QUALITY_MARKERS` are this scientist's headings, not a schema and not a
beamline convention. A second beamtime's notes will need their own tables. Unlike
:mod:`bl15.filenames`, this module consults no
:class:`~isaac_api.bl15.profiles.NamingProfile` — a profile describes a FILENAME
convention, and extending it to prose headings would conflate two different
things. Named residue, stated rather than implied.

**THE BROAD CLAIM IS READ AND NOT APPLIED — this is the one rule that matters
most here.** The real document opens a sentence with *"In ALL experiments we
used ..."*, names one medium, and places it DIRECTLY ABOVE a sample section
naming the opposite one — in a document whose own preparation section states a
third thing again (the sentence and both media are quoted in
``docs/evidence/bl15-2-corpus-characterization-2026-09-16.md`` §3.7; they are
not restated here). It is read as an
:data:`~isaac_api.bl15.evidence.CONCEPT_ELECTROLYTE_OR_MEDIUM` statement at
:data:`~isaac_api.bl15.evidence.SCOPE_BEAMTIME`, and **this reader applies it to
nothing**: no sample, no measurement, no default. A broad human statement is
candidate shared context; sample-specific contrary evidence is a conflict; and
resolving a conflict is a scientist's act, not a reader's.

**A FILE-NUMBER ROW STATES A NUMBER, NOT A STEM.** The tables map
``Step``/``File Number``/``E-chem Procedure``/``Notes``, and the File Number cell
holds a bare integer — ``11``, ``12``, ``23``. That is the same legacy number a
filename's leading token carries, but the notes never write a stem, so
:attr:`SourceEvidence.measurement_stem` is deliberately left ``None`` on every
:data:`~isaac_api.bl15.evidence.CONCEPT_NOTE_FILE_NUMBER_ROW`. Joining a number to
a stem is :mod:`bl15.relate`'s job — and the archive contains a duplicate legacy
number (``32`` appears on two distinct acquisitions), so the join is not even a
function.

**ENCODING.** The real notes file begins with a UTF-8 BOM and uses CRLF line
endings throughout (measured: 1,936 of them). The BOM is stripped, and
``splitlines`` handles CRLF; neither is treated as content. ``readme.txt`` has
neither, which is why both are exercised in the fixtures.

**UNPARSED PROSE IS REPORTED IN BLOCKS, WITH ITS FIRST LINE.** The notes file is
~2,000 lines of mostly narrative. One ``skipped`` entry per contiguous
unrecognised block, carrying the line range, the line count and the block's first
line verbatim — not one entry per line, which would bury the parsed rows under
two thousand identical ones, and not a bare count, which would leave a scientist
unable to see WHAT was passed over.
"""

from __future__ import annotations

import dataclasses
import re
from collections.abc import Sequence

from . import conditions as cond
from ._emit import EvidenceBuilder, oversize_reason, refusal
from .evidence import (
    CONCEPT_BEAMSIZE,
    CONCEPT_BEAMTIME_DATES,
    CONCEPT_BEAMTIME_PURPOSE,
    CONCEPT_CELL_TYPE_STATEMENT,
    CONCEPT_CONTRIBUTOR_STATEMENT,
    CONCEPT_ECHEM_PROCEDURE,
    CONCEPT_ENVIRONMENT_STATEMENT,
    CONCEPT_ELECTROLYTE_OR_MEDIUM,
    CONCEPT_ELEMENT,
    CONCEPT_FILTER,
    CONCEPT_FLOW_RATE,
    CONCEPT_GAS_CONDITION,
    CONCEPT_MONOCHROMATOR_CALIBRATION,
    CONCEPT_NOTE_FILE_NUMBER_ROW,
    CONCEPT_PH,
    CONCEPT_POTENTIAL_REFERENCE,
    CONCEPT_QUALITY_NOTE,
    CONCEPT_REACTION_STATEMENT,
    CONCEPT_SAMPLE_NAME,
    CONCEPT_SAMPLE_PREPARATION,
    CONCEPT_SPECTROMETER_CONFIG,
    CONCEPT_STEP_NUMBER,
    CONCEPT_TEMPERATURE_STATEMENT,
    DETERMINISM_NORMALIZED,
    MAX_SOURCE_BYTES,
    SCOPE_BEAMTIME,
    SCOPE_MEASUREMENT,
    SCOPE_SAMPLE_GROUP,
    SOURCE_TYPE_BEAMTIME_NOTES,
    SOURCE_TYPE_SHARED_README,
    ReaderResult,
)
from .inventory import SourceRecord
from .spec import BOM

README_PARSER_ID = "bl15_shared_readme_v1"
NOTES_PARSER_ID = "bl15_beamtime_notes_v1"

#: A contiguous run of lines no recogniser claimed.
SKIP_UNRECOGNIZED_PROSE = "unrecognized_prose_block"
#: A table row whose cells did not read as ``Step`` + ``File Number``.
SKIP_UNREADABLE_TABLE_ROW = "table_row_not_readable"


# --- measured heading vocabulary --------------------------------------------
#
# Every literal below appears in the ONE supplied beamtime notes document. None
# is a standard, and none may be treated as one.

#: Section headings under which the document describes how a sample was made.
PREPARATION_HEADINGS: tuple[str, ...] = (
    "what to have ready",
    "to make the ink:",
    "to make the ink",
    "procedure for preparing electrode",
    "preparing working electrode",
    "assembling cell and running electrochemical cleaning",
    "at the beamline",
)
#: slice 5f (a third fresh session on a real beamtime): a heading is read as the SAMPLE's preparation (its provenance)
#: only when it carries a provenance word. "Assembling cell and running electrochemical cleaning", "At the beamline" and
#: "What to have ready" describe the cell or the beamtime, not how a sample was made; read as provenance they put one
#: disagreement on every group.
PROVENANCE_WORDS: tuple[str, ...] = ("prepar", "ink", "synthes", "purchas", "commercial", "supplier", "made by",
                                     "from ")
#: The words matched as WORDS (or word starts: ``preparing``, ``synthesised``), never inside another word (``ink`` is
#: not ``linking``); ``from`` only at the heading's start or after a verb of provenance (``prepared from``).
_PROVENANCE = re.compile(r"\b(?:prepar\w*|inks?|synthes\w*|purchas\w*|commercial\w*|suppliers?|made by)\b"
                         r"|^from\b|\b(?:prepared|purchased|obtained|bought|received|made)\s+from\b")


def provenance_heading(folded: str) -> bool:
    """Whether a (casefolded) heading names how a sample was made (:data:`PROVENANCE_WORDS`, as words)."""
    return _PROVENANCE.search(folded) is not None
#: Headings after which the next non-blank line states why the beamtime ran.
PURPOSE_HEADINGS: tuple[str, ...] = ("main scopes", "main scope")
#: The four column headers of a file-number table, in the order the DOCX
#: flattening emits them.
TABLE_COLUMNS: tuple[str, ...] = (
    "step",
    "file number",
    "e-chem procedure",
    "notes",
)
#: Parenthetical qualifiers in a sample heading that state a quality judgement.
QUALITY_MARKERS: tuple[str, ...] = ("bad", "good", "noisy", "failed", "discard")
#: ``readme.txt``'s own section labels.
README_SECTIONS: tuple[tuple[str, str], ...] = (
    ("beamsize", CONCEPT_BEAMSIZE),
    ("spectrometer", CONCEPT_SPECTROMETER_CONFIG),
    ("monochromator", CONCEPT_MONOCHROMATOR_CALIBRATION),
    # ADDED 2026-09-22. NEITHER LABEL OCCURS IN THE SUPPLIED ARCHIVE'S README (measured:
    # zero lines), so both are forward-looking and exercised only by synthetic fixtures.
    # A labelled temperature is kept VERBATIM and never converted; a labelled operator
    # is provenance and never an actor or a parsing choice.
    ("temperature", CONCEPT_TEMPERATURE_STATEMENT),
    ("operator", CONCEPT_CONTRIBUTOR_STATEMENT),
    ("contributor", CONCEPT_CONTRIBUTOR_STATEMENT),
)


RULE_README_SECTION = (
    "bl15.notes.readme_section.v1: `readme.txt` is written as `<Label>:` "
    "followed by indented continuation lines, so a section's statement is its "
    "label line PLUS every indented line under it, joined with newlines and "
    "reported verbatim. The label decides the concept (Beamsize -> beamsize, "
    "Spectrometer -> spectrometer_configuration, Monochromator -> "
    "monochromator_calibration). Nothing inside the section is parsed into "
    "numbers: a beamsize line mixes a slit size, a motor "
    "identifier and two bend settings, and splitting it would invent structure "
    "the file does not have."
)
RULE_README_ELEMENT = (
    "bl15.notes.readme_element.v1: a `readme.txt` line holding ONE token of one "
    "or two letters, outside any labelled section, states the element under "
    "study. Measured: the supplied `readme.txt` carries exactly one such line. "
    "Read AS ITSELF — no atomic number, no edge, no absorption line is "
    "derived from it, and the edge in particular is a separate concept the "
    "readme does not state."
)
RULE_BEAMTIME_DATES = (
    "bl15.notes.beamtime_dates.v1: a line beginning `Beam` and containing a "
    "four-digit year states the beamtime's dates. Reported verbatim — the range "
    "is NOT parsed into two ISO instants, because the line names a month, a day "
    "range and a year and NO timezone, and the shift line beside it names two "
    "clock times and no date — so any instant would be invented."
)
RULE_BEAMTIME_PURPOSE = (
    "bl15.notes.beamtime_purpose.v1: the first non-blank line after a `Main "
    "Scopes` heading states the beamtime's purpose. Reported verbatim as a "
    "beamtime-scope statement; it is never read as a sample property."
)
RULE_BROAD_CLAIM = (
    "bl15.notes.broad_shared_claim.v1: a sentence opening `In ALL experiments` "
    "states something the author believes of the whole beamtime, so it is read "
    "at beamtime scope and APPLIED TO NOTHING. In the supplied document this "
    "exact sentence names one medium and sits directly above a sample section "
    "naming the opposite one, in a document whose preparation section states a "
    "third. It is candidate shared context; the contradiction is a conflict "
    "for a scientist, and no reader may resolve it by preferring either."
)
RULE_SAMPLE_HEADING = (
    "bl15.notes.sample_heading.v1: `Sample <n> <name> in <medium>` opens a "
    "sample section, stating a sample name and a medium at sample-group scope. "
    "A trailing parenthetical matching a measured quality marker (`(bad)`) is "
    "read as a separate quality note. The name and the medium are read as "
    "themselves; `in base` is not expanded to a concentration even though the "
    "same document states one elsewhere."
)
RULE_TABLE_ROW = (
    "bl15.notes.file_number_row.v1: inside a `Step / File Number / E-chem "
    "Procedure / Notes` table, a cell holding a bare integer followed by "
    "another cell holding a bare integer is a (step, file number) pair. The "
    "file number is reported as `note_file_number_row` with "
    "`measurement_stem` left NULL: the notes state a legacy NUMBER and never a "
    "stem, and the archive contains a duplicate legacy number (`32` on two "
    "distinct acquisitions), so joining number to stem is neither this "
    "reader's job nor a function."
)
RULE_ECHEM_PROCEDURE = (
    "bl15.notes.echem_procedure.v1: a table cell containing the document's own "
    "phrase `Sets the working potential to` states the electrochemical step "
    "performed. Reported verbatim at sample-group scope with the table row in "
    "its locator, so the row binding survives without this reader claiming a "
    "measurement it cannot name. The potential inside the sentence is NOT "
    "extracted as a potential magnitude: the sentence also states its reference "
    "basis (`vs reference`), and splitting the two would separate a magnitude "
    "from the only basis statement the corpus has for it."
)
RULE_REFERENCE_BASIS = (
    "bl15.notes.potential_reference_basis.v1: `RHE`, `Ag/AgCl`, `SCE` or the "
    "phrase `vs reference` states what a potential is measured against. THIS IS "
    "THE ONLY PLACE IN THE CORPUS THAT STATES A BASIS — `bl15.filenames` "
    "deliberately never emits this concept, because `850mV` in a filename says "
    "nothing about it. Read verbatim; `vs reference` is NOT resolved to a "
    "specific electrode, because the document does not say which one."
)
RULE_PH_VALUE = (
    "bl15.notes.ph_value.v1: `pH = <number>` or `pH <number>` states a pH at "
    "sample-group scope."
)
RULE_GAS_CONDITION = (
    "bl15.notes.gas_condition.v1: `<gas> sat` / `<gas> saturated` states the "
    "atmosphere the cell was held under (measured: `Ar sat`)."
)
RULE_FLOW_RATE = (
    "bl15.notes.flow_rate.v1: `<number> <ml|mL|uL> / min` states a flow rate; "
    "the unit is taken from the line itself and normalised only in case "
    "(`ml/min` -> `mL/min`)."
)
RULE_FILTER_SETTING = (
    "bl15.notes.filter_setting.v1: `Filter = <n>` states the filter number at "
    "sample-group scope. It is the same concept a filename's `filter<n>` token "
    "states, at a wider scope — which is exactly the kind of pair a later "
    "conflict check needs both halves of."
)
RULE_PREPARATION_SECTION = (
    "bl15.notes.preparation_section.v1: a line matching a measured preparation "
    "heading declares that the document describes sample preparation from that "
    "point. The HEADING is reported, with the line range of the block beneath "
    "it in the locator; the prose itself is NOT parsed into quantities. "
    "A line of the form `Weigh <mass> of <material>` is a recipe step, not a "
    "metadata field, and "
    "turning it into one would invent a schema the document does not have."
)

RULE_TEMPERATURE_STATEMENT = (
    "bl15.notes.temperature_statement.v1: a line that says `room temperature`, carries "
    "the standalone token `RT`, or is labelled `Temperature:` states something about "
    "temperature. It is reported VERBATIM and NEVER converted to a number: which number "
    "'room temperature' means is a convention (NTP-style 293.15 K or SATP-style 298.15 "
    "K), and the domain owner declined on 2026-09-22 to have one chosen automatically. "
    "Measured: zero such lines in the supplied archive's notes or readme."
)
RULE_CONTRIBUTOR_STATEMENT = (
    "bl15.notes.contributor_statement.v1: a line labelled `Operator:`, `Measured by:`, "
    "`Run by:`, `Performed by:`, `Prepared by:` or `Contributor(s):` names a person the "
    "document says did the work. The name is read verbatim. Inside a `Sample N` "
    "section it is scoped to that section, and the section's own file-number rows are "
    "carried with it, so a reader can see WHICH acquisitions the document attributes to "
    "whom without this reader inferring a range. PROVENANCE ONLY: it selects no naming "
    "convention and is never an ISAAC identity. Measured: zero such lines in the "
    "supplied archive."
)
#: THE LOGBOOK LEXICONS (2026-10-12), one sentence per field, each naming its id. See
#: :mod:`bl15.conditions` for the terms and the three ways a term proposes nothing.
_LOGBOOK_RULE_TAIL = (
    "a line of the logbook that is not a table cell (a Notes cell is never read for "
    "this — it is a Data Quality Note) is matched, on word boundaries, against the "
    "vendored schema's own options for the field, read at runtime. A term that names "
    "exactly one option reads as that option; a term with no option, more than one, or "
    "in a sentence that negates it is kept verbatim and reads as none. Inside a "
    "`Sample N` section the statement carries that section's file numbers; before any "
    "section it is about the whole beamtime. The domain owner's answer, 2026-10-12: read "
    "it when the logbook states it, otherwise leave it blank for a person."
)
RULE_ENVIRONMENT_STATEMENT = (
    f"{cond.rule_for(CONCEPT_ENVIRONMENT_STATEMENT)}: the measurement environment — "
    + _LOGBOOK_RULE_TAIL
)
RULE_REACTION_STATEMENT = (
    f"{cond.rule_for(CONCEPT_REACTION_STATEMENT)}: the reaction under study — "
    + _LOGBOOK_RULE_TAIL
)
RULE_CELL_TYPE_STATEMENT = (
    f"{cond.rule_for(CONCEPT_CELL_TYPE_STATEMENT)}: the electrochemical cell — "
    + _LOGBOOK_RULE_TAIL
)
_LOGBOOK_RULES = {
    CONCEPT_ENVIRONMENT_STATEMENT: RULE_ENVIRONMENT_STATEMENT,
    CONCEPT_REACTION_STATEMENT: RULE_REACTION_STATEMENT,
    CONCEPT_CELL_TYPE_STATEMENT: RULE_CELL_TYPE_STATEMENT,
}

RULE_DATA_QUALITY_NOTE = (
    "bl15.notes.notes_column_data_quality_note.v1: in a `Step / File Number / E-chem "
    "Procedure / Notes` table, the FOURTH cell of a row — the `Notes` cell — together "
    "with any untabbed continuation lines directly beneath it, is the scientist's own "
    "remark about that file. It is reported VERBATIM as a Data Quality Note, bound to "
    "the row's file number in its locator. No phrase in it is classified and no "
    "qc.status is derived from it — the domain owner's answer on 2026-09-22. Cell "
    "position, not content, decides that a line is the Notes cell, so a Notes cell that "
    "happens to hold a bare integer is not misread as the next row's step."
)

#: C6 (22 Nov 2026): a remark about the WHOLE sample, kept as a Data Quality Note of its section.
RULE_SECTION_QUALITY_REMARK = (
    "bl15.notes.section_quality_remark.v1: a short line directly under a `Sample N` heading (before the first blank "
    "line) that says the sample failed — `did not work`, `failed`, `bad`, `broken`, `discard`, `no signal`, "
    "`unusable` — is a remark about that whole sample when it names the sample (`sample`, `electrode`, `catalyst`, "
    "the heading's own name) or names nothing else it could be about (the beam or ring current, a refill, dump or "
    "injection, the weather, a reference foil, the detector, one particular scan, a sample that `works but` ..., the sample's holder, changer, stage, mount, plate, wheel, rod, alignment or chamber, or one bad, burnt, damaged or wrong spot; `sample fine` alone names neither). It is reported VERBATIM as a Data Quality Note of the section, "
    "like the heading's own `(bad)` qualifier, carrying the section, its sample number and name, and its file "
    "numbers, so it can reach that sample's measurements. It is never a verdict: no qc.status is derived and no "
    "measurement is dropped; the scientist is asked."
)
#: The words that make a line under a sample heading a remark that the sample failed (C6). A negated "not bad" is not.
_FAILURE_REMARK = re.compile(
    r"\b(?:did\s*n[o'’]?t\s+work|does\s*n[o'’]?t\s+work|not\s+working|nothing\s+work(?:s|ed)|failed|broken|bad|discard(?:ed)?|"
    r"no\s+signal|unusable|not\s+usable|useless)\b",
    re.IGNORECASE,
)
_NOT_BAD = re.compile(r"\bnot\s+(?:too\s+|that\s+|so\s+)?bad\b", re.IGNORECASE)
#: ...nor a remark about something other than the sample: the beam or the ring current, a refill, dump or injection, the
#: weather or a power cut, a reference foil, the I0, mono, shutter or detector, one particular scan, or a sample that
#: "works but" has a fault (review of #352, finding 2; narrowed in the re-review so a plain failure is not dropped)
_NOT_ABOUT_THE_SAMPLE = re.compile(
    r"\b(?:beam\w*|refill\w*|top-?up|dump\w*|injection|weather|power\s+(?:cut|failure|outage|went)|ring\s+current|"
    r"reference\s+foils?|foils?|i0|mono(?:chromator)?|shutter|detector|(?:first|second|last)\s+scans?|"
    r"scans?\s*#?\d+|works\s+but)\b",
    re.IGNORECASE,
)
#: a line that names the sample itself is about the sample, whatever else it mentions
_NAMES_THE_SAMPLE = re.compile(r"\b(?:samples?|electrodes?|catalysts?)\b", re.IGNORECASE)
#: ...except where the word only names a part of the setup: the sample's holder, changer, stage or mount, or one bad
#: spot on it (review of #352: "Sample holder broken", "bad spot on sample"). Such a phrase is taken out before the line
#: is checked for the sample, and counts as naming something else. A sample POSITION is not one: on a multi-sample
#: holder it names the sample. Several bad spots are the sample.
_PART_OF_THE_SETUP = re.compile(
    r"\bsamples?\s+(?:holders?|changers?|stages?|mounts?|plates?|wheels?|rods?|alignment|chambers?)\b"
    r"|\b(?:bad|burnt|burned|damaged|wrong)\s+spot(?:\s+on\s+(?:the\s+)?(?:samples?|electrodes?|catalysts?))?\b",
    re.IGNORECASE,
)
#: ...and "sample fine" does not by itself say the line is about the sample ("bad I0, sample fine"); it names nothing
#: else either, so "Sample OK but failed" is still a remark that the sample failed (re-review of #352, I-1)
_FINE = r"(?:is\s+|was\s+|looks?\s+|looked\s+|seems?\s+|seemed\s+)?(?:fine|ok|okay|good|alright|all\s+right|intact|undamaged)\b"
_SAMPLE_FINE = re.compile(rf"\b(?:samples?|electrodes?|catalysts?)\s+{_FINE}", re.IGNORECASE)
#: the most words such a remark line may have (a sentence about something else is not a remark about the sample)
SECTION_REMARK_MAX_WORDS = 8
#: the qualifiers of a sample heading that say something is wrong with the sample (``good`` says nothing is)
FAILURE_MARKERS: tuple[str, ...] = ("bad", "noisy", "failed", "discard")


def is_failure_remark(text: str, sample_name: str | None = None) -> bool:
    """True when ``text`` (a line under a sample heading, or the heading's qualifier) says the sample failed. A line that
    names the sample ("sample", "electrode", "catalyst", or the heading's own ``sample_name``) is about the sample;
    otherwise one that names something else (the beam, a refill, a reference foil, one scan ...) is not."""
    text = str(text or "").strip()
    if not text or len(text.split()) > SECTION_REMARK_MAX_WORDS or not _FAILURE_REMARK.search(text) or _NOT_BAD.search(text):
        return False
    rest = _PART_OF_THE_SETUP.sub(" ", text)
    names_a_part = rest != text
    rest = _SAMPLE_FINE.sub(" ", rest)
    own = rf"(?<![\w]){re.escape(str(sample_name))}(?![\w])" if sample_name else None
    if own:
        rest = re.sub(rf"{own}\s+{_FINE}", " ", rest, flags=re.IGNORECASE)
    names = bool(_NAMES_THE_SAMPLE.search(rest)) or (bool(own) and re.search(own, rest, re.IGNORECASE) is not None)
    return names or not (names_a_part or _NOT_ABOUT_THE_SAMPLE.search(text))


NORMALIZATION_RULES: frozenset[str] = frozenset(
    {
        RULE_SECTION_QUALITY_REMARK,
        RULE_TEMPERATURE_STATEMENT,
        RULE_CONTRIBUTOR_STATEMENT,
        RULE_ENVIRONMENT_STATEMENT,
        RULE_REACTION_STATEMENT,
        RULE_CELL_TYPE_STATEMENT,
        RULE_DATA_QUALITY_NOTE,
        RULE_README_SECTION,
        RULE_README_ELEMENT,
        RULE_BEAMTIME_DATES,
        RULE_BEAMTIME_PURPOSE,
        RULE_BROAD_CLAIM,
        RULE_SAMPLE_HEADING,
        RULE_TABLE_ROW,
        RULE_ECHEM_PROCEDURE,
        RULE_REFERENCE_BASIS,
        RULE_PH_VALUE,
        RULE_GAS_CONDITION,
        RULE_FLOW_RATE,
        RULE_FILTER_SETTING,
        RULE_PREPARATION_SECTION,
    }
)

#: A ``readme.txt`` section label. The label may carry ANYTHING before its
#: colon except another colon — measured, because the first version of this
#: pattern allowed only letters and spaces and therefore silently failed to
#: match the archive's own ``Beamsize @<energy>eV:`` label, sending the whole
#: section to ``skipped``. The defect was invisible in review and obvious the
#: moment the reader ran over the real file.
_README_LABEL = re.compile(r"^([A-Za-z][^:]*?)\s*:\s*(.*)$")
_ELEMENT = re.compile(r"^[A-Z][a-z]?$")
_BEAM_DATES = re.compile(r"^Beam\b.*\d{4}", re.IGNORECASE)
_BROAD_CLAIM = re.compile(r"^In ALL experiments\b", re.IGNORECASE)
_SAMPLE_HEADING = re.compile(
    r"^Sample\s+(\d+)\s*(?:([^\s(]+)\s*)?(?:in\s+([A-Za-z0-9]+)\s*)?"
    r"(?:\(([^)]*)\)\s*)?$"
)
_BARE_INTEGER = re.compile(r"^\d+$")
#: A cell of a DOCX table flattened to text. Measured: every table cell line in
#: the supplied notes begins with a tab, INCLUDING an empty one, which flattens
#: to a lone tab and is therefore a CELL rather than a blank line. Telling those
#: two apart is what keeps a table's columns aligned.
_TABLE_CELL = re.compile(r"^\t")
_ECHEM = re.compile(r"Sets the working potential to", re.IGNORECASE)
_REFERENCE = re.compile(r"\b(RHE|Ag/AgCl|SCE)\b|\bvs\.?\s+reference\b", re.IGNORECASE)
_PH = re.compile(r"\bpH\s*=?\s*(\d+(?:\.\d+)?)", re.IGNORECASE)
_GAS = re.compile(r"^(Ar|N2|O2|air|He)\s+sat(?:urated)?\b", re.IGNORECASE)
_FLOW = re.compile(
    r"(\d+(?:\.\d+)?)\s*(ml|mL|µL|uL|ul)\s*/\s*min", re.IGNORECASE
)
_FILTER_SETTING = re.compile(r"^Filter\s*=\s*(\d+)\s*$", re.IGNORECASE)
_COMMENT = re.compile(r"^\s*#")
_ROOM_TEMPERATURE = re.compile(r"\broom[\s-]+temperature\b", re.IGNORECASE)
#: Case-SENSITIVE and bounded by non-alphanumerics, so `RT` inside a word never matches.
_RT = re.compile(r"(?<![A-Za-z0-9])RT(?![A-Za-z0-9])")
_TEMPERATURE_LABEL = re.compile(r"^temp(?:erature)?\s*[:=]\s*\S", re.IGNORECASE)
_CONTRIBUTOR = re.compile(
    r"^(operators?|measured by|run by|performed by|prepared by|contributors?)"
    r"\s*[:=]\s*(.+?)\s*$",
    re.IGNORECASE,
)
#: The locator grammar a Data Quality Note's file number is carried in. OWNED HERE, so
#: a consumer parses it through :func:`file_number_of` and never by its own regex.
_FILE_NUMBER_IN_LOCATOR = re.compile(r"\(file number (\d+)\)")


def file_number_of(locator: str) -> int | None:
    """The file number a Data Quality Note's locator names, or ``None``."""
    match = _FILE_NUMBER_IN_LOCATOR.search(locator or "")
    return int(match.group(1)) if match else None


_TABLE_ROW_IN_LOCATOR = re.compile(r"\btable (-?\d+) row (\d+)\b")


def table_row_of(locator: str) -> tuple[int, int] | None:
    """``(table, row)`` a notes-table statement's locator names, or ``None``.

    The locator grammar is this module's, so the JOIN between a row's File Number cell
    and its other cells is done through this function rather than by a consumer's own
    regex over a string it does not own.
    """
    match = _TABLE_ROW_IN_LOCATOR.search(locator or "")
    return (int(match.group(1)), int(match.group(2))) if match else None


def _to_number(text: str) -> float | int:
    value = float(text)
    return int(value) if value.is_integer() and "." not in text else value


def _oversize(record: SourceRecord, text: str, parser_id: str):
    measured = max(record.size_bytes, len(text.encode("utf-8", "replace")))
    if measured > MAX_SOURCE_BYTES:
        return refusal(
            source_path=record.archive_path,
            parser_id=parser_id,
            reason=oversize_reason(measured, MAX_SOURCE_BYTES),
        )
    return None


# --- readme.txt --------------------------------------------------------------


def read_shared_readme(
    record: SourceRecord, text: str, *, id_prefix: str = ""
) -> ReaderResult:
    """Read the archive's single root ``readme.txt``. Never raises.

    **Every statement is :data:`SCOPE_BEAMTIME`.** The readme states the element,
    the beamsize, the spectrometer configuration and the monochromator
    calibration for the WHOLE beamtime, and treating any of them as a
    per-measurement value would be a lie about where it came from. Measured: the
    archive has exactly ONE readme, at the root, with no nested ones — so nested
    scope inheritance is deliberately not designed here, against no examples.
    """
    oversized = _oversize(record, text, README_PARSER_ID)
    if oversized is not None:
        return oversized

    lines = text.lstrip(BOM).splitlines()
    builder = EvidenceBuilder(
        source_path=record.archive_path,
        source_type=SOURCE_TYPE_SHARED_README,
        parser_id=README_PARSER_ID,
        id_prefix=id_prefix,
    )

    unread: list[tuple[int, str]] = []
    index = 0
    while index < len(lines):
        raw = lines[index]
        line = raw.strip()
        if not line:
            index += 1
            continue
        if _COMMENT.match(raw):
            # The real readme opens with `# 2025-04_SYNPI`. It is a comment and
            # this reader assigns it NO concept: it looks like a date and a name,
            # and reading either out of it would be a guess about which.
            unread.append((index + 1, line))
            index += 1
            continue

        label_match = _README_LABEL.match(line)
        if label_match:
            label = label_match.group(1).strip().casefold()
            concept = next(
                (
                    mapped
                    for prefix, mapped in README_SECTIONS
                    if label.startswith(prefix)
                ),
                None,
            )
            if concept is not None:
                body = [raw]
                end = index + 1
                while end < len(lines) and (
                    lines[end].startswith((" ", "\t"))
                    or (lines[end].strip() and not _README_LABEL.match(lines[end].strip()))
                ):
                    if lines[end].strip():
                        body.append(lines[end])
                    end += 1
                builder.add(
                    locator=f"lines {index + 1}..{end} (`{line.split(':')[0]}`)",
                    raw_literal="\n".join(body),
                    concept=concept,
                    determinism=DETERMINISM_NORMALIZED,
                    normalized_value=None,
                    normalization_rule=RULE_README_SECTION,
                    scope=SCOPE_BEAMTIME,
                )
                index = end
                continue
            unread.append((index + 1, line))
            index += 1
            continue

        if _ELEMENT.match(line):
            builder.add(
                locator=f"line {index + 1}",
                raw_literal=line,
                concept=CONCEPT_ELEMENT,
                determinism=DETERMINISM_NORMALIZED,
                normalized_value=line,
                normalization_rule=RULE_README_ELEMENT,
                scope=SCOPE_BEAMTIME,
            )
            index += 1
            continue

        unread.append((index + 1, line))
        index += 1

    _report_unread(builder, unread)
    return builder.result()


# --- the beamtime notes ------------------------------------------------------


def _table_continues_after(lines: Sequence[str], index: int) -> bool:
    """Whether a table ROW follows the untabbed block that starts at ``lines[index]``.

    Skips the rest of the untabbed, non-heading block, then any blank lines, and
    answers whether the next line is a tab-prefixed table cell. Read-only lookahead:
    the caller's position does not move.
    """
    j = index + 1
    while (
        j < len(lines)
        and lines[j].strip()
        and not _TABLE_CELL.match(lines[j])
        and not _SAMPLE_HEADING.match(lines[j].strip())
    ):
        j += 1
    while j < len(lines) and not lines[j].strip():
        j += 1
    return j < len(lines) and bool(_TABLE_CELL.match(lines[j]))


def read_beamtime_notes(
    record: SourceRecord, text: str, *, id_prefix: str = ""
) -> ReaderResult:
    """Read the flattened beamtime-notes ``.txt``. Never raises.

    **``.txt`` only.** The ``.docx`` and ``.pdf`` siblings are the same document
    and the same witness; see this module's own docstring.

    **THREE ADDITIONS ON 2026-09-22**, each reading something the document says and
    none of them deciding anything: the ``Notes`` cell of a file-number row is kept as a
    Data Quality Note (:data:`RULE_DATA_QUALITY_NOTE`); a temperature statement is kept
    verbatim (:data:`RULE_TEMPERATURE_STATEMENT`); a labelled contributor line is kept as
    provenance with its section's file numbers (:data:`RULE_CONTRIBUTOR_STATEMENT`).
    The step and file-number reading is UNCHANGED — the row tracking below only adds
    knowledge of which cell of a row a line is, and a file-number row reads exactly as
    it did (asserted over the real archive before and after: same step and file-number
    counts).
    """
    oversized = _oversize(record, text, NOTES_PARSER_ID)
    if oversized is not None:
        return oversized

    lines = text.lstrip(BOM).splitlines()
    builder = EvidenceBuilder(
        source_path=record.archive_path,
        source_type=SOURCE_TYPE_BEAMTIME_NOTES,
        parser_id=NOTES_PARSER_ID,
        id_prefix=id_prefix,
    )

    unread: list[tuple[int, str]] = []
    #: Which sample section we are inside, for a locator. It is NEVER put in
    #: `measurement_stem`: a sample section is a sample group, not a measurement.
    sample_label: str | None = None
    #: How many file-number tables have opened, and where we are in the current
    #: one. `None` when no table is open.
    table_index = -1
    in_table = False
    row_index = 0
    awaiting_purpose = False
    #: WHICH CELL OF THE CURRENT FILE-NUMBER ROW the last tab-prefixed line was:
    #: 2 after the Step and File Number cells, 3 after E-chem Procedure, 4 after Notes.
    #: ``None`` outside a row whose alignment is known.
    row_cell: int | None = None
    row_file_number: int | None = None
    #: The open Data Quality Note: ``(first line number, [lines])``.
    pending_note: tuple[int, list[str]] | None = None
    #: The current section's file numbers and its labelled contributor lines, emitted
    #: together when the section ends so each contributor carries the rows it names.
    section_file_numbers: list[int] = []
    section_contributors: list[tuple[int, str, str, str]] = []
    #: The current section's logbook statements about the environment, reaction and
    #: cell (2026-10-12), held — like its contributors — until the section's file
    #: numbers are known.
    section_conditions: list[tuple[str, str, "cond.LexiconHit"]] = []
    #: The sample number of the section being read (`Sample N`), and every section's
    #: file numbers by that number — so a beamtime sentence that NAMES samples can be
    #: checked against the sections the document itself numbers (review I3, 2026-10-12).
    section_sample_number: int | None = None
    #: C6: the sample name the heading gives (``Sample 6 JK1 in base`` -> ``JK1``), and the section's own
    #: remarks about the whole sample (the heading's qualifier, a "did not work!" line right under it), held until the
    #: section's file numbers are known; ``under_heading`` is True until the first blank line after the heading
    section_sample_name: str | None = None
    section_remarks: list[tuple[str, str, str]] = []
    under_heading = False
    #: how many `Sample N` headings the document has for each N (review of #352, finding 3): a section that lists no
    #: file numbers is matched to measurements by N only when N heads ONE section
    headings_per_number: dict[int, int] = {}
    for _raw in lines:
        _m = _SAMPLE_HEADING.match(_raw.strip())
        if _m:
            headings_per_number[int(_m.group(1))] = headings_per_number.get(int(_m.group(1)), 0) + 1
    sections_by_number: dict[int, set[int]] = {}
    #: Beamtime-level sentences naming sample numbers, held until every section is read.
    named_beamtime: list[tuple[str, str, "cond.LexiconHit", tuple[int, ...]]] = []

    def emit_condition(
        locator: str,
        line: str,
        hit: "cond.LexiconHit",
        numbers: list[int] | None,
        *,
        named: tuple[int, ...] = (),
        unscoped: bool = False,
    ) -> None:
        builder.add(
            locator=f"{locator} {cond.field_name(hit.concept)} statement",
            # THE SENTENCE IS THE LITERAL — what the logbook says, exactly.
            raw_literal=line,
            concept=hit.concept,
            determinism=DETERMINISM_NORMALIZED,
            normalized_value={
                **hit.to_state(),
                "section": sample_label if numbers is not None else None,
                "file_numbers": list(numbers or []),
                # C6: which sample the section is about, so a section with no file-number rows can still reach the
                # measurements whose file names carry that sample's number (and name)
                "sample_number": section_sample_number if numbers is not None else None,
                "sample_name": section_sample_name if numbers is not None else None,
                "sample_sections": (headings_per_number.get(section_sample_number, 0)
                                    if numbers is not None and section_sample_number is not None else None),
                # A BEAMTIME sentence that names particular samples is about THOSE, and
                # carries the file numbers the document's own sections give each — so a
                # reader can apply it only where the mapping is deterministic.
                "named_samples": list(named),
                "named_sample_file_numbers": {
                    str(n): sorted(sections_by_number[n]) if n in sections_by_number else None
                    for n in named
                },
                # A beamtime sentence about an unnamed subset ("only some", "except",
                # a sample code) applies to NO measurement; it is kept, verbatim.
                "unscoped": unscoped,
            },
            normalization_rule=_LOGBOOK_RULES[hit.concept],
            scope=SCOPE_SAMPLE_GROUP if numbers is not None else SCOPE_BEAMTIME,
        )

    def read_conditions(locator: str, line: str) -> bool:
        """Read one logbook line for the three fields. ``True`` if it stated any."""
        hits = cond.read_line(line)
        if not hits:
            return False
        scope = cond.scope_of_line(line)
        for hit in hits:
            if sample_label is not None:
                if scope.subset_words and hit.status == cond.STATUS_MEMBER:
                    # "only the second spot", "except …" inside a section: WHICH part
                    # of the section is a reading this build does not make.
                    hit = dataclasses.replace(hit, status=cond.STATUS_SUBSET, member=None)
                section_conditions.append((locator, line, hit))
            elif scope.named_samples and not scope.excluding:
                named_beamtime.append((locator, line, hit, scope.named_samples))
            elif scope.subset or scope.excluding:
                emit_condition(locator, line, hit, None, unscoped=True)
            else:
                emit_condition(locator, line, hit, None)
        return True

    def flush_note() -> None:
        nonlocal pending_note
        if pending_note is None:
            return
        first, parts = pending_note
        pending_note = None
        body = "\n".join(part for part in parts if part)
        if not body:
            return
        suffix = (
            f" (file number {row_file_number})" if row_file_number is not None else ""
        )
        builder.add(
            locator=(
                f"line {first} table {table_index} row {row_index} "
                f"column `Notes`{suffix}"
            ),
            raw_literal=body,
            concept=CONCEPT_QUALITY_NOTE,
            determinism=DETERMINISM_NORMALIZED,
            normalized_value=None,
            normalization_rule=RULE_DATA_QUALITY_NOTE,
            scope=(
                SCOPE_MEASUREMENT if row_file_number is not None else SCOPE_SAMPLE_GROUP
            ),
        )

    def flush_contributors() -> None:
        numbers = sorted(set(section_file_numbers))
        if section_sample_number is not None:
            sections_by_number.setdefault(section_sample_number, set()).update(numbers)
        for locator, line, hit in section_conditions:
            emit_condition(locator, line, hit, numbers)
        section_conditions.clear()
        for locator, literal, rule in section_remarks:
            builder.add(
                locator=locator,
                raw_literal=literal,
                concept=CONCEPT_QUALITY_NOTE,
                determinism=DETERMINISM_NORMALIZED,
                normalized_value={
                    "remark": literal.casefold(),
                    "about": "sample",
                    "section": sample_label,
                    "sample_number": section_sample_number,
                    "sample_name": section_sample_name,
                    "sample_sections": headings_per_number.get(section_sample_number, 0),
                    "file_numbers": numbers,
                },
                normalization_rule=rule,
                scope=SCOPE_SAMPLE_GROUP,
            )
        section_remarks.clear()
        for number, raw_line, label, name in section_contributors:
            builder.add(
                locator=f"line {number} (in `{sample_label}`) contributor",
                raw_literal=raw_line,
                concept=CONCEPT_CONTRIBUTOR_STATEMENT,
                determinism=DETERMINISM_NORMALIZED,
                normalized_value={
                    "name": name,
                    "label": label,
                    "section": sample_label,
                    "file_numbers": numbers,
                },
                normalization_rule=RULE_CONTRIBUTOR_STATEMENT,
                scope=SCOPE_SAMPLE_GROUP,
            )
        section_contributors.clear()
        section_file_numbers.clear()

    index = -1
    while index + 1 < len(lines):
        index += 1
        number = index + 1
        raw = lines[index]
        line = raw.strip()
        if not line:
            # AN EMPTY CELL IS A CELL. A lone tab is how the DOCX flattening writes an
            # empty cell, and it must advance the row position — the first version of
            # this row tracking treated it as a blank line and then read the NEXT
            # row's step as this row's Notes cell, the same class of misalignment the
            # file-number adjacency rule below was written against.
            if in_table and row_cell in (2, 3) and _TABLE_CELL.match(raw):
                row_cell += 1
                if row_cell == 4:
                    flush_note()
                continue
            # A blank line closes a Notes cell: its continuation lines sit directly
            # beneath it, and the next row is separated by blank lines.
            flush_note()
            under_heading = False
            continue

        # --- the Notes cell of a file-number row, decided by POSITION -------------
        if in_table and row_cell == 3 and _TABLE_CELL.match(raw):
            row_cell = 4
            pending_note = (number, [line])
            continue
        if (
            in_table
            and row_cell == 4
            and pending_note is not None
            and not _TABLE_CELL.match(raw)
            and not _SAMPLE_HEADING.match(line)
        ):
            # A CONTINUATION ONLY IF THE TABLE GOES ON (corrected 2026-09-22 after an
            # independent review). An untabbed line directly under a Notes cell is
            # that cell's second line when another ROW of the table follows it — the
            # measured shape of every real multi-line cell (4 of 23, none in a last
            # row). Under the LAST row the same shape is the prose that comes after
            # the table, and absorbing it lost a temperature statement and an
            # operator line into a remark. So look ahead: past the rest of this
            # untabbed block and any blank lines, the next line must be a table cell.
            if _table_continues_after(lines, index):
                pending_note[1].append(line)
                continue
            flush_note()
            row_cell = None
        if pending_note is not None and (
            _TABLE_CELL.match(raw) or _SAMPLE_HEADING.match(line)
        ):
            flush_note()

        where = f"line {number}" + (
            f" (in `{sample_label}`)" if sample_label else ""
        )

        if awaiting_purpose:
            awaiting_purpose = False
            read_conditions(where, line)
            builder.add(
                locator=where,
                raw_literal=line,
                concept=CONCEPT_BEAMTIME_PURPOSE,
                determinism=DETERMINISM_NORMALIZED,
                normalized_value=None,
                normalization_rule=RULE_BEAMTIME_PURPOSE,
                scope=SCOPE_BEAMTIME,
            )
            continue

        folded = line.casefold().rstrip(" \t")

        if folded in PURPOSE_HEADINGS:
            awaiting_purpose = True
            continue

        if _BEAM_DATES.match(line):
            builder.add(
                locator=where,
                raw_literal=line,
                concept=CONCEPT_BEAMTIME_DATES,
                determinism=DETERMINISM_NORMALIZED,
                normalized_value=None,
                normalization_rule=RULE_BEAMTIME_DATES,
                scope=SCOPE_BEAMTIME,
            )
            continue

        if _BROAD_CLAIM.match(line):
            read_conditions(where, line)
            builder.add(
                locator=where,
                raw_literal=line,
                concept=CONCEPT_ELECTROLYTE_OR_MEDIUM,
                determinism=DETERMINISM_NORMALIZED,
                # Deliberately NO normalised value. The sentence states a
                # medium in prose and this reader does not extract one: a
                # concentration lifted out of a claim the document itself
                # contradicts would look like a resolved fact.
                normalized_value=None,
                normalization_rule=RULE_BROAD_CLAIM,
                scope=SCOPE_BEAMTIME,
            )
            continue

        remark_taken = False
        if (
            under_heading
            and sample_label is not None
            and not _TABLE_CELL.match(raw)
            and not _SAMPLE_HEADING.match(line)
            and is_failure_remark(line, section_sample_name)
        ):
            # C6: "did not work!" right under the heading is a remark about the whole sample. The line still goes on to
            # every other reader (review of #352, finding 1): a cell, an environment or a contributor on it is read too
            section_remarks.append((f"{where} quality remark", line, RULE_SECTION_QUALITY_REMARK))
            remark_taken = True

        sample_match = _SAMPLE_HEADING.match(line)
        if sample_match:
            flush_note()
            flush_contributors()
            in_table = False
            row_cell = None
            row_file_number = None
            pending_step = None
            sample_label = line
            section_sample_number = int(sample_match.group(1))
            read_conditions(f"line {number} sample heading", line)
            name, medium, parenthetical = (
                sample_match.group(2),
                sample_match.group(3),
                sample_match.group(4),
            )
            if name:
                builder.add(
                    locator=f"line {number} sample heading",
                    raw_literal=name,
                    concept=CONCEPT_SAMPLE_NAME,
                    determinism=DETERMINISM_NORMALIZED,
                    normalized_value=name,
                    normalization_rule=RULE_SAMPLE_HEADING,
                    scope=SCOPE_SAMPLE_GROUP,
                )
            if medium:
                builder.add(
                    locator=f"line {number} sample heading",
                    raw_literal=medium,
                    concept=CONCEPT_ELECTROLYTE_OR_MEDIUM,
                    determinism=DETERMINISM_NORMALIZED,
                    normalized_value=medium.casefold(),
                    normalization_rule=RULE_SAMPLE_HEADING,
                    scope=SCOPE_SAMPLE_GROUP,
                )
            section_sample_name = name or None
            under_heading = True
            if parenthetical and parenthetical.strip().casefold() in QUALITY_MARKERS:
                # held with the section (C6), so it carries the section's sample number, name and file numbers
                section_remarks.append(
                    (f"line {number} sample heading qualifier", parenthetical.strip(), RULE_SAMPLE_HEADING)
                )
            elif parenthetical:
                unread.append((number, line))
            continue

        contributor = _CONTRIBUTOR.match(line)
        if contributor:
            label, person = contributor.group(1), contributor.group(2)
            if sample_label is None:
                builder.add(
                    locator=f"{where} contributor",
                    raw_literal=line,
                    concept=CONCEPT_CONTRIBUTOR_STATEMENT,
                    determinism=DETERMINISM_NORMALIZED,
                    normalized_value={
                        "name": person,
                        "label": label,
                        "section": None,
                        "file_numbers": [],
                    },
                    normalization_rule=RULE_CONTRIBUTOR_STATEMENT,
                    scope=SCOPE_BEAMTIME,
                )
            else:
                section_contributors.append((number, line, label, person))
            continue

        if folded in PREPARATION_HEADINGS and provenance_heading(folded):
            builder.add(
                locator=where,
                raw_literal=line,
                concept=CONCEPT_SAMPLE_PREPARATION,
                determinism=DETERMINISM_NORMALIZED,
                normalized_value=None,
                normalization_rule=RULE_PREPARATION_SECTION,
                scope=SCOPE_BEAMTIME,
            )
            continue

        # --- the file-number table ---------------------------------------
        if folded == TABLE_COLUMNS[0]:
            # `Step` alone opens a table. Whether it is a FILE-NUMBER table is
            # decided by the next header cell, not by this one: the document
            # contains `Step`-headed tables with no File Number column at all
            # (measured, lines 97 and 161), and their rows must not be read as
            # file numbers.
            in_table = False
            row_cell = None
            table_index += 1
            continue
        if folded == TABLE_COLUMNS[1]:
            in_table = True
            row_index = 0
            row_cell = None
            continue
        if folded in TABLE_COLUMNS[2:]:
            continue

        if in_table and _TABLE_CELL.match(raw) and _BARE_INTEGER.match(line):
            # THIS IS THE `Step` CELL. The `File Number` cell is the cell
            # IMMEDIATELY AFTER it — adjacency, not "the next bare integer you
            # find". The first version of this reader paired any two bare
            # integers and produced 51 file numbers from the real document,
            # including `2, 4, 6, 8, 10` for Sample 1, whose File Number column
            # is EMPTY THROUGHOUT: it had paired step 1 with step 2 and reported
            # the second step as a file number. An empty cell flattens to a
            # lone tab, which a blank-line skip silently swallowed, and the
            # column alignment was destroyed from there on.
            row_index += 1
            row_cell = None
            row_file_number = None
            builder.add(
                locator=(
                    f"line {number} table {table_index} row {row_index} "
                    f"column `Step`"
                ),
                raw_literal=line,
                concept=CONCEPT_STEP_NUMBER,
                determinism=DETERMINISM_NORMALIZED,
                normalized_value=int(line),
                normalization_rule=RULE_TABLE_ROW,
                scope=SCOPE_SAMPLE_GROUP,
            )
            next_raw = lines[index + 1] if index + 1 < len(lines) else ""
            next_line = next_raw.strip()
            if not _TABLE_CELL.match(next_raw):
                builder.skip(
                    reason=SKIP_UNREADABLE_TABLE_ROW,
                    locator=(
                        f"line {number} table {table_index} row {row_index} "
                        f"column `File Number`"
                    ),
                    detail=(
                        "the cell after this row's `Step` is not a table cell "
                        "at all, so the row's `File Number` column could not "
                        "be located. The step is read; no file number is "
                        "invented"
                    ),
                )
                continue
            index += 1
            # THE ROW'S ALIGNMENT IS NOW KNOWN: Step and File Number are consumed, so
            # the next tab-prefixed line is E-chem Procedure and the one after is Notes.
            row_cell = 2
            if not _BARE_INTEGER.match(next_line):
                builder.skip(
                    reason=SKIP_UNREADABLE_TABLE_ROW,
                    locator=(
                        f"line {index + 1} table {table_index} row {row_index} "
                        f"column `File Number`"
                    ),
                    raw_literal=next_line,
                    detail=(
                        "this row's `File Number` cell is empty or is not a "
                        "bare integer. The step is read and NO file number is "
                        "reported — Sample 1 of the real document has an empty "
                        "File Number column throughout, and filling it from a "
                        "neighbouring cell is exactly the defect this "
                        "adjacency rule exists to prevent"
                    ),
                )
                continue
            row_file_number = int(next_line)
            section_file_numbers.append(row_file_number)
            builder.add(
                locator=(
                    f"line {index + 1} table {table_index} row {row_index} "
                    f"column `File Number`"
                ),
                raw_literal=next_line,
                concept=CONCEPT_NOTE_FILE_NUMBER_ROW,
                determinism=DETERMINISM_NORMALIZED,
                normalized_value=int(next_line),
                normalization_rule=RULE_TABLE_ROW,
                scope=SCOPE_MEASUREMENT,
                # NULL on purpose. See RULE_TABLE_ROW.
                measurement_stem=None,
            )
            continue

        if in_table and row_cell == 2 and _TABLE_CELL.match(raw):
            # The E-chem Procedure cell. Read by the claim checks below exactly as
            # before; this only records WHERE in the row the reader is.
            row_cell = 3

        claimed = False

        # THE LOGBOOK'S OWN WORDS ABOUT THE ENVIRONMENT, REACTION AND CELL (2026-10-12) —
        # read from prose only. A tab-prefixed line is a table cell: an E-chem
        # Procedure step, or a Notes cell, which is a Data Quality Note and is never
        # parsed (the domain owner's 2026-09-22 answer).
        if not _TABLE_CELL.match(raw) and read_conditions(where, line):
            claimed = True

        if _ECHEM.search(line):
            builder.add(
                locator=(
                    f"{where} table {table_index} row {row_index} "
                    f"column `E-chem Procedure`"
                    if in_table
                    else where
                ),
                raw_literal=line,
                concept=CONCEPT_ECHEM_PROCEDURE,
                determinism=DETERMINISM_NORMALIZED,
                normalized_value=None,
                normalization_rule=RULE_ECHEM_PROCEDURE,
                scope=SCOPE_SAMPLE_GROUP,
            )
            claimed = True

        reference = _REFERENCE.search(line)
        if reference:
            builder.add(
                locator=f"{where} reference basis",
                raw_literal=reference.group(0),
                concept=CONCEPT_POTENTIAL_REFERENCE,
                determinism=DETERMINISM_NORMALIZED,
                normalized_value=reference.group(0).strip(),
                normalization_rule=RULE_REFERENCE_BASIS,
                scope=SCOPE_SAMPLE_GROUP,
            )
            claimed = True

        ph = _PH.search(line)
        if ph:
            builder.add(
                locator=f"{where} pH",
                raw_literal=ph.group(0),
                concept=CONCEPT_PH,
                determinism=DETERMINISM_NORMALIZED,
                normalized_value=_to_number(ph.group(1)),
                normalization_rule=RULE_PH_VALUE,
                scope=SCOPE_SAMPLE_GROUP,
            )
            claimed = True

        gas = _GAS.match(line)
        if gas:
            builder.add(
                locator=f"{where} gas condition",
                raw_literal=line,
                concept=CONCEPT_GAS_CONDITION,
                determinism=DETERMINISM_NORMALIZED,
                normalized_value=gas.group(1).casefold(),
                normalization_rule=RULE_GAS_CONDITION,
                scope=SCOPE_SAMPLE_GROUP,
            )
            claimed = True

        flow = _FLOW.search(line)
        if flow:
            unit = flow.group(2)
            builder.add(
                locator=f"{where} flow rate",
                raw_literal=flow.group(0),
                concept=CONCEPT_FLOW_RATE,
                determinism=DETERMINISM_NORMALIZED,
                normalized_value=_to_number(flow.group(1)),
                unit="mL/min" if unit.casefold() in ("ml",) else "uL/min",
                normalization_rule=RULE_FLOW_RATE,
                scope=SCOPE_SAMPLE_GROUP,
            )
            claimed = True

        filter_setting = _FILTER_SETTING.match(line)
        if filter_setting:
            builder.add(
                locator=f"{where} filter setting",
                raw_literal=line,
                concept=CONCEPT_FILTER,
                determinism=DETERMINISM_NORMALIZED,
                normalized_value=int(filter_setting.group(1)),
                normalization_rule=RULE_FILTER_SETTING,
                scope=SCOPE_SAMPLE_GROUP,
            )
            claimed = True

        if (
            _TEMPERATURE_LABEL.match(line)
            or _ROOM_TEMPERATURE.search(line)
            or _RT.search(line)
        ):
            builder.add(
                locator=f"{where} temperature statement",
                raw_literal=line,
                concept=CONCEPT_TEMPERATURE_STATEMENT,
                determinism=DETERMINISM_NORMALIZED,
                # NEVER A NUMBER. See RULE_TEMPERATURE_STATEMENT.
                normalized_value=None,
                normalization_rule=RULE_TEMPERATURE_STATEMENT,
                scope=SCOPE_SAMPLE_GROUP if sample_label else SCOPE_BEAMTIME,
            )
            claimed = True

        if not claimed and not remark_taken:
            unread.append((number, line))

    flush_note()
    flush_contributors()
    # The beamtime sentences that NAME samples, now that every section is known. Emitted
    # at beamtime scope, with no section of their own.
    sample_label = None
    for locator, line, hit, named in named_beamtime:
        emit_condition(locator, line, hit, None, named=named)
    _report_unread(builder, unread)
    return builder.result()


def _report_unread(
    builder: EvidenceBuilder, unread: list[tuple[int, str]]
) -> None:
    """One ``skipped`` entry per CONTIGUOUS run of unrecognised lines.

    Contiguous in LINE NUMBER, so a 40-line narrative paragraph is one entry
    naming its range, its length and its first line — not forty entries, and not
    a bare total a scientist could not act on.
    """
    if not unread:
        return
    unread = sorted(unread)
    start = 0
    for position in range(1, len(unread) + 1):
        breaks = position == len(unread) or unread[position][0] != (
            unread[position - 1][0] + 1
        )
        if not breaks:
            continue
        first_line, first_text = unread[start]
        last_line = unread[position - 1][0]
        builder.skip(
            reason=SKIP_UNRECOGNIZED_PROSE,
            locator=(
                f"line {first_line}"
                if first_line == last_line
                else f"lines {first_line}..{last_line}"
            ),
            detail=(
                f"{position - start} line(s) matched no recogniser this reader "
                f"knows and were passed over rather than interpreted"
            ),
            line_count=position - start,
            first_line_text=first_text,
        )
        start = position
