"""One solution's two parts minus the short-span kernel, relocated as flat rows: what is read, what is refused.

⭐ Runs anywhere: the source grid is written here, in the shape the geocentric grid's generator writes it.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.dont_write_bytecode = True
_SPEC = importlib.util.spec_from_file_location("inter_de_differences", ROOT / "generators" / "inter_de_differences.py")
d = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = d
_SPEC.loader.exec_module(d)

from saakshi.fixture import Generator, bits  # noqa: E402

IDENTITY = Generator(repo="github.com/insculptor/Saakshi", script=d.SCRIPT, commit="0" * 40)
SUB_SHA = "c" * 64
JD = (2400000.5, 2440000.5, 2460000.5)  # part 1 only, both parts, part 2 only


def _kernels(**over):
    kernels = {
        "de440s": {"key": "de440s", "fit": "DE440", "dataset": "de440s.bsp", "profile": "standard@1",
                   "sha256": SUB_SHA, "sha256_verified_at_read": True},
        "de441_part_1": {"key": "de441_part_1", "fit": "DE441", "dataset": "de441_part-1.bsp", "sha256": "a" * 64},
        "de441_part_2": {"key": "de441_part_2", "fit": "DE441", "dataset": "de441_part-2.bsp", "sha256": "b" * 64},
    }
    for key, fields in over.items():
        kernels[key].update(fields)
    return list(kernels.values())


def _difference(scale: float) -> dict:
    values = [scale * 1.5, -scale * 0.25, scale * 3.0e-12]
    return {"values": values, "values_bits": [bits(v) for v in values], "norm": 1.0, "norm_bits": bits(1.0)}


def _row(jd, target, *, centre=399, section="position", parts=None, unit="km", k=0):
    differences = {"de442s_minus_de440s": _difference(7.0)}
    for part in parts if parts is not None else ():
        differences[f"{part}_minus_de440s"] = _difference(float(target) + jd / 1e6 + (part == "de441_part_2"))
    return {"record": "row", "epoch_id": f"g{k:03d}", "stratum": "geocentric_grid", "jd_tdb": jd,
            "jd_tdb_bits": bits(jd), "target": target, "target_name": f"body{target}", "centre": centre,
            "section": section, "unit": unit, "states": {}, "differences": differences}


def _parts(jd):
    return {JD[0]: ["de441_part_1"], JD[1]: ["de441_part_1", "de441_part_2"], JD[2]: ["de441_part_2"]}[jd]


def _grid(tmp_path, *, kernels=None, rows=None, header=None):
    head = {"record": "header", "schema_version": "1.0.0", "fixture_kind": "numeric_pin", "reference": "R2",
            "generator": {"repo": "r", "script": d.SOURCE_SCRIPT, "commit": "1" * 40}, "generated": "2026-11-22",
            "oracle": {"implementation": "CSPICE", "kernels": kernels if kernels is not None else _kernels()}}
    head.update(header or {})
    if rows is None:
        rows = []
        for k, jd in enumerate(JD):
            for target in (10, 301, 3):
                rows.append(_row(jd, target, parts=_parts(jd), k=k))
                rows.append(_row(jd, target, section="velocity", parts=_parts(jd), unit="km/s", k=k))
                rows.append(_row(jd, target, centre=0, parts=_parts(jd), k=k))
    path = tmp_path / "grid.jsonl"
    path.write_text("".join(json.dumps(x) + "\n" for x in [head, *rows]))
    return path, hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.fixture
def stamped(monkeypatch):
    monkeypatch.setattr(d, "generator_for", lambda script: IDENTITY)


def _run(tmp_path, grid, digest, targets="10,301", out="out"):
    d.main(["--grid", str(grid), "--grid-sha256", digest, "--targets", targets, "--out", str(tmp_path / out)])
    lines = (tmp_path / out / d.VALUES_PATH).read_text().splitlines()
    return json.loads(lines[0]), [json.loads(x) for x in lines[1:]]


def test_each_difference_of_each_geocentric_position_is_one_row_with_its_own_bits(stamped, tmp_path):
    grid, digest = _grid(tmp_path)
    header, rows = _run(tmp_path, grid, digest)
    source = {(r["jd_tdb_bits"], r["target"]): r for r in map(json.loads, grid.read_text().splitlines()[1:])
              if r["centre"] == 399 and r["section"] == "position"}
    assert len(rows) == 2 * 4  # two bodies; part 1, both parts, part 2
    for row in rows:
        nested = source[(row["jd_tdb_bits"], row["target"])]["differences"][row["section"]]
        assert row["value_bits"] == nested["values_bits"] and row["value"] == nested["values"]
        assert (row["centre"], row["unit"]) == (399, "km") and type(row["target"]) is int
    both = [r["section"] for r in rows if r["jd_tdb"] == JD[1] and r["target"] == 10]
    assert both == ["de441_part_1_minus_de440s", "de441_part_2_minus_de440s"]  # ⭐ neither part chosen
    assert {r["target"] for r in rows} == {10, 301}  # ⛔ a body not asked for stays where it is
    assert "budget_row" not in header
    assert header["classification"] == {s: {"class": "reference_only"} for s in d.SECTIONS}
    assert header["section_units"] == {s: {"value": ["km", "km", "km"]} for s in d.SECTIONS}
    assert header["oracle"]["minuend_fit"] == "DE441"
    assert header["oracle"]["subtrahend"] == {"dataset": "de440s.bsp", "sha256": SUB_SHA, "profile": "standard@1"}
    assert header["oracle"]["source"]["sha256"] == digest and header["oracle"]["implementation"] == "CSPICE"


def test_the_same_grid_writes_the_same_bytes(stamped, tmp_path):
    grid, digest = _grid(tmp_path)
    _run(tmp_path, grid, digest, out="one")
    _run(tmp_path, grid, digest, out="two")
    assert (tmp_path / "one" / d.VALUES_PATH).read_bytes() == (tmp_path / "two" / d.VALUES_PATH).read_bytes()


def test_a_grid_that_is_not_the_one_named_is_refused(stamped, tmp_path):
    grid, _ = _grid(tmp_path)
    with pytest.raises(d.Refusal, match="sha256"):
        _run(tmp_path, grid, "0" * 64)


@pytest.mark.parametrize("header, match", [
    ({"reference": "R1"}, "not an R2 numeric pin"),
    ({"fixture_kind": "provenance_record"}, "not an R2 numeric pin"),
    ({"generator": {"script": "generators/other.py"}}, "not written by"),
])
def test_a_source_that_is_not_the_geocentric_grid_is_refused(stamped, tmp_path, header, match):
    grid, digest = _grid(tmp_path, header=header)
    with pytest.raises(d.Refusal, match=match):
        _run(tmp_path, grid, digest)


@pytest.mark.parametrize("over, match", [
    ({"de441_part_2": {"fit": "DE442"}}, "not one fit"),
    ({"de440s": {"profile": ""}}, "no profile"),
    ({"de440s": {"sha256_verified_at_read": False}}, "verified"),
])
def test_a_kernel_list_that_does_not_name_both_terms_is_refused(stamped, tmp_path, over, match):
    grid, digest = _grid(tmp_path, kernels=_kernels(**over))
    with pytest.raises(d.Refusal, match=match):
        _run(tmp_path, grid, digest)


def test_a_kernel_list_without_a_part_is_refused(stamped, tmp_path):
    grid, digest = _grid(tmp_path, kernels=[k for k in _kernels() if k["key"] != "de441_part_1"])
    with pytest.raises(d.Refusal, match="names no kernel"):
        _run(tmp_path, grid, digest)


def _one_bad_row(change):
    rows = [_row(jd, t, parts=_parts(jd), k=k) for k, jd in enumerate(JD) for t in (10, 301)]
    change(rows[3])
    return rows


@pytest.mark.parametrize("change, match", [
    (lambda r: r["differences"]["de441_part_1_minus_de440s"]["values_bits"].__setitem__(0, bits(9.0)),
     "different numbers"),
    (lambda r: r["differences"]["de441_part_1_minus_de440s"].update(values=[1.0, 2.0], values_bits=[bits(1.0),
                                                                                                     bits(2.0)]),
     "not three values"),
    (lambda r: r.update(jd_tdb_bits=bits(r["jd_tdb"] + 1.0)), "different numbers"),
    (lambda r: r.update(unit="m"), "not 'km'"),
    (lambda r: r["differences"].clear(), "carry neither difference"),
])
def test_a_source_row_that_cannot_be_relocated_unchanged_is_refused(stamped, tmp_path, change, match):
    grid, digest = _grid(tmp_path, rows=_one_bad_row(change))
    with pytest.raises(d.Refusal, match=match):
        _run(tmp_path, grid, digest)
    assert not (tmp_path / "out" / d.VALUES_PATH).exists()


def test_a_body_absent_from_the_grid_is_refused(stamped, tmp_path):
    grid, digest = _grid(tmp_path)
    with pytest.raises(d.Refusal, match="carry neither difference"):
        _run(tmp_path, grid, digest, targets="10,301,199")


@pytest.mark.parametrize("targets", ["10,x", "", "10,10"])
def test_a_body_list_that_is_not_distinct_integers_is_refused(stamped, tmp_path, targets):
    grid, digest = _grid(tmp_path)
    with pytest.raises(d.Refusal, match="--targets"):
        _run(tmp_path, grid, digest, targets=targets)


def test_a_record_is_never_overwritten(stamped, tmp_path):
    grid, digest = _grid(tmp_path)
    _run(tmp_path, grid, digest)
    with pytest.raises(d.Refusal, match="never overwritten"):
        _run(tmp_path, grid, digest)


def test_an_instant_where_no_body_asked_for_has_a_geocentric_position_is_refused(stamped, tmp_path):
    """⭐ Coverage is over every instant of the grid, not only the instants the bodies asked for happen to reach."""
    rows = [_row(jd, t, parts=_parts(jd), k=k) for k, jd in enumerate(JD) for t in (10, 301)]
    rows.append(_row(2470000.5, 10, centre=0, parts=["de441_part_2"], k=3))  # this instant: barycentric only
    grid, digest = _grid(tmp_path, rows=rows)
    with pytest.raises(d.Refusal, match="carry neither difference"):
        _run(tmp_path, grid, digest)


# ---- which bodies at which instants, by a file ----------------------------------------------------------------------


def _elements(tmp_path, pairs):
    path = tmp_path / "elements.jsonl"
    path.write_text("".join(json.dumps(x) + "\n" for x in [
        {"record": "header"}, *({"record": "row", "jd_tdb_bits": bits(jd), "target": t} for jd, t in pairs)]))
    return path, hashlib.sha256(path.read_bytes()).hexdigest()


def _run_elements(tmp_path, pairs, sha=None, targets="10,301"):
    grid, digest = _grid(tmp_path)
    path, own = _elements(tmp_path, pairs)
    d.main(["--grid", str(grid), "--grid-sha256", digest, "--targets", targets, "--out", str(tmp_path / "out"),
            "--elements", str(path), "--elements-sha256", sha or own])
    lines = (tmp_path / "out" / d.VALUES_PATH).read_text().splitlines()
    return json.loads(lines[0]), [json.loads(x) for x in lines[1:]], own


def test_only_the_pairs_the_file_names_are_written(stamped, tmp_path):
    pairs = [(JD[0], 10), (JD[1], 301), (JD[2], 10)]
    header, rows, digest = _run_elements(tmp_path, pairs)
    assert [(r["jd_tdb"], r["target"]) for r in rows] == [(JD[0], 10), (JD[1], 301), (JD[1], 301), (JD[2], 10)]
    assert header["request"]["elements"] == {"sha256": digest, "count": 3}


@pytest.mark.parametrize("pairs, match", [
    ([(JD[0], 10), (JD[1], 301)], "instants are not"),
    ([(JD[0], 10), (JD[1], 301), (JD[2], 10), (2470000.5, 10)], "instants are not"),
    ([(jd, 10) for jd in JD], "bodies are"),
    ([(JD[0], 10), (JD[0], 10), (JD[1], 301), (JD[2], 10)], "a second row"),
])
def test_a_file_of_elements_that_is_not_the_grids_is_refused(stamped, tmp_path, pairs, match):
    with pytest.raises(d.Refusal, match=match):
        _run_elements(tmp_path, pairs)
    with pytest.raises(d.Refusal, match="elements file's sha256"):
        _run_elements(tmp_path, pairs, sha="0" * 64)


def test_a_pair_the_grid_has_no_difference_for_is_refused(stamped, tmp_path):
    with pytest.raises(d.Refusal, match="carry neither difference"):
        _run_elements(tmp_path, [(JD[0], 10), (JD[1], 199), (JD[2], 10)], targets="10,199")
    grid, digest = _grid(tmp_path)
    with pytest.raises(d.Refusal, match="go together"):
        d.main(["--grid", str(grid), "--grid-sha256", digest, "--targets", "10", "--out", str(tmp_path / "o"),
                "--elements", str(grid)])
