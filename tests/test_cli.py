from __future__ import annotations

import json

from typer.testing import CliRunner

from payout_match.__main__ import app

runner = CliRunner()


def test_demo_json_reports_seed_and_open_items():
    result = runner.invoke(app, ["demo", "--json-out"])
    assert result.exit_code == 0, result.output
    payload = json.loads(result.output)
    assert payload["batch"] == "b-261125-a"
    assert payload["summary"]["open_count"] == 3
    assert payload["unresolved"][0]["ref"] == "O-1002"


def test_doctor_reports_local_checks_without_model_call():
    result = runner.invoke(app, ["doctor", "--json-out"])
    assert result.exit_code == 0, result.output
    payload = json.loads(result.output)
    assert payload["seed_batch"] == "b-261125-a"
    assert payload["prompt_exists"] is True
    assert payload["model_configured"] is False
    assert payload["database_exists"] is True
