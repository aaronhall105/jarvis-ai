"""Separate verification time cannot extend model admission or other authority."""

import json
import time
import uuid
from unittest.mock import Mock

import pytest

from tools.autonomy_broker import Denied
from tools.autonomy_guardian import UnsafeState
from tools.supervised_development_controller import LifecycleError, SupervisedDevelopmentController
from tools.supervised_development_grants import MOBILE_DOMAIN, DOMAIN, digest, verify_grant
from tools.supervised_development_pipeline import ControllerCallLedger
from tools.supervised_development_grant_runtime import task_from_grant
from tools.supervised_development_profiles import execution_seconds
from tools.tests.test_supervised_development_grants import fixture as fixture
from tools.tests.test_autonomy_guardian import guardian as guardian
from tools.tests.test_guardian_task_leases import bounded as bounded, activate


def mobile(fixture, **changes):
    grants, state, offers, proposal, sign, keys = fixture
    body = proposal(
        version=2,
        profile="watch-presentation-v1",
        verification_seconds=300,
        allowed_paths=["android/jarvis-voice-client/wear/src/main/res/values/strings.xml"],
        **changes,
    )
    return sign(body, MOBILE_DOMAIN)


def test_new_signed_domain_binds_verification_but_preserves_model_limits(fixture):
    body = mobile(fixture)
    assert verify_grant(body, fixture[5], now=1000)["verification_seconds"] == 300
    assert body["deadline_seconds"] == 120
    task = task_from_grant(body, "Improve the reviewed label.")
    assert execution_seconds(task) == 420
    for changed in (
        {"verification_seconds": 301},
        {"deadline_seconds": 121},
        {"profile": "python-v1"},
    ):
        with pytest.raises(Denied):
            verify_grant({**body, **changed}, fixture[5], now=1000)
    for domain in (DOMAIN, b"jarvis-development-integration-v1\n"):
        with pytest.raises(Denied, match="signature"):
            verify_grant(fixture[4](body, domain), fixture[5], now=1000)
    legacy = fixture[3](2)
    assert verify_grant(legacy, fixture[5], now=1000)["version"] == 1
    with pytest.raises(Denied, match="schema"):
        verify_grant({**legacy, "verification_seconds": 300}, fixture[5], now=1000)


@pytest.mark.parametrize(
    "elapsed,operation,allowed",
    [(121, "evidence", True), (121, "provider", False), (421, "evidence", False)],
)
def test_verification_time_never_extends_paid_call_window(
    fixture, tmp_path, monkeypatch, elapsed, operation, allowed
):
    grants, state, offers, proposal, sign, keys = fixture
    grants.clock = time.time
    detail = {"goal": "Improve the reviewed label."}
    grants.proposal = lambda *_: detail
    body = mobile(fixture, expires_at=int(time.time()) + 3600, offer_sha256=digest(detail))
    grants.approve(body, 1000)
    controller = SupervisedDevelopmentController(tmp_path / "controller.sqlite3")
    controller.create_grant_task(body, detail["goal"])
    parameters = controller.snapshot(body["task_id"])["parameters"]
    grants.claim(body["request_id"], parameters, actor=0)
    state.update(
        state="ACTIVE",
        generation=str(uuid.uuid4()),
        task_lease={
            "task_id": body["task_id"],
            "grant_sha256": digest(body),
            "expires_at": int(time.time()) + 420,
        },
    )
    grants.bind_lease(body["request_id"], dict(state), actor=0)
    monkeypatch.setattr(
        "tools.supervised_development_controller._request_protected_admission",
        lambda request: grants.admit(request, actor=1001),
    )
    controller.start(body["task_id"], current_base_sha=body["source_sha"])
    started = controller.db.execute("SELECT started_at FROM tasks").fetchone()[0]
    ledger = ControllerCallLedger(controller, body["task_id"])
    assert 299 < ledger.verification_deadline_monotonic - ledger.deadline_monotonic < 301
    monkeypatch.setattr("tools.supervised_development_controller._now", lambda: started + elapsed)

    def action():
        if operation == "provider":
            ledger.reserve(str(uuid.uuid4()), 0.01)
        else:
            controller.record_evidence(
                body["task_id"],
                evidence={
                    "proposal": "Checked fixture.",
                    "diff_sha256": "a" * 64,
                    "tests": {},
                    "security": {},
                },
            )

    try:
        if allowed:
            action()
        else:
            with pytest.raises(LifecycleError, match="deadline_expired"):
                action()
        assert controller.snapshot(body["task_id"])["provider_calls"] == 0
    finally:
        controller.close()


def test_guardian_needs_separate_protected_mobile_policy(bounded):
    with pytest.raises(UnsafeState, match="not provisioned"):
        activate(bounded, verification_seconds=300, profile="watch-presentation-v1")
    import hashlib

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
    for extra, profile in [(301, "watch-presentation-v1"), (300, "python-v1")]:
        with pytest.raises(UnsafeState):
            activate(bounded, verification_seconds=extra, profile=profile)
    lease = activate(bounded, verification_seconds=300, profile="watch-presentation-v1")
    assert 418 <= lease["task_lease"]["expires_at"] - time.time() <= 420
    bounded.stop(1000, Mock())
    assert bounded.status()["state"] == "STOPPED"
