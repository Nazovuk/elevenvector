"""Scheduled market outcome contract; no acquisition or eligibility expansion."""

from datetime import timedelta

from psycopg.types.json import Jsonb

from .acquisition import AcquisitionStatus

POLICY = "scheduled-market-outcome-v1"
RETRY_DELAY = timedelta(minutes=30)  # Existing odds cache TTL; never retry in this work unit.
MAX_DAILY_ATTEMPTS = 2


def capture(outcomes, fixture_id, outcome, reason, result=None):
    if outcomes is None:
        return
    outcomes[fixture_id] = {
        "outcome": outcome,
        "reason_code": reason,
        "policy": POLICY,
        "operation": result.operation if result else None,
        "provider_status": result.status.value if result else None,
        "http_status": result.http_status if result else None,
        "request_fingerprint": result.fingerprint if result else None,
        "response_hash": result.response_hash if result else None,
        "observed_at": result.observed_at.isoformat() if result else None,
        "response_diagnostics": dict(result.response_diagnostics) if result else {},
        "validation_status": reason,
    }


def validated_rows(result, *, discovery):
    """HTTP success alone proves neither an event catalogue nor an odds response."""
    if result.status not in (AcquisitionStatus.SUCCESS_DATA, AcquisitionStatus.SUCCESS_EMPTY):
        retryable = result.status in (
            AcquisitionStatus.PARSE_ERROR,
            AcquisitionStatus.TRANSIENT_ERROR,
            AcquisitionStatus.PROVIDER_ERROR,
            AcquisitionStatus.RATE_LIMITED,
        )
        reason = (
            "RESPONSE_PARSE_FAILURE"
            if result.status is AcquisitionStatus.PARSE_ERROR
            else result.status.value
        )
        return None, ("RETRYABLE_FAILURE" if retryable else "TERMINAL_PROVIDER_FAILURE", reason)
    payload = result.payload
    if isinstance(payload, dict) and (payload.get("error") or payload.get("success") is False):
        return None, ("TERMINAL_PROVIDER_FAILURE", "PROVIDER_APPLICATION_ERROR")
    rows = payload.get("data") if isinstance(payload, dict) else payload
    if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
        return None, ("TERMINAL_PROVIDER_FAILURE", "RESPONSE_SCHEMA_MISMATCH")
    for row in rows:
        if row.get("id") is None or isinstance(row["id"], (dict, list, bool)):
            return None, ("TERMINAL_PROVIDER_FAILURE", "RESPONSE_SCHEMA_MISMATCH")
        if discovery:

            def name(side):
                value = row.get(side + "Team", row.get(side, row.get(side + "_team")))
                return value.get("name") if isinstance(value, dict) else value

            if (
                not isinstance(row.get("league"), dict)
                or not row["league"].get("name")
                or not name("home")
                or not name("away")
                or not (row.get("date") or row.get("commence_time"))
            ):
                return None, ("TERMINAL_PROVIDER_FAILURE", "RESPONSE_SCHEMA_MISMATCH")
        elif not isinstance(row.get("bookmakers", row.get("bookmaker")), dict):
            return None, ("TERMINAL_PROVIDER_FAILURE", "RESPONSE_SCHEMA_MISMATCH")
    return rows, None


def persist(connection, fixture_id, as_of, item):
    previous = connection.execute(
        "SELECT coalesce(max(attempt_number),0) FROM football_market_attempt_outcomes "
        "WHERE fixture_id=%s AND attempt_date=%s LIMIT 1",
        (fixture_id, as_of.date()),
    ).fetchone()[0]
    number = previous + 1
    if number > MAX_DAILY_ATTEMPTS:
        raise ValueError("MARKET_DAILY_RETRY_BOUND_EXCEEDED")
    item = dict(item)
    retry_after = None
    if item["outcome"] == "RETRYABLE_FAILURE":
        if number == MAX_DAILY_ATTEMPTS:
            item["original_reason"] = item["reason_code"]
            item["outcome"] = "TERMINAL_PROVIDER_FAILURE"
            item["reason_code"] = "MARKET_RETRY_LIMIT_REACHED"
        else:
            retry_after = as_of + RETRY_DELAY
    connection.execute(
        "INSERT INTO football_market_attempt_outcomes "
        "(fixture_id,attempt_date,attempt_number,outcome,reason_code,detail,retry_after) "
        "VALUES (%s,%s,%s,%s,%s,%s,%s)",
        (
            fixture_id,
            as_of.date(),
            number,
            item["outcome"],
            item["reason_code"],
            Jsonb(item),
            retry_after,
        ),
    )
    if item["outcome"] != "RETRYABLE_FAILURE":
        connection.execute(
            "INSERT INTO football_market_attempts(fixture_id,attempt_date) VALUES (%s,%s) "
            "ON CONFLICT DO NOTHING",
            (fixture_id, as_of.date()),
        )
    return {
        "fixture_id": str(fixture_id),
        "outcome": item["outcome"],
        "reason_code": item["reason_code"],
        "retry_after": retry_after.isoformat() if retry_after else None,
    }
