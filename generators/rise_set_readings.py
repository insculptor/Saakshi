"""Rising and setting as one library returns them, at a stated list of requests.

What is recorded, every argument and every value as bits: ``rise_trans`` at each line of a request file, whose digest is
given on the command line. A line states everything the call is handed: the path's state (an empty directory, the pinned
data files, or ``never_set``: no path is ever handed to the library), the start, the body, the event word, the site with its height, the flag word, and pressure and
temperature as numbers, or ``null``: then they are ⭐ **left out of the call**, which is recorded apart from two zeros.

⭐ **One reading, one process.** A fresh ``-I`` interpreter sets the path and asks for the event. Only after that it asks,
at the instant returned (or at the start, where no event is returned): ``deltat_ex`` under the same word, the body by
``calc_ut`` under the same word, whose returned flag names the ephemeris that answered *that* call (⚠ a witness, not a
statement by the rising call, which returns none), and the tidal constant. The process writes down each call as it is
made; a reading is admitted only if they are the declared ones. ⚠ With ``never_set`` the event is the process's only call
and nothing is asked after it.

⭐ **An event that does not happen is a reading**: the returned code and all ten doubles are recorded as they came. A raised
error is recorded by its text.

**The control**, *permuted*: one interpreter for each path state and flag word, every request of it in an order from a
stated seed, the rising call alone; each row says whether every returned bit is the reading's.

⛔ **No band, no class but** ``reference_only``, **no verdict.** ⛔ **Recorder, never explainer.** Nothing here says how the
library computes anything, or at which altitude an event stands.

Usage (a clean tree; the binding of ``requirements.txt``):
    python generators/rise_set_readings.py --requests FILE --requests-sha256 HEX --ephe-path DIR --out DIR [--workers N]
"""

from __future__ import annotations

import argparse
import json
import math
import random
import subprocess
import sys
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

HERE = Path(__file__).resolve().parent
sys.dont_write_bytecode = True
for _path in (HERE.parent / "src", HERE):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

import sidereal_time_sections as base  # noqa: E402
from sidereal_time_sections import Refusal, bits, sha256_file, value_of  # noqa: E402

from saakshi.fixture import Header, describe_reserved_names, patterned, redact_environment  # noqa: E402
from saakshi.provenance import generator_for, host_record, today  # noqa: E402

SCRIPT = "generators/rise_set_readings.py"
OUT_DIR = Path("rise-set-readings")
READINGS_PATH = OUT_DIR / "r3-rise-set.jsonl"
CONTROLS_PATH = OUT_DIR / "r3-rise-set-controls.jsonl"

NEVER_SET = "never_set"
PATH_STATES = ("empty_directory", "data_files", NEVER_SET)
BODIES = {"sun": 0, "moon": 1}
SOURCE_BITS = 1 | 2 | 4  # the three ephemeris bits of a flag word
REQUEST_KEYS = {"id", "sets", "path", "start_bits", "body", "event_word", "longitude", "latitude", "height",
                "pressure", "temperature", "flag_word"}
PERMUTATION_SEED = 20261223


# ======================================================================================
# The requests
# ======================================================================================


def read_requests(path: Path, expected_sha256: str) -> list[dict[str, Any]]:
    """⛔ The file named by its digest; every line whole, every id once, every number finite."""
    if sha256_file(path) != expected_sha256:
        raise Refusal("the request file is not the one named by the digest")
    out: list[dict[str, Any]] = []
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        r = json.loads(line)
        if set(r) != REQUEST_KEYS:
            raise Refusal(f"request {n}: its keys are {sorted(r)}")
        if r["path"] not in PATH_STATES or r["body"] not in BODIES:
            raise Refusal(f"request {n}: path {r['path']!r}, body {r['body']!r}")
        if any(type(r[k]) is not int for k in ("event_word", "flag_word")):
            raise Refusal(f"request {n}: a word that is not an integer")
        if (r["pressure"] is None) != (r["temperature"] is None):
            raise Refusal(f"request {n}: pressure and temperature are stated together or left out together")
        numbers = [value_of(r["start_bits"]), r["longitude"], r["latitude"], r["height"]]
        numbers += [] if r["pressure"] is None else [r["pressure"], r["temperature"]]
        if not all(type(x) is float and math.isfinite(x) for x in numbers):
            raise Refusal(f"request {n}: a number that is no finite double")
        out.append(r)
    if not out or len({r["id"] for r in out}) != len(out):
        raise Refusal("no request, or two with one id")
    return out


# ======================================================================================
# The child
# ======================================================================================

_CHILD = r"""
import json
import os
import struct
import sys

fresh = "swisseph" not in sys.modules
import swisseph as swe

spec = json.loads(sys.stdin.read())
calls = []


def enc(x):
    if isinstance(x, bool) or x is None:
        raise TypeError("an unencodable value")
    if isinstance(x, float):
        return {"bits": struct.pack(">d", x).hex()}
    if isinstance(x, int):
        return {"integer": x}
    if isinstance(x, str):
        return {"text": x}
    if isinstance(x, (tuple, list)):
        return {"sequence": [enc(i) for i in x]}
    raise TypeError("an unencodable value: " + type(x).__name__)


def number(b):
    return struct.unpack(">d", bytes.fromhex(b))[0]


def made(name, *args, **keywords):
    calls.append({"function": name, "args": [enc(a) for a in args],
                  "keywords": {k: enc(v) for k, v in sorted(keywords.items())}})
    return getattr(swe, name)(*args, **keywords)


def rising(r):
    air = {} if r["air"] is None else {"atpress": number(r["air"][0]), "attemp": number(r["air"][1])}
    try:
        code, times = made("rise_trans", number(r["start"]), r["body"], r["event_word"],
                           tuple(number(b) for b in r["site"]), flags=r["flag_word"], **air)
    except swe.Error as exc:
        return {"raised": str(exc)}
    return {"code": code, "times": [struct.pack(">d", t).hex() for t in times]}


if spec["path"] is not None:
    made("set_ephe_path", spec["path"])
answers = []
for r in spec["readings"]:
    a = rising(r)
    if spec["witness"]:
        at = number(a["times"][0]) if a.get("code") == 0 else number(r["start"])
        word = r["flag_word"]
        a["offset"] = enc(made("deltat_ex", at, word))
        position, returned = made("calc_ut", at, r["body"], word)
        a["position"], a["returned_flag"] = enc(position), returned
        a["tidal"] = enc(made("get_tid_acc"))
    answers.append(a)
sys.stdout.write(json.dumps({"nonce": os.urandom(16).hex(), "fresh_interpreter": fresh, "calls": calls,
                             "answers": answers, "version": swe.version}))
"""


def child_reading(r: Mapping[str, Any]) -> dict[str, Any]:
    return {"start": r["start_bits"], "body": BODIES[r["body"]], "event_word": r["event_word"],
            "site": [bits(r["longitude"]), bits(r["latitude"]), bits(r["height"])], "flag_word": r["flag_word"],
            "air": None if r["pressure"] is None else [bits(r["pressure"]), bits(r["temperature"])]}


def declared_calls(spec: Mapping[str, Any], answers: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """What the child must have written down, given where its events fell."""
    out = []
    if spec["path"] is not None:
        out.append({"function": "set_ephe_path", "args": [{"text": spec["path"]}], "keywords": {}})
    for r, a in zip(spec["readings"], answers, strict=True):
        words = {"flags": {"integer": r["flag_word"]}}
        if r["air"] is not None:
            words.update(atpress={"bits": r["air"][0]}, attemp={"bits": r["air"][1]})
        out.append({"function": "rise_trans", "keywords": dict(sorted(words.items())), "args": [
            {"bits": r["start"]}, {"integer": r["body"]}, {"integer": r["event_word"]},
            {"sequence": [{"bits": b} for b in r["site"]]}]})
        if spec["witness"]:
            at = {"bits": a["times"][0] if a.get("code") == 0 else r["start"]}
            word = {"integer": r["flag_word"]}
            out += [{"function": "deltat_ex", "args": [at, word], "keywords": {}},
                    {"function": "calc_ut", "args": [at, {"integer": r["body"]}, word], "keywords": {}},
                    {"function": "get_tid_acc", "args": [], "keywords": {}}]
    return out


def run_child(spec: Mapping[str, Any], work_dir: str) -> dict[str, Any]:
    done = subprocess.run([sys.executable, "-I", "-c", _CHILD], input=json.dumps(dict(spec)), cwd=work_dir,
                          env=base.child_environment(), capture_output=True, text=True, timeout=1800, check=False)
    if done.returncode != 0:
        raise Refusal(f"a reading child failed ({done.returncode}): {redact_environment(done.stderr.strip())[-400:]}")
    return json.loads(done.stdout)


class Readers:
    """Children several at once; ⛔ each admitted only if fresh, with a nonce of its own, the pinned version, and its
    calls the declared ones."""

    def __init__(self, work_dir: str, workers: int,
                 run: Callable[[Mapping[str, Any], str], dict[str, Any]] = run_child):
        if workers < 1:
            raise Refusal(f"{workers} children at once")
        self.work_dir, self.workers, self.run = work_dir, workers, run
        self.nonces: set[str] = set()
        self.lock = threading.Lock()

    def one(self, spec: Mapping[str, Any]) -> list[dict[str, Any]]:
        got = self.run(spec, self.work_dir)
        if got.get("fresh_interpreter") is not True:
            raise Refusal("a reading child had the library loaded before it was asked")
        if got.get("version") != base.LIBRARY_PIN:
            raise Refusal(f"a reading child's library reports {got.get('version')!r}, not {base.LIBRARY_PIN!r}")
        answers = got.get("answers")
        if not isinstance(answers, list) or len(answers) != len(spec["readings"]):
            raise Refusal("a reading child returned another number of answers than its readings")
        for a in answers:
            if "raised" not in a and (type(a.get("code")) is not int or len(a.get("times", [])) != 10
                                      or not all(math.isfinite(value_of(t)) for t in a["times"])):
                raise Refusal(f"a reading is no code with ten finite doubles: {a}")
        if got.get("calls") != declared_calls(spec, answers):
            raise Refusal("a reading child's calls are not the declared ones")
        with self.lock:
            if got.get("nonce") in self.nonces:
                raise Refusal("two readings came back from one child")
            self.nonces.add(got["nonce"])
        return answers

    def take(self, specs: Sequence[Mapping[str, Any]]) -> list[list[dict[str, Any]]]:
        with ThreadPoolExecutor(self.workers) as pool:
            return list(pool.map(self.one, specs))


# ======================================================================================
# Measuring, and the rows
# ======================================================================================


def permutation(n: int) -> list[int]:
    order = list(range(n))
    random.Random(PERMUTATION_SEED).shuffle(order)
    return order


def event_of(answer: Mapping[str, Any]) -> dict[str, Any]:
    return {k: answer[k] for k in ("raised", "code", "times") if k in answer}


def measure(requests: Sequence[Mapping[str, Any]], paths: Mapping[str, str | None], readers: Readers
            ) -> tuple[list[dict[str, Any]], dict[str, tuple[int, dict[str, Any]]]]:
    plain = [a[0] for a in readers.take([{"path": paths[r["path"]], "witness": r["path"] != NEVER_SET, "readings": [child_reading(r)]}
                                         for r in requests])]
    groups: dict[tuple[str, int], list[Mapping[str, Any]]] = {}
    for k in permutation(len(requests)):
        r = requests[k]
        groups.setdefault((r["path"], r["flag_word"]), []).append(r)
    answers = readers.take([{"path": paths[p], "witness": False, "readings": [child_reading(r) for r in rs]}
                            for (p, _), rs in groups.items()])
    permuted = {r["id"]: (position, a) for rs, got in zip(groups.values(), answers, strict=True)
                for position, (r, a) in enumerate(zip(rs, got, strict=True))}
    return plain, permuted


def _returned(answer: Mapping[str, Any], roles: Mapping[str, str]) -> dict[str, Any]:
    if "raised" in answer:
        text = answer["raised"]
        for directory, role in roles.items():
            text = text.replace(directory, f"<{role}>")
        return {"library_error": text}
    return {"return_code": answer["code"], **patterned("values", [value_of(t) for t in answer["times"]])}


def reading_rows(requests: Sequence[Mapping[str, Any]], plain: Sequence[Mapping[str, Any]],
                 roles: Mapping[str, str]) -> list[dict[str, Any]]:
    rows = []
    for r, a in zip(requests, plain, strict=True):
        air = ({"air": "left_out"} if r["pressure"] is None else
               {"air": "stated", **patterned("pressure", r["pressure"]), **patterned("temperature", r["temperature"])})
        rows.append({"section": "rise_set", "reading": r["id"], "sets": r["sets"], "path": r["path"],
                     "flag_word": r["flag_word"], **patterned("search_start_jd_ut", value_of(r["start_bits"])),
                     "body": r["body"], "event_word": r["event_word"],
                     **patterned("site", [r["longitude"], r["latitude"], r["height"]]), **air, **_returned(a, roles)})
        if "position" not in a:
            rows[-1]["asked_after_at"] = "nothing_asked"
            continue
        rows[-1].update({"asked_after_at": "event" if a.get("code") == 0 else "start",
                     **patterned("time_difference_days", value_of(a["offset"]["bits"])),
                     **patterned("position", [value_of(x["bits"]) for x in a["position"]["sequence"]]),
                     "position_returned_flag": a["returned_flag"],
                     "position_source": a["returned_flag"] & SOURCE_BITS,
                     **patterned("tidal_constant", value_of(a["tidal"]["bits"]))})
    return rows


def control_rows(requests: Sequence[Mapping[str, Any]], plain: Sequence[Mapping[str, Any]],
                 permuted: Mapping[str, tuple[int, Mapping[str, Any]]], roles: Mapping[str, str]
                 ) -> list[dict[str, Any]]:
    return [{"section": "permuted", "reading": r["id"], "path": r["path"], "flag_word": r["flag_word"],
             "read_at_position": permuted[r["id"]][0], **_returned(permuted[r["id"]][1], roles),
             "same_bits_as_section": event_of(permuted[r["id"]][1]) == event_of(a)}
            for r, a in zip(requests, plain, strict=True)]


def summary_of(rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    codes: dict[str, int] = {}
    for r in rows:
        key = "raised" if "library_error" in r else f"code_{r['return_code']}".replace("-", "minus_")
        codes[key] = codes.get(key, 0) + 1
    return {"readings": len(rows), "by_return": dict(sorted(codes.items())),
            "witness_source_is_not_the_one_asked": sum(
                r["position_source"] != r["flag_word"] & SOURCE_BITS for r in rows if "position_source" in r)}


ROW_SCHEMA = {
    "section": "rise_set", "reading": "the request's id", "sets": "the request's sets, as its file names them",
    "path": "the path's state: an empty directory, the pinned data files, or never_set: no path was handed",
    "flag_word": "the flag word handed to every call that takes one",
    "search_start_jd_ut": "the first argument handed: ⚠ display; the bits are the value",
    "body": "sun | moon", "event_word": "the event word handed", "site": "longitude and latitude in degrees, height in m",
    "air": "left_out: neither pressure nor temperature is in the call | stated: both are, as the row has them",
    "pressure": "hPa, where stated", "temperature": "degrees Celsius, where stated",
    "return_code": "the integer returned", "values": "all ten doubles returned, in order; the first is the event's time",
    "library_error": "the library raised instead: its text, directories named by role",
    "asked_after_at": "event | start | nothing_asked: the instant at which the following were asked for, after the reading",
    "time_difference_days": "deltat_ex's return there, under the same word",
    "position": "calc_ut's six numbers there, under the same word",
    "position_returned_flag": "calc_ut's returned flag; its ephemeris bits stand beside it",
    "tidal_constant": "get_tid_acc's return, last",
}
CONTROL_SCHEMA = {
    "section": "permuted", "reading": "the request's id", "path": "as the reading", "flag_word": "as the reading",
    "read_at_position": "the reading's position in its interpreter", "return_code": "the integer returned",
    "values": "all ten doubles returned", "library_error": "the library raised instead",
    "same_bits_as_section": "code and all ten doubles are the reading's",
}


def files_of(requests: Sequence[Mapping[str, Any]], rows: list[dict[str, Any]], controls: list[dict[str, Any]], *,
             requests_sha256: str, generator: Any, version: str, binding: str, data_files: Mapping[str, Any]
             ) -> list[tuple[Path, Header, list[dict[str, Any]], list[str]]]:
    summary = summary_of(rows)
    sets: dict[str, int] = {}
    for r in requests:
        for s in r["sets"]:
            sets[s] = sets.get(s, 0) + 1
    common = {
        "fixture_kind": "numeric_pin", "reference": "R3", "generator": generator, "generated": today(),
        "oracle": {"implementation": "Swiss Ephemeris", "library_version": version,
                   "called_via": {"binding": "pyswisseph", "version": binding}, "entry_point": "rise_trans",
                   "returned_flag": "none: the entry point returns a code and ten doubles; the position asked for "
                                    "after it returns one",
                   "isolation": "every reading is made in a fresh -I interpreter of its own; the calls are written down "
                                "there, arguments in bits, and admitted only if exactly the declared ones",
                   "data_files": dict(data_files),
                   "empty_directory": "a directory made for the run, empty before and after it", "host": host_record()},
        "request": {"requests_file": {"sha256": requests_sha256, "count": len(requests)}, "by_set": sets,
                    "calls": "set_ephe_path(path) unless the path is never_set, rise_trans(start, body, event word, (longitude, latitude, height), "
                             "[atpress=, attemp=,] flags=word); then, at the event or else at the start: "
                             "deltat_ex(t, word), calc_ut(t, body, word), get_tid_acc(), unless the path is never_set",
                    "permutation_seed": PERMUTATION_SEED, "regenerate": f"{SCRIPT} (its docstring's usage)"},
        "notes": ["⛔ Recorder, never explainer.", "⛔ reference_only, with no band; nothing is judged."]}
    return [
        (READINGS_PATH, Header(title="Rising and setting of the Sun and the Moon as the ephemeris library returns them, "
                                     "at a stated list of requests",
                               classification={"rise_set": {"class": "reference_only"}}, row_schema=ROW_SCHEMA,
                               summary=summary, **common), rows, ["rise_set"]),
        (CONTROLS_PATH, Header(title="Control of the rising and setting readings: the same requests in a permuted order",
                               classification={"permuted": {"class": "reference_only"}}, row_schema=CONTROL_SCHEMA,
                               summary={"rows": len(controls), "rows_whose_bits_differ": sum(
                                   not c["same_bits_as_section"] for c in controls)}, **common),
         controls, ["permuted"])]


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    for name in ("--requests", "--ephe-path", "--out"):
        parser.add_argument(name, required=True, type=Path)
    parser.add_argument("--requests-sha256", required=True)
    parser.add_argument("--workers", type=int, default=8)
    args = parser.parse_args(argv)

    generator = generator_for(HERE / Path(SCRIPT).name)
    print(describe_reserved_names())
    for path in (READINGS_PATH, CONTROLS_PATH):
        if (args.out / path).exists():
            raise Refusal(f"{path} exists; a record is never overwritten")
    version, binding = base.require_binding()
    data_files = base.require_data_directory(args.ephe_path)
    requests = read_requests(args.requests, args.requests_sha256)
    with tempfile.TemporaryDirectory() as root:
        empty, work = Path(root) / "empty", Path(root) / "work"
        empty.mkdir()
        work.mkdir()
        paths = {"empty_directory": str(empty), "data_files": str(args.ephe_path.resolve()), NEVER_SET: None}
        plain, permuted = measure(requests, paths, Readers(str(work), args.workers))
        base.require_empty(empty, "empty directory")
        base.require_empty(work, "work directory")
    roles = {directory: role for role, directory in paths.items() if directory}
    rows, controls = reading_rows(requests, plain, roles), control_rows(requests, plain, permuted, roles)
    files = files_of(requests, rows, controls, requests_sha256=args.requests_sha256, generator=generator, version=version,
                     binding=binding, data_files=data_files)
    print(json.dumps({**summary_of(rows), "permuted_differ": sum(not c["same_bits_as_section"] for c in controls)}))
    base.emit(args.out, files)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Refusal as exc:
        print(f"REFUSED: {exc}", file=sys.stderr)
        raise SystemExit(2)
