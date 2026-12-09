import copy
import itertools

import pytest

from tools.verify_activation_container import (
    VerificationError,
    environment,
    verify_environment,
    verify_source_view,
)


@pytest.fixture
def containers():
    before = {
        "Image": "sha256:fixture",
        "Config": {
            "Env": ["SETTING=fixture-value=with=equals", "EMPTY=", "MODE=production"],
            "User": "1000",
            "Entrypoint": ["python"],
            "Cmd": ["main.py"],
            "WorkingDir": "/app",
            "Healthcheck": {"Test": ["CMD", "true"]},
        },
        "HostConfig": {
            "Privileged": False,
            "ReadonlyRootfs": True,
            "NetworkMode": "jarvis_default",
            "Binds": ["/old:/host-code/jarvis:ro", "/data:/app/data:rw"],
        },
        "Mounts": [
            {
                "Destination": "/host-code/jarvis",
                "Type": "bind",
                "Source": "/old",
                "RW": False,
                "Propagation": "rprivate",
            },
            {
                "Destination": "/app/data",
                "Type": "bind",
                "Source": "/data",
                "RW": True,
                "Propagation": "rprivate",
            },
        ],
        "State": {"Health": {"Status": "healthy"}},
    }
    after = copy.deepcopy(before)
    after["Config"]["Env"].reverse()
    after["Mounts"][0]["Source"] = "/new"
    after["HostConfig"]["Binds"][0] = "/new:/host-code/jarvis:ro"
    return before, after


def check(pair):
    return verify_source_view(*pair, image="sha256:fixture", old="/old", new="/new")


def test_order_only_and_equals_in_values_preserve_meaning(containers):
    original = copy.deepcopy(containers)
    assert check(containers)["environment"] == {"equal": True, "entries": 3, "order_changed": True}
    assert containers == original


@pytest.mark.parametrize(
    "value", [None, {}, "A=B", [None], ["A"], ["=x"], ["A=x", "A=x"], ["A=x", "A=y"], ["A=x\x00"]]
)
def test_ambiguous_environment_fails_closed(value):
    with pytest.raises(VerificationError):
        environment(value)


@pytest.mark.parametrize(
    "value",
    [
        ["SETTING=changed"],
        [],
        ["SETTING=fixture-value=with=equals", "EMPTY=", "MODE=production", "EXTRA=x"],
    ],
)
def test_actual_changes_fail_without_exposing_values(containers, value):
    with pytest.raises(VerificationError) as error:
        verify_environment(containers[0]["Config"]["Env"], value)
    assert (
        "fixture-value" not in str(error.value)
        and "changed" not in str(error.value).split("values")[0]
    )


@pytest.mark.parametrize("field", ["User", "Entrypoint", "Cmd", "WorkingDir", "Healthcheck"])
def test_process_configuration_changes_rejected(containers, field):
    containers[1]["Config"][field] = "unexpected"
    with pytest.raises(VerificationError):
        check(containers)


@pytest.mark.parametrize(
    "field",
    [
        "Privileged",
        "ReadonlyRootfs",
        "CapAdd",
        "SecurityOpt",
        "NetworkMode",
        "Memory",
        "MemorySwap",
        "NanoCpus",
        "PidsLimit",
        "PidMode",
        "IpcMode",
        "UsernsMode",
        "CgroupnsMode",
        "PortBindings",
        "Devices",
        "DeviceRequests",
        "RestartPolicy",
    ],
)
def test_isolation_changes_rejected(containers, field):
    containers[1]["HostConfig"][field] = "unexpected"
    with pytest.raises(VerificationError):
        check(containers)


@pytest.mark.parametrize(
    "change", ["data", "writeable", "propagation", "duplicate", "image", "health", "missing_env"]
)
def test_mount_identity_integrity_and_health(containers, change):
    after = containers[1]
    if change == "data":
        after["Mounts"][1]["Source"] = "/different"
    elif change == "writeable":
        after["Mounts"][0]["RW"] = True
    elif change == "propagation":
        after["Mounts"][0]["Propagation"] = "shared"
    elif change == "duplicate":
        after["Mounts"].append(copy.deepcopy(after["Mounts"][0]))
    elif change == "image":
        after["Image"] = "different"
    elif change == "health":
        after["State"]["Health"]["Status"] = "unhealthy"
    else:
        del after["Config"]["Env"]
    with pytest.raises(VerificationError):
        check(containers)


def test_worker_cannot_edit_rollout_verifier_or_security_review_material():
    from tools.supervised_development_scope import editable_path
    from tools.supervised_development_profiles import profile_paths

    for path in (
        "tools/verify_activation_container.py",
        "tools/tests/test_activation_container_security.py",
        "docs/alpha52-activation-security.md",
    ):
        assert not editable_path(path)
        for profile in ("python-v1", "android-presentation-v1", "watch-presentation-v1"):
            assert not profile_paths(profile, [path])


def test_recorded_production_bind_order_and_all_permutations(containers):
    """Production was config,data,logs,source -> data,logs,source,config.

    Use sanitized paths and synthetic environment values; preserve the recorded
    declaration and effective-mount shapes. Never include credentials in fixtures.
    """
    before, after = containers
    for container in containers:
        source = container["Mounts"][0]
        data = container["Mounts"][1]
        others = [
            {**data, "Source": "/" + name, "Destination": "/app/" + name}
            for name in ("config", "logs")
        ]
        container["Mounts"] = [others[0], data, others[1], source]
        container["HostConfig"]["Binds"] = [
            row["Source"] + ":" + row["Destination"] + (":rw" if row["RW"] else ":ro")
            for row in container["Mounts"]
        ]
        container["HostConfig"]["Mounts"] = None
    declarations = after["HostConfig"]["Binds"][:]
    after["HostConfig"]["Binds"] = declarations[1:] + declarations[:1]
    after["Mounts"] = after["Mounts"][1:] + after["Mounts"][:1]
    original = copy.deepcopy(containers)
    assert check(containers)["mounts_preserved"]
    assert containers == original
    for order in itertools.permutations(declarations):
        after["HostConfig"]["Binds"] = list(order)
        assert check(containers)["mounts_preserved"]
    assert before == original[0]


@pytest.mark.parametrize("side", [0, 1])
@pytest.mark.parametrize(
    "value",
    [
        {},
        "not-a-list",
        [None],
        ["/data"],
        [":/app/data:rw"],
        ["/data:relative:rw"],
        ["/data:/app/../data:rw"],
        ["/data:/app//data:rw"],
        ["/data://app/data:rw"],
        ["/data:/app/data/:rw"],
        ["/data:/app/data:rw\x00"],
        ["/data:/app/data:rw:extra"],
        ["/data:/app/data:"],
        ["/data:/app/data:rw,ro"],
        ["/data:/app/data:rw,rw"],
        ["/data:/app/data:rw,,private"],
        ["/data:/app/data:rw", "/other:/app/data:rw"],
        ["/data:/app/data:rw", "/data:/app/data:rw"],
    ],
)
def test_bind_declaration_ambiguity_rejected_on_either_side(containers, side, value):
    containers[side]["HostConfig"]["Binds"] = value
    with pytest.raises(VerificationError):
        check(containers)


@pytest.mark.parametrize("change", ["source", "mode", "propagation", "missing", "extra"])
def test_real_bind_declaration_changes_rejected_even_when_effective_mounts_match(
    containers, change
):
    binds = containers[1]["HostConfig"]["Binds"]
    if change == "source":
        binds[1] = "/changed:/app/data:rw"
    elif change == "mode":
        binds[0] = "/new:/host-code/jarvis:rw"
    elif change == "propagation":
        binds[1] += ",rshared"
    elif change == "missing":
        binds.pop()
    else:
        binds.append("/extra:/extra:ro")
    with pytest.raises(VerificationError):
        check(containers)


def structured(containers):
    for container in containers:
        container["HostConfig"]["Binds"] = None
        container["HostConfig"]["Mounts"] = [
            {
                "Type": row["Type"],
                "Source": row["Source"],
                "Target": row["Destination"],
                "ReadOnly": not row["RW"],
                "BindOptions": {"Propagation": "rprivate"},
            }
            for row in container["Mounts"]
        ]
    containers[1]["HostConfig"]["Mounts"].reverse()


def test_structured_mount_order_is_not_configuration_drift(containers):
    structured(containers)
    original = copy.deepcopy(containers)
    assert check(containers)["mounts_preserved"]
    assert original == containers


@pytest.mark.parametrize("side", [0, 1])
@pytest.mark.parametrize(
    "change",
    ["duplicate", "cross_format", "invalid_boolean", "missing_target", "bad_source", "type"],
)
def test_structured_mount_ambiguity_never_collapses_into_equivalence(containers, side, change):
    structured(containers)
    host = containers[side]["HostConfig"]
    row = host["Mounts"][0]
    if change == "duplicate":
        host["Mounts"].append(copy.deepcopy(row))
    elif change == "cross_format":
        host["Binds"] = [row["Source"] + ":" + row["Target"] + ":ro"]
    elif change == "invalid_boolean":
        row["ReadOnly"] = 1
    elif change == "missing_target":
        del row["Target"]
    elif change == "bad_source":
        row["Source"] = None
    else:
        row["Type"] = None
    with pytest.raises(VerificationError):
        check(containers)


@pytest.mark.parametrize("change", ["options", "readonly", "source", "extra_field"])
def test_all_structured_mount_protection_fields_are_preserved(containers, change):
    structured(containers)
    row = containers[1]["HostConfig"]["Mounts"][0]
    if change == "options":
        row["BindOptions"]["Propagation"] = "rshared"
    elif change == "readonly":
        row["ReadOnly"] = not row["ReadOnly"]
    elif change == "source":
        row["Source"] = "/unexpected"
    else:
        row["Consistency"] = "cached"
    with pytest.raises(VerificationError):
        check(containers)


@pytest.mark.parametrize("value", [None, []])
def test_missing_null_and_empty_declaration_fields_remain_distinct(containers, value):
    containers[1]["HostConfig"]["Mounts"] = value
    with pytest.raises(VerificationError):
        check(containers)
