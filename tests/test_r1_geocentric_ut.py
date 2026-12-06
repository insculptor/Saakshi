"""States at instants stated in UT: the grid's request set but three parameters, each instant sent as written, every
answer held to the shape pinned, read twice.

⭐ No network: a synthetic service answers in the shape the real one answered in on 2026-12-06.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import re
import sys
import urllib.parse
from decimal import Decimal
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


u = _load("r1_geocentric_ut", ROOT / "generators" / "r1_geocentric_ut.py")
grid = u.grid

from saakshi import service  # noqa: E402
from saakshi.acquisition import Retrieval  # noqa: E402
from saakshi.fixture import Generator  # noqa: E402
from saakshi.service import ServiceFormatError  # noqa: E402

IDENTITY = Generator(repo="github.com/insculptor/Saakshi", script=u.SCRIPT, commit="0" * 40)
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
WRITTEN = ["1855-01-01T15:28:22", "1885-01-01T06:27:58.168992", "2145-01-15T23:13:19"]


# --------------------------------------------------------------------------------------
# A synthetic service, in the shape the real one answered in
# --------------------------------------------------------------------------------------


def _echo(sent: str, *, shift_second: int = 0, fraction_offset: str = "0") -> str:
    day, clock = sent.split(" ")
    year, month, date = day.split("-")
    hms, _, fraction = clock.partition(".")
    hour, minute, second = hms.split(":")
    printed = (Decimal("0." + (fraction or "0")) + Decimal(fraction_offset)).quantize(Decimal("0.0001"))
    return (f"A.D. {year}-{MONTHS[int(month) - 1]}-{date} {hour}:{minute}:{int(second) + shift_second:02d}"
            f"{str(printed)[1:]}")


def respond(query: dict, *, version="1.2", solution="DE441", time_text=None, columns=None, drop_line=False,
            shift_second=0, fraction_offset="0", calendar_mode="Mixed Julian/Gregorian", paragraph=None,
            symbol="del_T    Time-scale conversion difference TDB - UT (s)", stamp="10:00:00") -> bytes:
    command = query["COMMAND"].strip("'")
    correction = query["VEC_CORR"].strip("'")
    sent = re.findall(r"'([^']*)'", query["TLIST"])
    statement = grid.EXPECTED_CORRECTION_STATEMENTS[correction]
    lines = []
    for k, instant in enumerate(sent[:-1] if drop_line else sent):
        values = [f"{(int(command) + j) * 1e-3 + k * 1e-9:.15E}" for j in range(9)]
        lines.append(f"{2400000.5 + k:.9f}, {_echo(instant, shift_second=shift_second, fraction_offset=fraction_offset)}"
                     f", {69.184 + k * 1e-6:14.6f}, " + ", ".join(values) + ",")
    header = columns or ("JDUT , " + ", ".join(u.EXPECTED_COLUMNS[1:]) + ",")
    text = "\n".join([
        "*" * 79,
        f"Ephemeris / API_USER Sun Dec 06 {stamp} 2026 Pasadena, USA      / Horizons",
        "*" * 79,
        f"Target body name: Body ({command})              {{source: {solution}}}",
        "Center body name: Earth (399)                     {source: DE441}",
        "Center-site name: BODY CENTER",
        "*" * 79,
        "EOP file        : eop.261204.p270302",
        "EOP coverage    : DATA-BASED 1962-JAN-20 TO 2026-DEC-04. PREDICTS-> 2027-MAR-01",
        "Output units    : AU-D",
        f"Calendar mode   : {calendar_mode}",
        f"Output type     : {statement['output_type']}",
        "Output format   : 3 (position, velocity, LT, range, range-rate)",
        "Reference frame : ICRF",
        "*" * 79,
        "            " + header,
        "*" * 120,
        "$$SOE", "", *lines, "$$EOE",
        "*" * 120,
        " ", "TIME", "", "  " + (time_text or u.EXPECTED_TIME_SECTION), " ",
        "CALENDAR SYSTEM", "", "  Mixed calendar mode was active.", "",
        "REFERENCE FRAME AND COORDINATES", "",
        "  Symbol meaning [1 au= 149597870.700 km, 1 day= 86400.0 s]:", "",
        "    " + u.EXPECTED_SYMBOLS[0], "    " + symbol, "",
        "ABERRATIONS AND CORRECTIONS", "", " " + (paragraph or statement["paragraph"]) + "   ", "",
        "Computations by ...", "",
    ])
    return json.dumps({"signature": {"source": "NASA/JPL Horizons API", "version": version},
                       "result": text}).encode("utf-8")


class FakeService:
    """`retrieve()`'s signature, answering from :func:`respond`, keeping the canonical copy as `retrieve()` does."""

    def __init__(self, **plant):
        self.plant, self.calls, self.urls = plant, [], []

    def __call__(self, url, *, cache, canonical):
        query = {k: v[0] for k, v in urllib.parse.parse_qs(url.split("?", 1)[1]).items()}
        self.calls.append(query)
        self.urls.append(url)
        payload = respond(query, stamp=f"10:00:{len(self.calls) % 60:02d}", **self.plant)
        resource = canonical(payload)
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_bytes(resource)
        return Retrieval(url=url, final_url=url, status=200, size_bytes=len(payload),
                         sha256=hashlib.sha256(payload).hexdigest(), validators={}, payload=payload,
                         prior_copy_agreed=None, resource=resource,
                         resource_sha256=hashlib.sha256(resource).hexdigest())


def _instants_file(tmp_path, written=WRITTEN, *, header=None, rows=None, name="instants.jsonl"):
    head = {"record": "header", "title": "t", "time_scale": "UT", "calendar": "Gregorian", "count": len(written),
            "sources": [{"file": "f", "sha256": "1" * 64}]}
    head.update(header or {})
    body = rows if rows is not None else [{"instant": w, "reasons": [f"reason {k}"], "source_sha256": "1" * 64}
                                          for k, w in enumerate(written)]
    path = tmp_path / name
    path.write_text("\n".join(json.dumps(r) for r in [head, *body]) + "\n", encoding="utf-8")
    return path, hashlib.sha256(path.read_bytes()).hexdigest()


def _found(tmp_path, written=WRITTEN):
    path, digest = _instants_file(tmp_path, written)
    return u.instants(path, digest)[0]


def _request(tmp_path, correction="NONE", command="10"):
    requests = u.plan(_found(tmp_path), corrections=[correction])
    return next(r for r in requests if r["target"]["command"] == command)


# --------------------------------------------------------------------------------------
# What is asked
# --------------------------------------------------------------------------------------


def test_the_query_is_the_grids_but_three_parameters():
    differing = {k for k in u.COMMON_QUERY if u.COMMON_QUERY[k] != grid.COMMON_QUERY.get(k)}
    assert differing == {"TIME_TYPE", "VEC_DELTA_T", "TLIST_TYPE"}
    assert set(u.COMMON_QUERY) == set(grid.COMMON_QUERY)
    assert (u.COMMON_QUERY["TIME_TYPE"], u.COMMON_QUERY["VEC_DELTA_T"], u.COMMON_QUERY["TLIST_TYPE"]) == (
        "'UT'", "'YES'", "'CAL'")
    assert u.TARGETS is grid.TARGETS and [t["command"] for t in u.TARGETS] == [
        "10", "301", "199", "299", "4", "5", "6", "7", "8", "9"]
    assert u.EXPECTED_COLUMNS[3:] == grid.COMPONENTS


def test_the_instant_sent_is_the_instant_written_with_a_space_for_its_t(tmp_path):
    found = _found(tmp_path)
    assert [i.written for i in found] == WRITTEN
    assert [i.sent for i in found] == ["1855-01-01 15:28:22", "1885-01-01 06:27:58.168992", "2145-01-15 23:13:19"]
    assert u.tlist(found) == "'1855-01-01 15:28:22','1885-01-01 06:27:58.168992','2145-01-15 23:13:19'"
    query = u.query_for(command="10", correction="LT+S", found=found)
    url = u.address(query)
    assert "%20" in url and "+" not in url.split("?", 1)[1]
    assert "VEC_CORR=%27LT%2BS%27" in url
    assert urllib.parse.parse_qs(url.split("?", 1)[1])["TLIST"] == [query["TLIST"]]
    no_space = {k: v for k, v in query.items() if k != "TLIST"}
    assert u.address(no_space) == service.build_url(no_space)


@pytest.mark.parametrize(("change", "match"), [
    ({"header": {"time_scale": "TDB"}}, "in UT"),
    ({"header": {"calendar": "Julian"}}, "Gregorian"),
    ({"header": {"count": 4}}, "states 4"),
    ({"written": ["1855-01-01 15:28:22"]}, "written as"),
    ({"written": ["1855-01-01T15:28:22+00:00"]}, "written as"),
    ({"written": ["2145-01-15T23:13:19", "1855-01-01T15:28:22"]}, "increasing"),
    ({"written": ["1855-01-01T15:28:22", "1855-01-01T15:28:22"]}, "increasing"),
    ({"written": ["1500-01-01T00:00:00"]}, "Julian"),
    ({"rows": [{"instant": "1855-01-01T15:28:22", "reasons": []}]}, "no reason"),
    ({"rows": []}, "no instant"),
])
def test_an_instants_file_that_is_not_as_stated_is_refused(tmp_path, change, match):
    written = change.get("written", WRITTEN)
    rows = change.get("rows")
    header = dict(change.get("header") or {})
    if rows is not None and "count" not in header:
        header["count"] = len(rows)
    path, digest = _instants_file(tmp_path, written, header=header, rows=rows)
    with pytest.raises(u.Refusal, match=match):
        u.instants(path, digest)


def test_an_instants_file_of_another_digest_is_refused(tmp_path):
    path, _ = _instants_file(tmp_path)
    with pytest.raises(u.Refusal, match="sha256"):
        u.instants(path, "0" * 64)


def test_the_plan_asks_every_target_under_both_corrections_once(tmp_path):
    found = _found(tmp_path)
    requests = u.plan(found, corrections=["NONE", "LT+S"])
    assert len(requests) == 20
    assert {(r["target"]["command"], r["correction"]) for r in requests} == {
        (t["command"], c) for t in grid.TARGETS for c in ("NONE", "LT+S")}
    many = _found(tmp_path, [f"2145-01-{d:02d}T{h:02d}:00:00" for d in range(1, 29) for h in (0, 6, 12)])
    assert max(len(r["instants"]) for r in u.plan(many, corrections=["NONE"])) == grid.CHUNK_SIZE
    with pytest.raises(u.Refusal, match="correction"):
        u.query_for(command="10", correction="LT+X", found=found)


def test_the_cache_is_keyed_on_correction_target_and_instants_as_sent(tmp_path):
    a = u.instant_set_digest(_found(tmp_path))
    b = u.instant_set_digest(_found(tmp_path, ["1855-01-01T15:28:22", "1885-01-01T06:27:58.168993",
                                               "2145-01-15T23:13:19"]))
    assert a != b
    stem = u.cache_stem(tmp_path, correction="LT+S", digest=a, command="301", index=0)
    assert stem.parts[-5:] == (u.CACHE_SUBDIRECTORY, "center_500_399", "corr_lt_s", f"instants_{a[:16]}_by_75",
                               "301-c00")


# --------------------------------------------------------------------------------------
# What an answer is held to
# --------------------------------------------------------------------------------------


@pytest.mark.parametrize("correction", ["NONE", "LT+S"])
def test_an_answer_in_the_shape_read_on_the_day_is_held(tmp_path, correction):
    request = _request(tmp_path, correction=correction, command="301")
    response = u.split(respond(request["query"]), query=request["query"])
    assert u.hold(response, request, version=None) == "1.2"
    assert response.columns == u.EXPECTED_COLUMNS
    assert response.time_statement == u.EXPECTED_TIME_SECTION
    rows = u.rows_for([(request, None, response)])
    assert [r["instant"] for r in rows] == WRITTEN
    assert rows[1]["calendar_date"] == "A.D. 1885-Jan-01 06:27:58.1690"
    assert rows[1]["instant_sent"] == "1885-01-01 06:27:58.168992"
    assert rows[0]["tdb_minus_ut_printed"] == "69.184000" and rows[0]["tdb_minus_ut"] == 69.184
    assert len(rows[0]["value"]) == 9 and rows[0]["section"] == f"state_{grid.CORRECTION_SLUGS[correction]}"


@pytest.mark.parametrize(("plant", "match"), [
    ({"version": "9.9"}, "interface version"),
    ({"solution": "DE440"}, "target_solution"),
    ({"calendar_mode": "Gregorian"}, "calendar_mode"),
    ({"paragraph": "Something else."}, "corrections differs"),
    ({"time_text": 'Barycentric Dynamical Time ("TDB" or T_eph) output was requested.'}, "TIME section"),
    ({"symbol": "del_T    Something else (s)"}, "symbol del_T"),
    ({"columns": "JDUT , Calendar Date (UT ), TDB-UT, " + ", ".join(grid.COMPONENTS) + ","}, "columns"),
    ({"drop_line": True}, "lines for"),
    ({"shift_second": 1}, "was sent"),
    ({"fraction_offset": "0.0001"}, "was sent"),
])
def test_each_departure_is_a_stop(tmp_path, plant, match):
    request = _request(tmp_path)
    response = u.split(respond(request["query"], **plant), query=request["query"])
    with pytest.raises(u.Refusal, match=match):
        u.hold(response, request, version=None)


def test_an_answer_in_tdb_is_not_read_as_one_in_ut(tmp_path):
    request = _request(tmp_path)
    tdb = respond(request["query"], columns=", ".join(grid.EXPECTED_COLUMNS) + ",")
    with pytest.raises(ServiceFormatError, match="column header"):
        u.split(tdb, query=request["query"])


def test_two_versions_in_one_run_are_a_stop(tmp_path):
    request = _request(tmp_path)
    response = u.split(respond(request["query"], version="1.3"), query=request["query"])
    with pytest.raises(u.Refusal, match="interface version"):
        u.hold(response, request, version="1.2")


@pytest.mark.parametrize(("echo", "held"), [
    ("A.D. 1885-Jan-01 06:27:58.1690", True),
    ("A.D. 1885-Jan-01 06:27:58.1689", False),
    ("A.D. 1885-Jan-01 06:27:59.1690", False),
    ("A.D. 1885-Feb-01 06:27:58.1690", False),
    ("A.D. 1885-Jan-01 06:27:58", False),
    ("B.C. 1885-Jan-01 06:27:58.1690", False),
    ("A.D. 1885-Xyz-01 06:27:58.1690", False),
])
def test_the_calendar_echo_must_name_the_instant_sent(echo, held):
    instant = u.Instant(written="1885-01-01T06:27:58.168992", reasons=("r",), source_sha256="1" * 64)
    assert u.echo_holds(echo, instant) is held
    whole = u.Instant(written="1855-01-01T15:28:22", reasons=("r",), source_sha256="1" * 64)
    assert u.echo_holds("A.D. 1855-Jan-01 15:28:22.0000", whole)
    assert not u.echo_holds("A.D. 1855-Jan-01 15:28:22.0001", whole)


# --------------------------------------------------------------------------------------
# The two emissions
# --------------------------------------------------------------------------------------


@pytest.fixture
def stand_ins(monkeypatch):
    fake = FakeService()
    monkeypatch.setattr(u, "retrieve", fake)
    monkeypatch.setattr(u, "generator_for", lambda script: IDENTITY)
    monkeypatch.setattr(u.time, "sleep", lambda s: None)
    return fake


def _emit(tmp_path, name, path, digest, *extra):
    out = tmp_path / name
    u.main(["--instants", str(path), "--instants-sha256", digest, "--out", str(out), "--cache",
            str(tmp_path / "cache"), *extra])
    return out


def test_the_second_emission_reads_the_cache_and_writes_the_same_values(stand_ins, tmp_path):
    path, digest = _instants_file(tmp_path)
    live = _emit(tmp_path, "live", path, digest)
    sent = len(stand_ins.calls)
    again = _emit(tmp_path, "again", path, digest, "--from-cache")
    assert sent == 20 and len(stand_ins.calls) == sent
    assert all("%20" in url and "+" not in url.split("?", 1)[1] for url in stand_ins.urls)
    assert (live / u.VALUES_PATH).read_bytes() == (again / u.VALUES_PATH).read_bytes()
    kinds = [json.loads((d / u.ACQUISITION_PATH).read_text().splitlines()[1])["retrieval_kind"] for d in (live, again)]
    assert kinds == ["live_request", "cache_read"]
    lines = [json.loads(x) for x in (live / u.VALUES_PATH).read_text().splitlines()]
    head, rows = lines[0], lines[1:]
    assert len(rows) == 3 * 10 * 2
    assert head["classification"] == {"state_none": {"class": "reference_only"},
                                      "state_lt_s": {"class": "reference_only"}}
    assert "budget_row" not in head
    assert head["request"]["instants"]["from"]["sha256"] == digest
    assert [v["instant"] for v in head["request"]["instants"]["values"]] == WRITTEN
    assert {d["parameter"] for d in head["request"]["differs_from_the_grid"]} == {
        "TIME_TYPE", "VEC_DELTA_T", "TLIST_TYPE"}
    assert head["oracle"]["time_section"] == u.EXPECTED_TIME_SECTION
    assert {r["instant"] for r in rows} == set(WRITTEN)
    record = json.loads((live / u.ACQUISITION_PATH).read_text().splitlines()[0])
    assert record["oracle"]["values_file"]["sha256"] == hashlib.sha256((live / u.VALUES_PATH).read_bytes()).hexdigest()
    with pytest.raises(u.Refusal, match="never overwritten"):
        _emit(tmp_path, "live", path, digest, "--from-cache")


def test_a_cache_read_never_falls_back_to_a_request(stand_ins, tmp_path):
    path, digest = _instants_file(tmp_path)
    with pytest.raises(u.Refusal, match="no kept copy"):
        _emit(tmp_path, "cold", path, digest, "--from-cache")
    assert stand_ins.calls == []


def test_a_stop_sends_nothing_further(monkeypatch, tmp_path):
    fake = FakeService(shift_second=1)
    monkeypatch.setattr(u, "retrieve", fake)
    monkeypatch.setattr(u, "generator_for", lambda script: IDENTITY)
    monkeypatch.setattr(u.time, "sleep", lambda s: None)
    path, digest = _instants_file(tmp_path)
    with pytest.raises(u.Refusal, match="was sent"):
        _emit(tmp_path, "stopped", path, digest)
    assert len(fake.calls) == 1
    assert not (tmp_path / "stopped" / u.VALUES_PATH).exists()


def test_the_plan_only_run_sends_nothing(stand_ins, tmp_path, capsys):
    path, digest = _instants_file(tmp_path)
    assert u.main(["--instants", str(path), "--instants-sha256", digest, "--out", str(tmp_path / "p"),
                   "--plan-only"]) == 0
    assert stand_ins.calls == [] and "20 requests" in capsys.readouterr().out
