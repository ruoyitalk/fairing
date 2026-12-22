import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, mock

from fairing.credentials import credential


class CredentialTests(TestCase):
    def test_compatibility_and_file_lifecycle(self):
        with TemporaryDirectory() as tmp, mock.patch.dict(os.environ, {}, clear=True):
            key = Path(tmp, "fixture")
            os.environ["EXAMPLE"] = "fixture"
            self.assertEqual(credential("EXAMPLE"), "fixture")
            os.environ["EXAMPLE_FILE"] = str(key)
            with self.assertRaises(ValueError):
                credential("EXAMPLE")
            del os.environ["EXAMPLE"]
            with self.assertRaises(ValueError):
                credential("EXAMPLE")
            for text in ("", " ", "one\ntwo"):
                key.write_text(text)
                with self.assertRaises(ValueError):
                    credential("EXAMPLE")
            key.write_text("fixture\n")
            self.assertEqual(credential("EXAMPLE"), "fixture")
