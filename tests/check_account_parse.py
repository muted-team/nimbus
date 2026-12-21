"""Разбор строки аккаунта (`modules/accounts._parse_account_line`).

Первые две части строки — логин и пароль ПО ПОЗИЦИИ: настоящий логин
бывает с заглавными и точкой (`Kate_2024`, `Anna.K`), и прежний разбор «по виду»
брал логином пароль. Старые форматы с другим порядком проверяются отдельно.

Тест постоянный, без сети и без файлов: только разбор.

Крайние случаи двухбуквенный логин при четырёх частях (не уезжает в
регион) и логин вне ASCII (не меняется местами с паролем).

    Run the corresponding check in tests/.
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from modules.accounts import _parse_account_line as parse  # noqa: E402
from modules.console import configure_console

configure_console()

TOTP = "JBSWY3DPEHPK3PXP"                    # 16 символов = 80 бит
TOTP32 = "JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP"  # 32 символа = 160 бит
TOTP26 = "ABCDEFGHIJKLMNOPQRSTUVWX23"        # 26 символов = 128 бит
SPACED_TOTP = "JBSW Y3DP EHPK 3PXP"
RT = "M.C501_BAY.0.U.-syntheticRefreshTokenExample1234567890"
CID = "11111111-2222-3333-4444-555555555555"

# (что проверяем, строка, ожидаемая запись целиком; None — строка не разбирается)
CASES = [
    ("email как логин, пароль TikTok и 2FA",
     f"fixture@example.invalid:Pass123!):{TOTP32}",
     {"username": "fixture@example.invalid", "password": "Pass123!)",
      "totp_secret": TOTP32, "email": "fixture@example.invalid"}),
    ("email как логин и пароль TikTok",
     "fixture@example.invalid:Pass123!)",
     {"username": "fixture@example.invalid", "password": "Pass123!)"}),
    ("username, пароль TikTok, почта, пароль почты и 2FA",
     f"fixture.user:Pass123!):mailbox@example.invalid:MailPass99:{TOTP32}",
     {"username": "fixture.user", "password": "Pass123!)",
      "email": "mailbox@example.invalid", "email_password": "MailPass99",
      "totp_secret": TOTP32}),
    ("пароль TikTok похож на более длинный 2FA-секрет",
     f"fixture.user:{TOTP32}:{TOTP.lower()}",
     {"username": "fixture.user", "password": TOTP32, "totp_secret": TOTP}),
    ("пароль TikTok сам похож на адрес почты",
     f"fixture.user:p@ss.example:{TOTP}",
     {"username": "fixture.user", "password": "p@ss.example", "totp_secret": TOTP}),
    ("короткие пароли сохраняются в почтовом комбо",
     "fixture.user : US : mailbox@example.invalid : GB",
     {"username": "fixture.user", "password": "US",
      "email": "mailbox@example.invalid", "email_password": "GB"}),
    ("в почтовом комбо пароль почты похож на 2FA-секрет",
     f"fixture.user:pass:mailbox@example.invalid:{TOTP}",
     {"username": "fixture.user", "password": "pass",
      "email": "mailbox@example.invalid", "email_password": TOTP}),
    # --- правило владельца: первая часть — логин, вторая — пароль ---
    ("логин с заглавными, пароль строчный",
     f"Kate_2024:kate2024:{TOTP}",
     {"username": "Kate_2024", "password": "kate2024", "totp_secret": TOTP}),
    ("логин с точкой и заглавной, пароль из цифр",
     f"Anna.K:12345678:{TOTP}",
     {"username": "Anna.K", "password": "12345678", "totp_secret": TOTP}),
    ("обе части одинаковые — решает порядок",
     f"fixture.same:fixture.same:{TOTP}",
     {"username": "fixture.same", "password": "fixture.same", "totp_secret": TOTP}),
    ("ведущая собака у логина снимается",
     f"@Kate_2024:kate2024:{TOTP}",
     {"username": "Kate_2024", "password": "kate2024", "totp_secret": TOTP}),
    ("логин строчный, пароль со спецсимволами — как было",
     f"kate1993:Test!Password9:{TOTP}",
     {"username": "kate1993", "password": "Test!Password9", "totp_secret": TOTP}),

    # --- старые формы: не сломаны ---
    ("комбо email|логин|пароль|регион|2fa",
     f"mailbox@example.invalid|fixture.profile|Test!Password9|US|{TOTP32}",
     {"username": "fixture.profile", "password": "Test!Password9", "totp_secret": TOTP32,
      "email": "mailbox@example.invalid"}),
    ("логин:пароль:2fa",
     f"fixture.user:MyPass123:{TOTP}",
     {"username": "fixture.user", "password": "MyPass123", "totp_secret": TOTP}),
    ("разделитель пробел",
     f"fixture.second Qwerty45 {TOTP26}",
     {"username": "fixture.second", "password": "Qwerty45", "totp_secret": TOTP26}),
    ("комбо логин:пароль:почта:пароль почты",
     "kate1993:Test!Password9:mailbox@example.invalid:MailPass99",
     {"username": "kate1993", "password": "Test!Password9",
      "email": "mailbox@example.invalid", "email_password": "MailPass99"}),

    # --- запасной путь: первая часть не похожа на логин ---
    ("строка начинается с 2FA-секрета",
     f"{TOTP}:fixture.user:MyPass123",
     {"username": "fixture.user", "password": "MyPass123", "totp_secret": TOTP}),
    ("строка начинается с пароля со спецсимволами",
     f"Test!Password9:kate1993:{TOTP}",
     {"username": "kate1993", "password": "Test!Password9", "totp_secret": TOTP}),
    ("регион снимается, только когда остаются логин и пароль",
     f"ab:pass:{TOTP}",
     {"username": "ab", "password": "pass", "totp_secret": TOTP}),

    # --- логин/пароль, случайно похожие на 2FA-секрет по виду ---
    ("логин из букв+цифр 2-7 не принимается за 2FA-секрет",
     f"abcdefghijklmn237|Test!Password9|{TOTP32}",
     {"username": "abcdefghijklmn237", "password": "Test!Password9", "totp_secret": TOTP32}),
    ("тот же логин первым не отдаётся и при другом порядке",
     f"Test!Password9|abcdefghijklmn237|{TOTP32}",
     {"username": "abcdefghijklmn237", "password": "Test!Password9", "totp_secret": TOTP32}),
    ("длина не как у ключа (17) — это не 2FA-секрет",
     "kate1993:pass123:abcdefghijklmn237", None),
    ("секрет на 26 символов (128 бит)",
     f"kate1993:Test!Password9:{TOTP26}",
     {"username": "kate1993", "password": "Test!Password9", "totp_secret": TOTP26}),
    ("логин ровно 16 символов формы base32 — секрет тот, что длиннее",
     f"abcdefghijklmn23:mypass12:{TOTP32}",
     {"username": "abcdefghijklmn23", "password": "mypass12", "totp_secret": TOTP32}),
    ("оба по 16 символов — решает порядок, логин первый",
     f"abcdefghijklmn23:mypass12:{TOTP}",
     {"username": "abcdefghijklmn23", "password": "mypass12", "totp_secret": TOTP}),

    # --- правило TikTok: в юзернейме только буквы, цифры, '_' и '.' ---
    ("пароль со спецсимволом в логин не уезжает — строка не разбирается",
     f"gjf$nix054|qwe!rty#12|{TOTP32}", None),

    # --- крайние случаи ---
    ("двухбуквенный логин не уезжает в регион",
     f"ab:pass:US:{TOTP}",
     {"username": "ab", "password": "pass", "totp_secret": TOTP}),
    ("логин вне ASCII — по позиции, не по виду",
     f"Катя:kate2024:{TOTP}",
     {"username": "Катя", "password": "kate2024", "totp_secret": TOTP}),

    # --- не разбирается ---
    ("логин и пароль без источника кода", "user:pass", {"username": "user", "password": "pass"}),
    ("нет источника кода", "user:pass:notacode", None),
    ("неизвестное поле перед секретом", f"fixture.user:pass:extra:{TOTP}", None),
    ("лишнее поле после секрета", f"fixture.user:pass:{TOTP}:extra", None),
    ("ошибочный секрет в почтовом комбо", "fixture.user:pass:mailbox@example.invalid:mailpass:oops", None),
    ("неизвестный порядок почтового комбо", "fixture.user:pass:mailpass:mailbox@example.invalid", None),
    ("пустой пароль TikTok не сдвигает поля", f"fixture.user::{TOTP}", None),
    ("пустой почтовый пароль не сдвигает поля", f"fixture.user:pass:mailbox@example.invalid::{TOTP}", None),
    ("пустая строка", "   ", None),

    # --- гибкие форматы с OAuth2 и разными порядками полей ---
    ("mail:mail_pass:username:password:refresh_token:client_id",
     f"box@example.invalid:MailPass!1:alice_01:TtPass!2:{RT}:{CID}",
     {"username": "alice_01", "password": "TtPass!2",
      "email": "box@example.invalid", "email_password": "MailPass!1",
      "refresh_token": RT, "client_id": CID}),
    ("mail:mail_pass:username:password:client_id:refresh_token",
     f"box@example.invalid:MailPass!1:alice_01:TtPass!2:{CID}:{RT}",
     {"username": "alice_01", "password": "TtPass!2",
      "email": "box@example.invalid", "email_password": "MailPass!1",
      "refresh_token": RT, "client_id": CID}),
    ("username:password:mail:mail_pass:refresh_token:client_id",
     f"alice_01:TtPass!2:box@example.invalid:MailPass!1:{RT}:{CID}",
     {"username": "alice_01", "password": "TtPass!2",
      "email": "box@example.invalid", "email_password": "MailPass!1",
      "refresh_token": RT, "client_id": CID}),
    ("mail:mail_pass:refresh_token:client_id:username:password",
     f"box@example.invalid:MailPass!1:{RT}:{CID}:alice_01:TtPass!2",
     {"username": "alice_01", "password": "TtPass!2",
      "email": "box@example.invalid", "email_password": "MailPass!1",
      "refresh_token": RT, "client_id": CID}),
    ("refresh_token:client_id:mail:mail_pass:username:password",
     f"{RT}:{CID}:box@example.invalid:MailPass!1:alice_01:TtPass!2",
     {"username": "alice_01", "password": "TtPass!2",
      "email": "box@example.invalid", "email_password": "MailPass!1",
      "refresh_token": RT, "client_id": CID}),
    ("mail:username:password:mail_pass:refresh_token:client_id",
     f"box@example.invalid:alice_01:TtPass!2:MailPass!1:{RT}:{CID}",
     {"username": "alice_01", "password": "TtPass!2",
      "email": "box@example.invalid", "email_password": "MailPass!1",
      "refresh_token": RT, "client_id": CID}),
    ("mail:username:password:refresh_token:client_id (OAuth без пароля почты)",
     f"box@example.invalid:alice_01:TtPass!2:{RT}:{CID}",
     {"username": "alice_01", "password": "TtPass!2",
      "email": "box@example.invalid", "refresh_token": RT, "client_id": CID}),
    ("mail:password:refresh_token:client_id (email как логин + OAuth)",
     f"box@example.invalid:TtPass!2:{RT}:{CID}",
     {"username": "box@example.invalid", "password": "TtPass!2",
      "email": "box@example.invalid", "refresh_token": RT, "client_id": CID}),
    ("mail:mail_pass:password:refresh_token:client_id (email как логин + mail_pass + OAuth)",
     f"box@example.invalid:MailPass!1:TtPass!2:{RT}:{CID}",
     {"username": "box@example.invalid", "password": "TtPass!2",
      "email": "box@example.invalid", "email_password": "MailPass!1",
      "refresh_token": RT, "client_id": CID}),
    ("mail:mail_pass:username:password (почта первой без OAuth)",
     "box@example.invalid:MailPass!1:alice_01:TtPass!2",
     {"username": "alice_01", "password": "TtPass!2",
      "email": "box@example.invalid", "email_password": "MailPass!1"}),
    ("все поля с spaced TOTP и OAuth2",
     f"box@example.invalid:MailPass!1:alice_01:TtPass!2:{SPACED_TOTP}:{RT}:{CID}",
     {"username": "alice_01", "password": "TtPass!2", "totp_secret": TOTP,
      "email": "box@example.invalid", "email_password": "MailPass!1",
      "refresh_token": RT, "client_id": CID}),
    ("разделитель вертикальная черта с OAuth2",
     f"box@example.invalid|MailPass!1|alice_01|TtPass!2|{RT}|{CID}",
     {"username": "alice_01", "password": "TtPass!2",
      "email": "box@example.invalid", "email_password": "MailPass!1",
      "refresh_token": RT, "client_id": CID}),
    ("разделитель точка с запятой с OAuth2",
     f"box@example.invalid;MailPass!1;alice_01;TtPass!2;{RT};{CID}",
     {"username": "alice_01", "password": "TtPass!2",
      "email": "box@example.invalid", "email_password": "MailPass!1",
      "refresh_token": RT, "client_id": CID}),
    ("разделитель запятая с OAuth2",
     f"box@example.invalid,MailPass!1,alice_01,TtPass!2,{RT},{CID}",
     {"username": "alice_01", "password": "TtPass!2",
      "email": "box@example.invalid", "email_password": "MailPass!1",
      "refresh_token": RT, "client_id": CID}),
    ("разделитель таб с OAuth2",
     f"box@example.invalid	MailPass!1	alice_01	TtPass!2	{RT}	{CID}",
     {"username": "alice_01", "password": "TtPass!2",
      "email": "box@example.invalid", "email_password": "MailPass!1",
      "refresh_token": RT, "client_id": CID}),
    ("разделитель пробел с OAuth2",
     f"box@example.invalid MailPass!1 alice_01 TtPass!2 {RT} {CID}",
     {"username": "alice_01", "password": "TtPass!2",
      "email": "box@example.invalid", "email_password": "MailPass!1",
      "refresh_token": RT, "client_id": CID}),
    ("смешанные разделители в одной строке",
     f"box@example.invalid:MailPass!1 | alice_01;TtPass!2	{RT} {CID}",
     {"username": "alice_01", "password": "TtPass!2",
      "email": "box@example.invalid", "email_password": "MailPass!1",
      "refresh_token": RT, "client_id": CID}),
    ("подписанный формат с OAuth2",
     f"mail=box@example.invalid; mail_pass=MailPass!1; username=alice_01; password=TtPass!2; refresh_token={RT}; client_id={CID}",
     {"username": "alice_01", "password": "TtPass!2",
      "email": "box@example.invalid", "email_password": "MailPass!1",
      "refresh_token": RT, "client_id": CID}),
    ("неполный OAuth: client_id без refresh_token отклонён",
     f"box@example.invalid:MailPass!1:alice_01:TtPass!2:{CID}", None),
    ("неполный OAuth: refresh_token без client_id отклонён",
     f"box@example.invalid:MailPass!1:alice_01:TtPass!2:{RT}", None),
    ("неполный OAuth в подписанном формате отклонён",
     f"mail=box@example.invalid; username=alice_01; password=TtPass!2; client_id={CID}", None),
    ("реальный Microsoft refresh_token с дефисами не режется spaced-TOTP",
     f"alice_01:TtPass!2:box@outlook.com:MailPass!1:M.C512_BAY.0.U.-ABCD-EFGH-IJKL-MN23-XYZabcdef1234567890:{CID}",
     {"username": "alice_01", "password": "TtPass!2",
      "email": "box@outlook.com", "email_password": "MailPass!1",
      "refresh_token": "M.C512_BAY.0.U.-ABCD-EFGH-IJKL-MN23-XYZabcdef1234567890", "client_id": CID}),
    ("UTF-8 BOM и хвостовой разделитель",
     f"\ufeffbox@outlook.com:MailPass!1:alice_01:TtPass!2:{RT}:{CID}:",
     {"username": "alice_01", "password": "TtPass!2",
      "email": "box@outlook.com", "email_password": "MailPass!1",
      "refresh_token": RT, "client_id": CID}),
    ("CSV в кавычках с OAuth2",
     f'"box@outlook.com","MailPass!1","alice_01","TtPass!2","{RT}","{CID}"',
     {"username": "alice_01", "password": "TtPass!2",
      "email": "box@outlook.com", "email_password": "MailPass!1",
      "refresh_token": RT, "client_id": CID}),
    ("заглушки None:None вместо OAuth отбрасываются",
     "alice_01:TtPass!2:box@outlook.com:MailPass!1:None:None",
     {"username": "alice_01", "password": "TtPass!2",
      "email": "box@outlook.com", "email_password": "MailPass!1"}),
    ("заглушка None вместо пароля почты при OAuth не сохраняется",
     f"alice_01:TtPass!2:box@outlook.com:None:{RT}:{CID}",
     {"username": "alice_01", "password": "TtPass!2",
      "email": "box@outlook.com", "refresh_token": RT, "client_id": CID}),
    ("длинный пароль >=40 символов без OAuth не ломает импорт",
     "alice_01:SuperLongTikTokPasswordThatIsFortyFiveChars123!:box@outlook.com:MailPass!1",
     {"username": "alice_01", "password": "SuperLongTikTokPasswordThatIsFortyFiveChars123!",
      "email": "box@outlook.com", "email_password": "MailPass!1"}),
    ("пароль TikTok длиной 16 символов base32 не крадётся в TOTP в 6-польном OAuth-комбо",
     f"alice_01:{TOTP}:box@outlook.com:MailPass!1:{RT}:{CID}",
     {"username": "alice_01", "password": TOTP,
      "email": "box@outlook.com", "email_password": "MailPass!1",
      "refresh_token": RT, "client_id": CID}),
    ("2-буквенный пароль почты US не выкидывается как регион в OAuth-комбо",
     f"alice_01:TtPass!2:box@outlook.com:US:{RT}:{CID}",
     {"username": "alice_01", "password": "TtPass!2",
      "email": "box@outlook.com", "email_password": "US",
      "refresh_token": RT, "client_id": CID}),
    ("2-буквенный логин US не выкидывается как регион в OAuth-комбо",
     f"box@outlook.com:MailPass!1:US:TtPass!2:{RT}:{CID}",
     {"username": "US", "password": "TtPass!2",
      "email": "box@outlook.com", "email_password": "MailPass!1",
      "refresh_token": RT, "client_id": CID}),
    ("пароль TikTok похожий на email не перебивает настоящую почту в OAuth-комбо",
     f"alice_01:p@ss.com:box@outlook.com:MailPass!1:{RT}:{CID}",
     {"username": "alice_01", "password": "p@ss.com",
      "email": "box@outlook.com", "email_password": "MailPass!1",
      "refresh_token": RT, "client_id": CID}),
    ("запасная почта в той же строке с OAuth игнорируется",
     f"alice_01:TtPass!2:box@outlook.com:MailPass!1:recovery@example.invalid:{RT}:{CID}",
     {"username": "alice_01", "password": "TtPass!2",
      "email": "box@outlook.com", "email_password": "MailPass!1",
      "refresh_token": RT, "client_id": CID}),
    ("email как логин + mail_pass со спецсимволами + буквенно-цифровой пароль TikTok + OAuth",
     f"box@outlook.com:MailPass!1:ttpass123:{RT}:{CID}",
     {"username": "box@outlook.com", "password": "ttpass123",
      "email": "box@outlook.com", "email_password": "MailPass!1",
      "refresh_token": RT, "client_id": CID}),
    ("подписанный формат с ключами Muted all_fields",
     f"tiktok_username: alice_01 | tiktok_password: TtPass!2 | email_login: box@outlook.com | email_password: MailPass!1 | email_refresh_token: {RT} | email_client_id: {CID}",
     {"username": "alice_01", "password": "TtPass!2",
      "email": "box@outlook.com", "email_password": "MailPass!1",
      "refresh_token": RT, "client_id": CID}),
    ("Muted all_fields пресет (7 полей: user:pass:2fa:email:mail_pass:rt:cid)",
     f"alice_01:TtPass!2:{TOTP32}:box@outlook.com:MailPass!1:{RT}:{CID}",
     {"username": "alice_01", "password": "TtPass!2", "totp_secret": TOTP32,
      "email": "box@outlook.com", "email_password": "MailPass!1",
      "refresh_token": RT, "client_id": CID}),
]

bad = 0
for name, line, want in CASES:
    got = parse(line)
    ok = got == want
    if not ok:
        bad += 1
    print(f"{'ok   ' if ok else 'ПРОВАЛ'} {name}")
    print(f"        строка: {line!r}")
    print(f"        ждали: {want}")
    print(f"        вышло: {got}")

print()
if bad:
    print(f"ПРОВАЛ: {bad} из {len(CASES)}")
else:
    print(f"ок: {len(CASES)} случаев разобраны как задумано")
sys.exit(1 if bad else 0)
