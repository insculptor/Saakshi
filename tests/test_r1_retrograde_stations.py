"""Stations of published retrograde apparitions: the transcription read, the plans, the plateau rule, the run.

⭐ No network: a synthetic observer service answers, its two angles sinusoids about 0 degrees (so every span crosses
the wrap) with their extrema known in closed form, the right ascension's a fixed offset after the longitude's.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import math
import sys
import urllib.parse
from datetime import datetime, timedelta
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


s = _load("r1_retrograde_stations", ROOT / "generators" / "r1_retrograde_stations.py")
grid = s.grid

from saakshi.acquisition import Retrieval  # noqa: E402
from saakshi.fixture import Generator  # noqa: E402

IDENTITY = Generator(repo="github.com/insculptor/Saakshi", script=s.SCRIPT, commit="0" * 40)

# ======================================================================================
# A synthetic observer service
# ======================================================================================

EPOCH = datetime(2026, 1, 1)
PERIOD = 40.0  # days: a backward span of 20 days, then a forward one
AMPLITUDE = 5.0  # degrees, about 0: every span crosses the wrap
LONGITUDE_PHASE = 3.0  # days
OFFSET = 0.3  # days: the right ascension's extremum after the longitude's


def _days(t: datetime) -> float:
    return (t - EPOCH) / timedelta(days=1)


def angle(t: datetime, phase: float) -> float:
    return (AMPLITUDE * math.sin(2 * math.pi * (_days(t) - phase) / PERIOD)) % 360.0


def extremum(phase: float, n: int, kind: str) -> datetime:
    """The n-th maximum (or the minimum after it), in closed form."""
    quarter = PERIOD / 4 if kind == "maximum" else 3 * PERIOD / 4
    return EPOCH + timedelta(days=phase + quarter + n * PERIOD)


MEANING_LINES = """ 'R.A.__(a-app), DEC___(a-app),' =
  Airless apparent right ascension and declination of the target center
with respect to an instantaneous reference frame defined by the Earth equator
of-date (z-axis) and meridian containing the Earth equinox of-date (x-axis,
EOP-corrected IAU76/80).

 'ObsEcLon,   ObsEcLat,' =
   Observer-centered IAU76/80 ecliptic-of-date longitude and latitude of the
target centers' apparent position, with light-time, gravitational deflection of
light, and stellar aberrations.  Units: DEGREES
"""


def respond(query: dict, *, stamp: str, solution="DE441", label=None, meaning=None, shift=0.0) -> bytes:
    command = query["COMMAND"].strip("'")
    start = datetime.strptime(query["START_TIME"].strip("'"), "%Y-%m-%d %H:%M")
    stop = datetime.strptime(query["STOP_TIME"].strip("'"), "%Y-%m-%d %H:%M")
    step = {"'6 h'": timedelta(hours=6), "'1 m'": timedelta(minutes=1)}[query["STEP_SIZE"]]
    rows, t = [], start
    while t <= stop:
        ra = angle(t, LONGITUDE_PHASE + OFFSET + shift)
        lon = angle(t, LONGITUDE_PHASE)
        rows.append(f" {t.strftime('%Y-%b-%d %H:%M:%S')}, , , {ra:13.9f}, {1.5:12.9f}, {lon:12.7f}, {-0.5:10.7f},")
        t += step
    meanings = meaning if meaning is not None else MEANING_LINES
    text = "\n".join([
        "*" * 79,
        f"Ephemeris / API_USER Mon Dec  7 {stamp} 2026 Pasadena, USA      / Horizons    ",
        "*" * 79,
        f"Target body name: Synthetic ({command})               {{source: {solution}}}",
        "Center body name: Earth (399)                     {source: DE441}",
        "Center-site name: GEOCENTRIC",
        "*" * 79,
        "Atmos refraction: NO (AIRLESS)",
        "RA format       : DEG",
        "EOP file        : eop.261204.p270302",
        "EOP coverage    : DATA-BASED 1962-JAN-20 TO 2026-DEC-04. PREDICTS-> 2027-MAR-01",
        "Table format    : Comma Separated Values (spreadsheet)",
        "*" * 104,
        label or " Date__(UT)__HR:MN:SS, , , R.A.__(a-app), DEC___(a-app),     ObsEcLon,   ObsEcLat,",
        "*" * 104,
        "$$SOE", *rows, "$$EOE",
        "*" * 104,
        "Column meaning:",
        " ",
        "TIME",
        "",
        "  Times AFTER 1962 are in UTC.",
        "",
        "CALENDAR SYSTEM",
        "",
        meanings,
    ]) + "\n"
    return json.dumps({"signature": {"source": "NASA/JPL Horizons API", "version": "1.2"}, "result": text}).encode()


class FakeService:
    """`retrieve()`'s signature; keeps the canonical copy as `retrieve()` does."""

    def __init__(self, **plant):
        self.plant, self.calls = plant, []

    def __call__(self, url, *, cache, canonical):
        query = {k: v[0] for k, v in urllib.parse.parse_qs(url.split("?", 1)[1]).items()}
        self.calls.append(query)
        payload = respond(query, stamp=f"10:00:{len(self.calls) % 60:02d}", **self.plant)
        resource = canonical(payload)
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_bytes(resource)
        return Retrieval(url=url, final_url=url, status=200, size_bytes=len(payload),
                         sha256=hashlib.sha256(payload).hexdigest(), validators={}, payload=payload,
                         prior_copy_agreed=None, resource=resource,
                         resource_sha256=hashlib.sha256(resource).hexdigest())


# ======================================================================================
# A synthetic transcription
# ======================================================================================

def _row(first: datetime, second: datetime) -> str:
    minutes = int((second - first) / timedelta(minutes=1))
    return f"  {first:%Y-%m-%d %H:%M}  ->  {second:%Y-%m-%d %H:%M}  {minutes / 1440:10.4f} d"


def published(n: int) -> list[tuple[datetime, datetime]]:
    """The right ascension's stations to the minute (truncated), apparitions 1..n."""
    phase = LONGITUDE_PHASE + OFFSET
    out = []
    for k in range(1, n + 1):
        a, b = extremum(phase, k, "maximum"), extremum(phase, k, "minimum")
        out.append((a.replace(second=0, microsecond=0), b.replace(second=0, microsecond=0)))
    return out


def transcription(tmp_path, rows: list[str], *, credit=True, body="Mercury", extra_block=False, name="t.md"):
    lines = ["# A note", "", "*(c) NAOJ, Ephemeris Computation Office, Celestial Phenomena*:" if credit else "", "",
             "```", body, *rows, "```", ""]
    if extra_block:
        lines += ["```", body, *rows, "```", ""]
    path = tmp_path / name
    path.write_text("\n".join(lines))
    return path, hashlib.sha256(path.read_bytes()).hexdigest()


def three(tmp_path, **kw):
    return transcription(tmp_path, [_row(a, b) for a, b in published(3)], **kw)


# ======================================================================================
# The transcription
# ======================================================================================

def test_the_transcription_is_read_with_its_credit_and_its_counts(tmp_path):
    path, digest = three(tmp_path)
    found, source = s.apparitions(path, digest)
    assert [a.index for a in found] == [1, 2, 3] and {a.body for a in found} == {"Mercury"}
    assert source == {"sha256": digest, "apparitions": 3, "per_body": [{"body": "Mercury", "apparitions": 3}], "credit": s.CREDIT}
    assert found[0].first == published(3)[0][0]


@pytest.mark.parametrize("plant, match", [
    ("digest", "sha256"),
    ("credit", "credit"),
    ("two blocks", "2 blocks"),
    ("stray line", "neither a body nor"),
    ("duration", "not the printed difference"),
    ("order", "out of order"),
    ("no body", "neither a body nor"),
])
def test_each_departure_in_the_transcription_is_refused(tmp_path, plant, match):
    rows = [_row(a, b) for a, b in published(3)]
    kw = {}
    if plant == "credit":
        kw["credit"] = False
    elif plant == "two blocks":
        kw["extra_block"] = True
    elif plant == "stray line":
        rows.insert(1, "  a remark")
    elif plant == "duration":
        rows[0] = rows[0][:-8] + "99.9999 d"
    elif plant == "order":
        rows = [rows[1], rows[0], rows[2]]
    path, digest = transcription(tmp_path, rows, **kw)
    if plant == "no body":
        path.write_text(path.read_text().replace("```\nMercury\n", "```\n"))
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
    with pytest.raises(s.Refusal, match=match):
        s.apparitions(path, "0" * 64 if plant == "digest" else digest)


# ======================================================================================
# The plans
# ======================================================================================

def test_the_coarse_plan_covers_each_body_whole_in_contiguous_blocks(tmp_path, monkeypatch):
    monkeypatch.setattr(s, "COARSE_BLOCK", 400)
    path, digest = three(tmp_path)
    found, _ = s.apparitions(path, digest)
    plan = s.coarse_plan(found)
    instants = [t for r in plan for t in s.lattice(r)]
    assert all(len(s.lattice(r)) <= 400 for r in plan) and len(plan) > 1
    assert all(b - a == s.COARSE_STEP for a, b in zip(instants, instants[1:]))
    low = found[0].first - s.COARSE_MARGIN
    assert instants[0] == datetime(low.year, low.month, low.day)
    assert instants[-1] - s.COARSE_STEP < found[-1].second + s.COARSE_MARGIN + timedelta(days=1) <= instants[-1] + \
        timedelta(days=1)
    assert [r["request_id"] for r in plan][:2] == ["coarse-199-b00", "coarse-199-b01"]


def test_the_query_asks_both_angles_in_ut_with_a_space_never_a_t():
    q = s.query_for(command="6", start=datetime(2026, 7, 27, 21, 0), stop=datetime(2026, 7, 28, 1, 0),
                    step_size="1 m")
    assert q["QUANTITIES"] == "'2,31'" and q["TIME_TYPE"] == "'UT'" and q["CENTER"] == "'500@399'"
    assert q["START_TIME"] == "'2026-07-27 21:00'" and q["ANG_FORMAT"] == "'DEG'" and q["EXTRA_PREC"] == "'YES'"
    assert "T21" not in s.ut.address(q) and "%2021%3A00" in s.ut.address(q)


def test_the_targets_are_the_grid_s_points():
    assert [s.target(b)["point"] for b in s.BODY_COMMANDS] == ["body_centre", "body_centre", "system_barycentre",
                                                                "system_barycentre", "system_barycentre"]


def test_a_station_s_two_brackets_are_one_request_unless_far_apart():
    t = datetime(2026, 1, 1)
    near = {"body": "Saturn", "apparition": 1, "station": "first",
            "coarse": {"right_ascension": {"bracket": (t, t + timedelta(hours=12))},
                       "ecliptic_longitude": {"bracket": (t - timedelta(days=1), t - timedelta(hours=12))}}}
    far = {"body": "Saturn", "apparition": 1, "station": "second",
           "coarse": {"right_ascension": {"bracket": (t, t + timedelta(hours=12))},
                      "ecliptic_longitude": {"bracket": (t - timedelta(days=4), t - timedelta(days=3))}}}
    plan = s.fine_plan([near, far])
    assert [r["request_id"] for r in plan] == ["fine-6-a01-first", "fine-6-a01-second-w0", "fine-6-a01-second-w1"]
    assert plan[0]["start"] == t - timedelta(days=1) and plan[0]["stop"] == t + timedelta(hours=12)
    assert near["fine_requests"] == ["fine-6-a01-first"] and len(far["fine_requests"]) == 2


# ======================================================================================
# The plateau rule
# ======================================================================================

T = [datetime(2026, 1, 1) + timedelta(minutes=k) for k in range(9)]


def test_a_plateau_is_the_run_printing_the_extreme_value_with_its_neighbours():
    got = s.plateau(T[:7], ["1.0", "2.0", "3.0", "3.0", "3.0", "2.0", "1.0"], "maximum", where="w")
    assert got["plateau_ut"] == ["2026-01-01 00:02", "2026-01-01 00:04"] and got["plateau_instants"] == 3
    assert got["before"] == {"ut": "2026-01-01 00:01", "printed_deg": "2.0"} and got["printed_deg"] == "3.0"
    weak = s.plateau(T[:7], ["5.0", "4.0", "4.0", "3.0", "4.0", "4.0", "5.0"], "minimum", where="w")
    assert weak["plateau_ut"] == ["2026-01-01 00:03", "2026-01-01 00:03"]


def test_a_plateau_across_the_wrap_is_found_on_the_unwrapped_angle():
    got = s.plateau(T[:5], ["359.9999998", "359.9999999", "0.0000001", "359.9999999", "359.9999997"], "maximum",
                    where="w")
    assert got["plateau_ut"] == ["2026-01-01 00:02", "2026-01-01 00:02"] and got["printed_deg"] == "0.0000001"


@pytest.mark.parametrize("values, kind, match", [
    (["1", "3", "2", "3", "1"], "maximum", "more than one run"),
    (["3", "2", "1", "0", "1"], "maximum", "touches an end"),
    (["1", "2", "3", "4", "5"], "minimum", "touches an end"),
    (["1", "0", "2", "5", "2", "1"], "maximum", "turns"),
    (["1", "2", "5", "2", "3", "1"], "maximum", "turns"),
    (["1", "2"], "maximum", "a bracket of 2"),
])
def test_each_departure_from_one_plateau_is_refused(values, kind, match):
    with pytest.raises(s.Refusal, match=match):
        s.plateau(T[:len(values)], values, kind, where="w")


def test_extrema_alternate_and_spans_run_from_a_maximum_to_the_next_minimum():
    values = ["1", "0", "1", "2", "2", "1", "0", "1", "2", "1"]
    assert s.extrema(values) == [("minimum", 1, 1), ("maximum", 3, 4), ("minimum", 6, 6), ("maximum", 8, 8)]
    spans, unpaired = s.backward_spans(T + [T[-1] + timedelta(minutes=1)], values)
    assert [(sp["maximum"], sp["minimum"]) for sp in spans] == [((3, 4), (6, 6))]
    assert [u["kind"] for u in unpaired] == ["minimum", "maximum"]


def test_the_arc_is_exact_on_the_printed_decimals_across_the_wrap():
    assert s.arc("4.9999999", "355.0000001") == "9.9999998"
    assert s.arc("14.7499206", "7.9310247") == "6.8188959"


# ======================================================================================
# The run
# ======================================================================================

@pytest.fixture
def stand_ins(monkeypatch):
    service = FakeService()
    monkeypatch.setattr(grid, "retrieve", service)
    monkeypatch.setattr(s, "generator_for", lambda script: IDENTITY)
    monkeypatch.setattr(s.time, "sleep", lambda seconds: None)
    return service


def _emit(tmp_path, path, digest, name, *extra):
    out = tmp_path / name
    s.main(["--apparitions", str(path), "--apparitions-sha256", digest, "--out", str(out), "--cache",
            str(tmp_path / "cache"), *extra])
    return out


def test_the_run_locates_every_closed_form_station_and_reads_back_identically(stand_ins, tmp_path):
    path, digest = three(tmp_path)
    live = _emit(tmp_path, path, digest, "live")
    sent = len(stand_ins.calls)
    again = _emit(tmp_path, path, digest, "again", "--from-cache")
    assert sent == 1 + 6 and len(stand_ins.calls) == sent
    assert (live / s.VALUES_PATH).read_bytes() == (again / s.VALUES_PATH).read_bytes()
    lines = [json.loads(x) for x in (live / s.VALUES_PATH).read_text().splitlines()]
    header, rows = lines[0], lines[1:]
    assert header["budget_row"] is None if "budget_row" in header else True
    assert header["request"]["apparitions"]["from"]["sha256"] == digest
    assert header["summary"]["coarse_requests"] == 1 and header["summary"]["fine_requests"] == 6
    stations = [r for r in rows if r["section"] == "station"]
    assert len(stations) == 6 and len([r for r in rows if r["section"] == "apparition"]) == 3
    for r in stations:
        n = r["apparition"]
        for key, phase in (("right_ascension", LONGITUDE_PHASE + OFFSET), ("ecliptic_longitude", LONGITUDE_PHASE)):
            truth = extremum(phase, n, r["extremum"])
            found = r[key]
            before = datetime.strptime(found["before"]["ut"], "%Y-%m-%d %H:%M")
            after = datetime.strptime(found["after"]["ut"], "%Y-%m-%d %H:%M")
            assert before < truth < after, (key, r["station"], n)
        # the longitude's extremum is OFFSET (0.3 d = 432 min) before the right ascension's
        low, high = r["derived"]["longitude_minus_right_ascension_minutes"]["open_bound"]
        assert low < -432 < high and high - low <= 20
        assert r["derived"]["published_on_the_right_ascension_plateau"] is True
    for r in (x for x in rows if x["section"] == "apparition"):
        assert abs(float(r["derived"]["arc_deg"]) - 2 * AMPLITUDE) < 1e-6
        low, high = r["derived"]["longitude_backward_minutes"]["open_bound"]
        assert low < PERIOD / 2 * 1440 < high
    record = [json.loads(x) for x in (again / s.ACQUISITION_PATH).read_text().splitlines()]
    assert {r["retrieval_kind"] for r in record[1:]} == {"cache_read"} and len(record) == 1 + 7
    with pytest.raises(s.Refusal, match="never overwritten"):
        _emit(tmp_path, path, digest, "live")


@pytest.mark.parametrize("plant, error, match", [
    ({"solution": "DE440"}, "Refusal", "STOP"),
    ({"label": " Date__(UT)__HR:MN:SS, , , R.A.__(a-app), DEC___(a-app),  dRA*cosD, d(DEC)/dt,     ObsEcLon,"
               "   ObsEcLat,"}, "ServiceFormatError", "columns"),
    ({"meaning": MEANING_LINES.replace("ecliptic-of-date", "ecliptic-of-J2000")}, "ServiceFormatError",
     "does not say"),
])
def test_a_service_answering_otherwise_is_a_stop_before_anything_is_written(monkeypatch, tmp_path, plant, error,
                                                                             match):
    service = FakeService(**plant)
    monkeypatch.setattr(grid, "retrieve", service)
    monkeypatch.setattr(s, "generator_for", lambda script: IDENTITY)
    monkeypatch.setattr(s.time, "sleep", lambda seconds: None)
    path, digest = three(tmp_path)
    with pytest.raises(getattr(s, error), match=match):
        _emit(tmp_path, path, digest, "live")
    assert len(service.calls) == 1 and not (tmp_path / "live" / s.VALUES_PATH).exists()


@pytest.mark.parametrize("case, match", [("between two spans", "overlaps 0 backward spans"),
                                         ("across two spans", "overlaps 2 backward spans")])
def test_a_published_apparition_not_overlapping_exactly_one_backward_span_is_refused(stand_ins, tmp_path, case,
                                                                                      match):
    (a1, b1), (a2, _b2) = published(2)
    row = (_row(b1 + timedelta(days=2), b1 + timedelta(days=10)) if case == "between two spans"
           else _row(a1 + timedelta(days=1), a2 + timedelta(days=1)))
    path, digest = transcription(tmp_path, [row])
    with pytest.raises(s.Refusal, match=match):
        _emit(tmp_path, path, digest, "live")


def test_an_arc_of_half_a_turn_or_more_is_refused(stand_ins, tmp_path, monkeypatch):
    monkeypatch.setattr(sys.modules[__name__], "AMPLITUDE", 100.0)
    path, digest = three(tmp_path)
    with pytest.raises(s.Refusal, match="an arc of"):
        _emit(tmp_path, path, digest, "live")


def test_a_backward_span_inside_the_published_years_that_nothing_overlaps_is_refused(stand_ins, tmp_path):
    rows = [_row(a, b) for a, b in published(3)]
    path, digest = transcription(tmp_path, [rows[0], rows[2]])
    with pytest.raises(s.Refusal, match="overlaps no published apparition"):
        _emit(tmp_path, path, digest, "live")


def test_the_grid_readers_take_a_caller_s_canonical_form_and_keep_their_own_by_default(tmp_path, monkeypatch):
    service = FakeService()
    monkeypatch.setattr(grid, "retrieve", service)
    request = {"request_id": "r", "query": s.query_for(command="199", start=datetime(2026, 1, 1),
                                                       stop=datetime(2026, 1, 1, 1), step_size="1 m")}
    got = grid.read_live(request, tmp_path / "r", address=s.ut.address, canonical_form=s.observer.canonical)
    again = grid.read_cached(request, tmp_path / "r", address=s.ut.address, canonical_form=s.observer.canonical)
    assert got.resource_sha256 == again.resource_sha256 and again.kind == "cache_read"
    with pytest.raises(Exception):  # ⭐ without it, the vector table's split: an observer table is not one
        grid.read_cached(request, tmp_path / "r", address=s.ut.address)


def test_responses_stating_two_meanings_are_refused(monkeypatch, tmp_path):
    class Drifting(FakeService):
        def __call__(self, url, *, cache, canonical):
            self.plant = {"meaning": MEANING_LINES + "  A later sentence.\n"} if self.calls else {}
            return super().__call__(url, cache=cache, canonical=canonical)

    monkeypatch.setattr(grid, "retrieve", Drifting())
    monkeypatch.setattr(s, "generator_for", lambda script: IDENTITY)
    monkeypatch.setattr(s.time, "sleep", lambda seconds: None)
    path, digest = three(tmp_path)
    with pytest.raises(s.Refusal, match="another meaning"):
        _emit(tmp_path, path, digest, "live")


def test_an_extremum_left_unpaired_inside_the_published_span_is_refused(stand_ins, tmp_path, monkeypatch):
    monkeypatch.setattr(s, "COARSE_MARGIN", timedelta(days=-5))  # the lattice opens inside the first span
    path, digest = three(tmp_path)
    with pytest.raises(s.Refusal, match="unpaired minimum"):
        _emit(tmp_path, path, digest, "live")


def test_one_backward_span_claimed_by_two_published_apparitions_is_refused(stand_ins, tmp_path):
    (a1, b1), (a2, b2), (a3, b3) = published(3)
    middle = a2 + (b2 - a2) / 2
    rows = [_row(a1, b1), _row(a2, middle), _row(middle + timedelta(minutes=1), b2), _row(a3, b3)]
    path, digest = transcription(tmp_path, rows)
    with pytest.raises(s.Refusal, match="one backward span overlaps two"):
        _emit(tmp_path, path, digest, "live")
