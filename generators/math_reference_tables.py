"""A math library's reference values: per function and stated domain, every input as a binary64 bit pattern and its
exact decimal, every value to 60 significant decimal digits and correctly rounded to binary64.

The domains arrive as data. A tab-separated file holds one row per (domain, function, operand): each operand's closed
interval, the zeros it holds, its floor, and the number of inputs the rule below gives per table. A companion file
lists the special selection input by input, for the functions that have one. Both are read by their digest. This
generator applies the rule and **writes nothing unless its count for every table equals the stated count and the stated
special selection is its own, up to the order of exactly tied inputs** (below). A different answer means the rule was
read differently, and settling that is not a recorder's job.

* ⭐ **The oracle is MPFR, through gmpy2.** Every value is computed at 256 bits and printed to 60 significant digits.
  The binary64 value is MPFR's own correctly rounded result at precision 53, with binary64's exponent range and
  subnormals (round to nearest, ties to even). It is not a rounding of the printed digits.
* ⭐ **The cross-check is mpmath, at 384 bits, on its pure-Python integers**, so the two share no arithmetic code.
  Every row is recomputed. The two 60-digit values must agree to within one unit of the 50th significant digit, and the
  two binary64 patterns must be equal, or nothing is written. ⚠ mpmath has no negative zero, and its ``fmod`` takes
  the divisor's sign. So wherever an operand or a result is zero, the cross-check takes the sign from C99's Annex F
  table, and ``fmod`` is |x| mod |y| with x's sign. Both rules are written out here, not inherited.
  The special selection is recomputed the same way.
* ⭐ **Every input lies in its stated domain**: inside [lo, hi] with |x| >= floor, or a zero the domain names.
* ⭐ **Everything is rendered before anything is written.** A refusal leaves no file behind. The total size is
  printed before writing; above the limit (20 MB unless given) nothing is written.
* ⛔ **Recorder, never explainer.** No library under test is called here; no error, ulp or band is computed.

The rule, per table. A table is a set of distinct inputs by bit pattern; an input chosen by two parts appears once,
and its ``points`` name both. A neighbour is always an adjacent binary64 value.

* **One operand** (sin, cos, sin_cos, asin): on each side the interval has, take every binade [2^e, 2^(e+1)) from
  the floor's binade (the floor rounded down to a power of two) while 2^e is below that side's end. Its 32 points
  ±2^e·(1 + j/32), j = 0..31, are kept when in the domain. Add lo, hi and the zeros named.
* **Two operands** (atan2(y, x), hypot(x, y)). A pair is in argument order. A placement of magnitudes (P, Q) is each
  of (±P, ±Q) and (±Q, ±P), kept when both operands are in their domains. There are three parts:
  1. *The ratio core*, at the core binade e_c: the largest e with 2^(e+1) at most every end of every side of either
     operand. For j = 0..31 and k in ``CORE_K``, place (2^e_c·(1 + j/32), 2^(e_c - k)·(1 + (j mod 8)/8)).
  2. *The magnitude sweep*: for every e from the smaller floor's binade to the binade below the largest |bound|,
     with L = 1.5·2^e, place (L, L·r) for r in ``SWEEP_RATIOS``. Add the axes: each zero of one operand against ±L
     on the other.
  3. *The corners*: every pair from each operand's {lo, hi, +floor, -floor} (the non-zero ones) and its zeros.
* **fmod(x, y)**: x by the one-operand rule, y the stated constant. Then, for each side and each binade of x's grid,
  take v = m·y, with m the largest integer for which m·y < 2^(e+1). Where m >= 1 and v >= 2^e, add ±v and its two
  neighbours, kept when in the domain.
* **Special** (sin, cos, sin_cos): for every k != 0 whose nearest binary64 x to k·π/2 lies in [lo, hi], the key is
  |x - k·π/2| / |x|. The 64 smallest keys are taken (ties: the smaller |x|, then +x), each with its two neighbours.

  ⭐ The key is |1 - (k/x)·π/2|, a function of the exact rational k/x, so inputs with equal k/x are exact ties (x and
  4x, say), and finite precision can only order them by noise. Ties are therefore decided exactly. The stated selection
  is what is written, input for input and rank for rank: it is accepted when it is this selection up to the order of
  exactly tied inputs, and refused otherwise. Every place it orders or keeps a tied input otherwise is written into
  the header.

Usage:
    python generators/math_reference_tables.py --domains FILE --domains-sha256 HEX \\
        --special FILE --special-sha256 HEX --out DIR [--max-bytes N]
    python generators/math_reference_tables.py --verify DIR
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import struct
import sys
import time
from dataclasses import dataclass
from decimal import Decimal, localcontext
from fractions import Fraction
from pathlib import Path
from typing import Any, Callable, Iterable, Sequence

HERE = Path(__file__).resolve().parent
sys.dont_write_bytecode = True
if str(HERE.parent / "src") not in sys.path:
    sys.path.insert(0, str(HERE.parent / "src"))

from saakshi.fixture import Generator, describe_reserved_names, validate_filename  # noqa: E402

#: MPFR's working precision for the printed value, and the digits printed.
PRECISION_BITS = 256
DIGITS = 60
#: The cross-check's working precision: a different one from the oracle's, by design.
CROSS_CHECK_BITS = 384
#: The two printed values must agree to within one unit of this significant digit.
AGREE_DIGITS = 50
#: Above this many bytes in all, nothing is written.
MAX_BYTES = 20_000_000

POINTS_PER_BINADE = 32
CORE_K = (0, 1, 2, 3, 4, 5, 6, 7, 8, 12, 16, 20, 24, 28, 32, 40, 48, 56, 64)
#: Each exact in binary64, and so is L·r for every L = 1.5·2^e the sweep reaches.
SWEEP_RATIOS = (1.0, 13 / 32, 13 / 16 * 2.0**-12)
SWEEP_RATIO_TEXT = ("1", "13/32", "13/16 * 2^-12")
SPECIAL_SELECTED = 64
SPECIAL_FUNCTIONS = frozenset({"sin", "cos", "sin_cos"})

#: Operand names in argument order, per function.
ARGUMENTS: dict[str, tuple[str, ...]] = {
    "sin": ("x",),
    "cos": ("x",),
    "sin_cos": ("x",),
    "asin": ("x",),
    "atan2": ("y", "x"),
    "hypot": ("x", "y"),
    "fmod": ("x", "y"),
}
TWO_OPERAND = frozenset({"atan2", "hypot"})
#: The order of the values a function returns, where it returns more than one.
OUTPUTS = {"sin_cos": ("sin", "cos")}

ZEROS: dict[str, tuple[float, ...]] = {"no": (), "+0": (0.0,), "±0": (0.0, -0.0)}

# The parts of the rule, as `points` names them, in the order they are listed on a row.
GRID, END, ZERO = "binade_grid", "end", "zero"
MULTIPLE, MULTIPLE_NEIGHBOUR = "divisor_multiple", "divisor_multiple_neighbour"
CORE, SWEEP, AXIS, CORNER = "ratio_core", "magnitude_sweep", "axis", "corner"
SPECIAL, SPECIAL_NEIGHBOUR = "near_k_pi_over_2", "near_k_pi_over_2_neighbour"
RULE_ORDER = (GRID, END, ZERO, MULTIPLE, MULTIPLE_NEIGHBOUR, CORE, SWEEP, AXIS, CORNER, SPECIAL, SPECIAL_NEIGHBOUR)
SPECIAL_RULES = frozenset({SPECIAL, SPECIAL_NEIGHBOUR})

DOMAIN_COLUMNS = (
    "domain", "function", "operand", "lo", "hi", "lo_hex", "hi_hex", "zero", "floor", "floor_hex",
    "table_rows_grid", "table_rows_special",
)
SPECIAL_COLUMNS = ("domain", "function", "multiples_in_domain", "rank", "x_hex", "x", "k", "rel_distance")


class Refusal(Exception):
    """A stop: the run writes nothing, and says what it found."""


# --------------------------------------------------------------------------------------------------------------------
# binary64
# --------------------------------------------------------------------------------------------------------------------


def bits(value: float) -> str:
    """The IEEE-754 binary64 bit pattern, as 0x and 16 lowercase hex digits."""
    return "0x" + struct.pack(">d", value).hex()


def from_bits(text: str) -> float:
    if not (text.startswith("0x") and len(text) == 18):
        raise Refusal(f"{text!r} is not a binary64 bit pattern")
    return struct.unpack(">d", bytes.fromhex(text[2:]))[0]


def exact_decimal(value: float) -> str:
    """The exact decimal value of a binary64, positional, sign kept on a zero (``-0``)."""
    return format(Decimal(value), "f")


def negative(value: float) -> bool:
    return math.copysign(1.0, value) < 0


def order_key(value: float) -> tuple[float, int]:
    """Numeric order, -0 before +0."""
    return (value, -1 if negative(value) else 1)


def floor_log2(value: float) -> int:
    """⌊log2 |value|⌋, exactly."""
    mantissa, exponent = math.frexp(abs(value))
    return exponent - 1


def ceil_log2(value: float) -> int:
    """⌈log2 |value|⌉, exactly."""
    mantissa, exponent = math.frexp(abs(value))
    return exponent - 1 if mantissa == 0.5 else exponent


def round_to_binary64(numerator: int, denominator: int) -> float:
    """The binary64 nearest to numerator/denominator, ties to even (CPython's integer true division)."""
    return numerator / denominator


# --------------------------------------------------------------------------------------------------------------------
# The stated domains
# --------------------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Operand:
    name: str
    lo: float
    hi: float
    zero: str
    floor: float

    def zeros(self) -> tuple[float, ...]:
        return ZEROS[self.zero]

    def holds(self, value: float) -> bool:
        if value == 0.0:
            return any(negative(value) == negative(z) for z in self.zeros())
        return self.lo <= value <= self.hi and abs(value) >= self.floor

    def sides(self) -> list[tuple[float, float]]:
        """(sign, end) for each side of zero the interval reaches."""
        out = []
        if self.hi > 0:
            out.append((1.0, self.hi))
        if self.lo < 0:
            out.append((-1.0, -self.lo))
        return out

    def as_request(self) -> dict[str, Any]:
        return {
            "operand": self.name,
            "lo": {"bits": bits(self.lo), "decimal": exact_decimal(self.lo)},
            "hi": {"bits": bits(self.hi), "decimal": exact_decimal(self.hi)},
            "zeros": ["-0" if negative(z) else "+0" for z in self.zeros()],
            "floor": {"bits": bits(self.floor), "decimal": exact_decimal(self.floor)},
        }

    @staticmethod
    def from_request(item: dict[str, Any]) -> "Operand":
        zeros = tuple(item["zeros"])
        token = {(): "no", ("+0",): "+0", ("+0", "-0"): "±0"}.get(zeros)
        if token is None:
            raise Refusal(f"operand {item['operand']!r}: zeros {list(zeros)} are not a stated form")
        return Operand(item["operand"], from_bits(item["lo"]["bits"]), from_bits(item["hi"]["bits"]), token,
                       from_bits(item["floor"]["bits"]))


@dataclass(frozen=True)
class Table:
    domain: str
    function: str
    operands: tuple[Operand, ...]
    rows_grid: int
    rows_special: int

    @property
    def filename(self) -> str:
        return f"{self.domain.lower()}-{self.function}.jsonl"

    @property
    def label(self) -> str:
        return f"{self.domain} {self.function}"


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def read_pinned(path: Path, expected: str) -> str:
    data = path.read_bytes()
    found = sha256_bytes(data)
    if found != expected.lower():
        raise Refusal(f"{path.name}: sha256 {found}, not the stated {expected}")
    return data.decode("utf-8")


def tsv_rows(text: str, columns: Sequence[str], where: str) -> list[dict[str, str]]:
    """The data rows of a tab-separated file whose comment lines begin with #. ⛔ Comments are not kept."""
    header: list[str] | None = None
    rows = []
    for number, line in enumerate(text.splitlines(), 1):
        if not line.strip() or line.startswith("#"):
            continue
        cells = line.split("\t")
        if header is None:
            missing = [c for c in columns if c not in cells]
            if missing:
                raise Refusal(f"{where}: no column {missing}")
            header = cells
            continue
        if len(cells) != len(header):
            raise Refusal(f"{where} line {number}: {len(cells)} cells under {len(header)} columns")
        rows.append(dict(zip(header, cells)))
    if header is None or not rows:
        raise Refusal(f"{where}: no rows")
    return rows


def exact_value(decimal_text: str, hex_text: str, where: str) -> float:
    """The value a hex float states, refused unless its decimal column names the same binary64."""
    value = float.fromhex(hex_text)
    if bits(float(decimal_text)) != bits(value):
        raise Refusal(f"{where}: {decimal_text} and {hex_text} are different binary64 values")
    return value


def read_domains(text: str) -> list[Table]:
    rows = tsv_rows(text, DOMAIN_COLUMNS, "the domains file")
    grouped: dict[tuple[str, str], list[dict[str, str]]] = {}
    for row in rows:
        grouped.setdefault((row["domain"], row["function"]), []).append(row)
    tables = []
    for (domain, function), group in grouped.items():
        where = f"the domains file, {domain} {function}"
        if function not in ARGUMENTS:
            raise Refusal(f"{where}: no rule for this function")
        names = tuple(row["operand"] for row in group)
        if names != ARGUMENTS[function]:
            raise Refusal(f"{where}: operands {names}, not {ARGUMENTS[function]} in argument order")
        counts = {(row["table_rows_grid"], row["table_rows_special"]) for row in group}
        if len(counts) != 1:
            raise Refusal(f"{where}: the per-table counts differ between operand rows: {sorted(counts)}")
        operands = []
        for row in group:
            if row["zero"] not in ZEROS:
                raise Refusal(f"{where}: zero {row['zero']!r} is not one of {sorted(ZEROS)}")
            op = Operand(
                row["operand"],
                exact_value(row["lo"], row["lo_hex"], f"{where} lo"),
                exact_value(row["hi"], row["hi_hex"], f"{where} hi"),
                row["zero"],
                exact_value(row["floor"], row["floor_hex"], f"{where} floor"),
            )
            if not (op.lo <= op.hi and op.floor > 0):
                raise Refusal(f"{where}: operand {op.name}: lo > hi or a floor that is not positive")
            if op.zeros() and not (op.lo <= 0.0 <= op.hi):
                raise Refusal(f"{where}: operand {op.name} names a zero outside [lo, hi]")
            operands.append(op)
        if function == "fmod":
            divisor = operands[1]
            if divisor.lo != divisor.hi or divisor.zeros() or divisor.lo <= 0:
                raise Refusal(f"{where}: the divisor is not one positive constant")
        grid, special = counts.pop()
        tables.append(Table(domain, function, tuple(operands), int(grid), int(special)))
    return tables


@dataclass(frozen=True)
class StatedSpecial:
    multiples: int
    picks: tuple[tuple[int, float, int, str], ...]  # (rank, x, k, the relative distance as printed)


def read_special(text: str) -> dict[tuple[str, str], StatedSpecial]:
    rows = tsv_rows(text, SPECIAL_COLUMNS, "the special file")
    grouped: dict[tuple[str, str], list[dict[str, str]]] = {}
    for row in rows:
        grouped.setdefault((row["domain"], row["function"]), []).append(row)
    out = {}
    for key, group in grouped.items():
        multiples = {row["multiples_in_domain"] for row in group}
        if len(multiples) != 1:
            raise Refusal(f"the special file, {key}: more than one multiples_in_domain")
        picks = tuple(
            (int(row["rank"]), exact_value(row["x"], row["x_hex"], f"the special file, {key} rank {row['rank']}"),
             int(row["k"]), row["rel_distance"])
            for row in group
        )
        out[key] = StatedSpecial(int(multiples.pop()), picks)
    return out


# --------------------------------------------------------------------------------------------------------------------
# The rule
# --------------------------------------------------------------------------------------------------------------------


class Picks:
    """A set of inputs by bit pattern, each with the parts of the rule that chose it."""

    def __init__(self) -> None:
        self.entries: dict[tuple[str, ...], tuple[tuple[float, ...], set[str]]] = {}
        self.special: dict[tuple[str, ...], dict[str, Any]] = {}

    def add(self, inputs: tuple[float, ...], rule: str) -> None:
        key = tuple(bits(v) for v in inputs)
        self.entries.setdefault(key, (inputs, set()))[1].add(rule)

    def count(self, rules: Iterable[str]) -> int:
        wanted = set(rules)
        return sum(1 for _, chosen in self.entries.values() if chosen & wanted)

    def ordered(self) -> list[tuple[tuple[str, ...], tuple[float, ...], list[str]]]:
        items = sorted(self.entries.items(), key=lambda item: tuple(order_key(v) for v in item[1][0]))
        return [(key, inputs, [r for r in RULE_ORDER if r in chosen]) for key, (inputs, chosen) in items]


def grid_binades(op: Operand) -> list[tuple[float, list[int]]]:
    start = floor_log2(op.floor)
    out = []
    for sign, end in op.sides():
        exponents = []
        e = start
        while math.ldexp(1.0, e) < end:
            exponents.append(e)
            e += 1
        out.append((sign, exponents))
    return out


def sample_one_operand(op: Operand, picks: Picks, slot: Callable[[float], tuple[float, ...]]) -> None:
    for sign, exponents in grid_binades(op):
        for e in exponents:
            for j in range(POINTS_PER_BINADE):
                value = sign * math.ldexp(1 + j / POINTS_PER_BINADE, e)
                if op.holds(value):
                    picks.add(slot(value), GRID)
    for value in (op.lo, op.hi):
        if not op.holds(value):
            raise Refusal(f"operand {op.name}: the stated end {value!r} lies outside its own domain")
        picks.add(slot(value), END)
    for zero in op.zeros():
        picks.add(slot(zero), ZERO)


def sample_divisor_multiples(op: Operand, divisor: float, picks: Picks) -> None:
    for sign, exponents in grid_binades(op):
        for e in exponents:
            top = math.ldexp(1.0, e + 1)
            m = math.ceil(Fraction(top) / Fraction(divisor)) - 1
            if m < 1:
                continue
            v = float(m) * divisor
            if not v < top:
                raise Refusal(f"fmod: {m}·{divisor!r} rounds to {v!r}, not below 2^{e + 1}: the rule is ambiguous here")
            if v < math.ldexp(1.0, e):
                continue
            for u, rule in ((v, MULTIPLE), (math.nextafter(v, -math.inf), MULTIPLE_NEIGHBOUR),
                            (math.nextafter(v, math.inf), MULTIPLE_NEIGHBOUR)):
                if op.holds(sign * u):
                    picks.add((sign * u, divisor), rule)


def core_binade(first: Operand, second: Operand) -> int:
    """The largest e with 2^(e+1) at most every end of every side either operand has."""
    return min(floor_log2(end) - 1 for op in (first, second) for _, end in op.sides())


def sample_two_operands(first: Operand, second: Operand, picks: Picks) -> None:
    def place(p: float, q: float, rule: str) -> None:
        for a, b in ((p, q), (q, p)):
            for sa in (1.0, -1.0):
                for sb in (1.0, -1.0):
                    u, w = sa * a, sb * b
                    if first.holds(u) and second.holds(w):
                        picks.add((u, w), rule)

    e_c = core_binade(first, second)
    for j in range(POINTS_PER_BINADE):
        p = math.ldexp(1 + j / POINTS_PER_BINADE, e_c)
        for k in CORE_K:
            place(p, math.ldexp(1 + (j % 8) / 8, e_c - k), CORE)

    lowest = floor_log2(min(first.floor, second.floor))
    highest = ceil_log2(max(abs(first.lo), abs(first.hi), abs(second.lo), abs(second.hi))) - 1
    for e in range(lowest, highest + 1):
        big = 1.5 * math.ldexp(1.0, e)
        for r in SWEEP_RATIOS:
            place(big, big * r, SWEEP)
        for zero in first.zeros():
            for sign in (1.0, -1.0):
                if second.holds(sign * big):
                    picks.add((zero, sign * big), AXIS)
        for zero in second.zeros():
            for sign in (1.0, -1.0):
                if first.holds(sign * big):
                    picks.add((sign * big, zero), AXIS)

    def corners(op: Operand) -> list[float]:
        return [v for v in (op.lo, op.hi, op.floor, -op.floor) if v != 0.0] + list(op.zeros())

    for a in corners(first):
        for b in corners(second):
            if first.holds(a) and second.holds(b):
                picks.add((a, b), CORNER)


def sample_grid(table: Table) -> Picks:
    picks = Picks()
    if table.function in TWO_OPERAND:
        sample_two_operands(table.operands[0], table.operands[1], picks)
    elif table.function == "fmod":
        x, y = table.operands
        sample_one_operand(x, picks, lambda v: (v, y.lo))
        sample_divisor_multiples(x, y.lo, picks)
    else:
        sample_one_operand(table.operands[0], picks, lambda v: (v,))
    return picks


@dataclass(frozen=True)
class Special:
    multiples: int
    ranked: tuple[tuple[int, float, int, str], ...]  # (rank, x, k, the key as printed)
    order: dict[Fraction, int]  # each exact-tie group (by k/x) -> its place in key order
    candidates: dict[str, int]  # every nearest binary64 in [lo, hi], by bit pattern -> its k


def tie_group(x: float, k: int) -> Fraction:
    """The exact rational k/x: candidates with equal k/x have exactly equal keys."""
    return Fraction(k) / Fraction(x)


def special_candidates(op: Operand) -> range:
    quarter = math.pi / 2
    return range(math.floor(op.lo / quarter) - 2, math.ceil(op.hi / quarter) + 3)


def rank_special(found: list[tuple[float, int]], key_of: Callable[[float, int], Any], separation: Any,
                 printed: Callable[[Any], str]) -> Special:
    """Rank (x, k) by |x - k·π/2| / |x|, deciding exact ties by the tie rule and never by rounding.

    ⭐ The key is |1 - (k/x)·π/2|, a function of the exact rational k/x alone. Two candidates with equal k/x have
    **exactly** equal keys: x and -x, and also x and 2x, 4x or 1.5x wherever that multiple is the nearest binary64 to
    its own multiple of π/2. Computed in finite precision, their keys differ by rounding alone, and an order taken from
    that difference is noise. So candidates are grouped by k/x, each group's key is computed once, and the tie rule
    (the smaller |x|, then +x) orders inside a group. Distinct groups have distinct keys, since π is irrational; two
    whose computed keys lie closer than ``separation`` (relative) cannot be ordered at this precision, and are refused.
    """
    groups: dict[Fraction, list[tuple[float, int]]] = {}
    for x, k in found:
        groups.setdefault(tie_group(x, k), []).append((x, k))
    keyed = sorted((key_of(*members[0]), group, members) for group, members in groups.items())
    for (a, _, _), (b, _, _) in zip(keyed, keyed[1:]):
        if not b - a > separation * b:
            raise Refusal(f"two special keys {printed(a)} and {printed(b)} lie too close to order at this precision")
    ranked = []
    for key, _, members in keyed:
        for x, k in sorted(members, key=lambda m: (abs(m[0]), negative(m[0]))):
            ranked.append((len(ranked) + 1, x, k, printed(key)))
    return Special(len(found), tuple(ranked[:SPECIAL_SELECTED]),
                   {group: place for place, (_, group, _) in enumerate(keyed)},
                   {bits(x): k for x, k in found})


def select_special_mpfr(op: Operand, gmpy2: Any) -> Special:
    """The nearest binary64 to each k·π/2 in [lo, hi], ranked by |x - k·π/2| / |x|; MPFR at 256 bits."""
    found = []
    with gmpy2.context(precision=PRECISION_BITS):
        half_pi = gmpy2.const_pi() / 2
        for k in special_candidates(op):
            if k != 0:
                x = round_to_binary64(*(int(n) for n in (half_pi * k).as_integer_ratio()))
                if op.lo <= x <= op.hi:
                    found.append((x, k))

        def key_of(x: float, k: int) -> Any:
            return abs(gmpy2.mpfr(x) - half_pi * k) / abs(gmpy2.mpfr(x))

        return rank_special(found, key_of, gmpy2.mpfr(2) ** -(PRECISION_BITS // 2), lambda v: format(v, ".6e"))


def select_special_mpmath(op: Operand, mpmath: Any) -> Special:
    """The same selection, recomputed by mpmath at the cross-check's precision."""
    found = []
    with mpmath.workprec(CROSS_CHECK_BITS):
        half_pi = mpmath.pi / 2
        for k in special_candidates(op):
            if k != 0:
                x = mpf_to_binary64(half_pi * k, mpmath)
                if op.lo <= x <= op.hi:
                    found.append((x, k))

        def key_of(x: float, k: int) -> Any:
            return abs(mpmath.mpf(x) - half_pi * k) / abs(mpmath.mpf(x))

        return rank_special(found, key_of, mpmath.mpf(2) ** -(CROSS_CHECK_BITS // 2),
                            lambda v: mpmath.nstr(v, 7, min_fixed=1, max_fixed=0))


def add_special(special: Special, picks: Picks) -> None:
    for rank, x, k, _ in special.ranked:
        for value, rule, position in ((x, SPECIAL, "nearest"), (math.nextafter(x, -math.inf), SPECIAL_NEIGHBOUR, "below"),
                                      (math.nextafter(x, math.inf), SPECIAL_NEIGHBOUR, "above")):
            picks.add((value,), rule)
            picks.special[(bits(value),)] = {"k": k, "rank": rank, "position": position}


# --------------------------------------------------------------------------------------------------------------------
# Values
# --------------------------------------------------------------------------------------------------------------------


def load_gmpy2() -> Any:
    import gmpy2

    return gmpy2


def load_mpmath() -> Any:
    """mpmath on its pure-Python integers, so the cross-check shares no arithmetic with MPFR's GMP."""
    os.environ["MPMATH_NOGMPY"] = "1"
    import mpmath

    if mpmath.libmp.BACKEND != "python":
        raise Refusal(
            f"mpmath was imported on its {mpmath.libmp.BACKEND!r} integers before this generator set MPMATH_NOGMPY; "
            "the cross-check would share GMP with the oracle. Run in a fresh process."
        )
    return mpmath


def oracle_identity(gmpy2: Any, mpmath: Any) -> dict[str, Any]:
    return {
        "library": "gmpy2",
        "library_version": gmpy2.version(),
        "mpfr_version": gmpy2.mpfr_version(),
        "gmp_version": gmpy2.mp_version(),
        "working_precision_bits": PRECISION_BITS,
        "emitted_digits": DIGITS,
        "binary64_rounding": "MPFR at precision 53, exponent range [-1073, 1024], subnormals, to nearest, ties to even",
        "cross_check": {
            "library": "mpmath",
            "library_version": mpmath.__version__,
            "integers": mpmath.libmp.BACKEND,
            "working_precision_bits": CROSS_CHECK_BITS,
            "agreement": f"the {DIGITS}-digit values within one unit of the {AGREE_DIGITS}th significant digit; "
                         "the binary64 bit patterns equal",
            "signed_zero": "C99 Annex F: sin, asin of a zero keep its sign; atan2(+-0, x) is +-0 for x > 0 or x = +0 "
                           "and +-pi for x < 0 or x = -0; atan2(y, +-0) is +-pi/2 by the sign of y; hypot of two "
                           "zeros is +0; fmod is |x| mod |y| with the sign of x, a zero result included",
        },
    }


def mpfr_values(function: str, inputs: Sequence[float], gmpy2: Any) -> tuple[list[str], list[float]]:
    """(60-digit values at 256 bits, correctly rounded binary64 values), from MPFR."""
    def call(args: list[Any]) -> list[Any]:
        if function == "sin":
            return [gmpy2.sin(args[0])]
        if function == "cos":
            return [gmpy2.cos(args[0])]
        if function == "sin_cos":
            return list(gmpy2.sin_cos(args[0]))
        if function == "asin":
            return [gmpy2.asin(args[0])]
        if function == "atan2":
            return [gmpy2.atan2(args[0], args[1])]
        if function == "hypot":
            return [gmpy2.hypot(args[0], args[1])]
        if function == "fmod":
            return [gmpy2.fmod(args[0], args[1])]
        raise Refusal(f"no oracle call for {function!r}")

    with gmpy2.context(precision=PRECISION_BITS):
        wide = call([gmpy2.mpfr(v) for v in inputs])
        digits = [format(w, f".{DIGITS - 1}e") for w in wide]
    with gmpy2.ieee(64):
        narrow = [float(n) for n in call([gmpy2.mpfr(v) for v in inputs])]
    return digits, narrow


def mpf_to_binary64(value: Any, mpmath: Any) -> float:
    """The binary64 nearest to an mpmath value, ties to even. ⚠ A zero comes back +0: the caller signs it.

    ⚠ ``mpf.man_exp`` gives the mantissa without its sign; the sign is the first member of ``_mpf_``.
    """
    sign, mantissa, exponent, _ = mpmath.mpf(value)._mpf_
    mantissa, exponent = (-int(mantissa) if sign else int(mantissa)), int(exponent)
    if exponent >= 0:
        return round_to_binary64(mantissa << exponent, 1)
    return round_to_binary64(mantissa, 1 << -exponent)


def signed(value: Any, sign_of: float, mpmath: Any) -> Any:
    return -abs(value) if negative(sign_of) else abs(value)


def mpmath_values(function: str, inputs: Sequence[float], mpmath: Any) -> tuple[list[str], list[float]]:
    """The cross-check: (60-digit values, binary64 values) from mpmath, zeros signed by C99 Annex F."""
    with mpmath.workprec(CROSS_CHECK_BITS):
        a = [mpmath.mpf(v) for v in inputs]
        zero_signs: list[float | None] = []  # per value: the sign a zero result takes, or None if it cannot be zero
        if function in ("sin", "asin"):
            values = [mpmath.sin(a[0]) if function == "sin" else mpmath.asin(a[0])]
            zero_signs = [inputs[0]]
        elif function == "cos":
            values, zero_signs = [mpmath.cos(a[0])], [None]
        elif function == "sin_cos":
            values, zero_signs = [mpmath.sin(a[0]), mpmath.cos(a[0])], [inputs[0], None]
        elif function == "atan2":
            y, x = inputs
            if y == 0.0:
                if x > 0 or (x == 0.0 and not negative(x)):
                    values = [mpmath.mpf(0)]
                else:
                    values = [signed(+mpmath.pi, y, mpmath)]
            elif x == 0.0:
                values = [signed(mpmath.pi / 2, y, mpmath)]
            else:
                values = [mpmath.atan2(a[0], a[1])]
            zero_signs = [y]
        elif function == "hypot":
            values, zero_signs = [mpmath.hypot(a[0], a[1])], [0.0]
        elif function == "fmod":
            x, _ = inputs
            values = [signed(mpmath.fmod(abs(a[0]), abs(a[1])), x, mpmath)]
            zero_signs = [x]
        else:
            raise Refusal(f"no cross-check call for {function!r}")
        digits = [mpmath.nstr(v, DIGITS, strip_zeros=False, min_fixed=1, max_fixed=0) for v in values]
        narrow = []
        for v, sign_of in zip(values, zero_signs):
            rounded = mpf_to_binary64(v, mpmath)
            if rounded == 0.0:
                if sign_of is None:
                    raise Refusal(f"{function}{tuple(inputs)}: a zero where the function cannot return one")
                rounded = math.copysign(0.0, sign_of)
            narrow.append(rounded)
    return digits, narrow


def digits_agree(a: str, b: str, digits: int = AGREE_DIGITS) -> bool:
    """Two printed values agree to `digits` significant digits: they differ by less than one unit of that digit."""
    da, db = Decimal(a), Decimal(b)
    if da == 0 or db == 0:
        return da == db
    with localcontext() as context:
        context.prec = 4 * DIGITS
        return abs(da - db) < Decimal(1).scaleb(da.adjusted() - (digits - 1))


def cross_check(function: str, inputs: Sequence[float], digits: list[str], narrow: list[float], mpmath: Any) -> None:
    other_digits, other_narrow = mpmath_values(function, inputs, mpmath)
    shown = ", ".join(f"{bits(v)} ({exact_decimal(v)})" for v in inputs)
    for i, (mine, theirs) in enumerate(zip(digits, other_digits)):
        if not digits_agree(mine, theirs):
            raise Refusal(f"cross-check: {function}({shown}) value {i}: MPFR {mine}, mpmath {theirs}")
    for i, (mine, theirs) in enumerate(zip(narrow, other_narrow)):
        if bits(mine) != bits(theirs):
            raise Refusal(f"cross-check: {function}({shown}) value {i}: binary64 MPFR {bits(mine)}, "
                          f"mpmath {bits(theirs)}")


# --------------------------------------------------------------------------------------------------------------------
# The tables
# --------------------------------------------------------------------------------------------------------------------


def reconcile(table: Table, rule: Special, stated: StatedSpecial | None) -> tuple[Special, dict[str, Any], list[str]]:
    """The stated selection, taken input for input and rank for rank where it is the rule's own up to exact ties.

    ⭐ Accepted only when: the multiples counted are the rule's; the ranks run 1..N with N the rule's; every stated x is
    the nearest binary64 to its k·π/2 inside the domain; the stated order is by key (its exact-tie groups never step
    back); and it takes as many inputs from each exact-tie group as the rule does. It may then differ from the tie
    clause only in which members of a tied group it lists first, and, where a group straddles the last rank, which
    of them it keeps. ⛔ Anything else is refused. Every such difference is returned, to be written into the header.
    """
    label = table.label
    if stated is None:
        problems = [f"{label}: the special file lists no selection; the rule chooses {len(rule.ranked)}"] \
            if rule.ranked else []
        return rule, {}, problems
    want = stated.picks
    problems = []
    if stated.multiples != rule.multiples:
        problems.append(f"{label}: {rule.multiples} multiples of pi/2 in the domain; stated {stated.multiples}")
    if [r for r, _, _, _ in want] != list(range(1, len(rule.ranked) + 1)):
        problems.append(f"{label}: stated ranks {[r for r, _, _, _ in want][:3]}...; the rule ranks "
                        f"1..{len(rule.ranked)}")
    if len({bits(x) for _, x, _, _ in want}) != len(want):
        problems.append(f"{label}: the stated selection lists an input twice")
    groups = []
    for r, x, k, _ in want:
        if rule.candidates.get(bits(x)) != k:
            problems.append(f"{label} rank {r}: {x!r} is not the nearest binary64 to {k}*pi/2 inside the domain")
        else:
            groups.append(rule.order[tie_group(x, k)])
    if not problems:
        if groups != sorted(groups):
            problems.append(f"{label}: the stated selection is not in key order")
        if sorted(groups) != sorted(rule.order[tie_group(x, k)] for _, x, k, _ in rule.ranked):
            problems.append(f"{label}: the stated selection is not the rule's up to the order of exactly tied inputs")
    if problems:
        return rule, {}, problems
    rule_bits = [bits(x) for _, x, _, _ in rule.ranked]
    stated_bits = [bits(x) for _, x, _, _ in want]
    differences = {
        "ranks_ordered_otherwise": sum(1 for a, b in zip(rule_bits, stated_bits) if a != b),
        "stated_only": [{"x": bits(x), "k": k} for _, x, k, _ in want if bits(x) not in set(rule_bits)],
        "tie_clause_only": [{"x": bits(x), "k": k} for _, x, k, _ in rule.ranked if bits(x) not in set(stated_bits)],
    }
    return Special(rule.multiples, want, rule.order, rule.candidates), differences, []


@dataclass
class Built:
    table: Table
    rows: list[dict[str, Any]]
    counts: dict[str, int]
    multiples: int | None
    differences: dict[str, Any]
    printed_key_differences: list[str]


def build_table(table: Table, stated: StatedSpecial | None, gmpy2: Any, mpmath: Any) -> tuple[Built, list[str]]:
    picks = sample_grid(table)
    grid = len(picks.entries)
    problems: list[str] = []
    special, differences, printed = None, {}, []
    if table.function in SPECIAL_FUNCTIONS:
        rule = select_special_mpfr(table.operands[0], gmpy2)
        other = select_special_mpmath(table.operands[0], mpmath)
        if [(bits(x), k) for _, x, k, _ in rule.ranked] != [(bits(x), k) for _, x, k, _ in other.ranked] \
                or rule.multiples != other.multiples:
            problems.append(f"{table.label}: the cross-check's selection differs from MPFR's")
        special, differences, found = reconcile(table, rule, stated)
        problems += found
        if not found and stated:
            with gmpy2.context(precision=PRECISION_BITS):
                half_pi = gmpy2.const_pi() / 2
                printed = [f"rank {r}: {format(abs(gmpy2.mpfr(x) - half_pi * k) / abs(gmpy2.mpfr(x)), '.6e')} here, "
                           f"{text} stated" for r, x, k, text in stated.picks
                           if format(abs(gmpy2.mpfr(x) - half_pi * k) / abs(gmpy2.mpfr(x)), ".6e") != text]
        add_special(special, picks)
    elif stated:
        problems.append(f"{table.label}: the special file lists a selection for a function without one")
    n_special = picks.count(SPECIAL_RULES)
    if grid != table.rows_grid:
        problems.append(f"{table.label}: grid {grid} inputs; stated {table.rows_grid}")
    if n_special != table.rows_special:
        problems.append(f"{table.label}: special {n_special} inputs; stated {table.rows_special}")
    overlap = sum(1 for _, chosen in picks.entries.values() if chosen & SPECIAL_RULES and chosen - SPECIAL_RULES)
    counts = {"grid": grid, "special": n_special, "both": overlap, "rows": len(picks.entries)}
    multiples = special.multiples if special else None
    if problems:
        return Built(table, [], counts, multiples, differences, printed), problems

    rows = []
    names = ARGUMENTS[table.function]
    for key, inputs, rules in picks.ordered():
        for op, value in zip(table.operands, inputs):
            if not op.holds(value):
                raise Refusal(f"{table.label}: {bits(value)} lies outside operand {op.name}'s domain")
        digits, narrow = mpfr_values(table.function, inputs, gmpy2)
        cross_check(table.function, inputs, digits, narrow, mpmath)
        row: dict[str, Any] = {
            "function": table.function,
            "domain": table.domain,
            "inputs": [{"operand": n, "bits": bits(v), "decimal": exact_decimal(v)} for n, v in zip(names, inputs)],
            "value_digits": digits[0] if len(digits) == 1 else digits,
            "value_rn_bits": bits(narrow[0]) if len(narrow) == 1 else [bits(v) for v in narrow],
            "points": rules,
        }
        if key in picks.special:
            row["k_pi_over_2"] = picks.special[key]
        rows.append(row)
    return Built(table, rows, counts, multiples, differences, printed), []


def header_for(built: Built, generator: Generator, oracle: dict[str, Any], generated: str,
               digests: dict[str, str], host: dict[str, str]) -> dict[str, Any]:
    table = built.table
    sampling: dict[str, Any] = {"points_per_binade": POINTS_PER_BINADE}
    if table.function in TWO_OPERAND:
        sampling.update({
            "rule": "two_operand",
            "core_binade": core_binade(*table.operands),
            "core_k": list(CORE_K),
            "sweep_ratios": list(SWEEP_RATIO_TEXT),
        })
    elif table.function == "fmod":
        sampling["rule"] = "one_operand_with_divisor_multiples"
    else:
        sampling["rule"] = "one_operand"
    if table.function in SPECIAL_FUNCTIONS:
        sampling["special"] = {
            "rule": "the nearest binary64 x to k*pi/2, k != 0, in [lo, hi], ranked by |x - k*pi/2| / |x|; "
                    "ties: the smaller |x|, then +x",
            "selected": SPECIAL_SELECTED,
            "neighbours_each": 2,
            "multiples_in_domain": built.multiples,
            "selection": "the special file's, input for input and rank for rank, accepted because it is this rule's "
                         "selection up to the order of exactly tied inputs (a key depends on the exact k/x alone)",
            "differs_from_the_tie_clause": built.differences,
        }
    request: dict[str, Any] = {
        "function": table.function,
        "domain": table.domain,
        "operands": [op.as_request() for op in table.operands],
        "domains_sha256": digests["domains"],
        "special_sha256": digests["special"],
        "sampling": sampling,
        "counts": built.counts,
    }
    if table.function in OUTPUTS:
        request["outputs"] = list(OUTPUTS[table.function])
    return {
        "generator": {"repository": generator.repo, "script": generator.script, "commit": generator.commit},
        "oracle": oracle,
        "generated": generated,
        "request": request,
        "host": host,
    }


def render(header: dict[str, Any], rows: list[dict[str, Any]]) -> bytes:
    lines = [json.dumps(header, ensure_ascii=True)] + [json.dumps(row, ensure_ascii=True) for row in rows]
    return ("\n".join(lines) + "\n").encode("ascii")


def emit(tables: list[Table], special: dict[tuple[str, str], StatedSpecial], digests: dict[str, str],
         generator: Generator, out: Path, *, generated: str, host: dict[str, str], max_bytes: int = MAX_BYTES,
         say: Callable[[str], None] = print) -> dict[str, str]:
    """Build every table, check it, render it; write only if every check holds. Returns {filename: sha256}."""
    if out.exists() and any(out.iterdir()):
        raise Refusal(f"{out} is not empty: every emission goes into a new directory")
    for table in tables:
        validate_filename(Path(table.filename))
    unknown = set(special) - {(t.domain, t.function) for t in tables}
    if unknown:
        raise Refusal(f"the special file names tables the domains file does not: {sorted(unknown)}")
    gmpy2, mpmath = load_gmpy2(), load_mpmath()
    oracle = oracle_identity(gmpy2, mpmath)

    built, problems = [], []
    for table in tables:
        started = time.monotonic()
        item, found = build_table(table, special.get((table.domain, table.function)), gmpy2, mpmath)
        problems += found
        built.append(item)
        say(f"{table.label}: grid {item.counts['grid']} (stated {table.rows_grid}), special {item.counts['special']} "
            f"(stated {table.rows_special}), rows {item.counts['rows']}"
            + (f", {item.multiples} multiples of pi/2" if item.multiples is not None else "")
            + f" [{time.monotonic() - started:.1f} s]")
        for line in item.printed_key_differences:
            say(f"    the printed relative distance differs (the inputs do not): {line}")
    if problems:
        raise Refusal("the rule was read differently; nothing written:\n" + "\n".join(f"  {p}" for p in problems))

    files = {item.table.filename: render(header_for(item, generator, oracle, generated, digests, host), item.rows)
             for item in built}
    total = sum(len(data) for data in files.values())
    say(f"{sum(len(item.rows) for item in built)} inputs in {len(files)} files, {total} bytes in all")
    if total > max_bytes:
        raise Refusal(f"{total} bytes is above the limit of {max_bytes}; nothing written")

    out.mkdir(parents=True, exist_ok=True)
    sums = {}
    for name, data in files.items():
        (out / name).write_bytes(data)
        sums[name] = sha256_bytes(data)
    (out / "SHA256SUMS").write_text("".join(f"{sums[n]}  {n}\n" for n in sorted(sums)), encoding="ascii")
    return sums


# --------------------------------------------------------------------------------------------------------------------
# Verify: every row of an emitted directory recomputed from its own bytes
# --------------------------------------------------------------------------------------------------------------------


def verify(directory: Path, say: Callable[[str], None] = print) -> int:
    gmpy2, mpmath = load_gmpy2(), load_mpmath()
    listed = {}
    for line in (directory / "SHA256SUMS").read_text(encoding="ascii").splitlines():
        digest, name = line.split("  ", 1)
        listed[name] = digest
    found = sorted(p.name for p in directory.glob("*.jsonl"))
    if sorted(listed) != found:
        raise Refusal(f"SHA256SUMS lists {sorted(listed)}; the directory holds {found}")
    total = 0
    for name in found:
        data = (directory / name).read_bytes()
        if sha256_bytes(data) != listed[name]:
            raise Refusal(f"{name}: its bytes are not the ones SHA256SUMS names")
        lines = data.decode("ascii").splitlines()
        header, rows = json.loads(lines[0]), [json.loads(line) for line in lines[1:]]
        request = header["request"]
        function = request["function"]
        operands = [Operand.from_request(item) for item in request["operands"]]
        if len(rows) != request["counts"]["rows"]:
            raise Refusal(f"{name}: {len(rows)} rows; the header states {request['counts']['rows']}")
        previous = None
        for number, row in enumerate(rows, 2):
            where = f"{name} line {number}"
            inputs = []
            for op, item in zip(operands, row["inputs"]):
                value = from_bits(item["bits"])
                if item["decimal"] != exact_decimal(value) or bits(float(Decimal(item["decimal"]))) != item["bits"]:
                    raise Refusal(f"{where}: the decimal {item['decimal']} is not the exact value of {item['bits']}")
                if not op.holds(value):
                    raise Refusal(f"{where}: {item['bits']} lies outside operand {op.name}'s domain")
                inputs.append(value)
            here = tuple(order_key(v) for v in inputs)
            if previous is not None and not previous < here:
                raise Refusal(f"{where}: rows not in strictly increasing input order")
            previous = here
            digits = row["value_digits"] if isinstance(row["value_digits"], list) else [row["value_digits"]]
            patterns = row["value_rn_bits"] if isinstance(row["value_rn_bits"], list) else [row["value_rn_bits"]]
            again_digits, again_narrow = mpfr_values(function, inputs, gmpy2)
            if again_digits != digits or [bits(v) for v in again_narrow] != patterns:
                raise Refusal(f"{where}: MPFR does not reproduce the row")
            cross_check(function, inputs, digits, [from_bits(p) for p in patterns], mpmath)
        total += len(rows)
        say(f"{name}: {len(rows)} rows recomputed from the file; MPFR reproduces each, mpmath agrees")
    say(f"{total} rows in {len(found)} files: clean")
    return total


# --------------------------------------------------------------------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--domains", type=Path, help="the stated domains, one row per (domain, function, operand)")
    parser.add_argument("--domains-sha256")
    parser.add_argument("--special", type=Path, help="the stated special selection, input by input")
    parser.add_argument("--special-sha256")
    parser.add_argument("--out", type=Path, help="a new or empty directory")
    parser.add_argument("--max-bytes", type=int, default=MAX_BYTES)
    parser.add_argument("--verify", type=Path, help="recompute every row of an emitted directory and stop")
    args = parser.parse_args(argv)
    try:
        if args.verify:
            verify(args.verify)
            return 0
        if not all((args.domains, args.domains_sha256, args.special, args.special_sha256, args.out)):
            parser.error("--domains, --domains-sha256, --special, --special-sha256 and --out are required")
        from saakshi.provenance import generator_for, host_record, today

        print(describe_reserved_names())
        generator = generator_for(Path(__file__))
        tables = read_domains(read_pinned(args.domains, args.domains_sha256))
        special = read_special(read_pinned(args.special, args.special_sha256))
        digests = {"domains": args.domains_sha256.lower(), "special": args.special_sha256.lower()}
        print(f"{len(tables)} tables; {sum(t.rows_grid + t.rows_special for t in tables)} inputs stated in all")
        sums = emit(tables, special, digests, generator, args.out, generated=today(), host=host_record(),
                    max_bytes=args.max_bytes)
        for name in sorted(sums):
            print(f"{sums[name]}  {name}")
        return 0
    except Refusal as exc:
        print(f"REFUSED: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
