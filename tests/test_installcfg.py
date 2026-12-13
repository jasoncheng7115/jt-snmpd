"""The installer's configuration step runs inside jt-snmpd.exe, not PowerShell.

**Why this exists**

Until 1.1.3 the MSI ran `powershell.exe -ExecutionPolicy Bypass -File
msi-configure.ps1`, and that script stopped and disabled the built-in SNMP
service, added inbound firewall rules, changed service privileges and reset an
ACL. All of it is necessary. Together, launched from msiexec through PowerShell
under Bypass, it is the textbook shape of a malicious installer, and in 2026-10
Avast blocked the script on a customer machine as IDP.Generic.

So the same work moved into deploy/installcfg.py, run as `jt-snmpd.exe
configure` / `unconfigure`, through the Win32 API. The tests here hold the two
properties that change was for (no PowerShell, no child processes) and run the
whole configuration step end to end against a recording fake.

The individual decisions it inherited from the PowerShell version keep their own
test files: test_ms_snmp_takeover, test_installer_health_probe,
test_data_dir_migration, test_uninstall_purge, test_config_loading.
"""
from __future__ import annotations

import ast
import json
import re
from pathlib import Path

import pytest

from installcfg_fake import FakeWindows, installcfg, run_configure, run_unconfigure

ROOT = Path(__file__).resolve().parents[1]
SRC = (ROOT / "deploy" / "installcfg.py").read_text(encoding="utf-8")
TREE = ast.parse(SRC)
WXS = (ROOT / "packaging" / "wix" / "jt-snmpd.wxs").read_text(encoding="utf-8-sig")


# --- what the change was for ------------------------------------------------

def test_the_msi_no_longer_starts_powershell():
    code = re.sub(r"<!--.*?-->", "", WXS, flags=re.S)   # the history is in comments
    assert "powershell" not in code.lower(), "a custom action still starts PowerShell"
    assert ".ps1" not in code, "a custom action still names a script"


def test_both_custom_actions_run_the_installed_exe():
    for action, verb in (("ConfigureAgent", "configure"), ("UnconfigureAgent", "unconfigure")):
        m = re.search(r'<SetProperty Id="%s"\s+Value="([^"]*)"' % action, WXS)
        assert m, f"{action} has no command line"
        cmd = m.group(1)
        assert cmd.startswith("&quot;[INSTALLFOLDER]jt-snmpd.exe&quot; " + verb), cmd


def test_values_are_passed_as_single_name_value_arguments():
    """A community that begins with "-" must still arrive as a value. As
    `--community -x` argparse would take it for an option and the install would
    fail with a usage message nobody sees."""
    cmd = re.search(r'<SetProperty Id="ConfigureAgent"\s+Value="([^"]*)"', WXS).group(1)
    for prop, opt in (("MANAGEMENTNETWORKS", "management-networks"), ("COMMUNITY", "community"),
                      ("KEEPMSSNMP", "keep-ms-snmp"), ("UILevel", "ui-level")):
        assert f"&quot;--{opt}=[{prop}]&quot;" in cmd, f"{prop} is not passed as --{opt}=value"
    opts = installcfg._parser().parse_args(["configure", "--community=-starts-with-dash"])
    assert opts.community == "-starts-with-dash"


def test_installfolder_is_never_directly_before_a_closing_quote():
    """[INSTALLFOLDER] ends in a backslash, which escapes a quote that follows it."""
    assert "[INSTALLFOLDER]&quot;" not in re.sub(r"<!--.*?-->", "", WXS, flags=re.S)


def test_the_script_is_gone_from_the_package():
    assert not (ROOT / "packaging" / "msi-configure.ps1").exists()
    build = (ROOT / "packaging" / "build-msi.ps1").read_text(encoding="utf-8-sig")
    assert "msi-configure.ps1'" not in build and "c_msi_configure" not in build


def _imported_modules() -> set[str]:
    mods = set()
    for node in ast.walk(TREE):
        if isinstance(node, ast.Import):
            mods |= {a.name.split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module:
            mods.add(node.module.split(".")[0])
    return mods


def test_no_child_process_of_any_kind():
    """The point is that nothing here looks like a script host or a dropper: no
    PowerShell, no sc.exe, no netsh. So no process is started at all."""
    assert not _imported_modules() & {"subprocess", "multiprocessing"}
    calls = {ast.unparse(n.func) for n in ast.walk(TREE) if isinstance(n, ast.Call)}
    for banned in ("os.system", "os.popen", "os.startfile", "os.execv", "os.spawnv",
                   "win32api.ShellExecute", "win32process.CreateProcess"):
        assert banned not in calls, f"{banned} starts a process"
    # String constants other than docstrings: a command line would be one.
    docstrings = {id(n.body[0].value) for n in ast.walk(TREE)
                  if isinstance(n, (ast.Module, ast.FunctionDef, ast.ClassDef))
                  and n.body and isinstance(n.body[0], ast.Expr)
                  and isinstance(n.body[0].value, ast.Constant)}
    strings = [n.value.lower() for n in ast.walk(TREE)
               if isinstance(n, ast.Constant) and isinstance(n.value, str)
               and id(n) not in docstrings]
    assert strings, "found no string constants; the scan is broken"
    for tool in ("powershell", "sc.exe", "netsh", "cmd.exe"):
        assert not [s for s in strings if tool in s], f"a string names {tool}"


def test_the_agent_dispatches_both_actions_before_reading_its_config():
    agent = (ROOT / "deploy" / "jt_agent.py").read_text(encoding="utf-8")
    main = agent[agent.index('if __name__ == "__main__":'):]
    i = main.index('("configure", "unconfigure")')
    first_call = re.search(r"^\s+load_config\(\)\s*$", main, re.M).start()
    assert i < first_call, (
        "configure must run before load_config(): it is what writes the file")
    assert "installcfg.main(sys.argv[1:], sys.executable)" in main


def test_the_selftest_imports_what_the_configure_step_needs():
    """Lazily imported modules are invisible to PyInstaller's analysis. The build
    gate runs --selftest, so that is where a missing one has to surface."""
    agent = (ROOT / "deploy" / "jt_agent.py").read_text(encoding="utf-8")
    st = agent[agent.index("def selftest"):agent.index("def _usm_cli")]
    build = (ROOT / "packaging" / "build-exe.ps1").read_text(encoding="utf-8-sig")
    # Everything the Windows layer imports: that is the part that only runs on
    # the target machine, so the only part a missing module could hide in.
    win_cls = next(n for n in TREE.body if isinstance(n, ast.ClassDef) and n.name == "Windows")
    lazily = set()
    for node in ast.walk(win_cls):
        if isinstance(node, ast.FunctionDef):
            for sub in ast.walk(node):
                if isinstance(sub, ast.Import):
                    lazily |= {a.name for a in sub.names}
    assert lazily, "found no lazy imports; the scan is broken"
    for mod in sorted(lazily):
        assert f'"{mod}"' in st, f"--selftest does not import {mod}"
        if mod != "winreg":   # part of the standard library PyInstaller always sees
            assert f'"--hidden-import", "{mod}"' in build, f"{mod} is not a hidden import"
    assert '"--hidden-import", "installcfg"' in build


def test_the_exe_gate_covers_every_module_not_just_the_entry_script():
    build = (ROOT / "packaging" / "build-exe.ps1").read_text(encoding="utf-8-sig")
    i = build.index("$srcTime =")
    assert "-Filter *.py" in build[i:i + 200], (
        "an edit to installcfg.py alone would let a stale exe through")


# --- the agent process is found by PID, never by name -------------------------

def test_the_previous_agent_is_stopped_by_its_pid(tmp_path):
    """The PowerShell version killed every process called jt-snmpd that was
    still alive after the stop. This code now runs as jt-snmpd.exe, so the same
    rule would kill the installer step itself."""
    win = FakeWindows(agent={"status": "Running", "start_type": "Automatic", "pid": 4242})
    rc, _, _ = run_configure(tmp_path, win, "--community=c", "--management-networks=10.0.0.0/24")
    assert rc == 0
    assert ("wait_process_exit", 4242) in win.calls
    assert "Get-Process" not in SRC.split("def stop_agent_service")[1].split("def unconfigure")[0]


def test_our_own_pid_is_never_waited_on_or_killed(tmp_path, monkeypatch):
    import os
    win = FakeWindows(agent={"status": "Stopped", "start_type": "Automatic", "pid": os.getpid()})
    installcfg.stop_agent_service(win, installcfg.Log(None))
    assert not [c for c in win.calls if c[0] in ("wait_process_exit", "terminate_process")]


# --- end to end ---------------------------------------------------------------

def test_a_first_install_does_everything_in_order(tmp_path):
    win = FakeWindows(ms_snmp={"status": "Running", "start_type": "Automatic", "pid": 900},
                      ms_cfg={"communities": {"lab-ro": 4}})
    rc, paths, log = run_configure(tmp_path, win, "--management-networks=10.0.0.0/24",
                                   "--ui-level=2")
    assert rc == 0, log.lines
    order = [c[0] for c in win.calls if c[0] in (
        "set_private_acl", "set_start_type", "install_service", "register_event_source",
        "add_firewall_rule", "start_service", "probe")]
    assert order.index("set_private_acl") < order.index("install_service")
    assert order.index("set_start_type") < order.index("install_service"), (
        "the built-in service has to let go of UDP/161 before ours starts")
    assert order.index("add_firewall_rule") < order.index("start_service") < order.index("probe")
    cfg = json.loads(Path(paths.config).read_text(encoding="utf-8"))
    assert cfg["community"] == "lab-ro" and cfg["allowed_networks"] == ["10.0.0.0/24"]
    assert win.services["SNMP"]["start_type"] == "Disabled"
    assert win.firewall["jt-snmpd (UDP 161)"] == {"protocol": 17, "port": 161,
                                                   "remote": ["10.0.0.0/24"]}
    assert win.firewall["jt-snmpd (ICMPv4)"]["protocol"] == 1
    assert ("set_recovery", "jt-snmpd") in win.calls
    assert ("set_privileges", "jt-snmpd") in win.calls
    assert log.lines[-1] == "=== configuration complete ==="
    assert "installation mode: silent (/qn)" in log.lines


def test_the_firewall_rule_follows_the_configured_port(tmp_path):
    """The PowerShell version opened 161 whatever port was configured, so a site
    that had moved the agent kept a rule for a port nobody listened on."""
    data = tmp_path / "ProgramData" / "jt-snmpd"
    data.mkdir(parents=True)
    (data / "config.json").write_text(json.dumps(
        {"community": "c", "allowed_networks": ["10.0.0.0/24"], "port": 1161}))
    win = FakeWindows()
    rc, _, _ = run_configure(tmp_path, win)
    assert rc == 0
    assert win.firewall["jt-snmpd (UDP 161)"]["port"] == 1161
    assert win.probes[-1][1] == 1161


def test_a_failing_health_check_fails_the_action(tmp_path):
    win = FakeWindows(probe_ok=False)
    rc, _, log = run_configure(tmp_path, win, "--community=c", "--management-networks=10.0.0.0/24")
    assert rc == 1
    assert log.lines[-1].startswith("FAIL the service started but did not answer")
    assert 10 <= win.clock <= 32, "the health check has to keep trying for about 30 seconds"


def test_a_missing_exe_fails_before_touching_anything(tmp_path):
    win = FakeWindows(agent={"status": "Running", "start_type": "Automatic", "pid": 7})
    opts = installcfg._parser().parse_args(["configure", "--community=c"])
    paths = installcfg.Paths(str(tmp_path / "ProgramData"))
    rc = installcfg.configure(opts, paths, win, installcfg.Log(None), str(tmp_path / "nowhere"))
    assert rc == 1 and win.calls == []


def test_unexpected_errors_are_logged_and_fail_the_action(tmp_path, monkeypatch):
    """A traceback to a console nobody sees would leave 1603 as the only clue."""
    class Boom(FakeWindows):
        def read_ms_snmp(self):
            raise RuntimeError("registry exploded")
    monkeypatch.setattr(installcfg, "Windows", lambda: Boom())
    real = installcfg.Paths(str(tmp_path / "ProgramData"))
    monkeypatch.setattr(installcfg, "Paths", lambda: real)
    exe = tmp_path / "Program Files" / "jt-snmpd" / "jt-snmpd.exe"
    exe.parent.mkdir(parents=True)
    exe.write_bytes(b"MZ")
    rc = installcfg.main(["configure", "--community=c"], str(exe))
    assert rc == 1
    log = (tmp_path / "ProgramData" / "jt-snmpd" / "logs" / "msi-configure.log").read_text()
    assert "FAIL unexpected error: RuntimeError('registry exploded')" in log


def test_uninstall_end_to_end(tmp_path):
    win = FakeWindows(ms_snmp={"status": "Running", "start_type": "Automatic", "pid": 900},
                      ms_cfg={"communities": {"lab-ro": 4}})
    assert run_configure(tmp_path, win, "--management-networks=10.0.0.0/24")[0] == 0
    rc, paths, log = run_unconfigure(tmp_path, win)
    assert rc == 0
    assert "jt-snmpd" not in win.services
    assert win.firewall == {}
    assert win.services["SNMP"]["start_type"] == "Automatic"
    assert win.services["SNMP"]["status"] == "Running"
    assert not win.event_source
    assert Path(paths.config).exists(), "the data directory is kept unless PURGE=1"
    assert log.lines[-1] == "=== uninstall complete ==="


def test_the_log_keeps_its_name_and_place():
    """Test scripts, documentation and field engineers all look here."""
    p = installcfg.Paths(r"C:\ProgramData")
    assert p.log.replace("/", "\\").endswith(r"jt-snmpd\logs\msi-configure.log")


@pytest.mark.parametrize("level,name", [("2", "silent (/qn)"), ("3", "basic (/qb)"),
                                        ("5", "full UI"), ("", "unknown ()")])
def test_ui_level_names(level, name):
    assert installcfg.ui_level_name(level) == name
