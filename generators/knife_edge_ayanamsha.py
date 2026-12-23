"""R3 — one sidereal mode's ayanamsha at two consecutive seconds beside an edge and at J2000.0, with its controls.

``plan`` writes the nine lines that are to be read, from the two labels of one line of a log: at each of the three
instants the ayanamsha without nutation (``mean``), with it (``true``), and the library's own nutation in longitude.
⭐ TT is worked out here from the label alone: the leap seconds of the table typed below, and 32.184 s.

``read`` reads a plan by its digest and writes three files:

* **the values**, each asked in one process for its section, where the mode is set anew before each value and another
  mode is read just before it; the analytical ephemeris answers, the ephemeris path being an empty directory;
* **the controls**: every call of every process, in its order, with what came back. The same nine in another order;
  each alone in a new process; with the pinned data files present; two identities at the Sun; the two time scales;
  the other mode's numbers; the mode's name; a second program with code of its own;
* **the planted faults**: the same over four modes, once rightly and six times with one planted mistake.

* ⭐ The processes, the seam to the library and the headers' common part are ``convention_sections.py``'s, by import.
* ⛔ ``reference_only``: no band, no budget row, no verdict. ⛔ **Recorder, never explainer.**

Usage:
    python generators/knife_edge_ayanamsha.py plan --log FILE --log-sha256 HEX --line N --out FILE
    python generators/knife_edge_ayanamsha.py read --plan FILE --plan-sha256 HEX --ephe-path DIR --out DIR --stem TEXT
"""

from __future__ import annotations

import argparse
import datetime
import json
import re
import shutil
import subprocess
import sys
import tempfile
from fractions import Fraction
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

HERE = Path(__file__).resolve().parent
sys.dont_write_bytecode = True
for _path in (HERE.parent / "src", HERE):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

import convention_grid as grid  # noqa: E402
import convention_sections as sections  # noqa: E402
from convention_sections import (CONSTANT, J2000, MOON, NO_NUTATION, NUTATION, RESET, SEED, SIDEREAL, SOURCE,  # noqa: E402
                                 SUN, Emission, Process, Record, Refusal, Session, bits, line_of, other_mode, permuted,
                                 sha256, unbits)

from saakshi.fixture import FixtureContractError, describe_reserved_names  # noqa: E402
from saakshi.provenance import generator_for  # noqa: E402

SCRIPT = HERE / "knife_edge_ayanamsha.py"
SECOND = HERE / "knife_edge_second_reading.py"
CLASS = "knife_edge_ayanamsha"
HOME = "krishnamurti"
#: The modes of the planted faults, the file's own first; the first two are also those that the controls name.
FOUR = (HOME, "raman", "suryasiddhanta", "aryabhata")
INSTANTS = ("before", "after", "j2000")
MEAN, TRUE, SHIFT = "mean", "true", "nutation_longitude"
FORMS = (MEAN, TRUE, SHIFT)
#: ``form -> (the entry point, what is added to the word of the source)``.
ASKED = {MEAN: ("get_ayanamsa_ex", NO_NUTATION), TRUE: ("get_ayanamsa_ex", 0), SHIFT: ("calc", 0)}
FAULTS = sections.FAULTS

#: TAI - UTC in whole seconds, by the first day on which it holds (IERS). ⛔ Typed here for this program alone.
LEAPS = {"1999-01-01": 32, "2006-01-01": 33, "2009-01-01": 34, "2012-07-01": 35, "2015-07-01": 36, "2017-01-01": 37}
TABLE_ENDS = "2027-01-01"
#: ⛔ Names that stand in no file written here: the library's copyright holder and its authors. The library is named by
#: its name and version, a data file by its name and digest.
NOT_NAMED = re.compile(rb"astrodienst|alois\s+treindl|dieter\s+koch", re.IGNORECASE)


# ======================================================================================
# The plan
# ======================================================================================


def tt_day(label: str) -> float:
    """The one double nearest to the label's TT, a Julian date."""
    if not re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d", label):
        raise Refusal(f"{label!r} is not a whole second of UTC")
    day, clock = label.split("T")
    if not min(LEAPS) <= day < TABLE_ENDS:
        raise Refusal(f"{label!r} is outside the leap-second table typed here")
    hour, minute, second = (int(x) for x in clock.split(":"))
    try:
        following = (datetime.date.fromisoformat(day) + datetime.timedelta(days=1)).isoformat()
    except ValueError:
        raise Refusal(f"{label!r} is not a date") from None
    if hour > 23 or minute > 59 or second > 59 and not (clock == "23:59:60" and following in LEAPS):
        raise Refusal(f"{label!r} is not a time of that day")
    ahead = LEAPS[max(d for d in LEAPS if d <= day)]
    since = (datetime.date.fromisoformat(day) - datetime.date(2000, 1, 1)).days  # midnight there is JD 2451544.5
    milliseconds = ((since * 24 + hour) * 60 + minute) * 60_000 + (second + ahead) * 1000 + 32_184
    return float(Fraction(4_903_089, 2) + Fraction(milliseconds, 86_400_000))


def plan_lines(labels: Sequence[str]) -> list[dict[str, str]]:
    days = [*(tt_day(label) for label in labels), J2000]
    return [{"epoch_id": epoch, "form": form, "jd_tt_bits": bits(day)}
            for epoch, day in zip(INSTANTS, days, strict=True) for form in FORMS]


def days_of(plan: bytes) -> list[tuple[str, float]]:
    """The three instants of a plan, ⛔ whose nine lines are these and no others."""
    lines = [json.loads(line) for line in plan.decode("ascii").splitlines()]
    days = [unbits(line["jd_tt_bits"]) for line in lines[::len(FORMS)]]
    want = [{"epoch_id": epoch, "form": form, "jd_tt_bits": bits(day)}
            for epoch, day in zip(INSTANTS, days) for form in FORMS]
    if lines != want or len(days) != 3 or days[2] != J2000 or not days[0] < days[1]:
        raise Refusal("the plan is not the nine lines: before, after, j2000, each in the three forms")
    return list(zip(INSTANTS, days))


# ======================================================================================
# The identities
# ======================================================================================


def library_state(form: str, mode: str) -> dict[str, Any]:
    return sections.library_state(None if form == SHIFT else CONSTANT[mode])


def configuration(form: str, mode: str) -> dict[str, Any]:
    return {**sections.configuration(None), "library_state": library_state(form, mode)}


def configuration_sha256(form: str, mode: str) -> str:
    entry_point, more = ASKED[form]
    states = [f"state|{name}|" + ("reset" if s is RESET else f"declared|value|{s['value']}")
              for name, s in sorted(library_state(form, mode).items())]
    return sha256("".join(line + "\n" for line in (
        "configuration|1", f"entry_point|{entry_point}", "requested|moshier", f"word|{SOURCE['absent'] + more}",
        f"library|{grid.LIBRARY_PIN}|pyswisseph|{grid.BINDING_PIN}", "path|explicit", *states)))


def key(mode: str, form: str, day: float) -> str:
    return sha256(f"{CLASS}|{mode}|{bits(day)}|-|tt|{form}|{configuration_sha256(form, mode)}|{grid.LIBRARY_PIN}")[:16]


# ======================================================================================
# The readings
# ======================================================================================


class Readings:
    """The rows of ``modes``, the first of which is the file's own, with every control; or the same with one mistake."""

    def __init__(self, session: Session, modes: Sequence[str], named: Sequence[str],
                 instants: Sequence[tuple[str, float]], fault: str = "clean"):
        self.session, self.modes, self.named = session, list(modes), list(named)
        self.instants, self.fault = list(instants), fault
        #: In the plan's order, the modes one after another. ⭐ No mode enters the nutation: it is read once.
        self.planned = [(m, form, day) for m in self.modes for _e, day in self.instants for form in FORMS
                        if form != SHIFT or m == self.modes[0]]

    def held(self, mode: str) -> int:
        if self.fault == "constants_exchanged":
            mode = {"suryasiddhanta": "aryabhata", "aryabhata": "suryasiddhanta"}.get(mode, mode)
        return CONSTANT[mode]

    def set(self, process: Process, mode: str) -> None:
        if self.fault != "mode_never_set":
            process.set(self.held(mode))

    def asked_as(self, form: str) -> str:
        """The form that is read for ``form``: the other of the two under one planted mistake."""
        return {MEAN: TRUE, TRUE: MEAN}.get(form, form) if self.fault == "mean_true_exchanged" else form

    def value(self, process: Process, control: str, mode: str, form: str, day: float, *, at: float | None = None,
              asked: str | None = None, function: str | None = None) -> str:
        """One reading that belongs to the row ``(mode, form, day)``; ``at`` is the argument handed over."""
        tag = {"c": control, "row": key(mode, form, day)}
        entry_point, more = ASKED[self.asked_as(form) if asked is None else asked]
        at = day if at is None else at
        if form == SHIFT:
            return process.place(entry_point, at, NUTATION, more, 2, tag)
        return process.ayanamsha(function or entry_point, at, more, tag)

    def process(self, name: str, condition: str, mode: str | None, body: Callable[[Process], Any]):
        def job() -> tuple[str, list[Any], Any]:
            with Process(self.session, name, condition) as process:
                if mode is not None:
                    self.set(process, mode)
                out = body(process)
            return name, process.calls, out
        return job

    def run(self) -> tuple[list[tuple[str, dict[str, Any]]], list[tuple[str, list[Any], str]]]:
        """The rows, each with its mode, in the plan's order; and the processes ``(name, calls, program)``."""
        offsets = self.session.each([self.process("K6d", "absent", None, self.offsets)])[0]
        self.delta = offsets[2]
        judged = [self.process(f"judged-{m}-{form}", "absent", None, lambda p, m=m, form=form: self.judged(p, m, form))
                  for m in self.modes for form in (MEAN, TRUE)]
        judged.append(self.process(f"judged-{SHIFT}", "absent", None, self.judged_shift))
        rest = [self.process("K3p", "absent", None, self.shuffled)]
        epochs = {day: epoch for epoch, day in self.instants}
        for mode, form, day in self.planned:
            name = f"{mode}-{form}-{epochs[day]}"
            rest.append(self.process(f"K3f-{name}", "absent", mode,
                                     lambda p, r=(mode, form, day): self.value(p, "K3f", *r)))
            rest.append(self.process(f"K4n-{name}", "present", mode, lambda p, r=(mode, form, day): self.alone(p, r)))
        for mode in self.modes:
            rest.append(self.process(f"K4-{mode}", "present", mode, lambda p, m=mode: self.present(p, m)))
            rest.append(self.process(f"K4w-{mode}", "absent", None, lambda p, m=mode: self.witness(p, m)))
            rest += [self.process(f"K5s-{mode}-{c}", c, mode, lambda p, m=mode: self.sun(p, m))
                     for c in ("absent", "present")]
            rest += [self.process(f"K6-{mode}-{form}", "absent", mode, lambda p, m=mode, f=form: self.scales(p, m, f))
                     for form in (MEAN, TRUE)]
        rest += [self.process(f"K5t-{c}", c, None, self.sun_of_date) for c in ("absent", "present")]
        rest.append(self.process("K7c", "absent", None, self.names))
        done = self.session.each([*judged, *rest])
        read = {(mode, row["section"], row["epoch_id"]): row for _n, _c, out in done[:len(judged)] for mode, row in out}
        rows = [(mode, read.pop((mode, form, epochs[day]))) for mode, form, day in self.planned]
        if read:
            raise Refusal("a value that the plan does not have")
        processes = [(name, calls, "first") for name, calls, _out in [*done, offsets]]
        second = self.session.each([lambda m=m: self.second(m) for m in self.named])
        return rows, processes + [(f"K7d-{m}", calls, "second") for m, calls in zip(self.named, second)]

    def row(self, process: Process, form: str, epoch: str, day: float, value: str) -> dict[str, Any]:
        return {"section": form, "epoch_id": epoch, "instant": {"scale": "tt", "jd_bits": bits(day)}, "unit": "degree",
                "values_bits": [value],
                "state_read_back": {"state": "tidal_acceleration", "value_bits": process.tidal()},
                "source_assertion": {"kind": "none", "reason": CLASS}}

    def judged(self, process: Process, mode: str, form: str) -> list[tuple[str, dict[str, Any]]]:
        rows = []
        for n, (epoch, day) in enumerate(self.instants):
            self.set(process, other_mode(mode))
            if n:
                process.tidal()
            self.value(process, "K7b", mode, form, day)
            process.tidal()
            if self.fault != "mode_left_over":
                self.set(process, mode)
            process.tidal()
            # The planted mistake of scale: the day number in universal time, handed over as terrestrial time.
            at = day - self.delta[day] if self.fault == "scale_in_a_row" and n == 0 else day
            value = self.value(process, "judged", mode, form, day, at=at)
            rows.append((mode, self.row(process, form, epoch, day, value)))
        return rows

    def judged_shift(self, process: Process) -> list[tuple[str, dict[str, Any]]]:
        mode = self.modes[0]
        return [(mode, self.row(process, SHIFT, epoch, day, self.value(process, "judged", mode, SHIFT, day)))
                for epoch, day in self.instants]

    def shuffled(self, process: Process) -> None:
        """⛔ None directly after the one that it directly follows in the plan."""
        for k in permuted(len(self.planned), lambda a, b: b == a + 1, SEED):
            mode, form, day = self.planned[k]
            if form != SHIFT:
                self.set(process, mode)
            self.value(process, "K3p", mode, form, day)

    def alone(self, process: Process, row: tuple[str, str, float]) -> None:
        process.tidal()
        self.value(process, "K4n", *row)
        process.tidal()

    def moon(self, process: Process, mode: str) -> None:
        process.place("calc_ut", J2000, MOON, 0, 0, {"c": "K4w", "row": f"subject:{mode}"})

    def present(self, process: Process, mode: str) -> None:
        process.tidal()
        self.moon(process, mode)
        process.open()
        self.set(process, mode)
        process.tidal()
        for row in self.planned:
            if row[0] == mode:
                self.value(process, "K4", *row)
                process.tidal()

    def witness(self, process: Process, mode: str) -> None:
        process.tidal()
        self.moon(process, mode)
        process.tidal()

    def sun(self, process: Process, mode: str) -> None:
        for _epoch, day in self.instants:
            process.place("calc", day, SUN, SIDEREAL + NO_NUTATION, 0, {"c": "K5s", "row": key(mode, MEAN, day)})

    def sun_of_date(self, process: Process) -> None:
        for epoch, day in self.instants:
            process.place("calc", day, SUN, NO_NUTATION, 0, {"c": "K5t", "row": f"instant:{epoch}"})

    def offsets(self, process: Process) -> dict[float, float]:
        return {day: unbits(process.ask("deltat_ex", day, SOURCE["absent"], tag={"c": "K6d", "row": f"instant:{epoch}"},
                                        read=sections._number)["out"]) for epoch, day in self.instants}

    def scales(self, process: Process, mode: str, form: str) -> None:
        for _epoch, day in self.instants:
            self.value(process, "K6u", mode, form, day, asked=form, function="get_ayanamsa_ex_ut")
            self.value(process, "K6t", mode, form, day, asked=form,
                       at=day if self.fault == "scale_in_k6" else day + self.delta[day])

    def names(self, process: Process) -> None:
        for mode in self.named:
            process.ask("get_ayanamsa_name", self.held(mode), tag={"c": "K7c", "row": f"subject:{mode}"},
                        read=sections._text)

    def second(self, mode: str) -> list[Any]:
        """The second program's process for one mode, as it printed it. ⛔ It does not share a planted mistake."""
        done = subprocess.run([sys.executable, "-I", str(SECOND), mode, self.session.paths["empty"],
                               *(bits(day) for _e, day in self.instants)], capture_output=True, text=True, check=False,
                              cwd=self.session.work_dir, env=grid.child_environment())
        if done.returncode != 0:
            raise Refusal(f"the second program failed: {sections.redact_environment(done.stderr.strip())[-400:]}")
        said = json.loads(done.stdout)
        self.session.admit(said)
        if said["library"] != grid.LIBRARY_PIN:
            raise Refusal(f"the second program called the library {said['library']}")
        return said["calls"]


# ======================================================================================
# The files
# ======================================================================================


class Asked:
    """What the headers say was asked, and where a file stands: ⭐ beside the others, under one stem."""

    mark: dict[str, Any] = {}

    def __init__(self, stem: str):
        self.stem = stem

    def place(self, name: str, _section: bool) -> str:
        return f"{self.stem}-{name}"


def section_of(form: str) -> dict[str, Any]:
    entry_point, more = ASKED[form]
    return {"claimed_class": CLASS, "subject": HOME, "generation": "warm_in_row_order", "entry_point": entry_point,
            "requested": "moshier", "returned": "moshier", "requested_word": SOURCE["absent"] + more,
            "configuration": configuration(form, HOME)}


def emit(session: Session, instants: Sequence[tuple[str, float]], emission: Emission, plan_sha256: str) -> None:
    rows, processes = Readings(session, FOUR[:1], FOUR[:2], instants).run()
    faults = {fault: Readings(session, FOUR, FOUR, instants, fault).run() for fault in FAULTS}
    basis = {"library_version": grid.LIBRARY_PIN, "called_via": emission.oracle["called_via"], "data_files": {"files": []},
             "sections": {form: section_of(form) for form in FORMS}}
    request = {"plan_sha256": plan_sha256, "subject": HOME, "rows": len(rows)}
    emission.write("ayanamsha.jsonl", emission.header(
        "numeric_pin", f"The ayanamsha of the mode {HOME} at two consecutive seconds and at J2000.0, without nutation "
        "and with it, and the nutation in longitude",
        {"data_files": {"directory_contents_verified": True, "files": []}, "ephemeris_basis": basis}, request=request,
        classification={form: {"class": "reference_only"} for form in FORMS},
        section_units={form: {"values": ["degree"]} for form in FORMS}), [row for _mode, row in rows])
    record = Record()
    for name, calls, program in processes:
        record.add(name, calls, program)
    emission.write("controls.jsonl", emission.calls("Controls of the ayanamsha at two consecutive seconds",
                                                    "knife_edge_calls@1", record, request=request), record.rows)
    record, planted = Record(), []
    for fault, (rows, processes) in faults.items():
        planted += [{"run": fault, "subject": mode, **row} for mode, row in rows]
        for name, calls, program in processes:
            record.add(name, calls, program, run=fault)
    emission.write("faults.jsonl", emission.calls("Four modes read once rightly and six times with one planted mistake",
                                                  "knife_edge_faults@1", record, request=request),
                   [*planted, *record.rows])


def without_the_holder(data_files: Mapping[str, Any]) -> dict[str, Any]:
    """What the headers say of the data files, less who published them."""
    return {**data_files, "files": [{k: v for k, v in one.items() if k != "publisher"} for one in data_files["files"]]}


def require_not_named(paths: Sequence[Path]) -> None:
    for path in paths:
        if found := NOT_NAMED.search(path.read_bytes()):
            raise Refusal(f"{path.name} names {found.group(0).decode('ascii')!r}")


def labels_of(log: bytes, line: int) -> list[str]:
    lines = [json.loads(text) for text in log.decode("utf-8").splitlines()]
    found = [entry for entry in lines if entry["n"] == line]
    if len(found) != 1:
        raise Refusal(f"the log has {len(found)} lines {line}")
    return [found[0]["before"], found[0]["after"]]


def named(path: Path, digest: str) -> bytes:
    data = path.read_bytes()
    if sha256(data) != digest:
        raise Refusal(f"{path.name} is not the file named")
    return data


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    plan = commands.add_parser("plan")
    plan.add_argument("--log", required=True, type=Path)
    plan.add_argument("--log-sha256", required=True)
    plan.add_argument("--line", required=True, type=int)
    plan.add_argument("--out", required=True, type=Path)
    read = commands.add_parser("read")
    read.add_argument("--plan", required=True, type=Path)
    read.add_argument("--plan-sha256", required=True)
    read.add_argument("--ephe-path", required=True, type=Path)
    read.add_argument("--out", required=True, type=Path)
    read.add_argument("--stem", required=True, help="what the names of the three files begin with")
    read.add_argument("--workers", type=int, default=16)
    args = parser.parse_args(argv)
    print(describe_reserved_names())
    try:
        if args.command == "plan":
            if args.out.exists():
                raise Refusal(f"{args.out} exists")
            lines = plan_lines(labels_of(named(args.log, args.log_sha256), args.line))
            args.out.write_text("".join(map(line_of, lines)), encoding="ascii", newline="\n")
            print(f"{sha256(args.out.read_bytes())}  {args.out}")
            return 0
        generator, second = generator_for(SCRIPT), generator_for(SECOND)
        names = [args.out / f"{args.stem}-{role}.jsonl" for role in ("ayanamsha", "controls", "faults")]
        if any(path.exists() for path in names):
            raise Refusal("a file of this stem exists; each emission goes to a new one")
        instants = days_of(named(args.plan, args.plan_sha256))
        grid.require_binding()
        sections.require_constants()
        ephe = args.ephe_path.resolve()
        data_files = without_the_holder(grid.require_data_directory(ephe))
        with tempfile.TemporaryDirectory(prefix="knife-edge-") as root:
            empty, work, made = (Path(root).resolve() / name for name in ("empty", "work", "made"))
            for directory in (empty, work, made):
                directory.mkdir()
            session = Session({"empty": str(empty), "pinned": str(ephe)}, str(work), args.workers)
            emission = Emission(made, generator.as_json(), second.as_json(), Asked(args.stem), data_files, ("", ""))
            emit(session, instants, emission, args.plan_sha256)
            grid.require_empty(empty, "empty directory")
            grid.require_empty(work, "work directory")
            grid.require_data_directory(ephe)
            require_not_named([made / path.name for path in names])
            # ⭐ The three come to their place together, after the last check.
            args.out.mkdir(parents=True, exist_ok=True)
            for path in names:
                shutil.copyfile(made / path.name, path)
    except (Refusal, OSError, FixtureContractError, RuntimeError) as exc:
        print(f"REFUSED: {exc}", file=sys.stderr)
        return 2
    for path in names:
        print(f"{sha256(path.read_bytes())}  {path.stat().st_size:>9}  {path.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
