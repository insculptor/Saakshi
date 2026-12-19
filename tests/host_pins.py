"""Pins of a whole output that hold on one host only: one value per measured host, and no other host accepted.

The digests of a reading's every bit are compared on the host they were recorded on. Each measured host has its own
value, beside the others and never instead of them. ⛔ A host with no value **fails**; it is never skipped, and never
compared with another host's value.

⭐ The key is the system and the machine. On Linux x86_64, CPython 3.12.11 and 3.12.13 gave the same bits for every
pin here, so the interpreter's patch version is not in it. The compiler was not varied. A build that moves a bit on a
known host still turns its pin red, because the digest is compared whatever built the library.
"""

from __future__ import annotations

import platform
from collections.abc import Mapping
from typing import TypeVar

T = TypeVar("T")
Host = tuple[str, str]

#: macOS on arm64: CPython 3.12.11, the library 2.10.03 through its binding 2.10.3.2.
MACOS_ARM64: Host = ("Darwin", "arm64")
#: Linux on x86_64: CPython 3.12.13 (and 3.12.11, the same bits), the same library and binding built from source by
#: GCC 11.4.0.
LINUX_X86_64: Host = ("Linux", "x86_64")


def this_host() -> Host:
    return platform.system(), platform.machine()


def host_pin(pins: Mapping[Host, T], host: Host | None = None) -> T:
    """The pin recorded on this host. ⛔ An unmeasured host is a failure that names itself, never a skip."""
    host = this_host() if host is None else host
    if host not in pins:
        known = ", ".join("/".join(h) for h in sorted(pins))
        raise AssertionError(f"⛔ no pin was recorded on {'/'.join(host)} (recorded: {known}): measure this host and "
                             f"add its value beside the others; never skip, and never borrow another host's")
    return pins[host]
