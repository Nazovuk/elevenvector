"""Timestamp-only replay of the bounded current-week intelligence queue."""

import json
from dataclasses import replace
from datetime import datetime, timedelta
from math import ceil
from pathlib import Path
from uuid import uuid4

import pytest
from test_decision import NOW, candidate

from elevenvector_quantitative.decision import (
    DecisionError,
    DecisionService,
    RunMode,
    evaluate_candidate,
)
from elevenvector_quantitative.football_scheduler import DECISION_FIXTURE_LIMIT, FEATURE_LIMIT
from elevenvector_quantitative.scheduler_budget import MAX_APPLICATION_BYTES


def missed_deadlines(features_per_hour):
    frozen = json.loads(
        (Path(__file__).parent / "fixtures/weekly_intelligence_queue.json").read_text()
    )
    as_of = datetime.fromisoformat(frozen["as_of"])
    pending = sorted(
        datetime.fromisoformat(group["kickoff"])
        for group in frozen["kickoff_groups"]
        for _ in range(group["count"])
    )
    assert len(pending) == frozen["pending_features"] == 272
    run = as_of.replace(minute=23, second=0, microsecond=0)
    if run <= as_of:
        run += timedelta(hours=1)
    missed = 0
    while pending:
        expired = [kickoff for kickoff in pending if kickoff - timedelta(minutes=10) <= run]
        missed += len(expired)
        pending = [kickoff for kickoff in pending if kickoff - timedelta(minutes=10) > run]
        due = [kickoff for kickoff in pending if kickoff - timedelta(hours=48) <= run]
        serviced = due[:features_per_hour]
        for kickoff in serviced:
            pending.remove(kickoff)
        run += timedelta(hours=1)
    return missed


def test_frozen_queue_requires_four_first_services_per_hour():
    # Necessary capacity under hourly service; this does not claim remote latency
    # or phase admission is guaranteed by a local timestamp simulation.
    assert missed_deadlines(2) == 121
    assert missed_deadlines(3) == 46
    assert missed_deadlines(4) == 0
    assert FEATURE_LIMIT == 8
    assert MAX_APPLICATION_BYTES == 750_000


def test_decision_batch_can_cover_due_cohort_plus_market_updates_in_one_day():
    assert 297 > 24  # Previous one-fixture-per-hour bound was insufficient.
    assert ceil((297 + 27) / DECISION_FIXTURE_LIMIT) == 21


def test_batch_validates_every_baq_before_any_insert():
    class RejectWrites:
        def execute(self, *args):
            pytest.fail("invalid batches must be rejected before SQL")

    decision = evaluate_candidate(candidate(), mode=RunMode.SHADOW, as_of=NOW)
    service = DecisionService(RejectWrites())
    assert service.persist_decisions_with_status(uuid4(), []) == 0
    with pytest.raises(DecisionError, match="aggregate does not reconcile"):
        service.persist_decisions_with_status(uuid4(), [decision, replace(decision, baq=0)])
    with pytest.raises(DecisionError, match="batch exceeds"):
        service.persist_decisions_with_status(uuid4(), [decision] * 113)
