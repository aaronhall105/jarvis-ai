"""Package an isolated Assist agent without replacing any existing HA component."""

import gzip
import io
import json
from pathlib import Path
import sys
import tarfile

ROOT = Path(__file__).resolve().parents[1] / "home_assistant"
SOURCE = ROOT / "custom_components/jarvis_core_conversation"
PILOT = ROOT / "assist_pilot"
DOMAIN = "jarvis_assist_pilot"


def build(target: Path) -> None:
    files = {
        name: (SOURCE / name).read_bytes()
        for name in (
            "conversation.py",
            "assist_transport.py",
            "audio_gate.py",
            "streaming.py",
            "closure.py",
        )
    }
    const = (SOURCE / "const.py").read_text(encoding="utf-8")
    original = 'DOMAIN = "jarvis_core_conversation"'
    if const.count(original) != 1:
        raise ValueError("Review the shared integration domain")
    files["const.py"] = const.replace(original, f'DOMAIN = "{DOMAIN}"').encode()
    for name in ("__init__.py", "config_flow.py", "translations/en.json"):
        files[name] = (PILOT / name).read_bytes()
    manifest = json.loads((SOURCE / "manifest.json").read_bytes())
    manifest.update(domain=DOMAIN, name="Jarvis Assist Pilot", single_config_entry=True)
    files["manifest.json"] = json.dumps(manifest, indent=2).encode()
    files["strings.json"] = files["translations/en.json"]
    with (
        target.open("xb") as out,
        gzip.GzipFile(filename="", fileobj=out, mode="wb", mtime=0) as compressed,
        tarfile.open(fileobj=compressed, mode="w|") as tar,
    ):
        for name, data in sorted(files.items()):
            info = tarfile.TarInfo(f"custom_components/{DOMAIN}/{name}")
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))


if __name__ == "__main__":
    build(Path(sys.argv[1]))
