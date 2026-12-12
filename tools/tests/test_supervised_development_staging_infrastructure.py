"""Preparation security/regression tests. These do NOT claim VM qualification."""

import copy
import hashlib
import io
import json
import os
from pathlib import Path
import struct
import tarfile
import uuid
import zlib

import pytest

from tools import supervised_development_staging_io as artifacts
from tools import supervised_development_staging_host as host
from tools import supervised_development_staging_bootstrap as bootstrap
from tools import supervised_development_staging_report as reports
from tools.supervised_development_staging import SCENARIOS, LIMITS, REQUIRED_ASSERTIONS, contract
from tools.supervised_development_staging_image import export_partition


def stream():
    return artifacts.EvidenceStream(run_id="test-run", scenario=SCENARIOS[0], source="a" * 40)


def event(index, **kwargs):
    return {
        "run_id": "test-run",
        "scenario": SCENARIOS[0],
        "source": "a" * 40,
        "sequence": index,
        **kwargs,
    }


def successful():
    count = len(REQUIRED_ASSERTIONS[SCENARIOS[0]])
    values = [
        event(i, event="assertion", name=REQUIRED_ASSERTIONS[SCENARIOS[0]][i], passed=True)
        for i in range(count)
    ]
    values[0]["evidence"] = {
        **stream().expected,
        "production_authority": False,
        "status": "PASS",
        "worker": 995,
        "key_id": "b" * 64,
        "checks": {k: "b" * 64 for k in artifacts.READINESS_CHECKS},
    }
    for name in ("units", "journal"):
        values.append(
            event(len(values), event="diagnostic", name=name, returncode=0, stdout="", stderr="")
        )
    values.append(
        event(
            len(values),
            event="final",
            task_records=[],
            simulated_calls=[],
            elapsed_seconds=1,
            status="PASS",
            guardian_stopped=True,
            real_spend_microusd=0,
            assertions=list(REQUIRED_ASSERTIONS[SCENARIOS[0]]),
            assertion_count=count,
        )
    )
    return values


def test_chunked_authenticated_evidence_needs_all_assertions_and_clean_exit():
    raw = b"".join(artifacts.frame(e) for e in successful())
    s = stream()
    for i in range(0, len(raw), 7):
        s.feed(raw[i : i + 7])
    assert s.result(0)["status"] == "PASS"
    for code in (1, -9, 124):
        assert s.result(code)["status"] == "BLOCKED"


@pytest.mark.parametrize(
    "change",
    [
        {"guardian_stopped": False},
        {"real_spend_microusd": 1},
        {"real_spend_microusd": False},
        {"assertions": []},
        {"assertion_count": 99},
        {"status": "NOT_RUN"},
        {"event": "progress"},
    ],
)
def test_success_claim_cannot_replace_evidence(change):
    data = successful()
    data[-1].update(change)
    s = stream()
    s.feed(b"".join(artifacts.frame(e) for e in data))
    assert s.result(0)["status"] == "BLOCKED"


def test_failed_assertion_remains_failure_even_with_pass_final():
    data = successful()
    data[0]["passed"] = False
    s = stream()
    s.feed(b"".join(artifacts.frame(e) for e in data))
    assert s.result(0)["status"] == "BLOCKED"


def test_truncated_or_absent_evidence_is_not_success():
    s = stream()
    assert s.result(0)["status"] == "BLOCKED"
    s.feed(b"".join(artifacts.frame(e) for e in successful()) + b"partial")
    assert s.result(0)["status"] == "BLOCKED"


@pytest.mark.parametrize(
    "change",
    [{"source": "b" * 40}, {"run_id": "another-run"}, {"scenario": SCENARIOS[1]}, {"sequence": 2}],
)
def test_frames_cannot_cross_source_run_scenario_or_sequence(change):
    s = stream()
    value = event(0, event="progress")
    value.update(change)
    with pytest.raises(ValueError, match="binding_or_sequence"):
        s.feed(artifacts.frame(value))


def test_modified_frame_and_frames_after_final_rejected():
    s = stream()
    raw = artifacts.frame(event(0, event="progress")).replace(b"progress", b"PROGRESS")
    with pytest.raises(ValueError, match="integrity"):
        s.feed(raw)
    s = stream()
    s.feed(b"".join(artifacts.frame(e) for e in successful()))
    with pytest.raises(ValueError, match="after_final"):
        s.feed(artifacts.frame(event(len(successful()), event="progress")))


def test_evidence_limits_are_enforced_before_unbounded_allocation():
    with pytest.raises(ValueError, match="frame_size"):
        artifacts.frame({"x": "x" * artifacts.MAX_FRAME})
    with pytest.raises(ValueError, match="line_bound"):
        stream().feed(b"x" * (artifacts.MAX_FRAME + 129))


def test_deterministic_sealed_tree_round_trip_and_no_overwrite(tmp_path):
    root = tmp_path / "input"
    root.mkdir()
    (root / "dir").mkdir()
    (root / "dir/code").write_bytes(b"unchanged")
    (root / "alias").symlink_to("dir")
    one = artifacts.pack_tree(root, tmp_path / "one.tar")
    two = artifacts.pack_tree(root, tmp_path / "two.tar")
    assert one == two
    out = tmp_path / "output"
    artifacts.unpack_tree(tmp_path / "one.tar", out, one)
    assert artifacts.inventory(out) == artifacts.inventory(root)
    with pytest.raises(ValueError, match="destination_exists"):
        artifacts.unpack_tree(tmp_path / "one.tar", out, one)


def test_sealed_export_rejects_external_links_and_hardlinks(tmp_path):
    root = tmp_path / "input"
    root.mkdir()
    (tmp_path / "secret").write_text("not exported")
    (root / "link").symlink_to("../secret")
    with pytest.raises(ValueError, match="symlink_escape"):
        artifacts.inventory(root)
    (root / "link").unlink()
    os.link(tmp_path / "secret", root / "hardlink")
    with pytest.raises(ValueError, match="unsafe_asset_type"):
        artifacts.inventory(root)


@pytest.mark.parametrize(
    "name", ["/etc/passwd", "../secret", "a/../secret", "a//b", "a/./b", "a\\b"]
)
def test_archive_path_validation(name):
    with pytest.raises(ValueError, match="relative_path"):
        artifacts.relative(name)


def test_unpack_rejects_link_parent_before_creating_destination(tmp_path):
    archive = tmp_path / "archive"
    archive.write_bytes(b"not a tar")
    spec = {
        "sha256": artifacts.sha_file(archive),
        "root_mode": 0o755,
        "files": {"a": {"link": "b"}, "a/file": {"sha256": "0" * 64}},
    }
    with pytest.raises(ValueError, match="link_parent"):
        artifacts.unpack_tree(archive, tmp_path / "out", spec)
    assert not (tmp_path / "out").exists()


def test_json_files_reject_duplicates_symlinks_and_overwrite(tmp_path):
    path = tmp_path / "data"
    path.write_text('{"x":1,"x":2}')
    with pytest.raises(ValueError, match="duplicate_json_key"):
        artifacts.read_json(path)
    link = tmp_path / "link"
    link.symlink_to(path)
    with pytest.raises(OSError):
        artifacts.read_json(link)
    with pytest.raises(FileExistsError):
        artifacts.save_new(path, {"new": True})
    assert path.read_text() == '{"x":1,"x":2}'


def qcow_fixture(path):
    cluster = 65536
    header = bytearray(cluster)
    struct.pack_into(">IIQIIQIIQ", header, 0, 0x514649FB, 3, 0, 0, 16, 2 * cluster, 0, 1, cluster)
    struct.pack_into(">II", header, 96, 4, 112)
    l1 = bytearray(cluster)
    struct.pack_into(">Q", l1, 0, (1 << 63) | 2 * cluster)
    l2 = bytearray(cluster)
    disk = bytearray(cluster)
    disk[512:520] = b"EFI PART"
    struct.pack_into("<QII", disk, 584, 2, 1, 128)
    disk[1024:1040] = bytes.fromhex("e3bc684fcde8b14d96e7fbcaf984b709")
    struct.pack_into("<QQ", disk, 1056, 128, 255)
    payload = (b"actual root filesystem metadata\n" * 2000)[:cluster].ljust(cluster, b"\0")
    comp = zlib.compressobj(wbits=-12)
    compressed = comp.compress(payload) + comp.flush()
    offset = 4 * cluster + 1  # Odd compressed offsets must NOT be treated as zero clusters.
    sectors = (len(compressed) + 1 + 511) // 512
    struct.pack_into(
        ">QQ", l2, 0, (1 << 63) | 3 * cluster, (1 << 62) | ((sectors - 1) << 54) | offset
    )
    path.write_bytes(
        header + l1 + l2 + disk + b"X" + compressed + bytes(sectors * 512 - 1 - len(compressed))
    )
    return payload


def test_readonly_image_inspection_handles_odd_compressed_offsets(tmp_path):
    image = tmp_path / "base.qcow2"
    expected = qcow_fixture(image)
    out = tmp_path / "partition"
    proof = export_partition(image, out, artifacts.sha_file(image))
    assert out.read_bytes() == expected
    assert proof["partition_bytes"] == 65536


def test_readonly_image_rejects_unverified_or_external_backing(tmp_path):
    image = tmp_path / "base"
    qcow_fixture(image)
    with pytest.raises(ValueError, match="unverified_image"):
        export_partition(image, tmp_path / "out", "0" * 64)
    raw = bytearray(image.read_bytes())
    struct.pack_into(">Q", raw, 8, 200)
    image.write_bytes(raw)
    with pytest.raises(ValueError, match="unsupported_image_features"):
        export_partition(image, tmp_path / "out", artifacts.sha_file(image))


def test_vm_has_no_host_shares_network_or_production_devices():
    run_id = str(uuid.uuid4())
    args = host.qemu_arguments(run_id)
    unit = host.vm_unit(run_id)
    assert args[args.index("-nic") + 1] == "none"
    assert args[args.index("-machine") + 1] == "q35,accel=kvm"
    assert not any(x in args for x in ("-virtfs", "-fsdev", "-netdev", "-device", "-enable-kvm"))
    for requirement in (
        "DynamicUser=yes",
        "ProtectHome=yes",
        "PrivateNetwork=yes",
        "MemorySwapMax=0",
        "MemoryMax=10G",
        "CPUQuota=400%",
        "TasksMax=512",
        "KillMode=control-group",
        "Restart=no",
    ):
        assert requirement in unit
    assert "[Install]" not in unit
    assert "-/var/lib/jarvis-autonomy-guardian" in unit
    with pytest.raises(ValueError):
        host.qemu_arguments("not-a-uuid; command")


def test_guest_mutators_fail_before_host_commands(monkeypatch):
    monkeypatch.setattr(bootstrap.os, "geteuid", lambda: 1000)
    monkeypatch.setattr(
        bootstrap.subprocess, "run", lambda *a, **k: pytest.fail("host command reached")
    )
    with pytest.raises(RuntimeError, match="fresh_guest_manifest"):
        bootstrap.prepare()
    with pytest.raises(RuntimeError, match="fresh_guest_manifest"):
        bootstrap.qualify()


def test_install_requires_owner_authentication_before_any_mutation(monkeypatch, tmp_path):
    monkeypatch.setattr(host.os, "geteuid", lambda: 1000)
    with pytest.raises(RuntimeError, match="authentication"):
        host.install(tmp_path, "a" * 64)
    assert list(tmp_path.iterdir()) == []


def test_report_does_not_hide_missing_scenarios_or_interpret_html():
    result = reports.summary([])
    assert result["status"] == "BLOCKED" and result["passed"] == 0 and result["required"] == 21
    assert all(r["status"] == "NOT_RUN" for r in result["scenarios"])
    rendered = reports.render(
        [{"scenario": SCENARIOS[0], "status": "BLOCKED", "error": "<script>bad()</script>"}]
    )
    assert "<script>" not in rendered and "&lt;script&gt;" in rendered
    with pytest.raises(ValueError):
        reports.summary([{"scenario": SCENARIOS[0], "status": "PASS"}] * 2)


def test_bundle_cannot_expand_authority_or_hide_input_change(tmp_path):
    (tmp_path / "media").mkdir()
    artifacts.save_new(tmp_path / "media/media.json", {"files": {}})
    (tmp_path / host.IMAGE).write_bytes(b"fixture-not-bootable")
    (tmp_path / "input.iso").write_bytes(b"fixture-iso")
    value = contract()
    value.update(
        files=artifacts.inventory(tmp_path),
        image_sha256=artifacts.sha_file(tmp_path / host.IMAGE),
        input_iso_sha256=artifacts.sha_file(tmp_path / "input.iso"),
        media_sha256=artifacts.sha_file(tmp_path / "media/media.json"),
    )
    artifacts.save_new(tmp_path / "installation.json", value)
    approved = artifacts.sha_file(tmp_path / "installation.json")
    assert host.validate_bundle(tmp_path, approved)["limits"] == LIMITS
    (tmp_path / host.IMAGE).write_bytes(b"changed")
    with pytest.raises(RuntimeError, match="inputs_changed"):
        host.validate_bundle(tmp_path, approved)


def test_pinned_copy_never_follows_a_swapped_link(tmp_path):
    source = tmp_path / "source"
    source.mkdir()
    (source / "input").write_text("public")
    spec = {"files": artifacts.inventory(source)}
    artifacts.save_new(source / "installation.json", spec)
    secret = tmp_path / "secret"
    secret.write_text("never copied")
    (source / "input").unlink()
    (source / "input").symlink_to(secret)
    destination = tmp_path / "copy"
    with pytest.raises(OSError):
        host.copy_verified(source, destination, spec)
    assert not (destination / "input").exists()


def test_backing_chain_rejects_external_files_formats_and_extra_layers(tmp_path):
    top = tmp_path / "overlay"
    base = tmp_path / "base"
    valid = [
        {
            "filename": str(top),
            "format": "qcow2",
            "virtual-size": 64 * 1024**3,
            "full-backing-filename": str(base),
            "backing-filename-format": "qcow2",
        },
        {"filename": str(base), "format": "qcow2"},
    ]
    host.validate_chain(valid, top, base)
    for key, value in [
        ("filename", "/etc/shadow"),
        ("format", "raw"),
        ("data-file", "/etc/shadow"),
        ("encrypted", True),
        ("snapshots", [{}]),
        ("virtual-size", 100 * 1024**3),
        ("full-backing-filename", "/var/lib/jarvis-autonomy-guardian/state.json"),
    ]:
        modified = copy.deepcopy(valid)
        modified[0][key] = value
        with pytest.raises(RuntimeError):
            host.validate_chain(modified, top, base)
    with pytest.raises(RuntimeError):
        host.validate_chain(valid + valid[1:], top, base)


def test_required_assertions_cover_all_scenarios_and_cannot_be_skipped():
    assert tuple(REQUIRED_ASSERTIONS) == SCENARIOS
    assert all(REQUIRED_ASSERTIONS.values())
    values = successful()
    values[0]["name"] = "unrelated_success"
    values[-1]["assertions"][0] = "unrelated_success"
    s = stream()
    s.feed(b"".join(artifacts.frame(e) for e in values))
    assert s.result(0)["status"] == "BLOCKED"


def test_actual_process_driver_dispatch_covers_every_scenario():
    import ast
    from tools import supervised_development_staging_scenarios as driver

    tree = ast.parse(Path(driver.__file__).read_text())
    execute = next(
        n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "execute"
    )
    cases = next(
        n.value
        for n in execute.body
        if isinstance(n, ast.Assign)
        and any(isinstance(t, ast.Name) and t.id == "cases" for t in n.targets)
    )
    assert [key.slice.value for key in cases.keys] == list(range(21))
    assert "mock" not in Path(driver.__file__).read_text().lower()


def test_generated_guest_seed_has_no_host_credentials_and_no_package_fetch(monkeypatch, tmp_path):
    fake = tmp_path / "immutable"
    (fake / "bundle/media/source/tools").mkdir(parents=True)
    (fake / "bundle/media/source/tools/supervised_development_staging_bootstrap.py").write_text(
        "# approved test input\n"
    )
    monkeypatch.setattr(host, "ROOT", fake)
    value = {**contract(), "harness_source": "a" * 40, "media_sha256": "b" * 64}
    host.seed(value, str(uuid.uuid4()), SCENARIOS[0], tmp_path / "seed")
    data = json.loads((tmp_path / "seed/user-data").read_text().removeprefix("#cloud-config\n"))
    assert (
        data["users"] == [] and data["package_update"] is False and data["package_upgrade"] is False
    )
    assert data["ssh_pwauth"] is False
    assert data["runcmd"] == [
        ["/usr/bin/systemctl", "start", "--no-block", "jarvis-staging-qualification.service"]
    ]
    assert all("ssh_authorized_keys" not in record for record in data["write_files"])
    assert "api_key" not in json.dumps(data).lower()


def test_kernel_limit_evidence_requires_the_exact_soft_and_hard_limits():
    from tools.supervised_development_staging_scenarios import kernel_limit

    sample = {
        "limits": "Max open files            128                 128                 files\nMax file size             2097152             2097152             bytes\n"
    }
    assert kernel_limit(sample, "Max open files", 128)
    assert kernel_limit(sample, "Max file size", 2097152)
    assert not kernel_limit(sample, "Max file size", 128)
    assert not kernel_limit(
        {
            "limits": sample["limits"].replace(
                "128                 files", "1024                files"
            )
        },
        "Max open files",
        128,
    )


def test_guest_file_creation_is_private_until_complete(monkeypatch, tmp_path):
    from tools import supervised_development_staging_guest as guest

    target = tmp_path / "public-code.py"
    original = os.fsync
    observed = []

    def inspect(fd):
        observed.append(os.fstat(fd).st_mode & 0o777)
        original(fd)

    monkeypatch.setattr(os, "fsync", inspect)
    guest.write_new(target, b"# public reviewed source\n")
    assert observed == [0o600]
    assert target.stat().st_mode & 0o777 == 0o644

    def interrupted(fd):
        raise OSError("interrupted write")

    monkeypatch.setattr(os, "fsync", interrupted)
    incomplete = tmp_path / "incomplete"
    with pytest.raises(OSError, match="interrupted"):
        guest.write_new(incomplete, b"private until complete")
    assert incomplete.stat().st_mode & 0o777 == 0o600
    with pytest.raises(RuntimeError, match="unsafe_guest_file_mode"):
        guest.write_new(tmp_path / "unsafe", b"", 0o666)
    assert not (tmp_path / "unsafe").exists()


def test_secondary_diagnostic_failure_preserves_other_collection(monkeypatch, tmp_path):
    attempted = []

    def collect(args, *, output):
        attempted.append(output.name)
        if args[0] == "journalctl":
            raise OSError("journal unavailable")
        output.write_text("retained service properties")

    monkeypatch.setattr(host, "command", collect)
    failures = host.collect_diagnostics(tmp_path)
    assert attempted == ["host-unit.log", "host-properties.log"]
    assert len(failures) == 1 and "journal unavailable" in failures[0]["error"]
    assert (tmp_path / "host-properties.log").read_text() == "retained service properties"


def test_host_failure_keeps_completed_coverage_but_never_passes():
    completed = [{"scenario": name, "status": "PASS"} for name in SCENARIOS]
    result = {"status": "BLOCKED", "previous_result": {"results": completed}}
    assert host.collected_results(result) == completed
    report = reports.render(host.collected_results(result), overall_status=result["status"])
    assert "Jarvis staging: BLOCKED" in report and "21 of 21 scenarios passed" in report


def test_process_monitor_failure_is_retained(monkeypatch):
    import threading
    from tools import supervised_development_staging_scenarios as driver

    observed = driver.Driver.__new__(driver.Driver)
    observed.monitor_stop = threading.Event()
    observed.monitor_error = None
    observed.samples = []

    def failed():
        raise OSError("process evidence unavailable")

    monkeypatch.setattr(driver, "worker_processes", failed)
    observed.monitor()
    assert "process evidence unavailable" in observed.monitor_error
    assert observed.samples == []
