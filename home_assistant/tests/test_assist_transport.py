"""Pure request construction contracts. Does not require live HA or a handset."""

import importlib.util
from pathlib import Path
import secrets
import unittest
import tempfile
import ssl
from unittest.mock import patch

MODULE = (
    Path(__file__).resolve().parents[1]
    / "custom_components/jarvis_core_conversation/assist_transport.py"
)


class TransportTest(unittest.TestCase):
    def setUp(self):
        spec = importlib.util.spec_from_file_location("transport", MODULE)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        self.module = module
        self.transport = module.assist_connection
        self.token = secrets.token_hex(32)

    def test_private_trust_is_local_and_fails_closed(self):
        with tempfile.TemporaryDirectory() as directory:
            filename = Path(directory) / "pilot-ca.pem"
            with patch.object(self.module, "CA_FILE", filename):
                self.assertIs(self.module.assist_tls(), True)
                filename.write_text("not a certificate")
                with self.assertRaises(ssl.SSLError):
                    self.module.assist_tls()

    def test_private_trust_requires_normal_tls_verification(self):
        default_ca = ssl.get_default_verify_paths().cafile
        self.assertTrue(default_ca)
        with patch.object(self.module, "CA_FILE", Path(default_ca)):
            context = self.module.assist_tls()
            self.assertTrue(context.check_hostname)
            self.assertEqual(context.verify_mode, ssl.CERT_REQUIRED)

    def test_isolated_auth(self):
        url, headers = self.transport("https://core.invalid/", self.token, "mobile")
        self.assertEqual(url, "https://core.invalid/api/assistant/assist/stream")
        self.assertEqual(headers, {"Authorization": "JarvisAssist " + self.token})

    def test_no_fallback(self):
        for uri in [
            "http://core.invalid",
            "https://owner@core.invalid",
            "https://core.invalid/#x",
            "https://core.invalid?x=y",
            "https:///empty",
            "https://core.invalid:bad",
        ]:
            with self.subTest(uri=uri), self.assertRaises(ValueError):
                self.transport(uri, self.token, "mobile")

    def test_reuse_and_invalid_secret(self):
        for token in [" ", "short", self.token]:
            with self.assertRaises(ValueError):
                self.transport("https://core.invalid", token, self.token)

    def test_legacy_has_no_credentials(self):
        self.assertEqual(
            self.transport("http://core.invalid", "", "mobile"),
            ("http://core.invalid/api/assistant/ai/stream", {}),
        )


if __name__ == "__main__":
    unittest.main()
