"""Each body's apparent geocentric state at the instants a file names for it: what is asked, what is written, what is
refused. ⭐ No network: the geocentric grid's synthetic service answers."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import sys
from fractions import Fraction
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "generators"))

import r1_at_instants as a  # noqa: E402

from saakshi.fixture import Generator, bits  # noqa: E402

_spec = importlib.util.spec_from_file_location("rate_stencil_helpers_a", ROOT / "tests" / "test_r1_rate_stencil.py")
helpers = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(helpers)

# Not one of them is a printed Julian date, and the file does not have them in order.
ASKED = [(301, 2461096.7755807377), (10, 2439382.7755807377), (301, 2439000.1234567891), (4, 2497996.5000000168),
         (301, 2461096.7755807382)]


def _file(tmp_path, asked=ASKED, change=None, name="asked.jsonl"):
    rows = [{"record": "row", "row_id": f"r{k}", "target": t, "jd_tdb": jd, "jd_tdb_bits": bits(jd)}
            for k, (t, jd) in enumerate(asked)]
    if change:
        change(rows)
    path = tmp_path / name
    path.write_text("".join(json.dumps(r) + "\n" for r in [{"record": "header"}, *rows]))
    return path, hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.fixture
def answers(monkeypatch):
    service = helpers._Dated()
    monkeypatch.setattr(a, "retrieve", service)
    monkeypatch.setattr(a.read, "__kwdefaults__", {**a.read.__kwdefaults__, "fetch": service, "sleep": lambda x: None})
    monkeypatch.setattr(a, "generator_for", lambda script: Generator(repo="github.com/insculptor/Saakshi", script=a.SCRIPT,
                                                                     commit="0" * 40))
    return service


def _run(tmp_path, name, *extra, **how):
    path, digest = _file(tmp_path, **how)
    assert a.main(["--instants", str(path), "--instants-sha256", digest, "--chunk-size", "2", "--out", str(tmp_path / name),
                   "--cache", str(tmp_path / "cache"), *extra]) == 0
    return [json.loads(x) for x in (tmp_path / name / a.VALUES_PATH).read_text().splitlines()]


def test_each_body_is_asked_at_its_own_instants_as_exact_decimals(answers, tmp_path):
    header, *rows = _run(tmp_path, "live")
    sent = [(q["COMMAND"], [Fraction(x) for x in q["TLIST"].strip("'").split(",")]) for q in answers.calls]
    moon = sorted(jd for t, jd in ASKED if t == 301)
    assert sent == [("'10'", [Fraction(ASKED[1][1])]), ("'301'", [Fraction(x) for x in moon[:2]]),
                    ("'301'", [Fraction(moon[2])]), ("'4'", [Fraction(ASKED[3][1])])]
    assert [(r["target"], r["jd_tdb"]) for r in rows] == [(10, ASKED[1][1]), *((301, x) for x in moon), (4, ASKED[3][1])]
    assert all(r["section"] == "state_lt_s" and len(r["value"]) == len(r["value_bits"]) == 9 for r in rows)
    assert header["request"]["instants"]["by_body"] == [{"target": 10, "count": 1}, {"target": 301, "count": 3},
                                                        {"target": 4, "count": 1}]
    assert header["request"]["instants"]["count"] == 5 and "budget_row" not in header
    assert [t["command"] for t in header["request"]["targets"]] == ["10", "301", "4"]


def test_the_run_from_the_cache_writes_the_same_values_and_sends_nothing(answers, tmp_path):
    live, sent = _run(tmp_path, "live"), len(answers.calls)
    assert _run(tmp_path, "again", "--from-cache") == live and len(answers.calls) == sent
    with pytest.raises(a.Refusal, match="never overwritten"):
        _run(tmp_path, "live")


def test_a_kept_answer_stands_in_for_no_other_request(answers, tmp_path):
    _run(tmp_path, "live")
    other = [(301, 2461096.7755807377), (10, 2439382.7755807377), (301, 2439000.25), (4, 2497996.5), (301, 2461097.5)]
    with pytest.raises(Exception):
        _run(tmp_path, "again", "--from-cache", asked=other, name="other.jsonl")


def test_an_answer_for_another_instant_stops_the_run(answers, tmp_path):
    answers.late = Fraction(1, 1000)
    with pytest.raises(a.Refusal):
        _run(tmp_path, "live")
    assert not (tmp_path / "live").exists()


@pytest.mark.parametrize("change, why", [
    (lambda rows: rows.append(dict(rows[0])), "twice"),
    (lambda rows: rows[0].update(jd_tdb=2461096.5), "different numbers"),
    (lambda rows: rows[0].update(target=399), "not a body"),
    (lambda rows: rows[0].update(target=True), "not a body"),
    (lambda rows: rows.clear(), "names no instant"),
])
def test_a_file_that_is_not_one_of_instants_is_refused_before_any_request(answers, tmp_path, change, why):
    with pytest.raises(a.Refusal, match=why):
        _run(tmp_path, "live", change=change)
    assert not answers.calls


def test_another_file_and_an_empty_request_are_refused(answers, tmp_path):
    path, _ = _file(tmp_path)
    with pytest.raises(a.Refusal, match="sha256"):
        a.read_instants(path, "0" * 64)
    with pytest.raises(a.Refusal, match="0 instants"):
        a.plan({10: [2451545.0]}, 0)
