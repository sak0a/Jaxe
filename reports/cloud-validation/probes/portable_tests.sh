#!/bin/bash
# Linux only. Keep both Windows validator entry points fatal. Only an
# already-ignored Windows audit uses them. No test may call these functions.
set -euo pipefail
tmpdir=$(mktemp -d)
trap 'rm -f "$tmpdir/no-dll.o" "$tmpdir/binpath" && rmdir "$tmpdir"' EXIT
cc -x c -c -o "$tmpdir/no-dll.o" - <<'END'
#include <stdlib.h>
void *LoadLibraryW(const void *p) { abort(); }
void *GetProcAddress(void *p, const char *q) { abort(); }
END
cargo test --locked -p jaxe-formats -p jaxe-pipeline --lib
cargo rustc --locked -p jaxe-shader --lib --profile test --message-format=json-render-diagnostics -- -C "link-arg=$tmpdir/no-dll.o" |
python3 -c 'import json, sys
for obj in map(json.loads, sys.stdin):
    if obj.get("executable") and obj.get("target", {}).get("name") == "jaxe_shader" and obj["profile"]["test"]:
        print(obj["executable"])' > "$tmpdir/binpath"
test -s "$tmpdir/binpath"
"$(cat "$tmpdir/binpath")" --test-threads=2
