"""Disposable driver contracts. Never a qualification receipt or a host command."""

import ast
import inspect
import base64
import hashlib
import json
import os
from pathlib import Path
import shutil
import socket
import struct
import sqlite3
import subprocess
import sys
import time
from types import SimpleNamespace as NS
import uuid
from xml.etree import ElementTree
from unittest.mock import create_autospec

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

from tools import autonomy_guardian
from tools.autonomy_broker import Denied, Ledger, canonical, decode_request
from tools.autonomy_broker_ipc import handle
from tools.autonomy_broker_operator import OperatorDispatcher
from tools.autonomy_broker_runtime import audited_dispatch
from tools import supervised_development_staging as staging
from tools import supervised_development_staging_scenarios as driver
from tools import supervised_development_staging_io as wire
from tools import supervised_development_staging_host as host
from tools import supervised_development_staging_report as report
from tools import supervised_development_staging_oracle as oracle
from tools import supervised_development_runtime as runtime
from tools import supervised_development_product as product
from tools import supervised_development_controller as controller
from tools import supervised_development_improvement_service as service
from tools.supervised_development_broker import DevelopmentAdmissionBroker
from tools.supervised_development_grant_runtime import task_from_grant
from tools.supervised_development_grants import digest
from tools.supervised_development_profiles import MOBILE_PATHS
from tools.supervised_development_worker import BoundedDevelopmentWorker, PYTEST_BOOTSTRAP
from tools import supervised_development_mobile as mobile
from tools.supervised_development_review import TrustedReviewRunner

real_owner = driver.owner
real_oracle = oracle.retained_oracle
ROOT = Path(__file__).resolve().parents[2]


def uid():
    return str(uuid.uuid4())


def source_tree(root):
    root.mkdir()
    paths = [
        "pyproject.toml",
        "android/jarvis-voice-client/app/src/main/java/com/aaron/jarvisvoice/AutonomyActivity.java",
        driver.SPEECH,
        "bridge/tests/test_speech_corrections.py",
        "tools/verify_product_baseline.py",
    ]
    for files in MOBILE_PATHS.values():
        paths.extend(p for p in files if p.endswith(".xml"))
    for path in paths:
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / path, root / path)

    def git(*args):
        return subprocess.check_output(
            ["git", *args],
            cwd=root,
            env={"PATH": "/usr/bin:/bin", "HOME": "/nonexistent", "GIT_CONFIG_NOSYSTEM": "1"},
            text=True,
        ).strip()

    git("init", "-q")
    git("add", ".")
    git(
        "-c",
        "user.name=Offline",
        "-c",
        "user.email=offline@example.invalid",
        "commit",
        "-qm",
        "disposable driver contract",
    )
    return git("rev-parse", "HEAD")


class Realm:
    """Real disposable SQLite grants, admission, worker, git and receipt review.
    Service identities, systemd, verification except Ruff formatting and time are simulated.
    Owner traffic traverses a private Unix socket pair and real broker framing.
    """

    def __init__(self, tmp, patch):
        self.patch = patch
        self.now = 0.0
        self.wire = bytearray()
        self.stops = 0
        self.starts = 0
        self.killed = False
        self.current = None
        self.progress = 0
        self.pending = False
        self.state = {
            "trusted": True,
            "generation": uid(),
            "revocation_epoch": uid(),
            "state": "STOPPED",
        }
        self.manifest = {
            "run_id": uid(),
            "harness_source": "f" * 40,
            "scenario": staging.SCENARIOS[0],
        }
        for name in (
            "SOURCE",
            "WORKTREES",
            "STATE",
            "FIXTURES",
            "INPUT",
            "POLICY",
            "KEY",
            "DATABASE",
            "ADMISSION_DB",
            "OPERATOR_DB",
            "RESEARCH",
        ):
            patch.setattr(driver, name, tmp / name)
        for directory in (driver.STATE, driver.FIXTURES, driver.WORKTREES, driver.INPUT):
            directory.mkdir()
        patch.setattr(driver, "CANONICAL_SOURCE", source_tree(driver.SOURCE))
        patch.setattr(driver, "WORKER_UID", os.getuid())
        self.operator = Ledger(driver.OPERATOR_DB, owner_uid=os.getuid())
        self.admission = Ledger(driver.ADMISSION_DB, owner_uid=os.getuid())
        self.controller = controller.SupervisedDevelopmentController(driver.DATABASE)
        key = ec.generate_private_key(ec.SECP256R1())
        driver.KEY.write_bytes(
            key.private_bytes(
                serialization.Encoding.PEM,
                serialization.PrivateFormat.PKCS8,
                serialization.NoEncryption(),
            )
        )
        keybytes = key.public_key().public_bytes(
            serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
        )
        kid = hashlib.sha256(keybytes).hexdigest()
        self.kid = kid
        policy = {
            "version": 1,
            "operator_uid": 1000,
            "autonomy_uid": 995,
            "autonomy_gid": 980,
            "operator_public_keys": {kid: base64.b64encode(keybytes).decode()},
            "bounded_improvements": {
                "version": 1,
                "provider": "openai",
                "model": "gpt-5.3-codex",
                "max_calls": 1,
                "budget_microusd": 1000000,
                "max_input_tokens": 32768,
                "max_output_tokens": 4000,
                "max_cost_microusd": 250000,
                "deadline_seconds": 120,
                "mobile_verification_seconds": 300,
            },
        }
        wire.save_new(driver.POLICY, policy)
        wire.save_new(
            driver.INPUT / "host-parity.json",
            {"controller_properties": {"MemoryMax": "4294967296"}},
        )
        wire.save_new(
            driver.INPUT / "retained-code.json",
            {
                p: (driver.SOURCE / p).read_text() + "\n\n# Simulated retained edit\n"
                for p in (driver.SPEECH, "bridge/tests/test_speech_corrections.py")
            },
        )
        self.broker = service.ProtectedImprovementService(self.operator, policy, self)
        self.broker.product.notify = self.notify
        self.grants = self.broker.grants
        self.frame_sizes = []
        self.dispatcher = OperatorDispatcher(
            self.operator,
            relay_uid=1000,
            autonomy_uid=995,
            public_keys={kid: keybytes},
            guardian=self.status,
            stop=None,
            resume=None,
            improvement_product=self.broker.product.dispatch,
        )
        admission = DevelopmentAdmissionBroker(
            self.admission,
            relay_uid=0,
            worker_uid=995,
            public_keys={kid: keybytes},
            guardian=self.status,
            bounded_admission=lambda req, actor: self.grants.admit(req, actor=actor),
        )
        patch.setattr(
            controller, "_request_protected_admission", lambda req: admission.admit(req, 995)
        )
        patch.setattr(autonomy_guardian, "Guardian", lambda: self)
        patch.setattr(product, "readonly_ledger", self.readonly)
        patch.setattr(service, "root_request", self.coordinator)
        patch.setattr(
            runtime, "_execution_readiness", lambda task, source, trees: {"simulated": True}
        )
        patch.setattr(driver, "os", NS(getuid=lambda: 1000))
        patch.setattr(driver, "guest_gate", lambda **kw: self.manifest)
        patch.setattr(
            driver, "time", NS(monotonic=lambda: self.now, sleep=self.sleep, time=time.time)
        )
        patch.setattr(staging, "time", NS(sleep=self.sleep))
        patch.setattr(
            driver, "write_serial_frame", lambda value: self.wire.extend(wire.frame(value))
        )
        patch.setattr(driver, "kernel_release", lambda: "7.0.0-48-generic")
        patch.setattr(driver, "only_loopback", lambda: True)
        patch.setattr(driver, "check_boot_files", lambda: True)
        patch.setattr(driver, "worker_processes", lambda: [])
        patch.setattr(driver, "owner", self.owner)
        patch.setattr(driver, "ipc", self.emergency)
        patch.setattr(driver, "systemctl", self.systemctl)
        patch.setattr(
            driver,
            "subprocess",
            NS(
                run=create_autospec(subprocess.run, side_effect=self.command),
                DEVNULL=subprocess.DEVNULL,
            ),
        )
        patch.setattr(
            oracle,
            "retained_oracle",
            create_autospec(
                oracle.retained_oracle,
                return_value={
                    "regressions_detected": True,
                    "authority": oracle.AUTHORITY,
                    "source_sha256": oracle.DIGESTS,
                    "differences": ["quoted", "hyphen"],
                    "observations": {"original": oracle.CONTROL, "candidate": oracle.REGRESSION},
                },
            ),
        )
        patch.setattr(
            BoundedDevelopmentWorker,
            "_openai_call",
            lambda *args: pytest.fail("external provider forbidden"),
        )
        patch.setattr(BoundedDevelopmentWorker, "_sandbox_preflight", lambda *a: None)
        patch.setattr(
            BoundedDevelopmentWorker,
            "_sandbox_run",
            create_autospec(BoundedDevelopmentWorker._sandbox_run, side_effect=self.sandbox),
        )
        self.mobile = mobile.SealedMobileVerifier()
        patch.setattr(self.mobile, "preflight", lambda *args: "a" * 64)
        patch.setattr(self.mobile, "command", lambda workspace, marker: ["fixture", marker])
        patch.setattr(
            mobile,
            "subprocess",
            NS(
                run=self.mobile_baseline,
                Popen=self.mobile_result,
                DEVNULL=subprocess.DEVNULL,
                STDOUT=subprocess.STDOUT,
            ),
        )

    def readonly(self, path):
        assert path in (driver.OPERATOR_DB, driver.ADMISSION_DB)
        db = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        reader = Ledger.__new__(Ledger)
        reader.db = db
        reader.verify_audit()
        return db

    def notify(self):
        self.pending = True

    def sleep(self, seconds):
        self.now += seconds

    def status(self):
        return self.state.copy()

    def stop(self, body):
        assert body == {"emergency_stop": True}
        self.stops += 1
        self.state.update(state="STOPPED", generation=uid(), revocation_epoch=uid())
        self.state.pop("task_lease", None)
        return {"ok": True, "result": {"state": "STOPPED"}}

    def systemctl(self, *args):
        if args == ("show", driver.CONTROLLER):
            return NS(stdout="MemoryMax=4294967296")
        if args[0] == "show":
            return NS(
                stdout="LoadState=loaded\nMainPID=0\n"
                + (
                    "ActiveState=failed\nResult=signal\nExecMainStatus=9"
                    if self.killed
                    else "ActiveState=inactive\nResult=success\nExecMainStatus=0"
                )
            )
        if args[0] == "kill":
            self.killed = True
        elif args[0] == "reset-failed":
            assert self.killed
            self.killed = False
        elif args[0] == "start":
            self.starts += 1
            if self.current:
                if self.state["state"] == "ACTIVE":
                    self.stop({"emergency_stop": True})
                self.controller.recover_after_restart(self.current)
                self.grants.recover(actor=0, quiescent=True)
                self.current = None
            assert self.grants.next_queued() is None
        else:
            raise AssertionError(args)

    def command(self, args, **kw):
        assert kw["timeout"] in (15, 40) and kw["capture_output"]
        if args[-1] == "research":
            assert kw["user"] == kw["group"] == 1000 and kw["extra_groups"] == []
            return NS(returncode=0, stdout='{"total":3,"model_calls":0}', stderr="")
        assert args[0] in ("/usr/bin/journalctl", "/usr/bin/systemctl")
        return NS(returncode=0, stdout="fixture", stderr="")

    def owner(self, action, body):
        if action == "guardian":
            return {k: self.state[k] for k in ("state", "trusted", "generation")}
        if action in ("sign", "wrong"):
            return driver.sign(body, wrong=action == "wrong")
        assert action == "ipc"
        if body["action"] == "improvement_status":
            if self.pending and self.current is None:
                self.pending = False
                self.begin()
            if self.progress:
                self.progress -= 1
                if not self.progress:
                    self.complete_failure()
        return self.transport(body, self.dispatcher.dispatch, 1000)

    def coordinator(self, command, **fields):
        body = {"action": "bounded_coordinator", "command": command, **fields}
        reply = self.transport(
            body,
            lambda raw, actor: self.broker.root_dispatch(decode_request(raw), actor),
            0,
            coordinator=True,
        )
        if reply.get("ok") is not True:
            raise Denied("improvement_operator_denied")
        return reply["result"]

    def emergency(self, body):
        def stop(raw, actor):
            assert actor == 0 and raw == canonical({"emergency_stop": True})
            return self.stop(decode_request(raw))["result"]

        return self.transport(body, stop, 0)

    def transport(self, body, dispatch, fixture_actor, *, coordinator=False):
        # No pathname, production endpoint or elevated account. The kernel
        # authenticates this test process. Model the guest roles only inside
        # the disposable test ledger, never from a field supplied by the client.
        def local(raw, uid):
            assert uid == os.getuid()
            return audited_dispatch(self.operator, dispatch, raw, fixture_actor)

        client, server = socket.socketpair()
        with client, server:
            client.settimeout(3)
            request = wire.encoded(body)
            client.sendall(struct.pack("!I", len(request)) + request)
            handle(server, local)
            # Root coordinator has a different, deliberately small client path.
            if coordinator:
                from tools.autonomy_broker_ipc import receive

                reply = json.loads(receive(client))
            else:
                reply = driver.receive_operator_reply(client)
            self.frame_sizes.append((len(request), len(canonical(reply))))
            return reply

    def begin(self):
        body = service.RemoteGrants().next_queued()
        if not body:
            return
        task_id = body["task_id"]
        self.current = task_id
        self.body = body
        grant = body["request_id"]
        proposal = service.RemoteGrants().get_proposal(body["improvement_id"], body["revision"])
        task = task_from_grant(body, proposal["goal"])
        c = self.controller
        c.create_grant_task(body, task.objective)
        service.RemoteGrants().claim(grant, c.snapshot(task_id)["parameters"], actor=0)
        self.state.update(
            state="ACTIVE",
            generation=uid(),
            task_lease={
                "task_id": task_id,
                "grant_sha256": digest(body),
                "expires_at": int(time.time()) + 420,
            },
        )
        service.RemoteGrants().bind_lease(grant, self.status(), actor=0)
        c.start(task_id, current_base_sha=task.source_sha)
        fixture = staging.OfflineFixture(
            wire.read_json(driver.FIXTURES / (task_id + ".json"))["fixture"]
        )
        if fixture.fixture["delay_seconds"] == 100:
            c.reserve_provider_call(task_id, call_id=uid(), reserved_cost_usd=0.036768)
            return
        worker = BoundedDevelopmentWorker(
            driver.SOURCE,
            worktree_root=driver.WORKTREES,
            provider_call=fixture,
            input_price_per_million=1,
            output_price_per_million=1,
            max_input_tokens=32768,
            mobile_verifier=self.mobile,
        )
        ledger = NS(
            deadline_monotonic=time.monotonic() + 120,
            reserve=lambda i, v: c.reserve_provider_call(task_id, call_id=i, reserved_cost_usd=v),
            completed=lambda i, v: c.finish_provider_call(
                task_id, call_id=i, outcome="completed", actual_cost_usd=v
            ),
            uncertain=lambda i: c.finish_provider_call(task_id, call_id=i, outcome="uncertain"),
        )
        try:
            evidence = worker.run(task, call_ledger=ledger)
        except controller.VerificationRejected as exc:
            self.rejection = exc
            if fixture.fixture["delay_seconds"] == 3:
                self.progress = 3
            else:
                self.complete_failure()
        except TimeoutError:
            c.recover_after_restart(task_id)
            self.finish("reconciliation_required")
        else:
            runner = TrustedReviewRunner(
                Path(evidence["worktree"]),
                base_sha=task.source_sha,
                allowed_paths=task.allowed_paths,
                profile=task.profile,
            )
            review = runner.review(task, evidence)
            c.record_evidence(task_id, evidence=evidence)
            c.record_review(task_id, review=review)
            self.finish("ready_for_release")

    def complete_failure(self):
        self.controller.record_verification_rejection(self.current, rejection=self.rejection)
        self.finish("failed")

    def finish(self, state):
        self.state.update(state="STOPPED", generation=uid())
        self.state.pop("task_lease")
        result = self.controller.snapshot(self.current) if state == "ready_for_release" else None
        self.grants.finish(self.body["request_id"], actor=0, state=state, result=result)
        self.current = None

    def sandbox(self, worker, workspace, command, deadline, *, verification=False):
        assert verification and deadline > time.monotonic()
        if PYTEST_BOOTSTRAP in command:
            assert "bridge/tests/test_speech_corrections.py" in command
            marker = command[command.index(PYTEST_BOOTSTRAP) + 1]
            bad = (
                "return text, ()" in (workspace / driver.SPEECH).read_text().split("def apply(")[-1]
            )
            return int(bad), marker + json.dumps(
                {"executed": 4, "failed": int(bad), "collected": 4, "skipped": 0}
            )
        # Run the real formatter against the deterministic speech edit. A
        # mocked success here previously concealed an invalid positive fixture.
        if "format" in command:
            paths = command[7:]
            assert paths in (
                [driver.SPEECH],
                [driver.SPEECH, "bridge/tests/test_speech_corrections.py"],
            )
            assert command == [
                sys.executable,
                "-I",
                "-m",
                "ruff",
                "format",
                "--check",
                "--no-cache",
                *paths,
            ]
            result = subprocess.run(
                [
                    sys.executable,
                    "-I",
                    "-B",
                    "-m",
                    "ruff",
                    "format",
                    "--check",
                    "--no-cache",
                    *paths,
                ],
                cwd=workspace,
                stdin=subprocess.DEVNULL,
                env={"PATH": "/usr/bin:/bin", "HOME": "/nonexistent", "LANG": "C.UTF-8"},
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                timeout=10,
                check=False,
            )
            return result.returncode, result.stdout
        assert any(term in " ".join(command) for term in ("ruff", "bandit", "ast.parse"))
        return 0, "simulated"

    def mobile_baseline(self, command, **options):
        assert command[-1] == "--skip-ref" and options["timeout"] > 0
        return NS(returncode=0)

    def mobile_result(self, command, **options):
        assert command[0] == "fixture" and options["start_new_session"] is True
        record = {
            "returncode": 0,
            "lint": {"app": True, "wear": True},
            "unsigned": {"app": True, "wear": True},
            "counts": {
                module: {"tests": 4, "failures": 0, "errors": 0, "skipped": 0}
                for module in ("app", "wear", "wearprotocol")
            },
        }
        options["stdout"].write((command[-1] + json.dumps(record)).encode())
        return NS(returncode=0, wait=lambda timeout: 0)

    def execute(self, index):
        self.manifest["scenario"] = staging.SCENARIOS[index]
        proof = {
            "source": self.manifest["harness_source"],
            "run_id": self.manifest["run_id"],
            "scenario": self.manifest["scenario"],
            "status": "PASS",
            "production_authority": False,
            "worker": 995,
            "key_id": self.kid,
            "checks": {k: self.kid for k in wire.READINESS_CHECKS},
        }
        d = driver.Driver(proof)
        if index in (4, 15):
            sample = {
                "nnp": "1",
                "gid": ["980"] * 4,
                "groups": [],
                "seccomp": "2",
                "capabilities": "0",
                "command": "entry.py development-worker fixture",
                "cgroup": driver.CONTROLLER,
                "executable": str(driver.PYTHON),
                "user_namespace": "a",
                "net_namespace": "b",
                "limits": "Max file size 1048576 1048576 bytes",
            }
            d.samples = [
                sample,
                {
                    **sample,
                    "command": "verification fixture",
                    "user_namespace": "c",
                    "net_namespace": "d",
                    "limits": "Max file size 2097152 2097152 bytes\nMax open files 128 128 files",
                },
            ]
        result = d.execute()
        stream = wire.EvidenceStream(
            run_id=proof["run_id"], source=proof["source"], scenario=d.scenario
        )
        for i in range(0, len(self.wire), 257):
            stream.feed(self.wire[i : i + 257])
        outcome = stream.result(0)
        host.propagate_status(outcome)
        outcome["scenario"] = d.scenario
        return result, outcome


@pytest.fixture
def realm(tmp_path, monkeypatch):
    tmp_path.chmod(0o700)
    r = Realm(tmp_path, monkeypatch)
    try:
        yield r
    finally:
        r.controller.close()
        r.admission.close()
        r.operator.close()


@pytest.mark.parametrize("index", range(21), ids=staging.SCENARIOS)
def test_complete_driver_contract(realm, index):
    code, outcome = realm.execute(index)
    assert code == 0 and outcome["status"] == "PASS", outcome.get("error")
    assert realm.stops >= 1 and realm.state["state"] == "STOPPED"
    assert report.summary([outcome])["passed"] == 1
    assert driver.capture_root is None
    logs = list((driver.STATE / "qualification-streams").iterdir())
    assert len(logs) >= 2
    for location in logs:
        receipt = wire.read_json(location / "result.json")
        for key in ("stdout", "stderr"):
            assert wire.sha_file(location / key) == receipt[key]["sha256"]
    assert [wire.read_json(p) for p in sorted(driver.STATE.glob("event-*.json"))] == outcome[
        "events"
    ]


def test_driver_call_sites_bind_against_actual_signatures():
    tree = ast.parse(inspect.getsource(driver.Driver))
    events = set()
    for call in ast.walk(tree):
        if not (
            isinstance(call, ast.Call)
            and isinstance(call.func, ast.Attribute)
            and isinstance(call.func.value, ast.Name)
            and call.func.value.id == "self"
        ):
            continue
        name = call.func.attr
        method = getattr(driver.Driver, name)
        args = [None] * (1 + len(call.args))
        kwargs = {kw.arg: None for kw in call.keywords if kw.arg}
        inspect.signature(method).bind(*args, **kwargs)
        if name == "event":
            assert not {"sequence", "event", "source", "scenario", "run_id"}.intersection(kwargs)
            events.add(ast.literal_eval(call.args[0]))
    assert events == {
        "assertion",
        "offer",
        "task_result",
        "reporting",
        "mobile_verification",
        "coverage_gap",
        "diagnostic",
        "diagnostic_failure",
        "final",
    }


@pytest.mark.parametrize("index", range(21), ids=staging.SCENARIOS)
def test_each_scenario_blocks_on_late_diagnostic_failure(realm, index):
    def diagnostic_failure(args, **kw):
        result = realm.command(args, **kw)
        if args[0] == "/usr/bin/journalctl":
            result.returncode = 4
            result.stderr = "journal incomplete"
        return result

    driver.subprocess.run.side_effect = diagnostic_failure
    code, value = realm.execute(index)
    assert (
        code == 1
        and value["status"] == "BLOCKED"
        and value["exit_status"] == 1
        and value["vm_exit_status"] == 0
    )
    assert "journal_diagnostic_exit:4" in value["error"] and "Traceback" not in value["error"]
    assert value["events"][-2]["stderr"] == "journal incomplete"
    summary = report.summary([value])
    assert summary["passed"] == 0 and all(
        v["status"] == "NOT_RUN" for v in summary["scenarios"][index + 1 :]
    )
    assert realm.state["state"] == "STOPPED"


def fail(*args, **kwargs):
    raise RuntimeError("injected_failure")


@pytest.mark.parametrize(
    "fault",
    [
        "check",
        "stop",
        "monitor",
        "journal",
        "timeout",
        "startup",
        "guardian",
        "monitor_join",
        "task_records",
        "keyboard",
    ],
)
def test_unexpected_failure_is_preserved(realm, monkeypatch, fault):
    def timeout(*a, **kw):
        raise subprocess.TimeoutExpired("diagnostic", 15)

    if fault == "check":
        monkeypatch.setattr(driver, "only_loopback", lambda: False)
    elif fault == "stop":
        monkeypatch.setattr(driver, "ipc", fail)
    elif fault == "monitor":
        monkeypatch.setattr(
            driver.Driver, "monitor", lambda d: setattr(d, "monitor_error", "injected_failure")
        )
    elif fault == "journal":
        driver.subprocess.run.side_effect = fail
    elif fault == "timeout":
        driver.subprocess.run.side_effect = timeout
    elif fault in ("startup", "monitor_join"):
        monkeypatch.setattr(
            driver.threading.Thread, "start" if fault == "startup" else "join", fail
        )
    elif fault == "guardian":
        realm.state["trusted"] = False
    elif fault == "task_records":
        monkeypatch.setattr(driver, "tasks", fail)
    elif fault == "keyboard":

        def interrupt():
            raise KeyboardInterrupt()

        monkeypatch.setattr(driver, "check_boot_files", interrupt)
    code, value = realm.execute(0)
    assert code == 1 and value["status"] == "BLOCKED"
    assert value["events"][-1]["status"] == "BLOCKED" and value["error"]
    assert realm.stops == int(fault != "stop")
    if fault in ("timeout", "journal"):
        assert [v["name"] for v in value["events"] if v["event"] == "diagnostic_failure"] == [
            "units",
            "journal",
        ]


def test_diagnostics_do_not_mask_original_assertion_or_cleanup_failure(realm, monkeypatch):
    monkeypatch.setattr(driver, "only_loopback", lambda: False)
    monkeypatch.setattr(driver, "ipc", fail)
    driver.subprocess.run.side_effect = fail
    _, value = realm.execute(0)
    assert all(
        key in value["error"] for key in ("no_network_device", "cleanup:", "units:", "journal:")
    )
    assert "TypeError" not in value["error"] and value["status"] == "BLOCKED"


@pytest.mark.parametrize("kind", ["assertion", "diagnostic", "final"])
def test_serial_write_is_never_retried(realm, monkeypatch, kind):
    sent = []

    def transmit(value):
        sent.append(value["event"])
        if sent[-1] == kind:
            raise OSError("partial write")
        realm.wire.extend(wire.frame(value))

    monkeypatch.setattr(driver, "write_serial_frame", transmit)
    code, value = realm.execute(0)
    assert code == 1 and value["status"] == "BLOCKED" and realm.stops == 1
    assert sent.count(kind) == 1 and sent[-1] == kind
    local = wire.read_json(driver.STATE / "driver-failure.json")
    assert local["sequence"] == len(sent) - 1 and "partial write" in str(local["errors"])


@pytest.mark.parametrize(
    "fault", ["stale", "symlink", "duplicate", "wrongtree", "permissions", "hardlink", "owner"]
)
def test_worker_diagnostic_not_selected_by_guessing(realm, monkeypatch, fault):
    tree = driver.WORKTREES / ("task-" + uuid.uuid4().hex)
    tree.mkdir()
    path = tree.with_suffix(".candidate-checks.json." + uuid.uuid4().hex)
    wire.save_new(path, {"passed": True})
    assert driver.diagnostic("candidate", tree) == (tree, {"passed": True})
    other = tree.parent / "other"
    if fault == "stale":
        path.rename(tree.with_suffix(".candidate-checks.json"))
    elif fault == "symlink":
        path.rename(other)
        path.symlink_to(other)
    elif fault == "duplicate":
        wire.save_new(tree.with_suffix(".candidate-checks.json." + uuid.uuid4().hex), {})
    elif fault == "wrongtree":
        tree = other
    elif fault == "permissions":
        path.chmod(0o666)
    elif fault == "hardlink":
        os.link(path, other)
    elif fault == "owner":
        monkeypatch.setattr(driver, "WORKER_UID", os.getuid() + 1)
    with pytest.raises(RuntimeError, match="diagnostic_"):
        driver.diagnostic("candidate", tree)


@pytest.mark.parametrize("reply", ["malformed", "duplicate", "exit", "timeout"])
def test_owner_process_failure(realm, reply):
    def command(args, **opts):
        assert (
            opts["timeout"] == 15
            and opts["user"] == opts["group"] == 1000
            and opts["extra_groups"] == []
        )
        assert opts["input"] == b"{}" and args[-2:] == ["owner", "guardian"]
        if reply == "timeout":
            raise subprocess.TimeoutExpired(args, 15)
        return NS(
            returncode=int(reply == "exit"),
            stdout=b"bad" if reply == "malformed" else b'{"ok":true,"ok":false}',
            stderr=b"fixture",
        )

    driver.subprocess.run.side_effect = command
    with pytest.raises((ValueError, RuntimeError, subprocess.TimeoutExpired)):
        real_owner("guardian", {})


@pytest.mark.parametrize("state", ["active", "failed", "missing", "wrong-signal"])
def test_controller_does_not_reset_or_start_uncertain_unit(realm, monkeypatch, state):
    seen = []

    def systemctl(*args):
        seen.append(args[0])
        return NS(
            stdout=f"LoadState={'not-found' if state == 'missing' else 'loaded'}\nMainPID=0\nActiveState={'active' if state == 'active' else 'failed'}\nResult=signal\nExecMainStatus=15"
        )

    monkeypatch.setattr(driver, "systemctl", systemctl)
    with pytest.raises(RuntimeError):
        driver.restart_controller(killed=state == "wrong-signal")
    assert set(seen) == {"show"} and realm.now < 31


def test_research_subcommand_in_disposable_repository(realm, monkeypatch, capsys):
    monkeypatch.setattr(driver.sys, "path", list(driver.sys.path))
    monkeypatch.setattr(driver.sys, "argv", ["test", "research"])
    assert driver.main() == 0
    result = json.loads(capsys.readouterr().out)
    assert result["model_calls"] == 0 and result["total"] > 0
    monkeypatch.setattr(driver.sys, "argv", ["test", "run"])
    with pytest.raises(RuntimeError, match="invalid_driver_operation"):
        driver.main()


@pytest.mark.parametrize(
    "fault",
    [
        "none",
        "exit",
        "missing",
        "duplicate",
        "unchanged",
        "partial",
        "unrelated",
        "timeout",
        "wrong_control",
        "source",
        "reuse",
        "wrong_mode",
    ],
)
def test_oracle_subprocess_contract(realm, monkeypatch, fault):
    from tools import supervised_development_staging_guest as guest

    from tools.supervised_development_environment import worker_python_arguments

    realm.manifest["scenario"] = staging.SCENARIOS[8]
    if fault == "wrong_mode":
        realm.manifest["diagnostics"] = {}
    monkeypatch.setattr(guest, "guest_gate", driver.guest_gate)
    monkeypatch.setattr(oracle, "_interpreter", lambda: guest.PYTHON)
    monkeypatch.setattr(autonomy_guardian, "trusted_parents", lambda p: None)
    monkeypatch.setattr(oracle, "ORACLE_ROOT", driver.STATE / "oracle")
    if fault == "reuse":
        oracle.ORACLE_ROOT.symlink_to(driver.STATE)
    retained = driver.INPUT / "retained-code.json"
    if fault != "source":
        values = wire.read_json(retained)
        values[oracle.SPEECH] = speech_candidate()
        retained.write_bytes(wire.encoded(values))
    monkeypatch.setattr(oracle, "ORIGINAL", driver.SOURCE / driver.SPEECH)
    seen = []

    def observe(args, **opts):
        assert (
            opts["user"] == opts["group"] == 1000
            and opts["extra_groups"] == []
            and opts["timeout"] == 30
        )
        assert args[:5] == [str(guest.PYTHON), *worker_python_arguments(guest.PYTHON)]
        kind = Path(args[-1]).name
        seen.append(kind)
        tree = Path(args[-1])
        assert wire.sha_file(tree / driver.SPEECH) == oracle.DIGESTS[kind]
        assert (tree / ".git").is_dir() and not any((tree / ".git").iterdir())
        assert all(not (p.stat().st_mode & 0o222) for p in (tree, *tree.rglob("*")))
        sample = oracle.CONTROL.copy()
        if fault == "timeout":
            raise subprocess.TimeoutExpired(args, 30, output=b"partial", stderr=b"timeout")
        if fault == "wrong_control":
            sample["whole_word"] = "wrong"
        if kind == "candidate" and fault != "unchanged":
            sample.update(oracle.REGRESSION)
            if fault == "partial":
                sample["hyphen"] = oracle.CONTROL["hyphen"]
            if fault == "unrelated":
                sample["multiword"] = "wrong"
        if fault == "missing":
            del sample["quoted"]
        return NS(
            returncode=int(fault == "exit"),
            stdout=json.dumps(sample) if fault != "duplicate" else '{"x":1,"x":1}',
            stderr="stderr",
        )

    monkeypatch.setattr(oracle, "subprocess", NS(run=observe, DEVNULL=subprocess.DEVNULL))
    evidence = driver.STATE / "probe"
    if fault in ("none", "unchanged"):
        outcome = real_oracle(driver.INPUT / "retained-code.json", evidence)
        assert seen == ["original", "candidate"] and outcome["regressions_detected"] == (
            fault == "none"
        )
    elif fault in ("source", "reuse", "wrong_mode"):
        with pytest.raises((FileExistsError, RuntimeError)):
            real_oracle(retained, evidence)
        assert seen == []
        return
    elif fault == "timeout":
        with pytest.raises(subprocess.TimeoutExpired):
            real_oracle(retained, evidence)
        assert seen == ["original"]
        (stream,) = evidence.iterdir()
        assert (stream / "stdout").read_bytes() == b"partial" and (
            stream / "stderr"
        ).read_bytes() == b"timeout"
        return
    else:
        with pytest.raises((RuntimeError, ValueError)):
            real_oracle(driver.INPUT / "retained-code.json", evidence)
        assert seen == (
            ["original", "candidate"] if fault in ("partial", "unrelated") else ["original"]
        )
    assert wire.read_json(evidence / "original.json")["stderr"] == "stderr"


@pytest.mark.parametrize(
    "fault",
    [
        "simulated",
        "missing",
        "diagnostics",
        "failure",
        "unknown",
        "wrong_source",
        "bad_time",
        "negative_count",
    ],
)
def test_host_rejects_incomplete_or_corrupt_evidence(realm, fault):
    _, result = realm.execute(0)
    events = result["events"]
    proof = events[0]["evidence"]
    if fault == "simulated":
        proof["simulated"] = True
    elif fault == "missing":
        proof["checks"].pop("peer_identity")
    elif fault == "diagnostics":
        events[-2]["name"] = "units"
    elif fault == "failure":
        events[-2]["returncode"] = 1
    elif fault == "unknown":
        events[-3]["event"] = "ignore"
    elif fault == "wrong_source":
        proof["source"] = "0" * 40
    elif fault == "bad_time":
        events[-1]["elapsed_seconds"] = -1
    elif fault == "negative_count":
        events[-1]["assertion_count"] = -1
    stream = wire.EvidenceStream(
        run_id=realm.manifest["run_id"],
        source=realm.manifest["harness_source"],
        scenario=staging.SCENARIOS[0],
    )
    stream.feed(b"".join(wire.frame(v) for v in events))
    assert stream.result(0)["status"] == "BLOCKED"


@pytest.mark.parametrize("fault", ["none", "task", "run", "source", "trust"])
def test_guest_worker_transport_binds_exact_task(realm, monkeypatch, fault):
    from tools import supervised_development_staging_guest as guest

    d = driver.Driver({})
    task = d.offer()["request"]["task_id"]
    path = driver.FIXTURES / (task + ".json")
    original = wire.read_json(path)
    seen = []

    def trusted(name):
        assert name == Path("/etc/jarvis-staging/fixtures") / path.name
        seen.append(name)
        if fault == "trust":
            raise RuntimeError("trust")

    def read(name, limit):
        assert len(seen) == 2 and name == seen[0]
        value = wire.read_json(path, limit)
        if fault != "none":
            value[{"task": "task_id", "run": "run_id", "source": "source"}[fault]] = uid()
        return value

    monkeypatch.setattr(guest, "guest_gate", driver.guest_gate)
    monkeypatch.setattr(guest, "CANONICAL_SOURCE", driver.CANONICAL_SOURCE)
    monkeypatch.setattr(guest, "read_json", read)
    monkeypatch.setattr(autonomy_guardian, "trusted", trusted)
    monkeypatch.setattr(autonomy_guardian, "trusted_parents", trusted)
    if fault != "none":
        with pytest.raises(RuntimeError, match="trust|fixture_task_binding"):
            guest.install_transport(task)
        return
    from tools.supervised_development_grant_runtime import task_from_grant

    request = d.offers[0]["request"]
    proposal = realm.grants.get_proposal(request["improvement_id"], request["revision"])
    worker_task = task_from_grant(driver.sign(request), proposal["goal"])
    guest.install_transport(task)
    worker = BoundedDevelopmentWorker(driver.SOURCE, worktree_root=driver.WORKTREES)
    prompt = worker._prompt(
        worker_task, {driver.SPEECH: (driver.SOURCE / driver.SPEECH).read_text()}
    )
    fixture = original["fixture"]
    assert worker.provider_call(prompt, fixture["model"], 120) == (
        fixture["response"],
        fixture["usage"],
    )
    with pytest.raises(RuntimeError, match="already_called"):
        worker.provider_call(prompt, fixture["model"], 120)


@pytest.mark.parametrize("fault", ["identity", "truncated", "duplicate", "clean"])
def test_operator_wire_identity_and_protocol(monkeypatch, fault):
    import socket
    import struct
    import contextlib

    sent = []
    payload = (
        b'{"ok":true,"result":{}}' if fault != "duplicate" else b'{"ok":true,"ok":true,"result":{}}'
    )
    data = bytearray(
        struct.pack("!I", len(payload)) + (payload[:2] if fault == "truncated" else payload)
    )

    def consume(limit):
        part = bytes(data[:limit])
        del data[:limit]
        return part

    endpoint = NS(
        settimeout=lambda t: None,
        connect=lambda path: None,
        getsockopt=lambda *a: struct.pack("3i", 2 if fault == "identity" else 1, 0, 0),
        sendall=sent.append,
        recv=consume,
    )
    monkeypatch.setattr(
        driver,
        "socket",
        NS(
            AF_UNIX=socket.AF_UNIX,
            SOCK_STREAM=socket.SOCK_STREAM,
            SOL_SOCKET=socket.SOL_SOCKET,
            SO_PEERCRED=socket.SO_PEERCRED,
            socket=lambda *a: contextlib.nullcontext(endpoint),
        ),
    )
    if fault == "clean":
        assert driver.ipc({}) == {"ok": True, "result": {}}
        assert sent == [struct.pack("!I", 2) + b"{}"]
    else:
        with pytest.raises((Denied, ValueError, RuntimeError)):
            driver.ipc({})
        assert len(sent) == int(fault != "identity")


@pytest.mark.parametrize(
    "fault", ["stale", "delayed", "early_terminal", "untrusted_stop", "bad_ack", "binding"]
)
def test_driver_state_guards(realm, monkeypatch, fault):
    d = driver.Driver({})
    offer = d.offer()
    if fault == "binding":
        with pytest.raises(RuntimeError, match="event_binding_override"):
            d.event("assertion", sequence=55)
    elif fault == "bad_ack":
        monkeypatch.setattr(driver, "ipc", lambda body: {"ok": True, "result": {"state": "ACTIVE"}})
        with pytest.raises(RuntimeError, match="emergency_stop_failed"):
            d.stop()
    elif fault == "untrusted_stop":
        realm.state["trusted"] = False
        with pytest.raises(RuntimeError, match="stop_terminated_all_worker_processes"):
            d.stop()
    else:
        task = offer["request"]["task_id"]
        monkeypatch.setattr(
            d,
            "status",
            lambda: {
                "work": [
                    {
                        "state": "queued" if fault == "delayed" else "failed",
                        "task_id": uid() if fault == "stale" else task,
                    }
                ]
            },
        )
        with pytest.raises(
            RuntimeError,
            match="task_ended_before_observed_call"
            if fault == "early_terminal"
            else "real_task_deadline_exceeded",
        ):
            d.wait(offer, call=fault == "early_terminal")
        assert realm.now <= 140


@pytest.mark.parametrize("profile", sorted(MOBILE_PATHS))
def test_fixture_preserves_mobile_resources(realm, profile):
    offer = driver.Driver({}).offer(profile=profile)
    fixture = wire.read_json(driver.FIXTURES / (offer["request"]["task_id"] + ".json"))
    (edit,) = json.loads(fixture["fixture"]["response"])["edits"]
    assert edit["path"] in MOBILE_PATHS[profile]
    original = (driver.SOURCE / edit["path"]).read_text()
    assert edit["old_text"] == original != edit["new_text"]
    assert ElementTree.canonicalize(original, strip_text=True) == ElementTree.canonicalize(
        edit["new_text"], strip_text=True
    )


def test_formal_mobile_rejects_unbound_events(realm):
    import copy

    code, row = realm.execute(19)
    assert code == 0 and row["status"] == "PASS"
    for change in (
        "missing",
        "test_counts",
        "hash",
        "swapped",
        "review",
        "diff",
        "counts",
        "grant",
        "call",
        "cost",
        "deadline",
        "late",
        "state",
        "diagnostic",
        "failed",
    ):
        events = copy.deepcopy(row["events"])
        one, two = [e for e in events if e["event"] == "mobile_verification"]
        final = events[-1]
        review = next(
            e for e in events if e.get("name") == "independent_review_and_protected_result"
        )
        if change == "missing":
            del one["task_id"]
        elif change == "test_counts":
            for e in (one, review):
                e["evidence"]["tests"]["checks"][1]["test_counts"]["executed"] = 0
        elif change == "hash":
            for e in (one, review):
                e["evidence"]["tests"]["checks"][1]["environment_sha256"] = "1" * 64
        elif change == "swapped":
            one["task_id"], two["task_id"] = two["task_id"], one["task_id"]
        elif change == "review":
            one["evidence"]["independent_review"]["verified"] = False
        elif change == "diff":
            for e in (one, review):
                e["evidence"]["diff"] += "tamper"
        elif change == "counts":
            final["task_records"].pop()
        elif change == "grant":
            next(e for e in events if e.get("name") == "genuine_test_owner_approval")["evidence"][
                "result"
            ]["grant_id"] = "wrong"
        elif change == "call":
            final["simulated_calls"][0]["call_id"] = final["simulated_calls"][1]["call_id"]
        elif change == "cost":
            final["simulated_calls"][0]["actual_cost_usd"] = 0
        elif change == "deadline":
            next(e for e in events if e.get("name") == "durable_task_deadline_preserved")[
                "evidence"
            ]["updated_at"] += 421
        elif change == "late":
            for e in (one, review):
                e["evidence"]["tests"]["checks"][0]["duration_ms"] = 300001
        elif change == "state":
            final["task_records"][1]["state"] = "RECONCILIATION_REQUIRED"
        elif change == "diagnostic":
            final["diagnostic_id"] = "not-formal"
        elif change == "failed":
            for e in (one, review):
                e["evidence"]["tests"]["checks"][1]["returncode"] = 1
        stream = wire.EvidenceStream(**{k: final[k] for k in ("source", "run_id", "scenario")})
        for e in events:
            stream.feed(wire.frame(e))
        assert stream.result(0)["status"] == "BLOCKED", change


def speech_candidate():
    # Reconstruct the single known change, checked against the retained digest.
    return (
        (ROOT / oracle.SPEECH)
        .read_text()
        .replace(r"(?<![a-z0-9]){re.escape(wrong)}(?![a-z0-9])", r"\b{re.escape(wrong)}\b")
    )


def test_speech_observations_through_real_read_only_sandbox(tmp_path):
    """No VM or guest privileges. Use the standard worker and actual Bubblewrap."""
    sources = {
        "original": (ROOT / oracle.SPEECH).read_bytes(),
        "candidate": speech_candidate().encode(),
    }
    observed = {}
    for kind, source in sources.items():
        tree = tmp_path / kind
        oracle._workspace(tree, source)
        assert wire.sha_file(tree / oracle.SPEECH) == oracle.DIGESTS[kind]
        assert not any((tree / ".git").iterdir())
        observed[kind] = oracle._observe(tree, Path(sys.executable))
        assert wire.sha_file(tree / oracle.SPEECH) == oracle.DIGESTS[kind]
        assert not any((tree / ".git").iterdir())
    assert observed["original"] == dict.fromkeys(
        ("whole_word", "multiword", "quoted", "hyphen"), "The lounge is quiet"
    )
    assert observed["candidate"] == {
        **observed["original"],
        "quoted": "The 'hall' is quiet",
        "hyphen": "The -hall is quiet",
    }


@pytest.mark.parametrize(
    "fault",
    ["user", "group", "supplementary", "interpreter", "prefix", "cache", "isolated", "bytecode"],
)
def test_oracle_blocks_wrong_execution_context(monkeypatch, tmp_path, fault):
    from tools.supervised_development_staging_guest import PYTHON
    from tools.supervised_development_environment import CACHE_DIRECTORY

    monkeypatch.setattr(
        oracle,
        "os",
        NS(
            getuid=lambda: 0 if fault == "user" else 1000,
            getgid=lambda: 0 if fault == "group" else 1000,
            getgroups=lambda: [0] if fault == "supplementary" else [],
        ),
    )
    monkeypatch.setattr(
        oracle,
        "sys",
        NS(
            executable="/usr/bin/python3" if fault == "interpreter" else str(PYTHON),
            prefix="/usr" if fault == "prefix" else str(PYTHON.parent.parent),
            pycache_prefix=None
            if fault == "cache"
            else str(PYTHON.parent.parent / CACHE_DIRECTORY),
            flags=NS(isolated=fault != "isolated"),
            dont_write_bytecode=fault != "bytecode",
        ),
    )
    monkeypatch.setattr(oracle, "_interpreter", lambda: PYTHON)
    monkeypatch.setattr(oracle, "_observe", lambda *a: pytest.fail("unsafe oracle launch"))
    with pytest.raises(RuntimeError, match="independent_oracle_"):
        oracle.probe(tmp_path)


def test_speech_serial_evidence_requires_exact_regression_and_task(realm):
    import copy

    code, row = realm.execute(8)
    assert code == 0 and row["status"] == "PASS"
    for change in (
        "missing",
        "hash",
        "control",
        "one_case",
        "simulated",
        "state",
        "call",
        "binding",
        "observation",
        "outcome",
    ):
        events = copy.deepcopy(row["events"])
        gap = next(e for e in events if e["event"] == "coverage_gap")
        proof = gap["independent_oracle"]
        if change == "missing":
            events.remove(gap)
        elif change == "hash":
            proof["source_sha256"]["candidate"] = "0" * 64
        elif change == "control":
            proof["observations"]["original"]["multiword"] = "bad"
        elif change == "simulated":
            proof["simulated"] = True
            next(e for e in events if e.get("name") == "retained_candidate_semantic_rejection")[
                "evidence"
            ]["simulated"] = True
        elif change == "one_case":
            proof["differences"] = ["quoted"]
        elif change == "state":
            gap["ordinary_pipeline_state"] = "failed"
        elif change == "call":
            events[-1]["simulated_calls"] = []
        elif change == "binding":
            events[-1]["task_records"][0]["id"] = "unrelated"
        elif change == "observation":
            proof["observations"]["candidate"]["hyphen"] = "The lounge is quiet"
        elif change == "outcome":
            events[-1]["task_records"][0]["state"] = "RECONCILIATION_REQUIRED"
        stream = wire.EvidenceStream(**{k: events[0][k] for k in ("run_id", "source", "scenario")})
        for i, e in enumerate(events):
            stream.feed(wire.frame({**e, "sequence": i}))
        assert stream.result(0)["status"] == "BLOCKED", change
