"""The probe's rows of a per-body longitude emission, taken out line for line: no reading is made.

An earlier emission of the per-body longitudes over the cutover grid (``r3_cutover_grid.py``) holds, beside the grid,
a probe: at some of the grid's instants, every body read under every combination of the switches, under each
configuration, and a control at the same instants. This takes from that file, and from nothing else:

* every row of each probe section (``flag_semantics_<configuration>``) and each control section (``control_<name>``);
* the grid's own rows (``<configuration>``) at the probe's instants.

⭐ **Each row is the same line of text it was in the source.** The extractor parses a line only to read where it
belongs and to check it; what it writes is the line as it read it. No reading is recomputed and no number re-rendered.

⭐ **The extract alone re-proves the two equalities the source's run reported**: each probe default reading equals the
grid's reading of the same call, and each control reading equals the reading of the configuration that asks the same
source, bit for bit (``values_bits``). ``--verify`` re-proves them from an extract's bytes, with no source at hand.

⛔ Refused, and a refusal leaves no file: a source whose sha256 is not the one given; a re-count that differs from the
source's own; a section missing, short or long, or a row taken twice; a row of any other section, or a grid row at
another instant; an equality that does not hold; a header member that would not be the source's own text.

⛔ Recorder, never explainer: nothing here says what a switch does.

    generators/r3_cutover_probe_extract.py --source <emission> --source-sha256 <hex> --budget-row <row> --out <file>
    generators/r3_cutover_probe_extract.py --verify <extract>
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Iterator, Mapping

HERE = Path(__file__).resolve().parent
for _path in (str(HERE.parent / "src"),):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from saakshi.fixture import Generator, Header, describe_reserved_names, write_jsonl_lines  # noqa: E402
from saakshi.provenance import generator_for, repo_root, today  # noqa: E402

SCRIPT = "generators/r3_cutover_probe_extract.py"
PROBE_PREFIX = "flag_semantics_"
CONTROL_PREFIX = "control_"
DEFAULT = ()

SELECTION = ("Every row of each probe section (flag_semantics_<configuration>) and of each control section "
             "(control_<name>), and every row of each grid section (<configuration>) whose epoch_id names one of "
             "the probe's instants, each copied as the same line of text, in the source's order; no other row.")

TITLE = ("Probe and control readings taken from an earlier per-body longitude emission, with the grid's own readings "
         "at the probe's instants, each row the same line of text")

NOTES = (
    "⭐ Every row is a line of the source named in request.extract.source, copied unchanged and in the source's "
    "order; nothing was read from the library to make this file.",
    "⭐ The header is new. Its oracle, its request members other than extract, and its row_schema are the source's, "
    "unchanged; row_schema names sections this file does not take.",
    "⭐ summary: the two equalities, re-proved from this file's rows alone, by values_bits: each probe default "
    "reading against the grid's reading of the same call, and each control reading against the configuration that "
    "asks the same source (summary.control_equals_files_absent.pairs).",
    "⛔ Recorder, never explainer: nothing here says what a switch does. ⛔ reference_only, with no band.",
)


class Refusal(Exception):
    """A stop: the file would not be the selection it says it is."""


# ======================================================================================
# What the header asks for
# ======================================================================================


@dataclass(frozen=True)
class Plan:
    """The selection, as the source's own request states it."""

    configurations: tuple[str, ...]
    #: control section -> the configuration that asks the same source
    controls: Mapping[str, str]
    epoch_ids: tuple[str, ...]
    bodies: tuple[str, ...]
    switches: tuple[tuple[str, ...], ...]

    @property
    def probe_sections(self) -> tuple[str, ...]:
        return tuple(PROBE_PREFIX + name for name in self.configurations)

    @property
    def sections(self) -> tuple[str, ...]:
        """Grid, probe, control: the order the source writes them in."""
        return (*self.configurations, *self.probe_sections, *self.controls)

    def expected(self, section: str) -> int:
        per_instant = len(self.bodies) * (len(self.switches) if section in self.probe_sections else 1)
        return len(self.epoch_ids) * per_instant


def plan_from(header: Mapping[str, Any]) -> Plan:
    request = header.get("request")
    try:
        sources = {name: config["source"] for name, config in request["configurations"].items()}
        control_sources = {name: config["source"] for name, config in request["control"].items()}
        indices = list(request["probe"]["indices"])
        switches = tuple(tuple(word["switches"]) for word in request["probe"]["words"])
        bodies = tuple(body["body"] for body in request["bodies"])
    except (KeyError, TypeError, AttributeError) as exc:
        raise Refusal(f"⛔ the header's request does not state the probe ({exc!r})") from None
    controls = {}
    for name, source in control_sources.items():
        paired = [config for config, asked in sources.items() if asked == source]
        if len(paired) != 1:
            raise Refusal(f"⛔ the control {name!r} asks the source {source!r}, which {len(paired)} configurations ask")
        controls[CONTROL_PREFIX + name] = paired[0]
    if switches.count(DEFAULT) != 1 or len(set(switches)) != len(switches):
        raise Refusal(f"⛔ the probe's switch combinations are not distinct with one default: {switches}")
    epoch_ids = tuple(f"c{int(i):05d}" for i in indices)
    if not epoch_ids or len(set(epoch_ids)) != len(epoch_ids) or len(set(bodies)) != len(bodies):
        raise Refusal("⛔ the probe's instants or bodies are empty or repeated")
    return Plan(configurations=tuple(sources), controls=controls, epoch_ids=epoch_ids, bodies=bodies,
                switches=switches)


# ======================================================================================
# The checks, on parsed rows: the same for the selection and for an extract read back
# ======================================================================================


def check_rows(plan: Plan, rows: Iterable[tuple[int, Mapping[str, Any]]]) -> dict[str, Any]:
    """Every row in the selection, each once, every section whole; then the two equalities. ⛔ Raises otherwise."""
    ids, bodies, switches = set(plan.epoch_ids), set(plan.bodies), set(plan.switches)
    first_seen: dict[tuple[str, str, str, tuple[str, ...]], int] = {}
    readings: dict[tuple[str, str, str, tuple[str, ...]], Any] = {}
    counts: Counter[str] = Counter()
    for n, row in rows:
        section = row.get("section")
        if section not in plan.sections:
            raise Refusal(f"⛔ line {n}: a row of section {section!r}, not one this selection takes")
        epoch = row.get("epoch_id")
        if epoch not in ids:
            raise Refusal(f"⛔ line {n}: a {section} row at {epoch!r}, not one of the probe's instants")
        if row.get("body") not in bodies:
            raise Refusal(f"⛔ line {n}: a {section} row of {row.get('body')!r}, not one of the request's bodies")
        if section in plan.probe_sections:
            asked = row.get("switches")
            if not isinstance(asked, list) or tuple(asked) not in switches:
                raise Refusal(f"⛔ line {n}: switches {asked!r} are not one of the probe's combinations")
            key = (section, epoch, row["body"], tuple(asked))
        else:
            if "switches" in row:
                raise Refusal(f"⛔ line {n}: a {section} row carries switches")
            key = (section, epoch, row["body"], DEFAULT)
        if key in first_seen:
            raise Refusal(f"⛔ line {n}: {key} taken twice (first at line {first_seen[key]})")
        if not isinstance(row.get("values_bits"), list) or not row["values_bits"]:
            raise Refusal(f"⛔ line {n}: no values_bits")
        first_seen[key] = n
        readings[key] = row["values_bits"]
        counts[section] += 1
    for section in plan.sections:
        got, want = counts[section], plan.expected(section)
        if got != want:
            kind = "missing" if got == 0 else "short" if got < want else "long"
            raise Refusal(f"⛔ {section}: {got} rows where the request asks {want} ({kind})")

    def compare(pairs: Mapping[str, str], name: str, what: str) -> dict[str, int]:
        compared = equal = 0
        for section, grid in pairs.items():
            for epoch in plan.epoch_ids:
                for body in plan.bodies:
                    compared += 1
                    equal += readings[(section, epoch, body, DEFAULT)] == readings[(grid, epoch, body, DEFAULT)]
        if equal != compared:
            raise Refusal(f"⛔ {name}: {compared - equal} of {compared} {what} differ, bit for bit")
        return {"compared": compared, "equal": equal}

    probe_pairs = {PROBE_PREFIX + name: name for name in plan.configurations}
    return {
        "rows_by_section": {section: counts[section] for section in plan.sections},
        "rows": sum(counts.values()),
        "probe_default_equals_grid_reading": compare(
            probe_pairs, "probe_default_equals_grid_reading",
            "probe default readings and the grid's readings of the same call"),
        "control_equals_files_absent": {
            **compare(plan.controls, "control_equals_files_absent",
                      "control readings and the readings of the configuration asking the same source"),
            "pairs": dict(plan.controls)},
    }


# ======================================================================================
# Lines
# ======================================================================================


def _lines_of(text: str, where: str) -> Iterator[str]:
    """Each line with its newline; ⛔ a last line without one is refused."""
    start = 0
    while start < len(text):
        end = text.find("\n", start)
        if end < 0:
            raise Refusal(f"⛔ {where}: the last line does not end in a newline")
        yield text[start:end + 1]
        start = end + 1


def _parsed(line: str, n: int, where: str, record: str) -> dict[str, Any]:
    try:
        obj = json.loads(line)
    except ValueError as exc:
        raise Refusal(f"⛔ {where} line {n}: not JSON ({exc})") from None
    if not isinstance(obj, dict) or obj.get("record") != record:
        raise Refusal(f"⛔ {where} line {n}: not a {record}")
    return obj


def _verbatim(line: str, name: str, value: Any) -> None:
    """⛔ A member carried over must render to the very text the source's header holds for it."""
    if f"{json.dumps(name)}: {json.dumps(value, ensure_ascii=True)}" not in line:
        raise Refusal(f"⛔ the source header's {name} would not be carried as its own text")


# ======================================================================================
# The extract
# ======================================================================================


def extract(source: Path, source_sha256: str, out: Path, *, source_label: str, budget_row: str,
            generator: Generator, generated: str) -> dict[str, Any]:
    data = source.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    if digest != source_sha256:
        raise Refusal(f"⛔ the source's digest differs: sha256 {digest}, not the {source_sha256} given")
    lines = _lines_of(data.decode("utf-8"), "the source")
    first = next(lines, None)
    if first is None:
        raise Refusal("⛔ the source is empty")
    original = _parsed(first, 1, "the source", "header")
    if original.get("fixture_kind") != "numeric_pin":
        raise Refusal(f"⛔ the source is a {original.get('fixture_kind')!r}, not a numeric pin")
    plan = plan_from(original)
    ids = set(plan.epoch_ids)
    whole = {*plan.probe_sections, *plan.controls}
    counted: Counter[str] = Counter()
    taken: list[str] = []
    parsed: list[tuple[int, dict[str, Any]]] = []
    n = 1
    for n, line in enumerate(lines, start=2):
        row = _parsed(line, n, "the source", "row")
        section = row.get("section")
        counted[section] += 1
        if section in whole or (section in plan.configurations and row.get("epoch_id") in ids):
            taken.append(line)
            parsed.append((n, row))

    own = original.get("summary", {}).get("rows_by_section")
    if not isinstance(own, dict) or set(counted) - set(own):
        raise Refusal(f"⛔ the re-count names sections the source's own count does not: {sorted(counted)}")
    recount = {section: counted.get(section, 0) for section in own}
    if recount != own:
        raise Refusal(f"⛔ the re-count {recount} differs from the source's own count {own}")
    summary = check_rows(plan, parsed)

    for name in ("oracle", "row_schema"):
        if name in original:
            _verbatim(first, name, original[name])
    for name, value in original["request"].items():
        _verbatim(first, name, value)
    if "extract" in original["request"]:
        raise Refusal("⛔ the source's request already has a member named extract")
    request = {**original["request"], "extract": {
        "source": {"path": source_label, "bytes": len(data), "sha256": digest, "lines": n,
                   "generator": original["generator"], "generated": original["generated"],
                   "rows_by_section": recount},
        "selection": SELECTION,
        "sections_taken_whole": [*plan.probe_sections, *plan.controls],
        "sections_taken_at_the_probe_instants": list(plan.configurations),
        "epoch_ids": list(plan.epoch_ids),
        "regenerate": f"{SCRIPT} --source <emission> --source-sha256 <hex> --budget-row <row> --out <file>",
    }}
    header = Header(
        fixture_kind="numeric_pin",
        reference=original["reference"],
        generator=generator,
        generated=generated,
        title=TITLE,
        oracle=original["oracle"],
        request=request,
        classification={section: original["classification"][section] for section in plan.sections},
        budget_row=budget_row,
        row_schema=original.get("row_schema"),
        summary=summary,
        notes=list(NOTES),
    )
    written = write_jsonl_lines(out, header, taken, declared_sections=list(plan.sections))
    try:
        checked = verify(out)
        if written != summary["rows"] or checked["summary"] != summary:
            raise Refusal("⛔ the extract read back is not the selection that was written")
    except BaseException:
        out.unlink(missing_ok=True)
        raise
    return checked


def verify(path: Path) -> dict[str, Any]:
    """⭐ The extract alone: its header's request, its rows, the two equalities, and its summary against them."""
    data = path.read_bytes()
    lines = list(_lines_of(data.decode("utf-8"), str(path)))
    if not lines:
        raise Refusal(f"⛔ {path} is empty")
    header = _parsed(lines[0], 1, str(path), "header")
    plan = plan_from(header)
    if list(header.get("classification") or ()) != list(plan.sections):
        raise Refusal(f"⛔ the classification names {list(header.get('classification') or ())}, "
                      f"not the selection's sections {list(plan.sections)}")
    report = check_rows(plan, ((n, _parsed(line, n, str(path), "row")) for n, line in enumerate(lines[1:], 2)))
    if header.get("summary") != report:
        raise Refusal("⛔ the header's summary differs from what its rows show")
    return {**report, "summary": header["summary"], "bytes": len(data),
            "sha256": hashlib.sha256(data).hexdigest(), "lines": len(lines)}


# ======================================================================================
# The command
# ======================================================================================


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--source", type=Path, help="the earlier emission, inside this tree's out/")
    parser.add_argument("--source-sha256", help="its sha256, taken before; ⛔ refused if it differs")
    parser.add_argument("--budget-row", help="a placeholder row name; the consumer re-labels it")
    parser.add_argument("--out", type=Path, help="the extract to write")
    parser.add_argument("--verify", type=Path, help="re-prove an extract from its own bytes, and write nothing")
    args = parser.parse_args(argv)
    try:
        if args.verify is not None:
            report = verify(args.verify)
        else:
            if None in (args.source, args.source_sha256, args.budget_row, args.out):
                parser.error("--source, --source-sha256, --budget-row and --out are all required")
            print(describe_reserved_names(), flush=True)
            generator = generator_for(Path(__file__))
            try:
                label = args.source.resolve().relative_to(repo_root(Path(__file__))).as_posix()
            except ValueError:
                raise Refusal("⛔ the source lies outside this tree") from None
            if not label.startswith("out/"):
                raise Refusal(f"⛔ the source {label} is not in out/")
            report = extract(args.source, args.source_sha256, args.out, source_label=label,
                             budget_row=args.budget_row, generator=generator, generated=today())
    except Refusal as exc:
        print(exc, file=sys.stderr)
        return 1
    print(json.dumps({k: report[k] for k in ("bytes", "sha256", "lines", "rows", "rows_by_section",
                                             "probe_default_equals_grid_reading", "control_equals_files_absent")},
                     indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
