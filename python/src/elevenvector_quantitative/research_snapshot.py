"""Immutable, local-first M6 research snapshots.

The snapshot is intentionally a narrow serialization of ``ResearchSample``.
It contains the leakage-safe M4-to-M5 state and targets needed by M6, but no
provider payloads, credentials, market evidence, or database-only blobs.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import UUID

from .features import DATA_CONTRACT_VERSION, FEATURE_SCHEMA_VERSION, DataClass
from .goal_model import (
    GOAL_MODEL_CONFIGURATION_VERSION,
    GOAL_MODEL_SPECIFICATION_VERSION,
    GoalModelInput,
)
from .research import ActualOutcome, ResearchSample, ResearchStatus

RESEARCH_SNAPSHOT_SCHEMA_VERSION = "research-snapshot-v1.0.0"


def _iso(value: datetime) -> str:
    return value.astimezone(UTC).isoformat()


def _datetime(value: str) -> datetime:
    parsed = datetime.fromisoformat(value)
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def _input_payload(value: GoalModelInput | None) -> dict[str, Any] | None:
    return asdict(value) if value is not None else None


def _sample_payload(sample: ResearchSample) -> dict[str, Any]:
    return {
        "fixture_id": str(sample.fixture_id),
        "competition_id": str(sample.competition_id),
        "competition_season_id": str(sample.competition_season_id),
        "competition_name": sample.competition_name,
        "season_label": sample.season_label,
        "home_team_id": str(sample.home_team_id),
        "away_team_id": str(sample.away_team_id),
        "kickoff": _iso(sample.kickoff),
        "prediction_cutoff": _iso(sample.prediction_cutoff),
        "feature_snapshot_hash": sample.feature_snapshot_hash,
        "m5_input": _input_payload(sample.m5_input),
        "home_elo": sample.home_elo,
        "away_elo": sample.away_elo,
        "actual_home_goals": sample.actual_home_goals,
        "actual_away_goals": sample.actual_away_goals,
        "actual_outcome": sample.actual_outcome.value,
        "actual_btts": sample.actual_btts,
        "actual_over_2_5": sample.actual_over_2_5,
        "data_class": sample.data_class.value,
        "feature_schema_version": sample.feature_schema_version,
        "data_contract_version": sample.data_contract_version,
        "target_observed_at": _iso(sample.target_observed_at),
        "status": sample.status.value,
        "reason": sample.reason,
    }


def _sample_from_payload(value: dict[str, Any]) -> ResearchSample:
    model_input = value.get("m5_input")
    return ResearchSample(
        fixture_id=UUID(value["fixture_id"]),
        competition_id=UUID(value["competition_id"]),
        competition_season_id=UUID(value["competition_season_id"]),
        competition_name=str(value["competition_name"]),
        season_label=str(value["season_label"]),
        home_team_id=UUID(value["home_team_id"]),
        away_team_id=UUID(value["away_team_id"]),
        kickoff=_datetime(value["kickoff"]),
        prediction_cutoff=_datetime(value["prediction_cutoff"]),
        feature_snapshot_hash=str(value["feature_snapshot_hash"]),
        m5_input=(
            GoalModelInput(
                **{
                    **model_input,
                    "data_class": DataClass(model_input["data_class"]),
                }
            )
            if model_input is not None
            else None
        ),
        home_elo=value.get("home_elo"),
        away_elo=value.get("away_elo"),
        actual_home_goals=int(value["actual_home_goals"]),
        actual_away_goals=int(value["actual_away_goals"]),
        actual_outcome=ActualOutcome(value["actual_outcome"]),
        actual_btts=bool(value["actual_btts"]),
        actual_over_2_5=bool(value["actual_over_2_5"]),
        data_class=DataClass(value["data_class"]),
        feature_schema_version=str(value["feature_schema_version"]),
        data_contract_version=str(value["data_contract_version"]),
        target_observed_at=_datetime(value["target_observed_at"]),
        status=ResearchStatus(value["status"]),
        reason=str(value["reason"]),
    )


@dataclass(frozen=True)
class ResearchSnapshot:
    """One immutable M6 cohort and its canonical source high-water marks."""

    samples: tuple[ResearchSample, ...]
    source_high_water: dict[str, str | int]
    snapshot_schema_version: str = RESEARCH_SNAPSHOT_SCHEMA_VERSION
    feature_schema_version: str = FEATURE_SCHEMA_VERSION
    data_contract_version: str = DATA_CONTRACT_VERSION
    model_configuration_version: str = GOAL_MODEL_CONFIGURATION_VERSION
    model_specification_version: str = GOAL_MODEL_SPECIFICATION_VERSION
    fingerprint: str = ""

    def payload(self) -> dict[str, Any]:
        return {
            "snapshot_schema_version": self.snapshot_schema_version,
            "feature_schema_version": self.feature_schema_version,
            "data_contract_version": self.data_contract_version,
            "model_configuration_version": self.model_configuration_version,
            "model_specification_version": self.model_specification_version,
            "source_high_water": self.source_high_water,
            "sample_count": len(self.samples),
            "samples": [_sample_payload(sample) for sample in self.samples],
        }


def _content_hash(payload: dict[str, Any]) -> str:
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def build_research_snapshot(
    samples: tuple[ResearchSample, ...],
    *,
    source_high_water: dict[str, str | int] | None = None,
) -> ResearchSnapshot:
    ordered = tuple(sorted(samples, key=lambda sample: (sample.kickoff, str(sample.fixture_id))))
    provisional = ResearchSnapshot(
        samples=ordered,
        source_high_water=source_high_water or _high_water(ordered),
    )
    return ResearchSnapshot(
        samples=provisional.samples,
        source_high_water=provisional.source_high_water,
        snapshot_schema_version=provisional.snapshot_schema_version,
        feature_schema_version=provisional.feature_schema_version,
        data_contract_version=provisional.data_contract_version,
        model_configuration_version=provisional.model_configuration_version,
        model_specification_version=provisional.model_specification_version,
        fingerprint=_content_hash(provisional.payload()),
    )


def _high_water(samples: tuple[ResearchSample, ...]) -> dict[str, str | int]:
    if not samples:
        return {"sample_count": 0, "max_target_observed_at": None, "max_kickoff": None}
    return {
        "sample_count": len(samples),
        "max_target_observed_at": max(_iso(sample.target_observed_at) for sample in samples),
        "max_kickoff": max(_iso(sample.kickoff) for sample in samples),
    }


def merge_research_snapshots(
    base: ResearchSnapshot, additions: tuple[ResearchSample, ...]
) -> ResearchSnapshot:
    by_fixture = {sample.fixture_id: sample for sample in base.samples}
    for sample in additions:
        previous = by_fixture.get(sample.fixture_id)
        if previous is not None and _sample_payload(previous) != _sample_payload(sample):
            raise ValueError(f"immutable snapshot conflict for fixture {sample.fixture_id}")
        by_fixture[sample.fixture_id] = sample
    return build_research_snapshot(tuple(by_fixture.values()))


def write_research_snapshot(snapshot: ResearchSnapshot, output: Path) -> Path:
    directory = output if output.suffix == "" else output.parent
    snapshot_directory = directory / snapshot.fingerprint
    snapshot_directory.mkdir(parents=True, exist_ok=True)
    path = snapshot_directory / "snapshot.json"
    payload = {**snapshot.payload(), "fingerprint": snapshot.fingerprint}
    serialized = json.dumps(payload, indent=2, sort_keys=True) + "\n"
    if path.exists():
        if path.read_text(encoding="utf-8") != serialized:
            raise FileExistsError(f"immutable research snapshot already differs: {path}")
        return path
    with path.open("x", encoding="utf-8") as handle:
        handle.write(serialized)
    return path


def load_research_snapshot(path: Path) -> ResearchSnapshot:
    source = path / "snapshot.json" if path.is_dir() else path
    payload = json.loads(source.read_text(encoding="utf-8"))
    declared = str(payload.get("fingerprint", ""))
    raw = {key: value for key, value in payload.items() if key != "fingerprint"}
    if declared != _content_hash(raw):
        raise ValueError(f"research snapshot fingerprint mismatch: {source}")
    samples = tuple(_sample_from_payload(value) for value in raw["samples"])
    if int(raw["sample_count"]) != len(samples):
        raise ValueError("research snapshot sample count mismatch")
    snapshot = ResearchSnapshot(
        samples=samples,
        source_high_water=dict(raw["source_high_water"]),
        snapshot_schema_version=str(raw["snapshot_schema_version"]),
        feature_schema_version=str(raw["feature_schema_version"]),
        data_contract_version=str(raw["data_contract_version"]),
        model_configuration_version=str(raw["model_configuration_version"]),
        model_specification_version=str(raw["model_specification_version"]),
        fingerprint=declared,
    )
    if snapshot.snapshot_schema_version != RESEARCH_SNAPSHOT_SCHEMA_VERSION:
        raise ValueError("unsupported research snapshot schema version")
    if snapshot.feature_schema_version != FEATURE_SCHEMA_VERSION:
        raise ValueError("research snapshot feature schema is incompatible")
    return snapshot
