from elevenvector_quantitative.config import format_readiness_report, inspect_environment


def test_readiness_reports_state_without_credential_value() -> None:
    credential = "do-not-print-this-credential"

    report = format_readiness_report(inspect_environment({"HIGHLIGHTLY_API_KEY": credential}))

    assert "HIGHLIGHTLY_API_KEY: configured" in report
    assert credential not in report
    assert "THE_ODDS_API_KEY: not configured" in report
