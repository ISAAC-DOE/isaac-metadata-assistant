"""WHAT THE RECORDS SAY, grouped (1 Dec 2026, the concise review page; design
``docs/superpowers/specs/2026-12-01-concise-review-page-design.md``).

The old page listed every field of every record: on a real 94-run beamtime 2,981 rows that were 26 fields ("SSRL" 86
times, "KOH" 59 times, from one logbook line). Here each field is ONE line across all records: each value with how
many records carry it, its colour and label, and where it came from (the source most of those records give; how many
other sources there are). A record then shows only what is its own. The measured numbers' methods, repeated per
record before, are said once.

PURE: reads the page's records (``review_page.page_data``), returns data. A value set two ways (an answer on some
records, carried over on others) is two entries, so a colour is never merged away. A row's ``doubt`` (the
answers-worth-a-check work) travels to its grouped value.
"""

from __future__ import annotations

import re
from collections import Counter
from typing import Any, Mapping, Sequence

#: a field line shows at most this many values; the rest are counted
MAX_VALUES = 8
#: a field with one value is said once when every record carries it, or when at most this many (and at most a quarter
#: of the records) do not: the line then names the records without it, and the others need not repeat it
MAX_MISSING = 5
SECTION_ORDER = ("Sample", "Conditions", "Measurement", "Processing", "Attribution", "Other")
_NUMBER = re.compile(r"\d+(?:\.\d+)?")


def _source_key(src: Mapping) -> tuple:
    return (src.get("where"), src.get("quote"), src.get("text"))


def filled_fields(records: Sequence[Mapping]) -> dict:
    """``{"same": [Line], "differ": [Line], "optional": [{"field", "records"}]}``. ``same``: one value, on every record
    or on all but a few (:data:`MAX_MISSING`, at most a quarter), whose labels the line's ``missing`` names; a value
    only some records carry stays in those records' own values (review I3). A Line: ``{"field", "section", "path", "values": [{"value", "records", "colour", "label", "source",
    "sources", "doubts"}], "total_values"}``, values most records first, at most :data:`MAX_VALUES`."""
    by_path: dict[str, dict] = {}
    for rec in records:
        for row in rec.get("rows") or ():
            line = by_path.setdefault(row["path"], {"field": row["field"], "section": row.get("section") or "Other",
                                                    "path": row["path"], "entries": {}, "records": set()})
            line["records"].add(id(rec))
            line.setdefault("labels", set()).add(id(rec))
            key = (str(row["value"]), row.get("label"))
            e = line["entries"].setdefault(key, {"value": row["value"], "records": 0, "colour": row.get("colour"),
                                                 "label": row.get("label"), "sources": Counter(), "src": {}, "doubts": [],
                                                 "confirmed": []})
            e["records"] += 1
            sk = _source_key(row.get("source") or {})
            e["sources"][sk] += 1
            e["src"].setdefault(sk, dict(row.get("source") or {}))
            d = row.get("doubt")
            if isinstance(d, Mapping) and d.get("text"):
                # an open note and one the scientist confirmed are kept apart (review M2)
                kept = e["doubts"] if d.get("open") else e["confirmed"]
                if d["text"] not in kept:
                    kept.append(str(d["text"]))
    same, differ = [], []
    n = len(records)
    for line in by_path.values():
        entries = sorted(line["entries"].values(), key=lambda e: (-e["records"], str(e["value"])))
        values = [{"value": e["value"], "records": e["records"], "colour": e["colour"], "label": e["label"],
                   "source": e["src"][e["sources"].most_common(1)[0][0]], "sources": len(e["sources"]),
                   "doubts": e["doubts"], "confirmed": e["confirmed"]} for e in entries]
        out = {"field": line["field"], "section": line["section"], "path": line["path"],
               "values": values[:MAX_VALUES], "total_values": len(values), "missing": []}
        lacking = n - len(line["records"])
        if len(values) == 1 and (lacking == 0 or (lacking <= MAX_MISSING and lacking * 4 <= n)):
            out["missing"] = [str((r.get("title") or {}).get("label")) for r in records if id(r) not in line["records"]]
            same.append(out)
        else:
            differ.append(out)
    order = {s: i for i, s in enumerate(SECTION_ORDER)}

    def key(x: Mapping) -> tuple:
        return (order.get(x["section"], len(order)), x["field"], x["path"])

    optional: Counter = Counter()
    for rec in records:
        for row in rec.get("optional") or ():
            optional[row["field"]] += 1
    return {"same": sorted(same, key=key), "differ": sorted(differ, key=key),
            "optional": [{"field": f, "records": c} for f, c in sorted(optional.items(), key=lambda kv: (-kv[1], kv[0]))]}


def same_keys(filled: Mapping) -> set[tuple[str, str]]:
    """The ``(path, value)`` pairs every record shares (said once, never again in a record)."""
    return {(x["path"], str(x["values"][0]["value"])) for x in filled.get("same") or () if x["values"]}


def own_rows(rec: Mapping, same: set[tuple[str, str]]) -> list[dict]:
    """The record's rows that are its own: not a value every record shares."""
    return [r for r in rec.get("rows") or () if (r["path"], str(r["value"])) not in same]


def _masked(how: Any) -> str:
    return _NUMBER.sub("#", str(how or ""))


def methods_once(records: Sequence[Mapping]) -> list[dict]:
    """``[{"what", "how", "from", "records"}]``: each measured number's method (its words with the numbers taken out)
    ONCE, quoted in full from the first record that states it (``from``), with how many records share it."""
    seen: dict[tuple[str, str], dict] = {}
    for rec in records:
        for m in (rec.get("curve") or {}).get("measured") or ():
            if not m.get("how"):
                continue
            k = (str(m.get("what")), _masked(m["how"]))
            if k not in seen:
                seen[k] = {"what": str(m.get("what")), "how": str(m["how"]), "from": rec["title"]["label"], "records": 0}
            seen[k]["records"] += 1
    return list(seen.values())
