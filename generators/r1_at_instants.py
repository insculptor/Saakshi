"""R1 — the apparent geocentric state of each body at the instants that a file names for it.

A file of instants (JSONL: a header, then rows with a ``target``, the body's NAIF integer, and ``jd_tdb`` with its bit
pattern, one double of TDB) is read by its digest. The publisher's ephemeris service is asked, from the geocentre, for
each body's state in the ICRF with light-time and stellar aberration at that body's own instants, and every value is
written down as printed, with its bit pattern. The rows have the members of the geocentric grid's rows.

* ⭐ Everything about the service is the geocentric grid's, by import: the request, the response's split, every statement
  that an answer is held to, the live and the cache-read paths, the rows.
* ⭐ **The echo** is ``r1_moon_at_labels.py``'s, by import: the instants are finer than what the service prints, are sent
  as their exact decimals, and each line must come back as near its own instant as it is printed. ⚠ That is what was
  printed, not proof of what was computed with.
* ⛔ Refused: a file with another digest, a number that is not its pattern's, a body the grid does not ask, an element
  given twice.
* ⛔ ``reference_only``, no budget row. ⛔ **Recorder, never explainer.**

Usage:
    python generators/r1_at_instants.py --instants FILE --instants-sha256 HEX --chunk-size N --out DIR
        [--cache DIR] [--from-cache] [--plan-only]
"""

from __future__ import annotations

import argparse
import dataclasses
import hashlib
import json
import sys
import time
from pathlib import Path
from typing import Callable, Sequence

HERE = Path(__file__).resolve().parent
sys.dont_write_bytecode = True
for _path in (str(HERE.parent / "src"), str(HERE)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from saakshi import service  # noqa: E402
from saakshi.acquisition import USER_AGENT, AcquisitionError, retrieve  # noqa: E402
from saakshi.fixture import Header, bits, describe_reserved_names, write_jsonl  # noqa: E402
from saakshi.provenance import generator_for, host_record, today  # noqa: E402
from saakshi.service import ServiceFormatError  # noqa: E402

import r1_geocentric_vectors as grid  # noqa: E402
from r1_moon_at_labels import echoed, exact_decimal  # noqa: E402

SCRIPT = "generators/r1_at_instants.py"
VALUES_PATH = "service/r1-at-instants.jsonl"
ACQUISITION_PATH = "service/r1-at-instants-acquisition.jsonl"
CACHE_SUBDIRECTORY = "r1-at-instants"
CENTER = "500@399"
CORRECTION = "LT+S"
REASON = "named by the file of instants"
Refusal = grid.Refusal


def read_instants(path: Path, expected_sha256: str) -> dict[int, list[float]]:
    """Each body's instants, ascending; the bodies in the grid's order."""
    data = path.read_bytes()
    actual = hashlib.sha256(data).hexdigest()
    if actual != expected_sha256:
        raise Refusal(f"the file of instants' sha256 is {actual}, not {expected_sha256}")
    order = [grid.naif_target(t["command"]) for t in grid.TARGETS]
    found: dict[int, dict[str, float]] = {}
    for number, line in enumerate(data.decode("utf-8").splitlines(), start=1):
        row = json.loads(line)
        if row.get("record") != "row":
            continue
        target, jd, pattern = row.get("target"), row.get("jd_tdb"), row.get("jd_tdb_bits")
        if type(target) is not int or target not in order:
            raise Refusal(f"line {number}: {target!r} is not a body asked here")
        if not isinstance(jd, float) or bits(jd) != pattern:
            raise Refusal(f"line {number}: jd_tdb and its pattern are different numbers")
        if pattern in found.setdefault(target, {}):
            raise Refusal(f"line {number}: the element ({target}, {pattern}) is given twice")
        found[target][pattern] = jd
    if not found:
        raise Refusal("the file names no instant")
    return {t: sorted(found[t].values()) for t in order if t in found}


def epochs(instants: Sequence[float]) -> list[grid.Epoch]:
    return [grid.Epoch(jd_tdb=jd, reasons=[REASON]) for jd in instants]


def plan(instants: dict[int, list[float]], size: int) -> list[dict]:
    """Every request in the order it is sent: body by body, ``size`` instants each."""
    if size < 1:
        raise Refusal(f"{size} instants to a request")
    slug, out = grid.CORRECTION_SLUGS[CORRECTION], []
    for target in grid.TARGETS:
        own = epochs(instants.get(grid.naif_target(target["command"]), []))
        for k in range(0, len(own), size):
            piece = own[k:k + size]
            query = {**grid.query_for(command=target["command"], center=CENTER, correction=CORRECTION, instants=piece),
                     "TLIST": "'" + ",".join(exact_decimal(e.jd_tdb) for e in piece) + "'"}
            out.append({"request_id": f"{slug}-{target['command']}-c{k // size:02d}", "correction": CORRECTION,
                        "target": target, "chunk": k // size, "instants": piece, "query": query})
    return out


def stem_of(cache: Path, request: dict) -> Path:
    """⭐ Keyed on the body and on the very instants of the request: no other request's copy can stand in for it."""
    return (cache / CACHE_SUBDIRECTORY / f"{request['target']['command']}-c{request['chunk']:02d}-"
            f"{grid.epoch_set_digest(request['instants'])[:16]}")


def read(requests: list[dict], *, cache: Path, from_cache: bool, sleep: Callable[[float], None] = time.sleep,
         fetch: Callable[..., object] = retrieve):
    """Every request in order, one at a time, each answer held before the next is sent."""
    out, version = [], None
    for index, request in enumerate(requests):
        stem = stem_of(cache, request)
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


def header_for(answered, instants: dict[int, list[float]], *, version: str, generator, file_sha256: str, size: int) -> Header:
    first, section = answered[0][2], f"state_{grid.CORRECTION_SLUGS[CORRECTION]}"
    distinct = sorted({jd for own in instants.values() for jd in own})
    count = sum(len(own) for own in instants.values())
    return Header(
        fixture_kind="numeric_pin", reference="R1", generator=generator, generated=today(),
        title="The apparent geocentric ICRF state of each body at the instants a file names for it",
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
            "center": {"command": CENTER, **grid.CENTERS[CENTER]},
            "targets": [dict(t) for t in grid.TARGETS if grid.naif_target(t["command"]) in instants],
            "corrections": [{"vec_corr": CORRECTION, "documented_as": grid.CORRECTIONS[CORRECTION]}],
            "instants": {"rule": "each body's own instants, as the file named gives them", "file_sha256": file_sha256,
                         "count": len(distinct), "set_sha256": grid.epoch_set_digest(epochs(distinct)),
                         "by_body": [{"target": t, "count": len(own)} for t, own in instants.items()], "chunk_size": size},
            "queries": [{"request_id": r["request_id"], "query": [{"parameter": k, "value": v}
                                                                  for k, v in sorted(r["query"].items())],
                         "resource_sha256": g.resource_sha256} for r, g, _s in answered],
            "one_at_a_time": True, "request_interval_seconds": grid.REQUEST_INTERVAL_SECONDS,
            "regenerate": f"{SCRIPT} --instants <file> --instants-sha256 <hex> --chunk-size {size} --out <dir>",
        },
        classification={section: {"class": "reference_only"}},
        section_units={section: {"value": list(grid.SECTION_UNITS)}},
        row_schema={"value": "THE PIN — the nine printed values in `component_order`",
                    "component_order": list(grid.COMPONENTS),
                    "jd_tdb": "the instant asked, one double — ⚠ display; `jd_tdb_bits` is the value"},
        summary={"rows": count, "requests": len(answered), "targets": len(instants), "instants": len(distinct),
                 "host": host_record()},
        notes=["⛔ reference_only, with no band and no budget row.",
               "⭐ The service prints a Julian date to 9 decimals and a calendar date to 0.0001 s; these instants are finer, "
               "and were sent as their exact decimals. Each line was held to its instant as near as both are printed. ⚠ "
               "That is what was printed, not proof of what was computed with.",
               service.REPRODUCIBILITY_CONDITION, service.ACQUISITION_LIMIT],
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--instants", required=True, type=Path)
    parser.add_argument("--instants-sha256", required=True)
    parser.add_argument("--chunk-size", required=True, type=int, help="the most instants of one request")
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--cache", default=HERE.parent / "cache", type=Path)
    parser.add_argument("--from-cache", action="store_true", help="read the copies a live run kept; send nothing")
    parser.add_argument("--plan-only", action="store_true", help="print the requests; send nothing")
    args = parser.parse_args(argv)
    generator = None if args.plan_only else generator_for(HERE / Path(SCRIPT).name)
    print(describe_reserved_names())
    instants = read_instants(args.instants, args.instants_sha256)
    requests = plan(instants, args.chunk_size)
    print(f"{sum(map(len, instants.values()))} elements of {len(instants)} bodies, {len(requests)} requests, the longest "
          f"address {max(len(service.build_url(r['query'])) for r in requests)} characters; as {USER_AGENT}", flush=True)
    if args.plan_only:
        for r in requests:
            print(f"  {r['request_id']}: {len(r['instants'])} instants, {len(service.build_url(r['query']))} characters")
        return 0
    values, how = args.out / VALUES_PATH, args.out / ACQUISITION_PATH
    for path in (values, how):
        if path.exists():
            raise Refusal(f"{path} exists; a record is never overwritten")
    answered, version = read(requests, cache=args.cache, from_cache=args.from_cache)
    rows = grid.rows_for(answered, center=CENTER)
    if [(r["target"], r["jd_tdb"]) for r in rows] != [(t, jd) for t, own in instants.items() for jd in own]:
        raise Refusal("the rows are not the elements asked")
    kind = "cache_read" if args.from_cache else "live_request"
    written = write_jsonl(values, header_for(answered, instants, version=version, generator=generator,
                                             file_sha256=args.instants_sha256, size=args.chunk_size), rows)
    digest = hashlib.sha256(values.read_bytes()).hexdigest()
    record = grid.build_acquisition_header(kind=kind, values_sha256=digest, generator=generator, version=version)
    write_jsonl(how, dataclasses.replace(
        record, title="How each body's states at a file's instants were obtained",
        oracle={**record.oracle, "values_file": {"path": VALUES_PATH, "sha256": digest}}),
        grid.acquisition_rows(answered, kind=kind))
    print(f"wrote {written} rows -> {values} (sha256 {digest[:16]}...); record ({kind}) -> {how}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (Refusal, ServiceFormatError, AcquisitionError) as exc:
        print(f"REFUSED: {exc}", file=sys.stderr)
        raise SystemExit(2)
