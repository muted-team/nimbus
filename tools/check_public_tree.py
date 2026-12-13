"""Reject private service code and user data from the distributable client tree."""
import ast
from pathlib import Path
import subprocess
import sys

if __package__:
    from .release_files import SECRET, allowed_ui_path, private_path
else:
    from release_files import SECRET, allowed_ui_path, private_path

ROOT = Path(__file__).resolve().parents[1]
BLOCKED_MODULES = {"server", "signing", "signers", "ticket_guard", "login", "totp", "mailcode",
                   "set_account", "session_manager", "device", "profile_fetch", "publish",
                   "tos_upload", "video_upload", "studio", "delete_post", "api", "waf", "anon"}


def inspect_file(relative: Path, data: bytes) -> list[str]:
    errors = []
    if (private_path(relative.as_posix())
            or relative.parts[0].casefold() in ("server", "logs", "media", "assets")
            or relative.suffix.lower() in (".exe", ".dll", ".so", ".dylib", ".pyd", ".pyc")
            or (relative.suffix.lower() == ".pem" and relative.as_posix() != "modules/ca.pem")):
        errors.append(f"{relative}: private or generated file")
    if SECRET.search(data) or SECRET.search(relative.as_posix().encode()):
        errors.append(f"{relative}: possible credential")
    if relative.suffix == ".py" and relative.parts[0] == "modules":
        if relative.stem in BLOCKED_MODULES or relative.parts[1] in BLOCKED_MODULES:
            errors.append(str(relative) + ": service module")
        try:
            tree = ast.parse(data.decode("utf-8-sig"))
        except (ValueError, SyntaxError):
            return errors + [f"{relative}: invalid Python module"]
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    parts = alias.name.split(".")
                    if parts[0] == "server" or (parts[0] == "modules" and len(parts) > 1 and parts[1] in BLOCKED_MODULES):
                        errors.append(f"{relative}:{node.lineno}: imports private module")
            if not isinstance(node, ast.ImportFrom):
                continue
            if node.level:
                names = [(node.module or "").split(".")[0]] + [a.name for a in node.names]
            elif node.module == "modules":
                names = [a.name for a in node.names]
            elif (node.module or "").split(".")[0] == "server":
                names = ["server"]
            elif (node.module or "").startswith("modules."):
                names = [(node.module or "").split(".")[1]]
            else:
                continue
            for name in names:
                if name in BLOCKED_MODULES:
                    errors.append(f"{relative}:{node.lineno}: imports private module {name}")
    return errors


def violations(files: list[Path], *, ui=False) -> list[str]:
    errors = []
    for path in files:
        relative = path.relative_to(ROOT)
        if path.is_symlink():
            errors.append(f"{relative}: symbolic link")
        elif path.is_file():
            errors.extend(inspect_file(relative, path.read_bytes()))
            if ui and not allowed_ui_path(path.relative_to(ROOT / "ui").as_posix()):
                errors.append(f"{relative}: unexpected interface file")
    return errors


def outgoing_errors(lines) -> list[str]:
    """Git passes local ref, local object, remote ref and remote object on stdin."""
    revisions = []
    errors = []
    for line in lines:
        _, local, _, remote = line.split()
        if not local.strip("0"):
            continue
        if SECRET.search(line.encode()):
            errors.append("Possible credential in Git ref")
        if subprocess.check_output(["git", "cat-file", "-t", local], cwd=ROOT).strip() == b"tag":
            if SECRET.search(subprocess.check_output(["git", "cat-file", "tag", local], cwd=ROOT)):
                errors.append("Possible credential in Git tag")
        revisions.append(local + "^{commit}")
        if remote.strip("0"):
            revisions.append("^" + remote + "^{commit}")
    if not revisions:
        return []
    commits = subprocess.check_output(["git", "rev-list", *revisions], cwd=ROOT).splitlines()
    seen = set()
    for commit in commits:
        if SECRET.search(subprocess.check_output(["git", "cat-file", "commit", commit.decode()], cwd=ROOT)):
            errors.append(f"{commit[:10].decode()}: possible credential in commit metadata")
        tree = subprocess.check_output(["git", "ls-tree", "-rz", commit.decode()], cwd=ROOT)
        for record in tree.split(b"\0"):
            if not record or record in seen:
                continue
            seen.add(record)
            header, name = record.split(b"\t", 1)
            mode, kind, oid = header.split()
            relative = Path(name.decode())
            if kind != b"blob" or mode not in (b"100644", b"100755"):
                errors.append(f"{relative}: non-regular file in Git")
                continue
            data = subprocess.check_output(["git", "cat-file", "blob", oid.decode()], cwd=ROOT)
            errors.extend(inspect_file(relative, data))
    return errors


def main() -> int:
    if sys.argv[1:] == ["--pre-push"]:
        errors = outgoing_errors(sys.stdin)
    elif sys.argv[1:] == ["--ui"]:
        if not (ROOT / "ui/index.html").is_file() or (ROOT / "ui").is_symlink():
            raise SystemExit("Missing or linked interface")
        errors = violations(list((ROOT / "ui").rglob("*")), ui=True)
    elif not sys.argv[1:]:
        result = subprocess.run(["git", "ls-files", "--cached", "--others", "--exclude-standard", "-z"],
                                cwd=ROOT, check=True, capture_output=True)
        files = [ROOT / name.decode() for name in result.stdout.split(b"\0") if name]
        errors = violations(files)
        print(f"Public source check: {len(files)} files, {len(errors)} errors")
    else:
        raise SystemExit("Expected --pre-push, --ui or no arguments")
    for error in errors:
        print(SECRET.sub(b"[redacted]", error.encode()).decode())
    return int(bool(errors))


if __name__ == "__main__":
    raise SystemExit(main())
