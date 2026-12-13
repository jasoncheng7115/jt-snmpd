"""A recording stand-in for installcfg.Windows, so the installer's configuration
step can be run end to end on Linux.

It models only what the configuration step can observe: service state, the
built-in SNMP service's registry settings, firewall rules, the event source, and
whether the loopback probe is answered. Every call is recorded in order, so a
test can assert not only what happened but in which order.
"""
from __future__ import annotations

import copy
import sys
from collections import OrderedDict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "deploy"))

import installcfg  # noqa: E402


class FakeWindows:
    def __init__(self, *, ms_snmp=None, ms_cfg=None, agent=None, probe_ok=True,
                 disable_blocked=False, resolve=None):
        # name -> {"status", "start_type", "pid"}
        self.services: dict[str, dict] = {}
        if ms_snmp:
            self.services["SNMP"] = dict(ms_snmp)
        if agent:
            self.services["jt-snmpd"] = dict(agent)
        self.ms_cfg = ms_cfg or {}
        self.probe_ok = probe_ok
        self.disable_blocked = disable_blocked
        self.resolve = resolve or {}
        self.calls: list[tuple] = []
        self.firewall: dict[str, dict] = {}
        self.event_source = False
        self.acl: list[str] = []
        self.clock = 0.0
        self.probes: list[tuple[bytes, int]] = []

    def _rec(self, *call):
        self.calls.append(call)

    def names(self) -> list[str]:
        return [c[0] for c in self.calls]

    # services
    def service_state(self, name):
        s = self.services.get(name)
        return copy.deepcopy(s) if s else None

    def stop_service(self, name, timeout=30):
        self._rec("stop_service", name)
        if name in self.services and not (name == "SNMP" and self.disable_blocked):
            self.services[name]["status"] = "Stopped"

    def start_service(self, name):
        self._rec("start_service", name)
        if name not in self.services:
            raise OSError(f"service {name} does not exist")
        self.services[name]["status"] = "Running"

    def delete_service(self, name):
        self._rec("delete_service", name)
        self.services.pop(name, None)

    def set_start_type(self, name, start_type):
        self._rec("set_start_type", name, start_type)
        if name in self.services and not (name == "SNMP" and self.disable_blocked):
            self.services[name]["start_type"] = start_type

    def install_service(self, name, display, exe):
        self._rec("install_service", name, exe)
        self.services[name] = {"status": "Stopped", "start_type": "Automatic",
                               "pid": 0, "binary": f'"{exe}"'}

    def set_description(self, name, text):
        self._rec("set_description", name, text)

    def set_recovery(self, name):
        self._rec("set_recovery", name)

    def set_privileges(self, name):
        self._rec("set_privileges", name)

    def service_config(self, name):
        return {"start_mode": "Auto", "start_name": "LocalSystem",
                "binary_path": self.services[name].get("binary", '""')}

    # processes
    def wait_process_exit(self, pid, timeout):
        self._rec("wait_process_exit", pid)
        return True

    def terminate_process(self, pid):
        self._rec("terminate_process", pid)

    # the built-in service's registry
    def read_ms_snmp(self):
        st = self.services.get("SNMP")
        return {
            "service_exists": st is not None,
            "status": st["status"] if st else None,
            "start_type": st["start_type"] if st else None,
            "communities": OrderedDict(self.ms_cfg.get("communities", {})),
            "permitted_managers": list(self.ms_cfg.get("permitted_managers", [])),
            "sys_contact": self.ms_cfg.get("sys_contact"),
            "sys_location": self.ms_cfg.get("sys_location"),
            "sys_services": self.ms_cfg.get("sys_services"),
            "trap_destinations": list(self.ms_cfg.get("trap_destinations", [])),
            "extension_agents": list(self.ms_cfg.get("extension_agents", [])),
        }

    # event source
    def register_event_source(self):
        self._rec("register_event_source")
        self.event_source = True

    def remove_event_source(self):
        self._rec("remove_event_source")
        had, self.event_source = self.event_source, False
        return had

    # firewall
    def remove_firewall_rules(self, prefix):
        self._rec("remove_firewall_rules", prefix)
        for n in [n for n in self.firewall if n.startswith(prefix)]:
            del self.firewall[n]

    def add_firewall_rule(self, name, description, protocol, port, remote):
        self._rec("add_firewall_rule", name)
        self.firewall[name] = {"protocol": protocol, "port": port, "remote": list(remote)}

    # ACL
    def set_private_acl(self, path):
        self._rec("set_private_acl", path)
        self.acl.append(path)

    # the rest
    def resolve_ipv4(self, name):
        return self.resolve.get(name)

    def probe(self, packet, port):
        self._rec("probe", port)
        self.probes.append((packet, port))
        return self.probe_ok

    def sleep(self, seconds):
        self.clock += seconds

    def monotonic(self):
        return self.clock


def make_install_dir(tmp_path: Path) -> Path:
    d = tmp_path / "Program Files" / "jt-snmpd"
    d.mkdir(parents=True)
    (d / "jt-snmpd.exe").write_bytes(b"MZ")
    return d


def run_configure(tmp_path: Path, win: FakeWindows, *args: str):
    """Run `jt-snmpd.exe configure <args>` against a temporary ProgramData."""
    opts = installcfg._parser().parse_args(["configure", *args])
    paths = installcfg.Paths(str(tmp_path / "ProgramData"))
    log = installcfg.Log(paths.log)
    install_dir = tmp_path / "Program Files" / "jt-snmpd"
    if not install_dir.exists():
        make_install_dir(tmp_path)
    rc = installcfg.configure(opts, paths, win, log, str(install_dir))
    return rc, paths, log


def run_unconfigure(tmp_path: Path, win: FakeWindows, purge: str = "0"):
    paths = installcfg.Paths(str(tmp_path / "ProgramData"))
    log = installcfg.Log(paths.log)
    rc = installcfg.unconfigure(purge, paths, win, log)
    return rc, paths, log
