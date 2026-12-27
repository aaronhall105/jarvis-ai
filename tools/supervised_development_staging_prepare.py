"""Build an immutable staging installation request without administrator access."""

from __future__ import annotations

import argparse
import json
import hashlib
import os
import stat
import errno
import base64
from pathlib import Path
import shutil
import subprocess
import tarfile
import tempfile
import re

from tools.supervised_development_staging import CANONICAL_SOURCE, CANDIDATE_SOURCE, contract
from tools.supervised_development_staging_io import (
    inventory,
    pack_tree,
    read_json,
    save_new,
    sha_file,
)

ROOT = Path(__file__).resolve().parents[1]
PYTHON_ROOT = Path("/opt/jarvis-supervised-worker-96473465024dd9311dd5")
MOBILE_ROOT = Path("/opt/jarvis-supervised-mobile-v1")
PRODUCTION_REPOSITORY = "file:///home/aaron/jarvis-unified-production-worktree"
IMAGE = "ubuntu-26.04-server-cloudimg-amd64.img"


def offline_guest_closure(image, digest, packages, evidence):
    from tools.supervised_development_staging_image import export_partition
    from tools.supervised_development_staging_bootstrap import (
        package_state,
        changes,
    )

    with tempfile.TemporaryDirectory(prefix="jarvis-authenticated-image-") as temporary:
        partition = Path(temporary) / "root.raw"
        partition_proof = export_partition(image, partition, digest)
        status = evidence / "guest-image-status"
        with status.open("xb") as output:
            p = subprocess.run(
                ["debugfs", "-R", "cat /var/lib/dpkg/status", str(partition)],
                stdout=output,
                stderr=subprocess.PIPE,
                text=True,
                check=True,
                timeout=60,
            )
        if not status.read_text().startswith("Package: "):
            raise RuntimeError("authenticated_guest_status_missing:" + p.stderr[-2000:])
        pins = {}
        for path in packages:
            name = subprocess.check_output(
                ["dpkg-deb", "-f", str(path), "Package"], text=True
            ).strip()
            version = subprocess.check_output(
                ["dpkg-deb", "-f", str(path), "Version"], text=True
            ).strip()
            if name in pins:
                raise RuntimeError("duplicate_guest_package")
            pins[name] = version
        required_tools = [
            "/usr/sbin/depmod",
            "/usr/bin/dracut",
            "/usr/sbin/update-grub",
            "/usr/bin/linux-update-symlinks",
            "/usr/bin/dpkg-trigger",
            "/usr/bin/run-parts",
            "/usr/bin/deb-systemd-invoke",
            "/usr/bin/perl",
            "/usr/bin/cloud-init",
            "/usr/bin/apt-config",
            "/usr/bin/systemd-sysusers",
            "/etc/kernel/postinst.d/dracut",
            "/etc/kernel/postinst.d/zz-update-grub",
            "/usr/sbin/dpkg-preconfigure",
        ]
        for tool in required_tools:
            info = subprocess.check_output(
                ["debugfs", "-R", "stat " + tool, str(partition)],
                stderr=subprocess.PIPE,
                text=True,
                timeout=10,
            )
            if not re.match(
                r"Inode: [0-9]+ +Type: (regular|symlink) +Mode: +0[57][0-7][0-7]", info
            ):
                raise RuntimeError("missing_guest_maintainer_requirement:" + tool)
        initial = package_state(status.read_text())
        expected = changes(initial, pins)
        from tools.supervised_development_staging_apt import check_cloud_schema, trace_closure

        check_cloud_schema(partition, evidence)
        archives, codes = trace_closure(
            partition, status, packages, pins, expected, evidence, Path(temporary)
        )
        save_new(
            evidence / "guest-plan.json",
            {
                "initial": initial,
                "archives": archives,
                "pins": pins,
                "changes": expected,
                "required_tools": required_tools,
                "image_sha256": digest,
            },
        )
        save_new(
            evidence / "authenticated-guest-closure.json",
            {
                "partition": partition_proof,
                "status_sha256": sha_file(status),
                "packages": pins,
                "repository_sources": [],
                "simulation_exit": codes["simulation"],
                "handoff_exit": codes["handoff"],
            },
        )
        return pins


def write_diagnostic_launcher(bundle, manifest):
    return write_launcher(bundle, manifest, diagnostic=True)


def write_launcher(bundle, manifest, *, diagnostic):
    """Keep the launcher outside the inventory to avoid a circular digest."""
    archive = bundle / "harness-source.tar"
    template = (
        bundle / "media/source/tools/supervised_development_staging_launcher.py"
    ).read_text()
    label = "diagnostic" if diagnostic else "qualification"
    target = bundle.parent / (bundle.name + "-" + label + ".py")
    if not re.fullmatch(r"/[A-Za-z0-9_./-]+", str(bundle)) or bundle.resolve() != bundle:
        raise ValueError("unsafe_diagnostic_bundle_path")
    values = {
        "BUNDLE": str(bundle),
        "MANIFEST": manifest,
        "ARCHIVE": sha_file(archive),
        "SIZE": str(archive.stat().st_size),
        "LABEL": label,
        "OPERATION": "--diagnose" if diagnostic else "--install-and-qualify",
        "SUCCESS": "DIAGNOSTIC_COMPLETE" if diagnostic else "PASS",
        "RESULT": "STAGING_DIAGNOSTICS" if diagnostic else "STAGING_REBOOT_QUALIFICATION",
    }
    for name, replacement in values.items():
        key = "@" + name + "@"
        if key not in template:
            raise ValueError("missing_launcher_binding")
        template = template.replace(key, replacement)
    if not 0 < len(template.encode()) <= 65536:
        raise ValueError("launcher_size")
    compile(template, label + "-launcher", "exec")
    with target.open("x") as f:
        f.write(template)
        f.flush()
        os.fsync(f.fileno())
    return {"launcher": str(target), "launcher_sha256": sha_file(target)}


def prepare_snapshot(snapshot: Path) -> None:
    from tools.supervised_development_staging_lineage import BASELINE_TAG, REFERENCE, verify_lineage

    repository = PRODUCTION_REPOSITORY
    git_env = {
        "PATH": "/usr/bin:/bin",
        "LANG": "C.UTF-8",
        "HOME": "/nonexistent",
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": "/dev/null",
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_NO_REPLACE_OBJECTS": "1",
        "GIT_ALLOW_PROTOCOL": "file",
    }
    subprocess.run(
        [
            "git",
            "clone",
            "--depth=1",
            "--single-branch",
            "--no-tags",
            "--branch=jarvis/unified-production",
            repository,
            str(snapshot),
        ],
        check=True,
        capture_output=True,
        env=git_env,
    )
    subprocess.run(
        ["git", "-C", str(snapshot), "remote", "remove", "origin"],
        check=True,
        capture_output=True,
        env=git_env,
    )

    # Keep the exact public reference reachable across both --no-local clones.
    # This local lightweight ref has no signature, remote or release semantics.
    subprocess.run(
        [
            "git",
            "-C",
            str(snapshot),
            "fetch",
            "--depth=1",
            "--no-tags",
            "--no-write-fetch-head",
            repository,
            f"{REFERENCE}:{BASELINE_TAG}",
        ],
        env=git_env,
        check=True,
        capture_output=True,
        timeout=60,
    )

    def snapshot_git(*args):
        return subprocess.check_output(
            ["git", "-C", str(snapshot), *args], text=True, env=git_env
        ).strip()

    if (
        snapshot_git("rev-parse", "HEAD") != CANONICAL_SOURCE
        or snapshot_git("rev-list", "--count", "--all") != "2"
        or snapshot_git("remote")
        or snapshot_git("status", "--porcelain")
    ):
        raise RuntimeError("canonical_snapshot_source_changed")
    if snapshot_git("fsck", "--full", "--no-reflogs", "--unreachable"):
        raise RuntimeError("staging_unexpected_git_objects")
    if any(p.is_symlink() for p in snapshot.rglob("*")):
        raise RuntimeError("canonical_snapshot_symlink")
    verify_lineage(snapshot)
    # Exercise both transport hops. Missing objects must block packaging
    # before authentication, even if the first repository can resolve them.
    with tempfile.TemporaryDirectory(prefix="jarvis-lineage-") as tmp:
        sealed, candidate = Path(tmp) / "snapshot", Path(tmp) / "candidate"
        for original, target in ((snapshot, sealed), (sealed, candidate)):
            subprocess.run(
                [
                    "git",
                    "clone",
                    "--no-local",
                    "--no-hardlinks",
                    "--no-checkout",
                    str(original),
                    str(target),
                ],
                env=git_env,
                check=True,
                capture_output=True,
                timeout=60,
            )
            subprocess.run(
                ["git", "-C", str(target), "remote", "remove", "origin"],
                env=git_env,
                check=True,
                capture_output=True,
                timeout=10,
            )
            subprocess.run(
                ["git", "-C", str(target), "checkout", "--detach", CANONICAL_SOURCE],
                env=git_env,
                check=True,
                capture_output=True,
                timeout=10,
            )
            verify_lineage(target)
        verifier = "tools/verify_product_baseline.py"
        if (candidate / verifier).read_bytes() != (ROOT / verifier).read_bytes():
            raise RuntimeError("staging_verifier_drift")
        subprocess.run(
            ["/usr/bin/python3", "-I", "-B", verifier, "--skip-ref"],
            cwd=candidate,
            env=git_env,
            check=True,
            timeout=30,
            capture_output=True,
        )


def prepare(
    inputs: Path,
    destination: Path,
    *,
    continue_predecessor=False,
    diagnostic=False,
    mobile_only=False,
    disclose_missing_media=False,
):
    if mobile_only and not (diagnostic and continue_predecessor):
        raise ValueError("mobile_only_requires_diagnostic_continuation")
    if destination.exists():
        raise RuntimeError("preparation_destination_exists")
    status = subprocess.check_output(["git", "status", "--porcelain"], cwd=ROOT, text=True)
    if status:
        raise RuntimeError("commit_reviewable_harness_before_packaging")
    harness = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    changes = subprocess.check_output(
        ["git", "diff", "--name-only", CANDIDATE_SOURCE, harness], cwd=ROOT, text=True
    ).splitlines()
    if any(
        not (
            name.startswith("tools/supervised_development_staging")
            or name.startswith("tools/tests/test_supervised_development_staging")
            or name == "docs/jarvis-staging-qualification.md"
            or name.startswith("systemd/staging/")
        )
        for name in changes
    ):
        raise RuntimeError("unreviewed_nonstaging_source_difference")
    # Every production broker payload byte must remain the exact PR169 candidate.
    from tools.autonomy_broker_install import payload, MODULES

    for module in MODULES:
        name = "tools/" + module + ".py"
        expected_payload = subprocess.check_output(
            ["git", "show", CANDIDATE_SOURCE + ":" + name], cwd=ROOT
        )
        if (ROOT / name).read_bytes() != expected_payload:
            raise RuntimeError("production_payload_differs_from_candidate:" + name)
    destination.mkdir(mode=0o700)
    media = destination / "media"
    media.mkdir()
    source = media / "source"
    source.mkdir()
    archive = destination / "harness-source.tar"
    with archive.open("xb") as f:
        subprocess.run(["git", "archive", "--format=tar", harness], cwd=ROOT, stdout=f, check=True)
    with tarfile.open(archive) as t:
        # Git archive is generated from exact committed source; Python's data
        # filter rejects paths/links outside the new destination as a second gate.
        t.extractall(source, filter="data")
    if any(p.is_symlink() for p in source.rglob("*")):
        raise RuntimeError("source_archive_symlink")
    snapshot = media / "canonical-source"
    prepare_snapshot(snapshot)
    from tools.supervised_development_staging_assets import cloud_image, packages

    proof = {
        "version": 1,
        "image": cloud_image(
            inputs / "assets/image", [IMAGE, "ubuntu-26.04-server-cloudimg-amd64.manifest"]
        ),
        "packages": packages([inputs / "assets/host-debs", inputs / "assets/guest-debs"]),
    }
    for directory in ("host-debs", "guest-debs"):
        target = destination / directory if directory == "host-debs" else media / directory
        target.mkdir()
        for original in sorted((inputs / "assets" / directory).glob("*.deb")):
            item = proof["packages"][str(original)]
            if sha_file(original) != item["sha256"]:
                raise RuntimeError("authenticated_package_changed")
            shutil.copyfile(original, target / original.name)
    image = inputs / "assets/image" / IMAGE
    if sha_file(image) != proof["image"]["files"][IMAGE]["sha256"]:
        raise RuntimeError("authenticated_image_changed")
    shutil.copyfile(image, destination / IMAGE)
    # Preserve independent signed provenance for later re-verification.
    evidence = destination / "input-evidence"
    evidence.mkdir()
    for p in (inputs / "assets/image").iterdir():
        if p.name in (
            "SHA256SUMS",
            "SHA256SUMS.gpg",
            "ubuntu-26.04-server-cloudimg-amd64.manifest",
        ):
            shutil.copyfile(p, evidence / p.name)
    pins = offline_guest_closure(
        image,
        proof["image"]["files"][IMAGE]["sha256"],
        sorted((media / "guest-debs").glob("*.deb")),
        evidence,
    )
    save_new(media / "guest-pins.json", pins, mode=0o644)
    shutil.copyfile(evidence / "guest-plan.json", media / "guest-plan.json")
    save_new(evidence / "authenticated-inputs-v1.json", proof)
    for package in proof["packages"].values():
        for field in ("index", "release"):
            original = Path(package[field])
            target = evidence / original.name
            if not target.exists():
                shutil.copyfile(original, target)
    trees: dict[str, dict] = {}
    for name, root in (("python", PYTHON_ROOT), ("mobile", MOBILE_ROOT)):
        # Verify the protected inventory before exporting the public dependency
        # files. Neither export includes a provider key or an operator identity.
        args = [
            "/usr/bin/python3",
            "-I",
            "-B",
            "-c",
            "import sys;sys.path.insert(0,'/usr/local/libexec/jarvis-autonomy-broker');"
            + (
                "sys.path.insert(0,'/var/lib/jarvis-qualification-python-96473465024dd9311dd5');"
                "from supervised_development_environment import verify_worker_environment;"
                "verify_worker_environment()"
                if name == "python"
                else "from tools.supervised_development_mobile import SealedMobileVerifier;SealedMobileVerifier().inventory()"
            ),
        ]
        subprocess.run(args, check=True, capture_output=True, timeout=90)
        trees[name] = {
            "directory": root.name,
            "archive": name + ".tar",
            "inventory": pack_tree(root, media / (name + ".tar")),
        }
    save_new(media / "assets.json", {"trees": trees}, mode=0o644)
    from tools.supervised_development_qualification_host import EXPECTED

    public_paths = [
        Path("/boot/config-7.0.0-48-generic"),
        Path("/usr/bin/bwrap"),
        Path("/etc/apparmor.d/bwrap-userns-restrict"),
    ]
    for name in (
        "/etc/apparmor.d/local/bwrap-userns-restrict",
        "/etc/apparmor.d/local/unpriv_bwrap",
    ):
        if Path(name).exists():
            raise RuntimeError("local_sandbox_policy_requires_explicit_guest_replication:" + name)
    from tools.supervised_development_staging import PARITY_DIRECTORIES

    directories = {}
    for name in PARITY_DIRECTORIES:
        path = Path(name)
        info = path.lstat()
        if not stat.S_ISDIR(info.st_mode):
            raise RuntimeError("production_parity_directory_not_regular:" + name)
        try:
            acl = base64.b64encode(
                os.getxattr(path, "system.posix_acl_access", follow_symlinks=False)
            ).decode()
        except OSError as exc:
            if exc.errno != errno.ENODATA:
                raise
            acl = None
        directories[name] = {
            "uid": info.st_uid,
            "gid": info.st_gid,
            "mode": stat.S_IMODE(info.st_mode),
            "acl": acl,
        }
    save_new(
        media / "host-parity.json",
        {
            "public_files": {str(p): sha_file(p) for p in public_paths},
            "controller_properties": EXPECTED,
            "kernel": "7.0.0-48-generic",
            "apparmor_enabled": Path("/sys/module/apparmor/parameters/enabled").read_text().strip(),
            "namespace_restrictions": {
                name: Path(name).read_text().strip()
                for name in (
                    "/proc/sys/kernel/apparmor_restrict_unprivileged_userns",
                    "/proc/sys/kernel/unprivileged_userns_clone",
                )
            },
            "directories": directories,
        },
        mode=0o644,
    )
    # Validate original evidence locally; export CODE ONLY, not a historical
    # approval, task identifier, spending record, key or protected journal.
    from tools.supervised_development_qualification import retained_edits

    retained = Path(
        "/home/aaron/.local/share/jarvis-release-preparation/alpha52/speech-task-investigation/report-20261209T171813073694Z.json"
    )
    if sha_file(retained) != "61664406e441823772e3cf15dbac61a91a1bca28108602893f9d265ff2bc30a1":
        raise RuntimeError("retained_evidence_changed")
    save_new(media / "retained-code.json", retained_edits(retained, CANONICAL_SOURCE), mode=0o644)
    from tools.supervised_development_staging_guest import ENTRY, STAGING_MODULES

    expected = {
        "production_payload": {
            str(path): hashlib.sha256(raw).hexdigest() for path, (raw, _) in payload().items()
        },
        "staging_entry_sha256": hashlib.sha256(ENTRY.encode()).hexdigest(),
        "staging_modules": {
            name: sha_file(source / "tools" / ("supervised_development_" + name + ".py"))
            for name in STAGING_MODULES
        },
        "dynamic_fields": [
            "fresh guest operator public key",
            "fresh run UUID",
            "fresh Guardian generations",
        ],
        "source_differences": changes,
    }
    save_new(media / "expected-infrastructure.json", expected, mode=0o644)
    # All media is readable by guest owner for source review; never writable.
    for p in [media, *media.rglob("*")]:
        if p.is_dir():
            p.chmod(0o755)
        else:
            p.chmod(0o755 if p.stat().st_mode & 0o111 else 0o644)
    save_new(
        media / "media.json",
        {
            "files": {
                p.relative_to(media).as_posix(): sha_file(p)
                for p in sorted(media.rglob("*"))
                if p.is_file()
            }
        },
        mode=0o644,
    )
    from tools.supervised_development_staging_inputs import python_closure, check_iso

    python_closure(sorted((media / "guest-debs").glob("*.deb")), source, evidence)
    # Build the immutable ISO before owner approval, without root. Host recovery
    # only copies verified bytes; it does not rerun an uncertain media generator.
    subprocess.run(
        [
            "genisoimage",
            "-quiet",
            "-R",
            "-uid",
            "0",
            "-gid",
            "0",
            "-J",
            "-iso-level",
            "3",
            "-V",
            "JARVIS_INPUT",
            "-o",
            str(destination / "input.iso"),
            str(media),
        ],
        check=True,
        capture_output=True,
        timeout=180,
    )
    check_iso(destination / "input.iso", evidence)
    value = contract()
    if disclose_missing_media:
        if not continue_predecessor or diagnostic:
            raise ValueError("formal_history_review_required")
        from tools.supervised_development_staging_recovery import missing_media_policy

        value["historical_media_gap"] = missing_media_policy()
    if continue_predecessor:
        from tools.supervised_development_staging_recovery import (
            OFFLINE_FAILURE,
            RUNTIME_FAILURE,
            DRIVER_FAILURE,
            PREDECESSOR,
            RETAINED,
        )

        value["continuation"] = PREDECESSOR
        value["retained_campaign"] = RETAINED
        value["offline_failure"] = OFFLINE_FAILURE
        value["runtime_failure"] = RUNTIME_FAILURE
        value["driver_failure"] = DRIVER_FAILURE
    asset_hashes = {
        "verified_base_image": sha_file(destination / IMAGE),
        "signed_package_inventory": sha_file(evidence / "authenticated-inputs-v1.json"),
        "sealed_python_bundle": trees["python"]["inventory"]["sha256"],
        "sealed_mobile_bundle": trees["mobile"]["inventory"]["sha256"],
        "reviewed_source_bundle": hashlib.sha256(
            json.dumps(inventory(snapshot), sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest(),
        "guest_provisioner": sha_file(source / "tools/supervised_development_staging_guest.py"),
        "staging_entry_wrapper": hashlib.sha256(ENTRY.encode()).hexdigest(),
        "scenario_fixtures": sha_file(source / "tools/supervised_development_staging_scenarios.py"),
        "expected_unit_and_policy_manifest": sha_file(media / "expected-infrastructure.json"),
    }
    value["required_assets"] = {
        name: {"sha256": digest, "status": "PREPARED_NOT_QUALIFIED"}
        for name, digest in asset_hashes.items()
    }
    value.update(
        {
            "input_iso_sha256": sha_file(destination / "input.iso"),
            "harness_source": harness,
            "status": "PREPARED_NOT_INSTALLED",
            "media_sha256": sha_file(media / "media.json"),
            "image_sha256": sha_file(destination / IMAGE),
            "files": inventory(destination),
            "production_payload_files": len(payload()),
            "bootstrap_sha256": sha_file(
                source / "tools/supervised_development_staging_bootstrap.py"
            ),
        }
    )
    if diagnostic:
        if not continue_predecessor:
            raise RuntimeError("diagnostics_require_preserved_history")
        from tools.supervised_development_staging_diagnostics import scope, CLASS

        value.update(
            diagnostics=scope(harness, value["media_sha256"], mobile_only=mobile_only),
            evidence_class=CLASS,
        )
    save_new(destination / "installation.json", value)
    return {
        **(
            write_launcher(
                destination, sha_file(destination / "installation.json"), diagnostic=diagnostic
            )
            if continue_predecessor
            else {}
        ),
        "directory": str(destination),
        "manifest_sha256": sha_file(destination / "installation.json"),
        "harness_source": harness,
        "qualification": "NOT_RUN",
    }


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--inputs", type=Path, required=True)
    p.add_argument("--destination", type=Path, required=True)
    p.add_argument("--continue-predecessor", action="store_true")
    p.add_argument("--diagnostic", action="store_true")
    p.add_argument("--mobile-only", action="store_true")
    args = p.parse_args()
    print(
        json.dumps(
            prepare(
                args.inputs,
                args.destination,
                continue_predecessor=args.continue_predecessor,
                diagnostic=args.diagnostic,
                mobile_only=args.mobile_only,
            ),
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
