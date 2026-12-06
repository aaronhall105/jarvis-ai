"""Opt-in real mobile qualification; disposable keys and deterministic provider only.

JARVIS_TEST_MOBILE_BUNDLE / SOURCE / REPORT select isolated test fixtures, never
production factories or authority. Normal CI still tests the fail-closed gates.
"""

import hashlib
import json
import os
from pathlib import Path
import subprocess
import time
from unittest.mock import Mock

import pytest

from tools.supervised_development_controller import SupervisedDevelopmentController
from tools.supervised_development_grants import MOBILE_DOMAIN, digest
from tools.supervised_development_grant_runtime import GrantCoordinator
from tools.supervised_development_integration import (
    prepare_proposal,
    approval_request,
    _verify_approval,
)
from tools.supervised_development_mobile import SealedMobileVerifier, qualified_resource_limits
from tools.supervised_development_pipeline import SupervisedDevelopmentPipeline
from tools.supervised_development_runtime import RuntimeReview
from tools.supervised_development_worker import BoundedDevelopmentWorker
from tools.tests.test_autonomy_guardian import guardian as guardian
from tools.tests.test_guardian_task_leases import bounded as bounded
from tools.tests.test_supervised_development_grants import fixture as fixture


@pytest.mark.parametrize("profile", ["android-presentation-v1", "watch-presentation-v1"])
def test_real_mobile_qualification_and_protected_result_handoff(
    profile, tmp_path, fixture, bounded, monkeypatch
):
    if not os.getenv("JARVIS_TEST_MOBILE_BUNDLE"):
        pytest.skip("opt-in sealed mobile qualification fixture")
    bundle = Path(os.environ["JARVIS_TEST_MOBILE_BUNDLE"])
    source = Path(os.environ["JARVIS_TEST_MOBILE_SOURCE"])
    report = Path(os.environ["JARVIS_TEST_MOBILE_REPORT"])
    source_sha = subprocess.check_output(
        ["git", "-C", str(source), "rev-parse", "HEAD"], text=True
    ).strip()

    # Qualification must bootstrap from inventory, then run every actual check.
    # This class exists only in tests; production preflight always requires proof.
    class QualificationVerifier(SealedMobileVerifier):
        def preflight(self, source_sha=None, deadline_seconds=120):
            return self.inventory()

    verifier = QualificationVerifier(bundle, owner_uid=os.getuid(), check_parents=False)
    resources = qualified_resource_limits()
    environment = verifier.inventory()
    policy = json.loads(bounded.policy_path.read_text())
    policy["mobile_verification_seconds"] = 300
    bounded.policy_path.write_text(json.dumps(policy))
    (bounded.base / "installed.json").write_text(
        json.dumps(
            {
                "files": {
                    str(bounded.policy_path): hashlib.sha256(
                        bounded.policy_path.read_bytes()
                    ).hexdigest()
                }
            }
        )
    )
    grants, _, offers, proposal, sign, _ = fixture
    grants.guardian, grants.clock = bounded.status, time.time
    path = (
        "android/jarvis-voice-client/app/src/main/java/com/aaron/jarvisvoice/ChatTextFormatter.java"
        if profile.startswith("android")
        else "android/jarvis-voice-client/wear/src/main/res/values/strings.xml"
    )
    old = "package com.aaron.jarvisvoice;" if profile.startswith("android") else "<resources>"
    new = old + (
        "\n// Isolated qualification fixture; no functional change."
        if profile.startswith("android")
        else "\n    <!-- Isolated qualification fixture; no functional change. -->"
    )
    assert old in (source / path).read_text()
    detail = {
        "goal": "Qualify the complete isolated mobile verification and result handoff.",
        "benefit": "Qualification only; no product improvement or release is claimed.",
        "acceptance": ["Every mandatory check and independent review passes."],
    }
    grants.proposal = lambda *_: detail
    body = sign(
        proposal(
            version=2,
            verification_seconds=300,
            profile=profile,
            source_sha=source_sha,
            allowed_paths=[path],
            offer_sha256=digest(detail),
            max_input_tokens=32768,
            max_output_tokens=8192,
            revocation_epoch=bounded.state()["revocation_epoch"],
            expires_at=int(time.time()) + 3600,
        ),
        MOBILE_DOMAIN,
    )
    grants.approve(body, 1000)
    assert grants.approve(body, 1000)["state"] == "queued"
    controller = SupervisedDevelopmentController(tmp_path / "controller.sqlite3")
    monkeypatch.setattr(
        "tools.supervised_development_controller._request_protected_admission",
        lambda request: grants.admit(request, actor=1001),
    )
    calls = []

    def provider(prompt, model, deadline):
        assert 0 < deadline <= 120
        calls.append(deadline)
        return json.dumps(
            {
                "protocol_version": 1,
                "explanation": detail["goal"],
                "edits": [{"path": path, "old_text": old, "new_text": new}],
            }
        ), {"input_tokens": 20, "output_tokens": 20}

    def execute(task_id, task):
        worker = BoundedDevelopmentWorker(
            source,
            worktree_root=tmp_path / "work",
            provider_call=provider,
            input_price_per_million=1,
            output_price_per_million=1,
            max_input_tokens=32768,
            max_output_tokens=8192,
            mobile_verifier=verifier,
        )
        return SupervisedDevelopmentPipeline(controller, worker, RuntimeReview()).execute(
            task_id, task, current_base_sha=source_sha
        )

    errors = []

    def recorded_execute(task_id, task):
        try:
            return execute(task_id, task)
        except Exception as error:
            errors.append(repr(error))
            raise

    coordinator = GrantCoordinator(
        grants,
        bounded,
        controller,
        readiness=lambda _: bool(verifier.inventory()),
        execute=recorded_execute,
        quiescent=lambda: True,
        terminate=Mock(),
    )
    start = time.monotonic()
    try:
        result = coordinator.run_once()
        assert result["state"] == "ready_for_release", (errors, verifier.last_output[-12000:])
        snapshot = controller.snapshot(body["task_id"])
        evidence = snapshot["evidence"]
        assert len(calls) == 1 and evidence["independent_review"]["verified"]
        assert coordinator.run_once()["state"] == "idle"
        exported = prepare_proposal(
            controller.database,
            body["task_id"],
            tmp_path / "work",
            expected_receipt_uid=os.getuid(),
        )
        assert exported["allowed_paths"] == [path]
        # A bounded implementation signature is not a publication approval.
        with pytest.raises(Exception, match="integration_approval_schema"):
            _verify_approval(body, exported, {})
        unsigned = approval_request(
            exported, key_id=body["key_id"], expires_at=int(time.time()) + 300
        )
        assert unsigned["action"] == "create_development_pr" and "signature" not in unsigned
        # A separate genuine disposable signature can publish only a mock draft.
        import base64
        import sqlite3
        from tools.autonomy_broker_store import Records
        from tools.supervised_development_integration import _publish, DOMAIN as RELEASE_DOMAIN
        from tools.tests.test_supervised_development_handoff import GitHubFixture

        release = sign(unsigned, RELEASE_DOMAIN)
        release_policy = {
            "owner_public_keys": {
                body["key_id"]: base64.b64encode(fixture[5][body["key_id"]]).decode()
            },
            "github_actor_id": 123,
        }
        records_root = tmp_path / "publication"
        records_root.mkdir(mode=0o700)
        records = Records(records_root, owner=os.getuid(), check_parents=False)
        github = GitHubFixture(exported)
        with sqlite3.connect(controller.database, isolation_level=None) as db:
            receipt = _publish(db, exported, release, release_policy, github, records)
        assert receipt["status"] == "PR_REVIEW_REQUIRED"
        assert [route for route, _ in github.writes] == [
            "git/blobs",
            "git/trees",
            "git/commits",
            "git/refs",
            "pulls",
        ]
        assert github.writes[-1][1]["draft"] is True
        assert "owner_merge_approval" in receipt["required_gates"]
        duration = int((time.monotonic() - start) * 1000)
        assert duration < 270000  # Reserve 30 seconds of the five-minute allowance.
        report.mkdir(parents=True, exist_ok=True)
        (report / (profile + ".json")).write_text(
            json.dumps(
                {
                    "resources": resources,
                    "source_sha": source_sha,
                    "profile": profile,
                    "duration_ms": duration,
                    "environment_sha256": environment,
                    "checks": evidence["tests"]["checks"],
                    "independent_review": evidence["independent_review"],
                    "proposal_sha256": exported["proposal_sha256"],
                    "fixture_provider_calls": len(calls),
                    "paid_provider_calls": 0,
                    "mock_handoff_status": receipt["status"],
                    "guardian": bounded.status()["state"],
                },
                indent=2,
            )
        )
    finally:
        controller.close()
