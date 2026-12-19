"""The host-bound pins: each measured host has its own value, and a host nobody measured fails and is not skipped."""

from __future__ import annotations

import importlib
import platform
import re

import pytest

from host_pins import LINUX_X86_64, MACOS_ARM64, host_pin

#: Every host-bound pin in the suite, by the module that holds it.
PINS = {
    "test_mean_node_modes": ("REPRODUCTION_DIGEST", "READINGS_DIGEST"),
    "test_mean_node_section": ("ROWS_DIGEST", "TWINS_DIGEST", "WITNESS_DIGEST"),
    "test_nutation_obliquity_grid": ("READINGS_DIGEST",),
    "test_nutation_obliquity_modes": ("READINGS_DIGEST",),
    "test_nutation_obliquity_section": ("ROWS_DIGEST", "TWINS_DIGEST", "WITNESS_DIGEST"),
}
EACH = [(module, name) for module, names in PINS.items() for name in names]


@pytest.mark.parametrize("host", [MACOS_ARM64, LINUX_X86_64])
def test_a_measured_host_reads_its_own_value(monkeypatch, host):
    monkeypatch.setattr(platform, "system", lambda: host[0])
    monkeypatch.setattr(platform, "machine", lambda: host[1])
    assert host_pin({MACOS_ARM64: "mac", LINUX_X86_64: "linux"}) == {MACOS_ARM64: "mac", LINUX_X86_64: "linux"}[host]


@pytest.mark.parametrize("host", [("Linux", "aarch64"), ("Darwin", "x86_64"), ("Windows", "AMD64"), ("", "")])
@pytest.mark.parametrize("module, name", EACH)
def test_an_unmeasured_host_fails_and_is_never_skipped(monkeypatch, module, name, host):
    """⛔ A skip raises an exception of its own, which is not an AssertionError, so a skip here is a red test. Two of
    the planted hosts share a system or a machine with a measured one, so a match on either alone is red too."""
    monkeypatch.setattr(platform, "system", lambda: host[0])
    monkeypatch.setattr(platform, "machine", lambda: host[1])
    pins = getattr(importlib.import_module(module), name)
    try:
        host_pin(pins)
    except AssertionError as failure:
        assert "/".join(host) in str(failure) and "never skip" in str(failure)
    except BaseException as other:  # pytest's skip is a BaseException: caught, so it cannot pass as one
        pytest.fail(f"an unmeasured host raised {type(other).__name__}, not a failure")
    else:
        pytest.fail("an unmeasured host was given a pin")


@pytest.mark.parametrize("module, name", EACH)
def test_every_host_bound_pin_names_both_measured_hosts(module, name):
    pins = getattr(importlib.import_module(module), name)
    assert set(pins) == {MACOS_ARM64, LINUX_X86_64}
    assert all(re.fullmatch(r"[0-9a-f]{64}", value) for value in pins.values())
