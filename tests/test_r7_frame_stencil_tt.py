"""The frame's time argument at the rate stencil's points: the hand-off's TT parts, held to the values file's points.

Stand-in files only: two lattice instants, four points, a hand-off whose parts have the shape the consumer's own
conversion gives (the day part the point itself, a small fraction).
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


def _load(name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "generators" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


st = _load("r7_frame_stencil_tt")
r7 = _load("r7_frame_of_date")

from saakshi.fixture import bits  # noqa: E402

LATTICE = (2461096.1875, 2461096.25)
H = 2.0 ** -8
FRACTION = -1.4907739277402946e-08


def _points():
    for tk in LATTICE:
        for side, sign in (("minus", -1), ("plus", 1)):
            yield tk, side, tk + sign * H


def _write(path: Path, rows: list[dict]) -> str:
    path.write_text("".join(json.dumps(r) + "\n" for r in [{"record": "header"}, *rows]))
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _values(tmp_path: Path, mutate=None) -> tuple[Path, str]:
    rows = [{"record": "row", "section": "state_lt_s", "jd_tdb": p, "jd_tdb_bits": bits(p), "stencil": side,
             "lattice_jd_tdb": tk, "lattice_jd_tdb_bits": bits(tk)} for tk, side, p in _points()]
    if mutate:
        mutate(rows)
    path = tmp_path / "values.jsonl"
    return path, _write(path, rows)


def _hand_off(tmp_path: Path, mutate=None, name: str = "hand-off.jsonl") -> tuple[Path, str]:
    rows = [{"record": "row", "jd_tdb": p, "jd_tdb_bits": bits(p), "tt_parts": [p, FRACTION * (1 + k)],
             "tt_parts_bits": [bits(p), bits(FRACTION * (1 + k))], "parent_jd_tdb_bits": bits(tk), "side": side,
             "tdb_round_trip_one_double_bits": bits(p)} for k, (tk, side, p) in enumerate(_points())]
    if mutate:
        mutate(rows)
    path = tmp_path / name
    return path, _write(path, rows)


def _form(tmp_path: Path, values=None, hand_off=None):
    v, vs = values or _values(tmp_path)
    h, hs = hand_off or _hand_off(tmp_path)
    return st.form_rows(v, vs, h, hs)


def test_form_writes_the_hand_offs_parts_and_at_tt_reads_them(tmp_path: Path) -> None:
    rows = _form(tmp_path)
    assert [r["jd_tdb"] for r in rows] == sorted(p for _, _, p in _points())
    given = {r["jd_tdb_bits"]: r for r in json.loads("[" + ",".join(
        (tmp_path / "hand-off.jsonl").read_text().splitlines()[1:]) + "]")}
    for row in rows:
        assert row["tt_parts_bits"] == given[row["jd_tdb_bits"]]["tt_parts_bits"]
        assert row["tt_parts_bits"][0] == row["jd_tdb_bits"]
    path = st.write_time_argument(tmp_path / "out", {"record": "header"}, rows)
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    instants = r7.given_tt(path, digest, sorted(p for _, _, p in _points()))
    assert [i["tt_parts_bits"] for i in instants] == [r["tt_parts_bits"] for r in rows]
    with pytest.raises(st.Refusal, match="never overwritten"):
        st.write_time_argument(tmp_path / "out", {"record": "header"}, rows)


def test_digests_are_held(tmp_path: Path) -> None:
    v, vs = _values(tmp_path)
    h, hs = _hand_off(tmp_path)
    with pytest.raises(st.Refusal, match="values file's sha256"):
        st.form_rows(v, "0" * 64, h, hs)
    with pytest.raises(st.Refusal, match="hand-off's sha256"):
        st.form_rows(v, vs, h, "0" * 64)


def _set(index: int, key: str, value):
    def mutate(rows):
        rows[index][key] = value
    return mutate


@pytest.mark.parametrize("mutate, why", [
    (_set(0, "jd_tdb_bits", bits(LATTICE[0] - 2 * H)), "lattice instant minus 2"),
    (_set(1, "stencil", "minus"), "lattice instant minus 2"),
    (_set(0, "stencil", "both"), "no point, lattice instant and side"),
    (lambda rows: rows.append(dict(rows[0], lattice_jd_tdb_bits=bits(LATTICE[0] - 2 * H), stencil="plus")),
     "two lattice instants or sides"),
    (lambda rows: rows.clear(), "names no point"),
])
def test_values_points_are_their_lattice_instant_plus_or_minus_the_step(tmp_path: Path, mutate, why) -> None:
    with pytest.raises(st.Refusal, match=why):
        _form(tmp_path, values=_values(tmp_path, mutate))


@pytest.mark.parametrize("mutate, why", [
    (lambda rows: rows.pop(2), "no row for 1 of the 4"),
    (lambda rows: rows.append(dict(rows[0])), "a second row for one point"),
    (lambda rows: rows.append(dict(rows[0], jd_tdb=LATTICE[1] + 2 * H, jd_tdb_bits=bits(LATTICE[1] + 2 * H))),
     "does not name"),
    (_set(0, "side", "plus"), "another lattice instant or side"),
    (_set(0, "parent_jd_tdb_bits", bits(LATTICE[1])), "another lattice instant or side"),
    (lambda rows: rows[0].update(tt_parts=[LATTICE[0], FRACTION], tt_parts_bits=[bits(LATTICE[0]), bits(FRACTION)]),
     "not the point's own pattern"),
    (_set(0, "tt_parts_bits", [bits(LATTICE[0]), bits(FRACTION)]), "different numbers"),
    (_set(0, "jd_tdb", LATTICE[0]), "jd_tdb and its pattern"),
    (_set(0, "tt_parts", [LATTICE[0] - H]), "not two TT parts"),
    (_set(0, "tdb_round_trip_one_double_bits", bits(LATTICE[0])), "round trip is not the point"),
])
def test_hand_off_rows_are_held_to_the_points(tmp_path: Path, mutate, why) -> None:
    with pytest.raises(st.Refusal, match=why):
        _form(tmp_path, hand_off=_hand_off(tmp_path, mutate))


@pytest.mark.parametrize("zero", [0.0, -0.0])
def test_the_tdb_point_itself_is_refused(tmp_path: Path, zero: float) -> None:
    def mutate(rows):
        rows[0]["tt_parts"] = [rows[0]["jd_tdb"], zero]
        rows[0]["tt_parts_bits"] = [rows[0]["jd_tdb_bits"], bits(zero)]
    with pytest.raises(st.Refusal, match="the TDB point itself"):
        _form(tmp_path, hand_off=_hand_off(tmp_path, mutate))


def _frame(tmp_path: Path, mutate=None) -> tuple[Path, str]:
    h, _ = _hand_off(tmp_path)
    given = [json.loads(line) for line in h.read_text().splitlines()[1:]]
    rows = [{"record": "row", "section": section, "jd_tdb_bits": g["jd_tdb_bits"], "tt_parts_bits": g["tt_parts_bits"]}
            for section in ("mean_obliquity", "nutation") for g in given]
    if mutate:
        mutate(rows)
    path = tmp_path / "frame.jsonl"
    return path, _write(path, rows)


def test_hold_passes_the_hand_offs_parts_on_every_row(tmp_path: Path) -> None:
    f, fs = _frame(tmp_path)
    h, hs = _hand_off(tmp_path, name="h2.jsonl")
    assert st.hold(f, fs, h, hs) == {"mean_obliquity": 4, "nutation": 4}


def _flip_fraction(rows):
    rows[5]["tt_parts_bits"] = [rows[5]["tt_parts_bits"][0], format(int(rows[5]["tt_parts_bits"][1], 16) ^ 1, "016x")]


@pytest.mark.parametrize("mutate, why", [
    (_flip_fraction, "not the hand-off's"),
    (lambda rows: rows.pop(), "holds 3 of the hand-off's 4"),
    (lambda rows: rows.append(dict(rows[0])), "a second row for one point"),
    (_set(0, "jd_tdb_bits", bits(LATTICE[0])), "does not name"),
    (lambda rows: rows.clear(), "no row"),
])
def test_hold_refuses_a_frame_row_off_the_hand_off(tmp_path: Path, mutate, why) -> None:
    f, fs = _frame(tmp_path, mutate)
    h, hs = _hand_off(tmp_path, name="h2.jsonl")
    with pytest.raises(st.Refusal, match=why):
        st.hold(f, fs, h, hs)
    with pytest.raises(st.Refusal, match="frame file's sha256"):
        st.hold(f, "0" * 64, h, hs)


@pytest.mark.parametrize("option", ["--tt-parts-produced-by", "--tt-parts-conversion"])
def test_form_refuses_padded_words(tmp_path: Path, option: str) -> None:
    v, vs = _values(tmp_path)
    h, hs = _hand_off(tmp_path)
    words = {"--tt-parts-produced-by": "x", "--tt-parts-conversion": "y", option: " padded"}
    argv = ["form", "--values", str(v), "--values-sha256", vs, "--tt-parts", str(h), "--tt-parts-sha256", hs,
            "--out", str(tmp_path / "out"), *[x for k, w in words.items() for x in (k, w)]]
    with pytest.raises(st.Refusal, match="empty or padded"):
        st.main(argv)


def test_the_step_is_an_argument_and_the_other_steps_points_are_refused(tmp_path: Path) -> None:
    def move(rows, parts=False):
        for row in rows:
            tk = LATTICE[0] if row.get("parent_jd_tdb_bits", row.get("lattice_jd_tdb_bits")) == bits(LATTICE[0]) else LATTICE[1]
            side = row.get("side", row.get("stencil"))
            point = tk + (1 if side == "plus" else -1) * 2.0 ** -13
            row.update(jd_tdb=point, jd_tdb_bits=bits(point))
            if "tt_parts" in row:
                row.update(tt_parts=[point, row["tt_parts"][1]], tt_parts_bits=[bits(point), row["tt_parts_bits"][1]],
                           tdb_round_trip_one_double_bits=bits(point))

    v, vs = _values(tmp_path, move)
    h, hs = _hand_off(tmp_path, move)
    out = tmp_path / "out"
    words = ["--tt-parts-produced-by", "a producer", "--tt-parts-conversion", "a-conversion"]
    original, st.generator_for = st.generator_for, lambda path: type("G", (), {"repo": "r", "script": "s", "commit": "0" * 40})
    try:
        assert st.main(["form", "--values", str(v), "--values-sha256", vs, "--tt-parts", str(h), "--tt-parts-sha256", hs,
                        *words, "--step-exponent", "13", "--out", str(out)]) == 0
    finally:
        st.generator_for = original
    header, *rows = [json.loads(x) for x in (out / st.TIME_ARGUMENT_PATH).read_text().splitlines()]
    assert "2^-13 d" in header["rule"] and "2^-8" not in header["rule"] and len(rows) == 4
    with pytest.raises(st.Refusal, match="2\\^-8 d, exactly"):
        st.form_rows(v, vs, h, hs)
    old, olds = _values(tmp_path)
    with pytest.raises(st.Refusal, match="2\\^-13 d, exactly"):
        st.form_rows(old, olds, h, hs, 13)


# ---- each body at its own step, the hand-off in several files -------------------------------------------------------

STEPS = {10: 13, 301: 8}


def _two_steps(tmp_path: Path):
    values, files = [], []
    for body, n in STEPS.items():
        hand_off = []
        for k, tk in enumerate(LATTICE):
            for side, sign in (("minus", -1), ("plus", 1)):
                p, f = tk + sign * 2.0 ** -n, FRACTION * (1 + k)
                values.append({"record": "row", "target": body, "jd_tdb": p, "jd_tdb_bits": bits(p), "stencil": side,
                               "lattice_jd_tdb_bits": bits(tk)})
                hand_off.append({"record": "row", "jd_tdb": p, "jd_tdb_bits": bits(p), "tt_parts": [p, f],
                                 "tt_parts_bits": [bits(p), bits(f)], "parent_jd_tdb_bits": bits(tk), "side": side,
                                 "tdb_round_trip_one_double_bits": bits(p)})
        path = tmp_path / f"hand-off-{n}.jsonl"
        files.append((path, _write(path, hand_off)))
    path = tmp_path / "both.jsonl"
    return (path, _write(path, values)), files


def test_two_steps_and_two_hand_offs_make_one_file_and_hold(tmp_path: Path, monkeypatch) -> None:
    (v, vs), files = _two_steps(tmp_path)
    monkeypatch.setattr(st, "generator_for", lambda path: type("G", (), {"repo": "r", "script": "s", "commit": "0" * 40}))
    options = [x for path, digest in files for x in ("--tt-parts", str(path), "--tt-parts-sha256", digest)]
    words = [x for name in ("fine", "coarse") for x in ("--tt-parts-produced-by", name, "--tt-parts-conversion", name)]
    assert st.main(["form", "--values", str(v), "--values-sha256", vs, *options, *words, "--steps", "10=13,301=8",
                    "--out", str(tmp_path / "out")]) == 0
    header, *rows = [json.loads(x) for x in (tmp_path / "out" / st.TIME_ARGUMENT_PATH).read_text().splitlines()]
    assert len(rows) == header["count"] == 8 and [r["jd_tdb"] for r in rows] == sorted(r["jd_tdb"] for r in rows)
    assert [t["conversion"] for t in header["tt_parts"]] == ["fine", "coarse"] and "2^-8" not in header["rule"]
    assert [(x["target"], x["step_days"]) for x in header["steps"]] == [(10, 2.0 ** -13), (301, 2.0 ** -8)]
    frame = tmp_path / "frame.jsonl"
    digest = _write(frame, [{"record": "row", "section": "nutation", **{k: r[k] for k in ("jd_tdb_bits", "tt_parts_bits")}}
                            for r in rows])
    assert st.main(["hold", "--frame", str(frame), "--frame-sha256", digest, *options]) == 0
    with pytest.raises(st.Refusal, match="does not name"):
        st.hold(frame, digest, *files[0])


def test_a_body_at_another_bodys_step_or_without_one_is_refused(tmp_path: Path) -> None:
    (v, vs), files = _two_steps(tmp_path)
    for steps, why in (({10: 13, 301: 13}, "2\\^-13 d, exactly"), ({10: 13}, "no step is named for the body 301"),
                       ({**STEPS, 4: 13}, "no row of the bodies \\[4\\]")):
        with pytest.raises(st.Refusal, match=why):
            st.form_rows(v, vs, *files[0], steps, files[1:])
    with pytest.raises(st.Refusal, match="no row for 4 of the 8"):
        st.form_rows(v, vs, *files[0], STEPS)
    with pytest.raises(st.Refusal, match="a second row for one point"):
        st.form_rows(v, vs, *files[0], STEPS, [files[1], files[1]])
