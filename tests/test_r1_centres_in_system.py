"""Each body centre relative to its own system barycentre: four pairs, one solution per answer, no budget row.

⭐ No network. The synthetic service of the geocentric grid's tests answers in the shape the real one was read in,
echoing the barycentre asked as the centre and naming, per pair, the solutions given here; its numbers are no body's
state.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import sys
import urllib.parse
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


c = _load("r1_centres_in_system", ROOT / "generators" / "r1_centres_in_system.py")
grid = c.grid
helpers = _load("r1_geocentric_vectors_test_helpers", ROOT / "tests" / "test_r1_geocentric_vectors.py")

from saakshi.acquisition import Retrieval  # noqa: E402
from saakshi.fixture import Generator  # noqa: E402

IDENTITY = Generator(repo="github.com/insculptor/Saakshi", script=c.SCRIPT, commit="0" * 40)
SOLUTIONS = {t["command"]: (t["solution"], t["solution"]) for t in c.TARGETS}
NAMES = {"5": "Jupiter Barycenter", "7": "Uranus Barycenter", "8": "Neptune Barycenter", "9": "Pluto Barycenter"}
GEOCENTRE_ECHO = "Center body name: Earth (399)"


class FakeService:
    """`retrieve()`'s signature: each pair answered under the solutions given, the centre echoed as asked unless a
    plant says otherwise."""

    def __init__(self, solutions=None, center_echo=None, **plant):
        self.solutions, self.center_echo, self.plant, self.calls = solutions or SOLUTIONS, center_echo or {}, plant, []

    def __call__(self, url, *, cache, canonical):
        query = {k: v[0] for k, v in urllib.parse.parse_qs(url.split("?", 1)[1]).items()}
        self.calls.append(query)
        command = query["COMMAND"].strip("'")
        target, centre = self.solutions[command]
        payload = helpers.respond(query, stamp=f"10:00:{len(self.calls) % 60:02d}", solution=target,
                                  center_solution=centre, **self.plant)
        body = self.center_echo.get(command, query["CENTER"].strip("'").split("@")[1])
        assert payload.count(GEOCENTRE_ECHO.encode()) == 1
        payload = payload.replace(GEOCENTRE_ECHO.encode(),
                                  f"Center body name: {NAMES.get(body, 'Somewhere')} ({body})".encode())
        resource = canonical(payload)
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_bytes(resource)
        return Retrieval(url=url, final_url=url, status=200, size_bytes=len(payload),
                         sha256=hashlib.sha256(payload).hexdigest(), validators={}, payload=payload,
                         prior_copy_agreed=None, resource=resource,
                         resource_sha256=hashlib.sha256(resource).hexdigest())


def _grid_file(tmp_path: Path, jds=(2451545.0, 2451561.0, 2451577.0)) -> tuple[Path, str]:
    """A values file in the earlier grid's shape: a header listing its instants, one row per instant."""
    from saakshi.fixture import bits

    instants = [grid.Epoch(jd_tdb=jd, reasons=[f"reason_{i}"]) for i, jd in enumerate(jds)]
    listed = {"rule": "a stated rule", "profile": {"profile": "standard@1"}, "count": len(instants),
              "set_sha256": grid.epoch_set_digest(instants), "values": [e.as_json() for e in instants]}
    header = {"record": "header", "title": "earlier grid", "generator": {"commit": "1" * 40},
              "request": {"instants": listed}}
    rows = [{"record": "row", "jd_tdb": jd, "jd_tdb_bits": bits(jd)} for jd in jds]
    path = tmp_path / "grid.jsonl"
    path.write_text("\n".join(json.dumps(line) for line in [header, *rows]) + "\n", encoding="utf-8")
    return path, hashlib.sha256(path.read_bytes()).hexdigest()


# --------------------------------------------------------------------------------------
# What is asked
# --------------------------------------------------------------------------------------


def test_the_pairs_are_four_body_centres_each_from_its_own_system_barycentre_under_one_solution():
    assert [(t["command"], t["center"]) for t in c.TARGETS] == [
        ("599", "500@5"), ("799", "500@7"), ("899", "500@8"), ("999", "500@9")]
    assert [t["solution"] for t in c.TARGETS] == ["jup365_merged", "ura184_merged", "nep098_merged",
                                                 "plu060_merged"]
    assert all(t["point"] == "body_centre" for t in c.TARGETS)
    for t in c.TARGETS:
        assert c.CENTERS[t["center"]] == {"body": t["center"].split("@")[1], "site": "BODY CENTER",
                                          "label": t["center_label"], "solution": t["solution"]}


def test_the_two_pairs_answered_from_two_solutions_are_named_as_absent_with_the_probes_digests():
    absent = {a["command"]: a for a in c.ABSENT}
    assert set(absent) == {"499", "699"}
    assert (absent["499"]["center"], absent["499"]["solutions_named"]) == ("500@4", ["mar099", "DE441"])
    assert (absent["699"]["center"], absent["699"]["solutions_named"]) == ("500@6", ["sat441l", "DE441"])
    assert absent["499"]["probe_payload_sha256"].startswith("04d0cfdc")
    assert absent["499"]["probe_payload_sha256"].endswith("1e23")
    assert absent["699"]["probe_payload_sha256"].startswith("e44f8545")
    assert absent["699"]["probe_payload_sha256"].endswith("152c")
    assert not {a["command"] for a in c.ABSENT} & {t["command"] for t in c.TARGETS}


def test_the_plan_asks_every_instant_of_every_pair_geometrically_once(tmp_path):
    path, digest = _grid_file(tmp_path)
    instants, _ = c.grid_instants(path, digest)
    requests = c.plan(instants)
    assert [r["request_id"] for r in requests] == ["none-599-c00", "none-799-c00", "none-899-c00", "none-999-c00"]
    for request in requests:
        query = request["query"]
        assert query["CENTER"] == f"'{request['target']['center']}'"
        assert query["VEC_CORR"] == "'NONE'"
        assert {k: query[k] for k in grid.COMMON_QUERY} == grid.COMMON_QUERY


def test_the_full_instant_set_is_twenty_eight_requests():
    instants = [grid.Epoch(jd_tdb=2400000.5 + i, reasons=["r"]) for i in range(507)]
    assert len(c.plan(instants)) == 4 * 7 == 28


def test_the_cache_is_kept_apart_per_centre_and_from_the_geocentric_body_centres(tmp_path):
    stems = {c.cache_stem(tmp_path, center=t["center"], digest="ab" * 32, command=t["command"], index=0)
             for t in c.TARGETS}
    assert len(stems) == 4
    for stem in stems:
        assert stem.relative_to(tmp_path).parts[0] == c.CACHE_SUBDIRECTORY != "r1-body-centres"


@pytest.mark.parametrize("solutions, match", [
    ({**SOLUTIONS, "799": ("ura184_merged", "DE441")}, "center_solution"),   # two solutions
    ({**SOLUTIONS, "799": ("DE441", "ura184_merged")}, "target_solution"),   # two solutions
    ({**SOLUTIONS, "799": ("ura111", "ura111")}, "target_solution"),         # one, but not the probe's
])
def test_an_answer_naming_two_solutions_or_another_than_its_probes_is_a_stop(tmp_path, solutions, match):
    path, digest = _grid_file(tmp_path)
    instants, _ = c.grid_instants(path, digest)
    service = FakeService(solutions=solutions)
    with pytest.raises(c.Refusal, match=f"STOP.*{match}"):
        c.read(c.plan(instants), cache=tmp_path / "cache", digest=grid.epoch_set_digest(instants),
               from_cache=False, sleep=lambda s: None, fetch=service)
    # ⛔ The stop came at Uranus's request, and nothing after it was sent.
    assert [q["COMMAND"] for q in service.calls] == ["'599'", "'799'"]


def test_an_answer_echoing_another_centre_than_the_barycentre_asked_is_a_stop(tmp_path):
    path, digest = _grid_file(tmp_path)
    instants, _ = c.grid_instants(path, digest)
    service = FakeService(center_echo={"599": "599"})
    with pytest.raises(c.Refusal, match="STOP.*center_echo"):
        c.read(c.plan(instants), cache=tmp_path / "cache", digest=grid.epoch_set_digest(instants),
               from_cache=False, sleep=lambda s: None, fetch=service)
    assert len(service.calls) == 1


def test_the_earlier_grids_own_centres_are_unchanged_without_a_table():
    """⭐ The `centers` keyword is additive: the grid still knows the geocentre alone, and refuses any other."""
    piece = [grid.Epoch(jd_tdb=2451545.0, reasons=["r"])]
    with pytest.raises(grid.Refusal, match="no expectation"):
        grid.query_for(command="599", center="500@5", correction="NONE", instants=piece)
    assert grid.query_for(command="599", center="500@5", correction="NONE", instants=piece,
                          centers=c.CENTERS)["CENTER"] == "'500@5'"
    assert set(grid.CENTERS) == {"500@399"}
    request = helpers._request("NONE", "199")
    response = grid.split(helpers.respond(request["query"]), query=request["query"])
    assert grid.hold(response, request, center="500@399", version=None) == "1.2"


# --------------------------------------------------------------------------------------
# The run
# --------------------------------------------------------------------------------------


@pytest.fixture
def stand_ins(monkeypatch, tmp_path):
    service = FakeService()
    monkeypatch.setattr(c, "retrieve", service)
    monkeypatch.setattr(c, "generator_for", lambda script: IDENTITY)
    monkeypatch.setattr(c.time, "sleep", lambda s: None)
    return service


def _emit(tmp_path, name, *extra):
    path, digest = _grid_file(tmp_path) if not (tmp_path / "grid.jsonl").exists() else (
        tmp_path / "grid.jsonl", hashlib.sha256((tmp_path / "grid.jsonl").read_bytes()).hexdigest())
    out = tmp_path / name
    c.main(["--grid-values", str(path), "--grid-values-sha256", digest, "--out", str(out),
            "--cache", str(tmp_path / "cache"), *extra])
    return out


def test_the_second_emission_reads_the_cache_and_writes_the_same_values(stand_ins, tmp_path):
    live = _emit(tmp_path, "live")
    sent = len(stand_ins.calls)
    assert sent == 4  # four pairs, one correction, one chunk
    again = _emit(tmp_path, "again", "--from-cache")
    assert len(stand_ins.calls) == sent  # ⛔ the cache read sent nothing
    assert (live / c.VALUES_PATH).read_bytes() == (again / c.VALUES_PATH).read_bytes()
    kinds = {json.loads(line).get("retrieval_kind") for line in (again / c.ACQUISITION_PATH).read_text().splitlines()[1:]}
    assert kinds == {"cache_read"}


def test_the_values_file_has_no_budget_row_writes_its_units_and_computes_nothing(stand_ins, tmp_path):
    out = _emit(tmp_path, "live")
    lines = [json.loads(line) for line in (out / c.VALUES_PATH).read_text().splitlines()]
    header, rows = lines[0], lines[1:]
    assert header["reference"] == "R1" and header["fixture_kind"] == "numeric_pin"
    assert header["classification"] == {"state_none": {"class": "reference_only"}}
    assert "budget_row" not in header  # ⭐ a null row is written as none, as the tree R1 has it
    assert header["section_units"] == {"state_none": {"value": list(grid.SECTION_UNITS)}}
    assert [a["command"] for a in header["request"]["absent"]] == ["499", "699"]
    assert header["request"]["instants"]["taken_from"]["values_file_sha256"] == hashlib.sha256(
        (tmp_path / "grid.jsonl").read_bytes()).hexdigest()
    assert header["oracle"]["solutions_named_per_pair"] == [
        {"target_command": t["command"], "center_command": t["center"], "target_solution": t["solution"],
         "center_solution": t["solution"]} for t in c.TARGETS]
    assert len(rows) == 3 * 4
    for row in rows:
        pair = next(t for t in c.TARGETS if t["command"] == row["target_command"])
        assert row["center_command"] == pair["center"]
        assert row["target_solution"] == row["center_solution"] == pair["solution"]
        assert row["target_point"] == "body_centre" and row["vec_corr"] == "NONE"
        assert not any("diff" in key or "minus" in key or "offset" in key for key in row)
    record = json.loads((out / c.ACQUISITION_PATH).read_text().splitlines()[0])
    assert record["oracle"]["values_file"]["path"] == c.VALUES_PATH


def test_no_budget_row_can_be_given(stand_ins, tmp_path):
    with pytest.raises(SystemExit):
        _emit(tmp_path, "live", "--budget-row", "a-row")


def test_a_record_is_never_overwritten(stand_ins, tmp_path):
    _emit(tmp_path, "live")
    with pytest.raises(c.Refusal, match="never overwritten"):
        _emit(tmp_path, "live")


def test_the_plan_alone_sends_nothing(stand_ins, tmp_path, capsys):
    _emit(tmp_path, "plan", "--plan-only")
    assert stand_ins.calls == [] and "4 requests" in capsys.readouterr().out
