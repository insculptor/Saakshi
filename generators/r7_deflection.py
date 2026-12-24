"""R7 — the change light deflection by the IAU SOFA library makes to an apparent direction, for a source at a finite
distance: three change vectors per element.

At each instant of a geocentric values file named by its digest, and for each of ten solar-system targets, the
geocentric direction to the target, light-time corrected, is handed to the library's finite-distance deflection
routine (``iauLd``) once per applied deflector, in decreasing distance from the observer; the direction that comes
back is normalised here; and the library's aberration routine (``iauAb``) is called four times — on that normalised
direction with the true Sun-observer distance, and on the undeflected direction with the Sun at ``1e30`` au, at the
true distance and at ``1e60`` au. Three changes are written per element, each one IEEE subtraction per component of
two of those four returned directions:

* ``change_s3_with_s4_w``          ``iauAb(unit(deflected), true) - iauAb(p, 1e30 au)``
* ``change_s3_as_called``          ``iauAb(unit(deflected), true) - iauAb(p, true)``
* ``change_s3_with_s4_w_control``  ``iauAb(unit(deflected), true) - iauAb(p, 1e60 au)``

* ⭐ **Which routine**: ``iauLd``, the one the library's own published cookbook describes as *"valid for solar-system
  targets as well as distant objects, which is not strictly true for either iauLdsun or iauLdn"*. ⛔ No source file
  of the library is read by this program; the documents are quoted in the header with their pages.
* ⭐ **The arithmetic here is declared and is this program's own**, never a routine of the library: the norm
  ``sqrt((x*x + y*y) + z*z)`` and one division per component; one subtraction per component for each change; the
  observer's velocity in units of ``c``, its reciprocal Lorentz factor, each deflector's mass ratio and its two unit
  directions. The native driver does no arithmetic at all: it calls the two routines and writes back what they
  return, so its compiler's contraction of multiply-adds cannot reach any number but the library's own.
* ⭐ **The geometry is declared, never the library's choice**: the observer is the geocentre; the target's position is
  its light-time-corrected one (the SPICE Toolkit's converged Newtonian correction on the pinned short-span kernel);
  each deflector is read at its closest-approach epoch, ``jd_tdb - s*/c`` as a TDB Julian date, with ``s*`` the
  distance along the ray from the observer to the foot of the perpendicular from the deflector at the instant, held
  to ``[0, the ray's length]`` — that Julian date is the one recorded and the one read; the deflectors are the Sun and
  the Venus, Jupiter, Saturn, Uranus and Neptune system barycentres, with their system GMs and equatorial radii from
  the two pinned constants files; ⛔ **a body never deflects light from its own system**; and ⛔ **a ray passing inside
  a deflector's equatorial radius, between the observer and the target, makes a disc element**: the occulting
  deflector is recorded with its geometry, every other deflector ``not_computed``, and no routine is called for it.
* ⭐ **The elements are the values file's own**: its ``state_lt_s`` rows, target by target, instants ascending, in the
  order the file holds them; ``epoch_id`` numbers the instants ascending. With ``--by-body`` each target has instants
  of its own, two around every lattice instant the file names, and the same lattice for all.
* ⛔ **No direction is written** — no leg's output, no of-date longitude: only the three changes, each element's
  inputs and per-deflector states once (on its ``change_s3_with_s4_w`` row, or on its ``inside_disc`` entry), and
  the constants every element was computed with.
* ⛔ **No band, no verdict.** Every section is ``reference_only``; no budget row.
* ⛔ **Recorder, never explainer.**

Usage:
    python generators/r7_deflection.py --kernel de440s.bsp --gm gm_de440.tpc --radii pck00011.tpc \\
        --instants VALUES.jsonl --instants-sha256 HEX --sofa-build DIR --sofa-source DIR --out DIR
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import struct
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Sequence

HERE = Path(__file__).resolve().parent
sys.dont_write_bytecode = True
for _path in (str(HERE.parent / "src"), str(HERE)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from saakshi.fixture import Header, bits, describe_reserved_names, patterned, write_jsonl  # noqa: E402
from saakshi.kernels import verify  # noqa: E402
from saakshi.provenance import generator_for, host_record, today  # noqa: E402

import r7_frame_of_date as frame  # noqa: E402

SCRIPT = "generators/r7_deflection.py"
DRIVER_SOURCE = HERE / "native" / "deflection_legs.c"
DRIVER_VERSION = "V deflection_legs 2"
VALUES_PATH = "standards/r7-deflection.jsonl"
DISTRIBUTION_FILE = "sofa_c-20231011.tar.gz"

GM_FILE_SHA256 = "924ddf4fb9ead9fe8a1aa55780bcabde40b09d00065d58226e24b68d8092f140"
RADII_FILE_SHA256 = "3dff7b1dbeceaa01f25467767d3fa25816051c85d162d1edf04acb310ee28bb1"

C_KM_S = 299_792.458
AU_KM = 149_597_870.7
SECONDS_PER_DAY = 86_400.0
C_KM_PER_DAY = C_KM_S * SECONDS_PER_DAY
J2000 = 2451545.0
#: ⭐ The chosen arguments, ⛔ from no kernel: the deflection limiter, and the two far Sun distances.
DLIM = 1.0e-20
SUN_FAR_AU = 1.0e30
SUN_CONTROL_AU = 1.0e60

#: The targets, NAIF codes, in the order the values file holds them.
TARGETS: tuple[int, ...] = (10, 301, 199, 299, 4, 5, 6, 7, 8, 9)
#: The deflectors, NAIF ascending, each with the body its radius is read for and the codes of its own system.
DEFLECTORS: tuple[dict[str, Any], ...] = (
    {"id": 2, "radius_of": 299, "system": (2, 299)},
    {"id": 5, "radius_of": 599, "system": (5,)},
    {"id": 6, "radius_of": 699, "system": (6,)},
    {"id": 7, "radius_of": 799, "system": (7,)},
    {"id": 8, "radius_of": 899, "system": (8,)},
    {"id": 10, "radius_of": 10, "system": (10,)},
)
SUN = 10

#: The three sections, each named for the change it holds, with the routine token its reader compares exactly.
ROUTINES: dict[str, str] = {
    "change_s3_with_s4_w": "iauAb(unit(iauLd*(p)),sun=true)-iauAb(p,sun=1e30au)",
    "change_s3_as_called": "iauAb(unit(iauLd*(p)),sun=true)-iauAb(p,sun=true)",
    "change_s3_with_s4_w_control": "iauAb(unit(iauLd*(p)),sun=true)-iauAb(p,sun=1e60au)",
}
SECTIONS: tuple[str, ...] = tuple(ROUTINES)
#: The section whose rows carry each change element's inputs and per-deflector states.
CARRIER = SECTIONS[0]

DOCUMENTS: tuple[dict[str, str], ...] = (
    {"routine": "iauAb", "file": "doc/sofa_ast_c.pdf", "page": "printed p. 29 (iauAb, GIVEN)",
     "words": "pnat double natural direction to the source (unit vector); v double[3] v: observer barycentric "
              "velocity in units of c; s double distance between the Sun and the observer (au); bm1 double "
              "(1 − |v|²))^(1/2): reciprocal of Lorenz factor"},
    {"routine": "iauAb", "file": "doc/sofa_ast_c.pdf", "page": "printed p. 29 (iauAb, Note 1)",
     "words": "The gravitational potential term from Eq. (7) in Klioner (2003) is added, taking into account only "
              "the Sun's contribution. This has a maximum effect of about 0.4 µas."},
    {"routine": "iauLd", "file": "doc/sofa_ast_c.pdf", "page": "printed p. 11 (section 4.3)",
     "words": "The function iauLd is quite general. ... Its arguments include (among other things) the mass of the "
              "body and full details of the geometrical arrangement. The latter means the function is valid for "
              "solar-system targets as well as distant objects, which is not strictly true for either iauLdsun or "
              "iauLdn."},
    {"routine": "iauLd", "file": "doc/sofa_ast_c.pdf", "page": "printed p. 82 (iauLd, Note 3)",
     "words": "The barycentric position of the deflecting body should ideally correspond to the time of closest "
              "approach of the light ray to the body."},
    {"routine": "iauLd", "file": "doc/sofa_ast_c.pdf", "page": "printed p. 82 (iauLd, Note 7)",
     "words": "To accumulate total light deflection taking into account the contributions from several bodies, call "
              "the present routine for each body in succession, in decreasing order of distance from the observer."},
    {"routine": "iauLdn", "file": "doc/sofa_ast_c.pdf", "page": "printed p. 83 (iauLdn)",
     "words": "For a star, apply light deflection by multiple solar-system bodies, as part of transforming "
              "coordinate direction into natural direction."},
    {"routine": "iauLdn", "file": "doc/sofa_ast_c.pdf", "page": "printed p. 83 (iauLdn, Note 5)",
     "words": "If a different treatment is preferred, the user has the option of instead using the iauLd function. "
              "Similarly, iauLd can be used for cases where the source is nearby, not a star."},
    {"routine": "iauLd, iauAb", "file": "doc/sofa_ast_c.pdf", "page": "printed p. 2 (Figure 1)",
     "words": "astrometric [ α, δ ] → light deflection → aberration → GCRS [ α, δ ]"},
)

NOTES = (
    "The observer is the geocentre (NAIF 399): its barycentric position and velocity at the instant, frame J2000 of "
    "the SPICE Toolkit, on the short-span kernel named in oracle.geometry. The target's position is light-time "
    "corrected by the toolkit's converged Newtonian correction (CN), observer 399; p is its unit direction and "
    "light_time_s the light time the toolkit returned. The Sun-observer distance is the geometric one at the "
    "instant, in au of 149597870.7 km. observer_velocity_c is the velocity divided by c = 299792.458 km/s per "
    "component, and reciprocal_lorentz_factor is sqrt(1 - ((vx*vx + vy*vy) + vz*vz)). "
    "Deflectors: the Sun (10) and the Venus, Jupiter, Saturn, Uranus and Neptune system barycentres (2, 5, 6, 7, 8). "
    "Own-system rule: a deflector is not applied to a target in its own system - Sun {10}; Venus {2, 299}; "
    "Jupiter {5}; Saturn {6}; Uranus {7}; Neptune {8}. Each other deflector is read at its closest-approach epoch, "
    "the TDB Julian date jd_tdb - s*/(c in km/day), s* = dot(x_A(t) - x_o, -k) held to [0, |x_o - x_s|], k the unit "
    "vector source -> observer, x_A(t) the deflector at the instant: closest_approach_jd_tdb is that Julian date, "
    "and the deflector's position read there is the one every member of its entry was computed from. "
    "Disc test, at that position: s_ca = dot(x_A - x_o, -k), b = |(x_A - x_o) x k|; the ray is inside the disc when "
    "0 < s_ca < |x_o - x_s| and b < the deflector's equatorial radius. An element with a ray inside a disc is an "
    "inside_disc entry: the occulting deflector with its geometry, every other deflector not_computed, no routine "
    "called. Otherwise: mass_ratio = GM_A / GM_Sun (system GMs, as the toolkit parsed the constants file); "
    "q = unit(x_s - x_A); e = unit(x_o - x_A); em_au = |x_o - x_A| / au. iauLd is called once per applied deflector "
    "in decreasing em_au, with dlim = oracle.legs.dlim_bits; its result is normalised here, n = sqrt((x*x + y*y) + "
    "z*z) and one division per component; iauAb is called on it at the true Sun distance, and on p at 1e30 au, at "
    "the true distance and at 1e60 au; each change is one IEEE subtraction per component, in the order the routine "
    "tokens state. unit() everywhere is that same normalisation. No leg's direction is recorded."
)


class Refusal(Exception):
    """A condition under which nothing may be written."""


def unit(x: Sequence[float]) -> list[float]:
    """⭐ The declared normalisation: ``sqrt((x*x + y*y) + z*z)``, then one division per component."""
    n = math.sqrt((x[0] * x[0] + x[1] * x[1]) + x[2] * x[2])
    return [x[0] / n, x[1] / n, x[2] / n]


def norm(x: Sequence[float]) -> float:
    return math.sqrt((x[0] * x[0] + x[1] * x[1]) + x[2] * x[2])


def dot(a: Sequence[float], b: Sequence[float]) -> float:
    return (a[0] * b[0] + a[1] * b[1]) + a[2] * b[2]


def cross(a: Sequence[float], b: Sequence[float]) -> list[float]:
    return [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]]


def sub(a: Sequence[float], b: Sequence[float]) -> list[float]:
    return [a[0] - b[0], a[1] - b[1], a[2] - b[2]]


def value_of(text: str) -> float:
    return struct.unpack(">d", bytes.fromhex(text))[0]


# ======================================================================================
# The geometry
# ======================================================================================


def closest_approach(x_a0: Sequence[float], x_o: Sequence[float], k: Sequence[float], length: float) -> float:
    """``s*``: the distance from the observer along the ray to the foot of the perpendicular from the deflector,
    held to ``[0, length]`` by comparison."""
    s = dot(sub(x_a0, x_o), [-k[0], -k[1], -k[2]])
    if s < 0.0:
        return 0.0
    if s > length:
        return length
    return s


def inside_disc(x_a: Sequence[float], x_o: Sequence[float], k: Sequence[float], length: float, radius: float
                ) -> tuple[bool, float, float]:
    """Whether the ray passes inside the deflector's radius between observer and source; and ``s_ca``, ``b``."""
    r = sub(x_a, x_o)
    s_ca = dot(r, [-k[0], -k[1], -k[2]])
    b = norm(cross(r, k))
    return (0.0 < s_ca < length and b < radius), s_ca, b


def applicable(target: int, deflector: dict[str, Any]) -> bool:
    """⛔ A body never deflects light from its own system."""
    return target not in deflector["system"]


def change(minuend: Sequence[float], subtrahend: Sequence[float]) -> list[float]:
    """⭐ One IEEE subtraction per component."""
    return [minuend[0] - subtrahend[0], minuend[1] - subtrahend[1], minuend[2] - subtrahend[2]]


# ======================================================================================
# The inputs
# ======================================================================================


def read_elements(path: Path, expected: str, *, targets: Sequence[int] = TARGETS, by_body: bool = False,
                  own_instants: bool = False) -> tuple[list[tuple[int, float]], dict[str, str], dict[str, Any]]:
    """The values file's ``state_lt_s`` elements ``(target, jd_tdb)`` in its own order, by its digest.

    ⛔ Refused unless the file is the one named, every ``jd_tdb`` is its pattern's number, no element repeats, and the
    elements are every target of ``targets`` (default :data:`TARGETS`) at every instant, target by target in that
    order, instants ascending. ⭐ ``by_body``: every target at its own instants instead, target by target in that order,
    ascending, one ``minus`` and one ``plus`` around each of the lattice instants, which are the same for every target.
    ⭐ ``own_instants``: every target at its own instants, as many as the file has, in the same order.
    Returns the elements, the ``epoch_id`` of each instant's pattern (``e000`` ... ascending), and the source.
    """
    if by_body and own_instants:
        raise Refusal("--by-body and --own-instants are two readings of one file; name one")
    data = path.read_bytes()
    actual = hashlib.sha256(data).hexdigest()
    if actual != expected:
        raise Refusal(f"the values file's sha256 is {actual}, not {expected}")
    lines = data.decode("utf-8").splitlines()
    header = json.loads(lines[0])
    if header.get("reference") != "R1":
        raise Refusal("the values file is not a geocentric values file of R1")
    elements: list[tuple[int, float]] = []
    sides: dict[int, list[tuple[Any, Any]]] = {t: [] for t in targets}
    seen: set[tuple[int, str]] = set()
    for number, line in enumerate(lines[1:], start=2):
        row = json.loads(line)
        if row.get("section") != "state_lt_s":
            continue
        jd, pattern, target = row.get("jd_tdb"), row.get("jd_tdb_bits"), row.get("target")
        if not isinstance(jd, float) or bits(jd) != pattern:
            raise Refusal(f"line {number}: jd_tdb and its pattern are different numbers")
        if not isinstance(target, int) or isinstance(target, bool):
            raise Refusal(f"line {number}: the target is not an integer NAIF code")
        if (target, pattern) in seen:
            raise Refusal(f"line {number}: the element ({target}, {pattern}) is repeated")
        seen.add((target, pattern))
        elements.append((target, jd))
        if by_body:
            sides.setdefault(target, []).append((row.get("lattice_jd_tdb_bits"), row.get("stencil")))
    own = {t: [jd for target, jd in elements if target == t] for t in targets}
    if own_instants and (not all(own.values()) or elements != [(t, jd) for t in targets for jd in sorted(own[t])]):
        raise Refusal(f"the values file's state_lt_s rows are not every target of {list(targets)} at instants of its own, "
                      "target by target in that order, instants ascending")
    if by_body:
        parents = {parent for found in sides.values() for parent, _ in found}
        want = sorted((parent, side) for parent in parents if isinstance(parent, str) for side in ("minus", "plus"))
        if (not want or elements != [(t, jd) for t in targets for jd in sorted(own[t])]
                or any(sorted(found, key=str) != sorted(want, key=str) for found in sides.values())):
            raise Refusal(f"the values file's state_lt_s rows are not every target of {list(targets)} at its two instants "
                          "around each lattice instant, target by target in that order, instants ascending")
    instants = sorted({jd for _, jd in elements})
    if not (by_body or own_instants) and elements != [(t, jd) for t in targets for jd in instants]:
        raise Refusal(f"the values file's state_lt_s rows are not every target of {list(targets)} at each of its "
                      "instants, target by target in that order, instants ascending")
    epoch_ids = {bits(jd): f"e{k:03d}" for k, jd in enumerate(instants)}
    gen = header.get("generator", {})
    source = {"file_sha256": actual, "count": len(instants),
              "produced_by": (f"{gen.get('repo')} {gen.get('script')} at {gen.get('commit')}: the instants of the "
                              "state_lt_s rows of the geocentric values file it wrote, read by that file's digest")}
    return elements, epoch_ids, source


def constants(gm_file: Path, radii_file: Path, sp) -> dict[int, dict[str, float]]:
    """Each deflector's system GM and its body's equatorial radius, through the toolkit, from the pinned files."""
    for path, pin in ((gm_file, GM_FILE_SHA256), (radii_file, RADII_FILE_SHA256)):
        if hashlib.sha256(path.read_bytes()).hexdigest() != pin:
            raise Refusal(f"{path.name} is not the file pinned")
    sp.furnsh(str(gm_file))
    sp.furnsh(str(radii_file))
    out = {}
    for d in DEFLECTORS:
        gm = float(sp.bodvcd(d["id"], "GM", 1)[1][0])
        radius = float(sp.bodvcd(d["radius_of"], "RADII", 3)[1][0])
        out[d["id"]] = {"gm_km3_s2": gm, "equatorial_radius_km": radius}
    return out


def et_of(jd: float) -> float:
    """TDB seconds past J2000 of a TDB Julian date — the one conversion every read here takes."""
    return (jd - J2000) * SECONDS_PER_DAY


def geometry(elements: list[tuple[int, float]], kernel: Path, consts: dict, sp) -> list[dict[str, Any]]:
    """Per element: its inputs, and either its applied deflectors in the order ``iauLd`` takes them, or its disc."""
    sp.furnsh(str(kernel))
    observers: dict[float, dict[str, Any]] = {}
    out = []
    for target, jd in elements:
        et = et_of(jd)
        if jd not in observers:
            state_o, _ = sp.spkezr("399", et, "J2000", "NONE", "0")
            x_o, v_o = [float(x) for x in state_o[:3]], [float(x) for x in state_o[3:]]
            sun, _ = sp.spkpos("10", et, "J2000", "NONE", "0")
            v = [x / C_KM_S for x in v_o]
            observers[jd] = {"x_o": x_o, "v_o": v_o, "v": v, "bm1": math.sqrt(1.0 - dot(v, v)),
                             "s_au": norm(sub(x_o, [float(x) for x in sun])) / AU_KM}
        o = observers[jd]
        x_o = o["x_o"]
        r, lt = sp.spkpos(str(target), et, "J2000", "CN", "399")
        r = [float(x) for x in r]
        x_s = [x_o[i] + r[i] for i in range(3)]
        k = unit(sub(x_o, x_s))
        length = norm(r)
        p = unit(r)
        inputs = {"observer_position_km": x_o, "observer_velocity_km_s": o["v_o"], "observer_velocity_c": o["v"],
                  "reciprocal_lorentz_factor": o["bm1"], "p": p, "sun_distance_au": o["s_au"],
                  "light_time_s": float(lt)}
        states, applied, occulting = [], [], []
        for d in DEFLECTORS:
            if not applicable(target, d):
                states.append({"deflector": d["id"], "state": "not_applicable_own_system"})
                continue
            x_a0 = [float(x) for x in sp.spkpos(str(d["id"]), et, "J2000", "NONE", "0")[0]]
            s_star = closest_approach(x_a0, x_o, k, length)
            jd_ca = jd - s_star / C_KM_PER_DAY  # ⭐ the epoch as a TDB Julian date: the one recorded and the one read
            x_a = [float(x) for x in sp.spkpos(str(d["id"]), et_of(jd_ca), "J2000", "NONE", "0")[0]]
            radius = consts[d["id"]]["equatorial_radius_km"]
            inside, s_ca, b = inside_disc(x_a, x_o, k, length, radius)
            em_au = norm(sub(x_o, x_a)) / AU_KM
            entry = {"deflector": d["id"], "state": "ray_inside_disc" if inside else "applied",
                     "mass_ratio": consts[d["id"]]["gm_km3_s2"] / consts[SUN]["gm_km3_s2"],
                     "q": unit(sub(x_s, x_a)), "e": unit(sub(x_o, x_a)), "em_au": em_au,
                     "closest_approach_jd_tdb": jd_ca, "s_ca_km": s_ca, "b_km": b, "equatorial_radius_km": radius}
            states.append(entry)
            (occulting if inside else applied).append(entry)
        if len(occulting) > 1:
            raise Refusal(f"target {target} at {bits(jd)}: the ray is inside {len(occulting)} discs; the record names "
                          "exactly one occulting deflector")
        if occulting:
            # ⛔ A disc element: the occulting deflector with its geometry, every other not_computed, nothing called.
            states = [s if s is occulting[0] else {"deflector": s["deflector"], "state": "not_computed"}
                      for s in states]
            out.append({"target": target, "jd": jd, "inputs": inputs, "states": states, "disc": True})
            continue
        # ⭐ Decreasing distance from the observer (the routine's own note); a stable sort keeps NAIF order at a tie.
        order = sorted(applied, key=lambda s: -s["em_au"])
        out.append({"target": target, "jd": jd, "inputs": inputs, "states": states, "disc": False, "order": order})
    return out


# ======================================================================================
# The library
# ======================================================================================


def build_driver(build: Path, source: Path, work: Path) -> tuple[Path, dict[str, Any]]:
    binary = work / "deflection_legs"
    done = subprocess.run(["cc", *frame.DRIVER_CFLAGS, f"-I{source}", str(DRIVER_SOURCE),
                           str(build / "lib" / "libsofa_c.a"), "-lm", "-o", str(binary)],
                          capture_output=True, text=True, check=False)
    if done.returncode != 0:
        raise Refusal(f"the driver did not build: {done.stderr[-600:]}")
    compiler = subprocess.run(["cc", "--version"], capture_output=True, text=True, check=True).stdout.splitlines()[0]
    target = subprocess.run(["cc", "-dumpmachine"], capture_output=True, text=True, check=True).stdout.strip()
    return binary, {"source": {"path": "generators/native/deflection_legs.c",
                               "sha256": hashlib.sha256(DRIVER_SOURCE.read_bytes()).hexdigest()},
                    "binary_sha256": hashlib.sha256(binary.read_bytes()).hexdigest(),
                    "compiler": compiler, "target": target, "cflags": list(frame.DRIVER_CFLAGS)}


def run_driver(binary: Path, lines: list[str], answer: str) -> dict[int, list[float]]:
    """One fresh child for all the requests; every request answered once, by a line of the expected kind."""
    done = subprocess.run([str(binary)], input="\n".join(lines) + "\n", capture_output=True, text=True, check=False,
                          timeout=600)
    out = done.stdout.splitlines()
    if done.returncode != 0 or not out or out[0] != DRIVER_VERSION:
        raise Refusal(f"the driver stopped (exit {done.returncode}): {(out[-1] if out else done.stderr)[:200]}")
    answers: dict[int, list[float]] = {}
    for line in out[1:]:
        parts = line.split()
        if len(parts) != 5 or parts[0] != answer or int(parts[1]) in answers:
            raise Refusal(f"the driver answered {line[:60]!r}")
        answers[int(parts[1])] = [value_of(h) for h in parts[2:]]
    if sorted(answers) != list(range(len(lines))):
        raise Refusal(f"{len(answers)} answers for {len(lines)} requests")
    return answers


def deflect_requests(elements: list[dict[str, Any]]) -> list[str]:
    """``iauLd`` in succession over each change element's applied deflectors, in the order taken."""
    lines = []
    for el in elements:
        fields = ["D", str(len(lines)), *(bits(x) for x in el["inputs"]["p"]), str(len(el["order"]))]
        for s in el["order"]:
            fields += [bits(s["mass_ratio"]), *(bits(x) for x in s["q"]), *(bits(x) for x in s["e"]),
                       bits(s["em_au"]), bits(DLIM)]
        lines.append(" ".join(fields))
    return lines


def aberrate_requests(elements: list[dict[str, Any]], deflected: dict[int, list[float]]) -> list[str]:
    """Four ``iauAb`` calls per change element: (unit(deflected), true), (p, 1e30), (p, true), (p, 1e60)."""
    lines = []
    for i, el in enumerate(elements):
        x = el["inputs"]
        v, s, bm1 = [bits(c) for c in x["observer_velocity_c"]], x["sun_distance_au"], x["reciprocal_lorentz_factor"]
        for direction, distance in ((unit(deflected[i]), s), (x["p"], SUN_FAR_AU), (x["p"], s),
                                    (x["p"], SUN_CONTROL_AU)):
            lines.append(" ".join(["A", str(len(lines)), *(bits(c) for c in direction), *v, bits(distance),
                                   bits(bm1)]))
    return lines


def changes(proper: dict[int, list[float]], i: int) -> dict[str, list[float]]:
    on, far, as_called, control = (proper[4 * i + j] for j in range(4))
    return {"change_s3_with_s4_w": change(on, far), "change_s3_as_called": change(on, as_called),
            "change_s3_with_s4_w_control": change(on, control)}


# ======================================================================================
# The record
# ======================================================================================

INPUT_ORDER = ("observer_position_km", "observer_velocity_km_s", "observer_velocity_c", "reciprocal_lorentz_factor",
               "p", "sun_distance_au", "light_time_s")
APPLIED_ORDER = ("mass_ratio", "q", "e", "em_au", "closest_approach_jd_tdb", "s_ca_km", "b_km", "equatorial_radius_km")
DISC_ORDER = ("closest_approach_jd_tdb", "s_ca_km", "b_km", "em_au", "equatorial_radius_km")


def pairs(source: dict[str, Any], names: Sequence[str]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for name in names:
        out.update(patterned(name, source[name]))
    return out


def state_record(state: dict[str, Any]) -> dict[str, Any]:
    head = {"deflector": state["deflector"], "state": state["state"]}
    if state["state"] == "applied":
        return {**head, **pairs(state, APPLIED_ORDER)}
    if state["state"] == "ray_inside_disc":
        return {**head, **pairs(state, DISC_ORDER)}
    return head


def records(elements: list[dict[str, Any]], proper: dict[int, list[float]], epoch_ids: dict[str, str]
            ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """The rows (three per change element, in element order) and the ``inside_disc`` entries (in element order)."""
    rows, disc = [], []
    change_index = 0
    for el in elements:
        inputs = pairs(el["inputs"], INPUT_ORDER)
        states = [state_record(s) for s in el["states"]]
        if el["disc"]:
            disc.append({"jd_tdb_bits": bits(el["jd"]), "target": el["target"], "inputs": inputs,
                         "deflector_states": states})
            continue
        values = changes(proper, change_index)
        change_index += 1
        for section in SECTIONS:
            row = {"section": section, "epoch_id": epoch_ids[bits(el["jd"])], **patterned("jd_tdb", el["jd"]),
                   "target": el["target"], **patterned("value", values[section])}
            if section == CARRIER:
                row.update(inputs)
                row["deflector_states"] = states
            rows.append(row)
    return rows, disc


def chosen_targets(text: str) -> tuple[int, ...]:
    """⛔ Refused unless every code is one of :data:`TARGETS`, none repeats, and they keep that table's order."""
    try:
        codes = tuple(int(part) for part in text.split(","))
    except ValueError:
        raise Refusal(f"--targets {text!r} is not a comma-separated list of integer codes") from None
    if not codes or any(c not in TARGETS for c in codes) or list(codes) != [t for t in TARGETS if t in codes]:
        raise Refusal(f"--targets {text!r} is not a subsequence of {list(TARGETS)}")
    return codes


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    for name in ("--kernel", "--gm", "--radii", "--instants", "--sofa-build", "--sofa-source", "--out"):
        parser.add_argument(name, required=True, type=Path)
    parser.add_argument("--instants-sha256", required=True)
    parser.add_argument("--targets", default=",".join(str(t) for t in TARGETS),
                        help="the targets the values file holds, in its order: a subsequence of the ten (default all)")
    parser.add_argument("--by-body", action="store_true",
                        help="each target has its own two instants around every lattice instant of the values file")
    parser.add_argument("--own-instants", action="store_true", help="each target has instants of its own")
    args = parser.parse_args(argv)
    targets = chosen_targets(args.targets)
    import spiceypy as sp  # noqa: PLC0415

    generator = generator_for(HERE / Path(SCRIPT).name)
    print(describe_reserved_names())
    if (args.out / VALUES_PATH).exists():
        raise Refusal(f"{args.out / VALUES_PATH} exists; a record is never overwritten")
    pin = verify(args.kernel)
    build = frame.read_build(args.sofa_build, args.sofa_source)
    element_keys, epoch_ids, source = read_elements(args.instants, args.instants_sha256, targets=targets,
                                                    by_body=args.by_body, own_instants=args.own_instants)
    try:
        consts = constants(args.gm, args.radii, sp)
        elements = geometry(element_keys, args.kernel, consts, sp)
    finally:
        sp.kclear()
    changed = [el for el in elements if not el["disc"]]
    with tempfile.TemporaryDirectory() as work:
        binary, driver = build_driver(args.sofa_build, args.sofa_source, Path(work))
        deflected = run_driver(binary, deflect_requests(changed), "N")
        proper = run_driver(binary, aberrate_requests(changed, deflected), "P")
    rows, disc = records(elements, proper, epoch_ids)
    counts = {"change_elements": len(changed), "disc_elements": len(disc),
              "rows_by_section": {s: sum(1 for r in rows if r["section"] == s) for s in SECTIONS}}
    header = Header(
        fixture_kind="numeric_pin",
        reference="R7",
        generator=generator,
        generated=today(),
        title="Light deflection by the IAU SOFA library for a finite-distance source: three change vectors per element",
        oracle={
            "implementation": "sofa",
            "library": "IAU SOFA (Standards of Fundamental Astronomy), C",
            "release": f"SOFA-Issue {frame.RELEASE}",
            "distribution": {"file": DISTRIBUTION_FILE, "sha256": frame.TARBALL_SHA256},
            "licence": {"sha256": frame.LICENCE_SHA256},
            "routines": dict(ROUTINES),
            "time_argument": {"scale": "TDB", "from": "TDB", "conversion": "none",
                              "instants": {"file_sha256": source["file_sha256"], "produced_by": source["produced_by"]}},
            "build": build,
            "driver": driver,
            "legs": {"dlim_bits": bits(DLIM), "sun_distance_far_au_bits": bits(SUN_FAR_AU),
                     "sun_distance_control_au_bits": bits(SUN_CONTROL_AU)},
            "geometry": {
                "toolkit": sp.tkvrsn("TOOLKIT"),
                "binding": f"spiceypy {sp.__version__}",
                "kernel": {"dataset": pin.dataset, "sha256": pin.sha256, "profile": pin.profile},
                "text_kernels": {"gm_sha256": GM_FILE_SHA256, "radii_sha256": RADII_FILE_SHA256},
            },
            "documents": [dict(d) for d in DOCUMENTS],
            "acknowledgement": ("Software Routines from the IAU SOFA Collection were used. Copyright © International "
                                "Astronomical Union Standards of Fundamental Astronomy (http://www.iausofa.org)"),
            "host": host_record(),
        },
        request={"instants": {"from": source["file_sha256"], "count": source["count"],
                              **({"by_body": [{"target": t, "count": sum(1 for x, _ in element_keys if x == t)}
                                              for t in targets]} if args.by_body or args.own_instants else {})},
                 "targets": list(targets), "deflectors": [d["id"] for d in DEFLECTORS],
                 "regenerate": f"{SCRIPT} --kernel <de440s.bsp> --gm <gm_de440.tpc> --radii <pck00011.tpc> "
                               "--instants <geocentric values file> --instants-sha256 <hex> --sofa-build <dir> "
                               "--sofa-source <dir> --out <dir>" + (" --by-body" if args.by_body else " --own-instants" if args.own_instants else "")},
        classification={s: {"class": "reference_only"} for s in SECTIONS},
        section_units={s: {"value": ["none", "none", "none"]} for s in SECTIONS},
        header_members={
            "inside_disc": disc,
            "deflector_constants": [{"deflector": d["id"], **pairs(consts[d["id"]], ("gm_km3_s2",
                                                                                      "equatorial_radius_km"))}
                                    for d in DEFLECTORS],
        },
        row_schema={
            "section": " | ".join(SECTIONS),
            "value": "the change: the routine token of the row's section, GCRS x y z, dimensionless",
            "target": "the target's NAIF code",
            "inputs": f"on {CARRIER} rows and inside_disc entries, once per element: " + ", ".join(INPUT_ORDER),
            "deflector_states": "per deflector, NAIF ascending: applied | not_applicable_own_system | "
                                "ray_inside_disc | not_computed, with its geometry where applied or inside the disc",
        },
        summary={**counts, "instants": source["count"], "targets": len(targets)},
        notes=NOTES,
    )
    written = write_jsonl(args.out / VALUES_PATH, header, rows, declared_sections=list(SECTIONS))
    digest = hashlib.sha256((args.out / VALUES_PATH).read_bytes()).hexdigest()
    print(f"wrote {written} rows -> {args.out / VALUES_PATH} (sha256 {digest[:16]}...); {counts}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (Refusal, frame.Refusal) as exc:
        print(f"REFUSED: {exc}", file=sys.stderr)
        raise SystemExit(2)
