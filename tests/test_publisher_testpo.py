"""The published test-value file read from the copy a live run kept: what it is held to, and what it never does.

⭐ The refusals need no ephemeris library — the generator imports those inside `main` — so they are
checked where continuous integration can see them. The last section runs the whole generator over
the pinned kernel, wherever it and the kept copy are present, with the network made to fail.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import sys
from pathlib import Path

import pytest

from saakshi.acquisition import Retrieval
from saakshi.fixture import Generator
from saakshi.provenance import today

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "generators" / "publisher_testpo.py"
_spec = importlib.util.spec_from_file_location("publisher_testpo", SCRIPT)
gen = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = gen
_spec.loader.exec_module(gen)  # type: ignore[union-attr]

IDENTIFICATION = "DE-0440LE-0440        1549-DEC-21 00:00  JD   2287184.50 to   2650-JAN-25 00:00  JD   2688976.50"
COPY = (
    f"{IDENTIFICATION}\nEOT\n"
    "440  1850.01.01 2396758.5  6 10  2        0.76125198340557265198\n"
).encode("ascii")


def _record(payload: bytes, **change) -> list[dict]:
    """An acquisition record shaped like the one a live run writes, for `payload`."""
    digest = hashlib.sha256(payload).hexdigest()
    header = {
        "record": "header",
        "fixture_kind": "provenance_record",
        "reference": "instrument",
        "oracle": {"artifact_acquired": "testpo.440"},
        "record_date": "2026-08-14",
    }
    retrieval = {
        "record": "row",
        "finding": "retrieval",
        "url": gen.TESTPO_URL,
        "final_url": gen.TESTPO_URL,
        "http_status": 200,
        "resource_bytes": len(payload),
        "resource_sha256": digest,
        "size_bytes": len(payload),
        "sha256": digest,
        "retrieved_on": "2026-08-14",
    }
    identification = {"record": "row", "finding": "identification_line", "value": IDENTIFICATION}
    header.update(change.pop("header", {}))
    retrieval.update(change.pop("retrieval", {}))
    identification.update(change.pop("identification", {}))
    assert not change
    return [header, retrieval, {"record": "row", "finding": "digest_reproduction"}, identification]


def _write(tmp_path: Path, lines: list[dict], payload: bytes = COPY) -> tuple[Path, Path]:
    cache, record = tmp_path / "testpo.440", tmp_path / "record.jsonl"
    cache.write_bytes(payload)
    record.write_text("".join(json.dumps(line) + "\n" for line in lines), encoding="utf-8")
    return cache, record


# --- the copy, held to its record -------------------------------------------------------------------------------


def test_a_kept_copy_is_read_with_its_record_date_and_digest(tmp_path) -> None:
    cache, record = _write(tmp_path, _record(COPY))
    kept = gen.read_kept_copy(cache, record)
    assert kept.payload == COPY
    assert kept.sha256 == hashlib.sha256(COPY).hexdigest() and kept.size_bytes == len(COPY)
    assert kept.acquired == "2026-08-14"
    assert kept.record_sha256 == hashlib.sha256(record.read_bytes()).hexdigest()
    assert kept.identification == IDENTIFICATION


def test_a_record_without_the_resource_fields_is_still_read(tmp_path) -> None:
    lines = _record(COPY)
    del lines[1]["resource_sha256"], lines[1]["resource_bytes"]
    cache, record = _write(tmp_path, lines)
    assert gen.read_kept_copy(cache, record).sha256 == hashlib.sha256(COPY).hexdigest()


REFUSALS = {
    "a header of another kind": ({"header": {"fixture_kind": "numeric_pin"}}, "not an instrument's"),
    "a header of another reference": ({"header": {"reference": "R2"}}, "not an instrument's"),
    "a record of another artifact": ({"header": {"oracle": {"artifact_acquired": "testpo.441"}}}, "not an instrument's"),
    "a header that is not one": ({"header": {"record": "row"}}, "not an instrument's"),
    "another address": ({"retrieval": {"url": gen.TESTPO_URL + "x"}}, "not a 200 answer"),
    "answered from another address": ({"retrieval": {"final_url": "https://example.invalid/testpo.440"}},
                                      "not a 200 answer"),
    "another status": ({"retrieval": {"http_status": 304}}, "not a 200 answer"),
    "another digest": ({"retrieval": {"sha256": "0" * 64}}, "sha256"),
    "another size": ({"retrieval": {"size_bytes": len(COPY) + 1}}, "size_bytes"),
    "another resource digest": ({"retrieval": {"resource_sha256": "0" * 64}}, "resource_sha256"),
    "another resource size": ({"retrieval": {"resource_bytes": 1}}, "resource_bytes"),
    "no date": ({"retrieval": {"retrieved_on": ""}}, "no date"),
    "a date that is not text": ({"retrieval": {"retrieved_on": 20260814}}, "no date"),
    "a date that is not one": ({"retrieval": {"retrieved_on": "not a date"}}, "not an ISO date"),
    "a date in another spelling": ({"retrieval": {"retrieved_on": "20260814"}}, "not an ISO date"),
    "a date other than the record's": ({"retrieval": {"retrieved_on": "2031-01-01"}}, "not an ISO date equal"),
    "a record with no date of its own": ({"header": {"record_date": None}}, "not an ISO date equal"),
    "the same date, not in ISO spelling, in both places": (
        {"header": {"record_date": "20260814"}, "retrieval": {"retrieved_on": "20260814"}}, "not an ISO date"),
    "another identification line": ({"identification": {"value": IDENTIFICATION + " "}}, "identification line"),
}


@pytest.mark.parametrize("change, message", list(REFUSALS.values()), ids=list(REFUSALS))
def test_a_record_that_does_not_attest_the_copy_is_refused(tmp_path, change, message) -> None:
    cache, record = _write(tmp_path, _record(COPY, **change))
    with pytest.raises(SystemExit, match=message):
        gen.read_kept_copy(cache, record)


@pytest.mark.parametrize("finding", ["retrieval", "identification_line"])
@pytest.mark.parametrize("count", [0, 2])
def test_exactly_one_row_of_each_finding_is_required(tmp_path, finding, count) -> None:
    lines = _record(COPY)
    row = next(line for line in lines if line.get("finding") == finding)
    lines = [line for line in lines if line is not row] + [row] * count
    cache, record = _write(tmp_path, lines)
    with pytest.raises(SystemExit, match=f"{count} `{finding}` rows"):
        gen.read_kept_copy(cache, record)


def test_a_copy_changed_after_it_was_recorded_is_refused(tmp_path) -> None:
    changed = COPY.replace(b"0.7612", b"0.7613")
    cache, record = _write(tmp_path, _record(COPY), payload=changed)
    with pytest.raises(SystemExit, match="not the bytes that were retrieved"):
        gen.read_kept_copy(cache, record)


@pytest.mark.parametrize("missing", ["testpo.440", "record.jsonl"])
def test_a_missing_copy_or_record_is_refused_not_fetched(tmp_path, monkeypatch, missing) -> None:
    monkeypatch.setattr(gen, "retrieve", lambda *a, **k: pytest.fail("a cache read sent a request"))
    cache, record = _write(tmp_path, _record(COPY))
    (tmp_path / missing).unlink()
    with pytest.raises(SystemExit, match="never falls back to a request"):
        gen.read_kept_copy(cache, record)


@pytest.mark.parametrize("text", [b"not json\n", b'["a list"]\n', b""], ids=["not-json", "not-objects", "empty"])
def test_a_record_that_is_not_json_lines_of_objects_is_refused(tmp_path, text) -> None:
    cache, record = _write(tmp_path, _record(COPY))
    record.write_bytes(text)
    with pytest.raises(SystemExit, match="not a JSON-lines record"):
        gen.read_kept_copy(cache, record)


# --- the cited record, placed where the fixture cites it ---------------------------------------------------------


def _checked(tmp_path: Path) -> tuple[Path, str]:
    _, record = _write(tmp_path, _record(COPY))
    return record, hashlib.sha256(record.read_bytes()).hexdigest()


def test_the_cited_record_is_placed_at_the_path_the_fixture_cites(tmp_path) -> None:
    record, digest = _checked(tmp_path)
    placed = gen.place_cited_record(tmp_path / "out", record, digest)
    assert placed == tmp_path / "out" / gen.ACQUISITION_RECORD_PATH
    assert placed.read_bytes() == record.read_bytes()


def test_the_same_record_already_there_is_left_alone(tmp_path) -> None:
    record, digest = _checked(tmp_path)
    placed = tmp_path / "out" / gen.ACQUISITION_RECORD_PATH
    placed.parent.mkdir(parents=True)
    placed.write_bytes(record.read_bytes())
    assert gen.place_cited_record(tmp_path / "out", record, digest) == placed


@pytest.mark.parametrize("held", ["another record", "a directory"])
def test_something_else_at_the_cited_path_is_refused(tmp_path, held) -> None:
    record, digest = _checked(tmp_path)
    placed = tmp_path / "out" / gen.ACQUISITION_RECORD_PATH
    placed.parent.mkdir(parents=True)
    if held == "a directory":
        placed.mkdir()
    else:
        placed.write_text('{"record": "header"}\n', encoding="utf-8")
    with pytest.raises(SystemExit, match="cites one record and holds another"):
        gen.place_cited_record(tmp_path / "out", record, digest)
    if held != "a directory":
        assert placed.read_text(encoding="utf-8") == '{"record": "header"}\n'


def test_a_record_changed_after_it_was_checked_is_refused(tmp_path) -> None:
    record, _ = _checked(tmp_path)
    with pytest.raises(SystemExit, match="changed after it was checked"):
        gen.place_cited_record(tmp_path / "out", record, "0" * 64)
    assert not (tmp_path / "out" / gen.ACQUISITION_RECORD_PATH).exists()


# --- the two flags ----------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "extra",
    [["--from-cache"], ["--acquisition-record", "r.jsonl"]],
    ids=["a-cache-read-with-no-record", "a-record-with-no-cache-read"],
)
def test_the_two_flags_come_together_or_not_at_all(monkeypatch, capsys, extra) -> None:
    monkeypatch.setattr(gen, "generator_for", lambda _script: pytest.fail("ran past the flag check"))
    monkeypatch.setattr(gen, "retrieve", lambda *a, **k: pytest.fail("ran past the flag check"))
    monkeypatch.setattr(sys, "argv", ["publisher_testpo.py", "--kernel", "k.bsp", "--out", "o", *extra])
    with pytest.raises(SystemExit) as stop:
        gen.main()
    assert stop.value.code == 2
    assert "given together or not at all" in capsys.readouterr().err


# --- the whole generator over the pinned kernel, where present ----------------------------------------------------

KEPT = ROOT / "cache" / "testpo.440"

#: ⭐ The control: each kernel's own counts, as every earlier run over it gave them.
COUNTS = {
    "de440s": (3099, {"quantity_not_carried_by_this_kernel": 1847, "epoch_outside_this_kernel_span": 8255},
               "The publisher's set has epochs outside the span of the kernel supplied here"),
    "de440": (11354, {"quantity_not_carried_by_this_kernel": 1847},
              "The kernel supplied here spans every epoch in the publisher's set"),
}


@pytest.mark.parametrize("stem", list(COUNTS))
def test_a_cache_read_sends_nothing_writes_no_record_and_cites_the_earlier_one(tmp_path, monkeypatch, stem) -> None:
    for name in ("numpy", "spiceypy", "jplephem"):
        pytest.importorskip(name)
    kernel = ROOT / "cache" / "kernels" / f"{stem}.bsp"
    if not (kernel.is_file() and KEPT.is_file()):
        pytest.skip("the pinned kernel or the kept copy is not present")
    payload = KEPT.read_bytes()
    first = next(line.strip() for line in payload.decode("ascii").splitlines() if line.strip())
    cache = tmp_path / "cache"
    cache.mkdir()
    (cache / "testpo.440").write_bytes(payload)
    _, record = _write(tmp_path, _record(payload, identification={"value": first}), payload=payload)
    out = tmp_path / "out"
    identity = Generator(repo="github.com/insculptor/Saakshi", script="generators/publisher_testpo.py", commit="0" * 40)
    monkeypatch.setattr(gen, "generator_for", lambda _script: identity)
    monkeypatch.setattr(gen, "retrieve", lambda *a, **k: pytest.fail("a cache read sent a request"))
    monkeypatch.setattr(
        sys,
        "argv",
        ["publisher_testpo.py", "--kernel", str(kernel), "--out", str(out), "--cache", str(cache),
         "--from-cache", "--acquisition-record", str(record)],
    )
    assert gen.main() == 0

    # ⭐ No record written: the earlier one's own bytes, at the path the fixture cites.
    assert (out / gen.ACQUISITION_RECORD_PATH).read_bytes() == record.read_bytes()
    lines = (out / "kernel" / stem / "publisher-test-values.jsonl").read_text(encoding="utf-8").splitlines()
    header = json.loads(lines[0])
    artifact = header["oracle"]["test_artifact"]
    assert artifact["sha256"] == hashlib.sha256(payload).hexdigest() and artifact["size_bytes"] == len(payload)
    assert artifact["acquired"] == "2026-08-14"
    assert artifact["retrieval"] == {"kind": "cache_read", "meaning": gen.RETRIEVAL_KINDS["cache_read"]}
    assert artifact["provenance_record"]["path"] == gen.ACQUISITION_RECORD_PATH
    assert artifact["provenance_record"]["sha256"] == hashlib.sha256(record.read_bytes()).hexdigest()
    assert artifact["identification_line"] == first
    assert header["request"]["regenerate"] == (
        f"generators/publisher_testpo.py --kernel <{stem}.bsp> --out <dir> --from-cache "
        "--acquisition-record <the record `oracle.test_artifact.provenance_record` cites>"
    )
    rows, excluded, note = COUNTS[stem]
    assert header["summary"]["rows_emitted"] == rows == len(lines) - 1
    assert header["summary"]["excluded_by_reason"] == excluded
    assert header["notes"][0].startswith(note)


def test_a_live_run_requests_records_and_dates_today(tmp_path, monkeypatch) -> None:
    """⭐ The live path, with the request answered by the kept bytes: unchanged but for its label."""
    for name in ("numpy", "spiceypy", "jplephem"):
        pytest.importorskip(name)
    kernel = ROOT / "cache" / "kernels" / "de440s.bsp"
    if not (kernel.is_file() and KEPT.is_file()):
        pytest.skip("the pinned kernel or the kept copy is not present")
    payload = KEPT.read_bytes()
    digest = hashlib.sha256(payload).hexdigest()
    sent = []

    def answer(url, *, cache, **_kw):
        sent.append(url)
        return Retrieval(url=url, final_url=url, status=200, size_bytes=len(payload), sha256=digest,
                         validators={}, payload=payload, prior_copy_agreed=None, resource=payload,
                         resource_sha256=digest)

    identity = Generator(repo="github.com/insculptor/Saakshi", script="generators/publisher_testpo.py", commit="0" * 40)
    monkeypatch.setattr(gen, "generator_for", lambda _script: identity)
    monkeypatch.setattr(gen, "retrieve", answer)
    out = tmp_path / "out"
    monkeypatch.setattr(sys, "argv", ["publisher_testpo.py", "--kernel", str(kernel), "--out", str(out),
                                      "--cache", str(tmp_path / "cache")])
    assert gen.main() == 0

    assert sent == [gen.TESTPO_URL]
    written = out / gen.ACQUISITION_RECORD_PATH
    record_lines = [json.loads(line) for line in written.read_text(encoding="utf-8").splitlines()]
    assert record_lines[0]["record_date"] == today()
    assert next(r for r in record_lines if r.get("finding") == "retrieval")["retrieved_on"] == today()
    header = json.loads((out / "kernel" / "de440s" / "publisher-test-values.jsonl").read_text(encoding="utf-8")
                        .splitlines()[0])
    artifact = header["oracle"]["test_artifact"]
    assert artifact["retrieval"] == {"kind": "live_request", "meaning": gen.RETRIEVAL_KINDS["live_request"]}
    assert artifact["acquired"] == today()
    assert artifact["provenance_record"]["sha256"] == hashlib.sha256(written.read_bytes()).hexdigest()
    assert header["request"]["regenerate"] == "generators/publisher_testpo.py --kernel <de440s.bsp> --out <dir>"
    # ⭐ The record the live run writes is one the cache read accepts.
    (tmp_path / "cache").mkdir(exist_ok=True)
    (tmp_path / "cache" / "testpo.440").write_bytes(payload)
    assert gen.read_kept_copy(tmp_path / "cache" / "testpo.440", written).acquired == today()
