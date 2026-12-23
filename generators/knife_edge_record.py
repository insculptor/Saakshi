"""The record of a pair of seconds beside an edge, worked out from the files that were read, before anything is compared.

The files are those that a list of readings names, each by path and digest: the Moon's direction, what one ephemeris
solution differs by from another, the frame of date, the deflection of light, and the ephemeris library's ayanamsha
with its controls; and, for the way from the start of the search, the first three of them at every second before the
pair. From them this script forms the Moon's sidereal longitude at the two seconds and writes down what follows from
it: the four lords, the two edges and the distances, how uncertain the longitude is, and why each earlier line of the
log was passed over. ⛔ The longitude itself is not written.

* ⭐ The division, the leap seconds, TDB and the precession are typed here a time of their own, ⛔ taken from no other
  program and from no consumer of this file. Edges and sums are exact rational numbers, rounded once.
* ⛔ Refused, with nothing written: a file that is not its digest; an instant that is not the label's, to one step of a
  day number; a row of another body; a log whose lines are not one edge after another, or whose four answers are not
  these files'; an earlier line that is good, or that is in doubt and was not read; a line past the rule's last; a point
  nearer than 0.1 arcsecond to the edge or on its wrong side; a nutation under 10 arcseconds; an uncertainty over 0.02
  arcsecond. ⚠ The controls beside the library's values are not judged here: that is their reader's.

Usage (a clean tree):
    python generators/knife_edge_record.py --root DIR --home PATH --line N --name TEXT --out FILE
    ``--root`` is the directory that the paths in the list begin from; ``--home`` holds the rule, the log and the list.
"""

from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import math
import struct
import sys
from fractions import Fraction
from pathlib import Path
from typing import Any, Iterable, Sequence

HERE = Path(__file__).resolve().parent
sys.dont_write_bytecode = True
if str(HERE.parent / "src") not in sys.path:
    sys.path.insert(0, str(HERE.parent / "src"))

from saakshi.provenance import generator_for, today  # noqa: E402

SCRIPT = HERE / "knife_edge_record.py"
SCHEMA = "knife_edge_record@1"
RULE, LOG, READINGS = "search-rule.json", "search-log.jsonl", "attempts.jsonl"
MOON = 301
AU_KM = 149597870.7
DEGREES = 180.0 / math.pi
STEP_DAYS = Fraction(1, 2 ** 31)

#: In arcseconds.
LEAST_DISTANCE, LEAST_NUTATION, MOST_UNCERTAIN = 0.1, 10.0, 0.02
MARGIN, FAILS_UNDER, HOLDS_FROM, ONE_SECOND = 0.02, 0.08, 0.12, 0.67
FASTEST = 0.65

LORDS = ("Ketu", "Venus", "Sun", "Moon", "Mars", "Rahu", "Jupiter", "Saturn", "Mercury")
YEARS = {"Ketu": 7, "Venus": 20, "Sun": 6, "Moon": 10, "Mars": 7, "Rahu": 18, "Jupiter": 16, "Saturn": 19, "Mercury": 17}
SIGN_LORDS = ("Mars", "Venus", "Mercury", "Moon", "Sun", "Mercury", "Venus", "Mars", "Jupiter", "Saturn", "Saturn",
              "Jupiter")

#: TAI - UTC from the first of the month on, as ``(year, month): seconds``.
TAI_MINUS_UTC = {(1999, 1): 32, (2006, 1): 33, (2009, 1): 34, (2012, 7): 35, (2015, 7): 36, (2017, 1): 37}


class Refusal(Exception):
    """A condition under which nothing may be written."""


def of_bits(text: str) -> float:
    return struct.unpack(">d", bytes.fromhex(text))[0]


def to_bits(x: float) -> str:
    return struct.pack(">d", x).hex()


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# ======================================================================================
# The division
# ======================================================================================


def segments() -> list[tuple[Fraction, Fraction, tuple[str, str, str, str]]]:
    """``(lower, upper, lords of sign, star, sub and sub-sub)`` in degrees, exactly; the signs' edges cut as well."""
    out = []
    star_width = Fraction(360, 27)

    def parts(lower: Fraction, width: Fraction, lord: str):
        at = LORDS.index(lord)
        for own in LORDS[at:] + LORDS[:at]:
            wide = width * YEARS[own] / 120
            yield lower, wide, own
            lower += wide

    for n in range(27):
        star = LORDS[n % 9]
        for sub_from, sub_width, sub in parts(n * star_width, star_width, star):
            for lower, width, sub_sub in parts(sub_from, sub_width, sub):
                sign = math.floor(lower / 30)
                cuts = [lower, *([Fraction(30 * (sign + 1))] if lower + width > 30 * (sign + 1) else []), lower + width]
                out += [(a, b, (SIGN_LORDS[math.floor(a / 30)], star, sub, sub_sub)) for a, b in zip(cuts, cuts[1:])]
    if len(out) != 2193 or out[-1][1] != 360 or any(a[1] != b[0] for a, b in zip(out, out[1:])):
        raise Refusal("the division is not 2193 segments that close the circle")
    return out


SEGMENTS = segments()
#: The edges that a sign, a star, a quarter of a star or a sub has.
WIDER = ({Fraction(30 * k) for k in range(1, 13)} | {Fraction(10 * k, 3) for k in range(1, 109)}
         | {b[0] for a, b in zip(SEGMENTS, SEGMENTS[1:]) if a[2][1:3] != b[2][1:3]} | {Fraction(360)})


def segment_of(y: float) -> tuple[float, float, tuple[str, str, str, str]]:
    """The segment that holds a longitude, by its two rounded edges."""
    for lower, upper, lords in SEGMENTS:
        if float(lower) <= y < float(upper):
            return float(lower), float(upper), lords
    raise Refusal("a longitude outside the circle")


# ======================================================================================
# Time
# ======================================================================================


def tt_milliseconds(label: str) -> int:
    """TT since J2000.0 TT."""
    date, clock = label.split("T")
    year, month, day = (int(x) for x in date.split("-"))
    hour, minute, second = (int(x) for x in clock.split(":"))
    if not (1999, 1) <= (year, month) <= (2026, 12) or hour > 23 or minute > 59 or second > 60:
        raise Refusal(f"the label {label!r}")
    after = datetime.date(year, month, day) + datetime.timedelta(days=1)
    if second == 60 and ((hour, minute) != (23, 59) or after.day != 1 or (after.year, after.month) not in TAI_MINUS_UTC):
        raise Refusal(f"the label {label!r}: no second was inserted there")
    offset = TAI_MINUS_UTC[max(at for at in TAI_MINUS_UTC if at <= (year, month))]
    noon = datetime.datetime(2000, 1, 1, 12)
    since = datetime.datetime(year, month, day, hour, minute) - noon
    return (since.days * 86400 + since.seconds + second + offset) * 1000 + 32184


def tdb_minus_tt(tt_ms: int) -> float:
    """Seconds: USNO Circular 179, equation 2.6."""
    t = tt_ms / 86400000.0 / 36525.0
    return (0.001657 * math.sin(628.3076 * t + 6.2401) + 0.000022 * math.sin(575.3385 * t + 4.2970)
            + 0.000014 * math.sin(1256.6152 * t + 6.1969) + 0.000005 * math.sin(606.9777 * t + 4.0212)
            + 0.000005 * math.sin(52.9691 * t + 0.4444) + 0.000002 * math.sin(21.3299 * t + 5.5431)
            + 0.000010 * t * math.sin(628.3076 * t + 4.2490))


def precession(tt_ms: int) -> float:
    """The general precession in longitude since J2000.0 of the IAU 2006 model, in radians."""
    t = tt_ms / 86400000.0 / 36525.0
    arcseconds = (5028.796195 + (1.1054348 + (0.00007964 + (-0.000023857 - 0.0000000383 * t) * t) * t) * t) * t
    return arcseconds * math.pi / 648000.0


def held(parts: Iterable[str], tt_ms: int, shift: float, what: str) -> None:
    """⛔ A time argument by its bits, held to the label's within one step."""
    want = 2451545 + (Fraction(tt_ms, 1000) + Fraction(shift)) / 86400
    if abs(sum(Fraction(of_bits(p)) for p in parts) - want) > STEP_DAYS:
        raise Refusal(f"{what}: its time argument is not the label's")


# ======================================================================================
# The files of a reading
# ======================================================================================


class Files:
    """The files of one line of the list, each read by its digest."""

    def __init__(self, root: Path, named: dict[str, dict[str, str]]):
        self.root, self.named = root, named

    def rows(self, role: str) -> list[dict[str, Any]]:
        data = (self.root / self.named[role]["path"]).read_bytes()
        if digest(data) != self.named[role]["sha256"]:
            raise Refusal(f"`{role}` is not the file that the list names")
        return [row for row in map(json.loads, data.decode("utf-8").splitlines()) if row.get("record") == "row"]

    def section(self, role: str, names: Sequence[str], labels: Sequence[str]) -> list[dict[str, Any]]:
        """The Moon's row of each label in these sections, ⛔ each once and no other."""
        rows = self.rows(role)
        if any(r.get("target", MOON) != MOON for r in rows):
            raise Refusal(f"`{role}`: a row of another body")
        rows = [r for r in rows if r["section"] in names]
        if len(rows) != len(labels):
            raise Refusal(f"`{role}`: {len(rows)} rows of {names} for {len(labels)} instants")
        for row, label in zip(rows, labels):
            ms = tt_milliseconds(label)
            held([row["jd_tdb_bits"]], ms, tdb_minus_tt(ms), f"`{role}` at {label}")
            if "tt_parts_bits" in row:
                held(row["tt_parts_bits"], ms, 0.0, f"`{role}` at {label}")
        return rows


def numbers(row: dict[str, Any], name: str = "value_bits") -> list[float]:
    return [of_bits(x) for x in row[name]]


class Place:
    """The Moon at one instant from the files of the sky: ``longitude`` in degrees, ``nutation`` in degrees."""

    def __init__(self, direction, rebase, matrix, tilt, nutation, bend=None):
        if len({r["jd_tdb_bits"] for r in (direction, rebase, matrix, tilt, nutation, *([bend] if bend else []))}) != 1:
            raise Refusal("the files of one instant have not one time argument")
        term = numbers(rebase)
        r = [d - t / AU_KM for d, t in zip(numbers(direction)[:3], term)]
        length = math.sqrt(sum(x * x for x in r))
        self.distance_km, self.term_km = length * AU_KM, math.sqrt(sum(x * x for x in term))
        v = [x / length for x in r]
        if bend:
            v = [a + b for a, b in zip(v, numbers(bend))]
        m, (eps,) = numbers(matrix), numbers(tilt)
        x, y, z = (math.fsum(m[3 * i + j] * v[j] for j in range(3)) for i in range(3))
        self.longitude = math.degrees(math.atan2(math.cos(eps) * y + math.sin(eps) * z, x)) % 360.0
        self.nutation = numbers(nutation)[0] * DEGREES


def places(files: Files, labels: Sequence[str], *, way: bool) -> list[Place]:
    lead = "way_" if way else ""
    of = [files.section(f"{lead}direction", ["state_lt_s"], labels),
          files.section(f"{lead}ephemeris_rebase", ["de441_part_1_minus_de440s", "de441_part_2_minus_de440s"], labels),
          *(files.section(f"{lead}frame", [name], labels)
            for name in ("bias_precession_nutation", "true_obliquity", "nutation"))]
    if not way:
        of.append(files.section("deflection", ["change_s3_with_s4_w"], labels))
    return [Place(*rows) for rows in zip(*of)]


def library(files: Files, labels: Sequence[str]) -> tuple[dict[tuple[str, str], float], dict[str, float]]:
    """The library's values by ``(section, epoch)``, and the true form's spread by epoch, in degrees."""
    values, days = {}, {}
    for row in files.rows("ayanamsha"):
        values[row["section"], row["epoch_id"]] = of_bits(row["values_bits"][0])
        if days.setdefault(row["epoch_id"], row["instant"]["jd_bits"]) != row["instant"]["jd_bits"]:
            raise Refusal("one instant of the library at two day numbers")
    if len(values) != 9:
        raise Refusal(f"{len(values)} values of the library, not nine")
    if days["j2000"] != to_bits(2451545.0):
        raise Refusal("`ayanamsha`, `j2000`: not J2000.0")
    for epoch, label in zip(("before", "after"), labels):
        held([days[epoch]], tt_milliseconds(label), 0.0, f"`ayanamsha`, `{epoch}`")
    there: dict[str, list[float]] = {}
    for row in files.rows("controls"):
        for call in row.get("calls", []):
            if call[0] == "get_ayanamsa_ex" and call[2] == 2 and call[-1].get("c") == "K4":
                there.setdefault(call[1], []).append(of_bits(call[-1]["out"]))
    spreads = {}
    for epoch in ("before", "after"):
        found = there.get(days[epoch], [])
        if len(found) != 1:
            raise Refusal(f"{len(found)} readings of the true form with the files, at `{epoch}`")
        spreads[epoch] = abs(short_way(found[0], values["true", epoch]))
    return values, spreads


# ======================================================================================
# What follows
# ======================================================================================


def short_way(a: float, b: float) -> float:
    """``a - b`` in degrees, the short way."""
    return float((Fraction(a) - Fraction(b) + 180) % 360 - 180)


def on_the_circle(s: float) -> float:
    s = s + 360.0 if s < 0.0 else s
    return 0.0 if s >= 360.0 or s == 0.0 else s


def step_up(x: float) -> float:
    return math.nextafter(x, math.inf)


def rounded_up(x: Fraction) -> float:
    near = float(x)
    return near if Fraction(near) >= x else step_up(near)


def uncertainty(place: Place, values, spread: float, epoch: str, tt_ms: int) -> dict[str, float]:
    """The nine parts in degrees, each one step up."""
    seconds = abs(tt_ms) / 1000.0 + 2.0
    moved = short_way(values["mean", epoch], values["mean", "j2000"])
    parts = {
        "moon": 2.0 * math.ulp(seconds) * 31.5 / place.distance_km * DEGREES,
        "ephemeris": place.term_km / place.distance_km * DEGREES + 0.0002 / 3600.0,
        "time_step": 0.65 * 86400.0 / 2147483648.0 / 3600.0,
        "time_tdb": 0.65e-5 / 3600.0,
        "frame_nutation": abs(values["nutation_longitude", epoch] - place.nutation),
        "frame_precession": abs(moved - math.degrees(precession(tt_ms))),
        "series": 0.0026 / 3600.0,
        "ayanamsha_spread": spread,
        "rounding": 1e-9 / 3600.0,
    }
    return {name: step_up(x) for name, x in parts.items()}


class Pair:
    """The two points of one line that was read."""

    def __init__(self, files: Files, line: dict[str, Any]):
        self.labels = [line["before"], line["after"]]
        self.ms = [tt_milliseconds(label) for label in self.labels]
        if self.ms[1] - self.ms[0] != 1000:
            raise Refusal(f"line {line['n']}: its labels are not two consecutive seconds")
        self.places = places(files, self.labels, way=False)
        self.values, spreads = library(files, self.labels)
        self.y = [on_the_circle(p.longitude - math.fmod(self.values["true", epoch], 360.0))
                  for p, epoch in zip(self.places, ("before", "after"))]
        self.uncertain = [uncertainty(p, self.values, spreads[epoch], epoch, ms)
                          for p, epoch, ms in zip(self.places, ("before", "after"), self.ms)]
        for parts in self.uncertain:
            if sum(map(Fraction, parts.values())) > Fraction(MOST_UNCERTAIN / 3600.0):
                raise Refusal(f"line {line['n']}: the longitude is less certain than 0.02 arcsecond")
        self.edge = float(Fraction(line["edge_thirds"], 10800))
        p, q = (short_way(y, self.edge) * 3600.0 for y in self.y)
        if not crosses(p, q):
            raise Refusal(f"line {line['n']}: the Moon does not cross the edge between its two seconds")
        self.nutation = min(abs(place.nutation) for place in self.places)
        self.distance = min(abs(short_way(y, self.edge)) for y in self.y)

    def fails(self) -> tuple[str, float] | None:
        if self.nutation < LEAST_NUTATION / 3600.0:
            return "nutation", self.nutation
        if self.distance < LEAST_DISTANCE / 3600.0:
            return "distances", self.distance
        return None

    def point(self, at: int) -> dict[str, Any]:
        y = self.y[at]
        lower, upper, lords = segment_of(y)
        ahead = Fraction(upper) - Fraction(y) < Fraction(y) - Fraction(lower)
        distance = (upper if ahead else lower) - y
        return {"label": self.labels[at], "tt_ms": self.ms[at], "lords": list(lords),
                "edges_bits": [to_bits(lower), to_bits(upper)],
                "distances_bits": [to_bits(y - lower), to_bits(upper - y)],
                "distance_bits": to_bits(distance), "side": "ahead" if distance > 0.0 else "behind"}


def crosses(p: float, q: float) -> bool:
    return -ONE_SECOND < p <= MARGIN and -MARGIN <= q < ONE_SECOND


def agrees(entry: dict[str, Any], nutation: float, distance: float) -> None:
    """⛔ A line's labels are consecutive, and its four answers are these files', but where a number lies within the
    margin of its limit. In arcseconds."""
    edge = Fraction(entry["edge_thirds"], 10800)
    if tt_milliseconds(entry["after"]) - tt_milliseconds(entry["before"]) != 1000:
        raise Refusal(f"line {entry['n']}: its labels are not two consecutive seconds")
    own = {"in_range": all(2000 <= int(entry[at][:4]) <= 2026 for at in ("before", "after")), "own_edge": edge not in WIDER}
    if abs(nutation - LEAST_NUTATION) > MARGIN:
        own["nutation"] = nutation >= LEAST_NUTATION
    if abs(distance - LEAST_DISTANCE) > MARGIN:
        own["distances"] = distance >= LEAST_DISTANCE
    wrong = [name for name, answer in own.items() if entry[name] is not answer]
    if wrong:
        raise Refusal(f"line {entry['n']}: the log says otherwise of {', '.join(wrong)}")


def last_reading(readings: Sequence[dict[str, Any]], line: int) -> dict[str, Any] | None:
    of = [r for r in readings if r["crossing"] == line]
    return max(of, key=lambda r: r["reading"], default=None)


def walk(root: Path, log, readings, line: int, start: str, mean: float) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """The start, and why each line before this one was passed over."""
    before = log[:line - 1]
    labels = [start, *(entry[at] for entry in before for at in ("before", "after"))]
    of_the_pair = precession(tt_milliseconds(log[line - 1]["before"]))
    way = places(Files(root, last_reading(readings, line)["files"]), labels, way=True)
    s = [on_the_circle(p.longitude - math.fmod(mean + math.degrees(precession(tt_milliseconds(label)) - of_the_pair)
                                               + p.nutation, 360.0)) for p, label in zip(way, labels)]
    # ⭐ The first edge is one that a sub-sub has: a sign's own edge, which cuts one, closes none.
    first = next(b for _a, b, _l in SEGMENTS if float(b) > s[0] and is_a_part_s_end(b))
    ahead = float(first) - s[0]
    if first * 10800 != log[0]["edge_thirds"]:
        raise Refusal("the first line of the log is not the first edge after the start")
    behind = s[0] - max((float(b) for b in ENDS if float(b) <= s[0]), default=0.0)
    if min(ahead, behind) * 3600.0 < MARGIN:
        raise Refusal("the start is at the end of its segment")
    entries = []
    for k, entry in enumerate(before):
        edge = Fraction(entry["edge_thirds"], 10800)
        p, q = (short_way(x, float(edge)) * 3600.0 for x in s[1 + 2 * k:3 + 2 * k])
        if not crosses(p, q):
            raise Refusal(f"line {entry['n']}: the Moon does not cross the edge between its two seconds")
        distance = min(abs(p), abs(q))
        nutation = min(abs(x.nutation) for x in way[1 + 2 * k:3 + 2 * k])
        years = [int(entry[at][:4]) for at in ("before", "after")]
        agrees(entry, nutation * 3600.0, distance)
        by, value = "way", None
        if not all(2000 <= year <= 2026 for year in years):
            failed = "in_range"
        elif edge in WIDER:
            failed = "own_edge"
        elif nutation * 3600.0 < LEAST_NUTATION:
            failed, value = "nutation", nutation
        elif distance < FAILS_UNDER:
            failed, value = "distances", distance / 3600.0
        else:
            tried = last_reading(readings, entry["n"])
            if distance >= HOLDS_FROM or tried is None:
                raise Refusal(f"line {entry['n']} is before this one, and nothing shows that it fails")
            found = Pair(Files(root, tried["files"]), entry).fails()
            if found is None:
                raise Refusal(f"line {entry['n']} is before this one, and it is good")
            by, (failed, value) = "comparand", found
        entries.append({"n": entry["n"], "by": by, "failed": failed,
                        "value_bits": None if value is None else to_bits(value)})
    return {"edge_thirds": log[0]["edge_thirds"], "distance_bits": to_bits(ahead)}, entries


#: The edges at which a sub-sub ends: all but the six that a sign cuts through one.
ENDS = {b[0] for a, b in zip(SEGMENTS, SEGMENTS[1:]) if a[2][1:] != b[2][1:]} | {Fraction(360)}


def is_a_part_s_end(edge: Fraction) -> bool:
    return edge in ENDS


def record(root: Path, home: str, line: int, name: str, script: dict[str, str], written: str) -> dict[str, Any]:
    texts = {part: (root / home / part).read_bytes() for part in (RULE, LOG, READINGS)}
    rule = json.loads(texts[RULE])
    log, readings = ([json.loads(x) for x in texts[part].decode("utf-8").splitlines()] for part in (LOG, READINGS))
    if not 1 <= line <= min(len(log), rule["most_lines"]):
        raise Refusal(f"line {line} is not in the log, or is past the rule's last")
    entry, own = log[line - 1], last_reading(readings, line)
    if [x["n"] for x in log] != list(range(1, len(log) + 1)) or own is None:
        raise Refusal(f"the log is not numbered from 1, or line {line} was not read")
    order = sorted(int(x * 10800) for x in ENDS)
    if any(order[(order.index(a["edge_thirds"]) + 1) % len(order)] != b["edge_thirds"] for a, b in zip(log, log[1:])):
        raise Refusal("a line of the log is not the next edge after the one before it")
    pair = Pair(Files(root, own["files"]), entry)
    failed = pair.fails()
    if failed or Fraction(entry["edge_thirds"], 10800) in WIDER or not 2000 <= int(entry["after"][:4]) <= 2026:
        raise Refusal(f"line {line} does not meet the four conditions: {failed[0] if failed else 'edge or range'}")
    agrees(entry, pair.nutation * 3600.0, pair.distance * 3600.0)
    points = [pair.point(0), pair.point(1)]
    if not points[0]["edges_bits"][1] == points[1]["edges_bits"][0] == to_bits(pair.edge):
        raise Refusal("the two points do not share the edge of the log")
    start, passed = walk(root, log, readings, line, rule["start_utc"], pair.values["mean", "before"])
    replaced = [{"crossing": a["crossing"], "reading": a["reading"], "kind": b["fault"]["kind"]} for a in readings
                for b in readings if (b["crossing"], b["reading"]) == (a["crossing"], a["reading"] + 1)]
    uncertain = [{**{k: to_bits(x) for k, x in parts.items()},
                  "total": to_bits(rounded_up(sum(map(Fraction, parts.values()))))} for parts in pair.uncertain]
    return {"schema": SCHEMA, "golden": name, "written": written, "script": script,
            "rule": digest(texts[RULE]), "log": digest(texts[LOG]), "attempts": digest(texts[READINGS]),
            "crossing": line, "reading": own["reading"], "spoiled": replaced, "start": start, "passed_over": passed,
            "points": points, "uncertainty": uncertain,
            "precession_bits": {"routine": "iauP06e", **{epoch: to_bits(math.degrees(precession(ms)))
                                                         for epoch, ms in zip(("before", "after"), pair.ms)}}}


def text_of(made: dict[str, Any]) -> bytes:
    """Two lines: the record, and the digest of its line."""
    first = (json.dumps(made, separators=(",", ":")) + "\n").encode("ascii")
    return first + (json.dumps({"sha256": digest(first)}, separators=(",", ":")) + "\n").encode("ascii")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--root", required=True, type=Path)
    parser.add_argument("--home", required=True)
    parser.add_argument("--line", required=True, type=int, help="the line of the log that is the pair")
    parser.add_argument("--name", required=True, help="what the record says it is of")
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args(argv)
    generator = generator_for(SCRIPT)
    script = {"repo": generator.repo, "path": generator.script, "commit": generator.commit,
              "sha256": digest(SCRIPT.read_bytes())}
    if args.out.exists():
        raise Refusal(f"{args.out} exists; a record is written once")
    text = text_of(record(args.root, args.home, args.line, args.name, script, today()))
    with args.out.open("xb") as out:
        out.write(text)
    print(f"{digest(text)}  {args.out}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Refusal as exc:
        print(f"REFUSED: {exc}", file=sys.stderr)
        raise SystemExit(2)
