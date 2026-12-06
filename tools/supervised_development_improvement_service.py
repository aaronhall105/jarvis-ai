"""Protected adapters for bounded improvements, using existing broker sockets/services.

Nothing enables this capability on installation or import. Both broker policy and
Guardian task leases must be explicitly provisioned by the owner. No alternate
socket, worker identity, source root, credential, or command can arrive via IPC.
"""

from __future__ import annotations

import ast
import hashlib
from pathlib import Path
import sqlite3
import time
import base64
import json
import socket
import struct
import subprocess
from types import SimpleNamespace
from typing import Any

from tools.autonomy_broker import Denied, canonical
from tools.autonomy_broker_host import CANONICAL, SAFE_ENV
from tools.supervised_development_grants import ImprovementGrants, digest
from tools.supervised_development_offers import ImprovementOffers, ImprovementProduct
from tools.supervised_development_product import OPERATOR_DATABASE, readonly_ledger

SOCKET = "/run/jarvis-autonomy-broker/operator.sock"


def configuration(policy: dict) -> dict:
    value = policy.get("bounded_improvements")
    fields = {
        "version",
        "budget_microusd",
        "provider",
        "model",
        "max_calls",
        "max_input_tokens",
        "max_output_tokens",
        "max_cost_microusd",
        "deadline_seconds",
    }
    if (
        not isinstance(value, dict)
        or set(value) not in (fields, fields | {"mobile_verification_seconds"})
        or type(value.get("version")) is not int
        or value["version"] != 1
    ):
        raise Denied("improvement_capability_not_provisioned")
    if type(value["budget_microusd"]) is not int or not 0 <= value["budget_microusd"] <= 1_000_000:
        raise Denied("improvement_budget_policy")
    if "mobile_verification_seconds" in value and (
        type(value["mobile_verification_seconds"]) is not int
        or not 1 <= value["mobile_verification_seconds"] <= 300
    ):
        raise Denied("improvement_verification_policy")
    return value


def quiescent(policy: dict) -> bool:
    result = subprocess.run(
        ["/usr/bin/pgrep", "-u", str(policy["autonomy_uid"])],
        env=SAFE_ENV,
        capture_output=True,
        timeout=5,
        check=False,
    )
    return result.returncode == 1 and not result.stdout


def grants_for(ledger, policy: dict, guardian, *, offers=None, initialize=True):
    config = configuration(policy)
    return ImprovementGrants(
        ledger,
        keys={
            k: base64.b64decode(v, validate=True) for k, v in policy["operator_public_keys"].items()
        },
        relay_uid=policy["operator_uid"],
        worker_uid=policy["autonomy_uid"],
        guardian=guardian,
        offer=offers.request if offers else lambda *_: None,
        proposal=offers.proposal if offers else None,
        policy_sha256=digest(policy),
        budget_microusd=config["budget_microusd"],
        initialize=initialize,
    )


def admission(request: dict, actor: int, policy: dict, guardian) -> dict:
    configuration(policy)
    db = readonly_ledger(OPERATOR_DATABASE)
    try:
        return grants_for(SimpleNamespace(db=db), policy, guardian, initialize=False).admit(
            request, actor=actor
        )
    finally:
        db.close()


DISCOVERY_DATABASE = Path("/home/aaron/.local/share/jarvis-observer/roadmap.sqlite3")


def discovery_candidates(
    source_root: Path = CANONICAL, database: Path = DISCOVERY_DATABASE
) -> list[dict]:
    """Reproduce a narrow structural finding from committed source, never trust prose.

    This consumes the existing research backlog. Unsupported hypotheses stay in
    that backlog; they are not silently promoted to diagnoses or execution.
    Paths are fixed in production; injected paths are for disposable tests only.
    """
    from tools.supervised_development_runtime import _trusted_source_git, _trusted_source_git_bytes
    from tools.supervised_development_profiles import profile_paths

    if database.is_symlink() or not database.is_file():
        return []
    if _trusted_source_git(source_root, "status", "--porcelain"):
        return []
    source_sha = _trusted_source_git(source_root, "rev-parse", "HEAD")
    db = sqlite3.connect(f"file:{database}?mode=ro", uri=True, timeout=2)
    try:
        db.execute("PRAGMA query_only=ON")
        db.execute("PRAGMA trusted_schema=OFF")
        rows = db.execute(
            "SELECT id,revision,evidence FROM discovery_findings WHERE state='proposed' AND rule='bare_exception' ORDER BY priority DESC,updated,id LIMIT 50"
        ).fetchall()
    finally:
        db.close()
    candidates = []
    for identifier, revision, encoded in rows:
        try:
            if len(encoded) > 16384:
                continue
            finding = json.loads(encoded)
            path, line = finding["path"], finding["line"]
            if (
                not profile_paths("python-v1", [path])
                or not path.endswith(".py")
                or type(line) is not int
                or finding["source_sha"] != source_sha
            ):
                continue
            tree = _trusted_source_git(source_root, "ls-tree", source_sha, "--", path).split()
            if len(tree) != 4 or tree[0] not in {"100644", "100755"} or tree[2] != finding["blob"]:
                continue
            size = int(_trusted_source_git(source_root, "cat-file", "-s", tree[2]))
            if size > 2 * 1024 * 1024:
                continue
            raw = _trusted_source_git_bytes(source_root, "show", source_sha + ":" + path)
            handlers = [
                node
                for node in ast.walk(ast.parse(raw))
                if isinstance(node, ast.ExceptHandler) and node.type is None and node.lineno == line
            ]
            if len(handlers) != 1:
                continue
            test_path = (
                "bridge/tests/test_improvement_"
                + hashlib.sha256((path + ":" + str(line)).encode()).hexdigest()[:16]
                + ".py"
            )
            if _trusted_source_git(source_root, "ls-tree", source_sha, "--", test_path):
                continue  # Never overwrite a prior result under an inferred scope.
            goal = f"Review the bare exception handler at {path}:{line}. Preserve ordinary error handling, allow cancellation and exit signals to propagate, and add regression coverage for both in {test_path}. Do not change unrelated behavior."
            candidates.append(
                {
                    "eligible": True,
                    "candidate_id": "discovery:" + identifier,
                    "current_source_sha": source_sha,
                    "allowed_paths": [path, test_path],
                    "summary": goal,
                    "evidence": {
                        "profile": "python-v1",
                        "discovery_id": identifier,
                        "discovery_revision": revision,
                        "source_blob_sha256": hashlib.sha256(raw).hexdigest(),
                        "display_title": "Handle interruptions more reliably",
                        "expected_benefit": "Let interrupted work stop safely while preserving normal error handling.",
                        "acceptance_criteria": [
                            "Ordinary errors retain their intended handling.",
                            "Cancellation and exit signals are not swallowed by this handler.",
                            "Existing tests and independent verification pass.",
                        ],
                    },
                }
            )
        except (ValueError, TypeError, KeyError, SyntaxError, RecursionError):
            continue
    return candidates


def prepare_candidate(candidate, policy):
    from tools.supervised_development_runtime import _execution_readiness, WORKTREE_ROOT
    from tools.supervised_development_pipeline import GovernorTask

    config = configuration(policy)
    limits = {
        k: v
        for k, v in config.items()
        if k not in {"version", "budget_microusd", "mobile_verification_seconds"}
    }
    # Candidate eligibility already checks source, reproduction and evidence.
    # Never turn an unreviewed discovery hypothesis into an executable offer.
    if candidate.get("eligible") is not True:
        return None
    evidence = candidate["evidence"]
    paths = list(candidate["allowed_paths"])
    profile = evidence.get("profile", "python-v1")
    if profile != "python-v1" and config.get("mobile_verification_seconds"):
        limits["verification_seconds"] = config["mobile_verification_seconds"]
    detail = {
        "title": evidence.get("display_title", candidate["summary"][:200]),
        "benefit": evidence.get("expected_benefit", candidate["summary"]),
        "goal": candidate["summary"],
        "acceptance": evidence.get(
            "acceptance_criteria",
            [
                "The reviewed behavior is corrected and regression tests pass.",
                "Independent verification confirms the bounded changes preserve existing functionality.",
            ],
        ),
    }
    task = GovernorTask(
        objective=detail["goal"],
        source_sha=candidate["current_source_sha"],
        allowed_paths=tuple(paths),
        provider=limits["provider"],
        model=limits["model"],
        max_calls=limits["max_calls"],
        max_cost_usd=limits["max_cost_microusd"] / 1_000_000,
        deadline_seconds=limits["deadline_seconds"],
        owner_id="preflight",
        request_ref="",
        approval_version=3,
        profile=profile,
        max_input_tokens=limits["max_input_tokens"],
        max_output_tokens=limits["max_output_tokens"],
        verification_seconds=limits.get("verification_seconds", 0),
    )
    _execution_readiness(task, CANONICAL, WORKTREE_ROOT)
    return {
        "detail": detail,
        "limits": limits,
        "profile": profile,
        "allowed_paths": paths,
        "source_sha": task.source_sha,
        "ready": True,
    }


class ProtectedImprovementService:
    """Single writer in the existing root operator broker; GET is read-only."""

    def __init__(self, ledger, policy: dict, guardian):
        self.policy, self.guardian = policy, guardian
        configuration(policy)

        self.offers = ImprovementOffers(
            ledger,
            guardian=guardian.status,
            policy_sha256=digest(policy),
            prepare=lambda candidate: candidate["prepared"],
        )
        self.grants = grants_for(ledger, policy, guardian.status, offers=self.offers)
        with ledger.db:
            ledger.db.execute(
                "CREATE TABLE IF NOT EXISTS improvement_preparation (id TEXT NOT NULL, revision INTEGER NOT NULL, due INTEGER NOT NULL, PRIMARY KEY(id,revision))"
            )

        def notify():
            subprocess.run(
                [
                    "/usr/bin/systemctl",
                    "--no-block",
                    "start",
                    "jarvis-autonomy-broker-development-controller.service",
                ],
                env=SAFE_ENV,
                capture_output=True,
                timeout=3,
                check=False,
            )

        self.product = ImprovementProduct(self.grants, self.offers, notify)

    def root_dispatch(self, body: dict, actor: int) -> dict:
        if actor != 0 or body.get("action") != "bounded_coordinator":
            raise Denied("improvement_coordinator_peer")
        command = body.get("command")
        fields = {
            "next": set(),
            "needs_offer": {"id", "revision"},
            "claim_preparation": {"id", "revision"},
            "needs_recovery": set(),
            "offer": {"candidate"},
            "activate": {"id"},
            "complete": {"generation", "task_id"},
            "proposal": {"id", "revision"},
            "claim": {"id", "parameters"},
            "bind": {"id", "lease"},
            "finish": {"id", "state"},
            "recover": set(),
        }
        if command not in fields or set(body) != {"action", "command"} | fields[command]:
            raise Denied("improvement_coordinator_schema")
        if command in {"needs_offer", "claim_preparation"}:
            approved = self.grants.ledger.db.execute(
                "SELECT 1 FROM improvement_grants WHERE improvement_id=? AND revision=?",
                (body["id"], body["revision"]),
            ).fetchone()
            due = self.grants.ledger.db.execute(
                "SELECT due FROM improvement_preparation WHERE id=? AND revision=?",
                (body["id"], body["revision"]),
            ).fetchone()
            needed = (
                not approved
                and self.offers.request(body["id"], body["revision"]) is None
                and (due is None or due[0] <= int(time.time()))
            )
            if needed and command == "claim_preparation":
                with self.grants.ledger.db:
                    self.grants.ledger.db.execute(
                        "INSERT OR REPLACE INTO improvement_preparation VALUES(?,?,?)",
                        (body["id"], body["revision"], int(time.time()) + 6 * 3600),
                    )
            return {"needed": bool(needed)}
        if command == "needs_recovery":
            return {
                "required": bool(
                    self.grants.ledger.db.execute(
                        "SELECT 1 FROM improvement_grants WHERE state IN ('preparing','running','verifying') LIMIT 1"
                    ).fetchone()
                )
            }
        if command == "next":
            return {"body": self.grants.next_queued()}
        if command == "proposal":
            return {"detail": self.offers.proposal(body["id"], body["revision"])}
        if command == "offer":
            self.offers.refresh([body["candidate"]])
        elif command == "activate":
            original = self.grants.original(body["id"])
            row = self.grants.ledger.db.execute(
                "SELECT state FROM improvement_grants WHERE id=?", (body["id"],)
            ).fetchone()
            if row is None or row[0] != "preparing":
                raise Denied("improvement_not_prepared")
            state = self.guardian.activate_task(
                0,
                task_id=original["task_id"],
                grant_sha256=digest(original),
                revocation_epoch=original["revocation_epoch"],
                deadline_seconds=original["deadline_seconds"],
                expires_at=original["expires_at"],
                verification_seconds=original.get("verification_seconds", 0),
                profile=original["profile"],
                ready=lambda: (
                    self.offers.request(original["improvement_id"], original["revision"])
                    == {k: v for k, v in original.items() if k not in {"key_id", "signature"}}
                ),
                quiescent=lambda: quiescent(self.policy),
            )
            return {"lease": state}
        elif command == "complete":
            self.guardian.complete_task(
                0,
                generation=body["generation"],
                task_id=body["task_id"],
                quiescent=lambda: quiescent(self.policy),
            )
        elif command == "claim":
            self.grants.claim(body["id"], body["parameters"], actor=0)
        elif command == "bind":
            self.grants.bind_lease(body["id"], body["lease"], actor=0)
        elif command == "recover":
            self.grants.recover(actor=0, quiescent=quiescent(self.policy))
        elif command == "finish":
            from tools.supervised_development_controller import SupervisedDevelopmentController
            from tools.supervised_development_runtime import CONTROLLER_DATABASE

            if not quiescent(self.policy):
                raise Denied("improvement_processes_not_quiescent")
            result = None
            if body["state"] == "ready_for_release":
                original = self.grants.original(body["id"])
                reader = SupervisedDevelopmentController(CONTROLLER_DATABASE, read_only=True)
                try:
                    result = reader.snapshot(original["task_id"])
                finally:
                    reader.close()
            self.grants.finish(body["id"], actor=0, state=body["state"], result=result)
        return {"ok": True}


def root_request(command: str, **fields) -> dict[str, Any]:
    from tools.autonomy_broker_ipc import receive

    payload = canonical({"action": "bounded_coordinator", "command": command, **fields})
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
        connection.settimeout(120)
        connection.connect(SOCKET)
        _, uid, _ = struct.unpack(
            "3i", connection.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12)
        )
        if uid != 0:
            raise Denied("improvement_operator_peer")
        connection.sendall(struct.pack("!I", len(payload)) + payload)
        result = json.loads(receive(connection))
    if not isinstance(result, dict) or result.get("ok") is not True:
        raise Denied("improvement_operator_denied")
    return result["result"]


class RemoteGrants:
    """Root coordinator proxy; the worker cannot call these operator mutations."""

    def next_queued(self):
        return root_request("next")["body"]

    def get_proposal(self, identifier, revision):
        return root_request("proposal", id=identifier, revision=revision)["detail"]

    def claim(self, identifier, parameters, *, actor):
        return root_request("claim", id=identifier, parameters=parameters)

    def bind_lease(self, identifier, lease, *, actor):
        root_request("bind", id=identifier, lease=lease)

    def finish(self, identifier, *, actor, state, result=None):
        root_request("finish", id=identifier, state=state)

    def recover(self, *, actor, quiescent):
        root_request("recover")


def run_bounded(runtime, policy: dict) -> dict:
    from tools.autonomy_guardian import Guardian
    from tools.autonomy_broker_runtime import emergency_stop
    from tools.supervised_development_grant_runtime import GrantCoordinator
    from tools.supervised_development_runtime import _execution_readiness

    configuration(policy)

    class RemoteGuardian:
        def state(self):
            return Guardian().state()

        def activate_task(self, euid, **terms):
            if not terms["ready"]() or not terms["quiescent"]():
                raise Denied("improvement_not_ready")
            row = runtime.controller.snapshot(terms["task_id"])
            return root_request("activate", id=row["approval"]["request_ref"])["lease"]

        def complete_task(self, euid, **terms):
            root_request("complete", generation=terms["generation"], task_id=terms["task_id"])

        def stop(self, euid, terminate):
            emergency_stop()

    guardian = RemoteGuardian()

    def ready(task):
        try:
            _execution_readiness(task, runtime.source_root, runtime.worktree_root)
            return True
        except Exception:
            return False

    coordinator = GrantCoordinator(
        RemoteGrants(),
        guardian,
        runtime.controller,
        readiness=ready,
        execute=runtime._run_worker_subprocess,
        quiescent=lambda: quiescent(policy),
        terminate=emergency_stop,
    )
    # Refresh is a separate bounded read-only preparation step. It does not wait
    # for an individual grant. Research remains on its existing observer schedule.
    if root_request("needs_recovery")["required"]:
        coordinator.recover()
    # Slow source/tool inspection runs here, never on the STOP-serving socket.
    # Per-item preparation failure must not prevent consumption of existing grants.
    prepared_count = 0
    from tools.supervised_development_runtime import BoundedCandidateSource

    candidates = []
    try:
        source = BoundedCandidateSource(source_root=CANONICAL)
        try:
            candidates = source.review_queue()
        finally:
            source.close()
    except Exception:
        pass
    try:
        candidates.extend(discovery_candidates())
    except Exception:
        pass  # A research read failure cannot block independently approved work.
    for row in candidates:
        if not row["eligible"]:
            continue
        try:
            identifier = digest(
                {
                    "core_candidate": row["candidate_id"],
                    "source": row["current_source_sha"],
                    "evidence": row["evidence"],
                }
            )
            if not root_request("needs_offer", id=identifier, revision=1)["needed"]:
                continue
            if prepared_count >= 4:
                break
            if not root_request("claim_preparation", id=identifier, revision=1)["needed"]:
                continue
            prepared_count += 1
            prepared = prepare_candidate(row, policy)
            root_request("offer", candidate={"id": identifier, "revision": 1, "prepared": prepared})
        except Exception:
            continue
    result = {"state": "idle"}
    for _ in range(50):
        result = coordinator.run_once()
        if result["state"] == "idle":
            break
    return result
