"""Build the per-user NSIS installer from the exact validated update ZIP."""
import os
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory
from zipfile import ZipFile


def compiler():
    candidates = [
        os.environ.get("MAKENSIS"), shutil.which("makensis.exe"),
        Path(os.environ.get("ProgramFiles(x86)", "")) / "NSIS/makensis.exe",
    ]
    tauri = Path(os.environ["LOCALAPPDATA"]) / "tauri"
    candidates.extend(sorted(tauri.glob("NSIS-*/makensis.exe"), reverse=True))
    for path in candidates:
        if path and Path(path).is_file():
            return Path(path).resolve()
    raise ValueError("Install NSIS 3 or set MAKENSIS to its makensis.exe")


def file_lists(payload, work):
    # Generate literal paths only. Never uninstall by recursively deleting a selected directory.
    install, remove, folders = [], [], []
    for path in sorted(payload.rglob("*")):
        name = path.relative_to(payload).as_posix()
        if any(c in name for c in '$"\r\n!*?'):
            raise ValueError(f"unsupported setup path {name!r}")
        dest = name.replace("/", "\\")
        if path.is_dir():
            folders.append(dest)
            continue
        parent = dest.rpartition("\\")[0]
        install.append(f'SetOutPath "$INSTDIR\\{parent}"')
        install.append(f'File "payload\\{dest}"')
        if name == "bin/bindings.ini" or name == "optiscaler/OptiScaler.ini":
            continue
        remove.append(f'Delete "$INSTDIR\\{dest}"')
    remove.extend(f'RMDir "$INSTDIR\\{d}"' for d in reversed(folders))
    for name, commands in (("install", install), ("remove", remove)):
        (work / f"{name}.nsh").write_text("\n".join(commands) + "\n", encoding="utf-8-sig")


def make_setup(archive, output, version):
    if not re.fullmatch(r"[0-9]+(?:\.[0-9]+){1,3}", version):
        raise ValueError("invalid setup version")
    with TemporaryDirectory(dir=output.parent) as tmp:
        work = Path(tmp)
        payload = work / "payload"
        with ZipFile(archive) as z:
            z.extractall(payload)
        file_lists(payload, work)
        shutil.copyfile(Path(__file__).with_name("bunt_setup.nsi"), work / "setup.nsi")
        subprocess.run([compiler(), "/V2", "/INPUTCHARSET", "UTF8", "/DVERSION=" + version,
                        "/DNUMERIC=" + ".".join(str(min(int(v), 65535)) for v in
                                                (version.split(".") + ["0", "0"])[:4]),
                        "setup.nsi"], cwd=work, check=True)
        setup = work / "BUNT-Setup.exe"
        with setup.open("rb") as f:
            if f.read(2) != b"MZ":
                raise ValueError("invalid setup executable")
        setup.replace(output)
