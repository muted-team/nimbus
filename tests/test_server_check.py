"""Проверка соединения работает без ключа и с прежними серверами."""
import unittest
from unittest.mock import Mock, patch

from modules import remote


class ServerCheckTests(unittest.TestCase):
    def ping(self, body, status=200):
        response = Mock(status_code=status)
        response.json.return_value = body
        with (patch.object(remote, "_send", return_value=response) as send,
              patch.object(remote, "key", side_effect=AssertionError("unexpected key read"))):
            result = remote.ping("https://fixture.invalid")
        send.assert_called_once_with("GET", "https://fixture.invalid/v1/health",
                                     params={"details": "1"}, allow_redirects=False,
                                     timeout=(5, 10), verify=True)
        return result

    def test_legacy_or_invalid_metadata_keeps_latency_without_guessing_support(self):
        for body in ({"ok": True}, {"ok": True, "capabilities": []},
                     {"ok": True, "capabilities": {"api_profiles": [None], "version": "private"}}):
            with self.subTest(body=body):
                result = self.ping(body)
                self.assertEqual(set(result), {"ok", "ms"})
                self.assertTrue(result["ok"])

    def test_only_known_profiles_and_a_numeric_version_reach_the_ui(self):
        result = self.ping({"ok": True, "capabilities": {
            "api_profiles": ["firefox155", "untrusted", "firefox155"],
            "version": "1.2.3", "debug": "private",
        }})
        self.assertEqual(result, {"ok": True, "ms": result["ms"],
                                  "profiles": ["firefox155"], "version": "1.2.3"})

    def test_bad_health_is_not_a_success(self):
        for body, status in (({"ok": "false"}, 200), ({"ok": 1}, 200), (None, 200),
                             ({"ok": True}, 302), ({"ok": True}, 500)):
            with self.subTest(body=body, status=status):
                self.assertFalse(self.ping(body, status)["ok"])
