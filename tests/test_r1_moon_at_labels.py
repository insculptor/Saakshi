"""The Moon's states at labels of UTC: the time argument, which instants a log names, the echo, and a refused start."""

from __future__ import annotations

import hashlib
import json
import sys
from fractions import Fraction
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "generators"))

import knife_edge_ayanamsha as ayanamsha  # noqa: E402
import knife_edge_record as record  # noqa: E402
import r1_moon_at_labels as moon  # noqa: E402

PAIRS = [("2003-07-01T02:00:00", "2003-07-01T02:00:01"), ("2003-07-01T09:00:00", "2003-07-01T09:00:01"),
         ("2003-07-02T01:00:00", "2003-07-02T01:00:01")]
LOG = "".join(json.dumps({"n": n, "before": a, "after": b}) + "\n" for n, (a, b) in enumerate(PAIRS, 1)).encode()
START = "2003-07-01T00:00:00"


def test_the_time_argument_is_the_label_the_leap_seconds_and_32_184_seconds():
    assert moon.tt_of("2000-01-01T11:58:55") == 2451545 - Fraction(816, 1000) / 86400
    assert (moon.tt_of("2006-01-01T00:00:00") - moon.tt_of("2005-12-31T23:59:60")) * 86400 == 1
    assert (moon.tt_of("2005-12-31T23:59:60") - moon.tt_of("2005-12-31T23:59:59")) * 86400 == 1


@pytest.mark.parametrize("label", ["2000-01-01T00:00:00", START, "2005-12-31T23:59:60", "2009-01-01T00:00:00", "2012-03-01T00:00:00",
                                   "2012-07-01T00:00:00", "2015-06-30T23:59:60",
                                   "2016-02-29T23:59:59", "2026-12-31T23:59:59"])
def test_the_three_programs_that_work_out_tt_agree(label):
    tt = moon.tt_of(label)
    assert (tt - 2451545) * 86_400_000 == record.tt_milliseconds(label)
    assert float(tt) == ayanamsha.tt_day(label)
    one = moon.instant(label)
    assert one.tt_parts[0] % 1 == 0.5 and 0.0 <= one.tt_parts[1] < 1.0
    assert abs(sum(map(Fraction, one.tt_parts)) - tt) < Fraction(1, 2 ** 53)
    tdb = moon.tdb_minus_tt(tt)
    assert abs(tdb - record.tdb_minus_tt(record.tt_milliseconds(label))) < 1e-15 and abs(tdb) < 0.002
    assert abs(Fraction(one.jd_tdb) - tt - Fraction(tdb) / 86400) <= Fraction(1, 2 ** 32)


@pytest.mark.parametrize("label", ["2003-06-30T23:59:60", "2003-02-29T00:00:00", "2003-01-01T24:00:00",
                                   "2003-01-01 00:00:00", "1998-12-31T23:59:59", "2027-01-01T00:00:00"])
def test_a_label_that_does_not_exist_or_is_outside_the_table_is_refused(label):
    with pytest.raises(moon.Refusal):
        moon.tt_of(label)
    with pytest.raises(ayanamsha.Refusal):
        ayanamsha.tt_day(label)


def test_a_pair_is_the_line_s_and_a_way_is_the_start_and_every_line_before():
    assert moon.labels_of(LOG, 2, None) == list(PAIRS[1])
    assert moon.labels_of(LOG, 3, START) == [START, *PAIRS[0], *PAIRS[1]]
    assert moon.labels_of(LOG, 1, START) == [START]


@pytest.mark.parametrize("line", [0, 4])
def test_a_line_that_the_log_does_not_have_is_refused(line):
    with pytest.raises(moon.Refusal):
        moon.labels_of(LOG, line, None)


def test_a_log_with_a_gap_and_labels_that_do_not_rise_are_refused():
    with pytest.raises(moon.Refusal, match="numbered"):
        moon.labels_of(LOG.replace(b'"n": 2', b'"n": 5'), 1, None)
    with pytest.raises(moon.Refusal, match="rise"):
        moon.instants_of([PAIRS[1][0], PAIRS[0][0]])


def test_the_instants_are_sent_as_their_exact_decimals_twenty_in_a_request():
    labels = [f"2003-07-01T00:{m:02d}:00" for m in range(45)]
    instants = moon.instants_of(labels)
    requests = moon.plan(instants)
    assert [len(r["instants"]) for r in requests] == [20, 20, 5]
    sent = [t for r in requests for t in r["query"]["TLIST"].strip("'").split(",")]
    assert [Fraction(t) for t in sent] == [Fraction(i.jd_tdb) for i in instants]
    assert all(r["query"]["COMMAND"].strip("'") == "301" for r in requests)


def _printed(jd: float, *, days: int = 0, off: int = 0) -> tuple[str, str]:
    import datetime
    seconds = round((Fraction(jd) - Fraction(4881175, 2)) * 86400 * 10 ** 4) + off
    moment = datetime.datetime(1970, 1, 1) + datetime.timedelta(microseconds=seconds * 100)
    day = round(Fraction(jd) * 10 ** 9) + days
    return f"{day // 10 ** 9}.{day % 10 ** 9:09d}", moment.strftime("A.D. %Y-%b-%d %H:%M:%S.") + f"{moment.microsecond // 100:04d}"


def test_the_echo_is_held_as_near_as_it_is_printed():
    jd = moon.instant(PAIRS[0][0]).jd_tdb
    assert moon.echoed(_printed(jd), jd)
    assert not moon.echoed(_printed(jd, days=2), jd)
    assert not moon.echoed(_printed(jd, off=2), jd) and not moon.echoed(_printed(jd, off=-2), jd)
    assert not moon.echoed(("2452821.58", _printed(jd)[1]), jd)
    # ⛔ The next second of the same pair is another instant.
    assert not moon.echoed(_printed(moon.instant(PAIRS[0][1]).jd_tdb), jd)


def test_nothing_is_sent_for_another_log_or_for_a_way_without_its_start(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(moon, "retrieve", lambda *a, **k: pytest.fail("a request was sent"))
    log = tmp_path / "log.jsonl"
    log.write_bytes(LOG)
    asked = ["--log", str(log), "--line", "2", "--out", str(tmp_path / "o"), "--record", str(tmp_path / "r"), "--plan-only"]
    right = ["--log-sha256", hashlib.sha256(LOG).hexdigest()]
    with pytest.raises(moon.Refusal, match="not the one named"):
        moon.main([*asked, "--log-sha256", "0" * 64, "--pair"])
    for wrong in (["--way"], ["--pair", "--start", START]):
        with pytest.raises(moon.Refusal, match="--start"):
            moon.main([*asked, *right, *wrong])
    assert moon.main([*asked, *right, "--way", "--start", START]) == 0
    assert "3 instants" in capsys.readouterr().out and not (tmp_path / "o").exists()
