"""Synthetic tests for flexible account import, OAuth2 fields, and cloud.login forwarding."""
import contextlib
import json
from pathlib import Path
import socket
import tempfile
import unittest
from unittest.mock import patch

from modules import accounts, client_device, client_session, cloud, config, paths, remote


TOTP16 = "JBSWY3DPEHPK3PXP"
SPACED_TOTP = "JBSW Y3DP EHPK 3PXP"
RT1 = "M.C501_BAY.0.U.-syntheticRefreshTokenOne1234567890"
RT2 = "M.C501_BAY.0.U.-syntheticRefreshTokenTwo0987654321"
CID1 = "11111111-2222-3333-4444-555555555555"
CID2 = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"


class AccountImportTests(unittest.TestCase):
    def setUp(self):
        stack = contextlib.ExitStack()
        self.addCleanup(stack.close)
        self.root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        stack.enter_context(paths.use_root(self.root))
        stack.enter_context(client_device.use_browser_profile("chrome152"))
        stack.enter_context(patch.object(config, "get", side_effect=lambda key, default=None: default))
        stack.enter_context(patch.object(client_session, "sticky_proxy", side_effect=lambda proxy, name: proxy))
        stack.enter_context(patch.object(socket.socket, "connect", side_effect=AssertionError("network denied")))
        stack.enter_context(patch.object(remote.requests.Session, "request", side_effect=AssertionError("HTTP denied")))

    def test_parse_flexible_orders_delimiters_and_oauth(self):
        cases = [
            (f"box@example.invalid:MailPass!1:alice_01:TtPass!2:{RT1}:{CID1}",
             {"username": "alice_01", "password": "TtPass!2", "email": "box@example.invalid",
              "email_password": "MailPass!1", "refresh_token": RT1, "client_id": CID1}),
            (f"box@example.invalid:MailPass!1:alice_01:TtPass!2:{CID1}:{RT1}",
             {"username": "alice_01", "password": "TtPass!2", "email": "box@example.invalid",
              "email_password": "MailPass!1", "refresh_token": RT1, "client_id": CID1}),
            (f"alice_01:TtPass!2:box@example.invalid:MailPass!1:{RT1}:{CID1}",
             {"username": "alice_01", "password": "TtPass!2", "email": "box@example.invalid",
              "email_password": "MailPass!1", "refresh_token": RT1, "client_id": CID1}),
            (f"box@example.invalid:MailPass!1:{RT1}:{CID1}:alice_01:TtPass!2",
             {"username": "alice_01", "password": "TtPass!2", "email": "box@example.invalid",
              "email_password": "MailPass!1", "refresh_token": RT1, "client_id": CID1}),
            (f"{RT1}:{CID1}:box@example.invalid:MailPass!1:alice_01:TtPass!2",
             {"username": "alice_01", "password": "TtPass!2", "email": "box@example.invalid",
              "email_password": "MailPass!1", "refresh_token": RT1, "client_id": CID1}),
            (f"box@example.invalid:alice_01:TtPass!2:MailPass!1:{RT1}:{CID1}",
             {"username": "alice_01", "password": "TtPass!2", "email": "box@example.invalid",
              "email_password": "MailPass!1", "refresh_token": RT1, "client_id": CID1}),
            (f"box@example.invalid:alice_01:TtPass!2:{RT1}:{CID1}",
             {"username": "alice_01", "password": "TtPass!2", "email": "box@example.invalid",
              "refresh_token": RT1, "client_id": CID1}),
            (f"box@example.invalid:TtPass!2:{RT1}:{CID1}",
             {"username": "box@example.invalid", "password": "TtPass!2",
              "email": "box@example.invalid", "refresh_token": RT1, "client_id": CID1}),
            (f"box@example.invalid:MailPass!1:TtPass!2:{RT1}:{CID1}",
             {"username": "box@example.invalid", "password": "TtPass!2",
              "email": "box@example.invalid", "email_password": "MailPass!1",
              "refresh_token": RT1, "client_id": CID1}),
            ("box@example.invalid:MailPass!1:alice_01:TtPass!2",
             {"username": "alice_01", "password": "TtPass!2",
              "email": "box@example.invalid", "email_password": "MailPass!1"}),
            (f"box@example.invalid:MailPass!1:alice_01:TtPass!2:{SPACED_TOTP}:{RT1}:{CID1}",
             {"username": "alice_01", "password": "TtPass!2", "totp_secret": TOTP16,
              "email": "box@example.invalid", "email_password": "MailPass!1",
              "refresh_token": RT1, "client_id": CID1}),
            (f"box@example.invalid|MailPass!1;alice_01,TtPass!2	{RT1} {CID1}",
             {"username": "alice_01", "password": "TtPass!2", "email": "box@example.invalid",
              "email_password": "MailPass!1", "refresh_token": RT1, "client_id": CID1}),
            (f"mail=box@example.invalid; mail_pass=MailPass!1; username=alice_01; password=TtPass!2; refresh_token={RT1}; client_id={CID1}",
             {"username": "alice_01", "password": "TtPass!2", "email": "box@example.invalid",
              "email_password": "MailPass!1", "refresh_token": RT1, "client_id": CID1}),
        ]
        for line, expected in cases:
            with self.subTest(line=line):
                self.assertEqual(accounts._parse_account_line(line), expected)

    def test_parse_rejects_ambiguous_and_incomplete_oauth(self):
        invalid = [
            "fixture.user:pass:mailpass:mailbox@example.invalid",
            f"box@example.invalid:MailPass!1:alice_01:TtPass!2:{CID1}",
            f"box@example.invalid:MailPass!1:alice_01:TtPass!2:{RT1}",
            f"mail=box@example.invalid; username=alice_01; password=TtPass!2; client_id={CID1}",
            f"mail=box@example.invalid; username=alice_01; password=TtPass!2; refresh_token={RT1}",
        ]
        for line in invalid:
            with self.subTest(line=line):
                self.assertIsNone(accounts._parse_account_line(line))

    def test_bulk_mixed_import_preserves_oauth_and_never_leaks_secrets(self):
        first = accounts.add_accounts_bulk("\n".join([
            "# header comment",
            "",
            f"classic_u:ClassicPass!1:{TOTP16}",
            f"oauth.box@example.invalid:oauth_only:OauthPass!2:{RT1}:{CID1}",
            f"broken.box@example.invalid:MailPass!9:bad_u:SecretBad!9:{RT2}",
        ]))
        self.assertEqual(first["added"], ["classic_u", "oauth_only"])
        self.assertNotIn("updated", first)
        self.assertEqual([e["line"] for e in first["errors"]], [5])

        blob = json.dumps(first, ensure_ascii=False)
        for secret in ("ClassicPass!1", TOTP16, "OauthPass!2", RT1, CID1, "MailPass!9", "SecretBad!9", RT2):
            self.assertNotIn(secret, blob)

        listed = {row["username"]: row for row in accounts.list_accounts()}
        self.assertTrue(listed["oauth_only"]["has_email"])
        self.assertFalse(listed["oauth_only"]["has_totp"])
        self.assertNotIn("refresh_token", listed["oauth_only"])
        self.assertNotIn("client_id", listed["oauth_only"])

        # Updating with a short line preserves existing OAuth credentials
        second = accounts.add_accounts_bulk("oauth_only:UpdatedPass!2")
        self.assertEqual(second["added"], [])
        self.assertEqual(second["updated"], [{"username": "oauth_only", "replaced": ["password"]}])
        saved = accounts.secrets_of("oauth_only")
        self.assertEqual(saved["password"], "UpdatedPass!2")
        self.assertEqual(saved["email"], "oauth.box@example.invalid")
        self.assertEqual(saved["refresh_token"], RT1)
        self.assertEqual(saved["client_id"], CID1)

    def test_bulk_multiline_labeled_and_dirty_exports(self):
        payload = chr(10).join([
            f"\ufeffЛогин: block_user1",
            "Пароль: BlockPass!1",
            "Почта: block1@outlook.com",
            "Пароль от почты: MailPass!1",
            f"Refresh token: {RT1}",
            f"Client ID: {CID1}",
            "",
            f'"box2@outlook.com","MailPass!2","csv_user2","CsvPass!2","{RT2}","{CID2}"',
            f"alice_3:TtPass!3:box3@outlook.com:None:{RT1}:{CID1}:",
            "alice_4:SuperLongTikTokPasswordThatIsFortyFiveChars123!:box4@outlook.com:MailPass!4",
        ])
        res = accounts.add_accounts_bulk(payload)
        self.assertEqual(res["added"], ["block_user1", "csv_user2", "alice_3", "alice_4"])
        self.assertEqual(res["errors"], [])
        self.assertEqual(accounts.secrets_of("block_user1"), {
            "password": "BlockPass!1",
            "email": "block1@outlook.com",
            "email_password": "MailPass!1",
            "refresh_token": RT1,
            "client_id": CID1,
        })
        self.assertEqual(accounts.secrets_of("alice_3"), {
            "password": "TtPass!3",
            "email": "box3@outlook.com",
            "refresh_token": RT1,
            "client_id": CID1,
        })
        self.assertEqual(accounts.secrets_of("alice_4")["password"],
                         "SuperLongTikTokPasswordThatIsFortyFiveChars123!")

    def test_4field_email_totp_and_extended_import_formats(self):
        totp32 = "IUSVTSGX5QKSMPLTJ5N722MTZ7WLHRUP"
        payload = chr(10).join([
            "username,password,email,2fa",
            f"1. @hansczjcvn3:PASSWORD:email@example.invalid:{totp32}",
            f"https://www.tiktok.com/@url_user:UrlPass!1:otpauth://totp/TikTok:url_user?secret={TOTP16}&issuer=TikTok:http://u:p@1.2.3.4:8080",
            f"box@example.invalid:MailPass!1:hex_user:HexPass!2:{RT1}:{CID1.replace('-', '')}",
            f"alice_none:TtPass!3:none@example.invalid:None:{totp32}",
            '"quoted_u","pass:with:colon","q@example.invalid","MailPass,99"',
            "",
            "Логин:	meta_tab_user",
            "Пароль:	MetaPass!1",
            "Регион:	US",
            "Прокси:	socks5://u:p@1.2.3.4:1080",
            f"2FA:	https://2fa.live/tok/{TOTP16}",
        ])
        res = accounts.add_accounts_bulk(payload)
        self.assertEqual(res["added"], ["hansczjcvn3", "url_user", "hex_user", "alice_none", "quoted_u", "meta_tab_user"])
        self.assertEqual(res["errors"], [])

        s_hans = accounts.secrets_of("hansczjcvn3")
        self.assertEqual(s_hans["email"], "email@example.invalid")
        self.assertEqual(s_hans["totp_secret"], totp32)
        self.assertNotIn("email_password", s_hans)

        self.assertEqual(accounts.secrets_of("url_user"), {"password": "UrlPass!1", "totp_secret": TOTP16})
        self.assertEqual(accounts.secrets_of("hex_user")["client_id"], CID1)
        self.assertNotIn("email_password", accounts.secrets_of("alice_none"))
        self.assertEqual(accounts.secrets_of("alice_none")["totp_secret"], totp32)
        self.assertEqual(accounts.secrets_of("quoted_u")["password"], "pass:with:colon")
        self.assertEqual(accounts.secrets_of("quoted_u")["email_password"], "MailPass,99")
        self.assertEqual(accounts.secrets_of("meta_tab_user"), {"password": "MetaPass!1", "totp_secret": TOTP16})

        # Orphan OAuth without email must be rejected
        self.assertIsNone(accounts._parse_account_line(f"orphan_u:Pass!1:{RT1}:{CID1}"))
        self.assertIsNone(accounts._parse_account_line(f"username=orphan_u; password=Pass!1; refresh_token={RT1}; client_id={CID1}"))

    def test_add_update_secrets_and_list_accounts_with_oauth(self):
        added = accounts.add_account({
            "username": "manual_oauth",
            "password": "InitPass!1",
            "email": "manual@example.invalid",
            "refresh_token": RT1,
            "client_id": CID1,
        })
        self.assertEqual(added["username"], "manual_oauth")
        self.assertTrue(added["has_email"])
        self.assertNotIn("refresh_token", added)
        self.assertNotIn("client_id", added)

        self.assertEqual(accounts.secrets_of("manual_oauth"), {
            "password": "InitPass!1",
            "email": "manual@example.invalid",
            "refresh_token": RT1,
            "client_id": CID1,
        })

        # Replace OAuth pair via update_account
        updated = accounts.update_account("manual_oauth", {
            "refresh_token": RT2,
            "client_id": CID2,
        })
        self.assertTrue(updated["has_email"])
        self.assertEqual(accounts.secrets_of("manual_oauth")["refresh_token"], RT2)
        self.assertEqual(accounts.secrets_of("manual_oauth")["client_id"], CID2)

        # Clearing refresh_token drops has_email when no email_password is set
        cleared = accounts.update_account("manual_oauth", {"refresh_token": ""})
        self.assertFalse(cleared["has_email"])
        self.assertNotIn("refresh_token", accounts.secrets_of("manual_oauth"))
        self.assertEqual(accounts.secrets_of("manual_oauth")["client_id"], CID2)

        listed = {row["username"]: row for row in accounts.list_accounts()}
        self.assertFalse(listed["manual_oauth"]["has_email"])

    def test_cloud_login_sends_oauth_only_when_present(self):
        accounts.add_account({
            "username": "oauth_login",
            "password": "Pass!1",
            "email": "oauth@example.invalid",
            "refresh_token": RT1,
            "client_id": CID1,
        })
        accounts.add_account({
            "username": "legacy_login",
            "password": "Pass!2",
            "email": "legacy@example.invalid",
            "email_password": "MailPass!2",
        })
        reply = {"ok": True, "verdict": "ok", "state_saved": True, "state": "confirmed-state"}

        with patch.object(remote, "request", return_value=reply) as req:
            res_oauth = cloud.login(accounts.load_account("oauth_login"), "http://fixture.invalid")
        self.assertTrue(res_oauth["ok"])
        sent_oauth = req.call_args.kwargs["json"]
        self.assertEqual(sent_oauth["refresh_token"], RT1)
        self.assertEqual(sent_oauth["client_id"], CID1)
        self.assertEqual(sent_oauth["email"], "oauth@example.invalid")

        with patch.object(remote, "request", return_value=reply) as req:
            res_legacy = cloud.login(accounts.load_account("legacy_login"), "http://fixture.invalid")
        self.assertTrue(res_legacy["ok"])
        sent_legacy = req.call_args.kwargs["json"]
        self.assertNotIn("refresh_token", sent_legacy)
        self.assertNotIn("client_id", sent_legacy)
        self.assertEqual(sent_legacy["email_password"], "MailPass!2")


if __name__ == "__main__":
    unittest.main()
