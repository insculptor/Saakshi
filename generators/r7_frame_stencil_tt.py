"""R7 frame at the rate stencil's points: each point's two-part TT, as the consumer's own time scales give it, by hand-off.

The rate stencil's values file (``r1_rate_stencil.py``) names 2 x N points, each a lattice instant tk plus or minus
2^-8 d, TDB. The frame of date at such a point takes the consumer's conversion of **that point itself**:
``tt = tdb_to_tt(TwoPartJdTdb::new(tk +- 2^-8, 0.0))``. This instrument cannot form that conversion. It reads it from a
hand-off file named by its digest and writes the time-argument file that ``r7_frame_of_date.py at-tt --instants`` reads.

* ``form``: refused unless
  * the values file and the hand-off are the ones named (sha256);
  * every point of the values file is its lattice instant plus or minus 2^-8 d, one exact addition, on the side named;
  * the hand-off has one row per point and no other, keyed by the point's bits, with the same lattice instant and side;
  * every decimal and its pattern are the same number;
  * each row's TT day part is the point's own pattern, and its TT parts are not the point with a zero fraction;
  * the round trip the hand-off states (``tdb_round_trip_one_double_bits``) is the point, bit for bit.
* ``hold``: refused unless every row of the frame file written at those points carries, at its point, the hand-off's
  two TT parts bit for bit, with one row per point in every section and no other row.
* ⭐ The step is an argument of ``form`` (``--step-exponent n``: 2^-n of a day, 8 unless named); 2^-8 above is then 2^-n.
* ⭐ Or each body's own (``--steps 10=13,301=8,...``): a row's point is then held to its lattice instant plus or minus the
  step of the row's ``target``, and every body named has a row. The hand-off may then lie in several files (each
  ``--tt-parts`` option repeated): together they are read as one.
* ⛔ Recorder, never explainer. The conversion is the hand-off producer's, recorded as named and not checked here: a
  change below the parts' own resolution is not visible to this instrument.
* ⛔ A record is never overwritten.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import struct
import sys
from fractions import Fraction
from pathlib import Path
from typing import Any, Mapping, Sequence

HERE = Path(__file__).resolve().parent
sys.dont_write_bytecode = True
if str(HERE.parent / "src") not in sys.path:
    sys.path.insert(0, str(HERE.parent / "src"))

from saakshi import steps  # noqa: E402
from saakshi.fixture import bits  # noqa: E402
from saakshi.provenance import generator_for  # noqa: E402

SCRIPT = "generators/r7_frame_stencil_tt.py"
STEP_EXPONENTS = (8, 13)
SIDES = {"minus": -1, "plus": 1}
TIME_ARGUMENT_PATH = Path("standards") / "r7-frame-stencil-time-argument.jsonl"
RULE = ("jd_tdb = lattice instant +- 2^-8 d (one exact addition, TDB); tt_parts = the hand-off's two TT parts at "
        "jd_tdb_bits, as given")


class Refusal(Exception):
    """A condition under which nothing may be written."""


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _of(pattern: str) -> float:
    return struct.unpack(">d", bytes.fromhex(pattern))[0]


def _rows(path: Path, expected_sha256: str, what: str) -> list[dict[str, Any]]:
    data = path.read_bytes()
    actual = hashlib.sha256(data).hexdigest()
    if actual != expected_sha256:
        raise Refusal(f"the {what}'s sha256 is {actual}, not {expected_sha256}")
    return [row for row in (json.loads(line) for line in data.decode("utf-8").splitlines()) if row.get("record") == "row"]


def stencil_points(values: Path, values_sha256: str, exponent: int | Mapping[int, int] = 8) -> dict[str, dict[str, Any]]:
    """The values file's distinct points, by bits: each one's lattice instant and side, the point held to them.
    ``exponent``: one step for every row, or each body's own by its code."""
    step_of = exponent if isinstance(exponent, Mapping) else None
    points: dict[str, dict[str, Any]] = {}
    bodies = set()
    for number, row in enumerate(_rows(values, values_sha256, "values file"), start=1):
        where = f"values row {number}"
        key, parent, side = row.get("jd_tdb_bits"), row.get("lattice_jd_tdb_bits"), row.get("stencil")
        if side not in SIDES or not isinstance(key, str) or not isinstance(parent, str):
            raise Refusal(f"{where}: no point, lattice instant and side")
        if step_of is not None:
            body = row.get("target")
            if body not in step_of:
                raise Refusal(f"{where}: no step is named for the body {body!r}")
            bodies.add(body)
            exponent = step_of[body]
        step = 2.0 ** -exponent
        total = _of(parent) + SIDES[side] * step
        if Fraction(total) != Fraction(_of(parent)) + SIDES[side] * Fraction(step) or bits(total) != key:
            raise Refusal(f"{where}: the point is not its lattice instant {side} 2^-{exponent} d, exactly")
        seen = points.setdefault(key, {"parent": parent, "side": side})
        if seen != {"parent": parent, "side": side}:
            raise Refusal(f"{where}: one point with two lattice instants or sides")
    if not points:
        raise Refusal("the values file names no point")
    if step_of is not None and bodies != set(step_of):
        raise Refusal(f"the values file has no row of the bodies {sorted(set(step_of) - bodies)}")
    return points


def _hand_off_rows(hand_off: Path, hand_off_sha256: str, more: Sequence[tuple[Path, str]]) -> list[dict[str, Any]]:
    return [row for path, digest in ((hand_off, hand_off_sha256), *more) for row in _rows(path, digest, "hand-off")]


def form_rows(values: Path, values_sha256: str, hand_off: Path, hand_off_sha256: str,
              exponent: int | Mapping[int, int] = 8, more: Sequence[tuple[Path, str]] = ()) -> list[dict[str, Any]]:
    """The time-argument rows, in the values file's point order sorted by bits' value: the hand-off's parts, held.
    ``more``: the hand-off's further files, each with its digest."""
    points = stencil_points(values, values_sha256, exponent)
    given: dict[str, dict[str, Any]] = {}
    for number, row in enumerate(_hand_off_rows(hand_off, hand_off_sha256, more), start=1):
        where = f"hand-off row {number}"
        key, parts, patterns = row.get("jd_tdb_bits"), row.get("tt_parts"), row.get("tt_parts_bits")
        if not isinstance(key, str) or not isinstance(row.get("jd_tdb"), float) or bits(row["jd_tdb"]) != key:
            raise Refusal(f"{where}: jd_tdb and its pattern are different numbers")
        if not (isinstance(parts, list) and isinstance(patterns, list) and len(parts) == len(patterns) == 2):
            raise Refusal(f"{where}: not two TT parts with two patterns")
        for value, pattern in zip(parts, patterns):
            if not isinstance(value, float) or not isinstance(pattern, str) or bits(value) != pattern:
                raise Refusal(f"{where}: a TT part and its pattern are different numbers")
        if key in given:
            raise Refusal(f"{where}: a second row for one point")
        if key not in points:
            raise Refusal(f"{where}: a point the values file does not name")
        if (row.get("parent_jd_tdb_bits"), row.get("side")) != (points[key]["parent"], points[key]["side"]):
            raise Refusal(f"{where}: another lattice instant or side than the values file's")
        if patterns[0] != key:
            raise Refusal(f"{where}: the TT day part is not the point's own pattern")
        if _of(patterns[1]) == 0.0:  # +0.0 and -0.0 alike
            raise Refusal(f"{where}: the TT parts are the TDB point itself")
        if row.get("tdb_round_trip_one_double_bits") != key:
            raise Refusal(f"{where}: the stated round trip is not the point")
        given[key] = row
    missing = sorted(set(points) - set(given))
    if missing:
        raise Refusal(f"the hand-off has no row for {len(missing)} of the {len(points)} points")
    out = []
    for key in sorted(points, key=_of):
        row = given[key]
        out.append({"record": "row", "jd_tdb": _of(key), "jd_tdb_bits": key,
                    "tt_parts": [_of(p) for p in row["tt_parts_bits"]], "tt_parts_bits": list(row["tt_parts_bits"]),
                    "stencil": points[key]["side"], "lattice_jd_tdb": _of(points[key]["parent"]),
                    "lattice_jd_tdb_bits": points[key]["parent"]})
    return out


def write_time_argument(out: Path, header: dict[str, Any], rows: list[dict[str, Any]]) -> Path:
    path = out / TIME_ARGUMENT_PATH
    if path.exists():
        raise Refusal(f"{path} exists; a record is never overwritten")
    path.parent.mkdir(parents=True, exist_ok=True)
    text = "".join(json.dumps(r, ensure_ascii=False, separators=(",", ":")) + "\n" for r in [header, *rows])
    path.write_text(text, encoding="utf-8")
    return path


def hold(frame: Path, frame_sha256: str, hand_off: Path, hand_off_sha256: str,
         more: Sequence[tuple[Path, str]] = ()) -> dict[str, int]:
    """Every frame row's TT parts = the hand-off's at its point; one row per point per section, no other."""
    want = {r["jd_tdb_bits"]: r.get("tt_parts_bits") for r in _hand_off_rows(hand_off, hand_off_sha256, more)}
    seen: dict[str, set[str]] = {}
    for number, row in enumerate(_rows(frame, frame_sha256, "frame file"), start=1):
        key, section = row.get("jd_tdb_bits"), row.get("section")
        if key not in want:
            raise Refusal(f"frame row {number}: a point the hand-off does not name")
        if row.get("tt_parts_bits") != want[key]:
            raise Refusal(f"frame row {number}: the TT parts are not the hand-off's at {key}")
        if key in seen.setdefault(section, set()):
            raise Refusal(f"frame row {number}: a second row for one point in {section!r}")
        seen[section].add(key)
    if not seen:
        raise Refusal("the frame file has no row")
    for section, keys in seen.items():
        if keys != set(want):
            raise Refusal(f"section {section!r} holds {len(keys)} of the hand-off's {len(want)} points")
    return {section: len(keys) for section, keys in sorted(seen.items())}


def _files(args: argparse.Namespace, *options: Sequence[Any]) -> list[tuple[Path, str]]:
    if any(len(option) != len(args.tt_parts) for option in options):
        raise Refusal("the --tt-parts options are not given the same number of times")
    return list(zip(args.tt_parts, args.tt_parts_sha256))


def cmd_form(args: argparse.Namespace) -> int:
    for texts, what in ((args.tt_parts_produced_by, "--tt-parts-produced-by"),
                        (args.tt_parts_conversion, "--tt-parts-conversion")):
        if any(not text or text != text.strip() for text in texts):
            raise Refusal(f"{what} is empty or padded")
    first, *more = _files(args, args.tt_parts_sha256, args.tt_parts_produced_by, args.tt_parts_conversion)
    if args.steps is not None and args.step_exponent is not None:
        raise Refusal("--step-exponent is refused beside --steps")
    try:
        exponent = (steps.parse(args.steps, allowed=STEP_EXPONENTS) if args.steps is not None
                    else args.step_exponent or 8)
    except steps.StepError as exc:
        raise Refusal(str(exc)) from None
    step_words = (f"2^-{exponent}" if isinstance(exponent, int) else "h")
    generator = generator_for(HERE / Path(SCRIPT).name)
    rows = form_rows(args.values, args.values_sha256, *first, exponent, more)
    given = [{"sha256": digest, "produced_by": by, "conversion": conversion} for digest, by, conversion
             in zip(args.tt_parts_sha256, args.tt_parts_produced_by, args.tt_parts_conversion)]
    header = {"record": "header", "title": "Two-part TT at each rate-stencil point, for the frame of date",
              "generator": {"repo": generator.repo, "script": generator.script, "commit": generator.commit},
              "rule": RULE.replace("2^-8", step_words), "count": len(rows),
              **({} if isinstance(exponent, int) else
                 {"steps": [{"target": body, "step_days": 2.0 ** -n} for body, n in exponent.items()]}),
              "values_file": {"sha256": args.values_sha256},
              "tt_parts": given[0] if len(given) == 1 else given,
              "notes": ["Recorder, never explainer: the conversion is the hand-off producer's, as named."]}
    path = write_time_argument(args.out, header, rows)
    print(f"wrote {len(rows)} rows -> {path} (sha256 {_sha256(path)})")
    return 0


def cmd_hold(args: argparse.Namespace) -> int:
    first, *more = _files(args, args.tt_parts_sha256)
    counts = hold(args.frame, args.frame_sha256, *first, more)
    print("held: " + ", ".join(f"{section} {n}" for section, n in counts.items()))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    f = sub.add_parser("form")
    for name in ("--values", "--out"):
        f.add_argument(name, required=True, type=Path)
    f.add_argument("--values-sha256", required=True)
    f.add_argument("--step-exponent", type=int, choices=STEP_EXPONENTS,
                   help="n: the step is 2^-n of a day (default 8)")
    f.add_argument("--steps", help="<body>=<n>,...: each body's own step")
    h = sub.add_parser("hold")
    h.add_argument("--frame", required=True, type=Path)
    h.add_argument("--frame-sha256", required=True)
    for command, names in ((f, ("sha256", "produced-by", "conversion")), (h, ("sha256",))):
        command.add_argument("--tt-parts", required=True, type=Path, action="append",
                             help="the hand-off; repeated where it lies in several files")
        for name in names:
            command.add_argument(f"--tt-parts-{name}", required=True, action="append")
    args = parser.parse_args(argv)
    return {"form": cmd_form, "hold": cmd_hold}[args.command](args)


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Refusal as exc:
        print(f"REFUSED: {exc}", file=sys.stderr)
        raise SystemExit(2)
