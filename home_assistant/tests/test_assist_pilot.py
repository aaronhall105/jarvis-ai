"""The pilot must coexist with existing HA agents and use the reviewed handler."""

import json
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "home_assistant/custom_components/jarvis_core_conversation"


class AssistPilot(unittest.TestCase):
    def test_no_replacement_and_same_handler(self):
        with tempfile.TemporaryDirectory() as directory:
            dest = Path(directory) / "pilot.tar.gz"
            cmd = [sys.executable, str(ROOT / "tools/build_assist_pilot.py"), str(dest)]
            subprocess.run(cmd, check=True)
            self.assertNotEqual(subprocess.run(cmd, capture_output=True).returncode, 0)
            prefix = "custom_components/jarvis_assist_pilot/"
            with tarfile.open(dest) as archive:
                names = archive.getnames()
                self.assertEqual(len(set(names)), len(names))
                for entry in archive:
                    self.assertTrue(entry.isfile())
                    self.assertTrue(entry.name.startswith(prefix))
                    self.assertNotIn("..", Path(entry.name).parts)
                domain = json.load(archive.extractfile(prefix + "manifest.json"))["domain"]
                self.assertEqual(domain, "jarvis_assist_pilot")
                for name in (
                    "conversation",
                    "streaming",
                    "assist_transport",
                    "audio_gate",
                    "closure",
                ):
                    self.assertEqual(
                        archive.extractfile(prefix + name + ".py").read(),
                        (SOURCE / (name + ".py")).read_bytes(),
                    )
                self.assertNotIn(prefix + "sensor.py", names)
                self.assertNotIn(prefix + "coordinator.py", names)

    def test_in_place_installer_protects_voice_sessions(self):
        # Exercise only the guard. Never run the installer from this test.
        text = (ROOT / "home_assistant/tools/install_jarvis_home_v1_8_0.sh").read_text()
        before_backup = text.split("mkdir -p", 1)[0]
        self.assertIn("voice_session.py", before_backup)
        self.assertIn("barge_in.py", before_backup)


if __name__ == "__main__":
    unittest.main()
