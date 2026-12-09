"""R3 — the true lunar node through ``calc`` at word 258, judged as ``reported`` rows, and the survey that admits them.

Two new files, written together from one clean commit:

* a ``numeric_pin`` with **one section**, ``true_node``, classified ``tolerance`` (band 0.01 arcsecond, written in
  degrees) and naming the budget row it is given: the library's true node (body 11) through the terrestrial-time entry
  point ``calc``, requested from the data files with the speed bit (word 258), at the 14 626 instants of the earlier
  cutover record (``r3_cutover_grid.py``) — the earlier survey's grid of 14 612, re-derived and held to its report,
  and S-1's 14 golden instants. Each row carries the TT ``calc`` received (``instant``), **one value** (position 0,
  the longitude, in degrees, with its bits) and the word the call returned (``source_assertion.returned_flag``);
* a ``provenance_record`` — **a new file**: the earlier flag-reporting record is not edited — holding ``calc``'s
  ``flag_reporting`` row and the true node's returned word through ``calc``, every word with the speed bit, under the
  three fixed conditions where the request cannot be answered: an empty directory (258), the pinned files and no JPL
  file (257), the pinned files at two instants centuries outside the body's coverage edge (258); and the analytical
  request with the files present (260), which no condition fixes but whose word a substituted answer returns. Its
  header attests the label ``speed`` as ``oracle.session.label_bits = {"speed": 256}``.

* ⭐ **The golden instants' TT is the consumer's own conversion**, read from a hand-off by digest: the two parts the
  consumer's ``tdb_to_tt`` returned for each of S-1's TDB instants, summed in one addition shown on the row — the
  one double ``calc`` receives. G19's nine instants (1995-10-24 00:00 to 12:00 TDB, every ninety minutes, the
  consumer's ``G19_JD_TDB``) are rows ``g19_k0`` to ``g19_k8``; the header lists them. ⚠ The earlier cutover record
  took these instants' TT from another routine; ⛔ nothing here compares the two.
* ⭐ **The underlying ephemeris is read, not typed**: in a fresh child, after reading a body from each pinned file, the
  library's ``get_current_file_data`` names each file and the development ephemeris number it was built from; the
  header's ``oracle.data_files.underlying_ephemeris`` is that number, written as a string. ⛔ Three files that do not
  name one number, or a file outside the pinned set, refuse.
* ⭐ **The coverage edge is the tree's own**, read by digest from the flag-reporting record: the true node's one edge,
  located through ``calc_ut``. A ``calc`` reading is filed outside it only if it lies more than one day beyond either
  end (the consumer's widening for an edge of another time scale). ⛔ No coverage edge is written here.
* ⛔ **One reading per fresh interpreter (``-I``)**, admitted only if its calls into the library are exactly the
  row's (Saakshi's reading child). A returned word whose source is not the data files, or that the survey's words
  cannot read, is a refused row — recorded, and any one stops the run before anything is written.
* ⛔ **No word but 257, 258 and 260** is read through ``calc`` here.
* ⛔ **Recorder, never explainer.** Nothing is differenced, nothing judged.

Usage:
    python generators/r3_true_node_bu02.py --ephe-path DIR --empty-dir DIR \\
        --survey-report FILE --survey-report-sha256 HEX --grid-values FILE --grid-values-sha256 HEX \\
        --engine-tt FILE --engine-tt-sha256 HEX --engine-tt-function NAME \\
        --edge-record FILE --edge-record-sha256 HEX --budget-row ID --out DIR [--workers N] [--plan-only]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
import tempfile
from fractions import Fraction
from importlib.metadata import version as _distribution_version
from pathlib import Path
from typing import Any, Mapping

HERE = Path(__file__).resolve().parent
sys.dont_write_bytecode = True
for _path in (str(HERE.parent / "src"), str(HERE)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

import swisseph as swe  # noqa: E402

import r3_cutover_grid as grid  # noqa: E402
from saakshi import swiss  # noqa: E402
from saakshi.fixture import Header, bits, describe_reserved_names, write_jsonl  # noqa: E402
from saakshi.provenance import generator_for, host_record, today  # noqa: E402

SCRIPT = "generators/r3_true_node_calc.py"
VALUES_PATH = "swiss/r3-true-node-calc-258.jsonl"
SURVEY_PATH = "swiss/r3-true-node-calc-speed-survey.jsonl"
BINDING_VERSION = _distribution_version("pyswisseph")
ENTRY_POINT = "calc"
SECTION = "true_node"
BODY = swe.TRUE_NODE
#: The band, an exact ratio — 0.01 arcsecond in degrees — written as the double nearest it.
BAND_DEGREES = float(Fraction(1, 100) / 3600)
UNIT = "degree"

#: The non-ephemeris part of every word read here: the speed bit, and nothing else.
SPEED = swe.FLG_SPEED
LABEL = "speed"
LABEL_BITS = {LABEL: SPEED}
#: The section's word: the data-file request with the speed bit.
WORD = swiss.MODES["swiss_file"].flag | SPEED
#: ⛔ The only words read through ``calc`` here.
SURVEY_WORDS = frozenset(swiss.SOURCE_FLAGS[s] | SPEED for s in ("jpl_file", "swiss_file", "moshier"))


class Refusal(grid.Refusal):
    """A condition under which nothing may be written."""


# ======================================================================================
# G19 — nine instants, and the TT each is read at
# ======================================================================================

#: ⭐ The consumer's ``G19_JD_TDB``, as bit patterns: ``2450014.5 + k/16``, k = 0 … 8 (each exact in binary64).
G19_JD_TDB_BITS: tuple[str, ...] = (
    "4142b12f40000000", "4142b12f48000000", "4142b12f50000000", "4142b12f58000000", "4142b12f60000000",
    "4142b12f68000000", "4142b12f70000000", "4142b12f78000000", "4142b12f80000000",
)
G19_RULE = "2450014.5 + k/16 TDB, k = 0 .. 8 (1995-10-24 00:00 to 12:00 TDB)"


def g19_held() -> None:
    """⛔ The nine patterns must be the rule's nine doubles."""
    derived = tuple(bits(2450014.5 + k / 16) for k in range(9))
    if derived != G19_JD_TDB_BITS:
        raise Refusal("G19's patterns are not 2450014.5 + k/16")


def engine_time_arguments(goldens: list[dict[str, Any]], path: Path, expected_sha256: str, function: str
                          ) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Each golden's TT from the consumer's own conversion: ``jd_tt = tt_parts[0] + tt_parts[1]``, one addition."""
    data = path.read_bytes()
    actual = hashlib.sha256(data).hexdigest()
    if actual != expected_sha256:
        raise Refusal(f"the engine-TT hand-off's sha256 is {actual}, not {expected_sha256}")
    lines = data.decode("utf-8").splitlines()
    header = json.loads(lines[0])
    if header.get("record") != "header" or (header.get("produced_by") or {}).get("function") != function:
        raise Refusal(f"the hand-off does not say it is {function}'s output")
    by_tdb: dict[str, dict[str, Any]] = {}
    for line in lines[1:]:
        row = json.loads(line)
        if row.get("record") != "row":
            raise Refusal("the hand-off holds a line that is not a row")
        if row["jd_tdb_bits"] in by_tdb:
            raise Refusal(f"the hand-off has two rows for TDB {row['jd_tdb_bits']}")
        if bits(float(row["jd_tdb"])) != row["jd_tdb_bits"]:
            raise Refusal(f"a hand-off instant and its pattern are different numbers: {row['jd_tdb']!r}")
        parts = [swiss.value_of_bits(p) for p in row["tt_parts_bits"]]
        if len(parts) != 2 or [bits(float(v)) for v in row["tt_parts"]] != row["tt_parts_bits"]:
            raise Refusal(f"a hand-off row's TT is not two doubles stated twice alike: {row['jd_tdb']!r}")
        by_tdb[row["jd_tdb_bits"]] = {"tt_parts": parts, "tt_parts_bits": list(row["tt_parts_bits"])}
    out = []
    for golden in goldens:
        found = by_tdb.get(golden["jd_tdb_bits"])
        if found is None:
            raise Refusal(f"the hand-off has no row for TDB {golden['jd_tdb']!r}")
        jd_tt = found["tt_parts"][0] + found["tt_parts"][1]
        out.append({**golden, **found, "jd_tt": jd_tt, "jd_tt_bits": bits(jd_tt)})
    source = {"sha256": actual, "title": header.get("title"), "produced_by": header.get("produced_by"),
              "rule": "jd_tt = tt_parts[0] + tt_parts[1], one IEEE-754 double addition"}
    return out, source


def golden_points(goldens: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The goldens as points: G19's nine as ``g19_k<k>``, every other as ``<reason>_<n>``. ⛔ Not nine G19: refused."""
    g19 = {b: k for k, b in enumerate(G19_JD_TDB_BITS)}
    points, counters = [], {}
    for g in goldens:
        if g["jd_tdb_bits"] in g19:
            epoch_id = f"g19_k{g19[g['jd_tdb_bits']]}"
        else:
            n = counters.get(g["golden"], 0)
            counters[g["golden"]] = n + 1
            epoch_id = f"{g['golden']}_{n}"
        points.append({"epoch_id": epoch_id, "stratum": g["golden"], "jd_tt_bits": g["jd_tt_bits"], "golden": g})
    found = sorted(p["epoch_id"] for p in points if p["epoch_id"].startswith("g19_"))
    if found != [f"g19_k{k}" for k in range(9)]:
        raise Refusal(f"the goldens hold {len(found)} of G19's nine instants, once each: {found}")
    return points


# ======================================================================================
# The tree's coverage edge, and the pinned files it was located with
# ======================================================================================


def read_edge_record(path: Path, expected_sha256: str) -> dict[str, Any]:
    """The flag-reporting record's (version, body 11) edge and its header's files. ⛔ Not exactly one edge: refused."""
    data = path.read_bytes()
    actual = hashlib.sha256(data).hexdigest()
    if actual != expected_sha256:
        raise Refusal(f"the edge record's sha256 is {actual}, not {expected_sha256}")
    lines = [json.loads(line) for line in data.decode("utf-8").splitlines()]
    header = lines[0]
    if header.get("oracle", {}).get("library_version") != swe.version:
        raise Refusal(f"the edge record is of library {header.get('oracle', {}).get('library_version')!r}, "
                      f"not {swe.version!r}")
    edges = [r for r in lines[1:] if r.get("finding") == "coverage_edge" and r.get("body") == BODY]
    if len(edges) != 1:
        raise Refusal(f"the edge record holds {len(edges)} edges for body {BODY}, not one")
    files = {(f["dataset"], f["sha256"]) for f in header["oracle"]["data_files"]["files"]}
    return {"sha256": actual, "edge": edges[0], "files": files}


def outside_by_more_than_a_day(jd: float, edge: Mapping[str, Any]) -> bool:
    """⭐ An instant of TT against an edge located in UT: outside only beyond a day past either outer end."""
    lo_out, _lo_in, _up_in, up_out = (swiss.value_of_bits(edge[f"{end}_bits"]) for end in swiss.edge_ends("calc_ut"))
    return jd < lo_out - 1.0 or jd > up_out + 1.0


# ======================================================================================
# The underlying ephemeris, as the library reports it
# ======================================================================================

#: ⭐ The child the files are named in: the path, one reading from each pinned file, then each slot's report.
_FILE_DATA_CHILD = r"""
import json
import os
import struct
import sys

fresh = "swisseph" not in sys.modules
import swisseph as swe

spec = json.loads(sys.stdin.read())
swe.set_ephe_path(spec["path"])
jd = struct.unpack(">d", bytes.fromhex(spec["jd_bits"]))[0]
for body in spec["bodies"]:
    swe.calc(jd, body, spec["word"])
slots = []
for slot in spec["slots"]:
    name, start, end, denum = swe.get_current_file_data(slot)
    slots.append({"slot": slot, "file": os.path.basename(name), "start": start, "end": end, "denum": denum})
sys.stdout.write(json.dumps({"fresh_interpreter": fresh, "slots": slots}))
"""

#: One body read from each file: the Sun (the planets' file), the Moon (the Moon's file), Chiron (the asteroids').
FILE_DATA_BODIES = (swe.SUN, swe.MOON, swe.CHIRON)
FILE_DATA_SLOTS = (0, 1, 2)
FILE_DATA_JD = 2451545.0


def underlying_ephemeris(ephe_path: Path, work_dir: str, pinned: set[str]) -> dict[str, Any]:
    spec = {"path": str(ephe_path.resolve()), "jd_bits": bits(FILE_DATA_JD), "bodies": list(FILE_DATA_BODIES),
            "word": WORD, "slots": list(FILE_DATA_SLOTS)}
    proc = subprocess.run([sys.executable, "-I", "-c", _FILE_DATA_CHILD], input=json.dumps(spec), cwd=work_dir,
                          env=swiss.child_environment(), capture_output=True, text=True,
                          timeout=swiss.CHILD_TIMEOUT_SECONDS, check=False)
    if proc.returncode != 0:
        raise Refusal(f"the file-data child failed ({proc.returncode}): {proc.stderr.strip()[-300:]}")
    result = json.loads(proc.stdout)
    if not result["fresh_interpreter"]:
        raise Refusal("the file-data child had the library loaded before it was asked")
    slots = result["slots"]
    named = {s["file"] for s in slots}
    if named != pinned:
        raise Refusal(f"the library named the files {sorted(named)}, not the pinned {sorted(pinned)}")
    numbers = {s["denum"] for s in slots}
    if len(numbers) != 1:
        raise Refusal(f"the pinned files name different ephemerides: {sorted(numbers)}")
    denum = numbers.pop()
    if not isinstance(denum, int) or denum <= 0:
        raise Refusal(f"the library named no ephemeris number: {denum!r}")
    return {"name": f"DE{denum}", "read": [{k: s[k] for k in ("slot", "file", "denum")} for s in slots],
            "how": "after one data-file reading of the Sun, the Moon and Chiron at J2000 TT (word "
                   f"{WORD}) in a fresh child, the library's get_current_file_data for slots 0, 1 and 2"}


# ======================================================================================
# The survey through calc, every word with the speed bit
# ======================================================================================


def survey_readings(*, edge: Mapping[str, Any], ephe_path: str, empty_dir: str, work_dir: str,
                    run=swiss.run_reading_child) -> list[dict[str, Any]]:
    """The true node's returned word through ``calc`` under the fixed conditions and the analytical request."""
    readings = swiss.fixed_condition_readings(
        bodies=[BODY], keys=[SPEED], edges={(BODY, SPEED): dict(edge)}, ephe_path=ephe_path, empty_dir=empty_dir,
        work_dir=work_dir, sidereal_mode=swe.SIDM_LAHIRI, entry_point=ENTRY_POINT, run=run)
    out = []
    for r in readings:
        if r.pop("non_ephemeris_key", None) != SPEED or "nutation" in r:
            raise Refusal(f"a survey reading's key is not the speed bit alone: {r.get('requested')}")
        labelled = {}
        for k, v in r.items():
            labelled[k] = v
            if k == "requested":
                labelled["nutation"] = LABEL
        out.append(labelled)
    return out


def hold_survey(readings: list[dict[str, Any]], edge: Mapping[str, Any]) -> None:
    """⛔ The survey's own refusals: only its three words; every outside instant beyond a day; the body reports."""
    words = {int(r["requested"]) for r in readings} | {int(r["returned"]) for r in readings}
    if not words <= SURVEY_WORDS:
        raise Refusal(f"a survey word outside {sorted(SURVEY_WORDS)}: {sorted(words - SURVEY_WORDS)}")
    if {int(r["requested"]) for r in readings} != SURVEY_WORDS:
        raise Refusal(f"the survey did not request each of {sorted(SURVEY_WORDS)}")
    for r in readings:
        if r["condition"] == "outside_coverage" and not outside_by_more_than_a_day(r["jd"], edge):
            raise Refusal(f"{r['epoch_id']} is not more than a day outside the body's edge")
        if r["condition"] not in ("empty_directory", "no_jpl_file", "outside_coverage", "analytical_request"):
            raise Refusal(f"a survey reading filed under {r['condition']!r}")
    swiss.returned_words_are_requested(readings)
    verdict = swiss.reporting_by_body(readings).get((ENTRY_POINT, BODY, SPEED))
    if verdict != swiss.REPORTS:
        raise Refusal(f"⛔ STOP: the true node's word through calc {verdict!r}, not {swiss.REPORTS!r}")


def calc_flag_reporting_row(readings: list[dict[str, Any]]) -> dict[str, Any]:
    """``calc``'s ``flag_reporting`` row, its evidence written from this run's readings."""
    said = {r["condition"] + ("" if r["condition"] != "outside_coverage" else "@" + r["epoch_id"]):
            (r["requested"], r["returned"]) for r in readings}
    evidence = (
        "through calc (TT), body 11, every word with the speed bit, each reading the one call of a fresh process: "
        f"with an empty directory on the path, a data-file request ({said['empty_directory'][0]}) returned "
        f"{said['empty_directory'][1]}; with the pinned files on the path and no JPL file, a JPL request "
        f"({said['no_jpl_file'][0]}) returned {said['no_jpl_file'][1]}; with the pinned files on the path at instants "
        "centuries outside the body's edge, a data-file request "
        f"({said['outside_coverage@outside_1500'][0]}) returned {said['outside_coverage@outside_1500'][1]} and "
        f"{said['outside_coverage@outside_3000'][1]}; the analytical request ({said['analytical_request'][0]}) "
        f"returned {said['analytical_request'][1]}"
    )
    entry = swiss.EntryPoint(name=ENTRY_POINT, accepts_flag=True, reports_source=True,
                             returns="(values, returned_flag)", quantity="a position", evidence=evidence,
                             assertion_available="reported")
    row = swiss.entry_point_records([entry])[0]
    row["returns_ephemeris_flag"] = all(isinstance(r["returned"], int) for r in readings)
    if not row["returns_ephemeris_flag"]:
        raise Refusal("calc returned no integer word on some reading")
    return row


# ======================================================================================
# The section's rows
# ======================================================================================


def section_rows(points: list[dict[str, Any]], results: list[dict[str, Any]], specs: list[dict[str, Any]]
                 ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """One row per reading: the TT passed, position 0, the returned word. ⛔ A substitution is a refused row."""
    rows, refused = [], []
    for point, spec, result in zip(points, specs, results):
        returned = int(result["returned"])
        if (returned & swiss.SOURCE_MASK) != swiss.MODES["swiss_file"].flag or returned not in SURVEY_WORDS:
            refused.append({"epoch_id": point["epoch_id"], "requested_word": spec["word"], "returned_word": returned})
            continue
        if len(result["values_bits"]) != 6:
            raise Refusal(f"{point['epoch_id']}: {len(result['values_bits'])} values returned, not six")
        longitude = result["values_bits"][0]
        rows.append({
            "section": SECTION, "epoch_id": point["epoch_id"], "body": BODY,
            "instant": {"scale": "tt", "jd": swiss.value_of_bits(spec["jd_bits"]), "jd_bits": spec["jd_bits"]},
            "unit": UNIT, "values": [swiss.value_of_bits(longitude)], "values_bits": [longitude],
            "source_assertion": {"kind": "reported", "answered": "swiss_file", "returned_flag": returned},
        })
    return rows, refused


# ======================================================================================
# The run
# ======================================================================================


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--ephe-path", required=True, type=Path)
    parser.add_argument("--empty-dir", required=True, type=Path)
    parser.add_argument("--survey-report", required=True, type=Path)
    parser.add_argument("--survey-report-sha256", required=True)
    parser.add_argument("--grid-values", required=True, type=Path)
    parser.add_argument("--grid-values-sha256", required=True)
    parser.add_argument("--engine-tt", required=True, type=Path)
    parser.add_argument("--engine-tt-sha256", required=True)
    parser.add_argument("--engine-tt-function", required=True,
                        help="the conversion the hand-off must say produced it, exactly")
    parser.add_argument("--edge-record", required=True, type=Path)
    parser.add_argument("--edge-record-sha256", required=True)
    parser.add_argument("--budget-row", required=True, help="the row this fixture is compared against, as given")
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--workers", type=int, default=6)
    parser.add_argument("--plan-only", action="store_true")
    args = parser.parse_args(argv)

    generator = None if args.plan_only else generator_for(HERE / Path(SCRIPT).name)
    print(describe_reserved_names())
    g19_held()
    instants = grid.cutover_grid()
    reproduced = grid.reproduce(args.survey_report, args.survey_report_sha256, instants)
    goldens = grid.golden_instants(args.grid_values, args.grid_values_sha256)
    goldens, tt_source = engine_time_arguments(goldens, args.engine_tt, args.engine_tt_sha256,
                                               args.engine_tt_function)
    gpoints = golden_points(goldens)
    edge_record = read_edge_record(args.edge_record, args.edge_record_sha256)
    print(f"grid {len(instants)} instants reproduced ({reproduced['reproduced']['first']} .. "
          f"{reproduced['reproduced']['last']}); {len(goldens)} golden instants (G19 9); {len(instants)} conversions; "
          f"{len(instants) + len(goldens)} readings of body {BODY} at word {WORD}; 5 survey readings; "
          f"workers {args.workers}", flush=True)
    if args.plan_only:
        return 0
    for path in (args.out / VALUES_PATH, args.out / SURVEY_PATH):
        if path.exists():
            raise Refusal(f"{path} exists; a record is never overwritten")
    pins = swiss.verify_ephe_set(args.ephe_path)
    identity = swiss.ephe_set_identity(args.ephe_path, pins)
    mine = {(f["dataset"], f["sha256"]) for f in identity["files"]}
    if mine != edge_record["files"]:
        raise Refusal("the pinned files are not the edge record's, by (dataset, sha256)")
    grid.verify_empty(args.empty_dir, "before the first reading")
    paths = {"data_files": str(args.ephe_path.resolve()), "empty_directory": str(args.empty_dir.resolve())}

    with tempfile.TemporaryDirectory() as work:
        underlying = underlying_ephemeris(args.ephe_path, work, {f["dataset"] for f in identity["files"]})
        readings = survey_readings(edge=edge_record["edge"], ephe_path=paths["data_files"],
                                   empty_dir=paths["empty_directory"], work_dir=work)
        hold_survey(readings, edge_record["edge"])
        print(f"survey: {[(r['condition'], r['requested'], r['returned']) for r in readings]}", flush=True)

        conv_specs = [grid.conversion_spec(t, paths["data_files"]) for t in instants]
        converted = grid.run_all(conv_specs, grid.run_conversion_child, work_dir=work, workers=args.workers)
        points = [{"epoch_id": f"c{i:05d}", "stratum": "cutover_grid", "jd_tt_bits": converted[i]["returned_bits"][0]}
                  for i in range(len(instants))] + gpoints
        specs = [{"path": paths["data_files"], "sidereal_mode": None, "entry_point": ENTRY_POINT,
                  "jd_bits": p["jd_tt_bits"], "body": BODY, "word": WORD} for p in points]
        results = grid.run_all(specs, swiss.run_reading_child, work_dir=work, workers=args.workers)
        rows, refused = section_rows(points, results, specs)
        print(f"  {SECTION}: {len(rows)} rows, {len(refused)} refused", flush=True)
        grid.verify_empty(Path(work), "after the last reading (the work directory)")
    grid.verify_empty(args.empty_dir, "after the last reading")
    if refused:
        raise Refusal(f"⛔ STOP: {len(refused)} readings refused (a source other than the data files, or a word the "
                      f"survey cannot read): {refused[:5]}")
    if len({r["instant"]["jd_bits"] for r in rows}) != len(rows):
        raise Refusal("two rows share an instant")

    returned_words = sorted({r["source_assertion"]["returned_flag"] for r in rows})
    g19 = [p for p in gpoints if p["epoch_id"].startswith("g19_")]
    files_named = [{"dataset": f["dataset"], "sha256": f["sha256"]} for f in identity["files"]]
    survey_rows = [calc_flag_reporting_row(readings), *readings]
    survey_header = Header(
        fixture_kind="provenance_record",
        reference="R3",
        generator=generator,
        generated=today(),
        title="The true node's returned word through the terrestrial-time entry point, every word with the speed bit",
        oracle={
            "implementation": "Swiss Ephemeris", "library_version": swe.version,
            "called_via": {"binding": "pyswisseph", "version": BINDING_VERSION},
            "method": "the entry point was called where the requested ephemeris was known to be unavailable, and "
                      "what came back was read",
            "session": {
                "label_bits": dict(LABEL_BITS),
                "label_meaning": "a reading's `nutation` field carries the word's whole non-ephemeris part; `speed` "
                                 "is that part equal to the speed bit (256) and nothing else",
                "returned_flag_by_body": "⛔ each reading is one call in a fresh child interpreter (-I), in a working "
                                         "directory verified empty after the run, with every SE_ environment "
                                         "variable removed; every call the child made into the library, through the "
                                         "module's and its submodule's callables after they were wrapped, was "
                                         "recorded inside it and had to be exactly the row's: the directory for its "
                                         "path state and one reading call with the row's instant, body and whole "
                                         "word. ⚠ Honest error, not forgery",
            },
            "host": host_record(),
            "data_files": identity,
            "empty_directory": {"verified_empty": True, "checked": "before the first reading and after the last"},
            "coverage_edge": {"read_from_sha256": edge_record["sha256"], "body": BODY,
                              "located_through": edge_record["edge"].get("located_through"),
                              "placement": "an outside_coverage reading's TT lies more than one day beyond the "
                                           "edge's outer end; ⛔ no edge is written in this record"},
        },
        attests=("for the true node through calc, every word with the speed bit, the word the library returned where "
                 "the requested ephemeris could not answer — an empty directory, a JPL request with no JPL file, an "
                 "instant centuries outside the body's edge — and for the analytical request; and calc's "
                 "flag_reporting row, its evidence these readings"),
        authority={"held_by": "the library itself, as observed",
                   "kind": "direct observation of return values under controlled conditions",
                   "scope": "⚠ this version of the library and this binding only"},
        record_date=today(),
        row_schema={
            "finding": "flag_reporting | returned_flag_by_body",
            "condition": "empty_directory | no_jpl_file | outside_coverage | analytical_request",
            "ephemeris_requested": "jpl_file | swiss_file | moshier",
            "path_state": "data_files (exactly the pinned set) | empty_directory (verified empty)",
            "jd": "the Julian day passed, TT -- ⚠ display; `jd_bits` is the value",
            "requested": "⭐ the WHOLE word passed", "nutation": "speed -- the word's non-ephemeris part is 256",
            "returned": "the whole word the call returned",
            "longitude": "the call's first returned value -- ⚠ display; `longitude_bits` is the value",
            "call_history": "cold_process_per_row -- ⭐ the reading was the only call of a fresh interpreter",
        },
        summary={"readings": [{"condition": r["condition"], "epoch_id": r["epoch_id"], "requested": r["requested"],
                               "returned": r["returned"]} for r in readings],
                 "verdict": {"entry_point": ENTRY_POINT, "body": BODY, "key": SPEED, "verdict": swiss.REPORTS},
                 "words": sorted(SURVEY_WORDS)},
        notes=["⛔ Recorder, never explainer.",
               "⛔ No coverage edge is written here; the edge read is the flag-reporting record's, named by digest.",
               "⛔ No word but 257, 258 and 260 is read."],
    )
    written_survey = write_jsonl(args.out / SURVEY_PATH, survey_header, survey_rows)
    survey_sha256 = hashlib.sha256((args.out / SURVEY_PATH).read_bytes()).hexdigest()
    header = Header(
        fixture_kind="numeric_pin",
        reference="R3",
        generator=generator,
        generated=today(),
        title="The Swiss Ephemeris's true node through calc at word 258, over an earlier cutover survey's grid and "
              "S-1's golden instants",
        oracle={
            "implementation": "Swiss Ephemeris", "library_version": swe.version,
            "called_via": {"binding": "pyswisseph", "version": BINDING_VERSION},
            "data_files": {**identity, "underlying_ephemeris": underlying["name"],
                           "underlying_ephemeris_read": underlying},
            "ephemeris_basis": {
                "library_version": swe.version,
                "called_via": {"binding": "pyswisseph", "version": BINDING_VERSION},
                "data_files": {"files": files_named},
                "sections": {SECTION: {"entry_point": ENTRY_POINT, "requested": "swiss_file",
                                       "returned": "swiss_file", "requested_word": WORD}},
            },
            "reading": ("⛔ each reading is one call in a fresh child interpreter (-I), its working directory "
                        "verified empty after the run, every SE_ environment variable removed; every call the child "
                        "made into the library was recorded inside it and had to be exactly the row's: the "
                        "directory for its path state and the one reading call with the row's instant, body and "
                        "whole word. ⚠ Honest error, not forgery"),
            "time_argument": {
                "grid": "the TT the library's utc_to_jd returned (its first value) for the grid's civil UTC instant, "
                        "in a fresh child with the pinned data files on the path",
                "goldens": tt_source,
            },
            "survey": {"path": SURVEY_PATH, "sha256": survey_sha256, "entry_point": ENTRY_POINT,
                       "verdict": swiss.REPORTS},
            "host": host_record(),
            "licence": "the library is AGPL-3.0; it is called here, never redistributed by this repository",
        },
        request={
            "body": BODY, "word": WORD, "word_meaning": "the data-file request with the speed bit",
            "grid": {"rule": grid.GRID_RULE, **reproduced, "count": len(instants)},
            "goldens": {"from_values_file_sha256": args.grid_values_sha256, "reasons": list(grid.GOLDEN_REASONS),
                        "count": len(goldens),
                        "epochs": [{"epoch_id": p["epoch_id"], "golden": p["stratum"],
                                    "jd_tdb": p["golden"]["jd_tdb"], "jd_tdb_bits": p["golden"]["jd_tdb_bits"],
                                    "tt_parts": p["golden"]["tt_parts"], "tt_parts_bits": p["golden"]["tt_parts_bits"],
                                    "jd_tt": p["golden"]["jd_tt"], "jd_tt_bits": p["golden"]["jd_tt_bits"]}
                                   for p in gpoints]},
            "g19": {"rule": G19_RULE, "epoch_ids": [p["epoch_id"] for p in g19],
                    "jd_tdb": [swiss.value_of_bits(b) for b in G19_JD_TDB_BITS],
                    "jd_tdb_bits": list(G19_JD_TDB_BITS)},
            "instants": len(rows),
            "regenerate": f"{SCRIPT} --ephe-path <pinned files> --empty-dir <empty> --survey-report <report> "
                          "--survey-report-sha256 <hex> --grid-values <values> --grid-values-sha256 <hex> "
                          "--engine-tt <hand-off> --engine-tt-sha256 <hex> --engine-tt-function <name> "
                          "--edge-record <record> --edge-record-sha256 <hex> --budget-row <row> --out <dir>",
        },
        classification={SECTION: {"class": "tolerance", "band": BAND_DEGREES, "unit": UNIT}},
        budget_row=args.budget_row,
        row_schema={
            "section": SECTION,
            "epoch_id": "c<grid index> for the grid; g19_k<k> for G19's k-th instant; <golden>_<n> for another golden",
            "body": "the library's body integer (11, the true node)",
            "instant": "the TT handed to calc: {scale: tt, jd (⚠ display), jd_bits (⭐ the value)}",
            "values": "[the longitude], degrees -- ⚠ display; `values_bits` is the value",
            "source_assertion": "reported: answered swiss_file, with the whole word the call returned",
        },
        summary={
            "rows": len(rows), "grid_rows": len(instants), "golden_rows": len(goldens), "refused": 0,
            "returned_words": returned_words,
            "host": host_record(),
        },
        notes=[
            "⛔ Recorder, never explainer. Nothing is differenced and nothing judged here.",
            "⭐ Every row's source is asserted by the survey written beside it, through the same entry point.",
            "⚠ The goldens' TT is the consumer's tdb_to_tt, from a hand-off named by digest; the earlier cutover "
            "record took them from another routine.",
        ],
    )
    written = write_jsonl(args.out / VALUES_PATH, header, rows, declared_sections=[SECTION])
    values_sha256 = hashlib.sha256((args.out / VALUES_PATH).read_bytes()).hexdigest()
    print(f"wrote {written} rows -> {args.out / VALUES_PATH} (sha256 {values_sha256}); {written_survey} survey rows "
          f"-> {args.out / SURVEY_PATH} (sha256 {survey_sha256}); returned words {returned_words}; "
          f"underlying {underlying['name']}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (grid.Refusal, swiss.ReadingRefused, swiss.SurveyRefusal, swiss.EphemerisSubstitution) as exc:
        print(f"REFUSED: {exc}", file=sys.stderr)
        raise SystemExit(2)
