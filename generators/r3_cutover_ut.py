"""R3 — the cutover grid read through the universal-time entry point, with the offset each request is handed.

An earlier survey compared two of the library's ephemeris requests (the data-file request and the analytical one)
over a grid of civil instants, reading each through the universal-time entry point (``calc_ut``) and printing, per
body, the max / p99 / median of |data-file − analytical| in longitude. A later emission (``r3_cutover_grid.py``)
read the same grid through the terrestrial-time entry point (``calc``) at the one TT the library's ``utc_to_jd``
returns. The two sets of statistics are not equal. This reads, so that the difference can be accounted for in
numbers:

* ``emit`` — for every grid instant × twelve bodies × three configurations, in a fresh child interpreter (``-I``)
  of its own, the calls being exactly the row's: the path; the sidereal mode the earlier survey's process had set;
  (i) ``calc_ut`` at the survey's UT argument under the survey's word, with the word it returned; (ii) ``deltat_ex``
  at that UT under the row's source flag; (iii) ``calc`` at that UT plus that offset — the one addition, made in the
  child and re-made in the parent. Beside them, ``deltat_ex`` alone in a fresh child per instant and configuration.
* ``decompose`` — reads the readings and the TT emission, each by digest, and the survey's report by digest. (1) The
  survey's own statistics, recomputed from these readings exactly as its script computed them, set against the
  figures it printed (to their printed places) and against its report (to the bit). ⛔ A recomputation that does not
  reproduce the printed figures is a stop: nothing further is written. (2) Per body and instant, the identity
  ``[calc_ut difference] = [calc difference at the TT emission's TT] + [offset difference] × [speed] + residual``,
  with the max / p99 / median of each term and of the residual, beside the residual's f64 floor; and the same
  identity with each side's own speed and its own UT + offset less that TT (``_both_speeds``), on which whether the
  identity closes is read.

* ⭐ **The grid is the TT emission's**: its rule and its hold to the survey's report (count, first, last) are that
  generator's own functions, imported. The UT argument of each instant is the second value ``utc_to_jd`` returned
  in the TT emission's own conversion row (the call the survey made), read by digest, never re-converted; the
  instant's civil time must be the rule's.
* ⭐ **The configurations**: the data-file request with the pinned data files on the path; the analytical request
  with an empty directory on the path (verified empty before and after); and the analytical request with the pinned
  data files on the path — the state the earlier survey's single process read its analytical side in.
* ⛔ **A returned word other than the requested one is refused by name**, at reading and again at decomposition;
  through ``calc_ut`` and through the ``calc`` beside it.
* ⛔ **No band, no verdict on the library.** Two scales are reported beside each residual, neither chosen: the f64
  floor (the longitude moved by two units in the last place of the time argument under each request, plus four
  units in the last place of a longitude) and half a unit in the last place the survey printed. Whether the identity
  closes is read against the second; it says nothing about any ephemeris. Every section is ``reference_only``.
* ⛔ **Recorder, never explainer.** Nothing here says how the library computes anything, or why an offset moves.

Usage:
    python generators/r3_cutover_ut.py emit --ephe-path DIR --empty-dir DIR \\
        --survey-report FILE --survey-report-sha256 HEX --tt-rows FILE --tt-rows-sha256 HEX \\
        --budget-row ROW --out DIR [--workers N] [--plan-only]
    python generators/r3_cutover_ut.py decompose --readings FILE --readings-sha256 HEX \\
        --tt-rows FILE --tt-rows-sha256 HEX --survey-report FILE --survey-report-sha256 HEX \\
        --printed FILE --printed-sha256 HEX --budget-row ROW --out DIR
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import statistics
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from importlib.metadata import version as _distribution_version
from pathlib import Path
from typing import Any, Callable, Iterator, Mapping

HERE = Path(__file__).resolve().parent
sys.dont_write_bytecode = True
for _path in (str(HERE.parent / "src"), str(HERE)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

import swisseph as swe  # noqa: E402

import r3_cutover_grid as grid_rule  # noqa: E402
from saakshi import swiss  # noqa: E402
from saakshi.fixture import Header, bits, describe_reserved_names, write_jsonl  # noqa: E402
from saakshi.provenance import generator_for, host_record, today  # noqa: E402

SCRIPT = "generators/r3_cutover_ut.py"
READINGS_PATH = "swiss/r3-cutover-ut-readings.jsonl"
DECOMPOSITION_PATH = "swiss/r3-cutover-ut-decomposition.jsonl"
BINDING_VERSION = _distribution_version("pyswisseph")
ENTRY_POINT = "calc_ut"
Refusal = grid_rule.Refusal
BODIES = grid_rule.BODIES
value_of_bits = swiss.value_of_bits

#: ⭐ The earlier survey's word: the speed bit and the source bit, the library's default corrections otherwise.
BASE_WORD = swe.FLG_SPEED
#: ⭐ The sidereal mode the earlier survey's process set before any reading (its arguments as it wrote them).
SIDEREAL_CALL = [swe.SIDM_LAHIRI, 0, 0]

CONFIGURATIONS: dict[str, dict[str, Any]] = {
    "swiss_file": {"source": "swiss_file", "path_state": "data_files",
                   "label": "the data-file request, the pinned data files on the path"},
    "moshier_files_absent": {"source": "moshier", "path_state": "empty_directory",
                             "label": "the analytical request, an empty directory on the path"},
    "moshier_files_present": {"source": "moshier", "path_state": "data_files",
                              "label": "the analytical request, the pinned data files on the path (the state the "
                                       "earlier survey's process read its analytical side in)"},
}
#: The pair each set of statistics is taken over: (data-file side, analytical side).
SURVEY_PAIR = ("swiss_file", "moshier_files_present")
TT_PAIR = ("swiss_file", "moshier_files_absent")
#: The TT emission's sections for the same two requests.
TT_SECTIONS = {"swiss_file": "swiss_file", "moshier_files_absent": "moshier_files_absent"}

#: The earlier survey's body names, in its order, which is :data:`BODIES`' order.
SURVEY_NAMES: tuple[str, ...] = ("Sun", "Moon", "Mercury", "Venus", "Mars", "Jupiter", "Saturn", "Uranus",
                                 "Neptune", "Pluto", "MeanNode", "TrueNode")
STATISTICS: tuple[str, ...] = ("max", "p99", "median")
REPORT_FIELDS = {"max": "max_abs", "p99": "p99_abs", "median": "median_abs"}
ARCSEC = 3600.0


def reading_section(config: str) -> str:
    return f"ut_{config}"


def offset_section(config: str) -> str:
    return f"offset_{config}"


# ======================================================================================
# The child
# ======================================================================================

#: ⭐ One child per row: the path, the sidereal mode, then either the three calls of a reading or the offset alone.
_UT_CHILD = r"""
import json
import os
import struct
import sys
import types

fresh = "swisseph" not in sys.modules
import swisseph as swe


def bits(x):
    return struct.pack(">d", x).hex()


def value(h):
    return struct.unpack(">d", bytes.fromhex(h))[0]


calls = []


def recorded(name, function):
    def call(*args, **keywords):
        calls.append({"function": name, "args": [bits(a) if isinstance(a, float) else a for a in args],
                      "keywords": sorted(keywords)})
        return function(*args, **keywords)
    return call


def wrap(module, prefix):
    for name in dir(module):
        member = getattr(module, name)
        if name.startswith("_") or isinstance(member, type):
            continue
        if isinstance(member, types.ModuleType):
            if member.__name__.startswith(swe.__name__ + "."):
                wrap(member, prefix + name + ".")
        elif callable(member):
            setattr(module, name, recorded(prefix + name, member))


wrap(swe, "")
spec = json.loads(sys.stdin.read())
out = {"nonce": os.urandom(16).hex(), "fresh_interpreter": fresh}
swe.set_ephe_path(spec["path"])
swe.set_sid_mode(*spec["sidereal"])
ut = value(spec["jd_ut_bits"])
if spec["body"] is None:
    out["delta_t_bits"] = bits(float(swe.deltat_ex(ut, spec["source_flag"])))
else:
    values, returned = swe.calc_ut(ut, spec["body"], spec["word"])
    offset = float(swe.deltat_ex(ut, spec["source_flag"]))
    tt = ut + offset
    at_tt, returned_at_tt = swe.calc(tt, spec["body"], spec["word"])
    out.update({"returned": returned, "values_bits": [bits(float(v)) for v in values], "delta_t_bits": bits(offset),
                "jd_tt_bits": bits(tt), "returned_at_tt": returned_at_tt,
                "values_at_tt_bits": [bits(float(v)) for v in at_tt]})
out["calls"] = calls
sys.stdout.write(json.dumps(out))
"""


def implied_tt_bits(jd_ut_bits: str, delta_t_bits: str) -> str:
    """The one addition: UT plus the offset, in f64."""
    return bits(value_of_bits(jd_ut_bits) + value_of_bits(delta_t_bits))


def declared_calls(spec: Mapping[str, Any], result: Mapping[str, Any]) -> list[dict[str, Any]]:
    calls = [{"function": "set_ephe_path", "args": [spec["path"]], "keywords": []},
             {"function": "set_sid_mode", "args": list(SIDEREAL_CALL), "keywords": []}]
    offset = {"function": "deltat_ex", "args": [spec["jd_ut_bits"], spec["source_flag"]], "keywords": []}
    if spec["body"] is None:
        return calls + [offset]
    tt = implied_tt_bits(spec["jd_ut_bits"], result["delta_t_bits"])
    return calls + [{"function": "calc_ut", "args": [spec["jd_ut_bits"], spec["body"], spec["word"]], "keywords": []},
                    offset,
                    {"function": "calc", "args": [tt, spec["body"], spec["word"]], "keywords": []}]


def run_child(spec: Mapping[str, Any], *, work_dir: str) -> dict[str, Any]:
    proc = subprocess.run([sys.executable, "-I", "-c", _UT_CHILD], input=json.dumps(dict(spec)), cwd=work_dir,
                          env=swiss.child_environment(), capture_output=True, text=True,
                          timeout=swiss.CHILD_TIMEOUT_SECONDS, check=False)
    if proc.returncode != 0:
        raise Refusal(f"a child failed ({proc.returncode}): {proc.stderr.strip()[-300:]}")
    result = json.loads(proc.stdout)
    if not result["fresh_interpreter"]:
        raise Refusal("a child had the library loaded before it was asked")
    if result["calls"] != declared_calls(spec, result):
        raise Refusal(f"a child's calls were {[c['function'] for c in result['calls']]}, not its row's")
    if spec["body"] is not None:
        if result["jd_tt_bits"] != implied_tt_bits(spec["jd_ut_bits"], result["delta_t_bits"]):
            raise Refusal("a child's UT + offset is not the parent's")
        if len(result["values_bits"]) != 6 or len(result["values_at_tt_bits"]) != 6:
            raise Refusal("a child returned other than six values")
    return result


def run_all(specs: list[dict[str, Any]], run: Callable[..., dict[str, Any]], *, work_dir: str, workers: int
            ) -> list[dict[str, Any]]:
    with ThreadPoolExecutor(max_workers=workers) as pool:
        results = list(pool.map(lambda s: run(s, work_dir=work_dir), specs))
    nonces = [r["nonce"] for r in results]
    if len(set(nonces)) != len(nonces):
        raise Refusal("two results came back from one child")
    return results


# ======================================================================================
# Admission: the returned word, refused by name
# ======================================================================================


def assert_word(requested: int, returned: int, *, label: str, where: str) -> None:
    """⛔ A returned word that is not the requested one is refused, the source each names written out."""
    if returned != requested:
        raise swiss.EphemerisSubstitution(
            f"{where}: {label} asked word {requested} ({swiss.source_name(requested)}) and returned word {returned} "
            f"({swiss.source_name(returned)})")


def source_assertion(config: Mapping[str, Any], *, body: int, word: int, returned: int,
                     attested: Mapping[tuple[str, int, int], str], where: str) -> dict[str, Any]:
    mode = swiss.MODES[config["source"]]
    if attested.get((ENTRY_POINT, body, word & ~swiss.SOURCE_MASK)) == swiss.ECHOES:
        if (returned & swiss.SOURCE_MASK) != mode.flag:
            raise swiss.EphemerisSubstitution(f"{where}: requested {mode.source}, answered by "
                                              f"{swiss.source_name(returned)}")
        return {"kind": "none", "reason": "returned_word_echoes", "requested": mode.source, "returned_flag": returned,
                "evidence": "this body's returned word through calc_ut was measured, in this run's survey, handing "
                            "the request back where the request could not be answered"}
    return swiss.assert_reported(mode, returned, body=body, word=word, attested=attested, where=where,
                                 entry_point=ENTRY_POINT)


# ======================================================================================
# The time arguments, read by digest from the TT emission
# ======================================================================================


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def held(path: Path, expected_sha256: str, what: str) -> None:
    actual = _sha256(path)
    if actual != expected_sha256:
        raise Refusal(f"{what}'s sha256 is {actual}, not {expected_sha256}")


def json_lines(path: Path) -> Iterator[dict[str, Any]]:
    with path.open("r", encoding="utf-8") as fh:
        for line in fh:
            yield json.loads(line)


def time_arguments(tt_rows: Path, expected_sha256: str, grid: list[Any]) -> list[dict[str, str]]:
    """Per grid instant: the UT the TT emission's ``utc_to_jd`` returned (second value) and the TT it handed ``calc``.

    ⛔ Refused unless there is exactly one conversion row per grid instant, in order, at the rule's civil instant.
    """
    held(tt_rows, expected_sha256, "the TT emission")
    out: list[dict[str, str]] = []
    for row in json_lines(tt_rows):
        if row.get("section") != "time_conversion":
            continue
        i = row["index"]
        if i != len(out) or i >= len(grid):
            raise Refusal(f"the TT emission's conversion row {i} is out of order or beyond the grid")
        if row["civil_utc"] != grid[i].isoformat():
            raise Refusal(f"the TT emission's instant {i} is {row['civil_utc']}, the rule's {grid[i].isoformat()}")
        if row["jd_tt_passed_bits"] != row["utc_to_jd_data_files_bits"][0]:
            raise Refusal(f"the TT emission's instant {i} passed a TT that is not its conversion's")
        out.append({"epoch_id": row["epoch_id"], "civil_utc": row["civil_utc"],
                    "jd_ut_bits": row["utc_to_jd_data_files_bits"][1], "jd_tt_bits": row["jd_tt_passed_bits"]})
    if len(out) != len(grid):
        raise Refusal(f"the TT emission holds {len(out)} conversion rows, the grid {len(grid)} instants")
    return out


# ======================================================================================
# emit
# ======================================================================================


def reading_specs(arguments: list[dict[str, str]], paths: Mapping[str, str]) -> dict[str, list[dict[str, Any]]]:
    specs: dict[str, list[dict[str, Any]]] = {}
    for name, config in CONFIGURATIONS.items():
        flag = swiss.MODES[config["source"]].flag
        specs[reading_section(name)] = [
            {"path": paths[config["path_state"]], "sidereal": SIDEREAL_CALL, "jd_ut_bits": a["jd_ut_bits"],
             "body": body, "body_name": body_name, "index": i, "word": BASE_WORD | flag, "source_flag": flag}
            for i, a in enumerate(arguments) for body, body_name in BODIES]
        specs[offset_section(name)] = [
            {"path": paths[config["path_state"]], "sidereal": SIDEREAL_CALL, "jd_ut_bits": a["jd_ut_bits"],
             "body": None, "index": i, "source_flag": flag}
            for i, a in enumerate(arguments)]
    return specs


def child_spec(spec: Mapping[str, Any]) -> dict[str, Any]:
    return {k: spec[k] for k in ("path", "sidereal", "jd_ut_bits", "body", "source_flag", "word") if k in spec}


def reading_rows(section: str, config: Mapping[str, Any], specs: list[dict[str, Any]],
                 results: list[dict[str, Any]], arguments: list[dict[str, str]],
                 attested: Mapping[tuple[str, int, int], str]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    rows, refused = [], []
    for spec, result in zip(specs, results):
        a = arguments[spec["index"]]
        where = f"{section}/{a['epoch_id']}/{spec.get('body_name', 'offset')}"
        if spec["body"] is None:
            rows.append({"section": section, "epoch_id": a["epoch_id"], "index": spec["index"],
                         "jd_ut": value_of_bits(spec["jd_ut_bits"]), "jd_ut_bits": spec["jd_ut_bits"],
                         "delta_t_flag": spec["source_flag"], "delta_t_days": value_of_bits(result["delta_t_bits"]),
                         "delta_t_days_bits": result["delta_t_bits"]})
            continue
        try:
            assert_word(spec["word"], int(result["returned"]), label="calc_ut", where=where)
            assert_word(spec["word"], int(result["returned_at_tt"]), label="calc at UT + offset", where=where)
            assertion = source_assertion(config, body=spec["body"], word=spec["word"], returned=int(result["returned"]),
                                         attested=attested, where=where)
        except (swiss.EphemerisSubstitution, swiss.UnattestedReport) as exc:
            refused.append({"section": section, "epoch_id": a["epoch_id"], "body": spec["body_name"],
                            "requested_word": spec["word"], "returned_word": int(result["returned"]),
                            "returned_word_at_tt": int(result["returned_at_tt"]), "error": type(exc).__name__,
                            "detail": str(exc)[:240]})
            continue
        rows.append({
            "section": section, "epoch_id": a["epoch_id"], "index": spec["index"],
            "jd_ut": value_of_bits(spec["jd_ut_bits"]), "jd_ut_bits": spec["jd_ut_bits"],
            "body": spec["body_name"], "body_number": spec["body"], "requested_word": spec["word"],
            "returned_word": int(result["returned"]), "unit": grid_rule.UNIT,
            "values": [value_of_bits(p) for p in result["values_bits"]], "values_bits": list(result["values_bits"]),
            "delta_t_flag": spec["source_flag"], "delta_t_days": value_of_bits(result["delta_t_bits"]),
            "delta_t_days_bits": result["delta_t_bits"], "jd_tt_implied": value_of_bits(result["jd_tt_bits"]),
            "jd_tt_implied_bits": result["jd_tt_bits"], "returned_word_at_implied_tt": int(result["returned_at_tt"]),
            "values_at_implied_tt": [value_of_bits(p) for p in result["values_at_tt_bits"]],
            "values_at_implied_tt_bits": list(result["values_at_tt_bits"]), "source_assertion": assertion})
    for body_name in {r["body"] for r in refused}:
        total = sum(1 for s in specs if s.get("body_name") == body_name)
        count = sum(1 for r in refused if r["body"] == body_name)
        if count > grid_rule.SYSTEMATIC_SHARE * total:
            raise Refusal(f"⛔ STOP: {count} of {total} readings of {body_name} in {section} refused — systematic")
    return rows, refused


def emit(args: argparse.Namespace) -> int:
    generator = None if args.plan_only else generator_for(HERE / Path(SCRIPT).name)
    print(describe_reserved_names())
    grid = grid_rule.cutover_grid()
    reproduced = grid_rule.reproduce(args.survey_report, args.survey_report_sha256, grid)
    arguments = time_arguments(args.tt_rows, args.tt_rows_sha256, grid)
    n_read = len(arguments) * len(BODIES) * len(CONFIGURATIONS)
    n_offset = len(arguments) * len(CONFIGURATIONS)
    print(f"grid {len(grid)} instants reproduced ({reproduced['reproduced']['first']} .. "
          f"{reproduced['reproduced']['last']}); UT arguments read from the TT emission; {n_read} reading children "
          f"+ {n_offset} offset children; workers {args.workers}", flush=True)
    if args.plan_only:
        return 0
    if (args.out / READINGS_PATH).exists():
        raise Refusal(f"{args.out / READINGS_PATH} exists; a record is never overwritten")
    ephe_pins = swiss.verify_ephe_set(args.ephe_path)
    ephe_identity = swiss.ephe_set_identity(args.ephe_path, ephe_pins)
    grid_rule.verify_empty(args.empty_dir, "before the first reading")
    paths = {"data_files": str(args.ephe_path.resolve()), "empty_directory": str(args.empty_dir.resolve())}

    key = BASE_WORD & ~swiss.SOURCE_MASK
    survey = swiss.measure_reporting(bodies=[b for b, _n in BODIES], keys=[key], ephe_path=args.ephe_path,
                                     sidereal_mode=swe.SIDM_LAHIRI, entry_point=ENTRY_POINT)
    attested = survey["attested"]
    verdicts = [{"body": name, "body_number": body, "non_ephemeris_key": key,
                 "verdict": attested[(ENTRY_POINT, body, key)]} for body, name in BODIES]
    print(f"survey through calc_ut: {[(v['body'], v['verdict']) for v in verdicts]}", flush=True)

    specs = reading_specs(arguments, paths)
    sections: dict[str, list[dict[str, Any]]] = {}
    refused_all: list[dict[str, Any]] = []
    with tempfile.TemporaryDirectory() as work:
        for name, config in CONFIGURATIONS.items():
            for section in (offset_section(name), reading_section(name)):
                results = run_all([child_spec(s) for s in specs[section]], run_child, work_dir=work,
                                  workers=args.workers)
                rows, refused = reading_rows(section, config, specs[section], results, arguments, attested)
                sections[section] = rows
                refused_all.extend(refused)
                print(f"  {section}: {len(rows)} rows, {len(refused)} refused", flush=True)
        grid_rule.verify_empty(Path(work), "after the last reading (the work directory)")
    grid_rule.verify_empty(args.empty_dir, "after the last reading")

    summary_counts = emission_summary(sections)
    section_names = [s for name in CONFIGURATIONS for s in (offset_section(name), reading_section(name))]
    rows = [row for s in section_names for row in sections[s]]
    basis = {}
    for name, config in CONFIGURATIONS.items():
        for section in (offset_section(name), reading_section(name)):
            basis[section] = {
                "entry_point": ENTRY_POINT if section.startswith("ut_") else "deltat_ex",
                "time_argument": "Julian day, UT (the TT emission's utc_to_jd second value)",
                "requested_source": config["source"], "path_state": config["path_state"], "label": config["label"],
                "data_files": ephe_identity if config["path_state"] == "data_files" else {"declared_empty_set": True},
            }
    header = Header(
        fixture_kind="numeric_pin",
        reference="R3",
        generator=generator,
        generated=today(),
        title="The cutover grid read through the universal-time entry point, with the offset each request is handed",
        oracle={
            "implementation": "Swiss Ephemeris", "library_version": swe.version,
            "called_via": {"binding": "pyswisseph", "version": BINDING_VERSION},
            "reading": ("⛔ each row is one fresh child interpreter (-I), its working directory verified empty after "
                        "the run, every SE_ environment variable removed; every call the child made into the "
                        "library was recorded inside it and had to be exactly the row's: the path for its path "
                        "state, the sidereal mode, then calc_ut, deltat_ex and calc at UT + offset (a reading row) "
                        "or deltat_ex alone (an offset row). ⚠ Honest error, not forgery"),
            "ephemeris_basis": basis,
            "time_argument": {
                "ut": "the second value the library's utc_to_jd returned for the instant, read from the TT "
                      "emission's own conversion row (data files on the path), never re-converted",
                "tt_emission_sha256": args.tt_rows_sha256,
                "offset": "deltat_ex at that UT under the row's source flag alone",
                "implied_tt": "UT + offset, one f64 addition made in the child and re-made in the parent",
            },
            "survey": {"entry_point": ENTRY_POINT, "verdicts": verdicts, "evidence": survey["evidence"]["method"]},
            "host": host_record(),
            "licence": "the library is AGPL-3.0; it is called here, never redistributed by this repository",
        },
        request={
            "grid": {"rule": grid_rule.GRID_RULE, **reproduced, "count": len(grid)},
            "bodies": [{"body": n, "body_number": b} for b, n in BODIES],
            "configurations": CONFIGURATIONS,
            "word": {"default": BASE_WORD, "meaning": "the speed bit and the source bit; the library's default "
                                                      "corrections otherwise"},
            "sidereal_mode_call": SIDEREAL_CALL,
            "regenerate": f"{SCRIPT} emit --ephe-path <pinned files> --empty-dir <empty> --survey-report <report> "
                          "--survey-report-sha256 <hex> --tt-rows <TT emission> --tt-rows-sha256 <hex> "
                          "--budget-row <row> --out <dir>",
        },
        classification={name: {"class": "reference_only"} for name in section_names},
        budget_row=args.budget_row,
        row_schema={
            "section": " | ".join(section_names),
            "epoch_id": "c<grid index>, the TT emission's",
            "jd_ut": "the UT argument — ⚠ display; `jd_ut_bits` is the value",
            "requested_word": "the whole word asked", "returned_word": "the whole word calc_ut returned",
            "values": "calc_ut's longitude, latitude, distance and their speeds — ⚠ display; `values_bits` is the value",
            "delta_t_flag": "the flag handed to deltat_ex",
            "delta_t_days": "deltat_ex's return, days — ⚠ display; `delta_t_days_bits` is the value",
            "jd_tt_implied": "UT + offset, the argument handed to calc — ⚠ display; `jd_tt_implied_bits` is the value",
            "returned_word_at_implied_tt": "the whole word calc returned there",
            "values_at_implied_tt": "calc's six values there — ⚠ display; `values_at_implied_tt_bits` is the value",
            "source_assertion": "reported | none, as the survey taken in the same run shows it",
        },
        summary={
            "rows_by_section": {s: len(sections[s]) for s in section_names},
            "refused": {"count": len(refused_all), "rows": refused_all[:200]},
            **summary_counts,
            "host": host_record(),
        },
        notes=[
            "⛔ Recorder, never explainer. Nothing here says how the library computes anything.",
            "⛔ reference_only, with no band.",
            "⭐ The grid and its UT arguments are the TT emission's, read by digest; the earlier survey read through "
            "this entry point at these UT arguments under these words, its analytical side with the data files on "
            "the path.",
        ],
    )
    written = write_jsonl(args.out / READINGS_PATH, header, rows, declared_sections=section_names)
    print(f"wrote {written} rows -> {args.out / READINGS_PATH} (sha256 {_sha256(args.out / READINGS_PATH)}); "
          f"refused {len(refused_all)}; {json.dumps(summary_counts)}")
    return 0


def emission_summary(sections: Mapping[str, list[dict[str, Any]]]) -> dict[str, Any]:
    """Counts, never explanations: where the reading at UT + offset is calc_ut's, bit for bit; where the offset read
    after the readings is the offset read alone; where the two analytical path states agree."""
    out: dict[str, Any] = {"implied_tt_reading_equals_calc_ut": {}, "offset_beside_reading_equals_offset_alone": {}}
    for name in CONFIGURATIONS:
        rows = sections[reading_section(name)]
        alone = {r["index"]: r["delta_t_days_bits"] for r in sections[offset_section(name)]}
        out["implied_tt_reading_equals_calc_ut"][name] = {
            "compared": len(rows), "identical": sum(r["values_at_implied_tt_bits"] == r["values_bits"] for r in rows)}
        out["offset_beside_reading_equals_offset_alone"][name] = {
            "compared": len(rows), "identical": sum(r["delta_t_days_bits"] == alone.get(r["index"]) for r in rows)}
    absent = {(r["index"], r["body"]): r["values_bits"] for r in sections[reading_section("moshier_files_absent")]}
    present = sections[reading_section("moshier_files_present")]
    out["analytical_readings_identical_across_path_states"] = {
        "compared": len(present), "identical": sum(absent.get((r["index"], r["body"])) == r["values_bits"]
                                                   for r in present)}
    return out


# ======================================================================================
# decompose
# ======================================================================================


def wrap180(x: float) -> float:
    """The earlier survey's signed difference, folded into [-180, 180)."""
    return (x + 180.0) % 360.0 - 180.0


def pct(vals: list[float], p: float) -> float:
    """The earlier survey's percentile: linear between the two order statistics around (n - 1) p."""
    s = sorted(vals)
    k = (len(s) - 1) * p
    lo, hi = math.floor(k), math.ceil(k)
    if lo == hi:
        return s[int(k)]
    return s[lo] + (s[hi] - s[lo]) * (k - lo)


def stats(values: list[float]) -> dict[str, float]:
    """max / p99 / median of |values|, as the earlier survey took them."""
    a = [abs(v) for v in values]
    return {"max": max(a), "p99": pct(a, 0.99), "median": statistics.median(a)}


def to_printed(value: float, printed: str) -> str:
    """``value`` rounded to as many decimal places as ``printed`` shows."""
    places = len(printed.split(".")[1]) if "." in printed else 0
    return f"{value:.{places}f}"


def load_readings(path: Path, expected_sha256: str) -> tuple[dict, dict, dict]:
    """(config, index, body) → the calc_ut reading; (config, index) → the offset alone; the header.

    ⛔ Every reading's returned word is re-asserted here, through calc_ut and through the calc beside it.
    """
    held(path, expected_sha256, "the readings")
    readings: dict[tuple[str, int, str], dict[str, Any]] = {}
    offsets: dict[tuple[str, int], str] = {}
    header: dict[str, Any] = {}
    for row in json_lines(path):
        if row.get("record") != "row":
            header = row
            continue
        section = row["section"]
        if section.startswith("offset_"):
            offsets[(section[len("offset_"):], row["index"])] = row["delta_t_days_bits"]
            continue
        config = section[len("ut_"):]
        where = f"{section}/{row['epoch_id']}/{row['body']}"
        assert_word(row["requested_word"], row["returned_word"], label="calc_ut", where=where)
        assert_word(row["requested_word"], row["returned_word_at_implied_tt"], label="calc at UT + offset",
                    where=where)
        if (row["requested_word"] & swiss.SOURCE_MASK) != swiss.MODES[CONFIGURATIONS[config]["source"]].flag:
            raise swiss.EphemerisSubstitution(f"{where}: the requested word {row['requested_word']} does not ask "
                                              f"{CONFIGURATIONS[config]['source']}")
        readings[(config, row["index"], row["body"])] = {
            "lon": value_of_bits(row["values_bits"][0]), "speed": value_of_bits(row["values_bits"][3]),
            "jd_ut_bits": row["jd_ut_bits"], "delta_t": value_of_bits(row["delta_t_days_bits"]),
            "jd_tt_implied_bits": row["jd_tt_implied_bits"],
            "implied_equals": row["values_at_implied_tt_bits"] == row["values_bits"]}
    return readings, offsets, header


def load_tt_readings(path: Path, expected_sha256: str, n: int) -> tuple[dict, list[dict[str, str]]]:
    """(config, index, body) → the TT emission's calc reading at its TT, grid instants only; and its time rows."""
    held(path, expected_sha256, "the TT emission")
    out: dict[tuple[str, int, str], dict[str, Any]] = {}
    times: list[dict[str, str]] = []
    wanted = {v: k for k, v in TT_SECTIONS.items()}
    for row in json_lines(path):
        if row.get("record") != "row":
            continue
        if row["section"] == "time_conversion":
            times.append({"jd_ut_bits": row["utc_to_jd_data_files_bits"][1], "jd_tt_bits": row["jd_tt_passed_bits"]})
            continue
        if row["section"] not in wanted or not row["epoch_id"].startswith("c"):
            continue
        where = f"tt/{row['section']}/{row['epoch_id']}/{row['body']}"
        assert_word(row["requested_word"], row["returned_word"], label="calc", where=where)
        out[(wanted[row["section"]], int(row["epoch_id"][1:]), row["body"])] = {
            "lon": value_of_bits(row["values_bits"][0]), "speed": value_of_bits(row["values_bits"][3]),
            "values_bits": row["values_bits"], "jd_tt_bits": row["jd_tt_bits"]}
    if len(times) != n:
        raise Refusal(f"the TT emission holds {len(times)} conversion rows, not {n}")
    return out, times


def survey_report_figures(path: Path, expected_sha256: str) -> dict[str, dict[str, float]]:
    held(path, expected_sha256, "the survey's report")
    stated = json.loads(path.read_bytes())["tropical_longitude_delta"]
    return {name: {s: stated[survey][REPORT_FIELDS[s]] for s in STATISTICS}
            for (_b, name), survey in zip(BODIES, SURVEY_NAMES)}


def printed_figures(path: Path, expected_sha256: str) -> dict[str, Any]:
    """The figures as the survey's document printed them: ``{"source": ..., "figures": {body: [max, p99, median]}}``,
    each a string, so that its printed places are kept."""
    held(path, expected_sha256, "the printed figures")
    data = json.loads(path.read_bytes())
    figures = data["figures"]
    if sorted(figures) != sorted(n for _b, n in BODIES):
        raise Refusal(f"the printed figures name {sorted(figures)}, not the twelve bodies")
    return data


def ulp(x: float) -> float:
    return math.ulp(x)


def decompose_rows(readings: Mapping, tt: Mapping, times: list[dict[str, str]]) -> dict[str, dict[str, list[float]]]:
    """Per body, per grid instant, the terms of the identity, in arcseconds (and the offsets in seconds)."""
    s_cfg, m_cfg = TT_PAIR
    out: dict[str, dict[str, list[float]]] = {}
    for _b, body in BODIES:
        terms: dict[str, list[float]] = {k: [] for k in (
            "calc_ut_difference", "calc_difference_at_tt", "offset_term", "residual", "offset_term_both_speeds",
            "residual_both_speeds", "floor", "delta_t_difference_seconds", "tt_data_file_minus_tt_emission_seconds",
            "tt_analytical_minus_tt_emission_seconds")}
        for c in TT_PAIR:
            terms[f"same_tt_{c}"], terms[f"same_value_{c}"] = [0], [0]
        for i, t in enumerate(times):
            us, um = readings[(s_cfg, i, body)], readings[(m_cfg, i, body)]
            ts, tm = tt[(s_cfg, i, body)], tt[(m_cfg, i, body)]
            if us["jd_ut_bits"] != t["jd_ut_bits"] or um["jd_ut_bits"] != t["jd_ut_bits"]:
                raise Refusal(f"{body} at {i}: a reading's UT is not the TT emission's")
            if ts["jd_tt_bits"] != t["jd_tt_bits"] or tm["jd_tt_bits"] != t["jd_tt_bits"]:
                raise Refusal(f"{body} at {i}: a TT reading's TT is not the TT emission's")
            for c, r_ut, r_tt in ((s_cfg, us, ts), (m_cfg, um, tm)):
                if r_ut.get("jd_tt_implied_bits") == t["jd_tt_bits"]:
                    terms[f"same_tt_{c}"][0] += 1
                    terms[f"same_value_{c}"][0] += bool(r_ut.get("implied_equals")) and r_ut["lon"] == r_tt["lon"]
            ut, t0 = value_of_bits(t["jd_ut_bits"]), value_of_bits(t["jd_tt_bits"])
            d_ut = wrap180(us["lon"] - um["lon"])
            d_tt = wrap180(ts["lon"] - tm["lon"])
            ddt = us["delta_t"] - um["delta_t"]
            term = ddt * us["speed"]
            lead = ut - t0  # exact: two f64 within a factor of two of each other
            term_both = us["speed"] * (lead + us["delta_t"]) - um["speed"] * (lead + um["delta_t"])
            floor = 2.0 * (abs(us["speed"]) + abs(um["speed"])) * ulp(t0) + 4.0 * ulp(360.0)
            terms["calc_ut_difference"].append(d_ut * ARCSEC)
            terms["calc_difference_at_tt"].append(d_tt * ARCSEC)
            terms["offset_term"].append(term * ARCSEC)
            terms["residual"].append((d_ut - d_tt - term) * ARCSEC)
            terms["offset_term_both_speeds"].append(term_both * ARCSEC)
            terms["residual_both_speeds"].append((d_ut - d_tt - term_both) * ARCSEC)
            terms["floor"].append(floor * ARCSEC)
            terms["delta_t_difference_seconds"].append(ddt * 86_400.0)
            terms["tt_data_file_minus_tt_emission_seconds"].append((lead + us["delta_t"]) * 86_400.0)
            terms["tt_analytical_minus_tt_emission_seconds"].append((lead + um["delta_t"]) * 86_400.0)
        out[body] = terms
    return out


def decompose(args: argparse.Namespace) -> int:
    generator = generator_for(HERE / Path(SCRIPT).name)
    print(describe_reserved_names())
    if (args.out / DECOMPOSITION_PATH).exists():
        raise Refusal(f"{args.out / DECOMPOSITION_PATH} exists; a record is never overwritten")
    grid = grid_rule.cutover_grid()
    grid_rule.reproduce(args.survey_report, args.survey_report_sha256, grid)
    report = survey_report_figures(args.survey_report, args.survey_report_sha256)
    printed = printed_figures(args.printed, args.printed_sha256)
    readings, offsets, readings_header = load_readings(args.readings, args.readings_sha256)
    tt, times = load_tt_readings(args.tt_rows, args.tt_rows_sha256, len(grid))
    for config in CONFIGURATIONS:
        for _b, body in BODIES:
            missing = [i for i in range(len(grid)) if (config, i, body) not in readings]
            if missing:
                raise Refusal(f"⛔ {config}/{body}: {len(missing)} grid instants have no admitted reading "
                              f"(first {missing[0]})")

    # (1) The survey's statistics, recomputed, against what it printed and what its report holds.
    reproduction: list[dict[str, Any]] = []
    for pair_name, (s_cfg, m_cfg) in (("survey_state", SURVEY_PAIR), ("tt_emission_state", TT_PAIR)):
        for _b, body in BODIES:
            diffs = [wrap180(readings[(s_cfg, i, body)]["lon"] - readings[(m_cfg, i, body)]["lon"]) * ARCSEC
                     for i in range(len(grid))]
            got = stats(diffs)
            figs = printed["figures"][body]
            reproduction.append({
                "section": "reproduction", "pair": pair_name, "configurations": [s_cfg, m_cfg], "body": body,
                "unit": "arcsecond", "recomputed": got, "recomputed_bits": {k: bits(v) for k, v in got.items()},
                "printed": dict(zip(STATISTICS, figs)),
                "recomputed_to_printed_places": {s: to_printed(got[s], p) for s, p in zip(STATISTICS, figs)},
                "equals_printed": all(to_printed(got[s], p) == p for s, p in zip(STATISTICS, figs)),
                "report": report[body], "equals_report_bit_for_bit": all(got[s] == report[body][s]
                                                                         for s in STATISTICS)})
    survey_rows = [r for r in reproduction if r["pair"] == "survey_state"]
    print("reproduction (survey state):")
    for r in survey_rows:
        print(f"  {r['body']:<11} {r['recomputed_to_printed_places']} printed {r['printed']} "
              f"printed={'yes' if r['equals_printed'] else 'NO'} report-bits={'yes' if r['equals_report_bit_for_bit'] else 'no'}")
    failing = [r["body"] for r in survey_rows if not r["equals_printed"]]
    if failing:
        raise Refusal(f"⛔ STOP: the recomputation does not reproduce the printed figures for {failing}")

    # (2) The identity, per body and instant.
    terms = decompose_rows(readings, tt, times)
    decomposition: list[dict[str, Any]] = []
    not_closing: list[str] = []
    above_floor: list[str] = []
    for _b, body in BODIES:
        t = terms[body]
        over = [k for k, (r, f) in enumerate(zip(t["residual"], t["floor"])) if abs(r) > f]
        over_both = [k for k, (r, f) in enumerate(zip(t["residual_both_speeds"], t["floor"])) if abs(r) > f]
        ratio = max(abs(r) / f for r, f in zip(t["residual"], t["floor"]))
        ratio_both = max(abs(r) / f for r, f in zip(t["residual_both_speeds"], t["floor"]))
        places = len(printed["figures"][body][0].split(".")[1])
        half = 0.5 * 10.0 ** -places
        over_printed = sum(1 for r in t["residual"] if abs(r) > half)
        over_printed_both = sum(1 for r in t["residual_both_speeds"] if abs(r) > half)
        if over_both:
            above_floor.append(body)
        if over_printed_both:
            not_closing.append(body)
        ddt = t["delta_t_difference_seconds"]
        nonzero = [k for k, v in enumerate(ddt) if v != 0.0]
        decomposition.append({
            "section": "decomposition", "body": body, "configurations": list(TT_PAIR), "unit": "arcsecond",
            "instants": len(times),
            **{name: stats(t[name]) for name in ("calc_ut_difference", "calc_difference_at_tt", "offset_term",
                                                 "residual", "offset_term_both_speeds", "residual_both_speeds",
                                                 "floor")},
            "residual_over_floor_max": ratio,
            "residual_both_speeds_over_floor_max": ratio_both,
            "instants_residual_above_floor": len(over),
            "instants_residual_both_speeds_above_floor": len(over_both),
            "printed_half_unit": half,
            "instants_residual_above_printed_half_unit": over_printed,
            "instants_residual_both_speeds_above_printed_half_unit": over_printed_both,
            "same_tt_as_tt_emission": {c: t[f"same_tt_{c}"][0] for c in TT_PAIR},
            "same_tt_and_same_longitude_as_tt_emission": {c: t[f"same_value_{c}"][0] for c in TT_PAIR},
            "calc_ut_difference_nonzero": sum(1 for v in t["calc_ut_difference"] if v != 0.0),
            "calc_difference_at_tt_nonzero": sum(1 for v in t["calc_difference_at_tt"] if v != 0.0),
            "delta_t_difference_seconds": {"min": min(ddt), "max": max(ddt), "instants_nonzero": len(nonzero),
                                           "last_index_nonzero": nonzero[-1] if nonzero else None},
            "tt_data_file_minus_tt_emission_seconds": {
                "min": min(t["tt_data_file_minus_tt_emission_seconds"]),
                "max": max(t["tt_data_file_minus_tt_emission_seconds"])},
            "tt_analytical_minus_tt_emission_seconds": {
                "min": min(t["tt_analytical_minus_tt_emission_seconds"]),
                "max": max(t["tt_analytical_minus_tt_emission_seconds"])},
        })
    offsets_rows = []
    for name in CONFIGURATIONS:
        alone = [value_of_bits(offsets[(name, i)]) * 86_400.0 for i in range(len(times))]
        offsets_rows.append({"section": "offsets", "configuration": name, "unit": "second",
                             "min": min(alone), "max": max(alone)})
    s_alone = [value_of_bits(offsets[(SURVEY_PAIR[0], i)]) for i in range(len(times))]
    for name in CONFIGURATIONS:
        if name == SURVEY_PAIR[0]:
            continue
        diff = [(s - value_of_bits(offsets[(name, i)])) * 86_400.0 for i, s in enumerate(s_alone)]
        nz = [i for i, v in enumerate(diff) if v != 0.0]
        offsets_rows.append({"section": "offsets", "configuration": f"swiss_file minus {name}", "unit": "second",
                             "min": min(diff), "max": max(diff), "instants_nonzero": len(nz),
                             "first_index_nonzero": nz[0] if nz else None,
                             "last_index_nonzero": nz[-1] if nz else None,
                             "civil_utc_last_nonzero": grid[nz[-1]].isoformat() if nz else None})

    closes = not not_closing
    rows = reproduction + decomposition + offsets_rows
    section_names = ["reproduction", "decomposition", "offsets"]
    header = Header(
        fixture_kind="numeric_pin",
        reference="R3",
        generator=generator,
        generated=today(),
        title="The cutover grid's calc_ut differences recomputed, and decomposed against the TT emission's",
        oracle={
            "implementation": "Swiss Ephemeris", "library_version": swe.version,
            "called_via": {"binding": "pyswisseph", "version": BINDING_VERSION},
            "reading": "⛔ no reading is made here: arithmetic on two emissions and a report, each read by digest",
            "inputs": {"readings": {"path": READINGS_PATH, "sha256": args.readings_sha256,
                                    "generator": readings_header.get("generator")},
                       "tt_emission": {"sha256": args.tt_rows_sha256},
                       "survey_report": {"sha256": args.survey_report_sha256},
                       "printed": {"sha256": args.printed_sha256, "source": printed.get("source")}},
            "host": host_record(),
            "licence": "the library is AGPL-3.0; it is called by the emissions read here, never redistributed",
        },
        request={
            "statistics": "max, p99 (linear between the order statistics around (n - 1) 0.99) and median of |x|, "
                          "x = ((a - b + 180) mod 360 - 180) x 3600 — the earlier survey's own formulas",
            "pairs": {"survey_state": list(SURVEY_PAIR), "tt_emission_state": list(TT_PAIR)},
            "identity": "calc_ut difference = calc difference at the TT emission's TT + (offset_data_file - "
                        "offset_analytical) x speed_data_file (calc_ut's) + residual; beside it (`_both_speeds`) "
                        "the same with each side's own speed times its own UT + offset less the TT emission's TT. "
                        "⭐ Whether the identity closes is read on the `_both_speeds` residual",
            "floor": "2 (|speed_data_file| + |speed_analytical|) ulp(TT) + 4 ulp(360), arcseconds: the "
                     "arithmetic's own, ⛔ not a band",
            "printed_half_unit": "half a unit in the last place the survey printed the body's max in: the scale "
                                 "the printed figures carry; whether the identity closes is read against it "
                                 "(`_both_speeds`), ⛔ not a band",
            "regenerate": f"{SCRIPT} decompose --readings <readings> --readings-sha256 <hex> --tt-rows <TT emission> "
                          "--tt-rows-sha256 <hex> --survey-report <report> --survey-report-sha256 <hex> "
                          "--printed <figures> --printed-sha256 <hex> --budget-row <row> --out <dir>",
        },
        classification={name: {"class": "reference_only"} for name in section_names},
        budget_row=args.budget_row,
        row_schema={
            "section": " | ".join(section_names),
            "reproduction": "per pair and body: the recomputed statistics, the printed figures, the report's",
            "decomposition": "per body: max / p99 / median |.| of each term, the residual and its floor",
            "offsets": "per configuration: deltat_ex alone, seconds; and the data-file one less each other",
        },
        summary={"reproduces_printed": not failing, "identity_within_printed_half_unit": closes,
                 "bodies_above_printed_half_unit": not_closing, "bodies_above_f64_floor": above_floor},
        notes=["⛔ Recorder, never explainer.", "⛔ reference_only, with no band."],
    )
    write_jsonl(args.out / DECOMPOSITION_PATH, header, rows, declared_sections=section_names)
    print("decomposition (arcsec; max / p99 / median):")
    for r in decomposition:
        print(f"  {r['body']:<11} ut {fmt(r['calc_ut_difference'])} | tt {fmt(r['calc_difference_at_tt'])} | "
              f"term {fmt(r['offset_term'])} | residual {fmt(r['residual'])} | floor max {r['floor']['max']:.3g} | "
              f"above floor {r['instants_residual_above_floor']} | both-speeds residual {fmt(r['residual_both_speeds'])} "
              f"above {r['instants_residual_both_speeds_above_floor']}")
    print(f"wrote -> {args.out / DECOMPOSITION_PATH} (sha256 {_sha256(args.out / DECOMPOSITION_PATH)})")
    print(f"RESULT reproduces-printed {'PASS' if not failing else 'FAIL'}; identity "
          f"{'CLOSES' if closes else 'DOES-NOT-CLOSE (' + ', '.join(not_closing) + ')'} within the printed "
          f"half-unit; above the f64 floor: {', '.join(above_floor) or 'none'}")
    return 0 if closes else 4


def fmt(s: Mapping[str, float]) -> str:
    return " / ".join(f"{s[k]:.6g}" for k in STATISTICS)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    e = sub.add_parser("emit")
    e.add_argument("--ephe-path", required=True, type=Path)
    e.add_argument("--empty-dir", required=True, type=Path)
    d = sub.add_parser("decompose")
    d.add_argument("--readings", required=True, type=Path)
    d.add_argument("--readings-sha256", required=True)
    d.add_argument("--printed", required=True, type=Path)
    d.add_argument("--printed-sha256", required=True)
    for p in (e, d):
        p.add_argument("--survey-report", required=True, type=Path)
        p.add_argument("--survey-report-sha256", required=True)
        p.add_argument("--tt-rows", required=True, type=Path)
        p.add_argument("--tt-rows-sha256", required=True)
        p.add_argument("--budget-row", required=True, help="⚠ a placeholder name; the consumer labels its rows")
        p.add_argument("--out", required=True, type=Path)
    e.add_argument("--workers", type=int, default=6)
    e.add_argument("--plan-only", action="store_true")
    args = parser.parse_args(argv)
    return emit(args) if args.command == "emit" else decompose(args)


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (Refusal, swiss.ReadingRefused, swiss.SurveyRefusal, swiss.EphemerisSubstitution) as exc:
        print(f"REFUSED: {exc}", file=sys.stderr)
        raise SystemExit(2)
