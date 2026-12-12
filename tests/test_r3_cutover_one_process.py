"""The survey's sequence replayed in one process: the sequence held call for call, words refused by name, matches.

⭐ Red first: a replay child that makes one call more, a tropical reading whose word is not the requested one, a
sidereal reading answered by another source, a match child that makes another call — each refused. The end-to-end
half replays a two-instant grid on the pinned data files and matches it against lone readings made the same way.
"""

from __future__ import annotations

import copy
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
_SPEC = importlib.util.spec_from_file_location("r3_cutover_one_process", ROOT / "generators" / "r3_cutover_one_process.py")
o = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = o
_SPEC.loader.exec_module(o)

from saakshi import swiss  # noqa: E402
from saakshi.fixture import Generator, bits  # noqa: E402

from test_per_body import EPHE, _pinned_files_or_skip  # noqa: E402

IDENTITY = Generator(repo="github.com/insculptor/Saakshi", script=o.SCRIPT, commit="0" * 40)
INSTANTS = [dt.datetime(1850, 3, 1, 5, 0, 7, tzinfo=dt.timezone.utc),
            dt.datetime(2101, 1, 2, 23, 59, 1, tzinfo=dt.timezone.utc)]
TIDAL = [-25.8, -25.936]


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _conversions(path: str):
    swe.set_ephe_path(path)
    out = []
    for t in [o.CONTROL_INSTANT, *INSTANTS]:
        tt, ut = swe.utc_to_jd(t.year, t.month, t.day, t.hour, t.minute, float(t.second), swe.GREG_CAL)
        out.append((bits(tt), bits(ut)))
    return out


@pytest.fixture(scope="module")
def replayed(tmp_path_factory):
    _pinned_files_or_skip()
    path = str(EPHE.resolve())
    conv = _conversions(path)
    spec = o.replay_spec(INSTANTS, path)
    declared, tags = o.declared_replay(spec, conv[0][1], [c[1] for c in conv[1:]])
    work = str(tmp_path_factory.mktemp("work"))
    result = o._run(o._REPLAY_CHILD, spec, work_dir=work, timeout=600)
    return {"spec": spec, "declared": declared, "tags": tags, "result": result, "work": work, "path": path,
            "conv": conv}


def test_the_replay_makes_exactly_the_surveys_sequence(replayed):
    readings = o.held_replay(replayed["result"], replayed["declared"], replayed["tags"])
    assert len(readings) == len(INSTANTS) * 12 * 2
    # 2 setup + control (3) + per instant 3 + 12 x 2 + 4, and 12 x 2 sidereal at the instant 0
    assert len(replayed["declared"]) == 2 + 3 + len(INSTANTS) * (3 + 24 + 4) + 24
    assert {r["returned"] for (_i, _b, f), r in readings.items() if f == o.S} == {o.TROP | o.S}


def test_a_replay_with_one_call_more_is_refused(replayed):
    planted = o._REPLAY_CHILD.replace("swe.set_sid_mode(*spec[\"sidereal\"])\nTROP",
                                      "swe.set_sid_mode(*spec[\"sidereal\"])\nswe.get_ayanamsa_ut(2451545.0)\nTROP")
    assert planted != o._REPLAY_CHILD
    result = o._run(planted, replayed["spec"], work_dir=replayed["work"], timeout=600)
    with pytest.raises(o.Refusal, match="made .* calls, the survey's sequence"):
        o.held_replay(result, replayed["declared"], replayed["tags"])


def test_a_tropical_reading_with_another_word_is_refused_by_name(replayed):
    result = copy.deepcopy(replayed["result"])
    k = next(i for i, t in enumerate(replayed["tags"]) if t and t[1] == "moon" and t[2] == o.S)
    result["calls"][k]["result"][2] = o.TROP | o.M
    with pytest.raises(swiss.EphemerisSubstitution, match=r"moon at c00000.*requested swiss_file, answered by moshier"):
        o.held_replay(result, replayed["declared"], replayed["tags"])


def test_a_sidereal_reading_answered_by_another_source_is_refused(replayed):
    result = copy.deepcopy(replayed["result"])
    k = next(i for i, c in enumerate(replayed["declared"]) if c["function"] == "calc_ut" and c["args"][2] == o.SID | o.S)
    result["calls"][k]["result"][2] = o.SID | o.M
    with pytest.raises(swiss.EphemerisSubstitution, match="requested swiss_file, answered by moshier"):
        o.held_replay(result, replayed["declared"], replayed["tags"])


def test_a_match_child_reads_each_value_given_and_is_held(replayed):
    spec = o.match_spec(replayed["path"], replayed["conv"][1][1], swe.MOON, o.TROP | o.S, TIDAL)
    res = o.run_match_child(spec, work_dir=replayed["work"])
    assert [swiss.value_of_bits(r["tidal_bits"]) for r in res] == TIDAL
    assert res[0]["delta_t_days_bits"] != res[1]["delta_t_days_bits"]  # 1850: the two values give two offsets
    planted = o._MATCH_CHILD.replace("swe.set_sid_mode(*spec[\"sidereal\"])\nut",
                                     "swe.set_sid_mode(*spec[\"sidereal\"])\nswe.deltat(2451545.0)\nut")
    assert planted != o._MATCH_CHILD
    with pytest.raises(o.Refusal, match="match child's calls"):
        o.run_match_child(spec, work_dir=replayed["work"], source=planted)


def test_matched_names_the_values_whose_bits_are_the_targets():
    target = {"lon_bits": "a", "speed_bits": "b"}
    res = [{"lon_bits": "a", "speed_bits": "c"}, {"lon_bits": "a", "speed_bits": "b"}]
    assert o.matched(target, res, TIDAL) == [-25.936]


def test_two_instants_end_to_end(replayed, tmp_path, monkeypatch):
    monkeypatch.setattr(o.grid_rule, "cutover_grid", lambda: list(INSTANTS))
    monkeypatch.setattr(o, "generator_for", lambda script: IDENTITY)
    conv = replayed["conv"][1:]
    report = tmp_path / "report.json"
    report.write_text(json.dumps({"grid": {"n_epochs": 2, "first": INSTANTS[0].isoformat(),
                                           "last": INSTANTS[1].isoformat(), "rule": "-"},
                                  "tropical_longitude_delta": {n: {"max_abs": 0.0, "p99_abs": 0.0, "median_abs": 0.0}
                                                               for n in o.ut_rule.SURVEY_NAMES}}), encoding="utf-8")
    tt_rows = [{"record": "row", "section": "time_conversion", "epoch_id": f"c{i:05d}", "index": i,
                "civil_utc": t.isoformat(), "utc_to_jd_data_files_bits": list(c), "jd_tt_passed_bits": c[0]}
               for i, (t, c) in enumerate(zip(INSTANTS, conv))]
    # The lone readings, made as the lone emission makes them: one fresh child per row.
    lone = [{"record": "header"}]
    for config, flag in (("swiss_file", o.S), ("moshier_files_present", o.M)):
        for i, c in enumerate(conv):
            off = o.ut_rule.run_child({"path": replayed["path"], "sidereal": o.ut_rule.SIDEREAL_CALL,
                                       "jd_ut_bits": c[1], "body": None, "source_flag": flag}, work_dir=replayed["work"])
            lone.append({"record": "row", "section": f"offset_{config}", "index": i,
                         "delta_t_days_bits": off["delta_t_bits"]})
            for b, name in o.BODIES:
                r = o.ut_rule.run_child({"path": replayed["path"], "sidereal": o.ut_rule.SIDEREAL_CALL,
                                         "jd_ut_bits": c[1], "body": b, "source_flag": flag, "word": o.TROP | flag},
                                        work_dir=replayed["work"])
                lone.append({"record": "row", "section": f"ut_{config}", "epoch_id": f"c{i:05d}", "index": i,
                             "body": name, "requested_word": o.TROP | flag, "returned_word": r["returned"],
                             "values_bits": r["values_bits"], "jd_ut_bits": c[1]})
    printed = {"source": "test", "figures": {n: ["0.000", "0.000", "0.000"] for _b, n in o.BODIES}}
    files = {}
    for name, content in (("tt", tt_rows), ("lone", lone)):
        p = tmp_path / f"{name}.jsonl"
        p.write_text("".join(json.dumps(r) + "\n" for r in content), encoding="utf-8")
        files[name] = p
    pr = tmp_path / "printed.json"
    pr.write_text(json.dumps(printed), encoding="utf-8")
    out = tmp_path / "out"
    code = o.main(["--ephe-path", str(EPHE), "--survey-report", str(report), "--survey-report-sha256", _digest(report),
                   "--tt-rows", str(files["tt"]), "--tt-rows-sha256", _digest(files["tt"]),
                   "--readings", str(files["lone"]), "--readings-sha256", _digest(files["lone"]),
                   "--printed", str(pr), "--printed-sha256", _digest(pr), "--tidal", "-25.8", "--tidal", "-25.936",
                   "--budget-row", "placeholder", "--out", str(out), "--workers", "4"])
    assert code == 0
    rows = [json.loads(x) for x in (out / o.OUT_PATH).read_text(encoding="utf-8").splitlines()]
    assert sum(1 for r in rows[1:] if r["section"] == "one_process") == 48
    assert sum(1 for r in rows[1:] if r["section"] == "reproduction") == 12
    assert all(r["matching_tidal_values"] is not None for r in rows[1:] if r["section"] == "tidal_match")
