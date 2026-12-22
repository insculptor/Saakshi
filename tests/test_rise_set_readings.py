"""Rising and setting at a stated list of requests: the list, the children, the rows.

⭐ The refusals and the child's own text run anywhere, against a stand-in library. The end-to-end half runs where the
binding and the pinned data files are present.
"""

from __future__ import annotations

import hashlib
import importlib.util
import io
import itertools
import json
import math
import sys
import types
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


gen = _load("rise_set_readings")
base, bits = gen.base, gen.bits
from saakshi.fixture import Generator, check_jsonl  # noqa: E402  (the generator put the package on the path)


def _request(name="r1", **over):
    return {"id": name, "sets": ["a"], "path": "data_files", "start_bits": bits(2461119.5), "body": "sun",
            "event_word": 257, "longitude": 80.0, "latitude": 26.0, "height": 0.0, "pressure": None,
            "temperature": None, "flag_word": 2, **over}


def _file(tmp_path, *requests):
    path = tmp_path / "requests.jsonl"
    path.write_text("".join(json.dumps(r) + "\n" for r in requests), encoding="utf-8")
    return path, hashlib.sha256(path.read_bytes()).hexdigest()


# --------------------------------------------------------------------------------------
# The requests
# --------------------------------------------------------------------------------------


def test_a_request_file_is_read_whole_and_only_by_its_digest(tmp_path):
    path, digest = _file(tmp_path, _request(), _request("r2", pressure=0.0, temperature=0.0))
    assert [r["id"] for r in gen.read_requests(path, digest)] == ["r1", "r2"]
    with pytest.raises(gen.Refusal, match="not the one named"):
        gen.read_requests(path, "0" * 64)


@pytest.mark.parametrize("requests, match", [
    ([_request(), _request()], "two with one id"), ([], "no request"),
    ([_request(pressure=0.0)], "together"), ([_request(height=0)], "no finite double"),
    ([_request(latitude=float("nan"))], "no finite double"), ([_request(path="elsewhere")], "path"),
    ([_request(body="mars")], "body"), ([_request(event_word=1.0)], "not an integer"),
    ([_request(flag_word=True)], "not an integer"), ([{**_request(), "more": 1}], "keys")])
def test_a_request_that_is_not_whole_is_refused(tmp_path, requests, match):
    path, digest = _file(tmp_path, *requests)
    with pytest.raises(gen.Refusal, match=match):
        gen.read_requests(path, digest)


# --------------------------------------------------------------------------------------
# The child's own text, with a stand-in library in its place
# --------------------------------------------------------------------------------------


class StandInError(Exception):
    pass


def _stand_in():
    lib = types.ModuleType("swisseph")
    lib.Error, lib.version = StandInError, base.LIBRARY_PIN
    lib.set_ephe_path = lambda path: None

    def rise_trans(start, body, word, site, atpress=0.0, attemp=0.0, flags=2):
        if site[1] > 80.0:
            raise StandInError("nothing at /somewhere/data")
        if site[1] > 70.0:
            return -2, (0.0,) * 10
        return 0, (start + 0.25 + atpress / 1e6 + body, *(0.0,) * 9)

    lib.rise_trans = rise_trans
    lib.deltat_ex = lambda t, word: 0.0008
    lib.calc_ut = lambda t, body, word: ((t, 0.0, 1.0, 0.0, 0.0, 0.0), word)
    lib.get_tid_acc = lambda: -25.8
    return lib


def _in_process(monkeypatch, **over):
    numbers = itertools.count()

    def run(spec, work_dir):
        out = io.StringIO()
        monkeypatch.setitem(sys.modules, "swisseph", _stand_in())
        monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(spec)))
        monkeypatch.setattr(sys, "stdout", out)
        try:
            exec(compile(gen._CHILD, "child", "exec"), {"__name__": "child"})
        finally:
            monkeypatch.undo()
        got = json.loads(out.getvalue())
        got.update(fresh_interpreter=True, nonce=str(next(numbers)))  # one process here: said for it, not by it
        got.update(over)
        return got

    return run


REQUESTS = [_request(), _request("r2", pressure=0.0, temperature=0.0), _request("r3", body="moon", flag_word=4,
            path="empty_directory"), _request("r4", latitude=75.0), _request("r5", latitude=85.0),
            _request("r6", path="never_set", flag_word=4)]
PATHS = {"data_files": "/somewhere/data", "empty_directory": "/somewhere/empty", "never_set": None}
ROLES = {v: k for k, v in PATHS.items() if v}


def test_left_out_and_two_zeros_are_two_calls(monkeypatch):
    run = _in_process(monkeypatch)
    calls = [run({"path": "p", "witness": False, "readings": [gen.child_reading(r)]}, "w")["calls"][1]
             for r in REQUESTS[:2]]
    assert sorted(calls[0]["keywords"]) == ["flags"]
    assert sorted(calls[1]["keywords"]) == ["atpress", "attemp", "flags"]
    assert calls[1]["keywords"]["atpress"] == {"bits": bits(0.0)}


def test_a_path_that_is_never_set_is_not_in_the_calls(monkeypatch):
    got = _in_process(monkeypatch)({"path": None, "witness": False, "readings": [gen.child_reading(REQUESTS[5])]}, "w")
    assert [c["function"] for c in got["calls"]] == ["rise_trans"]


def test_every_kind_of_return_becomes_a_row(monkeypatch):
    plain, permuted = gen.measure(REQUESTS, PATHS, gen.Readers("w", 1, _in_process(monkeypatch)))
    rows = gen.reading_rows(REQUESTS, plain, ROLES)
    assert [r.get("return_code") for r in rows] == [0, 0, 0, -2, None, 0]
    assert rows[4]["library_error"] == "nothing at <data_files>" and rows[3]["asked_after_at"] == "start"
    assert rows[0]["values"][0] == 2461119.75 and rows[0]["position"][0] == 2461119.75
    assert rows[3]["position"][0] == 2461119.5 and len(rows[3]["values"]) == 10
    assert rows[5]["asked_after_at"] == "nothing_asked" and "position" not in rows[5]
    assert rows[0]["air"] == "left_out" and "pressure" not in rows[0] and rows[1]["pressure_bits"] == bits(0.0)
    assert gen.summary_of(rows) == {"readings": 6, "by_return": {"code_0": 4, "code_minus_2": 1, "raised": 1},
                                    "witness_source_is_not_the_one_asked": 0}
    controls = gen.control_rows(REQUESTS, plain, permuted, ROLES)
    assert all(c["same_bits_as_section"] for c in controls)
    assert sorted(c["read_at_position"] for c in controls if c["flag_word"] == 2) == [0, 1, 2, 3]


def test_a_moved_control_and_another_source_are_counted(monkeypatch):
    plain, permuted = gen.measure(REQUESTS, PATHS, gen.Readers("w", 1, _in_process(monkeypatch)))
    position, answer = permuted["r1"]
    later = [bits(math.nextafter(gen.value_of(answer["times"][0]), 1e9)), *answer["times"][1:]]
    permuted["r1"] = (position, {**answer, "times": later})
    plain[1]["returned_flag"] = 4
    assert sum(not c["same_bits_as_section"] for c in gen.control_rows(REQUESTS, plain, permuted, ROLES)) == 1
    assert gen.summary_of(gen.reading_rows(REQUESTS, plain, ROLES))["witness_source_is_not_the_one_asked"] == 1


@pytest.mark.parametrize("over, match", [
    ({"version": "2.10.02"}, "reports"), ({"fresh_interpreter": False}, "loaded before"), ({"calls": []}, "declared"),
    ({"nonce": "n"}, "one child"), ({"answers": []}, "another number"),
    ({"answers": [{"code": 0, "times": [bits(1.0)] * 9}]}, "ten finite")])
def test_a_child_that_is_not_as_declared_is_refused(monkeypatch, over, match):
    with pytest.raises(gen.Refusal, match=match):
        gen.measure(REQUESTS[:2], PATHS, gen.Readers("w", 1, _in_process(monkeypatch, **over)))


def test_both_files_are_within_the_contract(monkeypatch, tmp_path):
    plain, permuted = gen.measure(REQUESTS, PATHS, gen.Readers("w", 1, _in_process(monkeypatch)))
    rows, controls = gen.reading_rows(REQUESTS, plain, ROLES), gen.control_rows(REQUESTS, plain, permuted, ROLES)
    files = gen.files_of(REQUESTS, rows, controls, requests_sha256="0" * 64, version=base.LIBRARY_PIN,
                         binding=base.BINDING_PIN, data_files={"set": "stand-in"},
                         generator=Generator("r", gen.SCRIPT, "0" * 40))
    for path, header, rows_, sections in files:
        check_jsonl(tmp_path / path, header, rows_, declared_sections=sections)
        assert header.classification == {sections[0]: {"class": "reference_only"}}


def test_the_order_is_one_permutation():
    assert sorted(gen.permutation(50)) == list(range(50)) and gen.permutation(50) != list(range(50))


# --------------------------------------------------------------------------------------
# End to end, where the binding is present
# --------------------------------------------------------------------------------------

swe_present = importlib.util.find_spec("swisseph") is not None
EPHE = ROOT / "cache" / "ephe"


@pytest.mark.skipif(not (swe_present and EPHE.is_dir()), reason="needs the binding and the pinned data files")
def test_real_children_return_events_and_their_source(tmp_path):
    empty, work = tmp_path / "empty", tmp_path / "work"
    empty.mkdir()
    work.mkdir()
    requests = [_request(), _request("r2", path="empty_directory", flag_word=4), _request("r3", latitude=89.0),
                _request("r4", path="never_set", flag_word=4)]
    paths = {"empty_directory": str(empty), "data_files": str(EPHE.resolve()), "never_set": None}
    plain, permuted = gen.measure(requests, paths, gen.Readers(str(work), 3))
    rows = gen.reading_rows(requests, plain, {v: k for k, v in paths.items() if v})
    assert [r["return_code"] for r in rows[:2]] == [0, 0]
    assert all(0.0 < r["values"][0] - r["search_start_jd_ut"] < 1.0 for r in rows[:2])
    assert [r["position_source"] for r in rows[:2]] == [2, 4]
    assert len(gen.control_rows(requests, plain, permuted, {})) == 4
    base.require_empty(empty, "empty directory")
    base.require_empty(work, "work directory")
