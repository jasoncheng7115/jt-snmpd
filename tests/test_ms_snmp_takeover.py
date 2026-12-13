"""Taking over the built-in Windows SNMP Service, and giving it back.

**How this was found**

The question was simply "the installer detects the built-in SNMP service and
disables it, right?". It does. Checking the code to be sure turned up something
else: **the upgrade path destroyed the restore record**.

The configure step (then `msi-configure.ps1`, now
`deploy/installcfg.py`) re-read the built-in service's current state on every run and
overwrote `state\\ms-snmp-restore.json` unconditionally. On a first install that
reads the true original state, say Automatic and Running, and all is well. **On
an upgrade the built-in service has already been disabled by the previous
install**, so the re-read returns Disabled and Stopped, and that is what gets
written back as the thing to restore.

The uninstall side restores only when the recorded original start type is not
`Disabled`. It now is, the condition is false, and **the built-in service never
comes back**.

So install-then-remove restores correctly and install-then-upgrade-then-remove
does not. The only difference is an upgrade in the middle, which is the ordinary
operation for this product. The first lifecycle test missed it because its
removal stage checked our own service, directories and firewall rules, and never
checked what had been handed back.

What has to be recorded is the state **before we first touched it**, so an
existing record always wins.
"""

from __future__ import annotations

import json
from pathlib import Path

from installcfg_fake import FakeWindows, installcfg, run_configure, run_unconfigure

PKG = Path(__file__).resolve().parent.parent / "packaging"
NETS = "--management-networks=10.0.0.0/24"


def _running_builtin(**kw):
    return FakeWindows(ms_snmp={"status": "Running", "start_type": "Automatic", "pid": 900},
                       ms_cfg={"communities": {"lab-ro": 4}}, **kw)


def _record(paths) -> dict:
    return json.loads(Path(paths.restore).read_text(encoding="utf-8"))


# --- detection and disabling ------------------------------------------------

def test_detects_builtin_snmp_and_records_original_state(tmp_path):
    win = _running_builtin()
    rc, paths, log = run_configure(tmp_path, win, NETS)
    assert rc == 0
    assert "built-in SNMP Service detected: Running / Automatic" in log.lines
    assert _record(paths)["ms_snmp"] == {"service_existed": True,
                                         "original_start_type": "Automatic",
                                         "original_status": "Running",
                                         "disabled_by_us": True}


def test_disables_rather_than_removes(tmp_path):
    """Disabled, not removed. Removal is irreversible, and all we want is UDP/161."""
    win = _running_builtin()
    run_configure(tmp_path, win, NETS)
    assert ("delete_service", "SNMP") not in win.calls
    assert ("stop_service", "SNMP") in win.calls
    assert ("set_start_type", "SNMP", "Disabled") in win.calls
    assert win.services["SNMP"] == {"status": "Stopped", "start_type": "Disabled", "pid": 900}


def test_disable_result_is_verified(tmp_path):
    """Group policy or third-party management can block the disable. If it does
    not actually stop, the built-in service still holds UDP/161, our bind fails,
    and all anyone sees is a health check timing out for no stated reason."""
    win = _running_builtin(disable_blocked=True)
    rc, _, log = run_configure(tmp_path, win, NETS)
    assert rc == 1, "a failed disable has to fail the install rather than continue"
    assert any(l.startswith("FAIL could not disable the built-in SNMP Service; "
                            "it is currently Running / Automatic") for l in log.lines)
    assert not [c for c in win.calls if c[0] == "install_service"]


def test_keepmssnmp_escape_hatch_exists(tmp_path):
    """In some environments the built-in service carries ExtensionAgents and
    cannot be stopped. There has to be a way out, but an explicit one: a property
    the operator passes, never the default."""
    win = _running_builtin()
    rc, paths, _ = run_configure(tmp_path, win, NETS, "--keep-ms-snmp=1")
    assert rc == 0
    assert win.services["SNMP"]["start_type"] == "Automatic"
    assert _record(paths)["ms_snmp"]["disabled_by_us"] is False
    wxs = (PKG / "wix" / "jt-snmpd.wxs").read_text(encoding="utf-8-sig")
    assert "KEEPMSSNMP" in wxs, "the wxs defines no KEEPMSSNMP property, so the way out does not exist"


# --- an upgrade must not destroy the restore record (the point of this file) -

def test_existing_restore_record_takes_precedence(tmp_path):
    """The central assertion: install, then upgrade, then the record still says
    what the machine looked like before the first install."""
    win = _running_builtin()
    assert run_configure(tmp_path, win, NETS)[0] == 0
    assert win.services["SNMP"]["start_type"] == "Disabled"     # the state an upgrade sees
    rc, paths, log = run_configure(tmp_path, win, NETS)          # the upgrade
    assert rc == 0
    assert _record(paths)["ms_snmp"]["original_start_type"] == "Automatic"
    assert _record(paths)["ms_snmp"]["original_status"] == "Running"
    assert any(l.startswith("reusing the existing restore record") for l in log.lines)


def test_install_upgrade_uninstall_gives_the_builtin_service_back(tmp_path):
    """The whole path the bug lived on, end to end."""
    win = _running_builtin()
    run_configure(tmp_path, win, NETS)
    run_configure(tmp_path, win, NETS)
    run_unconfigure(tmp_path, win)
    assert win.services["SNMP"]["start_type"] == "Automatic"
    assert win.services["SNMP"]["status"] == "Running"


def test_a_record_written_by_powershell_is_still_honoured(tmp_path):
    """Machines upgrading from 1.1.3 carry a record written by Set-Content
    -Encoding UTF8, which puts a BOM in front of it."""
    state = tmp_path / "ProgramData" / "jt-snmpd" / "state"
    state.mkdir(parents=True)
    (state / "ms-snmp-restore.json").write_bytes(b"\xef\xbb\xbf" + json.dumps(
        {"schema_version": 1, "ms_snmp": {"service_existed": True,
         "original_start_type": "Manual", "original_status": "Stopped",
         "disabled_by_us": True}}).encode())
    win = FakeWindows(ms_snmp={"status": "Stopped", "start_type": "Disabled", "pid": 0})
    run_unconfigure(tmp_path, win)
    assert win.services["SNMP"]["start_type"] == "Manual"
    assert ("start_service", "SNMP") not in win.calls, "it was not running before"


def test_uninstall_restores_original_start_type(tmp_path):
    win = _running_builtin()
    run_configure(tmp_path, win, NETS)
    _, _, log = run_unconfigure(tmp_path, win)
    assert ("set_start_type", "SNMP", "Automatic") in win.calls
    assert ("start_service", "SNMP") in win.calls, "it was running before"
    assert "built-in Windows SNMP Service restored to Automatic" in log.lines


# --- the restore decision on its own ----------------------------------------

def _would_restore(record: dict) -> bool:
    return installcfg.restore_action(record) is not None


def test_first_install_record_restores():
    assert installcfg.restore_action({"ms_snmp": {
        "service_existed": True, "original_start_type": "Automatic",
        "original_status": "Running", "disabled_by_us": True}}) == ("Automatic", True)


def test_restore_is_skipped_when_original_was_already_disabled():
    """A machine that was already Disabled must not be helpfully enabled on
    removal. This is also the shape the bug left behind: once an upgrade
    overwrote Automatic with Disabled, the condition could never be true."""
    assert not _would_restore({"ms_snmp": {
        "service_existed": True, "original_start_type": "Disabled",
        "original_status": "Stopped", "disabled_by_us": True}})


def test_machine_without_builtin_snmp_restores_nothing():
    assert not _would_restore({"ms_snmp": {
        "service_existed": False, "original_start_type": None,
        "original_status": None, "disabled_by_us": False}})


def test_keepmssnmp_install_restores_nothing():
    assert not _would_restore({"ms_snmp": {
        "service_existed": True, "original_start_type": "Automatic",
        "original_status": "Running", "disabled_by_us": False}})


def test_a_missing_or_empty_record_restores_nothing():
    assert not _would_restore(None)
    assert not _would_restore({})


# --- the security rules outrank faithful migration --------------------------

def test_writable_communities_are_downgraded_not_copied(tmp_path):
    win = FakeWindows(ms_snmp={"status": "Running", "start_type": "Automatic", "pid": 9},
                      ms_cfg={"communities": {"rw-one": 8},
                              "trap_destinations": ["public -> 10.0.0.9"],
                              "extension_agents": ["W3SVC"]})
    rc, paths, log = run_configure(tmp_path, win, NETS)
    assert rc == 0
    assert "[!] community was writable (access=8); downgraded to read-only" in log.lines
    rec = _record(paths)
    assert rec["not_imported"]["trap_destinations"] == ["public -> 10.0.0.9"]
    assert rec["not_imported"]["extension_agents"] == ["W3SVC"]
    # The agent is read-only whatever the community's access was; there is no
    # write path to grant.
    cfg = json.loads(Path(paths.config).read_text(encoding="utf-8"))
    assert set(cfg) >= {"community", "allowed_networks"} and "access" not in cfg


def test_the_restore_record_masks_the_communities(tmp_path):
    win = _running_builtin()
    _, paths, _ = run_configure(tmp_path, win, NETS)
    assert _record(paths)["imported"]["communities"] == ["lab-***"]
    assert "lab-ro" not in Path(paths.restore).read_text(encoding="utf-8")


def test_notify_only_communities_are_not_imported(tmp_path):
    win = FakeWindows(ms_snmp={"status": "Running", "start_type": "Automatic", "pid": 9},
                      ms_cfg={"communities": {"trap-only": 2}})
    rc, _, log = run_configure(tmp_path, win, NETS)
    assert rc == 1, "no read-only community, none passed: the install has to stop"
    assert "community access=2 (NONE/NOTIFY); not imported" in log.lines
