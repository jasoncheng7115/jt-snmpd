"""The agent must notice when it is the one slowing the host down.

**What happened**

A Dell Latitude E5270 laptop (Windows 11 26200), 2026-12-12. From boot, three
Windows thread-pool worker threads inside jt-snmpd 1.1.3 spun in ntdll
(NtWaitForWorkViaWorkerFactory returning at once, about 80% in kernel mode)
and held about three of the four logical processors for hours. SNMP was still
answered and every snapshot took 14 ms, so the loopback self-probe saw nothing
wrong. The service also stopped answering the Service Control Manager (event
7011), so a stop timed out. A restart by hand brought it back to about 1%.

Two things are tested here: the decision (pure, driven with numbers), and that
the agent wires it to the same exit the self-probe watchdog uses, with a way
out that does not depend on the Service Control Manager answering.
"""
from __future__ import annotations

import ast
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
AGENT_SRC = (ROOT / "deploy" / "jt_agent.py").read_text(encoding="utf-8")
TREE = ast.parse(AGENT_SRC)


def _consts() -> dict:
    return {t.id: n.value.value for n in TREE.body if isinstance(n, ast.Assign)
            for t in n.targets if isinstance(t, ast.Name)
            and isinstance(n.value, ast.Constant)}


def _watchdog_class():
    node = next(n for n in TREE.body if isinstance(n, ast.ClassDef) and n.name == "CpuWatchdog")
    c = _consts()
    ns = {k: c[k] for k in ("CPU_WATCHDOG_LIMIT", "CPU_WATCHDOG_INTERVALS")}
    exec(compile(ast.Module(body=[node], type_ignores=[]), "jt_agent.py", "exec"), ns)
    return ns["CpuWatchdog"]


def _drive(dog, per_minute_cpu: list[float | None], busy_while_unread: float = 60.0) -> list[bool]:
    """Feed one sample a minute. per_minute_cpu is the CPU seconds used in each
    minute; None means the reading failed that minute, while the process kept
    using busy_while_unread seconds of CPU."""
    out, cpu, now = [dog.feed(0.0, 0.0)], 0.0, 0.0
    for used in per_minute_cpu:
        now += 60.0
        if used is None:
            cpu += busy_while_unread
            out.append(dog.feed(now, None))
            continue
        cpu += used
        out.append(dog.feed(now, cpu))
    return out


def test_the_limits_are_the_measured_ones():
    c = _consts()
    assert c["CPU_WATCHDOG_LIMIT"] == 0.5, "polling under load was measured at 23% of one processor"
    assert c["CPU_WATCHDOG_INTERVALS"] == 5
    assert c["WATCHDOG_INTERVAL_S"] == 60


def test_a_three_processor_spin_is_caught_after_five_minutes():
    # about 2.9 processors, as measured on that laptop
    fired = _drive(_watchdog_class()(), [174.0] * 6)
    assert fired.index(True) == 5, "the fifth full minute over the limit, not earlier"


def test_a_normal_agent_never_fires():
    # 1% of a processor, with a heavy poll of 23% now and then
    usage = [0.6, 0.6, 13.8, 0.6, 13.8, 13.8, 0.6] * 20
    assert not any(_drive(_watchdog_class()(), usage))


def test_one_quiet_minute_starts_the_count_again():
    usage = [60.0] * 4 + [1.0] + [60.0] * 4
    assert not any(_drive(_watchdog_class()(), usage))


def test_a_failed_reading_is_not_counted_either_way():
    dog = _watchdog_class()()
    # the failed reading restarts the run, and the next reading is only a new
    # baseline, so five full intervals take six readings after it
    assert not any(_drive(dog, [60.0] * 4 + [None] + [60.0] * 5))
    fired = _drive(_watchdog_class()(), [60.0] * 4 + [None] + [60.0] * 6)
    assert fired.index(True) == len(fired) - 1


@pytest.mark.parametrize("now, cpu", [
    (240.0, 210.0),     # time did not move on
    (300.0, 159.0),     # the CPU counter went down
])
def test_a_clock_or_counter_going_backwards_resets(now, cpu):
    dog = _watchdog_class()()
    for i in range(5):
        dog.feed(60.0 * i, 40.0 * i)    # four intervals over the limit
    assert dog.over == 4
    assert dog.feed(now, cpu) is False, "neither is evidence of anything"
    assert dog.over == 0


def test_exactly_at_the_limit_is_not_over_it():
    assert not any(_drive(_watchdog_class()(), [30.0] * 10))


def test_the_agent_acts_on_it_like_the_self_probe_does():
    src = AGENT_SRC[AGENT_SRC.index("def run_agent("):]
    src = src[:src.index("\n    try:\n        loop.run_until_complete(main_co())")]
    assert "cpu_dog = CpuWatchdog()" in src
    assert "cpu_dog.feed(time.monotonic(), sum(times) if times else None)" in src
    i = src.index("cpu_dog.feed(")
    assert "raise RuntimeError(" in src[i:i + 900], \
        "logging alone would leave the host as slow as before"
    assert "error=True" in src[i:i + 900], "the reason has to reach the log and the event log"


def test_reading_own_cpu_time_declares_its_types():
    node = next(n for n in TREE.body if isinstance(n, ast.FunctionDef) and n.name == "_proc_cpu_seconds")
    body = ast.unparse(node)
    assert "GetProcessTimes.argtypes" in body and "GetProcessTimes.restype" in body
    assert "return None" in body, "an unreadable value must not be reported as zero"


def test_the_failure_exit_does_not_depend_on_the_scm_answering():
    """On that laptop the Service Control Manager channel was the broken part. If
    ReportServiceStatus hangs there, os._exit after it is never reached and
    the process stays, still spinning. A timer has to end it regardless."""
    svc = AGENT_SRC[AGENT_SRC.index("agent thread ended unexpectedly"):]
    svc = svc[:svc.index("os._exit(1)\n") + 12]
    t = svc.index("threading.Timer(SERVICE_EXIT_GRACE_S, os._exit, args=(1,))")
    r = svc.index("self.ReportServiceStatus(win32service.SERVICE_STOPPED")
    assert t < r, "the timer has to be running before the call that may hang"
    assert "bail.daemon = True" in svc and "bail.start()" in svc
    assert _consts()["SERVICE_EXIT_GRACE_S"] == 15
