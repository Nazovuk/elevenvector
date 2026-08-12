"""Credential-safe environment readiness reporting for local development."""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path


class EnvironmentCategory(StrEnum):
    """The operational role of an environment variable."""

    REQUIRED_FOR_CORE_LOCAL = "required-for-core-local"
    OPTIONAL_PROVIDER = "optional-provider"
    FUTURE_OPTIONAL_INTEGRATION = "future-optional-integration"


@dataclass(frozen=True)
class EnvironmentVariable:
    """A named environment variable without its value."""

    name: str
    category: EnvironmentCategory


@dataclass(frozen=True)
class EnvironmentReadiness:
    """A secret-free readiness result suitable for local diagnostics."""

    name: str
    category: EnvironmentCategory
    configured: bool


ENVIRONMENT_VARIABLES: tuple[EnvironmentVariable, ...] = (
    EnvironmentVariable("HIGHLIGHTLY_API_KEY", EnvironmentCategory.OPTIONAL_PROVIDER),
    EnvironmentVariable("ODDS_API_IO_KEY", EnvironmentCategory.OPTIONAL_PROVIDER),
    EnvironmentVariable("THE_ODDS_API_KEY", EnvironmentCategory.OPTIONAL_PROVIDER),
    EnvironmentVariable("OPENAI_API_KEY", EnvironmentCategory.FUTURE_OPTIONAL_INTEGRATION),
    EnvironmentVariable("GEMINI_API_KEY", EnvironmentCategory.FUTURE_OPTIONAL_INTEGRATION),
)


def inspect_environment(
    environment: Mapping[str, str] | None = None,
) -> tuple[EnvironmentReadiness, ...]:
    """Return credential-free configuration readiness without loading files."""

    source = os.environ if environment is None else environment
    return tuple(
        EnvironmentReadiness(
            name=variable.name,
            category=variable.category,
            configured=bool(source.get(variable.name, "").strip()),
        )
        for variable in ENVIRONMENT_VARIABLES
    )


def format_readiness_report(readiness: tuple[EnvironmentReadiness, ...]) -> str:
    """Format states only; a credential value can never appear in this report."""

    return "\n".join(
        f"{item.name}: {'configured' if item.configured else 'not configured'} "
        f"({item.category.value})"
        for item in readiness
    )


def load_local_environment(path: Path | None = None) -> dict[str, str]:
    """Load simple local dotenv assignments only for explicit local commands.

    This function deliberately returns no diagnostic output.  Callers must use
    ``inspect_environment`` for safe readiness reporting rather than printing
    this mapping or its values.
    """

    env_path = path or Path.cwd() / ".env.local"
    values = dict(os.environ)
    if not env_path.is_file():
        return values
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        name, value = line.split("=", 1)
        name = name.strip()
        value = value.strip().strip('"').strip("'")
        if name and name not in values:
            values[name] = value
    return values
