"""The probe's rows taken out of a per-body longitude emission, line for line, with no new reading.

⭐ The source here is a small emission built through the fixture writer itself, with the sections and header members
the real one carries. Every refusal is planted into it, or into an extract already written, and must be refused: a
row from another section, a missing or short section, a source whose digest differs, and a one-bit change on either
side of the two equalities the extract carries.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import struct
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.dont_write_bytecode = True
_SPEC = importlib.util.spec_from_file_location("r3_cutover_probe_extract",
                                               ROOT / "generators" / "r3_cutover_probe_extract.py")
x = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = x
_SPEC.loader.exec_module(x)

from saakshi.fixture import FixtureContractError, Generator, Header, bits, write_jsonl, write_jsonl_lines  # noqa: E402

SOURCE_GENERATOR = Generator(repo="github.com/insculptor/Saakshi", script="generators/r3_cutover_grid.py",
                             commit="1" * 40)
EXTRACTOR = Generator(repo="github.com/insculptor/Saakshi", script=x.SCRIPT, commit="2" * 40)
LABEL = "out/earlier/r3-cutover-longitudes.jsonl"

CONFIGURATIONS = {
    "swiss_file": {"source": "swiss_file", "path_state": "data_files", "label": "the data-file request"},
    "moshier_files_absent": {"source": "moshier", "path_state": "empty_directory", "label": "the analytical one"},
}
CONTROL = {"moshier_files_present": {"source": "moshier", "path_state": "data_files", "label": "the control"}}
BODIES = ("sun", "moon")
WORDS = (((), 256), (("true_position",), 272), (("no_aberration",), 1280))
GRID = ("c00000", "c00001", "c00002", "c00003")
INDICES = (0, 3)
PROBE = ("c00000", "c00003")
GOLDEN = "g00"

WHOLE = ("flag_semantics_swiss_file", "flag_semantics_moshier_files_absent", "control_moshier_files_present")
AT_PROBE = ("swiss_file", "moshier_files_absent")
SECTIONS = ("time_conversion", "golden_time_argument", "swiss_file", "moshier_files_absent",
            "flag_semantics_swiss_file", "flag_semantics_moshier_files_absent", "control_moshier_files_present")


def _values(source: str, epoch: str, body: str, word: int) -> list[float]:
    """A reading that depends on the source, the instant, the body and the word, and on nothing else."""
    base = 10.0 * (1 + int(epoch[1:])) + 3.0 * BODIES.index(body) + word / 997 + (0.25 if source == "moshier" else 0)
    return [base + k / 7 for k in range(6)]


def _reading(section: str, source: str, epoch: str, body: str, word: int, switches=None) -> dict:
    values = _values(source, epoch, body, word)
    row = {"section": section, "epoch_id": epoch, "body": body, "requested_word": word, "returned_word": word,
           "values": values, "values_bits": [bits(v) for v in values]}
    if switches is not None:
        row["switches"] = list(switches)
        if switches:
            default = _values(source, epoch, body, WORDS[0][1])
            diff = [a - b for a, b in zip(values, default)]
            row["difference_from_default"] = diff
            row["difference_from_default_bits"] = [bits(v) for v in diff]
    return row


def _rows() -> list[dict]:
    rows = [{"section": "time_conversion", "epoch_id": e, "index": i} for i, e in enumerate(GRID)]
    rows.append({"section": "golden_time_argument", "epoch_id": GOLDEN, "golden": "an instant"})
    for name, config in CONFIGURATIONS.items():
        rows += [_reading(name, config["source"], e, b, WORDS[0][1]) for e in (*GRID, GOLDEN) for b in BODIES]
    for name, config in CONFIGURATIONS.items():
        rows += [_reading(f"flag_semantics_{name}", config["source"], e, b, w, s)
                 for e in PROBE for b in BODIES for s, w in WORDS]
    for name, config in CONTROL.items():
        rows += [_reading(f"control_{name}", config["source"], e, b, WORDS[0][1]) for e in PROBE for b in BODIES]
    return rows


def _header(rows: list[dict], summary_override=None, request_change=None) -> Header:
    counts = {s: sum(1 for r in rows if r["section"] == s) for s in SECTIONS}
    header = Header(
        fixture_kind="numeric_pin", reference="R3", generator=SOURCE_GENERATOR, generated="2026-11-25",
        title="an earlier emission",
        oracle={"implementation": "a library", "reading": "one call in a fresh child",
                "ephemeris_basis": {s: {"label": s} for s in SECTIONS[2:]}},
        request={"configurations": CONFIGURATIONS, "control": CONTROL,
                 "bodies": [{"body": b, "body_number": i} for i, b in enumerate(BODIES)],
                 "probe": {"instants": len(INDICES), "rule": "two ends", "indices": list(INDICES),
                           "words": [{"switches": list(s), "word": w} for s, w in WORDS]},
                 "regenerate": "generators/r3_cutover_grid.py --out <dir>"},
        classification={s: {"class": "reference_only"} for s in SECTIONS},
        budget_row="an-earlier-row",
        row_schema={"section": " | ".join(SECTIONS), "values": "display"},
        summary={"rows_by_section": summary_override or counts},
        notes=["an earlier emission"],
    )
    if request_change is not None:
        header.request = request_change(json.loads(json.dumps(header.request)))
    return header


def _source(tmp_path: Path, *, drop=None, change=None, summary_override=None, request_change=None
            ) -> tuple[Path, str]:
    rows = _rows()
    if drop is not None:
        rows = [r for r in rows if not drop(r)]
    if change is not None:
        rows = [change(r) for r in rows]
    path = tmp_path / "source" / "r3-cutover-longitudes.jsonl"
    write_jsonl(path, _header(rows, summary_override, request_change), rows, declared_sections=list(SECTIONS))
    return path, hashlib.sha256(path.read_bytes()).hexdigest()


def _extract(tmp_path: Path, source: Path, digest: str, name: str = "first") -> Path:
    out = tmp_path / name / "r3-cutover-probe-rows.jsonl"
    x.extract(source, digest, out, source_label=LABEL, budget_row="a-placeholder-row", generator=EXTRACTOR,
              generated="2026-12-06")
    return out


def _lines(path: Path) -> list[str]:
    return path.read_text(encoding="utf-8").splitlines(keepends=True)


def _flip(value: float) -> float:
    """The double one unit in the last place away: its lowest bit changed."""
    (n,) = struct.unpack("<Q", struct.pack("<d", value))
    return struct.unpack("<d", struct.pack("<Q", n ^ 1))[0]


def _planted(line: str) -> str:
    """The same row with one bit of its first reading changed, its displayed value kept in step with its bits."""
    row = json.loads(line)
    assert json.dumps(row, ensure_ascii=True) + "\n" == line, "the plant would re-render more than the one value"
    row["values"][0] = _flip(row["values"][0])
    row["values_bits"][0] = bits(row["values"][0])
    return json.dumps(row, ensure_ascii=True) + "\n"


def _is(section: str, epoch: str | None = None, switches=None):
    def match(row: dict) -> bool:
        return (row["section"] == section and (epoch is None or row["epoch_id"] == epoch)
                and (switches is None or row.get("switches") == list(switches)))
    return match


# --------------------------------------------------------------------------------------
# What is taken
# --------------------------------------------------------------------------------------


def test_the_probe_and_control_rows_and_the_grid_rows_at_the_probe_instants_are_taken_line_for_line(tmp_path):
    source, digest = _source(tmp_path)
    out = _extract(tmp_path, source, digest)
    expected = [line for line in _lines(source)[1:]
                if (r := json.loads(line))["section"] in WHOLE
                or (r["section"] in AT_PROBE and r["epoch_id"] in PROBE)]
    assert _lines(out)[1:] == expected
    counts = {s: sum(1 for line in expected if json.loads(line)["section"] == s) for s in (*AT_PROBE, *WHOLE)}
    assert counts == {"swiss_file": 4, "moshier_files_absent": 4, "flag_semantics_swiss_file": 12,
                      "flag_semantics_moshier_files_absent": 12, "control_moshier_files_present": 4}


def test_the_header_keeps_the_sources_oracle_and_request_and_adds_the_source_and_the_selection(tmp_path):
    source, digest = _source(tmp_path)
    out = _extract(tmp_path, source, digest)
    source_line = _lines(source)[0]
    original, header = json.loads(source_line), json.loads(_lines(out)[0])
    assert header["fixture_kind"] == "numeric_pin" and header["reference"] == original["reference"]
    assert header["generator"] == EXTRACTOR.as_json()
    assert header["oracle"] == original["oracle"]
    assert json.dumps(header["oracle"], ensure_ascii=True) in source_line  # the same text, not just equal values
    for name, value in original["request"].items():
        assert header["request"][name] == value
    assert header["row_schema"] == original["row_schema"]
    extract = header["request"]["extract"]
    assert extract["source"] == {"path": LABEL, "bytes": source.stat().st_size, "sha256": digest,
                                 "lines": len(_lines(source)), "generator": original["generator"],
                                 "generated": original["generated"],
                                 "rows_by_section": original["summary"]["rows_by_section"]}
    assert extract["selection"] == x.SELECTION
    assert extract["epoch_ids"] == list(PROBE)
    assert list(header["classification"]) == [*AT_PROBE, *WHOLE]
    assert header["summary"]["rows_by_section"] == {"swiss_file": 4, "moshier_files_absent": 4,
                                                    "flag_semantics_swiss_file": 12,
                                                    "flag_semantics_moshier_files_absent": 12,
                                                    "control_moshier_files_present": 4}
    assert header["budget_row"] == "a-placeholder-row"


def test_the_two_equalities_are_re_proved_from_the_extract_alone(tmp_path):
    source, digest = _source(tmp_path)
    out = _extract(tmp_path, source, digest)
    report = x.verify(out)
    assert report["probe_default_equals_grid_reading"] == {"compared": 8, "equal": 8}
    assert report["control_equals_files_absent"] == {
        "compared": 4, "equal": 4, "pairs": {"control_moshier_files_present": "moshier_files_absent"}}
    assert report["summary"] == json.loads(_lines(out)[0])["summary"]


def test_two_runs_are_byte_identical(tmp_path):
    source, digest = _source(tmp_path)
    assert _extract(tmp_path, source, digest).read_bytes() == _extract(tmp_path, source, digest, "second").read_bytes()


# --------------------------------------------------------------------------------------
# What is refused
# --------------------------------------------------------------------------------------


def test_a_source_whose_digest_differs_is_refused_and_nothing_is_written(tmp_path):
    source, digest = _source(tmp_path)
    with pytest.raises(x.Refusal, match="digest"):
        _extract(tmp_path, source, "0" * 64)
    with source.open("ab") as fh:
        fh.write(b" ")
    with pytest.raises(x.Refusal, match="digest"):
        _extract(tmp_path, source, digest)
    assert not (tmp_path / "first").exists()


@pytest.mark.parametrize("drop, why", [
    (_is("control_moshier_files_present"), "missing"),
    (_is("flag_semantics_moshier_files_absent"), "missing"),
    (_is("flag_semantics_swiss_file", "c00003", ("no_aberration",)), "short"),
    (_is("control_moshier_files_present", "c00000"), "short"),
    (_is("swiss_file", "c00003"), "short"),
])
def test_a_missing_or_short_section_is_refused(tmp_path, drop, why):
    source, digest = _source(tmp_path, drop=drop)
    with pytest.raises(x.Refusal, match=why):
        _extract(tmp_path, source, digest)
    assert not (tmp_path / "first").exists()


@pytest.mark.parametrize("override", [
    lambda counts: {**counts, "swiss_file": counts["swiss_file"] + 1},
    lambda counts: {s: n for s, n in counts.items() if s != "time_conversion"},
])
def test_a_recount_that_differs_from_the_sources_own_count_is_refused(tmp_path, override):
    counts = {s: sum(1 for r in _rows() if r["section"] == s) for s in SECTIONS}
    source, digest = _source(tmp_path, summary_override=override(counts))
    with pytest.raises(x.Refusal, match="re-count"):
        _extract(tmp_path, source, digest)


@pytest.mark.parametrize("pick, why", [
    (lambda r: r["section"] == "time_conversion", "not one this selection takes"),
    (lambda r: r["section"] == "golden_time_argument", "not one this selection takes"),
    (lambda r: r["section"] == "swiss_file" and r["epoch_id"] == "c00001", "not one of the probe's instants"),
    (lambda r: r["section"] == "moshier_files_absent" and r["epoch_id"] == GOLDEN, "not one of the probe's instants"),
])
def test_a_row_from_another_section_is_refused(tmp_path, pick, why):
    source, digest = _source(tmp_path)
    out = _extract(tmp_path, source, digest)
    stray = next(line for line in _lines(source)[1:] if pick(json.loads(line)))
    lines = _lines(out)
    out.write_text("".join([*lines[:3], stray, *lines[3:]]), encoding="utf-8")
    with pytest.raises(x.Refusal, match=why):
        x.verify(out)


def test_a_row_taken_twice_is_refused(tmp_path):
    source, digest = _source(tmp_path)
    out = _extract(tmp_path, source, digest)
    lines = _lines(out)
    out.write_text("".join([*lines, lines[-1]]), encoding="utf-8")
    with pytest.raises(x.Refusal, match="twice"):
        x.verify(out)


@pytest.mark.parametrize("pick, equality", [
    (_is("swiss_file", "c00003"), "probe_default_equals_grid_reading"),
    (_is("flag_semantics_moshier_files_absent", "c00000", ()), "probe_default_equals_grid_reading"),
    (_is("control_moshier_files_present", "c00003"), "control_equals_files_absent"),
])
def test_a_one_bit_change_in_the_extract_breaks_its_equality(tmp_path, pick, equality):
    source, digest = _source(tmp_path)
    out = _extract(tmp_path, source, digest)
    lines = _lines(out)
    k = next(i for i, line in enumerate(lines) if i and pick(json.loads(line)))
    lines[k] = _planted(lines[k])
    out.write_text("".join(lines), encoding="utf-8")
    with pytest.raises(x.Refusal, match=equality):
        x.verify(out)


@pytest.mark.parametrize("pick, equality", [
    (_is("moshier_files_absent", "c00000"), "probe_default_equals_grid_reading|control_equals_files_absent"),
    (_is("flag_semantics_swiss_file", "c00003", ()), "probe_default_equals_grid_reading"),
    (_is("control_moshier_files_present", "c00000"), "control_equals_files_absent"),
])
def test_a_one_bit_change_in_the_source_is_refused_before_anything_is_written(tmp_path, pick, equality):
    def change(row: dict) -> dict:
        if pick(row) and row["body"] == "moon":
            row = {**row, "values": [_flip(row["values"][0]), *row["values"][1:]]}
            row["values_bits"] = [bits(v) for v in row["values"]]
        return row

    source, digest = _source(tmp_path, change=change)
    with pytest.raises(x.Refusal, match=equality):
        _extract(tmp_path, source, digest)
    assert not (tmp_path / "first").exists()


def test_a_header_whose_summary_differs_from_its_rows_is_refused(tmp_path):
    source, digest = _source(tmp_path)
    out = _extract(tmp_path, source, digest)
    lines = _lines(out)
    header = json.loads(lines[0])
    header["summary"]["probe_default_equals_grid_reading"]["compared"] += 1
    out.write_text("".join([json.dumps(header, ensure_ascii=True) + "\n", *lines[1:]]), encoding="utf-8")
    with pytest.raises(x.Refusal, match="summary"):
        x.verify(out)


def _with(change):
    def plant(line: str) -> str:
        row = json.loads(line)
        change(row)
        return json.dumps(row, ensure_ascii=True) + "\n"
    return plant


@pytest.mark.parametrize("pick, plant, why", [
    (_is("swiss_file", "c00000"), _with(lambda r: r.update(body="mars")), "not one of the request's bodies"),
    (_is("flag_semantics_swiss_file", "c00000", ("no_aberration",)),
     _with(lambda r: r.update(switches=["no_deflection"])), "not one of the probe's combinations"),
    (_is("control_moshier_files_present", "c00000"), _with(lambda r: r.update(switches=[])), "carries switches"),
    (_is("swiss_file", "c00003"), _with(lambda r: r.update(values_bits=[])), "no values_bits"),
])
def test_a_row_the_request_does_not_describe_is_refused(tmp_path, pick, plant, why):
    source, digest = _source(tmp_path)
    out = _extract(tmp_path, source, digest)
    lines = _lines(out)
    k = next(i for i, line in enumerate(lines) if i and pick(json.loads(line)))
    lines[k] = plant(lines[k])
    out.write_text("".join(lines), encoding="utf-8")
    with pytest.raises(x.Refusal, match=why):
        x.verify(out)


def _no_default(request: dict) -> dict:
    request["probe"]["words"] = request["probe"]["words"][1:]
    return request


def _control_unpaired(request: dict) -> dict:
    request["control"]["moshier_files_present"]["source"] = "another"
    return request


@pytest.mark.parametrize("request_change, why", [
    (_no_default, "one default"),
    (_control_unpaired, "which 0 configurations ask"),
    (lambda r: {k: v for k, v in r.items() if k != "probe"}, "does not state the probe"),
])
def test_a_request_that_does_not_state_one_selection_is_refused(tmp_path, request_change, why):
    source, digest = _source(tmp_path, request_change=request_change)
    with pytest.raises(x.Refusal, match=why):
        _extract(tmp_path, source, digest)
    assert not (tmp_path / "first").exists()


def test_a_header_member_that_would_not_be_carried_as_its_own_text_is_refused(tmp_path):
    source, _ = _source(tmp_path)
    lines = _lines(source)
    spelled = lines[0].replace('"implementation": "a library"', '"implementation": "a library", "step": 1.50')
    assert spelled != lines[0]
    source.write_text("".join([spelled, *lines[1:]]), encoding="utf-8")
    with pytest.raises(x.Refusal, match="own text"):
        _extract(tmp_path, source, hashlib.sha256(source.read_bytes()).hexdigest())


def test_an_extract_whose_classification_is_not_the_selections_sections_is_refused(tmp_path):
    source, digest = _source(tmp_path)
    out = _extract(tmp_path, source, digest)
    lines = _lines(out)
    header = json.loads(lines[0])
    header["classification"]["time_conversion"] = {"class": "reference_only"}
    out.write_text("".join([json.dumps(header, ensure_ascii=True) + "\n", *lines[1:]]), encoding="utf-8")
    with pytest.raises(x.Refusal, match="classification"):
        x.verify(out)


# --------------------------------------------------------------------------------------
# The writer's raw-line path
# --------------------------------------------------------------------------------------


def _one_section_header() -> Header:
    return Header(fixture_kind="numeric_pin", reference="R3", generator=EXTRACTOR, generated="2026-12-06",
                  oracle={"implementation": "a library"}, request={"a": 1},
                  classification={"a": {"class": "reference_only"}}, budget_row="a-placeholder-row")


def test_a_line_is_written_as_given_even_where_the_writer_would_render_it_otherwise(tmp_path):
    path = tmp_path / "lines.jsonl"
    given = ['{"record":"row","section":"a","n":1.50}\n', '{"record": "row",  "section": "a"}\n']
    assert write_jsonl_lines(path, _one_section_header(), given) == 2
    assert _lines(path)[1:] == given


@pytest.mark.parametrize("line, why", [
    ('{"record": "header", "section": "a"}\n', "not a row"),
    ('{"record": "row", "section": "a"}', "one newline"),
    ('{"record": "row", "section": "a"}\n\n', "one newline"),
    ('[1, 2]\n', "not a row"),
    ('{"record": "row", "section"\n', "not JSON"),
    ('{"record": "row", "section": "b"}\n', "classification"),
    ('{"record": "row", "section": "a", "v": 1.5, "v_bits": "0000000000000000"}\n', "different numbers"),
])
def test_a_line_the_writer_would_refuse_as_a_row_is_refused_and_leaves_no_file(tmp_path, line, why):
    path = tmp_path / "lines.jsonl"
    with pytest.raises(FixtureContractError, match=why):
        write_jsonl_lines(path, _one_section_header(), ['{"record": "row", "section": "a"}\n', line])
    assert not path.exists()
