"""Canonical non-privileged edit policy shared with the protected worker.

The installer copies this dependency-free module into the protected tools
package. Exact owner scope can narrow this policy, never enlarge it.
"""

import re
from pathlib import PurePosixPath

PROTECTED_PREFIXES = (
    ".",
    "data/",
    "logs/",
    "systemd/",
    "developer_gateway/",
    "updates/",
    "tools/autonomy_",
    "tools/supervised_development_",
    "tools/self_improvement",
    "tools/self_development",
    "tools/deploy_",
    "tools/install_",
    "tools/enroll_",
    "tools/artifact_signing",
    "tools/publish_",
    "tools/generate_ota",
    "tools/verify_",
    "tools/check_",
    "tools/prepare_",
    "bridge/app/main.py",
    "bridge/app/config.py",
    "bridge/app/admin_engine.py",
    "bridge/app/self_improvement.py",
    "bridge/app/development_scope.py",
    "bridge/app/development_requests.py",
    "docs/JARVIS_PRODUCT_BASELINE.json",
    "docs/releases/",
)
PROTECTED_WORDS = re.compile(
    r"(?:^|[/_.-])(?:auth(?:entication|orization)?|security|secrets?|credentials?|passwords?|"
    r"tokens?|signing|keystore|guardian|broker|policy|policies|deploy(?:ment)?|sudoers|"
    r"permissions?|approvals?|patch_validation)(?:$|[/_.-])",
    re.I,
)


def editable_path(value: object) -> bool:
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_./-]{1,240}", value):
        return False
    if value.startswith(PROTECTED_PREFIXES) or PROTECTED_WORDS.search(value):
        return False
    parts = value.split("/")
    if any(part in {"", ".", ".."} or part.startswith(".") for part in parts):
        return False
    path = PurePosixPath(value)
    if path.is_absolute() or str(path) != value:
        return False
    if path.name.startswith(("docker-compose.", "compose.")) or path.name in {
        "conftest.py",
        "sitecustomize.py",
        "usercustomize.py",
        "pytest.ini",
        "setup.cfg",
        "ruff.toml",
    }:
        return False
    if path.name in {
        "Dockerfile",
        "docker-compose.yml",
        "compose.yml",
        "requirements.txt",
        "pyproject.toml",
    }:
        return False
    return path.suffix in {".py", ".pyi", ".toml", ".yaml", ".yml", ".json", ".md"}


# Separate, explicitly selected bounded presentation profiles. Legacy editable_path
# is intentionally unchanged; no old approval gains access to Android or Watch.
_MOBILE_ROOT = "android/jarvis-voice-client/"
MOBILE_PRESENTATION_PATHS = {
    "android-presentation-v1": frozenset(
        _MOBILE_ROOT + path
        for path in (
            "app/src/main/java/com/aaron/jarvisvoice/ChatTextFormatter.java",
            "app/src/main/java/com/aaron/jarvisvoice/TaskPresentation.java",
            "app/src/main/res/values/colors.xml",
            "app/src/main/res/values/styles.xml",
        )
    ),
    "watch-presentation-v1": frozenset(
        _MOBILE_ROOT + path
        for path in (
            "wear/src/main/res/values/colors.xml",
            "wear/src/main/res/values/styles.xml",
            "wear/src/main/res/values/strings.xml",
        )
    ),
}


def bounded_presentation_paths(profile: str, paths: object) -> bool:
    return (
        isinstance(profile, str)
        and profile in MOBILE_PRESENTATION_PATHS
        and isinstance(paths, list)
        and 1 <= len(paths) <= 8
        and all(
            isinstance(path, str) and path in MOBILE_PRESENTATION_PATHS[profile] for path in paths
        )
        and len(paths) == len(set(paths))
    )
