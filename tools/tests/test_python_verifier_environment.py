"""Real sandbox regressions; no provider, production journal or approvals."""

from pathlib import Path
import subprocess
import sys
import time

import pytest

from tools.supervised_development_worker import BoundedDevelopmentWorker, PYTEST_BOOTSTRAP


def run_suite(tmp_path, body, *, verification=False):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / ".git").mkdir()
    (workspace / ".git/HEAD").write_text("private original HEAD must stay hidden\n")
    (workspace / ".git/config").write_text("private original credentials must stay hidden\n")
    (workspace / ".gitignore").write_text("private-data/\n")
    (workspace / "test_probe.py").write_text(body)
    worker = BoundedDevelopmentWorker(workspace, worktree_root=tmp_path)
    result = worker._sandbox_run(
        workspace,
        [
            sys.executable,
            "-I",
            "-c",
            PYTEST_BOOTSTRAP,
            "RESULT:",
            "-p",
            "no:cacheprovider",
            "test_probe.py",
        ],
        time.monotonic() + 30,
        verification=verification,
    )
    assert (workspace / ".git/HEAD").read_text() == "private original HEAD must stay hidden\n"
    assert not (workspace / "forbidden").exists()
    return result


@pytest.mark.parametrize("verification,limit", [(False, 1048576), (True, 2097152)])
def test_file_allowance_is_verification_only_and_hard_bounded(tmp_path, verification, limit):
    code, output = run_suite(
        tmp_path,
        f"""
import errno, pathlib, resource
def test_hard_file_limit():
    assert resource.getrlimit(resource.RLIMIT_FSIZE) == ({limit}, {limit})
    assert resource.getrlimit(resource.RLIMIT_NOFILE) == (128, 128)
    assert resource.getrlimit(resource.RLIMIT_NPROC) == (512, 512)
    with open('/tmp/boundary', 'wb', buffering=0) as stream:
        stream.write(b'x' * {limit})
        try:
            stream.write(b'x')
        except OSError as error:
            assert error.errno == errno.EFBIG
        else:
            raise AssertionError('file limit bypassed')
    assert pathlib.Path('/tmp/boundary').stat().st_size == {limit}
    try:
        resource.setrlimit(resource.RLIMIT_FSIZE, ({limit + 1}, {limit + 1}))
    except (ValueError, PermissionError):
        pass
    else:
        raise AssertionError('hard limit raised')
""",
        verification=verification,
    )
    assert code == 0, output


def test_mandatory_verification_dispatch_receives_scratch_allowance(tmp_path):
    from tools.tests.test_supervised_development_worker import _repo, _task

    root, sha = _repo(tmp_path)
    (root / "test_diagnostic.py").write_text(
        "import resource\n\n\ndef test_allowance():\n"
        "    assert resource.getrlimit(resource.RLIMIT_FSIZE) == (2097152, 2097152)\n"
        '    with open("/tmp/oversized-negative-fixture", "wb") as stream:\n'
        '        stream.write(b"x" * 1048592)\n'
    )
    worker = BoundedDevelopmentWorker(root, worktree_root=tmp_path)
    assert worker._verify(root, _task(sha), time.monotonic() + 30)["passed"]


@pytest.mark.parametrize("attack", ["oversized_file", "utf8_bytes", "oversized_patch"])
def test_generated_files_and_patches_keep_one_mib_limit(tmp_path, attack):
    from tools.supervised_development_controller import LifecycleError
    from tools.tests.test_supervised_development_worker import _repo, _task

    root, sha = _repo(tmp_path)
    target = root / "diagnostic.py"
    old = target.read_text()
    if attack == "oversized_patch":
        old = "#" + "a" * 600_000 + "\n"
        target.write_text(old)
        subprocess.run(["git", "-C", str(root), "commit", "-qam", "large original"], check=True)
        new = "#" + "b" * 600_000 + "\n"
    else:
        new = "#" + ("x" * 1_048_576 if attack == "oversized_file" else "é" * 524_288)
    worker = BoundedDevelopmentWorker(root, worktree_root=tmp_path)
    with pytest.raises(LifecycleError, match="byte limit exceeded"):
        worker._apply(
            root,
            {"edits": [{"path": "diagnostic.py", "old_text": old, "new_text": new}]},
            _task(sha),
        )
    assert target.read_text() == old
    assert subprocess.check_output(["git", "-C", str(root), "diff", "HEAD"]) == b""


def test_timezone_data_and_sanitized_git_preserve_boundaries(tmp_path):
    code, output = run_suite(
        tmp_path,
        """
import os, pathlib, resource, socket, subprocess
from zoneinfo import ZoneInfo

def test_timezone_and_boundaries():
    assert ZoneInfo("Europe/London").key == "Europe/London"
    assert ZoneInfo("America/New_York").key == "America/New_York"
    assert resource.getrlimit(resource.RLIMIT_NOFILE) == (128, 128)
    assert resource.getrlimit(resource.RLIMIT_FSIZE) == (1048576, 1048576)
    assert resource.getrlimit(resource.RLIMIT_NPROC) == (512, 512)
    assert [name for _, name in socket.if_nameindex()] == ["lo"]
    assert not pathlib.Path('/etc/jarvis-autonomy').exists()
    assert not pathlib.Path('/proc/self').exists()
    assert not pathlib.Path('/run').exists()
    assert pathlib.Path('.git/HEAD').read_text() == 'ref: refs/heads/verification-fixture\\n'
    assert 'private original' not in pathlib.Path('.git/config').read_text()
    assert list(pathlib.Path('.git/objects').iterdir()) == []
    assert list(pathlib.Path('.git/refs').iterdir()) == []
    assert subprocess.run(['git','check-ignore','private-data/example'], capture_output=True).returncode == 0
    assert subprocess.run(['git','log'], capture_output=True).returncode != 0
    assert subprocess.run(['git','push'], capture_output=True).returncode != 0
    assert subprocess.run(['git','commit','-am','denied'], capture_output=True).returncode != 0
    for path in ('.git/HEAD','forbidden','/usr/share/zoneinfo/Europe/London'):
        try:
            pathlib.Path(path).write_text('denied')
        except OSError:
            pass
        else:
            raise AssertionError('writable protected file: '+path)
""",
    )
    assert code == 0, output
    assert '"executed": 1' in output


def test_unreachable_test_resources_reclaimed_without_raising_descriptor_ceiling(tmp_path):
    code, output = run_suite(
        tmp_path,
        """
import gc, resource
import pytest

gc.disable()
class Cycle:
    def __init__(self):
        self.file = open('/dev/null')
        self.cycle = self

@pytest.mark.parametrize('index', range(160))
def test_bounded_resources(index):
    assert resource.getrlimit(resource.RLIMIT_NOFILE) == (128,128)
    unused = [Cycle() for _ in range(4)]
    assert len(unused) == 4
""",
    )
    assert code == 0, output
    assert '"executed": 160' in output


def test_real_test_assertion_failure_is_not_hidden_by_resource_cleanup(tmp_path):
    code, output = run_suite(tmp_path, 'def test_rejected():\n    assert False, "real failure"\n')
    assert code == 1
    assert "real failure" in output
    assert '"failed": 1' in output


def test_missing_timezone_fails_before_verification_process(tmp_path, monkeypatch):
    from tools import supervised_development_environment as environment

    def deny(*args, **kwargs):
        raise environment.EnvironmentError("worker_environment_path_untrusted")

    monkeypatch.setattr(environment, "_trusted_path", deny)
    monkeypatch.setattr(
        subprocess, "Popen", lambda *a, **kw: pytest.fail("spawned despite invalid data")
    )
    with pytest.raises(environment.EnvironmentError, match="untrusted"):
        BoundedDevelopmentWorker._sandbox_command(tmp_path, [sys.executable, "-c", "pass"])


def test_unittest_subtests_do_not_inflate_execution_receipt(tmp_path):
    code, output = run_suite(
        tmp_path,
        """
import unittest
class Cases(unittest.TestCase):
    def test_many_subtests(self):
        for number in range(12):
            with self.subTest(number=number):
                self.assertGreaterEqual(number, 0)
""",
    )
    assert code == 0, output
    assert '"collected": 1' in output
    assert '"executed": 1' in output


def test_failing_subtest_is_still_a_verification_failure(tmp_path):
    code, output = run_suite(
        tmp_path,
        """
import unittest
class Cases(unittest.TestCase):
    def test_subtest_failure(self):
        for number in range(3):
            with self.subTest(number=number):
                self.assertEqual(number, 0)
""",
    )
    assert code == 1
    assert '"executed": 1' in output
    assert '"failed": 1' in output


def test_bounded_grant_baseline_failure_precedes_reservation_and_provider_call(tmp_path):
    from tools.supervised_development_controller import LifecycleError
    from tools.tests.test_supervised_development_worker import _repo, _task, RecordingLedger

    root, _ = _repo(tmp_path)
    (root / "test_diagnostic.py").write_text("def test_original_failure():\n    assert False\n")
    subprocess.run(["git", "-C", str(root), "add", "."], check=True)
    subprocess.run(
        ["git", "-C", str(root), "commit", "-qm", "failing unchanged fixture"], check=True
    )
    sha = subprocess.check_output(["git", "-C", str(root), "rev-parse", "HEAD"], text=True).strip()
    task = _task(sha)
    task.approval_version, task.profile = 3, "python-v1"
    task.max_input_tokens, task.max_output_tokens = 12000, 4000
    ledger = RecordingLedger()
    worker = BoundedDevelopmentWorker(
        root,
        worktree_root=tmp_path / "jobs",
        provider_call=lambda *args: pytest.fail("provider called before passing baseline"),
        input_price_per_million=1,
        output_price_per_million=1,
    )
    with pytest.raises(LifecycleError, match="baseline_verification_failed"):
        worker.run(task, call_ledger=ledger)
    assert worker.actual_provider_calls == 0
    assert ledger.calls == {}
    evidence = list((tmp_path / "jobs").glob("*.baseline-checks.json.*"))
    assert len(evidence) == 1
    import json

    report = json.loads(evidence[0].read_text())
    assert report["passed"] is False
    assert report["checks"][0]["returncode"] == 1
    assert "assert False" in report["checks"][0]["output_excerpt"]
    assert evidence[0].stat().st_mode & 0o777 == 0o600
