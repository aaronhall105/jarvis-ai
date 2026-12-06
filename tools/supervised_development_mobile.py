"""Offline, unsigned Android verification with a separately sealed tool bundle.

No download/install/signing path exists here. The production bundle is fixed and
root-owned; all candidate source is mounted read-only in the existing bubblewrap
isolation. Only ephemeral build/cache/output directories are writable.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
from pathlib import Path
import resource
import re
import signal
import stat
import subprocess
import tempfile
import time
import uuid
from typing import Any

from tools.supervised_development_controller import LifecycleError
from tools.supervised_development_profiles import CHECKS, MOBILE_PATHS, ANDROID

ROOT = Path("/opt/jarvis-supervised-mobile-v1")
RESOURCE_LIMITS = {"memory_bytes": 4 * 1024**3, "swap_bytes": 0, "cpu_percent": 400, "tasks": 512}


def qualified_resource_limits() -> dict[str, int]:
    """Read kernel cgroup limits; callers cannot supply a resource attestation."""
    try:
        group = next(
            line[3:]
            for line in Path("/proc/self/cgroup").read_text().splitlines()
            if line.startswith("0::")
        )
        root = Path("/sys/fs/cgroup")
        current = root / group.lstrip("/")
        if not current.resolve().is_relative_to(root):
            raise ValueError("invalid cgroup")
        memory: list[int] = []
        swap: list[int] = []
        tasks: list[int] = []
        cpu: list[int] = []
        for path in (current, *current.parents):
            if not path.is_relative_to(root):
                break
            for name, values in (
                ("memory.max", memory),
                ("memory.swap.max", swap),
                ("pids.max", tasks),
            ):
                file = path / name
                if file.exists() and (value := file.read_text().strip()) != "max":
                    values.append(int(value))
            file = path / "cpu.max"
            if file.exists():
                quota, period = file.read_text().split()
                if quota != "max":
                    cpu.append(int(quota) * 100 // int(period))
        actual = {
            "memory_bytes": min(memory),
            "swap_bytes": min(swap),
            "cpu_percent": min(cpu),
            "tasks": min(tasks),
        }
        if actual != RESOURCE_LIMITS:
            raise ValueError("unqualified resource envelope")
        return actual
    except (OSError, ValueError, StopIteration, ZeroDivisionError) as error:
        raise LifecycleError("mobile_resources_unqualified") from error


TASKS = [
    ":app:testDebugUnitTest",
    ":wear:testDebugUnitTest",
    ":wearprotocol:test",
    ":app:lintDebug",
    ":wear:lintDebug",
    ":app:assembleDebug",
    ":wear:assembleDebug",
]
UNSIGNED_INIT = "allprojects { afterEvaluate { p -> if (p.plugins.hasPlugin('com.android.application')) { p.android.buildTypes.all { signingConfig = null } } } }"

# Runs outside the candidate JVM. /proc is unavailable and the marker is not
# passed to Gradle. Command completion is distinct from worker/model claims.
BOOTSTRAP = r"""
import hashlib,json,os,pathlib,shutil,subprocess,sys,zipfile,xml.etree.ElementTree as E
bundle=pathlib.Path(sys.argv[1]); marker=sys.argv[2]; tasks=json.loads(sys.argv[3])
pathlib.Path('/tmp/home/.android').mkdir(parents=True, exist_ok=True)
def cache_file(source,destination):
    # Immutable artifacts stay on the sealed read-only mount. Only small Gradle
    # metadata is copied; copying all JARs into tmpfs needlessly consumes RAM.
    if pathlib.Path(source).suffix in ('.jar','.aar','.pom','.module'):
        os.symlink(source,destination)
        return destination
    return shutil.copy2(source,destination)
shutil.copytree(bundle/'cache', '/tmp/gradle-home', dirs_exist_ok=True,copy_function=cache_file)
for p in pathlib.Path('/tmp/gradle-home').rglob('*'):
    if not p.is_symlink(): p.chmod(p.stat().st_mode | (0o700 if p.is_dir() else 0o600))
pathlib.Path('/tmp/gradle-home').chmod(0o700)
pathlib.Path('/tmp/unsigned.gradle').write_text(sys.argv[4]+"\nallprojects { tasks.withType(org.gradle.api.tasks.testing.Test).configureEach { systemProperty 'robolectric.offline', 'true'; systemProperty 'robolectric.dependency.dir', "+json.dumps(str(bundle/'robolectric'))+" } }")
command=[str(bundle/'gradle/bin/gradle'),'--offline','--no-daemon','--console=plain',
         '--max-workers=4','--init-script','/tmp/unsigned.gradle',*tasks]
run=subprocess.run(command,cwd='/workspace/android/jarvis-voice-client',check=False)
counts={}
base=pathlib.Path('/workspace/android/jarvis-voice-client')
for module in ('app','wear','wearprotocol'):
    roots=[E.parse(p).getroot() for p in (base/module/'build/test-results').rglob('TEST-*.xml')]
    counts[module]={k:sum(int(r.get(k,'0')) for r in roots) for k in ('tests','failures','errors','skipped')}
lint={}
for module in ('app','wear'):
    p=base/module/'build/reports/lint-results-debug.xml'
    lint[module]=p.exists() and not any(i.get('severity') in ('Error','Fatal') for i in E.parse(p).getroot().findall('issue'))
unsigned={}
for module in ('app','wear'):
    apks=list((base/module/'build/outputs/apk/debug').glob('*-unsigned.apk'))
    unsigned[module]=len(apks)==1 and zipfile.is_zipfile(apks[0])
    if unsigned[module]:
        with zipfile.ZipFile(apks[0]) as archive:
            unsigned[module]=archive.testzip() is None and 'AndroidManifest.xml' in archive.namelist() and not any(n.upper().startswith('META-INF/') and n.upper().endswith(('.RSA','.DSA','.EC','.SF')) for n in archive.namelist())
        unsigned[module]=unsigned[module] and b'APK Sig Block 42' not in apks[0].read_bytes()
        badging=subprocess.run([str(bundle/'sdk/build-tools/36.0.0/aapt2'),'dump','badging',str(apks[0])],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        unsigned[module]=unsigned[module] and badging.returncode==0
    if unsigned[module]:
        result=subprocess.run([str(bundle/'sdk/build-tools/36.0.0/apksigner'),'verify',str(apks[0])],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        unsigned[module]=result.returncode!=0
print(marker+json.dumps({'returncode':run.returncode,'counts':counts,'lint':lint,'unsigned':unsigned},sort_keys=True),flush=True)
"""


class SealedMobileVerifier:
    def __init__(self, root: Path = ROOT, *, owner_uid: int = 0, check_parents: bool = True):
        # Alternative paths/UIDs are only constructor injection for isolated tests.
        # Production factories always use the fixed defaults; no IPC accepts them.
        self.root, self.owner_uid, self.check_parents = root, owner_uid, check_parents
        self.last_output = ""  # Local verifier diagnostics; never an approval or provider input.

    def preflight(self, source_sha: str | None = None, deadline_seconds: int = 120) -> str:
        if self.check_parents:
            qualified_resource_limits()
        return self._inspect(source_sha, deadline_seconds, qualification=True)

    def inventory(self) -> str:
        """Validate sealed tools only, for offline qualification; never execution readiness."""
        return self._inspect(None, 300, qualification=False)

    def _inspect(self, source_sha, deadline_seconds, *, qualification: bool) -> str:
        try:
            paths = [self.root, *self.root.parents] if self.check_parents else [self.root]
            for path in paths:
                metadata = path.lstat()
                if (
                    stat.S_ISLNK(metadata.st_mode)
                    or metadata.st_uid != self.owner_uid
                    or metadata.st_mode & 0o022
                ):
                    raise LifecycleError("mobile_environment_untrusted")
            manifest_path = self.root / "environment.json"
            manifest_meta = manifest_path.lstat()
            if (
                not stat.S_ISREG(manifest_meta.st_mode)
                or manifest_meta.st_uid != self.owner_uid
                or manifest_meta.st_mode & 0o222
                or manifest_meta.st_nlink != 1
            ):
                raise LifecycleError("mobile_environment_untrusted")
            raw = manifest_path.read_bytes()
            manifest = json.loads(raw)
            if set(manifest) != {"version", "files", "qualification"} or manifest["version"] != 3:
                raise LifecycleError("mobile_environment_unqualified")
            proof = manifest["qualification"]
            if qualification and (
                not isinstance(proof, dict)
                or set(proof)
                != {
                    "source_sha",
                    "checks",
                    "passed",
                    "duration_ms",
                    "review_sha256",
                    "profiles",
                    "resources",
                }
                or proof["passed"] is not True
                or not isinstance(proof["source_sha"], str)
                or not re.fullmatch(r"[0-9a-f]{40}", proof["source_sha"])
                or (source_sha is not None and proof["source_sha"] != source_sha)
                or proof["checks"] != list(CHECKS["android-presentation-v1"])
                or proof["profiles"] != sorted(MOBILE_PATHS)
                or proof["resources"] != RESOURCE_LIMITS
                or not re.fullmatch(r"[0-9a-f]{64}", str(proof["review_sha256"]))
                or type(proof["duration_ms"]) is not int
                or not 1 <= proof["duration_ms"] <= (min(300, deadline_seconds) - 30) * 1000
            ):
                raise LifecycleError("mobile_environment_unqualified")
            actual: dict[str, Any] = {}
            for path in sorted(self.root.rglob("*")):
                if path == manifest_path:
                    continue
                metadata = path.lstat()
                if metadata.st_uid != self.owner_uid or (
                    not path.is_symlink() and metadata.st_mode & 0o222
                ):
                    raise LifecycleError("mobile_environment_unsealed")
                relative = path.relative_to(self.root).as_posix()
                if path.is_symlink():
                    if not path.resolve(strict=True).is_relative_to(self.root):
                        raise LifecycleError("mobile_environment_link_escape")
                    actual[relative] = {"link": os.readlink(path)}
                elif path.is_file() and metadata.st_nlink == 1:
                    if path.suffix.lower() in {
                        ".jks",
                        ".keystore",
                        ".p12",
                        ".key",
                    } or path.name in {
                        ".env",
                        "gradle.properties",
                        "init.gradle",
                        "init.gradle.kts",
                    }:
                        raise LifecycleError("mobile_environment_private_configuration")
                    with path.open("rb") as stream:
                        actual[relative] = hashlib.file_digest(stream, "sha256").hexdigest()
                elif not path.is_dir():
                    raise LifecycleError("mobile_environment_object")
            if actual != manifest["files"]:
                raise LifecycleError("mobile_environment_drift")
            for required in (
                "gradle/bin/gradle",
                "jdk/bin/java",
                "sdk/build-tools/36.0.0/apksigner",
                "sdk/build-tools/36.0.0/aapt2",
            ):
                if not (self.root / required).is_file():
                    raise LifecycleError("mobile_environment_incomplete")
            for required in ("cache", "assets", "jniLibs", "libs", "robolectric"):
                if not (self.root / required).is_dir():
                    raise LifecycleError("mobile_environment_incomplete")
            return hashlib.sha256(
                json.dumps(manifest["files"], sort_keys=True, separators=(",", ":")).encode()
            ).hexdigest()
        except (OSError, ValueError, TypeError, KeyError) as exc:
            raise LifecycleError("mobile_environment_unavailable") from exc

    def command(self, workspace: Path, marker: str) -> list[str]:
        from tools.supervised_development_worker import BoundedDevelopmentWorker
        import sys

        base = BoundedDevelopmentWorker._sandbox_command(workspace, [])[:-1]
        project = "/workspace/" + ANDROID.rstrip("/")
        # Gradle 9 checks module directories are writable. Give it ephemeral
        # directory metadata while mounting every source/build-policy child read-only.
        base += ["--tmpfs", project]
        for child in sorted((workspace / ANDROID).iterdir()):
            if child.name in {".gradle", "build", "local.properties"}:
                continue
            destination = project + "/" + child.name
            if child.name in {"app", "wear", "wearprotocol"}:
                base += ["--dir", destination]
                for entry in sorted(child.iterdir()):
                    if entry.name != "build":
                        base += ["--ro-bind", str(entry), destination + "/" + entry.name]
            else:
                base += ["--ro-bind", str(child), destination]
        for source, destination in (
            ("assets", "app/src/main/assets"),
            ("jniLibs", "app/src/main/jniLibs"),
            ("libs", "app/libs"),
        ):
            (workspace / ANDROID / destination).mkdir(parents=True, exist_ok=True)
            base += ["--ro-bind", str(self.root / source), project + "/" + destination]
        base += [
            "--ro-bind",
            str(self.root),
            str(self.root),
            "--setenv",
            "JAVA_HOME",
            str(self.root / "jdk"),
            "--setenv",
            "LD_LIBRARY_PATH",
            str(self.root / "jdk/lib") + ":" + str(self.root / "jdk/lib/server"),
            "--setenv",
            "ANDROID_HOME",
            str(self.root / "sdk"),
            "--setenv",
            "ANDROID_SDK_ROOT",
            str(self.root / "sdk"),
            "--setenv",
            "GRADLE_USER_HOME",
            "/tmp/gradle-home",
            "--setenv",
            "ANDROID_USER_HOME",
            "/tmp/home/.android",
            "--setenv",
            "JAVA_TOOL_OPTIONS",
            "-Duser.home=/tmp/home -XX:ActiveProcessorCount=4",
            "--setenv",
            "HOME",
            "/tmp/home",
            "--",
            sys.executable,
            "-I",
            "-B",
            "-c",
            BOOTSTRAP,
            str(self.root),
            marker,
            json.dumps(TASKS),
            UNSIGNED_INIT,
        ]
        return base

    def run(self, workspace: Path, task: Any, deadline: float) -> dict[str, Any]:
        if task.profile not in MOBILE_PATHS:
            raise LifecycleError("mobile_profile_invalid")
        # The protected baseline verifier needs historical Git objects, which
        # are deliberately hidden from candidate JVMs. Execute the exact trusted
        # verifier outside that sandbox, before any candidate code runs.
        import sys

        verifier = workspace / "tools/verify_product_baseline.py"
        trusted_verifier = Path(__file__).with_name("verify_product_baseline.py")
        if verifier.is_symlink() or verifier.read_bytes() != trusted_verifier.read_bytes():
            raise LifecycleError("mobile_baseline_verifier_changed")
        baseline = subprocess.run(
            [sys.executable, "-I", "-B", str(verifier), "--skip-ref"],
            cwd=workspace,
            env={"PATH": "/usr/bin:/bin"},
            capture_output=True,
            timeout=max(1, deadline - time.monotonic()),
            check=False,
        )
        if baseline.returncode:
            raise LifecycleError("mobile_product_baseline_failed")
        environment_digest = self.preflight(
            task.source_sha, getattr(task, "verification_seconds", 0) or task.deadline_seconds
        )
        marker = "jarvis-mobile-completion:" + uuid.uuid4().hex + ":"
        command = self.command(workspace, marker)
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise LifecycleError("deadline_expired")

        def limits():
            resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
            resource.setrlimit(resource.RLIMIT_FSIZE, (256 * 1024 * 1024, 256 * 1024 * 1024))
            resource.setrlimit(resource.RLIMIT_NOFILE, (4096, 4096))
            resource.setrlimit(resource.RLIMIT_NPROC, (512, 512))
            # Four JVM processors, with the signed wall-clock deadline still
            # enforced independently for the entire sandbox/process group.
            resource.setrlimit(
                resource.RLIMIT_CPU, (4 * math.ceil(remaining), 4 * math.ceil(remaining))
            )

        started = time.monotonic()
        with tempfile.TemporaryFile() as output:
            process = subprocess.Popen(
                command,
                stdin=subprocess.DEVNULL,
                stdout=output,
                stderr=subprocess.STDOUT,
                env={"PATH": "/usr/bin:/bin"},
                start_new_session=True,
                preexec_fn=limits,
            )
            failure = None
            try:
                process.wait(timeout=remaining)
            except BaseException as exc:
                failure = exc
                os.killpg(process.pid, signal.SIGKILL)
                process.wait()
            output.seek(0)
            raw = output.read(8 * 1024 * 1024).decode("utf-8", "replace")
        self.last_output = raw[-65536:]
        if failure is not None:
            raise LifecycleError("mobile_verification_interrupted") from failure
        reports = [line[len(marker) :] for line in raw.splitlines() if line.startswith(marker)]
        if process.returncode != 0 or len(reports) != 1:
            raise LifecycleError("mobile_verification_incomplete")
        result = json.loads(reports[0])
        checks: list[dict[str, Any]] = []
        passed = result["returncode"] == 0
        outcomes = {"product_baseline": True}
        for module, name in (
            ("app", "phone_tests"),
            ("wear", "watch_tests"),
            ("wearprotocol", "protocol_tests"),
        ):
            counts = result["counts"][module]
            outcomes[name] = (
                counts["tests"] > counts["skipped"]
                and counts["failures"] == 0
                and counts["errors"] == 0
            )
        outcomes.update(
            phone_lint=result["lint"]["app"],
            watch_lint=result["lint"]["wear"],
            unsigned_phone_build=result["unsigned"]["app"],
            unsigned_watch_build=result["unsigned"]["wear"],
        )
        passed = passed and all(outcomes.values())
        for name in CHECKS[task.profile][:-1]:
            checks.append(
                {
                    "name": name,
                    "command": ["sealed-mobile-verifier", name],
                    "returncode": 0 if outcomes[name] and result["returncode"] == 0 else 1,
                    "duration_ms": int((time.monotonic() - started) * 1000),
                    "output_sha256": hashlib.sha256(raw.encode()).hexdigest(),
                    "environment_sha256": environment_digest,
                }
            )
        for index, module in enumerate(("app", "wear", "wearprotocol")):
            counts = result["counts"][module]
            checks[index]["test_counts"] = {
                "executed": counts["tests"] - counts["skipped"],
                "collected": counts["tests"],
                "failed": counts["failures"] + counts["errors"],
                "skipped": counts["skipped"],
            }
        return {"passed": bool(passed), "checks": checks}
