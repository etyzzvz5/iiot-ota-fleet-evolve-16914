"""Layout, volume, reachability and packaging checks for the task."""

import argparse
import ast
import collections
import difflib
import hashlib
import json
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
APP_DIR = ROOT / "environment" / "app"


def source_files():
    return sorted(
        path for path in APP_DIR.glob("*.py") if path.name != "__init__.py"
    )


def source_stats():
    files = source_files()
    lines = []
    for path in files:
        lines.extend(
            line.strip()
            for line in path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        )
    counts = collections.Counter(lines)
    duplicate_extra = sum(value - 1 for value in counts.values() if value > 1)
    return {
        "src_files": len(files),
        "src_bytes": sum(path.stat().st_size for path in files),
        "src_lines": len(lines),
        "duplicate_line_rate": round(duplicate_extra / len(lines), 4)
        if lines else 0.0,
    }


def patch_similarity():
    reference = (ROOT / "solution" / "reference.patch").read_text(encoding="utf-8")
    alternative = (ROOT / "solution" / "alt_impl.patch").read_text(encoding="utf-8")
    return round(difflib.SequenceMatcher(None, reference, alternative).ratio(), 4)


def app_import_graph():
    graph = {}
    for path in sorted(APP_DIR.glob("*.py")):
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


def orphan_modules():
    graph = app_import_graph()
    seen = set()
    stack = ["main"]
    while stack:
        current = stack.pop()
        if current in seen:
            continue
        seen.add(current)
        stack.extend(graph.get(current, ()))
    modules = {path.stem for path in source_files()}
    return sorted(modules - seen)


def runtime_missing_modules():
    sys.path.insert(0, str(ROOT))
    from environment.app.main import MODULES, runtime_diagnostics

    seen = set()
    app_dir = APP_DIR.resolve()

    def tracer(frame, event, arg):
        filename = pathlib.Path(frame.f_code.co_filename).resolve()
        if filename.parent == app_dir:
            seen.add(filename.stem)
        return tracer

    previous = sys.gettrace()
    sys.settrace(tracer)
    try:
        diagnostics = runtime_diagnostics(env={})
    finally:
        sys.settrace(previous)
    if diagnostics["status"] != "ok":
        return ["diagnostics_status_" + diagnostics["status"]]
    return sorted(set(MODULES) - seen)


def duplicate_files():
    by_hash = collections.defaultdict(list)
    for path in ROOT.rglob("*"):
        if not path.is_file():
            continue
        relative = path.relative_to(ROOT)
        if any(part in (".git", "__pycache__", ".ruff_cache") for part in relative.parts):
            continue
        if relative.as_posix() == "audit/SHA256SUMS":
            continue
        if path.suffix == ".pyc":
            continue
        if path.stat().st_size == 0:
            continue
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        by_hash[digest].append(relative.as_posix())
    return sorted(rows for rows in by_hash.values() if len(rows) > 1)


def service_section(compose, name):
    pattern = re.compile(
        r"^  " + re.escape(name) + r":\n(.*?)(?=^  [a-z]+:\n|^networks:)",
        re.MULTILINE | re.DOTALL,
    )
    match = pattern.search(compose)
    return match.group(1) if match else ""


def main(argv=None):
    parser = argparse.ArgumentParser(description="Layout verification")
    parser.add_argument("--out-dir", default=None)
    args = parser.parse_args(argv)
    problems = []
    stats = source_stats()
    if stats["src_files"] < 14:
        problems.append("starting source has fewer than 14 business modules")
    if stats["src_bytes"] < 55000:
        problems.append("starting source is below 55000 bytes")
    if stats["duplicate_line_rate"] > 0.20:
        problems.append("starting source duplicate line rate exceeds 0.20")

    orphans = orphan_modules()
    if orphans:
        problems.append("orphan modules: " + ",".join(orphans))
    runtime_missing = runtime_missing_modules()
    if runtime_missing:
        problems.append("runtime diagnostics miss modules: " + ",".join(runtime_missing))
    duplicates = duplicate_files()
    if duplicates:
        problems.append("duplicate files: " + json.dumps(duplicates))

    test_files = sorted((ROOT / "tests").glob("test_*.py"))
    test_bytes = sum(path.stat().st_size for path in test_files)
    if test_bytes < 24000:
        problems.append("test suite is below 24000 bytes")
    for name in ("test.sh", "test_live_integration.py", "test_runtime.py"):
        if not (ROOT / "tests" / name).exists():
            problems.append("tests/" + name + " is missing")
    anti_cheat = (ROOT / "tests" / "test_anti_cheat.py").read_text(encoding="utf-8")
    if "sys.stdlib_module_names" not in anti_cheat:
        problems.append("anti-cheat import allowlist is not derived from stdlib names")
    for word in ("requests", "tests"):
        pattern = chr(92) + "b" + word + chr(92) + "b"
        if pattern in anti_cheat:
            problems.append("anti-cheat carries a bare-word regex for " + word)

    lock_lines = [
        line.strip()
        for line in (ROOT / "requirements.lock").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    for pin in ("pg8000==1.31.2", "redis==5.2.1"):
        if pin not in lock_lines:
            problems.append("requirements.lock is missing " + pin)

    compose = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    for marker in (
        "postgres:16.4-alpine",
        "redis:7.2-alpine",
        "pg_isready",
        "redis-cli",
        "driver: bridge",
        "internal: true",
        "REQUIRE_LIVE_INFRA",
        "PGHOST: db",
        "REDIS_HOST: cache",
        "API_BASE_URL: http://api:8080",
        "./db/init:/docker-entrypoint-initdb.d:ro",
    ):
        if marker not in compose:
            problems.append("docker-compose.yml is missing " + marker)
    if "network_mode:" in compose:
        problems.append("docker-compose.yml must not set network_mode")
    for service in ("db", "cache", "api", "solve", "verify"):
        if not service_section(compose, service):
            problems.append("docker-compose.yml is missing service " + service)
    solve = service_section(compose, "solve")
    if "./environment:/workspace/environment" not in solve:
        problems.append("solve service does not mount the starting source")
    for forbidden in ("./tests", "./solution", "./audit", "./checkpoints"):
        if forbidden in solve:
            problems.append("solve service mounts " + forbidden)
    verify = service_section(compose, "verify")
    for marker in ("condition: service_healthy", "bash", "tests/test.sh"):
        if marker not in verify:
            problems.append("verify service is missing " + marker)
    if "POSTGRES_" + "PASSWORD" in compose:
        problems.append("docker-compose.yml carries a database password value")

    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    for marker in (
        "PYTHONDONTWRITEBYTECODE=1",
        "PYTHONUNBUFFERED=1",
        "pip install --no-cache-dir -r requirements.lock",
        "COPY requirements.lock ./",
        "COPY environment/ environment/",
        "COPY db/init/ db/init/",
        "COPY fixtures/ fixtures/",
        "COPY instruction.md ./",
    ):
        if marker not in dockerfile:
            problems.append("Dockerfile is missing " + marker)
    for line in dockerfile.splitlines():
        if line.startswith("COPY "):
            for forbidden in (
                "tests", "verifier", "solution", "checkpoints", "audit",
                "verification", "milestones",
            ):
                if forbidden in line:
                    problems.append("Dockerfile packages " + forbidden)

    sql_files = sorted((ROOT / "db" / "init").glob("*.sql"))
    if len(sql_files) != 1:
        problems.append("db/init must contain exactly one SQL file")
    if (ROOT / "environment" / "db").exists():
        problems.append("environment/db must not duplicate the database init tree")
    if sql_files:
        schema = sql_files[0].read_text(encoding="utf-8")
        for marker in (
            "CREATE TABLE IF NOT EXISTS gateways",
            "idx_gateways_zone",
            "idx_heartbeats_gateway",
            "CREATE TABLE IF NOT EXISTS manifests",
            "CREATE TABLE IF NOT EXISTS slot_commands",
            "CREATE TABLE IF NOT EXISTS rollout_plans",
            "INSERT INTO abi_variants",
            "INSERT INTO slot_states",
        ):
            if marker not in schema:
                problems.append("database init SQL is missing " + marker)

    for path in ROOT.rglob("*"):
        if ".git" in path.parts:
            continue
        if path.name == "model_" + "trial.py":
            problems.append("retired trial script remains: " + str(path.relative_to(ROOT)))

    similarity = patch_similarity()
    if similarity >= 0.45:
        problems.append("reference and alternative patches are too similar")

    dag = json.loads((ROOT / "milestones" / "DAG.json").read_text(encoding="utf-8"))
    for node in dag["nodes"]:
        checkpoint = ROOT / node["checkpoint"]
        script = checkpoint / "verify.sh"
        if not checkpoint.is_dir():
            problems.append("checkpoint is not a directory: " + node["checkpoint"])
            continue
        if not script.exists():
            problems.append("checkpoint verify.sh is missing: " + node["checkpoint"])
            continue
        script_text = script.read_text(encoding="utf-8")
        if not script_text.startswith("#!/bin/sh"):
            problems.append("checkpoint script lacks a POSIX shebang: " + str(script))
        for marker in ("export PYTHONDONTWRITEBYTECODE=1", "python3 -B"):
            if marker not in script_text:
                problems.append("checkpoint script is missing " + marker + ": " + str(script))
        if re.search(r"\|\s*tail\b", script_text):
            problems.append("checkpoint script pipes through tail: " + str(script))

    banned_chars = ("\u2014", "\u2013", "\u2022", "\u2192")
    for path in ROOT.rglob("*"):
        if not path.is_file() or ".git" in path.parts:
            continue
        if path.suffix not in (".md", ".yaml", ".yml", ".json"):
            continue
        if path.name in ("SHA256SUMS", "mutation_report.json"):
            continue
        file_text = path.read_text(encoding="utf-8", errors="ignore")
        for char in banned_chars:
            if char in file_text:
                problems.append(
                    "banned punctuation in " + str(path.relative_to(ROOT))
                )
        if re.search(r"^- \*\*[^*]+\*\*:", file_text, re.MULTILINE):
            problems.append(
                "bold-label list in " + str(path.relative_to(ROOT))
            )

    inventory = json.loads((ROOT / "spdx_inventory.json").read_text(encoding="utf-8"))
    inventory_names = {row["name"] for row in inventory["dependencies"]}
    for name in ("pg8000", "redis", "python-dateutil", "scramp", "asn1crypto", "six"):
        if name not in inventory_names:
            problems.append("spdx_inventory.json is missing " + name)
    if inventory.get("copyleft_hits"):
        problems.append("spdx_inventory.json carries copyleft hits")

    report = dict(stats)
    report.update({
        "test_files": len(test_files),
        "test_bytes": test_bytes,
        "patch_bytes": sum(
            (ROOT / "solution" / name).stat().st_size
            for name in ("reference.patch", "alt_impl.patch")
        ),
        "patch_similarity": similarity,
        "orphan_modules": orphans,
        "runtime_missing_modules": runtime_missing,
        "duplicate_files": duplicates,
        "has_live_compose": (
            "postgres:16.4-alpine" in compose and "redis:7.2-alpine" in compose
        ),
        "problems": problems,
    })
    report_text = json.dumps(report, indent=2, sort_keys=True)
    if args.out_dir:
        out_dir = pathlib.Path(args.out_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "layout_report.json").write_text(report_text + "\n", encoding="utf-8")
    print(report_text)
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
