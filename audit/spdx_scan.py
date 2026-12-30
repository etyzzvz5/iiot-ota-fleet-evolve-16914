"""SPDX inventory and compliance scan over declared dependencies."""

import argparse
import json
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
DEPS = [
    {"name": "pg8000", "version": "1.31.2", "spdx": "BSD-3-Clause", "scope": "direct"},
    {"name": "redis", "version": "5.2.1", "spdx": "MIT", "scope": "direct"},
    {
        "name": "python-dateutil",
        "version": "2.9.0.post0",
        "spdx": "BSD-3-Clause OR Apache-2.0",
        "scope": "transitive",
    },
    {"name": "scramp", "version": "1.4.5", "spdx": "MIT-0", "scope": "transitive"},
    {"name": "asn1crypto", "version": "1.5.1", "spdx": "MIT", "scope": "transitive"},
    {"name": "six", "version": "1.16.0", "spdx": "MIT", "scope": "transitive"},
    {"name": "python", "version": "3.12-slim", "spdx": "PSF-2.0", "scope": "container"},
    {
        "name": "postgres",
        "version": "16.4-alpine",
        "spdx": "PostgreSQL",
        "scope": "container",
    },
    {
        "name": "redis-server",
        "version": "7.2-alpine",
        "spdx": "BSD-3-Clause",
        "scope": "container",
    },
]
COPYLEFT = ("GPL", "AGPL", "LGPL", "MPL", "EUPL", "SSPL")
SECRET_RE = re.compile(
    r"(cph_[A-Za-z0-9]|ghp_[A-Za-z0-9]|gho_[A-Za-z0-9]|github_pat_[A-Za-z0-9]"
    r"|sk-live-[A-Za-z0-9]|BEGIN (RSA|OPENSSH|EC) PRIVATE)"
)


def build_inventory():
    bad = [dep for dep in DEPS if any(marker in dep["spdx"] for marker in COPYLEFT)]
    hits = []
    for path in ROOT.rglob("*"):
        if not path.is_file() or ".git" in path.parts or "__pycache__" in path.parts:
            continue
        if path.name in ("SHA256SUMS", "spdx_scan.py", "spdx_inventory.json"):
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        if SECRET_RE.search(text):
            hits.append(str(path.relative_to(ROOT)))
    return {"dependencies": DEPS, "copyleft_hits": bad, "secret_hits": hits}


def compliance_lines(inventory):
    lines = [
        "%s==%s %s %s" % (dep["name"], dep["version"], dep["spdx"], dep["scope"])
        for dep in inventory["dependencies"]
    ]
    lines.append("copyleft_hits=%d" % len(inventory["copyleft_hits"]))
    lines.append("secret_hits=%d" % len(inventory["secret_hits"]))
    return lines


def main(argv=None):
    parser = argparse.ArgumentParser(description="SPDX compliance scan")
    parser.add_argument("--out-dir", default=None)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args(argv)
    inventory = build_inventory()
    lines = compliance_lines(inventory)
    inventory_text = json.dumps(inventory, indent=2) + "\n"
    compliance_text = "\n".join(lines) + "\n"
    if args.check:
        current = ROOT / "spdx_inventory.json"
        if not current.exists() or current.read_text(encoding="utf-8") != inventory_text:
            print("spdx_inventory.json is stale")
            return 1
    elif args.out_dir:
        out_dir = pathlib.Path(args.out_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "spdx_inventory.json").write_text(inventory_text, encoding="utf-8")
        (out_dir / "compliance_scan.txt").write_text(compliance_text, encoding="utf-8")
    else:
        (ROOT / "spdx_inventory.json").write_text(inventory_text, encoding="utf-8")
        (ROOT / "audit" / "compliance_scan.txt").write_text(
            compliance_text, encoding="utf-8"
        )
    print("\n".join(lines))
    return 0 if not inventory["copyleft_hits"] and not inventory["secret_hits"] else 1


if __name__ == "__main__":
    sys.exit(main())
