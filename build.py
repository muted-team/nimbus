"""Build the open Nimbus client on the target operating system."""
import argparse
import json
import platform
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def nuitka_command(target: str, output: Path) -> list[str]:
    command = [sys.executable, "-m", "nuitka", "--standalone", "--enable-plugin=pywebview",
               "--assume-yes-for-downloads", "--remove-output",
               "--output-dir=" + str(output),
               "--output-filename=" + ("Nimbus-runtime.exe" if target == "win32" else "Nimbus-runtime" if target == "linux" else "Nimbus"),
               "--include-data-dir=ui=ui", "--include-data-file=CHANGELOG.md=CHANGELOG.md",
               "--include-data-file=modules/ca.pem=modules/ca.pem",
               "--include-package-data=certifi",
               "--include-data-file=LICENSE=LICENSE",
               "--include-data-file=THIRD_PARTY_NOTICES.md=THIRD_PARTY_NOTICES.md"]
    if target == "win32":
        command += ["--windows-console-mode=disable", "--windows-icon-from-ico=app.ico"]
    if target == "darwin":
        command += ["--macos-create-app-bundle", "--macos-app-name=Nimbus"]
    if target == "linux":
        # GTK3/WebKit use system typelibs; compiled GI stand-ins break dynamic overrides.
        command += ["--nofollow-import-to=gi.repository.*", "--include-package=gi.overrides",
                    "--no-deployment-flag=gi-runtime-namespaces",
                    "--no-deployment-flag=excluded-module-usage"]
    # Each package carries the toolkit used on its target OS.
    unwanted = {"win32": ("android", "cocoa", "gtk", "qt"),
                "linux": ("android", "cocoa", "winforms", "edgechromium"),
                "darwin": ("android", "gtk", "qt", "winforms", "edgechromium")}
    command += ["--nofollow-import-to=webview.platforms." + name for name in unwanted.get(target, ())]
    command += ["--nofollow-import-to=playwright", "--nofollow-import-to=server",
                "--nofollow-import-to=tests", str(ROOT / "app.py")]
    return command



def launcher_command(target: str, destination: Path) -> list[str]:
    source = str(ROOT / "native" / "bootstrap.cpp")
    if target == "win32":
        return ["cl", "/nologo", "/EHsc", "/std:c++17", "/MT", source,
                "/Fe:" + str(destination / "Nimbus.exe"),
                "/Fo:" + str(destination / "bootstrap.obj"),
                "/link", "/SUBSYSTEM:WINDOWS", "user32.lib"]
    if target == "linux":
        return ["g++", "-std=c++17", "-O2", "-static-libstdc++", "-static-libgcc",
                source, "-o", str(destination / "Nimbus")]
    raise ValueError("Native bootstrap is supported on Linux and Windows")


def assemble_installation(built: Path, destination: Path, target: str, version: str) -> None:
    """Package runtime and stable launcher; never copy userdata into a release."""
    if target not in ("linux", "win32"):
        built.rename(destination)
        return
    runtime_name = "runtime-v" + version
    destination.mkdir()
    runtimes = destination / "runtimes"
    runtimes.mkdir()
    runtime = runtimes / runtime_name
    built.rename(runtime)
    (runtime / ".nimbus-runtime.json").write_text(json.dumps({"format": 1, "version": version}) + "\n", encoding="ascii")
    subprocess.run(launcher_command(target, destination), cwd=ROOT, check=True)
    # Compiler intermediates do not belong in the distribution.
    (destination / "bootstrap.obj").unlink(missing_ok=True)
    (destination / ".nimbus-bootstrap.json").write_text(json.dumps({"format": 1}) + "\n", encoding="ascii")
    (destination / ".nimbus-current").write_bytes((runtime_name + "\n").encode("ascii"))

def strip_linux_debug(directory: Path) -> None:
    """Remove DWARF only from the packaged copies. Never modify linked dependencies."""
    from tools.release_files import elf_debug_sections

    for path in directory.rglob("*"):
        if path.is_symlink():
            raise SystemExit(f"Unexpected symlink in Linux package: {path.name}")
        if not path.is_file():
            continue
        with path.open("rb") as stream:
            if stream.read(4) != b"\x7fELF":
                continue
        if not elf_debug_sections(path.read_bytes()):
            continue
        with tempfile.TemporaryDirectory(dir=directory.parent) as tmp:
            output = Path(tmp) / path.name
            subprocess.run(["objcopy", "--strip-debug", str(path), str(output)], check=True)
            data = output.read_bytes()
            if not data.startswith(b"\x7fELF") or elf_debug_sections(data):
                raise SystemExit(f"Could not remove debug information: {path.name}")
            shutil.copymode(path, output)
            output.replace(path)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--skip-frontend", action="store_true")
    args = parser.parse_args()
    from modules import changelog
    version = changelog.load()["version"]
    if not version:
        raise SystemExit("CHANGELOG.md has no release version")
    target = "linux" if sys.platform.startswith("linux") else sys.platform
    output = ROOT / "build" / (target + "-" + platform.machine())
    command = nuitka_command(target, output)
    if args.dry_run:
        print(" ".join(command))
        return 0
    if not args.skip_frontend:
        npm = shutil.which("npm.cmd" if target == "win32" else "npm")
        if not npm:
            raise SystemExit("Node.js/npm is required to build the interface")
        for step in ((npm, "ci"), (npm, "run", "build:app")):
            subprocess.run(step, cwd=ROOT / "web", check=True)
    if not (ROOT / "ui" / "index.html").is_file():
        raise SystemExit("Build the interface first: npm run build:app")
    output.mkdir(parents=True, exist_ok=True)
    if (output / "app.dist").exists() or (output / "app.app").exists():
        raise SystemExit("Build output already exists; use a clean checkout for a release")
    subprocess.run([sys.executable, "tools/check_public_tree.py", "--ui"], cwd=ROOT, check=True)
    subprocess.run(command, cwd=ROOT, check=True)
    built = output / ("app.app" if target == "darwin" else "app.dist")
    # pywebview distributes support files for every OS; this client does not
    # include the Android bridge or fallback CEF/.NET source references.
    for extra in built.rglob("pywebview-android.jar"):
        extra.unlink()
    destination = output / ("Nimbus.app" if target == "darwin" else "Nimbus v" + version)
    assemble_installation(built, destination, target, version)
    if target == "linux":
        strip_linux_debug(destination)
    archive = ROOT / "dist" / ("nimbus-" + version + "-" + target + "-" + platform.machine())
    archive.parent.mkdir(exist_ok=True)
    from tools.check_package import check
    with tempfile.TemporaryDirectory(dir=archive.parent) as tmp:
        package = Path(shutil.make_archive(str(Path(tmp) / archive.name), "zip",
                                           root_dir=destination.parent, base_dir=destination.name))
        errors = check(package)
        if errors:
            raise SystemExit("\n".join(errors))
        package.replace(str(archive) + ".zip")
    print("Built " + str(archive) + ".zip")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
