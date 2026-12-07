"""Root system-manager socket-activated Guardian status. No mutation dispatch.

Run installed with python -I in the system manager's user/PID namespaces. The
existing Guardian module is loaded from its fixed protected installation, never
from the checkout, user environment, or Developer sandbox.
"""

from __future__ import annotations

import importlib.util
import fcntl
import json
import os
import socket
import stat
import struct
import time
import uuid
from pathlib import Path

SOCKET = "/run/jarvis-autonomy-status/status.sock"
GUARDIAN = Path("/usr/local/libexec/jarvis-autonomy/guardian.py")
MAGIC = b"JGS1"
NONCE_BYTES = 32
MAX_REPLY = 256
TIMEOUT = 2.0
NS_GET_NSTYPE = 0xB703  # Linux nsfs.h: _IO(0xb7, 0x3)
CLONE_NEWUSER = 0x10000000
UNKNOWN = {"state": "UNKNOWN", "trusted": False, "generation": None}


def same_host_namespace(fd: int) -> bool:
    """Consume systemd's read-only namespace anchor, not a PID1 procfs link.

    NS_GET_NSTYPE verifies an actual user-namespace descriptor. Matching both
    device and inode rejects even privileged identity-mapped child namespaces.
    The service manager opens this before dropping the service's capabilities.
    """
    with os.fdopen(fd, "rb"):
        anchor = os.fstat(fd)
        current = os.stat("/proc/self/ns/user")
        return fcntl.ioctl(fd, NS_GET_NSTYPE) == CLONE_NEWUSER and (
            anchor.st_dev,
            anchor.st_ino,
        ) == (
            current.st_dev,
            current.st_ino,
        )


def protected(path: Path, *, directory: bool = False) -> None:
    info = path.lstat()
    kind = stat.S_ISDIR if directory else stat.S_ISREG
    if (
        info.st_uid != 0
        or info.st_mode & 0o022
        or not kind(info.st_mode)
        or (not directory and info.st_nlink != 1)
    ):
        raise ValueError("Untrusted status installation")


def load_guardian():
    protected(GUARDIAN)
    for parent in GUARDIAN.parents:
        protected(parent, directory=True)
    spec = importlib.util.spec_from_file_location("installed_guardian", GUARDIAN)
    if spec is None or spec.loader is None:
        raise ValueError("Guardian unavailable")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.Guardian()


def valid_status_shape(value: dict) -> bool:
    """Accept only known Guardian output; keep the public wire schema unchanged."""
    base = {"state", "trusted", "generation"}
    optional = {"previous_generation", "revocation_epoch", "task_lease"}
    if not base.issubset(value) or set(value) - base - optional:
        return False
    if value["state"] not in {"ACTIVE", "STOPPED"} or value["trusted"] is not True:
        return False
    for field in ("generation", "previous_generation", "revocation_epoch"):
        if field in value and (
            not isinstance(value[field], str) or str(uuid.UUID(value[field])) != value[field]
        ):
            return False
    if "previous_generation" in value and value["state"] != "ACTIVE":
        return False
    if "task_lease" in value:
        lease = value["task_lease"]
        if (
            value["state"] != "ACTIVE"
            or "revocation_epoch" not in value
            or not isinstance(lease, dict)
            or set(lease) != {"task_id", "grant_sha256", "expires_at"}
            or not isinstance(lease["task_id"], str)
            or str(uuid.UUID(lease["task_id"])) != lease["task_id"]
            or not isinstance(lease["grant_sha256"], str)
            or len(lease["grant_sha256"]) != 64
            or any(c not in "0123456789abcdef" for c in lease["grant_sha256"])
            or type(lease["expires_at"]) is not int
            or lease["expires_at"] <= time.time()
        ):
            return False
    return True


def status(controller, actor: int) -> dict:
    """Each request revalidates full Guardian trust, never caches a generation."""
    try:
        first = controller.status()
        if first.get("trusted") is not True or actor != controller.policy()["operator_uid"]:
            return dict(UNKNOWN)
        # Detect a concurrent transition or installation tampering during validation.
        second = controller.status()
        if first != second or not valid_status_shape(second):
            return dict(UNKNOWN)
        return {key: second[key] for key in ("state", "trusted", "generation")}
    except Exception:
        return dict(UNKNOWN)


def handle(connection: socket.socket, controller) -> None:
    """A fixed challenge, not an action/argv/path protocol. Exactly one response."""
    deadline = time.monotonic() + TIMEOUT

    def receive(size):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError()
        connection.settimeout(remaining)
        return connection.recv(size)

    try:
        _, uid, _ = struct.unpack(
            "3i", connection.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12)
        )
        request = bytearray()
        while len(request) < len(MAGIC) + NONCE_BYTES:
            chunk = receive(len(MAGIC) + NONCE_BYTES - len(request))
            if not chunk:
                return
            request.extend(chunk)
        if request[:4] != MAGIC or receive(1):
            return
        body = json.dumps(status(controller, uid), separators=(",", ":")).encode()
        if len(body) > MAX_REPLY or time.monotonic() >= deadline:
            return
        connection.settimeout(max(0.001, deadline - time.monotonic()))
        connection.sendall(bytes(request) + body)
    except Exception:
        # No request, exception text, state contents or credential enters logs.
        return


def main() -> int:
    if os.geteuid() != 0:
        return 1
    try:
        # Do not dereference PID1 nsfs links: ptrace access is denied to root
        # with our deliberately empty capability set. Require the kernel's full
        # identity maps instead; root-like IDs in a remapped namespace fail closed.
        # Full maps alone do not exclude a privileged identity-mapped child, so
        # additionally require the system-manager namespace anchor below.
        if any(
            Path(f"/proc/self/{kind}_map").read_text().split() != ["0", "0", "4294967295"]
            for kind in ("uid", "gid")
        ):
            return 1
        if os.environ.get("LISTEN_PID") != str(os.getpid()) or os.environ.get("LISTEN_FDS") != "2":
            return 1
        names = os.environ.get("LISTEN_FDNAMES", "").split(":")
        if len(names) != 2 or set(names) != {"guardian-status", "guardian-host-userns"}:
            return 1
        if not same_host_namespace(3 + names.index("guardian-host-userns")):
            return 1
        controller = load_guardian()
        with socket.socket(fileno=3 + names.index("guardian-status")) as listener:
            if (
                listener.family != socket.AF_UNIX
                or listener.type != socket.SOCK_STREAM
                or listener.getsockname() != SOCKET
                or not listener.getsockopt(socket.SOL_SOCKET, socket.SO_ACCEPTCONN)
            ):
                return 1
            while True:
                connection, _ = listener.accept()
                with connection:
                    handle(connection, controller)
    except Exception:
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
