"""The data directory has to survive being renamed.

0.9.6 renamed everything to `jt-snmpd` so the product, the service, the paths and
the repository finally agree. That moved the data directory from
`C:\\ProgramData\\JT-SNMP` to `C:\\ProgramData\\jt-snmpd`, and the data directory
is the one thing here that cannot simply be recreated:

  - `state\\index-map.json` holds the ifIndex assignments. Lose it and LibreNMS
    deletes every port and rediscovers, taking the historical RRDs with it. That
    is the most expensive failure this project has.
  - `state\\engine.json` holds the SNMP engine identity and boot counter.
  - `state\\ms-snmp-restore.json` is the only record of what the built-in
    Windows SNMP Service looked like before we disabled it. Lose it and there is
    nothing to restore on uninstall.

This nearly went wrong while making the change: a repository-wide replacement of
the old directory name rewrote the migration's *source* path too, leaving it
pointing at its own destination. The migration would have run, found nothing to
do, reported success, and every upgraded machine would have started from an
empty state directory.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path

from installcfg_fake import FakeWindows, installcfg, run_configure, run_unconfigure

ROOT = Path(__file__).resolve().parent.parent
AGENT = ROOT / "deploy" / "jt_agent.py"
NETS = "--management-networks=10.0.0.0/24"


def _old_install(tmp_path) -> Path:
    """A data directory as 0.9.5 left it."""
    old = tmp_path / "ProgramData" / "JT-SNMP"
    (old / "state").mkdir(parents=True)
    (old / "secrets").mkdir()
    (old / "logs").mkdir()
    (old / "config.json").write_text(json.dumps(
        {"community": "kept", "allowed_networks": ["10.9.0.0/16"], "rate_pps": 20}))
    (old / "state" / "index-map.json").write_text('{"next_if_index": 7}')
    (old / "secrets" / "usm.dat").write_bytes(b"\x01dpapi")
    (old / "logs" / "jt-snmp.log").write_text("old log")
    return old


def test_the_two_paths_are_actually_different():
    """The central assertion, and the one that nearly failed.

    A migration whose source equals its destination is not a migration. It runs,
    finds nothing, and reports success.
    """
    p = installcfg.Paths(r"C:\ProgramData")
    assert p.data_dir != p.data_dir_old
    assert p.data_dir_old.endswith("JT-SNMP")
    assert p.data_dir.endswith("jt-snmpd")


def test_agent_reads_the_new_location():
    """The agent and the installer have to agree on where the data lives."""
    m = re.search(r'^STATE_DIR\s*=\s*r?"([^"]+)"', AGENT.read_text(encoding="utf-8"), re.M)
    assert m, "STATE_DIR is not assigned in jt_agent.py"
    assert m.group(1).lower().endswith("jt-snmpd"), (
        f"the agent reads {m.group(1)}, which is not the renamed data directory")


def test_an_upgrade_from_0_9_5_carries_everything_across(tmp_path):
    """One directory afterwards, so there is no question which one is live, and
    the expensive file -- the index map, which costs every port's history -- is
    in it."""
    old = _old_install(tmp_path)
    win = FakeWindows()
    rc, paths, log = run_configure(tmp_path, win)      # no properties: an upgrade
    assert rc == 0, log.lines
    new = Path(paths.data_dir)
    assert (new / "state" / "index-map.json").read_text() == '{"next_if_index": 7}'
    assert (new / "secrets" / "usm.dat").read_bytes() == b"\x01dpapi"
    assert (new / "logs" / "pre-0.9.6" / "jt-snmp.log").read_text() == "old log"
    assert not old.exists(), "the old directory was left behind"
    cfg = json.loads((new / "config.json").read_text())
    assert cfg["community"] == "kept" and cfg["allowed_networks"] == ["10.9.0.0/16"]
    assert cfg["rate_pps"] == 20, "the migrated configuration's settings were not kept"


def test_migration_is_not_gated_on_the_destination_directory_existing(tmp_path):
    """The check that could never fire.

    The first version guarded the whole migration on the new directory being
    absent. That can never be true here: the log is written inside it, so the
    destination is created by the first log line, long before the check runs.
    Every upgrade skipped the migration and started the agent with a fresh index
    map. Found on the first real upgrade.
    """
    _old_install(tmp_path)
    paths = installcfg.Paths(str(tmp_path / "ProgramData"))
    os.makedirs(paths.log_dir)                     # what the logging does first
    assert installcfg.migrate_old_data_dir(paths, installcfg.Log(paths.log))
    assert Path(paths.state_dir, "index-map.json").exists()


def test_migration_never_overwrites_live_data(tmp_path):
    """On a reinstall the new location holds current data; it must win."""
    _old_install(tmp_path)
    paths = installcfg.Paths(str(tmp_path / "ProgramData"))
    os.makedirs(paths.state_dir)
    Path(paths.state_dir, "index-map.json").write_text('{"next_if_index": 99}')
    log = installcfg.Log(None)
    assert installcfg.migrate_old_data_dir(paths, log)
    assert Path(paths.state_dir, "index-map.json").read_text() == '{"next_if_index": 99}'
    assert "  state already present at the new location; leaving it alone" in log.lines
    assert Path(paths.data_dir_old, "state", "index-map.json").exists(), (
        "what was not carried across must not be deleted either")


def test_migration_falls_back_to_copying_rather_than_failing_silently(tmp_path, monkeypatch):
    """A duplicated directory is recoverable; a lost one is not."""
    _old_install(tmp_path)
    paths = installcfg.Paths(str(tmp_path / "ProgramData"))

    def no_move(*a, **k):
        raise OSError("in use")
    monkeypatch.setattr(installcfg.shutil, "move", no_move)
    log = installcfg.Log(None)
    assert installcfg.migrate_old_data_dir(paths, log)
    assert Path(paths.state_dir, "index-map.json").read_text() == '{"next_if_index": 7}'
    assert any(l.startswith("  [!] move failed, copied state instead") for l in log.lines)


def test_migration_stops_rather_than_continuing_with_partial_state(tmp_path, monkeypatch):
    """Half a state directory is worse than a failed install, which rolls back."""
    _old_install(tmp_path)

    def nothing_works(*a, **k):
        raise OSError("denied")
    monkeypatch.setattr(installcfg.shutil, "move", nothing_works)
    monkeypatch.setattr(installcfg.shutil, "copytree", nothing_works)
    monkeypatch.setattr(installcfg.shutil, "copy2", nothing_works)
    win = FakeWindows()
    rc, _, log = run_configure(tmp_path, win)
    assert rc == 1
    assert ("FAIL the data directory could not be carried across; refusing to "
            "continue with a partial state") in log.lines
    assert not [c for c in win.calls if c[0] == "install_service"]


def test_migration_is_idempotent(tmp_path):
    """Item by item, so a half-finished migration finishes next time."""
    old = _old_install(tmp_path)
    paths = installcfg.Paths(str(tmp_path / "ProgramData"))
    os.makedirs(paths.data_dir)
    os.rename(old / "config.json", Path(paths.config))     # the first run got this far
    assert installcfg.migrate_old_data_dir(paths, installcfg.Log(None))
    assert Path(paths.state_dir, "index-map.json").exists()
    assert not old.exists()


def test_purge_removes_both_locations(tmp_path):
    """A purge that leaves the old directory behind is not a purge.

    The next installation would find it and migrate it straight back in.
    """
    win = FakeWindows()
    run_configure(tmp_path, win, "--community=c", NETS)
    old = _old_install(tmp_path)          # left over, e.g. a migration that was skipped
    _, paths, _ = run_unconfigure(tmp_path, win, purge="1")
    assert not os.path.exists(paths.data_dir)
    assert not old.exists()


def test_the_expensive_file_is_named_in_the_reasoning():
    """Whoever edits this next has to know why it matters."""
    src = (ROOT / "deploy" / "installcfg.py").read_text(encoding="utf-8")
    doc = installcfg.migrate_old_data_dir.__doc__
    assert "index-map" in doc and "rediscover" in doc, (
        "the docstring no longer says what is lost; the next person to simplify "
        "this needs to know it costs every port's history")
    assert "index-map" in src
