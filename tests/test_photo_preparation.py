"""Synthetic photo failures with temporary files and mocked transport."""
import contextlib
import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from modules import batch_publish, client_device, cloud, eventlog, paths, remote, tos_transfer, uniq


class PhotoPreparationTests(unittest.TestCase):
    def setUp(self):
        stack = contextlib.ExitStack()
        self.addCleanup(stack.close)
        root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        stack.enter_context(paths.use_root(root))
        stack.enter_context(patch.object(eventlog, "say"))
        stack.enter_context(patch.object(uniq, "render_file", return_value=b"synthetic"))
        stack.enter_context(patch.object(client_device, "new_transport_session", return_value=Mock()))
        self.files = [root / str(i) / "1.jpg" for i in range(3)]
        for file in self.files:
            file.parent.mkdir()
            file.write_bytes(b"fixture")
        self.worker = batch_publish.BatchWorker([f.parent for f in self.files], "", "", 0, 0,
                                                "fixture", 2, proxy="http://fixture.invalid")
        self.publish = stack.enter_context(patch.object(self.worker, "_publish_via_server",
            return_value={"ok": True, "verdict": "ok", "item_id": "123"}))

    def run_worker(self, upload):
        self.worker._run_lock.acquire()
        with patch.object(cloud, "upload_photos", side_effect=upload) as call, \
                contextlib.redirect_stdout(io.StringIO()) as log:
            self.worker._run()
        self.assertNotIn("Traceback", log.getvalue())
        self.assertTrue(self.worker.get_status()["stop_account"])
        for f in self.files:
            self.assertFalse(list(f.parent.glob("*.claim_*")))
        return call.call_count, log.getvalue()

    def test_disconnect_before_upload_returns_whole_set(self):
        calls, log = self.run_worker(remote.RemoteError("Нет ответа от Nimbus", stop_account=True))
        self.assertEqual(calls, 1)
        self.publish.assert_not_called()
        self.assertNotIn("TOS,", log)
        self.assertIn("Передача фото", self.worker.get_status()["stop_reason"])
        self.assertEqual(self.worker.get_status()["files_deleted"], 0)
        self.assertTrue(all(f.read_bytes() == b"fixture" for f in self.files))

    def test_partial_transfer_only_returns_unstarted_files(self):
        def partial(*args, sent):
            sent.extend([0, 1])
            raise tos_transfer.TOSUploadError("fixture", stop_account=True, outcome_unknown=True)

        calls, log = self.run_worker(partial)
        self.assertEqual(calls, 1)
        self.publish.assert_not_called()
        self.assertIn("TOS,", log)
        self.assertEqual([f.exists() for f in self.files], [False, False, True])
        self.assertEqual(self.worker.get_status()["files_deleted"], 2)

    def test_later_disconnect_does_not_restore_already_sent_set(self):
        calls, _ = self.run_worker([[{"keep": True}] * 3, remote.RemoteError("fixture", stop_account=True)])
        self.assertEqual(calls, 2)
        self.publish.assert_called_once()
        self.assertFalse(any(f.exists() for f in self.files))
        self.assertEqual(self.worker.get_status()["files_deleted"], 3)

    def test_transport_message_redacts_credentials_and_preserves_no_replay(self):
        for error, expected in ((remote.requests.exceptions.ProxyError, "Прокси"),
                                (remote.requests.exceptions.ConnectionError, "Нет ответа от Nimbus"),
                                (remote.requests.exceptions.Timeout, "Истекло время")):
            with self.subTest(error=error), client_device.use_browser_profile("chrome152"), \
                    patch.object(remote, "base", return_value="https://fixture.invalid"), \
                    patch.object(remote, "_send", side_effect=error("PRIVATE")) as send:
                with self.assertRaises(remote.RemoteError) as caught:
                    remote.request("POST", "/v1/photos/upload", api_key="fixture")
                self.assertIn(expected, str(caught.exception))
                self.assertNotIn("PRIVATE", str(caught.exception))
                self.assertTrue(caught.exception.stop_account)
                self.assertTrue(caught.exception.outcome_unknown)
                send.assert_called_once()
