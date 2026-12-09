"""The true node through calc at word 258, a tolerance row's fixture, and its survey — refusals first, then real children."""

from __future__ import annotations

import datetime as dt
import hashlib
import importlib.util
import json
import sys
from pathlib import Path

import pytest

swe = pytest.importorskip(
    "swisseph",
    reason="this module calls the ephemeris library; it cannot run where it is not installed",
)

ROOT = Path(__file__).resolve().parents[1]
sys.dont_write_bytecode = True
_SPEC = importlib.util.spec_from_file_location("r3_true_node_calc", ROOT / "generators" / "r3_true_node_calc.py")
t = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = t
_SPEC.loader.exec_module(t)

from saakshi import swiss  # noqa: E402
from saakshi.fixture import Generator, bits  # noqa: E402

from test_per_body import EPHE, _pinned_files_or_skip  # noqa: E402

IDENTITY = Generator(repo="github.com/insculptor/Saakshi", script=t.SCRIPT, commit="0" * 40)

#: ⭐ The tree's (2.10.03, body 11) edge, located through calc_ut — its four ends as bits, as the record carries them.
EDGE = {"record": "row", "finding": "coverage_edge", "body": 11, "located_through": "calc_ut",
        "lower_edge_last_outside_jd_ut_bits": "4142257bc70face0", "lower_edge_first_inside_jd_ut_bits": "4142257bc70face1",
        "upper_edge_first_inside_jd_ut_bits": "4143d18c39c8b492", "upper_edge_last_outside_jd_ut_bits": "4143d18c39c8b493",
        "located_with_words": [2, 66]}
for _k in list(EDGE):
    if _k.endswith("_bits"):
        EDGE[_k[: -len("_bits")]] = swiss.value_of_bits(EDGE[_k])

G19_JDS = [2450014.5 + k / 16 for k in range(9)]


# ---- the constants -------------------------------------------------------------------


def test_the_word_is_the_data_file_request_with_the_speed_bit_and_the_band_is_a_hundredth_arcsecond():
    assert t.WORD == 258 and t.SPEED == 256 and t.LABEL_BITS == {"speed": 256}
    assert t.SURVEY_WORDS == {257, 258, 260}
    assert t.BAND_DEGREES == 2.777777777777778e-06 and t.UNIT == "degree"


def test_g19_is_the_nine_patterns_of_its_rule():
    t.g19_held()
    assert list(t.G19_JD_TDB_BITS) == [bits(jd) for jd in G19_JDS]


def test_a_g19_pattern_that_is_not_its_rule_is_refused(monkeypatch):
    monkeypatch.setattr(t, "G19_JD_TDB_BITS", (*t.G19_JD_TDB_BITS[:8], "4142b12f88000000"))
    with pytest.raises(t.Refusal, match="2450014.5"):
        t.g19_held()


# ---- the engine's TT -------------------------------------------------------------------


FUNCTION = "a_time_crate::tdb_to_tt"


def _engine_tt(tmp_path, jds, *, function=FUNCTION, skip=None, twice=None, fraction=1.0e-8):
    rows = [{"record": "header", "title": "engine TT", "produced_by": {"function": function}}]
    for jd in jds:
        if jd == skip:
            continue
        parts = [jd, fraction]
        rows.append({"record": "row", "jd_tdb": jd, "jd_tdb_bits": bits(jd), "tt_parts": parts,
                     "tt_parts_bits": [bits(p) for p in parts]})
        if jd == twice:
            rows.append(rows[-1])
    path = tmp_path / "engine-tt.jsonl"
    path.write_text("\n".join(json.dumps(r) for r in rows) + "\n")
    return path, hashlib.sha256(path.read_bytes()).hexdigest()


def _goldens(jds_by_reason):
    return [{"jd_tdb": jd, "jd_tdb_bits": bits(jd), "golden": reason, "civil_tdb": "label"}
            for reason, jds in jds_by_reason.items() for jd in jds]


def test_each_golden_is_read_at_the_sum_of_the_engines_two_parts(tmp_path):
    goldens = _goldens({"golden_1995_10_24": G19_JDS})
    path, sha = _engine_tt(tmp_path, G19_JDS)
    out, source = t.engine_time_arguments(goldens, path, sha, FUNCTION)
    assert all(g["jd_tt"] == g["jd_tdb"] + 1.0e-8 and g["jd_tt_bits"] == bits(g["jd_tt"]) for g in out)
    assert source["sha256"] == sha and "one IEEE-754 double addition" in source["rule"]


@pytest.mark.parametrize("change, match", [
    ({"function": "some_other::tdb_to_tt"}, "does not say"),
    ({"skip": G19_JDS[3]}, "no row for TDB"),
    ({"twice": G19_JDS[0]}, "two rows"),
])
def test_a_hand_off_that_is_not_the_engines_or_misses_an_instant_is_refused(tmp_path, change, match):
    path, sha = _engine_tt(tmp_path, G19_JDS, **change)
    with pytest.raises(t.Refusal, match=match):
        t.engine_time_arguments(_goldens({"golden_1995_10_24": G19_JDS}), path, sha, FUNCTION)


def test_a_hand_off_of_another_digest_is_refused(tmp_path):
    path, _ = _engine_tt(tmp_path, G19_JDS)
    with pytest.raises(t.Refusal, match="sha256"):
        t.engine_time_arguments([], path, "0" * 64, FUNCTION)


def test_g19s_nine_are_named_by_k_and_the_rest_by_their_reason(tmp_path):
    goldens = _goldens({"golden_1855": [2398584.5], "golden_1995_10_24": G19_JDS, "golden_2145": [2504505.5]})
    path, sha = _engine_tt(tmp_path, [g["jd_tdb"] for g in goldens])
    points = t.golden_points(t.engine_time_arguments(goldens, path, sha, FUNCTION)[0])
    assert [p["epoch_id"] for p in points] == ["golden_1855_0", *(f"g19_k{k}" for k in range(9)), "golden_2145_0"]


def test_fewer_than_nine_g19_instants_are_refused(tmp_path):
    goldens = _goldens({"golden_1995_10_24": G19_JDS[:8]})
    path, sha = _engine_tt(tmp_path, G19_JDS[:8])
    with pytest.raises(t.Refusal, match="8 of G19's nine"):
        t.golden_points(t.engine_time_arguments(goldens, path, sha, FUNCTION)[0])


# ---- the edge record -------------------------------------------------------------------

FILES = [{"dataset": n, "sha256": p.sha256} for n, p in sorted(swiss.EPHE_PINS.items())]


def _edge_record(tmp_path, edges, *, version=None, files=FILES):
    header = {"record": "header", "oracle": {"library_version": version or swe.version,
                                             "data_files": {"files": files}}}
    path = tmp_path / "edges.jsonl"
    path.write_text("\n".join(json.dumps(r) for r in [header, *edges]) + "\n")
    return path, hashlib.sha256(path.read_bytes()).hexdigest()


def test_the_edge_record_gives_its_one_body_11_edge_and_its_files(tmp_path):
    other = {**EDGE, "body": 10}
    path, sha = _edge_record(tmp_path, [other, EDGE])
    got = t.read_edge_record(path, sha)
    assert got["edge"] == EDGE and got["sha256"] == sha
    assert got["files"] == {(f["dataset"], f["sha256"]) for f in FILES}


@pytest.mark.parametrize("edges, version, match", [
    ([], None, "0 edges"),
    ([EDGE, EDGE], None, "2 edges"),
    ([EDGE], "2.09.03", "library"),
])
def test_an_edge_record_without_exactly_one_edge_or_of_another_version_is_refused(tmp_path, edges, version, match):
    path, sha = _edge_record(tmp_path, edges, version=version)
    with pytest.raises(t.Refusal, match=match):
        t.read_edge_record(path, sha)


def test_a_tt_instant_is_outside_the_ut_edge_only_beyond_a_day():
    lo, up = EDGE["lower_edge_last_outside_jd_ut"], EDGE["upper_edge_last_outside_jd_ut"]
    assert t.outside_by_more_than_a_day(lo - 1.5, EDGE) and t.outside_by_more_than_a_day(up + 1.5, EDGE)
    assert not t.outside_by_more_than_a_day(lo - 0.5, EDGE) and not t.outside_by_more_than_a_day(up + 1.0, EDGE)
    assert not t.outside_by_more_than_a_day(2451545.0, EDGE)


# ---- the survey's own refusals -----------------------------------------------------------


def _reading(condition, requested, returned, *, epoch_id="j2000", jd=2451545.0, source=None):
    names = {257: "jpl_file", 258: "swiss_file", 260: "moshier"}
    return {"finding": "returned_flag_by_body", "condition": condition, "ephemeris_requested": source or names[requested],
            "path_state": "empty_directory" if condition == "empty_directory" else "data_files",
            "entry_point": "calc", "body": 11, "epoch_id": epoch_id, "jd": jd, "jd_bits": bits(jd),
            "requested": requested, "nutation": "speed", "returned": returned, "call_history": "cold_process_per_row"}


def _good():
    return [_reading("empty_directory", 258, 260), _reading("no_jpl_file", 257, 258),
            _reading("outside_coverage", 258, 260, epoch_id="outside_1500", jd=2268915.0),
            _reading("outside_coverage", 258, 260, epoch_id="outside_3000", jd=2816790.0),
            _reading("analytical_request", 260, 260)]


def test_a_survey_that_reports_is_held():
    t.hold_survey(_good(), EDGE)
    row = t.calc_flag_reporting_row(_good())
    assert {k: row[k] for k in ("finding", "entry_point", "quantity_returned", "accepts_ephemeris_flag",
                                "reports_answering_ephemeris", "returns")} == {
        "finding": "flag_reporting", "entry_point": "calc", "quantity_returned": "a position",
        "accepts_ephemeris_flag": True, "reports_answering_ephemeris": True, "returns": "(values, returned_flag)"}
    assert row["returns_ephemeris_flag"] is True and "(258) returned 260" in row["evidence"]


def test_an_echo_under_a_fixed_condition_stops_the_survey():
    readings = _good()
    readings[0]["returned"] = 258
    with pytest.raises(t.Refusal, match="echoes"):
        t.hold_survey(readings, EDGE)


def test_a_survey_without_the_analytical_request_is_refused():
    with pytest.raises(t.Refusal, match="did not request"):
        t.hold_survey(_good()[:4], EDGE)


def test_a_word_with_another_speed_combination_is_refused():
    readings = _good()
    readings[1]["returned"] = 272
    with pytest.raises(t.Refusal, match="outside"):
        t.hold_survey(readings, EDGE)


def test_an_outside_reading_within_a_day_of_the_edge_is_refused():
    readings = _good()
    readings[2]["jd"] = EDGE["lower_edge_last_outside_jd_ut"] - 0.5
    with pytest.raises(t.Refusal, match="more than a day"):
        t.hold_survey(readings, EDGE)


# ---- the section's rows ------------------------------------------------------------------


def test_a_row_carries_one_value_the_tt_passed_and_the_returned_word():
    spec = {"jd_bits": bits(2451545.0), "word": 258}
    result = {"returned": 258, "values_bits": [bits(float(v)) for v in (123.5, 0, 0.002, 0, 0, 0)]}
    rows, refused = t.section_rows([{"epoch_id": "c00000"}], [result], [spec])
    assert refused == []
    assert rows == [{"section": "true_node", "epoch_id": "c00000", "body": 11,
                     "instant": {"scale": "tt", "jd": 2451545.0, "jd_bits": bits(2451545.0)}, "unit": "degree",
                     "values": [123.5], "values_bits": [bits(123.5)],
                     "source_assertion": {"kind": "reported", "answered": "swiss_file", "returned_flag": 258}}]


@pytest.mark.parametrize("returned", [260, 257, 274])
def test_a_substituted_or_unreadable_word_is_a_refused_row(returned):
    spec = {"jd_bits": bits(2451545.0), "word": 258}
    result = {"returned": returned, "values_bits": [bits(0.0)] * 6}
    rows, refused = t.section_rows([{"epoch_id": "c00000"}], [result], [spec])
    assert rows == [] and refused == [{"epoch_id": "c00000", "requested_word": 258, "returned_word": returned}]


# ---- real children -------------------------------------------------------------------------


@pytest.fixture
def tiny(monkeypatch, tmp_path):
    _pinned_files_or_skip()
    instants = [dt.datetime(1950, 1, 1, 0, 0, 0, tzinfo=dt.timezone.utc),
                dt.datetime(1995, 10, 24, 4, 32, 29, tzinfo=dt.timezone.utc),
                dt.datetime(2049, 6, 30, 12, 0, 0, tzinfo=dt.timezone.utc)]
    monkeypatch.setattr(t.grid, "cutover_grid", lambda: instants)
    monkeypatch.setattr(t, "generator_for", lambda script: IDENTITY)
    report = tmp_path / "report.json"
    report.write_text(json.dumps({"grid": {"n_epochs": 3, "first": instants[0].isoformat(),
                                           "last": instants[-1].isoformat()}}))
    entries = [{"jd_tdb": 2398584.5, "reasons": ["golden_1855"]},
               *({"jd_tdb": jd, "reasons": ["golden_1995_10_24"]} for jd in G19_JDS),
               {"jd_tdb": 2504505.5, "reasons": ["golden_2145", "dense_lattice"]},
               {"jd_tdb": 2451545.0, "reasons": ["dense_lattice"]}]
    for e in entries:
        e["jd_tdb_bits"] = bits(e["jd_tdb"])
        e["civil_tdb"] = "label"
    values = tmp_path / "values.jsonl"
    values.write_text(json.dumps({"record": "header", "request": {"instants": {"values": entries}}}) + "\n")
    engine, esha = _engine_tt(tmp_path, [e["jd_tdb"] for e in entries])
    edges, dsha = _edge_record(tmp_path, [EDGE])
    empty = tmp_path / "empty"
    empty.mkdir()
    sha = lambda p: hashlib.sha256(p.read_bytes()).hexdigest()  # noqa: E731
    args = ["--ephe-path", str(EPHE), "--empty-dir", str(empty), "--survey-report", str(report),
            "--survey-report-sha256", sha(report), "--grid-values", str(values), "--grid-values-sha256", sha(values),
            "--engine-tt", str(engine), "--engine-tt-sha256", esha, "--engine-tt-function", FUNCTION,
            "--edge-record", str(edges), "--edge-record-sha256", dsha, "--budget-row", "placeholder-row", "--workers", "4"]
    return args, tmp_path


def _lines(path):
    return [json.loads(line) for line in path.read_text().splitlines()]


def test_a_tiny_run_through_real_children_twice_byte_identical(tiny):
    args, tmp_path = tiny
    t.main([*args, "--out", str(tmp_path / "one")])
    t.main([*args, "--out", str(tmp_path / "two")])
    for rel in (t.VALUES_PATH, t.SURVEY_PATH):
        assert (tmp_path / "one" / rel).read_bytes() == (tmp_path / "two" / rel).read_bytes()
    lines = _lines(tmp_path / "one" / t.VALUES_PATH)
    header, rows = lines[0], lines[1:]
    assert header["budget_row"] == "placeholder-row"
    assert header["classification"] == {"true_node": {"class": "tolerance", "band": 2.777777777777778e-06,
                                                      "unit": "degree"}}
    basis = header["oracle"]["ephemeris_basis"]
    assert basis["sections"] == {"true_node": {"entry_point": "calc", "requested": "swiss_file",
                                               "returned": "swiss_file", "requested_word": 258}}
    assert {(f["dataset"], f["sha256"]) for f in basis["data_files"]["files"]} == {
        (f["dataset"], f["sha256"]) for f in FILES}
    assert header["oracle"]["data_files"]["directory_contents_verified"] is True
    assert header["oracle"]["data_files"]["underlying_ephemeris"].startswith("DE")
    assert len(rows) == 3 + 11
    assert header["request"]["g19"]["epoch_ids"] == [f"g19_k{k}" for k in range(9)]
    by_id = {r["epoch_id"]: r for r in rows}
    for k, jd in enumerate(G19_JDS):
        assert by_id[f"g19_k{k}"]["instant"]["jd_bits"] == bits(jd + 1.0e-8)
    for row in rows:
        assert row["body"] == 11 and row["instant"]["scale"] == "tt" and len(row["values"]) == 1
        assert row["source_assertion"]["kind"] == "reported" and row["source_assertion"]["returned_flag"] == 258
    survey = _lines(tmp_path / "one" / t.SURVEY_PATH)
    shead, srows = survey[0], survey[1:]
    assert shead["oracle"]["session"]["label_bits"] == {"speed": 256}
    assert shead["oracle"]["empty_directory"]["verified_empty"] is True
    assert header["oracle"]["survey"]["sha256"] == hashlib.sha256(
        (tmp_path / "one" / t.SURVEY_PATH).read_bytes()).hexdigest()
    assert [r["finding"] for r in srows] == ["flag_reporting"] + ["returned_flag_by_body"] * 5
    readings = srows[1:]
    assert {r["requested"] for r in readings} == {257, 258, 260}
    assert all(r["nutation"] == "speed" and r["entry_point"] == "calc" and r["body"] == 11 for r in readings)
    assert all(r["call_history"] == "cold_process_per_row" for r in readings)
    assert not any(r["finding"] == "coverage_edge" for r in srows)


def test_a_record_is_never_overwritten(tiny):
    args, tmp_path = tiny
    out = tmp_path / "one"
    (out / "swiss").mkdir(parents=True)
    (out / t.SURVEY_PATH).write_text("")
    with pytest.raises(t.Refusal, match="never overwritten"):
        t.main([*args, "--out", str(out)])


def test_pinned_files_other_than_the_edge_records_are_refused(tiny):
    args, tmp_path = tiny
    other = [{**f, "sha256": "f" * 64} if f["dataset"] == "seas_18.se1" else f for f in FILES]
    path, sha = _edge_record(tmp_path, [EDGE], files=other)
    i = args.index("--edge-record")
    args = [*args[:i], "--edge-record", str(path), "--edge-record-sha256", sha, *args[i + 4:]]
    with pytest.raises(t.Refusal, match="not the edge record's"):
        t.main([*args, "--out", str(tmp_path / "x")])
