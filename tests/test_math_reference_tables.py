"""The math reference tables' generator: the sampling rule, the stated files, the special selection, the values.

The first half needs only Python: the rule's counts on intervals whose counts are derived by hand in each test, the
reading of the two stated files, the acceptance of a stated special selection, and the agreement of printed values. The
second half calls MPFR (gmpy2) and the cross-check (mpmath) and skips without them.
"""

from __future__ import annotations

import importlib.util
import json
import math
import os
import sys
from decimal import Decimal
from fractions import Fraction
from pathlib import Path

import pytest

#: The cross-check must not share GMP with the oracle; mpmath reads this when it is first imported.
os.environ.setdefault("MPMATH_NOGMPY", "1")

ROOT = Path(__file__).resolve().parents[1]
sys.dont_write_bytecode = True
_SPEC = importlib.util.spec_from_file_location("math_reference_tables", ROOT / "generators" / "math_reference_tables.py")
m = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = m
_SPEC.loader.exec_module(m)

from saakshi.fixture import Generator  # noqa: E402

PM0 = "±0"


def op(name: str, lo: float, hi: float, zero: str, floor: float) -> "m.Operand":
    return m.Operand(name, lo, hi, zero, floor)


def table(domain: str, function: str, *operands: "m.Operand", grid: int = 0, special: int = 0) -> "m.Table":
    return m.Table(domain, function, tuple(operands), grid, special)


# --------------------------------------------------------------------------------------------------------------------
# binary64
# --------------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("value", [0.1, -0.0, 0.0, 2.0**66, -(2.0**-53) * 1.96875, 1296000.0, math.pi, 5e-324])
def test_an_input_is_its_bit_pattern_and_its_exact_decimal(value: float) -> None:
    text = m.exact_decimal(value)
    assert "e" not in text.lower(), "the decimal is positional"
    assert Decimal(text) == Decimal(value), "the decimal is the double's exact value, not a rounding of it"
    assert m.bits(float(Decimal(text))) == m.bits(value)
    assert m.bits(value).startswith("0x") and len(m.bits(value)) == 18
    assert m.bits(m.from_bits(m.bits(value))) == m.bits(value)
    assert text.startswith("-") == m.negative(value), "a zero keeps its sign"


def test_binade_exponents_are_exact() -> None:
    assert [m.floor_log2(v) for v in (1.0, 1.5, 2.0, 0.25, 9.42, 2.0**-53)] == [0, 0, 1, -2, 3, -53]
    assert [m.ceil_log2(v) for v in (1.0, 1.5, 2.0, 0.25, 9.42, 2.0**66)] == [0, 1, 1, -2, 4, 66]


def test_order_puts_minus_zero_first() -> None:
    assert sorted([0.0, -1.0, -0.0, 1.0], key=m.order_key) == [-1.0, -0.0, 0.0, 1.0]
    assert m.negative(sorted([0.0, -0.0], key=m.order_key)[0])


# --------------------------------------------------------------------------------------------------------------------
# The rule — counts derived by hand in each test
# --------------------------------------------------------------------------------------------------------------------


def test_one_operand_a_single_binade_and_its_ends() -> None:
    # [0.25, 0.5], no zero: one binade, e = -2 (2^-1 is not below the end 0.5): 32 points; lo is the binade's j = 0;
    # hi is new. 32 + 1 = 33.
    picks = m.sample_grid(table("A", "sin_cos", op("x", 0.25, 0.5, "no", 0.25)))
    assert len(picks.entries) == 33
    assert picks.entries[(m.bits(0.25),)][1] == {m.GRID, m.END}
    assert picks.entries[(m.bits(0.5),)][1] == {m.END}


def test_one_operand_both_sides_and_both_zeros() -> None:
    # [-0.5, 0.5], ±0, floor 2^-33: e = -33..-2 is 32 binades a side, 32 points each: 2·1024, + 2 ends + 2 zeros.
    picks = m.sample_grid(table("A", "sin", op("x", -0.5, 0.5, PM0, 2.0**-33)))
    assert len(picks.entries) == 2052
    assert picks.entries[(m.bits(-0.0),)][1] == {m.ZERO}
    assert (m.bits(2.0**-34),) not in picks.entries, "nothing below the floor"


def test_one_operand_unequal_sides() -> None:
    # [-8192, 4096], ±0, floor 2^-12: the positive side has e = -12..11 (24 binades), the negative e = -12..12 (25).
    # 49·32 + 2 + 2 = 1572.
    assert len(m.sample_grid(table("A", "sin", op("x", -8192.0, 4096.0, PM0, 2.0**-12))).entries) == 1572


def test_one_operand_a_domain_bound_cuts_its_binade() -> None:
    # x in [pi, pi + prev(2pi)], no zero, floor pi: the binade of 2 keeps j >= 19 (13 points), that of 4 all 32, that
    # of 8 keeps j <= 5 (6 points): 51, + 2 ends. The divisor 2pi: e = 1 has m = 0; e = 2 has m = 1, v = 2pi, its
    # two neighbours; e = 3 has v = 4pi, above hi. 51 + 2 + 3 = 56.
    hi = math.nextafter(2 * math.pi, 0.0) + math.pi
    picks = m.sample_grid(table("K", "fmod", op("x", math.pi, hi, "no", math.pi),
                                op("y", 2 * math.pi, 2 * math.pi, "no", 2 * math.pi)))
    assert len(picks.entries) == 56
    assert picks.entries[(m.bits(2 * math.pi), m.bits(2 * math.pi))][1] == {m.MULTIPLE}


def test_fmod_a_multiple_on_the_grid_appears_once_with_both_parts() -> None:
    # x in [-512, 512], ±0, floor 2^-53, y = 360: e = -53..8 is 62 binades a side: 3968 + 2 + 2 = 3972. Only e = 8 has
    # m >= 1 (m = 1, v = 360); 360 = 256·(1 + 13/32) is a grid point, so each side adds its two neighbours: 3976.
    picks = m.sample_grid(table("R", "fmod", op("x", -512.0, 512.0, PM0, 2.0**-53), op("y", 360.0, 360.0, "no", 360.0)))
    assert len(picks.entries) == 3976
    assert picks.entries[(m.bits(-360.0), m.bits(360.0))][1] == {m.GRID, m.MULTIPLE}
    assert picks.entries[(m.bits(math.nextafter(360.0, 0.0)), m.bits(360.0))][1] == {m.MULTIPLE_NEIGHBOUR}


def test_fmod_multiples_of_a_large_divisor() -> None:
    # x in [-2^33, 2^34], ±0, floor 2^7: positive e = 7..33 (27), negative e = 7..32 (26): 1696 + 2 + 2 = 1700.
    # y = 1296000 > 2^20: m >= 1 from e = 20 (14 positive binades, 13 negative), three inputs each: 1700 + 81 = 1781.
    picks = m.sample_grid(table("G", "fmod", op("x", -(2.0**33), 2.0**34, PM0, 128.0),
                                op("y", 1296000.0, 1296000.0, "no", 1296000.0)))
    assert len(picks.entries) == 1781


def test_two_operands_every_pair_is_in_its_domain_and_every_part_is_present() -> None:
    y, x = op("y", -1.0, 1.0, PM0, 2.0**-13), op("x", -1.0, 1.0, PM0, 2.0**-11)
    picks = m.sample_grid(table("U", "atan2", y, x))
    assert m.core_binade(y, x) == -1
    for inputs, rules in picks.entries.values():
        assert y.holds(inputs[0]) and x.holds(inputs[1])
    every = set().union(*(rules for _, rules in picks.entries.values()))
    assert every == {m.CORE, m.SWEEP, m.AXIS, m.CORNER}
    for a in (0.0, -0.0):
        for b in (0.0, -0.0):
            assert (m.bits(a), m.bits(b)) in picks.entries, "both zeros of both operands meet at the corners"
    # A placement is symmetric where both orders are kept: the core's (P, Q) at j = 3, k = 0.
    p, q = 0.5 * (1 + 3 / 32), 0.5 * (1 + 3 / 8)
    for a, b in ((p, -q), (-q, p), (-p, -q), (q, -p)):
        assert m.CORE in picks.entries[(m.bits(a), m.bits(b))][1]


def test_two_operands_the_core_binade_is_set_by_the_smallest_end() -> None:
    assert m.core_binade(op("y", -16.0, 16.0, PM0, 2.0**-20), op("x", 2.0**-9, 64.0, "no", 2.0**-9)) == 3
    # A one-signed operand has one end; a zero lower end is not a side.
    assert m.core_binade(op("y", 0.0, 2.0**60, "+0", 2.0**-53), op("x", -(2.0**53), 2.0**66, "+0", 0.5)) == 52


def test_two_operands_a_plus_zero_domain_never_takes_minus_zero() -> None:
    picks = m.sample_grid(table("N", "atan2", op("y", 0.0, 2.0**60, "+0", 2.0**-53),
                                op("x", -(2.0**53), 2.0**66, "+0", 0.5)))
    assert (m.bits(0.0), m.bits(0.0)) in picks.entries
    assert not any(m.negative(v) and v == 0.0 for inputs, _ in picks.entries.values() for v in inputs)
    assert not any(inputs[0] < 0 for inputs, _ in picks.entries.values())


# --------------------------------------------------------------------------------------------------------------------
# The stated files
# --------------------------------------------------------------------------------------------------------------------

HEADER = "\t".join(m.DOMAIN_COLUMNS + ("table_est_bytes",))


def domains_text(*rows: tuple) -> str:
    lines = ["# a comment line is not data", HEADER]
    for domain, function, name, lo, hi, zero, floor, grid, special in rows:
        lines.append("\t".join([domain, function, name, repr(lo), repr(hi), lo.hex(), hi.hex(), zero, repr(floor),
                                floor.hex(), str(grid), str(special), "0"]))
    return "\n".join(lines) + "\n# a closing comment\n"


def test_the_domains_file_is_read_by_its_digest(tmp_path: Path) -> None:
    path = tmp_path / "d.tsv"
    path.write_text(domains_text(("A", "sin", "x", -0.5, 0.5, PM0, 2.0**-33, 2052, 0)), encoding="utf-8")
    with pytest.raises(m.Refusal, match="sha256"):
        m.read_pinned(path, "0" * 64)
    tables = m.read_domains(m.read_pinned(path, m.sha256_bytes(path.read_bytes())))
    assert tables == [table("A", "sin", op("x", -0.5, 0.5, PM0, 2.0**-33), grid=2052)]


def test_the_domains_file_refuses_what_it_cannot_read_one_way() -> None:
    good = ("A", "atan2", "y", -1.0, 1.0, PM0, 0.25, 10, 0), ("A", "atan2", "x", -1.0, 1.0, PM0, 0.25, 10, 0)
    assert len(m.read_domains(domains_text(*good))) == 1
    with pytest.raises(m.Refusal, match="argument order"):
        m.read_domains(domains_text(good[1], good[0]))
    with pytest.raises(m.Refusal, match="counts differ"):
        m.read_domains(domains_text(good[0], good[1][:7] + (11, 0)))
    with pytest.raises(m.Refusal, match="different binary64"):
        m.read_domains(domains_text(*good).replace("\t-1.0\t", "\t-1.5\t", 1))
    with pytest.raises(m.Refusal, match="divisor"):
        m.read_domains(domains_text(("F", "fmod", "x", -8.0, 8.0, PM0, 1.0, 5, 0),
                                    ("F", "fmod", "y", 1.0, 2.0, "no", 1.0, 5, 0)))
    with pytest.raises(m.Refusal, match="no rule"):
        m.read_domains(domains_text(("T", "tan", "x", -1.0, 1.0, PM0, 0.25, 5, 0)))


# --------------------------------------------------------------------------------------------------------------------
# A stated special selection: accepted only as the rule's own, up to exactly tied inputs
# --------------------------------------------------------------------------------------------------------------------


def rule_of_three() -> "m.Special":
    # Candidates (x, k): ±1 with k ±1 and ±2 with k ±2 share k/x = 1 (one exact-tie group); 3 with k 5 is another.
    found = {1.0: 1, -1.0: -1, 2.0: 2, -2.0: -2, 3.0: 5}
    order = {Fraction(1): 0, Fraction(5, 3): 1}
    ranked = ((1, 1.0, 1, "t"), (2, -1.0, -1, "t"), (3, 2.0, 2, "t"))  # the tie clause: the smaller |x|, then +x
    return m.Special(5, ranked, order, {m.bits(x): k for x, k in found.items()})


def stated(*picks: tuple, multiples: int = 5) -> "m.StatedSpecial":
    return m.StatedSpecial(multiples, tuple((r, x, k, "s") for r, x, k in picks))


T = table("S", "sin", op("x", -8.0, 8.0, PM0, 1.0))


def test_a_stated_selection_equal_to_the_rule_is_taken_as_it_stands() -> None:
    chosen, differences, problems = m.reconcile(T, rule_of_three(), stated((1, 1.0, 1), (2, -1.0, -1), (3, 2.0, 2)))
    assert problems == [] and differences == {"ranks_ordered_otherwise": 0, "stated_only": [], "tie_clause_only": []}
    assert [x for _, x, _, _ in chosen.ranked] == [1.0, -1.0, 2.0]


def test_a_stated_selection_that_keeps_other_members_of_a_tied_group_is_taken_and_recorded() -> None:
    chosen, differences, problems = m.reconcile(T, rule_of_three(), stated((1, 2.0, 2), (2, -2.0, -2), (3, 1.0, 1)))
    assert problems == []
    assert [x for _, x, _, _ in chosen.ranked] == [2.0, -2.0, 1.0], "the stated inputs and ranks, as stated"
    assert differences == {"ranks_ordered_otherwise": 3, "stated_only": [{"x": m.bits(-2.0), "k": -2}],
                           "tie_clause_only": [{"x": m.bits(-1.0), "k": -1}]}


@pytest.mark.parametrize("picks, multiples, why", [
    (((1, 1.0, 1), (2, -1.0, -1), (3, 3.0, 5)), 5, "up to the order of exactly tied"),
    (((1, 1.0, 1), (2, -1.0, -1), (3, 2.0, 4)), 5, "not the nearest binary64"),
    (((1, 1.0, 1), (2, -1.0, -1), (3, 2.0, 2)), 4, "multiples"),
    (((1, 1.0, 1), (2, -1.0, -1), (4, 2.0, 2)), 5, "ranks"),
    (((1, 1.0, 1), (2, 1.0, 1), (3, 2.0, 2)), 5, "twice"),
])
def test_a_stated_selection_that_is_not_the_rule_up_to_ties_is_refused(picks: tuple, multiples: int, why: str) -> None:
    _, _, problems = m.reconcile(T, rule_of_three(), stated(*picks, multiples=multiples))
    assert any(why in p for p in problems), problems


def test_a_stated_selection_out_of_key_order_is_refused() -> None:
    rule = m.Special(3, ((1, 1.0, 1, "t"), (2, -1.0, -1, "t"), (3, 3.0, 5, "t")),
                     {Fraction(1): 0, Fraction(5, 3): 1}, {m.bits(1.0): 1, m.bits(-1.0): -1, m.bits(3.0): 5})
    _, _, problems = m.reconcile(T, rule, stated((1, 3.0, 5), (2, 1.0, 1), (3, -1.0, -1), multiples=3))
    assert any("key order" in p for p in problems), problems


def test_no_stated_selection_for_a_rule_that_chooses_some_is_refused() -> None:
    assert m.reconcile(T, rule_of_three(), None)[2]
    assert m.reconcile(T, m.Special(0, (), {}, {}), None)[2] == []


# --------------------------------------------------------------------------------------------------------------------
# Printed values
# --------------------------------------------------------------------------------------------------------------------


def test_two_printed_values_agree_to_fifty_digits_and_no_further() -> None:
    a = "1." + "23456789" * 7 + "123e-07"  # 60 significant digits
    assert len(a.split("e")[0].replace(".", "")) == 60
    def changed(position: int) -> str:  # the significant digit at `position`, counted from 1
        i = position if position > 1 else 0
        return a[:i] + ("0" if a[i] != "0" else "1") + a[i + 1:]
    assert m.digits_agree(a, changed(60)) and m.digits_agree(a, changed(52))
    assert not m.digits_agree(a, changed(50)) and not m.digits_agree(a, changed(49))
    assert m.digits_agree("0.000e+00", "-0.0") and not m.digits_agree("0.0", "1e-300")


# --------------------------------------------------------------------------------------------------------------------
# The oracle half
# --------------------------------------------------------------------------------------------------------------------


@pytest.fixture(scope="module")
def libs() -> tuple:
    gmpy2 = pytest.importorskip("gmpy2")
    pytest.importorskip("mpmath")
    return gmpy2, m.load_mpmath()


def test_the_cross_check_runs_on_its_own_integers(libs: tuple) -> None:
    _, mpmath = libs
    assert mpmath.libmp.BACKEND == "python"


@pytest.mark.parametrize("function, inputs, rn", [
    ("sin", (0.0,), 0.0), ("sin", (-0.0,), -0.0), ("asin", (-0.0,), -0.0), ("cos", (0.0,), 1.0),
    ("atan2", (0.0, 0.0), 0.0), ("atan2", (-0.0, 0.0), -0.0), ("atan2", (0.0, -0.0), math.pi),
    ("atan2", (-0.0, -0.0), -math.pi), ("atan2", (-0.0, -2.0), -math.pi), ("atan2", (3.0, -0.0), math.pi / 2),
    ("atan2", (-3.0, 0.0), -math.pi / 2), ("hypot", (-0.0, -0.0), 0.0), ("hypot", (3.0, -4.0), 5.0),
    ("fmod", (-720.0, 360.0), -0.0), ("fmod", (720.0, 360.0), 0.0), ("fmod", (-5.0, 3.0), -2.0),
])
def test_special_values_by_both_libraries(libs: tuple, function: str, inputs: tuple, rn: float) -> None:
    gmpy2, mpmath = libs
    digits, narrow = m.mpfr_values(function, inputs, gmpy2)
    assert m.bits(narrow[0]) == m.bits(rn)
    other_digits, other_narrow = m.mpmath_values(function, inputs, mpmath)
    assert m.bits(other_narrow[0]) == m.bits(rn)
    assert m.digits_agree(digits[0], other_digits[0])


def test_fmod_is_exact_in_both(libs: tuple) -> None:
    gmpy2, mpmath = libs
    for x, y in ((11308120305.20116, 1296000.0), (-7827409926.895099, 1296000.0), (9.42477796076938, 2 * math.pi),
                 (-359.9999649487921, 360.0), (1.1102230246251565e-16, 360.0)):
        exact = math.fmod(x, y)  # exact in C, as the standard requires
        assert m.bits(m.mpfr_values("fmod", (x, y), gmpy2)[1][0]) == m.bits(exact)
        assert m.bits(m.mpmath_values("fmod", (x, y), mpmath)[1][0]) == m.bits(exact)


def test_the_cross_check_refuses_a_value_wrong_at_the_fiftieth_digit_or_one_bit(libs: tuple) -> None:
    gmpy2, mpmath = libs
    digits, narrow = m.mpfr_values("sin", (0.75,), gmpy2)
    m.cross_check("sin", (0.75,), digits, narrow, mpmath)
    text = digits[0]
    wrong = text[:50] + ("0" if text[50] != "0" else "1") + text[51:]  # the 50th significant digit
    with pytest.raises(m.Refusal, match="mpmath"):
        m.cross_check("sin", (0.75,), [wrong], narrow, mpmath)
    with pytest.raises(m.Refusal, match="binary64"):
        m.cross_check("sin", (0.75,), digits, [math.nextafter(narrow[0], 1.0)], mpmath)


def test_mpmath_negative_values_keep_their_sign(libs: tuple) -> None:
    _, mpmath = libs
    assert m.mpf_to_binary64(mpmath.mpf(-1.5), mpmath) == -1.5
    assert m.bits(m.mpmath_values("sin", (-0.75,), mpmath)[1][0]).startswith("0xb")


def test_the_special_selection_orders_exact_ties_by_the_tie_clause(libs: tuple) -> None:
    # In [-8, 8]: k = ±1..±5. Each nearest double to k·π/2 is exactly k times the one nearest π/2 (2x and 4x by
    # scaling; 3x and 5x because x1's mantissa ends in three zero bits, and each product is still the nearest), so
    # k/x is one rational and the ten keys are exactly equal: the tie clause alone orders them, by |x|, then +x.
    gmpy2, mpmath = libs
    o = op("x", -8.0, 8.0, PM0, 1.0)
    rule, other = m.select_special_mpfr(o, gmpy2), m.select_special_mpmath(o, mpmath)
    assert rule.multiples == 10 and len(rule.ranked) == 10
    assert [(x, k) for _, x, k, _ in rule.ranked] == [(x, k) for _, x, k, _ in other.ranked]
    x1 = rule.ranked[0][1]
    assert len(rule.order) == 1, "one exact-tie group"
    assert [(x, k) for _, x, k, _ in rule.ranked] == [(s * k * x1, s * k) for k in range(1, 6) for s in (1, -1)]


def special_text(domain: str, function: str, multiples: int, picks: list[tuple[int, float, int]]) -> str:
    lines = ["# a comment", "\t".join(m.SPECIAL_COLUMNS)]
    for r, x, k in picks:
        lines.append("\t".join([domain, function, str(multiples), str(r), x.hex(), repr(x), str(k), "1e-20"]))
    return "\n".join(lines) + "\n"


def stated_files(tmp_path: Path, gmpy2: object, *, swap_tie: bool, a_grid: int = 33) -> tuple:
    s_op = op("x", -8.0, 8.0, PM0, 2.0**-4)
    two = (op("y", -1.0, 1.0, PM0, 0.25), op("x", 0.5, 2.0, "no", 0.5))
    two_grid = len(m.sample_grid(table("D", "atan2", *two)).entries)  # the plumbing is tested here, not this count
    hi = math.nextafter(2 * math.pi, 0.0) + math.pi
    # C: e = -4..2 a side, 7·32·2 + 2 + 2 = 452 grid inputs; ten multiples of pi/2, each with two neighbours.
    domains = domains_text(("A", "sin_cos", "x", 0.25, 0.5, "no", 0.25, a_grid, 0),
                           ("B", "fmod", "x", math.pi, hi, "no", math.pi, 56, 0),
                           ("B", "fmod", "y", 2 * math.pi, 2 * math.pi, "no", 2 * math.pi, 56, 0),
                           ("C", "sin", "x", -8.0, 8.0, PM0, 2.0**-4, 452, 30),
                           ("D", "atan2", "y", -1.0, 1.0, PM0, 0.25, two_grid, 0),
                           ("D", "atan2", "x", 0.5, 2.0, "no", 0.5, two_grid, 0))
    rule = m.select_special_mpfr(s_op, gmpy2)
    picks = [(r, x, k) for r, x, k, _ in rule.ranked]
    if swap_tie:  # list the tied group's 2x before x: the same set, two ranks ordered otherwise
        i = [k for _, _, k in picks].index(1)
        picks[i], picks[i + 2] = (picks[i][0], picks[i + 2][1], picks[i + 2][2]), (picks[i + 2][0], picks[i][1], picks[i][2])
    d, s = tmp_path / "domains.tsv", tmp_path / "special.tsv"
    d.write_text(domains, encoding="utf-8")
    s.write_text(special_text("C", "sin", rule.multiples, picks), encoding="utf-8")
    return d, s


def run_emit(d: Path, s: Path, out: Path, **kw: object) -> dict:
    digests = {"domains": m.sha256_bytes(d.read_bytes()), "special": m.sha256_bytes(s.read_bytes())}
    tables = m.read_domains(m.read_pinned(d, digests["domains"]))
    special = m.read_special(m.read_pinned(s, digests["special"]))
    return m.emit(tables, special, digests, Generator(repo="r", script="generators/math_reference_tables.py",
                                                      commit="c" * 40, dirty=False),
                  out, generated="2026-01-01", host={"python": "3"}, say=lambda _: None, **kw)


def test_end_to_end_twice_identical_and_verified_from_the_bytes(libs: tuple, tmp_path: Path) -> None:
    gmpy2, _ = libs
    d, s = stated_files(tmp_path, gmpy2, swap_tie=True)
    first, second = run_emit(d, s, tmp_path / "first"), run_emit(d, s, tmp_path / "second")
    assert first == second and sorted(first) == ["a-sin_cos.jsonl", "b-fmod.jsonl", "c-sin.jsonl", "d-atan2.jsonl"]
    assert m.verify(tmp_path / "first", say=lambda _: None) == 33 + 56 + 482 + sum(
        1 for _ in (tmp_path / "first" / "d-atan2.jsonl").open()) - 1
    lines = (tmp_path / "first" / "c-sin.jsonl").read_text().splitlines()
    header, rows = json.loads(lines[0]), [json.loads(line) for line in lines[1:]]
    assert header["generator"] == {"repository": "r", "script": "generators/math_reference_tables.py", "commit": "c" * 40}
    assert header["oracle"]["library"] == "gmpy2" and header["oracle"]["cross_check"]["integers"] == "python"
    special = header["request"]["sampling"]["special"]
    assert special["multiples_in_domain"] == 10
    assert special["differs_from_the_tie_clause"]["ranks_ordered_otherwise"] == 2
    assert header["request"]["counts"] == {"grid": 452, "special": 30, "both": 0, "rows": 482}
    assert all(set(row) >= {"function", "domain", "inputs", "value_digits", "value_rn_bits", "points"} for row in rows)
    near = [row for row in rows if m.SPECIAL in row["points"]]
    assert len(near) == 10 and all(row["k_pi_over_2"]["position"] == "nearest" for row in near)
    eps = json.loads((tmp_path / "first" / "a-sin_cos.jsonl").read_text().splitlines()[1])
    assert len(eps["value_digits"]) == 2 and len(eps["value_rn_bits"]) == 2
    # Every key and filename is plain; one changed byte is caught.
    path = tmp_path / "first" / "b-fmod.jsonl"
    path.write_bytes(path.read_bytes().replace(b'"end"', b'"edn"', 1))
    with pytest.raises(m.Refusal, match="SHA256SUMS"):
        m.verify(tmp_path / "first", say=lambda _: None)


def test_a_count_not_the_stated_one_writes_nothing(libs: tuple, tmp_path: Path) -> None:
    gmpy2, _ = libs
    d, s = stated_files(tmp_path, gmpy2, swap_tie=False, a_grid=34)
    with pytest.raises(m.Refusal, match="A sin_cos: grid 33 inputs; stated 34"):
        run_emit(d, s, tmp_path / "out")
    assert not (tmp_path / "out").exists()


def test_a_size_above_the_limit_writes_nothing(libs: tuple, tmp_path: Path) -> None:
    gmpy2, _ = libs
    d, s = stated_files(tmp_path, gmpy2, swap_tie=False)
    with pytest.raises(m.Refusal, match="above the limit"):
        run_emit(d, s, tmp_path / "out", max_bytes=1000)
    assert not (tmp_path / "out").exists()


def test_an_emission_never_writes_into_a_directory_that_holds_files(libs: tuple, tmp_path: Path) -> None:
    gmpy2, _ = libs
    d, s = stated_files(tmp_path, gmpy2, swap_tie=False)
    (tmp_path / "out").mkdir()
    (tmp_path / "out" / "keep").write_text("x")
    with pytest.raises(m.Refusal, match="not empty"):
        run_emit(d, s, tmp_path / "out")


def test_a_row_the_cross_check_disagrees_with_writes_nothing(libs: tuple, tmp_path: Path,
                                                             monkeypatch: pytest.MonkeyPatch) -> None:
    gmpy2, _ = libs
    d, s = stated_files(tmp_path, gmpy2, swap_tie=False)
    honest = m.mpmath_values

    def one_wrong(function: str, inputs: tuple, mpmath: object) -> tuple:
        digits, narrow = honest(function, inputs, mpmath)
        if function == "hypot" or (function == "fmod" and inputs[0] == 2 * math.pi):
            narrow = [math.nextafter(narrow[0], math.inf)]
        return digits, narrow

    monkeypatch.setattr(m, "mpmath_values", one_wrong)
    with pytest.raises(m.Refusal, match="cross-check: fmod"):
        run_emit(d, s, tmp_path / "out")
    assert not (tmp_path / "out").exists()
