"""Sidereal time about two dates where one library's course changes: two versions of it, beside the IAU's library.

What is recorded, every argument and every value as bits:

1. **R7, the IAU SOFA library**: ``iauGst06a(UT1, TT)`` at every instant below, by the driver, build and pins of
   ``sidereal_time_sections.py``; one fresh child over all of them, twice, ⛔ the same bits or nothing is written.
2. **R3, the ephemeris library, in two versions**, a file of readings and a file of controls for each: ``sidtime(jd)``
   under two conditions, ``files_absent`` (an empty directory on the path) and ``files_present`` (the pinned data files
   on the path, the same for both versions), ⭐ every reading in a fresh ``-I`` interpreter of its own, admitted only if
   the calls it made are exactly the declared ones and the library in it reports its version. The first version is the
   pinned binding's. The second is a shared library built from the publisher's own archive by that archive's own
   Makefile, outside this repository, and called by the signatures of the programmer's documentation.
3. **Two civil instants** under each version and condition: ``julday``, ``deltat_ex`` and ``sidtime``, TT formed from
   the first two by one addition, and the IAU library at just those two numbers.

⭐ **The instants.** (a) The 651 pairs of ``sidereal_time_sections.py``, whose recorded bits the first version and the
IAU library must give again: ⛔ if one does not, nothing is written. (b) For each version, two intervals halved in
binary64 until no number lies between the ends (``halve``). (c) About the number just after each step found: every
second for ten minutes, every hour for three days, every day for a year, on both sides. (d) Every ten days from
2049-06-01 to the last such day not after 2150-01-31. For (b) to (d) the ephemeris library is handed one number t, and
the IAU library UT1 = (t, 0), TT = (t, 0.0008): ⚠ a stated pair, not a claim about any difference between the scales.

⭐ **The controls**, per version, each row with the bits of the section's reading compared: *witnessed*, a reading of
its own process after the Moon was read there through an entry point that returns its source, the state set again
between; *permuted*, one interpreter per condition, every instant in a stated order; *exchanged*, TT's number handed
for UT1's at five pairs, ⛔ between 0.2 and 0.4 degree or nothing is written; and for the first version *other_route*,
its own binary called as the second version is. The tidal constant is read back in every process.

⛔ **No band, no class but** ``reference_only``, **no verdict.** ⛔ **Recorder, never explainer.** Nothing here says how
either library computes anything.

Usage (a clean tree; the binding of ``requirements.txt``):
    python generators/sidereal_time_transition.py --sofa-build DIR --sofa-source DIR --sofa-tarball FILE \\
        --licence FILE --terms-page FILE --instants FILE --instants-sha256 HEX --instants-section NAME \\
        --ephe-path DIR --held-r7 FILE --held-r3 FILE --second-archive FILE --second-library FILE \\
        --second-record FILE --out DIR [--workers N]
"""

from __future__ import annotations

import argparse
import datetime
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
from sidereal_time_sections import Refusal, bits, circular_degrees, sha256_file, value_of  # noqa: E402

from saakshi.fixture import (Header, check_jsonl, describe_reserved_names, patterned, redact_environment,  # noqa: E402
                             write_jsonl)
from saakshi.provenance import generator_for, host_record, today  # noqa: E402

SCRIPT = "generators/sidereal_time_transition.py"
OUT_DIR = Path("sidereal-time-transition")
R7_PATH = OUT_DIR / "r7-sidereal-time.jsonl"
CIVIL_PATH = OUT_DIR / "r3-civil-instants.jsonl"

FIRST, SECOND = "2.10.03", "2.10.04"
VERSIONS: tuple[str, ...] = (FIRST, SECOND)

#: ⛔ The held readings that must come again, by digest.
HELD_R7_SHA256 = "a6c56a00b0369ccc34c73459ef488ea7d740d45fc4eb4feb33eb2f7bda50113d"
HELD_R3_SHA256 = "634bbcf70fd5dec2f59183e55b2b16226dc6979c33b3cd4a240de67009d69b3d"

#: ⛔ The second version's archive, from the publisher's repository.
SECOND_ARCHIVE = {
    "file": "swisseph-v2.10.04.tar.gz", "sha256": "2f249fe56dad5c9a98703dd931272460b2a89321b03b5f0c8c4757786e6c7651",
    "url": "https://github.com/aloistr/swisseph/archive/refs/tags/v2.10.04.tar.gz",
    "tag": "v2.10.04", "commit": "06678c788c5e944fae05c808113d55b88ece3733"}

#: ``(condition, path state, the ephemeris bit handed to the Moon and to the time difference)``.
CONDITIONS: tuple[tuple[str, str, int], ...] = (("files_absent", "empty_directory", base.CONSTANTS["FLG_MOSEPH"]),
                                                ("files_present", "data_files", base.CONSTANTS["FLG_SWIEPH"]))
SOURCE_BITS = 1 | 2 | 4  # the three ephemeris bits of a returned flag

TT_OFFSET_DAYS = 0.0008
#: Each interval that is halved: its ends (two of the 651 pairs) and the 0h that stands in when no step is found.
INTERVALS: dict[str, tuple[str, str, tuple[int, int, int]]] = {
    "1850": ("s000", "s002", (1850, 1, 1)), "2050": ("s437", "s438", (2050, 1, 1))}
NO_STEP_SECONDS = 0.001
GRIDS: dict[str, tuple[int, float]] = {"second": (600, 86400.0), "hour": (72, 24.0), "day": (365, 1.0)}
COURSE = ((2049, 6, 1), (2150, 1, 31), 10)
CIVIL: tuple[tuple[str, tuple[int, int, int], float], ...] = (
    ("c20750320_0500", (2075, 3, 20), 5.0), ("c21401010_1010", (2140, 10, 10), 10.0 + 1.0 / 6.0))
CIVIL_HOUR_BITS = {"c20750320_0500": bits(5.0), "c21401010_1010": "4024555555555555"}
GREGORIAN = 1
PERMUTATION_SEED = 20261222


# ======================================================================================
# The children
# ======================================================================================

_CHILD = r"""
import ctypes
import json
import os
import struct
import sys

fresh = "swisseph" not in sys.modules
spec = json.loads(sys.stdin.read())


def through_the_binding():
    import swisseph as swe
    names = ("close", "set_ephe_path", "get_tid_acc", "calc_ut", "sidtime", "julday", "deltat_ex")
    return {n: getattr(swe, n) for n in names}, lambda: swe.version


def through_the_library(path):
    lib = ctypes.CDLL(path)
    f64, i32, text = ctypes.c_double, ctypes.c_int32, ctypes.c_char_p

    def bind(name, result, *arguments):
        function = getattr(lib, "swe_" + name)
        function.restype, function.argtypes = result, list(arguments)
        return function

    calc_ut = bind("calc_ut", i32, f64, i32, i32, ctypes.POINTER(f64), text)
    deltat_ex = bind("deltat_ex", f64, f64, i32, text)
    set_ephe_path = bind("set_ephe_path", None, text)
    version = bind("version", text, text)

    def moon(jd, body, word):
        xx, message = (f64 * 6)(), ctypes.create_string_buffer(256)
        returned = calc_ut(jd, body, word, xx, message)
        if returned < 0:
            raise RuntimeError(message.value.decode("utf-8", "replace"))
        return tuple(xx), returned

    return {"close": bind("close", None), "set_ephe_path": lambda p: set_ephe_path(p.encode()),
            "get_tid_acc": bind("get_tid_acc", f64), "calc_ut": moon, "sidtime": bind("sidtime", f64, f64),
            "julday": bind("julday", f64, ctypes.c_int, ctypes.c_int, ctypes.c_int, f64, ctypes.c_int),
            "deltat_ex": lambda jd, word: deltat_ex(jd, word, ctypes.create_string_buffer(256)),
            }, lambda: version(ctypes.create_string_buffer(256)).decode()


def enc(x):
    if x is None:
        return {"nothing": True}
    if isinstance(x, bool):
        raise TypeError("a boolean")
    if isinstance(x, float):
        return {"bits": struct.pack(">d", x).hex()}
    if isinstance(x, int):
        return {"integer": x}
    if isinstance(x, str):
        return {"text": x}
    if isinstance(x, (tuple, list)):
        return {"sequence": [enc(i) for i in x]}
    raise TypeError("an unencodable value: " + type(x).__name__)


def dec(x):
    if "bits" in x:
        return struct.unpack(">d", bytes.fromhex(x["bits"]))[0]
    return x["integer"] if "integer" in x else x["text"]


functions, version = through_the_library(spec["library"]) if spec["library"] else through_the_binding()
calls, returned = [], []
for call in spec["calls"]:
    arguments = [dec(a) for a in call["args"]]
    calls.append({"function": call["function"], "args": [enc(a) for a in arguments]})
    returned.append(enc(functions[call["function"]](*arguments)))
sys.stdout.write(json.dumps({"nonce": os.urandom(16).hex(), "fresh_interpreter": fresh, "calls": calls,
                             "returned": returned, "version": version()}))
"""


def call(function: str, *args: Any) -> dict[str, Any]:
    out = []
    for a in args:
        if isinstance(a, float):
            out.append({"bits": bits(a)})
        elif isinstance(a, int):
            out.append({"integer": a})
        else:
            out.append({"text": a})
    return {"function": function, "args": out}


def run_child(spec: Mapping[str, Any], work_dir: str) -> dict[str, Any]:
    proc = subprocess.run([sys.executable, "-I", "-c", _CHILD], input=json.dumps(dict(spec)), cwd=work_dir,
                          env=base.child_environment(), capture_output=True, text=True,
                          timeout=base.CHILD_TIMEOUT_SECONDS, check=False)
    if proc.returncode != 0:
        raise Refusal(f"a reading child failed ({proc.returncode}): {redact_environment(proc.stderr.strip())[-400:]}")
    return json.loads(proc.stdout)


class Readers:
    """Children several at once; ⛔ each admitted only if fresh, with its own nonce, the version its spec names, and
    its calls the declared ones."""

    def __init__(self, work_dir: str, workers: int, run: Callable[[Mapping[str, Any], str], dict[str, Any]]):
        if workers < 1:
            raise Refusal(f"{workers} children at once")
        self.work_dir, self.workers, self.run = work_dir, workers, run
        self.nonces: set[str] = set()
        self.lock = threading.Lock()

    def one(self, spec: Mapping[str, Any]) -> list[Any]:
        result = self.run(spec, self.work_dir)
        if result.get("fresh_interpreter") is not True:
            raise Refusal("a reading child had the library loaded before it was asked")
        if result.get("version") != spec["version"]:
            raise Refusal(f"a reading child's library reports {result.get('version')!r}, not {spec['version']!r}")
        if result.get("calls") != spec["calls"]:
            raise Refusal(f"a reading child's calls were {[c.get('function') for c in result.get('calls') or []]}; "
                          f"its spec declares {[c['function'] for c in spec['calls']]}")
        returned = result.get("returned")
        if not isinstance(returned, list) or len(returned) != len(spec["calls"]):
            raise Refusal("a reading child returned another number of answers than its calls")
        with self.lock:
            if result.get("nonce") in self.nonces:
                raise Refusal("two readings came back from one child")
            self.nonces.add(result["nonce"])
        return returned

    def take(self, specs: Sequence[Mapping[str, Any]]) -> list[list[Any]]:
        with ThreadPoolExecutor(self.workers) as pool:
            return list(pool.map(self.one, specs))


class Library:
    """The two versions, their paths, and the forms of a reading."""

    def __init__(self, paths: Mapping[str, str], libraries: Mapping[str, str | None]):
        self.paths, self.libraries = paths, libraries

    def _spec(self, version: str, calls: list[dict[str, Any]], library: str | None = None) -> dict[str, Any]:
        return {"version": version, "library": library or self.libraries[version], "calls": calls}

    def path(self, condition: str) -> str:
        return self.paths[{c: p for c, p, _ in CONDITIONS}[condition]]

    def plain(self, version: str, condition: str, jd: float, library: str | None = None) -> dict[str, Any]:
        return self._spec(version, [call("set_ephe_path", self.path(condition)), call("sidtime", jd),
                                    call("get_tid_acc")], library)

    def witnessed(self, version: str, condition: str, jd: float) -> dict[str, Any]:
        word = {c: w for c, _, w in CONDITIONS}[condition]
        opening = [call("close"), call("set_ephe_path", self.path(condition)), call("get_tid_acc")]
        return self._spec(version, [*opening, call("calc_ut", jd, base.CONSTANTS["MOON"], word), *opening,
                                    call("sidtime", jd), call("get_tid_acc")])

    def warm(self, version: str, condition: str, jds: Sequence[float]) -> dict[str, Any]:
        calls = [call("close"), call("set_ephe_path", self.path(condition))]
        for jd in jds:
            calls += [call("sidtime", jd), call("get_tid_acc")]
        return self._spec(version, calls)

    def day_number(self, version: str, condition: str, date: tuple[int, int, int], hour: float) -> dict[str, Any]:
        return self._spec(version, [call("close"), call("set_ephe_path", self.path(condition)),
                                    call("julday", *date, hour, GREGORIAN)])

    def civil(self, version: str, condition: str, date: tuple[int, int, int], hour: float,
              ut1: float) -> dict[str, Any]:
        word = {c: w for c, _, w in CONDITIONS}[condition]
        return self._spec(version, [call("close"), call("set_ephe_path", self.path(condition)),
                                    call("julday", *date, hour, GREGORIAN), call("deltat_ex", ut1, word),
                                    call("sidtime", ut1), call("get_tid_acc")])


def number_of(returned: Mapping[str, Any], what: str = "sidtime") -> str:
    """⛔ One double, finite, or the reading is refused."""
    if set(returned) != {"bits"} or not math.isfinite(value_of(returned["bits"])):
        raise Refusal(f"{what} returned {returned}, not one finite double")
    return returned["bits"]


# ======================================================================================
# The instants
# ======================================================================================


class Instants:
    """Each instant once: its two UT1 parts, its two TT parts, and the sets it belongs to, in the order first met."""

    def __init__(self) -> None:
        self.items: dict[tuple[str, ...], dict[str, Any]] = {}

    def add(self, set_name: str, ut1: Sequence[str], tt: Sequence[str], instant_id: str) -> dict[str, Any]:
        item = self.items.setdefault((*ut1, *tt), {"instant_id": instant_id, "sets": [], "ut1_bits": list(ut1),
                                                   "tt_bits": list(tt)})
        if set_name not in item["sets"]:
            item["sets"].append(set_name)
        return item

    def number(self, set_name: str, t: float) -> dict[str, Any]:
        """⭐ One number handed to the ephemeris library; UT1 = (t, 0) and TT = (t, 0.0008) to the IAU's."""
        return self.add(set_name, [bits(t), bits(0.0)], [bits(t), bits(TT_OFFSET_DAYS)], "t" + bits(t))

    def all(self) -> list[dict[str, Any]]:
        out = list(self.items.values())
        if len({i["instant_id"] for i in out}) != len(out):
            raise Refusal("two instants with one id")
        return out


def difference_seconds(hours: str, radians: str) -> float:
    """The ephemeris library's hours less the IAU library's radians, on the circle, in seconds of sidereal time."""
    return 240.0 * circular_degrees(15.0 * value_of(hours), math.degrees(value_of(radians)))


def halve(a: float, b: float, read: Callable[[float], float]) -> dict[str, Any]:
    """⭐ An interval halved in binary64 by ``read``, the difference of the two libraries in seconds.

    D = read(b) - read(a) at the start. The middle (a + b) / 2 takes the place of the end whose difference it is
    within |D| / 4 of; if it is that near to neither end, or to both, there is no single step and the halving stops.
    *found*: no number lies between the ends, and their differences are at least 3 |D| / 4 apart. Below
    ``NO_STEP_SECONDS`` at the start nothing is halved.
    """
    da, db = read(a), read(b)
    start = {**patterned("from_jd", a), **patterned("to_jd", b), **patterned("change_seconds", db - da)}
    size, count, outcome = abs(db - da), 0, None
    if size < NO_STEP_SECONDS:
        outcome = "no_step"
    while outcome is None:
        middle = (a + b) / 2.0
        if not a < middle < b:
            outcome = "found" if abs(db - da) >= 0.75 * size else "no_single_step"
            break
        dm, count = read(middle), count + 1
        near_a, near_b = abs(dm - da) <= size / 4.0, abs(dm - db) <= size / 4.0
        if near_a == near_b:
            outcome = "no_single_step"
        elif near_a:
            a, da = middle, dm
        else:
            b, db = middle, dm
    return {"outcome": outcome, "halvings": count, "start": start, **patterned("last_before_jd", a),
            **patterned("first_after_jd", b), **patterned("before_seconds", da), **patterned("after_seconds", db),
            **patterned("change_seconds", db - da)}


def add_grids(instants: Instants, halvings: Mapping[str, Mapping[str, Mapping[str, Any]]]) -> list[dict[str, Any]]:
    """The three grids about each distinct centre: the number just after a step found, or the stated 0h."""
    out = []
    for era, (_, _, date) in INTERVALS.items():
        centres: list[float] = []
        for version in VERSIONS:
            h = halvings[version][era]
            centre = h["first_after_jd"] if h["outcome"] == "found" else base.jd_of_date(date)
            if centre not in centres:
                centres.append(centre)
        for k, centre in enumerate(centres):
            suffix = f"_{k + 1}" if k else ""
            for name, (reach, per_day) in GRIDS.items():
                set_name = f"{name}_{era}{suffix}"
                for i in range(-reach, reach + 1):
                    instants.number(set_name, centre + i / per_day)
                out.append({"set": set_name, "steps_each_side": reach, "steps_per_day": int(per_day),
                            **patterned("centre_jd", centre)})
    return out


def add_course(instants: Instants) -> int:
    first, last, step = base.jd_of_date(COURSE[0]), base.jd_of_date(COURSE[1]), COURSE[2]
    count = int((last - first) // step) + 1
    for k in range(count):
        instants.number("course", first + float(step * k))
    return count


def permutation(n: int) -> list[int]:
    order = list(range(n))
    random.Random(PERMUTATION_SEED).shuffle(order)
    return order


# ======================================================================================
# The held readings
# ======================================================================================


def held_readings(r7: Path, r3: Path) -> tuple[dict[str, str], dict[tuple[str, str], str]]:
    """The recorded bits: the IAU library's by pair, the ephemeris library's by pair and condition."""
    for path, pin in ((r7, HELD_R7_SHA256), (r3, HELD_R3_SHA256)):
        if sha256_file(path) != pin:
            raise Refusal(f"a held file's sha256 is {sha256_file(path)}, not {pin}")
    rows7 = [json.loads(x) for x in r7.read_text(encoding="utf-8").splitlines()[1:]]
    rows3 = [json.loads(x) for x in r3.read_text(encoding="utf-8").splitlines()[1:]]
    return ({r["pair_id"]: r["value_bits"][0] for r in rows7 if r["section"] == "apparent_sidereal_time"},
            {(r["pair_id"], r["condition"]): r["values_bits"][0] for r in rows3})


def require_held(what: str, got: Mapping[Any, str], held: Mapping[Any, str]) -> None:
    """⛔ Every held reading again, bit for bit, or nothing is written."""
    if set(got) != set(held):
        raise Refusal(f"{what}: {len(got)} readings for {len(held)} held ones, or other names")
    moved = sorted(str(k) for k in held if got[k] != held[k])
    if moved:
        raise Refusal(f"{what}: {len(moved)} of {len(held)} readings do not have the held bits: {moved[:20]}")


# ======================================================================================
# The measurement
# ======================================================================================


def measure(pairs: Sequence[Mapping[str, Any]], held7: Mapping[str, str], held3: Mapping[tuple[str, str], str], *,
            library: Library, readers: Readers, sofa: Callable[[Sequence[Sequence[str]]], list[str]],
            route_library: str) -> dict[str, Any]:
    instants = Instants()
    for p in pairs:
        instants.add("pairs", p["ut1_bits"], p["tt_bits"], p["pair_id"])
    names = [c for c, _, _ in CONDITIONS]
    plain: dict[tuple[str, str, str], tuple[str, str]] = {}

    def jd_of(item: Mapping[str, Any]) -> float:
        return value_of(item["ut1_bits"][0]) + value_of(item["ut1_bits"][1])

    def read_plain(items: Sequence[Mapping[str, Any]], conditions: Sequence[str] = names,
                   versions: Sequence[str] = VERSIONS) -> None:
        keys = [(v, c, i) for v in versions for c in conditions for i in items if (v, c, i["instant_id"]) not in plain]
        answers = readers.take([library.plain(v, c, jd_of(i)) for v, c, i in keys])
        for (v, c, i), r in zip(keys, answers, strict=True):
            plain[v, c, i["instant_id"]] = (number_of(r[1]), number_of(r[2], "the tidal constant"))

    # (a) the pairs, against the held bits, before anything else is read
    held_items = instants.all()
    sofa_values = dict(zip([i["instant_id"] for i in held_items],
                           sofa([[*i["ut1_bits"], *i["tt_bits"]] for i in held_items]), strict=True))
    require_held("the IAU library", sofa_values, held7)
    read_plain(held_items)
    require_held(f"version {FIRST}", {(i["instant_id"], c): plain[FIRST, c, i["instant_id"]][0]
                                      for i in held_items for c in names}, held3)

    # (b) the halvings, per version, under the first condition
    by_id = {i["instant_id"]: i for i in held_items}
    halvings: dict[str, dict[str, Any]] = {v: {} for v in VERSIONS}
    for version in VERSIONS:
        for era, (left, right, _) in INTERVALS.items():
            def read(t: float) -> float:
                item = instants.number(f"halving_{era}", t)
                read_plain([item], names[:1], [version])
                gst = sofa([[*item["ut1_bits"], *item["tt_bits"]]])[0]
                return difference_seconds(plain[version, names[0], item["instant_id"]][0], gst)

            halvings[version][era] = halve(jd_of(by_id[left]), jd_of(by_id[right]), read)

    # (c), (d) and (e)
    grids = add_grids(instants, halvings)
    course = add_course(instants)
    civil = []
    for civil_id, date, hour in CIVIL:
        if bits(hour) != CIVIL_HOUR_BITS[civil_id]:
            raise Refusal(f"{civil_id}: the hour's bits are {bits(hour)}")
        for version in VERSIONS:
            for condition in names:
                ut1 = number_of(readers.one(library.day_number(version, condition, date, hour))[2], "julday")
                r = readers.one(library.civil(version, condition, date, hour, value_of(ut1)))
                if number_of(r[2], "julday") != ut1:
                    raise Refusal(f"{civil_id}: two day numbers from one label")
                offset = number_of(r[3], "deltat_ex")
                tt = bits(value_of(ut1) + value_of(offset))
                item = instants.add("civil", [ut1, bits(0.0)], [tt, bits(0.0)],
                                    f"{civil_id}_{version.replace('.', '-')}_{condition}")
                instants.number("civil_ut1", value_of(ut1))
                civil.append({"civil_id": civil_id, "date": date, "hour": hour, "version": version,
                              "condition": condition, "instant_id": item["instant_id"], "ut1": ut1, "offset": offset,
                              "tt": tt, "hours": number_of(r[4]), "tidal": number_of(r[5], "the tidal constant")})

    # everything, in every form
    items = instants.all()
    read_plain(items)
    answers = sofa([[*i["ut1_bits"], *i["tt_bits"]] for i in items])
    sofa_values = {i["instant_id"]: a for i, a in zip(items, answers, strict=True)}
    require_held("the IAU library, among all", {k: sofa_values[k] for k in held7}, held7)
    keys = [(v, c, i) for v in VERSIONS for c in names for i in items]
    witnessed = {}
    for (v, c, i), r in zip(keys, readers.take([library.witnessed(v, c, jd_of(i)) for v, c, i in keys]), strict=True):
        moon = r[3].get("sequence") or [{}, {}]
        witnessed[v, c, i["instant_id"]] = {
            "hours": number_of(r[7]), "moon": [number_of(x, "the Moon") for x in moon[0].get("sequence", [])],
            "flag": moon[1].get("integer"), "tidal": [number_of(r[k], "the tidal constant") for k in (2, 6, 8)]}
        if len(witnessed[v, c, i["instant_id"]]["moon"]) != 6 or not isinstance(moon[1].get("integer"), int):
            raise Refusal("the Moon's reading is not six numbers and a flag")
    order = permutation(len(items))
    permuted = {}
    for v in VERSIONS:
        for c in names:
            r = readers.one(library.warm(v, c, [jd_of(items[k]) for k in order]))[2:]
            for position, k in enumerate(order):
                permuted[v, c, items[k]["instant_id"]] = (position, number_of(r[2 * position]),
                                                          number_of(r[2 * position + 1], "the tidal constant"))
    five = [pairs[k] for k in base.EXCHANGED_POSITIONS]
    keys5 = [(v, c, p) for v in VERSIONS for c in names for p in five]
    exchanged = {(v, c, p["pair_id"]): number_of(r[1]) for (v, c, p), r in zip(
        keys5, readers.take([library.plain(v, c, base.jd_tt_of(p)) for v, c, p in keys5]), strict=True)}
    route = {i["instant_id"]: number_of(r[1]) for i, r in zip(held_items, readers.take(
        [library.plain(FIRST, names[0], jd_of(i), route_library) for i in held_items]), strict=True)}
    return {"items": items, "plain": plain, "sofa": sofa_values, "halvings": halvings, "grids": grids,
            "course": course, "civil": civil, "witnessed": witnessed, "permuted": permuted, "exchanged": exchanged,
            "five": five, "route": route, "order": order}


# ======================================================================================
# The rows
# ======================================================================================


def _scales(item: Mapping[str, Any]) -> dict[str, Any]:
    return {**patterned("ut1_parts", [value_of(p) for p in item["ut1_bits"]]),
            **patterned("tt_parts", [value_of(p) for p in item["tt_bits"]])}


def _jd(item: Mapping[str, Any]) -> float:
    return value_of(item["ut1_bits"][0]) + value_of(item["ut1_bits"][1])


def r7_rows(m: Mapping[str, Any]) -> list[dict[str, Any]]:
    return [{"section": "apparent_sidereal_time", "instant_id": i["instant_id"], "sets": i["sets"], **_scales(i),
             **patterned("value", [value_of(m["sofa"][i["instant_id"]])])} for i in m["items"]]


def r3_rows(m: Mapping[str, Any], version: str, held3: Mapping[tuple[str, str], str]) -> list[dict[str, Any]]:
    rows = []
    for i in m["items"]:
        for condition, _, _ in CONDITIONS:
            hours, tidal = m["plain"][version, condition, i["instant_id"]]
            row = {"section": "sidereal_time", "instant_id": i["instant_id"], "sets": i["sets"], "condition": condition,
                   **patterned("jd_ut", _jd(i)), **patterned("values", [value_of(hours)]),
                   **patterned("tidal_constant_after", value_of(tidal))}
            held = held3.get((i["instant_id"], condition))
            if held is not None:
                row.update(patterned("held_values", [value_of(held)]), same_bits_as_held=held == hours)
            rows.append(row)
    return rows


def r3_control_rows(m: Mapping[str, Any], version: str) -> list[dict[str, Any]]:
    rows = []
    for i in m["items"]:
        for condition, _, word in CONDITIONS:
            key = (version, condition, i["instant_id"])
            w = m["witnessed"][key]
            rows.append({"section": "witnessed", "instant_id": i["instant_id"], "condition": condition,
                         **patterned("jd_ut", _jd(i)), "moon_word": word, "moon_returned_flag": w["flag"],
                         "moon_source_bits_of_the_flag": w["flag"] & SOURCE_BITS,
                         **patterned("moon", [value_of(x) for x in w["moon"]]),
                         **patterned("tidal_constant", [value_of(x) for x in w["tidal"]]),
                         **patterned("values", [value_of(w["hours"])]),
                         "same_bits_as_section": w["hours"] == m["plain"][key][0]})
    for i in m["items"]:
        for condition, _, _ in CONDITIONS:
            key = (version, condition, i["instant_id"])
            position, hours, tidal = m["permuted"][key]
            rows.append({"section": "permuted", "instant_id": i["instant_id"], "condition": condition,
                         "read_at_position": position, **patterned("jd_ut", _jd(i)),
                         **patterned("values", [value_of(hours)]),
                         **patterned("tidal_constant_after", value_of(tidal)),
                         "same_bits_as_section": hours == m["plain"][key][0]})
    for p in m["five"]:
        for condition, _, _ in CONDITIONS:
            given, straight = m["exchanged"][version, condition, p["pair_id"]], m["plain"][version, condition,
                                                                                           p["pair_id"]][0]
            difference = circular_degrees(15.0 * value_of(given), 15.0 * value_of(straight))
            low, high = base.EXCHANGED_RANGE_DEGREES
            if not low <= abs(difference) <= high:
                raise Refusal(f"the exchanged pair {p['pair_id']} ({version}, {condition}) differs by {difference} "
                              f"degree, outside {base.EXCHANGED_RANGE_DEGREES}")
            rows.append({"section": "exchanged", "instant_id": p["pair_id"], "condition": condition,
                         **patterned("jd_given", base.jd_tt_of(p)), **patterned("values", [value_of(given)]),
                         **patterned("section_values", [value_of(straight)]), "difference_degrees": difference})
    if version == FIRST:
        condition = CONDITIONS[0][0]
        for instant_id, hours in m["route"].items():
            rows.append({"section": "other_route", "instant_id": instant_id, "condition": condition,
                         **patterned("values", [value_of(hours)]),
                         "same_bits_as_section": hours == m["plain"][version, condition, instant_id][0]})
    return rows


def civil_rows(m: Mapping[str, Any]) -> list[dict[str, Any]]:
    return [{"section": "civil_instants", "civil_id": c["civil_id"], "version": c["version"],
             "condition": c["condition"], "instant_id": c["instant_id"], "date": list(c["date"]),
             **patterned("hour", c["hour"]), "time_difference_word": {n: w for n, _, w in CONDITIONS}[c["condition"]],
             **patterned("ut1", value_of(c["ut1"])), **patterned("time_difference_days", value_of(c["offset"])),
             **patterned("tt", value_of(c["tt"])), **patterned("values", [value_of(c["hours"])]),
             **patterned("tidal_constant_after", value_of(c["tidal"]))} for c in m["civil"]]


def control_summary(m: Mapping[str, Any], version: str, rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """What the controls show, counted from the bits."""
    counts: dict[str, int] = {}
    differing: dict[str, int] = {}
    for r in rows:
        counts[r["section"]] = counts.get(r["section"], 0) + 1
        if "same_bits_as_section" in r:
            differing[r["section"]] = differing.get(r["section"], 0) + (not r["same_bits_as_section"])
    absent, present = CONDITIONS[0], CONDITIONS[1]
    ids = [i["instant_id"] for i in m["items"]]
    witnesses = [(m["witnessed"][version, absent[0], k], m["witnessed"][version, present[0], k]) for k in ids]
    return {"rows_by_section": counts, "rows_whose_bits_differ": differing,
            "instants_whose_two_conditions_differ": sum(
                m["plain"][version, absent[0], k][0] != m["plain"][version, present[0], k][0] for k in ids),
            "witness": {"instants": len(ids),
                        "sources_as_asked": sum(a["flag"] & SOURCE_BITS == absent[2]
                                                and b["flag"] & SOURCE_BITS == present[2] for a, b in witnesses),
                        "values_differ": sum(a["moon"] != b["moon"] for a, b in witnesses)},
            "witnessed_processes_with_one_tidal_constant": {
                c: sum(len(set(m["witnessed"][version, c, k]["tidal"])) == 1 for k in ids)
                for c, _, _ in CONDITIONS}}


# ======================================================================================
# Inputs, headers, the run
# ======================================================================================


def require_second(archive: Path, library: Path, record: Path) -> dict[str, Any]:
    """The second version's build record, ⛔ refused unless it names the pinned archive and the library on disk."""
    if sha256_file(archive) != SECOND_ARCHIVE["sha256"]:
        raise Refusal("the second version's archive is not the pinned one")
    out = json.loads(record.read_text(encoding="utf-8"))
    if out.get("archive_sha256") != SECOND_ARCHIVE["sha256"]:
        raise Refusal("the second version's build record names another archive")
    if out.get("library_sha256") != sha256_file(library):
        raise Refusal("the second version's library is not the one its build record names")
    return out


def oracle_of(version: str, data_files: Mapping[str, Any], second: Mapping[str, Any], binding: str) -> dict[str, Any]:
    called = ({"binding": "pyswisseph", "version": binding} if version == FIRST else
              {"route": "ctypes, by the signatures of the programmer's documentation",
               "archive": dict(SECOND_ARCHIVE), "build": dict(second)})
    return {"implementation": "Swiss Ephemeris", "library_version": version,
            "library_version_from": "the library itself, asked in every process",
            "called_via": called, "entry_point": "sidtime(jd)",
            "returned_flag": "none: the entry point returns one number and no flag word",
            "isolation": "every reading is made in a fresh -I interpreter of its own; the calls are written down "
                         "there, arguments in bits, and admitted only if exactly the declared ones",
            "data_files": dict(data_files),
            "empty_directory": "a directory made for the run, empty before and after it", "host": host_record()}


CALLS = {
    "plain": "set_ephe_path(path), sidtime(jd), get_tid_acc()",
    "witnessed": "close(), set_ephe_path(path), get_tid_acc(), calc_ut(jd, MOON, word), close(), set_ephe_path(path), "
                 "get_tid_acc(), sidtime(jd), get_tid_acc()",
    "permuted": "close(), set_ephe_path(path), then sidtime(jd), get_tid_acc() at every instant in the permuted order",
    "exchanged": "as plain, at the TT parts added once in binary64",
    "other_route": "as plain, the first version's own binary called as the second version is; files_absent",
    "civil": "close(), set_ephe_path(path), julday(y, m, d, hour, 1), deltat_ex(ut1, word), sidtime(ut1), "
             "get_tid_acc(); ut1 is julday's return, read first in a process of its own; TT = ut1 + deltat_ex's "
             "return, added once in binary64",
}


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    for name in ("--sofa-build", "--sofa-source", "--sofa-tarball", "--licence", "--terms-page", "--instants",
                 "--ephe-path", "--held-r7", "--held-r3", "--second-archive", "--second-library", "--second-record",
                 "--out"):
        parser.add_argument(name, required=True, type=Path)
    for name in ("--instants-sha256", "--instants-section"):
        parser.add_argument(name, required=True)
    parser.add_argument("--workers", type=int, default=8)
    args = parser.parse_args(argv)

    generator = generator_for(HERE / Path(SCRIPT).name)
    print(describe_reserved_names())
    r3_paths = {v: (OUT_DIR / f"r3-sidereal-time-{v.replace('.', '-')}.jsonl",
                    OUT_DIR / f"r3-sidereal-time-{v.replace('.', '-')}-controls.jsonl") for v in VERSIONS}
    for path in (R7_PATH, CIVIL_PATH, *(p for two in r3_paths.values() for p in two)):
        if (args.out / path).exists():
            raise Refusal(f"{path} exists; a record is never overwritten")
    for path, pin, what in ((args.sofa_tarball, base.TARBALL_SHA256, "the distribution"),
                            (args.licence, base.LICENCE_SHA256, "the licence text"),
                            (args.terms_page, base.TERMS_PAGE_SHA256, "the terms page")):
        if sha256_file(path) != pin:
            raise Refusal(f"{what} is not the one read and pinned; read it again first")
    build = base.read_build(args.sofa_build, args.sofa_source)
    _, binding = base.require_binding()
    data_files = base.require_data_directory(args.ephe_path)
    second = require_second(args.second_archive, args.second_library, args.second_record)
    section, source = base.section_tt(args.instants, args.instants_sha256, args.instants_section)
    pairs = base.plan_pairs(section)
    held7, held3 = held_readings(args.held_r7, args.held_r3)
    import swisseph

    with tempfile.TemporaryDirectory() as root:
        empty, work, native = (Path(root) / n for n in ("empty", "work", "native"))
        for d in (empty, work, native):
            d.mkdir()
        binary, driver = base.build_driver(args.sofa_build, args.sofa_source, native)

        def sofa(arguments: Sequence[Sequence[str]]) -> list[str]:
            first = base.run_driver(binary, arguments)
            if first != base.run_driver(binary, arguments):
                raise Refusal("the driver's two runs over the same instants are not the same bits")
            return [a["apparent_sidereal_time"] for a in first]

        library = Library({"empty_directory": str(empty), "data_files": str(args.ephe_path.resolve())},
                          {FIRST: None, SECOND: str(args.second_library.resolve())})
        m = measure(pairs, held7, held3, library=library, readers=Readers(str(work), args.workers, run_child),
                    sofa=sofa, route_library=str(Path(swisseph.__file__).resolve()))
        base.require_empty(empty, "empty directory")
        base.require_empty(work, "work directory")
        if sha256_file(args.second_library) != second["library_sha256"]:
            raise Refusal("the second version's library changed during the run")

    sets: dict[str, int] = {}
    for i in m["items"]:
        for name in i["sets"]:
            sets[name] = sets.get(name, 0) + 1
    request = {
        "instants": {
            "count": len(m["items"]), "by_set": sets, "pairs_file": dict(source),
            "pairs": "the pairs of generators/sidereal_time_sections.py, by their bits",
            "other_instants": "one number t: jd = t; ut1_parts (t, 0), tt_parts (t, 0.0008). ⚠ A stated pair, not a "
                              "claim about any difference between the two scales",
            "halving": {"rule": " ".join((halve.__doc__ or "").split()), "condition": CONDITIONS[0][0],
                        "ends": {f"from_{era}": [a, b] for era, (a, b, _) in INTERVALS.items()}},
            "grids": m["grids"], "grid_rule": "centre + i / steps_per_day, i = -steps_each_side .. steps_each_side",
            "course": {"first": "2049-06-01", "step_days": COURSE[2], "count": m["course"]}},
        "conditions": [{"condition": c, "path": p, "word": w} for c, p, w in CONDITIONS], "calls": dict(CALLS),
        "regenerate": f"{SCRIPT} (its docstring's usage)"}
    notes = ["⛔ Recorder, never explainer.", "⛔ reference_only, with no band; nothing is judged."]
    common = {"fixture_kind": "numeric_pin", "generator": generator, "generated": today(), "notes": notes}
    files: list[tuple[Path, Header, list[dict[str, Any]], list[str]]] = []
    sofa_oracle = base.sofa_oracle(build, driver)
    sofa_oracle["routines"] = [{"section": "apparent_sidereal_time", "routine": "iauGst06a",
                                "arguments": "ut1a, ut1b, tta, ttb"}]
    files.append((R7_PATH, Header(
        reference="R7", title="Greenwich apparent sidereal time by the IAU 2006/2000A models, as the IAU SOFA library "
                              "computes it, about two dates and between 2049 and 2150",
        oracle=sofa_oracle, request=request, classification={"apparent_sidereal_time": {"class": "reference_only"}},
        section_units={"apparent_sidereal_time": {"value": ["radian"]}},
        row_schema={"section": "apparent_sidereal_time", "instant_id": "the instant's name in every file of the run",
                    "sets": "the sets the instant belongs to", "ut1_parts": "the two-part UT1 handed",
                    "tt_parts": "the two-part TT handed", "value": "iauGst06a's return, radians"},
        summary={"instants": len(m["items"])}, **common), r7_rows(m), ["apparent_sidereal_time"]))
    for version in VERSIONS:
        oracle = oracle_of(version, data_files, second, binding)
        halvings = [{"interval": era, **h} for era, h in m["halvings"][version].items()]
        main_rows, control_rows = r3_rows(m, version, held3), r3_control_rows(m, version)
        held_differ = sum(r.get("same_bits_as_held") is False for r in main_rows)
        summary = control_summary(m, version, control_rows)
        files.append((r3_paths[version][0], Header(
            reference="R3", title=f"Sidereal time as version {version} of the ephemeris library returns it, about two "
                                  "dates and between 2049 and 2150",
            oracle=oracle, request=request, classification={"sidereal_time": {"class": "reference_only"}},
            row_schema={"section": "sidereal_time", "instant_id": "the instant's name in every file of the run",
                        "sets": "the sets the instant belongs to", "condition": "`request.conditions`",
                        "jd_ut": "the one argument handed", "values": "sidtime's return, hours",
                        "tidal_constant_after": "get_tid_acc's return after the reading",
                        "held_values": "the pairs: the recorded reading of version 2.10.03 at the same argument",
                        "same_bits_as_held": "the bits are the recorded reading's"},
            summary={"instants": len(m["items"]), "halvings": halvings,
                     "pairs_whose_bits_are_not_the_held_ones": held_differ}, **common), main_rows, ["sidereal_time"]))
        sections = list(summary["rows_by_section"])
        files.append((r3_paths[version][1], Header(
            reference="R3", title=f"Controls of the sidereal time that version {version} of the ephemeris library "
                                  "returns: witnessed, permuted, exchanged",
            oracle=oracle, request={**request, "permutation_seed": PERMUTATION_SEED},
            classification={s: {"class": "reference_only"} for s in sections},
            row_schema={"section": " | ".join(sections), "instant_id": "the section's instant",
                        "condition": "`request.conditions`", "jd_ut": "the one argument handed to sidtime",
                        "moon_returned_flag": "calc_ut's returned flag; its ephemeris bits stand beside it",
                        "moon": "calc_ut's six numbers", "tidal_constant": "get_tid_acc's three returns, in order",
                        "values": "sidtime's return, hours", "same_bits_as_section": "the bits are the section's",
                        "read_at_position": "permuted: the reading's position in its interpreter",
                        "jd_given": "exchanged: the one argument handed",
                        "section_values": "exchanged: the section's reading at the pair",
                        "difference_degrees": "exchanged: (values - section_values) x 15, on the circle"},
            summary=summary, **common), control_rows, sections))
        print(f"{version}: " + json.dumps({**summary, "held_differ": held_differ}))
        for h in halvings:
            print(f"{version}: " + json.dumps(h))
    oracle = oracle_of(FIRST, data_files, second, binding)
    rows = civil_rows(m)
    files.append((CIVIL_PATH, Header(
        reference="R3", title="Two civil instants: the day number, the time difference and the sidereal time as two "
                              "versions of the ephemeris library return them",
        oracle={**oracle, "library_version": list(VERSIONS), "library_version_from": "each row's `version`",
                "called_via": {"first_version": oracle["called_via"],
                               "second_version": oracle_of(SECOND, data_files, second, binding)["called_via"]}},
        request=request, classification={"civil_instants": {"class": "reference_only"}},
        row_schema={"section": "civil_instants", "civil_id": "the label: c<yyyymmdd>_<hhmm>, UT",
                    "instant_id": "the IAU library's row at just this UT1 and TT",
                    "time_difference_word": "the ephemeris bit handed to deltat_ex", "ut1": "julday's return",
                    "time_difference_days": "deltat_ex's return", "tt": "ut1 + time_difference_days",
                    "values": "sidtime's return at ut1, hours"},
        summary={"rows_by_section": {"civil_instants": len(rows)}}, **common), rows, ["civil_instants"]))
    for path, header, rows_, sections in files:
        check_jsonl(args.out / path, header, rows_, declared_sections=sections)
    for path, header, rows_, sections in files:
        write_jsonl(args.out / path, header, rows_, declared_sections=sections)
        print(f"wrote {len(rows_)} rows -> {args.out / path} (sha256 {sha256_file(args.out / path)})")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Refusal as exc:
        print(f"REFUSED: {exc}", file=sys.stderr)
        raise SystemExit(2)
