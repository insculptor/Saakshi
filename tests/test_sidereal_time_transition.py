"""Sidereal time about two dates, in two versions of one library: the halving, the instants, the children, the rows.

⭐ The refusals run anywhere, against stand-in children. The end-to-end half runs where the binding and the pinned data
files are present; ⚠ it stands the first version's own binary in for the second's, so no second library is needed.
"""

from __future__ import annotations

import hashlib
import importlib.util
import itertools
import json
import math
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


gen = _load("sidereal_time_transition")
base = gen.base
bits = gen.bits
STEP_AT = 2469807.5

# --------------------------------------------------------------------------------------
# The halving
# --------------------------------------------------------------------------------------


def test_a_step_is_found_between_two_neighbouring_numbers():
    got = gen.halve(2469758.5, 2469812.5, lambda t: (0.0 if t < STEP_AT else -0.127) + 1e-6 * (t - 2469758.5))
    assert got["outcome"] == "found"
    assert got["first_after_jd"] == STEP_AT and got["last_before_jd"] == math.nextafter(STEP_AT, 0.0)
    assert got["change_seconds"] == pytest.approx(-0.127, abs=1e-9)
    assert got["start"]["from_jd"] == 2469758.5


def test_a_ramp_is_plainly_no_single_step_and_two_equal_steps_are_not_one():
    ramp = gen.halve(2469758.5, 2469812.5, lambda t: -0.127 * (t - 2469758.5) / 54.0)
    assert ramp["outcome"] == "no_single_step" and ramp["halvings"] == 1
    twice = gen.halve(0.0, 8.0, lambda t: (t >= 3.0) * 0.05 + (t >= 5.0) * 0.05)
    assert twice["outcome"] == "no_single_step"


def test_an_interval_without_a_change_is_not_halved():
    got = gen.halve(2469758.5, 2469812.5, lambda t: 1e-5)
    assert (got["outcome"], got["halvings"]) == ("no_step", 0)


# --------------------------------------------------------------------------------------
# The instants
# --------------------------------------------------------------------------------------


def _halving(outcome: str, after: float) -> dict:
    return {"outcome": outcome, "first_after_jd": after}


def test_the_grids_stand_about_each_distinct_centre_and_an_instant_is_kept_once():
    instants = gen.Instants()
    same = {"1850": _halving("found", 2396758.5), "2050": _halving("found", STEP_AT)}
    grids = gen.add_grids(instants, {v: same for v in gen.VERSIONS})
    assert [g["set"] for g in grids] == [f"{n}_{e}" for e in ("1850", "2050") for n in ("second", "hour", "day")]
    items = instants.all()
    # 1201 + 145 + 731, the centre three times and each whole day within three days twice
    assert len(items) == 2 * (1201 + 144 + 730 - 6)
    centre = [i for i in items if i["instant_id"] == "t" + bits(STEP_AT)]
    assert centre[0]["sets"] == ["second_2050", "hour_2050", "day_2050"]
    assert centre[0]["ut1_bits"] == [bits(STEP_AT), bits(0.0)] and centre[0]["tt_bits"] == [bits(STEP_AT), bits(0.0008)]


def test_two_centres_give_two_grids_and_no_step_gives_the_stated_day():
    instants = gen.Instants()
    halvings = {gen.FIRST: {"1850": _halving("no_step", 1.0), "2050": _halving("found", STEP_AT + 2.0)},
                gen.SECOND: {"1850": _halving("no_single_step", 2.0), "2050": _halving("no_step", 3.0)}}
    grids = gen.add_grids(instants, halvings)
    centres = {g["set"]: g["centre_jd"] for g in grids}
    assert centres["day_1850"] == 2396758.5 and "day_1850_2" not in centres
    assert centres["day_2050"] == STEP_AT + 2.0 and centres["day_2050_2"] == STEP_AT


def test_the_course_is_every_ten_days_and_ends_in_january_2150():
    instants = gen.Instants()
    count = gen.add_course(instants)
    numbers = [gen.value_of(i["ut1_bits"][0]) for i in instants.all()]
    assert len(numbers) == count and numbers[0] == base.jd_of_date((2049, 6, 1))
    assert set(b - a for a, b in zip(numbers, numbers[1:])) == {10.0}
    assert base.jd_of_date((2150, 1, 21)) < numbers[-1] <= base.jd_of_date((2150, 1, 31))


# --------------------------------------------------------------------------------------
# The held readings, the second version's build
# --------------------------------------------------------------------------------------


def test_a_reading_without_its_held_bits_stops_the_run():
    held = {("s000", "files_absent"): bits(1.0), ("s001", "files_absent"): bits(2.0)}
    gen.require_held("x", dict(held), held)
    with pytest.raises(gen.Refusal, match="1 of 2 readings do not have the held bits"):
        gen.require_held("x", {**held, ("s001", "files_absent"): bits(math.nextafter(2.0, 3.0))}, held)
    with pytest.raises(gen.Refusal, match="other names"):
        gen.require_held("x", {("s000", "files_absent"): bits(1.0)}, held)


def test_the_second_library_is_held_to_its_archive_and_its_record(tmp_path, monkeypatch):
    archive, library, record = tmp_path / "a", tmp_path / "l", tmp_path / "r.json"
    archive.write_bytes(b"archive")
    library.write_bytes(b"library")
    digest = {k: hashlib.sha256(k.encode()).hexdigest() for k in ("archive", "library")}
    record.write_text(json.dumps({"archive_sha256": digest["archive"], "library_sha256": digest["library"]}))
    with pytest.raises(gen.Refusal, match="not the pinned one"):
        gen.require_second(archive, library, record)
    monkeypatch.setitem(gen.SECOND_ARCHIVE, "sha256", digest["archive"])
    assert gen.require_second(archive, library, record)["library_sha256"] == digest["library"]
    library.write_bytes(b"another")
    with pytest.raises(gen.Refusal, match="not the one its build record names"):
        gen.require_second(archive, library, record)


# --------------------------------------------------------------------------------------
# The children, stood in for
# --------------------------------------------------------------------------------------


class FakeChild:
    """Answers by its arguments: a sidereal time that turns, less a step from ``STEP_AT`` on in the first version."""

    def __init__(self, **over):
        self.over, self.numbers = over, itertools.count()  # one `next` is one step, whatever the thread

    def hours(self, version: str, jd: float) -> float:
        step = 0.127 / 3600.0 if version == gen.FIRST and jd >= STEP_AT else 0.0
        early = 0.0065 / 3600.0 if jd < 2396758.5 else 0.0
        return math.fmod(jd * 24.0, 24.0) - step + early

    def __call__(self, spec, work_dir):
        number, word, returned = next(self.numbers), 0, []
        for c in spec["calls"]:
            args = [gen.value_of(a["bits"]) if "bits" in a else a.get("integer", a.get("text")) for a in c["args"]]
            name = c["function"]
            if name == "sidtime":
                returned.append({"bits": bits(self.hours(spec["version"], args[0]))})
            elif name == "get_tid_acc":
                returned.append({"bits": bits(-25.8)})
            elif name == "calc_ut":
                word = self.over.get("source", args[2])
                returned.append({"sequence": [{"sequence": [{"bits": bits(float(word))}] * 6}, {"integer": word}]})
            elif name == "julday":
                returned.append({"bits": bits(base.jd_of_date(tuple(args[:3])) + args[3] / 24.0)})
            elif name == "deltat_ex":
                returned.append({"bits": bits(0.001)})
            else:
                returned.append({"nothing": True})
        calls = spec["calls"] if not self.over.get("extra") else [*spec["calls"], {"function": "close", "args": []}]
        return {"nonce": str(number) if not self.over.get("one_nonce") else "n", "fresh_interpreter": True,
                "calls": calls, "returned": returned, "version": self.over.get("version", spec["version"])}


def _sofa(arguments):
    return [bits(math.radians(15.0 * math.fmod((gen.value_of(a[0]) + gen.value_of(a[1])) * 24.0, 24.0)))
            for a in arguments]


def _measured(monkeypatch, child=None):
    """A small run: four section pairs, the ends of both intervals, and short grids."""
    tt = [[bits(d), bits(0.0)] for d in (2396753.5, 2397758.5, 2469758.5, 2469812.5)]
    pairs = [{**base.pair_of(t, name, "section")} for t, name in zip(tt, ("s000", "s002", "s437", "s438"))]
    monkeypatch.setattr(base, "EXCHANGED_POSITIONS", (0, 3))
    monkeypatch.setattr(gen, "GRIDS", {"second": (2, 86400.0), "day": (1, 1.0)})
    monkeypatch.setattr(gen, "COURSE", ((2049, 6, 1), (2050, 6, 1), 100))
    child = child or FakeChild()
    held7 = {p["pair_id"]: v for p, v in zip(pairs, _sofa([base.in_order(p) for p in pairs]))}
    held3 = {(p["pair_id"], c): bits(child.hours(gen.FIRST, base.jd_ut_of(p)))
             for p in pairs for c, _, _ in gen.CONDITIONS}
    library = gen.Library({"empty_directory": "E", "data_files": "D"}, {gen.FIRST: None, gen.SECOND: "L"})
    m = gen.measure(pairs, held7, held3, library=library, readers=gen.Readers("w", 3, child), sofa=_sofa,
                    route_library="R")
    return m, held3


def test_the_run_finds_the_step_in_one_version_and_none_in_the_other(monkeypatch):
    m, held3 = _measured(monkeypatch)
    first, second = m["halvings"][gen.FIRST], m["halvings"][gen.SECOND]
    assert (first["2050"]["outcome"], first["2050"]["first_after_jd"]) == ("found", STEP_AT)
    assert first["1850"]["outcome"] == "found" and second["2050"]["outcome"] == "no_step"
    assert first["2050"]["change_seconds"] == pytest.approx(-0.127, abs=1e-6)
    rows = gen.r3_rows(m, gen.FIRST, held3)
    assert len(rows) == 2 * len(m["items"]) and sum("held_values" in r for r in rows) == 8
    assert all(r["same_bits_as_held"] for r in rows if "same_bits_as_held" in r)
    assert not all(r["same_bits_as_held"] for r in gen.r3_rows(m, gen.SECOND, held3) if "same_bits_as_held" in r)


def test_every_control_is_there_and_counted_from_the_bits(monkeypatch):
    m, _ = _measured(monkeypatch)
    rows = gen.r3_control_rows(m, gen.FIRST)
    n = len(m["items"])
    got = gen.control_summary(m, gen.FIRST, rows)
    assert got["rows_by_section"] == {"witnessed": 2 * n, "permuted": 2 * n, "exchanged": 4, "other_route": 4}
    assert got["rows_whose_bits_differ"] == {"witnessed": 0, "permuted": 0, "other_route": 0}
    assert got["witness"] == {"instants": n, "sources_as_asked": n, "values_differ": n}
    assert got["witnessed_processes_with_one_tidal_constant"] == {"files_absent": n, "files_present": n}
    second = gen.control_summary(m, gen.SECOND, gen.r3_control_rows(m, gen.SECOND))
    assert "other_route" not in second["rows_by_section"]
    assert sorted(r["read_at_position"] for r in rows if r["section"] == "permuted"
                  and r["condition"] == "files_absent") == list(range(n))


def test_a_file_condition_that_never_changed_shows_in_the_witness(monkeypatch):
    m, _ = _measured(monkeypatch, FakeChild(source=4))
    got = gen.control_summary(m, gen.FIRST, gen.r3_control_rows(m, gen.FIRST))["witness"]
    assert got["sources_as_asked"] == 0 and got["values_differ"] == 0


def test_a_moved_control_is_counted_and_not_refused(monkeypatch):
    m, _ = _measured(monkeypatch)
    key = next(iter(m["permuted"]))
    position, hours, tidal = m["permuted"][key]
    m["permuted"][key] = (position, bits(math.nextafter(gen.value_of(hours), 99.0)), tidal)
    m["witnessed"][key]["tidal"][1] = bits(-25.58)
    got = gen.control_summary(m, key[0], gen.r3_control_rows(m, key[0]))
    assert got["rows_whose_bits_differ"]["permuted"] == 1
    assert got["witnessed_processes_with_one_tidal_constant"][key[1]] == len(m["items"]) - 1


def test_the_civil_instants_are_formed_from_the_library_s_own_two_numbers(monkeypatch):
    m, _ = _measured(monkeypatch)
    rows = gen.civil_rows(m)
    assert len(rows) == 8
    row = rows[0]
    assert (row["civil_id"], row["version"], row["condition"]) == ("c20750320_0500", gen.FIRST, "files_absent")
    assert row["tt"] == row["ut1"] + row["time_difference_days"]
    item = next(i for i in m["items"] if i["instant_id"] == row["instant_id"])
    assert item["ut1_bits"] == [row["ut1_bits"], bits(0.0)] and item["tt_bits"] == [row["tt_bits"], bits(0.0)]


def test_a_child_of_another_version_another_call_or_a_used_nonce_is_refused(monkeypatch):
    for over, match in (({"version": "2.10.02"}, "reports"), ({"extra": True}, "calls were"),
                        ({"one_nonce": True}, "one child")):
        with pytest.raises(gen.Refusal, match=match):
            _measured(monkeypatch, FakeChild(**over))


def test_the_children_s_word_is_the_condition_s():
    library = gen.Library({"empty_directory": "E", "data_files": "D"}, {gen.FIRST: None, gen.SECOND: "L"})
    absent, present = (library.witnessed(gen.SECOND, c, 2451545.0) for c in ("files_absent", "files_present"))
    assert absent["library"] == "L" and absent["calls"][1]["args"] == [{"text": "E"}]
    assert [s["calls"][3]["args"][2] for s in (absent, present)] == [{"integer": 4}, {"integer": 2}]
    assert [c["function"] for c in absent["calls"]] == ["close", "set_ephe_path", "get_tid_acc", "calc_ut", "close",
                                                        "set_ephe_path", "get_tid_acc", "sidtime", "get_tid_acc"]


# --------------------------------------------------------------------------------------
# End to end, where the binding is present
# --------------------------------------------------------------------------------------

swe_present = importlib.util.find_spec("swisseph") is not None
EPHE = ROOT / "cache" / "ephe"


@pytest.mark.skipif(not (swe_present and EPHE.is_dir()), reason="needs the binding and the pinned data files")
def test_real_children_read_by_both_routes_the_same_bits(tmp_path):
    import swisseph

    (tmp_path / "empty").mkdir()
    (tmp_path / "work").mkdir()
    own = str(Path(swisseph.__file__).resolve())
    library = gen.Library({"empty_directory": str(tmp_path / "empty"), "data_files": str(EPHE.resolve())},
                          {gen.FIRST: None})
    readers = gen.Readers(str(tmp_path / "work"), 4, gen.run_child)
    jd = 2451545.0
    sources = []
    for condition, _, word in gen.CONDITIONS:
        plain, other, seen, warm, civil = readers.take([
            library.plain(gen.FIRST, condition, jd), library.plain(gen.FIRST, condition, jd, own),
            library.witnessed(gen.FIRST, condition, jd), library.warm(gen.FIRST, condition, [jd, jd + 1.0]),
            library.civil(gen.FIRST, condition, (2000, 1, 1), 12.0, jd)])
        assert plain == other
        assert 0.0 <= gen.value_of(gen.number_of(plain[1])) < 24.0
        assert gen.number_of(seen[7]) == gen.number_of(warm[2]) == gen.number_of(civil[4]) == gen.number_of(plain[1])
        assert civil[2] == {"bits": bits(jd)}
        assert seen[3]["sequence"][1]["integer"] & gen.SOURCE_BITS == word
        sources.append(seen[3]["sequence"][0])
        with_library = [dict(library.witnessed(gen.FIRST, condition, jd), library=own),
                        dict(library.civil(gen.FIRST, condition, (2000, 1, 1), 12.0, jd), library=own)]
        assert readers.take(with_library) == [seen, civil]
    assert sources[0] != sources[1]
    base.require_empty(tmp_path / "empty", "empty directory")
    base.require_empty(tmp_path / "work", "work directory")
