"""R2 — the Moon's geometric geocentric position in one long-span solution minus the short-span kernel's, at the
instants of a geocentric values file.

The instants are the TDB Julian dates of the rows of a values file read by its digest, each one double. At each, each
file that covers it is read by two readers (CSPICE and jplephem), one file at a time; CSPICE's position is kept, and
one subtraction per component gives the difference, long-span part minus short-span kernel, in kilometres.

* ⭐ Everything that reads a kernel is ``inter_de_states.py``'s, by import: the pins, the readers, the agreement that is
  asked of the two, the exact conversion of the instant (⛔ refused unless exact both ways; the step here is 2^-24 s).
* ⭐ Both parts of the long-span solution are declared as sections, and both files are named; an instant has a row in
  the section of each part that covers it, ⛔ and nothing here chooses between them.
* ⭐ ``--by-body``: each row's own body at its own instant, in place of the Moon at every instant. ⚠ CSPICE takes one
  double of seconds past J2000, and an instant far from J2000 need not convert to one exactly: here the nearest double is
  handed to it, the same one for every file, and jplephem is held to it at that very time. How far the nearest double was,
  and what the difference would have been by jplephem at the instant itself, are in the header.
* ⛔ ``reference_only``, no budget row. ⛔ **Recorder, never explainer.**

Usage:
    python generators/inter_de_at_instants.py --long-span DIR --short-span FILE --instants FILE --instants-sha256 HEX
        --out FILE [--by-body]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
from fractions import Fraction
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


def elements_of(path: Path, instants: Sequence[float]) -> list[tuple[float, int]]:
    """The (instant, body) of every row, instants ascending and then bodies in the order of the first rows; ⛔ none twice."""
    found = [(row["jd_tdb"], row["target"]) for row in map(json.loads, path.read_text(encoding="utf-8").splitlines()[1:])]
    if any(type(target) is not int or target not in states.NAMES or target == CENTRE for _, target in found):
        raise Refusal("a row names a body that is not read here")
    if len(set(found)) != len(found) or {jd for jd, _ in found} != set(instants):
        raise Refusal("the rows are not one for each instant and body")
    order = list(dict.fromkeys(target for _, target in found))
    return sorted(found, key=lambda e: (e[0], order.index(e[1])))


def nearest_et(jd: float) -> float:
    """TDB seconds past J2000, the one double nearest to the Julian date's exact ones."""
    return float((Fraction(jd) - Fraction(states.J2000)) * 86400)


def split_et(et: float) -> tuple[float, float]:
    """A time in seconds as jplephem takes it: the whole Julian day, exact, and the fraction, rounded once."""
    exact = Fraction(states.J2000) + Fraction(et) / 86400
    return float(math.floor(exact)), float(exact - math.floor(exact))


def positions_by_body(path: Path, pairs, elements: Sequence[tuple[float, int]], *, where: str
                      ) -> dict[tuple[float, int], tuple[tuple[float, ...], tuple[float, ...]]]:
    """At each element that the file covers: CSPICE's position at the nearest double of seconds, held to jplephem's at
    that time, and jplephem's at the instant itself."""
    import numpy as np  # noqa: PLC0415
    import spiceypy as sp  # noqa: PLC0415
    from jplephem.spk import SPK  # noqa: PLC0415

    parent, out = states.parents(pairs), {}
    sp.kclear()
    sp.furnsh(str(path))
    spk = SPK.open(str(path))
    try:
        if sp.ktotal("ALL") != 1:
            raise Refusal(f"the CSPICE pool holds {sp.ktotal('ALL')} files, not one")
        for jd, target in elements:
            added, subtracted = states.legs(parent, target, CENTRE)
            if not states.covering(pairs, [*added, *subtracted], jd):
                continue

            def second(day: float, fraction: float) -> tuple[float, ...]:
                total = np.zeros(6)
                for sign, group in ((1.0, added), (-1.0, subtracted)):
                    for body, centre in group:
                        position, velocity = spk[centre, body].compute_and_differentiate(day, fraction)
                        total += sign * np.concatenate([position, velocity / states.SECONDS_PER_DAY])
                return tuple(float(v) for v in total)

            et = nearest_et(jd)
            state = tuple(float(v) for v in sp.spkgeo(target, et, "J2000", CENTRE)[0])
            states.reader_deltas(state, second(*split_et(et)), where=f"{where} {target} JD {jd!r}")
            out[jd, target] = state[:3], second(*states.split_jd(jd))[:3]
    finally:
        spk.close()
        sp.kclear()
    return out


def rows_by_body(elements: Sequence[tuple[float, int]], read) -> tuple[list[dict[str, Any]], float]:
    """The rows, and the largest component by which jplephem's difference at the instant itself is not the one written."""
    ids = {jd: f"e{k:03d}" for k, jd in enumerate(sorted({jd for jd, _ in elements}))}
    out, largest = [], 0.0
    for section, part in zip(SECTIONS, PARTS):
        for element in elements:
            if element in read[part]:
                jd, target = element
                value, other = ([a - b for a, b in zip(read[part][element][k], read[SUBTRAHEND][element][k], strict=True)]
                                for k in (0, 1))
                largest = max(largest, *(abs(a - b) for a, b in zip(value, other)))
                out.append({"section": section, "epoch_id": ids[jd], **patterned("jd_tdb", jd), "target": target,
                            "target_name": states.NAMES[target], "centre": CENTRE, "unit": UNIT,
                            **patterned("value", value)})
    absent = [e for e in elements if not any(e in read[part] for part in PARTS)]
    if absent:
        raise Refusal(f"no part of the long-span solution covers {absent}")
    return out, largest


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--long-span", required=True, type=Path, help="the directory of the long-span solution's parts")
    parser.add_argument("--short-span", required=True, type=Path)
    parser.add_argument("--instants", required=True, type=Path, help="the values file whose instants are taken")
    parser.add_argument("--instants-sha256", required=True)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--by-body", action="store_true", help="each row's own body at its own instant")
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
    elements = elements_of(args.instants, instants) if args.by_body else [(jd, TARGET) for jd in instants]
    if args.by_body:
        read = {key: positions_by_body(paths[key], indexed[key], elements, where=key) for key in KEYS}
    else:
        read = {key: positions(paths[key], indexed[key], instants, where=key) for key in KEYS}
    if len(read[SUBTRAHEND]) != len(elements):
        raise Refusal("the short-span kernel does not cover every instant")
    title, target, asked = "the Moon's geocentric position", {"target": TARGET}, {}
    if args.by_body:
        found, largest = rows_by_body(elements, read)
        targets = sorted({t for _, t in elements}, key=list(states.NAMES).index)
        title, target = "each body's geocentric position", {"targets": targets}
        off = [abs(Fraction(nearest_et(jd)) - (Fraction(jd) - Fraction(states.J2000)) * 86400) for jd, _ in elements]
        asked = {"by_body": [{"target": t, "count": sum(x == t for _, x in elements)} for t in targets],
                 "seconds_past_j2000": {
                     "rule": "the double nearest to the instant's exact seconds, the same one for every file",
                     "exact_at": sum(not x for x in off), **patterned("farthest_s", float(max(off))),
                     **patterned("jplephem_at_the_instant_differs_at_most_km", largest)}}
    else:
        found = rows(instants, read)
    import spiceypy  # noqa: PLC0415

    header = Header(
        fixture_kind="numeric_pin", reference="R2", generator=generator, generated=today(),
        title="One long-span solution's two parts minus the short-span kernel: " + title,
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
                              "file_sha256": args.instants_sha256, "produced_by": source, "count": len(instants), **asked},
                 **target, "centre": CENTRE,
                 "regenerate": f"{SCRIPT} --long-span <dir> --short-span <de440s.bsp> --instants <file> "
                               "--instants-sha256 <hex> --out <file>" + (" --by-body" if args.by_body else "")},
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
