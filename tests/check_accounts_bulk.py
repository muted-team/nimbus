"""Ответ `modules.accounts.add_accounts_bulk`: новые аккаунты против перезаписанных.

раньше существующий username ложился в `added` так же, как новый, и морда
писала «Добавлено аккаунтов: N», хотя строка со старым логином молча меняла
пароль, почту и 2FA. Теперь перезапись уходит в `updated` со списком заменённых
полей, а ключа «updated» в ответе нет, когда перезаписей не было.

accounts.json не трогается: подменяется путь на временный каталог.

    Run the corresponding check in tests/.
"""
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from modules import accounts  # noqa: E402
from modules.console import configure_console

configure_console()

T16 = "JBSWY3DPEHPK3PXP"
T26 = "KRSXG5CTMVRXEZLU"
RT1 = "M.C501_BAY.0.U.-syntheticRefreshTokenOne1234567890"
RT2 = "M.C501_BAY.0.U.-syntheticRefreshTokenTwo0987654321"
CID1 = "11111111-2222-3333-4444-555555555555"
CID2 = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"

failures = []


def expect(name, cond, extra=""):
    print(("ok   " if cond else "ПРОВАЛ ") + name + (f" — {extra}" if extra else ""))
    if not cond:
        failures.append(name)


tmp = tempfile.TemporaryDirectory()
accounts.ACCOUNTS_FILE = Path(tmp.name) / "accounts.json"


def stored():
    raw = json.loads(accounts.ACCOUNTS_FILE.read_text(encoding="utf-8"))
    return {a["username"]: a for a in raw["accounts"]}


# 1. вставка только новых: ключа updated нет, все имена в added
first = accounts.add_accounts_bulk("\n".join([
    f"kate1993:Test!Password9:{T16}",
    f"mailbox@example.invalid|anna2024|MailPass99|US|{T26}",
]))
expect("только новые: ключи added+errors", set(first) == {"added", "errors"}, str(sorted(first)))
expect("только новые: все имена в added",
       first["added"] == ["kate1993", "anna2024"], str(first["added"]))
expect("только новые: ошибок нет", first["errors"] == [], str(first["errors"]))

# 2. строки легли в файл (почта у anna2024 — из строки). Регион из строки не
#    берётся с f40b033: продавец пишет в строке что угодно, настоящий регион —
#    из кук сессии TikTok (store-country-code), см. accounts.list_accounts
rows = stored()
expect("в файле два аккаунта", sorted(rows) == ["anna2024", "kate1993"], str(sorted(rows)))
expect("регион из строки не берётся", not rows["anna2024"].get("region"),
       str(rows["anna2024"].get("region")))
expect("почта из строки", rows["anna2024"].get("email") == "mailbox@example.invalid")
expect("2FA из строки", rows["anna2024"].get("totp_secret") == T26)

# 3. повторная вставка: два перезаписанных и один новый, битая строка в errors
second = accounts.add_accounts_bulk("\n".join([
    f"kate1993:NewPass99:{T16}",
    f"anna2024:OtherPass1|GB|{T26}",
    f"fresh.user:pass1234:{T16}",
    "мусор",
]))
expect("повторная вставка: набор ключей другой",
       set(second) == {"added", "updated", "errors"}, str(sorted(second)))
expect("повторная вставка: в added только новый",
       second["added"] == ["fresh.user"], str(second["added"]))
replacements = {u["username"]: u["replaced"] for u in second["updated"]}
expect("kate1993: заменён только пароль",
       replacements.get("kate1993") == ["password"], str(replacements.get("kate1993")))
expect("anna2024: заменён только пароль (регион из строки не берётся)",
       replacements.get("anna2024") == ["password"],
       str(replacements.get("anna2024")))
expect("битая строка в errors", [e["line"] for e in second["errors"]] == [4],
       str(second["errors"]))

# 4. перезапись не потеряла поля, которых в строке не было
rows = stored()
expect("почта у anna2024 сохранилась", rows["anna2024"].get("email") == "mailbox@example.invalid")
expect("2FA у anna2024 не замена (та же)", rows["anna2024"].get("totp_secret") == T26)
expect("регион из второй строки тоже не записан", not rows["anna2024"].get("region"))
expect("пароль заменён", rows["kate1993"].get("password") == "NewPass99")
expect("всего аккаунтов три", sorted(rows) == ["anna2024", "fresh.user", "kate1993"],
       str(sorted(rows)))

# 5. секретов в ответе нет: ошибка называет номер и причину, но не строку
#    (в строке пароль и 2FA-секрет), а неразобранная строка была одна — 4-я
blob = json.dumps(second, ensure_ascii=False)
expect("в errors только line и reason",
       all(set(e) == {"line", "reason"} for e in second["errors"]), str(second["errors"]))
expect("содержимого строк с секретами в ответе нет",
       "NewPass99" not in blob and T16 not in blob and T26 not in blob, blob)

# 6. смешанный пакет: старые + новые OAuth2-форматы + комментарии + пустые + битая строка
mixed = accounts.add_accounts_bulk("\n".join([
    "# комментарий пропускается",
    "",
    f"oauth.box@example.invalid:MailPass!1:oauth_user:TtPass!2:{RT1}:{CID1}",
    f"oauth.only@example.invalid:oauth_only:TtPass!3:{RT2}:{CID2}",
    f"mail=labeled@example.invalid; username=labeled_user; password=LabPass!4; refresh_token={RT1}; client_id={CID1}",
    f"broken@example.invalid:MailPass!9:bad_oauth:SecretPass!9:{RT2}",
]))
expect("смешанный пакет: добавлены 3 аккаунта",
       mixed["added"] == ["oauth_user", "oauth_only", "labeled_user"], str(mixed["added"]))
expect("смешанный пакет: ошибка только на 6-й строке (неполный OAuth)",
       [e["line"] for e in mixed["errors"]] == [6], str(mixed["errors"]))
mixed_blob = json.dumps(mixed, ensure_ascii=False)
expect("смешанный пакет: секреты и refresh_token не утекли в ответ",
       RT1 not in mixed_blob and RT2 not in mixed_blob and CID1 not in mixed_blob
       and "SecretPass!9" not in mixed_blob and "MailPass!9" not in mixed_blob, mixed_blob)

rows = stored()
expect("oauth_only сохранён с refresh_token и client_id",
       rows["oauth_only"].get("refresh_token") == RT2 and rows["oauth_only"].get("client_id") == CID2)

# list_accounts: has_email=True для OAuth-only аккаунта без email_password
listed = {a["username"]: a for a in accounts.list_accounts()}
expect("has_email=True для OAuth-only аккаунта",
       listed["oauth_only"]["has_email"] is True, str(listed["oauth_only"]))
expect("list_accounts не содержит refresh_token или client_id",
       "refresh_token" not in listed["oauth_only"] and "client_id" not in listed["oauth_only"])

# 7. обновление короткой строкой сохраняет refresh_token и client_id
short_update = accounts.add_accounts_bulk("oauth_only:NewTtPass!3")
expect("короткое обновление oauth_only в updated",
       short_update.get("updated") == [{"username": "oauth_only", "replaced": ["password"]}],
       str(short_update))
rows = stored()
expect("refresh_token и client_id сохранились после короткого обновления",
       rows["oauth_only"].get("refresh_token") == RT2 and rows["oauth_only"].get("client_id") == CID2)

# 8. заголовки CSV/colon, многострочные блоки с табами и игнорируемыми метаданными,
#    4-польный @user:pass:email:2fa, нумерация списка
T32 = "IUSVTSGX5QKSMPLTJ5N722MTZ7WLHRUP"
extended = accounts.add_accounts_bulk(chr(10).join([
    "username,password,email,2fa",
    f"1. @hansczjcvn3:PASSWORD:email@example.invalid:{T32}",
    '"csv_colon","pass:with:colon","csv@example.invalid","MailPass,99"',
    "",
    "Регион:	US",
    "Логин:	@tab_block_user",
    "Пароль:	TabPass!1",
    "Страна:	US",
    "Дата рождения:	1998-01-15",
    "Прокси:	http://u:p@1.2.3.4:8080",
    "UID:	7312345678901234567",
    f"2FA:	https://2fa.live/tok/{T16}",
    "Заметка:	ready",
]))
expect("расширенный bulk: добавлены все 3 аккаунта без заголовка",
       extended["added"] == ["hansczjcvn3", "csv_colon", "tab_block_user"],
       str(extended))
expect("расширенный bulk: ошибок нет", extended["errors"] == [], str(extended["errors"]))
rows = stored()
expect("hansczjcvn3 получил email и totp_secret без email_password",
       rows["hansczjcvn3"].get("email") == "email@example.invalid"
       and rows["hansczjcvn3"].get("totp_secret") == T32
       and "email_password" not in rows["hansczjcvn3"],
       str(rows.get("hansczjcvn3")))
expect("csv_colon сохранил двоеточие в пароле и запятую в email_password",
       rows["csv_colon"].get("password") == "pass:with:colon"
       and rows["csv_colon"].get("email_password") == "MailPass,99",
       str(rows.get("csv_colon")))
expect("tab_block_user пережил метаданные и табы в многострочном блоке",
       rows["tab_block_user"].get("password") == "TabPass!1"
       and rows["tab_block_user"].get("totp_secret") == T16
       and "Регион" not in rows and "Логин" not in rows,
       str(rows.get("tab_block_user")))

print()
if failures:
    print(f"ПРОВАЛ: {len(failures)}")
else:
    print("ок: ответ различает новые и перезаписанные")
sys.exit(1 if failures else 0)
