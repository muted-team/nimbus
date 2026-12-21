"""Account registry and validated client imports."""
import json
import re
import threading
from pathlib import Path

from . import paths

BASE = Path(__file__).resolve().parent.parent
ACCOUNTS_FILE = BASE / "accounts.json"
# забаненные/удалённые аккаунты, вынесенные из accounts.json: не участвуют в
# публикации, но не потеряны совсем — лежат тут со временем и причиной бана,
# формат {"accounts": [{...запись..., "banned_at", "ban_reason"}]}.
BANNED_FILE = BASE / "banned.json"
_SESSION_METADATA = ("registration_job", "registration_proxy", "state_kind", "http_disabled", "registration_mode", "registration_uid")

# add_account может зваться из HTTP-потоков, _rotate_to_end кампании —
# из фонового потока: одновременные записи файла сериализуем локом.
# RLock, не Lock: add/remove сами берут _lock и зовут _write_json,
# который берёт его повторно (реентерабельность обязательна).
_lock = threading.RLock()


def _read_raw(path: Path = None) -> dict:
    """accounts.json (или другой файл зоны, например banned.json) как dict;
    нет/битый файл -> {"accounts": []}."""
    try:
        raw = json.loads(paths.here(path or ACCOUNTS_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"accounts": []}
    if not isinstance(raw, dict) or not isinstance(raw.get("accounts"), list):
        return {"accounts": []}
    return raw


def _write_json(path: Path, data: dict) -> None:
    """Атомарная запись JSON-файла зоны целиком (pretty-print, utf-8).

    Через общий config.write_text_atomic — тот же приём, что у config.save
    (временный файл рядом, подмена одним движением), и одна реализация на всю
    программу. Помощник принимает готовый текст, поэтому переводы строк в
    файлах аккаунтов не едут.

    _lock (RLock) берётся здесь же: add/remove/rotate/mark зовут запись уже
    под ним, а повторный вход RLock разрешает.
    """
    from . import config
    with _lock:
        config.write_text_atomic(
            path, json.dumps(data, indent=2, ensure_ascii=False) + "\n")


def _restore_json(path: Path, content: bytes) -> None:
    """Вернуть точные байты реестра, если действие с файлами сессии не удалось."""
    tmp = path.with_name("%s.%d.tmp" % (path.name, threading.get_ident()))
    try:
        tmp.write_bytes(content)
        tmp.replace(path)
    finally:
        try:
            tmp.unlink()
        except OSError:
            pass


def _has_session(username: str) -> bool:
    """Вошли ли в аккаунт: куки на месте или строка состояния у сервера."""
    from . import client_session as SM
    return SM.has_session(username)


def list_accounts() -> list:
    """Список аккаунтов для UI/API: [{"username", "has_session", "has_totp",
    "has_email", "avatar", "profile", "region", "lang"}].

    Пароль/TOTP не возвращаются. has_session — существует ли файл сессии
    sessions/<username>.json. has_totp/has_email — откуда брать код
    подтверждения (в списке аккаунтов это щит и конверт у логина), сами
    секреты наружу не уходят. avatar — когда сохранена аватарка (unix-время)
    или None; саму картинку отдаёт GET /api/avatars (modules/avatars.py).
    profile — профиль из data.db с суммами по постам (тот же JSON, что у
    GET /api/profiles/@<имя>) или None, если профиль ещё не забирали.
    region/lang — настоящий регион и язык аккаунта из кук уже сохранённой
    сессии (session_manager.session_facts), не из строки, которой аккаунт
    добавляли: TikTok подписывает часть этих кук сам, подделать нельзя.
    Нет сессии или в ней нет нужной куки — None. idc из тех же фактов сюда
    не выводится — он только для диагностики.
    Прокси у аккаунта больше нет — ротацией прокси занимается кампания
    (config.proxies).
    """
    from . import avatars, profiles, client_session
    stamps = avatars.versions()
    known = profiles.summaries()
    out = []
    for acc in _read_raw()["accounts"]:
        if isinstance(acc, dict) and acc.get("username"):
            username = str(acc["username"])
            facts = client_session.session_facts(username)
            out.append({"username": username,
                        "has_session": _has_session(username),
                        # источник 2FA-кода — без самих секретов
                        "has_totp": bool(acc.get("totp_secret")),
                        "has_email": _has_email_source(acc),
                        "avatar": stamps.get(username),
                        "profile": known.get(username),
                        "region": facts["region"],
                        "lang": facts["lang"]})
    return out


_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", re.IGNORECASE)
_UUID_HEX_RE = re.compile(r"^[0-9a-f]{32}$", re.IGNORECASE)
_MIN_REFRESH_TOKEN_LEN = 40
_ACCOUNT_OPTIONAL_FIELDS = ("email", "email_password", "totp_secret", "refresh_token", "client_id")
_PLACEHOLDER_VALUES = frozenset({"none", "null", "n/a", "na", "-", "--"})


def _has_email_source(acc: dict) -> bool:
    """Есть ли данные для чтения почтового кода: пароль почты или OAuth-пара."""
    if not isinstance(acc, dict) or not (acc.get("email") or "").strip():
        return False
    has_pass = bool((acc.get("email_password") or "").strip())
    has_oauth = bool((acc.get("refresh_token") or "").strip() and (acc.get("client_id") or "").strip())
    return has_pass or has_oauth


def is_email_login(username) -> bool:
    """An exact saved email alias, never an arbitrary path or unknown address."""
    return (isinstance(username, str) and len(username) <= 254
            and bool(_EMAIL_RE.fullmatch(username))
            and not re.search(r"[/\\\x00-\x1f\x7f]", username)
            and _exists(username))


_B32_RE = re.compile(r"^([A-Z2-7]+|[a-z2-7]+)$")   # base32 в одном регистре
# Длины 2FA-секрета: base32 от ключа стандартного размера — 80, 128, 160 и
# 256 бит. Промежуточных не бывает, и это единственный надёжный признак:
# по набору символов секрет от логина той же формы не отличить.
_TOTP_LENGTHS = (16, 26, 32, 52)
# Токен, годный на роль логина. Правило самого TikTok: юзернейм — только
# буквы, цифры, '_' и '.', длиной 2-24 символа. Ни '$', ни '!', ни '-' в нём
# не бывает, поэтому `gjfnix054$` логином не считается ни при каком порядке
# полей. Верхняя граница 24 заодно разводит логин с 2FA-секретом: секрет на
# 26, 32 или 52 символа юзернеймом быть не может.
# `\w` вместо `A-Za-z0-9_` — логин вне ASCII: иначе такой токен уходил
# в разбор по виду и менялся местами с паролем.
_LOGIN_RE = re.compile(r"^@?[\w.]{2,24}$")
_REGION_RE = re.compile(r"^[A-Z]{2}$")
# Группированный TOTP (например `JBSW Y3DP EHPK 3PXP` или `JBSW-Y3DP-EHPK-3PXP`)
# привязан к границам поля (начало/конец строки или разделитель), чтобы никогда
# не вырезать дефисный фрагмент из середины Microsoft refresh_token или пароля.
_SPACED_TOTP_RE = re.compile(
    r"(?:^|(?<=[|:;,	]))\s*((?:[A-Z2-7]{4}[ \-]){3,}[A-Z2-7]{2,8})\s*(?=$|[|:;,	])",
    re.IGNORECASE,
)
_FIELD_LABELS = {
    "email_password": (
        "пароль от почты", "пароль почты", "пароль от мыла", "пароль мыла",
        "mail password", "email password", "mail_password", "email_password",
        "mail_pass", "mailpass", "email_pass", "emailpass", "imap pass",
    ),
    "email": ("почта", "мыло", "мейл", "email", "e-mail", "mail", "email_login", "адрес"),
    "username": ("логин", "юзернейм", "ник", "username", "tiktok_username", "user", "login", "account", "аккаунт"),
    "password": ("пароль", "пасс", "password", "tiktok_password", "pass", "pwd"),
    "totp_secret": ("2fa", "2фа", "totp", "tfa", "totp_secret", "двухфакторка", "secret", "секрет"),
    "refresh_token": ("refresh token", "refresh_token", "email_refresh_token", "refreshtoken", "refresh", "рефреш"),
    "client_id": ("client id", "client_id", "email_client_id", "clientid", "client", "клиент"),
}


def _looks_totp(tok: str) -> bool:
    """Похоже на 2FA-секрет: одна раскладка base32 и РОВНО стандартная длина
    ключа (не «16 и больше» — так логин принимался за секрет).

    Длина считается от размера ключа: 16 символов = 80 бит (Google
    Authenticator), 26 = 128 бит (минимум RFC 4226), 32 = 160 бит (обычная
    рекомендация RFC 4226/6238), 52 = 256 бит. Промежуточной длины у секрета
    не бывает: 17 символов base32 просто не декодируются (длина ≡ 1 по модулю
    8), а логин такой длины из букв и цифр 2-7 — сколько угодно.

    16 и 26 символов принимаем только если есть цифра 2–7 (отсекает
    слова-логины); 32+ — принимаем и без цифр."""
    cleaned = tok.rstrip("=")
    if len(cleaned) not in _TOTP_LENGTHS or not _B32_RE.match(cleaned):
        return False
    return len(cleaned) >= 32 or bool(re.search(r"[2-7]", cleaned))


def _looks_login(tok: str) -> bool:
    """Логин из букв, цифр, '_' или '.', с необязательным ведущим '@'."""
    return bool(_LOGIN_RE.fullmatch(tok))


def _looks_uuid(tok: str) -> bool:
    return bool(_UUID_RE.fullmatch(tok))


def _normalize_client_id(tok: str):
    if _UUID_RE.fullmatch(tok):
        return tok
    if _UUID_HEX_RE.fullmatch(tok):
        h = tok.lower()
        return f"{h[:8]}-{h[8:12]}-{h[12:16]}-{h[16:20]}-{h[20:]}"
    return None


def _is_placeholder(tok: str) -> bool:
    return tok.strip().lower() in _PLACEHOLDER_VALUES


def _looks_refresh_token(tok: str) -> bool:
    return (len(tok) >= _MIN_REFRESH_TOKEN_LEN
            and " " not in tok
            and not _EMAIL_RE.fullmatch(tok)
            and not _looks_uuid(tok)
            and not _looks_totp(tok))


def _normalize_totp(tok: str) -> str:
    return re.sub(r"[ \-]", "", tok).upper().rstrip("=")


def _match_label_pair(chunk: str):
    """Разбирает `ключ: значение`, `ключ=значение`, `ключ — значение` или `ключ - значение`."""
    parts = re.split(r"\s*(?:[:=—]|\s+-\s+)\s*", chunk.strip(), maxsplit=1)
    if len(parts) != 2:
        return None, None
    key = parts[0].strip().lower().strip("*_•- ")
    val = parts[1].strip()
    if len(val) >= 2 and val[0] == val[-1] and val[0] in ('"', "'"):
        val = val[1:-1].strip()
    if not key or not val or len(key) > 24:
        return None, None
    field = next((name for name, aliases in _FIELD_LABELS.items() if key in aliases), None)
    return field, val


def _build_labeled_entry(parsed: dict):
    username = parsed.get("username") or parsed.get("email")
    password = parsed.get("password")
    if not username or not password:
        return None
    username = username.lstrip("@")
    if not (_looks_login(username) or _EMAIL_RE.fullmatch(username)):
        return None
    entry = {"username": username, "password": password}
    if parsed.get("email") and not _is_placeholder(parsed["email"]):
        if _EMAIL_RE.fullmatch(parsed["email"]):
            entry["email"] = parsed["email"]
    if parsed.get("email_password") and not _is_placeholder(parsed["email_password"]):
        entry["email_password"] = parsed["email_password"]
    if parsed.get("totp_secret") and not _is_placeholder(parsed["totp_secret"]):
        norm = _normalize_totp(parsed["totp_secret"])
        if not _looks_totp(norm):
            return None
        entry["totp_secret"] = norm
    raw_cid = parsed.get("client_id")
    raw_rt = parsed.get("refresh_token")
    cid_present = bool(raw_cid and not _is_placeholder(raw_cid))
    rt_present = bool(raw_rt and not _is_placeholder(raw_rt))
    if cid_present:
        norm_cid = _normalize_client_id(raw_cid)
        if norm_cid:
            entry["client_id"] = norm_cid
    if rt_present and _looks_refresh_token(raw_rt):
        entry["refresh_token"] = raw_rt
    if ("refresh_token" in entry) != ("client_id" in entry) or (
        (rt_present or cid_present)
        and not ("refresh_token" in entry and "client_id" in entry)
    ):
        return None
    return entry


def _parse_labeled_line(line: str):
    """Разбирает подписанную строку вида `email=...; username=...` или `Почта: ... | Пароль: ...`."""
    chunks = [c.strip() for c in re.split(r"\s*[|;,	]\s*", line.strip()) if c.strip()]
    if len(chunks) < 2:
        return None
    parsed = {}
    matched = 0
    for chunk in chunks:
        field, val = _match_label_pair(chunk)
        if not field or field in parsed:
            continue
        parsed[field] = val
        matched += 1
    if matched < 2:
        return None
    return _build_labeled_entry(parsed)


def _strip_token_quotes(tokens: list) -> list:
    out = []
    for tok in tokens:
        if len(tok) >= 2 and tok[0] == tok[-1] and tok[0] in ('"', "'"):
            tok = tok[1:-1].strip()
        out.append(tok)
    return out


def _parse_account_line(line: str):
    """Разбирает форматы импорта, включая OAuth-почту и смешанные порядки полей."""
    stripped = line.lstrip("\ufeff").strip()
    if not stripped:
        return None

    # Подписанные поля (`mail=...; mail_pass=...; username=...; password=...`)
    labeled_entry = _parse_labeled_line(stripped)
    if labeled_entry is not None:
        return labeled_entry

    # Если TOTP записан группами через пробел/дефис как отдельное поле, склеиваем его до разбиения
    spaced_totp = None
    working = stripped
    m_totp = _SPACED_TOTP_RE.search(working)
    if m_totp:
        candidate = _normalize_totp(m_totp.group(1))
        if _looks_totp(candidate):
            spaced_totp = candidate
            left = working[:m_totp.start()]
            right = working[m_totp.end():]
            if re.search(r"[|:;,]\s*$", left) and re.match(r"^\s*[|:;,]", right):
                right = re.sub(r"^\s*[|:;,]", "", right, count=1)
            elif not right.strip() and re.search(r"[|:;,]\s*$", left):
                left = re.sub(r"[|:;,]\s*$", "", left, count=1)
            elif not left.strip() and re.match(r"^\s*[|:;,]", right):
                right = re.sub(r"^\s*[|:;,]", "", right, count=1)
            working = (left + " " + right).strip()

    # Явная проверка на пустые разделители (`user::totp`, `user:pass:mail::totp`):
    # два разделителя подряд не должны молча сдвигать поля.
    if re.search(r"[|:;,]\s*[|:;,]", working):
        return None

    # Снимаем одиночный хвостовой разделитель (частая выгрузка таблиц/ботов),
    # не затрагивая проверку на двойные разделители выше.
    if re.search(r"[|:;,]$", working):
        working = working[:-1].strip()
        if not working:
            return None

    raw = _strip_token_quotes(re.split(r"\s*[|:;,	]\s*|\s+", working))
    if not raw or not all(raw):
        return None

    # 1. Быстрые классические позиционные форматы (2..5 полей) без OAuth-токенов,
    #    чтобы сохранить точные краевые случаи (например, пароль == base32, email или длинный пароль >=40).
    has_uuid = any(_looks_uuid(t) for t in raw)
    has_rt_token = any(_looks_refresh_token(t) for t in raw)
    # Отсекаем явный обрывок OAuth (например `mail:pass:user:pass:<rt>` без UUID,
    # когда токенов >= 5 и строка не является простым 4-польным `user:pass:mail:mail_pass`).
    has_oauth_hint = has_uuid or (has_rt_token and len(raw) >= 5)
    if spaced_totp is None and not has_oauth_hint and 2 <= len(raw) <= 5:
        username, password, *extra = raw
        email_login = bool(_EMAIL_RE.fullmatch(username))
        if _looks_login(username) or email_login:
            entry = {"username": username.lstrip("@"), "password": password}
            if not extra:
                return entry
            if len(extra) == 1 and _looks_totp(extra[0]):
                entry["totp_secret"] = _normalize_totp(extra[0])
                if email_login:
                    entry["email"] = username
                return entry
            if len(extra) in (2, 3) and _EMAIL_RE.fullmatch(extra[0]):
                entry.update(email=extra[0], email_password=extra[1])
                if len(extra) == 3:
                    if not _looks_totp(extra[2]):
                        return None
                    entry["totp_secret"] = _normalize_totp(extra[2])
                return entry
            if (len(extra) == 2 and _REGION_RE.fullmatch(extra[0])
                    and _looks_totp(extra[1])):
                return {**entry, "totp_secret": _normalize_totp(extra[1])}
        if (len(raw) == 5 and email_login and _looks_login(raw[1])
                and _REGION_RE.fullmatch(raw[3]) and _looks_totp(raw[4])):
            return {"username": raw[1].lstrip("@"), "password": raw[2],
                    "email": username, "totp_secret": _normalize_totp(raw[4])}
        if len(raw) == 3 and _looks_login(password):
            if _looks_totp(username):
                return {"username": password.lstrip("@"), "password": raw[2],
                        "totp_secret": _normalize_totp(username)}
            if not email_login and not _looks_login(username) and _looks_totp(raw[2]):
                return {"username": password.lstrip("@"), "password": username,
                        "totp_secret": _normalize_totp(raw[2])}

    # 2. Гибкий разбор по сигнатурам (ориентир — Muted Code credentials.py):
    #    распознаём email, client_id (UUID), refresh_token, TOTP, регион и
    #    оставшиеся пары логин/пароль и пароль почты в любом порядке.
    tokens = list(enumerate(raw))
    taken: set[int] = set()

    # 2a. Email (если несколько — предпочитаем не позицию 1 при логине в позиции 0,
    #     чтобы пароль вида `p@ss.com` не перебивал настоящую почту).
    email = email_idx = None
    email_cands = [(idx, tok) for idx, tok in tokens if _EMAIL_RE.fullmatch(tok)]
    if email_cands:
        if len(email_cands) > 1 and email_cands[0][0] == 1 and _looks_login(raw[0]):
            email_idx, email = email_cands[1]
        else:
            email_idx, email = email_cands[0]
        taken.add(email_idx)

    # 2b. OAuth2 client_id (UUID)
    client_id = None
    for idx, tok in tokens:
        if idx not in taken and _looks_uuid(tok):
            client_id = tok
            taken.add(idx)
            break

    # 2c. OAuth2 refresh_token (самый длинный подходящий токен)
    refresh_token = None
    rt_cands = [(idx, tok) for idx, tok in tokens if idx not in taken and _looks_refresh_token(tok)]
    if rt_cands:
        rt_idx, refresh_token = max(rt_cands, key=lambda item: len(item[1]))
        taken.add(rt_idx)

    # Неполная OAuth-пара без второго элемента невалидна для OAuth — строку не искажаем
    if bool(client_id) != bool(refresh_token):
        return None

    # 2d. TOTP secret (если не вытащен заранее как spaced).
    #     В 6-польных OAuth-комбо (ровно 3 свободных токена при наличии email:
    #     user + pass + mail_pass) пароль может случайно быть 16-символьным base32 —
    #     в этом случае не крадём его в TOTP.
    totp = spaced_totp
    remaining_count = len(tokens) - len(taken)
    if totp is None and not (email is not None and refresh_token and client_id and remaining_count == 3):
        totp_cands = [idx for idx, tok in tokens if idx not in taken and _looks_totp(tok)]
        if totp_cands:
            totp_idx = min(totp_cands, key=lambda i: (len(raw[i].rstrip("=")) <= 24, i == 0, i))
            totp = _normalize_totp(raw[totp_idx])
            taken.add(totp_idx)

    rest = [(idx, tok) for idx, tok in tokens if idx not in taken]

    # Убираем явные заглушки (`None`, `null`, `-`, `N/A`) из опциональных хвостов,
    # пока остаётся достаточно полей (минимум 3 при email, иначе 2).
    min_with_email = 3 if (email is not None and not (refresh_token and client_id)) else 2
    if len(rest) > min_with_email:
        without_placeholders = [(idx, tok) for idx, tok in rest if not _is_placeholder(tok)]
        if len(without_placeholders) >= min_with_email:
            rest = without_placeholders

    # Убираем вторую (запасную) почту, если она осталась лишней среди неразобранных токенов
    if email is not None and len(rest) > 3:
        without_extra_email = [(idx, tok) for idx, tok in rest if not _EMAIL_RE.fullmatch(tok)]
        if len(without_extra_email) >= 2:
            rest = without_extra_email

    # Убираем опциональный ISO-регион (US, GB, ...), только когда полей с избытком:
    # при наличии почты 3 токена (user + pass + mail_pass) — это нормальный набор,
    # там 2-буквенный пароль или логин (`US`) трогать нельзя.
    min_needed = 3 if email is not None else 2
    if len(rest) > min_needed:
        without_region = [(idx, tok) for idx, tok in rest if not _REGION_RE.fullmatch(tok)]
        if len(without_region) >= min_needed:
            rest = without_region

    # Случай email-как-логин: осталась ровно 1 свободная строка (пароль TikTok) + email + (totp или OAuth)
    if email is not None and len(rest) == 1 and (totp or (refresh_token and client_id)):
        entry = {"username": email, "password": rest[0][1], "email": email}
        if totp:
            entry["totp_secret"] = totp
        if refresh_token and client_id:
            entry["refresh_token"] = refresh_token
            entry["client_id"] = client_id
        return entry

    # Определяем пару (email_password) и (username, password) из оставшихся токенов
    email_password = None
    if email is not None and len(rest) == 3:
        # Форматы с почтой, паролем почты, логином и паролем:
        #   mail:mail_pass:username:password(:refresh_token:client_id)
        #   username:password:mail:mail_pass(:refresh_token:client_id)
        #   mail:username:password:mail_pass...
        # Пароль почты ищем строго среди токенов после email: если email в конце
        # и после него ничего нет (например `user:pass:mailpass:mail`), гадать
        # нельзя. При наличии единственного логина L стараемся не забирать L+1,
        # чтобы пароль TikTok остался привязанным к логину.
        after_any = [item for item in rest if item[0] > email_idx]
        if after_any:
            login_idxs = [idx for idx, tok in rest if _looks_login(tok)]
            unique_login = login_idxs[0] if len(login_idxs) == 1 else None
            ordered = []
            for item in after_any:
                others = [x for x in rest if x[0] != item[0]]
                if not any(_looks_login(t) for _, t in others):
                    continue
                is_after_unique_login = (unique_login is not None and item[0] == unique_login + 1)
                is_adjacent_to_email = (item[0] == email_idx + 1)
                ordered.append(((is_after_unique_login, not is_adjacent_to_email, item[0]), item, others))
            if ordered:
                ordered.sort(key=lambda x: x[0])
                _, ep_item, others = ordered[0]
                email_password = ep_item[1]
                rest = others

    # Email-как-логин + пароль почты + пароль TikTok + OAuth2:
    # 1) ни один из двух оставшихся токенов не похож на логин (`mail:MailPass!1:TtPass!2:rt:cid`);
    # 2) либо токен сразу после email НЕ похож на логин (`mail:MailPass!1:ttpass123:rt:cid`),
    #    чтобы не переворачивать пароль TikTok в username, а пароль почты в пароль TikTok.
    if email is not None and len(rest) == 2 and refresh_token and client_id:
        adj = [item for item in rest if item[0] == email_idx + 1]
        if adj and not _looks_login(adj[0][1]):
            ep_item = adj[0]
            pwd_item = next(item for item in rest if item[0] != ep_item[0])
            entry = {
                "username": email,
                "password": pwd_item[1],
                "email": email,
                "email_password": ep_item[1],
                "refresh_token": refresh_token,
                "client_id": client_id,
            }
            if totp:
                entry["totp_secret"] = totp
            return entry

    if len(rest) != 2:
        return None

    # Выбираем username и password из оставшейся пары
    first, second = rest[0], rest[1]
    first_login = _looks_login(first[1])
    second_login = _looks_login(second[1])
    if first_login and not second_login:
        login_item, pwd_item = first, second
    elif second_login and not first_login:
        login_item, pwd_item = second, first
    elif first_login and second_login:
        login_item, pwd_item = first, second
    else:
        return None

    username = login_item[1].lstrip("@")
    password = pwd_item[1]
    if not username or not password:
        return None

    # Если в строке больше 2 исходных полей, но не распознан ни один источник кода
    # (нет ни TOTP, ни почты с паролем/OAuth), считаем строку неразобранной —
    # так мусор вроде `user:pass:notacode` не проскочит тихо.
    if len(raw) > 2 and not totp and not (email and (email_password or (refresh_token and client_id))):
        return None

    entry = {"username": username, "password": password}
    if totp:
        entry["totp_secret"] = totp
    if email:
        entry["email"] = email
    if email_password and not _is_placeholder(email_password):
        entry["email_password"] = email_password
    if refresh_token and client_id:
        entry["refresh_token"] = refresh_token
        entry["client_id"] = client_id
    return entry


def _is_multiline_label_line(line: str, field: str, val: str) -> bool:
    """Отличает строку многострочного подписанного блока (`Логин: user`,
    `username=user`, `Почта:a@b.com`) от обычной пары `user:pass` без пробела."""
    if re.search(r"[:=—]\s|\s[:=—]|\s+-\s+|=", line):
        return True
    key_part = re.split(r"[:=—]", line, maxsplit=1)[0].strip().lower()
    if any(ord(ch) > 127 for ch in key_part) or "_" in key_part or " " in key_part:
        return True
    if field == "email" and _EMAIL_RE.fullmatch(val):
        return True
    if field == "client_id" and _normalize_client_id(val):
        return True
    if field == "refresh_token" and _looks_refresh_token(val):
        return True
    return False


def _split_bulk_records(text: str) -> list:
    """Готовит записи из многострочного текста: обычные однострочные аккаунты
    идут построчно, а подряд идущие подписанные строки (`Логин: ...` / `Пароль: ...`
    / `Почта: ...`) собираются в один блок. Возвращает [(line_numbers, entry_or_None)]."""
    lines = text.splitlines()
    out = []
    block_fields = {}
    block_items = []  # [(line_no, raw_line)]

    def flush_block():
        nonlocal block_fields, block_items
        if not block_items:
            return
        if len(block_items) >= 2:
            entry = _build_labeled_entry(block_fields)
            if entry is not None:
                out.append(([ln for ln, _ in block_items], entry))
            else:
                for ln, _ in block_items:
                    out.append(([ln], None))
        else:
            ln, raw_l = block_items[0]
            out.append(([ln], _parse_account_line(raw_l)))
        block_fields = {}
        block_items = []

    for i, rawline in enumerate(lines, start=1):
        line = rawline.lstrip("\ufeff").strip()
        if not line or line.startswith("#"):
            flush_block()
            continue
        # Сначала проверяем однострочный подписанный формат (`mail=...; username=...`)
        if _parse_labeled_line(line) is not None:
            flush_block()
            out.append(([i], _parse_labeled_line(line)))
            continue
        # Одиночная подписанная строка без разделителей полей -> копим в многострочный блок
        if not re.search(r"[|;,	]", line):
            field, val = _match_label_pair(line)
            if field and _is_multiline_label_line(line, field, val):
                if field in block_fields:
                    flush_block()
                block_fields[field] = val
                block_items.append((i, line))
                continue
        flush_block()
        out.append(([i], _parse_account_line(line)))

    flush_block()
    return out


def add_accounts_bulk(text: str) -> dict:
    """Массовое добавление: по одному аккаунту на строку (либо многострочный
    подписанный блок `Логин: ... / Пароль: ... / Почта: ...`). Строку разбирает
    _parse_account_line: первые две части — логин и пароль по порядку, дальше
    поля по виду. Достаточно логина и пароля; источник кода необязателен.
    JSON с куки импортируется целиком после проверки владельца сервером.
    Пустые строки и строки с '#' пропускаются.

    Ответ — {"added": [username, ...], "updated": [{"username", "replaced"}],
    "errors": [{"line", "reason"}]}; ключа "updated" нет, когда перезаписей
    не было. Ни в одном ключе нет содержимого строки: строка несёт пароль и
    2FA-секрет, поэтому ошибка называет только номер строки и причину
    (какая именно строка не разобралась, видно по номеру в поле ввода).

    Существующий username обновляется (не дубль): он уходит в "updated" и в
    "added" не попадает. Каждая запись updated — {"username", "replaced"}:
    перечислены поля, значение которых строка заменила (пароль, 2FA-секрет,
    почта...). Поля, которых в строке нет, у аккаунта сохраняются и заменой не
    считаются.
    """
    if not isinstance(text, str) or not text.strip():
        raise ValueError("вставьте логин с паролем или JSON с куки TikTok")
    clean_text = text.lstrip("\ufeff")
    if clean_text.lstrip().startswith(('[', '{')):
        return _add_cookie_account(clean_text)

    added, updated, errors = [], [], []
    with _lock:
        raw = _read_raw()
        accounts = raw["accounts"]
        for line_nums, entry in _split_bulk_records(clean_text):
            if entry is None:
                for ln in line_nums:
                    errors.append({"line": ln,
                                   "reason": "не удалось разобрать логин и пароль; "
                                             "2FA-секрет или почта с паролем необязательны"})
                continue
            username = entry["username"]
            idx = next((j for j, a in enumerate(accounts)
                        if isinstance(a, dict) and a.get("username") == username), None)
            if idx is None:
                accounts.append(entry)
                added.append(username)
            else:
                # поля, которых нет в строке, но были у аккаунта, сохраняем
                # (короткий формат не должен затирать почту/2FA/OAuth)
                old = accounts[idx]
                for k in _ACCOUNT_OPTIONAL_FIELDS:
                    if k not in entry and isinstance(old.get(k), str) and old[k].strip():
                        entry[k] = old[k]
                for key in _SESSION_METADATA:
                    if key in old:
                        entry[key] = old[key]
                replaced = sorted(k for k in entry
                                  if k != "username" and old.get(k) != entry[k])
                accounts[idx] = entry
                updated.append({"username": username, "replaced": replaced})
        if added or updated:
            _write_json(paths.here(ACCOUNTS_FILE), raw)
    result = {"added": added, "updated": updated, "errors": errors}
    if not updated:
        del result["updated"]
    return result


def _add_cookie_account(text: str) -> dict:
    """Save only a server-confirmed owner and token; preserve saved credentials."""
    from . import client_session, cloud, proxy_pool, remote
    # Invalid JSON must never fall through to credential-line guessing.
    client_session.normalize_cookie_import(text)
    account_path = paths.here(ACCOUNTS_FILE)
    with _lock:
        before_accounts = account_path.read_bytes() if account_path.exists() else None
    try:
        verified = cloud.import_cookies(text)
    except proxy_pool.NoAliveProxy:
        raise ValueError('Нет рабочего прокси для проверки куки') from None
    except remote.RemoteError:
        raise ValueError('Сервер не подтвердил сессию по куки') from None
    username, token = verified['username'], verified['state']
    with cloud._lock(username), _lock:
        current_accounts = account_path.read_bytes() if account_path.exists() else None
        if current_accounts != before_accounts:
            raise ValueError('Список аккаунтов изменился во время проверки куки')
        raw = _read_raw()
        existed = any(isinstance(a, dict) and a.get('username') == username for a in raw['accounts'])
        if not existed:
            raw['accounts'].append({'username': username})
        path = client_session.state_file(username)
        generation = verified.get('generation', client_session.state_generation(path))
        previous = verified.get('previous_state', path.read_bytes() if path.exists() else None)
        client_session.commit_cookie_import(
            path, token, generation, previous,
            lambda: _write_json(account_path, raw), verified.get('device_update'))
    if existed:
        return {'added': [], 'updated': [{'username': username, 'replaced': ['session']}], 'errors': []}
    return {'added': [username], 'errors': []}


def add_account(data: dict) -> dict:
    """Добавляет аккаунт или обновляет существующий с тем же username.

    data: {username, password, totp_secret?, email?, email_password?}.
    username и есть логин. Обязательны username и password; источник кода
    (totp_secret либо email вместе с email_password) необязателен. Все — непустые строки,
    иначе ValueError (текст человеческий, без секретов). Перезапись
    существующего username — обновление полей (не дубликат). Возвращает
    запись БЕЗ секретов: {"username", "has_email", "has_session"}.
    """
    if not isinstance(data, dict):
        raise ValueError("ожидается JSON-объект с полями username и password")
    for field in ("username", "password"):
        v = data.get(field)
        if not isinstance(v, str) or not v.strip():
            raise ValueError(f"{field} обязателен и должен быть непустой строкой")

    def _clean(field):
        v = data.get(field)
        if v is None:
            return None
        if not isinstance(v, str) or not v.strip():
            raise ValueError(f"{field} должен быть непустой строкой или отсутствовать")
        return v.strip()

    totp = _clean("totp_secret")
    email = _clean("email")
    email_password = _clean("email_password")
    refresh_token = _clean("refresh_token")
    client_id = _clean("client_id")
    entry = {"username": data["username"], "password": data["password"]}
    if totp:
        entry["totp_secret"] = totp
    if email:
        entry["email"] = email
    if email_password:
        entry["email_password"] = email_password
    if refresh_token:
        entry["refresh_token"] = refresh_token
    if client_id:
        entry["client_id"] = client_id

    username = entry["username"]
    with _lock:
        raw = _read_raw()
        accounts = raw["accounts"]
        idx = next((i for i, a in enumerate(accounts)
                    if isinstance(a, dict) and a.get("username") == username), None)
        if idx is None:
            accounts.append(entry)
        else:
            for key in _SESSION_METADATA:
                if key in accounts[idx]:
                    entry[key] = accounts[idx][key]
            accounts[idx] = entry
        _write_json(paths.here(ACCOUNTS_FILE), raw)

    return {"username": username,
            "has_email": _has_email_source(entry),
            "has_session": _has_session(username)}


def update_account(username: str, patch: dict) -> dict:
    """Ручная правка одного аккаунта — пароль сменился, логин определился

    неверно при массовой вставке и т.п. (не путать с add_account: там
    приходит уже готовая запись целиком, а сюда — только то, что человек
    поправил).

    patch: {username?, password?, totp_secret?, email?, email_password?} —
    непустые строки; поле отсутствует или не прислано -> значение
    аккаунта не трогаем. Пустая строка ЧИСТИТ поле (кроме username/password —
    они обязательны всегда): так снимается totp_secret при переходе на почту
    и наоборот, и email/email_password, когда их больше нет. Итоговая
    запись обязана сохранить логин и пароль либо импортированную сессию;
    источник кода необязателен. Иначе ValueError, ничего не меняется.

    Смена username — это переименование существующей записи (jar сессии и
    накопленные profile/avatar/posts в data.db переезжают на новое имя, а не
    теряются); столкновение с уже существующим другим username — ValueError.

    Возвращает запись БЕЗ секретов, как list_accounts(): {"username",
    "has_session", "has_totp", "has_email", "avatar", "profile"}.
    """
    if not isinstance(username, str) or not username:
        raise ValueError("нужен username существующего аккаунта")
    if not isinstance(patch, dict):
        raise ValueError("ожидается JSON-объект с правками")

    def _field(key, required=False):
        """Строка или None (поле не прислано) либо "" (поле сброшено)."""
        if key not in patch:
            return None
        v = patch[key]
        if v is None:
            v = ""
        if not isinstance(v, str):
            raise ValueError(f"{key} должен быть строкой")
        v = v.strip()
        if required and not v:
            raise ValueError(f"{key} не может быть пустым")
        return v

    from . import config

    new_username = _field("username", required=True)
    password = _field("password")
    totp = _field("totp_secret")
    email = _field("email")
    email_password = _field("email_password")
    refresh_token = _field("refresh_token")
    client_id = _field("client_id")

    with _lock:
        raw = _read_raw()
        accounts = raw["accounts"]
        idx = next((i for i, a in enumerate(accounts)
                    if isinstance(a, dict) and a.get("username") == username), None)
        if idx is None:
            raise ValueError(f"аккаунт {username} не найден")
        old = accounts[idx]

        final_username = new_username if new_username is not None else username
        if final_username != username and old.get("registration_job"):
            from . import client_session
            if any(path.exists() for path in client_session._account_files(username) if path.name.endswith(".state")):
                raise ValueError("Сохранённый вход привязан к прежней записи. Смена username выполняется через «Профиль TikTok»; локальную запись сейчас переименовать нельзя")
        if final_username != username and any(
                isinstance(a, dict) and a.get("username") == final_username
                for a in accounts):
            raise ValueError(f"аккаунт {final_username} уже существует")

        final_password = password if password is not None else old.get("password")
        if not final_password and (old.get('password') or not _has_session(username)):
            raise ValueError('Для аккаунта без сохранённой сессии нужен пароль')
        entry = {"username": final_username}
        for key in _SESSION_METADATA:
            if key in old:
                entry[key] = old[key]
        if final_password:
            entry['password'] = final_password
        for key, incoming in (("totp_secret", totp), ("email", email),
                              ("email_password", email_password),
                              ("refresh_token", refresh_token),
                              ("client_id", client_id)):
            value = incoming if incoming is not None else old.get(key)
            if value:
                entry[key] = value

        account_path = paths.here(ACCOUNTS_FILE)
        original_accounts = account_path.read_bytes() if final_username != username else b""
        accounts[idx] = entry
        _write_json(account_path, raw)
        if final_username != username:
            from . import client_session
            try:
                client_session.rename_jar(username, final_username)
            except OSError:
                _restore_json(account_path, original_accounts)
                raise

        if config.get("default_account") == username and final_username != username:
            try:
                config.update({"default_account": final_username})
            except OSError:
                pass  # аккаунт уже переименован — дефолт просто устареет

    if final_username != username:
        from . import avatars
        avatars.rename(username, final_username)

    from . import avatars, client_session, profiles
    facts = client_session.session_facts(final_username)
    return {"username": final_username,
            "has_session": _has_session(final_username),
            "has_totp": bool(entry.get("totp_secret")),
            "has_email": _has_email_source(entry),
            "avatar": avatars.versions().get(final_username),
            "profile": profiles.summaries().get(final_username),
            "region": facts["region"],
            "lang": facts["lang"]}


def _exists(username: str) -> bool:
    with _lock:
        return any(isinstance(account, dict) and account.get("username") == username
                   for account in _read_raw()["accounts"])


def _keep_device(username: str, new_device: bool, strict: bool = True) -> None:
    """Перед стиранием входа: без смены устройства компьютер аккаунта
    сохраняется (cloud.keep_device) — следующий вход будет с ним. strict —
    сбой сети отменяет действие (пользователь просил оставить компьютер, и
    молча его потерять нельзя); без strict — только пишется в лог (бан посреди
    кампании не должен вставать из-за сервера)."""
    if new_device:
        return
    from . import client_device, client_session, cloud, remote
    for profile in client_device.BROWSER_PROFILES:
        with client_device.use_browser_profile(profile):
            try:
                if not client_session.has_session(username):
                    continue
                cloud.keep_device(username)
            except (remote.RemoteError, OSError) as exc:
                if strict:
                    raise
                print(f"[accounts] {username}: компьютер аккаунта не сохранён ({exc})")


def remove_account(username: str, new_device: bool = False) -> bool:
    """Убирает аккаунт из accounts.json и удаляет его файл cookies.

    Возвращает True, если аккаунт был найден и удалён; False — такого
    username в файле нет (файл при этом не трогается). Отсутствующий jar —
    не ошибка. new_device — стереть и компьютер аккаунта; без него он
    остаётся, и аккаунт, добавленный снова, войдёт с той же машины.
    """
    if not isinstance(username, str) or not username or not _exists(username):
        return False
    _keep_device(username, new_device)
    from . import client_session as SM, avatars, cloud, eventlog, profiles
    with cloud._lock(username), _lock:
        raw = _read_raw()
        accounts = raw["accounts"]
        idx = next((i for i, a in enumerate(accounts)
                    if isinstance(a, dict) and a.get("username") == username), None)
        if idx is None:
            return False
        account_path = paths.here(ACCOUNTS_FILE)
        original_accounts = account_path.read_bytes()
        conflict_marker = profiles.identity_conflict_marker(username)
        accounts.pop(idx)
        _write_json(account_path, raw)
        try:
            SM.clear_session(username, new_device=new_device)
        except OSError:
            _restore_json(account_path, original_accounts)
            raise
        if avatars.remove(username):  # и аватарку, и профиль с постами
            profiles.forget_identity_conflict(username, conflict_marker)
    eventlog.say("аккаунт удалён из списка, компьютер %s"
                 % ("стёрт" if new_device else "сохранён"), "warn", username, "accounts")
    return True


def clear_session(username: str, new_device: bool = False) -> dict:
    """Очищает локальную авторизацию, не удаляя аккаунт из списка.

    Удаляется только сохранённый jar и связанный с ним кэш живости; сетевых
    запросов нет. Пароль, источник кода, профиль, аватарка и история
    публикаций остаются, поэтому аккаунт можно сразу авторизовать заново.
    Повторный вызов после уже выполненной очистки успешен и возвращает
    files_removed=0.

    Возвращает {username, session_cleared, files_removed}. Неизвестный
    аккаунт — ValueError: нельзя по произвольному имени удалять файлы из
    sessions, даже несмотря на безопасное преобразование имени файла.

    new_device — стереть и компьютер аккаунта (следующий вход — с новым);
    без него компьютер сохраняется запросом к серверу, и сбой сети —
    RemoteError: вход тогда не стирается.
    """
    if not isinstance(username, str) or not username:
        raise ValueError("нужен username существующего аккаунта")
    if not _exists(username):
        raise ValueError(f"аккаунт {username} не найден")

    _keep_device(username, new_device)
    from . import client_session, eventlog
    removed = client_session.clear_session(username, new_device=new_device)
    eventlog.say("вход забыт, компьютер %s" % ("стёрт" if new_device else "сохранён"),
                 "warn", username, "accounts")
    return {"username": username, "session_cleared": True,
            "files_removed": removed}


def mark_banned(username: str, reason: str = "", keep_session: bool = False) -> bool:
    """Убирает аккаунт из accounts.json (он забанен/удалён у TikTok — вход не
    выйдет) и переносит его запись в banned.json со временем и причиной.

    Возвращает True, если аккаунт был в списке и перенесён; False — такого
    username в accounts.json нет. Секреты остаются в записи (banned.json тот
    же приватный файл, что accounts.json), чтобы аккаунт можно было вернуть
    вручную, если бан оказался ошибкой. Файл sessions/<имя>.json и
    аватарка удаляются — сессия всё равно мёртва. keep_session=True — оставить
    их: аккаунт приостановлен, а не удалён (login.KEEP_SESSION_CODES), и после
    снятия приостановки «Вернуть» отдаст его с живой сессией."""
    import time
    if not isinstance(username, str) or not username:
        return False
    with _lock:
        raw = _read_raw()
        accounts = raw["accounts"]
        idx = next((i for i, a in enumerate(accounts)
                    if isinstance(a, dict) and a.get("username") == username), None)
        if idx is None:
            return False
        entry = accounts.pop(idx)
        _write_json(paths.here(ACCOUNTS_FILE), raw)
        banned = _read_raw(BANNED_FILE)
        # повторный бан того же имени не плодит дублей: обновляем запись
        banned["accounts"] = [a for a in banned["accounts"]
                              if not (isinstance(a, dict) and a.get("username") == username)]
        banned["accounts"].append({**entry, "banned_at": int(time.time()),
                                   "ban_reason": (reason or "").strip()})
        _write_json(paths.here(BANNED_FILE), banned)
    if keep_session:
        return True
    # компьютер остаётся: «Вернуть» и новый вход — с той же машины
    _keep_device(username, new_device=False, strict=False)
    from . import client_session as SM
    try:
        SM.clear_session(username)  # и куки, и строку состояния у сервера
    except OSError:
        pass
    from . import avatars
    avatars.remove(username)
    return True


def list_banned() -> list:
    """Забаненные аккаунты для UI: [{"username", "banned_at", "ban_reason"}]
    (без секретов), новые сверху."""
    out = []
    for a in _read_raw(BANNED_FILE)["accounts"]:
        if isinstance(a, dict) and a.get("username"):
            out.append({"username": str(a["username"]),
                        "banned_at": a.get("banned_at"),
                        "ban_reason": a.get("ban_reason") or ""})
    out.sort(key=lambda a: a.get("banned_at") or 0, reverse=True)
    return out


def restore_banned(username: str) -> bool:
    """Возвращает аккаунт из banned.json обратно в accounts.json (если бан
    оказался ошибкой). True — вернули; False — такого нет среди забаненных."""
    if not isinstance(username, str) or not username:
        return False
    with _lock:
        banned = _read_raw(BANNED_FILE)
        idx = next((i for i, a in enumerate(banned["accounts"])
                    if isinstance(a, dict) and a.get("username") == username), None)
        if idx is None:
            return False
        entry = banned["accounts"].pop(idx)
        entry.pop("banned_at", None)
        entry.pop("ban_reason", None)
        _write_json(paths.here(BANNED_FILE), banned)
        raw = _read_raw()
        if not any(isinstance(a, dict) and a.get("username") == username
                   for a in raw["accounts"]):
            raw["accounts"].append(entry)
            _write_json(paths.here(ACCOUNTS_FILE), raw)
    return True


def rotate_to_end(username: str) -> None:
    """Перекладывает запись username в конец списка accounts (ротация
    очереди кампании: следующий запуск начнёт с того, кто дольше всех ждал).

    Под тем же _lock, что и все остальные записи accounts.json —
    параллельные воркеры кампании не затирают ротации друг друга. Ошибки
    чтения/записи печатаются и глотаются (ротация — не критичная операция,
    кампания не должна падать из-за неё)."""
    if not isinstance(username, str) or not username:
        return
    with _lock:
        try:
            raw = _read_raw()
        except (OSError, ValueError) as exc:
            print(f"[accounts] не удалось прочитать accounts.json для ротации: "
                  f"{type(exc).__name__}: {exc}")
            return
        accounts = raw.get("accounts")
        if not isinstance(accounts, list):
            return
        idx = next((i for i, a in enumerate(accounts)
                    if isinstance(a, dict) and a.get("username") == username), None)
        if idx is None:
            return
        accounts.append(accounts.pop(idx))
        try:
            _write_json(paths.here(ACCOUNTS_FILE), raw)
        except OSError as exc:
            print(f"[accounts] не удалось записать accounts.json после ротации "
                  f"{username}: {type(exc).__name__}: {exc}")


def secrets_of(username: str) -> dict:
    """Пароль и источник кода аккаунта — для формы ручной правки (GET

    /api/accounts/secrets), единственное сознательное исключение из правила
    «секреты наружу не отдаются» (см. правила модуля выше): владелец должен
    видеть, что сейчас сохранено, чтобы свериться посимвольно и найти
    опечатку. НЕ логировать возвращённое значение и не подмешивать ни в
    list_accounts(), ни в любой ответ, который уходит массово по всем
    аккаунтам.

    Возвращает {"password", "totp_secret", "email", "email_password"} —
    только то, что реально сохранено (ключа нет, если поля не было).
    ValueError — такого username нет.
    """
    if not isinstance(username, str) or not username:
        raise ValueError("нужен username существующего аккаунта")
    for acc in _read_raw()["accounts"]:
        if isinstance(acc, dict) and acc.get("username") == username:
            return {k: acc[k] for k in ("password", "totp_secret", "email", "email_password", "refresh_token", "client_id")
                    if isinstance(acc.get(k), str) and acc[k]}
    raise ValueError(f"аккаунт {username} не найден")


def load_account(name: str = None) -> dict:
    """Полная запись аккаунта (с секретами — только для внутреннего
    использования: login/batch_publish; наружу НИКОГДА).

    name=None -> аккаунт по умолчанию из config (default_account):
    пусто/не задан -> ValueError. Файла нет -> создаётся {"accounts": []},
    дальше обычный поиск. Не найден -> ValueError (не StopIteration!).
    """
    from . import config
    if name is None:
        name = config.get("default_account")
        if not name or not str(name).strip():
            raise ValueError("аккаунт по умолчанию не выбран — "
                             "добавьте аккаунт и войдите")
    for acc in _read_raw()["accounts"]:
        if isinstance(acc, dict) and acc.get("username") == name:
            return acc
    raise ValueError(f"аккаунт {name} не найден — "
                     "добавьте его в разделе «Аккаунты»")
