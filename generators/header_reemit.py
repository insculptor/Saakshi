"""Re-emit a fixture with header members changed and every row line kept byte for byte.

A consumer may refuse a fixture for a header member alone (a member it says a file of that role must not name, a token
spelled another way, a digest that names a file now re-emitted). The values are not in question, so the rows are not
recomputed: they are copied as bytes.

* ``form``: refused unless
  * the source file is the one named (sha256);
  * its first line is a header record that this instrument's own serialisation writes back byte for byte (else a
    re-serialised header could differ in more than the members named);
  * every edit's path exists, and its current value is the one the edit says it was (``was``);
  * the output does not exist yet (a record is never overwritten).
  The output is the edited header, serialised the same way, then every byte of the source after its first newline.
* ``hold``: refused unless
  * every byte after the first newline is the source's (the rows, byte-identical);
  * the parsed headers differ at exactly the edited paths and nowhere else, each to the value the edit names;
  * the output's header line is the edited header serialised the same way (key order kept).
* Edits are passed at run time (a JSON file); this file names no consumer, row or budget.
* ⛔ Recorder, never explainer: whether the consumer is right to want the change is the consumer's word, not checked here.
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

sys.dont_write_bytecode = True

_MISSING = object()


class Refused(Exception):
    """A re-emit this instrument will not write, or a re-emit that does not hold."""


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def serialise(header: dict[str, Any]) -> bytes:
    # The writer's own form (``saakshi.fixture``): ensure_ascii, insertion order, default separators.
    return json.dumps(header, ensure_ascii=True, sort_keys=False).encode("ascii")


def split(data: bytes) -> tuple[bytes, bytes]:
    if b"\n" not in data:
        raise Refused("no newline: not a header line followed by rows")
    head, rest = data.split(b"\n", 1)
    return head, rest


def parse_header(head: bytes) -> dict[str, Any]:
    try:
        header = json.loads(head)
    except ValueError as exc:
        raise Refused(f"first line is not JSON: {exc}") from exc
    if not isinstance(header, dict) or header.get("record") != "header":
        raise Refused('first line is not a {"record": "header"} object')
    return header


def _walk(obj: Any, path: list[str]) -> tuple[dict[str, Any], str]:
    if not path or not all(isinstance(p, str) for p in path):
        raise Refused(f"path {path!r}: a non-empty list of member names")
    node = obj
    for name in path[:-1]:
        if not isinstance(node, dict) or name not in node:
            raise Refused(f"path {path!r}: no member {name!r}")
        node = node[name]
    if not isinstance(node, dict) or path[-1] not in node:
        raise Refused(f"path {path!r}: no member {path[-1]!r}")
    return node, path[-1]


def check_edits(edits: Any) -> list[dict[str, Any]]:
    if not isinstance(edits, list) or not edits:
        raise Refused("edits: a non-empty list")
    seen = set()
    for e in edits:
        if not isinstance(e, dict) or e.get("op") not in ("drop", "set") or "path" not in e or "was" not in e:
            raise Refused(f"edit {e!r}: needs op (drop|set), path, was")
        if e["op"] == "set" and "value" not in e:
            raise Refused(f"edit {e!r}: set needs value")
        if e["op"] == "drop" and "value" in e:
            raise Refused(f"edit {e!r}: drop takes no value")
        if e["op"] == "set" and e["value"] == e["was"]:
            raise Refused(f"edit {e!r}: value is what it was")
        key = tuple(e["path"])
        if any(key[: len(k)] == k or k[: len(key)] == key for k in seen):
            raise Refused(f"edit {e!r}: path overlaps another edit")
        seen.add(key)
    return edits


def apply(header: dict[str, Any], edits: list[dict[str, Any]]) -> dict[str, Any]:
    out = copy.deepcopy(header)
    for e in check_edits(edits):
        node, name = _walk(out, list(e["path"]))
        if node[name] != e["was"] or type(node[name]) is not type(e["was"]):
            raise Refused(f"path {e['path']!r}: is {node[name]!r}, the edit says it was {e['was']!r}")
        if e["op"] == "drop":
            del node[name]
        else:
            node[name] = e["value"]
    return out


def diff(a: Any, b: Any, path: tuple[str, ...] = ()) -> dict[tuple[str, ...], tuple[Any, Any]]:
    """Every path at which two parsed headers differ; lists and scalars compare whole."""
    if isinstance(a, dict) and isinstance(b, dict):
        out: dict[tuple[str, ...], tuple[Any, Any]] = {}
        for k in list(a) + [k for k in b if k not in a]:
            out.update(diff(a.get(k, _MISSING), b.get(k, _MISSING), path + (k,)))
        return out
    if a is _MISSING or b is _MISSING or a != b or type(a) is not type(b):
        return {path: (a, b)}
    return {}


def form(source: Path, source_sha256: str, edits: list[dict[str, Any]], out: Path) -> bytes:
    data = source.read_bytes()
    if sha256(data) != source_sha256:
        raise Refused(f"{source}: sha256 {sha256(data)}, not the {source_sha256} named")
    head, rest = split(data)
    header = parse_header(head)
    if serialise(header) != head:
        raise Refused(f"{source}: the header does not re-serialise byte for byte; a re-emit could change more than named")
    new = apply(header, edits)
    if out.exists():
        raise Refused(f"{out}: exists; a record is never overwritten")
    text = serialise(new) + b"\n" + rest
    hold(data, text, edits)
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("xb") as fh:
        fh.write(text)
    return text


def hold(source: bytes, output: bytes, edits: list[dict[str, Any]]) -> dict[str, Any]:
    s_head, s_rest = split(source)
    o_head, o_rest = split(output)
    if o_rest != s_rest:
        raise Refused("rows: the bytes after the header line differ from the source's")
    s_header, o_header = parse_header(s_head), parse_header(o_head)
    named = {tuple(e["path"]): e for e in check_edits(edits)}
    found = diff(s_header, o_header)
    if set(found) != set(named):
        extra = sorted(set(found) - set(named))
        missing = sorted(set(named) - set(found))
        raise Refused(f"header: differs at {extra} not named; named {missing} unchanged")
    for p, (was, now) in found.items():
        e = named[p]
        want = _MISSING if e["op"] == "drop" else e["value"]
        if was != e["was"] or (now is not _MISSING and now != want) or (now is _MISSING) != (want is _MISSING):
            raise Refused(f"header {list(p)}: {was!r} -> {now!r}, not the edit's {e['was']!r} -> {want!r}")
    if serialise(apply(s_header, edits)) != o_head:
        raise Refused("header: not the edited header in the writer's form (order or spelling)")
    return {
        "rows_bytes": len(s_rest),
        "rows": s_rest.count(b"\n"),
        "rows_sha256": sha256(s_rest),
        "header_paths_changed": [list(p) for p in found],
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("form", help="write the re-emitted file")
    f.add_argument("--source", type=Path, required=True)
    f.add_argument("--source-sha256", required=True)
    f.add_argument("--edits", type=Path, required=True, help="JSON list of {op, path, was[, value]}")
    f.add_argument("--out", type=Path, required=True)
    h = sub.add_parser("hold", help="prove a re-emitted file against its source")
    h.add_argument("--source", type=Path, required=True)
    h.add_argument("--edits", type=Path, required=True)
    h.add_argument("--out", type=Path, required=True)
    a = ap.parse_args(argv)
    edits = json.loads(a.edits.read_text())
    try:
        if a.cmd == "form":
            text = form(a.source, a.source_sha256, edits, a.out)
            print(f"WROTE {a.out} sha256={sha256(text)}")
        else:
            proof = hold(a.source.read_bytes(), a.out.read_bytes(), edits)
            proof.update(source_sha256=sha256(a.source.read_bytes()), out_sha256=sha256(a.out.read_bytes()))
            print("HOLDS " + json.dumps(proof, ensure_ascii=True))
    except Refused as exc:
        print(f"REFUSED {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
