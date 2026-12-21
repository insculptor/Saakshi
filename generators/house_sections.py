"""House cusps read again, in sections the convention grid does not hold: the edge of refusal, the south, two more.

What is recorded, by the entry points and in the row shape of ``convention_grid.py``, whose child, admission rule and
row reading this file uses as they stand:

1. **the edge of refusal** — four methods (``P K T O``) from the sidereal angle, at three stated obliquities, at five
   stated latitudes and at eight latitudes close to 90 degrees less the obliquity, on both sides of it; and two of
   them (``P K``) from an instant, at the same eight distances from 90 degrees less that instant's true obliquity;
2. **southern latitudes, each beside its mirror** — the twenty-one methods from the sidereal angle, at six southern
   latitudes, each reading beside the one at the angle plus 180 degrees, the latitude north and the Sun's declination
   with its sign changed; and at 0 and 0.001 degree on either side of it;
3. **the method that takes the Sun's declination** (``I``), at two latitudes beyond the polar circle: from every hour
   of one June day in the north and of one December day in the south, and from the sidereal angle at four declinations;
4. **the letter** ``G``, which the grid does not hold and whose return has a shape of its own.

⭐ **The sidereal angles** are 0.5 + 15 k degrees, k = 0 .. 23. The method ``I`` is always handed a declination by the
sidereal-angle entry point.

⭐ **Every reading is one call in its own fresh** ``-I`` **interpreter**, under each of the grid's two conditions
(``files_absent``, ``files_present``), admitted only if the calls it made are exactly the declared ones.

⭐ **The controls file**, beside the readings: every reading again in one interpreter per condition, in the plan's order
(``warm``) and in a permuted order (``permuted``); and a sample of an earlier record's sidereal-angle rows, read again
by their arguments' bits (``earlier_record``). Each control row says whether its answer is the section's, or the
record's, bit for bit. ⭐ An answer that is not is recorded with its row, never refused.

⛔ **No band, no class but** ``reference_only``, **no budget row, no verdict.** ⛔ **Recorder, never explainer.** Nothing
here says how the library computes anything, or that a mirror ought to agree.

⛔ Refused before any reading: a dirty or commitless tree; an output that exists; a binding, library or data directory
that is not the pinned one; an earlier record whose digest is not the one given. While reading: whatever
``convention_grid.py`` refuses. After: a directory left holding anything, or a count other than the plan's.
**Recorded, never refused**: the library raising, with its text as returned.

Usage (a clean tree; the binding of ``requirements.txt``):
    python generators/house_sections.py --ephe-path DIR --earlier-readings FILE --earlier-readings-sha256 HEX \\
        --out DIR [--workers N]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import random
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

HERE = Path(__file__).resolve().parent
sys.dont_write_bytecode = True
for _path in (HERE.parent / "src", HERE):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

import convention_grid as grid  # noqa: E402
from convention_grid import C, CONDITIONS, SUNSHINE, Call, Item, Refusal  # noqa: E402

from saakshi.fixture import (Header, bits, check_jsonl, describe_reserved_names, patterned,  # noqa: E402
                             redact_environment, write_jsonl)
from saakshi.provenance import generator_for, host_record, today  # noqa: E402

SCRIPT = "generators/house_sections.py"
READINGS_PATH = Path("house-sections.jsonl")
CONTROLS_PATH = Path("house-sections-controls.jsonl")

# ======================================================================================
# What is asked, written as numbers
# ======================================================================================

ARMCS: tuple[float, ...] = tuple(0.5 + 15.0 * k for k in range(24))
OBLIQUITY = 23.44

EDGE_SYSTEMS = "PKTO"
EDGE_OBLIQUITIES: tuple[float, ...] = (23.0, 23.44, 24.0)
EDGE_LATITUDES: tuple[float, ...] = (65.0, 65.5, 66.0, 66.5, 67.0)
#: Degrees from 90 less the obliquity.
EDGE_OFFSETS: tuple[float, ...] = (-0.1, -0.01, -0.001, -0.0001, 0.0001, 0.001, 0.01, 0.1)
EDGE_INSTANT_SYSTEMS = "PK"
#: The one instant of the edge's instant form, 2000-01-01 12h UT, at longitude 0.
EDGE_INSTANT: tuple[str, float] = ("h20000101_12", grid.jd_ut((2000, 1, 1), 720.0))
EDGE_LONGITUDE = 0.0

SOUTHERN_LATITUDES: tuple[float, ...] = (-13.0, -33.9, -54.8, -64.1466, -69.6492, -78.2232)
EQUATOR_LATITUDES: tuple[float, ...] = (0.0, 0.001, -0.001)
MIRROR_DECLINATIONS: tuple[float, ...] = (20.0, -20.0)

#: The Sunshine method's two sites, from the grid's own list, and its two dates: ``(date, sign of the latitude)``.
SUNSHINE_SITES: tuple[tuple[str, float, float], ...] = tuple(
    (s, la, lo) for s, la, lo, _g in grid.SITES if s in ("tromso", "longyearbyen"))
SUNSHINE_DATES: tuple[tuple[tuple[int, int, int], float], ...] = (((2026, 6, 21), 1.0), ((2026, 12, 21), -1.0))
SUNSHINE_DECLINATIONS: tuple[float, ...] = (23.4, 15.0, -15.0, -23.4)

SECTORS = "G"
SECTOR_LATITUDES: tuple[float, ...] = (26.4499, 60.1699, -33.9, 66.5, 66.6, 69.6492)
#: How many doubles the letter ``G`` returns, ``(first sequence, second)``: read in a pilot before this was written.
SECTOR_RETURN: tuple[int, int] = (36, 8)

#: ⛔ The reading count of each section under one condition. A plan of any other length refuses the run.
PLANNED: dict[str, int] = {
    "house_inputs": 49,
    "edge_by_angle": 3744,
    "edge_by_instant": 16,
    "southern_mirror": 7920,
    "sunshine_by_instant": 96,
    "sunshine_by_angle": 192,
    "sectors": 144,
}

#: The order of the permuted run and the sample of the earlier record (Python's ``random.Random``).
PERMUTATION_SEED = 20261220
EARLIER_SAMPLE = 50
EARLIER_SEED = 20261220
MANY_TIMEOUT_SECONDS = 900


# ======================================================================================
# The plan
# ======================================================================================


def path_state_of(condition: str) -> str:
    return {c: p for c, p, _bit in CONDITIONS}[condition]


def angle_item(section: str, number: int, condition: str, *, armc: float, latitude: float, obliquity: float,
               letter: str, declination: float | None = None, **more: Any) -> Item:
    """One reading by the sidereal-angle entry point. ⛔ The method ``I`` without a declination is refused."""
    if (letter == SUNSHINE) != (declination is not None):
        raise Refusal(f"the method {letter!r} with the declination {declination!r}")
    base = {"section": section, "reading": number, "condition": condition, "house_system": letter,
            "form": "angle_obliquity_stated" + ("" if declination is None else "_sun_declination"),
            **patterned("armc", armc), **patterned("latitude", latitude), **patterned("obliquity", obliquity),
            **({} if declination is None else patterned("sun_declination", declination)), **more}
    args = (armc, latitude, obliquity, letter.encode("ascii"))
    return Item(base, path_state_of(condition), None,
                Call("houses_armc", args if declination is None else (*args, declination)))


def instant_item(section: str, number: int, condition: str, bit: str, *, instant: tuple[str, float],
                 latitude: float, longitude: float, letter: str, **more: Any) -> Item:
    """One reading by the instant entry point, tropical, under the condition's ephemeris bit."""
    iid, jd = instant
    word = C[bit]
    base = {"section": section, "reading": number, "condition": condition, "house_system": letter,
            "form": "instant_tropical", "requested": word, "instant_id": iid, **patterned("jd_ut", jd),
            **patterned("latitude", latitude), **patterned("longitude", longitude), **more}
    return Item(base, path_state_of(condition), None,
                Call("houses_ex", (jd, latitude, longitude, letter.encode("ascii"), word)))


def sunshine_instants() -> list[tuple[str, float, float]]:
    """``(id, jd, sign of the latitude)``: every whole hour UT of the two dates."""
    return [(f"h{y:04d}{m:02d}{d:02d}_{hour:02d}", grid.jd_ut((y, m, d), 60.0 * hour), sign)
            for (y, m, d), sign in SUNSHINE_DATES for hour in range(24)]


def plan_inputs(condition: str, bit: str) -> list[Item]:
    """The obliquity pseudo-body at the edge's instant, and the Sun's equatorial place at each Sunshine instant."""
    e, state = C[bit], path_state_of(condition)
    iid, jd = EDGE_INSTANT
    items = [Item({"section": "house_inputs", "reading": 0, "condition": condition, "form": "nutation_obliquity",
                   "requested": e, "instant_id": iid, **patterned("jd_ut", jd)}, state, None,
                  Call("calc_ut", (jd, C["ECL_NUT"], e)))]
    word = e | C["FLG_EQUATORIAL"]
    for iid, jd, _sign in sunshine_instants():
        items.append(Item({"section": "house_inputs", "reading": len(items), "condition": condition,
                           "form": "sun_equatorial", "requested": word, "instant_id": iid, **patterned("jd_ut", jd)},
                          state, None, Call("calc_ut", (jd, C["SUN"], word))))
    return items


def inputs_from(rows: Sequence[Mapping[str, Any]]) -> tuple[tuple[float, float], dict[str, float]]:
    """``(true, mean)`` obliquity at the edge's instant and the declination per Sunshine instant, by their bits."""
    obliquity: tuple[float, float] | None = None
    declinations: dict[str, float] = {}
    for row in rows:
        if "values_bits" not in row:
            raise Refusal(f"an input reading returned no value: {row['form']} at {row['instant_id']}")
        values = [grid.unbits(p) for p in row["values_bits"]]
        if row["form"] == "nutation_obliquity":
            obliquity = (values[0], values[1])
        else:
            declinations[row["instant_id"]] = values[1]
    if obliquity is None or set(declinations) != {iid for iid, _jd, _s in sunshine_instants()}:
        raise Refusal("the input readings are not the ones the plan is formed from")
    return obliquity, declinations


def plan_edge_by_angle(condition: str) -> list[Item]:
    items: list[Item] = []
    for eps in EDGE_OBLIQUITIES:
        places = [(la, {"latitude_rule": "stated"}) for la in EDGE_LATITUDES]
        places += [((90.0 - eps) + d, {"latitude_rule": "edge", **patterned("edge_offset", d)}) for d in EDGE_OFFSETS]
        for latitude, more in places:
            for armc in ARMCS:
                for letter in EDGE_SYSTEMS:
                    items.append(angle_item("edge_by_angle", len(items), condition, armc=armc, latitude=latitude,
                                            obliquity=eps, letter=letter, **more))
    return items


def plan_edge_by_instant(condition: str, bit: str, obliquity: tuple[float, float]) -> list[Item]:
    items: list[Item] = []
    true, mean = obliquity
    for d in EDGE_OFFSETS:
        for letter in EDGE_INSTANT_SYSTEMS:
            items.append(instant_item("edge_by_instant", len(items), condition, bit, instant=EDGE_INSTANT,
                                      latitude=(90.0 - true) + d, longitude=EDGE_LONGITUDE, letter=letter,
                                      latitude_rule="edge", **patterned("edge_offset", d),
                                      **patterned("obliquity_true", true), **patterned("obliquity_mean", mean)))
    return items


def method_forms() -> list[tuple[str, float | None]]:
    """The twenty-one methods in the grid's order, the method ``I`` once per declination: 22 forms."""
    return [(letter, d) for letter in grid.HOUSE_SYSTEMS
            for d in (MIRROR_DECLINATIONS if letter == SUNSHINE else (None,))]


def mirrored(armc: float) -> float:
    return math.fmod(armc + 180.0, 360.0)


def plan_southern_mirror(condition: str) -> list[Item]:
    items: list[Item] = []

    def add(**kw: Any) -> None:
        items.append(angle_item("southern_mirror", len(items), condition, obliquity=OBLIQUITY, **kw))

    for latitude in SOUTHERN_LATITUDES:
        first = len(items)
        for armc in ARMCS:
            for letter, d in method_forms():
                add(armc=armc, latitude=latitude, letter=letter, declination=d, side="south")
        block = len(items) - first
        for armc in ARMCS:
            for letter, d in method_forms():
                add(armc=mirrored(armc), latitude=-latitude, letter=letter, declination=None if d is None else -d,
                    side="mirror", mirror_of=len(items) - block)
    for latitude in EQUATOR_LATITUDES:
        for armc in ARMCS:
            for letter, d in method_forms():
                add(armc=armc, latitude=latitude, letter=letter, declination=d, side="equator")
    return items


def plan_sunshine_by_instant(condition: str, bit: str, declinations: Mapping[str, float]) -> list[Item]:
    items: list[Item] = []
    for iid, jd, sign in sunshine_instants():
        for site, latitude, longitude in SUNSHINE_SITES:
            items.append(instant_item("sunshine_by_instant", len(items), condition, bit, instant=(iid, jd),
                                      latitude=sign * latitude, longitude=longitude, letter=SUNSHINE,
                                      site=site if sign > 0 else f"{site}_made_southern",
                                      **patterned("sun_declination", declinations[iid])))
    return items


def plan_sunshine_by_angle(condition: str) -> list[Item]:
    items: list[Item] = []
    for site, latitude, _longitude in SUNSHINE_SITES:
        for d in SUNSHINE_DECLINATIONS:
            for armc in ARMCS:
                items.append(angle_item("sunshine_by_angle", len(items), condition, armc=armc, latitude=latitude,
                                        obliquity=OBLIQUITY, letter=SUNSHINE, declination=d, site=site))
    return items


def plan_sectors(condition: str) -> list[Item]:
    items: list[Item] = []
    for latitude in SECTOR_LATITUDES:
        for armc in ARMCS:
            items.append(angle_item("sectors", len(items), condition, armc=armc, latitude=latitude,
                                    obliquity=OBLIQUITY, letter=SECTORS))
    return items


def plan_readings(condition: str, bit: str, input_rows: Sequence[Mapping[str, Any]]) -> list[Item]:
    """Every section but the inputs, under one condition, in the sections' order."""
    obliquity, declinations = inputs_from(input_rows)
    return [*plan_edge_by_angle(condition), *plan_edge_by_instant(condition, bit, obliquity),
            *plan_southern_mirror(condition), *plan_sunshine_by_instant(condition, bit, declinations),
            *plan_sunshine_by_angle(condition), *plan_sectors(condition)]


def require_counts(rows: Sequence[Mapping[str, Any]]) -> None:
    """⛔ Every section's count, under each condition, is the one written above; no reading is there twice."""
    got = Counter((r["section"], r["condition"]) for r in rows)
    want = {(s, c): n for s, n in PLANNED.items() for c, _p, _b in CONDITIONS}
    if got != want:
        raise Refusal(f"the counts by section and condition are {dict(got)}, not {want}")
    if len({(r["section"], r["condition"], r["reading"]) for r in rows}) != len(rows):
        raise Refusal("a reading's number is there twice")


# ======================================================================================
# Reading: one call per fresh interpreter, and the warm runs
# ======================================================================================


def row_of(item: Item, result: Mapping[str, Any], paths: Mapping[str, str]) -> dict[str, Any]:
    """The grid's own row; ⭐ for the letter ``G`` its return's own shape, held as strictly."""
    if item.base.get("house_system") != SECTORS or "library_error" in result:
        return grid.row_of(item, result, paths)
    parts = result["returned"].get("sequence") or []
    shape = tuple(len(p.get("sequence") or []) for p in parts)
    if shape != SECTOR_RETURN:
        raise Refusal(f"the letter {SECTORS!r} returned sequences of {shape}, not {SECTOR_RETURN}")
    floats: list[float] = []
    ints: list[int] = []
    layout = grid._flatten(result["returned"], floats, ints)
    if ints or len(floats) != sum(SECTOR_RETURN) or not all(math.isfinite(v) for v in floats):
        raise Refusal(f"the letter {SECTORS!r} returned an integer, or a value that is not finite")
    return {**item.base, "call": item.call.encoded(), "return_layout": layout, **patterned("values", floats)}


def measure(items: Sequence[Item], readers: grid.Readers, paths: Mapping[str, str]) -> list[dict[str, Any]]:
    """Every item, each in its own fresh interpreter, in order."""
    rows: list[dict[str, Any]] = []
    for start in range(0, len(items), grid.CHUNK):
        chunk = items[start:start + grid.CHUNK]
        results = readers.take([grid.spec_for(item, paths) for item in chunk])
        rows += [row_of(item, result, paths) for item, result in zip(chunk, results, strict=True)]
        sys.stderr.write(f"{len(rows)} of {len(items)} readings\n")
    return rows


#: The grid's child, up to where it reads its spec: its encoding and its recording of calls, as they stand.
_SPEC_LINE = "spec = json.loads(sys.stdin.read())\n"
if grid._CHILD.count(_SPEC_LINE) != 1:  # pragma: no cover - a change of the grid's child
    raise ImportError("the convention grid's child does not read its spec on the one line this file splits it at")
_MANY = grid._CHILD.split(_SPEC_LINE)[0] + _SPEC_LINE + r"""
swe.set_ephe_path(spec["path"])
answers = []
for call in spec["calls"]:
    function = getattr(swe, call["function"])
    try:
        answers.append({"returned": enc(function(*[dec(a) for a in call["args"]],
                                                 **{k: dec(v) for k, v in call["keywords"].items()}))})
    except swe.Error as exc:
        answers.append({"library_error": str(exc)})
sys.stdout.write(json.dumps({"nonce": os.urandom(16).hex(), "fresh_interpreter": fresh, "calls": calls,
                             "answers": answers}))
"""


def run_many(spec: Mapping[str, Any], work_dir: str) -> dict[str, Any]:
    """Every call of the spec in one fresh interpreter, in the spec's order."""
    proc = subprocess.run([sys.executable, "-I", "-c", _MANY], input=json.dumps(dict(spec)), cwd=work_dir,
                          env=grid.child_environment(), capture_output=True, text=True,
                          timeout=MANY_TIMEOUT_SECONDS, check=False)
    if proc.returncode != 0:
        raise Refusal(f"a warm child failed ({proc.returncode}): {redact_environment(proc.stderr.strip())[-400:]}")
    return json.loads(proc.stdout)


def admit_many(spec: Mapping[str, Any], result: Mapping[str, Any], nonces: set[str]) -> list[Mapping[str, Any]]:
    """⛔ The answers of a warm child that was fresh, was no other, and made exactly the declared calls."""
    if result.get("fresh_interpreter") is not True:
        raise Refusal("a warm child had the library loaded before it was asked")
    declared = [{"function": "set_ephe_path", "args": [{"text": spec["path"]}], "keywords": {}}, *spec["calls"]]
    if result.get("calls") != declared:
        raise Refusal("a warm child's calls were not the declared ones, in their order")
    answers = result.get("answers")
    if not isinstance(answers, list) or len(answers) != len(spec["calls"]):
        raise Refusal("a warm child returned another number of answers than its calls")
    if result.get("nonce") in nonces:
        raise Refusal("two warm runs came back from one child")
    nonces.add(result["nonce"])
    return answers


def permutation(n: int) -> list[int]:
    order = list(range(n))
    random.Random(PERMUTATION_SEED).shuffle(order)
    return order


def answer_of(row: Mapping[str, Any]) -> tuple[Any, ...]:
    """What a reading answered: its layout, its patterns and its flag, or the library's text."""
    return (row.get("return_layout"), tuple(row.get("values_bits") or ()), row.get("returned_flag"),
            row.get("library_error"))


def answer_fields(row: Mapping[str, Any]) -> dict[str, Any]:
    return {k: row[k] for k in ("return_layout", "values", "values_bits", "returned_flag", "library_error")
            if k in row}


def warm_controls(items: Sequence[Item], rows: Sequence[Mapping[str, Any]], paths: Mapping[str, str], work_dir: str,
                  runner: Callable[[Mapping[str, Any], str], dict[str, Any]]) -> list[dict[str, Any]]:
    """Every reading again, warm in the plan's order and warm in the permuted one, one interpreter per condition."""
    out: list[dict[str, Any]] = []
    nonces: set[str] = set()
    for control in ("warm", "permuted"):
        for condition, state, _bit in CONDITIONS:
            mine = [k for k, item in enumerate(items) if item.base["condition"] == condition]
            order = list(range(len(mine))) if control == "warm" else permutation(len(mine))
            spec = {"path": paths[state], "calls": [items[mine[p]].call.encoded() for p in order]}
            answers = admit_many(spec, runner(spec, work_dir), nonces)
            back: dict[int, dict[str, Any]] = {}
            for position, (p, answer) in enumerate(zip(order, answers, strict=True)):
                k = mine[p]
                again = row_of(items[k], answer, paths)
                same = answer_of(again) == answer_of(rows[k])
                back[p] = {"section": control, "of_section": rows[k]["section"], "reading": rows[k]["reading"],
                           "condition": condition, "read_at_position": position, "same_answer_as_section": same,
                           **({} if same else answer_fields(again))}
            out += [back[p] for p in range(len(mine))]
    return out


def earlier_sample(path: Path, expected_sha256: str) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """A sample of the sidereal-angle rows an earlier record holds, in its order; refused unless its digest is given."""
    digest = hashlib.sha256()
    held: list[tuple[int, bytes]] = []
    header: dict[str, Any] = {}
    with path.open("rb") as fh:
        for number, raw in enumerate(fh, start=1):
            digest.update(raw)
            if number == 1:
                header = json.loads(raw)
            elif b'"houses_armc"' in raw:
                held.append((number, raw))
    if digest.hexdigest() != expected_sha256:
        raise Refusal(f"the earlier record's sha256 is {digest.hexdigest()}, not {expected_sha256}")
    if len(held) < EARLIER_SAMPLE:
        raise Refusal(f"the earlier record holds {len(held)} sidereal-angle rows, fewer than {EARLIER_SAMPLE}")
    chosen = sorted(random.Random(EARLIER_SEED).sample(range(len(held)), EARLIER_SAMPLE))
    rows = []
    for position in chosen:
        number, raw = held[position]
        row = json.loads(raw)
        if row["call"]["function"] != "houses_armc" or row["call"]["keywords"] or row["condition"] not in {
                c for c, _p, _b in CONDITIONS}:
            raise Refusal(f"earlier line {number}: not a sidereal-angle reading under a known condition")
        rows.append({"line": number, **row})
    oracle, generator = header.get("oracle") or {}, header.get("generator") or {}
    return rows, {"file_sha256": expected_sha256, "sidereal_angle_rows": len(held), "sampled": len(rows),
                  "sample": "random.Random(seed).sample over those rows' positions, in the file's order",
                  "seed": EARLIER_SEED,
                  "file_generator": {k: generator.get(k) for k in ("repo", "script", "commit")},
                  "file_generated": header.get("generated"), "file_library_version": oracle.get("library_version"),
                  "file_binding": oracle.get("called_via")}


def _argument(node: Mapping[str, Any]) -> float | bytes:
    """⛔ A double whose two forms differ, or an argument of another kind, refuses."""
    if "letter" in node:
        return node["letter"].encode("ascii")
    value = grid.unbits(node["bits"])
    if bits(float(node["number"])) != node["bits"]:
        raise Refusal("an earlier argument and its pattern are different numbers")
    return value


def earlier_controls(earlier: Sequence[Mapping[str, Any]], readers: grid.Readers,
                     paths: Mapping[str, str]) -> list[dict[str, Any]]:
    """Each sampled row's call made again in a fresh interpreter, beside what the record holds."""
    items = [Item({"house_system": r["house_system"], "form": r["form"], "instant_id": r["instant_id"]},
                  path_state_of(r["condition"]), None,
                  Call("houses_armc", tuple(_argument(a) for a in r["call"]["args"]))) for r in earlier]
    out = []
    for r, again in zip(earlier, measure(items, readers, paths), strict=True):
        differing = [i for i, (a, b) in enumerate(zip(again.get("values_bits") or (), r.get("values_bits") or ()))
                     if a != b]
        row = {"section": "earlier_record", "earlier_line": r["line"], "condition": r["condition"],
               "house_system": r["house_system"], "earlier_form": r["form"], "earlier_instant_id": r["instant_id"],
               "earlier_site": r["site"], "call": again["call"], **answer_fields(again),
               "same_answer_as_earlier": answer_of(again) == answer_of(r), "differing_positions": differing}
        if "values_bits" in r:
            row.update(patterned("earlier_values", [grid.unbits(p) for p in r["values_bits"]]))
        if "library_error" in r:
            row["earlier_library_error"] = r["library_error"]
        out.append(row)
    return out


# ======================================================================================
# The files
# ======================================================================================

ROW_SCHEMA: dict[str, str] = {
    "section": " | ".join(PLANNED),
    "reading": "the reading's number within its section, the same under both conditions",
    "form": "angle_obliquity_stated: houses_armc(armc, latitude, obliquity, letter); "
            "angle_obliquity_stated_sun_declination: the same with the declination as the fifth argument; "
            "instant_tropical: houses_ex(jd_ut, latitude, longitude, letter, requested); "
            "house_inputs: calc_ut, by what it reads",
    **{k: grid.ROW_SCHEMA[k] for k in ("condition", "jd_ut", "house_system", "requested", "call", "return_layout",
                                       "values", "returned_flag", "library_error")},
    "instant_id": "the instant's id: h<yyyymmdd>_<hour UT>",
    "armc": "the sidereal angle handed, degrees — `armc_bits` is the value",
    "latitude": "the latitude handed, degrees north — `latitude_bits` is the value",
    "longitude": "the longitude handed, degrees east",
    "obliquity": "the obliquity handed, degrees",
    "sun_declination": "sidereal-angle form: the declination handed. ⭐ Instant form: not handed; component 1 of the "
                       "house_inputs row sun_equatorial at that instant and condition",
    "latitude_rule": "stated: a latitude of the list; edge: (90 - the obliquity) + edge_offset, two binary64 "
                     "operations",
    "edge_offset": "degrees from 90 less the obliquity",
    "obliquity_true": "edge_by_instant: component 0 of the house_inputs row nutation_obliquity, not handed",
    "obliquity_mean": "the same row's component 1, not handed",
    "side": "southern_mirror: south | mirror | equator",
    "mirror_of": "the number of the southern reading this one mirrors",
    "site": "the site whose coordinates are used; <site>_made_southern: its latitude with the sign changed",
}


def request_block(earlier: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "conditions": [{"condition": c, "path": p, "ephemeris_bit": b, "ephemeris_bit_value": C[b]}
                       for c, p, b in CONDITIONS],
        "armc": {"rule": "0.5 + 15 k degrees, k = 0 .. 23", "count": len(ARMCS)},
        "readings_per_condition": dict(PLANNED),
        "sections": {
            "house_inputs": "calc_ut of the nutation and obliquity pseudo-body at the edge's instant; calc_ut of the "
                            "Sun with FLG_EQUATORIAL at every instant of sunshine_by_instant",
            "edge_by_angle": {"house_systems": EDGE_SYSTEMS, "obliquities": list(EDGE_OBLIQUITIES),
                              "stated_latitudes": list(EDGE_LATITUDES), "edge_offsets": list(EDGE_OFFSETS)},
            "edge_by_instant": {"house_systems": EDGE_INSTANT_SYSTEMS, "instant": "2000-01-01 12:00 UT",
                                "longitude": EDGE_LONGITUDE, "edge_offsets": list(EDGE_OFFSETS),
                                "obliquity": "the instant's true obliquity as read under the same condition"},
            "southern_mirror": {"house_systems": grid.HOUSE_SYSTEMS, "obliquity": OBLIQUITY,
                                "southern_latitudes": list(SOUTHERN_LATITUDES),
                                "equator_latitudes": list(EQUATOR_LATITUDES),
                                "sun_declinations": list(MIRROR_DECLINATIONS),
                                "mirror": "armc + 180 reduced to [0, 360), the latitude and the declination with "
                                          "their signs changed. ⚠ A pairing of requests, not a claim that the "
                                          "answers agree"},
            "sunshine_by_instant": {"house_system": SUNSHINE,
                                    "dates": "every whole hour UT of 2026-06-21, at the two sites; of 2026-12-21, at "
                                             "the two latitudes made southern, the longitudes kept"},
            "sunshine_by_angle": {"house_system": SUNSHINE, "obliquity": OBLIQUITY,
                                  "sun_declinations": list(SUNSHINE_DECLINATIONS)},
            "sectors": {"house_system": SECTORS, "obliquity": OBLIQUITY, "latitudes": list(SECTOR_LATITUDES)},
        },
        "sites": [{"site": s, **patterned("latitude", la), **patterned("longitude", lo)}
                  for s, la, lo in SUNSHINE_SITES],
        "regenerate": f"{SCRIPT} --ephe-path <the pinned data files> --earlier-readings <file> "
                      f"--earlier-readings-sha256 {earlier['file_sha256']} --out <a new dir>",
    }


def refusals(rows: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    counted: Counter = Counter()
    asked: Counter = Counter()
    for r in rows:
        key = (r["section"], r["condition"], r.get("house_system", ""), r.get("obliquity", 0.0),
               r.get("latitude", 0.0))
        asked[key] += 1
        if "library_error" in r:
            counted[(*key, r["library_error"])] += 1
    return [{"section": s, "condition": c, "house_system": h, **({"obliquity": e} if e else {}), "latitude": la,
             "message": t, "rows": n, "of": asked[(s, c, h, e, la)]}
            for (s, c, h, e, la, t), n in sorted(counted.items())]


def headers(*, generator, oracle: Mapping[str, Any], rows: Sequence[Mapping[str, Any]],
            controls: Sequence[Mapping[str, Any]], earlier: Mapping[str, Any]) -> tuple[Header, Header]:
    notes = ["⛔ Recorder, never explainer.",
             "⛔ reference_only, with no band and no budget row; nothing is judged.",
             "⭐ Every double carries its bit pattern; the decimal beside it is display.",
             "⭐ A library error is a recorded answer, with its text as returned."]
    common = dict(fixture_kind="numeric_pin", reference="R3", generator=generator, generated=today())
    request = request_block(earlier)
    readings = Header(
        **common, title="House cusps at the edge of refusal, in the south beside the mirror, with the Sun up all day, "
                        "and under the letter G",
        oracle=dict(oracle), request=request,
        classification={s: {"class": "reference_only"} for s in PLANNED}, row_schema=ROW_SCHEMA,
        summary={"readings": len(rows), "readings_planned": len(CONDITIONS) * sum(PLANNED.values()),
                 "rows_by_section": [{"section": s, "condition": c, "rows": n} for (s, c), n in
                                     sorted(Counter((r["section"], r["condition"]) for r in rows).items())],
                 "library_errors": refusals(rows), "host": host_record()},
        notes=notes)
    counts = Counter(r["section"] for r in controls)
    differ = {s: 0 for s in counts}
    for r in controls:
        same = r["same_answer_as_earlier"] if r["section"] == "earlier_record" else r["same_answer_as_section"]
        differ[r["section"]] += same is False
    beside = Header(
        **common, title="Controls of the house sections: warm, permuted, and an earlier record's rows read again",
        oracle={**oracle, "isolation": "warm and permuted: one fresh -I interpreter per condition, every reading in "
                                       "it; earlier_record: one per reading; every child's calls recorded inside it "
                                       "and admitted only if exactly the declared ones"},
        request={**request, "warm": "per condition, one interpreter: the path, then every reading of the file, inputs "
                                    "first, in the plan's order",
                 "permuted": {"rule": "the same, in the order random.Random(seed).shuffle gives the plan's positions",
                              "seed": PERMUTATION_SEED},
                 "earlier_record": dict(earlier)},
        classification={s: {"class": "reference_only"} for s in counts},
        row_schema={"section": " | ".join(counts), "of_section": "warm, permuted: the section of the reading",
                    "reading": "warm, permuted: its number there", "condition": ROW_SCHEMA["condition"],
                    "read_at_position": "the reading's position in its interpreter, after the path",
                    "same_answer_as_section": "the layout, every bit pattern, the flag and the library's text are the "
                                              "section's row's. ⭐ Where they are not, the answer is in this row",
                    "same_answer_as_earlier": "the same, of the earlier record's row",
                    "earlier_line": "the row's line in the earlier record",
                    "earlier_values": "what the earlier record holds; values: what was read now",
                    "earlier_library_error": "the earlier record's text, where the library raised",
                    "differing_positions": "the positions in values whose bits differ",
                    "earlier_form": "the earlier row's form", "earlier_instant_id": "its instant",
                    "earlier_site": "its site", "house_system": ROW_SCHEMA["house_system"],
                    "call": ROW_SCHEMA["call"], "return_layout": ROW_SCHEMA["return_layout"],
                    "values": ROW_SCHEMA["values"], "library_error": ROW_SCHEMA["library_error"]},
        summary={"rows_by_section": dict(counts), "rows_whose_answer_differs": differ, "host": host_record()},
        notes=notes)
    return readings, beside


# ======================================================================================
# The run
# ======================================================================================


def run(*, earlier: Sequence[Mapping[str, Any]], paths: Mapping[str, str], work_dir: str, workers: int,
        runner: Callable[[Mapping[str, Any], str], dict[str, Any]] = grid.run_child,
        many: Callable[[Mapping[str, Any], str], dict[str, Any]] = run_many,
        ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Every reading and every control. ⛔ The counts are the ones written above, and no child answered twice."""
    readers = grid.Readers(work_dir, workers, runner)
    items: list[Item] = []
    rows: list[dict[str, Any]] = []
    for condition, _state, bit in CONDITIONS:
        inputs = plan_inputs(condition, bit)
        input_rows = measure(inputs, readers, paths)
        readings = plan_readings(condition, bit, input_rows)
        items += [*inputs, *readings]
        rows += [*input_rows, *measure(readings, readers, paths)]
    require_counts(rows)
    if len(readers.nonces) != len(rows):
        raise Refusal(f"{len(readers.nonces)} readings were taken; the file holds {len(rows)}")
    controls = [*warm_controls(items, rows, paths, work_dir, many), *earlier_controls(earlier, readers, paths)]
    if len(controls) != 2 * len(rows) + len(earlier):
        raise Refusal(f"{len(controls)} control rows, not {2 * len(rows) + len(earlier)}")
    return rows, controls


def emit(out: Path, files: Sequence[tuple[Path, Header, Sequence[Mapping[str, Any]]]]) -> None:
    """⛔ Both files are held to the contract before either is written."""
    for path, header, rows in files:
        check_jsonl(out / path, header, rows, declared_sections=list(header.classification))
    for path, header, rows in files:
        write_jsonl(out / path, header, rows, declared_sections=list(header.classification))
        print(f"wrote {len(rows)} rows -> {out / path} "
              f"(sha256 {hashlib.sha256((out / path).read_bytes()).hexdigest()})")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    for name in ("--ephe-path", "--earlier-readings", "--out"):
        parser.add_argument(name, required=True, type=Path)
    parser.add_argument("--earlier-readings-sha256", required=True)
    parser.add_argument("--workers", type=int, default=6)
    args = parser.parse_args(argv)
    print(describe_reserved_names())
    try:
        generator = generator_for(HERE / Path(SCRIPT).name)
        for path in (READINGS_PATH, CONTROLS_PATH):
            if (args.out / path).exists():
                raise Refusal(f"{path} exists in the output directory; each emission goes to a new one")
        swe_version, binding = grid.require_binding()
        ephe = args.ephe_path.resolve()
        data_files = grid.require_data_directory(ephe)
        earlier, source = earlier_sample(args.earlier_readings, args.earlier_readings_sha256)
        with tempfile.TemporaryDirectory(prefix="house-sections-") as root:
            empty, work = Path(root).resolve() / "empty", Path(root).resolve() / "work"
            empty.mkdir()
            work.mkdir()
            rows, controls = run(earlier=earlier, paths={"empty_directory": str(empty), "data_files": str(ephe)},
                                 work_dir=str(work), workers=args.workers)
            grid.require_empty(empty, "empty directory")
            grid.require_empty(work, "work directory")
        grid.require_data_directory(ephe)
        first, second = headers(generator=generator, oracle=grid.oracle_block(swe_version, binding, data_files),
                                rows=rows, controls=controls, earlier=source)
        emit(args.out, ((READINGS_PATH, first, rows), (CONTROLS_PATH, second, controls)))
    except (Refusal, OSError) as exc:
        print(f"REFUSED: {exc}", file=sys.stderr)
        return 2
    print("rows whose answer differs: " + json.dumps(second.summary["rows_whose_answer_differs"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
