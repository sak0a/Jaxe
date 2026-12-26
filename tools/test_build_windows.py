"""Run with python -B tools/test_build_windows.py. No network or compilation."""

import hashlib
import json
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile

import build_windows as build
import bunt_release as release


class WindowsPackage(unittest.TestCase):
    def setUp(self):
        work = TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        self.cache = self.root / "target/package-cache"
        self.cache.mkdir(parents=True)
        for file in build.EXTRAS:
            (self.cache / file).write_bytes(b"fixture")
        with ZipFile(self.cache / build.RX, "w") as rx:
            rx.writestr("jaxe-rx6000.exe", b"engine")
            rx.writestr("shader-replace-rx6000/test.dxil", b"shader")
        fake = {p.name: build.digest(p) for p in self.cache.iterdir()}
        patcher = patch.object(build, "EXTRAS", fake)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.engine = self.root / "target/release"
        self.ui = self.root / "launcher/src-tauri/target/release/BUNT.exe"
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
        for name in ("jaxe Launcher.cmd", "BUNT Classic.cmd"):
            (self.root / "release" / name).write_bytes((build.ROOT / "release" / name).read_bytes())

    @staticmethod
    def export(args, **kwargs):
        Path(args[-1]).write_bytes(rb'Open-NextLauncher "$PSScriptRoot\BUNT.exe"')

    def package(self, version=None):
        def stub(archive, output, stamp):
            output.write_bytes(b"MZsetup")
        with patch.object(build.subprocess, "run", self.export), patch.object(build, "make_setup", stub):
            build.package(self.root, self.runtime, self.engine, self.ui, version)
        name = f"BUNT-v{version}.zip" if version else "BUNT-Windows.zip"
        return self.root / "target/package" / name

    def test_cargo_target_and_separate_launcher_outputs(self):
        target = self.root / "target" / ".." / "build output"
        triple = "x86_64-pc-windows-msvc"
        with patch.dict(build.os.environ, CARGO_TARGET_DIR=str(target), CARGO_BUILD_TARGET=triple), \
                patch.object(build.subprocess, "run") as run:
            engine, ui = build.build_programs(self.root)
        # Cargo receives the resolved path, including any expanded Windows short names.
        target = self.root.resolve() / "build output"
        self.assertEqual(engine, target / triple / "release")
        self.assertEqual(ui, target / "launcher" / triple / "release/BUNT.exe")
        self.assertEqual(run.call_args_list[2].kwargs["env"]["CARGO_TARGET_DIR"], str(target))
        self.assertEqual(run.call_args_list[3].kwargs["env"]["CARGO_TARGET_DIR"], str(target / "launcher"))

    def test_build_replaces_both_programs_and_preserves_runtime_files(self):
        (self.root / "target/shader-replace/private.log").write_bytes(b"omit")
        (self.engine / "jaxe.ini").write_bytes(b"omit")
        archive = self.package()
        with ZipFile(archive) as z:
            self.assertEqual(z.read("BUNT.exe"), self.ui.read_bytes())
            self.assertEqual(z.read("bin/jaxe.exe"), b"MZnew")
            self.assertEqual(z.read("bin/bindings.ini"), b"MZnew")
            self.assertEqual(z.read("bin/D3D12/D3D12Core.dll"), b"old")
            self.assertEqual(z.read("LICENSE"), b"old")
            self.assertEqual(z.read("sixm/mods/sixm/sixm.dll"), b"fixture")
            self.assertEqual(z.read("sixm/mods/sixm_host.dll"), b"fixture")
            self.assertEqual(z.read("sixm/version.txt").decode(), "v" + build.BASE_VERSION)
            self.assertEqual(z.read("bin/jaxe-rx6000.exe"), b"engine")
            self.assertEqual(z.read("bin/jaxe-rx6000.ver"), b"3")
            self.assertEqual(z.read("bin/BUNT-RX6000.zip"), (self.cache / build.RX).read_bytes())
            self.assertNotIn("mods/sixm_host.dll", z.namelist())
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
        with self.assertRaisesRegex(ValueError, "BUNT.exe"):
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

    def test_private_input_uses_only_bunt_and_is_checked(self):
        def download(args, **kwargs):
            self.assertEqual(args[:6], ["gh", "release", "download", build.RUNTIME_TAG, "--repo", "sak0a/BUNT"])
            Path(args[-1]).write_bytes(b"wrong")

        missing = build.HTTPError("url", 404, "private", {}, None)
        with patch.object(build, "urlopen", side_effect=missing) as get, \
                patch.object(build.subprocess, "run", download):
            with self.assertRaisesRegex(ValueError, "verification"):
                build.runtime_archive(self.cache)
        self.assertEqual(get.call_args.args[0],
                         f"https://github.com/sak0a/BUNT/releases/download/{build.RUNTIME_TAG}/{build.BASE_NAME}")
        self.assertFalse((self.cache / build.BASE_NAME).exists())

    def test_stage_builds_the_shader_pack_and_manifest_and_never_replaces_a_draft(self):
        version = "2026.12.26.1"
        self.package(version)
        setup = self.root / "target/package" / f"BUNT-Setup-v{version}.exe"
        self.assertTrue(setup.is_file())
        folder = release.stage(self.root, version)
        with self.assertRaises(FileExistsError):
            release.stage(self.root, version)
        self.assertEqual((folder / setup.name).read_bytes(), setup.read_bytes())
        self.assertFalse(any(f.suffix == ".dll" for f in folder.iterdir()))
        with ZipFile(folder / f"BUNT-shaders-v{version}.zip") as pack:
            self.assertEqual(pack.read("shader-replace/" + self.shader), b"MZnew")
            self.assertEqual(len(pack.namelist()), 2)
        sums = (folder / "SHA256SUMS.txt").read_text().splitlines()
        self.assertEqual(len(sums), 3)
        for line in sums:
            sha, name = line.split("  ")
            self.assertEqual(build.digest(folder / name), sha)

    def test_release_refuses_bad_versions_and_stale_checksums(self):
        for version in ["v2026.12.26.1", "2026.02.29.1", "2026.12.26.0", "2026.12.26.1/..", build.BASE_VERSION]:
            with self.assertRaises(ValueError):
                release.stage(self.root, version)
        package = self.package("2026.12.26.1")
        package.with_suffix(".zip.sha256").write_text("wrong")
        with self.assertRaisesRegex(ValueError, "checksum"):
            release.stage(self.root, "2026.12.26.1")

    def test_draft_is_pinned_unpublished_and_read_back_before_success(self):
        version = "2026.12.26.1"
        head = "b" * 40
        folder = self.root / ("v" + version)
        folder.mkdir()
        asset = folder / "SHA256SUMS.txt"
        asset.write_bytes(b"fixture")
        remote = {"tagName": folder.name, "isDraft": True, "targetCommitish": head, "assets": [{
            "name": asset.name, "size": asset.stat().st_size, "digest": "sha256:" + build.digest(asset),
            "state": "uploaded",
        }]}
        with patch.object(release, "stage", return_value=folder), \
                patch.object(release.subprocess, "check_output", side_effect=[head, b""]), \
                patch.object(release, "gh", side_effect=["[]", "draft", json.dumps(remote)]) as cli:
            release.draft(self.root, version, head)
            create = cli.call_args_list[1].args
            self.assertEqual(create[:5], ("create", folder.name, "--draft", "--target", head))
            self.assertEqual(cli.call_args_list[2].args[:2], ("view", folder.name))

        remote["isDraft"] = False
        with patch.object(release, "stage", return_value=folder), \
                patch.object(release.subprocess, "check_output", side_effect=[head, b""]), \
                patch.object(release, "gh", side_effect=["[]", "draft", json.dumps(remote)]):
            with self.assertRaisesRegex(ValueError, "draft target"):
                release.draft(self.root, version, head)

    def test_draft_refuses_an_existing_release_before_upload(self):
        head = "b" * 40
        folder = self.root / "v2026.12.26.1"
        with patch.object(release, "stage", return_value=folder), \
                patch.object(release.subprocess, "check_output", return_value=head), \
                patch.object(release, "gh", return_value=json.dumps([{"tagName": folder.name}])) as cli:
            with self.assertRaisesRegex(ValueError, "already exists"):
                release.draft(self.root, "2026.12.26.1", head)
            cli.assert_called_once()

    def test_damaged_multiplayer_input_stops_packaging(self):
        (self.cache / "sixm.dll").write_bytes(b"wrong")
        with self.assertRaisesRegex(ValueError, "cached"):
            self.package()

    def test_bad_download_never_becomes_cached_input(self):
        with patch.object(build, "urlopen", return_value=BytesIO(b"wrong")):
            with self.assertRaisesRegex(ValueError, "verification"):
                build.runtime_archive(self.cache)
        self.assertFalse((self.cache / build.BASE_NAME).exists())


if __name__ == "__main__":
    unittest.main()
