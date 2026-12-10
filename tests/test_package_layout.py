import json
from pathlib import Path
import tempfile
import unittest
import zipfile

from tools.check_package import check


class PackageLayoutTests(unittest.TestCase):
    def package(self, folder, missing=None, pointer='runtime-v1.2.3', *, exe_suffix='', empty=None):
        files = {'Nimbus v1.2.3/Nimbus' + exe_suffix: b'executable',
                 'Nimbus v1.2.3/.nimbus-current': pointer.encode(),
                 'Nimbus v1.2.3/.nimbus-bootstrap.json': b'{"format":1}',
                 'Nimbus v1.2.3/runtimes/runtime-v1.2.3/.nimbus-runtime.json': json.dumps({'format': 1, 'version': '1.2.3'}).encode(),
                 'Nimbus v1.2.3/runtimes/runtime-v1.2.3/Nimbus-runtime' + exe_suffix: b'runtime',
                 'Nimbus v1.2.3/runtimes/runtime-v1.2.3/ui/index.html': b'ui'}
        path = Path(folder) / 'release.zip'
        with zipfile.ZipFile(path, 'w') as archive:
            for name, value in files.items():
                if missing is None or not name.endswith(missing):
                    archive.writestr(name, b'' if empty and name.endswith(empty) else value)
        return path

    def test_complete_and_broken_runtime(self):
        with tempfile.TemporaryDirectory() as folder:
            self.assertEqual(check(self.package(folder)), [])
            self.assertTrue(check(self.package(folder, missing='Nimbus-runtime')))
            self.assertTrue(check(self.package(folder, missing='.nimbus-runtime.json')))
            self.assertTrue(check(self.package(folder, pointer='../elsewhere')))
            self.assertTrue(check(self.package(folder, pointer='runtime-v9.9.9')))
            self.assertTrue(check(self.package(folder, pointer='runtime-v1.2.3\r\n')))

    def test_empty_bootstrap_payload_is_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            for suffix in ('', '.exe'):
                self.assertEqual(check(self.package(folder, exe_suffix=suffix)), [])
                for empty in ('/Nimbus' + suffix, '/Nimbus-runtime' + suffix, '/ui/index.html'):
                    with self.subTest(suffix=suffix, empty=empty):
                        errors = check(self.package(folder, exe_suffix=suffix, empty=empty))
                        self.assertIn('Selected runtime or bootstrap metadata is invalid', errors)

    def test_macos_bundle(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'mac.zip'
            for launcher, ui, expected in ((b'executable', b'ui', []),
                                           (b'', b'ui', ['Application executable is missing']),
                                           (b'executable', b'', ['Interface is missing'])):
                with self.subTest(expected=expected):
                    with zipfile.ZipFile(path, 'w') as archive:
                        archive.writestr('Nimbus.app/Contents/MacOS/Nimbus', launcher)
                        archive.writestr('Nimbus.app/Contents/MacOS/ui/index.html', ui)
                    self.assertEqual(check(path), expected)

    def test_other_files_cannot_stand_in_for_empty_macos_bundle_entries(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'mac.zip'
            with zipfile.ZipFile(path, 'w') as archive:
                for root, payload in [('Nimbus.app/Contents/MacOS/', b''), ('other/', b'fixture')]:
                    archive.writestr(root + 'Nimbus', payload)
                    archive.writestr(root + 'ui/index.html', payload)
            self.assertCountEqual(check(path), ['Interface is missing', 'Application executable is missing'])
