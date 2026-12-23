"""R1 — the Moon's apparent geocentric state at whole seconds of UTC that a log of crossings names.

A log (JSONL, one object for each crossing: its number ``n`` and the two labels ``before`` and ``after``, consecutive
seconds of UTC) is read by its digest. The instants are taken from it by one of two choices: ``pair``, the two labels
of one line; ``way``, a start label and then both labels of every line before that one. The publisher's ephemeris
service is asked, from the geocentre, for the Moon's (301) state in the ICRF with light-time and stellar aberration at
each instant, and every value is written down as printed, with its bit pattern.

* ⭐ **The time argument is worked out here, from the label alone**, in exact rational numbers: TT is the label, plus
  the leap seconds of the published table typed below, plus 32.184 s; TDB is TT plus the series of USNO Circular 179,
  equation 2.6. ``tt_parts`` are the day that begins at midnight and its fraction, each rounded once; ``jd_tdb`` is
  the one double nearest to TDB. ⛔ A label outside the table's years is refused, and so is one that does not exist.
* ⭐ Each row carries its label, its two TT parts and its TDB instant, so this file is the time-argument file of what is
  computed at the same instants: the others read their instants from here, by this file's digest.
* ⭐ **The echo.** The instants are finer than the 9 decimals of a day and the 0.0001 s that the service prints. They are
  sent as their exact decimals; each line must come back within half a printed unit of its own instant, and one step of
  the day number (2^-31 day) more. ⚠ That is what was printed, not proof of what was computed with.
* ⭐ Everything else is the geocentric grid's, by import: the request, the response's split, every statement that an
  answer is held to, the live and the cache-read paths.
* ⛔ ``reference_only``, no budget row. ⛔ **Recorder, never explainer.**

Usage:
    python generators/r1_moon_at_labels.py --log FILE --log-sha256 HEX --line N (--pair | --way --start LABEL)
        --out FILE --record FILE [--cache DIR] [--from-cache] [--plan-only]
"""

from __future__ import annotations

import argparse
import dataclasses
import datetime
import hashlib
import json
import math
import re
import shutil
import sys
import tempfile
import time
from dataclasses import dataclass
from decimal import Decimal
from fractions import Fraction
from pathlib import Path
from typing import Callable, Sequence

HERE = Path(__file__).resolve().parent
sys.dont_write_bytecode = True
for _path in (str(HERE.parent / "src"), str(HERE)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from saakshi import service  # noqa: E402
from saakshi.acquisition import USER_AGENT, AcquisitionError, retrieve  # noqa: E402
from saakshi.fixture import Header, bits, describe_reserved_names, patterned, write_jsonl  # noqa: E402
from saakshi.provenance import generator_for, host_record, today  # noqa: E402
from saakshi.service import ServiceFormatError  # noqa: E402

import r1_geocentric_vectors as grid  # noqa: E402

SCRIPT = "generators/r1_moon_at_labels.py"
CACHE_SUBDIRECTORY = "r1-moon-at-labels"
CENTER = "500@399"
TARGET = {"command": "301", "label": "Moon", "point": "body_centre"}
CORRECTION = "LT+S"
#: ⚠ An instant is up to 39 characters long; so many go in one request that its list stays shorter than one already
#: answered whole.
CHUNK = 20
Refusal = grid.Refusal

#: TAI - UTC in whole seconds from the date on (IERS Bulletin C; the table ends before the first date after it).
LEAP_SECONDS: tuple[tuple[tuple[int, int, int], int], ...] = (
    ((1999, 1, 1), 32), ((2006, 1, 1), 33), ((2009, 1, 1), 34), ((2012, 7, 1), 35), ((2015, 7, 1), 36),
    ((2017, 1, 1), 37),
)
LAST_YEAR = 2026
#: TT - TAI.
TT_MINUS_TAI = Fraction(32184, 1000)
#: TDB - TT in seconds: ``(amplitude, rate, phase)``, the argument in radians with t in Julian centuries of TT since
#: J2000.0; the last term's amplitude is multiplied by t. USNO Circular 179 (2005), equation 2.6.
TDB_TERMS: tuple[tuple[float, float, float], ...] = (
    (0.001657, 628.3076, 6.2401), (0.000022, 575.3385, 4.2970), (0.000014, 1256.6152, 6.1969),
    (0.000005, 606.9777, 4.0212), (0.000005, 52.9691, 0.4444), (0.000002, 21.3299, 5.5431),
)
TDB_TERM_BY_T = (0.000010, 628.3076, 4.2490)
LABEL = re.compile(r"(\d{4})-(\d\d)-(\d\d)T(\d\d):(\d\d):(\d\d)")
#: What the echo may be from its instant: half of the unit printed, and one step of the day number.
STEP = Fraction(1, 2 ** 31)


def leap_seconds(day: datetime.date) -> int:
    """TAI - UTC on this day of UTC."""
    if not datetime.date(*LEAP_SECONDS[0][0]) <= day <= datetime.date(LAST_YEAR, 12, 31):
        raise Refusal(f"{day} is outside the years of the leap-second table typed here")
    return [seconds for start, seconds in LEAP_SECONDS if datetime.date(*start) <= day][-1]


def tt_of(label: str) -> Fraction:
    """The label's TT as an exact Julian day number."""
    found = LABEL.fullmatch(label)
    if not found:
        raise Refusal(f"{label!r} is not a whole second of UTC")
    year, month, date, hour, minute, second = map(int, found.groups())
    try:
        day = datetime.date(year, month, date)
    except ValueError:
        raise Refusal(f"{label!r} is not a date") from None
    is_leap = (hour, minute, second) == (23, 59, 60)
    if hour > 23 or minute > 59 or second > 59 and not is_leap:
        raise Refusal(f"{label!r} is not a time of day")
    if is_leap and leap_seconds(day + datetime.timedelta(days=1)) != leap_seconds(day) + 1:
        raise Refusal(f"{label!r}: no second was inserted at the end of that day")
    midnight = Fraction(day.toordinal()) + Fraction(3442849, 2)  # day 1 is JD 1721425.5
    seconds = hour * 3600 + minute * 60 + second + leap_seconds(day) + TT_MINUS_TAI
    return midnight + seconds / 86400


def tdb_minus_tt(tt: Fraction) -> float:
    """In seconds."""
    t = float((tt - 2451545) / 36525)
    amplitude, rate, phase = TDB_TERM_BY_T
    return math.fsum([a * math.sin(r * t + p) for a, r, p in TDB_TERMS] + [amplitude * t * math.sin(rate * t + phase)])


@dataclass(frozen=True)
class Instant:
    label: str
    tt_parts: tuple[float, float]
    jd_tdb: float

    def epoch(self) -> grid.Epoch:
        return grid.Epoch(jd_tdb=self.jd_tdb, reasons=[self.label])


def instant(label: str) -> Instant:
    tt = tt_of(label)
    midnight = Fraction(math.floor(tt - Fraction(1, 2))) + Fraction(1, 2)
    return Instant(label=label, tt_parts=(float(midnight), float(tt - midnight)),
                   jd_tdb=float(tt + Fraction(tdb_minus_tt(tt)) / 86400))


def labels_of(log: bytes, line: int, start: str | None) -> list[str]:
    """The pair of one line, or with a start its way: the start, then both labels of every line before it."""
    lines = [json.loads(text) for text in log.decode("utf-8").splitlines()]
    if [entry.get("n") for entry in lines] != list(range(1, len(lines) + 1)):
        raise Refusal("the log's lines are not numbered from 1 without a gap")
    if not 1 <= line <= len(lines):
        raise Refusal(f"the log has no line {line}")
    if start is None:
        return [lines[line - 1][at] for at in ("before", "after")]
    return [start, *(entry[at] for entry in lines[:line - 1] for at in ("before", "after"))]


def instants_of(labels: Sequence[str]) -> list[Instant]:
    out = [instant(label) for label in labels]
    if any(a.jd_tdb >= b.jd_tdb for a, b in zip(out, out[1:])):
        raise Refusal("the labels do not rise")
    return out


def exact_decimal(jd: float) -> str:
    return format(Decimal(jd), "f")


def echoed(fields: tuple[str, ...], jd: float) -> bool:
    """Whether a line's Julian date and its calendar date are this instant's, as near as they are printed."""
    if not re.fullmatch(r"\d{7}\.\d{9}", fields[0].strip()):
        return False
    try:
        moment = datetime.datetime.strptime(fields[1].strip(), "A.D. %Y-%b-%d %H:%M:%S.%f")
    except ValueError:
        return False
    calendar = Fraction(4881175, 2) + Fraction((moment - datetime.datetime(1970, 1, 1))
                                               // datetime.timedelta(microseconds=1), 86400 * 10 ** 6)
    return (abs(Fraction(fields[0].strip()) - Fraction(jd)) <= Fraction(1, 2 * 10 ** 9) + STEP
            and abs(calendar - Fraction(jd)) <= Fraction(1, 2 * 10 ** 4 * 86400) + STEP)


def plan(instants: Sequence[Instant]) -> list[dict]:
    epochs = [i.epoch() for i in instants]
    pieces = [epochs[k:k + CHUNK] for k in range(0, len(epochs), CHUNK)]
    return [{"request_id": f"{grid.CORRECTION_SLUGS[CORRECTION]}-{TARGET['command']}-c{k:02d}", "correction": CORRECTION,
             "target": TARGET, "chunk": k, "instants": piece,
             "query": {**grid.query_for(command=TARGET["command"], center=CENTER, correction=CORRECTION, instants=piece),
                       "TLIST": "'" + ",".join(exact_decimal(e.jd_tdb) for e in piece) + "'"}}
            for k, piece in enumerate(pieces)]


def read(requests: list[dict], *, cache: Path, digest: str, from_cache: bool,
         sleep: Callable[[float], None] = time.sleep, fetch: Callable[..., object] = retrieve):
    """Every request in order, one at a time, each answer held before the next is sent."""
    out, version = [], None
    for index, request in enumerate(requests):
        stem = cache / CACHE_SUBDIRECTORY / f"epochs_{digest[:16]}_by_{CHUNK}" / f"c{request['chunk']:02d}"
        if from_cache:
            got = grid.read_cached(request, stem)
        else:
            if index:
                sleep(grid.REQUEST_INTERVAL_SECONDS)
            stem.parent.mkdir(parents=True, exist_ok=True)
            got = grid.read_live(request, stem, sleep=sleep, fetch=fetch)
        response = grid.split(got.payload, query=request["query"])
        version = grid.hold(response, request, center=CENTER, version=version, echoed=echoed)
        out.append((request, got, response))
        print(f"  {request['request_id']}: {len(response.data_rows)} instants, interface {version}, resource "
              f"{got.resource_sha256[:12]}... ({got.kind})", flush=True)
    return out, version


def rows(answered, instants: Sequence[Instant]) -> list[dict]:
    """The grid's rows, each with its label and its TT parts beside it."""
    own = {bits(i.jd_tdb): i for i in instants}
    out = []
    for row in grid.rows_for(answered, center=CENTER):
        i = own.pop(row["jd_tdb_bits"])
        out.append({**row, "label": i.label, **patterned("tt_parts", list(i.tt_parts))})
    if own:
        raise Refusal(f"{len(own)} instants have no row")
    return out


def header_for(answered, instants: Sequence[Instant], *, version: str, generator, asked: dict) -> Header:
    first = answered[0][2]
    section = f"state_{grid.CORRECTION_SLUGS[CORRECTION]}"
    return Header(
        fixture_kind="numeric_pin", reference="R1", generator=generator, generated=today(),
        title="The Moon's apparent geocentric ICRF state at whole seconds of UTC named by a log",
        oracle={
            "publisher": "JPL Solar System Dynamics", "service": "Horizons", "endpoint": service.ENDPOINT,
            "user_agent": USER_AGENT, "interface": {"source": grid.EXPECTED_INTERFACE_SOURCE, "version": version},
            "acquired_on": sorted({g.acquired_on for _r, g, _s in answered}),
            "solutions_that_answered": sorted({s.service_state["target_solution"] for _r, _g, s in answered}),
            "the_service_on_each_correction": [
                {"vec_corr": CORRECTION, "output_type": first.stated["output_type"],
                 "aberrations_and_corrections": first.correction_paragraph}],
            "time_scale_statement": first.time_statement,
        },
        request={
            "endpoint": service.ENDPOINT, "user_agent": USER_AGENT,
            "common_query": [{"parameter": k, "value": v} for k, v in sorted(grid.COMMON_QUERY.items())],
            "center": {"command": CENTER, **grid.CENTERS[CENTER]}, "targets": [dict(TARGET)],
            "corrections": [{"vec_corr": CORRECTION, "documented_as": grid.CORRECTIONS[CORRECTION]}],
            "instants": {**asked, "count": len(instants),
                         "set_sha256": grid.epoch_set_digest([i.epoch() for i in instants]), "chunk_size": CHUNK},
            "time": {"tt": "the label, plus the leap seconds, plus 32.184 s, in exact rational numbers",
                     "leap_seconds": [{"from": "%04d-%02d-%02d" % start, "tai_minus_utc_s": s}
                                      for start, s in LEAP_SECONDS],
                     "tdb": "TT plus the seven terms of USNO Circular 179, equation 2.6; the one double nearest to it"},
            "queries": [{"request_id": r["request_id"], "query": [{"parameter": k, "value": v}
                                                                  for k, v in sorted(r["query"].items())],
                         "resource_sha256": g.resource_sha256} for r, g, _s in answered],
            "one_at_a_time": True,
        },
        classification={section: {"class": "reference_only"}},
        section_units={section: {"value": list(grid.SECTION_UNITS)}},
        row_schema={"value": "THE PIN — the nine printed values in `component_order`",
                    "component_order": list(grid.COMPONENTS),
                    "label": "the whole second of UTC",
                    "tt_parts": "its TT: the day that begins at midnight, and the fraction — `tt_parts_bits` is the value",
                    "jd_tdb": "the instant asked, one double — ⚠ display; `jd_tdb_bits` is the value"},
        summary={"rows": len(instants), "requests": len(answered), "host": host_record()},
        notes=["⛔ reference_only, with no band and no budget row.",
               "⭐ The service prints a Julian date to 9 decimals and a calendar date to 0.0001 s; these instants are finer, "
               "and were sent as their exact decimals. Each line was held to its instant as near as both are printed. ⚠ "
               "That is what was printed, not proof of what was computed with.",
               service.REPRODUCIBILITY_CONDITION, service.ACQUISITION_LIMIT],
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--log", required=True, type=Path)
    parser.add_argument("--log-sha256", required=True)
    parser.add_argument("--line", required=True, type=int)
    which = parser.add_mutually_exclusive_group(required=True)
    which.add_argument("--pair", action="store_true", help="the two labels of the line")
    which.add_argument("--way", action="store_true", help="the start, and both labels of every line before it")
    parser.add_argument("--start", help="with --way: the start's label")
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--record", required=True, type=Path, help="the record of the acquisition")
    parser.add_argument("--cache", default=HERE.parent / "cache", type=Path)
    parser.add_argument("--from-cache", action="store_true", help="read the copies a live run kept; send nothing")
    parser.add_argument("--plan-only", action="store_true", help="print the requests; send nothing")
    args = parser.parse_args(argv)
    if args.way != (args.start is not None):
        raise Refusal("--start belongs to --way, and --way needs it")
    generator = None if args.plan_only else generator_for(HERE / Path(SCRIPT).name)
    print(describe_reserved_names())
    log = args.log.read_bytes()
    if hashlib.sha256(log).hexdigest() != args.log_sha256:
        raise Refusal("the log is not the one named")
    instants = instants_of(labels_of(log, args.line, args.start))
    digest = grid.epoch_set_digest([i.epoch() for i in instants])
    requests = plan(instants)
    longest = max(len(service.build_url(r["query"])) for r in requests)
    print(f"{len(instants)} instants (set {digest[:16]}), {len(requests)} requests, the longest address {longest} "
          f"characters; as {USER_AGENT}", flush=True)
    if args.plan_only:
        return 0
    for path in (args.out, args.record):
        if path.exists():
            raise Refusal(f"{path} exists; a record is never overwritten")
    answered, version = read(requests, cache=args.cache, digest=digest, from_cache=args.from_cache)
    kind = "cache_read" if args.from_cache else "live_request"
    asked = {"rule": "both labels of one line of the log" if args.pair else
             "the start, and both labels of every line of the log before the one named",
             "log_sha256": args.log_sha256, "line": args.line, **({} if args.pair else {"start": args.start}),
             "labels": [i.label for i in instants]}
    header = header_for(answered, instants, version=version, generator=generator, asked=asked)
    # ⭐ Both files are made elsewhere and come to their places together.
    with tempfile.TemporaryDirectory(prefix="moon-at-labels-") as made:
        values, how = Path(made) / args.out.name, Path(made) / f"record-{args.record.name}"
        written = write_jsonl(values, header, rows(answered, instants))
        values_sha256 = hashlib.sha256(values.read_bytes()).hexdigest()
        record = grid.build_acquisition_header(kind=kind, values_sha256=values_sha256, generator=generator, version=version)
        record = dataclasses.replace(
            record, title="How the Moon's states at whole seconds of UTC were obtained",
            oracle={**record.oracle, "values_file": {"path": args.out.name, "sha256": values_sha256}})
        write_jsonl(how, record, grid.acquisition_rows(answered, kind=kind))
        for source, place in ((values, args.out), (how, args.record)):
            place.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, place)
    print(f"wrote {written} rows -> {args.out} (sha256 {values_sha256[:16]}...); record ({kind}) -> {args.record}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (Refusal, ServiceFormatError, AcquisitionError) as exc:
        print(f"REFUSED: {exc}", file=sys.stderr)
        raise SystemExit(2)
