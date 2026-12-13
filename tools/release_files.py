"""Checks shared by the public Git tree, frontend and release archives."""
import re
import struct
from pathlib import PurePosixPath

PRIVATE_NAMES = {
    "accounts.json", "banned.json", "config.json", "ts_guard_config.json",
    "state.key", "keys.txt", "post_limits.json", "proxies.txt", "agents.md",
    ".npmrc", ".pypirc", ".netrc", "id_rsa", "id_ed25519", "credentials.json", "secrets.json", "cookies.json",
}
PRIVATE_SUFFIXES = (
    ".har", ".jar", ".jar.bak", ".key", ".state", ".p12", ".pfx", ".jks", ".sqlite", ".sqlite3",
    ".db", ".db-wal", ".db-shm", ".db-journal", ".log", ".bak", ".bundle", ".patch",
    ".zip", ".tar", ".tar.gz", ".tgz", ".tar.zst", ".tar.xz", ".tar.bz2", ".7z", ".rar", ".pdb", ".debug", ".map",
)
PRIVATE_DIRS = {".git", ".ssh", ".venv", ".claude", ".codex", "sessions", "profile-edits", "registration"}
SECRET = re.compile(
    rb"-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY-----"
    rb"|\b(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,}"
    rb"|(?:AKIA|ASIA)[A-Z0-9]{16}|glpat-[A-Za-z0-9_-]{20,}|xox[baprs]-[A-Za-z0-9-]{20,})\b"
)


def private_path(name: str) -> bool:
    path = PurePosixPath(name.replace("\\", "/").casefold())
    return (
        path.name in PRIVATE_NAMES
        or path.name.startswith(("tiktok_cookies", ".env.", ".nimbus-recovery"))
        or path.name == ".env"
        or path.name.endswith(PRIVATE_SUFFIXES)
        or any(part in PRIVATE_DIRS or part.endswith(".dsym") for part in path.parts)
    )


def allowed_ui_path(name: str) -> bool:
    """Only Vite output and the files published under web/public/ belong in ui/."""
    if name in {"index.html", "theme.js", "favicon.svg", "flags/LICENSE"}:
        return True
    folder, _, filename = name.partition("/")
    if not filename or "/" in filename:
        return False
    if folder == "flags":
        return filename.endswith(".svg")
    return folder == "assets" and filename.endswith((".js", ".css", ".woff2", ".svg"))


def elf_debug_sections(data: bytes) -> bool:
    """Check the section name table of Linux x86-64 binaries, not strings in code."""
    if not data.startswith(b"\x7fELF"):
        return False
    if len(data) < 64 or data[4:6] != b"\x02\x01":
        raise ValueError("Expected a 64-bit little-endian ELF file")
    offset, = struct.unpack_from("<Q", data, 40)
    stride, count, strings = struct.unpack_from("<HHH", data, 58)
    if not offset and not count:
        return False
    if stride < 64 or not 0 < strings < count or offset + count * stride > len(data):
        raise ValueError("Invalid ELF section table")
    start, size = struct.unpack_from("<QQ", data, offset + strings * stride + 24)
    if start + size > len(data):
        raise ValueError("Invalid ELF section names")
    for pos in range(offset, offset + count * stride, stride):
        index, = struct.unpack_from("<I", data, pos)
        if index >= size:
            raise ValueError("Invalid ELF section name")
        if data.startswith((b".debug_", b".zdebug_"), start + index, start + size):
            return True
    return False
