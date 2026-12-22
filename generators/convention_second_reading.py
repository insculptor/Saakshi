"""The second program of the convention readings: one sidereal mode, a few instants, one process, code of its own.

``convention_sections.py`` starts this file once for each mode, as a fresh ``-I`` interpreter, and puts what it prints
into its control record under ``program`` = ``second``. ⛔ It imports nothing of that file and nothing of this
repository: the numbers of the modes, the call form, the row's identity and its key are written here a second time, so
that a mistake in one of the two is not a mistake in both.

What it does, in order: close; the path of an empty directory; the mode; then the ayanamsha at each instant, taken as
terrestrial time, asked without nutation from the analytical ephemeris. It prints one JSON object: the calls, each
written down where it was made, with what came back.

⛔ **Recorder, never explainer.** No band and no verdict.

Usage: python -I generators/convention_second_reading.py MODE EMPTY_DIRECTORY JD_BITS [JD_BITS ...]
"""

import hashlib
import json
import os
import struct
import sys

#: The library's number for each mode, typed here from the binding's list of names, ⛔ not taken from the first program.
NUMBER = {
    "fagan_bradley": 0, "lahiri": 1, "raman": 3, "ushashashi": 4, "krishnamurti": 5, "djwhal_khul": 6,
    "aldebaran_15tau": 14, "hipparchos": 15, "sassanian": 16, "galcent_0sag": 17, "suryasiddhanta": 21,
    "aryabhata": 23, "true_citra": 27, "true_revati": 28, "true_pushya": 29, "galcent_gil_brand": 30,
    "true_mula": 35, "krishnamurti_vp291": 45, "lahiri_icrc": 46,
}
#: The analytical ephemeris (4), no nutation (64).
WORD = 4 + 64
BINDING = "2.10.3.2"


def key_of(mode: str, pattern: str, library: str) -> str:
    """The first 16 digits of the SHA-256 of the row's identity line; the configuration's own digest is in it."""
    states = {"leap_second_table": "reset", "sidereal_mode": f"declared|value|{NUMBER[mode]}",
              "tidal_acceleration": "reset", "user_defined_delta_t": "reset"}
    text = ("configuration|1\nentry_point|get_ayanamsa_ex\nrequested|moshier\n" + f"word|{WORD}\n"
            + f"library|{library}|pyswisseph|{BINDING}\npath|explicit\n"
            + "".join(f"state|{name}|{states[name]}\n" for name in sorted(states)))
    configuration = hashlib.sha256(text.encode()).hexdigest()
    line = f"ayanamsha_convention|{mode}|{pattern}|-|tt|mean|{configuration}|{library}"
    return hashlib.sha256(line.encode()).hexdigest()[:16]


def main(argv: list) -> int:
    fresh = "swisseph" not in sys.modules
    import swisseph

    mode, empty, patterns = argv[0], argv[1], argv[2:]
    if os.listdir(empty):
        raise SystemExit("the directory is not empty")
    calls: list = []
    swisseph.close()
    calls.append(["close"])
    swisseph.set_ephe_path(empty)
    calls.append(["set_ephe_path", "empty"])
    swisseph.set_sid_mode(NUMBER[mode])
    calls.append(["set_sid_mode", NUMBER[mode]])
    for pattern in patterns:
        instant = struct.unpack(">d", bytes.fromhex(pattern))[0]
        word, value = swisseph.get_ayanamsa_ex(instant, WORD)
        calls.append(["get_ayanamsa_ex", struct.pack(">d", instant).hex(), WORD,
                      {"c": "K7d", "f": "absent", "row": key_of(mode, pattern, swisseph.version), "ret": word,
                       "out": struct.pack(">d", value).hex()}])
    json.dump({"fresh_interpreter": fresh, "nonce": os.urandom(16).hex(), "library": swisseph.version, "calls": calls},
              sys.stdout)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
