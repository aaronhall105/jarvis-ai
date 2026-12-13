"""Host-only one-shot authorization and wall-clock fences for diagnostics."""

from __future__ import annotations
from contextlib import contextmanager
import os
import signal
import shutil
import time

from tools.supervised_development_staging_diagnostics import CAPS, TOTAL, verify_mode
from tools.supervised_development_staging_io import save_new
from tools.supervised_development_staging_recovery import trusted


def clock():
    return time.clock_gettime(time.CLOCK_BOOTTIME)


def remaining(end):
    seconds = int(end - clock())
    if not 0 < seconds <= TOTAL:
        raise TimeoutError("diagnostic_time_exhausted")
    return seconds


def phase_end(end, scenario):
    remaining(end)
    return min(end, clock() + CAPS[scenario])


@contextmanager
def guard(end):
    """A timeout unwinds through existing STOP and preservation handlers."""

    def expired(*_):
        raise TimeoutError("diagnostic_time_exhausted")

    seconds = remaining(end)
    previous = signal.signal(signal.SIGALRM, expired)
    prior, interval = signal.setitimer(signal.ITIMER_REAL, seconds)
    start = clock()
    try:
        yield
        remaining(end)
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, previous)
        if prior:
            signal.setitimer(signal.ITIMER_REAL, max(0.001, prior - (clock() - start)), interval)


def consume(host, value, digest, end):
    verify_mode(value, True)
    remaining(end)
    for parent in (host.ROOT_PARENT, host.EVIDENCE):
        trusted(parent)
    if host.ROOT.exists() or host.ROOT.is_symlink():
        raise RuntimeError("diagnostic_package_already_used")
    # Independent of the VM journal, ownership marker and terminal report.
    # Never removed, even on failed preflight, error, cleanup or power loss.
    scope_id = value["diagnostics"]["id"]
    save_new(
        host.EVIDENCE / ("diagnostic-" + scope_id + ".intent.json"),
        {
            "manifest": digest,
            "scope": scope_id,
            "source": value["harness_source"],
            "deadline_boottime": end,
            "owner_uid": 1000,
            "qualification": "NOT_RUN",
        },
    )
    if shutil.disk_usage(host.ROOT_PARENT).free < 360 * 1024**3:
        raise RuntimeError("diagnostic_disk_reserve")


def authenticated_run(host, directory, digest):
    from tools.supervised_development_staging_campaign import install

    if (
        os.geteuid() != 0
        or os.environ.get("SUDO_UID") != "1000"
        or os.environ.get("SUDO_USER") != "aaron"
    ):
        raise RuntimeError("owner_authentication_required")
    started = int(os.environ["JARVIS_DIAGNOSTIC_START_NS"]) / 1_000_000_000
    if not 0 <= clock() - started < 60:
        raise RuntimeError("stale_diagnostic_authentication")
    end = started + TOTAL
    with guard(end):
        return install(host, directory, digest, diagnostic_end=end)
