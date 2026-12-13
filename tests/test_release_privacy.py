"""Public client gates. Every credential below is a synthetic fixture."""
from io import BytesIO
from pathlib import Path
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from build import strip_linux_debug
from tools import check_public_tree as source
from tools.check_package import check
from tools.release_files import elf_debug_sections


class ReleasePrivacyTests(unittest.TestCase):
    def package_errors(self, name, data=b"fixture"):
        buf = BytesIO()
        with zipfile.ZipFile(buf, "w") as archive:
            archive.writestr("Nimbus.app/Contents/MacOS/Nimbus", b"fixture")
            archive.writestr("Nimbus.app/Contents/MacOS/ui/index.html", b"ui")
            archive.writestr("Nimbus.app/Contents/MacOS/" + name, data)
        return check(buf)

    def test_private_artifacts_rejected_in_git_and_distributions(self):
        for name in (".env.local", "archive.tar.zst", "test.LOG", "a.PDB", "app.dSYM/file",
                     "data.db-wal", "media/ACCOUNTS.JSON", "ui/index.js.map", "backup.bundle",
                     "dev/credentials.json", "profile-edits/item.json", "server/state.key"):
            with self.subTest(name=name):
                self.assertTrue(source.inspect_file(Path(name), b"fixture"))
                self.assertTrue(self.package_errors(name))
        self.assertFalse(self.package_errors("modules/ca.pem", b"public certificate"))

    def test_secret_markers_in_code_and_nontext_files(self):
        for data in (b"ghp_" + b"x"*36, b"-----BEGIN " + b"ENCRYPTED PRIVATE KEY-----"):
            with self.subTest(length=len(data)):
                for name in ("config.yml", "image.png"):
                    errors = source.inspect_file(Path(name), data)
                    self.assertTrue(errors)
                    self.assertNotIn(data.decode(), str(errors))
                self.assertTrue(self.package_errors("ui/assets/app.js", data))

    def test_rejects_packaged_source_and_unsafe_paths(self):
        for name in ("../other", "a\\config.json", "code.PY", "state.PYC", "ui/root.tsx"):
            with self.subTest(name=name):
                self.assertTrue(self.package_errors(name))

    def test_ui_rejects_stray_exports_before_upload(self):
        self.assertFalse(self.package_errors("ui/assets/main.js"))
        self.assertFalse(self.package_errors("ui/flags/LICENSE"))
        self.assertTrue(self.package_errors("ui/assets/history.csv"))

    def test_private_import_forms(self):
        for data in (b"import server.app", b"from modules import signing", b"import modules.signers"):
            self.assertTrue(source.inspect_file(Path("modules/fixture.py"), data))

    def test_pre_push_checks_intermediate_snapshot_even_if_removed(self):
        tip, old = "a"*40, "b"*40
        def git(args, **kw):
            if args[1:3] == ["cat-file", "-t"]:
                return b"commit"
            if args[1] == "rev-list":
                self.assertEqual(args[2:], [tip+"^{commit}", "^"+old+"^{commit}"])
                return b"tip\nintermediate\n"
            if args[1] == "ls-tree":
                return b"" if args[-1] == "tip" else b"100644 blob abcd\tmain.py\0"
            if args[1:3] == ["cat-file", "commit"]:
                return b"fixture"
            self.assertEqual(args[1:], ["cat-file", "blob", "abcd"])
            return b"ghp_" + b"x"*36

        with patch.object(source.subprocess, "check_output", side_effect=git):
            errors = source.outgoing_errors([f"refs/heads/main {tip} refs/heads/main {old}"])
        self.assertEqual(errors, ["main.py: possible credential"])

    @unittest.skipUnless(sys.platform == "linux" and shutil.which("cc") and shutil.which("objcopy"),
                         "requires Linux compiler and binutils")
    def test_strip_debug_keeps_linked_original_and_runnable_binary(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            stage = root / "package"
            stage.mkdir()
            original = root / "original"
            binary = stage / "test"
            subprocess.run(["cc", "-g", "-x", "c", "-", "-o", str(original)],
                           input=b"int main(void) { return 0; }", check=True)
            data = original.read_bytes()
            self.assertTrue(elf_debug_sections(data))
            self.assertTrue(self.package_errors("test.so", data))
            os.link(original, binary)
            strip_linux_debug(stage)
            self.assertEqual(original.read_bytes(), data)
            self.assertFalse(elf_debug_sections(binary.read_bytes()))
            self.assertFalse(self.package_errors("test.so", binary.read_bytes()))
            subprocess.run([str(binary)], check=True, timeout=5)

    def test_invalid_elf_fails_closed(self):
        self.assertTrue(self.package_errors("test.so", b"\x7fELF"))
        self.assertFalse(self.package_errors("index.html", b".debug_info"))


if __name__ == "__main__":
    unittest.main()
