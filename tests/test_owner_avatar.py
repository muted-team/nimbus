"""User avatar contract and safe URL resolution; synthetic responses only."""
import sys
import unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from modules import remote

class OwnerAvatarTests(unittest.TestCase):
    def setUp(self):
        server = patch.object(remote, "base", return_value="https://fixture.invalid")
        self.base = server.start()
        self.addCleanup(server.stop)
        self.addCleanup(remote._owner_avatar_cache.clear)

    def test_avatar_cache_is_scoped_to_the_server_and_entire_key(self):
        with patch.object(remote, "_get", return_value={"avatar_url": "/avatar/42"}):
            first = remote.account("first-1234")["avatar_url"]
            self.assertEqual(first, remote.account("first-1234")["avatar_url"])
            self.assertNotEqual(first, remote.account("other-1234")["avatar_url"])
            self.base.return_value = "https://other.invalid"
            self.assertNotEqual(first, remote.account("first-1234")["avatar_url"])
            with patch.object(remote, "key", return_value="first-1234"), self.assertRaises(remote.RemoteError):
                remote.owner_avatar(first.split("?v=")[1])

    def test_account_preserves_avatar_from_existing_server(self):
        with patch.object(remote,'_get',return_value={'name':'fixture','avatar_url':'/avatar/42'}):
            self.assertTrue(remote.account('synthetic-key')['avatar_url'].startswith('api/license/avatar?v='))

    def test_malformed_optional_avatar_does_not_hide_owner_or_balance(self):
        for avatar in ('https://[', 'https://cdn.example:wrong/avatar.png'):
            with self.subTest(avatar=avatar), patch.object(remote, '_get', return_value={
                'name': 'Fixture owner', 'balance': 0, 'avatar_url': avatar,
            }):
                info = remote.account('synthetic-key')
                self.assertEqual(info['name'], 'Fixture owner')
                self.assertEqual(info['balance'], 0)
                self.assertIsNone(info['avatar_url'])

    def test_avatar_resolver_accepts_https_and_rejects_other_urls(self):
        self.assertEqual(remote._owner_avatar_url('https://cdn.example/avatar.png'),'https://cdn.example/avatar.png')
        for value in ('//foreign.example/avatar','javascript:alert(1)','data:image/svg+xml,bad','/not-an-avatar',None):
            self.assertIsNone(remote._owner_avatar_url(value))

    def test_avatar_download_uses_proxy_without_sending_license_key(self):
        import types
        response=types.SimpleNamespace(status_code=200,content=b'fixture-image',headers={'Content-Type':'image/jpeg'})
        with (patch.object(remote,'_get',return_value={'avatar_url':'/avatar/42'}),
              patch.object(remote,'key',return_value='synthetic-key'),
              patch.object(remote,'_routes',return_value=['socks5h://fixture.invalid:9696']),
              patch.object(remote.requests,'get',return_value=response)as request):
            data,ctype=remote.owner_avatar()
        self.assertEqual((data,ctype),(b'fixture-image','image/jpeg'))
        self.assertEqual(request.call_args.kwargs['proxy'],'socks5h://fixture.invalid:9696')
        self.assertNotIn('headers',request.call_args.kwargs)

if __name__=='__main__':unittest.main()
