"""Verify guest Python package contents and Rock Ridge metadata without mounting media."""

import hashlib
from pathlib import Path
import posixpath
import subprocess
import tarfile

from tools.supervised_development_staging_io import encoded, read_json, save_new

PREFIX = "usr/lib/python3.14/"
LOCK = "supervised_development_environment.lock.json"


def python_digests(files, links, lock):
    def digest(path):
        visited = set()
        while path in links:
            if path in visited:
                raise ValueError("guest_python_link_cycle")
            visited.add(path)
            path = posixpath.normpath(posixpath.join(posixpath.dirname(path), links[path])).lstrip(
                "/"
            )
        if path not in files:
            raise ValueError("guest_python_unknown_target:" + path)
        return files[path]

    table = {
        path.removeprefix(PREFIX): digest(path)
        for path in files.keys() | links.keys()
        if path.startswith(PREFIX) and "__pycache__" not in Path(path).parts
    }
    actual = hashlib.sha256(encoded(table)).hexdigest()
    if actual != lock["stdlib_sha256"] or digest(lock["executable"].lstrip("/")) != lock["sha256"]:
        raise ValueError("guest_python_inventory_mismatch")
    return {"stdlib_sha256": actual, "files": len(table), "interpreter_sha256": lock["sha256"]}


def python_closure(packages, source, evidence):
    # All archives have already passed signed Ubuntu index verification. Hash
    # file contents in the stream, without executing or extracting a package.
    files, links = {}, {}
    for package in packages:
        with subprocess.Popen(
            ["dpkg-deb", "--fsys-tarfile", str(package)], stdout=subprocess.PIPE
        ) as child:
            if child.stdout is None:
                raise ValueError("guest_archive_pipe")
            with tarfile.open(fileobj=child.stdout, mode="r|") as archive:
                for item in archive:
                    name = item.name.removeprefix("./")
                    if not name.startswith(
                        (
                            PREFIX,
                            "usr/lib/x86_64-linux-gnu/libpython3.14.so",
                            "etc/python3.14/sitecustomize.py",
                            "usr/bin/python3.14",
                        )
                    ):
                        continue
                    if item.uid or (not item.issym() and item.mode & 0o022):
                        raise ValueError("guest_python_package_permissions:" + name)
                    if item.isdir():
                        continue
                    if name in links or name in files:
                        raise ValueError("guest_python_package_duplicate:" + name)
                    if item.issym():
                        links[name] = item.linkname
                    elif item.isfile():
                        stream = archive.extractfile(item)
                        if stream is None:
                            raise ValueError("guest_python_missing_member:" + name)
                        with stream:
                            digest = hashlib.sha256()
                            while chunk := stream.read(65536):
                                digest.update(chunk)
                        files[name] = digest.hexdigest()
                    else:
                        raise ValueError("guest_python_package_type:" + name)
            while child.stdout.read(65536):
                pass
            if child.wait(timeout=30):
                raise ValueError("guest_python_archive_failed")
    proof = python_digests(files, links, read_json(source / "tools" / LOCK)["python"])
    save_new(evidence / "guest-python-closure.json", proof)


def rock_ridge(listing):
    current = None
    chain = {
        "/": "drwxr-xr-x",
        "/source": "drwxr-xr-x",
        "/source/tools": "drwxr-xr-x",
        "/source/tools/" + LOCK: "-rw-r--r--",
    }
    seen = {}
    for line in listing.splitlines():
        if line.startswith("Directory listing of "):
            current = line.removeprefix("Directory listing of ").rstrip("/")
        elif current in ("", "/source", "/source/tools") and line.strip():
            fields = line.split()
            path = "/" if current == "" and fields[-1] == "." else current + "/" + fields[-1]
            if path in chain:
                if path in seen or fields[0] != chain[path] or fields[2:4] != ["0", "0"]:
                    raise ValueError("untrusted_rock_ridge_path:" + path)
                seen[path] = fields[0:4]
    if seen.keys() != chain.keys():
        raise ValueError("guest_media_lock_chain_incomplete")
    return seen


def check_iso(iso, evidence):
    listing = subprocess.check_output(
        ["isoinfo", "-R", "-l", "-i", str(iso)], text=True, timeout=60
    )
    save_new(evidence / "guest-media-ownership.json", rock_ridge(listing))
