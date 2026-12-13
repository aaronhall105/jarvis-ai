"""Crash/reboot recovery tests. No VM, production state or approval is used."""

import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace
import uuid

import pytest

from tools import supervised_development_staging_campaign as campaign
from tools import supervised_development_staging_host as host
from tools import supervised_development_staging_io as io
from tools.supervised_development_staging_journal import Journal, InterruptedStage


@pytest.fixture
def journal(tmp_path):
    j = Journal(
        tmp_path / "checkpoints.sqlite3", {"source": "fixture", "manifest": "fixture"}, create=True
    )
    j.session(str(uuid.uuid4()), actor_uid=1000)
    yield j
    j.close()


def test_completed_stage_reverified_without_reexecution(journal):
    calls = []
    receipt = {"digest": "original"}
    assert (
        journal.perform(
            "copy",
            {"source": "s"},
            lambda: calls.append("effect") or receipt,
            lambda r: calls.append("verify"),
        )
        == receipt
    )
    journal.perform(
        "copy", {"source": "s"}, lambda: pytest.fail("replayed"), lambda r: calls.append("verify")
    )
    assert calls == ["effect", "verify", "verify"]
    with pytest.raises(RuntimeError, match="input_changed"):
        journal.perform("copy", {"source": "other"}, lambda: None, lambda r: None)


def test_intent_survives_restart_and_uncertain_operation_never_replays(journal):
    journal.append("INTENT", "guest", {"source": "s"})
    journal.append("LAUNCH_INTENT", "guest", {"source": "s"}, {"run_id": "id"})
    second = Journal(journal.path, journal.identity)
    try:
        with pytest.raises(InterruptedStage, match="uncertain"):
            second.perform("guest", {"source": "s"}, lambda: pytest.fail("replay"), lambda r: None)
        for event in ("PREPARATION_RESUME", "LAUNCH_INTENT"):
            with pytest.raises(RuntimeError, match="prevents_preparation_replay"):
                second.append(event, "guest", {"source": "s"})
        second.interrupted("guest", {"reason": "power loss"})
        with pytest.raises(InterruptedStage, match="new_reviewed_campaign"):
            second.perform("guest", {"source": "s"}, lambda: pytest.fail("replay"), lambda r: None)
        assert second.perform("unrelated", {}, lambda: {"ok": True}, lambda r: None) == {"ok": True}
    finally:
        second.close()


@pytest.mark.parametrize(
    "point",
    ["before_intent", "after_intent", "after_effect", "after_commit", "during_sql_transaction"],
)
def test_real_process_death_preserves_atomic_checkpoint_and_no_replay(tmp_path, point):
    path = tmp_path / "checkpoint.sqlite3"
    identity = {"source": "isolated-process-fixture"}
    j = Journal(path, identity, create=True)
    j.close()
    code = """
import os, signal, sys
from pathlib import Path
from tools.supervised_development_staging_journal import Journal
p,point=sys.argv[1:]
j=Journal(Path(p), {"source":"isolated-process-fixture"})
if point != "before_intent": j.append("INTENT","guest",{})
if point in ("after_effect","after_commit"): Path(p+".effect").write_text("once")
if point == "after_commit": j.append("COMMITTED","guest",{}, {"effect":"once"})
if point == "during_sql_transaction":
 j.db.execute("BEGIN IMMEDIATE")
 j.db.execute("UPDATE meta SET value='uncommitted' WHERE name='head'")
os.kill(os.getpid(), signal.SIGKILL)
"""
    p = subprocess.run(
        [sys.executable, "-c", code, str(path), point], capture_output=True, timeout=15
    )
    assert p.returncode == -9, p.stderr.decode()
    j = Journal(path, identity)
    try:
        state = j.stage("guest")
        if point == "before_intent":
            assert state is None
        elif point == "after_commit":
            assert j.perform(
                "guest", {}, lambda: pytest.fail("duplicate execution"), lambda r: None
            ) == {"effect": "once"}
        else:
            assert state["event"] == "INTENT"
            with pytest.raises(InterruptedStage):
                j.perform("guest", {}, lambda: pytest.fail("duplicate execution"), lambda r: None)
        assert Path(str(path) + ".effect").exists() == (point in ("after_effect", "after_commit"))
    finally:
        j.close()


@pytest.mark.parametrize("field", ["source", "manifest", "limits", "kernel", "owner_uid"])
def test_approval_identity_cannot_be_reused(journal, field):
    with pytest.raises(RuntimeError, match="identity_changed"):
        Journal(journal.path, {**journal.identity, field: "changed"})


def test_journal_tamper_and_history_mutation_fail_closed(journal):
    journal.append("INTENT", "guest", {})
    with pytest.raises(Exception, match="immutable_event"):
        journal.db.execute("DELETE FROM events")
    journal.db.execute("UPDATE meta SET value=? WHERE name='head'", ("0" * 64,))
    with pytest.raises(RuntimeError, match="head_changed"):
        journal.verify()


def test_corrupt_payload_and_links_rejected(journal, tmp_path):
    journal.db.execute("DROP TRIGGER immutable_update")
    journal.db.execute("UPDATE events SET payload='{}' WHERE seq=1")
    with pytest.raises((RuntimeError, KeyError)):
        journal.verify()
    linked = tmp_path / "link"
    linked.symlink_to(journal.path)
    with pytest.raises(RuntimeError, match="unsafe"):
        Journal(linked, journal.identity)


def test_fresh_sessions_do_not_resume_uncertain_work(journal):
    journal.append("INTENT", "guest", {})
    journal.session(str(uuid.uuid4()), actor_uid=1000)
    with pytest.raises(RuntimeError, match="fresh_owner"):
        journal.session(str(uuid.uuid4()), actor_uid=0)
    with pytest.raises(InterruptedStage):
        journal.perform("guest", {}, lambda: pytest.fail("replay"), lambda r: None)


def test_preparation_can_resume_but_not_after_launch(journal):
    journal.append("INTENT", "bundle", {"digest": "d"})
    assert campaign.preparation(
        journal, "bundle", {"digest": "d"}, lambda: {"ok": True}, lambda r: None
    ) == {"ok": True}
    journal.append("INTENT", "guest", {})
    journal.append("LAUNCH_INTENT", "guest", {}, {"run_id": "id"})
    with pytest.raises(RuntimeError, match="launch_prevents"):
        campaign.preparation(journal, "guest", {}, lambda: pytest.fail("replay"), lambda r: None)


def fake_host(tmp_path):
    state = tmp_path / "state"
    state.mkdir()
    runtime = tmp_path / "runtime.service"
    return SimpleNamespace(
        STATE=state,
        RUNTIME_UNIT=runtime,
        unit_state=lambda: {"ActiveState": "inactive", "MainPID": "0"},
        expose_reports=lambda p: None,
        vm_unit=lambda r: "unit " + r,
        run_vm=lambda *a, **k: pytest.fail("uncertain guest relaunched"),
    )


def test_campaign_interrupted_launch_blocked_and_preserved(journal, tmp_path):
    h = fake_host(tmp_path)
    tx = tmp_path / "evidence"
    tx.mkdir()
    (tx / "scenario").mkdir()
    inputs = {"scenario": "scenario", "base_sha256": "base", "source": "fixture"}
    journal.append("INTENT", "scenario", inputs)
    journal.append("LAUNCH_INTENT", "scenario", inputs, {"run_id": "id", "sha256": "digest"})
    result = campaign.run_stage(
        h, {"harness_source": "fixture"}, journal, tx, "scenario", Path("base"), "base"
    )
    assert result["status"] == "BLOCKED"
    assert journal.stage("scenario")["event"] == "INTERRUPTED"
    assert list((tx / "scenario").glob("interruption-*.json"))
    assert (
        campaign.run_stage(
            h, {"harness_source": "fixture"}, journal, tx, "scenario", Path("base"), "base"
        )["status"]
        == "BLOCKED"
    )


def test_terminal_blocked_report_adopted_without_reexecution(journal, tmp_path):
    h = fake_host(tmp_path)
    tx = tmp_path / "evidence"
    target = tx / "scenario"
    target.mkdir(parents=True)
    io.save_new(
        target / "report.json",
        {"source": "fixture", "scenario": "scenario", "status": "BLOCKED", "run_id": "id"},
    )
    inputs = {"scenario": "scenario", "base_sha256": "base", "source": "fixture"}
    journal.append("INTENT", "scenario", inputs)
    journal.append("LAUNCH_INTENT", "scenario", inputs, {"run_id": "id", "sha256": "digest"})
    args = (h, {"harness_source": "fixture"}, journal, tx, "scenario", Path("base"), "base")
    assert campaign.run_stage(*args)["status"] == "BLOCKED"
    # Later unrelated work must not be claimed by a completed earlier stage.
    (h.STATE / "run").mkdir()
    (h.STATE / "run/later-stage").write_text("preserve")
    assert campaign.run_stage(*args)["status"] == "BLOCKED"
    assert (h.STATE / "run/later-stage").read_text() == "preserve"
    (target / "report.json").write_text("{}")
    with pytest.raises(RuntimeError, match="report_changed"):
        campaign.run_stage(*args)


def test_unproven_success_never_adopted(tmp_path):
    io.save_new(
        tmp_path / "report.json",
        {"source": "s", "scenario": "x", "status": "PASS", "run_id": "run"},
    )
    with pytest.raises(RuntimeError, match="without_launch"):
        campaign.verify_vm_report(None, {"harness_source": "s"}, "x", tmp_path, None)


def test_completed_exited_service_is_stopped_not_restarted(tmp_path):
    h = fake_host(tmp_path)
    h.RUNTIME_UNIT.write_text("known unit")
    h.unit_state = lambda: {"ActiveState": "active", "SubState": "exited", "MainPID": "0"}
    calls = []
    h.stop_unit = lambda: calls.append("stop")
    campaign.stop_owned_guest(h, {"result": {"sha256": io.sha_file(h.RUNTIME_UNIT)}})
    assert calls == ["stop"]
    with pytest.raises(RuntimeError, match="without_durable"):
        campaign.stop_owned_guest(h, None)


def test_reconstruct_missing_runtime_only_from_approved_generator(monkeypatch, tmp_path):
    unit = tmp_path / "missing.service"
    evidence = tmp_path / "evidence"
    evidence.mkdir()
    monkeypatch.setattr(host, "RUNTIME_UNIT", unit)
    monkeypatch.setattr(
        host, "prepare_unit", lambda: {"LoadState": "loaded" if unit.exists() else "not-found"}
    )
    commands = []

    def manager(a):
        commands.append(a)
        if a[1] == "show":
            return f"FragmentPath={unit}\nDropInPaths=\nNeedDaemonReload=no\n"

    monkeypatch.setattr(host, "command", manager)
    run = str(uuid.uuid4())
    descriptor = host.reconstruct_unit(run, evidence, "approved-source")
    assert unit.read_text() == host.vm_unit(run) == descriptor["content"]
    assert descriptor["sha256"] == hashlib.sha256(unit.read_bytes()).hexdigest()
    assert [a[1] for a in commands] == ["daemon-reload", "show"]
    assert io.read_json(evidence / "runtime-unit.json") == descriptor


def test_reconstruction_refuses_active_service_and_untrusted_files(monkeypatch, tmp_path):
    unit = tmp_path / "runtime.service"
    monkeypatch.setattr(host, "RUNTIME_UNIT", unit)

    def active():
        raise RuntimeError("staging_vm_already_running")

    monkeypatch.setattr(host, "prepare_unit", active)
    with pytest.raises(RuntimeError, match="already_running"):
        host.reconstruct_unit(str(uuid.uuid4()), tmp_path, "s")
    assert not list(tmp_path.iterdir())
    monkeypatch.setattr(host, "prepare_unit", lambda: {"LoadState": "loaded"})
    unit.symlink_to(tmp_path / "absent")
    with pytest.raises(RuntimeError, match="untrusted_runtime"):
        host.reconstruct_unit(str(uuid.uuid4()), tmp_path, "s")


def test_archival_is_lossless_and_does_not_follow_links(tmp_path):
    original = tmp_path / "work"
    original.mkdir()
    (original / "disk").write_bytes(b"retained proof")
    tx = tmp_path / "transaction"
    tx.mkdir()
    before = io.inventory(original)
    result = campaign.archive(original, tx, "fixture")
    assert io.inventory(result) == before and not original.exists()
    original.symlink_to(result, target_is_directory=True)
    with pytest.raises(RuntimeError, match="link_forbidden"):
        campaign.archive(original, tx, "unsafe")


def test_runtime_retirement_is_exact_and_idempotent(monkeypatch, tmp_path):
    from tools import supervised_development_staging_recovery as recovery

    unit = tmp_path / "runtime.service"
    unit.write_text("expected unit")
    descriptor = {"sha256": io.sha_file(unit)}
    monkeypatch.setattr(host, "RUNTIME_UNIT", unit)
    monkeypatch.setattr(recovery, "trusted", lambda p: None)  # unprivileged fixture only
    monkeypatch.setattr(
        host, "prepare_unit", lambda: {"LoadState": "loaded" if unit.exists() else "not-found"}
    )
    calls = []
    monkeypatch.setattr(host, "command", lambda args: calls.append(args))
    host.retire_unit(descriptor)
    host.retire_unit(descriptor)
    assert not unit.exists() and calls == [["systemctl", "daemon-reload"]]
    unit.write_text("different service")
    with pytest.raises(RuntimeError, match="retirement_identity_changed"):
        host.retire_unit(descriptor)
    assert unit.read_text() == "different service"


def test_retirement_genuine_manager_error_preserves_definition(monkeypatch, tmp_path):
    unit = tmp_path / "runtime.service"
    unit.write_text("unit")
    monkeypatch.setattr(host, "RUNTIME_UNIT", unit)

    def denied():
        raise RuntimeError("Access denied")

    monkeypatch.setattr(host, "prepare_unit", denied)
    with pytest.raises(RuntimeError, match="Access denied"):
        host.retire_unit({"sha256": io.sha_file(unit)})
    assert unit.exists()


@pytest.fixture(scope="module")
def synthetic_results(tmp_path_factory):
    # Exercise both full driver contracts rather than fabricating assertion names.
    from tools.tests.test_supervised_development_staging_driver import Realm

    def execute(index):
        with pytest.MonkeyPatch.context() as patch:
            realm = Realm(tmp_path_factory.mktemp("staging-events"), patch)
            try:
                code, outcome = realm.execute(index)
                assert code == 0 and outcome["status"] == "PASS"
                return outcome["events"]
            finally:
                realm.controller.close()
                realm.admission.close()
                realm.operator.close()

    return {i: execute(i) for i in (8, 19)}


@pytest.mark.parametrize(
    "interrupt",
    [
        False,
        True,
        "lost_checkpoint",
        "same_boot",
        "changed_unit",
        "assertion",
        "security",
        "infrastructure",
        "cleanup",
        "failed_cleanup",
        "lost_stop",
        "lost_failure_receipt",
        "lost_launch",
        "progress_error",
        "base_failure",
        "last_failure",
        "reused_key",
        "duplicate_run",
        "wrong_unit",
    ],
)
def test_complete_campaign_orchestration_and_resume_with_synthetic_transport(
    monkeypatch, tmp_path, interrupt, synthetic_results
):
    """Real journal/files, fake VM transport: NEVER actual qualification evidence."""
    import shutil
    from tools import supervised_development_staging_recovery as recovery
    from tools.supervised_development_staging import SCENARIOS, REQUIRED_ASSERTIONS, contract

    digest = "a" * 64
    root_parent = tmp_path / "assets"
    root_parent.mkdir()
    evidence = tmp_path / "evidence"
    evidence.mkdir()
    state = tmp_path / "state"
    state.mkdir()
    directory = tmp_path / "prepared"
    directory.mkdir()
    io.save_new(
        root_parent / "infrastructure.json", {"version": 1, "mask": "/dev/null", "packages": {}}
    )
    value = {
        **contract(),
        "harness_source": "fixture",
        "media_sha256": "m",
        "image_sha256": io.sha_file(root_parent / "infrastructure.json"),
    }
    # Avoid host-specific mask/proc dependencies while retaining production code
    # orchestration. Only test transport/filesystem seams are substituted.
    real_path = campaign.Path
    mask = tmp_path / "mask"
    mask.symlink_to("/dev/null")
    ksm = tmp_path / "ksm"
    ksm.write_text("0")
    monkeypatch.setattr(
        campaign,
        "Path",
        lambda p: (
            mask
            if p == "/etc/systemd/system/qemu-kvm.service"
            else ksm
            if p == "/sys/kernel/mm/ksm/run"
            else real_path(p)
        ),
    )
    monkeypatch.setattr(campaign.os, "geteuid", lambda: 0)
    monkeypatch.setattr(campaign.os, "chown", lambda *a: None)
    monkeypatch.setenv("SUDO_USER", "aaron")
    monkeypatch.setenv("SUDO_UID", "1000")
    monkeypatch.setattr(recovery, "trusted", lambda p: None)
    calls = []
    h = SimpleNamespace(
        ROOT_PARENT=root_parent,
        RUNTIME_UNIT=tmp_path / "vm.service",
        ROOT=root_parent / digest,
        EVIDENCE=evidence,
        STATE=state,
        IMAGE="image",
        validate_bundle=lambda *a: value,
        host_preflight=lambda *a: {"ksm_run": "0"},
        protected_guardian=lambda: {"trusted": True, "state": "STOPPED", "generation": "test"},
        inspect_packages=lambda *a: {},
        command=lambda a: "inactive" if "qemu-kvm.service" in a else "",
        expose_reports=lambda p: None,
        vm_unit=lambda run: "unit " + run,
        unit_state=lambda: {"ActiveState": "inactive", "MainPID": "0"},
        successful_exit=lambda terminal, invocation: terminal["InvocationID"] == invocation,
    )

    def copy(source, target, manifest):
        target.mkdir()
        (target / "image").write_bytes(b"fixture image")

    h.copy_verified = copy

    def image_tool(args, log):
        calls.append(args[0])
        if args[0] == "convert":
            shutil.copyfile(args[-2], args[-1])

    h.image_tool = image_tool
    h.retire_unit = lambda r: None
    failed = SCENARIOS[-1] if interrupt == "last_failure" else SCENARIOS[2]
    cleanup_calls = []

    def retain(destination):
        if destination.name == failed:
            cleanup_calls.append(destination.name)
            if interrupt in ("cleanup", "failed_cleanup") and len(cleanup_calls) == 1:
                raise OSError("fixture disk retention failed")
        os.rename(state / "run", destination / "guest-state")

    h.retain_disk = retain

    original_save = campaign.save_new

    def save(path, value):
        if interrupt == "progress_error" and path.name == "progress-3.json" and not cut:
            cut.append(True)
            raise OSError("fixture progress unavailable")
        original_save(path, value)

    monkeypatch.setattr(campaign, "save_new", save)
    cut = []
    append = Journal.append

    def checkpoint(self, event, stage, *args, **kwargs):
        append(self, event, stage, *args, **kwargs)
        if not cut and (
            (interrupt == "lost_stop" and stage == "campaign_stop" and event == "INTENT")
            or (interrupt == "lost_failure_receipt" and stage == failed and event == "COMMITTED")
        ):
            cut.append(True)
            raise PowerCut()

    monkeypatch.setattr(Journal, "append", checkpoint)

    def vm(manifest, scenario, base, target, before_launch, known_units):
        calls.append(scenario)
        target.mkdir()
        run = str(uuid.uuid4())
        if scenario == failed and interrupt == "duplicate_run":
            run = io.read_json(target.parent / "launch-base.json")["run_id"]
        content = h.vm_unit(run)
        if scenario == failed and interrupt == "wrong_unit":
            content += " wrong"
        descriptor = {
            "source": "fixture",
            "run_id": run,
            "content": content,
            "sha256": hashlib.sha256(content.encode()).hexdigest(),
        }
        io.save_new(target / "runtime-unit.json", descriptor)
        work = state / "run"
        work.mkdir()
        io.save_new(
            work / "staging-owner.json",
            {"source": "fixture", "scenario": scenario, "evidence": str(target)},
        )
        (work / "guest.qcow2").write_bytes(b"synthetic guest")

        if scenario == failed and interrupt == "infrastructure":
            raise OSError("fixture prelaunch failure")
        before_launch(descriptor)
        if scenario == failed and interrupt == "lost_launch":
            raise PowerCut()
        if interrupt is True and scenario == SCENARIOS[0]:
            raise RuntimeError("simulated collector process interruption")
        events = []

        def emit(event):
            events.append(
                {
                    "source": "fixture",
                    "scenario": scenario,
                    "run_id": run,
                    "sequence": len(events),
                    **event,
                }
            )

        if scenario == "image_preparation":
            emit(
                {
                    "event": "prepared",
                    "kernel": value["guest"]["kernel"],
                    "authority_initialized": False,
                    "reconstruction": {
                        "first_boot": str(uuid.uuid4()),
                        "second_boot": str(uuid.uuid4()),
                        "unit_sha256": descriptor["sha256"],
                    },
                }
            )
        elif scenario in (SCENARIOS[8], SCENARIOS[19]):
            for event in synthetic_results[SCENARIOS.index(scenario)]:
                emit({**event, "source": "fixture", "run_id": run})
            events[0]["evidence"] = {**events[0]["evidence"], "source": "fixture", "run_id": run}
        else:
            key = hashlib.sha256(run.encode()).hexdigest()
            if scenario == failed and interrupt == "reused_key":
                key = io.read_json(target.parent / SCENARIOS[0] / "report.json")["events"][0][
                    "evidence"
                ]["key_id"]
            names = [
                *REQUIRED_ASSERTIONS[scenario],
                "fixture_a",
                "fixture_b",
                "fixture_c",
                "fixture_d",
                "fixture_e",
            ]
            for name in names:
                emit({"event": "assertion", "name": name, "passed": True})
            events[0]["evidence"] = {
                "run_id": run,
                "scenario": scenario,
                "source": "fixture",
                "status": "PASS",
                "production_authority": False,
                "worker": 995,
                "key_id": key,
                "checks": {k: key for k in io.READINESS_CHECKS},
            }
            for name in ("units", "journal"):
                emit(
                    {
                        "event": "diagnostic",
                        "name": name,
                        "returncode": 0,
                        "stdout": "",
                        "stderr": "",
                    }
                )
            emit(
                {
                    "event": "final",
                    "elapsed_seconds": 1,
                    "task_records": [],
                    "simulated_calls": [],
                    "status": "PASS",
                    "guardian_stopped": True,
                    "real_spend_microusd": 0,
                    "assertions": names,
                    "assertion_count": len(names),
                }
            )
        if scenario == "image_preparation":
            proof = events[0]["reconstruction"]
            if interrupt == "same_boot":
                proof["second_boot"] = proof["first_boot"]
            if interrupt == "changed_unit":
                proof["unit_sha256"] = "b" * 64
        status = "PREPARED" if scenario == "image_preparation" else "PASS"
        if scenario == "image_preparation" and interrupt == "base_failure":
            status = "BLOCKED"
        if scenario == failed:
            if interrupt in (
                "assertion",
                "failed_cleanup",
                "lost_stop",
                "lost_failure_receipt",
                "last_failure",
            ):
                events[0]["passed"] = False
                events[-1].update(status="BLOCKED", error="fixture assertion failed")
                status = "BLOCKED"
            if interrupt == "security":
                # A purported PASS cannot override the independent serial check.
                events[-1]["guardian_stopped"] = False
        (target / "serial.raw").write_bytes(b"".join(io.frame(e) for e in events))
        io.save_new(target / "started-unit.json", {"InvocationID": run})
        io.save_new(target / "terminal-unit.json", {"InvocationID": run})
        io.save_new(
            target / "report.json",
            {
                "source": "fixture",
                "run_id": run,
                "scenario": scenario,
                "status": status,
                "events": events,
            },
        )

        if interrupt == "lost_checkpoint" and scenario == SCENARIOS[0]:
            raise PowerCut()

    h.run_vm = vm
    first = campaign.install(h, directory, digest)
    assert first["status"] == ("BLOCKED" if interrupt else "PASS")
    report = io.read_json(Path(first["report"]))
    if interrupt in ("cleanup", "failed_cleanup"):
        assert cleanup_calls == [failed]
        assert report["cleanup_pending"] is True
        assert (state / "run/guest.qcow2").exists()
        pending = campaign.open_journal(h.ROOT, campaign.identity(value, digest))
        try:
            assert pending.stage("campaign_stop")["event"] == "INTENT"
        finally:
            pending.close()
    if interrupt == "progress_error":
        assert not Path(first["report"]).with_name("progress-3.json").exists()
    original_calls = calls.copy()
    second = campaign.install(h, directory, digest)
    assert first["report"] != second["report"]
    if not interrupt or interrupt == "lost_checkpoint":
        assert second["status"] == "PASS"
        assert all(calls.count(s) == 1 for s in SCENARIOS)
        assert io.read_json(Path(second["report"]))["coverage"]["passed"] == 21
        assert calls.count("image_preparation") == 1 and calls.count("convert") == 1
        if not interrupt:
            assert calls == original_calls
        return

    third = campaign.install(h, directory, digest)
    assert calls == original_calls
    assert second["status"] == third["status"] == "BLOCKED"
    assert io.read_json(Path(first["report"])) == report
    tx = Path(report["transaction"])
    if interrupt in ("same_boot", "changed_unit", "base_failure"):
        if interrupt != "base_failure":
            assert "guest_reconstruction_not_proven" in report["error"]
        assert calls == ["image_preparation"]
        assert report["base_preparation"]["status"] == "BLOCKED"
        assert all(row["status"] == "NOT_RUN" for row in report["coverage"]["scenarios"])
        return

    if interrupt is True:
        failed = SCENARIOS[0]
    index = SCENARIOS.index(failed)
    assert calls == ["image_preparation", "convert", "compare", *SCENARIOS[: index + 1]]
    assert not (state / "run").exists()
    assert (tx / failed / "guest-state/guest.qcow2").read_bytes() == b"synthetic guest"
    assert all(not (tx / name).exists() for name in SCENARIOS[index + 1 :])
    for attempt in (first, second, third):
        if attempt == first and cut and interrupt != "progress_error":
            continue  # simulated power loss, only the recovered report is complete
        if attempt == first and interrupt == "lost_launch":
            continue
        path = Path(attempt["report"])
        data = io.read_json(path)
        assert data["first_failure"]["scenario"] == failed
        assert data["coverage"]["passed"] == index
        assert [r["status"] for r in data["coverage"]["scenarios"]] == (
            ["PASS"] * index + ["BLOCKED"] + ["NOT_RUN"] * (20 - index)
        )
        assert path.with_suffix(".html").read_text().count("NOT_RUN") == 20 - index
        assert data["results"][-1]["evidence_directory"] == str(tx / failed)
        assert len(data["results"]) == index + 1
    j = campaign.open_journal(h.ROOT, campaign.identity(value, digest))
    try:
        assert j.stage("campaign_stop")["event"] == "COMMITTED"
        assert all(j.stage(name) is None for name in SCENARIOS[index + 1 :])
        with pytest.raises(RuntimeError, match="campaign_permanently_stopped"):
            campaign.run_stage(h, value, j, tx, "another_guest", None, "hash")
    finally:
        j.close()
    if interrupt in (
        "assertion",
        "lost_stop",
        "lost_failure_receipt",
        "last_failure",
        "failed_cleanup",
    ):
        original = io.read_json(tx / failed / "report.json")
        assert original["events"][0]["passed"] is False
        assert io.frame(original["events"][0]) in (tx / failed / "serial.raw").read_bytes()
        if interrupt != "failed_cleanup":
            assert (
                io.read_json(Path(second["report"]))["results"][-1]["events"] == original["events"]
            )
    if interrupt == "security":
        assert "required_scenario_assertions_missing" in report["error"]
        assert io.read_json(tx / failed / "report.json")["events"][-1]["guardian_stopped"] is False
    if interrupt == "infrastructure":
        assert "fixture prelaunch failure" in report["error"]
        assert not (tx / f"launch-{failed}.json").exists()
    if interrupt in ("cleanup", "failed_cleanup"):
        assert "fixture disk retention failed" in report["error"]
    if interrupt == "progress_error":
        assert "fixture progress unavailable" in report["error"]


class PowerCut(BaseException):
    """Skip normal exception recovery, then reopen the on-disk journal."""


@pytest.mark.parametrize(
    "boundary",
    [
        "intent",
        "directory",
        "owner",
        "descriptor",
        "launch",
        "witness",
        "start",
        "started-unit",
        "serial",
        "terminal-unit",
        "partial-report",
        "report",
        "archive",
        "commit",
        "missing-owner",
        "lost-report",
        "lost-evidence",
    ],
)
def test_crash_at_each_launch_boundary(tmp_path, monkeypatch, boundary):
    h = fake_host(tmp_path)
    tx = tmp_path / "transaction"
    tx.mkdir()
    evidence = tx / "scenario"
    work = h.STATE / "run"
    path = tmp_path / "history"
    identity = {"source": "fixture"}
    starts = []
    armed = True

    def cut(point):
        nonlocal armed
        if armed and point == boundary:
            armed = False
            raise PowerCut()

    def retain(destination):
        os.rename(work, destination / "guest-state")
        cut("archive")

    h.retain_disk = retain
    h.retire_unit = lambda r: None

    def vm(value, scenario, base, target, before_launch, known_units):
        target.mkdir()
        work.mkdir()
        cut("directory")
        io.save_new(
            work / "staging-owner.json",
            {"source": "fixture", "scenario": scenario, "evidence": str(target)},
        )
        cut("owner")
        (work / "guest.qcow2").write_bytes(b"evidence")
        content = h.vm_unit("run")
        descriptor = {
            "source": "fixture",
            "run_id": "run",
            "content": content,
            "sha256": hashlib.sha256(content.encode()).hexdigest(),
        }
        io.save_new(target / "runtime-unit.json", descriptor)
        cut("descriptor")
        before_launch(descriptor)
        cut("witness")
        starts.append("start")
        cut("start")
        io.save_new(target / "started-unit.json", {"InvocationID": "instance"})
        cut("started-unit")
        (target / "serial.raw").write_bytes(b"partial")
        cut("serial")
        io.save_new(target / "terminal-unit.json", {"InvocationID": "instance"})
        cut("terminal-unit")
        if boundary == "partial-report":
            (target / "report.json").write_text('{"status":')
            cut(boundary)
        if boundary == "missing-owner":
            (work / "staging-owner.json").unlink()
            cut(boundary)
        if boundary == "lost-evidence":
            target.rename(tx / "lost")
            cut(boundary)
        io.save_new(
            target / "report.json",
            {"source": "fixture", "scenario": scenario, "status": "BLOCKED", "run_id": "run"},
        )
        if boundary == "lost-report":
            (target / "report.json").unlink()
            cut(boundary)
        cut("report")

    h.run_vm = vm

    def attempt(first=False):
        j = Journal(path, identity, create=first)
        try:
            j.session(str(uuid.uuid4()), actor_uid=1000)
            append = j.append

            def checkpoint(event, *args):
                append(event, *args)
                if event in ("INTENT", "LAUNCH_INTENT", "COMMITTED"):
                    cut(
                        {"INTENT": "intent", "LAUNCH_INTENT": "launch", "COMMITTED": "commit"}[
                            event
                        ]
                    )

            monkeypatch.setattr(j, "append", checkpoint)
            result = campaign.run_stage(
                h, identity | {"harness_source": "fixture"}, j, tx, "scenario", Path("base"), "base"
            )
            assert result["status"] == "BLOCKED"
        finally:
            j.close()

    with pytest.raises(PowerCut):
        attempt(True)
    for _ in range(3):
        if boundary == "missing-owner":
            with pytest.raises(RuntimeError, match="unregistered_private"):
                attempt()
            assert (work / "guest.qcow2").read_bytes() == b"evidence"
        else:
            attempt()
    assert len(starts) == (0 if boundary in ("launch", "witness") else 1)
    j = Journal(path, identity)
    try:
        assert sum(e["event"] == "LAUNCH_INTENT" for e in j.verify()[0]) == 1
        assert j.stage("scenario")["event"] == (
            "COMMITTED"
            if boundary
            in ("intent", "directory", "owner", "descriptor", "report", "archive", "commit")
            else "INTERRUPTED"
        )
    finally:
        j.close()


@pytest.mark.parametrize(
    "point", ["stop", "interrupted", "cleanup_intent", "cleanup_committed", "interruption_file"]
)
def test_second_crash_during_recovery_never_restarts(tmp_path, journal, monkeypatch, point):
    h = fake_host(tmp_path)
    tx = tmp_path / "tx"
    (tx / "scenario").mkdir(parents=True)
    inputs = {"scenario": "scenario", "base_sha256": "base", "source": "fixture"}
    journal.append("INTENT", "scenario", inputs)
    journal.append("LAUNCH_INTENT", "scenario", inputs, {"run_id": "id", "sha256": "sha"})
    args = (h, {"harness_source": "fixture"}, journal, tx, "scenario", Path("base"), "base")
    append = journal.append

    def checkpoint(event, stage, *args):
        append(event, stage, *args)
        if (event == "INTERRUPTED" and point == "interrupted") or (
            stage == "cleanup_scenario" and point == "cleanup_" + event.lower()
        ):
            raise PowerCut()

    def fail(*args):
        raise PowerCut()

    with monkeypatch.context() as m:
        m.setattr(journal, "append", checkpoint)
        if point == "stop":
            m.setattr(campaign, "stop_owned_guest", fail)
        if point == "interruption_file":
            m.setattr(campaign, "save_new", fail)
        with pytest.raises(PowerCut):
            campaign.run_stage(*args)
    assert journal.stage("scenario")["event"] == "INTERRUPTED"
    for _ in range(3):
        assert campaign.run_stage(*args)["status"] == "BLOCKED"


def test_rollback_witness_and_manager_failure_block_relaunch(tmp_path, journal):
    h = fake_host(tmp_path)
    tx = tmp_path / "tx"
    (tx / "scenario").mkdir(parents=True)
    inputs = {"scenario": "scenario", "base_sha256": "base", "source": "fixture"}
    journal.append("INTENT", "scenario", inputs)
    desc = {"run_id": "id", "sha256": "sha"}
    io.save_new(tx / "launch-scenario.json", desc)
    args = (h, {"harness_source": "fixture"}, journal, tx, "scenario", Path("base"), "base")
    with pytest.raises(RuntimeError, match="witness_conflict"):
        campaign.run_stage(*args)
    journal.append("LAUNCH_INTENT", "scenario", inputs, desc)

    def denied():
        raise PermissionError("manager refused")

    h.unit_state = denied
    for _ in range(3):
        with pytest.raises(PermissionError, match="manager refused"):
            campaign.run_stage(*args)
        assert journal.stage("scenario")["event"] == "INTERRUPTED"


@pytest.mark.parametrize(
    "override",
    [
        "FragmentPath=/etc/systemd/system/other.service",
        "DropInPaths=/etc/override.conf",
        "NeedDaemonReload=yes",
    ],
)
def test_systemd_must_use_the_exact_published_unit(tmp_path, monkeypatch, override):
    path = tmp_path / "vm.service"
    monkeypatch.setattr(host, "RUNTIME_UNIT", path)
    monkeypatch.setattr(host, "prepare_unit", lambda: {"LoadState": "loaded"})
    props = dict(FragmentPath=str(path), DropInPaths="", NeedDaemonReload="no")
    k, v = override.split("=")
    props[k] = v
    monkeypatch.setattr(
        host, "command", lambda args: "\n".join(f"{key}={val}" for key, val in props.items())
    )
    with pytest.raises(RuntimeError, match="runtime_unit_overridden"):
        host.reconstruct_unit(str(uuid.uuid4()), tmp_path, "fixture")
