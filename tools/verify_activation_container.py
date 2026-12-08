"""Pure, fail-closed checks for an existing container's source-view refresh.

These functions never contact Docker, write state, or authorize a rollout.
Callers must retain both inspect documents privately before comparing them.
Environment values are never included in errors or returned evidence.
"""

from __future__ import annotations

import copy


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


def verify_source_view(before: dict, after: dict, *, image: str, old: str, new: str) -> dict:
    """Allow precisely one read-only bind-source change and environment ordering."""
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
        "Binds",
        "Mounts",
    ):
        # Binds/Mounts also encode the single permitted source substitution.
        left, right = copy.deepcopy(hosts[0].get(field)), hosts[1].get(field)
        if (field in hosts[0]) != (field in hosts[1]):
            raise VerificationError("Backend isolation field missing: " + field)
        if field == "Binds" and isinstance(left, list):
            left = [
                new + row[len(old) :] if row.startswith(old + ":/host-code/jarvis:") else row
                for row in left
            ]
        if field == "Mounts" and isinstance(left, list):
            for row in left:
                if row.get("Target") == "/host-code/jarvis" and row.get("Source") == old:
                    row["Source"] = new
        if left != right:
            raise VerificationError("Backend isolation changed: " + field)
    if after.get("State", {}).get("Health", {}).get("Status") != "healthy":
        raise VerificationError("Backend health failed")
    return {"environment": env, "image_preserved": True, "mounts_preserved": True}
