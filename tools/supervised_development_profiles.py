"""Restricted profiles for the new grant protocol, not legacy permissions.

Selecting a profile is not readiness or admission. Mobile execution additionally
requires a separately provisioned, trusted offline verifier. Existing workers
continue to enforce their original Python-only policy.
"""

from tools.supervised_development_scope import editable_path

ANDROID = "android/jarvis-voice-client/"
PHONE = ANDROID + "app/src/main/"
WATCH = ANDROID + "wear/src/main/"

# Explicit presentation files only. No manifests, build logic, protocol, data
# storage, network, microphone, approval, update, or pinned screen sources.
MOBILE_PATHS = {
    "android-presentation-v1": frozenset(
        {
            PHONE + "java/com/aaron/jarvisvoice/ChatTextFormatter.java",
            PHONE + "java/com/aaron/jarvisvoice/TaskPresentation.java",
            PHONE + "res/values/colors.xml",
            PHONE + "res/values/styles.xml",
        }
    ),
    "watch-presentation-v1": frozenset(
        WATCH + "res/values/" + name for name in ("colors.xml", "styles.xml", "strings.xml")
    ),
}
CHECKS = {
    "python-v1": ("pytest", "ruff", "ruff_format", "bandit", "compile", "independent_review"),
    "android-presentation-v1": (
        "phone_tests",
        "watch_tests",
        "protocol_tests",
        "phone_lint",
        "watch_lint",
        "unsigned_phone_build",
        "unsigned_watch_build",
        "product_baseline",
        "independent_review",
    ),
    "watch-presentation-v1": (
        "phone_tests",
        "watch_tests",
        "protocol_tests",
        "phone_lint",
        "watch_lint",
        "unsigned_phone_build",
        "unsigned_watch_build",
        "product_baseline",
        "independent_review",
    ),
}


def profile_paths(profile: object, paths: object) -> bool:
    if (
        not isinstance(profile, str)
        or profile not in CHECKS
        or not isinstance(paths, list)
        or not 1 <= len(paths) <= 8
        or any(not isinstance(path, str) for path in paths)
        or len(set(paths)) != len(paths)
    ):
        return False
    if profile == "python-v1":
        return all(editable_path(path) and not path.startswith(ANDROID) for path in paths)
    return all(path in MOBILE_PATHS[profile] for path in paths)


# Separate verification-only allowance. It never extends provider-call admission.
MAX_MOBILE_VERIFICATION_SECONDS = 300


def verification_allowance(task) -> int:
    value = getattr(task, "verification_seconds", 0)
    if type(value) is not int or not 0 <= value <= MAX_MOBILE_VERIFICATION_SECONDS:
        raise ValueError("invalid_verification_allowance")
    if value and (getattr(task, "approval_version", 1) != 3 or task.profile not in MOBILE_PATHS):
        raise ValueError("invalid_verification_profile")
    return value


def execution_seconds(task) -> int:
    return task.deadline_seconds + verification_allowance(task)
