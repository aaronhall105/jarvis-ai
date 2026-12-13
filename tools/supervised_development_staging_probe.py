"""Guest-only diagnostics. The operation table is fixed in the approved source."""

from __future__ import annotations
import hashlib
import json
from pathlib import Path
import stat
import subprocess
import time
import traceback
import uuid

from tools import supervised_development_staging_scenarios as driver
from tools.supervised_development_staging import SCENARIOS
from tools.supervised_development_staging_guest import require, INPUT, PYTHON, STATE
from tools.supervised_development_staging_io import save_new, sha_file, unique
from tools.supervised_development_staging_diagnostics import (
    COMPLETE,
    OPERATIONS,
    REQUIRED,
    verify_seed,
    CALLS,
    GRANTS,
)


def capture(root, run, *args, **options):
    """Keep subprocess streams in private guest storage, including partial output."""
    location = root / uuid.uuid4().hex
    location.mkdir(mode=0o700)
    meta = {"executable": str(args[0][0]), "start": time.monotonic(), "timeout": options["timeout"]}
    save_new(location / "intent.json", meta)
    # Capture bytes before text decoding, including on invalid UTF-8 and timeouts.
    as_text = options.pop("text", False)
    errors = options.pop("errors", "strict")
    try:
        result = run(*args, **options)
    except BaseException as exc:
        result = exc
        meta["error"] = traceback.format_exc()[-16000:]
        raise
    finally:
        for key in ("stdout", "stderr"):
            data = getattr(result, key, None) or b""
            if isinstance(data, str):
                data = data.encode()
            from tools.supervised_development_staging_guest import write_new

            write_new(location / key, data, 0o600)
            meta[key] = {"size": len(data), "sha256": hashlib.sha256(data).hexdigest()}
        meta.update(end=time.monotonic(), returncode=getattr(result, "returncode", None))
        save_new(location / "result.json", meta)
    if as_text:
        for key in ("stdout", "stderr"):
            data = getattr(result, key, None)
            if isinstance(data, bytes):
                setattr(result, key, data.decode("utf-8", errors=errors))
    return result


# No CLI argument is evaluated as code. This child has a disposable UID and
# no access to any guest operator key, broker endpoint or production authority.
CONTRACT_CODE = """import sys,os,json
from pathlib import Path
if not 61184<=os.getuid()<=65519 or os.getgid()!=os.getuid() or set(os.getgroups())-{os.getgid()} or os.geteuid()!=os.getuid():
    raise RuntimeError("unsafe_contract_identity")
root=Path('/mnt/jarvis-input/source')
sys.path[:0]=[str(root),str(root/'bridge')]
import pytest
class Recorder:
    def pytest_runtest_logreport(self,report):
        if report.when=='call' and report.passed:
            print('DRIVER_RESULT '+json.dumps(report.nodeid.split('[')[-1].removesuffix(']')),flush=True)
case=root/'tools/tests/test_supervised_development_staging_driver.py'
raise SystemExit(pytest.main(['-x','-q','-s','-c','/dev/null','--noconftest','-p','no:cacheprovider',str(case)+'::test_complete_driver_contract'],plugins=[Recorder()]))
"""


def contract_command():
    from tools.supervised_development_environment import worker_python_arguments

    props = (
        "DynamicUser=yes",
        "NoNewPrivileges=yes",
        "CapabilityBoundingSet=",
        "PrivateNetwork=yes",
        "PrivateTmp=yes",
        "ProtectSystem=strict",
        "ProtectHome=yes",
        "PrivateDevices=yes",
        "RestrictAddressFamilies=AF_UNIX",
        "MemoryMax=4G",
        "MemorySwapMax=0",
        "TasksMax=512",
        "CPUQuota=400%",
        "RuntimeMaxSec=120",
        "TimeoutStopSec=5",
        "Restart=no",
        "KillMode=control-group",
        "InaccessiblePaths=-/etc/jarvis-autonomy -/etc/jarvis-staging -/run/jarvis-autonomy-broker -/run/jarvis-autonomy-status -/var/lib/jarvis-autonomy-broker -/var/lib/jarvis-staging",
    )
    return [
        "/usr/bin/systemd-run",
        "--quiet",
        "--pipe",
        "--wait",
        "--collect",
        "--unit=jarvis-driver-contracts.service",
        *("--property=" + p for p in props),
        "--setenv=PYTEST_DISABLE_PLUGIN_AUTOLOAD=1",
        "--setenv=HOME=/nonexistent",
        str(PYTHON),
        *worker_python_arguments(PYTHON),
        "-c",
        CONTRACT_CODE,
    ]


def contract_results(result):
    require(
        result.returncode == 0,
        "contract_process_failed:" + result.stderr[-2000:] + result.stdout[-3000:],
    )
    names = [
        json.loads(line.split("DRIVER_RESULT ", 1)[1], object_pairs_hook=unique)
        for line in result.stdout.splitlines()
        if line.lstrip(".").startswith("DRIVER_RESULT ")
    ]
    require(names == list(SCENARIOS), "driver_contract_inventory")
    return names


def snapshot():
    from tools.supervised_development_staging_readiness import SOCKETS

    files = {}
    journals = {}
    for path in (
        STATE,
        driver.WORKTREES,
        driver.DATABASE,
        driver.POLICY,
        PYTHON,
        *(Path(p) for p, _ in SOCKETS.values()),
    ):
        info = path.lstat()
        require(not stat.S_ISLNK(info.st_mode), "diagnostic_path_link")
        files[str(path)] = [info.st_uid, info.st_gid, oct(info.st_mode), info.st_nlink]
    for db in (driver.DATABASE, driver.OPERATOR_DB, driver.ADMISSION_DB):
        for path in (db, Path(str(db) + "-wal")):
            if path.exists():
                info = path.lstat()
                require(
                    stat.S_ISREG(info.st_mode)
                    and info.st_nlink == 1
                    and info.st_size < 64 * 1024**2,
                    "unsafe_journal_snapshot",
                )
                journals[str(path)] = sha_file(path)
    units = {}
    for name in (
        driver.CONTROLLER,
        "jarvis-autonomy-guardian.service",
        *(k + ".socket" for k in SOCKETS),
    ):
        props = driver.systemctl(
            "show",
            "--all",
            "--property=LoadState,ActiveState,Result,MainPID,ExecMainStatus,NRestarts",
            name,
        ).stdout
        units[name] = dict(line.split("=", 1) for line in props.splitlines() if "=" in line)
        require(units[name].get("LoadState") == "loaded", "diagnostic_unit_not_loaded:" + name)
    return {
        "files": files,
        "journals": journals,
        "units": units,
        "kernel": driver.kernel_release(),
        "mounts": [
            line
            for line in Path("/proc/self/mountinfo").read_text().splitlines()
            if line.split()[4] in {"/", str(INPUT), "/sys/fs/cgroup"}
        ],
        "workers": driver.worker_processes(),
        "uptime": time.monotonic(),
    }


class DiagnosticDriver(driver.Driver):
    requirements = REQUIRED
    success = COMPLETE

    def __init__(self, readiness):
        super().__init__(readiness)
        verify_seed(self.manifest)
        self.directory = STATE / "diagnostics"
        self.directory.mkdir(mode=0o700)
        save_new(self.directory / "scope.json", self.manifest)
        self.grants = 0

    def execute(self):
        require(driver.capture_root is None, "diagnostic_already_recording")
        driver.capture_root = self.directory
        try:
            return super().execute()
        finally:
            driver.capture_root = None

    def event(self, kind, /, **payload):
        if kind == "final":
            # Keep private records on the disk. Export only the minimal counters.
            for field, keys in (
                ("task_records", ("id", "state", "provider_calls")),
                ("simulated_calls", ("task_id", "call_id", "outcome", "actual_cost_usd")),
            ):
                payload[field] = [{k: row.get(k) for k in keys} for row in payload[field]]
        super().event(kind, diagnostic_id=self.manifest["diagnostics"]["id"], **payload)

    def approve(self, offer):
        require(self.grants < GRANTS[self.scenario], "probe_grant_limit")
        self.grants += 1
        return super().approve(offer)

    def dispatch(self, cases):
        before = snapshot()
        save_new(self.directory / "snapshot_before.json", before)
        self.check(True, "snapshot_before", before)
        actions = {
            "driver_contracts": self.contracts,
            "reject_invalid": self.negative_signature,
            "reject_cross_environment": lambda: self.negative_signature(cross=True),
            "budget_research_stop": self.broker,
            "verify_candidate_and_audit": self.python,
            "reject_defect": self.rejection,
            "unsigned_phone_and_watch": self.mobile,
        }
        for name in OPERATIONS[self.scenario]:
            save_new(
                self.directory / (name + ".intent.json"),
                {"operation": name, "sequence": self.sequence, "started": time.monotonic()},
            )
            self.check(True, "starting_" + name)
            actions[name]()
            save_new(
                self.directory / (name + ".done.json"),
                {"ended": time.monotonic(), "sequence": self.sequence},
            )
            self.check(True, "completed_" + name)

    def contracts(self):
        result = driver.run_captured(
            contract_command(),
            capture_output=True,
            stdin=subprocess.DEVNULL,
            timeout=135,
            text=True,
            errors="replace",
        )
        self.check(True, "all_driver_contracts", contract_results(result))

    def broker(self):
        offers = [self.offer(delay=100) for _ in range(5)]
        self.check(
            all(any(o["id"] == p["id"] for o in self.status()["offers"]) for p in offers),
            "multiple_available_offers",
        )
        self.approve(offers[0])
        self.wait(offers[0], call=True)
        self.approve(offers[1])
        self.check_research(offers)
        self.approve(offers[2])
        self.approve(offers[3])
        denied = driver.owner("ipc", driver.owner("sign", offers[4]["request"]))
        self.check(
            denied.get("ok") is False and denied.get("category") == "request_denied",
            "fifth_reservation_denied",
            denied,
        )
        query = "SELECT id,reserved FROM improvement_grants ORDER BY id"
        before = driver.rows(driver.OPERATOR_DB, query)
        self.check(
            len(before) == 4 and all(r["reserved"] == 250000 for r in before),
            "exact_dollar_budget",
            before,
        )
        active = driver.calls()
        self.check(
            len(active) == 1
            and active[0]["outcome"] == "reserved"
            and active[0]["task_id"] == offers[0]["request"]["task_id"]
            and not self.stopped(),
            "inflight_before_interruption",
        )
        self.stop()
        driver.restart_controller()
        self.check(before == driver.rows(driver.OPERATOR_DB, query), "no_automatic_budget_refill")
        after = driver.calls()
        self.check(
            len(after) == 1
            and after[0]["call_id"] == active[0]["call_id"]
            and after[0]["outcome"] in ("uncertain", "reserved")
            and self.stopped(),
            "interruption_no_uncertain_replay",
        )
        states = {r["task_id"]: r["state"] for r in self.status()["work"]}
        self.check(
            all(states.get(o["request"]["task_id"]) == "revoked" for o in offers[1:4]),
            "revocation_blocks_queued_request",
        )

    def python(self):
        offer, signed, row = self.good()
        driver.controller_idle()
        self.check_kernel()
        self.check_limits()
        self.check_tamper(offer, row)
        self.check_audit(offer, signed, row)

    def rejection(self):
        (previous,) = driver.WORKTREES.glob("*.candidate-checks.json*")
        driver.read_diagnostic("candidate", previous)
        old = {previous: sha_file(previous)}
        require(len(old) == 1, "missing_prior_candidate")
        row = self.check_reporting(previous=driver.calls())
        driver.controller_idle()
        driver.read_diagnostic("candidate", previous)
        require(sha_file(previous) == old[previous], "prior_receipt_changed")
        (new,) = set(driver.WORKTREES.glob("*.candidate-checks.json*")) - set(old)
        _, checks = driver.read_diagnostic("candidate", new)
        self.check_rejection(row, checks)

    def finish(self, failures):
        for phase, collect in (
            ("snapshot_after", snapshot),
            ("verified_probe_cleanup", self.cleanup_evidence),
        ):
            try:
                observation = collect()
                save_new(self.directory / (phase + ".json"), observation)
                self.check(True, phase, observation)
            except BaseException:
                failures.append(phase + ":" + traceback.format_exc()[-4000:])
        return super().finish(failures)

    def cleanup_evidence(self):
        driver.controller_idle()
        calls = driver.calls()
        require(self.stopped(), "diagnostic_stop_unconfirmed")
        require(
            len(calls) == CALLS[self.scenario] and self.grants == GRANTS[self.scenario],
            f"diagnostic_accounting_incomplete:trusted_stop=True:calls={len(calls)}/{CALLS[self.scenario]}:grant_attempts={self.grants}/{GRANTS[self.scenario]}",
        )
        require(len({c["task_id"] for c in calls}) == len(calls), "duplicate_fixture_call")
        return {
            "trusted_stop": True,
            "grants": self.grants,
            "calls": len(calls),
            "external_spend": 0,
        }
