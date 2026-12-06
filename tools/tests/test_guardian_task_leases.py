"""Temporary Guardian state only; never operate on host services."""

import hashlib
import json
import uuid
from unittest.mock import Mock

import pytest

from tools.autonomy_guardian import UnsafeState
from tools.tests.test_autonomy_guardian import guardian as guardian


@pytest.fixture
def bounded(guardian):
    policy = json.loads(guardian.policy_path.read_text())
    policy["bounded_tasks"] = True
    guardian.policy_path.write_text(json.dumps(policy))
    (guardian.base / "installed.json").write_text(
        json.dumps(
            {
                "files": {
                    str(guardian.policy_path): hashlib.sha256(
                        guardian.policy_path.read_bytes()
                    ).hexdigest()
                }
            }
        )
    )
    guardian.initialize_task_leases(0, lambda: True)
    return guardian


def activate(guardian, **overrides):
    return guardian.activate_task(
        0,
        **{
            "task_id": str(uuid.uuid4()),
            "grant_sha256": "a" * 64,
            "revocation_epoch": guardian.state()["revocation_epoch"],
            "deadline_seconds": 120,
            "ready": lambda: True,
            "quiescent": lambda: True,
            **overrides,
        },
    )


def test_legacy_installation_cannot_silently_enable_leases(guardian):
    with pytest.raises(UnsafeState, match="not provisioned"):
        guardian.initialize_task_leases(0, lambda: True)
    assert guardian.state()["version"] == 1


def test_normal_completion_preserves_queue_epoch_but_stop_revokes(bounded):
    epoch = bounded.state()["revocation_epoch"]
    first = activate(bounded)
    terminated = Mock()
    bounded.complete_task(
        0,
        generation=first["generation"],
        task_id=first["task_lease"]["task_id"],
        terminate=terminated,
        quiescent=lambda: True,
    )
    terminated.assert_called_once_with()
    assert bounded.state()["revocation_epoch"] == epoch
    second = activate(bounded)
    assert second["generation"] != first["generation"]
    bounded.stop(1000, Mock())
    assert bounded.state()["revocation_epoch"] != epoch
    with pytest.raises(UnsafeState, match="stale"):
        activate(bounded, revocation_epoch=epoch)


def test_completion_cannot_retire_another_task_or_resume_after_stop(bounded):
    state = activate(bounded)
    terminated = Mock()
    with pytest.raises(UnsafeState, match="mismatch"):
        bounded.complete_task(
            0,
            generation=state["generation"],
            task_id=str(uuid.uuid4()),
            terminate=terminated,
            quiescent=lambda: True,
        )
    terminated.assert_not_called()
    bounded.stop(1000, Mock())
    with pytest.raises(UnsafeState, match="mismatch"):
        bounded.complete_task(
            0,
            generation=state["generation"],
            task_id=state["task_lease"]["task_id"],
            terminate=terminated,
            quiescent=lambda: True,
        )
    assert bounded.status()["state"] == "STOPPED"


@pytest.mark.parametrize(
    "field,value",
    [
        ("ready", lambda: False),
        ("quiescent", lambda: False),
        ("deadline_seconds", 121),
        ("deadline_seconds", True),
        ("grant_sha256", "z" * 64),
    ],
)
def test_readiness_identity_and_bounds_fail_closed(bounded, field, value):
    with pytest.raises(UnsafeState):
        activate(bounded, **{field: value})
    assert bounded.status()["state"] == "STOPPED"


def test_unconfirmed_termination_revokes_remaining_grants(bounded):
    state = activate(bounded)
    with pytest.raises(UnsafeState, match="remain"):
        bounded.complete_task(
            0,
            generation=state["generation"],
            task_id=state["task_lease"]["task_id"],
            terminate=Mock(),
            quiescent=lambda: False,
        )
    assert bounded.state()["revocation_epoch"] != state["revocation_epoch"]
    assert bounded.status()["state"] == "STOPPED"


def test_expired_lease_fails_status_and_can_only_be_retired(bounded, monkeypatch):
    state = activate(bounded)
    monkeypatch.setattr(
        "tools.autonomy_guardian.time.time", lambda: state["task_lease"]["expires_at"] + 1
    )
    assert bounded.status()["trusted"] is False
    bounded.complete_task(
        0,
        generation=state["generation"],
        task_id=state["task_lease"]["task_id"],
        terminate=Mock(),
        quiescent=lambda: True,
    )
    assert bounded.status()["trusted"] is True


def test_lease_never_outlives_the_original_owner_approval(bounded, monkeypatch):
    import tools.autonomy_guardian as guardian_module

    clock = [1000]
    monkeypatch.setattr(guardian_module.time, "time", lambda: clock[0])
    lease = activate(bounded, expires_at=1020)
    assert lease["task_lease"]["expires_at"] == 1020
    clock[0] = 1021
    assert bounded.status()["trusted"] is False
    assert bounded.status()["state"] == "STOPPED"


def test_expired_approval_cannot_acquire_a_task_lease(bounded):
    with pytest.raises(UnsafeState, match="expired"):
        activate(bounded, expires_at=1)
    assert bounded.state()["state"] == "STOPPED"
