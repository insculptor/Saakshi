"""R3 — an earlier cutover survey's whole call sequence replayed in one process, and each reading matched.

An earlier survey read the cutover grid through the universal-time entry point (``calc_ut``) under two ephemeris
requests, every call in one long-lived process. Read one call per fresh process (``r3_cutover_ut.py``), the same
calls do not reproduce the figures it printed. This replays the survey's sequence of calls in one process and
records what came back:

* ⭐ **One fresh child (``-I``) makes the survey's calls in the survey's order** — the path; the sidereal mode; a
  control conversion and its two readings; then per grid instant the conversion, the two ayanamsa calls, per body
  the analytical then the data-file reading (and, at every twentieth instant, the same two sidereal), then four
  sidereal readings of the Sun and the Moon. Every call is recorded inside the child. ⛔ The parent builds the
  sequence the survey's script makes, independently, and refuses unless the recorded one is exactly it, call for
  call, argument for argument (bits for floats); the UT arguments are the TT emission's conversions, by digest.
* ⛔ **Every reading's returned source is the requested one** (the survey's own check), and every tropical
  reading's whole returned word is the requested word: anything else is refused by name.
* ⭐ **Each tropical reading beside the same call read alone** (``r3_cutover_ut.py``'s readings, by digest), bit for
  bit. Where they differ, and at a control set of the lone readings, a fresh child per row reads ``deltat_ex`` and
  ``calc`` at UT + that offset after ``set_tid_acc`` with each value given at run time; the row records which values
  give the reading's bits. ⛔ Nothing says why.
* The survey's statistics recomputed from the replay with its own formulas, beside its printed figures (to their
  printed places) and its report (to the bit). ⛔ No band; every section is ``reference_only``.
* ⛔ **Recorder, never explainer.**

Usage:
    python generators/r3_cutover_one_process.py --ephe-path DIR --survey-report FILE --survey-report-sha256 HEX \\
        --tt-rows FILE --tt-rows-sha256 HEX --readings FILE --readings-sha256 HEX --printed FILE \\
        --printed-sha256 HEX --tidal VALUE [--tidal VALUE ...] --budget-row ROW --out DIR [--workers N]
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import subprocess
import sys
import tempfile
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from importlib.metadata import version as _distribution_version
from pathlib import Path
from typing import Any, Iterable, Mapping

HERE = Path(__file__).resolve().parent
sys.dont_write_bytecode = True
for _path in (str(HERE.parent / "src"), str(HERE)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

import swisseph as swe  # noqa: E402

import r3_cutover_grid as grid_rule  # noqa: E402
import r3_cutover_ut as ut_rule  # noqa: E402
from saakshi import swiss  # noqa: E402
from saakshi.fixture import Header, bits, describe_reserved_names, write_jsonl  # noqa: E402
from saakshi.provenance import generator_for, host_record, today  # noqa: E402

SCRIPT = "generators/r3_cutover_one_process.py"
OUT_PATH = "swiss/r3-cutover-one-process.jsonl"
BINDING_VERSION = _distribution_version("pyswisseph")
Refusal = grid_rule.Refusal
BODIES = grid_rule.BODIES
value_of_bits = swiss.value_of_bits

TROP = swe.FLG_SPEED
SID = swe.FLG_SPEED | swe.FLG_SIDEREAL
M, S = swe.FLG_MOSEPH, swe.FLG_SWIEPH
#: The survey's control instant, before its loop: civil UTC, converted and read under both requests.
CONTROL_INSTANT = dt.datetime(1992, 11, 11, 1, 10, tzinfo=dt.timezone.utc)
SIDEREAL_EVERY = 20
#: Which lone-read configuration each request is set beside (the survey's path state: data files present).
FRESH_CONFIG = {M: "moshier_files_present", S: "swiss_file"}
SIDE = {M: "analytical", S: "data_file"}


# ======================================================================================
# The children
# ======================================================================================

_RECORDER = r"""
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
        entry = {"function": name, "args": [bits(a) if isinstance(a, float) else a for a in args],
                 "keywords": sorted(keywords)}
        calls.append(entry)
        out = function(*args, **keywords)
        if name in ("calc_ut", "calc"):
            entry["result"] = [bits(float(out[0][0])), bits(float(out[0][3])), out[1]]
        elif name == "deltat_ex":
            entry["result"] = bits(float(out))
        return out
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
"""

#: ⭐ The survey's sequence, in one process. Its own reading helper called ``calc_ut(jd, body, base | want)``.
_REPLAY_CHILD = _RECORDER + r"""
swe.set_ephe_path(spec["path"])
swe.set_sid_mode(*spec["sidereal"])
TROP, SID, M, S = spec["trop"], spec["sid"], spec["m"], spec["s"]


def jd_ut_of(c):
    return swe.utc_to_jd(c[0], c[1], c[2], c[3], c[4], value(c[5]), spec["greg"])[1]


jd0 = jd_ut_of(spec["control"])
swe.calc_ut(jd0, spec["moon"], TROP | M)
swe.calc_ut(jd0, spec["moon"], TROP | S)
for idx, c in enumerate(spec["civil"]):
    jd = jd_ut_of(c)
    swe.get_ayanamsa_ex_ut(jd, M)
    swe.get_ayanamsa_ex_ut(jd, S)
    for b in spec["bodies"]:
        swe.calc_ut(jd, b, TROP | M)
        swe.calc_ut(jd, b, TROP | S)
        if idx % spec["every"] == 0:
            swe.calc_ut(jd, b, SID | M)
            swe.calc_ut(jd, b, SID | S)
    for b in (spec["sun"], spec["moon"]):
        swe.calc_ut(jd, b, SID | M)
        swe.calc_ut(jd, b, SID | S)
sys.stdout.write(json.dumps({"nonce": os.urandom(16).hex(), "fresh_interpreter": fresh, "calls": calls}))
"""

#: One row: the path, the sidereal mode, then per value given: set_tid_acc, deltat_ex, calc at UT + that offset.
_MATCH_CHILD = _RECORDER + r"""
swe.set_ephe_path(spec["path"])
swe.set_sid_mode(*spec["sidereal"])
ut = value(spec["jd_ut_bits"])
for t in spec["tidal"]:
    swe.set_tid_acc(value(t))
    offset = float(swe.deltat_ex(ut, spec["source_flag"]))
    swe.calc(ut + offset, spec["body"], spec["word"])
sys.stdout.write(json.dumps({"nonce": os.urandom(16).hex(), "fresh_interpreter": fresh, "calls": calls}))
"""


def _run(source: str, spec: Mapping[str, Any], *, work_dir: str, timeout: int) -> dict[str, Any]:
    proc = subprocess.run([sys.executable, "-I", "-c", source], input=json.dumps(dict(spec)), cwd=work_dir,
                          env=swiss.child_environment(), capture_output=True, text=True, timeout=timeout,
                          check=False)
    if proc.returncode != 0:
        raise Refusal(f"a child failed ({proc.returncode}): {proc.stderr.strip()[-300:]}")
    result = json.loads(proc.stdout)
    if not result["fresh_interpreter"]:
        raise Refusal("a child had the library loaded before it was asked")
    return result


def _call(function: str, *args: Any) -> dict[str, Any]:
    return {"function": function, "args": [bits(a) if isinstance(a, float) else a for a in args], "keywords": []}


def _strip(calls: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    return [{k: c[k] for k in ("function", "args", "keywords")} for c in calls]


def _civil(t: dt.datetime) -> list[Any]:
    return [t.year, t.month, t.day, t.hour, t.minute, bits(float(t.second + t.microsecond / 1e6))]


def replay_spec(grid: list[dt.datetime], path: str) -> dict[str, Any]:
    return {"path": path, "sidereal": ut_rule.SIDEREAL_CALL, "trop": TROP, "sid": SID, "m": M, "s": S,
            "greg": swe.GREG_CAL, "control": _civil(CONTROL_INSTANT), "civil": [_civil(t) for t in grid],
            "bodies": [b for b, _n in BODIES], "every": SIDEREAL_EVERY, "sun": swe.SUN, "moon": swe.MOON}


def declared_replay(spec: Mapping[str, Any], control_jd_bits: str, jd_ut_bits: list[str]
                    ) -> tuple[list[dict[str, Any]], list[tuple[int, str, int] | None]]:
    """The survey's sequence, built here from its script's loop; beside each call, (index, body, request) for a
    tropical reading, else None."""
    calls = [_call("set_ephe_path", spec["path"]), _call("set_sid_mode", *spec["sidereal"])]
    tags: list[tuple[int, str, int] | None] = [None, None]

    def add(call: dict[str, Any], tag: tuple[int, str, int] | None = None) -> None:
        calls.append(call)
        tags.append(tag)

    c0 = spec["control"]
    add({"function": "utc_to_jd", "args": [*c0, spec["greg"]], "keywords": []})
    add({"function": "calc_ut", "args": [control_jd_bits, spec["moon"], TROP | M], "keywords": []})
    add({"function": "calc_ut", "args": [control_jd_bits, spec["moon"], TROP | S], "keywords": []})
    for idx, (c, jd) in enumerate(zip(spec["civil"], jd_ut_bits)):
        add({"function": "utc_to_jd", "args": [*c, spec["greg"]], "keywords": []})
        add({"function": "get_ayanamsa_ex_ut", "args": [jd, M], "keywords": []})
        add({"function": "get_ayanamsa_ex_ut", "args": [jd, S], "keywords": []})
        for b, name in BODIES:
            add({"function": "calc_ut", "args": [jd, b, TROP | M], "keywords": []}, (idx, name, M))
            add({"function": "calc_ut", "args": [jd, b, TROP | S], "keywords": []}, (idx, name, S))
            if idx % SIDEREAL_EVERY == 0:
                add({"function": "calc_ut", "args": [jd, b, SID | M], "keywords": []})
                add({"function": "calc_ut", "args": [jd, b, SID | S], "keywords": []})
        for b in (swe.SUN, swe.MOON):
            add({"function": "calc_ut", "args": [jd, b, SID | M], "keywords": []})
            add({"function": "calc_ut", "args": [jd, b, SID | S], "keywords": []})
    return calls, tags


def held_replay(result: Mapping[str, Any], declared: list[dict[str, Any]],
                tags: list[tuple[int, str, int] | None]) -> dict[tuple[int, str, int], dict[str, Any]]:
    """⛔ The recorded sequence must be the declared one; every source as requested; every tropical word exact."""
    recorded = result["calls"]
    if len(recorded) != len(declared):
        raise Refusal(f"the replay made {len(recorded)} calls, the survey's sequence {len(declared)}")
    stripped = _strip(recorded)
    for k, (got, want) in enumerate(zip(stripped, declared)):
        if got != want:
            raise Refusal(f"the replay's call {k} was {got}, the survey's sequence {want}")
    out: dict[tuple[int, str, int], dict[str, Any]] = {}
    for k, (call, tag) in enumerate(zip(recorded, tags)):
        if call["function"] != "calc_ut":
            continue
        word = call["args"][2]
        lon, speed, returned = call["result"]
        where = f"replay call {k}" + (f" ({tag[1]} at c{tag[0]:05d})" if tag else "")
        if (returned & swiss.SOURCE_MASK) != (word & swiss.SOURCE_MASK):
            raise swiss.EphemerisSubstitution(f"{where}: requested {swiss.source_name(word)}, answered by "
                                              f"{swiss.source_name(returned)}")
        if tag is not None:
            ut_rule.assert_word(word, returned, label="calc_ut", where=where)
            out[tag] = {"lon_bits": lon, "speed_bits": speed, "returned": returned, "word": word}
    return out


def match_spec(path: str, jd_ut_bits: str, body: int, word: int, tidal: list[float]) -> dict[str, Any]:
    return {"path": path, "sidereal": ut_rule.SIDEREAL_CALL, "jd_ut_bits": jd_ut_bits, "body": body, "word": word,
            "source_flag": word & swiss.SOURCE_MASK, "tidal": [bits(t) for t in tidal]}


def run_match_child(spec: Mapping[str, Any], *, work_dir: str, source: str | None = None) -> list[dict[str, str]]:
    """Per value given: the offset and calc's (longitude, speed) bits at UT + offset. ⛔ Calls held."""
    result = _run(source or _MATCH_CHILD, spec, work_dir=work_dir, timeout=swiss.CHILD_TIMEOUT_SECONDS)
    calls = result["calls"]
    declared = [_call("set_ephe_path", spec["path"]), _call("set_sid_mode", *spec["sidereal"])]
    out = []
    for k, t in enumerate(spec["tidal"]):
        base = 2 + 3 * k
        offset = calls[base + 1].get("result") if len(calls) > base + 1 else None
        if offset is None:
            raise Refusal(f"a match child's calls were {[c['function'] for c in calls]}")
        tt = bits(value_of_bits(spec["jd_ut_bits"]) + value_of_bits(offset))
        declared += [{"function": "set_tid_acc", "args": [t], "keywords": []},
                     {"function": "deltat_ex", "args": [spec["jd_ut_bits"], spec["source_flag"]], "keywords": []},
                     {"function": "calc", "args": [tt, spec["body"], spec["word"]], "keywords": []}]
        lon, speed, returned = calls[base + 2]["result"]
        ut_rule.assert_word(spec["word"], returned, label="calc at UT + offset", where=f"match {spec['body']}")
        out.append({"tidal_bits": t, "delta_t_days_bits": offset, "jd_tt_bits": tt, "lon_bits": lon,
                    "speed_bits": speed})
    if _strip(calls) != declared:
        raise Refusal(f"a match child's calls were {[c['function'] for c in calls]}, not its row's")
    for r in out:
        r["nonce"] = result["nonce"]
    return out


def matched(target: Mapping[str, str], results: list[Mapping[str, str]], tidal: list[float]) -> list[float]:
    """The values given whose reading has the target's longitude and speed bits."""
    return [t for t, r in zip(tidal, results)
            if (r["lon_bits"], r["speed_bits"]) == (target["lon_bits"], target["speed_bits"])]


# ======================================================================================
# The lone readings, by digest
# ======================================================================================


def lone_readings(path: Path, expected_sha256: str) -> tuple[dict, dict]:
    """(configuration, index, body) → the lone reading's bits; (configuration, index) → its offset alone."""
    ut_rule.held(path, expected_sha256, "the lone readings")
    wanted = {f"ut_{c}" for c in FRESH_CONFIG.values()}
    readings, offsets = {}, {}
    for row in ut_rule.json_lines(path):
        if row.get("record") != "row":
            continue
        section = row["section"]
        if section.startswith("offset_"):
            offsets[(section[len("offset_"):], row["index"])] = row["delta_t_days_bits"]
        elif section in wanted:
            ut_rule.assert_word(row["requested_word"], row["returned_word"], label="calc_ut",
                                where=f"{section}/{row['epoch_id']}/{row['body']}")
            readings[(section[len("ut_"):], row["index"], row["body"])] = {
                "lon_bits": row["values_bits"][0], "speed_bits": row["values_bits"][3],
                "jd_ut_bits": row["jd_ut_bits"]}
    return readings, offsets


# ======================================================================================
# The run
# ======================================================================================


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--ephe-path", required=True, type=Path)
    for name in ("survey-report", "tt-rows", "readings", "printed"):
        parser.add_argument(f"--{name}", required=True, type=Path)
        parser.add_argument(f"--{name}-sha256", required=True)
    parser.add_argument("--tidal", required=True, type=float, action="append",
                        help="a value handed to set_tid_acc in the match children (repeat)")
    parser.add_argument("--budget-row", required=True, help="⚠ a placeholder name; the consumer labels its rows")
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--workers", type=int, default=6)
    args = parser.parse_args(argv)

    generator = generator_for(HERE / Path(SCRIPT).name)
    print(describe_reserved_names())
    if (args.out / OUT_PATH).exists():
        raise Refusal(f"{args.out / OUT_PATH} exists; a record is never overwritten")
    grid = grid_rule.cutover_grid()
    reproduced = grid_rule.reproduce(args.survey_report, args.survey_report_sha256, grid)
    arguments = ut_rule.time_arguments(args.tt_rows, args.tt_rows_sha256, grid)
    report = ut_rule.survey_report_figures(args.survey_report, args.survey_report_sha256)
    printed = ut_rule.printed_figures(args.printed, args.printed_sha256)
    lone, offsets = lone_readings(args.readings, args.readings_sha256)
    ephe_identity = swiss.ephe_set_identity(args.ephe_path, swiss.verify_ephe_set(args.ephe_path))
    path = str(args.ephe_path.resolve())
    tidal = list(args.tidal)

    with tempfile.TemporaryDirectory() as work:
        control = grid_rule.run_conversion_child(grid_rule.conversion_spec(CONTROL_INSTANT, path), work_dir=work)
        spec = replay_spec(grid, path)
        declared, tags = declared_replay(spec, control["returned_bits"][1], [a["jd_ut_bits"] for a in arguments])
        print(f"grid {len(grid)} reproduced; replaying {len(declared)} calls in one child", flush=True)
        replay = held_replay(_run(_REPLAY_CHILD, spec, work_dir=work, timeout=3600), declared, tags)
        print(f"replay held: {len(declared)} calls exactly the survey's; {len(replay)} tropical readings", flush=True)

        # --- each replay reading beside the lone one --------------------------------------------------------
        rows, to_match = [], []
        for (idx, body, flag), r in sorted(replay.items(), key=lambda kv: (kv[0][0], kv[0][2], kv[0][1])):
            fresh = lone[(FRESH_CONFIG[flag], idx, body)]
            if fresh["jd_ut_bits"] != arguments[idx]["jd_ut_bits"]:
                raise Refusal(f"{body} at {idx}: the lone reading's UT is not the TT emission's")
            same = (r["lon_bits"], r["speed_bits"]) == (fresh["lon_bits"], fresh["speed_bits"])
            rows.append({"section": "one_process", "epoch_id": arguments[idx]["epoch_id"], "index": idx,
                         "body": body, "request": SIDE[flag], "requested_word": r["word"],
                         "returned_word": r["returned"], "longitude": value_of_bits(r["lon_bits"]),
                         "longitude_bits": r["lon_bits"], "speed": value_of_bits(r["speed_bits"]),
                         "speed_bits": r["speed_bits"], "equals_lone_reading": same})
            if not same:
                to_match.append(("one_process", idx, body, flag, r))
        n = len(grid)
        differ = [i for i in range(n) if offsets[(FRESH_CONFIG[S], i)] != offsets[(FRESH_CONFIG[M], i)]]
        control_idx = sorted(set(grid_rule.probe_indices(n)) & set(differ))
        for idx in control_idx:
            for flag in (M, S):
                for _b, body in BODIES:
                    to_match.append(("lone_control", idx, body, flag, lone[(FRESH_CONFIG[flag], idx, body)]))
        body_number = {name: b for b, name in BODIES}
        specs = [match_spec(path, arguments[idx]["jd_ut_bits"], body_number[body], TROP | flag, tidal)
                 for _t, idx, body, flag, _r in to_match]
        print(f"matching {len(specs)} rows against {tidal} in fresh children", flush=True)
        with ThreadPoolExecutor(max_workers=args.workers) as pool:
            results = list(pool.map(lambda s: run_match_child(s, work_dir=work), specs))
        grid_rule.verify_empty(Path(work), "after the last reading (the work directory)")

    nonces = [res[0]["nonce"] for res in results if res]
    if len(set(nonces)) != len(nonces):
        raise Refusal("two match results came back from one child")
    for res in results:
        for x in res:
            x.pop("nonce")
    classes: Counter = Counter()
    for (target, idx, body, flag, r), res in zip(to_match, results):
        hit = matched(r, res, tidal)
        classes[(target, SIDE[flag], json.dumps(hit))] += 1
        rows.append({"section": "tidal_match", "target": target, "epoch_id": arguments[idx]["epoch_id"],
                     "index": idx, "body": body, "request": SIDE[flag],
                     "target_longitude": value_of_bits(r["lon_bits"]), "target_longitude_bits": r["lon_bits"],
                     "target_speed": value_of_bits(r["speed_bits"]), "target_speed_bits": r["speed_bits"],
                     "readings": [{"tidal": value_of_bits(x["tidal_bits"]), **x,
                                   "delta_t_days": value_of_bits(x["delta_t_days_bits"]),
                                   "jd_tt": value_of_bits(x["jd_tt_bits"]), "lon": value_of_bits(x["lon_bits"]),
                                   "speed": value_of_bits(x["speed_bits"])} for x in res],
                     "matching_tidal_values": hit})

    # --- the survey's statistics, recomputed from the replay ------------------------------------------------
    reproduction = []
    for _b, body in BODIES:
        diffs = [ut_rule.wrap180(value_of_bits(replay[(i, body, S)]["lon_bits"])
                                 - value_of_bits(replay[(i, body, M)]["lon_bits"])) * ut_rule.ARCSEC for i in range(n)]
        got = ut_rule.stats(diffs)
        figs = printed["figures"][body]
        reproduction.append({
            "section": "reproduction", "body": body, "unit": "arcsecond", "recomputed": got,
            "recomputed_bits": {k: bits(v) for k, v in got.items()}, "printed": dict(zip(ut_rule.STATISTICS, figs)),
            "recomputed_to_printed_places": {s: ut_rule.to_printed(got[s], p) for s, p in zip(ut_rule.STATISTICS, figs)},
            "equals_printed": all(ut_rule.to_printed(got[s], p) == p for s, p in zip(ut_rule.STATISTICS, figs)),
            "report": report[body],
            "equals_report_bit_for_bit": all(got[s] == report[body][s] for s in ut_rule.STATISTICS)})
    rows += reproduction
    sections = ["one_process", "tidal_match", "reproduction"]
    class_rows = [{"target": t, "request": side, "matching_tidal_values": json.loads(h), "rows": c}
                  for (t, side, h), c in sorted(classes.items())]
    equal_counts = {SIDE[f]: {"compared": sum(1 for r in rows if r["section"] == "one_process"
                                              and r["request"] == SIDE[f]),
                              "identical": sum(1 for r in rows if r["section"] == "one_process"
                                               and r["request"] == SIDE[f] and r["equals_lone_reading"])}
                    for f in (M, S)}
    header = Header(
        fixture_kind="numeric_pin",
        reference="R3",
        generator=generator,
        generated=today(),
        title="An earlier cutover survey's call sequence replayed in one process, each reading matched",
        oracle={
            "implementation": "Swiss Ephemeris", "library_version": swe.version,
            "called_via": {"binding": "pyswisseph", "version": BINDING_VERSION},
            "reading": ("⛔ the replay is one fresh child interpreter (-I) making the survey's whole sequence; every "
                        "call it made into the library was recorded inside it and had to be exactly the sequence "
                        "built here from the survey's script, argument for argument. Each match row is one fresh "
                        "child: the path, the sidereal mode, then per value given set_tid_acc, deltat_ex, calc at "
                        "UT + offset, calls held. ⚠ Honest error, not forgery"),
            "data_files": ephe_identity,
            "inputs": {"tt_emission_sha256": args.tt_rows_sha256, "lone_readings_sha256": args.readings_sha256,
                       "survey_report_sha256": args.survey_report_sha256, "printed_sha256": args.printed_sha256,
                       "printed_source": printed.get("source")},
            "host": host_record(),
            "licence": "the library is AGPL-3.0; it is called here, never redistributed by this repository",
        },
        request={
            "grid": {"rule": grid_rule.GRID_RULE, **reproduced, "count": n},
            "sequence": "set_ephe_path; set_sid_mode; control: utc_to_jd, calc_ut Moon (analytical, data file); per "
                        "instant: utc_to_jd; get_ayanamsa_ex_ut (analytical, data file); per body calc_ut "
                        "tropical (analytical, data file) and every 20th instant sidereal (the same); then "
                        "sidereal Sun and Moon (analytical, data file each)",
            "control_instant": CONTROL_INSTANT.isoformat(),
            "words": {"tropical": TROP, "sidereal": SID, "analytical": M, "data_file": S},
            "lone_beside": {SIDE[f]: c for f, c in FRESH_CONFIG.items()},
            "tidal_values": tidal,
            "lone_control": {"indices": control_idx, "rule": "the probe's indices (round(k (n - 1) / 49)) at "
                                                             "which the two lone offsets differ"},
            "regenerate": f"{SCRIPT} --ephe-path <pinned files> --survey-report <r> --survey-report-sha256 <hex> "
                          "--tt-rows <TT emission> --tt-rows-sha256 <hex> --readings <lone readings> "
                          "--readings-sha256 <hex> --printed <figures> --printed-sha256 <hex> --tidal <v> ... "
                          "--budget-row <row> --out <dir>",
        },
        classification={s: {"class": "reference_only"} for s in sections},
        budget_row=args.budget_row,
        row_schema={
            "section": " | ".join(sections),
            "one_process": "each tropical reading of the replay, beside the same call read alone",
            "longitude": "⚠ display; `longitude_bits` is the value", "speed": "⚠ display; `speed_bits` is the value",
            "tidal_match": "per row: per value given, the offset and calc's bits at UT + offset; the values whose "
                           "bits are the target's",
            "reproduction": "the survey's statistics from the replay, the printed figures, the report's",
        },
        summary={"calls_replayed": len(declared), "one_process_equals_lone": equal_counts,
                 "tidal_match_classes": class_rows,
                 "reproduces_printed": {r["body"]: r["equals_printed"] for r in reproduction},
                 "equals_report_to_the_bit": {r["body"]: r["equals_report_bit_for_bit"] for r in reproduction},
                 "host": host_record()},
        notes=["⛔ Recorder, never explainer.", "⛔ reference_only, with no band."],
    )
    write_jsonl(args.out / OUT_PATH, header, rows, declared_sections=sections)
    digest = hashlib.sha256((args.out / OUT_PATH).read_bytes()).hexdigest()
    print(f"one process equals lone: {json.dumps(equal_counts)}")
    for c in class_rows:
        print(f"  match {c['target']:<13} {c['request']:<10} {c['matching_tidal_values']}: {c['rows']}")
    for r in reproduction:
        print(f"  {r['body']:<10} {r['recomputed_to_printed_places']} printed {r['printed']} "
              f"printed={'yes' if r['equals_printed'] else 'NO'} report-bits={'yes' if r['equals_report_bit_for_bit'] else 'no'}")
    print(f"wrote -> {args.out / OUT_PATH} (sha256 {digest})")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (Refusal, swiss.ReadingRefused, swiss.SurveyRefusal, swiss.EphemerisSubstitution) as exc:
        print(f"REFUSED: {exc}", file=sys.stderr)
        raise SystemExit(2)
