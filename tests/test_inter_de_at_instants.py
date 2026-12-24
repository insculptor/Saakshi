"""The long-span solution's parts minus the short-span kernel at a file's instants: the rows, and what is refused."""

from __future__ import annotations

import importlib.util
import json
import math
import sys
from fractions import Fraction
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "generators"))

import inter_de_at_instants as d  # noqa: E402

A, B = 2452821.5, 2452822.25
SHORT = {A: (1.0, 2.0, 3.0), B: (4.0, 5.0, 6.0)}


def test_each_part_has_a_row_for_the_instants_that_it_covers():
    read = {"de440s": SHORT, "de441_part_1": {}, "de441_part_2": {A: (1.5, 2.25, 3.0), B: (4.0, 4.0, 7.0)}}
    rows = d.rows([A, B], read)
    assert [(r["section"], r["epoch_id"], r["jd_tdb"], r["value"]) for r in rows] == [
        ("de441_part_2_minus_de440s", "e000", A, [0.5, 0.25, 0.0]), ("de441_part_2_minus_de440s", "e001", B, [0.0, -1.0, 1.0])]
    assert all((r["target"], r["centre"], r["unit"]) == (301, 399, "km") for r in rows)
    both = d.rows([A], {**read, "de441_part_1": {A: (1.0, 2.0, 3.5)}})
    assert [r["section"] for r in both] == list(d.SECTIONS)


def test_an_instant_that_neither_part_covers_is_refused():
    with pytest.raises(d.Refusal, match="covers"):
        d.rows([A, B], {"de440s": SHORT, "de441_part_1": {}, "de441_part_2": {A: (0.0, 0.0, 0.0)}})


def test_one_step_of_a_day_number_is_a_whole_number_of_the_reader_s_steps():
    assert (2.0 ** -31 * 86400) / d.STEP_SECONDS == 675.0


# --- each row's own body at its own instant ---------------------------------------------------------------------------


def _states():
    spec = importlib.util.spec_from_file_location("states_helpers_i", ROOT / "tests" / "test_inter_de_states.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_elements_are_the_file_s_rows_by_instant_and_a_repeat_or_a_strange_body_is_refused(tmp_path):
    path = tmp_path / "v.jsonl"

    def written(rows):
        path.write_text("".join(json.dumps(r) + "\n" for r in [{"record": "header"}, *(
            {"target": t, "jd_tdb": jd} for t, jd in rows)]))
        return path
    assert d.elements_of(written([(10, B), (301, A), (10, A)]), [A, B]) == [(A, 10), (A, 301), (B, 10)]
    for rows, instants in (([(10, A), (10, A)], [A]), ([(10, A)], [A, B])):
        with pytest.raises(d.Refusal, match="one for each"):
            d.elements_of(written(rows), instants)
    for strange in (399, 12345, True):
        with pytest.raises(d.Refusal, match="not read here"):
            d.elements_of(written([(strange, A)]), [A])


@pytest.mark.parametrize("jd", [2396754.520464022, 2451545.0, 2461096.7755807377, 2506351.458782352])
def test_the_seconds_are_the_nearest_double_and_the_second_reader_is_given_that_time(jd):
    exact = (Fraction(jd) - 2451545) * 86400
    et = d.nearest_et(jd)
    assert all(abs(Fraction(et) - exact) <= abs(Fraction(math.nextafter(et, way)) - exact) for way in (-math.inf, math.inf))
    day, fraction = d.split_et(et)
    assert day % 1 == 0 and 0 <= fraction < 1
    assert abs((Fraction(day) + Fraction(fraction) - 2451545) * 86400 - Fraction(et)) < Fraction(1, 10 ** 11)


def test_every_body_is_read_at_its_own_instant_in_written_kernels(tmp_path):
    pytest.importorskip("spiceypy")
    pytest.importorskip("jplephem")
    s = _states()
    t0, keys = s.T0, {"de440s": 0.0, "de441_part_1": 0.25, "de441_part_2": 0.25}
    kernels = {key: tmp_path / f"{key}.bsp" for key in keys}
    for key, off in keys.items():
        s._write_kernel(kernels[key], *s.SPANS[key], off)
    elements = [(t0 + 1.3, 301), (t0 + 2.7, 4), (t0 + 40.1, 301), (t0 + 41.9, 10)]
    read = {key: d.positions_by_body(path, {(x.target, x.centre): x for x in d.states.read_layouts(path)}, elements, where=key)
            for key, path in kernels.items()}
    assert set(read["de440s"]) == set(elements)
    rows, largest = d.rows_by_body(elements, read)
    found = {(r["section"], r["jd_tdb"], r["target"]): r["value"] for r in rows}
    for jd, target in elements:
        parts = [section for section, part in zip(d.SECTIONS, d.PARTS) if (jd, target) in read[part]]
        assert parts
        for section in parts:
            # only the Moon differs between these files; the values are sums of large numbers
            assert found[section, jd, target] == pytest.approx([0.25 * (target == 301)] * 3, abs=1e-6)
    assert len(rows) == len(found) and largest < 1e-6
    assert [r["epoch_id"] for r in rows if r["jd_tdb"] == t0 + 41.9] == ["e003"]
    with pytest.raises(d.Refusal, match="covers"):
        d.rows_by_body([(t0 + 1.3, 199)], {"de440s": {}, "de441_part_1": {}, "de441_part_2": {}})
