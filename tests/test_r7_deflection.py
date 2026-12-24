"""Light deflection by the IAU's library: the elements, the declared arithmetic, the own-system rule, the disc, the
four aberration calls and the three changes.

⭐ The geometry, the arithmetic and the refusals run anywhere (the toolkit is faked where it is needed). The end-to-end
half runs only where a build of the pinned library (``R7_SOFA_BUILD``, ``R7_SOFA_SOURCE``), the two constants files
(``R7_NAIF_GM``, ``R7_NAIF_RADII``) and the short-span kernel (``cache/kernels/de440s.bsp``) are present.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import math
import os
import stat
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.dont_write_bytecode = True
_SPEC = importlib.util.spec_from_file_location("r7_deflection", ROOT / "generators" / "r7_deflection.py")
d = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = d
_SPEC.loader.exec_module(d)

from saakshi.fixture import Generator, bits  # noqa: E402

IDENTITY = Generator(repo="github.com/insculptor/Saakshi", script=d.SCRIPT, commit="0" * 40)
BY_ID = {x["id"]: x for x in d.DEFLECTORS}


# --------------------------------------------------------------------------------------
# The chosen arguments, and the declared arithmetic
# --------------------------------------------------------------------------------------


def test_the_chosen_arguments_are_the_ones_their_reader_closes_the_legs_to():
    assert (bits(d.DLIM), bits(d.SUN_FAR_AU), bits(d.SUN_CONTROL_AU)) == (
        "3bc79ca10c924223", "46293e5939a08cea", "4c63e9e4e4c2f344")


def test_the_routine_tokens_are_the_three_sections_in_order():
    assert d.SECTIONS == ("change_s3_with_s4_w", "change_s3_as_called", "change_s3_with_s4_w_control")
    assert d.CARRIER == "change_s3_with_s4_w"
    assert d.ROUTINES["change_s3_with_s4_w"] == "iauAb(unit(iauLd*(p)),sun=true)-iauAb(p,sun=1e30au)"
    assert d.ROUTINES["change_s3_as_called"] == "iauAb(unit(iauLd*(p)),sun=true)-iauAb(p,sun=true)"
    assert d.ROUTINES["change_s3_with_s4_w_control"] == "iauAb(unit(iauLd*(p)),sun=true)-iauAb(p,sun=1e60au)"


def _order_matters():
    """A vector whose norm differs between ``(x*x + y*y) + z*z`` and ``x*x + (y*y + z*z)``."""
    for k in range(1, 200000):
        x = [1.0, k * 1e-9 + 0.1, 3.0 + k * 7e-9]
        if math.sqrt((x[0] * x[0] + x[1] * x[1]) + x[2] * x[2]) != math.sqrt(x[0] * x[0] + (x[1] * x[1] + x[2] * x[2])):
            return x
    raise AssertionError("no vector found")  # pragma: no cover


def test_the_normalisation_is_the_declared_sum_order_and_one_division_per_component():
    x = _order_matters()
    n = math.sqrt((x[0] * x[0] + x[1] * x[1]) + x[2] * x[2])
    assert [bits(c) for c in d.unit(x)] == [bits(x[0] / n), bits(x[1] / n), bits(x[2] / n)]


def test_a_change_is_one_subtraction_per_component():
    a, b = [1.0, 0.25, -3.5], [0.5, 0.25, 1e-300]
    assert d.change(a, b) == [0.5, 0.0, -3.5 - 1e-300]


# --------------------------------------------------------------------------------------
# The geometry
# --------------------------------------------------------------------------------------


def test_the_closest_approach_is_the_foot_of_the_perpendicular_held_to_the_ray():
    x_o, k = [0.0, 0.0, 0.0], [-1.0, 0.0, 0.0]  # source along +x, light travelling towards -x
    assert d.closest_approach([5.0, 3.0, 0.0], x_o, k, 10.0) == 5.0
    assert d.closest_approach([-5.0, 3.0, 0.0], x_o, k, 10.0) == 0.0  # behind the observer
    assert d.closest_approach([15.0, 3.0, 0.0], x_o, k, 10.0) == 10.0  # beyond the source


def test_a_ray_inside_the_disc_between_observer_and_source_is_found_and_no_other():
    x_o, k = [0.0, 0.0, 0.0], [-1.0, 0.0, 0.0]
    assert d.inside_disc([5.0, 0.5, 0.0], x_o, k, 10.0, 1.0)[0]
    assert not d.inside_disc([5.0, 1.5, 0.0], x_o, k, 10.0, 1.0)[0]  # outside the radius
    assert not d.inside_disc([12.0, 0.5, 0.0], x_o, k, 10.0, 1.0)[0]  # behind the source
    assert not d.inside_disc([-2.0, 0.5, 0.0], x_o, k, 10.0, 1.0)[0]  # behind the observer


def test_a_body_never_deflects_light_from_its_own_system():
    assert not d.applicable(10, BY_ID[10]) and d.applicable(301, BY_ID[10])
    assert not d.applicable(299, BY_ID[2]) and not d.applicable(2, BY_ID[2])
    for system in (5, 6, 7, 8):
        assert not d.applicable(system, BY_ID[system])
        assert d.applicable(9, BY_ID[system]) and d.applicable(10, BY_ID[system])
    assert all(d.applicable(301, x) for x in d.DEFLECTORS)
    assert [x["id"] for x in d.DEFLECTORS] == [2, 5, 6, 7, 8, 10]  # ⭐ NAIF ascending, the states' order


AU = d.AU_KM


class FakeToolkit:
    """Fixed barycentric positions (km), and every epoch each body was read at."""

    def __init__(self, positions):
        self.positions = positions
        self.reads: list[tuple[str, float]] = []

    def furnsh(self, _):
        pass

    def spkezr(self, body, et, *_):
        self.reads.append((body, et))
        return [*self.positions[body], 30.0, 0.0, 0.0], 0.0

    def spkpos(self, body, et, frame, corr, observer):
        self.reads.append((body, et))
        x = self.positions[body]
        if observer == "399":
            o = self.positions["399"]
            return [x[i] - o[i] for i in range(3)], 1000.0
        return list(x), 0.0


CONSTS = {i: {"gm_km3_s2": float(i), "equatorial_radius_km": 1000.0} for i in (2, 5, 6, 7, 8, 10)}


def _far(**near):
    """Every body well off the ray along +x, except those given."""
    positions = {"399": [0.0, 0.0, 0.0]}
    for target in d.TARGETS:
        positions[str(target)] = [10.0 * AU, 0.0, 0.0]
    positions["10"] = [0.0, 5.0 * AU, 0.0]
    for k, body in enumerate((2, 5, 6, 7, 8)):
        positions[str(body)] = [(k + 1) * AU, (k + 2) * AU, 0.0]
    positions.update(near)
    return positions


def test_the_applied_deflectors_are_taken_in_decreasing_distance_and_their_epoch_is_the_one_read():
    sp = FakeToolkit(_far())
    jd = 2460000.5
    [el] = d.geometry([(301, jd)], Path("k"), CONSTS, sp)
    assert not el["disc"] and [s["state"] for s in el["states"]] == ["applied"] * 6
    em = [s["em_au"] for s in el["order"]]
    assert em == sorted(em, reverse=True)
    lines = d.deflect_requests([el])
    assert lines[0].split()[:2] == ["D", "0"] and lines[0].split()[5] == "6"
    for s in el["states"]:
        # ⭐ the recorded Julian date is the one read, through the instant's own conversion
        assert (str(s["deflector"]), d.et_of(s["closest_approach_jd_tdb"])) in sp.reads
        assert s["closest_approach_jd_tdb"] <= jd


def test_a_ray_inside_a_disc_is_a_disc_element_with_every_other_deflector_not_computed():
    sp = FakeToolkit(_far(**{"5": [5.0 * AU, 10.0, 0.0]}))  # Jupiter's barycentre on the ray, inside its radius
    [el] = d.geometry([(4, 2460000.5)], Path("k"), CONSTS, sp)
    assert el["disc"]
    states = {s["deflector"]: s["state"] for s in el["states"]}
    assert states == {2: "not_computed", 5: "ray_inside_disc", 6: "not_computed", 7: "not_computed",
                      8: "not_computed", 10: "not_computed"}
    [own] = d.geometry([(299, 2460000.5)], Path("k"), CONSTS, FakeToolkit(_far(**{"5": [5.0 * AU, 10.0, 0.0]})))
    assert {s["deflector"]: s["state"] for s in own["states"]}[2] == "not_computed"  # ⭐ the own-system one too


def test_a_ray_inside_two_discs_is_refused():
    sp = FakeToolkit(_far(**{"5": [5.0 * AU, 10.0, 0.0], "6": [6.0 * AU, -10.0, 0.0]}))
    with pytest.raises(d.Refusal, match="inside 2 discs"):
        d.geometry([(4, 2460000.5)], Path("k"), CONSTS, sp)


def test_the_four_aberration_calls_are_the_deflected_direction_then_p_at_three_distances():
    p = d.unit([1.0, 2.0, 3.0])
    el = {"inputs": {"p": p, "observer_velocity_c": [1e-4, 0.0, 0.0], "sun_distance_au": 1.25,
                     "reciprocal_lorentz_factor": 0.99}}
    deflected = [1.0, 2.0000001, 3.0]
    calls = [line.split() for line in d.aberrate_requests([el], {0: deflected})]
    assert [c[1] for c in calls] == ["0", "1", "2", "3"]
    assert calls[0][2:5] == [bits(x) for x in d.unit(deflected)]  # ⭐ normalised before the routine
    assert all(c[2:5] == [bits(x) for x in p] for c in calls[1:])
    assert [d.value_of(c[8]) for c in calls] == [1.25, 1e30, 1.25, 1e60]


def test_the_three_changes_pair_the_first_call_with_each_other():
    proper = {0: [1.0, 1.0, 1.0], 1: [0.5, 0.5, 0.5], 2: [0.25, 0.25, 0.25], 3: [0.75, 0.75, 0.75]}
    assert d.changes(proper, 0) == {"change_s3_with_s4_w": [0.5] * 3, "change_s3_as_called": [0.75] * 3,
                                    "change_s3_with_s4_w_control": [0.25] * 3}


# --------------------------------------------------------------------------------------
# The elements
# --------------------------------------------------------------------------------------


def _values_file(tmp_path, jds, *, order=None, mutate=None):
    rows = [{"record": "header", "reference": "R1", "generator": {"repo": "r", "script": "s", "commit": "c"}}]
    for section in ("state_none", "state_lt_s"):
        for target in order or d.TARGETS:
            for jd in jds:
                rows.append({"record": "row", "section": section, "target": target, "jd_tdb": jd,
                             "jd_tdb_bits": bits(jd)})
    if mutate:
        mutate(rows)
    path = tmp_path / "values.jsonl"
    path.write_text("".join(json.dumps(r) + "\n" for r in rows))
    return path, hashlib.sha256(path.read_bytes()).hexdigest()


def test_the_elements_are_the_values_files_own_in_its_order(tmp_path):
    path, digest = _values_file(tmp_path, [2451545.0, 2460000.5])
    elements, ids, source = d.read_elements(path, digest)
    assert elements == [(t, jd) for t in d.TARGETS for jd in (2451545.0, 2460000.5)]
    assert ids == {bits(2451545.0): "e000", bits(2460000.5): "e001"}
    assert source["file_sha256"] == digest and source["count"] == 2 and "r s at c" in source["produced_by"]


def _swap_two(rows):
    rows[-1], rows[-2] = rows[-2], rows[-1]


@pytest.mark.parametrize(
    "kwargs, match",
    [
        (dict(order=tuple(reversed(d.TARGETS))), "target by target"),
        (dict(mutate=_swap_two), "target by target"),
        (dict(mutate=lambda rows: rows.pop()), "target by target"),
        (dict(mutate=lambda rows: rows.append(dict(rows[-1]))), "repeated"),
        (dict(mutate=lambda rows: rows[-1].update(jd_tdb_bits=bits(1.0))), "different numbers"),
        (dict(mutate=lambda rows: rows[-1].update(target="9")), "integer"),
        (dict(mutate=lambda rows: rows[0].update(reference="R7")), "R1"),
    ],
    ids=["targets in another order", "instants not ascending", "an element missing", "an element repeated",
         "a pattern that disagrees", "a target that is text", "another reference"],
)
def test_a_values_file_that_is_not_the_grid_is_refused(tmp_path, kwargs, match):
    path, digest = _values_file(tmp_path, [2451545.0, 2460000.5], **kwargs)
    with pytest.raises(d.Refusal, match=match):
        d.read_elements(path, digest)


def test_a_values_file_of_one_target_is_read_only_when_that_target_is_named(tmp_path):
    path, digest = _values_file(tmp_path, [2451545.0, 2451545.0 + 2.0 ** -8], order=(199,))
    with pytest.raises(d.Refusal, match="target by target"):
        d.read_elements(path, digest)
    elements, ids, _ = d.read_elements(path, digest, targets=(199,))
    assert elements == [(199, 2451545.0), (199, 2451545.0 + 2.0 ** -8)] and len(ids) == 2
    assert d.chosen_targets("199") == (199,) and d.chosen_targets(",".join(map(str, d.TARGETS))) == d.TARGETS


@pytest.mark.parametrize("text", ["", "199,199", "199,10", "3", "199;10", "x"])
def test_targets_that_are_not_a_subsequence_of_the_ten_are_refused(text):
    with pytest.raises(d.Refusal, match="--targets"):
        d.chosen_targets(text)


def test_a_values_file_of_another_digest_is_refused(tmp_path):
    path, _ = _values_file(tmp_path, [2451545.0])
    with pytest.raises(d.Refusal, match="sha256"):
        d.read_elements(path, "0" * 64)


# --------------------------------------------------------------------------------------
# The driver, and the record
# --------------------------------------------------------------------------------------


def _fake(tmp_path, lines):
    path = tmp_path / "driver"
    path.write_text("#!/bin/sh\ncat >/dev/null\n" + "".join(f"echo '{line}'\n" for line in lines))
    path.chmod(path.stat().st_mode | stat.S_IEXEC)
    return path


def test_the_driver_is_held_to_its_version_its_kind_its_shape_and_its_count(tmp_path):
    row = "P 0 " + " ".join([bits(1.0)] * 3)
    assert d.run_driver(_fake(tmp_path, [d.DRIVER_VERSION, row]), ["A 0"], "P") == {0: [1.0] * 3}
    for lines, match in (([ "V deflection_legs 1", row], "stopped"), ([d.DRIVER_VERSION, "N" + row[1:]], "answered"),
                         ([d.DRIVER_VERSION, row[:-17]], "answered"), ([d.DRIVER_VERSION, row, row], "answered"),
                         ([d.DRIVER_VERSION], "answers for")):
        with pytest.raises(d.Refusal, match=match):
            d.run_driver(_fake(tmp_path, lines), ["A 0"], "P")


ROW_MEMBERS = {"section", "epoch_id", "jd_tdb", "jd_tdb_bits", "target", "value", "value_bits"}
INPUTS = {m for name in d.INPUT_ORDER for m in (name, f"{name}_bits")}


def test_the_record_carries_the_inputs_once_on_the_first_section_and_a_disc_by_its_pattern(tmp_path):
    sp = FakeToolkit(_far(**{"5": [5.0 * AU, 10.0, 0.0], "301": [0.0, 0.0, 10.0 * AU]}))  # only Mars bc behind Jupiter
    jd = 2460000.5
    elements = d.geometry([(301, jd), (4, jd)], Path("k"), CONSTS, sp)
    proper = {k: [float(k), 0.5, 0.25] for k in range(4)}
    rows, disc = d.records(elements, proper, {bits(jd): "e007"})
    assert [r["section"] for r in rows] == list(d.SECTIONS)
    carrier, *others = rows
    assert set(carrier) == ROW_MEMBERS | INPUTS | {"deflector_states"}
    assert all(set(r) == ROW_MEMBERS for r in others)
    assert carrier["epoch_id"] == "e007" and carrier["target"] == 301 and carrier["value"] == [-1.0, 0.0, 0.0]
    assert [s["deflector"] for s in carrier["deflector_states"]] == [2, 5, 6, 7, 8, 10]
    assert set(carrier["deflector_states"][0]) == {"deflector", "state"} | {
        m for name in d.APPLIED_ORDER for m in (name, f"{name}_bits")}
    [entry] = disc
    assert set(entry) == {"jd_tdb_bits", "target", "inputs", "deflector_states"} and entry["target"] == 4
    assert set(entry["inputs"]) == INPUTS
    occulting = [s for s in entry["deflector_states"] if s["state"] == "ray_inside_disc"]
    assert len(occulting) == 1 and set(occulting[0]) == {"deflector", "state"} | {
        m for name in d.DISC_ORDER for m in (name, f"{name}_bits")}
    assert all(set(s) == {"deflector", "state"} for s in entry["deflector_states"] if s is not occulting[0])


# --------------------------------------------------------------------------------------
# End to end, where everything is named
# --------------------------------------------------------------------------------------


@pytest.fixture
def everything(monkeypatch, tmp_path):
    names = {k: os.environ.get(k) for k in ("R7_SOFA_BUILD", "R7_SOFA_SOURCE", "R7_NAIF_GM", "R7_NAIF_RADII")}
    kernel = ROOT / "cache" / "kernels" / "de440s.bsp"
    if not all(names.values()) or not kernel.is_file():
        pytest.skip("the library build, the constants files or the kernel are not named here")
    pytest.importorskip("spiceypy", reason="the SPICE binding is absent")
    monkeypatch.setattr(d, "generator_for", lambda script: IDENTITY)
    return names, kernel


def test_a_run_over_one_target_at_half_second_instants_writes_that_target_alone(everything, tmp_path):
    names, kernel = everything
    jds = [2461096.1875 - 2.0 ** -8, 2461096.1875 + 2.0 ** -8]
    values, digest = _values_file(tmp_path, jds, order=(199,))
    d.main(["--kernel", str(kernel), "--gm", names["R7_NAIF_GM"], "--radii", names["R7_NAIF_RADII"], "--instants",
            str(values), "--instants-sha256", digest, "--sofa-build", names["R7_SOFA_BUILD"], "--sofa-source",
            names["R7_SOFA_SOURCE"], "--out", str(tmp_path / "out"), "--targets", "199"])
    lines = [json.loads(x) for x in (tmp_path / "out" / d.VALUES_PATH).read_text().splitlines()]
    header, rows = lines[0], lines[1:]
    assert header["request"]["targets"] == [199] and header["summary"]["targets"] == 1
    assert {r["target"] for r in rows} == {199} and {r["jd_tdb_bits"] for r in rows} == {bits(j) for j in jds}
    assert len(rows) + 3 * len(header["inside_disc"]) == 3 * 2


def test_a_short_run_writes_three_changes_per_element_and_keeps_the_own_system_rule(everything, tmp_path):
    names, kernel = everything
    values, digest = _values_file(tmp_path, [2451545.0, 2460000.5])
    d.main(["--kernel", str(kernel), "--gm", names["R7_NAIF_GM"], "--radii", names["R7_NAIF_RADII"], "--instants",
            str(values), "--instants-sha256", digest, "--sofa-build", names["R7_SOFA_BUILD"], "--sofa-source",
            names["R7_SOFA_SOURCE"], "--out", str(tmp_path / "out")])
    lines = [json.loads(x) for x in (tmp_path / "out" / d.VALUES_PATH).read_text().splitlines()]
    header, rows = lines[0], lines[1:]
    assert header["reference"] == "R7" and "budget_row" not in header and isinstance(header["notes"], str)
    assert header["oracle"]["legs"] == {"dlim_bits": "3bc79ca10c924223", "sun_distance_far_au_bits": "46293e5939a08cea",
                                        "sun_distance_control_au_bits": "4c63e9e4e4c2f344"}
    assert set(header["oracle"]["geometry"]) == {"toolkit", "binding", "kernel", "text_kernels"}
    assert set(header["oracle"]["geometry"]["kernel"]) == {"dataset", "sha256", "profile"}
    assert [c["deflector"] for c in header["deflector_constants"]] == [2, 5, 6, 7, 8, 10]
    assert len(rows) + 3 * len(header["inside_disc"]) == 3 * 2 * len(d.TARGETS)
    for row in rows:
        if row["section"] != d.CARRIER:
            continue
        states = {x["deflector"]: x["state"] for x in row["deflector_states"]}
        if row["target"] == 10:
            assert states[10] == "not_applicable_own_system"
        if row["target"] == 299:
            assert states[2] == "not_applicable_own_system"
        assert all(math.isfinite(v) for v in row["value"]) and any(v != 0.0 for v in row["value"])


# --------------------------------------------------------------------------------------
# Each target at its own two instants around every lattice instant
# --------------------------------------------------------------------------------------


def _stencil_file(tmp_path, mutate=None, lattice=(2451545.0, 2460000.5)):
    rows = [{"record": "row", "section": "state_lt_s", "target": t, "jd_tdb": tk + sign * h,
             "jd_tdb_bits": bits(tk + sign * h), "lattice_jd_tdb_bits": bits(tk), "stencil": side}
            for t, h in ((10, 2.0 ** -13), (301, 2.0 ** -8), (4, 2.0 ** -13)) for tk in lattice
            for side, sign in (("minus", -1), ("plus", 1))]
    if mutate:
        mutate(rows)
    path = tmp_path / "stencil.jsonl"
    path.write_text("".join(json.dumps(r) + "\n" for r in [{"record": "header", "reference": "R1", "generator": {}}, *rows]))
    return path, hashlib.sha256(path.read_bytes()).hexdigest()


def test_each_target_at_its_own_instants_is_read_only_when_that_is_said(tmp_path):
    path, digest = _stencil_file(tmp_path)
    with pytest.raises(d.Refusal, match="target by target"):
        d.read_elements(path, digest, targets=(10, 301, 4))
    elements, ids, source = d.read_elements(path, digest, targets=(10, 301, 4), by_body=True)
    assert len(elements) == 12 and [t for t, _ in elements] == [10] * 4 + [301] * 4 + [4] * 4
    assert source["count"] == len(ids) == 8 and list(ids.values()) == [f"e{k:03d}" for k in range(8)]
    assert ids[bits(2451545.0 - 2.0 ** -8)] == "e000"


@pytest.mark.parametrize("mutate", [
    lambda rows: rows.pop(), lambda rows: rows.pop(5), _swap_two,
    lambda rows: rows[4].update(stencil="plus"), lambda rows: rows[4].update(lattice_jd_tdb_bits=bits(1.0)),
    lambda rows: [r.pop("stencil") for r in rows], lambda rows: rows.extend(rows[:0] + [dict(rows[0], target=9)]),
])
def test_a_target_without_both_sides_of_every_lattice_instant_is_refused(tmp_path, mutate):
    path, digest = _stencil_file(tmp_path, mutate)
    with pytest.raises(d.Refusal, match="its two instants"):
        d.read_elements(path, digest, targets=(10, 301, 4), by_body=True)


def test_a_run_by_body_writes_each_target_at_its_own_instants(everything, tmp_path):
    names, kernel = everything
    values, digest = _stencil_file(tmp_path)
    d.main(["--kernel", str(kernel), "--gm", names["R7_NAIF_GM"], "--radii", names["R7_NAIF_RADII"], "--instants",
            str(values), "--instants-sha256", digest, "--sofa-build", names["R7_SOFA_BUILD"], "--sofa-source",
            names["R7_SOFA_SOURCE"], "--out", str(tmp_path / "out"), "--targets", "10,301,4", "--by-body"])
    header, *rows = [json.loads(x) for x in (tmp_path / "out" / d.VALUES_PATH).read_text().splitlines()]
    want = {(r["target"], r["jd_tdb_bits"]) for r in map(json.loads, values.read_text().splitlines()[1:])}
    for section in d.SECTIONS:
        assert {(r["target"], r["jd_tdb_bits"]) for r in rows if r["section"] == section} == want
    assert header["request"]["instants"]["count"] == 8
    assert header["request"]["instants"]["by_body"] == [{"target": t, "count": 4} for t in (10, 301, 4)]


# --------------------------------------------------------------------------------------
# Each target at instants of its own
# --------------------------------------------------------------------------------------


def _own_file(tmp_path, asked=((10, 2451545.1), (10, 2460000.3), (301, 2451545.7), (4, 2440000.9))):
    path = tmp_path / "own.jsonl"
    path.write_text("".join(json.dumps(r) + "\n" for r in [{"record": "header", "reference": "R1", "generator": {}}, *(
        {"record": "row", "section": "state_lt_s", "target": t, "jd_tdb": jd, "jd_tdb_bits": bits(jd)} for t, jd in asked)]))
    return path, hashlib.sha256(path.read_bytes()).hexdigest()


def test_instants_of_its_own_are_read_only_when_that_is_said_and_in_order(tmp_path):
    path, digest = _own_file(tmp_path)
    for how in ({}, {"by_body": True}):
        with pytest.raises(d.Refusal):
            d.read_elements(path, digest, targets=(10, 301, 4), **how)
    elements, ids, source = d.read_elements(path, digest, targets=(10, 301, 4), own_instants=True)
    assert elements == [(10, 2451545.1), (10, 2460000.3), (301, 2451545.7), (4, 2440000.9)]
    assert source["count"] == 4 and ids[bits(2440000.9)] == "e000"
    with pytest.raises(d.Refusal, match="name one"):
        d.read_elements(path, digest, targets=(10, 301, 4), own_instants=True, by_body=True)
    with pytest.raises(d.Refusal, match="instants of its own"):  # a target without one
        d.read_elements(path, digest, targets=(10, 301, 199, 4), own_instants=True)
    path, digest = _own_file(tmp_path, ((10, 2460000.3), (10, 2451545.1)))
    with pytest.raises(d.Refusal, match="instants of its own"):
        d.read_elements(path, digest, targets=(10,), own_instants=True)


def test_a_run_at_own_instants_has_the_values_of_a_run_at_all_of_them(everything, tmp_path):
    names, kernel = everything
    fixed = ["--kernel", str(kernel), "--gm", names["R7_NAIF_GM"], "--radii", names["R7_NAIF_RADII"], "--sofa-build",
             names["R7_SOFA_BUILD"], "--sofa-source", names["R7_SOFA_SOURCE"]]
    own, digest = _own_file(tmp_path)
    d.main([*fixed, "--instants", str(own), "--instants-sha256", digest, "--out", str(tmp_path / "own"), "--targets",
            "10,301,4", "--own-instants"])
    every, digest = _values_file(tmp_path, [2440000.9, 2451545.1, 2451545.7, 2460000.3])
    d.main([*fixed, "--instants", str(every), "--instants-sha256", digest, "--out", str(tmp_path / "all")])
    read = [[json.loads(x) for x in (tmp_path / n / d.VALUES_PATH).read_text().splitlines()] for n in ("own", "all")]
    whole = {(r["section"], r["target"], r["jd_tdb_bits"]): r for r in read[1][1:]}
    assert read[0][0]["request"]["instants"]["by_body"] == [{"target": 10, "count": 2}, {"target": 301, "count": 1},
                                                            {"target": 4, "count": 1}]
    assert len(read[0]) - 1 + 3 * len(read[0][0]["inside_disc"]) == 12
    assert all(whole[r["section"], r["target"], r["jd_tdb_bits"]] == r for r in read[0][1:])
