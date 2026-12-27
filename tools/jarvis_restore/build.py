"""Build a private source tree from the published Ubuntu and HA templates."""

import hashlib
import json
import os
import re
import sys
from pathlib import Path


def build(source, mapping, checks, output):
    """Require a new destination and verify each reconstructed file."""
    os.umask(0o077)
    output.mkdir(mode=0o700)
    for name, expected in sorted(checks.items()):
        if not name.startswith(("ha/", "ubuntu/")):
            continue
        if not all(re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_.-]*", item) for item in name.split("/")):
            raise ValueError("Invalid source path")
        template = source / (name + ".in")
        if template.resolve() != template.absolute():
            raise ValueError("Unexpected link")
        data = re.sub(
            r"JARVIS_LOCAL_[a-f0-9]{18}", lambda m: mapping[m[0]], template.read_bytes().decode()
        ).encode()
        if hashlib.sha256(data).hexdigest() != expected:
            raise ValueError("Source checksum mismatch")
        if name.endswith(".py"):
            compile(data, name, "exec")
        elif name.endswith(".json"):
            json.loads(data)
        dst = output / name
        dst.parent.mkdir(parents=True, exist_ok=True)
        with dst.open("xb") as handle:
            handle.write(data)


if __name__ == "__main__":
    try:
        folder, originals, substitutions, target = map(Path, sys.argv[1:])
        build(
            folder,
            json.loads(substitutions.read_bytes()),
            json.loads(originals.read_bytes()),
            target,
        )
    except Exception:
        sys.exit("Restore incomplete. Check the private inputs and use a fresh directory.")
