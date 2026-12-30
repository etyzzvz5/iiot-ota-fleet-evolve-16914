"""Apply a unified diff using only the Python standard library.

The solve container carries no version control or patch binaries, so
this small applier handles the diff shapes the repository ships:
file creation, file deletion and context hunks against existing
files. Paths in the diff resolve under the target directory.
"""

import pathlib
import re
import sys

HUNK_HEADER = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")


def strip_prefix(path):
    if path == "/dev/null":
        return None
    if path.startswith("a/") or path.startswith("b/"):
        return path[2:]
    return path


def parse_patch(text):
    files = []
    current = None
    lines = text.splitlines()
    index = 0
    while index < len(lines):
        line = lines[index]
        if line.startswith("diff --git "):
            current = {"old": None, "new": None, "hunks": []}
            files.append(current)
            index += 1
            continue
        if current is None:
            if line.startswith("--- "):
                current = {"old": None, "new": None, "hunks": []}
                files.append(current)
            else:
                index += 1
                continue
        if line.startswith("--- "):
            current["old"] = strip_prefix(line[4:].strip())
            index += 1
            continue
        if line.startswith("+++ "):
            current["new"] = strip_prefix(line[4:].strip())
            index += 1
            continue
        match = HUNK_HEADER.match(line)
        if match:
            old_start = int(match.group(1))
            old_count = int(match.group(2) or "1")
            new_count = int(match.group(4) or "1")
            body = []
            index += 1
            seen_old = 0
            seen_new = 0
            while index < len(lines) and (seen_old < old_count or seen_new < new_count):
                entry = lines[index]
                if entry.startswith("\\"):
                    index += 1
                    continue
                if entry == "":
                    entry = " "
                marker = entry[0]
                if marker not in " +-":
                    break
                body.append((marker, entry[1:]))
                if marker in " -":
                    seen_old += 1
                if marker in " +":
                    seen_new += 1
                index += 1
            current["hunks"].append((old_start, body))
            continue
        index += 1
    return [e for e in files if e["old"] is not None or e["new"] is not None]


def apply_hunks(original_lines, hunks, label):
    result = list(original_lines)
    offset = 0
    for old_start, body in hunks:
        expected_old = [text for marker, text in body if marker in " -"]
        replacement = [text for marker, text in body if marker in " +"]
        position = old_start - 1 + offset if old_start > 0 else offset
        if result[position:position + len(expected_old)] != expected_old:
            found = None
            for candidate in range(0, len(result) - len(expected_old) + 1):
                if result[candidate:candidate + len(expected_old)] == expected_old:
                    if found is not None:
                        raise ValueError("ambiguous hunk context in " + label)
                    found = candidate
            if found is None:
                raise ValueError("hunk context does not match " + label)
            position = found
        result[position:position + len(expected_old)] = replacement
        offset += len(replacement) - len(expected_old)
    return result


def apply_patch(patch_path, target_root):
    patch_text = pathlib.Path(patch_path).read_text(encoding="utf-8")
    root = pathlib.Path(target_root).resolve()
    changed = []
    for entry in parse_patch(patch_text):
        old_rel = entry["old"]
        new_rel = entry["new"]
        if old_rel is None:
            destination = root / new_rel
            if destination.exists():
                raise ValueError("refusing to overwrite existing file " + new_rel)
            lines = apply_hunks([], entry["hunks"], new_rel)
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_text("\n".join(lines) + "\n", encoding="utf-8")
            changed.append(new_rel)
            continue
        source = root / old_rel
        if not source.exists():
            raise ValueError("patch source is missing: " + old_rel)
        original = source.read_text(encoding="utf-8").splitlines()
        lines = apply_hunks(original, entry["hunks"], old_rel)
        if new_rel is None:
            source.unlink()
            changed.append(old_rel)
            continue
        destination = root / new_rel
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text("\n".join(lines) + "\n", encoding="utf-8")
        if destination != source:
            source.unlink()
        changed.append(new_rel)
    return changed


def main(argv):
    if len(argv) != 3:
        print("usage: apply_patch.py PATCH TARGET_DIR", file=sys.stderr)
        return 2
    changed = apply_patch(argv[1], argv[2])
    for name in changed:
        print("patched " + name)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
