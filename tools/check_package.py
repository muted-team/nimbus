"""Check release archives for source files, private data and missing UI."""
import json
import re
from pathlib import Path
import sys
import stat
import zipfile

if __package__:
    from .release_files import SECRET, allowed_ui_path, elf_debug_sections, private_path
else:
    from release_files import SECRET, allowed_ui_path, elf_debug_sections, private_path

ROOT = Path(__file__).resolve().parents[1]



def check(path: Path) -> list[str]:
    errors = []
    with zipfile.ZipFile(path) as archive:
        names = archive.namelist()
        nonempty = {name for name in names if archive.getinfo(name).file_size > 0}
        mac_dir = 'Nimbus.app/Contents/MacOS/'
        is_mac = any(name.startswith(mac_dir) for name in names)
        has_ui = (mac_dir + 'ui/index.html' in nonempty if is_mac else
                  any(name.endswith('/ui/index.html') for name in nonempty))
        has_app = (mac_dir + 'Nimbus' in nonempty if is_mac else
                   any(name.endswith(('/Nimbus.exe', '/Nimbus')) for name in nonempty))
        if not has_ui:
            errors.append("Interface is missing")
        if not has_app:
            errors.append("Application executable is missing")
        pointers = [name for name in names if name.endswith('/.nimbus-current')]
        if not is_mac:
            if len(pointers) != 1:
                errors.append("Exactly one runtime pointer is required")
            else:
                pointer = pointers[0]
                prefix = pointer.removesuffix('.nimbus-current')
                try:
                    runtime = archive.read(pointer).decode('ascii').removesuffix('\n')
                    if not re.fullmatch(r'runtime-v\d+\.\d+\.\d+', runtime):
                        raise ValueError('Invalid runtime pointer')
                    marker = json.loads(archive.read(prefix + '.nimbus-bootstrap.json'))
                    runtime_prefix = prefix + 'runtimes/' + runtime + '/'
                    runtime_marker = json.loads(archive.read(runtime_prefix + '.nimbus-runtime.json'))
                    if marker != {'format': 1} or runtime_marker != {'format': 1, 'version': runtime.removeprefix('runtime-v')}:
                        raise ValueError('Invalid bootstrap metadata')
                    suffix = '.exe' if prefix + 'Nimbus.exe' in names else ''
                    required = {prefix + 'Nimbus' + suffix, runtime_prefix + 'Nimbus-runtime' + suffix,
                                runtime_prefix + 'ui/index.html'}
                    if not required.issubset(nonempty):
                        raise ValueError('Selected runtime is incomplete')
                except (KeyError, ValueError, UnicodeError, TypeError):
                    errors.append("Selected runtime or bootstrap metadata is invalid")
        seen = set()
        for item in archive.infolist():
            name = item.filename
            parts = name.casefold().rstrip("/").split("/")
            normalized = "/".join(parts)
            if (name != item.orig_filename or "\\" in name or ":" in name
                    or any(part in ("", ".", "..", "tests", "server", "logs", "media", "__pycache__") for part in parts)
                    or stat.S_ISLNK(item.external_attr >> 16) or normalized in seen
                    or private_path(name)
                    or (not item.is_dir() and "/ui/" in normalized
                        and not allowed_ui_path("/".join(name.split("/")[parts.index("ui") + 1:])))
                    or normalized.endswith((".py", ".pyc", ".pyo", ".ts", ".tsx", ".jsx", ".cpp"))
                    or (normalized.endswith(".pem") and not normalized.endswith(("/modules/ca.pem", "/certifi/cacert.pem")))):
                errors.append("Unexpected file: " + name)
                continue
            seen.add(normalized)
            if item.is_dir():
                continue
            data = archive.read(item)
            if SECRET.search(data) or SECRET.search(name.encode()):
                errors.append("Possible credential: " + name)
            try:
                if elf_debug_sections(data):
                    errors.append("ELF debug sections: " + name)
            except ValueError:
                errors.append("Invalid ELF: " + name)
    return [SECRET.sub(b"[redacted]", error.encode()).decode() for error in errors]


def main() -> int:
    packages = list((ROOT / "dist").glob("*.zip"))
    if not packages:
        raise SystemExit("No release archive found")
    failed = False
    for package in packages:
        errors = check(package)
        print(package.name + ": " + ("OK" if not errors else "; ".join(errors)))
        failed = failed or bool(errors)
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
