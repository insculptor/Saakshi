"""Greenwich sidereal time in two sections: the pairs, the IAU library's driver, the ephemeris library's children.

⭐ The refusals run anywhere, against stand-in drivers and stand-in children. The end-to-end halves run only where a
build of the pinned distribution is named (``R7_SOFA_BUILD``, ``R7_SOFA_SOURCE``), or where the binding and the
pinned data files are present.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import math
import os
import stat
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.dont_write_bytecode = True


def _load(name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "generators" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


gen = _load("sidereal_time_sections")

from saakshi.fixture import bits  # noqa: E402

TT = [[bits(2396753.5), bits(1.5e-9)], [bits(2451545.0), bits(-3.0e-9)], [bits(2506351.5), bits(-5.0e-9)]]
#: Three section pairs and 144 dated ones: the exchange control's positions, scaled to them.
POSITIONS = (0, 1, 2, 3, 146)


@pytest.fixture(autouse=True)
def _positions(monkeypatch):
    monkeypatch.setattr(gen, "EXCHANGED_POSITIONS", POSITIONS)


def _section_file(tmp_path: Path, rows: list[dict] | None = None, section: str = "a") -> tuple[Path, str]:
    if rows is None:
        rows = [{"record": "row", "section": section, "tt_parts": [gen.value_of(p) for p in tt], "tt_parts_bits": tt}
                for tt in TT]
        rows.append({"record": "row", "section": "other", "tt_parts": [1.0, 0.0],
                     "tt_parts_bits": [bits(1.0), bits(0.0)]})
    path = tmp_path / "instants.jsonl"
    header = {"record": "header", "reference": "R7", "generator": {"repo": "r", "script": "s", "commit": "c"}}
    path.write_text("".join(json.dumps(x) + "\n" for x in [header, *rows]))
    return path, hashlib.sha256(path.read_bytes()).hexdigest()


# --------------------------------------------------------------------------------------
# The pairs
# --------------------------------------------------------------------------------------


def test_the_section_s_tt_parts_are_taken_by_their_bits_in_order(tmp_path):
    path, digest = _section_file(tmp_path)
    got, source = gen.section_tt(path, digest, "a")
    assert got == TT
    assert source["rows"] == 3 and source["file_sha256"] == digest and source["section"] == "a"


def test_the_section_file_is_refused_on_its_digest_a_pattern_a_repeat_or_no_row(tmp_path):
    path, digest = _section_file(tmp_path)
    with pytest.raises(gen.Refusal, match="sha256"):
        gen.section_tt(path, "0" * 64, "a")
    with pytest.raises(gen.Refusal, match="no row"):
        gen.section_tt(path, digest, "absent")
    wrong = [{"record": "row", "section": "a", "tt_parts": [2451545.0, 1e-9], "tt_parts_bits": TT[1]}]
    with pytest.raises(gen.Refusal, match="different numbers"):
        gen.section_tt(*_section_file(tmp_path, wrong), "a")
    one = {"record": "row", "section": "a", "tt_parts": [gen.value_of(p) for p in TT[0]], "tt_parts_bits": TT[0]}
    twice = [one, one]
    with pytest.raises(gen.Refusal, match="second row"):
        gen.section_tt(*_section_file(tmp_path, twice), "a")


def test_ut1_is_the_tt_day_part_and_the_fraction_less_0_0008_in_one_subtraction():
    pairs = gen.plan_pairs(TT)
    assert len(pairs) == len(TT) + len(gen.DAY_DATES) * gen.STEPS_PER_DAY
    for pair, tt in zip(pairs, TT):
        assert pair["tt_bits"] == tt and pair["origin"] == "section"
        assert pair["ut1_bits"] == [tt[0], bits(gen.value_of(tt[1]) - 0.0008)]
    assert [p["pair_id"] for p in pairs[:3]] == ["s000", "s001", "s002"]
    day = [p for p in pairs if p["origin"] == "day"]
    assert day[0]["pair_id"] == "d19000601_0000" and day[-1]["pair_id"] == "d21000601_2330"
    assert gen.value_of(day[0]["tt_bits"][0]) == 2415171.5  # 1900-06-01 0h
    assert {gen.value_of(p["tt_bits"][0]) for p in day} == {2415171.5, 2451544.5, 2488220.5}
    assert [gen.value_of(p["tt_bits"][1]) for p in day[:3]] == [0.0, 1 / 48, 2 / 48]
    assert day[0]["ut1_bits"][1] == bits(-0.0008)


def test_the_library_s_argument_is_the_ut1_parts_added_once():
    pair = gen.plan_pairs(TT)[1]
    assert gen.jd_ut_of(pair) == 2451545.0 + (-3.0e-9 - 0.0008)
    assert gen.jd_tt_of(pair) == 2451545.0 + -3.0e-9


def test_the_circle_takes_the_short_way():
    assert gen.circular_degrees(0.1, 359.9) == pytest.approx(0.2)
    assert gen.circular_degrees(359.9, 0.1) == pytest.approx(-0.2)
    assert gen.circular_degrees(180.0, 0.0) == 180.0


# --------------------------------------------------------------------------------------
# The IAU library's driver, stood in for
# --------------------------------------------------------------------------------------


def _answer(arguments: list[str], **over: float) -> str:
    values = {"apparent_sidereal_time": 1.0, "earth_rotation_angle": 1.01, "mean_sidereal_time": 1.0001,
              "equation_of_the_equinoxes": -1e-4, **over}
    return "T " + " ".join([*arguments, *(bits(values[n]) for n in gen.R7_SECTIONS)])


def _fake_driver(tmp_path: Path, lines: list[str]) -> Path:
    path = tmp_path / "driver"
    path.write_text("#!/bin/sh\ncat >/dev/null\n" + "".join(f"echo '{line}'\n" for line in lines))
    path.chmod(path.stat().st_mode | stat.S_IEXEC)
    return path


def test_the_driver_is_held_to_its_version_line_its_arguments_and_its_count(tmp_path):
    pairs = gen.plan_pairs(TT)[:2]
    arguments = [gen.in_order(p) for p in pairs]
    good = [gen.DRIVER_VERSION_LINE, *(_answer(a) for a in arguments)]
    assert len(gen.run_driver(_fake_driver(tmp_path, good), arguments)) == 2
    for lines, match in ((["V other 1", *good[1:]], "stopped"), ([good[0], good[2], good[1]], "other arguments"),
                         (good[:2], "answers for"), ([*good, good[1]], "answers for"),
                         ([good[0], _answer(arguments[0], apparent_sidereal_time=math.nan), good[2]], "finite")):
        with pytest.raises(gen.Refusal, match=match):
            gen.run_driver(_fake_driver(tmp_path, lines), arguments)


def test_the_rows_carry_both_scales_as_bits_and_one_value_per_routine():
    pairs = gen.plan_pairs(TT)
    answers = [dict(zip(gen.R7_FIELDS, _answer(gen.in_order(p)).split()[1:])) for p in pairs]
    rows = gen.r7_rows(pairs, answers)
    assert len(rows) == 4 * len(pairs)
    assert {r["section"] for r in rows} == set(gen.R7_SECTIONS)
    row = rows[0]
    assert row["ut1_parts_bits"] == pairs[0]["ut1_bits"] and row["tt_parts_bits"] == pairs[0]["tt_bits"]
    assert row["value_bits"] == [bits(1.0)]


def test_the_exchange_control_writes_nothing_outside_its_range():
    pairs = gen.plan_pairs(TT)
    straight = [dict(zip(gen.R7_FIELDS, _answer(gen.in_order(pairs[k])).split()[1:])) for k in gen.EXCHANGED_POSITIONS]
    near = 1.0 + math.radians(0.3)
    swapped = [dict(zip(gen.R7_FIELDS, _answer(gen.exchanged(pairs[k]), apparent_sidereal_time=near).split()[1:]))
               for k in gen.EXCHANGED_POSITIONS]
    rows = gen.r7_exchange_rows(pairs, straight, swapped)
    assert [r["pair_id"] for r in rows] == [pairs[k]["pair_id"] for k in gen.EXCHANGED_POSITIONS]
    assert rows[0]["arguments_given_bits"] == [*pairs[0]["tt_bits"], *pairs[0]["ut1_bits"]]
    assert rows[0]["apparent_sidereal_time_difference_degrees"] == pytest.approx(0.3)
    unmoved = [dict(zip(gen.R7_FIELDS, _answer(gen.exchanged(pairs[k])).split()[1:])) for k in gen.EXCHANGED_POSITIONS]
    with pytest.raises(gen.Refusal, match="outside"):
        gen.r7_exchange_rows(pairs, straight, unmoved)


# --------------------------------------------------------------------------------------
# The ephemeris library's children, stood in for
# --------------------------------------------------------------------------------------


class FakeChild:
    """Answers each sidtime call with a number of its argument; a stated change makes one kind of child differ."""

    def __init__(self, *, warm_shift: float = 0.0, fresh: bool = True, extra_call: bool = False):
        self.warm_shift, self.fresh, self.extra_call = warm_shift, fresh, extra_call
        self.count = 0

    def __call__(self, spec, work_dir):
        self.count += 1
        calls = [{"function": "set_ephe_path", "args": [{"text": spec["path"]}]}, *spec["calls"]]
        if self.extra_call:
            calls.append({"function": "set_sid_mode", "args": [{"integer": 1}]})
        shift = self.warm_shift if len(spec["calls"]) > 2 else 0.0
        returned = []
        for call in spec["calls"]:
            if call["function"] == "sidtime":
                jd = gen.value_of(call["args"][0]["bits"])
                returned.append({"bits": bits(math.fmod(jd * 24.0, 24.0) + shift)})
            else:
                returned.append({"sequence": [{"sequence": [{"bits": bits(0.0)}] * 6}, {"integer": 4}]})
        return {"nonce": f"{id(spec)}-{self.count}", "fresh_interpreter": self.fresh, "calls": calls,
                "returned": returned}


def _earlier(tmp_path: Path) -> tuple[Path, str]:
    jd = 2451545.0
    rows = [{"record": "row", "call": {"function": "sidtime", "args": [{"bits": bits(jd), "number": jd}]},
             "condition": c, "instant_id": "i0", "values": [v], "values_bits": [bits(v)]}
            for c, v in (("files_absent", 0.0), ("files_present", 1.0))]
    rows.append({"record": "row", "call": {"function": "calc_ut", "args": []}, "condition": "files_absent"})
    path = tmp_path / "earlier.jsonl"
    header = {"record": "header", "generator": {"repo": "r", "script": "s", "commit": "c"}, "generated": "2026-01-01",
              "oracle": {"library_version": "x"}}
    path.write_text("".join(json.dumps(x) + "\n" for x in [header, *rows]))
    return path, hashlib.sha256(path.read_bytes()).hexdigest()


def test_the_earlier_record_s_sidtime_readings_are_taken_by_digest(tmp_path):
    path, digest = _earlier(tmp_path)
    rows, source = gen.earlier_readings(path, digest)
    assert [r["condition"] for r in rows] == ["files_absent", "files_present"]
    assert source["readings"] == 2 and source["file_library_version"] == "x"
    with pytest.raises(gen.Refusal, match="sha256"):
        gen.earlier_readings(path, "0" * 64)


def _measure(tmp_path, child, pairs=None):
    pairs = pairs or gen.plan_pairs(TT)
    earlier, _ = gen.earlier_readings(*_earlier(tmp_path))
    paths = {"empty_directory": "E", "data_files": "D"}
    return pairs, earlier, gen.measure_library(pairs, earlier, paths=paths,
                                               readers=gen.Readers(str(tmp_path), 3, child))


def test_every_control_is_read_and_set_beside_the_section_s_reading(tmp_path):
    pairs, earlier, measured = _measure(tmp_path, FakeChild())
    rows = gen.r3_rows(pairs, measured)
    assert len(rows) == 2 * len(pairs)
    controls = gen.r3_control_rows(pairs, earlier, measured)
    by = {}
    for r in controls:
        by.setdefault(r["section"], []).append(r)
    assert {k: len(v) for k, v in by.items()} == {"warm": 2 * len(pairs), "permuted": 2 * len(pairs),
                                                  "after_unrelated_call": 2 * len(pairs), "exchanged": 10,
                                                  "earlier_record": 2}
    assert all(r["same_bits_as_section"] for s in ("warm", "permuted", "after_unrelated_call") for r in by[s])
    assert sorted(r["read_at_position"] for r in by["permuted"][::2]) == list(range(len(pairs)))
    assert [r["same_bits_as_earlier"] for r in by["earlier_record"]] == [True, False]
    for r in by["exchanged"]:
        assert 0.2 <= abs(r["difference_degrees"]) <= 0.4


def test_a_warm_run_that_moves_is_recorded_not_refused(tmp_path):
    pairs, earlier, measured = _measure(tmp_path, FakeChild(warm_shift=1e-12))
    controls = gen.r3_control_rows(pairs, earlier, measured)
    warm = [r for r in controls if r["section"] in ("warm", "permuted")]
    assert warm and not any(r["same_bits_as_section"] for r in warm)


def test_a_child_not_fresh_or_making_an_undeclared_call_is_refused(tmp_path):
    with pytest.raises(gen.Refusal, match="loaded before"):
        _measure(tmp_path, FakeChild(fresh=False))
    with pytest.raises(gen.Refusal, match="calls were"):
        _measure(tmp_path, FakeChild(extra_call=True))
    with pytest.raises(gen.Refusal, match="0 children"):
        gen.Readers(str(tmp_path), 0, FakeChild())


def test_the_permutation_is_the_seed_s_and_a_permutation():
    order = gen.permutation(651)
    assert sorted(order) == list(range(651)) and order != list(range(651))
    assert order == gen.permutation(651)


def test_the_pins_are_those_of_the_generators_that_already_read_these_libraries():
    r7 = _load("r7_frame_of_date")
    assert (gen.RELEASE, gen.TARBALL_SHA256, gen.LICENCE_SHA256, gen.TERMS_PAGE_SHA256, gen.DRIVER_CFLAGS) == (
        r7.RELEASE, r7.TARBALL_SHA256, r7.LICENCE_SHA256, r7.TERMS_PAGE_SHA256, r7.DRIVER_CFLAGS)
    grid = _load("convention_grid")
    assert (gen.BINDING_PIN, gen.LIBRARY_PIN, gen.DATA_FILES) == (grid.BINDING_PIN, grid.LIBRARY_PIN, grid.DATA_FILES)
    assert all(grid.CONSTANTS[n] == v for n, v in gen.CONSTANTS.items())
    assert [c[:2] for c in gen.CONDITIONS] == [c[:2] for c in grid.CONDITIONS]


# --------------------------------------------------------------------------------------
# End to end, where the libraries are present
# --------------------------------------------------------------------------------------


@pytest.fixture
def named_build():
    build, source = os.environ.get("R7_SOFA_BUILD"), os.environ.get("R7_SOFA_SOURCE")
    if not (build and source and Path(build, "build-record.json").is_file()):
        pytest.skip("no build of the pinned distribution is named (R7_SOFA_BUILD, R7_SOFA_SOURCE)")
    return Path(build), Path(source)


def test_the_real_driver_answers_every_pair_twice_alike_and_the_exchange_moves(named_build, tmp_path):
    build, source = named_build
    gen.read_build(build, source)
    binary, driver = gen.build_driver(build, source, tmp_path)
    pairs = gen.plan_pairs(TT)
    first = gen.run_driver(binary, [gen.in_order(p) for p in pairs])
    assert first == gen.run_driver(binary, [gen.in_order(p) for p in pairs])
    for a in first:
        for name in ("apparent_sidereal_time", "earth_rotation_angle", "mean_sidereal_time"):
            assert 0.0 <= gen.value_of(a[name]) < 2 * math.pi
    swapped = gen.run_driver(binary, [gen.exchanged(pairs[k]) for k in POSITIONS])
    rows = gen.r7_exchange_rows(pairs, [first[k] for k in POSITIONS], swapped)
    assert all(0.2 <= abs(r["apparent_sidereal_time_difference_degrees"]) <= 0.4 for r in rows)
    assert driver["binary_sha256"] == hashlib.sha256(binary.read_bytes()).hexdigest()


swe_present = importlib.util.find_spec("swisseph") is not None
EPHE = ROOT / "cache" / "ephe"


@pytest.mark.skipif(not (swe_present and EPHE.is_dir()), reason="needs the binding and the pinned data files")
def test_real_fresh_children_read_sidtime_and_the_controls(tmp_path, monkeypatch):
    gen.require_binding()
    gen.require_data_directory(EPHE)
    (tmp_path / "empty").mkdir()
    (tmp_path / "work").mkdir()
    pairs = gen.plan_pairs(TT)[:3] + gen.plan_pairs(TT)[-2:]
    monkeypatch.setattr(gen, "EXCHANGED_POSITIONS", (0, 1, 2, 3, 4))
    earlier, _ = gen.earlier_readings(*_earlier(tmp_path))
    paths = {"empty_directory": str(tmp_path / "empty"), "data_files": str(EPHE.resolve())}
    real = gen.Readers(str(tmp_path / "work"), 4, gen.run_child)
    measured = gen.measure_library(pairs, earlier, paths=paths, readers=real)
    rows = gen.r3_rows(pairs, measured)
    controls = gen.r3_control_rows(pairs, earlier, measured)
    assert len(rows) == 2 * len(pairs)
    assert all(0.0 <= r["values"][0] < 24.0 for r in rows)
    assert len([r for r in controls if r["section"] == "exchanged"]) == 10
    same = [r["same_bits_as_section"] for r in controls if "same_bits_as_section" in r]
    assert len(same) == 3 * 2 * len(pairs)
    gen.require_empty(tmp_path / "empty", "empty directory")
    gen.require_empty(tmp_path / "work", "work directory")
