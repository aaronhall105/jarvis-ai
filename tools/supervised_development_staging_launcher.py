"""Pinned staging template. The packaged copy accepts exactly one operation."""

import hashlib
import io
import json
import time
import uuid
import os
from pathlib import Path
import stat
import subprocess
import sys
import tarfile
import tempfile

BUNDLE = Path("@BUNDLE@")
MANIFEST = "@MANIFEST@"
ARCHIVE = "@ARCHIVE@"
SIZE = int("@SIZE@") if "@SIZE@".isdigit() else 0


def main():
    args = sys.argv[1:]
    if args != ["@OPERATION@"] or not SIZE:
        raise RuntimeError("unsupported_arguments")
    if not (
        os.geteuid() == 0
        and os.environ.get("SUDO_UID") == "1000"
        and os.environ.get("SUDO_USER") == "aaron"
    ):
        raise RuntimeError("owner_administrator_authentication_required")
    start = time.clock_gettime_ns(time.CLOCK_BOOTTIME)
    fd = os.open(BUNDLE / "harness-source.tar", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as handle:
        info = os.fstat(handle.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size != SIZE:
            raise RuntimeError("unsafe_harness_archive")
        data = handle.read(SIZE + 1)
    if len(data) != SIZE or hashlib.sha256(data).hexdigest() != ARCHIVE:
        raise RuntimeError("reviewed_harness_changed")
    # The approved archive is authenticated before parsing. A private root-owned
    # temporary directory prevents replacing imported code during privileged use.
    with tempfile.TemporaryDirectory(prefix="jarvis-reviewed-staging-") as tmp:
        with tarfile.open(fileobj=io.BytesIO(data)) as archive:
            for item in archive.getmembers():
                path = Path(item.name)
                if path.is_absolute() or ".." in path.parts or not (item.isfile() or item.isdir()):
                    raise RuntimeError("unsafe_reviewed_archive_member")
            archive.extractall(tmp, filter="data")
        env = {"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "LANG": "C.UTF-8", "HOME": "/nonexistent"}
        env.update(SUDO_USER="aaron", SUDO_UID="1000")
        if "@SUCCESS@" == "DIAGNOSTIC_COMPLETE":
            env["JARVIS_DIAGNOSTIC_START_NS"] = str(start)
        command = [
            "/usr/bin/python3",
            "-I",
            "-B",
            "-c",
            "import sys; sys.path.insert(0, sys.argv.pop(1)); from tools.supervised_development_staging_host import main; main()",
            tmp,
            "--bundle",
            str(BUNDLE),
            "--approved-manifest-sha256",
            MANIFEST,
            *args,
        ]
        # Capture even protected preflight errors that occur before the installer
        # creates its transaction. Never overwrite earlier evidence or launchers.
        evidence = Path("/var/lib/jarvis-staging-evidence")
        for parent in (evidence, *evidence.parents):
            metadata = parent.lstat()
            if parent.is_symlink() or metadata.st_uid != 0 or metadata.st_mode & 0o022:
                raise RuntimeError("untrusted_staging_evidence_directory")
        log = evidence / ("@LABEL@-launch-" + uuid.uuid4().hex + ".log")
        fd = os.open(log, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        print("Running isolated @LABEL@ only. Please leave this terminal open.", flush=True)
        with os.fdopen(fd, "wb") as output:
            try:
                result = subprocess.run(
                    command,
                    env=env,
                    stdin=subprocess.DEVNULL,
                    stdout=output,
                    stderr=subprocess.STDOUT,
                    check=False,
                )
            finally:
                output.flush()
                os.fsync(output.fileno())
                os.fchown(output.fileno(), 0, 1000)
                os.fchmod(output.fileno(), 0o640)
        raw = log.read_bytes() if log.stat().st_size <= 4 * 1024**2 else b""
        try:
            if len(raw) > 4 * 1024**2:
                raise ValueError("oversized_launcher_output")
            summary = json.loads(raw)
            status = (
                "@SUCCESS@"
                if result.returncode == 0 and summary.get("status") == "@SUCCESS@"
                else "BLOCKED"
            )
            report = summary.get("report", str(log))
        except (ValueError, UnicodeError):
            status, report = "BLOCKED", str(log)
        print("@RESULT@=" + status)
        print("Detailed report: " + report)
        print("Launcher evidence: " + str(log))
        return 0 if status == "@SUCCESS@" else 1


if __name__ == "__main__":
    raise SystemExit(main())
