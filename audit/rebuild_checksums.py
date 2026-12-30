"""Rebuild or verify audit/SHA256SUMS over the repository tree."""

import hashlib
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
MANIFEST = ROOT / "audit" / "SHA256SUMS"
SKIP_PARTS = {".git", "__pycache__", ".pytest_cache", ".ruff_cache"}


def tracked_files():
    rows = []
    for path in ROOT.rglob("*"):
        if not path.is_file():
            continue
        relative = path.relative_to(ROOT)
        if any(part in SKIP_PARTS for part in relative.parts):
            continue
        if relative.as_posix() == "audit/SHA256SUMS":
            continue
        if path.suffix == ".pyc":
            continue
        rows.append(relative)
    return sorted(rows, key=lambda item: item.as_posix())


def manifest_lines():
    lines = []
    for relative in tracked_files():
        digest = hashlib.sha256((ROOT / relative).read_bytes()).hexdigest()
        lines.append(digest + "  " + relative.as_posix())
    return lines


def main(argv):
    lines = manifest_lines()
    if "--check" in argv:
        existing = (
            MANIFEST.read_text(encoding="utf-8").splitlines()
            if MANIFEST.exists() else []
        )
        if existing != lines:
            print(
                "SHA256SUMS is stale: %d recorded, %d expected"
                % (len(existing), len(lines))
            )
            return 1
        print("SHA256SUMS verified for %d files" % len(lines))
        return 0
    MANIFEST.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("SHA256SUMS rebuilt for %d files" % len(lines))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
