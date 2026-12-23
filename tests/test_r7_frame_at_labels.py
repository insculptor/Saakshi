"""The frame at labels of UTC: what the header says of the time argument, and which values file is taken."""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "generators"))

import r1_moon_at_labels as moon  # noqa: E402
import r7_frame_at_labels as at_labels  # noqa: E402
import r7_frame_of_date as frame  # noqa: E402

from saakshi.fixture import Generator, bits  # noqa: E402

IDENTITY = Generator(repo="github.com/insculptor/Saakshi", script=at_labels.SCRIPT, commit="0" * 40)
LABELS = ("2003-07-01T02:00:00", "2003-07-01T02:00:01")


@pytest.fixture
def argv(monkeypatch, tmp_path):
    """Stand-ins for the pins, the build and the driver; the values file has two rows."""
    pins = []
    for option, constant in (("--sofa-tarball", "TARBALL_SHA256"), ("--licence", "LICENCE_SHA256"),
                             ("--terms-page", "TERMS_PAGE_SHA256")):
        path = tmp_path / f"{constant}.bin"
        path.write_bytes(option.encode())
        monkeypatch.setattr(frame, constant, hashlib.sha256(path.read_bytes()).hexdigest())
        pins += [option, str(path)]
    monkeypatch.setattr(at_labels, "generator_for", lambda script: IDENTITY)
    monkeypatch.setattr(frame, "read_build", lambda b, s: {"library": "a build"})
    monkeypatch.setattr(frame, "build_at_tt_driver", lambda b, s, w: (w, {"source": {"path": "p"}}))
    one = {name: bits(2.0 if name == "true_obliquity" else 1.0) for name in frame.AT_TT_FIELDS}
    monkeypatch.setattr(frame, "run_at_tt_driver", lambda binary, instants: [
        {**one, "t1": i["tt_parts_bits"][0], "t2": i["tt_parts_bits"][1]} for i in instants])

    def make(script=moon.SCRIPT):
        rows = [{"record": "row", "jd_tdb": i.jd_tdb, "jd_tdb_bits": bits(i.jd_tdb), "tt_parts": list(i.tt_parts),
                 "tt_parts_bits": [bits(x) for x in i.tt_parts]} for i in map(moon.instant, LABELS)]
        values = tmp_path / "values.jsonl"
        values.write_text("".join(json.dumps(x) + "\n" for x in [{"generator": {"script": script}}, *rows]))
        digest = hashlib.sha256(values.read_bytes()).hexdigest()
        return [*pins, "--values", str(values), "--values-sha256", digest, "--sofa-build", "b", "--sofa-source", "s",
                "--out", str(tmp_path / "out.jsonl")], digest
    return make


def test_the_header_says_that_the_time_came_from_utc_by_the_values_file(argv, tmp_path):
    args, digest = argv()
    assert at_labels.main(args) == 0
    header, *rows = map(json.loads, (tmp_path / "out.jsonl").read_text().splitlines())
    said = header["oracle"]["time_argument"]
    assert (said["scale"], said["from"], said["conversion"]) == ("TT", "UTC", "leap_seconds_plus_32_184_s")
    assert said["instants"]["file_sha256"] == digest and moon.SCRIPT in said["instants"]["produced_by"]
    assert header["generator"]["script"] == at_labels.SCRIPT and "budget_row" not in header
    assert [r["section"] for r in rows] == list(frame.FRAME_SECTIONS) * 2
    assert {tuple(r["tt_parts_bits"]) for r in rows} == {tuple(map(bits, moon.instant(x).tt_parts)) for x in LABELS}
    with pytest.raises(frame.Refusal, match="exists"):
        at_labels.main(args)


def test_another_program_s_values_file_is_refused(argv, tmp_path):
    args, _digest = argv(script="generators/another.py")
    with pytest.raises(frame.Refusal, match="not one of"):
        at_labels.main(args)
    assert not (tmp_path / "out.jsonl").exists()
