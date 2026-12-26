import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import tempfile
import unittest

import prepare


class Prepare(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.parent = Path(work.name)
        self.root = self.parent / "private run"
        self.a, self.b = self.parent / "baseline", self.parent / "candidate"
        self.a.write_bytes(b"old")
        self.b.write_bytes(b"new")
        self.head = ["--head", "b" * 40]
        self.pair = ["--base", "a" * 40, "--a", str(self.a), "--b", str(self.b)]
        self.switch = ["--switch", str(self.b)]

    def create(self, mode):
        with contextlib.redirect_stdout(io.StringIO()) as output:
            prepare.main([str(self.root), *self.head, *mode])
        order = "A1 B1 B2 A2 A3 B3 B4 A4"
        self.assertEqual(output.getvalue(), order + "\n")
        self.assertEqual({p.name for p in self.root.iterdir()}, {"builds.json", *order.split()})
        for name in order.split():
            folder = self.root / name
            self.assertEqual(list(folder.iterdir()), [folder / "logs"])
            self.assertEqual(list((folder / "logs").iterdir()), [])
        if os.name == "posix":
            self.assertEqual(self.root.stat().st_mode & 0o077, 0)
        return json.loads((self.root / "builds.json").read_text(encoding="utf-8"))

    def refuse(self, path, *args):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as result:
            prepare.main([str(path), *args])
        self.assertEqual(result.exception.code, 2)

    def test_two_builds_and_no_overwrite(self):
        record = self.create(self.pair)
        self.assertEqual(record, dict(base="a" * 40, head="b" * 40,
                                      A=hashlib.sha256(b"old").hexdigest(),
                                      B=hashlib.sha256(b"new").hexdigest()))
        self.refuse(self.root, *self.head, *self.switch)
        self.assertEqual(json.loads((self.root / "builds.json").read_text()), record)

    def test_same_build_switch(self):
        sha = hashlib.sha256(b"new").hexdigest()
        self.assertEqual(self.create(self.switch), dict(base="b" * 40, head="b" * 40, A=sha, B=sha,
                                                        variable="JAXE_INDIRECT_SPLIT_BATCH"))

    def test_invalid_inputs_create_nothing(self):
        for args in [self.head, self.head + self.switch + self.pair, self.head + self.pair[:-2],
                     ["--head", "a" * 40, *self.pair], ["--head", "short", *self.switch],
                     ["--head", "z" * 40, *self.switch], self.head + ["--switch", str(self.parent)]]:
            self.refuse(self.root, *args)
        self.b.write_bytes(self.a.read_bytes())
        self.refuse(self.root, *self.head, *self.pair)
        self.b.write_bytes(b"")
        self.refuse(self.root, *self.head, *self.switch)
        self.b.unlink()
        self.refuse(self.root, *self.head, *self.switch)
        self.assertFalse(self.root.exists())

    def test_existing_directory_and_checkout_ancestors(self):
        self.root.mkdir()
        self.refuse(self.root, *self.head, *self.switch)
        self.assertEqual(list(self.root.iterdir()), [])
        for name, marker in [("repo", ".git"), ("tree", ".git"), ("source", ".jaxe-root")]:
            checkout = self.parent / name
            checkout.mkdir()
            if name == "repo":
                (checkout / marker).mkdir()
            else:
                (checkout / marker).touch()
            self.refuse(checkout / "nested" / "runs", *self.head, *self.switch)
            self.assertFalse((checkout / "nested").exists())

    @unittest.skipUnless(os.name == "posix", "requires directory symlinks")
    def test_links_cannot_redirect_into_checkout_or_reuse_destination(self):
        checkout = self.parent / "repo"
        checkout.mkdir()
        (checkout / ".git").touch()
        link = self.parent / "link"
        link.symlink_to(checkout, target_is_directory=True)
        self.refuse(link / "new", *self.head, *self.switch)
        self.assertFalse((checkout / "new").exists())
        self.root.symlink_to(self.parent / "missing")
        self.refuse(self.root, *self.head, *self.switch)
        self.assertFalse((self.parent / "missing").exists())


if __name__ == "__main__":
    unittest.main()
