"""Mercury's apparent geocentric states at the two stencil points around each lattice instant: the instants formed
by one declared reading, every part's bits written, read twice.

⭐ No network: the geocentric grid's synthetic service answers.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import math
import sys
from fractions import Fraction
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.dont_write_bytecode = True


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


s = _load("r1_rate_stencil", ROOT / "generators" / "r1_rate_stencil.py")
grid = s.grid
helpers = _load("r1_geocentric_vectors_test_helpers_s", ROOT / "tests" / "test_r1_geocentric_vectors.py")
frame = _load("r7_frame_of_date_for_stencil", ROOT / "generators" / "r7_frame_of_date.py")

from saakshi.fixture import Generator, bits  # noqa: E402

IDENTITY = Generator(repo="github.com/insculptor/Saakshi", script=s.SCRIPT, commit="0" * 40)
H = 2.0 ** -8


def _lattice_file(tmp_path, ks, *, bad_bits=False, name="w.jsonl"):
    values = []
    for k in ks:
        jd = k / 16
        values.append({"jd_tdb": jd, "jd_tdb_bits": bits(jd) if not bad_bits else bits(jd + 1.0),
                       "civil_tdb": "x", "reasons": [f"window:s:{k // 34}"]})
    header = {"record": "header", "request": {"instants": {"rule": "every TDB Julian day k/16", "count": len(values),
                                                           "set_sha256": "f" * 64, "values": values}}}
    path = tmp_path / name
    path.write_text(json.dumps(header) + "\n" + json.dumps({"record": "row", "jd_tdb": values[0]["jd_tdb"]}) + "\n")
    return path, hashlib.sha256(path.read_bytes()).hexdigest()


K0 = 2461096 * 16 + 3  # 2461096.1875, S-16's first instant


def test_the_lattice_is_read_by_its_digest_and_every_instant_is_a_sixteenth(tmp_path):
    path, digest = _lattice_file(tmp_path, range(K0, K0 + 34))
    found = s.lattice(path, digest)
    assert [p.jd for p in found] == [k / 16 for k in range(K0, K0 + 34)]
    with pytest.raises(s.Refusal, match="sha256"):
        s.lattice(path, "0" * 64)
    bad, digest = _lattice_file(tmp_path, range(K0, K0 + 3), bad_bits=True, name="b.jsonl")
    with pytest.raises(s.Refusal, match="pattern"):
        s.lattice(bad, digest)


def test_a_lattice_that_repeats_or_goes_back_is_refused(tmp_path):
    for name, ks in (("r.jsonl", [K0, K0 + 1, K0 + 1]), ("d.jsonl", [K0 + 1, K0])):
        path, digest = _lattice_file(tmp_path, ks, name=name)
        with pytest.raises(s.Refusal, match="not after"):
            s.lattice(path, digest)


def test_an_instant_that_is_not_a_sixteenth_is_refused(tmp_path):
    path, digest = _lattice_file(tmp_path, [K0])
    text = path.read_text().replace(json.dumps(K0 / 16), json.dumps(K0 / 16 + H)).replace(
        bits(K0 / 16), bits(K0 / 16 + H))
    path.write_text(text)
    with pytest.raises(s.Refusal, match="sixteenth"):
        s.lattice(path, hashlib.sha256(path.read_bytes()).hexdigest())


@pytest.mark.parametrize("reading", s.SPLITS)
def test_each_stencil_point_is_the_parent_split_with_the_step_added_to_its_fraction(tmp_path, reading):
    path, digest = _lattice_file(tmp_path, range(K0, K0 + 34))
    found = s.lattice(path, digest)
    points = s.stencil(found, reading=reading)
    assert len(points) == 2 * len(found)
    by_parent = {}
    for p in points:
        by_parent.setdefault(p.parent_bits, {})[p.side] = p
    for parent in found:
        day, fraction = s.READINGS[reading]["split"](parent.jd)
        assert Fraction(day) + Fraction(fraction) == Fraction(parent.jd)
        plus, minus = by_parent[bits(parent.jd)]["plus"], by_parent[bits(parent.jd)]["minus"]
        assert (plus.tt_parts, minus.tt_parts) == ((day, fraction + H), (day, fraction - H))
        assert plus.parent_parts == minus.parent_parts == (day, fraction)
        # ⭐ The key is the exact sum of the two parts; the divisor is the represented difference, never 2h.
        assert Fraction(plus.jd_tdb) == Fraction(day) + Fraction(fraction + H)
        assert plus.delta_t == minus.delta_t == (fraction + H) - (fraction - H)
    keys = [p.jd_tdb for p in points]
    assert keys == sorted(keys) and len(set(keys)) == len(keys)


def test_the_three_splits_name_different_parts_for_one_instant():
    jd = K0 / 16
    assert s.READINGS["lattice-as-tt:floor"]["split"](jd) == (2461096.0, 0.1875)
    assert s.READINGS["lattice-as-tt:half-day"]["split"](jd) == (2461095.5, 0.6875)
    assert s.READINGS["lattice-as-tt:whole"]["split"](jd) == (jd, 0.0)


def test_parts_whose_sum_is_not_exact_are_refused():
    with pytest.raises(s.Refusal, match="do not sum exactly"):
        s.exact_sum(2461096.0, 2.0 ** -40, what="a test instant")  # the sum needs 62 bits
    with pytest.raises(s.Refusal, match="256th"):
        s.exact_sum(2461096.0, 2.0 ** -10, what="a test instant")  # exact, but finer than the echo holds
    assert s.exact_sum(2461096.0, 0.1875 + H, what="a test instant") == 2461096.19140625


def test_the_pair_difference_is_the_represented_one_never_twice_the_step():
    plus, minus, delta = s.pair(0.123456789)
    assert (plus, minus) == (0.123456789 + H, 0.123456789 - H)
    assert delta == plus - minus and delta != 2 * H  # ⭐ the poison: this fraction's represented difference is not 2h
    assert s.pair(0.1875) == (0.1875 + H, 0.1875 - H, 2 * H)


def test_an_unknown_reading_is_refused(tmp_path):
    path, digest = _lattice_file(tmp_path, [K0])
    with pytest.raises(s.Refusal, match="reading"):
        s.stencil(s.lattice(path, digest), reading="lattice-as-tdb")


def test_the_plan_asks_mercury_alone_with_light_time_and_stellar_aberration(tmp_path):
    path, digest = _lattice_file(tmp_path, range(K0, K0 + 204))
    points = s.stencil(s.lattice(path, digest), reading="lattice-as-tt:floor")
    requests = s.plan(points)
    assert {(r["target"]["command"], r["correction"]) for r in requests} == {("199", "LT+S")}
    assert [len(r["instants"]) for r in requests] == [75, 75, 75, 75, 75, 33]
    assert all(r["query"]["CENTER"] == "'500@399'" and r["query"]["TIME_TYPE"] == "'TDB'" for r in requests)


@pytest.fixture
def stand_ins(monkeypatch):
    service = helpers.FakeService()
    monkeypatch.setattr(s, "retrieve", service)
    monkeypatch.setattr(s, "generator_for", lambda script: IDENTITY)
    monkeypatch.setattr(s.time, "sleep", lambda x: None)
    return service


def _emit(tmp_path, path, digest, name, *extra):
    out = tmp_path / name
    s.main(["--lattice", str(path), "--lattice-sha256", digest, "--reading", "lattice-as-tt:floor", "--out", str(out),
            "--cache", str(tmp_path / "cache"), "--budget-row", "placeholder-row", *extra])
    return out


def test_the_second_emission_reads_the_cache_and_writes_the_same_values(stand_ins, tmp_path):
    path, digest = _lattice_file(tmp_path, range(K0, K0 + 40))
    live = _emit(tmp_path, path, digest, "live")
    sent = len(stand_ins.calls)
    again = _emit(tmp_path, path, digest, "again", "--from-cache")
    assert sent == math.ceil(80 / 75) and len(stand_ins.calls) == sent
    assert (live / s.VALUES_PATH).read_bytes() == (again / s.VALUES_PATH).read_bytes()
    lines = [json.loads(x) for x in (live / s.VALUES_PATH).read_text().splitlines()]
    header, rows = lines[0], lines[1:]
    assert header["budget_row"] == "placeholder-row"
    assert header["request"]["lattice"]["sha256"] == digest
    assert header["request"]["instants"]["count"] == 80 and header["request"]["reading"]["token"] == "lattice-as-tt:floor"
    assert len(rows) == 80 and {r["section"] for r in rows} == {"state_lt_s"}
    for r in rows:
        assert r["target"] == 199 and r["tt_parts_bits"] == [bits(x) for x in r["tt_parts"]]
        assert Fraction(r["jd_tdb"]) == Fraction(r["tt_parts"][0]) + Fraction(r["tt_parts"][1])
        assert r["stencil"] in ("plus", "minus") and r["delta_t_bits"] == bits(2.0 ** -7)
    with pytest.raises(s.Refusal, match="never overwritten"):
        _emit(tmp_path, path, digest, "live")


def test_an_empty_or_padded_row_id_is_refused_before_any_request(stand_ins, tmp_path):
    path, digest = _lattice_file(tmp_path, [K0])
    for row in ("", " placeholder-row", "placeholder-row "):
        with pytest.raises(s.Refusal, match="empty or padded"):
            s.main(["--lattice", str(path), "--lattice-sha256", digest, "--reading", "lattice-as-tt:floor",
                    "--out", str(tmp_path / "o"), "--cache", str(tmp_path / "cache"), "--budget-row", row])
    assert not stand_ins.calls


def test_the_values_file_is_its_own_time_argument_file_for_the_frame_at_tt(stand_ins, tmp_path):
    path, digest = _lattice_file(tmp_path, range(K0, K0 + 5))
    live = _emit(tmp_path, path, digest, "live")
    values = live / s.VALUES_PATH
    sha = hashlib.sha256(values.read_bytes()).hexdigest()
    instants, _ = frame.grid_instants(values, sha)
    given = frame.given_tt(values, sha, instants)
    assert len(given) == 10
    rows = {json.loads(x)["jd_tdb_bits"]: json.loads(x) for x in values.read_text().splitlines()[1:]}
    assert all(g["tt_parts_bits"] == rows[g["jd_tdb_bits"]]["tt_parts_bits"] for g in given)


def test_an_answer_for_another_instant_stops_the_run(monkeypatch, tmp_path):
    service = helpers.FakeService(shift_jd=H)
    monkeypatch.setattr(s, "retrieve", service)
    monkeypatch.setattr(s, "generator_for", lambda script: IDENTITY)
    monkeypatch.setattr(s.time, "sleep", lambda x: None)
    path, digest = _lattice_file(tmp_path, range(K0, K0 + 3))
    with pytest.raises(s.Refusal, match="STOP"):
        _emit(tmp_path, path, digest, "live")
    assert not (tmp_path / "live" / s.VALUES_PATH).exists()


# ---- the given reading: each lattice instant's two TT parts as a time-argument file names them ----------------------

#: One lattice instant's parts as a conversion outside this repository gave them (2461096.1875): the day is the
#: lattice number, the fraction a small negative TT - TDB; the stencil points' fractions and their TDB one-doubles.
SAMPLE = {"jd_tdb_bits": "4142c6d418000000", "tt_parts_bits": ["4142c6d418000000", "be500206d082ab7b"],
          "plus": {"tt_parts_bits": ["4142c6d418000000", "3f6ffff7fefc97bf"], "tdb_one_double_bits": "4142c6d418800000"},
          "minus": {"tt_parts_bits": ["4142c6d418000000", "bf7000040081b421"], "tdb_one_double_bits": "4142c6d417800000"}}


def _of(pattern):
    return s._of(pattern)


def _given_rows(ks, *, offset=-1.4908533991244093e-8):
    rows = []
    for k in ks:
        jd = k / 16
        f = offset
        rows.append({"record": "row", "jd_tdb_bits": bits(jd), "tt_parts_bits": [bits(jd), bits(f)],
                     "plus": {"tt_parts_bits": [bits(jd), bits(f + H)], "tdb_one_double_bits": bits(jd + H)},
                     "minus": {"tt_parts_bits": [bits(jd), bits(f - H)], "tdb_one_double_bits": bits(jd - H)}})
    return rows


def _given_file(tmp_path, rows, name="tt.jsonl"):
    path = tmp_path / name
    path.write_text(json.dumps({"record": "header", "rule": "a test"}) + "\n"
                    + "".join(json.dumps(r) + "\n" for r in rows))
    return path, hashlib.sha256(path.read_bytes()).hexdigest()


def test_the_sample_parts_formed_here_are_the_ones_the_conversion_gave():
    day, fraction = (_of(x) for x in SAMPLE["tt_parts_bits"])
    plus, minus, delta = s.pair(fraction)
    assert [bits(day), bits(plus)] == SAMPLE["plus"]["tt_parts_bits"]
    assert [bits(day), bits(minus)] == SAMPLE["minus"]["tt_parts_bits"]
    assert delta == 2.0 ** -7
    jd = _of(SAMPLE["jd_tdb_bits"])
    assert bits(s.stencil_instant(jd, "plus", what="t")) == SAMPLE["plus"]["tdb_one_double_bits"]
    assert bits(s.stencil_instant(jd, "minus", what="t")) == SAMPLE["minus"]["tdb_one_double_bits"]


def test_the_given_reading_takes_the_files_parts_and_asks_the_lattice_instant_plus_or_minus_the_step(tmp_path):
    lat, ld = _lattice_file(tmp_path, range(K0, K0 + 34))
    found = s.lattice(lat, ld)
    path, digest = _given_file(tmp_path, _given_rows(range(K0, K0 + 34)))
    points = s.stencil(found, reading=s.GIVEN, given=s.given_parts(path, digest, found))
    assert len(points) == 68
    for p in points:
        sign = 1 if p.side == "plus" else -1
        assert p.jd_tdb == p.parent_jd + sign * H
        assert p.parent_parts == (p.parent_jd, -1.4908533991244093e-8)
        assert p.tt_parts == (p.parent_jd, -1.4908533991244093e-8 + sign * H)
        assert p.delta_t == 2.0 ** -7
        assert Fraction(p.tt_parts[0]) + Fraction(p.tt_parts[1]) != Fraction(p.jd_tdb)  # ⭐ not the split reading


def test_the_time_argument_file_is_read_by_its_digest_one_row_per_lattice_instant(tmp_path):
    lat, ld = _lattice_file(tmp_path, range(K0, K0 + 3))
    found = s.lattice(lat, ld)
    rows = _given_rows(range(K0, K0 + 3))
    path, digest = _given_file(tmp_path, rows)
    with pytest.raises(s.Refusal, match="sha256"):
        s.given_parts(path, "0" * 64, found)
    for name, bad in (("missing", rows[:2]), ("other", rows + _given_rows([K0 + 9])),
                      ("twice", rows + rows[:1])):
        p2, d2 = _given_file(tmp_path, bad, name=f"{name}.jsonl")
        with pytest.raises(s.Refusal, match="second row" if name == "twice" else "not the lattice"):
            s.given_parts(p2, d2, found)
    itself = _given_rows(range(K0, K0 + 3))
    itself[1]["tt_parts_bits"] = [itself[1]["jd_tdb_bits"], bits(-0.0)]
    p3, d3 = _given_file(tmp_path, itself, name="itself.jsonl")
    with pytest.raises(s.Refusal, match="TDB instant itself"):
        s.given_parts(p3, d3, found)
    short = _given_rows(range(K0, K0 + 3))
    short[2]["plus"]["tt_parts_bits"] = short[2]["plus"]["tt_parts_bits"][:1]
    p4, d4 = _given_file(tmp_path, short, name="short.jsonl")
    with pytest.raises(s.Refusal, match="bit patterns"):
        s.given_parts(p4, d4, found)


@pytest.mark.parametrize("field", ["tt", "tdb"])
@pytest.mark.parametrize("side", ["plus", "minus"])
def test_a_point_the_file_states_otherwise_is_refused(tmp_path, field, side):
    lat, ld = _lattice_file(tmp_path, range(K0, K0 + 3))
    found = s.lattice(lat, ld)
    rows = _given_rows(range(K0, K0 + 3))
    stated = rows[1][side]
    if field == "tt":
        stated["tt_parts_bits"][1] = bits(_of(stated["tt_parts_bits"][1]) * (1 + 2.0 ** -52))  # one ulp away
    else:
        stated["tdb_one_double_bits"] = bits(math.nextafter(_of(stated["tdb_one_double_bits"]), math.inf))  # one ulp
    path, digest = _given_file(tmp_path, rows)
    given = s.given_parts(path, digest, found)
    with pytest.raises(s.Refusal, match="formed here are not the file's" if field == "tt" else "as one double"):
        s.stencil(found, reading=s.GIVEN, given=given)


def test_the_given_reading_and_its_file_go_together(tmp_path):
    lat, ld = _lattice_file(tmp_path, [K0])
    found = s.lattice(lat, ld)
    path, digest = _given_file(tmp_path, _given_rows([K0]))
    with pytest.raises(s.Refusal, match="needs"):
        s.stencil(found, reading=s.GIVEN)
    with pytest.raises(s.Refusal, match="takes no"):
        s.stencil(found, reading="lattice-as-tt:floor", given=s.given_parts(path, digest, found))


def _emit_given(tmp_path, lat, ld, tt, td, name, *extra, drop=None):
    opts = {"--tt-parts": str(tt), "--tt-parts-sha256": td, "--tt-parts-produced-by": "a test producer",
            "--tt-parts-conversion": "a-test-conversion"}
    if drop:
        opts.pop(drop)
    out = tmp_path / name
    s.main(["--lattice", str(lat), "--lattice-sha256", ld, "--reading", s.GIVEN, "--out", str(out),
            "--cache", str(tmp_path / "cache"), "--budget-row", "placeholder-row",
            *[x for kv in opts.items() for x in kv], *extra])
    return out


def test_the_given_emission_names_its_file_and_is_the_frames_time_argument_file(stand_ins, tmp_path):
    lat, ld = _lattice_file(tmp_path, range(K0, K0 + 5))
    tt, td = _given_file(tmp_path, _given_rows(range(K0, K0 + 5)))
    live = _emit_given(tmp_path, lat, ld, tt, td, "live")
    again = _emit_given(tmp_path, lat, ld, tt, td, "again", "--from-cache")
    values = live / s.VALUES_PATH
    assert values.read_bytes() == (again / s.VALUES_PATH).read_bytes()
    lines = [json.loads(x) for x in values.read_text().splitlines()]
    header, rows = lines[0], lines[1:]
    assert header["request"]["reading"]["token"] == s.GIVEN
    assert header["request"]["reading"]["time_argument_file"] == {
        "sha256": td, "count": 5, "produced_by": "a test producer", "conversion": "a-test-conversion"}
    assert len(rows) == 10
    for r in rows:
        sign = 1 if r["stencil"] == "plus" else -1
        assert r["jd_tdb"] == r["lattice_jd_tdb"] + sign * H and r["tt_parts"][0] == r["lattice_jd_tdb"]
    sha = hashlib.sha256(values.read_bytes()).hexdigest()
    instants, _ = frame.grid_instants(values, sha)
    given = frame.given_tt(values, sha, instants)
    by = {r["jd_tdb_bits"]: r for r in rows}
    assert len(given) == 10 and all(g["tt_parts_bits"] == by[g["jd_tdb_bits"]]["tt_parts_bits"] for g in given)


@pytest.mark.parametrize("drop", ["--tt-parts", "--tt-parts-sha256", "--tt-parts-produced-by",
                                  "--tt-parts-conversion"])
def test_the_given_reading_without_each_option_is_refused_before_any_request(stand_ins, tmp_path, drop):
    lat, ld = _lattice_file(tmp_path, [K0])
    tt, td = _given_file(tmp_path, _given_rows([K0]))
    with pytest.raises(s.Refusal, match="needs"):
        _emit_given(tmp_path, lat, ld, tt, td, "o", drop=drop)
    assert not stand_ins.calls


def test_the_file_options_beside_a_split_reading_are_refused_never_ignored(stand_ins, tmp_path):
    lat, ld = _lattice_file(tmp_path, [K0])
    tt, td = _given_file(tmp_path, _given_rows([K0]))
    with pytest.raises(s.Refusal, match="refused with the reading"):
        _emit(tmp_path, lat, ld, "o", "--tt-parts", str(tt))
    with pytest.raises(s.Refusal, match="empty or padded"):
        _emit_given(tmp_path, lat, ld, tt, td, "p", "--tt-parts-conversion", " x")
    assert not stand_ins.calls


def test_the_given_reading_instant_is_refused_unless_exact_and_a_256th():
    with pytest.raises(s.Refusal, match="not exact"):
        s.stencil_instant(2.0 ** -62, "plus", what="a test instant")  # the sum needs 53 + bits
    with pytest.raises(s.Refusal, match="256th"):
        s.stencil_instant(2461096.0 + 2.0 ** -10, "minus", what="a test instant")
    assert s.stencil_instant(K0 / 16, "minus", what="t") == K0 / 16 - H


# ---- the step as an argument: a finer step, whose instants the service prints rounded -------------------------------

FINE = 2.0 ** -13


def test_the_finer_steps_points_are_the_lattice_instant_plus_or_minus_it_exactly(tmp_path):
    path, digest = _lattice_file(tmp_path, range(K0, K0 + 34))
    found = s.lattice(path, digest)
    points = s.stencil(found, reading="lattice-as-tt:floor", exponent=13)
    assert len(points) == 68
    for p in points:
        sign = 1 if p.side == "plus" else -1
        assert Fraction(p.jd_tdb) == Fraction(p.parent_jd) + sign * Fraction(1, 2 ** 13)
        assert p.delta_t == 2.0 ** -12
    with pytest.raises(s.Refusal, match="8192th"):
        s.stencil_instant(K0 / 16 + 2.0 ** -14, "plus", what="t", exponent=13)


def test_the_list_sent_is_the_grids_at_the_coarser_step_and_every_digit_at_the_finer(tmp_path):
    path, digest = _lattice_file(tmp_path, range(K0, K0 + 204))
    found = s.lattice(path, digest)
    for request in s.plan(s.stencil(found, reading="lattice-as-tt:floor")):
        assert request["query"]["TLIST"] == grid.tlist([e.jd_tdb for e in request["instants"]])
    requests = s.plan(s.stencil(found, reading="lattice-as-tt:floor", exponent=13), exponent=13)
    assert [len(r["instants"]) for r in requests] == [50] * 8 + [8]
    for request in requests:
        sent = request["query"]["TLIST"].strip("'").split(",")
        assert [Fraction(x) for x in sent] == [Fraction(e.jd_tdb) for e in request["instants"]]


def test_what_the_service_would_print_for_a_finer_instant():
    plus, minus = K0 / 16 + FINE, K0 / 16 - FINE  # 16:30:00 plus or minus 10.546875 s
    assert (s.printed_jd(plus), s.printed_date(plus)) == ("2461096.187622070", "A.D. 2026-Feb-24 16:30:10.5469")
    assert (s.printed_jd(minus), s.printed_date(minus)) == ("2461096.187377930", "A.D. 2026-Feb-24 16:29:49.4531")
    assert float(s.printed_jd(plus)) != plus  # ⭐ why the coarser step's rule cannot be kept
    assert s.echoed_rounded(("2461096.187622070", " A.D. 2026-Feb-24 16:30:10.5469"), plus)
    # ⛔ the date of an instant cut to nine decimals, and the next printed value either way
    assert not s.echoed_rounded(("2461096.187622070", "A.D. 2026-Feb-24 16:30:10.5468"), plus)
    assert not s.echoed_rounded(("2461096.187622071", "A.D. 2026-Feb-24 16:30:10.5469"), plus)
    with pytest.raises(s.Refusal, match="halfway"):
        s._rounded(Fraction(1, 2), 0)


class _Dated(helpers.FakeService):
    """The synthetic service with each line's calendar date the asked instant's own, less ``late`` seconds."""

    late = Fraction(0)

    def __call__(self, url, *, cache, canonical):
        import datetime
        import re
        import urllib.parse

        asked = urllib.parse.parse_qs(url.split("?", 1)[1])["TLIST"][0].strip("'").split(",")
        dates = []
        for text in asked:
            units = round((Fraction(text) - Fraction("2440587.5")) * 864000000 - self.late * 10000)
            when = datetime.datetime(1970, 1, 1) + datetime.timedelta(seconds=units // 10000)
            dates.append(f"A.D. {when:%Y-%b-%d %H:%M:%S}.{units % 10000:04d}")
        inner = helpers.respond

        def dated(query, **plant):
            it = iter(dates)
            return re.sub(rb"A\.D\. 2000-Jan-01 00:00:00\.0000", lambda m: next(it).encode(), inner(query, **plant))

        helpers.respond = dated
        try:
            return super().__call__(url, cache=cache, canonical=canonical)
        finally:
            helpers.respond = inner


def _fine_given(tmp_path, n):
    rows = _given_rows(range(K0, K0 + n))
    for r in rows:
        jd, f = _of(r["jd_tdb_bits"]), _of(r["tt_parts_bits"][1])
        for side, sign in (("plus", 1), ("minus", -1)):
            r[side] = {"tt_parts_bits": [bits(jd), bits(f + sign * FINE)], "tdb_one_double_bits": bits(jd + sign * FINE)}
    return _given_file(tmp_path, rows, name="fine.jsonl")


def test_the_finer_emission_names_its_step_and_is_the_same_from_the_cache(monkeypatch, tmp_path):
    service = _Dated()
    monkeypatch.setattr(s, "retrieve", service)
    monkeypatch.setattr(s, "generator_for", lambda script: IDENTITY)
    monkeypatch.setattr(s.time, "sleep", lambda x: None)
    lat, ld = _lattice_file(tmp_path, range(K0, K0 + 30))
    tt, td = _fine_given(tmp_path, 30)
    live = _emit_given(tmp_path, lat, ld, tt, td, "live", "--step-exponent", "13")
    again = _emit_given(tmp_path, lat, ld, tt, td, "again", "--step-exponent", "13", "--from-cache")
    assert len(service.calls) == 2  # 60 instants, 50 to a request
    assert (live / s.VALUES_PATH).read_bytes() == (again / s.VALUES_PATH).read_bytes()
    header, *rows = [json.loads(x) for x in (live / s.VALUES_PATH).read_text().splitlines()]
    assert header["request"]["stencil"]["step_days"] == FINE and header["request"]["instants"]["chunk_size"] == 50
    assert "2^-8" not in json.dumps(header) and "2^-13" in header["request"]["stencil"]["rule"]
    assert s.FINER_ECHO in header["notes"]
    assert {r["delta_t"] for r in rows} == {2.0 ** -12} and len(rows) == 60


def test_the_coarser_steps_header_says_nothing_of_the_finer_rule(stand_ins, tmp_path):
    path, digest = _lattice_file(tmp_path, range(K0, K0 + 3))
    header = json.loads((_emit(tmp_path, path, digest, "o") / s.VALUES_PATH).read_text().splitlines()[0])
    assert header["request"]["stencil"] == {"rule": s.STENCIL_RULE, "step_days": H, "step_days_bits": bits(H)}
    assert s.FINER_ECHO not in header["notes"] and header["request"]["instants"]["chunk_size"] == 75


@pytest.mark.parametrize("plant", ["cut to nine decimals", "one printed unit of the Julian date"])
def test_a_finer_answer_for_another_instant_stops_the_run(monkeypatch, tmp_path, plant):
    service = _Dated(**({"shift_jd": 1e-9} if plant.startswith("one") else {}))
    if plant.startswith("cut"):
        service.late = Fraction(3125, 10 ** 13) * 86400  # what the cut takes from the plus side's instant
    monkeypatch.setattr(s, "retrieve", service)
    monkeypatch.setattr(s, "generator_for", lambda script: IDENTITY)
    monkeypatch.setattr(s.time, "sleep", lambda x: None)
    lat, ld = _lattice_file(tmp_path, range(K0, K0 + 3))
    tt, td = _fine_given(tmp_path, 3)
    with pytest.raises(s.Refusal, match="STOP"):
        _emit_given(tmp_path, lat, ld, tt, td, "o", "--step-exponent", "13")
    assert not (tmp_path / "o" / s.VALUES_PATH).exists()


def test_a_step_not_listed_or_not_the_files_is_refused(stand_ins, tmp_path):
    lat, ld = _lattice_file(tmp_path, range(K0, K0 + 3))
    tt, td = _given_file(tmp_path, _given_rows(range(K0, K0 + 3)))
    with pytest.raises(SystemExit):
        _emit_given(tmp_path, lat, ld, tt, td, "o", "--step-exponent", "12")
    with pytest.raises(s.Refusal, match="formed here are not the file's"):
        _emit_given(tmp_path, lat, ld, tt, td, "p", "--step-exponent", "13")
    assert not stand_ins.calls


# ---- the bodies as an argument, each at its own step ----------------------------------------------------------------


def _by_body(tmp_path, n=3):
    """A lattice, and one hand-off for each step: the options of a run over three bodies at two steps."""
    lat, ld = _lattice_file(tmp_path, range(K0, K0 + n))
    fine, fd = _fine_given(tmp_path, n)
    coarse, cd = _given_file(tmp_path, _given_rows(range(K0, K0 + n)), name="coarse.jsonl")
    options = ["--steps", "10=13,301=8,4=13", "--chunk-size", "4"]
    for path, digest, name in ((fine, fd, "fine"), (coarse, cd, "coarse")):
        options += ["--tt-parts", str(path), "--tt-parts-sha256", digest, "--tt-parts-produced-by", f"by {name}",
                    "--tt-parts-conversion", f"conversion-{name}"]
    return lat, ld, options


def _run_by_body(tmp_path, lat, ld, options, name, *extra):
    out = tmp_path / name
    s.main(["--lattice", str(lat), "--lattice-sha256", ld, "--reading", s.GIVEN, "--out", str(out), "--cache",
            str(tmp_path / "cache"), "--budget-row", "placeholder-row", *options, *extra])
    return [json.loads(x) for x in (out / s.VALUES_PATH).read_text().splitlines()]


@pytest.fixture
def dated(monkeypatch):
    service = _Dated()
    monkeypatch.setattr(s, "retrieve", service)
    monkeypatch.setattr(s, "generator_for", lambda script: IDENTITY)
    monkeypatch.setattr(s.time, "sleep", lambda x: None)
    return service


def test_each_body_is_asked_at_its_own_step_and_every_row_says_which(dated, tmp_path):
    lat, ld, options = _by_body(tmp_path)
    header, *rows = _run_by_body(tmp_path, lat, ld, options, "live")
    assert [(q["COMMAND"], q["TLIST"].count(",") + 1) for q in dated.calls] == [
        ("'10'", 4), ("'10'", 2), ("'301'", 4), ("'301'", 2), ("'4'", 4), ("'4'", 2)]
    assert [r["target"] for r in rows] == [10] * 6 + [301] * 6 + [4] * 6
    step = {10: FINE, 301: H, 4: FINE}
    for r in rows:
        sign = 1 if r["stencil"] == "plus" else -1
        assert Fraction(r["jd_tdb"]) == Fraction(r["lattice_jd_tdb"]) + sign * Fraction(step[r["target"]])
        assert r["delta_t"] == 2 * step[r["target"]]
    for body in step:
        own = [(r["lattice_jd_tdb_bits"], r["stencil"]) for r in rows if r["target"] == body]
        assert len(set(own)) == len(own) == 6
    request = header["request"]
    assert [(b["target"], b["step_days"], b["instants"]) for b in request["stencil"]["by_body"]] == [
        (10, FINE, 6), (301, H, 6), (4, FINE, 6)]
    assert "step_days" not in request["stencil"] and "2^-8" not in request["stencil"]["rule"]
    assert request["instants"]["count"] == 12 and request["instants"]["chunk_size"] == 4
    assert [t["command"] for t in request["targets"]] == ["10", "301", "4"]
    assert [(f["step_days"], f["conversion"]) for f in request["reading"]["time_argument_files"]] == [
        (FINE, "conversion-fine"), (H, "conversion-coarse")]
    assert "time_argument_file" not in request["reading"] and "Mercury" not in header["title"]


def test_the_run_over_bodies_is_the_same_from_the_cache_and_sends_nothing(dated, tmp_path):
    lat, ld, options = _by_body(tmp_path)
    live = _run_by_body(tmp_path, lat, ld, options, "live")
    sent = len(dated.calls)
    assert _run_by_body(tmp_path, lat, ld, options, "again", "--from-cache") == live and len(dated.calls) == sent


def test_mercury_named_as_a_body_has_the_rows_of_mercury_alone(dated, tmp_path):
    lat, ld = _lattice_file(tmp_path, range(K0, K0 + 5))
    tt, td = _fine_given(tmp_path, 5)
    alone = _emit_given(tmp_path, lat, ld, tt, td, "alone", "--step-exponent", "13") / s.VALUES_PATH
    named = _emit_given(tmp_path, lat, ld, tt, td, "named", "--steps", "199=13", "--chunk-size", "50") / s.VALUES_PATH
    assert alone.read_text().splitlines()[1:] == named.read_text().splitlines()[1:]


@pytest.mark.parametrize("change, why", [
    (lambda o: o[:2] + o[4:], "needs --chunk-size"),
    (lambda o: ["--steps", "10=13,301=8,4=13", "--chunk-size", "76", *o[4:]], "from 1 to 75"),
    (lambda o: ["--steps", "301=8,10=13,4=13", *o[2:]], "subsequence"),
    (lambda o: ["--steps", "10=13,301=8,399=13", *o[2:]], "subsequence"),
    (lambda o: ["--steps", "10=13,301=8,10=13", *o[2:]], "named twice"),
    (lambda o: ["--steps", "10=13,301=9", *o[2:]], "not a step taken here"),
    (lambda o: ["--steps", "10=13,301", *o[2:]], "not <body>=<exponent>"),
    (lambda o: [*o, "--step-exponent", "8"], "refused beside --steps"),
    (lambda o: o[:12], "once for each distinct step"),
    (lambda o: [*o[:4], *o[12:], *o[4:12]], "formed here are not the file's"),
])
def test_a_list_of_steps_that_is_not_one_is_refused_before_any_request(dated, tmp_path, change, why):
    lat, ld, options = _by_body(tmp_path)
    with pytest.raises(s.Refusal, match=why):
        _run_by_body(tmp_path, lat, ld, change(options), "o")
    assert not dated.calls


def test_a_chunk_size_without_a_list_of_steps_is_refused(stand_ins, tmp_path):
    path, digest = _lattice_file(tmp_path, [K0])
    with pytest.raises(s.Refusal, match="refused without --steps"):
        _emit(tmp_path, path, digest, "o", "--chunk-size", "10")
    assert not stand_ins.calls
