"""One receive error must not leave the agent deaf.

**What happened**

.154, 2026-11-25. The service was Running, the process held UDP/161, the host
firewall counted every packet arriving for it, and nothing was answered -- not
even on loopback, which bypasses the firewall and the pre-auth gate. It had
worked for twenty-nine hours after boot and stopped without writing a line.

py-spy on the live process showed a healthy event loop idling in
IocpProactor._poll and no thread stuck anywhere. Nothing was waiting for a
datagram any more.

CPython 3.12's _ProactorDatagramTransport._loop_reading, on an OSError while
completing a receive, calls error_received() and returns **without queueing
the next receive**. pysnmp does not override error_received and asyncio's
default does nothing, so the socket goes deaf in silence. The usual OSError on
Windows is WSAECONNRESET: a reply sent to a manager that had already closed its
port comes back as ICMP port unreachable and is reported on the next receive.

These tests drive CPython's own transport class with a fake proactor, which is
the code that failed, rather than a model of it.
"""
from __future__ import annotations

import ast
import asyncio
import socket
import sys
import threading
from asyncio import proactor_events
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
AGENT_SRC = (ROOT / "deploy" / "jt_agent.py").read_text(encoding="utf-8")
TREE = ast.parse(AGENT_SRC)
sys.path.insert(0, str(ROOT / "deploy"))


def _function(name: str):
    """Load one module-level function from jt_agent.py, which cannot be
    imported on Linux (it imports winreg)."""
    node = next(n for n in TREE.body if isinstance(n, ast.FunctionDef) and n.name == name)
    ns = {"asyncio": asyncio}
    exec(compile(ast.Module(body=[node], type_ignores=[]), "jt_agent.py", "exec"), ns)
    return ns[name]


def _class_source(name: str) -> str:
    node = next(n for n in TREE.body if isinstance(n, ast.ClassDef) and n.name == name)
    return ast.unparse(node)


class FakeProactor:
    """Hands out one future per receive; the test decides how each completes."""

    def __init__(self):
        self.reads: list[asyncio.Future] = []

    def recvfrom(self, sock, n):
        fut = asyncio.get_event_loop().create_future()
        self.reads.append(fut)
        return fut

    def sendto(self, sock, data, addr=None):
        fut = asyncio.get_event_loop().create_future()
        fut.set_result(len(data))
        return fut


class Proto(asyncio.DatagramProtocol):
    def __init__(self, rearm=None):
        self.got, self.errors, self.rearm = [], [], rearm

    def connection_made(self, t):
        self.transport = t

    def datagram_received(self, data, addr):
        self.got.append(data)

    def error_received(self, exc):
        self.errors.append(exc)
        if self.rearm:
            self.rearm(self.transport)


def _drive(coro):
    """Run on a selector loop on every platform.

    The fake proactor replaces loop._proactor. On Windows the default loop is
    itself a proactor loop, so the fake would also be handed the loop's own
    self-pipe reads and its close(), and the test would fail on Windows only.
    """
    with asyncio.Runner(loop_factory=asyncio.SelectorEventLoop) as runner:
        return runner.run(coro)


async def _run(proto):
    loop = asyncio.get_running_loop()
    loop._proactor = FakeProactor()
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind(("127.0.0.1", 0))
    t = proactor_events._ProactorDatagramTransport(loop, sock, proto)
    for _ in range(3):
        await asyncio.sleep(0)
    p = loop._proactor

    def complete(result):
        fut = p.reads[-1]
        if isinstance(result, BaseException):
            fut.set_exception(result)
        else:
            fut.set_result(result)

    complete((b"one", ("192.0.2.1", 50000)))
    for _ in range(3):
        await asyncio.sleep(0)
    complete(ConnectionResetError(10054, "WSAECONNRESET"))
    for _ in range(5):
        await asyncio.sleep(0)
    pending_after_error = bool(p.reads) and not p.reads[-1].done()
    if pending_after_error:
        complete((b"two", ("192.0.2.1", 50001)))
        for _ in range(3):
            await asyncio.sleep(0)
    t.close()
    await asyncio.sleep(0)
    sock.close()
    return pending_after_error


def test_cpython_stops_receiving_after_one_error_without_the_fix():
    """The failure, reproduced on CPython's own class. If a future Python stops
    doing this, the test says so, and the workaround can be reconsidered."""
    proto = Proto(rearm=None)
    pending = _drive(_run(proto))
    assert proto.got == [b"one"] and len(proto.errors) == 1
    assert not pending, (
        "CPython now queues the next receive after an error by itself; "
        "_rearm_proactor_reading may no longer be needed")


def test_the_agent_keeps_receiving_after_an_error():
    rearm = _function("_rearm_proactor_reading")
    proto = Proto(rearm=rearm)
    pending = _drive(_run(proto))
    assert pending, "no receive was queued after the error: the agent would go deaf"
    assert proto.got == [b"one", b"two"]


def test_rearm_does_nothing_on_a_transport_that_reads_by_itself():
    """The selector loop keeps reading after an error, and the transport is
    closing on shutdown: neither may be touched."""
    rearm = _function("_rearm_proactor_reading")

    class Selectorish:
        def is_closing(self):
            return False
    assert rearm(Selectorish()) is False
    assert rearm(None) is False


def test_the_transport_routes_errors_into_the_rearm():
    src = _class_source("GatedUdpTransport")
    assert "def error_received(self, exc):" in src
    body = src[src.index("def error_received"):]
    assert "_rearm_proactor_reading(self.transport)" in body
    assert "log(" in body, "a receive error has to leave a trace, rate-limited"
    assert "def connection_made(self, transport):" in src
    assert "_disable_udp_connreset(transport)" in src
    assert "super().connection_made(transport)" in src, \
        "pysnmp's connection_made stores the transport; it must still run"


def test_the_connreset_ioctl_declares_its_types():
    """Hard rule 11: every Win32 call declares argtypes and restype."""
    fn = ast.unparse(next(n for n in TREE.body
                          if isinstance(n, ast.FunctionDef) and n.name == "_disable_udp_connreset"))
    assert "WSAIoctl.argtypes" in fn and "WSAIoctl.restype" in fn
    assert "0x9800000C" in fn or "2550136844" in fn, "SIO_UDP_CONNRESET"


# --- the watchdog -------------------------------------------------------------

def _self_probe():
    node = next(n for n in TREE.body if isinstance(n, ast.FunctionDef) and n.name == "_self_probe")
    ns: dict = {}
    exec(compile(ast.Module(body=[node], type_ignores=[]), "jt_agent.py", "exec"), ns)
    return ns["_self_probe"]


def _responder(answer: bool):
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind(("127.0.0.1", 0))
    s.settimeout(5)
    seen = []

    def serve():
        try:
            data, addr = s.recvfrom(2048)
            seen.append(data)
            if answer:
                s.sendto(b"\x30\x00", addr)
        except OSError:
            pass
    threading.Thread(target=serve, daemon=True).start()
    return s, seen


@pytest.mark.parametrize("v3_only", [False, True])
def test_the_self_probe_is_a_real_round_trip(v3_only):
    import installcfg
    s, seen = _responder(answer=True)
    try:
        assert _self_probe()(s.getsockname()[1], "probe-c", v3_only) is True
    finally:
        s.close()
    expected = (installcfg.v3_discovery_packet() if v3_only
                else installcfg.v2c_get_packet("probe-c"))
    assert seen == [expected], "v3_only hosts must be probed without the community"


def test_the_self_probe_fails_when_nothing_answers():
    s, _ = _responder(answer=False)
    try:
        assert _self_probe()(s.getsockname()[1], "c", False) is False
    finally:
        s.close()


def test_the_watchdog_ends_the_loop_so_recovery_restarts_the_service():
    """A watchdog that only logs would leave the service as silent as before.
    Ending main_co makes run_agent return, the worker thread sets hdead, and
    SvcDoRun exits with 1064, which the installer's recovery actions act on."""
    src = AGENT_SRC[AGENT_SRC.index("def run_agent("):]
    src = src[:src.index("\n    try:\n        loop.run_until_complete(main_co())")]
    assert "_self_probe, port, community, bool(CFG[\"v3_only\"])" in src
    assert "run_in_executor(\n                    None, _self_probe" in src, \
        "the probe must run off the loop, or the loop it probes cannot answer it"
    assert "missed >= WATCHDOG_FAILURES" in src and "raise RuntimeError(" in src
    assert "if answered:\n                    missed = 0" in src, \
        "one success has to reset the count, or three misses a day apart restart the service"
    svc = AGENT_SRC[AGENT_SRC.index("def _worker():"):]
    assert "win32event.SetEvent(self.hdead)" in svc[:400]
    assert "win32ExitCode=1064" in AGENT_SRC
    m = ast.parse(AGENT_SRC)
    consts = {t.id: n.value.value for n in m.body if isinstance(n, ast.Assign)
              for t in n.targets if isinstance(t, ast.Name)
              and t.id in ("WATCHDOG_INTERVAL_S", "WATCHDOG_FAILURES")}
    assert consts == {"WATCHDOG_INTERVAL_S": 60, "WATCHDOG_FAILURES": 3}
