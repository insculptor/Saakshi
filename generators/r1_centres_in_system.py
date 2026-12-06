"""R1 — four planets' body centres relative to each one's own system barycentre, in the ICRF, one solution per answer.

The publisher's ephemeris service is asked, from the barycentre of each planet's own system, for the geometric state
of that planet's **body centre** — Jupiter, Uranus, Neptune and Pluto — in the ICRF, in TDB, in astronomical units
and days, at exactly the instants of an earlier geocentric values file read by its digest, and every value is written
down as printed, with its bit pattern, beside the service state that answered it.

* ⭐ **One solution answers both points of a pair.** For each pair here, a probe on 2026-12-06 (one geometric request
  at each end of the instant set) read the service naming the same solution for the body and for the barycentre it
  was asked from: :data:`TARGETS`. Every answer of the grid is held to that one solution for both; a second solution,
  or another than the probe's, is a stop before anything is written.
* ⛔ **Two pairs are not asked.** Mars from its system barycentre and Saturn from its own were each answered, on that
  probe, from two solutions — one for the body, another for the barycentre. They are named in :data:`ABSENT`, with
  the probe answers' digests, and nothing is asked in their place.
* ⭐ **Everything else is the earlier generators', by import**: the query every request shares, the response's split,
  every check an answer is held to, the live and cache-read paths, the row shape, and the reading of the earlier
  file's instants. Nothing is defined twice. The centre's echo is held to this file's own table of centres.
* ⭐ **No budget row.** Every section is `reference_only`, so the file is never compared on its own; whatever uses it
  names it by its digest. The header writes the unit of every component (`section_units`).
* ⛔ **No band and no derived value.** Nothing here relates a row to any other row, to another centre or to anything
  else: no difference is computed or written. Whatever these states are taken to mean is decided where they are used.
* ⛔ **Recorder, never explainer.** Nothing here says how the service computes anything, or why it names the
  solutions it names.

Usage:
    python generators/r1_centres_in_system.py --grid-values VALUES.jsonl --grid-values-sha256 HEX --out DIR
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
from pathlib import Path
from typing import Callable

HERE = Path(__file__).resolve().parent
# ⛔ Importing a sibling generator must not write its bytecode beside it: an untracked file is a dirty tree.
sys.dont_write_bytecode = True
for _path in (str(HERE.parent / "src"), str(HERE)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from saakshi import service  # noqa: E402
from saakshi.acquisition import USER_AGENT, AcquisitionError, retrieve  # noqa: E402
from saakshi.fixture import Header, describe_reserved_names, write_jsonl  # noqa: E402
from saakshi.provenance import generator_for, host_record, today  # noqa: E402
from saakshi.service import ServiceFormatError  # noqa: E402

import r1_body_centres as body_centres  # noqa: E402
import r1_geocentric_vectors as grid  # noqa: E402

SCRIPT = "generators/r1_centres_in_system.py"
VALUES_PATH = "service/r1-centres-in-system.jsonl"
ACQUISITION_PATH = "service/r1-centres-in-system-acquisition.jsonl"
CACHE_SUBDIRECTORY = "r1-centres-in-system"
CORRECTION = "NONE"
SECTION = f"state_{grid.CORRECTION_SLUGS[CORRECTION]}"
PROBED_ON = "2026-12-06"

Refusal = grid.Refusal
grid_instants = body_centres.grid_instants

#: The pairs asked, as sent: each body centre from its own system barycentre, and ⛔ the one solution every answer
#: must name for both. ⭐ Pinned from the probe's answers (:data:`PROBED_ON`), whose payload digests are kept here.
TARGETS: tuple[dict[str, str], ...] = (
    {"command": "599", "label": "Jupiter", "point": "body_centre", "center": "500@5",
     "center_label": "the Jupiter system barycentre", "solution": "jup365_merged",
     "probe_payload_sha256": "c7eb7444a150626f1c3357aa460823ec09a85830c2c159482ed543d3e81a1625"},
    {"command": "799", "label": "Uranus", "point": "body_centre", "center": "500@7",
     "center_label": "the Uranus system barycentre", "solution": "ura184_merged",
     "probe_payload_sha256": "d19d480a0411f2070be034dcba49b7f62791f88762488ff2ddefe9c9924c8cc2"},
    {"command": "899", "label": "Neptune", "point": "body_centre", "center": "500@8",
     "center_label": "the Neptune system barycentre", "solution": "nep098_merged",
     "probe_payload_sha256": "d0d62c1fff47efa8c598ce21c370c80d73a1a59c149d90749d58919c9a17f2d8"},
    {"command": "999", "label": "Pluto", "point": "body_centre", "center": "500@9",
     "center_label": "the Pluto system barycentre", "solution": "plu060_merged",
     "probe_payload_sha256": "d206cf9a5f493e8742db27e8ad53aa15c864620c7b45afb4a3cd24148b1340b8"},
)

#: ⛔ The pairs not asked, and why: on the same probe each was answered from two solutions.
ABSENT: tuple[dict, ...] = (
    {"command": "499", "label": "Mars", "center": "500@4", "solutions_named": ["mar099", "DE441"],
     "probe_payload_sha256": "04d0cfdc0ab7cf55968a935cd3d242e27fcba77b61859422f98f824fd6131e23",
     "why": "the probe's answer named one solution for the body and another for the barycentre; not asked"},
    {"command": "699", "label": "Saturn", "center": "500@6", "solutions_named": ["sat441l", "DE441"],
     "probe_payload_sha256": "e44f854584cc4506e054ede21a8018e02b7a5592132d3d4931b0b338520a152c",
     "why": "the probe's answer named one solution for the body and another for the barycentre; not asked"},
)

#: The centres an answer is held to: what it must echo, and the one solution it must name for the centre.
CENTERS: dict[str, dict[str, str]] = {
    t["center"]: {"body": t["center"].split("@")[1], "site": "BODY CENTER", "label": t["center_label"],
                  "solution": t["solution"]}
    for t in TARGETS
}


# ======================================================================================
# The plan, and reading it
# ======================================================================================


def plan(instants: list[grid.Epoch]) -> list[dict]:
    pieces = grid.chunks(instants)
    requests = []
    for target in TARGETS:
        for index, piece in enumerate(pieces):
            requests.append({
                "request_id": f"{grid.CORRECTION_SLUGS[CORRECTION]}-{target['command']}-c{index:02d}",
                "correction": CORRECTION,
                "target": target,
                "chunk": index,
                "instants": piece,
                "query": grid.query_for(command=target["command"], center=target["center"], correction=CORRECTION,
                                        instants=piece, centers=CENTERS),
            })
    return requests


def cache_stem(cache: Path, *, center: str, digest: str, command: str, index: int) -> Path:
    """⭐ A subdirectory of its own, keyed on centre, target and instant set, so no geocentric response kept by an
    earlier generator can stand in for one of these."""
    safe = re.sub(r"[^A-Za-z0-9]+", "_", center)
    return (cache / CACHE_SUBDIRECTORY / f"center_{safe}" / f"corr_{grid.CORRECTION_SLUGS[CORRECTION]}"
            / f"epochs_{digest[:16]}_by_{grid.CHUNK_SIZE}" / f"{command}-c{index:02d}")


def read(requests: list[dict], *, cache: Path, digest: str, from_cache: bool,
         sleep: Callable[[float], None] | None = None, fetch: Callable[..., object] | None = None):
    """Every request, in order, one at a time, each held — to its pair's one solution, for both points — before the
    next is sent."""
    sleep, fetch = sleep or time.sleep, fetch or retrieve
    out, version = [], None
    for index, request in enumerate(requests):
        target = request["target"]
        stem = cache_stem(cache, center=target["center"], digest=digest, command=target["command"],
                          index=request["chunk"])
        if from_cache:
            got = grid.read_cached(request, stem)
        else:
            if index:
                sleep(grid.REQUEST_INTERVAL_SECONDS)
            stem.parent.mkdir(parents=True, exist_ok=True)
            got = grid.read_live(request, stem, sleep=sleep, fetch=fetch)
        response = grid.split(got.payload, query=request["query"])
        version = grid.hold(response, request, center=target["center"], version=version,
                            solutions=(target["solution"], target["solution"]), centers=CENTERS)
        out.append((request, got, response))
        print(f"  {request['request_id']}: {len(response.data_rows)} instants, "
              f"{response.service_state['target_solution']}/{response.service_state['center_solution']}, "
              f"interface {version}, resource {got.resource_sha256[:12]}... ({got.kind})", flush=True)
    return out, version


# ======================================================================================
# The records
# ======================================================================================


def rows_for(answered) -> list[dict]:
    """The grid's rows, each with the centre its own pair was asked from."""
    return [row for item in answered for row in grid.rows_for([item], center=item[0]["target"]["center"])]


def solutions_named_per_pair(answered) -> list[dict]:
    named = []
    for target in TARGETS:
        pairs = {(s.service_state["target_solution"], s.service_state["center_solution"])
                 for r, _g, s in answered if r["target"]["command"] == target["command"]}
        if len(pairs) != 1:
            raise Refusal(f"⛔ STOP: {target['command']} @ {target['center']}: the answers name {sorted(pairs)}")
        (target_solution, center_solution), = pairs
        named.append({"target_command": target["command"], "center_command": target["center"],
                      "target_solution": target_solution, "center_solution": center_solution})
    return named


def build_values_header(answered, *, version: str, instants: list[grid.Epoch], source: dict, generator) -> Header:
    first = answered[0][2]
    return Header(
        fixture_kind="numeric_pin",
        reference="R1",
        generator=generator,
        generated=today(),
        title="Four planets' body centres relative to each one's own system barycentre, in the ICRF, geometric, "
              "at the instants of an earlier grid",
        oracle={
            "publisher": "JPL Solar System Dynamics",
            "service": "Horizons",
            "endpoint": service.ENDPOINT,
            "user_agent": USER_AGENT,
            "interface": {"source": grid.EXPECTED_INTERFACE_SOURCE, "version": version,
                          "accepted": [{"version": v, "why": w} for v, w in grid.ACCEPTED_INTERFACE_VERSIONS.items()]},
            "acquired_on": sorted({got.acquired_on for _r, got, _s in answered}),
            "solutions_named_per_pair": solutions_named_per_pair(answered),
            "earth_orientation_named": [json.loads(text) for text in sorted({json.dumps(
                {k: s.service_state.get(k) for k in ("earth_orientation_file", "earth_orientation_coverage")},
                sort_keys=True) for _r, _g, s in answered})],
            "stated_by_the_service": {
                **{k: v for k, v in first.stated.items() if k != "output_type"},
                "role": "what the service stated about its own output, held equal on every response",
            },
            "the_service_on_each_correction": [
                {"vec_corr": CORRECTION, "documented_as": grid.CORRECTIONS[CORRECTION],
                 "output_type": first.stated["output_type"],
                 "aberrations_and_corrections": first.correction_paragraph}
            ],
            "time_scale_statement": first.time_statement,
        },
        request={
            "endpoint": service.ENDPOINT,
            "user_agent": USER_AGENT,
            "common_query": [{"parameter": k, "value": v} for k, v in sorted(grid.COMMON_QUERY.items())],
            "centers": [{"command": k, **v} for k, v in CENTERS.items()],
            "corrections": [{"vec_corr": CORRECTION, "documented_as": grid.CORRECTIONS[CORRECTION]}],
            "targets": [dict(t) for t in TARGETS],
            "probed_on": PROBED_ON,
            "absent": [dict(a) for a in ABSENT],
            "instants": {
                "taken_from": source,
                "count": len(instants),
                "set_sha256": grid.epoch_set_digest(instants),
                "chunk_size": grid.CHUNK_SIZE,
                "values": [e.as_json() for e in instants],
            },
            "queries": [{"request_id": r["request_id"], "vec_corr": r["correction"],
                         "target_command": r["target"]["command"], "center_command": r["target"]["center"],
                         "chunk": r["chunk"],
                         "query": [{"parameter": k, "value": v} for k, v in sorted(r["query"].items())],
                         "resource_sha256": got.resource_sha256}
                        for r, got, _s in answered],
            "one_at_a_time": True,
            "request_interval_seconds": grid.REQUEST_INTERVAL_SECONDS,
            "backoff_seconds": list(grid.BACKOFF_SECONDS),
            "regenerate": f"{SCRIPT} --grid-values <values file> --grid-values-sha256 <its digest> --out <dir> "
                          "-- needs the network, or --from-cache to read the copies a live run kept; a cache read "
                          "is not an acquisition",
        },
        classification={SECTION: {"class": "reference_only"}},
        section_units={SECTION: {"value": list(grid.SECTION_UNITS)}},
        budget_row=None,
        row_schema={
            "section": "state_none: the correction the row was answered under",
            "request_id": "the request that answered it, as listed in `request.queries`",
            "target": "the body, as the integer the identifier sent spells",
            "target_command": "the body identifier sent, verbatim",
            "target_point": "body_centre: the point of the body the state names",
            "vec_corr": "the correction sent, verbatim",
            "center_command": "⭐ the centre sent, verbatim: the body's own system barycentre",
            "target_solution": "⭐ the solution the service named for this body, on this row",
            "center_solution": "⭐ the solution the service named for the centre, on this row — the same one",
            "interface_version": "the interface version the response named",
            "earth_orientation_file": "the Earth-orientation file the response named, or null where it named none",
            "jd_tdb": "the instant asked, Julian day, TDB — held to the service's echo, bit for bit",
            "calendar_date": "the service's own rendering of the same instant. ⚠ A label; `jd_tdb` is the authority",
            "value": "THE PIN — the nine printed values, in `component_order`, each in its `component_units` entry",
            "value_bits": "the same nine values as IEEE-754 bit patterns",
            "value_printed": "the same nine values as the service printed them",
            "component_order": list(grid.COMPONENTS),
            "component_units": list(grid.COMPONENT_UNITS),
        },
        summary={
            "rows": sum(len(s.data_rows) for _r, _g, s in answered),
            "rows_by_section": {SECTION: sum(len(s.data_rows) for _r, _g, s in answered)},
            "requests": len(answered),
            "pairs": len(TARGETS),
            "instants": len(instants),
            "documents": [dict(d) for d in grid.DOCUMENTS],
            "stated_terms": [dict(t) for t in grid.STATED_TERMS],
            "host": host_record(),
        },
        notes=[
            "⛔ Recorder, never explainer. No row is related to another; ⛔ nothing is differenced against any other "
            "row, centre or file, and nothing here says how the service computes these states or why it names the "
            "solutions it names.",
            "⛔ reference_only, with no band and no budget row: the band a consumer applies to these rows, and the "
            "row it compares them against, are that consumer's own, set in its own tree as a reviewed change.",
            "⭐ Every answer named one solution for the body and for the barycentre it was asked from — the one the "
            "probe read for that pair (`request.targets`); any other pair of names would have stopped the run.",
            "⛔ Mars from its system barycentre and Saturn from its own are not here: the probe's answer for each "
            "named one solution for the body and another for the barycentre (`request.absent`).",
            "⭐ The instants are the earlier geocentric file's, by its digest (`request.instants.taken_from`), with "
            "the reasons that file gives each; the two files are row-for-row at the same instants.",
            "⚠ Geometric (NONE): no light-time and no aberration. The instants are in TDB and were asked in TDB, "
            "explicitly. Nothing here is in a frame of date.",
            service.REPRODUCIBILITY_CONDITION,
            service.ACQUISITION_LIMIT,
        ],
    )


def build_acquisition_header(*, kind: str, values_sha256: str, generator, version: str) -> Header:
    """The earlier generator's acquisition record, naming this generator's values file and title."""
    header = grid.build_acquisition_header(kind=kind, values_sha256=values_sha256, generator=generator,
                                           version=version)
    return dataclasses.replace(
        header,
        title="How the body-centre states from each system's own barycentre were obtained from the publisher's "
              "ephemeris service",
        oracle={**header.oracle, "values_file": {"path": VALUES_PATH, "sha256": values_sha256}},
    )


# ======================================================================================
# The run
# ======================================================================================


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--grid-values", required=True, type=Path,
                        help="the geocentric values file whose instants are asked")
    parser.add_argument("--grid-values-sha256", required=True, help="that file's sha256; any other is refused")
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--cache", default=HERE.parent / "cache", type=Path)
    parser.add_argument("--from-cache", action="store_true", help="read the copies a live run kept; send nothing")
    parser.add_argument("--plan-only", action="store_true", help="print the request count and estimate; send nothing")
    args = parser.parse_args(argv)

    generator = None if args.plan_only else generator_for(HERE / Path(SCRIPT).name)
    print(describe_reserved_names())
    if CORRECTION not in grid.EXPECTED_CORRECTION_STATEMENTS:
        raise Refusal(f"correction {CORRECTION!r}: no statement is pinned for it")
    instants, source = grid_instants(args.grid_values, args.grid_values_sha256)
    digest = grid.epoch_set_digest(instants)
    requests = plan(instants)
    sizing = grid.estimate(requests)
    print(f"{len(instants)} instants (set {digest[:16]}), {len(requests)} requests in {len(grid.chunks(instants))} "
          f"chunk(s) per pair; estimate {sizing['estimated_wall_seconds'] / 60:.1f} min live; "
          f"longest address {sizing['longest_address_characters']} characters; as {USER_AGENT}", flush=True)
    if args.plan_only:
        return 0
    values_path, record_path = args.out / VALUES_PATH, args.out / ACQUISITION_PATH
    for path in (values_path, record_path):
        if path.exists():
            raise Refusal(f"{path} exists; a record is never overwritten")

    answered, version = read(requests, cache=args.cache, digest=digest, from_cache=args.from_cache)
    kind = "cache_read" if args.from_cache else "live_request"
    header = build_values_header(answered, version=version, instants=instants, source=source, generator=generator)
    written = write_jsonl(values_path, header, rows_for(answered))
    values_sha256 = hashlib.sha256(values_path.read_bytes()).hexdigest()
    write_jsonl(record_path, build_acquisition_header(kind=kind, values_sha256=values_sha256, generator=generator,
                                                      version=version), grid.acquisition_rows(answered, kind=kind))
    print(f"wrote {written} rows -> {values_path} (sha256 {values_sha256[:16]}...); record ({kind}) -> {record_path}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (Refusal, ServiceFormatError, AcquisitionError) as exc:
        print(f"REFUSED: {exc}", file=sys.stderr)
        raise SystemExit(2)
