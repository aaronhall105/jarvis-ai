import copy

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
