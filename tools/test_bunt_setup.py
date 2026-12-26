"""Verify the exact installer with no desktop, Start menu or registry changes."""
import argparse
import hashlib
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import time
from zipfile import ZipFile


def run(program, args):
    return subprocess.run(f'"{program}" {args}', timeout=180, creationflags=subprocess.CREATE_NO_WINDOW).returncode


def verify(setup, archive):
    with TemporaryDirectory() as tmp:
        root = Path(tmp) / "BUNT test"
        args = f'/S /LOCAL /D={root}'
        if run(setup, args):
            raise ValueError("setup failed")
        with ZipFile(archive) as z:
            files = [entry for entry in z.infolist() if not entry.is_dir()]
            for entry in files:
                if hashlib.sha256(z.read(entry)).digest() != hashlib.sha256((root / entry.filename).read_bytes()).digest():
                    raise ValueError(f"wrong installed file {entry.filename}")
        subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
                        "$dir = (Get-Location).Path; $link = (New-Object -ComObject WScript.Shell).CreateShortcut("
                        "(Join-Path $dir 'BUNT.lnk')); "
                        "if ($link.TargetPath -ne (Join-Path $dir 'BUNT.exe') -or $link.WorkingDirectory -ne $dir "
                        "-or $link.Arguments) { exit 1 }"], cwd=root, check=True, creationflags=subprocess.CREATE_NO_WINDOW)
        (root / "bin/bindings.ini").write_bytes(b"edited")
        (root / "jaxe.ini").write_bytes(b"player")
        if run(setup, args) == 0:
            raise ValueError("overwrote a nonempty directory")
        uninstaller = root / "Uninstall BUNT.exe"
        if run(uninstaller, "/S"):
            raise ValueError("uninstall failed")
        for _ in range(300):
            if not uninstaller.exists():
                break
            time.sleep(.1)
        if any((root / f).exists() for f in ("BUNT.exe", "bin/jaxe.exe", "BUNT.lnk", uninstaller.name)):
            raise ValueError("incomplete uninstall")
        if (root / "bin/bindings.ini").read_bytes() != b"edited" or (root / "jaxe.ini").read_bytes() != b"player":
            raise ValueError("player settings changed")
        print(f"PASS {len(files)} installed files, direct shortcut, nonempty folder, uninstall and settings")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("setup", type=Path)
    parser.add_argument("archive", type=Path)
    args = parser.parse_args()
    verify(args.setup.resolve(), args.archive.resolve())
