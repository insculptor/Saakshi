"""A stencil's step for each body, as a command line names them.

``10=13,301=8`` reads: the Sun's step is 2^-13 of a day, the Moon's 2^-8. The bodies keep the order they are named in.
"""

from __future__ import annotations

import re
from typing import Collection


class StepError(ValueError):
    """A list of steps that is not one."""


def parse(text: str, *, allowed: Collection[int]) -> dict[int, int]:
    """NAIF code to exponent n (the step is 2^-n of a day), in the order named. ⛔ Refused: another form, a body named
    twice, an exponent that is not one of ``allowed``."""
    out: dict[int, int] = {}
    for part in text.split(","):
        found = re.fullmatch(r"([1-9][0-9]*)=([1-9][0-9]*)", part)
        if found is None:
            raise StepError(f"--steps: {part!r} is not <body>=<exponent>")
        body, exponent = int(found[1]), int(found[2])
        if body in out:
            raise StepError(f"--steps: the body {body} is named twice")
        if exponent not in allowed:
            raise StepError(f"--steps: 2^-{exponent} is not a step taken here: {sorted(allowed)}")
        out[body] = exponent
    return out
