"""The second program of the readings beside an edge: one sidereal mode, both forms, a few instants, code of its own.

``knife_edge_ayanamsha.py`` starts this file once for each mode, as a fresh ``-I`` interpreter, and puts what it prints
into its control record under ``program`` = ``second``. ⛔ It imports nothing of that file and nothing of this
repository: the numbers of the modes, the two words, the row's identity and its key are written here a second time, so
that a mistake in one of the two is not a mistake in both.

What it does, in order: close; the path of an empty directory; the mode; then at each instant, taken as terrestrial
time, the ayanamsha without nutation and with it, both from the analytical ephemeris. It prints one JSON object: the
calls, each written down where it was made, with what came back.

⛔ **Recorder, never explainer.** No band and no verdict.

Usage: python -I generators/knife_edge_second_reading.py MODE EMPTY_DIRECTORY JD_BITS [JD_BITS ...]
"""

import hashlib
import json
import os
import struct
import sys

#: The library's number for each mode, typed here from the binding's list of names, ⛔ not taken from the first program.
NUMBER = {"raman": 3, "krishnamurti": 5, "suryasiddhanta": 21, "aryabhata": 23}
#: ``form -> word``: the analytical ephemeris (4), without nutation (64) in the mean form.
WORDS = (("mean", 4 + 64), ("true", 4))
BINDING = "2.10.3.2"


def key_of(mode: str, form: str, word: int, pattern: str, library: str) -> str:
    """The first 16 digits of the SHA-256 of the row's identity line; the configuration's own digest is in it."""
    text = "\n".join(("configuration|1", "entry_point|get_ayanamsa_ex", "requested|moshier", f"word|{word}",
                      f"library|{library}|pyswisseph|{BINDING}", "path|explicit", "state|leap_second_table|reset",
                      f"state|sidereal_mode|declared|value|{NUMBER[mode]}", "state|tidal_acceleration|reset",
                      "state|user_defined_delta_t|reset", ""))
    line = "|".join(("knife_edge_ayanamsha", mode, pattern, "-", "tt", form,
                     hashlib.sha256(text.encode()).hexdigest(), library))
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
        for form, word in WORDS:
            came, value = swisseph.get_ayanamsa_ex(instant, word)
            calls.append(["get_ayanamsa_ex", struct.pack(">d", instant).hex(), word,
                          {"c": "K7d", "f": "absent", "row": key_of(mode, form, word, pattern, swisseph.version),
                           "ret": came, "out": struct.pack(">d", value).hex()}])
    json.dump({"fresh_interpreter": fresh, "nonce": os.urandom(16).hex(), "library": swisseph.version, "calls": calls},
              sys.stdout)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
