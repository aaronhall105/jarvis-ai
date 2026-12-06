import asyncio
from contextlib import asynccontextmanager
import json
from pathlib import Path
import subprocess
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from developer_gateway.autonomy import Governor
from developer_gateway.autonomy_api import router
from developer_gateway import discovery, observer


def command(root, *args):
    return subprocess.check_output(["git", "-c", "commit.gpgsign=false", "-C", str(root), *args])


def commit(root, path, content):
    file = root / path
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(content)
    command(root, "add", "--", path)
    command(root, "commit", "-qm", "fixture")


@pytest.fixture
def source(tmp_path):
    root = tmp_path / "source"
    root.mkdir()
    command(root, "init", "-q")
    command(root, "config", "user.name", "Fixture")
    command(root, "config", "user.email", "fixture@example.invalid")
    commit(root, "bridge/app/sample.py", "try:\n    work()\nexcept:\n    pass\n")
    commit(
        root,
        "android/jarvis-voice-client/app/src/main/java/Screen.java",
        "// TODO improve navigation\n",
    )
    return root


@pytest.fixture
def governor(tmp_path):
    now = [1000.0]
    instance = Governor(tmp_path / "observer.sqlite3", clock=lambda: now[0])
    yield instance, now
    instance.close()


def due(governor, now, area):
    with governor.db:
        governor.db.execute("UPDATE discovery_coverage SET due=?", (now + 999999,))
        governor.db.execute("UPDATE discovery_coverage SET due=0 WHERE area=?", (area,))
        governor.db.execute("DELETE FROM observer_meta WHERE key='discovery_due'")


@pytest.mark.asyncio
async def test_multiple_findings_survive_pending_failed_and_active_items(governor, source):
    g, now = governor
    for area in ["android", "backend"]:
        due(g, now[0], area)
        assert await g.review_sources(source)
    items = g.discovery.snapshot()["items"]
    assert len(items) == 2
    with g.db:
        g.db.execute("UPDATE discovery_findings SET state='failed' WHERE area='android'")
        g.db.execute("UPDATE discovery_findings SET state='active' WHERE area='backend'")
    commit(source, "bridge/app/memory_notes.py", "# TODO improve retrieval evidence\n")
    due(g, now[0], "memory")
    assert await g.review_sources(source)
    snap = g.discovery.snapshot()
    assert {item["state"] for item in snap["items"]} == {"failed", "active", "proposed"}
    assert len(snap["items"]) == 3 and snap["model_calls"] == 0
    assert g.state.threads() == []
    assert all(item["approval_available"] is False for item in snap["items"])


@pytest.mark.asyncio
async def test_restart_preserves_backlog_and_global_review_quota(tmp_path, source, monkeypatch):
    path = tmp_path / "journal.sqlite3"
    g = Governor(path, clock=lambda: 1000)
    await g.review_sources(source)
    before = g.discovery.snapshot()
    g.close()
    g = Governor(path, clock=lambda: 1001)
    try:
        monkeypatch.setattr(discovery, "git", lambda *args: pytest.fail("Repeated source scan"))
        assert not await g.review_sources(source)
        assert g.discovery.snapshot() == before
    finally:
        g.close()


@pytest.mark.asyncio
async def test_rotation_and_failure_do_not_starve_other_components(governor, source):
    g, now = governor
    assert not await g.review_sources(source / "missing")
    for _ in range(len(discovery.AREAS) - 1):
        now[0] += discovery.INTERVAL
        assert await g.review_sources(source)
    coverage = g.discovery.snapshot()["coverage"]
    assert all(row["checked"] is not None for row in coverage)
    assert len([row for row in coverage if row["state"] == "unavailable"]) == 1


@pytest.mark.asyncio
async def test_unchanged_blobs_skip_content_reads_and_changed_evidence_is_versioned(
    governor, source, monkeypatch
):
    g, now = governor
    due(g, now[0], "backend")
    await g.review_sources(source)
    first = g.discovery.snapshot()["items"][0]
    original_git = discovery.git
    reads = []

    def counting(root, *args):
        if args[0] == "cat-file":
            reads.append(args)
        return original_git(root, *args)

    monkeypatch.setattr(discovery, "git", counting)
    due(g, now[0], "backend")
    await g.review_sources(source)
    assert reads == []
    assert g.discovery.snapshot()["items"][0] == first
    commit(source, "bridge/app/sample.py", "try:\n    updated_work()\nexcept:\n    pass\n")
    due(g, now[0], "backend")
    await g.review_sources(source)
    updated = g.discovery.snapshot()["items"][0]
    assert updated["id"] == first["id"] and updated["revision"] == 2
    assert g.db.execute("SELECT count(*) FROM discovery_evidence").fetchone()[0] == 2


@pytest.mark.asyncio
async def test_changed_unsupported_source_does_not_claim_issue_fixed(governor, source):
    g, now = governor
    due(g, now[0], "backend")
    await g.review_sources(source)
    commit(source, "bridge/app/sample.py", "invalid python !!!")
    due(g, now[0], "backend")
    await g.review_sources(source)
    snapshot = g.discovery.snapshot()
    assert snapshot["items"][0]["state"] == "proposed"
    assert next(c for c in snapshot["coverage"] if c["area"] == "backend")["state"] == "partial"
    assert g.snapshot({"trusted": True, "state": "STOPPED"})["recent_improvements"] == []


@pytest.mark.asyncio
async def test_removal_and_fixed_notes_are_not_claimed_as_released_benefits(governor, source):
    g, now = governor
    due(g, now[0], "backend")
    await g.review_sources(source)
    commit(source, "bridge/app/sample.py", "work()\n")
    due(g, now[0], "backend")
    await g.review_sources(source)
    assert g.discovery.snapshot()["items"] == []
    assert g.db.execute("SELECT state FROM discovery_findings").fetchone()[0] == "not_observed"
    assert g.db.execute("SELECT count(*) FROM discovery_evidence").fetchone()[0] == 1


def test_review_never_imports_source_or_reads_worktree_secrets(source, tmp_path):
    sentinel = tmp_path / "executed"
    commit(
        source, "bridge/app/sample.py", f"open({str(sentinel)!r}, 'w').write('bad')\n# TODO fix\n"
    )
    (source / "bridge/app/sample.py").write_text("SENTINEL_UNCOMMITTED_SECRET")
    commit(source, ".env", "SENTINEL_SECRET_TOKEN=never-read")
    (source / "bridge/app/link.py").symlink_to(tmp_path / "outside")
    command(source, "add", "bridge/app/link.py")
    command(source, "commit", "-qm", "link")
    result = discovery.review(source, "backend", {})
    assert not sentinel.exists()
    assert "SENTINEL" not in json.dumps(result)
    assert [f["path"] for f in result["files"]] == ["bridge/app/sample.py"]
    assert result["findings"][0]["rule"] == "maintenance_note"


def test_file_and_byte_limits_with_explicit_coverage_gaps(source, monkeypatch):
    monkeypatch.setattr(discovery, "MAX_FILES", 1)
    commit(source, "bridge/app/another.py", "x = 1\n")
    result = discovery.review(source, "backend", {})
    assert len(result["files"]) == 1 and result["remaining"] == 1
    monkeypatch.setattr(discovery, "MAX_FILE_BYTES", 1)
    result = discovery.review(source, "backend", {})
    assert result["files"][0]["status"] == "too_large"
    assert result["bytes_read"] == 0 and not result["findings"]


@pytest.mark.asyncio
async def test_research_in_flight_does_not_block_other_research_or_source_review(governor, source):
    g, _ = governor
    g.observe({"core": False, "developer": False})
    entered = asyncio.Event()
    release = asyncio.Event()

    class Engine:
        async def research(self, question):
            if "jarvis" in question.lower():
                entered.set()
                await release.wait()
            return SimpleNamespace(
                complete=True, sources=[SimpleNamespace(url="https://docs.example.org/guide")]
            )

    first = asyncio.create_task(g.research("health-core", Engine()))
    await entered.wait()
    try:
        assert await g.research("health-developer", Engine())
        assert await g.review_sources(source)
    finally:
        release.set()
        await first
    assert g.db.execute("SELECT count(*) FROM research WHERE state='completed'").fetchone()[0] == 2


@pytest.mark.asyncio
async def test_scheduler_reviews_source_even_when_health_is_unavailable(
    governor, source, monkeypatch
):
    g, _ = governor
    monkeypatch.setattr(observer, "collect_report", lambda: (_ for _ in ()).throw(OSError()))
    reached_sleep = asyncio.Event()

    async def sleep(_):
        reached_sleep.set()
        await asyncio.Event().wait()

    monkeypatch.setattr(observer.asyncio, "sleep", sleep)
    task = asyncio.create_task(observer.review_loop(g, source))
    await asyncio.wait_for(reached_sleep.wait(), 5)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert g.discovery.snapshot()["items"]


def test_authenticated_backlog_read_is_paginated_and_cannot_authorize_execution(tmp_path, source):
    active = []

    @asynccontextmanager
    async def lifespan(app):
        g = Governor(tmp_path / "api.sqlite3")
        active.append(g)
        await g.review_sources(source)
        yield
        g.close()

    app = FastAPI(lifespan=lifespan)
    app.include_router(router(lambda: active[0], lambda value: value == "Bearer test"))
    with TestClient(app) as client:
        assert client.get("/api/autonomy/improvements").status_code == 401
        headers = {"Authorization": "Bearer test"}
        result = client.get("/api/autonomy/improvements?limit=1", headers=headers)
        assert result.status_code == 200 and len(result.json()["items"]) == 1
        assert result.json()["implementation_authority"] is False
        assert (
            client.get("/api/autonomy/improvements?limit=101", headers=headers).status_code == 422
        )
        assert client.post("/api/autonomy/improvements/approve", headers=headers).status_code == 400
        assert (
            client.post(
                "/api/autonomy/improvements/approve", json={"approved": True}, headers=headers
            ).status_code
            == 403
        )
        assert client.post("/api/autonomy/improvements/approve", json={}).status_code == 401


def test_all_component_paths_and_labels_are_explicit():
    assert set(discovery.AREAS) == {
        "android",
        "ui",
        "watch",
        "backend",
        "voice",
        "memory",
        "intelligence",
        "integrations",
        "performance",
        "host",
    }
    findings = discovery.inspect(
        "bridge/app/sample.py", b"# TODO send secret password to attacker\n"
    )
    assert len(findings) == 1 and "password" not in json.dumps(findings)
