"""Negative controls: partial or constant variants must fail."""

import os
import pathlib
import shutil
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
ENV = {
    key: value
    for key, value in os.environ.items()
    if key not in ("REQUIRE_LIVE_INFRA", "PGHOST", "REDIS_HOST", "API_BASE_URL")
}
ENV["PYTHONDONTWRITEBYTECODE"] = "1"
CORE = ("ring_planner.py", "manifest_guard.py", "health_watcher.py",
        "rollback_mgr.py")


def run_suite(work):
    proc = subprocess.run(
        [sys.executable, "-m", "unittest", "discover", "-s", "tests"],
        cwd=work, capture_output=True, text=True, timeout=300, env=ENV,
    )
    tail = (proc.stdout + proc.stderr).strip().splitlines()[-3:]
    return proc.returncode, tail


def apply_reference(work):
    subprocess.run(
        ["bash", "solution/solve.sh", str(work)],
        cwd=work, check=True, capture_output=True, text=True, timeout=120, env=ENV,
    )


def main():
    lines = []
    all_rejected = True
    with tempfile.TemporaryDirectory() as td:
        def fresh(name):
            work = pathlib.Path(td) / name
            shutil.copytree(
                ROOT, work,
                ignore=shutil.ignore_patterns(".git", "__pycache__", "*.pyc"),
            )
            return work

        def restore_starting(work, names):
            for name in names:
                shutil.copy(
                    ROOT / "environment" / "app" / name,
                    work / "environment" / "app" / name,
                )

        work = fresh("nc1")
        apply_reference(work)
        restore_starting(
            work, ("manifest_guard.py", "health_watcher.py", "rollback_mgr.py")
        )
        code, tail = run_suite(work)
        lines.append(
            "NC1 planner only partial change: exit=%d rejected=%s | %s"
            % (code, code != 0, " / ".join(tail))
        )
        all_rejected &= code != 0

        work = fresh("nc2")
        apply_reference(work)
        target = work / "environment" / "app" / "manifest_guard.py"
        text = target.read_text(encoding="utf-8")
        anchor = "if not ed25519_verify(public, canonical_manifest_bytes(manifest), signature):"
        assert anchor in text
        target.write_text(text.replace(anchor, "if False:", 1), encoding="utf-8")
        code, tail = run_suite(work)
        lines.append(
            "NC2 signature check removed: exit=%d rejected=%s | %s"
            % (code, code != 0, " / ".join(tail))
        )
        all_rejected &= code != 0

        work = fresh("nc3")
        apply_reference(work)
        restore_starting(work, ("health_watcher.py",))
        code, tail = run_suite(work)
        lines.append(
            "NC3 starting watcher retained: exit=%d rejected=%s | %s"
            % (code, code != 0, " / ".join(tail))
        )
        all_rejected &= code != 0

        work = fresh("nc4")
        apply_reference(work)
        restore_starting(work, ("rollback_mgr.py",))
        code, tail = run_suite(work)
        lines.append(
            "NC4 starting rollback retained: exit=%d rejected=%s | %s"
            % (code, code != 0, " / ".join(tail))
        )
        all_rejected &= code != 0

        work = fresh("nc5")
        apply_reference(work)
        restore_starting(work, ("ring_planner.py",))
        code, tail = run_suite(work)
        lines.append(
            "NC5 starting planner retained: exit=%d rejected=%s | %s"
            % (code, code != 0, " / ".join(tail))
        )
        all_rejected &= code != 0

    output = "\n".join(lines) + "\nall_rejected=%s\n" % all_rejected
    (ROOT / "audit" / "negative_controls.txt").write_text(output, encoding="utf-8")
    print(output, end="")
    return 0 if all_rejected else 1


if __name__ == "__main__":
    raise SystemExit(main())
