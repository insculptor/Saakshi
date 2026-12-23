"""Sidereal time's evidence, made up from end to end: a stand-in for each library and route, a small plan, the whole
command, and a checker of its own (``sidereal_time_checker.py``) that shares nothing with the generator.

⛔ No reading of a real library is made here. The stand-ins' formulas are invented, and resemble nothing."""

from __future__ import annotations

import copy
import hashlib
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "generators"), str(ROOT / "tests")]

import sidereal_time_checker as checker  # noqa: E402
import sidereal_time_evidence as gen  # noqa: E402

from saakshi.fixture import Generator  # noqa: E402

needs_compiler = pytest.mark.skipif(shutil.which("cc") is None, reason="no C compiler: the stand-ins cannot be built")
END = 2469807.5
IDENTITY = Generator(repo="r", script="generators/sidereal_time_evidence.py", commit="0" * 40, dirty=False)

#: The binding's stand-in: made-up numbers, with the shapes and the kept states of what it stands for.
BINDING = '''
import os
version = "2.10.03"
class Error(Exception): pass
S = {"path": None, "tidal": -3.5, "mode": 0, "delta": None, "leap": None}
def close(): S["mode"] = 0; S["path"] = None
def files(): return bool(S["path"]) and os.path.exists(os.path.join(S["path"], "planet.se1"))
def set_ephe_path(p): S["path"] = p; S["tidal"] = -2.5 if files() else -1.5
def get_tid_acc(): return S["tidal"]
def sidtime(jd): return (jd * 24.0657) % 24.0
def set_tid_acc(x): S["tidal"] = x
def set_sid_mode(mode, t0, ayan): S["mode"] = mode
def get_ayanamsa_ut(jd): return 20.0 + S["mode"]
def set_delta_t_userdef(x): S["delta"] = x
def deltat(jd): return 0.001 if S["delta"] is None else S["delta"]
def utc_to_jd(*instant):
    if S["leap"] is None: S["leap"] = os.path.exists(os.path.join(S["path"] or "/none", "seleapsec.txt"))
    return 5.0 + S["leap"], 5.0
def calc_ut(jd, body, word):
    source = 2 if word & 2 and files() else 4
    return (100.0 + source, 0.0, 0.0, 0.0, 0.0, 0.0), source
'''
#: The second version's stand-in: another made-up course, called by the same signatures as the real one.
LIBRARY = r'''
#include <math.h>
#include <stdio.h>
#include <string.h>
static char path[4096]; static double tidal = -3.5, delta = 0.0; static int mode = 0, delta_set = 0, leap = -1;
static int holds(const char *n) { char t[5000]; FILE *f; if (!path[0]) return 0; snprintf(t, 5000, "%s/%s", path, n);
  f = fopen(t, "r"); if (f) fclose(f); return f != 0; }
void swe_close(void) { mode = 0; path[0] = 0; }
void swe_set_ephe_path(const char *p) { strcpy(path, p); tidal = holds("planet.se1") ? -2.5 : -1.5; }
double swe_get_tid_acc(void) { return tidal; }
void swe_set_tid_acc(double x) { tidal = x; }
double swe_sidtime(double jd) { return fmod(jd * 24.0657 + 0.001, 24.0); }
int swe_calc_ut(double jd, int body, int word, double *xx, char *e) { int s = (word & 2) && holds("planet.se1") ? 2 : 4;
  if (body < 0) { strcpy(e, "no such body"); return -1; }
  memset(xx, 0, 6 * sizeof *xx); xx[0] = 100.0 + s; return s; }
void swe_set_sid_mode(int m, double a, double b) { mode = m; }
double swe_get_ayanamsa_ut(double jd) { return 20.0 + mode; }
void swe_set_delta_t_userdef(double x) { delta = x; delta_set = 1; }
double swe_deltat(double jd) { return delta_set ? delta : 0.001; }
int swe_utc_to_jd(int y, int m, int d, int h, int i, double s, int g, double *r, char *e) {
  if (leap < 0) leap = holds("seleapsec.txt"); r[0] = 5.0 + leap; r[1] = 5.0; return 0; }
char *swe_version(char *s) { return strcpy(s, "2.10.04"); }
'''
SOFA_H = "double iauGst06a(double,double,double,double);double iauEra00(double,double);\n" \
         "double iauGmst06(double,double,double,double);double iauEe06a(double,double);\n"
SOFA_C = '#include <math.h>\n#include "sofa.h"\n' \
         "double iauGst06a(double a,double b,double c,double d){return fmod(a+b+1e-3*(c+d),6.0);}\n" \
         "double iauEra00(double a,double b){return 1.0;}double iauGmst06(double a,double b,double c,double d){return 2.0;}\n" \
         "double iauEe06a(double a,double b){return 3.0;}\n"


def line(name, day, fraction, offset=0.0008):
    a, b = day, fraction - offset
    return json.dumps({"id": name, "ut1_parts_bits": [gen.bits(a), gen.bits(b)],
                       "tt_parts_bits": [gen.bits(day), gen.bits(fraction)], "jd_ut1_bits": gen.bits(a + b)},
                      separators=(",", ":")) + "\n"


PLAN = "".join([line("s000", 2396753.5, 0.0), line("s001", 2396770.5, 0.25), line("d19000601_0000", 2415171.5, 0.0),
                line("d19000601_0030", 2415171.5, 1 / 48), line("s253", 2444820.5, 1e-9), line("s254", 2445820.5, 0.5),
                line("s437", 2469700.5, 0.0), line("s438", 2469807.5, 0.0), line("s439", 2469807.5, 0.0009),
                line("d21000601_2330", 2488221.5, 47 / 48), line("s506", 2506351.5, 0.0)])
CHARTS = line("W14", 2478935.75, 0.0, 0.002) + line("W15", 2502920.5, 0.0, 0.003)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    """Everything the command is given, made up; and the arguments that name it."""
    if shutil.which("cc") is None:
        pytest.skip("no C compiler: the stand-ins cannot be built")
    at = tmp_path_factory.mktemp("world")
    for name in ("plans", "ephe", "binding", "sofa/lib", "second"):
        (at / name).mkdir(parents=True)
    (at / "plans" / "sidereal-time-plan.v1.jsonl").write_text(PLAN, encoding="utf-8")
    (at / "plans" / "sidereal-time-charts.v1.jsonl").write_text(CHARTS, encoding="utf-8")
    (at / "ephe" / "planet.se1").write_text("made up")
    (at / "binding" / "swisseph.py").write_text(BINDING)
    (at / "second" / "swe.c").write_text(LIBRARY)
    (at / "sofa" / "sofa.h").write_text(SOFA_H)
    (at / "sofa" / "sofa.c").write_text(SOFA_C)
    for command in (["cc", "-shared", "-fPIC", "-w", "-o", "second/libswe.so", "second/swe.c", "-lm"],
                    ["cc", "-c", "-o", "sofa/sofa.o", "sofa/sofa.c"], ["ar", "rcs", "sofa/lib/libsofa_c.a", "sofa/sofa.o"]):
        subprocess.run(command, cwd=at, check=True)
    for name in ("archive", "tarball", "licence", "terms"):
        (at / name).write_text(name)
    (at / "record.json").write_text(json.dumps({
        "archive_sha256": digest(at / "archive"), "library_sha256": digest(at / "second" / "libswe.so"), "compiler": "cc",
        "target": "make libswe.so", "commands": ["cc -shared"], "sources": []}))
    return at


@pytest.fixture(scope="module")
def stand_ins(world):
    """⛔ Both routes, the pins and the generator's identity, replaced: from here on no real library can answer."""
    with pytest.MonkeyPatch.context() as patch:
        found = "import swisseph as swe"
        assert gen._CHILD.count(found) == 1
        patch.setattr(gen, "_CHILD", gen._CHILD.replace(
            found, f"sys.path.insert(0, {str(world / 'binding')!r}); import swisseph as swe"))
        patch.setattr(gen, "PLANS", {
            part: (f"validation/convention/{name}", digest(world / "plans" / name), count) for part, name, count in (
                ("pairs", "sidereal-time-plan.v1.jsonl", 11), ("charts", "sidereal-time-charts.v1.jsonl", 2))})
        patch.setattr(gen, "generator_for", lambda _script: IDENTITY)
        patch.setattr(gen, "SECOND_LIBRARY_SHA256", digest(world / "second" / "libswe.so"))
        patch.setitem(gen.transition.SECOND_ARCHIVE, "sha256", digest(world / "archive"))
        patch.setattr(gen.grid, "require_binding", lambda: ("2.10.03", "2.10.3.2"))
        patch.setattr(gen.grid, "require_data_directory", lambda _d: {
            "directory_contents_verified": True, "files": [{"dataset": "planet.se1", "sha256": "1" * 64}]})
        patch.setattr(gen.base, "read_build", lambda _b, _s: {"archive_sha256": "2" * 64, "cflags": "-O"})
        for name, file in (("TARBALL", "tarball"), ("LICENCE", "licence"), ("TERMS_PAGE", "terms")):
            patch.setattr(gen.base, f"{name}_SHA256", digest(world / file))
        yield world


def arguments(world, out, **changed):
    given = {"--plans": world / "plans", "--ephe-path": world / "ephe", "--sofa-build": world / "sofa",
             "--sofa-source": world / "sofa", "--sofa-tarball": world / "tarball", "--licence": world / "licence",
             "--terms-page": world / "terms", "--second-archive": world / "archive",
             "--second-library": world / "second" / "libswe.so", "--second-record": world / "record.json",
             "--section-end-bits": gen.bits(END), "--row-names": "ROW-A,ROW-B", "--out": out, "--workers": 8}
    given.update({"--" + k.replace("_", "-"): v for k, v in changed.items()})
    return [str(x) for pair in given.items() for x in pair]


@pytest.fixture(scope="module")
def emitted(stand_ins, tmp_path_factory):
    out = tmp_path_factory.mktemp("made") / "run-1"
    assert gen.main(arguments(stand_ins, out)) == 0
    return out


def findings(emitted, stand_ins):
    return checker.check(emitted, stand_ins / "plans", END)


# --- the whole command, over stand-ins ---------------------------------------------------


def test_the_eight_files_hold_what_they_must(emitted, stand_ins):
    assert findings(emitted, stand_ins) == []


def test_two_runs_give_the_same_bytes(emitted, stand_ins, tmp_path):
    assert gen.main(arguments(stand_ins, tmp_path / "run-2", workers=3)) == 0
    names = sorted(p.relative_to(emitted) for p in emitted.rglob("*") if p.is_file())
    assert len(names) == 8 and names == sorted(p.relative_to(tmp_path / "run-2") for p in (tmp_path / "run-2").rglob("*")
                                               if p.is_file())
    assert all((emitted / n).read_bytes() == (tmp_path / "run-2" / n).read_bytes() for n in names)


def test_the_sections_the_routes_and_the_counts(emitted):
    first, rows = checker.load(emitted / checker.GRID / "sidereal-time-2.10.03.jsonl")
    # The one number just below the end stands inside; the one just above it beyond.
    assert {r["epoch_id"]: r["section"] for r in rows if r["epoch_id"] in ("s438", "s439")} == {
        "s438": "sidereal_time", "s439": "sidereal_time_beyond"}
    assert first["request"]["rows"] == {"sidereal_time": 8, "sidereal_time_beyond": 3}
    assert first["budget_row"] == "ROW-B" and first["request"]["section_end_ut1_bits"] == "4142d7d7c0000000"
    second, others = checker.load(emitted / checker.GRID / "sidereal-time-2.10.04.jsonl")
    assert {r["section"] for r in others} == {"sidereal_time"} and "section_end_ut1_bits" not in second["request"]
    assert [r["values_bits"] for r in rows] != [r["values_bits"] for r in others]
    for version in ("2.10.03", "2.10.04"):
        _head, calls = checker.load(emitted / checker.RECORDS / f"sidereal-time-controls-{version}.jsonl")
        assert len(calls) == 11 + 5 and sum(len(checker.readings(r["calls"])) for r in calls) == 11 * 4 + 5 + 2
    # With the whole plan: the readings of the controls, the judged run and the Moon's two aside.
    assert 3 * 651 + 5 == 1958


def test_nothing_of_the_machine_or_of_the_command_line_is_in_a_file(emitted, stand_ins):
    text = "".join(p.read_text(encoding="utf-8") for p in emitted.rglob("*.jsonl"))
    assert str(stand_ins) not in text and "/tmp" not in text
    assert text.count("ROW-A") == 1 and text.count("ROW-B") == 2


def test_the_states_are_told_as_they_were_found(emitted):
    _head, rows = checker.load(emitted / checker.RECORDS / "library-state-2.10.04.jsonl")
    assert {r["state"]: r["outcome"] for r in rows} == {
        "sidereal_mode": "dropped", "user_defined_delta_t": "survives", "tidal_acceleration": "changed",
        "leap_second_table": "survives"}
    tidal = next(r for r in rows if r["state"] == "tidal_acceleration")
    assert tidal["set_by"] == "set_tid_acc, or implicitly by a path"
    # The table was invented, and the record says so.
    assert "invented day 20200630" in next(r for r in rows if r["state"] == "leap_second_table")["set_by"]


def test_the_word_that_came_back_is_written_as_it_came(stand_ins, tmp_path, monkeypatch):
    """A library that adds a bit to its word: the bit stands in every record, and the source is still read."""
    (tmp_path / "swisseph.py").write_text(BINDING.replace("0.0), source", "0.0), 256 + source"))
    monkeypatch.setattr(gen, "_CHILD", gen._CHILD.replace(str(stand_ins / "binding"), str(tmp_path)))
    assert gen.main(arguments(stand_ins, tmp_path / "out")) == 0
    _head, rows = checker.load(tmp_path / "out" / C1)
    assert [c["ret"] for r in rows for _x, c in checker.readings(r["calls"]) if c["c"] == "K4w"] == [258, 260]


def test_both_versions_states_are_said_and_a_difference_shows(stand_ins, tmp_path, monkeypatch, capsys):
    def said():
        lines = [x.split(" ", 2) for x in capsys.readouterr().err.splitlines() if x.startswith("state 2")]
        return [[rest for _s, v, rest in lines if v == version] for version in ("2.10.03", "2.10.04")]
    assert gen.main(arguments(stand_ins, tmp_path / "same")) == 0
    first, second = said()
    assert first == second and len(first) == 4
    # A first version whose first ephemeris moves the constant, and whose close keeps the mode.
    (tmp_path / "swisseph.py").write_text(BINDING.replace("def calc_ut(jd, body, word):", (
        "def calc_ut(jd, body, word):\n    S['tidal'] = -7.0")).replace('S["mode"] = 0; ', ""))
    monkeypatch.setattr(gen, "_CHILD", gen._CHILD.replace(str(stand_ins / "binding"), str(tmp_path)))
    assert gen.main(arguments(stand_ins, tmp_path / "other")) == 0
    first, second = said()
    assert [a == b for a, b in zip(first, second)] == [False, True, False, True]
    assert "survives" in first[0] and first[2].endswith("implicitly by a path, or implicitly by an ephemeris consulted")


def test_an_outcome_is_one_of_three_or_refuses():
    assert [gen.outcome("a", "a", "b", x) for x in "abc"] == ["dropped", "survives", "changed"]
    assert gen.outcome("a", "c", "b", "c") == "changed"
    for started, opened in ("ba", "ab"):
        with pytest.raises(gen.Refusal):
            gen.outcome(started, opened, "b", "a")


# --- the checker sees what is wrong --------------------------------------------------------


def _edit(path, change):
    lines = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()]
    change(lines)
    path.write_text("".join(json.dumps(x) + "\n" for x in lines), encoding="utf-8")


def _process(lines, name, run=None):
    return next(x for x in lines[1:] if x.get("process") == name and x.get("run") == run)["calls"]


def _bump(calls, n, member="out"):
    calls[n][-1][member] = gen.bits(gen.unbits(calls[n][-1][member]) + 1e-9)


def _swap(lines, a, b, member):
    lines[a][member], lines[b][member] = lines[b][member], lines[a][member]


V1, V2 = f"{checker.GRID}/sidereal-time-2.10.03.jsonl", f"{checker.GRID}/sidereal-time-2.10.04.jsonl"
C1, C2 = (f"{checker.RECORDS}/sidereal-time-controls-{v}.jsonl" for v in ("2.10.03", "2.10.04"))
F1 = f"{checker.RECORDS}/sidereal-time-faults-2.10.03.jsonl"
S2 = f"{checker.RECORDS}/sidereal-time-survey-2.10.04.jsonl"

MISTAKES = {
    "a row missing": (V1, lambda x: x.pop(3), "rows:"),
    "a row doubled": (V2, lambda x: x.insert(3, x[3]), "rows:"),
    "two rows out of order": (V1, lambda x: x.insert(2, x.pop(3)), "rows:"),
    "a row in the other section": (V1, lambda x: x[8].update(section="sidereal_time_beyond"), "rows:"),
    "a value in degrees": (V1, lambda x: x[1].update(unit="degree"), "rows:"),
    "a row's read-back of another call": (V1, lambda x: x[4]["state_read_back"].update(value_bits=gen.bits(-9.0)), "K8:"),
    "a value that is not its call's": (V2, lambda x: _swap(x, 1, 2, "values_bits"), "row is not"),
    "the built order moved one": (C1, lambda x: _bump(_process(x, "K3p"), 4), "K3p:"),
    "a fresh process moved": (C2, lambda x: _bump(_process(x, "K3f-s253"), 0), "K3f:"),
    "the data files moved it": (C1, lambda x: _bump(_process(x, "K4"), 7), "K4:"),
    "a read-back moved in K4": (C1, lambda x: _bump(_process(x, "K4"), 8), "K4:"),
    "one source for the Moon": (C1, lambda x: _process(x, "K4")[1][-1].update(ret=4), "K4w:"),
    "one value for the Moon": (C2, lambda x: _process(x, "K4")[1][-1].update(out=_process(x, "K4w")[1][-1]["out"]), "K4w:"),
    "the exchange did nothing": (C1, lambda x: _process(x, "K6x")[0][-1].update(out=_process(x, "K3f-s000")[0][-1]["out"]),
                                 "K6x:"),
    "the exchange never handed over": (C1, lambda x: _process(x, "K6x")[0].__setitem__(1, _process(x, "K3f-s000")[0][1]),
                                       "replay K6x"),
    "a second opening left out": (C1, lambda x: _process(x, "K4").pop(3), "replay K4:"),
    "a read-back left out": (C1, lambda x: _process(x, "judged").pop(1), "replay judged"),
    "a function outside the list": (C1, lambda x: _process(x, "judged").append(["set_tid_acc", gen.bits(1.0)]), "replay"),
    "a word where none comes back": (C1, lambda x: _process(x, "judged")[0][-1].update(ret=4), "replay judged"),
    "a control paired with another row": (C1, lambda x: _process(x, "K3f-s253")[0][-1].update(
        row=_process(x, "K3f-s000")[0][-1]["row"]), "replay K3f"),
    "a process missing": (C2, lambda x: x.remove(next(r for r in x[1:] if r["process"] == "K4w")), "form:"),
    "another configuration": (V1, lambda x: x[0]["oracle"]["called_via"].update(version="2.10.3.1"), "head:"),
    "a build under the wrong name": (C2, lambda x: x[0]["oracle"]["called_via"].update(version="0" * 64), "head:"),
    "another host": (F1, lambda x: x[0]["oracle"]["host"].update(python="3"), "head:"),
    "the other version compared": (V2, lambda x: x[0]["classification"].update(
        sidereal_time={"class": "tolerance", "band": 0.0, "unit": "degree"}), "head:"),
    "the model's scales exchanged": (checker.MODEL, lambda x: x[5].update(
        ut1_parts_bits=x[5]["tt_parts_bits"], tt_parts_bits=x[5]["ut1_parts_bits"]), "model:"),
    "a model row without its unit": (checker.MODEL, lambda x: x[5].pop("unit"), "model:"),
    "a word that the survey does not hold": (S2, lambda x: x.pop(), "survey:"),
    "a word read as the other source": (S2, lambda x: x[4].update(ephemeris_requested="moshier"), "survey:"),
    "a chart's row missing": (checker.MODEL, lambda x: x.pop(), "model:"),
    "the clean run is not clean": (F1, lambda x: _bump(_process(x, "K3p", "clean"), 1), "faults: clean"),
    "a fault left out": (F1, lambda x: x.__setitem__(slice(None), [r for r in x if r.get("run") != "pairs_exchanged"]),
                         "faults:"),
}


@pytest.mark.parametrize("name", MISTAKES)
def test_the_checker_finds(name, emitted, stand_ins, tmp_path):
    shutil.copytree(emitted, tmp_path / "out")
    file, change, start = MISTAKES[name]
    _edit(tmp_path / "out" / file, change)
    said = findings(tmp_path / "out", stand_ins)
    assert any(re.sub(r"^2\.10\.0\d: ", "", s).startswith(start) for s in said), said


@pytest.mark.parametrize("run, by", [("tt_for_ut1", "tt_for_ut1 is not found by replay judged"),
                                     ("pairs_exchanged", "pairs_exchanged is not found by row is not"),
                                     ("condition_never_changed", "condition_never_changed is not found by replay K4:")])
def test_a_planted_fault_that_was_never_planted_is_seen(run, by, emitted, stand_ins, tmp_path):
    """The clean run under a fault's name: the checker must miss the fault, or it finds nothing by it."""
    shutil.copytree(emitted, tmp_path / "out")

    def change(lines):
        clean = [r for r in lines[1:] if r["run"] == "clean"]
        lines[:] = [r for r in lines if r.get("run") != run] + [{**copy.deepcopy(r), "run": run} for r in clean]
    _edit(tmp_path / "out" / F1, change)
    assert any(by in s for s in findings(tmp_path / "out", stand_ins))


def test_each_planted_fault_is_written_as_it_was_made(emitted):
    head, rows = checker.load(emitted / F1)
    assert {r["run"] for r in rows} == set(gen.FAULTS) and head["programs"].keys() == {"first"}
    plan = {p["epoch_id"]: p["instant"]["jd_bits"] for p in rows if p["run"] == "clean" and "epoch_id" in p}
    judged = {run: next(r for r in rows if r["run"] == run and r.get("process") == "judged") for run in gen.FAULTS}
    handed = {run: [c[1] for c in r["calls"] if c[0] == "sidtime"] for run, r in judged.items()}
    assert handed["clean"] == handed["pairs_exchanged"] == list(plan.values())
    assert not set(handed["tt_for_ut1"]) & set(plan.values())
    # Each row keeps the planned instant, whatever was handed over.
    assert all(r["instant"]["jd_bits"] == plan[r["epoch_id"]] for r in rows if "epoch_id" in r)
    k4 = {run: next(r for r in rows if r["run"] == run and r.get("process") == "K4") for run in gen.FAULTS}
    assert [head["prologues"][k4[r]["pre"]][1][1] for r in gen.FAULTS] == ["pinned"] * 3 + ["empty"]
    assert k4["condition_never_changed"]["calls"][3] == ["set_ephe_path", "empty"]
    assert {c["f"] for _x, c in checker.readings(k4["condition_never_changed"]["calls"])} == {"present"}


# --- the plan --------------------------------------------------------------------------------


def test_a_plan_is_held_to_its_form():
    good = gen.pairs_of(PLAN.encode())
    assert [p.id for p in good][:3] == ["s000", "s001", "d19000601_0000"] and good[0].jd == 2396753.5 - 0.0008
    lines = PLAN.splitlines(keepends=True)
    first = json.loads(lines[0])
    bad = {
        "not the sum": json.dumps({**first, "jd_ut1_bits": first["tt_parts_bits"][0]}) + "\n",
        "one number": json.dumps({**first, "tt_parts_bits": first["ut1_parts_bits"]}) + "\n",
        "does not ascend": lines[1] + lines[0],
        "form": json.dumps({**first, "value": 1}) + "\n",
        "one member twice": lines[0].replace('"id":"s000"', '"id":"s000","id":"s000"'),
        "holds the id s000 twice": lines[0] + lines[1].replace("s001", "s000"),
    }
    for match, text in bad.items():
        with pytest.raises(gen.Refusal, match=match):
            gen.pairs_of(text.encode())
    for doubled in (lines[0] * 2,):
        with pytest.raises(gen.Refusal):
            gen.pairs_of(doubled.encode())
    exchanged = {**first, "ut1_parts_bits": first["tt_parts_bits"], "tt_parts_bits": first["ut1_parts_bits"]}
    with pytest.raises(gen.Refusal, match="not the sum"):
        gen.pairs_of(json.dumps(exchanged).encode())


def test_a_plan_of_another_count_refuses(stand_ins, monkeypatch):
    path, sha, count = gen.PLANS["pairs"]
    monkeypatch.setitem(gen.PLANS, "pairs", (path, sha, count + 1))
    with pytest.raises(gen.Refusal, match="has 11 lines, not 12"):
        gen.read_plans(stand_ins / "plans")


def test_a_pair_at_the_end_itself_stands_beyond_it():
    pairs = gen.pairs_of(PLAN.encode())
    library = gen.Library("2.10.03", {"binding": "pyswisseph", "version": "2.10.3.2"}, None)
    run = gen.Readings(gen.Session(library, {}, ".", 1), pairs, pairs[8].jd)
    assert [run.section(p) for p in pairs[7:10]] == ["sidereal_time", "sidereal_time_beyond", "sidereal_time_beyond"]


def test_the_plans_written_here_are_the_stated_ones():
    text = (ROOT / "generators" / "sidereal_time_evidence.py").read_text(encoding="utf-8")
    for stated in ("7b1a0c685355091428cb100ae41e4f17d02826634781de7436ea515e1f94b768",
                   "bc73306a58b214e62dc5a44a30469b17d5ffc1f7f963e23bcc7039af950143ba",
                   "5795e52d9a151316a1d6b2f5199a3c6b043d51a2402873712f1d08adeaea273a"):
        assert text.count(stated) == 1


def test_the_keys_of_two_versions_and_routes_never_meet():
    jd = gen.bits(2451545.0)
    keys = {gen.Library(v, {"binding": b, "version": n}, None).key(jd) for v, b, n in (
        ("2.10.03", "pyswisseph", "2.10.3.2"), ("2.10.04", "ctypes", "a"), ("2.10.04", "ctypes", "b"),
        ("2.10.03", "ctypes", "a"))}
    assert len(keys) == 4


# --- what refuses, and leaves nothing ---------------------------------------------------------


@pytest.mark.parametrize("changed, said", [
    ({"section_end_bits": "2469807.5"}, "16 lower-case"), ({"row_names": "ONE"}, "two different names"),
    ({"row_names": "ONE,ONE"}, "two different names"), ({"workers": 0}, "children at once"),
    ({"section_end_bits": "7ff0000000000000"}, "16 lower-case"),
    ({"section_end_bits": gen.bits(1.0)}, "the sections read are")])
def test_what_the_command_refuses(changed, said, stand_ins, tmp_path, capsys):
    assert gen.main(arguments(stand_ins, tmp_path / "out", **changed)) == 2
    assert said in capsys.readouterr().err and not (tmp_path / "out").exists()


@pytest.mark.parametrize("name, said", [("tarball", "distribution"), ("licence", "licence text"), ("terms", "terms page"),
                                        ("archive", "archive is not the pinned one"),
                                        ("plans/sidereal-time-plan.v1.jsonl", "plan of the pairs has the digest"),
                                        ("plans/sidereal-time-charts.v1.jsonl", "plan of the charts has the digest"),
                                        ("second/libswe.so", "library is not the one")])
def test_a_file_that_is_not_the_pinned_one_refuses(name, said, stand_ins, tmp_path, capsys):
    shutil.copytree(stand_ins, tmp_path / "w")
    with (tmp_path / "w" / name).open("ab") as fh:
        fh.write(b"\n")
    assert gen.main(arguments(tmp_path / "w", tmp_path / "out")) == 2
    assert said in capsys.readouterr().err and not (tmp_path / "out").exists()


def test_another_library_with_a_record_of_its_own_refuses(stand_ins, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(gen, "SECOND_LIBRARY_SHA256", "0" * 64)
    assert gen.main(arguments(stand_ins, tmp_path / "out")) == 2
    assert "library is not the pinned one" in capsys.readouterr().err


def test_an_output_that_exists_or_lies_in_a_repository_refuses(stand_ins, tmp_path, capsys):
    (tmp_path / "there").mkdir()
    (tmp_path / "repo" / ".git").mkdir(parents=True)
    for out, said in ((tmp_path / "there", "exists"), (tmp_path / "repo" / "out", "inside a repository")):
        assert gen.main(arguments(stand_ins, out)) == 2
        assert said in capsys.readouterr().err


def test_a_dirty_tree_refuses(stand_ins, tmp_path, monkeypatch, capsys):
    def dirty(_script):
        raise RuntimeError("the working tree is dirty")
    monkeypatch.setattr(gen, "generator_for", dirty)
    assert gen.main(arguments(stand_ins, tmp_path / "out")) == 2
    assert "dirty" in capsys.readouterr().err and not (tmp_path / "out").exists()


@pytest.mark.parametrize("find, put, said", [
    ("return (jd * 24.0657) % 24.0", "return 24.0", "outside [0, 24)"),
    ("return (jd * 24.0657) % 24.0", "return float('nan')", "not a finite number"),
    ("return (jd * 24.0657) % 24.0", "return (1.0, 4)", "not a finite number"),
    ("return (jd * 24.0657) % 24.0", "raise Error('it stopped')", "raised: it stopped"),
    ('version = "2.10.03"', 'version = "2.10.02"', "reports '2.10.02'")])
def test_a_library_that_answers_otherwise_refuses(find, put, said, stand_ins, tmp_path, monkeypatch, capsys):
    assert BINDING.count(find) == 1
    (tmp_path / "swisseph.py").write_text(BINDING.replace(find, put))
    monkeypatch.setattr(gen, "_CHILD", gen._CHILD.replace(str(stand_ins / "binding"), str(tmp_path)))
    assert gen.main(arguments(stand_ins, tmp_path / "out")) == 2
    assert said in capsys.readouterr().err and not (tmp_path / "out").exists()


def test_a_child_that_wrote_another_call_or_was_not_fresh_refuses(stand_ins, tmp_path, monkeypatch, capsys):
    for find, put, said in (("written = [function]", "written = ['x']", "asked for"),
                            ('fresh = "swisseph" not in sys.modules', "fresh = False", "before it was asked"),
                            ("os.urandom(16).hex()", "'one'", "from one child")):
        with monkeypatch.context() as patch:
            assert gen._CHILD.count(find) == 1
            patch.setattr(gen, "_CHILD", gen._CHILD.replace(find, put))
            assert gen.main(arguments(stand_ins, tmp_path / "out")) == 2
            assert said in capsys.readouterr().err


def test_the_model_s_two_runs_must_agree():
    pairs, count = gen.pairs_of(PLAN.encode()), iter("12")

    def run(given):
        return [{gen.MODEL: gen.bits(float(next(count)))}] * len(given)
    with pytest.raises(gen.Refusal, match="same bits"):
        gen.model_rows(pairs, run)


def test_the_file_says_nothing_of_who_reads_it():
    for name in ("generators/sidereal_time_evidence.py", "tests/sidereal_time_checker.py", "tests/test_sidereal_time_evidence.py"):
        text = (ROOT / name).read_text(encoding="utf-8")
        assert not re.search(r"\bO1[2-5]\d\b|\bADR-|\bRFC-", text), name
