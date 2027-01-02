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
