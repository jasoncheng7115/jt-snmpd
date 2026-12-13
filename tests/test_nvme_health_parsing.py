"""Reading the NVMe SMART / Health log, against a real drive's bytes.

**How this was found**

A Dell Latitude 7330 showed no temperature sensor in LibreNMS. The laptop has
no ACPI thermal zone (Windows itself reports MSAcpi_ThermalZoneTemperature as
not supported), but its WD SN740 NVMe reported 37 °C to Windows, and the agent
already read the drive's health log -- the "Endurance Used" sensor came from it.

Decoding the SMART payload the agent served showed power-on hours of
31027423531979465818112, which is 1682 × 2**64. ProtocolDataOffset counts from
the start of STORAGE_PROTOCOL_SPECIFIC_DATA, and the code counted it from the
start of the buffer, 8 bytes earlier. Every field was read 8 bytes early: the
composite temperature came out as 0 and was dropped as "not reported", and
Percentage Used read 0 on a drive at 10 %. Unsafe shutdowns and media errors
were also each read one 16-byte field late, by the specification's own table.

It survived because every machine with real sensors until then had a SATA disk,
which takes the ATA SMART path. The fixture below is that drive's log page as
Windows returned it; it holds counters only, no serial number.
"""
from __future__ import annotations

import random
import struct
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "deploy"))

import diskhealth  # noqa: E402

SN740 = bytes.fromhex((ROOT / "docs" / "fixtures" / "nvme-health-log-wd-sn740.hex")
                      .read_text(encoding="ascii").strip())
PSD_SIZE = diskhealth._PSD.size     # 40, as on Windows


def _descriptor(log: bytes, offset: int = PSD_SIZE, length: int = 512) -> bytes:
    """A STORAGE_PROTOCOL_DATA_DESCRIPTOR laid out the way Windows returns it:
    Version and Size, then STORAGE_PROTOCOL_SPECIFIC_DATA, whose
    ProtocolDataOffset counts from its own start."""
    psd = struct.pack("<iIIIIIIIII", 3, 2, 2, 0, offset, length, 0, 0, 0, 0)
    assert len(psd) == PSD_SIZE
    head = struct.pack("<II", 56, 56) + psd
    return head + b"\x00" * (8 + offset - len(head)) + log


def test_the_fixture_is_one_log_page():
    assert len(SN740) == 512


def test_the_real_drive_parses_to_what_windows_reported():
    """Windows' own Get-StorageReliabilityCounter said 36-37 °C on that drive."""
    h = diskhealth.parse_nvme_health_log(SN740)
    assert h["temp_c"] == 37 and h["temp_source"] == "nvme"
    assert h["percentage_used"] == 10
    assert h["avail_spare_pct"] == 100
    assert h["available_spare_threshold_pct"] == 50
    assert h["power_on_hours"] == 1682
    assert h["unsafe_shutdowns"] == 60
    assert h["media_errors"] == 0
    assert h["error_log_entries"] == 1
    assert "critical_warning" not in h


def test_the_offset_counts_from_protocol_specific_data():
    """The bug itself: the same buffer, read from where the old code read it,
    loses the temperature."""
    buf = _descriptor(SN740)
    assert diskhealth.nvme_log_from_descriptor(buf) == SN740
    off = PSD_SIZE
    shipped = diskhealth.parse_nvme_health_log(buf[off:off + 512])
    assert "temp_c" not in shipped and shipped["percentage_used"] == 0, (
        "the fixture no longer shows the 1.1.3 failure; check the descriptor layout")


def test_the_agent_reads_the_names_the_parser_writes():
    """available_spare_pct was written and avail_spare_pct was read, so the spare
    sensor never appeared. Every health key the agent asks for has to exist."""
    import re
    agent = (ROOT / "deploy" / "jt_agent.py").read_text(encoding="utf-8")
    smart = (ROOT / "deploy" / "smartjson.py").read_text(encoding="utf-8")
    produced = set(diskhealth.parse_nvme_health_log(SN740)) | {"critical_warning"}
    asked = set(re.findall(r'"(\w+)" in health', agent)) | \
        set(re.findall(r'health\.get\("(\w+)"', agent + smart))
    nvme_keys = {k for k in asked if k in {"percentage_used", "avail_spare_pct",
                                            "available_spare_pct", "critical_warning",
                                            "power_on_hours", "media_errors",
                                            "unsafe_shutdowns"}}
    assert nvme_keys, "found no health keys in the agent; the scan is broken"
    assert nvme_keys <= produced, f"read but never written: {sorted(nvme_keys - produced)}"


@pytest.mark.parametrize("kelvin,expected", [(0, None), (273, None), (274, 1),
                                             (310, 37), (422, 149), (423, None),
                                             (0xFFFF, None)])
def test_temperature_outside_what_a_drive_can_be_is_not_published(kelvin, expected):
    log = bytearray(SN740)
    log[1:3] = kelvin.to_bytes(2, "little")
    assert diskhealth.parse_nvme_health_log(bytes(log)).get("temp_c") == expected


# --- hostile input: offset and length come from the buffer -------------------

@pytest.mark.parametrize("buf", [b"", b"\x00" * 7, _descriptor(SN740)[:47],
                                 _descriptor(SN740)[:-1]])
def test_short_buffers_return_nothing(buf):
    assert diskhealth.nvme_log_from_descriptor(buf) is None


@pytest.mark.parametrize("offset,length", [(0, 512), (8, 512), (PSD_SIZE, 511),
                                           (0xFFFFFFFF, 512), (PSD_SIZE, 0)])
def test_a_driver_that_lies_about_offset_or_length_is_refused(offset, length):
    buf = _descriptor(SN740)
    hdr = struct.pack("<iIIIIIIIII", 3, 2, 2, 0, offset, length, 0, 0, 0, 0)
    bad = buf[:8] + hdr + buf[8 + PSD_SIZE:]
    assert diskhealth.nvme_log_from_descriptor(bad) is None


def test_random_bytes_never_raise():
    rnd = random.Random(1103)
    for _ in range(3000):
        buf = bytes(rnd.getrandbits(8) for _ in range(rnd.choice([0, 20, 48, 300, 560, 700])))
        log = diskhealth.nvme_log_from_descriptor(buf)
        if log is not None:
            assert len(log) == 512
            diskhealth.parse_nvme_health_log(log)
        diskhealth.parse_nvme_health_log(buf)
