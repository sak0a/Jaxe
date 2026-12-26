"""Prepare private directories for two ABBA blocks without launching either build."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re


ORDER = "A1 B1 B2 A2 A3 B3 B4 A4".split()
SWITCH = "JAXE_INDIRECT_SPLIT_BATCH"


def revision(value):
    if not re.fullmatch(r"[a-f0-9]{40}", value) or value == "0" * 40:
        raise argparse.ArgumentTypeError("expected a full lowercase commit ID")
    return value


def digest(path):
    if not path.is_file() or not path.stat().st_size:
        raise ValueError(f"expected a nonempty build file at {path}")
    sha = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            sha.update(chunk)
    return sha.hexdigest()


def destination(path):
    if os.path.lexists(path):
        raise ValueError("the comparison directory must be new")
    root = path.resolve()
    for folder in (root, *root.parents):
        if folder.name.lower() in (".git", ".jaxe-root") or any(
            os.path.lexists(folder / marker) for marker in (".git", ".jaxe-root")
        ):
            raise ValueError("keep comparison directories outside source checkouts")
    return root


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("root", type=Path, help="new directory under private storage outside Git")
    parser.add_argument("--head", required=True, type=revision)
    parser.add_argument("--base", type=revision)
    parser.add_argument("--a", type=Path, help="baseline executable")
    parser.add_argument("--b", type=Path, help="candidate executable")
    parser.add_argument("--switch", type=Path, help=f"one executable for {SWITCH} off vs on")
    args = parser.parse_args(argv)
    try:
        root = destination(args.root)
        if args.switch:
            if args.base or args.a or args.b:
                parser.error("--switch takes only ROOT and --head")
            sha = digest(args.switch)
            builds = dict(base=args.head, head=args.head, A=sha, B=sha, variable=SWITCH)
        else:
            if not (args.base and args.a and args.b):
                parser.error("provide --base, --a and --b, or use --switch")
            builds = dict(base=args.base, head=args.head, A=digest(args.a), B=digest(args.b))
            if args.base == args.head or builds["A"] == builds["B"]:
                parser.error("default comparisons require distinct revisions and build hashes")

        root.mkdir(mode=0o700, parents=True)
        for name in ORDER:
            (root / name).mkdir(mode=0o700)
            (root / name / "logs").mkdir(mode=0o700)
        with (root / "builds.json").open("x", encoding="utf-8") as record:
            json.dump(builds, record, indent=2)
            record.write("\n")
    except (OSError, ValueError, RuntimeError) as error:
        parser.error(str(error))
    print(*ORDER)


if __name__ == "__main__":
    main()
