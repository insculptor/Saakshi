"""A second pair of eyes on what ``generators/sidereal_time_evidence.py`` wrote: forms, pairings, controls, planted faults.

⭐ It imports nothing of the generator and forms every key, order and expected call itself, from the plan files and the
rules as they were stated. ⛔ It gives no verdict on any library: it says whether the files hold what they must, whether
each control stands, and whether each planted mistake is found by the control meant for it.

Usage: python tests/sidereal_time_checker.py OUT PLANS SECTION_END_BITS
"""

from __future__ import annotations

import hashlib
import json
import math
import struct
import sys
from pathlib import Path
from typing import Any

FIRST, SECOND = "2.10.03", "2.10.04"
FIVE = {"s000", "s253", "s506", "d19000601_0000", "d21000601_2330"}
GRID, RECORDS = "fixtures/grid/conventions", "fixtures/provenance/conventions"
MODEL = "fixtures/grid/astronomy/r7-apparent-sidereal-time.jsonl"
FUNCTIONS = {"close", "set_ephe_path", "sidtime", "get_tid_acc", "calc_ut"}
STATES = ("leap_second_table", "sidereal_mode", "tidal_acceleration", "user_defined_delta_t")
OPEN = {"absent": [["close"], ["set_ephe_path", "empty"]], "present": [["close"], ["set_ephe_path", "pinned"]]}
J2000 = "4142b42c80000000"


def number(pattern: str) -> float:
    return struct.unpack(">d", bytes.fromhex(pattern))[0]


def pattern(value: float) -> str:
    return struct.pack(">d", value).hex()


def _pairs(items: list[tuple[str, Any]]) -> dict[str, Any]:
    if len({k for k, _ in items}) != len(items):
        raise ValueError("one member twice")
    return dict(items)


def load(path: Path) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    lines = [json.loads(x, object_pairs_hook=_pairs) for x in path.read_text(encoding="utf-8").splitlines()]
    return lines[0], lines[1:]


def plan_of(path: Path) -> list[dict[str, Any]]:
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        row = json.loads(line)
        ut1, tt = (sum(map(number, row[k])) for k in ("ut1_parts_bits", "tt_parts_bits"))
        assert pattern(ut1) == row["jd_ut1_bits"]
        out.append({**row, "tt": pattern(tt), "ut1": ut1})
    return out


def configuration(header: dict[str, Any]) -> str:
    oracle = header["oracle"]
    called = oracle["called_via"]
    text = ["configuration|1", "entry_point|sidtime", "requested|no_flag_accepted",
            f"library|{oracle['library_version']}|{called['binding']}|{called['version']}", "path|explicit",
            *(f"state|{s}|reset" for s in STATES)]
    return hashlib.sha256("".join(t + "\n" for t in text).encode()).hexdigest()


def key(jd_bits: str, header: dict[str, Any]) -> str:
    text = (f"sidereal_time_by_ut1|greenwich_apparent|{jd_bits}|-|ut1|apparent|{configuration(header)}|"
            f"{header['oracle']['library_version']}")
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def joined(header: dict[str, Any], rows: list[dict[str, Any]], found: list[str]) -> dict[str, list[Any]]:
    """The processes of one file or one run, each with its opening in front."""
    parts: dict[str, dict[int, Any]] = {}
    for r in rows:
        if set(r) != {"record", "process", "program", "part", "pre", "calls"} or r["program"] != "first":
            found.append(f"form: a process row of {r.get('process')}")
        if r["part"] in parts.setdefault(r["process"], {}) or len(r["calls"]) > 4096:
            found.append(f"form: part {r['part']} of {r['process']}")
        parts[r["process"]][r["part"]] = (header["prologues"][r["pre"]] if r["part"] == 1 else []) + r["calls"]
    out = {}
    for name, mine in parts.items():
        if sorted(mine) != list(range(1, len(mine) + 1)):
            found.append(f"form: a part of {name} is missing")
        out[name] = [c for n in sorted(mine) for c in mine[n]]
    return out


def readings(calls: list[Any]) -> list[tuple[Any, dict[str, Any]]]:
    return [(c, c[-1]) for c in calls if isinstance(c[-1], dict) and "c" in c[-1]]


def kind(calls: list[Any]) -> str:
    """What a process is, from its readings alone, never from its name."""
    names = {(r["c"], r["f"]) for _c, r in readings(calls)}
    if names == {("K4w", "present"), ("K4", "present")}:
        return "K4"
    return next(iter(names))[0] if len(names) == 1 else f"mixed {sorted(names)}"


def expected(what: str, calls: list[Any], plan: list[dict[str, Any]], keys: dict[str, str]) -> list[Any]:
    """The process as it had to be made, each value left as ``None``."""
    def read(control: str, p: dict[str, Any], f: str = "absent", at: str = "jd_ut1_bits") -> list[Any]:
        return ["sidtime", p[at], {"c": control, "f": f, "row": keys[p["id"]], "out": None}]

    def moon(f: str) -> list[Any]:
        return ["calc_ut", J2000, 1, {"absent": 4, "present": 2}[f],
                {"c": "K4w", "f": f, "row": "subject:greenwich_apparent", "ret": None, "out": None}]
    tidal = ["get_tid_acc", {"out": None}]
    o, p_ = OPEN["absent"], OPEN["present"]
    if what == "judged":
        return o + [c for p in plan for c in (read("judged", p), tidal)]
    if what == "K4":
        return p_ + [tidal, moon("present"), *p_, tidal] + [c for p in plan for c in (read("K4", p, "present"), tidal)]
    if what == "K4w":
        return o + [tidal, moon("absent"), tidal]
    if what == "K6x":
        return o + [read("K6x", p, at="tt") for p in plan if p["id"] in FIVE]
    by_key = {keys[p["id"]]: p for p in plan}
    if what in ("K3p", "K3f"):
        return o + [read(what, by_key.get(r["row"], plan[0])) for _c, r in readings(calls)]
    return []


def blank(call: Any) -> Any:
    if isinstance(call[-1], dict):
        return [*call[:-1], {k: None if k in ("out", "ret") else v for k, v in call[-1].items()}]
    return call


def circular(a: float, b: float) -> float:
    d = abs(a - b) % 360.0
    return min(d, 360.0 - d)


def judge(rows: list[dict[str, Any]], processes: dict[str, list[Any]], plan: list[dict[str, Any]], header: dict[str, Any],
          end: float | None) -> list[str]:
    """Everything found wrong with one version's rows and calls, each line led by the control that found it."""
    found: list[str] = []
    keys = {p["id"]: key(p["jd_ut1_bits"], header) for p in plan}
    # The rows against the plan.
    if [r["epoch_id"] for r in rows] != [p["id"] for p in plan]:
        found.append("rows: missing, doubled, unexpected or out of order")
        return found
    for r, p in zip(rows, plan):
        inside = end is None or p["ut1"] < end
        want = {"record": "row", "section": "sidereal_time" if inside else "sidereal_time_beyond", "epoch_id": p["id"],
                "instant": {"scale": "ut1", "jd_bits": p["jd_ut1_bits"]}, "unit": "hour", "values_bits": r["values_bits"],
                "state_read_back": {"state": "tidal_acceleration", "value_bits": r["state_read_back"]["value_bits"]},
                "source_assertion": {"kind": "none", "reason": "sidereal_time_by_ut1"}}
        if r != want or len(r["values_bits"]) != 1 or not 0.0 <= number(r["values_bits"][0]) < 24.0:
            found.append(f"rows: {p['id']} is not of its form")
    value = {keys[r["epoch_id"]]: r["values_bits"][0] for r in rows}
    # The replay: each process is the one that its control asks for.
    kinds: dict[str, list[list[Any]]] = {}
    for name, calls in processes.items():
        what = kind(calls)
        kinds.setdefault(what, []).append(calls)
        want = expected(what, calls, plan, keys)
        if {c[0] for c in calls} - FUNCTIONS or [blank(c) for c in calls] != want:
            at = next((n for n, (a, b) in enumerate(zip(map(blank, calls), want)) if a != b), min(len(calls), len(want)))
            found.append(f"replay {what}: {name} departs at call {at}")
    counts = {"judged": 1, "K3p": 1, "K3f": len(plan), "K4": 1, "K4w": 1, "K6x": 1}
    if {k: len(v) for k, v in kinds.items()} != counts:
        found.append(f"form: the processes are {({k: len(v) for k, v in kinds.items()})}")
        return found
    order = [keys[p["id"]] for p in plan]
    for what in ("K3p", "K3f"):
        got = [r["row"] for calls in kinds[what] for _c, r in readings(calls)]
        if sorted(got) != sorted(order):
            found.append(f"replay {what}: not every pair once")
        elif what == "K3p" and any(order.index(b) == order.index(a) + 1 for a, b in zip(got, got[1:])):
            found.append("replay K3p: a pair directly after the one it follows in the plan")
    # The values.
    judged = kinds["judged"][0]
    for (call, r), back in zip(readings(judged), [c for c in judged if c[0] == "get_tid_acc"]):
        row = next((x for x in rows if keys[x["epoch_id"]] == r["row"]), None)
        if row is None or row["values_bits"] != [r["out"]]:
            found.append(f"row is not its call's out: {r['row']}")
        elif row["state_read_back"]["value_bits"] != back[-1]["out"]:
            found.append(f"K8: a row's read-back is not the one after its call: {r['row']}")
    if len({c[-1]["out"] for c in judged if c[0] == "get_tid_acc"}) != 1:
        found.append("K8: the read-backs of the judged process are not one value")
    for what in ("K3p", "K3f", "K4"):
        for calls in kinds[what]:
            for _c, r in readings(calls):
                if r["c"] == what and r["out"] != value.get(r["row"]):
                    found.append(f"{what}: another value at {r['row']}")
    if len({c[-1]["out"] for c in kinds["K4"][0] if c[0] == "get_tid_acc"}) != 1:
        found.append("K4: the read-backs are not one value")
    moons = [r for what in ("K4w", "K4") for _c, r in readings(kinds[what][0]) if r["c"] == "K4w"]
    if [m["ret"] & 7 for m in moons] != [4, 2] or moons[0]["out"] == moons[1]["out"]:
        found.append("K4w: not two sources and two values")
    for _c, r in readings(kinds["K6x"][0]):
        if not 0.2 <= circular(number(r["out"]) * 15.0, number(value.get(r["row"], "0" * 16)) * 15.0) <= 0.4:
            found.append(f"K6x: the difference at {r['row']}")
    return found


def as_planned(processes: dict[str, list[Any]], plan: list[dict[str, Any]], header: dict[str, Any], run: str) -> Any:
    """⭐ The same run as a record that lies about its calls would have it: what was planned, with what came back."""
    out = json.loads(json.dumps(processes))  # ⚠ no two processes may share an opening here
    by_key = {key(p["jd_ut1_bits"], header): p["jd_ut1_bits"] for p in plan}
    for calls in out.values():
        for c in calls:
            if run == "tt_for_ut1" and kind(calls) == "judged" and c[0] == "sidtime":
                c[1] = by_key[c[-1]["row"]]
            if run == "condition_never_changed" and kind(calls) == "K4" and c[0] == "set_ephe_path":
                c[1] = "pinned"
    return out


def check_faults(header: dict[str, Any], rows: list[dict[str, Any]], plan: list[dict[str, Any]], end: float) -> list[str]:
    found: list[str] = []
    five = [p for p in plan if p["id"] in FIVE]
    runs: dict[str, tuple[list[Any], list[Any]]] = {}
    for r in rows:
        r = dict(r)
        judged, calls = runs.setdefault(r.pop("run"), ([], []))
        if "process" in r:
            calls.append(r)
        elif r.pop("subject", None) == "greenwich_apparent":
            judged.append(r)
        else:
            found.append("faults: a row without its subject")
    must = {"clean": None, "tt_for_ut1": ("replay judged", "K6x"), "pairs_exchanged": ("row is not its call's out", None),
            "condition_never_changed": ("replay K4:", "K4w")}
    if set(runs) != set(must):
        return [*found, f"faults: the runs are {sorted(runs)}"]
    for run, (judged, calls) in runs.items():
        processes = joined(header, calls, found)
        seen = judge(judged, processes, five, header, end)
        if must[run] is None:
            found += [f"faults: clean has a finding: {s}" for s in seen]
            continue
        by_call, by_value = must[run]
        if not any(s.startswith(by_call) for s in seen):
            found.append(f"faults: {run} is not found by {by_call}: {seen}")
        if by_value:
            lying = judge(judged, as_planned(processes, five, header, run), five, header, end)
            if not any(s.startswith(by_value) for s in lying) or any(s.startswith("replay") for s in lying):
                found.append(f"faults: {run}, written as planned, is not found by {by_value}: {lying}")
    return found


def check_head(header: dict[str, Any], version: str, host: dict[str, Any]) -> list[str]:
    oracle, found = header["oracle"], []
    called = oracle["called_via"]
    if (header["reference"], oracle["library_version"], oracle["host"]) != ("R3", version, host):
        found.append(f"head: the reference, the version or the host of {header['title']}")
    if version == SECOND:
        build = called.get("build", {})
        if set(called) != {"binding", "version", "build"} or called["binding"] != "ctypes" or set(build) != {
                "archive_sha256", "library_sha256", "compiler", "target", "commands"} or (
                called["version"] != build["library_sha256"]):
            found.append("head: the second version's route")
    elif called.keys() != {"binding", "version"} or called["binding"] != "pyswisseph":
        found.append("head: the first version's route")
    return found


def check_section(header: dict[str, Any], version: str) -> list[str]:
    names = ["sidereal_time", "sidereal_time_beyond"] if version == FIRST else ["sidereal_time"]
    compared = {"class": "tolerance", "band": 0.0, "unit": "degree"} if version == FIRST else {"class": "reference_only"}
    classes = dict(zip(names, [compared, {"class": "reference_only"}]))
    basis = header["oracle"]["ephemeris_basis"]
    want = {"claimed_class": "sidereal_time_by_ut1", "subject": "greenwich_apparent", "generation": "warm_in_row_order",
            "entry_point": "sidtime", "requested": "no_flag_accepted", "returned": "not_reported",
            "configuration": {"ephemeris_path": {"set": "explicit", "resolved_contents": [],
                                                 "directory_contents_verified": True},
                              "library_state": {s: {"discipline": "reset"} for s in STATES}}}
    good = (header["fixture_kind"] == "numeric_pin" and header["classification"] == classes and header.get("budget_row")
            and basis["sections"] == {n: want for n in names} and basis["data_files"] == {"files": []}
            and (basis["library_version"], basis["called_via"]) == (version, header["oracle"]["called_via"]))
    return [] if good else [f"head: the section of {version}"]


def check_calls(header: dict[str, Any], form: str) -> list[str]:
    files = header["oracle"]["data_files"]["files"]
    openings = [json.dumps(p) for p in header["prologues"]]
    good = (header["fixture_kind"] == "provenance_record" and header["record_form"] == form and isinstance(header["seed"], int)
            and set(header["programs"]) == {"first"} and set(header["programs"]["first"]) == {"script", "commit"}
            and files and all(f["dataset"] and len(f["sha256"]) == 64 for f in files) and len(set(openings)) == len(openings))
    return [] if good else [f"head: {form}"]


def check_model(out: Path, plan: list[dict[str, Any]], charts: list[dict[str, Any]], digests: list[str]) -> list[str]:
    header, rows = load(out / MODEL)
    oracle, found = header["oracle"], []
    time = oracle["time_argument"]
    if not (header["reference"] == "R7" and header["fixture_kind"] == "numeric_pin" and header.get("budget_row")
            and list(header["classification"]) == ["apparent_sidereal_time"]
            and header["classification"]["apparent_sidereal_time"]["class"] == "tolerance"
            and header["classification"]["apparent_sidereal_time"]["unit"] == "radian"
            and header["section_units"] == {"apparent_sidereal_time": {"value": ["radian"]}}
            and oracle["implementation"] == "sofa" and oracle["routines"] == {"apparent_sidereal_time": "iauGst06a"}
            and set(time) == {"scales", "parts", "conversion", "instants"} and time["scales"] == ["UT1", "TT"]
            and (time["parts"], time["conversion"], time["instants"]["file_sha256"]) == (2, "none", digests[0])
            and time["instants"]["produced_by"] and oracle["release"] and oracle["distribution"]["sha256"]
            and oracle["licence"]["sha256"] and oracle["build"]["archive_sha256"] and "cflags" in oracle["build"]
            and [header["request"]["plan_sha256"], header["request"]["charts_sha256"]] == digests):
        found.append("model: the header")
    lines = [*plan, *charts]
    if [r["epoch_id"] for r in rows] != [p["id"] for p in lines]:
        return [*found, "model: rows missing, doubled, unexpected or out of order"]
    for r, p in zip(rows, lines):
        if set(r) != {"record", "section", "epoch_id", "ut1_parts", "ut1_parts_bits", "tt_parts", "tt_parts_bits", "value",
                      "value_bits", "unit"} or r["unit"] != "radian" or r["section"] != "apparent_sidereal_time" or not math.isfinite(r["value"][0]):
            found.append(f"model: {p['id']} is not of its form")
        if [r["ut1_parts_bits"], r["tt_parts_bits"]] != [p["ut1_parts_bits"], p["tt_parts_bits"]]:
            found.append(f"model: {p['id']} is wrongly paired")
        if any([pattern(x) for x in r[m]] != r[m + "_bits"] for m in ("ut1_parts", "tt_parts", "value")):
            found.append(f"model: {p['id']}: a decimal is not its bits")
    return found


def check(out: Path, plans: Path, end: float) -> list[str]:
    files = [plans / "sidereal-time-plan.v1.jsonl", plans / "sidereal-time-charts.v1.jsonl"]
    plan, charts = map(plan_of, files)
    found = check_model(out, plan, charts, [hashlib.sha256(f.read_bytes()).hexdigest() for f in files])
    host = load(out / GRID / f"sidereal-time-{FIRST}.jsonl")[0]["oracle"]["host"]
    names = {MODEL}
    for version in (FIRST, SECOND):
        section, controls = f"{GRID}/sidereal-time-{version}.jsonl", f"{RECORDS}/sidereal-time-controls-{version}.jsonl"
        names |= {section, controls}
        header, rows = load(out / section)
        head, calls = load(out / controls)
        found += check_head(header, version, host) + check_section(header, version)
        found += check_head(head, version, host) + check_calls(head, "sidereal_time_calls@1")
        found += [f"{version}: {f}" for f in
                  judge(rows, joined(head, calls, found), plan, header, end if version == FIRST else None)]
        if {c["row"] for r in calls for _x, c in readings(r["calls"])} != {
                "subject:greenwich_apparent", *(key(p["jd_ut1_bits"], header) for p in plan)}:
            found.append(f"{version}: the controls name other rows than the plan's")
    faults = f"{RECORDS}/sidereal-time-faults-{FIRST}.jsonl"
    header, rows = load(out / faults)
    found += check_head(header, FIRST, host) + check_calls(header, "sidereal_time_faults@1")
    found += check_faults(header, rows, plan, end)
    survey, states = f"{RECORDS}/sidereal-time-survey-{SECOND}.jsonl", f"{RECORDS}/library-state-{SECOND}.jsonl"
    header, rows = load(out / survey)
    found += check_head(header, SECOND, host)
    told = {r["entry_point"]: (r["accepts_ephemeris_flag"], r["reports_answering_ephemeris"], r["returns_ephemeris_flag"])
            for r in rows if r["finding"] == "flag_reporting"}
    # The words that the Moon is asked with, each read as the source it stands for, and what came back for it.
    words = [(r["entry_point"], r["requested"], r["ephemeris_requested"], r["nutation"], r["data_files"], r["jd_bits"],
              r["words_that_came_back"]) for r in rows if r["finding"] == "word_reading"]
    moons = {r["ret"] for x in load(out / f"{RECORDS}/sidereal-time-controls-{SECOND}.jsonl")[1]
             for _c, r in readings(x["calls"]) if r["c"] == "K4w"}
    if words != [("calc_ut", 2, "swiss_file", "default", "present", J2000, {"moon": 2}),
                 ("calc_ut", 4, "moshier", "default", "absent", J2000, {"moon": 4})] or moons != {2, 4}:
        found.append(f"survey: the words {words}")
    if len(rows) != 5 or told != {"sidtime": (False,) * 3, "calc_ut": (True,) * 3, "get_tid_acc": (False,) * 3}:
        found.append(f"survey: {told}")
    header, rows = load(out / states)
    found += check_head(header, SECOND, host)
    if sorted(r["state"] for r in rows) != sorted(STATES) or any(
            r["finding"] != "process_global_state" or not all(r[m] for m in ("set_by", "restored_by_close", "consequence"))
            for r in rows):
        found.append("states: not four, or not of their form")
    names |= {faults, survey, states}
    if {p.relative_to(out).as_posix() for p in out.rglob("*") if p.is_file()} != names:
        found.append("the files are not the eight")
    return found


if __name__ == "__main__":
    said = check(Path(sys.argv[1]), Path(sys.argv[2]), number(sys.argv[3]))
    print("\n".join(said) if said else "the eight files hold what they must; every planted fault is found")
    raise SystemExit(1 if said else 0)
