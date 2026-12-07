"""R1 — where each published retrograde apparition's stations fall, in apparent right ascension and in ecliptic
longitude of date.

A transcription (named by its digest) lists, for Mercury through Saturn, each retrograde apparition as the two
*Stationary* instants the National Astronomical Observatory of Japan prints in its *Celestial Phenomena* (UT, to the
minute; the publisher's glossary defines the word by right ascension). For each body the publisher's ephemeris
service is asked, from the geocentre, for two printed angles of the target's apparent direction: right ascension in
the true-equator and equinox-of-date frame (quantity 2) and ecliptic-of-date longitude (quantity 31). It is asked
twice: on a coarse lattice of UT instants six hours apart over the body's whole span, ninety days either side; then,
for each printed station, on a lattice of whole UT minutes over the coarse brackets of both of its stations.

* ⭐ **A station is located, never interpolated.** It is the run of lattice instants at which a printed angle takes
  its extreme value: its *plateau*. Printing is monotone, so where the angle has one extremum in the bracket, the
  instants printing the extreme value are exactly the lattice instants at which the angle lies beyond one threshold,
  an interval that holds the extremum. ⇒ the extremum lies strictly between the instants either side of the plateau.
  Held on every bracket, or refused: the plateau is one run; on its way in the printed angle never moves away from
  it, and on its way out never back toward it; it touches neither end of the bracket.
* ⭐ **Nothing is assumed about where the longitude station lies.** The coarse lattice covers each body's span whole.
  Every local extremum of each angle on it is found, the extrema are paired in order (a maximum, then the next
  minimum), and each pair is matched to the one published apparition it overlaps. ⭐ By construction the extrema
  alternate (a maximum ends on a falling step, so the next must be a minimum) and the motion between a pair is
  backward or still at every step (a forward step would make another extremum between them).
  ⛔ Refused: a published apparition that no pair, or two, overlaps; one pair that two overlap; a pair inside the
  published years that overlaps none; an extremum left unpaired inside them.
* ⛔ **The service's printed rate of right ascension (quantity 3) is not read.** Measured on 2026-12-07 at one
  station of Saturn's system barycentre: that rate crosses zero about two hours before the right ascension the same
  responses print is extremal. The service's own words for it: a rate "with respect to the non-inertial IAU76/80
  Earth true equator and equinox of-date reference frame".
* ⭐ **The targets are the geocentric grid's, by import**: Mercury's and Venus's body centres, and the system
  barycentres of Mars, Jupiter and Saturn. The service's statements of what each column means are quoted from the
  responses into the header, and every response is held to one set of them.
* ⭐ **What is derived, and only that**: differences of printed instants (whole minutes) and of printed longitudes
  (degrees, exact on the printed decimals). Each is written beside what it is derived from.
* ⛔ **Recorder, never explainer.** No station is compared with a model; no verdict is written. Every section is
  ``reference_only`` and no budget row is named.

Usage:
    python generators/r1_retrograde_stations.py --apparitions FILE --apparitions-sha256 HEX --out DIR
        [--cache DIR] [--from-cache] [--plan-only]
"""

from __future__ import annotations

import argparse
import dataclasses
import hashlib
import json
import re
import sys
import time
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Callable

HERE = Path(__file__).resolve().parent
# ⛔ Importing a sibling generator must not write its bytecode beside it.
sys.dont_write_bytecode = True
for _path in (str(HERE.parent / "src"), str(HERE)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from saakshi import service  # noqa: E402
from saakshi.acquisition import USER_AGENT, AcquisitionError  # noqa: E402
from saakshi.fixture import Header, describe_reserved_names, write_jsonl  # noqa: E402
from saakshi.provenance import generator_for, host_record, today  # noqa: E402
from saakshi.service import ServiceFormatError  # noqa: E402

import r1_geocentric_ut as ut  # noqa: E402
import r1_geocentric_vectors as grid  # noqa: E402
import r1_of_date_probe as observer  # noqa: E402

SCRIPT = "generators/r1_retrograde_stations.py"
VALUES_PATH = "service/r1-retrograde-stations.jsonl"
ACQUISITION_PATH = "service/r1-retrograde-stations-acquisition.jsonl"
CACHE_SUBDIRECTORY = "r1-retrograde-stations"
CENTER = "500@399"
Refusal = grid.Refusal

# ======================================================================================
# What is asked
# ======================================================================================

#: The transcription's body names and the target each is asked as. ⭐ The point each names is the geocentric
#: grid's (:data:`r1_geocentric_vectors.TARGETS`), read from there.
BODY_COMMANDS: dict[str, str] = {"Mercury": "199", "Venus": "299", "Mars": "4", "Jupiter": "5", "Saturn": "6"}
#: ⛔ The solution every answer must name, for the target and for the centre. Anything else is a stop.
EXPECTED_SOLUTION = "DE441"

#: The query every request shares. ⭐ Written out in full, format parameters included, so the request is
#: sufficient to regenerate. Times are UT, as the publication prints them.
COMMON_QUERY: dict[str, str] = {
    "format": "json",
    "EPHEM_TYPE": "'OBSERVER'",
    "CENTER": f"'{CENTER}'",
    "QUANTITIES": "'2,31'",
    "TIME_TYPE": "'UT'",
    "CAL_FORMAT": "'CAL'",
    "TIME_DIGITS": "'SECONDS'",
    "ANG_FORMAT": "'DEG'",
    "EXTRA_PREC": "'YES'",
    "CSV_FORMAT": "'YES'",
    "APPARENT": "'AIRLESS'",
    "OBJ_DATA": "'NO'",
    "MAKE_EPHEM": "'YES'",
}

COARSE_STEP, COARSE_STEP_SIZE = timedelta(hours=6), "6 h"
FINE_STEP, FINE_STEP_SIZE = timedelta(minutes=1), "1 m"
#: How far beyond a body's first and last printed station the coarse lattice runs.
COARSE_MARGIN = timedelta(days=90)
#: The most instants one coarse request asks for (measured on 2026-12-07: one request answered 7 122 lines).
COARSE_BLOCK = 7300
#: A station's two brackets are asked in one fine request when the span covering both is no longer than this.
FINE_JOIN_SPAN = timedelta(days=3)

COARSE_RULE = ("every UT instant six hours apart from 00:00 of the day ninety days before the body's first printed "
               "station to 00:00 of the day after the day ninety days after its last, in requests of at most "
               f"{COARSE_BLOCK} instants, contiguous")
FINE_RULE = ("every whole UT minute from six hours before a coarse plateau's first instant to six hours after its "
             "last, for both angles of the station; one request where the span covering both brackets is at most "
             "three days, else one per bracket")

# ======================================================================================
# The table, as the service prints it
# ======================================================================================

#: ⛔ The columns, as labelled; asserted, never assumed.
COLUMNS: tuple[str, ...] = ("Date__(UT)__HR:MN:SS", "", "", "R.A.__(a-app)", "DEC___(a-app)", "ObsEcLon", "ObsEcLat")
#: The shape every printed value must have. ⭐ The decimals are asserted: they are the resolution every statement
#: about a plateau rests on.
SHAPES: tuple[re.Pattern[str], ...] = tuple(re.compile(p) for p in (
    r"^\d{4}-[A-Z][a-z]{2}-\d{2} \d{2}:\d{2}:\d{2}$", r"^$", r"^$",
    r"^\d{1,3}\.\d{9}$", r"^-?\d{1,2}\.\d{9}$", r"^\d{1,3}\.\d{7}$", r"^-?\d{1,2}\.\d{7}$"))
#: The two angles a station is located on: (key, column, the decimals printed).
ANGLES: tuple[tuple[str, int, int], ...] = (("right_ascension", 3, 9), ("ecliptic_longitude", 5, 7))
#: ⛔ Lines every response must print: the geocentre, no refraction, degrees, a comma-separated table.
REQUIRED_LINES: tuple[re.Pattern[str], ...] = tuple(re.compile(p, re.M) for p in (
    r"^Center-site name: GEOCENTRIC *$", r"^Atmos refraction: NO \(AIRLESS\) *$", r"^RA format +: DEG *$",
    r"^Table format +: Comma Separated Values"))
_TARGET_ECHO = re.compile(r"^Target body name: .*\((\d+)\) +\{source:", re.M)
#: The service's statement of what each column means, and the words each must contain. ⛔ Quoted, never explained.
MEANINGS: dict[str, tuple[str, tuple[str, ...]]] = {
    "right_ascension": (" 'R.A.__(a-app), DEC___(a-app),' =",
                        ("Airless apparent right ascension", "equinox of-date")),
    "ecliptic_longitude": (" 'ObsEcLon,   ObsEcLat,' =", ("ecliptic-of-date longitude", "apparent position")),
}
_MONTHS = {name: number for number, name in enumerate(
    ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"), start=1)}


# ======================================================================================
# The transcription
# ======================================================================================

_BODY_LINE = re.compile(r"^(Mercury|Venus|Mars|Jupiter|Saturn)$")
_ROW_LINE = re.compile(r"^  (\d{4}-\d{2}-\d{2} \d{2}:\d{2})  ->  (\d{4}-\d{2}-\d{2} \d{2}:\d{2}) +(\d+\.\d{4}) d$")
#: The credit the publication's terms ask for. ⛔ The transcription must carry it.
CREDIT = "(c) NAOJ, Ephemeris Computation Office, Celestial Phenomena"


@dataclass(frozen=True)
class Apparition:
    body: str
    index: int  # 1-based, in the body's order
    first: datetime  # printed UT, retrograde begins
    second: datetime  # printed UT, retrograde ends
    printed_days: str


def _minute(stamp: str) -> datetime:
    return datetime.strptime(stamp, "%Y-%m-%d %H:%M")


def _ut(when: datetime) -> str:
    return when.strftime("%Y-%m-%d %H:%M")


def apparitions(path: Path, expected: str) -> tuple[list[Apparition], dict]:
    """Every apparition the transcription lists. ⛔ Refused: another digest; no credit; not exactly one block of
    apparition rows; a line in it that is neither a body nor a row; a duration that is not the printed difference;
    rows out of order."""
    data = path.read_bytes()
    actual = hashlib.sha256(data).hexdigest()
    if actual != expected:
        raise Refusal(f"the transcription's sha256 is {actual}, not {expected}")
    text = data.decode("utf-8")
    if "(c) NAOJ" not in text:
        raise Refusal("the transcription carries no '(c) NAOJ' credit")
    blocks, inside, current = [], False, []
    for line in text.splitlines():
        if line.startswith("```"):
            if inside:
                blocks.append(current)
            inside, current = not inside, []
            continue
        if inside:
            current.append(line)
    chosen = [b for b in blocks if any(_ROW_LINE.match(line) for line in b)]
    if len(chosen) != 1:
        raise Refusal(f"{len(chosen)} blocks of apparition rows, not one")
    found: list[Apparition] = []
    body = None
    for line in chosen[0]:
        if not line.strip():
            continue
        if m := _BODY_LINE.match(line):
            body = m.group(1)
            if any(a.body == body for a in found):
                raise Refusal(f"{body} is listed twice")
            continue
        m = _ROW_LINE.match(line)
        if m is None or body is None:
            raise Refusal(f"a line that is neither a body nor an apparition row: {line!r}")
        first, second = _minute(m.group(1)), _minute(m.group(2))
        minutes = int((second - first) / timedelta(minutes=1))
        if abs(Decimal(m.group(3)) - Decimal(minutes) / 1440) > Decimal("0.00005"):
            raise Refusal(f"{body} {m.group(1)}: {m.group(3)} d is not the printed difference ({minutes} min)")
        previous = [a for a in found if a.body == body]
        if minutes <= 0 or (previous and previous[-1].second >= first):
            raise Refusal(f"{body} {m.group(1)}: out of order")
        found.append(Apparition(body, len(previous) + 1, first, second, m.group(3)))
    if not found:
        raise Refusal("the transcription lists no apparition")
    counts = [{"body": b, "apparitions": sum(1 for a in found if a.body == b)}
              for b in BODY_COMMANDS if any(a.body == b for a in found)]
    return found, {"sha256": actual, "apparitions": len(found), "per_body": counts, "credit": CREDIT}


# ======================================================================================
# The plans
# ======================================================================================


def target(body: str) -> dict[str, str]:
    command = BODY_COMMANDS[body]
    known = next(t for t in grid.TARGETS if t["command"] == command)
    return {"body": body, "command": command, "label": known["label"], "point": known["point"]}


def query_for(*, command: str, start: datetime, stop: datetime, step_size: str) -> dict[str, str]:
    """⛔ Times sent with a space, never ISO's 'T' (the service refuses that form)."""
    return {**COMMON_QUERY, "COMMAND": f"'{command}'", "START_TIME": f"'{_ut(start)}'",
            "STOP_TIME": f"'{_ut(stop)}'", "STEP_SIZE": f"'{step_size}'"}


def _request(request_id: str, *, phase: str, body: str, start: datetime, stop: datetime, step: timedelta,
             step_size: str) -> dict:
    command = BODY_COMMANDS[body]
    return {"request_id": request_id, "phase": phase, "body": body, "command": command, "start": start,
            "stop": stop, "step": step,
            "query": query_for(command=command, start=start, stop=stop, step_size=step_size)}


def coarse_plan(found: list[Apparition]) -> list[dict]:
    requests = []
    for body in BODY_COMMANDS:
        mine = [a for a in found if a.body == body]
        if not mine:
            continue
        low = mine[0].first - COARSE_MARGIN
        start = datetime(low.year, low.month, low.day)
        high = mine[-1].second + COARSE_MARGIN
        stop = datetime(high.year, high.month, high.day) + timedelta(days=1)
        total = int((stop - start) / COARSE_STEP) + 1
        for block, first in enumerate(range(0, total, COARSE_BLOCK)):
            last = min(first + COARSE_BLOCK, total) - 1
            requests.append(_request(f"coarse-{BODY_COMMANDS[body]}-b{block:02d}", phase="coarse", body=body,
                                     start=start + first * COARSE_STEP, stop=start + last * COARSE_STEP,
                                     step=COARSE_STEP, step_size=COARSE_STEP_SIZE))
    return requests


def fine_plan(stations: list[dict]) -> list[dict]:
    """One request per printed station over both brackets, or one per bracket where they lie far apart."""
    requests = []
    for s in stations:
        brackets = [s["coarse"][key]["bracket"] for key, _c, _d in ANGLES]
        low, high = min(b[0] for b in brackets), max(b[1] for b in brackets)
        windows = [(low, high)] if high - low <= FINE_JOIN_SPAN else sorted(brackets)
        stem = f"fine-{BODY_COMMANDS[s['body']]}-a{s['apparition']:02d}-{s['station']}"
        ids = []
        for k, (start, stop) in enumerate(windows):
            request_id = stem if len(windows) == 1 else f"{stem}-w{k}"
            ids.append(request_id)
            requests.append(_request(request_id, phase="fine", body=s["body"], start=start, stop=stop,
                                     step=FINE_STEP, step_size=FINE_STEP_SIZE))
        s["fine_requests"] = ids
    return requests


def lattice(request: dict) -> list[datetime]:
    n = int((request["stop"] - request["start"]) / request["step"]) + 1
    return [request["start"] + k * request["step"] for k in range(n)]


# ======================================================================================
# Reading
# ======================================================================================


@dataclass(frozen=True)
class Answer:
    request: dict
    got: grid.Read
    observed: observer.Observed
    rows: list[tuple]  # (instant, ra, dec, lon, lat), as printed
    meanings: dict[str, str]


def _printed_instant(stamp: str) -> datetime:
    date, clock = stamp.split(" ")
    year, month, day = date.split("-")
    return datetime.strptime(f"{year}-{_MONTHS[month]:02d}-{day} {clock}", "%Y-%m-%d %H:%M:%S")


def table(text: str, request: dict) -> list[tuple]:
    """The data block, every check applied: the labels, one line per instant asked, each answered for the instant
    asked at its position, every value of its declared shape and decimals."""
    where = request["request_id"]
    header, data = observer._block(text, where=where)
    labels = observer._fields(header)
    if tuple(labels) != COLUMNS:
        raise ServiceFormatError(f"{where}: columns {labels} are not {list(COLUMNS)}")
    wanted = lattice(request)
    if len(data) != len(wanted):
        raise ServiceFormatError(f"{where}: {len(data)} data lines for {len(wanted)} instants asked")
    rows = []
    for line, instant in zip(data, wanted):
        fields = [part.strip() for part in line.split(",")]
        if fields and fields[-1] == "":
            fields.pop()
        if len(fields) != len(COLUMNS):
            raise ServiceFormatError(f"{where}: a line has {len(fields)} fields, not {len(COLUMNS)}: {line!r}")
        for value, shape, label in zip(fields, SHAPES, COLUMNS):
            if not shape.match(value):
                raise ServiceFormatError(f"{where}: {label!r} printed {value!r}, not the shape {shape.pattern}")
        if _printed_instant(fields[0]) != instant:
            raise ServiceFormatError(f"{where}: answered for {fields[0]} where {instant} was asked")
        for _key, column, _d in ANGLES:
            # ⚠ 360 is accepted: a value just under it may print rounded up, and it names the angle 0 does.
            if not Decimal(0) <= Decimal(fields[column]) <= Decimal(360):
                raise ServiceFormatError(f"{where}: {fields[column]} is outside [0, 360]")
        rows.append((instant, fields[3], fields[4], fields[5], fields[6]))
    return rows


def meanings(text: str, *, where: str) -> dict[str, str]:
    """The service's statement of each angle's meaning and of its time scale, as printed (trailing spaces cut)."""
    lines = text.splitlines()
    out = {}
    for key, (opening, words) in MEANINGS.items():
        starts = [i for i, line in enumerate(lines) if line.rstrip() == opening]
        if len(starts) != 1:
            raise ServiceFormatError(f"{where}: the meaning of {key} is printed {len(starts)} times, not once")
        body = []
        for line in lines[starts[0] + 1:]:
            if not line.strip():
                break
            body.append(line.rstrip())
        out[key] = "\n".join(body)
        missing = [w for w in words if w not in " ".join(b.strip() for b in body)]
        if missing:
            raise ServiceFormatError(f"{where}: the meaning of {key} does not say {missing}")
    heads = {name: [i for i, line in enumerate(lines) if line.rstrip() == name] for name in ("TIME", "CALENDAR SYSTEM")}
    if any(len(found) != 1 for found in heads.values()) or heads["TIME"][0] > heads["CALENDAR SYSTEM"][0]:
        raise ServiceFormatError(f"{where}: not one TIME section followed by one CALENDAR SYSTEM section")
    first, last = heads["TIME"][0], heads["CALENDAR SYSTEM"][0]
    out["time"] = "\n".join(line.rstrip() for line in lines[first + 1:last]).strip("\n")
    return out


def hold(observed: observer.Observed, request: dict) -> None:
    """⛔ The stop: the interface, the solutions, the target echoed, the geocentre, and the lines every response
    prints."""
    where, state = request["request_id"], observed.service_state
    for key, value in observer.EXPECTED_INTERFACE.items():
        if state.get(key) != value:
            raise Refusal(f"⛔ STOP: {where}: {key} is {state.get(key)!r}, not {value!r}")
    for key in ("target_solution", "center_solution"):
        if state.get(key) != EXPECTED_SOLUTION:
            raise Refusal(f"⛔ STOP: {where}: {key} is {state.get(key)!r}, not {EXPECTED_SOLUTION!r}")
    for key in observer.OBSERVER_REQUIRED_STATE:
        if not state.get(key):
            raise Refusal(f"⛔ STOP: {where}: the response names no {key}")
    echoed = _TARGET_ECHO.findall(observed.text)
    if echoed != [request["command"]]:
        raise Refusal(f"⛔ STOP: {where}: the target echoed is {echoed}, not [{request['command']!r}]")
    for pattern in REQUIRED_LINES:
        if len(pattern.findall(observed.text)) != 1:
            raise Refusal(f"⛔ STOP: {where}: the line {pattern.pattern!r} is not printed once")


def cache_stem(cache: Path, *, digest: str, request_id: str) -> Path:
    return cache / CACHE_SUBDIRECTORY / "center_500_399" / f"from_{digest[:16]}" / request_id


def read(requests: list[dict], *, cache: Path, digest: str, from_cache: bool, pause_first: bool = False,
         sleep: Callable[[float], None] | None = None, fetch: Callable[..., object] | None = None) -> list[Answer]:
    """Every request, in order, one at a time; each held before the next is sent, so a stop sends nothing further.
    ⭐ The copies kept are the grid's (address, resource and digest checked on a cache read)."""
    sleep = sleep or time.sleep
    out = []
    for index, request in enumerate(requests):
        stem = cache_stem(cache, digest=digest, request_id=request["request_id"])
        if from_cache:
            got = grid.read_cached(request, stem, address=ut.address, canonical_form=observer.canonical)
        else:
            if index or pause_first:
                sleep(grid.REQUEST_INTERVAL_SECONDS)
            stem.parent.mkdir(parents=True, exist_ok=True)
            got = grid.read_live(request, stem, sleep=sleep, fetch=fetch, address=ut.address,
                                 canonical_form=observer.canonical)
        observed = observer.split(got.payload, query=request["query"])
        hold(observed, request)
        rows = table(observed.text, request)
        out.append(Answer(request, got, observed, rows, meanings(observed.text, where=request["request_id"])))
        print(f"  {request['request_id']}: {len(rows)} instants, {observed.service_state['target_solution']}, "
              f"EOP {observed.service_state['earth_orientation_file']}, resource {got.resource_sha256[:12]}... "
              f"({got.kind})", flush=True)
    return out


# ======================================================================================
# Locating: plateaus on printed angles
# ======================================================================================


def wrapped(a: str, b: str) -> Decimal:
    """b − a, exact on the printed decimals, taken into (−180, 180]: the step from one printed angle to the next."""
    d = Decimal(b) - Decimal(a)
    while d > 180:
        d -= 360
    while d <= -180:
        d += 360
    return d


def _sign(d: Decimal) -> int:
    return (d > 0) - (d < 0)


def extrema(values: list[str]) -> list[tuple[str, int, int]]:
    """Every local extremum of a printed sequence: (``maximum`` | ``minimum``, first index, last index of its
    plateau). An end of the sequence is never one."""
    steps = [(i, _sign(wrapped(values[i], values[i + 1]))) for i in range(len(values) - 1)]
    moving = [(i, s) for i, s in steps if s]
    out = []
    for (i, s), (j, t) in zip(moving, moving[1:]):
        if s > 0 > t:
            out.append(("maximum", i + 1, j))
        elif s < 0 < t:
            out.append(("minimum", i + 1, j))
    return out


def backward_spans(instants: list[datetime], values: list[str]) -> tuple[list[dict], list[dict]]:
    """The coarse lattice's backward spans: each maximum with the minimum after it. Returns the spans and the
    extrema left unpaired at the lattice's two ends. ⭐ :func:`extrema` alternates by construction."""
    found = extrema(values)
    leftover = []
    if found and found[0][0] == "minimum":
        leftover.append(found.pop(0))
    if found and found[-1][0] == "maximum":
        leftover.append(found.pop())
    spans = []
    for (_a, i, j), (_b, k, l) in zip(found[0::2], found[1::2]):
        spans.append({"maximum": (i, j), "minimum": (k, l), "from": instants[i], "to": instants[l]})
    unpaired = [{"kind": kind, "at": instants[i]} for kind, i, _j in leftover]
    return spans, unpaired


def plateau(instants: list[datetime], values: list[str], kind: str, *, where: str) -> dict:
    """The one plateau of a printed angle in a bracket, every check applied. ⛔ Refused: the extreme value printed
    in two runs; the angle moving away from it on its way in or back toward it on its way out; the plateau at an end
    of the bracket."""
    if len(values) < 3:
        raise Refusal(f"{where}: a bracket of {len(values)} instants")
    sign = 1 if kind == "maximum" else -1
    unwrapped = [Decimal(0)]
    for a, b in zip(values, values[1:]):
        unwrapped.append(unwrapped[-1] + wrapped(a, b))
    extreme = max(unwrapped) if sign > 0 else min(unwrapped)
    run = [i for i, u in enumerate(unwrapped) if u == extreme]
    first, last = run[0], run[-1]
    if run != list(range(first, last + 1)):
        raise Refusal(f"{where}: the {kind} is printed in more than one run")
    if first == 0 or last == len(values) - 1:
        raise Refusal(f"{where}: the {kind} plateau touches an end of the bracket")
    for i in range(len(values) - 1):
        step = sign * (unwrapped[i + 1] - unwrapped[i])
        if (i < first and step < 0) or (i >= last and step > 0):
            raise Refusal(f"{where}: the printed angle turns at {instants[i]} outside the {kind} plateau")
    return {"plateau_ut": [_ut(instants[first]), _ut(instants[last])], "plateau_instants": last - first + 1,
            "printed_deg": values[first],
            "before": {"ut": _ut(instants[first - 1]), "printed_deg": values[first - 1]},
            "after": {"ut": _ut(instants[last + 1]), "printed_deg": values[last + 1]},
            "_first": instants[first], "_last": instants[last]}


def _series(answers: list[Answer], column: int) -> tuple[list[datetime], list[str]]:
    rows = [r for a in answers for r in a.rows]
    instants = [r[0] for r in rows]
    if any(b - a <= timedelta(0) for a, b in zip(instants, instants[1:])):
        raise Refusal("the coarse blocks are not contiguous and in order")
    return instants, [r[column - 2] for r in rows]


def coarse_stations(found: list[Apparition], coarse: list[Answer]) -> tuple[list[dict], list[dict]]:
    """Each printed station with the coarse plateau of each angle, matched through the backward spans."""
    stations, outside = [], []
    for body in BODY_COMMANDS:
        mine = [a for a in found if a.body == body]
        if not mine:
            continue
        answers = [a for a in coarse if a.request["body"] == body]
        for a, b in zip(answers, answers[1:]):
            if b.rows[0][0] - a.rows[-1][0] != COARSE_STEP:
                raise Refusal(f"{body}: the coarse blocks are not contiguous")
        matched: dict[str, list[dict]] = {}
        for key, column, _d in ANGLES:
            instants, values = _series(answers, column)
            spans, unpaired = backward_spans(instants, values)
            for u in unpaired:
                if mine[0].first <= u["at"] <= mine[-1].second:
                    raise Refusal(f"{body} {key}: an unpaired {u['kind']} at {u['at']} inside the published span")
            pairs = []
            for app in mine:
                hits = [s for s in spans if s["from"] <= app.second and app.first <= s["to"]]
                if len(hits) != 1:
                    raise Refusal(f"{body} {key}: apparition {app.index} ({_ut(app.first)}) overlaps "
                                  f"{len(hits)} backward spans, not one")
                pairs.append(hits[0])
            if len({id(s) for s in pairs}) != len(pairs):
                raise Refusal(f"{body} {key}: one backward span overlaps two published apparitions")
            extra = [s for s in spans if s not in pairs]
            for s in extra:
                if not (s["to"] < mine[0].first or s["from"] > mine[-1].second):
                    raise Refusal(f"{body} {key}: a backward span {s['from']} .. {s['to']} inside the published "
                                  "span overlaps no published apparition")
            outside.append({"body": body, "angle": key, "spans_outside_the_published_span": len(extra),
                            "unpaired_at_the_lattice_ends": len(unpaired)})
            matched[key] = [dict(s, instants=instants, values=values) for s in pairs]
        for n, app in enumerate(mine):
            for station, kind, printed in (("first", "maximum", app.first), ("second", "minimum", app.second)):
                coarse_found = {}
                for key, _c, _d in ANGLES:
                    s = matched[key][n]
                    i, j = s[kind]
                    first, last = s["instants"][i], s["instants"][j]
                    coarse_found[key] = {"plateau": [first, last],
                                         "bracket": (first - COARSE_STEP, last + COARSE_STEP),
                                         "backward_steps": s["minimum"][0] - s["maximum"][1]}
                stations.append({"body": body, "apparition": app.index, "station": station, "extremum": kind,
                                 "published": printed, "app": app, "coarse": coarse_found})
    return stations, outside


def fine_stations(stations: list[dict], fine: list[Answer]) -> None:
    by_id = {a.request["request_id"]: a for a in fine}
    for s in stations:
        answers = [by_id[i] for i in s["fine_requests"]]
        s["fine"] = {}
        for key, column, _d in ANGLES:
            low, high = s["coarse"][key]["bracket"]
            rows = [r for a in answers for r in a.rows if low <= r[0] <= high]
            if len(rows) != int((high - low) / FINE_STEP) + 1:
                raise Refusal(f"{s['body']} {s['apparition']} {s['station']} {key}: the fine bracket is not whole")
            where = f"{s['body']} apparition {s['apparition']} {s['station']} {key}"
            s["fine"][key] = plateau([r[0] for r in rows], [r[column - 2] for r in rows], s["extremum"],
                                     where=where)


# ======================================================================================
# The rows
# ======================================================================================


def _minutes(delta: timedelta) -> int:
    return int(delta / timedelta(minutes=1))


def _span(a_first: datetime, a_last: datetime, b_first: datetime, b_last: datetime, *, widen: int = 2) -> dict:
    """a − b in whole minutes: over the plateaus, and the open bound the brackets allow (a minute either side of
    each plateau; ``widen`` = 1 where a is a printed minute rather than a plateau)."""
    low, high = _minutes(a_first - b_last), _minutes(a_last - b_first)
    return {"over_plateaus": [low, high], "open_bound": [low - widen, high + widen]}


def _public(found: dict) -> dict:
    return {k: v for k, v in found.items() if not k.startswith("_")}


def station_rows(stations: list[dict]) -> list[dict]:
    rows = []
    for s in stations:
        ra, lon = s["fine"]["right_ascension"], s["fine"]["ecliptic_longitude"]
        published = s["published"]
        rows.append({
            "section": "station",
            "body": s["body"], **{k: v for k, v in target(s["body"]).items() if k != "body"},
            "apparition": s["apparition"], "station": s["station"], "extremum": s["extremum"],
            "published_ut": _ut(published),
            "right_ascension": _public(ra),
            "ecliptic_longitude": _public(lon),
            "derived": {
                "longitude_minus_right_ascension_minutes": _span(lon["_first"], lon["_last"], ra["_first"],
                                                                 ra["_last"]),
                "published_minus_right_ascension_minutes": _span(published, published, ra["_first"], ra["_last"],
                                                                 widen=1),
                "published_on_the_right_ascension_plateau": ra["_first"] <= published <= ra["_last"],
            },
            "coarse_plateaus_ut": {key: [_ut(t) for t in s["coarse"][key]["plateau"]] for key, _c, _d in ANGLES},
            "requests": s["fine_requests"],
        })
    return rows


def arc(first: str, second: str) -> str:
    """(first − second) mod 360, exact on the printed decimals, written to the printed decimals. ⚠ A Decimal
    remainder takes the dividend's sign, so a negative one is brought into [0, 360) here."""
    d = (Decimal(first) - Decimal(second)) % 360
    if d < 0:
        d += 360
    return f"{d:.7f}"


def apparition_rows(stations: list[dict]) -> list[dict]:
    rows = []
    for first, second in zip(stations[0::2], stations[1::2]):
        app = first["app"]
        assert (first["station"], second["station"]) == ("first", "second") and second["app"] is app
        lon1, lon2 = first["fine"]["ecliptic_longitude"], second["fine"]["ecliptic_longitude"]
        ra1, ra2 = first["fine"]["right_ascension"], second["fine"]["right_ascension"]
        value = arc(lon1["printed_deg"], lon2["printed_deg"])
        if not Decimal(0) < Decimal(value) < Decimal(180):
            raise Refusal(f"{app.body} {app.index}: an arc of {value} degrees")
        rows.append({
            "section": "apparition",
            "body": app.body, **{k: v for k, v in target(app.body).items() if k != "body"},
            "apparition": app.index,
            "published_ut": [_ut(app.first), _ut(app.second)], "published_days": app.printed_days,
            "ecliptic_longitude_printed_deg": [lon1["printed_deg"], lon2["printed_deg"]],
            "derived": {
                "arc_deg": value,
                "longitude_backward_minutes": _span(lon2["_first"], lon2["_last"], lon1["_first"], lon1["_last"]),
                "right_ascension_backward_minutes": _span(ra2["_first"], ra2["_last"], ra1["_first"],
                                                          ra1["_last"]),
            },
            "coarse_backward_steps": {key: first["coarse"][key]["backward_steps"] for key, _c, _d in ANGLES},
        })
    return rows


# ======================================================================================
# The record
# ======================================================================================


def acquisition_rows(answered: list[Answer], *, kind: str) -> list[dict]:
    return [{
        "finding": "retrieval", "request_id": a.request["request_id"], "retrieval_kind": kind, "url": a.got.url,
        "resource_sha256": a.got.resource_sha256, "resource_bytes": a.got.resource_bytes,
        "acquired_on": a.got.acquired_on, "service_state": a.observed.service_state,
        "classified_as_transaction": list(a.observed.envelope_excluded), "instants": len(a.rows),
    } for a in answered]


def one_meaning(answered: list[Answer]) -> dict[str, str]:
    """⛔ Every response states the same meanings, or nothing is written."""
    first = answered[0].meanings
    for a in answered[1:]:
        if a.meanings != first:
            raise Refusal(f"{a.request['request_id']}: the service states another meaning than "
                          f"{answered[0].request['request_id']}")
    return first


def build_header(answered: list[Answer], *, generator, source: dict, stations: list[dict], outside: list[dict],
                 rows: int) -> Header:
    states = [a.observed.service_state for a in answered]
    bodies = [entry["body"] for entry in source["per_body"]]
    return Header(
        fixture_kind="numeric_pin", reference="R1", generator=generator, generated=today(),
        title="The stations of published retrograde apparitions, in apparent right ascension and in ecliptic "
              "longitude of date, as the publisher's ephemeris service prints them",
        oracle={
            "publisher": "JPL Solar System Dynamics", "service": "Horizons", "endpoint": service.ENDPOINT,
            "user_agent": USER_AGENT,
            "interface": [json.loads(x) for x in sorted({json.dumps({k: s[k] for k in observer.EXPECTED_INTERFACE},
                                                                    sort_keys=True) for s in states})],
            "acquired_on": sorted({a.got.acquired_on for a in answered}),
            "solutions_that_answered": sorted({f"{s['target_solution']}/{s['center_solution']}" for s in states}),
            "earth_orientation": sorted({f"{s['earth_orientation_file']} ({s['earth_orientation_coverage']})"
                                         for s in states}),
            "the_service_on_each_column": one_meaning(answered),
        },
        request={
            "endpoint": service.ENDPOINT, "user_agent": USER_AGENT,
            "address_encoding": "parameters sorted; a space sent as %20, as the interface's document asks",
            "common_query": [{"parameter": k, "value": v} for k, v in sorted(COMMON_QUERY.items())],
            "center": CENTER, "targets": [target(b) for b in bodies],
            "apparitions": {"from": source, "count": source["apparitions"]},
            "lattices": {"coarse": {"step": COARSE_STEP_SIZE, "rule": COARSE_RULE},
                         "fine": {"step": FINE_STEP_SIZE, "rule": FINE_RULE}},
            "queries": [{"request_id": a.request["request_id"], "phase": a.request["phase"],
                         "query": [{"parameter": k, "value": v} for k, v in sorted(a.request["query"].items())],
                         "resource_sha256": a.got.resource_sha256} for a in answered],
            "one_at_a_time": True,
        },
        classification={"station": {"class": "reference_only"}, "apparition": {"class": "reference_only"}},
        budget_row=None,
        row_schema={
            "station": "one row per printed station: where each printed angle is extremal on the minute lattice",
            "angle": "right_ascension and ecliptic_longitude each: plateau_ut = the first and last whole UT minute printing the "
                                                    "extreme value; printed_deg = that value, degrees, as printed; "
                                                    "before/after = the lattice instants either side, as printed. "
                                                    "The extremum lies strictly between before.ut and after.ut",
            "published_ut": "the transcription's printed instant, UT, to the minute",
            "derived_minutes": "every derived.*_minutes: a − b in whole minutes: over_plateaus = [a.first − b.last, a.last − b.first]; "
                                 "open_bound widens it by the minute either side of each plateau",
            "derived_on_plateau": "derived.published_on_the_right_ascension_plateau: the printed minute is one of the plateau's minutes",
            "apparition": "one row per apparition: the printed longitudes at its two stations",
            "derived_arc": "derived.arc_deg: (first − second) mod 360 on the printed longitudes, exact, degrees; the motion "
                           "between is backward or still at every coarse step (no extremum lies between the pair)",
            "derived_backward": "derived.longitude_backward_minutes and right_ascension_backward_minutes: the "
                                "second station − the first",
            "coarse_backward_steps": "coarse steps from the first plateau's last instant to the second's first",
        },
        summary={"rows": rows, "stations": len(stations), "apparitions": source["apparitions"],
                 "requests": len(answered),
                 "coarse_requests": sum(1 for a in answered if a.request["phase"] == "coarse"),
                 "fine_requests": sum(1 for a in answered if a.request["phase"] == "fine"),
                 "outside_the_published_span": outside, "host": host_record()},
        notes=[
            f"⭐ Every published instant is {CREDIT}, as the transcription named by its digest records it.",
            "⭐ A plateau's resolution is the printed decimals: nine for right ascension, seven for longitude "
            "(asserted on every value). Where a body moves slowly the longitude prints one value for many minutes.",
            "⛔ The service's printed rate of right ascension (quantity 3) is not read: on 2026-12-07 it crossed zero "
            "about two hours before the printed right ascension of Saturn's system barycentre was extremal.",
            "⚠ The targets for Mars, Jupiter and Saturn are system barycentres. On 2026-12-07, at one Saturn "
            "station, the body centre's printed right ascension was extremal four to five minutes earlier.",
            "⛔ No station is compared with a model and no verdict is written.",
            service.REPRODUCIBILITY_CONDITION, service.ACQUISITION_LIMIT,
        ],
    )


# ======================================================================================
# The run
# ======================================================================================


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--apparitions", required=True, type=Path)
    parser.add_argument("--apparitions-sha256", required=True)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--cache", default=HERE.parent / "cache", type=Path)
    parser.add_argument("--from-cache", action="store_true", help="read the copies a live run kept; send nothing")
    parser.add_argument("--plan-only", action="store_true", help="print the coarse plan; send nothing")
    args = parser.parse_args(argv)
    generator = None if args.plan_only else generator_for(HERE / Path(SCRIPT).name)
    print(describe_reserved_names())
    found, source = apparitions(args.apparitions, args.apparitions_sha256)
    coarse = coarse_plan(found)
    stations_count = 2 * len(found)
    print(f"{len(found)} apparitions {source['per_body']}, {stations_count} stations; {len(coarse)} coarse requests "
          f"({sum(len(lattice(r)) for r in coarse)} instants), then one fine request per station (two where its "
          f"brackets lie more than three days apart); as {USER_AGENT}", flush=True)
    if args.plan_only:
        return 0
    values_path, record_path = args.out / VALUES_PATH, args.out / ACQUISITION_PATH
    for path in (values_path, record_path):
        if path.exists():
            raise Refusal(f"{path} exists; a record is never overwritten")
    digest = source["sha256"]
    answered = read(coarse, cache=args.cache, digest=digest, from_cache=args.from_cache)
    stations, outside = coarse_stations(found, answered)
    fine = fine_plan(stations)
    print(f"{len(fine)} fine requests", flush=True)
    fine_answered = read(fine, cache=args.cache, digest=digest, from_cache=args.from_cache, pause_first=True)
    fine_stations(stations, fine_answered)
    answered += fine_answered
    rows = station_rows(stations) + apparition_rows(stations)
    kind = "cache_read" if args.from_cache else "live_request"
    header = build_header(answered, generator=generator, source=source, stations=stations, outside=outside,
                          rows=len(rows))
    written = write_jsonl(values_path, header, rows)
    values_sha256 = hashlib.sha256(values_path.read_bytes()).hexdigest()
    record = grid.build_acquisition_header(kind=kind, values_sha256=values_sha256, generator=generator,
                                           version=observer.EXPECTED_INTERFACE["interface_version"])
    record = dataclasses.replace(
        record, title="How the stations of published retrograde apparitions were obtained",
        oracle={**record.oracle, "values_file": {"path": VALUES_PATH, "sha256": values_sha256}})
    write_jsonl(record_path, record, acquisition_rows(answered, kind=kind))
    print(f"wrote {written} rows -> {values_path} (sha256 {values_sha256[:16]}...); record ({kind}) -> {record_path}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (Refusal, ServiceFormatError, AcquisitionError) as exc:
        print(f"REFUSED: {exc}", file=sys.stderr)
        raise SystemExit(2)
