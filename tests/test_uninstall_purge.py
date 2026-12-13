"""Uninstall and what PURGE has to leave behind, which is nothing.

**How this was found**

The full lifecycle run -- install, upgrade, remove, reinstall, purge -- failed on
its last step: after `PURGE=1` the data directory was still there, holding
`logs\\msi-configure.log`.

The custom action writes its log **inside the directory it is purging**.
`Remove-Item` did delete the whole thing, and the next two `Log` lines recreated
`logs\\`. The removal was undone by its own closing messages.

**Why ordinary testing misses it**

`Remove-Item` succeeded, the exit code was 0, and the log said the data directory
had been completely removed. From msiexec, from the service state, from the
program directory, everything looked right; only opening the data directory shows
the debris. And the consequence is delayed: the next installation inherits the
old state, which defeats remove-and-reinstall, the first thing a customer tries.

The same few lines had a second problem. `Remove-Item ... -ErrorAction
SilentlyContinue` swallows "the file is locked and cannot be deleted" as well,
and still reports success. Just after the service stops, a DPAPI blob or the log
file may still be held briefly; that is not hypothetical.

This file pins two things: file logging stops before the removal, and the result
is verified afterwards rather than assumed. Since the configure step moved from
PowerShell into `deploy/installcfg.py` it pins them by running the uninstall
against a real temporary directory, rather than by reading the script.
"""

from __future__ import annotations

import os
from pathlib import Path

from installcfg_fake import FakeWindows, installcfg, run_configure, run_unconfigure

PKG = Path(__file__).resolve().parent.parent / "packaging"
NETS = "--management-networks=10.0.0.0/24"


def _installed(tmp_path) -> FakeWindows:
    win = FakeWindows()
    assert run_configure(tmp_path, win, "--community=c", NETS)[0] == 0
    return win


# --- the log file recreating the directory ----------------------------------

def test_purge_leaves_nothing_behind_not_even_its_own_log(tmp_path):
    """The bug itself: the closing log lines recreated logs\\."""
    win = _installed(tmp_path)
    rc, paths, log = run_unconfigure(tmp_path, win, purge="1")
    assert rc == 0
    assert not os.path.exists(paths.data_dir), (
        f"PURGE=1 left {os.listdir(paths.data_dir)} behind")
    assert "data directory completely removed (PURGE=1)" in log.lines
    assert log.lines[-1] == "=== uninstall complete ===", "the lines are still written to stdout"


def test_file_logging_is_disabled_before_the_delete(tmp_path):
    """The order carries the meaning: logging off, then delete."""
    seen = []

    class Watch(installcfg.Log):
        def __call__(self, msg):
            seen.append((msg, self.to_file))
            super().__call__(msg)

    paths = installcfg.Paths(str(tmp_path / "ProgramData"))
    os.makedirs(paths.log_dir)
    installcfg.purge_data(paths, Watch(paths.log), lambda s: None)
    first = seen[0]
    assert first[0].startswith("removing the data directory") and first[1] is True
    assert all(not to_file for _, to_file in seen[1:])


def test_log_dir_lives_inside_data_dir():
    """The premise of the test above: the log really is inside the directory
    being purged. If the log ever moves to %TEMP% the guard stops being
    necessary, but that should be a decision rather than a drift."""
    p = installcfg.Paths("/pd")
    assert p.log.startswith(p.data_dir + os.sep)


# --- success must not be claimed without checking ---------------------------

def test_a_failed_purge_is_reported_not_swallowed(tmp_path, monkeypatch):
    """Just after the service stops, a DPAPI blob or the log may still be held.
    A failure has to leave a warning: debris makes the next installation
    inherit the old state."""
    paths = installcfg.Paths(str(tmp_path / "ProgramData"))
    os.makedirs(paths.state_dir)
    Path(paths.state_dir, "index-map.json").write_text("{}")
    monkeypatch.setattr(installcfg, "_rmtree", lambda p: None)   # every delete fails
    sleeps = []
    log = installcfg.Log(None)
    installcfg.purge_data(paths, log, sleeps.append)
    assert len(sleeps) == 5, "the purge does not retry"
    assert "data directory completely removed (PURGE=1)" not in log.lines
    assert log.lines[-1].startswith("WARN data directory not fully removed; ")


def test_a_purge_that_succeeds_on_a_retry_reports_success(tmp_path, monkeypatch):
    paths = installcfg.Paths(str(tmp_path / "ProgramData"))
    os.makedirs(paths.state_dir)
    real, tries = installcfg._rmtree, []

    def flaky(p):
        tries.append(p)
        if len(tries) > 2:
            real(p)
    monkeypatch.setattr(installcfg, "_rmtree", flaky)
    log = installcfg.Log(None)
    installcfg.purge_data(paths, log, lambda s: None)
    assert log.lines[-1] == "data directory completely removed (PURGE=1)"


# --- the default, without PURGE ---------------------------------------------

def test_default_uninstall_keeps_data_dir(tmp_path):
    """Keeping it by default is deliberate.

    Customers troubleshoot by removing and reinstalling. Clearing the index map
    makes LibreNMS rediscover everything and orphans the existing RRDs.
    """
    win = _installed(tmp_path)
    paths = installcfg.Paths(str(tmp_path / "ProgramData"))
    Path(paths.state_dir, "index-map.json").write_text('{"next_if_index": 3}')
    rc, paths, log = run_unconfigure(tmp_path, win)
    assert rc == 0
    assert Path(paths.state_dir, "index-map.json").read_text() == '{"next_if_index": 3}'
    assert f"data directory kept: {paths.data_dir}" in log.lines


def test_anything_but_one_keeps_the_data(tmp_path):
    for value in ("0", "", "yes", "true"):
        win = _installed(tmp_path)
        _, paths, _ = run_unconfigure(tmp_path, win, purge=value)
        assert os.path.exists(paths.config), f"PURGE={value!r} deleted the data"


def test_uninstall_restores_builtin_snmp(tmp_path):
    """On a machine whose built-in SNMP we took over, removal has to put back
    both its start type and whether it was running."""
    win = FakeWindows(ms_snmp={"status": "Running", "start_type": "Manual", "pid": 5},
                      ms_cfg={"communities": {"ro": 4}})
    run_configure(tmp_path, win, NETS)
    run_unconfigure(tmp_path, win, purge="1")
    assert win.services["SNMP"]["start_type"] == "Manual"
    assert win.services["SNMP"]["status"] == "Running"


def test_purge_property_is_secured_or_documented():
    """PURGE is destructive, and it has to be declared in the wxs and passed to
    the custom action, or PURGE=1 does nothing."""
    wxs = (PKG / "wix" / "jt-snmpd.wxs").read_text(encoding="utf-8-sig")
    assert "PURGE" in wxs, "the wxs declares no PURGE property, so PURGE=1 does nothing"
    assert "&quot;--purge=[PURGE]&quot;" in wxs
