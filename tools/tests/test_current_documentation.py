"""Run with the existing tools test suite or directly with Python."""

import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


class DocumentationTests(unittest.TestCase):
    def test_source_identity(self) -> None:
        baseline = json.loads(
            (ROOT / "docs/JARVIS_PRODUCT_BASELINE.json").read_text(encoding="utf-8")
        )
        release = baseline["current_release"]
        expected = (
            f"**Source version** `{release['version_name']}` · "
            f"**Android build** `{release['version_code']}` · "
            f"**Core** `{release['core_application_version']}` · "
            f"**Realtime protocol** `{release['realtime_protocol']}`"
        )
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertEqual(
            [s for s in readme.splitlines() if s.startswith("**Source version**")],
            [expected],
        )
        self.assertIn(f"`{baseline['authoritative_branch']}`", readme)
        for name in (
            "README.md",
            "INSTALL.md",
            "ARCHITECTURE.md",
            "docs/JARVIS_PRODUCT_BASELINE.md",
            "docs/wear-endpoint-v1.md",
            "android/jarvis-voice-client/README.md",
        ):
            with self.subTest(document=name):
                content = (ROOT / name).read_text(encoding="utf-8")
                versions = re.findall(r"\b[vV]?(\d+\.\d+\.\d+-alpha\d+)\b", content)
                self.assertFalse(
                    set(versions) - {release["version_name"]},
                    "Move historical versions to the changelog",
                )

    def test_readme_links(self) -> None:
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        links = re.findall(r"\]\(([^)]+)\)", readme)
        self.assertIn("INSTALL.md", links)
        for link in links:
            if link.startswith(("https://", "#")):
                continue
            with self.subTest(link=link):
                target = ROOT / link.partition("#")[0]
                self.assertTrue(target.is_file(), link)


if __name__ == "__main__":
    unittest.main()
