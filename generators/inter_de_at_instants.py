"""R2 — the Moon's geometric geocentric position in one long-span solution minus the short-span kernel's, at the
instants of a geocentric values file.

The instants are the TDB Julian dates of the rows of a values file read by its digest, each one double. At each, each
file that covers it is read by two readers (CSPICE and jplephem), one file at a time; CSPICE's position is kept, and
one subtraction per component gives the difference, long-span part minus short-span kernel, in kilometres.

* ⭐ Everything that reads a kernel is ``inter_de_states.py``'s, by import: the pins, the readers, the agreement that is
  asked of the two, the exact conversion of the instant (⛔ refused unless exact both ways; the step here is 2^-24 s).
* ⭐ Both parts of the long-span solution are declared as sections, and both files are named; an instant has a row in
  the section of each part that covers it, ⛔ and nothing here chooses between them.
* ⛔ ``reference_only``, no budget row. ⛔ **Recorder, never explainer.**

Usage:
    python generators/inter_de_at_instants.py --long-span DIR --short-span FILE --instants FILE --instants-sha256 HEX
        --out FILE
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any, Mapping, Sequence

HERE = Path(__file__).resolve().parent
sys.dont_write_bytecode = True
for _path in (str(HERE.parent / "src"), str(HERE)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

import inter_de_states as states  # noqa: E402
from inter_de_states import Refusal  # noqa: E402

from saakshi.fixture import Header, bits, describe_reserved_names, patterned, write_jsonl  # noqa: E402
from saakshi.kernels import PINS, PUBLISHER_CHECKSUMS, KernelIdentityError, oracle_identity, verify  # noqa: E402
from saakshi.provenance import generator_for, host_record, today  # noqa: E402

SCRIPT = "generators/inter_de_at_instants.py"
TARGET, CENTRE = 301, states.GEOCENTRE
SUBTRAHEND, PARTS = "de440s", ("de441_part_1", "de441_part_2")
KEYS = (SUBTRAHEND, *PARTS)
FILES = {key: (name, fit) for key, name, fit in states.FILES if key in KEYS}
SECTIONS = tuple(f"{part}_minus_{SUBTRAHEND}" for part in PARTS)
UNIT = "km"
#: ⭐ One step of a day number (2^-31 day) is a whole number of these: 2^-31 * 86400 = 675 * 2^-24.
STEP_SECONDS = 2.0 ** -24


def positions(path: Path, pairs, instants: Sequence[float], *, where: str,
              open_readers=states.Readers) -> dict[float, tuple[float, float, float]]:
    """CSPICE's position at each instant that the file covers, held to jplephem's."""
    needed = [pair for group in states.legs(states.parents(pairs), TARGET, CENTRE) for pair in group]
    out = {}
    readers = open_readers(path, pairs, step=STEP_SECONDS)
    try:
        for jd in instants:
            if states.covering(pairs, needed, jd):
                state = readers.cspice(TARGET, CENTRE, jd)
                states.reader_deltas(state, readers.jplephem(TARGET, CENTRE, jd), where=f"{where} JD {jd!r}")
                out[jd] = state[:3]
    finally:
        readers.close()
    return out


def rows(instants: Sequence[float], read: Mapping[str, Mapping[float, Sequence[float]]]) -> list[dict[str, Any]]:
    out = []
    for section, part in zip(SECTIONS, PARTS):
        for k, jd in enumerate(instants):
            if jd in read[part]:
                value = [a - b for a, b in zip(read[part][jd], read[SUBTRAHEND][jd], strict=True)]
                out.append({"section": section, "epoch_id": f"e{k:03d}", **patterned("jd_tdb", jd), "target": TARGET,
                            "target_name": states.NAMES[TARGET], "centre": CENTRE, "unit": UNIT,
                            **patterned("value", value)})
    absent = [jd for jd in instants if not any(jd in read[part] for part in PARTS)]
    if absent:
        raise Refusal(f"no part of the long-span solution covers {absent}")
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--long-span", required=True, type=Path, help="the directory of the long-span solution's parts")
    parser.add_argument("--short-span", required=True, type=Path)
    parser.add_argument("--instants", required=True, type=Path, help="the values file whose instants are taken")
    parser.add_argument("--instants-sha256", required=True)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args(argv)
    generator = generator_for(HERE / Path(SCRIPT).name)
    print(describe_reserved_names())
    if args.out.exists():
        raise Refusal(f"{args.out} exists; a record is never overwritten")
    libraries = states.require_library_pins()
    instants = states.grid_instants(args.instants, args.instants_sha256)
    source = json.loads(args.instants.read_text(encoding="utf-8").splitlines()[0])["generator"]
    paths = {SUBTRAHEND: args.short_span, **{part: args.long_span / FILES[part][0] for part in PARTS}}
    pins = {key: verify(path, PINS[FILES[key][0]]) for key, path in paths.items()}
    indexed = states.check_structures({key: states.read_layouts(path) for key, path in paths.items()})
    read = {key: positions(paths[key], indexed[key], instants, where=key) for key in KEYS}
    if len(read[SUBTRAHEND]) != len(instants):
        raise Refusal("the short-span kernel does not cover every instant")
    found = rows(instants, read)
    import spiceypy  # noqa: PLC0415

    header = Header(
        fixture_kind="numeric_pin", reference="R2", generator=generator, generated=today(),
        title="One long-span solution's two parts minus the short-span kernel: the Moon's geocentric position",
        oracle={
            "implementation": "CSPICE", "toolkit_version": spiceypy.tkvrsn("TOOLKIT"),
            "called_via": {"binding": "spiceypy", "version": libraries["spiceypy"]},
            "entry_point": "spkgeo — the geometric state, no light-time or aberration correction, frame J2000",
            "pool": "cleared before each file; exactly one file furnished while it is read",
            "cross_check": {"implementation": "jplephem", "version": libraries["jplephem"], "licence": "MIT",
                            "role": "a second reader of the identical bytes; a state composed as the sum of the file's "
                                    "own segments at the nearest common ancestor", "numpy": libraries["numpy"]},
            "time_scale": "TDB", "units": {"position": "km"},
            "kernels": [{"key": key, "fit": FILES[key][1], **oracle_identity(paths[key], pins[key]),
                         "publisher_md5": pins[key].publisher_md5} for key in KEYS],
            "publisher_checksums": PUBLISHER_CHECKSUMS, "kernel_terms": dict(states.KERNEL_TERMS),
            "minuend_fit": FILES[PARTS[0]][1],
            "subtrahend": {"dataset": pins[SUBTRAHEND].dataset, "sha256": pins[SUBTRAHEND].sha256,
                           "profile": pins[SUBTRAHEND].profile},
        },
        request={"instants": {"rule": "the distinct TDB instants of the values file named, by its digest",
                              "file_sha256": args.instants_sha256, "produced_by": source, "count": len(instants)},
                 "target": TARGET, "centre": CENTRE,
                 "regenerate": f"{SCRIPT} --long-span <dir> --short-span <de440s.bsp> --instants <file> "
                               "--instants-sha256 <hex> --out <file>"},
        classification={s: {"class": "reference_only"} for s in SECTIONS},
        section_units={s: {"value": [UNIT] * 3} for s in SECTIONS},
        row_schema={"section": " | ".join(SECTIONS) + ": which part, minus the short-span kernel",
                    "jd_tdb": "the instant, TDB Julian date — ⚠ display; `jd_tdb_bits` is the value",
                    "target": "the body, NAIF integer", "centre": "the centre, NAIF integer: the geocentre",
                    "value": "part minus short-span kernel, one IEEE-754 subtraction per position component",
                    "value_bits": "the same three as IEEE-754 bit patterns"},
        summary={"rows": len(found), "rows_by_section": {s: sum(r["section"] == s for r in found) for s in SECTIONS},
                 "instants": len(instants), "host": host_record()},
        notes=["⛔ Recorder, never explainer.", "⛔ reference_only, with no band and no budget row.",
               "⭐ A part that covers no instant asked has no row; both parts are named and were read."],
    )
    write_jsonl(args.out, header, found, declared_sections=list(SECTIONS))
    print(f"wrote {len(found)} rows -> {args.out} (sha256 {hashlib.sha256(args.out.read_bytes()).hexdigest()[:16]}...)")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (Refusal, KernelIdentityError) as exc:
        print(f"REFUSED: {exc}", file=sys.stderr)
        raise SystemExit(2)
