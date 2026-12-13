"""One real disposable owner signature through the existing isolated pipeline."""

import json
import subprocess
import time
from unittest.mock import Mock

import pytest

from tools.autonomy_broker import Denied
from tools.supervised_development_controller import SupervisedDevelopmentController
from tools.supervised_development_grant_runtime import GrantCoordinator
from tools.supervised_development_grants import digest
from tools.supervised_development_pipeline import SupervisedDevelopmentPipeline
from tools.supervised_development_runtime import RuntimeReview
from tools.supervised_development_worker import BoundedDevelopmentWorker
from tools.tests.test_autonomy_guardian import guardian as guardian
from tools.tests.test_guardian_task_leases import bounded as bounded
from tools.tests.test_supervised_development_grants import fixture as fixture


@pytest.fixture
def experience(tmp_path, fixture, bounded, monkeypatch):
    grants, _, offers, proposal, sign, _ = fixture
    grants.guardian, grants.clock = bounded.status, time.time
    details = {
        "goal": "Correct the answer function to return 42; preserve its interface.",
        "benefit": "Return the correct result.",
        "acceptance": ["The existing answer regression passes."],
    }
    grants.proposal = lambda *_: details
    source = tmp_path / "source"
    (source / "bridge/app").mkdir(parents=True)
    (source / "bridge/tests").mkdir(parents=True)
    (source / "bridge/app/example.py").write_text("def answer():\n    return 0\n")
    (source / "bridge/tests/test_example.py").write_text(
        # The unchanged baseline is healthy but lacks the new semantic case.
        # The deterministic candidate must add the strict 42 regression below.
        "from app.example import answer\n\n\ndef test_answer_interface():\n    assert isinstance(answer(), int)\n"
    )

    def git(*args):
        return subprocess.check_output(["git", "-C", str(source), *args], text=True).strip()

    git("init", "-q")
    git("add", ".")
    git(
        "-c",
        "user.name=Fixture",
        "-c",
        "user.email=fixture@invalid",
        "-c",
        "commit.gpgsign=false",
        "commit",
        "-qm",
        "fixture",
    )
    source_sha = git("rev-parse", "HEAD")
    controller = SupervisedDevelopmentController(tmp_path / "controller.sqlite3")
    monkeypatch.setattr(
        "tools.supervised_development_controller._request_protected_admission",
        lambda request: grants.admit(request, actor=995),
    )
    calls = []
    behavior = {"answer": 42}

    def transport(prompt, model, deadline):
        calls.append(prompt)
        if behavior.get("stop"):
            bounded.stop(1000, Mock())
        return json.dumps(
            {
                "protocol_version": 1,
                "explanation": "Correct the fixture answer.",
                "edits": [
                    {
                        "path": "bridge/app/example.py",
                        "old_text": "return 0",
                        "new_text": "return " + str(behavior["answer"]),
                    },
                    {
                        "path": "bridge/tests/test_example.py",
                        "old_text": "    assert isinstance(answer(), int)\n",
                        "new_text": "    assert isinstance(answer(), int)\n\n\ndef test_correct_answer():\n    assert answer() == 42\n",
                    },
                ],
            }
        ), {"input_tokens": 20, "output_tokens": 20}

    def execute(task_id, task):
        worker = BoundedDevelopmentWorker(
            source,
            worktree_root=tmp_path / "work",
            provider_call=transport,
            input_price_per_million=1,
            output_price_per_million=1,
            max_input_tokens=4000,
            max_output_tokens=1000,
        )
        pipeline = SupervisedDevelopmentPipeline(controller, worker, RuntimeReview())
        try:
            return pipeline.execute(task_id, task, current_base_sha=source_sha)
        except Exception as exc:
            behavior["error"] = repr(exc)
            raise

    coordinator = GrantCoordinator(
        grants,
        bounded,
        controller,
        readiness=lambda _: True,
        execute=execute,
        quiescent=lambda: True,
        terminate=Mock(),
    )

    def approve(index=0):
        body = proposal(
            index,
            source_sha=source_sha,
            allowed_paths=["bridge/app/example.py", "bridge/tests/test_example.py"],
            offer_sha256=digest(details),
            max_input_tokens=4000,
            revocation_epoch=bounded.state()["revocation_epoch"],
            expires_at=int(time.time()) + 3600,
        )
        grants.approve(body, 1000)
        return body

    yield coordinator, approve, calls, behavior, grants, bounded, controller
    controller.close()


def test_one_approval_runs_real_edit_tests_independent_review_and_result(experience):
    coordinator, approve, calls, behavior, grants, guardian, controller = experience
    body = approve()
    result = coordinator.run_once()
    assert result["state"] == "ready_for_release", behavior
    assert len(calls) == 1
    evidence = controller.snapshot(body["task_id"])["evidence"]
    assert evidence["independent_review"]["verified"] is True
    assert evidence["tests"]["passed"] is True
    assert grants.approve(body, 1000)["state"] == "ready_for_release"
    assert coordinator.run_once()["state"] == "idle"
    assert len(calls) == 1
    assert guardian.status()["state"] == "STOPPED"


def test_failed_tests_do_not_block_next_approved_improvement(experience):
    coordinator, approve, calls, behavior, grants, guardian, _ = experience
    approve(0)
    approve(1)
    epoch = guardian.state()["revocation_epoch"]
    behavior["answer"] = 7
    assert coordinator.run_once()["state"] == "failed"
    behavior["answer"] = 42
    assert coordinator.run_once()["state"] == "ready_for_release"
    assert guardian.state()["revocation_epoch"] == epoch
    assert len(calls) == 2
    assert {item["state"] for item in grants.pending()} == {"failed", "ready_for_release"}


def test_emergency_stop_revokes_active_result_and_queued_authority(experience):
    coordinator, approve, calls, behavior, grants, guardian, _ = experience
    approve(0)
    approve(1)
    behavior["stop"] = True
    assert coordinator.run_once()["state"] == "reconciliation_required"
    assert guardian.status()["state"] == "STOPPED"
    assert coordinator.run_once()["state"] == "idle"
    assert len(calls) == 1
    assert {item["state"] for item in grants.pending()} == {"revoked"}


def test_restart_never_replays_uncertain_work(experience):
    coordinator, approve, calls, _, grants, guardian, controller = experience
    body = approve()
    controller.create_grant_task(body, grants.proposal(body["improvement_id"], 1)["goal"])
    grants.claim(body["request_id"], controller.snapshot(body["task_id"])["parameters"], actor=0)
    coordinator.recover()
    assert grants.pending()[0]["state"] == "revoked"
    assert coordinator.run_once()["state"] == "idle"
    assert not calls
    with pytest.raises(Denied):
        grants.original(body["request_id"])


def test_blocked_readiness_does_not_start_a_call_or_block_another_item(experience):
    coordinator, approve, calls, _, grants, _, _ = experience
    first = approve(0)
    approve(1)
    coordinator.readiness = lambda task: task.request_ref != first["request_id"]
    assert coordinator.run_once()["state"] == "blocked"
    assert coordinator.run_once()["state"] == "ready_for_release"
    assert len(calls) == 1
    assert {item["state"] for item in grants.pending()} == {"blocked", "ready_for_release"}


def test_unstarted_readiness_retry_keeps_original_consent_and_budget(experience):
    coordinator, approve, calls, _, grants, _, _ = experience
    body = approve()
    coordinator.readiness = lambda _: False
    assert coordinator.run_once()["state"] == "blocked"
    assert (
        grants.ledger.db.execute(
            "SELECT reserved FROM improvement_grants WHERE id=?", (body["request_id"],)
        ).fetchone()[0]
        == 0
    )
    assert coordinator.run_once()["state"] == "idle"
    assert not calls
    grants.clock = lambda: time.time() + 301
    coordinator.readiness = lambda _: True
    assert coordinator.run_once()["state"] == "ready_for_release"
    assert len(calls) == 1
