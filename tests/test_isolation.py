"""Sandbox isolation and scope checks for the delivery."""

from __future__ import annotations

import ast
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parent.parent
APP = ROOT / "environment" / "app"
EVOLVED = ["ring_planner.py", "manifest_guard.py", "health_watcher.py",
           "rollback_mgr.py"]


def imports_of(path: Path) -> set[str]:
    tree = ast.parse(path.read_text())
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module.split(".")[0])
    return names


class IsolationTests(unittest.TestCase):
    def test_evolved_modules_stdlib_only(self):
        import sys

        stdlib = sys.stdlib_module_names
        for name in EVOLVED:
            for module in imports_of(APP / name):
                self.assertIn(module, stdlib, f"{name} imports {module}")

    def test_no_network_or_process_escapes(self):
        banned = {"socket", "urllib", "requests", "subprocess", "os", "sys"}
        for name in EVOLVED:
            self.assertTrue(
                imports_of(APP / name).isdisjoint(banned),
                f"{name} reaches outside the sandbox",
            )

    def test_app_does_not_import_tests(self):
        for path in APP.glob("*.py"):
            self.assertNotIn("tests", imports_of(path), path.name)
            self.assertNotIn("test_outputs", path.read_text())

    def test_no_secret_shaped_strings_in_app(self):
        pattern = re.compile(
            r"(ghp_[A-Za-z0-9]{20,}|github_pat_|AKIA[0-9A-Z]{16}|"
            r"-----BEGIN [A-Z ]*PRIVATE KEY-----)"
        )
        for path in APP.glob("*.py"):
            self.assertIsNone(pattern.search(path.read_text()), path.name)

    def test_reference_patch_scope(self):
        patch = (ROOT / "solution" / "reference.patch").read_text()
        touched = set(re.findall(r"^\+\+\+ b/(.+)$", patch, re.M))
        allowed = {f"environment/app/{name}" for name in EVOLVED}
        self.assertTrue(touched <= allowed, f"out of scope: {touched - allowed}")
        self.assertEqual(touched, allowed)

    def test_alt_patch_scope(self):
        patch = (ROOT / "solution" / "alt_impl.patch").read_text()
        touched = set(re.findall(r"^\+\+\+ b/(.+)$", patch, re.M))
        allowed = {f"environment/app/{name}" for name in EVOLVED}
        self.assertTrue(touched <= allowed, f"out of scope: {touched - allowed}")
        self.assertEqual(touched, allowed)


if __name__ == "__main__":
    unittest.main()
