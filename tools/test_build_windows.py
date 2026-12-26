"""Run with python -B tools/test_build_windows.py. No network or compilation."""

import hashlib
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile

import build_windows as build


class WindowsPackage(unittest.TestCase):
    def setUp(self):
        work = TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        self.cache = self.root / "target/package-cache"
        self.engine = self.root / "target/release"
        self.ui = self.root / "launcher/src-tauri/target/release/jaxe-launcher.exe"
        self.shader = "1234567890abcdef.compute.dxil"
        self.variant = "polaris/1234567890abcdef/" + self.shader
        self.runtime = self.root / build.BASE_NAME
        with ZipFile(self.runtime, "w") as base:
            for name in ("bin/jaxe.exe", "jaxe.ps1", "jaxe Launcher.cmd", "bin/bindings.ini",
                         "bin/D3D12/D3D12Core.dll", "version.txt", "LICENSE",
                         "bin/shader-replace/" + self.shader,
                         "bin/shader-replace/polaris/aaaaaaaaaaaaaaaa/" + self.shader):
                base.writestr(name, b"old")
        for path in (self.ui, self.engine / "jaxe.exe", self.engine / "steam_api64.dll",
                     self.engine / "steam-controller-support/steam-controller-support.vdf",
                     self.root / "bindings.ini", self.root / "release/jaxe.ico",
                     self.root / "target/shader-replace" / self.shader,
                     self.root / "target/shader-replace" / self.variant):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"MZnew")
        for name in ("jaxe Launcher.cmd", "Jaxe-Classic-Launcher.cmd"):
            (self.root / "release" / name).write_bytes((build.ROOT / "release" / name).read_bytes())

    @staticmethod
    def export(args, **kwargs):
        Path(args[-1]).write_bytes(rb'Open-NextLauncher "$PSScriptRoot\jaxe-launcher.exe"')

    def package(self, version=None):
        with patch.object(build.subprocess, "run", self.export):
            build.package(self.root, self.runtime, self.engine, self.ui, version)
        name = f"jaxe-v{version}.zip" if version else "BUNT-Windows.zip"
        return self.root / "target/package" / name

    def test_cargo_target_and_separate_launcher_outputs(self):
        target = self.root / "build output"
        triple = "x86_64-pc-windows-msvc"
        with patch.dict(build.os.environ, CARGO_TARGET_DIR=str(target), CARGO_BUILD_TARGET=triple), \
                patch.object(build.subprocess, "run") as run:
            engine, ui = build.build_programs(self.root)
        self.assertEqual(engine, target / triple / "release")
        self.assertEqual(ui, target / "launcher" / triple / "release/jaxe-launcher.exe")
        self.assertEqual(run.call_args_list[2].kwargs["env"]["CARGO_TARGET_DIR"], str(target))
        self.assertEqual(run.call_args_list[3].kwargs["env"]["CARGO_TARGET_DIR"], str(target / "launcher"))

    def test_build_replaces_both_programs_and_preserves_runtime_files(self):
        (self.root / "target/shader-replace/private.log").write_bytes(b"omit")
        (self.engine / "jaxe.ini").write_bytes(b"omit")
        archive = self.package()
        with ZipFile(archive) as z:
            self.assertEqual(z.read("jaxe-launcher.exe"), self.ui.read_bytes())
            self.assertEqual(z.read("bin/jaxe.exe"), b"MZnew")
            self.assertEqual(z.read("bin/bindings.ini"), b"MZnew")
            self.assertEqual(z.read("bin/D3D12/D3D12Core.dll"), b"old")
            self.assertEqual(z.read("LICENSE"), b"old")
            self.assertEqual(z.read("version.txt").decode(), build.BASE_VERSION)
            self.assertEqual(z.read("bin/shader-replace/" + self.variant), b"MZnew")
            self.assertFalse(any("aaaaaaaaaaaaaaaa" in x or x.endswith((".log", ".ini.tmp", "jaxe.ini"))
                                 for x in z.namelist()))
        stamp = archive.with_suffix(".zip.sha256").read_text()
        self.assertEqual(stamp, f"{hashlib.sha256(archive.read_bytes()).hexdigest()}  {archive.name}\n")

    def test_versioned_package_and_failed_rebuild(self):
        path = self.package("2026.12.26.1")
        with ZipFile(path) as z:
            self.assertEqual(z.read("version.txt"), b"2026.12.26.1")
        original = path.read_bytes()
        self.ui.write_bytes(b"broken")
        with self.assertRaisesRegex(ValueError, "jaxe-launcher.exe"):
            self.package("2026.12.26.1")
        self.assertEqual(path.read_bytes(), original)

    def test_missing_shader_cannot_fall_back_to_old_package(self):
        (self.root / "target/shader-replace" / self.shader).unlink()
        with self.assertRaisesRegex(ValueError, "missing local shader"):
            self.package()

    def test_stale_compiler_variant_never_selected_by_directory_order(self):
        other = self.root / "target/shader-replace/polaris/ffffffffffffffff" / self.shader
        other.parent.mkdir(parents=True)
        other.write_bytes(b"stale")
        with self.assertRaisesRegex(ValueError, "ambiguous"):
            self.package()

    def test_cache_miss_hit_and_corruption(self):
        data = self.runtime.read_bytes()
        with patch.object(build, "BASE_SHA256", build.digest(self.runtime)), \
                patch.object(build, "urlopen", return_value=BytesIO(data)) as get:
            cached = build.runtime_archive(self.cache)
            self.assertEqual(build.runtime_archive(self.cache).read_bytes(), data)
            cached.write_bytes(b"wrong")
            with self.assertRaisesRegex(ValueError, "cached"):
                build.runtime_archive(self.cache)
            get.assert_called_once()

    def test_bad_download_never_becomes_cached_input(self):
        with patch.object(build, "urlopen", return_value=BytesIO(b"wrong")):
            with self.assertRaisesRegex(ValueError, "verification"):
                build.runtime_archive(self.cache)
        self.assertFalse((self.cache / build.BASE_NAME).exists())


if __name__ == "__main__":
    unittest.main()
