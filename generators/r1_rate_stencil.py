"""R1 — Mercury's apparent geocentric state at the two stencil points around each instant of an earlier lattice.

An earlier values file of this repository (named by its digest) declares a lattice of TDB Julian days ``k/16``. Each
lattice instant is written as a two-part TT Julian date ``(day, fraction)`` by **one declared reading**, named on the
command line (a split of the lattice number itself, or the parts a time-argument file names by its digest); around it, two stencil points are formed, ``(day, fraction + 2^-8)`` and ``(day, fraction - 2^-8)``,
each by one IEEE-754 addition to the fraction, ⛔ with no normalisation (moving magnitude between the parts would
change the bits). The publisher's ephemeris service is then asked, from the geocentre, for Mercury's (199) state in
the ICRF with light-time and stellar aberration, at each stencil point's instant, and every value is written down
as printed, with its bit pattern.

* ⭐ **Every instant's bits are written on its row**: the two TT parts, the instant asked (their exact sum, as a TDB
  Julian date), the lattice instant it stands beside and that instant's two parts, which side it is, and the
  represented difference of the pair's fractions (``fraction+ - fraction-``, ⛔ never ``2 * 2^-8``). The file is its
  own time-argument file: one row per instant, each carrying its two TT parts.
* ⭐ **The instant asked** is, under a split reading, the exact sum of the two parts; under the given reading, the
  lattice instant plus or minus 2^-8 (one exact addition), which the time-argument file's own conversion of the
  point's two TT parts must give as one double, bit for bit. ⛔ Refused unless exact and an exact 256th of a day (what
  the service's 9-decimal echo holds bit for bit). ⛔ No conversion between time scales is made here; the reading
  named relates the parts to the instant.
* ⭐ **The step is an argument** (``--step-exponent n``: 2^-n of a day, 8 unless named; what is said of 2^-8 and of a
  256th above holds of 2^-n and of a 2^n-th). ⭐ At a step finer than 2^-8 the service's 9 decimals cannot hold the
  instant: each line is then held to the exact instant **rounded to 9 decimals**, and its calendar date to the exact
  instant rounded to the 0.0001 s it prints. ⚠ That is what was printed, not proof of what was computed with.
* ⭐ **The bodies are an argument too** (``--steps 10=13,301=8,...``: each body's own step, in the grid's order of
  bodies; Mercury alone at ``--step-exponent`` unless named). Every body is asked at every lattice instant plus and
  minus **its own** step, body by body; the header says each body's step, and each row its body. The instants in one
  request are then named as well (``--chunk-size``). The given reading takes one time-argument file for each distinct
  step, in the order the steps are first named.
* ⭐ **Everything else is the geocentric grid's, by import**: the request (frame, system, scale, units, table), the
  response's split, every statement each answer is held to (DE441 for the body and the centre; every instant echoed),
  the live and cache-read paths.
* ⛔ **No rate is formed here.** The rows are states at stencil instants; every section is ``reference_only``.
* ⛔ **Recorder, never explainer.**

Usage:
    python generators/r1_rate_stencil.py --lattice FILE --lattice-sha256 HEX --reading TOKEN --out DIR
        --budget-row ROW [--step-exponent N | --steps LIST --chunk-size N] [--cache DIR] [--from-cache] [--plan-only]
        [--tt-parts FILE --tt-parts-sha256 HEX --tt-parts-produced-by TEXT --tt-parts-conversion TOKEN]
    (the four --tt-parts options are required with the reading given-tt, once for each distinct step, and refused with
    any other)
"""

from __future__ import annotations

import argparse
import dataclasses
import datetime
import hashlib
import json
import math
import struct
import sys
import time
from dataclasses import dataclass
from decimal import Decimal
from fractions import Fraction
from pathlib import Path
from typing import Callable

HERE = Path(__file__).resolve().parent
sys.dont_write_bytecode = True
for _path in (str(HERE.parent / "src"), str(HERE)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from saakshi import service, steps  # noqa: E402
from saakshi.acquisition import USER_AGENT, AcquisitionError, retrieve  # noqa: E402
from saakshi.fixture import Header, bits, describe_reserved_names, patterned, write_jsonl  # noqa: E402
from saakshi.provenance import generator_for, host_record, today  # noqa: E402
from saakshi.service import ServiceFormatError  # noqa: E402

import r1_geocentric_vectors as grid  # noqa: E402

SCRIPT = "generators/r1_rate_stencil.py"
VALUES_PATH = "service/r1-rate-stencil.jsonl"
ACQUISITION_PATH = "service/r1-rate-stencil-acquisition.jsonl"
CACHE_SUBDIRECTORY = "r1-rate-stencil"
CENTER = "500@399"
TARGET = {"command": "199", "label": "Mercury", "point": "body_centre"}
#: The bodies that may be named, by their NAIF code: the grid's, in the grid's order.
BODIES: dict[int, dict[str, str]] = {int(t["command"]): t for t in grid.TARGETS}
CORRECTION = "LT+S"
Refusal = grid.Refusal

#: The steps this generator takes, each 2^-n of a day by its exponent n, with the instants asked in one request.
#: ⚠ A finer step's instants are longer in decimals (13 at 2^-13), so fewer go in one request and the list sent is
#: no longer than one already answered whole.
STEP_EXPONENTS: dict[int, int] = {8: grid.CHUNK_SIZE, 13: 50}
#: ⭐ The step unless another is named, and the finest whose instants the service's echo holds bit for bit: 8 decimals
#: of a day are exact at 2^-8.
ECHO_EXPONENT = 8
LATTICE_PER_DAY = 16

STENCIL_RULE = ("around each lattice instant, written as two TT parts (day, fraction) by the reading named: "
                "(day, fraction + 2^-8) and (day, fraction - 2^-8), each one IEEE-754 addition to the fraction, "
                "⛔ never normalised; the instant asked, a TDB Julian date, is as the reading states")
GIVEN = "given-tt"
FINER_ECHO = ("⭐ The service prints a Julian date to 9 decimals and a calendar date to 0.0001 s; these instants are finer, "
              "and were sent as their exact decimals. Each line was held to its exact instant rounded to both. ⚠ That is "
              "what was printed, not proof of what was computed with.")


def _floor(jd: float) -> tuple[float, float]:
    day = float(math.floor(jd))
    return day, jd - day


def _half_day(jd: float) -> tuple[float, float]:
    day = float(math.floor(jd - 0.5)) + 0.5
    return day, jd - day


def _whole(jd: float) -> tuple[float, float]:
    return jd, 0.0


#: ⭐ The readings this generator can make, each named by one token and its words. A split reading takes the lattice's
#: TDB number as the TT Julian date unchanged; the given reading takes the parts a time-argument file names, and makes
#: no conversion itself.
READINGS: dict[str, dict] = {
    "lattice-as-tt:floor": {"split": _floor, "words": (
        "the lattice's TDB Julian day taken as the TT Julian date, unconverted; day = its floor, fraction = the rest")},
    "lattice-as-tt:half-day": {"split": _half_day, "words": (
        "the lattice's TDB Julian day taken as the TT Julian date, unconverted; day = the latest x.5 not after it, "
        "fraction = the rest")},
    "lattice-as-tt:whole": {"split": _whole, "words": (
        "the lattice's TDB Julian day taken as the TT Julian date, unconverted; day = the whole value, fraction = 0.0")},
    GIVEN: {"split": None, "words": (
        "each lattice instant's two TT parts as the time-argument file named by its digest gives them (its producer and "
        "its conversion named beside it); the stencil points' TT parts are formed here and must equal the file's, bit "
        "for bit; the instant asked is the lattice instant plus or minus 2^-8, which the file's own conversion of the "
        "point's TT parts must give as one double, bit for bit")},
}
SPLITS = sorted(k for k, v in READINGS.items() if v["split"] is not None)


@dataclass(frozen=True)
class LatticePoint:
    jd: float
    reasons: tuple[str, ...]


@dataclass(frozen=True)
class Point:
    """One stencil instant: the two TT parts, the instant asked, and the lattice instant it stands beside."""

    side: str
    tt_parts: tuple[float, float]
    jd_tdb: float
    parent_jd: float
    parent_parts: tuple[float, float]
    delta_t: float
    reasons: tuple[str, ...]

    @property
    def parent_bits(self) -> str:
        return bits(self.parent_jd)

    def epoch(self) -> grid.Epoch:
        return grid.Epoch(jd_tdb=self.jd_tdb, reasons=list(self.reasons))


def lattice(path: Path, expected_sha256: str) -> list[LatticePoint]:
    """The lattice instants an earlier values file declares in its header, read by its digest."""
    data = path.read_bytes()
    actual = hashlib.sha256(data).hexdigest()
    if actual != expected_sha256:
        raise Refusal(f"the lattice file's sha256 is {actual}, not {expected_sha256}")
    header = json.loads(data.decode("utf-8").splitlines()[0])
    listed = header.get("request", {}).get("instants", {})
    values = listed.get("values")
    if not isinstance(values, list) or not values or listed.get("count") != len(values):
        raise Refusal("the lattice file's header lists no instants, or a count that is not the list's")
    out: list[LatticePoint] = []
    for n, entry in enumerate(values):
        jd = entry.get("jd_tdb")
        if not isinstance(jd, float) or bits(jd) != entry.get("jd_tdb_bits"):
            raise Refusal(f"lattice instant {n}: jd_tdb and its pattern are different numbers")
        if (Fraction(jd) * LATTICE_PER_DAY).denominator != 1:
            raise Refusal(f"lattice instant {n}: JD {jd!r} is not an exact sixteenth of a day")
        if out and jd <= out[-1].jd:
            raise Refusal(f"lattice instant {n}: JD {jd!r} is not after the one before it")
        out.append(LatticePoint(jd=jd, reasons=tuple(entry.get("reasons") or ())))
    return out


def in_step(words: str, exponent: int) -> str:
    """This generator's words with the step named: written for 2^-8, and unchanged there."""
    return words.replace("2^-8", f"2^-{exponent}")


def in_each_step(words: str) -> str:
    """The same words where each body has a step of its own."""
    return words.replace("2^-8", "h") + "; h is the body's own step, as request.stencil.by_body names it"


def _held(total: float, exponent: int, *, what: str) -> float:
    if (Fraction(total) * 2 ** exponent).denominator != 1:
        raise Refusal(f"{what}: JD {total!r} is not an exact {2 ** exponent}th of a day")
    return total


def exact_sum(day: float, fraction: float, *, what: str, exponent: int = ECHO_EXPONENT) -> float:
    """⛔ The instant asked: the two parts' sum, refused unless exact and an exact 2^exponent-th of a day."""
    total = day + fraction
    if not math.isfinite(total) or Fraction(total) != Fraction(day) + Fraction(fraction):
        raise Refusal(f"{what}: the parts ({day!r}, {fraction!r}) do not sum exactly")
    return _held(total, exponent, what=what)


def _pattern_list(value, n: int, *, where: str) -> list[str]:
    if not (isinstance(value, list) and len(value) == n and all(isinstance(x, str) and len(x) == 16 for x in value)):
        raise Refusal(f"{where}: not {n} bit patterns of 16 hex digits")
    for x in value:
        int(x, 16)
    return value


def _of(pattern: str) -> float:
    return struct.unpack(">d", bytes.fromhex(pattern))[0]


def given_parts(path: Path, expected_sha256: str, found: list[LatticePoint]) -> dict[str, dict]:
    """Each lattice instant's two TT parts, and each stencil point's, as a time-argument file names them.

    ⛔ Refused unless: the digest is the one named; one row per lattice instant, no other, none twice; no row hands the
    lattice's own TDB number to the TT argument (the parts ``(jd_tdb, ±0.0)``); every pattern is 16 hex digits.
    """
    data = path.read_bytes()
    actual = hashlib.sha256(data).hexdigest()
    if actual != expected_sha256:
        raise Refusal(f"the time-argument file's sha256 is {actual}, not {expected_sha256}")
    out: dict[str, dict] = {}
    for number, line in enumerate(data.decode("utf-8").splitlines(), start=1):
        row = json.loads(line)
        if row.get("record") != "row":
            continue
        where = f"time-argument line {number}"
        key = row.get("jd_tdb_bits")
        _pattern_list([key], 1, where=where)
        tt = _pattern_list(row.get("tt_parts_bits"), 2, where=where)
        if tt[0] == key and _of(tt[1]) == 0.0:  # ⛔ +0.0 and -0.0 alike
            raise Refusal(f"{where}: the TT parts are the TDB instant itself")
        sides = {}
        for side in ("plus", "minus"):
            given = row.get(side)
            if not isinstance(given, dict):
                raise Refusal(f"{where}: no {side} point")
            sides[side] = {"tt_parts_bits": _pattern_list(given.get("tt_parts_bits"), 2, where=f"{where} {side}"),
                           "tdb_one_double_bits": _pattern_list([given.get("tdb_one_double_bits")], 1,
                                                                where=f"{where} {side}")[0]}
        if key in out:
            raise Refusal(f"{where}: a second row for one lattice instant")
        out[key] = {"tt_parts_bits": tt, **sides}
    wanted = {bits(p.jd) for p in found}
    if set(out) != wanted:
        raise Refusal(f"the time-argument file's {len(out)} instants are not the lattice's {len(wanted)}: "
                      f"{len(wanted - set(out))} missing, {len(set(out) - wanted)} other")
    return out


def stencil_instant(jd: float, side: str, *, what: str, exponent: int = ECHO_EXPONENT) -> float:
    """⛔ The given reading's instant asked: the lattice instant plus or minus the step, one addition, refused unless
    exact and an exact 2^exponent-th of a day."""
    step = 2.0 ** -exponent
    total = jd + step if side == "plus" else jd - step
    want = Fraction(jd) + (Fraction(step) if side == "plus" else -Fraction(step))
    if not math.isfinite(total) or Fraction(total) != want:
        raise Refusal(f"{what}: the lattice instant {side} the step is not exact")
    return _held(total, exponent, what=what)


def pair(fraction: float, *, exponent: int = ECHO_EXPONENT) -> tuple[float, float, float]:
    """The two stencil fractions and their represented difference, ``plus - minus``: ⛔ never twice the step,
    which a fraction that is not a multiple of the step would make a different number."""
    step = 2.0 ** -exponent
    plus, minus = fraction + step, fraction - step
    return plus, minus, plus - minus


def stencil(found: list[LatticePoint], *, reading: str, given: dict[str, dict] | None = None,
            exponent: int = ECHO_EXPONENT) -> list[Point]:
    """Two stencil points per lattice instant, in time order."""
    if reading not in READINGS:
        raise Refusal(f"the reading {reading!r} is not one this generator makes: {sorted(READINGS)}")
    if (reading == GIVEN) != (given is not None):
        raise Refusal(f"the reading {reading!r} {'needs' if reading == GIVEN else 'takes no'} time-argument file")
    split = READINGS[reading]["split"]
    points: list[Point] = []
    for parent in found:
        what = f"lattice instant {parent.jd!r}"
        if given is None:
            day, fraction = split(parent.jd)
            exact_sum(day, fraction, what=what, exponent=exponent)  # ⛔ the split must name the same instant
        else:
            day, fraction = (_of(x) for x in given[bits(parent.jd)]["tt_parts_bits"])
        plus, minus, delta = pair(fraction, exponent=exponent)
        for side, part in (("minus", minus), ("plus", plus)):
            if given is None:
                jd = exact_sum(day, part, what=f"the {side} point beside {parent.jd!r}", exponent=exponent)
            else:
                stated = given[bits(parent.jd)][side]
                if [bits(day), bits(part)] != stated["tt_parts_bits"]:
                    raise Refusal(f"{what}: the {side} point's TT parts formed here are not the file's")
                jd = stencil_instant(parent.jd, side, what=what, exponent=exponent)
                if bits(jd) != stated["tdb_one_double_bits"]:
                    raise Refusal(f"{what}: the file's conversion of the {side} point's TT parts is not the instant "
                                  f"asked, as one double")
            points.append(Point(side=side, tt_parts=(day, part), jd_tdb=jd, parent_jd=parent.jd,
                                parent_parts=(day, fraction), delta_t=delta, reasons=parent.reasons))
    points.sort(key=lambda p: p.jd_tdb)
    if len({p.jd_tdb for p in points}) != len(points) or len(points) != 2 * len(found):
        raise Refusal("two stencil points name one instant")
    return points


def exact_decimal(jd: float) -> str:
    """The instant's exact decimal, every digit of it. ⭐ At 2^-8 this is also its shortest one, which the grid sends."""
    return format(Decimal(jd), "f")


def _rounded(value: Fraction, places: int) -> int:
    """``value`` in units of 10^-places, to the nearest. ⛔ Refused on a tie, which printed digits do not settle."""
    scaled = value * 10 ** places
    if (scaled * 2).denominator == 1 and scaled.denominator != 1:
        raise Refusal(f"{value} lies halfway between two printed values")
    return round(scaled)


def printed_jd(jd: float) -> str:
    """The exact instant as the service's 9 decimals of a day would print it."""
    units = _rounded(Fraction(jd), 9)
    return f"{units // 10 ** 9}.{units % 10 ** 9:09d}"


def printed_date(jd: float) -> str:
    """The exact instant as the service's calendar would print it, to 0.0001 s."""
    units = _rounded((Fraction(jd) - Fraction(4881175, 2)) * 86400, 4)  # from 1970-01-01, JD 2440587.5
    moment = datetime.datetime(1970, 1, 1) + datetime.timedelta(seconds=units // 10 ** 4)
    month = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")[moment.month - 1]
    return f"A.D. {moment.year:04d}-{month}-{moment:%d %H:%M:%S}.{units % 10 ** 4:04d}"


def echoed_rounded(fields: tuple[str, ...], jd: float) -> bool:
    """Whether a line's Julian date and calendar date are the exact instant's, each rounded to what is printed."""
    return (fields[0].strip(), fields[1].strip()) == (printed_jd(jd), printed_date(jd))


def plan(points: list[Point], *, exponent: int = ECHO_EXPONENT, target: dict[str, str] = TARGET,
         size: int | None = None) -> list[dict]:
    """One body's requests: its points in time order, ``size`` to a request (the step's own number unless named)."""
    size, epochs = size or STEP_EXPONENTS[exponent], [p.epoch() for p in points]
    pieces = [epochs[i:i + size] for i in range(0, len(epochs), size)]
    digest = grid.epoch_set_digest(epochs)
    return [{"request_id": f"{grid.CORRECTION_SLUGS[CORRECTION]}-{target['command']}-c{i:02d}",
             "correction": CORRECTION, "target": target, "chunk": i, "instants": piece,
             "exponent": exponent, "size": size, "set_sha256": digest,
             "query": {**grid.query_for(command=target["command"], center=CENTER, correction=CORRECTION,
                                        instants=piece),
                       "TLIST": "'" + ",".join(exact_decimal(e.jd_tdb) for e in piece) + "'"}}
            for i, piece in enumerate(pieces)]


def cache_stem(cache: Path, *, digest: str, index: int, size: int = grid.CHUNK_SIZE,
               command: str = TARGET["command"]) -> Path:
    return (cache / CACHE_SUBDIRECTORY / "center_500_399" / f"corr_{grid.CORRECTION_SLUGS[CORRECTION]}"
            / f"epochs_{digest[:16]}_by_{size}" / f"{command}-c{index:02d}")


def read(requests: list[dict], *, cache: Path, from_cache: bool,
         sleep: Callable[[float], None] | None = None, fetch: Callable[..., object] | None = None):
    sleep, fetch = sleep or time.sleep, fetch or retrieve
    out, version = [], None
    for index, request in enumerate(requests):
        echoed = echoed_rounded if request["exponent"] > ECHO_EXPONENT else None
        stem = cache_stem(cache, digest=request["set_sha256"], index=request["chunk"], size=request["size"],
                          command=request["target"]["command"])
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
        print(f"  {request['request_id']}: {len(response.data_rows)} instants, interface {version}, "
              f"resource {got.resource_sha256[:12]}... ({got.kind})", flush=True)
    return out, version


def rows(answered, points: dict[int, list[Point]]) -> list[dict]:
    """The grid's rows, each with its instant's bits beside it. ``points``: each body's own, by its code."""
    by_key = {(body, bits(p.jd_tdb)): p for body, own in points.items() for p in own}
    out = []
    for row in grid.rows_for(answered, center=CENTER):
        p = by_key.pop((row["target"], row["jd_tdb_bits"]))
        out.append({**row, "stencil": p.side, **patterned("tt_parts", list(p.tt_parts)),
                    **patterned("lattice_jd_tdb", p.parent_jd), **patterned("lattice_tt_parts", list(p.parent_parts)),
                    **patterned("delta_t", p.delta_t), "reasons": list(p.reasons)})
    if by_key:
        raise Refusal(f"{len(by_key)} stencil instants have no row")
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--lattice", required=True, type=Path)
    parser.add_argument("--lattice-sha256", required=True)
    parser.add_argument("--reading", required=True, help=f"one of {sorted(READINGS)}")
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--budget-row", required=True, help="⚠ the consumer's row id, given exactly")
    parser.add_argument("--cache", default=HERE.parent / "cache", type=Path)
    parser.add_argument("--from-cache", action="store_true")
    parser.add_argument("--plan-only", action="store_true")
    parser.add_argument("--step-exponent", type=int, choices=sorted(STEP_EXPONENTS),
                        help=f"n: the step is 2^-n of a day (default {ECHO_EXPONENT}), for Mercury alone")
    parser.add_argument("--steps", help="<body>=<n>,...: each body's own step, in the grid's order of bodies")
    parser.add_argument("--chunk-size", type=int, help="with --steps, and required there: the instants in one request")
    parser.add_argument("--tt-parts", type=Path, action="append",
                        help=f"with --reading {GIVEN}: the time-argument file, one for each distinct step")
    parser.add_argument("--tt-parts-sha256", action="append")
    parser.add_argument("--tt-parts-produced-by", action="append",
                        help="who produced the file, as its producer states it")
    parser.add_argument("--tt-parts-conversion", action="append", help="the conversion the file made, as a token")
    args = parser.parse_args(argv)
    by_body = args.steps is not None
    if by_body:
        if args.step_exponent is not None:
            raise Refusal("--step-exponent is Mercury's alone, and is refused beside --steps")
        if args.chunk_size is None or not 1 <= args.chunk_size <= grid.CHUNK_SIZE:
            raise Refusal(f"--steps needs --chunk-size, from 1 to {grid.CHUNK_SIZE}")
        try:
            step_of = steps.parse(args.steps, allowed=STEP_EXPONENTS)
        except steps.StepError as exc:
            raise Refusal(str(exc)) from None
        if list(step_of) != [b for b in BODIES if b in step_of]:
            raise Refusal(f"--steps: the bodies are not a subsequence of {list(BODIES)}")
    else:
        if args.chunk_size is not None:
            raise Refusal("--chunk-size is refused without --steps: the step's own number is used")
        step_of = {int(TARGET["command"]): args.step_exponent or ECHO_EXPONENT}
    exponents = list(dict.fromkeys(step_of.values()))
    tt_options = (args.tt_parts, args.tt_parts_sha256, args.tt_parts_produced_by, args.tt_parts_conversion)
    if args.reading == GIVEN:
        if any(x is None for x in tt_options):
            raise Refusal(f"--reading {GIVEN} needs --tt-parts, --tt-parts-sha256, --tt-parts-produced-by and "
                          "--tt-parts-conversion")
        for texts, what in ((args.tt_parts_produced_by, "--tt-parts-produced-by"),
                            (args.tt_parts_conversion, "--tt-parts-conversion")):
            if any(not text or text != text.strip() for text in texts):
                raise Refusal(f"{what} is empty or padded")
        if any(len(x) != len(exponents) for x in tt_options):
            raise Refusal(f"each --tt-parts option is given once for each distinct step: {len(exponents)} here")
    elif any(x is not None for x in tt_options):
        # ⛔ Given beside a split reading, they would be read by nothing: refused, never ignored.
        raise Refusal(f"the --tt-parts options are refused with the reading {args.reading!r}")
    if not args.budget_row or args.budget_row != args.budget_row.strip():
        raise Refusal(f"the row id {args.budget_row!r} is empty or padded")
    generator = None if args.plan_only else generator_for(HERE / Path(SCRIPT).name)
    print(describe_reserved_names())
    found = lattice(args.lattice, args.lattice_sha256)
    given = {n: given_parts(path, sha256, found) for n, path, sha256
             in zip(exponents, args.tt_parts or (), args.tt_parts_sha256 or ())}
    at_step = {n: stencil(found, reading=args.reading, given=given.get(n), exponent=n) for n in exponents}
    points = {body: at_step[n] for body, n in step_of.items()}
    requests = [request for body, n in step_of.items()
                for request in plan(points[body], exponent=n, target=BODIES[body], size=args.chunk_size)]
    asked = {bits(p.jd_tdb): p for own in at_step.values() for p in own}
    if len(asked) != sum(len(own) for own in at_step.values()):
        raise Refusal("one instant is a stencil point at two steps")
    digest = grid.epoch_set_digest([p.epoch() for p in sorted(asked.values(), key=lambda p: p.jd_tdb)])
    print(f"{len(found)} lattice instants, {len(step_of)} bodies, {len(asked)} stencil instants (set {digest[:16]}), "
          f"{sum(len(own) for own in points.values())} states, {len(requests)} requests; reading {args.reading}; steps "
          + ", ".join(f"{body} 2^-{n}" for body, n in step_of.items()) + f" day; as {USER_AGENT}", flush=True)
    if args.plan_only:
        return 0
    values_path, record_path = args.out / VALUES_PATH, args.out / ACQUISITION_PATH
    for path in (values_path, record_path):
        if path.exists():
            raise Refusal(f"{path} exists; a record is never overwritten")
    answered, version = read(requests, cache=args.cache, from_cache=args.from_cache)
    in_words = in_each_step if by_body else (lambda words: in_step(words, exponents[0]))
    files = [{"sha256": sha256, "count": len(given[n]), "produced_by": produced_by, "conversion": conversion}
             for n, sha256, produced_by, conversion in zip(exponents, *tt_options[1:])] if given else []
    finer = [FINER_ECHO] if max(exponents) > ECHO_EXPONENT else []
    if by_body and finer and min(exponents) <= ECHO_EXPONENT:
        finer = ["Of the bodies whose step is finer than 2^-8 day: " + FINER_ECHO]
    kind = "cache_read" if args.from_cache else "live_request"
    first = answered[0][2]
    section = f"state_{grid.CORRECTION_SLUGS[CORRECTION]}"
    header = Header(
        fixture_kind="numeric_pin", reference="R1", generator=generator, generated=today(),
        title=("Each body's apparent geocentric ICRF state at its own two stencil points around each lattice instant"
               if by_body else
               "Mercury's apparent geocentric ICRF state at the two stencil points around each lattice instant"),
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
            "center": {"command": CENTER, **grid.CENTERS[CENTER]}, "targets": [dict(BODIES[body]) for body in step_of],
            "corrections": [{"vec_corr": CORRECTION, "documented_as": grid.CORRECTIONS[CORRECTION]}],
            "lattice": {"sha256": args.lattice_sha256, "count": len(found),
                        "set_sha256": grid.epoch_set_digest([grid.Epoch(jd_tdb=p.jd, reasons=[]) for p in found])},
            "reading": {"token": args.reading, "words": in_words(READINGS[args.reading]["words"]),
                        **({} if not files else {"time_argument_file": files[0]} if not by_body else
                           {"time_argument_files": [{**patterned("step_days", 2.0 ** -n), **entry}
                                                    for n, entry in zip(exponents, files)]})},
            "stencil": {"rule": in_words(STENCIL_RULE),
                        **({"by_body": [{"target": body, **patterned("step_days", 2.0 ** -n),
                                         "instants": len(points[body]),
                                         "set_sha256": grid.epoch_set_digest([p.epoch() for p in points[body]])}
                                        for body, n in step_of.items()]} if by_body else
                           patterned("step_days", 2.0 ** -exponents[0]))},
            "instants": {"count": len(asked), "set_sha256": digest, "chunk_size": requests[0]["size"]},
            "queries": [{"request_id": r["request_id"], "query": [{"parameter": k, "value": v}
                                                                  for k, v in sorted(r["query"].items())],
                         "resource_sha256": g.resource_sha256} for r, g, _s in answered],
            "one_at_a_time": True,
        },
        classification={section: {"class": "reference_only"}},
        section_units={section: {"value": list(grid.SECTION_UNITS)}},
        budget_row=args.budget_row,
        row_schema={"value": "THE PIN — the nine printed values in `component_order`",
                    "component_order": list(grid.COMPONENTS),
                    "jd_tdb": ("the instant asked, as the reading states it — ⚠ display; `jd_tdb_bits` is the value"),
                    "tt_parts": "the stencil point's two TT parts (day, fraction) — `tt_parts_bits` is the value",
                    "stencil": "plus | minus: which side of the lattice instant",
                    "lattice_jd_tdb": "the lattice instant the point stands beside, as the lattice file gives it",
                    "lattice_tt_parts": "that lattice instant's two TT parts, by the reading named",
                    "delta_t": "the pair's represented difference, fraction+ - fraction-, in days"},
        summary={"rows": sum(len(s.data_rows) for _r, _g, s in answered), "requests": len(answered),
                 "host": host_record()},
        notes=["⛔ No rate is formed here: the rows are states at stencil instants.",
               "⛔ No conversion between time scales is made here; the reading named relates the parts to the instant.",
               *finer,
               service.REPRODUCIBILITY_CONDITION, service.ACQUISITION_LIMIT],
    )
    written = write_jsonl(values_path, header, rows(answered, points))
    values_sha256 = hashlib.sha256(values_path.read_bytes()).hexdigest()
    record = grid.build_acquisition_header(kind=kind, values_sha256=values_sha256, generator=generator,
                                           version=version)
    record = dataclasses.replace(record, title="How the states at the stencil points were obtained",
                                 oracle={**record.oracle, "values_file": {"path": VALUES_PATH,
                                                                          "sha256": values_sha256}})
    write_jsonl(record_path, record, grid.acquisition_rows(answered, kind=kind))
    print(f"wrote {written} rows -> {values_path} (sha256 {values_sha256[:16]}...); record ({kind}) -> {record_path}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (Refusal, ServiceFormatError, AcquisitionError) as exc:
        print(f"REFUSED: {exc}", file=sys.stderr)
        raise SystemExit(2)
