"""The review page's grouped values (``review_summary``, 1 Dec 2026): one line per field across all records, a
record's own values, the measured-number methods said once. Synthetic data only."""

from __future__ import annotations

from isaac_api.local_import import bundle as B
from isaac_api.local_import import review_summary as RS

from tests_support_records import pristine_bundle  # noqa: F401

FAC, KOH, T0, FORM = "measurement.facility", "context.electrochemistry.electrolyte.name", "timestamps.acquired_start_utc", "sample.sample_form"


def _row(path: str, field: str, value: str, *, label: str = "answer", colour: str = B.COLOUR_GREEN,
         source: dict | None = None, section: str = "Conditions", **kw) -> dict:
    return {"path": path, "field": field, "value": value, "colour": colour, "label": label,
            "source": source or {"text": "your answer on 1 Dec 2026"}, "section": section, **kw}


def _rec(label: str, *rows: dict, optional=(), measured=()) -> dict:
    return {"title": {"label": label, "sample": "ZZ", "conditions": []}, "rows": list(rows), "needs": [],
            "optional": [{"path": p, "field": f, "value": "—", "colour": B.COLOUR_GREY, "label": "optional",
                          "source": {"text": "not stated in your files"}, "section": "Sample"} for p, f in optional],
            "curve": {"measured": list(measured)} if measured else None}


def _many(n: int = 5) -> list[dict]:
    logbook = {"text": "", "where": "ZZ_log.txt, line 1093", "quote": "In ALL ZZ runs we used 0.1 M KOH"}
    return [_rec(f"ZZ{i:02d}", _row(FAC, "facility", "SSRL", section="Measurement"),
                 _row(KOH, "electrolyte", "KOH" if i < n - 1 else "NaOH", label="read", source=logbook),
                 _row(T0, "start time", f"2100-01-01T00:{i:02d}:00+00:00", section="Measurement"),
                 optional=[("sample.formula", "sample formula")])
            for i in range(n)]


def test_a_value_on_many_records_is_one_line_with_its_count_and_source():
    out = RS.filled_fields(_many())
    [fac] = [x for x in out["same"] if x["path"] == FAC]
    assert fac["values"] == [{"value": "SSRL", "records": 5, "colour": B.COLOUR_GREEN, "label": "answer",
                              "source": {"text": "your answer on 1 Dec 2026"}, "sources": 1, "doubts": [],
                              "confirmed": []}]
    [koh] = [x for x in out["differ"] if x["path"] == KOH]
    assert [(v["value"], v["records"]) for v in koh["values"]] == [("KOH", 4), ("NaOH", 1)]
    assert koh["values"][0]["source"]["where"] == "ZZ_log.txt, line 1093"
    assert out["optional"] == [{"field": "sample formula", "records": 5}]


def test_a_field_with_many_values_shows_the_first_and_counts_the_rest():
    out = RS.filled_fields(_many(40))
    [t0] = [x for x in out["differ"] if x["path"] == T0]
    assert len(t0["values"]) == RS.MAX_VALUES == 8 and t0["total_values"] == 40


def test_a_value_set_two_ways_keeps_each_colour_apart():
    recs = [_rec("ZZ1", _row(FORM, "sample form", "film")), _rec("ZZ2", _row(FORM, "sample form", "film")),
            _rec("ZZ3", _row(FORM, "sample form", "film", label="carried", colour=B.COLOUR_YELLOW))]
    [line] = RS.filled_fields(recs)["differ"]
    assert [(v["value"], v["label"], v["records"]) for v in line["values"]] == [("film", "answer", 2), ("film", "carried", 1)]


def test_a_records_own_rows_leave_out_what_every_record_shares():
    recs = _many()
    same = RS.same_keys(RS.filled_fields(recs))
    own = RS.own_rows(recs[0], same)
    assert [r["path"] for r in own] == [KOH, T0]


def test_a_record_with_nothing_of_its_own_has_no_own_rows():
    recs = [_rec("ZZ1", _row(FAC, "facility", "SSRL")), _rec("ZZ2", _row(FAC, "facility", "SSRL"))]
    assert RS.own_rows(recs[0], RS.same_keys(RS.filled_fields(recs))) == []


def test_a_method_said_once_names_the_record_it_is_quoted_from():
    how = "E0 of the merged curve; {n} kept scans' own E0s scatter by 0.{m} eV."
    recs = [_rec(f"ZZ{i}", measured=[{"what": "Edge position (E0)", "value": f"1100{i}.1 eV", "uncertainty": "± 0.06 eV",
                                       "how": how.format(n=10 + i, m=i)}]) for i in range(3)]
    [m] = RS.methods_once(recs)
    assert m == {"what": "Edge position (E0)", "how": how.format(n=10, m=0), "from": "ZZ0", "records": 3}


def test_a_doubt_on_a_value_travels_to_its_grouped_line():
    doubt = {"open": True, "text": "Worth a check: ZZ"}
    recs = [_rec("ZZ1", _row(FORM, "sample form", "film", doubt=doubt)), _rec("ZZ2", _row(FORM, "sample form", "film"))]
    [line] = RS.filled_fields(recs)["same"]
    assert line["values"][0]["doubts"] == ["Worth a check: ZZ"]


def test_page_data_carries_the_grouped_values_and_each_records_own_rows(pristine_bundle, tmp_path):
    import shutil

    from isaac_api.local_import import cli
    from isaac_api.local_import import records as R
    from isaac_api.local_import import review_page as RP

    bdir = tmp_path / "b"
    shutil.copytree(pristine_bundle, bdir)
    assert cli.main(["bundle", "group", str(bdir)]) == 0
    R.build_records(bdir)
    data = RP.page_data(bdir)
    assert data["filled"]["same"] or data["filled"]["differ"]
    shared = RS.same_keys(data["filled"])
    for rec in data["records"]:
        assert all((r["path"], str(r["value"])) not in shared for r in rec["own_rows"])
        assert len(rec["own_rows"]) + sum((r["path"], str(r["value"])) in shared for r in rec["rows"]) == len(rec["rows"])


def test_a_field_a_third_of_the_records_lack_stays_in_each_records_own_values():
    recs = [_rec("ZZ1", _row(FORM, "sample form", "film")), _rec("ZZ2", _row(FORM, "sample form", "film")),
            _rec("ZZ3", _row(FAC, "facility", "SSRL"))]
    out = RS.filled_fields(recs)
    [form] = [x for x in out["differ"] if x["path"] == FORM]
    assert form["values"][0]["records"] == 2
    assert [r["value"] for r in RS.own_rows(recs[0], RS.same_keys(out))] == ["film"]


def test_review_i3_a_value_only_some_records_carry_stays_in_their_own_values():
    recs = [_rec("ZZ1", _row(FORM, "sample form", "UNIQUE")), _rec("ZZ2", _row(FAC, "facility", "SSRL")),
            _rec("ZZ3", _row(FAC, "facility", "SSRL"))]
    out = RS.filled_fields(recs)
    assert [x["path"] for x in out["same"]] == [] and RS.own_rows(recs[0], RS.same_keys(out))[0]["value"] == "UNIQUE"
    # most records carry it and only a few do not: said once, naming the records without it
    many = [_rec(f"ZZ{i}", _row(FORM, "sample form", "film")) for i in range(8)] + [_rec("ZZ8", _row(FAC, "facility", "SSRL"))]
    out = RS.filled_fields(many)
    [form] = [x for x in out["same"] if x["path"] == FORM]
    assert form["missing"] == ["ZZ8"] and RS.own_rows(many[0], RS.same_keys(out)) == []


def test_review_m2_a_confirmed_note_is_kept_apart_from_an_open_one():
    recs = [_rec("ZZ1", _row(FORM, "sample form", "film", doubt={"open": False, "text": "Your answer, confirmed though ZZ"}))]
    [line] = RS.filled_fields(recs)["same"]
    assert line["values"][0]["doubts"] == [] and line["values"][0]["confirmed"] == ["Your answer, confirmed though ZZ"]
