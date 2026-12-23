"""The long-span solution's parts minus the short-span kernel at a file's instants: the rows, and what is refused."""

from __future__ import annotations

import sys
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
