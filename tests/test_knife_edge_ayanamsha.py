"""The library beside an edge: the plan of nine lines, the identities by two programs, and a small run of all of it."""

from __future__ import annotations

import importlib.util
import json
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "generators"))

import convention_sections as cs  # noqa: E402
import knife_edge_ayanamsha as edge  # noqa: E402
import knife_edge_second_reading as second  # noqa: E402

EPHE = ROOT / "cache" / "ephe"
needs_library = pytest.mark.skipif(importlib.util.find_spec("swisseph") is None or not EPHE.is_dir(),
                                   reason="the binding or its data files are absent")
LABELS = ["2003-07-01T02:00:00", "2003-07-01T02:00:01"]
INSTANTS = list(zip(edge.INSTANTS, [*map(edge.tt_day, LABELS), cs.J2000]))


def test_the_plan_is_nine_lines_and_is_read_back():
    lines = edge.plan_lines(LABELS)
    assert [(x["epoch_id"], x["form"]) for x in lines] == [(e, f) for e in ("before", "after", "j2000")
                                                           for f in ("mean", "true", "nutation_longitude")]
    text = "".join(map(cs.line_of, lines)).encode("ascii")
    assert edge.days_of(text) == INSTANTS


@pytest.mark.parametrize("change", [lambda x: x[:-1], lambda x: x[::-1], lambda x: [*x, x[-1]],
                                    lambda x: [*x[:3], *x[:3], *x[6:]], lambda x: [*x[3:6], *x[:3], *x[6:]],
                                    lambda x: [*x[:6], *({**y, "jd_tt_bits": "4142b42c80000001"} for y in x[6:])]])
def test_any_other_plan_is_refused(change):
    lines = change(edge.plan_lines(LABELS))
    with pytest.raises(cs.Refusal):
        edge.days_of("".join(map(cs.line_of, lines)).encode("ascii"))


def test_the_labels_are_one_line_s():
    log = b'{"n":1,"before":"a","after":"b"}\n{"n":2,"before":"c","after":"d"}\n'
    assert edge.labels_of(log, 2) == ["c", "d"]
    with pytest.raises(cs.Refusal):
        edge.labels_of(log, 3)


def test_a_row_has_one_key_by_both_programs():
    assert {m: cs.CONSTANT[m] for m in edge.FOUR} == second.NUMBER
    words = dict(second.WORDS)
    for mode in edge.FOUR:
        for form in (edge.MEAN, edge.TRUE):
            assert edge.key(mode, form, cs.J2000) == second.key_of(mode, form, words[form], cs.bits(cs.J2000), "2.10.03")
    assert len({edge.key(m, f, cs.J2000) for m in edge.FOUR for f in edge.FORMS}) == 12
    text = (ROOT / "generators" / "knife_edge_second_reading.py").read_text(encoding="utf-8")
    code = re.sub(r'^""".*?"""', "", text, count=1, flags=re.S)
    assert "knife_edge_ayanamsha" not in code.replace('"knife_edge_ayanamsha"', "") and "saakshi" not in code


@pytest.fixture
def session(tmp_path):
    for name in ("empty", "work"):
        (tmp_path / name).mkdir()
    return cs.Session({"empty": str(tmp_path / "empty"), "pinned": str(EPHE.resolve())}, str(tmp_path / "work"), 8)


def tags(processes) -> dict[str, int]:
    count: dict[str, int] = {}
    for _name, calls, _program in processes:
        for call in calls:
            if isinstance(call[-1], dict) and "c" in call[-1]:
                count[call[-1]["c"]] = count.get(call[-1]["c"], 0) + 1
    return count


@needs_library
def test_a_run_has_nine_rows_every_control_and_agrees_with_itself(session):
    rows, processes = edge.Readings(session, edge.FOUR[:1], edge.FOUR[:2], INSTANTS).run()
    assert [(m, r["epoch_id"], r["section"]) for m, r in rows] == [
        (edge.HOME, e, f) for e in edge.INSTANTS for f in edge.FORMS]
    value = {(r["epoch_id"], r["section"]): cs.unbits(r["values_bits"][0]) for _m, r in rows}
    for epoch in edge.INSTANTS:
        moved = value[epoch, "true"] - value[epoch, "mean"]
        assert abs(moved - value[epoch, "nutation_longitude"]) < 1e-9 and moved != 0.0
    # Before each value another mode is set and read, and then the file's own.
    judged = next(calls for name, calls, _p in processes if name == f"judged-{edge.HOME}-true")
    assert [c[1] for c in judged if c[0] == "set_sid_mode"] == [3, 5] * 3
    count = tags(processes)
    assert count == {"judged": 9, "K7b": 6, "K3p": 9, "K3f": 9, "K4": 9, "K4n": 9, "K4w": 2, "K5s": 6, "K5t": 6,
                     "K6d": 3, "K6u": 6, "K6t": 6, "K7c": 2, "K7d": 12}


@needs_library
def test_each_planted_mistake_is_in_the_calls_and_not_in_the_second_program_s(session):
    clean = {n: c for n, c, _p in edge.Readings(session, edge.FOUR, edge.FOUR, INSTANTS).run()[1]}
    for fault in edge.FAULTS[1:]:
        calls = {n: c for n, c, _p in edge.Readings(session, edge.FOUR, edge.FOUR, INSTANTS, fault).run()[1]}
        changed = {n for n in clean if calls[n] != clean[n]}
        assert changed and not any(n.startswith("K7d") for n in changed), fault
        if fault == "mode_left_over":
            assert changed == {f"judged-{m}-{f}" for m in edge.FOUR for f in (edge.MEAN, edge.TRUE)}


@pytest.fixture
def reading(monkeypatch, tmp_path):
    """The command ``read`` over a made-up pair, on a tree that need not be clean."""
    from saakshi.fixture import Generator

    monkeypatch.setattr(edge, "generator_for", lambda script: Generator(
        repo="github.com/insculptor/Saakshi", script=f"generators/{Path(script).name}", commit="0" * 40))
    plan = tmp_path / "plan.jsonl"
    plan.write_text("".join(map(cs.line_of, edge.plan_lines(LABELS))), encoding="ascii", newline="\n")
    return ["read", "--plan", str(plan), "--plan-sha256", cs.sha256(plan.read_bytes()), "--ephe-path", str(EPHE),
            "--out", str(tmp_path / "out"), "--stem", "x"], tmp_path / "out"


@needs_library
def test_no_file_names_the_library_s_holder_or_an_author(reading):
    args, out = reading
    assert edge.main(args) == 0
    files = sorted(out.iterdir())
    assert [path.name for path in files] == ["x-ayanamsha.jsonl", "x-controls.jsonl", "x-faults.jsonl"]
    for path in files:
        text = path.read_text(encoding="utf-8")
        assert not re.search(r"astrodienst|treindl|dieter|publisher\"", text, re.IGNORECASE), path.name
    named = json.loads((out / "x-controls.jsonl").read_text(encoding="utf-8").splitlines()[0])
    assert "semo_18.se1" in json.dumps(named) and "sha256" in json.dumps(named)  # still by name and digest


@needs_library
def test_a_file_that_names_the_holder_is_refused_and_nothing_is_written(reading, monkeypatch, capsys):
    args, out = reading
    monkeypatch.setattr(edge, "without_the_holder", lambda data_files: data_files)
    assert edge.main(args) == 2 and not out.exists()
    assert "names" in capsys.readouterr().err


def test_a_file_that_is_not_the_one_named_is_refused_and_nothing_is_written(tmp_path, capsys):
    log = tmp_path / "log.jsonl"
    log.write_text(json.dumps({"n": 1, "before": LABELS[0], "after": LABELS[1]}) + "\n")
    args = ["plan", "--log", str(log), "--line", "1", "--out", str(tmp_path / "plan.jsonl"), "--log-sha256"]
    assert edge.main([*args, "0" * 64]) == 2 and not (tmp_path / "plan.jsonl").exists()
    assert edge.main([*args, cs.sha256(log.read_bytes())]) == 0
    assert edge.days_of((tmp_path / "plan.jsonl").read_bytes()) == INSTANTS
    assert edge.main([*args, cs.sha256(log.read_bytes())]) == 2
    assert "exists" in capsys.readouterr().err
