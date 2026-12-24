"""R2 — one long-span solution minus the short-span kernel, at the geocentre, as flat rows of an earlier grid.

An earlier values file of this repository (``generators/inter_de_states.py``'s geocentric grid) carries, nested in
each of its rows, the position of a body read from each of several kernels and the differences between them. This
generator reads that file **by its digest** and writes the differences of one solution's two parts against the
short-span kernel as rows of their own: one row per (difference, instant, body), the difference's three components
as the row's ``value`` and ``value_bits``.

* ⛔ **Nothing is recomputed and nothing is read but the file named.** Every value written is a value of that file,
  relocated; its bit pattern is checked equal to the source's on every row, and its decimal to its pattern.
* ⭐ **Geocentric positions alone.** Only the rows the source names as position rows about the geocentre (centre
  399) at the bodies asked for are read; velocities, barycentric rows and every other difference stay where they
  are.
* ⭐ **Where both parts hold an instant, both rows are written.** Neither part is chosen here; a reader that needs
  one names its own rule.
* ⭐ **Which bodies at which instants** may be a file's to say (``--elements``, by its digest): a row is then written for
  each (instant, body) that file has a row of, and for no other. Without it, every body at every instant of the grid.
* ⭐ **The minuend and the subtrahend are the source's own kernels**, as its header names them: the minuend's fit is
  read from the two parts' entries (refused unless they name one fit), the subtrahend's dataset, digest and data
  profile from the short-span kernel's entry.
* ⛔ **No band and no budget row.** Every section is ``reference_only``.
* ⛔ **Recorder, never explainer.**

Usage:
    python generators/inter_de_differences.py --grid FILE --grid-sha256 HEX --targets 10,301,... --out DIR
        [--elements FILE --elements-sha256 HEX]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any, Iterator

HERE = Path(__file__).resolve().parent
sys.dont_write_bytecode = True
if str(HERE.parent / "src") not in sys.path:
    sys.path.insert(0, str(HERE.parent / "src"))

from saakshi.fixture import Header, bits, describe_reserved_names, write_jsonl  # noqa: E402
from saakshi.provenance import generator_for, host_record, today  # noqa: E402

SCRIPT = "generators/inter_de_differences.py"
SOURCE_SCRIPT = "generators/inter_de_states.py"
VALUES_PATH = "inter_de/inter-de-geocentric-differences.jsonl"

#: The geocentre, and the one row kind read from the source.
CENTRE = 399
STRATUM = "geocentric_grid"
SOURCE_SECTION = "position"
UNIT = "km"

#: The two parts of the long-span solution, each against the short-span kernel: the source's own keys. ⭐ The
#: section names are the source's difference names, unchanged.
MINUEND_PARTS: tuple[str, ...] = ("de441_part_1", "de441_part_2")
SUBTRAHEND = "de440s"
SECTIONS: tuple[str, ...] = tuple(f"{part}_minus_{SUBTRAHEND}" for part in MINUEND_PARTS)


class Refusal(Exception):
    """A condition under which nothing may be written."""


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read_source(path: Path, expected_sha256: str) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """The source's header and rows, ⛔ refused unless its digest is the one named and it is the grid it claims."""
    data = path.read_bytes()
    actual = hashlib.sha256(data).hexdigest()
    if actual != expected_sha256:
        raise Refusal(f"the grid's sha256 is {actual}, not {expected_sha256}")
    lines = data.decode("utf-8").splitlines()
    header = json.loads(lines[0])
    if header.get("record") != "header":
        raise Refusal("the grid's first line is not a header")
    if (header.get("fixture_kind"), header.get("reference")) != ("numeric_pin", "R2"):
        raise Refusal("the grid is not an R2 numeric pin")
    if header.get("generator", {}).get("script") != SOURCE_SCRIPT:
        raise Refusal(f"the grid was not written by {SOURCE_SCRIPT}")
    rows = [json.loads(line) for line in lines[1:]]
    return header, rows


def kernel_terms(header: dict[str, Any]) -> tuple[str, dict[str, str]]:
    """The minuend's fit and the subtrahend's identity, from the source's own kernel list."""
    kernels = {k["key"]: k for k in header.get("oracle", {}).get("kernels", [])}
    missing = [key for key in (*MINUEND_PARTS, SUBTRAHEND) if key not in kernels]
    if missing:
        raise Refusal(f"the grid's header names no kernel {missing}")
    fits = {kernels[part].get("fit") for part in MINUEND_PARTS}
    if len(fits) != 1 or not all(isinstance(f, str) and f for f in fits):
        raise Refusal(f"the two parts name {sorted(map(str, fits))}, not one fit")
    sub = kernels[SUBTRAHEND]
    for name in ("dataset", "sha256", "profile"):
        if not sub.get(name):
            raise Refusal(f"the short-span kernel's entry has no {name}")
    if not sub.get("sha256_verified_at_read"):
        raise Refusal("the grid does not say the short-span kernel's digest was verified when it was read")
    return fits.pop(), {"dataset": sub["dataset"], "sha256": sub["sha256"], "profile": sub["profile"]}


def check_pairs(values: Any, patterns: Any, *, where: str) -> None:
    if not (isinstance(values, list) and isinstance(patterns, list) and len(values) == len(patterns) == 3):
        raise Refusal(f"{where}: not three values with three patterns")
    for value, pattern in zip(values, patterns):
        if not isinstance(value, float) or bits(value) != pattern:
            raise Refusal(f"{where}: a value and its pattern are different numbers")


def read_elements(path: Path, expected_sha256: str, targets: tuple[int, ...]) -> set[tuple[str, int]]:
    """The (instant, body) pairs a values file has rows of, ⛔ refused unless its digest is the one named, no pair is
    there twice, and its bodies are the ones asked for."""
    data = path.read_bytes()
    actual = hashlib.sha256(data).hexdigest()
    if actual != expected_sha256:
        raise Refusal(f"the elements file's sha256 is {actual}, not {expected_sha256}")
    found: set[tuple[str, int]] = set()
    for number, line in enumerate(data.decode("utf-8").splitlines(), start=1):
        row = json.loads(line)
        if row.get("record") != "row":
            continue
        pair = (row.get("jd_tdb_bits"), row.get("target"))
        if not isinstance(pair[0], str) or type(pair[1]) is not int:
            raise Refusal(f"elements line {number}: no instant and body")
        if pair in found:
            raise Refusal(f"elements line {number}: a second row for one instant and body")
        found.add(pair)
    if {target for _, target in found} != set(targets):
        raise Refusal(f"the elements file's bodies are {sorted({t for _, t in found})}, not {sorted(targets)}")
    return found


def flat_rows(rows: list[dict[str, Any]], targets: tuple[int, ...], elements: set[tuple[str, int]] | None = None
              ) -> Iterator[dict[str, Any]]:
    """One row per (difference, instant, body), in the source's order; ⛔ every value its source's, bit for bit."""
    covered: dict[tuple[str, int], int] = {}
    instants: set[str] = set()
    for number, row in enumerate(rows, start=2):
        if row.get("record") != "row" or row.get("stratum") != STRATUM:
            continue
        instants.add(row["jd_tdb_bits"])
        if row.get("centre") != CENTRE or row.get("section") != SOURCE_SECTION or row.get("target") not in targets:
            continue
        if elements is not None and (row["jd_tdb_bits"], row["target"]) not in elements:
            continue
        where = f"grid line {number}"
        if row.get("unit") != UNIT:
            raise Refusal(f"{where}: the unit is {row.get('unit')!r}, not {UNIT!r}")
        if bits(float(row["jd_tdb"])) != row["jd_tdb_bits"]:
            raise Refusal(f"{where}: jd_tdb and its pattern are different numbers")
        key = (row["jd_tdb_bits"], row["target"])
        for section in SECTIONS:
            difference = row.get("differences", {}).get(section)
            if difference is None:
                continue
            check_pairs(difference.get("values"), difference.get("values_bits"), where=f"{where} {section}")
            covered[key] = covered.get(key, 0) + 1
            yield {"section": section, "epoch_id": row["epoch_id"], "jd_tdb": row["jd_tdb"],
                   "jd_tdb_bits": row["jd_tdb_bits"], "target": row["target"], "target_name": row["target_name"],
                   "centre": row["centre"], "unit": UNIT, "value": list(difference["values"]),
                   "value_bits": list(difference["values_bits"])}
    # ⛔ Every body asked for, at every instant of the grid, carries at least one of the two differences.
    # ⭐ With a file of elements: every one of its pairs, and no instant of the grid that none of them names.
    asked = [(jd, t) for jd in sorted(instants) for t in targets] if elements is None else sorted(elements)
    if elements is not None and instants != {jd for jd, _ in elements}:
        raise Refusal("the grid's instants are not the elements file's")
    absent = [pair for pair in asked if pair not in covered]
    if absent:
        raise Refusal(f"{len(absent)} (instant, body) pairs carry neither difference, first {absent[0]}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--grid", required=True, type=Path, help="the geocentric grid the differences are read from")
    parser.add_argument("--grid-sha256", required=True)
    parser.add_argument("--targets", required=True, help="the bodies, as NAIF integers separated by commas")
    parser.add_argument("--elements", type=Path, help="a values file whose rows name the (instant, body) pairs")
    parser.add_argument("--elements-sha256")
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args(argv)
    if (args.elements is None) != (args.elements_sha256 is None):
        raise Refusal("--elements and --elements-sha256 go together")

    try:
        targets = tuple(int(t) for t in args.targets.split(","))
    except ValueError:
        raise Refusal(f"--targets {args.targets!r} is not a list of integers") from None
    if not targets or len(set(targets)) != len(targets):
        raise Refusal("--targets is empty or repeats a body")
    generator = generator_for(HERE / Path(SCRIPT).name)
    print(describe_reserved_names())
    out = args.out / VALUES_PATH
    if out.exists():
        raise Refusal(f"{out} exists; a record is never overwritten")
    header_in, rows_in = read_source(args.grid, args.grid_sha256)
    minuend_fit, subtrahend = kernel_terms(header_in)
    elements = (None if args.elements is None else read_elements(args.elements, args.elements_sha256, targets))
    rows = list(flat_rows(rows_in, targets, elements))
    by_section = {s: sum(1 for r in rows if r["section"] == s) for s in SECTIONS}
    source_oracle = header_in["oracle"]
    header = Header(
        fixture_kind="numeric_pin",
        reference="R2",
        generator=generator,
        generated=today(),
        title="One long-span solution's two parts minus the short-span kernel: geocentric positions, flat rows",
        oracle={
            **source_oracle,
            "minuend_fit": minuend_fit,
            "subtrahend": subtrahend,
            "source": {"file": args.grid.name, "sha256": args.grid_sha256,
                       "generator": header_in["generator"], "generated": header_in["generated"]},
        },
        request={
            "what": f"the source's differences {list(SECTIONS)} for every geocentric position row at the bodies "
                    "listed" + ("" if elements is None else ", at the instants the elements file has for the body")
                    + ", one row each, every value relocated unchanged",
            **({} if elements is None else {"elements": {"sha256": args.elements_sha256, "count": len(elements)}}),
            "source": {"file": args.grid.name, "sha256": args.grid_sha256},
            "targets": list(targets),
            "centre": CENTRE,
            "regenerate": f"{SCRIPT} --grid <the geocentric grid> --grid-sha256 <hex> --targets <list> --out <dir>",
        },
        classification={s: {"class": "reference_only"} for s in SECTIONS},
        section_units={s: {"value": [UNIT, UNIT, UNIT]} for s in SECTIONS},
        row_schema={
            "section": " | ".join(SECTIONS) + ": the source's difference, by its own name",
            "epoch_id": "the source row's epoch id",
            "jd_tdb": "the instant, TDB Julian date — ⚠ display; `jd_tdb_bits` is the value",
            "target": "the body, NAIF integer, as the source row names it",
            "target_name": "the source row's label for the body",
            "centre": "the centre, NAIF integer: the geocentre on every row",
            "unit": "the unit of every component",
            "value": "the difference's three position components, in the source's frame (`oracle.entry_point`), "
                     "as the source row carries them",
            "value_bits": "the same three as IEEE-754 bit patterns, equal to the source row's",
        },
        summary={"rows": len(rows), "rows_by_section": by_section, "targets": len(targets),
                 "instants": len({r["jd_tdb_bits"] for r in rows}), "host": host_record()},
        notes=["⛔ Recorder, never explainer. Nothing here is recomputed: every value is the named file's, relocated, "
               "and checked equal to it bit for bit.",
               "⛔ reference_only, with no band and no budget row.",
               "⭐ Where both parts hold an instant both rows are written; nothing here chooses between them."],
    )
    written = write_jsonl(out, header, rows, declared_sections=list(SECTIONS))
    print(f"wrote {written} rows {by_section} -> {out} (sha256 {sha256_file(out)[:16]}...)")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Refusal as exc:
        print(f"REFUSED: {exc}", file=sys.stderr)
        raise SystemExit(2)
