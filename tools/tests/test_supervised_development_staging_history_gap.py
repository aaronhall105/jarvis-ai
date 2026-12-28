"""The missing-media policy is confined to four historical checkpoints."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tools import supervised_development_staging_host as host
from tools import supervised_development_staging_recovery as recovery
from tools.supervised_development_staging import LIMITS
from tools.supervised_development_staging_io import inventory, sha_file


class HistoryGapTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        bundle = root / "fixture"
        (bundle / "media").mkdir(parents=True)
        media = bundle / "media/media.json"
        media.write_bytes(b"{}")
        (bundle / host.IMAGE).write_bytes(b"image")
        iso = bundle / "input.iso"
        iso.write_bytes(b"media")
        value = {
            "purpose": "jarvis-isolated-staging",
            "production_authority": False,
            "files": inventory(bundle),
            "media_sha256": sha_file(media),
            "image_sha256": sha_file(bundle / host.IMAGE),
            "input_iso_sha256": sha_file(iso),
            "limits": LIMITS,
            "scenarios": [{"id": name} for name in host.SCENARIOS],
            "host": {"network_devices": [], "shared_directories": [], "passthrough_devices": []},
        }
        manifest = bundle / "installation.json"
        manifest.write_text(json.dumps(value))
        self.pin = sha_file(manifest)
        self.path = root / self.pin / "bundle"
        self.path.parent.mkdir()
        bundle.rename(self.path)
        self.iso = self.path / "input.iso"
        self.iso.unlink()
        for change in (
            patch.object(host, "ROOT_PARENT", root),
            patch.object(recovery, "trusted"),
            patch.dict(recovery.RETAINED, manifest=self.pin),
        ):
            change.start()
            self.addCleanup(change.stop)

    def test_strict_and_disclosed(self):
        with self.assertRaisesRegex(RuntimeError, "installation_inputs_changed"):
            host.validate_bundle(self.path, self.pin)
        self.assertFalse(host.read_incomplete_history(self.pin)["production_authority"])
        self.iso.write_bytes(b"media")
        host.validate_bundle(self.path, self.pin)
        with self.assertRaisesRegex(RuntimeError, "expected_absent"):
            host.read_incomplete_history(self.pin)

    def test_other_change(self):
        (self.path / host.IMAGE).write_bytes(b"other")
        with self.assertRaisesRegex(RuntimeError, "installation_inputs_changed"):
            host.read_incomplete_history(self.pin)

    def test_wrong_identity(self):
        with self.assertRaisesRegex(RuntimeError, "unknown_historical"):
            host.read_incomplete_history("0" * 64)
        with patch.object(host, "ROOT", self.path.parent):
            with self.assertRaisesRegex(RuntimeError, "active_history"):
                host.read_incomplete_history(self.pin)

    def test_default_and_modified_policy(self):
        with self.assertRaisesRegex(RuntimeError, "installation_inputs_changed"):
            recovery._history(host, self.pin, None)
        policy = recovery.missing_media_policy()
        policy["prior_scenario_credit"] = 1
        with self.assertRaisesRegex(RuntimeError, "unknown_history_policy"):
            recovery._history(host, self.pin, policy)
