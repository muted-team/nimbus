"""Проверки сохранности config.json на временных файлах."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from modules import config


class ConfigWriteTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.file = Path(folder.name) / "config.json"
        target = patch.object(config, "CONFIG_FILE", self.file)
        target.start()
        self.addCleanup(target.stop)
        self.addCleanup(config._drop_cache)

    def test_partial_update_preserves_unreadable_config(self):
        for raw in (b'{"port": ', b'[]', b'null', b'\xff'):
            with self.subTest(raw=raw):
                self.file.write_bytes(raw)
                with self.assertRaises(OSError):
                    config.update({"port": 1234})
                self.assertEqual(self.file.read_bytes(), raw)

    def test_read_error_does_not_replace_other_settings_with_defaults(self):
        self.file.write_text('{"threads": 7}', encoding="utf-8")
        with patch.object(Path, "read_text", side_effect=PermissionError), self.assertRaises(OSError):
            config.update({"port": 1234})
        self.assertEqual(config.update({"port": 1234})["threads"], 7)

    def test_failed_replace_leaves_original_intact(self):
        self.file.write_bytes(b'{"threads": 7}')
        with patch.object(config.os, "replace", side_effect=OSError), self.assertRaises(OSError):
            config.update({"threads": 8})
        self.assertEqual(self.file.read_bytes(), b'{"threads": 7}')
        self.assertEqual(list(self.file.parent.iterdir()), [self.file])

    def test_first_update_creates_a_complete_config(self):
        config.update({"threads": 7})
        self.assertEqual(config.load()["threads"], 7)
        self.assertEqual(config.load()["port"], config.DEFAULTS["port"])
