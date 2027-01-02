import asyncio
from unittest.mock import AsyncMock

import pytest
from app import main, tesco_control as tc


@pytest.mark.parametrize(
    "data",
    [
        {"action": "start", "url": "https://example.invalid"},
        {"action": "start", "password": "fixture"},
        {"action": "enter"},
        {"action": "release", "proof": "wrong"},
        {"action": "cancel"},
        {"action": "start", "proof": "b" * 48},
    ],
)
async def test_narrow_commands(monkeypatch, data):
    monkeypatch.setattr(main, "_require_mobile_integration_principal", lambda auth: "owner")
    with pytest.raises(main.HTTPException) as exc:
        await main.mobile_tesco_session(data, "fixture")
    assert exc.value.status_code == 422


async def test_no_identity_never_reaches_control(monkeypatch):
    handler = AsyncMock()
    monkeypatch.setattr(tc, "control", handler)
    with pytest.raises(main.HTTPException) as exc:
        await main.mobile_tesco_session({"action": "start"}, None)
    assert exc.value.status_code in (403, 503)
    handler.assert_not_called()


async def test_status_excludes_proof(tmp_path):
    async def callback(r, w):
        await r.readline()
        w.write(b'{"state":"owner","proof":"private","screen":"private"}\n')
        await w.drain()
        w.close()

    assert await tc.control("status", root=tmp_path) == {"state": "unavailable"}
    server = await asyncio.start_unix_server(callback, path=tmp_path / "control")
    async with server:
        assert await tc.control("status", root=tmp_path) == {"state": "owner"}
        tmp_path.chmod(0o755)
        assert await tc.control("status", root=tmp_path) == {"state": "unavailable"}


@pytest.mark.parametrize("action", ["status", "start", "release"])
async def test_operator_stop_survives_worker_exit(action, tmp_path, monkeypatch):
    monkeypatch.setenv("JARVIS_DATA_DIR", str(tmp_path))
    (tmp_path / "tesco-shopping.restricted").touch()
    proof = "a" * 48 if action == "release" else ""
    assert await tc.control(action, proof, root=tmp_path) == {"state": "restricted"}


async def test_stopped_worker_cannot_offer_a_stale_session(tmp_path, monkeypatch):
    from app.tesco_session import available

    monkeypatch.setenv("JARVIS_DATA_DIR", str(tmp_path))
    path = tmp_path / ("session-" + "b" * 32)
    server = await asyncio.start_unix_server(AsyncMock(), path=path)
    async with server:
        assert available(tmp_path) == path
        (tmp_path / "tesco-shopping.restricted").symlink_to(tmp_path / "missing")
        assert available(tmp_path) is None


async def test_stop_precedes_replacement_worker(tmp_path, monkeypatch):
    monkeypatch.setenv("JARVIS_DATA_DIR", str(tmp_path))
    connect = AsyncMock()
    monkeypatch.setattr(asyncio, "open_unix_connection", connect)
    server = await asyncio.start_unix_server(AsyncMock(), path=tmp_path / "control")
    async with server:
        (tmp_path / "tesco-shopping.restricted").touch()
        assert await tc.control("start", root=tmp_path) == {"state": "restricted"}
        connect.assert_not_called()
