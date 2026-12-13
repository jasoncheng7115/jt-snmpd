"""The platform module must answer without WMI and without starting a process.

**What happened**

A Windows 11 laptop, 2026-12-12, jt-snmpd 1.1.3. An ETW trace of the process showed its
three thread-pool workers failing NtWaitForWorkViaWorkerFactory with
STATUS_OBJECT_TYPE_MISMATCH on every call and retrying without pause, about
three processors for hours: the pool's handle number had come to name another
kind of object, which is what closing someone else's handle does.

The candidate in this process that closes handles it does not own is CPython's
_wmi.exec_query (PC/_wmimodule.cpp, unchanged up to main): its query state is
a struct on the caller's stack, the caller gives up after a second when WMI is
slow (as at boot, where this start took 59 s) and returns, and the thread it
started later calls SetEvent and CloseHandle through a pointer into that dead
frame. pysnmp reaches it through platform.node() -> uname(), which makes two
WMI queries. jt-snmpd's own handles are each opened and closed once in a
finally block.

Reproduced on the same laptop on 2026-12-13 with the same CPython and pysnmp: holding
the Winmgmt service up for 0.8 s while SnmpEngine() ran made both queries time
out, and under the strict-handle-check mitigation the process died with
STATUS_INVALID_HANDLE 15 times out of 15, raised by a thread that started in
_wmi.pyd. With WMI not held up, 0 of 5; with this fix, 0 of 15 and no queries.

The fix has two halves: the build leaves _wmi out of the package, and the
agent makes platform answer from its non-WMI sources, cutting the one that
would run `cmd /c ver` instead. These tests run CPython's own Windows code
path in platform.py (os.uname removed, sys.platform set to win32) with both
routes turned into tripwires.
"""
from __future__ import annotations

import ast
import os
import platform
import sys
from collections import namedtuple
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
AGENT_SRC = (ROOT / "deploy" / "jt_agent.py").read_text(encoding="utf-8")
BUILD_SRC = (ROOT / "packaging" / "build-exe.ps1").read_text(encoding="utf-8-sig")
TREE = ast.parse(AGENT_SRC)


def _fix():
    node = next(n for n in TREE.body if isinstance(n, ast.FunctionDef) and n.name == "_keep_platform_off_wmi")
    ns: dict = {}
    exec(compile(ast.Module(body=[node], type_ignores=[]), "jt_agent.py", "exec"), ns)
    return ns["_keep_platform_off_wmi"]


class _WinVer(namedtuple("_WinVer", "major minor build platform_id service_pack")):
    """What sys.getwindowsversion() returns: a tuple with named extras."""
    service_pack_major = 0
    service_pack_minor = 0
    product_type = 1
    platform_version = (10, 0, 26200)


@pytest.fixture
def win(monkeypatch):
    """platform.py taking its Windows path, with WMI and `ver` as tripwires
    and every cache it keeps restored afterwards."""
    monkeypatch.setattr(platform, "_uname_cache", None)
    monkeypatch.setattr(platform, "_platform_cache", {})
    monkeypatch.delattr(os, "uname", raising=False)
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(sys, "getwindowsversion",
                        lambda: _WinVer(10, 0, 26200, 2, ""), raising=False)
    monkeypatch.setenv("PROCESSOR_ARCHITECTURE", "AMD64")
    monkeypatch.delenv("PROCESSOR_ARCHITEW6432", raising=False)
    monkeypatch.setenv("PROCESSOR_IDENTIFIER", "Intel64 Family 6 Model 78 Stepping 3, GenuineIntel")

    def wmi(*a, **k):
        raise AssertionError("WMI was queried")
    monkeypatch.setattr(platform, "_wmi_query", wmi, raising=False)

    def ver(*a, **k):
        raise AssertionError("`cmd /c ver` was started")
    monkeypatch.setattr(platform, "_syscmd_ver", ver)
    return platform


def test_without_the_fix_platform_does_reach_wmi(win):
    """Otherwise the tests below would prove nothing."""
    with pytest.raises(AssertionError, match="WMI"):
        win.node()


def test_everything_platform_offers_answers_without_wmi_or_a_process(win):
    assert _fix()(win) is True
    assert win.node(), "this is the call pysnmp makes"
    u = win.uname()
    assert (u.system, u.release, u.version, u.machine) == ("Windows", "11", "10.0.26200", "AMD64")
    assert u.processor == os.environ["PROCESSOR_IDENTIFIER"]
    assert win.win32_ver()[:2] == ("11", "10.0.26200")
    assert win.platform().startswith("Windows-11-10.0.26200")
    assert win.machine() == "AMD64"


def test_a_32_bit_process_on_64_bit_windows_reports_the_machine(win, monkeypatch):
    monkeypatch.setenv("PROCESSOR_ARCHITECTURE", "x86")
    monkeypatch.setenv("PROCESSOR_ARCHITEW6432", "AMD64")
    _fix()(win)
    assert win.machine() == "AMD64"


@pytest.mark.parametrize("missing", ["_wmi_query", "_syscmd_ver"])
def test_a_differently_laid_out_platform_is_reported_not_crashed_on(missing):
    mod = type(sys)("platform")
    mod._wmi_query = mod._syscmd_ver = object()
    delattr(mod, missing)
    assert _fix()(mod) is False


def test_the_fix_runs_before_anything_imports_pysnmp():
    body = TREE.body
    call = next(i for i, n in enumerate(body) if isinstance(n, ast.If)
                and "_keep_platform_off_wmi(" in ast.unparse(n))
    first_pysnmp = next(i for i, n in enumerate(body) if isinstance(n, ast.ImportFrom)
                        and (n.module or "").startswith("pysnmp"))
    assert call < first_pysnmp
    local = {"usm", "preauth", "diskhealth", "sensors", "smbios", "smartjson", "installcfg"}
    for n in body[:call]:
        if isinstance(n, (ast.Import, ast.ImportFrom)):
            names = {a.name.split(".")[0] for a in n.names} | {(getattr(n, "module", "") or "").split(".")[0]}
            assert not names & (local | {"pysnmp", "pyasn1"}), \
                f"{ast.unparse(n)} could pull pysnmp in before the fix"


def test_the_result_is_logged_at_start():
    assert 'log(f"platform module kept off WMI and processes: {_PLATFORM_OFF_WMI}"' in AGENT_SRC


def test_the_package_leaves_wmi_out_and_the_build_checks_it():
    assert '"--exclude-module", "_wmi"' in BUILD_SRC
    i = BUILD_SRC.index('-Filter "_wmi*"')
    assert "exit 1" in BUILD_SRC[i:i + 300], "a package that still has _wmi must fail the build"
    assert BUILD_SRC.index('-Filter "_wmi*"') < BUILD_SRC.index("& $exe --selftest")


def test_the_selftest_fails_a_package_that_carries_wmi():
    src = AGENT_SRC[AGENT_SRC.index("def selftest("):]
    src = src[:src.index("SELFTEST_OK")]
    assert 'find_spec("_wmi") is not None' in src
    assert "if not _PLATFORM_OFF_WMI:" in src
    assert "platform.node()" in src, "the call pysnmp makes has to answer in the built exe"


def test_the_cut_ver_keeps_its_contract(win):
    """_syscmd_ver returns the defaults it was given when `ver` tells it
    nothing; uname() relies on that to still report "Windows"."""
    _fix()(win)
    assert win._syscmd_ver("win32", "r", "v") == ("win32", "r", "v")
