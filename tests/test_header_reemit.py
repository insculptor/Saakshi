"""Header-only re-emit: the rows kept as bytes, the header changed at the named members and nowhere else.

Stand-in files only.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import sys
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


hr = _load("header_reemit")
Refused = hr.Refused

HEADER = {
    "record": "header",
    "reference": "RX",
    "oracle": {"time_argument": {"conversion": "spelled:one-way", "instants": {"file_sha256": "a" * 64}}, "x": 1},
    "tag_row": "Z9",
    "notes": ["caf\u00e9", 1.5e-300],
}
ROWS = b'{"record": "row", "v": 0.1}\n{"record": "row", "v": 1e-320, "s": "\\u00e9"}\n'
EDITS = [
    {"op": "drop", "path": ["tag_row"], "was": "Z9"},
    {"op": "set", "path": ["oracle", "time_argument", "conversion"], "was": "spelled:one-way", "value": "closed_token"},
    {"op": "set", "path": ["oracle", "time_argument", "instants", "file_sha256"], "was": "a" * 64, "value": "b" * 64},
]


def _src(tmp_path: Path, header=HEADER, rows=ROWS) -> tuple[Path, str]:
    p = tmp_path / "src.jsonl"
    data = hr.serialise(header) + b"\n" + rows
    p.write_bytes(data)
    return p, hashlib.sha256(data).hexdigest()


def test_form_keeps_rows_and_changes_only_named(tmp_path):
    p, s = _src(tmp_path)
    out = tmp_path / "o" / "out.jsonl"
    text = hr.form(p, s, EDITS, out)
    assert out.read_bytes() == text
    assert text.split(b"\n", 1)[1] == ROWS
    h = json.loads(text.split(b"\n", 1)[0])
    assert "tag_row" not in h
    assert h["oracle"]["time_argument"]["conversion"] == "closed_token"
    assert h["oracle"]["time_argument"]["instants"]["file_sha256"] == "b" * 64
    assert list(h) == ["record", "reference", "oracle", "notes"]
    proof = hr.hold(p.read_bytes(), text, EDITS)
    assert proof["rows"] == 2 and proof["rows_sha256"] == hashlib.sha256(ROWS).hexdigest()
    assert sorted(map(tuple, proof["header_paths_changed"])) == sorted(tuple(e["path"]) for e in EDITS)


def test_form_twice_is_byte_identical(tmp_path):
    p, s = _src(tmp_path)
    a = hr.form(p, s, EDITS, tmp_path / "first" / "f.jsonl")
    b = hr.form(p, s, EDITS, tmp_path / "again" / "f.jsonl")
    assert a == b


def test_refuses_wrong_source_digest(tmp_path):
    p, _ = _src(tmp_path)
    with pytest.raises(Refused, match="sha256"):
        hr.form(p, "0" * 64, EDITS, tmp_path / "out.jsonl")


def test_refuses_header_that_does_not_reserialise(tmp_path):
    p = tmp_path / "src.jsonl"
    data = json.dumps(HEADER, ensure_ascii=False).encode() + b"\n" + ROWS
    p.write_bytes(data)
    with pytest.raises(Refused, match="re-serialise"):
        hr.form(p, hashlib.sha256(data).hexdigest(), EDITS, tmp_path / "out.jsonl")


def test_refuses_compact_separators(tmp_path):
    p = tmp_path / "src.jsonl"
    data = json.dumps(HEADER, separators=(",", ":")).encode() + b"\n" + ROWS
    p.write_bytes(data)
    with pytest.raises(Refused, match="re-serialise"):
        hr.form(p, hashlib.sha256(data).hexdigest(), EDITS, tmp_path / "out.jsonl")


@pytest.mark.parametrize(
    "edit",
    [
        {"op": "drop", "path": ["tag_row"], "was": "Z8"},
        {"op": "set", "path": ["oracle", "x"], "was": 1.0, "value": 2},
        {"op": "set", "path": ["oracle", "nope"], "was": 1, "value": 2},
        {"op": "drop", "path": ["oracle", "time_argument", "instants", "nope"], "was": 1},
        {"op": "set", "path": ["oracle", "x"], "was": 1, "value": 1},
        {"op": "set", "path": ["oracle", "x"], "was": 1},
        {"op": "drop", "path": ["tag_row"], "was": "Z9", "value": "Z9"},
        {"op": "move", "path": ["tag_row"], "was": "Z9"},
        {"op": "drop", "path": [], "was": "Z9"},
        {"op": "drop", "path": ["tag_row"]},
    ],
)
def test_refuses_bad_edit(tmp_path, edit):
    p, s = _src(tmp_path)
    with pytest.raises(Refused):
        hr.form(p, s, [edit], tmp_path / "out.jsonl")


def test_refuses_overlapping_edits(tmp_path):
    p, s = _src(tmp_path)
    edits = [
        {"op": "set", "path": ["oracle", "x"], "was": 1, "value": 2},
        {"op": "set", "path": ["oracle"], "was": HEADER["oracle"], "value": {}},
    ]
    with pytest.raises(Refused, match="overlaps"):
        hr.form(p, s, edits, tmp_path / "out.jsonl")


def test_refuses_empty_edits(tmp_path):
    p, s = _src(tmp_path)
    with pytest.raises(Refused):
        hr.form(p, s, [], tmp_path / "out.jsonl")


def test_never_overwrites(tmp_path):
    p, s = _src(tmp_path)
    out = tmp_path / "out.jsonl"
    out.write_bytes(b"x")
    with pytest.raises(Refused, match="overwritten"):
        hr.form(p, s, EDITS, out)
    assert out.read_bytes() == b"x"


def test_refuses_no_rows_newline(tmp_path):
    p = tmp_path / "src.jsonl"
    data = hr.serialise(HEADER)
    p.write_bytes(data)
    with pytest.raises(Refused, match="newline"):
        hr.form(p, hashlib.sha256(data).hexdigest(), EDITS, tmp_path / "out.jsonl")


def test_refuses_non_header_first_line(tmp_path):
    rows_only = ROWS
    p = tmp_path / "src.jsonl"
    p.write_bytes(rows_only)
    with pytest.raises(Refused, match="header"):
        hr.form(p, hashlib.sha256(rows_only).hexdigest(), EDITS, tmp_path / "out.jsonl")


# hold's plants: each a re-emit that differs in one more way than named.


def _good(tmp_path) -> tuple[bytes, bytes]:
    p, s = _src(tmp_path)
    return p.read_bytes(), hr.form(p, s, EDITS, tmp_path / "good.jsonl")


def _swap_header(text: bytes, header: dict) -> bytes:
    return hr.serialise(header) + b"\n" + text.split(b"\n", 1)[1]


def test_hold_refuses_a_changed_row_byte(tmp_path):
    src, good = _good(tmp_path)
    with pytest.raises(Refused, match="rows"):
        hr.hold(src, good.replace(b"0.1}", b"0.10}"), EDITS)


def test_hold_refuses_a_dropped_trailing_newline(tmp_path):
    src, good = _good(tmp_path)
    with pytest.raises(Refused, match="rows"):
        hr.hold(src, good[:-1], EDITS)


def test_hold_refuses_an_unnamed_header_change(tmp_path):
    src, good = _good(tmp_path)
    h = json.loads(good.split(b"\n", 1)[0])
    h["oracle"]["x"] = 2
    with pytest.raises(Refused, match="not named"):
        hr.hold(src, _swap_header(good, h), EDITS)


def test_hold_refuses_an_added_member(tmp_path):
    src, good = _good(tmp_path)
    h = json.loads(good.split(b"\n", 1)[0])
    h["extra"] = None
    with pytest.raises(Refused, match="not named"):
        hr.hold(src, _swap_header(good, h), EDITS)


def test_hold_refuses_a_named_edit_not_made(tmp_path):
    src, good = _good(tmp_path)
    h = json.loads(good.split(b"\n", 1)[0])
    h["tag_row"] = "Z9"
    with pytest.raises(Refused):
        hr.hold(src, _swap_header(good, h), EDITS)


def test_hold_refuses_the_wrong_new_value(tmp_path):
    src, good = _good(tmp_path)
    h = json.loads(good.split(b"\n", 1)[0])
    h["oracle"]["time_argument"]["conversion"] = "other_token"
    with pytest.raises(Refused, match="not the edit"):
        hr.hold(src, _swap_header(good, h), EDITS)


def test_hold_refuses_a_type_change(tmp_path):
    src, good = _good(tmp_path)
    h = json.loads(good.split(b"\n", 1)[0])
    h["oracle"]["x"] = 1.0
    with pytest.raises(Refused, match="not named"):
        hr.hold(src, _swap_header(good, h), EDITS)


def test_hold_refuses_reordered_keys(tmp_path):
    src, good = _good(tmp_path)
    h = json.loads(good.split(b"\n", 1)[0])
    h = {k: h[k] for k in reversed(list(h))}
    with pytest.raises(Refused, match="order"):
        hr.hold(src, _swap_header(good, h), EDITS)


def test_hold_refuses_a_respelt_header(tmp_path):
    src, good = _good(tmp_path)
    head, rest = good.split(b"\n", 1)
    respelt = json.dumps(json.loads(head), ensure_ascii=False).encode() + b"\n" + rest
    with pytest.raises(Refused, match="order or spelling"):
        hr.hold(src, respelt, EDITS)


def test_cli_form_and_hold(tmp_path, capsys):
    p, s = _src(tmp_path)
    e = tmp_path / "edits.json"
    e.write_text(json.dumps(EDITS))
    out = tmp_path / "cli.jsonl"
    assert hr.main(["form", "--source", str(p), "--source-sha256", s, "--edits", str(e), "--out", str(out)]) == 0
    assert hr.main(["hold", "--source", str(p), "--edits", str(e), "--out", str(out)]) == 0
    assert "HOLDS" in capsys.readouterr().out
    assert hr.main(["form", "--source", str(p), "--source-sha256", s, "--edits", str(e), "--out", str(out)]) == 2


# A source whose first line does not yet call itself a header: members added, one member renamed.

BARE = {
    "generator": {"repository": "host/owner/name", "script": "generators/x.py", "commit": "c" * 40},
    "oracle": {"library": "lib", "digits": 60},
    "host": {"machine": "m"},
}
BARE_ROWS = b'{"function": "f", "bits": "0x00"}\n{"function": "f", "bits": "0x01"}\n'
WIDEN = [
    {"op": "add", "path": ["record"], "value": "header", "before": "generator"},
    {"op": "add", "path": ["kind"], "value": "pin", "before": "generator"},
    {"op": "rename", "path": ["generator", "repository"], "was": "host/owner/name", "to": "repo"},
    {"op": "add", "path": ["sections"], "value": {"values": {}}, "before": None},
]
WIDENED = {
    "record": "header",
    "kind": "pin",
    "generator": {"repo": "host/owner/name", "script": "generators/x.py", "commit": "c" * 40},
    "oracle": {"library": "lib", "digits": 60},
    "host": {"machine": "m"},
    "sections": {"values": {}},
}


def _bare(tmp_path: Path) -> tuple[Path, str]:
    return _src(tmp_path, BARE, BARE_ROWS)


def test_adds_and_renames_in_place_and_keeps_rows(tmp_path):
    p, s = _bare(tmp_path)
    text = hr.form(p, s, WIDEN, tmp_path / "out.jsonl")
    assert text == json.dumps(WIDENED).encode() + b"\n" + BARE_ROWS
    proof = hr.hold(p.read_bytes(), text, WIDEN)
    assert proof["rows"] == 2
    assert sorted(map(tuple, proof["header_paths_changed"])) == [
        ("generator", "repo"),
        ("generator", "repository"),
        ("kind",),
        ("record",),
        ("sections",),
    ]


def test_refuses_a_bare_source_unless_the_edits_make_it_a_header(tmp_path):
    p, s = _bare(tmp_path)
    for edits in (WIDEN[1:], [{**WIDEN[0], "value": "row"}, *WIDEN[1:]]):
        with pytest.raises(Refused, match='"record": "header"'):
            hr.form(p, s, edits, tmp_path / "out.jsonl")
        with pytest.raises(Refused, match='"record": "header"'):
            hr.parse_header(hr.serialise(BARE), edits)
    assert hr.parse_header(hr.serialise(BARE), WIDEN) == BARE
    with pytest.raises(Refused, match='"record": "header"'):
        hr.parse_header(hr.serialise(BARE))


def test_a_renames_new_name_is_held_for_overlap_in_either_order():
    add = {"op": "add", "path": ["generator", "repo"], "value": 1, "before": None}
    for edits in ([WIDEN[2], add], [add, WIDEN[2]]):
        with pytest.raises(Refused, match="overlaps"):
            hr.check_edits(edits)


def test_refuses_to_make_a_header_of_a_row(tmp_path):
    for rows, match in ((ROWS, '"record": "header"'), (BARE_ROWS, "generator")):
        p = tmp_path / "src.jsonl"
        p.write_bytes(rows)
        edits = [{"op": "add", "path": ["record"], "value": "header", "before": None}]
        with pytest.raises(Refused, match=match):
            hr.form(p, hashlib.sha256(rows).hexdigest(), edits, tmp_path / "out.jsonl")


@pytest.mark.parametrize(
    ("edit", "match"),
    [
        ({"op": "add", "path": ["host"], "value": 1, "before": None}, "already"),
        ({"op": "add", "path": ["nope", "x"], "value": 1, "before": None}, "no member"),
        ({"op": "add", "path": ["x"], "value": 1, "before": "nope"}, "before"),
        ({"op": "add", "path": ["x"], "value": 1}, "add needs"),
        ({"op": "add", "path": ["x"], "before": None}, "add needs"),
        ({"op": "add", "path": ["x"], "value": 1, "before": None, "was": 1}, "add needs"),
        ({"op": "add", "path": [], "value": 1, "before": None}, "path"),
        ({"op": "rename", "path": ["oracle", "library"], "was": "other", "to": "lib"}, "it was"),
        ({"op": "rename", "path": ["oracle", "nope"], "was": "lib", "to": "lib"}, "no member"),
        ({"op": "rename", "path": ["oracle", "library"], "was": "lib", "to": "digits"}, "already"),
        ({"op": "rename", "path": ["oracle", "library"], "was": "lib", "to": "library"}, "rename needs"),
        ({"op": "rename", "path": ["oracle", "library"], "was": "lib", "to": 1}, "rename needs"),
        ({"op": "rename", "path": ["oracle", "library"], "was": "lib"}, "rename needs"),
        ({"op": "rename", "path": ["oracle", "library"], "to": "lib"}, "rename needs"),
        ({"op": "rename", "path": ["oracle", "library"], "was": "lib", "to": "lib", "value": 1}, "rename needs"),
        ({"op": "rename", "path": [], "was": "lib", "to": "lib"}, "path"),
        ({"op": "add", "path": ["kind", "x"], "value": 1, "before": None}, "overlaps"),
        ({"op": "add", "path": ["generator", "repo"], "value": 1, "before": None}, "overlaps"),
        ({"op": "set", "path": ["oracle", "digits"], "was": 60, "value": 61, "to": "x"}, "takes no"),
        ({"op": "drop", "path": ["oracle", "digits"], "was": 60, "before": None}, "takes no"),
    ],
)
def test_refuses_bad_add_or_rename(tmp_path, edit, match):
    p, s = _bare(tmp_path)
    out = tmp_path / "out.jsonl"
    with pytest.raises(Refused, match=match):
        hr.form(p, s, [*WIDEN, edit], out)
    assert not out.exists()


def _hold_planted(tmp_path: Path, header: dict) -> None:
    p, s = _bare(tmp_path)
    text = hr.form(p, s, WIDEN, tmp_path / "good.jsonl")
    hr.hold(p.read_bytes(), _swap_header(text, header), WIDEN)


def _without(node: dict, name: str) -> dict:
    return {k: v for k, v in node.items() if k != name}


@pytest.mark.parametrize(
    ("header", "match"),
    [
        (_without(WIDENED, "kind"), "unchanged"),
        (_without(WIDENED, "sections"), "unchanged"),
        (_without(WIDENED, "record"), '"record": "header"'),
        ({**WIDENED, "kind": "other"}, "not the edit's"),
        ({**WIDENED, "sections": {"values": {"v": ["s"]}}}, "not the edit's"),
        ({**WIDENED, "extra": 1}, "not named"),
        ({**WIDENED, "host": {"machine": "n"}}, "not named"),
        ({**WIDENED, "generator": BARE["generator"]}, "unchanged"),
        ({**WIDENED, "generator": {**WIDENED["generator"], "repository": "host/owner/name"}}, "unchanged"),
        ({**WIDENED, "generator": {**WIDENED["generator"], "repo": "host/owner/other"}}, "not the edit's"),
        ({**WIDENED, "generator": {**_without(WIDENED["generator"], "repo"), "repo": "host/owner/name"}}, "order"),
        ({**_without(WIDENED, "kind"), "kind": "pin"}, "order"),
    ],
)
def test_hold_refuses_a_planted_add_or_rename(tmp_path, header, match):
    with pytest.raises(Refused, match=match):
        _hold_planted(tmp_path, header)


def test_hold_refuses_a_changed_row_under_adds(tmp_path):
    p, s = _bare(tmp_path)
    text = hr.form(p, s, WIDEN, tmp_path / "good.jsonl")
    with pytest.raises(Refused, match="rows"):
        hr.hold(p.read_bytes(), text.replace(b"0x01", b"0x02"), WIDEN)
