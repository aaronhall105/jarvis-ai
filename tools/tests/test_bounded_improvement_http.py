import time
import os

import pytest
from tools.supervised_development_grants import DOMAIN, MOBILE_DOMAIN

from fastapi import FastAPI
from fastapi.testclient import TestClient

from developer_gateway.autonomy import Governor
from developer_gateway.autonomy_api import router
from developer_gateway import development_client
from tools.autonomy_broker import Denied, Ledger
from tools.supervised_development_grants import ImprovementGrants
from tools.supervised_development_offers import ImprovementOffers, ImprovementProduct
from tools.tests.test_improvement_offers import setup
from tools.tests.test_supervised_development_grants import fixture as fixture


@pytest.mark.parametrize("mobile_profile", [False, True])
def test_real_test_key_approval_crosses_gateway_once_and_status_is_readonly(
    fixture, tmp_path, monkeypatch, mobile_profile
):
    grants, state, template, sign, offers, product, calls = setup(fixture)
    if mobile_profile:
        original = offers.prepare

        def prepare(candidate):
            value = original(candidate)
            value["profile"] = "watch-presentation-v1"
            value["allowed_paths"] = [
                "android/jarvis-voice-client/wear/src/main/res/values/strings.xml"
            ]
            value["limits"]["verification_seconds"] = 300
            return value

        offers.prepare = prepare
    grants.clock = offers.clock = time.time
    offers.refresh([{"id": "a" * 64, "revision": 1}])
    offer = offers.request("a" * 64, 1)
    signed = sign(
        {**offer, "key_id": template["key_id"]}, MOBILE_DOMAIN if mobile_profile else DOMAIN
    )
    sent = []
    grants.ledger.close()

    def exchange(path, body, **_kwargs):
        assert path == development_client.OPERATOR_SOCKET
        sent.append(body)
        ledger = Ledger(tmp_path / "ledger.sqlite3", owner_uid=os.getuid())
        local_offers = ImprovementOffers(
            ledger, guardian=lambda: state, policy_sha256=grants.policy, prepare=lambda _: None
        )
        local_grants = ImprovementGrants(
            ledger,
            keys=fixture[5],
            relay_uid=1000,
            worker_uid=1001,
            guardian=lambda: state,
            offer=local_offers.request,
            proposal=local_offers.proposal,
            policy_sha256=grants.policy,
            budget_microusd=1_000_000,
        )
        try:
            return {
                "ok": True,
                "result": ImprovementProduct(local_grants, local_offers).dispatch(body, 1000),
            }
        except Denied:
            return {"ok": False, "category": "request_denied"}
        finally:
            ledger.close()

    monkeypatch.setattr(development_client, "_exchange", exchange)
    governor = Governor(tmp_path / "observer.sqlite3")
    app = FastAPI()
    app.include_router(router(lambda: governor, lambda token: token == "Bearer fixture"))
    try:
        with TestClient(app) as client:
            route = "/api/autonomy/improvements/approve"
            assert client.post(route, json=signed).status_code == 401
            assert sent == []
            headers = {"Authorization": "Bearer fixture"}
            assert client.post(route, json={"approved": True}, headers=headers).status_code == 403
            assert sent == []
            first = client.post(route, json=signed, headers=headers)
            assert first.status_code == 200 and first.json()["grant_id"] == signed["request_id"]
            assert first.json()["state"] == "queued"
            second = client.post(route, json=signed, headers=headers)
            assert second.json() == first.json()
            assert (
                len(
                    exchange(
                        development_client.OPERATOR_SOCKET,
                        {"version": 1, "action": "improvement_status", "limit": 5, "offset": 0},
                    )["result"]["work"]
                )
                == 1
            )
            altered = {**signed, "max_calls": 4}
            assert client.post(route, json=altered, headers=headers).status_code == 403
            assert (
                len(
                    exchange(
                        development_client.OPERATOR_SOCKET,
                        {"version": 1, "action": "improvement_status", "limit": 5, "offset": 0},
                    )["result"]["work"]
                )
                == 1
            )
            assert len(calls) == 1  # Only initial preparation; no HTTP call ran research or coding.
    finally:
        governor.close()
        grants.ledger = Ledger(tmp_path / "ledger.sqlite3", owner_uid=os.getuid())
