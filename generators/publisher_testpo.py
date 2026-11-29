"""The ephemeris publisher's own test-value set.

JPL ships a `testpo.<denum>` file beside each development ephemeris: several thousand
values taken from the **original integration**, against which a reader of the *exported*
data can check itself. This generator records that file as a fixture.

⭐ **The values are emitted verbatim, in the units the publisher printed** — AU and AU/day
— and are never converted. A recorder that rescales the numbers it records has already
made a judgement about which constant to rescale by, and has moved the error into a place
the consumer cannot see. The constant needed for the conversion (`AU` in km, taken from the
publisher's own header file) is recorded *beside* the rows as a stated input, so the
consumer converts and can be judged on it.

⚠ **This is a self-consistency measurement, not a comparison against an outside
reference.** The publisher's integration is being checked against the publisher's own
exported data. It is strong evidence that a reader reads correctly and it is **no evidence
at all** about how well the ephemeris models the solar system.

⭐ **The fixture is filed under `publisher_self_consistency`, and that value obliges it to
name BOTH artifacts.** A self-consistency claim is irreducibly about a pair — the published
*test values* and the published *data* they are reproduced from — so naming one of them and
leaving the other implicit does not weaken the claim, it states a different one. The
emitted `oracle` carries a `test_artifact` and a `subject_artifact`, and the contract
refuses the file if either is incomplete.

⚠ **An earlier version of this file emitted `reference = "none"` with a
`contract_deviation` block**, because no registry value fitted. That block did its job: the
consumer refused the file, a human decided, and the value now exists. ⛔ It is gone from
here, and the contract now refuses a conforming fixture that still carries one — a
deviation that has been closed still reads as an open question.

⛔ **Recorder, never explainer.** The reproduction check below calls the SPICE Toolkit and
records residuals. It contains no account of how the Toolkit, or the publisher's own
Fortran, evaluates anything.

⭐ **Two ways to read the published file, and the fixture says which.** By default the file is
requested again and an acquisition record of that request is written beside the fixture.
`--from-cache` sends nothing: it reads the copy a live run kept, refuses it unless it is the
exact bytes an earlier acquisition record names, and cites THAT record — unchanged, with its
own date — instead of writing one, placing the record's own bytes at the path the fixture cites.
⛔ A cache read is not an acquisition, so it never produces an acquisition record and never
stamps today's date on the bytes.
"""

from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import statistics
import sys
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from saakshi.acquisition import USER_AGENT, Retrieval, retrieve  # noqa: E402
from saakshi.fixture import (  # noqa: E402
    PUBLISHER_SELF_CONSISTENCY,
    Header,
    bits,
    describe_reserved_names,
    write_jsonl,
)
from saakshi.kernels import verify  # noqa: E402
from saakshi.provenance import generator_for, host_record, today  # noqa: E402

TESTPO_URL = "https://ssd.jpl.nasa.gov/ftp/eph/planets/ascii/de440/testpo.440"
HEADER_URL = "https://ssd.jpl.nasa.gov/ftp/eph/planets/ascii/de440/header.440"

#: Where the acquisition record lands, **relative to the fixture root**. ⭐ Relative on
#: purpose: these files are generated in one tree and read in another, and an absolute path
#: — or one anchored at this repository — would resolve on exactly one machine.
ACQUISITION_RECORD_PATH = "kernel/publisher-test-file-acquisition.jsonl"

#: The publisher's own tolerance, as its distributed test program applies it. Quoted for
#: what it is: a number the publisher chose, recorded so the consumer need not invent one.
#: ⛔ Recording it is not adopting it — that is the consumer's decision to take and record.
PUBLISHER_TOLERANCE = {
    "value": 1e-13,
    "applies_to": "absolute difference in the printed unit (AU, AU/day, or radians)",
    "as_applied_by": "the publisher's distributed test program, testeph.f",
    "verbatim": "IF (DEL .GE. 1.D-13) WRITE(*,201)",
    "publisher_note": (
        "the program's own comment: 'The agreement is considered okay if DEL is less "
        "that 1e-13. This corresponds to a few cm for body positions, and very small "
        "values for velocities, and angles and their rates. (A fractional test isn't "
        "suitable since sometimes the values will be near zero for particular "
        "components.)'"
    ),
    "source": "https://ssd.jpl.nasa.gov/ftp/eph/planets/fortran/testeph.f",
}

#: AU in km, from the publisher's own header file for this ephemeris. ⚠ Recorded as a
#: stated input, never applied to the emitted values.
AU_KM = 149597870.7
AU_KM_VERBATIM = "0.149597870699999988D+09"

#: The publisher's test-file body numbering, mapped to the numbering its binary kernels
#: use. ⚠ The two numbering schemes are different and neither is derivable from the other;
#: this table is the whole reason a consumer can use the file at all, and it is verified
#: below rather than asserted — a wrong row produces a residual of millions of km.
BODY_NUMBERING: dict[int, int] = {
    1: 199,  # Mercury
    2: 299,  # Venus
    3: 399,  # Earth
    4: 4,  # Mars system barycentre
    5: 5,  # Jupiter system barycentre
    6: 6,  # Saturn system barycentre
    7: 7,  # Uranus system barycentre
    8: 8,  # Neptune system barycentre
    9: 9,  # Pluto system barycentre
    10: 301,  # Moon
    11: 10,  # Sun
    12: 0,  # solar-system barycentre
    13: 3,  # Earth-Moon barycentre
}

#: Names, for a reader of the fixture. ⛔ Never used to resolve anything — the numbers do
#: that, and a name in a lookup path is how a numbering drifts.
BODY_NAMES: dict[int, str] = {
    1: "Mercury",
    2: "Venus",
    3: "Earth",
    4: "Mars system barycentre",
    5: "Jupiter system barycentre",
    6: "Saturn system barycentre",
    7: "Uranus system barycentre",
    8: "Neptune system barycentre",
    9: "Pluto system barycentre",
    10: "Moon",
    11: "Sun",
    12: "solar-system barycentre",
    13: "Earth-Moon barycentre",
}

#: What the printed coordinate index means.
COORDINATE = {
    1: ("position_au", "x", "au"),
    2: ("position_au", "y", "au"),
    3: ("position_au", "z", "au"),
    4: ("velocity_au_per_day", "x", "au/day"),
    5: ("velocity_au_per_day", "y", "au/day"),
    6: ("velocity_au_per_day", "z", "au/day"),
}

#: The sections a row can belong to, and the unit each one carries — both **derived from
#: `COORDINATE`**, never restated. ⭐ A declared band's unit has to be the same string the
#: rows themselves carry, and the only way to guarantee that is for there to be one place
#: the string exists. A second copy is a second thing to keep in step.
SECTIONS: tuple[str, ...] = tuple(dict.fromkeys(s for s, _, _ in COORDINATE.values()))
SECTION_UNITS: dict[str, str] = {s: u for s, _, u in COORDINATE.values()}

J2000_JD = 2451545.0
SECONDS_PER_DAY = 86400.0

#: How this run read the published file, and what each answer means.
RETRIEVAL_KINDS: dict[str, str] = {
    "live_request": (
        "the file was requested from the publisher's address by this run, and the acquisition "
        "record cited beside it attests that request"
    ),
    "cache_read": (
        "⛔ NOT AN ACQUISITION. The file was read from the copy a live run kept, after its digest "
        "and size were checked against the acquisition record cited beside it, which attests "
        "that earlier request and carries its date; no request was sent"
    ),
}


@dataclass(frozen=True)
class KeptCopy:
    """The published file as a live run kept it, held to the record of that run."""

    payload: bytes
    sha256: str
    size_bytes: int
    acquired: str
    record_sha256: str
    identification: str


def read_kept_copy(cache: Path, record: Path) -> KeptCopy:
    """⭐ THE CACHE-READ PATH. The copy at `cache`, refused unless it is the exact bytes the
    acquisition record at `record` says were retrieved from this file's address.

    ⛔ A missing or disagreeing copy or record refuses; nothing is fetched in its place.
    """
    for what, path in (("kept copy", cache), ("acquisition record", record)):
        if not path.is_file():
            raise SystemExit(f"{path}: no {what} to read. ⛔ A cache read never falls back to a request")
    record_bytes = record.read_bytes()
    try:
        lines = [json.loads(line) for line in record_bytes.decode("utf-8").splitlines() if line.strip()]
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise SystemExit(f"{record}: not a JSON-lines record ({exc})") from exc
    if not lines or not all(isinstance(line, dict) for line in lines):
        raise SystemExit(f"{record}: not a JSON-lines record of objects")
    head, rows = lines[0], lines[1:]
    oracle = head.get("oracle")
    if (
        head.get("record") != "header"
        or head.get("fixture_kind") != "provenance_record"
        or head.get("reference") != "instrument"
        or not isinstance(oracle, dict)
        or oracle.get("artifact_acquired") != "testpo.440"
    ):
        raise SystemExit(f"{record}: not an instrument's acquisition record of testpo.440")

    def only(finding: str) -> dict:
        found = [row for row in rows if row.get("record") == "row" and row.get("finding") == finding]
        if len(found) != 1:
            raise SystemExit(f"{record}: {len(found)} `{finding}` rows, where exactly one is required")
        return found[0]

    retrieval = only("retrieval")
    if (
        retrieval.get("url") != TESTPO_URL
        or retrieval.get("final_url", TESTPO_URL) != TESTPO_URL
        or retrieval.get("http_status") != 200
    ):
        raise SystemExit(f"{record}: the retrieval it attests is not a 200 answer from {TESTPO_URL}")
    payload = cache.read_bytes()
    digest = hashlib.sha256(payload).hexdigest()
    for key, expected in (("sha256", digest), ("size_bytes", len(payload))):
        if retrieval.get(key) != expected:
            raise SystemExit(
                f"{cache}: {key} {expected!r} is not the {retrieval.get(key)!r} the record attests. "
                "⛔ The kept copy is not the bytes that were retrieved"
            )
    for key in ("resource_sha256", "resource_bytes"):
        if key in retrieval and retrieval[key] != (digest if key == "resource_sha256" else len(payload)):
            raise SystemExit(f"{record}: `{key}` disagrees with the kept copy")
    acquired = retrieval.get("retrieved_on")
    if not isinstance(acquired, str) or not acquired.strip():
        raise SystemExit(f"{record}: the retrieval carries no date")
    # ⭐ A live run dates its retrieval and its record on the same day, so the two must agree, and the
    #   date must be one: the date written into the fixture is this one.
    try:
        valid = datetime.date.fromisoformat(acquired).isoformat() == acquired
    except ValueError:
        valid = False
    if not valid or acquired != head.get("record_date"):
        raise SystemExit(
            f"{record}: the retrieval's date {acquired!r} is not an ISO date equal to the record's own "
            f"{head.get('record_date')!r}"
        )
    identification = only("identification_line").get("value")
    try:
        text = payload.decode("ascii")
    except UnicodeDecodeError as exc:
        raise SystemExit(f"{cache}: not the ASCII file the record names ({exc})") from exc
    first = next((line.strip() for line in text.splitlines() if line.strip()), "")
    if identification != first:
        raise SystemExit(f"{cache}: its first line is not the identification line the record attests")
    return KeptCopy(
        payload=payload,
        sha256=digest,
        size_bytes=len(payload),
        acquired=acquired,
        record_sha256=hashlib.sha256(record_bytes).hexdigest(),
        identification=first,
    )


def place_cited_record(out: Path, record: Path, record_sha256: str) -> Path:
    """Put the cited record's OWN bytes at the path the fixture cites, relative to `out`.

    ⭐ A copy, not a new record: the fixture names the record by a path relative to its own root,
    and a tree in which that path holds nothing is a citation nobody can follow. ⛔ A different file
    already there is refused — the tree would cite one record and hold another — and so is a record
    whose bytes are not the ones this run checked.
    """
    payload = record.read_bytes()
    if hashlib.sha256(payload).hexdigest() != record_sha256:
        raise SystemExit(f"{record}: changed after it was checked")
    placed = out / ACQUISITION_RECORD_PATH
    if placed.exists():
        if not placed.is_file() or hashlib.sha256(placed.read_bytes()).hexdigest() != record_sha256:
            raise SystemExit(
                f"{placed}: already holds something other than the record this run cites; refusing to "
                "leave a tree that cites one record and holds another"
            )
        return placed
    placed.parent.mkdir(parents=True, exist_ok=True)
    placed.write_bytes(payload)
    return placed


def _write_acquisition_record(
    retrieval: Retrieval, *, identification: str, out: Path, script: Path
) -> tuple[Path, str]:
    """Attest how the published test file was obtained. Returns its path and its digest.

    ⭐ **A separate artifact, and a `provenance_record` rather than a `numeric_pin`**, because
    it compares nothing. The pin file records that the bytes it read hash to a value; this
    records where those bytes were fetched from, when, and by what. ⛔ Neither statement
    implies the other, and a consumer's loader checking that a digest matches has checked
    the first and not the second.

    ⚠ **Its limit is written into it.** It cannot establish that the publisher published
    anything. A server answering an address is a different claim from a party publishing a
    file, and nothing observable from outside closes that gap — so the gap is stated where
    a reader of the record will see it, rather than left to be assumed away.
    """
    rows: list[dict] = [
        {
            "finding": "retrieval",
            **retrieval.as_record(),
            "retrieved_on": today(),
            "acquiring_instrument": {
                "software": "python urllib.request",
                "python": host_record()["python"],
                "user_agent": USER_AGENT,
            },
            "evidence": (
                "the digest is over exactly the bytes this retrieval returned, taken before "
                "anything was parsed"
            ),
        },
        {
            "finding": "server_validators",
            **retrieval.validators,
            "evidence": (
                "what the server stated about the resource's own age and identity. ⚠ These "
                "are the server's assertions, restatable at will, and they corroborate "
                "rather than prove: a modification time years before this retrieval is "
                "consistent with a long-published file and does not establish one"
            ),
        },
        {
            "finding": "digest_reproduction",
            "prior_copy_present": retrieval.prior_copy_agreed is not None,
            "prior_copy_agreed": retrieval.prior_copy_agreed,
            "evidence": (
                "whether a copy retained from an earlier retrieval agreed with these bytes. "
                "⛔ A disagreement aborts the run: one address having served two artifacts "
                "is not something a recorder may resolve on its own. ⚠ `prior_copy_present` "
                "false means there was nothing to compare against, which is reported as its "
                "own state and never collapsed into agreement"
            ),
        },
        {
            "finding": "identification_line",
            "value": identification,
            "evidence": "the file's own first line, as the publisher wrote it",
        },
    ]

    header = Header(
        fixture_kind="provenance_record",
        # ⭐ `instrument`, and the contrast with the value fixture is the point. That file
        #    is `publisher_self_consistency` because the publisher is on both sides of what
        #    it claims. This one is `instrument` because the observation in it is ours: a
        #    harness watched a retrieval and wrote down what it saw. ⛔ Two files about the
        #    same artifact, filed under different references, because they attest different
        #    parties' claims — which is what the single-valued `reference` field is for.
        reference="instrument",
        generator=generator_for(script),
        generated=today(),
        title="How the publisher's test-value file was obtained",
        oracle={
            "implementation": "python urllib.request over HTTPS",
            "python": host_record()["python"],
            "user_agent": USER_AGENT,
            "artifact_acquired": "testpo.440",
            "publisher_named_by_the_address": "JPL Solar System Dynamics",
            "method": (
                "a single live GET, with the digest taken over the response body before "
                "anything was parsed"
            ),
        },
        attests=(
            "the address a published test-value file was requested from, the address that "
            "answered, the status and size of the response, the digest of exactly the bytes "
            "returned, the date of the retrieval, and the instrument that performed it"
        ),
        authority={
            "held_by": "this instrument, as the party that performed the retrieval",
            "kind": "direct observation of a network retrieval",
            "scope": (
                "⛔ THE LIMIT, STATED RATHER THAN IMPLIED: this record cannot establish that "
                "the publisher published this file. It establishes that an address under the "
                "publisher's domain returned these bytes to this instrument on this date. A "
                "server answering an address is not the same claim as a party publishing a "
                "file, and no observation available from outside closes the difference"
            ),
        },
        record_date=today(),
        row_schema={
            "finding": (
                "retrieval | server_validators | digest_reproduction | identification_line"
            ),
            "url": "the address requested",
            "final_url": (
                "the address that answered. ⚠ Recorded separately from the one requested, "
                "because a redirect means the bytes came from somewhere else"
            ),
            "http_status": "the response status",
            "sha256": "digest of exactly the bytes returned",
            "last_modified": "the server's statement of when the resource last changed",
            "etag": "the server's opaque identity for this version of the resource",
            "evidence": "what was observed, and what it does not show",
        },
        notes=[
            "⛔ A cache read is not an acquisition. This record is only written after a live "
            "retrieval; a cached copy is used as a second observation to check the first "
            "against, never as a substitute for it.",
            "⚠ The response's `Date` header is deliberately not recorded. It changes on "
            "every request, and a field that moves every run turns a byte-for-byte "
            "reproducibility check into noise. The recorded validators are properties of the "
            "resource, so they are stable.",
        ],
    )

    path = Path(out) / ACQUISITION_RECORD_PATH
    write_jsonl(path, header, rows)
    return path, hashlib.sha256(path.read_bytes()).hexdigest()


def _parse(text: str) -> tuple[str, list[dict]]:
    """Return the file's identification line and its parsed rows."""
    lines = text.splitlines()
    identification = next((line.strip() for line in lines if line.strip()), "")
    try:
        start = next(i for i, line in enumerate(lines) if line.strip() == "EOT") + 1
    except StopIteration as exc:  # pragma: no cover - a malformed file is not a fixture
        raise SystemExit("no 'EOT' marker: this is not the expected file") from exc

    rows: list[dict] = []
    for lineno, line in enumerate(lines[start:], start=start + 1):
        parts = line.split()
        if len(parts) != 7:
            if parts:
                raise SystemExit(f"line {lineno}: expected 7 fields, got {len(parts)}")
            continue
        denum, date, jed, target, centre, coordinate, value = parts
        rows.append(
            {
                "line": lineno,
                "denum": int(denum),
                "calendar_date": date,
                "jed_tdb": float(jed),
                "publisher_target": int(target),
                "publisher_centre": int(centre),
                "coordinate_index": int(coordinate),
                "value": float(value),
                "value_printed": value,
            }
        )
    return identification, rows


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--kernel", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--cache", default=Path("cache"), type=Path)
    parser.add_argument(
        "--from-cache",
        action="store_true",
        help="read the copy a live run kept, held to --acquisition-record; send nothing",
    )
    parser.add_argument(
        "--acquisition-record",
        type=Path,
        help="the acquisition record of the live run whose copy --from-cache reads; it is cited, unchanged",
    )
    args = parser.parse_args()
    # ⛔ Before anything is read: a record without the cache read would be ignored, and a cache
    #    read without a record would have nothing to hold its copy to.
    if args.from_cache != (args.acquisition_record is not None):
        parser.error("--from-cache and --acquisition-record are given together or not at all")

    # ⭐ Imported here, not at the top, so the cache-read path above is checkable where no
    #    ephemeris library is installed.
    import numpy as np
    import spiceypy as sp
    from jplephem.spk import SPK

    generator = generator_for(Path(__file__))
    print(describe_reserved_names())

    pin = verify(args.kernel)
    print(f"kernel verified: {pin.dataset} ({pin.profile}) sha256 ok")

    if args.from_cache:
        kept = read_kept_copy(args.cache / "testpo.440", args.acquisition_record)
        kind = "cache_read"
        payload, artifact_sha, artifact_size, acquired = (
            kept.payload, kept.sha256, kept.size_bytes, kept.acquired
        )
        record_sha = kept.record_sha256
        placed = place_cited_record(Path(args.out), args.acquisition_record, record_sha)
        identification, parsed = _parse(payload.decode("ascii"))
        print(
            f"parsed {len(parsed)} published values from the kept copy (sha256 {artifact_sha[:16]}..., "
            f"retrieved {acquired}); no request sent"
        )
        print(
            f"acquisition record cited, unchanged: {args.acquisition_record} (sha256 {record_sha[:16]}...), "
            f"its bytes at {placed}"
        )
    else:
        retrieval = retrieve(TESTPO_URL, cache=args.cache / "testpo.440")
        kind = "live_request"
        payload, artifact_sha, artifact_size, acquired = (
            retrieval.payload, retrieval.sha256, retrieval.size_bytes, today()
        )
        identification, parsed = _parse(payload.decode("ascii"))
        print(f"parsed {len(parsed)} published values; file sha256 {artifact_sha[:16]}...")

        # ⭐ Written BEFORE the value fixture, because the value fixture cites it by digest.
        #    A record produced after the file that points at it could only be pointed at by a
        #    digest taken of something else.
        record_path, record_sha = _write_acquisition_record(
            retrieval,
            identification=identification,
            out=args.out,
            script=Path(__file__),
        )
        print(f"acquisition record -> {record_path} (sha256 {record_sha[:16]}...)")

    sp.furnsh(str(args.kernel))
    # ⭐ The span is read off the supplied file, never hard-coded: a constant here would
    #    silently mis-filter the day a different kernel is passed.
    spk = SPK.open(str(args.kernel))
    span_start_jd = J2000_JD + min(s.start_second for s in spk.segments) / SECONDS_PER_DAY
    span_end_jd = J2000_JD + max(s.end_second for s in spk.segments) / SECONDS_PER_DAY
    print(f"kernel span: JD {span_start_jd} .. {span_end_jd}")

    rows: list[dict] = []
    excluded: dict[str, int] = {}
    # ⭐ Tracked PER SECTION, not once over everything. The band declared below is per
    #    section because the sections are in different units — position in au, velocity in
    #    au/day — so the larger of the two is not a wider band, it is a number with no unit.
    #    ⚠ This is the same objection that forces the companion R2 file's per-section band,
    #    arriving here through dimensions rather than through magnitude.
    residuals: dict[str, list[float]] = {section: [] for section in SECTIONS}
    worst: dict[str, dict | None] = {section: None for section in SECTIONS}
    over_tolerance: dict[str, int] = {section: 0 for section in SECTIONS}

    def exclude(reason: str) -> None:
        excluded[reason] = excluded.get(reason, 0) + 1

    for entry in parsed:
        target = BODY_NUMBERING.get(entry["publisher_target"])
        centre = BODY_NUMBERING.get(entry["publisher_centre"])
        if target is None or centre is None:
            # Nutations and librations. ⚠ Not a defect and not a gap in the evidence: a
            # planetary-position kernel does not carry them, so no reader of one can be
            # judged on them.
            exclude("quantity_not_carried_by_this_kernel")
            continue
        if entry["coordinate_index"] not in COORDINATE:
            exclude("coordinate_index_out_of_range")
            continue
        if not (span_start_jd <= entry["jed_tdb"] <= span_end_jd):
            # ⚠ The published set spans 1550–2650; a kernel of a shorter span is a time subset.
            exclude("epoch_outside_this_kernel_span")
            continue

        section, component, unit = COORDINATE[entry["coordinate_index"]]
        et = (entry["jed_tdb"] - J2000_JD) * SECONDS_PER_DAY

        # The reproduction check. ⚠ Its result is recorded; it never alters the published
        # value, and it is not emitted as a value of its own.
        state, _lt = sp.spkgeo(target, et, "J2000", centre)
        index = entry["coordinate_index"] - 1
        if index < 3:
            reproduced = float(state[index]) / AU_KM
        else:
            reproduced = float(state[index]) * SECONDS_PER_DAY / AU_KM
        residual = abs(reproduced - entry["value"])
        residuals[section].append(residual)
        if residual >= PUBLISHER_TOLERANCE["value"]:
            over_tolerance[section] += 1
        if worst[section] is None or residual > worst[section]["residual"]:
            worst[section] = {
                "residual": residual,
                "unit": unit,
                "calendar_date": entry["calendar_date"],
                "publisher_target": entry["publisher_target"],
                "publisher_centre": entry["publisher_centre"],
                "coordinate_index": entry["coordinate_index"],
            }

        rows.append(
            {
                "section": section,
                "source_line": entry["line"],
                "calendar_date": entry["calendar_date"],
                "jed_tdb": entry["jed_tdb"],
                "jed_tdb_bits": bits(entry["jed_tdb"]),
                "et_seconds": et,
                "et_seconds_bits": bits(et),
                "publisher_target": entry["publisher_target"],
                "publisher_centre": entry["publisher_centre"],
                "target": target,
                "centre": centre,
                "coordinate_index": entry["coordinate_index"],
                "component": component,
                "unit": unit,
                "value": entry["value"],
                "value_bits": bits(entry["value"]),
                "value_printed": entry["value_printed"],
                "reproduction_abs_delta": residual,
            }
        )

    # ⛔ The largest residual over an empty set is not a tight band, it is 0.0 — which the
    #    contract reads as a claim that every row in that section reproduces exactly. A
    #    section this run never observed cannot be given a band, so the run is refused
    #    rather than written with one nothing supports.
    unobserved = [section for section in SECTIONS if not residuals[section]]
    if unobserved:
        raise SystemExit(
            f"no rows checked for section(s) {unobserved}: refusing to declare a band "
            "over an empty set"
        )

    band = {section: max(residuals[section]) for section in SECTIONS}
    array = {section: np.array(residuals[section]) for section in SECTIONS}
    rows_checked = sum(len(values) for values in residuals.values())
    rows_over_tolerance = sum(over_tolerance.values())

    header = Header(
        fixture_kind="numeric_pin",
        reference=PUBLISHER_SELF_CONSISTENCY,
        generator=generator,
        generated=today(),
        title="The ephemeris publisher's own test values, as published",
        # ⭐ THE PAIR. `publisher_self_consistency` names a relationship, not a source, so
        #    the oracle has to name both of its terms or the claim is unstated. The contract
        #    refuses this file if either artifact is incomplete — see `fixture.py`'s
        #    `_SELF_CONSISTENCY_ARTIFACTS`.
        oracle={
            "publisher": "JPL Solar System Dynamics",
            "ephemeris": "DE440 / LE440",
            "claim": (
                "the values in `test_artifact` are reproduced from the data in "
                "`subject_artifact`. ⛔ Both artifacts are the publisher's own, so the "
                "publisher is on both sides and no outside reference judged anything here"
            ),
            "test_artifact": {
                "identity": "testpo.440",
                "sha256": artifact_sha,
                # ⛔ The date of the request that obtained these bytes — today only when this
                #    run sent it.
                "acquired": acquired,
                "retrieval": {"kind": kind, "meaning": RETRIEVAL_KINDS[kind]},
                # ⭐ The half a digest cannot cover. `sha256` says these bytes hash to this
                #    value; it says nothing about where they came from, and a local file
                #    with the right name hashes just as convincingly. The record names the
                #    address, the date and the instrument — and states, in its own words,
                #    that it still cannot prove the publisher published anything.
                "provenance_record": {
                    "path": ACQUISITION_RECORD_PATH,
                    "sha256": record_sha,
                    "reference": "instrument",
                    "role": (
                        "attests the acquisition of this artifact. ⚠ Filed under a different "
                        "reference than this file on purpose: the acquisition is this "
                        "instrument's observation, not the publisher's claim"
                    ),
                },
                "url": TESTPO_URL,
                "size_bytes": artifact_size,
                "identification_line": identification,
                "values_are": (
                    "taken from the original integration, for checking a reader of the "
                    "exported data against it"
                ),
                "units_as_published": {
                    "position": "au",
                    "velocity": "au/day",
                },
                "publisher_tolerance": PUBLISHER_TOLERANCE,
            },
            "subject_artifact": {
                "identity": pin.dataset,
                # ⚠ The profile is not decoration. "The same ephemeris" is distributed as
                #   several files of different spans, and a self-consistency claim about one
                #   of them is not a claim about another — the row set below is filtered to
                #   THIS file's span, and the exclusion counts are in `summary`.
                "data_profile": pin.profile,
                "sha256": pin.sha256,
                "size_bytes": pin.size_bytes,
                "sha256_verified_at_read": True,
                "publisher": pin.publisher,
                "pinned_on": pin.pinned_on,
                "span_jed_tdb": [span_start_jd, span_end_jd],
                "role": (
                    "the published data the test values are reproduced from, and the file "
                    "the reproduction check below actually read"
                ),
            },
            "au_in_km": {
                "value": AU_KM,
                "verbatim": AU_KM_VERBATIM,
                "source": HEADER_URL,
                "role": (
                    "a stated input for the consumer's own unit conversion. ⛔ It has NOT "
                    "been applied to any emitted value"
                ),
            },
            "reproduction_check": {
                "performed_with": "CSPICE",
                "toolkit_version": sp.tkvrsn("TOOLKIT"),
                "called_via": {"binding": "spiceypy", "version": sp.__version__},
                "role": (
                    "confirms that this kernel reproduces the published values, and that "
                    "the body-numbering table below is correct. ⛔ It does not judge, and "
                    "does not replace, the consumer's own reader being checked against "
                    "these rows"
                ),
            },
        },
        request={
            # ⭐ A list of records, not an object keyed by the number. An integer-keyed
            #    object forces every key to be a stringified int, which reads as data
            #    hiding in the schema and diffs badly. The contract's key rule refused it,
            #    which was the right call.
            "body_numbering": {
                "note": (
                    "maps the publisher's test-file body numbers to the numbering its "
                    "binary kernels use. The two schemes are different and neither is "
                    "derivable from the other"
                ),
                "entries": [
                    {"published": published, "kernel": kernel, "body": name}
                    for (published, kernel), name in zip(
                        BODY_NUMBERING.items(), BODY_NAMES.values()
                    )
                ],
            },
            "coordinate_index": [
                {"index": index, "section": section, "component": component, "unit": unit}
                for index, (section, component, unit) in COORDINATE.items()
            ],
            "filters_applied": (
                "rows are included only where both bodies appear in the numbering map, the "
                "coordinate index is a position or velocity component, and the epoch lies "
                "within the supplied kernel's span. Every exclusion is counted by reason "
                "in `summary`"
            ),
            "regenerate": (
                f"generators/publisher_testpo.py --kernel <{pin.dataset}> --out <dir>"
                + (
                    " --from-cache --acquisition-record <the record "
                    "`oracle.test_artifact.provenance_record` cites>"
                    if args.from_cache
                    else ""
                )
            ),
        },
        # ⛔ NOT `reference_only`. That value means "committed but not compared", and a file
        # carrying it cannot pass whatever band is set for it — the wrong value for a fixture
        # whose whole purpose is to be compared against. It used to rest on the argument that
        # recording the publisher's tolerance would amount to adopting it; a fixture's own
        # band is generation context the consumer judges past, so that objection is gone and
        # the argument that moved the companion R2 file applies here unchanged.
        #
        # ⛔ And not `exact`: a bit-identical claim is false for the rows that reproduce to a
        # ULP rather than to zero.
        #
        # ⭐ So `tolerance`, band MEASURED on this run, per section, with no headroom. ⚠ The
        # unit is the row's own unit — absolute, in what the publisher printed — on the
        # publisher's own stated reasoning that a fractional test is unsuitable where a
        # component passes near zero. ⚠ And it is a PROXY: see `summary.declared_band`.
        classification={
            section: {
                "class": "tolerance",
                "band": band[section],
                # ⭐ The row's own unit string, taken from the same table the rows are, so a
                #    band can never come to be declared in a unit no row carries.
                "unit": SECTION_UNITS[section],
            }
            for section in SECTIONS
        },
        budget_row="K-a",
        row_schema={
            "source_line": "1-based line number in the published file",
            "calendar_date": "as printed by the publisher",
            "jed_tdb": "Julian date, TDB, as printed",
            "et_seconds": "the same epoch as seconds past J2000.0 TDB — derived, for convenience",
            "publisher_target": "body number in the publisher's test-file numbering",
            "publisher_centre": "centre, in the same numbering",
            "target": "the same body in the numbering the binary kernels use",
            "centre": "the same centre, likewise",
            "coordinate_index": "1-3 position components, 4-6 velocity components",
            "value": "THE PIN — the publisher's printed value, in `unit`, unconverted",
            "value_printed": "the same value as the decimal string the publisher printed",
            "reproduction_abs_delta": (
                "|this kernel via CSPICE - value|, in `unit`. ⚠ A measurement recorded "
                "beside the pin, ⛔ never the pin itself. ⚠ The section's declared band is "
                "the largest of these over the section; a single row's delta is not a band "
                "and is not a tolerance the row must meet"
            ),
        },
        summary={
            "published_values_parsed": len(parsed),
            "rows_emitted": len(rows),
            "excluded_by_reason": excluded,
            "reproduction": {
                "rows_checked": rows_checked,
                # ⚠ KEPT, and kept across both sections: "0 of the rows checked reach the
                #   number the publisher itself warns at" is a reported observation about
                #   this run, and it is the observation the consumer's gate was owed. ⭐ A
                #   count is dimensionless, so summing it over two units is legitimate where
                #   summing a residual over them is not.
                "at_or_over_publisher_tolerance": rows_over_tolerance,
                "publisher_tolerance_applied": PUBLISHER_TOLERANCE["value"],
                "per_section": {
                    section: {
                        "rows_checked": len(residuals[section]),
                        "at_or_over_publisher_tolerance": over_tolerance[section],
                        "unit": SECTION_UNITS[section],
                        "max_abs_delta": float(array[section].max()),
                        "median_abs_delta": float(statistics.median(residuals[section])),
                        "mean_abs_delta": float(array[section].mean()),
                        "worst": worst[section],
                    }
                    for section in SECTIONS
                },
                "why_no_aggregate_magnitudes": (
                    "⛔ there is deliberately no max, median or mean across both sections. "
                    "Position is in au and velocity in au/day, so the larger of the two is "
                    "not a wider statistic — it is a number with no unit, and an earlier "
                    "version of this file reported exactly that"
                ),
                "meaning": (
                    "the supplied kernel, read by the SPICE Toolkit, against the "
                    "publisher's printed values. ⚠ It establishes that this repackaged "
                    "binary file carries the same ephemeris as the published test set, "
                    "and that the body-numbering map is right. ⛔ It says nothing about "
                    "any other reader"
                ),
            },
            "declared_band": {
                "per_section": {
                    section: {
                        "band": band[section],
                        "unit": SECTION_UNITS[section],
                        "worst_row": worst[section],
                        "rows_measured": len(residuals[section]),
                        # ⭐ Stated, not left to the reader to divide. The two numbers are
                        #    otherwise easy to read as rival thresholds.
                        "publisher_tolerance_over_band": (
                            PUBLISHER_TOLERANCE["value"] / band[section]
                            if band[section] > 0.0
                            else None
                        ),
                    }
                    for section in SECTIONS
                },
                "derivation": (
                    "the largest residual observed on this run, per section, with NO "
                    "headroom added — margin added to an observation is where a measurement "
                    "quietly becomes an opinion. The residual is |this kernel read by the "
                    "SPICE Toolkit - the publisher's printed value|, in the unit the "
                    "publisher printed"
                ),
                "why_per_section": (
                    "⚠ Forced, not chosen. Position is in au and velocity in au/day, so one "
                    "band across both is dimensionally incoherent: it would be set by "
                    "whichever section happened to be worse and would silently claim the "
                    "other is that loose, in a unit it does not have"
                ),
                "why_absolute_rather_than_relative": (
                    "⚠ The companion R2 file declares a RELATIVE band, and the difference is "
                    "not an inconsistency. There, every row carries the norm of its own three "
                    "components, so a denominator exists in the row. Here the pin is a single "
                    "printed component and the file carries no scale to divide it by. ⭐ The "
                    "publisher argues for the absolute form from the other side, in its test "
                    "program's own comment: a fractional test is unsuitable because the "
                    "values are sometimes near zero for particular components"
                ),
                "relation_to_publisher_tolerance": (
                    "⭐ The publisher's 1e-13 and this measured floor are not rivals and are "
                    "not the same kind of number. `publisher_tolerance_over_band` above is "
                    "the ratio between them; it is about one decade, so the publisher's "
                    "stated tolerance IS a floor of this order plus a chosen margin over it. "
                    "⛔ The publisher's number is unchanged by this band and is recorded "
                    "verbatim, with its source, in `oracle.test_artifact.publisher_tolerance`"
                ),
                "proxy_limit": (
                    "⚠ THE LIMIT ON THIS BAND, AND IT IS THE ONE THAT MATTERS. The floor was "
                    "measured between ONE toolkit and the publisher's printed values. The "
                    "reader that will be judged against these rows is a THIRD implementation, "
                    "which this run did not observe at all — so the band is a proxy for that "
                    "reader's floor, not a measurement of it. ⭐ Zero headroom is the right "
                    "choice for a band that REPORTS a floor and the wrong choice for one that "
                    "gates: a third implementation differing by two ULP where this one "
                    "differs by one has not malfunctioned, and a band with no headroom cannot "
                    "tell that apart from a defect"
                ),
                "status": (
                    "⚠ GENERATION CONTEXT, not a judgement. The band a consumer applies comes "
                    "from that consumer's own budget, measured against these rows in that "
                    "consumer's tree; a disagreement with the number here is a line to "
                    "report, ⛔ never a reason to refuse this file"
                ),
            },
            "host": host_record(),
        },
        notes=[
            # ⚠ Stated from the count, not assumed: a kernel of the publisher's whole span
            #   excludes no epoch, and the sentence that fits a shorter one would be false there.
            "The publisher's set has epochs outside the span of the kernel supplied here; "
            "excluded epochs are counted, never dropped silently."
            if any(not (span_start_jd <= entry["jed_tdb"] <= span_end_jd) for entry in parsed)
            else "The kernel supplied here spans every epoch in the publisher's set; no value "
            "was excluded for its epoch.",
            "Nutation and libration values are excluded because a planetary-position "
            "kernel does not carry them. That is a property of the kernel, not a gap in "
            "the evidence.",
            "⛔ This file is evidence that a reader reads correctly. It is NOT evidence "
            "about how accurately the ephemeris models the solar system: the publisher is "
            "on both sides of the comparison.",
            "⭐ THE BAND IS THE MEASURED FLOOR, PER SECTION, WITH NO HEADROOM. It is the "
            "largest residual this run observed between the supplied kernel read by the "
            "SPICE Toolkit and the publisher's printed values, in the unit the publisher "
            "printed — per section, because position is in au and velocity in au/day and "
            "one band across both would have no unit. `summary.declared_band` carries the "
            "derivation in full.",
            "⚠ THE BAND IS A PROXY, AND SAYS SO. It was measured between one toolkit and "
            "the publisher's values; the reader that will be judged against these rows is a "
            "third implementation this run never observed. ⭐ Zero headroom is right for a "
            "band that REPORTS a floor and wrong for one that GATES — a third reader "
            "differing by two ULP where this one differs by one has not malfunctioned, and a "
            "band with no headroom cannot tell that from a defect. ⛔ Read it as the floor "
            "this instrument found, not as a threshold to gate on unchanged.",
        ],
    )

    # ⭐ Derived from the file that was actually verified, never hard-coded.
    out_path = (
        Path(args.out)
        / "kernel"
        / pin.dataset.removesuffix(".bsp")
        / "publisher-test-values.jsonl"
    )
    written = write_jsonl(
        out_path,
        header,
        rows,
        declared_sections=["position_au", "velocity_au_per_day"],
    )

    print(f"wrote {written} rows -> {out_path}")
    print(f"excluded: {excluded}")
    for section in SECTIONS:
        ratio = PUBLISHER_TOLERANCE["value"] / band[section]
        print(
            f"band ({section}): {band[section]:.4e} {SECTION_UNITS[section]} "
            f"over {len(residuals[section])} rows, no headroom; "
            f"the publisher's {PUBLISHER_TOLERANCE['value']:.0e} is {ratio:.1f}x it"
        )
    print(
        f"reproduction: {rows_over_tolerance}/{rows_checked} rows at or over the "
        f"publisher's {PUBLISHER_TOLERANCE['value']:.0e}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
