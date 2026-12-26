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
from build_setup import make_setup


ROOT = Path(__file__).resolve().parents[1]
# Redistributables, optional components, licenses and their matching source.
# Pin the same release as the upstream engine base. Never package a player install.
BASE_VERSION = "2026.12.25.1"
BASE_NAME = f"jaxe-v{BASE_VERSION}.zip"
REPO = "sak0a/BUNT"
RUNTIME_TAG = f"runtime-{BASE_VERSION}"
BASE_SHA256 = "c927a39f3f7ccc87e7b894b91e12e6b50ec22fc6fa316dea65dcd2c42e51c627"


RX = "jaxe-rx6000-engine-3.zip"
# Paired release assets. Keep the matching multiplayer source patch with its DLLs.
EXTRAS = {
    "sixm.dll": "022333e8f6bed65b22579dea1ad2c7c782cefc45c5a5b479a8c88e9832510de8",
    "sixm_host.dll": "8cee37547f8c92ca10597c939a2967cea97b381aeee11a811910b53fe774ecec",
    "fastermp-jaxe-source.patch": "d0a298c21cc00fb50cf3d5389184813261b57926e3cb3879dae4a143cbe94138",
    "jaxe-rx6000-engine-3.zip": "2c0aabca62c44169e2b4016985f795810d4c69d9e993c1d6dcde1ae9c1f79c8a",
}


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
    return engine_target / triple / "release", ui_target / triple / "release/BUNT.exe"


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
        "BUNT.exe": launcher,
        "jaxe.ps1": script,
        "BUNT Classic.cmd": release / "BUNT Classic.cmd",
        "jaxe Launcher.cmd": release / "jaxe Launcher.cmd",
        "jaxe.ico": release / "jaxe.ico",
        "bin/jaxe.exe": engine / "jaxe.exe",
        "bin/bindings.ini": root / "bindings.ini",
        "bin/steam_api64.dll": engine / "steam_api64.dll",
        "bin/steam-controller-support/steam-controller-support.vdf":
            engine / "steam-controller-support/steam-controller-support.vdf",
    }
    cache = root / "target/package-cache"
    inputs = {name: cached_input(cache, name, sha) for name, sha in EXTRAS.items()}
    replace.update({
        # Keep the pinned archive for offline repairs. BUNT distributes only a setup and a portable ZIP.
        "bin/BUNT-RX6000.zip": inputs[RX],
        "sixm/mods/sixm_host.dll": inputs["sixm_host.dll"],
        "sixm/mods/sixm/sixm.dll": inputs["sixm.dll"],
        "licenses/FasterMP/fastermp-jaxe-source.patch": inputs["fastermp-jaxe-source.patch"],
    })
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
        with ZipFile(inputs[RX]) as rx:
            names = rx.namelist()
            if "jaxe-rx6000.exe" not in names or not any(
                    n.startswith("shader-replace-rx6000/") and n.count("/") == 1
                    and n.lower().endswith(".dxil") for n in names):
                raise ValueError("missing RX 6000 files")
            for name in names:
                if name != "jaxe-rx6000.exe" and not name.startswith("shader-replace-rx6000/"):
                    raise ValueError("unexpected RX 6000 file")
                out.writestr("bin/" + name, rx.read(name))
        out.writestr("bin/jaxe-rx6000.ver", "3")
        out.writestr("sixm/version.txt", "v" + version)
        out.writestr("version.txt", version)
    count = check_release(archive, tag="v" + version if archive.name.startswith("BUNT-v") else None)
    print(f"Verified {count} ZIP entries")


def package(root, runtime, engine, launcher, version):
    output = root / "target/package"
    output.mkdir(parents=True, exist_ok=True)
    name = f"BUNT-v{version}.zip" if version else "BUNT-Windows.zip"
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
        setup = Path(temp) / (f"BUNT-Setup-v{version}.exe" if version else "BUNT-Setup.exe")
        make_setup(archive, setup, version or BASE_VERSION)
        pair = archive.with_suffix(".pair.sha256")
        pair.write_text(f"{digest(setup)}  {setup.name}\n" + checksum.read_text(encoding="ascii"), encoding="ascii")
        setup.replace(output / setup.name)
        pair.replace(output / pair.name)
        print(f"Installer: {output / setup.name}")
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
