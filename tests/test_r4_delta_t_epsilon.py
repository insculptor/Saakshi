"""Printed Delta T error estimates: the transcription and its refusals.

⭐ No network and no copy of the publisher's page: a synthetic page carries the same markup shapes
(heading table, value table in a scrolling wrapper, three column groups, character references).
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.dont_write_bytecode = True


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


g = _load("r4_delta_t_epsilon", ROOT / "generators" / "r4_delta_t_epsilon.py")
IDENTITY = g.Generator(repo="github.com/insculptor/Saakshi", script=g.SCRIPT, commit="0" * 40)

HEAD = ('<table class="DTTableHead">\n <TR><TH colspan="9">{title}</TH></TR>\n'
        ' <TR><TD colspan="9">{heading}</TD></TR>\n'
        ' <TR>' + "<TD>Year</TD><TD>{dt}</TD><TD>&epsilon;</TD>" * 3 + '</TR>\n</TABLE>\n')
SENTENCE = ("<p>The spline that has been fitted to the observations has been evaluated every year from 1800 to 1950.\n"
            "  &Delta;T is given to the nearest 0.1 seconds from 1800 to 1850 and to 0.01 seconds to 1950.</p>")


def cell(year: int, dt: str = "+9.0", eps: str = "&plusmn;0.1") -> str:
    return f'<TD class="rb">   +{year}.0</TD><TD>   {dt}</TD><TD> {eps}</TD>'


def page(*, rows: int = 3, title: str = "&Delta;T (s) : +1800 to +1950",
         heading: str = "Error estimate &epsilon; (seconds)", dt_head: str = "&Delta;T", wrapper: str = '<div class="scroll"> ',
         table_class: str = "DTTable", sentence: str = SENTENCE, edit=None, extra: str = "") -> str:
    body_rows = []
    for r in range(rows):
        cells = [cell(1800 + r, "&minus;1.2" if r == 1 else "+18.4"), cell(1850 + r, "+9.32"),
                 cell(1900 + r, "+0.62", "&plusmn;0.05")]
        if edit:
            cells = edit(r, cells)
        body_rows.append("<TR>" + "".join(cells) + "</TR>")
    return ("<html><body>" + sentence + extra + HEAD.format(title=title, heading=heading, dt=dt_head) + wrapper
            + f'<TABLE class="{table_class}">\n' + "\n".join(body_rows) + "\n</TABLE></div></body></html>")


def test_transcribes_every_printed_cell_as_text():
    rows = g.transcribe(page(), section="edition_2020")
    assert len(rows) == 9
    first, minus = rows[0], rows[3]
    assert (first["table_row"], first["column"], first["year"], first["delta_t"], first["epsilon"]) == (
        1, 1, "+1800.0", "+18.4", "±0.1")
    assert first["cell_source"] == ["   +1800.0", "   +18.4", " &plusmn;0.1"]
    assert minus["delta_t"] == "−1.2"
    assert [r["column"] for r in rows[:3]] == [1, 2, 3]
    assert all(isinstance(r[k], str) for r in rows for k in ("year", "delta_t", "epsilon"))


def test_the_2016_class_is_accepted_and_another_is_refused():
    assert len(g.transcribe(page(table_class="sDTTable"), section="edition_2016")) == 9
    with pytest.raises(g.Refusal, match="no value table"):
        g.transcribe(page(table_class="XTable"), section="x")


@pytest.mark.parametrize("kwargs, match", [
    ({"title": "&Delta;T (s) : +1600 to +1800"}, "heads 0 tables"),
    ({"extra": HEAD.format(title="&Delta;T (s) : +1800 to +1950", heading="x", dt="x")}, "heads 2 tables"),
    ({"heading": "Error estimate &epsilon; (ms)"}, "estimate's heading"),
    ({"dt_head": "lod"}, "column heads"),
    ({"wrapper": "<p>between</p>"}, "no value table"),
    ({"sentence": "<p>other words</p>"}, "not found once"),
    ({"sentence": SENTENCE + SENTENCE}, "not found once"),
    ({"rows": 0}, "no rows"),
])
def test_page_shape_refusals(kwargs, match):
    with pytest.raises(g.Refusal, match=match):
        g.transcribe(page(**kwargs), section="x")


@pytest.mark.parametrize("edit, match", [
    (lambda r, c: c[:2] + [c[2][:-len("</TD>")].rsplit("<TD>", 1)[0]] if r == 1 else c, "not nine data cells"),
    (lambda r, c: [c[0].replace("&plusmn;0.1", "0.1")] + c[1:] if r == 0 else c, "epsilon"),
    (lambda r, c: [c[0].replace("+1800.0", "1800")] + c[1:] if r == 0 else c, "year"),
    (lambda r, c: [c[0].replace("+18.4", "18.4")] + c[1:] if r == 0 else c, "delta_t"),
    (lambda r, c: [c[0].replace("+18.4", "<b>+18.4</b>")] + c[1:] if r == 0 else c, "markup"),
    (lambda r, c: [cell(1810)] + c[1:] if r == 2 else c, "advance by one year"),
    (lambda r, c: [c[0].replace("<TD>   +18.4</TD>", "<TH>   +18.4</TH>")] + c[1:] if r == 0 else c, "nine data"),
])
def test_cell_refusals(edit, match):
    with pytest.raises(g.Refusal, match=match):
        g.transcribe(page(edit=edit), section="x")


def test_statement_words_are_counted_over_the_text():
    counts = g.statement_counts(page(extra="<p>one Sigma, a &sigma; and a standard deviation</p>"))
    assert counts["sigma"] == 1 and counts["σ"] == 1 and counts["standard deviation"] == 1
    assert counts["interpolat"] == 0


def _edition(tmp_path: Path, text: str) -> dict:
    data = text.encode("utf-8")
    sha = hashlib.sha256(data).hexdigest()
    path = tmp_path / g.CACHE_SUBDIRECTORY / f"{sha}.html"
    path.parent.mkdir(parents=True)
    path.write_bytes(data)
    return {"url": "http://example.invalid/", "sha256": sha}


def test_cache_read_holds_the_pin(tmp_path):
    edition = _edition(tmp_path, page())
    text, record = g.read(edition, cache=tmp_path, from_cache=True)
    assert text == page() and record["resource_sha256"] == edition["sha256"]
    (tmp_path / g.CACHE_SUBDIRECTORY / f"{edition['sha256']}.html").write_bytes(b"changed")
    with pytest.raises(g.Refusal, match="is not the pinned"):
        g.read(edition, cache=tmp_path, from_cache=True)
    with pytest.raises(g.Refusal, match="no kept copy"):
        g.read({**edition, "sha256": "0" * 64}, cache=tmp_path, from_cache=True)


def test_the_run_writes_both_files_reproducibly_and_refuses_to_overwrite(tmp_path, monkeypatch):
    editions = []
    for e in g.EDITIONS:
        data = page(table_class="sDTTable" if e["section"] == "edition_2016" else "DTTable").encode("utf-8")
        editions.append({**e, "sha256": hashlib.sha256(data).hexdigest()})
        target = tmp_path / "cache" / g.CACHE_SUBDIRECTORY / f"{editions[-1]['sha256']}.html"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    monkeypatch.setattr(g, "EDITIONS", tuple(editions))
    monkeypatch.setattr(g, "generator_for", lambda script: IDENTITY)
    digests = []
    for run in ("first", "again"):
        out = tmp_path / run
        assert g.main(["--out", str(out), "--cache", str(tmp_path / "cache"), "--from-cache"]) == 0
        lines = (out / g.VALUES_PATH).read_text(encoding="utf-8").splitlines()
        header, rows = json.loads(lines[0]), [json.loads(x) for x in lines[1:]]
        assert header["fixture_kind"] == "numeric_pin" and header["reference"] == "R4"
        assert "budget_row" not in header or header["budget_row"] is None
        assert set(header["classification"]) == {"edition_2020", "edition_2016"}
        assert len(rows) == 18 and rows[0]["epsilon"] == "\u00b10.1"
        record = [json.loads(x) for x in (out / g.ACQUISITION_PATH).read_text(encoding="utf-8").splitlines()]
        assert record[0]["oracle"]["retrieval_kind"] == "cache_read"
        assert [r["section"] for r in record[1:]] == ["edition_2020", "edition_2016"]
        digests.append(hashlib.sha256((out / g.VALUES_PATH).read_bytes()).hexdigest())
    assert digests[0] == digests[1]
    with pytest.raises(g.Refusal, match="never overwritten"):
        g.main(["--out", str(tmp_path / "first"), "--cache", str(tmp_path / "cache"), "--from-cache"])
