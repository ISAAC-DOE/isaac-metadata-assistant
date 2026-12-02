"""THE LEXICAL TIE (1.19.0, DEC-97): a reading fills only when its quote ITSELF states the value. Pure; reads nothing.

A reading pass's ``stated`` finding cites a quote the loader found in the file (``reading_check``). That proves the quote
is there, never that it says the value: a replay on a real BL15-2 beamtime filled 49 materials with the sample's own
code (as a synthetic example, ``Sample 3 ZZ9 in base (SYNTHETIC)`` read as material ``ZZ9``) and 13 environments from
sentences that name none. So
``isaac.fill.reading_stated.v1`` also asks the stored quote (as stored: possibly truncated to 300 characters) to carry
the value, by the value's kind (:func:`tie_problem`):

* **a number** — the number appears in the quote WITH ONE OF THE FIELD'S OWN UNITS, or with a unit a DECLARED
  conversion takes (:data:`FIELD_UNITS`: ``0.06 V``, ``100 mV`` for 0.1 V, ``25 °C`` for 298.15 K, ``100 mM`` for 0.1 M);
  a number carrying ANY other unit (``0.1 mV/s`` or ``100 mV s-1``, a scan rate, for a set-point; ``0.1 M`` for a
  temperature; ``1 C rate``, a charge rate, for a temperature) never ties, nor a number inside a heading or an
  identifier (``Sample 1``, ``scan 5``, ``01_01``, ``ZZ1``); a unitless field (the pH) ties only a number written right
  after its own word (``pH 13``, ``pH = 13``, ``pH of 13``, ``pH13``), never a bare count (``2 electrodes``, ``500
  cycles``); a numeric field :data:`FIELD_UNITS` does not list never ties. "room temperature" holds no number, so it
  never fills a temperature;
* **a field with a closed list** — the member's own words (``in_situ`` as ``in situ`` / ``in-situ``), or a registered
  synonym (:data:`MEMBER_SYNONYMS`, explicit and small), as whole words, and never in a SENTENCE that holds a
  negation (:data:`NEGATIONS`), before or after the member's words (sentences end at ``;``, a full stop that is not a
  decimal point, and a blank line, never a single line end: "an in situ measurement was not possible", "the cell was never, at any point,
  operated in situ" and "In situ: not possible" do not tie ``in_situ``; "in situ, not ex situ" is asked, not filled);
* **free text** — every significant word of the value (letters and digits, at least 3 characters, compared without
  case, :data:`STOPWORDS` left out) is a word of the quote; a value with no significant word never ties.

A value of any other kind (a boolean, a list, an object) never ties. A reading that does not tie stays a suggestion.

Also here: what a sample's own LABEL is (:func:`label_key`), so a label is never filled as its material, and an
electrolyte name that carries a concentration or a pH (:func:`electrolyte_name_problem`).

1.30.0 (``isaac.fill.electrolyte_split.v1``): a reading of the electrolyte AS A WHOLE is split into its name and its
concentration only when its value is, as a whole, ONE plain statement (:func:`electrolyte_split`), and each part ties
only when it is word for word in the quote (:func:`split_tie_problem`).
"""

from __future__ import annotations

import math
import re
import unicodedata
from typing import Any, Iterable, Mapping, Sequence

#: EACH NUMERIC FIELD'S UNITS, as files write them (case kept: ``M`` is molar, ``m`` is not): ``own`` — the units
#: the field's value is in; ``conversions`` — ``(units, factor, offset)``: a quoted ``<number> <unit>`` states the value
#: ``number * factor + offset``; ``unitless`` — a bare number states it (the pH). A numeric field not listed never ties.
FIELD_UNITS: Mapping[str, Mapping[str, Any]] = {
    "context.electrochemistry.potential_setpoint_V": {
        "own": ("V", "v"), "conversions": ((("mV", "mv"), 0.001, 0.0),)},
    "context.electrochemistry.current_setpoint_mA_cm2": {
        "own": ("mA/cm2", "mA/cm^2", "mA cm-2", "mA cm^-2", "mA·cm-2", "mA/cm²", "mA cm⁻²"),
        "conversions": ((("µA/cm2", "μA/cm2", "uA/cm2", "µA cm-2", "μA cm-2", "uA cm-2"), 0.001, 0.0),)},
    "context.electrochemistry.electrolyte.concentration_M": {
        "own": ("M", "mol/L", "mol/l", "mol L-1", "mol l-1", "mol dm-3"),
        "conversions": ((("mM", "mmol/L", "mmol/l"), 0.001, 0.0),)},
    "context.temperature_K": {
        "own": ("K",), "conversions": ((("°C", "ºC", "C", "degC", "deg C"), 1.0, 273.15),)},
    # a unitless field: only a number right after its own word (``pH 13``, ``pH = 13``, ``pH of 13``, ``pH13``)
    "context.electrochemistry.pH": {"own": (), "conversions": (), "unitless": True, "anchor": "pH"},
}
#: The declared conversions alone, ``field path -> ((units, factor, offset), ...)`` (what :data:`FIELD_UNITS` says).
UNIT_CONVERSIONS: Mapping[str, tuple] = {p: u["conversions"] for p, u in FIELD_UNITS.items() if u["conversions"]}
#: Units of OTHER quantities a quote may put after a number (a rate, a current, a length, a time, an energy): such a
#: number is never a bare one. Any token holding ``/``, ``^``, ``°``, ``%`` or ``·`` counts as a unit too.
OTHER_UNITS = frozenset({"mV/s", "V/s", "mV s-1", "mV s^-1", "mV s⁻¹", "V s-1", "V s^-1", "V s⁻¹", "mV /s", "V /s",
                         "C-rate", "C rate", "mA", "A", "µA", "μA", "uA", "nA", "nm", "µm", "μm", "um", "mm", "cm", "eV",
                         "keV", "s", "ms", "min", "h", "hr", "Hz", "kHz", "mg", "g", "mL", "ml", "L", "µL", "uL", "W",
                         "mW", "Pa", "kPa", "bar", "mbar", "Torr", "wt%", "%", "rpm", "sccm"})
#: The words a number inside a heading or an identifier follows: ``Sample 1``, ``scan 5``, ``file 27``, ``No. 3``.
HEADING_WORDS = frozenset({"sample", "samples", "scan", "scans", "file", "files", "run", "runs", "step", "steps", "line",
                           "lines", "page", "electrode", "electrodes", "no", "number", "cycle", "spot", "position",
                           "slot", "channel", "id", "series", "batch", "cell", "#"})
#: ``field path -> {member: (synonym phrases, ...)}``: words a file uses for a list member besides the member's own
#: (``flow_cell`` reads as ``flow cell`` without an entry). Explicit and small; each is pinned by a test.
MEMBER_SYNONYMS: Mapping[str, Mapping[str, tuple[str, ...]]] = {
    "context.electrochemistry.cell_type": {"h_cell": ("h type cell",), "three_electrode": ("3 electrode",)},
    "sample.sample_form": {"pellet": ("pellets",), "powder": ("powders",), "film": ("films",),
                           "nanoparticle": ("nanoparticles",)},
}
#: Words a free-text value may hold that the quote need not repeat.
STOPWORDS = frozenset({"the", "and", "for", "with", "was", "were", "are", "from", "into", "onto", "this", "that",
                       "its", "per", "via", "has", "had", "have", "been", "but", "not", "all"})
#: A word that, anywhere in the same sentence as a member's words, says (or may say) the opposite (``n't`` is read as
#: ``not``): the member is then asked, never filled.
NEGATIONS = frozenset({"not", "no", "never", "without", "non", "neither", "nor", "cannot", "unable", "impossible",
                       "instead", "rather", "failed", "absent", "unavailable", "lacking"})

_PLAIN = str.maketrans({"−": "-", "–": "-", "—": "-", " ": " ", " ": " ", " ": " "})
_NUMBER = re.compile(r"(?<![\w.])[-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?")
#: What follows a number: the next token, and a second one only where a unit writes it in two (``mA cm-2``, ``deg C``).
_AFTER = re.compile(r"(?P<gap>\s*)(?P<tok>[A-Za-z°ºµμ%#][\w°ºµμ%/^·²⁻¹\-]*)"
                    r"(?:\s+(?P<tok2>(?:cm-?2|cm\^-?2|cm⁻²|L-1|l-1|dm-3|C)\b))?")
#: A RATE word right after a unit — a one-word unit or a two-word one (``mV s-1``, ``mA cm-2 s-1``, ``mV per second``,
#: ``mV s^{-1}``, ``mV sec-1``, ``1 C rate``): the number before it is a rate (a scan rate, a ramp, a charge rate),
#: which no fill field holds, so it never ties.
_RATE_AFTER = re.compile(r"\s*(?:s\s*-\s*1|s\^\s*\{?\s*-\s*1\s*\}?|s⁻¹|/\s*s\b|sec\s*-\s*1|sec⁻¹|/\s*sec\b|"
                         r"per\s+second\b|per\s+sec\b|per\s+s\b|rate\b)", re.IGNORECASE)
#: Sentences end at ``;``, a full stop that is not a decimal point, and a blank line — never at a single line end: a
#: wrapped logbook line ("in situ was planned\nbut not done") is one sentence.
_SENTENCE = re.compile(r";|\.(?!\d)|\n\s*\n")
_WORD = re.compile(r"[0-9a-z]+")


def _plain(text: Any) -> str:
    return unicodedata.normalize("NFKC", str(text or "")).translate(_PLAIN)


def words(text: Any) -> list[str]:
    """The words of ``text`` as the tie compares them: casefolded runs of letters and digits (``_`` and ``-`` split)."""
    return _WORD.findall(_plain(text).casefold().replace("_", " "))


def _all_units() -> frozenset[str]:
    out = set(OTHER_UNITS)
    for u in FIELD_UNITS.values():
        out |= set(u["own"])
        for units, _f, _o in u["conversions"]:
            out |= set(units)
    return frozenset(out)


def _numbers(quote: str) -> list[tuple[float, str | None]]:
    """``(number, unit)`` for each number of ``quote`` that is not inside a heading or an identifier; ``unit`` is the
    unit written after it (one of the known units, or a unit-shaped token), else ``None`` (a bare number)."""
    text = _plain(quote)
    known = _all_units()
    out = []
    for m in _NUMBER.finditer(text):
        before = text[:m.start()].rstrip()
        prev = re.search(r"([A-Za-z]+|#)\.?\s*$", before)
        if prev and prev.group(1).casefold() in HEADING_WORDS:
            continue  # Sample 1, scan 5, No. 3: a heading or a count, never a value
        if text[m.end():m.end() + 1] == "_":
            continue  # 01_01: an identifier
        after = _AFTER.match(text, m.end())
        unit = None
        if after:
            tok, tok2 = after.group("tok"), after.group("tok2")
            two = f"{tok} {tok2}" if tok2 else None
            if _RATE_AFTER.match(text, after.end()) or _RATE_AFTER.match(text, after.end("tok")):
                unit = f"{two or tok} (a rate)"  # a scan rate, a ramp, a C rate: a unit of no fill field, never a tie
            elif two and two in known:
                unit = two
            elif tok in known or any(ch in tok for ch in "/^°%·"):
                unit = tok
            elif not after.group("gap"):
                continue  # 13A, 5th, 1x: a number written into a word is an identifier, never a value
        try:
            n = float(m.group(0))
        except ValueError:
            continue
        if math.isfinite(n):
            out.append((n, unit))
    return out


def _same_number(a: float, b: float) -> bool:
    return abs(a - b) <= 1e-9 * max(1.0, abs(a), abs(b))


def number_tie(path: str, value: float, quote: str) -> bool:
    """The number ``value`` appears in ``quote`` with one of ``path``'s own units, or a declared conversion of a quoted
    number with its unit gives it; a bare number only for a unitless field (:data:`FIELD_UNITS`). Any other unit, a
    number inside a heading or an identifier, and a field :data:`FIELD_UNITS` does not list: no tie."""
    spec = FIELD_UNITS.get(path)
    if spec is None:
        return False
    if spec.get("unitless"):
        # only a number written right after the field's own word: pH 13, pH = 13, pH of 13, pH13 (never a bare count)
        anchor = re.compile(rf"(?<![A-Za-z]){re.escape(spec['anchor'])}\s*(?:=|:|~|≈|of|is|was|at)?\s*([-+]?\d+(?:\.\d+)?)(?![\d.])",
                            re.IGNORECASE)
        return any(_same_number(float(m.group(1)), value) for m in anchor.finditer(_plain(quote)))
    for n, unit in _numbers(quote):
        if unit is None:
            continue
        if unit in spec["own"] and _same_number(n, value):
            return True
        for units, factor, offset in spec["conversions"]:
            if unit in units and _same_number(n * factor + offset, value):
                return True
    return False


def _phrase_at(quote_words: Sequence[str], phrase: Sequence[str]) -> list[int]:
    k = len(phrase)
    return [i for i in range(len(quote_words) - k + 1) if list(quote_words[i:i + k]) == list(phrase)] if k else []


def _sentences(quote: str) -> list[list[str]]:
    """``quote``'s sentences (split at ``;``, a full stop that is not a decimal point, and a blank line — never a single
    line end), each as its words, with ``n't`` read as ``not``."""
    text = re.sub(r"n['’]t\b", " not", _plain(quote), flags=re.IGNORECASE)
    return [words(c) for c in _SENTENCE.split(text)]


def member_tie(path: str, member: str, quote: str) -> bool:
    """The list member ``member`` is named in ``quote``: its own words (``in_situ`` -> ``in situ``), the same words run
    together (``insitu``), or a synonym of :data:`MEMBER_SYNONYMS`; as whole words, in a sentence that holds NO negation
    (:data:`NEGATIONS`) before or after them."""
    phrases = [words(member), ["".join(words(member))], *(words(s) for s in MEMBER_SYNONYMS.get(path, {}).get(member, ()))]
    for sentence in _sentences(quote):
        if any(w in NEGATIONS for w in sentence):
            continue
        if any(_phrase_at(sentence, phrase) for phrase in phrases):
            return True
    return False


def significant_words(value: Any) -> list[str]:
    """The words of a free-text value the quote must hold: at least 3 characters, not a :data:`STOPWORDS` word."""
    return [w for w in words(value) if len(w) >= 3 and w not in STOPWORDS]


def text_tie(value: Any, quote: str) -> bool:
    """Every significant word of ``value`` is a word of ``quote``; a value with none never ties."""
    need = significant_words(value)
    have = set(words(quote))
    return bool(need) and all(w in have for w in need)


def tie_problem(path: str, value: Any, quote: Any, allowed: Iterable | None) -> str | None:
    """Why ``quote`` does not STATE ``value`` for ``path``, else ``None`` (the module's rules, by the value's kind;
    ``allowed``: the field's closed list, or ``None``)."""
    if not isinstance(quote, str) or not quote.strip():
        return "the reading keeps no quote"
    if isinstance(value, bool) or value is None:
        return "a value of this kind is never read off a quote"
    if isinstance(value, (int, float)):
        return None if number_tie(path, float(value), quote) else "the quote does not state this number"
    if not isinstance(value, str):
        return "a value of this kind is never read off a quote"
    if allowed is not None:
        return None if member_tie(path, value, quote) else "the quote does not name this value"
    return None if text_tie(value, quote) else "the quote does not hold every word of this value"


def label_key(text: Any) -> str:
    """A label compared without case or punctuation (``ZZ-9``, ``zz9`` and ``ZZ9`` are one label)."""
    return "".join(words(text))


#: A logbook sample heading: ``Sample 3 ZZ9 in base (SYNTHETIC)`` -> ``ZZ9`` (the code the heading gives the sample: a token with a
#: digit, or one of two or more capitals; ``Sample 1 was measured`` gives none).
_HEADING = re.compile(r"\b(?i:sample)\s*#?\s*\d+\s*[:\-\u2013]?\s*([A-Za-z]*\d[A-Za-z0-9_\-.]*|[A-Z]{2,}[A-Za-z0-9_\-.]*)")


def heading_codes(text: Any) -> set[str]:
    """The sample codes ``text`` gives in a ``Sample <n> <code>`` heading, as :func:`label_key` keys."""
    return {label_key(m.group(1)) for m in _HEADING.finditer(_plain(text))} - {""}


_CONCENTRATION = re.compile(r"\d(?:[.,]\d+)?\s*(?:m?M|mol\s*/\s*[lL]|mol\s*[lL]\s*-\s*1|mol\s*dm-?3)(?![A-Za-z])")
_PH = re.compile(r"(?<![A-Za-z])pH(?![A-Za-z])")


def electrolyte_name_problem(value: Any) -> str | None:
    """An electrolyte NAME that carries a concentration (a number followed by M, mM or mol/L) or a pH: never filled (the
    concentration and the pH are their own fields; splitting the statement is the scientist's step)."""
    if not isinstance(value, str):
        return None
    if _CONCENTRATION.search(value):
        return "the name carries a concentration"
    if _PH.search(value):
        return "the name carries a pH"
    return None


# --- 1.30.0: the electrolyte read as a whole, split by rule ---------------------------------------------------------------

#: The members a reading of the electrolyte as a whole is split onto, by member path: the part each one takes.
ELECTROLYTE_NAME_PATH = "context.electrochemistry.electrolyte.name"
ELECTROLYTE_CONCENTRATION_PATH = "context.electrochemistry.electrolyte.concentration_M"
SPLIT_PARTS: Mapping[str, str] = {ELECTROLYTE_NAME_PATH: "name", ELECTROLYTE_CONCENTRATION_PATH: "concentration_M"}
#: A plain decimal (no sign, exponent, comma decimal or range) and a molar unit as files write it: ``M``, ``mM``,
#: ``mol/L``, ``mol L-1``, ``mol·L⁻¹`` (case kept: ``m`` is no molar unit). At most one space between the two.
_SPLIT_NUMBER = r"(?P<num>\d+(?:\.\d+)?|\.\d+)"
_SPLIT_UNIT = r"(?P<unit>mM|M|mol\s*/\s*[Ll]|mol\s*[·⋅]?\s*[Ll]\s*(?:-|−|⁻)\s*(?:1|¹))"
_SPLIT_CONCENTRATION = _SPLIT_NUMBER + r"\s?" + _SPLIT_UNIT
#: The units only this rule reads beyond the template's grammar (``template.electrolyte_statement``: M, mM, mol/L):
#: ``mol/l``, ``mol L-1`` and ``mol·L⁻¹``, in the same statement shapes.
_EXTRA_UNIT = r"(?P<unit>mol\s*/\s*l|mol\s*[·⋅]?\s*[Ll]\s*(?:-|−|⁻)\s*(?:1|¹))"
_EXTRA_STATEMENTS = (re.compile(_SPLIT_NUMBER + r"\s?" + _EXTRA_UNIT + r"\s+(?P<name>\S+)"),
                     re.compile(r"(?P<name>\S+)\s+" + _SPLIT_NUMBER + r"\s?" + _EXTRA_UNIT))


def _unit_key(unit: str) -> str:
    """One spelling per unit: ``mol L-1``, ``mol·L⁻¹`` and ``mol l-1`` are one unit; ``M`` and ``mM`` stay apart."""
    u = re.sub(r"[\s·⋅]", "", unit).replace("⁻", "-").replace("−", "-").replace("¹", "1")
    return u.casefold() if u.startswith("mol") else u


def electrolyte_split(value: Any) -> dict | None:
    """``{"name", "concentration_M", "number", "unit"}`` of an electrolyte value that is, AS A WHOLE, one plain
    statement ``<number> <unit> <formula>`` or ``<formula> <number> <unit>``, else ``None``. ONE grammar with the
    template (review M1): ``template.electrolyte_statement`` reads it first (the number a plain decimal, the unit M, mM
    or mol/L, the name one formula ``template.electrolyte_formula`` takes: real element symbols, two elements or more,
    never a gas, a solvent or an acronym); only the units it does not read (``mol L-1``, ``mol·L⁻¹``, ``mol/l``) are read
    here, in the same shapes. The number must be positive; mM is divided by 1000; the name is kept verbatim. Two
    solutes, a pH, a range, no unit, a %wt, a word that is not a formula or anything written around it: ``None``."""
    from decimal import Decimal, InvalidOperation

    from .template import electrolyte_formula, electrolyte_statement  # local: template imports bundle

    if not isinstance(value, str):
        return None
    text = " ".join(value.split())
    got = electrolyte_statement(text)
    if got is not None:
        try:
            if Decimal(got["number"]) <= 0:
                return None
        except InvalidOperation:
            return None
        return {"name": got["name"], "concentration_M": float(got["concentration_M"]), "number": got["number"],
                "unit": got["unit"]}
    for pattern in _EXTRA_STATEMENTS:
        m = pattern.fullmatch(text)
        if m is None or not electrolyte_formula(m.group("name")):
            continue
        try:
            number = Decimal(m.group("num"))
        except InvalidOperation:
            return None
        if number <= 0:
            return None
        return {"name": m.group("name"), "concentration_M": float(number), "number": m.group("num"),
                "unit": m.group("unit")}
    return None


#: review I1: a number is a statement's only when nothing glues it to what is before it (``0,1``, ``-0.1``, ``x0.1``)
_LOOSE_NUMBER = r"(?<![\w.,+\-])(?P<num>\d+(?:\.\d+)?|\.\d+)"
_LOOSE_UNIT = r"(?P<unit>mM|M|mol\s*/\s*[Ll]|mol\s*[·⋅]?\s*[Ll]\s*-\s*1)"
_LOOSE_FORWARD = re.compile(_LOOSE_NUMBER + r"\s?" + _LOOSE_UNIT + r"\s+(?P<word>[A-Za-z][A-Za-z0-9()]*)")
_LOOSE_REVERSE = re.compile(r"(?<![\w(])(?P<word>[A-Za-z][A-Za-z0-9()]*)\s+" + _LOOSE_NUMBER + r"\s?" + _LOOSE_UNIT
                            + r"(?![A-Za-z0-9])")


def statement_mentions(text: Any) -> list[dict]:
    """1.30.0 (review C1, I1): EVERY concentration-and-word a text writes, ``[{word, concentration_M, number, unit}]``:
    ``<number> <molar unit> <word>`` whatever the word (``0.5 M sulfuric acid`` gives ``sulfuric``), and
    ``<formula> <number> <unit>`` (the formula first). What a quote or a literal SAYS the electrolyte is, so a second
    statement, or one that is not a formula, is seen rather than skipped."""
    from decimal import Decimal, InvalidOperation

    from .template import electrolyte_formula

    plain = " ".join(_plain(text).split())
    out: list[dict] = []
    taken: list[tuple[int, int]] = []
    for pattern in (_LOOSE_FORWARD, _LOOSE_REVERSE):
        for m in pattern.finditer(plain):
            span = m.span("num")
            if pattern is _LOOSE_REVERSE and (any(a <= span[0] < b for a, b in taken)
                                              or not electrolyte_formula(m.group("word"))):
                continue
            try:
                number = Decimal(m.group("num"))
            except InvalidOperation:
                continue
            taken.append(span)
            word = m.group("word")
            while word.endswith(")") and word.count(")") > word.count("("):
                word = word[:-1]  # audit 2 Dec 2026: "(25 mL of 0.5 M H2SO4)": the aside's bracket is no part of it
            item = {"word": word, "number": m.group("num"), "unit": m.group("unit"),
                    "concentration_M": float(number / 1000 if m.group("unit") == "mM" else number)}
            if item not in out:
                out.append(item)
    return out


def statements_in(text: Any) -> list[dict]:
    """1.30.0: every plain electrolyte statement written INSIDE ``text`` whose name is a formula, each as
    :func:`electrolyte_split` reads it: ``"In ALL experiments we used 0.1 M KOH from …"`` -> ``[{name: KOH, …}]``."""
    out: list[dict] = []
    for mention in statement_mentions(text):
        got = electrolyte_split(f"{mention['number']} {mention['unit']} {mention['word']}")
        if got is not None and got not in out:
            out.append(got)
    return out


def mention_agrees(mention: Mapping, got: Mapping) -> bool:
    """Whether one :func:`statement_mentions` item says the split ``got``: the same name (without case) and the same
    concentration in mol/L."""
    return (str(mention.get("word")).casefold() == str(got.get("name")).casefold()
            and _same_number(float(mention.get("concentration_M")), float(got.get("concentration_M"))))


def split_part(value: Any, path: str) -> Any:
    """The part of ``value`` (:func:`electrolyte_split`) the member ``path`` takes, else ``None``."""
    got = electrolyte_split(value)
    part = SPLIT_PARTS.get(path)
    return None if got is None or part is None else got[part]


#: review of loop 1: a solute joined to another (``KOH/NaOH``, ``KOH + KCl``, ``KOH and NaOH``, ``KOH with KCl``)
_JOINER = r"\s*(?:/|\+|&|,|\band\b|\bwith\b|\bplus\b)\s*"
_SOLUTE_WORD = r"[A-Za-z][A-Za-z0-9()]*"


def second_solute(text: Any, name: str) -> str | None:
    """The formula a quote joins to ``name`` as a second solute (``0.1 M KOH/NaOH mix`` -> ``NaOH``), else ``None``.
    A plain word after a joiner (``KOH and water``, ``KOH, pH 13``) is no solute; only a formula counts."""
    from .template import electrolyte_formula

    plain = " ".join(_plain(text).split())
    for m in re.finditer(rf"(?<![A-Za-z0-9]){re.escape(_plain(name))}(?![A-Za-z0-9])", plain):
        after = re.match(_JOINER + rf"(?:\d+(?:\.\d+)?\s?(?:mM|M)\s+)?(?P<w>{_SOLUTE_WORD})", plain[m.end():])
        before = re.search(rf"(?P<w>{_SOLUTE_WORD}){_JOINER}$", plain[:m.start()])
        for hit in (after, before):
            if hit is not None:
                w = hit.group("w").rstrip(")")
                if w != name and electrolyte_formula(w):
                    return w
    return None


def split_tie_problem(value: Any, path: str, quote: Any) -> str | None:
    """Why ``quote`` does not state the part of the split ``value`` that member ``path`` takes, else ``None``: the
    name must be in the quote word for word (its own case, never inside a longer token), and the concentration as the
    number written in ``value`` followed by the same unit (``0.1 M``, ``1 mM``, ``0.1 mol L-1``)."""
    got = electrolyte_split(value)
    if got is None or path not in SPLIT_PARTS:
        return "not one plain electrolyte statement"
    if not isinstance(quote, str) or not quote.strip():
        return "the reading keeps no quote"
    # review I1: the quote states THIS statement, and no other (a second solute, a replacement, another concentration)
    mentions = statement_mentions(quote)
    if not any(m["word"] == got["name"] and mention_agrees(m, got) for m in mentions):
        return "the quote does not state this electrolyte as one statement"
    others = [m for m in mentions if not mention_agrees(m, got)]
    if others:
        return (f"the quote states another electrolyte too ({others[0]['number']} {others[0]['unit']} "
                f"{others[0]['word']}): a reading of it is never split")
    text = _plain(quote)
    second = second_solute(text, got["name"])
    if second is not None:
        return f"the quote names a second solute beside it ({second}): a reading of it is never split"
    if SPLIT_PARTS[path] == "name":
        name = _plain(got["name"])
        if re.search(rf"(?<![A-Za-z0-9]){re.escape(name)}(?![A-Za-z0-9])", text) is None:
            return "the quote does not name this electrolyte word for word"
        return None
    want = _unit_key(_plain(got["unit"]))
    pattern = re.compile(rf"(?<![\w.,+\-]){re.escape(got['number'])}\s?(?P<unit>mM|M|mol\s*/\s*[Ll]|mol\s*[·⋅]?\s*[Ll]\s*-\s*1)"
                         r"(?![A-Za-z0-9])")
    if any(_unit_key(m.group("unit")) == want for m in pattern.finditer(text)):
        return None
    return "the quote does not state this concentration word for word"
