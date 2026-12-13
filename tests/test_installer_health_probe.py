"""The installer's health check must speak whatever the agent is configured to.

**Why this file exists**

1.1.1 made machines with `v3_only` set impossible to upgrade. The installer ends
by proving the service does not just start but actually answers SNMP -- a good
check, and the reason a whole class of "alive but dead" installs gets caught.
It did that with a hand-built SNMPv2c GET. On a host that had taken the security
advice and refused v2c, nothing answered, the custom action failed, and Windows
Installer rolled the entire transaction back. `msiexec` exit 1603, every time,
on exactly the sites that had been most careful.

The defect was older than 1.1.1 but unreachable: until then an upgrade **reset**
`v3_only` to false, and the reset happened before the probe, so the probe always
had v2c to talk to. 1.1.1's fix -- preserving operator settings across an
upgrade -- is what made the older bug reachable. Two changes that are each
correct can still combine into a failure, and neither one's tests would show it.

The replacement probe for that case is an SNMPv3 engine discovery: an empty user
name at noAuthNoPriv, which RFC 3414 requires an agent to answer with a report
PDU before any credential has been presented. It needs no account, so it works
on a machine whose SNMPv3 users the installer has never seen, and it is still a
real round trip rather than a look at the service state.

Measured on a live agent before this was written: under `v3_only`, the v2c probe
gets nothing and the discovery probe is answered.

The configure step is now deploy/installcfg.py rather than a PowerShell script,
so these run it, and decode the probes with the same pyasn1 the agent answers
with, instead of reading byte literals out of a script. They pin:

  1. the probe is chosen from the configuration, not fixed at v2c
  2. a v3-only host is probed with something that does not need a community
  3. the port comes from the configuration too -- a host moved off 161 failed
     the check for the same reason
  4. the check still fails closed
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from pyasn1.codec.ber import decoder
from pysnmp.proto.api import v2c
from pysnmp.proto.mpmod.rfc3412 import SNMPv3Message
from pysnmp.proto.secmod.rfc3414.service import UsmSecurityParameters

from installcfg_fake import FakeWindows, installcfg, run_configure

NETS = "--management-networks=10.0.0.0/24"


def _existing(tmp_path, **cfg):
    d = tmp_path / "ProgramData" / "jt-snmpd"
    d.mkdir(parents=True)
    (d / "config.json").write_text(json.dumps(cfg))


def test_the_probe_depends_on_v3_only(tmp_path):
    """The whole defect in one assertion: a single unconditional v2c probe."""
    _existing(tmp_path, community="c", allowed_networks=["10.0.0.0/24"], v3_only=True)
    win = FakeWindows()
    rc, _, log = run_configure(tmp_path, win)
    assert rc == 0
    assert ("health check: SNMPv3 engine discovery (v3_only is set, so there is no "
            "v2c to ask) on 127.0.0.1:161") in log.lines
    assert win.probes[-1][0] == installcfg.v3_discovery_packet()


def test_a_v2c_host_is_probed_with_its_own_community(tmp_path):
    win = FakeWindows()
    rc, _, _ = run_configure(tmp_path, win, "--community=probe-me", NETS)
    assert rc == 0
    msg, _ = decoder.decode(win.probes[-1][0], asn1Spec=v2c.Message())
    assert bytes(msg["community"]) == b"probe-me"
    assert int(msg["version"]) == 1, "SNMPv2c"
    vb = msg["data"]["get-request"]["variable-bindings"][0]
    assert tuple(vb["name"]) == (1, 3, 6, 1, 2, 1, 1, 3, 0), "sysUpTime.0"


def test_a_v3_only_host_is_probed_without_a_community():
    """The v3_only branch must not need a community: that is the one thing the
    host has refused to accept."""
    packet, _ = installcfg.choose_probe({"v3_only": True}, "secret-community")
    assert b"secret-community" not in packet


def test_the_discovery_probe_carries_no_credentials():
    """An engine discovery is answerable precisely because it is empty. If this
    grows a user name or an engine ID it stops being a discovery and starts
    needing an account the installer does not have."""
    msg, rest = decoder.decode(installcfg.v3_discovery_packet(), asn1Spec=SNMPv3Message())
    assert rest == b""
    hdr = msg["msgGlobalData"]
    assert int(hdr["msgSecurityModel"]) == 3, "msgSecurityModel must be USM (3)"
    assert bytes(hdr["msgFlags"]) == b"\x04", "msgFlags must be reportable, noAuthNoPriv"
    usm, _ = decoder.decode(bytes(msg["msgSecurityParameters"]),
                            asn1Spec=UsmSecurityParameters())
    for field in ("msgAuthoritativeEngineId", "msgUserName",
                  "msgAuthenticationParameters", "msgPrivacyParameters"):
        assert bytes(usm[field]) == b"", f"{field} must be empty"


def test_a_long_community_is_still_well_formed():
    """The PowerShell version wrote every length as one byte, which is wrong
    above 127. Proper BER lengths here, checked by decoding."""
    msg, rest = decoder.decode(installcfg.v2c_get_packet("x" * 300), asn1Spec=v2c.Message())
    assert rest == b"" and len(bytes(msg["community"])) == 300


def test_the_port_is_not_hardcoded(tmp_path):
    """Same failure, different setting. A host moved off 161 was probed on 161
    and rolled back for it."""
    _existing(tmp_path, community="c", allowed_networks=["10.0.0.0/24"], port=2161)
    win = FakeWindows()
    assert run_configure(tmp_path, win)[0] == 0
    assert {port for _, port in win.probes} == {2161}


def test_the_check_still_fails_closed(tmp_path):
    """The point of the check is that it can fail the installation. A probe made
    permissive enough to always pass would be worse than none, because the log
    would then assert something nobody verified."""
    win = FakeWindows(probe_ok=False)
    rc, _, _ = run_configure(tmp_path, win, "--community=c", NETS)
    assert rc == 1


def test_a_service_that_never_reaches_running_fails_too(tmp_path):
    class NeverRuns(FakeWindows):
        def start_service(self, name):
            self._rec("start_service", name)
    win = NeverRuns()
    rc, _, _ = run_configure(tmp_path, win, "--community=c", NETS)
    assert rc == 1
    assert not win.probes, "a stopped service must not be probed into a pass"


def test_the_community_already_on_the_machine_is_kept(tmp_path):
    """A repair, and an upgrade deployed without properties, supply no
    COMMUNITY. Before this, the community was then taken from the built-in SNMP
    service and written over the one in config.json, so the agent came back
    answering a community the poller does not know.

    Every check still passed -- the service runs, the loopback probe uses the
    new value, msiexec returns 0 -- and the machine quietly stopped being
    monitored. Measured on a real machine, where a repair replaced a working
    community with a stale one left in the built-in service by an earlier test.

    The order that has to hold: the property the operator passed, then what the
    machine is already using, then what the built-in service can lend."""
    log = installcfg.Log(None)
    builtin = {"stale": 4}
    assert installcfg.decide_community("passed", {"community": "mine"}, builtin, log) == "passed"
    assert installcfg.decide_community("", {"community": "mine"}, builtin, log) == "mine"
    assert installcfg.decide_community("", None, builtin, log) == "stale"
    assert installcfg.decide_community("", {}, {}, log) is None


def test_the_networks_already_on_the_machine_are_kept():
    """The community's twin. A repair replaced the configured management
    networks with the built-in service's PermittedManagers: observed on a domain
    controller where a graphical upgrade set 192.0.2.0/24 and the repair that
    followed put back two single addresses. The agent then answers a narrower
    set than the operator chose, and whichever poller falls outside it sees a
    host that has stopped responding."""
    log, resolve = installcfg.Log(None), {"nms": "10.1.1.1"}.get
    have = {"allowed_networks": ["192.0.2.0/24"]}
    pm = ["10.0.0.5", "nms", "gone"]
    assert installcfg.decide_networks("10.0.0.0/8; 10.9.9.9", have, pm, resolve, log) == \
        ["10.0.0.0/8", "10.9.9.9"]
    assert installcfg.decide_networks("", have, pm, resolve, log) == ["192.0.2.0/24"]
    assert installcfg.decide_networks("", None, pm, resolve, log) == ["10.0.0.5", "10.1.1.1"]
    assert "[!] PermittedManagers 'gone' could not be resolved; not added to the ACL" in log.lines
    assert installcfg.decide_networks("", None, [], resolve, log) == []


def test_the_existing_configuration_is_read_before_either_decision(tmp_path):
    """COMMUNITY can be supplied while MANAGEMENTNETWORKS is not. If the
    existing file is only consulted for the community, the networks silently
    skip preservation in exactly that case."""
    _existing(tmp_path, community="old", allowed_networks=["192.0.2.0/24"])
    win = FakeWindows(ms_snmp={"status": "Stopped", "start_type": "Disabled", "pid": 0},
                      ms_cfg={"permitted_managers": ["10.0.0.5"]})
    rc, paths, _ = run_configure(tmp_path, win, "--community=new")
    assert rc == 0
    cfg = json.loads(Path(paths.config).read_text())
    assert cfg["community"] == "new"
    assert cfg["allowed_networks"] == ["192.0.2.0/24"]


def test_no_networks_from_anywhere_refuses(tmp_path):
    """Deny by default, never Any/Any."""
    win = FakeWindows()
    rc, _, log = run_configure(tmp_path, win, "--community=c")
    assert rc == 1
    assert log.lines[-1].startswith("FAIL no management networks were supplied")
