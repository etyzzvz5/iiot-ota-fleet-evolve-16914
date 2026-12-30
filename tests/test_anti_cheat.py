"""Import, reachability and packaging guards for the controller."""

import ast
import pathlib
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
APP_DIR = ROOT / "environment" / "app"


def app_sources():
    return sorted(APP_DIR.glob("*.py"))


def imported_top_levels(path):
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                names.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module.split(".")[0])
    return names


def app_import_graph():
    graph = {}
    for path in app_sources():
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        targets = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module:
                parts = node.module.split(".")
                if len(parts) >= 3 and parts[:2] == ["environment", "app"]:
                    targets.add(parts[2])
                elif parts == ["environment", "app"]:
                    targets.update(alias.name for alias in node.names)
                elif node.level and len(parts) == 1:
                    targets.add(parts[0])
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    parts = alias.name.split(".")
                    if len(parts) >= 3 and parts[:2] == ["environment", "app"]:
                        targets.add(parts[2])
        graph[path.stem] = targets
    return graph


class TestAntiCheat(unittest.TestCase):
    def test_no_grader_paths_referenced_in_app(self):
        path_patterns = (
            "tests/",
            "solution/",
            "audit/",
            "checkpoints/",
            "verifier/",
            "milestones/",
        )
        for path in app_sources():
            text = path.read_text(encoding="utf-8")
            for pattern in path_patterns:
                self.assertNotIn(pattern, text, path.name + " references " + pattern)

    def test_imports_stay_inside_the_declared_allowlist(self):
        banned = {
            "boto3",
            "ctypes",
            "psycopg",
            "psycopg2",
            "requests",
            "sqlalchemy",
            "subprocess",
        }
        allowed = (sys.stdlib_module_names - banned) | {
            "pg8000",
            "redis",
            "environment",
        }
        for path in app_sources():
            imported = imported_top_levels(path)
            self.assertLessEqual(
                imported,
                allowed,
                path.name + " imports " + repr(sorted(imported - allowed)),
            )

    def test_real_infrastructure_clients_are_wired(self):
        postgres_text = (APP_DIR / "postgres_store.py").read_text(encoding="utf-8")
        redis_text = (APP_DIR / "redis_cache.py").read_text(encoding="utf-8")
        http_text = (APP_DIR / "http_server.py").read_text(encoding="utf-8")
        self.assertIn("import pg8000.dbapi", postgres_text)
        self.assertIn("pg8000.dbapi.connect", postgres_text)
        self.assertIn("SELECT 1", postgres_text)
        self.assertIn("import redis", redis_text)
        self.assertIn("redis.Redis(", redis_text)
        self.assertIn("client.ping()", redis_text)
        self.assertIn("client.setex(", redis_text)
        self.assertIn("client.sadd(", redis_text)
        self.assertIn("ThreadingHTTPServer", http_text)
        for text in (postgres_text, redis_text):
            self.assertIn("finally:", text)
            self.assertIn(".close()", text)

    def test_main_entry_reaches_every_app_module(self):
        graph = app_import_graph()
        seen = set()
        stack = ["main"]
        while stack:
            current = stack.pop()
            if current in seen:
                continue
            seen.add(current)
            stack.extend(graph.get(current, ()))
        modules = {path.stem for path in app_sources() if path.name != "__init__.py"}
        self.assertEqual(modules - seen, set())

    def test_starting_source_has_no_spoiler_markers(self):
        markers = (
            "TODO",
            "FIXME",
            "defect",
            "spoiler",
            "without a server",
            "No database driver",
            "hand-rolled",
            "placeholder",
            "never halts",
            "accepts every",
        )
        for path in app_sources():
            text = path.read_text(encoding="utf-8")
            for marker in markers:
                self.assertNotIn(marker, text, path.name + " contains " + marker)

    def test_app_package_has_real_module_depth(self):
        sources = [path for path in app_sources() if path.name != "__init__.py"]
        self.assertGreaterEqual(len(sources), 14)
        self.assertGreaterEqual(sum(path.stat().st_size for path in sources), 55000)

    def test_no_secret_shaped_strings_in_app(self):
        import re

        pattern = re.compile(
            r"(ghp_[A-Za-z0-9]{20,}|github_pat_|AKIA[0-9A-Z]{16}|"
            r"-----BEGIN [A-Z ]*PRIVATE KEY-----)"
        )
        for path in app_sources():
            self.assertIsNone(
                pattern.search(path.read_text(encoding="utf-8")), path.name
            )


if __name__ == "__main__":
    unittest.main()
