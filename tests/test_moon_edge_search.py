"""The search for the seconds beside an edge: the division, the count of seconds, and a made-up Moon that is followed.

⭐ Runs anywhere: no kernel, no library. The Moon here is a rule of this file, so every crossing is known beforehand.
"""

from __future__ import annotations

import datetime
import json
import sys
from fractions import Fraction
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "generators"))

import knife_edge_record as record  # noqa: E402
import moon_edge_search as search  # noqa: E402

ENDS, WIDER = search.division()


# --- the division -----------------------------------------------------------------------


def test_the_division_has_its_parts_and_the_edges_that_a_wider_cut_has():
    assert (len(ENDS), ENDS[-1], len(WIDER), len(ENDS) - len(WIDER)) == (2187, 3_888_000, 249, 1938)
    # The first star's first part is its lord's, 7 of 120 years of 48 000 arcseconds, and is cut the same way.
    assert ENDS[0] == 144_000 * 7 * 7 // 14_400 and 144_000 * 7 // 120 in WIDER


def test_the_record_s_division_typed_a_second_time_is_the_same():
    assert [float(e * 10800) for e in sorted(record.ENDS)] == [float(e) for e in ENDS]
    assert {int(e * 10800) for e in record.WIDER} & set(ENDS) == set(WIDER)


# --- the seconds ------------------------------------------------------------------------


@pytest.mark.parametrize("before, inside, after", [
    ("2005-12-31T23:59:59", "2005-12-31T23:59:60", "2006-01-01T00:00:00"),
    ("2008-12-31T23:59:59", "2008-12-31T23:59:60", "2009-01-01T00:00:00")])
def test_an_inserted_second_has_a_count_of_its_own(before, inside, after):
    counts = [search.count_of(label) for label in (before, inside, after)]
    assert counts == [counts[0], counts[0] + 1, counts[0] + 2]
    assert [search.label_of(c) for c in counts] == [before, inside, after]


def test_a_count_and_its_label_are_one_to_one_and_the_parts_are_tt():
    for label in ("2000-01-01T00:00:00", "2003-07-01T00:00:00", "2004-02-29T12:34:56", "2012-03-01T00:00:00",
                  "2012-06-30T23:59:60", "2015-06-30T23:59:60", "2016-12-31T23:59:60", "2016-12-31T23:59:59"):
        count = search.count_of(label)
        assert search.label_of(count) == label
        day, fraction = search.tt_parts(count)
        assert day % 1 == 0.5 and 0.0 <= fraction < 1.0
        assert abs((Fraction(day) + Fraction(fraction) - 2451545) * 86400 - Fraction(count * 1000 + 184, 1000)) < 1e-9
        assert record.tt_milliseconds(label) == count * 1000 + 184


@pytest.mark.parametrize("label", ["2003-06-30T23:59:60", "2011-12-31T23:59:60", "2003-02-29T00:00:00", "2003-01-01T24:00:00", "2003-01-01",
                                   "1998-12-31T00:00:00", "2027-01-02T00:00:00", "2003-01-01T00:00:00Z"])
def test_a_label_that_does_not_exist_or_is_outside_the_table_is_refused(label):
    with pytest.raises(search.Refusal):
        search.count_of(label)


# --- the search -------------------------------------------------------------------------


START = search.count_of("2003-07-01T00:00:00")


def moon(place, *, speed=0.55, nutation=-12.0):
    """``at`` for a Moon that is at ``place`` arcseconds at the start and moves evenly."""
    return lambda counts: [((place + speed * (c - START)) % 1296000.0, nutation) for c in counts]


def first_lines(at, count, start=START):
    found = search.crossings(at, start)
    return [next(found) for _ in range(count)]


def test_the_edges_are_crossed_in_order_each_between_its_two_seconds():
    place = ENDS[40] / 3.0 - 100.0
    lines = first_lines(moon(place), 30)
    assert [line["n"] for line in lines] == list(range(1, 31))
    assert [line["edge_thirds"] for line in lines] == ENDS[40:70]
    for line in lines:
        a, b = (search.count_of(line[at]) for at in ("before", "after"))
        edge = line["edge_thirds"] / 3.0
        assert b == a + 1 and place + 0.55 * (a - START) < edge <= place + 0.55 * (b - START)
        assert line["own_edge"] == (line["edge_thirds"] not in WIDER)
        assert line["distances"] == (min(edge - place - 0.55 * (a - START), place + 0.55 * (b - START) - edge) >= 0.1)
        assert list(line) == ["n", "edge_thirds", "before", "after", "in_range", "nutation", "own_edge", "distances"]
    assert {line["distances"] for line in lines} == {True, False} == {line["own_edge"] for line in lines}


def test_the_edge_at_the_end_of_the_circle_is_its_last_and_the_first_follows():
    lines = first_lines(moon(1296000.0 - 1.0), 2)
    assert [line["edge_thirds"] for line in lines] == [3_888_000, ENDS[0]]


def test_a_small_nutation_is_a_no_and_the_line_stands_in_the_log():
    assert [line["nutation"] for line in first_lines(moon(10.0, nutation=9.99), 3)] == [False] * 3


def test_an_edge_met_within_a_second_of_the_start_is_found():
    place = ENDS[10] / 3.0 - 0.2
    line = first_lines(moon(place), 1)[0]
    assert (line["before"], line["after"]) == ("2003-07-01T00:00:00", "2003-07-01T00:00:01")


def test_the_log_ends_with_the_last_year():
    start = search.count_of("2026-12-31T23:00:00")
    at = lambda counts: [(ENDS[10] / 3.0 - 100.0 + 0.55 * (c - start), 11.0) for c in counts]  # noqa: E731
    lines = list(search.crossings(at, start))
    assert lines and all(line["in_range"] and line["after"] < "2027" for line in lines)


def test_a_moon_that_does_not_move_as_the_moon_does_is_refused():
    with pytest.raises(search.Refusal, match="moves"):
        first_lines(moon(10.0, speed=0.05), 1)


def test_the_start_has_no_default_and_a_log_is_not_written_twice(capsys):
    with pytest.raises(SystemExit):
        search.main(["search", "--stop-after-good", "1", "--out", "x"])
    assert "--start" in capsys.readouterr().err
    assert datetime.date(2003, 7, 1).toordinal() - datetime.date(2000, 1, 1).toordinal() == START // 86400 + 1


def test_the_moon_is_at_the_true_equinox_and_less_the_ayanamsha_with_nutation(monkeypatch):
    asked = []

    class Library:
        calls: list = []

        def set(self, number):
            asked.append(number)

        def ayanamsha(self, function, instant, more, tag):
            asked.append((function, instant, more))
            return search.bits(24.0)

    class Kernel:
        def direction(self, day, fraction):
            return 0.0, 1.0, 0.0

    one = {f"r{i}{j}": search.bits(float(i == j)) for i in range(3) for j in range(3)}
    one |= {"true_obliquity": search.bits(0.0), "dpsi": search.bits(-1e-4)}
    monkeypatch.setattr(search.frame, "run_at_tt_driver", lambda driver, instants: [one for _ in instants])
    ((place, nutation),) = search.Sky(Kernel(), Path("driver"), Library()).at([START])
    assert asked == [5, ("get_ayanamsa_ex", sum(search.tt_parts(START)), 0)]  # nothing added: with nutation
    assert place == pytest.approx(66.0 * 3600.0) and nutation == pytest.approx(-20.6264806)


@pytest.fixture
def run(monkeypatch, tmp_path):
    """The command over a made-up Moon: what it reads and starts is stood in for."""
    class Nothing:
        def __init__(self, *_args):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

    class Sky(Nothing):
        at = staticmethod(moon(ENDS[40] / 3.0 - 100.0))

    monkeypatch.setattr(search, "references", lambda args: {})
    monkeypatch.setattr(search.frame, "build_at_tt_driver", lambda *_a: (None, None))
    for name, stand_in in (("Session", Nothing), ("Process", Nothing), ("Kernel", Nothing), ("Sky", Sky)):
        monkeypatch.setattr(search, name, stand_in)
    options = [x for name in ("--kernel", "--sofa-build", "--sofa-source", "--sofa-tarball", "--ephe-path")
               for x in (name, str(tmp_path))]
    return lambda out: search.main(["search", "--start", "2003-07-01T00:00:00", "--stop-after-good", "3", *options,
                                    "--out", str(out)])


def test_the_run_ends_with_the_last_good_line_asked_for_and_is_made_once(run, tmp_path):
    out = tmp_path / "log.jsonl"
    assert run(out) == 0
    lines = [json.loads(x) for x in out.read_text().splitlines()]
    assert lines == first_lines(moon(ENDS[40] / 3.0 - 100.0), len(lines))
    assert sum(map(search.is_good, lines)) == 3 and search.is_good(lines[-1])
    with pytest.raises(search.Refusal, match="once"):
        run(out)


def test_a_refusal_at_the_last_check_leaves_no_log(run, tmp_path, monkeypatch):
    def refuse(*_args):
        raise search.Refusal("not empty")

    monkeypatch.setattr(search.grid, "require_empty", refuse)
    with pytest.raises(search.Refusal, match="not empty"):
        run(tmp_path / "log.jsonl")
    assert not (tmp_path / "log.jsonl").exists()
    with pytest.raises(search.Refusal, match="no directory"):
        run(tmp_path / "none" / "log.jsonl")


def test_a_line_says_nothing_of_where_the_moon_is():
    text = (ROOT / "generators" / "moon_edge_search.py").read_text(encoding="utf-8")
    assert text.count("print(") == 3 and text.count("json.dumps(line,") == 1
