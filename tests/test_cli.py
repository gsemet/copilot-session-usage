"""Unit tests for cli.py — Click CLI entry point."""

from __future__ import annotations

import json
from datetime import datetime, timezone

import pytest
from click.testing import CliRunner

from copilot_session_usage._internal.core import PricingRefreshResult
from copilot_session_usage.cli import _format_display_path, cli


@pytest.fixture
def runner():
    return CliRunner()


@pytest.fixture
def sample_session_dir(tmp_path):
    """Create a temporary session directory with one JSONL file."""
    session_dir = tmp_path / "sess-abc"
    session_dir.mkdir()
    events = [
        json.dumps(
            {
                "ts": 500,
                "type": "user_message",
                "attrs": {"content": "/my-skill"},
            }
        ),
        json.dumps(
            {
                "ts": 1_000_000,
                "type": "llm_request",
                "attrs": {
                    "model": "claude-sonnet-4.6",
                    "inputTokens": 1000,
                    "outputTokens": 100,
                    "cachedTokens": 0,
                },
            }
        ),
        json.dumps(
            {
                "ts": 1_000_000,
                "type": "tool_call",
                "name": "read_file",
                "attrs": {},
            }
        ),
    ]
    (session_dir / "main.jsonl").write_text("\n".join(events) + "\n", encoding="utf-8")
    return session_dir


# ─── Top-level group ──────────────────────────────────────────────────────────


def test_cli_help(runner):
    result = runner.invoke(cli, ["--help"])
    assert result.exit_code == 0
    assert "analyze" in result.output
    assert "latest" in result.output
    assert "find" in result.output
    assert "id" in result.output
    assert "list" in result.output
    assert "batch" in result.output
    assert "amend-commit" in result.output
    assert "pricing" in result.output
    assert "refresh-pricing" in result.output


def test_pricing_refresh_command(runner, mocker, tmp_path):
    attempted_at = datetime(2026, 8, 5, 12, 14, 8, 393302, tzinfo=timezone.utc)
    captured_at = datetime(2026, 8, 5, 12, 14, 8, 555570, tzinfo=timezone.utc)
    mocker.patch(
        "copilot_session_usage._internal.core.refresh_pricing",
        return_value=PricingRefreshResult(
            status="updated",
            updated=True,
            forced=True,
            source="upstream",
            path=tmp_path / "models-and-pricing.yml",
            lock_path=tmp_path / "models-and-pricing.lock",
            model_count=3,
            previous_count=2,
            checksum="abc123",
            attempted_at=attempted_at,
            captured_at=captured_at,
        ),
    )

    result = runner.invoke(cli, ["pricing", "refresh", "--force"])

    assert result.exit_code == 0
    assert "Pricing refresh" in result.output
    assert "Result           Updated" in result.output
    assert "Attempted        2026-08-05 12:14:08 UTC" in result.output
    assert "Latest refresh   2026-08-05 12:14:08 UTC" in result.output
    assert "Models           3" in result.output
    assert (
        f"Cache file       {_format_display_path(tmp_path / 'models-and-pricing.yml')}"
        in result.output
    )
    assert (
        f"Metadata file    {_format_display_path(tmp_path / 'models-and-pricing.lock')}"
        in result.output
    )


def test_pricing_status_command(runner, mocker, tmp_path):
    mocker.patch(
        "copilot_session_usage._internal.core.pricing_status",
        return_value={"cache_dir": str(tmp_path), "cached": False},
    )

    result = runner.invoke(cli, ["pricing", "status"])

    assert result.exit_code == 0
    assert str(tmp_path) in result.output
    assert "cached: False" in result.output


def test_refresh_pricing_compatibility_alias(runner, mocker):
    refresh = mocker.patch(
        "copilot_session_usage._internal.core.refresh_pricing",
        return_value=PricingRefreshResult(
            status="skipped",
            updated=False,
            forced=False,
            source="cache",
            path=None,
            lock_path=None,
            model_count=3,
            previous_count=3,
            checksum="abc123",
            attempted_at=datetime.now(timezone.utc),
        ),
    )

    result = runner.invoke(cli, ["refresh-pricing"])

    assert result.exit_code == 0
    assert "Result           Skipped (attempted within 24 hours)" in result.output
    refresh.assert_called_once_with(force=False)


def test_cli_help_mentions_agent_choices(runner):
    result = runner.invoke(cli, ["--help"])
    assert result.exit_code == 0
    assert "--agent" in result.output
    assert "[vscode|cli|all]" in result.output
    assert "--session-root" in result.output


# ─── analyze command ──────────────────────────────────────────────────────────


def test_analyze_command(runner, sample_session_dir):
    result = runner.invoke(cli, ["analyze", str(sample_session_dir)])
    assert result.exit_code == 0
    assert "claude-sonnet-4.6" in result.output or "JSON" in result.output


def test_analyze_command_not_found(runner):
    result = runner.invoke(cli, ["analyze", "/nonexistent/path"])
    assert result.exit_code != 0
    assert "not found" in result.output


def test_analyze_command_json_output(runner, sample_session_dir):
    result = runner.invoke(cli, ["analyze", str(sample_session_dir), "--format", "json"])
    assert result.exit_code == 0
    data = json.loads(result.output)
    assert "total" in data


def test_analyze_command_output_file(runner, sample_session_dir, tmp_path):
    out_file = tmp_path / "report.json"
    result = runner.invoke(
        cli, ["analyze", str(sample_session_dir), "--format", "json", "--output", str(out_file)]
    )
    assert result.exit_code == 0
    assert out_file.exists()
    data = json.loads(out_file.read_text())
    assert "total" in data


# ─── latest command ───────────────────────────────────────────────────────────


def test_latest_command(runner, sample_session_dir, mocker):
    mock_find = mocker.patch("copilot_session_usage._internal.vscode.find_latest_session_dir")
    mock_meta = mocker.patch("copilot_session_usage._internal.vscode.find_session_metadata_by_id")
    mock_find.return_value = sample_session_dir
    mock_meta.return_value = {"session_id": "sess-abc", "title": "Latest Title"}
    result = runner.invoke(cli, ["latest"])
    assert result.exit_code == 0
    assert "Latest Title" in result.output


def test_latest_command_not_found(runner, mocker):
    mock_find = mocker.patch("copilot_session_usage._internal.vscode.find_latest_session_dir")
    mock_find.return_value = None
    result = runner.invoke(cli, ["latest"])
    assert result.exit_code != 0
    assert "no session logs found" in result.output


def test_latest_command_with_workspace_filter(runner, sample_session_dir, mocker):
    mock_find = mocker.patch("copilot_session_usage._internal.vscode.find_latest_session_dir")
    mock_meta = mocker.patch("copilot_session_usage._internal.vscode.find_session_metadata_by_id")
    mock_find.return_value = sample_session_dir
    mock_meta.return_value = {"session_id": "sess-abc", "title": "Filtered Title"}
    result = runner.invoke(cli, ["latest", "--workspace", "/some/project"])
    assert result.exit_code == 0
    assert "Filtered Title" in result.output


# ─── find command ─────────────────────────────────────────────────────────────


def test_find_command_single_match(runner, sample_session_dir, mocker):
    mock_find = mocker.patch("copilot_session_usage._internal.vscode.find_sessions_by_title")
    mock_find.return_value = [
        {
            "session_id": "s1",
            "title": "Hello",
            "debug_log_dir": str(sample_session_dir),
            "created_ms": 1_000_000,
        }
    ]
    result = runner.invoke(cli, ["find", "hello"])
    assert result.exit_code == 0


def test_find_command_multiple_matches(runner, mocker):
    mock_find = mocker.patch("copilot_session_usage._internal.vscode.find_sessions_by_title")
    mock_find.return_value = [
        {
            "session_id": "s1",
            "title": "Hello",
            "debug_log_dir": "/tmp/fake1",
            "created_ms": 1_000_000,
        },
        {
            "session_id": "s2",
            "title": "Hello",
            "debug_log_dir": "/tmp/fake2",
            "created_ms": 2_000_000,
        },
    ]
    result = runner.invoke(cli, ["find", "hello"])
    assert result.exit_code == 1
    assert "Multiple sessions match" in result.output


def test_find_command_no_match(runner, mocker):
    mock_find = mocker.patch("copilot_session_usage._internal.vscode.find_sessions_by_title")
    mock_find.return_value = []
    result = runner.invoke(cli, ["find", "nonexistent"])
    assert result.exit_code != 0
    assert "no sessions found" in result.output


def test_find_command_missing_logs(runner, mocker):
    mock_find = mocker.patch("copilot_session_usage._internal.vscode.find_sessions_by_title")
    mock_find.return_value = [
        {
            "session_id": "s1",
            "title": "Hello",
            "debug_log_dir": "/nonexistent",
            "created_ms": 1_000_000,
        }
    ]
    result = runner.invoke(cli, ["find", "hello"])
    assert result.exit_code != 0
    assert "session logs not present" in result.output


# ─── id command ───────────────────────────────────────────────────────────────


def test_id_command(runner, sample_session_dir, mocker):
    mock_find = mocker.patch("copilot_session_usage._internal.vscode.find_session_dir_by_id")
    mock_meta = mocker.patch("copilot_session_usage._internal.vscode.find_session_metadata_by_id")
    mock_find.return_value = sample_session_dir
    mock_meta.return_value = {"session_id": "abc-123", "title": "My Title"}
    result = runner.invoke(cli, ["id", "abc-123"])
    assert result.exit_code == 0
    assert "My Title" in result.output


def test_id_command_not_found(runner, mocker):
    mock_find = mocker.patch("copilot_session_usage._internal.vscode.find_session_dir_by_id")
    mock_find.return_value = None
    result = runner.invoke(cli, ["id", "missing"])
    assert result.exit_code != 0
    assert "no session logs found" in result.output


# ─── list command ─────────────────────────────────────────────────────────────


def test_list_command(runner, mocker):
    mock_list = mocker.patch("copilot_session_usage._internal.vscode.list_recent_sessions")
    mock_list.return_value = [
        {"session_id": "s1", "title": "Test"},
    ]
    result = runner.invoke(cli, ["list"])
    assert result.exit_code == 0
    assert "s1" in result.output or "Test" in result.output


def test_list_command_json(runner, mocker):
    mock_list = mocker.patch("copilot_session_usage._internal.vscode.list_recent_sessions")
    mock_list.return_value = []
    result = runner.invoke(cli, ["list", "--format", "json"])
    assert result.exit_code == 0
    assert json.loads(result.output) == []


def test_list_command_with_options(runner, mocker):
    mock_list = mocker.patch("copilot_session_usage._internal.vscode.list_recent_sessions")
    mock_list.return_value = []
    result = runner.invoke(
        cli, ["list", "--limit", "5", "--since", "2026-01-01", "--workspace", "/project"]
    )
    assert result.exit_code == 0


# ─── batch command ────────────────────────────────────────────────────────────


def test_batch_command(runner, sample_session_dir, mocker):
    mock_list = mocker.patch("copilot_session_usage._internal.vscode.list_recent_sessions")
    mock_list.return_value = [
        {"session_id": "s1", "title": "Test", "debug_log_dir": str(sample_session_dir)}
    ]
    result = runner.invoke(cli, ["batch", "1"])
    assert result.exit_code == 0
    data = json.loads(result.output)
    assert "summary" in data
    assert "sessions" in data


def test_batch_command_empty(runner, mocker):
    mock_list = mocker.patch("copilot_session_usage._internal.vscode.list_recent_sessions")
    mock_list.return_value = []
    result = runner.invoke(cli, ["batch", "10"])
    assert result.exit_code == 0
    data = json.loads(result.output)
    assert data["summary"]["session_count"] == 0


def test_batch_command_with_options(runner, sample_session_dir, mocker):
    mock_list = mocker.patch("copilot_session_usage._internal.vscode.list_recent_sessions")
    mock_list.return_value = [
        {"session_id": "s1", "title": "Test", "debug_log_dir": str(sample_session_dir)}
    ]
    result = runner.invoke(cli, ["batch", "1", "--since", "2026-01-01", "--workspace", "/project"])
    assert result.exit_code == 0


def test_span_command_emits_compact_report(runner, sample_session_dir, mocker):
    mock_list = mocker.patch("copilot_session_usage._internal.vscode.list_recent_sessions")
    mock_list.return_value = [
        {
            "session_id": "s1",
            "title": "Test",
            "provider": "vscode",
            "debug_log_dir": str(sample_session_dir),
        }
    ]
    result = runner.invoke(
        cli,
        [
            "span",
            "--since",
            "1970-01-01",
            "--until",
            "1970-01-02",
            "--format",
            "json",
        ],
    )
    assert result.exit_code == 0
    payload = json.loads(result.output)
    assert payload["report"] == "span"
    assert payload["period"]["since"] == "1970-01-01"
    assert payload["schema_version"] == 2
    assert payload["total"]["session_count"] == 1
    assert payload["sessions"][0]["provider"] == "vscode"
    assert "skills" not in payload["sessions"][0]


def test_span_command_last_window_and_table(runner, mocker):
    mock_list = mocker.patch("copilot_session_usage._internal.vscode.list_recent_sessions")
    mock_list.return_value = []
    mock_parse = mocker.patch(
        "copilot_session_usage._internal.core.parse_last_window_to_ms", return_value=123
    )
    result = runner.invoke(cli, ["span", "--last", "7d", "--format", "table"])
    assert result.exit_code == 0
    assert "Span report (last 7d)" in result.output
    assert "Per model:" in result.output
    mock_parse.assert_called_once_with("7d")


# ─── resolve_ws_roots error path ──────────────────────────────────────────────


def test_list_command_no_workspace_storage(runner, mocker):
    mock_roots = mocker.patch(
        "copilot_session_usage._internal.vscode.default_workspace_storage_roots"
    )
    mock_roots.return_value = []
    result = runner.invoke(cli, ["--agent", "vscode", "list"])
    assert result.exit_code != 0
    assert "No workspaceStorage directory found" in result.output


# ─── analyze command: new options ─────────────────────────────────────────────


def test_analyze_command_summary(runner, sample_session_dir):
    result = runner.invoke(
        cli, ["analyze", str(sample_session_dir), "--summary", "--format", "table"]
    )
    assert result.exit_code == 0
    assert "Cache ratio" in result.output
    assert "Cost per 1M tokens" not in result.output
    assert "Input tokens" in result.output


def test_analyze_command_query(runner, sample_session_dir):
    result = runner.invoke(
        cli, ["analyze", str(sample_session_dir), "--query", ".total.estimated_usd"]
    )
    assert result.exit_code == 0
    # The value is a small number; just ensure it printed a number.
    assert any(ch.isdigit() for ch in result.output)


def test_analyze_command_query_help(runner):
    result = runner.invoke(cli, ["analyze", "--query-help"])
    assert result.exit_code == 0
    assert "Queryable fields" in result.output
    assert "total.estimated_usd" in result.output


def test_analyze_command_name_filter_aggregate(runner, sample_session_dir, mocker):
    mock_list = mocker.patch("copilot_session_usage._internal.vscode.list_recent_sessions")
    mock_list.return_value = [
        {
            "session_id": "s1",
            "title": "PRD: /path/to/prd",
            "debug_log_dir": str(sample_session_dir),
            "created_ms": 1_000_000,
        }
    ]
    result = runner.invoke(
        cli,
        ["analyze", "--name", r"PRD:.*/path/to/prd", "--aggregate", "--format", "table"],
    )
    assert result.exit_code == 0
    assert "Aggregate across 1 sessions" in result.output


def test_analyze_command_name_filter_summary(runner, sample_session_dir, mocker):
    mock_list = mocker.patch("copilot_session_usage._internal.vscode.list_recent_sessions")
    mock_list.return_value = [
        {
            "session_id": "s1",
            "title": "PRD: /path/to/prd",
            "debug_log_dir": str(sample_session_dir),
            "created_ms": 1_000_000,
        }
    ]
    result = runner.invoke(cli, ["analyze", "--name", r"PRD", "--summary", "--format", "table"])
    assert result.exit_code == 0
    assert "Cache ratio" in result.output


def test_analyze_command_name_and_path_mutually_exclusive(runner, sample_session_dir):
    result = runner.invoke(cli, ["analyze", str(sample_session_dir), "--name", "PRD"])
    assert result.exit_code != 0
    assert "either PATH or --name" in result.output


def test_analyze_command_requires_path_or_name(runner):
    result = runner.invoke(cli, ["analyze"])
    assert result.exit_code != 0
    assert "PATH or --name" in result.output


def test_analyze_command_invalid_name_regex(runner, mocker):
    mock_list = mocker.patch("copilot_session_usage._internal.vscode.list_recent_sessions")
    mock_list.return_value = []
    result = runner.invoke(cli, ["analyze", "--name", "[invalid"])
    assert result.exit_code != 0
    assert "Invalid name regex" in result.output


def test_analyze_command_name_no_matches(runner, mocker):
    mock_list = mocker.patch("copilot_session_usage._internal.vscode.list_recent_sessions")
    mock_list.return_value = [
        {
            "session_id": "s1",
            "title": "Other",
            "debug_log_dir": "/tmp/fake",
            "created_ms": 1_000_000,
        }
    ]
    result = runner.invoke(cli, ["analyze", "--name", "PRD"])
    assert result.exit_code != 0
    assert "no sessions matched" in result.output


def test_analyze_command_since_until(runner, sample_session_dir, mocker):
    mock_list = mocker.patch("copilot_session_usage._internal.vscode.list_recent_sessions")
    mock_list.return_value = [
        {
            "session_id": "s1",
            "title": "PRD",
            "debug_log_dir": str(sample_session_dir),
            "created_ms": 1_782_864_000_000,
        }
    ]
    result = runner.invoke(
        cli,
        [
            "analyze",
            "--name",
            "PRD",
            "--since",
            "2026-06-01T00:00:00Z",
            "--until",
            "2026-08-01T00:00:00+00:00",
        ],
    )
    assert result.exit_code == 0


# ─── list command: new options ────────────────────────────────────────────────


def test_list_command_dir_with_costs(runner, sample_session_dir, tmp_path):
    debug_dir = tmp_path / "debug-logs"
    debug_dir.mkdir()
    session_dir = debug_dir / sample_session_dir.name
    session_dir.mkdir()
    (session_dir / "main.jsonl").write_text(
        (sample_session_dir / "main.jsonl").read_text(), encoding="utf-8"
    )
    result = runner.invoke(cli, ["list", "--dir", str(debug_dir), "--format", "table"])
    assert result.exit_code == 0
    assert sample_session_dir.name in result.output
    assert "Input" in result.output
    assert "Cost" in result.output


def test_list_command_dir_not_found(runner):
    result = runner.invoke(cli, ["list", "--dir", "/nonexistent/dir"])
    assert result.exit_code != 0
    assert "directory not found" in result.output


def test_list_command_costs_from_workspace(runner, sample_session_dir, mocker):
    mock_list = mocker.patch("copilot_session_usage._internal.vscode.list_recent_sessions")
    mock_list.return_value = [
        {"session_id": "s1", "title": "Test", "debug_log_dir": str(sample_session_dir)}
    ]
    result = runner.invoke(cli, ["list", "--costs", "--format", "table"])
    assert result.exit_code == 0
    assert "Input" in result.output
    assert "Cost" in result.output


def test_list_command_name_filter(runner, mocker):
    mock_list = mocker.patch("copilot_session_usage._internal.vscode.list_recent_sessions")
    mock_list.return_value = [
        {"session_id": "s1", "title": "PRD design", "debug_log_dir": "/tmp/fake"},
        {"session_id": "s2", "title": "Other", "debug_log_dir": "/tmp/fake2"},
    ]
    result = runner.invoke(cli, ["list", "--name", r"PRD"])
    assert result.exit_code == 0
    assert "PRD design" in result.output
    assert "Other" not in result.output


def test_list_command_until(runner, mocker):
    mock_list = mocker.patch("copilot_session_usage._internal.vscode.list_recent_sessions")
    mock_list.return_value = [
        {
            "session_id": "old",
            "title": "Old",
            "debug_log_dir": "/tmp/fake",
            "created_ms": 1_000_000,
        },
        {
            "session_id": "new",
            "title": "New",
            "debug_log_dir": "/tmp/fake2",
            "created_ms": 2_000_000_000_000,
        },
    ]
    mocker.patch(
        "copilot_session_usage._internal.core.session_has_calls_in_window", return_value=True
    )
    result = runner.invoke(cli, ["list", "--until", "2026-07-01T00:00:00Z"])
    assert result.exit_code == 0
    assert "Old" in result.output
    assert "New" not in result.output


# ─── batch command: new options ───────────────────────────────────────────────


def test_batch_command_name_filter(runner, sample_session_dir, mocker):
    mock_list = mocker.patch("copilot_session_usage._internal.vscode.list_recent_sessions")
    mock_list.return_value = [
        {"session_id": "s1", "title": "PRD", "debug_log_dir": str(sample_session_dir)},
        {"session_id": "s2", "title": "Other", "debug_log_dir": str(sample_session_dir)},
    ]
    result = runner.invoke(cli, ["batch", "10", "--name", r"PRD"])
    assert result.exit_code == 0
    data = json.loads(result.output)
    assert data["summary"]["session_count"] == 1


def test_batch_command_until(runner, sample_session_dir, mocker):
    mock_list = mocker.patch("copilot_session_usage._internal.vscode.list_recent_sessions")
    mock_list.return_value = [
        {
            "session_id": "s1",
            "title": "Old",
            "debug_log_dir": str(sample_session_dir),
            "created_ms": 1_000_000,
        },
        {
            "session_id": "s2",
            "title": "New",
            "debug_log_dir": str(sample_session_dir),
            "created_ms": 2_000_000_000_000,
        },
    ]
    result = runner.invoke(cli, ["batch", "10", "--until", "2026-07-01T00:00:00Z"])
    assert result.exit_code == 0
    data = json.loads(result.output)
    assert data["summary"]["session_count"] == 1


# ─── Skill-aware options ──────────────────────────────────────────────────────


def test_id_command_skill_breakdown(runner, sample_session_dir, mocker):
    mock_find = mocker.patch("copilot_session_usage._internal.vscode.find_session_dir_by_id")
    mock_meta = mocker.patch("copilot_session_usage._internal.vscode.find_session_metadata_by_id")
    mock_find.return_value = sample_session_dir
    mock_meta.return_value = {"session_id": "abc-123", "title": "My Title"}
    result = runner.invoke(cli, ["id", "abc-123", "--skill-breakdown", "--format", "table"])
    assert result.exit_code == 0
    assert "Per-Skill Breakdown" in result.output


def test_id_command_tool_breakdown(runner, sample_session_dir, mocker):
    mock_find = mocker.patch("copilot_session_usage._internal.vscode.find_session_dir_by_id")
    mock_meta = mocker.patch("copilot_session_usage._internal.vscode.find_session_metadata_by_id")
    mock_find.return_value = sample_session_dir
    mock_meta.return_value = {"session_id": "abc-123", "title": "My Title"}
    result = runner.invoke(cli, ["id", "abc-123", "--tool-breakdown", "--format", "table"])
    assert result.exit_code == 0
    assert "Tool Breakdown" in result.output


def test_id_command_skill_filter(runner, sample_session_dir, mocker):
    mock_find = mocker.patch("copilot_session_usage._internal.vscode.find_session_dir_by_id")
    mock_meta = mocker.patch("copilot_session_usage._internal.vscode.find_session_metadata_by_id")
    mock_find.return_value = sample_session_dir
    mock_meta.return_value = {"session_id": "abc-123", "title": "My Title"}
    result = runner.invoke(
        cli, ["id", "abc-123", "--skill", "/my-skill", "--format", "json", "--detail", "minimal"]
    )
    assert result.exit_code == 0
    data = json.loads(result.output)
    assert data["skill"] == "/my-skill"


def test_id_command_minimal_alias(runner, sample_session_dir, mocker):
    mock_find = mocker.patch("copilot_session_usage._internal.vscode.find_session_dir_by_id")
    mock_meta = mocker.patch("copilot_session_usage._internal.vscode.find_session_metadata_by_id")
    mock_find.return_value = sample_session_dir
    mock_meta.return_value = {"session_id": "abc-123", "title": "My Title"}

    result = runner.invoke(cli, ["id", "abc-123", "--format", "json", "--minimal"])

    assert result.exit_code == 0
    data = json.loads(result.output)
    assert data["session_id"] == "sess-abc"
    assert "model_breakdown" not in data
    assert "skills" not in data


def test_id_command_skill_minimal_alias(runner, sample_session_dir, mocker):
    mock_find = mocker.patch("copilot_session_usage._internal.vscode.find_session_dir_by_id")
    mock_meta = mocker.patch("copilot_session_usage._internal.vscode.find_session_metadata_by_id")
    mock_find.return_value = sample_session_dir
    mock_meta.return_value = {"session_id": "abc-123", "title": "My Title"}

    result = runner.invoke(
        cli,
        [
            "id",
            "abc-123",
            "--skill",
            "/my-skill",
            "--format",
            "json",
            "--minimal",
        ],
    )

    assert result.exit_code == 0
    data = json.loads(result.output)
    assert data["skill"] == "/my-skill"
    assert "model_breakdown" not in data


def test_analyze_command_title_filter(runner, sample_session_dir, mocker):
    mock_list = mocker.patch("copilot_session_usage._internal.vscode.list_recent_sessions")
    mock_list.return_value = [
        {
            "session_id": "s1",
            "title": "get-session-costs review",
            "debug_log_dir": str(sample_session_dir),
            "created_ms": 1_000_000,
        }
    ]
    result = runner.invoke(
        cli, ["analyze", "--title", "get-session-costs", "--latest", "--format", "table"]
    )
    assert result.exit_code == 0
    assert "get-session-costs review" in result.output


def test_list_command_title_filter(runner, mocker):
    mock_list = mocker.patch("copilot_session_usage._internal.vscode.list_recent_sessions")
    mock_list.return_value = [
        {"session_id": "s1", "title": "get-session-costs review"},
        {"session_id": "s2", "title": "Other"},
    ]
    result = runner.invoke(cli, ["list", "--title", "get-session-costs"])
    assert result.exit_code == 0
    assert "get-session-costs review" in result.output
    assert "Other" not in result.output


def test_skills_command(runner, sample_session_dir, mocker):
    mock_list = mocker.patch("copilot_session_usage._internal.vscode.list_recent_sessions")
    mock_list.return_value = [
        {"session_id": "s1", "title": "Test", "debug_log_dir": str(sample_session_dir)}
    ]
    result = runner.invoke(cli, ["skills", "--format", "table"])
    assert result.exit_code == 0
    assert "Skills across" in result.output


def test_skills_command_title_filter(runner, sample_session_dir, mocker):
    mock_list = mocker.patch("copilot_session_usage._internal.vscode.list_recent_sessions")
    mock_list.return_value = [
        {"session_id": "s1", "title": "Matching", "debug_log_dir": str(sample_session_dir)},
        {"session_id": "s2", "title": "Other", "debug_log_dir": str(sample_session_dir)},
    ]

    result = runner.invoke(cli, ["skills", "--title", "matching", "--format", "table"])

    assert result.exit_code == 0
    assert "Skills across 1 sessions" in result.output


# ─── amend-commit command ─────────────────────────────────────────────────────


def test_amend_commit_dry_run(runner, sample_session_dir, tmp_path, mocker):
    import subprocess

    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init"], cwd=str(repo), check=True, capture_output=True)
    subprocess.run(
        ["git", "config", "user.email", "t@t.com"], cwd=str(repo), check=True, capture_output=True
    )
    subprocess.run(
        ["git", "config", "user.name", "T"], cwd=str(repo), check=True, capture_output=True
    )
    (repo / "f.txt").write_text("x", encoding="utf-8")
    subprocess.run(["git", "add", "f.txt"], cwd=str(repo), check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=str(repo), check=True, capture_output=True)

    mock_find = mocker.patch("copilot_session_usage._internal.vscode.find_session_dir_by_id")
    mock_git_amend = mocker.patch("copilot_session_usage._internal.git.amend_commit_with_trailers")
    mock_find.return_value = sample_session_dir
    result = runner.invoke(
        cli, ["amend-commit", "--session-id", "abc-123", "--dry-run", "--repo", str(repo)]
    )
    assert result.exit_code == 0
    assert "Trailers that would be injected" in result.output
    assert "Copilot-Session-Usage-Acc:" in result.output
    mock_git_amend.assert_not_called()


@pytest.mark.parametrize("dry_run", [True, False])
@pytest.mark.parametrize(
    ("session_type", "session_name"),
    [
        (None, None),
        ("MyFrameWork", None),
        (None, "PRD/auth change"),
        ("MyFrameWork", "PRD/auth change"),
    ],
)
def test_amend_commit_client_metadata(
    runner, sample_session_dir, mocker, dry_run, session_type, session_name
):
    mocker.patch("copilot_session_usage._internal.git.is_git_repository", return_value=True)
    mock_find = mocker.patch(
        "copilot_session_usage._internal.vscode.find_session_dir_by_id",
        return_value=sample_session_dir,
    )
    mock_amend = mocker.patch("copilot_session_usage._internal.git.amend_commit_with_trailers")
    args = ["amend-commit", "--session-id", "abc-123", "--session-id", "def-456"]
    if dry_run:
        args.append("--dry-run")
    if session_type is not None:
        args.extend(["--session-type", session_type])
    if session_name is not None:
        args.extend(["--session-name", session_name])

    result = runner.invoke(cli, args)

    assert result.exit_code == 0
    assert [call.args[0] for call in mock_find.call_args_list] == ["abc-123", "def-456"]
    for key, value in [("Session-Type", session_type), ("Session-Name", session_name)]:
        prefix = f"Copilot-Session-Usage-{key}:"
        if value is None:
            assert prefix not in result.output
        else:
            assert result.output.splitlines().count(f"{prefix} {value}") == 1
    assert "Copilot-Session-Usage-Acc:" in result.output
    assert "Copilot-Session-Usage-AIC:" in result.output
    if dry_run:
        mock_amend.assert_not_called()
    else:
        mock_amend.assert_called_once()
        for trailer in mock_amend.call_args.args[0]:
            assert trailer in result.output.splitlines()


def test_amend_commit_no_session_id(runner):
    result = runner.invoke(cli, ["amend-commit"])
    assert result.exit_code != 0
    assert "No session ID provided" in result.output


def test_amend_commit_not_git_repo(runner, sample_session_dir, mocker, tmp_path):
    mock_find = mocker.patch("copilot_session_usage._internal.vscode.find_session_dir_by_id")
    mock_find.return_value = sample_session_dir
    not_a_repo = tmp_path / "not-a-repo"
    not_a_repo.mkdir()
    result = runner.invoke(
        cli, ["amend-commit", "--session-id", "abc-123", "--repo", str(not_a_repo)]
    )
    assert result.exit_code != 0
    assert "not a git repository" in result.output


def test_amend_commit_session_not_found(runner, mocker):
    mock_find = mocker.patch("copilot_session_usage._internal.vscode.find_session_dir_by_id")
    mock_find.return_value = None
    result = runner.invoke(cli, ["amend-commit", "--session-id", "missing-id"])
    assert result.exit_code != 0
    assert "no debug logs found" in result.output


def test_amend_commit_multiple_session_ids(runner, sample_session_dir, tmp_path, mocker):
    import subprocess

    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init"], cwd=str(repo), check=True, capture_output=True)
    subprocess.run(
        ["git", "config", "user.email", "t@t.com"], cwd=str(repo), check=True, capture_output=True
    )
    subprocess.run(
        ["git", "config", "user.name", "T"], cwd=str(repo), check=True, capture_output=True
    )
    (repo / "f.txt").write_text("x", encoding="utf-8")
    subprocess.run(["git", "add", "f.txt"], cwd=str(repo), check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=str(repo), check=True, capture_output=True)

    mock_find = mocker.patch("copilot_session_usage._internal.vscode.find_session_dir_by_id")
    mock_git_amend = mocker.patch("copilot_session_usage._internal.git.amend_commit_with_trailers")
    mock_find.return_value = sample_session_dir
    result = runner.invoke(
        cli,
        [
            "amend-commit",
            "--session-id",
            "abc-123",
            "--session-id",
            "def-456",
            "--dry-run",
            "--repo",
            str(repo),
        ],
    )
    assert result.exit_code == 0
    assert "Copilot-Session-Usage-Acc:" in result.output
    assert "Copilot-Session-Usage-AIC:" in result.output
    assert "Copilot-Session-Usage-Session-ID:" not in result.output
    mock_git_amend.assert_not_called()


def test_amend_commit_with_session_id_trailers(runner, sample_session_dir, tmp_path, mocker):
    import subprocess

    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init"], cwd=str(repo), check=True, capture_output=True)
    subprocess.run(
        ["git", "config", "user.email", "t@t.com"], cwd=str(repo), check=True, capture_output=True
    )
    subprocess.run(
        ["git", "config", "user.name", "T"], cwd=str(repo), check=True, capture_output=True
    )
    (repo / "f.txt").write_text("x", encoding="utf-8")
    subprocess.run(["git", "add", "f.txt"], cwd=str(repo), check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=str(repo), check=True, capture_output=True)

    mock_find = mocker.patch("copilot_session_usage._internal.vscode.find_session_dir_by_id")
    mock_git_amend = mocker.patch("copilot_session_usage._internal.git.amend_commit_with_trailers")
    mock_find.return_value = sample_session_dir
    result = runner.invoke(
        cli,
        [
            "amend-commit",
            "--session-id",
            "abc-123",
            "--session-id",
            "def-456",
            "--with-session-id",
            "--dry-run",
            "--repo",
            str(repo),
        ],
    )
    assert result.exit_code == 0
    assert "Copilot-Session-Usage-Session-ID: abc-123" in result.output
    assert "Copilot-Session-Usage-Session-ID: def-456" in result.output
    assert "Copilot-Session-Usage-Acc:" in result.output
    mock_git_amend.assert_not_called()


# ─── --agent cli / --agent all ────────────────────────────────────────────────


CLI_SESSION_ID = "11111111-1111-1111-1111-111111111111"


@pytest.fixture
def cli_root(tmp_path, write_cli_session):
    """A Copilot CLI session-state root with one discoverable session."""
    root = tmp_path / "cli-session-state"
    root.mkdir()
    write_cli_session(root, CLI_SESSION_ID)
    return root


def test_agent_cli_analyze_by_path(runner, cli_root):
    session_dir = cli_root / CLI_SESSION_ID
    result = runner.invoke(cli, ["--agent", "cli", "analyze", str(session_dir), "--format", "json"])
    assert result.exit_code == 0
    payload = json.loads(result.output)
    assert payload["provider"] == "cli"
    assert payload["total"]["llm_calls"] == 1


def test_agent_cli_analyze_events_file_directly(runner, cli_root):
    events_path = cli_root / CLI_SESSION_ID / "events.jsonl"
    result = runner.invoke(cli, ["--agent", "cli", "analyze", str(events_path), "--format", "json"])
    assert result.exit_code == 0
    payload = json.loads(result.output)
    assert payload["session_id"] == CLI_SESSION_ID


def test_agent_cli_analyze_invalid_path_reports_diagnostic(runner, tmp_path):
    empty_dir = tmp_path / "not-a-session"
    empty_dir.mkdir()
    result = runner.invoke(cli, ["--agent", "cli", "analyze", str(empty_dir)])
    assert result.exit_code != 0
    assert "missing events.jsonl" in result.output


def test_agent_all_analyze_by_path_autodetects(runner, cli_root, sample_session_dir):
    session_dir = cli_root / CLI_SESSION_ID
    cli_result = runner.invoke(
        cli, ["--agent", "all", "analyze", str(session_dir), "--format", "json"]
    )
    assert cli_result.exit_code == 0
    assert json.loads(cli_result.output)["provider"] == "cli"

    vs_result = runner.invoke(
        cli, ["--agent", "all", "analyze", str(sample_session_dir), "--format", "json"]
    )
    assert vs_result.exit_code == 0
    assert json.loads(vs_result.output)["total"]["llm_calls"] >= 1


def test_agent_cli_id_command(runner, cli_root):
    result = runner.invoke(
        cli, ["--agent", "cli", "--session-root", str(cli_root), "id", CLI_SESSION_ID]
    )
    assert result.exit_code == 0
    payload = json.loads(result.output)
    assert payload["provider"] == "cli"


def test_agent_cli_id_command_not_found(runner, cli_root):
    result = runner.invoke(
        cli, ["--agent", "cli", "--session-root", str(cli_root), "id", "missing-id"]
    )
    assert result.exit_code != 0
    assert "no session logs found" in result.output


def test_agent_cli_latest_command(runner, cli_root):
    result = runner.invoke(
        cli, ["--agent", "cli", "--session-root", str(cli_root), "latest", "--format", "json"]
    )
    assert result.exit_code == 0
    payload = json.loads(result.output)
    assert payload["session_id"] == CLI_SESSION_ID
    assert payload["provider"] == "cli"


def test_agent_cli_find_command(runner, cli_root):
    result = runner.invoke(
        cli,
        [
            "--agent",
            "cli",
            "--session-root",
            str(cli_root),
            "find",
            "Test CLI Session",
            "--format",
            "json",
        ],
    )
    assert result.exit_code == 0
    payload = json.loads(result.output)
    assert payload["session_id"] == CLI_SESSION_ID


def test_agent_cli_list_command(runner, cli_root):
    result = runner.invoke(
        cli, ["--agent", "cli", "--session-root", str(cli_root), "list", "--format", "json"]
    )
    assert result.exit_code == 0
    payload = json.loads(result.output)
    assert len(payload) == 1
    assert payload[0]["provider"] == "cli"


def test_agent_cli_list_with_costs(runner, cli_root):
    result = runner.invoke(
        cli,
        ["--agent", "cli", "--session-root", str(cli_root), "list", "--costs", "--format", "json"],
    )
    assert result.exit_code == 0
    payload = json.loads(result.output)
    assert payload[0]["total"]["llm_calls"] == 1


def test_agent_cli_list_dir_uses_cli_session_layout(runner, cli_root):
    """`--agent cli list --dir PATH` scans PATH as a CLI session-state root, not VS Code logs."""
    result = runner.invoke(
        cli,
        ["--agent", "cli", "list", "--dir", str(cli_root), "--format", "json"],
    )
    assert result.exit_code == 0
    payload = json.loads(result.output)
    assert len(payload) == 1
    assert payload[0]["session_id"] == CLI_SESSION_ID
    assert payload[0]["provider"] == "cli"


def test_agent_cli_list_dir_with_costs_analyzes_cli_sessions(runner, cli_root):
    """`--agent cli list --dir` (implied --costs) analyzes via the CLI provider, not VS Code."""
    result = runner.invoke(
        cli,
        ["--agent", "cli", "list", "--dir", str(cli_root), "--format", "json"],
    )
    assert result.exit_code == 0
    payload = json.loads(result.output)
    assert payload[0]["provider"] == "cli"
    assert payload[0]["total"]["llm_calls"] == 1


def test_agent_all_list_dir_autodetects(runner, cli_root):
    """`--dir` with `--agent all` auto-detects Copilot CLI session-state layout."""
    result = runner.invoke(
        cli,
        ["--agent", "all", "list", "--dir", str(cli_root), "--format", "json"],
    )
    assert result.exit_code == 0
    payload = json.loads(result.output)
    assert len(payload) == 1
    assert payload[0]["session_id"] == CLI_SESSION_ID
    assert payload[0]["provider"] == "cli"


def test_agent_cli_batch_command(runner, cli_root):
    result = runner.invoke(
        cli, ["--agent", "cli", "--session-root", str(cli_root), "batch", "5", "--format", "json"]
    )
    assert result.exit_code == 0
    payload = json.loads(result.output)
    assert payload["summary"]["session_count"] == 1
    assert payload["sessions"][0]["provider"] == "cli"


def test_agent_cli_skills_command(runner, cli_root):
    result = runner.invoke(
        cli, ["--agent", "cli", "--session-root", str(cli_root), "skills", "--format", "json"]
    )
    assert result.exit_code == 0
    # CLI-provider skill invocations have no per-skill cost breakdown evidence yet.
    payload = json.loads(result.output)
    assert payload["session_count"] == 1


def test_agent_all_list_merges_providers(runner, cli_root, tmp_path, mocker):
    vscode_root = tmp_path / "vscode-storage"
    vscode_root.mkdir()
    mocker.patch(
        "copilot_session_usage._internal.vscode.default_workspace_storage_roots",
        return_value=[vscode_root],
    )
    result = runner.invoke(
        cli,
        ["--agent", "all", "--session-root", str(cli_root), "list", "--format", "json"],
    )
    assert result.exit_code == 0
    payload = json.loads(result.output)
    assert any(s["provider"] == "cli" for s in payload)


def test_agent_all_ignores_missing_provider_root(runner, cli_root, mocker):
    mocker.patch(
        "copilot_session_usage._internal.vscode.default_workspace_storage_roots",
        return_value=[],
    )
    result = runner.invoke(
        cli,
        ["--agent", "all", "--session-root", str(cli_root), "list", "--format", "json"],
    )

    assert result.exit_code == 0
    payload = json.loads(result.output)
    assert len(payload) == 1
    assert payload[0]["provider"] == "cli"


def test_agent_all_ignores_missing_explicit_provider_root(runner, cli_root, tmp_path):
    missing_workspace_root = tmp_path / "missing-workspace-storage"
    result = runner.invoke(
        cli,
        [
            "--agent",
            "all",
            "--workspace-storage",
            str(missing_workspace_root),
            "--session-root",
            str(cli_root),
            "list",
            "--format",
            "json",
        ],
    )

    assert result.exit_code == 0
    payload = json.loads(result.output)
    assert len(payload) == 1
    assert payload[0]["provider"] == "cli"


def test_agent_all_ignores_all_missing_provider_roots(runner, mocker):
    mocker.patch(
        "copilot_session_usage._internal.vscode.default_workspace_storage_roots",
        return_value=[],
    )
    mocker.patch(
        "copilot_session_usage._internal.copilot_cli.default_session_state_roots",
        return_value=[],
    )
    result = runner.invoke(cli, ["--agent", "all", "list", "--format", "json"])

    assert result.exit_code == 0
    assert json.loads(result.output) == []


def test_session_root_override_missing_path_errors(runner, tmp_path):
    missing = tmp_path / "missing-root"
    result = runner.invoke(cli, ["--agent", "cli", "--session-root", str(missing), "list"])
    assert result.exit_code != 0
    assert "not found" in result.output


def test_agent_cli_table_output_shows_provider_and_diagnostics(runner, tmp_path, write_cli_session):
    events = [
        {
            "type": "session.start",
            "data": {
                "sessionId": CLI_SESSION_ID,
                "version": 1,
                "startTime": "2026-01-01T00:00:00.000Z",
                "selectedModel": "gpt-5.6-luna",
                "context": {"cwd": "/proj"},
            },
            "id": "e1",
            "timestamp": "2026-01-01T00:00:00.000Z",
            "parentId": None,
        },
    ]
    root = tmp_path / "cli-session-state"
    root.mkdir()
    write_cli_session(root, CLI_SESSION_ID, events=events, workspace={})
    result = runner.invoke(
        cli,
        ["--agent", "cli", "--session-root", str(root), "id", CLI_SESSION_ID, "--format", "table"],
    )
    assert result.exit_code == 0
    assert "Provider:  cli" in result.output
    assert "Diagnostics:" in result.output


# ─── local-only pricing default for cli/all ──────────────────────────────────


def test_agent_cli_analyze_is_local_only_by_default(runner, cli_root, mocker):
    """`--agent cli` never attempts a network pricing refresh unless asked."""
    load_pricing = mocker.patch(
        "copilot_session_usage.cli.core.load_pricing", return_value={"models": {}}
    )
    result = runner.invoke(
        cli,
        ["--agent", "cli", "--session-root", str(cli_root), "id", CLI_SESSION_ID],
    )
    assert result.exit_code == 0
    load_pricing.assert_called_once_with(auto_refresh=False)


def test_agent_all_list_is_local_only_by_default(runner, cli_root, tmp_path, mocker):
    """`--agent all` also defaults to no network pricing refresh."""
    vscode_root = tmp_path / "vscode-storage"
    vscode_root.mkdir()
    mocker.patch(
        "copilot_session_usage._internal.vscode.default_workspace_storage_roots",
        return_value=[vscode_root],
    )
    load_pricing = mocker.patch(
        "copilot_session_usage.cli.core.load_pricing", return_value={"models": {}}
    )
    result = runner.invoke(
        cli,
        ["--agent", "all", "--session-root", str(cli_root), "list", "--costs"],
    )
    assert result.exit_code == 0
    load_pricing.assert_called_once_with(auto_refresh=False)


def test_agent_vscode_analyze_defaults_to_offline_pricing(runner, sample_session_dir, mocker):
    """Analysis is offline by default for every provider, vscode included."""
    load_pricing = mocker.patch(
        "copilot_session_usage.cli.core.load_pricing", return_value={"models": {}}
    )
    result = runner.invoke(cli, ["analyze", str(sample_session_dir)])
    assert result.exit_code == 0
    load_pricing.assert_called_once_with(auto_refresh=False)


# ─── calls command ────────────────────────────────────────────────────────────


def _write_vscode_session(root, name, stamps):
    d = root / name
    d.mkdir()
    lines = [
        json.dumps(
            {
                "ts": ts,
                "type": "llm_request",
                "attrs": {
                    "model": "claude-sonnet-4.6",
                    "inputTokens": 100 + i,
                    "outputTokens": 10,
                    "cachedTokens": 40,
                },
            }
        )
        for i, ts in enumerate(stamps)
    ]
    (d / "main.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return {"session_id": name, "title": name, "provider": "vscode", "debug_log_dir": str(d)}


@pytest.fixture
def two_sessions(tmp_path, mocker):
    sessions = [
        _write_vscode_session(tmp_path, "sess-b", [3_000_000, 1_000_000]),
        _write_vscode_session(tmp_path, "sess-a", [1_000_000, 2_000_000]),
    ]
    mocker.patch(
        "copilot_session_usage._internal.vscode.default_workspace_storage_roots",
        return_value=[tmp_path],
    )
    mocker.patch(
        "copilot_session_usage._internal.vscode.list_recent_sessions", return_value=sessions
    )
    return sessions


def test_calls_command_emits_sorted_jsonl(runner, two_sessions):
    result = runner.invoke(cli, ["calls"])
    assert result.exit_code == 0
    lines = result.output.splitlines()
    rows = [json.loads(line) for line in lines]
    assert len(rows) == 4
    assert [(r["ts_ms"], r["session_id"]) for r in rows] == [
        (1_000_000, "sess-a"),
        (1_000_000, "sess-b"),
        (2_000_000, "sess-a"),
        (3_000_000, "sess-b"),
    ]
    assert all(line == json.dumps(json.loads(line), sort_keys=True) for line in lines)
    assert result.output == runner.invoke(cli, ["calls"]).output
    first = rows[0]
    assert set(first) == {
        "session_id",
        "provider",
        "ts_ms",
        "ts",
        "model",
        "input_tokens",
        "cached_tokens",
        "cache_write_tokens",
        "cache_write_1h_tokens",
        "uncached_input_tokens",
        "output_tokens",
        "llm_calls",
        "nano_aiu",
        "estimated_usd",
        "cost_source",
        "auto",
        "external_billing",
        "agent",
        "agent_id",
        "initiator",
        "kind",
        "skill",
    }
    assert first["provider"] == "vscode"
    assert first["cost_source"] == "estimated"
    assert first["uncached_input_tokens"] == first["input_tokens"] - first["cached_tokens"]


def test_calls_command_since_until_window(runner, two_sessions):
    result = runner.invoke(
        cli, ["calls", "--since", "1970-01-01T00:20:00Z", "--until", "1970-01-01T00:40:00Z"]
    )
    assert result.exit_code == 0
    rows = [json.loads(line) for line in result.output.splitlines()]
    assert [(r["session_id"], r["ts_ms"]) for r in rows] == [("sess-a", 2_000_000)]


def test_calls_command_last_window_excludes_old_calls(runner, two_sessions):
    result = runner.invoke(cli, ["calls", "--last", "1h"])
    assert result.exit_code == 0
    assert result.output == ""


def test_calls_command_invalid_last_is_error(runner, two_sessions):
    result = runner.invoke(cli, ["calls", "--last", "bogus"])
    assert result.exit_code != 0
    assert "invalid --last" in result.output


def test_calls_command_output_file(runner, two_sessions, tmp_path):
    out = tmp_path / "calls.jsonl"
    result = runner.invoke(cli, ["calls", "--output", str(out)])
    assert result.exit_code == 0
    assert result.output == ""
    assert len(out.read_text(encoding="utf-8").splitlines()) == 4


def test_calls_command_title_and_name_filters(runner, two_sessions):
    by_title = runner.invoke(cli, ["calls", "--title", "SESS-A"])
    assert {json.loads(x)["session_id"] for x in by_title.output.splitlines()} == {"sess-a"}
    by_name = runner.invoke(cli, ["calls", "--name", "^sess-b$"])
    assert {json.loads(x)["session_id"] for x in by_name.output.splitlines()} == {"sess-b"}
    bad = runner.invoke(cli, ["calls", "--name", "("])
    assert bad.exit_code != 0


def test_calls_command_agent_cli(runner, write_cli_session, tmp_path, mocker):
    cli_root = tmp_path / "cli-root"
    cli_root.mkdir()
    write_cli_session(cli_root, "11111111-1111-1111-1111-111111111111")
    mocker.patch(
        "copilot_session_usage._internal.copilot_cli.default_session_state_roots",
        return_value=[cli_root],
    )
    result = runner.invoke(cli, ["--agent", "cli", "calls"])
    assert result.exit_code == 0
    rows = [json.loads(line) for line in result.output.splitlines()]
    assert rows
    assert {r["provider"] for r in rows} == {"cli"}
    assert {r["cost_source"] for r in rows} == {"billed"}


def test_span_command_total_reconciles_with_model_rows(runner, two_sessions):
    result = runner.invoke(cli, ["span", "--since", "1970-01-01", "--format", "json"])
    assert result.exit_code == 0
    payload = json.loads(result.output)
    assert payload["schema_version"] == 2
    assert payload["total"]["llm_calls"] == 4
    assert payload["total"]["input_tokens"] == 100 + 101 + 100 + 101
    assert payload["total"]["cached_tokens"] == 160
    assert payload["total"]["cache_ratio"] == pytest.approx(160 / 402, abs=1e-3)
    assert payload["total"]["cost_source"] == "estimated"
    assert sum(m["estimated_usd"] for m in payload["models"]) == pytest.approx(
        payload["total"]["estimated_usd"], abs=1e-9
    )
    assert payload["reconciliation"]["calls_without_billing"] == 4
    assert payload["reconciliation"]["billed_usd"] == 0.0


def test_span_command_window_drops_session_with_no_in_window_calls(runner, two_sessions):
    result = runner.invoke(cli, ["span", "--since", "1970-01-01T00:41:00Z", "--format", "json"])
    payload = json.loads(result.output)
    assert [s["session_id"] for s in payload["sessions"]] == ["sess-b"]
    assert payload["total"]["llm_calls"] == 1
    assert payload["total"]["session_count"] == 1


def test_batch_command_schema_version_and_summary(runner, two_sessions):
    result = runner.invoke(cli, ["batch", "5", "--format", "json"])
    assert result.exit_code == 0
    payload = json.loads(result.output)
    assert payload["schema_version"] == 2
    assert payload["summary"]["session_count"] == 2
    assert payload["summary"]["llm_calls"] == 4
    assert "total_tokens" not in payload["summary"]


def test_batch_without_count_is_unbounded(runner, mocker):
    mock_list = mocker.patch("copilot_session_usage._internal.vscode.list_recent_sessions")
    mock_list.return_value = []
    result = runner.invoke(cli, ["batch", "--since", "01/12/2026"])
    assert result.exit_code == 0
    assert mock_list.call_args.kwargs["limit"] > 10**6


def test_since_invalid_date_is_rejected(runner):
    result = runner.invoke(cli, ["batch", "--since", "not-a-date"])
    assert result.exit_code != 0
    assert "--since" in result.output


def test_since_day_first_slash_format():
    from copilot_session_usage.cli import _parse_date_option

    assert _parse_date_option("01/12/2026", "--since") == _parse_date_option(
        "2026-12-01", "--since"
    )


def test_default_agent_is_all_and_merges_providers(runner, cli_root, tmp_path, mocker):
    mocker.patch(
        "copilot_session_usage._internal.vscode.default_workspace_storage_roots",
        return_value=[tmp_path],
    )
    mocker.patch(
        "copilot_session_usage._internal.copilot_cli.default_session_state_roots",
        return_value=[cli_root],
    )
    result = runner.invoke(cli, ["list", "--format", "json"])
    assert result.exit_code == 0
    payload = json.loads(result.output)
    assert any(s["session_id"] == CLI_SESSION_ID and s["provider"] == "cli" for s in payload)


def test_batch_and_list_filter_before_limit(runner, tmp_path, mocker):
    newer = _write_vscode_session(tmp_path, "sess-newer", [3_000_000])
    older = _write_vscode_session(tmp_path, "sess-older", [1_000_000])
    all_sessions = [newer, older]
    mocker.patch(
        "copilot_session_usage._internal.vscode.default_workspace_storage_roots",
        return_value=[tmp_path],
    )
    mocker.patch(
        "copilot_session_usage._internal.copilot_cli.default_session_state_roots",
        return_value=[],
    )
    mocker.patch(
        "copilot_session_usage._internal.vscode.list_recent_sessions",
        side_effect=lambda *a, limit=20, **kw: all_sessions[:limit],
    )

    # Filtering by --title or --until with limit=1 must still return sess-older.
    res_batch = runner.invoke(cli, ["batch", "1", "--title", "sess-older", "--format", "json"])
    assert res_batch.exit_code == 0
    assert [s["session_id"] for s in json.loads(res_batch.output)["sessions"]] == ["sess-older"]

    res_until = runner.invoke(
        cli, ["batch", "1", "--until", "1970-01-01T00:25:00Z", "--format", "json"]
    )
    assert res_until.exit_code == 0
    assert [s["session_id"] for s in json.loads(res_until.output)["sessions"]] == ["sess-older"]

    res_list = runner.invoke(
        cli, ["list", "--limit", "1", "--title", "sess-older", "--format", "json"]
    )
    assert res_list.exit_code == 0
    assert [s["session_id"] for s in json.loads(res_list.output)] == ["sess-older"]


def test_batch_rejects_zero_count(runner):
    result = runner.invoke(cli, ["batch", "0"])
    assert result.exit_code != 0


def test_analyze_path_honors_since_until(runner, sample_session_dir):
    # sample_session_dir events are in 1970; a 2099 --since window must yield 0 calls.
    result = runner.invoke(
        cli,
        ["analyze", str(sample_session_dir), "--since", "2099-01-01", "--format", "json"],
    )
    assert result.exit_code == 0
    assert json.loads(result.output)["total"]["llm_calls"] == 0


def test_last_accepts_months_and_rejects_conflict_with_since(runner, two_sessions):
    ok = runner.invoke(cli, ["span", "--last", "1month", "--format", "json"])
    assert ok.exit_code == 0

    conflict = runner.invoke(cli, ["span", "--last", "7d", "--since", "1month"])
    assert conflict.exit_code != 0
    assert "not both" in conflict.output


def test_amend_commit_supports_cli_session(runner, cli_root, tmp_path, mocker):
    mocker.patch("copilot_session_usage._internal.git.is_git_repository", return_value=True)
    result = runner.invoke(
        cli,
        [
            "--agent",
            "cli",
            "--session-root",
            str(cli_root),
            "amend-commit",
            "--session-id",
            CLI_SESSION_ID,
            "--dry-run",
        ],
    )
    assert result.exit_code == 0
    assert "Copilot-Session-Usage-AIC:" in result.output


def test_span_and_calls_limit_skips_empty_in_window_sessions(runner, tmp_path, mocker):
    empty_in_window = _write_vscode_session(tmp_path, "sess-empty", [1_000_000])
    active = _write_vscode_session(tmp_path, "sess-active", [3_000_000])
    all_sessions = [empty_in_window, active]
    mocker.patch(
        "copilot_session_usage._internal.vscode.default_workspace_storage_roots",
        return_value=[tmp_path],
    )
    mocker.patch(
        "copilot_session_usage._internal.copilot_cli.default_session_state_roots",
        return_value=[],
    )
    mocker.patch(
        "copilot_session_usage._internal.vscode.list_recent_sessions",
        side_effect=lambda *a, limit=20, **kw: all_sessions[:limit],
    )

    res_span = runner.invoke(
        cli, ["span", "--since", "1970-01-01T00:40:00Z", "--limit", "1", "--format", "json"]
    )
    assert res_span.exit_code == 0
    assert [s["session_id"] for s in json.loads(res_span.output)["sessions"]] == ["sess-active"]

    res_calls = runner.invoke(cli, ["calls", "--since", "1970-01-01T00:40:00Z", "--limit", "1"])
    assert res_calls.exit_code == 0
    rows = [json.loads(line) for line in res_calls.output.splitlines() if line.strip()]
    assert [r["session_id"] for r in rows] == ["sess-active"]
