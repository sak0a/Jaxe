"""Prepare or verify a Windows draft. Run on a clean BUNT main checkout."""
import argparse
from datetime import date
import json
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

from build_windows import BASE_VERSION, REPO, ROOT, cached_input, digest, runtime_archive
from check_release_zip import check_release
from scan_release import check_asset

# Paired release assets. Keep the matching multiplayer source patch with its DLLs.
EXTRAS = {
    "sixm.dll": "022333e8f6bed65b22579dea1ad2c7c782cefc45c5a5b479a8c88e9832510de8",
    "sixm_host.dll": "8cee37547f8c92ca10597c939a2967cea97b381aeee11a811910b53fe774ecec",
    "fastermp-jaxe-source.patch": "d0a298c21cc00fb50cf3d5389184813261b57926e3cb3879dae4a143cbe94138",
    "jaxe-rx6000-engine-3.zip": "2c0aabca62c44169e2b4016985f795810d4c69d9e993c1d6dcde1ae9c1f79c8a",
}


def version_number(version):
    if not re.fullmatch(r"[0-9]{4}\.[0-9]{2}\.[0-9]{2}\.[1-9][0-9]{0,8}", version):
        raise ValueError("use YYYY.MM.DD.N with a positive build number")
    number = tuple(map(int, version.split(".")))
    date(*number[:3])
    return number


def prepare(cache):
    runtime_archive(cache)
    for name, sha in EXTRAS.items():
        cached_input(cache, name, sha)


def stage(root, version):
    if version_number(version) <= version_number(BASE_VERSION):
        raise ValueError("release must be newer than the local build")
    package = root / "target/package" / f"jaxe-v{version}.zip"
    check_release(package, tag="v" + version)
    expected = f"{digest(package)}  {package.name}"
    if package.with_suffix(".zip.sha256").read_text(encoding="ascii").strip() != expected:
        raise ValueError("build checksum mismatch")
    output = root / "target/drafts"
    output.mkdir(parents=True, exist_ok=True)
    folder = output / ("v" + version)
    if folder.exists():
        raise FileExistsError(folder)
    with TemporaryDirectory(dir=output) as temp:
        files = Path(temp) / "assets"
        files.mkdir()
        shutil.copyfile(package, files / package.name)
        for name, sha in EXTRAS.items():
            source = root / "target/package-cache" / name
            shutil.copyfile(source, files / name)
            if digest(files / name) != sha:
                raise ValueError(f"invalid companion file {name}")
        # Use exactly the shaders in the validated ZIP, including compiler-specific paths.
        with ZipFile(package) as full, ZipFile(files / f"jaxe-shaders-v{version}.zip", "w", ZIP_DEFLATED) as pack:
            for path in full.namelist():
                if path.startswith("bin/shader-replace/") and not path.endswith("/"):
                    pack.writestr(path.removeprefix("bin/"), full.read(path))
        sums = "".join(f"{digest(path)}  {path.name}\n" for path in sorted(files.iterdir()))
        if expected + "\n" not in sums:
            raise ValueError("archive changed during staging")
        (files / "SHA256SUMS.txt").write_text(sums, encoding="ascii", newline="\n")
        files.rename(folder)
    return folder


def gh(*args):
    return subprocess.check_output(["gh", "release", *args, "--repo", REPO], text=True, timeout=600)


def draft(root, version, commit):
    if not re.fullmatch("[0-9a-f]{40}", commit) or commit != subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=root, text=True).strip():
        raise ValueError("unexpected checkout")
    folder = stage(root, version)
    tag = folder.name
    releases = json.loads(gh("list", "--limit", "1000", "--json", "tagName,isDraft,isPrerelease"))
    for release in releases:
        other = release["tagName"]
        if other == tag:
            raise ValueError("release or draft already exists")
        if not release["isDraft"] and not release["isPrerelease"] and re.fullmatch(
                r"v[0-9]{4}\.[0-9]{2}\.[0-9]{2}\.[0-9]+", other):
            if version_number(other[1:]) >= version_number(version):
                raise ValueError("release must be newer than published builds")
    # Reject an existing tag even when no release has been created for it.
    if subprocess.check_output(["git", "ls-remote", f"https://github.com/{REPO}.git", "refs/tags/" + tag]):
        raise ValueError("tag already exists")
    assets = sorted(folder.iterdir())
    url = gh("create", tag, "--draft", "--target", commit, "--title", f"BUNT Windows {version}",
             "--notes", f"Download jaxe-{tag}.zip and extract it into a fresh folder. "
             "Run jaxe Launcher.cmd. Use Jaxe-Classic-Launcher.cmd for the classic window. "
             f"Built from {commit}. Review distribution rights, checksums and scans before publication.",
             *map(str, assets))
    release = json.loads(gh("view", tag, "--json", "tagName,isDraft,targetCommitish,assets"))
    if (release["isDraft"] is not True or release["targetCommitish"] != commit
            or release["tagName"] != tag or len(release["assets"]) != len(assets)):
        raise ValueError("check the draft target and files")
    for path in assets:
        check_asset(release, path.name, path.read_bytes())
    print("Verified draft", url.strip())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["prepare", "stage", "draft"])
    parser.add_argument("version")
    parser.add_argument("--commit")
    args = parser.parse_args()
    version = args.version
    try:
        if version_number(version) <= version_number(BASE_VERSION):
            parser.error("choose a version newer than the base")
    except ValueError as error:
        parser.error(str(error))
    if args.action == "prepare":
        prepare(ROOT / "target/package-cache")
    elif args.action == "stage":
        print(stage(ROOT, version))
    elif args.commit:
        draft(ROOT, version, args.commit)
    else:
        parser.error("draft requires --commit")
