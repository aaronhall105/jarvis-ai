import copy
import uuid

import pytest

from tools.autonomy_broker import Denied
from tools.supervised_development_grants import digest
from tools.supervised_development_offers import ImprovementOffers, ImprovementProduct
from tools.tests.test_supervised_development_grants import fixture as fixture


def setup(fixture):
    grants, state, _, proposal, sign, keys = fixture
    template = proposal()
    detail = {
        "title": "Improve an answer",
        "goal": "Correct the answer using the reviewed evidence.",
        "benefit": "Answers become more accurate.",
        "acceptance": ["The answer regression passes."],
    }
    prepared = {
        "detail": detail,
        "ready": True,
        "profile": template["profile"],
        "allowed_paths": template["allowed_paths"],
        "source_sha": template["source_sha"],
        "limits": {
            k: template[k]
            for k in (
                "provider",
                "model",
                "max_calls",
                "max_input_tokens",
                "max_output_tokens",
                "max_cost_microusd",
                "deadline_seconds",
            )
        },
    }
    calls = []

    def prepare(candidate):
        calls.append(candidate["id"])
        if candidate.get("bad"):
            raise ValueError("unready")
        return prepared

    offers = ImprovementOffers(
        grants.ledger,
        guardian=lambda: state,
        policy_sha256=grants.policy,
        prepare=prepare,
        clock=grants.clock,
    )
    grants.offer, grants.proposal = offers.request, offers.proposal
    product = ImprovementProduct(grants, offers)
    return grants, state, template, sign, offers, product, calls


def test_preparation_continues_and_one_real_approval_queues(fixture):
    grants, state, template, sign, offers, product, calls = setup(fixture)
    offers.refresh(
        [
            {"id": "a" * 64, "revision": 1, "bad": True},
            {"id": "b" * 64, "revision": 1},
            {"id": "c" * 64, "revision": 1},
        ]
    )
    assert len(calls) == 3
    query = {"version": 1, "action": "improvement_status", "limit": 5, "offset": 0}
    page = product.dispatch(query, 1000)
    assert len(page["offers"]) == 2
    assert page["work"] == []
    offer = page["offers"][0]
    assert offer["request"]["offer_sha256"] == digest(offer["detail"])
    signed = sign({**offer["request"], "key_id": template["key_id"]})
    assert product.dispatch(signed, 1000)["state"] == "queued"
    assert product.dispatch(signed, 1000)["state"] == "queued"
    offers.refresh([{"id": "d" * 64, "revision": 1}])
    page = product.dispatch(query, 1000)
    assert len(page["offers"]) == 3 and len(page["work"]) == 1
    assert len(calls) == 4  # Neither GET nor approval ran research/preparation.
    assert grants.next_queued() == signed


def test_stop_refreshes_only_unapproved_offers(fixture):
    grants, state, template, sign, offers, product, calls = setup(fixture)
    candidates = [{"id": "a" * 64, "revision": 1}, {"id": "b" * 64, "revision": 1}]
    offers.refresh(candidates)
    first = offers.request("a" * 64, 1)
    grants.approve(sign({**first, "key_id": template["key_id"]}), 1000)
    state["revocation_epoch"] = str(uuid.uuid4())
    assert offers.request("b" * 64, 1) is None
    offers.refresh(candidates)
    assert offers.request("a" * 64, 1) is None
    assert offers.request("b" * 64, 1)["revocation_epoch"] == state["revocation_epoch"]
    assert grants.pending()[0]["state"] == "revoked"


@pytest.mark.parametrize("actor", [0, 1001, 1002])
def test_product_peer_is_not_owner_consent(fixture, actor):
    *_, product, calls = setup(fixture)
    with pytest.raises(Denied):
        product.dispatch(
            {"action": "improvement_status", "version": 1, "limit": 5, "offset": 0}, actor
        )
    assert not calls


def test_signed_display_tampering_rejected(fixture):
    grants, state, template, sign, offers, product, calls = setup(fixture)
    offers.refresh([{"id": "a" * 64, "revision": 1}])
    request = copy.deepcopy(offers.request("a" * 64, 1))
    request["offer_sha256"] = "0" * 64
    with pytest.raises(Denied, match="offer_changed"):
        grants.approve(sign({**request, "key_id": template["key_id"]}), 1000)
    assert grants.pending() == []
