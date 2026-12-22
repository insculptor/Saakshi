"""The convention readings: the identities, the orders, the forms of a process, the seam, and a small run of all of it."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import math
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "generators"))

import convention_sections as cs  # noqa: E402

_spec = importlib.util.spec_from_file_location("second_reading", ROOT / "generators" / "convention_second_reading.py")
second = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(second)

HAS_BINDING = importlib.util.find_spec("swisseph") is not None
EPHE = ROOT / "cache" / "ephe"
needs_library = pytest.mark.skipif(not HAS_BINDING or not EPHE.is_dir(), reason="the binding or its data files are absent")
CUT = json.loads(cs.CUT.read_text(encoding="utf-8"))
INSTANTS = [("g0", 2396753.5), ("g253", 2444820.5), ("g506", 2506351.5)]


# --- the tables -------------------------------------------------------------------------


def test_the_two_programs_hold_the_same_numbers_typed_twice():
    assert second.NUMBER == cs.CONSTANT and len(cs.CONSTANT) == 19
    text = (ROOT / "generators" / "convention_second_reading.py").read_text(encoding="utf-8")
    code = re.sub(r'^""".*?"""', "", text, count=1, flags=re.S)
    assert "convention_sections" not in code and "saakshi" not in code


def test_the_methods_and_their_letters():
    assert "".join(cs.SYSTEMS.values()) == "WEPKORCSTBMUVXHFDIYLQ"
    assert (cs.SYSTEMS["porphyry"], cs.SYSTEMS["polich_page"], cs.SYSTEMS["sunshine"]) == ("O", "T", "I")
    assert [m for m, _n, _k in cs.MODES] == CUT["ayanamsha"]["subjects"]
    assert list(cs.SYSTEMS) == CUT["cusps"]["subjects"]


def test_the_configuration_of_the_cusps_has_its_stated_identity():
    assert cs.configuration_sha256(None) == "a696e74c3c1296cbbe8b543de12b2b1a6ec20dcd17fe680deb091d0aeba1300f"
    assert len({cs.configuration_sha256(n) for n in cs.CONSTANT.values()} | {cs.configuration_sha256(None)}) == 20


def test_a_row_has_one_key_by_both_programs():
    for mode in cs.CONSTANT:
        assert cs.ayanamsha_key(mode, cs.J2000) == second.key_of(mode, "4142b42c80000000", "2.10.03")


def test_plus_zero_and_minus_zero_are_two_arguments():
    a, b = (cs.cusp_key("equal", [cs.bits(z), cs.bits(1.0), cs.bits(23.0), None]) for z in (0.0, -0.0))
    assert a != b


# --- the orders -------------------------------------------------------------------------


@pytest.mark.parametrize("groups, each", [(3, 1), (4, 3), (19, 13), (7, 3)])
def test_no_two_readings_of_one_mode_stand_together(groups, each):
    of = [g for g in range(groups) for _ in range(each)]
    order = cs.permuted(len(of), lambda a, b: of[a] == of[b], cs.SEED)
    assert sorted(order) == list(range(len(of)))
    assert all(of[a] != of[b] for a, b in zip(order, order[1:]))
    assert order == cs.permuted(len(of), lambda a, b: of[a] == of[b], cs.SEED)


def test_no_row_directly_follows_the_one_before_it_in_the_plan():
    order = cs.permuted(275, lambda a, b: b == a + 1, cs.SEED)
    assert sorted(order) == list(range(275)) and all(b != a + 1 for a, b in zip(order, order[1:]))


def test_an_order_that_cannot_be_made_refuses():
    with pytest.raises(cs.Refusal):
        cs.permuted(4, lambda a, b: True, cs.SEED)


@pytest.mark.parametrize("charts", [["W01", "W07"], list(cs.CHARTS)])
def test_the_second_order_of_the_charts_keeps_each_time_first(charts):
    run = cs.Charts(None, charts)
    order = run.second_order()
    assert sorted(order) == list(range(len(run.readings))) and all(b != a + 1 for a, b in zip(order, order[1:]))
    seen = set()
    for n in order:
        chart, what, _mode = run.readings[n]
        assert what == "time" or chart in seen
        seen.add(chart)
    assert len(run.readings) == (793 if len(charts) == 15 else 94)


# --- the record -------------------------------------------------------------------------


def test_the_parts_of_a_process_and_its_opening():
    record = cs.Record()
    opening = [["close"], ["set_ephe_path", "empty"]]
    record.add("a", opening + [["get_tid_acc", {"out": "0"}]] * 5000)
    record.add("b", [["close"], ["set_ephe_path", "pinned"]])
    record.add("c", opening)
    assert [(r["process"], r["part"], r["pre"], len(r["calls"])) for r in record.rows] == [
        ("a", 1, 0, 4096), ("a", 2, 0, 904), ("b", 1, 1, 0), ("c", 1, 0, 0)]
    with pytest.raises(cs.Refusal):
        record.add("d", [["set_ephe_path", "empty"], ["close"]])


def test_a_digest_is_over_the_answers_and_their_order():
    a = {"cusps_bits": ["1", "2"], "angles_bits": ["3", "4"]}
    text = "convention_digest|1|K3p|equal|2\nk1|3|4|1,2\nk2|raised\n"
    assert cs.digest_of("K3p", "equal", [("k1", a), ("k2", {"raised": "x"})]) == hashlib.sha256(text.encode()).hexdigest()


def test_a_value_differing_from_the_judged_one_stands_in_its_digest_row():
    row = {"system": "equal", "args": [cs.bits(1.0), cs.bits(2.0), cs.bits(23.0), None]}
    run = cs.Cusps(None, ["equal"], [row, {**row, "args": [cs.bits(1.5), *row["args"][1:]]}], [1, 2])
    one, two = ({"cusps_bits": [n], "angles_bits": [n, n]} for n in "ab")
    answers = {"judged": {0: one, 1: one}, "K4": {0: one, 1: two}, "K3p": {0: {"raised": "x"}, 1: one}}
    assert run.digest("K4", "equal", answers)["differs"] == [{"row": run.keys[1], **two}]
    assert run.digest("K3p", "equal", answers)["differs"] == [{"row": run.keys[0], "raised": True}]
    assert run.digest("judged", "equal", answers)["differs"] == []


@pytest.mark.parametrize("returned", [
    [[{"bits": "0" * 16}] * 12, [{"bits": "0" * 16}] * 8, "P"], [[{"bits": "0" * 16}] * 12], [[{"bits": "0" * 16}] * 36, []],
    [[{"bits": "7ff8000000000000"}] * 12, [{"bits": "0" * 16}] * 8], [[1] * 12, [{"bits": "0" * 16}] * 8]])
def test_cusps_of_another_shape_refuse(returned):
    with pytest.raises(cs.Refusal):
        cs._cusps(returned)


def test_what_may_not_be_written():
    with pytest.raises(cs.FixtureContractError):
        cs.check({"a": [{"b": "/root/somewhere/else"}]}, "x")
    with pytest.raises(cs.FixtureContractError):
        cs.check({cs.reserved_names()[0]: 1}, "x")
    with pytest.raises(ValueError):
        cs.line_of({"a": math.nan})


def test_the_cut_is_held_to_its_digests(tmp_path):
    for part in ("ayanamsha", "cusps"):
        (tmp_path / Path(CUT[part]["plan"]).name).write_text("{}\n", encoding="utf-8")
    with pytest.raises(cs.Refusal, match="the plan of the ayanamsha"):
        cs.Cut(cs.CUT.read_bytes(), tmp_path)


# --- a whole run and a pilot ------------------------------------------------------------


@pytest.fixture
def small_plans(tmp_path, monkeypatch):
    """Two plans of a few lines in place of the whole ones, their digests and counts written as the program's own."""
    where = tmp_path / "plans"
    where.mkdir()
    lines = {"ayanamsha": [{"id": g, "jd_tt_bits": cs.bits(x)} for g, x in INSTANTS],
             "cusps": [{"system": s, "args": [cs.bits(1.0), cs.bits(2.0), cs.bits(23.0), cs.bits(0.0) if s == cs.SUNSHINE else None]}
                       for s in cs.SYSTEMS]}
    for part, rows in lines.items():
        path, _digest, _count = cs.PLANS[part]
        data = "".join(map(cs.line_of, rows)).encode()
        (where / Path(path).name).write_bytes(data)
        monkeypatch.setitem(cs.PLANS, part, (path, cs.sha256(data), len(rows)))
    return where


def test_the_plans_written_here_are_the_ones_the_cut_names():
    for part in ("ayanamsha", "cusps"):
        assert cs.PLANS[part][:2] == (CUT[part]["plan"], CUT[part]["plan_sha256"])
    assert (cs.PLANS["ayanamsha"][2], cs.PLANS["cusps"][2]) == (507, 19632)


def test_a_whole_run_takes_every_line_mode_method_and_chart(small_plans):
    taken = cs.Whole(small_plans)
    assert (taken.modes, taken.systems, taken.charts) == (list(cs.CONSTANT), list(cs.SYSTEMS), list(cs.CHARTS))
    assert taken.instants == INSTANTS and len(taken.rows) == 21 and taken.places["cusps"] == list(range(1, 22))
    assert taken.mark == {} and taken.files == {}


@pytest.mark.parametrize("part", ["ayanamsha", "cusps"])
def test_a_plan_of_another_digest_or_count_refuses(small_plans, monkeypatch, part):
    path, digest, count = cs.PLANS[part]
    with monkeypatch.context() as m:
        m.setitem(cs.PLANS, part, (path, digest, count + 1))
        with pytest.raises(cs.Refusal, match="other counts"):
            cs.Whole(small_plans)
    with (small_plans / Path(path).name).open("a", encoding="utf-8") as plan:
        plan.write("\n")
    with pytest.raises(cs.Refusal, match=f"the plan of the {part}"):
        cs.Whole(small_plans)


def test_the_files_of_a_whole_run_stand_in_their_places_without_a_mark(small_plans, tmp_path):
    taken = cs.Whole(small_plans)
    emission = cs.Emission(tmp_path / "out", {"repo": "r", "script": "a", "commit": "1"},
                           {"repo": "r", "script": "b", "commit": "1"}, taken, {"files": []}, ("A", "C"))
    emission.write("cusp-equal.jsonl", emission.section("cusp_by_angle", "equal", 1), [{"section": "cusps"}])
    emission.write("survey.jsonl", emission.record("t", "a"), [{"finding": "x"}])
    section, survey = (json.loads((tmp_path / "out" / at).read_text(encoding="utf-8").splitlines()[0]) for at in (
        "fixtures/grid/conventions/cusp-equal.jsonl", "fixtures/provenance/conventions/survey.jsonl"))
    assert "pilot" not in section and "pilot" not in survey
    path, digest, _count = cs.PLANS["cusps"]
    assert section["request"] == {"plan": path, "plan_sha256": digest, "subject": "equal", "rows": 1}
    assert section["budget_row"] == "C-EQUAL"


def _refusal(capsys, monkeypatch, *arguments):
    """What ``main`` says when it refuses, in a tree taken as clean. ⛔ A child that starts fails the test."""
    monkeypatch.setattr(cs, "generator_for", lambda _script: None)
    monkeypatch.setattr(cs, "Session", lambda *_a: pytest.fail("a session was begun"))
    assert cs.main([*arguments, "--ephe-path", "none", "--row-prefixes", "A,C"]) == 2
    return capsys.readouterr().err


def test_what_refuses_before_a_reading(small_plans, tmp_path, capsys, monkeypatch):
    plans, new = ("--whole", "--plans", str(small_plans)), str(tmp_path / "new")
    assert "the output exists" in _refusal(capsys, monkeypatch, *plans, "--out", str(tmp_path))
    assert "inside a repository" in _refusal(capsys, monkeypatch, *plans, "--out", str(ROOT / "out" / "never"))
    (small_plans / "cusp-plan.v1.jsonl").write_text("{}\n", encoding="utf-8")
    assert "the plan of the cusps" in _refusal(capsys, monkeypatch, *plans, "--out", new)
    assert not Path(new).exists()
    with pytest.raises(SystemExit):
        cs.main(["--plans", str(small_plans), "--ephe-path", "none", "--row-prefixes", "A,C", "--out", new])


def test_a_dirty_tree_refuses(small_plans, tmp_path, capsys, monkeypatch):
    def dirty(_script):
        raise RuntimeError("the working tree is dirty")
    monkeypatch.setattr(cs, "generator_for", dirty)
    monkeypatch.setattr(cs, "Session", lambda *_a: pytest.fail("a session was begun"))
    assert cs.main(["--whole", "--plans", str(small_plans), "--ephe-path", "none", "--row-prefixes", "A,C",
                    "--out", str(tmp_path / "new")]) == 2
    assert "dirty" in capsys.readouterr().err and not (tmp_path / "new").exists()


# --- with the library -------------------------------------------------------------------


@pytest.fixture
def session(tmp_path):
    for name in ("empty", "work"):
        (tmp_path / name).mkdir()
    yield cs.Session({"empty": str(tmp_path / "empty"), "pinned": str(EPHE)}, str(tmp_path / "work"), 8)
    assert not list((tmp_path / "empty").iterdir()) and not list((tmp_path / "work").iterdir())


@needs_library
def test_the_seam_writes_what_was_passed(session):
    with cs.Process(session, "x", "present") as p:
        p.set(1)
        p.ayanamsha("get_ayanamsa_ex", cs.J2000, 64, {"c": "K4", "row": "k"})
        p.cusps("sunshine", (54.8, 45.5, 23.4176, 23.4), {"c": "judged", "row": "k"})
        assert p.cusps("placidus", (80.0, 45.5, 23.4176, None), {"c": "judged", "row": "k"}).keys() == {"raised"}
    assert p.calls[:3] == [["close"], ["set_ephe_path", "pinned"], ["set_sid_mode", 1]]
    assert p.calls[3][:3] == ["get_ayanamsa_ex", "4142b42c80000000", 66]
    assert set(p.calls[3][3]) == {"c", "row", "f", "ret", "out"} and p.calls[3][3]["f"] == "present"
    assert p.calls[4] == ["houses_armc", cs.bits(45.5), cs.bits(54.8), cs.bits(23.4176), "I", cs.bits(23.4),
                          {"c": "judged", "row": "k", "f": "present"}]
    assert p.calls[5][-1] == {"c": "judged", "row": "k", "f": "present"}


@needs_library
def test_a_run_of_two_modes_has_the_forms_and_counts(session):
    modes = ["lahiri", "krishnamurti", "raman"]
    run = cs.Ayanamshas(session, modes, INSTANTS)
    rows, processes = run.run()
    assert {m: len(r) for m, r in rows.items()} == dict.fromkeys(modes, 3)
    count = {}
    for _name, calls, _program in processes:
        for call in calls:
            if isinstance(call[-1], dict) and "c" in call[-1]:
                count[call[-1]["c"]] = count.get(call[-1]["c"], 0) + 1
    assert count == {"judged": 9, "K7b": 9, "K3p": 9, "K3f": 9, "K4": 9, "K4w": 6, "K4n": 9, "K5n": 18, "K5s": 18,
                     "K5d": 6, "K5t": 6, "K6d": 3, "K6u": 9, "K6t": 9, "K7c": 3, "K7d": 9}
    judged = next(calls for name, calls, _p in processes if name == "judged-lahiri")
    names = [c[0] for c in judged]
    assert names[:4] == ["close", "set_ephe_path", "set_sid_mode", "get_ayanamsa_ex"]  # no read-back before a value
    assert names.count("get_tid_acc") == 4 * 3 - 1
    assert run.names["lahiri"] == "Lahiri"
    # Every value of the section, by the second program and in a process of its own: the same bits.
    of = {(c[-1]["c"], c[-1]["row"]): c[-1]["out"] for _n, calls, _p in processes for c in calls
          if isinstance(c[-1], dict) and c[-1].get("c") in ("judged", "K3f", "K3p", "K7d")}
    for (_c, key), value in of.items():
        assert value == of["judged", key]


@needs_library
def test_each_planted_mistake_is_in_the_calls(session):
    modes = ["lahiri", "krishnamurti", "raman", "suryasiddhanta", "aryabhata"]
    clean = dict((n, c) for n, c, _p in cs.Ayanamshas(session, modes, INSTANTS).run()[1])
    seen = {}
    for fault in cs.FAULTS[1:]:
        calls = {n: c for n, c, _p in cs.Ayanamshas(session, modes, INSTANTS, fault).run()[1]}
        seen[fault] = {n for n in clean if calls[n] != clean[n]}
        assert not any(n.startswith("K7d") for n in seen[fault]), fault
    assert seen["scale_in_a_row"] == {f"judged-{m}" for m in modes}
    assert seen["mode_left_over"] == {f"judged-{m}" for m in modes}
    assert seen["scale_in_k6"] == {f"K6-{m}" for m in modes}
    assert {n for n in seen["constants_exchanged"] if n.startswith("judged")} == {"judged-suryasiddhanta", "judged-aryabhata"}
    assert "judged-lahiri" in seen["mode_never_set"] and "judged-lahiri" in seen["mean_true_exchanged"]


@needs_library
def test_the_survey_answers_what_it_is_for(session):
    rows = cs.survey(session)
    flags = {r["entry_point"]: r for r in rows if r["finding"] == "flag_reporting"}
    assert set(flags) == {"get_ayanamsa_ex", "houses_armc", "get_ayanamsa_name", "get_tid_acc", "utc_to_jd", "julday",
                          "sidtime"}
    words = {(r["entry_point"], r["requested"]): r["nutation"] for r in rows if r["finding"] == "word_reading"}
    assert words["calc", 65604] == "sidereal_nonut" and words["calc", 2052] == "equatorial" and len(words) == 13


@needs_library
def test_two_charts_read_twice_give_the_same_answers(session):
    rows, processes = cs.Charts(session, ["W01", "W07"]).run()
    first, again = ([{k: v for k, v in r.items() if k != "pass"} for r in rows if r["pass"] == n] for n in (1, 2))
    assert len(first) == 94 and first == again
    assert [n for n, _c, _p in processes] == ["pass-1", "pass-2"]
