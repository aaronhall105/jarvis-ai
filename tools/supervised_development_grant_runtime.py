"""One-grant adapter around the existing supervised lifecycle and worker.

No second coding engine or release executor. Production supplies fixed privileged
adapters; test injection stays in disposable state. A caller-supplied callback is
never accepted on HTTP/IPC. The coding subprocess remains an unprivileged identity.
"""

from __future__ import annotations

from typing import Any, Callable, Protocol

from tools.autonomy_broker import Denied
from tools.supervised_development_controller import SupervisedDevelopmentController
from tools.supervised_development_grants import digest
from tools.supervised_development_pipeline import GovernorTask, SupervisedDevelopmentPipeline


def task_from_grant(body: dict[str, Any], goal: str) -> GovernorTask:
    return GovernorTask(
        objective=goal,
        source_sha=body["source_sha"],
        allowed_paths=tuple(sorted(body["allowed_paths"])),
        provider=body["provider"],
        model=body["model"],
        max_calls=body["max_calls"],
        max_cost_usd=body["max_cost_microusd"] / 1_000_000,
        deadline_seconds=body["deadline_seconds"],
        owner_id=body["key_id"],
        request_ref=body["request_id"],
        expires_at=body["expires_at"],
        approval_version=3,
        profile=body["profile"],
        grant_sha256=digest(body),
        max_input_tokens=body["max_input_tokens"],
        max_output_tokens=body["max_output_tokens"],
        verification_seconds=body.get("verification_seconds", 0),
    )


class GrantQueue(Protocol):
    def next_queued(self) -> dict[str, Any] | None: ...
    def get_proposal(self, identifier: str, revision: int) -> dict[str, Any] | None: ...
    def claim(self, grant_id: str, parameters: dict[str, Any], *, actor: int) -> Any: ...
    def bind_lease(self, grant_id: str, lease: dict[str, Any], *, actor: int) -> None: ...
    def finish(
        self, grant_id: str, *, actor: int, state: str, result: dict[str, Any] | None = None
    ) -> None: ...
    def recover(self, *, actor: int, quiescent: bool) -> None: ...


class TaskGuardian(Protocol):
    def state(self) -> dict[str, Any]: ...
    def activate_task(
        self,
        euid: int,
        *,
        task_id: str,
        grant_sha256: str,
        revocation_epoch: str,
        deadline_seconds: int,
        ready: Callable[[], bool],
        quiescent: Callable[[], bool],
        expires_at: int | None = None,
    ) -> dict[str, Any]: ...
    def complete_task(
        self,
        euid: int,
        *,
        generation: str,
        task_id: str,
        terminate: Callable,
        quiescent: Callable[[], bool],
    ) -> Any: ...
    def stop(self, euid: int, terminate: Callable) -> Any: ...


class GrantCoordinator:
    """Claims one grant and prepares a verified local result without more consent.

    `execute` is the fixed unprivileged subprocess runner in production; isolated
    tests use the same SupervisedDevelopmentPipeline with a fixture transport.
    Independent review is part of that pipeline, outside generated code.
    """

    def __init__(
        self,
        grants: GrantQueue,
        guardian: TaskGuardian,
        controller: SupervisedDevelopmentController,
        *,
        readiness: Callable[[GovernorTask], bool],
        execute: Callable[[str, GovernorTask], dict[str, Any]],
        quiescent: Callable[[], bool],
        terminate: Callable[[], None],
    ):
        self.grants, self.guardian, self.controller = grants, guardian, controller
        self.readiness, self.execute = readiness, execute
        self.quiescent, self.terminate = quiescent, terminate

    def run_once(self) -> dict[str, Any]:
        if not self.quiescent():
            raise Denied("improvement_processes_not_quiescent")
        body = self.grants.next_queued()
        if body is None:
            return {"state": "idle"}
        grant_id, task_id = body["request_id"], body["task_id"]
        try:
            proposal = self.grants.get_proposal(body["improvement_id"], body["revision"])
            if not isinstance(proposal, dict) or digest(proposal) != body["offer_sha256"]:
                self.grants.finish(grant_id, actor=0, state="blocked")
                return {"state": "blocked", "grant_id": grant_id}
            task = task_from_grant(body, proposal["goal"])
            if not self.readiness(task):
                self.grants.finish(grant_id, actor=0, state="blocked")
                return {"state": "blocked", "grant_id": grant_id}
            self.controller.create_grant_task(body, task.objective)
            parameters = self.controller.snapshot(task_id)["parameters"]
            if digest(parameters) != SupervisedDevelopmentPipeline._parameters_hash(task):
                raise Denied("improvement_task_projection_mismatch")
        except Exception:
            self.grants.finish(grant_id, actor=0, state="blocked")
            return {"state": "blocked", "grant_id": grant_id}
        lease = None
        result = None
        state = "reconciliation_required"
        try:
            self.grants.claim(grant_id, parameters, actor=0)
            lease = self.guardian.activate_task(
                0,
                task_id=task_id,
                grant_sha256=digest(body),
                revocation_epoch=body["revocation_epoch"],
                deadline_seconds=body["deadline_seconds"],
                expires_at=body["expires_at"],
                **(
                    {"verification_seconds": task.verification_seconds, "profile": task.profile}
                    if task.verification_seconds
                    else {}
                ),
                ready=lambda: self.readiness(task),
                quiescent=self.quiescent,
            )
            self.grants.bind_lease(grant_id, lease, actor=0)
            result = self.execute(task_id, task)
            # Read the authoritative controller result, never a worker's success flag.
            if result != self.controller.snapshot(task_id):
                raise Denied("improvement_result_projection_mismatch")
            state = "ready_for_release" if result["state"] == "REVIEW_REQUIRED" else "failed"
        except Exception:
            self.controller.recover_after_restart(task_id)
        finally:
            current = self.guardian.state()
            if lease and current["generation"] == lease["generation"]:
                self.guardian.complete_task(
                    0,
                    generation=lease["generation"],
                    task_id=task_id,
                    terminate=self.terminate,
                    quiescent=self.quiescent,
                )
            elif current["state"] != "STOPPED" or not self.quiescent():
                # A mismatched lease is never silently retired or resumed.
                self.guardian.stop(0, self.terminate)
                if not self.quiescent():
                    raise Denied("improvement_stop_unconfirmed")
            self.grants.finish(
                grant_id,
                actor=0,
                state=state,
                result=result if state == "ready_for_release" else None,
            )
        return {"grant_id": grant_id, "task_id": task_id, "state": state}

    def recover(self) -> None:
        """A restart never repeats a charged attempt or manufactures new authority."""
        self.guardian.stop(0, self.terminate)
        if not self.quiescent():
            raise Denied("improvement_stop_unconfirmed")
        for row in self.controller.db.execute(
            "SELECT id FROM tasks WHERE state IN ('RUNNING','REVIEW_PENDING')"
        ).fetchall():
            self.controller.recover_after_restart(row[0])
        self.grants.recover(actor=0, quiescent=True)
