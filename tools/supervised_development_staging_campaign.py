"""Source-bound, reboot-aware staging campaign. No host package installation.

Reauthentication is mandatory on every invocation. Durable launch intents fence
uncertain execution; verified terminal evidence can be adopted without launching
again. Pure preparation is resumable with preserved partial artifacts.
"""

from __future__ import annotations

from contextlib import nullcontext
from tools import supervised_development_staging_diagnostics as diag
from tools import supervised_development_staging_deadline as deadlines
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import time
import traceback
import uuid

from tools.supervised_development_staging import SCENARIOS
from tools.supervised_development_staging_io import (
    encoded,
    inventory,
    read_json,
    save_new,
    sha_file,
)
from tools.supervised_development_staging_journal import Journal, sync_directory
from tools import supervised_development_staging_recovery as recovery


def require(value, reason):
    if not value:
        raise RuntimeError(reason)


def identity(value, digest):
    return {
        "version": 1,
        "source": value["harness_source"],
        "manifest": digest,
        "media": value["media_sha256"],
        "image": value["image_sha256"],
        "limits": value["limits"],
        "kernel": value["guest"]["kernel"],
        "production_authority": False,
        "owner_uid": 1000,
    }


def open_journal(root, expected):
    require(not root.is_symlink(), "campaign_root_link_forbidden")
    if root.exists():
        recovery.trusted(root)
    path = root / "checkpoints.sqlite3"
    require(not path.is_symlink(), "campaign_journal_link_forbidden")
    if path.exists():
        recovery.trusted(path)
        with sqlite3.connect(path) as db:
            header = json.loads(
                db.execute("SELECT value FROM meta WHERE name='identity'").fetchone()[0]
            )
        require(
            {k: v for k, v in header.items() if k != "transaction"} == expected,
            "campaign_approval_changed",
        )
        require(
            str(uuid.UUID(header["transaction"])) == header["transaction"],
            "invalid_transaction_identity",
        )
        return Journal(path, header)
    if root.exists():
        # Only unpublished initialization databases may remain before the atomic
        # header publication. No installation/guest effect can precede it.
        require(
            all(
                p.name.startswith(".journal-init-") and p.is_file() and not p.is_symlink()
                for p in root.iterdir()
            ),
            "unregistered_campaign_artifacts",
        )
    else:
        root.mkdir(mode=0o755)
        sync_directory(root.parent)
    return Journal(path, {**expected, "transaction": str(uuid.uuid4())}, create=True)


def archive(path, transaction, label):
    if not path.exists():
        return None
    require(not path.is_symlink(), "archive_root_link_forbidden")
    before = inventory(path) if path.is_dir() else {"sha256": sha_file(path)}
    target = transaction / ("retained-" + label + "-" + uuid.uuid4().hex)
    os.rename(path, target)
    sync_directory(path.parent)
    sync_directory(transaction)
    after = inventory(target) if target.is_dir() else {"sha256": sha_file(target)}
    require(before == after, "archival_fingerprint_changed")
    save_new(transaction / (target.name + ".json"), {"path": str(target), "fingerprints": before})
    return target


def preparation(journal, name, inputs, effect, verify):
    prior = journal.stage(name)
    if prior and prior["event"] == "INTENT":
        require(prior["input"] == inputs, "stage_input_changed")
        require(journal.launch(name) is None, "launch_prevents_preparation_replay")
        journal.append(
            "PREPARATION_RESUME",
            name,
            prior["input"],
            {"reason": "fresh_authenticated_preparation_only"},
        )
        require(
            name in {"bundle", "legacy_preservation", "freeze_base"} or name.startswith("cleanup_"),
            "unapproved_preparation",
        )
        result = effect()
        verify(result)
        journal.append("COMMITTED", name, inputs, result)
        return result
    return journal.perform(name, inputs, effect, verify)


def helper_quiescence(host):
    # Helpers have their own 300-second manager deadline. Wait for those bounded
    # operations; never start a second helper against the same private state.
    deadline = time.monotonic() + 330
    while True:
        raw = host.command(
            [
                "systemctl",
                "list-units",
                "jarvis-staging-image*.service",
                "--state=active,activating,deactivating",
                "--no-legend",
                "--no-pager",
            ]
        )
        if not raw.strip():
            return
        require(time.monotonic() < deadline, "orphaned_image_helper_did_not_finish")
        time.sleep(1)


def known_units(host, journal, transaction):
    values = {recovery.PREDECESSOR["runtime_unit_sha256"]}
    for event in journal.verify()[0]:
        if event["event"] == "LAUNCH_INTENT":
            values.add(event["result"]["sha256"])
    # Preparation can have published a unit but not issued launch intent yet.
    for path in transaction.glob("*/runtime-unit.json"):
        descriptor = read_json(path)
        require(descriptor["source"] == journal.identity["source"], "descriptor_source_changed")
        bounds = {}
        if "runtime_seconds" in descriptor:
            phase = "image_preparation" if path.parent.name == "base" else path.parent.name
            require(0 < descriptor["runtime_seconds"] <= diag.CAPS[phase], "invalid_prior_deadline")
            bounds["seconds"] = descriptor["runtime_seconds"]
        raw = host.vm_unit(descriptor["run_id"], **bounds)
        require(
            raw == descriptor["content"]
            and hashlib.sha256(raw.encode()).hexdigest() == descriptor["sha256"],
            "descriptor_not_approved_source",
        )
        values.add(descriptor["sha256"])
    return values


def verify_vm_report(host, value, scenario, evidence, launch):
    report = read_json(evidence / "report.json", 32 * 1024**2)
    require(
        report["source"] == value["harness_source"] and report["scenario"] == scenario,
        "run_report_identity_changed",
    )
    if launch is not None:
        require(report["run_id"] == launch["result"]["run_id"], "report_run_changed")
    diagnostic = "diagnostics" in value
    success = diag.COMPLETE if diagnostic else "PASS"
    if diagnostic:
        require(
            report.get("diagnostic_id") == value["diagnostics"]["id"]
            and report.get("qualification") == "NOT_RUN"
            and report.get("production_authority") is False
            and report.get("evidence_class") == diag.CLASS,
            "diagnostic_mode_changed",
        )
    else:
        require(
            "diagnostic_id" not in report
            and all("diagnostic_id" not in event for event in report.get("events", [])),
            "diagnostic_report_cannot_qualify",
        )
    if report["status"] in (success, "PREPARED"):
        require(
            not any(e.get("event") == "bootstrap_failure" for e in report.get("events", [])),
            "guest_bootstrap_failure_cannot_pass",
        )
        require(
            report["status"] == ("PREPARED" if scenario == "image_preparation" else success),
            "wrong_terminal_status",
        )
        require(
            launch is not None and report["run_id"] == launch["result"]["run_id"],
            "terminal_report_without_launch",
        )
        require(
            read_json(evidence / "runtime-unit.json") == launch["result"],
            "terminal_descriptor_changed",
        )
        require(
            read_json(evidence.parent / ("launch-" + evidence.name + ".json")) == launch["result"],
            "missing_launch_witness",
        )
        retained = evidence / "guest-state"
        work = retained if retained.exists() else host.STATE / "run"
        require(
            not work.is_symlink()
            and read_json(work / "staging-owner.json")
            == {"source": value["harness_source"], "scenario": scenario, "evidence": str(evidence)},
            "missing_verified_work_owner",
        )
        terminal = read_json(evidence / "terminal-unit.json")
        started = read_json(evidence / "started-unit.json")
        require(
            host.successful_exit(terminal, started["InvocationID"]),
            "terminal_systemd_evidence_invalid",
        )
        collector = diag.stream(
            value, run_id=report["run_id"], source=value["harness_source"], scenario=scenario
        )
        with (evidence / "serial.raw").open("rb") as stream:
            while chunk := stream.read(65536):
                collector.feed(chunk)
        require(
            not collector.buffer and collector.events == report["events"],
            "retained_serial_report_mismatch",
        )
        if scenario == "image_preparation":
            require(
                len(collector.events) == 1
                and collector.events[0].get("event") == "prepared"
                and collector.events[0].get("kernel") == value["guest"]["kernel"]
                and collector.events[0].get("authority_initialized") is False,
                "base_evidence_not_complete",
            )
            if diagnostic:
                require(
                    collector.events[0].get("diagnostic_id") == value["diagnostics"]["id"],
                    "wrong_base_scope",
                )
            probe = collector.events[0]["reconstruction"]
            boots = [str(uuid.UUID(probe[k])) for k in ("first_boot", "second_boot")]
            require(
                boots[0] != boots[1] and probe["unit_sha256"] == launch["result"]["sha256"],
                "guest_reconstruction_not_proven",
            )
        else:
            require(
                collector.result(0)["status"] == success, "required_scenario_assertions_missing"
            )
    else:
        require(report["status"] == "BLOCKED", "unknown_vm_outcome")
    return report


def owned_work(host, value, scenario, transaction, evidence, *, legacy=False):
    work = host.STATE / "run"
    require(not work.is_symlink(), "untrusted_private_work")
    if not work.exists():
        return
    marker = work / "staging-owner.json"
    require(work.is_dir() and not work.is_symlink(), "untrusted_private_work")
    if list(work.iterdir()) or (transaction / ("launch-" + evidence.name + ".json")).exists():
        require(marker.exists(), "unregistered_private_work_requires_review")
        require(
            read_json(marker)
            == {"source": value["harness_source"], "scenario": scenario, "evidence": str(evidence)},
            "private_work_owner_changed",
        )
    state = host.unit_state()
    require(
        state["ActiveState"] in ("inactive", "failed") and state["MainPID"] == "0",
        "cannot_archive_active_guest",
    )
    require(not (evidence / "guest-state").exists(), "duplicate_retained_guest_state")
    if evidence.exists():
        host.retain_disk(evidence)
    else:
        archive(work, transaction, "unlaunched-work")


def stop_owned_guest(host, launch):
    state = host.unit_state()
    if state["ActiveState"] in ("inactive", "failed") and state["MainPID"] == "0":
        return
    require(launch is not None, "active_vm_without_durable_launch_intent")
    descriptor = launch["result"]
    require(
        host.RUNTIME_UNIT.is_file()
        and not host.RUNTIME_UNIT.is_symlink()
        and sha_file(host.RUNTIME_UNIT) == descriptor["sha256"],
        "active_vm_descriptor_changed",
    )
    if state["MainPID"] == "0":
        require(
            state["ActiveState"] == "active" and state["SubState"] == "exited",
            "active_vm_pid_missing",
        )
    else:
        argv = (
            (Path("/proc") / state["MainPID"] / "cmdline").read_bytes().rstrip(b"\0").split(b"\0")
        )
        require(
            [p.decode() for p in argv] == host.qemu_arguments(descriptor["run_id"]),
            "active_vm_process_identity_changed",
        )
    host.stop_unit()


class RetentionFailed(RuntimeError):
    """Do not retry a failed disk handoff during the same authentication."""


def run_stage(host, value, journal, transaction, scenario, base, base_sha):
    if "diagnostics" in value:
        require(scenario in (diag.BASE, *diag.overlays(value)), "diagnostic_phase_outside_scope")
    stage = "base" if scenario == "image_preparation" else scenario
    evidence = transaction / stage
    inputs = {"scenario": scenario, "base_sha256": base_sha, "source": value["harness_source"]}
    prior = journal.stage(stage)
    if journal.stage("campaign_stop"):
        require(prior and prior["event"] == "COMMITTED", "campaign_permanently_stopped")

    def verify(receipt):
        require(
            receipt["report_sha256"] == sha_file(evidence / "report.json"),
            "completed_run_report_changed",
        )
        verify_vm_report(host, value, scenario, evidence, journal.launch(stage))

    witness = transaction / ("launch-" + stage + ".json")
    launch = journal.launch(stage)
    if prior:
        require(prior["input"] == inputs, "stage_input_changed")
    if witness.exists() or witness.is_symlink():
        require(
            launch is not None and read_json(witness) == launch["result"], "launch_witness_conflict"
        )

    def authorize_start(descriptor):
        require(
            read_json(evidence / "runtime-unit.json") == descriptor, "launch_descriptor_changed"
        )
        sync_directory(transaction)
        if "diagnostics" in value:
            require(
                0 < descriptor["runtime_seconds"] <= diag.CAPS[scenario],
                "diagnostic_deadline_changed",
            )
            require(
                descriptor["content"]
                == host.vm_unit(descriptor["run_id"], seconds=descriptor["runtime_seconds"]),
                "diagnostic_unit_changed",
            )
        else:
            require(
                "runtime_seconds" not in descriptor
                and descriptor["content"] == host.vm_unit(descriptor["run_id"]),
                "qualification_unit_changed",
            )
        require(
            not any(
                event["event"] == "LAUNCH_INTENT"
                and event["result"]["run_id"] == descriptor["run_id"]
                for event in journal.verify()[0]
            ),
            "duplicate_launch_identity",
        )
        journal.append("LAUNCH_INTENT", stage, inputs, descriptor)
        # Exclusive, independently fsynced second record before issuing start.
        save_new(witness, descriptor)

    def effect():
        require(
            not (host.STATE / "run").exists() and not (host.STATE / "run").is_symlink(),
            "private_work_not_quiescent",
        )
        require(journal.launch(stage) is None and not witness.exists(), "execution_already_fenced")
        launch_value = {**value, "base_sha256": base_sha}
        if "diagnostics" in value:
            launch_value["phase_end"] = deadlines.phase_end(value["diagnostic_end"], scenario)
        with (
            deadlines.guard(launch_value["phase_end"]) if "diagnostics" in value else nullcontext()
        ):
            host.run_vm(
                launch_value,
                scenario,
                base,
                evidence,
                before_launch=authorize_start,
                known_units=known_units(host, journal, transaction),
            )
        try:
            owned_work(host, value, scenario, transaction, evidence)
        except (Exception, KeyboardInterrupt, SystemExit) as exc:
            raise RetentionFailed("guest_state_retention_failed") from exc
        host.expose_reports(evidence)
        return {"report_sha256": sha_file(evidence / "report.json")}

    def cleanup():
        stop_owned_guest(host, launch)
        if host.RUNTIME_UNIT.exists() or host.RUNTIME_UNIT.is_symlink():
            host.retire_unit(launch["result"])
        owned_work(host, value, scenario, transaction, evidence)
        return {"quiescent": True}

    if launch is not None and prior["event"] != "COMMITTED":
        # No VM callback is reachable here. Only a validated terminal report
        # can be adopted. Fence missing/invalid proof before fallible cleanup.
        if prior["event"] == "INTENT":
            reason = "missing_terminal_report"
            if (evidence / "report.json").exists():
                try:
                    receipt = {"report_sha256": sha_file(evidence / "report.json")}
                    verify(receipt)
                except (ValueError, KeyError, TypeError, RuntimeError, OSError) as exc:
                    reason = f"{type(exc).__name__}: {exc}"[:2000]
                else:
                    cleanup()
                    journal.append("COMMITTED", stage, inputs, receipt)
                    return verify_vm_report(host, value, scenario, evidence, launch)
            outcome = {
                "status": "BLOCKED",
                "scenario": scenario,
                "source": value["harness_source"],
                "error": "interrupted_guest_never_replayed",
                "reason": reason,
                "evidence_directory": str(evidence),
            }
            journal.interrupted(stage, outcome)
        else:
            outcome = prior["result"]

        # Cleanup failures stop the campaign. Once committed, never touch the
        # private work of an unrelated, later stage on a subsequent invocation.
        def verify_cleanup(r):
            require(r == {"quiescent": True}, "cleanup_receipt_changed")

        preparation(journal, "cleanup_" + stage, inputs, cleanup, verify_cleanup)
        if evidence.exists():
            note = evidence / (
                "interruption-" + hashlib.sha256(encoded(launch["result"])).hexdigest() + ".json"
            )
            if not note.exists():
                save_new(note, outcome)
            require(read_json(note) == outcome, "interruption_record_changed")
            host.expose_reports(evidence)
        return outcome

    if prior and prior["event"] == "INTENT":
        require(
            not any(
                (evidence / p).exists()
                for p in ("started-unit.json", "terminal-unit.json", "serial.raw")
            ),
            "execution_evidence_without_launch",
        )
        stop_owned_guest(host, launch)
        descriptor = evidence / "runtime-unit.json"
        if descriptor.exists():
            record = read_json(descriptor)
            require(
                record["source"] == value["harness_source"], "runtime_descriptor_source_changed"
            )
            expected_unit = host.vm_unit(record["run_id"])
            require(
                record["content"] == expected_unit
                and record["sha256"] == hashlib.sha256(expected_unit.encode()).hexdigest(),
                "runtime_descriptor_not_approved_source",
            )
            host.retire_unit(record)
        if (evidence / "report.json").exists():
            # Root-collected terminal proof can complete a lost checkpoint.
            receipt = {"report_sha256": sha_file(evidence / "report.json")}
            verify(receipt)
            owned_work(host, value, scenario, transaction, evidence)
            journal.append("COMMITTED", stage, inputs, receipt)
        else:
            # The durable journal proves no start command could have been issued.
            owned_work(host, value, scenario, transaction, evidence)
            archive(evidence, transaction, "unlaunched-" + stage)
            journal.append(
                "PREPARATION_RESUME", stage, inputs, {"reason": "no_launch_intent_ever_issued"}
            )
            receipt = effect()
            verify(receipt)
            journal.append("COMMITTED", stage, inputs, receipt)
    else:
        journal.perform(stage, inputs, effect, verify)
    result = verify_vm_report(host, value, scenario, evidence, journal.launch(stage))
    # Archival precedes COMMITTED. Work from a later interrupted stage may
    # legitimately exist here; never attribute it to a completed earlier stage.
    return result


def qualify_stage(host, value, journal, transaction, scenario, base, base_sha, attempt, result):
    """Only a verified success may advance. A stopped campaign can only clean up."""
    is_base = scenario == "image_preparation"
    stage = "base" if is_base else scenario
    evidence = transaction / stage
    results = result["results"]
    stop = journal.stage("campaign_stop")
    defer_retention = False
    progress_started = False
    row = None
    if stop and stop["input"]["stage"] == stage:
        failure = stop["input"]
        require(failure["scenario"] == scenario, "campaign_failure_identity_changed")
    else:
        try:
            row = run_stage(host, value, journal, transaction, scenario, base, base_sha)
            success = diag.COMPLETE if "diagnostics" in value else "PASS"
            if row["status"] == ("PREPARED" if is_base else success):
                if is_base:
                    result["base_preparation"] = row
                else:
                    key = row["events"][0]["evidence"]["key_id"]
                    require(
                        all(prev["events"][0]["evidence"]["key_id"] != key for prev in results),
                        "reused_guest_operator_key",
                    )
                    progress_started = True
                    save_new(
                        attempt / f"progress-{len(results) + 1}.json", {"results": [*results, row]}
                    )
                    results.append(row)
                return True
            failure = {"stage": stage, "scenario": scenario, "error": None}
        except (Exception, KeyboardInterrupt, SystemExit) as exc:
            if stop:
                raise
            defer_retention = isinstance(exc, RetentionFailed)
            failure = {
                "stage": stage,
                "scenario": scenario,
                "error": traceback.format_exc()[-16000:],
            }
        # Do not replace an earlier stop if revalidation of the prefix failed.
        require(stop is None, "stopped_campaign_prefix_changed")
        # The INTENT itself is terminal, including if cleanup or reporting is interrupted.
        journal.append("INTENT", "campaign_stop", failure)

    result["first_failure"] = failure
    if failure["error"]:
        result["error"] = failure["error"]
        row = {
            "status": "BLOCKED",
            "scenario": scenario,
            "source": value["harness_source"],
            "error": failure["error"],
        }
    elif row is None:
        # Re-read only the immutable failed receipt, never enter the VM runner.
        prior = journal.stage(stage)
        if prior["event"] == "INTERRUPTED":
            row = prior["result"]
        else:
            require(
                prior["event"] == "COMMITTED"
                and prior["result"]["report_sha256"] == sha_file(evidence / "report.json"),
                "failed_run_report_changed",
            )
            row = verify_vm_report(host, value, scenario, evidence, journal.launch(stage))
    require(row["status"] == "BLOCKED" and row["scenario"] == scenario, "invalid_stop_outcome")
    row = {**row, "evidence_directory": str(evidence)}
    if is_base:
        result["base_preparation"] = row
        if row.get("error"):
            result["error"] = row["error"]
    else:
        results.append(row)

    if not stop or stop["event"] == "INTENT":
        # Normal terminal reports have already gone through run_vm's finally.
        # A transport/archival exception may have left a guest or disk behind.
        launch = journal.launch(stage)
        stop_owned_guest(host, launch)
        if launch and (host.RUNTIME_UNIT.exists() or host.RUNTIME_UNIT.is_symlink()):
            host.retire_unit(launch["result"])
        if defer_retention:
            result["cleanup_pending"] = True
            return False
        if journal.stage(stage) and evidence.is_dir():
            owned_work(host, value, scenario, transaction, evidence)
        journal.append("COMMITTED", "campaign_stop", failure, {"quiescent": True})
    else:
        require(
            stop["event"] == "COMMITTED" and stop["result"] == {"quiescent": True},
            "campaign_cleanup_receipt_changed",
        )
    if not is_base and not progress_started:
        save_new(attempt / f"progress-{len(results)}.json", {"results": results})
    return False


def preserve_predecessor(host, value, transaction):
    if value.get("retained_campaign"):
        work = host.STATE / "run"
        require(not work.exists() and not work.is_symlink(), "previous_guest_work_present")
        require(
            not host.RUNTIME_UNIT.exists()
            and not host.RUNTIME_UNIT.is_symlink()
            and host.unit_state()["LoadState"] == "not-found",
            "previous_runtime_unit_present",
        )
        return recovery.retained_checkpoint(host, value)
    if not value.get("continuation"):
        require(not (host.STATE / "run").exists(), "unreviewed_predecessor_work")
        return {"required": False}
    observation_path = transaction / "recovery-inspection.json"
    archived = transaction / "predecessor-unbooted-state"
    receipt = transaction / "recovery-preserved.json"
    if observation_path.exists():
        observation = read_json(observation_path, 32 * 1024**2)
        require(observation["predecessor"] == value["continuation"], "recovery_identity_changed")
        require(
            inventory(host.EVIDENCE / observation["predecessor"]["transaction"])
            == observation["original_evidence"],
            "original_evidence_changed",
        )
        if archived.exists():
            require(not (host.STATE / "run").exists(), "duplicate_predecessor_state")
            require(
                inventory(archived) == observation["retained_work"], "archived_predecessor_changed"
            )
            if not receipt.exists():
                save_new(
                    receipt,
                    {
                        "predecessor": value["continuation"],
                        "original_evidence_unchanged": True,
                        "recovered_durable_rename": True,
                    },
                )
        else:
            recovery.preserve(host, observation, transaction)
    else:
        observation = recovery.inspect(host, value)
        recovery.preserve(host, observation, transaction)
    return {
        "required": True,
        "receipt_sha256": sha_file(receipt),
        "observation_sha256": sha_file(observation_path),
    }


def install(host, directory, digest, *, diagnostic_end=None):
    require(
        os.geteuid() == 0
        and os.environ.get("SUDO_USER") == "aaron"
        and os.environ.get("SUDO_UID") == "1000",
        "local_owner_administrator_authentication_required",
    )
    value = host.validate_bundle(directory, digest)
    if "historical_media_gap" in value:
        require(
            diagnostic_end is None
            and "diagnostics" not in value
            and value.get("retained_campaign") == recovery.RETAINED
            and value["historical_media_gap"] == recovery.missing_media_policy(),
            "invalid_history_review",
        )
    diagnostic = diagnostic_end is not None
    diag.verify_mode(value, diagnostic)
    inventory_names = diag.overlays(value) if diagnostic else SCENARIOS
    if diagnostic:
        deadlines.consume(host, value, digest, diagnostic_end)
        value = {**value, "diagnostic_end": diagnostic_end}
    before = host.host_preflight(value, directory)
    guardian = host.protected_guardian()
    require(
        host.ROOT.parent == host.ROOT_PARENT and host.ROOT.name == digest,
        "versioned_asset_root_required",
    )
    infrastructure = host.ROOT_PARENT / "infrastructure.json"
    recovery.trusted(infrastructure)
    installed = read_json(infrastructure)
    host.inspect_packages(
        sorted(str(p) for p in (directory / "host-debs").glob("*.deb")), installed
    )
    require(not host.command(["dpkg", "--audit"]).strip(), "host_package_audit_failed")
    require(
        not host.command(["dpkg", "--verify", *installed["packages"]]).strip(),
        "host_package_files_changed",
    )
    mask = Path("/etc/systemd/system/qemu-kvm.service")
    require(mask.is_symlink() and os.readlink(mask) == "/dev/null", "qemu_protective_mask_changed")
    require(
        host.command(
            ["systemctl", "show", "qemu-kvm.service", "-p", "ActiveState", "--value"]
        ).strip()
        == "inactive",
        "qemu_tuning_service_active",
    )
    helper_quiescence(host)
    journal = open_journal(host.ROOT, identity(value, digest))
    journal.session(Path("/proc/sys/kernel/random/boot_id").read_text().strip(), actor_uid=1000)
    transaction = host.EVIDENCE / journal.identity["transaction"]
    transaction.mkdir(mode=0o700, exist_ok=True)
    recovery.trusted(transaction)
    sync_directory(host.EVIDENCE)
    attempts = transaction / "attempts"
    attempts.mkdir(mode=0o700, exist_ok=True)
    sync_directory(transaction)
    attempt = attempts / uuid.uuid4().hex
    attempt.mkdir(mode=0o700)
    sync_directory(attempts)
    save_new(
        attempt / "authentication.json",
        {
            "manifest": digest,
            "source": value["harness_source"],
            "boot_id": Path("/proc/sys/kernel/random/boot_id").read_text().strip(),
            "guardian": guardian,
            "host": before,
        },
    )
    results: list[dict] = []
    result = {"status": "BLOCKED", "source": value["harness_source"], "results": results}
    if "historical_media_gap" in value:
        result["historical_media_gap"] = value["historical_media_gap"]
    try:

        def bundle():
            target = host.ROOT / "bundle"
            if target.exists():
                try:
                    host.validate_bundle(target, digest)
                    return {"manifest": digest}
                except Exception:
                    archive(target, transaction, "partial-bundle")
            host.copy_verified(directory, target, value)
            host.validate_bundle(target, digest)
            target.chmod(0o755)
            sync_directory(host.ROOT)
            return {"manifest": digest}

        preparation(
            journal,
            "bundle",
            {"manifest": digest},
            bundle,
            lambda r: host.validate_bundle(host.ROOT / "bundle", r["manifest"]),
        )

        def verify_recovery(r):
            if value.get("retained_campaign"):
                require(
                    r == recovery.retained_checkpoint(host, value), "retained_checkpoint_changed"
                )
            elif r["required"]:
                require(
                    sha_file(transaction / "recovery-preserved.json") == r["receipt_sha256"]
                    and sha_file(transaction / "recovery-inspection.json")
                    == r["observation_sha256"],
                    "recovery_checkpoint_changed",
                )
                observation = read_json(transaction / "recovery-inspection.json", 32 * 1024**2)
                require(
                    inventory(host.EVIDENCE / observation["predecessor"]["transaction"])
                    == observation["original_evidence"],
                    "original_evidence_changed",
                )
                require(
                    inventory(transaction / "predecessor-unbooted-state")
                    == observation["retained_work"],
                    "preserved_predecessor_changed",
                )

        preparation(
            journal,
            "legacy_preservation",
            {"continuation": value.get("continuation")},
            lambda: preserve_predecessor(host, value, transaction),
            verify_recovery,
        )
        require(
            qualify_stage(
                host,
                value,
                journal,
                transaction,
                "image_preparation",
                host.ROOT / "bundle" / host.IMAGE,
                value["image_sha256"],
                attempt,
                result,
            ),
            "base_guest_not_qualified; new reviewed campaign required for interrupted execution",
        )
        base = host.ROOT / "qualified-base.qcow2"
        source = transaction / "base/guest-state/guest.qcow2"

        def freeze():
            # Pure image transformation, never a guest restart. Preserve partial
            # output; each transformation remains sandboxed under fixed limits.
            if base.exists():
                archive(base, transaction, "partial-qualified-base")
            helper = host.STATE / "prepared.qcow2"
            if helper.exists():
                archive(helper, transaction, "partial-conversion")
            log = attempt / ("convert-" + uuid.uuid4().hex + ".log")
            # The helper cannot traverse private retained evidence. A temporary
            # exact copy lives in its dedicated StateDirectory, not a host share.
            staged = host.STATE / "conversion-source.qcow2"
            if staged.exists():
                archive(staged, transaction, "old-conversion-source")
            import shutil

            shutil.copyfile(source, staged)
            require(sha_file(staged) == sha_file(source), "conversion_source_changed")
            host.image_tool(["convert", "-O", "qcow2", str(staged), str(helper)], log)
            host.image_tool(
                ["compare", "-f", "qcow2", "-F", "qcow2", str(staged), str(helper)],
                attempt / ("compare-" + uuid.uuid4().hex + ".log"),
            )
            shutil.copyfile(helper, base)
            base.chmod(0o444)
            with base.open("rb") as f:
                os.fsync(f.fileno())
            sync_directory(base.parent)
            return {"sha256": sha_file(base), "source_sha256": sha_file(source)}

        def verify_base(r):
            require(
                sha_file(base) == r["sha256"] and sha_file(source) == r["source_sha256"],
                "qualified_base_changed",
            )

        frozen = preparation(
            journal,
            "freeze_base",
            {"base_report": sha_file(transaction / "base/report.json")},
            freeze,
            verify_base,
        )
        for scenario in inventory_names:
            if not qualify_stage(
                host, value, journal, transaction, scenario, base, frozen["sha256"], attempt, result
            ):
                break
        else:
            require(
                len(results) == len(inventory_names) and not journal.stage("campaign_stop"),
                "incomplete_campaign",
            )
            if diagnostic:
                deadlines.remaining(diagnostic_end)
            launches = [e for e in journal.verify()[0] if e["event"] == "LAUNCH_INTENT"]
            require(
                [e["stage"] for e in launches] == ["base", *inventory_names]
                and len({e["result"]["run_id"] for e in launches}) == 1 + len(inventory_names),
                "campaign_launch_inventory",
            )
            keys = [r["events"][0]["evidence"]["key_id"] for r in results]
            require(all(keys) and len(set(keys)) == len(inventory_names), "campaign_identity_reuse")
            result["status"] = diag.COMPLETE if diagnostic else "PASS"
    except BaseException:
        result["error"] = result.get("error", "") + traceback.format_exc()[-16000:]
    finally:
        try:
            host.host_preflight(
                value,
                host.ROOT / "bundle"
                if (host.ROOT / "bundle/media/host-parity.json").exists()
                else directory,
            )
            require(
                host.protected_guardian() == guardian, "production_guardian_changed_during_attempt"
            )
            require(
                Path("/sys/kernel/mm/ksm/run").read_text().strip() == before["ksm_run"],
                "host_ksm_changed",
            )
        except BaseException:
            result["status"] = "BLOCKED"
            result["host_observation_error"] = traceback.format_exc()[-8000:]
        from tools import supervised_development_staging_report as formal

        if diagnostic:
            result.update(
                qualification="NOT_RUN",
                evidence_class=diag.CLASS,
                diagnostic_id=value["diagnostics"]["id"],
            )
        options = {"inventory": inventory_names} if diagnostic else {}
        render = diag.render if diagnostic else formal.render
        summary = diag.summary if diagnostic else formal.summary

        result.update(
            coverage=summary(results, **options),
            transaction=str(transaction),
            actual_provider_spend_usd=0,
            production_authority=False,
        )
        save_new(attempt / "report.json", result)
        with (attempt / "report.html").open("x") as f:
            f.write(
                render(
                    results,
                    overall_status=result["status"],
                    **options,
                    overall_error=result.get("error", result.get("host_observation_error", "")),
                )
            )
            if "historical_media_gap" in result:
                f.write(
                    "<p>Four historical ISO images remain unverified. "
                    "Only scenarios from this fresh campaign count.</p>"
                )
        os.chown(host.EVIDENCE, 0, 1000)
        host.EVIDENCE.chmod(0o750)
        for p in (transaction, attempts, attempt):
            os.chown(p, 0, 1000)
            p.chmod(0o750)
        host.expose_reports(attempt)
        host.expose_reports(transaction)
        journal.close()
    return {"status": result["status"], "report": str(attempt / "report.json")}
