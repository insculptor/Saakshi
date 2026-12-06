"""R1 — geocentric ICRF states at instants stated in UT, each row carrying the service's own TDB - UT as printed.

For every instant of an instants file (named by its digest), each written as a civil date and time in UT, the
publisher's ephemeris service is asked for the geocentric ICRF states of the Sun, the Moon, Mercury, Venus and the
system barycentres of Mars to Pluto, geometric and with light-time and stellar aberration, with its time scale set to
UT and its TDB - UT printed on every row. Every value is written down as printed, with its bit pattern.

* ⭐ **The request set is the geocentric grid's, by import**: centre, frame, reference system, units, table, CSV,
  FRACSEC, the targets, the corrections' words, the response's split and every statement an answer is held to;
  three parameters differ, and only three: ``TIME_TYPE 'UT'``, ``VEC_DELTA_T 'YES'`` and ``TLIST_TYPE 'CAL'``.
  ⛔ A different time scale is a different request set, so this is a generator of its own, never a flag on the grid's.
* ⛔ **The instant sent is the instant recorded.** Each is sent as the instants file writes it, with its 'T' written
  as a space (the service read the 'T' form as "unreadable", 2026-12-06), as one individually quoted value of the
  time list, the list's spaces sent as %20, as the interface's document asks. Nothing is converted on this side: no
  Julian day, no time scale. The service's own Julian day, calendar rendering and TDB - UT are recorded as printed,
  and its calendar rendering is held to the instant sent.
* ⛔ **No time-scale difference is compared or derived here**: TDB - UT is the service's, as printed. Every section is
  ``reference_only``, with no band.
* ⛔ **Recorder, never explainer.**

Usage:
    python generators/r1_geocentric_ut.py --instants FILE --instants-sha256 HEX --out DIR
        [--budget-row ROW] [--cache DIR] [--corrections NONE,LT+S] [--from-cache] [--plan-only]
"""

from __future__ import annotations

import argparse
import dataclasses
import hashlib
import json
import re
import sys
import time
import urllib.parse
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Callable

HERE = Path(__file__).resolve().parent
sys.dont_write_bytecode = True
for _path in (str(HERE.parent / "src"), str(HERE)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from saakshi import service  # noqa: E402
from saakshi.acquisition import USER_AGENT, AcquisitionError, retrieve  # noqa: E402
from saakshi.fixture import Header, describe_reserved_names, patterned, write_jsonl  # noqa: E402
from saakshi.provenance import generator_for, host_record, today  # noqa: E402
from saakshi.service import ServiceFormatError  # noqa: E402

import r1_geocentric_vectors as grid  # noqa: E402

SCRIPT = "generators/r1_geocentric_ut.py"
VALUES_PATH = "service/r1-geocentric-ut.jsonl"
ACQUISITION_PATH = "service/r1-geocentric-ut-acquisition.jsonl"
CACHE_SUBDIRECTORY = "r1-geocentric-ut"
CENTER = "500@399"
Refusal = grid.Refusal

TARGETS = grid.TARGETS
DEFAULT_CORRECTIONS = "NONE,LT+S"

#: ⭐ The three parameters that differ from the grid's request set, and why each.
QUERY_CHANGES: dict[str, tuple[str, str]] = {
    "TIME_TYPE": ("'UT'", "the instants are stated in UT, and the service is told so"),
    "VEC_DELTA_T": ("'YES'", "every row carries the service's TDB - UT, as printed"),
    "TLIST_TYPE": ("'CAL'", "the instants are sent as calendar dates, as written, never as Julian days"),
}
COMMON_QUERY: dict[str, str] = {**grid.COMMON_QUERY, **{k: v for k, (v, _why) in QUERY_CHANGES.items()}}

#: ⛔ The table's columns, asserted. ⭐ Pinned from the answer read on 2026-12-06 (the space in "(UT )" is the
#: service's own).
EXPECTED_COLUMNS: tuple[str, ...] = ("JDUT", "Calendar Date (UT )", "delta-T", *grid.COMPONENTS)
TABLE_HEADER = re.compile(r"^ *JDUT ,.*$", re.M)
#: ⛔ The symbols the answer must define as pinned: its Julian day's scale, and what its third column is.
EXPECTED_SYMBOLS: tuple[str, ...] = (
    "JDUT     Julian Day Number, Universal Time",
    "del_T    Time-scale conversion difference TDB - UT (s)",
)
#: ⛔ The answer's TIME section, character for character (trailing spaces cut). ⭐ Pinned from the answer read on
#: 2026-12-06; quoted, never interpreted. An answer stating anything else is a stop.
EXPECTED_TIME_SECTION = (
    'Times PRIOR to 1962 are UT1, a mean-solar time closely related to the\n'
    'prior but now-deprecated GMT. Times AFTER 1962 are in UTC, the current\n'
    'civil or "wall-clock" atomic time-scale. UTC is kept within 0.9 seconds\n'
    'of UT1 using integer leap-seconds for 1972 and later years.\n'
    '\n'
    '  Conversion from the internal Barycentric Dynamical Time (TDB) of solar\n'
    'system dynamics to the discontinuous civil UT time-scale has not been\n'
    'determined for UTC times after the next July or January 1st. Therefore,\n'
    'the last known leap-second is used as a constant over future intervals,\n'
    'a condition noted here as "UT~".\n'
    '\n'
    '  Future but as yet undetermined leap-seconds can be expected to change\n'
    'time-tags in the "UT~" interval and, in general, the UT scale may not be\n'
    'suitable for purposes that assume time-tag continuity in the ephemeris.\n'
    'Output in continuous TDB and TT timescales may instead be requested,\n'
    "though these are not linked to Earth's rotation.\n"
    '\n'
    '  Time-tags refer to the UT time-scale conversion from TDB on Earth\n'
    'regardless of observer location within the solar system, although clock\n'
    'rates may differ due to the local gravity field and no analog to "UT"\n'
    'may be defined for that location.'
)
#: ⛔ What the answer must state of its calendar: dates after 1582-Oct-15 are Gregorian under it, and every instant
#: asked here is after that day (a list holding an earlier one is refused).
EXPECTED_CALENDAR_MODE = "Mixed Julian/Gregorian"
FIRST_GREGORIAN_DAY = (1582, 10, 15)

_WRITTEN = re.compile(r"(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2}):(\d{2})(\.\d+)?")
_ECHO = re.compile(r"A\.D\. (\d{4})-([A-Z][a-z]{2})-(\d{2}) (\d{2}):(\d{2}):(\d{2})(\.\d+)")
_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


@dataclass(frozen=True)
class Instant:
    """One instant asked: as the file writes it, as it was sent, and why."""

    written: str
    reasons: tuple[str, ...]
    source_sha256: str

    @property
    def sent(self) -> str:
        """⭐ The one change: the 'T' written as a space, the calendar form the service reads."""
        return self.written.replace("T", " ", 1)

    def fields(self) -> tuple[int, int, int, int, int, int, Decimal]:
        match = _WRITTEN.fullmatch(self.written)
        assert match is not None
        *whole, fraction = match.groups()
        return (*(int(x) for x in whole), Decimal(fraction or "0"))

    def as_json(self) -> dict:
        return {"instant": self.written, "instant_sent": self.sent, "reasons": list(self.reasons),
                "source_sha256": self.source_sha256}


def instants(path: Path, expected: str) -> tuple[list[Instant], dict]:
    """Every instant of the file, in its order, with the file's own statement of where each came from."""
    data = path.read_bytes()
    actual = hashlib.sha256(data).hexdigest()
    if actual != expected:
        raise Refusal(f"the instants file's sha256 is {actual}, not {expected}")
    lines = data.decode("utf-8").splitlines()
    header = json.loads(lines[0])
    if header.get("record") != "header" or header.get("time_scale") != "UT":
        raise Refusal("the instants file does not state its instants are in UT")
    if header.get("calendar") != "Gregorian":
        raise Refusal("the instants file does not state its calendar as Gregorian")
    found = []
    for line in lines[1:]:
        row = json.loads(line)
        written = row.get("instant")
        if not isinstance(written, str) or not _WRITTEN.fullmatch(written):
            raise Refusal(f"an instant {written!r} is not written as YYYY-MM-DDTHH:MM:SS[.fraction]")
        reasons = row.get("reasons")
        if not reasons or not all(isinstance(r, str) and r for r in reasons):
            raise Refusal(f"the instant {written} carries no reason")
        found.append(Instant(written=written, reasons=tuple(reasons), source_sha256=str(row.get("source_sha256"))))
    if not found:
        raise Refusal("the instants file holds no instant")
    if header.get("count") != len(found):
        raise Refusal(f"the instants file states {header.get('count')} instants and holds {len(found)}")
    keys = [i.fields() for i in found]
    if any(a >= b for a, b in zip(keys, keys[1:])):
        raise Refusal("the instants are not in strictly increasing order")
    if keys[0][:3] < FIRST_GREGORIAN_DAY:
        raise Refusal(f"{found[0].written} is before {FIRST_GREGORIAN_DAY}: the service would read it as Julian")
    return found, {"sha256": actual, "title": header.get("title"), "sources": header.get("sources")}


def instant_set_digest(found: list[Instant]) -> str:
    """The digest of the instants as sent: what the cache is keyed on, besides target and correction."""
    return hashlib.sha256("\n".join(i.sent for i in found).encode("utf-8")).hexdigest()


def tlist(found: list[Instant]) -> str:
    """⭐ The time list as the interface's document describes one: individually quoted values, comma-delimited."""
    return ",".join(f"'{i.sent}'" for i in found)


def address(query: dict[str, str]) -> str:
    """The address for a query: the grid's, parameters sorted, but a space sent as %20 (the document's encoding)
    rather than '+'. ⭐ For a query with no space in it, the two are the same address."""
    return service.ENDPOINT + "?" + urllib.parse.urlencode(sorted(query.items()), quote_via=urllib.parse.quote)


def query_for(*, command: str, correction: str, found: list[Instant]) -> dict[str, str]:
    if correction not in grid.CORRECTIONS:
        raise Refusal(f"correction {correction!r} is not one the interface's document names")
    return {**COMMON_QUERY, "CENTER": f"'{CENTER}'", "VEC_CORR": f"'{correction}'", "COMMAND": f"'{command}'",
            "TLIST": tlist(found)}


def chunks(found: list[Instant]) -> list[list[Instant]]:
    return [found[i:i + grid.CHUNK_SIZE] for i in range(0, len(found), grid.CHUNK_SIZE)]


def plan(found: list[Instant], *, corrections: list[str]) -> list[dict]:
    return [{"request_id": f"{grid.CORRECTION_SLUGS[c]}-{t['command']}-c{i:02d}", "correction": c, "target": t,
             "chunk": i, "instants": piece, "query": query_for(command=t["command"], correction=c, found=piece)}
            for c in corrections for t in TARGETS for i, piece in enumerate(chunks(found))]


def cache_stem(cache: Path, *, correction: str, digest: str, command: str, index: int) -> Path:
    return (cache / CACHE_SUBDIRECTORY / "center_500_399" / f"corr_{grid.CORRECTION_SLUGS[correction]}"
            / f"instants_{digest[:16]}_by_{grid.CHUNK_SIZE}" / f"{command}-c{index:02d}")


def split(payload: bytes, *, query: dict[str, str]) -> grid.Response:
    return grid.split(payload, query=query, table_header=TABLE_HEADER)


def echo_holds(echo: str, sent: Instant) -> bool:
    """The service's calendar rendering names the instant sent: the same day, hour, minute and second, and its
    printed fraction within half a unit of its last printed digit of the fraction sent."""
    match = _ECHO.fullmatch(echo)
    if match is None:
        return False
    year, month, day, hour, minute, second, fraction = match.groups()
    printed = (int(year), _MONTHS.index(month) + 1 if month in _MONTHS else 0, int(day), int(hour), int(minute),
               int(second))
    asked = sent.fields()
    half_unit = Decimal(1).scaleb(-(len(fraction) - 1)) / 2
    return printed == asked[:6] and abs(Decimal(fraction) - asked[6]) <= half_unit


def hold(response: grid.Response, request: dict, *, version: str | None) -> str:
    """⛔ Every check an answer is held to. Returns the interface version it named."""
    where = request["request_id"]
    state, correction, command = response.service_state, request["correction"], request["target"]["command"]
    if state.get("interface_source") != grid.EXPECTED_INTERFACE_SOURCE:
        raise Refusal(f"⛔ STOP: {where}: interface {state.get('interface_source')!r}")
    named = state.get("interface_version")
    if named not in grid.ACCEPTED_INTERFACE_VERSIONS or (version is not None and named != version):
        raise Refusal(f"⛔ STOP: {where}: interface version {named!r}")
    for key in ("target_solution", "center_solution"):
        if state.get(key) != grid.EXPECTED_SOLUTION:
            raise Refusal(f"⛔ STOP: {where}: {key} is {state.get(key)!r}, not {grid.EXPECTED_SOLUTION!r}")
    expected_center = grid.CENTERS[CENTER]
    for key, wanted in (("target_echo", command), ("center_echo", expected_center["body"]),
                        ("center_site", expected_center["site"])):
        if response.echo[key] != wanted:
            raise Refusal(f"⛔ STOP: {where}: {key} is {response.echo[key]!r}, not {wanted!r}")
    for key, wanted in (*grid.EXPECTED_STATED.items(), ("calendar_mode", EXPECTED_CALENDAR_MODE)):
        if response.stated.get(key) != wanted:
            raise Refusal(f"⛔ STOP: {where}: the answer states {key} {response.stated.get(key)!r}, not {wanted!r}")
    statement = grid.EXPECTED_CORRECTION_STATEMENTS[correction]
    if response.stated.get("output_type") != statement["output_type"]:
        raise Refusal(f"⛔ STOP: {where}: output type {response.stated.get('output_type')!r}")
    if response.correction_paragraph != statement["paragraph"]:
        raise Refusal(f"⛔ STOP: {where}: the answer's statement of its corrections differs from the one pinned: "
                      f"{response.correction_paragraph!r}")
    if response.time_statement != EXPECTED_TIME_SECTION:
        raise Refusal(f"⛔ STOP: {where}: the answer's TIME section differs from the one pinned")
    for symbol in EXPECTED_SYMBOLS:
        if symbol not in response.resource_text:
            raise Refusal(f"⛔ STOP: {where}: the symbol {symbol.split()[0]} is not defined as pinned")
    if response.columns != EXPECTED_COLUMNS:
        raise Refusal(f"⛔ STOP: {where}: columns {response.columns} are not {EXPECTED_COLUMNS}")
    if len(response.data_rows) != len(request["instants"]):
        raise Refusal(f"⛔ STOP: {where}: {len(response.data_rows)} lines for {len(request['instants'])} instants")
    for fields, instant in zip(response.data_rows, request["instants"]):
        if not echo_holds(fields[1], instant):
            raise Refusal(f"⛔ STOP: {where}: answered for {fields[1]!r} where {instant.sent!r} was sent")
    return named


def read(requests: list[dict], *, cache: Path, digest: str, from_cache: bool,
         sleep: Callable[[float], None] | None = None, fetch: Callable[..., object] | None = None):
    """Every request, in order, one at a time; ⛔ each answer held before the next request is sent."""
    sleep, fetch = sleep or time.sleep, fetch or retrieve
    out, version = [], None
    for index, request in enumerate(requests):
        stem = cache_stem(cache, correction=request["correction"], digest=digest,
                          command=request["target"]["command"], index=request["chunk"])
        if from_cache:
            got = grid.read_cached(request, stem, address=address, table_header=TABLE_HEADER)
        else:
            if index:
                sleep(grid.REQUEST_INTERVAL_SECONDS)
            stem.parent.mkdir(parents=True, exist_ok=True)
            got = grid.read_live(request, stem, sleep=sleep, fetch=fetch, address=address,
                                 table_header=TABLE_HEADER)
        response = split(got.payload, query=request["query"])
        version = hold(response, request, version=version)
        out.append((request, got, response))
        print(f"  {request['request_id']}: {len(response.data_rows)} instants, interface {version}, "
              f"resource {got.resource_sha256[:12]}... ({got.kind})", flush=True)
    return out, version


def rows_for(answered) -> list[dict]:
    rows = []
    for request, _got, response in answered:
        state = response.service_state
        for fields, instant in zip(response.data_rows, request["instants"]):
            printed = list(fields[3:])
            rows.append({
                "section": f"state_{grid.CORRECTION_SLUGS[request['correction']]}",
                "request_id": request["request_id"],
                "target": grid.naif_target(request["target"]["command"]),
                "target_command": request["target"]["command"],
                "target_point": request["target"]["point"],
                "vec_corr": request["correction"],
                "center_command": CENTER,
                "target_solution": state["target_solution"],
                "center_solution": state["center_solution"],
                "interface_version": state["interface_version"],
                "earth_orientation_file": state.get("earth_orientation_file"),
                "instant": instant.written,
                "instant_sent": instant.sent,
                **patterned("jd_ut", float(fields[0])),
                "jd_ut_printed": fields[0],
                "calendar_date": fields[1],
                **patterned("tdb_minus_ut", float(fields[2])),
                "tdb_minus_ut_printed": fields[2],
                **patterned("value", [float(text) for text in printed]),
                "value_printed": printed,
            })
    return rows


def build_values_header(answered, *, version: str, found: list[Instant], source: dict, corrections: list[str],
                        generator, budget_row: str | None) -> Header:
    sections = [f"state_{grid.CORRECTION_SLUGS[c]}" for c in corrections]
    first = {}
    for request, _got, response in answered:
        first.setdefault(request["correction"], response)
    return Header(
        fixture_kind="numeric_pin",
        reference="R1",
        generator=generator,
        generated=today(),
        title="Geocentric ICRF states at instants stated in UT, with the service's TDB - UT on every row",
        oracle={
            "publisher": "JPL Solar System Dynamics",
            "service": "Horizons",
            "endpoint": service.ENDPOINT,
            "user_agent": USER_AGENT,
            "interface": {"source": grid.EXPECTED_INTERFACE_SOURCE, "version": version},
            "acquired_on": sorted({got.acquired_on for _r, got, _s in answered}),
            "solutions_that_answered": sorted({s.service_state["target_solution"] for _r, _g, s in answered}),
            "center_solutions": sorted({s.service_state["center_solution"] for _r, _g, s in answered}),
            "earth_orientation_named": [json.loads(text) for text in sorted({json.dumps(
                {k: s.service_state.get(k) for k in ("earth_orientation_file", "earth_orientation_coverage")},
                sort_keys=True) for _r, _g, s in answered})],
            "stated_by_the_service": {
                **{k: v for k, v in first[corrections[0]].stated.items() if k != "output_type"},
                "role": "what the service stated about its own output, held equal on every response",
            },
            "the_service_on_each_correction": [
                {"vec_corr": c, "documented_as": grid.CORRECTIONS[c], "output_type": first[c].stated["output_type"],
                 "aberrations_and_corrections": first[c].correction_paragraph} for c in corrections],
            "time_section": first[corrections[0]].time_statement,
            "symbols_defined": list(EXPECTED_SYMBOLS),
        },
        request={
            "endpoint": service.ENDPOINT,
            "user_agent": USER_AGENT,
            "common_query": [{"parameter": k, "value": v} for k, v in sorted(COMMON_QUERY.items())],
            "differs_from_the_grid": [{"parameter": k, "value": v, "grid_value": grid.COMMON_QUERY.get(k),
                                       "why": why} for k, (v, why) in sorted(QUERY_CHANGES.items())],
            "center": {"command": CENTER, **grid.CENTERS[CENTER]},
            "corrections": [{"vec_corr": c, "documented_as": grid.CORRECTIONS[c]} for c in corrections],
            "targets": [dict(t) for t in TARGETS],
            "instants": {
                "from": source,
                "rule": ("each instant as the file writes it, sent with its 'T' written as a space and nothing else "
                         "changed; ⛔ no instant converted on this side, to a Julian day or to another scale"),
                "count": len(found),
                "set_sha256": instant_set_digest(found),
                "chunk_size": grid.CHUNK_SIZE,
                "values": [i.as_json() for i in found],
            },
            "address_encoding": "parameters sorted; a space sent as %20, as the interface's document asks",
            "queries": [{"request_id": r["request_id"], "vec_corr": r["correction"],
                         "target_command": r["target"]["command"], "chunk": r["chunk"],
                         "query": [{"parameter": k, "value": v} for k, v in sorted(r["query"].items())],
                         "resource_sha256": got.resource_sha256} for r, got, _s in answered],
            "one_at_a_time": True,
            "request_interval_seconds": grid.REQUEST_INTERVAL_SECONDS,
            "backoff_seconds": list(grid.BACKOFF_SECONDS),
            "regenerate": f"{SCRIPT} --instants <file> --instants-sha256 <hex> --out <dir> -- needs the network, or "
                          "--from-cache to read the copies a live run kept; a cache read is not an acquisition",
        },
        classification={section: {"class": "reference_only"} for section in sections},
        section_units={section: {"value": list(grid.SECTION_UNITS)} for section in sections},
        budget_row=budget_row,
        row_schema={
            "section": "state_none | state_lt_s: the correction the row was answered under",
            "request_id": "the request that answered it, as listed in `request.queries`",
            "target": "the body, as the integer the identifier sent spells",
            "target_command": "the body identifier sent, verbatim",
            "target_point": "body_centre | system_barycentre: which point of the body the state names",
            "vec_corr": "the correction sent, verbatim",
            "center_command": "the centre sent, verbatim",
            "target_solution": "the solution the service named for this body, on this row",
            "center_solution": "the solution named for the centre, likewise",
            "interface_version": "the interface version the response named",
            "earth_orientation_file": "the Earth-orientation file the response named, or null where it named none",
            "instant": "⭐ the instant asked, as the instants file writes it (UT, Gregorian)",
            "instant_sent": "the same instant as sent: its 'T' written as a space, nothing else changed",
            "jd_ut": "the service's Julian day for the instant, UT, as printed (⚠ the service's, not this side's)",
            "jd_ut_printed": "the same as the service printed it",
            "calendar_date": "the service's calendar rendering of the instant, held to `instant_sent`",
            "tdb_minus_ut": ("THE SERVICE'S TDB - UT at the instant, in seconds (its symbol list: 'del_T Time-scale conversion difference TDB - UT (s)'), as printed"),
            "tdb_minus_ut_printed": "the same as the service printed it",
            "value": "THE PIN — the nine printed values, in `component_order`, each in its `component_units` entry",
            "value_bits": "the same nine values as IEEE-754 bit patterns",
            "value_printed": "the same nine values as the service printed them",
            "component_order": list(grid.COMPONENTS),
            "component_units": list(grid.COMPONENT_UNITS),
        },
        summary={
            "rows": sum(len(s.data_rows) for _r, _g, s in answered),
            "rows_by_section": {s: sum(len(x.data_rows) for r, _g, x in answered
                                       if f"state_{grid.CORRECTION_SLUGS[r['correction']]}" == s) for s in sections},
            "requests": len(answered),
            "targets": len(TARGETS),
            "instants": len(found),
            "documents": [dict(d) for d in grid.DOCUMENTS],
            "stated_terms": [dict(t) for t in grid.STATED_TERMS],
            "host": host_record(),
        },
        notes=[
            "⛔ Recorder, never explainer. No row is related to another, no correction is differenced against "
            "another, no time-scale difference is compared with any other, and nothing here says how the service "
            "relates UT to TDB.",
            "⛔ reference_only, with no band: the band a consumer applies to these rows is that consumer's own, set "
            "in its own tree as a reviewed change.",
            "⚠ The instants were asked in UT, explicitly; the service's TIME section, quoted in the header, states "
            "what its UT is before 1962, after it, and beyond its last known leap second.",
            "⚠ The service answers from DE441. A comparison against any other solution carries the difference "
            "between the two solutions, which these rows do not measure.",
            service.REPRODUCIBILITY_CONDITION,
            service.ACQUISITION_LIMIT,
        ],
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--instants", required=True, type=Path)
    parser.add_argument("--instants-sha256", required=True)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--cache", default=HERE.parent / "cache", type=Path)
    parser.add_argument("--corrections", default=DEFAULT_CORRECTIONS)
    parser.add_argument("--budget-row", default=None, help="the id of a row the file is compared against; omitted, "
                                                           "the file names none")
    parser.add_argument("--from-cache", action="store_true", help="read the copies a live run kept; send nothing")
    parser.add_argument("--plan-only", action="store_true", help="print the request count; send nothing")
    args = parser.parse_args(argv)
    generator = None if args.plan_only else generator_for(HERE / Path(SCRIPT).name)
    print(describe_reserved_names())
    corrections = [c.strip() for c in args.corrections.split(",") if c.strip()]
    found, source = instants(args.instants, args.instants_sha256)
    digest = instant_set_digest(found)
    requests = plan(found, corrections=corrections)
    longest = max(len(address(r["query"])) for r in requests)
    print(f"{len(found)} instants (set {digest[:16]}), {len(requests)} requests; longest address {longest} "
          f"characters; as {USER_AGENT}", flush=True)
    if args.plan_only:
        return 0
    values_path, record_path = args.out / VALUES_PATH, args.out / ACQUISITION_PATH
    for path in (values_path, record_path):
        if path.exists():
            raise Refusal(f"{path} exists; a record is never overwritten")
    answered, version = read(requests, cache=args.cache, digest=digest, from_cache=args.from_cache)
    kind = "cache_read" if args.from_cache else "live_request"
    header = build_values_header(answered, version=version, found=found, source=source, corrections=corrections,
                                 generator=generator, budget_row=args.budget_row)
    written = write_jsonl(values_path, header, rows_for(answered))
    values_sha256 = hashlib.sha256(values_path.read_bytes()).hexdigest()
    record = grid.build_acquisition_header(kind=kind, values_sha256=values_sha256, generator=generator,
                                           version=version)
    record = dataclasses.replace(record, title="How the geocentric states at instants stated in UT were obtained",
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
