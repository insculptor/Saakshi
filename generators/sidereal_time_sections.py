"""Greenwich sidereal time, two sections: the IAU's library (R7) and the ephemeris library (R3), at stated pairs.

What is recorded, at 651 stated pairs of a two-part UT1 and a two-part TT, every part as bits:

1. **R7, the IAU SOFA library** (the pinned release, from a build of its own distribution), by the routines' published
   names: ``iauGst06a(UT1, TT)``, the quantity asked for, and beside it, *reference only, to locate a difference*,
   ``iauEra00(UT1)``, ``iauGmst06(UT1, TT)`` and ``iauEe06a(TT)``. Radians, value and bits: 651 rows per routine.
   A driver committed beside this file (``native/sidereal_time_at.c``) is compiled against the given build and run
   as one fresh child, twice; ⛔ the two answer sets must be the same bits.
2. **R3, the ephemeris library**: ``sidtime(jd)``, ``jd`` = the UT1's two parts added once in binary64, recorded by
   its bits. Hours, value and bits. Under two conditions, ``files_absent`` (an empty directory on the path) and
   ``files_present`` (the pinned data files on the path), ⭐ every reading one call in its own fresh ``-I``
   interpreter, admitted only if the calls it made are exactly the declared ones: 651 x 2 readings.

⭐ **The pairs.** TT = the two parts of each row of one section of a numeric pin named by its digest, taken by their
bits, in the file's order. UT1 = (the same day part, the TT fraction - 0.0008), one binary64 subtraction: ⚠ a stated
pair, not a claim about any difference between the two scales. Then three dates (1900-06-01, 2000-01-01,
2100-06-01), each at every 30 minutes of its day: TT = (the date's 0h Julian day, k / 48, one binary64 division),
k = 0 .. 47, and UT1 formed from it by the same subtraction.

⭐ **The ephemeris library's entry point returns no flag.** What stands in for one is a controls file, beside the
section, holding: a warm run (one interpreter per condition, every reading in plan order); a permuted run (the same,
in a stated permutation); the same reading after an unrelated call that changes the library's state (``calc_ut`` of
the Moon at another instant, in a fresh interpreter); the readings an earlier record holds, read again; and, as in the
R7 controls file, UT1 and TT exchanged on five pairs. Each control row says whether its bits are those of the
section's reading. ⛔ The exchanged pairs must differ from the section by between 0.2 and 0.4 degree, the request's
condition for that control; otherwise nothing is written.

⛔ **No band, no class but** ``reference_only``, **no budget row, no verdict.** ⛔ **Recorder, never explainer.**
Nothing here says how either library computes anything.

⛔ Refused before any reading: a dirty or commitless tree; an output that exists; a distribution, licence text or terms
page that is not the pinned one; a build whose record does not match it; a binding or library that is not the pinned
version; a data directory that is not exactly the pinned set; an input file whose digest is not the one given.

Usage (a clean tree; the binding of ``requirements.txt``):
    python generators/sidereal_time_sections.py --sofa-build DIR --sofa-source DIR --sofa-tarball FILE \\
        --licence FILE --terms-page FILE --instants FILE --instants-sha256 HEX --instants-section NAME \\
        --ephe-path DIR --earlier-readings FILE --earlier-readings-sha256 HEX --out DIR [--workers N]
"""

from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import math
import os
import random
import struct
import subprocess
import sys
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor
from importlib.metadata import PackageNotFoundError
from importlib.metadata import version as _distribution_version
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

HERE = Path(__file__).resolve().parent
sys.dont_write_bytecode = True
if str(HERE.parent / "src") not in sys.path:
    sys.path.insert(0, str(HERE.parent / "src"))

from saakshi.fixture import (Header, bits, check_jsonl, describe_reserved_names, redact_environment,  # noqa: E402
                             write_jsonl)
from saakshi.provenance import generator_for, host_record, today  # noqa: E402

SCRIPT = "generators/sidereal_time_sections.py"
DRIVER_SOURCE = HERE / "native" / "sidereal_time_at.c"
DRIVER_CFLAGS: tuple[str, ...] = ("-pedantic", "-Wall", "-O")
DRIVER_VERSION_LINE = "V sidereal_time_at 1"

OUT_DIR = Path("sidereal-time")
R7_PATH = OUT_DIR / "r7-sidereal-time.jsonl"
R7_CONTROLS_PATH = OUT_DIR / "r7-sidereal-time-controls.jsonl"
R3_PATH = OUT_DIR / "r3-sidereal-time.jsonl"
R3_CONTROLS_PATH = OUT_DIR / "r3-sidereal-time-controls.jsonl"

#: ⛔ The IAU distribution, its licence text as it ships, and the publisher's terms page, each as read and pinned.
RELEASE = "2023-10-11"
TARBALL_SHA256 = "d9c10833cae8b4d9361a0ffda31ec361fd1262362025bec4d4e51a880150ace2"
LICENCE_SHA256 = "ffe5460c057a4765e6ca7cf30b50e9f1306e84640e8ec9c05566bbad2c96c994"  # doc/copyr.lis
TERMS_PAGE_SHA256 = "bb6bb7787bf2619cfbeb79bbc648fb0c7a63c0aa629f6a2245f4f61294f1911d"
ACKNOWLEDGEMENT = ("Software Routines from the IAU SOFA Collection were used. Copyright © International Astronomical "
                   "Union Standards of Fundamental Astronomy (http://www.iausofa.org)")

#: ⛔ The binding and library this file was written against, and the binding's constants it uses.
BINDING_PIN = "2.10.3.2"
LIBRARY_PIN = "2.10.03"
CONSTANTS: dict[str, int] = {"FLG_SWIEPH": 2, "FLG_MOSEPH": 4, "MOON": 1}
DATA_FILES: tuple[str, ...] = ("seas_18.se1", "semo_18.se1", "sepl_18.se1")

#: ``(name, path state, ephemeris bit of the unrelated call)``.
CONDITIONS: tuple[tuple[str, str, str], ...] = (
    ("files_absent", "empty_directory", "FLG_MOSEPH"),
    ("files_present", "data_files", "FLG_SWIEPH"),
)

#: The routines of section 1, each with the arguments it is handed and its role.
R7_SECTIONS: dict[str, dict[str, str]] = {
    "apparent_sidereal_time": {"routine": "iauGst06a", "arguments": "ut1a, ut1b, tta, ttb",
                               "role": "the quantity asked for"},
    "earth_rotation_angle": {"routine": "iauEra00", "arguments": "ut1a, ut1b",
                             "role": "reference only, to locate a difference"},
    "mean_sidereal_time": {"routine": "iauGmst06", "arguments": "ut1a, ut1b, tta, ttb",
                           "role": "reference only, to locate a difference"},
    "equation_of_the_equinoxes": {"routine": "iauEe06a", "arguments": "tta, ttb",
                                  "role": "reference only, to locate a difference"},
}
R7_FIELDS = ("ut1a", "ut1b", "tta", "ttb", "apparent_sidereal_time", "earth_rotation_angle", "mean_sidereal_time",
             "equation_of_the_equinoxes")

#: ⭐ The pairs' rule, as numbers.
UT1_OFFSET_DAYS = 0.0008
DAY_DATES: tuple[tuple[int, int, int], ...] = ((1900, 6, 1), (2000, 1, 1), (2100, 6, 1))
STEPS_PER_DAY = 48

#: The five pairs the exchange control is read at, by position in the plan: the first, middle and last of the
#: section's, the first of the first date and the last of the last date.
EXCHANGED_POSITIONS: tuple[int, ...] = (0, 253, 506, 507, 650)
#: ⛔ The request's condition for the exchange control, in degrees, on the circle.
EXCHANGED_RANGE_DEGREES: tuple[float, float] = (0.2, 0.4)

#: The unrelated call: the Moon at 1950-01-01 0h UT, under the condition's ephemeris bit.
UNRELATED_JD_UT = 2433282.5
#: The permuted run's order: a shuffle of the plan's positions by this seed (Python's ``random.Random``).
PERMUTATION_SEED = 20261220

CHILD_TIMEOUT_SECONDS = 120


class Refusal(Exception):
    """A condition under which nothing may be written."""


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def value_of(pattern: str) -> float:
    return struct.unpack(">d", bytes.fromhex(pattern))[0]


def circular_degrees(a_degrees: float, b_degrees: float) -> float:
    """``a - b`` on the circle, in (-180, 180]."""
    d = math.fmod(a_degrees - b_degrees, 360.0)
    if d > 180.0:
        d -= 360.0
    elif d <= -180.0:
        d += 360.0
    return d


# ======================================================================================
# The pairs
# ======================================================================================


def section_tt(path: Path, expected_sha256: str, section: str) -> tuple[list[list[str]], dict[str, Any]]:
    """The two TT parts of every row of one section of a numeric pin, by their bits, in the file's order.

    ⛔ Refused unless the digest is the one given, every part's decimal and pattern are the same number, no two rows
    share their parts, and the section has a row.
    """
    data = path.read_bytes()
    actual = hashlib.sha256(data).hexdigest()
    if actual != expected_sha256:
        raise Refusal(f"the instants file's sha256 is {actual}, not {expected_sha256}")
    lines = data.decode("utf-8").splitlines()
    header = json.loads(lines[0]) if lines else {}
    out: list[list[str]] = []
    seen: set[tuple[str, str]] = set()
    for number, line in enumerate(lines[1:], start=2):
        row = json.loads(line)
        if row.get("record") != "row" or row.get("section") != section:
            continue
        parts, patterns = row.get("tt_parts"), row.get("tt_parts_bits")
        if not (isinstance(parts, list) and isinstance(patterns, list) and len(parts) == len(patterns) == 2):
            raise Refusal(f"instants line {number}: not two TT parts with two patterns")
        for value, pattern in zip(parts, patterns):
            if not isinstance(value, float) or not isinstance(pattern, str) or bits(value) != pattern:
                raise Refusal(f"instants line {number}: a TT part and its pattern are different numbers")
        key = (patterns[0], patterns[1])
        if key in seen:
            raise Refusal(f"instants line {number}: a second row with the same TT parts")
        seen.add(key)
        out.append(list(patterns))
    if not out:
        raise Refusal(f"the instants file has no row in section {section!r}")
    generator = header.get("generator") if isinstance(header.get("generator"), dict) else {}
    return out, {"file_sha256": actual, "section": section, "rows": len(out),
                 "file_generator": {k: generator.get(k) for k in ("repo", "script", "commit")},
                 "file_reference": header.get("reference")}


def jd_of_date(date: tuple[int, int, int]) -> float:
    return 2440587.5 + (datetime.date(*date) - datetime.date(1970, 1, 1)).days


def pair_of(tt: Sequence[str], pair_id: str, origin: str) -> dict[str, Any]:
    """⭐ UT1 = (TT's day part, TT's fraction - 0.0008), one binary64 subtraction."""
    tt1, tt2 = value_of(tt[0]), value_of(tt[1])
    ut2 = tt2 - UT1_OFFSET_DAYS
    return {"pair_id": pair_id, "origin": origin, "ut1_bits": [bits(tt1), bits(ut2)], "tt_bits": [tt[0], tt[1]]}


def plan_pairs(section: Sequence[Sequence[str]]) -> list[dict[str, Any]]:
    pairs = [pair_of(tt, f"s{k:03d}", "section") for k, tt in enumerate(section)]
    for date in DAY_DATES:
        day = jd_of_date(date)
        for k in range(STEPS_PER_DAY):
            minutes = 30 * k
            pairs.append(pair_of([bits(day), bits(k / float(STEPS_PER_DAY))],
                                 f"d{date[0]:04d}{date[1]:02d}{date[2]:02d}_{minutes // 60:02d}{minutes % 60:02d}",
                                 "day"))
    ids = [p["pair_id"] for p in pairs]
    if len(set(ids)) != len(ids):
        raise Refusal("two pairs with one id")
    return pairs


def jd_ut_of(pair: Mapping[str, Any]) -> float:
    """⭐ The ephemeris library's one argument: the UT1's two parts added once in binary64."""
    return value_of(pair["ut1_bits"][0]) + value_of(pair["ut1_bits"][1])


def jd_tt_of(pair: Mapping[str, Any]) -> float:
    return value_of(pair["tt_bits"][0]) + value_of(pair["tt_bits"][1])


def scales(pair: Mapping[str, Any]) -> dict[str, Any]:
    return {"pair_id": pair["pair_id"], "origin": pair["origin"],
            "ut1_parts": [value_of(p) for p in pair["ut1_bits"]], "ut1_parts_bits": list(pair["ut1_bits"]),
            "tt_parts": [value_of(p) for p in pair["tt_bits"]], "tt_parts_bits": list(pair["tt_bits"])}


# ======================================================================================
# Section 1: the IAU library
# ======================================================================================


def read_build(build: Path, source: Path) -> dict[str, Any]:
    """The library's build record, ⛔ refused unless it names the pinned distribution, its archive is the one on
    disk, and the headers it was built with are the ones the driver will be compiled against."""
    record = json.loads((build / "build-record.json").read_text(encoding="utf-8"))
    if record.get("tarball_sha256") != TARBALL_SHA256:
        raise Refusal("the build record names another distribution")
    if record.get("archive_sha256") != sha256_file(build / "lib" / "libsofa_c.a"):
        raise Refusal("the library archive on disk is not the one the build record names")
    for name, digest in record["header_sha256"].items():
        if sha256_file(source / name) != digest:
            raise Refusal(f"the header {name} is not the one the library was built with")
    if record.get("validation_last_line") != "t_sofa_c validation successful":
        raise Refusal("the build's own validation did not report success")
    return {**{k: v for k, v in record.items() if k not in ("sources", "header_sha256")},
            "headers": [{"file": f, "sha256": d} for f, d in record["header_sha256"].items()],
            "sources": [{"file": f, "sha256": d} for f, d in record["sources"].items()]}


def build_driver(build: Path, source: Path, work: Path) -> tuple[Path, dict[str, Any]]:
    binary = work / "sidereal_time_at"
    command = ["cc", *DRIVER_CFLAGS, f"-I{source}", str(DRIVER_SOURCE), str(build / "lib" / "libsofa_c.a"), "-lm",
               "-o", str(binary)]
    done = subprocess.run(command, capture_output=True, text=True, check=False)
    if done.returncode != 0:
        raise Refusal(f"the driver did not build: {done.stderr[-600:]}")
    compiler = subprocess.run(["cc", "--version"], capture_output=True, text=True, check=True).stdout.splitlines()[0]
    return binary, {"source": {"path": "generators/native/sidereal_time_at.c", "sha256": sha256_file(DRIVER_SOURCE)},
                    "cflags": list(DRIVER_CFLAGS), "compiler": compiler, "binary_sha256": sha256_file(binary)}


def run_driver(binary: Path, arguments: Sequence[Sequence[str]]) -> list[dict[str, str]]:
    """One fresh child for every line given; ⛔ every answer held to the four arguments it was handed, bit for bit."""
    done = subprocess.run([str(binary)], input="".join(" ".join(a) + "\n" for a in arguments), capture_output=True,
                          text=True, check=False, timeout=600)
    lines = done.stdout.splitlines()
    if done.returncode != 0 or not lines or lines[0] != DRIVER_VERSION_LINE:
        raise Refusal(f"the driver stopped (exit {done.returncode}): {(lines[-1] if lines else done.stderr)[:200]}")
    out = []
    for given, line in zip(arguments, lines[1:]):
        parts = line.split()
        if not parts or parts[0] != "T" or len(parts) != 1 + len(R7_FIELDS):
            raise Refusal(f"the driver answered {line[:60]!r}")
        row = dict(zip(R7_FIELDS, parts[1:]))
        if [row["ut1a"], row["ut1b"], row["tta"], row["ttb"]] != list(given):
            raise Refusal("the driver answered for other arguments than those handed")
        for name in R7_SECTIONS:
            if not math.isfinite(value_of(row[name])):
                raise Refusal(f"{name} at {given} is not a finite number")
        out.append(row)
    if len(out) != len(arguments) or len(lines) != 1 + len(arguments):
        raise Refusal(f"{len(lines) - 1} answers for {len(arguments)} lines")
    return out


def in_order(pair: Mapping[str, Any]) -> list[str]:
    return [*pair["ut1_bits"], *pair["tt_bits"]]


def exchanged(pair: Mapping[str, Any]) -> list[str]:
    """⭐ The control: TT handed where UT1 is taken, and UT1 where TT is."""
    return [*pair["tt_bits"], *pair["ut1_bits"]]


def r7_rows(pairs: Sequence[Mapping[str, Any]], answers: Sequence[Mapping[str, str]]) -> list[dict[str, Any]]:
    rows = []
    for pair, a in zip(pairs, answers, strict=True):
        for section in R7_SECTIONS:
            rows.append({"section": section, **scales(pair), "value": [value_of(a[section])],
                         "value_bits": [a[section]]})
    return rows


def r7_exchange_rows(pairs: Sequence[Mapping[str, Any]], straight: Sequence[Mapping[str, str]],
                     swapped: Sequence[Mapping[str, str]]) -> list[dict[str, Any]]:
    rows = []
    for position, a, b in zip(EXCHANGED_POSITIONS, straight, swapped, strict=True):
        pair = pairs[position]
        names = list(R7_SECTIONS)
        difference = circular_degrees(math.degrees(value_of(b["apparent_sidereal_time"])),
                                      math.degrees(value_of(a["apparent_sidereal_time"])))
        low, high = EXCHANGED_RANGE_DEGREES
        if not low <= abs(difference) <= high:
            raise Refusal(f"the exchanged pair {pair['pair_id']} differs by {difference} degree, outside "
                          f"{EXCHANGED_RANGE_DEGREES}")
        rows.append({"section": "exchanged", **scales(pair), "arguments_given": [value_of(x) for x in exchanged(pair)],
                     "arguments_given_bits": exchanged(pair),
                     "value": [value_of(b[n]) for n in names], "value_bits": [b[n] for n in names],
                     "in_order_value": [value_of(a[n]) for n in names], "in_order_value_bits": [a[n] for n in names],
                     "apparent_sidereal_time_difference_degrees": difference})
    return rows


# ======================================================================================
# Section 2: the ephemeris library, one call per fresh interpreter
# ======================================================================================

_CHILD = r"""
import json
import os
import struct
import sys
import types

fresh = "swisseph" not in sys.modules
import swisseph as swe


def enc(x):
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
    if "integer" in x:
        return x["integer"]
    return x["text"]


calls = []


def recorded(name, function):
    def call(*args):
        calls.append({"function": name, "args": [enc(a) for a in args]})
        return function(*args)
    return call


for name in dir(swe):
    member = getattr(swe, name)
    if name.startswith("_") or isinstance(member, (type, types.ModuleType)) or not callable(member):
        continue
    setattr(swe, name, recorded(name, member))

spec = json.loads(sys.stdin.read())
swe.set_ephe_path(spec["path"])
returned = []
for call in spec["calls"]:
    returned.append(enc(getattr(swe, call["function"])(*[dec(a) for a in call["args"]])))
sys.stdout.write(json.dumps({"nonce": os.urandom(16).hex(), "fresh_interpreter": fresh, "calls": calls,
                             "returned": returned}))
"""


def sidtime_call(jd: float) -> dict[str, Any]:
    return {"function": "sidtime", "args": [{"bits": bits(jd)}]}


def unrelated_call(ephemeris_bit: str) -> dict[str, Any]:
    return {"function": "calc_ut", "args": [{"bits": bits(UNRELATED_JD_UT)}, {"integer": CONSTANTS["MOON"]},
                                            {"integer": CONSTANTS[ephemeris_bit]}]}


def declared_calls(spec: Mapping[str, Any]) -> list[dict[str, Any]]:
    return [{"function": "set_ephe_path", "args": [{"text": spec["path"]}]}, *spec["calls"]]


def child_environment() -> dict[str, str]:
    """This process's environment, less every ``SE_`` name the library reads."""
    return {k: v for k, v in os.environ.items() if not k.startswith("SE_")}


def run_child(spec: Mapping[str, Any], work_dir: str) -> dict[str, Any]:
    proc = subprocess.run([sys.executable, "-I", "-c", _CHILD], input=json.dumps(dict(spec)), cwd=work_dir,
                          env=child_environment(), capture_output=True, text=True,
                          timeout=CHILD_TIMEOUT_SECONDS, check=False)
    if proc.returncode != 0:
        raise Refusal(f"a reading child failed ({proc.returncode}): {redact_environment(proc.stderr.strip())[-400:]}")
    return json.loads(proc.stdout)


class Readers:
    """Children several at once; ⛔ each admitted only if fresh, with its own nonce, and its calls the declared ones."""

    def __init__(self, work_dir: str, workers: int, run: Callable[[Mapping[str, Any], str], dict[str, Any]]):
        if workers < 1:
            raise Refusal(f"{workers} children at once")
        self.work_dir, self.workers, self.run = work_dir, workers, run
        self.nonces: set[str] = set()
        self.lock = threading.Lock()

    def admit(self, spec: Mapping[str, Any], result: Mapping[str, Any]) -> list[Any]:
        if result.get("fresh_interpreter") is not True:
            raise Refusal("a reading child had the library loaded before it was asked")
        if result.get("calls") != declared_calls(spec):
            raise Refusal(f"a reading child's calls were {[c.get('function') for c in result.get('calls') or []]}; "
                          f"its spec declares {[c['function'] for c in declared_calls(spec)]}")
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
            return [self.admit(spec, result)
                    for spec, result in zip(specs, pool.map(lambda s: self.run(s, self.work_dir), specs), strict=True)]


def hours_of(returned: Mapping[str, Any]) -> str:
    """⛔ One double, finite, or the reading is refused."""
    if set(returned) != {"bits"}:
        raise Refusal(f"sidtime returned {sorted(returned)}, not one double")
    if not math.isfinite(value_of(returned["bits"])):
        raise Refusal("sidtime returned a number that is not finite")
    return returned["bits"]


def earlier_readings(path: Path, expected_sha256: str) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """The ``sidtime`` readings an earlier record holds: each row whose call is ``sidtime``, by its argument's bits."""
    digest = hashlib.sha256()
    rows: list[dict[str, Any]] = []
    header: dict[str, Any] = {}
    with path.open("rb") as fh:
        for number, raw in enumerate(fh, start=1):
            digest.update(raw)
            if number == 1:
                header = json.loads(raw)
                continue
            if b'"sidtime"' not in raw:
                continue
            row = json.loads(raw)
            call = row.get("call") or {}
            if call.get("function") != "sidtime":
                continue
            args = call.get("args") or []
            values = row.get("values_bits") or []
            if len(args) != 1 or "bits" not in args[0] or len(values) != 1:
                raise Refusal(f"earlier line {number}: not one argument and one value")
            if bits(value_of(args[0]["bits"])) != args[0]["bits"]:
                raise Refusal(f"earlier line {number}: an argument pattern that is not a double's")
            rows.append({"instant_id": row.get("instant_id"), "condition": row.get("condition"),
                         "jd_ut_bits": args[0]["bits"], "earlier_values_bits": values[0]})
    if digest.hexdigest() != expected_sha256:
        raise Refusal(f"the earlier record's sha256 is {digest.hexdigest()}, not {expected_sha256}")
    if not rows:
        raise Refusal("the earlier record holds no sidtime reading")
    unknown = sorted({r["condition"] for r in rows} - {c[0] for c in CONDITIONS})
    if unknown:
        raise Refusal(f"the earlier record names conditions {unknown}")
    oracle = header.get("oracle") if isinstance(header.get("oracle"), dict) else {}
    generator = header.get("generator") if isinstance(header.get("generator"), dict) else {}
    return rows, {"file_sha256": expected_sha256, "readings": len(rows),
                  "file_generator": {k: generator.get(k) for k in ("repo", "script", "commit")},
                  "file_generated": header.get("generated"),
                  "file_library_version": oracle.get("library_version"),
                  "file_binding": oracle.get("called_via")}


def permutation(n: int) -> list[int]:
    order = list(range(n))
    random.Random(PERMUTATION_SEED).shuffle(order)
    return order


def measure_library(pairs: Sequence[Mapping[str, Any]], earlier: Sequence[Mapping[str, Any]], *,
                    paths: Mapping[str, str], readers: Readers) -> dict[str, Any]:
    """Every reading of section 2 and of its controls. Returns the bits, keyed by what was read."""
    jds = [jd_ut_of(p) for p in pairs]
    fresh_specs, unrelated_specs, exchanged_specs, earlier_specs = [], [], [], []
    for condition, path_state, bit in CONDITIONS:
        path = paths[path_state]
        fresh_specs += [{"path": path, "calls": [sidtime_call(jd)]} for jd in jds]
        unrelated_specs += [{"path": path, "calls": [unrelated_call(bit), sidtime_call(jd)]} for jd in jds]
        exchanged_specs += [{"path": path, "calls": [sidtime_call(jd_tt_of(pairs[k]))]} for k in EXCHANGED_POSITIONS]
    for row in earlier:
        path = paths[{c[0]: c[1] for c in CONDITIONS}[row["condition"]]]
        earlier_specs.append({"path": path, "calls": [sidtime_call(value_of(row["jd_ut_bits"]))]})
    order = permutation(len(jds))
    warm_specs = [{"path": paths[ps], "calls": [sidtime_call(jd) for jd in jds]} for _, ps, _ in CONDITIONS]
    permuted_specs = [{"path": paths[ps], "calls": [sidtime_call(jds[k]) for k in order]} for _, ps, _ in CONDITIONS]
    n = len(jds)
    fresh = [hours_of(r[0]) for r in readers.take(fresh_specs)]
    unrelated = [hours_of(r[1]) for r in readers.take(unrelated_specs)]
    swapped = [hours_of(r[0]) for r in readers.take(exchanged_specs)]
    again = [hours_of(r[0]) for r in readers.take(earlier_specs)] if earlier_specs else []
    warm = [[hours_of(x) for x in r] for r in readers.take(warm_specs)]
    permuted_back = []
    for answers in readers.take(permuted_specs):
        by_position = [""] * n
        for k, answer in zip(order, answers, strict=True):
            by_position[k] = hours_of(answer)
        permuted_back.append(by_position)
    by_condition = {}
    for c, (condition, _, _) in enumerate(CONDITIONS):
        by_condition[condition] = {
            "fresh": fresh[c * n:(c + 1) * n], "after_unrelated_call": unrelated[c * n:(c + 1) * n],
            "warm": warm[c], "permuted": permuted_back[c],
            "exchanged": swapped[c * len(EXCHANGED_POSITIONS):(c + 1) * len(EXCHANGED_POSITIONS)]}
    return {"by_condition": by_condition, "earlier": again, "order": order}


def r3_rows(pairs: Sequence[Mapping[str, Any]], measured: Mapping[str, Any]) -> list[dict[str, Any]]:
    rows = []
    for k, pair in enumerate(pairs):
        jd = jd_ut_of(pair)
        for condition, _, _ in CONDITIONS:
            h = measured["by_condition"][condition]["fresh"][k]
            rows.append({"section": "sidereal_time", **scales(pair), "condition": condition, "jd_ut": jd,
                         "jd_ut_bits": bits(jd), "values": [value_of(h)], "values_bits": [h]})
    return rows


def r3_control_rows(pairs: Sequence[Mapping[str, Any]], earlier: Sequence[Mapping[str, Any]],
                    measured: Mapping[str, Any]) -> list[dict[str, Any]]:
    rows = []
    order_position = {k: i for i, k in enumerate(measured["order"])}
    for section in ("warm", "permuted", "after_unrelated_call"):
        for k, pair in enumerate(pairs):
            jd = jd_ut_of(pair)
            for condition, _, _ in CONDITIONS:
                got = measured["by_condition"][condition]
                h = got[section][k]
                row = {"section": section, "pair_id": pair["pair_id"], "condition": condition, "jd_ut": jd,
                       "jd_ut_bits": bits(jd), "values": [value_of(h)], "values_bits": [h],
                       "same_bits_as_section": h == got["fresh"][k]}
                if section == "permuted":
                    row["read_at_position"] = order_position[k]
                rows.append(row)
    for i, k in enumerate(EXCHANGED_POSITIONS):
        pair = pairs[k]
        jd_tt = jd_tt_of(pair)
        for condition, _, _ in CONDITIONS:
            got = measured["by_condition"][condition]
            h, straight = got["exchanged"][i], got["fresh"][k]
            difference = circular_degrees(15.0 * value_of(h), 15.0 * value_of(straight))
            low, high = EXCHANGED_RANGE_DEGREES
            if not low <= abs(difference) <= high:
                raise Refusal(f"the exchanged pair {pair['pair_id']} ({condition}) differs by {difference} degree, "
                              f"outside {EXCHANGED_RANGE_DEGREES}")
            rows.append({"section": "exchanged", **scales(pair), "condition": condition,
                         "jd_given": jd_tt, "jd_given_bits": bits(jd_tt), "values": [value_of(h)], "values_bits": [h],
                         "section_values": [value_of(straight)], "section_values_bits": [straight],
                         "difference_degrees": difference})
    for row, h in zip(earlier, measured["earlier"], strict=True):
        jd = value_of(row["jd_ut_bits"])
        rows.append({"section": "earlier_record", "earlier_instant_id": row["instant_id"],
                     "condition": row["condition"], "jd_ut": jd, "jd_ut_bits": row["jd_ut_bits"],
                     "values": [value_of(h)], "values_bits": [h],
                     "earlier_values": [value_of(row["earlier_values_bits"])],
                     "earlier_values_bits": [row["earlier_values_bits"]],
                     "same_bits_as_earlier": h == row["earlier_values_bits"]})
    return rows


# ======================================================================================
# Pins and inputs
# ======================================================================================


def require_binding() -> tuple[str, str]:
    try:
        binding = _distribution_version("pyswisseph")
    except PackageNotFoundError as exc:
        raise Refusal("the binding is not installed") from exc
    if binding != BINDING_PIN:
        raise Refusal(f"the binding is {binding}, not {BINDING_PIN}")
    import swisseph as swe

    if swe.version != LIBRARY_PIN:
        raise Refusal(f"the library is {swe.version}, not {LIBRARY_PIN}")
    wrong = {n: getattr(swe, n, None) for n, v in CONSTANTS.items() if getattr(swe, n, None) != v}
    if wrong:
        raise Refusal(f"the binding's constants differ from the numbers written here: {wrong}")
    return swe.version, binding


def require_data_directory(directory: Path) -> dict[str, Any]:
    names = sorted(p.name for p in directory.iterdir())
    if names != list(DATA_FILES):
        raise Refusal(f"the data directory holds {names}, not exactly {list(DATA_FILES)}")
    from saakshi.kernels import KernelIdentityError
    from saakshi.swiss import EPHE_PINS, ephe_set_identity, verify_ephe_set

    if sorted(EPHE_PINS) != list(DATA_FILES):
        raise Refusal(f"the pinned data files are {sorted(EPHE_PINS)}, not the {list(DATA_FILES)} written here")
    try:
        return ephe_set_identity(directory, verify_ephe_set(directory))
    except KernelIdentityError as exc:
        raise Refusal(f"a data file is not its pin: {exc}") from exc


def require_empty(directory: Path, role: str) -> None:
    left = sorted(p.name for p in directory.iterdir())
    if left:
        raise Refusal(f"the {role} holds {left}")


# ======================================================================================
# The files
# ======================================================================================


def pairs_request(source: Mapping[str, Any], pairs: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    return {
        "pairs": {
            "count": len(pairs),
            "tt": "the two TT parts of every row of the named section of the instants file, by their bits, in the "
                  "file's order; then each date at every 30 minutes of its day: (the date's 0h Julian day, k / 48, "
                  "one binary64 division), k = 0 .. 47",
            "ut1": "(the TT day part, the TT fraction - 0.0008), one binary64 subtraction. ⚠ A stated pair, not a "
                   "claim about any difference between the two scales",
            "instants_file": dict(source),
            "dates": [f"{y:04d}-{m:02d}-{d:02d}" for y, m, d in DAY_DATES],
            "set_sha256": hashlib.sha256("".join(" ".join(in_order(p)) + "\n" for p in pairs).encode()).hexdigest(),
        },
        "regenerate": f"{SCRIPT} --sofa-build <dir> --sofa-source <src dir> --sofa-tarball <file> --licence "
                      "<copyr.lis> --terms-page <file> --instants <file> --instants-sha256 <hex> --instants-section "
                      "<name> --ephe-path <dir> --earlier-readings <file> --earlier-readings-sha256 <hex> --out <dir>",
    }


ROW_SCHEMA_PAIR = {
    "pair_id": "s<index> for the section's pairs, in its order; d<yyyymmdd>_<hhmm> for the dates' (TT's fraction)",
    "origin": "section | day",
    "ut1_parts": "the two-part UT1 — ⚠ display; `ut1_parts_bits` is the value",
    "tt_parts": "the two-part TT — ⚠ display; `tt_parts_bits` is the value",
}


def sofa_oracle(build: Mapping[str, Any], driver: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "implementation": "sofa",
        "library": "IAU SOFA (Standards of Fundamental Astronomy), C",
        "release": f"SOFA-Issue {RELEASE}",
        "distribution": {"file": "sofa_c-20231011.tar.gz", "sha256": TARBALL_SHA256,
                         "url": "https://www.iausofa.org/s/sofa_c-20231011tar.gz"},
        "licence": {"text": "doc/copyr.lis of the distribution", "sha256": LICENCE_SHA256,
                    "terms_page": {"url": "https://www.iausofa.org/terms-and-conditions",
                                   "sha256": TERMS_PAGE_SHA256}},
        "routines": [{"section": s, **r} for s, r in R7_SECTIONS.items()],
        "time_arguments": "each routine receives the pair's parts as handed, ⛔ no conversion between time scales "
                          "is made here",
        "build": dict(build), "driver": dict(driver),
        "runs": "the driver as one fresh child over every pair, twice; the two answer sets are the same bits",
        "acknowledgement": ACKNOWLEDGEMENT,
        "host": host_record(),
    }


def library_oracle(swe_version: str, binding: str, data_files: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "implementation": "Swiss Ephemeris",
        "library_version": swe_version,
        "called_via": {"binding": "pyswisseph", "version": binding},
        "entry_point": "sidtime(jd)",
        "returned_flag": "none: the entry point returns one number and no flag word; the controls file holds what "
                         "stands in for one",
        "isolation": "every reading of the section is one call in a fresh -I interpreter whose calls are recorded "
                     "inside it and admitted only if exactly the declared ones: the path, the reading",
        "data_files": dict(data_files),
        "empty_directory": "a directory made for the run, empty before and after it",
        "host": host_record(),
    }


def conditions_block() -> list[dict[str, str]]:
    return [{"condition": c, "path": p} for c, p, _ in CONDITIONS]


def emit(out: Path, files: Sequence[tuple[Path, Header, list[dict[str, Any]], Sequence[str]]]) -> None:
    """⛔ One run's files: every one held to the contract before any is written."""
    for path, header, rows, sections in files:
        check_jsonl(out / path, header, rows, declared_sections=list(sections))
    for path, header, rows, sections in files:
        write_jsonl(out / path, header, rows, declared_sections=list(sections))
        print(f"wrote {len(rows)} rows -> {out / path} (sha256 {sha256_file(out / path)})")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    for name in ("--sofa-build", "--sofa-source", "--sofa-tarball", "--licence", "--terms-page", "--instants",
                 "--ephe-path", "--earlier-readings", "--out"):
        parser.add_argument(name, required=True, type=Path)
    for name in ("--instants-sha256", "--instants-section", "--earlier-readings-sha256"):
        parser.add_argument(name, required=True)
    parser.add_argument("--workers", type=int, default=8)
    args = parser.parse_args(argv)

    generator = generator_for(HERE / Path(SCRIPT).name)
    print(describe_reserved_names())
    for path in (R7_PATH, R7_CONTROLS_PATH, R3_PATH, R3_CONTROLS_PATH):
        if (args.out / path).exists():
            raise Refusal(f"{args.out / path} exists; a record is never overwritten")
    for path, pin, what in ((args.sofa_tarball, TARBALL_SHA256, "the distribution"),
                            (args.licence, LICENCE_SHA256, "the licence text"),
                            (args.terms_page, TERMS_PAGE_SHA256, "the terms page")):
        if sha256_file(path) != pin:
            raise Refusal(f"{what} is not the one read and pinned; read it again first")
    build = read_build(args.sofa_build, args.sofa_source)
    swe_version, binding = require_binding()
    data_files = require_data_directory(args.ephe_path)
    section, source = section_tt(args.instants, args.instants_sha256, args.instants_section)
    earlier, earlier_source = earlier_readings(args.earlier_readings, args.earlier_readings_sha256)
    pairs = plan_pairs(section)
    if max(EXCHANGED_POSITIONS) >= len(pairs):
        raise Refusal(f"{len(pairs)} pairs, fewer than the exchange control's positions need")

    with tempfile.TemporaryDirectory() as work:
        binary, driver = build_driver(args.sofa_build, args.sofa_source, Path(work))
        first = run_driver(binary, [in_order(p) for p in pairs])
        second = run_driver(binary, [in_order(p) for p in pairs])
        if first != second:
            raise Refusal("the driver's two runs over the same pairs are not the same bits")
        swapped = run_driver(binary, [exchanged(pairs[k]) for k in EXCHANGED_POSITIONS])

    with tempfile.TemporaryDirectory() as root:
        empty, child_work = Path(root) / "empty", Path(root) / "work"
        empty.mkdir()
        child_work.mkdir()
        paths = {"empty_directory": str(empty), "data_files": str(args.ephe_path.resolve())}
        measured = measure_library(pairs, earlier, paths=paths, readers=Readers(str(child_work), args.workers,
                                                                                 run_child))
        require_empty(empty, "empty directory")
        require_empty(child_work, "work directory")

    request = pairs_request(source, pairs)
    notes = ["⛔ Recorder, never explainer.", "⛔ reference_only, with no band and no budget row; nothing is judged."]
    r7_main = r7_rows(pairs, first)
    r7_header = Header(
        fixture_kind="numeric_pin", reference="R7", generator=generator, generated=today(),
        title="Greenwich sidereal time by the IAU 2006/2000A models, as the IAU SOFA library computes it, at stated "
              "pairs of UT1 and TT",
        oracle=sofa_oracle(build, driver), request={**request, "calls": "iauGst06a(UT1, TT), and beside it, "
                                                     "reference only, iauEra00(UT1), iauGmst06(UT1, TT), "
                                                     "iauEe06a(TT)"},
        classification={s: {"class": "reference_only"} for s in R7_SECTIONS},
        section_units={s: {"value": ["radian"]} for s in R7_SECTIONS},
        row_schema={"section": " | ".join(R7_SECTIONS), **ROW_SCHEMA_PAIR,
                    "value": "the routine's return (`oracle.routines`), radians — `value_bits` is the value"},
        summary={"rows_by_section": {s: len(pairs) for s in R7_SECTIONS}, "pairs": len(pairs)},
        notes=[*notes, "⭐ iauGst06a is the quantity asked for; the other three are reference only, to locate a "
                       "difference."],
    )
    r7_controls = r7_exchange_rows(pairs, [first[k] for k in EXCHANGED_POSITIONS], swapped)
    r7_controls_header = Header(
        fixture_kind="numeric_pin", reference="R7", generator=generator, generated=today(),
        title="Controls of the IAU library's sidereal time: UT1 and TT exchanged on five pairs",
        oracle=sofa_oracle(build, driver),
        request={**request, "positions": list(EXCHANGED_POSITIONS),
                 "condition": f"the exchanged apparent sidereal time differs from the in-order one by between "
                              f"{EXCHANGED_RANGE_DEGREES[0]} and {EXCHANGED_RANGE_DEGREES[1]} degree on the circle; "
                              "⛔ otherwise nothing is written"},
        classification={"exchanged": {"class": "reference_only"}},
        section_units={"exchanged": {"value": ["radian"] * 4, "in_order_value": ["radian"] * 4}},
        row_schema={"section": "exchanged", **ROW_SCHEMA_PAIR,
                    "arguments_given": "the four arguments handed: tta, ttb where ut1a, ut1b are taken, and "
                                            "ut1a, ut1b where tta, ttb are",
                    "value": f"the four returns under the exchanged arguments, in the order {list(R7_SECTIONS)}",
                    "in_order_value": "the same four at the pair as the section reads it",
                    "apparent_sidereal_time_difference_degrees": "exchanged - in order, on the circle"},
        summary={"rows_by_section": {"exchanged": len(r7_controls)}},
        notes=notes,
    )
    r3_main = r3_rows(pairs, measured)
    lib = library_oracle(swe_version, binding, data_files)
    r3_header = Header(
        fixture_kind="numeric_pin", reference="R3", generator=generator, generated=today(),
        title="Sidereal time as the ephemeris library's sidtime returns it, at the UT1 of stated pairs",
        oracle=lib, request={**request, "conditions": conditions_block(),
                             "calls": "sidtime(jd), jd = the UT1's two parts added once in binary64; one call per "
                                      "fresh interpreter"},
        classification={"sidereal_time": {"class": "reference_only"}},
        row_schema={"section": "sidereal_time", **ROW_SCHEMA_PAIR,
                    "condition": "files_absent: an empty directory on the path; files_present: the pinned data "
                                 "files on the path",
                    "jd_ut": "the one argument handed, ut1_parts[0] + ut1_parts[1] — `jd_ut_bits` is the value",
                    "values": "sidtime's return, hours — `values_bits` is the value"},
        summary={"rows_by_section": {"sidereal_time": len(r3_main)}, "pairs": len(pairs),
                 "conditions": len(CONDITIONS)},
        notes=[*notes, "⚠ The entry point returns no flag: no row states which model or file answered."],
    )
    r3_controls = r3_control_rows(pairs, earlier, measured)
    counts: dict[str, int] = {}
    differing: dict[str, int] = {}
    for row in r3_controls:
        counts[row["section"]] = counts.get(row["section"], 0) + 1
        same = row.get("same_bits_as_section", row.get("same_bits_as_earlier"))
        if same is not None:
            differing[row["section"]] = differing.get(row["section"], 0) + (same is False)
    r3_controls_header = Header(
        fixture_kind="numeric_pin", reference="R3", generator=generator, generated=today(),
        title="What stands in for the flag sidtime does not return: warm, permuted, after an unrelated call, "
              "exchanged, and an earlier record read again",
        oracle={**lib, "isolation": "warm and permuted: one interpreter per condition, every reading in it; "
                                    "after_unrelated_call, exchanged and earlier_record: one fresh -I interpreter "
                                    "per reading; every child's calls recorded inside it and admitted only if "
                                    "exactly the declared ones"},
        request={**request, "conditions": conditions_block(),
                 "warm": "per condition, one interpreter: the path, then sidtime at every pair's jd in plan order",
                 "permuted": {"rule": "per condition, one interpreter: the path, then sidtime at every pair's jd in "
                                      "the order random.Random(seed).shuffle gives the plan's positions",
                              "seed": PERMUTATION_SEED,
                              "order_sha256": hashlib.sha256(json.dumps(measured["order"]).encode()).hexdigest()},
                 "after_unrelated_call": {"rule": "per reading, a fresh interpreter: the path, then calc_ut(jd, "
                                                  "MOON, the condition's ephemeris bit), then sidtime",
                                          **{"jd_ut": UNRELATED_JD_UT, "jd_ut_bits": bits(UNRELATED_JD_UT)},
                                          "ephemeris_bit": {c: b for c, _, b in CONDITIONS}},
                 "exchanged": {"rule": "sidtime at the pair's TT parts added once in binary64, in place of the "
                                       "UT1's", "positions": list(EXCHANGED_POSITIONS),
                               "condition": f"differs from the section's reading by between "
                                            f"{EXCHANGED_RANGE_DEGREES[0]} and {EXCHANGED_RANGE_DEGREES[1]} degree "
                                            "on the circle (hours x 15); ⛔ otherwise nothing is written"},
                 "earlier_record": {"rule": "every sidtime reading the named record holds, read again at its "
                                            "argument's bits under its condition", **earlier_source}},
        classification={s: {"class": "reference_only"} for s in counts},
        row_schema={"section": " | ".join(counts), "pair_id": "the section's pair",
                    "condition": "as in the section",
                    "jd_ut": "the one argument handed — `jd_ut_bits` is the value",
                    "jd_given": "exchanged: the one argument handed, tt_parts[0] + tt_parts[1]",
                    "values": "sidtime's return, hours", "same_bits_as_section": "the bits are the section's reading's",
                    "read_at_position": "permuted: the reading's position in its interpreter",
                    "section_values": "exchanged: the section's reading at the pair",
                    "difference_degrees": "exchanged: (values - section_values) x 15, on the circle",
                    "earlier_values": "earlier_record: the record's value", "same_bits_as_earlier":
                        "earlier_record: the bits are the record's"},
        summary={"rows_by_section": counts, "rows_whose_bits_differ": differing},
        notes=notes,
    )
    emit(args.out, ((R7_PATH, r7_header, r7_main, list(R7_SECTIONS)),
                    (R7_CONTROLS_PATH, r7_controls_header, r7_controls, ["exchanged"]),
                    (R3_PATH, r3_header, r3_main, ["sidereal_time"]),
                    (R3_CONTROLS_PATH, r3_controls_header, r3_controls, list(counts))))
    print("rows whose bits differ: " + json.dumps(differing))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Refusal as exc:
        print(f"REFUSED: {exc}", file=sys.stderr)
        raise SystemExit(2)
