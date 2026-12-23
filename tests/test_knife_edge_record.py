"""The record of a pair beside an edge, over made-up files: what is worked out, and each thing that is refused.

⭐ The sky here is laid down backwards: a place on the sidereal circle is chosen, and the files are written that lead to
it, with a frame that turns nothing. ⛔ No number of this file was read anywhere.
"""

from __future__ import annotations

import copy
import hashlib
import json
import math
import sys
from fractions import Fraction
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "generators"))

import knife_edge_record as k  # noqa: E402

HOME = "home"
START = "2003-07-01T00:00:00"
LABELS = [("2003-07-01T00:10:00", "2003-07-01T00:10:01"), ("2003-07-01T00:30:00", "2003-07-01T00:30:01")]
SCRIPT = {"repo": "r", "path": "p", "commit": "0" * 40, "sha256": "1" * 64}
NUTATION = 12.0 / 3600.0
MEAN = 23.5
#: Kilometres by which the direction's solution is off here, taken away by the second file: about 0.001 arcsecond.
TERM = 0.002
#: Two edges in a row that a sub-sub alone has.
FIRST = next(a for a, b in zip(sorted(k.ENDS), sorted(k.ENDS)[1:]) if a > 100 and not {a, b} & k.WIDER)
SECOND = min(e for e in k.ENDS if e > FIRST)


def moved(label: str) -> float:
    return MEAN + math.degrees(k.precession(k.tt_milliseconds(label)))


class World:
    """``away[line] = (before the edge, after it)`` in arcseconds; ``way_away`` where the way has others."""

    def __init__(self):
        self.away = {1: (0.05, 0.5), 2: (0.3, 0.25)}
        self.way_away: dict[int, tuple[float, float]] = {}
        self.start_ahead = 30.0
        self.nutation = NUTATION
        self.read = [2]
        self.log = [{"n": n, "edge_thirds": int(edge * 10800), "before": a, "after": b, "in_range": True,
                     "nutation": True, "own_edge": True, "distances": n == 2}
                    for n, (edge, (a, b)) in enumerate(zip((FIRST, SECOND), LABELS), 1)]
        self.change = lambda role, rows: rows
        self.spread = 1e-9
        self.most = 40
        self.labels = list(LABELS)
        self.j2000 = 2451545.0

    def sky(self, points, *, bend: bool) -> dict[str, list[dict]]:
        out = {"direction": [], "ephemeris_rebase": [], "frame": [], "deflection": []}
        for label, y in points:
            ms = k.tt_milliseconds(label)
            jd = float(2451545 + (Fraction(ms, 1000) + Fraction(k.tdb_minus_tt(ms))) / 86400)
            whole = float(2451545 + Fraction(ms, 86400000))
            place = math.radians(y + moved(label) + self.nutation)
            row = lambda section, value, **more: {"record": "row", "section": section, "jd_tdb_bits": k.to_bits(jd),  # noqa: E731,B023,E501
                                                  "value_bits": [k.to_bits(x) for x in value], **more}  # noqa: B023
            r = 384400.0 / k.AU_KM
            out["direction"].append(row("state_lt_s", [r * math.cos(place) + TERM / k.AU_KM, r * math.sin(place), 0.0] + [0.0] * 6,
                                        target=301, tt_parts_bits=[k.to_bits(whole), k.to_bits(0.0)]))
            out["ephemeris_rebase"].append(row("de441_part_2_minus_de440s", [TERM, 0.0, 0.0], target=301))
            out["frame"] += [row("bias_precession_nutation", [1.0, 0, 0, 0, 1.0, 0, 0, 0, 1.0]),
                             row("true_obliquity", [0.0]), row("nutation", [math.radians(self.nutation), 0.0])]
            if bend:
                out["deflection"].append(row("change_s3_with_s4_w", [0.0] * 3, target=301))
        return out

    def small(self, labels) -> dict[str, list[dict]]:
        rows, calls = [], []
        for epoch, label in zip(("before", "after", "j2000"), [*labels, None]):
            day = float(2451545 + Fraction(k.tt_milliseconds(label), 86400000)) if label else self.j2000
            mean = moved(label) if label else MEAN
            for section, value in (("mean", mean), ("true", mean + self.nutation), ("nutation_longitude", self.nutation)):
                rows.append({"record": "row", "section": section, "epoch_id": epoch,
                             "instant": {"scale": "tt", "jd_bits": k.to_bits(day)}, "values_bits": [k.to_bits(value)]})
            calls.append(["get_ayanamsa_ex", k.to_bits(day), 2, {"c": "K4", "out": k.to_bits(mean + self.nutation + self.spread)}])
        return {"ayanamsha": rows, "controls": [{"record": "row", "calls": calls}]}

    def places(self, n: int, away) -> list[tuple[str, float]]:
        edge = float((FIRST, SECOND)[n - 1])
        return [(self.labels[n - 1][0], edge - away[0] / 3600.0), (self.labels[n - 1][1], edge + away[1] / 3600.0)]

    def write(self, root: Path) -> Path:
        (root / HOME).mkdir(parents=True)
        (root / HOME / k.RULE).write_text(json.dumps({"start_utc": START, "most_lines": self.most}))
        (root / HOME / k.LOG).write_text("".join(json.dumps(x) + "\n" for x in self.log))
        lines = []
        for n in self.read:
            files = self.sky(self.places(n, self.away[n]), bend=True) | self.small(LABELS[n - 1])
            way = [(START, float(FIRST) - self.start_ahead / 3600.0)]
            for m in range(1, n):
                way += self.places(m, self.way_away.get(m, self.away[m]))
            files |= {f"way_{role}": rows for role, rows in self.sky(way, bend=False).items() if rows}
            named = {}
            for role, rows in files.items():
                path = f"{HOME}/c{n}-{role}.jsonl"
                text = "".join(json.dumps(x) + "\n" for x in self.change(role, copy.deepcopy(rows)))
                (root / path).write_text(text)
                named[role] = {"path": path, "sha256": hashlib.sha256(text.encode()).hexdigest()}
            lines.append({"crossing": n, "reading": 1, "files": named, "fault": None})
        (root / HOME / k.READINGS).write_text("".join(json.dumps(x) + "\n" for x in lines))
        return root

    def record(self, root: Path, line: int = 2) -> dict:
        return k.record(self.write(root), HOME, line, "NAME", SCRIPT, "2026-12-23")


def test_the_record_says_what_was_laid_down(tmp_path):
    made = World().record(tmp_path / "t")
    before, after = made["points"]
    at = next(i for i, s in enumerate(k.SEGMENTS) if s[1] == SECOND)
    assert before["lords"] == list(k.SEGMENTS[at][2]) and after["lords"] == list(k.SEGMENTS[at + 1][2])
    assert before["edges_bits"][1] == after["edges_bits"][0] == k.to_bits(float(SECOND))
    assert (before["side"], after["side"]) == ("ahead", "behind")
    assert k.of_bits(before["distance_bits"]) * 3600 == pytest.approx(0.3, abs=1e-6)
    assert k.of_bits(after["distance_bits"]) * 3600 == pytest.approx(-0.25, abs=1e-6)
    assert made["start"]["edge_thirds"] == FIRST * 10800
    assert k.of_bits(made["start"]["distance_bits"]) * 3600 == pytest.approx(30.0, abs=1e-6)
    (passed,) = made["passed_over"]
    assert (passed["n"], passed["by"], passed["failed"]) == (1, "way", "distances")
    assert k.of_bits(passed["value_bits"]) * 3600 == pytest.approx(0.05, abs=1e-6)
    for parts in made["uncertainty"]:
        nine = [Fraction(k.of_bits(x)) for name, x in parts.items() if name != "total"]
        assert len(nine) == 9 and all(x > 0 for x in nine)
        assert sum(nine) <= Fraction(k.of_bits(parts["total"])) <= Fraction(0.02 / 3600)
    assert "longitude" not in json.dumps(made)


def test_the_parts_of_the_uncertainty_are_the_stated_ones(tmp_path):
    parts = {name: k.of_bits(x) * 3600 for name, x in World().record(tmp_path / "t")["uncertainty"][0].items()}
    away = 384400.0
    stated = {"time_step": 0.65 * 86400 / 2 ** 31, "time_tdb": 0.65e-5, "series": 0.0026, "rounding": 1e-9,
              "ephemeris": TERM / away * math.degrees(1) * 3600 + 0.0002, "ayanamsha_spread": 1e-9 * 3600}
    for name, value in stated.items():
        assert parts[name] == pytest.approx(value, rel=1e-5), name
    assert (k.FAILS_UNDER, k.HOLDS_FROM, k.MARGIN, k.ONE_SECOND) == (0.08, 0.12, 0.02, 0.67)


@pytest.mark.parametrize("label", ["2009-06-30T23:59:60", "2003-07-01T00:00:60", "2027-01-01T00:00:00"])
def test_a_second_that_does_not_exist_is_refused(label):
    with pytest.raises(k.Refusal):
        k.tt_milliseconds(label)


def test_the_record_is_held_to_its_own_digest():
    first, second = k.text_of({"a": 1}).splitlines(keepends=True)
    assert json.loads(second) == {"sha256": hashlib.sha256(first).hexdigest()}


def test_a_line_in_doubt_by_the_way_is_passed_over_by_its_own_reading(tmp_path):
    world = World()
    world.away[1], world.way_away[1], world.read = (0.095, 0.5), (0.1, 0.5), [1, 2]
    (passed,) = world.record(tmp_path / "t")["passed_over"]
    assert (passed["by"], passed["failed"]) == ("comparand", "distances")
    assert k.of_bits(passed["value_bits"]) * 3600 == pytest.approx(0.095, abs=1e-6)


def _wrong_side(w):
    w.away[2] = (-0.05, 0.6)


def _too_near(w):
    w.away[2] = (0.09, 0.45)


def _doubt_not_read(w):
    w.away[1] = (0.085, 0.5)  # the way fails under 0.08 alone


def _start_at_the_beginning(w):
    w.start_ahead = float(FIRST - max(e for e in k.ENDS if e < FIRST)) * 3600.0 - 0.01


def _past_the_last(w):
    w.most = 1


def _not_j2000(w):
    w.j2000 = 2451545.5


def _an_edge_left_out(w):
    w.log[0]["edge_thirds"] = int(max(e for e in k.ENDS if e < FIRST) * 10800)


def _other_answer(line, name):
    def change(w):
        w.log[line - 1][name] = not w.log[line - 1][name]
    return change


def _larger_nutation_denied(w):
    w.nutation, w.log[1]["nutation"] = 10.5 / 3600.0, False


def _two_seconds_apart_before(w):
    w.log[0]["after"] = "2003-07-01T00:10:02"


def _two_seconds_apart(w):
    w.log[1]["after"] = "2003-07-01T00:30:02"


def _way_labels_follow_the_log(w):
    """Files made by such a log: ⛔ the crossing between the two labels alone would let it pass."""
    _two_seconds_apart_before(w)
    w.labels = [(LABELS[0][0], "2003-07-01T00:10:02"), LABELS[1]]


def _another_body(w):
    w.change = lambda role, rows: [*rows, {**rows[0], "target": 10}] if role == "direction" else rows


def _good_before(w):
    w.away[1], w.log[0]["distances"] = (0.2, 0.3), True


def _in_doubt_and_good(w):
    w.away[1], w.read = (0.11, 0.4), [1, 2]


def _small_nutation(w):
    w.nutation = 9.9 / 3600.0


def _uncertain(w):
    w.spread = 0.02 / 3600.0


def _start_at_the_end(w):
    w.start_ahead = 0.01


def _other_first_edge(w):
    w.start_ahead = 1500.0


def _one_step_over(rows, name, day):
    for row in rows[:1]:
        row[name] = k.to_bits(k.of_bits(row[name]) + day)
    return rows


def _later(role, name):
    def change(w):
        w.change = lambda r, rows: _one_step_over(rows, name, 1e-7) if r == role else rows
    return change


def _less(role):
    def change(w):
        w.change = lambda r, rows: rows[:-1] if r == role else rows
    return change


@pytest.mark.parametrize("change, why", [
    (_start_at_the_beginning, "at the end of its segment"), (_past_the_last, "the rule's last"), (_not_j2000, "J2000"),
    (_an_edge_left_out, "next edge"), (_other_answer(1, "own_edge"), "otherwise of own_edge"),
    (_other_answer(1, "distances"), "otherwise of distances"), (_other_answer(2, "nutation"), "otherwise of nutation"),
    (_other_answer(2, "in_range"), "otherwise of in_range"), (_two_seconds_apart, "consecutive"),
    (_larger_nutation_denied, "otherwise of nutation"), (_way_labels_follow_the_log, "consecutive"),
    (_another_body, "another body"), (_wrong_side, "does not cross"), (_too_near, "four conditions"),
    (_small_nutation, "four conditions|nothing shows"),
    (_doubt_not_read, "nothing shows"), (_good_before, "nothing shows"), (_in_doubt_and_good, "it is good"),
    (_uncertain, "less certain"), (_start_at_the_end, "at the end of its segment"), (_other_first_edge, "not the first edge"),
    (_later("direction", "jd_tdb_bits"), "time argument"), (_later("frame", "jd_tdb_bits"), "time argument"),
    (_less("deflection"), "rows of"), (_less("way_ephemeris_rebase"), "rows of"), (_less("ayanamsha"), "not nine")])
def test_a_file_or_a_place_that_is_not_right_is_refused(tmp_path, change, why):
    world = World()
    change(world)
    with pytest.raises(k.Refusal, match=why):
        world.record(tmp_path / "t")


def test_a_file_that_is_not_its_digest_is_refused(tmp_path):
    root = World().write(tmp_path / "t")
    with (root / HOME / "c2-direction.jsonl").open("a") as out:
        out.write("\n")
    with pytest.raises(k.Refusal, match="not the file"):
        k.record(root, HOME, 2, "NAME", SCRIPT, "2026-12-23")


def test_a_line_that_was_not_read_is_refused(tmp_path):
    with pytest.raises(k.Refusal, match="was not read"):
        World().record(tmp_path / "t", line=1)
