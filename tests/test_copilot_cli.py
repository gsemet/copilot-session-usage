"""Unit tests for the Copilot CLI/App provider (_internal/copilot_cli.py)."""

from __future__ import annotations

import json

import pytest

from copilot_session_usage._internal import copilot_cli, core

SID = "11111111-1111-1111-1111-111111111111"


@pytest.fixture
def pricing():
    return core.load_pricing(auto_refresh=False)


# ─── discovery ────────────────────────────────────────────────────────────────


def test_default_session_state_roots_empty_when_missing(tmp_path, mocker):
    mocker.patch("pathlib.Path.home", return_value=tmp_path)
    assert copilot_cli.default_session_state_roots() == []


def test_default_session_state_roots_found(tmp_path, mocker):
    root = tmp_path / ".copilot" / "session-state"
    root.mkdir(parents=True)
    mocker.patch("pathlib.Path.home", return_value=tmp_path)
    assert copilot_cli.default_session_state_roots() == [root]


def test_is_valid_session_dir_true(write_cli_session, tmp_path):
    session_dir = write_cli_session(tmp_path, SID)
    assert copilot_cli.is_valid_session_dir(session_dir) is True


def test_is_valid_session_dir_false_bad_name(tmp_path):
    session_dir = tmp_path / "not-a-uuid"
    session_dir.mkdir()
    (session_dir / "events.jsonl").write_text("{}\n", encoding="utf-8")
    assert copilot_cli.is_valid_session_dir(session_dir) is False


def test_is_valid_session_dir_false_missing_events(tmp_path):
    session_dir = tmp_path / SID
    session_dir.mkdir()
    assert copilot_cli.is_valid_session_dir(session_dir) is False


def test_list_session_dirs_filters_invalid(write_cli_session, tmp_path):
    write_cli_session(tmp_path, SID)
    (tmp_path / "not-a-uuid").mkdir()
    dirs = copilot_cli.list_session_dirs(tmp_path)
    assert [d.name for d in dirs] == [SID]


def test_list_session_dirs_missing_root(tmp_path):
    assert copilot_cli.list_session_dirs(tmp_path / "nope") == []


def test_find_session_dir_by_id(write_cli_session, tmp_path):
    write_cli_session(tmp_path, SID)
    found = copilot_cli.find_session_dir_by_id(SID, [tmp_path])
    assert found == tmp_path / SID


def test_find_session_dir_by_id_missing(tmp_path):
    assert copilot_cli.find_session_dir_by_id("missing", [tmp_path]) is None


def test_find_latest_session_dir(write_cli_session, tmp_path):
    older = write_cli_session(tmp_path, "11111111-1111-1111-1111-111111111111")
    newer = write_cli_session(tmp_path, "22222222-2222-2222-2222-222222222222")
    import os
    import time

    now = time.time()
    os.utime(older / "events.jsonl", (now - 100, now - 100))
    os.utime(newer / "events.jsonl", (now, now))
    assert copilot_cli.find_latest_session_dir([tmp_path]) == newer


def test_find_latest_session_dir_workspace_filter(write_cli_session, tmp_path):
    write_cli_session(
        tmp_path, SID, workspace={"cwd": "/proj-a", "created_at": "2026-01-01T00:00:00.000Z"}
    )
    assert copilot_cli.find_latest_session_dir([tmp_path], workspace_filter="/proj-b") is None
    assert copilot_cli.find_latest_session_dir([tmp_path], workspace_filter="/proj-a") is not None


def test_find_sessions_by_title(write_cli_session, tmp_path):
    write_cli_session(tmp_path, SID, workspace={"name": "Fixing the login bug", "cwd": "/proj"})
    matches = copilot_cli.find_sessions_by_title("login", [tmp_path])
    assert len(matches) == 1
    assert matches[0]["session_id"] == SID


def test_find_sessions_by_title_no_match(write_cli_session, tmp_path):
    write_cli_session(tmp_path, SID)
    assert copilot_cli.find_sessions_by_title("nonexistent-topic", [tmp_path]) == []


def test_list_recent_sessions_sorted_and_limited(write_cli_session, tmp_path):
    write_cli_session(
        tmp_path,
        "11111111-1111-1111-1111-111111111111",
        workspace={
            "created_at": "2026-01-01T00:00:00.000Z",
            "updated_at": "2026-01-01T00:00:00.000Z",
        },
    )
    write_cli_session(
        tmp_path,
        "22222222-2222-2222-2222-222222222222",
        workspace={
            "created_at": "2026-02-01T00:00:00.000Z",
            "updated_at": "2026-02-01T00:00:00.000Z",
        },
    )
    sessions = copilot_cli.list_recent_sessions([tmp_path], limit=1)
    assert len(sessions) == 1
    assert sessions[0]["session_id"] == "22222222-2222-2222-2222-222222222222"


def test_list_recent_sessions_since_filter(write_cli_session, tmp_path):
    write_cli_session(
        tmp_path,
        SID,
        workspace={
            "created_at": "2026-01-01T00:00:00.000Z",
            "updated_at": "2026-01-01T00:00:00.000Z",
        },
    )
    since_ms = core.parse_since_to_ms("2026-06-01")
    assert copilot_cli.list_recent_sessions([tmp_path], since_ms=since_ms) == []


def test_read_workspace_metadata_missing_file(tmp_path):
    session_dir = tmp_path / SID
    session_dir.mkdir()
    assert copilot_cli.read_workspace_metadata(session_dir) == {}


def test_read_workspace_metadata_malformed(tmp_path):
    session_dir = tmp_path / SID
    session_dir.mkdir()
    (session_dir / "workspace.yaml").write_text("foo: [1, 2\n  bar: baz", encoding="utf-8")
    assert copilot_cli.read_workspace_metadata(session_dir) == {}


def test_read_workspace_metadata_not_a_mapping(tmp_path):
    session_dir = tmp_path / SID
    session_dir.mkdir()
    (session_dir / "workspace.yaml").write_text("- a\n- b\n", encoding="utf-8")
    assert copilot_cli.read_workspace_metadata(session_dir) == {}


# ─── resolve_events_source ────────────────────────────────────────────────────


def test_resolve_events_source_session_dir(write_cli_session, tmp_path):
    session_dir = write_cli_session(tmp_path, SID)
    events_path, resolved_dir = copilot_cli.resolve_events_source(session_dir)
    assert events_path == session_dir / "events.jsonl"
    assert resolved_dir == session_dir


def test_resolve_events_source_direct_file(write_cli_session, tmp_path):
    session_dir = write_cli_session(tmp_path, SID)
    events_path, resolved_dir = copilot_cli.resolve_events_source(session_dir / "events.jsonl")
    assert events_path == session_dir / "events.jsonl"
    assert resolved_dir == session_dir


def test_resolve_events_source_missing_events_in_dir(tmp_path):
    empty_dir = tmp_path / SID
    empty_dir.mkdir()
    with pytest.raises(ValueError, match="missing events.jsonl"):
        copilot_cli.resolve_events_source(empty_dir)


def test_resolve_events_source_nonexistent(tmp_path):
    with pytest.raises(ValueError, match="not found"):
        copilot_cli.resolve_events_source(tmp_path / "does-not-exist")


# ─── parse_events_file / analyze_cli_session ─────────────────────────────────


def test_analyze_cli_session_full_shutdown(write_cli_session, tmp_path, pricing):
    session_dir = write_cli_session(tmp_path, SID)
    result = copilot_cli.analyze_cli_session(session_dir, pricing)

    assert result["session_id"] == SID
    assert result["provider"] == "cli"
    assert result["source"] == str(session_dir / "events.jsonl")
    assert result["title"] == "Test CLI Session"
    assert result["total"]["input_tokens"] == 1000
    assert result["total"]["output_tokens"] == 100
    assert result["schema_version"] == 2
    assert result["total"]["llm_calls"] == 1
    assert result["total"]["cost_source"] == "billed"
    assert result["total"]["cache_ratio"] == 0.0
    assert result["total"]["compaction"] == {"calls": 0, "estimated_usd": 0.0}
    assert result["models"] == ["gpt-5.6-luna"]
    assert result["model_breakdown"][0]["model"] == "gpt-5.6-luna"
    # Billed nanoAiu of the call (100_000_000 nano = $0.001) is used directly.
    assert result["total"]["estimated_usd"] == pytest.approx(0.001, abs=1e-9)
    assert result["active_duration_seconds"] == 5
    assert result["skills"]["detected"] == ["my-skill"]
    assert result["skills"]["active"] == "my-skill"
    assert [r["skill"] for r in result["skills"]["breakdown"]] == ["my-skill"]
    assert result["skills"]["breakdown"][0]["estimated_usd"] == pytest.approx(0.001)
    assert [s["name"] for s in result["subagents"]] == ["main"]
    assert result["initiator_breakdown"] == [
        {"initiator": "user", "llm_calls": 1, "estimated_usd": 0.001}
    ]
    assert result["diagnostics"] == []
    tool_row = result["skills"]["tool_breakdown"][0]
    assert tool_row == {"tool": "read_file", "calls": 1, "skill": "my-skill", "subagent": "main"}
    assert result["provider_usage"]["total_nano_aiu"] == 100_000_000
    assert result["provider_usage"]["shutdown_type"] == "routine"
    assert "subagents" not in result["provider_usage"]
    # The snapshot agrees with the per-call records, so there is no delta.
    assert result["reconciliation"]["snapshot_usd"] == pytest.approx(0.001)
    assert result["reconciliation"]["snapshot_delta_usd"] == pytest.approx(0.0)


def _start_event(ts: str = "2026-01-01T00:00:00.000Z", **extra) -> dict:
    return {
        "type": "session.start",
        "data": {"sessionId": SID, "version": 1, "startTime": ts, **extra},
        "id": "e1",
        "timestamp": ts,
        "parentId": None,
    }


def _usage_event(
    ts: str,
    uid: str,
    *,
    model: str = "gpt-6-luna",
    inp: int = 1000,
    cached: int = 0,
    write: int | None = 0,
    out: int = 100,
    nano: int | None = 100_000_000,
    agent_id: str | None = None,
    initiator: str = "user",
    cost: float | None = 1,
) -> dict:
    usage: dict = {
        "model": model,
        "inputTokens": inp,
        "cacheReadTokens": cached,
        "outputTokens": out,
        "initiator": initiator,
        "accounting": {"usageId": uid},
    }
    if write is not None:
        usage["cacheWriteTokens"] = write
    if nano is not None:
        usage["copilotUsage"] = {"totalNanoAiu": nano}
    if cost is not None:
        usage["cost"] = cost
    event = {
        "type": "session.usage_record",
        "data": {"usage": usage},
        "id": f"id-{uid}",
        "timestamp": ts,
    }
    if agent_id:
        event["agentId"] = agent_id
    return event


def _compaction_event(
    ts: str,
    *,
    nano: int | None = 200_000_000,
    model: str | None = "gpt-6-luna",
    requests: int = 2,
) -> dict:
    tokens: dict = {
        "inputTokens": 5000,
        "outputTokens": 500,
        "cacheReadTokens": 1000,
        "requestCount": requests,
    }
    if nano is not None:
        tokens["copilotUsage"] = {"totalNanoAiu": nano}
    data: dict = {"compactionTokensUsed": tokens}
    if model:
        data["behaviorModelId"] = model
    return {"type": "session.compaction_complete", "data": data, "id": f"c-{ts}", "timestamp": ts}


def _shutdown_event(ts: str, nano: int | None = None) -> dict:
    data: dict = {"shutdownType": "routine"}
    if nano is not None:
        data["totalNanoAiu"] = nano
    return {"type": "session.shutdown", "data": data, "id": f"s-{ts}", "timestamp": ts}


def test_cli_cost_uses_exact_cache_write_tokens_without_billing(
    write_cli_session, tmp_path, pricing
):
    # Real gpt-6-luna call: inputTokens = 12 fresh + 51330 read + 25394 write,
    # billed 406_325_000 nanoAiu. Without the billed figure, tokens reproduce it.
    events = [
        _start_event(),
        _usage_event(
            "2026-01-01T00:01:00.000Z",
            "u1",
            inp=76736,
            cached=51330,
            write=25394,
            out=749,
            nano=None,
        ),
    ]
    session_dir = write_cli_session(tmp_path, SID, events=events, workspace={})
    result = copilot_cli.analyze_cli_session(session_dir, pricing)
    assert result["model_breakdown"][0]["estimated_usd"] == pytest.approx(0.004063, abs=1e-6)
    assert result["total"]["cost_source"] == "estimated"
    assert result["total"]["uncached_input_tokens"] == 12
    assert result["reconciliation"]["calls_without_billing"] == 1
    assert result["reconciliation"]["billed_usd"] == 0.0
    assert result["reconciliation"]["delta_pct"] is None


def test_cli_subagents_from_usage_records(write_cli_session, tmp_path, pricing):
    events = [
        _start_event(),
        {
            "type": "subagent.started",
            "data": {"agentName": "explore", "agentDisplayName": "find-things"},
            "agentId": "abc",
            "id": "s1",
            "timestamp": "2026-01-01T00:00:30.000Z",
        },
        _usage_event("2026-01-01T00:01:00.000Z", "u1", nano=300_000_000),
        _usage_event(
            "2026-01-01T00:02:00.000Z",
            "u2",
            nano=700_000_000,
            agent_id="abc",
            initiator="sub-agent",
        ),
    ]
    session_dir = write_cli_session(tmp_path, SID, events=events, workspace={})
    result = copilot_cli.analyze_cli_session(session_dir, pricing)
    subs = result["subagents"]
    assert [s["name"] for s in subs] == ["main", "find-things"]
    assert subs[1]["subagent_id"] == "abc"
    assert subs[1]["llm_calls"] == 1
    assert sum(s["estimated_usd"] for s in subs) == pytest.approx(0.01)
    assert {r["initiator"] for r in result["initiator_breakdown"]} == {"user", "sub-agent"}


def test_cli_snapshot_higher_than_records_adds_diagnostic(write_cli_session, tmp_path, pricing):
    events = [
        _start_event(),
        _usage_event("2026-01-01T00:01:00.000Z", "u1", nano=100_000_000),
        _shutdown_event("2026-01-01T00:05:00.000Z", nano=3_000_000_000),
    ]
    session_dir = write_cli_session(tmp_path, SID, events=events, workspace={})
    result = copilot_cli.analyze_cli_session(session_dir, pricing)
    # Per-call records stay authoritative; the snapshot only feeds reconciliation.
    assert result["total"]["estimated_usd"] == pytest.approx(0.001)
    assert result["reconciliation"]["snapshot_usd"] == pytest.approx(0.03)
    assert result["reconciliation"]["snapshot_delta_usd"] == pytest.approx(0.029)
    assert any("snapshot" in d and "higher" in d for d in result["diagnostics"])


def test_analyze_cli_session_no_shutdown_falls_back_to_checkpoint(
    write_cli_session, tmp_path, pricing
):
    events = [
        _start_event(selectedModel="gpt-5.6-luna", context={"cwd": "/proj"}),
        {
            "type": "session.usage_checkpoint",
            "data": {
                "totalNanoAiu": 42_000_000,
                "totalPremiumRequests": 2,
                "modelCacheState": [{"modelId": "gpt-5.6-luna"}],
            },
            "id": "e2",
            "timestamp": "2026-01-01T00:05:00.000Z",
            "parentId": "e1",
        },
    ]
    session_dir = write_cli_session(tmp_path, SID, events=events, workspace={})
    result = copilot_cli.analyze_cli_session(session_dir, pricing)

    # A checkpoint alone has no per-call usage: totals are unavailable, never
    # fabricated as a measured zero or taken from the cumulative snapshot.
    for key in ("input_tokens", "output_tokens", "cached_tokens", "llm_calls", "cache_ratio"):
        assert result["total"][key] is None
    assert result["total"]["estimated_usd"] is None
    assert result["total"]["compaction"] is None
    assert result["model_breakdown"] == []
    assert result["reconciliation"] is None
    assert result["models"] == ["gpt-5.6-luna"]
    assert any("no session.usage_record" in d for d in result["diagnostics"])
    assert result["provider_usage"]["total_premium_requests"] == 2
    assert result["provider_usage"]["total_nano_aiu"] is None


def test_analyze_cli_session_no_shutdown_no_checkpoint(write_cli_session, tmp_path, pricing):
    events = [
        {
            "type": "session.start",
            "data": {
                "sessionId": SID,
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
    session_dir = write_cli_session(tmp_path, SID, events=events, workspace={})
    result = copilot_cli.analyze_cli_session(session_dir, pricing)
    assert result["total"]["estimated_usd"] is None
    assert result["total"]["input_tokens"] is None
    assert "usage totals and cost are unavailable" in result["diagnostics"][0]


def test_analyze_cli_session_malformed_lines_diagnostic(write_cli_session, tmp_path, pricing):
    session_dir = write_cli_session(tmp_path, SID)
    events_path = session_dir / "events.jsonl"
    with events_path.open("a", encoding="utf-8") as f:
        f.write("{not valid json\n")
    result = copilot_cli.analyze_cli_session(session_dir, pricing)
    assert any("malformed JSON line" in d for d in result["diagnostics"])


def test_analyze_cli_session_unsupported_schema_version_diagnostic(
    write_cli_session, tmp_path, pricing
):
    events = [
        {
            "type": "session.start",
            "data": {
                "sessionId": SID,
                "version": 99,
                "startTime": "2026-01-01T00:00:00.000Z",
                "selectedModel": "gpt-5.6-luna",
                "context": {"cwd": "/proj"},
            },
            "id": "e1",
            "timestamp": "2026-01-01T00:00:00.000Z",
            "parentId": None,
        },
    ]
    session_dir = write_cli_session(tmp_path, SID, events=events, workspace={})
    result = copilot_cli.analyze_cli_session(session_dir, pricing)
    assert any("schema version" in d for d in result["diagnostics"])


def test_parse_events_file_mixed_type_unsupported_versions_never_crashes_sort(tmp_path):
    """Mixed int and string versions must never make sorting the diagnostic fail.

    sorted() diagnostic in analyze_cli_session raise TypeError (int/str aren't
    orderable in Python 3): both are normalized to str before being tracked.
    """
    events = [
        {
            "type": "session.start",
            "data": {"sessionId": SID, "version": 99},
            "id": "e1",
            "timestamp": "2026-01-01T00:00:00.000Z",
            "parentId": None,
        },
        {
            "type": "session.start",
            "data": {"sessionId": SID, "version": "beta"},
            "id": "e2",
            "timestamp": "2026-01-01T00:00:01.000Z",
            "parentId": "e1",
        },
    ]
    events_path = tmp_path / "events.jsonl"
    events_path.write_text("\n".join(json.dumps(e) for e in events) + "\n", encoding="utf-8")
    stats = copilot_cli.parse_events_file(events_path)
    assert stats["unsupported_versions"] == {"99", "beta"}
    assert all(isinstance(v, str) for v in stats["unsupported_versions"])
    # sorted() must not raise even with a mix of int- and str-shaped versions.
    assert sorted(stats["unsupported_versions"]) == ["99", "beta"]


def test_analyze_cli_session_unknown_event_type_diagnostic(write_cli_session, tmp_path, pricing):
    """An unrecognized structured event type is tracked.

    and surfaced as an explicit diagnostic rather than silently ignored.
    """
    events = [
        {
            "type": "session.start",
            "data": {
                "sessionId": SID,
                "version": 1,
                "startTime": "2026-01-01T00:00:00.000Z",
                "context": {"cwd": "/proj"},
            },
            "id": "e1",
            "timestamp": "2026-01-01T00:00:00.000Z",
            "parentId": None,
        },
        {
            "type": "future.new_event_kind",
            "data": {"foo": "bar"},
            "id": "e2",
            "timestamp": "2026-01-01T00:00:01.000Z",
            "parentId": "e1",
        },
        {
            "type": "future.new_event_kind",
            "data": {"foo": "baz"},
            "id": "e3",
            "timestamp": "2026-01-01T00:00:02.000Z",
            "parentId": "e2",
        },
    ]
    session_dir = write_cli_session(tmp_path, SID, events=events, workspace={})
    result = copilot_cli.analyze_cli_session(session_dir, pricing)
    assert any("future.new_event_kind" in d and "2 event(s)" in d for d in result["diagnostics"])


def test_parse_events_file_unknown_event_type_counted(tmp_path):
    """Unknown event types are counted per-type; empty/missing 'type' is not."""
    events = [
        {"type": "session.start", "data": {"sessionId": SID}, "timestamp": None},
        {"type": "totally.unknown", "data": {}, "timestamp": None},
        {"type": "totally.unknown", "data": {}, "timestamp": None},
        {"type": "another.unknown", "data": {}, "timestamp": None},
        {"type": "", "data": {}, "timestamp": None},
        {"data": {}, "timestamp": None},
    ]
    events_path = tmp_path / "events.jsonl"
    events_path.write_text("\n".join(json.dumps(e) for e in events) + "\n", encoding="utf-8")
    stats = copilot_cli.parse_events_file(events_path)
    assert stats["unknown_event_types"] == {"totally.unknown": 2, "another.unknown": 1}


def test_parse_events_file_known_non_usage_types_are_not_unknown(tmp_path):
    events = [{"type": "session.start", "data": {"sessionId": SID}, "timestamp": None}]
    events += [
        {"type": etype, "data": {}, "timestamp": None}
        for etype in ("assistant.message", "hook.start", "model.model_call_success")
    ]
    events_path = tmp_path / "events.jsonl"
    events_path.write_text("\n".join(json.dumps(e) for e in events) + "\n", encoding="utf-8")
    assert copilot_cli.parse_events_file(events_path)["unknown_event_types"] == {}


def test_parse_events_file_reads_auto_byok_and_1h_cache_writes(tmp_path):
    record = _usage_event("2026-12-23T09:00:00Z", "u1", write=300, nano=0)
    usage = record["data"]["usage"]
    usage["isAuto"] = True
    usage["isByok"] = True
    usage["copilotUsage"]["tokenDetails"] = [
        {"tokenType": "input", "tokenCount": 700, "batchSize": 1_000_000, "costPerBatch": 7e10},
        {"tokenType": "cache_write", "tokenCount": 100},
        {"tokenType": "cache_write_1h", "tokenCount": 200},
    ]
    events = [{"type": "session.start", "data": {"sessionId": SID}, "timestamp": None}, record]
    events_path = tmp_path / "events.jsonl"
    events_path.write_text("\n".join(json.dumps(e) for e in events) + "\n", encoding="utf-8")
    call = copilot_cli.build_cli_calls(copilot_cli.parse_events_file(events_path))[0]
    assert (call["auto"], call["byok"], call["cache_write_1h"]) == (True, True, 200)
    assert call["billed_input_per_m"] == pytest.approx(0.70)


def test_parse_events_file_subagent_events_without_agent_id_not_unknown(tmp_path):
    """A recognized subagent.* type without an agentId is dropped, not mistaken for.

    an unrecognized event type (it must not appear in unknown_event_types).
    """
    events = [
        {"type": "session.start", "data": {"sessionId": SID}, "timestamp": None},
        {"type": "subagent.started", "data": {"agentDisplayName": "sub"}, "timestamp": None},
        {"type": "subagent.completed", "data": {"totalTokens": 5}, "timestamp": None},
    ]
    events_path = tmp_path / "events.jsonl"
    events_path.write_text("\n".join(json.dumps(e) for e in events) + "\n", encoding="utf-8")
    stats = copilot_cli.parse_events_file(events_path)
    assert stats["unknown_event_types"] == {}
    assert stats["subagent_started"] == {}
    assert stats["subagent_completed"] == {}


def test_analyze_cli_session_exported_file_without_session_dir(
    write_cli_session, tmp_path, pricing
):
    """A relocated events.jsonl with no sibling workspace.yaml still analyzes."""
    session_dir = write_cli_session(tmp_path, SID)
    exported = tmp_path / "exported-events.jsonl"
    exported.write_text(
        (session_dir / "events.jsonl").read_text(encoding="utf-8"), encoding="utf-8"
    )
    result = copilot_cli.analyze_cli_session(exported, pricing)
    assert result["session_id"] == SID  # recovered from session.start's sessionId
    assert result["title"] is None  # no workspace.yaml sidecar available


def test_analyze_cli_session_invalid_source_raises(tmp_path, pricing):
    with pytest.raises(ValueError):
        copilot_cli.analyze_cli_session(tmp_path / "missing", pricing)


def test_analyze_cli_session_rejects_arbitrary_json_file(tmp_path, pricing):
    """A JSON-per-line file with no 'type' fields is not a Copilot CLI event log."""
    arbitrary = tmp_path / "not-events.jsonl"
    arbitrary.write_text('{"foo": "bar"}\n{"baz": 1}\n', encoding="utf-8")
    with pytest.raises(ValueError, match="does not look like a Copilot CLI events.jsonl file"):
        copilot_cli.analyze_cli_session(arbitrary, pricing)


def test_analyze_cli_session_rejects_empty_file(tmp_path, pricing):
    empty = tmp_path / "empty-events.jsonl"
    empty.write_text("", encoding="utf-8")
    with pytest.raises(ValueError, match="the file is empty"):
        copilot_cli.analyze_cli_session(empty, pricing)


def test_analyze_cli_session_rejects_missing_uuid_identity(tmp_path, pricing):
    """A recognized event log with no UUID directory name nor valid sessionId is rejected."""
    exported = tmp_path / "some-export.jsonl"
    events = [
        {
            "type": "session.start",
            "data": {
                "sessionId": "not-a-valid-uuid",
                "version": 1,
                "startTime": "2026-01-01T00:00:00.000Z",
            },
            "id": "e1",
            "timestamp": "2026-01-01T00:00:00.000Z",
            "parentId": None,
        },
    ]
    exported.write_text("\n".join(json.dumps(e) for e in events) + "\n", encoding="utf-8")
    with pytest.raises(ValueError, match="could not determine a canonical session UUID"):
        copilot_cli.analyze_cli_session(exported, pricing)


def test_parse_events_file_tolerates_non_dict_json_lines(tmp_path):
    """A line that is valid JSON but not an object is skipped, not a crash."""
    events_path = tmp_path / "events.jsonl"
    events_path.write_text(
        "[1, 2, 3]\n"
        + json.dumps({"type": "session.start", "data": {"sessionId": SID}, "timestamp": None})
        + "\n",
        encoding="utf-8",
    )
    stats = copilot_cli.parse_events_file(events_path)
    assert stats["malformed_lines"] == 1
    assert stats["structured_event_lines"] == 1
    assert stats["session_id"] == SID


def test_resolve_title_prefers_name_over_summary():
    meta = {"name": "Renamed title", "summary": "Fallback summary"}
    assert copilot_cli._resolve_title(meta, None) == "Renamed title"


def test_resolve_title_falls_back_to_renamed_and_summary():
    assert copilot_cli._resolve_title({}, "Live rename") == "Live rename"
    assert copilot_cli._resolve_title({"summary": "A summary"}, None) == "A summary"
    assert copilot_cli._resolve_title({}, None) is None


# ─── resolve_session_state_roots (click-facing) ──────────────────────────────


def test_resolve_session_state_roots_explicit(tmp_path):
    root = tmp_path / "custom-root"
    root.mkdir()
    assert copilot_cli.resolve_session_state_roots(str(root)) == [root]


def test_resolve_session_state_roots_explicit_missing(tmp_path):
    import click

    with pytest.raises(click.ClickException, match="not found"):
        copilot_cli.resolve_session_state_roots(str(tmp_path / "missing"))


def test_resolve_session_state_roots_default_missing(mocker):
    import click

    mocker.patch(
        "copilot_session_usage._internal.copilot_cli.default_session_state_roots",
        return_value=[],
    )
    with pytest.raises(click.ClickException, match="No Copilot CLI session-state directory"):
        copilot_cli.resolve_session_state_roots(None)


def test_resolve_session_state_roots_default_found(tmp_path, mocker):
    mocker.patch(
        "copilot_session_usage._internal.copilot_cli.default_session_state_roots",
        return_value=[tmp_path],
    )
    assert copilot_cli.resolve_session_state_roots(None) == [tmp_path]


def test_parse_events_file_reads_malformed_and_valid_lines(tmp_path):
    events_path = tmp_path / "events.jsonl"
    events_path.write_text(
        "not json\n" + json.dumps({"type": "session.start", "data": {}, "timestamp": None}) + "\n",
        encoding="utf-8",
    )
    stats = copilot_cli.parse_events_file(events_path)
    assert stats["malformed_lines"] == 1
    assert stats["line_count"] == 2


# ─── malformed/shape-varying evidence hardening ──────────────────────────────


def test_parse_events_file_tolerates_non_string_and_invalid_timestamps(tmp_path):
    """Non-string/unparseable timestamps never crash parsing; they are counted, not fabricated."""
    events = [
        {"type": "session.start", "data": {"sessionId": SID}, "timestamp": 1735689600000},
        {"type": "skill.invoked", "data": {"name": "my-skill"}, "timestamp": "not-a-date"},
        {"type": "skill.invoked", "data": {"name": "my-skill"}, "timestamp": {"nested": True}},
        {"type": "skill.invoked", "data": {"name": "my-skill"}, "timestamp": ["a", "list"]},
    ]
    events_path = tmp_path / "events.jsonl"
    events_path.write_text("\n".join(json.dumps(e) for e in events) + "\n", encoding="utf-8")
    stats = copilot_cli.parse_events_file(events_path)
    assert stats["malformed_lines"] == 0
    assert stats["session_id"] == SID
    # An int, an unparseable string, and two non-string values: all invalid.
    assert stats["invalid_timestamp_lines"] == 4
    assert stats["last_event_ms"] is None


def test_parse_events_file_tolerates_non_mapping_data(tmp_path):
    """A 'data' field that isn't a mapping is treated as empty, never crashes."""
    events = [
        {"type": "session.start", "data": "not-a-mapping", "timestamp": None},
        {"type": "tool.execution_start", "data": ["a", "list"], "timestamp": None},
        {"type": "tool.execution_complete", "data": None, "timestamp": None},
        {"type": "skill.invoked", "data": 42, "timestamp": None},
    ]
    events_path = tmp_path / "events.jsonl"
    events_path.write_text("\n".join(json.dumps(e) for e in events) + "\n", encoding="utf-8")
    stats = copilot_cli.parse_events_file(events_path)
    assert stats["structured_event_lines"] == 4
    assert stats["session_id"] is None  # sessionId unavailable from a non-mapping data
    assert stats["skill_events"] == []  # no valid skill name extracted


def test_analyze_cli_session_non_mapping_model_metrics_degrades_to_unavailable(
    write_cli_session, tmp_path, pricing
):
    """A non-mapping 'modelMetrics' in a shutdown never crashes and adds no usage."""
    events = [
        _start_event(),
        {
            "type": "session.shutdown",
            "data": {"shutdownType": "routine", "modelMetrics": "not-a-mapping"},
            "id": "e2",
            "timestamp": "2026-01-01T00:00:05.000Z",
            "parentId": "e1",
        },
    ]
    session_dir = write_cli_session(tmp_path, SID, events=events, workspace={})
    result = copilot_cli.analyze_cli_session(session_dir, pricing)
    assert result["model_breakdown"] == []
    assert result["total"]["input_tokens"] is None
    assert result["total"]["estimated_usd"] is None
    assert any("no session.usage_record" in d for d in result["diagnostics"])


def test_analyze_cli_session_skips_malformed_usage_records(write_cli_session, tmp_path, pricing):
    """Malformed usage records are skipped; valid calls are unaffected."""
    broken = [
        {"type": "session.usage_record", "data": {"usage": "not-a-mapping"}, "timestamp": "x"},
        {"type": "session.usage_record", "data": {"usage": {"inputTokens": 5}}},  # no model
        {"type": "session.usage_record", "data": {"usage": {"model": "gpt-6-luna"}}},  # no tokens
    ]
    events = [
        _start_event(),
        *broken,
        _usage_event("2026-01-01T00:01:00.000Z", "u1"),
    ]
    session_dir = write_cli_session(tmp_path, SID, events=events, workspace={})
    result = copilot_cli.analyze_cli_session(session_dir, pricing)
    assert [m["model"] for m in result["model_breakdown"]] == ["gpt-6-luna"]
    assert result["total"]["llm_calls"] == 1
    assert result["total"]["input_tokens"] == 1000


def test_analyze_cli_session_missing_token_field_counts_as_zero(
    write_cli_session, tmp_path, pricing
):
    """A call that reports only input tokens is a real call with zero output."""
    event = _usage_event("2026-01-01T00:01:00.000Z", "u1", nano=None)
    del event["data"]["usage"]["outputTokens"]
    session_dir = write_cli_session(tmp_path, SID, events=[_start_event(), event], workspace={})
    result = copilot_cli.analyze_cli_session(session_dir, pricing)
    assert result["total"]["output_tokens"] == 0
    assert result["total"]["input_tokens"] == 1000
    assert result["total"]["estimated_usd"] is not None


def test_analyze_cli_session_checkpoint_non_list_model_cache_state(
    write_cli_session, tmp_path, pricing
):
    """A non-list 'modelCacheState' at checkpoint granularity never crashes."""
    events = [
        _start_event(),
        {
            "type": "session.usage_checkpoint",
            "data": {"totalNanoAiu": 1, "modelCacheState": "not-a-list"},
            "id": "e2",
            "timestamp": "2026-01-01T00:05:00.000Z",
            "parentId": "e1",
        },
    ]
    session_dir = write_cli_session(tmp_path, SID, events=events, workspace={})
    result = copilot_cli.analyze_cli_session(session_dir, pricing)
    assert result["total"]["estimated_usd"] is None
    assert result["models"] == []


def test_analyze_cli_session_checkpoint_non_mapping_model_cache_entry(
    write_cli_session, tmp_path, pricing
):
    """A non-mapping entry inside 'modelCacheState' is skipped, not a crash."""
    events = [
        {
            "type": "session.start",
            "data": {"sessionId": SID, "version": 1, "startTime": "2026-01-01T00:00:00.000Z"},
            "id": "e1",
            "timestamp": "2026-01-01T00:00:00.000Z",
            "parentId": None,
        },
        {
            "type": "session.usage_checkpoint",
            "data": {"totalNanoAiu": 1, "modelCacheState": ["not-a-mapping", {"modelId": "m1"}]},
            "id": "e2",
            "timestamp": "2026-01-01T00:05:00.000Z",
            "parentId": "e1",
        },
    ]
    session_dir = write_cli_session(tmp_path, SID, events=events, workspace={})
    result = copilot_cli.analyze_cli_session(session_dir, pricing)
    assert result["models"] == ["m1"]


def test_parse_events_file_non_hashable_schema_version(tmp_path):
    """An unhashable/malformed 'version' value in session.start never crashes tracking."""
    events_path = tmp_path / "events.jsonl"
    events_path.write_text(
        json.dumps(
            {
                "type": "session.start",
                "data": {"sessionId": SID, "version": ["not", "hashable"]},
                "timestamp": None,
            }
        )
        + "\n",
        encoding="utf-8",
    )
    stats = copilot_cli.parse_events_file(events_path)
    assert stats["session_id"] == SID
    assert stats["unsupported_versions"] == {"['not', 'hashable']"}


def test_parse_events_file_non_mapping_context_and_arguments(tmp_path):
    """A non-mapping 'context'/'arguments' field never crashes cwd/title extraction."""
    events = [
        {
            "type": "session.start",
            "data": {"sessionId": SID, "context": "not-a-mapping"},
            "timestamp": None,
        },
        {
            "type": "external_tool.requested",
            "data": {"toolName": "rename_session", "arguments": "not-a-mapping"},
            "timestamp": None,
        },
    ]
    events_path = tmp_path / "events.jsonl"
    events_path.write_text("\n".join(json.dumps(e) for e in events) + "\n", encoding="utf-8")
    stats = copilot_cli.parse_events_file(events_path)
    assert stats["cwd"] is None
    assert stats["renamed_title"] is None


def test_parse_events_file_non_string_tool_call_id(tmp_path):
    """A non-string 'toolCallId' is treated as absent, never used as an unhashable dict key."""
    events = [
        {
            "type": "tool.execution_start",
            "data": {"toolCallId": ["not", "hashable"], "toolName": "read_file"},
            "timestamp": None,
        },
        {
            "type": "tool.execution_complete",
            "data": {"toolCallId": ["not", "hashable"], "success": True},
            "timestamp": None,
        },
    ]
    events_path = tmp_path / "events.jsonl"
    events_path.write_text("\n".join(json.dumps(e) for e in events) + "\n", encoding="utf-8")
    stats = copilot_cli.parse_events_file(events_path)
    assert list(stats["tool_rows"].values())[0]["calls"] == 1


# ─── subagent/agentId attribution ────────────────────────────────────────────


def _subagent_events(main_agent_tool: bool = True) -> list[dict]:
    """Build an event log with one main-session tool call and one subagent tool call."""
    agent_id = "22222222-2222-2222-2222-222222222222"
    events = [
        {
            "type": "session.start",
            "data": {
                "sessionId": SID,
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
    if main_agent_tool:
        events += [
            {
                "type": "skill.invoked",
                "data": {"name": "main-skill"},
                "id": "e2",
                "timestamp": "2026-01-01T00:00:01.000Z",
                "parentId": "e1",
            },
            {
                "type": "tool.execution_start",
                "data": {"toolCallId": "call-main", "toolName": "read_file"},
                "id": "e3",
                "timestamp": "2026-01-01T00:00:02.000Z",
                "parentId": "e2",
            },
            {
                "type": "tool.execution_complete",
                "data": {"toolCallId": "call-main", "success": True},
                "id": "e4",
                "timestamp": "2026-01-01T00:00:03.000Z",
                "parentId": "e3",
            },
        ]
    events += [
        {
            "type": "subagent.started",
            "data": {
                "toolCallId": "call-spawn",
                "agentName": "Test Subagent",
                "agentDisplayName": "Test Subagent",
                "model": "gpt-5.6-luna",
            },
            "agentId": agent_id,
            "id": "e5",
            "timestamp": "2026-01-01T00:00:04.000Z",
            "parentId": "e1",
        },
        {
            "type": "skill.invoked",
            "data": {"name": "sub-skill"},
            "agentId": agent_id,
            "id": "e6",
            "timestamp": "2026-01-01T00:00:05.000Z",
            "parentId": "e5",
        },
        {
            "type": "tool.execution_start",
            "data": {"toolCallId": "call-sub", "toolName": "write_file"},
            "agentId": agent_id,
            "id": "e7",
            "timestamp": "2026-01-01T00:00:06.000Z",
            "parentId": "e6",
        },
        {
            "type": "tool.execution_complete",
            "data": {"toolCallId": "call-sub", "success": True},
            "agentId": agent_id,
            "id": "e8",
            "timestamp": "2026-01-01T00:00:07.000Z",
            "parentId": "e7",
        },
        {
            "type": "subagent.completed",
            "data": {
                "toolCallId": "call-spawn",
                "agentName": "Test Subagent",
                "model": "gpt-5.6-luna",
                "totalToolCalls": 1,
                "totalTokens": 1234,
                "durationMs": 3000,
            },
            "agentId": agent_id,
            "id": "e9",
            "timestamp": "2026-01-01T00:00:08.000Z",
            "parentId": "e8",
        },
    ]
    return events


def test_tool_breakdown_attributes_subagent_tool_calls(write_cli_session, tmp_path, pricing):
    session_dir = write_cli_session(tmp_path, SID, events=_subagent_events(), workspace={})
    result = copilot_cli.analyze_cli_session(session_dir, pricing)

    tool_breakdown = {row["tool"]: row for row in result["skills"]["tool_breakdown"]}
    assert tool_breakdown["read_file"] == {
        "tool": "read_file",
        "calls": 1,
        "skill": "main-skill",
        "subagent": "main",
    }
    assert tool_breakdown["write_file"] == {
        "tool": "write_file",
        "calls": 1,
        "skill": "sub-skill",
        "subagent": "Test Subagent",
    }


def test_subagent_calls_and_skills_attributed_from_usage_records(
    write_cli_session, tmp_path, pricing
):
    agent_id = "22222222-2222-2222-2222-222222222222"
    events = _subagent_events()
    events += [
        _usage_event("2026-01-01T00:00:02.500Z", "m1", model="gpt-5.6-luna", nano=100_000_000),
        _usage_event(
            "2026-01-01T00:00:06.500Z",
            "s1",
            model="gpt-5.6-luna",
            nano=300_000_000,
            agent_id=agent_id,
            initiator="sub-agent",
        ),
    ]
    session_dir = write_cli_session(tmp_path, SID, events=events, workspace={})
    result = copilot_cli.analyze_cli_session(session_dir, pricing)

    by_name = {s["name"]: s for s in result["subagents"]}
    assert set(by_name) == {"main", "Test Subagent"}
    assert by_name["Test Subagent"]["subagent_id"] == agent_id
    assert by_name["Test Subagent"]["estimated_usd"] == pytest.approx(0.003)
    assert by_name["Test Subagent"]["model"] == "gpt-5.6-luna"
    # Each call takes the active skill of its own agent at its timestamp.
    skills = {r["skill"]: r["estimated_usd"] for r in result["skills"]["breakdown"]}
    assert skills == {"main-skill": pytest.approx(0.001), "sub-skill": pytest.approx(0.003)}
    assert "subagents" not in result["provider_usage"]


def test_tool_breakdown_uses_raw_agent_id_when_subagent_started_unseen(
    write_cli_session, tmp_path, pricing
):
    """Tool calls under an unmapped agentId are attributed to the raw id, not merged into main."""
    agent_id = "33333333-3333-3333-3333-333333333333"
    events = [
        {
            "type": "session.start",
            "data": {"sessionId": SID, "version": 1, "startTime": "2026-01-01T00:00:00.000Z"},
            "id": "e1",
            "timestamp": "2026-01-01T00:00:00.000Z",
            "parentId": None,
        },
        {
            "type": "tool.execution_start",
            "data": {"toolCallId": "call-x", "toolName": "orphan_tool"},
            "agentId": agent_id,
            "id": "e2",
            "timestamp": "2026-01-01T00:00:01.000Z",
            "parentId": "e1",
        },
        {
            "type": "tool.execution_complete",
            "data": {"toolCallId": "call-x", "success": True},
            "agentId": agent_id,
            "id": "e3",
            "timestamp": "2026-01-01T00:00:02.000Z",
            "parentId": "e2",
        },
    ]
    session_dir = write_cli_session(tmp_path, SID, events=events, workspace={})
    result = copilot_cli.analyze_cli_session(session_dir, pricing)
    row = result["skills"]["tool_breakdown"][0]
    assert row["subagent"] == agent_id


# ─── evidence-backed creation time (no mtime fallback) ───────────────────────


def test_session_metadata_created_ms_from_first_event_not_mtime(write_cli_session, tmp_path):
    import os
    import time

    session_dir = write_cli_session(tmp_path, SID, workspace={})
    events_path = session_dir / "events.jsonl"
    # Set the file's mtime far in the future so a correct implementation
    # cannot be silently passing by coincidence.
    future = time.time() + 100_000
    os.utime(events_path, (future, future))

    meta = copilot_cli._session_metadata(session_dir)
    expected_ms = core.parse_since_to_ms("2026-01-01T00:00:00.000Z")
    assert meta["created_ms"] == expected_ms
    assert meta["created_ms"] != int(future * 1000)


def test_session_metadata_created_ms_none_when_no_evidence(tmp_path):
    session_dir = tmp_path / SID
    session_dir.mkdir()
    (session_dir / "events.jsonl").write_text("", encoding="utf-8")
    meta = copilot_cli._session_metadata(session_dir)
    assert meta["created_ms"] is None


# ─── per-call regression tests (synthetic) ────────────────────────────────────


def test_usage_records_without_shutdown_give_full_breakdown(write_cli_session, tmp_path, pricing):
    events = [
        _start_event(),
        _usage_event("2026-01-01T00:01:00.000Z", "u1", model="gpt-6-luna", inp=1000, out=100),
        _usage_event("2026-01-01T00:02:00.000Z", "u2", model="gpt-6-sol", inp=2000, out=200),
        # Utility-model records are excluded from the analysis.
        _usage_event("2026-01-01T00:03:00.000Z", "u3", model="gpt-4o", inp=9000, out=900),
    ]
    session_dir = write_cli_session(tmp_path, SID, events=events, workspace={})
    result = copilot_cli.analyze_cli_session(session_dir, pricing)
    assert result["schema_version"] == 2
    assert result["total"]["input_tokens"] == 3000
    assert result["total"]["output_tokens"] == 300
    assert result["total"]["llm_calls"] == 2
    assert {m["model"] for m in result["model_breakdown"]} == {"gpt-6-luna", "gpt-6-sol"}
    assert result["total"]["estimated_usd"] == pytest.approx(
        sum(m["estimated_usd"] for m in result["model_breakdown"]), abs=1e-6
    )


def test_usage_records_after_last_shutdown_are_included(write_cli_session, tmp_path, pricing):
    events = [
        _start_event(),
        _usage_event("2026-01-01T00:01:00.000Z", "u1", inp=1000),
        _shutdown_event("2026-01-01T00:02:00.000Z", nano=100_000_000),
        _usage_event("2026-01-01T00:03:00.000Z", "u2", inp=500),
    ]
    session_dir = write_cli_session(tmp_path, SID, events=events, workspace={})
    result = copilot_cli.analyze_cli_session(session_dir, pricing)
    assert result["total"]["input_tokens"] == 1500
    assert result["total"]["llm_calls"] == 2


def test_compaction_complete_counted_as_calls(write_cli_session, tmp_path, pricing):
    events = [
        _start_event(),
        _usage_event("2026-01-01T00:01:00.000Z", "u1", nano=100_000_000),
        _compaction_event("2026-01-01T00:02:00.000Z", nano=200_000_000, requests=2),
    ]
    session_dir = write_cli_session(tmp_path, SID, events=events, workspace={})
    result = copilot_cli.analyze_cli_session(session_dir, pricing)
    compaction = result["total"]["compaction"]
    assert compaction["calls"] == 2
    assert compaction["estimated_usd"] == pytest.approx(0.002, abs=1e-6)
    assert result["total"]["input_tokens"] == 6000
    assert result["total"]["estimated_usd"] == pytest.approx(0.003, abs=1e-6)
    assert result["initiator_breakdown"]
    assert "compaction" in {i["initiator"] for i in result["initiator_breakdown"]}
    calls = copilot_cli.build_cli_calls(copilot_cli.parse_events_file(session_dir / "events.jsonl"))
    kinds = {c["kind"] for c in calls}
    assert kinds == {"request", "compaction"}
    assert next(c for c in calls if c["kind"] == "compaction")["initiator"] == "compaction"


def test_cli_window_splits_calls_by_timestamp(write_cli_session, tmp_path, pricing):
    events = [
        _start_event(),
        _usage_event("2026-01-01T00:01:00.000Z", "u1", inp=1000, nano=100_000_000),
        _usage_event("2026-01-01T00:05:00.000Z", "u2", inp=4000, nano=400_000_000),
        _shutdown_event("2026-01-01T00:06:00.000Z", nano=500_000_000),
    ]
    session_dir = write_cli_session(tmp_path, SID, events=events, workspace={})
    cut = core.parse_since_to_ms("2026-01-01T00:03:00Z")
    early = copilot_cli.analyze_cli_session(session_dir, pricing, until_ms=cut)
    late = copilot_cli.analyze_cli_session(session_dir, pricing, since_ms=cut)
    full = copilot_cli.analyze_cli_session(session_dir, pricing)
    assert early["total"]["input_tokens"] == 1000
    assert late["total"]["input_tokens"] == 4000
    assert early["total"]["estimated_usd"] + late["total"]["estimated_usd"] == pytest.approx(
        full["total"]["estimated_usd"], abs=1e-6
    )
    assert early["reconciliation"]["snapshot_usd"] is None
    assert early["reconciliation"]["snapshot_delta_usd"] is None
    assert full["reconciliation"]["snapshot_usd"] == pytest.approx(0.005, abs=1e-6)
    assert full["reconciliation"]["snapshot_delta_usd"] == pytest.approx(0.0, abs=1e-6)


def test_cli_window_with_zero_calls_has_no_diagnostic(write_cli_session, tmp_path, pricing):
    events = [_start_event(), _usage_event("2026-01-01T00:01:00.000Z", "u1")]
    session_dir = write_cli_session(tmp_path, SID, events=events, workspace={})
    since = core.parse_since_to_ms("2026-02-01T00:00:00Z")
    result = copilot_cli.analyze_cli_session(session_dir, pricing, since_ms=since)
    assert not result["total"]["llm_calls"]
    assert not result.get("diagnostics")
