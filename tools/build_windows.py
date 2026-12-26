"""Build the two Windows programs and assemble a local, checked BUNT package."""

import argparse
import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from urllib.error import HTTPError
from urllib.request import urlopen
from zipfile import BadZipFile, ZIP_DEFLATED, ZipFile

from check_release_zip import check_release


ROOT = Path(__file__).resolve().parents[1]
# Redistributables, optional components, licenses and their matching source.
# Pin the same release as the upstream engine base. Never package a player install.
BASE_VERSION = "2026.12.25.1"
BASE_NAME = f"jaxe-v{BASE_VERSION}.zip"
REPO = "sak0a/BUNT"
RUNTIME_TAG = f"runtime-{BASE_VERSION}"
BASE_SHA256 = "c927a39f3f7ccc87e7b894b91e12e6b50ec22fc6fa316dea65dcd2c42e51c627"


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def fetch_input(name, part):
    url = f"https://github.com/{REPO}/releases/download/{RUNTIME_TAG}/{name}"
    try:
        with urlopen(url, timeout=120) as source, part.open("wb") as target:
            shutil.copyfileobj(source, target)
    except HTTPError as error:
        if error.code != 404:
            raise
        # While the inputs are a draft, only maintainers can download them.
        # gh handles authentication. Never pass credentials to the build commands.
        try:
            subprocess.run(["gh", "release", "download", RUNTIME_TAG, "--repo", REPO,
                            "--pattern", name, "--output", str(part)], timeout=240, check=True)
        except (OSError, subprocess.SubprocessError) as exc:
            raise ValueError(f"cache {name} in target/package-cache or sign in to gh "
                             f"with maintainer access to {REPO}") from exc


def cached_input(cache, name, sha256):
    cache.mkdir(parents=True, exist_ok=True)
    path = cache / name
    if not path.exists():
        print(f"Downloading {name} from {REPO}", flush=True)
        with TemporaryDirectory(dir=cache) as tmp:
            part = Path(tmp) / name
            fetch_input(name, part)
            if digest(part) != sha256:
                raise ValueError(f"downloaded {name} failed SHA-256 verification")
            part.replace(path)
    elif digest(path) != sha256:
        raise ValueError(f"invalid cached {path}, move it aside and rebuild")
    return path


def runtime_archive(cache):
    return cached_input(cache, BASE_NAME, BASE_SHA256)


def build_programs(root):
    launcher = root / "launcher"
    custom = os.environ.get("CARGO_TARGET_DIR")
    engine_target = Path(custom).resolve() if custom else root / "target"
    ui_target = engine_target / "launcher" if custom else launcher / "src-tauri/target"
    triple = os.environ.get("CARGO_BUILD_TARGET", "")
    if triple and triple != "x86_64-pc-windows-msvc":
        raise ValueError("the bundled runtime requires x86_64-pc-windows-msvc")
    target_args = ["--target", triple] if triple else []
    engine_env = dict(os.environ, CARGO_TARGET_DIR=str(engine_target))
    ui_env = dict(os.environ, CARGO_TARGET_DIR=str(ui_target))
    subprocess.run(["pnpm.cmd", "install", "--frozen-lockfile"], cwd=launcher, check=True)
    subprocess.run(["node", "tools/sync.mjs", "--check"], cwd=launcher, check=True)
    subprocess.run(["cargo", "build", "--locked", "--release", "-p", "jaxe", *target_args],
                   cwd=root, env=engine_env, check=True)
    subprocess.run(["pnpm.cmd", "tauri", "build", "--no-bundle", *target_args, "--", "--locked"],
                   cwd=launcher, env=ui_env, check=True)
    return engine_target / triple / "release", ui_target / triple / "release/jaxe-launcher.exe"


def shader_id(name):
    # These directories depend on the DXC output. Use the local compiler's hashes.
    return re.sub(r"^((?:polaris|ray-binning-guard)/)[0-9a-f]{16}/", r"\1", name)


def shaders(folder, inventory):
    expected = {shader_id(n.removeprefix("bin/shader-replace/")) for n in inventory
                if n.startswith("bin/shader-replace/") and not n.endswith("/")}
    files = {}
    seen = set()
    for path in folder.rglob("*"):
        rel = path.relative_to(folder).as_posix()
        key = shader_id(rel)
        if path.is_file() and key in expected:
            if key in seen:
                raise ValueError(f"ambiguous shader {key}, rebuild with a clean target/shader-replace")
            if path.is_symlink() or not path.stat().st_size:
                raise ValueError(f"invalid shader file {rel}")
            files["bin/shader-replace/" + rel] = path
            seen.add(key)
    if missing := expected - seen:
        raise ValueError(f"missing local shader output {min(missing)}")
    return files


def assemble(root, runtime, engine, launcher, script, archive, version):
    release = root / "release"
    replace = {
        "jaxe-launcher.exe": launcher,
        "jaxe.ps1": script,
        "Jaxe-Classic-Launcher.cmd": release / "Jaxe-Classic-Launcher.cmd",
        "jaxe Launcher.cmd": release / "jaxe Launcher.cmd",
        "jaxe.ico": release / "jaxe.ico",
        "bin/jaxe.exe": engine / "jaxe.exe",
        "bin/bindings.ini": root / "bindings.ini",
        "bin/steam_api64.dll": engine / "steam_api64.dll",
        "bin/steam-controller-support/steam-controller-support.vdf":
            engine / "steam-controller-support/steam-controller-support.vdf",
    }
    with ZipFile(runtime) as base, ZipFile(archive, "w", ZIP_DEFLATED, compresslevel=5) as out:
        replace.update(shaders(root / "target/shader-replace", base.namelist()))
        for name in base.namelist():
            if name in replace or name == "version.txt" or name.startswith("bin/shader-replace/"):
                continue
            out.writestr(name, base.read(name))
        for name, path in replace.items():
            if not path.is_file() or not path.stat().st_size:
                raise ValueError(f"missing or empty build output {name}")
            out.write(path, name)
        out.writestr("version.txt", version)
    count = check_release(archive, tag="v" + version if archive.name.startswith("jaxe-v") else None)
    print(f"Verified {count} ZIP entries")


def package(root, runtime, engine, launcher, version):
    output = root / "target/package"
    output.mkdir(parents=True, exist_ok=True)
    name = f"jaxe-v{version}.zip" if version else "BUNT-Windows.zip"
    # Never replace the previous package until the new archive passes extraction.
    with TemporaryDirectory(dir=output) as temp:
        script = Path(temp) / "jaxe.ps1"
        subprocess.run(["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass",
                        "-File", "tools/Export-Launcher.ps1", "-OutputPath", str(script)],
                       cwd=root, check=True)
        archive = Path(temp) / name
        assemble(root, runtime, engine, launcher, script, archive, version or BASE_VERSION)
        checksum = Path(temp) / (name + ".sha256")
        checksum.write_text(f"{digest(archive)}  {name}\n", encoding="ascii")
        archive.replace(output / name)
        checksum.replace(output / checksum.name)
    print(f"Package: {output / name}")
    print(f"Launcher SHA-256: {digest(launcher)}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", help="numeric release version, e.g. 2026.12.26.1")
    args = parser.parse_args()
    if args.version and not re.fullmatch(r"[0-9]+(?:\.[0-9]+){1,3}", args.version):
        parser.error("use a numeric version without a leading v")
    if sys.platform != "win32":
        parser.error("build on Windows x64")
    try:
        runtime = runtime_archive(ROOT / "target/package-cache")
        engine, launcher = build_programs(ROOT)
        package(ROOT, runtime, engine, launcher, args.version)
    except (OSError, ValueError, BadZipFile, subprocess.CalledProcessError) as error:
        parser.exit(1, f"Windows build failed: {error}\n")


if __name__ == "__main__":
    main()
