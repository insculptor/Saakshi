"""The cutover grid through the universal-time entry point: words refused by name, the identity and its floor.

⭐ Red first: a returned word other than the requested one is refused, naming both sources, at reading and again
when the readings are decomposed; an offset swapped between the two requests leaves a residual above the floor;
a recomputation that misses a printed figure stops. The end-to-end half reads a three-instant grid through real
fresh children on the pinned data files and decomposes it against a TT file made the same way.
"""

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
sys.path.insert(0, str(ROOT / "generators"))
_SPEC = importlib.util.spec_from_file_location("r3_cutover_ut", ROOT / "generators" / "r3_cutover_ut.py")
u = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = u
_SPEC.loader.exec_module(u)

from saakshi import swiss  # noqa: E402
from saakshi.fixture import Generator, bits  # noqa: E402

from test_per_body import EPHE, _pinned_files_or_skip  # noqa: E402

IDENTITY = Generator(repo="github.com/insculptor/Saakshi", script=u.SCRIPT, commit="0" * 40)
FILE_WORD = swe.FLG_SPEED | swe.FLG_SWIEPH
ANALYTICAL_WORD = swe.FLG_SPEED | swe.FLG_MOSEPH
BODY_NAMES = [n for _b, n in u.BODIES]


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _write_lines(path: Path, rows) -> str:
    path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    return _digest(path)


# --------------------------------------------------------------------------------------
# The returned word, refused by name
# --------------------------------------------------------------------------------------


def test_a_returned_word_other_than_the_requested_one_is_refused_naming_both_sources():
    with pytest.raises(swiss.EphemerisSubstitution, match=r"moon.*asked word 258 \(swiss_file\).*returned word 260 "
                                                          r"\(moshier\)"):
        u.assert_word(FILE_WORD, ANALYTICAL_WORD, label="calc_ut", where="ut_swiss_file/c00000/moon")
    u.assert_word(FILE_WORD, FILE_WORD, label="calc_ut", where="x")


def _reading_row(config, index, body, *, word, returned=None, returned_at_tt=None, lon=10.0, speed=1.0,
                 ut=2400000.5, dt_days=1e-4):
    vb = [bits(lon), bits(0.0), bits(1.0), bits(speed), bits(0.0), bits(0.0)]
    return {"record": "row", "section": f"ut_{config}", "epoch_id": f"c{index:05d}", "index": index, "body": body,
            "requested_word": word, "returned_word": word if returned is None else returned,
            "returned_word_at_implied_tt": word if returned_at_tt is None else returned_at_tt,
            "values_bits": vb, "values_at_implied_tt_bits": vb, "jd_ut_bits": bits(ut),
            "delta_t_days_bits": bits(dt_days), "jd_tt_implied_bits": bits(ut + dt_days)}


@pytest.mark.parametrize("field", ["returned", "returned_at_tt"])
def test_a_planted_wrong_flag_in_the_readings_is_refused_at_decomposition_by_name(tmp_path, field):
    rows = [{"record": "header"}, _reading_row("swiss_file", 0, "sun", word=FILE_WORD),
            _reading_row("swiss_file", 1, "moon", word=FILE_WORD, **{field: ANALYTICAL_WORD})]
    path = tmp_path / "readings.jsonl"
    digest = _write_lines(path, rows)
    with pytest.raises(swiss.EphemerisSubstitution, match=r"ut_swiss_file/c00001/moon.*\(swiss_file\).*\(moshier\)"):
        u.load_readings(path, digest)


def test_a_reading_whose_word_asks_the_other_source_is_refused(tmp_path):
    rows = [_reading_row("moshier_files_absent", 0, "sun", word=FILE_WORD)]
    path = tmp_path / "readings.jsonl"
    digest = _write_lines(path, rows)
    with pytest.raises(swiss.EphemerisSubstitution, match="does not ask moshier"):
        u.load_readings(path, digest)


def test_inputs_are_read_by_digest_only(tmp_path):
    path = tmp_path / "readings.jsonl"
    _write_lines(path, [])
    with pytest.raises(u.Refusal, match="the readings's sha256 is"):
        u.load_readings(path, "0" * 64)


# --------------------------------------------------------------------------------------
# The identity and its floor (synthetic longitudes, linear in time)
# --------------------------------------------------------------------------------------


def _synthetic(dt_file, dt_analytical, *, swap=False):
    """Longitudes L_f(t) = a_f + v_f (t - t_ref); calc_ut reads each at UT + its own offset; the TT file at T0."""
    t_ref, ut, t0 = 2400000.5, 2400000.5, 2400000.5 + 1e-4
    a = {"swiss_file": 100.0, "moshier_files_absent": 100.0 + 1e-6}
    v = {"swiss_file": 13.0, "moshier_files_absent": 13.0 + 5e-7}
    offsets = {"swiss_file": dt_file, "moshier_files_absent": dt_analytical}
    readings, tt = {}, {}
    times = [{"jd_ut_bits": bits(ut), "jd_tt_bits": bits(t0)}]
    for config in u.TT_PAIR:
        lon_ut = a[config] + v[config] * (ut + offsets[config] - t_ref)
        recorded = offsets[{"swiss_file": "moshier_files_absent", "moshier_files_absent": "swiss_file"}[config]] \
            if swap else offsets[config]
        for body in BODY_NAMES:
            readings[(config, 0, body)] = {"lon": lon_ut, "speed": v[config], "jd_ut_bits": bits(ut),
                                           "delta_t": recorded}
            tt[(config, 0, body)] = {"lon": a[config] + v[config] * (t0 - t_ref), "speed": v[config],
                                     "jd_tt_bits": bits(t0)}
    return readings, tt, times


def test_the_identity_closes_inside_the_floor_when_each_side_is_read_at_its_own_offset():
    terms = u.decompose_rows(*_synthetic(1.0e-4, 1.0e-4 + 1.5e-6))
    moon = terms["moon"]
    assert abs(moon["offset_term"][0]) > 0.05  # ~0.07 arcsec: 1.5e-6 day at 13 degree/day
    assert abs(moon["residual"][0]) <= moon["floor"][0]
    assert abs(moon["residual_both_speeds"][0]) <= moon["floor"][0]


def test_a_planted_offset_swap_leaves_the_residual_above_the_floor():
    terms = u.decompose_rows(*_synthetic(1.0e-4, 1.0e-4 + 1.5e-6, swap=True))
    moon = terms["moon"]
    assert abs(moon["residual"][0]) > 1000 * moon["floor"][0]
    assert abs(moon["residual_both_speeds"][0]) > 1000 * moon["floor"][0]
    assert abs(moon["residual"][0]) == pytest.approx(2 * abs(moon["offset_term"][0]), rel=1e-3)


def test_a_reading_at_another_ut_than_the_tt_files_is_refused():
    readings, tt, times = _synthetic(1e-4, 1e-4)
    readings[("swiss_file", 0, "sun")]["jd_ut_bits"] = bits(2400000.0)
    with pytest.raises(u.Refusal, match="a reading's UT is not the TT emission's"):
        u.decompose_rows(readings, tt, times)


# --------------------------------------------------------------------------------------
# The survey's statistics, its rounding
# --------------------------------------------------------------------------------------


def test_the_surveys_percentile_and_fold_are_its_own():
    assert u.pct([0.0, 1.0, 2.0, 3.0], 0.99) == pytest.approx(2.97)
    assert u.wrap180(359.0 - 1.0) == -2.0
    assert u.wrap180(180.0) == -180.0
    assert u.stats([-3.0, 1.0, 2.0]) == {"max": 3.0, "p99": pytest.approx(2.98), "median": 2.0}


@pytest.mark.parametrize("value, printed, expected", [(0.10858859953941646, "0.109", "0.109"),
                                                      (0.0004868493192589085, "0.0005", "0.0005"),
                                                      (0.0, "0.0000", "0.0000"), (2.9154653, "2.916", "2.915")])
def test_a_figure_is_rounded_to_the_places_printed(value, printed, expected):
    assert u.to_printed(value, printed) == expected


# --------------------------------------------------------------------------------------
# End to end: three instants, real children
# --------------------------------------------------------------------------------------

INSTANTS = [dt.datetime(1850, 3, 1, 5, 0, 7, tzinfo=dt.timezone.utc),
            dt.datetime(1921, 7, 4, 13, 2, 9, tzinfo=dt.timezone.utc),
            dt.datetime(2101, 1, 2, 23, 59, 1, tzinfo=dt.timezone.utc)]


@pytest.fixture()
def tiny(monkeypatch, tmp_path):
    _pinned_files_or_skip()
    monkeypatch.setattr(u.grid_rule, "cutover_grid", lambda: list(INSTANTS))
    monkeypatch.setattr(u, "generator_for", lambda script: IDENTITY)
    report = tmp_path / "report.json"
    grid_block = {"n_epochs": 3, "first": INSTANTS[0].isoformat(), "last": INSTANTS[-1].isoformat(), "rule": "-"}
    report.write_text(json.dumps({"grid": grid_block, "tropical_longitude_delta": {
        n: {"max_abs": 0.0, "p99_abs": 0.0, "median_abs": 0.0} for n in u.SURVEY_NAMES}}), encoding="utf-8")
    # The TT file, made as the TT emission made it: utc_to_jd with the data files on the path; calc at its TT.
    swe.set_ephe_path(str(EPHE))
    rows = [{"record": "header"}]
    for i, t in enumerate(INSTANTS):
        tt_, ut = swe.utc_to_jd(t.year, t.month, t.day, t.hour, t.minute, float(t.second), swe.GREG_CAL)
        rows.append({"record": "row", "section": "time_conversion", "epoch_id": f"c{i:05d}", "index": i,
                     "civil_utc": t.isoformat(), "utc_to_jd_data_files_bits": [bits(tt_), bits(ut)],
                     "jd_tt_passed_bits": bits(tt_)})
    empty = tmp_path / "empty"
    empty.mkdir()
    for section, path, word in (("swiss_file", str(EPHE), FILE_WORD), ("moshier_files_absent", str(empty),
                                                                       ANALYTICAL_WORD)):
        swe.set_ephe_path(path)
        for i, row in enumerate([r for r in rows if r.get("section") == "time_conversion"]):
            for body, name in u.BODIES:
                values, returned = swe.calc(swiss.value_of_bits(row["jd_tt_passed_bits"]), body, word)
                rows.append({"record": "row", "section": section, "epoch_id": f"c{i:05d}", "body": name,
                             "requested_word": word, "returned_word": returned, "jd_tt_bits": row["jd_tt_passed_bits"],
                             "values_bits": [bits(float(v)) for v in values]})
    tt_path = tmp_path / "tt.jsonl"
    tt_digest = _write_lines(tt_path, rows)
    out = tmp_path / "out"
    common = ["--survey-report", str(report), "--survey-report-sha256", _digest(report), "--tt-rows", str(tt_path),
              "--tt-rows-sha256", tt_digest, "--budget-row", "placeholder", "--out", str(out)]
    return {"common": common, "out": out, "empty": empty, "tmp": tmp_path}


def _emit(tiny):
    return u.main(["emit", "--ephe-path", str(EPHE), "--empty-dir", str(tiny["empty"]), "--workers", "4",
                   *tiny["common"]])


def _printed(tiny, readings: Path, nudge: float = 0.0) -> list[str]:
    """Printed figures made from the readings themselves (the plumbing's test), one optionally nudged."""
    r, _o, _h = u.load_readings(readings, _digest(readings))
    figures = {}
    for _b, body in u.BODIES:
        s = u.stats([u.wrap180(r[("swiss_file", i, body)]["lon"] - r[("moshier_files_present", i, body)]["lon"])
                     * u.ARCSEC for i in range(len(INSTANTS))])
        figures[body] = [f"{s[k] + (nudge if body == 'moon' and k == 'max' else 0.0):.4f}" for k in u.STATISTICS]
    path = tiny["tmp"] / f"printed-{nudge}.json"
    path.write_text(json.dumps({"source": "test", "figures": figures}), encoding="utf-8")
    return ["--printed", str(path), "--printed-sha256", _digest(path)]


def test_three_instants_read_through_real_children_and_decomposed(tiny):
    assert _emit(tiny) == 0
    readings = tiny["out"] / u.READINGS_PATH
    lines = readings.read_text(encoding="utf-8").splitlines()
    header = json.loads(lines[0])
    rows = [json.loads(x) for x in lines[1:]]
    assert len(rows) == 3 * (3 * 12 + 3)
    assert {r["returned_word"] for r in rows if r["section"] == "ut_swiss_file"} == {FILE_WORD}
    assert {r["returned_word"] for r in rows if r["section"].startswith("ut_moshier")} == {ANALYTICAL_WORD}
    assert not any((tiny["empty"]).iterdir())
    assert header["summary"]["refused"]["count"] == 0
    code = u.main(["decompose", "--readings", str(readings), "--readings-sha256", _digest(readings),
                   *_printed(tiny, readings), *tiny["common"]])
    assert code in (0, 4)
    out = [json.loads(x) for x in (tiny["out"] / u.DECOMPOSITION_PATH).read_text(encoding="utf-8").splitlines()]
    assert {r["section"] for r in out[1:]} == {"reproduction", "decomposition", "offsets"}
    assert all(r["equals_printed"] for r in out[1:] if r["section"] == "reproduction" and r["pair"] == "survey_state")


def test_a_recomputation_that_misses_a_printed_figure_stops_and_writes_nothing(tiny):
    assert _emit(tiny) == 0
    readings = tiny["out"] / u.READINGS_PATH
    with pytest.raises(u.Refusal, match=r"STOP: the recomputation does not reproduce the printed figures for "
                                        r"\['moon'\]"):
        u.main(["decompose", "--readings", str(readings), "--readings-sha256", _digest(readings),
                *_printed(tiny, readings, nudge=0.001), *tiny["common"]])
    assert not (tiny["out"] / u.DECOMPOSITION_PATH).exists()


def test_a_child_that_makes_another_call_is_refused(tiny, monkeypatch):
    planted = u._UT_CHILD.replace("swe.set_sid_mode(*spec[\"sidereal\"])",
                                  "swe.set_sid_mode(*spec[\"sidereal\"])\nswe.get_ayanamsa_ut(2451545.0)")
    assert planted != u._UT_CHILD
    monkeypatch.setattr(u, "_UT_CHILD", planted)
    spec = {"path": str(EPHE), "sidereal": u.SIDEREAL_CALL, "jd_ut_bits": bits(2451545.0), "body": None,
            "source_flag": swe.FLG_SWIEPH}
    with pytest.raises(u.Refusal, match="calls were"):
        u.run_child(spec, work_dir=str(tiny["tmp"]))
