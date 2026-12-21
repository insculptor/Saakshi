"""The house sections: the plan and its counts, the mirror's pairing, the letter G's return, and the controls.

⭐ Almost all of this needs no ephemeris library: the children are stood in for by functions that answer each declared
call with a return of the entry point's shape. The last test reads a few calls through real children, fresh and warm,
wherever the binding and the pinned data files are present.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import sys
from collections import Counter
from pathlib import Path

import pytest

from saakshi.fixture import Generator, bits

ROOT = Path(__file__).resolve().parents[1]
sys.dont_write_bytecode = True
_spec = importlib.util.spec_from_file_location("house_sections", ROOT / "generators" / "house_sections.py")
gen = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = gen
_spec.loader.exec_module(gen)  # type: ignore[union-attr]
grid = gen.grid
GENERATOR = Generator(repo="r", script=gen.SCRIPT, commit="0" * 40)
CONDITION, _STATE, BIT = grid.CONDITIONS[0]
PATHS = {"empty_directory": "/e", "data_files": "/d"}
OBLIQUITIES = (23.4376, 23.4393)


def _f(x: float) -> dict:
    return {"number": x, "bits": bits(x)}


def _seq(*xs) -> dict:
    return {"sequence": list(xs)}


def answer(call: dict) -> dict:
    """One call's answer: a function of the call alone, so a warm child and a fresh one say the same."""
    args = call["args"]
    base = int(hashlib.sha256(json.dumps(call, sort_keys=True).encode()).hexdigest()[:6], 16) / 1e5
    if call["function"] == "calc_ut":
        if args[1]["integer"] == grid.C["ECL_NUT"]:
            values = [*OBLIQUITIES, 0.0, 0.0, 0.0, 0.0]
        else:
            values = [base + i for i in range(6)]
        return {"returned": _seq(_seq(*map(_f, values)), {"integer": args[2]["integer"]})}
    letter = next(a["letter"] for a in args if "letter" in a)
    latitude = args[1]["number"]
    if letter in "PKG" and abs(latitude) > 67.0:
        return {"library_error": f"swisseph.{call['function']}: error"}
    n = 36 if letter == "G" else 12
    return {"returned": _seq(_seq(*[_f(base + i) for i in range(n)]), _seq(*[_f(base + i) for i in range(8)]))}


class Fresh:
    """Stands in for ``grid.run_child``; ``tamper`` may rewrite a result."""

    def __init__(self, tamper=None):
        self.tamper = tamper

    def __call__(self, spec, work_dir):
        result = {"nonce": hashlib.sha256(repr((id(spec), json.dumps(spec))).encode()).hexdigest(),
                  "fresh_interpreter": True, "calls": grid.declared_calls(spec), **answer(spec["call"])}
        return self.tamper(spec, result) if self.tamper else result


class Many:
    """Stands in for ``run_many``."""

    def __init__(self, tamper=None):
        self.n, self.tamper, self.specs = 0, tamper, []

    def __call__(self, spec, work_dir):
        self.n += 1
        self.specs.append(spec)
        result = {"nonce": f"many{self.n}", "fresh_interpreter": True, "answers": [answer(c) for c in spec["calls"]],
                  "calls": [{"function": "set_ephe_path", "args": [{"text": spec["path"]}], "keywords": {}},
                            *spec["calls"]]}
        return self.tamper(spec, result) if self.tamper else result


def _inputs(condition=CONDITION, bit=BIT):
    items = gen.plan_inputs(condition, bit)
    readers = grid.Readers("w", 2, Fresh())
    return items, gen.measure(items, readers, PATHS)


def _earlier_file(tmp_path: Path, n: int = 60, move: int | None = None) -> tuple[Path, str]:
    """An earlier record of ``n`` sidereal-angle rows whose answers are :func:`answer`'s, but one if asked."""
    lines = [{"record": "header", "generator": {"repo": "r", "script": "s", "commit": "c"}, "generated": "d",
              "oracle": {"library_version": "v", "called_via": {"binding": "b"}}},
             {"record": "row", "form": "sidereal_time", "call": {"function": "sidtime"}}]
    for k in range(n):
        call = gen.Call("houses_armc", (float(k), 78.0 if k % 5 == 0 else 10.0, 23.0, b"P")).encoded()
        got = answer(call)
        row = {"record": "row", "section": "house_cusps", "form": "angle_obliquity_true", "condition": CONDITION,
               "house_system": "P", "instant_id": f"h{k}", "site": "s", "call": call}
        if "library_error" in got:
            row["library_error"] = got["library_error"]
        else:
            values = [x["number"] for part in got["returned"]["sequence"] for x in part["sequence"]]
            if move == k:
                values[3] += 1.0
            row.update({"return_layout": "(1 (12 double), 1 (8 double))", "values": values,
                        "values_bits": [bits(v) for v in values]})
        lines.append(row)
    path = tmp_path / "earlier.jsonl"
    path.write_text("".join(json.dumps(x) + "\n" for x in lines))
    return path, hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.fixture(scope="module")
def whole(tmp_path_factory):
    """The whole plan through stand-in children, once."""
    path, digest = _earlier_file(tmp_path_factory.mktemp("earlier"))
    earlier, source = gen.earlier_sample(path, digest)
    rows, controls = gen.run(earlier=earlier, paths=PATHS, work_dir="w", workers=4, runner=Fresh(), many=Many())
    return rows, controls, source


# --- the plan ----------------------------------------------------------------------------------------------------


def test_the_counts_are_the_request_s_by_arithmetic_and_by_plan():
    assert gen.PLANNED["edge_by_angle"] == 4 * 24 * 3 * 13 == 3744
    assert gen.PLANNED["edge_by_instant"] == 2 * 8 == 16
    assert gen.PLANNED["southern_mirror"] == (6 * 2 + 3) * 24 * 22 == 7920
    assert gen.PLANNED["sunshine_by_instant"] == 2 * 24 * 2 == 96
    assert gen.PLANNED["sunshine_by_angle"] == 2 * 24 * 4 == 192
    assert gen.PLANNED["sectors"] == 24 * 6 == 144
    items, rows = _inputs()
    plan = gen.plan_readings(CONDITION, BIT, rows)
    got = Counter(i.base["section"] for i in [*items, *plan])
    assert got == gen.PLANNED and len(plan) == 12112


def test_the_angles_are_a_half_degree_past_every_fifteenth():
    assert gen.ARMCS[:2] == (0.5, 15.5) and gen.ARMCS[-1] == 345.5 and len(gen.ARMCS) == 24


def test_the_edge_is_read_on_both_sides_of_ninety_less_each_obliquity():
    items = gen.plan_edge_by_angle(CONDITION)
    for eps in (23.0, 23.44, 24.0):
        mine = [i.base for i in items if i.base["obliquity"] == eps]
        assert {b["latitude"] for b in mine if b["latitude_rule"] == "stated"} == {65.0, 65.5, 66.0, 66.5, 67.0}
        edge = {b["edge_offset"]: b["latitude"] for b in mine if b["latitude_rule"] == "edge"}
        assert edge == {d: (90.0 - eps) + d for d in gen.EDGE_OFFSETS}
        assert sum(la > 90.0 - eps for la in edge.values()) == sum(la < 90.0 - eps for la in edge.values()) == 4
        assert {b["house_system"] for b in mine} == set("PKTO")


def test_the_edge_by_instant_is_formed_from_the_true_obliquity_as_read():
    _items, rows = _inputs()
    obliquity, _d = gen.inputs_from(rows)
    assert obliquity == OBLIQUITIES
    items = gen.plan_edge_by_instant(CONDITION, BIT, obliquity)
    assert {i.base["latitude"] for i in items} == {(90.0 - OBLIQUITIES[0]) + d for d in gen.EDGE_OFFSETS}
    assert all(i.call.args[:3] == (2451545.0, i.base["latitude"], 0.0) and i.call.function == "houses_ex"
               and (i.base["obliquity_true"], i.base["obliquity_mean"]) == OBLIQUITIES for i in items)


def test_every_southern_reading_has_its_mirror_and_the_mirror_names_it():
    items = gen.plan_southern_mirror(CONDITION)
    by_number = {i.base["reading"]: i for i in items}
    south = {n for n, i in by_number.items() if i.base["side"] == "south"}
    mirrors = [i for i in items if i.base["side"] == "mirror"]
    assert {m.base["mirror_of"] for m in mirrors} == south and len(mirrors) == len(south) == 6 * 24 * 22
    for m in mirrors:
        s = by_number[m.base["mirror_of"]]
        armc, latitude, eps, letter, *declination = s.call.args
        assert latitude < 0.0
        assert m.call.args == ((armc + 180.0) % 360.0, -latitude, eps, letter, *(-d for d in declination))
    assert {i.base["latitude"] for i in items if i.base["side"] == "equator"} == {0.0, 0.001, -0.001}
    assert {i.base["house_system"] for i in items} == set(grid.HOUSE_SYSTEMS)


def test_the_method_that_takes_a_declination_is_never_asked_without_one():
    plans = [*gen.plan_edge_by_angle(CONDITION), *gen.plan_southern_mirror(CONDITION),
             *gen.plan_sunshine_by_angle(CONDITION), *gen.plan_sectors(CONDITION)]
    for item in plans:
        assert (len(item.call.args) == 5) == (item.base["house_system"] == "I") == ("sun_declination" in item.base)
    common = dict(armc=0.5, latitude=1.0, obliquity=23.44)
    with pytest.raises(gen.Refusal, match="the method 'I'"):
        gen.angle_item("s", 0, CONDITION, letter="I", **common)
    with pytest.raises(gen.Refusal, match="the method 'P'"):
        gen.angle_item("s", 0, CONDITION, letter="P", declination=1.0, **common)


def test_the_june_day_is_read_in_the_north_and_the_december_day_in_the_south():
    _items, rows = _inputs()
    _o, declinations = gen.inputs_from(rows)
    items = gen.plan_sunshine_by_instant(CONDITION, BIT, declinations)
    places = {(i.base["instant_id"][:9], i.base["site"], i.call.args[1], i.call.args[2]) for i in items}
    assert places == {("h20260621", "tromso", 69.6492, 18.9553), ("h20260621", "longyearbyen", 78.2232, 15.6267),
                      ("h20261221", "tromso_made_southern", -69.6492, 18.9553),
                      ("h20261221", "longyearbyen_made_southern", -78.2232, 15.6267)}
    by_id = {r["instant_id"]: r for r in rows if r["form"] == "sun_equatorial"}
    assert all(i.base["sun_declination_bits"] == by_id[i.base["instant_id"]]["values_bits"][1] for i in items)


def test_an_input_that_raised_or_is_missing_refuses_the_plan():
    _items, rows = _inputs()
    with pytest.raises(gen.Refusal, match="returned no value"):
        gen.inputs_from([{k: v for k, v in rows[0].items() if k != "values_bits"}, *rows[1:]])
    for short in (rows[1:], rows[:-1]):
        with pytest.raises(gen.Refusal, match="not the ones the plan"):
            gen.inputs_from(short)


def test_a_count_or_a_number_that_is_not_the_plan_s_is_refused(whole):
    rows, _controls, _source = whole
    gen.require_counts(rows)
    with pytest.raises(gen.Refusal, match="counts by section"):
        gen.require_counts(rows[:-1])
    twice = [*rows[:-1], {**rows[-1], "reading": rows[-2]["reading"]}]
    with pytest.raises(gen.Refusal, match="there twice"):
        gen.require_counts(twice)


# --- one reading ---------------------------------------------------------------------------------------------------


def _sector_item():
    return gen.plan_sectors(CONDITION)[0]


def test_the_letter_g_is_held_to_its_own_shape_and_no_other_method_to_it():
    item = _sector_item()
    row = gen.row_of(item, answer(item.call.encoded()), PATHS)
    assert len(row["values"]) == 44 and row["return_layout"] == "(1 (36 double), 1 (8 double))"
    twelve = {"returned": _seq(_seq(*[_f(1.0)] * 12), _seq(*[_f(1.0)] * 8))}
    with pytest.raises(gen.Refusal, match="not \\(36, 8\\)"):
        gen.row_of(item, twelve, PATHS)
    other = gen.plan_edge_by_angle(CONDITION)[0]
    with pytest.raises(gen.Refusal, match="44 doubles"):
        gen.row_of(other, answer(item.call.encoded()), PATHS)
    bad = {"returned": _seq(_seq(*[_f(1.0)] * 35, _f(float("inf"))), _seq(*[_f(1.0)] * 8))}
    with pytest.raises(gen.Refusal, match="not finite"):
        gen.row_of(item, bad, PATHS)


def test_a_refusal_of_the_library_is_a_row_with_its_text(whole):
    rows, _controls, _source = whole
    refused = [r for r in rows if "library_error" in r]
    assert refused and all("values" not in r and r["library_error"].endswith(": error") for r in refused)
    assert {r["house_system"] for r in refused} == set("PKG")


# --- the controls ----------------------------------------------------------------------------------------------------


def test_the_warm_child_is_the_grid_s_child_up_to_its_spec():
    head = grid._CHILD.split(gen._SPEC_LINE)[0]
    assert gen._MANY.startswith(head + gen._SPEC_LINE) and "set_sid_mode" not in gen._MANY


def test_every_reading_is_read_again_warm_and_permuted_and_a_repeat_says_so(whole):
    rows, controls, _source = whole
    for control in ("warm", "permuted"):
        mine = [r for r in controls if r["section"] == control]
        assert [(r["of_section"], r["reading"], r["condition"]) for r in mine] == [
            (r["section"], r["reading"], r["condition"]) for r in rows]
        assert all(r["same_answer_as_section"] and "values" not in r for r in mine)
    moved = [r for r in controls if r["section"] == "permuted" and r["condition"] == CONDITION]
    assert sorted(r["read_at_position"] for r in moved) == list(range(len(moved)))
    assert sum(r["read_at_position"] != k for k, r in enumerate(moved)) > len(moved) * 0.9


def _few(n=30):
    items = gen.plan_sectors(CONDITION)[:n]
    rows = gen.measure(items, grid.Readers("w", 2, Fresh()), PATHS)
    return items, rows


def test_a_warm_answer_that_moved_is_recorded_with_its_row_and_not_refused(monkeypatch):
    monkeypatch.setattr(gen, "CONDITIONS", (grid.CONDITIONS[0],))
    items, rows = _few()

    def tamper(spec, result):
        result["answers"][4] = {"library_error": "swisseph.houses_armc: error"}
        return result

    out = gen.warm_controls(items, rows, PATHS, "w", Many(tamper))
    moved = [r for r in out if not r["same_answer_as_section"]]
    assert [(r["section"], r["read_at_position"], r["library_error"]) for r in moved] == [
        ("warm", 4, "swisseph.houses_armc: error"), ("permuted", 4, "swisseph.houses_armc: error")]
    assert moved[0]["reading"] == 4 and moved[1]["reading"] == gen.permutation(len(items))[4]


def test_an_answer_is_its_layout_its_patterns_its_flag_and_the_library_s_text():
    row = {"return_layout": "l", "values_bits": ["0" * 16], "returned_flag": 2}
    for other in ({**row, "return_layout": "m"}, {**row, "values_bits": ["1" * 16]}, {**row, "returned_flag": 4}):
        assert gen.answer_of(other) != gen.answer_of(row) == gen.answer_of(dict(row))
    assert gen.answer_of({"library_error": "a"}) != gen.answer_of({"library_error": "b"})


@pytest.mark.parametrize("fault, match", [
    (lambda s, r: {**r, "fresh_interpreter": False}, "loaded before"),
    (lambda s, r: {**r, "calls": [*r["calls"], {"function": "close", "args": [], "keywords": {}}]}, "declared ones"),
    (lambda s, r: {**r, "calls": r["calls"][:1] + r["calls"][:0:-1]}, "in their order"),
    (lambda s, r: {**r, "answers": r["answers"][1:]}, "another number of answers"),
    (lambda s, r: {**r, "nonce": "one"}, "one child"),
])
def test_a_warm_child_that_is_not_the_declared_one_refuses(fault, match):
    items, rows = _few()
    with pytest.raises(gen.Refusal, match=match):
        gen.warm_controls(items, rows, PATHS, "w", Many(fault))


def test_the_earlier_record_is_sampled_by_its_digest_and_the_same_way_twice(tmp_path):
    path, digest = _earlier_file(tmp_path)
    rows, source = gen.earlier_sample(path, digest)
    assert len(rows) == 50 and source["sidereal_angle_rows"] == 60 and rows == gen.earlier_sample(path, digest)[0]
    assert [r["line"] for r in rows] == sorted({r["line"] for r in rows})
    with pytest.raises(gen.Refusal, match="sha256"):
        gen.earlier_sample(path, "0" * 64)
    path, digest = _earlier_file(tmp_path, n=49)
    with pytest.raises(gen.Refusal, match="fewer than 50"):
        gen.earlier_sample(path, digest)


def test_a_difference_from_the_earlier_record_is_reported_by_row_and_position(tmp_path):
    lines = {r["line"] for r in gen.earlier_sample(*_earlier_file(tmp_path))[0]}
    k = next(n for n in range(60) if n % 5 and n + 3 in lines)  # a sampled row that holds values
    rows, _s = gen.earlier_sample(*_earlier_file(tmp_path, move=k))
    out = gen.earlier_controls(rows, grid.Readers("w", 2, Fresh()), PATHS)
    assert len(out) == 50
    moved = [r for r in out if not r["same_answer_as_earlier"]]
    assert [(r["earlier_line"], r["differing_positions"]) for r in moved] == [(k + 3, [3])]
    assert moved[0]["earlier_values"][3] - moved[0]["values"][3] == pytest.approx(1.0)
    assert any("earlier_library_error" in r and r["same_answer_as_earlier"] for r in out)


def test_an_earlier_argument_whose_two_forms_differ_is_refused():
    with pytest.raises(gen.Refusal, match="different numbers"):
        gen._argument({"number": 1.0, "bits": bits(2.0)})


# --- the files -------------------------------------------------------------------------------------------------------


def _emit(out, rows, controls, source):
    oracle = grid.oracle_block("2.10.03", "2.10.3.2", {"files": []})
    first, second = gen.headers(generator=GENERATOR, oracle=oracle, rows=rows, controls=controls, earlier=source)
    gen.emit(out, ((gen.READINGS_PATH, first, rows), (gen.CONTROLS_PATH, second, controls)))
    return [hashlib.sha256((out / p).read_bytes()).hexdigest() for p in (gen.READINGS_PATH, gen.CONTROLS_PATH)]


def test_the_same_rows_are_written_as_the_same_bytes(whole, tmp_path):
    rows, controls, source = whole
    few = [r for s in gen.PLANNED for r in [x for x in rows if x["section"] == s][:3]], controls[::4000]
    assert _emit(tmp_path / "a", *few, source) == _emit(tmp_path / "b", *few, source)


def test_the_two_files_hold_every_count(whole, tmp_path):
    rows, controls, source = whole
    _emit(tmp_path / "a", rows, controls, source)
    lines = (tmp_path / "a" / gen.READINGS_PATH).read_text().splitlines()
    header = json.loads(lines[0])
    assert header["summary"]["readings"] == header["summary"]["readings_planned"] == len(lines) - 1 == 24322
    assert "budget_row" not in header
    assert {c["class"] for c in header["classification"].values()} == {"reference_only"}
    assert sum(e["rows"] for e in header["summary"]["library_errors"]) == sum("library_error" in r for r in rows)
    beside = json.loads((tmp_path / "a" / gen.CONTROLS_PATH).open().readline())
    assert beside["summary"]["rows_by_section"] == {"warm": 24322, "permuted": 24322, "earlier_record": 50}
    assert beside["summary"]["rows_whose_answer_differs"] == {"warm": 0, "permuted": 0, "earlier_record": 0}
    for name, head in ((gen.READINGS_PATH, header), (gen.CONTROLS_PATH, beside)):
        used = {k for line in (tmp_path / "a" / name).read_text().splitlines()[1:] for k in json.loads(line)}
        assert {k for k in used if not k.endswith("_bits")} - {"record"} <= set(head["row_schema"])


def test_an_output_that_exists_and_an_earlier_record_of_another_digest_are_refused(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(gen, "generator_for", lambda script: GENERATOR)
    monkeypatch.setattr(grid, "require_binding", lambda: ("2.10.03", "2.10.3.2"))
    monkeypatch.setattr(grid, "require_data_directory", lambda directory: {"files": []})
    path, _digest = _earlier_file(tmp_path)
    argv = ["--ephe-path", str(tmp_path), "--earlier-readings", str(path), "--earlier-readings-sha256", "0" * 64,
            "--out", str(tmp_path / "out")]
    assert gen.main(argv) == 2 and "the earlier record's sha256" in capsys.readouterr().err
    (tmp_path / "out").mkdir()
    (tmp_path / "out" / gen.CONTROLS_PATH).write_text("")
    assert gen.main(argv) == 2 and "exists in the output directory" in capsys.readouterr().err


swe_present = importlib.util.find_spec("swisseph") is not None
EPHE = ROOT / "cache" / "ephe"


@pytest.mark.skipif(not (swe_present and EPHE.is_dir()), reason="needs the binding and the pinned data files")
def test_real_children_fresh_and_warm(tmp_path):
    for name in ("empty", "work"):
        (tmp_path / name).mkdir()
    paths = {"empty_directory": str(tmp_path / "empty"), "data_files": str(EPHE.resolve())}
    grid.require_data_directory(EPHE)
    items = []
    for condition, _state, bit in grid.CONDITIONS:
        inputs = gen.plan_inputs(condition, bit)
        rows = gen.measure(inputs, grid.Readers(str(tmp_path / "work"), 4, grid.run_child), paths)
        plan = gen.plan_readings(condition, bit, rows)
        items += [*inputs[:2], *plan[::900], *[i for i in plan if i.base["section"] == "sectors"][::60]]
    rows = gen.measure(items, grid.Readers(str(tmp_path / "work"), 4, grid.run_child), paths)
    assert len(rows) == len(items) and any(len(r.get("values", ())) == 44 for r in rows)
    out = gen.warm_controls(items, rows, paths, str(tmp_path / "work"), gen.run_many)
    assert len(out) == 2 * len(items) and all("same_answer_as_section" in r for r in out)
    grid.require_empty(tmp_path / "empty", "empty directory")
    grid.require_empty(tmp_path / "work", "work directory")
