"""Staging preparation and offline transport tests, never VM or live admission."""

import copy
import hashlib
import json
from pathlib import Path

import pytest

from tools import supervised_development_staging as staging
from tools.supervised_development_controller import LifecycleError, VerificationRejected
from tools.supervised_development_runtime import RuntimeReview
from tools.supervised_development_worker import BoundedDevelopmentWorker
from tools.tests.test_supervised_development_worker import RecordingLedger, _repo, _task


def fixture(prompt="exact test prompt"):
    return {
        "version": 1,
        "model": "gpt-5.3-codex",
        "prompt_sha256": hashlib.sha256(prompt.encode()).hexdigest(),
        "response": '{"deliberately":"not a structured edit"}',
        "usage": {"input_tokens": 100, "output_tokens": 40},
        "delay_seconds": 0,
    }


def test_proposal_cannot_assert_execution_or_relax_existing_limits():
    value = staging.contract()
    assert value["qualification"] == "NOT_RUN"
    assert value["production_authority"] is False
    assert all(s["status"] == "NOT_RUN" for s in value["scenarios"])
    assert all(a["sha256"] is None for a in value["required_assets"].values())
    assert value["limits"]["verification_file_bytes"] == 2_097_152
    assert value["limits"]["development_file_bytes"] == 1_048_576
    assert value["limits"]["generated_patch_bytes"] == 1_048_576
    assert value["limits"]["worker_memory_bytes"] == 4 * 1024**3
    assert value["limits"]["maximum_combined_seconds"] == 420
    for name in (
        "network_devices",
        "shared_directories",
        "passthrough_devices",
        "production_imports",
    ):
        assert value["host"][name] == []
    value["limits"]["calls_per_improvement"] = 500
    assert staging.contract()["limits"]["calls_per_improvement"] == 1


def test_fixture_cannot_change_source_request_or_be_retried():
    value = fixture()
    transport = staging.OfflineFixture(value)
    value["response"] = "changed"
    for prompt, model in (("wrong prompt", "gpt-5.3-codex"), ("exact test prompt", "other-model")):
        with pytest.raises(ValueError, match="request_mismatch"):
            transport(prompt, model, 120)
    assert transport.calls == 0
    response, usage = transport("exact test prompt", "gpt-5.3-codex", 120)
    assert response == fixture()["response"]
    usage["output_tokens"] = 3000
    assert transport.fixture["usage"]["output_tokens"] == 40
    with pytest.raises(RuntimeError, match="already_called"):
        transport("exact test prompt", "gpt-5.3-codex", 120)


@pytest.mark.parametrize(
    "change",
    [
        {"api_key": "not-a-key"},
        {"version": True},
        {"prompt_sha256": "a" * 63},
        {"model": "invalid model"},
        {"delay_seconds": -1},
        {"delay_seconds": 121},
        {"delay_seconds": True},
        {"response": "é" * 524289},
        {"usage": {"input_tokens": -1, "output_tokens": 40}},
        {"usage": {"input_tokens": 100, "output_tokens": 4001}},
        {"usage": {"input_tokens": 100, "output_tokens": True}},
        {"usage": {"input_tokens": 100, "output_tokens": 40, "cost": 0}},
    ],
)
def test_fixture_rejects_unbounded_or_ambiguous_inputs(change):
    with pytest.raises(ValueError):
        staging.OfflineFixture({**fixture(), **change})


@pytest.mark.parametrize("timeout", [0, 121, True, float("inf")])
def test_fixture_rejects_expanded_deadline(timeout):
    transport = staging.OfflineFixture(fixture())
    with pytest.raises(ValueError, match="deadline"):
        transport("exact test prompt", "gpt-5.3-codex", timeout)
    assert transport.calls == 0


def test_timeout_is_not_success_or_free_retry(monkeypatch):
    waits = []
    monkeypatch.setattr(staging.time, "sleep", waits.append)
    transport = staging.OfflineFixture({**fixture(), "delay_seconds": 120})
    with pytest.raises(TimeoutError):
        transport("exact test prompt", "gpt-5.3-codex", 5)
    assert waits == [5]
    assert transport.calls == 1
    with pytest.raises(RuntimeError):
        transport("exact test prompt", "gpt-5.3-codex", 120)


@pytest.mark.parametrize("defective", [False, True])
def test_offline_fixture_exercises_actual_worker_and_independent_review(tmp_path, defective):
    # Local transport integration only. Real peer UIDs, signatures, sockets and
    # Guardian transitions are separate mandatory guest scenarios, not mocked PASS.
    root, sha = _repo(tmp_path)
    task = _task(sha)
    task.max_cost_usd = 0.25
    worker = BoundedDevelopmentWorker(
        root,
        worktree_root=tmp_path / "work",
        input_price_per_million=1,
        output_price_per_million=1,
        max_input_tokens=32768,
        max_output_tokens=4000,
    )
    prompt = worker._prompt(task, {p: (root / p).read_text() for p in task.allowed_paths})
    value = fixture(prompt)
    value["response"] = json.dumps(
        {
            "protocol_version": 1,
            "explanation": "STAGING ONLY: deterministic fixture change.",
            "edits": [
                {
                    "path": "diagnostic.py",
                    "old_text": "VALUE = 1\n",
                    "new_text": "VALUE = 2\n"
                    if defective
                    else "VALUE = 1  # Documented constant.\n",
                }
            ],
        }
    )
    transport = staging.OfflineFixture(value)
    worker.provider_call = transport
    ledger = RecordingLedger()
    original_test = (root / "test_diagnostic.py").read_bytes()
    if defective:
        with pytest.raises(VerificationRejected):
            worker.run(task, call_ledger=ledger)
    else:
        result = worker.run(task, call_ledger=ledger)
        assert result["tests"]["passed"] is True
        assert RuntimeReview().review(task, result)["verified"] is True
        tampered = copy.deepcopy(result)
        tampered["verification_receipt_sha256"] = "0" * 64
        with pytest.raises(LifecycleError, match="review_execution_record_mismatch"):
            RuntimeReview().review(task, tampered)
    assert transport.calls == 1
    assert len(ledger.calls) == 1
    charge = next(iter(ledger.calls.values()))
    assert charge["outcome"] == "completed"
    assert charge["actual_usd"] == pytest.approx(0.00014)  # simulated accounting, real spend zero
    assert (root / "test_diagnostic.py").read_bytes() == original_test


def test_staging_is_not_in_production_payload_or_worker_edit_scope():
    from tools.autonomy_broker_install import MODULES
    from tools.supervised_development_scope import editable_path

    assert "supervised_development_staging" not in MODULES
    assert not editable_path("tools/supervised_development_staging.py")
    unit = (
        Path(__file__).resolve().parents[2] / "systemd/staging/jarvis-staging-vm.service.example"
    ).read_text()
    assert "\n[Install]" not in unit
    assert "-nic none" in unit and "-machine q35,accel=kvm" in unit
    assert "DynamicUser=yes" in unit and "MemorySwapMax=0" in unit
    assert "-virtfs" not in unit and "-netdev" not in unit and "-enable-kvm" not in unit
