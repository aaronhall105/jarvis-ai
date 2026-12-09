"""No sudo or services in these tests; validate the authenticated procedure's bounds."""

import copy
import io
import json
from pathlib import Path
import tarfile

import pytest

from tools import supervised_development_qualification_host as host


def archive(files, *, kind=tarfile.REGTYPE):
    output = io.BytesIO()
    with tarfile.open(fileobj=output, mode="w") as stream:
        for name, raw in files.items():
            entry = tarfile.TarInfo(name)
            entry.type = kind
            entry.size = len(raw) if kind == tarfile.REGTYPE else 0
            entry.linkname = "/etc/passwd" if kind != tarfile.REGTYPE else ""
            stream.addfile(entry, io.BytesIO(raw) if entry.size else None)
    return output.getvalue()


def inputs():
    return {
        "source.bundle": b"bundle fixture",
        "retained.json": b"{}",
        "reviewed/tools/supervised_development_qualification.py": b"# fixture",
    }


def test_unpack_preserves_exact_bytes_and_read_only_inputs(tmp_path):
    files = inputs()
    host.unpack(archive(files), {"files": {k: host.digest(v) for k, v in files.items()}}, tmp_path)
    for name, raw in files.items():
        assert (tmp_path / name).read_bytes() == raw
        assert (tmp_path / name).stat().st_mode & 0o222 == 0


@pytest.mark.parametrize(
    "attack", ["parent", "absolute", "symlink", "hardlink", "digest", "extra", "missing"]
)
def test_archive_rejects_untrusted_inputs(tmp_path, attack):
    files = inputs()
    expected = {k: host.digest(v) for k, v in files.items()}
    kind = tarfile.REGTYPE
    if attack in ("parent", "absolute"):
        name = "../escaped" if attack == "parent" else "/escaped"
        files[name] = b"no"
        expected[name] = host.digest(b"no")
    elif attack == "symlink":
        kind = tarfile.SYMTYPE
    elif attack == "hardlink":
        kind = tarfile.LNKTYPE
    elif attack == "digest":
        files["retained.json"] = b"changed"
    elif attack == "extra":
        files["extra"] = b"extra"
    else:
        files.pop("retained.json")
    with pytest.raises(RuntimeError):
        host.unpack(archive(files, kind=kind), {"files": expected}, tmp_path)


def test_transient_unit_copies_production_restrictions_without_live_authority():
    args = host.unit_arguments(
        Path("/run/jarvis-pr169-qualification-test"), 995, 980, Path("/opt/sealed/bin/python")
    )
    properties = [args[i + 1] for i, arg in enumerate(args) if arg == "--property"]
    values = dict(value.split("=", 1) for value in properties)
    for name, expected in host.EXPECTED.items():
        if name != "CPUQuotaPerSecUSec":
            assert values[name] == expected
    assert values["CPUQuota"] == "400%"
    assert values["RuntimeMaxSec"] == "420"
    assert values["PrivateNetwork"] == "yes"
    assert values["ReadWritePaths"] == "/run/jarvis-pr169-qualification-test/output"
    assert "-/etc/jarvis-supervised-provider" in values["InaccessiblePaths"]
    assert "-/run/jarvis-autonomy-broker" in values["InaccessiblePaths"]
    assert "EnvironmentFile" not in values and "User" not in values
    assert "os.setgroups([]); os.setgid(gid); os.setuid(uid)" in host.DROP_CODE
    assert "execve" in host.DROP_CODE


def preservation_fixture(monkeypatch):
    state = {
        "guardian": {"state": "STOPPED"},
        "protected_files": {"config": "sha"},
        "reconciliation_receipts": {"receipts": "sha"},
        "guardian_audit": {"entries": 1, "tip_sha256": "tip"},
    }
    records = {
        "journal": {
            name: {"schema": "schema", "columns": ["body"], "records": [(1, "original")]}
            for name in ("audit", "calls", "development_reconciliations")
        },
        "absent": None,
    }
    monkeypatch.setattr(
        host, "read_regular", lambda *a, **k: json.dumps({"hash": "tip"}).encode() + b"\n"
    )
    return state, records


def test_legitimate_audit_append_preserves_all_original_evidence(monkeypatch):
    before, old = preservation_fixture(monkeypatch)
    current = copy.deepcopy(old)
    current["journal"]["audit"]["records"].append((2, "new audit"))
    result = host.preserved(before, before, old, current)
    assert result == {
        "original_records_preserved": True,
        "new_verified_audit_rows": {"journal:audit": 1},
    }


@pytest.mark.parametrize(
    "attack", ["edit", "delete", "spend", "receipt", "schema", "absent", "guardian", "config"]
)
def test_preservation_rejects_historical_or_authority_changes(monkeypatch, attack):
    before, old = preservation_fixture(monkeypatch)
    after, current = copy.deepcopy(before), copy.deepcopy(old)
    if attack == "edit":
        current["journal"]["audit"]["records"][0] = (1, "changed")
    elif attack == "delete":
        current["journal"]["calls"]["records"].clear()
    elif attack == "spend":
        current["journal"]["calls"]["records"].append((2, "new call"))
    elif attack == "receipt":
        current["journal"]["development_reconciliations"]["records"][0] = (1, "changed")
    elif attack == "schema":
        current["journal"]["audit"]["schema"] = "other"
    elif attack == "absent":
        current["absent"] = {}
    elif attack == "guardian":
        after["guardian"]["state"] = "ACTIVE"
    else:
        after["protected_files"]["config"] = "changed"
    with pytest.raises(RuntimeError):
        host.preserved(before, after, old, current)
