"""The seconds of UTC between which the Moon crosses each edge of a division of the sidereal circle, in order.

``search`` begins at a start label, finds one crossing after another, and writes one line for each: its number, the
edge, the last whole second before it, the first one not before it, and four yes-or-no answers. It ends with the line
that is the last of the number asked for with four times yes, or with the end of 2026.

* **The division**, typed here from its definition: 27 stars of 13 1/3 degrees; each cut in nine parts by the lords'
  periods of 120 years, beginning with the star's own lord; each part cut in nine in the same way. The 2187 edges are
  whole thirds of an arcsecond. The edge at 0 is written 3888000.
* **The four answers**: ``in_range``, both labels are of 2000 to 2026; ``nutation``, the nutation in longitude is at
  least 10 arcseconds in size at both; ``own_edge``, the edge is none of a sign, a star, a quarter of a star or a part
  of the first cut; ``distances``, the Moon is at least 0.1 arcsecond from the edge at both.
* **The Moon**: the short-span kernel, read by jplephem, with light-time and stellar aberration; the equator and equinox
  of date by the IAU SOFA library; less the ephemeris library's ayanamsha of the mode ``krishnamurti``, with nutation.
* ⛔ **No longitude and no distance is written or printed**: a line says where to look, never what is there.
* ⛔ ``--start`` has no default, and a log that exists is never written again.

``describe`` prints, as one JSON object, this program's identity and what it reads, by name, version and digest.

Usage (a clean tree):
    python generators/moon_edge_search.py search --start LABEL --stop-after-good N OPTIONS --out FILE
    python generators/moon_edge_search.py describe OPTIONS
    OPTIONS: --kernel FILE --sofa-build DIR --sofa-source DIR --sofa-tarball FILE --ephe-path DIR
"""

from __future__ import annotations

import argparse
import datetime
import json
import math
import re
import sys
import tempfile
from fractions import Fraction
from pathlib import Path
from typing import Any, Callable, Iterator, Sequence

HERE = Path(__file__).resolve().parent
sys.dont_write_bytecode = True
for _path in (HERE.parent / "src", HERE):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

import convention_grid as grid  # noqa: E402
import r7_frame_of_date as frame  # noqa: E402
from convention_sections import CONSTANT, Process, Session  # noqa: E402

from saakshi.fixture import bits  # noqa: E402
from saakshi.kernels import PINS, KernelIdentityError, sha256_file, verify  # noqa: E402
from saakshi.provenance import generator_for  # noqa: E402

SCRIPT = HERE / "moon_edge_search.py"
MODE = "krishnamurti"
KERNEL = "de440s.bsp"

THIRDS = 10800  # in a degree
CIRCLE = 360 * THIRDS
STAR, SIGN = CIRCLE // 27, CIRCLE // 12
#: Years of each lord in the order of the stars, from the first star's lord on.
PERIODS = (7, 20, 6, 10, 7, 18, 16, 19, 17)
LAST_YEAR, FIRST_YEAR = 2026, 2000
LEAST_NUTATION, LEAST_DISTANCE = 10.0, 0.1

LIGHT_KM_S = 299792.458
DAY = 86400
#: ``(first day in UTC, TAI - UTC)``, IERS Bulletin C.
LEAPS = (("1999-01-01", 32), ("2006-01-01", 33), ("2009-01-01", 34), ("2012-07-01", 35), ("2015-07-01", 36),
         ("2017-01-01", 37))


class Refusal(Exception):
    """A condition under which nothing may be written."""


# ======================================================================================
# The division
# ======================================================================================


def cut(start: int, width: int, lord: int) -> Iterator[tuple[int, int, int]]:
    """The nine parts of one part: ``(start, width, lord)``."""
    for k in range(9):
        own = (lord + k) % 9
        wide = Fraction(width * PERIODS[own], 120)
        if wide.denominator != 1:
            raise Refusal("an edge that is no whole third of an arcsecond")
        yield start, wide.numerator, own
        start += wide.numerator


def division() -> tuple[list[int], frozenset[int]]:
    """The edges that close the 2187 parts, ascending to 3888000; and those of them that a wider cut has too."""
    ends, wider = [], set(range(STAR // 4, CIRCLE + 1, STAR // 4)) | set(range(SIGN, CIRCLE + 1, SIGN))
    for star in range(27):
        for start, width, lord in cut(star * STAR, STAR, star % 9):
            wider.add(start + width)
            ends += [a + b for a, b, _lord in cut(start, width, lord)]
    if len(ends) != 2187 or ends[-1] != CIRCLE or sorted(set(ends)) != ends:
        raise Refusal("the division is not 2187 parts of the circle")
    return ends, frozenset(wider & set(ends))


# ======================================================================================
# Time: whole seconds of UTC, counted without a gap
# ======================================================================================


def _day_number(day: str) -> int:
    return datetime.date.fromisoformat(day).toordinal() - datetime.date(2000, 1, 1).toordinal()


def _first_second(day: str, ahead: int) -> int:
    """The count of a day's first second: TT since J2000.0, less 0.184 s, in whole seconds."""
    return _day_number(day) * DAY - DAY // 2 + ahead + 32


def count_of(label: str) -> int:
    """⭐ One for each second of UTC, a leap second too, one TT second apart."""
    if not re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d", label):
        raise Refusal(f"{label!r} is not a whole second of UTC")
    day, clock = label.split("T")
    if day < LEAPS[0][0] or day > f"{LAST_YEAR + 1}-01-01":
        raise Refusal(f"{label!r} is outside the leap seconds typed here")
    try:
        datetime.date.fromisoformat(day)
    except ValueError:
        raise Refusal(f"{label!r} is not a date") from None
    hour, minute, second = map(int, clock.split(":"))
    count = _first_second(day, [ahead for first, ahead in LEAPS if first <= day][-1]) + hour * 3600 + minute * 60 + second
    if label_of(count) != label:
        raise Refusal(f"{label!r} does not exist")
    return count


def label_of(count: int) -> str:
    """The label of a second by its count."""
    ahead = LEAPS[0][1]
    for first, now in LEAPS[1:]:
        begins = _first_second(first, now)
        if count == begins - 1:
            before = datetime.date.fromisoformat(first) - datetime.timedelta(days=1)
            return f"{before.isoformat()}T23:59:60"
        if count >= begins:
            ahead = now
    day, second = divmod(count + DAY // 2 - ahead - 32, DAY)
    date = datetime.date(2000, 1, 1) + datetime.timedelta(days=day)
    return f"{date.isoformat()}T{second // 3600:02d}:{second // 60 % 60:02d}:{second % 60:02d}"


def tt_parts(count: int) -> tuple[float, float]:
    day, rest = divmod(count * 1000 + 184 + DAY * 500, DAY * 1000)
    return 2451544.5 + day, rest / (DAY * 1000)


# ======================================================================================
# The Moon
# ======================================================================================


class Kernel:
    """The geocentric direction of the Moon with light-time and aberration, in the kernel's axes."""

    def __init__(self, path: Path):
        from jplephem.spk import SPK

        self.spk = SPK.open(str(path))

    def _state(self, body: int, day: float, fraction: float):
        """Position in km and velocity in km/s, relative to the solar-system barycentre."""
        total = [0.0] * 6
        for pair in ((0, 3), (3, body)):
            place, speed = self.spk[pair].compute_and_differentiate(day, fraction)
            total = [a + float(b) for a, b in zip(total, [*place, *(speed / DAY)])]
        return total

    def direction(self, day: float, fraction: float) -> tuple[float, float, float]:
        """At an instant in TDB, given in two parts."""
        earth = self._state(399, day, fraction)
        away = 1.28
        for _ in range(4):
            moon = self._state(301, day, fraction - away / DAY)
            line = [m - e for m, e in zip(moon[:3], earth[:3])]
            away = math.hypot(*line) / LIGHT_KM_S
        unit = [x / math.hypot(*line) for x in line]
        beta = [v / LIGHT_KM_S for v in earth[3:]]
        along = sum(u * b for u, b in zip(unit, beta))
        inverse = math.sqrt(1.0 - sum(b * b for b in beta))
        return tuple((inverse * u + (1.0 + along / (1.0 + inverse)) * b) / (1.0 + along)
                     for u, b in zip(unit, beta))


def tdb_minus_tt(count: int) -> float:
    """In seconds, by its two largest terms (USNO Circular 179, equation 2.6): the Moon moves 0.00002 arcsecond in the rest."""
    t = count / DAY / 36525
    return 0.001657 * math.sin(628.3076 * t + 6.2401) + 0.000022 * math.sin(575.3385 * t + 4.2970)


class Sky:
    """``(arcseconds on the sidereal circle, nutation in longitude in arcseconds)`` at any whole second."""

    def __init__(self, kernel: Kernel, driver: Path, process: Process):
        self.kernel, self.driver, self.process = kernel, driver, process
        process.set(CONSTANT[MODE])

    def at(self, counts: Sequence[int]) -> list[tuple[float, float]]:
        parts = [tt_parts(count) for count in counts]
        frames = frame.run_at_tt_driver(self.driver, [
            {"tt_parts_bits": [bits(x) for x in two], "jd_tdb": sum(two)} for two in parts])
        out = []
        for count, (day, fraction), one in zip(counts, parts, frames):
            unit = self.kernel.direction(day, fraction + tdb_minus_tt(count) / DAY)
            x, y, z = (sum(frame.value_of(one[f"r{i}{j}"]) * unit[j] for j in range(3)) for i in range(3))
            tilt = frame.value_of(one["true_obliquity"])
            place = math.degrees(math.atan2(math.cos(tilt) * y + math.sin(tilt) * z, x))
            less = grid.unbits(self.process.ayanamsha("get_ayanamsa_ex", day + fraction, 0, {"c": "search"}))
            out.append((((place - less) % 360.0) * 3600.0, math.degrees(frame.value_of(one["dpsi"])) * 3600.0))
        self.process.calls.clear()
        return out


# ======================================================================================
# The search
# ======================================================================================

At = Callable[[Sequence[int]], list[tuple[float, float]]]


def _ahead(place: float, edge: int) -> float:
    """From a place to an edge, the short way, in arcseconds."""
    return (edge / 3.0 - place + 648000.0) % 1296000.0 - 648000.0


def crossing(at: At, edge: int, count: int) -> tuple[int, list[tuple[float, float]]]:
    """The last second before the edge, near ``count``, with what is there and one second on: ``(way to the edge,
    nutation)``."""
    speed = 0.55
    for _ in range(40):
        near = [count - 1, count, count + 1, count + 2]
        found = [(_ahead(place, edge), nutation) for place, nutation in at(near)]
        for k in range(3):
            if found[k][0] > 0.0 >= found[k + 1][0]:
                return near[k], found[k:k + 2]
        speed = (found[0][0] - found[3][0]) / 3.0
        if not 0.4 < speed < 0.75:
            raise Refusal(f"the Moon moves {speed!r} arcseconds a second")
        step = math.floor(found[1][0] / speed)
        count += step if step else (1 if found[1][0] > 0.0 else -1)
    raise Refusal("a crossing was not found in 40 steps")


def crossings(at: At, start: int) -> Iterator[dict[str, Any]]:
    """Every edge crossed after the start, in order, to the end of the last year. ⛔ The start itself is not one."""
    ends, wider = division()
    first = at([start])[0][0]
    edge = next(k for k, end in enumerate(ends) if first < end / 3.0)
    count, place, n = start, first, 0
    while True:
        thirds = ends[edge]
        way = _ahead(place, thirds)
        count, two = crossing(at, thirds, count + math.floor(way / 0.55))
        labels = [label_of(count), label_of(count + 1)]
        if count < start:
            raise Refusal("the first edge was crossed before the start")
        if int(labels[1][:4]) > LAST_YEAR:
            return
        n += 1
        yield {"n": n, "edge_thirds": thirds, "before": labels[0], "after": labels[1],
               "in_range": all(FIRST_YEAR <= int(label[:4]) <= LAST_YEAR for label in labels),
               "nutation": all(abs(nutation) >= LEAST_NUTATION for _way, nutation in two),
               "own_edge": thirds not in wider,
               "distances": all(abs(way) >= LEAST_DISTANCE for way, _nutation in two)}
        place, edge = (thirds / 3.0) % 1296000.0, (edge + 1) % len(ends)


def is_good(line: dict[str, Any]) -> bool:
    return all(line[name] for name in ("in_range", "nutation", "own_edge", "distances"))


# ======================================================================================
# The run
# ======================================================================================


def references(args: argparse.Namespace) -> dict[str, Any]:
    """What is read, each held to its pin, by name, version and digest."""
    import jplephem
    import swisseph

    library, binding = grid.require_binding()
    pin = verify(args.kernel, PINS[KERNEL])
    if sha256_file(args.sofa_tarball) != frame.TARBALL_SHA256:
        raise Refusal("the SOFA distribution is not the pinned one")
    build = frame.read_build(args.sofa_build, args.sofa_source)
    files = grid.require_data_directory(args.ephe_path.resolve())["files"]
    generator = generator_for(SCRIPT)
    return {
        "library": {"version": library, "binding": "pyswisseph", "binding_version": binding,
                    "data_files": [{"name": f["dataset"], "sha256": f["sha256"]} for f in files]},
        "program": {"repo": generator.repo, "path": generator.script, "commit": generator.commit,
                    "sha256": sha256_file(SCRIPT)},
        "references": [
            {"name": KERNEL, "version": "DE440", "sha256": pin.sha256},
            {"name": "sofa_c-20231011.tar.gz", "version": frame.RELEASE, "sha256": frame.TARBALL_SHA256},
            {"name": "pyswisseph", "version": binding, "sha256": sha256_file(Path(swisseph.__file__))},
            {"name": "jplephem", "version": jplephem_version(),
             "sha256": sha256_file(Path(jplephem.__file__).with_name("spk.py"))}],
        "sofa_build": build,
    }


def jplephem_version() -> str:
    from importlib.metadata import version

    return version("jplephem")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("search", "describe"):
        command = commands.add_parser(name)
        for option in ("--kernel", "--sofa-build", "--sofa-source", "--sofa-tarball", "--ephe-path"):
            command.add_argument(option, required=True, type=Path)
        if name == "search":
            command.add_argument("--start", required=True, help="YYYY-MM-DDTHH:MM:SS, UTC")
            command.add_argument("--stop-after-good", required=True, type=int)
            command.add_argument("--out", required=True, type=Path)
    args = parser.parse_args(argv)
    read = references(args)
    print(json.dumps({k: v for k, v in read.items() if k != "sofa_build"}, indent=1))
    if args.command == "describe":
        return 0
    if args.out.exists():
        raise Refusal(f"{args.out} exists; the search is run once")
    if not args.out.parent.is_dir():
        raise Refusal(f"{args.out.parent} is no directory")
    start = count_of(args.start)
    with tempfile.TemporaryDirectory(prefix="edge-search-") as root:
        empty, work = Path(root).resolve() / "empty", Path(root).resolve() / "work"
        empty.mkdir()
        work.mkdir()
        driver, _built = frame.build_at_tt_driver(args.sofa_build, args.sofa_source, work)
        session = Session({"empty": str(empty), "pinned": str(args.ephe_path.resolve())}, str(work), 1)
        with Process(session, "search", "absent") as process:
            sky, good, lines = Sky(Kernel(args.kernel), driver, process), 0, []
            for line in crossings(sky.at, start):
                lines.append(json.dumps(line, separators=(",", ":")) + "\n")
                good += is_good(line)
                if good == args.stop_after_good:
                    break
        grid.require_empty(empty, "empty directory")
    # ⭐ Written once and whole: a refusal before this leaves nothing.
    with args.out.open("x", encoding="ascii", newline="\n") as out:
        out.writelines(lines)
    print(f"{len(lines)} lines, {good} with four times yes; {sha256_file(args.out)}  {args.out.name}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (Refusal, grid.Refusal, frame.Refusal, KernelIdentityError) as exc:
        print(f"REFUSED: {exc}", file=sys.stderr)
        raise SystemExit(2)
