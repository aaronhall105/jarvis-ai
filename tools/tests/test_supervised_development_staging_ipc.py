"""Offline operator transport contracts. All endpoints are private to a test."""

import io
import json
import os
from pathlib import Path
import socket
import struct
import subprocess
import sys
from types import SimpleNamespace as NS

import pytest

from tools.autonomy_broker import (
    Denied,
    MAX_REQUEST_BYTES,
    MAX_RESPONSE_BYTES,
    canonical,
    decode_request,
)
from tools.autonomy_broker_ipc import handle, receive
from tools import supervised_development_improvement_service as service
from tools import supervised_development_staging_scenarios as driver
from tools import supervised_development_staging_readiness as ready
from tools.tests.test_supervised_development_staging_driver import realm as realm


def frame(data):
    return struct.pack("!I", len(data)) + data


def success(payload):
    return canonical({"ok": True, "result": payload})


def exact_frame(size):
    data = success({"value": "x" * (size - len(success({"value": ""})))})
    assert len(data) == size
    return data


def test_sixth_offer_reproduction_and_seventh_survives(realm):
    d = driver.Driver({})
    expected = []
    for n in range(1, 8):
        expected.append(d.offer(delay=0 if n <= 2 else 100)["id"])
        page = d.status()
        assert [row["id"] for row in page["offers"]] == expected and not page["work"]
        raw = success(page)
        assert realm.frame_sizes[-1] == (len(canonical(driver.status_request())), len(raw))
        client, server = socket.socketpair()
        with client, server:
            server.sendall(frame(raw))
            if n <= 5:
                assert len(raw) <= MAX_REQUEST_BYTES and receive(client) == raw
            else:
                assert MAX_REQUEST_BYTES < len(raw) <= MAX_RESPONSE_BYTES
                with pytest.raises(Denied, match="request_size"):
                    receive(client)
    assert not driver.tasks() and not driver.calls()
    assert realm.operator.db.execute("SELECT count(*) FROM improvement_grants").fetchone()[0] == 0


@pytest.mark.parametrize("length", [8191, 8192, 8193, 65535, 65536])
def test_real_broker_response_bound(length):
    data = exact_frame(length)
    a, b = socket.socketpair()
    with a, b:
        a.settimeout(3)
        a.sendall(frame(canonical(driver.status_request())))
        seen = []

        def dispatch(raw, actor):
            seen.append((decode_request(raw), actor))
            return json.loads(data)["result"]

        handle(b, dispatch)
        assert driver.receive_operator_reply(a) == json.loads(data)
        assert seen == [(driver.status_request(), os.getuid())]


@pytest.mark.parametrize("fault", ["large_request", "large_reply", "denial", "exception"])
def test_fail_closed_no_redispatch(fault):
    request = canonical(driver.status_request())
    seen = []

    def dispatch(raw, actor):
        seen.append(actor)
        if fault == "denial":
            raise Denied("private")
        if fault == "exception":
            raise RuntimeError("private")
        return json.loads(exact_frame(MAX_RESPONSE_BYTES + 1))["result"]

    a, b = socket.socketpair()
    with a, b:
        a.sendall(
            struct.pack("!I", MAX_REQUEST_BYTES + 1) if fault == "large_request" else frame(request)
        )
        handle(b, dispatch)
        assert driver.receive_operator_reply(a) == {
            "ok": False,
            "category": (
                "broker_unavailable_or_uncertain" if fault == "exception" else "request_denied"
            ),
        }
        assert seen == ([] if fault == "large_request" else [os.getuid()])


class Fragments:
    def __init__(self, raw):
        self.wire = io.BytesIO(raw)
        self.timeouts = []

    def recv(self, n):
        return self.wire.read(min(n, 3))

    def settimeout(self, t):
        self.timeouts.append(t)


@pytest.mark.parametrize("size", [0, MAX_RESPONSE_BYTES + 1, 2**32 - 1])
def test_invalid_header_never_reads_payload(size):
    endpoint = Fragments(struct.pack("!I", size) + b"unused")
    with pytest.raises(Denied, match="operator_response_size"):
        driver.receive_operator_reply(endpoint)
    assert endpoint.wire.tell() == 4


@pytest.mark.parametrize("cut", [0, 1, 2, 3, 4, 5, 8, 8192])
def test_partial_header_and_body_block(cut):
    endpoint = Fragments(frame(exact_frame(8209))[:cut])
    with pytest.raises(Denied, match="operator_response_incomplete"):
        driver.receive_operator_reply(endpoint)


def test_deadline_includes_header_and_all_fragments(monkeypatch):
    endpoint = Fragments(frame(exact_frame(8209)))
    times = iter([0, 0, 1, 2, 3])
    monkeypatch.setattr(driver, "time", NS(monotonic=lambda: next(times)))
    with pytest.raises(Denied, match="operator_response_deadline"):
        driver.receive_operator_reply(endpoint)
    assert endpoint.timeouts == [3, 2, 1]


@pytest.mark.parametrize(
    "bad",
    [
        b'{"ok":true,"result":{"a":1,"a":2}}',
        b'{"ok":true,"result":{"v":NaN}}',
        b'{"ok":true,"result":{"v":1e999}}',
        b"\xff",
        b"[]",
        b'{"ok":1,"result":{}}',
        b'{"ok":true}',
        b'{"ok":false}',
        b'{"ok":true,"result":null}',
        b'{"category":"request_denied","ok":true,"result":{}}',
        b'{"category":"unknown","ok":false}',
        b'{"ok":true,"result":{}}{}',
    ],
)
def test_malformed_frames(bad):
    with pytest.raises((ValueError, RuntimeError)):
        driver.receive_operator_reply(Fragments(frame(bad)))


def test_status_schema_matches_gateway_and_rejects_invalid_pages():
    from developer_gateway.development_client import OPERATOR_SOCKET

    assert (
        OPERATOR_SOCKET
        == driver.SOCKET
        == service.SOCKET
        == ready.SOCKETS["jarvis-autonomy-broker-operator"][0]
    )
    page = dict(version=1, protocol="bounded-improvement-v1", offers=[], work=[])
    assert driver.status_result({"ok": True, "result": page}) == page
    row = {"id": "item", "state": "available"}
    for mutation in (
        dict(protocol="v2"),
        dict(version=True),
        dict(work={}),
        dict(offers=[row] * 2),
        dict(extra=1),
        dict(offers=[dict(row, id=str(i)) for i in range(51)]),
        dict(work=[row]),
        dict(work=[None]),
    ):
        with pytest.raises(RuntimeError):
            driver.status_result({"ok": True, "result": {**page, **mutation}})


@pytest.mark.parametrize(
    "mutation",
    [
        {"version": True},
        {"version": 2},
        {"actor": 1000},
        {"limit": 0},
        {"limit": 101},
        {"offset": -1},
        {"offset": True},
    ],
)
def test_status_request_denials(realm, mutation):
    assert realm.owner("ipc", {**driver.status_request(), **mutation}) == {
        "ok": False,
        "category": "request_denied",
    }
    assert not driver.tasks() and not driver.calls()


@pytest.mark.parametrize("actor", [0, 995, 994, 1001])
def test_operator_rejects_other_guest_roles(realm, actor):
    with pytest.raises(Denied, match="operator_peer_denied"):
        realm.dispatcher.dispatch(canonical(driver.status_request()), actor)


def test_client_rejects_request_over_bound_before_connect(monkeypatch):
    def unexpected(*args):
        pytest.fail("must not connect")

    monkeypatch.setattr(driver, "socket", NS(socket=unexpected))
    with pytest.raises(Denied, match="operator_request_size"):
        driver.ipc({"data": "x" * MAX_REQUEST_BYTES})


def test_real_untrusted_unix_peer_receives_nothing(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(driver, "SOCKET", "isolated.sock")
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as server:
        server.settimeout(2)
        server.bind(driver.SOCKET)
        server.listen(1)
        with pytest.raises(RuntimeError, match="operator_server_identity"):
            driver.ipc(driver.status_request())
        conn, _ = server.accept()
        with conn:
            conn.settimeout(2)
            assert conn.recv(1) == b""


def test_missing_and_inactive_socket_never_retry(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(driver, "SOCKET", "absent.sock")
    with pytest.raises(FileNotFoundError):
        driver.ipc(driver.status_request())
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as server:
        server.bind(driver.SOCKET)
        with pytest.raises(ConnectionRefusedError):
            driver.ipc(driver.status_request())


def test_real_child_reads_fragmented_reply_with_kernel_credentials():
    # No production endpoint or identity. A separate process inherits one
    # connected fd only. It validates the parent peer and decodes a large page.
    code = """import os,socket,sys
sys.path.insert(0,sys.argv[1])
from tools.autonomy_broker import canonical,peer_uid
from tools.supervised_development_staging_scenarios import receive_operator_reply
with socket.socket(fileno=int(sys.argv[2])) as conn:
    assert peer_uid(conn)==os.getuid()
    sys.stdout.buffer.write(canonical(receive_operator_reply(conn)))
"""
    raw = exact_frame(9562)
    child, parent = socket.socketpair()
    with child, parent:
        parent.settimeout(3)
        with subprocess.Popen(
            [
                sys.executable,
                "-I",
                "-B",
                "-c",
                code,
                str(Path(__file__).resolve().parents[2]),
                str(child.fileno()),
            ],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            pass_fds=(child.fileno(),),
        ) as proc:
            child.close()
            data = frame(raw)
            for i in range(0, len(data), 73):
                parent.sendall(data[i : i + 73])
            parent.shutdown(socket.SHUT_WR)
            out, err = proc.communicate(timeout=8)
            assert proc.returncode == 0 and out == raw and not err


def test_owner_subcommand_and_status_over_disposable_transport(realm, monkeypatch, capsys):
    # Substitute the guest identity and endpoint only inside this disposable fixture.
    d = driver.Driver({})
    for _ in range(7):
        d.offer()
    raw = canonical(driver.status_request())
    observed = []

    def gate(*, owner):
        assert owner is True
        observed.append(owner)

    stub = NS(argv=["driver", "owner", "ipc"], stdin=NS(buffer=io.BytesIO(raw)))
    monkeypatch.setattr(driver, "sys", stub)
    monkeypatch.setattr(driver, "guest_gate", gate)
    monkeypatch.setattr(
        driver,
        "read_json",
        lambda p: dict(purpose="jarvis-isolated-staging", production_authority=False),
    )
    monkeypatch.setattr(driver, "ipc", lambda body: realm.owner("ipc", body))
    assert driver.main() == 0
    reply = json.loads(capsys.readouterr().out)
    assert observed == [True] and len(driver.status_result(reply)["offers"]) == 7
    assert len(canonical(reply)) > MAX_REQUEST_BYTES


def test_rejected_owner_gate_prevents_ipc(realm, monkeypatch):
    def reject(*, owner):
        assert owner
        raise RuntimeError("guest_identity_rejected")

    monkeypatch.setattr(driver, "sys", NS(argv=["driver", "owner", "ipc"]))
    monkeypatch.setattr(driver, "guest_gate", reject)
    monkeypatch.setattr(driver, "ipc", lambda body: pytest.fail("must never send"))
    with pytest.raises(RuntimeError, match="guest_identity_rejected"):
        driver.main()


def test_untrusted_actor_cannot_dispatch_coordinator_or_emergency_stop(realm):
    body = {"action": "bounded_coordinator", "command": "next"}
    for actor in (995, 1000, 1001):
        with pytest.raises(Denied, match="coordinator_peer"):
            realm.broker.root_dispatch(body, actor)
    assert realm.owner("ipc", body) == {"ok": False, "category": "request_denied"}
    assert realm.transport({"emergency_stop": True}, realm.dispatcher.dispatch, 1000) == {
        "ok": False,
        "category": "request_denied",
    }
    assert realm.stops == 0


def test_end_to_end_broker_page_at_request_boundary():
    for size in (MAX_REQUEST_BYTES, MAX_REQUEST_BYTES + 1):
        # The stub terminates after the frame is received, without a real service.
        req = canonical({"x": "x" * (size - len(canonical({"x": ""})))})
        assert len(req) == size
        a, b = socket.socketpair()
        with a, b:
            a.sendall(frame(req))
            if size == MAX_REQUEST_BYTES:
                assert receive(b) == req
            else:
                with pytest.raises(Denied, match="request_size"):
                    receive(b)
