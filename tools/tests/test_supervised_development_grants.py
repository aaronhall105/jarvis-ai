"""Isolated test identities only; no production signatures or execution."""

import base64
import hashlib
import os
import uuid

import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

from tools.autonomy_broker import Denied, Ledger, canonical
from tools.supervised_development_broker import _verify_signature
from tools.supervised_development_grants import DOMAIN, OPERATIONS, ImprovementGrants, verify_grant
from tools.supervised_development_profiles import CHECKS, MOBILE_PATHS, profile_paths
from tools.supervised_development_scope import editable_path


@pytest.fixture
def fixture(tmp_path):
    key = ec.generate_private_key(ec.SECP256R1())
    encoded = key.public_key().public_bytes(
        serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    key_id = hashlib.sha256(encoded).hexdigest()
    keys = {key_id: encoded}
    state = {
        "trusted": True,
        "state": "STOPPED",
        "generation": str(uuid.uuid4()),
        "revocation_epoch": str(uuid.uuid4()),
    }
    offers = {}
    ledger = Ledger(tmp_path / "ledger.sqlite3", owner_uid=os.getuid())
    grants = ImprovementGrants(
        ledger,
        keys=keys,
        relay_uid=1000,
        worker_uid=995,
        guardian=lambda: state,
        offer=lambda i, r: offers.get((i, r)),
        policy_sha256="e" * 64,
        budget_microusd=1_000_000,
        clock=lambda: 1000,
    )

    def sign(body, domain=DOMAIN):
        body = {k: v for k, v in body.items() if k != "signature"}
        return {
            **body,
            "signature": base64.b64encode(
                key.sign(domain + canonical(body), ec.ECDSA(hashes.SHA256()))
            ).decode(),
        }

    def proposal(n=0, **changes):
        body = {
            "version": 1,
            "action": "implement_improvement",
            "key_id": key_id,
            "request_id": str(uuid.uuid4()),
            "task_id": str(uuid.uuid4()),
            "improvement_id": hashlib.sha256(str(n).encode()).hexdigest(),
            "revision": 1,
            "offer_sha256": "c" * 64,
            "source_sha": "a" * 40,
            "allowed_paths": ["bridge/app/research_engine.py"],
            "profile": "python-v1",
            "provider": "openai",
            "model": "fixture-model",
            "max_calls": 1,
            "max_input_tokens": 1000,
            "max_output_tokens": 1000,
            "max_cost_microusd": 200_000,
            "deadline_seconds": 120,
            "policy_sha256": "e" * 64,
            "revocation_epoch": state["revocation_epoch"],
            "expires_at": 2000,
            "operations": list(OPERATIONS),
            "destination": "protected_local_result",
            **changes,
        }
        offers[body["improvement_id"], body["revision"]] = {
            k: v for k, v in body.items() if k != "key_id"
        }
        return sign(body)

    yield grants, state, offers, proposal, sign, keys
    grants.ledger.close()


def test_real_signature_multiple_grants_and_retry_survive_reopen(fixture, tmp_path):
    grants, state, offers, proposal, sign, keys = fixture
    bodies = [proposal(i) for i in range(3)]
    for body in bodies:
        assert grants.approve(body, 1000)["state"] == "queued"
    assert grants.approve(bodies[0], 1000)["state"] == "queued"
    assert grants.ledger.verify_audit() == 3
    # Reopen the existing protected database; no new authority or grant minting.
    grants.ledger.close()
    grants.ledger = Ledger(tmp_path / "ledger.sqlite3", owner_uid=os.getuid())
    reopened = ImprovementGrants(
        grants.ledger,
        keys=keys,
        relay_uid=1000,
        worker_uid=995,
        guardian=lambda: state,
        offer=lambda i, r: offers.get((i, r)),
        policy_sha256="e" * 64,
        budget_microusd=1_000_000,
        clock=lambda: 1000,
    )
    assert len(reopened.pending()) == 3
    assert len(reopened.pending(limit=2, offset=2)) == 1
    assert (
        grants.ledger.db.execute("SELECT sum(reserved) FROM improvement_grants").fetchone()[0]
        == 600_000
    )
    # A different valid signature under the same nonce is not silently substituted.
    with pytest.raises(Denied, match="replay_conflict"):
        grants.approve(sign({**bodies[0], "source_sha": "b" * 40}), 1000)


def test_no_legacy_signature_upgrade_or_new_grant_in_legacy_broker(fixture):
    grants, _, _, proposal, sign, keys = fixture
    body = proposal()
    for domain in (
        b"jarvis-development-admission-v1\n",
        b"jarvis-development-admission-v2\n",
        b"jarvis-development-preparation-v1\n",
    ):
        with pytest.raises(Denied, match="signature"):
            grants.approve(sign(body, domain), 1000)
    with pytest.raises(Denied, match="schema"):
        _verify_signature(body, keys)


@pytest.mark.parametrize("actor", [0, 995, 1001, 1002, -1])
def test_worker_and_unenrolled_peer_cannot_authorize(fixture, actor):
    grants, _, _, proposal, _, _ = fixture
    with pytest.raises(Denied, match="peer"):
        grants.approve(proposal(), actor)
    assert not grants.pending()


@pytest.mark.parametrize(
    "changes",
    [
        {"version": True},
        {"max_calls": True},
        {"max_calls": 5},
        {"max_cost_microusd": 1.0},
        {"max_cost_microusd": 1_000_001},
        {"max_input_tokens": 32769},
        {"max_output_tokens": 8193},
        {"deadline_seconds": 121},
        {"expires_at": 1000},
        {"expires_at": 87401},
        {"allowed_paths": ["tools/autonomy_guardian.py"]},
        {"allowed_paths": ["bridge/app/research_engine.py"] * 2},
        {"destination": "production"},
        {"operations": OPERATIONS + ["deploy"]},
        {"operations": OPERATIONS + ["draft_pr"]},
        {"profile": "unrestricted"},
        {"command": "anything"},
        {"approval_available": True},
    ],
)
def test_boundaries_even_for_valid_owner_signature(fixture, changes):
    grants, _, _, proposal, _, _ = fixture
    with pytest.raises(Denied):
        grants.approve(proposal(**changes), 1000)
    assert not grants.pending()


def test_exact_offer_and_readiness_required_before_reservation(fixture):
    grants, _, offers, proposal, sign, _ = fixture
    body = proposal()
    with pytest.raises(Denied, match="offer_changed_or_unready"):
        grants.approve(sign({**body, "max_calls": 2}), 1000)
    offers.clear()
    with pytest.raises(Denied, match="offer_changed_or_unready"):
        grants.approve(body, 1000)
    assert grants.ledger.verify_audit() == 0
    assert not grants.pending()


def test_epoch_fences_stop_but_not_routine_generation_change(fixture):
    grants, state, _, proposal, _, _ = fixture
    first, second = proposal(), proposal(1)
    grants.approve(first, 1000)
    grants.approve(second, 1000)
    state["generation"] = str(uuid.uuid4())
    assert {row["state"] for row in grants.pending()} == {"queued"}
    state["revocation_epoch"] = str(uuid.uuid4())
    assert {row["state"] for row in grants.pending()} == {"revoked"}
    # Retry returns the old record only, never execution or renewed authority.
    assert grants.approve(first, 1000)["grant_id"] == first["request_id"]
    assert grants.approve(first, 1000)["state"] == "revoked"
    assert grants.ledger.verify_audit() == 2
    assert {row["state"] for row in grants.pending()} == {"revoked"}


def test_legacy_guardian_cannot_supply_new_authority(fixture):
    grants, state, _, proposal, _, _ = fixture
    body = proposal()
    del state["revocation_epoch"]
    with pytest.raises(Denied):
        grants.approve(body, 1000)
    assert grants.ledger.verify_audit() == 0


def test_stop_during_readiness_and_budget_fail_closed(fixture):
    grants, state, offers, proposal, _, _ = fixture
    body = proposal()

    def interrupted(i, r):
        state["revocation_epoch"] = str(uuid.uuid4())
        return offers[i, r]

    grants.offer = interrupted
    with pytest.raises(Denied, match="revoked"):
        grants.approve(body, 1000)
    grants.offer = lambda i, r: offers.get((i, r))
    grants.approve(proposal(1, max_cost_microusd=800_000), 1000)
    with pytest.raises(Denied, match="budget_exhausted"):
        grants.approve(proposal(2, max_cost_microusd=300_000), 1000)
    assert len(grants.pending()) == 1


def test_independent_new_nonce_cannot_duplicate_same_revision_or_task(fixture):
    grants, _, _, proposal, _, _ = fixture
    body = proposal()
    grants.approve(body, 1000)
    with pytest.raises(Denied, match="already_authorized"):
        grants.approve(proposal(), 1000)
    with pytest.raises(Denied, match="already_authorized"):
        grants.approve(proposal(1, task_id=body["task_id"]), 1000)


def test_mobile_profiles_are_explicit_and_do_not_expand_legacy_policy(fixture):
    grants, _, _, proposal, _, keys = fixture
    for index, (profile, paths) in enumerate(MOBILE_PATHS.items()):
        assert profile_paths(profile, list(paths))
        assert "product_baseline" in CHECKS[profile]
        assert "independent_review" in CHECKS[profile]
        for path in paths:
            assert not editable_path(path)
        body = proposal(index, profile=profile, allowed_paths=sorted(paths))
        assert verify_grant(body, keys, now=1000)["profile"] == profile
        # A supported schema is still not a production verifier/readiness proof.
        grants.offer = lambda *_: None
        with pytest.raises(Denied, match="unready"):
            grants.approve(body, 1000)


@pytest.mark.parametrize(
    "path",
    [
        "app/src/main/AndroidManifest.xml",
        "app/build.gradle.kts",
        "app/src/main/java/com/aaron/jarvisvoice/AutonomyControl.java",
        "app/src/main/java/com/aaron/jarvisvoice/MainActivity.java",
        "app/src/main/java/com/aaron/jarvisvoice/SettingsActivity.java",
        "app/src/main/java/com/aaron/jarvisvoice/ApkVerifier.java",
        "app/src/main/java/com/aaron/jarvisvoice/SecureStore.java",
        "wear/src/main/java/com/aaron/jarvisvoice/wear/WearChannelManager.java",
        "app/src/main/res/values/../values/colors.xml",
        "app/src/main/res/values/colors.xml/extra",
        "wear/src/main/res/xml/data_extraction_rules.xml",
        "app/src/test/resources/development_scope_vectors.json",
    ],
)
def test_mobile_cannot_edit_authority_data_protocol_or_verification(path):
    path = "android/jarvis-voice-client/" + path
    for profile in MOBILE_PATHS:
        assert not profile_paths(profile, [path])


def test_expiration_revoked_key_and_corrupt_record_never_look_ready(fixture):
    grants, _, _, proposal, _, _ = fixture
    body = proposal()
    grants.approve(body, 1000)
    grants.clock = lambda: 2001
    assert grants.pending()[0]["state"] == "expired"
    grants.clock = lambda: 1000
    grants.keys = {}
    assert grants.pending()[0]["state"] == "revoked"
    with grants.ledger.db:
        grants.ledger.db.execute("UPDATE improvement_grants SET fingerprint=?", ("f" * 64,))
    with pytest.raises(Denied, match="integrity"):
        grants.pending()


def test_audit_failure_rolls_back_grant_and_reservation(fixture, monkeypatch):
    grants, _, _, proposal, _, _ = fixture

    def fail(*_):
        raise OSError("fixture journal failure")

    monkeypatch.setattr(grants.ledger, "event", fail)
    with pytest.raises(OSError):
        grants.approve(proposal(), 1000)
    assert grants.pending() == []
    assert (
        grants.ledger.db.execute(
            "SELECT coalesce(sum(reserved),0) FROM improvement_grants"
        ).fetchone()[0]
        == 0
    )


def test_unsigned_mutation_and_wrong_owner_cannot_queue(fixture):
    grants, _, _, proposal, sign, _ = fixture
    body = proposal()
    with pytest.raises(Denied, match="signature"):
        grants.approve({**body, "source_sha": "b" * 40}, 1000)
    with pytest.raises(Denied, match="key"):
        grants.approve(sign({**body, "key_id": "f" * 64}), 1000)
    assert not grants.pending()


@pytest.mark.parametrize("worker_uid", [1, 995, 999])
def test_worker_identity_matches_guardian_system_account_contract(fixture, worker_uid):
    from types import SimpleNamespace

    from tools.autonomy_guardian import validate_identity

    grants, state, offers, _, _, keys = fixture
    validate_identity(
        SimpleNamespace(
            pw_name="jarvis-autonomy",
            pw_uid=worker_uid,
            pw_dir="/var/lib/jarvis-autonomy",
            pw_shell="/usr/sbin/nologin",
        ),
        {"jarvis-autonomy"},
    )
    view = ImprovementGrants(
        grants.ledger,
        keys=keys,
        relay_uid=1000,
        worker_uid=worker_uid,
        guardian=lambda: state,
        offer=lambda i, r: offers.get((i, r)),
        policy_sha256=grants.policy,
        budget_microusd=1_000_000,
        initialize=False,
        clock=grants.clock,
    )
    assert view.worker_uid == worker_uid
    # Matching the worker peer does not authorize a missing/synthetic approval.
    with pytest.raises(Denied, match="improvement_admission_identity"):
        view.admit({}, actor=worker_uid)


@pytest.mark.parametrize(
    "field,value",
    [
        ("worker_uid", 0),
        ("worker_uid", -1),
        ("worker_uid", True),
        ("worker_uid", 995.0),
        ("worker_uid", "995"),
        ("worker_uid", None),
        ("worker_uid", 1000),
        ("worker_uid", 1001),
        ("worker_uid", 4294967295),
        ("relay_uid", 0),
        ("relay_uid", 995),
        ("relay_uid", True),
        ("relay_uid", 1000.0),
        ("relay_uid", "1000"),
    ],
)
def test_invalid_identity_rejected_before_schema_or_journal_changes(fixture, field, value):
    grants, state, _, _, _, keys = fixture
    before = list(grants.ledger.db.iterdump())
    parameters = {"relay_uid": 1000, "worker_uid": 995, field: value}
    with pytest.raises(Denied, match="improvement_identity_policy"):
        ImprovementGrants(
            grants.ledger,
            keys=keys,
            **parameters,
            guardian=lambda: state,
            offer=lambda *_: None,
            policy_sha256=grants.policy,
            budget_microusd=1_000_000,
        )
    assert list(grants.ledger.db.iterdump()) == before


@pytest.mark.parametrize("actor", [0, 994, 996, 1000, 1001, -1])
def test_only_exact_configured_system_worker_can_request_admission(fixture, actor):
    grants, *_ = fixture
    before = list(grants.ledger.db.iterdump())
    with pytest.raises(Denied, match="improvement_worker_peer"):
        grants.admit({}, actor=actor)
    assert list(grants.ledger.db.iterdump()) == before
