"""Evidence-bound continuation of the single unbooted staging transaction.

No production state is inspected or changed here. The old transaction and input
bundle stay untouched. Its unbooted work directory is archived once, with hashes,
before a new approved source-bound run. Insufficient evidence blocks continuation.
"""

import os
import hashlib
import stat
import json
import re
from pathlib import Path

from tools.supervised_development_staging_io import (
    encoded,
    inventory,
    read_json,
    save_new,
    sha_file,
)

PREDECESSOR = {
    "transaction": "75913a7c-77a3-427f-a56c-8975de2c9e63",
    "source": "ced7f58d3767cb523e8b848e20ed37bd9bb03d8b",
    "manifest_sha256": "5d9290984accfedaf34176fdb25a68ee9d2e09ca7cfd9f7c1bc6fb58d884ae9a",
    "report_sha256": "e09f5e1ef65a9006fa9b9c279366aaeaef506c6c6c6d19e421c8e4d76411ca3d",
    "runtime_unit_sha256": "daf70704bf654a69bb028f24aa5045305d93d5367221d7571d9396b44c2c8bac",
}
LEGACY_UNIT_SOURCE = (
    Path(__file__).resolve().parents[1] / "systemd/staging/predecessor-unbooted.service"
)


def require(value, reason):
    if not value:
        raise RuntimeError(reason)


def trusted(path):
    for p in (path, *path.parents):
        s = p.lstat()
        require(
            not stat.S_ISLNK(s.st_mode) and s.st_uid == 0 and not s.st_mode & 0o022,
            "untrusted_recovery_evidence:" + str(p),
        )


def inspect(host, value):
    require(value.get("continuation") == PREDECESSOR, "unapproved_staging_continuation")
    old = host.EVIDENCE / PREDECESSOR["transaction"]
    report = old / "report.json"
    trusted(report)
    require(sha_file(report) == PREDECESSOR["report_sha256"], "predecessor_report_changed")
    result = read_json(report)
    require(
        result["status"] == "BLOCKED" and result["source"] == PREDECESSOR["source"],
        "predecessor_outcome_changed",
    )
    require(
        len(result["coverage"]["scenarios"]) == 21
        and all(r["status"] == "NOT_RUN" for r in result["coverage"]["scenarios"]),
        "predecessor_execution_not_excluded",
    )
    authorization = read_json(old / "authorization.json")
    require(
        authorization["source"] == PREDECESSOR["source"]
        and authorization["approved_manifest_sha256"] == PREDECESSOR["manifest_sha256"],
        "predecessor_authorization_mismatch",
    )
    installed = host.ROOT_PARENT / PREDECESSOR["manifest_sha256"]
    original = host.validate_bundle(installed / "bundle", PREDECESSOR["manifest_sha256"])
    require(original["harness_source"] == PREDECESSOR["source"], "predecessor_source_mismatch")
    require(
        sha_file(installed / "input.iso")
        == read_json(old / "installed-assets.json")["input_iso_sha256"],
        "predecessor_iso_changed",
    )
    unit = host.RUNTIME_UNIT
    material = LEGACY_UNIT_SOURCE
    require(
        sha_file(material) == PREDECESSOR["runtime_unit_sha256"],
        "unverified_predecessor_unit_source",
    )
    expected_unit = material.read_text()
    if unit.exists() or unit.is_symlink():
        trusted(unit)
        require(
            sha_file(unit) == PREDECESSOR["runtime_unit_sha256"], "predecessor_runtime_unit_changed"
        )
    state = host.unit_state()
    require(
        state["ActiveState"] == "inactive"
        and state["MainPID"] == "0"
        and not state["InvocationID"]
        and state["ExecMainStartTimestampMonotonic"] == "0",
        "predecessor_vm_may_have_started",
    )
    work = host.STATE / "run"
    trusted(host.STATE.parent)
    if host.STATE.is_symlink():
        require(
            os.readlink(host.STATE) == "private/" + host.STATE.name, "unexpected_dynamic_state_link"
        )
    require(work.is_dir() and not work.is_symlink(), "predecessor_state_missing_or_replayed")
    require(
        {p.name for p in work.iterdir()} == {"guest.qcow2", "seed", "seed.iso"},
        "unexpected_predecessor_run_files",
    )
    require(
        not (old / "base/serial.raw").exists() and not (old / "base/report.json").exists(),
        "predecessor_boot_evidence_present",
    )
    config = json.loads((work / "seed/user-data").read_text().removeprefix("#cloud-config\n"))
    seed_records = [
        r for r in config["write_files"] if r.get("path") == "/etc/jarvis-staging/run.json"
    ]
    require(len(seed_records) == 1, "predecessor_seed_manifest_missing")
    seed = json.loads(seed_records[0]["content"])
    match = re.search(r" -uuid ([a-f0-9-]{36}) -machine ", expected_unit)
    if match is None:
        raise RuntimeError("predecessor_unit_uuid_missing")
    require(
        seed["run_id"] == match.group(1)
        and seed["harness_source"] == PREDECESSOR["source"]
        and seed["media_sha256"] == original["media_sha256"]
        and seed["scenario"] == "image_preparation"
        and seed["production_authority"] is False,
        "predecessor_seed_identity_changed",
    )
    require(
        read_json(work / "seed/meta-data")["instance-id"] == seed["run_id"],
        "predecessor_seed_uuid_changed",
    )
    host.validate_chain(
        read_json(old / "base/image-chain.json"),
        work / "guest.qcow2",
        installed / "bundle" / host.IMAGE,
    )
    files = inventory(work)
    require(not any("link" in item for item in files.values()), "predecessor_work_links_forbidden")
    return {
        "predecessor": PREDECESSOR,
        "original_evidence": inventory(old),
        "retained_work": files,
        "unit_state": state,
        "unit_text": expected_unit,
        "runtime_unit_observed": unit.exists(),
        "runtime_material_kind": "verified_expected_source_not_historical_runtime_observation",
    }


def preserve(host, observation, transaction):
    source = host.STATE / "run"
    require(
        inventory(host.EVIDENCE / PREDECESSOR["transaction"]) == observation["original_evidence"],
        "predecessor_evidence_changed_during_review",
    )
    require(
        inventory(source) == observation["retained_work"], "predecessor_work_changed_during_review"
    )
    destination = transaction / "predecessor-unbooted-state"
    require(not destination.exists(), "predecessor_archive_already_exists")
    snapshot = transaction / "recovery-inspection.json"
    if snapshot.exists():
        require(read_json(snapshot, 32 * 1024**2) == observation, "recovery_snapshot_changed")
    else:
        save_new(snapshot, observation)
    # Same filesystem, atomic rename, no deletion or guest-disk conversion.
    os.rename(source, destination)
    for directory in (source.parent, transaction):
        # systemd DynamicUser's public StateDirectory is a verified link into
        # /var/lib/private; open its resolved directory, never the link itself.
        fd = os.open(directory.resolve(strict=True), os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    require(
        inventory(destination) == observation["retained_work"],
        "preserved_work_fingerprint_mismatch",
    )
    require(
        inventory(host.EVIDENCE / PREDECESSOR["transaction"]) == observation["original_evidence"],
        "original_transaction_changed",
    )
    save_new(
        transaction / "recovery-preserved.json",
        {"path": str(destination), "predecessor": PREDECESSOR, "original_evidence_unchanged": True},
    )


# The first recovery already preserved PREDECESSOR. This is a new campaign,
# never a resume of its failed base, and never a second archival operation.
RETAINED = {
    "transaction": "fb6a93cb-ebdd-4b58-9458-7b70b299a5ce",
    "attempt": "eece9e79c9624c128349d4c0fefb346a",
    "overlay": "1dd14c9940ac5a155402f16460f71ffece183b2dc8012fbd9b33ad9604a869ec",
    "source": "1a745bfe7b91bd374ab56c15877fd554811a80a7",
    "manifest": "9f28d792fe6f9943ebfed85c99fa11d4af4d39063c8b2abe296ccc68b496e97f",
    "report": "a6f8917900fdf1182fc3a37913858bed807641fdfd7cba9bec30409d0e4204bf",
    "base": "f7cd8c0db0a12ae87f3c6391b55c87cf828b287d9185064c1c717968ae43f650",
    "serial": "8a9e9e6efb9442e24a7415b75dc487ddb53ef408053d07712c572bf8d63c7027",
    "observation": "1b56cecd1494f97395f82f6bfac6feae6548146a1dee2337967592d6405017dc",
    "receipt": "699610c633e2f97937d1c1fd5956d1b96535b49f5c596acaeef6bd865e661269",
}


# The offline seed failed before APT. Both authenticated reports identify
# the same stopped launch. No new campaign may adopt that base.
OFFLINE_FAILURE = {
    "transaction": "14394c4f-651d-4179-a7b7-49d0fa67bfe6",
    "source": "f2467be2f5f26d38ce369f6eb13e1bd7f28a5c57",
    "manifest": "06c2c70edf2592dc510553524677ebb17ceb02a349e7ecc984750ba50e507eb9",
    "attempts_sha256": "cd7d2d028282d25fa70bbc081c196042ae2368b19c170b24d002bbb39b75c59e",
    "base": "df2b522f0cbf7ed8402a09ee9db5cb7dcbd4df79b1271f7e17ce7a7f88de3438",
    "serial": "7a811f0074f66e09b95bc1cace54425307c001b7240225f6a6e91f384a5a0eb7",
    "launch": "20bf6267276e50044ff7d3d0ef69322fa3a5ecea1f76ee1131338bd99031075c",
}


def verify_stopped_history(journal, prior, *, campaign=RETAINED, preservation=None):
    from tools.supervised_development_staging import SCENARIOS

    events, states = journal.verify()
    require(
        set(states) == {"bundle", "legacy_preservation", "base", "campaign_stop"}
        and all(s["event"] == "COMMITTED" for s in states.values())
        and not any(s in states for s in SCENARIOS),
        "retained_campaign_not_terminal",
    )
    stop = states["campaign_stop"]
    require(
        stop["input"] == {"stage": "base", "scenario": "image_preparation", "error": None}
        and stop["result"] == {"quiescent": True},
        "retained_stop_not_proven",
    )
    if preservation is None:
        require(campaign == RETAINED, "missing_prior_preservation")
        preservation = {
            "required": True,
            "receipt_sha256": RETAINED["receipt"],
            "observation_sha256": RETAINED["observation"],
        }
    require(
        states["base"]["result"] == {"report_sha256": campaign["base"]}
        and states["legacy_preservation"]["result"] == preservation,
        "retained_receipt_changed",
    )
    launches = [e for e in events if e["event"] == "LAUNCH_INTENT"]
    require(
        len(launches) == 1
        and launches[0]["stage"] == "base"
        and launches[0]["result"]
        == read_json(prior / "launch-base.json")
        == read_json(prior / "base/runtime-unit.json"),
        "unexpected_retained_launch",
    )


def missing_media_policy():
    return {
        "status": "HISTORICAL_ISOS_UNVERIFIED",
        "prior_scenario_credit": 0,
        "manifests": [
            row["manifest"] for row in (RETAINED, OFFLINE_FAILURE, RUNTIME_FAILURE, DRIVER_FAILURE)
        ],
    }


def _history(host, digest, policy):
    if policy is None:
        return host.validate_bundle(host.ROOT_PARENT / digest / "bundle", digest)
    require(policy == missing_media_policy(), "unknown_history_policy")
    return host.read_incomplete_history(digest)


def original_checkpoint(host, value):
    from tools.supervised_development_staging_campaign import identity
    from tools.supervised_development_staging_journal import Journal

    require(
        value["continuation"] == PREDECESSOR and value["retained_campaign"] == RETAINED,
        "unapproved_retained_campaign",
    )
    prior = host.EVIDENCE / RETAINED["transaction"]
    installed = host.ROOT_PARENT / RETAINED["manifest"]
    require(prior.is_dir() and installed != host.ROOT, "retained_campaign_reuse_forbidden")
    for name, key in [
        ("attempts/" + RETAINED["attempt"] + "/report.json", "report"),
        ("base/report.json", "base"),
        ("base/serial.raw", "serial"),
        ("recovery-inspection.json", "observation"),
        ("recovery-preserved.json", "receipt"),
    ]:
        trusted(prior / name)
        require(
            sha_file(prior / name) == RETAINED[key], "retained_campaign_evidence_changed:" + key
        )
    old = _history(host, RETAINED["manifest"], value.get("historical_media_gap"))
    require(old["harness_source"] == RETAINED["source"], "retained_source_changed")
    original = host.ROOT_PARENT / PREDECESSOR["manifest_sha256"]
    host.validate_bundle(original / "bundle", PREDECESSOR["manifest_sha256"])
    first = host.EVIDENCE / PREDECESSOR["transaction"]
    require(
        sha_file(original / "input.iso")
        == read_json(first / "installed-assets.json")["input_iso_sha256"],
        "predecessor_iso_changed",
    )
    saved = read_json(prior / "recovery-inspection.json", 32 * 1024**2)
    require(
        saved["predecessor"] == PREDECESSOR
        and inventory(first) == saved["original_evidence"]
        and inventory(prior / "predecessor-unbooted-state") == saved["retained_work"],
        "predecessor_archive_changed",
    )
    disk = prior / "base/guest-state"
    require(
        not disk.is_symlink()
        and read_json(disk / "staging-owner.json")
        == {
            "scenario": "image_preparation",
            "source": RETAINED["source"],
            "evidence": str(prior / "base"),
        },
        "retained_guest_identity_changed",
    )
    overlay = disk / "guest.qcow2"
    require(
        overlay.is_file() and not overlay.is_symlink() and overlay.stat().st_nlink == 1,
        "retained_overlay_missing",
    )
    overlay_sha256 = sha_file(overlay)
    require(overlay_sha256 == RETAINED["overlay"], "inspected_guest_disk_changed")
    db = installed / "checkpoints.sqlite3"
    trusted(db)
    expected = {**identity(old, RETAINED["manifest"]), "transaction": RETAINED["transaction"]}
    j = Journal(db, expected, read_only=True)
    try:
        verify_stopped_history(j, prior)
    finally:
        j.close()
    return {
        "required": True,
        "retained_campaign": RETAINED,
        "journal_sha256": sha_file(db),
        "overlay_sha256": overlay_sha256,
    }


def verify_offline_failure(prior):
    """Verify the two attempt reports and the single failed launch they describe."""
    attempts = prior / "attempts"
    trusted(attempts)
    require(
        hashlib.sha256(encoded(inventory(attempts))).hexdigest()
        == OFFLINE_FAILURE["attempts_sha256"],
        "offline_attempts_changed",
    )
    for name, key in (
        ("base/report.json", "base"),
        ("base/serial.raw", "serial"),
        ("launch-base.json", "launch"),
    ):
        trusted(prior / name)
        require(sha_file(prior / name) == OFFLINE_FAILURE[key], "offline_evidence_changed:" + key)
    base = read_json(prior / "base/report.json")
    require(
        base["status"] == "BLOCKED"
        and base["source"] == OFFLINE_FAILURE["source"]
        and base["run_id"] == read_json(prior / "launch-base.json")["run_id"]
        and base["bootstrap_exit_status"] == 2
        and base["scenario"] == "image_preparation",
        "offline_failure_identity_changed",
    )
    for attempt in attempts.iterdir():
        report = read_json(attempt / "report.json")
        require(
            report["base_preparation"] == {**base, "evidence_directory": str(prior / "base")}
            and report["status"] == "BLOCKED"
            and report["results"] == []
            and report["actual_provider_spend_usd"] == 0
            and report["production_authority"] is False
            and len(report["coverage"]["scenarios"]) == 21
            and all(r["status"] == "NOT_RUN" for r in report["coverage"]["scenarios"]),
            "offline_execution_not_excluded",
        )


def offline_checkpoint(host, value):
    from tools.supervised_development_staging_campaign import identity
    from tools.supervised_development_staging_journal import Journal

    require(value.get("offline_failure") == OFFLINE_FAILURE, "unapproved_offline_failure")
    previous = original_checkpoint(host, value)
    prior = host.EVIDENCE / OFFLINE_FAILURE["transaction"]
    digest = OFFLINE_FAILURE["manifest"]
    installed = host.ROOT_PARENT / digest
    require(installed != host.ROOT, "failed_base_reuse_forbidden")
    verify_offline_failure(prior)
    old = _history(host, digest, value.get("historical_media_gap"))
    require(
        old["harness_source"] == OFFLINE_FAILURE["source"] and old["retained_campaign"] == RETAINED,
        "offline_source_changed",
    )
    db = installed / "checkpoints.sqlite3"
    trusted(db)
    expected = {**identity(old, digest), "transaction": prior.name}
    j = Journal(db, expected, read_only=True)
    try:
        verify_stopped_history(j, prior, campaign=OFFLINE_FAILURE, preservation=previous)
    finally:
        j.close()
    disk = prior / "base/guest-state"
    require(
        not disk.is_symlink()
        and read_json(disk / "staging-owner.json")
        == {
            "scenario": "image_preparation",
            "source": OFFLINE_FAILURE["source"],
            "evidence": str(prior / "base"),
        },
        "offline_guest_identity_changed",
    )
    overlay = disk / "guest.qcow2"
    require(
        not overlay.is_symlink() and overlay.is_file() and overlay.stat().st_nlink == 1,
        "offline_overlay_missing",
    )
    # This disk is private. Record its first protected fingerprint, recheck on
    # continuation, and never mount, boot or use it to provision another guest.
    return {
        **previous,
        "offline_failure": OFFLINE_FAILURE,
        "offline_journal_sha256": sha_file(db),
        "offline_overlay_sha256": sha_file(overlay),
    }


RUNTIME_FAILURE: dict = {
    "transaction": "6e6f4687-2028-499b-bb92-77c5e69125e6",
    "source": "16eefe60863f248295a3fc61a7a01ae4e66185c0",
    "manifest": "f8652995d3a6ca80dc0509e17ad63a2ef46516b48cb3565f02f6d9c2c01d26ca",
    "attempts_sha256": "37e5bb9a6b81daeb67dcb82d14607c3dddf95e0fbd79f307797d779e3f7a4855",
    "files": {
        "base/report.json": "6719e34f3ebc851fcd37686fbfe9f8eb4ba1f36f1bb91d16c255171241dab075",
        "base/serial.raw": "862af31b47cda05b366311c96e297635ed906c2fa6d2b06cc1c4ed726b7889f6",
        "launch-base.json": "298d41c9f74e7ca5a89c0f9a76d07558c9bd1874fcbdfc7edd5d32a44da257df",
        "base/runtime-unit.json": "298d41c9f74e7ca5a89c0f9a76d07558c9bd1874fcbdfc7edd5d32a44da257df",
        "boot_stopped_no_worker/report.json": "79d4fd3d3792b518ed9d476b991a23e7e9296fd6d17f99c047f731d1c6933633",
        "boot_stopped_no_worker/serial.raw": "efa8f3282b7355b3f6de5b8b967c092a19636acfe29fb24bb02ae220ace99297",
        "launch-boot_stopped_no_worker.json": "a0a43294c45adefa0c9c07fc8516b6c6ccb4fa82743aead280e0ac2cd28bff84",
        "boot_stopped_no_worker/runtime-unit.json": "a0a43294c45adefa0c9c07fc8516b6c6ccb4fa82743aead280e0ac2cd28bff84",
    },
}


DRIVER_FAILURE: dict = {
    "transaction": "dcac2ddc-36bb-4b70-a53c-b1597413dd6c",
    "source": "c5b4671b01f711f9ec9c58c743ce5791d0516064",
    "manifest": "5542296d433db299a62d363b48d5592265230e7162f52bcd9c384cbb1f056bb5",
    "attempts_sha256": "a7ecb9b5410c653803e2a717754a4f72869d169c4a05bdf2a82b4619c8c82ba9",
    "files": {
        "base/report.json": "24c17c23e029f38c03fdfc636aeb3cddf6e77987921d408629bfc0b75776d0b1",
        "base/serial.raw": "8e87d0efd83d6d2bdb28ebd8340d6dbaa9c76b3f7374fd0f2e01cb6316cb7f97",
        "launch-base.json": "eeb524a277a6f0fac39c57f51e8b9be9dbe713ed3bd7f506b0a50c64a2e5e141",
        "base/runtime-unit.json": "eeb524a277a6f0fac39c57f51e8b9be9dbe713ed3bd7f506b0a50c64a2e5e141",
        "base/terminal-unit.json": "53b538f5fb043d4b2c610e094b8564f89d5af263411e05fb07008ee935536a51",
        "base/started-unit.json": "0297c63934280cc0919438432dd87aff5f34989f789ef80287106ee9dcd72d23",
        "boot_stopped_no_worker/report.json": "5446e75ed11ee7efaefa6516be013015c323109d261401505492ea5cb8d63465",
        "boot_stopped_no_worker/serial.raw": "10f55b891a85081267552563adeaafb77f3771a5679e23262b9c50bda4051b53",
        "launch-boot_stopped_no_worker.json": "6d145d63135784f70684e1f63ad737c3dc8742076c42ae8785124e71036b6520",
        "boot_stopped_no_worker/runtime-unit.json": "6d145d63135784f70684e1f63ad737c3dc8742076c42ae8785124e71036b6520",
        "boot_stopped_no_worker/terminal-unit.json": "4ad3adf46f772b07049ac937fa46aef733a392b51b138f238ea35bbc16a1a4a5",
        "boot_stopped_no_worker/started-unit.json": "169eff4276994e7df33b76916a97ecd6ee25d51e0bc054401041f7b126d5c53f",
        "retained-old-conversion-source-cde7230d24354ae0b945b71271e542b3.json": "d3cd076fa4730bfec2abbb7259b9542b72ec5e7efc56657d86f22ff3e07a4375",
        "retained-old-conversion-source-cde7230d24354ae0b945b71271e542b3": "b6641247baeff72db53714cf54ddbd1dbaf0e62195c9a108ee01fea97f047ac8",
        "retained-partial-conversion-abaf1e2f9886499aaab00d8c8d5d20a2.json": "6d5be1dbc78f3409389dc3de73cac19c3388220709bb8f9512878da81c5437b8",
        "retained-partial-conversion-abaf1e2f9886499aaab00d8c8d5d20a2": "8116048890892478fe0add945886fd117b39fa300612db2850fe4c196cbe90ba",
    },
}


def verify_runtime_failure(prior, *, campaign=RUNTIME_FAILURE):
    from tools.supervised_development_staging import SCENARIOS

    first = SCENARIOS[0]
    attempts = prior / "attempts"
    trusted(attempts)
    require(
        hashlib.sha256(encoded(inventory(attempts))).hexdigest() == campaign["attempts_sha256"],
        "runtime_attempts_changed",
    )
    for name, digest in campaign["files"].items():
        path = prior / name
        if name.startswith("retained-") and not name.endswith(".json"):
            # Archived conversion scratch can belong to DynamicUser. It is
            # evidence only. Never parse, execute or reuse either disk.
            trusted(prior)
            meta = path.lstat()
            require(
                stat.S_ISREG(meta.st_mode) and meta.st_nlink == 1 and not meta.st_mode & 0o022,
                "unsafe_retained_conversion",
            )
        else:
            trusted(path)
        require(sha_file(path) == digest, "runtime_evidence_changed:" + name)
    base = read_json(prior / "base/report.json")
    blocked = read_json(prior / first / "report.json")
    for stage, report in (("base", base), (first, blocked)):
        require(
            report["source"] == campaign["source"]
            and report["run_id"] == read_json(prior / ("launch-" + stage + ".json"))["run_id"],
            "runtime_launch_identity",
        )
    require(
        base["status"] == "PREPARED"
        and base["scenario"] == "image_preparation"
        and blocked["scenario"] == first
        and blocked["status"] == "BLOCKED"
        and len(blocked["events"]) == 1
        and blocked["events"][0]["event"] == "bootstrap_failure"
        and blocked["events"][0]["error"]
        == (
            "TypeError(\"Driver.event() got multiple values for argument 'name'\")"
            if campaign == DRIVER_FAILURE
            else "EnvironmentError('worker_environment_path_untrusted')"
        ),
        "runtime_failure_identity",
    )
    (attempt,) = attempts.iterdir()
    report = read_json(attempt / "report.json")
    require(
        report["base_preparation"] == base
        and report["results"] == [{**blocked, "evidence_directory": str(prior / first)}]
        and report["production_authority"] is False
        and report["actual_provider_spend_usd"] == 0
        and report["status"] == "BLOCKED"
        and report["transaction"] == str(prior)
        and report["first_failure"] == {"stage": first, "scenario": first, "error": None}
        and [(r["scenario"], r["status"]) for r in report["coverage"]["scenarios"]]
        == [(s, "BLOCKED" if s == first else "NOT_RUN") for s in SCENARIOS],
        "runtime_scope_changed",
    )


def runtime_history(journal, prior, previous, frozen, *, campaign=RUNTIME_FAILURE):
    from tools.supervised_development_staging import SCENARIOS

    first = SCENARIOS[0]
    events, states = journal.verify()
    require(
        set(states)
        == {"bundle", "legacy_preservation", "base", "freeze_base", first, "campaign_stop"}
        and all(s["event"] == "COMMITTED" for s in states.values()),
        "runtime_not_terminal",
    )
    require(
        states["campaign_stop"]["input"] == {"stage": first, "scenario": first, "error": None}
        and states["campaign_stop"]["result"] == {"quiescent": True}
        and states["legacy_preservation"]["result"] == previous,
        "runtime_stop_or_history_changed",
    )
    launches = [e for e in events if e["event"] == "LAUNCH_INTENT"]
    require([e["stage"] for e in launches] == ["base", first], "runtime_launch_count")
    overlays = {}
    for launch, scenario in zip(launches, ("image_preparation", first), strict=True):
        stage = launch["stage"]
        directory = prior / stage
        require(
            launch["result"]
            == read_json(prior / ("launch-" + stage + ".json"))
            == read_json(directory / "runtime-unit.json")
            and states[stage]["result"] == {"report_sha256": sha_file(directory / "report.json")},
            "runtime_launch_changed",
        )
        disk = directory / "guest-state"
        overlay = disk / "guest.qcow2"
        require(
            not disk.is_symlink()
            and read_json(disk / "staging-owner.json")
            == {
                "scenario": scenario,
                "source": campaign["source"],
                "evidence": str(directory),
            }
            and not overlay.is_symlink()
            and overlay.is_file()
            and overlay.stat().st_nlink == 1,
            "runtime_disk_identity",
        )
        overlays[stage] = sha_file(overlay)
    require(
        states["freeze_base"]["result"]
        == {"sha256": sha_file(frozen), "source_sha256": overlays["base"]}
        and states[first]["input"]["base_sha256"] == sha_file(frozen),
        "runtime_frozen_base_changed",
    )
    return overlays


def execution_checkpoint(host, previous, campaign, prefix, *, policy=None):
    from tools.supervised_development_staging_campaign import identity
    from tools.supervised_development_staging_journal import Journal

    prior = host.EVIDENCE / campaign["transaction"]
    digest = campaign["manifest"]
    installed = host.ROOT_PARENT / digest
    require(installed != host.ROOT, "runtime_reuse_forbidden")
    verify_runtime_failure(prior, campaign=campaign)
    old = _history(host, digest, policy)
    require(
        old["harness_source"] == campaign["source"]
        and old["offline_failure"] == OFFLINE_FAILURE
        and (campaign != DRIVER_FAILURE or old["runtime_failure"] == RUNTIME_FAILURE),
        "runtime_source_changed",
    )
    db = installed / "checkpoints.sqlite3"
    frozen = installed / "qualified-base.qcow2"
    trusted(db)
    trusted(frozen)
    j = Journal(db, {**identity(old, digest), "transaction": prior.name}, read_only=True)
    try:
        overlays = runtime_history(j, prior, previous, frozen, campaign=campaign)
    finally:
        j.close()
    return {
        **previous,
        prefix + "_failure": campaign,
        prefix + "_journal_sha256": sha_file(db),
        prefix + "_overlays": overlays,
    }


def retained_checkpoint(host, value):
    require(value.get("runtime_failure") == RUNTIME_FAILURE, "unapproved_runtime_failure")
    require(value.get("driver_failure") == DRIVER_FAILURE, "unapproved_driver_failure")
    policy = value.get("historical_media_gap")
    if policy is not None:
        require("diagnostics" not in value and policy == missing_media_policy(), "invalid_gap")
    previous = offline_checkpoint(host, value)
    if policy is None:
        previous = execution_checkpoint(host, previous, RUNTIME_FAILURE, "runtime")
        return execution_checkpoint(host, previous, DRIVER_FAILURE, "driver")
    previous = execution_checkpoint(host, previous, RUNTIME_FAILURE, "runtime", policy=policy)
    result = execution_checkpoint(host, previous, DRIVER_FAILURE, "driver", policy=policy)
    return {**result, "historical_media_gap": policy}
