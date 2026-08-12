#!/usr/bin/env python3
"""Deterministic M0 repository-structure and version-manifest validation."""

from __future__ import annotations

import json
from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parent.parent
MANIFEST_PATH = ROOT / "packages" / "contracts" / "version-manifest.json"
IDENTITY_POLICY_PATH = ROOT / "packages" / "contracts" / "identity-policy.json"
REQUIRED_PATHS = (
    ROOT / "python" / "pyproject.toml",
    ROOT / "python" / "src" / "elevenvector_quantitative" / "__init__.py",
    ROOT / "apps" / "web" / "tsconfig.json",
    MANIFEST_PATH,
    IDENTITY_POLICY_PATH,
    ROOT / ".env.example",
)
REQUIRED_MANIFEST_KEYS = (
    "foundation_version",
    "version_manifest_schema_version",
    "data_contract_version",
    "feature_schema_version",
    "model_version",
    "calibration_version",
    "quality_policy_version",
    "devig_version",
    "decision_policy_version",
    "cost_policy_version",
    "acquisition_contract_version",
    "historical_ingestion_contract_version",
    "feature_configuration_version",
    "provider_mapping_version",
    "ai_extraction_schema_version",
)


def main() -> int:
    missing = [str(path.relative_to(ROOT)) for path in REQUIRED_PATHS if not path.is_file()]
    if missing:
        print(f"repository sanity failed: missing {', '.join(missing)}", file=sys.stderr)
        return 1

    try:
        manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        print(f"repository sanity failed: invalid version manifest: {error.msg}", file=sys.stderr)
        return 1

    invalid = [
        key
        for key in REQUIRED_MANIFEST_KEYS
        if not isinstance(manifest.get(key), str) or not manifest[key].strip()
    ]
    if invalid:
        print(f"repository sanity failed: invalid manifest keys: {', '.join(invalid)}", file=sys.stderr)
        return 1

    try:
        identity_policy = json.loads(IDENTITY_POLICY_PATH.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        print(f"repository sanity failed: invalid identity policy: {error.msg}", file=sys.stderr)
        return 1

    if (
        not isinstance(identity_policy.get("identity_policy_version"), str)
        or not identity_policy["identity_policy_version"].strip()
        or not isinstance(identity_policy.get("fixture_kickoff_tolerance_minutes"), int)
        or identity_policy["fixture_kickoff_tolerance_minutes"] <= 0
    ):
        print("repository sanity failed: invalid identity policy", file=sys.stderr)
        return 1

    print("repository sanity: ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
