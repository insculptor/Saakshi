"""The kernel-state grid: where its record strata lie, and the refusals that keep them there.

⛔ The record strata were once drawn from a Julian date and a length in days added as though both
were seconds past J2000, so every `boundary_k<k>` row lay about 28 days after J2000, at a
fractional record index. Nothing caught it: no test placed a single row. These do — on segments
built here, where the answer is known, and then on the pinned kernels themselves wherever they are
present.

⭐ The generator imports the ephemeris libraries where it calls them, so every test on built segments
runs where continuous integration can see it; only the pinned-kernel tests need the libraries.
"""

from __future__ import annotations

import importlib.util
import json
import math
import sys
from pathlib import Path

import pytest

from saakshi.fixture import Generator

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "generators" / "r2_kernel_states.py"
_spec = importlib.util.spec_from_file_location("r2_kernel_states", SCRIPT)
gen = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = gen
_spec.loader.exec_module(gen)  # type: ignore[union-attr]

KERNELS = ROOT / "cache" / "kernels"
DAY = 86400.0


class _Coefficients:
    """Only the shape is read: (components, records, coefficients)."""

    def __init__(self, records: int) -> None:
        self.shape = (3, records, 2)


class _Segment:
    """Shaped like the reader's segment: the answer of `load_array` is a Julian date and days."""

    def __init__(self, target, centre, init_jd, intlen_days, records, start=None, end=None):
        self.target, self.center = target, centre
        self._answer = (init_jd, intlen_days, _Coefficients(records))
        init = (init_jd - 2451545.0) * DAY
        self.start_second = init if start is None else start
        self.end_second = init + records * intlen_days * DAY if end is None else end

    def load_array(self):
        return self._answer


class _Kernel:
    def __init__(self, segments) -> None:
        self.segments = segments


#: The shorter file's own layout, in the reader's units: start JD 2396752.5, 109 600 days.
NARROW = [
    _Segment(1, 0, 2396752.5, 8.0, 13700),
    _Segment(301, 3, 2396752.5, 4.0, 27400),
    _Segment(399, 3, 2396752.5, 4.0, 27400),
    _Segment(199, 1, 2396752.5, 109600.0, 1),
]
NARROW_START, NARROW_END = -4734072000.0, 4735368000.0


# --- the indices ------------------------------------------------------------------------------------------------


def test_the_indices_are_the_old_literal_over_the_shorter_file() -> None:
    """⭐ The rule reproduces the literal it replaced, so the shorter file's row ids do not move."""
    assert gen._boundary_indices(27400) == (1, 2, 6851, 13700, 27399)


def test_the_indices_span_a_longer_file() -> None:
    assert gen._boundary_indices(100448) == (1, 2, 25113, 50224, 100447)


@pytest.mark.parametrize("records", [1, 2, 4, 5, 6, 7])
def test_too_few_records_for_five_distinct_boundaries_is_refused(records) -> None:
    with pytest.raises(SystemExit, match="five distinct interior boundaries"):
        gen._boundary_indices(records)


def test_eight_records_are_enough() -> None:
    assert gen._boundary_indices(8) == (1, 2, 3, 4, 7)


# --- the grid ---------------------------------------------------------------------------------------------------


def test_the_grid_is_in_seconds() -> None:
    grid = gen._record_grid(_Kernel(NARROW))
    assert grid == {
        "target": 301,
        "centre": 3,
        "init_et_seconds": NARROW_START,
        "interval_seconds": 4.0 * DAY,
        "records": 27400,
    }


def test_the_shortest_interval_is_chosen_whatever_the_order() -> None:
    assert gen._record_grid(_Kernel(list(reversed(NARROW))))["interval_seconds"] == 4.0 * DAY


def test_the_first_of_two_equally_short_segments_is_chosen() -> None:
    assert gen._record_grid(_Kernel(NARROW))["target"] == 301
    assert gen._record_grid(_Kernel([NARROW[2], NARROW[1]]))["target"] == 399


@pytest.mark.parametrize(
    "start, end",
    [(NARROW_START + 1.0, None), (None, NARROW_END - 1.0), (None, NARROW_END + 4.0 * DAY)],
    ids=["starts-after-the-first-record", "ends-inside-the-last-record", "ends-after-the-last-record"],
)
def test_records_that_do_not_tile_their_segment_are_refused(start, end) -> None:
    short = _Segment(301, 3, 2396752.5, 4.0, 27400, start=start, end=end)
    with pytest.raises(SystemExit, match="do not tile"):
        gen._record_grid(_Kernel([NARROW[0], short]))


# --- the epochs -------------------------------------------------------------------------------------------------


def _strata(epochs):
    out: dict[str, list[tuple[str, float]]] = {}
    for epoch_id, stratum, et in epochs:
        out.setdefault(stratum, []).append((epoch_id, et))
    return out


def test_every_record_row_lies_on_beside_or_between_boundaries() -> None:
    kernel = _Kernel(NARROW)
    grid = gen._record_grid(kernel)
    epochs = _strata(gen._epochs(kernel, grid))
    init, step = grid["init_et_seconds"], grid["interval_seconds"]
    ks = gen._boundary_indices(grid["records"])

    assert epochs["record_boundary"] == [(f"boundary_k{k}", init + k * step) for k in ks]
    assert epochs["record_boundary_adjacent"] == [
        pair
        for k in ks
        for pair in (
            (f"boundary_k{k}_minus_ulp", math.nextafter(init + k * step, -math.inf)),
            (f"boundary_k{k}_plus_ulp", math.nextafter(init + k * step, math.inf)),
        )
    ]
    assert epochs["record_midpoint"] == [(f"midpoint_k{k}", init + (k + 0.5) * step) for k in ks]
    for _, et in epochs["record_boundary"]:
        index, offset = divmod(et - init, step)
        assert offset == 0.0 and 0 < index < grid["records"]


def test_no_record_row_is_a_julian_date_read_as_seconds() -> None:
    """The defect, by its own numbers: 2 396 756.5 "seconds" was boundary k = 1 of the shorter file."""
    kernel = _Kernel(NARROW)
    ets = {et for _, stratum, et in gen._epochs(kernel, gen._record_grid(kernel)) if stratum.startswith("record")}
    assert 2396756.5 not in ets
    assert all(abs(et - NARROW_START) < 110000 * DAY for et in ets)


#: ⭐ The 24 spread epochs of the shorter file, as the generator wrote them before the record strata
#: moved: the bit patterns of the committed file's `spread_00` .. `spread_23`. ⛔ Pinned, not
#: recomputed: a check that re-ran the same seeded draw would agree with any change to its bounds.
SPREAD_BITS = (
    "c1e2307314f09c79 41d6a84520062bcc 41c52ef5bc947ac0 c1f0e3ed524fa081 c1ec14becde30fab 41f104429cc0f1f2 "
    "c1e8f294b4c1971a c1ec9a7071f61608 41d6055bc03354c0 41c318da44d995c8 41c4e00a775eb750 c1d0a00b3b7d8c16 "
    "41edc1cf80d64a88 c1f065acd778829e c1ccf399a014ede0 c1a1a3a729c57400 41f0aab14a1e4448 41e4582ff1263c22 "
    "c1ec28a7177fc406 c1a7e23529a303a0 41f0cae0fced14f8 41e2dd22c3fb52da c1e79511c678f721 41d3ed789282954c"
).split()


def test_the_other_strata_are_unchanged() -> None:
    kernel = _Kernel(NARROW)
    epochs = _strata(gen._epochs(kernel, gen._record_grid(kernel)))
    assert epochs["span_edge"] == [
        ("span_start", NARROW_START),
        ("span_end", NARROW_END),
        ("span_start_plus_1s", NARROW_START + 1.0),
        ("span_end_minus_1s", NARROW_END - 1.0),
    ]
    assert epochs["epoch_zero"] == [("j2000", 0.0)]
    assert [(epoch_id, gen.bits(et)) for epoch_id, et in epochs["stratified_spread"]] == [
        (f"spread_{i:02d}", pattern) for i, pattern in enumerate(SPREAD_BITS)
    ]


# --- the pinned kernels, where present --------------------------------------------------------------------------

#: `(file, span start s, span end s, records of the shortest segment)`, read off each file.
PINNED = [
    ("de440s.bsp", NARROW_START, NARROW_END, 27400),
    ("de440.bsp", -14200747200.0, 20514081600.0, 100448),
]


def _open(name: str):
    pytest.importorskip("jplephem")
    path = KERNELS / name
    if not path.is_file():
        pytest.skip(f"{path} is not present")
    from jplephem.spk import SPK

    return SPK.open(str(path))


@pytest.mark.parametrize("name, start, end, records", PINNED, ids=[p[0] for p in PINNED])
def test_a_pinned_kernel_tiles_and_its_boundaries_span_it(name, start, end, records) -> None:
    spk = _open(name)
    try:
        grid = gen._record_grid(spk)
        epochs = _strata(gen._epochs(spk, grid))
    finally:
        spk.close()
    assert grid["records"] == records and grid["init_et_seconds"] == start
    boundaries = [et for _, et in epochs["record_boundary"]]
    assert boundaries[0] == start + grid["interval_seconds"]
    assert boundaries[-1] == end - grid["interval_seconds"]
    assert 0.24 < (boundaries[2] - start) / (end - start) < 0.26
    assert (boundaries[3] - start) / (end - start) == 0.5


def _run(monkeypatch, tmp_path, name: str) -> tuple[dict, list[dict]]:
    """The whole generator over a pinned kernel, under a stand-in identity (the tree may be dirty here)."""
    for library in ("numpy", "spiceypy", "jplephem"):
        pytest.importorskip(library)
    kernel = KERNELS / name
    if not kernel.is_file():
        pytest.skip(f"{kernel} is not present")
    identity = Generator(repo="github.com/insculptor/Saakshi", script="generators/r2_kernel_states.py", commit="0" * 40)
    monkeypatch.setattr(gen, "generator_for", lambda _script: identity)
    monkeypatch.setattr(sys, "argv", ["r2_kernel_states.py", "--kernel", str(kernel), "--out", str(tmp_path)])
    assert gen.main() == 0
    out = tmp_path / "kernel" / kernel.stem / "r2-states.jsonl"
    lines = [json.loads(line) for line in out.read_text(encoding="utf-8").splitlines()]
    return lines[0], lines[1:]


@pytest.mark.parametrize("name", [p[0] for p in PINNED])
def test_the_file_names_its_grid_and_every_record_row_honours_it(monkeypatch, tmp_path, name) -> None:
    header, rows = _run(monkeypatch, tmp_path, name)
    grid = header["request"]["record_boundaries"]
    init, step = grid["init_et_seconds"], grid["interval_seconds"]
    assert grid["indices"] == list(gen._boundary_indices(grid["records"]))
    assert header["request"]["regenerate"].startswith(f"generators/r2_kernel_states.py --kernel <{name}> ")
    seen = set()
    for row in rows:
        k_text = row["epoch_id"].split("_k")[-1].split("_")[0] if "_k" in row["epoch_id"] else None
        if row["stratum"] == "record_boundary":
            assert row["et_seconds"] == init + int(k_text) * step
        elif row["stratum"] == "record_boundary_adjacent":
            boundary = init + int(k_text) * step
            assert row["et_seconds"] in (math.nextafter(boundary, -math.inf), math.nextafter(boundary, math.inf))
        elif row["stratum"] == "record_midpoint":
            assert row["et_seconds"] == init + (int(k_text) + 0.5) * step
        else:
            continue
        seen.add(row["epoch_id"])
    assert len(seen) == 4 * len(grid["indices"])
    assert len(rows) == 2 * 27 * 49
