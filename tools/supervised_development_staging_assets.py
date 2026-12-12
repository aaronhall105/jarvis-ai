"""Authenticate public staging inputs; never install packages or execute image code."""

from __future__ import annotations

import argparse
from pathlib import Path
import subprocess
from urllib.parse import urlparse

from tools.supervised_development_staging_io import save_new, sha_file

CLOUD_KEYRING = Path("/usr/share/keyrings/ubuntu-cloudimage-keyring.gpg")
ARCHIVE_KEYRING = Path("/usr/share/keyrings/ubuntu-archive-keyring.gpg")
CLOUD_SIGNER = "D2EB44626FDDC30B513D5BB71A5D6C4C7DB87C81"


def signed(path, keyring, detached=None):
    args = ["gpgv", "--status-fd", "1", "--keyring", str(keyring), str(path)]
    if detached is not None:
        args.append(str(detached))
    p = subprocess.run(args, capture_output=True, text=True, timeout=30)
    fingerprints = [
        line.split()[2] for line in p.stdout.splitlines() if line.startswith("[GNUPG:] VALIDSIG ")
    ]
    if p.returncode or not fingerprints:
        raise ValueError("input_signature_invalid")
    return {
        "signers": fingerprints,
        "keyring_sha256": sha_file(keyring),
        "signed_sha256": sha_file(path),
    }


def cloud_image(directory, names):
    sums = directory / "SHA256SUMS"
    proof = signed(directory / "SHA256SUMS.gpg", CLOUD_KEYRING, sums)
    if CLOUD_SIGNER not in proof["signers"]:
        raise ValueError("cloud_signer_mismatch")
    records = {}
    for line in sums.read_text().splitlines():
        digest, filename = line.split(maxsplit=1)
        filename = filename.lstrip("*")
        if filename in records:
            raise ValueError("duplicate_image_checksum")
        records[filename] = digest
    files = {}
    for name in names:
        if Path(name).name != name or name not in records:
            raise ValueError("image_not_in_signed_inventory")
        path = directory / name
        actual = sha_file(path)
        if actual != records[name]:
            raise ValueError("image_checksum_mismatch")
        files[name] = {"sha256": actual, "size": path.stat().st_size}
    return {"signature": proof, "checksum_sha256": sha_file(sums), "files": files}


def stanzas(raw):
    for block in raw.split("\n\n"):
        record = {}
        for line in block.splitlines():
            if line and not line[0].isspace() and ": " in line:
                k, v = line.split(": ", 1)
                if k in record:
                    raise ValueError("duplicate_package_field")
                record[k] = v
        if record:
            yield record, block


def archive_indexes():
    targets = subprocess.check_output(
        ["apt-get", "indextargets", "--format", "$(FILENAME)|$(METAKEY)|$(URI)"], text=True
    )
    indexes, releases = [], {}
    for line in targets.splitlines():
        filename, metakey, uri = line.split("|")
        parsed = urlparse(uri)
        if parsed.hostname not in (
            "gb.archive.ubuntu.com",
            "archive.ubuntu.com",
            "security.ubuntu.com",
        ) or not metakey.endswith("/Packages"):
            continue
        path = Path(filename)
        release = path.with_name(path.name.removesuffix(metakey.replace("/", "_")) + "InRelease")
        if release not in releases:
            releases[release] = signed(release, ARCHIVE_KEYRING)
        entries = []
        in_sha = False
        for item in release.read_text().splitlines():
            if item == "SHA256:":
                in_sha = True
            elif in_sha and item.startswith(" "):
                digest, size, name = item.split()
                if name == metakey:
                    entries.append((digest, int(size)))
            elif in_sha:
                break
        if len(entries) != 1 or entries[0] != (sha_file(path), path.stat().st_size):
            raise ValueError("signed_package_index_mismatch:" + str(path))
        indexes.append((path, uri, release))
    if not indexes:
        raise ValueError("no_verified_ubuntu_indexes")
    return indexes, releases


def packages(directories):
    wanted: dict[tuple[str, ...], list[Path]] = {}
    for directory in directories:
        for path in sorted(directory.glob("*.deb")):
            out = subprocess.check_output(
                ["dpkg-deb", "-f", str(path), "Package", "Version", "Architecture"], text=True
            )
            fields = dict(line.split(": ", 1) for line in out.splitlines())
            key = tuple(fields[x] for x in ("Package", "Version", "Architecture"))
            wanted.setdefault(key, []).append(path)
    if not wanted:
        raise ValueError("no_packages")
    indexes, releases = archive_indexes()
    verified = {}
    for index, uri, release in indexes:
        index_digest = sha_file(index)
        for record, _ in stanzas(index.read_text()):
            key = tuple(record.get(x) for x in ("Package", "Version", "Architecture"))
            if key not in wanted:
                continue
            for path in wanted[key]:
                if (sha_file(path), path.stat().st_size) != (record["SHA256"], int(record["Size"])):
                    raise ValueError("deb_checksum_mismatch:" + path.name)
                verified[str(path)] = {
                    "package": key[0],
                    "version": key[1],
                    "architecture": key[2],
                    "sha256": record["SHA256"],
                    "size": int(record["Size"]),
                    "repository_filename": record["Filename"],
                    "index": str(index),
                    "index_sha256": index_digest,
                    "index_uri": uri,
                    "release": str(release),
                    "signature": releases[release],
                }
    missing = {str(p) for paths in wanted.values() for p in paths} - set(verified)
    if missing:
        raise ValueError("packages_not_authenticated:" + ",".join(sorted(missing)))
    return verified


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--image-directory", type=Path, required=True)
    p.add_argument("--deb-directory", type=Path, action="append", required=True)
    p.add_argument("--output", type=Path, required=True)
    args = p.parse_args()
    names = [
        "ubuntu-26.04-server-cloudimg-amd64.img",
        "ubuntu-26.04-server-cloudimg-amd64.manifest",
    ]
    save_new(
        args.output,
        {
            "version": 1,
            "image": cloud_image(args.image_directory, names),
            "packages": packages(args.deb_directory),
        },
    )


if __name__ == "__main__":
    main()
