#!/usr/bin/env python3
"""Small offline secret-safety guard for M0 local verification and CI."""

from __future__ import annotations

from pathlib import Path
import re
import subprocess
import sys


ROOT = Path(__file__).resolve().parent.parent
PROHIBITED_ENV_FILES = (".env", ".env.local", ".env.development", ".env.production")
SOURCE_SUFFIXES = {".js", ".json", ".mjs", ".py", ".toml", ".ts", ".tsx", ".yaml", ".yml"}
SECRET_PATTERNS = (
    re.compile(r"\bgh[pousr]_[A-Za-z0-9_]{20,}\b"),
    re.compile(r"\bsk-[A-Za-z0-9_-]{20,}\b"),
    re.compile(r"\bAIza[A-Za-z0-9_-]{20,}\b"),
    re.compile(
        r"(?i)\b(?:api[_-]?key|secret|token|password)\b\s*[:=]\s*['\"][A-Za-z0-9_./=-]{20,}['\"]"
    ),
)


def git(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args], cwd=ROOT, check=False, capture_output=True, text=True
    )


def source_files() -> list[Path]:
    result = git("ls-files", "--cached", "--others", "--exclude-standard")
    if result.returncode:
        raise RuntimeError(result.stderr.strip() or "git ls-files failed")
    candidates = (ROOT / line for line in result.stdout.splitlines())
    return sorted(
        path
        for path in candidates
        if path.is_file()
        and (path.suffix in SOURCE_SUFFIXES or path.name == "Makefile")
        and path.name != ".env.example"
    )


def main() -> int:
    failures: list[str] = []
    for filename in PROHIBITED_ENV_FILES:
        if git("check-ignore", "--quiet", filename).returncode != 0:
            failures.append(f"{filename} must be ignored")
        if git("ls-files", "--error-unmatch", filename).returncode == 0:
            failures.append(f"{filename} must not be tracked")

    if git("check-ignore", "--quiet", ".env.example").returncode == 0:
        failures.append(".env.example must remain trackable")

    for path in source_files():
        text = path.read_text(encoding="utf-8", errors="replace")
        if any(pattern.search(text) for pattern in SECRET_PATTERNS):
            failures.append(f"possible credential in {path.relative_to(ROOT)}")

    if failures:
        print("secret guard failed:", file=sys.stderr)
        for failure in failures:
            print(f"- {failure}", file=sys.stderr)
        return 1

    print("secret guard: ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
