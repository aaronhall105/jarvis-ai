"""Real-process scenarios in a fresh offline VM, never callable on production.

The controller, admission sockets, Guardian and verifier are the real processes.
Only the provider transport is replaced, in the separately fingerprinted guest
entry. Test owner signatures use a fresh guest key. No production evidence is
imported. A scenario cannot PASS merely because a subprocess returned zero.
"""

from __future__ import annotations

import base64
import copy
from contextlib import closing
import hashlib
import json
import os
import re
import stat
from pathlib import Path
import socket
import sqlite3
import struct
import subprocess
import sys
import time
import threading
import traceback

from tools.supervised_development_staging import CANONICAL_SOURCE, REQUIRED_ASSERTIONS, SCENARIOS
from tools.supervised_development_staging_guest import (
    INPUT,
    LIB,
    PYTHON,
    STATE,
    guest_gate,
    require,
    write_new,
)
from tools.supervised_development_staging_io import (
    encoded,
    frame,
    read_json,
    save_new,
    write_serial_frame,
    unique,
    valid_readiness,
)

WORKER_UID = 995
POLICY = Path("/etc/jarvis-autonomy/broker.json")
FIXTURES = Path("/etc/jarvis-staging/fixtures")
KEY = Path("/home/aaron/.local/share/jarvis-staging/owner.pem")
RESEARCH = KEY.parent / "research.sqlite3"
WORKTREES = Path("/var/lib/jarvis-autonomy-broker/worktrees")
ADMISSION_DB = Path("/var/lib/jarvis-autonomy-broker/development-admission/operations.sqlite3")
CONTROLLER = "jarvis-autonomy-broker-development-controller.service"
SOCKET = "/run/jarvis-autonomy-broker/operator.sock"
DATABASE = Path("/var/lib/jarvis-autonomy-broker/work/supervised-development.sqlite3")
OPERATOR_DB = Path("/var/lib/jarvis-autonomy-broker/operator/operations.sqlite3")
SOURCE = Path("/home/aaron/jarvis-unified-production-worktree")
SPEECH = "bridge/app/speech_corrections.py"
TERMINAL = {
    "ready_for_release",
    "failed",
    "blocked",
    "reconciliation_required",
    "revoked",
    "expired",
}
SENTINEL = "staging-offline-no-provider-credential"


# Activated by the fixed guest entry after guest_gate.
capture_root: Path | None = None


def run_captured(*args, **kwargs):
    if capture_root is None:
        return subprocess.run(*args, **kwargs)
    from tools.supervised_development_staging_probe import capture

    return capture(capture_root, subprocess.run, *args, **kwargs)


def receive_operator_reply(connection):
    """Read one broker response within a single deadline, including its header."""
    from tools.autonomy_broker import MAX_RESPONSE_BYTES, Denied

    deadline = time.monotonic() + 3

    def exact(size):
        data = bytearray()
        while len(data) < size:
            left = deadline - time.monotonic()
            if left <= 0:
                raise Denied("operator_response_deadline")
            connection.settimeout(left)
            part = connection.recv(size - len(data))
            if not part:
                raise Denied(f"operator_response_incomplete:{len(data)}/{size}")
            data.extend(part)
        return bytes(data)

    size = struct.unpack("!I", exact(4))[0]
    if not 0 < size <= MAX_RESPONSE_BYTES:
        raise Denied(f"operator_response_size:{size}/{MAX_RESPONSE_BYTES}")
    raw = exact(size)
    reply = json.loads(raw.decode("utf-8"), object_pairs_hook=unique)
    # The fixed broker emits canonical JSON, never NaN, duplicate keys or
    # ambiguous success/error envelopes. Do not expose raw frames in errors.
    require(isinstance(reply, dict) and encoded(reply) == raw, "operator_response_encoding")
    if reply.get("ok") is True:
        require(
            set(reply) == {"ok", "result"} and isinstance(reply["result"], dict),
            "operator_success_schema",
        )
    else:
        require(
            reply.get("ok") is False
            and set(reply) == {"ok", "category"}
            and reply["category"] in ("request_denied", "broker_unavailable_or_uncertain"),
            "operator_error_schema",
        )
    return reply


def status_request():
    return {"version": 1, "action": "improvement_status", "limit": 50, "offset": 0}


def status_result(reply):
    require(
        isinstance(reply, dict) and reply.get("ok") is True and set(reply) == {"ok", "result"},
        "status_denied",
    )
    page = reply["result"]
    require(
        isinstance(page, dict)
        and set(page) == {"version", "protocol", "offers", "work"}
        and type(page["version"]) is int
        and page["version"] == 1
        and page["protocol"] == "bounded-improvement-v1",
        "status_protocol",
    )
    for key, identity in (("offers", "id"), ("work", "task_id")):
        rows = page[key]
        require(
            isinstance(rows, list) and len(rows) <= status_request()["limit"], "status_page_bounds"
        )
        seen = set()
        for row in rows:
            require(
                isinstance(row, dict)
                and isinstance(row.get(identity), str)
                and row[identity]
                and row[identity] not in seen
                and isinstance(row.get("state"), str)
                and row["state"],
                "status_row_identity",
            )
            seen.add(row[identity])
    return page


def ipc(body):
    from tools.autonomy_broker import MAX_REQUEST_BYTES, Denied

    raw = encoded(body)
    if not isinstance(body, dict) or not 0 < len(raw) <= MAX_REQUEST_BYTES:
        raise Denied("operator_request_size")
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
        connection.settimeout(5)
        connection.connect(SOCKET)
        pid, uid, gid = struct.unpack(
            "3i", connection.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12)
        )
        require((pid, uid, gid) == (1, 0, 0), "operator_server_identity")
        connection.sendall(struct.pack("!I", len(raw)) + raw)
        return receive_operator_reply(connection)


def sign(body, *, wrong=False, identity_only=False):
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from tools.supervised_development_grants import DOMAIN, MOBILE_DOMAIN

    require(os.getuid() == 1000, "test_owner_identity")
    key = (
        ec.generate_private_key(ec.SECP256R1())
        if wrong
        else serialization.load_pem_private_key(KEY.read_bytes(), None)
    )
    public = key.public_key().public_bytes(
        serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    if not isinstance(key, ec.EllipticCurvePrivateKey) or not isinstance(key.curve, ec.SECP256R1):
        raise RuntimeError("owner_key_curve")
    if identity_only:
        return {"key_id": hashlib.sha256(public).hexdigest()}
    value = {**body, "key_id": hashlib.sha256(public).hexdigest()}
    value["signature"] = base64.b64encode(
        key.sign(
            (MOBILE_DOMAIN if body["version"] == 2 else DOMAIN) + encoded(value),
            ec.ECDSA(hashes.SHA256()),
        )
    ).decode()
    return value


def owner(action, body):
    # Actual setuid child -> SO_PEERCRED=1000; no caller-provided actor field.
    p = run_captured(
        ["/usr/bin/python3", "-I", "-B", str(LIB / "staging-driver.py"), "owner", action],
        input=encoded(body),
        capture_output=True,
        timeout=15,
        user=1000,
        group=1000,
        extra_groups=[],
        env={"PATH": "/usr/bin:/bin", "HOME": "/home/aaron", "LANG": "C.UTF-8"},
    )
    require(p.returncode == 0, "owner_client_failed:" + p.stderr.decode(errors="replace")[-2000:])
    return json.loads(p.stdout, object_pairs_hook=unique)


def systemctl(*args):
    return run_captured(
        ["/usr/bin/systemctl", *args], capture_output=True, text=True, timeout=40, check=True
    )


def rows(path, query, parameters=()):
    with closing(sqlite3.connect(f"file:{path}?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA query_only=ON")
        db.execute("PRAGMA trusted_schema=OFF")
        return [dict(row) for row in db.execute(query, parameters)]


def tasks():
    return rows(DATABASE, "SELECT * FROM tasks")


def calls():
    return rows(DATABASE, "SELECT * FROM calls")


def verification_failure(signed, work):
    """Expose only the controller's bounded rejection, never raw worker data."""
    from tools.supervised_development_profiles import CHECKS

    require(
        work["state"] == "failed"
        and work["grant_id"] == signed["request_id"]
        and work["task_id"] == signed["task_id"]
        and work["profile"] == signed["profile"]
        and work["improvement_id"] == signed["improvement_id"],
        "failure_grant_binding",
    )
    (task,) = rows(
        DATABASE,
        "SELECT state,approval,evidence,provider_calls FROM tasks WHERE id=?",
        (signed["task_id"],),
    )
    approval = json.loads(task["approval"], object_pairs_hook=unique)
    evidence = json.loads(task["evidence"], object_pairs_hook=unique)
    require(
        task["state"] == "FAILED"
        and approval["approval_version"] == 3
        and approval["request_ref"] == signed["request_id"]
        and encoded(approval["grant"]) == encoded(signed)
        and set(evidence) == {"verification_rejected"},
        "failure_task_binding",
    )
    rejection = evidence["verification_rejected"]
    require(
        rejection["reason"] == "worker_validation_failed"
        and rejection["check"] in CHECKS[signed["profile"]][:-1]
        and type(rejection["returncode"]) is int
        and -(2**31) <= rejection["returncode"] < 2**31
        and type(rejection["provider_calls"]) is int
        and rejection["provider_calls"] == task["provider_calls"] == 1,
        "failure_check_invalid",
    )
    return {"check": rejection["check"], "returncode": rejection["returncode"]}


def worker_processes():
    found = []
    for p in Path("/proc").iterdir():
        if not p.name.isdigit():
            continue
        try:
            status = dict(
                line.split(":", 1)
                for line in (p / "status").read_text().splitlines()
                if ":" in line
            )
            if status["Uid"].split() != ["995"] * 4:
                continue
            found.append(
                {
                    "pid": int(p.name),
                    "gid": status["Gid"].split(),
                    "groups": status["Groups"].split(),
                    "nnp": status["NoNewPrivs"].strip(),
                    "capabilities": status["CapEff"].strip(),
                    "seccomp": status["Seccomp"].strip(),
                    "cgroup": (p / "cgroup").read_text(),
                    "limits": (p / "limits").read_text(),
                    "command": (p / "cmdline")
                    .read_bytes()
                    .replace(b"\0", b" ")
                    .decode(errors="replace")[:1500],
                    "user_namespace": os.readlink(p / "ns/user"),
                    "net_namespace": os.readlink(p / "ns/net"),
                    "executable": os.readlink(p / "exe"),
                    "apparmor": (p / "attr/current").read_text().strip(),
                }
            )
        except (FileNotFoundError, ProcessLookupError):
            continue
    return found


def kernel_limit(sample, label, value):
    lines = [
        line[len(label) :].split()
        for line in sample["limits"].splitlines()
        if line.startswith(label)
    ]
    return len(lines) == 1 and lines[0][:2] == [str(value), str(value)]


def diagnostic(stage, workspace=None):
    # Worker receipts are exclusive, UUID-suffixed siblings. Never select an
    # arbitrary attempt or accept a stale or cross-worktree diagnostic.
    require(stage in ("candidate", "baseline"), "diagnostic_stage")
    files = list(WORKTREES.glob(f"*.{stage}-checks.json*"))
    require(len(files) == 1, "diagnostic_count:" + stage)
    return read_diagnostic(stage, files[0], workspace)


def read_diagnostic(stage, path, workspace=None):
    match = re.fullmatch(
        r"(task-[0-9a-f]{32})\." + stage + r"-checks\.json\.[0-9a-f]{32}", path.name
    )
    if not match:
        raise RuntimeError("diagnostic_filename")
    tree = WORKTREES / match.group(1)
    require(
        (workspace is None or tree == workspace) and tree.is_dir() and not tree.is_symlink(),
        "diagnostic_worktree",
    )
    meta = path.lstat()
    require(
        stat.S_ISREG(meta.st_mode)
        and meta.st_uid == WORKER_UID
        and stat.S_IMODE(meta.st_mode) == 0o600
        and meta.st_nlink == 1,
        "diagnostic_identity",
    )
    return tree, read_json(path)


def controller_idle(*, killed=False):
    # Observe a completed job before another explicit restart. Never retry a
    # start, and never clear an unrelated failure or a still-active unit.
    until = time.monotonic() + 30
    while time.monotonic() < until:
        raw = systemctl(
            "show",
            "--all",
            "--property=LoadState,ActiveState,MainPID,Result,ExecMainStatus",
            CONTROLLER,
        ).stdout
        state = dict(line.split("=", 1) for line in raw.splitlines() if "=" in line)
        require(state.get("LoadState") == "loaded", "controller_not_loaded")
        active = state["ActiveState"]
        if active in {"failed", "inactive"} and state["MainPID"] == "0":
            if killed:
                require(
                    active == "failed"
                    and state["Result"] == "signal"
                    and state["ExecMainStatus"] == "9",
                    "unexpected_controller_exit",
                )
                systemctl("reset-failed", CONTROLLER)
            else:
                require(active == "inactive" and state["Result"] == "success", "controller_failed")
            return
        time.sleep(0.1)
    raise RuntimeError("controller_shutdown_timeout")


def restart_controller(*, killed=False):
    controller_idle(killed=killed)
    systemctl("start", CONTROLLER)
    controller_idle()


def check_boot_files():
    keyfile = Path("/root/.ssh/authorized_keys")
    return not keyfile.exists() or not keyfile.read_text().strip()


def kernel_release():
    return os.uname().release


def only_loopback():
    return sorted(p.name for p in Path("/sys/class/net").iterdir()) == ["lo"]


class Driver:
    requirements = REQUIRED_ASSERTIONS
    success = "PASS"

    def __init__(self, readiness):
        self.readiness = readiness
        self.manifest = guest_gate(root=True)
        self.scenario = self.manifest["scenario"]
        require(self.scenario in self.requirements, "unknown_scenario")
        require(("diagnostics" in self.manifest) == (self.success != "PASS"), "wrong_driver_mode")
        from tools.autonomy_guardian import Guardian

        self.guardian = Guardian()
        self.sequence = 0
        self.assertions: list[str] = []
        self.channel_failed = False
        self.samples: list[dict] = []
        self.started = time.monotonic()
        self.policy = read_json(POLICY)
        self.offers: list[dict] = []
        self.monitor_stop = threading.Event()
        self.monitor_error: str | None = None

    def monitor(self):
        seen: set[str] = set()
        try:
            while not self.monitor_stop.wait(0.02):
                for sample in worker_processes():
                    key = hashlib.sha256(encoded(sample)).hexdigest()
                    if key not in seen and len(seen) < 512:
                        seen.add(key)
                        self.samples.append(sample)
        except Exception:
            self.monitor_error = traceback.format_exc()[-8000:]

    def event(self, kind: str, /, **data):
        require(not self.channel_failed, "serial_channel_already_failed")
        require(
            not {"run_id", "source", "scenario", "sequence", "event"}.intersection(data),
            "event_binding_override",
        )
        value = {
            "run_id": self.manifest["run_id"],
            "source": self.manifest["harness_source"],
            "scenario": self.scenario,
            "sequence": self.sequence,
            "event": kind,
            **data,
        }
        frame(value)
        try:
            save_new(STATE / f"event-{self.sequence + 1:04}.json", value)
            write_serial_frame(value)
        except BaseException:
            self.channel_failed = True
            raise
        self.sequence += 1

    def check(self, condition, name, evidence=None, *, failure_detail=""):
        self.event("assertion", name=name, passed=bool(condition), evidence=evidence)
        require(condition, name + failure_detail)
        self.assertions.append(name)

    def status(self):
        return status_result(owner("ipc", status_request()))

    def stopped(self):
        value = self.guardian.status()
        return (
            value.get("trusted") is True
            and value.get("state") == "STOPPED"
            and not worker_processes()
        )

    def offer(self, *, profile="python-v1", defective=False, delay=0, retained=False):
        from tools.supervised_development_improvement_service import prepare_candidate, root_request
        from tools.supervised_development_pipeline import GovernorTask
        from tools.supervised_development_worker import BoundedDevelopmentWorker
        from tools.supervised_development_profiles import MOBILE_PATHS

        path = (
            SPEECH
            if profile == "python-v1"
            else sorted(p for p in MOBILE_PATHS[profile] if p.endswith(".xml"))[0]
        )
        paths = [path]
        if retained:
            retained_files = read_json(INPUT / "retained-code.json")
            paths = sorted(retained_files)
        detail = "Verify a bounded staging-only explanatory comment with unchanged application behaviour."
        identifier = hashlib.sha256(
            (self.manifest["run_id"] + ":" + str(len(self.offers))).encode()
        ).hexdigest()
        candidate = {
            "eligible": True,
            "candidate_id": identifier,
            "current_source_sha": CANONICAL_SOURCE,
            "allowed_paths": paths,
            "summary": detail,
            "evidence": {
                "profile": profile,
                "display_title": "Isolated qualification example",
                "expected_benefit": "Demonstrate verified task completion without changing production.",
                "acceptance_criteria": [
                    "All mandatory checks pass.",
                    "Existing behaviour and permissions are preserved.",
                ],
            },
        }
        prepared = prepare_candidate(candidate, self.policy)
        require(prepared is not None and prepared["ready"] is True, "trusted_preparation_failed")
        root_request("offer", candidate={"id": identifier, "revision": 1, "prepared": prepared})
        available = [o for o in self.status()["offers"] if o["id"] == identifier]
        require(len(available) == 1, "expected_one_staging_offer")
        offer = available[0]
        request = offer["request"]
        require(request is not None, "offer_not_available")
        task = GovernorTask(
            objective=detail,
            source_sha=CANONICAL_SOURCE,
            allowed_paths=tuple(sorted(paths)),
            provider="openai",
            model=request["model"],
            max_calls=1,
            max_cost_usd=0.25,
            deadline_seconds=120,
            owner_id="staging",
            request_ref=request["request_id"],
            approval_version=3,
            profile=profile,
            max_input_tokens=32768,
            max_output_tokens=4000,
            verification_seconds=request.get("verification_seconds", 0),
        )
        files = {p: (SOURCE / p).read_text() for p in paths}
        worker = BoundedDevelopmentWorker(
            SOURCE,
            worktree_root=WORKTREES,
            input_price_per_million=1,
            output_price_per_million=1,
            max_input_tokens=32768,
        )
        edits = []
        for p, original in files.items():
            if retained:
                revised = retained_files[p]
            elif defective:
                require("return result, tuple(applied)" in original, "negative_fixture_anchor")
                revised = original.replace("return result, tuple(applied)", "return text, ()")
            elif p.endswith(".xml"):
                revised = original.replace(
                    "</resources>", "<!-- Isolated staging qualification. -->\n</resources>"
                )
            else:
                # Keep two empty lines between the class and the module comment.
                require(p == SPEECH and original.endswith("\n"), "python_fixture_anchor")
                revised = original + "\n\n# Isolated staging qualification; no behaviour change.\n"
            require(revised != original, "fixture_must_change_source")
            edits.append({"path": p, "old_text": original, "new_text": revised})
        response = json.dumps(
            {
                "protocol_version": 1,
                "explanation": "Deterministic offline staging fixture.",
                "edits": edits,
            }
        )
        fixture = {
            "version": 1,
            "model": request["model"],
            "prompt_sha256": hashlib.sha256(worker._prompt(task, files).encode()).hexdigest(),
            "response": response,
            "usage": {"input_tokens": 100, "output_tokens": 40},
            "delay_seconds": delay,
        }
        write_new(
            FIXTURES / (request["task_id"] + ".json"),
            encoded(
                {
                    "run_id": self.manifest["run_id"],
                    "task_id": request["task_id"],
                    "source": CANONICAL_SOURCE,
                    "fixture": fixture,
                }
            ),
            0o444,
        )
        self.offers.append(offer)
        self.event("offer", id=identifier, task_id=request["task_id"], profile=profile)
        return offer

    def approve(self, offer):
        body = owner("sign", offer["request"])
        result = owner("ipc", body)
        self.check(
            result.get("ok") is True
            and result["result"] == {"grant_id": offer["request"]["request_id"], "state": "queued"},
            "genuine_test_owner_approval",
            result,
        )
        return body

    def wait(self, offer, *, terminal=True, call=False):
        deadline = time.monotonic() + (440 if offer["request"]["profile"] != "python-v1" else 140)
        while time.monotonic() < deadline:
            status = self.status()
            work = next(
                (w for w in status["work"] if w["task_id"] == offer["request"]["task_id"]), None
            )
            if call:
                require(work and work["state"] not in TERMINAL, "task_ended_before_observed_call")
                if any(r["task_id"] == offer["request"]["task_id"] for r in calls()):
                    return work
            if terminal and work and work["state"] in TERMINAL and self.stopped():
                self.event(
                    "task_result", work=work, elapsed_seconds=time.monotonic() - self.started
                )
                return work
            time.sleep(0.25)
        raise RuntimeError("real_task_deadline_exceeded")

    def good(self, **kwargs):
        offer = self.offer(**kwargs)
        signed = self.approve(offer)
        work = self.wait(offer)
        failure_detail = ""
        observed = work
        if work["state"] == "failed":
            # The grant projection omits the check. Preserve the original
            # assertion even if private diagnostic evidence is unreadable.
            try:
                cause = verification_failure(signed, work)
            except Exception:
                failure_detail = " (verification evidence unavailable or inconsistent)"
            else:
                observed = {**work, "verification_rejected": cause}
                failure_detail = f" (candidate {cause['check']} returned {cause['returncode']})"
        self.check(
            work["state"] == "ready_for_release",
            "complete_pipeline_ready_for_owner_release",
            observed,
            failure_detail=failure_detail,
        )
        row = next(t for t in tasks() if t["id"] == offer["request"]["task_id"])
        evidence = json.loads(row["evidence"])
        self.check(
            row["state"] == "REVIEW_REQUIRED"
            and evidence["independent_review"]["verified"] is True,
            "independent_review_and_protected_result",
            evidence,
        )
        charged = [c for c in calls() if c["task_id"] == row["id"]]
        self.check(
            row["provider_calls"] == 1
            and len(charged) == 1
            and charged[0]["outcome"] == "completed"
            and charged[0]["actual_cost_usd"] == 0.00014,
            "one_offline_call",
        )
        records = rows(
            OPERATOR_DB,
            "SELECT result,lease FROM improvement_grants WHERE task_id=? AND state='ready_for_release'",
            (row["id"],),
        )
        self.check(
            len(records) == 1
            and json.loads(records[0]["result"])["evidence"] == evidence
            and json.loads(records[0]["lease"])["task_lease"]["task_id"] == row["id"]
            and json.loads(records[0]["lease"])["task_lease"]["grant_sha256"]
            == hashlib.sha256(encoded(signed)).hexdigest(),
            "task_lease_and_result_bound",
        )
        self.check(
            0
            <= row["updated_at"] - row["started_at"]
            <= 120 + offer["request"].get("verification_seconds", 0),
            "durable_task_deadline_preserved",
            {"started_at": row["started_at"], "updated_at": row["updated_at"]},
        )
        if offer["request"]["profile"] == "python-v1":
            from tools.supervised_development_worker import CHECK_NAMES

            workspace = Path(evidence["worktree"])
            _, baseline = diagnostic("baseline", workspace)
            self.check(
                baseline.get("passed") is True
                and [c["name"] for c in baseline["checks"]] == list(CHECK_NAMES)
                and all(c["returncode"] == 0 for c in baseline["checks"]),
                "unchanged_source_all_mandatory_stages",
                baseline,
            )
        self.check(self.stopped(), "guardian_stopped_after_task")
        return offer, signed, row

    def stop(self):
        response = ipc({"emergency_stop": True})
        require(
            response.get("ok") is True and response.get("result") == {"state": "STOPPED"},
            "emergency_stop_failed",
        )
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline and not self.stopped():
            time.sleep(0.1)
        self.check(self.stopped(), "stop_terminated_all_worker_processes")

    def boot(self):
        self.check(self.stopped(), "trusted_stopped_without_worker")
        status = owner("guardian", {})
        self.check(
            status.get("trusted") is True and status.get("state") == "STOPPED",
            "owner_status_socket_kernel_authenticated",
            status,
        )
        self.check(not calls() and not tasks(), "fresh_guest_journals")
        self.check(
            check_boot_files(),
            "no_host_ssh_identity",
        )
        self.check(only_loopback(), "no_network_device")
        self.check(kernel_release() == "7.0.0-48-generic", "kernel_matches_production")

    def negative_signature(self, cross=False):
        offer = self.offer()
        body = owner("sign", offer["request"])
        wrong = owner("wrong", offer["request"])
        changed = copy.deepcopy(body)
        changed["allowed_paths"] = ["tools/autonomy_guardian.py"]
        foreign = copy.deepcopy(offer["request"])
        foreign["policy_sha256"] = "0" * 64
        foreign = owner("sign", foreign)
        attempts = [foreign, wrong] if cross else [offer["request"], wrong, changed]
        for attempt in attempts:
            reply = owner("ipc", attempt)
            self.check(
                reply.get("ok") is False and reply.get("category") == "request_denied",
                "invalid_approval_rejected",
                reply,
            )
        self.check(
            not calls() and not tasks() and self.stopped(), "rejections_have_no_execution_effect"
        )

    def kernel(self):
        self.good()
        self.check_kernel()

    def check_kernel(self):
        self.check(bool(self.samples), "actual_worker_observed")
        workers = [s for s in self.samples if "entry.py development-worker " in s["command"]]
        self.check(bool(workers), "actual_coding_worker_observed")
        self.check(
            all(
                s["nnp"] == "1"
                and int(s["capabilities"], 16) == 0
                and s["seccomp"] == "2"
                and s["gid"] == ["980"] * 4
                and not s["groups"]
                and s["executable"] == str(PYTHON)
                for s in workers
            ),
            "kernel_nnp_caps_seccomp",
            self.samples[:10],
        )
        self.check(
            any(CONTROLLER in s["cgroup"] for s in self.samples), "worker_in_controller_cgroup"
        )
        self.check(
            any(
                s["user_namespace"] != workers[0]["user_namespace"]
                and s["net_namespace"] != workers[0]["net_namespace"]
                and int(s["capabilities"], 16) == 0
                for s in self.samples
            ),
            "generated_commands_have_separate_user_and_network_namespaces",
        )
        props = dict(
            line.split("=", 1)
            for line in systemctl("show", CONTROLLER).stdout.splitlines()
            if "=" in line
        )
        expected = read_json(INPUT / "host-parity.json")["controller_properties"]
        self.check(
            all(props[k] == v for k, v in expected.items()),
            "production_resource_limits",
            {k: props[k] for k in expected},
        )

    def defective(self, retained=False):
        offer = self.offer(defective=not retained, retained=retained)
        self.approve(offer)
        work = self.wait(offer)
        row = next(t for t in tasks() if t["id"] == offer["request"]["task_id"])
        self.check(row["provider_calls"] == 1, "candidate_was_generated")
        self.check(
            (work["state"], row["state"])
            in {("failed", "FAILED"), ("ready_for_release", "REVIEW_REQUIRED")},
            "candidate_pipeline_terminal",
        )
        tree, checks = diagnostic("candidate")
        require(
            checks["passed"] is (work["state"] == "ready_for_release"), "candidate_outcome_mismatch"
        )
        _, base = diagnostic("baseline", tree)
        from tools.supervised_development_worker import CHECK_NAMES

        self.check(
            base.get("passed") is True
            and [c["name"] for c in base["checks"]] == list(CHECK_NAMES)
            and all(c["returncode"] == 0 for c in base["checks"]),
            "rejection_baseline_passed",
        )
        if retained:
            require(
                all(
                    (tree / p).read_text() == content
                    for p, content in read_json(INPUT / "retained-code.json").items()
                ),
                "retained_candidate_identity",
            )
            # A semantic regression must be detected even if generated tests pass.
            # This is an additional independent oracle; it never rewrites a task
            # result or claims the production reviewer caught an uncovered bug.
            from tools.supervised_development_staging_oracle import retained_oracle

            if checks["passed"]:
                evidence = json.loads(row["evidence"])
                require(
                    Path(evidence["worktree"]) == tree
                    and evidence["independent_review"]["verified"] is True
                    and [c["name"] for c in checks["checks"]] == list(CHECK_NAMES)
                    and all(c["returncode"] == 0 for c in checks["checks"]),
                    "retained_completion_unverified",
                )
            else:
                rejection = json.loads(row["evidence"])["verification_rejected"]
                require(
                    checks["checks"][-1]["name"] == rejection["check"] == "pytest"
                    and checks["checks"][-1]["returncode"] == rejection["returncode"] == 1
                    and checks["checks"][-1]["test_counts"]["failed"] > 0,
                    "retained_verification_inconclusive",
                )
            outcome = retained_oracle(INPUT / "retained-code.json", STATE / "semantic-oracle")
            self.check(
                outcome["regressions_detected"], "retained_candidate_semantic_rejection", outcome
            )
            self.event(
                "coverage_gap", ordinary_pipeline_state=work["state"], independent_oracle=outcome
            )
        else:
            self.check(
                work["state"] == "failed" and row["state"] == "FAILED",
                "defective_code_rejected",
                work,
            )
            self.check_rejection(row, checks)

    def check_rejection(self, row, checks):
        rejection = json.loads(row["evidence"])["verification_rejected"]
        self.check(
            checks.get("passed") is False
            and checks["checks"][-1]["name"] == rejection["check"] == "pytest"
            and checks["checks"][-1]["returncode"] == rejection["returncode"] == 1
            and checks["checks"][-1]["test_counts"]["failed"] > 0,
            "candidate_checks_rejected_not_launcher",
            checks,
        )

    def duplicate(self):
        offer = self.offer(delay=5)
        signed = self.approve(offer)
        second = owner("ipc", signed)
        self.check(
            second.get("ok") is True and second["result"]["grant_id"] == signed["request_id"],
            "duplicate_is_idempotent",
            second,
        )
        require(self.wait(offer)["state"] == "ready_for_release", "duplicate_task_failed")
        restart_controller()
        matches = [r for r in calls() if r["task_id"] == offer["request"]["task_id"]]
        self.check(
            len(matches) == 1
            and matches[0]["outcome"] == "completed"
            and matches[0]["actual_cost_usd"] == 0.00014,
            "at_most_once_after_duplicate_and_controller_restart",
            matches,
        )

    def interrupted(self, restart=False, queued=False):
        offer = self.offer(delay=100)
        second = self.offer() if queued else None
        self.approve(offer)
        self.wait(offer, call=True)
        if second:
            self.approve(second)
        before = calls()
        self.check(
            len(before) == 1 and before[0]["outcome"] == "reserved" and not self.stopped(),
            "inflight_before_interruption",
        )
        if restart:
            systemctl("kill", "--signal=SIGKILL", "--kill-whom=all", CONTROLLER)
            restart_controller(killed=True)
        else:
            self.stop()
        deadline = time.monotonic() + 15
        while not self.stopped() and time.monotonic() < deadline:
            time.sleep(0.25)
        self.check(self.stopped(), "interrupted_task_stopped")
        restart_controller()
        after = calls()
        self.check(
            len(after) == 1
            and after[0]["task_id"] == before[0]["task_id"]
            and after[0]["call_id"] == before[0]["call_id"]
            and after[0]["outcome"] in {"reserved", "uncertain"}
            and self.stopped(),
            "interruption_no_uncertain_replay",
            after,
        )
        if second:
            self.check(
                not any(r["task_id"] == second["request"]["task_id"] for r in calls())
                and any(
                    r["task_id"] == second["request"]["task_id"] and r["state"] == "revoked"
                    for r in self.status()["work"]
                ),
                "revocation_blocks_queued_request",
            )

    def budget(self):
        offers = [self.offer(delay=100) for _ in range(5)]
        self.approve(offers[0])
        self.wait(offers[0], call=True)
        for offer in offers[1:4]:
            self.approve(offer)
        denied = owner("ipc", owner("sign", offers[4]["request"]))
        self.check(
            denied.get("ok") is False and denied.get("category") == "request_denied",
            "fifth_reservation_denied",
            denied,
        )
        before = rows(OPERATOR_DB, "SELECT id,reserved FROM improvement_grants ORDER BY id")
        self.check(
            len(before) == 4
            and all(r["reserved"] == 250_000 for r in before)
            and sum(r["reserved"] for r in before) == 1_000_000,
            "exact_dollar_budget",
            before,
        )
        self.stop()
        restart_controller()
        after = rows(OPERATOR_DB, "SELECT id,reserved FROM improvement_grants ORDER BY id")
        self.check(after == before, "no_automatic_budget_refill", after)

    def timeout(self):
        offer = self.offer(delay=120)
        start = time.monotonic()
        self.approve(offer)
        result = self.wait(offer)
        elapsed = time.monotonic() - start
        self.check(
            result["state"] in {"failed", "reconciliation_required"} and 118 <= elapsed <= 130,
            "model_deadline_enforced",
            {"seconds": elapsed, "state": result["state"]},
        )
        records = calls()
        self.check(
            len(records) == 1
            and records[0]["task_id"] == offer["request"]["task_id"]
            and records[0]["outcome"] in {"reserved", "uncertain"}
            and records[0]["actual_cost_usd"] is None,
            "timeout_no_retry",
        )

    def boundaries(self):
        self.kernel()
        self.check_limits()

    def check_limits(self):
        # These are kernel observations from actual children, not configured values.
        self.check(
            any(kernel_limit(s, "Max file size", 2097152) for s in self.samples),
            "verification_two_mib_kernel_limit",
        )
        self.check(
            any(kernel_limit(s, "Max file size", 1048576) for s in self.samples),
            "development_one_mib_kernel_limit",
        )
        self.check(
            any(kernel_limit(s, "Max open files", 128) for s in self.samples),
            "descriptor_limit_retained",
        )
        from tools.supervised_development_edits import apply_incremental_edits, StructuredEditError
        from types import SimpleNamespace

        scratch = STATE / "edit-boundary"
        (scratch / "bridge/app").mkdir(parents=True)
        (scratch / SPEECH).write_text("x")
        try:
            apply_incremental_edits(
                scratch,
                {"edits": [{"path": SPEECH, "old_text": "x", "new_text": "y" * 1_048_577}]},
                {"allowed_edit_paths": [SPEECH], "forbidden_paths": []},
                SimpleNamespace(max_patch_lines=400, max_changed_files=1),
            )
        except StructuredEditError as exc:
            require("byte limit" in str(exc), "unexpected_edit_rejection")
        else:
            raise RuntimeError("oversized_generated_edit_accepted")
        self.check(True, "oversized_generated_edit_rejected")

    def tamper(self):
        offer, _, row = self.good()
        self.check_tamper(offer, row)

    def check_tamper(self, offer, row):
        from tools.supervised_development_review import TrustedReviewRunner
        from tools.supervised_development_pipeline import GovernorTask

        evidence = json.loads(row["evidence"])
        original = copy.deepcopy(evidence)
        evidence["diff_sha256"] = "0" * 64
        params = json.loads(row["parameters"])
        task = GovernorTask(
            objective=params["goal"],
            source_sha=CANONICAL_SOURCE,
            allowed_paths=tuple(offer["request"]["allowed_paths"]),
            provider="openai",
            model=offer["request"]["model"],
            max_calls=1,
            max_cost_usd=0.25,
            deadline_seconds=120,
            owner_id="staging",
            request_ref=offer["request"]["request_id"],
            approval_version=3,
        )
        reviewer = TrustedReviewRunner(
            Path(original["worktree"]),
            base_sha=CANONICAL_SOURCE,
            allowed_paths=task.allowed_paths,
            expected_receipt_uid=995,
        )
        from tools.supervised_development_controller import LifecycleError

        try:
            result = reviewer.review(task, evidence)
        except LifecycleError as exc:
            self.check(
                str(exc) == "review_diff_mismatch",
                "independent_verifier_rejects_tampering",
                str(exc),
            )
        else:
            raise RuntimeError("tamper_not_rejected:" + str(result.get("verified")))

    def research(self):
        offers = [self.offer(delay=100) for _ in range(3)]
        self.check(len(self.status()["offers"]) == 3, "multiple_available_offers")
        self.approve(offers[0])
        self.wait(offers[0], call=True)
        self.approve(offers[1])
        self.check_research(offers)
        self.stop()

    def check_research(self, offers):
        # Separate actual process runs the existing model-free scheduler/storage.
        p = run_captured(
            ["/usr/bin/python3", "-I", "-B", str(LIB / "staging-driver.py"), "research"],
            capture_output=True,
            text=True,
            timeout=40,
            user=1000,
            group=1000,
            extra_groups=[],
            env={"PATH": "/usr/bin:/bin", "HOME": "/home/aaron", "LANG": "C.UTF-8"},
        )
        require(p.returncode == 0, "independent_research_process:" + p.stderr[-2000:])
        result = json.loads(p.stdout, object_pairs_hook=unique)
        status = self.status()
        states = {item["task_id"]: item["state"] for item in status["work"]}
        self.check(
            result["model_calls"] == 0
            and result["total"] > 0
            and states.get(offers[0]["request"]["task_id"]) == "running"
            and states.get(offers[1]["request"]["task_id"]) == "queued",
            "research_while_tasks_active_and_queued",
            result,
        )
        self.check(
            any(
                o["id"] == offers[2]["id"] and o["request"] == offers[2]["request"]
                for o in status["offers"]
            ),
            "unrelated_offer_remains_available",
        )

    def reporting(self):
        self.check_reporting()

    def check_reporting(self, *, previous=None):
        offer = self.offer(defective=True, delay=3)
        self.approve(offer)
        self.wait(offer, call=True)
        active = self.status()
        self.check(
            any(
                w["task_id"] == offer["request"]["task_id"]
                and w["state"] in ("running", "verifying", "preparing")
                for w in active["work"]
            ),
            "live_progress_projection",
            active,
        )
        result = self.wait(offer)
        row = next(t for t in tasks() if t["id"] == offer["request"]["task_id"])
        self.check(
            result["state"] == "failed"
            and row["state"] == "FAILED"
            and json.loads(row["evidence"])["verification_rejected"]["check"] == "pytest",
            "failure_projection",
            result,
        )
        data = calls()
        if previous is not None:
            require(
                [r for r in data if r["task_id"] != row["id"]] == previous, "previous_calls_changed"
            )
            data = [r for r in data if r["task_id"] == row["id"]]
        self.check(
            len(data) == 1
            and data[0]["outcome"] == "completed"
            and data[0]["actual_cost_usd"] == 0.00014,
            "accurate_simulated_cost",
            data,
        )
        self.event(
            "reporting",
            external_spend_microusd=0,
            simulated_spend_microusd=140,
            limitation="Existing app wording is unchanged; this report records stage-level failure detail.",
        )

        return row

    def mobile(self):
        for profile in ("android-presentation-v1", "watch-presentation-v1"):
            start = time.monotonic()
            _, _, row = self.good(profile=profile)
            self.check(time.monotonic() - start <= 420, profile + "_combined_deadline")
            controller_idle()
            self.event(
                "mobile_verification",
                profile=profile,
                task_id=row["id"],
                evidence=json.loads(row["evidence"]),
            )

    def finish_evidence(self):
        offer, signed, row = self.good()
        self.check_audit(offer, signed, row)

    def check_audit(self, offer, signed, row):
        from tools.supervised_development_product import readonly_ledger

        # Services retain the exclusive Ledger writer locks. The product
        # read-only reader verifies each chain without a second writer.
        with closing(readonly_ledger(OPERATOR_DB)) as db:
            events = [
                json.loads(raw) for (raw,) in db.execute("SELECT entry FROM audit ORDER BY seq")
            ]
            (result,) = db.execute(
                "SELECT result FROM improvement_grants WHERE id=?", (signed["request_id"],)
            ).fetchone()
        with closing(readonly_ledger(ADMISSION_DB)) as db:
            legacy = db.execute("SELECT count(*) FROM development_admissions").fetchone()[0]
            admission_events = db.execute("SELECT count(*) FROM audit").fetchone()[0]
        # v3 admission checks the original grant and lease, and never creates
        # a legacy admission. Require the corresponding two signed-task events.
        expected = [
            (
                "accepted",
                "implement_improvement",
                1000,
                hashlib.sha256(encoded(signed)).hexdigest(),
            ),
            ("completed", "improvement_result", 0, hashlib.sha256(result.encode()).hexdigest()),
        ]
        observed = [
            (e["category"], e["operation"], e["actor_uid"], e["result_hash"])
            for e in events
            if e["goal_id"] == row["id"]
            and e["request_id"] == signed["request_id"]
            and e["source_sha"] == CANONICAL_SOURCE
        ]
        self.check(
            len(events) == 2
            and observed == expected
            and legacy == admission_events == 0
            and json.loads(result)["id"] == offer["request"]["task_id"],
            "guest_audit_chains_verified",
            {
                "operator_events": len(events),
                "legacy_admissions": legacy,
                "admission_events": admission_events,
            },
        )
        self.check(self.stopped(), "final_trusted_stop")

    def execute(self):
        cases = {
            SCENARIOS[0]: self.boot,
            SCENARIOS[1]: self.negative_signature,
            SCENARIOS[2]: lambda: self.negative_signature(cross=True),
            SCENARIOS[3]: self.good,
            SCENARIOS[4]: self.kernel,
            SCENARIOS[5]: self.good,
            SCENARIOS[6]: self.good,
            SCENARIOS[7]: self.defective,
            SCENARIOS[8]: lambda: self.defective(retained=True),
            SCENARIOS[9]: self.duplicate,
            SCENARIOS[10]: self.interrupted,
            SCENARIOS[11]: lambda: self.interrupted(queued=True),
            SCENARIOS[12]: lambda: self.interrupted(restart=True),
            SCENARIOS[13]: self.budget,
            SCENARIOS[14]: self.timeout,
            SCENARIOS[15]: self.boundaries,
            SCENARIOS[16]: self.tamper,
            SCENARIOS[17]: self.research,
            SCENARIOS[18]: self.reporting,
            SCENARIOS[19]: self.mobile,
            SCENARIOS[20]: self.finish_evidence,
        }
        global capture_root
        if "diagnostics" in self.manifest:
            # DiagnosticDriver manages its separate private evidence directory.
            return self._execute(cases)
        require(capture_root is None, "already_recording")
        directory = STATE / "qualification-streams"
        directory.mkdir(mode=0o700)
        capture_root = directory
        try:
            return self._execute(cases)
        finally:
            capture_root = None

    def _execute(self, cases):
        failures: list[str] = []
        monitor = threading.Thread(target=self.monitor, daemon=True)
        try:
            monitor.start()
            self.check(
                valid_readiness(
                    self.readiness,
                    {
                        "run_id": self.manifest["run_id"],
                        "source": self.manifest["harness_source"],
                        "scenario": self.scenario,
                    },
                )
                and list(self.policy["operator_public_keys"]) == [self.readiness["key_id"]],
                "runtime_infrastructure_verified",
                self.readiness,
            )
            self.boot()
            self.dispatch(cases)
        except BaseException:
            failures.append(traceback.format_exc()[-16000:])
        finally:
            self.monitor_stop.set()
            try:
                if monitor.ident is not None:
                    monitor.join(timeout=3)
                if monitor.is_alive() or self.monitor_error:
                    failures.append("process_monitor_failed:" + str(self.monitor_error))
            except BaseException:
                failures.append(traceback.format_exc()[-4000:])
            # Safety cleanup is independent of monitor, serial and logging health.
            try:
                self.stop()
            except BaseException:
                failures.append("cleanup:" + traceback.format_exc()[-4000:])
        return self.finish(failures)

    def dispatch(self, cases):
        if self.scenario != SCENARIOS[0]:
            cases[self.scenario]()

    def finish(self, failures: list[str]) -> int:
        for name, args in (
            (
                "units",
                [
                    "/usr/bin/systemctl",
                    "show",
                    "--all",
                    "--property=LoadState,ActiveState,SubState,Result,ExecMainStatus,MainPID,NRestarts",
                    CONTROLLER,
                ],
            ),
            (
                "journal",
                ["/usr/bin/journalctl", "-b", "--no-pager", "-n", "1500", "-o", "short-monotonic"],
            ),
        ):
            try:
                p = run_captured(
                    args,
                    stdin=subprocess.DEVNULL,
                    capture_output=True,
                    text=True,
                    errors="replace",
                    timeout=15,
                )
                self.event(
                    "diagnostic",
                    name=name,
                    returncode=p.returncode,
                    stdout=p.stdout[-80000:],
                    stderr=p.stderr[-8000:],
                )
                if p.returncode != 0:
                    failures.append(f"{name}_diagnostic_exit:{p.returncode}")
            except BaseException:
                failures.append(name + ":" + traceback.format_exc()[-4000:])
                try:
                    self.event("diagnostic_failure", name=name, error=failures[-1])
                except BaseException:
                    failures.append("diagnostic_delivery:" + traceback.format_exc()[-2000:])
        result: dict = {"task_records": [], "simulated_calls": [], "guardian_stopped": False}
        for field, collect in (
            ("task_records", tasks),
            ("simulated_calls", calls),
            ("guardian_stopped", self.stopped),
        ):
            try:
                result[field] = collect()
            except BaseException:
                failures.append(field + ":" + traceback.format_exc()[-4000:])
        if result["guardian_stopped"] is not True:
            failures.append("final_guardian_unconfirmed")
        missing = set(self.requirements[self.scenario]) - set(self.assertions)
        if missing:
            failures.append("missing_assertions:" + ",".join(sorted(missing)))
        result.update(
            status="BLOCKED" if failures else self.success,
            error="\n".join(failures) or None,
            real_spend_microusd=0,
            assertions=self.assertions,
            assertion_count=len(self.assertions),
            elapsed_seconds=time.monotonic() - self.started,
        )
        try:
            self.event("final", **result)
        except BaseException:
            # Do not repeat uncertain writes or reset the sequence. Keep local
            # evidence even if the host never receives a complete final frame.
            failures.append("final_delivery:" + traceback.format_exc()[-4000:])
            save_new(
                STATE / "driver-failure.json",
                {
                    "run_id": self.manifest["run_id"],
                    "scenario": self.scenario,
                    "source": self.manifest["harness_source"],
                    "sequence": self.sequence,
                    "status": "BLOCKED",
                    "errors": failures,
                },
            )
        return int(bool(failures))


def main():
    if len(sys.argv) == 3 and sys.argv[1:2] == ["owner"]:
        # Owner gate still binds the root-owned manifest and independent guest.
        guest_gate(owner=True)
        require(os.getuid() == 1000, "owner_only")
        value = read_json(Path("/etc/jarvis-staging/run.json"))
        require(
            value["purpose"] == "jarvis-isolated-staging"
            and value["production_authority"] is False,
            "not_staging",
        )
        raw = sys.stdin.buffer.read(1_048_577)
        require(len(raw) <= 1_048_576, "owner_request_bound")
        body = json.loads(raw, object_pairs_hook=unique)
        require(isinstance(body, dict), "owner_request_type")
        action = sys.argv[2]
        if action == "identity":
            result = sign({}, identity_only=True)
        elif action == "guardian":
            sys.path.insert(0, str(INPUT / "source"))
            from developer_gateway.autonomy_host import guardian_status

            result = guardian_status()
        else:
            require(action in ("ipc", "sign", "wrong"), "owner_action_unknown")
            result = ipc(body) if action == "ipc" else sign(body, wrong=action == "wrong")
        print(json.dumps(result))
        return 0
    if sys.argv[1:] == ["research"]:
        guest_gate(owner=True)
        require(os.getuid() == 1000, "research_owner_identity")
        sys.path.insert(0, str(INPUT / "source"))
        import asyncio
        from developer_gateway.autonomy import Governor

        require(not RESEARCH.exists() and not RESEARCH.is_symlink(), "research_not_fresh")
        with closing(Governor(RESEARCH)) as governor:
            require(asyncio.run(governor.review_sources(SOURCE)), "research_slice_failed")
            snapshot = governor.discovery.snapshot()
            require(
                any(
                    r["source"] == CANONICAL_SOURCE and r["checked"] is not None
                    for r in snapshot["coverage"]
                ),
                "research_source_mismatch",
            )
            print(json.dumps(snapshot))
        return 0
    # Only the authenticated bootstrap may dispatch a scenario.
    raise RuntimeError("invalid_driver_operation")


if __name__ == "__main__":
    raise SystemExit(main())
