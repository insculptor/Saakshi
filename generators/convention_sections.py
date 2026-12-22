"""Ayanamshas by instant and house cusps by angle, each with its controls, and whole charts beside them.

Two plans of requests are handed over by path. A run reads them in one of two ways, and one must be named:

* ``--whole``: every line of both plans, each plan refused unless its digest is the one written here. The files take the
  places of a fixture tree, ``fixtures/grid/conventions/`` and ``fixtures/provenance/conventions/``, below ``--out``;
* ``--pilot``: a stated cut of the plans, ``pilot/cut.json``, committed before any of it was read, held to the digests
  that the cut states. The files stand flat, the cut beside them, and each header carries the mark of a pilot.

* **ayanamsha sections**: one file for each sidereal mode, by the terrestrial-time entry point, without nutation;
* **cusp sections**: one file for each house method, by the sidereal-angle entry point;
* **two control files**: every call of every process as it was made, with what it returned. Controls: every row again
  in a permuted order, in a process of its own, and with the data files present; the other nutation form and the Sun
  beside it; the two time scales; the mode set before; the names; three instants by a second program
  (``convention_second_reading.py``); one changed argument for each house method;
* **planted faults**: a small set of modes read seven times, once rightly and six times with one stated mistake;
* **whole charts**: every house method at an instant, tropical and sidereal, with the parts the library gives, twice;
* **a survey**: what each entry point accepts and returns, and the words the committed surveys do not hold.

⭐ **One seam makes every call of the library and writes it down** (``_CHILD``): the function and the arguments as they
were passed, a double by its bits, and what came back. The parent makes no call. ⛔ A child whose record is not the
call it was asked for refuses the run.

⛔ **Recorder, never explainer.** No band, no verdict; a header's ``band`` of 0.0 says that this instrument sets none.

⛔ Refused before a reading: a dirty tree; an output that exists, or lies inside a repository; a binding, library,
constant or data file that is not the pinned one; a plan or a cut of another digest or count. While reading: a child
that was not fresh or answered twice, a value that is not finite, a return of another shape. **Recorded, never
refused**: the library raising, with its text.

Usage (a clean tree):
    python generators/convention_sections.py --plans DIR --ephe-path DIR --out DIR --row-prefixes A,C \\
        (--whole | --pilot) [--kept FILE] [--workers N]
"""

from __future__ import annotations

import argparse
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
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Sequence

HERE = Path(__file__).resolve().parent
sys.dont_write_bytecode = True
for _path in (HERE.parent / "src", HERE):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

import convention_grid as grid  # noqa: E402
from convention_grid import Refusal  # noqa: E402

from saakshi.fixture import (SCHEMA_VERSION, FixtureContractError, bits, describe_reserved_names,  # noqa: E402
                             find_absolute_path, patterned, redact_environment, reserved_names, validate_filename)
from saakshi.provenance import generator_for, host_record, today  # noqa: E402

SCRIPT = HERE / "convention_sections.py"
SECOND = HERE / "convention_second_reading.py"
CUT = HERE.parent / "pilot" / "cut.json"
SEED = 20261222

#: ``part -> (the plan's path, its SHA-256, its lines)``.
PLANS: dict[str, tuple[str, str, int]] = {
    "ayanamsha": ("validation/convention/ayanamsha-plan.v1.jsonl",
                  "782a0c646c40b660e5ff1d6d66b452ae35ef9eaf3a69535d278d537407393556", 507),
    "cusps": ("validation/convention/cusp-plan.v1.jsonl",
              "a7fbc3d69dcd1f322c437e76244edd4bb52704c7e3eaab3d21c682db0a617b72", 19632),
}
#: Where a whole run's files stand below ``--out``: the sections, and every other record.
SECTIONS_AT, RECORDS_AT = "fixtures/grid/conventions", "fixtures/provenance/conventions"

# ======================================================================================
# What is asked, written as numbers and names
# ======================================================================================

#: ``(id, the binding's constant, its number)``, in the canonical order.
MODES: tuple[tuple[str, str, int], ...] = (
    ("lahiri", "SIDM_LAHIRI", 1), ("krishnamurti", "SIDM_KRISHNAMURTI", 5), ("raman", "SIDM_RAMAN", 3),
    ("lahiri_icrc", "SIDM_LAHIRI_ICRC", 46), ("krishnamurti_vp291", "SIDM_KRISHNAMURTI_VP291", 45),
    ("fagan_bradley", "SIDM_FAGAN_BRADLEY", 0), ("ushashashi", "SIDM_USHASHASHI", 4),
    ("hipparchos", "SIDM_HIPPARCHOS", 15), ("sassanian", "SIDM_SASSANIAN", 16),
    ("suryasiddhanta", "SIDM_SURYASIDDHANTA", 21), ("aryabhata", "SIDM_ARYABHATA", 23),
    ("djwhal_khul", "SIDM_DJWHAL_KHUL", 6), ("aldebaran_15tau", "SIDM_ALDEBARAN_15TAU", 14),
    ("true_citra", "SIDM_TRUE_CITRA", 27), ("true_revati", "SIDM_TRUE_REVATI", 28),
    ("true_pushya", "SIDM_TRUE_PUSHYA", 29), ("true_mula", "SIDM_TRUE_MULA", 35),
    ("galcent_0sag", "SIDM_GALCENT_0SAG", 17), ("galcent_gil_brand", "SIDM_GALCENT_RGILBRAND", 30),
)
CONSTANT: dict[str, int] = {m: n for m, _name, n in MODES}
#: ``id -> letter``, in the canonical order.
SYSTEMS: dict[str, str] = dict(zip(
    ("whole_sign", "equal", "placidus", "koch", "porphyry", "regiomontanus", "campanus", "sripati", "polich_page",
     "alcabitius", "morinus", "krusinski", "vehlow", "meridian", "horizontal", "carter", "equal_mc", "sunshine", "apc",
     "pullen_sd", "pullen_sr"), grid.HOUSE_SYSTEMS, strict=True))
SUNSHINE = "sunshine"

#: The three modes whose time scales are read at every instant; for the others, from this instant's number on.
EVERY_INSTANT = ("lahiri", "krishnamurti", "raman")
SCALE_FROM = 483
ANCHORS = ("g0", "g253", "g506")
FAULT_MODES = ("lahiri", "krishnamurti", "raman", "fagan_bradley", "suryasiddhanta", "aryabhata", "true_citra")
FAULTS = ("clean", "mode_never_set", "constants_exchanged", "mode_left_over", "mean_true_exchanged", "scale_in_a_row",
          "scale_in_k6")
DIGESTED = ("judged", "K3p", "K3f", "K4")

SOURCE = {"absent": 4, "present": 2}
SOURCE_NAME = {"absent": "moshier", "present": "swiss_file"}
NO_NUTATION, EQUATORIAL, SIDEREAL = 64, 2048, 65536
J2000 = 2451545.0
SUN, MOON, NUTATION = 0, 1, -1
CALLS_IN_A_PART = 4096

#: The first row of each house method and the arguments changed in its twins: latitude, sidereal angle, obliquity, declination.
FIRST_ROW = (54.8, 45.5, 23.4176, 0.0)
TWIN_OBLIQUITY, TWIN_DECLINATION = 23.4604, 23.4

#: ``chart -> (how its instant is given, the instant, latitude, east longitude)``. ⭐ ``ut``: a civil label taken as
#: UT1, with its time of day in hours; ``utc``: a civil label in UTC; ``day``: a day number in UT1.
CHARTS: dict[str, tuple[str, tuple[Any, ...], float, float]] = {
    "W01": ("ut", (1855, 6, 15, 6.5), 25.3176, 82.9739),
    "W02": ("day", (2415020.800733986,), 28.6139, 77.2090),
    "W03": ("day", (2415020.8007407323,), 28.6139, 77.2090),
    "W04": ("day", (2415020.979466782,), -33.8688, 151.2093),
    "W05": ("day", (2415020.9794736095,), -33.8688, 151.2093),
    "W06": ("ut", (1947, 8, 14, 18.5), 28.6139, 77.2090),
    "W07": ("utc", (1974, 12, 1, 22, 15), 51.5074, -0.1278),
    "W08": ("utc", (1991, 7, 11, 19, 0), 19.4326, -99.1332),
    "W09": ("utc", (2000, 1, 1, 12, 0), -0.1807, -78.4678),
    "W10": ("utc", (2009, 7, 22, 2, 30), -77.8463, 166.6683),
    "W11": ("utc", (2016, 12, 31, 23, 30), -33.8688, 151.2093),
    "W12": ("utc", (2024, 12, 21, 9, 0), 60.1699, 24.9384),
    "W13": ("utc", (2025, 6, 21, 0, 30), 78.2232, 15.6267),
    "W14": ("ut", (2075, 3, 20, 5.0), -54.8019, -68.3030),
    "W15": ("ut", (2140, 10, 10, 610.0 / 60.0), -33.9249, 18.4241),
}
CHART_MODES = {"W06": ("lahiri", "krishnamurti", "true_citra"), "W11": ("lahiri", "krishnamurti", "true_citra")}
PARTS = ("time", "sidereal_time", "obliquity", "declination")

RESET = {"discipline": "reset"}


def other_mode(mode: str) -> str:
    return "raman" if mode == "krishnamurti" else "krishnamurti"


# ======================================================================================
# The seam: the one place that calls the library
# ======================================================================================

_CHILD = r"""
import json, os, struct, sys
fresh = "swisseph" not in sys.modules
import swisseph as swe
paths = json.loads(sys.stdin.readline())
sys.stdout.write(json.dumps({"fresh_interpreter": fresh, "nonce": os.urandom(16).hex()}) + "\n")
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
        elif isinstance(a, dict) and "letter" in a:
            passed.append(a["letter"].encode("ascii"))
        elif isinstance(a, dict) and "path" in a:
            passed.append(paths[a["path"]])
        else:
            passed.append(a)
    # Written from what is passed, not from what was wanted.
    written = [function]
    for a in passed:
        if isinstance(a, float):
            written.append(struct.pack(">d", a).hex())
        elif isinstance(a, bytes):
            written.append(a.decode("ascii"))
        elif isinstance(a, str):
            written.append([name for name in paths if paths[name] == a][0])
        else:
            written.append(a)
    try:
        return {"call": written, "returned": back(getattr(swe, function)(*passed))}
    except swe.Error as exc:
        return {"call": written, "raised": str(exc)}


for line in sys.stdin:
    function, wanted = json.loads(line)
    sys.stdout.write(json.dumps(ask(function, wanted)) + "\n")
    sys.stdout.flush()
"""


def _wire(argument: Any) -> Any:
    if isinstance(argument, bool):
        raise Refusal("a boolean argument")
    return {"bits": bits(argument)} if isinstance(argument, float) else argument


def _written(argument: Any) -> Any:
    if isinstance(argument, dict):
        return next(iter(argument.values()))
    return argument


def unbits(pattern: str) -> float:
    return grid.unbits(pattern)


class Session:
    """What every process of a run shares: the two directories, and the count of the children, each a new one."""

    def __init__(self, paths: Mapping[str, str], work_dir: str, workers: int):
        self.paths, self.work_dir, self.workers = dict(paths), work_dir, workers
        self.nonces: set[str] = set()
        self.calls = 0
        self.lock = threading.Lock()
        self.kept: list[dict[str, Any]] = []

    def admit(self, hello: Mapping[str, Any]) -> None:
        if hello.get("fresh_interpreter") is not True:
            raise Refusal("a child had the library loaded before it was asked")
        with self.lock:
            if hello["nonce"] in self.nonces:
                raise Refusal("two processes came back from one child")
            self.nonces.add(hello["nonce"])

    def each(self, jobs: Iterable[Callable[[], Any]]) -> list[Any]:
        """Every job, several at once, their results in the jobs' order."""
        with ThreadPoolExecutor(self.workers) as pool:
            return list(pool.map(lambda job: job(), jobs))


class Process:
    """One child, one process of the record: its calls in their order, as the child wrote them down."""

    def __init__(self, session: Session, name: str, condition: str):
        self.session, self.name, self.condition, self.calls = session, name, condition, []

    def __enter__(self) -> "Process":
        self.child = subprocess.Popen([sys.executable, "-I", "-c", _CHILD], stdin=subprocess.PIPE,
                                      stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                      cwd=self.session.work_dir, env=grid.child_environment())
        try:
            self._send(self.session.paths)
            self.session.admit(self._receive())
            self.open()
        except BaseException:
            self.child.kill()
            self.child.wait()
            raise
        return self

    def __exit__(self, kind, value, trace) -> None:
        self.child.stdin.close()
        self.child.stdout.close()
        said = self.child.stderr.read()
        self.child.stderr.close()
        if self.child.wait() != 0 and kind is None:
            raise Refusal(f"{self.name}: its child failed: {redact_environment(said.strip())[-400:]}")
        with self.session.lock:
            self.session.calls += len(self.calls)

    def _send(self, what: Any) -> None:
        self.child.stdin.write(json.dumps(what) + "\n")
        self.child.stdin.flush()

    def _receive(self) -> dict[str, Any]:
        line = self.child.stdout.readline()
        if not line:
            self.child.stdin.close()
            raise Refusal(f"{self.name}: its child stopped: {redact_environment(self.child.stderr.read())[-400:]}")
        return json.loads(line)

    def ask(self, function: str, *arguments: Any, tag: Mapping[str, Any] | None = None,
            read: Callable[[Any], dict[str, Any]] | None = None) -> dict[str, Any]:
        """One call. ``tag`` makes it a reading: the members it carries; ``read`` takes the rest from what came back."""
        self._send([function, [_wire(a) for a in arguments]])
        answer = self._receive()
        wanted = [function, *(_written(_wire(a)) if not isinstance(a, float) else bits(a) for a in arguments)]
        if answer["call"] != wanted:
            raise Refusal(f"{self.name}: the child wrote down {answer['call']}, asked for {wanted}")
        call = list(answer["call"])
        if "raised" in answer:
            if not function.startswith("houses"):
                raise Refusal(f"{self.name}: {function} raised: {redact_environment(answer['raised'])}")
            value = {"raised": redact_environment(answer["raised"])}
        else:
            value = {} if read is None else read(answer["returned"])
        if tag is not None or value:
            shown = {k: v for k, v in value.items() if not k.startswith("_")}
            call.append({**({} if tag is None else {**tag, "f": self.condition}), **shown})
        self.calls.append(call)
        return value

    # -- the calls, one method for each thing asked ------------------------------------

    def open(self, constant: int | None = None) -> None:
        self.ask("close")
        self.ask("set_ephe_path", {"path": "empty" if self.condition == "absent" else "pinned"})
        if constant is not None:
            self.set(constant)

    def set(self, constant: int) -> None:
        self.ask("set_sid_mode", constant)

    def tidal(self) -> str:
        return self.ask("get_tid_acc", read=_number)["out"]

    def ayanamsha(self, function: str, instant: float, more: int, tag: Mapping[str, Any]) -> str:
        return self.ask(function, instant, SOURCE[self.condition] + more, tag=tag, read=_word_and_number)["out"]

    def place(self, function: str, instant: float, body: int, more: int, position: int, tag: Mapping[str, Any]) -> str:
        return self.ask(function, instant, body, SOURCE[self.condition] + more, tag=tag,
                        read=lambda r: _position(r, position))["out"]

    def cusps(self, system: str, arguments: Sequence[float | None], tag: Mapping[str, Any],
              show: bool = False) -> dict[str, Any]:
        """By angle. ⭐ The record of a cusp reading has no value of its own but where ``show`` asks it."""
        latitude, armc, obliquity, declination = arguments
        if (system == SUNSHINE) != (declination is not None):
            raise Refusal(f"the method {system} with the declination {declination}")
        more = () if declination is None else (declination,)
        value = self.ask("houses_armc", armc, latitude, obliquity, {"letter": SYSTEMS[system]}, *more, tag=tag,
                         read=_cusps)
        if not show:
            for member in ("cusps_bits", "angles_bits", "raised"):
                self.calls[-1][-1].pop(member, None)
        return value


def _finite(node: Any) -> str:
    if not isinstance(node, dict) or not math.isfinite(unbits(node["bits"])):
        raise Refusal(f"a return that is not a finite number: {node}")
    return node["bits"]


def _number(returned: Any) -> dict[str, Any]:
    return {"out": _finite(returned)}


def _text(returned: Any) -> dict[str, Any]:
    if not isinstance(returned, str):
        raise Refusal(f"a name that is not a text: {returned}")
    return {"out": returned}


def _two(returned: Any) -> dict[str, Any]:
    if len(returned) != 2:
        raise Refusal(f"{len(returned)} numbers where two are read")
    return {"out": [_finite(x) for x in returned]}


def _word_and_number(returned: Any) -> dict[str, Any]:
    word, value = returned
    if not isinstance(word, int):
        raise Refusal(f"a returned word that is no integer: {word}")
    return {"ret": word, "out": _finite(value)}


def _position(returned: Any, position: int) -> dict[str, Any]:
    values, word = returned
    if len(values) != 6 or not isinstance(word, int):
        raise Refusal("a position of another shape than six numbers and a word")
    return {"ret": word, "out": _finite(values[position])}


def _cusps(returned: Any) -> dict[str, Any]:
    """⛔ Exactly twelve and eight doubles: a system, a word or anything else that came back would refuse here."""
    if [len(part) for part in returned] != [12, 8]:
        raise Refusal(f"cusps of the shape {[len(part) for part in returned]}")
    out = [[_finite(x) for x in part] for part in returned]
    return {"cusps_bits": out[0], "angles_bits": out[1][:2]}


# ======================================================================================
# The cut, the identities, the digests
# ======================================================================================


def sha256(data: bytes | str) -> str:
    return hashlib.sha256(data.encode("utf-8") if isinstance(data, str) else data).hexdigest()


def _plan(plans: Path, part: str, path: str, digest: str) -> bytes:
    whole = (plans / Path(path).name).read_bytes()
    if sha256(whole) != digest:
        raise Refusal(f"the plan of the {part} has the digest {sha256(whole)}, not {digest}")
    return whole


class Taken:
    """What a run reads: the modes and their instants, the methods and their rows, the charts, and how its files are marked."""

    def __init__(self, ayanamsha: bytes, cusps: bytes, places: Mapping[str, list[int]], modes: list[str],
                 systems: list[str], charts: list[str]):
        self.places, self.modes, self.systems, self.charts = dict(places), modes, systems, charts
        self.instants = [(r["id"], unbits(r["jd_tt_bits"])) for r in map(json.loads, ayanamsha.splitlines())]
        self.rows = [json.loads(line) for line in cusps.splitlines()]
        if list(dict.fromkeys(r["system"] for r in self.rows)) != self.systems:
            raise Refusal(f"the methods of the lines taken are not {self.systems}")


class Whole(Taken):
    """Both plans, every line of them, every digest and count held. Its files carry no mark."""

    mark: dict[str, Any] = {}
    files: dict[str, bytes] = {}

    def __init__(self, plans: Path):
        read = {part: _plan(plans, part, path, digest) for part, (path, digest, _count) in PLANS.items()}
        super().__init__(read["ayanamsha"], read["cusps"],
                         {part: list(range(1, count + 1)) for part, (_path, _digest, count) in PLANS.items()},
                         [m for m, _name, _n in MODES], list(SYSTEMS), list(CHARTS))
        counts = {"ayanamsha": len(self.instants), "cusps": len(self.rows)}
        if counts != {part: count for part, (_path, _digest, count) in PLANS.items()}:
            raise Refusal(f"the plans have other counts than are written here: {counts}")

    def asked(self, part: str) -> dict[str, str]:
        path, digest, _count = PLANS[part]
        return {"plan": path, "plan_sha256": digest}

    def place(self, name: str, section: bool) -> str:
        return f"{SECTIONS_AT if section else RECORDS_AT}/{name}"


class Cut(Taken):
    """``pilot/cut.json`` and the plans' lines it names, every digest held. Its files carry the mark of a pilot."""

    def __init__(self, text: bytes, plans: Path):
        self.text, self.stated = text, json.loads(text)
        self.files: dict[str, bytes] = {}
        places: dict[str, list[int]] = {}
        for part, name in (("ayanamsha", "ayanamsha-cut.jsonl"), ("cusps", "cusp-cut.jsonl")):
            stated = self.stated[part]
            lines = _plan(plans, part, stated["plan"], stated["plan_sha256"]).splitlines(keepends=True)
            taken = b"".join(lines[n - 1] for n in stated["lines"])
            if sha256(taken) != stated["cut_sha256"]:
                raise Refusal(f"the lines taken for the {part} have another digest than the cut states")
            self.files[name], places[part] = taken, stated["lines"]
        super().__init__(self.files["ayanamsha-cut.jsonl"], self.files["cusp-cut.jsonl"], places,
                         self.stated["ayanamsha"]["subjects"], self.stated["cusps"]["subjects"], self.stated["charts"])
        self.files["cut.json"] = text
        self.mark = {"pilot": {"cut_sha256": sha256(text)}}

    def asked(self, _part: str) -> dict[str, str]:
        return {"cut": self.mark["pilot"]["cut_sha256"]}

    def place(self, name: str, _section: bool) -> str:
        return name


def library_state(constant: int | None) -> dict[str, Any]:
    mode = RESET if constant is None else {"discipline": "declared", "value": str(constant)}
    return {"sidereal_mode": mode, "user_defined_delta_t": RESET, "leap_second_table": RESET,
            "tidal_acceleration": RESET}


def configuration(constant: int | None) -> dict[str, Any]:
    return {"ephemeris_path": {"set": "explicit", "resolved_contents": [], "directory_contents_verified": True},
            "library_state": library_state(constant)}


def configuration_sha256(constant: int | None) -> str:
    """The identity of a section's configuration: of a mode's for a number, of the cusps' for none."""
    head = ("entry_point|houses_armc\nrequested|no_flag_accepted\n" if constant is None else
            f"entry_point|get_ayanamsa_ex\nrequested|moshier\nword|{SOURCE['absent'] + NO_NUTATION}\n")
    states = library_state(constant)
    lines = [f"state|{n}|" + ("reset" if s is RESET else f"declared|value|{s['value']}")
             for n, s in sorted(states.items())]
    return sha256(f"configuration|1\n{head}library|{grid.LIBRARY_PIN}|pyswisseph|{grid.BINDING_PIN}\npath|explicit\n"
                  + "".join(line + "\n" for line in lines))


def ayanamsha_key(mode: str, instant: float) -> str:
    return sha256(f"ayanamsha_convention|{mode}|{bits(instant)}|-|tt|mean|{configuration_sha256(CONSTANT[mode])}|"
                  f"{grid.LIBRARY_PIN}")[:16]


def cusp_key(system: str, patterns: Sequence[str | None]) -> str:
    latitude, armc, obliquity, declination = patterns
    return sha256(f"cusp_by_angle|{system}|{latitude},{armc},{obliquity}|{declination or '-'}|none|by_angle|"
                  f"{configuration_sha256(None)}|{grid.LIBRARY_PIN}")[:16]


def digest_of(control: str, system: str, answers: Sequence[tuple[str, Mapping[str, Any]]]) -> str:
    """One digest over a control's own answers, in the plan's order, whatever order they were read in."""
    text = [f"convention_digest|1|{control}|{system}|{len(answers)}\n"]
    for key, answer in answers:
        text.append(f"{key}|raised\n" if "raised" in answer else
                    f"{key}|{'|'.join(answer['angles_bits'])}|{','.join(answer['cusps_bits'])}\n")
    return sha256("".join(text))


def permuted(count: int, forbidden: Callable[[int, int], bool], seed: int, fixed: frozenset[int] = frozenset(),
             after: Mapping[int, int] | None = None) -> list[int]:
    """An order of ``range(count)`` built from the seed in which no ``forbidden(a, b)`` stands as ``a`` then ``b``.

    ``fixed`` are elements moved to stand first among those whose ``after`` names them. ⛔ An order that cannot be made
    refuses; none is ever returned that breaks a rule."""
    rng, after = random.Random(seed), after or {}
    order = list(range(count))
    rng.shuffle(order)
    for lead in sorted(fixed):
        mine = [p for p, e in enumerate(order) if e == lead or after.get(e) == lead]
        p = order.index(lead)
        order[mine[0]], order[p] = order[p], order[mine[0]]
    place = {e: p for p, e in enumerate(order)}

    def bad(p: int) -> bool:
        return 0 < p < count and forbidden(order[p - 1], order[p])

    def early(p: int) -> bool:
        return order[p] in after and place[after[order[p]]] > p

    for _ in range(100):
        wrong = [p for p in range(count) if bad(p)]
        if not wrong:
            break
        for p in wrong:
            if not bad(p):
                continue
            i = p if order[p] not in fixed else p - 1
            if order[i] in fixed:
                continue
            for j in rng.sample(range(count), count):
                if order[j] in fixed or j == i:
                    continue
                order[i], order[j] = order[j], order[i]
                if not any(bad(q) for q in (i, i + 1, j, j + 1)) and not early(i) and not early(j):
                    break
                order[i], order[j] = order[j], order[i]
    if any(bad(p) or early(p) for p in range(count)) or sorted(order) != list(range(count)):
        raise Refusal("no permuted order that keeps its rules was found")
    return order


# ======================================================================================
# Process rows
# ======================================================================================


class Record:
    """Processes in the order they are written, their opening sequences put aside once each."""

    def __init__(self) -> None:
        self.prologues: list[list[Any]] = []
        self.rows: list[dict[str, Any]] = []

    def add(self, name: str, calls: Sequence[Any], program: str = "first", **more: Any) -> None:
        opening, rest = list(calls[:2]), list(calls[2:])
        if [c[0] for c in opening] != ["close", "set_ephe_path"]:
            raise Refusal(f"{name} does not begin with an opening")
        if opening not in self.prologues:
            self.prologues.append(opening)
        pre = self.prologues.index(opening)
        for part, start in enumerate(range(0, max(len(rest), 1), CALLS_IN_A_PART), start=1):
            self.rows.append({**more, "process": name, "program": program, "part": part, "pre": pre,
                              "calls": rest[start:start + CALLS_IN_A_PART]})


# ======================================================================================
# The ayanamshas
# ======================================================================================


class Ayanamshas:
    """Every mode of a list at every instant of a list, with the controls; or the same with one planted mistake."""

    def __init__(self, session: Session, modes: Sequence[str], instants: Sequence[tuple[str, float]],
                 fault: str = "clean"):
        self.session, self.modes, self.instants, self.fault = session, list(modes), list(instants), fault
        self.anchors = [(g, x) for g, x in self.instants if g in ANCHORS]
        #: What is added to the analytical word for the section's own form: no nutation, but for one planted mistake.
        self.form = 0 if fault == "mean_true_exchanged" else NO_NUTATION
        self.names: dict[str, str] = {}

    def held(self, mode: str) -> int:
        if self.fault == "constants_exchanged":
            mode = {"suryasiddhanta": "aryabhata", "aryabhata": "suryasiddhanta"}.get(mode, mode)
        return CONSTANT[mode]

    def set(self, process: Process, mode: str) -> None:
        if self.fault != "mode_never_set":
            process.set(self.held(mode))

    def process(self, name: str, condition: str, mode: str | None, body: Callable[[Process], Any]):
        def job() -> tuple[str, list[Any], Any]:
            with Process(self.session, name, condition) as process:
                if mode is not None:
                    self.set(process, mode)
                out = body(process)
            return name, process.calls, out
        return job

    def tag(self, control: str, mode: str, instant: float) -> dict[str, Any]:
        return {"c": control, "row": ayanamsha_key(mode, instant)}

    def value(self, process: Process, control: str, mode: str, instant: float, at: float | None = None,
              form: int | None = None) -> str:
        return process.ayanamsha("get_ayanamsa_ex", instant if at is None else at, self.form if form is None else form,
                                 self.tag(control, mode, instant))

    def run(self) -> tuple[dict[str, list[dict[str, Any]]], list[tuple[str, list[Any], str]]]:
        offsets = self.session.each([self.process("K6d", "absent", None, self.offsets)])[0]
        delta = offsets[2]
        judged = [self.process(f"judged-{m}", "absent", None, lambda p, m=m: self.judged(p, m, delta))
                  for m in self.modes]
        rest = [self.process("K3p", "absent", None, self.shuffled)]
        for mode in self.modes:
            rest += [self.process(f"K3f-{mode}-{g}", "absent", mode, lambda p, m=mode, x=x: self.value(p, "K3f", m, x))
                     for g, x in self.instants]
            rest.append(self.process(f"K4-{mode}", "present", mode, lambda p, m=mode: self.present(p, m)))
            rest.append(self.process(f"K4w-{mode}", "absent", None, lambda p, m=mode: self.witness(p, m)))
            rest += [self.process(f"K4n-{mode}-{g}", "present", mode, lambda p, m=mode, x=x: self.alone(p, m, x))
                     for g, x in self.anchors]
            rest += [self.process(f"K5-{mode}-{c}", c, mode, lambda p, m=mode: self.nutation_and_sun(p, m))
                     for c in ("absent", "present")]
        rest += [self.process(f"K5d-{c}", c, None, self.nutation) for c in ("absent", "present")]
        rest += [self.process(f"K6-{m}", "absent", m, lambda p, m=m: self.scales(p, m, delta)) for m in self.modes]
        rest.append(self.process("K7c", "absent", None, self.named))
        done = self.session.each([*judged, *rest])
        rows = {mode: out for mode, (_n, _c, out) in zip(self.modes, done)}
        processes = [(name, calls, "first") for name, calls, _out in [*done, offsets]]
        processes += [(f"K7d-{m}", calls, "second")
                      for m, calls in zip(self.modes, self.session.each([lambda m=m: self.second(m) for m in self.modes]))]
        return rows, processes

    def judged(self, process: Process, mode: str, delta: Mapping[str, float]) -> list[dict[str, Any]]:
        rows = []
        for n, (g, x) in enumerate(self.instants):
            self.set(process, other_mode(mode))
            if n:
                process.tidal()
            self.value(process, "K7b", mode, x, form=NO_NUTATION)
            process.tidal()
            if self.fault != "mode_left_over":
                self.set(process, mode)
            process.tidal()
            # The planted mistake of scale: the day number in universal time, handed over as terrestrial time.
            at = x - delta[g] if self.fault == "scale_in_a_row" and n == 0 else None
            value = self.value(process, "judged", mode, x, at=at)
            rows.append({"section": "mean", "epoch_id": g, "instant": {"scale": "tt", "jd_bits": bits(x)},
                         "unit": "degree", "values_bits": [value],
                         "state_read_back": {"state": "tidal_acceleration", "value_bits": process.tidal()},
                         "source_assertion": {"kind": "none", "reason": "ayanamsha_convention"}})
        return rows

    def shuffled(self, process: Process) -> None:
        all_ = [(m, x) for m in self.modes for _g, x in self.instants]
        for k in permuted(len(all_), lambda a, b: all_[a][0] == all_[b][0], SEED):
            mode, x = all_[k]
            self.set(process, mode)
            self.value(process, "K3p", mode, x)

    def moon(self, process: Process, subject: str) -> None:
        process.place("calc_ut", J2000, MOON, 0, 0, {"c": "K4w", "row": f"subject:{subject}"})

    def present(self, process: Process, mode: str) -> None:
        process.tidal()
        self.moon(process, mode)
        process.open()
        self.set(process, mode)
        process.tidal()
        for _g, x in self.instants:
            self.value(process, "K4", mode, x)
            process.tidal()

    def witness(self, process: Process, mode: str) -> None:
        process.tidal()
        self.moon(process, mode)
        process.tidal()

    def alone(self, process: Process, mode: str, x: float) -> None:
        process.tidal()
        self.value(process, "K4n", mode, x)
        process.tidal()

    def nutation_and_sun(self, process: Process, mode: str) -> None:
        for _g, x in self.instants:
            self.value(process, "K5n", mode, x, form=NO_NUTATION - self.form)
            process.place("calc", x, SUN, SIDEREAL + NO_NUTATION, 0, self.tag("K5s", mode, x))

    def nutation(self, process: Process) -> None:
        for g, x in self.instants:
            process.place("calc", x, NUTATION, 0, 2, {"c": "K5d", "row": f"instant:{g}"})
            process.place("calc", x, SUN, NO_NUTATION, 0, {"c": "K5t", "row": f"instant:{g}"})

    def offsets(self, process: Process) -> dict[str, float]:
        return {g: unbits(process.ask("deltat_ex", x, SOURCE["absent"], tag={"c": "K6d", "row": f"instant:{g}"},
                                      read=_number)["out"]) for g, x in self.instants}

    def scales(self, process: Process, mode: str, delta: Mapping[str, float]) -> None:
        for g, x in self.instants:
            if mode in EVERY_INSTANT or int(g[1:]) >= SCALE_FROM:
                process.ayanamsha("get_ayanamsa_ex_ut", x, NO_NUTATION, self.tag("K6u", mode, x))
                self.value(process, "K6t", mode, x, at=x if self.fault == "scale_in_k6" else x + delta[g],
                           form=NO_NUTATION)

    def named(self, process: Process) -> None:
        for mode in self.modes:
            self.names[mode] = process.ask("get_ayanamsa_name", self.held(mode),
                                           tag={"c": "K7c", "row": f"subject:{mode}"}, read=_text)["out"]

    def second(self, mode: str) -> list[Any]:
        """The second program's process for one mode, as it printed it."""
        done = subprocess.run([sys.executable, "-I", str(SECOND), mode, self.session.paths["empty"],
                               *(bits(x) for _g, x in self.anchors)], capture_output=True, text=True, check=False,
                              cwd=self.session.work_dir, env=grid.child_environment())
        if done.returncode != 0:
            raise Refusal(f"the second program failed: {redact_environment(done.stderr.strip())[-400:]}")
        said = json.loads(done.stdout)
        self.session.admit(said)
        with self.session.lock:
            self.session.calls += len(said["calls"])
        return said["calls"]


# ======================================================================================
# The cusps
# ======================================================================================


class Cusps:
    def __init__(self, session: Session, systems: Sequence[str], rows: Sequence[Mapping[str, Any]],
                 places: Sequence[int]):
        self.session, self.systems, self.rows, self.places = session, list(systems), list(rows), list(places)
        self.keys = [cusp_key(r["system"], r["args"]) for r in self.rows]
        self.arguments = [[None if a is None else unbits(a) for a in r["args"]] for r in self.rows]
        self.of = {s: [n for n, r in enumerate(self.rows) if r["system"] == s] for s in self.systems}

    def read(self, process: Process, control: str, n: int) -> dict[str, Any]:
        return process.cusps(self.rows[n]["system"], self.arguments[n], {"c": control, "row": self.keys[n]})

    def process(self, name: str, condition: str, body: Callable[[Process], Any]):
        def job() -> tuple[str, list[Any], Any]:
            with Process(self.session, name, condition) as process:
                out = body(process)
            return name, process.calls, out
        return job

    def run(self) -> tuple[dict[str, list[dict[str, Any]]], list[tuple[str, list[Any], str]], list[dict[str, Any]]]:
        jobs = [self.process(f"judged-{s}", "absent",
                             lambda p, s=s: {n: self.read(p, "judged", n) for n in self.of[s]}) for s in self.systems]
        jobs += [self.process(f"K4-{s}", "present", lambda p, s=s: self.present(p, s)) for s in self.systems]
        jobs += [self.process(f"K4w-{s}", "absent", lambda p, s=s: self.witness(p, s)) for s in self.systems]
        jobs.append(self.process("K3p", "absent", lambda p: {
            n: self.read(p, "K3p", n) for n in permuted(len(self.rows), lambda a, b: b == a + 1, SEED)}))
        jobs.append(self.process("K7a", "absent", self.twins))
        jobs += [self.process(f"K3f-{place}", "absent", lambda p, n=n: {n: self.read(p, "K3f", n)})
                 for n, place in enumerate(self.places)]
        done = self.session.each(jobs)
        answers: dict[str, dict[int, dict[str, Any]]] = {c: {} for c in DIGESTED}
        for name, _calls, out in done:
            control = name.split("-")[0]
            if control in answers:
                answers[control].update(out)
        rows = {s: [{"section": "cusps", "args": self.rows[n]["args"], **answers["judged"][n],
                     "source_assertion": {"kind": "none", "reason": "cusp_by_angle"}} for n in self.of[s]]
                for s in self.systems}
        digests = [self.digest(c, s, answers) for c in DIGESTED for s in self.systems]
        self.session.kept += [{"control": c, "row": self.keys[n], **answers[c][n]}
                              for c in DIGESTED for n in range(len(self.rows))]
        return rows, [(name, calls, "first") for name, calls, _out in done], digests

    def digest(self, control: str, system: str, answers: Mapping[str, Mapping[int, dict[str, Any]]]) -> dict[str, Any]:
        mine = [(self.keys[n], answers[control][n]) for n in self.of[system]]
        differs = [{"row": self.keys[n], **({"raised": True} if "raised" in answers[control][n] else
                                            answers[control][n])}
                   for n in self.of[system] if answers[control][n] != answers["judged"][n]]
        return {"digest": control, "system": system, "count": len(mine), "sha256": digest_of(control, system, mine),
                "differs": differs}

    def moon(self, process: Process, system: str) -> None:
        process.place("calc_ut", J2000, MOON, 0, 0, {"c": "K4w", "row": f"subject:{system}"})

    def present(self, process: Process, system: str) -> dict[int, dict[str, Any]]:
        process.tidal()
        self.moon(process, system)
        process.open()
        process.tidal()
        out = {}
        for n in self.of[system]:
            out[n] = self.read(process, "K4", n)
            process.tidal()
        return out

    def witness(self, process: Process, system: str) -> None:
        process.tidal()
        self.moon(process, system)
        process.tidal()

    def twins(self, process: Process) -> None:
        latitude, armc, obliquity, declination = FIRST_ROW
        for system in self.systems:
            sun = system == SUNSHINE
            key = cusp_key(system, [bits(latitude), bits(armc), bits(obliquity), bits(declination) if sun else None])
            changed = [("obliquity", (latitude, armc, TWIN_OBLIQUITY, declination if sun else None))]
            if sun:
                changed.append(("declination", (latitude, armc, obliquity, TWIN_DECLINATION)))
            for twin, arguments in changed:
                process.cusps(system, arguments, {"c": "K7a", "row": key, "twin": twin}, show=True)


# ======================================================================================
# The whole charts
# ======================================================================================


def chart_modes(chart: str) -> tuple[str, ...]:
    return CHART_MODES.get(chart, ("lahiri",))


def chart_readings(charts: Sequence[str]) -> list[tuple[str, str, str]]:
    """``(chart, part or method, mode or zodiac or -)``, in the first pass's order."""
    out = []
    for chart in charts:
        out += [(chart, part, "-") for part in PARTS] + [(chart, "ayanamsha", m) for m in chart_modes(chart)]
        out += [(chart, system, z) for system in SYSTEMS for z in ("tropical", *chart_modes(chart))]
    return out


class Charts:
    def __init__(self, session: Session, charts: Sequence[str]):
        self.session, self.readings = session, chart_readings(charts)

    def second_order(self) -> list[int]:
        lead = {c: n for n, (c, what, _z) in enumerate(self.readings) if what == "time"}
        after = {n: lead[c] for n, (c, what, _z) in enumerate(self.readings) if what != "time"}
        return permuted(len(self.readings), lambda a, b: b == a + 1, SEED, frozenset(lead.values()), after)

    def one_pass(self, number: int, order: Sequence[int]) -> tuple[list[dict[str, Any]], list[Any]]:
        times: dict[str, tuple[float, float]] = {}
        rows: dict[int, dict[str, Any]] = {}
        with Process(self.session, f"pass-{number}", "absent") as process:
            for n in order:
                chart, what, mode = self.readings[n]
                if mode in CONSTANT:
                    process.set(CONSTANT[other_mode(mode)])
                    process.set(CONSTANT[mode])
                rows[n] = {"pass": number, "chart": chart, **self.read(process, chart, what, mode, times)}
        return [rows[n] for n in range(len(self.readings))], process.calls

    def read(self, process: Process, chart: str, what: str, mode: str,
             times: dict[str, tuple[float, float]]) -> dict[str, Any]:
        given, instant, latitude, longitude = CHARTS[chart]
        part = {"c": "part", "row": f"{chart}|{what}|{mode}"}
        word = SOURCE["absent"]
        if what == "time":
            if given == "utc":
                tt, ut1 = map(unbits, process.ask("utc_to_jd", *instant, 0.0, 1, tag=part, read=_two)["out"])
            else:
                ut1 = instant[0] if given == "day" else unbits(
                    process.ask("julday", *instant, 1, tag=part, read=_number)["out"])
                tt = ut1 + unbits(process.ask("deltat_ex", ut1, word, tag=part, read=_number)["out"])
            times[chart] = ut1, tt
            return {"part": what, "values_bits": [bits(ut1), bits(tt)]}
        ut1, tt = times[chart]
        if what == "sidereal_time":
            value = process.ask("sidtime", ut1, tag=part, read=_number)["out"]
        elif what == "obliquity":
            value = process.place("calc", tt, NUTATION, 0, 0, part)
        elif what == "declination":
            value = process.place("calc", tt, SUN, EQUATORIAL, 1, part)
        elif what == "ayanamsha":
            value = process.ayanamsha("get_ayanamsa_ex", tt, 0, part)
        else:
            sidereal = 0 if mode == "tropical" else SIDEREAL
            answer = process.ask("houses_ex", ut1, latitude, longitude, {"letter": SYSTEMS[what]}, word + sidereal,
                                 tag={"c": "chart", "row": f"{chart}|{what}|{mode}"}, read=_cusps)
            return {"system": what, "zodiac": mode, **answer}
        return {"part": what, **({"mode": mode} if what == "ayanamsha" else {}), "values_bits": [value]}

    def run(self) -> tuple[list[dict[str, Any]], list[tuple[str, list[Any], str]]]:
        orders = [list(range(len(self.readings))), self.second_order()]
        passes = self.session.each([lambda k=k, o=o: self.one_pass(k, o) for k, o in enumerate(orders, start=1)])
        return [r for rows, _c in passes for r in rows], [(f"pass-{k}", calls, "first")
                                                          for k, (_r, calls) in enumerate(passes, start=1)]


# ======================================================================================
# The survey
# ======================================================================================


def survey(session: Session) -> list[dict[str, Any]]:
    """What the entry points without a committed row accept and return, each statement beside the readings it rests on."""
    def one(condition: str, constant: int | None, *call: Any) -> dict[str, Any]:
        with Process(session, "survey", condition) as process:
            if constant is not None:
                process.set(constant)
            return process.ask(*call, read=lambda r: {"_returned": r})
    # A data-file request where no data file is: what comes back, by this entry point and by one that reports.
    asked = SOURCE["present"]
    echoes = {m: one("absent", CONSTANT[m], "get_ayanamsa_ex", J2000, asked)["_returned"][0] for m in CONSTANT}
    reported = one("absent", None, "calc", J2000, SUN, asked)["_returned"][1]
    if any(word & grid.EPHEMERIS_BITS != asked for word in echoes.values()):
        raise Refusal(f"the terrestrial-time ayanamsha returned other source bits than it was asked for: {echoes}")
    shapes = Counter()
    for system, letter in SYSTEMS.items():
        more = (0.0,) if system == SUNSHINE else ()
        back = one("absent", None, "houses_armc", 45.5, 54.8, 23.4176, {"letter": letter}, *more)["_returned"]
        shapes[tuple(tuple(sorted({"float" if isinstance(x, dict) else type(x).__name__ for x in part})) + (len(part),)
                     for part in back)] += 1
    if list(shapes) != [(("float", 12), ("float", 8))]:
        raise Refusal(f"houses_armc returned the shapes {dict(shapes)}")
    flags = [
        ("get_ayanamsa_ex", "an ayanamsha", True, "(returned_flag, value)",
         f"the returned flag echoes the request: with an empty directory on the path a data-file request ({asked}) at "
         f"J2000.0 returned {sorted(set(echoes.values()))} in all {len(echoes)} modes asked, where calc returned "
         f"{reported} for the same request"),
        ("houses_armc", "house cusps from the sidereal angle", False,
         "(cusps, ascmc): twelve floats and eight floats, and nothing else",
         f"asked once with each of {len(SYSTEMS)} letters, each in a fresh process: every return was two sequences, of 12 "
         "and 8 floats; no flag and no house system came back"),
        ("get_ayanamsa_name", "a sidereal mode's name", False, "a text", _shape(one("absent", None, "get_ayanamsa_name", 1))),
        ("get_tid_acc", "the tidal constant in force", False, "a bare float", _shape(one("absent", None, "get_tid_acc"))),
        ("utc_to_jd", "a day number in terrestrial time and one in UT1", False, "(jd_tt, jd_ut1)",
         _shape(one("absent", None, "utc_to_jd", 2000, 1, 1, 12, 0, 0.0, 1))),
        ("julday", "a day number", False, "a bare float", _shape(one("absent", None, "julday", 2000, 1, 1, 12.0, 1))),
        ("sidtime", "sidereal time", False, "a bare float", _shape(one("absent", None, "sidtime", J2000))),
    ]
    rows = [{"finding": "flag_reporting", "entry_point": name, "quantity_returned": quantity,
             "accepts_ephemeris_flag": word, "reports_answering_ephemeris": False, "returns_ephemeris_flag": word,
             "returns": returns, "evidence": evidence} for name, quantity, word, returns, evidence in flags]
    words = [(f, more, label, c) for c in ("absent", "present") for f in ("get_ayanamsa_ex", "get_ayanamsa_ex_ut")
             for more, label in ((0, "default"), (NO_NUTATION, "nonut"))]
    words += [("calc", SIDEREAL + NO_NUTATION, "sidereal_nonut", c) for c in ("absent", "present")]
    words += [("houses_ex", 0, "default", "absent"), ("houses_ex", SIDEREAL, "sidereal", "absent"),
              ("calc", EQUATORIAL, "equatorial", "absent")]
    for function, more, label, condition in words:
        word = SOURCE[condition] + more
        arguments = {"calc": (J2000, SUN, word), "houses_ex": (J2000, 51.5074, -0.1278, {"letter": "P"}, word)}.get(
            function, (J2000, word))
        returned = {m: one(condition, CONSTANT[m], function, *arguments)["_returned"] for m in ("lahiri", "true_citra")}
        came = {m: _returned_word(function, r) for m, r in returned.items()}
        rows.append({"finding": "word_reading", "entry_point": function, "requested": word,
                     "ephemeris_requested": SOURCE_NAME[condition], "nutation": label, "data_files": condition,
                     **patterned("jd", J2000), "words_that_came_back": came})
    return rows


def _shape(answer: Mapping[str, Any]) -> str:
    returned = answer["_returned"]
    kinds = ["float" if isinstance(x, dict) else type(x).__name__ for x in
             (returned if isinstance(returned, list) else [returned])]
    return f"asked once in a fresh process: {', '.join(kinds)} came back, and no flag"


def _returned_word(function: str, returned: Any) -> int | None:
    if function == "calc":
        return returned[1]
    return None if function == "houses_ex" else returned[0]


# ======================================================================================
# The files
# ======================================================================================


def check(node: Any, where: str) -> None:
    """⛔ This contract's own refusals, but one: a pattern here stands without its decimal, as the reader asks."""
    if isinstance(node, str) and find_absolute_path(node) is not None:
        raise FixtureContractError(f"{where}: an absolute path is in {node[:80]!r}")
    if isinstance(node, Mapping):
        for key, value in node.items():
            if any(name in key.lower() for name in reserved_names()):
                raise FixtureContractError(f"{where}: a reserved name is in the key {key!r}")
            check(value, where)
    elif isinstance(node, (list, tuple)):
        for item in node:
            check(item, where)


def line_of(record: Mapping[str, Any]) -> str:
    return json.dumps(record, ensure_ascii=True, separators=(",", ":"), allow_nan=False) + "\n"


class Emission:
    """The headers' common part, and the files, each checked before it is written."""

    def __init__(self, out: Path, generator: Mapping[str, str], second: Mapping[str, str], taken: Whole | Cut,
                 data_files: Mapping[str, Any], prefixes: tuple[str, str]):
        self.out, self.generator, self.second, self.taken = out, dict(generator), dict(second), taken
        self.data_files, self.prefixes = dict(data_files), prefixes
        called = {"binding": "pyswisseph", "version": grid.BINDING_PIN}
        self.oracle = {"implementation": "Swiss Ephemeris", "library_version": grid.LIBRARY_PIN, "called_via": called,
                       "host": host_record()}
        self.licence = "the library is AGPL-3.0; it is called here, never redistributed by this repository"

    def header(self, kind: str, title: str, oracle: Mapping[str, Any], **more: Any) -> dict[str, Any]:
        return {"record": "header", "schema_version": SCHEMA_VERSION, "fixture_kind": kind, "reference": "R3",
                "generator": self.generator, "generated": today(), **self.taken.mark, "title": title,
                "oracle": {**self.oracle, **oracle, "licence": self.licence}, **more}

    def record(self, title: str, attests: str, **more: Any) -> dict[str, Any]:
        return self.header("provenance_record", title, {"data_files": self.data_files}, attests=attests,
                           authority={"held_by": "the library itself, as observed",
                                      "kind": "direct observation of return values under controlled conditions",
                                      "scope": "this version of the library and this binding only"},
                           record_date=today(), **more)

    def calls(self, title: str, form: str, record: Record, **more: Any) -> dict[str, Any]:
        programs = {"first": {k: self.generator[k] for k in ("script", "commit")},
                    "second": {k: self.second[k] for k in ("script", "commit")}}
        return self.record(title, "the calls that were made of the library, in their order, and what each returned",
                           record_form=form, seed=SEED, programs=programs, prologues=record.prologues, **more)

    def section(self, cls: str, subject: str, count: int) -> dict[str, Any]:
        mode = cls == "ayanamsha_convention"
        name, constant = ("mean", CONSTANT[subject]) if mode else ("cusps", None)
        asked = ({"entry_point": "get_ayanamsa_ex", "requested": "moshier", "returned": "moshier",
                  "requested_word": SOURCE["absent"] + NO_NUTATION} if mode else
                 {"entry_point": "houses_armc", "requested": "no_flag_accepted", "returned": "not_reported"})
        none = {"directory_contents_verified": True, "files": []}
        basis = {"library_version": grid.LIBRARY_PIN, "called_via": self.oracle["called_via"], "data_files": {"files": []},
                 "sections": {name: {"claimed_class": cls, "subject": subject, "generation": "warm_in_row_order",
                                     **asked, "configuration": configuration(constant)}}}
        title = (f"The ayanamsha of the mode {subject}, by instant, without nutation" if mode else
                 f"House cusps of the method {subject}, by sidereal angle")
        return self.header("numeric_pin", title, {"data_files": none, "ephemeris_basis": basis},
                           request={**self.taken.asked("ayanamsha" if mode else "cusps"), "subject": subject, "rows": count},
                           classification={name: {"class": "tolerance", "band": 0.0, "unit": "degree"}},
                           budget_row=f"{self.prefixes[0 if mode else 1]}-{subject.upper()}")

    def write(self, name: str, header: Mapping[str, Any], rows: Sequence[Mapping[str, Any]]) -> None:
        path = self.out / self.taken.place(name, header["fixture_kind"] == "numeric_pin")
        validate_filename(path)
        if not rows:
            raise Refusal(f"{name} would have no rows")
        records = [header, *({"record": "row", **r} for r in rows)]
        for record in records:
            check(record, name)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("".join(map(line_of, records)), encoding="utf-8", newline="\n")

    def one(self, name: str, what: Mapping[str, Any]) -> None:
        check(what, name)
        (self.out / name).write_text(line_of(what), encoding="utf-8", newline="\n")


def emit(session: Session, taken: Whole | Cut, emission: Emission) -> dict[str, dict[str, float]]:
    """Every reading, and every file. Returns what each part took: seconds, processes, calls."""
    took: dict[str, dict[str, float]] = {}

    def timed(name: str, work: Callable[[], Any]) -> Any:
        start, before, calls = time.perf_counter(), len(session.nonces), session.calls
        out = work()
        took[name] = {"seconds": round(time.perf_counter() - start, 3), "processes": len(session.nonces) - before,
                      "calls": session.calls - calls}
        sys.stderr.write(f"{name}: {took[name]}\n")
        return out

    survey_rows = timed("survey", lambda: survey(session))
    modes = Ayanamshas(session, taken.modes, taken.instants)
    mode_rows, mode_processes = timed("ayanamshas", modes.run)
    cusps = Cusps(session, taken.systems, taken.rows, taken.places["cusps"])
    cusp_rows, cusp_processes, digests = timed("cusps", cusps.run)
    small = [m for m, _name, _n in MODES if m in FAULT_MODES]
    anchors = [(g, x) for g, x in taken.instants if g in ANCHORS]
    names = dict(modes.names)

    def planted() -> dict[str, Any]:
        out = {}
        for fault in FAULTS:
            run = Ayanamshas(session, small, anchors, fault)
            out[fault] = run.run()
            if fault == "clean":
                names.update({m: n for m, n in run.names.items() if m not in names})
        return out
    faults = timed("faults", planted)
    chart_rows, chart_processes = timed("charts", Charts(session, taken.charts).run)

    def files() -> None:
        for name, data in taken.files.items():
            (emission.out / name).write_bytes(data)
        for mode, rows in mode_rows.items():
            emission.write(f"ayanamsha-{mode}.jsonl", emission.section("ayanamsha_convention", mode, len(rows)), rows)
        for system, rows in cusp_rows.items():
            emission.write(f"cusp-{system}.jsonl", emission.section("cusp_by_angle", system, len(rows)), rows)
        for name, title, processes, more in (
                ("ayanamsha-controls.jsonl", "Controls of the ayanamsha sections", mode_processes, []),
                ("cusp-controls.jsonl", "Controls of the cusp sections", cusp_processes, digests)):
            record = Record()
            for process, calls, program in processes:
                record.add(process, calls, program)
            emission.write(name, emission.calls(title, "convention_calls@1", record), [*record.rows, *more])
        record, rows = Record(), []
        for fault, (by_mode, processes) in faults.items():
            rows += [{"run": fault, "subject": m, **r} for m, mine in by_mode.items() for r in mine]
            for process, calls, program in processes:
                record.add(process, calls, program, run=fault)
        emission.write("convention-faults.jsonl", emission.calls(
            "Seven modes read once rightly and six times with one planted mistake", "convention_faults@1", record),
            [*rows, *record.rows])
        record = Record()
        for process, calls, program in chart_processes:
            record.add(process, calls, program)
        charts = configuration(None)
        charts["library_state"] = {"user_defined_delta_t": RESET, "tidal_acceleration": RESET,
                                   "leap_second_table": {"discipline": "declared", "value": "loaded"}}
        emission.write("whole-charts.jsonl", emission.record(
            "Whole charts at an instant, by every house method, with their parts, in two orders",
            "what the library returned for each chart and each of its parts, twice", record_form="whole_charts@1",
            standing="reference_only", seed=SEED, configuration=charts, prologues=record.prologues),
            [*chart_rows, *record.rows])
        head = emission.record("What further entry points accept and return, and the words asked of them",
                               "which of these entry points take or return an ephemeris flag, and what each word asked "
                               "of them requests")
        head["oracle"]["session"] = {
            "isolation": "each reading is the one reading call of a fresh child interpreter",
            "label_bits": {"sidereal_nonut": SIDEREAL + NO_NUTATION, "sidereal": SIDEREAL, "equatorial": EQUATORIAL}}
        emission.write("survey.jsonl", head, survey_rows)
        if not taken.mark:
            return
        emission.one("run.json", {"record_form": "convention_run@1", "standing": "pilot", "modes": {
            m: {"constant": n, "library_name": names[m]} for m, _name, n in MODES if m in names}})
    timed("files", files)
    return took


def require_constants() -> None:
    import swisseph as swe

    wrong = {name: getattr(swe, name, None) for _m, name, number in MODES if getattr(swe, name, None) != number}
    if wrong:
        raise Refusal(f"the binding's constants differ from the numbers written here: {wrong}")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    which = parser.add_mutually_exclusive_group(required=True)
    which.add_argument("--whole", action="store_true", help="every line of both plans, every chart")
    which.add_argument("--pilot", action="store_true", help="the lines and charts that pilot/cut.json names")
    parser.add_argument("--plans", required=True, type=Path, help="the directory that holds the two full plans")
    parser.add_argument("--ephe-path", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path, help="a new directory, outside this repository")
    parser.add_argument("--row-prefixes", required=True, help="two words, comma between: what the reader's row names "
                                                              "begin with, for the ayanamshas and for the cusps")
    parser.add_argument("--kept", type=Path, help="a new file for the cusp controls' own values and the times")
    parser.add_argument("--workers", type=int, default=16)
    args = parser.parse_args(argv)
    print(describe_reserved_names())
    try:
        generator, second = generator_for(SCRIPT), generator_for(SECOND)
        out = args.out.resolve()
        if out.exists() or (args.kept and args.kept.exists()):
            raise Refusal("the output exists; each emission goes to a new one")
        if any((above / ".git").exists() for above in out.parents):
            raise Refusal("the output is inside a repository")
        prefixes = tuple(args.row_prefixes.split(","))
        if len(prefixes) != 2 or not all(prefixes):
            raise Refusal("--row-prefixes takes two words")
        taken = Whole(args.plans) if args.whole else Cut(CUT.read_bytes(), args.plans)
        if args.pilot and (HERE.parent / taken.stated["path"]).resolve() != CUT:
            raise Refusal("the cut names another place than its own")
        grid.require_binding()
        require_constants()
        ephe = args.ephe_path.resolve()
        data_files = grid.require_data_directory(ephe)
        out.mkdir(parents=True)
        with tempfile.TemporaryDirectory(prefix="convention-sections-") as root:
            empty, work = Path(root).resolve() / "empty", Path(root).resolve() / "work"
            empty.mkdir()
            work.mkdir()
            session = Session({"empty": str(empty), "pinned": str(ephe)}, str(work), args.workers)
            emission = Emission(out, generator.as_json(), second.as_json(), taken, data_files, prefixes)
            took = emit(session, taken, emission)
            grid.require_empty(empty, "empty directory")
            grid.require_empty(work, "work directory")
        grid.require_data_directory(ephe)
        if args.kept:
            args.kept.write_text("".join(map(line_of, [{"times": took, "workers": args.workers, "cores": os.cpu_count()},
                                                       *session.kept])), encoding="utf-8")
    except (Refusal, OSError, FixtureContractError, RuntimeError) as exc:
        print(f"REFUSED: {exc}", file=sys.stderr)
        return 2
    for path in sorted(p for p in out.rglob("*") if p.is_file()):
        print(f"{hashlib.sha256(path.read_bytes()).hexdigest()}  {path.stat().st_size:>9}  {path.relative_to(out).as_posix()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
