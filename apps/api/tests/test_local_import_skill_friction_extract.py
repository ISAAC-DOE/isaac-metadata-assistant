"""Slice 5d, finding 6: the .docx extractor keeps a run's highlighting and font colour, and reads headers and footers.

A fresh session had to read ``document.xml`` by hand because the extractor dropped a colour key ("Quillfeather -
Blue"), green highlights that meant acid/base, and the page header. Now:

* a run's ``w:highlight`` / ``w:shd`` fill / ``w:color`` is kept in the text as ``«highlight:green»…«/highlight»``,
  ``«shading:#…»…«/shading»``, ``«colour:#0000FF blue»…«/colour»``; adjacent runs with the same marks are one span;
  auto / black colour and no fill give no marker;
* every ``word/header*.xml`` and ``word/footer*.xml`` is its own block (``[header 1]`` first and ``[footer 1]`` last
  in the text file), and a paragraph's number never moves because of them;
* the quote check compares a quote with the markers taken out, so a quote written WITHOUT them passes on its
  ``paragraph N`` locator, and a quote of a header passes on ``header 1``.

SYNTHETIC files only, built in ``tmp_path``; every name is invented.
"""

from __future__ import annotations

import json
import zipfile
from pathlib import Path

from isaac_api.local_import import extract as ex
from isaac_api.local_import import reading_check as RC

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


def _run(text: str, *, highlight: str | None = None, colour: str | None = None, fill: str | None = None) -> str:
    props = ""
    if highlight:
        props += f'<w:highlight w:val="{highlight}"/>'
    if fill:
        props += f'<w:shd w:val="clear" w:color="auto" w:fill="{fill}"/>'
    if colour:
        props += f'<w:color w:val="{colour}"/>'
    rpr = f"<w:rPr>{props}</w:rPr>" if props else ""
    return f'<w:r>{rpr}<w:t xml:space="preserve">{text}</w:t></w:r>'


def _part(tag: str, body: str) -> str:
    return f'<?xml version="1.0"?><w:{tag} xmlns:w="{W}">{body}</w:{tag}>'


BODY = (
    f"<w:p>{_run('Colour key: ')}{_run('Quillfeather - Blue', colour='0000FF')}</w:p>"  # paragraph 1
    "<w:p/>"  # paragraph 2: empty, left out of the text
    f"<w:p>{_run('ZZ1 in ')}{_run('0.1 M ', highlight='green')}{_run('ZzAcid', highlight='green')}"
    f"{_run(' then rinsed')}</w:p>"  # paragraph 3
    f"<w:p>{_run('plain ', colour='auto')}{_run('black', colour='000000')}{_run(' text', fill='FFFFFF')}</w:p>"  # 4
    f"<w:p>{_run('shaded note', fill='C6EFCE')}</w:p>"  # paragraph 5
)


def make_docx(path: Path) -> Path:
    document = f'<?xml version="1.0"?><w:document xmlns:w="{W}"><w:body>{BODY}</w:body></w:document>'
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", "<Types/>")
        zf.writestr("word/document.xml", document)
        zf.writestr("word/header1.xml", _part("hdr", f"<w:p>{_run('ZZ synthetic beamtime logbook, ')}"
                                                     f"{_run('Quillfeather group', highlight='yellow')}</w:p>"))
        zf.writestr("word/header2.xml", _part("hdr", f"<w:p>{_run('ZZ synthetic beamtime logbook, ')}"
                                                     f"{_run('Quillfeather group', highlight='yellow')}</w:p>"))
        zf.writestr("word/footer1.xml", _part("ftr", f"<w:p>{_run('Page footer: ZzTestCat project')}</w:p>"))
        zf.writestr("word/footnotes.xml", _part("footnotes", f"<w:footnote><w:p>{_run('a note')}</w:p></w:footnote>"))
    return path


def _extract(tmp_path: Path) -> tuple[dict, str]:
    src = tmp_path / "data"
    src.mkdir()
    doc = make_docx(src / "ZZ_logbook.docx")
    out = tmp_path / "out"
    manifest = ex.extract_source(doc, out, source_relative_path="ZZ_logbook.docx")
    text = (out / manifest["text_file"]).read_text(encoding="utf-8")
    return manifest, text


def test_highlighting_and_colour_are_kept_as_markers_and_adjacent_runs_merge(tmp_path):
    manifest, text = _extract(tmp_path)
    paras = {b["paragraph_index"]: b["text"] for b in manifest["blocks"] if b["type"] == "paragraph"}
    assert paras[0] == "Colour key: «colour:#0000FF blue»Quillfeather - Blue«/colour»"
    # the two green runs are ONE span; the plain runs around it carry no marker
    assert paras[2] == "ZZ1 in «highlight:green»0.1 M ZzAcid«/highlight» then rinsed"
    # auto and black colour and a white fill say nothing
    assert paras[3] == "plain black text"
    assert paras[4] == "«shading:#C6EFCE»shaded note«/shading»"
    assert "«colour:#0000FF blue»Quillfeather - Blue«/colour»" in text
    assert any("«highlight:" in n for n in manifest["notes"])
    assert ex.strip_marks(paras[2]) == "ZZ1 in 0.1 M ZzAcid then rinsed"


def test_headers_and_footers_are_read_and_paragraph_numbers_do_not_move(tmp_path):
    manifest, text = _extract(tmp_path)
    kinds = [b["type"] for b in manifest["blocks"]]
    # the body first, in document order (numbers unchanged); the parts after it
    assert [b["paragraph_index"] for b in manifest["blocks"] if b["type"] == "paragraph"] == [0, 2, 3, 4]
    assert kinds[-3:] == ["header", "header", "footer"]
    headers = [b for b in manifest["blocks"] if b["type"] == "header"]
    assert headers[0]["text"] == "ZZ synthetic beamtime logbook, «highlight:yellow»Quillfeather group«/highlight»"
    assert headers[1]["same_as"] == "header 1"
    assert manifest["counts"]["headers"] == 2 and manifest["counts"]["footers"] == 1
    lines = text.splitlines()
    assert lines[0] == "[header 1]" and "Quillfeather group" in lines[1]
    assert "[header 2] (the same text as header 1)" in lines
    assert lines.index("[footer 1]") > lines.index("plain black text")
    # footnotes are still not read, and counted
    assert manifest["truncation"].get("parts_not_read") == 1


def test_a_quote_written_without_the_markers_passes_its_paragraph_and_header_locators(tmp_path):
    src = tmp_path / "bt"
    src.mkdir()
    make_docx(src / "ZZ_logbook.docx")

    def finding(locator: str, quote: str) -> dict:
        return {"field_path": "context.electrochemistry.electrolyte", "value": "0.1 M ZzAcid",
                "applies_to": {"scope": "experiment"},
                "source": {"path": "ZZ_logbook.docx", "locator": locator}, "quote": quote,
                "strength": "stated", "reasoning": "synthetic"}

    results = RC.check_findings([
        finding("paragraph 3", "ZZ1 in 0.1 M ZzAcid then rinsed"),          # the document's own paragraph number
        finding("paragraph 2", "in 0.1 M ZzAcid"),                           # the text file's number (empty left out)
        finding("paragraph 1", "Colour key: Quillfeather - Blue"),
        finding("paragraph 3", "ZZ1 in «highlight:green»0.1 M ZzAcid«/highlight»"),  # copied with the markers: still checks
        finding("header 1", "synthetic beamtime logbook, Quillfeather group"),
        finding("footer 1", "Page footer: ZzTestCat project"),
        finding("paragraph 1", "ZZ1 in 0.1 M ZzAcid"),                      # the wrong paragraph: refused, says where
    ], src)
    assert [r["result"] for r in results] == [RC.PASS] * 6 + [RC.FAIL]
    assert "header 1" in results[4]["at"] and "footer 1" in results[5]["at"]
    assert "paragraph" in results[6]["reason"]
    json.dumps(results)  # plain JSON
