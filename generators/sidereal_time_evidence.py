"""Greenwich sidereal time at a plan's pairs: the IAU's library, and two versions of the ephemeris library.

Two plan files are handed over by path, each refused unless its digest is the one written here: 651 pairs of a two-part
UT1 and a two-part TT, and two charts' pairs. ⭐ *The one number* is the UT1's two parts added once in binary64: it is what
the ephemeris library is handed. One run writes eight files, in the places of a fixture tree below ``--out``:

* **the IAU library's values** (R7): ``iauGst06a(UT1, TT)`` in radians, a row for each of the 653 pairs, by the driver,
  the build and the pins of ``sidereal_time_sections.py``; one fresh child over all of them, twice, ⛔ the same bits or
  nothing is written;
* **the ephemeris library's values** (R3), a file for each of two versions: ``sidtime(the one number)`` in hours, a row
  for each of the 651 pairs, read warm in the plan's order with an empty directory on the path. The first version is the
  pinned binding's; the second is a shared library built from the publisher's own archive outside this repository, held
  to its digest and called through ``ctypes`` by the signatures of the programmer's documentation;
* **the controls**, a file for each version: every call of every process as it was made, with what it returned. Every
  pair again in a built order, in a process of its own, and with the pinned data files present; the Moon under both file
  conditions, through an entry point that returns its source; the TT's one number handed for UT1's at five pairs; the
  tidal constant read back after every judged reading and after every reading with the data files present;
* **planted faults**, for the first version: the five pairs read four times, once rightly and three times with one stated
  mistake. ⭐ Every call is written as it was made, the mistaken ones too;
* **a survey** and **a state audit** of the second version: what the three functions that return a value accept and
  return, and what a close does to each of four states, each set, closed and read back in a process of its own. The same
  audit is made of the first version, and what it found is said on the way and written in no file.

Where the first version's section ends, and what the reader's rows are called, are given on the command line. ⛔ They are
no finding of this program.

⭐ **One seam makes every call of the library and writes it down** (``_CHILD``), for both routes: the function and the
arguments as they were passed, a double by its bits, and what came back. The parent makes no call.

⛔ **Recorder, never explainer.** No band, no verdict; a header's ``band`` of 0.0 says that this instrument sets none.

⛔ Refused before a reading: a dirty tree; an output that exists, or lies inside a repository; a plan of another digest,
count, order or form; a binding, library, distribution, build or data file that is not the pinned one. While reading: a
child that was not fresh, answered twice or holds another version; a call that is not the one asked; a value that is not
finite or not in [0, 24) hours; a state whose setting does not show. ⛔ Nothing is written before everything was read.

Usage (a clean tree; the binding of ``requirements.txt``):
    python generators/sidereal_time_evidence.py --plans DIR --ephe-path DIR --sofa-build DIR --sofa-source DIR \\
        --sofa-tarball FILE --licence FILE --terms-page FILE --second-archive FILE --second-library FILE \\
        --second-record FILE --section-end-bits HEX --row-names MODEL,LIBRARY --out DIR [--workers N]
"""

from __future__ import annotations

import argparse
import json
import math
import re
import subprocess
import sys
import tempfile
import time
from collections import Counter
from fractions import Fraction
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, NamedTuple, Sequence

HERE = Path(__file__).resolve().parent
sys.dont_write_bytecode = True
for _path in (HERE.parent / "src", HERE):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

import convention_grid as grid  # noqa: E402
import convention_sections as cs  # noqa: E402
import sidereal_time_sections as base  # noqa: E402
import sidereal_time_transition as transition  # noqa: E402
from convention_sections import J2000, MOON, SEED, SOURCE, Refusal, bits, sha256, unbits  # noqa: E402

from saakshi.fixture import (SCHEMA_VERSION, FixtureContractError, Generator, Header, check_jsonl,  # noqa: E402
                             describe_reserved_names, patterned, redact_environment, validate_filename, write_jsonl)
from saakshi.provenance import generator_for, host_record, today  # noqa: E402

SCRIPT = HERE / "sidereal_time_evidence.py"

#: ``part -> (the plan's path, its SHA-256, its lines)``.
PLANS: dict[str, tuple[str, str, int]] = {
    "pairs": ("validation/convention/sidereal-time-plan.v1.jsonl",
              "7b1a0c685355091428cb100ae41e4f17d02826634781de7436ea515e1f94b768", 651),
    "charts": ("validation/convention/sidereal-time-charts.v1.jsonl",
               "bc73306a58b214e62dc5a44a30469b17d5ffc1f7f963e23bcc7039af950143ba", 2),
}
PLAN_MEMBERS = ("id", "ut1_parts_bits", "tt_parts_bits", "jd_ut1_bits")
#: What the pairs' two scales came from, said as the plan's own rule.
PRODUCED_BY = ("generators/sidereal_time_sections.py: UT1 = (TT's day part, TT's fraction - 0.0008), one binary64 "
               "subtraction, as the plan file of this digest holds the 651 pairs; the two charts' pairs are those of the "
               "second file that `request` names, each with parts of its own")

FIRST, SECOND = transition.FIRST, transition.SECOND
#: ⛔ The second version's shared library, as it was built from the pinned archive.
SECOND_LIBRARY_SHA256 = "5795e52d9a151316a1d6b2f5199a3c6b043d51a2402873712f1d08adeaea273a"

CLASS, SUBJECT, FUNCTION, MODEL = "sidereal_time_by_ut1", "greenwich_apparent", "sidtime", "apparent_sidereal_time"
INSIDE, BEYOND = "sidereal_time", "sidereal_time_beyond"
#: The five pairs of the exchanged scales and of the planted faults.
FIVE = ("s000", "s253", "s506", "d19000601_0000", "d21000601_2330")
FAULTS = ("clean", "tt_for_ut1", "pairs_exchanged", "condition_never_changed")
#: The two pairs whose values stand in each other's row in one planted fault.
SWAPPED = ("s000", "s253")

MODEL_PATH = "fixtures/grid/astronomy/r7-apparent-sidereal-time.jsonl"
SECTIONS_AT, RECORDS_AT = cs.SECTIONS_AT, cs.RECORDS_AT

# ======================================================================================
# The seam: the one place that calls the library, by either route
# ======================================================================================

_CHILD = r"""
import ctypes, json, os, struct, sys
fresh = "swisseph" not in sys.modules
given = json.loads(sys.stdin.readline())
paths, library = given["paths"], given["library"]


class Failed(Exception):
    pass


def through_the_binding():
    import swisseph as swe
    global Failed
    Failed = swe.Error
    return lambda name: getattr(swe, name), swe.version


def through_the_library(path):
    lib = ctypes.CDLL(path)
    f64, i32, text, doubles = ctypes.c_double, ctypes.c_int32, ctypes.c_char_p, ctypes.POINTER(ctypes.c_double)

    def bind(name, result, *arguments):
        function = getattr(lib, "swe_" + name)
        function.restype, function.argtypes = result, list(arguments)
        return function

    def calc_ut(jd, body, word):
        values, message = (f64 * 6)(), ctypes.create_string_buffer(256)
        returned = bind("calc_ut", i32, f64, i32, i32, doubles, text)(jd, body, word, values, message)
        if returned < 0:
            raise Failed(message.value.decode("utf-8", "replace"))
        return tuple(values), returned

    def utc_to_jd(year, month, day, hour, minute, second, calendar):
        values, message = (f64 * 2)(), ctypes.create_string_buffer(256)
        call = bind("utc_to_jd", i32, i32, i32, i32, i32, i32, f64, i32, doubles, text)
        if call(year, month, day, hour, minute, second, calendar, values, message) < 0:
            raise Failed(message.value.decode("utf-8", "replace"))
        return tuple(values)

    functions = {
        "close": lambda: bind("close", None)(),
        "set_ephe_path": lambda p: bind("set_ephe_path", None, text)(os.fsencode(p)),
        "sidtime": lambda jd: bind("sidtime", f64, f64)(jd),
        "get_tid_acc": lambda: bind("get_tid_acc", f64)(),
        "calc_ut": calc_ut,
        "set_sid_mode": lambda mode, t0, ayan: bind("set_sid_mode", None, i32, f64, f64)(mode, t0, ayan),
        "get_ayanamsa_ut": lambda jd: bind("get_ayanamsa_ut", f64, f64)(jd),
        "set_delta_t_userdef": lambda x: bind("set_delta_t_userdef", None, f64)(x),
        "deltat": lambda jd: bind("deltat", f64, f64)(jd),
        "set_tid_acc": lambda x: bind("set_tid_acc", None, f64)(x),
        "utc_to_jd": utc_to_jd,
    }
    said = ctypes.create_string_buffer(256)
    return functions.__getitem__, bind("version", text, text)(said).decode("ascii")


function_named, version = through_the_library(library) if library else through_the_binding()
sys.stdout.write(json.dumps({"fresh_interpreter": fresh, "nonce": os.urandom(16).hex(), "version": version}) + "\n")
sys.stdout.flush()


def back(x):
    if x is None:
        return None
    if isinstance(x, float):
        return {"bits": struct.pack(">d", x).hex()}
    if isinstance(x, (tuple, list)):
        return [back(i) for i in x]
    if isinstance(x, (int, str)) and not isinstance(x, bool):
        return x
    raise TypeError("an unencodable return: " + type(x).__name__)


def ask(function, wanted):
    passed = []
    for a in wanted:
        if isinstance(a, dict) and "bits" in a:
            passed.append(struct.unpack(">d", bytes.fromhex(a["bits"]))[0])
        elif isinstance(a, dict) and "path" in a:
            passed.append(paths[a["path"]])
        else:
            passed.append(a)
    # Written from what is passed, not from what was wanted.
    written = [function]
    for a in passed:
        if isinstance(a, float):
            written.append(struct.pack(">d", a).hex())
        elif isinstance(a, str):
            written.append([name for name in paths if paths[name] == a][0])
        else:
            written.append(a)
    try:
        return {"call": written, "returned": back(function_named(function)(*passed))}
    except Failed as exc:
        return {"call": written, "raised": str(exc)}


for line in sys.stdin:
    function, wanted = json.loads(line)
    sys.stdout.write(json.dumps(ask(function, wanted)) + "\n")
    sys.stdout.flush()
"""


class Library(NamedTuple):
    """One version and the route to it. ``called_via`` is written in the headers; ``path`` never is."""

    version: str
    called_via: Mapping[str, Any]
    path: str | None

    def configuration_sha256(self) -> str:
        """The identity of the configuration that both versions' sections are read under."""
        states = "".join(f"state|{name}|reset\n" for name in sorted(cs.library_state(None)))
        return sha256(f"configuration|1\nentry_point|{FUNCTION}\nrequested|no_flag_accepted\n"
                      f"library|{self.version}|{self.called_via['binding']}|{self.called_via['version']}\n"
                      f"path|explicit\n{states}")

    def key(self, jd_bits: str) -> str:
        return sha256(f"{CLASS}|{SUBJECT}|{jd_bits}|-|ut1|apparent|{self.configuration_sha256()}|{self.version}")[:16]


class Session(cs.Session):
    """One version's children, each a new one."""

    def __init__(self, library: Library, paths: Mapping[str, str], work_dir: str, workers: int):
        super().__init__(paths, work_dir, workers)
        self.library = library

    def admit(self, hello: Mapping[str, Any]) -> None:
        if hello.get("version") != self.library.version:
            raise Refusal(f"a child's library reports {hello.get('version')!r}, not {self.library.version!r}")
        super().admit(hello)


class Process(cs.Process):
    """One child, one process of the record. ``path`` is the directory it is opened with: its condition's own, but for
    one planted fault."""

    session: Session

    def __init__(self, session: Session, name: str, condition: str, path: str | None = None, opened: bool = True):
        super().__init__(session, name, condition)
        self.opened = opened
        self.path = path or {"absent": "empty", "present": "pinned"}[condition]

    def __enter__(self) -> "Process":
        self.child = subprocess.Popen([sys.executable, "-I", "-c", _CHILD], stdin=subprocess.PIPE,
                                      stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                      cwd=self.session.work_dir, env=grid.child_environment())
        try:
            self._send({"paths": self.session.paths, "library": self.session.library.path})
            self.session.admit(self._receive())
            if self.opened:
                self.open()
        except BaseException:
            self.child.kill()
            self.child.wait()
            raise
        return self

    def open(self, constant: int | None = None) -> None:
        if constant is not None:
            raise Refusal("no process here sets a sidereal mode at its opening")
        self.ask("close")
        self.ask("set_ephe_path", {"path": self.path})

    def hours(self, control: str, key: str, at: float) -> str:
        return self.ask(FUNCTION, at, tag={"c": control, "row": key}, read=_hours)["out"]

    def moon(self) -> str:
        return self.place("calc_ut", J2000, MOON, 0, 0, {"c": "K4w", "row": f"subject:{SUBJECT}"})


def _hours(returned: Any) -> dict[str, Any]:
    """⛔ One double in [0, 24): anything else that came back refuses here."""
    value = cs._number(returned)
    if not 0.0 <= unbits(value["out"]) < 24.0:
        raise Refusal(f"sidereal time outside [0, 24) hours: {value['out']}")
    return value


# ======================================================================================
# The plan
# ======================================================================================


class Pair(NamedTuple):
    """One line of a plan: its id, both arguments' parts by their bits, and each argument's one number."""

    id: str
    ut1: tuple[str, str]
    tt: tuple[str, str]
    jd: float
    jd_tt: float


def _once(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    out = dict(pairs)
    if len(out) != len(pairs):
        raise Refusal("a line of the plan holds one member twice")
    return out


def _is_bits(node: Any) -> bool:
    return isinstance(node, str) and re.fullmatch("[0-9a-f]{16}", node) is not None and math.isfinite(unbits(node))


def pairs_of(text: bytes) -> list[Pair]:
    """The plan's lines. ⛔ Refused: a member too many, missing or twice; an id, a UT1 or a TT twice; a one number that is
    not its parts' sum in binary64; two arguments that are exactly one number; lines that do not ascend in UT1."""
    out: list[Pair] = []
    for number, line in enumerate(text.splitlines(), start=1):
        row = json.loads(line, object_pairs_hook=_once)
        parts = [row.get("ut1_parts_bits"), row.get("tt_parts_bits")]
        if tuple(row) != PLAN_MEMBERS or not isinstance(row["id"], str) or not all(
                isinstance(p, list) and len(p) == 2 and all(map(_is_bits, p)) for p in parts):
            raise Refusal(f"line {number} of the plan is not of the plan's form")
        (a, b), (c, d) = ([unbits(x) for x in p] for p in parts)
        if bits(a + b) != row["jd_ut1_bits"]:
            raise Refusal(f"line {number} of the plan: the one number is not the sum of its parts")
        if Fraction(a) + Fraction(b) == Fraction(c) + Fraction(d):
            raise Refusal(f"line {number} of the plan: UT1 and TT are one number")
        if out and not out[-1].jd < a + b:
            raise Refusal(f"line {number} of the plan does not ascend in UT1")
        out.append(Pair(row["id"], tuple(parts[0]), tuple(parts[1]), a + b, c + d))
    for what in ("id", "ut1", "tt", "jd"):
        twice = [x for x, n in Counter(getattr(p, what) for p in out).items() if n > 1]
        if twice:
            raise Refusal(f"the plan holds the {what} {twice[0]} twice")
    return out


def read_plans(plans: Path) -> dict[str, list[Pair]]:
    out = {}
    for part, (path, digest, count) in PLANS.items():
        out[part] = pairs_of(cs._plan(plans, part, path, digest))
        if len(out[part]) != count:
            raise Refusal(f"the plan of the {part} has {len(out[part])} lines, not {count}")
    if {p.id for p in out["pairs"]} & {p.id for p in out["charts"]}:
        raise Refusal("a chart has the id of a pair")
    if [p.id for p in out["pairs"] if p.id in FIVE] != sorted(FIVE, key=[p.id for p in out["pairs"]].index):
        raise Refusal("the plan does not hold the five pairs")
    return out


# ======================================================================================
# The ephemeris library: the judged run and its controls, or the same with one planted mistake
# ======================================================================================


class Readings:
    """Every reading of one version at the pairs given. ``end``: the first section holds the numbers below it, and the
    second the others; none for a version whose rows all stand in one section."""

    def __init__(self, session: Session, pairs: Sequence[Pair], end: float | None, fault: str = "clean"):
        if fault not in FAULTS:
            raise Refusal(f"no planted fault is called {fault}")
        self.session, self.pairs, self.end, self.fault = session, list(pairs), end, fault
        self.keys = {p.id: session.library.key(bits(p.jd)) for p in self.pairs}

    def section(self, pair: Pair) -> str:
        return INSIDE if self.end is None or pair.jd < self.end else BEYOND

    def process(self, name: str, condition: str, body: Callable[[Process], Any], path: str | None = None):
        def job() -> tuple[str, list[Any], Any]:
            with Process(self.session, name, condition, path) as process:
                out = body(process)
            return name, process.calls, out
        return job

    def read(self, process: Process, control: str, pair: Pair, at: float | None = None) -> str:
        return process.hours(control, self.keys[pair.id], pair.jd if at is None else at)

    def run(self) -> tuple[list[dict[str, Any]], list[tuple[str, list[Any]]]]:
        # The planted mistake of condition: the directory with no data file, under the name of the one with them.
        path = "empty" if self.fault == "condition_never_changed" else None
        done = self.session.each([
            self.process("judged", "absent", self.judged),
            self.process("K3p", "absent", self.shuffled),
            *(self.process(f"K3f-{p.id}", "absent", lambda q, p=p: self.read(q, "K3f", p)) for p in self.pairs),
            self.process("K4", "present", self.present, path),
            self.process("K4w", "absent", self.witness),
            self.process("K6x", "absent", self.scales)])
        rows = done[0][2]
        if self.fault == "pairs_exchanged":
            one, two = (next(r for r in rows if r["epoch_id"] == i) for i in SWAPPED)
            one["values_bits"], two["values_bits"] = two["values_bits"], one["values_bits"]
        return rows, [(name, calls) for name, calls, _out in done]

    def judged(self, process: Process) -> list[dict[str, Any]]:
        rows = []
        for pair in self.pairs:
            # The planted mistake of scale: the TT's one number handed for UT1's.
            value = self.read(process, "judged", pair, pair.jd_tt if self.fault == "tt_for_ut1" else None)
            rows.append({"section": self.section(pair), "epoch_id": pair.id,
                         "instant": {"scale": "ut1", "jd_bits": bits(pair.jd)}, "unit": "hour", "values_bits": [value],
                         "state_read_back": {"state": "tidal_acceleration", "value_bits": process.tidal()},
                         "source_assertion": {"kind": "none", "reason": CLASS}})
        return rows

    def shuffled(self, process: Process) -> None:
        for n in cs.permuted(len(self.pairs), lambda a, b: b == a + 1, SEED):
            self.read(process, "K3p", self.pairs[n])

    def present(self, process: Process) -> None:
        process.tidal()
        process.moon()
        process.open()
        process.tidal()
        for pair in self.pairs:
            self.read(process, "K4", pair)
            process.tidal()

    def witness(self, process: Process) -> None:
        process.tidal()
        process.moon()
        process.tidal()

    def scales(self, process: Process) -> None:
        for pair in self.pairs:
            if pair.id in FIVE:
                self.read(process, "K6x", pair, pair.jd_tt)


# ======================================================================================
# What the second version's functions accept and return, and what a close does to its states
# ======================================================================================

SOURCE_BITS = transition.SOURCE_BITS


def survey(session: Session) -> list[dict[str, Any]]:
    """Each function that returns a value here, each statement beside the readings that it rests on."""
    def one(condition: str, *call: Any) -> Any:
        with Process(session, "survey", condition) as process:
            return process.ask(*call, read=lambda r: {"_returned": r})["_returned"]
    words, came = {}, {}
    for condition, asked in (("absent", "absent"), ("absent", "present"), ("present", "present")):
        values, word = one(condition, "calc_ut", J2000, MOON, SOURCE[asked])
        if len(values) != 6 or not isinstance(word, int):
            raise Refusal("calc_ut returned another shape than six numbers and a word")
        words[condition, asked], came[condition, asked] = word, word & SOURCE_BITS
    if came["absent", "absent"] != SOURCE["absent"] or came["present", "present"] != SOURCE["present"]:
        raise Refusal(f"calc_ut answered from other sources than it could be asked for: {came}")
    for function in ((FUNCTION, J2000), ("get_tid_acc",)):
        cs._number(one("absent", *function))
    reports = came["absent", "present"] != SOURCE["present"]
    bare = ("called by the signature of the programmer's documentation, which has no word among the arguments and one "
            "double for a return: asked once in a fresh process, one finite number came back, and no flag and no source")
    rows = [(FUNCTION, "sidereal time", False, False, "a bare double", bare),
            ("calc_ut", "a position", True, reports, "(values, returned_flag)",
             f"the Moon at J2000.0, each in a fresh process: with an empty directory on the path a request of "
             f"{SOURCE['absent']} returned the source {came['absent', 'absent']} and a data-file request "
             f"({SOURCE['present']}) returned {came['absent', 'present']}; with the pinned files on the path the data-file "
             f"request returned {came['present', 'present']}"),
            ("get_tid_acc", "the tidal constant in force", False, False, "a bare double", bare)]
    flags = [{"finding": "flag_reporting", "entry_point": name, "quantity_returned": quantity,
              "accepts_ephemeris_flag": word, "reports_answering_ephemeris": reporting, "returns_ephemeris_flag": word,
              "returns": returns, "evidence": evidence} for name, quantity, word, reporting, returns, evidence in rows]
    # ⭐ What each word asked of the Moon requests, and the word that came back for it, whole.
    return flags + [{"finding": "word_reading", "entry_point": "calc_ut", "requested": SOURCE[condition],
                     "ephemeris_requested": cs.SOURCE_NAME[condition], "nutation": "default", "data_files": condition,
                     **patterned("jd", J2000), "words_that_came_back": {"moon": words[condition, condition]}}
                    for condition in ("present", "absent")]


#: The invented day that the planted leap-second file ends with a sixty-first second, and the instant read after it.
LEAP_FILE, LEAP_ENTRY = "seleapsec.txt", "20200630\n"
LEAP_READ = (2021, 1, 1, 0, 0, 0.0, 1)
#: ``state -> (what sets it, the setter's call or none for a file, the reading that shows it)``.
STATES: dict[str, tuple[str, tuple[Any, ...] | None, tuple[Any, ...]]] = {
    "sidereal_mode": ("set_sid_mode", ("set_sid_mode", 1, 0.0, 0.0), ("get_ayanamsa_ut", J2000)),
    "user_defined_delta_t": ("set_delta_t_userdef", ("set_delta_t_userdef", 0.01), ("deltat", J2000)),
    "tidal_acceleration": ("set_tid_acc", ("set_tid_acc", -20.0), ("get_tid_acc",)),
    "leap_second_table": (f"a file in the ephemeris directory, read on first use: here {LEAP_FILE}, made for this audit "
                          f"in a directory of its own, holding the one invented day {LEAP_ENTRY.strip()}", None,
                          ("utc_to_jd", *LEAP_READ)),
}
#: ``outcome -> (what a close and a new path did to the state, what a caller that assumed otherwise would get)``.
OUTCOMES = {
    "dropped": ("dropped: after a close and a new path the reading is the one that the process started with",
                "a caller that closes and does not set it again reads under the default"),
    "survives": ("SURVIVES: after a close and a new path the reading is still the one that the set state gave",
                 "a state set once answers every later call of the process, a close between them or not"),
    "changed": ("CHANGED, not restored: after a close and a new path the reading is neither the one that the set state "
                "gave nor the one that the process started with",
                "a caller that takes a close for a reset reads under a value that it neither set nor started with"),
}


def outcome(started: str, opened: str, held: str, after: str) -> str:
    """⛔ A state whose setting does not show in the reading says nothing, and refuses."""
    if held in (started, opened):
        raise Refusal("a state was set and its reading did not change: nothing can be said of it")
    return "survives" if after == held else "dropped" if after == started else "changed"


def state_audit(session: Session) -> list[dict[str, Any]]:
    """Four states: each read as a new process starts, read after an opening, set, read, closed under a new opening, and
    read again. ⭐ A table is read once in a process, so its first two readings come from a process of their own."""
    def shown(process: Process, reading: Sequence[Any]) -> str:
        returned = process.ask(*reading, read=lambda r: {"_returned": r})["_returned"]
        return cs._finite(returned[0] if isinstance(returned, list) else returned)

    rows = []
    for state, (set_by, setter, reading) in STATES.items():
        with Process(session, f"state-{state}", "absent", opened=False) as process:
            started = shown(process, reading)
            process.open()
            opened = shown(process, reading)
            if setter is not None:
                process.ask(*setter)
                held = shown(process, reading)
                process.open()
                after = shown(process, reading)
        if setter is None:
            with Process(session, f"state-{state}-set", "absent", "leap") as process:
                held = shown(process, reading)
                process.path = "empty"
                process.open()
                after = shown(process, reading)
        found = outcome(started, opened, held, after)
        rows.append({"finding": "process_global_state", "state": state, "set_by": set_by,
                     "restored_by_close": OUTCOMES[found][0], "consequence": OUTCOMES[found][1], "outcome": found,
                     "shown_by": reading[0], "shown_at_start_bits": started, "shown_after_opening_bits": opened,
                     "shown_when_set_bits": held, "shown_after_close_bits": after})
    moved = {}
    for condition in SOURCE:
        # From a process's start: the path alone, then the first ephemeris consulted; and the same after a close too.
        read: dict[str, list[str]] = {}
        for way in ("path", "close_and_path"):
            with Process(session, f"state-moved-{way}-{condition}", condition, opened=False) as process:
                read[way] = [process.tidal()]
                if way == "path":
                    process.ask("set_ephe_path", {"path": process.path})
                else:
                    process.open()
                read[way].append(process.tidal())
                process.moon()
                read[way].append(process.tidal())
        moved[condition] = {f"by_{way}{more}": a != b for way, (start, then, last) in read.items()
                            for more, a, b in (("", start, then), ("_then_an_ephemeris_consulted", then, last))}
    tidal = next(r for r in rows if r["state"] == "tidal_acceleration")
    tidal["moved_without_its_setter"] = moved
    for end, words in (("path", "implicitly by a path"), ("consulted", "implicitly by an ephemeris consulted")):
        if any(shift for mine in moved.values() for name, shift in mine.items() if name.endswith(end)):
            tidal["set_by"] += f", or {words}"
    for row in rows:
        sys.stderr.write(f"state {session.library.version} {row['state']}: {row['outcome']}; set by {row['set_by']}\n")
    return rows


# ======================================================================================
# The IAU's library
# ======================================================================================


def model_rows(pairs: Sequence[Pair], run: Callable[[Sequence[Sequence[str]]], Any]) -> list[dict[str, Any]]:
    arguments = [[*p.ut1, *p.tt] for p in pairs]
    first, second = run(arguments), run(arguments)
    if first != second:
        raise Refusal("the driver's two runs did not give the same bits")
    return [{"section": MODEL, "epoch_id": p.id, **patterned("ut1_parts", [unbits(x) for x in p.ut1]),
             **patterned("tt_parts", [unbits(x) for x in p.tt]), **patterned("value", [unbits(a[MODEL])]), "unit": "radian"}
            for p, a in zip(pairs, first, strict=True)]


def model_header(generator: Generator, oracle: Mapping[str, Any], row_name: str, counts: Mapping[str, int]) -> Header:
    (path, digest, _n), (charts, charts_digest, _m) = PLANS["pairs"], PLANS["charts"]
    kept = {k: v for k, v in oracle.items() if k not in ("routines", "time_arguments")}
    return Header(
        fixture_kind="numeric_pin", reference="R7", generator=generator, generated=today(),
        title="Greenwich apparent sidereal time by the IAU 2006/2000A models, at a UT1 and a TT handed in",
        oracle={**kept, "routines": {MODEL: base.R7_SECTIONS[MODEL]["routine"]},
                "time_argument": {"scales": ["UT1", "TT"], "parts": 2, "conversion": "none",
                                  "instants": {"file_sha256": digest, "produced_by": PRODUCED_BY}}},
        request={"plan": path, "plan_sha256": digest, "charts": charts, "charts_sha256": charts_digest,
                 "rows": dict(counts)},
        classification={MODEL: {"class": "tolerance", "band": 0.0, "unit": "radian"}},
        section_units={MODEL: {"value": ["radian"]}}, budget_row=row_name,
        notes=["⛔ Recorder, never explainer.",
               "The driver passes each pair's four parts as the plan gives them; ⛔ no conversion between time scales is "
               "made here. It also returns three further numbers for each pair, which are not written here.",
               "⚠ The band of 0.0 says that this instrument sets none; the row's name is the reader's, as given."])


# ======================================================================================
# The ephemeris library's files
# ======================================================================================


class Emission:
    """The files of one run, every one checked before the first is written."""

    def __init__(self, generator: Generator, data_files: Mapping[str, Any], end: float, row_names: tuple[str, str]):
        self.generator, self.data_files, self.end, self.row_names = generator, dict(data_files), end, row_names
        self.files: dict[str, str] = {}

    def header(self, library: Library, kind: str, title: str, oracle: Mapping[str, Any], **more: Any) -> dict[str, Any]:
        return {"record": "header", "schema_version": SCHEMA_VERSION, "fixture_kind": kind, "reference": "R3",
                "generator": self.generator.as_json(), "generated": today(), "title": title,
                "oracle": {"implementation": "Swiss Ephemeris", "library_version": library.version,
                           "called_via": dict(library.called_via), "host": host_record(), **oracle,
                           "licence": "the library is AGPL-3.0; it is called here, never redistributed by this repository"},
                **more}

    def record(self, library: Library, title: str, attests: str, **more: Any) -> dict[str, Any]:
        return self.header(library, "provenance_record", title, {"data_files": self.data_files}, attests=attests,
                           authority={"held_by": "the library itself, as observed",
                                      "kind": "direct observation of return values under controlled conditions",
                                      "scope": "this version of the library and this route to it only"},
                           record_date=today(), **more)

    def calls(self, library: Library, title: str, form: str, record: cs.Record) -> dict[str, Any]:
        generator = self.generator.as_json()
        return self.record(library, title, "the calls that were made of the library, in their order, and what each "
                           "returned", record_form=form, seed=SEED,
                           programs={"first": {k: generator[k] for k in ("script", "commit")}}, prologues=record.prologues)

    def section(self, library: Library, rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
        """The header of one version's values. The first version's inner section alone is held to be compared."""
        counts = Counter(r["section"] for r in rows)
        names = [INSIDE, BEYOND] if library.version == FIRST else [INSIDE]
        if set(counts) != set(names):
            raise Refusal(f"the sections read are {dict(counts)}, not {names}")
        one = {"claimed_class": CLASS, "subject": SUBJECT, "generation": "warm_in_row_order", "entry_point": FUNCTION,
               "requested": "no_flag_accepted", "returned": "not_reported", "configuration": cs.configuration(None)}
        basis = {"library_version": library.version, "called_via": dict(library.called_via), "data_files": {"files": []},
                 "sections": {name: dict(one) for name in names}}
        compared = {"class": "tolerance", "band": 0.0, "unit": "degree"}
        path, digest, _count = PLANS["pairs"]
        ends = {"section_end_ut1_bits": bits(self.end)} if library.version == FIRST else {}
        return self.header(
            library, "numeric_pin", f"Greenwich apparent sidereal time by the library's version {library.version}, by UT1",
            {"data_files": {"directory_contents_verified": True, "files": []}, "ephemeris_basis": basis},
            request={"plan": path, "plan_sha256": digest, "subject": SUBJECT, "rows": {n: counts[n] for n in names}, **ends},
            classification={n: compared if library.version == FIRST and n == INSIDE else {"class": "reference_only"}
                            for n in names},
            budget_row=self.row_names[1])

    def add(self, name: str, header: Mapping[str, Any], rows: Iterable[Mapping[str, Any]]) -> None:
        validate_filename(Path(name))
        records = [header, *({"record": "row", **r} for r in rows)]
        if len(records) < 2 or name in self.files:
            raise Refusal(f"{name} would have no rows, or stands twice")
        for record in records:
            cs.check(record, name)
        self.files[name] = "".join(map(cs.line_of, records))

    def write(self, out: Path, model: Header, rows: Sequence[Mapping[str, Any]]) -> None:
        check_jsonl(out / MODEL_PATH, model, rows, declared_sections=[MODEL])
        out.mkdir(parents=True)
        write_jsonl(out / MODEL_PATH, model, rows, declared_sections=[MODEL])
        for name, text in self.files.items():
            (out / name).parent.mkdir(parents=True, exist_ok=True)
            (out / name).write_text(text, encoding="utf-8", newline="\n")


def record_of(processes: Sequence[tuple[str, list[Any]]], record: cs.Record | None = None, **more: Any) -> cs.Record:
    record = record or cs.Record()
    for name, calls in processes:
        record.add(name, calls, **more)
    return record


def emit(sessions: Mapping[str, Session], pairs: Sequence[Pair], emission: Emission) -> dict[str, dict[str, float]]:
    """Every reading of the ephemeris library, and its seven files, held in memory. Returns what each part took."""
    took: dict[str, dict[str, float]] = {}

    def timed(name: str, session: Session, work: Callable[[], Any]) -> Any:
        start, before, calls = time.perf_counter(), len(session.nonces), session.calls
        out = work()
        took[name] = {"seconds": round(time.perf_counter() - start, 3), "processes": len(session.nonces) - before,
                      "calls": session.calls - calls}
        sys.stderr.write(f"{name}: {took[name]}\n")
        return out

    second = sessions[SECOND]
    # The state audit first: it is short, and it refuses where a setting does not show.
    states = timed("state audit", second, lambda: state_audit(second))
    # The same audit of the first version is said and not written: a record of that version's states exists already.
    timed("state audit, first version", sessions[FIRST], lambda: state_audit(sessions[FIRST]))
    surveyed = timed("survey", second, lambda: survey(second))
    for version, session in sessions.items():
        end = emission.end if version == FIRST else None
        rows, processes = timed(f"readings {version}", session, Readings(session, pairs, end).run)
        record = record_of(processes)
        emission.add(f"{SECTIONS_AT}/sidereal-time-{version}.jsonl", emission.section(session.library, rows), rows)
        emission.add(f"{RECORDS_AT}/sidereal-time-controls-{version}.jsonl", emission.calls(
            session.library, f"Controls of sidereal time by the library's version {version}", "sidereal_time_calls@1",
            record), record.rows)
    first, five = sessions[FIRST], [p for p in pairs if p.id in FIVE]
    planted = timed("faults", first, lambda: {f: Readings(first, five, emission.end, f).run() for f in FAULTS})
    record, rows = cs.Record(), []
    for fault, (mine, processes) in planted.items():
        rows += [{"run": fault, "subject": SUBJECT, **r} for r in mine]
        record_of(processes, record, run=fault)
    emission.add(f"{RECORDS_AT}/sidereal-time-faults-{FIRST}.jsonl", emission.calls(
        first.library, "Five pairs read once rightly and three times with one planted mistake", "sidereal_time_faults@1",
        record), [*rows, *record.rows])
    emission.add(f"{RECORDS_AT}/sidereal-time-survey-{SECOND}.jsonl", emission.record(
        second.library, "What three functions of the library's second version accept and return",
        "which of these functions take or return an ephemeris flag, and what each word asked of the Moon requests"),
        surveyed)
    emission.add(f"{RECORDS_AT}/library-state-{SECOND}.jsonl", emission.record(
        second.library, "What the library's second version keeps between calls, and what closing it does",
        "what a close and a new path do to each of four states of the library's process, each set, closed and read back"),
        states)
    return took


# ======================================================================================
# The run
# ======================================================================================


def second_library(archive: Path, library: Path, record: Path) -> Library:
    """⛔ The pinned archive, the library built from it by its digest, and its own build record naming both."""
    said = transition.require_second(archive, library, record)
    if said["library_sha256"] != SECOND_LIBRARY_SHA256:
        raise Refusal("the second version's library is not the pinned one")
    build = {k: said[k] for k in ("archive_sha256", "library_sha256", "compiler", "target", "commands")}
    return Library(SECOND, {"binding": "ctypes", "version": said["library_sha256"], "build": build}, str(library.resolve()))


def sofa(args: argparse.Namespace, work: Path) -> tuple[dict[str, Any], Callable[[Sequence[Sequence[str]]], Any]]:
    """The IAU library's identity and its driver, every pin held."""
    for path, digest, what in ((args.sofa_tarball, base.TARBALL_SHA256, "distribution"),
                               (args.licence, base.LICENCE_SHA256, "licence text"),
                               (args.terms_page, base.TERMS_PAGE_SHA256, "terms page")):
        if base.sha256_file(path) != digest:
            raise Refusal(f"the IAU library's {what} is not the pinned one")
    build = base.read_build(args.sofa_build, args.sofa_source)
    binary, driver = base.build_driver(args.sofa_build, args.sofa_source, work)
    return base.sofa_oracle(build, driver), lambda arguments: base.run_driver(binary, arguments)


def section_end(text: str) -> float:
    if not _is_bits(text):
        raise Refusal("--section-end-bits takes the 16 lower-case hexadecimal digits of one finite double")
    return unbits(text)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    for name, what in (("--plans", "the directory that holds the two plan files"), ("--ephe-path", None),
                       ("--sofa-build", None), ("--sofa-source", None), ("--sofa-tarball", None), ("--licence", None),
                       ("--terms-page", None), ("--second-archive", None), ("--second-library", None),
                       ("--second-record", None), ("--out", "a new directory, outside any repository")):
        parser.add_argument(name, required=True, type=Path, help=what)
    parser.add_argument("--section-end-bits", required=True, help="the UT1 at which the first version's first section "
                                                                  "ends, by its bits; no finding of this program")
    parser.add_argument("--row-names", required=True, help="two names, comma between: what the reader calls the row of "
                                                           "the IAU library's file and the row of the other's")
    parser.add_argument("--workers", type=int, default=16)
    args = parser.parse_args(argv)
    print(describe_reserved_names())
    try:
        generator = generator_for(SCRIPT)
        out = args.out.resolve()
        if out.exists():
            raise Refusal("the output exists; each emission goes to a new one")
        if any((above / ".git").exists() for above in out.parents):
            raise Refusal("the output is inside a repository")
        names = tuple(args.row_names.split(","))
        if len(names) != 2 or not all(n and n == n.strip() for n in names) or names[0] == names[1]:
            raise Refusal("--row-names takes two different names")
        end = section_end(args.section_end_bits)
        if args.workers < 1:
            raise Refusal(f"{args.workers} children at once")
        plans = read_plans(args.plans)
        _version, binding = grid.require_binding()
        libraries = [Library(FIRST, {"binding": "pyswisseph", "version": binding}, None),
                     second_library(args.second_archive, args.second_library, args.second_record)]
        ephe = args.ephe_path.resolve()
        data_files = grid.require_data_directory(ephe)
        with tempfile.TemporaryDirectory(prefix="sidereal-time-evidence-") as root:
            here = Path(root).resolve()
            paths = {"empty": here / "empty", "pinned": ephe, "leap": here / "leap"}
            for directory in (paths["empty"], paths["leap"], here / "work", here / "driver"):
                directory.mkdir()
            (paths["leap"] / LEAP_FILE).write_text(LEAP_ENTRY, encoding="ascii")
            oracle, run = sofa(args, here / "driver")
            everything = [*plans["pairs"], *plans["charts"]]
            rows = model_rows(everything, run)
            model = model_header(generator, oracle, names[0], {part: len(mine) for part, mine in plans.items()})
            sessions = {x.version: Session(x, {k: str(v) for k, v in paths.items()}, str(here / "work"), args.workers)
                        for x in libraries}
            emission = Emission(generator, data_files, end, names)
            emit(sessions, plans["pairs"], emission)
            grid.require_empty(paths["empty"], "empty directory")
            grid.require_empty(here / "work", "work directory")
        grid.require_data_directory(ephe)
        emission.write(out, model, rows)
    except (Refusal, base.Refusal, OSError, FixtureContractError, RuntimeError, ValueError) as exc:
        print(f"REFUSED: {redact_environment(str(exc))}", file=sys.stderr)
        return 2
    for path in sorted(p for p in out.rglob("*") if p.is_file()):
        print(f"{base.sha256_file(path)}  {path.stat().st_size:>9}  {path.relative_to(out).as_posix()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
