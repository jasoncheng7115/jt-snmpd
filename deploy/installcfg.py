"""The installer's configuration step, run as `jt-snmpd.exe configure` and
`jt-snmpd.exe unconfigure` by the MSI's deferred custom actions.

Until 1.1.3 this was packaging/msi-configure.ps1, started by the MSI as
`powershell.exe -ExecutionPolicy Bypass -File ...`. That command line is the
single most common shape of a malicious installer, and the script went on to
stop and disable a Windows service, add inbound firewall rules, change service
privileges and reset a directory's ACL. Each of those is necessary here; all of
them together, run by PowerShell under Bypass from msiexec, is what behavioural
antivirus engines are trained to stop. Avast blocked the script as
IDP.Generic on a customer machine in 2026-10.

So the same work is now done by the program the MSI installs anyway, through
the Win32 APIs directly: no PowerShell, no sc.exe, no netsh, no child process of
any kind. It also leaves one binary to code-sign instead of a binary and a
script.

**The behaviour is a port, not a redesign.** Every decision below was paid for
by a defect on a real machine, and the reasoning is carried across with it.
The decisions are pure functions, tested on Linux; the side effects go through
`Windows`, which the tests replace with a recording fake.

The log stays `%ProgramData%\\jt-snmpd\\logs\\msi-configure.log`, with the same
lines, because the test scripts, the documentation and every field engineer
already look there.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import socket
import sys
import time
from collections import OrderedDict
from datetime import datetime

SERVICE_NAME = "jt-snmpd"
SERVICE_DISPLAY_NAME = "jt-snmpd"
SERVICE_DESCRIPTION = "SNMP agent serving Windows host monitoring data over standard MIBs"
MS_SNMP_SERVICE = "SNMP"
FW_RULE = "jt-snmpd (UDP 161)"
FW_RULE_ICMP = "jt-snmpd (ICMPv4)"
EXE_NAME = "jt-snmpd.exe"
EVENT_KEY = r"SYSTEM\CurrentControlSet\Services\EventLog\Application" + "\\" + SERVICE_NAME
MS_SNMP_PARAMS = r"SYSTEM\CurrentControlSet\Services\SNMP\Parameters"

# Three-stage automatic recovery (60 s, 60 s, 5 min), reset after a day, and the
# flag that makes a non-zero exit code count as a failure too.
RECOVERY_RESET_SECONDS = 86400
RECOVERY_ACTIONS_MS = (60000, 60000, 300000)
# Privilege reduction: the service token keeps only these.
REQUIRED_PRIVILEGES = ("SeChangeNotifyPrivilege", "SeSystemProfilePrivilege",
                       "SeIncreaseQuotaPrivilege")

# The settings an upgrade carries over. community and allowed_networks are
# decided separately, below, because they have a fallback order of their own.
KEPT_SETTINGS = ("port", "enable_arp_table", "rate_pps", "rate_burst", "v3_only")
DEFAULTS = OrderedDict([("port", 161), ("enable_arp_table", False),
                        ("rate_pps", 50), ("rate_burst", 300), ("v3_only", False)])

# Built-in SNMP community access rights, as stored under ValidCommunities.
ACCESS_READ_ONLY = 4
ACCESS_WRITABLE = (8, 16)

_IPV4 = re.compile(r"^\d{1,3}(\.\d{1,3}){3}$")


# ------------------------------------------------------------------ paths

class Paths:
    """Where everything lives. A class so the tests can point it at a temporary
    directory; in production it is derived from %ProgramData%."""

    def __init__(self, program_data: str | None = None):
        base = program_data or os.environ.get("ProgramData") or r"C:\ProgramData"
        self.data_dir = os.path.join(base, "jt-snmpd")
        # Where the data directory lived up to 0.9.5, before everything was
        # renamed to match the project. Upgrades have to bring it across: it
        # holds index-map.json, and losing that makes LibreNMS rediscover every
        # port and orphan the history.
        self.data_dir_old = os.path.join(base, "JT-SNMP")
        self.state_dir = os.path.join(self.data_dir, "state")
        self.log_dir = os.path.join(self.data_dir, "logs")
        self.secrets_dir = os.path.join(self.data_dir, "secrets")
        self.config = os.path.join(self.data_dir, "config.json")
        self.restore = os.path.join(self.state_dir, "ms-snmp-restore.json")
        self.log = os.path.join(self.log_dir, "msi-configure.log")


# ------------------------------------------------------------------ logging

class Log:
    """A custom action has no console, so every line goes to a file for later
    diagnosis, and to stdout, which the WiX quiet-exec action copies into the
    msiexec log when one is being kept."""

    def __init__(self, path: str | None):
        self.path = path
        # File logging has to stop before a PURGE: this log lives inside the
        # directory being removed, and one more line recreates logs\ -- leaving
        # debris behind after what claimed to be a complete removal. This
        # happened.
        self.to_file = path is not None
        self.lines: list[str] = []

    def __call__(self, msg: str) -> None:
        line = f"{datetime.now():%Y-%m-%d %H:%M:%S} {msg}"
        self.lines.append(msg)
        if self.to_file and self.path:
            try:
                os.makedirs(os.path.dirname(self.path), exist_ok=True)
                with open(self.path, "a", encoding="utf-8") as f:
                    f.write(line + "\n")
            except OSError:
                pass
        try:
            print(line, flush=True)
        except (OSError, UnicodeError):
            pass


# ------------------------------------------------------------------ JSON files

def read_json(path: str):
    """Files written by the PowerShell version carry a BOM; ours do not.
    Accept both."""
    with open(path, encoding="utf-8-sig") as f:
        return json.load(f)


def write_json(path: str, data) -> None:
    """UTF-8 without a BOM, written to a temporary file and moved into place,
    so an interrupted write cannot leave half a configuration behind."""
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        json.dump(data, f, indent=4, ensure_ascii=False)
        f.write("\n")
    os.replace(tmp, path)


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%dT%H:%M:%S")


# ------------------------------------------------------------------ decisions

def ui_level_name(level: str) -> str:
    return {"2": "silent (/qn)", "3": "basic (/qb)", "4": "reduced",
            "5": "full UI"}.get(level, f"unknown ({level})")


def parse_networks(text: str) -> list[str]:
    return [n for n in re.split(r"[,;\s]+", text or "") if n]


def decide_community(passed: str, existing_cfg: dict | None,
                     ms_communities: dict, log) -> str | None:
    """Order: what the operator passed, then what this machine is already
    using, then what the built-in service can lend us.

    The middle step used to be missing, and it cost a working configuration. A
    repair, and an upgrade deployed without properties, supply no COMMUNITY, so
    the community was taken from the built-in SNMP service and written over the
    one in config.json. The agent came back up answering a community the poller
    does not know, and every check the installer runs still passed: the service
    is running, the loopback probe uses the new value, msiexec returns 0. The
    machine simply stops being monitored, quietly. Measured on a real machine on
    2026-08-29, where a repair replaced the community with a stale one left in
    the built-in service by an earlier test.

    This is the same family as the v3_only reset 1.1.1 fixed: a value the
    installer does not collect must not be reinvented from somewhere else.
    """
    if passed:
        return passed
    if existing_cfg and existing_cfg.get("community"):
        log("keeping the community already configured on this machine")
        return existing_cfg["community"]
    chosen = None
    for name, access in ms_communities.items():
        if access == ACCESS_READ_ONLY:
            chosen = chosen or name
            log("imported a read-only community")
        elif access in ACCESS_WRITABLE:
            chosen = chosen or name
            log(f"[!] community was writable (access={access}); downgraded to read-only")
        else:
            log(f"community access={access} (NONE/NOTIFY); not imported")
    return chosen


def decide_networks(passed: str, existing_cfg: dict | None,
                    permitted_managers: list[str], resolve, log) -> list[str]:
    """Same order, and for the same reason, as the community: what the operator
    passed, then what this machine is already using, then the built-in service.

    Without the middle step a repair replaced the configured networks with the
    built-in service's PermittedManagers. Observed on a domain controller on
    2026-08-29: a graphical upgrade set a /24, and the repair that followed put
    back the two addresses left in the built-in service. The agent then answers
    a narrower set than the operator chose, silently, and whichever poller falls
    outside it sees a host that has stopped responding.

    Never migrates to Any/Any: an empty result is a refusal, decided by the
    caller.
    """
    nets = parse_networks(passed)
    if nets:
        return nets
    prev = (existing_cfg or {}).get("allowed_networks") or []
    if isinstance(prev, str):
        prev = [prev]
    if prev:
        log("keeping the management networks already configured on this machine")
        return list(prev)
    out: list[str] = []
    for m in permitted_managers:
        if _IPV4.match(m):
            out.append(m)
            log(f"PermittedManagers {m}")
            continue
        ip = resolve(m)
        if ip:
            out.append(ip)
            log(f"PermittedManagers '{m}' resolved to {ip}")
        else:
            log(f"[!] PermittedManagers '{m}' could not be resolved; not added to the ACL")
    return out


def build_config(community: str, networks: list[str], old_cfg: dict | None,
                 log) -> OrderedDict:
    """Every setting the agent reads is written, including the ones left at
    their defaults. An operator opening this file should be able to see what can
    be changed; it used to list only what the installer had asked about, so
    rate_pps, rate_burst and v3_only existed, worked, and were invisible unless
    somebody had read the documentation first.

    **An upgrade keeps what the operator set.** This used to be built from
    scratch and written over whatever was there, so upgrading reset every value
    the installer does not collect. The worst of those was v3_only: a site that
    had turned SNMPv2c off got it back, silently, by installing a newer version.
    """
    keep = {}
    if old_cfg:
        keep = {k: old_cfg[k] for k in KEPT_SETTINGS if old_cfg.get(k) is not None}
        if keep:
            log("keeping settings from the existing configuration: " +
                ", ".join(f"{k}={_ps(v)}" for k, v in sorted(keep.items())))
    cfg = OrderedDict()
    cfg["schema_version"] = 1
    cfg["community"] = community
    cfg["allowed_networks"] = list(networks)
    for k, default in DEFAULTS.items():
        cfg[k] = keep.get(k, default)
    cfg["installed_at"] = _now()
    cfg["installed_by"] = "msi"
    return cfg


def _ps(v) -> str:
    """Booleans as the PowerShell version logged them, so a log read across an
    upgrade does not change its spelling."""
    if v is True:
        return "True"
    if v is False:
        return "False"
    return str(v)


def build_restore(prev_restore: dict | None, ms: dict, keep_ms_snmp: str,
                  log) -> OrderedDict:
    """The record of how the built-in SNMP service looked **before we first
    touched it**.

    On upgrade the record must not be overwritten with the current state: the
    built-in service was already disabled by the previous install, so re-reading
    it only yields Disabled/Stopped. Writing that back makes the uninstall guard
    "original != Disabled" permanently false, and after install -> upgrade ->
    uninstall the built-in service never comes back. So an existing record
    always wins, and only the first install writes one.
    """
    block = None
    if prev_restore and isinstance(prev_restore.get("ms_snmp"), dict):
        p = prev_restore["ms_snmp"]
        block = OrderedDict([
            ("service_existed", bool(p.get("service_existed"))),
            ("original_start_type", p.get("original_start_type")),
            ("original_status", p.get("original_status")),
            ("disabled_by_us", bool(p.get("disabled_by_us"))),
        ])
        log("reusing the existing restore record: built-in SNMP was "
            f"{block['original_start_type']} / {block['original_status']}")
    if block is None:
        block = OrderedDict([
            ("service_existed", ms["service_exists"]),
            ("original_start_type", ms["start_type"]),
            ("original_status", ms["status"]),
            ("disabled_by_us", keep_ms_snmp != "1" and ms["service_exists"]),
        ])
    rec = OrderedDict()
    rec["schema_version"] = 1
    rec["migrated_at"] = _now()
    rec["ms_snmp"] = block
    rec["imported"] = OrderedDict([
        # Only a prefix: the restore record is for diagnosis, not a second copy
        # of the credential.
        ("communities", [n[:4] + "***" if len(n) > 4 else "***"
                         for n in ms["communities"]]),
        ("permitted_managers", list(ms["permitted_managers"])),
        ("sys_contact", ms["sys_contact"]),
        ("sys_location", ms["sys_location"]),
    ])
    rec["not_imported"] = OrderedDict([
        ("trap_destinations", list(ms["trap_destinations"])),
        ("extension_agents", list(ms["extension_agents"])),
        ("sys_services", ms["sys_services"]),
    ])
    return rec


def restore_action(restore: dict | None) -> tuple[str, bool] | None:
    """What uninstalling should do to the built-in SNMP service: (start type,
    start it) or None for "leave it alone".

    Only a service we disabled, that existed, and that was not already disabled
    before we came, is put back."""
    ms = (restore or {}).get("ms_snmp") or {}
    if not (ms.get("disabled_by_us") and ms.get("service_existed")):
        return None
    orig = ms.get("original_start_type")
    if not orig or orig == "Disabled":
        return None
    return orig, ms.get("original_status") == "Running"


# ------------------------------------------------------------------ SNMP probes

def _tlv(tag: int, content: bytes) -> bytes:
    n = len(content)
    if n < 0x80:
        length = bytes([n])
    else:
        body = n.to_bytes((n.bit_length() + 7) // 8, "big")
        length = bytes([0x80 | len(body)]) + body
    return bytes([tag]) + length + content


def v3_discovery_packet() -> bytes:
    """An SNMPv3 engine discovery: an empty username at noAuthNoPriv, which
    RFC 3414 section 4 requires an agent to answer with a report PDU before any
    credential has been presented. It needs no account and no passphrase, so it
    works on a machine whose SNMPv3 users this installer has never seen, and it
    is still a real SNMP round trip rather than a look at the service state."""
    rid = _tlv(0x02, b"\x01\x02\x03\x04")
    glob = (rid + _tlv(0x02, b"\x00\xff\xe3")      # msgMaxSize 65507
            + _tlv(0x04, b"\x04")                   # msgFlags: reportable, noAuthNoPriv
            + _tlv(0x02, b"\x03"))                  # msgSecurityModel: USM
    usm = (_tlv(0x04, b"")                          # msgAuthoritativeEngineID, empty
           + _tlv(0x02, b"\x00") + _tlv(0x02, b"\x00")   # engine boots / time
           + _tlv(0x04, b"")                        # msgUserName, empty
           + _tlv(0x04, b"") + _tlv(0x04, b""))     # auth / priv parameters
    pdu = rid + _tlv(0x02, b"\x00") + _tlv(0x02, b"\x00") + _tlv(0x30, b"")
    scoped = _tlv(0x04, b"") + _tlv(0x04, b"") + _tlv(0xA0, pdu)
    body = (_tlv(0x02, b"\x03") + _tlv(0x30, glob)
            + _tlv(0x04, _tlv(0x30, usm)) + _tlv(0x30, scoped))
    return _tlv(0x30, body)


def v2c_get_packet(community: str) -> bytes:
    """SNMPv2c GET of sysUpTime.0."""
    oid = bytes([0x2B, 0x06, 0x01, 0x02, 0x01, 0x01, 0x03, 0x00])
    vbl = _tlv(0x30, _tlv(0x30, _tlv(0x06, oid) + b"\x05\x00"))
    pdu = _tlv(0xA0, _tlv(0x02, b"\x01") + _tlv(0x02, b"\x00")
               + _tlv(0x02, b"\x00") + vbl)
    return _tlv(0x30, _tlv(0x02, b"\x01")
                + _tlv(0x04, community.encode("utf-8")) + pdu)


def choose_probe(cfg: dict, community: str) -> tuple[bytes, str]:
    """Two probes, because there are two ways to be configured and only one of
    them speaks SNMPv2c.

    1.1.1 shipped with only the v2c probe and it made v3_only machines
    unupgradable: the agent deliberately does not register v2c, the probe got
    nothing, the custom action failed, and Windows Installer rolled the whole
    transaction back. 1603, every time, on exactly the sites that had taken the
    security advice."""
    if cfg.get("v3_only"):
        return (v3_discovery_packet(),
                "SNMPv3 engine discovery (v3_only is set, so there is no v2c to ask)")
    return v2c_get_packet(community), "SNMPv2c GET of sysUpTime"


def udp_probe(packet: bytes, port: int, timeout: float = 3.0) -> bool:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.settimeout(timeout)
            s.connect(("127.0.0.1", port))
            s.send(packet)
            return len(s.recv(65535)) > 0
    except OSError:
        return False


def resolve_ipv4(name: str) -> str | None:
    try:
        for info in socket.getaddrinfo(name, None, socket.AF_INET):
            return info[4][0]
    except OSError:
        return None
    return None


# ------------------------------------------------------------------ data directory

def migrate_old_data_dir(paths: Paths, log) -> bool:
    """Carry the data directory across from the pre-rename location.

    Everything was renamed to jt-snmpd in 0.9.6. The data directory is the one
    that cannot simply be recreated: state\\index-map.json holds the ifIndex
    assignments, and losing it makes LibreNMS delete every port and rediscover,
    taking the historical RRDs with it. state\\ms-snmp-restore.json is the only
    record of what the built-in SNMP service looked like before we disabled it.

    **This is decided per item, not by asking whether the new directory
    exists.** The first version asked exactly that, and could never fire: the
    log is written into the new directory, so by the time the check ran the
    destination had already been created by the logging. Moving item by item is
    also idempotent: a partially completed migration finishes on the next run
    instead of being skipped for looking done.

    Returns False when something could not be carried across; the caller stops
    rather than continuing with a partial state.
    """
    if not os.path.exists(paths.data_dir_old):
        return True
    log(f"carrying data across from {paths.data_dir_old}")
    carried = skipped = failed = 0
    for rel in ("config.json", "state", "secrets"):
        src = os.path.join(paths.data_dir_old, rel)
        dst = os.path.join(paths.data_dir, rel)
        if not os.path.exists(src):
            continue
        if os.path.exists(dst):
            # Never overwrite: the destination is live data on a reinstall.
            log(f"  {rel} already present at the new location; leaving it alone")
            skipped += 1
            continue
        try:
            os.makedirs(paths.data_dir, exist_ok=True)
            shutil.move(src, dst)
            log(f"  moved {rel}")
            carried += 1
        except OSError as exc:
            try:
                if os.path.isdir(src):
                    shutil.copytree(src, dst)
                else:
                    shutil.copy2(src, dst)
                log(f"  [!] move failed, copied {rel} instead: {exc}")
                carried += 1
            except OSError as exc2:
                log(f"  FAIL could not carry {rel} across: {exc2}")
                failed += 1
    # Keep the old logs as history rather than deleting them, but out of the way.
    old_logs = os.path.join(paths.data_dir_old, "logs")
    if os.path.isdir(old_logs):
        archive = os.path.join(paths.log_dir, "pre-0.9.6")
        try:
            os.makedirs(archive, exist_ok=True)
            for name in os.listdir(old_logs):
                f = os.path.join(old_logs, name)
                if os.path.isfile(f):
                    try:
                        shutil.move(f, os.path.join(archive, name))
                    except OSError:
                        pass
            log(f"  earlier logs kept in {archive}")
        except OSError as exc:
            log(f"  [!] could not archive the earlier logs: {exc}")
    if failed:
        log("FAIL the data directory could not be carried across; refusing to "
            "continue with a partial state")
        return False
    # Only remove the old directory once everything worth keeping is out of it.
    left = [os.path.join(r, f) for r, _, fs in os.walk(paths.data_dir_old) for f in fs]
    if not left:
        try:
            shutil.rmtree(paths.data_dir_old)
            log(f"  removed {paths.data_dir_old} ({carried} carried, {skipped} already present)")
        except OSError as exc:
            log(f"  [!] could not remove {paths.data_dir_old}: {exc}")
    else:
        log(f"  [!] {paths.data_dir_old} still holds {len(left)} file(s) and was left in place")
    return True


def _rmtree(path: str) -> None:
    def on_error(func, p, _exc):
        # Read-only files (a DPAPI blob copied from elsewhere, for one) refuse
        # deletion until the attribute is cleared.
        try:
            os.chmod(p, 0o600)
            func(p)
        except OSError:
            pass
    if os.path.exists(path):
        shutil.rmtree(path, onerror=on_error)


def purge_data(paths: Paths, log, sleep) -> None:
    """PURGE=1. Both locations: on a machine upgraded from 0.9.5 or earlier the
    old directory may still be present, and a purge that leaves it behind is not
    a purge -- the next installation would inherit it through the migration.

    The service has just stopped, so a DPAPI blob or the log file may still be
    held briefly. Retry rather than skipping quietly, and never claim success
    falsely: anything left behind is inherited by the next installation."""
    log(f"removing the data directory (PURGE=1): {paths.data_dir}")
    # Turn off file logging first, or every line below recreates logs\.
    log.to_file = False
    for _ in range(5):
        _rmtree(paths.data_dir)
        _rmtree(paths.data_dir_old)
        if not os.path.exists(paths.data_dir) and not os.path.exists(paths.data_dir_old):
            log("data directory completely removed (PURGE=1)")
            return
        sleep(0.4)
    left = sum(len(fs) + len(ds) for d in (paths.data_dir, paths.data_dir_old)
               for _, ds, fs in os.walk(d))
    log(f"WARN data directory not fully removed; {left} items remain under "
        f"{paths.data_dir} or {paths.data_dir_old}")


# ------------------------------------------------------------------ the two actions

def stop_agent_service(win, log) -> None:
    """Stop and delete our service.

    Stopping the service does not mean its file handles are released (the
    actual bug in jt-doc-tools v1.1.66-69), so the process is waited for too.

    **The process is found by the service's PID, never by image name.** This
    code now runs *as* jt-snmpd.exe; the PowerShell version looked for processes
    called jt-snmpd and killed whatever was left, which here would include the
    installer step itself.
    """
    st = win.service_state(SERVICE_NAME)
    if st is None:
        return
    pid = st.get("pid") or 0
    if st["status"] != "Stopped":
        win.stop_service(SERVICE_NAME)
    if pid and pid != os.getpid():
        if not win.wait_process_exit(pid, 30):
            win.terminate_process(pid)
    win.delete_service(SERVICE_NAME)
    win.sleep(2)
    log("stopped and removed the previous service")


def unconfigure(purge: str, paths: Paths, win, log) -> int:
    log("=== uninstall starting ===")
    stop_agent_service(win, log)
    win.remove_firewall_rules(FW_RULE)
    win.remove_firewall_rules(FW_RULE_ICMP)
    log("firewall rules removed")

    # Restore the built-in SNMP service
    if os.path.exists(paths.restore):
        try:
            action = restore_action(read_json(paths.restore))
            if action:
                start_type, start = action
                win.set_start_type(MS_SNMP_SERVICE, start_type)
                if start:
                    win.start_service(MS_SNMP_SERVICE)
                log(f"built-in Windows SNMP Service restored to {start_type}")
        except Exception as exc:  # noqa: BLE001 - uninstall must carry on
            log(f"failed to restore the built-in SNMP service: {exc}")

    if purge == "1":
        purge_data(paths, log, win.sleep)
    else:
        # Keeping it by default is deliberate. Customers commonly uninstall and
        # reinstall to troubleshoot, and clearing the index map makes LibreNMS
        # rediscover everything, orphaning the existing RRDs.
        log(f"data directory kept: {paths.data_dir}")
    # Registered by the configure step, so removed by this one. Left behind, it
    # points at a message file for a source nothing writes to any more.
    if win.remove_event_source():
        log("event source removed")
    log("=== uninstall complete ===")
    return 0


def configure(opts, paths: Paths, win, log, install_dir: str) -> int:
    log(f"=== configuration starting, InstallDir={install_dir} ===")

    # On a graphical upgrade the agent is still running when Windows Installer
    # checks which files are held, so it appears on the "Files in use" page and
    # the operator decides whether to let it be closed. A silent installation
    # has nobody to ask, so Windows Installer shuts the agent down, installs, and
    # starts it again by itself -- invisibly, and the msiexec log that records
    # it only exists if somebody passed /l*v, which GPO deployment does not. So
    # it is recorded here, in the log the operator actually has.
    log(f"installation mode: {ui_level_name(opts.ui_level)}")
    if opts.ui_level in ("2", "3"):
        log("no UI to ask, so Windows Installer closes whatever holds the files "
            "and restarts it afterwards. If jt-snmpd was running it was stopped "
            "without anyone being asked; the loopback check at the end of this "
            "log is what confirms it came back.")
    else:
        log("at this UI level the operator is shown the Files in use page if "
            "anything holds the files, and decides.")

    exe = os.path.join(install_dir, EXE_NAME)
    if not os.path.exists(exe):
        log(f"FAIL {exe} not found")
        return 1

    stop_agent_service(win, log)

    # Carry a pre-0.9.6 data directory across **before** anything reads the
    # configuration. The PowerShell version did it after deciding the community
    # and the networks, so an upgrade from 0.9.5 deployed without properties
    # found no config.json at the new location and fell back to the built-in
    # service's leftovers: the same "a value the installer does not collect is
    # reinvented from somewhere else" defect 1.1.3 fixed for repairs. Found when
    # the step was rewritten and could be run end to end in a test.
    if not migrate_old_data_dir(paths, log):
        return 1

    ms = win.read_ms_snmp()
    if ms["service_exists"]:
        log(f"built-in SNMP Service detected: {ms['status']} / {ms['start_type']}")

    # Read the existing configuration once, before either decision uses it:
    # COMMUNITY may be supplied while MANAGEMENTNETWORKS is not.
    existing = None
    if os.path.exists(paths.config):
        try:
            existing = read_json(paths.config)
        except (OSError, ValueError) as exc:
            # A malformed file is handled when the agent starts, which refuses
            # and says so. Here it simply means nothing to keep.
            log(f"[!] could not read the existing configuration to keep its "
                f"community and networks: {exc}")

    comm = decide_community(opts.community, existing, ms["communities"], log)
    if not comm:
        # Without one the agent refuses to serve, the health check then times
        # out and the MSI rolls back with 1603 -- an error code that says
        # nothing about the cause. Say it here instead.
        log("FAIL cannot determine a community: COMMUNITY was not supplied and the")
        log("     built-in SNMP service has no read-only community to migrate.")
        log("     Reinstall with msiexec /i jt-snmpd.msi /qn COMMUNITY=<your community> ...")
        log("     or install through the UI and fill it in on the settings page.")
        return 1
    if comm in ("public", "private"):
        log("[!] this is a well-known default community; SNMPv3 is strongly recommended")

    nets = decide_networks(opts.management_networks, existing,
                           ms["permitted_managers"], win.resolve_ipv4, log)
    if not nets:
        log("FAIL no management networks were supplied and none could be taken "
            "from the existing configuration. Deny by default; Any/Any is not allowed.")
        return 1
    log(f"management networks: {', '.join(nets)}")

    # Data directory and ACL
    for d in (paths.data_dir, paths.state_dir, paths.log_dir, paths.secrets_dir):
        os.makedirs(d, exist_ok=True)
    try:
        # The default ACL on C:\ProgramData lets Users create subdirectories,
        # so an attacker can create ours first and keep write access to it.
        # Creating it only when absent is not enough; the ACL has to be reset.
        win.set_private_acl(paths.data_dir)
        log("data directory ACL set to SYSTEM and Administrators only")
    except Exception as exc:  # noqa: BLE001
        log(f"[!] failed to set the ACL: {exc}")

    if existing is None and os.path.exists(paths.config):
        log("[!] the existing config.json could not be read; writing defaults for "
            "everything except the values passed to this installer")
    cfg = build_config(comm, nets, existing, log)
    write_json(paths.config, cfg)

    prev_restore = None
    if os.path.exists(paths.restore):
        try:
            prev_restore = read_json(paths.restore)
        except (OSError, ValueError) as exc:
            log(f"WARN the existing restore record could not be parsed; "
                f"rebuilding from the current state: {exc}")
    write_json(paths.restore, build_restore(prev_restore, ms, opts.keep_ms_snmp, log))

    # Disable the built-in SNMP service (disabled, not removed)
    if ms["service_exists"] and opts.keep_ms_snmp != "1":
        win.stop_service(MS_SNMP_SERVICE)
        win.set_start_type(MS_SNMP_SERVICE, "Disabled")
        win.sleep(2)
        # Verify rather than assume: Group Policy or third-party management can
        # block either action. If it did not actually stop, the built-in service
        # still holds UDP/161 and our bind fails -- better to say who holds the
        # port here than to let it surface as an unexplained health-check
        # timeout later.
        after = win.service_state(MS_SNMP_SERVICE)
        if after and (after["status"] != "Stopped" or after["start_type"] != "Disabled"):
            log("FAIL could not disable the built-in SNMP Service; it is currently "
                f"{after['status']} / {after['start_type']}. "
                "It may be under Group Policy control. Disable it manually and retry, "
                "or install with KEEPMSSNMP=1 on a different port.")
            return 1
        log(f"built-in SNMP Service disabled (was {ms['start_type']} / {ms['status']})")

    # Register the service
    try:
        win.install_service(SERVICE_NAME, SERVICE_DISPLAY_NAME, exe)
    except Exception as exc:  # noqa: BLE001
        log(f"FAIL service registration failed: {exc}")
        return 1
    for what, call in (("description", lambda: win.set_description(SERVICE_NAME, SERVICE_DESCRIPTION)),
                       ("recovery actions", lambda: win.set_recovery(SERVICE_NAME)),
                       ("required privileges", lambda: win.set_privileges(SERVICE_NAME))):
        try:
            call()
        except Exception as exc:  # noqa: BLE001
            log(f"[!] could not set the service {what}: {exc}")
    info = win.service_config(SERVICE_NAME)
    log(f"service registered: {info['start_name']} / {info['start_mode']}")

    # Event Log source, pointed at a message file in System32 rather than at
    # anything we install. pywin32 registers this key itself on first use, with
    # EventMessageFile set to its own servicemanager.pyd inside the installation
    # folder; the Event Log service loads that DLL and keeps a handle on it, so
    # an upgrade that has to replace the folder finds the file in use, and the
    # graphical upgrade grew a second "Files in use" page listing Windows Event
    # Log. Measured on a real machine on 2026-08-29. Written here as well as in
    # the agent for the upgrade case: a machine coming from 1.1.2 already has the
    # key pointing into the old folder.
    try:
        win.register_event_source()
        log(r"event source registered against %SystemRoot%\System32\EventCreate.exe "
            "(nothing in the install folder is loaded by the Event Log service)")
    except Exception as exc:  # noqa: BLE001
        # A missing Event Log entry costs the second copy of our messages. It
        # must not cost the installation.
        log(f"[!] could not register the event source, continuing: {exc}")
    if not info["binary_path"].startswith('"'):
        log(f"[!] ImagePath is not quoted: {info['binary_path']}")

    # Firewall
    port = int(cfg["port"])
    win.remove_firewall_rules(FW_RULE)
    win.remove_firewall_rules(FW_RULE_ICMP)
    try:
        win.add_firewall_rule(FW_RULE, "jt-snmpd inbound SNMP", protocol=17,
                              port=port, remote=nets)
        # Disabling the built-in service also disables its ICMP rule, and
        # LibreNMS uses ping to decide whether a device is up (measured)
        win.add_firewall_rule(FW_RULE_ICMP, "jt-snmpd ICMP echo for NMS availability",
                              protocol=1, port=None, remote=nets)
        log(f"firewall rules created (UDP/{port} and ICMPv4, sources limited to "
            f"{', '.join(nets)})")
    except Exception as exc:  # noqa: BLE001
        log(f"[!] could not create the firewall rules: {exc}. The agent's own "
            "source-address gate still applies; open UDP/161 from the management "
            "networks by hand.")

    # Start the service and run the loopback health check. The port comes from
    # the configuration just written, not from a constant: a site that had moved
    # the agent off 161 would otherwise fail this check for the same reason a
    # v3_only site did.
    probe, kind = choose_probe(cfg, comm)
    log(f"health check: {kind} on 127.0.0.1:{port}")
    try:
        win.start_service(SERVICE_NAME)
    except Exception as exc:  # noqa: BLE001
        log(f"[!] starting the service reported: {exc}")
    deadline = win.monotonic() + 30
    healthy = False
    while win.monotonic() < deadline:
        win.sleep(2)
        st = win.service_state(SERVICE_NAME)
        if not st or st["status"] != "Running":
            continue
        if win.probe(probe, port):
            healthy = True
            break
    if not healthy:
        # A service that started is not the same as one that answers SNMP: the
        # "alive but dead" case. A failed health check rolls the whole MSI
        # transaction back.
        log(f"FAIL the service started but did not answer a loopback {kind} within 30 seconds")
        return 1
    log("service started and passed the loopback self-test")
    log("=== configuration complete ===")
    return 0


# ------------------------------------------------------------------ Windows

_STATUS = {1: "Stopped", 2: "StartPending", 3: "StopPending", 4: "Running",
           5: "ContinuePending", 6: "PausePending", 7: "Paused"}
# The spelling PowerShell's Get-Service used, because restore records written by
# 1.1.3 and earlier hold these strings and are read back on uninstall.
_START_TYPE = {0: "Boot", 1: "System", 2: "Automatic", 3: "Manual", 4: "Disabled"}
_START_TYPE_CODE = {v: k for k, v in _START_TYPE.items()}
_START_MODE = {0: "Boot", 1: "System", 2: "Auto", 3: "Manual", 4: "Disabled"}


class Windows:  # pragma: no cover - exercised on Windows by the lifecycle tests
    """Every side effect, through the Win32 API. Nothing here starts a process."""

    def __init__(self):
        import win32service  # noqa: F401 - fail early if pywin32 is missing

    # --- services
    def _scm(self):
        import win32service
        return win32service.OpenSCManager(None, None, win32service.SC_MANAGER_ALL_ACCESS)

    def _open(self, name, access=None):
        import win32service
        scm = self._scm()
        try:
            return win32service.OpenService(scm, name, access or win32service.SERVICE_ALL_ACCESS)
        except win32service.error:
            return None
        finally:
            win32service.CloseServiceHandle(scm)

    def service_state(self, name):
        import win32service
        h = self._open(name)
        if h is None:
            return None
        try:
            st = win32service.QueryServiceStatusEx(h)
            cfg = win32service.QueryServiceConfig(h)
            return {"status": _STATUS.get(st["CurrentState"], str(st["CurrentState"])),
                    "start_type": _START_TYPE.get(cfg[1], str(cfg[1])),
                    "pid": st.get("ProcessId", 0)}
        finally:
            win32service.CloseServiceHandle(h)

    def stop_service(self, name, timeout=30):
        import win32service
        h = self._open(name)
        if h is None:
            return
        try:
            try:
                win32service.ControlService(h, win32service.SERVICE_CONTROL_STOP)
            except win32service.error:
                pass   # already stopped, or stopping
            end = time.monotonic() + timeout
            while time.monotonic() < end:
                if win32service.QueryServiceStatus(h)[1] == win32service.SERVICE_STOPPED:
                    return
                time.sleep(0.5)
        finally:
            win32service.CloseServiceHandle(h)

    def start_service(self, name):
        import win32service
        h = self._open(name)
        if h is None:
            raise OSError(f"service {name} does not exist")
        try:
            try:
                win32service.StartService(h, None)
            except win32service.error as exc:
                # 1056: already running
                if exc.winerror != 1056:
                    raise
        finally:
            win32service.CloseServiceHandle(h)

    def delete_service(self, name):
        import win32service
        h = self._open(name)
        if h is None:
            return
        try:
            win32service.DeleteService(h)
        except win32service.error:
            pass
        finally:
            win32service.CloseServiceHandle(h)

    def set_start_type(self, name, start_type):
        import win32service
        code = _START_TYPE_CODE.get(start_type)
        if code is None:
            raise ValueError(f"unknown start type {start_type!r}")
        h = self._open(name)
        if h is None:
            return
        try:
            win32service.ChangeServiceConfig(
                h, win32service.SERVICE_NO_CHANGE, code, win32service.SERVICE_NO_CHANGE,
                None, None, 0, None, None, None, None)
        finally:
            win32service.CloseServiceHandle(h)

    def install_service(self, name, display, exe):
        import win32service
        scm = self._scm()
        try:
            h = win32service.CreateService(
                scm, name, display, win32service.SERVICE_ALL_ACCESS,
                win32service.SERVICE_WIN32_OWN_PROCESS, win32service.SERVICE_AUTO_START,
                win32service.SERVICE_ERROR_NORMAL,
                # Quoted: the default path contains a space, and an unquoted
                # service path is a standard audit finding.
                f'"{exe}"', None, 0, None, None, None)
            win32service.CloseServiceHandle(h)
        finally:
            win32service.CloseServiceHandle(scm)

    def _config2(self, name, level, value):
        import win32service
        h = self._open(name)
        try:
            win32service.ChangeServiceConfig2(h, level, value)
        finally:
            win32service.CloseServiceHandle(h)

    def set_description(self, name, text):
        import win32service
        self._config2(name, win32service.SERVICE_CONFIG_DESCRIPTION, text)

    def set_recovery(self, name):
        import win32service
        actions = [(win32service.SC_ACTION_RESTART, ms) for ms in RECOVERY_ACTIONS_MS]
        self._config2(name, win32service.SERVICE_CONFIG_FAILURE_ACTIONS,
                      {"ResetPeriod": RECOVERY_RESET_SECONDS, "RebootMsg": None,
                       "Command": None, "Actions": actions})
        self._config2(name, win32service.SERVICE_CONFIG_FAILURE_ACTIONS_FLAG, True)

    def set_privileges(self, name):
        import win32service
        self._config2(name, win32service.SERVICE_CONFIG_REQUIRED_PRIVILEGES_INFO,
                      list(REQUIRED_PRIVILEGES))

    def service_config(self, name):
        import win32service
        h = self._open(name)
        try:
            c = win32service.QueryServiceConfig(h)
            return {"start_mode": _START_MODE.get(c[1], str(c[1])),
                    "binary_path": c[3], "start_name": c[7]}
        finally:
            win32service.CloseServiceHandle(h)

    # --- processes
    def wait_process_exit(self, pid, timeout):
        import win32api, win32con, win32event
        try:
            h = win32api.OpenProcess(win32con.SYNCHRONIZE, False, pid)
        except Exception:  # noqa: BLE001 - already gone
            return True
        try:
            return win32event.WaitForSingleObject(h, int(timeout * 1000)) == win32event.WAIT_OBJECT_0
        finally:
            win32api.CloseHandle(h)

    def terminate_process(self, pid):
        import win32api, win32con
        try:
            h = win32api.OpenProcess(win32con.PROCESS_TERMINATE, False, pid)
            try:
                win32api.TerminateProcess(h, 1)
            finally:
                win32api.CloseHandle(h)
        except Exception:  # noqa: BLE001
            pass

    # --- the built-in SNMP service's configuration
    def read_ms_snmp(self):
        import winreg
        ms = {"service_exists": False, "status": None, "start_type": None,
              "communities": OrderedDict(), "permitted_managers": [],
              "sys_contact": None, "sys_location": None, "sys_services": None,
              "trap_destinations": [], "extension_agents": []}
        st = self.service_state(MS_SNMP_SERVICE)
        if st:
            ms.update(service_exists=True, status=st["status"], start_type=st["start_type"])
        view = winreg.KEY_READ | winreg.KEY_WOW64_64KEY

        def values(sub):
            try:
                with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, sub, 0, view) as k:
                    out, i = [], 0
                    while True:
                        try:
                            out.append(winreg.EnumValue(k, i)[:2])
                        except OSError:
                            return out
                        i += 1
            except OSError:
                return []

        base = MS_SNMP_PARAMS
        for n, v in values(base + r"\ValidCommunities"):
            try:
                ms["communities"][n] = int(v)
            except (TypeError, ValueError):
                pass
        ms["permitted_managers"] = [str(v) for _, v in values(base + r"\PermittedManagers")]
        agent = dict(values(base + r"\RFC1156Agent"))
        ms["sys_contact"] = agent.get("sysContact")
        ms["sys_location"] = agent.get("sysLocation")
        ms["sys_services"] = agent.get("sysServices")
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, base + r"\TrapConfiguration", 0, view) as k:
                i = 0
                while True:
                    try:
                        sub = winreg.EnumKey(k, i)
                    except OSError:
                        break
                    for _, v in values(base + r"\TrapConfiguration" + "\\" + sub):
                        ms["trap_destinations"].append(f"{sub} -> {v}")
                    i += 1
        except OSError:
            pass
        ms["extension_agents"] = [n for n, _ in values(base + r"\ExtensionAgents")]
        return ms

    # --- event source
    def register_event_source(self):
        import winreg
        with winreg.CreateKeyEx(winreg.HKEY_LOCAL_MACHINE, EVENT_KEY, 0,
                                winreg.KEY_WRITE | winreg.KEY_WOW64_64KEY) as k:
            # EventCreate.exe ships with Windows and resolves event ID 1 to
            # "%1", which is the single insertion string the agent writes.
            winreg.SetValueEx(k, "EventMessageFile", 0, winreg.REG_EXPAND_SZ,
                              r"%SystemRoot%\System32\EventCreate.exe")
            winreg.SetValueEx(k, "TypesSupported", 0, winreg.REG_DWORD, 7)

    def remove_event_source(self):
        import winreg
        try:
            winreg.DeleteKeyEx(winreg.HKEY_LOCAL_MACHINE, EVENT_KEY,
                               winreg.KEY_WOW64_64KEY, 0)
            return True
        except OSError:
            return False

    # --- firewall, through the Windows Firewall COM API (what the firewall
    # control panel and the NetSecurity cmdlets use underneath)
    def _fw(self):
        import pythoncom
        import win32com.client
        pythoncom.CoInitialize()
        return win32com.client.Dispatch("HNetCfg.FwPolicy2")

    def remove_firewall_rules(self, prefix):
        try:
            rules = self._fw().Rules
            names = {r.Name for r in rules if r.Name and r.Name.startswith(prefix)}
            for n in names:
                for _ in range(64):   # Remove takes one rule per call
                    if not any(r.Name == n for r in rules):
                        break
                    rules.Remove(n)
        except Exception:  # noqa: BLE001 - nothing to remove is not a failure
            pass

    def add_firewall_rule(self, name, description, protocol, port, remote):
        import win32com.client
        rule = win32com.client.Dispatch("HNetCfg.FWRule")
        rule.Name = name
        rule.Description = description
        rule.Protocol = protocol          # before ports: ports only exist for TCP/UDP
        if protocol == 1:
            rule.IcmpTypesAndCodes = "8:*"   # echo request
        if port is not None:
            rule.LocalPorts = str(port)
        rule.RemoteAddresses = ",".join(remote)
        rule.Direction = 1                # inbound
        rule.Action = 1                   # allow
        rule.Profiles = 0x7FFFFFFF        # all profiles
        rule.Enabled = True
        self._fw().Rules.Add(rule)

    # --- ACL
    def set_private_acl(self, path):
        import ntsecuritycon as con
        import win32security
        system = win32security.ConvertStringSidToSid("S-1-5-18")
        admins = win32security.ConvertStringSidToSid("S-1-5-32-544")
        dacl = win32security.ACL()
        for sid in (system, admins):
            dacl.AddAccessAllowedAceEx(win32security.ACL_REVISION_DS,
                                       con.OBJECT_INHERIT_ACE | con.CONTAINER_INHERIT_ACE,
                                       con.FILE_ALL_ACCESS, sid)
        # PROTECTED: inheritance from C:\ProgramData is cut, which is the point.
        win32security.SetNamedSecurityInfo(
            path, win32security.SE_FILE_OBJECT,
            win32security.DACL_SECURITY_INFORMATION
            | win32security.PROTECTED_DACL_SECURITY_INFORMATION
            | win32security.OWNER_SECURITY_INFORMATION,
            admins, None, dacl, None)

    # --- the rest
    def resolve_ipv4(self, name):
        return resolve_ipv4(name)

    def probe(self, packet, port):
        return udp_probe(packet, port)

    def sleep(self, seconds):
        time.sleep(seconds)

    def monotonic(self):
        return time.monotonic()


# ------------------------------------------------------------------ entry point

def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="jt-snmpd.exe", add_help=False)
    sub = p.add_subparsers(dest="action", required=True)
    c = sub.add_parser("configure", add_help=False)
    # Values arrive as --name=value, so a community that starts with "-" is
    # still a value rather than an option.
    c.add_argument("--management-networks", default="")
    c.add_argument("--community", default="")
    # Anything but "1" disables the built-in service, whatever the property
    # holds: a checkbox's property is either unset or CheckBoxValue.
    c.add_argument("--keep-ms-snmp", default="0")
    # Windows Installer's UI level: 2 = /qn, 3 = /qb, 4 = reduced, 5 = full.
    c.add_argument("--ui-level", default="")
    u = sub.add_parser("unconfigure", add_help=False)
    u.add_argument("--purge", default="0")
    return p


def main(argv: list[str], exe: str) -> int:
    opts = _parser().parse_args(argv)
    paths = Paths()
    log = Log(paths.log)
    try:
        win = Windows()
        if opts.action == "unconfigure":
            return unconfigure(opts.purge, paths, win, log)
        return configure(opts, paths, win, log, os.path.dirname(os.path.abspath(exe)))
    except Exception as exc:  # noqa: BLE001 - say why, then fail the action
        import traceback
        log(f"FAIL unexpected error: {exc!r}")
        for line in traceback.format_exc().splitlines():
            log(f"  {line}")
        return 1


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main(sys.argv[1:], sys.argv[0]))
