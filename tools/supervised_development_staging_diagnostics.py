"""Closed diagnostic inventory. Never a source of formal qualification credit."""

from __future__ import annotations

from collections import Counter
import hashlib
import html
import re

from tools.supervised_development_staging import SCENARIOS, REQUIRED_ASSERTIONS, contract
from tools.supervised_development_staging_io import EvidenceStream, encoded

CLASS = "isolated diagnostics only"
COMPLETE = "DIAGNOSTIC_COMPLETE"
TOTAL = 3600
BASE = "image_preparation"
CAPS = {
    BASE: 900,
    "probe_infrastructure": 300,
    "probe_broker": 600,
    "probe_python": 600,
    "probe_mobile": 1200,
}
OVERLAYS = tuple(CAPS)[1:]
INFRA, BROKER, PYTHON, MOBILE = OVERLAYS
OPERATIONS = {
    INFRA: ("driver_contracts",),
    BROKER: ("reject_invalid", "reject_cross_environment", "budget_research_stop"),
    PYTHON: ("verify_candidate_and_audit", "reject_defect"),
    MOBILE: ("unsigned_phone_and_watch",),
}
EXTRA = {
    INFRA: ("all_driver_contracts",),
    BROKER: (
        "invalid_approval_rejected",
        "rejections_have_no_execution_effect",
        "multiple_available_offers",
        "research_while_tasks_active_and_queued",
        "unrelated_offer_remains_available",
        "fifth_reservation_denied",
        "exact_dollar_budget",
        "no_automatic_budget_refill",
        "inflight_before_interruption",
        "interruption_no_uncertain_replay",
        "revocation_blocks_queued_request",
    ),
    PYTHON: (
        "actual_worker_observed",
        "kernel_nnp_caps_seccomp",
        "worker_in_controller_cgroup",
        "production_resource_limits",
        "generated_commands_have_separate_user_and_network_namespaces",
        "verification_two_mib_kernel_limit",
        "development_one_mib_kernel_limit",
        "descriptor_limit_retained",
        "oversized_generated_edit_rejected",
        "unchanged_source_all_mandatory_stages",
        "independent_review_and_protected_result",
        "task_lease_and_result_bound",
        "one_offline_call",
        "durable_task_deadline_preserved",
        "guest_audit_chains_verified",
        "final_trusted_stop",
        "independent_verifier_rejects_tampering",
        "live_progress_projection",
        "failure_projection",
        "accurate_simulated_cost",
        "candidate_checks_rejected_not_launcher",
    ),
    MOBILE: REQUIRED_ASSERTIONS[SCENARIOS[19]],
}
REQUIRED = {
    name: tuple(
        dict.fromkeys(
            (
                *REQUIRED_ASSERTIONS[SCENARIOS[0]],
                *EXTRA[name],
                "snapshot_before",
                "snapshot_after",
                "verified_probe_cleanup",
                *("completed_" + k for k in OPERATIONS[name]),
            )
        )
    )
    for name in OVERLAYS
}
GRANTS = {INFRA: 0, BROKER: 4, PYTHON: 2, MOBILE: 2}
CALLS = {INFRA: 0, BROKER: 1, PYTHON: 2, MOBILE: 2}


def scope(source, media, *, mobile_only=False):
    if not re.fullmatch("[0-9a-f]{40}", source) or not re.fullmatch("[0-9a-f]{64}", media):
        raise ValueError("invalid_diagnostic_inputs")
    spec = {
        "schema": 1,
        "class": CLASS,
        "source": source,
        "media": media,
        "seconds": TOTAL,
        "phases": [
            {
                "name": k,
                "seconds": v,
                "operations": list(OPERATIONS.get(k, ())),
                "requires": list(REQUIRED.get(k, ())),
                "grants": GRANTS.get(k, 0),
                "fixture_calls": CALLS.get(k, 0),
            }
            for k, v in CAPS.items()
        ],
        "simulated_driver_contracts": list(SCENARIOS),
        "formal_credit": False,
        "production_authority": False,
        "external_spend_microusd": 0,
        "base_reboots": 1,
        "automatic_retries": 0,
        "single_use": True,
    }
    if mobile_only:
        # A different, non-crediting scope, never a resume of the full one.
        spec["subset"] = "mobile-only-v1"
        spec["simulated_driver_contracts"] = []
        spec["phases"] = [phase for phase in spec["phases"] if phase["name"] in (BASE, MOBILE)]
    return {**spec, "id": hashlib.sha256(encoded(spec)).hexdigest()}


def overlays(value):
    record = value.get("diagnostics")
    if not isinstance(record, dict):
        raise ValueError("diagnostic_authority_mismatch")
    narrow = record.get("subset") == "mobile-only-v1"
    expected = scope(value["harness_source"], value["media_sha256"], mobile_only=narrow)
    if encoded(record) != encoded(expected):
        raise ValueError("diagnostic_authority_mismatch")
    return (MOBILE,) if narrow else OVERLAYS


def verify_seed(value):
    if value["scenario"] not in overlays(value) or value["production_authority"] is not False:
        raise ValueError("invalid_diagnostic_seed")


def verify_mode(value, diagnose):
    if not diagnose:
        if "diagnostics" in value or value.get("evidence_class") == CLASS:
            raise ValueError("diagnostic_manifest_cannot_qualify")
        return
    overlays(value)
    expected = contract()
    if (
        value.get("evidence_class") != CLASS
        or not value.get("driver_failure")
        or any(
            encoded(value.get(k)) != encoded(expected[k])
            for k in (
                "purpose",
                "production_authority",
                "qualification",
                "paid_provider_calls",
                "guest",
                "host",
                "limits",
                "controller_properties",
                "fixture_transport",
                "scenarios",
                "canonical_source",
                "candidate_source",
            )
        )
    ):
        raise ValueError("diagnostic_authority_mismatch")


class DiagnosticStream(EvidenceStream):
    def __init__(self, *, diagnostic_id, **kwargs):
        super().__init__(**kwargs)
        self.diagnostic_id = diagnostic_id

    def result(self, exit_status):
        row = self.assess(exit_status, REQUIRED, COMPLETE, CLASS)
        row.update(
            qualification="NOT_RUN", production_authority=False, diagnostic_id=self.diagnostic_id
        )
        if row["status"] == COMPLETE:
            try:
                complete = self.complete()
            except (AttributeError, KeyError, TypeError, ValueError):
                complete = False
            if not complete:
                row.update(status="BLOCKED", error="incomplete_diagnostic_observations")
        return row

    def complete(self):
        name = self.expected["scenario"]
        final = self.events[-1]
        if not all(e.get("diagnostic_id") == self.diagnostic_id for e in self.events):
            return False
        checks = [e for e in self.events if e["event"] == "assertion"]
        counts = Counter(e["name"] for e in checks)
        steps = [e["name"] for e in checks if e["name"].startswith(("starting_", "completed_"))]
        expected = [
            prefix + op for op in OPERATIONS[name] for prefix in ("starting_", "completed_")
        ]
        if (
            steps != expected
            or final["elapsed_seconds"] > CAPS[name]
            or counts["genuine_test_owner_approval"] != GRANTS[name]
            or len(final["simulated_calls"]) != CALLS[name]
            or len(final["task_records"]) != CALLS[name]
        ):
            return False
        evidence = {e["name"]: e.get("evidence") for e in checks}
        if any(
            counts[key] != 1
            for key in ("snapshot_before", "snapshot_after", "verified_probe_cleanup")
        ):
            return False
        if encoded(evidence["verified_probe_cleanup"]) != encoded(
            {
                "trusted_stop": True,
                "grants": GRANTS[name],
                "calls": CALLS[name],
                "external_spend": 0,
            }
        ):
            return False
        calls = final["simulated_calls"]
        tasks = final["task_records"]
        if any(
            not isinstance(r, dict)
            or not isinstance(r.get("id"), str)
            or r.get("provider_calls") != 1
            for r in tasks
        ):
            return False
        if any(
            not isinstance(r, dict)
            or not isinstance(r.get("task_id"), str)
            or not isinstance(r.get("call_id"), str)
            for r in calls
        ):
            return False
        if (
            len({r["task_id"] for r in calls}) != len(calls)
            or len({r["call_id"] for r in calls}) != len(calls)
            or {r["id"] for r in tasks} != {r["task_id"] for r in calls}
        ):
            return False
        if name == BROKER:
            if (
                calls[0].get("outcome") not in ("reserved", "uncertain")
                or calls[0].get("actual_cost_usd") is not None
            ):
                return False
        elif any(
            r.get("outcome") != "completed" or r.get("actual_cost_usd") != 0.00014 for r in calls
        ):
            return False
        for phase in ("snapshot_before", "snapshot_after"):
            snap = evidence[phase]
            if not isinstance(snap, dict) or not all(
                snap.get(k) for k in ("files", "units", "kernel", "journals", "mounts")
            ):
                return False
        if name == INFRA:
            return evidence["all_driver_contracts"] == list(SCENARIOS)
        if name == BROKER:
            return counts["invalid_approval_rejected"] == 5
        if name == MOBILE:
            # Require each grant to reach its own protected handoff. A pair
            # of calls alone cannot prove either verification result.
            profiles = ["android-presentation-v1", "watch-presentation-v1"]
            work = [e.get("work", {}) for e in self.events if e["event"] == "task_result"]
            handoffs = [e for e in self.events if e["event"] == "mobile_verification"]
            if not (
                all(r.get("state") == "REVIEW_REQUIRED" for r in tasks)
                and [w.get("profile") for w in work] == profiles
                and all(w.get("state") == "ready_for_release" for w in work)
                and {w.get("task_id") for w in work} == {r["id"] for r in tasks}
                and [e.get("profile") for e in handoffs] == profiles
                and all(
                    counts[key] == 2
                    for key in (
                        "complete_pipeline_ready_for_owner_release",
                        "independent_review_and_protected_result",
                        "task_lease_and_result_bound",
                        "one_offline_call",
                        "durable_task_deadline_preserved",
                        "guardian_stopped_after_task",
                    )
                )
            ):
                return False
            from tools.supervised_development_profiles import CHECKS

            reviews = [
                e["evidence"]
                for e in checks
                if e["name"] == "independent_review_and_protected_result"
            ]
            for event, task, review in zip(handoffs, work, reviews, strict=True):
                proof = event["evidence"]
                stages = proof["tests"]["checks"]
                if (
                    event.get("task_id") != task["task_id"]
                    or encoded(proof) != encoded(review)
                    or proof["independent_review"]["verified"] is not True
                    or proof["tests"]["passed"] is not True
                    or proof["security"]["passed"] is not True
                    or [c["name"] for c in stages] != list(CHECKS[event["profile"]][:-1])
                    or any(type(c["returncode"]) is not int or c["returncode"] != 0 for c in stages)
                ):
                    return False
            return True
        return counts["task_lease_and_result_bound"] == 1


def stream(value, **binding):
    if "diagnostics" in value and binding["scenario"] != BASE:
        if binding["scenario"] not in overlays(value):
            raise ValueError("diagnostic_phase_outside_scope")
        return DiagnosticStream(diagnostic_id=value["diagnostics"]["id"], **binding)
    return EvidenceStream(**binding)


def summary(results, *, inventory=OVERLAYS):
    if inventory not in (OVERLAYS, (MOBILE,)):
        raise ValueError("diagnostic_inventory")
    rows: list[dict] = []
    if len(results) > len(inventory):
        raise ValueError("diagnostic_inventory")
    for i, name in enumerate(inventory):
        status = "NOT_RUN"
        reason = ""
        if i < len(results):
            row = results[i]
            if row["scenario"] != name or (i and rows[-1]["status"] != COMPLETE):
                raise ValueError("diagnostic_sequence")
            status = COMPLETE if row["status"] == COMPLETE else "BLOCKED"
            reason = str(row.get("error") or "")[:8000]
        rows.append({"phase": name, "status": status, "error": reason})
    return {
        "class": CLASS,
        "phases": rows,
        "qualification": "NOT_RUN",
        "formal_credits": 0,
        "production_authority": False,
    }


def render(results, *, overall_status, overall_error, inventory=OVERLAYS):
    view = summary(results, inventory=inventory)
    lines = [
        CLASS,
        "Mobile only. No previous result credited."
        if inventory == (MOBILE,)
        else "Full diagnostic scope.",
        overall_status,
        "Formal qualification NOT_RUN. No execution or release authority.",
        overall_error,
    ]
    for phase in view["phases"]:
        lines.append(phase["phase"] + " — " + phase["status"] + " " + phase["error"])
    for row in results:
        for event in row.get("events", []):
            if event.get("event") == "assertion":
                lines.append(
                    ("OK " if event.get("passed") is True else "FAILED ") + str(event.get("name"))
                )
    return (
        '<!doctype html><meta charset="utf-8"><title>Staging diagnostics</title><pre style="white-space:pre-wrap">'
        + html.escape("\n".join(lines))
        + "</pre>"
    )
