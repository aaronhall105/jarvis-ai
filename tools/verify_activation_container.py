"""Pure, fail-closed checks for an existing container's source-view refresh.

These functions never contact Docker, write state, or authorize a rollout.
Callers must retain both inspect documents privately before comparing them.
Environment values are never included in errors or returned evidence.
"""

from __future__ import annotations

import copy
from pathlib import PurePosixPath


class VerificationError(ValueError):
    pass


def environment(entries: object) -> dict[str, str]:
    """Order is immaterial only when every environment name is unambiguous."""
    if not isinstance(entries, list):
        raise VerificationError("Environment must be an explicit list")
    result = {}
    for entry in entries:
        if not isinstance(entry, str) or "=" not in entry or "\x00" in entry:
            raise VerificationError("Malformed environment entry")
        name, value = entry.split("=", 1)
        if not name or name in result:
            raise VerificationError("Empty or duplicate environment name")
        result[name] = value
    return result


def verify_environment(before: object, after: object) -> dict:
    old, new = environment(before), environment(after)
    if old != new:
        raise VerificationError("Backend environment names or values changed")
    return {"equal": True, "entries": len(old), "order_changed": before != after}


def _mounts(value: dict) -> dict:
    rows = value.get("Mounts")
    if not isinstance(rows, list):
        raise VerificationError("Mount inventory missing")
    result = {}
    for row in rows:
        if not isinstance(row, dict) or not all(
            key in row for key in ("Destination", "Type", "Source", "RW")
        ):
            raise VerificationError("Malformed mount inventory")
        destination = row["Destination"]
        if not isinstance(destination, str) or destination in result:
            raise VerificationError("Ambiguous mount destination")
        if type(row["RW"]) is not bool:
            raise VerificationError("Invalid mount access mode")
        # Include propagation, consistency and other engine-supplied protection fields.
        result[destination] = copy.deepcopy(row)
    return result


def _destination(value: object) -> str:
    if (
        not isinstance(value, str)
        or not value.startswith("/")
        or value.startswith("//")
        or "\x00" in value
        or ".." in value.split("/")
        or str(PurePosixPath(value)) != value
    ):
        raise VerificationError("Ambiguous mount declaration destination")
    return value


def _bind_declarations(value: object, old: str, new: str) -> dict | None:
    if value is None:
        return None
    if not isinstance(value, list):
        raise VerificationError("Malformed bind declarations")
    result = {}
    for row in value:
        if not isinstance(row, str) or "\x00" in row:
            raise VerificationError("Malformed bind declaration")
        parts = row.split(":")
        if len(parts) not in (2, 3) or not parts[0]:
            raise VerificationError("Malformed bind declaration")
        destination = _destination(parts[1])
        if destination in result:
            raise VerificationError("Duplicate bind declaration destination")
        if len(parts) == 3:
            modes = parts[2].split(",")
            if not all(modes) or len(set(modes)) != len(modes) or {"ro", "rw"} <= set(modes):
                raise VerificationError("Ambiguous bind declaration mode")
        if destination == "/host-code/jarvis" and parts[0] == old:
            if len(parts) != 3 or "ro" not in parts[2].split(","):
                raise VerificationError("Source view declaration must be read-only")
            parts[0] = new
        # Preserve every source/mode byte. Only the order of distinct declarations
        # is immaterial; do not normalize mode lists or discard duplicates.
        result[destination] = ":".join(parts)
    return result


def _structured_declarations(value: object, old: str, new: str) -> dict | None:
    if value is None:
        return None
    if not isinstance(value, list):
        raise VerificationError("Malformed structured mount declarations")
    result = {}
    for row in value:
        if not isinstance(row, dict) or not isinstance(row.get("Type"), str) or not row["Type"]:
            raise VerificationError("Malformed structured mount declaration")
        destination = _destination(row.get("Target"))
        if destination in result:
            raise VerificationError("Duplicate structured mount destination")
        if "ReadOnly" in row and type(row["ReadOnly"]) is not bool:
            raise VerificationError("Invalid declared mount access mode")
        if row["Type"] == "bind" and (
            not isinstance(row.get("Source"), str) or not row["Source"] or "\x00" in row["Source"]
        ):
            raise VerificationError("Invalid declared bind source")
        item = copy.deepcopy(row)
        if destination == "/host-code/jarvis" and item.get("Source") == old:
            if item["Type"] != "bind" or item.get("ReadOnly") is not True:
                raise VerificationError("Source view declaration must be a read-only bind")
            item["Source"] = new
        result[destination] = item
    return result


def _declarations(host: dict, old: str, new: str) -> dict:
    binds = _bind_declarations(host.get("Binds"), old, new)
    mounts = _structured_declarations(host.get("Mounts"), old, new)
    if set(binds or {}) & set(mounts or {}):
        raise VerificationError("Mount destination declared through both formats")
    if "/host-code/jarvis" not in (set(binds or {}) | set(mounts or {})):
        raise VerificationError("Source view mount declaration missing")
    # Retain missing/null/empty distinctions from the original integrity check.
    return {key: value for key, value in (("Binds", binds), ("Mounts", mounts)) if key in host}


def verify_source_view(before: dict, after: dict, *, image: str, old: str, new: str) -> dict:
    """Allow one read-only source change and ordering of unambiguous inventories."""
    if before.get("Image") != image or after.get("Image") != image:
        raise VerificationError("Backend image changed")
    expected = _mounts(before)
    source = expected.get("/host-code/jarvis")
    if not source or (source["Type"], source["Source"], source["RW"]) != ("bind", old, False):
        raise VerificationError("Unexpected predecessor source view")
    source["Source"] = new
    if expected != _mounts(after):
        raise VerificationError("Application mounts or protections changed")
    configs = [value.get("Config") for value in (before, after)]
    hosts = [value.get("HostConfig") for value in (before, after)]
    if not all(isinstance(value, dict) for value in configs + hosts):
        raise VerificationError("Container configuration missing")
    env = verify_environment(configs[0].get("Env"), configs[1].get("Env"))
    if _declarations(hosts[0], old, new) != _declarations(hosts[1], new, new):
        raise VerificationError("Backend mount declarations changed")
    for field in ("User", "Entrypoint", "Cmd", "WorkingDir", "Healthcheck"):
        if (
            field not in configs[0]
            or field not in configs[1]
            or configs[0][field] != configs[1][field]
        ):
            raise VerificationError("Backend configuration changed: " + field)
    for field in (
        "PortBindings",
        "Privileged",
        "CapAdd",
        "CapDrop",
        "Devices",
        "DeviceRequests",
        "SecurityOpt",
        "NetworkMode",
        "RestartPolicy",
        "ReadonlyRootfs",
        "PidMode",
        "IpcMode",
        "UsernsMode",
        "CgroupnsMode",
        "Memory",
        "MemorySwap",
        "NanoCpus",
        "PidsLimit",
    ):
        if (field in hosts[0]) != (field in hosts[1]):
            raise VerificationError("Backend isolation field missing: " + field)
        if hosts[0].get(field) != hosts[1].get(field):
            raise VerificationError("Backend isolation changed: " + field)
    if after.get("State", {}).get("Health", {}).get("Status") != "healthy":
        raise VerificationError("Backend health failed")
    return {"environment": env, "image_preserved": True, "mounts_preserved": True}
