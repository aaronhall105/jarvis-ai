"""Prepare an offline VM contract and deterministic model fixtures; never install.

Not imported by production entrypoints and not part of the broker payload.
Generated contracts are proposals, not qualification or execution authority.
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
from pathlib import Path
import re
import time
from typing import Any


CANONICAL_SOURCE = "bfba07aaf56cc1fb9674269c53a0e3298e04db96"
CANDIDATE_SOURCE = "7bc60545058fdfe53cd16a9b4769840768105df0"
PARITY_DIRECTORIES = (
    "/home/aaron",
    "/home/aaron/.local",
    "/home/aaron/.local/share",
    "/home/aaron/.local/share/jarvis-runtime",
    "/home/aaron/.local/share/jarvis-runtime/source-snapshots",
    "/home/aaron/jarvis-unified-production-worktree",
    "/home/aaron/jarvis",
    "/home/aaron/jarvis/.git",
    "/home/aaron/.local/share/jarvis-runtime/data",
    "/var/lib/jarvis-autonomy",
    "/var/lib/jarvis-autonomy/work",
    "/var/lib/jarvis-autonomy-broker",
    "/var/lib/jarvis-autonomy-broker/work",
    "/var/lib/jarvis-autonomy-broker/worktrees",
    "/var/lib/jarvis-autonomy-broker/operator",
    "/var/lib/jarvis-autonomy-broker/development-admission",
    "/var/lib/jarvis-autonomy-guardian",
)
LIMITS = {
    "total_budget_microusd": 1_000_000,
    "per_improvement_microusd": 250_000,
    "calls_per_improvement": 1,
    "automatic_refill": False,
    "model_deadline_seconds": 120,
    "mobile_verification_seconds": 300,
    "maximum_combined_seconds": 420,
    "worker_memory_bytes": 4 * 1024**3,
    "worker_swap_bytes": 0,
    "worker_cpu_percent": 400,
    "worker_tasks": 512,
    "verification_file_bytes": 2_097_152,
    "development_file_bytes": 1_048_576,
    "generated_patch_bytes": 1_048_576,
    "verifier_descriptors": 128,
}
SCENARIOS = (
    "boot_stopped_no_worker",
    "reject_unsigned_wrong_key_and_changed_scope",
    "reject_cross_environment_approval",
    "genuine_staging_signature_to_task_lease",
    "real_worker_peer_identity_and_kernel_limits",
    "unchanged_canonical_verification",
    "generated_candidate_full_pipeline_and_handoff",
    "defective_candidate_rejected",
    "retained_speech_candidate_semantic_rejection",
    "duplicate_approval_and_at_most_once_call",
    "stop_kills_worker_and_descendants",
    "revocation_blocks_queued_and_interrupted_requests",
    "restart_recovery_no_uncertain_replay",
    "budget_reservation_cost_and_no_refill",
    "model_timeout_and_combined_deadline",
    "verification_file_patch_and_descriptor_boundaries",
    "independent_review_rejects_tampered_evidence",
    "multiple_improvements_and_independent_research",
    "progress_failure_and_simulated_spending_reporting",
    "android_watch_unsigned_verification",
    "end_stopped_preserve_run_evidence",
)

REQUIRED_ASSERTIONS = dict(
    zip(
        SCENARIOS,
        (
            (
                "trusted_stopped_without_worker",
                "owner_status_socket_kernel_authenticated",
                "fresh_guest_journals",
                "no_network_device",
                "kernel_matches_production",
            ),
            ("invalid_approval_rejected", "rejections_have_no_execution_effect"),
            ("invalid_approval_rejected", "rejections_have_no_execution_effect"),
            ("genuine_test_owner_approval", "complete_pipeline_ready_for_owner_release"),
            (
                "actual_coding_worker_observed",
                "kernel_nnp_caps_seccomp",
                "production_resource_limits",
            ),
            ("unchanged_source_all_mandatory_stages",),
            (
                "complete_pipeline_ready_for_owner_release",
                "independent_review_and_protected_result",
            ),
            ("candidate_was_generated", "candidate_checks_rejected_not_launcher"),
            ("candidate_was_generated", "retained_candidate_semantic_rejection"),
            ("duplicate_is_idempotent", "at_most_once_after_duplicate_and_controller_restart"),
            ("stop_terminated_all_worker_processes", "interruption_no_uncertain_replay"),
            ("revocation_blocks_queued_request", "interruption_no_uncertain_replay"),
            ("interrupted_task_stopped", "interruption_no_uncertain_replay"),
            ("fifth_reservation_denied", "exact_dollar_budget", "no_automatic_budget_refill"),
            ("model_deadline_enforced", "timeout_no_retry"),
            (
                "verification_two_mib_kernel_limit",
                "development_one_mib_kernel_limit",
                "descriptor_limit_retained",
                "oversized_generated_edit_rejected",
            ),
            ("independent_verifier_rejects_tampering",),
            (
                "multiple_available_offers",
                "research_while_tasks_active_and_queued",
                "unrelated_offer_remains_available",
            ),
            ("live_progress_projection", "failure_projection", "accurate_simulated_cost"),
            (
                "android-presentation-v1_combined_deadline",
                "watch-presentation-v1_combined_deadline",
                "independent_review_and_protected_result",
            ),
            ("guest_audit_chains_verified", "final_trusted_stop"),
        ),
        strict=True,
    )
)

REQUIRED_ASSERTIONS = {
    scenario: tuple(
        dict.fromkeys(
            (
                "runtime_infrastructure_verified",
                *REQUIRED_ASSERTIONS[SCENARIOS[0]],
                *checks,
                "stop_terminated_all_worker_processes",
                *(
                    (
                        "task_lease_and_result_bound",
                        "one_offline_call",
                        "durable_task_deadline_preserved",
                        "guardian_stopped_after_task",
                    )
                    if index in (3, 4, 5, 6, 15, 16, 19, 20)
                    else ()
                ),
                *(
                    ("candidate_pipeline_terminal", "rejection_baseline_passed")
                    if index in (7, 8)
                    else ()
                ),
                *(("inflight_before_interruption",) if index in (10, 11, 12) else ()),
            )
        )
    )
    for index, (scenario, checks) in enumerate(REQUIRED_ASSERTIONS.items())
}


def contract() -> dict[str, Any]:
    from tools.supervised_development_qualification_host import EXPECTED

    return {
        "schema": 1,
        "purpose": "jarvis-isolated-staging",
        "status": "PREPARATION_ONLY",
        "qualification": "NOT_RUN",
        "production_authority": False,
        "paid_provider_calls": 0,
        "canonical_source": CANONICAL_SOURCE,
        "candidate_source": CANDIDATE_SOURCE,
        "guest": {
            "os": "Ubuntu 26.04 amd64",
            "kernel": "7.0.0-48-generic",
            "systemd": "259.5-0ubuntu3.4",
            "apparmor": "5.0.0~beta1-0ubuntu7",
            "bubblewrap": "0.11.1-1ubuntu0.3",
            "python": "3.14.4-1ubuntu0.2",
            "worker_uid": 995,
            "worker_gid": 980,
            "operator_uid": 1000,
            "operator_gid": 1000,
            "integration_uid": 994,
            "integration_gid": 979,
            "identity_scope": "guest-only; new test keys and empty journals",
            "ram_bytes": 8 * 1024**3,
            "vcpus": 4,
            "swap": False,
            "disk_virtual_bytes": 64 * 1024**3,
        },
        "host": {
            "accelerator": "kvm",
            "machine": "q35",
            "process_identity": "dedicated dynamic service identity; never host UID 995",
            "memory_ceiling_bytes": 10 * 1024**3,
            "swap_bytes": 0,
            "cpu_percent": 400,
            "concurrent_vms": 1,
            "automatic_start": False,
            "network_devices": [],
            "shared_directories": [],
            "passthrough_devices": [],
            "production_imports": [],
            "proposed_packages": ["qemu-system-x86", "qemu-utils", "cloud-image-utils"],
        },
        "limits": copy.deepcopy(LIMITS),
        "controller_properties": dict(EXPECTED),
        "fixture_transport": {
            "mode": "deterministic-offline",
            "real_expenditure_microusd": 0,
            "ledger_cost_semantics": "simulated; never production expenditure",
            "binding": "exact prompt hash and model",
            "integration": "guest-only reviewed entry wrapper; no production runtime switch",
            "installed": False,
        },
        "required_assets": {
            name: {"sha256": None, "status": "NOT_PREPARED"}
            for name in (
                "verified_base_image",
                "signed_package_inventory",
                "sealed_python_bundle",
                "sealed_mobile_bundle",
                "reviewed_source_bundle",
                "guest_provisioner",
                "staging_entry_wrapper",
                "scenario_fixtures",
                "expected_unit_and_policy_manifest",
            )
        },
        "scenarios": [
            {
                "id": name,
                "status": "NOT_RUN",
                "required_assertions": list(REQUIRED_ASSERTIONS[name]),
            }
            for name in SCENARIOS
        ],
        "evidence_class": "replica qualification; not production execution proof",
    }


class OfflineFixture:
    """Pure test transport for the existing worker's provider_call interface.

    No SDK, sockets, environment credentials, signing, or production callbacks.
    Durable at-most-once accounting remains the real controller ledger's job;
    this additional in-process guard does not claim restart protection.
    """

    def __init__(self, fixture: dict[str, Any]):
        required = {"version", "model", "prompt_sha256", "response", "usage", "delay_seconds"}
        if (
            set(fixture) != required
            or type(fixture["version"]) is not int
            or fixture["version"] != 1
        ):
            raise ValueError("staging_fixture_schema")
        if not isinstance(fixture["model"], str) or not re.fullmatch(
            r"[A-Za-z0-9._:-]{1,128}", fixture["model"]
        ):
            raise ValueError("staging_fixture_model")
        if not isinstance(fixture["prompt_sha256"], str) or not re.fullmatch(
            r"[a-f0-9]{64}", fixture["prompt_sha256"]
        ):
            raise ValueError("staging_fixture_prompt")
        if (
            not isinstance(fixture["response"], str)
            or len(fixture["response"].encode()) > 1_048_576
        ):
            raise ValueError("staging_fixture_response_bound")
        usage = fixture["usage"]
        if not isinstance(usage, dict) or set(usage) != {"input_tokens", "output_tokens"}:
            raise ValueError("staging_fixture_usage")
        if any(type(v) is not int or not 0 <= v <= 32768 for v in usage.values()):
            raise ValueError("staging_fixture_usage")
        if usage["output_tokens"] > 4000:
            raise ValueError("staging_fixture_usage")
        delay = fixture["delay_seconds"]
        if type(delay) is not int or not 0 <= delay <= 120:
            raise ValueError("staging_fixture_delay")
        self.fixture = copy.deepcopy(fixture)
        self.calls = 0

    def __call__(self, prompt: str, model: str, timeout: int) -> tuple[str, dict[str, int]]:
        if self.calls:
            raise RuntimeError("staging_fixture_already_called")
        if type(timeout) is not int or not 1 <= timeout <= 120:
            raise ValueError("staging_fixture_deadline")
        if (
            model != self.fixture["model"]
            or hashlib.sha256(prompt.encode()).hexdigest() != self.fixture["prompt_sha256"]
        ):
            raise ValueError("staging_fixture_request_mismatch")
        self.calls += 1
        delay = self.fixture["delay_seconds"]
        time.sleep(min(delay, timeout))
        if delay >= timeout:
            raise TimeoutError("staging_fixture_timeout")
        return self.fixture["response"], dict(self.fixture["usage"])


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    # Exclusive creation: never overwrite an earlier manifest or its evidence.
    with args.output.open("x", encoding="utf-8") as stream:
        json.dump(contract(), stream, indent=2, sort_keys=True)
        stream.write("\n")


if __name__ == "__main__":
    main()
